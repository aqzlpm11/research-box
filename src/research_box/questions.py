"""Owner annotations on immutable evidence. Kept outside research history."""
from datetime import datetime
from types import SimpleNamespace
import hashlib
import json

from . import charts, line, report_files
from .catalogue import attachments, report_at
from .history import at_revision, load
from .storage import atomic, data_dir, dump, locked, read
from .validation import Rejected, ensure, parse_json, positive, short


HISTORY = "questions.jsonl"
KINDS = {"text": {"quote", "prefix", "suffix", "repeated"}, "field": {"label", "quote", "row"},
         "page": {"label", "quote"}, "image": {"path", "x", "y", "title"},
         "chart": {"path", "title", "series", "index", "column"},
         "line": {"path", "title", "series", "axis", "metric", "x", "value"}}


def history():
    path = data_dir() / HISTORY
    ensure(not path.is_symlink() and path.resolve() == path, "STORE_CONFLICT", "问题历史不接受重定向")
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
            elif "removed_at" in event:
                entries[event["id"]].update(status="已撤下", removed_at=event["removed_at"])
            requests[event["request_id"]] = event
    except (ValueError, KeyError, TypeError, OSError):
        raise Rejected("STORE_CONFLICT", "问题历史无法读取，请核对备份") from None
    return path, text, entries, requests


def media(section, item, path):
    doc = report_at(section, item) if item else section
    return next((e for e in doc.get("figures", []) if e["path"] == path), None)


def chart_value(figure, anchor):
    kind = figure["type"]
    coords = anchor.keys() & {"series", "index", "column"}
    if not coords:
        return None
    expected = {"index", "column"} if kind == "heatmap" else {"series", "index"}
    ensure(coords == expected, "INVALID_FIELD", "图表元素定位字段不完整")
    data = report_files.plugin_for(figure["path"]).parse(report_files.stored(data_dir(), figure), figure["path"])
    i = anchor["index"]
    if kind == "heatmap":
        j = anchor["column"]
        ensure(i < len(data["rows"]) and j < len(data["columns"]), "INVALID_FIELD", "行列越界")
        name = f"{data['y']} {data['rows'][i]} · {data['x']} {data['columns'][j]}"
        value = data["values"][i][j]
        metric = data["metric"]
    else:
        series = anchor["series"]
        items = data["series"].get(series, [])
        ensure(i < len(items), "INVALID_FIELD", "系列或下标无效")
        value = items[i]
        metric = data["y"]
        if kind == "scatter":
            label = value[2] if len(value) == 3 else f"#{i+1}"
            return f"{series} · {label} · {data['x']} {value[0]} · {metric} {value[1]}"
        if kind == "histogram":
            end = "]" if i == len(items)-1 else ")"
            name = f"{series} · {data['x']} [{data['edges'][i]}, {data['edges'][i+1]}{end}"
        else:
            name = f"{series} · {data['categories'][i]}"
    ensure(value is not None, "INVALID_FIELD", "缺失值请标注整图")
    if kind == "boxplot":
        return f"{name} · {metric} 中位数 {value[2]} · 五数 {value}"
    return f"{name} · {metric} {value}"


def validate_anchor(anchor, section, item, result):
    ensure(isinstance(anchor, dict) and isinstance(anchor.get("kind"), str)
           and anchor["kind"] in KINDS, "INVALID_FIELD", "请选择标注类型")
    kind = anchor["kind"]
    ensure(not anchor.keys() - KINDS[kind] - {"kind", "region"}, "INVALID_FIELD", "标注字段无效")
    for key, value in anchor.items():
        if key == "repeated":
            ensure(type(value) is bool, "INVALID_FIELD", "重复标记应为布尔值")
        elif key in ("index", "column"):
            ensure(type(value) is int and value >= 0, "INVALID_FIELD", "图表下标应为非负整数")
        elif key in ("x", "y", "value"):
            ensure(line.number(value), "INVALID_FIELD", "标注坐标无效")
        else:
            limit = 4000 if key == "quote" else 64 if key in ("prefix", "suffix") else 500
            ensure(isinstance(value, str) and len(value) <= limit, "INVALID_FIELD", f"{key} 最多 {limit} 字")
    if kind in ("text", "field", "page"):
        ensure((anchor.get("quote") or anchor.get("label") or "").strip(), "INVALID_FIELD", "缺少摘录或区域")
        return None
    ensure(section and anchor.get("path"), "INVALID_FIELD", "需要文档与随文文件名")
    figure = media(section, item, anchor["path"])
    if kind == "chart":
        ensure(figure and figure.get("type") in charts.PLUGINS
               and report_files.plugin_name(figure["path"]) == figure["type"], "UNKNOWN_REF", "原版没有该图表")
        if note := chart_value(figure, anchor):
            result["chart_value"] = note[:1000]
        return figure["digest"]
    ensure(figure and (figure.get("type") == "line" if kind != "image" else "mime" in figure), "UNKNOWN_REF", "原版没有该文件")
    if kind == "image":
        ensure(not anchor.keys() & {"x", "y"} or all(0 <= anchor.get(k, -1) <= 1 for k in ("x", "y")),
               "INVALID_FIELD", "图片坐标应在图内")
    elif anchor.keys() & {"series", "axis", "metric", "x", "value"}:
        data = line.parse(report_files.stored(data_dir(), figure), figure["path"])
        ensure(anchor.get("axis") == data["x"] and anchor.get("metric", data["y"]) == data["y"]
               and "value" in anchor and
               [anchor.get("x"), anchor["value"]] in data["series"].get(anchor.get("series"), []),
               "INVALID_FIELD", "该曲线没有此实测点")
    return figure["digest"]


def add(box, req, key, now):
    valid = {"request_id", "project", "target", "rev", "item", "page", "anchor", "question"}
    ensure(req.keys() <= valid, "INVALID_FIELD", "问题字段无效")
    text = req.get("question")
    ensure(isinstance(text, str) and text.strip() and len(text) <= 2000, "INVALID_FIELD", "请填写 1–2000 字的问题")
    project, target = req.get("project", ""), req.get("target")
    ensure(isinstance(project, str) and (not project or project in box.projects), "UNKNOWN_REF", "未知项目")
    result = dict(id=key, project=project, question=text, status="待处理", created_at=now)
    section = None
    if "target" in req:
        ensure(isinstance(target, str) and target.startswith(("E", "A")) and project, "INVALID_FIELD", "请指定项目和记录")
        positive("rev", req.get("rev"))
        original = at_revision(box, SimpleNamespace(id=target, project=project, rev=req["rev"]))
        section = original.sections[target]
        result.update(target=target, rev=req["rev"])
        if "item" in req:
            positive("item", req["item"])
            ensure(req["item"] <= len(attachments(section)), "UNKNOWN_REF", "此修订没有该附件")
            result["item"] = req["item"]
    else:
        ensure(not req.keys() & {"rev", "item"}, "INVALID_FIELD", "页面问题不能带修订或附件")
        result["page"] = short("page", req.get("page"))
    anchor = req.get("anchor")
    digest = validate_anchor(anchor, section, req.get("item"), result)
    result["anchor"] = anchor
    if digest:
        result["digest"] = digest
    return result


def change(action, req):
    ensure(isinstance(req, dict), "INVALID_FIELD", "需要问题参数")
    request_id = short("request_id", req.get("request_id"))
    signature = hashlib.sha256(json.dumps([action, req], sort_keys=True).encode()).hexdigest()
    with locked():
        path, text, entries, requests = history()
        if request_id in requests:
            event = requests[request_id]
            ensure(signature == event["signature"], "REQUEST_CONFLICT", "请求号已被使用")
            return event["receipt"]
        now = datetime.now().astimezone().isoformat(timespec="microseconds")
        if action == "add":
            key = f"Q{len(entries)+1:03d}"
            event = dict(add=add(load()[0], req, key, now))
        else:
            key = req.get("id")
            ensure(set(req) == {"request_id", "id"} and isinstance(key, str) and key in entries,
                   "UNKNOWN_REF", "问题不存在")
            event = dict(id=key)
            if "removed_at" not in entries[key]:
                event["removed_at"] = now
        receipt = dict(ok=True, id=key, changed="add" in event or "removed_at" in event)
        event.update(request_id=request_id, signature=signature, receipt=receipt)
        atomic(path, text.rstrip("\n") + ("\n" if text else "") + dump(event) + "\n")
        return receipt


def inbox(box, args):
    target, project = args.get("target"), args.get("project")
    page_only = args.get("page_only", False)
    status = args.get("status", "待处理")
    ensure(status in ("待处理", "已撤下", "全部") and ("item" not in args or target),
           "INVALID_FIELD", "问题状态无效或缺少目标")
    if page_only:
        ensure(target is None and project is None, "INVALID_FIELD", "公共页面问题不能同时指定项目或记录")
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
            if row.get("deleted"):
                if status == "待处理":
                    continue
                item["deleted"] = True
            if digest:
                try:
                    figure = media(box.sections[ref], item.get("item"), item["anchor"]["path"])
                except Rejected:
                    figure = None
                item["replaced"] = not figure or figure["digest"] != digest
        if args.get("query", "").casefold() in dump(item).casefold():
            results.append(item)
    return dict(questions=results, total=len(results))
