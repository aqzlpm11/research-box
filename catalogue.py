"""Admission rules for format 2. Format 1 remains in admission.py for replay."""
from datetime import date, datetime
import re
from pathlib import PureWindowsPath
from urllib.parse import urlsplit

from admission import Box as LegacyBox, KINDS, LIMIT, NEXT, norm

RECORD_ID = r"[EAK][0-9]{3,}"
RUN_ID = r"E[0-9]{3,}/R[1-9][0-9]*"
REF = re.compile(rf"@({RUN_ID}|{RECORD_ID})(?![\w/])", re.ASCII)
ROLES = ("代码", "环境", "数据", "模型", "测试集", "评测方法", "上次运行", "其他")
LOCATION_STATES = ("未核验", "已核验", "暂不可达", "已失效")
DECISIONS = ("采纳", "暂缓", "不采纳")
SUBMIT_TYPES = ("document", "report", "image", "script", "other")
ATTACHMENT_TYPES = (*SUBMIT_TYPES, "skill")
SKILL_ACTIONS = ("attach_skill", "update_skill", "withdraw_skill")
EDIT_FIELDS = {
    "E": ("markdown", "images", "body", "title", "purpose", "handoff", "occurred_at"),
    "R": ("markdown", "images", "body", "title", "occurred_at", "actor", "state", "inputs", "method", "result"),
    "A": ("markdown", "images", "body", "title", "kind", "purpose", "version", "origin", "source", "location", "locations"),
}
CLEARABLE = ("purpose", "handoff", "method", "result", "version", "occurred_at", "source", "origin", "body")
SCHEMAS = {
    "submit": {
        "experiment": ("project", "markdown images title purpose handoff body occurred_at"),
        "asset": ("kind", "project locations location markdown images title purpose version body origin source"),
        "location": ("target rev location", "name description status basis"),
        "run": ("target rev", "markdown images title inputs method state result handoff body occurred_at"),
        "edit": ("target rev changes", ""),
        "delete": ("target rev", ""),
        "restore": ("target rev", ""),
        "update": ("target rev", "markdown images state result handoff inputs method body"),
        "handoff": ("target rev handoff", ""),
        "report": ("target rev", "item title location summary save markdown images"),
        "attach": ("target rev name type location", "description path"),
    },
    "suggest": {"suggest": ("problem example proposal", "")},
    "owner": {
        "project": ("project", ""),
        "attach_skill": ("target rev name location", "description path"),
        "update_skill": ("target rev item name location", "description path"),
        "withdraw_skill": ("target rev item", ""),
        "guide": ("target rev applies verify", "text source"),
        "withdraw_guide": ("target rev reason", ""),
        "decide": ("target rev decision", "reason"),
        "correct": ("target rev statement basis", ""),
    },
}
LIMITS = LIMIT | {"request_id": 100, "text": 4000, "ref": 32, "role": 12, "status": 12, "name": 80}
MENTION_FIELDS = {
    "purpose", "handoff", "method", "result", "summary", "description", "applies", "verify", "text", "statement",
}
MENTION_LABELS = {"目的", "交接", "用途", "做法", "结果"}


class Rejected(ValueError):
    def __init__(self, code, message, **details):
        super().__init__(message)
        self.error = dict(code=code, message=message, **details)


def ensure(condition, code, message, **details):
    if not condition:
        raise Rejected(code, message, **details)


def check_body(text, field="body"):
    ensure(isinstance(text, str) and text.strip() and not re.search(
        r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff]", text),
        "INVALID_FIELD", "正文需要非空文本，不含非法控制字符", field=field)


DOCUMENT_FIELDS = {"title", "purpose", "handoff", "body", "method", "result"}
CREATIONS = {"experiment", "asset", "run"}


def document_title(source):
    lines = [line for line in outside_code(source) if line.strip()]
    for line in lines:
        match = re.match(r"^ {0,3}#\s+(.+?)\s*$", line)
        if match:
            return re.sub(r"\s+#+$", "", match[1]).strip() or match[1]
    return (lines or source.strip().splitlines())[0].strip()


def document_fields(fields):
    if "markdown" not in fields:
        return fields
    check_body(fields["markdown"], "markdown")
    ensure(not fields.keys() & DOCUMENT_FIELDS, "INVALID_FIELD", "markdown 与旧内容字段不能同时提交")
    title = document_title(fields["markdown"])
    # The directory label is bounded. The document itself is never trimmed.
    label = "".join(c if c.isprintable() else " " for c in title).strip()
    return dict(fields, title=label[:LIMITS["title"]].strip() or "未命名")


def set_body(section, fields):
    if "markdown" in fields:
        section["markdown"] = fields["markdown"]
        section.pop("body_text", None)
    if "markdown" in section:
        section["body"] = "\n".join(line for line in section["body"].splitlines()
                                    if not line.startswith(("- 目的：", "- 交接：", "- 做法：", "- 结果：", "- 用途：")))
    if "body" in fields:
        if fields["body"] is None:
            section.pop("body_text", None)
        else:
            section["body_text"] = fields["body"]


def short(name, value):
    limit = LIMITS.get(name, 500)
    ensure(isinstance(value, str) and 0 < len(value) <= limit and value == value.strip(),
           "INVALID_FIELD", f"{name} 需要 1–{limit} 个字符，首尾不留空白", field=name)
    ensure(all(c.isprintable() or (name == "text" and c == "\n") for c in value),
           "INVALID_FIELD", f"{name} 含换行或控制字符", field=name)
    return value


def positive(name, value):
    ensure(type(value) is int and value > 0, "INVALID_FIELD", f"{name} 必须是正整数", field=name)


def outside_code(text):
    fence = None
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if fence:
            if re.fullmatch(r" {0,3}" + fence[0] + "{" + str(len(fence)) + r",}[ \t]*", line):
                fence = None
        elif match := re.match(r"^ {0,3}(\x60{3,}|~{3,})", line):
            fence = match[1]
        elif not line.startswith(("    ", "\t")):
            yield line


def mentions(text):
    plain = "\n".join(outside_code(text))
    yield from REF.findall(re.sub(r"(?<!\x60)(\x60+)(?!\x60).*?(?<!\x60)\1(?!\x60)", "", plain, flags=re.S))


def validate(channel, req):
    ensure(isinstance(req, dict), "INVALID_FIELD", "请提交一个 JSON 对象")
    op = req.get("op")
    schema = SCHEMAS[channel]
    ensure(isinstance(op, str), "INVALID_FIELD", "op 必须是动作名", field="op")
    if op == "skill":
        raise Rejected("FORBIDDEN", "独立 K 已停用，库主可在资产上发布操作说明")
    if op in SCHEMAS["owner"] and channel != "owner":
        raise Rejected("FORBIDDEN", "该动作仅允许库主入口")
    ensure(op in schema, "INVALID_FIELD", "该入口可用动作：" + "、".join(schema), field="op")
    required, optional = schema[op]
    required = set(required.split()) | {"op", "request_id"}
    if op in CREATIONS and "markdown" not in req:
        required.add("title")
    unknown = req.keys() - required - set(optional.split()) - {"actor"}
    missing = required - req.keys()
    ensure(not (unknown or missing), "INVALID_FIELD", f"缺少 {sorted(missing)}，未开放 {sorted(unknown)}",
           missing_fields=sorted(missing), unknown_fields=sorted(unknown))
    for name, value in req.items():
        if name in ("rev", "item"):
            positive(name, value)
        elif name == "save":
            ensure(type(value) is bool, "INVALID_FIELD", "save 需要布尔值")
        elif name == "images":
            check_images(value)
        elif name in ("body", "markdown"):
            check_body(value, name)
        elif name == "changes":
            ensure(isinstance(value, dict) and value, "INVALID_FIELD", "changes 需要非空对象", field=name)
        elif name in ("inputs", "locations"):
            ensure(isinstance(value, list), "INVALID_FIELD",
                   LOCATION_HINT if name == "locations" else "inputs 必须是数组", field=name)
        elif name == "location" and op in ("asset", "location"):
            address(value)
        else:
            short(name, value)
    if "project" in req:
        project = req["project"]
        canonical = norm(project)
        ensure(re.fullmatch(r"[\w-][\w .-]*", project) and not project.endswith(".")
               and not re.match(r"^(con|prn|aux|nul|com[0-9]|lpt[0-9])(?:\.|$)", canonical, re.I),
               "INVALID_FIELD", "项目名必须是安全的本地目录名", field="project")
    if "occurred_at" in req:
        check_date(req["occurred_at"])
    return op


def check_images(images):
    ensure(isinstance(images, dict) and images, "INVALID_FIELD", "images 需要非空的图名到本机文件映射", field="images")
    for path, source in images.items():
        short("image", path)
        short("location", source)
        check_location(source)


def check_date(occurred):
    if occurred != "未知":
        try:
            if len(occurred) == 10:
                date.fromisoformat(occurred)
            else:
                stamp = occurred[:-1] + "+00:00" if occurred.endswith("Z") else occurred
                datetime.fromisoformat(stamp)
            valid_date = bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}(?:[T ][\d:+.Z-]+)?", occurred))
        except ValueError:
            valid_date = False
        ensure(valid_date, "INVALID_FIELD", "occurred_at 请填写 ISO 日期、时间或未知", field="occurred_at")


def attachments(section):
    # Keep old report receipts and Markdown byte-compatible during replay.
    items = list(section.get("attachments", []))
    for i, r in enumerate(section.get("reports", [])):
        items.insert(r.get("index", i), dict(type="report", name=r["title"],
                                             description=r.get("summary", ""), location=r.get("location", "")))
    return items


def report_at(section, item):
    for i, report in enumerate(section.get("reports", [])):
        if report.get("index", i) == item - 1:
            return report
    raise Rejected("INVALID_FIELD", "请选择该修订中由 report 登记的报告", field="item")


def change_report(section, req, who):
    items = attachments(section)
    reports = section.setdefault("reports", [])
    creating = "item" not in req
    number = req.get("item", len(items) + 1)
    report = {} if creating else report_at(section, number)
    ensure(not creating or "title" in req, "INVALID_FIELD", "新增报告需要 title")
    ensure(not creating or "location" in req or "markdown" in req, "INVALID_FIELD", "请提供 location 或 markdown")
    ensure(not req.get("save") or ("location" in req and not req.keys() & {"markdown", "images"}),
           "INVALID_FIELD", "save:true 需要本次 location，不同时传 markdown 或 images")
    ensure(not ("markdown" in req and "location" in req), "INVALID_FIELD", "markdown 和 location 二选一")
    ensure(not ("location" in req and "markdown" in report and not req.get("save")),
           "INVALID_FIELD", "重新导入已存报告请提供 save:true")
    ensure("images" not in req or "markdown" in req or "markdown" in report,
           "INVALID_FIELD", "位置型报告需要先提供正文")
    changes = {k: req[k] for k in ("title", "location", "summary", "markdown") if k in req}
    ensure(creating or req.get("save") or "images" in req or any(report.get(k) != v for k, v in changes.items()),
           "DUPLICATE", "报告没有变化")
    title = req.get("title", report.get("title"))
    location = req.get("location", report.get("location"))
    for index, other in enumerate(items, 1):
        if index != number and other["type"] == "report" and not other.get("path"):
            ensure(norm(other["name"]) != norm(title) and (not location or other["location"] != location),
                   "DUPLICATE", "同一处已有同名或同位置材料", id=req["target"], item=index)
    if creating:
        report.update(summary="", format=2)
        if len(items) != len(reports):
            report["index"] = len(items)
        reports.append(report)
    report.update(changes, who=who)
    return number


def check_location(location, skill=False):
    ensure(not re.search(r"(?i)(?:[?&](?:[\w.-]*(?:signature|token|credential)|sig|api[_-]?key|password)=|"
                         r"://[^/?#\s]*:[^/?#\s]*@|https?://[^/?#\s]*@)", location),
           "INVALID_FIELD", "位置不能包含凭据或签名链接", field="location")
    if not skill:
        return
    valid = not location.startswith("-") and "::" not in location
    if "://" in location:
        try:
            url = urlsplit(location)
            valid = (url.scheme in {"https", "http", "git", "ssh", "file"}
                     and (url.hostname or url.scheme == "file") and url.path.strip("/")
                     and not url.query and not url.fragment and not re.search(r"\s", location)
                     and url.port != 0)
        except ValueError:
            valid = False
    elif ":" in location and not PureWindowsPath(location).drive:
        valid = valid and re.fullmatch(r"(?:[\w.-]+@)?[\w.-]+:[^:\s].*", location)
    ensure(valid, "INVALID_FIELD", "请填写 Git 仓库地址或本地路径", field="location")


def change_attachment(section, req):
    op = req["op"]
    kind = req.get("type", "skill")
    ensure(kind != "skill" or op in SKILL_ACTIONS, "FORBIDDEN", "Skill 仅由库主在资产页确认")
    ensure(kind in ATTACHMENT_TYPES, "INVALID_FIELD", "附件类型未开放", field="type")
    items = attachments(section)
    extra = section.setdefault("attachments", [])
    number = req.get("item", len(items) + 1)
    if "item" in req:
        ensure(number <= len(items) and items[number - 1]["type"] == "skill",
               "INVALID_FIELD", "请选择当前资产上的 Skill", field="item")
        # Only assets have Skills. Legacy reports belong to experiments and runs.
        if op == "withdraw_skill":
            extra.pop(number - 1)
            return number
    entry = dict(type=kind, name=req["name"], location=req["location"])
    check_location(entry["location"], kind == "skill")
    if "description" in req:
        entry["description"] = req["description"]
    if "path" in req:
        path = PureWindowsPath(req["path"])
        ensure(not path.anchor and ".." not in path.parts and ":" not in req["path"],
               "INVALID_FIELD", "子路径必须为相对路径且不能包含 ..", field="path")
        if path.parts:
            entry["path"] = path.as_posix()
    for i, old in enumerate(items, 1):
        if i == number:
            ensure(old != entry, "DUPLICATE", "Skill 未变化", item=i)
        else:
            ensure(any(old.get(k) != entry.get(k) for k in ("type", "location", "path")),
                   "DUPLICATE", "该附件已登记", id=req["target"], item=i)
    if "item" in req:
        extra[number - 1] = entry
    else:
        extra.append(entry)
    return number


def is_tool_suggestion(item):
    return item.get("source") != "autocheck" and "finding" not in item


def value(section, label):
    prefix = "- " + label + "："
    return next((line.removeprefix(prefix) for line in section.get("body", "").splitlines()
                 if line.startswith(prefix)), "")


LOCATION_HINT = '每个位置单独一项，例如 "locations":[{"location":"lab-a:/data"},{"location":"lab-b:/data"}]'
LOCATION_GUIDE = ("每处一项，首项为日常维护的主位置，其余为副本。远程写清机器或平台，共享目录写清存储或工作区。"
                  "name 为简称，description 记录来源、加工、缺失或未回传改动，不确定时注明。同步前先核对差异和授权。"
                  "环境仅登记访问入口，可为空，不分主副。")


def address(text):
    try:
        return short("location", text)
    except Rejected as exc:
        raise Rejected("INVALID_FIELD", f"{exc}。{LOCATION_HINT}", field="location") from None


def location_metadata(item, editing=False):
    result = {}
    for key in ("name", "description"):
        if key in item:
            text = item[key]
            if text is not None or not editing:
                short(key, text)
                try:
                    check_location(text)
                except Rejected as exc:
                    raise Rejected("INVALID_FIELD", str(exc), field=key) from None
            result[key] = text
    return result


def locations(row):
    top = row["sections"][0]
    if "locations" not in top:
        top["locations"] = [
            dict(location=line.removeprefix("- 位置："), history=[dict(status="未核验")])
            for line in top["body"].splitlines() if line.startswith("- 位置：")
        ]
    return top["locations"]


def location_names(row):
    top = row["sections"][0]
    if "locations" in top:
        return [item["location"] for item in top["locations"]]
    return [line.removeprefix("- 位置：") for line in top["body"].splitlines() if line.startswith("- 位置：")]


class Box(LegacyBox):
    def __init__(self):
        super().__init__()
        self.scoped = True
        self.requests = {}
        self.revisions = {}
        self.previous_views = {}
        self.sequence = 0
        self.checkpoint = ""

    def check_refs(self, text):
        for ref in mentions(text):
            ensure(ref in self.sections, "UNKNOWN_REF", "引用不存在 @" + ref, ref=ref)

    def checked_inputs(self, entries, target):
        for item in entries:
            ensure(isinstance(item, dict) and "role" in item
                   and not (item.keys() - {"role", "ref", "detail", "guide_rev"})
                   and ("ref" in item or "detail" in item),
                   "INVALID_FIELD", "输入项需要 role，以及 ref 或 detail", field="inputs")
            for name, content in item.items():
                if name == "guide_rev":
                    positive(name, content)
                else:
                    short(name, content)
            ensure(item["role"] in ROLES, "INVALID_FIELD", "输入角色未开放", field="role")
            ref = item.get("ref")
            asset = ref and ref.startswith("A") and ref in self.records
            ensure(ref is None or (ref in self.sections and (asset or re.fullmatch(RUN_ID, ref))),
                   "UNKNOWN_REF", f"输入引用不存在或类型不适用 {ref}", ref=ref)
            if "guide_rev" in item:
                ensure(asset and any(g["rev"] == item["guide_rev"] for g in self.sections[ref].get("guides", [])),
                       "UNKNOWN_REF", f"{ref} 无说明版本 {item['guide_rev']}", ref=ref)
            ensure(not ref or not self.depends_on(ref, target),
                   "INVALID_FIELD", f"输入 {ref} 会造成循环血缘", field="inputs")
        return entries

    def depends_on(self, start, target):
        visited, pending = set(), [start]
        while pending:
            key = pending.pop()
            if key == target:
                return True
            if key in visited:
                continue
            visited.add(key)
            section = self.sections[key]
            if section.get("origin"):
                pending.append(section["origin"])
            pending.extend(i["ref"] for i in section.get("inputs", []) if "ref" in i)
        return False

    def duplicate_title(self, prefix, title, project="", exclude=None):
        for row in self.records.values():
            if row.get("deleted") or row["id"] == exclude:
                continue
            if row["id"].startswith(prefix) and row["project"] == project and norm(row["title"]) == norm(title):
                raise Rejected("DUPLICATE", "同名记录已存在 " + row["id"], id=row["id"])

    def duplicate_location(self, location, version, project, exclude=None):
        if not version:
            return
        for row in self.records.values():
            if (row["project"] == project and row["id"].startswith("A") and row["id"] != exclude
                    and value(row["sections"][0], "版本") == version and location in location_names(row)):
                raise Rejected("DUPLICATE", "相同位置与版本已有 " + row["id"], id=row["id"])

    def target(self, req, pattern, suggestion=False):
        key = req["target"]
        if suggestion:
            row = self.suggestions.get(key)
        else:
            row = self.records.get(key.split("/")[0]) if key in self.sections else None
        ensure(row is not None, "UNKNOWN_REF", "目标不存在 " + key, ref=key)
        ensure(re.fullmatch(pattern, key), "INVALID_FIELD", "目标类型不适用 " + key, field="target")
        rev = row.get("rev", 1)
        ensure(req["rev"] == rev, "REV_CONFLICT", f"{row['id']} 已更新，请重读", current_rev=rev)
        ensure(not row.get("deleted") or req["op"] in ("delete", "restore"),
               "RECORD_DELETED", "实验已移入回收站，请先恢复 " + row["id"], id=row["id"])
        return row

    def apply_current(self, channel, req, at, *, finding=None, tool_only=False):
        op = validate(channel, req)
        if op in CREATIONS or op == "update":
            req = document_fields(req)
        actor = "库主" if channel == "owner" else req.get("actor", "未署名")
        who = at[:10] + " · " + actor + ("" if channel == "owner" else "（自报）")
        if op in {"suggest", "decide"}:
            return self.review(req, at, actor, finding, tool_only)
        for name in MENTION_FIELDS & req.keys():
            self.check_refs(req[name])
        if op == "project":
            project = req["project"]
            ensure(norm(project) not in map(norm, self.projects), "DUPLICATE", "项目已存在")
            self.projects.append(project)
            return dict(project=project)
        if op == "experiment":
            project = req["project"]
            ensure(project in self.projects, "PROJECT_CLOSED", "项目未开放 " + project)
            self.duplicate_title("E", req["title"], project)
            key = self.add("E", req["title"], f"- 目的：{req.get('purpose', '')}\n- 交接：{req.get('handoff', '')}", project)
            set_body(self.sections[key], req)
            if "occurred_at" in req:
                self.sections[key]["occurred_at"] = req["occurred_at"]
            return dict(id=key, rev=1)
        if op == "asset":
            return self.create_asset(req, at, who)
        return self.change(req, at, who)

    def review(self, req, at, actor, finding, tool_only):
        if req["op"] == "suggest":
            for item in reversed(list(self.suggestions.values())):
                if (tool_only and not is_tool_suggestion(item)) or (finding and item.get("finding")):
                    continue
                if (norm(item["problem"]) == norm(req["problem"])
                        and (item["decision"] in {"待审", "暂缓"}
                             or not re.search(rf"@{item['id']}(?![\w/])", req["example"], re.ASCII))):
                    raise Rejected("DUPLICATE", "相同问题已登记 " + item["id"], id=item["id"], reason=item["reason"])
                if norm(item["problem"]) == norm(req["problem"]):
                    break
            key = f"S{len(self.suggestions) + 1:03d}"
            self.suggestions[key] = dict(req, id=key, actor=actor, at=at, decision="待审", reason="", rev=1)
            return dict(id=key, rev=1, decision="待审")
        item = self.target(req, "S[0-9]{3,}", suggestion=True)
        ensure(not tool_only or is_tool_suggestion(item), "UNKNOWN_REF", "找不到该工具改进建议", ref=item["id"])
        ensure(item["decision"] in {"待审", "暂缓"}, "INVALID_STATE", "此建议已审结")
        ensure(req["decision"] in DECISIONS, "INVALID_FIELD", "请选择采纳、暂缓或不采纳", field="decision")
        change = dict(decision=req["decision"], reason=req.get("reason", ""), reviewed=at)
        item.setdefault("decisions", []).append(change)
        item.update(change, rev=req["rev"] + 1)
        return dict(id=item["id"], rev=item["rev"], decision=item["decision"])

    def create_asset(self, req, at, who):
        ensure(req["kind"] in KINDS, "INVALID_FIELD", "资产类型未开放", field="kind")
        ensure(not ("origin" in req and "source" in req), "INVALID_FIELD", "origin 和 source 至多提供一项")
        if "origin" in req:
            ref = req["origin"]
            ensure(re.fullmatch(RUN_ID, ref) and ref in self.sections,
                   "UNKNOWN_REF", "来源运行不存在 " + ref, ref=ref)
        project = req.get("project", "")
        if self.scoped:
            if not project and len(self.projects) == 1:
                project = self.projects[0]
            ensure(project, "INVALID_FIELD", "请先开放项目并在 asset 中指定 project", field="project")
            ensure(project in self.projects, "PROJECT_CLOSED", "项目未开放 " + project, field="project")
        self.duplicate_title("A", req["title"], project)
        entries = self.asset_locations(req, req["kind"], req.get("version"), at, who, project)
        key = self.add("A", req["title"], f"- 类型：{req['kind']}\n- 用途：{req.get('purpose', '')}\n- 版本：{req.get('version', '')}", project)
        top = self.sections[key]
        set_body(top, req)
        top.update({k: req[k] for k in ("origin", "source") if k in req})
        if entries:
            top["locations"] = entries
        return dict(id=key, rev=1)

    def change(self, req, at, who):
        op, target = req["op"], req["target"]
        asset = r"A[0-9]{3,}"
        experiment = r"E[0-9]{3,}"
        patterns = dict(location=asset, guide=asset, withdraw_guide=asset,
                        edit=f"(?:{asset}|{experiment}|{RUN_ID})", delete=experiment, restore=experiment,
                        attach=f"(?:{asset}|{experiment}|{RUN_ID})",
                        correct=f"(?:{asset}|{RUN_ID})", report=f"(?:{experiment}|{RUN_ID})",
                        run=experiment, update=RUN_ID, handoff=experiment)
        patterns.update(dict.fromkeys(SKILL_ACTIONS, asset))
        row = self.target(req, patterns[op])
        section, top = self.sections[target], row["sections"][0]
        if op in ("handoff", "update", "run") and "handoff" in req:
            ensure("markdown" not in top, "INVALID_FIELD", "请用 edit 修改实验 Markdown")
        if op == "update" and "markdown" in section and "markdown" not in req:
            ensure(not req.keys() & {"body", "method", "result"}, "INVALID_FIELD", "请改用 markdown")
        rev = row["rev"] + 1
        receipt = dict(id=target, rev=rev)
        if op in ("delete", "restore"):
            deleted = op == "delete"
            receipt["deleted"] = deleted
            running = [s["key"] for s in row["sections"][1:] if value(s, "状态") == "进行中"]
            if deleted and running:
                receipt.update(running=running, warning="仍有进行中的运行，删除记录不会停止任务")
            if bool(row.get("deleted")) == deleted:
                return dict(receipt, rev=row["rev"], changed=False)
            row.update(deleted=deleted, deleted_at=at if deleted else None)
        elif op == "edit" and "project" in req["changes"]:
            project = req["changes"]["project"]
            ensure(target.startswith("A") and not row["project"] and set(req["changes"]) == {"project"},
                   "INVALID_FIELD", "只能为未归属资产单独指定项目")
            ensure(project in self.projects, "PROJECT_CLOSED", "请选择已开放项目")
            self.duplicate_title("A", row["title"], project, target)
            for path in location_names(row):
                self.duplicate_location(path, value(top, "版本"), project, target)
            row["project"] = project
        elif op == "edit":
            old_title, old_section = row["title"], section.copy()
            self.edit(row, section, req["changes"], at, who)
            ensure(old_title != row["title"] or old_section != section or "images" in req["changes"],
                   "DUPLICATE", "记录没有变化", id=target)
        elif op == "location":
            self.save_location(row, req, at, who)
        elif op == "attach" or op in SKILL_ACTIONS:
            receipt["item"] = change_attachment(section, req)
        elif op == "report":
            receipt["item"] = change_report(section, req, who)
        elif op == "correct":
            section.setdefault("corrections", []).append(dict(statement=req["statement"], basis=req["basis"], at=at))
        elif op in {"guide", "withdraw_guide"}:
            self.change_guide(section, req, at, rev)
        else:
            if op == "handoff":
                ensure(value(top, "交接") != req["handoff"], "DUPLICATE", "交接无变化", id=target)
            else:
                receipt["id"] = self.change_run(row, req, at, who)
            if "handoff" in req:
                top["body"] = f"- 目的：{value(top, '目的')}\n- 交接：{req.get('handoff', '')}"
        row["rev"] = rev
        return receipt

    def edit(self, row, section, changes, at, who):
        target = section["key"]
        kind = "R" if "/" in target else target[0]
        unknown = changes.keys() - set(EDIT_FIELDS[kind])
        ensure(not unknown, "INVALID_FIELD", f"不可编辑的字段 {sorted(unknown)}", unknown_fields=sorted(unknown))
        if "markdown" in section:
            ensure(not changes.keys() & DOCUMENT_FIELDS, "INVALID_FIELD", "请用 markdown 修改文档")
        changes = document_fields(changes)
        for name, content in changes.items():
            if name == "images":
                check_images(content)
                continue
            if name == "markdown":
                continue
            if name == "body" and content is not None:
                check_body(content)
            elif name in ("inputs", "locations"):
                ensure(isinstance(content, list), "INVALID_FIELD",
                       LOCATION_HINT if name == "locations" else "inputs 需要数组", field=name)
            elif name == "location":
                address(content)
            elif content is not None or name not in CLEARABLE:
                short(name, content)
                if name in MENTION_FIELDS:
                    self.check_refs(content)
        set_body(section, changes)
        if "occurred_at" in changes:
            if changes["occurred_at"] is not None:
                check_date(changes["occurred_at"])
            if changes["occurred_at"] is not None or section.get("occurred_at"):
                section["occurred_at"] = changes["occurred_at"]
        if "title" in changes:
            if kind == "R":
                section["label"] = target.split("/")[1] + " " + changes["title"]
            else:
                if changes["title"] != row["title"]:
                    self.duplicate_title(kind, changes["title"], row["project"], target)
                row["title"] = changes["title"]
        if kind == "A":
            self.edit_asset(row, section, changes, at, who)
        if "state" in changes:
            ensure(changes["state"] in NEXT, "INVALID_STATE", "运行状态未开放")
        fields = {"purpose": "用途" if kind == "A" else "目的", "handoff": "交接", "kind": "类型",
                  "version": "版本", "state": "状态", "method": "做法", "result": "结果", "actor": "经手"}
        replacements = {label: changes[k] or "" for k, label in fields.items() if k in changes}
        if "inputs" in changes:
            section["inputs"] = self.checked_inputs(changes["inputs"], target)
            replacements["使用"] = format_inputs(section["inputs"])
        lines = []
        for line in section["body"].splitlines():
            label = line.removeprefix("- ").partition("：")[0]
            lines.append(f"- {label}：{replacements.pop(label)}" if label in replacements else line)
        lines.extend(f"- {label}：{content}" for label, content in replacements.items() if content)
        section["body"] = "\n".join(lines)

    def edit_asset(self, row, section, changes, at, who):
        if "kind" in changes:
            ensure(changes["kind"] in KINDS, "INVALID_FIELD", "资产类型未开放", field="kind")
        for field in ("origin", "source"):
            if field in changes:
                if changes[field] is None:
                    section.pop(field, None)
                else:
                    section[field] = changes[field]
        ensure(not ("origin" in section and "source" in section), "INVALID_FIELD", "origin 和 source 至多提供一项")
        if changes.get("origin"):
            origin = changes["origin"]
            ensure(re.fullmatch(RUN_ID, origin) and origin in self.sections, "UNKNOWN_REF", "来源运行不存在", ref=origin)
            ensure(not self.depends_on(origin, row["id"]), "INVALID_FIELD", "来源会造成循环血缘", field="origin")
        final_kind = changes.get("kind", value(section, "类型"))
        if not changes.keys() & {"version", "location", "locations"}:
            ensure(final_kind == "环境" or location_names(row), "INVALID_FIELD", LOCATION_HINT, field="locations")
            return
        version = changes.get("version", value(section, "版本"))
        entries = self.asset_locations(changes, final_kind, version, at, who, row["project"], row)
        if "location" in changes or "locations" in changes:
            section["locations"] = entries
            section["body"] = "\n".join(line for line in section["body"].splitlines()
                                         if not line.startswith("- 位置："))

    def asset_locations(self, fields, kind, version, at, who, project, row=None):
        ensure(not ("location" in fields and "locations" in fields), "INVALID_FIELD", "位置字段请二选一")
        names = location_names(row) if row else []
        raw = fields.get("locations", names)
        if "location" in fields:
            raw = [fields["location"], *names[1:]]
        ensure(raw or kind == "环境", "INVALID_FIELD", "非环境资产至少一个位置。" + LOCATION_HINT, field="locations")
        old = {}
        if row and fields.keys() & {"locations", "location"}:
            old = {entry["location"]: entry for entry in locations(row)}
        entries = {}
        for i, part in enumerate(raw):
            item = part if isinstance(part, dict) else {"location": part}
            try:
                extra = item.keys() - {"location", "name", "description"}
                ensure(not extra, "INVALID_FIELD", "位置仅接受 location、name、description",
                       field=min(extra, default="location"))
                path = address(item.get("location"))
                meta = location_metadata(item, editing=row is not None)
                if "locations" in fields:
                    check_location(path)
                ensure(path not in entries, "DUPLICATE", "资产位置重复", field="location")
                self.duplicate_location(path, version, project, row["id"] if row else None)
            except Rejected as exc:
                if "locations" not in fields:
                    raise
                details = dict(exc.error)
                field = f"locations[{i}]." + details.get("field", "location")
                details.update(field=field, message=f"{field}：{exc}")
                raise Rejected(**details) from None
            entry = dict(old.get(path) or dict(location=path, history=[
                dict(status="未核验", at=at, who=who, basis="")]))
            entry.update(meta)
            entries[path] = {k: v for k, v in entry.items() if v is not None}
        return list(entries.values())

    def save_location(self, row, req, at, who):
        status, path = req.get("status", "未核验"), req["location"]
        ensure(status in LOCATION_STATES, "INVALID_FIELD", "位置状态未开放", field="status")
        ensure("basis" not in req or "status" in req, "INVALID_FIELD", "提交依据时请补充状态", field="status")
        ensure(status == "未核验" or "basis" in req, "INVALID_FIELD", "位置状态需要依据", field="basis")
        meta = location_metadata(req)
        entries = locations(row)
        item = next((entry for entry in entries if entry["location"] == path), None)
        if item is None:
            self.duplicate_location(path, value(row["sections"][0], "版本"), row["project"], row["id"])
            item = dict(location=path, history=[])
            entries.append(item)
        fact = dict(status=status, basis=req.get("basis", ""))
        history = item["history"]
        if not history or ("status" in req and any(history[-1].get(k, "") != v for k, v in fact.items())):
            history.append(dict(fact, at=at, who=who))
        else:
            ensure(any(item.get(k) != v for k, v in meta.items()), "DUPLICATE", "位置无变化", id=row["id"])
        item.update(meta)
        top = row["sections"][0]
        top["body"] = "\n".join(line for line in top["body"].splitlines() if not line.startswith("- 位置："))

    def change_guide(self, section, req, at, rev):
        ensure(value(section, "类型") in {"代码", "环境"}, "INVALID_FIELD", "仅代码和环境可附操作说明")
        guides = section.setdefault("guides", [])
        current = section.get("guide_rev")
        if req["op"] == "withdraw_guide":
            ensure(current is not None, "INVALID_STATE", "没有可撤下的现行说明")
            guides[-1]["withdrawn"] = dict(at=at, reason=req["reason"], rev=rev)
            section["guide_rev"] = None
            return
        ensure("text" in req or "source" in req, "INVALID_FIELD", "操作说明至少要有正文或来源")
        source = req.get("source", "")
        if re.fullmatch(r"@A[0-9]{3,}", source):
            ref = source[1:]
            ensure(ref in self.records, "UNKNOWN_REF", "说明来源资产不存在 " + ref, ref=ref)
            ensure(ref != section["key"], "INVALID_FIELD", "说明来源不能指向所属资产", field="source")
        guides.append(dict({k: req[k] for k in ("applies", "verify", "text", "source") if k in req}, rev=rev, at=at))
        section["guide_rev"] = rev

    def change_run(self, row, req, at, who):
        creating = req["op"] == "run"
        if creating:
            state = req.get("state", "未知")
            ensure(state in NEXT, "INVALID_STATE", "运行状态未开放")
            number = len(row["sections"])
            target = f"{row['id']}/R{number}"
            section = dict(key=target, label=f"R{number} {req['title']}", occurred_at=req.get("occurred_at", ""))
        else:
            target = req["target"]
            section = self.sections[target]
            old = value(section, "状态")
            ensure(NEXT[old], "INVALID_STATE", "终态请用 edit 修订，重试请新增运行")
            ensure(req.keys() & {"state", "result", "inputs", "method", "body", "handoff", "markdown", "images"},
                   "INVALID_FIELD", "update 至少提供一个业务字段")
            state = req.get("state", old)
            ensure(state == old or state in NEXT[old], "INVALID_STATE", f"禁止 {old} → {state}，重试请新增运行")

        method = req.get("method", value(section, "做法"))
        inputs = section.get("inputs")
        if "inputs" in req:
            inputs = self.checked_inputs(req["inputs"], target)
        input_text = value(section, "使用") if inputs is None else format_inputs(inputs)
        result = req.get("result", value(section, "结果"))
        if not creating:
            ensure("images" in req or ("markdown" in req and req["markdown"] != section.get("markdown"))
                   or state != old or result != value(section, "结果") or method != value(section, "做法")
                   or inputs != section.get("inputs")
                   or ("body" in req and req["body"] != section.get("body_text"))
                   or ("handoff" in req and req["handoff"] != value(row["sections"][0], "交接")),
                   "DUPLICATE", "运行和交接均无变化", id=target)
            if "initial" not in section:
                section["initial"] = dict(body=section["body"], inputs=section.get("inputs"))
            section.setdefault("updates", []).append(dict(at=at, who=who, state=state, result=result,
                                                          method=method, inputs=inputs))
        body = f"- 状态：{state}\n- 经手：{who}\n- 使用：{input_text}\n- 做法：{method}\n- 结果：{result}"
        section["body"] = body
        if "markdown" in req:
            section["label"] = target.split("/")[1] + " " + req["title"]
        set_body(section, req)
        if inputs is not None:
            section["inputs"] = inputs
        if creating:
            section["initial"] = dict(body=body, inputs=inputs)
            row["sections"].append(section)
            self.sections[target] = section
        return target


def format_inputs(inputs):
    parts = []
    for item in inputs:
        ref = "@" + item["ref"] if "ref" in item else ""
        guide = f"（说明 rev {item['guide_rev']}）" if "guide_rev" in item else ""
        parts.append(item["role"] + " " + " ".join(filter(None, [ref + guide, item.get("detail")])))
    return " · ".join(parts) or "无"
