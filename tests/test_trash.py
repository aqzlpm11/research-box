"""Independent trash actions on a disposable project."""
import json
import subprocess
import sys

import rb
from .service_fixture import ServiceFixture


class Trash(ServiceFixture):
    def setUp(self):
        super().setUp()
        self.open_project()
        self.send("experiment", project=self.project, markdown="# 记录")
        self.env = self.environment()

    def show(self, key, **args):
        return self.harness.tool_ok("show", dict(id=key, **args))[0]

    def ls(self, **args):
        return self.harness.tool_ok("list", dict(project=self.project, **args))[0]["records"]

    def run_at(self, rev, **args):
        return self.send("run", target="E001", rev=rev, inputs=[self.env], **args)

    def test_asset(self):
        self.run_at(1, occurred_at="未知", title="测试")
        self.send("location", target="A001", rev=1, location="pool")
        req = dict(op="delete", target="A001", rev=2, request_id="trash")
        receipt = self.send(**req)
        self.assertFalse(self.ls(kind="A"))
        self.assertTrue(self.ls(kind="A", deleted=True)[0]["deleted"])
        self.assertEqual(self.ls(input="A001")[0]["id"], "E001/R1")
        self.assertFalse(self.send("delete", target="A001", rev=3)["changed"])
        self.reject("RECORD_DELETED", op="run", occurred_at="未知", target="E001", rev=2, title="禁止", inputs=[self.env])
        self.reject("RECORD_DELETED", op="location", target="A001", rev=3, location="x")
        self.send("edit", target="E001/R1", rev=2, changes=dict(inputs=[dict(self.env, detail="现场")]))
        run = self.show("E001/R1")
        self.assertEqual(run["inputs"][0]["ref_rev"], 1)
        self.assertTrue(run["relations"]["outgoing"][0]["deleted"])
        self.send("restore", target="A001", rev=3)
        self.assertEqual(self.send(**req), receipt)
        self.assertFalse(self.show("A001")["deleted"])
        self.assertTrue(self.show("A001", rev=3)["deleted"])

    def test_runs(self):
        for i in range(1,4):
            self.run_at(i, markdown=f"# 测试{i}", occurred_at=f"2024-01-0{[3,1,2][i-1]}", state="进行中")
        key = "E001/R2"
        req = dict(op="delete", target=key, rev=4, request_id="only")
        receipt = self.send(**req)
        self.assertEqual(receipt["running"], [key])
        self.assertEqual(receipt["rev"], 5)
        self.assertTrue(self.show(key)["deleted"])
        self.assertFalse(self.show(key, rev=4)["deleted"])
        self.assertNotIn(key, self.show("E001")["run_relations"])
        self.assertEqual(len(self.show("E001")["sections"]), 3)
        self.assertFalse(self.ls(kind="E", query="测试2"))
        self.assertEqual(len(self.ls(input="A001")), 2)
        self.assertEqual(self.ls(kind="E")[0]["display_date"], "2024-01-02")
        self.assertEqual(self.ls(parent="E001", deleted=True)[0]["id"], key)
        for path in ("index.html", rb.load()[0].records["E001"]["path"]):
            self.assertNotIn("测试2", rb.read(self.storage/path))
        self.reject("RECORD_DELETED", op="update", target=key, rev=5, result="修改")
        self.assertEqual(self.run_at(5, occurred_at="未知", title="新运行")["id"], "E001/R4")
        self.reject("REV_CONFLICT", op="restore", target=key, rev=5)
        self.send("delete", target="E001", rev=6)
        self.assertEqual(len(self.ls(kind="R", deleted=True)), 4)
        self.reject("RECORD_DELETED", op="restore", target=key, rev=7)
        self.send("restore", target="E001", rev=7)
        self.assertTrue(self.show(key)["deleted"])
        self.send("restore", target=key, rev=8)
        self.assertEqual(self.send(**req), receipt)
        self.assertEqual([i["id"] for i in self.ls(parent="E001")], [f"E001/R{i}" for i in range(1,5)])

    def test_move_and_sources(self):
        self.run_at(1, occurred_at="未知", markdown="# 来源")
        self.send("experiment", project=self.project, title="其他")
        first, moved = "E001/R1", "E002/R1"
        product = dict(kind="模型", project=self.project, origin=first)
        self.send("asset", **product, title="产物", location="lab:a")
        old = [self.env, dict(role="上次运行", ref=first)]
        self.send("run", occurred_at="未知", target="E001", rev=2, title="后续", inputs=old)
        self.send("edit", target=first, rev=3, changes=dict(parent="E002", parent_rev=1))
        self.reject("REV_CONFLICT", op="delete", target=first, rev=4)
        self.send("delete", target=moved, rev=2)
        self.assertTrue(self.show(first)["deleted"])
        self.assertTrue(self.show("A002")["relations"]["outgoing"][0]["deleted"])
        self.reject("RECORD_DELETED", op="asset", **product, title="新产物", location="lab:b")
        self.reject("RECORD_DELETED", op="run", occurred_at="未知", target="E001", rev=4, title="新增", inputs=old)
        self.reject("RECORD_DELETED", op="edit", target=moved, rev=3, changes=dict(parent="E001", parent_rev=4))
        self.send("edit", target="E001/R2", rev=4, changes=dict(inputs=[self.env, dict(old[1], ref=moved)]))
        self.send("edit", target="A002", rev=1, changes=dict(markdown="# 产物\n见 @E002/R1"))
        self.send("restore", target=moved, rev=3)
        self.assertEqual(self.show(first)["id"], moved)
        self.assertNotIn("deleted", self.show("A002")["relations"]["outgoing"][0])

    def test_same_location(self):
        req = dict(kind="数据", project=self.project, title="同名", version="v1", location="dataset")
        self.send("asset", **req)
        self.send("delete", target="A002", rev=1)
        self.assertEqual(self.send("asset", **req)["id"], "A003")
        self.send("restore", target="A002", rev=2)
        self.send("edit", target="A002", rev=3, changes=dict(locations=[dict(location="dataset", description="原版")]))
        self.reject("DUPLICATE", op="asset", **dict(req, title="不同名称"))
        self.assertEqual(len(self.ls(kind="A", query="同名")), 2)

    def test_stdio(self):
        self.run_at(1, occurred_at="未知", title="临时")
        self.copy_runtime()

        def submit(target, op, rev):
            request = dict(op=op, target=target, rev=rev, request_id=f"{target}-{op}")
            message = dict(jsonrpc="2.0", id=1, method="tools/call", params=dict(name="submit", arguments=request))
            proc = subprocess.run([sys.executable, "-B", str(self.root/"service.py"), "--stdio"],
                                  input=rb.dump(message)+"\n", encoding="utf8", capture_output=True, timeout=12, check=True)
            receipt = json.loads(proc.stdout)["result"]["structuredContent"]
            self.assertEqual(receipt, self.harness.tool_ok("submit", request)[0])
            self.assertEqual(receipt["deleted"], op == "delete")
            self.assertEqual(receipt["rev"], rev+1)

        for key, rev in (("A001", 1), ("E001/R1", 2)):
            submit(key, "delete", rev)
            self.assertTrue(self.show(key)["deleted"])
            submit(key, "restore", rev+1)
            self.assertFalse(self.show(key)["deleted"])

    def test_evidence(self):
        self.run_at(1, occurred_at="未知", markdown="# 样本\n\n试验")
        key = "E001/R1"
        self.send("attach", target=key, rev=2, name="附件", type="document", location="disk:/note")
        self.send("report", target=key, rev=3, title="报告", markdown="# 结果")
        h = self.harness
        headers = {"Cookie": h.cookie, "Origin": f"http://127.0.0.1:{h.port}"}
        req = dict(target=key, rev=4, project=self.project, question="证据？", request_id="add",
                   anchor=dict(kind="text", region="markdown", quote="试验"))
        path = "/api/owner/questions/add"
        self.assertEqual(h.json_request("POST", path, req, headers)[0], 200)
        self.send("delete", target=key, rev=4)
        args = dict(kind="comment", project=self.project)
        self.assertFalse(h.tool_ok("inbox", args)[0]["total"])
        self.assertTrue(h.tool_ok("inbox", dict(args, status="全部"))[0]["comments"][0]["deleted"])
        self.assertNotEqual(h.json_request("POST", path, dict(req, request_id="new"), headers)[0], 200)
        reply = dict(id="Q001", project=self.project, request_id="reply", text="核实")
        self.assertTrue(h.tool_call("reply", reply)[1])
        self.assertEqual(self.show(key, item=2)["markdown"], "# 结果")
        self.assertEqual(self.show(key)["attachments"][0]["name"], "附件")
        self.send("restore", target=key, rev=5)
        self.assertEqual(h.tool_ok("inbox", args)[0]["total"], 1)
        self.assertTrue(h.tool_ok("reply", reply)[0]["ok"])

    def test_conflict_and_last_run(self):
        self.run_at(1, occurred_at="未知", title="唯一")
        for target, rev in (("A001", 1), ("E001/R1", 2)):
            row = rb.load()[0].records[target.split("/")[0]]
            path = self.storage / row["path"]
            original = rb.read(path)
            rb.atomic(path, original + "手改")
            self.reject("STORE_CONFLICT", op="delete", target=target, rev=rev)
            rb.atomic(path, original)
        self.send("delete", target="E001/R1", rev=2, request_id="one")
        self.reject("REQUEST_CONFLICT", op="delete", target="E001", rev=3, request_id="one")
        self.assertEqual(self.ls(kind="E")[0]["run_count"], 0)
        self.assertEqual(self.run_at(3, occurred_at="未知", title="继续")["id"], "E001/R2")
