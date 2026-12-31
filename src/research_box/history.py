"""Read-only ledger replay and revision lookup."""
from copy import copy, deepcopy
import re
from threading import Lock

from . import settings
from .admission import require
from .catalogue import Box, attachments, report_at
from .projections import inspect_page, legacy_view, projection
from .relations import references
from .storage import FOLDERS, FORMAT, LOG, check_legacy, checksum, data_dir, read, snapshot_access
from .validation import Rejected, ensure, parse_json, short


def scope_assets(rows, projects):
    """Resolve the pre-project asset catalogue once, before replaying scoped events."""
    assets = {r["id"]: set() for r in rows if r["id"].startswith("A") and not r["project"]}
    if not assets:
        return
    owners = {r["id"]: r["project"] for r in rows}
    for row in rows:
        for _, ref, _ in references(row):
            target = ref.split("/")[0]
            if target in assets and row["project"]:
                assets[target].add(row["project"])
            if row["id"] in assets and owners.get(target):
                assets[row["id"]].add(owners[target])
    for row in rows:
        if row["id"] in assets:
            candidates = assets[row["id"]] or projects
            if len(candidates) == 1:
                row["project"] = next(iter(candidates))


def legacy_location(box, req):
    if req["op"] != "location" or not req.keys() & {"status", "basis"}:
        return req, False
    status = req.get("status")
    require(status in ("未核验", "已核验", "暂不可达", "已失效")
            and (status == "未核验" or "basis" in req), "旧位置状态异常")
    if "basis" in req:
        short("basis", req["basis"])
    prior = box.legacy_places.get(req["target"], {}).get(req["location"], [])
    changed = not prior or (prior[-1]["status"], prior[-1]["basis"]) != (status, req.get("basis", ""))
    return {k: v for k, v in req.items() if k not in ("status", "basis")}, changed


def remember_places(box, key, req, at, changed):
    """Only for byte-exact comparisons with pre-0.0.28 projections."""
    old = box.legacy_places.get(key, {})
    current = {}
    section = box.sections[key]
    if "locations" not in section and any(line.startswith("- 位置：") for line in section["body"].splitlines()):
        return
    for item in section.get("locations", []):
        path = item["location"]
        checks = old.get(path, [])
        explicit = changed and path == req.get("location")
        if not checks or explicit:
            checks.append(dict(at=at, status=req["status"] if explicit else "未核验",
                               basis=req.get("basis", "") if explicit else ""))
        current[path] = checks
    box.legacy_places[key] = current


def load(until=None, *, storage=None, on_bypass=None, collect_previous=True):
    """Replay all facts. Only recovery needs the previous Markdown projections."""
    log = _read_log(storage)
    box = _replay(log, until, on_bypass=on_bypass, collect_previous=collect_previous)
    return box, log, box.checkpoint


class ReadCache:
    """One verified read snapshot per server. Writers only mutate private copies."""
    def __init__(self):
        self.lock = Lock()
        self.box = None
        self.raw = None
        self.buffer = bytearray()

    def current(self):
        with self.lock:
            # Compare contents, not timestamps: independent writers and restored files
            # must be visible, even for same-size edits with preserved mtime.
            raw = _read_log(None, binary=True, buffer=self.buffer)
            if raw != self.raw:
                try:
                    log = raw.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
                except UnicodeError as exc:
                    raise Rejected("STORE_CONFLICT", f"无法读取 {LOG}：{exc}") from None
                bypasses = []
                box = _replay(log, collect_previous=False, on_bypass=bypasses.append)
                box.snapshot_bypasses = bypasses
                box.snapshot_log = log
                self.box = box
                self.raw = bytes(raw)
            return self.box

    def audit(self, *, on_bypass):
        """Match load's callback contract. Always join against fresh SQLite rows."""
        box = self.current()
        for event in box.snapshot_bypasses:
            on_bypass(event)
        return box, box.snapshot_log, box.checkpoint

    def fork(self):
        """Called under the store lock. No mutable state escapes to the writer."""
        box = copy(self.current())
        log = vars(box).pop("snapshot_log")
        # Derived for one revision only. Reader and MCP relations have different ordering.
        for key in ("snapshot_links", "snapshot_relations", "snapshot_folds", "snapshot_blob"):
            vars(box).pop(key, None)
        # Keep the sealed page for byte comparison and append to the audit events.
        # A historical prefix can be reused subject to committed()'s project check.
        cut = vars(box).pop("snapshot_history", None)
        # Append-only indices. Writers add keys but never mutate past receipts.
        memo = {id(box.requests): box.requests.copy(), id(box.revisions): box.revisions.copy()}
        draft = deepcopy(box, memo)
        if cut:
            draft.snapshot_history = cut  # read-only prefix of this exact log
        return draft, log, box.checkpoint

    def committed(self, box, log, raw):
        # Ownership transfers after the atomic write. current() always rechecks
        # the complete file before returning this snapshot.
        # Only our own verified append can carry a historical cut forward.
        # Later asset assignment can change its historical project attribution.
        cut = getattr(box, "snapshot_history", None)
        if cut and any(row["project"] != box.records[key]["project"]
                       for key, row in cut[1].records.items() if key.startswith("A")):
            del box.snapshot_history
        box.snapshot_log = log
        with self.lock:
            self.box, self.raw = box, raw


def _read_log(storage, *, binary=False, buffer=None):
    base = storage or data_dir()
    log_path = base / LOG
    if storage is None and base == settings.current(settings.ROOT).file.parent / "data" and (settings.ROOT / LOG).exists():
        check_legacy(base)
    try:
        require(not log_path.is_symlink() and log_path.resolve() == log_path, "账本不接受重定向")
        if log_path.exists():
            with snapshot_access(log_path):
                if binary and buffer is not None:
                    with log_path.open("rb") as stream:
                        length = stream.readinto(buffer)
                        if length < len(buffer):
                            del buffer[length:]
                        buffer.extend(stream.read())
                    log = buffer
                else:
                    log = log_path.read_bytes() if binary else read(log_path)
        else:
            for name in FOLDERS:
                folder = base / name
                require(not folder.is_symlink() and folder.resolve() == folder
                        and (not folder.exists() or not any(folder.iterdir())),
                        "正式记录目录已有内容，请从备份恢复账本")
            inspect_page(Box(), allow_missing=True, storage=base)
            log = b"" if binary else ""
    except (OSError, ValueError) as exc:
        raise Rejected("STORE_CONFLICT", f"无法读取 {LOG}：{exc}") from None
    return log


def batch_receipt(request, revs, decisions):
    result = dict(ok=True, request_id=request["request_id"], count=len(request["items"]), revs=revs)
    if decisions:
        result["autocheck"] = decisions
    return result


def user_request(event):
    req = event["request"]
    if "title_edit" not in event:
        return req
    changes = dict(req["changes"])
    changes.pop("markdown")
    changes["title"] = event["title_edit"]
    return dict(req, changes=changes)


class _EditBatch:
    """Rebuild the external request from contiguous, individually replayable edits."""
    def __init__(self, event):
        self.legacy = "time_batch" in event
        self.prefix = "time" if self.legacy else "edit"
        meta = event[self.prefix + "_batch"]
        require(set(meta) == {"project", "count"} and type(meta["count"]) is int
                and meta["count"] > 0, "编辑批次头异常")
        self.count = meta["count"]
        req = event["request"]
        self.request = dict(op="edit_times" if self.legacy else "edit", project=meta["project"],
                            request_id=req["request_id"], items=[])
        if "actor" in req:
            self.request["actor"] = req["actor"]
        self.targets = set()
        self.initial = {}
        self.revs = {}
        self.decisions = {}

    def add(self, event, row):
        req = user_request(event)
        part = self.prefix + ("_part" if self.targets else "_batch")
        fields = {"v", "seq", "scoped", "at", "channel", "request", "source", "receipt", part}
        if not self.legacy:
            fields.update({"document", "autocheck", "title_edit"})
        require(part in event and set(event) <= fields
                and event["v"] == 2 and event["scoped"] is True and event["channel"] == "submit"
                and event["source"] == "mcp.submit"
                and (not self.targets or event[part] == self.request["request_id"])
                and req.get("actor") == self.request.get("actor")
                and req["op"] == "edit" and not req["changes"].keys() & {"parent", "parent_rev", "project"}
                and row and row["project"] == self.request["project"]
                and req["target"] not in self.targets, "编辑批次条目异常")
        self.targets.add(req["target"])
        rev = self.initial.setdefault(row["id"], row["rev"])
        item = dict(target=req["target"], rev=rev)
        if self.legacy:
            require(set(req) == {"op", "request_id", "target", "rev", "changes"}
                    and set(req["changes"]) == {"occurred_at"}, "旧时间批次异常")
            item["occurred_at"] = req["changes"]["occurred_at"]
        else:
            item["changes"] = req["changes"]
        if "autocheck" in event:
            self.decisions[req["target"]] = event["autocheck"]
        self.request["items"].append(item)

    def finished(self, box, row):
        self.revs[row["id"]] = row["rev"]
        if len(self.targets) == self.count:
            key = ("mcp.submit", self.request["request_id"])
            box.requests[key] = self.request, batch_receipt(self.request, self.revs, self.decisions)
            return True
        return False


def _replay(log, until=None, *, on_bypass=None, collect_previous=True):
    box = Box()
    box.scoped = False
    previous = ""
    format_seen = 1
    batch = None
    for i, line in enumerate(log.removesuffix("\n").split("\n") if log else (), 1):
        if until is not None and i > until:
            break
        try:
            event = parse_json(line)
            digest = event.pop("checksum")
            require(digest == checksum(previous, event), "校验不匹配")
            ver, channel, req, at = (event[k] for k in ("v", "channel", "request", "at"))
            require(type(ver) is int and format_seen <= ver <= FORMAT, "未知版本或历史版本倒退")
            format_seen = ver
            if event.get("scoped") and not box.scoped:
                scope_assets(box.records.values(), box.projects)
                box.scoped = True
            target = req.get("target", "").split("/")[0]
            old = box.records.get(target)
            if "time_batch" in event or "edit_batch" in event:
                require(batch is None, "编辑批次交错")
                batch = _EditBatch(event)
            require(batch is not None or not {"time_part", "edit_part"} & event.keys(), "编辑批次缺少开头")
            # Only the pre-batch projection could have been on disk at publication.
            first = not batch or target not in batch.initial
            if batch:
                batch.add(event, old)
            old_view = (projection(old), legacy_view(box, old)) if old and collect_previous and first else None
            if collect_previous and req["op"] == "edit" and "parent" in req["changes"]:
                box.previous_views[target] = old_view
                old_view = (projection(box.records[req["changes"]["parent"]]),)
            if ver == 1:
                result = box.apply(channel, req, at)
                if req["op"] in {"suggest", "decide"}:
                    item = box.suggestions[result["id"]]
                    item["rev"] = item.get("rev", 0) + 1
                    if req["op"] == "decide":
                        item.setdefault("decisions", []).append(
                            dict(decision=req["decision"], reason=req["reason"], reviewed=at))
                    result["rev"] = item["rev"]
            else:
                require(event["seq"] == i, "操作顺序不连续")
                key = (event.get("source", channel), req["request_id"])
                require(key not in box.requests, "重复请求号")
                # Format 1 embedded the initial address in the body without a timestamp.
                if old and target.startswith("A") and target not in box.legacy_places:
                    box.legacy_places[target] = {
                        line.removeprefix("- 位置："): [dict(status="未核验", basis="")]
                        for line in old["sections"][0]["body"].splitlines() if line.startswith("- 位置：")
                    }
                clean, changed = legacy_location(box, req)
                result = dict(box.apply_current(channel, clean, at, legacy_change=changed,
                                                finding=event.get("finding"),
                                                tool_only=event.get("tool_only", False)),
                              ok=True, request_id=key[1])
                if "document" in event:
                    apply_document(box, result, event)
                if "attachment_file" in event or (req["op"] == "attach" and req.get("save")):
                    apply_attachment(box, result, event)
                require(result == event["receipt"], "回执不匹配")
                receipt = dict(result, autocheck=event["autocheck"]) if "autocheck" in event else result
                box.requests[key] = (user_request(event), receipt)
                if on_bypass and receipt.get("autocheck", {}).get("outcome") in ("fallback", "overridden"):
                    on_bypass(event)
                attach_source(box, event, result)
                if result.get("id", "").startswith("A") and req["op"] in ("asset", "edit", "location"):
                    remember_places(box, result["id"], req, at, changed)
            record_revision(box, result, i, event, old_view)
            if batch and batch.finished(box, old):
                batch = None
            previous = digest
            box.checkpoint = digest
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise Rejected("STORE_CONFLICT", f"{LOG} 第 {i} 条异常：{exc}") from None
    if batch and (until is None or box.sequence != until):
        raise Rejected("STORE_CONFLICT", "编辑批次未完整入账，请核对账本")
    if not box.scoped:
        scope_assets(box.records.values(), box.projects)
        box.scoped = True
    return box


def record_revision(box, result, seq, event, old_view=None):
    box.sequence = seq
    if "id" not in result:
        return
    key = result["id"].split("/")[0]
    box.revisions[key, result["rev"]] = seq
    if key in box.records:
        row = box.records[key]
        at, req = event["at"], event["request"]
        row.setdefault("created_at", at)
        row["updated_at"] = at
        section = box.sections[result["id"]]
        section.setdefault("created_at", at)
        section["updated_at"] = at
        if req["op"] in ("edit", "delete", "restore"):
            row.setdefault("history", []).append(dict(rev=result["rev"], target=result["id"],
                op=req["op"], at=at, source=event.get("source", event["channel"]),
                actor=req.get("actor", "未署名"), fields=list(user_request(event).get("changes", {}))))
            if "attachments" in result:
                row["history"][-1]["attachments"] = result["attachments"]
        if "previous_id" in result:
            old = result["previous_id"]
            source = box.records[old.split("/")[0]]
            source_rev = result["previous_parent_rev"]
            box.revisions[source["id"], source_rev] = seq
            source["updated_at"] = at
            section["moves"][-1]["source"] = event.get("source", event["channel"])
            row["history"][-1]["previous_id"] = old
            source.setdefault("history", []).append(dict(row["history"][-1], target=old,
                rev=source_rev, moved_to=result["id"]))
        if old_view is not None:
            box.previous_views[key] = old_view


def attach_source(box, event, result):
    if event["channel"] == "suggest" and "source" in event:
        item = box.suggestions[result["id"]]
        item["source"] = event["source"]
        if "finding" in event:
            item["finding"] = event["finding"]


def document_target(box, receipt, op):
    section = box.sections[receipt["id"]]
    return report_at(section, receipt["item"]) if op == "report" else section


def apply_attachment(box, receipt, event):
    from .audio import MIME
    from .report_files import FORMATS, IMAGE_LIMIT
    req, file = event["request"], event["attachment_file"]
    require(req["op"] == "attach" and req.get("save") is True
            and set(file) == {"name", "size", "digest", "mime"}
            and type(file["size"]) is int and 0 <= file["size"] <= IMAGE_LIMIT
            and isinstance(file["name"], str) and file["name"]
            and isinstance(file["digest"], str) and re.fullmatch("[a-f0-9]{64}", file["digest"])
            and (file["mime"] in FORMATS.values() or file["mime"] in MIME.values() or file["mime"] == "application/octet-stream"),
            "附件原件描述无效")
    entry = attachments(box.sections[receipt["id"]])[receipt["item"] - 1]
    entry["file"] = file
    receipt["saved"] = True
    if ((entry["type"] == "image" and file["mime"] not in FORMATS.values()) or
            (entry["type"] == "audio" and file["mime"] not in MIME.values())):
        receipt["warning"] = "已保存，仅可下载"


def apply_document(box, receipt, event):
    payload = event["document"]
    document_target(box, receipt, event["request"]["op"]).update(payload)
    files = sum(bool(entry.get("type")) for entry in payload["figures"])
    receipt["saved_images"] = len(payload["figures"]) - files
    if files:
        receipt["saved_files"] = files


def at_revision(box, args):
    if args.rev is None:
        args.id = box.moved.get(args.id, args.id)
    key = args.id.split("/")[0]
    ensure(args.id in box.sections or args.id in box.moved, "UNKNOWN_REF", "找不到正式编号 " + args.id, ref=args.id)
    if args.rev is not None:
        seq = box.revisions.get((key, args.rev))
        ensure(seq is not None, "UNKNOWN_REF", f"{key} 没有 rev {args.rev}", ref=args.id)
        current = box
        cached = getattr(current, "snapshot_history", None)
        if cached and cached[0] == seq and current.records[key]["rev"] != args.rev:
            box = cached[1]
        elif not hasattr(current, "snapshot_log") or current.records[key]["rev"] != args.rev:
            # One historical cut per verified snapshot.
            if hasattr(current, "snapshot_log"):
                box = _replay(current.snapshot_log, seq, collect_previous=False)
            else:
                box, _, _ = load(until=seq, collect_previous=False)
            # A legacy asset can be assigned by a later reference or owner decision.
            for asset, row in box.records.items():
                if asset.startswith("A"):
                    row["project"] = current.records[asset]["project"]
            if hasattr(current, "snapshot_log"):
                current.snapshot_history = (seq, box)
        ensure(args.id in box.sections, "UNKNOWN_REF", f"rev {args.rev} 时尚无 {args.id}", ref=args.id)
    if getattr(args, "project", None) is not None:
        ensure(args.project == box.records[key]["project"], "UNKNOWN_REF", "当前项目中没有该记录")
    return box
