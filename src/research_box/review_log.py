"""Bounded, owner-only AutoCheck diagnostics, independent of the research ledger."""
from collections import deque
from datetime import datetime
import json
import re
import uuid

from .storage import atomic
from .validation import Rejected, ensure, parse_json

FILE = "autocheck-recent.local.json"
LIMIT = 8 * 1024 * 1024
COUNT = 200
OMITTED = "敏感内容已省略"
PRIVATE = re.compile(
    r"authorization|bearer\s+|(?:api[_ -]?key|access[_ -]?token|password|passwd|secret|token|key_dpapi|"
    r"key_env|密码|密钥|令牌|cookie)[\s\"']*[:=：]|-----BEGIN [\w ]*PRIVATE KEY|"
    r"\b(?:sk-|gh[pousr]_|github_pat_)[\w-]{6,}|https?://[^\s<>]+[?@]|[?&](?:sig|signature|token)=",
    re.I)
SUMMARY = ("id", "at", "op", "target", "written", "verdict", "outcome", "error", "elapsed_ms", "usage")


def valid_limit(value):
    return type(value) is int and 1 <= value <= 1000


def _read(path):
    try:
        if path.is_symlink() or path.resolve() != path or path.stat().st_size > LIMIT:
            raise ValueError
        obj = parse_json(path.read_bytes())
        if isinstance(obj, list):
            return COUNT, _validate(obj)
        if not isinstance(obj, dict) or not valid_limit(obj.get("limit")):
            raise ValueError
        return obj["limit"], _validate(obj.get("items"))
    except FileNotFoundError:
        return COUNT, []
    except (ValueError, OSError, RecursionError, TypeError):
        raise Rejected("STORE_CONFLICT", "诊断文件异常，其他明细可能缺失。请核对本机记录文件。") from None


def _validate(rows):
    if not isinstance(rows, list) or len(rows) > 1000:
        raise ValueError
    allowed = set(SUMMARY) | {"request_id", "seq", "project", "alias", "mode", "policy_rev",
                              "reason", "messages", "output", "compact"}
    for row in rows:
        if (not isinstance(row, dict) or row.keys() - allowed or not set(SUMMARY) <= row.keys()
                or not isinstance(row["usage"], dict) or usage(row["usage"]) != row["usage"] or type(row["written"]) is not bool
                or not isinstance(row.get("request_id"), str)
                or any(not isinstance(v, str) for k, v in row.items()
                       if k not in {"usage", "target", "seq", "messages", "output", "compact",
                                    "written", "elapsed_ms", "policy_rev"})
                or not isinstance(row["op"], str) or not isinstance(row["id"], str)
                or not isinstance(row["at"], str) or datetime.fromisoformat(row["at"]).tzinfo is None
                or not isinstance(row.get("target") or "", str)
                or type(row.get("seq", 0)) is not int or sensitive(row, ())):
            raise ValueError
    return rows


def _rows(path):
    return _read(path)[1]


def _save(path, limit, rows):
    def encode(value):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()

    prefix = b'{"limit":' + str(limit).encode() + b',"items":['
    parts = [encode(r) for r in rows[:limit]]
    size = len(prefix) + sum(map(len, parts)) + max(0, len(parts)-1) + 2
    for i in reversed(range(len(parts))):
        if size <= LIMIT:
            break
        row = rows[i]
        brief = {k: v[:200] if isinstance(v, str) else v for k, v in row.items()
                 if k not in ("messages", "output")}
        raw = encode(dict(brief, compact=True))
        if len(raw) < len(parts[i]):
            size += len(raw) - len(parts[i])
            parts[i] = raw
    ensure(size <= LIMIT, "STORE_CONFLICT", "诊断摘要超出容量")
    atomic(path, prefix + b",".join(parts) + b"]}")


def set_limit(base, req):
    ensure(isinstance(req, dict) and set(req) == {"limit"} and valid_limit(req["limit"]),
           "INVALID_FIELD", "请填写 1–1000 的整数")
    path = base / FILE
    _save(path, req["limit"], _rows(path))
    return dict(limit=req["limit"])


def _fallback(event):
    audit = event["autocheck"]
    invalid = audit.get("mode") == "invalid"
    ensure(type(audit["policy_rev"]) is int and audit["mode"] in ("invalid", "required", "advisory")
           and isinstance(event["at"], str) and datetime.fromisoformat(event["at"]).tzinfo is not None,
           "STORE_CONFLICT", "审查摘要异常")
    return dict(id=f"ledger-{event['seq']}", ledger=True, seq=event["seq"], at=event["at"],
                target=event["receipt"]["id"], op=event["request"]["op"], written=True,
                mode=audit["mode"], policy_rev=audit["policy_rev"], outcome="fallback",
                verdict="unavailable", elapsed_ms=None, usage={},
                error="策略不可用" if invalid else "AutoCheck 检查失败")


def _merge(rows, load, limit):
    # Only committed fallbacks can supply a successful fallback row.
    regular = []
    indexed, old = {}, {}
    for row in rows:
        if row["outcome"] != "fallback" or not row["written"]:
            regular.append(row)
        elif "seq" in row:
            indexed[row["seq"]] = row
        else:
            key = (row["request_id"], row["op"], row["target"])
            old[key] = row if key not in old else None
    committed = deque(maxlen=limit)

    def collect(event):
        brief = _fallback(event)
        key = (event["request"]["request_id"], brief["op"], brief["target"])
        row = indexed.get(event["seq"]) or old.get(key)
        if (row and row["op"] == brief["op"] and row["target"] == brief["target"]
                and row["request_id"] in (key[0], OMITTED)):
            brief = dict(row, seq=event["seq"], at=event["at"])
        committed.append(brief)

    load(on_fallback=collect)
    regular.extend(reversed(committed))
    regular.sort(key=lambda row: datetime.fromisoformat(row["at"]), reverse=True)
    return regular[:limit]


def history(base, req, load):
    ensure(isinstance(req, dict) and (not req or set(req) == {"id"} and isinstance(req["id"], str)),
           "INVALID_FIELD", "请提供记录编号或空对象")
    response = {}
    try:
        limit, rows = _read(base / FILE)
    except Rejected as exc:
        limit, rows = COUNT, []
        response["warning"] = str(exc)
    try:
        rows = _merge(rows, load, limit)
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        raise Rejected("STORE_CONFLICT", "账本异常，无法核对故障放行记录。") from None
    if not req:
        fields = (*SUMMARY, "ledger", "compact")
        return dict(response, limit=limit, items=[{k: r[k] for k in fields if k in r} for r in rows])
    for row in rows:
        if row["id"] == req["id"]:
            return row
    raise Rejected("UNKNOWN_REF", "记录已淘汰或不存在，请刷新。")


def usage(raw):
    if not isinstance(raw, dict):
        return {}
    counts = {key: raw[key] for key in ("prompt_tokens", "completion_tokens", "total_tokens")
              if type(raw.get(key)) is int and raw[key] >= 0}
    if "total_tokens" not in counts and len(counts) == 2:
        counts["total_tokens"] = sum(counts.values())
    return counts


def sensitive(value, private):
    if isinstance(value, list):
        return any(sensitive(item, private) for item in value)
    if isinstance(value, dict):
        return any(sensitive(item, private) for item in value.values())
    if not isinstance(value, str):
        return False
    if PRIVATE.search(value.replace("\\", "")):
        return True
    return any(v in value or json.dumps(v, ensure_ascii=False)[1:-1] in value for v in private)


class Attempt:
    def __init__(self):
        self.data = {}
        self.private = ()

    def begin(self, req, project, mode="invalid", rev=0, alias="", connection=None, config=None):
        config = config if isinstance(config, dict) else {}
        private = ((connection or {}).get("key"), config.get("url"), config.get("key_dpapi"))
        self.private = tuple(value for value in private if isinstance(value, str) and value)
        self.data = dict(at=datetime.now().astimezone().isoformat(timespec="milliseconds"),
                         project=project, op=req["op"], target=req.get("target"), request_id=req["request_id"],
                         mode=mode, policy_rev=rev, alias=alias, written=False, verdict="unavailable",
                         outcome="blocked", error="", elapsed_ms=None, usage={})

    def finish(self, base, error=None):
        if not self.data:
            return
        try:
            row = dict(self.data, id=uuid.uuid4().hex)
            if not row["written"] and not row.get("reason"):
                code = getattr(error, "error", {}).get("code")
                row["reason"] = {
                    "AUTOCHECK_CONTEXT_CHANGED": "审查期间策略、模型或材料变化，结果未采用",
                    "REV_CONFLICT": "版本冲突，结果未采用",
                    "AUTOCHECK_REJECTED": "模型拒绝",
                    "AUTOCHECK_CONFIG": "策略不可用，请修复设置",
                    "AUTOCHECK_UNAVAILABLE": "未能完成检查",
                }.get(code, "写入失败或校验未通过" if error else "请求已处理，本次结果未采用")
            for key in ("project", "request_id", "alias", "messages", "output"):
                if key not in row:
                    continue
                if sensitive(row[key], self.private):
                    row[key] = OMITTED
            path = base / FILE
            limit, rows = _read(path)
            _save(path, limit, [row, *rows])
        except Exception:
            # Best effort only. Never surface diagnostics or retry a completed write.
            return
