"""Temporary library acceptance for line charts and owner-only page questions."""
import hashlib
import json
import shutil
import subprocess
import sys
from unittest.mock import patch

import rb
from src.research_box import autocheck, report_files
from .service_fixture import ServiceFixture

CURVE = {"x": "step", "y": "Loss", "series": {
    "基线": [[0, 2.40], [500, 1.25], [1000, 0.91], [1500, 0.92]],
    "增强": [[0, 2.38], [400, 1.32], [1000, 0.84], [1500, 0.88]]}}
PATH = "figs/valid.line.json"
DOC = """# 验证集对照

增强组在**全量**[测试集](https://example.invalid)上更好。

![验证集 Loss](figs/valid.line.json)

|模型|实测|
|---|---|
|增强|0.84|

![样本](figs/img.png)
"""


class LineQuestions(ServiceFixture):
    def setUp(self):
        super().setUp()
        self.prepare_run()

    def prepare_run(self):
        self.open_project()
        env = self.environment()
        self.send("experiment", project=self.project, markdown="# 验证集对照实验\n\n同一验证集、同一计算口径。")
        self.send("run", occurred_at="未知", rev=1, target="E001", inputs=[env], state="进行中", markdown="# 训练记录")
        self.run_id = "E001/R1"
        self.source = self.workspace / "source"
        (self.source / "figs").mkdir(parents=True)
        self.file = self.source / PATH
        self.file.write_bytes(rb.dump(CURVE).encode())
        self.image = self.source / "figs/img.png"
        self.fixture_image(self.image, "blue")
        self.doc = self.source / "report.md"
        self.doc.write_bytes(DOC.encode())
        self.send("report", target=self.run_id, title="验证集对照", location=str(self.doc), save=True, rev=2)
        self.where = dict(id=self.run_id, item=1, rev=3)
        self.anchor = dict(kind="line", metric="Loss", path=PATH, series="增强", axis="step", x=1000, value=0.84)
        self.req = dict(request_id="q1", project=self.project, target=self.run_id, rev=3, item=1,
                        anchor=self.anchor, question="这个点用的是什么验证集？")

    def post(self, action="add", status=200, **body):
        h = self.harness
        result = h.json_request("POST", "/api/owner/questions/"+action, body or self.req,
                                {"Origin": f"http://127.0.0.1:{h.port}", "Cookie": h.cookie})
        self.assertEqual(result[0], status, result[2])
        return result[2]

    def tool(self, name="show", **args):
        return self.harness.tool_ok(name, args)[0]

    def inbox(self, **args):
        return self.tool("inbox", kind="question", **args)["questions"]

    def stdio(self, name, **args):
        self.copy_runtime()
        call = dict(jsonrpc="2.0", method="tools/call", params=dict(name=name, arguments=args), id=1)
        proc = subprocess.run([sys.executable, "-B", str(self.root / "service.py"), "--stdio"],
                              input=rb.dump(call)+"\n", encoding="utf-8", cwd=self.workspace,
                              check=True, timeout=20, capture_output=True)
        return json.loads(proc.stdout)["result"]["structuredContent"]

    def mixed(self):
        folder = self.workspace / "mixed"
        shutil.copytree(self.old_root / "examples/charts", folder)
        self.send("attach", target=self.run_id, rev=3, name="参数", type="document", location="lab:/cfg")
        self.send("report", target=self.run_id, rev=4, title="七种图表", location=str(folder/"report.md"), save=True)
        return folder, dict(id=self.run_id, rev=5, item=3)

    def test_chart_discovery_and_inline(self):
        plugins = self.tool("describe")["plugins"]
        self.assertEqual(plugins.keys(), {"chart", "html", "bar", "scatter", "heatmap", "histogram", "pie", "boxplot", "line"})
        self.assertEqual(plugins, self.stdio("describe")["plugins"])
        files = {}
        docs = []
        for name, info in plugins.items():
            path = info["markdown"].split("(")[-1][:-1]
            file = self.source/path
            file.write_bytes((info["single"] if name=="html" else rb.dump(info["single"])).encode())
            files[path] = str(file)
            docs.append(info["markdown"])
        req = dict(markdown="# 混排示例\n\n" + "\n\n".join(docs), files=files)
        self.send("experiment", project=self.project, **req)
        self.send("asset", project=self.project, kind="环境", **req)
        self.stdio("submit", op="run", occurred_at="未知", request_id="examples", target="E002", rev=1,
                   inputs=[dict(role="环境", ref="A002")], **req)
        for key in ("E002", "A002", "E002/R1"):
            self.assertEqual(len(self.tool(id=key)["files"]), 9)

    def test_html_history(self):
        info = self.stdio("describe")["plugins"]["html"]
        self.assertEqual(info, self.tool("describe")["plugins"]["html"])
        path = "figs/radar.html"
        example = (self.old_root/"examples/charts"/path).read_text(encoding="utf8")
        self.assertEqual(example, info["single"])
        self.assertIn(example.strip(), (self.old_root/"skills/research-box/SKILL.md").read_text(encoding="utf8"))
        source = self.source/path
        text = example+"<!--"+("中文🙂\r\n"*310)+"-->"
        source.write_bytes(text.encode())
        req = dict(op="report", target=self.run_id, request_id="radar", title="雷达", rev=3,
                   markdown=info["markdown"], files={path:str(source)})
        receipt = self.stdio("submit", **req)
        self.assertEqual(receipt["item"], 2)
        anchor=dict(kind="chart",path=path)
        args=dict(self.req,item=2,rev=4,anchor=anchor)
        self.post(status=400,**dict(args,anchor=dict(anchor,series="x",index=0)))
        self.post(**args)
        self.tool("reply",project=self.project,id=self.inbox()[0]["id"],request_id="reply-html",text="已核对")
        self.send("report", target=self.run_id, item=2, rev=4, markdown=info["markdown"]+"\n说明")
        source.write_bytes(b"<p>changed</p>")
        self.send("report", target=self.run_id, item=2, rev=5, files=req["files"])
        self.send("report", target=self.run_id, item=2, rev=6, markdown="删除引用")
        self.assertTrue(self.inbox()[0]["replaced"])
        self.harness.close()
        self.thread.join(timeout=3)
        shutil.rmtree(self.source)
        self.start_server()
        self.assertEqual(self.tool("submit", **req), receipt)
        where = dict(id=self.run_id,item=2,file=path)
        self.assertTrue(self.harness.tool_call("show",where)[1])
        self.assertTrue(self.harness.tool_call("show",dict(where,rev=7))[1])
        self.assertEqual(self.tool(**where,rev=6)["text"],"<p>changed</p>")
        first = self.tool(**where,rev=4)
        self.assertEqual(first["next_offset"],1000)
        self.assertEqual(first["total"],len(text))
        for read in (self.stdio,self.tool):
            chunks = [read("show",**where,rev=5,offset=i,limit=820)["text"] for i in range(0,len(text)+820,820)]
            self.assertEqual("".join(chunks),text)
            self.assertEqual(chunks[-1],"")
        url = "/api/file?id=E001/R1&rev=4&item=2&file=figs%2Fradar.html"
        status,headers,raw=self.harness.request("GET",url,binary=True)
        self.assertEqual((status,raw),(200,text.encode()))
        self.assertEqual(dict(headers)["Content-Type"],"application/octet-stream")
        self.assertIn("attachment",dict(headers)["Content-Disposition"])
        self.assertEqual(dict(headers)["X-Content-Type-Options"],"nosniff")
        for data in (rb.dump(self.tool(id=self.run_id,rev=4,item=2)),rb.read(self.storage/rb.LOG),
                     rb.read(self.storage/"index.html"),self.harness.request("GET","/api/data")[2]):
            self.assertNotIn("echarts.init(",data)
        library=self.root/"src/web/vendor/echarts.min.js"
        library.write_bytes(b"other")
        self.assertNotIn("html",self.tool("describe")["plugins"])
        self.assertEqual(self.harness.request("GET",url,binary=True)[2],text.encode())
        (self.storage/"images"/hashlib.sha256(text.encode()).hexdigest()).write_bytes(b"bad")
        self.assertNotEqual(self.harness.request("GET",url)[0],200)

    def test_html_invalid(self):
        src=self.source/"test.html"
        for data in (b"",b" ",b"nul\0",b"\xff",b"a"*(16*1024*1024+1)):
            src.write_bytes(data)
            self.reject("INVALID_FIELD",op="report",target=self.run_id,rev=3,title="非法",
                        markdown="![例](test.html)", files={"test.html":str(src)})
        src.write_bytes(b"ok")
        for key, field in (("test.html.json","files"), ("test.html","images")):
            self.reject("INVALID_FIELD",op="report",target=self.run_id,rev=3,title="非法",
                        markdown=f"![例]({key})", **{field:{key:str(src)}})

    def test_chart_pages_and_history(self):
        folder, where = self.mixed()
        files = self.tool(**where)["files"]
        self.assertEqual(len(files), 8)
        files = [f for f in files if f["type"] != "html"]
        self.assertEqual(len(files), 7)
        self.assertNotIn("S3", rb.dump(files))
        self.assertNotIn("91.2", rb.dump(files))
        self.assertEqual(self.tool("list", query="未经归一化")["records"][0]["match"]["show"], where)
        moved = folder.rename(self.workspace/"moved")
        for f in files:
            path = f["path"]
            raw = (moved/path).read_bytes()
            obj = json.loads(raw)
            kind = f["plugin"]
            self.assertEqual(self.harness.request("GET", "/api/file?id=E001/R1&rev=5&item=3&file="+path)[2].encode(), raw)
            args = dict(where, file=path)
            first = self.tool(**args, limit=1)
            self.assertEqual(first, self.stdio("show", **args, limit=1))
            last = self.tool(**args, offset=99)
            pages = [self.tool(**args, offset=i, limit=1) for i in range(5)]
            if kind in ("scatter", "line"):
                for name, points in obj["series"].items():
                    self.assertEqual(sum((p["series"][name]["points"] for p in pages), []), points)
                    self.assertFalse(last["series"][name]["has_more"])
                continue
            self.assertFalse(last["has_more"])
            if kind == "heatmap":
                self.assertEqual(first["columns"], obj["columns"])
                self.assertEqual(sum((p["values"] for p in pages), []), [[92,8],[3,97]])
                self.assertEqual(last["rows"], [])
                continue
            for name, seq in obj["series"].items():
                self.assertEqual(sum((p["series"][name] for p in pages), []), seq)
            if kind == "histogram":
                self.assertEqual([sum(v) for v in obj["series"].values()], [46,34])
                self.assertEqual([p["edges"] for p in pages], [[0,2],[2,4],[4,6],[6,8],[]])
                self.assertFalse(pages[3]["has_more"])
            else:
                self.assertEqual(sum((p["categories"] for p in pages), []), obj["categories"])
        file = "figs/errors.heatmap.json"
        doc = self.tool(**where)["markdown"]
        self.send("report", target=self.run_id, item=3, rev=5, markdown=doc+"补充")
        script = self.root/"src/web/charts/heatmap.js"
        script.rename(script.with_suffix(".disabled"))
        self.assertNotIn("heatmap", self.tool("describe")["plugins"])
        self.assertFalse(next(f for f in self.tool(**where)["files"] if f["path"]==file)["supported"])
        self.send("report", target=self.run_id, item=3, rev=6, markdown="仅剩结论")
        self.send("experiment", project=self.project, markdown="# 新归属")
        self.send("edit", target=self.run_id, rev=7, changes=dict(parent="E002", parent_rev=1))
        self.assertEqual(self.stdio("show", **where, file=file)["values"][0][1], 8)

    def test_chart_anchors(self):
        folder, where = self.mixed()
        axes = [
            ("composition.pie", dict(index=1,series="样本数"), "远场"),
            ("ablation.bar", dict(index=0,series="增强"), "5.9"),
            ("speed.scatter", dict(index=2,series="小模型"), "S3"),
            ("errors.heatmap", dict(index=0,column=1), "样本数 8"),
            ("duration.histogram", dict(index=3,series="原始"), "[6, 8]"),
            ("stability.boxplot", dict(index=1,series="测试集 A"), "中位数 16")]
        for name, coords, token in axes:
            a = dict(kind="chart", path="figs/"+name+".json", title=name)
            req = dict(self.req, rev=5, item=3)
            self.post(**dict(req, request_id=name+"-all", anchor=a))
            self.post(**dict(req, request_id=name+"-one", anchor=dict(a, **coords)))
            entry = self.inbox()[0]
            self.assertIn(token, entry["chart_value"])
            self.tool(**where, file=a["path"], offset=coords["index"], limit=1)
            for invalid in (dict(index=-1), dict(index=99), dict(index=True), dict(series="fake")):
                self.post(status=400, **dict(req, request_id="invalid", anchor={**a, **coords, **invalid}))
            self.post(status=400, **dict(req, request_id="half", anchor=dict(a,index=0)))
        self.assertEqual(len(self.inbox()), 12)
        self.post(status=400, **dict(req, request_id="missing", anchor=dict(kind="chart", path="figs/ablation.bar.json",
                                                                         series="增强", index=1)))
        self.assertEqual(self.tool(id=self.run_id)["rev"], 5)
        self.send("report", rev=5, item=3, target=self.run_id, markdown=self.tool(**where)["markdown"]+"备注")
        self.assertFalse(any(q["replaced"] for q in self.inbox()))
        path = "figs/errors.heatmap.json"
        (folder/path).write_bytes(rb.dump(dict(rows=["a"],columns=["b"],values=[[0]])).encode())
        self.send("report", rev=6, item=3, target=self.run_id, files={path:str(folder/path)})
        self.assertEqual(sum(q["replaced"] for q in self.stdio("inbox", kind="question",project=self.project)["questions"]), 2)
        self.assertEqual(self.tool(**where, file=path)["values"][0][1], 8)

    def test_chart_validation_atomic(self):
        good = self.old_root/"examples/charts/figs"
        bad = self.source/"bad.json"
        before = list((rb.data_dir()/"images").iterdir())
        for kind, data in [
            *[("pie", dict(categories=["a","b"],series={"s":v})) for v in
              ([0,0], [True,1], [-1,1], [None,2], [1], [1e308,1e308])],
            ("pie", dict(categories=["a"],series={"s":[1],"t":[2]})),
            ("bar", "{"), ("bar", '{"categories":["x"],"series":{"a":[1],"a":[2]}}'),
            ("bar", '{"categories":["x"],"series":{"a":[1e999]}}'),
            ("bar", dict(categories=["x","x"],series={"a":[1,2]})),
            ("bar", dict(categories=["x"],series={"a":[None]})),
            ("bar", dict(categories=["x"],series={"a":[True]})),
            ("bar", dict(categories=["x"],series={"a":[1,2]})),
            ("scatter", dict(series={"a":[[0,1,""]]})), ("scatter", dict(series={"a":[]})),
            ("scatter", dict(series={"a":[[0,1]]},html="no")),
            ("heatmap", dict(rows=["a"],columns=["a","b"],values=[[1]])),
            ("heatmap", dict(rows=["a"],columns=["a"],values=[[None]])),
            ("histogram", dict(edges=[0,1,3],series={"a":[1,2]})),
            ("histogram", dict(edges=[0,1],series={"a":[-1]})),
            ("histogram", dict(edges=[0,1,2],series={"a":[0]})),
            *[("boxplot",dict(categories=["a"],series={"a":[v]}))
              for v in ([1,2,3,4],[0,1,2,4,3],[0,1,None,2,3])]]:
            path = "bad."+kind+".json"
            bad.write_bytes((data if isinstance(data,str) else rb.dump(data)).encode())
            self.reject("INVALID_FIELD", op="edit", target="E001", rev=3,
                        changes=dict(markdown="# 失败\n![甲](ok.bar.json)\n![乙]("+path+")",
                                     files={"ok.bar.json":str(good/"ablation.bar.json"),path:str(bad)}))
        self.assertEqual(before,list((rb.data_dir()/"images").iterdir()))
        for name, data in [
            ("histogram",dict(edges=[0,.1,.2,.3], series={"a":[0,1,0]})),
            ("scatter",dict(series={"a":[[0,0]]})),
            ("bar",dict(categories=["很长"*40,"零"],series={"a":[-2,0]})),
            ("boxplot",dict(categories=["a","b"],series={"a":[[1]*5,None]})),
            ("heatmap",dict(rows=["a","b"],columns=["x","y","z"],values=[[0,None,-1],[-2,0,-2]]))]:
            report_files.PLUGINS[name].parse(rb.dump(data).encode(), "ok."+name+".json")

    def test_search_report_coordinates(self):
        for path in (PATH, "figs/img.png"):
            match = self.tool("list", query=path)["records"][0]["match"]
            self.assertEqual(match["show"], self.where)
            self.assertIn(path, self.tool(**match["show"])["markdown"])
        self.tool(**self.where, file=PATH)
        self.tool(**self.where, image="figs/img.png")
        for i in range(2, 7):
            if i == 3:
                self.send("report", target=self.run_id, title="登记位置", location="lab:/only", rev=i+1)
            else:
                self.send("attach", target=self.run_id, name=f"材料{i}", type="document", location=f"lab:/d{i}", rev=i+1)
        self.send("report", target=self.run_id, title="第七份", markdown="只抽听十条", rev=8)
        ordinary = self.tool("list", query="材料6")["records"][0]["match"]
        self.assertEqual(ordinary["item"], 6)
        self.assertNotIn("item", ordinary["show"])
        self.tool(**ordinary["show"])
        location = self.tool("list", query="lab:/only")["records"][0]["match"]["show"]
        self.assertFalse(self.tool(**location)["saved"])
        where = dict(id=self.run_id, rev=9, item=7)
        for options in ({}, {"kind":"E"}):
            hit = self.tool("list", query="只抽听", **options)["records"][0]["match"]
            self.assertEqual(hit["show"], where)
        self.send("report", target=self.run_id, rev=9, item=7, markdown="改后原文")
        self.send("experiment", project=self.project, markdown="# 新实验")
        self.send("edit", target=self.run_id, rev=10, changes=dict(parent="E002", parent_rev=1))
        self.assertEqual(self.stdio("show", **where)["markdown"], "只抽听十条")
        current = self.stdio("list", query="改后原文")["records"][0]["match"]["show"]
        self.assertEqual(current, dict(id="E002/R1", rev=2, item=7))

    def test_move_run_history_and_undo(self):
        self.post()
        self.send("experiment", project=self.project, markdown="# 对照实验")
        inputs = self.tool(id=self.run_id)["inputs"]
        self.assertEqual(inputs[0].pop("ref_rev"), 1)
        self.send("run", occurred_at="未知", target="E002", rev=1, inputs=inputs, markdown="# 另一轮")
        self.send("asset", project=self.project, kind="模型", title="产物", origin=self.run_id, location="lab:/model")
        req = dict(op="edit", request_id="move", target=self.run_id, rev=3,
                   changes=dict(parent="E002", parent_rev=2))
        before = rb.load()[0]
        with patch("src.research_box.history.projection", side_effect=AssertionError("recovery only")):
            result = self.tool("submit", **req)
        recovered = rb.load()[0]
        quick = rb.load(collect_previous=False)[0]
        self.assertEqual(quick.previous_views, {})
        self.assertEqual(quick.records, recovered.records)
        self.assertEqual(quick.requests, recovered.requests)
        for key in ("E001", "E002"):
            self.assertEqual(recovered.previous_views[key][0], rb.markdown(before.records[key]))
        new = "E002/R2"
        self.assertEqual((result["id"], result["rev"], result["previous_parent_rev"]), (new, 3, 4))
        self.assertEqual(self.stdio("submit", **req), result)
        self.assertEqual(self.tool("list", parent="E001")["total"], 0)
        self.assertEqual(self.tool(id="E001", rev=4)["rev"], 4)
        self.assertEqual(self.tool(id=self.run_id)["id"], new)
        self.assertEqual(self.tool(id=self.run_id, rev=3)["id"], self.run_id)
        self.assertEqual(self.tool(id=new, item=1)["markdown"], DOC)
        self.assertEqual(self.tool(id=new, item=1, file=PATH)["series"], self.tool(**self.where, file=PATH)["series"])
        self.assertEqual(self.inbox(target=new)[0]["current_target"], new)
        self.assertFalse(self.inbox(target="E001"))
        self.assertEqual(self.tool(id="A002")["relations"]["outgoing"][0]["ref"], new)
        self.reject("REV_CONFLICT", op="edit", target=self.run_id, rev=4, changes=dict(markdown="# 旧编号"))
        self.reject("INVALID_FIELD", op="edit", target=new, rev=3,
                    changes=dict(inputs=inputs+[dict(ref="A002", role="模型")]))
        self.assertEqual(self.send("run", occurred_at="未知", target="E001", rev=4, inputs=inputs, markdown="# 下一轮")["id"], "E001/R2")
        self.send("edit", target=new, rev=3, changes=dict(markdown="# 运行新内容"))
        undo = dict(op="edit", target=new, rev=4, changes=dict(parent="E001", parent_rev=5), request_id="undo")
        self.assertEqual(self.stdio("submit", **undo)["id"], self.run_id)
        current = self.tool(id=self.run_id)
        self.assertEqual(current["markdown"], "# 运行新内容")
        self.assertEqual([m["id"] for m in current["moves"]], [new, self.run_id])
        self.assertEqual(self.tool(id=new, rev=4)["markdown"], current["markdown"])
        self.assertEqual([m["target"] for m in current["history"]], [new, new, self.run_id])
        self.assertEqual([r["id"] for r in self.tool("list", parent="E001")["records"]], [self.run_id, "E001/R2"])
        self.assertEqual(self.tool(id="E002")["rev"], 5)
        self.assertEqual(self.tool(id=self.run_id, rev=3, item=1)["markdown"], DOC)
        self.assertEqual(len(self.inbox(target=self.run_id)), 1)
        self.assertEqual(self.tool("submit", **req), result)
        box = rb.load()[0]
        rb.inspect(rb.views(box))
        rb.inspect_page(box)

    def test_move_requires_both_revs_and_safe_dest(self):
        self.send("experiment", project=self.project, markdown="# 对照实验")
        self.harness.owner("project", project="其他")
        self.send("experiment", project="其他", markdown="# 跨项目实验")
        req = dict(op="edit", target=self.run_id, rev=3)
        for parent, rev, code in (("E001", 3, "INVALID_FIELD"), ("E002", 2, "REV_CONFLICT"),
                                  ("E003", 1, "INVALID_FIELD"), ("E002", None, "INVALID_FIELD")):
            self.reject(code, **req, changes=dict(parent=parent, parent_rev=rev))
        self.reject("REV_CONFLICT", op="edit", target=self.run_id, rev=1, changes=dict(parent="E002", parent_rev=1))
        self.send("delete", target="E002", rev=1)
        self.reject("RECORD_DELETED", **req, changes=dict(parent="E002", parent_rev=2))
        self.send("restore", target="E002", rev=2)
        for key in ("E001", "E002"):
            path = rb.data_dir() / rb.load()[0].records[key]["path"]
            before = path.read_bytes()
            rb.atomic(path, "本地修改")
            self.reject("STORE_CONFLICT", **req, changes=dict(parent="E002", parent_rev=3))
            rb.atomic(path, before)

    def test_line_plugin(self):
        info = self.tool("describe")["plugins"]["line"]
        self.assertEqual(info["extension"], ".line.json")
        self.assertNotIn("aliases", info)
        self.assertEqual(self.tool(**self.where, file=PATH)["y"], "Loss")
        key = "figs/score.line.json"
        data = dict(x="温度", y="准确率", smooth=0.6, series={"模型": [[-1, 0.2], [1, 0.3], [2, None], [3, 0.9]]})
        self.file.write_bytes(rb.dump(data).encode())
        self.send("report", target=self.run_id, rev=3, title="温度扫描",
                  markdown="![对照]("+key+")", files={key: str(self.file)})
        args = dict(id=self.run_id, item=2, rev=4)
        entry = self.tool(**args)["files"][0]
        self.assertTrue(entry["supported"])
        self.assertEqual(entry["plugin"], "line")
        self.assertNotIn("0.3", rb.dump(entry))
        result = self.tool(**args, file=key)
        self.assertEqual(result, self.stdio("show", **args, file=key))
        self.assertEqual(result["series"]["模型"]["points"], data["series"]["模型"])
        self.assertEqual((result["x"], result["y"], result["smooth"]), ("温度", "准确率", 0.6))
        anchor = dict(kind="line", path=key, axis="温度", metric="准确率", series="模型", x=1, value=0.3)
        self.post(**dict(self.req, rev=4, item=2, anchor=anchor))
        self.post(status=400, **dict(self.req, request_id="smooth", rev=4, item=2, anchor=dict(anchor, value=0.2625)))
        script = self.root / "src/web/charts/line.js"
        script.rename(script.with_suffix(".disabled"))
        self.assertNotIn("line", self.tool("describe")["plugins"])
        self.assertNotIn("line", self.stdio("describe")["plugins"])
        with patch.dict(report_files.PLUGINS, clear=True):
            self.assertNotIn("line", self.tool("describe")["plugins"])
            self.assertFalse(self.tool(**args)["files"][0]["supported"])
            raw = self.harness.request("GET", "/api/file?id=E001/R1&item=2&rev=4&file="+key)
            self.assertEqual(raw[2].encode(), self.file.read_bytes())
            self.assertTrue(self.harness.tool_call("show", dict(args, file=key))[1])

    def test_missing_plugin_and_settings(self):
        req = dict(op="report", target=self.run_id, title="测试", rev=3, request_id="missing",
                   markdown="![分布](scores.radar.json)", files={"scores.radar.json": str(self.file)})
        with patch.object(report_files, "local_file", side_effect=AssertionError):
            error, failed, _ = self.harness.tool_call("submit", req)
        self.assertTrue(failed)
        self.assertIn("缺少可视化插件 radar", rb.dump(error))
        with patch.object(report_files, "local_file", side_effect=AssertionError):
            old = dict(req, request_id="old", markdown="![图](a.loss.json)", files={"a.loss.json": str(self.file)})
            error, failed, _ = self.harness.tool_call("submit", old)
            self.assertTrue(failed)
            self.assertIn("缺少可视化插件 loss", rb.dump(error))
        for extra in (dict(smooth=True), dict(smooth=-0.1), dict(smooth=1), dict(y=""), dict(x=[])):
            self.file.write_bytes(rb.dump(dict(CURVE, **extra)).encode())
            self.reject("INVALID_FIELD", op="report", target=self.run_id, rev=3, item=1, files={PATH: str(self.file)})
        self.assertEqual(self.tool(id=self.run_id)["rev"], 3)

    def test_mixed_import_and_paging(self):
        report = self.tool(**self.where)
        self.assertEqual(len(report["images"]), 1)
        self.assertEqual(report["files"][0]["series"][1], dict(name="增强", count=4, last=[1500, 0.88]))
        self.assertNotIn("1.32", rb.dump(report))
        self.assertNotIn("digest", rb.dump(report))
        self.assertEqual(self.tool("describe"), self.stdio("describe"))
        pages = []
        for offset in (0, 2):
            args = dict(self.where, file=PATH, offset=offset, limit=2)
            result = self.tool(**args)
            self.assertEqual(result, self.stdio("show", **args))
            self.assertNotIn("location", result)
            self.assertEqual(result["series"]["增强"]["has_more"], offset == 0)
            pages.extend(result["series"]["增强"]["points"])
        self.assertEqual(pages, CURVE["series"]["增强"])
        for extra in (dict(image=PATH), dict(file=PATH, image=PATH), dict(limit=2), dict(file=PATH, limit=1001),
                      dict(file="figs/img.png"), dict(file=PATH, project="乙")):
            self.assertTrue(self.harness.tool_call("show", dict(self.where, **extra))[1])
        raw = self.harness.request("GET", "/api/file?id=E001/R1&item=1&rev=3&file="+PATH)
        self.assertEqual(raw[2].encode(), self.file.read_bytes())
        self.assertEqual(self.harness.request("GET", "/api/file?id=E001&rev=3&file="+PATH)[0], 404)

    def test_revisions(self):
        data = {"series": {"孤点": [[0, None], [1, 2]]}}
        self.file.write_bytes(rb.dump(data).encode())
        mapping = {PATH: str(self.file)}
        self.send("update", target=self.run_id, rev=3, markdown="# 一次\n![图]("+PATH+")", files=mapping)
        self.assertEqual(self.tool(id=self.run_id, file=PATH)["series"]["孤点"]["total"], 2)
        self.send("report", target=self.run_id, item=1, rev=4, markdown=DOC+"补充")
        self.post()
        self.send("report", target=self.run_id, item=1, rev=5, files=mapping)
        shutil.rmtree(self.source)
        self.assertTrue(self.inbox()[0]["replaced"])
        self.assertEqual(self.tool(**self.where, file=PATH)["series"]["增强"]["total"], 4)
        self.assertEqual(self.tool(id=self.run_id, rev=5, item=1)["files"][0]["series"][0]["name"], "基线")
        self.send("report", target=self.run_id, item=1, rev=6, markdown="已移除")
        self.assertEqual(self.tool(id=self.run_id, item=1)["files"], [])
        self.assertEqual(self.tool(id=self.run_id, rev=6, item=1, file=PATH)["x"], "step")

    def test_curve_review_binds_content(self):
        base = rb.data_dir()
        rb.atomic(base / autocheck.MODELS, rb.dump(dict(fake=dict(model="review", url="http://127.0.0.1:9/chat"))))
        policy = dict(autocheck.policy_at(base), mode="advisory", model="fake")
        autocheck.settings(base, policy, rb.atomic)
        req = dict(request_id="review-curve", op="report", target=self.run_id, rev=3, item=1,
                   files={PATH: str(self.file)})
        denial = rb.dump(dict(decision="reject", issues=[
            dict(rule_id="AC03", field="files", reason="缺少说明", suggestion="解释差异")]))
        with patch.object(autocheck, "chat", return_value=denial) as check:
            for value in (1.323456, 1.323457):
                data = json.loads(rb.dump(CURVE))
                data["series"]["增强"][1][1] = value
                self.file.write_bytes(rb.dump(data).encode())
                response, failed, _ = self.harness.tool_call("submit", req)
                self.assertTrue(failed)
                self.assertEqual(response["error"]["code"], "AUTOCHECK_REJECTED")
                context = str(check.call_args.args[1])
                self.assertNotIn(str(value), context)
                self.assertNotIn(self.workspace.name, context)
                self.assertIn("增强", context)
                req["skip_autocheck"] = True
                req["override_reason"] = "已核对原图"
            self.tool("submit", **req)
            self.tool("submit", **req)
            self.assertEqual(check.call_count, 2)
        self.assertEqual(self.tool(id=self.run_id)["rev"], 4)

    def test_multi_curve_asset(self):
        other = self.source / "long.line.json"
        points = [[i, 9 if i == 700 else 1] for i in range(1001)]
        other.write_bytes(rb.dump(dict(x="epoch", series={"尖峰": points})).encode())
        self.send("asset", project=self.project, kind="环境", markdown="# 对比\n![甲]("+PATH+")\n![乙](long.line.json)",
                  files={PATH: str(self.file), other.name: str(other)})
        self.assertEqual(len(self.tool(id="A002")["files"]), 2)
        args = dict(id="A002", file=other.name)
        self.assertEqual(len(self.tool(**args)["series"]["尖峰"]["points"]), 200)
        pages = [self.tool(**args, offset=i, limit=1000)["series"]["尖峰"]["points"] for i in (0, 1000)]
        self.assertEqual(pages[0]+pages[1], points)

    def test_invalid_line_atomic(self):
        req = dict(op="report", target=self.run_id, rev=3, item=1, files={PATH:str(self.file)})
        before = list((rb.data_dir() / "images").iterdir())
        with patch.object(report_files.os, "fstat", side_effect=[self.file.stat(), self.image.stat()]):
            with self.assertRaisesRegex(rb.Rejected, "发生变化"):
                report_files.local_file(self.file, 4096, "files", rb.data_dir())
        for source in ("{", '{"series":{"a":[[0,1]],"a":[[1,2]]}}', '{"series":{"a":[[0,1e999]]}}',
                       '{"series":{"a":[[0,NaN]]}}', '{"series":{"a":[[0,null]]}}',
                       '{"series":{"a":[[1,0],[1,2]]}}', '{"series":{"a":[[false,1]]}}',
                       '{"series":{"a":[[2,1],[1,1]]}}', '{"series":{"a":[[1,1]]},"script":"x"}'):
            self.file.write_bytes(source.encode())
            self.reject("INVALID_FIELD", **req)
        for path in ("../invalid.line.json", "https://example.invalid/test.line.json", "missing.line.json"):
            self.reject("INVALID_FIELD", op="edit", target="E001", rev=3, changes={"markdown":"![x]("+path+")"})
        with patch.object(report_files, "local_file", side_effect=AssertionError):
            self.send("edit", target="E001", rev=3, changes=dict(markdown="~~~\n![图](a.line.json)\n~~~\n[图](a.line.json)"))
        self.assertEqual(before, list((rb.data_dir() / "images").iterdir()))

    def test_trashed_run_keeps_chart_evidence(self):
        self.post()
        doc = dict(id=self.run_id, item=1, file=PATH)
        before = self.tool(**doc)["series"]
        self.send("delete", target=self.run_id, rev=3)
        self.assertFalse(self.inbox())
        self.assertEqual(self.tool(**doc)["series"], before)
        q = self.inbox(status="全部")[0]
        self.assertTrue(q["deleted"])
        self.assertEqual(self.tool(**doc, rev=q["rev"])["series"], before)
        self.send("restore", target=self.run_id, rev=4)
        self.assertEqual(self.inbox()[0]["anchor"], q["anchor"])

    def test_questions_and_transfer(self):
        history = rb.data_dir() / rb.LOG
        old = history.read_bytes()
        offline = (rb.data_dir() / "index.html").read_bytes()
        self.assertEqual(self.harness.json_request("POST", "/api/owner/questions/add", self.req)[0], 403)
        with patch.object(autocheck, "admit", side_effect=AssertionError):
            self.assertEqual(self.post(), self.post())
            self.post(request_id="q2", **{k:v for k,v in self.req.items() if k!="request_id"})
            self.post(status=409, **dict(self.req, question="不同内容"))
            self.post(status=400, **dict(self.req, request_id="bad", anchor=dict(self.anchor, value=0.85)))
            self.post(status=400, **dict(self.req, request_id="null", anchor=dict(self.anchor, value=None)))
            self.post(status=404, **dict(self.req, request_id="item", item=2))
            self.post(status=404, **dict(self.req, request_id="rev", rev=1))
        questions = self.stdio("inbox", kind="question", project=self.project)["questions"]
        self.assertEqual(questions, self.inbox(target="E001"))
        self.assertEqual([q["id"] for q in questions], ["Q002","Q001"])
        self.assertFalse(self.inbox(target="E001", item=1))
        q = questions[0]
        doc = dict(id=q["target"], rev=q["rev"], item=q["item"])
        data = self.stdio("show", **doc, file=q["anchor"]["path"])
        self.assertIn([1000,0.84],data["series"]["增强"]["points"])
        self.assertEqual(self.stdio("show", id=q["target"])["rev"], 3)
        self.assertEqual(self.post("remove", request_id="r", id="Q002"), self.post("remove", request_id="r", id="Q002"))
        self.assertFalse(self.post("remove", request_id="r2", id="Q002")["changed"])
        self.assertEqual(len(self.inbox()),1)
        self.assertIn("removed_at", self.inbox(id="Q002", status="全部")[0])
        self.assertEqual(self.tool("inbox")["suggestions"], [])
        self.assertEqual(history.read_bytes(), old)
        self.assertEqual((rb.data_dir()/"index.html").read_bytes(), offline)
        self.assertNotIn("标问题", offline.decode())

    def legacy(self, req, key):
        path = rb.data_dir() / "questions.jsonl"
        item = dict(req, id=key, status="待处理", created_at="2026-01-01")
        event = dict(request_id=item.pop("request_id"), add=item, receipt=dict(ok=True, id=key, changed=True),
                     signature=hashlib.sha256(json.dumps(["add", req], sort_keys=True).encode()).hexdigest())
        rb.atomic(path, (rb.read(path) if path.exists() else "") + rb.dump(event) + "\n")

    def test_discussions(self):
        self.harness.owner("project", project="乙")
        doc = dict(self.req, anchor=dict(kind="text", region="markdown", quote="全量测试集"))
        self.legacy(doc, "Q007")
        self.assertEqual(self.post(**doc)["id"], "Q007")
        self.post(**dict(doc, request_id="again"))
        self.post(**dict(self.req, request_id="point"))
        args = dict(kind="comment", project=self.project)
        pending = dict(args, needs_reply=True)
        self.assertEqual(self.stdio("inbox", **pending)["total"], 3)
        req = dict(id="Q008", project=self.project, text="回复" * 400, request_id="agent8")
        with patch.object(autocheck, "admit", side_effect=AssertionError):
            receipt = self.tool("reply", **req)
            self.assertEqual(receipt, self.stdio("reply", **req))
            self.tool("reply", **dict(req, id="Q007", request_id="agent7", text="一"))
            self.post("reply", **dict(req, request_id="owner", text="追问"))
        self.assertEqual([c["id"] for c in self.tool("inbox", **pending)["comments"]], ["Q009","Q008"])
        self.assertNotIn("replies", self.tool("inbox", query="追问", **args)["comments"][0])
        thread = self.stdio("inbox", **args, id="Q008")["comments"][0]
        self.assertEqual([r["by"] for r in thread["replies"]], ["agent","owner"])
        self.assertEqual(thread["reply_count"], 2)
        self.post("reply", status=409, **req)
        for changes, code in [(dict(project="乙"), "UNKNOWN_REF"), (dict(by="owner"), "INVALID_FIELD"),
                              (dict(text=" "), "INVALID_FIELD"), (dict(text="x"*2001), "INVALID_FIELD"),
                              (dict(id="Q077"), "UNKNOWN_REF")]:
            result, failed, _ = self.harness.tool_call("reply", dict(req, request_id="bad", **changes))
            self.assertTrue(failed)
            self.assertEqual(result["error"]["code"], code)
        self.post("remove", id="Q008", request_id="remove8")
        self.assertEqual(receipt, self.tool("reply", **req))
        self.assertEqual(self.harness.tool_call("reply", dict(req, request_id="removed"))[0]["error"]["code"], "INVALID_STATE")
        self.assertFalse(self.tool("inbox", **args, status="已撤下")["comments"][0]["needs_reply"])
        self.send("delete", target="E001", rev=3)
        self.assertEqual(self.harness.tool_call("reply", dict(req, id="Q007", request_id="deleted"))[0]["error"]["code"], "INVALID_STATE")
        self.assertEqual(self.tool("inbox", **args)["total"], 0)

    def test_original_attachment(self):
        self.send("attach", target=self.run_id, rev=3, name="参数", type="document", location="lab:/exports")
        old = dict(self.req, item=2, rev=4, anchor=dict(kind="field", label="位置", quote="lab:/exports"))
        self.post(status=400, **old)
        self.post(status=400, **dict(old, anchor=dict(kind="text", region="markdown", quote="参数")))
        self.legacy(old, "Q001")
        self.assertEqual(len(self.inbox(target=self.run_id)), 1)
        self.assertEqual(self.tool("inbox", kind="comment", project=self.project)["total"], 0)
        response = self.harness.request("GET", "/api/document?id=E001/R1&item=2&rev=4")
        self.assertEqual(response[0], 200)
        self.assertEqual(json.loads(response[2])["attachment"]["name"], "参数")
        args = dict(id=self.run_id, item=2, rev=4)
        info = self.tool("show", **args)
        self.assertEqual((info["name"], info["location"], info["saved"]), ("参数", "lab:/exports", False))
        self.assertFalse(info.keys() & {"file", "text", "base64", "markdown"})
        self.assertTrue(self.harness.tool_call("show", dict(args, raw=True))[1])

    def test_isolation(self):
        self.harness.owner("project",project="乙")
        self.post()
        old = dict(request_id="page", project="", page="工具改进建议", anchor=dict(kind="page",label="按钮"),question="这个按钮？")
        self.post(status=400, **old)
        self.legacy(old, "Q002")
        self.assertEqual(len(self.inbox(page_only=True)),1)
        self.assertEqual(self.inbox(project="乙"),[])
        for args in ({},dict(project="乙",target=self.run_id),dict(page_only=True,project=self.project)):
            self.assertTrue(self.harness.tool_call("inbox",dict(kind="question",**args))[1])
        self.assertTrue(self.harness.tool_call("submit",dict(op="remove",request_id="x",id="Q001"))[1])
        self.send("delete",target="E001",rev=3)
        self.assertFalse(self.inbox(project=self.project))
        self.assertTrue(self.inbox(project=self.project,status="全部")[0]["deleted"])
        self.send("restore",target="E001",rev=4)
        self.assertEqual(len(self.inbox(target=self.run_id,item=1,query="增强")),1)
