"""Owner annotations on immutable evidence. Kept outside research history."""
from datetime import datetime
from types import SimpleNamespace
import hashlib
import json

from . import report_files
from .catalogue import attachments, deletion, report_at
from .history import at_revision, load
from .storage import atomic, data_dir, dump, locked, read
from .validation import Rejected, ensure, number, parse_json, positive, short


HISTORY = "questions.jsonl"
KINDS = {"text": {"quote", "prefix", "suffix", "repeated"}, "field": {"label", "quote", "row"},
         "page": {"label", "quote"}, "audio": {"path", "title"}, "image": {"path", "x", "y", "title"},
         "chart": {"plot", "path", "title", "series", "index", "column"},
         "line": {"path", "title", "series", "axis", "metric", "x", "value"}}


def history():
    path = data_dir() / HISTORY
    ensure(not path.is_symlink() and path.resolve() == path, "STORE_CONFLICT", "评论历史不接受重定向")
    entries, requests = {}, {}
    try:
        text = read(path) if path.exists() else ""
        for line in text.split("\n"):
            if not line:
                continue
            event = parse_json(line)
            if "add" in event:
                item = event["add"]
                entries[item["id"]] = item
            elif "reply" in event:
                entries[event["id"]].setdefault("replies", []).append(event["reply"])
            elif "removed_at" in event:
                entries[event["id"]].update(status="已撤下", removed_at=event["removed_at"])
            requests[event["request_id"]] = event
    except (ValueError, KeyError, TypeError, OSError):
        raise Rejected("STORE_CONFLICT", "评论历史无法读取，请核对备份") from None
    return path, text, entries, requests


def media(section, item, path):
    doc = report_at(section, item) if item else section
    return next((e for e in doc.get("figures", []) if e["path"] == path), None)


def validate_anchor(anchor, section, item, result):
    ensure(isinstance(anchor, dict) and isinstance(anchor.get("kind"), str)
           and anchor["kind"] in KINDS, "INVALID_FIELD", "请选择标注类型")
    kind = anchor["kind"]
    ensure(not anchor.keys() - KINDS[kind] - {"kind", "region"}, "INVALID_FIELD", "标注字段无效")
    for key, value in anchor.items():
        if key == "repeated":
            ensure(type(value) is bool, "INVALID_FIELD", "重复标记应为布尔值")
        elif key in ("plot", "index", "column"):
            ensure(type(value) is int and value >= 0, "INVALID_FIELD", "图表下标应为非负整数")
        elif key in ("x", "y", "value"):
            ensure(number(value), "INVALID_FIELD", "标注坐标无效")
        else:
            limit = 4000 if key == "quote" else 64 if key in ("prefix", "suffix") else 500
            ensure(isinstance(value, str) and len(value) <= limit, "INVALID_FIELD", f"{key} 最多 {limit} 字")
    if kind == "text":
        ensure((anchor.get("quote") or anchor.get("label") or "").strip(), "INVALID_FIELD", "缺少摘录或区域")
        return None
    ensure(section and anchor.get("path"), "INVALID_FIELD", "需要文档与随文文件名")
    figure = media(section, item, anchor["path"])
    if kind == "audio":
        ensure(figure and figure.get("type") == "audio", "UNKNOWN_REF", "原版没有该音频")
    elif kind == "image":
        ensure(figure and "mime" in figure and not figure.get("type"), "UNKNOWN_REF", "原版没有该文件")
        ensure(not anchor.keys() & {"x", "y"} or all(0 <= anchor.get(k, -1) <= 1 for k in ("x", "y")),
               "INVALID_FIELD", "图片坐标应在图内")
    else:
        handler = figure and report_files.PLUGINS.get(figure.get("type"))
        ensure(handler and handler.anchor_kind == kind and report_files.plugin_name(figure["path"]) == figure["type"],
               "UNKNOWN_REF", "原版没有该图表")
        ensure("plot" not in anchor or figure["type"]=="chart", "INVALID_FIELD", "仅组合图支持 plot")
        if anchor.keys() - {"path", "title", "region", "kind"}:
            data = handler.parse(report_files.stored(data_dir(), figure), figure["path"])
            if note := handler.chart_value(data, anchor):
                result["chart_value"] = note[:1000]
    return figure["digest"]


def article(box, entry, cache):
    target, rev = entry.get("target"), entry.get("rev")
    anchor = entry.get("anchor", {})
    kind = anchor.get("kind")
    if not target or not rev or kind not in ("text", "image", "audio", "line", "chart"):
        return None
    if anchor.get("region", "markdown") != "markdown":
        return None
    if kind == "text" and (anchor.get("region") != "markdown" or not anchor.get("quote", "").strip()):
        return None
    key = (target, rev, entry["project"])
    if key not in cache:
        row = box.records.get(target.split("/")[0])
        if row and row["project"] == entry["project"] and row["rev"] == rev and target in box.sections:
            cache[key] = box.sections[target]
        else:
            original = at_revision(box, SimpleNamespace(id=target, project=entry["project"], rev=rev))
            cache[key] = original.sections[target]
    section = cache[key]
    if "item" in entry:
        ensure(entry["item"] <= len(attachments(section)), "UNKNOWN_REF", "此修订没有该附件")
    doc = report_at(section, entry["item"]) if "item" in entry else section
    return section if (doc.get("markdown") or "").strip() else None


def discussion(box, entry, cache):
    try:
        if not article(box, entry, cache):
            return False
        return entry["anchor"]["kind"] == "text" or bool(entry.get("digest"))
    except Rejected:
        return False


def add(box, req, key, now):
    valid = {"request_id", "project", "target", "rev", "item", "anchor", "question"}
    ensure(req.keys() <= valid, "INVALID_FIELD", "评论字段无效")
    text = req.get("question")
    ensure(isinstance(text, str) and text.strip() and len(text) <= 2000, "INVALID_FIELD", "请填写 1–2000 字的评论")
    project, target = req.get("project"), req.get("target")
    ensure(project and project in box.projects and isinstance(target, str) and target.startswith(("E", "A")),
           "INVALID_FIELD", "请指定项目和记录")
    positive("rev", req.get("rev"))
    if "item" in req:
        positive("item", req["item"])
    anchor = req.get("anchor")
    ensure(isinstance(anchor, dict) and isinstance(anchor.get("quote", ""), str), "INVALID_FIELD", "需要文章锚点")
    section = article(box, req, {})
    ensure(section, "INVALID_FIELD", "只能评论已保存的 Markdown 正文、图片、音频和图表")
    ref = box.moved.get(target, target)
    ensure(not deletion(box.records[ref.split("/")[0]], box.sections[ref]), "INVALID_STATE", "记录已删除")
    result = dict(req, id=key, status="待处理", created_at=now)
    del result["request_id"]
    digest = validate_anchor(anchor, section, req.get("item"), result)
    if digest:
        result["digest"] = digest
    return result


def reply(box, entry, req, by, now):
    ensure(set(req) == {"id", "project", "request_id", "text"} and
           all(isinstance(v, str) and v.strip() for v in req.values()) and len(req["text"].strip()) <= 2000,
           "INVALID_FIELD", "请指定项目、评论编号和 1–2000 字的回复")
    ensure(entry and entry["project"] == req["project"], "UNKNOWN_REF", "当前项目没有该评论")
    target = entry.get("target", "")
    ref = box.moved.get(target, target)
    row = box.records.get(ref.split("/")[0])
    ensure(not entry.get("removed_at") and row and not deletion(row, box.sections[ref]) and row["project"] == req["project"]
           and discussion(box, entry, {}), "INVALID_STATE", "此评论不能继续回复")
    return dict(by=by, text=req["text"].strip(), created_at=now)


def change(action, req, *, by="owner", snapshot=None):
    def facts():
        return snapshot() if snapshot else load(collect_previous=False)[0]

    ensure(action in ("add", "remove", "reply") and (by == "owner" or action == "reply" and by == "agent"),
           "INVALID_FIELD", "评论操作无效")
    ensure(isinstance(req, dict), "INVALID_FIELD", "需要评论参数")
    request_id = short("request_id", req.get("request_id"))
    identity = [action, req, by] if action == "reply" else [action, req]
    signature = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    with locked():
        path, text, entries, requests = history()
        if request_id in requests:
            event = requests[request_id]
            ensure(signature == event["signature"], "REQUEST_CONFLICT", "请求号已被使用")
            return event["receipt"]
        now = datetime.now().astimezone().isoformat(timespec="microseconds")
        if action == "add":
            key = f"Q{max((int(k[1:]) for k in entries), default=0)+1:03d}"
            event = dict(add=add(facts(), req, key, now))
        elif action == "reply":
            key = req.get("id")
            ensure(isinstance(key, str), "INVALID_FIELD", "需要评论编号")
            event = dict(id=key, reply=reply(facts(), entries.get(key), req, by, now))
        else:
            key = req.get("id")
            ensure(set(req) == {"request_id", "id"} and isinstance(key, str) and key in entries,
                   "UNKNOWN_REF", "评论不存在")
            if target := entries[key].get("target"):
                box = facts()
                ref = box.moved.get(target, target)
                ensure(not deletion(box.records[ref.split("/")[0]], box.sections[ref]),
                       "INVALID_STATE", "记录已删除")
            event = dict(id=key)
            if "removed_at" not in entries[key]:
                event["removed_at"] = now
        receipt = dict(ok=True, id=key, changed=action != "remove" or "removed_at" in event)
        if action == "reply":
            receipt["reply_count"] = len(entries[key].get("replies", [])) + 1
        event.update(request_id=request_id, signature=signature, receipt=receipt)
        atomic(path, text.rstrip("\n") + ("\n" if text else "") + dump(event) + "\n")
        return receipt


def inbox(box, args):
    target, project = args.get("target"), args.get("project")
    comments = args.get("kind") == "comment"
    ensure(("page_only" if comments else "needs_reply") not in args, "INVALID_FIELD", "查询参数与类型不符")
    cache = {}
    page_only = args.get("page_only", False)
    status = args.get("status", "待处理")
    ensure(status in ("待处理", "已撤下", "全部") and ("item" not in args or target),
           "INVALID_FIELD", "评论状态无效或缺少目标")
    if page_only:
        ensure(target is None and project is None, "INVALID_FIELD", "公共页面评论不能同时指定项目或记录")
        project = ""
    elif target is not None:
        target = box.moved.get(target, target)
        row = box.records.get(target.split("/")[0])
        ensure(row and target in box.sections and row["project"] and project in (None, row["project"]),
               "UNKNOWN_REF", "当前项目没有该记录")
        project = row["project"]
    elif project is None and len(box.projects) == 1:
        project = box.projects[0]
    ensure(page_only or project in box.projects, "INVALID_FIELD", "请指定项目、目标或 page_only=true")
    results = []
    for entry in reversed(history()[2].values()):
        if entry["project"] != project or ("id" in args and args["id"] != entry["id"]):
            continue
        if status != "全部" and status != entry["status"]:
            continue
        original = entry.get("target", "")
        ref = box.moved.get(original, original)
        if target and ref != target and ("item" in args or not ref.startswith(target + "/")):
            continue
        if "item" in args and args["item"] != entry.get("item"):
            continue
        item = dict(entry)
        if original != ref:
            item["current_target"] = ref
        digest = item.pop("digest", None)
        if ref:
            row = box.records.get(ref.split("/")[0])
            if not row or row["project"] != project:
                continue
            if deletion(row, box.sections[ref]):
                if status == "待处理":
                    continue
                item["deleted"] = True
            if digest:
                try:
                    figure = media(box.sections[ref], item.get("item"), item["anchor"]["path"])
                except Rejected:
                    figure = None
                item["replaced"] = not figure or figure["digest"] != digest
        replies = item.pop("replies", [])
        if comments:
            if not discussion(box, entry, cache):
                continue
            if item["anchor"]["kind"] == "text":
                before = article(box, entry, cache)
                current = box.sections[ref]
                if "item" in entry:
                    before = report_at(before, entry["item"])
                    current = report_at(current, entry["item"])
                item["changed"] = before.get("markdown") != current.get("markdown")
            needs = not (item.get("deleted") or item.get("removed_at") or replies and replies[-1]["by"] == "agent")
            if args.get("needs_reply", needs) != needs:
                continue
            item.update(text=item.pop("question"), reply_count=len(replies), needs_reply=needs)
            if "id" in args:
                item["replies"] = replies
        query = args.get("query", "").casefold()
        if not query or query in dump(item).casefold() or comments and any(query in r["text"].casefold() for r in replies):
            results.append(item)
    return {"comments" if comments else "questions": results, "total": len(results)}
