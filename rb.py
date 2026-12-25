"""Research Box. Run without arguments to check and refresh the local reader."""
import argparse
from contextlib import contextmanager, nullcontext
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import report_files
import shutil
import sys
import tempfile
import time

from admission import KINDS, NEXT, REF as LEGACY_REF, require
from catalogue import (CREATIONS, ATTACHMENT_TYPES, EDIT_FIELDS, SKILL_ACTIONS, Box, DECISIONS, LIMITS, LOCATION_GUIDE, LOCATION_STATES, ROLES, SCHEMAS,
                       SUBMIT_TYPES, attachments, check_location, location_names, report_at,
                       Rejected, ensure, is_tool_suggestion, short, value)
from relations import index, references

ROOT = Path(__file__).resolve().parent
VERSION = "0.0.10"
PIN_FILE = "pinned-experiments.local.json"
LOG = "history.jsonl"
SAMPLES_DISMISSED = ".starter-samples-dismissed"
FOLDERS = ("projects", "assets", "skills")
FORMAT = 2
SKILL_FILES = ("SKILL.md", "templates/experiment.md", "templates/run.md", "templates/asset.md")
PAGE_SEAL = "\n<!-- Research Box snapshot "


def dump(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def read(path):
    return path.read_text(encoding="utf-8-sig")


def parse_json(raw):
    def unique(pairs):
        require(len(dict(pairs)) == len(pairs), "JSON 中有重名字段")
        return dict(pairs)
    def reject_constant(token):
        raise ValueError("不是有效 JSON 数值 " + token)
    return json.loads(raw, object_pairs_hook=unique, parse_constant=reject_constant)


def request():
    req = parse_json(sys.stdin.buffer.read().decode("utf-8-sig"))
    require(isinstance(req, dict), "需要一个 JSON 对象")
    return req


def data_dir():
    setting = os.environ.get("RESEARCH_BOX_DATA_DIR")
    base = Path(setting).expanduser() if setting else ROOT / "data"
    ensure(base.is_absolute() and not str(base).startswith(("//", "\\\\")),
           "STORE_CONFLICT", "RESEARCH_BOX_DATA_DIR 需要本机绝对路径")
    ensure(base.resolve() == base and (base == ROOT / "data" or
           (not base.is_relative_to(ROOT) and not ROOT.is_relative_to(base))),
           "STORE_CONFLICT", "数据目录请使用默认 data 或仓库外的独立目录，不接受重定向")
    return base


@contextmanager
def locked(base=None):
    base = base or data_dir()
    base.mkdir(parents=True, exist_ok=True)
    lock = base / ".rb.lock"
    deadline = time.monotonic() + 3
    while True:
        try:
            lock.touch(exist_ok=False)
            break
        except FileExistsError:
            if time.monotonic() >= deadline:
                raise Rejected("STORE_CONFLICT", "库正在使用，请稍后重试。异常退出后请确认写入者状态。") from None
            time.sleep(0.05)
    try:
        yield
    finally:
        lock.unlink()


def atomic(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
            tmp = Path(f.name)
            f.write(content if isinstance(content, bytes) else content.encode("utf-8"))
            f.flush()
            os.fsync(f.fileno())
        tmp.replace(path)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def checksum(previous, body):
    return hashlib.sha256((previous + dump(body)).encode("utf-8")).hexdigest()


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


def check_project_refs(box, result, previous):
    row = box.records.get(result.get("id", "").split("/")[0])
    if row:
        for _, ref, _ in set(references(row)) - previous:
            other = box.records.get(ref.split("/")[0])
            if other and other["id"][0] in "EA":
                ensure(other["project"] == row["project"], "INVALID_FIELD",
                       f"不能跨项目引用 @{ref}，请在当前项目登记或选择记录", ref=ref)


def load(until=None, *, storage=None):
    """Replay admitted actions. Checksums detect accidental edits, not identity."""
    box = Box()
    box.scoped = False
    previous = ""
    base = storage or data_dir()
    log_path = base / LOG
    if storage is None and base == ROOT / "data" and (ROOT / LOG).exists():
        marker = base / ".legacy-checksum"
        ensure(log_path.is_file() and marker.is_file() and not marker.is_symlink() and not (ROOT / LOG).is_symlink()
               and read(marker) == hashlib.sha256((ROOT / LOG).read_bytes()).hexdigest(),
               "STORE_CONFLICT", "发现旧版账本或旧账本发生变化。请停止旧服务，核对后运行 python rb.py migrate")
    try:
        require(not log_path.is_symlink() and log_path.resolve() == log_path, "账本不接受重定向")
        if log_path.exists():
            log = read(log_path)
        else:
            for name in FOLDERS:
                folder = base / name
                require(not folder.is_symlink() and folder.resolve() == folder
                        and (not folder.exists() or not any(folder.iterdir())),
                        "正式记录目录已有内容，请从备份恢复账本")
            inspect_page(box, allow_missing=True, storage=base)
            log = ""
    except (OSError, ValueError) as exc:
        raise Rejected("STORE_CONFLICT", f"无法读取 {LOG}：{exc}") from None
    format_seen = 1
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
            old_view = projection(old) if old else None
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
                result = dict(box.apply_current(channel, req, at, finding=event.get("finding"),
                                                tool_only=event.get("tool_only", False)),
                              ok=True, request_id=key[1])
                if "document" in event:
                    apply_document(box, result, event)
                require(result == event["receipt"], "回执不匹配")
                box.requests[key] = (req, result)
                attach_source(box, event, result)
            record_revision(box, result, i, event, old_view)
            previous = digest
            box.checkpoint = digest
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise Rejected("STORE_CONFLICT", f"{LOG} 第 {i} 条异常：{exc}") from None
    if not box.scoped:
        scope_assets(box.records.values(), box.projects)
        box.scoped = True
    return box, log, previous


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
                actor=req.get("actor", "未署名"), fields=list(req.get("changes", {}))))
        if old_view is not None:
            box.previous_views[key] = old_view


def attach_source(box, event, result):
    if event["channel"] == "suggest" and "source" in event:
        item = box.suggestions[result["id"]]
        item["source"] = event["source"]
        if "finding" in event:
            item["finding"] = event["finding"]


def tool_suggestions(box):
    return [item for item in box.suggestions.values() if is_tool_suggestion(item)]


def markdown(row, focus=None):
    lines = [f"# {row['id']} {row['title']}", "", f"> 只读 · rev {row['rev']} · 通过 rb.py 提交"]
    if row.get("deleted"):
        lines.append("> 已移入回收站 · " + row["deleted_at"])
    for s in row["sections"]:
        if focus and s["key"] != focus:
            continue
        if s["label"]:
            lines.extend(("", "## " + s["label"]))
        lines.extend(("", s["body"]))
        if "markdown" in s:
            lines.extend(("", s["markdown"].replace("\r\n", "\n").replace("\r", "\n")))
        if "body_text" in s:
            text = s["body_text"].replace("\r\n", "\n").replace("\r", "\n")
            fence = "`" * max(3, 1 + max(map(len, re.findall(r"`+", text)), default=0))
            lines.extend(("", "### 正文", "", fence, text, fence))
        if s.get("occurred_at"):
            lines.append("- 实际时间：" + s["occurred_at"])
        if s.get("origin"):
            lines.append("- 产自：@" + s["origin"])
        if s.get("source"):
            lines.append("- 来源：" + literal(s["source"]))
        places = s.get("locations", [])
        annotated = any("name" in item or "description" in item for item in places)
        for i, item in enumerate(places):
            status = item["history"][-1]["status"]
            if annotated:
                role = "访问入口" if value(s, "类型") == "环境" else ("副本" if i else "主位置")
                parts = [literal(item[k]) for k in ("name", "location", "description") if k in item]
                lines.append(f"- {role}：" + " · ".join(parts))
            else:
                # Preserve the byte representation of existing generated files.
                lines.append(f"- 位置：{literal(item['location'])} · {status}")
            for check in item["history"]:
                if check.get("at"):
                    evidence = check.get("basis") or "初次登记"
                    lines.append(f"  - {check['at']} · {check['status']} · {evidence}")
        for guide in s.get("guides", []):
            status = "当前" if s.get("guide_rev") == guide["rev"] else "历史版本"
            if "withdrawn" in guide:
                status = "已撤下 · " + guide["withdrawn"]["reason"]
            lines.extend(("", f"### 操作说明 rev {guide['rev']} · {status}", "",
                          "- 适用：" + guide["applies"], "- 验收：" + guide["verify"]))
            if guide.get("source"):
                lines.append("- 来源：" + literal(guide["source"]))
            if guide.get("text"):
                lines.extend(("", guide["text"]))
            else:
                lines.append("- 说明正文在外部材料，原文按所载版本查阅。")
        for correction in s.get("corrections", []):
            lines.extend(("", "### 更正 · " + correction["at"], "",
                          "- 更正：" + correction["statement"], "- 依据：" + correction["basis"]))
        for r in s.get("reports", []):
            lines.extend(("", "### " + r["title"], "", *(["- 摘要：" + r["summary"]] if r.get("summary") else []),
                          *(["- 位置：" + (literal(r["location"]) if r.get("format") == FORMAT
                                       else r["location"])] if r.get("location") else []), "- 经手：" + r["who"]))
            if "markdown" in r:
                lines.extend(("", r["markdown"].replace("\r\n", "\n").replace("\r", "\n")))
        for item in s.get("attachments", []):
            lines.extend(("", "### " + literal(item["name"]) + " · " + item["type"], ""))
            for key, label in (("description", "说明"), ("location", "位置"), ("path", "子目录")):
                if key in item:
                    lines.append(f"- {label}：" + literal(item[key]))
    return ("\n".join(lines) + "\n").replace("<", "&lt;").replace("![", r"\![")


def literal(text):
    fence = "`" * (1 + max((len(run) for run in re.findall(r"`+", text)), default=0))
    return f"{fence} {text} {fence}"


def projection(row):
    if row.get("deleted"):
        return f"# {row['id']} 已移入回收站\n\n> rev {row['rev']} · {row['deleted_at']} · 在工作台恢复\n"
    return markdown(row)


def views(box, storage=None):
    base = storage or data_dir()
    return {base / row["path"]: projection(row) for row in box.records.values()}


def inspect(expected, allow_missing=False, previous=None, storage=None):
    """A handwritten file is never an input, even if its format is valid."""
    errors = []
    managed = {path.parent for path in expected}
    root = storage or data_dir()
    for name in FOLDERS:
        base = root / name
        todo = [base]
        while todo:
            path = todo.pop()
            ensure(not path.is_symlink() and path.resolve() == path,
                   "STORE_CONFLICT", f"记录目录不接受重定向：{path}")
            if root == ROOT and path == ROOT / "skills/research-box" and path.is_dir():
                # Only the bundled skill is source code beside the old K projections.
                allowed = {"templates", *SKILL_FILES}
                ensure(all(p.relative_to(path).as_posix() in allowed and p.resolve() == p
                           for p in path.rglob("*")), "STORE_CONFLICT", "官方 Skill 目录有未登记文件")
                continue
            if path.is_dir() and (path == base or path in managed):
                todo.extend(path.iterdir())
            elif path.exists() and path not in expected:
                errors.append(f"未登记文件或目录 {path.relative_to(root)}")
    for path, content in expected.items():
        if not path.exists() and allow_missing:
            continue
        if not path.is_file():
            errors.append(f"副本缺失或被改写 {path.relative_to(root)}")
            continue
        try:
            actual = read(path)
        except (OSError, UnicodeError):
            errors.append(f"副本无法读取 {path.relative_to(root)}")
            continue
        if actual != content and actual != (previous or {}).get(path):
            errors.append(f"副本缺失或被改写 {path.relative_to(root)}")
    ensure(not errors, "STORE_CONFLICT", "，".join(errors) + "。请先核对、移出冲突文件，再用 python rb.py 重建。")


def examples():
    rows = []
    base = ROOT / "examples"
    for folder in FOLDERS:
        for path in sorted((base / folder).rglob("*.md")):
            heading, _, text = read(path).partition("\n")
            _, ident, title = heading.split(" ", 2)
            parts = []
            for i, part in enumerate(re.split(r"^## ", text, flags=re.M)):
                label, _, body = part.partition("\n") if i else ("", "", part)
                key = ident + (f"/R{i}" if i and ident.startswith("E") else "")
                content, *extras = re.split(r"^### ", body, flags=re.M)
                reports = []
                for extra in extras:
                    name, summary, location, who = [line for line in extra.splitlines() if line]
                    reports.append(dict(title=name, summary=summary.removeprefix("- 摘要："),
                                        location=location.removeprefix("- 位置："), who=who.removeprefix("- 经手：")))
                if label == "操作说明" and ident.startswith("A"):
                    applies, verify, _, guide = content.strip().split("\n", 3)
                    parts[0].update(guide_rev=2, guides=[dict(rev=2, text=guide.strip(),
                                    applies=applies.removeprefix("- 适用："), verify=verify.removeprefix("- 验收："))])
                    continue
                section = dict(key=key, label=label, body=content.strip(), reports=reports)
                declarations = value(section, "使用").split(" · ")
                entries = [re.fullmatch(r"(\S+) @([EA]\d+(?:/R\d+)?)(?:（说明 rev (\d+)）)?(?: (.+))?", entry)
                           for entry in declarations]
                if all(match and match[1] in ROLES for match in entries):
                    section["inputs"] = [
                        dict(role=role, ref=ref, **({"guide_rev": int(rev)} if rev else {}),
                             **({"detail": detail} if detail else {}))
                        for role, ref, rev, detail in (match.groups() for match in entries)
                    ]
                if ident.startswith("A") and (origin := value(section, "产自")):
                    section["origin"] = origin.removeprefix("@")
                    section["body"] = section["body"].replace("\n- 产自：" + origin, "")
                parts.append(section)
            project = path.parent.name if folder == "projects" else ""
            rows.append(dict(id=ident, title=title, project=project, sections=parts,
                             path=path.relative_to(base).as_posix()))
    scope_assets(rows, {r["project"] for r in rows if r["project"]})
    return rows


def starter_records(box):
    if box.projects or box.records or (data_dir() / SAMPLES_DISMISSED).exists():
        return []
    rows = examples()
    keys = {s["key"] for row in rows for s in row["sections"]}
    for row in rows:
        for section in row["sections"]:
            for ref in LEGACY_REF.findall(section["body"]):
                require(ref in keys, f"{section['key']} 引用不存在 @{ref}")
    return rows


def public_section(section, legacy=False, reading=False):
    result = dict(section, attachments=attachments(section))
    result.pop("figures", None)
    if section.get("figures"):
        result["images"] = report_files.manifest(data_dir(), section)
    if not legacy:
        result.pop("reports", None)
    elif "reports" in result:
        result["reports"] = [{k: v for k, v in r.items() if k != "figures"} for r in section["reports"]]
    if section["key"].startswith("E"):
        result["attachments"] = [dict(a, item=i, saved=False) for i, a in enumerate(result["attachments"], 1)]
        for i, report in enumerate(section.get("reports", [])):
            entry = result["attachments"][report.get("index", i)]
            entry.update(title=report["title"], saved="markdown" in report)
            if reading and entry["saved"]:
                entry.update(markdown=report["markdown"], images=report_files.manifest(data_dir(), report))
    return result


def experiment_meta(row):
    explicit = row["sections"][0].get("occurred_at")
    known = [s["occurred_at"][:10] for s in row["sections"][1:] if s.get("occurred_at") not in (None, "", "未知")]
    inferred = explicit in (None, "", "未知")
    return dict(deleted=row.get("deleted", False), deleted_at=row.get("deleted_at"),
                occurred_at=explicit, display_date=min(known, default=None) if inferred else explicit,
                date_inferred=inferred and bool(known))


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


def public_row(row, legacy=False, reading=False):
    result = dict(row, sections=[public_section(s, legacy, reading) for s in row["sections"]])
    if row["id"][0] in "EA":
        for section in result["sections"]:
            section["markdown"] = document(row, section)
    if row["id"].startswith("E"):
        result.update(experiment_meta(row))
    return result


def read_pins():
    path = data_dir() / PIN_FILE
    ensure(not path.is_symlink() and path.resolve() == path, "STORE_CONFLICT", "置顶文件不接受重定向")
    try:
        ids = parse_json(read(path))
    except FileNotFoundError:
        return set()
    except (ValueError, RecursionError):
        ids = None
    ensure(isinstance(ids, list) and all(isinstance(key, str) and re.fullmatch(r"E[0-9]{3,}", key)
                                        for key in ids), "STORE_CONFLICT", "置顶文件格式异常，请检查 " + PIN_FILE)
    return set(ids)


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


def reader_data(box, web=False, checks=()):
    starter = starter_records(box) if web else []
    rows = starter or sorted_records(box)
    records = [public_row(r, reading=True) for r in rows if not r.get("deleted")]
    if web and not starter:
        try:
            pins = read_pins()
        except (OSError, ValueError):
            # A broken preference must not block reading or be overwritten on the next click.
            pins = set()
        for row in records:
            if row["id"].startswith("E"):
                row["pinned"] = row["id"] in pins
            if row["id"].startswith("A") and value(row["sections"][0], "类型") == "环境":
                row["check_bound"] = checks is None or row["id"] in checks
    return dict(sequence=box.sequence, checkpoint=box.checkpoint, projects=box.projects, web=web,
                records=records,
                trash=[public_row(r, reading=True) for r in rows if r.get("deleted")] if web else [],
                deleted_ids=[r["id"] for r in rows if r.get("deleted")],
                enums=dict(kinds=KINDS, roles=ROLES, states=list(NEXT)),
                starter=bool(starter), links=index(rows),
                suggestions=tool_suggestions(box), time=datetime.now().strftime("%Y-%m-%d %H:%M"))


def reader(box, web=False, checks=()):
    data = reader_data(box, web, checks)
    template = read(ROOT / "templates/reader.html").replace("@@VERSION@@", VERSION)
    parser = read(ROOT / "templates/vendor/marked.umd.js").split("//# sourceMappingURL=")[0]
    template = template.replace("/*MARKED*/", parser)
    page = template.replace("/*RECORDS*/", dump(data).replace("<", r"\u003c"))
    page = page.replace("<!-- WEB -->", '<script src="/ui.js"></script>' if web else "")
    return sealed_page(page)


def sealed_page(page):
    return page + PAGE_SEAL + checksum("", page) + " -->\n"


def inspect_page(box, allow_missing=False, allow_stale=False, storage=None):
    path = (storage or data_dir()) / "index.html"
    ensure(not path.is_symlink() and path.resolve() == path, "STORE_CONFLICT", "阅读页不接受重定向")
    if allow_missing and not path.exists():
        return
    try:
        content = read(path)
    except (OSError, UnicodeError) as exc:
        raise Rejected("STORE_CONFLICT", f"阅读页无法读取：{exc}") from None
    page, delimiter, seal = content.rpartition(PAGE_SEAL)
    ensure(delimiter and seal == checksum("", page) + " -->\n", "STORE_CONFLICT",
           "阅读页无有效生成校验。请先核对并移出该文件，再运行 python rb.py 重建。")
    marker = f"const data={{\"sequence\":{box.sequence},\"checkpoint\":\"{box.checkpoint}\","
    ensure(allow_stale or marker in page, "STORE_CONFLICT", "阅读页落后于账本。请运行 python rb.py 刷新。")


def publish(box, before, page, *, changed_only=False):
    for path, content in views(box).items():
        if before.get(path) != content or (not changed_only and not path.exists()):
            atomic(path, content)
    if page is not None:
        atomic(data_dir() / "index.html", page)


def view_status(box, receipt):
    try:
        inspect_page(box)
    except Rejected:
        return dict(receipt, view_status="stale")
    return receipt


def document_target(box, receipt, op):
    section = box.sections[receipt["id"]]
    return report_at(section, receipt["item"]) if op == "report" else section


def apply_document(box, receipt, event):
    payload = event["document"]
    document_target(box, receipt, event["request"]["op"]).update(payload)
    receipt["saved_images"] = len(payload["figures"])


def commit(channel, req, confirm=None, *, source=None):
    ensure(isinstance(req, dict), "INVALID_FIELD", "请提交一个 JSON 对象")
    request_id = short("request_id", req.get("request_id"))
    with locked():
        box, log, previous = load()
        key = (source or channel, request_id)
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
        if not source:
            inspect(before)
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
        previous_refs = set(references(old_row)) if old_row else set()
        result = dict(box.apply_current(channel, req, event["at"], tool_only=event.get("tool_only", False)),
                      ok=True, request_id=key[1])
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
        if source and "id" in result:
            row = box.records.get(result["id"].split("/")[0])
            if row:
                path = data_dir() / row["path"]
                try:
                    current = read(path) if path.is_file() and path.resolve() == path else None
                except (OSError, UnicodeError):
                    raise Rejected("STORE_CONFLICT", f"受影响的记录副本无法读取 {row['id']}") from None
                ensure(not path.is_symlink() and path.resolve() == path
                       and (not path.exists() or (current is not None and current == before.get(path))),
                       "STORE_CONFLICT", f"受影响的记录副本已改动 {row['id']}")
        page_conflict = False
        try:
            inspect_page(box, allow_missing=True, allow_stale=True)
        except Rejected:
            if not source:
                raise
            page_conflict = True
        if channel == "owner":
            ensure(confirm and confirm(), "FORBIDDEN", "库主未确认")
        op = req["op"]
        fields = req["changes"] if op == "edit" else req
        blobs = {}
        if op in ("experiment", "asset", "run", "update", "edit", "report") and (
                fields.get("save") or "images" in fields or "markdown" in fields):
            doc = document_target(box, result, op)
            if op in ("run", "report"):
                previous_text = None
            if op == "report" or "images" in fields or doc.get("figures") or "![" in fields.get("markdown", ""):
                payload, blobs = report_files.prepare(data_dir(), doc, previous_text, fields)
                event["document"] = payload
                apply_document(box, result, event)
        check_project_refs(box, result, previous_refs)
        for digest, content in blobs.items():
            path = report_files.blob_path(data_dir(), digest)
            if not path.exists():
                atomic(path, content)
            else:
                ensure(path.stat().st_size == len(content) and path.read_bytes() == content,
                       "STORE_CONFLICT", "已有同名图片损坏，请检查备份")
        event["receipt"] = result
        attach_source(box, event, result)
        record_revision(box, result, event["seq"], event)
        event["checksum"] = checksum(previous, event)
        box.checkpoint = event["checksum"]
        atomic(data_dir() / LOG, log.rstrip("\n") + ("\n" if log else "") + dump(event) + "\n")
        try:
            if source:
                publish(box, before, None if page_conflict else reader(box), changed_only=True)
            else:
                publish(box, before, reader(box))
        except (OSError, ValueError):
            return dict(result, view_status="stale")
        return dict(result, view_status="stale") if page_conflict else result


def sorted_records(box):
    by_id = sorted(box.records.values(), key=lambda r: (r["id"][0], int(r["id"][1:])))
    return sorted(by_id, key=lambda r: r.get("updated_at", ""), reverse=True)


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Rejected("INVALID_FIELD", message)


def describe(box):
    actions = {}
    for channel in ("submit", "suggest"):
        actions[channel] = {
            op: dict(required=["op", "request_id", *required.split()], optional=["actor", *optional.split()])
            for op, (required, optional) in SCHEMAS[channel].items()
        }
    for op in CREATIONS:
        actions["submit"][op]["one_of"] = ["markdown", "title"]
    for op in ("experiment", "run", "asset", "update", "edit", "report"):
        actions["submit"][op]["images"] = "新增或替换的相对图名到本机源文件绝对路径的映射。edit 使用 changes.images。"
    actions["submit"]["asset"].update(project="限已开放项目。仅有一个项目时可省略，否则必填。", locations=LOCATION_GUIDE, location="单地址简写，与 locations 二选一")
    actions["submit"]["report"]["usage"] = ("新建填 title 和 location（只登记）或 markdown。save:true 从本次本机绝对路径导入报告及相对插图。"
                                            "修订带 item 和最新 rev，只提交变化。images 将正文相对图名映射到本机绝对路径。")
    actions["submit"]["location"]["usage"] = "按完整地址追加或更新。省略状态保留历史，非默认状态须附 basis。"
    actions["submit"]["edit"]["locations"] = "完整列表，换主位置把该项移到首行。按地址保留历史，name、description 可用 null 清空。"
    return dict(version=1, history_format=FORMAT, projects=box.projects, actions=actions, edit_fields=EDIT_FIELDS,
                show="先读 id 查看 attachments。带 item 读报告，带 rev 和 image 相对图名按需读一张原图。",
                listing=dict(scope="多项目时须传 project 或指定 parent。实验、运行和资产均按项目隔离。", parameters=["project", "kind", "parent", "query", "offset", "limit", "deleted"],
                             kinds=["E", "R", "A"], parent="完整实验编号，隐含 kind=R",
                             examples=[dict(query="吞掉句首"), dict(parent="E001")]),
                examples=dict(asset=dict(op="asset", project=box.projects[0] if box.projects else "示例项目", request_id="code-01", kind="代码", markdown="# 训练代码",
                                         locations=[dict(location="team:/train", name="团队仓库"),
                                                    dict(location="node:/train", description="补丁尚未回传")]),
                              run=dict(op="run", request_id="listen-01", target="E001", rev=1,
                                       markdown="# 抽听\n\n长静音后吞掉句首，原音频待核对。"),
                              show=dict(id="E001/R1", item=1, rev=3, image="figs/curve.png")),
                markdown="show 读取 markdown，用 changes.markdown 替换全文。标题从文档提取，勿混用旧内容字段。",
                limits=dict(default=500, markdown="整条请求 128 KiB", body="按整条 MCP 请求限制 128 KiB", **LIMITS), enums=dict(kind=KINDS, role=ROLES, state=list(NEXT),
                transitions={state: sorted(targets) for state, targets in NEXT.items()},
                location_status=LOCATION_STATES, decision=DECISIONS, type=ATTACHMENT_TYPES,
                submit_attachment_types=SUBMIT_TYPES),
                inputs=dict(required=["role"], optional=["ref", "detail", "guide_rev"]))


SEARCH_LABELS = {
    "E": {"目的": "purpose", "交接": "handoff"},
    "R": {"状态": "state", "做法": "method", "结果": "result", "经手": "actor"},
    "A": {"类型": "kind", "用途": "purpose", "版本": "version"},
}


def search_fields(row, section):
    """Current visible values only. Keep field order consistent with the offline reader."""
    key = section["key"]
    kind = "R" if "/" in key else key[0]
    yield "id", key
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
    for report in section.get("reports", []):
        if "markdown" in report:
            yield "report.markdown", report["markdown"]
    for entry in attachments(section):
        for name in ("name", "description", "location", "path"):
            yield "attachments." + name, entry.get(name, "")


def excerpt(text, start=0, length=0):
    if len(text) <= 120:
        return text
    left = min(max(0, start - max(0, (118 - length) // 2)), len(text) - 118)
    return ("…" if left else "") + text[left:left + 118] + ("…" if left + 118 < len(text) else "")


def first_match(row, section, query):
    for name, text in search_fields(row, section):
        if not text:
            continue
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
            return dict(field=name, snippet=excerpt(text, start, len(query)))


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
        item.update(experiment_meta(row), run_count=len(row["sections"]) - 1)
    elif kind == "R":
        item.update(experiment=row["id"], state=value(section, "状态"),
                    occurred_at=section.get("occurred_at"), deleted=row.get("deleted", False),
                    deleted_at=row.get("deleted_at"))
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
    q = args.query.strip().removeprefix("@").casefold()
    rows = []
    for row in box.records.values():
        if row["id"][0] not in ("E", "A") or (parent and row["id"] != parent):
            continue
        if bool(row.get("deleted")) != getattr(args, "deleted", False):
            continue
        if row["project"] != project:
            continue
        for section in row["sections"]:
            key = section["key"]
            current = "R" if "/" in key else key[0]
            aggregate = q and kind == "E" and current == "R"
            if kind and kind != current and not aggregate:
                continue
            if current == "R" and not q and kind != "R":
                continue
            match = first_match(row, section, q) if q else None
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


def at_revision(box, args):
    key = args.id.split("/")[0]
    ensure(args.id in box.sections, "UNKNOWN_REF", "找不到正式编号 " + args.id, ref=args.id)
    if args.rev is not None:
        seq = box.revisions.get((key, args.rev))
        ensure(seq is not None, "UNKNOWN_REF", f"{key} 没有 rev {args.rev}", ref=args.id)
        box, _, _ = load(until=seq)
        ensure(args.id in box.sections, "UNKNOWN_REF", f"rev {args.rev} 时尚无 {args.id}", ref=args.id)
    if getattr(args, "project", None) is not None:
        ensure(args.project == box.records[key]["project"], "UNKNOWN_REF", "当前项目中没有该记录")
    return box


def read_document(box, args):
    box = at_revision(box, args)
    section = box.sections[args.id]
    row = box.records[args.id.split("/")[0]]
    details = dict(id=args.id, rev=row["rev"], project=row["project"])
    if getattr(args, "item", None):
        entry = report_at(section, args.item)
        details.update(item=args.item, title=entry["title"], saved="markdown" in entry,
                       summary=entry.get("summary", ""))
        if entry.get("location"):
            details["location"] = entry["location"]
    else:
        entry = section
    if getattr(args, "image", None) is not None:
        ensure(args.rev is not None, "INVALID_FIELD", "请先 show 取得正文修订号，再带 rev 读图")
        image = next((i for i in entry.get("figures", []) if i["path"] == args.image), None)
        ensure(image is not None, "UNKNOWN_REF", "该修订没有保存图片 " + args.image, field="image")
        content = report_files.stored(data_dir(), image)
        details.update({k: image[k] for k in ("path", "alt", "caption", "mime")})
        return details, content
    if entry is section or "markdown" in entry:
        details.update(markdown=document(row, entry), images=report_files.manifest(data_dir(), entry))
    return details


def show(box, args, *, legacy=True):
    if getattr(args, "item", None):
        return dump(read_document(box, args))
    box = at_revision(box, args)
    key = args.id.split("/")[0]
    row = box.records[key]
    focus = args.id if args.id != key else None
    if args.markdown:
        return markdown(row, focus)
    links = index(box.records.values())
    if focus:
        record = dict(public_section(box.sections[focus], legacy), id=focus, experiment=key,
                      project=row["project"], rev=row["rev"], deleted=row.get("deleted", False),
                      deleted_at=row.get("deleted_at"), title=box.sections[focus]["label"].partition(" ")[2],
                      history=[h for h in row.get("history", []) if h["target"] == focus])
        record["markdown"] = document(row, box.sections[focus])
        record["asset_guides"] = [
            dict(ref=item["ref"], selected=item["guide_rev"], current=box.sections[item["ref"]].get("guide_rev"),
                 guide=next(g for g in box.sections[item["ref"]]["guides"] if g["rev"] == item["guide_rev"]))
            for item in record.get("inputs", []) if "guide_rev" in item and box.records[item["ref"]]["project"] == row["project"]
        ]
        return dump(dict(record, relations=links[focus]))
    record = dict(public_row(row, legacy), relations=links[key])
    if key[0] in "EA":
        record["markdown"] = record["sections"][0]["markdown"]
        record["images"] = record["sections"][0].get("images", [])
    record["attachments"] = record["sections"][0].pop("attachments")
    if key.startswith("E"):
        record["run_relations"] = {s["key"]: links[s["key"]] for s in row["sections"][1:]}
    return dump(record)


def inbox(box, args):
    q = args.query.casefold()
    return [item for item in reversed(tool_suggestions(box))
            if (not args.id or args.id == item["id"])
            and (not q or q in dump(item).casefold())
            and (item["decision"] == args.status if args.status and args.status != "全部"
                 else bool(args.id or q or args.status) or item["decision"] in {"待审", "暂缓"})]


def migrate():
    """Verify the old library before publishing a fresh copy. Leave the originals intact."""
    dest = data_dir()
    with locked(ROOT), locked(dest):
        ensure((ROOT / LOG).is_file() and not (ROOT / LOG).is_symlink(),
               "STORE_CONFLICT", "没有可迁移的旧账本")
        ensure(not any(p.name != ".rb.lock" for p in dest.iterdir()),
               "STORE_CONFLICT", "目标目录非空，未合并或覆盖任何记录")
        box, _, _ = load(storage=ROOT)
        inspect(views(box, ROOT), allow_missing=True, storage=ROOT)
        inspect_page(box, allow_missing=True, allow_stale=True, storage=ROOT)
        with tempfile.TemporaryDirectory(dir=dest) as folder:
            stage = Path(folder)
            shutil.copyfile(ROOT / LOG, stage / LOG)
            if (ROOT / SAMPLES_DISMISSED).exists():
                atomic(stage / SAMPLES_DISMISSED, "dismissed\n")
            for path, content in views(box, stage).items():
                atomic(path, content)
            atomic(stage / "index.html", reader(box))
            copied, _, _ = load(storage=stage)
            ensure(copied.checkpoint == box.checkpoint, "STORE_CONFLICT", "迁移时账本已变化")
            inspect(views(copied, stage), storage=stage)
            inspect_page(copied, storage=stage)
            atomic(stage / ".legacy-checksum", hashlib.sha256((stage / LOG).read_bytes()).hexdigest())
            for path in sorted(stage.iterdir(), key=lambda p: p.name == LOG):
                path.rename(dest / path.name)
    return box.sequence


def main():
    parser = Parser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd")
    sub.add_parser("migrate", help="校验并复制仓库根目录的旧库，保留原件")
    for name, help_text in [("submit", "标准输入 JSON，提交事实"), ("suggest", "标准输入 JSON，提交工具改进建议"),
                            ("describe", "动作、字段、枚举和项目"),
                            ("check", "只核对账本和正式文件")]:
        sub.add_parser(name, help=help_text)
    listing = sub.add_parser("list", help="按项目、类别和关键词查正式记录")
    listing.add_argument("--project")
    listing.add_argument("--deleted", action="store_true", help="只查实验回收站")
    listing.add_argument("--kind", choices=["E", "A"])
    listing.add_argument("--query", "--keyword", default="")
    listing.add_argument("--offset", type=int, default=0)
    listing.add_argument("--limit", type=int, default=50)
    detail = sub.add_parser("show", help="从账本读取 E、R、A 或历史 K")
    detail.add_argument("id")
    detail.add_argument("--rev", type=int)
    detail.add_argument("--project")
    detail.add_argument("--markdown", action="store_true")
    ideas = sub.add_parser("inbox", help="按编号、关键词或状态检索工具改进建议")
    ideas.add_argument("id", nargs="?")
    ideas.add_argument("--query", "--keyword", default="")
    ideas.add_argument("--status", choices=["全部", "待审", *DECISIONS])
    sub.add_parser("new", help="旧写入口，已停用").add_argument("old", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    if args.cmd == "migrate":
        print(f"迁移完成 · {migrate()} 条操作，旧库保留")
        return
    if args.cmd == "new":
        raise Rejected("FORBIDDEN", "new 已停用。请先运行 python rb.py describe，再经 submit 登记")
    if args.cmd in ("submit", "suggest"):
        req = request()
        if args.cmd == "suggest":
            req.setdefault("op", "suggest")
        print(dump(commit(args.cmd, req)))
        return
    access = locked() if args.cmd in (None, "check") or getattr(args, "rev", None) is not None else nullcontext()
    with access:
        box, _, _ = load()
        if args.cmd == "describe":
            print(dump(describe(box)))
        elif args.cmd == "list":
            print(dump(list_records(box, args)))
        elif args.cmd == "show":
            print(show(box, args))
        elif args.cmd == "inbox":
            print(dump(inbox(box, args)))
        else:
            before = views(box)
            recover = args.cmd is None
            previous = {data_dir() / box.records[key]["path"]: content for key, content in box.previous_views.items()}
            inspect(before, allow_missing=recover, previous=previous if recover else None)
            inspect_page(box, allow_missing=recover, allow_stale=recover)
            if args.cmd is None:
                actual = {path: read(path) for path in before if path.is_file()}
                publish(box, actual, reader(box))
            print(f"检查通过 · 正式 {len(box.records)} 条 · 工具改进建议 {len(tool_suggestions(box))} 条")


def cli(fn):
    for stream in (sys.stdout, sys.stderr):
        if not stream.isatty():
            stream.reconfigure(encoding="utf-8")
    try:
        fn()
    except (OSError, ValueError) as exc:
        if isinstance(exc, Rejected):
            error = exc.error
        else:
            error = dict(code="STORE_CONFLICT" if isinstance(exc, OSError) else "INVALID_FIELD", message=str(exc))
        print(dump(dict(ok=False, error=error)))
        sys.exit(1)


if __name__ == "__main__":
    cli(main)
