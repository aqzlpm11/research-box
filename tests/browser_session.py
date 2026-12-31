"""Single dedicated profile for an isolated service and browser session."""
from contextlib import contextmanager
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from unittest.mock import patch

from .service_fixture import ServiceFixture


@contextmanager
def browser_case(session):
    executable = shutil.which("playwright-cli")
    profile = os.environ["RB_TEST_CHROME_PROFILE"]
    env = os.environ.copy()
    with tempfile.TemporaryDirectory() as tmp, patch.dict(
            os.environ, HOME=tmp, USERPROFILE=tmp, RESEARCH_BOX_DATA_DIR="", RESEARCH_BOX_IMPORT_DIR=""):
        case = ServiceFixture()
        case.setUp()

        def cli(*args):
            result = subprocess.run([executable, "-s="+session, *args], cwd=tmp, env=env,
                                    timeout=90, capture_output=True, encoding="utf8", errors="replace")
            if result.returncode or "### Error" in result.stdout:
                raise RuntimeError(result.stdout + result.stderr)

        def run(js):
            (Path(tmp)/"check.js").write_text("async page=>{page.setDefaultTimeout(5000);" + js + "}", encoding="utf8")
            cli("run-code", "--filename=check.js")

        try:
            yield case, cli, run, profile
        finally:
            try:
                cli("close")
            finally:
                case.tearDown()
                case.doCleanups()
