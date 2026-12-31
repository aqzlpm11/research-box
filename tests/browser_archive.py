"""Exercise archiving in a disposable library with a dedicated Playwright profile."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from unittest.mock import patch

from src.research_box import reading
from .browser_assets import open_offline
from .service_fixture import ServiceFixture


def main():
    executable = shutil.which("playwright-cli")
    profile = os.environ["RB_TEST_CHROME_PROFILE"]
    env = os.environ.copy()
    with tempfile.TemporaryDirectory() as tmp, patch.dict(
            os.environ, HOME=tmp, USERPROFILE=tmp, RESEARCH_BOX_DATA_DIR="", RESEARCH_BOX_IMPORT_DIR=""):
        case = ServiceFixture()
        case.setUp()

        def cli(*args):
            result = subprocess.run([executable, "-s=rbarchive", *args], cwd=tmp, env=env,
                                    timeout=90, capture_output=True, encoding="utf8", errors="replace")
            if result.returncode or "### Error" in result.stdout:
                raise RuntimeError(result.stdout + result.stderr)

        def run(js):
            (Path(tmp)/"check.js").write_text("async page=>{page.setDefaultTimeout(5000);" + js + "}", encoding="utf8")
            cli("run-code", "--filename=check.js")

        try:
            case.open_project()
            env_input = case.environment()
            case.send("experiment", project=case.project, markdown="# 归档测试")
            case.send("run", target="E001", rev=1, title="测量", inputs=[env_input])
            target = "E001/R1"
            case.send("attach", target=target, rev=2, name="说明", type="document", location="lab:/note")
            chart = case.workspace / "chart.html"
            chart.write_text("<p>临时图</p>", encoding="utf8")
            reading.html_mode(dict(auto=True))
            case.send("report", target=target, rev=3, title="证据", markdown="唯一归档词\n\n![图](chart.html)",
                      files={"chart.html": str(chart)})
            case.send("attach", target=target, rev=4, name="图稿", type="image", location="lab:/image")
            case.send("attach", target="A001", rev=1, name="测试附件", type="script", location="lab:/sample")
            url = f"http://127.0.0.1:{case.harness.port}/#records/{target}"
            cli("open", url, "--browser=chrome", "--profile=" + profile)
            try:
                run("""
                await page.getByText('标记已阅',{exact:true}).click();
                await page.getByText('仅看未阅 0').waitFor();
                const action=(n,mode)=>page.locator('[data-archive-action="'+mode+'"][data-item="'+n+'"]');
                const group=page.locator('details.archive-group');
                for(const n of [1,2,3]){
                  await action(n,'archive').click();
                  await page.getByText('已归档（'+n+'）',{exact:true}).waitFor();
                  if(await group.evaluate(el=>el.open))throw Error('group expanded');
                }
                if(await group.locator('iframe').count())throw Error('closed group ran HTML');
                await page.getByText('下一处',{exact:true}).click();
                await group.locator('details[open][data-item="1"]').waitFor();
                await page.locator('#query').fill('唯一归档词');
                if(await page.locator('.hit').count())throw Error('default search');
                await page.locator('#include-archived').check();
                await page.locator('.hit[data-item="2"][data-archived]').click();
                await group.getByText('唯一归档词',{exact:true}).waitFor();
                await group.locator('iframe').waitFor();
                await group.locator(':scope > summary').click();
                await group.locator('iframe').waitFor({state:'detached'});
                await page.reload();
                await group.getByText('唯一归档词',{exact:true}).waitFor();
                await page.getByText('报告历史',{exact:true}).click();
                const dialog=page.locator('dialog[open]');
                await dialog.getByText(/已归档/).waitFor();
                if(await dialog.locator('[data-archive-action]').count())throw Error('history writable');
                await page.keyboard.press('Escape');
                await action(2,'restore').click();
                await page.getByText('已归档（2）',{exact:true}).waitFor();
                await action(2,'archive').waitFor();
                await page.goto(page.url().split('#')[0]+'#records/A001');
                await action(1,'archive').click();
                await page.getByText('已归档（1）',{exact:true}).click();
                await action(1,'restore').click();
                await action(1,'archive').waitFor();
                """)
                current = case.harness.tool_ok("show", dict(id=target))[0]
                case.assertEqual([a["item"] for a in current["attachments"]], [2])
                case.assertEqual(current["archived_count"], 2)
                open_offline(cli, (case.storage/"index.html").read_text(encoding="utf8"), target)
                run("""
                await page.getByText('已归档（2）',{exact:true}).waitFor();
                if(await page.locator('[data-archive-action]').count())throw Error('offline writable');
                await page.locator('#query').fill('说明');
                await page.locator('#include-archived').check();
                await page.locator('.hit[data-item="1"][data-archived]').click();
                await page.locator('details.archive-group[open] details[open][data-item="1"]').waitFor();
                """)
            finally:
                cli("close")
        finally:
            case.tearDown()
            case.doCleanups()


if __name__ == "__main__":
    main()
