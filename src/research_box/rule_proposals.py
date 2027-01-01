"""Local rule proposals. Callers hold the library lock throughout each operation."""
from datetime import datetime
import hashlib
import re

from . import autocheck as ac, rule_tests
from .storage import atomic
from .validation import Rejected, ensure, parse_json, positive, short

FILE = "autocheck-rule-proposals.local.json"
PENDING = "待审"


def digest(obj):
    return hashlib.sha256(ac.encode(obj)).hexdigest()


def now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def save(base, rows):
    atomic(base / FILE, ac.encode(dict(rows=rows, checksum=digest(rows))))


def recover(base):
    path = base / FILE
    try:
        if path.is_symlink() or path.resolve() != path:
            raise ValueError
        obj = parse_json(path.read_bytes())
        rows = obj["rows"]
        if (not isinstance(rows, list) or digest(rows) != obj["checksum"] or
                any(row["id"] != f"RP{i:03d}" for i, row in enumerate(rows, 1))):
            raise ValueError
    except FileNotFoundError:
        return []
    except (ValueError, TypeError, KeyError, OSError, RecursionError):
        raise Rejected("STORE_CONFLICT", "规则提案文件异常，请核对本机文件与备份。") from None
    for row in rows:
        if stage := row.pop("stage", None):
            current = digest(ac.policy_at(base))
            if current == stage["after"]:
                row["decision"] = stage["decision"]
            else:
                ensure(current == stage["before"], "STORE_CONFLICT", "审批中断后策略已变化，请核对策略与提案备份。")
            save(base, rows)
    return rows


def valid(text):
    return isinstance(text, str) and 0 < len(text) <= 2000 and text.strip()


def issue(change, original, policy):
    target = change.get("id")
    if target:
        rule = next((r for r in policy["rules"] if r["id"] == target), None)
        if not rule:
            return "规则不存在或已删除"
        if not rule["enabled"]:
            return "规则已停用"
        if rule["text"] != original:
            return "原规则已更改"
        if original.strip() == change["text"].strip():
            return "规则没有变化"
    if any(r["text"].strip() == change["text"].strip() for r in policy["rules"]):
        return "规则文字重复"
    return ""


def suggest(base, req):
    rows = recover(base)
    token = short("request_id", req.get("request_id"))
    for row in rows:
        if row["request"]["request_id"] == token:
            ensure(digest(req) == digest(row["request"]), "REQUEST_CONFLICT", "请求号已用于不同提案")
            return row["receipt"]
    ensure(set(req) - {"evaluation_id"} == {"kind", "request_id", "policy_rev", "reason", "changes"} and req["kind"] == "rules"
           and valid(req["reason"]) and isinstance(req["changes"], list) and 1 <= len(req["changes"]) <= 100,
           "INVALID_FIELD", "请提交规则提案、1–2000 字理由和 1–100 项变更")
    policy = ac.policy_at(base)
    positive("policy_rev", req["policy_rev"])
    ensure(req["policy_rev"] == policy["policy_rev"], "REV_CONFLICT", "策略已变化，请重新调用 describe")
    enabled = {r["id"]: r["text"] for r in policy["rules"] if r["enabled"]}
    originals, ids, texts = [], set(), set()
    for i, change in enumerate(req["changes"], 1):
        ensure(isinstance(change, dict) and set(change) <= {"id", "text"} and valid(change.get("text")),
               "INVALID_FIELD", f"第 {i} 项只接受可选 id 和 1–2000 字 text")
        target, text = change.get("id"), change["text"].strip()
        if "id" in change:
            ensure(isinstance(target, str) and target in enabled and target not in ids,
                   "INVALID_FIELD", f"第 {i} 项编号重复或未启用")
            ids.add(target)
        originals.append(enabled.get(target))
        error = issue(change, originals[-1], policy)
        ensure(not error and text not in texts, "INVALID_FIELD", f"第 {i} 项：{error or '重复文字'}")
        texts.add(text)
    if "evaluation_id" in req:
        result = rule_tests.get(rule_tests.load(base)["evaluations"], req["evaluation_id"])["result"]
        candidate = result.get("candidate", {})
        ensure(result["policy_rev"] == req["policy_rev"] and any(
            c.get("id", "NEW") == candidate.get("id") and c["text"].strip() == candidate.get("text")
            for c in req["changes"]), "INVALID_FIELD", "评测与候选规则不一致")
    key = f"RP{len(rows)+1:03d}"
    receipt = dict(ok=True, id=key, status=PENDING, count=len(originals), policy_rev=req["policy_rev"],
                   message="已提交，等待库主审批，规则尚未改变")
    rows.append(dict(id=key, at=now(), request=req, originals=originals, receipt=receipt))
    save(base, rows)
    return receipt


def find(rows, key):
    ensure(isinstance(key, str) and re.fullmatch(r"RP[0-9]{3,}", key), "INVALID_FIELD", "请指定 RP 编号")
    row = next((row for row in rows if row["id"] == key), None)
    ensure(row, "UNKNOWN_REF", "提案不存在")
    return row


def summary(row):
    req = row["request"]
    return dict(id=row["id"], at=row["at"], reason=req["reason"], count=len(req["changes"]),
                status=row.get("decision", {}).get("status", PENDING), policy_rev=req["policy_rev"])


def detail(row, owner, base):
    result = summary(row)
    if "evaluation_id" in row["request"]:
        result["evaluation_id"] = row["request"]["evaluation_id"]
    result["changes"] = [dict(c, index=i) for i, c in enumerate(row["request"]["changes"], 1)]
    if decision := row.get("decision"):
        result.update(at_decided=decision["at"], applied_rev=decision.get("applied_rev"),
                      results=[{k: v for k, v in r.items() if owner or k != "text"} for r in decision["results"]])
    if owner:
        for change, original in zip(result["changes"], row["originals"]):
            change["original"] = original
        if not decision:
            try:
                policy = ac.policy_at(base)
            except Rejected:
                policy = None
            result["current_rev"] = policy and policy["policy_rev"]
            for change in result["changes"]:
                change["blocked"] = issue(change, change["original"], policy) if policy else "请先修复策略"
                if "id" in change and policy:
                    change["current"] = next((r["text"] for r in policy["rules"] if r["id"] == change["id"]), None)
    return result


def read(base, args, *, owner=False):
    ensure(isinstance(args, dict), "INVALID_FIELD", "需要查询对象")
    rows = recover(base)
    if owner and set(args) == {"count_only"} and args["count_only"] is True:
        return dict(count=sum("decision" not in r for r in rows))
    if set(args) == {"id"}:
        return detail(find(rows, args["id"]), owner, base)
    status, query = args.get("status", PENDING), args.get("query", "")
    ensure(set(args) <= {"status", "query"} and status in (PENDING, "全部")
           and isinstance(query, str) and len(query) <= 500, "INVALID_FIELD", "按编号或待审、全部查询提案")
    items = []
    for row in reversed(rows):
        if status == PENDING and "decision" in row:
            continue
        req = row["request"]
        values = [row["id"], req["reason"], *(v for c in req["changes"] for v in c.values())]
        if any(query.casefold() in v.casefold() for v in values):
            items.append(summary(row))
    return dict(total=len(items), proposals=items)


def decide(base, args):
    ensure(isinstance(args, dict), "INVALID_FIELD", "需要审批对象")
    rows = recover(base)
    row = find(rows, args.get("id"))
    if decision := row.get("decision"):
        ensure(decision["signature"] == digest(args), "REV_CONFLICT", "提案已处理，请重新查看")
        return detail(row, True, base)
    changes = row["request"]["changes"]
    results = [dict(index=i, accepted=False) for i in range(1, len(changes)+1)]
    decision = dict(at=now(), signature=digest(args), results=results, status="未接受")
    if set(args) == {"id", "reject"} and args["reject"] is True:
        row["decision"] = decision
        save(base, rows)
        return detail(row, True, base)
    ensure(set(args) == {"id", "policy_rev", "accept"} and isinstance(args["accept"], list)
           and 1 <= len(args["accept"]) <= len(changes), "INVALID_FIELD", "请勾选可批准的规则")
    positive("policy_rev", args["policy_rev"])
    policy = ac.policy_at(base)
    ensure(policy["policy_rev"] == args["policy_rev"], "REV_CONFLICT", "策略已变化，请重新查看提案")
    selected = {}
    for choice in args["accept"]:
        ensure(isinstance(choice, dict) and set(choice) <= {"index", "text"}, "INVALID_FIELD", "只能选择序号和文字")
        i = choice.get("index")
        ensure(type(i) is int and 1 <= i <= len(changes) and i not in selected,
               "INVALID_FIELD", "审批序号重复或越界")
        selected[i] = choice.get("text", changes[i-1]["text"])
    rules = [dict(r) for r in policy["rules"]]
    by_id = {r["id"]: r for r in rules}
    applied = []
    for i, change in enumerate(changes, 1):
        if i not in selected:
            continue
        error = issue(change, row["originals"][i-1], policy)
        ensure(not error, "REV_CONFLICT", f"第 {i} 项：{error}，请重看提案")
        text = selected[i]
        ensure(valid(text) and not any(r["text"].strip() == text.strip() for r in rules),
               "INVALID_FIELD", f"第 {i} 项文字为空、超长、重复或未改变")
        if "id" in change:
            rule = by_id[change["id"]]
            rule["text"] = text
        else:
            rule = dict(enabled=True, text=text)
            rules.append(rule)
        results[i-1].update(accepted=True, edited=text != change["text"], text=text)
        applied.append((results[i-1], rule))
    new = ac.prepare_policy(policy, dict(mode=policy["mode"], model=policy["model"], rules=rules),
                            ac.models(base), policy["policy_rev"]+1)
    for result, rule in applied:
        result["id"] = rule["id"]
    full = all(r["accepted"] and not r["edited"] for r in results)
    decision.update(applied_rev=new["policy_rev"], status="已接受" if full else "部分接受")
    row["stage"] = dict(before=digest(policy), after=digest(new), decision=decision)
    save(base, rows)
    try:
        ac.write_policy(base, new, ac.fallback_enabled(base), atomic)
        del row["stage"]
        row["decision"] = decision
        save(base, rows)
    except (ValueError, OSError):
        raise Rejected("STORE_CONFLICT", "审批保存中断，请重新查看提案及策略版本核对结果。") from None
    return detail(row, True, base)
