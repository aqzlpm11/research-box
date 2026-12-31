"""Public records, reports and standalone reader assembly."""
import base64
from functools import partial
from datetime import datetime
import re

from . import VERSION, audio, reading, report_files, settings
from .admission import KINDS, REF as LEGACY_REF, WRITABLE_STATES, require
from .catalogue import attachments, deletion, document, is_tool_suggestion, numbered_reports, registered_inputs, report_at, value
from .history import at_revision, scope_assets
from .projections import markdown, sealed_page
from .relations import index
from .retrieval import experiment_meta, start_key
from .storage import FAVORITE_FILE, FOLDERS, PIN_FILE, SAMPLES_DISMISSED, data_dir, dump, read
from .validation import ROLES, Rejected, ensure, parse_json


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


def public_attachment(entry, number, *, check=True):
    if entry["type"] == "skill":
        return dict(entry)
    result = dict(entry, item=number, saved="file" in entry)
    if result["saved"]:
        file = entry["file"]
        available = True
        mime = file["mime"]
        if check:
            try:
                if mime in audio.MIME.values():
                    path = report_files.blob_path(data_dir(), file["digest"])
                    available = path.is_file() and path.stat().st_size == file["size"]
                else:
                    mime = attachment_mime(entry, report_files.stored(data_dir(), file))
            except (OSError, Rejected):
                available = False
        result["file"] = dict(name=file["name"], mime=mime, size=file["size"], available=available)
    return result


def read_attachment(section, args, details, metadata, download, snapshot):
    items = attachments(section)
    ensure(1 <= args.item <= len(items), "UNKNOWN_REF", "此修订没有该附件")
    entry = items[args.item - 1]
    ensure(not vars(args).keys() & {"image", "file", "limit"}, "INVALID_FIELD", "普通附件不支持随文取图或图表参数")
    if metadata:
        return dict(details, item=args.item, attachment=public_attachment(entry, args.item))
    details.update(public_attachment(entry, args.item, check=False))
    if "file" not in entry:
        ensure(not download and not vars(args).keys() & {"offset", "raw"}, "INVALID_FIELD", "此附件仅登记位置")
        return details
    ensure(args.rev is not None, "INVALID_FIELD", "请先 show 查询附件清单，再带 rev 和 item 读取原件")
    file = entry["file"]
    data = report_files.stored(data_dir(), file, snapshot if getattr(args, 'raw', False) else None)
    if download:
        return details["file"], data
    mime = attachment_mime(entry, data)
    details["file"]["mime"] = mime
    if mime in audio.MIME.values():
        return read_audio(args, details, data, mime)
    if getattr(args, "raw", False):
        return page(details, args, data)
    if mime in report_files.FORMATS.values():
        ensure(not hasattr(args, "offset"), "INVALID_FIELD", "读取图片不支持 offset，按字节读取请加 raw=true")
        return dict(details, mime=mime), data
    try:
        source = data.decode("utf-8")
    except UnicodeDecodeError:
        source = None
    if data.startswith(b"%PDF-") or source is None or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]", source):
        ensure(not hasattr(args, "offset"), "INVALID_FIELD", "二进制附件分块请加 raw=true")
        return dict(details, next=f'取原件用 show(id="{args.id}",rev={args.rev},item={args.item},raw=true,offset=0)')
    return page(details, args, source)


def attachment_mime(entry, data):
    file = entry["file"]
    if entry["type"] == "other" and file["mime"] == "application/octet-stream":
        return audio.identify(file["name"], data) or file["mime"]
    return file["mime"]


def read_audio(args, details, data, mime):
    ensure(args.rev is not None and not hasattr(args, "limit"), "INVALID_FIELD", "请带 rev 读取音频，不支持 limit")
    details.update(mime=mime, size=len(data))
    if getattr(args, "raw", False):
        return page(details, args, data)
    ensure(not hasattr(args, "offset"), "INVALID_FIELD", "分块请加 raw=true")
    return dict(details, next="不支持音频时保持原参数，加 raw=true,offset=0，按 next_offset 续取字节"), data


def page(details, args, source):
    offset = getattr(args, "offset", 0)
    raw = isinstance(source, bytes)
    size = 24 * 1024 if raw else 4096
    ensure(offset <= len(source), "INVALID_FIELD", "offset 超过附件末尾")
    chunk = source[offset:offset+size]
    end = offset + len(chunk)
    details.update(offset=offset, next_offset=end, total=len(source), has_more=end < len(source))
    if raw:
        details["base64"] = base64.b64encode(chunk).decode("ascii")
    else:
        details["text"] = chunk
    return details


def public_section(section, legacy=False, reading=False, manifest=None, include_archived=True):
    if manifest is None and (reading or section.get("figures")):
        manifest = partial(report_files.manifest, data_dir(), web=settings.ROOT / "src/web")
    full = list(enumerate(attachments(section), 1))
    shown = full if include_archived else [(i, a) for i, a in full if not a.get("archived")]
    entries = {i: public_attachment(a, i) for i, a in shown}
    if reading:
        for number, entry in entries.items():
            entry["item"] = number  # Web navigation also needs a slot for owner-managed Skills.
    result = dict(section, attachments=list(entries.values()))
    archived_count = sum(bool(a.get("archived")) for _, a in full)
    if archived_count:
        result["archived_count"] = archived_count
    if reading and "/" in section["key"]:
        result["start"] = start_key(section.get("occurred_at"))
    if result.pop("_input_revs", {}):
        result["inputs"] = registered_inputs(section)
    result.pop("figures", None)
    if section.get("figures"):
        result["images"] = manifest(section)
        result["files"] = manifest(section, files=True)
    if not legacy:
        result.pop("reports", None)
    elif "reports" in result:
        result["reports"] = [{k: v for k, v in r.items() if k != "figures"} for r in section["reports"]
                             if include_archived or not r.get("archived")]
    if section["key"].startswith("E"):
        for number, report in numbered_reports(section):
            entry = entries.get(number)
            if entry is None:
                continue
            entry.update(title=report["title"], saved="markdown" in report)
            if reading and entry["saved"]:
                entry.update(markdown=report["markdown"], images=manifest(report),
                             files=manifest(report, files=True))
    return result


def public_row(row, legacy=False, reading=False, manifest=None, include_archived=True):
    result = dict(row, sections=[public_section(s, legacy, reading, manifest, include_archived)
                                 for s in row["sections"] if not s.get("deleted")])
    if row["id"][0] in "EA":
        for section in result["sections"]:
            section["markdown"] = document(row, section)
    if row["id"].startswith("E"):
        result.update(experiment_meta(row))
        if reading:
            result["start"] = start_key(result["display_date"])
    elif row["id"].startswith("A"):
        result.setdefault("deleted", False)
        result.setdefault("deleted_at", None)
    return result


def read_pins():
    return read_experiment_ids(PIN_FILE)


def read_experiment_ids(filename):
    path = data_dir() / filename
    ensure(not path.is_symlink() and path.resolve() == path, "STORE_CONFLICT", "实验偏好文件不接受重定向")
    try:
        ids = parse_json(read(path))
    except FileNotFoundError:
        return set()
    except (ValueError, RecursionError):
        ids = None
    ensure(isinstance(ids, list) and all(isinstance(key, str) and re.fullmatch(r"E[0-9]{3,}", key)
                                        for key in ids), "STORE_CONFLICT", "实验偏好文件格式异常，请检查 " + filename)
    return set(ids)


def reader_data(box, web=False, checks=()):
    starter = starter_records(box) if web else []
    rows = starter or sorted_records(box)
    storage = data_dir()
    web_root = settings.ROOT / "src/web"
    plugins = report_files.installed(web_root)
    manifest = partial(report_files.manifest, storage, web=web_root,
                       sizes=report_files.file_sizes(storage), plugins=plugins)
    records = [public_row(r, reading=True, manifest=manifest) for r in rows if not r.get("deleted")]
    if web and not starter:
        try:
            marks = reading.preferences(box)
        except Rejected:
            marks = None
        preferences = {}
        for name, filename in (("pinned", PIN_FILE), ("favorite", FAVORITE_FILE)):
            try:
                preferences[name] = read_experiment_ids(filename)
            except (OSError, ValueError):
                # Keep unrelated preferences available. Writes always revalidate.
                preferences[name] = set()
        for row in records:
            if row["id"].startswith("E"):
                for name, ids in preferences.items():
                    row[name] = row["id"] in ids
                if marks is None:
                    row["read_error"] = reading.ERROR
                else:
                    row["read_rev"] = marks.get(row["id"])
            if row["id"].startswith("A") and value(row["sections"][0], "类型") == "环境":
                row["check_bound"] = checks is None or row["id"] in checks
    trash = []
    deleted_ids = []
    for row in rows:
        if row.get("deleted"):
            deleted_ids.append(row["id"])
            if web:
                trash.append(public_row(row, reading=True, manifest=manifest))
        elif row["id"].startswith("E"):
            for s in row["sections"][1:]:
                if s.get("deleted"):
                    deleted_ids.append(s["key"])
                    if web:
                        run = public_section(s, reading=True, manifest=manifest)
                        run["markdown"] = document(row, s)
                        trash.append(dict(id=s["key"], start=run["start"], title=row["title"], project=row["project"],
                                          rev=row["rev"], sections=[run], updated_at=s["updated_at"],
                                          deleted=True, deleted_at=s["deleted_at"]))
    links = getattr(box, "snapshot_links", None)
    if links is None:
        links = index(rows, moved=box.moved)
        if not starter and rows and hasattr(box, "snapshot_log"):
            box.snapshot_links = links
    return dict(sequence=box.sequence, checkpoint=box.checkpoint, projects=box.projects, web=web,
                records=records,
                plugins={name: handler.anchor_kind for name, handler in plugins.items()} if web else {},
                trash=trash, deleted_ids=deleted_ids,
                enums=dict(kinds=KINDS, roles=ROLES, states=WRITABLE_STATES),
                starter=bool(starter), moved={} if starter else box.moved, links=links,
                suggestions=tool_suggestions(box), time=datetime.now().strftime("%Y-%m-%d %H:%M"))


def reader(box, web=False, checks=()):
    data = reader_data(box, web, checks)
    template = read(settings.ROOT / "src/web/reader.html").replace("@@VERSION@@", VERSION)
    if not web:
        template = template.replace(" media-src blob:;", "")
    template = template.replace("/*STYLE*/", read(settings.ROOT / "src/web/reader.css"))
    template = template.replace("/*READER*/", read(settings.ROOT / "src/web/reader.js"))
    template = template.replace("/*MARKDOWN*/", read(settings.ROOT / "src/web/markdown.js"))
    parser = read(settings.ROOT / "src/web/vendor/marked.umd.js").split("//# sourceMappingURL=")[0]
    template = template.replace("/*MARKED*/", parser)
    page = template.replace("/*RECORDS*/", dump(data).replace("<", r"\u003c"))
    page = page.replace("<!-- WEB -->", '<script type="module" src="/ui.js"></script>' if web else "")
    return sealed_page(page)


def sorted_records(box):
    by_id = sorted(box.records.values(), key=lambda r: (r["id"][0], int(r["id"][1:])))
    return sorted(by_id, key=lambda r: r.get("updated_at", ""), reverse=True)


def read_document(box, args, *, raw=False, include_attachment=False, download=False):
    box = at_revision(box, args)
    section = box.sections[args.id]
    row = box.records[args.id.split("/")[0]]
    details = dict(id=args.id, rev=row["rev"], project=row["project"])
    if getattr(args, "item", None):
        if not any(i == args.item for i, _ in numbered_reports(section)):
            return read_attachment(section, args, details, include_attachment, download, box)
        ensure(not download and (hasattr(args, "file") or not vars(args).keys() & {"raw", "offset"}), "INVALID_FIELD", "报告不支持普通附件取件参数")
        entry = report_at(section, args.item)
        details.update(item=args.item, title=entry["title"], saved="markdown" in entry,
                       summary=entry.get("summary", ""))
        if entry.get("archived"):
            details["archived"] = True
        if entry.get("location"):
            details["location"] = entry["location"]
    else:
        entry = section
    if getattr(args, "file", None) is not None:
        ensure(not hasattr(args, "image"), "INVALID_FIELD", "image 与 file 互斥")
        file = next((e for e in entry.get("figures", []) if e.get("type") and e["path"] == args.file), None)
        ensure(file, "UNKNOWN_REF", "本修订未保存该数据文件", field="file")
        content = report_files.stored(data_dir(), file)
        if file["type"] == "audio":
            if raw:
                return "audio", content
            details.pop("location", None)
            details.update(path=args.file, type="audio", alt=file.get("alt",""))
            return read_audio(args, details, content, file["mime"])
        ensure(not hasattr(args, "raw"), "INVALID_FIELD", "图表不支持 raw")
        if file["type"] in ("html","chart"):
            ensure(args.rev is not None, "INVALID_FIELD", "请先 show 获取修订，再带 rev 读取图表")
        if raw:
            return file["type"], content
        plugin = report_files.plugin_for(args.file)
        points = plugin.parse(content, args.file)
        details.pop("location", None)
        return dict(details, path=args.file, type=file["type"], plugin=report_files.plugin_name(args.file),
                    **plugin.page(points, getattr(args, "offset", 0), getattr(args, "limit", 1000 if file["type"] == "html" else 200),
                                  **({"plot":args.plot} if hasattr(args,"plot") else {})))
    if getattr(args, "image", None) is not None:
        ensure(args.rev is not None, "INVALID_FIELD", "请先 show 取得正文修订号，再带 rev 读图")
        image = next((i for i in entry.get("figures", []) if "mime" in i and not i.get("type") and i["path"] == args.image), None)
        ensure(image is not None, "UNKNOWN_REF", "该修订没有保存图片 " + args.image, field="image")
        content = report_files.stored(data_dir(), image)
        details.update({k: image[k] for k in ("path", "alt", "caption", "mime")})
        return details, content
    if entry is section or "markdown" in entry:
        details.update(markdown=document(row, entry), images=report_files.manifest(data_dir(), entry),
                       files=report_files.manifest(data_dir(), entry, files=True, web=settings.ROOT / "src/web"))
    return details


def show(box, args, *, legacy=True):
    result = show_record(box, args, legacy=legacy)
    return result if isinstance(result, str) else dump(result)


def show_record(box, args, *, legacy=False):
    include_archived = getattr(args, "include_archived", False)
    if getattr(args, "item", None):
        return read_document(box, args)
    box = at_revision(box, args)
    key = args.id.split("/")[0]
    row = box.records[key]
    focus = args.id if args.id != key else None
    if args.markdown:
        return markdown(row, focus)
    links = getattr(box, "snapshot_relations", None)
    if links is None:
        links = index(box.records.values(), moved=box.moved)
        if hasattr(box, "snapshot_log"):
            box.snapshot_relations = links
    if focus:
        ids = {focus, *(m["previous_id"] for m in box.sections[focus].get("moves", []))}
        histories = [entry for ident in ids for entry in box.records[ident.split("/")[0]].get("history", [])
                     if entry["target"] == ident and "moved_to" not in entry]
        histories.sort(key=lambda h: box.revisions[h["target"].split("/")[0], h["rev"]])
        hidden = deletion(row, box.sections[focus])
        record = dict(public_section(box.sections[focus], legacy, include_archived=include_archived), id=focus, experiment=key,
                      project=row["project"], rev=row["rev"], deleted=bool(hidden),
                      deleted_at=hidden["deleted_at"] if hidden else None, title=box.sections[focus]["label"].partition(" ")[2],
                      history=histories)
        if row.get("deleted"):
            record["restore_first"] = key
        record["markdown"] = document(row, box.sections[focus])
        record["asset_guides"] = [
            dict(ref=item["ref"], selected=item["guide_rev"], current=box.sections[item["ref"]].get("guide_rev"),
                 guide=next(g for g in box.sections[item["ref"]]["guides"] if g["rev"] == item["guide_rev"]))
            for item in record.get("inputs", []) if "guide_rev" in item and box.records[item["ref"]]["project"] == row["project"]
        ]
        return dict(record, relations=links[focus])
    record = dict(public_row(row, legacy, include_archived=include_archived), relations=links[key])
    if key[0] in "EA":
        record["markdown"] = record["sections"][0]["markdown"]
        record["images"] = record["sections"][0].get("images", [])
        record["files"] = record["sections"][0].get("files", [])
    root = record["sections"][0]
    record["attachments"] = root.pop("attachments")
    if "archived_count" in root:
        record["archived_count"] = root.pop("archived_count")
    if key.startswith("E"):
        record["run_relations"] = {s["key"]: links[s["key"]] for s in record["sections"][1:]}
    return record


def inbox(box, args):
    q = args.query.casefold()
    return [item for item in reversed(tool_suggestions(box))
            if (not args.id or args.id == item["id"])
            and (not q or q in dump(item).casefold())
            and (item["decision"] == args.status if args.status and args.status != "全部"
                 else bool(args.id or q or args.status) or item["decision"] in {"待审", "暂缓"})]
