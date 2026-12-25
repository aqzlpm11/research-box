"""End-to-end admission tests. Only temporary libraries and loopback fake models."""
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread
from unittest.mock import patch

from src.research_box import autocheck as ac
import rb
import service
from .service_fixture import ServiceFixture

ALLOW = '{"decision":"allow","issues":[]}'
DENY = rb.dump(dict(decision="reject", issues=[
    dict(rule_id="AC03", field="markdown", reason="只覆盖部分样本", suggestion="限定样本范围")]))


class AutoCheckTests(ServiceFixture):
    def setUp(self):
        super().setUp()
        self.open_project()
        self.calls = []
        self.answer = ALLOW
        self.hold = Event()
        self.release = Event()
        case = self

        class Fake(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                case.calls.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                answer = case.answer
                if case.hold.is_set():
                    case.hold.clear()
                    case.release.wait(10)
                raw = rb.dump(dict(choices=[dict(message=dict(content=answer))])).encode()
                self.send_response(200)
                self.end_headers()
                try:
                    self.wfile.write(raw)
                except OSError:
                    pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
        Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.addCleanup(self.release.set)
        self.base = rb.data_dir()
        self.config = dict(model="private-model", url=f"http://127.0.0.1:{server.server_port}/chat",
                           timeout=5, key_env="RB_FAKE_TOKEN")
        os.environ["RB_FAKE_TOKEN"] = "fictitious-test-only"
        self.connect()
        self.req = dict(op="experiment", project=self.project, markdown="# 仅部分样本", request_id="review")
        self.start = self.count()

    def connect(self, **kwargs):
        rb.atomic(self.base / ac.MODELS, rb.dump(dict(fake=dict(self.config, **kwargs))))

    def count(self):
        return len((self.base / rb.LOG).read_bytes().splitlines())

    def totals(self, calls, events):
        self.assertEqual((len(self.calls), self.count() - self.start), (calls, events))

    def post(self, path, request, status=200):
        h = self.harness
        code, _, body = h.json_request("POST", "/api/" + path, request,
                                       {"Cookie": h.cookie, "Origin": f"http://127.0.0.1:{h.port}"})
        self.assertEqual(code, status, str(body)[:250])
        return body

    def mode(self, mode="advisory"):
        p = self.post("owner/autocheck/read", {})
        return self.post("owner/autocheck/save", dict(mode=mode, model="fake", rules=p["rules"],
                                                      policy_rev=p["policy_rev"]))

    def submit(self, error=None, request=None, **extra):
        result, failed, _ = self.harness.tool_call("submit", dict(request or self.req, **extra))
        self.assertEqual(failed, bool(error), str(result)[:300])
        if error:
            self.assertEqual(result["error"]["code"], error)
        return result

    def stdio(self, name, req):
        self.copy_runtime()
        msg = dict(jsonrpc="2.0", id=1, method="tools/call", params=dict(name=name, arguments=req))
        proc = subprocess.run([sys.executable, "-B", str(self.root / "service.py"), "--stdio"],
                              cwd=self.workspace, input=rb.dump(msg)+"\n", capture_output=True,
                              encoding="utf-8", timeout=15, check=True)
        self.assertFalse(proc.stderr)
        result = json.loads(proc.stdout)["result"]
        self.assertEqual(json.loads(result["content"][0]["text"]), result["structuredContent"])
        return result

    def test_t01_off(self):
        with patch.object(ac, "chat", side_effect=AssertionError):
            self.assertEqual(self.submit()["autocheck"]["outcome"], "off")
            self.send("edit", target="E001", rev=1, changes=dict(markdown="# 已修改"))
            self.submit("INVALID_FIELD", skip_autocheck=1)
            self.reject("INVALID_FIELD", op="run", target="E001", rev=2, title="无环境")
        self.totals(0, 2)

    def test_t02_allow_replay(self):
        self.mode()
        receipt = self.submit()
        self.assertEqual(receipt["autocheck"]["outcome"], "passed")
        self.assertEqual(receipt, self.submit(skip_autocheck=True))
        self.submit("REQUEST_CONFLICT", markdown="其他")
        self.totals(1, 1)

    def test_t03_override(self):
        self.mode()
        self.answer = DENY
        result = self.submit("AUTOCHECK_REJECTED")
        self.assertTrue(result["autocheck"]["can_skip"])
        self.assertEqual(result["autocheck"]["issues"][0]["rule"], ac.DEFAULTS[2])
        self.totals(1, 0)
        self.assertNotIn(self.req["markdown"], rb.read(self.base / ac.RETRIES))
        receipt = self.submit(skip_autocheck=True)
        self.assertEqual(receipt["autocheck"]["outcome"], "overridden")
        self.assertEqual(receipt, self.submit())
        self.assertEqual(rb.load()[0].sections["E001"]["markdown"], self.req["markdown"])
        self.assertEqual(ac.retry_cache(self.base / ac.RETRIES), {})
        self.totals(1, 1)

    def test_t04_no_implicit_skip(self):
        self.mode()
        self.answer = DENY
        self.submit("AUTOCHECK_REJECTED", skip_autocheck=True)
        self.submit("AUTOCHECK_REJECTED")
        self.totals(2, 0)

    def test_t05_unavailable(self):
        self.mode()
        for i, answer in enumerate(("not json", DENY.replace("AC03", "AC99"), DENY.replace("reject", "allow"),
                                    DENY.replace("只覆盖部分样本", ""), ALLOW)):
            self.answer = answer
            req = dict(self.req, request_id=str(i), markdown=f"# 样本{i}")
            if answer == ALLOW:
                self.connect(timeout=0.15)
                self.hold.set()
            error = self.submit("AUTOCHECK_UNAVAILABLE", req)
            self.assertTrue(error["autocheck"]["can_skip"])
            self.assertEqual(error["autocheck"]["issues"], [])
            self.assertEqual(self.submit(None, req, skip_autocheck=True)["autocheck"]["outcome"], "overridden")
        self.totals(5, 5)

    def test_t06_required(self):
        self.mode("required")
        self.answer = DENY
        self.assertFalse(self.submit("AUTOCHECK_REJECTED")["autocheck"]["can_skip"])
        self.connect(timeout=0.15)
        self.hold.set()
        self.assertFalse(self.submit("AUTOCHECK_UNAVAILABLE", skip_autocheck=True)["autocheck"]["can_skip"])
        self.totals(2, 0)
        self.answer = ALLOW
        result = self.submit(skip_autocheck=True)
        self.assertEqual(result, self.submit())
        self.assertEqual(result["autocheck"]["outcome"], "passed")
        self.totals(3, 1)

    def test_t07_identity(self):
        self.submit()
        self.harness.owner("project", project="乙")
        self.send("asset", kind="环境", project="乙", title="其他")
        self.mode()
        self.answer = DENY
        self.reject("REV_CONFLICT", op="edit", target="E001", rev=2, changes={"markdown": "改"})
        self.reject("INVALID_FIELD", op="run", target="E001", rev=1, title="缺少环境")
        self.reject("INVALID_FIELD", op="run", target="E001", rev=1, title="跨项目",
                    inputs=[dict(role="环境", ref="A001")])
        self.totals(0, 3)
        path = self.workspace / "chart.png"
        self.fixture_image(path, "red")
        req = dict(op="report", target="E001", rev=1, request_id="r", title="对比",
                   markdown="![图](chart.png)", images={"chart.png": str(path)})
        for change in ("space", "id", "image", "time", "model", "rule", "mode"):
            self.submit("AUTOCHECK_REJECTED", req)
            other = dict(req, skip_autocheck=True)
            if change == "space":
                other["markdown"] += " "
            if change == "id":
                other["request_id"] += "2"
            if change == "image":
                self.fixture_image(path, "blue")
            if change == "time":
                (self.base / ac.RETRIES).write_text(rb.dump({k: dict(v, expires=1) for k, v in
                                                             ac.retry_cache(self.base / ac.RETRIES).items()}))
            if change == "model":
                self.connect(model="other")
            if change == "rule":
                p = ac.policy_at(self.base)
                p["rules"][2]["text"] = "新规则"
                self.post("owner/autocheck/save", p)
            if change == "mode":
                self.mode("required")
            self.submit("AUTOCHECK_REJECTED", other)
        self.totals(14, 3)
        self.assertFalse((self.base / "images").exists())
        self.assertNotIn(str(path), rb.dump(self.calls))
        self.assertFalse(rb.load()[0].sections["E001"].get("reports"))

    def test_t08_stdio(self):
        self.submit()
        self.req = dict(op="edit", request_id="edit", target="E001", rev=1, changes=dict(markdown="复核内容"))
        self.start = self.count()
        self.mode()
        self.answer = DENY
        result = self.stdio("submit", self.req)
        self.assertTrue(result["isError"])
        self.assertTrue(result["structuredContent"]["autocheck"]["can_skip"])
        self.post("submit", dict(self.req, skip_autocheck=True), 400)
        receipt = self.submit(skip_autocheck=True)
        self.assertEqual(self.stdio("submit", self.req)["structuredContent"], receipt)
        self.totals(2, 1)
        other = self.workspace / "separate"
        other.mkdir()
        for file in (ac.POLICY, ac.MODELS):
            rb.atomic(other / file, rb.read(self.base / file))
        with patch.dict(os.environ, RESEARCH_BOX_DATA_DIR=str(other)):
            rb.commit("owner", dict(op="project", project=self.project, request_id="p"), lambda: True)
            self.answer = ALLOW
            rb.commit("submit", dict(op="experiment", request_id="initial", title="另一库", project=self.project))
            self.answer = DENY
            self.submit("AUTOCHECK_REJECTED", skip_autocheck=True)
        self.totals(4, 1)

    def test_t09_races(self):
        self.submit()
        self.mode("required")
        req = dict(op="edit", target="E001", rev=1, changes={"markdown": "慢修改"}, request_id="slow")
        with ThreadPoolExecutor() as pool:
            for i, code in enumerate(("AUTOCHECK_CONTEXT_CHANGED", "REV_CONFLICT")):
                self.release.clear()
                self.hold.set()
                future = pool.submit(service.App().tool, "submit", req)
                for _ in range(200):
                    if not self.hold.wait(0):
                        break
                    Event().wait(0.01)
                self.assertFalse(self.hold.is_set())
                if i == 0:
                    self.send("experiment", project=self.project, title="其他")
                    self.mode("advisory")
                else:
                    self.send("edit", target="E001", rev=1, changes={"markdown": "更快的修改"})
                self.assertFalse(future.done())
                self.release.set()
                with self.assertRaises(rb.Rejected) as err:
                    future.result(5)
                self.assertEqual(err.exception.error["code"], code)
        self.assertEqual(rb.load()[0].sections["E001"]["markdown"], "更快的修改")
        self.totals(4, 3)

    def test_t10_feedback(self):
        h = self.harness
        self.answer = DENY
        for i, mode in enumerate(("off", "advisory", "required"), 1):
            p = self.mode(mode)
            req = dict(request_id=f"feedback-{i}", problem=f"规则问题{i}", example="抽听", proposal="允许定性",
                       rule_id="AC03", policy_rev=1)
            self.assertEqual(len(h.tool_ok("inbox", dict(query="AC03"))[0]["suggestions"]), i-1)
            receipt = h.tool_ok("suggest", req)[0]
            h.owner("decide", target=receipt["id"], rev=1, decision="采纳", reason="合理")
            self.assertEqual(p, self.post("owner/autocheck/read", {}))
        policy = ac.policy_at(self.base)
        policy["rules"].reverse()
        policy["rules"].append(dict(text="新增规则", enabled=True))
        self.post("owner/autocheck/save", policy)
        self.post("owner/autocheck/save", policy, 409)
        actual = h.tool_ok("describe", {})[0]
        self.assertEqual(actual, self.stdio("describe", {})["structuredContent"])
        self.assertIn("inputs", actual["actions"]["submit"]["run"]["required"])
        self.assertEqual(actual["autocheck"]["rules"][-1]["id"], "AC04")
        self.totals(0, 6)
        self.submit("AUTOCHECK_REJECTED")
        self.assertTrue(self.stdio("submit", self.req)["isError"])
        for call in self.calls:
            self.assertIn("新增规则", call["messages"][0]["content"])
        self.totals(2, 6)

    def test_t11_owner(self):
        self.environment()
        self.start = self.count()
        self.submit()
        self.mode()
        self.answer = DENY
        req = dict(op="correct", target="A001", rev=1, statement="修正", basis="证据")
        token = self.post("owner/preview", req)["token"]
        self.totals(0, 1)
        first = self.post("owner/confirm", dict(token=token), 400)
        self.assertTrue(first["autocheck"]["can_skip"])
        self.assertTrue(0 < first["autocheck"]["skip_seconds"] <= 180)
        done = self.post("owner/confirm", dict(token=token, skip_autocheck=True))
        self.assertEqual(done["request_id"], first["request_id"])
        self.assertEqual(done["autocheck"]["outcome"], "overridden")
        self.mode("required")
        delete = dict(op="delete", target="E001", rev=1, request_id="delete")
        self.assertFalse(self.post("submit", delete, 400)["autocheck"]["can_skip"])
        self.mode("off")
        self.post("submit", delete)
        self.mode("required")
        self.assertFalse(self.post("submit", dict(delete, request_id="noop", rev=2))["changed"])
        self.totals(2, 3)

    def test_t12_recovery(self):
        self.mode("required")
        self.answer = "untrusted-response"
        result = self.submit("AUTOCHECK_UNAVAILABLE")
        p = self.post("owner/autocheck/read", {})
        rb.atomic(self.base / ac.POLICY, "{corrupt")
        self.submit("AUTOCHECK_CONFIG")
        settings = self.post("owner/autocheck/read", {})
        self.assertTrue(settings["config_error"])
        self.harness.tool_ok("inbox", {})
        rb.reader(rb.load()[0])
        self.post("owner/autocheck/save", dict(policy_rev=0, rules=[], model="", mode="off"))
        for private in ("untrusted-response", self.req["markdown"], "fictitious-test-only", self.config["url"],
                        "private-model"):
            self.assertNotIn(private, rb.dump([p, result, settings, rb.read(self.base / rb.LOG)]))
        self.totals(1, 0)

    def test_advisory_cache_failure_and_local_only(self):
        self.assertIsNone(ac.binding(dict(self.config, url="https://example.invalid/review")))
        self.assertIsNone(ac.binding(dict(self.config, url="http://127.0.0.1@other.invalid/chat")))
        self.mode()
        self.answer = DENY
        with patch.object(ac, "save_cache", return_value=False):
            out = self.submit("AUTOCHECK_REJECTED")
            self.assertFalse(out["autocheck"]["can_skip"])
        self.submit("AUTOCHECK_REJECTED", skip_autocheck=True)
        self.totals(2, 0)

    def test_file_rechecked_and_identical_concurrent_request(self):
        self.submit()
        self.mode("required")
        image = self.workspace / "result.png"
        self.fixture_image(image, "blue")
        report = self.workspace / "draft.md"
        report.write_text("# 图\n![图](result.png)", encoding="utf-8")
        req = dict(op="report", target="E001", rev=1, request_id="same", title="图",
                   location=str(report), save=True)
        with ThreadPoolExecutor() as pool:
            for i in range(3):
                self.release.clear()
                self.hold.set()
                future = pool.submit(service.App().tool, "submit", req)
                for _ in range(300):
                    if not self.hold.is_set():
                        break
                    Event().wait(0.01)
                self.assertFalse(self.hold.is_set())
                if i == 0:
                    self.fixture_image(image, "red")
                elif i == 1:
                    report.write_text("# 新图\n![图](result.png)", encoding="utf-8")
                else:
                    done = self.submit(None, req)
                self.release.set()
                if i < 2:
                    with self.assertRaises(ac.Blocked) as err:
                        future.result(5)
                    self.assertEqual(err.exception.error["code"], "AUTOCHECK_CONTEXT_CHANGED")
                    self.assertFalse(err.exception.response["autocheck"]["can_skip"])
                    self.assertFalse((self.base / "images").exists())
                else:
                    self.assertEqual(future.result(5), done)
        self.assertNotIn(str(report), rb.dump(self.calls))
        self.totals(4, 2)

    def test_review_uses_current_run_only(self):
        env = self.environment()
        self.submit()
        self.send("run", target="E001", title="运行", inputs=[env], rev=1, result="原观察", state="进行中")
        self.mode("required")
        self.send("update", target="E001/R1", state="完成", rev=2)
        data = json.loads(self.calls[-1]["messages"][1]["content"])
        self.assertEqual(data["after"]["inputs"], [env])
        self.assertEqual(data["after"]["结果"], "原观察")
        self.assertEqual(data["before"]["状态"], "进行中")
        self.assertNotIn(self.req["markdown"], rb.dump(data))
        self.totals(1, 4)
