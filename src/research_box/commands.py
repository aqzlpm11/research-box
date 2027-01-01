"""Coordinate authorized writes, review and publication."""
from copy import deepcopy
from datetime import datetime
import json
import re

from . import autocheck, report_files, review_log
from .admission import WRITABLE_STATES, require
from .catalogue import deletion, value
from .history import apply_attachment, apply_document, attach_source, document_target, load, record_revision, batch_receipt, remember_places
from .projections import inspect, inspect_page, legacy_views, publish, view_status, views
from .reader import read_experiment_ids, reader
from .relations import references, section_mentions
from .storage import FAVORITE_FILE, FORMAT, LOG, PIN_FILE, atomic, checksum, data_dir, dump, locked, read
from .validation import (
    EDIT_FIELDS, RUN_ID, Rejected, SKILL_ACTIONS, check_start, check_location,
    ensure, parse_json, rename_document, short,
)


def check_project_refs(box, result, previous):
    row = box.records.get(result.get("id", "").split("/")[0])
    if row:
        for _, ref, _ in set(references(row)) - previous:
            other = box.records.get(ref.split("/")[0])
            if other and other["id"][0] in "EA":
                ensure(other["project"] == row["project"], "INVALID_FIELD",
                       f"不能跨项目引用 @{ref}，请在当前项目登记或选择记录", ref=ref)


def set_pin(req, snapshot=None):
    return _set_experiment_flag(req, snapshot, "pinned", PIN_FILE, "置顶")


def set_favorite(req, snapshot=None):
    return _set_experiment_flag(req, snapshot, "favorite", FAVORITE_FILE, "收藏")


def _set_experiment_flag(req, snapshot, field, filename, label):
    ensure(isinstance(req, dict) and set(req) == {"target", field} and
           isinstance(req[field], bool) and isinstance(req["target"], str) and
           re.fullmatch(r"E[0-9]{3,}", req["target"]), "INVALID_FIELD", f"请指定实验编号和{label}状态")
    key = req["target"]
    with locked():
        box = snapshot() if snapshot else load(collect_previous=False)[0]
        row = box.records.get(key)
        ensure(row and not row.get("deleted"), "UNKNOWN_REF", f"找不到可{label}的实验")
        ids = read_experiment_ids(filename)
        if (key in ids) != req[field]:
            if req[field]:
                ids.add(key)
            else:
                ids.remove(key)
            atomic(data_dir() / filename, dump(sorted(ids)))
        return {"ok": True, field: key in ids}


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


def commit(channel, req, confirm=None, *, source=None, reads=None):
    ensure(isinstance(req, dict), "INVALID_FIELD", "请提交一个 JSON 对象")
    ensure(isinstance(req.get("op"), str), "INVALID_FIELD", "请指定动作 op")
    req = dict(req)
    batch = None
    if req["op"] == "edit" and "items" in req:
        ensure(channel == "submit" and source == "mcp.submit", "FORBIDDEN", "仅限 MCP submit")
        batch = _Batch(req)
    if req["op"] == "edit_times":
        ensure(channel == "submit" and source == "mcp.submit" and
               set(req) == {"op", "project", "items", "request_id"}, "INVALID_FIELD", "旧动作仅支持原样重试")
    skip = False
    if "skip_autocheck" in req:
        ensure(not _organizing(req), "INVALID_FIELD", "免审编辑不接受跳审参数")
        skip = req.pop("skip_autocheck")
        ensure(type(skip) is bool and channel == "submit" and source != "web.submit",
               "INVALID_FIELD", "skip_autocheck 仅接受 Agent 提交的布尔值")
    key = (source or channel, short("request_id", req.get("request_id")))
    reviewed = None
    if "override_reason" in req:
        ensure(skip and source == "mcp.submit", "INVALID_FIELD", "override_reason 仅用于 Agent 显式强行写入")
    reason = req.pop("override_reason", None)
    attempt = batch or review_log.Attempt()
    if not batch:
        attempt.override_reason = reason
    while True:
        with locked():
            try:
                outcome = _commit_locked(channel, req, confirm, source, key, skip, reviewed, attempt, reads)
            except Exception as exc:
                attempt.finish(data_dir(), exc)
                raise
            if not isinstance(outcome, (autocheck.Review, _Batch)):
                attempt.finish(data_dir())
                return outcome
        reviewed = outcome
        if batch:
            batch.run()
        else:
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
    if not blobs:
        return blobs
    storage = data_dir()
    for digest, content in blobs.items():
        path = report_files.blob_path(storage, digest)
        if path.exists():
            ensure(path.stat().st_size == len(content) and path.read_bytes() == content,
                   "STORE_CONFLICT", "已有同名文件损坏，请检查备份")
    return blobs


def _commit_locked(channel, req, confirm, source, key, skip, reviewed, attempt, reads):
    organizing = _organizing(req)
    batch = isinstance(attempt, _Batch)
    box, log, _ = reads.fork() if reads is not None else load(collect_previous=False)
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
        return view_status(box, deepcopy(receipt))
    ensure(req["op"] != "edit_times", "INVALID_FIELD", "请用 edit 和 items 批量编辑")
    before = views(box)
    legacy = legacy_views(box)
    if not source:
        inspect(before, legacy=legacy)
    if batch:
        return _edit_many(box, req, log, before, legacy, cache, reads, attempt, reviewed is not None)
    event = dict(v=FORMAT, seq=box.sequence + 1, scoped=True,
                 at=datetime.now().astimezone().isoformat(timespec="microseconds"),
                 channel=channel, request=req)
    if source:
        event["source"] = source
    if req.get("op") in ("suggest", "decide"):
        event["tool_only"] = True
    review = (not organizing and source not in ("web.submit", "web.owner")
              and req["op"] not in ("project", "suggest", "decide"))
    result, prior, blobs = _record_change(box, event, review)
    if result.get("changed") is False:
        cache[cache_key] = [req, result]
        atomic(cache_path, dump(cache))
        return result
    touched = {result[k].split("/")[0] for k in ("id", "previous_id") if k in result}
    page_conflict = _check_views(box, touched, before, legacy, source)
    if channel == "owner" and reviewed is None:
        ensure(confirm and confirm(), "FORBIDDEN", "库主未确认")
    # Source is assigned by the authenticated route, never read from request fields.
    if review:
        record = box.records[result["id"].split("/")[0]]
        decision = autocheck.admit(data_dir(), atomic, key, req, record["project"],
                                   box.sections[result["id"]], prior, event.get("document") or event.get("attachment_file"),
                                   skip, reviewed, box.records, attempt, blobs)
        if isinstance(decision, autocheck.Review):
            return decision
        event["autocheck"] = decision
    _write_blobs(blobs)
    _stage(box, event, result)
    log, raw = _store(log, [event])
    if "autocheck" in event:
        if attempt.data:
            attempt.data.update(seq=event["seq"], written=True, target=result["id"], outcome=event["autocheck"]["outcome"])
        result = dict(result, autocheck=event["autocheck"])
        autocheck.clear_retries(data_dir(), [key], atomic)
    if reads is not None:
        box.requests[key] = (deepcopy(req), dict(result))
    return _publish(box, before, page_conflict, source, result, reads, log, raw)


def _check_views(box, touched, before, legacy, source):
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
    try:
        inspect_page(box, allow_missing=True, allow_stale=True)
    except Rejected:
        if not source:
            raise
        return True
    return False


def _stage(box, event, result):
    event["receipt"] = result
    attach_source(box, event, result)
    if hasattr(box, "snapshot_bypasses"):
        if event.get("autocheck", {}).get("outcome") in ("fallback", "overridden"):
            box.snapshot_bypasses.append(event)
        if result.get("id", "").startswith("A") and event["request"]["op"] in ("asset", "edit", "location"):
            remember_places(box, result["id"], event["request"], event["at"], False)
    record_revision(box, result, event["seq"], event)
    event["checksum"] = checksum(box.checkpoint, event)
    box.checkpoint = event["checksum"]


def _store(log, events):
    log = log.rstrip("\n") + ("\n" if log else "") + "".join(dump(event) + "\n" for event in events)
    raw = log.encode("utf-8")
    atomic(data_dir() / LOG, raw)
    return log, raw


def _publish(box, before, page_conflict, source, result, reads, log, raw):
    try:
        if source:
            publish(box, before, None if page_conflict else reader(box), changed_only=True)
        else:
            publish(box, before, reader(box))
    except (OSError, ValueError):
        return dict(result, view_status="stale")
    if reads is not None:
        reads.committed(box, log, raw)
    return dict(result, view_status="stale") if page_conflict else result


def _organizing(req):
    changes = req.get("changes")
    return (req.get("op", "edit") == "edit" and isinstance(changes, dict)
            and changes.keys() <= {"occurred_at", "attachments"})


def _record_change(box, event, review):
    """Apply one action to the private copy, including all current admission checks."""
    req, channel, source = event["request"], event["channel"], event.get("source")
    if req.get("op") == "edit" and isinstance(req.get("changes"), dict) and "project" in req["changes"]:
        ensure(source == "web.submit", "FORBIDDEN", "旧资产归属请由库主在工作台确认")
    target = req["target"] if isinstance(req.get("target"), str) else ""
    previous_text = box.sections.get(target, {}).get("markdown")
    old_row = box.records.get(target.split("/")[0])
    # Admission only. Historical runs and retries keep their original receipts.
    section = box.sections.get(target, {})
    prior = autocheck.snapshot(section) if review and req.get("op") in ("edit", "handoff", "update") else {}
    if review and old_row and "handoff" in req and req["op"] in ("run","update"):
        prior["_handoff"] = value(old_row["sections"][0],"交接")
    if section and review and req["op"] in ("edit","handoff","update"):
        prior["_figures"] = section.get("figures", [])
        prior["title"] = section["label"].partition(" ")[2] if "/" in target else old_row["title"]
    changes = req.get("changes")
    if req["op"] == "run":
        check_start(req.get("occurred_at"), run=True)
    elif req["op"] == "experiment" and "occurred_at" in req:
        check_start(req["occurred_at"])
    if req["op"] == "edit" and isinstance(changes, dict):
        stamp = changes.get("occurred_at")
        if stamp is not None and stamp != section.get("occurred_at"):
            check_start(stamp)
    if req["op"] == "edit" and isinstance(changes, dict) and "title" in changes:
        ensure("markdown" not in changes, "INVALID_FIELD", "title 和 markdown 只能提供一种")
        if previous_text is not None:
            title = changes["title"]
            text = rename_document(previous_text, title)
            ensure(report_files.nodes(previous_text).keys() == report_files.nodes(text).keys(),
                   "INVALID_FIELD", "只改标题不能更改随文文件")
            event["title_edit"] = title
            expanded = {k: v for k, v in changes.items() if k != "title"}
            req = event["request"] = dict(req, changes=dict(expanded, markdown=text))
    converting = check_run_state(req, section)
    keep_env = "/" in target and has_environment(box, section)
    was_env = target.startswith("A") and section and value(section, "类型") == "环境"
    existing = dependencies(box, section) if not converting and req["op"] in ("edit", "update") else set()
    previous_refs = set(references(old_row)) if old_row else set()
    result = dict(box.apply_current(channel, req, event["at"], tool_only=event.get("tool_only", False)),
                  ok=True, request_id=req["request_id"])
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
    if req["op"] in ("report", "asset", "location") and "location" in req:
        check_location(req["location"])
    if req["op"] == "edit" and "location" in req["changes"]:
        check_location(req["changes"]["location"])
    if req["op"] in SKILL_ACTIONS:
        ensure(source == "web.owner", "FORBIDDEN", "请在 WebUI 资产页确认 Skill 变更")
    blobs = _prepare_files(box, result, event, previous_text)
    check_project_refs(box, result, previous_refs)
    return result, prior, blobs


def _write_blobs(blobs):
    if not blobs:
        return
    storage = data_dir()
    for digest, content in blobs.items():
        path = report_files.blob_path(storage, digest)
        if not path.exists():
            atomic(path, content)


def _batch_error(issues):
    codes = {item["code"] for item in issues}
    raise Rejected(codes.pop() if len(codes) == 1 else "INVALID_FIELD",
                   "整批未写入，请核对 issues 并重读冲突项", issues=issues)


def _issue(index, target, exc):
    issue = dict(index=index, target=target if isinstance(target, str) else None, **exc.error)
    if isinstance(exc, autocheck.Blocked):
        details = dict(exc.response["autocheck"])
        details["retry"] = ("整批未写入，修正后换新请求号提交全部条目。"
                            + ("保留原文时，30 分钟内原号原清单只在该项加 skip_autocheck=true，"
                               "明确拒绝还需在该项加 override_reason。" if details["can_skip"] else "该项不可跳过。"))
        issue["autocheck"] = details
    return issue


class _Batch:
    """Per-request review state. No working copy survives the unlocked model calls."""
    def __init__(self, req):
        ensure({"items", "op", "project", "request_id"} <= req.keys()
               <= {"items", "op", "project", "request_id", "actor"}
               and isinstance(req["items"], list) and req["items"],
               "INVALID_FIELD", "批量 edit 需要 project、request_id 和非空 items，可附 actor")
        short("project", req["project"])
        if "actor" in req:
            short("actor", req["actor"])
        self.skips = {}
        self.attempts = {}
        self.pending = {}
        self.decisions = {}
        items = []
        for i, item in enumerate(req["items"]):
            ensure(isinstance(item, dict), "INVALID_FIELD", "items 条目需要对象", index=i)
            item = dict(item)
            if "skip_autocheck" in item or "override_reason" in item:
                ensure(type(item.get("skip_autocheck")) is bool and
                       ("override_reason" not in item or item["skip_autocheck"]),
                       "INVALID_FIELD", "仅在对应条目明确跳过时可给理由", index=i)
                self.skips[i] = (item.pop("skip_autocheck"), item.pop("override_reason", None))
            items.append(item)
        req["items"] = items
        self.revisions = [item.get("rev") for item in items]
        self.identity = autocheck.digest(req)
        self.diagnostic = review_log.Batch(req["request_id"], len(items))

    def run(self):
        for i, review in self.pending.items():
            review.run(self.attempts[i])

    def finish(self, base, error=None):
        active = {i: a for i, a in self.attempts.items()
                  if a.data and (i not in self.pending or "fingerprint" in a.data)}
        if active:
            self.diagnostic.finish(base, active, error)

    def key(self, edit, index):
        return ("mcp.submit", edit["request_id"], self.identity, index)

    def review(self, box, prepared, second, blobs):
        issues = []
        passes = autocheck.BatchPasses(data_dir())
        # Hash only the referenced records, without generated timestamps or sibling edits.
        changes = {edit["target"]: (edit["changes"], event.get("document")) for edit,event,_,_ in prepared}
        versions = {edit["target"].split("/")[0]:self.revisions[i] for i,(edit,*_) in enumerate(prepared)}

        def evidence(target):
            section = box.sections[target]
            refs = dependencies(box,section) | set(section_mentions(section))
            direct = {}
            for ref in refs:
                ref = box.moved.get(ref,ref)
                parent = ref.split("/")[0]
                if ref in box.sections:
                    s = box.sections[ref]
                    row = box.records[parent]
                    direct[ref] = (versions.get(parent,row["rev"]),row["title"],autocheck.snapshot(s),
                                   s.get("label"),s.get("figures"),changes.get(ref))
            return versions[target.split("/")[0]], direct

        for i, (edit, event, result, prior) in enumerate(prepared):
            if _organizing(edit):
                continue
            target = edit["target"]
            # Recheck a cached/waived item without replacing the first attempt's diagnostic.
            rechecking = second and i not in self.pending
            attempt = review_log.Attempt() if rechecking else self.attempts.setdefault(i, review_log.Attempt())
            skip, attempt.override_reason = self.skips.get(i, (False, None))
            try:
                decision = autocheck.admit(data_dir(), atomic, self.key(edit, i), edit,
                    box.records[target.split("/")[0]]["project"], box.sections[target], prior,
                    event.get("document"), skip, self.pending.get(i), box.records, attempt, blobs,
                    passes=passes, evidence=evidence(target))
                if isinstance(decision, autocheck.Review):
                    ensure(not second, "AUTOCHECK_CONTEXT_CHANGED", "审查上下文变化，请重新提交")
                    self.pending[i] = decision
                else:
                    if rechecking:
                        ensure(decision == self.decisions[i] and passes.keys.get(i)==self.passes.keys.get(i),
                               "AUTOCHECK_CONTEXT_CHANGED", "审查策略、依赖或材料已变化")
                    self.decisions[i] = event["autocheck"] = decision
            except Rejected as exc:
                if exc.error["code"] == "AUTOCHECK_REJECTED":
                    attempt.data["reason"] = "模型拒绝"
                issues.append(_issue(i, target, exc))
        if issues:
            if second and all(x["code"] in ("AUTOCHECK_REJECTED","AUTOCHECK_UNAVAILABLE") for x in issues):
                passes.update(atomic, self.pending)
            _batch_error(issues)
        self.passes = passes
        return second or not self.pending


def _batch_targets(box, req, batch):
    """All user-supplied versions refer to the same pre-batch snapshot."""
    project = req["project"]
    ensure(project in box.projects, "PROJECT_CLOSED", "项目未开放")
    issues, seen, parents = [], set(), set()
    pattern = f"[EA][0-9]{{3,}}|{RUN_ID}"
    for index, item in enumerate(req["items"]):
        target = item.get("target")
        try:
            ensure(set(item) == {"target", "rev", "changes"}
                   and type(item["rev"]) is int and item["rev"] > 0
                   and isinstance(target, str) and re.fullmatch(pattern, target)
                   and isinstance(item["changes"], dict) and item["changes"],
                   "INVALID_FIELD", "每项需要 target、批前正整数 rev 和非空 changes")
            ensure(not item["changes"].keys() & {"project", "parent", "parent_rev"},
                   "INVALID_FIELD", "批量编辑不允许移动运行或变更项目")
            kind = "R" if "/" in target else target[0]
            ensure(item["changes"].keys() <= set(EDIT_FIELDS[kind])
                   and not {"title", "markdown"} <= item["changes"].keys(),
                   "INVALID_FIELD", "该目标不支持这些字段或字段组合")
            ensure(target not in seen, "DUPLICATE", "同一编号只提交一次")
            seen.add(target)
            parent = target.split("/")[0]
            row = box.records.get(parent)
            ensure(row and row["project"] == project, "UNKNOWN_REF", "本项目找不到该编号")
            box.target(dict(op="edit", target=target, rev=item["rev"]), pattern)
            if _organizing(item):
                ensure(index not in batch.skips, "INVALID_FIELD", "免审编辑不接受跳审参数")
            if item["changes"].keys() == {"occurred_at"}:
                date = item["changes"]["occurred_at"]
                current = box.sections[target].get("occurred_at")
                ensure(current != date and not (date is None and not current),
                       "DUPLICATE", "开始时间未变化，请移除该项")
                if date is not None:
                    check_start(date)
            parents.add(parent)
        except Rejected as exc:
            issues.append(_issue(index, target, exc))
    if issues:
        _batch_error(issues)
    return parents


def _edit_many(box, req, log, before, legacy, noop, cache, batch, second):
    parents = _batch_targets(box, req, batch)
    source = "mcp.submit"
    page_conflict = _check_views(box, parents, before, legacy, source)
    prepared, blobs = [], {}
    for i, item in enumerate(req["items"]):
        target = item["target"]
        parent = target.split("/")[0]
        rid = req["request_id"] if i == 0 else "edit-" + autocheck.digest([batch.identity, i])
        ensure(not i or (rid != req["request_id"] and (source, rid) not in box.requests
                         and dump((source, rid)) not in noop), "REQUEST_CONFLICT", "批内请求号冲突，请换号")
        edit = dict(item, op="edit", request_id=rid, rev=box.records[parent]["rev"])
        if "actor" in req:
            edit["actor"] = req["actor"]
        event = dict(v=FORMAT, seq=box.sequence + i + 1, scoped=True, at=datetime.now().astimezone().isoformat(
                     timespec="microseconds"), channel="submit", source=source, request=edit)
        if i:
            event["edit_part"] = req["request_id"]
        else:
            event["edit_batch"] = dict(project=req["project"], count=len(req["items"]))
        try:
            result, prior, files = _record_change(box, event, not _organizing(edit))
        except Rejected as exc:
            _batch_error([_issue(i, target, exc)])
        prepared.append((edit, event, result, prior))
        blobs.update(files)
    if not batch.review(box, prepared, second, blobs):
        return batch
    _write_blobs(blobs)
    decisions = {}
    events = []
    for edit, event, receipt, _ in prepared:
        _stage(box, event, receipt)
        if "autocheck" in event:
            decisions[edit["target"]] = event["autocheck"]
            receipt = dict(receipt, autocheck=event["autocheck"])
        box.requests[source, edit["request_id"]] = edit, receipt
        events.append(event)
    result = batch_receipt(req, {key: box.records[key]["rev"] for key in sorted(parents)}, decisions)
    box.requests[source, req["request_id"]] = deepcopy((req, result))
    log, raw = _store(log, events)
    for i, attempt in batch.attempts.items():
        edit, event, _, _ = prepared[i]
        if attempt.data:
            attempt.data.update(seq=event["seq"], written=True, target=edit["target"],
                                outcome=event["autocheck"]["outcome"])
    batch.passes.update(atomic)
    autocheck.clear_retries(data_dir(), (batch.key(item[0], i) for i,item in enumerate(prepared)), atomic)
    return _publish(box, before, page_conflict, source, result, cache, log, raw)
