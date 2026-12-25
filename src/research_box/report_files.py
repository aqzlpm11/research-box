"""Local, explicit image import. Replay and display never open an import source."""
import hashlib
import io
import os
from pathlib import Path, PureWindowsPath
import re
import stat
from urllib.parse import unquote

from .validation import Rejected, check_body, ensure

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


def stored(storage, item):
    try:
        path = blob_path(storage, item["digest"])
        if path.is_file() and path.stat().st_size <= IMAGE_LIMIT:
            data = path.read_bytes()
            if hashlib.sha256(data).hexdigest() == item["digest"]:
                return data
    except OSError:
        pass
    raise Rejected("UNKNOWN_REF", "已存图片缺失或损坏：" + item["path"], field="image")


def manifest(storage, doc):
    result = []
    for entry in doc.get("figures", []):
        try:
            available = blob_path(storage, entry["digest"]).is_file()
        except (OSError, Rejected):
            available = False
        result.append(dict(path=entry["path"], alt=entry["alt"], mime=entry["mime"], available=available))
    return result


def prepare(storage, doc, previous, fields):
    sources = fields.get("images", {})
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
        ensure(key in current, "INVALID_FIELD", "正文未引用图片 " + key, field="images." + key)
    ensure(len(current) <= 64, "INVALID_FIELD", "每份文档最多 64 张不同图片")
    figures, blobs = [], {}
    total = 0
    for key, meta in current.items():
        if key in missing and key not in sources:
            continue
        field = "images." + key
        ensure(0 < len(key) <= 500 and key.isprintable() and not re.search(r"[:\\?#]", key)
               and not any(p in ("", "..") for p in key.split("/")) and not key.endswith("/."),
               "INVALID_FIELD", "图片请使用文档内相对名字，例如 figs/loss.png", field=field)
        if source or key in sources:
            path = source.parent / key if source else Path(sources[key])
            content = local_file(path, IMAGE_LIMIT, field, storage)
            total += len(content)
            ensure(total <= 64 * MIB, "INVALID_FIELD", "本次图片合计超过 64 MiB", field=field)
            digest = hashlib.sha256(content).hexdigest()
            meta.update(digest=digest, mime=mime_type(content, field))
            blobs[digest] = content
        else:
            ensure(key in old, "INVALID_FIELD", "请用 images 提供新图 " + key, field=field)
            meta.update(digest=old[key]["digest"], mime=old[key]["mime"])
        figures.append(meta)
    return dict(figures=figures, **({"markdown": doc["markdown"]} if source else {})), blobs
