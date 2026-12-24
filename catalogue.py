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
SCHEMAS = {
    "submit": {
        "experiment": ("project title purpose handoff", ""),
        "asset": ("kind title purpose version location", "origin source"),
        "location": ("target rev location status", "basis"),
        "run": ("target rev title inputs method state result handoff", "occurred_at"),
        "update": ("target rev state result handoff", "inputs method"),
        "handoff": ("target rev handoff", ""),
        "report": ("target rev title summary location", ""),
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


def short(name, value):
    limit = LIMITS.get(name, 500)
    ensure(isinstance(value, str) and 0 < len(value) <= limit and value == value.strip(),
           "INVALID_FIELD", f"{name} 需要 1–{limit} 个字符，首尾不留空白", field=name)
    ensure(all(c.isprintable() or (name == "text" and c == "\n") for c in value),
           "INVALID_FIELD", f"{name} 含换行或控制字符", field=name)
    return value


def positive(name, value):
    ensure(type(value) is int and value > 0, "INVALID_FIELD", f"{name} 必须是正整数", field=name)


def mentions(text):
    # Code examples and inline code preserve literal identifiers.
    fenced = False
    for line in text.splitlines():
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
        elif not fenced:
            yield from REF.findall(re.sub(r"`[^`]*`", "", line))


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
    unknown = req.keys() - required - set(optional.split()) - {"actor"}
    missing = required - req.keys()
    ensure(not (unknown or missing), "INVALID_FIELD", f"缺少 {sorted(missing)}，未开放 {sorted(unknown)}",
           missing_fields=sorted(missing), unknown_fields=sorted(unknown))
    for name, value in req.items():
        if name in ("rev", "item"):
            positive(name, value)
        elif name == "inputs":
            ensure(isinstance(value, list), "INVALID_FIELD", "inputs 必须是数组", field=name)
        else:
            short(name, value)
    if "project" in req:
        project = req["project"]
        canonical = norm(project)
        ensure(re.fullmatch(r"[\w-][\w .-]*", project) and not project.endswith(".")
               and not re.match(r"^(con|prn|aux|nul|com[0-9]|lpt[0-9])(?:\.|$)", canonical, re.I),
               "INVALID_FIELD", "项目名必须是安全的本地目录名", field="project")
    if "occurred_at" in req and req["occurred_at"] != "未知":
        occurred = req["occurred_at"]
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
    return op


def check_report_summary(summary):
    text = norm(summary).rstrip(".。!?;:，、")
    location_only = re.fullmatch(
        r"(?:详情|详)?(?:请)?(?:见|参见|参考)(?:下方|以下)?(?:附件|报告|原文|链接|文档|日志|材料)\d*", text)
    ensure(not location_only, "INVALID_FIELD", "报告摘要请补一句实际观察，例如两组各覆盖多少样本。",
           field="summary")


def attachments(section):
    # Keep old report receipts and Markdown byte-compatible during replay.
    items = list(section.get("attachments", []))
    for i, r in enumerate(section.get("reports", [])):
        items.insert(r.get("index", i), dict(type="report", name=r["title"],
                                             description=r["summary"], location=r["location"]))
    return items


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

    def duplicate_title(self, prefix, title, project=""):
        for row in self.records.values():
            if row["id"].startswith(prefix) and row["project"] == project and norm(row["title"]) == norm(title):
                raise Rejected("DUPLICATE", "同名记录已存在 " + row["id"], id=row["id"])

    def duplicate_location(self, location, version, exclude=None):
        for row in self.records.values():
            if (row["id"].startswith("A") and row["id"] != exclude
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
        return row

    def apply_current(self, channel, req, at, *, finding=None, tool_only=False):
        op = validate(channel, req)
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
            key = self.add("E", req["title"], f"- 目的：{req['purpose']}\n- 交接：{req['handoff']}", project)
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
        self.duplicate_title("A", req["title"])
        self.duplicate_location(req["location"], req["version"])
        key = self.add("A", req["title"], f"- 类型：{req['kind']}\n- 用途：{req['purpose']}\n- 版本：{req['version']}")
        top = self.sections[key]
        top.update({k: req[k] for k in ("origin", "source") if k in req})
        self.save_location(self.records[key], dict(location=req["location"], status="未核验"), at, who)
        return dict(id=key, rev=1)

    def change(self, req, at, who):
        op, target = req["op"], req["target"]
        asset = r"A[0-9]{3,}"
        experiment = r"E[0-9]{3,}"
        patterns = dict(location=asset, guide=asset, withdraw_guide=asset,
                        attach=f"(?:{asset}|{experiment}|{RUN_ID})",
                        correct=f"(?:{asset}|{RUN_ID})", report=f"(?:{experiment}|{RUN_ID})",
                        run=experiment, update=RUN_ID, handoff=experiment)
        patterns.update(dict.fromkeys(SKILL_ACTIONS, asset))
        row = self.target(req, patterns[op])
        section, top = self.sections[target], row["sections"][0]
        rev = row["rev"] + 1
        receipt = dict(id=target, rev=rev)
        if op == "location":
            self.save_location(row, req, at, who)
        elif op == "attach" or op in SKILL_ACTIONS:
            receipt["item"] = change_attachment(section, req)
        elif op == "report":
            reports = section.setdefault("reports", [])
            items = attachments(section)
            for index, report in enumerate(items, 1):
                if report["type"] != "report" or report.get("path"):
                    continue
                ensure(norm(report["name"]) != norm(req["title"]) and report["location"] != req["location"],
                       "DUPLICATE", "同一处已有同名或同位置材料", id=target, item=index)
            report = dict(title=req["title"], summary=req["summary"], location=req["location"], who=who, format=2)
            if len(items) != len(reports):
                report["index"] = len(items)
            reports.append(report)
            receipt["item"] = len(items) + 1
        elif op == "correct":
            section.setdefault("corrections", []).append(dict(statement=req["statement"], basis=req["basis"], at=at))
        elif op in {"guide", "withdraw_guide"}:
            self.change_guide(section, req, at, rev)
        else:
            if op == "handoff":
                ensure(value(top, "交接") != req["handoff"], "DUPLICATE", "交接无变化", id=target)
            else:
                receipt["id"] = self.change_run(row, req, at, who)
            top["body"] = f"- 目的：{value(top, '目的')}\n- 交接：{req['handoff']}"
        row["rev"] = rev
        return receipt

    def save_location(self, row, req, at, who):
        status, name = req["status"], req["location"]
        ensure(status in LOCATION_STATES, "INVALID_FIELD", "位置状态未开放", field="status")
        ensure(status == "未核验" or "basis" in req, "INVALID_FIELD", "位置状态需要依据", field="basis")
        entries = locations(row)
        item = next((entry for entry in entries if entry["location"] == name), None)
        if item is None:
            self.duplicate_location(name, value(row["sections"][0], "版本"), row["id"])
            item = dict(location=name, history=[])
            entries.append(item)
        fact = dict(status=status, basis=req.get("basis", ""))
        ensure(not item["history"] or any(item["history"][-1].get(k, "") != v for k, v in fact.items()),
               "DUPLICATE", "位置状态与依据无变化", id=row["id"])
        item["history"].append(dict(fact, at=at, who=who))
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
        state = req["state"]
        ensure(state in NEXT, "INVALID_STATE", "运行状态未开放")
        creating = req["op"] == "run"
        if creating:
            number = len(row["sections"])
            target = f"{row['id']}/R{number}"
            section = dict(key=target, label=f"R{number} {req['title']}", occurred_at=req.get("occurred_at", ""))
        else:
            target = req["target"]
            section = self.sections[target]
            old = value(section, "状态")
            ensure(state in NEXT[old], "INVALID_STATE", f"禁止 {old} → {state}，重试请新增运行")

        method = req.get("method", value(section, "做法"))
        inputs = section.get("inputs")
        if "inputs" in req:
            inputs = self.checked_inputs(req["inputs"], target)
        input_text = value(section, "使用") if inputs is None else format_inputs(inputs)
        result = req["result"]
        if not creating:
            ensure(state != old or result != value(section, "结果") or method != value(section, "做法")
                   or inputs != section.get("inputs"), "DUPLICATE", "运行没有新增事实，可单独提交交接", id=target)
            if "initial" not in section:
                section["initial"] = dict(body=section["body"], inputs=section.get("inputs"))
            section.setdefault("updates", []).append(dict(at=at, who=who, state=state, result=result,
                                                          method=method, inputs=inputs))
        body = f"- 状态：{state}\n- 经手：{who}\n- 使用：{input_text}\n- 做法：{method}\n- 结果：{result}"
        section["body"] = body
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
