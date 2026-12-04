"""Track verified production completions separately from saved planning choices."""

import argparse
import json
import sys
from datetime import date, datetime
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

from growth_io import check, read_json, url_key

ONPAGE_DECISIONS = {"optimize", "module", "reposition"}
INITIAL_ROUND = "initial"


def timestamp(value):
    try:
        parsed = datetime.fromisoformat(value)
        return parsed if parsed.utcoffset() is not None else None
    except (TypeError, ValueError):
        return None


def valid_receipt(data, page, receipt, origins):
    if not isinstance(receipt, dict) or page["plan_kind"] != "existing":
        return False
    pair = (receipt.get("revision"), receipt.get("fingerprint"))
    published, recorded = timestamp(receipt.get("published_at")), timestamp(receipt.get("recorded_at"))
    acceptance = receipt.get("acceptance")
    return (
        receipt.get("environment") == "production" and receipt.get("status") in ("正式网站优化完成", "optimized")
        and receipt.get("page_id") == page["id"] and receipt.get("url") == page["url"]
        and receipt.get("site", data["project"]) == data["project"]
        and url_key(page["url"])[:2] == url_key(data["project"])[:2]
        and receipt.get("market") == data["market"] and receipt.get("language") == data["language"]
        and pair in origins and published is not None and recorded is not None and published <= recorded
        and isinstance(receipt.get("evidence"), str) and bool(receipt["evidence"].strip())
        and isinstance(acceptance, dict) and acceptance.get("result") in ("通过", "passed")
        and acceptance.get("http_status") == 200 and acceptance.get("canonical") == page["url"]
    )


def page_optimization(data, state, page):
    pid = page["id"]
    originals = state.get("choices", {})
    latest = state.get("optimization_rounds", {}).get(pid)
    round_id = latest["round_id"] if latest else INITIAL_ROUND
    origins = [(data["revision"], data["fingerprint"]), *state.get("optimization_receipt_origins", [])]
    origins = [tuple(x) for x in origins]
    history = []
    for receipt in [*page.get("receipts", []), *state.get("optimization_receipts", [])]:
        if valid_receipt(data, page, receipt, origins) and receipt not in history:
            history.append(receipt)
    history.sort(key=lambda r: timestamp(r["published_at"]))
    initial = next((r.get("prior_choice") for r in history if r.get("round_id", INITIAL_ROUND) == INITIAL_ROUND
                    and isinstance(r.get("prior_choice"), dict) and r["prior_choice"].get("date")), None)
    original = initial if initial is not None else originals.get(pid, {})
    choice = latest["choice"] if latest else original
    completed = any(r.get("round_id", INITIAL_ROUND) == round_id and
                    (not latest or timestamp(r["published_at"]) >= timestamp(latest["opened_at"])) for r in history)
    return dict(round_id=round_id, original=original, choice=choice, history=history, completed=completed)


def scheduled_kind(page, current):
    choice = current["choice"]
    if not choice.get("date") or current["completed"]:
        return None
    if page["plan_kind"] == "existing" and page["groups"] and choice.get("decision") in ONPAGE_DECISIONS:
        return "onpage"
    if (page["plan_kind"] == "candidate" and choice.get("decision") == "approve" and page["ready_evidence"]
            and not page["blocked"] and page["action"] != "conditional_commercial"):
        return "prepare_content"
    return None


def change_optimization(data, state, request):
    action = request["action"]
    check(action in {"record", "reopen"}, "请选择回写完成回执或明确开启新一轮")
    pid = request["id"]
    page = next((p for p in data["plans"] if p["id"] == pid), None)
    check(page and page["plan_kind"] == "existing" and page["groups"], "页号不是本工作台的现网页优化任务")
    current = page_optimization(data, state, page)
    if action == "record":
        receipt = request["receipt"]
        check(isinstance(receipt, dict), "正式优化回执必须是 JSON 对象")
        legacy = receipt.get("handoff_version") == "1.0.3" and "round_id" not in receipt
        recorded_fields = {"prior_choice", "scheduled_for", "site", "round_id"} if legacy else {"prior_choice", "scheduled_for"}
        if any(receipt == {k:v for k,v in old.items() if k in receipt or k not in recorded_fields}
               for old in current["history"]):
            return state
    check(type(request["version"]) is int and request["version"] == state["version"], "此工作台有更新，请重新载入后再提交")
    if action == "reopen":
        check(current["completed"], "本轮尚未完成，可直接编辑本轮排期")
        decision, when, note = request["decision"], request["date"], request.get("note", "")
        check(decision in ONPAGE_DECISIONS and date.fromisoformat(when).isoformat() == when, "请指定新一轮处理方式及排期")
        check(isinstance(note, str) and len(note) <= 2000, "备注请控制在 2,000 字内")
        rounds = {**state.get("optimization_rounds", {}), pid: dict(round_id=uuid4().hex,
                  opened_at=datetime.now().astimezone().isoformat(),
                  choice=dict(decision=decision, date=when, note=note))}
        return dict(state, version=state["version"]+1, optimization_rounds=rounds)

    receipt_round = INITIAL_ROUND if legacy else receipt.get("round_id")
    check(receipt_round == current["round_id"], "回执不属于当前已排期的优化轮次")
    check((legacy or receipt.get("site") == data["project"]) and
          valid_receipt(data, page, receipt, [(data["revision"], data["fingerprint"])]),
          "正式回执的项目、页面、版本、时间或发布验收未通过校验")
    check(not current["completed"], "本轮已有正式优化回执，请保留原记录")
    check(scheduled_kind(page, current) == "onpage", "只有当前已审核且已排期的优化轮次可以完成回写")
    opened = state.get("optimization_rounds", {}).get(pid)
    if opened:
        check(timestamp(receipt["published_at"]) >= timestamp(opened["opened_at"]), "发布发生在本轮开启之前")
    prior = current["choice"]
    check(receipt.get("prior_choice", prior) == prior and receipt.get("scheduled_for", prior["date"]) == prior["date"],
          "回执记录的审核或排期与执行轮次不一致")
    stored = dict(receipt, site=data["project"], round_id=receipt_round, prior_choice=prior, scheduled_for=prior["date"])
    return dict(state, version=state["version"]+1,
                optimization_receipts=[*state.get("optimization_receipts", []), stored])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True, type=int, help="正在运行的本机 V1.0.4 工作台端口")
    parser.add_argument("--fingerprint", required=True, help="从任务导出核对的工作台指纹")
    modes = parser.add_subparsers(dest="action", required=True)
    record = modes.add_parser("record")
    record.add_argument("--receipt", type=Path, required=True)
    reopen = modes.add_parser("reopen")
    reopen.add_argument("--page-id", required=True)
    reopen.add_argument("--decision", choices=sorted(ONPAGE_DECISIONS), required=True)
    reopen.add_argument("--date", required=True)
    reopen.add_argument("--note", default="")
    args = parser.parse_args()
    try:
        base = f"http://127.0.0.1:{args.port}"
        with urlopen(base+"/api/state", timeout=15) as response:
            state = json.load(response)
        check(state["revision"] == args.fingerprint, "工作台指纹不匹配")
        payload = dict(action=args.action, version=state["version"], fingerprint=args.fingerprint)
        if args.action == "record":
            receipt = read_json(args.receipt)
            payload.update(id=receipt["page_id"], receipt=receipt)
        else:
            payload.update(id=args.page_id, decision=args.decision, date=args.date, note=args.note)
        request = Request(base+"/api/optimization", data=json.dumps(payload).encode("utf-8"),
                          headers={"Origin":base, "X-Growth-Token":state["token"], "Content-Type":"application/json"})
        with urlopen(request, timeout=15) as response:
            saved = json.load(response)
        print(json.dumps({k:saved[k] for k in ("page_id", "round_id", "completed", "version")}, ensure_ascii=False))
    except HTTPError as exc:
        print(json.load(exc).get("error", "优化回写失败"), file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
