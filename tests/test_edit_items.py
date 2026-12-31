"""Atomic MCP time edits against disposable projects."""
from concurrent.futures import ThreadPoolExecutor
from copy import copy
import json
import os
import shutil
from unittest.mock import patch

import rb
from src.research_box import commands, history, projections, reading, service, tools
from . import test_line_questions, test_rb
from .service_fixture import ServiceFixture


class EditItems(ServiceFixture):
    def setUp(self):
        super().setUp()
        self.open_project()
        env = self.environment()
        for title in ("实验甲", "实验乙"):
            self.send("experiment", project=self.project, title=title)
        self.send("run", occurred_at="未知", target="E001", rev=1, title="实测", inputs=[env])
        self.items = [
            dict(target="E001", rev=2, changes=dict(occurred_at="2026-01-02")),
            dict(target="E002", rev=1, changes=dict(occurred_at="未知")),
            dict(target="E001/R1", rev=2, changes=dict(occurred_at="2026-02-03T10:00:00+08:00")),
        ]
        self.req = dict(op="edit", request_id="a"*100, project=self.project, items=self.items)
        self.log = self.storage / rb.LOG

    def test_protocol_history_and_retry(self):
        meta = self.harness.tool_ok("describe", {})[0]["actions"]["submit"]["edit"]
        self.assertIn("items", meta)
        branch, = [b for b in tools.TOOLS["submit"][1]["oneOf"]
                   if b["properties"]["op"]["const"] == "edit"]
        self.assertEqual(set(branch["oneOf"][1]["required"]), set(self.req))
        self.assertFalse(branch["properties"]["items"]["items"]["additionalProperties"])
        reading.confirm(dict(project=self.project, items=[dict(id="E001", rev=2)]))
        before = self.log.read_bytes()
        with (patch.object(commands.autocheck, "admit", side_effect=AssertionError),
              patch.object(commands, "atomic", wraps=commands.atomic) as store,
              patch.object(commands, "inspect_page", wraps=commands.inspect_page) as check,
              patch.object(projections, "atomic", wraps=projections.atomic) as publish):
            receipt = self.send(**self.req)
            self.assertEqual((store.call_count, check.call_count, publish.call_count), (1, 1, 3))
        self.assertEqual(receipt, dict(ok=True, count=3, request_id=self.req["request_id"],
                                       revs={"E001": 4, "E002": 2}))
        self.assertTrue(self.log.read_bytes().startswith(before))
        cache = self.harness.server.app.reads.current()
        self.assertEqual(cache.requests, rb.load()[0].requests)
        self.assertEqual(reading.preferences(cache), {"E001": 2})
        changes = reading.changes(dict(project=self.project, id="E001", rev=4, read_rev=2))
        self.assertEqual([(x["key"], x["label"]) for x in changes["changes"]],
                         [("E001", "开始时间"), ("E001/R1", "开始时间")])
        for rev, date in [(3, "未知"), (4, self.items[2]["changes"]["occurred_at"])]:
            row = self.harness.tool_ok("show", dict(id="E001/R1", rev=rev))[0]
            self.assertEqual(row.get("occurred_at") or "", date)
        self.send("edit", target="E001", rev=4, changes=dict(occurred_at=None))
        after = self.log.read_bytes()
        self.assertEqual(test_line_questions.LineQuestions.stdio(self, "submit", **self.req), receipt)
        self.assertEqual(self.send(**dict(reversed(list(self.req.items())))), receipt)
        self.reject("REQUEST_CONFLICT", **dict(self.req, items=self.items[::-1]))
        self.reject("REQUEST_CONFLICT", op="edit", target="E001", rev=2,
                    request_id=self.req["request_id"], changes=dict(occurred_at="2026-01-02"))
        self.assertEqual(after, self.log.read_bytes())

    def test_title_document_and_legacy(self):
        doc = "~~~\r\n# 代码\r\n~~~\r\n  # 原题 ###\r\n\r\n正文\r\n# 另一标题\r\n"
        self.send("experiment", project=self.project, markdown=doc)
        request = dict(op="edit", request_id="rename", target="E003", rev=1, changes=dict(title="新题"))
        first = self.send(**request)
        self.assertEqual(self.send(**request), first)
        expected = doc.replace("原题", "新题")
        self.assertEqual(rb.load()[0].sections["E003"]["markdown"], expected)
        self.reject("REQUEST_CONFLICT", **dict(request, changes=dict(markdown=expected)))
        self.reject("INVALID_FIELD", op="edit", target="E003", rev=2, changes=dict(markdown=doc, title="冲突"))
        self.reject("DUPLICATE", op="edit", target="E003", rev=2, changes=dict(title="实验甲"))
        self.send("experiment", project=self.project, markdown="第一句\r\n保留。")
        items = [dict(target="E004", rev=1, changes=dict(title="新增标题", occurred_at="未知")),
                 dict(target="E001", rev=2, changes=dict(title="旧格式")),
                 dict(target="E001/R1", rev=2, changes=dict(state="完成", title="旧运行")),
                 dict(target="A001", rev=1, changes=dict(version="v2", locations=[dict(location="本机甲")]))]
        req = dict(self.req, actor="乙", items=items)
        result = self.send(**req)
        self.assertEqual(self.send(**req), result)
        self.reject("REQUEST_CONFLICT", **dict(req, actor="甲"))
        fresh = rb.load()[0]
        self.assertEqual(fresh.sections["E004"]["markdown"], "# 新增标题\r\n\r\n第一句\r\n保留。")
        self.assertNotIn("markdown", fresh.sections["E001"])
        self.assertEqual(fresh.records["E001"]["title"], "旧格式")
        self.assertEqual(result["revs"], dict(E004=2, E001=4, A001=2))
        self.assertEqual(fresh.records["E001"]["history"][-1]["actor"], "乙")

    def test_equivalent_edits(self):
        self.send("experiment", project=self.project, markdown="# 旧题\n\n原文")
        req = self.harness.tool_ok("describe", {})[0]["actions"]["submit"]["edit"]["items"]["example"]
        req["project"] = self.project
        for item, rev in zip(req["items"], (2, 2, 1, 1)):
            item["rev"] = rev
        twin = self.workspace / "sequential"
        shutil.copytree(self.storage, twin)
        self.send(**req)
        bulk = rb.load()[0]
        with patch.dict(os.environ, RESEARCH_BOX_DATA_DIR=str(twin)):
            self.assertEqual(rb.data_dir(), twin)
            app = service.App()
            for i, item in enumerate(req["items"]):
                app.tool("submit", dict(item, op="edit", request_id=f"single-{i}",
                                        rev=item["rev"] + (i == 1)))
            single = rb.load()[0]
        self.assertEqual(bulk.revisions, single.revisions)
        for box in (bulk, single):
            for row in box.records.values():
                row.pop("updated_at", None)
                for section in row["sections"]:
                    section.pop("updated_at", None)
                for edit in row.get("history", []):
                    edit.pop("at", None)
        self.assertEqual(bulk.records, single.records)

    def test_media_and_admission(self):
        source = self.workspace / "chart.line.json"
        source.write_text(rb.dump(test_line_questions.CURVE), encoding="utf8")
        path = "chart.line.json"
        self.send("experiment", project=self.project, markdown="# 图\n\n![曲线](chart.line.json)",
                  files={path: str(source)})
        self.send("attach", target="E003", rev=1, name="说明", type="other", location="本机")
        before = rb.load()[0].sections["E003"]
        source.unlink()
        rename = dict(target="E003", rev=2, changes=dict(title="新图"))
        for changes in (dict(inputs=[]), dict(parent="E002", parent_rev=1),
                        dict(project="其他"), dict(files={path:str(source)})):
            self.reject("INVALID_FIELD", **dict(self.req, items=[rename, dict(self.items[2], changes=changes)]))
        self.reject("INVALID_FIELD", **dict(self.req, items=[dict(rename, changes=dict(title="![图](other.png)"))]))
        self.send(**dict(self.req, items=[rename]))
        after = rb.load()[0].sections["E003"]
        self.assertEqual(after["attachments"], before["attachments"])
        self.assertEqual(after["figures"][0]["digest"], before["figures"][0]["digest"])

    def test_legacy_time_retry_only(self):
        old = dict(self.req, op="edit_times", items=[
            dict(target=i["target"], rev=i["rev"], **i["changes"]) for i in self.items])
        self.reject("INVALID_FIELD", **old)
        result = self.send(**self.req)
        lines = self.log.read_text(encoding="utf8").splitlines()
        previous = json.loads(lines[-4])["checksum"]
        for i in range(-3, 0):
            event = json.loads(lines[i])
            event.pop("checksum")
            suffix = "batch" if i == -3 else "part"
            event["time_"+suffix] = event.pop("edit_"+suffix)
            previous = event["checksum"] = rb.checksum(previous, event)
            lines[i] = rb.dump(event)
        self.log.write_bytes(("\n".join(lines)+"\n").encode())
        before = self.log.read_bytes()
        self.assertEqual(self.send(**old)["view_status"], "stale")
        test_rb.LegacyLibrary.recover(self)
        self.assertEqual(self.send(**old), result)
        self.reject("REQUEST_CONFLICT", **self.req)
        self.assertEqual(self.log.read_bytes(), before)

    def test_admission(self):
        self.harness.owner("project", project="其他")
        self.send("experiment", project="其他", title="别处")
        for field in (dict(target="E001"), dict(skip_autocheck=False), dict(override_reason="x"), dict(items=[])):
            self.reject("INVALID_FIELD", **dict(self.req, **field))
        bad = [dict(self.items[0], target="E003"), dict(self.items[1], changes=dict(occurred_at="2026-02-30")),
               dict(self.items[2], rev=3), self.items[0]]
        result = self.harness.tool_call("submit", dict(self.req, items=self.items[:1]+bad))[0]
        self.assertEqual(result["error"]["code"], "INVALID_FIELD")
        issues = result["error"]["issues"]
        self.assertEqual([x["code"] for x in issues],
                         ["UNKNOWN_REF", "INVALID_FIELD", "REV_CONFLICT", "DUPLICATE"])
        self.assertNotIn("current_rev", issues[0])
        self.assertEqual(issues[2]["current_rev"], 2)
        for field in (dict(markdown="夹带"), dict(state="完成"), dict(rev=True), dict(occurred_at="")):
            self.reject("INVALID_FIELD", **dict(self.req, items=[self.items[0], dict(self.items[1], **field)]))
        self.reject("DUPLICATE", **dict(self.req, items=[self.items[0], dict(self.items[1], changes=dict(occurred_at=None))]))
        self.send("delete", target="E001/R1", rev=2)
        self.reject("RECORD_DELETED", **dict(self.req, items=[self.items[1], dict(self.items[2], rev=3)]))
        self.send("restore", target="E001/R1", rev=3)
        self.send("edit", target="E001/R1", rev=4, changes=dict(parent="E002", parent_rev=1))
        self.reject("REV_CONFLICT", **dict(self.req, items=[self.items[2]]))
        raw = rb.dump(dict(method="tools/call", params=dict(name="submit", arguments=self.req))).encode()
        with self.assertRaisesRegex(rb.Rejected, "分批"):
            service.parse_message(raw + b" "*service.BODY_LIMIT, "/mcp")

    def test_concurrent(self):
        def submit(i):
            return copy(self.harness).tool_call("submit", dict(self.req, request_id=str(i)))[0]
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(submit, [1, 2]))
        self.assertEqual(sorted(r.get("error", {}).get("code", "ok") for r in results), ["REV_CONFLICT", "ok"])
        self.assertEqual(rb.load()[0].records["E001"]["rev"], 4)

    def test_stdio_first(self):
        self.harness.tool_ok("list", dict(project=self.project, kind="R"))
        receipt = test_line_questions.LineQuestions.stdio(self, "submit", **self.req)
        self.assertEqual(receipt["count"], 3)
        after = self.log.read_bytes()
        self.assertEqual(self.send(**self.req), receipt)
        run, = self.harness.tool_ok("list", dict(project=self.project, kind="R"))[0]["records"]
        self.assertEqual((run["rev"], run["occurred_at"]), (4, self.items[2]["changes"]["occurred_at"]))
        self.assertEqual(self.log.read_bytes(), after)

    def test_interruption(self):
        initial = rb.load()[0]
        path = self.storage / initial.records["E001"]["path"]
        old = path.read_bytes()
        path.write_bytes(b"manual")
        self.reject("STORE_CONFLICT", **self.req)
        path.write_bytes(old)
        before = self.log.read_bytes()
        with patch.object(commands, "atomic", side_effect=OSError("full")):
            self.assertTrue(self.harness.tool_call("submit", self.req)[1])
        self.assertEqual(self.log.read_bytes(), before)
        write = projections.atomic
        def interrupt(dest, data):
            if dest == path:
                raise OSError("interrupted")
            write(dest, data)
        with patch.object(projections, "atomic", side_effect=interrupt):
            self.assertEqual(self.send(**self.req)["view_status"], "stale")
        self.assertEqual(path.read_bytes(), old)
        after = self.log.read_bytes()
        self.assertEqual(self.send(**self.req)["view_status"], "stale")
        self.assertEqual(self.log.read_bytes(), after)
        path.write_bytes(b"manual")
        with self.assertRaises(rb.Rejected):
            test_rb.LegacyLibrary.recover(self)
        self.assertEqual(path.read_bytes(), b"manual")
        path.write_bytes(old)
        test_rb.LegacyLibrary.recover(self)
        self.assertEqual(path.read_text(encoding="utf8"), rb.markdown(rb.load()[0].records["E001"]))
        self.assertNotIn("view_status", self.send(**self.req))
        lines = after.decode().splitlines()
        with self.assertRaises(rb.Rejected):
            history._replay("\n".join(lines[:-1]))
        last = json.loads(lines[-1])
        last.pop("checksum")
        last["edit_part"] = "wrong"
        last["checksum"] = rb.checksum(json.loads(lines[-2])["checksum"], last)
        with self.assertRaises(rb.Rejected):
            history._replay("\n".join(lines[:-1]+[rb.dump(last)]))

    def test_partial_publication(self):
        before = rb.load()[0]
        first, second = [self.storage / before.records[k]["path"] for k in ("E001", "E002")]
        old = second.read_bytes()
        write = projections.atomic
        def fail_second(path, content):
            if path == second:
                raise OSError("full")
            write(path, content)
        with patch.object(projections, "atomic", side_effect=fail_second):
            self.assertEqual(self.send(**self.req)["view_status"], "stale")
        current = rb.load()[0]
        self.assertEqual(first.read_text(encoding="utf8"), rb.markdown(current.records["E001"]))
        self.assertEqual(second.read_bytes(), old)
        test_rb.LegacyLibrary.recover(self)
        self.assertEqual(second.read_text(encoding="utf8"), rb.markdown(current.records["E002"]))
        projections.inspect_page(current)
