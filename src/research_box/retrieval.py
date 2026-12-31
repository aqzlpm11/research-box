"""Project-scoped record listings, matching and snippets."""
import re
from datetime import date, datetime, timezone

from .catalogue import actual_run, attachments, deletion, ensure, location_names, numbered_reports, value
from .validation import RUN_ID


def start_key(raw):
    """Use the service timezone at the recorded instant, even for offline readers."""
    if not raw or raw == "未知":
        return None
    try:
        if len(raw) == 10:
            day = date.fromisoformat(raw).isoformat()
            return dict(day=day, label=day, instant=None)
        stamp = datetime.fromisoformat(raw.removesuffix("Z") + ("+00:00" if raw.endswith("Z") else ""))
        # Naive historical times denote wall time on this host.
        local = stamp.astimezone() if stamp.tzinfo else stamp
        instant = stamp.astimezone(timezone.utc).isoformat(timespec="microseconds")
        return dict(day=local.date().isoformat(), label=local.replace(tzinfo=None).isoformat(" ", timespec="seconds"),
                    instant=instant)
    except (ValueError, OverflowError, OSError):
        return None


def experiment_meta(row):
    explicit = row["sections"][0].get("occurred_at")
    display = explicit
    inferred = False
    if explicit in (None, "", "未知"):
        candidates = []
        for run in row["sections"][1:]:
            if run.get("deleted") or not actual_run(run):
                continue
            key = start_key(run.get("occurred_at"))
            if key:
                number = int(run["key"].split("/R")[1])
                candidates.append((key["day"], key["instant"] is None, key["instant"], number, run["occurred_at"]))
        display = min(candidates)[-1] if candidates else None
        inferred = bool(candidates)
    return dict(deleted=row.get("deleted", False), deleted_at=row.get("deleted_at"),
                occurred_at=explicit, display_date=display, date_inferred=inferred)


SEARCH_LABELS = {
    "E": {"目的": "purpose", "交接": "handoff"},
    "R": {"状态": "state", "做法": "method", "结果": "result", "经手": "actor"},
    "A": {"类型": "kind", "用途": "purpose", "版本": "version"},
}


def search_fields(row, section, include_archived=False):
    """Current visible values only. Keep field order consistent with the offline reader."""
    key = section["key"]
    kind = "R" if "/" in key else key[0]
    yield "id", key
    for move in section.get("moves", []):
        yield "previous_id", move["previous_id"]
    yield "title", section["label"].partition(" ")[2] if kind == "R" else row["title"]
    if kind in ("E", "A"):
        yield "project", row["project"]
    for label, name in SEARCH_LABELS[kind].items():
        yield name, value(section, label)
    for name in ("origin", "source", "occurred_at", "markdown", "body_text"):
        if section.get(name):
            yield "body" if name == "body_text" else name, section[name]
    if "inputs" not in section:
        yield "inputs", value(section, "使用")
    for item in section.get("inputs", []):
        for name in ("role", "ref", "detail"):
            yield "inputs." + name, item.get(name, "")
    if kind == "A":
        for path in location_names(row):
            yield "location", path
        for place in section.get("locations", []):
            for key in ("name", "description"):
                if key in place:
                    yield "locations." + key, place[key]
        for guide in section.get("guides", []):
            if guide["rev"] == section.get("guide_rev") and not guide.get("withdrawn"):
                for name in ("applies", "verify", "text", "source"):
                    yield "guide." + name, guide.get(name, "")
    for entry in section.get("corrections", []):
        for name in ("statement", "basis"):
            yield "corrections." + name, entry[name]
    reports = dict(numbered_reports(section))
    for number, report in reports.items():
        if "markdown" in report and (include_archived or not report.get("archived")):
            yield "report.markdown", report["markdown"], number, True, bool(report.get("archived"))
    for number, entry in enumerate(attachments(section), 1):
        archived = bool(entry.get("archived"))
        if archived and not include_archived:
            continue
        for name in ("name", "description", "location", "path"):
            yield "attachments." + name, entry.get(name, ""), number, number in reports, archived


def excerpt(text, start=0, length=0):
    if len(text) <= 120:
        return text
    left = min(max(0, start - max(0, (118 - length) // 2)), len(text) - 118)
    return ("…" if left else "") + text[left:left + 118] + ("…" if left + 118 < len(text) else "")


def first_match(row, section, query, include_archived=False, folds=None):
    for name, text, *attachment in search_fields(row, section, include_archived):
        if not text:
            continue
        if folds is not None and name == "report.markdown":
            if text not in folds:
                lowered = text.casefold()
                folds[text] = text if lowered == text else lowered
            folded = folds[text]
        else:
            folded = text.casefold()
        start = folded.find(query)
        if start >= 0:
            if len(folded) != len(text):
                # Case folding can expand a character. Recover the original offset.
                offset = 0
                for i, char in enumerate(text):
                    offset += len(char.casefold())
                    if offset > start:
                        start = i
                        break
            show = dict(id=section["key"], rev=row["rev"])
            match = dict(field=name, snippet=excerpt(text, start, len(query)), show=show)
            if attachment:
                number, report, archived = attachment
                if report:
                    show["item"] = number
                else:
                    match["item"] = number
                if archived:
                    match["archived"] = True
                    if not report:
                        show["include_archived"] = True
            return match


def list_item(row, section):
    key = section["key"]
    kind = "R" if "/" in key else key[0]
    source = section if kind == "R" else row
    preferred = value(section, {"E": "交接", "R": "结果", "A": "用途"}[kind])
    if "markdown" in section:
        preferred = "\n".join(line for line in section["markdown"].splitlines()
                              if not line.strip().startswith("# ")).strip()
    item = dict(id=key, kind=kind, project=row["project"], rev=row["rev"],
                title=section["label"].partition(" ")[2] if kind == "R" else row["title"],
                summary=excerpt(preferred or section.get("body_text", "")),
                created_at=source.get("created_at"), updated_at=source.get("updated_at"))
    if kind == "E":
        item.update(experiment_meta(row), run_count=sum(not s.get("deleted") for s in row["sections"][1:]))
    elif kind == "R":
        item.update(experiment=row["id"], state=value(section, "状态"),
                    occurred_at=section.get("occurred_at"))
    hidden = deletion(row, section)
    item.update(deleted=bool(hidden), deleted_at=hidden["deleted_at"] if hidden else None)
    return item


def list_records(box, args):
    ensure(args.offset >= 0 and 0 < args.limit <= 200, "INVALID_FIELD", "offset ≥ 0，limit 需为 1–200")
    parent, kind = getattr(args, "parent", None), args.kind
    ensure(kind in (None, "E", "R", "A"), "INVALID_FIELD", "kind 仅支持 E、R、A", field="kind")
    if parent is not None:
        ensure(kind in (None, "R") and re.fullmatch(r"E[0-9]{3,}", parent),
               "INVALID_FIELD", "parent 需要完整实验编号，仅与 R 同用", field="parent")
        ensure(parent in box.records, "UNKNOWN_REF", "找不到实验 " + parent, ref=parent)
        kind = "R"
    project = args.project
    if project is None:
        if parent:
            project = box.records[parent]["project"]
        else:
            ensure(len(box.projects) <= 1, "INVALID_FIELD", "多个项目时请先用 describe 确认 project", field="project")
            project = box.projects[0] if box.projects else ""
    ref = getattr(args, "input", None)
    if ref is not None:
        ensure(kind in (None, "R") and isinstance(ref, str) and re.fullmatch(rf"A[0-9]{{3,}}|{RUN_ID}", ref),
               "INVALID_FIELD", "input 需要一个资产或完整运行编号，仅与 R 同用", field="input")
        kind = "R"
        ref = box.moved.get(ref, ref)
        ensure(ref in box.sections and box.records[ref.split("/")[0]]["project"] == project,
               "UNKNOWN_REF", "当前项目中没有该输入", field="input")
    folds = vars(box).setdefault("snapshot_folds", {}) if args.query and hasattr(box, "snapshot_log") else None
    q = args.query.strip().removeprefix("@").casefold()
    include_archived = getattr(args, "include_archived", False)
    rows = []
    for row in box.records.values():
        if row["id"][0] not in ("E", "A") or (parent and row["id"] != parent):
            continue
        if row["project"] != project:
            continue
        for section in row["sections"]:
            key = section["key"]
            current = "R" if "/" in key else key[0]
            aggregate = q and kind == "E" and current == "R"
            if aggregate and section.get("deleted"):
                continue
            if bool(deletion(row, section)) != getattr(args, "deleted", False):
                continue
            if kind and kind != current and not aggregate:
                continue
            if current == "R" and not q and kind != "R":
                continue
            if ref and (not actual_run(section) or not any(
                    box.moved.get(i.get("ref"), i.get("ref")) == ref for i in section.get("inputs", []))):
                continue
            match = first_match(row, section, q, include_archived, folds) if q else None
            if q and not match:
                continue
            item = list_item(row, row["sections"][0] if aggregate else section)
            if match:
                if aggregate:
                    match["id"] = key
                item["match"] = match
            rows.append(item)
            if kind == "E":
                break
    if not parent:
        rows.sort(key=lambda item: item["id"])
        rows.sort(key=lambda item: (item.get("match", {}).get("id", item["id"]).casefold() == q,
                                    item["updated_at"] or ""), reverse=True)
    return dict(projects=box.projects, records=rows[args.offset:args.offset + args.limit], total=len(rows))
