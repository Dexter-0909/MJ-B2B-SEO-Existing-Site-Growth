"""Serve one generated growth workbench on localhost and save its planning choices."""

import argparse
import csv
import io
import json
import mimetypes
import os
import secrets
import tempfile
from contextlib import contextmanager
from datetime import date
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from growth_io import check, read_json, url_key
from library_export import export
from onpage_handoff import export_tasks as tasks
from optimization import ONPAGE_DECISIONS, change_optimization, page_optimization, scheduled_kind

EXISTING = {"pending", "optimize", "module", "keep", "hold", "reposition"}
KEEP_ONLY = {"pending", "keep", "hold"}
CANDIDATE = {"pending", "research", "reject", "approve"}
BUSINESS = {"pending", "confirmed", "partial", "unavailable"}
FILES = {"index.html", "workbench.css", "workbench.js", "workbench-data.json", "source-register.json",
         "scope-lock.json", "validation.json", "raw-observations.jsonl", "keyword-analysis.csv",
         "effective-keywords.csv", "intent-research.csv", "history-protection.csv", "archive.csv",
         "business-questions.csv", "opportunities.csv", "competitor-gaps.csv", "execution-tasks.csv",
         "existing-updates.csv", "commercial-pages.csv", "content-plan.csv", "keyword-library.json", "page-planning.csv"}


def options(data):
    return {
        **{p["id"]: (EXISTING if p["groups"] else KEEP_ONLY) for p in data["plans"] if p["plan_kind"] == "existing"},
        **{g["id"]: (CANDIDATE if g["ready_evidence"] and not g["blocked"] and g["action"] != "conditional_commercial"
                      else CANDIDATE - {"approve"}) for g in data["plans"] if g["plan_kind"] == "candidate"},
        **{q["id"]: BUSINESS for q in data["questions"]},
    }


def saved(path, revision):
    obj = read_json(path) if path.is_file() else {"revision": revision, "version": 0, "choices": {}}
    check(obj["revision"] == revision, "Saved choices belong to a different workbench revision")
    return obj


def atomic_json(path, obj):
    fd, temp = tempfile.mkstemp(dir=path.parent, prefix=".choices-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(obj, stream, ensure_ascii=False, indent=2)
        os.replace(temp, path)
    finally:
        Path(temp).unlink(missing_ok=True)


@contextmanager
def state_lock(path):
    with path.with_name(".workbench-state.lock").open("ab") as lock:
        lock.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            if os.name == "nt":
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def carry_choices(previous, stage):
    old_data = read_json(previous / "workbench-data.json")
    new_data = read_json(stage / "workbench-data.json")
    check(all(old_data[k] == new_data[k] for k in ("project", "market", "language")), "Previous workbench has a different scope")
    old_state = saved(previous / "workbench-choices.json", old_data["fingerprint"])

    def identity(data):
        plans = data.get("plans") or [*data.get("inventory", []), *data.get("commercial", []), *data.get("new_content", [])]
        return {**{r["id"]: url_key(r.get("url") or r.get("candidate_url") or "") for r in plans},
                **{r["id"]: ("business",) for r in data["questions"]}}

    old_keys, new_keys, allowed = identity(old_data), identity(new_data), options(new_data)
    active, retained = {}, dict(old_state.get("retained_for_review", {}))
    for k, choice in old_state["choices"].items():
        if k in new_keys and new_keys[k] == old_keys.get(k) and choice["decision"] in allowed[k]:
            active[k] = choice
            retained.pop(k, None)
        else:
            retained[k] = choice
    receipts, rounds = [], {}
    for page in old_data.get("plans", []):
        pid = page["id"]
        if page["plan_kind"] != "existing" or pid not in new_keys or new_keys[pid] != old_keys[pid]:
            continue
        progress = page_optimization(old_data, old_state, page)
        receipts.extend(progress["history"])
        if progress["original"].get("decision") in allowed[pid]:
            active[pid] = progress["original"]
        if pid in old_state.get("optimization_rounds", {}) and allowed[pid] == EXISTING:
            rounds[pid] = old_state["optimization_rounds"][pid]
    atomic_json(stage / "workbench-choices.json",
                dict(revision=new_data["fingerprint"], version=old_state["version"], choices=active,
                     prior_revision=old_state["revision"], retained_for_review=retained, optimization_rounds=rounds,
                     optimization_receipts=receipts,
                     optimization_receipt_origins=sorted({(r["revision"],r["fingerprint"]) for r in receipts})))
    return {"carried": len(active), "retained_for_review": len(retained)}


def change(data, before, request):
    check(request["version"] == before["version"], "此工作台有更新。请重新载入后再保存。")
    ident = request["id"]
    allowed = options(data)
    decision = request["decision"]
    check(ident in allowed and decision in allowed[ident], "此项不能采用该处理方式")
    when = request.get("date", "")
    if when:
        check((allowed[ident] == EXISTING and decision in ONPAGE_DECISIONS) or
              (allowed[ident] == CANDIDATE and decision == "approve"), "请先选择执行后再排期")
        check(date.fromisoformat(when).isoformat() == when, "日期格式无效")
    note = request.get("note", "")
    check(isinstance(note, str) and len(note) <= 2000, "备注请控制在 2,000 字内")
    if allowed[ident] == BUSINESS and decision != "pending":
        check(note.strip(), "请写明型号、规格、供应限制或否定依据")
    choice = dict(decision=decision, date=when, note=note)
    page = next((p for p in data["plans"] if p["id"] == ident), None)
    if page and page["plan_kind"] == "existing":
        check(not page_optimization(data,before,page)["completed"], "本轮已完成。如需再次优化，请明确开启新一轮")
        rounds = before.get("optimization_rounds", {})
        if ident in rounds:
            return dict(before, version=before["version"]+1,
                        optimization_rounds={**rounds, ident:dict(rounds[ident], choice=choice)})
    return dict(before, version=before["version"]+1, choices={**before["choices"], ident:choice})


def state_view(data, state):
    choices, optimization = dict(state["choices"]), {}
    for page in data["plans"]:
        progress = page_optimization(data, state, page)
        if progress["choice"]:
            choices[page["id"]] = progress["choice"]
        optimization[page["id"]] = dict(completed=progress["completed"], history_count=len(progress["history"]),
                                        queued=bool(scheduled_kind(page,progress)))
    return dict(state, choices=choices, optimization=optimization)


def page_export(data, state):
    fields = ("id", "title", "type", "url", "candidate_url", "parent_id", "parent_name", "role",
              "primary", "secondary", "keyword_count", "search_intents", "performance", "action", "optimization", "current_status",
              "priorities", "protection", "review", "date", "original_review", "original_date",
              "optimization_round_id", "optimization_completed", "receipts", "reason")
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=fields)
    writer.writeheader()
    for p in data["plans"]:
        progress = page_optimization(data, state, p)
        choice, original = progress["choice"], progress["original"]
        receipts = [*p["receipts"], *(r for r in progress["history"] if r not in p["receipts"])]
        line = dict(p, review=choice.get("decision", "pending"), date=choice.get("date", ""),
                    original_review=original.get("decision", "pending"), original_date=original.get("date", ""),
                    optimization_round_id=progress["round_id"], optimization_completed=progress["completed"],
                    receipts=receipts)
        record = {}
        for k in fields:
            value = line.get(k, "")
            if isinstance(value, list):
                value = json.dumps(value, ensure_ascii=False)
            if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
                value = "'" + value
            record[k] = value
        writer.writerow(record)
    return output.getvalue().encode("utf-8-sig")


def serve(folder, port, open_browser):
    folder = folder.resolve()
    data = read_json(folder / "workbench-data.json")
    library = {x["keyword_id"]: x for x in read_json(folder / "keyword-library.json")}
    path = folder / "workbench-choices.json"
    token = secrets.token_urlsafe(30)

    class Handler(BaseHTTPRequestHandler):
        def reply(self, n, body, kind="application/json; charset=utf-8", download=""):
            self.send_response(n)
            self.send_header("Content-Type", kind)
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; base-uri 'none'")
            if download:
                self.send_header("Content-Disposition", f'attachment; filename="{download}"')
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def json_reply(self, n, obj, download=""):
            self.reply(n, json.dumps(obj, ensure_ascii=False, indent=2).encode(), download=download)

        def do_GET(self):
            if self.headers.get("Host") != self.server.local_host:
                return self.json_reply(403, {"error": "Local workspace only"})
            route = urlsplit(self.path).path
            asset = route.removeprefix("/") or "index.html"
            if route == "/api/state":
                return self.json_reply(200, dict(state_view(data,saved(path, data["fingerprint"])), token=token))
            if route == "/api/tasks":
                try:
                    result = tasks(data, saved(path, data["fingerprint"]), folder)
                except (OSError, ValueError, KeyError, TypeError) as exc:
                    return self.json_reply(409, {"error": str(exc)})
                return self.json_reply(200, result, "seo-tasks.json")
            if route == "/api/page-planning.csv":
                return self.reply(200, page_export(data, saved(path, data["fingerprint"])), "text/csv; charset=utf-8", "page-planning.csv")
            if route == "/api/business":
                current = saved(path, data["fingerprint"])["choices"]
                return self.json_reply(200, {q["id"]: current[q["id"]] for q in data["questions"]
                                            if q["id"] in current and current[q["id"]]["decision"] != "pending"},
                                       "business-feedback.json")
            if asset == "workbench-data.json":
                current = saved(path,data["fingerprint"])
                plans = []
                for page in data["plans"]:
                    history = page_optimization(data,current,page)["history"]
                    plans.append(dict(page,receipts=[*page["receipts"], *(r for r in history if r not in page["receipts"])]))
                return self.json_reply(200,dict(data,plans=plans))
            if asset not in FILES or not (folder / asset).is_file() or (folder / asset).is_symlink():
                return self.json_reply(404, {"error": "File not available"})
            content_type = mimetypes.guess_type(asset)[0] or "application/octet-stream"
            self.reply(200, (folder / asset).read_bytes(), content_type + "; charset=utf-8")

        def do_POST(self):
            if (self.path not in {"/api/state","/api/library","/api/optimization"} or self.headers.get("Host") != self.server.local_host or
                    self.headers.get("Origin") != "http://" + self.server.local_host or
                    not secrets.compare_digest(self.headers.get("X-Growth-Token", ""), token)):
                return self.json_reply(403, {"error": "Reload this local workbench"})
            try:
                length = int(self.headers.get("Content-Length", "0"))
                limit = 2_000_000 if self.path in {"/api/library","/api/optimization"} else 12000
                check(0 < length <= limit, "Invalid request length")
                request = json.loads(self.rfile.read(length))
                if self.path == "/api/library":
                    ids, kind = request["ids"], request["kind"]
                    check(isinstance(ids, list) and len(ids) == len(set(ids)) <= len(library), "Invalid keyword selection")
                    check(kind in {"csv","xlsx"}, "Invalid export format")
                    return self.reply(200, export([library[k] for k in ids], kind),
                                      "text/csv; charset=utf-8" if kind == "csv" else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                                      f"keyword-library.{kind}")
                with state_lock(path):
                    before = saved(path, data["fingerprint"])
                    if self.path == "/api/optimization":
                        check(request["fingerprint"] == data["fingerprint"], "工作台指纹不匹配")
                        obj = change_optimization(data,before,request)
                        page = next(p for p in data["plans"] if p["id"] == request["id"])
                        info = page_optimization(data,obj,page)
                        payload = dict(page_id=page["id"], round_id=info["round_id"], completed=info["completed"],
                                       version=obj["version"])
                    else:
                        obj = change(data,before,request)
                        payload = dict(state_view(data,obj),token=token)
                    if obj != before:
                        atomic_json(path,obj)
            except (OSError, ValueError, KeyError, TypeError) as exc:
                return self.json_reply(409, {"error": str(exc)})
            self.json_reply(200, payload)

    with HTTPServer(("127.0.0.1", port), Handler) as server:
        server.local_host = f"127.0.0.1:{server.server_port}"
        address = f"http://{server.local_host}/"
        print(address, flush=True)
        if open_browser:
            import webbrowser
            webbrowser.open(address)
        server.serve_forever()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workbench", type=Path, required=True)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--open", action="store_true")
    args = parser.parse_args()
    try:
        serve(args.workbench, args.port, args.open)
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
