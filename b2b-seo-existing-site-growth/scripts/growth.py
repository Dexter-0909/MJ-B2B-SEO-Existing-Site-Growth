"""Prepare, validate and publish an existing-site growth planning snapshot."""

import argparse
import hashlib
import json
import re
import sys
import tempfile
from collections import Counter
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from growth_io import (audit_inventory, check, csv_file, index_by, intake, json_file, keyed, normalize,
                       path_at, read_csv, read_json, scope_snapshot, stats, url_key)
from growth_view import render
from quality import RELATED, bind_modules, inspect_quality

STATES = {"semantic", "reviewed_rule", "intent_research", "business_confirmation", "unanalyzed", "excluded", "reserve"}
REVIEWED = {"semantic", "reviewed_rule", "business_confirmation", "excluded", "reserve"}
ACTIONS = {"reuse", "update", "section", "new_commercial", "conditional_commercial", "new_content",
           "update_content", "business_confirmation", "research", "reserve", "exclude"}
READY = {"reuse", "update", "section", "new_commercial", "new_content", "update_content"}
PAGE_ACTIONS = {"reuse", "update", "section", "update_content"}
NEW = {"new_commercial", "conditional_commercial", "new_content"}
GROUP_ACTIONS = READY | {"conditional_commercial", "business_confirmation"}
REVIEW_TASK_FIELDS = {"task", "method", "success_criterion", "missing_evidence"}
LABELS = {
    "opportunities": "SEO 增长机会总览", "effective-keywords": "可执行有效关键词库",
    "commercial-pages": "新增商业页面机会", "content-plan": "新增内容与博客计划",
    "existing-updates": "现有页面更新机会", "business-questions": "企业业务确认",
    "intent-research": "搜索意图专项研究", "archive": "无效及储备词归档",
    "coverage-by-stage": "关键词分析完成度", "execution-tasks": "可执行任务",
    "keyword-analysis": "全量关键词分析", "competitor-gaps": "竞品页面差距",
    "high-value-keywords": "高价值关键词专项",
}


def present(record, fields):
    return all(record.get(k) for k in fields)


def choose_metric(word, metric):
    rows = [x for x in word["observations"] if x["role"] == "keyword_scope" and x[metric] is not None]
    if rows:
        chosen = max(rows, key=lambda x: (x["date"], x["kind"] == "keywords", x["source_ref"]))
        return chosen[metric], chosen["source_ref"]
    return None, ""


def config_history(cfg, config, words):
    result = {}
    for name, filename in cfg.get("history", {}).items():
        result[name] = keyed(read_csv(path_at(config, filename)), "keyword_id")
        check(set(result[name]) <= words.keys(), f"Historical rows have unknown keyword IDs: {name}")
    return result


def prepare(stage, cfg, words, raw, registry, history, batch_size):
    json_file(stage / "source-register.json", registry)
    json_file(stage / "scope.json", {k: cfg[k] for k in ("site", "market", "language")})
    with (stage / "raw-observations.jsonl").open("w", encoding="utf-8") as stream:
        for row in raw:
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")
    csv_file(stage / "word-frequency.csv", ["term", "distinct_query_count"], stats(words))
    seeds = []
    priority = set(cfg.get("priority_history_categories", []))
    for kid, word in words.items():
        v, _ = choose_metric(word, "volume")
        kd, _ = choose_metric(word, "kd")
        old = next((label for table in history.values() if (label := table.get(kid, {}).get("category"))), "")
        seeds.append(dict(keyword_id=kid, keyword=word["keyword"], volume=v, kd=kd, history_category=old,
                          rank_observations=sum(o["kind"] == "rankings" for o in word["observations"]),
                          source_refs=[o["source_ref"] for o in word["observations"]]))
    seeds.sort(key=lambda x: (x["history_category"] not in priority, -x["rank_observations"],
                              -(x["volume"] or 0), x["keyword_id"]))
    folder = stage / "batches"
    folder.mkdir()
    for start in range(0, len(seeds), batch_size):
        batch = seeds[start:start + batch_size]
        csv_file(folder / f"{start // batch_size + 1:03}.csv", list(batch[0]), batch)
    return {row["keyword_id"]: n // batch_size + 1 for n, row in enumerate(seeds)}


def classify(words, review):
    groups = keyed(review.get("groups", []), "id")
    rules = keyed(review.get("rules", []), "id")
    overrides = keyed(review.get("overrides", []), "keyword_id")
    check(set(overrides) <= words.keys(), "Overrides contain unknown keyword IDs")
    compiled = []
    for rid, rule in rules.items():
        check(rule["state"] in STATES - {"semantic", "unanalyzed"}, f"Invalid rule state: {rid}")
        check(present(rule, ["pattern", "reason", "reviewed_by", "evidence", "group_id"]), f"Incomplete reviewed rule: {rid}")
        compiled.append((rid, rule, re.compile(rule["pattern"], re.IGNORECASE), re.compile(rule["except"], re.I)
                         if rule.get("except") else None))
    output, overlaps, exceptions = {}, [], []
    for kid, word in words.items():
        q = word["norm"]
        matching = []
        for rid, rule, pattern, exception in compiled:
            if pattern.search(q):
                if exception and exception.search(q):
                    exceptions.append(dict(keyword_id=kid, keyword=word["keyword"], rule_id=rid))
                else:
                    matching.append((rid, rule))
        rid, first = matching[0] if matching else ("", {})
        if len(matching) > 1 or kid in overrides:
            overlaps.append(dict(keyword_id=kid, keyword=word["keyword"], winning_rule=rid,
                                 other_rules=[x[0] for x in matching[1:]], overridden=kid in overrides))
        if kid in overrides:
            first = overrides[kid]
            check(first["state"] in STATES and present(first, ["reason", "reviewed_by", "evidence"]),
                  f"Incomplete explicit judgment: {kid}")
            rid = ""
        gid = first.get("group_id", "")
        check((gid in groups) if first.get("state", "unanalyzed") != "unanalyzed" else not gid,
              f"Missing or invalid group {gid}: {kid}")
        output[kid] = dict(state=first.get("state", "unanalyzed"), group_id=gid, rule_id=rid,
                           reason=first.get("reason", "尚未完成语义判断，继续审阅本批。"),
                           semantic_evidence=first.get("evidence", ""), reviewed_by=first.get("reviewed_by", ""))
    return groups, rules, output, overlaps, exceptions


def placements_for(review, groups, cfg, pages, protected):
    placements = keyed(review.get("placements", []), "group_id")
    check(set(placements) <= groups.keys(), "Placement group not defined")
    candidates = set()
    for gid, rule in placements.items():
        action = rule["action"]
        check(action in ACTIONS, f"Unknown placement action: {gid}")
        pid = rule.get("page_id", "")
        check(not pid or pid in pages, f"Unknown existing page: {gid}/{pid}")
        if action in PAGE_ACTIONS:
            check(pid and rule.get("page_evidence") and rule.get("coverage") in {"full", "partial"},
                  f"Existing placement needs observed coverage: {gid}")
        if action in NEW:
            candidate = rule.get("candidate_url", "")
            check(candidate and rule.get("independent_value") and rule.get("page_type"), f"Missing candidate brief: {gid}")
            candidate_url = urljoin(cfg["site"], candidate)
            key = url_key(candidate_url)
            check(candidate.startswith("/") and not candidate.startswith("//") and not urlsplit(candidate_url).fragment
                  and not key[-1] and key[1] == url_key(cfg["site"])[1]
                  and key not in protected and key not in candidates,
                  f"Candidate URL conflicts with existing/history/another candidate: {gid}")
            candidates.add(key)
            if action in {"new_commercial", "new_content"}:
                check(rule.get("ready_evidence"), f"Ready page requires checked evidence: {gid}")
        if pid and action not in PAGE_ACTIONS:
            check(rule.get("page_evidence") and rule.get("coverage") in {"full", "partial", "none"},
                  f"Existing comparison needs evidence: {gid}")
        if rule.get("coverage") == "partial":
            check(rule.get("remaining_need"), f"Partial coverage needs a remaining buyer demand: {gid}")
        check(rule.get("decision_reason") and rule.get("next_action"), f"Incomplete recommendation: {gid}")
    return placements


def eligibility(question, answer, members):
    if not answer:
        return set(), set()
    status = answer.get("status")
    check(status in {"confirmed", "unavailable", "partial"} and present(answer, ["evidence", "date", "summary"]),
          f"Invalid answer: {question}")
    if status == "partial":
        yes, no = set(answer.get("confirmed_ids", [])), set(answer.get("unavailable_ids", []))
        check((yes or no) and yes.isdisjoint(no) and (yes | no) <= members, f"Invalid partial scope: {question}")
        return yes, no
    return (members, set()) if status == "confirmed" else (set(), members)


def resolve_business(groups, placements, labels, review, answers):
    definitions = keyed(review.get("business_questions", []), "id")
    treatment = {}
    rows = []
    seen = set()
    grouped_labels = index_by(labels.values(), "group_id")
    check(set(answers) <= definitions.keys(), "Answer refers to an unknown business question")
    for qid, q in definitions.items():
        gids = q["group_ids"]
        check(gids and set(gids) <= groups.keys() and not seen.intersection(gids)
              and present(q, ["question", "evidence", "options"]), f"Incomplete or overlapping business question: {qid}")
        seen.update(gids)
        members = {x["keyword_id"] for gid in gids for x in grouped_labels[gid]}
        if not members:
            check(qid not in answers, f"Question has no classified members: {qid}")
            continue
        answer = answers.get(qid)
        yes, no = eligibility(qid, answer, members)
        for kid in members:
            treatment[kid] = (qid, "confirmed" if kid in yes else "unavailable" if kid in no else "pending")
        rows.append(dict(q, keyword_count=len(members), keyword_ids=sorted(members), confirmed=len(yes),
                         unavailable=len(no), pending=len(members - yes - no), answer=answer or {},
                         page_opportunities=[placements[g].get("candidate_url") or placements[g].get("page_id") or groups[g]["title"]
                                             for g in gids if g in placements]))
    return rows, treatment


def group_work(words, labels, groups, placements, pages, rankings, top, treatment):
    grouped = index_by(labels.values(), "group_id")
    rankings_by_id = index_by(rankings, "keyword_id")
    top_by_url = {}
    for item in top:
        top_by_url.setdefault(url_key(item["url"]), []).append(item)
    rows, research, gap_rows, errors = [], [], [], []
    for gid, group in groups.items():
        members = grouped[gid]
        if not members:
            continue
        check(present(group, ["title", "dimension", "entity", "intent", "buyer_need", "fit", "evidence"]),
              f"Missing entity/intent evidence: {gid}")
        ids = [x["keyword_id"] for x in members]
        placement = placements.get(gid, {})
        pid = placement.get("page_id", "")
        action = placement.get("action", "research")
        check((action != "exclude" or all(x["state"] == "excluded" for x in members))
              and (action != "reserve" or all(x["state"] == "reserve" for x in members)),
              f"Archive action conflicts with keyword state: {gid}")
        group_states = Counter(x["state"] for x in members)
        all_no = all(treatment.get(k, ("", ""))[1] == "unavailable" for k in ids)
        all_yes = all(treatment.get(k, ("", ""))[1] == "confirmed" for k in ids)
        if all_no:
            action = "exclude"
        elif all_yes and action in {"conditional_commercial", "business_confirmation"}:
            action = "research"
        if any(x["state"] == "business_confirmation" and x["keyword_id"] not in treatment for x in members):
            errors.append(f"{gid} 缺企业确认事项")
        if action in {"business_confirmation", "conditional_commercial"} and any(k not in treatment for k in ids):
            errors.append(f"{gid} 条件机会缺企业确认事项")
        specialist = group.get("specialist", {})
        need_research = bool(group_states["intent_research"] or action == "research")
        if need_research and not present(specialist, REVIEW_TASK_FIELDS):
            errors.append(f"{gid} 缺具体待证资料和组级解决方式")
        if need_research and group.get("priority") not in {"P0", "P1"}:
            errors.append(f"{gid} 补高价值或拆页冲突依据，低优先级放入储备")
        if action in GROUP_ACTIONS and not placement:
            errors.append(f"{gid} 缺页面处理决定")
        has_business_gate = group_states["business_confirmation"] or any(k in treatment for k in ids)
        if action in READY and has_business_gate and not all_yes:
            errors.append(f"{gid} 仍有供货确认项，需拆分已确认范围")
        if action in READY and group_states["intent_research"]:
            errors.append(f"{gid} 包含未解决意图，请拆分后再派工")
        if action in READY and group.get("fit") not in {"core", "adjacent"}:
            errors.append(f"{gid} 缺明确企业范围")
        if any(x["high_value"] for x in members) and not (placement.get("decision_reason")
                or present(specialist, REVIEW_TASK_FIELDS)):
            errors.append(f"{gid} 缺高价值处理决定")
        metric_rows = []
        for kid in ids:
            vol, _ = choose_metric(words[kid], "volume")
            kd, _ = choose_metric(words[kid], "kd")
            metric_rows.append((kid, vol, kd))
        candidates = {normalize(x): n for n, x in enumerate(group.get("preferred_terms", []))}
        order = sorted(ids, key=lambda k: (candidates.get(words[k]["norm"], len(candidates)),
                                            len(words[k]["norm"]), words[k]["norm"], k))
        if group.get("preferred_terms") and not any(words[k]["norm"] in candidates for k in ids):
            errors.append(f"{gid} 首选词均不在本组，需核对组边界")
        peers = {}
        for kid in ids:
            for item in rankings_by_id[kid]:
                key = url_key(item["url"])
                entry = peers.setdefault(key, dict(url=item["url"], same_query=[], page_only=[], page_review=""))
                entry["same_query"].append(dict(item, keyword=words[kid]["keyword"]))
        for peer in group.get("peer_pages", []):
            key = url_key(peer["url"])
            check(key[0] in {"https", "http"} and key[1] and peer.get("evidence"), f"Incomplete competitor evidence: {gid}")
            entry = peers.setdefault(key, dict(url=peer["url"], same_query=[], page_only=[], page_review=""))
            entry["page_review"] = peer["evidence"]
        for key, entry in peers.items():
            entry["page_only"] = top_by_url.get(key, [])
            gap_rows.append(dict(group_id=gid, **entry))
        if need_research and present(specialist, REVIEW_TASK_FIELDS):
            research.append(dict(group_id=gid, title=group["title"], priority=group.get("priority", "P2"),
                                 keyword_count=len(ids), keyword_ids=ids, examples=[words[k]["keyword"] for k in order[:6]],
                                 status="待核",
                                 **specialist))
        brief = {**group, **{k: v for k, v in placement.items() if k != "group_id"}}
        rows.append(dict(brief, action=action,
                         open_business_count=sum(treatment.get(k, ("", ""))[1] == "pending" for k in ids),
                         page_url=pages.get(pid, {}).get("url", ""), page_id=pid,
                         protection=pages.get(pid, {}).get("protection_status", ""),
                         primary_keyword_id=order[0], primary_keyword=words[order[0]]["keyword"],
                         secondary_keywords=[words[k]["keyword"] for k in order[1:9]], keyword_ids=ids,
                         keyword_count=len(ids), keyword_volume_covered=sum(v is not None for _, v, _ in metric_rows),
                         keyword_kd_covered=sum(k is not None for _, _, k in metric_rows),
                         volume_range=[min(vv), max(vv)] if (vv := [v for _, v, _ in metric_rows if v is not None]) else [],
                         kd_range=[min(kk), max(kk)] if (kk := [k for _, _, k in metric_rows if k is not None]) else [],
                         metric_sources=sorted({ref for kid in ids for metric in ("volume", "kd")
                                                if (ref := choose_metric(words[kid], metric)[1])}),
                         peer_url_count=len(peers), linked_top_pages=sum(bool(x["page_only"]) for x in peers.values()),
                         reviewed_peers=[x for x in peers.values() if x["page_review"]],
                         keyword_ranking_count=sum(len(x["same_query"]) for x in peers.values()),
                         high_value_count=sum(x["high_value"] for x in members), states=dict(group_states)))
    return rows, research, gap_rows, errors


def build(stage, config, cfg, words, raw, rankings, top, registry, history, batches, review, answers, scope):
    pages, protected_rows, materials, protected = audit_inventory(cfg, config)
    groups, rules, labels, overlaps, exceptions = classify(words, review)
    peer_catalog, families, family_for, archive_conflicts, quality_issues = inspect_quality(words, labels, rankings, top, review)
    placements = placements_for(review, groups, cfg, pages, protected)
    priority_history = set(cfg.get("priority_history_categories", []))
    ranked_ids = {x["keyword_id"] for x in rankings if x["position"] is not None and 0 < x["position"] <= 30}
    observed_ids = {o["keyword_id"] for o in raw if o["role"] == "keyword_scope"
                    and (o.get("volume") or 0) >= cfg.get("demand_review_threshold", 1000)}
    purchase = re.compile(review.get("purchase_expression", r"\b(?:supplier|manufacturer|wholesale|factory)\b"), re.I)
    for kid, item in labels.items():
        group = groups.get(item["group_id"], {})
        tags = [f"{key}={row.get('category') or row.get('disposition')}" for key, table in history.items()
                if (row := table.get(kid, {})) and (row.get("category") or row.get("disposition"))]
        tags_priority = any(table.get(kid, {}).get("category") in priority_history for table in history.values())
        high = (tags_priority or any(x["role"] in RELATED for x in peer_catalog[kid]) or group.get("priority") == "P0" or
            (group.get("fit") in {"core", "adjacent"} and
             (kid in ranked_ids or kid in observed_ids or bool(purchase.search(words[kid]["norm"])))))
        item.update(keyword_id=kid, high_value=high, history=" | ".join(tags), batch=batches[kid])
    qrows, treatment = resolve_business(groups, placements, labels, review, answers)
    opps, research, gaps, errors = group_work(words, labels, groups, placements, pages, rankings, top, treatment)
    errors.extend(quality_issues)
    bind_modules(opps, PAGE_ACTIONS)
    blocked_groups = {error.split(" ", 1)[0] for error in errors}
    by_group = keyed(opps, "id")
    specialist_ids = {x["group_id"] for x in research}
    rows = []
    archived_decisions = {x["keyword_id"]: x for x in archive_conflicts if x["reviewed"]}
    for kid, word in words.items():
        item = labels[kid]
        group = by_group.get(item["group_id"], {})
        action = group.get("action", "unreviewed")
        question, business = treatment.get(kid, ("", ""))
        if business == "unavailable":
            action = "exclude"
        elif business == "confirmed" and action in {"business_confirmation", "conditional_commercial"}:
            action = "research"
        v, vref = choose_metric(word, "volume")
        kd, kdref = choose_metric(word, "kd")
        cpc, cpcref = choose_metric(word, "cpc")
        archived = archived_decisions.get(kid, {})
        target = (urljoin(cfg["site"], group["candidate_url"]) if action in NEW and group.get("candidate_url")
                  else group.get("page_url", ""))
        row = dict(item, keyword=word["keyword"], market=word["market"], language=word["language"],
                   entity=group.get("entity", ""), dimension=group.get("dimension", ""), intent=group.get("intent", ""),
                   fit=group.get("fit", ""), action=action, page_id=group.get("page_id", ""),
                   page_url=group.get("page_url", ""), coverage=group.get("coverage", ""),
                   remaining_need=group.get("remaining_need", ""), question_id=question, business_status=business,
                   family_id=family_for.get(kid, ""), group_title=group.get("title", ""),
                   group_english=group.get("english_topic") or group.get("primary_keyword", ""),
                   target_url=target, target_page_name=(group["title"] if action in NEW else pages.get(group.get("page_id", ""), {}).get("name", "")),
                   module_id=group.get("module_id", "") if action in PAGE_ACTIONS else "",
                   module_name=group.get("module_name", "") if action in PAGE_ACTIONS else "",
                   module_content=group.get("module_content", "") if action in PAGE_ACTIONS else "",
                   keyword_role=("primary" if kid == group.get("primary_keyword_id") and action in {"update","new_commercial","new_content","update_content"} else "supporting")
                   if action in READY else "",
                   volume=v, volume_ref=vref, kd=kd, kd_ref=kdref, cpc=cpc, cpc_ref=cpcref,
                   source_refs=[o["source_ref"] for o in word["observations"]],
                   competitor_roles=peer_catalog[kid], archive_review_reason=archived.get("reason", ""),
                   archive_review_evidence=archived.get("evidence", ""),
                   specialist_task=(group.get("specialist") or {}).get("task", ""),
                   specialist_finding=(group.get("specialist") or {}).get("finding", ""))
        rows.append(row)
    ranking_by_keyword = index_by(rankings, "keyword_id")
    for row in rows:
        row["ranking_refs"] = [x["source_ref"] for x in ranking_by_keyword[row["keyword_id"]]]
    for pid, page_rows in index_by((x for x in rows if x["action"] in PAGE_ACTIONS and x["page_id"]), "page_id").items():
        topics = [x for x in page_rows if x["keyword_role"] == "primary"]
        pinned = pages[pid].get("primary_keyword_id", "")
        original = next((x for x in page_rows if x["keyword_id"] == pinned and x["action"] != "section"), None)
        winner = original or min(topics, key=lambda x: (by_group[x["group_id"]].get("priority", "P2"),
                                                        -len(by_group[x["group_id"]]["keyword_ids"]), x["keyword_id"]),
                                 default=None)
        for x in page_rows:
            x["keyword_role"] = "primary" if x is winner else "supporting"
    for q in qrows:
        q["examples"] = [words[k]["keyword"] for k in sorted(q["keyword_ids"], key=lambda k: words[k]["norm"])[:8]]
    counts = Counter(x["state"] for x in rows)
    open_high = sum(x["high_value"] and (x["state"] == "unanalyzed" or
                    x["action"] == "research" and x["group_id"] not in specialist_ids) for x in rows)
    check(len(rows) == len(words), "Missing keyword outcomes")
    gates = [
        dict(stage="数据导入", passed=True, detail=f"{scope['keyword_records']} 条关键词原始记录，{len(words)} 个去重词"),
        dict(stage="词频与来源统计", passed=True, detail="按去重查询计算 1–3 元词组文档频次"),
        dict(stage="初步分类", passed=not counts["unanalyzed"], detail=f"{len(words) - counts['unanalyzed']} 词已有分组或归档判断"),
        dict(stage="语义分析", passed=not counts["unanalyzed"] and not counts["intent_research"],
             detail=f"{sum(counts[k] for k in REVIEWED)} 词使用明确判断，{counts['intent_research']} 词需专项研究，{counts['unanalyzed']} 词未分析"),
        dict(stage="高商业价值分析", passed=not open_high, detail=f"{sum(x['high_value'] for x in rows)} 个标记词，其中 {open_high} 个缺专项判断或任务"),
        dict(stage="页面规划", passed=not errors and not counts["unanalyzed"] and all(x["id"] in placements for x in opps),
             detail="；".join(errors) or f"{sum(x['id'] in placements for x in opps)}/{len(opps)} 个活跃需求组有处理决定"),
        dict(stage="人工验收", passed=present(review.get("acceptance", {}), ["reviewed_by", "date", "evidence"])
             and review["acceptance"].get("approved") is True, detail="需核对规则样本、竞品与页面证据和误分边界"),
    ]
    completed = all(x["passed"] for x in gates)
    summary = dict(version="1.0.4", status="complete" if completed else "draft", keyword_count=len(words),
                   raw_count=scope["keyword_records"], evidence_count=scope["evidence_records"],
                   states=dict(counts), high_value_open=open_high, group_count=len(opps),
                   stage_gates=gates, issues=errors, rankings=len(rankings), top_pages=len(top),
                   protection_rows=len(protected_rows), existing_pages=len(pages),
                   dispositions=dict(Counter(x["action"] for x in rows)), group_dispositions=dict(Counter(x["action"] for x in opps)))
    tasks = []
    for group in opps:
        action = group["action"]
        if action in READY - {"reuse"} and group["id"] not in blocked_groups:
            page_id = group.get("page_id", "")
            tasks.append(dict(task_id=group["id"], priority=group.get("priority", "P2"), task=group["next_action"],
                              action=action, page_id=page_id if action in PAGE_ACTIONS else "",
                              reference_page_id=page_id if action in NEW else "", module_id=group.get("module_id", ""),
                              target=group.get("candidate_url") or group.get("page_url"), status="待确认排期",
                              inputs=group.get("required_materials", ""), acceptance=group.get("delivery_check", "")))
    tasks.sort(key=lambda x: (x["priority"], x["task_id"]))
    active = sorted((x for x in opps if x["action"] not in {"exclude", "reserve"}),
                    key=lambda x: (x["action"] not in READY, x.get("priority", "P2"), x["id"]))
    views = {
        "opportunities": active, "effective-keywords": [x for x in rows if x["action"] in READY
             and x["state"] in REVIEWED and x["group_id"] not in blocked_groups
             and x["business_status"] not in {"pending", "unavailable"}],
        "commercial-pages": [x for x in opps if x["action"] in {"new_commercial", "conditional_commercial"}],
        "content-plan": [x for x in opps if x["action"] in {"new_content", "update_content"}],
        "existing-updates": [x for x in opps if x["action"] in {"update", "section", "update_content"}],
        "business-questions": qrows, "intent-research": research,
        "archive": [x for x in rows if x["action"] in {"exclude", "reserve"}],
        "coverage-by-stage": gates, "execution-tasks": tasks, "keyword-analysis": rows, "competitor-gaps": gaps,
        "high-value-keywords": [x for x in rows if x["high_value"]],
    }
    for name, table in views.items():
        fields = list(dict.fromkeys(k for x in table for k in x)) or ["status"]
        csv_file(stage / f"{name}.csv", fields, table)
    for name, table in {
        "rule-coverage": [dict(x, members=[r["keyword_id"] for r in rows if r["rule_id"] == k],
                               matched=sum(r["rule_id"] == k for r in rows)) for k, x in rules.items()],
        "rule-overlaps": overlaps, "rule-exceptions": exceptions, "history-protection": protected_rows,
        "synonym-audit": families, "archive-evidence-review": archive_conflicts,
        "existing-pages": list(pages.values()), "competitor-rankings": rankings, "competitor-top-pages": top,
        "batch-progress": [dict(batch=n, states=dict(Counter(x["state"] for x in rs)), keyword_count=len(rs))
                           for n, rs in sorted(index_by(rows, "batch").items())],
    }.items():
        csv_file(stage / f"{name}.csv", list(dict.fromkeys(k for x in table for k in x)) or ["status"], table)
    json_file(stage / "validation.json", summary)
    json_file(stage / "review-snapshot.json", review)
    json_file(stage / "business-answers.json", answers)
    json_file(stage / "audit-materials.json", materials)
    json_file(stage / "outcomes.json", rows)
    json_file(stage / "page-briefs.json", opps)
    json_file(stage / "provenance.json", {
        "inputs": {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in [
            config, *(path_at(config, cfg[k]) for k in ("existing_pages", "history_protection", "audit_materials",
                                                       "keyword_ids") if cfg.get(k)),
            *(path_at(config, v) for v in [*cfg.get("history", {}).values(), *cfg.get("architecture_tables", [])])]},
        "keyword_metric_selection": "Latest dated observation in scope, with source tie-break. Unobserved stays null.",
        "top_page_metrics": "URL-level observations. Never allocated to query or added to keyword demand.",
    })
    performance = list(read_csv(path_at(config, cfg["page_performance"]))) if cfg.get("page_performance") else []
    receipts = read_json(path_at(config, cfg["optimization_records"])) if cfg.get("optimization_records") else []
    render(stage, cfg, summary, views, scope, list(pages.values()), protected_rows, blocked_groups, performance, receipts)
    return summary


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("command", choices=["scope", "prepare", "build"])
    cli.add_argument("--inputs", type=Path, required=True)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--review", type=Path)
    cli.add_argument("--answers", type=Path)
    cli.add_argument("--batch-size", type=int, default=200)
    cli.add_argument("--scope", type=Path, help="Approved scope preview")
    cli.add_argument("--previous-scope", type=Path, help="Compare this proposed version with an approved scope")
    cli.add_argument("--carry-from", type=Path, help="Read saved choices from a prior workbench with matching IDs and URLs")
    cli.add_argument("--require-complete", action="store_true")
    args = cli.parse_args()
    try:
        check(1 <= args.batch_size <= 1000, "Invalid batch size")
        config = args.inputs.resolve()
        out = args.out.resolve()
        check(not out.exists(), "Choose a new output directory for this revision")
        cfg, words, raw, rankings, top, registry = intake(config)
        previous = read_json(args.previous_scope) if args.previous_scope else None
        snapshot = scope_snapshot(cfg, words, raw, registry, previous)
        if args.command == "scope":
            with out.open("x", encoding="utf-8") as stream:
                json.dump(snapshot, stream, ensure_ascii=False, indent=2)
            print(json.dumps({k: snapshot[k] for k in ("revision", "keyword_records", "distinct_keywords", "evidence_records")}, ensure_ascii=False))
            return 0
        history = config_history(cfg, config, words)
        if args.command == "build":
            check(args.scope is not None, "Build requires the accepted scope preview")
            accepted = read_json(args.scope)
            check(accepted["fingerprint"] == snapshot["fingerprint"], "Input scope changed; generate and review a new scope version")
            if "delta" in accepted:
                snapshot["delta"] = accepted["delta"]
            check(args.review is not None, "Build requires Codex review JSON")
            review = read_json(args.review)
            answers = read_json(args.answers) if args.answers else {}
        out.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=out.parent, prefix=".growth-") as tmp:
            stage = Path(tmp) / "report"
            stage.mkdir()
            batches = prepare(stage, cfg, words, raw, registry, history, args.batch_size)
            final = {"status": "prepared", "keyword_count": len(words), "batch_count": max(batches.values())}
            if args.command == "build":
                final = build(stage, config, cfg, words, raw, rankings, top, registry, history, batches, review,
                              answers, snapshot)
                if args.carry_from:
                    from workbench import carry_choices
                    final["choice_migration"] = carry_choices(args.carry_from.resolve(), stage)
                    json_file(stage / "validation.json", final)
                json_file(stage / "scope-lock.json", snapshot)
            check(not out.exists(), "Output already exists")
            stage.rename(out)
        print(json.dumps(final, ensure_ascii=False, indent=2))
        return 2 if args.require_complete and final["status"] != "complete" else 0
    except (OSError, ValueError, TypeError, KeyError, re.error) as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
