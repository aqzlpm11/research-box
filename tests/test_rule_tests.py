"""Rule-test cases and baseline/candidate comparison, only with temporary libraries and fake models."""
import json
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from . import test_autocheck as base
STORE = "autocheck-tests.local.json"
SCOPES = (["实验标题"], ["运行输入"], ["运行正文"], ["报告"], ["其他"])
RUN_BODY = {"op": "edit", "target": "E001/R1", "before": {"markdown": "# 运行\n基线正文"}, "changes": {"markdown": "# 运行\n新正文"}}
RUN_INPUTS = {"op": "edit", "target": "E001/R1", "before": {"markdown": "# 基线复测", "inputs": [{"role": "环境", "ref": "A001"}]}, "changes": {"inputs": [{"role": "环境", "ref": "A001"}, {"role": "模型", "ref": "A002"}]}}
TITLE_DIRECT = {"op": "edit", "target": "E001", "before": {"markdown": "# 原题\n正文"}, "changes": {"title": "新题"}}
TITLE_MD = {"op": "edit", "target": "E001", "before": {"markdown": "# 原题\n正文"}, "changes": {"markdown": "# 新题\n正文"}}
ASSETS = {"op": "edit", "target": "E001/R1", "changes": {"inputs": [{"role": "模型", "ref": "A001", "detail": "使用资产目录中的基线"}]}, "assets": {"A001": {"title": "基线模型", "kind": "模型", "version": "v1"}}}
MEDIA = [
    {"path": "audio/a.wav", "type": "audio", "player": True, "source": 1},
    {"path": "audio/b.wav", "type": "audio", "player": True, "source": 1},
    {"path": "audio/c.wav", "type": "audio", "player": False},
    {"path": "image/p.png", "type": "image"}
]
AUDIO = {"op": "edit", "target": "E001/R1", "before": {"markdown": "# 运行\n![旧](audio/old.wav)", "media": [{"path": "audio/old.wav", "type": "audio", "player": True, "source": 1}]}, "changes": {"markdown": "# 运行\n![一](audio/a.wav) ![二](audio/b.wav) ![三](audio/c.wav) ![图](image/p.png)", "media": MEDIA}}

def _unpack(value):
    return value["result"] if value.get("ok") is True and isinstance(value.get("result"), dict) else value

def make_case(name="边界样例", expect=None, basis="仅依据公开合成材料判断", sample=None):
    return {"name": name, "sample": sample if sample is not None else RUN_BODY, "expect": {"AC03": "reject"} if expect is None else expect, "basis": basis}

class RuleTests(unittest.TestCase):

    def setUp(self):
        self.h = base.AutoCheckTests()
        self.addCleanup(self.h.doCleanups)
        self.addCleanup(self.h.tearDown)
        self.h.setUp()
        self.h.mode("required")

    def read(self, **query):
        return self.h.harness.tool_ok("inbox", dict(kind="tests", **query))[0]

    def web(self, action, body, status=200):
        return self.h.post("owner/autocheck/tests/" + action, body, status)

    def raw(self, action, body, headers=None):
        return self.h.harness.json_request("POST", "/api/owner/autocheck/tests/" + action, body, headers)

    def store(self):
        return self.h.base / STORE

    def policy_bytes(self):
        return (self.h.base / base.ac.POLICY).read_bytes()

    def suggest(self, c, rid, **extra):
        args = dict(kind="tests", request_id=rid, policy_rev=self.read()["policy_rev"], case=c)
        args.update(extra)
        return self.h.harness.tool_call("suggest", args)

    def save(self, c, rid, **extra):
        req = dict(request_id=rid, policy_rev=self.read()["policy_rev"], action="save", case=c)
        req.update(extra)
        return self.web("decide", req)

    def evaluate(self, rid, **fields):
        req = dict(request_id=rid, policy_rev=self.read()["policy_rev"])
        req.update(fields)
        return self.web("evaluate", req)

    def snapshot(self):
        view = self.read()
        return view["cases"], view["scores"], self.policy_bytes(), (self.h.base / base.rb.LOG).read_bytes(), len(self.h.calls)

    def test_read_permissions_transports_and_suggest(self):
        h = self.h
        start = h.count()
        p = h.scoped(*SCOPES)
        policy = self.policy_bytes()
        expected = dict(policy_rev=p["policy_rev"], rules=p["rules"], scope_options=list(base.ac.SCOPES), cases=[], proposals=[], evaluations=[], scores={}, pending=0)
        snap = self.read()
        self.assertEqual(set(snap), set(expected))
        self.assertEqual(snap, expected)
        self.assertEqual(self.web("read", {}), snap)
        headers = {"Cookie": h.harness.cookie, "Origin": f"http://127.0.0.1:{h.harness.port}"}
        for action in ("read", "preview", "decide", "evaluate"):
            for hdr in (None, dict(headers, Origin="http://example.invalid")):
                code, _, _ = self.raw(action, {}, hdr)
                self.assertEqual(code, 403, (action, hdr))
        decide = dict(request_id="agent-decide", policy_rev=p["policy_rev"], action="save", case=make_case())
        self.assertTrue(h.harness.tool_call("decide", decide)[1])
        self.assertTrue(h.stdio("decide", decide)["isError"])
        self.assertEqual(self.read(), snap)
        self.assertEqual(_unpack(h.stdio("inbox", {"kind": "tests"})["structuredContent"]), self.web("read", {}))
        c1 = make_case("新增提案甲")
        args = dict(kind="tests", request_id="s1", policy_rev=p["policy_rev"], case=c1)
        receipt, failed, _ = h.harness.tool_call("suggest", args)
        self.assertFalse(failed)
        self.assertEqual(receipt, {"id": "TP001", "status": "待审"})
        self.assertEqual(h.harness.tool_ok("suggest", args)[0], receipt)
        self.assertTrue(h.harness.tool_call("suggest", dict(args, case=dict(c1, name="换名")))[1])
        self.assertEqual(self.read()["pending"], 1)
        c2 = make_case("新增提案乙", expect={"AC03": "allow"})
        reply = h.stdio("suggest", dict(kind="tests", request_id="s2", policy_rev=p["policy_rev"], case=c2))
        self.assertFalse(reply["isError"])
        self.assertEqual(_unpack(reply["structuredContent"]), {"id": "TP002", "status": "待审"})
        after = self.web("read", {})
        self.assertEqual(_unpack(h.stdio("inbox", {"kind": "tests"})["structuredContent"]), after)
        self.assertEqual([item["id"] for item in after["proposals"]], ["TP002", "TP001"])
        self.assertEqual(after["cases"], [])
        self.assertEqual(after["pending"], 2)
        tp = self.read(id="TP001")
        self.assertEqual({k: tp[k] for k in ("case", "status", "rules", "policy_rev")}, dict(case=c1, status="待审", rules=p["rules"], policy_rev=p["policy_rev"]))
        for extra in ({"action": "save"}, {"status": "已批准"}, {"owner": True}, {"save": True}):
            bad = dict(kind="tests", request_id="bad-" + next(iter(extra)), policy_rev=p["policy_rev"], case=make_case(), **extra)
            self.assertTrue(h.harness.tool_call("suggest", bad)[1], extra)
        self.assertEqual(len(self.read()["proposals"]), 2)
        self.assertEqual((len(h.calls), h.count(), self.policy_bytes(), self.read()["cases"]), (0, start, policy, []))

    def test_owner_lifecycle_review_and_versions(self):
        h = self.h
        p = h.mode("required")
        rev = p["policy_rev"]
        start = h.count()
        c1, c2, c3 = make_case("初版用例"), make_case("修订版本乙", basis="依据乙"), make_case("直接修订丙", expect={"AC03": "allow"})
        reply, failed, _ = self.suggest(c1, "s1")
        self.assertFalse(failed)
        self.assertEqual(reply["id"], "TP001")
        decision = dict(request_id="d1", policy_rev=rev, action="save", id="TP001", case=c1)
        self.assertEqual(self.web("decide", decision), {"id": "TC001", "rev": 1, "status": "已批准"})
        stored = dict(c1, id="TC001", rev=1)
        self.assertEqual(self.read()["cases"], [stored])
        self.assertEqual(self.read(id="TC001"), stored)
        self.assertEqual(self.web("decide", decision), {"id": "TC001", "rev": 1, "status": "已批准"})
        self.web("decide", dict(decision, case=make_case("异文")), 409)
        self.assertEqual(self.read()["pending"], 0)
        tp = self.read(id="TP001")
        self.assertEqual((tp["status"], tp["approved"]), ("已批准", {"id": "TC001", "rev": 1}))
        reply, failed, _ = self.suggest(c2, "s2", case_id="TC001", rev=1)
        self.assertFalse(failed)
        self.assertEqual(reply["id"], "TP002")
        changed = self.web("decide", dict(request_id="d2", policy_rev=rev, action="save", id="TP002", case_id="TC001", rev=1, case=c2))
        self.assertEqual(changed, {"id": "TC001", "rev": 2, "status": "已批准"})
        self.assertEqual(self.read()["cases"], [dict(c2, id="TC001", rev=2)])
        self.assertEqual(self.read(id="TC001", rev=1), stored)
        tp = self.read(id="TP002")
        self.assertEqual((tp["case_id"], tp["rev"], tp["approved"]), ("TC001", 1, dict(id=changed["id"],rev=changed["rev"])))
        self.assertTrue(h.harness.tool_call("inbox", dict(kind="tests", id="TC001", rev=99))[1])
        self.assertTrue(h.harness.tool_call("inbox", dict(kind="tests", id="TC001", rev=0))[1])
        direct = self.web("decide", dict(request_id="d3", policy_rev=rev, action="save", case_id="TC001", rev=2, case=c3))
        self.assertEqual((direct["id"], direct["rev"]), ("TC001", 3))
        self.assertEqual(self.read(id="TC001", rev=2), dict(c2, id="TC001", rev=2))
        self.assertEqual(self.read()["cases"], [dict(c3, id="TC001", rev=3)])
        c4 = make_case("新增用例丁", expect={"AC01": "allow"})
        self.assertEqual(self.save(c4, "d4"), {"id": "TC002", "rev": 1, "status": "已批准"})
        self.assertEqual([c["id"] for c in self.read(rule_id="AC01")["cases"]], ["TC002"])
        self.assertEqual([c["id"] for c in self.read(rule_id="AC03")["cases"]], ["TC001"])
        self.assertEqual(self.read(rule_id="AC01")["proposals"], [])
        c5 = make_case("将被拒绝")
        reply, failed, _ = self.suggest(c5, "s3")
        self.assertFalse(failed)
        self.assertEqual(reply["id"], "TP003")
        self.assertEqual(self.web("decide", dict(request_id="d5", policy_rev=rev, action="reject", id="TP003")), {"id": "TP003", "status": "已拒绝"})
        self.assertEqual(self.read()["pending"], 0)
        self.assertEqual(self.read(id="TP003")["status"], "已拒绝")
        policy = self.policy_bytes()
        self.web("decide", dict(request_id="old-rev", policy_rev=rev, action="save", case_id="TC001", rev=1, case=make_case("旧版覆盖")), 409)
        self.web("decide", dict(request_id="old-policy-a", policy_rev=rev - 1, action="save", case=make_case("过期")), 409)
        self.web("decide", dict(request_id="old-policy-b", policy_rev=rev - 1, action="remove", case_id="TC001", rev=3), 409)
        reply, failed, _ = self.suggest(make_case("过时提案"), "s4")
        self.assertFalse(failed)
        p2 = h.scoped(*SCOPES)
        self.assertNotEqual(p2["policy_rev"], rev)
        policy2 = self.policy_bytes()
        self.web("decide", dict(request_id="old-approve", policy_rev=p2["policy_rev"], action="save", id="TP004", case=make_case("过时提案")), 409)
        self.assertEqual(self.read(id="TP004")["status"], "待审")
        self.web("decide", dict(request_id="old-reject", policy_rev=rev, action="reject", id="TP004"), 409)
        self.assertEqual(self.web("decide", dict(request_id="reject-old", policy_rev=p2["policy_rev"], action="reject", id="TP004")), {"id": "TP004", "status": "已拒绝"})
        removed = self.web("decide", dict(request_id="rm1", policy_rev=p2["policy_rev"], action="remove", case_id="TC002", rev=1))
        self.assertEqual(removed, {"id": "TC002", "rev": 2, "status": "已移除"})
        self.assertEqual(self.read()["cases"], [dict(c3, id="TC001", rev=3)])
        self.assertEqual(self.read(id="TC002"), dict(c4, id="TC002", rev=2, removed=True))
        self.assertEqual(self.read(id="TC002", rev=1), dict(c4, id="TC002", rev=1))
        self.assertEqual(self.read(rule_id="AC01")["cases"], [])
        self.web("decide", dict(request_id="rm2", policy_rev=p2["policy_rev"], action="remove", case_id="TC002", rev=1), 409)
        self.assertEqual((len(h.calls), h.count()), (0, start))
        self.assertNotEqual(policy, policy2)
        self.assertEqual(self.policy_bytes(), policy2)

    def test_preview_samples_privacy_and_invalid_input(self):
        h = self.h
        start = h.count()
        p = h.scoped(*SCOPES)
        ledger, policy = (h.base / base.rb.LOG).read_bytes(), self.policy_bytes()
        previews = [(RUN_INPUTS, ["运行输入"], ["AC02"]), (TITLE_DIRECT, ["实验标题"], ["AC01"]), (TITLE_MD, ["实验标题"], ["AC01"]), (AUDIO, ["运行正文"], ["AC03"]), (ASSETS, ["运行输入"], ["AC02"]), ]
        for sample, scopes, applied in previews:
            view = self.web("preview", {"sample": sample})
            self.assertEqual((view["scopes"], view["applied"]), (scopes, applied))
            self.web("preview", {"sample": sample})
        ctx = self.web("preview", {"sample": TITLE_DIRECT})["context"]
        self.assertEqual(ctx["after"]["title"], "新题")
        self.assertNotIn("markdown", ctx["after"])
        self.assertEqual(self.web("preview", {"sample": TITLE_MD})["context"]["after"]["title"], "新题")
        inputs = self.web("preview", {"sample": RUN_INPUTS})["context"]["changes"]["inputs"]
        self.assertTrue(any(item.get("role") == "模型" and item.get("ref") == "A002" for item in inputs))
        self.assertEqual(self.web("preview", {"sample": AUDIO})["context"]["media"], MEDIA)
        assets_ctx = self.web("preview", {"sample": ASSETS})["context"]
        self.assertEqual(assets_ctx["当前资产目录（不证明实际使用版本）"], ASSETS["assets"])
        self.assertFalse(self.store().exists())
        self.assertEqual((len(h.calls), h.count(), (h.base / base.rb.LOG).read_bytes(), self.policy_bytes()), (0, start, ledger, policy))
        # Store five public synthetic cases; their names and bases are private markers.
        entries = [
            ("私有用例名甲", {"AC02": "allow", "AC03": "not_applicable"}, RUN_INPUTS, "私有依据标记甲"),
            ("实验标题直改", {"AC01": "allow"}, TITLE_DIRECT, "私有依据标记题"),
            ("私有用例名乙", {"AC03": "reject"}, AUDIO, "私有依据标记乙"),
            ("改题正文", {"AC01": "allow"}, TITLE_MD, "私有依据标记文"),
            ("资产背景", {"AC02": "allow"}, ASSETS, "私有依据标记资产")
        ]
        formal = []
        for i, (name, expect, sample, basis) in enumerate(entries, 1):
            case = make_case(name, expect, basis, sample)
            self.assertEqual(self.save(case, "save-%d" % i), {"id": "TC%03d" % i, "rev": 1, "status": "已批准"})
            formal.append(dict(case, id="TC%03d" % i, rev=1))
        self.assertEqual(self.read()["cases"], formal)
        orig = next(rule for rule in p["rules"] if rule["id"] == "AC03")
        marker = "候选规则文字标记"
        def answer(call):
            system = call["messages"][0]["content"]
            if marker in system:
                return base.ALLOW
            if "AC03" in system:
                return base.DENY
            return base.ALLOW
        h.answer = answer
        r1 = self.evaluate("ev-1", rule_id="AC03")
        stats = dict(total=2, correct=2, errors=0, false_positive=0, false_negative=0, scope_mismatch=0)
        self.assertEqual((r1["id"], r1["rule_id"], r1["calls"], len(h.calls), r1["current"]), ("EV001", "AC03", 2, 2, True))
        self.assertNotIn("candidate", r1)
        self.assertEqual(r1["groups"]["formal"]["baseline"], stats)
        self.assertIsNone(r1["groups"]["formal"]["candidate"])
        self.assertEqual(self.read()["scores"], {"AC03": {"id": "EV001", "correct": 2, "total": 2}})
        text = marker + "：只有在运行正文出现新正文时才提醒。"
        r2 = self.evaluate("ev-2", rule_id="AC03", case_ids=["TC001", "TC003"], candidate={"text": text})
        self.assertEqual((r2["id"], r2["candidate"], r2["rules"], r2["calls"], len(h.calls)), ("EV002", dict(orig, text=text), self.read()["rules"], 3, 5))
        group = r2["groups"]["formal"]
        self.assertEqual((group["cases"], group["calls"], len(group["rows"])), (2, 3, 2))
        rows = {row["case"]["id"]: row for row in group["rows"]}
        self.assertTrue(rows["TC001"]["shared"])
        self.assertEqual(rows["TC001"]["baseline"], rows["TC001"]["candidate"])
        self.assertEqual(rows["TC001"]["baseline"]["applied"], ["AC02"])
        self.assertFalse(rows["TC003"]["shared"])
        self.assertEqual(rows["TC003"]["baseline"]["applied"], ["AC03"])
        self.assertEqual(rows["TC003"]["candidate"]["applied"], ["AC03"])
        a1 = {a["rule_id"]: a for a in rows["TC001"]["assertions"]}
        a3 = rows["TC003"]["assertions"][0]
        self.assertEqual((a1["AC03"]["before"], a1["AC03"]["after"], a1["AC03"]["change"], a1["AC03"]["counted"]), ("not_applicable", "not_applicable", "不变", True))
        self.assertFalse(a1["AC02"]["counted"])
        self.assertEqual((a3["rule_id"], a3["before"], a3["after"], a3["change"], a3["counted"]), ("AC03", "reject", "allow", "退化", True))
        self.assertEqual((group["baseline"], group["candidate"]), (stats, dict(stats, correct=1, false_negative=1)))
        self.assertEqual([issue["rule_id"] for issue in rows["TC003"]["baseline"]["issues"]], ["AC03"])
        self.assertEqual(rows["TC003"]["candidate"]["issues"], [])
        self.assertEqual(r2["groups"]["temporary"], dict(cases=0, calls=0, rows=[], baseline=dict.fromkeys(stats, 0), candidate=dict.fromkeys(stats, 0)))
        self.assertEqual(self.read()["scores"], {"AC03": {"id": "EV002", "correct": 2, "total": 2}})
        self.assertTrue(self.read(id="EV002")["current"])
        self.assertEqual((self.policy_bytes(), h.count()), (policy, start))
        messages = [json.dumps(call["messages"], ensure_ascii=False) for call in h.calls]
        joined = "\n".join(messages)
        for secret in ("私有用例名", "私有依据标记", "只覆盖部分样本"):
            self.assertNotIn(secret, joined)
        candidate_calls = [call for call in h.calls if marker in call["messages"][0]["content"]]
        self.assertEqual(len(candidate_calls), 1)
        self.assertNotIn(orig["text"], json.dumps(candidate_calls[0]["messages"], ensure_ascii=False))
        baseline_ac03 = [call for call in h.calls if "AC03" in call["messages"][0]["content"] and marker not in call["messages"][0]["content"]]
        self.assertGreaterEqual(len(baseline_ac03), 2)
        for call in baseline_ac03:
            self.assertIn(orig["text"], call["messages"][0]["content"])
            self.assertNotIn(marker, json.dumps(call["messages"], ensure_ascii=False))
        audio_call = next(call for call in baseline_ac03 if "audio/a.wav" in call["messages"][1]["content"])
        audio_ctx = json.loads(audio_call["messages"][1]["content"])
        self.assertEqual(audio_ctx["media"], MEDIA)
        run_call = next(call for call in h.calls if "A002" in call["messages"][1]["content"])
        run_ctx = json.loads(run_call["messages"][1]["content"])
        self.assertTrue(any(item.get("role") == "模型" and item.get("ref") == "A002" for item in run_ctx["changes"]["inputs"]))
        self.assertIn("player", audio_call["messages"][1]["content"])
        self.assertIn("source", audio_call["messages"][1]["content"])
        before = self.snapshot()
        bad_samples = [
            dict(RUN_BODY, owner="x"), {"op": "edit", "target": "E001", "changes": {"inputs": [{"role": "模型", "ref": "A001"}]}},
            {"op": "edit", "target": "E001/R1", "before": {"path": "x"}, "changes": {"markdown": "# 运行\n新"}},
            {"op": "experiment", "target": "E001", "before": {"markdown": "# 题"}, "changes": {"markdown": "# 新题\n文"}},
            {"op": "edit", "target": "E001/R1", "changes": {"markdown": "# 运行\n新", "title": "题"}},
            {"op": "edit", "target": "E001/R1", "changes": {"markdown": str(h.base / "synthetic")}},
            {"op": "edit", "target": "E001/R1", "changes": {"markdown": "../secret"}},
            {"op": "edit", "target": "E001/R1", "changes": {"markdown": "https://example.invalid/x"}},
            {"op": "edit", "target": "E001/R1", "changes": {"markdown": "Authorization: Bearer fictitious-secret-token-1234567890"}},
            {"op": "edit", "target": "E001/R1", "changes": {"markdown": "<script>alert(1)</script>"}},
            {"op": "edit", "target": "E001/R1", "changes": {"markdown": '{% if x %}{{x}}<% y %>${z}'}},
            {"op": "edit", "target": "E001/R1", "changes": {"markdown": "# 运行\n正文", "media": [{"path": "audio/a.wav", "type": "audio", "player": False}]}},
            {"op": "edit", "target": "E001/R1", "changes": {"markdown": "# 运行\n![a](audio/a.wav)", "media": [{"path": "audio/a.wav", "type": "audio", "player": False},
            {"path": "audio/a.wav", "type": "audio", "player": False}]}},
            {"op": "edit", "target": "E001/R1", "changes": {"markdown": "# 运行\n![a](audio/a.wav)", "media": [{"path": "audio/a.wav", "type": "audio", "player": True}]}},
            {"op": "edit", "target": "E001/R1", "changes": {"markdown": "# 运行\n![a](audio/a.wav)", "media": [{"path": "audio/a.wav", "type": "audio", "player": False, "source": 1}]}},
            {"op": "edit", "target": "E001/R1", "changes": {}}
        ]
        bad_cases = [make_case(sample=s) for s in bad_samples] + [make_case(expect=["AC03"]), make_case(expect={}), make_case(expect={"AC99": "reject"}), make_case(expect={"AC03": "maybe"}), make_case(name=""), make_case(name="长" * 151), make_case(basis=""), make_case(basis="长" * 2001), dict(make_case(), extra=1), dict(make_case(expect="AC03")), {k: v for k, v in make_case().items() if k != "basis"}, ]
        for i, c in enumerate(bad_cases):
            result, failed, _ = self.suggest(c, "invalid-%d" % i)
            self.assertTrue(failed, (i, result))
        for body in ({"sample": dict(RUN_BODY, owner="x")}, {"sample": RUN_BODY, "action": "save"}):
            self.web("preview", body, 400)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(len(self.read()["proposals"]), 0)

    def test_evaluate_selection_stats_and_new_rule(self):
        h = self.h
        start = h.count()
        p = h.scoped(*SCOPES)
        rev = p["policy_rev"]
        c1 = make_case("案例一", {"AC01": "allow", "AC03": "reject"})
        c2 = make_case("案例二", {"AC03": "reject"})
        self.assertEqual(self.save(c1, "save-1")["id"], "TC001")
        self.assertEqual(self.save(c2, "save-2")["id"], "TC002")
        h.answer = base.DENY
        zeros = dict(total=0, correct=0, errors=0, false_positive=0, false_negative=0, scope_mismatch=0)
        stats2 = dict(zeros, total=2, correct=2)
        r1 = self.evaluate("sel-1", rule_id="AC03")
        group = r1["groups"]["formal"]
        self.assertEqual((r1["id"], r1["rule_id"], r1["calls"], len(h.calls), group["cases"], group["calls"], len(group["rows"])), ("EV001", "AC03", 2, 2, 2, 2, 2))
        self.assertEqual((group["baseline"], group["candidate"], r1["current"], r1["model"], r1["logic"]), (stats2, None, True, "fake", 1))
        row1, row2 = group["rows"]
        a1 = {a["rule_id"]: a for a in row1["assertions"]}
        self.assertFalse(a1["AC01"]["counted"])
        self.assertEqual((a1["AC01"]["before"], a1["AC01"]["expected"], a1["AC01"]["after"], a1["AC01"]["change"]), ("not_applicable", "allow", None, "单侧"))
        self.assertEqual((a1["AC03"]["before"], a1["AC03"]["after"], a1["AC03"]["change"], a1["AC03"]["counted"]), ("reject", None, "单侧", True))
        self.assertEqual((row1["candidate"], row2["candidate"], row2["shared"]), (None, None, False))
        self.assertEqual(self.read()["scores"], {"AC03": {"id": "EV001", "correct": 2, "total": 2}})
        r2, failed, _ = h.harness.tool_call("evaluate", dict(request_id="sel-all", policy_rev=rev, all=True))
        self.assertFalse(failed)
        group = r2["groups"]["formal"]
        self.assertEqual((r2["id"], "rule_id" in r2, r2["calls"], len(h.calls), group["cases"], group["calls"]), ("EV002", False, 2, 4, 2, 2))
        self.assertEqual(group["baseline"], dict(zeros, total=3, correct=2, scope_mismatch=1))
        self.assertTrue(all(a["counted"] for row in group["rows"] for a in row["assertions"]))
        self.assertEqual(self.read()["scores"]["AC03"]["id"], "EV001")
        temp = make_case("临时样例", {"AC03": "reject"})
        r3 = self.evaluate("sel-temp", temporary=[temp])
        self.assertEqual((r3["id"], r3["calls"], len(h.calls), "rule_id" in r3), ("EV003", 1, 5, False))
        self.assertEqual((r3["groups"]["formal"]["cases"], r3["groups"]["formal"]["rows"], r3["groups"]["formal"]["calls"]), (0, [], 0))
        tg = r3["groups"]["temporary"]
        self.assertEqual((tg["cases"], tg["calls"], tg["baseline"], tg["candidate"], tg["rows"][0]["case"]), (1, 1, dict(zeros, total=1, correct=1), None, temp))
        self.assertEqual(self.read()["scores"]["AC03"]["id"], "EV001")
        r4 = self.evaluate("sel-subset", rule_id="AC03", case_ids=["TC002"])
        self.assertEqual((r4["id"], r4["calls"], len(h.calls), r4["groups"]["formal"]["cases"], r4["current"]), ("EV004", 1, 6, 1, False))
        self.assertFalse(self.read(id="EV004")["current"])
        self.assertEqual(self.read()["scores"]["AC03"]["id"], "EV001")
        orig = next(rule for rule in p["rules"] if rule["id"] == "AC03")
        r5 = self.evaluate("sel-scope", rule_id="AC03", case_ids=["TC001", "TC002"], candidate={"scope": ["实验标题"]})
        group = r5["groups"]["formal"]
        self.assertEqual((r5["id"], r5["calls"], len(h.calls), group["baseline"], group["candidate"]), ("EV005", 2, 8, stats2, dict(zeros, total=2, scope_mismatch=2)))
        self.assertEqual((r5["candidate"]["id"], r5["candidate"]["text"], r5["candidate"]["scope"]), ("AC03", orig["text"], ["实验标题"]))
        for row in group["rows"]:
            self.assertFalse(row["shared"])
            self.assertEqual(row["candidate"]["applied"], [])
            a = next(x for x in row["assertions"] if x["rule_id"] == "AC03")
            self.assertEqual((a["before"], a["after"], a["change"], a["counted"]), ("reject", "not_applicable", "退化", True))
        self.assertEqual(self.read()["scores"]["AC03"], {"id": "EV005", "correct": 2, "total": 2})
        before = self.snapshot()
        new_case = make_case("新规则样例", {"NEW": "reject"})
        bad_evals = [
            ({}, 400),
            ({"case_ids": []}, 400),
            ({"temporary": []}, 400),
            ({"all": False}, 400),
            ({"all": True, "rule_id": "AC03"}, 400),
            ({"all": True, "case_ids": ["TC001"]}, 400),
            ({"candidate": {"text": "无规则号"}}, 400),
            ({"rule_id": "AC03", "candidate": {}}, 400),
            ({"rule_id": "BAD", "candidate": {"text": "不存在"}}, 400),
            ({"rule_id": "AC03", "candidate": {"text": "非法键", "id": "AC99"}}, 400),
            ({"rule_id": "NEW", "temporary": [new_case]}, 400),
            ({"rule_id": "NEW", "candidate": {"text": "缺临时"}}, 400),
            ({"rule_id": "NEW", "candidate": {"text": "混合"}, "temporary": [new_case], "case_ids": ["TC001"]}, 400),
            ({"case_ids": ["TC404"]}, 404),
            ({"case_ids": ["TC001", "TC001"]}, 400),
            ({"rule_id": "AC01", "case_ids": ["TC002"]}, 400),
            ({"rule_id": "AC03", "temporary": [make_case(expect={"AC01": "reject"})]}, 400),
            ({"temporary": [make_case(expect={"AC99": "reject"})]}, 400),
            ({"rule_id": "AC03", "temporary": [new_case]}, 400),
            ({"rule_id": "AC03", "model": "other"}, 400),
            ({"rule_id": "AC03", "owner": True}, 400),
            ({"rule_id": "AC03", "candidate": {"text": "多了键", "bogus": 1}}, 400)
        ]
        for i, (fields, status) in enumerate(bad_evals):
            self.web("evaluate", dict(request_id="bad-eval-%d" % i, policy_rev=rev, **fields), status)
        self.assertTrue(h.harness.tool_call("evaluate", dict(request_id="bad-mcp", policy_rev=rev))[1])
        self.assertEqual(self.snapshot(), before)
        h.answer = json.dumps({"decision": "reject", "issues": [{"rule_id": "NEW", "field": "markdown", "reason": "公开合成触发标记", "suggestion": "限定范围"}]}, ensure_ascii=False)
        text = "新规则：运行正文出现新正文时提醒。"
        rn = self.evaluate("new-1", rule_id="NEW", candidate={"text": text}, temporary=[new_case])
        self.assertEqual((rn["id"], rn["rule_id"], rn["candidate"]["id"], rn["candidate"]["text"], rn["candidate"]["enabled"], rn["calls"]), ("EV006", "NEW", "NEW", text, True, 1))
        self.assertEqual(len(h.calls), 9)
        self.assertEqual((rn["rules"], self.read()["rules"]), (self.read()["rules"], p["rules"]))
        self.assertEqual(rn["groups"]["formal"], dict(cases=0, calls=0, rows=[], baseline=None, candidate=zeros))
        tg = rn["groups"]["temporary"]
        self.assertEqual((tg["cases"], tg["calls"], tg["baseline"], tg["candidate"]), (1, 1, None, dict(zeros, total=1, correct=1)))
        row = tg["rows"][0]
        self.assertIsNone(row["baseline"])
        self.assertIn("NEW", row["candidate"]["applied"])
        self.assertEqual([i["rule_id"] for i in row["candidate"]["issues"]], ["NEW"])
        self.assertEqual(row["assertions"], [dict(rule_id="NEW", expected="reject", before=None, after="reject", change="单侧", counted=True)])
        after = self.snapshot()
        self.assertEqual(after[:4], before[:4])
        self.assertEqual(after[4], before[4] + 1)
        self.assertEqual(h.count(), start)

    def test_evaluate_failures_timeout_and_idempotency(self):
        h = self.h
        start = h.count()
        p = h.scoped(*SCOPES)
        rev, case = p["policy_rev"], make_case("故障观测", {"AC03": "reject"})
        self.assertEqual(self.save(case, "save-1")["id"], "TC001")
        ledger, policy = (h.base / base.rb.LOG).read_bytes(), self.policy_bytes()
        zeros = dict(total=0, correct=0, errors=0, false_positive=0, false_negative=0, scope_mismatch=0)
        h.answer = "not-json"
        r1 = self.evaluate("bad-json", rule_id="AC03")
        group = r1["groups"]["formal"]
        self.assertEqual((r1["id"], r1["calls"], len(h.calls), group["baseline"], group["candidate"]), ("EV001", 1, 1, dict(zeros, errors=1), None))
        row = group["rows"][0]
        self.assertTrue(row["baseline"].get("error"))
        self.assertIsNone(row["candidate"])
        self.assertEqual(row["assertions"][0], dict(rule_id="AC03", expected="reject", before="error", after=None, change="错误", counted=True))
        self.assertEqual(self.read(id="EV001")["groups"], r1["groups"])
        self.assertEqual((self.read()["scores"], self.read()["cases"], self.policy_bytes(), (h.base / base.rb.LOG).read_bytes()), ({}, [dict(case, id="TC001", rev=1)], policy, ledger))
        h.connect(timeout=0.1)
        h.answer = base.ALLOW
        h.hold.set()
        h.release.clear()
        pool = ThreadPoolExecutor(max_workers=1)
        try:
            future = pool.submit(self.evaluate, "slow", rule_id="AC03")
            for _ in range(500):
                if not h.hold.is_set():
                    break
                time.sleep(0.01)
            self.assertFalse(h.hold.is_set())
            r2 = future.result(timeout=15)
        finally:
            h.release.set()
            pool.shutdown(wait=True)
        group = r2["groups"]["formal"]
        self.assertEqual((r2["id"], r2["calls"], len(h.calls), group["baseline"], group["candidate"]), ("EV002", 1, 2, dict(zeros, errors=1), None))
        self.assertTrue(group["rows"][0]["baseline"].get("error"))
        self.assertEqual((group["rows"][0]["assertions"][0]["before"], group["rows"][0]["assertions"][0]["change"]), ("error", "错误"))
        self.assertEqual((self.read()["scores"], self.read(id="EV002")["groups"]), ({}, r2["groups"]))
        h.connect(timeout=5)
        h.answer = base.DENY
        r3 = self.evaluate("idem-1", rule_id="AC03")
        self.assertEqual((r3["id"], r3["calls"], len(h.calls), r3["current"], r3["groups"]["formal"]["baseline"]), ("EV003", 1, 3, True, dict(zeros, total=1, correct=1)))
        expected = {"AC03": {"id": "EV003", "correct": 1, "total": 1}}
        self.assertEqual(self.read()["scores"], expected)
        self.assertEqual(self.evaluate("idem-1", rule_id="AC03"), r3)
        self.assertEqual((len(h.calls), len(self.read()["evaluations"])), (3, 3))
        conflict = dict(request_id="idem-1", policy_rev=rev, rule_id="AC03", candidate={"text": "同号不同正文"})
        self.web("evaluate", conflict, 409)
        self.assertEqual((len(h.calls), len(self.read()["evaluations"]), self.read()["scores"], self.policy_bytes(), h.count()), (3, 3, expected, policy, start))
        r4 = self.evaluate("idem-2", rule_id="AC03")
        self.assertEqual((r4["id"], len(h.calls), self.read()["scores"]["AC03"]["id"]), ("EV004", 4, "EV004"))
        self.assertEqual(self.evaluate("idem-2", rule_id="AC03"), r4)
        self.assertEqual((len(h.calls), len(self.read()["evaluations"]), self.read()["cases"], self.policy_bytes(), h.count()), (4, 4, [dict(case, id="TC001", rev=1)], policy, start))

    def test_current_invalidation_and_no_lock_during_model(self):
        h = self.h
        start = h.count()
        p1 = h.scoped(*SCOPES)
        case = make_case("当前成绩检查", {"AC03": "reject"})
        self.save(case, "save-1")
        h.answer = base.DENY
        r1 = self.evaluate("cur-1", rule_id="AC03")
        self.assertEqual((r1["id"], r1["current"], len(h.calls)), ("EV001", True, 1))
        self.assertEqual(self.read()["scores"], {"AC03": {"id": "EV001", "correct": 1, "total": 1}})
        p2 = h.scoped(["实验标题"], ["资产正文"], ["运行正文"], ["报告"], ["其他"])
        self.assertNotEqual(p2["policy_rev"], p1["policy_rev"])
        old = self.read(id="EV001")
        self.assertFalse(old["current"])
        self.assertEqual(old["groups"], r1["groups"])
        self.assertEqual((self.read()["scores"], self.read()["evaluations"][0]["current"], len(h.calls), h.count()), ({}, False, 1, start))
        h.hold.set()
        h.release.clear()
        pool = ThreadPoolExecutor(max_workers=1)
        try:
            future = pool.submit(self.evaluate, "lock-1", rule_id="AC03")
            for _ in range(500):
                if not h.hold.is_set():
                    break
                time.sleep(0.01)
            self.assertFalse(h.hold.is_set())
            began = time.monotonic()
            p3 = h.scoped(["实验标题"], ["运行正文"], ["运行标题"], ["报告"], ["其他"])
            elapsed = time.monotonic() - began
            self.assertLess(elapsed, 5)
        finally:
            h.release.set()
            pool.shutdown(wait=True)
        self.assertGreater(p3["policy_rev"], p2["policy_rev"])
        r2 = future.result(timeout=15)
        self.assertEqual((r2["id"], r2["policy_rev"], r2["groups"]["formal"]["baseline"]["correct"], len(h.calls)), ("EV002", p2["policy_rev"], 1, 2))
        self.assertFalse(r2["current"])
        self.assertFalse(self.read(id="EV002")["current"])
        self.assertEqual((self.read()["scores"], self.read()["policy_rev"], len(self.read()["evaluations"]), h.count()), ({}, p3["policy_rev"], 2, start))
        self.assertEqual(self.read()["cases"], [dict(case, id="TC001", rev=1)])

    def test_corrupt_store_keeps_data_and_does_not_block_review(self):
        h = self.h
        start = h.count()
        p = h.mode("required")
        self.save(make_case("正常存档"), "save-1")
        path, original = self.store(), self.store().read_bytes()
        policy, ledger = self.policy_bytes(), (h.base / base.rb.LOG).read_bytes()
        try:
            path.write_bytes(b"{")
            result, failed, _ = h.harness.tool_call("inbox", dict(kind="tests"))
            self.assertTrue(failed)
            self.web("read", {}, 409)
            result, failed, _ = h.harness.tool_call("suggest",dict(kind="tests",request_id="corrupt-suggest",policy_rev=p["policy_rev"],case=make_case("损坏期间")))
            self.assertTrue(failed)
            self.web("evaluate", dict(request_id="corrupt-eval", policy_rev=p["policy_rev"], rule_id="AC03"), 409)
            self.assertEqual(self.web("preview", {"sample": RUN_BODY})["scopes"], ["运行正文"])
            self.assertEqual(h.harness.tool_ok("inbox", {"kind": "rules"})[0], {"total": 0, "proposals": []})
            self.assertEqual(path.read_bytes(), b"{")
            self.assertEqual((self.policy_bytes(), (h.base / base.rb.LOG).read_bytes()), (policy, ledger))
            h.answer = base.ALLOW
            submitted = h.submit()
            self.assertIn("autocheck", submitted)
            self.assertEqual((len(h.calls), h.count(), path.read_bytes(), self.policy_bytes()), (1, start + 1, b"{", policy))
        finally:
            path.write_bytes(original)
        self.assertEqual(self.read()["cases"], [dict(make_case("正常存档"), id="TC001", rev=1)])


    def test_cross_transport_pair_and_proposal_links(self):
        h = self.h
        rev = self.read()["policy_rev"]
        pair = [make_case("正例", {"AC03":"reject", "AC02":"allow"}),
                make_case("反例", {"AC03":"allow"}, sample=TITLE_DIRECT)]
        candidate = dict(text="仅检查部分数据的外推")
        req = dict(request_id="paired", policy_rev=rev, rule_id="AC03", temporary=pair, candidate=candidate)
        h.answer = lambda call: base.DENY if candidate["text"] in call["messages"][0]["content"] else base.ALLOW

        def files():
            return {p.name:p.read_bytes() for p in h.base.iterdir()
                    if p.is_file() and p.name not in (STORE, ".rb.lock")}

        before = files()
        ev = _unpack(h.stdio("evaluate", req)["structuredContent"])
        self.assertEqual(ev, h.harness.tool_ok("evaluate",req)[0])
        self.assertEqual(ev["calls"], 4)
        self.assertEqual(len(h.calls), 4)
        rows = ev["groups"]["temporary"]["rows"]
        self.assertEqual([next(a["change"] for a in r["assertions"] if a["counted"]) for r in rows],
                         ["改善","退化"])
        self.assertEqual(self.read()["cases"], [])
        self.assertEqual(self.read()["scores"], {})
        self.assertEqual(files(), before)
        receipt, failed, _ = self.suggest(pair[0],"pair-case",evaluation_id=ev["id"])
        self.assertFalse(failed)
        self.assertEqual(self.read(id=receipt["id"])["evaluation_id"],ev["id"])
        proposal = h.propose(policy_rev=rev, changes=[dict(candidate,id="AC03")], evaluation_id=ev["id"])
        result = h.harness.tool_ok("suggest", proposal)[0]
        detail = h.harness.tool_ok("inbox", dict(kind="rules",id=result["id"]))[0]
        self.assertEqual(detail["evaluation_id"],ev["id"])
        self.assertTrue(h.harness.tool_call("suggest",dict(proposal,request_id="other",changes=[dict(text="不同")]))[1])
        self.assertEqual(len(h.calls), 4)


    def test_one_side_error_disabled_and_zero_calls(self):
        h = self.h
        h.scoped(*SCOPES)
        self.save(make_case("输入",{"AC03":"not_applicable"},sample=TITLE_DIRECT),"save")
        h.answer = lambda call: "bad" if "候选标题" in call["messages"][0]["content"] else base.ALLOW
        ev = self.evaluate("one-side",rule_id="AC03",candidate=dict(text="候选标题",scope=["实验标题"]))
        group = ev["groups"]["formal"]
        self.assertEqual((group["baseline"]["correct"],group["candidate"]["errors"],group["candidate"]["total"]),(1,1,0))
        self.assertEqual(group["rows"][0]["assertions"][0]["change"],"错误")
        p = h.post("owner/autocheck/read",{})
        for r in p["rules"]:
            if r["id"] in ("AC03","AC01"):
                r["enabled"] = False
        h.post("owner/autocheck/save",dict(mode="required",model="fake",rules=p["rules"],policy_rev=p["policy_rev"]))
        ev = self.evaluate("disabled",all=True)
        self.assertEqual(ev["calls"],0)
        self.assertEqual(ev["groups"]["formal"]["rows"][0]["assertions"][0]["before"],"unavailable")
        p = h.mode("off")
        self.assertTrue(h.harness.tool_call("evaluate",dict(request_id="off",all=True,policy_rev=p["policy_rev"]))[1])
        self.assertEqual(len(h.calls),2)
