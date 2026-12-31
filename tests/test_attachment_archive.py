"""归档原位编辑的隔离单元测试。"""
from concurrent.futures import ThreadPoolExecutor
from copy import copy
from unittest.mock import patch

import rb
from src.research_box import commands, history, reading
from .service_fixture import ServiceFixture
from . import test_line_questions


class AttachmentArchiveTests(ServiceFixture):
    def setUp(self):
        super().setUp()
        self.open_project()
        env = self.environment()
        self.run_id = "E001/R1"
        self.send("experiment", project=self.project, markdown="# 阶段实验\n\n实验正文。")
        self.send("run", occurred_at="未知", target="E001", rev=1, inputs=[env], state="进行中",
                  markdown="# 阶段实验\n\n运行正文。")
        self.plain, self.third = self.workspace / "old.txt", self.workspace / "third.txt"
        self.plain.write_text("旧文本证据", encoding="utf-8")
        self.third.write_text("第三份证据", encoding="utf-8")
        self.chart = self.workspace / "curve.line.json"
        self.chart.write_text(rb.dump({"x": "step", "y": "Loss", "series": {"增强": [[0, 2.4], [500, 1.25]]}}), encoding="utf-8")
        self.send("attach", target=self.run_id, rev=2, name="旧文本", type="document", location=str(self.plain), save=True)
        self.send("report", target=self.run_id, rev=3, title="含图阶段报告",
                  markdown="# 含图阶段报告\n\n归档独有词甲\n\n![曲线](figs/curve.line.json)",
                  files={"figs/curve.line.json": str(self.chart)})
        self.send("attach", target=self.run_id, rev=4, name="第三份证据", type="document", location=str(self.third), save=True)
        self.rev = 5

    def edit_attachments(self, patches, **extra):
        r = self.send("edit", target=self.run_id, rev=self.rev, changes=dict(
            extra, attachments=[dict(item=i, archived=a) for i, a in patches]))
        self.rev = r["rev"]
        return r

    def show(self, **args):
        return self.harness.tool_ok("show", args)[0]

    def rows(self, query, **extra):
        return self.harness.tool_ok("list", dict(project=self.project, query=query, **extra))[0]["records"]

    def test_show_search_old_read_and_comment(self):
        fake = self.send("attach", target=self.run_id, rev=self.rev, name="普通报告型附件", type="report", location="lab:/old-report")
        self.assertEqual(fake["item"], 4)
        self.rev = base = fake["rev"]
        h = self.harness
        anchor = dict(kind="line", metric="Loss", path="figs/curve.line.json", series="增强", axis="step", x=500, value=1.25)
        status, _, reply = h.json_request("POST", "/api/owner/questions/add",
            dict(request_id="comment-old", project=self.project, target=self.run_id, rev=base, item=2, anchor=anchor, question="这个点如何得到？"),
            {"Origin": f"http://127.0.0.1:{h.port}", "Cookie": h.cookie})
        self.assertEqual((status, reply.get("id")), (200, "Q001"), reply)
        self.edit_attachments([(1, True), (2, True), (4, True)])
        current = self.show(id=self.run_id)
        self.assertEqual([(a["item"], a["name"]) for a in current["attachments"]], [(3, "第三份证据")])
        self.assertEqual(current["archived_count"], 3)
        full = self.show(id=self.run_id, include_archived=True)
        self.assertEqual([(a["item"], a.get("archived", False)) for a in full["attachments"]], [(1, True), (2, True), (3, False), (4, True)])
        self.assertEqual(self.show(id=self.run_id, rev=base, item=1)["text"], "旧文本证据")
        self.assertIn("归档独有词甲", self.show(id=self.run_id, rev=base, item=2)["markdown"])
        self.assertEqual(self.show(id=self.run_id, rev=base, item=2, file="figs/curve.line.json")["plugin"], "line")
        ordinary = self.show(id=self.run_id, rev=base, item=4)
        self.assertEqual(ordinary["type"], "report")
        self.assertNotIn("markdown", ordinary)
        comments = h.tool_ok("inbox", dict(kind="comment", project=self.project))[0]["comments"]
        self.assertEqual([(c["id"], c["anchor"]["path"]) for c in comments], [("Q001", "figs/curve.line.json")])
        for query in ("归档独有词甲", "含图阶段报告", "旧文本", "普通报告型附件"):
            self.assertEqual(self.rows(query), [], query)
        for query in ("归档独有词甲", "含图阶段报告", "普通报告型附件"):
            row, = self.rows(query, include_archived=True)
            self.assertEqual(row["id"], self.run_id)
            self.assertIs(row["match"]["archived"], True)
        report, = self.rows("归档独有词甲", include_archived=True)
        self.assertEqual((report["match"]["field"], report["match"]["show"]),
                         ("report.markdown", dict(id=self.run_id, rev=self.rev, item=2)))
        self.assertIn("归档独有词甲", self.show(**report["match"]["show"])["markdown"])
        plain, = self.rows("旧文本", include_archived=True)
        self.assertEqual((plain["match"]["field"], plain["match"]["item"]), ("attachments.name", 1))
        self.assertNotIn("item", plain["match"]["show"])
        self.assertEqual(self.show(**plain["match"]["show"], item=1)["text"], "旧文本证据")
        self.assertEqual([r["id"] for r in self.rows("实验正文")], ["E001"])
        third, = self.rows("第三份证据")
        self.assertEqual((third["match"]["item"], third["match"].get("archived", False)), (3, False))
        self.edit_attachments([(2, False)])
        shown = self.show(id=self.run_id)
        self.assertEqual(([a["item"] for a in shown["attachments"]], shown["archived_count"]), ([2, 3], 2))
        self.edit_attachments([(2, True), (3, True)])
        empty = self.show(id=self.run_id)
        self.assertEqual((empty["attachments"], empty["archived_count"]), ([], 4))
        self.assertTrue(all(a.get("archived") is True for a in self.show(id=self.run_id, include_archived=True)["attachments"]))
        self.assertEqual(len(h.tool_ok("inbox", dict(kind="comment", project=self.project))[0]["comments"]), 1)

    def test_supplement_revision_and_restore_keep_archived_and_content(self):
        self.send("attach", target=self.run_id, rev=self.rev, name="待补存", type="document", location=str(self.workspace/"later.txt"))
        self.rev += 1
        self.edit_attachments([(4, True), (2, True)])
        later = self.workspace/"later.txt"
        later.write_text("补存后的新文本", encoding="utf-8")
        r = self.send("attach", target=self.run_id, rev=self.rev, name="待补存", type="document", location=str(later), save=True)
        self.assertEqual((r["item"], r["rev"]), (4, self.rev + 1))
        self.rev = r["rev"]
        self.assertEqual(self.show(id=self.run_id, rev=self.rev, item=4)["text"], "补存后的新文本")
        new_md = "# 含图阶段报告\n\n归档独有词甲\n\n修订后正文乙\n\n![曲线](figs/curve.line.json)"
        r = self.send("report", target=self.run_id, rev=self.rev, item=2, title="含图阶段报告",
                      markdown=new_md, files={"figs/curve.line.json": str(self.chart)})
        self.assertEqual((r["item"], r["rev"]), (2, self.rev + 1))
        self.rev = r["rev"]
        raw = rb.load()[0].sections[self.run_id]
        self.assertIs(raw["reports"][0]["archived"], True)
        self.assertIs(raw["attachments"][2]["archived"], True)
        self.edit_attachments([(2, False)])
        raw = rb.load()[0].sections[self.run_id]
        self.assertNotIn("archived", raw["reports"][0])
        self.assertIs(raw["attachments"][2]["archived"], True)
        self.assertIn("修订后正文乙", self.show(id=self.run_id, rev=self.rev, item=2)["markdown"])
        self.assertIn("归档独有词甲", self.show(id=self.run_id, rev=5, item=2)["markdown"])
        self.edit_attachments([(4, False)])
        raw = rb.load()[0].sections[self.run_id]
        self.assertNotIn("archived", raw["attachments"][2])
        self.assertEqual(self.show(id=self.run_id, rev=self.rev, item=4)["text"], "补存后的新文本")

    def test_asset_skill_mix_and_forbidden(self):
        asset = self.send("asset", project=self.project, kind="环境", title="混排资产")["id"]
        self.send("attach", target=asset, rev=1, name="普通甲", type="document", location="lab:/alpha")
        self.harness.owner("attach_skill", target=asset, rev=2, name="技能甲", location="https://git.example.invalid/a.git")
        self.send("attach", target=asset, rev=3, name="普通乙", type="document", location="lab:/beta")
        self.harness.owner("attach_skill", target=asset, rev=4, name="技能乙", location="https://git.example.invalid/b.git")
        r = self.send("edit", target=asset, rev=5, changes={"attachments": [{"item": 3, "archived": True}]})
        self.assertEqual((r["rev"], r["attachments"]), (6, [{"item": 3, "archived": True}]))
        for item in (2, 4):
            self.reject("FORBIDDEN", op="edit", target=asset, rev=6, changes={"attachments": [{"item": item, "archived": True}]})
        raw = rb.load()[0].sections[asset]["attachments"]
        self.assertEqual([a["type"] for a in raw], ["document", "skill", "document", "skill"])
        self.assertIs(raw[2]["archived"], True)
        self.harness.owner("withdraw_skill", target=asset, rev=6, item=2)
        raw = rb.load()[0].sections[asset]["attachments"]
        self.assertEqual([(a["type"], a["name"], a.get("archived")) for a in raw],
                         [("document", "普通甲", None), ("document", "普通乙", True), ("skill", "技能乙", None)])
        plain = self.show(id=asset)
        self.assertEqual(([(a.get("item"), a["name"]) for a in plain["attachments"]], plain["archived_count"]),
                         ([(1, "普通甲"), (None, "技能乙")], 1))
        full = self.show(id=asset, include_archived=True)
        self.assertEqual([(a.get("item"), a["name"], a.get("archived", False)) for a in full["attachments"]],
                         [(1, "普通甲", False), (2, "普通乙", True), (None, "技能乙", False)])

    def test_invalid_patch_duplicates_and_partial(self):
        invalid = [[], [{}], [{"item": 1}], [{"archived": True}], [{"item": 1, "archived": 1}], [{"item": 1, "archived": "true"}],
                   [{"item": 1, "archived": None}], [{"item": 1, "archived": True, "name": "改名"}], [{"item": 1, "archived": True, "skip_autocheck": True}],
                   [{"item": True, "archived": True}], [{"item": 1.0, "archived": True}], [{"item": 0, "archived": True}], [{"item": -1, "archived": True}],
                   [{"item": 4, "archived": True}], [{"item": 1, "archived": True}, {"item": 1, "archived": False}]]
        for patches in invalid:
            with self.subTest(patches=patches):
                self.reject("INVALID_FIELD", op="edit", target=self.run_id, rev=self.rev, changes={"attachments": patches})
        for extra in ({"skip_autocheck": True}, {"override_reason": "保留原文"}):
            self.reject("INVALID_FIELD", op="edit", target=self.run_id, rev=self.rev,
                        changes={"attachments": [{"item": 1, "archived": True}], **extra})
        self.edit_attachments([(1, True)])
        previous = self.rev
        r = self.edit_attachments([(1, True), (2, True)])
        self.assertEqual((r["rev"], r["attachments"]), (previous + 1, [{"item": 2, "archived": True}]))
        self.reject("DUPLICATE", op="edit", target=self.run_id, rev=self.rev,
                    changes={"attachments": [{"item": 1, "archived": True}, {"item": 2, "archived": True}]})
        self.assertIs(rb.load()[0].sections[self.run_id]["reports"][0]["archived"], True)

    def test_same_parent_batch_atomic_retry_and_conflict(self):
        r = self.send("attach", target="E001", rev=self.rev, name="实验附件", type="document", location="lab:/exp")
        self.assertEqual((r["item"], r["rev"]), (1, self.rev + 1))
        self.rev = r["rev"]
        batch = dict(op="edit", request_id="archive-batch-01", project=self.project, items=[
            dict(target="E001", rev=self.rev, changes=dict(occurred_at="2026-03-01", attachments=[{"item": 1, "archived": True}])),
            dict(target=self.run_id, rev=self.rev, changes=dict(occurred_at="2026-03-02",
                 attachments=[{"item": 1, "archived": True}, {"item": 2, "archived": True}]))])
        receipt = self.harness.tool_ok("submit", batch)[0]
        self.assertEqual(receipt, dict(ok=True, count=2, request_id="archive-batch-01", revs={"E001": 8}))
        self.rev = 8
        root = self.show(id="E001")
        self.assertEqual((root["occurred_at"], root["attachments"], root["archived_count"]), ("2026-03-01", [], 1))
        self.assertIs(self.show(id="E001", include_archived=True)["attachments"][0]["archived"], True)
        run = self.show(id=self.run_id, include_archived=True)
        self.assertEqual(run["occurred_at"], "2026-03-02")
        self.assertEqual([a.get("archived", False) for a in run["attachments"]], [True, True, False])
        ledger = self.storage / rb.LOG
        after = ledger.read_bytes()
        self.assertEqual(self.harness.tool_ok("submit", batch)[0], receipt)
        self.assertEqual(ledger.read_bytes(), after)
        self.reject("REV_CONFLICT", **dict(batch, request_id="archive-batch-stale"))
        bad = dict(op="edit", request_id="archive-batch-bad", project=self.project, items=[
            dict(target=self.run_id, rev=self.rev, changes=dict(attachments=[{"item": 1, "archived": False}])),
            dict(target="E001", rev=self.rev, changes=dict(attachments=[{"item": 1, "archived": 1}]))])
        self.reject("INVALID_FIELD", **bad)
        self.assertIs(self.show(id=self.run_id, include_archived=True)["attachments"][0]["archived"], True)

    def confirm(self, rev):
        reading.confirm(dict(project=self.project, items=[dict(id="E001", rev=rev)]))

    def changes(self, rev, read_rev):
        return reading.changes(dict(project=self.project, id="E001", rev=rev, read_rev=read_rev))["changes"]

    def test_unread_and_changes_for_archive_and_revision(self):
        base = self.rev
        self.confirm(base)
        self.edit_attachments([(1, True), (2, True)])
        rev_a = self.rev
        self.assertEqual(reading.preferences(rb.load()[0])["E001"], base)
        self.assertEqual([(c["key"], c["kind"], c["label"], c["item"]) for c in self.changes(rev_a, base)],
                         [(self.run_id, "archive", "已归档 · 旧文本", 1), (self.run_id, "archive", "已归档 · 含图阶段报告", 2)])
        self.confirm(rev_a)
        self.edit_attachments([(2, False)])
        rev_b = self.rev
        self.assertEqual([(c["key"], c["kind"], c["label"], c["item"]) for c in self.changes(rev_b, rev_a)],
                         [(self.run_id, "archive", "已恢复 · 含图阶段报告", 2)])
        self.assertEqual(reading.preferences(rb.load()[0])["E001"], rev_a)
        self.confirm(rev_b)
        new_md = "# 含图阶段报告\n\n归档独有词甲\n\n新增正文乙。\n\n![曲线](figs/curve.line.json)"
        r = self.send("report", target=self.run_id, rev=self.rev, item=2, title="含图阶段报告",
                      markdown=new_md, files={"figs/curve.line.json": str(self.chart)})
        self.rev = r["rev"]
        changes = self.changes(self.rev, rev_b)
        self.assertEqual([(c["key"], c["kind"], c["label"], c["item"]) for c in changes], [(self.run_id, "markdown", "正文", 2)])
        self.assertIn("新增正文乙", changes[0]["after"])
        self.assertNotIn("新增正文乙", changes[0]["before"])
        self.assertEqual(reading.preferences(rb.load()[0])["E001"], rev_b)

    def test_move_trash_and_mixed_search(self):
        self.send("report", target=self.run_id, rev=5, title="位置报告", location="lab:/absent")
        self.send("attach", target=self.run_id, rev=6, name="旧文本", type="other", location="lab:/later")
        self.rev = 7
        self.plain.unlink()
        self.chart.unlink()
        self.edit_attachments([(1, True), (2, True), (4, True)])
        copy = (self.storage / rb.load()[0].records["E001"]["path"]).read_text(encoding="utf8")
        self.assertEqual(copy.count("[已归档]"), 3)
        duplicate, failed, _ = self.harness.tool_call("submit", dict(
            op="report", request_id="dup", target=self.run_id, rev=8, title="位置报告", location="lab:/new"))
        self.assertTrue(failed)
        self.assertEqual((duplicate["error"]["item"], duplicate["error"]["archived"]), (4, True))
        self.assertIn("归档独有词甲", copy)
        row, = self.rows("旧文本")
        self.assertEqual(row["match"]["item"], 5)
        stdio = test_line_questions.LineQuestions.stdio
        self.assertIn("attachments", stdio(self, "describe")["actions"]["submit"]["edit"])
        match, = stdio(self, "list", project=self.project, query="位置报告", include_archived=True)["records"]
        self.assertEqual(match["match"]["show"], dict(id=self.run_id, rev=8, item=4))
        self.assertTrue(self.show(**match["match"]["show"])["archived"])
        self.assertEqual(self.show(id="E001")["sections"][1]["archived_count"], 3)
        self.send("experiment", project=self.project, markdown="# 第二实验")
        self.send("edit", target=self.run_id, rev=8, changes=dict(parent="E002", parent_rev=1))
        moved = "E002/R1"
        self.send("edit", target=moved, rev=2, changes=dict(state="完成"))
        self.send("delete", target=moved, rev=3)
        patch = dict(attachments=[dict(item=4, archived=False)])
        self.reject("RECORD_DELETED", op="edit", target=moved, rev=4, changes=patch)
        self.send("restore", target=moved, rev=4)
        self.assertEqual(self.show(id=moved)["archived_count"], 3)
        self.send("edit", target=moved, rev=5, changes=patch)
        self.assertEqual(self.show(id=moved)["archived_count"], 2)

    def test_concurrent_and_stale_receipt(self):
        def submit(item):
            req = dict(op="edit", target=self.run_id, rev=5, request_id=f"race-{item}",
                       changes=dict(attachments=[dict(item=item, archived=True)]))
            return copy(self.harness).tool_call("submit", req)[0]
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(submit, [1, 2]))
        self.assertEqual(sorted(r.get("error", {}).get("code", "ok") for r in results), ["REV_CONFLICT", "ok"])
        request = dict(op="edit", target=self.run_id, rev=6, request_id="stale",
                       changes=dict(attachments=[dict(item=3, archived=True)], markdown="# 合并修改"))
        with patch.object(commands, "publish", side_effect=OSError):
            self.assertEqual(self.send(**request)["view_status"], "stale")
        self.assertEqual(self.send(**request)["rev"], 7)
        current = self.show(id=self.run_id)
        self.assertEqual((current["archived_count"], current["markdown"]), (2, "# 合并修改"))
        self.assertEqual(current["history"][-1]["attachments"], request["changes"]["attachments"])

    def test_hand_edit_replay_and_restart(self):
        path = self.storage / rb.load()[0].records["E001"]["path"]
        original = path.read_bytes()
        path.write_bytes(original + b"\nmanual")
        request = dict(op="edit", request_id="archive-hand", target=self.run_id, rev=self.rev,
                       changes={"attachments": [{"item": 2, "archived": True}]})
        ledger = self.storage / rb.LOG
        before = ledger.read_bytes()
        error, failed, _ = self.harness.tool_call("submit", request)
        self.assertTrue(failed)
        self.assertEqual(error["error"]["code"], "STORE_CONFLICT")
        self.assertEqual(ledger.read_bytes(), before)
        path.write_bytes(original)
        receipt = self.harness.tool_ok("submit", request)[0]
        self.assertEqual((receipt["rev"], receipt["attachments"]), (self.rev + 1, [{"item": 2, "archived": True}]))
        after = ledger.read_bytes()
        self.assertNotEqual(after, before)
        self.assertEqual(self.harness.tool_ok("submit", request)[0], receipt)
        self.assertEqual(ledger.read_bytes(), after)
        self.assertIs(rb.load()[0].sections[self.run_id]["reports"][0]["archived"], True)
        self.assertIs(history._replay(after.decode("utf-8")).sections[self.run_id]["reports"][0]["archived"], True)
        self.harness.close()
        self.thread.join(timeout=3)
        self.start_server()
        shown = self.show(id=self.run_id)
        self.assertEqual(([a["item"] for a in shown["attachments"]], shown["archived_count"]), ([1, 3], 1))
        self.assertIn("归档独有词甲", self.show(id=self.run_id, rev=receipt["rev"], item=2)["markdown"])
