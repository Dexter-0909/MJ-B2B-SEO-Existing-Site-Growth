"""Publish the single workbench and the On-page CSV handoff."""

import shutil
from collections import defaultdict
from pathlib import Path

from growth_io import check, csv_file, index_by, json_file, url_key


def render(stage, cfg, summary, views, scope, pages, history, blocked, performance, receipts):
    assets = Path(__file__).resolve().parent.parent / "assets"
    for name in ("index.html", "workbench.css", "workbench.js"):
        shutil.copyfile(assets / name, stage / name)
    words = {r["keyword_id"]: r["keyword"] for r in views["keyword-analysis"]}
    updates, articles = defaultdict(list), defaultdict(list)
    for g in views["existing-updates"]:
        if g["id"] not in blocked:
            target = articles if g["action"] == "update_content" else updates
            target[g["page_id"]].append(g)
    audit_ids = {p.get("audit_page_id"): p["page_id"] for p in pages if p.get("audit_page_id")}
    known = {p["page_id"] for p in pages}
    performance_by_url = {url_key(x["url"]): x for x in performance}
    receipts_by_page = index_by(receipts, "page_id")
    for p in receipts:
        check(p["page_id"] in known and p.get("evidence") and p.get("recorded_at"), "Incomplete published optimization evidence")
    allocated = index_by((x for x in views["effective-keywords"] if x["action"] in {"reuse","update","section","update_content"}), "page_id")
    retained_groups = index_by((g for g in views["opportunities"]
                                if g["action"] == "reuse" and g["id"] not in blocked), "page_id")

    def project_page(p, groups):
        title = p.get("name") or p.get("title")
        if not title:
            endpoint = p["url"].split("://", 1)[-1].partition("/")[2].strip("/")
            title = endpoint.rsplit("/", 1)[-1].removesuffix(".html").replace("-", " ").title() or "首页"
        parent = p.get("parent_id") or audit_ids.get(p.get("parent_audit_page_id"), "")
        results = allocated[p["page_id"]]
        primary = next((x for x in results if x["keyword_role"] == "primary"), {})
        return dict(id=p["page_id"], title=title, url=p["url"], parent_id=parent if parent in known and parent != p["page_id"] else "",
                    type=p.get("page_type", ""), role=p.get("role_summary", ""),
                    protection=p.get("protection_status", ""), groups=groups, current_status="现站已核对",
                    plan_kind="existing", action="update_content" if p.get("page_type") == "article" and groups else
                    ("update" if groups else "reuse"), priorities=[g["priority"] for g in groups],
                    keyword_count=len(results), primary=[x["keyword"] for x in results if x["keyword_role"]=="primary"],
                    page_primary_keyword_id=primary.get("keyword_id", ""),
                    secondary=[x["keyword"] for x in results if x["keyword_role"]=="supporting"],
                    performance=performance_by_url.get(url_key(p["url"]), {}).get("summary", ""),
                    receipts=receipts_by_page[p["page_id"]],
                    reason="" if groups else "保留已核原地址。现有规划未记录单独增长改动。")

    def short(group):
        keys = ("id", "title", "priority", "buyer_need", "next_action", "coverage", "remaining_need", "required_materials",
                "independent_value", "decision_reason", "page_evidence", "delivery_check", "primary_keyword",
                "candidate_url", "action", "page_type", "page_url", "ready_evidence", "english_topic",
                "module_id", "module_name", "module_content", "module_state", "intent")
        return {**{k: group.get(k, "") for k in keys},
                "words": [[kid, words[kid]] for kid in group["keyword_ids"]],
                "peers": [[x["url"], x["page_review"]] for x in group["reviewed_peers"]],
                "blocked": group["id"] in blocked}

    plans = [project_page(p, [short(g) for g in [*updates[p["page_id"]], *articles[p["page_id"]]]]) for p in pages]
    plans_by_id = {p["id"]: p for p in plans}
    for p in plans:
        p["parent_name"] = plans_by_id.get(p["parent_id"], {}).get("title", "")
        if p["groups"] and retained_groups[p["id"]]:
            p["handoff_groups"] = [*p["groups"], *(short(g) for g in retained_groups[p["id"]])]
    for g in [*views["commercial-pages"], *(x for x in views["content-plan"] if x["action"] == "new_content")]:
        parent = g.get("parent_page_id", "")
        plans.append(dict(short(g), plan_kind="candidate", url="", current_status="尚未建页",
                          type=g.get("page_type", ""), groups=[short(g)], parent_id=parent,
                          parent_name=plans_by_id.get(parent, {}).get("title", ""),
                          keyword_count=g["keyword_count"], primary=[g["primary_keyword"]],
                          secondary=g["secondary_keywords"], protection="候选路径已通过原址冲突检查",
                          title=g["title"], role=g["buyer_need"], priorities=[g["priority"]], receipts=[]))
    for p in plans:
        p["search_intents"] = list(dict.fromkeys(g["intent"] for g in p["groups"] if g["intent"]))
        p["optimization"] = [g["next_action"] for g in p["groups"] if g["next_action"]]
        if p["plan_kind"] == "candidate":
            p["reason"] = p["decision_reason"]
    check(len({p["id"] for p in plans}) == len(plans), "Page and candidate IDs overlap")
    questions = [{k: row[k] for k in ("id", "question", "evidence", "options", "pending", "examples", "keyword_count")}
                 for row in views["business-questions"]]
    research = [{k: x.get(k, "") for k in ("group_id", "title", "priority", "keyword_count", "missing_evidence",
                                           "examples", "method", "success_criterion")} for x in views["intent-research"]]
    json_file(stage / "workbench-data.json", dict(
        project=cfg["site"], market=cfg["market"], language=cfg["language"], revision=scope["revision"],
        fingerprint=scope["fingerprint"], summary=summary,
        scope={k: v for k, v in scope.items() if k != "members"},
        plans=plans, questions=questions, research=research,
        groups=[{**{k: x.get(k, "") for k in ("id", "title", "intent", "coverage", "priority", "keyword_count", "action",
                                            "buyer_need", "remaining_need", "keyword_ranking_count", "linked_top_pages",
                                            "page_url","candidate_url","secondary_keywords","primary_keyword")},
                 "english_topic": x.get("english_topic") or x["primary_keyword"],
                 "page_name": plans_by_id.get(x.get("page_id"), {}).get("title", "")}
                for x in views["opportunities"]],
        gaps=[{k: g[k] for k in ("group_id", "url", "page_review")} | {
            "rank_rows": len(g["same_query"]), "top_rows": len(g["page_only"])} for g in views["competitor-gaps"]],
        history=[{k: r.get(k, "") for k in ("original_url", "final_url", "protection_status", "protection_reason")}
                 for r in history],
    ))
    ids = {x["keyword_id"] for x in views["effective-keywords"]}
    plan_ids = {p["id"]: p for p in plans}
    all_words = [dict(x, effective=x["keyword_id"] in ids,
                      target_page_name=(plan_ids.get(x["group_id"], {}) if x["action"] in {"conditional_commercial","new_content","new_commercial"}
                                        else plan_ids.get(x["page_id"], {})).get("title", ""),
                      source_files=sorted({s["file"] for s in scope["sources"] if any(ref.startswith(s["id"]+":record:")
                                                                                     for ref in x["source_refs"])}))
                 for x in views["keyword-analysis"]]
    json_file(stage / "keyword-library.json", all_words)
    csv_file(stage / "page-planning.csv", ["id", "title", "plan_kind", "type", "url", "candidate_url", "parent_id",
              "parent_name", "role", "primary", "secondary", "keyword_count", "search_intents", "performance", "action", "optimization", "current_status",
              "priorities", "protection", "reason", "groups", "receipts"], plans)
    handoff = stage / "onpage"
    handoff.mkdir()
    handoff_pages, modules = [], []
    for p in plans:
        groups = p.get("handoff_groups", p["groups"])
        if p["plan_kind"] != "existing" or not groups:
            continue
        handoff_pages.append(dict(id=p["id"], name=p["title"], url=p["url"], page_type=p["type"],
                                  market=cfg["market"], language=cfg["language"], parent_id=p["parent_id"],
                                  objective=p["role"] or groups[0]["buyer_need"], page_action="revise",
                                  boundary="保留原网址，沿本版单页规划执行", primary_keyword=" / ".join(p["primary"]),
                                  primary_keyword_id=p["page_primary_keyword_id"]))
        seen_modules = set()
        for n, g in enumerate(groups, 1):
            if g["module_id"] in seen_modules:
                continue
            seen_modules.add(g["module_id"])
            modules.append(dict(page_id=p["id"], module_id=g["module_id"], order=n, name=g["module_name"], content=g["module_content"],
                                buyer_question=g["buyer_need"], required_facts=g["required_materials"],
                                market=cfg["market"], language=cfg["language"]))
    ids = {p["id"] for p in handoff_pages}
    csv_file(handoff / "pages.csv", ["id", "name", "url", "page_type", "market", "language", "parent_id", "objective",
                                    "page_action", "boundary", "primary_keyword_id", "primary_keyword"], handoff_pages)
    csv_file(handoff / "content-modules.csv", ["page_id", "module_id", "order", "name", "content", "buyer_question",
                                               "required_facts", "market", "language"], modules)
    csv_file(handoff / "keyword-page-map.csv", ["keyword_id", "keyword", "owner_page_id", "group_id", "target_url",
                                               "market", "language", "source_refs", "role", "module_id", "module_name",
                                               "module_content"], (
        dict(x, owner_page_id=x["page_id"], target_url=x["page_url"], role=x["keyword_role"])
        for x in views["effective-keywords"] if x["page_id"] in ids and x["action"] in {"reuse","update","section","update_content"}
    ))
    csv_file(handoff / "library.csv", ["keyword_id", "keyword_original", "market", "language"], (
        dict(x, keyword_original=x["keyword"]) for x in views["keyword-analysis"]
    ))
    json_file(handoff / "architecture-plan.json", {"project": dict(name=scope["revision"], site_url=cfg["site"],
              market=cfg["market"], language=cfg["language"], mode="real")})
    json_file(handoff / "validation.json", {"research_complete": summary["status"] == "complete"})
