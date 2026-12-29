"""Coordinate authorized writes, review and publication."""
from datetime import datetime
import json
import re

from . import autocheck, report_files, review_log
from .admission import WRITABLE_STATES, require
from .catalogue import deletion, value
from .history import apply_attachment, apply_document, attach_source, document_target, load, record_revision
from .projections import inspect, inspect_page, legacy_views, publish, view_status, views
from .reader import read_pins, reader
from .relations import references
from .storage import FORMAT, LOG, PIN_FILE, atomic, checksum, data_dir, dump, locked, read
from .validation import Rejected, SKILL_ACTIONS, check_location, ensure, parse_json, short


def check_project_refs(box, result, previous):
    row = box.records.get(result.get("id", "").split("/")[0])
    if row:
        for _, ref, _ in set(references(row)) - previous:
            other = box.records.get(ref.split("/")[0])
            if other and other["id"][0] in "EA":
                ensure(other["project"] == row["project"], "INVALID_FIELD",
                       f"不能跨项目引用 @{ref}，请在当前项目登记或选择记录", ref=ref)


def set_pin(req):
    ensure(isinstance(req, dict) and set(req) == {"target", "pinned"} and
           isinstance(req["pinned"], bool) and isinstance(req["target"], str) and
           re.fullmatch(r"E[0-9]{3,}", req["target"]), "INVALID_FIELD", "请指定实验编号和置顶状态")
    key = req["target"]
    with locked():
        row = load()[0].records.get(key)
        ensure(row and not row.get("deleted"), "UNKNOWN_REF", "找不到可置顶的实验")
        pins = read_pins()
        if (key in pins) != req["pinned"]:
            if req["pinned"]:
                pins.add(key)
            else:
                pins.remove(key)
            atomic(data_dir() / PIN_FILE, dump(sorted(pins)))
        return dict(ok=True, pinned=key in pins)


def dependencies(box, section):
    refs = {item.get("ref") for item in section.get("inputs", [])}
    refs.add(section.get("origin"))
    return {box.moved.get(ref, ref) for ref in refs if ref}


def has_environment(box, section):
    return any(item["role"] == "环境" and item.get("ref", "").startswith("A")
               and value(box.sections[item["ref"]], "类型") == "环境"
               for item in section.get("inputs", []))


def check_run_state(req, section):
    changes = req.get("changes") if req.get("op") == "edit" else req
    state = changes.get("state") if isinstance(changes, dict) else None
    converting = False
    if req.get("op") in ("run", "update", "edit"):
        ensure(state != "待执行", "INVALID_STATE", "计划可写在 E 正文，实际启动或尝试后再登记 R", field="state")
        converting = value(section, "状态") == "待执行" and state in WRITABLE_STATES
        ensure(not converting or "inputs" in changes, "INVALID_FIELD", "请核对并提交完整实际 inputs，包含环境", field="inputs")
    return converting


def commit(channel, req, confirm=None, *, source=None):
    ensure(isinstance(req, dict), "INVALID_FIELD", "请提交一个 JSON 对象")
    ensure(isinstance(req.get("op"), str), "INVALID_FIELD", "请指定动作 op")
    req = dict(req)
    skip = False
    if "skip_autocheck" in req:
        skip = req.pop("skip_autocheck")
        ensure(type(skip) is bool and channel == "submit" and source != "web.submit",
               "INVALID_FIELD", "skip_autocheck 仅接受 Agent 提交的布尔值")
    key = (source or channel, short("request_id", req.get("request_id")))
    reviewed = None
    if "override_reason" in req:
        ensure(skip and source == "mcp.submit", "INVALID_FIELD", "override_reason 仅用于 Agent 显式强行写入")
    reason = req.pop("override_reason", None)
    attempt = review_log.Attempt()
    attempt.override_reason = reason
    while True:
        with locked():
            try:
                outcome = _commit_locked(channel, req, confirm, source, key, skip, reviewed, attempt)
            except Exception as exc:
                attempt.finish(data_dir(), exc)
                raise
            if not isinstance(outcome, autocheck.Review):
                attempt.finish(data_dir())
                return outcome
        reviewed = outcome
        reviewed.run(attempt)


def _prepare_files(box, result, event, previous_text):
    req = event["request"]
    op = req["op"]
    fields = req["changes"] if op == "edit" else req
    blobs = {}
    if op == "attach" and req.get("save"):
        event["attachment_file"], blobs = report_files.prepare_attachment(data_dir(), req["location"], req["type"])
        apply_attachment(box, result, event)
    elif op in ("experiment", "asset", "run", "update", "edit", "report") and (
            fields.get("save") or fields.keys() & {"images", "files", "markdown"}):
        doc = document_target(box, result, op)
        if op in ("run", "report"):
            previous_text = None
        if op == "report" or fields.keys() & {"images", "files"} or doc.get("figures") or "![" in fields.get("markdown", ""):
            payload, blobs = report_files.prepare(data_dir(), doc, previous_text, fields)
            event["document"] = payload
            apply_document(box, result, event)
    for digest, content in blobs.items():
        path = report_files.blob_path(data_dir(), digest)
        if path.exists():
            ensure(path.stat().st_size == len(content) and path.read_bytes() == content,
                   "STORE_CONFLICT", "已有同名文件损坏，请检查备份")
    return blobs


def _commit_locked(channel, req, confirm, source, key, skip, reviewed, attempt):
    box, log, previous = load()
    # No-op trash requests still need stable retries after a later restore.
    cache_path = data_dir() / ".noop-receipts.json"
    ensure(not cache_path.is_symlink(), "STORE_CONFLICT", "回执缓存不接受重定向")
    try:
        cache = parse_json(read(cache_path)) if cache_path.exists() else {}
        require(isinstance(cache, dict), "回执缓存格式异常")
    except (OSError, ValueError) as exc:
        raise Rejected("STORE_CONFLICT", f"无法读取回执缓存：{exc}") from None
    cache_key = dump(key)
    if cache_key in cache:
        prior, receipt = cache[cache_key]
        ensure(json.dumps(req, sort_keys=True) == json.dumps(prior, sort_keys=True),
               "REQUEST_CONFLICT", "该请求号已用于不同内容")
        return receipt
    if key in box.requests:
        prior, receipt = box.requests[key]
        ensure(json.dumps(req, sort_keys=True) == json.dumps(prior, sort_keys=True),
               "REQUEST_CONFLICT", "该请求号已用于不同内容")
        return view_status(box, receipt)
    before = views(box)
    legacy = legacy_views(box)
    if not source:
        inspect(before, legacy=legacy)
    event = dict(v=FORMAT, seq=box.sequence + 1, scoped=True,
                 at=datetime.now().astimezone().isoformat(timespec="microseconds"),
                 channel=channel, request=req)
    if source:
        event["source"] = source
    if req.get("op") in ("suggest", "decide"):
        event["tool_only"] = True
    if req.get("op") == "edit" and isinstance(req.get("changes"), dict) and "project" in req["changes"]:
        ensure(source == "web.submit", "FORBIDDEN", "旧资产归属请由库主在工作台确认")
    target = req["target"] if isinstance(req.get("target"), str) else ""
    previous_text = box.sections.get(target, {}).get("markdown")
    old_row = box.records.get(target.split("/")[0])
    # Admission only. Historical runs and retries keep their original receipts.
    section = box.sections.get(target, {})
    review = source not in ("web.submit", "web.owner") and req["op"] not in ("project", "suggest", "decide")
    prior = autocheck.snapshot(section) if review and req.get("op") in ("edit", "handoff", "update") else {}
    converting = check_run_state(req, section)
    keep_env = "/" in target and has_environment(box, section)
    was_env = target.startswith("A") and section and value(section, "类型") == "环境"
    existing = dependencies(box, section) if not converting and req["op"] in ("edit", "update") else set()
    previous_refs = set(references(old_row)) if old_row else set()
    result = dict(box.apply_current(channel, req, event["at"], tool_only=event.get("tool_only", False)),
                  ok=True, request_id=key[1])
    if req["op"] in ("run", "asset", "edit", "update"):
        for ref in dependencies(box, box.sections[result["id"]]) - existing:
            ensure(not deletion(box.records[ref.split("/")[0]], box.sections[ref]), "RECORD_DELETED",
                   f"{ref} 已移入回收站，请先恢复或选择其他记录", ref=ref)
    if req["op"] == "run" or converting or (keep_env and req["op"] in ("edit", "update")):
        ensure(has_environment(box, box.sections[result["id"]]),
               "INVALID_FIELD", "运行须在 inputs 中登记环境，role 填环境，ref 填本项目环境资产编号", field="inputs")
    if was_env and req["op"] == "edit" and value(section, "类型") != "环境":
        for run, details in box.sections.items():
            if "/" in run and any(item.get("ref") == target and item["role"] == "环境"
                                  for item in details.get("inputs", [])):
                ensure(has_environment(box, details), "INVALID_FIELD",
                       f"请先为 {run} 登记其他环境，再修改资产类型", field="kind")
    if result.get("changed") is False:
        cache[cache_key] = [req, result]
        atomic(cache_path, dump(cache))
        return result
    if req["op"] in ("report", "asset", "location") and "location" in req:
        check_location(req["location"])
    if req["op"] == "edit" and "location" in req["changes"]:
        check_location(req["changes"]["location"])
    if req["op"] in SKILL_ACTIONS:
        ensure(source == "web.owner", "FORBIDDEN", "请在 WebUI 资产页确认 Skill 变更")
    touched = {result[k].split("/")[0] for k in ("id", "previous_id") if k in result}
    for record_id in touched if source else ():
        row = box.records.get(record_id)
        if row:
            path = data_dir() / row["path"]
            try:
                current = read(path) if path.is_file() and path.resolve() == path else None
            except (OSError, UnicodeError):
                raise Rejected("STORE_CONFLICT", f"受影响的记录副本无法读取 {row['id']}") from None
            ensure(not path.is_symlink() and path.resolve() == path
                   and (not path.exists() or (current is not None and current in (before.get(path), legacy.get(path)))),
                   "STORE_CONFLICT", f"受影响的记录副本已改动 {row['id']}")
    page_conflict = False
    try:
        inspect_page(box, allow_missing=True, allow_stale=True)
    except Rejected:
        if not source:
            raise
        page_conflict = True
    if channel == "owner" and reviewed is None:
        ensure(confirm and confirm(), "FORBIDDEN", "库主未确认")
    op = req["op"]
    blobs = _prepare_files(box, result, event, previous_text)
    check_project_refs(box, result, previous_refs)
    # Source is assigned by the authenticated route, never read from request fields.
    if review:
        record = box.records[result["id"].split("/")[0]]
        decision = autocheck.admit(data_dir(), atomic, key, req, record["project"],
                                   box.sections[result["id"]], prior, event.get("document") or event.get("attachment_file"),
                                   skip, reviewed, box.records, attempt)
        if isinstance(decision, autocheck.Review):
            return decision
        event["autocheck"] = decision
    for digest, content in blobs.items():
        path = report_files.blob_path(data_dir(), digest)
        if not path.exists():
            atomic(path, content)
    event["receipt"] = result
    attach_source(box, event, result)
    record_revision(box, result, event["seq"], event)
    event["checksum"] = checksum(previous, event)
    box.checkpoint = event["checksum"]
    atomic(data_dir() / LOG, log.rstrip("\n") + ("\n" if log else "") + dump(event) + "\n")
    if "autocheck" in event:
        if attempt.data:
            attempt.data.update(seq=event["seq"], written=True, target=result["id"], outcome=event["autocheck"]["outcome"])
        result = dict(result, autocheck=event["autocheck"])
        autocheck.clear_retry(data_dir(), key, atomic)
    try:
        if source:
            publish(box, before, None if page_conflict else reader(box), changed_only=True)
        else:
            publish(box, before, reader(box))
    except (OSError, ValueError):
        return dict(result, view_status="stale")
    return dict(result, view_status="stale") if page_conflict else result
