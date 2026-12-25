"""Report imports, attachments, images and transport limits."""
import base64
import json
import os
import shutil
import subprocess
import sys
from unittest.mock import patch

import rb
from .service_fixture import ServiceFixture


class ReportTests(ServiceFixture):
    def test_report_references(self):
        self.open_project()
        h = self.harness
        self.send("asset", kind="环境", title="环境")
        self.send("experiment", project=self.project, markdown="# 实验")
        self.send("attach", target="E001", rev=1, type="image", name="图", location="x.png")
        self.send("report", target="E001", rev=2, title="正文", markdown="@A001 @A001")
        self.send("report", target="E001", rev=3, title="摘要", summary="@A001", markdown="@A001")
        def incoming():
            return h.tool_ok("show", dict(id="A001"))[0]["relations"]["incoming"]
        self.assertEqual(incoming(), [dict(ref="E001", kind="report", item=i, title=t)
                                      for i, t in [(2, "正文"), (3, "摘要")]])
        self.send("report", target="E001", rev=4, item=2, markdown="无引用")
        self.assertEqual([e["item"] for e in incoming()], [3])
        h.owner("project", project="乙")
        self.send("asset", kind="环境", project="乙", title="环境")
        self.reject("INVALID_FIELD", op="report", target="E001", item=2, rev=5, markdown="@A002")

    def test_large_report_edit(self):
        self.open_project()
        h = self.harness
        self.send("experiment", project=self.project, markdown="# 实验")
        draft = self.workspace / "large.md"
        text = "中文段落\n" * 11000
        draft.write_bytes(text.encode())
        self.send("report", target="E001", rev=1, title="大报告", location=str(draft), save=True)
        headers = {"Origin": f"http://127.0.0.1:{h.port}", "Cookie": h.cookie}
        web = dict(op="report", target="E001", rev=2, item=1, request_id="web", markdown=text+"改")
        self.assertEqual(h.json_request("POST", "/api/submit", web, headers)[0], 200)
        req = dict(web, rev=3, request_id="rpc", markdown=text+"再改")
        receipt = h.tool_ok("submit", req)[0]
        self.copy_runtime()
        call = dict(jsonrpc="2.0", method="tools/call", id=1, params=dict(name="submit", arguments=req))
        proc = subprocess.run([sys.executable, "-B", str(self.root / "service.py"), "--stdio"],
                              input=json.dumps(call)+"\n", cwd=self.workspace, encoding="utf-8", timeout=20,
                              capture_output=True, check=True)
        self.assertEqual(json.loads(proc.stdout)["result"]["structuredContent"], receipt)
        self.assertEqual(h.tool_ok("show", dict(id="E001", item=1))[0]["markdown"], req["markdown"])
        for change in (dict(markdown="字"*350000), dict(title=text)):
            bad = dict(web, rev=4, request_id="large", **change)
            self.assertEqual(h.json_request("POST", "/api/submit", bad, headers)[0], 400)
        self.assertEqual(h.tool_ok("show", dict(id="E001"))[0]["rev"], 4)

    def test_report_handoff(self):
        self.open_project()
        source = self.workspace / "original"
        (source / "figs").mkdir(parents=True)
        name = "figs/loss.png"
        red = self.fixture_image(source / name, "red")
        blue = self.fixture_image(source / "figs/b.webp", "blue", "WEBP")
        self.fixture_image(source / "unused.png", "green")
        text = ("# 对照\r\n\r\n第八轮回升。\r\n\r\n![损失](figs/loss.png)\r\n\r\n![错误][b]\r\n"
                "\r\n[b]: figs/b.webp\r\n\r\n![再次](figs/loss.png)\r\n\r\n"
                "[表格](results.csv) \x60![不读](bad.png)\x60\r\n\r\n~~~\r\n![不读](missing.png)\r\n~~~\r\n"
                '<img src="other.png">')
        draft = source / "report.md"
        draft.write_bytes(text.encode())
        run = "E001/R1"
        self.send("experiment", project=self.project, markdown="# 问题")
        self.send("run", inputs=[self.environment()], target="E001", rev=1, markdown="# 运行\n\n![对照](figs/loss.png)",
                  images={name: str(source / "figs/b.webp")}, state="进行中")
        self.send("attach", target=run, rev=2, type="image", name="只登记", location="example.png")
        self.send("report", target=run, rev=3, title="外部", location="lab:/report")
        req = dict(op="report", request_id="import", target=run, rev=4, title="对照", location=str(draft), save=True)
        receipt = self.harness.tool_ok("submit", req)[0]
        self.assertEqual((receipt["item"], receipt["rev"], receipt["saved_images"]), (3, 5, 2))
        self.assertEqual(draft.read_bytes(), text.encode())
        self.assertEqual(len(list((rb.data_dir() / "images").iterdir())), 2)
        self.harness.close()
        self.thread.join(timeout=3)
        shutil.rmtree(source)
        self.start_server()
        h = self.harness
        self.assertEqual(h.tool_ok("submit", req)[0], receipt)
        directory = h.tool_ok("show", dict(id=run))[0]
        self.assertEqual([(a["item"], a["saved"]) for a in directory["attachments"]], [(1, False), (2, False), (3, True)])
        self.assertNotIn("第八轮", rb.dump(directory))
        self.assertNotIn("digest", rb.dump(directory))
        self.assertFalse(h.tool_ok("show", dict(id=run, item=2))[0]["saved"])
        query = dict(id=run, item=3, rev=5)
        doc = h.tool_ok("show", query)[0]
        self.assertEqual(doc["markdown"], text)
        self.assertEqual([i["path"] for i in doc["images"]], [name, "figs/b.webp"])
        self.assertEqual(doc["images"][0]["alt"], "损失")
        self.assertTrue(all(i["available"] for i in doc["images"]))

        def fetch(**args):
            result = h.rpc("tools/call", dict(name="show", arguments=dict(id=run, image=name, **args)))["result"]
            self.assertEqual([b["type"] for b in result["content"]], ["text", "image"])
            self.assertNotIn("data", result["structuredContent"])
            return base64.b64decode(result["content"][1]["data"], validate=True)

        self.assertEqual(fetch(rev=5), blue)
        self.assertEqual(fetch(item=3, rev=5), red)
        self.copy_runtime()
        call = dict(jsonrpc="2.0", method="tools/call", id=1, params=dict(name="show", arguments=dict(query, image=name)))
        proc = subprocess.run([sys.executable, "-B", str(self.root / "service.py"), "--stdio"],
                              input=rb.dump(call) + "\n", cwd=self.workspace, encoding="utf-8", timeout=10,
                              capture_output=True, check=True)
        block = json.loads(proc.stdout)["result"]["content"][1]
        self.assertEqual(block, dict(type="image", mimeType="image/png", data=base64.b64encode(red).decode()))
        changed = text.replace("第八轮", "第九轮")
        self.send("report", target=run, item=3, rev=5, markdown=changed)
        replacement = self.workspace / "new.jpg"
        yellow = self.fixture_image(replacement, "yellow", "JPEG")
        self.send("report", target=run, item=3, rev=6, images={name: str(replacement)})
        for rev, expected in ((5, red), (6, red), (7, yellow)):
            self.assertEqual(fetch(item=3, rev=rev), expected)
            self.assertEqual(h.tool_ok("show", dict(query, rev=rev))[0]["markdown"], text if rev == 5 else changed)
        self.send("report", target=run, item=3, rev=7, markdown=changed + "\n\n![新](new.jpg)",
                  images={"new.jpg": str(replacement)})
        self.send("report", target=run, item=3, rev=8, markdown="只保留 ![新](new.jpg)")
        self.assertTrue(h.tool_call("show", dict(query, rev=9, image=name))[1])
        self.assertEqual(fetch(item=3, rev=8), yellow)
        self.send("report", target=run, rev=9, title="另一篇", markdown="![图](figs/loss.png)",
                  images={name: str(replacement)})
        self.assertEqual(fetch(item=4, rev=10), yellow)
        self.assertEqual(fetch(rev=10), blue)
        self.send("update", target=run, rev=10, images={name: str(replacement)})
        self.assertEqual(fetch(rev=11), yellow)
        self.send("report", target=run, item=2, rev=11, markdown="已补存")
        self.assertFalse(h.tool_ok("show", dict(id=run, item=2, rev=11))[0]["saved"])
        self.assertTrue(h.tool_ok("show", dict(id=run, item=2))[0]["saved"])
        self.assertNotIn(base64.b64encode(red).decode(), rb.read(rb.data_dir() / rb.LOG))
        self.assertNotIn(base64.b64encode(red).decode(), rb.read(rb.data_dir() / "index.html"))
        self.assertEqual(len(h.tool_ok("show", dict(id=run))[0]["attachments"]), 4)

    def test_report_reimport_and_limits(self):
        self.open_project()
        self.send("experiment", project=self.project, markdown="# 本机导入")
        folder = self.workspace / "import"
        folder.mkdir()
        image = folder / "curve.png"
        draft = folder / "draft.md"
        draft.write_text("![图](curve.png)", encoding="utf-8")
        self.fixture_image(image, "green")
        req = dict(target="E001", location=str(draft), save=True)
        with patch.dict(os.environ, RESEARCH_BOX_IMPORT_DIR=str(self.root)):
            self.reject("FORBIDDEN", op="report", title="样例", rev=1, **req)
        with patch.dict(os.environ, RESEARCH_BOX_IMPORT_DIR=str(folder)):
            self.send("report", rev=1, title="样例", **req)
        self.fixture_image(image, "red")
        self.send("report", rev=2, item=1, summary="修正摘要", target="E001")
        self.send("report", rev=3, item=1, **req)
        h = self.harness
        def get(rev):
            return h.rpc("tools/call", dict(name="show", arguments=dict(
                id="E001", item=1, rev=rev, image="curve.png")))["result"]["content"][1]["data"]
        self.assertEqual(get(2), get(3))
        self.assertNotEqual(get(2), get(4))
        self.assertEqual(h.tool_ok("show", dict(id="E001", item=1))[0]["summary"], "修正摘要")
        with patch("src.research_box.report_files.IMAGE_LIMIT", 10):
            self.reject("INVALID_FIELD", op="report", rev=4, item=1, **req)
        draft.write_text("![越界](../curve.png)", encoding="utf-8")
        self.reject("INVALID_FIELD", op="report", rev=4, item=1, **req)
        self.assertTrue(h.tool_call("show", dict(id="E001", item=1, image="curve.png"))[1])
        self.assertTrue(h.tool_call("show", dict(id="E001", item=1, rev=4, image=str(image)))[1])
        self.assertEqual(h.tool_ok("show", dict(id="E001"))[0]["rev"], 4)

    def test_disclosure_images(self):
        self.open_project()
        source = self.workspace / "chart.png"
        self.fixture_image(source, "blue")
        body = ("# 折叠内容\n\n<details><summary>结果</summary>![曲线](chart.png)</details>\n\n"
                "<details open>\n<summary>代码</summary>\n~~~\n![示例](missing.png)\n~~~\n</details>\n\n"
                "<pre>\n<details><summary>示例</summary>![示例](other.png)</details>\n</pre>")
        self.send("experiment", project=self.project, markdown=body, images={"chart.png": str(source)})
        source.unlink()
        self.send("edit", target="E001", rev=1, changes=dict(markdown=body.replace("结果", "对照结果")))
        doc = self.harness.tool_ok("show", dict(id="E001"))[0]
        self.assertEqual(doc["markdown"], body.replace("结果", "对照结果"))
        self.assertEqual([item["path"] for item in doc["images"]], ["chart.png"])

    def test_document_images_rejections(self):
        self.open_project()
        image = self.workspace / "valid.png"
        self.fixture_image(image, "red")
        bad = self.workspace / "bad.png"
        bad.write_bytes(b"not a PNG")
        self.send("experiment", project=self.project, markdown="# 初版")
        entry = dict(op="report", target="E001", rev=1, title="导入")
        for name in ["../a.png", "a/%2e%2e/b.png", "https://example.invalid/a", image.as_uri(),
                     "data:image/png;base64,xx", "a.png"]:
            self.reject("INVALID_FIELD", **entry, markdown="![图](" + name + ")")
        for path in (bad, "relative.png", self.workspace / "missing.png"):
            self.reject("INVALID_FIELD", **entry, markdown="![图](a.png)", images={"a.png": str(path)})
        self.reject("INVALID_FIELD", **entry, markdown="只写文字", images={"unused.png": str(image)})
        self.reject("INVALID_FIELD", **entry, markdown="正文", location=str(image))
        with patch("src.research_box.report_files.local_file", side_effect=AssertionError("too early")):
            self.reject("INVALID_FIELD", **entry, item=42, location="none.md", save=True)
            self.reject("REV_CONFLICT", **dict(entry, rev=2), location="none.md", save=True)
        self.assertFalse((rb.data_dir() / "images").exists())
        self.send("edit", target="E001", rev=1, changes=dict(markdown="# 初版\n![图](a.png)", images={"a.png": str(image)}))
        self.send("asset", kind="环境", markdown="# 环境\n![图](a.png)", images={"a.png": str(image)})
        self.send("edit", target="A001", rev=1, changes=dict(markdown="# 环境\n![改图注](a.png)"))
        self.assertEqual(self.harness.tool_ok("show", dict(id="A001"))[0]["images"][0]["alt"], "改图注")
        next((rb.data_dir() / "images").iterdir()).unlink()
        self.assertFalse(self.harness.tool_ok("show", dict(id="E001"))[0]["images"][0]["available"])
        self.assertTrue(self.harness.tool_call("show", dict(id="E001", rev=2, image="a.png"))[1])
