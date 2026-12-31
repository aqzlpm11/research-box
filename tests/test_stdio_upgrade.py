import json
import subprocess
import sys

import rb
from .service_fixture import ServiceFixture


class StdioUpgrade(ServiceFixture):
    def setUp(self):
        super().setUp()
        self.open_project()
        self.copy_runtime()
        self.init = self.root / "src/research_box/__init__.py"
        self.marker = self.storage / "web-version.local.json"
        self.marker.unlink()

    def tearDown(self):
        if hasattr(self, "proc"):
            self.close(self.proc)
        super().tearDown()

    def start(self, version):
        rb.atomic(self.init, f'VERSION = "{version}"\n')
        self.proc = subprocess.Popen([sys.executable, "-B", str(self.root / "service.py"), "--stdio"],
                                     cwd=self.workspace, text=True, encoding="utf8", stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(self.close, self.proc)

    def close(self, proc):
        if proc.poll() is None:
            proc.stdin.close()
            proc.wait(5)
        proc.stdout.close()
        proc.stderr.close()
        proc.stdin.close()

    def call(self, method="tools/call", name="describe", **args):
        msg = dict(jsonrpc="2.0", id=42, method=method, params=dict(name=name, arguments=args))
        self.proc.stdin.write(rb.dump(msg)+"\n")
        self.proc.stdin.flush()
        reply = json.loads(self.proc.stdout.readline())
        self.assertEqual(reply["id"], 42)
        return reply

    def test_in_place(self):
        self.start("0.0.9")
        self.assertEqual(self.call("initialize")["result"]["serverInfo"]["version"], "0.0.9")
        self.assertEqual(self.call()["result"]["structuredContent"]["server_version"], "0.0.9")
        self.assertEqual(self.harness.tool_ok("describe", {})[0]["server_version"], rb.VERSION)
        req = dict(op="asset", project=self.project, kind="环境", title="旧入口", request_id="old")
        self.assertTrue(self.call(name="submit", **req)["result"]["structuredContent"]["ok"])
        req.update(title="新入口", request_id="new")
        before = (self.storage / rb.LOG).read_bytes()
        rb.atomic(self.init, 'VERSION = "0.0.10"\n')
        receipt = self.call(name="submit", **req)["result"]["structuredContent"]
        self.assertTrue(receipt["ok"])
        after = (self.storage / rb.LOG).read_bytes()
        self.assertEqual(len(after.splitlines()), len(before.splitlines()) + 1)
        self.assertFalse((self.storage / "autocheck-recent.local.json").exists())
        self.assertFalse((self.storage / "autocheck-review.local.sqlite3").exists())
        self.assertEqual(self.call()["result"]["structuredContent"]["server_version"], "0.0.10")
        rb.atomic(self.init, 'VERSION = "0.0.11"\n')
        self.assertEqual(self.call()["result"]["structuredContent"]["server_version"], "0.0.11")
        self.assertEqual(self.call(name="submit", **req)["result"]["structuredContent"], receipt)
        self.assertEqual((self.storage / rb.LOG).read_bytes(), after)
        rb.atomic(self.init, 'VERSION = "0.0.9"\n')
        self.assertEqual(self.call()["result"]["structuredContent"]["server_version"], "0.0.9")

    def test_lost_reply_is_not_replayed(self):
        self.start("0.0.9")
        self.call("initialize")
        tools = self.init.with_name("tools.py")
        with tools.open("a", encoding="utf8") as f:
            f.write("""
from pathlib import Path
original_dispatch = dispatch
def dispatch(name, args, **kwargs):
    receipt = original_dispatch(name, args, **kwargs)
    if name == "submit":
        with Path("attempts").open("a") as attempts:
            attempts.write("x")
        if Path("attempts").stat().st_size == 1:
            raise SystemExit(1)
    return receipt
""")
        rb.atomic(self.init, 'VERSION = "0.0.10"\n')
        req = dict(op="experiment", project=self.project, markdown="# 仅写入一次", request_id="once")
        before = (self.storage / rb.LOG).read_bytes()
        error = self.call(name="submit", **req)["result"]["structuredContent"]["error"]
        self.assertEqual(error["code"], "SERVER_RESPONSE_LOST")
        self.assertEqual(self.call()["result"]["structuredContent"]["server_version"], "0.0.10")
        self.assertEqual((self.workspace / "attempts").read_text(), "x")
        self.assertTrue(self.call(name="submit", **req)["result"]["structuredContent"]["ok"])
        self.assertEqual((self.workspace / "attempts").read_text(), "xx")
        self.assertEqual(len((self.storage / rb.LOG).read_bytes().splitlines()), len(before.splitlines()) + 1)

    def test_location_across_transports(self):
        self.start(rb.VERSION)

        def tool(name, **args):
            return self.call(name=name, **args)["result"]["structuredContent"]

        self.assertNotIn("location_status", rb.dump(tool("describe")))
        asset = tool("submit", op="asset", project=self.project, kind="数据", title="数据",
                     location="main", request_id="asset")
        loc = dict(op="location", target=asset["id"], location="copy")
        self.harness.tool_ok("submit", dict(loc, rev=1, request_id="append"))
        updated = tool("submit", **loc, rev=2, request_id="update", description="缓存说明")
        self.assertEqual(updated["rev"], 3)
        self.assertEqual(tool("list", project=self.project, query="缓存说明")["total"], 1)
        shown = tool("show", id=asset["id"])
        self.assertEqual(shown["sections"][0]["locations"][1], dict(location="copy", description="缓存说明"))
        bad = tool("submit", **loc, rev=3, status="已核验", request_id="invalid")
        self.assertEqual(bad["error"]["code"], "INVALID_FIELD")
        self.assertIn("description", bad["error"]["message"])
        self.assertEqual(self.harness.tool_ok("show", dict(id=asset["id"]))[0]["rev"], 3)

    def test_same_library(self):
        import service
        self.start("0.0.9")
        self.call("initialize")
        with service.make_server(0):
            self.assertIn("同库网页版本", rb.dump(self.call()))
        rb.atomic(self.init, 'VERSION = "0.0.1000"\n')
        self.assertIn("result", self.call())
        self.init.unlink()
        self.assertEqual(self.call("ping")["error"]["data"]["code"], "SERVER_RESTART_REQUIRED")
        rb.atomic(self.init, 'VERSION = "0.0.1000"\n')
        rb.atomic(self.marker, "bad")
        self.assertIn("标记", self.call("initialize")["error"]["message"])
        self.marker.unlink()
        self.assertEqual(self.call()["result"]["structuredContent"]["server_version"], "0.0.1000")

    def test_incomplete_upgrade(self):
        self.start("0.0.9")
        self.call("initialize")
        tools = self.init.with_name("tools.py")
        original = tools.read_bytes()
        tools.write_text("raise ImportError('private detail')", encoding="utf8")
        rb.atomic(self.init, 'VERSION = "0.0.10"\n')
        before = (self.storage / rb.LOG).read_bytes()
        error = self.call(name="submit", op="experiment", project=self.project,
                          markdown="# 不应写入", request_id="blocked")["result"]["structuredContent"]["error"]
        self.assertEqual(error["code"], "SERVER_RESTART_REQUIRED")
        self.assertNotIn("private detail", str(error))
        tools.write_bytes(original)
        self.assertEqual(self.call()["result"]["structuredContent"]["server_version"], "0.0.10")
        self.assertEqual((self.storage / rb.LOG).read_bytes(), before)
