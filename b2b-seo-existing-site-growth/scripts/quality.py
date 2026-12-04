"""Cross-check semantic aliases, archived evidence and page module bindings."""

import re
from collections import defaultdict

from growth_io import check, normalize, url_key

ARCHIVED = {"excluded", "reserve"}
RELATED = {"related_commercial", "related_knowledge"}
PEER_ROLES = RELATED | {"supply_chain", "unrelated"}


def analysis_phrase(term):
    """Search separators can inform intent. They do not change the keyword ID."""
    return " ".join(re.sub(r"(?<=\w)\+(?=\w)", " ", normalize(term)).split())


def inspect_quality(words, labels, rankings, top, review):
    quality = review.get("quality", {})
    top_keys = {url_key(r["url"]) for r in top}
    role_index = {}
    for peer in quality.get("peer_roles", []):
        key = url_key(peer["url"])
        check(key not in role_index and peer["role"] in PEER_ROLES and peer.get("evidence"), "Invalid competitor role evidence")
        role_index[key] = peer
    placements = {p["group_id"]: p for p in review.get("placements", [])}
    catalog = defaultdict(list)
    for row in rankings:
        key = url_key(row["url"])
        peer = role_index.get(key)
        if peer:
            catalog[row["keyword_id"]].append(dict(row, role=peer["role"], evidence=peer["evidence"],
                                                   top_pages=key in top_keys))
    arch = quality.get("archive_reviews", {})
    check(set(arch) <= words.keys(), "Archive review has unknown keyword ID")
    exceptions = []
    issues = []
    for kid, label in labels.items():
        if label["state"] not in ARCHIVED:
            continue
        relevant = [e for e in catalog[kid] if e["role"] in RELATED]
        if relevant:
            decision = arch.get(kid, {})
            accepted = decision.get("reason") and decision.get("evidence")
            exceptions.append(dict(keyword_id=kid, keyword=words[kid]["keyword"], state=label["state"],
                                   group_id=label["group_id"], related=relevant, reviewed=bool(accepted),
                                   reason=decision.get("reason", ""), evidence=decision.get("evidence", "")))
            if not accepted:
                issues.append(f"{label['group_id']} {kid} 有相关同行排名，缺少归档复核")
    families = []
    member_family = {}
    for family in quality.get("families", []):
        name = family["id"]
        pattern = re.compile(family["pattern"], re.I)
        records = [dict(keyword_id=k, keyword=w["keyword"], group_id=labels[k]["group_id"],
                        state=labels[k]["state"], target=placements.get(labels[k]["group_id"], {}).get("page_id", ""))
                   for k, w in words.items() if pattern.fullmatch(analysis_phrase(w["norm"]))]
        if not records:
            continue
        for member in records:
            kid = member["keyword_id"]
            check(kid not in member_family, f"Overlapping reviewed synonym families: {kid}")
            member_family[kid] = name
        distinct = {(x["group_id"], x["state"], x["target"]) for x in records}
        # Rule review and individual review are equivalent if their semantic decision is the same.
        decisions = {(g, "reviewed" if s in {"semantic", "reviewed_rule"} else s, t) for g, s, t in distinct}
        split = family.get("split_evidence", "")
        if len(decisions) > 1 and not split:
            issues.append(f"{name} 同义词去向分裂且缺证据")
        families.append(dict(family_id=name, english_topic=family["english_topic"], members=records,
                             consistent=len(decisions) == 1, split_evidence=split))
    return catalog, families, member_family, exceptions, issues


def bind_modules(opportunities, page_actions):
    modules = {}
    for group in opportunities:
        if group["action"] not in page_actions:
            continue
        pid = group["page_id"]
        module_id = group.get("module_id") or "growth-" + group["id"].lower()
        module_name = group.get("module_name") or group["title"]
        content = group.get("module_content") or group["next_action"]
        check(bool(pid and module_id and module_name and content), f"Missing page module instructions: {group['id']}")
        module = dict(module_id=module_id, module_name=module_name, module_content=content,
                      module_state=group.get("module_state", "拟新增或优化章节"))
        prior = modules.setdefault((pid, module_id), module)
        check(prior == module, f"Conflicting module brief: {pid}/{module_id}")
        group.update(module)
    return modules
