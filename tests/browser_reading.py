"""Owner reading in temporary Chrome and a disposable library."""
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
    session = "-s=reading" + uuid.uuid4().hex[:10]
    with tempfile.TemporaryDirectory() as tmp, patch.dict(
            os.environ, HOME=tmp, USERPROFILE=tmp, RESEARCH_BOX_DATA_DIR="", RESEARCH_BOX_IMPORT_DIR=""):
        from .test_reading import Reading
        case = Reading()
        case.setUp()

        def cli(*args):
            p = subprocess.run([executable, session, *args], cwd=tmp, env=env, timeout=90,
                               capture_output=True, encoding="utf8", errors="replace")
            if p.returncode or "### Error" in p.stdout:
                raise RuntimeError(p.stdout + p.stderr)

        try:
            doc,files=case.media()
            case.send("experiment",project=case.project,markdown="# 另一个")
            url=f"http://127.0.0.1:{case.harness.port}/#records/E001"
            cli("open",url,"--browser=chrome")
            def run(js):
                (Path(tmp)/"check.js").write_text("async page=>{page.setDefaultTimeout(5000);"+js+"}",encoding="utf8")
                cli("run-code","--filename=check.js")
            try:
                run("""
                await page.getByText('仅看未阅 2').waitFor();
                const order=page.locator('#order');
                if(await order.inputValue()!=='recent')throw Error('initial order');
                for(const [value,first] of [['id-asc','E001'],['id-desc','E002']]){
                  await order.selectOption(value);
                  await page.reload();
                  const row=page.locator('#list tr[data-record]').first();
                  if(await row.getAttribute('data-record')!==first||await order.inputValue()!==value)
                    throw Error('lost experiment order '+value);
                }
                await order.selectOption('recent');
                if(await page.locator('.read-tag').count())throw Error('first');
                await page.getByText('标记已阅',{exact:true}).click();
                await page.getByText('仅看未阅 1').waitFor();
                """)
                case.assertEqual(case.file.read_text(),'{"E001":2}')
                (case.workspace/"c.html").write_bytes(b"<p>new</p>")
                case.send("edit",target="E001",rev=2,changes=dict(
                    markdown=doc.replace("原始中文","修订中文").replace("- 二","- 三"),files=files))
                case.send("run",target="E001",rev=3,inputs=[case.environment()],state="进行中",markdown="# 新运行")
                shutil.copyfile(Path(__file__).with_name("reading.browser.js"),Path(tmp)/"reading.js")
                cli("run-code","--filename=reading.js")
                case.assertEqual((Path(tmp)/"old.html").read_bytes(),b"<p>old</p>")
                case.send("update",target="E001/R1",rev=4,state="完成",markdown="# 新运行\n\n已完成")
                run("""
                await page.getByText('标记已阅',{exact:true}).click();
                await page.getByText(/另有新进展/).waitFor();
                await page.reload();
                await page.getByText(/第 4 版 → 第 5 版/).waitFor();
                await page.locator('.read-tag[data-label*="进行中"]').waitFor({state:'attached'});
                await page.getByText('全部标为已阅').click();
                """)
                case.send("experiment",project=case.project,markdown="# 后来新增")
                case.send("attach",target="E001",rev=5,name="新增",type="other",location="本机")
                run("""
                await page.getByText('确认已阅',{exact:true}).click();
                await page.getByText(/仍有更新 1 项/).waitFor();
                await page.reload();
                await page.getByText('仅看未阅 2').click();
                if(await page.locator('#list tr[data-record]').count()!==2)throw Error('filter');
                await page.getByText('标记已阅',{exact:true}).click();
                await page.getByText('仅看未阅 1').waitFor();
                await page.locator('#E001-body').waitFor();
                """)
                case.assertEqual(case.file.read_text(),'{"E001":6,"E002":1}')
                print("First read, cumulative changes, media, stale page and frozen batch passed")
            finally:
                cli("close")
        finally:
            case.tearDown()
            case.doCleanups()


if __name__ == "__main__":
    main()
