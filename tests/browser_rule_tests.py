"""Run python -B -m tests.browser_rule_tests with playwright-cli and Chrome."""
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
        from .test_autocheck import AutoCheckTests, ALLOW, DENY
        case = AutoCheckTests()
        case.setUp()

        def cli(*args):
            p = subprocess.run([executable, session, *args], cwd=tmp, env=env, timeout=90,
                               capture_output=True, encoding="utf8", errors="replace")
            if p.returncode or "### Error" in p.stdout:
                raise RuntimeError(p.stdout + p.stderr)

        try:
            case.submit()
            policy = case.mode("required")
            case.answer = lambda call: DENY if "严格测试" in call["messages"][0]["content"] else ALLOW
            proposal = dict(name="抽样测试", sample=dict(op="experiment", changes=dict(markdown="# 复核\n仅部分样本")),
                            expect={"AC03":"allow"}, basis="演示依据")
            case.harness.tool_ok("suggest", dict(kind="tests", request_id="tp", policy_rev=policy["policy_rev"], case=proposal))
            script = Path(__file__).with_name("rule-tests.browser.js").read_text("utf8")
            for name in ("tests-desktop.png","tests-mobile.png","tests-compare.png"):
                script = script.replace(name,(Path(tmp)/name).as_posix())
            (Path(tmp)/"check.js").write_text(script, "utf8")
            cli("open", f"http://127.0.0.1:{case.harness.port}/#records/E001", "--browser=chrome",
                "--profile=" + env["RB_TEST_CHROME_PROFILE"])
            try:
                cli("resize", "1400", "900")
                cli("run-code", "--filename=check.js")
                if env.get("RB_TEST_SHOTS"):
                    for name in ("tests-desktop.png","tests-mobile.png","tests-compare.png"):
                        shutil.copyfile(Path(tmp)/name, Path(env["RB_TEST_SHOTS"])/name)
                print("Rule tests passed")
            finally:
                cli("close")
        finally:
            case.tearDown()
            case.doCleanups()


if __name__ == "__main__":
    main()
