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
    def test_supplement_attachment(self):
        self.open_project()
        h = self.harness
        asset = self.environment()["ref"]
        h.owner("attach_skill", target=asset, rev=1, name="测试", location="https://example.invalid/demo.git")
        path = self.workspace / "test.txt"
        req = dict(target=asset, name="手册", type="document", location=str(path), path="docs")
        with patch("src.research_box.report_files.local_file", side_effect=AssertionError):
            self.send("attach", rev=2, description="旧说明", **req)
            self.send("attach", rev=3, save=False, **dict(req, location="remote:/path"))
        path.write_bytes(b"original")
        self.reject("INVALID_FIELD", op="attach", rev=4, save=True, description="不同", **req)
        receipt = self.send("attach", rev=4, save=True, **req)
        self.assertEqual((receipt["item"], receipt["saved"]), (2, True))
        self.reject("DUPLICATE", op="attach", rev=5, save=True, **req)
        h.owner("withdraw_skill", target=asset, rev=5, item=1)
        path.write_bytes(b"changed")
        def read(rev, item):
            return h.tool_ok("show", dict(id=asset, rev=rev, item=item))[0]
        self.assertFalse(read(4, 2)["saved"])
        self.assertEqual(read(5, 2)["text"], "original")
        self.assertEqual(read(6, 1)["description"], "旧说明")
        self.assertFalse(read(6, 2)["saved"])
        self.assertEqual(h.tool_ok("show", dict(id=asset))[0]["attachments"][0]["item"], 1)
        self.send("delete", target=asset, rev=6)
        self.assertEqual(read(7, 1)["text"], "original")
        self.send("restore", target=asset, rev=7)
        self.assertEqual(read(8, 1)["text"], "original")

    def test_attachment_guardrails(self):
        self.open_project()
        self.send("experiment", project=self.project, title="实验")
        path = self.workspace / "x.html"
        data = b"<script>alert(1)</script>"
        path.write_bytes(data)
        req = dict(op="attach", rev=1, name="测试", type="image", location=str(path), target="E001", save=True)
        for value in (None, 1, "true"):
            self.reject("INVALID_FIELD", **dict(req, save=value))
        for loc in (self.workspace, "https://example.invalid/test", "relative"):
            self.reject("INVALID_FIELD", **dict(req, location=str(loc)))
        self.reject("FORBIDDEN", **dict(req, location=str(self.storage / rb.LOG)))
        with patch.dict(os.environ, RESEARCH_BOX_IMPORT_DIR=str(self.root)):
            self.reject("FORBIDDEN", **req)
        with patch("src.research_box.report_files.IMAGE_LIMIT", 2):
            self.reject("INVALID_FIELD", **req)
        with patch("src.research_box.report_files.stat.S_ISLNK", return_value=True):
            self.reject("INVALID_FIELD", **req)
        with patch("src.research_box.commands.atomic", side_effect=OSError):
            self.assertTrue(self.harness.tool_call("submit", dict(req, request_id="failed"))[1])
        h = self.harness
        result = h.tool_ok("submit", dict(req, request_id="ok"))[0]
        self.assertIn("仅可下载", result["warning"])
        url = "/api/attachment?id=E001&rev=2&item=1"
        self.assertNotEqual(h.request("GET", url+"&preview=1")[0], 200)
        blob, = (self.storage / "images").iterdir()
        blob.write_bytes(b"x"*len(data))
        self.reject("STORE_CONFLICT", **dict(req, rev=2, type="other"))
        for missing in (False, True):
            if missing:
                blob.unlink()
            self.assertFalse(h.tool_ok("show", dict(id="E001"))[0]["attachments"][0]["file"]["available"])
            self.assertTrue(h.tool_call("show", dict(id="E001", item=1, rev=2))[1])
            self.assertNotEqual(h.request("GET", url)[0], 200)

    def test_attachment_handoff(self):
        self.open_project()
        self.send("experiment", project=self.project, markdown="# 实验")
        run = self.send("run", occurred_at="未知", inputs=[self.environment()], target="E001", rev=1, markdown="# 运行")["id"]
        source = self.workspace / "source"
        source.mkdir()
        png = self.fixture_image(source / "原 图.png", "blue")
        csv = ("数据,测试\r\n" * 1300).encode()
        pdf = b"%PDF-" + bytes(range(256))*225
        files = {"原 图.png": png, "表.csv": csv, "文档.pdf": pdf, "空.txt": b""}
        self.send("report", target=run, rev=2, title="文章", markdown="# 不串件")
        h = self.harness
        self.copy_runtime()

        def stdio(name, args):
            msg = dict(jsonrpc="2.0", method="tools/call", id=1, params=dict(name=name, arguments=args))
            proc = subprocess.run([sys.executable, "-B", str(self.root / "service.py"), "--stdio"],
                                  input=rb.dump(msg)+"\n", cwd=self.workspace, encoding="utf-8",
                                  capture_output=True, check=True, timeout=20)
            return json.loads(proc.stdout)["result"]

        for i, (name, content) in enumerate(files.items(), 2):
            path = source / name
            path.write_bytes(content)
            req = dict(op="attach", target=run, rev=i+1, name=name, type="other", location=str(path),
                       save=True, request_id=f"file{i}")
            result = stdio("submit", req)["structuredContent"] if i == 2 else h.tool_ok("submit", req)[0]
            self.assertEqual((result["saved"], result["item"], result["rev"]), (True, i, i+2))
        h.close()
        self.thread.join(timeout=3)
        shutil.rmtree(source)
        self.start_server()
        h = self.harness
        self.assertEqual(h.tool_ok("submit", req)[0], result)
        self.assertTrue(h.tool_call("submit", dict(req, save=False))[1])
        directory = h.tool_ok("show", dict(id=run))[0]
        self.assertNotIn("digest", rb.dump(directory))
        self.assertNotIn("base64", rb.dump(directory))
        self.assertEqual(directory, stdio("show", dict(id=run))["structuredContent"])
        for show in (lambda args: h.rpc("tools/call", dict(name="show", arguments=args))["result"],
                     lambda args: stdio("show", args)):
            def page(item, **kwargs):
                return show(dict(id=run, rev=7, item=item, **kwargs))
            self.assertEqual(base64.b64decode(page(2)["content"][1]["data"]), png)
            self.assertIn("raw", page(4)["structuredContent"]["next"])
            for item, raw, expected in [(3, False, csv), (4, True, pdf), (2, True, png), (5, True, b"")]:
                data, offset = b"", 0
                while True:
                    block = page(item, raw=raw, offset=offset)["structuredContent"]
                    self.assertEqual(block["offset"], offset)
                    data += base64.b64decode(block["base64"]) if raw else block["text"].encode()
                    if not block["has_more"]:
                        break
                    self.assertGreater(block["next_offset"], offset)
                    offset = block["next_offset"]
                self.assertEqual(data, expected)
        for extra in [dict(item=2), dict(item=3, rev=7, offset=99999), dict(item=2, rev=7, offset=-1),
                      dict(item=2, rev=7, raw=1), dict(item=2, rev=7, file="a"), dict(item=1, raw=True, rev=7),
                      dict(item=2, rev=7, image="test"), dict(item=3, rev=7, project="别处"),
                      dict(item=4, rev=7, limit=1), dict(item=2, rev=3), dict(item=10, rev=7)]:
            self.assertTrue(h.tool_call("show", dict(id=run, **extra))[1], extra)
        self.assertEqual(h.tool_ok("show", dict(id=run, item=1))[0]["markdown"], "# 不串件")
        for item, original in enumerate(files.values(), 2):
            url = f"/api/attachment?id=E001%2FR1&rev=7&item={item}"
            status, headers, payload = h.request("GET", url, binary=True)
            self.assertEqual((status, payload), (200, original))
            self.assertIn("filename*=", dict(headers)["Content-Disposition"])
            self.assertEqual(h.request("GET", url+"&preview=1")[0] == 200, item == 2)
            for suffix in ("&path=x", "&preview=2", "&item=1", "&raw=true"):
                self.assertNotEqual(h.request("GET", url+suffix)[0], 200)

    def test_moved_attachment(self):
        self.open_project()
        for title in ("实验", "新归属"):
            self.send("experiment", project=self.project, title=title)
        first = self.send("run", occurred_at="未知", inputs=[self.environment()], target="E001", rev=1, title="运行")["id"]
        path = self.workspace / "figure.png"
        self.fixture_image(path, "green")
        self.send("report", target=first, rev=2, title="图文", markdown="![图](figure.png)", images={path.name: str(path)})
        self.send("attach", target=first, rev=3, name="图片", type="image", save=True, location=str(path))
        self.assertEqual(len(list((self.storage / "images").iterdir())), 1)
        path.unlink()
        new = self.send("edit", target=first, rev=4, changes=dict(parent="E002", parent_rev=1))["id"]
        self.send("delete", target=new, rev=2)
        self.send("restore", target=new, rev=3)
        for key, rev in [(first, 4), (new, 2), (new, 3), (new, 4)]:
            args = dict(id=key, rev=rev)
            attachment = self.harness.tool_ok("show", dict(args, item=2, raw=True))[0]
            report = self.harness.rpc("tools/call", dict(name="show", arguments=dict(args, item=1, image=path.name)))
            self.assertEqual(report["result"]["content"][1]["data"], attachment["base64"])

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
        self.send("run", occurred_at="未知", inputs=[self.environment()], target="E001", rev=1, markdown="# 运行\n\n![对照](figs/loss.png)",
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
