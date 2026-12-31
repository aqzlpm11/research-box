"""Run python -B -m tests.browser_autocheck with playwright-cli and Chrome."""
import json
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
        from .test_autocheck import AutoCheckTests, ALLOW, DENY, review_log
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
                cli("press", "Escape")
                cli("run-code", "async page=>{await page.locator('#rule-badge').waitFor({state:'attached'});if(await page.locator('#rule-badge').isVisible())throw Error('badge');}")
                req = case.propose(policy_rev=4, reason="<script>fail()</script>")
                assert not case.stdio("suggest", req)["isError"]
                shutil.copyfile(Path(__file__).with_name("proposals.browser.js"), Path(tmp)/"proposals.js")
                cli("run-code", "--filename=proposals.js")
                assert case.post("owner/autocheck/read", {})["policy_rev"] == 5
                case.mode("off")
                case.harness.tool_ok("suggest",case.propose(request_id="p2",policy_rev=6))
                case.harness.tool_ok("suggest",case.propose(request_id="p3",policy_rev=6,
                    changes=[dict(text="新增第一条"),dict(text="新增第二条")]))
                shutil.copyfile(Path(__file__).with_name("proposals-off.browser.js"), Path(tmp)/"off.js")
                cli("run-code", "--filename=off.js")
                saved = case.post("owner/autocheck/read", {})
                assert saved["mode"] == "off" and saved["policy_rev"] == 7
                assert [r["id"] for r in saved["rules"][-2:]] == ["AC07","AC08"]
                case.totals(1, 1)
                case.mode()
                for i in range(100):
                    attempt = review_log.Attempt()
                    attempt.begin(dict(case.req, request_id=f"old-{i}"), case.project)
                    attempt.finish(case.base)
                answer = json.loads(DENY)
                answer["issues"].append(dict(rule_id="AC03", field="目的", reason="结论超过抽样范围",
                                             suggestion="请补充样本构成，" * 12))
                case.answer = json.dumps(answer, ensure_ascii=False)
                request = dict(case.req, request_id="forced", markdown="# 复核")
                case.submit("AUTOCHECK_REJECTED", request)
                case.submit(request=request, skip_autocheck=True,override_reason="已限定抽样范围")
                case.post("owner/autocheck/fallback", dict(enabled=True))
                case.status = 429
                case.submit(request_id="failure", markdown="# 故障")
                shutil.copyfile(Path(__file__).with_name("history.browser.js"), Path(tmp)/"history.js")
                cli("run-code", "--filename=history.js")
                case.totals(3, 3)
                cli("close")
                case.status = 200
                case.answer = lambda call: json.dumps(answer, ensure_ascii=False) if "抽样复测" in str(call) else ALLOW
                req = dict(op="edit", request_id="sample-"+"b"*80, project=case.project, items=[
                    dict(target="E001",rev=1,changes=dict(title="初步观察")),
                    dict(target="E002",rev=1,changes=dict(title="抽样复测")),
                    dict(target="E003",rev=1,changes=dict(occurred_at="未知"))])
                case.submit("AUTOCHECK_REJECTED",request=req)
                req["items"][1].update(skip_autocheck=True,override_reason="范围已注明")
                case.submit(request=req)
                case.totals(6, 6)
                shutil.copyfile(Path(__file__).with_name("batch-history.browser.js"), Path(tmp)/"batch.js")
                cli("open", f"http://127.0.0.1:{case.harness.port}/#records/E001", "--browser=chrome")
                cli("run-code", "--filename=batch.js")
                print("AutoCheck settings and history passed")
            finally:
                cli("close")
        finally:
            case.tearDown()
            case.doCleanups()


if __name__ == "__main__":
    main()
