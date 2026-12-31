"""Local image and visualization import. Replay and display never open an import source."""
import hashlib
import io
import os
from pathlib import Path, PureWindowsPath
import re
import stat
from urllib.parse import unquote

from . import audio, chart_group, charts, html_chart, line
from .validation import Rejected, check_body, ensure

# Only bundled handlers. HTML stays inert until explicitly run inside a sandbox.
STANDARD = {"line": line, **charts.PLUGINS}
PLUGINS = {**STANDARD, "chart": chart_group.Group(STANDARD), "html": html_chart}


def supported(web, name):
    if name == "html":
        try:
            library = web / "vendor/echarts.min.js"
            if hashlib.sha256(library.read_bytes()).hexdigest() != "baa8dfe7e1d9336b98e8986ba7e20ea15e7cdbea1ef42a59d59478632fa45a1d":
                return False
        except OSError:
            return False
    folder = web / "charts"
    return name in PLUGINS and all((folder / (script + ".js")).is_file()
                                   for script in (name, "index", "engine"))


def installed(web):
    return {name: module for name, module in PLUGINS.items() if supported(web, name)}


def plugin_name(path):
    if path.endswith(".html"):
        return "html"
    match = re.search(r"\.([A-Za-z][A-Za-z0-9_-]*)\.json$", path)
    return match[1] if match and match[1] != "html" else None


def plugin_for(path):
    name = plugin_name(path)
    ensure(name in PLUGINS, "INVALID_FIELD",
           f"{path} 缺少可视化插件 {name}" if name else f"{path} 请使用 图名.插件名.json",
           field="files." + path)
    return PLUGINS[name]


MIB = 1024 * 1024
IMAGE_LIMIT = 16 * MIB
FORMATS = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp"}


def local_file(path, limit, field, storage):
    error = "来源不可见或未获准读取，请提供服务所在电脑的本机普通文件绝对路径"
    ensure(path.is_absolute() and not str(path).startswith(("//", "\\\\")) and ".." not in path.parts,
           "INVALID_FIELD", error, field=field)
    if os.name == "nt":
        import ctypes
        ensure(ctypes.windll.kernel32.GetDriveTypeW(path.anchor) in (2, 3, 6)
               and not any(":" in part or part.endswith((" ", ".")) or PureWindowsPath(part).is_reserved()
                           for part in path.parts[1:]), "INVALID_FIELD", error, field=field)
    root = os.environ.get("RESEARCH_BOX_IMPORT_DIR")
    ensure(not path.is_relative_to(storage) and (not root or path.is_relative_to(Path(root))),
           "FORBIDDEN", error, field=field)
    try:
        for part in (*reversed(path.parents), path):
            info = part.lstat()
            ensure(not stat.S_ISLNK(info.st_mode) and not getattr(info, "st_file_attributes", 0) & 0x400,
                   "INVALID_FIELD", "来源不能经过链接或目录重定向", field=field)
        ensure(stat.S_ISREG(info.st_mode) and path.resolve(strict=True) == path, "INVALID_FIELD", error, field=field)
        with path.open("rb") as stream:
            ensure(os.path.samestat(info, os.fstat(stream.fileno())), "INVALID_FIELD", error, field=field)
            content = stream.read(limit + 1)
            after = os.fstat(stream.fileno())
            ensure(os.path.samestat(after, path.lstat()) and info.st_size == after.st_size
                   and info.st_mtime_ns == after.st_mtime_ns, "INVALID_FIELD", "读取期间源文件发生变化", field=field)
    except OSError:
        raise Rejected("INVALID_FIELD", error, field=field) from None
    ensure(len(content) <= limit, "INVALID_FIELD", f"文件超过 {limit // MIB} MiB", field=field)
    return content


def mime_type(content, field):
    try:
        from PIL import Image
    except ImportError:
        raise Rejected("INVALID_FIELD", "导入图片请先安装 requirements.txt 中的 Pillow") from None
    try:
        with Image.open(io.BytesIO(content), formats=list(FORMATS)) as image:
            if image.width * image.height > 24000000 or getattr(image, "is_animated", False):
                raise ValueError()
            image.verify()
        with Image.open(io.BytesIO(content), formats=list(FORMATS)) as image:
            image.load()
            return FORMATS[image.format]
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError, EOFError, OverflowError):
        raise Rejected("INVALID_FIELD", "需要可解码的静态 PNG、JPEG 或 WebP，最多 2400 万像素", field=field) from None


def prepare_attachment(storage, location, kind=None):
    path = Path(location)
    data = local_file(path, IMAGE_LIMIT, "location", storage)
    mime = audio.identify(path.name, data) if kind in ("audio", "other") else None
    if not mime and kind != "audio":
        try:
            mime = mime_type(data, "location")
        except Rejected:
            pass
    mime = mime or "application/octet-stream"
    digest = hashlib.sha256(data).hexdigest()
    return dict(name=path.name, size=len(data), mime=mime, digest=digest), {digest: data}


def nodes(text):
    if "![" not in text:
        return {}
    try:
        from markdown_it import MarkdownIt
        from markdown_it.rules_block import html_block
    except ImportError:
        raise Rejected("INVALID_FIELD", "请先安装 requirements.txt 中的 markdown-it-py") from None
    # Keep Markdown images visible inside disclosures, even without a blank line.
    def html_except_disclosures(state, start, end, silent):
        offset = state.bMarks[start] + state.tShift[start]
        if disclosure.match(state.src, offset, state.eMarks[start]):
            return False
        return html_block(state, start, end, silent)

    disclosure = re.compile(r"""</?(?:summary|details(?:\s+open(?:\s*=\s*(?:"(?:open)?"|'(?:open)?'|open))?)?)\s*>""", re.I)
    parser = MarkdownIt("commonmark").enable("table")
    parser.block.ruler.at("html_block", html_except_disclosures, {"alt": ["paragraph", "reference", "blockquote"]})
    # Keep unsafe schemes visible to validation instead of silently treating them as text.
    parser.validateLink = lambda url: True
    found = {}
    lines = text.split("\n")
    for block in parser.parse(text):
        for token in block.children or ():
            if token.type == "image":
                path = unquote(token.attrGet("src"))
                line = (block.map or [0])[0]
                caption = "\n".join(lines[max(0, line-2):line+3])[:500]
                found.setdefault(path, dict(path=path, alt=token.content, caption=caption))
    return found


def blob_path(storage, digest):
    folder = storage / "images"
    ensure(re.fullmatch("[a-f0-9]{64}", digest), "STORE_CONFLICT", "无效图片引用")
    path = folder / digest
    for entry in (folder, path):
        ensure(not entry.is_symlink() and entry.resolve() == entry, "STORE_CONFLICT", "图片库不接受重定向")
    return path


def stored(storage, item, snapshot=None):
    try:
        path = blob_path(storage, item["digest"])
        info = path.stat()
        if stat.S_ISREG(info.st_mode) and info.st_size <= IMAGE_LIMIT:
            data = path.read_bytes()
            if len(data) == item.get("size", len(data)):
                known = getattr(snapshot, "snapshot_blob", None)
                if known == (item["digest"], data):
                    return data
                if hashlib.sha256(data).hexdigest() == item["digest"]:
                    if snapshot is not None:
                        snapshot.snapshot_blob = (item["digest"], data)
                    return data
    except OSError:
        pass
    if "name" in item:
        raise Rejected("UNKNOWN_REF", "已存文件缺失或损坏", field="item")
    if item.get("type"):
        raise Rejected("UNKNOWN_REF", "已存数据缺失或损坏：" + item["path"], field="file")
    raise Rejected("UNKNOWN_REF", "已存图片缺失或损坏：" + item["path"], field="image")


def file_sizes(storage):
    """One directory pass for availability hints. Downloads still verify the original."""
    folder = storage / "images"
    sizes = {}
    try:
        if not folder.is_symlink() and folder.resolve() == folder:
            with os.scandir(folder) as entries:
                for entry in entries:
                    if not re.fullmatch("[a-f0-9]{64}", entry.name):
                        continue
                    try:
                        info = entry.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    if stat.S_ISREG(info.st_mode) and not getattr(info, "st_file_attributes", 0) & 0x400:
                        sizes[entry.name] = info.st_size
    except OSError:
        pass
    return sizes


def manifest(storage, doc, *, files=False, web=None, sizes=None, plugins=None):
    result = []
    for entry in doc.get("figures", []):
        if bool(entry.get("type")) != files:
            continue
        if sizes is not None:
            size = sizes.get(entry["digest"])
            available = size is not None and size == entry.get("size", size)
        else:
            try:
                path = blob_path(storage, entry["digest"])
                available = path.is_file() and ("size" not in entry or path.stat().st_size == entry["size"])
            except (OSError, Rejected):
                available = False
        public = {k: v for k, v in entry.items() if k not in ("digest", "caption")}
        if files and entry["type"] != "audio":
            name = entry["type"]
            if plugins is None:
                plugins = installed(web) if web else PLUGINS
            public.update(plugin=name, supported=name in plugins)
            if web and name == "chart":
                missing = [key for key in entry["types"] if key not in plugins]
                if missing:
                    public.update(supported=False, missing=missing)
        result.append(dict(public, available=available))
    return result


def prepare(storage, doc, previous, fields):
    # Enforce the new convention at import only, never during historical replay.
    for name in ("images", "files"):
        for path in fields.get(name, {}):
            if name == "files":
                if not audio.suffix(path):
                    plugin_for(path)
            else:
                ensure(not plugin_name(path) and not audio.suffix(path), "INVALID_FIELD", "音频和可视化数据用 files，普通图片用 images", field=name)
    sources = fields.get("images", {}) | fields.get("files", {})
    source = None
    if fields.get("save"):
        source = Path(fields["location"])
        ensure(source.suffix.lower() in (".md", ".markdown"), "INVALID_FIELD", "只可保存 Markdown 文件")
        try:
            doc["markdown"] = local_file(source, MIB, "location", storage).decode("utf-8-sig")
        except UnicodeError:
            raise Rejected("INVALID_FIELD", "报告需要 UTF-8 编码") from None
        check_body(doc["markdown"], "markdown")
    ensure("markdown" in doc, "INVALID_FIELD", "请先提供 Markdown 正文")
    current = nodes(doc["markdown"])
    old = {entry["path"]: entry for entry in doc.get("figures", [])}
    missing = set(nodes(previous)) - old.keys() if previous and not source else set()
    for key in sources:
        field = "files." if key in fields.get("files", {}) else "images."
        ensure(key in current, "INVALID_FIELD", "正文未引用随文文件 " + key, field=field + key)
    ensure(len(current) <= 64, "INVALID_FIELD", "每份文档最多 64 个不同随文文件")
    figures, blobs = [], {}
    total = 0
    for key, meta in current.items():
        if key in missing and key not in sources:
            continue
        plugin = plugin_name(key)
        field = ("files." if plugin or audio.suffix(key) else "images.") + key
        ensure(0 < len(key) <= 500 and key.isprintable() and not re.search(r"[:\\?#]", key)
               and not any(p in ("", "..") for p in key.split("/")) and not key.endswith("/."),
               "INVALID_FIELD", "随文文件请使用文档内相对名字，例如 figs/loss.png", field=field)
        if source or key in sources:
            handler = plugin_for(key) if plugin else None
            path = source.parent / key if source else Path(sources[key])
            content = local_file(path, IMAGE_LIMIT, field, storage)
            total += len(content)
            ensure(total <= 64 * MIB, "INVALID_FIELD", "本次随文文件合计超过 64 MiB", field=field)
            digest = hashlib.sha256(content).hexdigest()
            meta["digest"] = digest
            if audio.suffix(key):
                mime = audio.identify(key, content)
                ensure(mime, "INVALID_FIELD", f"{key} 音频格式无效、损坏或后缀不符", field=field)
                meta.update(type="audio", mime=mime, size=len(content))
            elif handler:
                meta.update(type=plugin, **handler.summary(handler.parse(content, key)))
            else:
                meta["mime"] = mime_type(content, field)
            blobs[digest] = content
        else:
            ensure(key in old, "INVALID_FIELD", "请提供随文文件 " + key, field=field)
            meta = dict(old[key], **meta)
        figures.append(meta)
    return dict(figures=figures, **({"markdown": doc["markdown"]} if source else {})), blobs
