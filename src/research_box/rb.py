"""Maintenance CLI and compatibility exports."""
from contextlib import nullcontext
from datetime import datetime
from pathlib import Path
import argparse
import hashlib
import json
import re
import shutil
import sys
import tempfile

from . import VERSION, autocheck, report_files, settings
from .admission import KINDS, REF as LEGACY_REF, NEXT, WRITABLE_STATES, require
from .catalogue import Box, attachments, is_tool_suggestion, numbered_reports, report_at, value
from .history import (
    apply_document, at_revision, attach_source, document_target, load, record_revision, scope_assets
)
from .projections import (
    PAGE_SEAL, inspect, inspect_page, literal, markdown, projection, publish, sealed_page,
    view_status, views
)
from .relations import index, references
from .retrieval import experiment_meta, list_records
from .settings import ROOT
from .storage import (
    FOLDERS, FORMAT, LOG, PIN_FILE, SAMPLES_DISMISSED, SKILL_FILES, atomic, check_legacy, checksum,
    data_dir, dump, locked, read, repository_checksum
)
from .validation import (
    ATTACHMENT_TYPES, CREATIONS, DECISIONS, EDIT_FIELDS, LIMITS, LOCATION_GUIDE, LOCATION_STATES,
    ROLES, Rejected, SCHEMAS, SKILL_ACTIONS, SUBMIT_TYPES, check_location, ensure, parse_json, short
)


def request():
    req = parse_json(sys.stdin.buffer.read().decode("utf-8-sig"))
    require(isinstance(req, dict), "需要一个 JSON 对象")
    return req


def check_project_refs(box, result, previous):
    row = box.records.get(result.get("id", "").split("/")[0])
    if row:
        for _, ref, _ in set(references(row)) - previous:
            other = box.records.get(ref.split("/")[0])
            if other and other["id"][0] in "EA":
                ensure(other["project"] == row["project"], "INVALID_FIELD",
                       f"不能跨项目引用 @{ref}，请在当前项目登记或选择记录", ref=ref)


def tool_suggestions(box):
    return [item for item in box.suggestions.values() if is_tool_suggestion(item)]


def examples():
    rows = []
    base = settings.ROOT / "examples"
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
    revisions = result.pop("_input_revs", {})
    if revisions:
        result["inputs"] = [dict(item, ref_rev=revisions[item["ref"]]) if item.get("ref") in revisions
                            else dict(item) for item in section["inputs"]]
    result.pop("figures", None)
    if section.get("figures"):
        result["images"] = report_files.manifest(data_dir(), section)
        result["files"] = report_files.manifest(data_dir(), section, files=True, web=settings.ROOT / "src/web")
    if not legacy:
        result.pop("reports", None)
    elif "reports" in result:
        result["reports"] = [{k: v for k, v in r.items() if k != "figures"} for r in section["reports"]]
    if section["key"].startswith("E"):
        result["attachments"] = [dict(a, item=i, saved=False) for i, a in enumerate(result["attachments"], 1)]
        for number, report in numbered_reports(section):
            entry = result["attachments"][number - 1]
            entry.update(title=report["title"], saved="markdown" in report)
            if reading and entry["saved"]:
                entry.update(markdown=report["markdown"], images=report_files.manifest(data_dir(), report),
                             files=report_files.manifest(data_dir(), report, files=True, web=settings.ROOT / "src/web"))
    return result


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
                enums=dict(kinds=KINDS, roles=ROLES, states=WRITABLE_STATES),
                starter=bool(starter), moved={} if starter else box.moved, links=index(rows, moved=box.moved),
                suggestions=tool_suggestions(box), time=datetime.now().strftime("%Y-%m-%d %H:%M"))


def reader(box, web=False, checks=()):
    data = reader_data(box, web, checks)
    template = read(settings.ROOT / "src/web/reader.html").replace("@@VERSION@@", VERSION)
    template = template.replace("/*STYLE*/", read(settings.ROOT / "src/web/reader.css"))
    template = template.replace("/*MARKDOWN*/", read(settings.ROOT / "src/web/markdown.js"))
    parser = read(settings.ROOT / "src/web/vendor/marked.umd.js").split("//# sourceMappingURL=")[0]
    template = template.replace("/*MARKED*/", parser)
    page = template.replace("/*RECORDS*/", dump(data).replace("<", r"\u003c"))
    page = page.replace("<!-- WEB -->", '<script src="/ui.js"></script>' if web else "")
    return sealed_page(page)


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
    req = dict(req)
    skip = False
    if "skip_autocheck" in req:
        skip = req.pop("skip_autocheck")
        ensure(type(skip) is bool and (channel == "submit" or source == "web.owner"),
               "INVALID_FIELD", "skip_autocheck 仅接受写入入口的布尔值")
    key = (source or channel, short("request_id", req.get("request_id")))
    reviewed = None
    while True:
        with locked():
            outcome = _commit_locked(channel, req, confirm, source, key, skip, reviewed)
        if not isinstance(outcome, autocheck.Review):
            return outcome
        reviewed = outcome
        reviewed.run()


def _prepare_files(box, result, event, previous_text):
    req = event["request"]
    op = req["op"]
    fields = req["changes"] if op == "edit" else req
    blobs = {}
    if op in ("experiment", "asset", "run", "update", "edit", "report") and (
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
                   "STORE_CONFLICT", "已有同名图片损坏，请检查备份")
    return blobs


def _commit_locked(channel, req, confirm, source, key, skip, reviewed):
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
    # Admission only. Historical runs and retries keep their original receipts.
    section = box.sections.get(target, {})
    prior = autocheck.snapshot(section) if req.get("op") in ("edit", "handoff", "update") else {}
    converting = check_run_state(req, section)
    keep_env = "/" in target and has_environment(box, section)
    was_env = target.startswith("A") and section and value(section, "类型") == "环境"
    previous_refs = set(references(old_row)) if old_row else set()
    result = dict(box.apply_current(channel, req, event["at"], tool_only=event.get("tool_only", False)),
                  ok=True, request_id=key[1])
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
                   and (not path.exists() or (current is not None and current == before.get(path))),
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
    if op not in ("project", "suggest", "decide"):
        record = box.records[result["id"].split("/")[0]]
        decision = autocheck.admit(data_dir(), atomic, key, req, record["project"],
                                   box.sections[result["id"]], prior, event.get("document"), skip, reviewed, box.records)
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
    for action in actions["submit"].values():
        action["optional"].append("skip_autocheck")
    for op in CREATIONS:
        actions["submit"][op]["one_of"] = ["markdown", "title"]
    for op in ("experiment", "run", "asset", "update", "edit", "report"):
        actions["submit"][op]["files"] = "可视化随文文件，见 describe.plugins，格式为 图名.插件名.json，键为相对名，值为本机绝对路径。edit 使用 changes.files。"
        actions["submit"][op]["images"] = "新增或替换的相对图名到本机源文件绝对路径的映射。edit 使用 changes.images。"
    run = actions["submit"]["run"]
    run["required"].append("inputs")
    run["optional"].remove("inputs")
    run["usage"] = "实际启动或尝试后才登记，计划写 E。历史待执行转实必须显式提交完整实际 inputs。inputs 至少一项 role 为环境，ref 指向本项目环境资产。其他输入可选。"
    actions["submit"]["asset"].update(project="限已开放项目。仅有一个项目时可省略，否则必填。", locations=LOCATION_GUIDE, location="单地址简写，与 locations 二选一")
    actions["submit"]["report"]["usage"] = ("新建填 title 和 location（只登记）或 markdown。save:true 从本次本机绝对路径导入报告及相对插图。"
                                            "修订带 item 和最新 rev，只提交变化。images 将正文相对图名映射到本机绝对路径。")
    actions["submit"]["location"]["usage"] = "按完整地址追加或更新。省略状态保留历史，非默认状态须附 basis。"
    actions["submit"]["edit"]["parent"] = ("移动 R 到同项目另一 E，changes 同传 parent 和目标 parent_rev，顶层 rev 用当前 E 的版本。"
                                           "按回执 id 继续。show 的 moves 保留历史，撤销时用最新双版本移回原 E。")
    actions["submit"]["edit"]["locations"] = "完整列表，换主位置把该项移到首行。按地址保留历史，name、description 可用 null 清空。"
    return dict(version=1, autocheck=autocheck.describe(data_dir()), history_format=FORMAT, projects=box.projects, actions=actions, edit_fields=EDIT_FIELDS,
                plugins={name: module.INFO for name, module in report_files.installed(settings.ROOT / "src/web").items()}, questions='受托时用 inbox(kind="question", project="项目名")，按原 rev 核对。',
                show="先读 id 查看 attachments。带 item 读报告，带 rev 和 image 相对图名按需读一张原图。",
                listing=dict(scope="多项目时须传 project 或指定 parent。实验、运行和资产均按项目隔离。", parameters=["project", "kind", "parent", "input", "query", "offset", "limit", "deleted"],
                             input="按单个 A 或完整 R 编号筛实际输入，隐含 R。命中后用 match.show 原样读取。",
                             kinds=["E", "R", "A"], parent="完整实验编号，隐含 kind=R",
                             examples=[dict(query="吞掉句首"), dict(parent="E001")]),
                examples=dict(asset=dict(op="asset", project=box.projects[0] if box.projects else "示例项目", request_id="code-01", kind="代码", markdown="# 训练代码",
                                         locations=[dict(location="team:/train", name="团队仓库"),
                                                    dict(location="node:/train", description="补丁尚未回传")]),
                              run=dict(op="run", request_id="listen-01", target="E001", rev=1,
                                       inputs=[dict(role="环境", ref="A001")], markdown="# 抽听\n\n长静音后吞掉句首，原音频待核对。"),
                              show=dict(id="E001/R1", item=1, rev=3, image="figs/curve.png")),
                markdown="show 读取 markdown，用 changes.markdown 替换全文。标题从文档提取，勿混用旧内容字段。",
                limits=dict(default=500, markdown="一般请求 128 KiB，report 的 markdown 另限 UTF-8 1 MiB", body="按整条 MCP 请求限制 128 KiB", **LIMITS), enums=dict(kind=KINDS, role=ROLES, state=WRITABLE_STATES,
                transitions={state: sorted(targets) for state, targets in NEXT.items()},
                location_status=LOCATION_STATES, decision=DECISIONS, type=ATTACHMENT_TYPES,
                submit_attachment_types=SUBMIT_TYPES),
                inputs=dict(ref_rev="只读，登记时资产修订。现场版本写 detail，替换输入时移除 ref_rev。", required=["role"], optional=["ref", "detail", "guide_rev"]))


def read_document(box, args, *, raw=False, include_attachment=False):
    box = at_revision(box, args)
    section = box.sections[args.id]
    row = box.records[args.id.split("/")[0]]
    details = dict(id=args.id, rev=row["rev"], project=row["project"])
    if getattr(args, "item", None):
        if include_attachment and not any(i == args.item for i, _ in numbered_reports(section)):
            items = attachments(section)
            ensure(1 <= args.item <= len(items), "UNKNOWN_REF", "此修订没有该附件")
            return dict(details, item=args.item, attachment=items[args.item - 1])
        entry = report_at(section, args.item)
        details.update(item=args.item, title=entry["title"], saved="markdown" in entry,
                       summary=entry.get("summary", ""))
        if entry.get("location"):
            details["location"] = entry["location"]
    else:
        entry = section
    if getattr(args, "file", None) is not None:
        ensure(not hasattr(args, "image"), "INVALID_FIELD", "image 与 file 互斥")
        file = next((e for e in entry.get("figures", []) if e.get("type") and e["path"] == args.file), None)
        ensure(file, "UNKNOWN_REF", "本修订未保存该数据文件", field="file")
        content = report_files.stored(data_dir(), file)
        if raw:
            return content
        plugin = report_files.plugin_for(args.file)
        points = plugin.parse(content, args.file)
        details.pop("location", None)
        return dict(details, path=args.file, type=file["type"], plugin=report_files.plugin_name(args.file),
                    **plugin.page(points, getattr(args, "offset", 0), getattr(args, "limit", 200)))
    if getattr(args, "image", None) is not None:
        ensure(args.rev is not None, "INVALID_FIELD", "请先 show 取得正文修订号，再带 rev 读图")
        image = next((i for i in entry.get("figures", []) if "mime" in i and i["path"] == args.image), None)
        ensure(image is not None, "UNKNOWN_REF", "该修订没有保存图片 " + args.image, field="image")
        content = report_files.stored(data_dir(), image)
        details.update({k: image[k] for k in ("path", "alt", "caption", "mime")})
        return details, content
    if entry is section or "markdown" in entry:
        details.update(markdown=document(row, entry), images=report_files.manifest(data_dir(), entry),
                       files=report_files.manifest(data_dir(), entry, files=True, web=settings.ROOT / "src/web"))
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
    links = index(box.records.values(), moved=box.moved)
    if focus:
        ids = {focus, *(m["previous_id"] for m in box.sections[focus].get("moves", []))}
        histories = [entry for ident in ids for entry in box.records[ident.split("/")[0]].get("history", [])
                     if entry["target"] == ident and "moved_to" not in entry]
        histories.sort(key=lambda h: box.revisions[h["target"].split("/")[0], h["rev"]])
        record = dict(public_section(box.sections[focus], legacy), id=focus, experiment=key,
                      project=row["project"], rev=row["rev"], deleted=row.get("deleted", False),
                      deleted_at=row.get("deleted_at"), title=box.sections[focus]["label"].partition(" ")[2],
                      history=histories)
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
        record["files"] = record["sections"][0].get("files", [])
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


def migrate_data():
    """Copy the entire repository library, including local preferences and binary files."""
    source = settings.ROOT / "data"
    dest = settings.current(settings.ROOT).data
    ensure(not source.is_symlink() and source.resolve() == source and source.is_dir() and any(source.iterdir()),
           "STORE_CONFLICT", "没有可迁移的本机 data/ 目录")
    ensure(not dest.exists() and not dest.is_symlink(), "STORE_CONFLICT", "目标目录已存在，不合并或覆盖，请核对 python rb.py paths")

    def check_entries(folder, names):
        skipped = {".rb.lock"} if Path(folder) == source else set()
        for name in set(names) - skipped:
            path = Path(folder) / name
            ensure(not path.is_symlink() and path.resolve() == path and (path.is_file() or path.is_dir()),
                   "STORE_CONFLICT", "旧库含重定向或特殊文件，请先核对")
        return skipped

    with locked(source):
        dest.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
            stage = Path(tmp) / "data"
            shutil.copytree(source, stage, ignore=check_entries, copy_function=shutil.copyfile)
            box, _, _ = load(storage=stage)
            inspect(views(box, stage), allow_missing=True, storage=stage)
            inspect_page(box, allow_missing=True, allow_stale=True, storage=stage)
            if not (stage / LOG).exists():
                atomic(stage / LOG, "")
            if (settings.ROOT / LOG).exists():
                check_legacy(stage)
            atomic(stage / ".migrated-from-repo", repository_checksum(source))
            ensure(not dest.exists(), "STORE_CONFLICT", "目标目录已存在，未覆盖")
            stage.rename(dest)
    return box.sequence


def migrate():
    """Verify the old library before publishing a fresh copy. Leave the originals intact."""
    dest = data_dir()
    with locked(settings.ROOT), locked(dest):
        ensure((settings.ROOT / LOG).is_file() and not (settings.ROOT / LOG).is_symlink(),
               "STORE_CONFLICT", "没有可迁移的旧账本")
        ensure(not any(p.name != ".rb.lock" for p in dest.iterdir()),
               "STORE_CONFLICT", "目标目录非空，未合并或覆盖任何记录")
        box, _, _ = load(storage=settings.ROOT)
        inspect(views(box, settings.ROOT), allow_missing=True, storage=settings.ROOT)
        inspect_page(box, allow_missing=True, allow_stale=True, storage=settings.ROOT)
        with tempfile.TemporaryDirectory(dir=dest) as folder:
            stage = Path(folder)
            shutil.copyfile(settings.ROOT / LOG, stage / LOG)
            if (settings.ROOT / SAMPLES_DISMISSED).exists():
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
    sub.add_parser("paths", help="显示配置文件、数据目录和端口")
    sub.add_parser("migrate-data", help="将仓库 data/ 校验后复制到新的数据目录，保留原件")
    sub.add_parser("migrate", help="校验并复制仓库根目录的旧库，保留原件")
    for name, help_text in [("submit", "标准输入 JSON，提交事实"), ("suggest", "标准输入 JSON，提交工具改进建议"),
                            ("describe", "动作、字段、枚举和项目"),
                            ("check", "只核对账本和正式文件")]:
        sub.add_parser(name, help=help_text)
    listing = sub.add_parser("list", help="按项目、类别和关键词查正式记录")
    listing.add_argument("--project")
    listing.add_argument("--deleted", action="store_true", help="只查实验回收站")
    listing.add_argument("--kind", choices=["E", "R", "A"])
    listing.add_argument("--input", help="实际输入的 A 或完整 R 编号")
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
    if args.cmd == "paths":
        config = settings.current(settings.ROOT)
        print(dump(dict(config=str(config.file), data_dir=str(config.data), port=config.port)))
        return
    if args.cmd == "migrate-data":
        print(f"迁移完成 · {migrate_data()} 条操作，仓库 data/ 保留。请运行 python rb.py check")
        return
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
        print(dump(exc.response if isinstance(exc, autocheck.Blocked) else dict(ok=False, error=error)))
        sys.exit(1)


if __name__ == "__main__":
    cli(main)
