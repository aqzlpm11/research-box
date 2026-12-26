"""Bounded, owner-only AutoCheck diagnostics, independent of the research ledger."""
from datetime import datetime
import json
import re
import uuid

from .storage import atomic
from .validation import Rejected, ensure, parse_json

FILE = "autocheck-recent.local.json"
LIMIT = 8 * 1024 * 1024
COUNT = 50
OMITTED = "敏感内容已省略"
PRIVATE = re.compile(
    r"authorization|bearer\s+|(?:api[_ -]?key|access[_ -]?token|password|passwd|secret|token|key_dpapi|"
    r"key_env|密码|密钥|令牌|cookie)[\s\"']*[:=：]|-----BEGIN [\w ]*PRIVATE KEY|"
    r"\b(?:sk-|gh[pousr]_|github_pat_)[\w-]{6,}|https?://[^\s<>]+[?@]|[?&](?:sig|signature|token)=",
    re.I)
SUMMARY = ("id", "at", "op", "target", "written", "verdict", "outcome", "error", "elapsed_ms", "usage")


def _rows(path):
    try:
        if path.is_symlink() or path.resolve() != path or path.stat().st_size > LIMIT:
            raise ValueError
        rows = parse_json(path.read_bytes())
        if not isinstance(rows, list) or len(rows) > COUNT or any(
                not isinstance(r, dict) or not set(SUMMARY) <= r.keys() for r in rows):
            raise ValueError
        return rows
    except FileNotFoundError:
        return []
    except (ValueError, OSError, RecursionError):
        raise Rejected("STORE_CONFLICT", "AutoCheck 记录无法读取，请核对本机记录文件。") from None


def history(base, req):
    ensure(isinstance(req, dict) and (not req or set(req) == {"id"} and isinstance(req["id"], str)),
           "INVALID_FIELD", "请提供记录编号或空对象")
    rows = _rows(base / FILE)
    if not req:
        return dict(items=[{k: row[k] for k in SUMMARY} for row in rows])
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
            rows = [row] + _rows(path)[:COUNT-1]
            while rows:
                raw = json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode()
                if len(raw) <= LIMIT:
                    atomic(path, raw)
                    break
                rows.pop()
        except Exception:
            # Best effort only. Never surface diagnostics or retry a completed write.
            return
