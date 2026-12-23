"""Acceptance tests for AutoCheck (docs/interface.md T14-T17).

Only disposable libraries, injected responses, and a loopback model stub are used.
"""
import shutil
import tempfile
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.error import HTTPError
from unittest.mock import patch

import autocheck
import rb


HANDOFF_TEXT = "标准测试全部完成，可以汇总。"
RESULT_TEXT = "长音频只得到 300/500 条预测，其余因超时未返回。"
FLAG_QUESTION = "长音频剩余 200 条后来是否补跑？"
FLAG_PROPOSAL = "若已补跑，请在交接中引用对应运行。否则注明实际覆盖范围。"


class AutocheckCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        for name in ("templates", "examples"):
            shutil.copytree(rb.ROOT / name, self.root / name)
        (self.root / rb.LOG).write_text("", encoding="utf-8")
        self.ctx = patch.object(rb, "ROOT", self.root)
        self.ctx.start()
        self.addCleanup(self.ctx.stop)
        self.counter = 0

    def rid(self):
        self.counter += 1
        return f"autocheck-test-{self.counter}"

    def owner(self, payload):
        return rb.commit("owner", dict(payload, request_id=self.rid()), confirm=lambda: True)

    def submit(self, payload):
        return rb.commit("submit", dict(payload, request_id=self.rid()))

    def open_project(self, name="口语识别"):
        receipt = self.owner(dict(op="project", project=name))
        self.assertEqual(receipt["project"], name)
        return receipt

    def make_experiment(self, project="口语识别", title="标准测试", purpose="复核覆盖范围",
                        handoff=HANDOFF_TEXT, result=RESULT_TEXT):
        receipt = self.submit(dict(op="experiment", project=project, title=title,
                                   purpose=purpose, handoff=handoff))
        ident = receipt["id"]
        self.submit(dict(op="run", target=ident, rev=1, title="长音频推理",
                         inputs=[{"role": "测试集", "detail": "长音频 500 条"}],
                         method="批大小 16", state="进行中", result=result, handoff=HANDOFF_TEXT))
        return ident

    def make_experiment_in(self, project, title):
        receipt = self.submit(dict(op="experiment", project=project, title=title,
                                   purpose="复核覆盖范围", handoff=HANDOFF_TEXT))
        ident = receipt["id"]
        self.submit(dict(op="run", target=ident, rev=1, title="长音频推理",
                         inputs=[{"role": "测试集", "detail": "长音频 500 条"}],
                         method="批大小 16", state="进行中", result=RESULT_TEXT,
                         handoff=HANDOFF_TEXT))
        return ident

    def settings(self, **overrides):
        values = dict(enabled=True, automatic=False,
                      endpoint="https://model.invalid/v1/chat/completions",
                      model="fake-model", projects=["口语识别"],
                      fields=list(autocheck.DEFAULT_FIELDS))
        values.update(overrides)
        return values

    def wait(self, check):
        self.assertTrue(check.start())
        deadline = time.time() + 8
        while time.time() < deadline:
            pub = check.public()
            if not pub["running"]:
                return pub["last"]
            time.sleep(0.01)
        self.fail("AutoCheck thread did not finish")

    def flag_for(self, task, handoff=HANDOFF_TEXT, result=RESULT_TEXT,
                 question=FLAG_QUESTION, proposal=FLAG_PROPOSAL):
        snippets = task["snippets"]
        p1 = next(item["id"] for item in snippets if handoff in item["text"])
        p2 = next(item["id"] for item in snippets if result in item["text"])
        return dict(status="flag", evidence=[p1, p2], question=question, proposal=proposal)


class T14Autocheck(AutocheckCase):
    def test_flag_creates_bounded_suggestion_without_mutating_records(self):
        self.open_project()
        self.submit(dict(op="experiment", project="口语识别", title="标准测试",
                         purpose="复核覆盖范围", handoff=HANDOFF_TEXT))
        self.submit(dict(op="run", target="E001", rev=1, title="长音频推理",
                         inputs=[{"role": "测试集", "detail": "长音频 500 条"}],
                         method="批大小 16", state="进行中", result=RESULT_TEXT,
                         handoff=HANDOFF_TEXT))
        self.submit(dict(op="asset", kind="数据", title="标准测试集",
                         purpose="标准测试用样本", version="v1", location="local:/standard"))
        self.submit(dict(op="asset", kind="代码", title="推理代码",
                         purpose="重跑推理", version="abc123", location="local:/repo"))
        self.owner(dict(op="guide", target="A002", rev=1, applies="标准测试",
                        verify="核对输出条数", text="按 README 运行"))

        before = rb.dump({k: v for k, v in rb.load()[0].records.items()})
        calls = []

        def fake_model(config, task):
            calls.append(task)
            return self.flag_for(task)

        check = autocheck.AutoCheck(self.root, model=fake_model)
        check.configure(self.settings())
        last = self.wait(check)

        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["question"], autocheck.HANDOFF)
        self.assertEqual(last["flag"], 1)
        self.assertEqual(last["clear"], 0)
        self.assertEqual(last["unsure"], 0)
        self.assertEqual(last["unchecked"], 0)

        box, _, _ = rb.load()
        self.assertEqual(len(box.suggestions), 1)
        item = next(iter(box.suggestions.values()))
        self.assertEqual(item["source"], "autocheck")
        self.assertEqual(item["decision"], "待审")
        self.assertEqual(item["problem"], FLAG_QUESTION)
        self.assertEqual(item["proposal"], FLAG_PROPOSAL)
        self.assertIn(HANDOFF_TEXT, item["example"])
        self.assertIn(RESULT_TEXT, item["example"])
        self.assertIn("@E001", item["example"])
        self.assertIn("@E001/R1", item["example"])
        self.assertEqual(item["finding"]["target"], "E001")
        self.assertEqual(item["finding"]["question_type"], "handoff")
        # Only an S was added; E, A, R and the guide are byte-for-byte unchanged.
        self.assertEqual(rb.dump(box.records), before)
        self.assertEqual(box.records["A002"]["sections"][0]["guide_rev"], 2)
        rb.inspect(rb.views(box))
        self.assertEqual(rb.load()[0].records["E001"]["rev"], 2)


class T15Autocheck(AutocheckCase):
    def test_clear_unsure_forged_bad_and_timeout_are_distinguished(self):
        self.open_project()
        titles = ("清理记录", "茫然记录", "伪造引用记录", "坏响应记录", "超时记录")
        for title in titles:
            self.make_experiment(title=title, result=f"{title}对应结果。")

        calls = []

        def fake_model(config, task):
            calls.append(task)
            joined = " ".join(item["text"] for item in task["snippets"])
            if "清理记录" in joined:
                return {"status": "clear"}
            if "茫然记录" in joined:
                return {"status": "unsure"}
            if "伪造引用记录" in joined:
                return dict(status="flag", evidence=["p1", "p99"],
                            question=FLAG_QUESTION, proposal=FLAG_PROPOSAL)
            if "坏响应记录" in joined:
                return {"status": "clear", "extra": 1}
            if "超时记录" in joined:
                raise TimeoutError("simulated model timeout")
            raise AssertionError("unexpected task " + joined)

        check = autocheck.AutoCheck(self.root, model=fake_model)
        check.configure(self.settings())
        last = self.wait(check)

        self.assertEqual(len(calls), 5)
        self.assertEqual(last["clear"], 1)
        self.assertEqual(last["unsure"], 1)
        self.assertEqual(last["flag"], 0)
        self.assertEqual(last["unchecked"], 3)
        box, _, _ = rb.load()
        self.assertEqual(box.suggestions, {})
        state = rb.parse_json(rb.read(self.root / "autocheck.state.json"))
        self.assertEqual(set(state["checked"]), {"E001", "E002"})
        self.assertEqual(set(state["deferred"]), {"E003", "E004", "E005"})
        self.assertEqual(len(state["checked"]), 2)
        self.assertEqual(len(state["deferred"]), 3)


class T16Autocheck(AutocheckCase):
    def test_version_race_discards_stale_finding(self):
        self.open_project()
        self.make_experiment()
        committed = []

        def fake_model(config, task):
            box, _, _ = rb.load()
            rev = box.records["E001"]["rev"]
            receipt = rb.commit("submit", dict(op="handoff", target="E001", rev=rev,
                                               handoff="另一位接手者刚更新交接。",
                                               request_id="race-update"))
            committed.append(receipt)
            return self.flag_for(task)

        check = autocheck.AutoCheck(self.root, model=fake_model)
        check.configure(self.settings())
        last = self.wait(check)

        self.assertEqual([(c["ok"], c["id"], c["rev"]) for c in committed], [(True, "E001", 3)])
        self.assertEqual(last["flag"], 0)
        self.assertEqual(last["unchecked"], 1)
        box, _, _ = rb.load()
        self.assertEqual(box.suggestions, {})
        self.assertEqual(box.records["E001"]["rev"], 3)
        state = rb.parse_json(rb.read(self.root / "autocheck.state.json"))
        self.assertEqual(state["checked"], {})

    def test_duplicate_evidence_reuses_suggestion_and_no_change_skips_model(self):
        self.open_project()
        self.make_experiment()
        calls = []

        def fake_model(config, task):
            calls.append(task)
            return self.flag_for(task)

        check = autocheck.AutoCheck(self.root, model=fake_model)
        check.configure(self.settings())
        first = self.wait(check)
        self.assertEqual(first["flag"], 1)
        self.assertEqual(len(calls), 1)

        # Change only E's rev via an appended report; reviewed evidence texts stay identical.
        self.submit(dict(op="report", target="E001", rev=2, title="分析报告",
                         summary="补充说明。", location="local:/report"))
        second = self.wait(check)
        self.assertEqual(second["reused"], 1)
        self.assertEqual(second["flag"], 0)
        self.assertEqual(len(calls), 2)
        box, _, _ = rb.load()
        self.assertEqual(len(box.suggestions), 1)

        # No further changes: start still succeeds but the model is never called.
        third = self.wait(check)
        self.assertEqual(len(calls), 2)
        self.assertEqual((third["flag"], third["clear"], third["unsure"],
                          third["unchecked"], third["reused"]), (0, 0, 0, 0, 0))
        self.assertEqual(len(rb.load()[0].suggestions), 1)

    def test_disabled_or_out_of_scope_project_calls_no_model(self):
        self.open_project()
        self.make_experiment()
        self.open_project("其他项目")
        calls = []

        def fake_model(config, task):
            calls.append(task)
            return {"status": "clear"}

        check = autocheck.AutoCheck(self.root, model=fake_model)
        check.configure(self.settings(enabled=False))
        self.assertFalse(check.start())
        self.assertEqual(calls, [])

        check.configure(self.settings(projects=["其他项目"]))
        last = self.wait(check)
        self.assertEqual(calls, [])
        self.assertEqual((last["clear"], last["flag"], last["unchecked"]), (0, 0, 0))
        state = rb.parse_json(rb.read(self.root / "autocheck.state.json"))
        self.assertEqual(state["checked"], {})
        self.assertEqual(len(rb.load()[0].records), 1)


class T17Autocheck(AutocheckCase):
    def test_only_permitted_fragments_are_sent_and_fragments_are_truncated(self):
        self.open_project()
        long_result = (RESULT_TEXT + "补充说明" * 40 + "尾部不应出现。")
        self.submit(dict(op="experiment", project="口语识别", title="长日志分析记录",
                         purpose="查看 /data/private/report.html 中的完整日志",
                         handoff=HANDOFF_TEXT))
        self.submit(dict(op="run", target="E001", rev=1, title="长音频推理",
                         inputs=[{"role": "测试集", "detail": "长音频 500 条"}],
                         method="批大小 16", state="进行中", result=long_result,
                         handoff=HANDOFF_TEXT))
        receipt = self.submit(dict(op="report", target="E001", rev=2, title="自由分析报告",
                                   summary="报告摘要不应发送。",
                                   location="local:/private/report.html<script>alert(1)</script>"))
        self.assertEqual(receipt["item"], 1)

        calls = []

        def fake_model(config, task):
            calls.append(task)
            return self.flag_for(task, result=long_result[:120])

        check = autocheck.AutoCheck(self.root, model=fake_model)
        check.configure(self.settings(fields=["title", "purpose", "handoff", "run_result"]))
        last = self.wait(check)

        self.assertEqual(last["flag"], 1)
        self.assertEqual(len(calls), 1)
        task = calls[0]
        texts = [item["text"] for item in task["snippets"]]
        self.assertEqual(texts, ["长日志分析记录", HANDOFF_TEXT, long_result[:120]])
        self.assertTrue(all(len(text) <= 120 for text in texts))
        dumped = rb.dump(task)
        for hidden in ("报告摘要不应发送", "report.html", "<script>", "alert(1)",
                       "查看 /data", "local:/private"):
            self.assertNotIn(hidden, dumped)
        item = next(iter(rb.load()[0].suggestions.values()))
        self.assertIn(long_result[:120], item["example"])
        self.assertNotIn("尾部不应出现", item["example"])


class ModelAdapterTests(unittest.TestCase):
    def test_loopback_request_and_redirect_boundary(self):
        calls = []

        class Provider(BaseHTTPRequestHandler):
            def do_POST(self):
                request = rb.parse_json(self.rfile.read(int(self.headers["Content-Length"])).decode())
                calls.append((self.path, self.headers.get("Authorization"), request))
                if self.path == "/redirect/chat/completions":
                    self.send_response(307)
                    self.send_header("Location", "/v1/chat/completions")
                    self.end_headers()
                    return
                self.send_response(200)
                self.end_headers()
                self.wfile.write(rb.dump({"choices": [{"message": {"content": '{"status":"clear"}'}}]}).encode())

            def log_message(self, *_):
                pass

        with ThreadingHTTPServer(("127.0.0.1", 0), Provider) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                base = f"http://127.0.0.1:{server.server_port}"
                config = dict(model="local-stub", api_key="fixture-value", endpoint=base + "/v1/chat/completions")
                task = {"question": "测试", "snippets": [{"id": "p1", "text": "虚构片段"}]}
                self.assertEqual(autocheck.call_model(config, task), {"status": "clear"})
                self.assertEqual(calls[0][:2], ("/v1/chat/completions", "Bearer fixture-value"))
                self.assertEqual(rb.parse_json(calls[0][2]["messages"][1]["content"]), task)
                with self.assertRaises(HTTPError):
                    autocheck.call_model(dict(config, endpoint=base + "/redirect/chat/completions"), task)
                self.assertEqual([call[0] for call in calls], ["/v1/chat/completions", "/redirect/chat/completions"])
            finally:
                server.shutdown()
                thread.join()


if __name__ == "__main__":
    unittest.main(verbosity=2)
