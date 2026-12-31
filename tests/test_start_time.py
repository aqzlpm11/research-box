"""Start-time admission, legacy replay and service-local day keys."""
from unittest.mock import patch

import rb
from src.research_box import commands, retrieval
from . import test_line_questions
from .service_fixture import ServiceFixture


class StartTime(ServiceFixture):
    def setUp(self):
        super().setUp()
        self.open_project()

    def test_run_start_required(self):
        self.send("experiment", project=self.project, markdown="# 起点")
        h = self.harness
        stdio = test_line_questions.LineQuestions.stdio
        info = h.tool_ok("describe", {})[0]
        actions = info["actions"]["submit"]
        self.assertIn("occurred_at", actions["run"]["required"])
        self.assertNotIn("occurred_at", actions["run"]["optional"])
        self.assertIn("occurred_at", actions["experiment"]["optional"])
        self.assertEqual(stdio(self, "describe")["actions"]["submit"]["run"], actions["run"])
        req = dict(op="run", target="E001", rev=1, inputs=[self.environment()],
                   state="未知", markdown="# 2026-04-09", request_id="missing")
        headers = {"Origin": f"http://127.0.0.1:{h.port}", "Cookie": h.cookie}
        ledger = self.storage / rb.LOG
        page = self.storage / "index.html"
        before = ledger.read_bytes(), page.read_bytes()
        for fields in [{}, {"skip_autocheck": True}] + [dict(occurred_at=x) for x in
                (None, "", " ", 123, False, [], "2026-02-30", "2026-02-01T01:02:03")]:
            bad = dict(req, **fields)
            error = h.tool_call("submit", bad)[0]["error"]
            self.assertEqual((error["code"], error["field"]), ("INVALID_FIELD", "occurred_at"))
            self.assertIn("不要重新启动", error["message"])
            self.assertNotEqual(h.request("POST", "/api/submit", bad, headers)[0], 200)
        self.assertEqual(stdio(self, "submit", **req)["error"]["field"], "occurred_at")
        self.assertEqual(before, (ledger.read_bytes(), page.read_bytes()))
        first = dict(req, request_id="known", occurred_at="未知", state="失败")
        receipt = stdio(self, "submit", **first)
        self.assertEqual(receipt["id"], "E001/R1")
        self.assertEqual(self.send(**first), receipt)
        self.assertEqual(self.send("run", target="E001", rev=2, inputs=req["inputs"],
                                   title="日期", occurred_at="2026-04-09")["id"], "E001/R2")

    def test_legacy_run_retry(self):
        self.send("experiment", project=self.project, title="旧实验")
        req = dict(op="run", target="E001", rev=1, inputs=[self.environment()],
                   state="进行中", title="旧运行", request_id="pre-upgrade")
        with patch.object(commands, "check_start"):
            original = self.send(**req)
        self.send("update", target="E001/R1", rev=2, state="完成", result="完成")
        stdio = test_line_questions.LineQuestions.stdio
        self.assertEqual(stdio(self, "submit", **req), original)
        self.reject("REQUEST_CONFLICT", **req, occurred_at="未知")
        self.assertFalse(stdio(self, "show", id="E001/R1", rev=2).get("occurred_at"))
        self.assertEqual(rb.load()[0].records["E001"]["rev"], 3)

    def test_legacy_and_retry(self):
        legacy = "2026-04-09 13:25:46.123456"
        request = dict(op="experiment", project=self.project, title="旧实验",
                       occurred_at=legacy, request_id="before-upgrade")
        with patch.object(commands, "check_start"):
            original = self.send(**request)
        path = self.storage / rb.load()[0].records["E001"]["path"]
        before = path.read_bytes()
        stdio = test_line_questions.LineQuestions.stdio
        self.assertEqual(stdio(self, "submit", **request), original)
        self.assertIn("开始时间", stdio(self, "describe")["occurred_at"])
        self.assertEqual(path.read_bytes(), before)
        self.assertIn("- 实际时间：" + legacy, before.decode())
        self.reject("DUPLICATE", op="edit", target="E001", rev=1, changes=dict(occurred_at=legacy))
        self.send("edit", target="E001", rev=1, changes=dict(occurred_at=legacy, title="换标题"))
        self.assertEqual(stdio(self, "show", id="E001")["occurred_at"], legacy)
        self.assertEqual(retrieval.start_key(legacy)["label"], "2026-04-09 13:25:46")
        self.assertIsNone(retrieval.start_key("旧值异常"))
        self.assertLess(retrieval.start_key(legacy)["instant"],
                        retrieval.start_key(legacy[:-1]+"7")["instant"])

    def test_admission(self):
        self.send("experiment", project=self.project, title="起点", occurred_at="未知")
        env = self.environment()
        for invalid in ("2026-02-30", "2026-04-09 03:10:05Z", "2026-04-09T03:10Z",
                        "2026-04-09T03:10:00", "2026-04-09T03:10:00.100Z",
                        "2026-04-09T03:10:00+08:60", "2026-04-09T24:00:00Z",
                        "2026-04-09T13:10:00-2400", "2026-04-09T13:10:00+24:00", 1):
            self.reject("INVALID_FIELD", op="experiment", project=self.project, title="无效", occurred_at=invalid)
        self.reject("INVALID_FIELD", op="run", target="E001", title="运行", inputs=[env],
                    rev=1, occurred_at="2026-04-09T00:00")
        self.send("run", target="E001", title="启动", inputs=[env], rev=1, occurred_at="2026-04-09T00:00:00Z")
        batch = dict(op="edit", request_id="bad-batch", project=self.project, items=[
            dict(target="E001", rev=2, changes=dict(title="不应写入")),
            dict(target="E001/R1", rev=2, changes=dict(occurred_at="2026-04-09T12:11"))])
        result, failed, _ = self.harness.tool_call("submit", batch)
        self.assertTrue(failed)
        issue, = result["error"]["issues"]
        self.assertEqual((issue["index"], issue["field"]), (1, "occurred_at"))
        self.assertIn("+08:00", issue["message"])
        self.assertEqual(rb.load()[0].records["E001"]["rev"], 2)

    def test_empty_legacy_run(self):
        env = self.environment()
        self.send("experiment", project=self.project, title="旧时间")
        with patch.object(commands, "check_start"):
            self.send("run", target="E001", rev=1, title="无时间", inputs=[env])
        self.reject("DUPLICATE", op="edit", target="E001/R1", rev=2, changes=dict(occurred_at=""))
        self.send("edit", target="E001/R1", rev=2, changes=dict(occurred_at="", title="保留空值"))
        self.assertEqual(rb.load()[0].sections["E001/R1"]["occurred_at"], "")

    def test_inference(self):
        env = self.environment()
        self.send("experiment", project=self.project, title="甲", occurred_at="2025-10-01")
        self.send("experiment", project=self.project, title="乙")
        stamp = "2026-04-09T10:11:12+08:00"
        day = retrieval.start_key(stamp)["day"]
        for rev, value in enumerate([day, stamp, "2025-01-01"], 1):
            self.send("run", target="E001", rev=rev, inputs=[env], title=str(rev),
                      state="完成", occurred_at=value)

        def check(date, inferred=True, key="E001", **where):
            data = self.harness.tool_ok("show", dict(id=key, **where))[0]
            self.assertEqual((data["display_date"], data["date_inferred"]), (date, inferred))

        check("2025-10-01", False)
        self.send("edit", target="E001", rev=4, changes=dict(occurred_at=None))
        check("2025-01-01")
        self.send("delete", target="E001/R3", rev=5)
        check(stamp)
        listed = test_line_questions.LineQuestions.stdio(self, "list", project=self.project, query="甲")
        self.assertEqual(listed["records"][0]["display_date"], stamp)
        self.send("restore", target="E001/R3", rev=6)
        check("2025-01-01")
        self.send("edit", target="E001/R3", rev=7, changes=dict(parent="E002", parent_rev=1))
        check(stamp)
        check("2025-01-01", key="E002")
        check("2025-01-01", rev=7)
        check("2025-10-01", False, rev=4)
        row = rb.load()[0].records["E001"]
        row["sections"][2]["body"] = "- 状态：待执行"
        self.assertEqual(retrieval.experiment_meta(row)["display_date"], day)
