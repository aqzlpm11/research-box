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
            doc,files=case.media(
                "\n\n验证集 **WER** 从 12.3% 降到 **10.8%**，其余配置保持不变。"
                "\n\n此前仅抽查了少量样本。\n\n|模型|得分|\n|---|---|\n|原始|82|"
                "\n\n<details><summary>补充证据</summary>\n\n~~~\nalpha=1.5\nbeta=7\n~~~\n\n</details>"
                "\n\n一共 10 组，重复验证后仍有差异，见[第一版](https://example.org/)。"
                "\n\n|甲|乙|未变|\n|---|---|---|\n|12|34|56|"
                "\n\n~~~\n12\n34\n56\n~~~"
                "\n\n[只改链接](https://example.org/before)"
                "\n\n测试结束。\n\n这一段将被移除。")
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
                changed=(doc.replace("原始中文","修订中文").replace("- 二","- 三")
                         .replace("10.8%", "10.2%").replace("仅抽查", "抽查").replace("|82|","|85|")
                         .replace("1.5","1.8").replace("10 组","12 组").replace("第一版","第二版")
                         .replace("仍有差异","仍有少量差异").replace("\n\n这一段将被移除。","")
                         .replace("|12|34|","|34|12|").replace("\n12\n34\n","\n34\n12\n")
                         .replace("/before)", "/after)"))
                case.send("edit",target="E001",rev=2,changes=dict(markdown=changed,files=files))
                case.send("run", occurred_at="未知",target="E001",rev=3,inputs=[case.environment()],state="进行中",markdown="# 新运行")
                shutil.copyfile(Path(__file__).with_name("reading.browser.js"),Path(tmp)/"reading.js")
                cli("run-code","--filename=reading.js")
                case.assertEqual((Path(tmp)/"old.html").read_bytes(),b"<p>old</p>")
                case.send("update",target="E001/R1",rev=4,state="完成",markdown="# 新运行\n\n已完成")
                run("""
                await page.getByText('标记已阅',{exact:true}).click();
                await page.getByText(/另有新进展/).waitFor();
                if(await page.locator('.read-ins,.read-del,.read-tag').count())throw Error('stale marks');
                await page.reload();
                await page.getByText(/第 4 版 → 第 5 版/).waitFor();
                const state=page.locator('.state .read-ins');
                if(await state.textContent()!=='完成')throw Error('wrong state');
                await page.getByRole('button',{name:'详细 Diff'}).click();
                await page.locator('.state .read-del[data-old="进行中"]').waitFor();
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

                report=("# 验证集结果\n\n"+"不变的上下文。"*400+"本轮沿用上次评测的 3200 条录音，保持分词方式、解码参数和评分脚本不变。"
                        "在包含长静音的样本中，词错误率从基线的 12.3% 降至 **10.8%**。"
                        "在其余样本中，短句的识别结果与基线基本一致。")
                case.send("report",target="E001/R1",rev=6,title="长静音评测",markdown=report)
                case.mark(7)
                case.send("report",target="E001/R1",rev=7,item=1,markdown=report.replace("10.8%","10.2%"))
                run("""
                await page.reload();
                await page.getByText('下一处').click();
                const report=page.locator('[id="E001/R1-report-1"] article');
                await report.waitFor();
                if((await report.locator('.read-ins').allTextContents()).join()!=='10.2%')
                  throw Error('unchanged report text highlighted');
                if(!await report.locator('.read-ins').evaluate(el=>el.getBoundingClientRect().top<innerHeight))
                  throw Error('navigation missed edit inside long paragraph');
                await page.setViewportSize({width:390,height:810});
                await page.getByRole('button',{name:'详细 Diff'}).click();
                await report.locator('.read-del[data-old="10.8%"]').waitFor();
                if(await report.evaluate(el=>el.scrollWidth>el.clientWidth))throw Error('narrow report overflow');
                await page.getByText('标记已阅',{exact:true}).click();
                await page.locator('.read-status').getByText('已阅',{exact:true}).waitFor();
                if(await report.locator('.read-ins,.read-del').count()||!await report.isVisible())
                  throw Error('marking as read changed the report');
                """)
                case.assertEqual(case.file.read_text(),'{"E001":8,"E002":1}')
                print("Reading modes, reports, media, stale page and frozen batch passed")
            finally:
                cli("close")
        finally:
            case.tearDown()
            case.doCleanups()


if __name__ == "__main__":
    main()
