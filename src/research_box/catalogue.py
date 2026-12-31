"""Apply catalogue events to the in-memory library."""
from pathlib import PureWindowsPath
import re

from .admission import Box as LegacyBox, KINDS, NEXT, norm
from .validation import (ATTACHMENT_TYPES, CLEARABLE, CREATIONS, DECISIONS, DOCUMENT_FIELDS,
                        EDIT_FIELDS, LOCATION_HINT, check_place_fields, MENTION_FIELDS, ROLES, RUN_ID,
                        SKILL_ACTIONS, Rejected, address, check_body, check_date, check_files,
                        check_location, document_fields, ensure, mentions, positive, set_body, short, validate)


def numbered_reports(section):
    for i, report in enumerate(section.get("reports", [])):
        yield report.get("index", i) + 1, report


def material_slots(section):
    # Physical slots in the shared item order. An ordinary attachment may also have type=report.
    slots = [("attachments", i) for i in range(len(section.get("attachments", [])))]
    for i, (number, _) in enumerate(numbered_reports(section)):
        slots.insert(number - 1, ("reports", i))
    return slots


def attachments(section):
    if not section.get("reports"):
        return list(section.get("attachments", []))
    items = []
    for key, index in material_slots(section):
        entry = section[key][index]
        if key == "reports":
            r = entry
            entry = dict(type="report", name=r["title"], description=r.get("summary", ""),
                         location=r.get("location", ""))
            if r.get("archived"):
                entry["archived"] = True
        items.append(entry)
    return items


def archive_material(section, patches):
    ensure(isinstance(patches, list) and patches, "INVALID_FIELD", "attachments 需要非空数组")
    slots = material_slots(section)
    seen, changed, replacements = set(), [], {}
    for patch in patches:
        ensure(isinstance(patch, dict) and set(patch) == {"item", "archived"}
               and type(patch["archived"]) is bool, "INVALID_FIELD", "每项只需 item 与布尔值 archived")
        number = patch["item"]
        positive("item", number)
        ensure(number <= len(slots) and number not in seen, "INVALID_FIELD", "附件序号越界或重复", item=number)
        seen.add(number)
        key, index = slots[number - 1]
        old = section[key][index]
        ensure(old.get("type") != "skill", "FORBIDDEN", "Skill 只允许库主通过专用操作管理", item=number)
        if old.get("archived", False) == patch["archived"]:
            continue
        if key not in replacements:
            replacements[key] = section[key].copy()
        entry = replacements[key][index] = old.copy()
        if patch["archived"]:
            entry["archived"] = True
        else:
            entry.pop("archived")
        changed.append(patch)
    section.update(replacements)
    return changed


def report_at(section, item):
    for number, report in numbered_reports(section):
        if number == item:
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
    ensure(not req.get("save") or ("location" in req and not req.keys() & {"markdown", "images", "files"}),
           "INVALID_FIELD", "save:true 需要本次 location，不同时传 markdown、images 或 files")
    ensure(not ("markdown" in req and "location" in req), "INVALID_FIELD", "markdown 和 location 二选一")
    ensure(not ("location" in req and "markdown" in report and not req.get("save")),
           "INVALID_FIELD", "重新导入已存报告请提供 save:true")
    ensure(not req.keys() & {"images", "files"} or "markdown" in req or "markdown" in report,
           "INVALID_FIELD", "位置型报告需要先提供正文")
    changes = {k: req[k] for k in ("title", "location", "summary", "markdown") if k in req}
    ensure(creating or req.get("save") or req.keys() & {"images", "files"} or any(report.get(k) != v for k, v in changes.items()),
           "DUPLICATE", "报告没有变化")
    title = req.get("title", report.get("title"))
    location = req.get("location", report.get("location"))
    for index, other in enumerate(items, 1):
        if index != number and other["type"] == "report" and not other.get("path"):
            ensure(norm(other["name"]) != norm(title) and (not location or other["location"] != location),
                   "DUPLICATE", "同一处已有同名或同位置材料", id=req["target"], item=index, archived=other.get("archived", False))
    if creating:
        report.update(summary="", format=2)
        if len(items) != len(reports):
            report["index"] = len(items)
        reports.append(report)
    report.update(changes, who=who)
    return number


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
    if req.get("save"):
        matches = [(i, old) for i, old in enumerate(items, 1)
                   if all(old.get(k) == entry.get(k) for k in ("type", "location", "path"))]
        if matches:
            i, old = matches[0]
            ensure(len(matches) == 1 and "file" not in old and old["name"] == entry["name"]
                   and i not in dict(numbered_reports(section)), "DUPLICATE", "该附件已登记", item=i, archived=old.get("archived", False))
            ensure("description" not in entry or entry["description"] == old.get("description"),
                   "INVALID_FIELD", "补存不能更改附件说明，请核对原条目", item=i)
            return i
    for i, old in enumerate(items, 1):
        if i == number:
            ensure(old != entry, "DUPLICATE", "Skill 未变化", item=i)
        else:
            ensure(any(old.get(k) != entry.get(k) for k in ("type", "location", "path")),
                   "DUPLICATE", "该附件已登记", id=req["target"], item=i, archived=old.get("archived", False))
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


def actual_run(section):
    return value(section, "状态") != "待执行"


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


def deletion(row, section):
    """The parent takes precedence, without clearing a run's own marker."""
    if row.get("deleted"):
        return row
    if section.get("deleted"):
        return section


def locations(row):
    top = row["sections"][0]
    if "locations" not in top:
        top["locations"] = [
            dict(location=line.removeprefix("- 位置："))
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
        self.moved = {}  # Previous full run IDs point directly to the current ID.
        self.previous_views = {}
        self.legacy_places = {}
        self.sequence = 0
        self.checkpoint = ""

    def check_refs(self, text):
        for ref in mentions(text):
            ensure(ref in self.sections or ref in self.moved, "UNKNOWN_REF", "引用不存在 @" + ref, ref=ref)

    def checked_inputs(self, entries, target):
        for item in entries:
            ensure(not isinstance(item, dict) or "ref_rev" not in item,
                   "INVALID_FIELD", "ref_rev 是登记时的资产修订，只读，请移除", field="ref_rev")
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
            ensure(ref is None or ((ref in self.sections or ref in self.moved) and (asset or re.fullmatch(RUN_ID, ref))),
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
            key = self.moved.get(key, key)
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
            if (not row.get("deleted") and row["project"] == project and row["id"].startswith("A") and row["id"] != exclude
                    and value(row["sections"][0], "版本") == version and location in location_names(row)):
                raise Rejected("DUPLICATE", "相同位置与版本已有 " + row["id"], id=row["id"])

    def target(self, req, pattern, suggestion=False):
        key = req["target"]
        if suggestion:
            row = self.suggestions.get(key)
        else:
            if key in self.moved:
                raise Rejected("REV_CONFLICT", f"{key} 已移至 {self.moved[key]}，请重读后再提交", current_id=self.moved[key])
            row = self.records.get(key.split("/")[0]) if key in self.sections else None
        ensure(row is not None, "UNKNOWN_REF", "目标不存在 " + key, ref=key)
        ensure(re.fullmatch(pattern, key), "INVALID_FIELD", "目标类型不适用 " + key, field="target")
        rev = row.get("rev", 1)
        ensure(req["rev"] == rev, "REV_CONFLICT", f"{row['id']} 已更新，请重读", current_rev=rev)
        if not suggestion:
            hidden = deletion(row, self.sections[key])
            if hidden:
                blocked = hidden.get("id", key)
                ensure(blocked == key and req["op"] in ("delete", "restore"),
                       "RECORD_DELETED", f"记录已移入回收站，请先恢复 {blocked}", id=blocked)
        return row

    def apply_current(self, channel, req, at, *, finding=None, tool_only=False, legacy_change=False):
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
            return self.create_asset(req)
        return self.change(req, at, who, legacy_change)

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

    def create_asset(self, req):
        ensure(req["kind"] in KINDS, "INVALID_FIELD", "资产类型未开放", field="kind")
        ensure(not ("origin" in req and "source" in req), "INVALID_FIELD", "origin 和 source 至多提供一项")
        if "origin" in req:
            ref = req["origin"]
            ensure(re.fullmatch(RUN_ID, ref) and (ref in self.sections or ref in self.moved),
                   "UNKNOWN_REF", "来源运行不存在 " + ref, ref=ref)
        project = req.get("project", "")
        if self.scoped:
            if not project and len(self.projects) == 1:
                project = self.projects[0]
            ensure(project, "INVALID_FIELD", "请先开放项目并在 asset 中指定 project", field="project")
            ensure(project in self.projects, "PROJECT_CLOSED", "项目未开放 " + project, field="project")
        self.duplicate_title("A", req["title"], project)
        entries = self.asset_locations(req, req["kind"], req.get("version"), project)
        key = self.add("A", req["title"], f"- 类型：{req['kind']}\n- 用途：{req.get('purpose', '')}\n- 版本：{req.get('version', '')}", project)
        top = self.sections[key]
        set_body(top, req)
        top.update({k: req[k] for k in ("origin", "source") if k in req})
        if entries:
            top["locations"] = entries
        return dict(id=key, rev=1)

    def change(self, req, at, who, legacy_change):
        op, target = req["op"], req["target"]
        asset = r"A[0-9]{3,}"
        experiment = r"E[0-9]{3,}"
        patterns = dict(location=asset, guide=asset, withdraw_guide=asset,
                        edit=f"(?:{asset}|{experiment}|{RUN_ID})",
                        attach=f"(?:{asset}|{experiment}|{RUN_ID})",
                        correct=f"(?:{asset}|{RUN_ID})", report=f"(?:{experiment}|{RUN_ID})",
                        run=experiment, update=RUN_ID, handoff=experiment)
        patterns.update(delete=patterns["edit"], restore=patterns["edit"])
        patterns.update(dict.fromkeys(SKILL_ACTIONS, asset))
        row = self.target(req, patterns[op])
        section, top = self.sections[target], row["sections"][0]
        was_plan = "/" in target and not actual_run(section)
        if op in ("handoff", "update", "run") and "handoff" in req:
            ensure("markdown" not in top, "INVALID_FIELD", "请用 edit 修改实验 Markdown")
        if op == "update" and "markdown" in section and "markdown" not in req:
            ensure(not req.keys() & {"body", "method", "result"}, "INVALID_FIELD", "请改用 markdown")
        rev = row["rev"] + 1
        receipt = dict(id=target, rev=rev)
        if op == "edit" and "attachments" in req["changes"]:
            ensure(row["project"], "INVALID_STATE", "请库主先为资产确认项目")
            ensure(not req["changes"].keys() & {"parent", "parent_rev"}, "INVALID_FIELD", "请单独移动运行")
        if op in ("delete", "restore"):
            deleted = op == "delete"
            receipt["deleted"] = deleted
            ensure(not target.startswith("A") or row["project"], "INVALID_STATE", "请库主先为资产确认项目")
            subject = section if "/" in target else row
            runs = [section] if "/" in target else row["sections"][1:]
            running = [s["key"] for s in runs if not s.get("deleted") and value(s, "状态") == "进行中"]
            if deleted and running:
                receipt.update(running=running, warning="仍有进行中的运行，删除记录不会停止任务")
            if bool(subject.get("deleted")) == deleted:
                return dict(receipt, rev=row["rev"], changed=False)
            subject.update(deleted=deleted, deleted_at=at if deleted else None)
        elif op == "edit" and "project" in req["changes"]:
            project = req["changes"]["project"]
            ensure(target.startswith("A") and not row["project"] and set(req["changes"]) == {"project"},
                   "INVALID_FIELD", "只能为未归属资产单独指定项目")
            ensure(project in self.projects, "PROJECT_CLOSED", "请选择已开放项目")
            self.duplicate_title("A", row["title"], project, target)
            for path in location_names(row):
                self.duplicate_location(path, value(top, "版本"), project, target)
            row["project"] = project
        elif op == "edit" and req["changes"].keys() & {"parent", "parent_rev"}:
            changes = dict(req["changes"])
            parent = changes.pop("parent", None)
            parent_rev = changes.pop("parent_rev", None)
            ensure("/" in target and isinstance(parent, str) and re.fullmatch(experiment, parent)
                   and parent != row["id"], "INVALID_FIELD", "只能将运行移到另一个实验", field="parent")
            positive("parent_rev", parent_rev)
            dest = self.target(dict(op="edit", target=parent, rev=parent_rev), experiment)
            ensure(dest["project"] == row["project"], "INVALID_FIELD", "不能跨项目移动运行", field="parent")
            if changes:
                self.edit(row, section, changes, at, who)
            new_id = self.move_run(row, dest, section, req, at)
            receipt.update(id=new_id, rev=dest["rev"], previous_id=target, previous_parent_rev=rev)
        elif op == "edit":
            old_title, old_section = row["title"], section.copy()
            changes = dict(req["changes"])
            if "attachments" in changes:
                changed = archive_material(section, changes.pop("attachments"))
                if changed:
                    receipt["attachments"] = changed
            if changes:
                self.edit(row, section, changes, at, who)
            ensure(old_title != row["title"] or old_section != section or req["changes"].keys() & {"images", "files"},
                   "DUPLICATE", "记录没有变化", id=target)
        elif op == "location":
            self.save_location(row, req, legacy_change)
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
        if op in ("run", "update", "edit") and "/" in receipt["id"]:
            run = self.sections[receipt["id"]]
            changes = req.get("changes", req)
            if not actual_run(run):
                run.pop("_input_revs", None)
            elif "inputs" in changes or was_plan:
                previous = run.get("_input_revs", {})
                run["_input_revs"] = {
                    ref: previous[ref] if ref in previous else self.records[ref]["rev"]
                    for item in run.get("inputs", [])
                    if (ref := item.get("ref", "")).startswith("A") and ref in self.records
                }
        row["rev"] = rev
        return receipt

    def edit(self, row, section, changes, at, who):
        target = section["key"]
        kind = "R" if "/" in target else target[0]
        unknown = changes.keys() - set(EDIT_FIELDS[kind])
        ensure(not unknown, "INVALID_FIELD", f"不可编辑的字段 {sorted(unknown)}", unknown_fields=sorted(unknown))
        if "markdown" in section:
            ensure(not changes.keys() & DOCUMENT_FIELDS, "INVALID_FIELD", "请用 markdown 修改文档")
        # Runs without a registered time can carry the legacy empty string.
        if changes.get("occurred_at") == section.get("occurred_at") == "":
            changes = {k: v for k, v in changes.items() if k != "occurred_at"}
        changes = document_fields(changes)
        for name, content in changes.items():
            if name in ("files", "images"):
                check_files(name, content)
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
            self.edit_asset(row, section, changes)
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

    def edit_asset(self, row, section, changes):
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
            ensure(re.fullmatch(RUN_ID, origin) and (origin in self.sections or origin in self.moved), "UNKNOWN_REF", "来源运行不存在", ref=origin)
            ensure(not self.depends_on(origin, row["id"]), "INVALID_FIELD", "来源会造成循环血缘", field="origin")
        final_kind = changes.get("kind", value(section, "类型"))
        if not changes.keys() & {"version", "location", "locations"}:
            ensure(final_kind == "环境" or location_names(row), "INVALID_FIELD", LOCATION_HINT, field="locations")
            return
        version = changes.get("version", value(section, "版本"))
        entries = self.asset_locations(changes, final_kind, version, row["project"], row)
        if "location" in changes or "locations" in changes:
            section["locations"] = entries
            section["body"] = "\n".join(line for line in section["body"].splitlines()
                                         if not line.startswith("- 位置："))

    def asset_locations(self, fields, kind, version, project, row=None):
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
                check_place_fields(item)
                extra = item.keys() - {"location", "name", "description"}
                ensure(not extra, "INVALID_FIELD", "位置仅接受 location、name、description",
                       field=min(extra, default="location"))
                path = address(item.get("location"))
                meta = location_metadata(item, editing=row is not None)
                if "locations" in fields:
                    check_location(path)
                ensure(path not in entries, "DUPLICATE", "资产位置重复", field="location")
                if not row or path not in names or version != value(row["sections"][0], "版本"):
                    self.duplicate_location(path, version, project, row["id"] if row else None)
            except Rejected as exc:
                if "locations" not in fields:
                    raise
                details = dict(exc.error)
                field = f"locations[{i}]." + details.get("field", "location")
                details.update(field=field, message=f"{field}：{exc}")
                raise Rejected(**details) from None
            entry = dict(old.get(path) or dict(location=path))
            entry.update(meta)
            entries[path] = {k: v for k, v in entry.items() if v is not None}
        return list(entries.values())

    def save_location(self, row, req, legacy_change):
        path = req["location"]
        meta = location_metadata(req)
        entries = locations(row)
        item = next((entry for entry in entries if entry["location"] == path), None)
        if item is None:
            self.duplicate_location(path, value(row["sections"][0], "版本"), row["project"], row["id"])
            item = dict(location=path)
            entries.append(item)
        elif not legacy_change:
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

    def next_run_id(self, row):
        number = len(row["sections"])
        while True:
            key = f"{row['id']}/R{number}"
            if key not in self.sections and key not in self.moved:
                return key
            number += 1

    def move_run(self, source, dest, section, req, at):
        old = section["key"]
        # A run owns its former IDs permanently. Returning to an E restores its original ID.
        previous = [key for key, current in self.moved.items() if current == old]
        new = next((key for key in previous if key.startswith(dest["id"] + "/")), None)
        new = new or self.next_run_id(dest)
        for key in [*previous, old]:
            self.moved[key] = new
        self.moved.pop(new, None)
        source["sections"].remove(section)
        del self.sections[old]
        section.update(key=new, label=new.split("/")[1] + " " + section["label"].partition(" ")[2])
        self.sections[new] = section
        dest["sections"].append(section)
        if new in previous:
            # Undo also restores the run's original position in its experiment.
            dest["sections"][1:] = sorted(dest["sections"][1:], key=lambda s: int(s["key"].split("/R")[1]))
        dest["rev"] += 1
        section.setdefault("moves", []).append(dict(
            previous_id=old, id=new, at=at, actor=req.get("actor", "未署名"),
            previous_parent_rev=source["rev"] + 1, rev=dest["rev"]))
        return new

    def change_run(self, row, req, at, who):
        creating = req["op"] == "run"
        if creating:
            state = req.get("state", "未知")
            ensure(state in NEXT, "INVALID_STATE", "运行状态未开放")
            target = self.next_run_id(row)
            section = dict(key=target, label=target.split("/")[1] + " " + req["title"], occurred_at=req.get("occurred_at", ""))
        else:
            target = req["target"]
            section = self.sections[target]
            old = value(section, "状态")
            ensure(NEXT[old], "INVALID_STATE", "终态请用 edit 修订，重试请新增运行")
            ensure(req.keys() & {"state", "result", "inputs", "method", "body", "handoff", "markdown", "images", "files"},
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
            ensure(req.keys() & {"images", "files"} or ("markdown" in req and req["markdown"] != section.get("markdown"))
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


def registered_inputs(section):
    revisions = section.get("_input_revs", {})
    return [dict(item, ref_rev=revisions[item["ref"]]) if item.get("ref") in revisions
            else dict(item) for item in section["inputs"]]


def document(row, section):
    """Project legacy writing into one editable document without changing old snapshots."""
    if "markdown" in section:
        return section["markdown"]
    run = "/" in section["key"]
    title = section["label"].partition(" ")[2] if run else row["title"]
    blocks = ["# " + title]
    for label in ("目的", "交接", "做法", "结果", "用途"):
        if text := value(section, label):
            blocks.extend(("## " + label, text))
    if section.get("body_text"):
        blocks.append(section["body_text"])
    return "\n\n".join(blocks)
