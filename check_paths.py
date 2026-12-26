"""Reject literal host paths in tracked text, without printing the matched content."""
import argparse
import hashlib
from pathlib import Path
import re
import subprocess
import sys


# Match drive letters, UNC paths, file URIs and absolute Unix paths. Keep
# repository-relative names, host:/locations, URLs and WebUI routes portable.
LOCAL = re.compile(
    r"(?<![A-Za-z0-9_.-])[a-z]:[\\/]"
    r"|\\{2,}[\w.-]+\\+[^\\/\s]+"
    r"|\bfile:/{1,3}"
    r"|(?<![a-z0-9_./:])//[\w.-]+/[\w.-]+"
    r"|(?<![a-z0-9_./:~])/(?!api/|connect/)(?:[\w.-]+/[\w.-]+"
    r"|(?:home|users|root|tmp|etc|opt|usr|var|mnt|volumes|private|applications|workspace)(?=[/\\\s'\x22]|$))",
    re.IGNORECASE,
)


def git(*args):
    return subprocess.check_output(["git", *args])


def check(name, data):
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = data.decode("utf-16", errors="replace")
    elif b"\0" in data:
        return True
    else:
        text = data.decode("utf-8-sig", errors="replace")
    path = re.sub(r"^[0-9a-f]{10}:", "", name)  # pre-push prefixes the commit ID
    # The upstream minified grammar and license contain regex and project-root paths.
    # Only these exact, reviewed release bytes qualify. Any change must be checked again.
    vendor = {
        "src/web/vendor/echarts.min.js": "baa8dfe7e1d9336b98e8986ba7e20ea15e7cdbea1ef42a59d59478632fa45a1d",
        "src/web/vendor/echarts.LICENSE": "634293835b43a6dd2094fa39182a3d9a6b9ca43b7fdb9ac354e8037af2a3093a",
    }
    if path in vendor and hashlib.sha256(data).hexdigest() == vendor[path]:
        return True
    clean = True
    for number, line in enumerate(text.splitlines(), 1):
        if name.endswith(".gitignore") and line.startswith("/"):
            line = line[1:]  # Anchored repository pattern
        if path == "src/web/vendor/marked.umd.js":
            # The vendor grammar contains JS regex literals and character classes.
            line = re.sub(r"(?<=\.replace\()/[A-Za-z]+/g(?=,)", "REGEX", line)
            for group in (r"[\s\S]", r"[^ \t\n]", r"[^\w\s@]"):
                line = line.replace(group.replace(chr(92), chr(92) * 2), "CLASS")
        if LOCAL.search(line):
            print(f"{name}:{number}: local absolute path; use a relative path or resolve at runtime",
                  file=sys.stderr)
            clean = False
    return clean


def revisions():
    for line in sys.stdin.buffer:
        _, local, _, remote = line.decode("utf-8").split()
        if not local.strip("0"):
            continue
        if remote.strip("0"):
            args = [f"{remote}..{local}"]
        else:
            args = [local, "--not", "--remotes"]
        yield from git("rev-list", *args).decode().splitlines()


def snapshots(args):
    if args.push:
        for rev in dict.fromkeys(revisions()):
            yield rev, git("ls-tree", "-rz", rev)
    else:
        yield "", git("ls-files", "--stage", "-z")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--staged", action="store_true", help="scan the full Git index")
    group.add_argument("--push", action="store_true", help="read Git pre-push updates on stdin")
    # Git appends the remote name and URL to the pre-push command.
    parser.add_argument("remote", nargs="?", help=argparse.SUPPRESS)
    parser.add_argument("url", nargs="?", help=argparse.SUPPRESS)
    args = parser.parse_args()
    seen = set()
    clean = True
    for rev, entries in snapshots(args):
        for entry in entries.split(b"\0"):
            if not entry:
                continue
            meta, path = entry.split(b"\t", 1)
            fields = meta.split()
            if fields[0] == b"160000":  # submodule
                continue
            name = path.decode("utf-8", "surrogateescape")
            if args.staged or args.push:
                oid = fields[2 if rev else 1].decode()
                if oid in seen:
                    continue
                seen.add(oid)
                data = git("cat-file", "blob", oid)
                if rev:
                    name = rev[:10] + ":" + name
            else:
                file = Path(name)
                if file.is_symlink() or not file.exists():
                    continue
                data = file.read_bytes()
            clean &= check(name, data)
    return 0 if clean else 1


if __name__ == "__main__":
    sys.exit(main())
