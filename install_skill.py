"""Install only the bundled writing skill into a user-selected local skill directory."""
import argparse
import hashlib
import json
import os
import subprocess
from pathlib import Path

import rb


def install(directory, copy=False):
    if directory.anchor.startswith(("//", "\\\\")):
        raise ValueError("只能安装到本机目录")
    root = rb.settings.ROOT / "skills/research-box"
    dest = directory.resolve() / "research-box"
    if not directory.is_dir() or dest.is_relative_to(root):
        raise ValueError("请指定已有的客户端技能目录")
    if not all((root / f).is_file() and (root / f).resolve() == root / f for f in rb.SKILL_FILES):
        raise ValueError("官方 Skill 缺少文件或包含重定向")
    if dest.resolve() == root:
        return "已有目录链接"
    if dest.resolve() != dest:
        raise ValueError("同名链接指向其他位置，已保留")
    if not copy:
        if dest.exists():
            raise ValueError("已存在同名目录，已保留。复制安装升级请使用 --copy")
        try:
            dest.symlink_to(root, target_is_directory=True)
        except OSError as error:
            if getattr(error, "winerror", None) != 1314:
                raise
            # Windows without symlink privileges can use a local directory junction.
            subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                            "$ErrorActionPreference='Stop'; New-Item -ItemType Junction "
                            "-Path $env:RB_DEST -Target $env:RB_SOURCE | Out-Null"],
                           env=dict(os.environ, RB_DEST=str(dest), RB_SOURCE=str(root)),
                           check=True, creationflags=subprocess.CREATE_NO_WINDOW)
            if dest.resolve() != root:
                raise ValueError("目录链接核验失败")
        return "已创建目录链接"

    marker = dest / ".research-box-install.json"
    if dest.exists():
        if not marker.is_file() or marker.resolve() != marker:
            raise ValueError("已有同名目录，无法确认来源，已保留")
        prior = json.loads(marker.read_text(encoding="utf-8"))
        for name in rb.SKILL_FILES:
            path = dest / name
            if (path.resolve() != path or not path.is_file() or
                    hashlib.sha256(path.read_bytes()).hexdigest() != prior["files"].get(name)):
                raise ValueError(f"本地副本有变化，已停止升级并保留 {name}")
    else:
        dest.mkdir()
    files = {}
    for name in rb.SKILL_FILES:
        text = rb.read(root / name)
        rb.atomic(dest / name, text)
        files[name] = hashlib.sha256(text.encode()).hexdigest()
    rb.atomic(marker, rb.dump(dict(version=rb.VERSION, files=files)))
    return "已同步复制安装"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="本机客户端的技能父目录")
    parser.add_argument("--copy", action="store_true", help="使用受保护的复制安装")
    args = parser.parse_args()
    try:
        print(install(args.directory, args.copy), "v" + rb.VERSION)
    except (ValueError, OSError, KeyError, TypeError, AttributeError, subprocess.CalledProcessError) as error:
        parser.error(str(error))
