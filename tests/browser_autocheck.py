"""Run python -B -m tests.browser_autocheck with playwright-cli and Chrome."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from unittest.mock import patch
import uuid


def main():
    executable = shutil.which("playwright-cli")
    if not executable:
        raise SystemExit("Install playwright-cli and Chrome")
    env = os.environ.copy()
    session = "-s=autocheck" + uuid.uuid4().hex[:10]
    with tempfile.TemporaryDirectory() as tmp, patch.dict(
            os.environ, HOME=tmp, USERPROFILE=tmp, RESEARCH_BOX_DATA_DIR="", RESEARCH_BOX_IMPORT_DIR=""):
        from .test_autocheck import AutoCheckTests
        case = AutoCheckTests()
        case.setUp()

        def cli(*args):
            p = subprocess.run([executable, session, *args], cwd=tmp, env=env, timeout=90,
                               capture_output=True, encoding="utf8", errors="replace")
            if p.returncode or "### Error" in p.stdout:
                raise RuntimeError(p.stdout + p.stderr)

        try:
            case.post("owner/autocheck/models/add",dict(alias="plain",url=case.config["url"],model="plain"))
            case.mode("required")
            case.usage = dict(prompt_tokens=420, completion_tokens=160, total_tokens=580)
            case.submit()
            shutil.copyfile(Path(__file__).with_name("autocheck.browser.js"), Path(tmp)/"autocheck.js")
            cli("open", f"http://127.0.0.1:{case.harness.port}/#records/E001", "--browser=chrome")
            try:
                cli("resize", "1400", "900")
                cli("run-code", "--filename=autocheck.js")
                case.totals(1, 1)
                print("AutoCheck settings and history passed")
            finally:
                cli("close")
        finally:
            case.tearDown()
            case.doCleanups()


if __name__ == "__main__":
    main()
