"""Filesystem primitives, data directory selection and storage constants."""
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
import hashlib
import json
import os
import tempfile
import time

from . import settings
from .validation import Rejected, ensure


PIN_FILE = "pinned-experiments.local.json"
LOG = "history.jsonl"
READ_MARKS = "experiment-read.local.json"
SAMPLES_DISMISSED = ".starter-samples-dismissed"
FOLDERS = ("projects", "assets", "skills")
FORMAT = 2
SKILL_FILES = ("SKILL.md", "templates/experiment.md", "templates/run.md", "templates/asset.md")


def dump(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def read(path):
    return path.read_text(encoding="utf-8-sig")


@contextmanager
def snapshot_access(path):
    """Windows cannot replace an open destination. Serialize only byte reads
    and the final rename across processes, never replay or model calls."""
    if os.name != "nt" or path.name not in (LOG, READ_MARKS):
        yield
        return
    import ctypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateMutexW
    create.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p)
    create.restype = ctypes.c_void_p
    key = hashlib.sha256(os.fsencode(os.path.normcase(path))).hexdigest()
    handle = ctypes.c_void_p(create(None, False, "Local\\ResearchBox-" + key))
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        # WAIT_OBJECT_0 or WAIT_ABANDONED (previous owner exited).
        if kernel.WaitForSingleObject(handle, 3000) not in (0, 128):
            raise OSError("等待文件快照超时")
        try:
            yield
        finally:
            kernel.ReleaseMutex(handle)
    finally:
        kernel.CloseHandle(handle)


@lru_cache(maxsize=8)
def _old_checksum(path, size, modified):
    # Hash once per source revision, not once for each file in a report.
    return hashlib.sha256(path.read_bytes()).hexdigest()


def repository_checksum(folder):
    path = folder / LOG
    ensure(not path.is_symlink() and path.resolve() == path, "STORE_CONFLICT", "旧账本不接受重定向")
    if not path.exists():
        return "empty"
    info = path.stat()
    return _old_checksum(path, info.st_size, info.st_mtime_ns)


def data_dir():
    config = settings.current(settings.ROOT)
    base = config.data
    ensure(base.resolve() == base, "STORE_CONFLICT", "数据目录不接受重定向")
    if base == config.file.parent / "data":
        old = settings.ROOT / "data"
        ensure(not old.is_symlink() and old.resolve() == old, "STORE_CONFLICT", "旧数据目录不接受重定向")
        if old.exists() and any(old.iterdir()):
            marker = base / ".migrated-from-repo"
            ensure(marker.is_file() and not marker.is_symlink() and (base / LOG).is_file(),
                   "STORE_CONFLICT", "发现仓库内的 data/。请停止所有写入，备份后运行 python rb.py migrate-data。不会自动创建空库或合并两份库。")
            ensure(read(marker) == repository_checksum(old), "STORE_CONFLICT",
                   "仓库 data/ 的账本与迁移时不同，请停止旧服务并核对两个库")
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
        with snapshot_access(path):
            tmp.replace(path)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def checksum(previous, body):
    return hashlib.sha256((previous + dump(body)).encode("utf-8")).hexdigest()


def check_legacy(base):
    marker = base / ".legacy-checksum"
    ensure((base / LOG).is_file() and marker.is_file() and not marker.is_symlink() and not (settings.ROOT / LOG).is_symlink()
           and read(marker) == hashlib.sha256((settings.ROOT / LOG).read_bytes()).hexdigest(),
           "STORE_CONFLICT", "发现旧版账本或旧账本发生变化。请停止旧服务，核对后运行 python rb.py migrate")
