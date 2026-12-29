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
            case.assertEqual(len(questions), 13)
            case.assertIn(1.25, [q["anchor"].get("value") for q in questions])
            case.assertTrue(all(q["item"] == 3 and q["rev"] == 5 for q in questions))
            case.assertEqual(sum("chart_value" in q for q in questions), 6, [q["anchor"] for q in questions])
            shutil.copyfile(Path(__file__).with_name("overview.browser.js"), output/"overview.js")
            cli("run-code", "--filename=overview.js")
            case.assertEqual((output/"saved.pie.json").read_bytes(), (case.workspace/"pieces.pie.json").read_bytes())
            comments = case.inbox(target="E002")
            case.assertEqual(sorted(q["anchor"]["index"] for q in comments), [0, 17, 47])
        finally:
            cli("close")
    finally:
        case.tearDown()
        case.doCleanups()


if __name__ == "__main__":
    main()
