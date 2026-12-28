"""Maintenance CLI and compatibility exports."""
from contextlib import nullcontext
from pathlib import Path
import argparse
import hashlib
import shutil
import sys
import tempfile

from . import VERSION, autocheck, report_files, settings
from .admission import KINDS, REF as LEGACY_REF, NEXT, WRITABLE_STATES, require
from .catalogue import Box, attachments, is_tool_suggestion, numbered_reports, report_at, value
from .commands import check_project_refs, check_run_state, commit, has_environment, set_pin
from .history import (
    apply_document, at_revision, attach_source, document_target, load, record_revision, scope_assets
)
from .projections import (
    PAGE_SEAL, inspect, inspect_page, literal, markdown, projection, publish, sealed_page,
    legacy_views, view_status, views
)
from .reader import (
    document, examples, inbox, public_row, public_section, read_document, read_pins, reader,
    reader_data, show, sorted_records, starter_records, tool_suggestions
)
from .relations import index, references
from .retrieval import experiment_meta, list_records
from .settings import ROOT
from .storage import (
    FOLDERS, FORMAT, LOG, PIN_FILE, SAMPLES_DISMISSED, SKILL_FILES, atomic, check_legacy, checksum,
    data_dir, dump, locked, read, repository_checksum
)
from .tools import describe
from .validation import (
    ATTACHMENT_TYPES, CREATIONS, DECISIONS, EDIT_FIELDS, LIMITS, LOCATION_GUIDE,
    ROLES, Rejected, SCHEMAS, SKILL_ACTIONS, SUBMIT_TYPES, check_location, ensure, parse_json, short
)


def request():
    req = parse_json(sys.stdin.buffer.read().decode("utf-8-sig"))
    require(isinstance(req, dict), "需要一个 JSON 对象")
    return req


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Rejected("INVALID_FIELD", message)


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
            inspect(views(box, stage), legacy=legacy_views(box, stage), allow_missing=True, storage=stage)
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
        inspect(views(box, settings.ROOT), legacy=legacy_views(box, settings.ROOT), allow_missing=True, storage=settings.ROOT)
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
    listing.add_argument("--deleted", action="store_true", help="只查回收站中的实验、运行或资产")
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
            inspect(before, legacy=legacy_views(box), allow_missing=recover, previous=previous if recover else None)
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
