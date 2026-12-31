"""Run with python -B -m tests.browser_charts and an installed playwright-cli + Chrome."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import uuid

from unittest.mock import patch


def dense(case):
    import json
    labels = [f"C{i}" for i in range(48)]
    charts = {
        "dense.bar": dict(categories=labels, series={"A":[10]*48,"B":[100 if i==1 else 11+i/10 for i in range(48)]}),
        "counts.histogram": dict(edges=list(range(49)), series={"A":[10]*48}),
        "boxes.boxplot": dict(categories=labels[:40], series={"A":[None if i==1 else [-2,0,1,3,4] for i in range(40)]}),
        "grid.heatmap": dict(rows=labels[:18],columns=labels,values=[
            [None if i==j==1 else i*48+j for j in range(48)] for i in range(18)]),
        "pieces.pie": dict(categories=["空","甲","乙","丙"],series={"A":[0,1,1,2]}),
        "ratio.pie": dict(categories=["甲","乙","丙"],series={"A":[1,2,3]}),
        "one.pie": dict(categories=["甲","乙"],series={"A":[0,1]}),
        "many.pie": dict(categories=["很长的类别"+x*12 for x in labels],series={"A":[1,2,3]*16}),
        "negative.bar": dict(categories=["长"*40,"乙","丙"],series={"A":[-2,0,None]})
    }
    files = {}
    for name, obj in charts.items():
        path = case.workspace/(name+".json")
        path.write_text(json.dumps(obj),encoding="utf8")
        files[path.name] = str(path)
    case.send("experiment", project=case.project, files=files,
              markdown="# 密集图表\n\n"+"\n\n".join(f"![{k}]({k})" for k in files))


def sandbox(case, cli, output):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from threading import Thread
    hits = []

    class Receiver(BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.path)
            self.send_response(204)
            self.end_headers()
        do_POST = do_GET

    with ThreadingHTTPServer(("127.0.0.1", 0), Receiver) as receiver:
        thread = Thread(target=receiver.serve_forever, daemon=True)
        thread.start()
        try:
            url = f"http://127.0.0.1:{receiver.server_port}/probe"
            source = """<!doctype html><html><head><style>body{background:yellow}</style></head>
<body><button id="count" onclick="this.textContent=++window.counter">0</button>
<button id="navigate" onclick="location.href='URL/self'">navigate</button>
<form action="URL/form"><button>send</button></form>
<img src="URL/image"><iframe src="URL/sub"></iframe><script src="URL/script"></script>
<script>
window.counter=0;
const chart=echarts.version;
const checks=[()=>parent.document,()=>document.cookie,()=>localStorage,()=>frameElement.ownerDocument,()=>eval('1')];
window.denied=checks.map(fn=>{try{fn();return false}catch{return true}});
fetch('URL/request').catch(()=>{});
document.forms[0].submit();
window.blocked=!open('URL/popup');
try{top.location='URL/top'}catch{}
</script></body></html>""".replace("URL", url)
            files = {"custom.html":source, "radar.html":case.tool("describe")["plugins"]["html"]["single"],
                     "bad.html":"<script>throw Error('fixture')</script>"}
            paths = {}
            for key, text in files.items():
                file = case.workspace/key
                file.write_bytes(text.encode())
                paths[key] = str(file)
            case.send("report", target="E002", rev=1, title="脚本隔离", files=paths,
                      markdown="\n\n".join(f"![{k}]({k})" for k in files))
            shutil.copyfile(Path(__file__).with_name("html.browser.js"), output/"html.js")
            cli("goto", f"http://127.0.0.1:{case.harness.port}/#records/E002")
            cli("run-code", "--filename=html.js")
            case.assertEqual((output/"radar.html").read_bytes(), files["radar.html"].encode())
            case.assertEqual(case.inbox(target="E002")[0]["anchor"]["path"], "radar.html")
            case.send("report", target="E002", item=1, rev=2, markdown="图表已移除")
            (output/"old.js").write_text("""async page=>{
              await page.reload();
              await page.locator('.q-changed').click({timeout:6000});
              await page.getByText('查看原版',{exact:true}).first().click({timeout:6000});
              const old=page.locator('dialog[open] [data-path="radar.html"]').last();
              await old.getByText('运行图表').click({timeout:6000});
              const canvas=old.frameLocator('iframe').locator('canvas');
              await canvas.waitFor({timeout:6000});
              if(!await canvas.evaluate(()=>echarts.getInstanceByDom(document.querySelector('#chart'))
                  .getOption().series[0].data[0].value.join()==='92,74,81'))throw Error('history');
            }""",encoding="utf8")
            cli("goto", f"http://127.0.0.1:{case.harness.port}/#records/E002")
            cli("run-code", "--filename=old.js")
            print("HTML sandbox, original bytes and historical chart passed")
        finally:
            receiver.shutdown()
            thread.join()
            case.assertEqual(hits, [])


def unified(case,cli,output):
    import json
    folder=case.old_root/"examples/charts"
    paths={"training.chart.json":str(folder/"figs/training.chart.json"),
           "panels.html":str(folder/"figs/panels.html"),"mixed.chart.json":str(folder/"figs/mixed.chart.json")}
    files={
      "dynamic.html":"""<div id="box" style="background:green;height:600px"><button onclick="box.style.height='90px'">short</button>
        <button onclick="box.style.height='760px'">tall</button></div>""",
      "fixed.html":"""<div style="position:relative;width:900px;height:650px">
        <button style="position:absolute;bottom:0;right:0" onclick="this.textContent='ok'">corner</button></div>""",
      "long.chart.json":json.dumps(dict(columns=2,sharex=True,plots=[dict(type="line",
          series={"T":[[i,i%77] for i in range(5000)]}) for _ in range(12)])),
      "numeric.chart.json":json.dumps(dict(sharex=True,plots=[
          dict(type="line",series={"A":[[0,1],[3,2]]}),
          dict(type="scatter",x="step",series={"B":[[1,4],[1,4],[4,8]]})])),
      "category.chart.json":json.dumps(dict(sharex=True,plots=[
          dict(type="bar",categories=["a","b"],series={"A":[1,2]}),
          dict(type="heatmap",x="类别",rows=["行"],columns=["a","b"],values=[[7,8]])])),
      "bins.chart.json":json.dumps(dict(sharex=True,plots=[dict(type="histogram",edges=[0,2,4],
          series=series) for series in ({"A":[1,2]},{"A":[3,4],"B":[5,6]})]))
    }
    for name,content in files.items():
        path=case.workspace/name
        path.write_text(content,encoding="utf8")
        paths[name]=str(path)
    keys=["training.chart.json","dynamic.html","fixed.html","panels.html","mixed.chart.json","numeric.chart.json",
          "category.chart.json","bins.chart.json","long.chart.json"]
    asset=case.send("asset",kind="环境",project=case.project,markdown="# 展示环境\n\n![展示](panel.html)",
                    files={"panel.html":paths["panels.html"]})
    record=case.send("experiment",project=case.project,markdown="# 联动演示\n\n@"+asset["id"]+"\n\n"+"\n\n".join(
        f"![{k}]({k})" for k in keys),files={k:paths[k] for k in keys})
    case.send("report",target=record["id"],title="测量",rev=1,markdown="![测量](nested.html)",
              files={"nested.html":paths["dynamic.html"]})
    shutil.copyfile(Path(__file__).with_name("unified.browser.js"),output/"unified.js")
    cli("goto",f"http://127.0.0.1:{case.harness.port}/#records/"+record["id"])
    cli("run-code","--filename=unified.js")
    case.assertIn("15.2",case.inbox(target=record["id"])[0]["chart_value"])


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
        dense(case)
        # Keep screenshots outside the checkout and use a dedicated profile when configured.
        output = Path(tempfile.mkdtemp(prefix="rb-charts-"))
        print(output)

        def cli(*args):
            result = subprocess.run([executable, session, *args], cwd=output, env=browser_env,
                                    capture_output=True, encoding="utf8", errors="replace", timeout=90)
            if "### Result" in result.stdout:
                print(result.stdout.split("### Result",1)[1].strip().splitlines()[0][:450])
            if result.returncode or "### Error" in result.stdout:
                raise RuntimeError(result.stdout + result.stderr)

        shutil.copyfile(Path(__file__).with_name("charts.browser.js"), output/"charts.js")
        profile = os.environ.get("RB_TEST_CHROME_PROFILE")
        cli("open", f"http://127.0.0.1:{case.harness.port}/#records/E001/R1", "--browser=chrome",
            *(["--profile=" + profile] if profile else []))
        try:
            cli("resize", "1400", "900")
            cli("run-code", "--filename=charts.js")
            questions = case.inbox()
            case.assertEqual(len(questions), 13)
            case.assertIn(1.25, [q["anchor"].get("value") for q in questions])
            case.assertTrue(all(q["item"] == 3 and q["rev"] == 5 for q in questions))
            case.assertEqual(sum("chart_value" in q for q in questions), 6, [q["anchor"] for q in questions])
            shutil.copyfile(Path(__file__).with_name("overview.browser.js"), output/"overview.js")
            cli("run-code", "--filename=overview.js")
            case.assertEqual((output/"saved.pie.json").read_bytes(), (case.workspace/"pieces.pie.json").read_bytes())
            comments = case.inbox(target="E002")
            case.assertEqual(sorted(q["anchor"]["index"] for q in comments), [0, 17, 47])
            sandbox(case, cli, output)
            unified(case, cli, output)
        finally:
            cli("close")
    finally:
        case.tearDown()
        case.doCleanups()


if __name__ == "__main__":
    main()
