"""Manual owner checkpoints in a disposable library."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest.mock import patch

import rb
from src.research_box import history, reading, storage
from .service_fixture import ServiceFixture

FILE = "experiment-read.local.json"


class Reading(ServiceFixture):
    def setUp(self):
        super().setUp()
        self.open_project()
        self.send("experiment",project=self.project,markdown="# 基线")
        self.file=self.storage/FILE

    def post(self,action,body,status=200):
        h=self.harness
        code,_,data=h.json_request("POST","/api/owner/experiments/"+action,body,
                                    {"Cookie":h.cookie,"Origin":f"http://127.0.0.1:{h.port}"})
        self.assertEqual(code,status,str(data)[:250])
        return data

    def mark(self,rev=1,**extra):
        return self.post("read",dict(project=self.project,items=[dict(id="E001",rev=rev),*extra.get("more",[])]))

    def changes(self,rev,base=1,status=200):
        return self.post("changes",dict(project=self.project,id="E001",rev=rev,read_rev=base),status)

    def test_diff_during_writer_lock(self):
        self.mark()
        self.send("edit", target="E001", rev=1, changes=dict(markdown="# 第二版"))
        with ThreadPoolExecutor(2) as pool, rb.locked():
            mark = pool.submit(self.post, "read", dict(
                project=self.project, items=[dict(id="E001", rev=2)]), 409)
            write = pool.submit(self.harness.tool_call, "submit", dict(
                op="experiment", project=self.project, request_id="other", markdown="# 其他"))
            self.assertTrue(self.changes(2)["changes"])
            self.assertEqual(mark.result()["error"]["code"], "STORE_CONFLICT")
            self.assertEqual(write.result()[0]["error"]["code"], "STORE_CONFLICT")
            self.assertTrue(self.changes(2)["changes"])
        self.assertEqual(rb.read(self.file),'{"E001":1}')

    def test_checkpoint_race(self):
        self.mark()
        self.send("edit", target="E001", rev=1, changes=dict(markdown="# 第二版"))
        req = dict(project=self.project,id="E001",rev=2,read_rev=1)
        cache = history.ReadCache()
        def during_snapshot():
            box = cache.current()
            if box.records["E001"]["rev"] == 2:
                self.send("edit", target="E001", rev=2, changes=dict(markdown="# 第三版"))
                self.mark(3)
            return box
        with self.assertRaises(rb.Rejected) as error:
            reading.changes(req, during_snapshot)
        self.assertEqual(error.exception.error["code"], "REV_CONFLICT")
        self.assertEqual(rb.read(self.file),'{"E001":3}')
        self.file.write_text('{"E001":99}')
        self.assertEqual(self.changes(3,1,409)["error"]["code"],"STORE_CONFLICT")
        self.assertEqual(self.file.read_text(),'{"E001":99}')

    def test_snapshot_allows_atomic_replace(self):
        self.mark()
        for path in (self.file, self.storage / rb.LOG):
            before = path.read_bytes()
            started = Event()
            def replace():
                started.set()
                rb.atomic(path, before + b"\n")
            with ThreadPoolExecutor(1) as pool:
                with storage.snapshot_access(path), path.open("rb") as handle:
                    writer = pool.submit(replace)
                    self.assertTrue(started.wait(1))
                    self.assertEqual(handle.read(), before)
                writer.result(timeout=4)
            self.assertEqual(path.read_bytes(), before + b"\n")

    def test_preferences(self):
        def snapshot():
            return [(self.storage/rb.LOG).read_bytes(),(self.storage/"index.html").read_bytes(),
                    *[p.read_bytes() for p in self.storage.rglob("*.md")],
                    self.harness.tool_ok("show",dict(id="E001"))[0],
                    self.harness.tool_ok("list",dict(project=self.project))[0]]
        before=snapshot()
        self.assertFalse(self.file.exists())
        self.mark()
        self.assertEqual(snapshot(),before)
        self.assertEqual(rb.read(self.file),'{"E001":1}')
        self.changes(1,1,409)
        self.send("edit",target="E001",rev=1,changes=dict(markdown="# 第二版"))
        self.send("experiment",project=self.project,markdown="# 新实验")
        self.assertTrue(self.mark()["items"][0]["unread"])
        self.assertEqual(self.mark(2)["items"][0]["read_rev"],2)
        self.assertEqual(self.mark()["items"][0]["read_rev"],2)
        self.assertEqual(rb.read(self.file),'{"E001":2}')
        self.changes(2,1,409)
        self.send("delete",target="E001",rev=2)
        self.assertTrue(self.mark(2)["items"][0]["skipped"])
        self.send("restore",target="E001",rev=3)
        self.assertEqual(self.changes(4,2)["changes"],[])
        self.assertEqual(self.mark(4,more=[dict(id="E999",rev=1)])["skipped"],1)

    def test_boundary(self):
        req=dict(project=self.project,items=[dict(id="E001",rev=1)])
        for action in ("read","changes"):
            self.assertEqual(self.harness.json_request("POST","/api/owner/experiments/"+action,req)[0],403)
        for change in (dict(id="A001"),dict(id="E001/R1"),dict(rev=2),dict(rev=True),dict(extra=1),{}):
            self.post("read",dict(req,items=req["items"]+[dict(req["items"][0],**change)]),400)
        self.post("read",dict(req,project="另一项目"),400)
        self.assertFalse(self.file.exists())
        for value in ("broken",'{"E001":9}','{"E999":1}','{"E001":true}'):
            self.file.write_text(value)
            self.post("read",req,409)
            self.assertEqual(self.file.read_text(),value)
            status,_,text=self.harness.request("GET","/api/data")
            self.assertEqual(status,200)
            self.assertIn("read_error",text)
        self.file.unlink()
        with patch("src.research_box.reading.atomic",side_effect=OSError):
            self.post("read",req,409)
        self.assertFalse(self.file.exists())
        other=self.workspace/"old"
        other.write_text("{}")
        self.file.hardlink_to(other)
        self.post("read",req,409)
        self.assertEqual(other.read_text(),"{}")

    def test_changes(self):
        self.mark()
        env=self.environment()
        self.send("run", occurred_at="未知",target="E001",rev=1,inputs=[env],state="进行中",markdown="# 基线运行")
        self.assertEqual(self.changes(2)["changes"][0]["kind"],"new_run")
        self.mark(2)
        self.send("edit",target="E001",rev=2,changes=dict(markdown="# 基线\n\n中文"))
        self.send("update",target="E001/R1",rev=3,state="完成",markdown="# 基线运行\n\n已核实")
        self.send("attach",target="E001/R1",rev=4,name="说明",type="other",location="本机")
        self.send("report",target="E001/R1",rev=5,title="报告",markdown="正文")
        self.changes(5,2,409)
        with patch.object(history, "_replay", wraps=history._replay) as replay:
            diff=self.changes(6,2)["changes"]
            self.assertEqual(replay.call_count,1)
        self.assertIn("进行中",str(diff))
        self.assertIn("中文",str(diff))
        self.assertEqual([d["item"] for d in diff if d["kind"]=="new_report"],[2])
        self.mark(6)
        self.send("experiment",project=self.project,markdown="# 目标")
        self.mark(6,more=[dict(id="E002",rev=1)])
        self.send("edit",target="E001/R1",rev=6,changes=dict(parent="E002",parent_rev=1))
        self.assertEqual(self.changes(7,6)["changes"][0]["kind"],"out")
        incoming=self.post("changes",dict(project=self.project,id="E002",rev=2,read_rev=1))
        self.assertEqual(incoming["changes"][0]["kind"],"in")
        self.send("edit",target="E002/R1",rev=2,changes=dict(parent="E001",parent_rev=7))
        self.assertEqual(self.changes(8,6)["changes"],[])

    def media(self,extra=""):
        from examples.audio.generate import generate
        generate(self.workspace/"audio")
        file=self.workspace/"c.html"
        file.write_bytes(b"<p>old</p>")
        files={"c.html":str(file),"a.wav":str(self.workspace/"audio/440.wav")}
        doc="# 基线\n\n重复\n\n原始中文\n\n重复\n\n- 一\n- 二\n\n![声音](a.wav)\n\n![图](c.html)"
        doc+=extra
        self.send("edit",target="E001",rev=1,changes=dict(markdown=doc,files=files))
        return doc,files

    def test_media(self):
        _,files=self.media()
        self.mark(2)
        (self.workspace/"c.html").write_bytes(b"<p>new</p>")
        files["a.wav"]=str(self.workspace/"audio/660.wav")
        self.send("edit",target="E001",rev=2,changes=dict(files=files))
        (self.workspace/"c.html").unlink()
        changes=self.changes(3,2)["changes"]
        self.assertEqual({c["path"] for c in changes},set(files))
        self.assertNotIn("digest",str(changes))
        for rev,value in ((2,b"old"),(3,b"new")):
            code,_,data=self.harness.request("GET",f"/api/file?id=E001&rev={rev}&file=c.html",binary=True)
            self.assertEqual(code,200)
            self.assertEqual(data,b"<p>"+value+b"</p>")

    def test_batch_scope(self):
        self.harness.owner("project",project="另一个")
        self.send("experiment",project="另一个",markdown="# 其他")
        body=dict(project=self.project,items=[dict(id="E001",rev=1),dict(id="E002",rev=1)])
        self.post("read",body,400)
        self.assertFalse(self.file.exists())
        self.mark()
        self.send("attach",target="E001",rev=1,name="说明",type="other",location="本机")
        self.send("report",target="E001",rev=2,title="补充",markdown="原文")
        self.mark(3)
        self.send("report",target="E001",rev=3,item=2,markdown="修订")
        changes=self.changes(4,3)["changes"]
        self.assertEqual([(d["key"],d["item"],d["before"],d["after"]) for d in changes],
                         [("E001",2,"原文","修订")])

    def test_input_versions(self):
        env=self.environment()
        self.send("run", occurred_at="未知",target="E001",rev=1,inputs=[env],state="进行中",markdown="# 验证")
        self.mark(2)
        self.send("edit",target=env["ref"],rev=1,changes=dict(markdown="# 环境改名"))
        self.changes(2,2,409)
        self.send("edit",target="E001/R1",rev=2,changes=dict(inputs=[dict(env,detail="节点甲")]))
        field=next(d for d in self.changes(3,2)["changes"] if d["label"]=="使用")
        self.assertEqual(field["before"][0]["ref_rev"],1)
        self.assertEqual(field["after"][0],dict(env,detail="节点甲",ref_rev=1))
