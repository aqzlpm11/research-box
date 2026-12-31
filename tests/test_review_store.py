"""Only temporary diagnostics. All rule text, credentials and messages are synthetic."""
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import json
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from src.research_box import review_log as log, review_store as store
from src.research_box.validation import Rejected


def empty(**kw):
    return (None,)


def read(base):
    return log.history(base,{},empty)


def row(i, text="抽样"):
    return dict(id=str(i),request_id="test",project="示例",op="edit",target="E001",mode="advisory",
                policy_rev=3,alias="demo",written=False,verdict="reject",outcome="blocked",error="",
                reason="模型拒绝",elapsed_ms=10,usage=dict(total_tokens=30),at="2026-02-01T00:00:00+08:00",
                messages=[dict(role="system",content=log.PROMPT+json.dumps([dict(id="AC01",text=text,enabled=True)])),
                          dict(role="user",content="{}")],
                output=dict(decision="reject",issues=[dict(rule_id="AC01",field="x",reason="样本",suggestion="限定")]))


class StoreTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.old = self.base/store.OLD
        self.db = self.base/store.DB

    def test_batch_pages_and_missing_details(self):
        active = {}
        for i in range(101):
            a = log.Attempt()
            a.data = dict(row(i),target=f"E{i+1:03d}",verdict="allow",output=dict(decision="allow",issues=[]))
            a.data.pop("reason")
            active[i] = a
        mixed = Rejected("INVALID_FIELD","hidden",issues=[
            dict(index=100,target="E101",code="AUTOCHECK_UNAVAILABLE",message="hidden"),
            dict(index=1,target="E002",code="AUTOCHECK_REJECTED",autocheck=dict(issues=[
                dict(rule_id="AC02",field="目的",reason="password=hidden"),
                dict(rule_id="AC03",field="补充",reason="other")]))])
        batch = log.Batch("password=hidden", 101)
        batch.finish(self.base,active,mixed)
        page = read(self.base)
        last, = log.history(self.base,dict(cursor=page["cursor"]),empty)["items"]
        for entry in [last,page["items"][0]]:
            self.assertEqual(entry["batch"]["first"]["rule"],"AC02")
            result = log.history(self.base,dict(id=entry["id"]),empty)
            self.assertNotIn("hidden",str(result))
            self.assertEqual([f["position"] for f in result["failures"]],[2,101])
            self.assertEqual(len(result["failures"][0]["issues"]),2)
        with store.connect(self.base) as db:
            self.assertEqual(db.execute("DELETE FROM details WHERE id LIKE 'batch-%'").rowcount,1)
            db.commit()
        result = log.history(self.base,dict(id=last["id"]),empty)
        self.assertNotIn("failures",result)
        self.assertEqual(result["batch"]["count"],2)
        self.assertEqual(result["output"]["decision"],"allow")

    def test_import(self):
        rows = [row(0),row(1,"新文字"),row(2),dict(row(3),messages=log.OMITTED),row(4)]
        rows[-1].pop("messages")
        rows[-1].pop("output")
        rows[-1]["compact"] = True
        original = json.dumps(dict(limit=2**53-1,items=rows)).encode()
        self.old.write_bytes(original)
        with ProcessPoolExecutor(2) as pool:
            pages = list(pool.map(read,[self.base,self.base]))
        for page in pages:
            self.assertEqual([r["id"] for r in page["items"]],list("01234"))
            self.assertEqual(page["missing"],2)
            self.assertEqual(page["migrated"],5)
        result = log.query(self.base,{},empty,"stats")
        versions = {v["text"]:v for v in result["versions"]}
        self.assertEqual(versions["抽样"]["triggered"],2)
        self.assertEqual(versions["新文字"]["participated"],1)
        self.assertEqual(versions[None]["participated"],0)
        self.assertEqual(self.old.read_bytes(),original)
        self.old.write_bytes(b"[]")
        self.assertIn("分叉",read(self.base)["warning"])
        self.assertEqual(read(self.base)["total"],5)

    def test_repair(self):
        self.old.write_text(json.dumps([row(0),row(0)]))
        self.assertIn("warning",read(self.base))
        attempt = log.Attempt()
        attempt.begin(dict(op="asset",request_id="new"),"新项目")
        attempt.finish(self.base)
        self.assertEqual(read(self.base)["attempts"],1)
        self.old.write_text(json.dumps([row(1),row(0)]))
        original = store.insert
        def crash(db,item,*args):
            original(db,item,*args)
            raise OSError
        with patch.object(store,"insert",side_effect=crash):
            self.assertEqual(read(self.base)["attempts"],1)
        self.assertEqual(read(self.base)["attempts"],3)
        self.assertEqual(read(self.base)["attempts"],3)

    def test_unknown_and_corrupt(self):
        with store.connect(self.base) as db:
            db.execute("PRAGMA user_version=99")
        for data in (self.db.read_bytes(),b"not sqlite"):
            self.db.write_bytes(data)
            self.assertIn("warning",read(self.base))
            with self.assertRaises(Rejected):
                log.query(self.base,{},empty,"stats")
            self.assertEqual(self.db.read_bytes(),data)

    def test_redirect_and_busy(self):
        other = self.base/"original"
        other.write_bytes(b"protected")
        side = self.base/(store.DB+"-journal")
        side.hardlink_to(other)
        self.assertIn("warning",read(self.base))
        self.assertEqual(other.read_bytes(),b"protected")
        side.unlink()
        with store.connect(self.base) as db:
            db.execute("BEGIN IMMEDIATE")
            attempt = log.Attempt()
            attempt.begin(dict(op="asset",request_id="new"),"新项目")
            attempt.finish(self.base)
        self.assertIn("写入失败",read(self.base)["warning"])

    def test_privacy(self):
        attempt = log.Attempt()
        secret = "sensitive-example"
        attempt.begin(dict(op="edit",request_id="one"),"示例",connection={"key":secret})
        attempt.rules = [dict(id="AC01",enabled=True,text=secret)]
        attempt.data.update(verdict="reject",messages=[secret],output=row(0)["output"])
        attempt.data["output"]["issues"][0]["reason"] = secret
        attempt.finish(self.base)
        for f in self.base.iterdir():
            self.assertNotIn(secret.encode(),f.read_bytes())
        for action,params in (("stats",{}),("cases",dict(rule="AC01")),("history",dict(id=attempt.id))):
            self.assertNotIn(secret,str(log.query(self.base,params,empty,action)))
