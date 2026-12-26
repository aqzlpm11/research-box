"""Local bindings and bounded, explicitly requested environment checks."""
from pathlib import Path
from threading import Event, Thread
import re
import subprocess

from .catalogue import value
from .storage import data_dir, read
from .validation import Rejected, check_location, ensure, parse_json


CHECK_TIMEOUT = 30
CHECK_LIMIT = 64 * 1024


def local_checks():
    path = data_dir() / "environment-checks.local.json"
    try:
        if path.is_symlink():
            raise ValueError
        if not path.exists():
            return {}
        if not path.is_file() or path.stat().st_size > 128 * 1024:
            raise ValueError
        config = parse_json(read(path))
        if not isinstance(config, dict) or not all(re.fullmatch(r"A[0-9]{3,}", k) for k in config):
            raise ValueError
        return config
    except (OSError, ValueError, RecursionError):
        raise Rejected("INVALID_FIELD", "本机环境检查配置无法读取，请库主核对") from None


def web_checks():
    try:
        return set(local_checks())
    except Rejected:
        # A damaged file must not break browsing or silently choose another method.
        return None


def check_binding(box, req):
    ensure(set(req) == {"op", "target", "rev"} and isinstance(req["target"], str)
           and type(req["rev"]) is int, "INVALID_FIELD", "仅接受环境编号和修订号")
    row = box.target(req, r"A[0-9]{3,}")
    ensure(value(row["sections"][0], "类型") == "环境", "INVALID_FIELD", "只能检查正式环境")
    config = local_checks()
    ensure(req["target"] in config, "INVALID_STATE", "该环境未绑定本机检查")
    item = config[req["target"]]
    message = "本机绑定无效，请库主核对范围和固定程序"
    ensure(isinstance(item, dict) and set(item) == {"scope", "argv"}, "INVALID_FIELD", message)
    scope, argv = item["scope"], item["argv"]
    ensure(isinstance(scope, str) and scope.strip() and isinstance(argv, list) and argv
           and all(isinstance(v, str) and "\x00" not in v for v in argv), "INVALID_FIELD", message)
    for part in [scope, *argv]:
        check_location(part)
        ensure(not re.search(r"(?i)(?:^|[\s-])(?:password|token|api[_-]?key|secret|authorization)(?:\s|[:=]|$)",
                             part), "INVALID_FIELD", message)
    program = Path(argv[0])
    ensure(program.is_absolute() and not argv[0].replace("\\", "/").startswith("//")
           and program.suffix.lower() not in (".cmd", ".bat"), "INVALID_FIELD", message)
    return row["title"], scope, tuple(argv)


def run_check(argv):
    """Read only bounded stdout. Never put the command or stderr in diagnostics."""
    failure = "本机检查程序不可用或执行失败，任务状态未确认"
    try:
        process = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL, shell=False, bufsize=0,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, ValueError):
        raise Rejected("INVALID_STATE", failure) from None
    output = bytearray()
    finished = Event()

    def collect():
        try:
            with process.stdout as stream:
                while len(output) <= CHECK_LIMIT:
                    chunk = stream.read(min(8192, CHECK_LIMIT + 1 - len(output)))
                    if not chunk:
                        process.wait()
                        break
                    output.extend(chunk)
        except OSError:
            output.clear()
        finally:
            finished.set()

    try:
        Thread(target=collect, daemon=True).start()
        ensure(finished.wait(CHECK_TIMEOUT), "INVALID_STATE", "本次检查超时，任务状态未确认")
        ensure(len(output) <= CHECK_LIMIT, "INVALID_STATE", "检查摘要超过 64 KiB")
        ensure(process.returncode == 0, "INVALID_STATE", failure)
        try:
            text = output.decode("utf-8").strip()
        except UnicodeDecodeError:
            raise Rejected("INVALID_STATE", "检查结果需要 UTF-8 文本") from None
        ensure(text, "INVALID_STATE", "检查未返回摘要，任务状态未确认")
        return text
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
