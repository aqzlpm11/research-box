"""Per-user startup settings shared by CLI, WebUI and both MCP transports."""
from dataclasses import dataclass
from functools import lru_cache
import json
import os
from pathlib import Path

from .validation import Rejected, ensure, parse_json

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PORT = 8765
DEFAULTS = {"data_dir": "data", "port": DEFAULT_PORT}


@dataclass(frozen=True)
class Settings:
    file: Path
    data: Path
    port: int


def local(path, root):
    ensure(path.is_absolute() and not str(path).startswith(("//", "\\\\"))
           and ".." not in path.parts and not path.is_relative_to(root) and not root.is_relative_to(path),
           "STORE_CONFLICT", "请选择仓库外独立的本机目录")
    if os.name == "nt":
        import ctypes
        ensure(ctypes.windll.kernel32.GetDriveTypeW(path.anchor) in (2, 3, 6),
               "STORE_CONFLICT", "配置和数据只支持本机磁盘")
    ensure(not path.is_symlink() and path.resolve() == path and (not path.exists() or path.is_dir()),
           "STORE_CONFLICT", "配置或数据目录无效，不接受重定向")


@lru_cache(maxsize=8)
def _load(home, root, override):
    # Keep the chosen library fixed throughout a running service, including while locked.
    folder = home / ".research_box"
    local(folder, root)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    file = folder / "config.json"
    ensure(not file.is_symlink() and file.resolve() == file, "STORE_CONFLICT", "config.json 不接受重定向")
    if not file.exists():
        try:
            with file.open("x", encoding="utf-8") as stream:
                json.dump(DEFAULTS, stream, indent=2)
                stream.write("\n")
        except FileExistsError:
            pass
    try:
        config = parse_json(file.read_text(encoding="utf-8-sig"))
    except (ValueError, RecursionError):
        raise Rejected("STORE_CONFLICT", "请检查 ~/.research_box/config.json 的 JSON 格式") from None
    ensure(isinstance(config, dict) and config.keys() <= DEFAULTS.keys(), "STORE_CONFLICT",
           "config.json 只支持 data_dir 和 port")
    port = config.get("port", DEFAULT_PORT)
    ensure(type(port) is int and 1 <= port <= 65535, "STORE_CONFLICT", "config.json 的 port 需要 1–65535 的整数")
    value = override or config.get("data_dir", DEFAULTS["data_dir"])
    ensure(isinstance(value, str) and value.strip() and value.isprintable(), "STORE_CONFLICT", "data_dir 需要非空路径")
    path = Path(value).expanduser()
    if not override and not path.anchor:
        path = folder / path
    local(path, root)
    ensure(not folder.is_relative_to(path) and not path.is_relative_to(file),
           "STORE_CONFLICT", "数据目录与配置文件必须分开")
    return Settings(file, path, port)


def current(root):
    try:
        return _load(Path.home(), root, os.environ.get("RESEARCH_BOX_DATA_DIR"))
    except (OSError, RuntimeError) as exc:
        raise Rejected("STORE_CONFLICT", f"无法访问本机配置或数据目录：{exc}") from None
