"""Export the saved execution queue and read its pages with the original On-page script."""

import argparse
import re
import subprocess
import sys
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urljoin

from growth_io import check, index_by, json_file, keyed, read_csv, read_json, url_key
from optimization import page_optimization, scheduled_kind

VERSION = "1.0.4"


def brief(group):
    representative = group.get("group_representative_keyword", group.get("primary_keyword", ""))
    result = {k: v for k, v in group.items() if k not in {"primary_keyword", "primary_keyword_id"}}
    return dict(result, group_representative_keyword=representative)


def planning_paths(folder):
    source = folder.resolve() / "onpage"
    return dict(onpage_source=str(source), keyword_map=str(source / "keyword-page-map.csv"),
                keyword_library=str(source / "library.csv"), content_modules=str(source / "content-modules.csv"))


def within_site(site, url):
    return url_key(site)[:2] == url_key(url)[:2]


def same_scope(row, data):
    return all(row.get(k, "").casefold() == data[k].casefold() for k in ("market", "language"))


def schedule_date(choice):
    when = choice["date"]
    check(date.fromisoformat(when).isoformat() == when, "排期日期格式无效")
    return when


def mapped_tasks(data, selected, paths):
    if not selected:
        return []
    source = Path(paths["onpage_source"])
    project = read_json(source / "architecture-plan.json")["project"]
    check(project["site_url"] == data["project"] and same_scope(project, data),
          "单页资料的项目、市场或语言与工作台不匹配")
    pages = keyed(read_csv(source / "pages.csv"), "id")
    rows = index_by(read_csv(Path(paths["keyword_map"])), "owner_page_id")
    library = keyed(read_csv(Path(paths["keyword_library"])), "keyword_id")
    modules = index_by(read_csv(Path(paths["content_modules"])), "page_id")
    tasks = []
    for p, current in selected:
        pid = p["id"]
        chosen = current["choice"]
        check(pid in pages, f"单页资料缺少已排期的页面 {pid}")
        page = pages[pid]
        check(page["url"] == p["url"] and within_site(data["project"], p["url"]) and same_scope(page, data),
              f"{pid} 的页面 URL、市场或语言与工作台不匹配")
        term_rows = keyed(rows.get(pid, []), "keyword_id")
        check(bool(term_rows), f"{pid} 缺少已分配关键词")
        page_modules = keyed(modules.get(pid, []), "module_id")
        briefs = [brief(g) for g in p.get("handoff_groups", p["groups"])]
        groups = keyed(briefs, "id")
        check({g["module_id"] for g in briefs} == set(page_modules), f"{pid} 的简报与模块清单不一致")
        expected = {}
        for g in briefs:
            mod = page_modules[g["module_id"]]
            check(same_scope(mod, data) and (mod["name"], mod["content"], mod["required_facts"]) ==
                  (g["module_name"], g["module_content"], g["required_materials"]),
                  f"{pid}/{g['id']} 的模块名称、内容或资料要求不一致")
            check(g["group_representative_keyword"] in {word for _,word in g["words"]},
                  f"{pid}/{g['id']} 的需求组代表词缺少对应关键词")
            for kid, word in g["words"]:
                check(kid not in expected, f"{pid}/{kid} 重复出现在交接简报")
                expected[kid] = (g["id"], word)
        check(set(expected) == set(term_rows), f"{pid} 的简报关键词 ID 与归属表不一致")
        primary, supporting = [], []
        for kid, item in term_rows.items():
            check(item["target_url"] == p["url"] and same_scope(item, data), f"{pid}/{kid} 的关键词归属不一致")
            source_word = library.get(kid)
            check(source_word and same_scope(source_word, data) and source_word["keyword_original"] == item["keyword"],
                  f"{pid}/{kid} 的归属词与原始词库不一致")
            group = groups.get(item["group_id"])
            check(group and expected[kid] == (item["group_id"], item["keyword"]) and
                  (item["module_id"], item["module_name"], item["module_content"]) ==
                  (group["module_id"], group["module_name"], group["module_content"]),
                  f"{pid}/{kid} 的需求组或模块不一致")
            check(item["role"] in {"primary", "supporting"}, f"{pid}/{kid} 的关键词角色无效")
            target = primary if item["role"] == "primary" else supporting
            target.append(dict(keyword_id=kid, keyword=item["keyword"]))
        check(len(primary) <= 1 and [r["keyword"] for r in primary] == p["primary"] and
              sorted(r["keyword"] for r in supporting) == sorted(p["secondary"]),
              f"{pid} 的页级主词或辅助词与页面总表不一致")
        primary_id = primary[0]["keyword_id"] if primary else ""
        primary_term = primary[0]["keyword"] if primary else ""
        check(page["primary_keyword"] == primary_term and page.get("primary_keyword_id", primary_id) == primary_id and
              p.get("page_primary_keyword_id", primary_id) == primary_id,
              f"{pid} 的页级主词与逐页资料不一致")
        tasks.append(dict(type="onpage", id=pid, title=p["title"], url=p["url"],
                          market=data["market"], language=data["language"], date=schedule_date(chosen),
                          decision=chosen["decision"], note=chosen["note"], round_id=current["round_id"],
                          page_primary_keyword_id=primary_id, page_primary_keyword=primary_term,
                          supporting_keywords=supporting, briefs=briefs))
    return tasks


def export_tasks(data, state, folder):
    check(state["revision"] == data["fingerprint"], "保存的选择与工作台版本不匹配")
    check(type(state["version"]) is int and state["version"] >= 0, "选择记录 version 无效")
    paths = planning_paths(folder)
    selected = []
    preparation = []
    for p in data["plans"]:
        current = page_optimization(data,state,p)
        kind = scheduled_kind(p,current)
        if kind == "onpage":
            selected.append((p, current))
        if kind == "prepare_content":
            chosen = current["choice"]
            g = brief(p["groups"][0])
            term = g["group_representative_keyword"]
            primary = next(((k,w) for k,w in g["words"] if w == term), None)
            check(primary is not None, f"{p['id']} 缺少候选页的主词 ID")
            url = urljoin(data["project"], p["candidate_url"])
            check(within_site(data["project"],url), f"{p['id']} 的候选页 URL 超出本项目")
            preparation.append(dict(type="prepare_content", id=p["id"], title=p["title"], url=url,
                                    market=data["market"], language=data["language"], date=schedule_date(chosen),
                                    decision=chosen["decision"], note=chosen["note"], page_primary_keyword_id=primary[0],
                                    page_primary_keyword=primary[1], supporting_keywords=[
                                        dict(keyword_id=k,keyword=w) for k,w in g["words"] if k != primary[0]], briefs=[g]))
    tasks = sorted([*mapped_tasks(data, selected, paths), *preparation], key=lambda r: (r["date"], r["id"]))
    return dict(handoff_version=VERSION, workbench_version=data["summary"]["version"], revision=data["revision"],
                fingerprint=data["fingerprint"], choices_version=state["version"], site=data["project"],
                market=data["market"], language=data["language"], **paths, tasks=tasks)


def validate_queue(folder, manifest, site, market, language):
    check(isinstance(manifest, dict), "任务文件必须是工作台导出的 JSON 对象")
    data = read_json(folder / "workbench-data.json")
    scope = read_json(folder / "scope-lock.json")
    check(data["project"] == site and manifest.get("site") == site and scope["site"] == site,
          "任务、所选工作台和指定项目的地址不一致")
    for k, value in (("market", market), ("language", language)):
        check(all(str(source.get(k, "")).casefold() == value.casefold() for source in (data, manifest, scope)),
              f"任务、所选工作台和指定项目的 {k} 不一致")
    check(manifest.get("handoff_version") == VERSION and manifest.get("workbench_version") == data["summary"]["version"] and
          manifest.get("revision") == data["revision"] == scope["revision"] and
          manifest.get("fingerprint") == data["fingerprint"] == scope["fingerprint"],
          "交接或工作台版本已失效，请从当前工作台重新导出")
    entries = manifest.get("tasks")
    check(isinstance(entries, list) and bool(entries), "任务清单为空，请先审核页面并保存排期")
    saved_path = folder / "workbench-choices.json"
    check(saved_path.is_file(), "未找到已保存的审核和排期，请重新导出任务")
    state = read_json(saved_path)
    check(state["revision"] == data["fingerprint"] and type(manifest.get("choices_version")) is int and
          manifest["choices_version"] == state["version"],
          "选择记录版本已失效，请重新导出任务")
    current = export_tasks(data, state, folder)
    recorded = keyed(entries, "id")
    authorized = keyed(current["tasks"], "id")
    completed = [p["id"] for p in data["plans"] if p["id"] in recorded and page_optimization(data,state,p)["completed"]]
    check(not completed, "这些任务已有正式优化完成回执，请重新导出：" + "、".join(completed))
    check(recorded.keys() == authorized.keys(), "任务页面 ID 与当前已审核、已排期页面不匹配")
    for pid, item in recorded.items():
        check(isinstance(pid,str) and re.fullmatch(r"[-_A-Za-z0-9]+",pid), f"页面 ID 格式无效：{pid}")
        check(item.get("url") == authorized[pid]["url"] and same_scope(item,data),
              f"{pid} 的任务 URL、市场或语言不匹配")
        check(item == authorized[pid], f"{pid} 的关键词、模块或排期已变化，请重新导出")
    entries = [r for r in entries if r["type"]=="onpage"]
    check(bool(entries), "任务中没有已审核且已排期的现网页，新页准备任务另行处理")
    return entries, planning_paths(folder)


def read_onpage(folder, manifest, site, market, language, script, out):
    tasks, paths = validate_queue(folder, manifest, site, market, language)
    check(script.is_file() and not out.exists(), "请选择原版 On-page 脚本和一个尚未存在的输出目录")
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".onpage-read-", dir=out.parent) as temporary:
        stage = Path(temporary) / "result"
        stage.mkdir()
        for position, work in enumerate(tasks):
            if position:
                validate_queue(folder, manifest, site, market, language)
            result = stage / work["id"]
            command = [sys.executable, str(script), "architecture-page", "--source", paths["onpage_source"],
                       "--page-id", work["id"], "--keyword-map", paths["keyword_map"], "--library", paths["keyword_library"],
                       "--market", work["market"], "--language", work["language"], "--out", str(result)]
            subprocess.run(command, check=True)
            received = read_json(result / "architecture-page.json")
            page = received["page"]
            check(page["id"] == work["id"] and page["url"] == work["url"] and
                  page["primary_keyword"] == work["page_primary_keyword"] and
                  page.get("primary_keyword_id", work["page_primary_keyword_id"]) == work["page_primary_keyword_id"] and
                  received["project"]["site_url"] == site and same_scope(page, work),
                  f"On-page 读回的页面 {work['id']} 与已验证任务不匹配")
            expected = {}
            for g in work["briefs"]:
                for kid, word in g["words"]:
                    role = "primary" if kid == work["page_primary_keyword_id"] else "supporting"
                    expected[kid] = (word, role, g["id"], g["module_id"], g["module_name"], g["module_content"])
            assigned = received["planning_inputs"]["assigned_rows"]
            values = ("keyword", "role", "group_id", "module_id", "module_name", "module_content")
            actual = {r["keyword_id"]:tuple(r[k] for k in values) for r in assigned}
            check(len(actual) == len(assigned) and actual == expected, f"{work['id']} 的 On-page 读回关键词与模块不一致")
        json_file(stage / "handoff-receipt.json",
                  dict(handoff_version=VERSION, workbench_version=manifest["workbench_version"],
                       revision=manifest["revision"], fingerprint=manifest["fingerprint"],
                       choices_version=manifest["choices_version"], site=site, market=market, language=language, tasks=tasks))
        check(not out.exists(), "输出目录已存在，请选择新目录")
        stage.rename(out)
    return [r["id"] for r in tasks]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workbench", type=Path, required=True)
    parser.add_argument("--tasks", type=Path, required=True)
    parser.add_argument("--site", required=True)
    parser.add_argument("--market", required=True)
    parser.add_argument("--language", required=True)
    parser.add_argument("--onpage-script", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        ids = read_onpage(args.workbench.resolve(), read_json(args.tasks), args.site, args.market, args.language,
                          args.onpage_script.resolve(), args.out.resolve())
        print("On-page 已读取：" + "、".join(ids))
    except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError) as exc:
        print(f"交接已停止。{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
