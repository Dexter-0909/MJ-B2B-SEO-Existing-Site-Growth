"""Lossless keyword intake and scoped evidence joins."""

import csv
import hashlib
import json
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import urljoin, urlsplit


def check(condition, message):
    if not condition:
        raise ValueError(message)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, delimiter="\t" if path.suffix.lower() == ".tsv" else ",")
        check(reader.fieldnames and len(set(reader.fieldnames)) == len(reader.fieldnames), f"Invalid CSV header: {path}")
        for row in reader:
            check(None not in row and None not in row.values(), f"Malformed CSV: {path}:{reader.line_num}")
            yield row


def json_file(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def csv_file(path, fields, rows):
    def cell(value):
        if isinstance(value, (dict, list)):
            value = json.dumps(value, ensure_ascii=False)
        if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
            return "'" + value
        return value

    with path.open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows({key: cell(row.get(key, "")) for key in fields} for row in rows)


def normalize(value):
    return " ".join(unicodedata.normalize("NFC", value).casefold().split())


def url_key(value):
    p = urlsplit(value)
    return p.scheme.lower(), p.netloc.lower().removeprefix("www."), p.path.rstrip("/") or "/", p.query


def keyed(rows, key):
    index = {}
    for row in rows:
        value = row[key]
        check(value and value not in index, f"Missing or duplicate {key}: {value}")
        index[value] = row
    return index


def path_at(config, value):
    return (config.parent / value).resolve()


def number(raw, maximum=None):
    if re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", raw.strip()):
        value = float(raw)
        return value if maximum is None or value <= maximum else None
    return None


def intake(config):
    cfg = read_json(config)
    site = cfg["site"]
    check(urlsplit(site).scheme in {"https", "http"} and urlsplit(site).hostname, "A live site URL is required")
    scope = cfg["market"].upper(), cfg["language"].lower()
    ids = {}
    if cfg.get("keyword_ids"):
        indexed = keyed(read_csv(path_at(config, cfg["keyword_ids"])), "keyword_id")
        for kid, item in indexed.items():
            key = (normalize(item["keyword_normalized"]), item["market"].upper(), item["language"].lower())
            check(key not in ids, f"Duplicate scope/query in ID crosswalk: {key}")
            ids[key] = kid
    words, raw, rankings, top, registry = {}, [], [], [], []
    consumed = set()
    sources = keyed(cfg["sources"], "id")
    for source in sources.values():
        check(source.get("role") in {"keyword_scope", "evidence"}, "Explicit source role required for every file")
        check(source["kind"] != "top_pages" or source["role"] == "evidence", "Top Pages is supporting evidence")
    files = [path_at(config, item["file"]) for item in sources.values()]
    check(len(set(files)) == len(files), "A physical file may only be imported once per scope")
    # Keyword-bearing sources run first so that evidence can join without creating words.
    for sid, source in sorted(sources.items(), key=lambda pair: pair[1]["role"] != "keyword_scope"):
        source_path = path_at(config, source["file"])
        input_digest = hashlib.sha256(source_path.read_bytes()).hexdigest()
        fields = source["columns"]
        kind = source["kind"]
        check(kind in {"keywords", "rankings", "top_pages"}, f"Unknown source kind: {kind}")
        scoped = source.get("market", scope[0]).upper(), source.get("language", scope[1]).lower()
        check(scoped == scope, f"Source {sid} belongs to a different scope")
        row_count = 0
        terms = set()
        new_terms = 0
        for n, row in enumerate(read_csv(source_path), 1):
            row_count += 1
            check(set(fields.values()) <= row.keys(), f"Source {sid} is missing mapped columns")
            ref = f"{sid}:record:{n}"
            obs = {"source_ref": ref, "source_id": sid, "provider": source.get("provider", ""),
                   "date": source.get("date", ""), "market": scope[0], "language": scope[1],
                   "kind": kind, "role": source["role"], "fields": row, "keyword_id": ""}
            filters = source.get("filters", {})
            if any(row[col].strip().casefold() not in [v.strip().casefold() for v in allowed] for col, allowed in filters.items()):
                obs["intake_status"] = "filtered"
                raw.append(obs)
                continue
            raw.append(obs)
            if kind == "top_pages":
                url = row[fields["url"]].strip()
                check(urlsplit(url).scheme in {"http", "https"} and urlsplit(url).hostname, f"Invalid Top Pages URL: {ref}")
                top.append(dict(url=url, traffic=row.get(fields.get("traffic"), ""),
                                keyword_count=row.get(fields.get("keyword_count"), ""), source_ref=ref,
                                date=obs["date"], provider=obs["provider"]))
                continue
            query = row[fields["keyword"]].strip()
            norm = normalize(query)
            if not norm:
                obs["intake_status"] = "blank_keyword"
                continue
            key = (norm, *scope)
            kid = ids.get(key) or "grkw_" + hashlib.sha256("\n".join(key).encode()).hexdigest()[:24]
            terms.add(norm)
            if source["role"] == "evidence" and kid not in words:
                obs["intake_status"] = "evidence_unmatched"
                continue
            if source["role"] == "keyword_scope":
                consumed.add(key)
                new_terms += kid not in words
            obs["keyword_id"] = kid
            obs["intake_status"] = "duplicate_observation" if kid in words else "retained"
            word = words.setdefault(kid, dict(keyword_id=kid, keyword=query, norm=norm, market=scope[0],
                                              language=scope[1], observations=[]))
            for metric, limit in (("volume", None), ("kd", 100), ("cpc", None)):
                val = row.get(fields.get(metric), "")
                obs[metric + "_raw"] = val
                obs[metric] = number(val, limit)
                obs[metric + "_status"] = "observed" if obs[metric] is not None else ("invalid" if val.strip() else "missing")
            word["observations"].append({k: v for k, v in obs.items() if k != "fields"})
            if kind == "rankings":
                url = row[fields["url"]].strip()
                if urlsplit(url).scheme in {"http", "https"} and urlsplit(url).hostname:
                    rankings.append(dict(keyword_id=kid, url=url, position=number(row.get(fields.get("position"), "")),
                                         source_ref=ref, date=obs["date"], provider=obs["provider"]))
        check(hashlib.sha256(source_path.read_bytes()).hexdigest() == input_digest,
              f"Source changed during intake: {sid}")
        registry.append(dict(id=sid, file=str(source_path), kind=kind, role=source["role"],
                             records=row_count, distinct_queries=len(terms), new_queries=new_terms,
                             date=source.get("date", ""), columns=fields, filters=source.get("filters", {}),
                             provider=source.get("provider", ""),
                             sha256=input_digest))
    check(words, "No keywords received")
    check(set(ids) <= consumed, "Original ID crosswalk includes keywords missing from source intake")
    return cfg, words, raw, rankings, top, registry


def scope_snapshot(cfg, words, raw, registry, previous=None):
    observations = Counter()
    for row in raw:
        if row["role"] == "keyword_scope" and row.get("keyword_id"):
            observations[row["source_id"]] += 1
    rows = [dict(row, keyword_records=observations[row["id"]]) for row in registry]
    members = {v["norm"]: k for k, v in words.items()}
    identity = {k: cfg[k] for k in ("site", "market", "language", "revision")}
    check(isinstance(identity["revision"], str) and identity["revision"].strip(), "Give this data scope a revision name")
    digest = hashlib.sha256(json.dumps([identity, rows, members], sort_keys=True).encode()).hexdigest()
    snapshot = dict(**identity, fingerprint=digest, keyword_records=sum(observations.values()),
                    distinct_keywords=len(words), evidence_records=len(raw) - sum(observations.values()),
                    sources=rows, members=members)
    if previous:
        check(all(identity[k] == previous[k] for k in ("site", "market", "language")), "Previous scope belongs to another site/market")
        check(identity["revision"] != previous["revision"], "Use a new revision name for an appended scope")
        prior = {x["id"]: x for x in previous["sources"]}
        snapshot["delta"] = dict(previous_revision=previous["revision"],
                                 added_sources=[x for x in rows if x["id"] not in prior],
                                 changed_sources=[x for x in rows if x["id"] in prior and x != prior[x["id"]]],
                                 removed_sources=[x for x in prior.values() if x["id"] not in {row["id"] for row in rows}],
                                 added_queries=len(members.keys() - previous["members"].keys()),
                                 removed_queries=len(previous["members"].keys() - members.keys()))
    return snapshot


def audit_inventory(cfg, config):
    check(cfg.get("existing_pages"), "Provide the existing-page inventory")
    page_rows = list(read_csv(path_at(config, cfg["existing_pages"])))
    history = list(read_csv(path_at(config, cfg["history_protection"]))) if cfg.get("history_protection") else []
    materials = read_json(path_at(config, cfg["audit_materials"])) if cfg.get("audit_materials") else {}
    prior_pages = {}
    for filename in cfg.get("architecture_tables", []):
        for row in read_csv(path_at(config, filename)):
            url = urljoin(cfg["site"], row.get("url") or row["path"])
            key = url_key(url)
            check(key not in prior_pages or prior_pages[key]["id"] == row["id"], f"Conflicting old page IDs: {url}")
            prior_pages[key] = row
    pages = {}
    site_host = url_key(cfg["site"])[1]
    non_planning = {url_key(urljoin(cfg["site"], u)) for u in cfg.get("non_planning_pages", [])}
    for row in page_rows:
        if row.get("eligible_for_planning", "yes").lower() != "yes":
            continue
        url = urljoin(cfg["site"], row.get("final_url") or row["url"])
        if url_key(url)[1] != site_host or url_key(url) in non_planning:
            continue
        documented = row.get("architecture_page_id")
        baseline = prior_pages.get(url_key(url), {})
        prior = baseline.get("id")
        check(not (prior and documented and prior != documented), f"Audit and architecture disagree on page ID: {url}")
        pid = prior or documented or row.get("id") or row["audit_page_id"]
        check(pid not in pages, f"Duplicate existing page ID: {pid}")
        page = dict(row, page_id=pid, url=url)
        for field in ("name", "parent_id", "page_type", "primary_keyword_id"):
            if page.get(field) in {"", None, "unknown"} and baseline.get(field):
                page[field] = baseline[field]
        pages[pid] = page
    check(pages, "No verified existing page inventory in scope")
    check(len({url_key(x["url"]) for x in pages.values()}) == len(pages), "Duplicate eligible URL identity")
    protected = {url_key(urljoin(cfg["site"], x[k])) for x in [*page_rows, *history]
                 for k in ("original_url", "final_url", "planned_url", "url") if x.get(k)}
    return pages, history, materials, protected


def stats(words):
    counts = Counter()
    for word in words.values():
        tokens = re.findall(r"[^\W_]+", word["norm"])
        counts.update(set(" ".join(tokens[i:i + n]) for n in (1, 2, 3) for i in range(len(tokens) - n + 1)))
    return [dict(term=term, distinct_query_count=count) for term, count in counts.most_common()]


def index_by(rows, field):
    index = defaultdict(list)
    for row in rows:
        index[row[field]].append(row)
    return index
