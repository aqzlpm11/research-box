"""Markdown projections, snapshot seals and publication checks."""
import re

from . import settings
from .catalogue import value
from .storage import FOLDERS, FORMAT, SKILL_FILES, atomic, checksum, data_dir, read
from .validation import Rejected, ensure


PAGE_SEAL = "\n<!-- Research Box snapshot "


def markdown(row, focus=None, *, legacy=None):
    lines = [f"# {row['id']} {row['title']}", "", f"> 只读 · rev {row['rev']} · 通过 rb.py 提交"]
    if row.get("deleted"):
        lines.append("> 已移入回收站 · " + row["deleted_at"])
    for s in row["sections"]:
        if not focus and s.get("deleted"):
            continue
        if focus and s["key"] != focus:
            continue
        if focus and not row.get("deleted") and s.get("deleted"):
            lines.append("> 已移入回收站 · " + s["deleted_at"])
        if s["label"]:
            lines.extend(("", "## " + s["label"]))
        for move in s.get("moves", []):
            lines.append(f"> 归属变更 · {move['previous_id']} → {move['id']} · {move['at']}")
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
            checks = legacy[item["location"]] if legacy else ()
            if annotated or not checks:
                role = "访问入口" if value(s, "类型") == "环境" else ("副本" if i else "主位置")
                parts = [literal(item[k]) for k in ("name", "location", "description") if k in item]
                lines.append(f"- {role}：" + " · ".join(parts))
            else:
                status = checks[-1]["status"]
                lines.append(f"- 位置：{literal(item['location'])} · {status}")
            for check in checks:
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
            lines.extend(("", "### " + ("[已归档] " if r.get("archived") else "") + r["title"], "", *(["- 摘要：" + r["summary"]] if r.get("summary") else []),
                          *(["- 位置：" + (literal(r["location"]) if r.get("format") == FORMAT
                                       else r["location"])] if r.get("location") else []), "- 经手：" + r["who"]))
            if "markdown" in r:
                lines.extend(("", r["markdown"].replace("\r\n", "\n").replace("\r", "\n")))
        for item in s.get("attachments", []):
            lines.extend(("", "### " + ("[已归档] " if item.get("archived") else "") + literal(item["name"]) + " · " + item["type"], ""))
            if "file" in item:
                lines.append("- 已保存原件，请回工作台查看或下载")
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


def legacy_view(box, row):
    checks = box.legacy_places.get(row["id"])
    return markdown(row, legacy=checks) if checks and not row.get("deleted") else None


def legacy_views(box, storage=None):
    base = storage or data_dir()
    return {base / row["path"]: legacy_view(box, row) for row in box.records.values()
            if row["id"] in box.legacy_places}


def inspect(expected, allow_missing=False, previous=None, storage=None, legacy=None):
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
            if root == settings.ROOT and path == settings.ROOT / "skills/research-box" and path.is_dir():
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
        if actual not in (content, (legacy or {}).get(path)) and actual not in (previous or {}).get(path, ()):
            errors.append(f"副本缺失或被改写 {path.relative_to(root)}")
    ensure(not errors, "STORE_CONFLICT", "，".join(errors) + "。请先核对、移出冲突文件，再用 python rb.py 重建。")


def sealed_page(page):
    return page + PAGE_SEAL + checksum("", page) + " -->\n"


def inspect_page(box, allow_missing=False, allow_stale=False, storage=None):
    path = (storage or data_dir()) / "index.html"
    ensure(not path.is_symlink() and path.resolve() == path, "STORE_CONFLICT", "阅读页不接受重定向")
    if allow_missing and not path.exists():
        return
    try:
        raw = path.read_bytes()
        if allow_stale and raw == getattr(box, "snapshot_page", None):
            return
        content = raw.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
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
        raw = page.encode("utf-8")
        atomic(data_dir() / "index.html", raw)
        if hasattr(box, "snapshot_bypasses"):
            box.snapshot_page = raw


def view_status(box, receipt):
    try:
        inspect_page(box)
    except Rejected:
        return dict(receipt, view_status="stale")
    return receipt
