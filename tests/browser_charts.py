"""Run with python -B -m tests.browser_charts and an installed playwright-cli + Chrome."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import uuid

from unittest.mock import patch


def main():
    executable = shutil.which("playwright-cli")
    if not executable:
        raise SystemExit("Install playwright-cli and Chrome to run the browser checks")
    browser_env = os.environ.copy()
    with tempfile.TemporaryDirectory() as home, patch.dict(
            os.environ, HOME=home, USERPROFILE=home, RESEARCH_BOX_DATA_DIR="", RESEARCH_BOX_IMPORT_DIR=""):
        verify(executable, browser_env)


def verify(executable, browser_env):
    from . import test_line_questions
    session = "-s=rb" + uuid.uuid4().hex[:12]
    case = test_line_questions.LineQuestions()
    case.setUp()
    try:
        case.mixed()
        # Keep screenshots outside the checkout. Browser sessions use a fresh temporary profile.
        output = Path(tempfile.mkdtemp(prefix="rb-charts-"))
        print(output)

        def cli(*args):
            result = subprocess.run([executable, session, *args], cwd=output, env=browser_env,
                                    capture_output=True, encoding="utf8", errors="replace", timeout=90)
            if result.returncode or "### Error" in result.stdout:
                raise RuntimeError(result.stdout + result.stderr)

        shutil.copyfile(Path(__file__).with_name("charts.browser.js"), output/"charts.js")
        cli("open", f"http://127.0.0.1:{case.harness.port}/#records/E001/R1", "--browser=chrome")
        try:
            cli("resize", "1400", "900")
            cli("run-code", "--filename=charts.js")
            questions = case.inbox()
            case.assertEqual(len(questions), 11)
            case.assertIn(1.25, [q["anchor"].get("value") for q in questions])
            case.assertTrue(all(q["item"] == 3 and q["rev"] == 5 for q in questions))
            case.assertEqual(sum("chart_value" in q for q in questions), 5, [q["anchor"] for q in questions])
        finally:
            cli("close")
    finally:
        case.tearDown()
        case.doCleanups()


if __name__ == "__main__":
    main()
