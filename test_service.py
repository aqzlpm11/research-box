"""T13 验收：浏览器库主 + MCP 共用同一本机库。

图片测试使用 requirements.txt 中的依赖。要求 service.make_server(port=0) 且读取可 patch 的 rb.ROOT。
运行：python -m unittest test_service.py -v
"""
import base64
import http.client
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import rb
import service
from check_paths import LOCAL


def _unwrap(structured):
    if isinstance(structured, dict):
        if "ok" in structured:
            return structured
        for key in ("result", "data"):
            inner = structured.get(key)
            if isinstance(inner, dict) and "ok" in inner:
                return inner
    return structured


def _find_dict(value, key, wanted):
    if isinstance(value, dict):
        if value.get(key) == wanted:
            return value
        for item in value.values():
            found = _find_dict(item, key, wanted)
            if found is not None:
                return found
    elif isinstance(value, list):
        for item in value:
            found = _find_dict(item, key, wanted)
            if found is not None:
                return found
    return None


def _check(condition, message):
    if not condition:
        raise AssertionError(message)


class Harness:
    """一个隔离临时库上的 HTTP 客户端。"""

    def __init__(self, server):
        self.server = server

    def request(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            payload = None
            req_headers = {"Connection": "close"}
            if headers:
                req_headers.update(headers)
            if body is not None:
                payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
                req_headers.setdefault("Content-Type", "application/json; charset=utf-8")
            conn.request(method, path, body=payload, headers=req_headers)
            resp = conn.getresponse()
            raw = resp.read()
            return resp.status, resp.getheaders(), raw.decode("utf-8", "replace")
        finally:
            conn.close()

    def json_request(self, method, path, body=None, headers=None):
        status, resp_headers, text = self.request(method, path, body, headers)
        try:
            data = json.loads(text) if text else None
        except json.JSONDecodeError as exc:
            raise AssertionError(f"{method} {path} 返回非 JSON（{status}）：{text[:300]!r}") from exc
        return status, resp_headers, data

    def browser_login(self):
        status, headers, text = self.request("GET", "/")
        _check(200 <= status <= 399, f"GET / 状态码 {status} 不在 200..399")
        cookies = [value.split(";", 1)[0].strip()
                   for key, value in headers if key.lower() == "set-cookie"]
        cookies = [item for item in cookies if item]
        _check(bool(cookies), "GET / 必须种下浏览器 cookie")
        self.cookie = "; ".join(cookies)
        return status, text

    def owner(self, op, **fields):
        origin = {"Origin": f"http://127.0.0.1:{self.port}",
                  "Cookie": self.cookie}
        body = {"op": op, **fields}
        status, _, preview = self.json_request(
            "POST", "/api/owner/preview", body, origin)
        _check(status in (200, 202), f"owner.preview {op} 状态码 {status}：{preview!r}")
        _check(isinstance(preview, dict), f"owner.preview {op} 非对象：{preview!r}")
        _check(preview.get("ok") is True,
               f"owner.preview {op} 失败：{preview!r}")
        token = preview.get("token")
        _check(isinstance(token, str) and bool(token),
               f"owner.preview {op} 缺少 token：{preview!r}")
        status, _, confirmed = self.json_request(
            "POST", "/api/owner/confirm", {"token": token}, origin)
        _check(status in (200, 202), f"owner.confirm {op} 状态码 {status}：{confirmed!r}")
        _check(isinstance(confirmed, dict), f"owner.confirm {op} 非对象：{confirmed!r}")
        _check(confirmed.get("ok") is True,
               f"owner.confirm {op} 失败：{confirmed!r}")
        return preview, confirmed

    # MCP 标准 JSON-RPC 调用
    def rpc(self, method, params=None):
        self.rpc_id += 1
        body = {"jsonrpc": "2.0", "id": self.rpc_id, "method": method}
        if params is not None:
            body["params"] = params
        status, _, data = self.json_request(
            "POST", "/mcp", body,
            {"Accept": "application/json"})
        _check(status in (200, 202), f"MCP {method} 状态码 {status}：{data!r}")
        _check(isinstance(data, dict), f"MCP {method} 响应不是对象：{data!r}")
        _check(data.get("jsonrpc") == "2.0", f"MCP {method} jsonrpc：{data!r}")
        _check(data.get("id") == self.rpc_id, f"MCP {method} id：{data!r}")
        return data

    def tool_call(self, name, arguments):
        response = self.rpc("tools/call", {"name": name, "arguments": arguments})
        if "error" in response:
            return response["error"], True, None
        result = response.get("result")
        _check(isinstance(result, dict), f"tools/call {name} 缺少 result：{response!r}")
        _check("structuredContent" in result,
               f"tools/call {name} 缺少 structuredContent：{result!r}")
        structured = result["structuredContent"]
        _check(isinstance(structured, dict),
               f"tools/call {name} structuredContent 不是对象：{structured!r}")
        payload = _unwrap(structured)
        failed = (result.get("isError") is True or
                  (isinstance(payload, dict) and payload.get("ok") is False))
        return payload, failed, structured

    def tool_ok(self, name, arguments):
        payload, failed, structured = self.tool_call(name, arguments)
        _check(not failed, f"工具 {name} 应成功：{payload!r}")
        _check(isinstance(payload, dict), f"工具 {name} 结果非对象：{payload!r}")
        if "ok" in payload:
            _check(payload.get("ok") is True, f"工具 {name} 回执：{payload!r}")
        return payload, structured

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class ServiceAcceptanceT13(unittest.TestCase):
    project = "虚构项目T13"

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="rb_t13_")
        # Windows runners can supply an 8.3 TEMP alias. Match the resolved production ROOT.
        base = Path(self.temp.name).resolve(strict=True)
        self.root = base / "library"
        self.workspace = base / "workspace"
        self.root.mkdir()
        self.workspace.mkdir()
        # 服务读取 rb.ROOT/templates 渲染页面，空库需要空账本。
        source_root = Path(rb.__file__).resolve().parent
        shutil.copytree(source_root / "templates", self.root / "templates")
        env = patch.dict(os.environ, RESEARCH_BOX_DATA_DIR="", RESEARCH_BOX_IMPORT_DIR="")
        env.start()
        self.addCleanup(env.stop)
        (self.root / "data").mkdir()
        (self.root / "data" / "history.jsonl").write_text("", encoding="utf-8")
        self.old_root = rb.ROOT
        rb.ROOT = self.root
        self.start_server()

    def start_server(self):
        try:
            made = service.make_server(port=0)
        except Exception:
            rb.ROOT = self.old_root
            self.temp.cleanup()
            raise
        if isinstance(made, tuple):
            server, port = made[0], made[1]
        else:
            server = made
            port = getattr(server, "server_port", None)
            if port is None:
                port = server.server_address[1]
        self.harness = Harness(server)
        self.harness.port = port
        self.harness.rpc_id = 0
        self.harness.cookie = ""
        self.thread = threading.Thread(
            target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        self.thread.start()

    def tearDown(self):
        try:
            self.harness.close()
            self.thread.join(timeout=3)
        finally:
            rb.ROOT = self.old_root
            self.temp.cleanup()

    def open_project(self):
        self.harness.browser_login()
        self.harness.owner("project", project=self.project)

    def test_local_experiment_pins(self):
        self.open_project()
        self.send("experiment", project=self.project, markdown="# 对照")
        h = self.harness
        path = "/api/owner/pin"
        req = dict(target="E001", pinned=True)

        def pin(**changes):
            headers = {"Origin": f"http://127.0.0.1:{h.port}", "Cookie": h.cookie}
            return h.json_request("POST", path, {**req, **changes}, headers)[0]

        def snapshots():
            base = rb.data_dir()
            return {p: p.read_bytes() for p in [base / rb.LOG, base / "index.html", *base.rglob("*.md")]}

        before = snapshots()
        shown = h.tool_ok("show", dict(id="E001"))[0]
        for headers in ({"Cookie": h.cookie}, {"Origin": f"http://127.0.0.1:{h.port}"}):
            self.assertEqual(h.json_request("POST", path, req, headers)[0], 403)
        for changes in (dict(target="A001"), dict(target="E001/R1"), dict(pinned=1), dict(extra=True)):
            self.assertEqual(pin(**changes), 400)
        self.assertEqual(pin(target="E999"), 404)
        self.reject("INVALID_FIELD", op="pin", **req)
        self.assertEqual(pin(), 200)
        self.assertEqual(pin(), 200)
        self.assertEqual(snapshots(), before)
        self.assertNotIn("pinned", rb.reader_data(rb.load()[0])["records"][0])
        self.assertEqual(h.tool_ok("show", dict(id="E001"))[0], shown)
        h.close()
        self.thread.join(timeout=3)
        self.start_server()
        h = self.harness
        h.browser_login()

        def web():
            return h.json_request("GET", "/api/data")[2]

        self.assertTrue(web()["records"][0]["pinned"])
        self.send("delete", target="E001", rev=1)
        self.assertEqual(pin(), 404)
        self.assertNotIn("pinned", web()["trash"][0])
        self.send("restore", target="E001", rev=2)
        self.assertTrue(web()["records"][0]["pinned"])
        self.assertEqual(pin(pinned=False), 200)
        self.assertFalse(web()["records"][0]["pinned"])
        prefs = rb.data_dir() / rb.PIN_FILE
        prefs.write_text("broken", encoding="utf-8")
        self.assertFalse(web()["records"][0]["pinned"])
        self.assertEqual(pin(), 409)
        self.assertEqual(rb.read(prefs), "broken")

    def test_backfill_edit_history_and_trash(self):
        self.open_project()
        h = self.harness
        def submit(op, rid, **fields):
            return h.tool_ok("submit", dict(op=op, request_id=rid, **fields))[0]

        def show(key="E001", **args):
            return h.tool_ok("show", dict(id=key, **args))[0]

        exp = dict(project=self.project, title="对照", purpose="验证", handoff="保持交接")
        submit("experiment", "exp", **exp, occurred_at="2026-06-30")
        run = dict(target="E001", title="测试", inputs=[], method="比较", result="原始结果")
        submit("run", "r1", **run, rev=1, state="失败", actor="甲", occurred_at="2026-06-22")
        submit("run", "r2", **run, rev=2, state="进行中", occurred_at="2026-05-11")
        first = show("E001/R1")
        self.assertEqual(show()["display_date"], "2026-06-30")
        submit("edit", "clear", target="E001", rev=3, changes=dict(occurred_at=None))
        self.assertTrue(show()["date_inferred"])
        self.assertEqual(show()["display_date"], "2026-05-11")
        edit = dict(target="E001/R1", rev=4, actor="乙", changes=dict(
            title="修订", actor="丙", state="完成", result="500 条", occurred_at="2026-04-11T23:40:00-08:00"))
        receipt = submit("edit", "edit", **edit)
        self.assertEqual(submit("edit", "edit", **edit), receipt)
        self.assertEqual(receipt["rev"], 5)
        changed = show("E001/R1")
        self.assertEqual(changed["created_at"], first["created_at"])
        self.assertEqual(changed["history"][-1]["actor"], "乙")
        self.assertIn("状态：完成", changed["body"])
        self.assertIn("经手：丙", changed["body"])
        self.assertEqual(first["body"], show("E001/R1", rev=4)["body"])
        self.assertEqual(show()["display_date"], "2026-04-11")
        self.assertIn("保持交接", show()["sections"][0]["body"])
        for i, (rev, changes, code) in enumerate([
                (4, {"title": "过期"}, "REV_CONFLICT"), (5, {}, "INVALID_FIELD"),
                (5, {"created_at": "伪造"}, "INVALID_FIELD"), (5, {"state": "取消"}, "INVALID_STATE"),
                (5, {"occurred_at": "2026-02-29"}, "INVALID_FIELD"), (5, {"result": "@A999"}, "UNKNOWN_REF")]):
            err, failed, _ = h.tool_call("submit", dict(edit, op="edit", rev=rev, changes=changes, request_id=f"bad{i}"))
            self.assertTrue(failed)
            self.assertEqual(err["error"]["code"], code)
        submit("asset", "a", title="产物", kind="数据", purpose="保留", origin="E001/R1", version="1", location="a")
        submit("attach", "image", target="E001/R1", rev=5, name="曲线", type="image", location="loss.png")
        deleted = submit("delete", "delete", target="E001", rev=6)
        self.assertEqual(deleted["running"], ["E001/R2"])
        self.assertEqual(show("E001/R1")["deleted_at"], show()["deleted_at"])
        self.assertTrue(show("A001")["relations"]["outgoing"][0]["deleted"])
        self.assertEqual(h.tool_ok("list", dict(kind="E"))[0]["total"], 0)
        trash = h.tool_ok("list", dict(kind="E", deleted=True, project=self.project, query="对照"))[0]
        self.assertEqual(trash["records"][0]["id"], "E001")
        self.assertNotIn("loss.png", rb.read(rb.data_dir() / "index.html"))
        self.assertNotIn("loss.png", rb.read(rb.data_dir() / show()["path"]))
        error, _, _ = h.tool_call("submit", dict(edit, op="edit", request_id="hidden", rev=7))
        self.assertEqual(error["error"]["code"], "RECORD_DELETED")
        ledger = rb.data_dir() / rb.LOG
        before = ledger.read_bytes()
        noop = submit("delete", "again", target="E001", rev=7)
        self.assertFalse(noop["changed"])
        self.assertEqual(before, ledger.read_bytes())
        submit("experiment", "another", **exp)
        submit("restore", "restore", target="E001", rev=7)
        self.assertEqual(submit("delete", "again", target="E001", rev=7), noop)
        self.assertFalse(show()["deleted"])
        self.assertTrue(show(rev=7)["deleted"])
        self.assertEqual(show("E001/R1")["attachments"][0]["location"], "loss.png")
        self.assertNotIn("deleted", show("A001")["relations"]["outgoing"][0])
        self.assertEqual(h.tool_ok("list", dict(kind="E"))[0]["total"], 2)
        self.assertEqual(show()["rev"], 8)

    def test_web_edit_and_cycle_protection(self):
        self.open_project()
        h = self.harness
        h.tool_ok("submit", dict(op="experiment", request_id="e", project=self.project,
                                 title="对照", purpose="验证", handoff="等待"))
        h.tool_ok("submit", dict(op="asset", request_id="a", title="资产", kind="数据", purpose="用途",
                                 version="1", location="first", source="外部"))
        endpoint = "/api/submit"
        headers = {"Origin": f"http://127.0.0.1:{h.port}", "Cookie": h.cookie}
        run = dict(op="run", request_id="run", target="E001", rev=1, title="补录", state="完成",
                   method="测试", result="ok", inputs=[dict(ref="A001", role="数据")])
        self.assertNotEqual(h.request("POST", endpoint, run)[0], 200)
        self.assertEqual(h.request("POST", endpoint, run, headers)[0], 200)
        asset = dict(op="edit", request_id="asset-edit", rev=1, target="A001",
                     changes=dict(source=None, origin="E001/R1", version="2", locations=["new", "first"]))
        self.assertEqual(h.tool_call("submit", asset)[0]["error"]["code"], "INVALID_FIELD")
        h.tool_ok("submit", dict(op="edit", request_id="unlink", target="E001/R1", rev=2, changes={"inputs": []}))
        self.assertEqual(h.request("POST", endpoint, asset, headers)[0], 200)
        shown = h.tool_ok("show", {"id": "A001"})[0]
        self.assertEqual([loc["location"] for loc in shown["sections"][0]["locations"]], ["new", "first"])
        self.assertIn("外部", h.request("GET", "/api/markdown?id=A001&rev=1")[2])
        self.assertIn("循环", h.tool_call("submit", dict(op="edit", request_id="cycle", target="E001/R1",
                         rev=3, changes={"inputs": run["inputs"]}))[0]["error"]["message"])
        for op, rev in [("delete", 3), ("restore", 4)]:
            req = dict(op=op, request_id=op, target="E001", rev=rev)
            self.assertEqual(h.request("POST", endpoint, req, headers)[0], 200)
            data = h.json_request("GET", "/api/data")[2]
            self.assertEqual(len(data["trash"]), int(op == "delete"))

    def test_migration_isolated_directory_and_conflicts(self):
        self.open_project()
        self.harness.tool_ok("submit", dict(op="experiment", request_id="e", project=self.project,
                                           title="迁移", purpose="验证", handoff="待复核"))
        shutil.copytree(self.old_root / "skills/research-box", self.root / "skills/research-box")
        source = rb.data_dir()
        for child in source.iterdir():
            child.rename(self.root / child.name)
        ledger = (self.root / rb.LOG).read_bytes()
        with self.assertRaises(rb.Rejected):
            rb.load()
        view = next((self.root / "projects").rglob("*.md"))
        prior = view.read_bytes()
        view.write_text("手写内容", encoding="utf-8")
        with self.assertRaises(rb.Rejected):
            rb.migrate()
        self.assertEqual(rb.read(view), "手写内容")
        view.write_bytes(prior)
        self.assertEqual(rb.migrate(), 2)
        self.assertEqual((source / rb.LOG).read_bytes(), ledger)
        self.assertEqual(rb.load()[0].records["E001"]["title"], "迁移")
        with self.assertRaises(rb.Rejected):
            rb.migrate()
        os.environ["RESEARCH_BOX_DATA_DIR"] = str(self.workspace / "external")
        self.assertEqual(rb.load()[0].sequence, 0)
        self.assertEqual(rb.migrate(), 2)
        self.assertEqual((rb.data_dir() / rb.LOG).read_bytes(), ledger)
        os.environ["RESEARCH_BOX_DATA_DIR"] = str(self.root / "unprotected")
        with self.assertRaises(rb.Rejected):
            rb.load()

    def test_connection_guide_matches_mcp_on_selected_port(self):
        h = self.harness
        origin = f"http://127.0.0.1:{h.port}"
        status, _, page = h.request("GET", "/connect")
        self.assertEqual(status, 200)
        self.assertIn(f"{origin}/connect.md", page)
        self.assertIn(f"codex mcp add research-box --url {origin}/mcp", page)
        self.assertIn("--stdio", page)
        status, headers, guide = h.request("GET", "/connect.md")
        self.assertEqual(status, 200)
        self.assertIn("text/plain", dict(headers)["Content-Type"])
        self.assertIn(f"{origin}/mcp", guide)
        self.assertIn("mcp__research_box__describe", guide)
        status, headers, overlay = h.request("GET", "/connect/research-box.cordis.yml")
        self.assertEqual(status, 200)
        self.assertIn("attachment", dict(headers)["Content-Disposition"])
        self.assertIn(f"url: '{origin}/mcp'", overlay)
        self.assertIn("transport: streamable-http", overlay)
        status, headers, overlay = h.request("GET", "/connect/research-box.stdio.cordis.yml")
        self.assertEqual(status, 200)
        self.assertIn("research-box.stdio.cordis.yml", dict(headers)["Content-Disposition"])
        self.assertIn("transport: stdio", overlay)
        self.assertIn("command: python", overlay)
        self.assertIn("'service.py'", overlay)
        for name in service.CONNECT_FILES:
            text = h.request("GET", name)[2]
            for path in (sys.executable, str(Path(service.__file__).resolve()), str(self.root)):
                self.assertNotIn(path, text)
                self.assertNotIn(rb.dump(path)[1:-1], text)
            self.assertNotIn("@@", text)
            self.assertIsNone(LOCAL.search(text), name)
        self.assertIn("Resolve-Path", page)
        self.assertIn("Resolve-Path", guide)
        self.assertIn("'--stdio'", overlay)
        info = h.rpc("initialize", {"protocolVersion": "2025-11-25"})["result"]["serverInfo"]
        self.assertEqual(info, {"name": "research-box", "version": rb.VERSION})
        badge = f'<small class="version-tag">v{info["version"]}</small>'
        for document in (page, h.request("GET", "/")[2], rb.reader(rb.load()[0])):
            self.assertEqual(document.count(badge), 1)
        self.assertEqual(h.tool_ok("describe", {})[0]["projects"], [])

    def test_stdio_and_http_share_tools_ledger_and_request_ids(self):
        self.open_project()
        for name in ("service.py", "rb.py", "report_files.py", "admission.py", "catalogue.py", "relations.py"):
            shutil.copy2(self.old_root / name, self.root / name)
        request = dict(op="experiment", request_id="two-transports", project=self.project,
                       title="两种入口", body="行\u2028段\u2029", purpose="核对账本", handoff="待验证。")

        def rpc_message(ident, method, **params):
            return rb.dump(dict(jsonrpc="2.0", id=ident, method=method, params=params))

        notification = rb.dump(dict(jsonrpc="2.0", method="notifications/initialized"))
        messages = [
            rpc_message(1, "initialize", protocolVersion="2025-11-25"), notification,
            "{", "x" * (service.BODY_LIMIT + 12), rpc_message(2, "tools/list"),
            rpc_message(3, "tools/call", name="submit", arguments=request),
        ]
        result = subprocess.run(
            [sys.executable, "-B", str(self.root / "service.py"), "--stdio"],
            input="\n".join(messages) + "\n", capture_output=True, encoding="utf-8", timeout=10,
            cwd=self.workspace, check=True,
        )
        initialized, malformed, oversized, tools, submitted = map(json.loads, result.stdout.splitlines())
        self.assertEqual(initialized["result"]["serverInfo"]["name"], "research-box")
        self.assertEqual(malformed["error"]["code"], -32700)
        self.assertEqual(oversized["error"]["code"], -32600)
        self.assertEqual(tools["result"], self.harness.rpc("tools/list")["result"])
        receipt = submitted["result"]["structuredContent"]
        self.assertEqual(receipt["id"], "E001")
        shown, _ = self.harness.tool_ok("show", {"id": receipt["id"]})
        self.assertEqual(shown["title"], request["title"])
        self.assertEqual(shown["sections"][0]["body_text"], request["body"])
        self.reject("REQUEST_CONFLICT", **dict(request, body="另一个版本"))
        repeated, _ = self.harness.tool_ok("submit", request)
        self.assertEqual(repeated, receipt)
        self.assertEqual(len(rb.read(self.root / "data" / rb.LOG).strip().split("\n")), 2)
        edit = dict(op="edit", request_id="stdio-edit", target="E001", rev=1,
                    changes=dict(purpose="补充信息", occurred_at="2025-03-01"))
        delete = dict(op="delete", request_id="stdio-delete", target="E001", rev=2)
        calls = [rpc_message(i, "tools/call", name="submit", arguments=req)
                 for i, req in enumerate((edit, delete), 1)]
        calls.append(rpc_message(3, "tools/call", name="list", arguments=dict(deleted=True)))
        for i, kind in enumerate(["环境", "模型"], 4):
            calls.append(rpc_message(i, "tools/call", name="submit",
                                     arguments=dict(op="asset", request_id=f"stdio-{i}", kind=kind, markdown="# " + kind)))
        calls.extend([
            rpc_message(6, "tools/call", name="submit", arguments=dict(
                op="asset", request_id="stdio-6", kind="代码", markdown="# 仓库",
                locations=[dict(location="team:/repo", name="团队"), dict(location="lab:/repo", description="未回传")])),
            rpc_message(7, "tools/call", name="show", arguments=dict(id="A002")),
        ])
        result = subprocess.run([sys.executable, "-B", str(self.root / "service.py"), "--stdio"],
                                input="\n".join(calls) + "\n", capture_output=True, encoding="utf-8",
                                timeout=10, cwd=self.workspace, check=True)
        edited, deleted, trash, env, missing, asset, shown = [json.loads(line)["result"]["structuredContent"]
                                  for line in result.stdout.splitlines()]
        self.assertEqual(asset["id"], "A002")
        self.assertEqual(shown, self.harness.tool_ok("show", dict(id="A002"))[0])
        self.assertEqual(env["id"], "A001")
        self.assertEqual(missing["error"]["code"], "INVALID_FIELD")
        self.assertEqual(edited["rev"], 2)
        self.assertEqual(trash["records"][0]["occurred_at"], "2025-03-01")
        self.assertEqual(self.harness.tool_ok("submit", delete)[0], deleted)
        self.assertTrue(self.harness.tool_ok("show", {"id": "E001"})[0]["deleted"])
        self.harness.tool_ok("submit", dict(op="restore", target="E001", rev=3, request_id="http-restore"))
        self.assertEqual(self.harness.tool_ok("list", {})[0]["total"], 3)

    def add_starter_fixture(self):
        shutil.copytree(self.old_root / "examples", self.root / "examples")

    def test_starter_records_use_workbench_and_can_be_dismissed_without_writing_history(self):
        self.add_starter_fixture()
        h = self.harness
        _, page = h.browser_login()
        self.assertIn('<button id="records">工作台</button>', page)
        self.assertNotIn('<button id="examples">', page)
        _, _, data = h.json_request("GET", "/api/data")
        self.assertTrue(data["starter"])
        self.assertIn("E001", {r["id"] for r in data["records"]})
        self.assertEqual(data["projects"], [])
        self.assertEqual(h.tool_ok("list", {})[0]["records"], [])
        self.assertEqual(h.request("GET", "/api/markdown?id=E001&scope=starter")[0], 200)

        h.owner("dismiss_samples")
        self.assertEqual((self.root / "data" / rb.LOG).read_bytes(), b"")
        _, _, data = h.json_request("GET", "/api/data")
        self.assertFalse(data["starter"])
        self.assertEqual(data["records"], [])
        self.assertTrue((self.root / "data" / rb.SAMPLES_DISMISSED).is_file())
        self.assertEqual(h.request("GET", "/api/markdown?id=E001&scope=starter")[0], 404)

    def test_first_project_replaces_starter_view(self):
        self.add_starter_fixture()
        self.open_project()
        _, _, data = self.harness.json_request("GET", "/api/data")
        self.assertFalse(data["starter"])
        self.assertEqual(data["projects"], [self.project])
        self.assertEqual(data["records"], [])
        self.assertFalse((self.root / "data" / rb.SAMPLES_DISMISSED).exists())

    def test_clean_checkout_initializes_ledger_on_first_write(self):
        ledger = self.root / "data" / rb.LOG
        ledger.unlink()
        _, _, data = self.harness.json_request("GET", "/api/data")
        self.assertEqual(data["projects"], [])
        self.assertFalse(ledger.exists())
        self.open_project()
        self.assertIn(self.project, rb.read(ledger))
        data = self.harness.json_request("GET", "/api/data")[2]
        self.assertEqual(data["projects"], [self.project])
        ledger.unlink()
        status, _, conflict = self.harness.json_request("GET", "/api/data")
        self.assertEqual(status, 409)
        self.assertEqual(conflict["error"]["code"], "STORE_CONFLICT")

    def test_report_feedback_returns_to_submitter_without_creating_suggestion(self):
        h = self.harness
        self.open_project()
        record, _ = h.tool_ok("submit", {"op": "experiment", "request_id": "feedback-exp",
                                       "project": self.project, "title": "覆盖复核", "purpose": "对照结果",
                                       "handoff": "待核对报告。"})
        request = {"op": "report", "request_id": "feedback-report", "target": record["id"],
                   "rev": record["rev"], "title": "覆盖对照", "location": "local:/result"}
        for i, patch in enumerate(({}, {"summary": "见附件"}, {"summary": "两组各覆盖 500 条样本。"}), 1):
            req = dict(request, request_id=f"report-{i}", title=f"对照{i}", rev=i,
                       location=f"lab:/report{i}.html", **patch)
            accepted, _ = h.tool_ok("submit", req)
            self.assertEqual(accepted["item"], i)
        before = (rb.data_dir() / rb.LOG).read_bytes()
        error, failed, _ = h.tool_call("submit", dict(req, request_id="duplicate", rev=4))
        self.assertTrue(failed)
        self.assertEqual(error["error"]["code"], "DUPLICATE")
        self.assertEqual((rb.data_dir() / rb.LOG).read_bytes(), before)
        materials = h.tool_ok("show", {"id": record["id"]})[0]["attachments"]
        self.assertEqual([a["name"] for a in materials], ["对照1", "对照2", "对照3"])
        self.assertEqual(h.tool_ok("inbox", {})[0]["suggestions"], [])

    def send(self, op, **fields):
        self.serial = getattr(self, "serial", 0) + 1
        req = {"op": op, "request_id": f"sparse-{self.serial}", **fields}
        return self.harness.tool_ok("submit", req)[0]

    def reject(self, code, **request):
        ledger = rb.data_dir() / rb.LOG
        before = ledger.read_bytes()
        error, failed, _ = self.harness.tool_call("submit", {"request_id": "rejected", **request})
        self.assertTrue(failed)
        self.assertEqual(error["error"]["code"], code)
        self.assertEqual(ledger.read_bytes(), before)

    def test_sparse_writes(self):
        self.open_project()
        self.send("experiment", project=self.project, title="问题", handoff="保持")
        self.send("run", target="E001", rev=1, title="观察")
        self.send("update", target="E001/R1", rev=2, method="方法", state="未知")
        self.send("update", target="E001/R1", rev=3, state="进行中")
        patch = dict(op="update", target="E001/R1", rev=4)
        self.reject("INVALID_FIELD", **patch)
        self.reject("DUPLICATE", **patch, method="方法")
        self.reject("UNKNOWN_REF", **patch, inputs=[dict(role="数据", ref="A999")], handoff="错误")
        self.send(**patch, state="完成")
        self.reject("INVALID_STATE", op="update", target="E001/R1", rev=5, method="修订")
        self.send("edit", target="E001/R1", rev=5, changes=dict(method=None, result="补记"))
        exp = self.harness.tool_ok("show", dict(id="E001"))[0]
        self.assertIn("保持", exp["sections"][0]["body"])
        self.assertIn("补记", exp["sections"][1]["body"])
        for title in ("甲", "乙"):
            self.send("asset", kind="模型", title=title, location="lab:/same")
        self.send("location", target="A001", rev=1, location="lab:/copy", status="未核验")
        self.send("edit", target="A001", rev=2, changes=dict(version="1", purpose="验证"))
        self.reject("DUPLICATE", op="edit", target="A002", rev=1, changes=dict(version="1"))
        self.send("edit", target="A001", rev=3, changes=dict(version=None, purpose=None))
        self.send("edit", target="A002", rev=1, changes=dict(version="1"))
        self.reject("INVALID_FIELD", op="edit", target="A002", rev=2, changes=dict(title=None))

    def test_body_roundtrip_and_relations(self):
        self.open_project()
        h = self.harness
        self.send("experiment", project=self.project, title="问题", body="实验正文")
        self.send("asset", title="模型", kind="模型", location="a", body="模型正文")
        self.send("asset", title="对照", kind="模型", location="b")
        raw = ("  # 观察\r\n\t|样本|结果|\n## R99\n- 状态：完成\n@A001 和 @A777，" +
               "汉" * 620 + "\u2028下一行\u2029\n`@A002`\n```py\n@A002\n```\n</script><img src=x>  ")
        req = dict(op="run", target="E001", title="抽听", rev=1, body=raw, request_id="body")
        receipt = h.tool_ok("submit", req)[0]
        self.assertEqual(receipt, h.tool_ok("submit", req)[0])
        self.assertEqual(len((rb.data_dir() / rb.LOG).read_bytes().splitlines()), 5)
        self.assertNotIn("</script><img", h.request("GET", "/")[2])
        self.assertIn("````\n", rb.read(rb.data_dir() / "projects" / self.project / "E001.md"))
        h.close()
        self.thread.join(timeout=3)
        self.start_server()
        h = self.harness
        first = h.tool_ok("show", dict(id=receipt["id"]))[0]
        self.assertEqual(first["body_text"], raw)
        self.assertIn("状态：未知", first["body"])
        self.assertEqual(first["relations"]["outgoing"], [dict(ref="A001", kind="mention")])
        self.send("run", target="E001", rev=2, title="登记", inputs=[dict(role="模型", ref="A001")])
        self.send("update", target="E001/R1", rev=3, state="进行中")
        self.send("update", target="E001/R1", rev=4, body="新正文")
        self.send("update", target="E001/R1", rev=5, method="方法", handoff="交接")
        self.assertEqual(h.tool_ok("show", dict(id=receipt["id"], rev=4))[0]["body_text"], raw)
        self.assertEqual(h.tool_ok("show", dict(id="A001"))[0]["relations"]["incoming"],
                         [dict(kind="input", ref="E001/R2", role="模型")])
        self.send("location", target="A001", rev=1, location="c", status="未核验")
        for target, rev, body in [("A001", 2, "模型正文"), ("E001", 6, "实验正文"), ("E001/R1", 8, "新正文")]:
            def current():
                record = h.tool_ok("show", dict(id=target))[0]
                return record if "/" in target else record["sections"][0]
            self.assertEqual(current()["body_text"], body)
            self.send("edit", target=target, rev=rev, changes=dict(body="  补记\n  "))
            self.assertEqual(current()["body_text"], "  补记\n  ")
            self.send("edit", target=target, rev=rev+1, changes=dict(body=None))
            self.assertNotIn("body_text", current())
        for bad in (False, "  \n", "bad\0", "x\x01"):
            self.reject("INVALID_FIELD", op="experiment", project=self.project, title="错误", body=bad)
        self.reject("INVALID_FIELD", op="edit", target="E001", rev=10, changes=dict(body_text="非法"))
        before = (rb.data_dir() / rb.LOG).read_bytes()
        for extra in (0, 2048, 8192):
            status, _, result = h.json_request("POST", "/mcp", dict(body="a" * (service.BODY_LIMIT + extra)))
            self.assertEqual((status, result["error"]["code"]), (400, "INVALID_FIELD"))
            self.assertIn("128 KiB", result["error"]["message"])
        self.assertEqual(before, (rb.data_dir() / rb.LOG).read_bytes())


    def test_run_retrieval(self):
        self.open_project()
        h = self.harness
        def find(**args):
            args.setdefault("project", self.project)
            return h.tool_ok("list", args)[0]
        self.send("experiment", project=self.project, title="第一组")
        self.send("asset", kind="数据", title="资料", location="lab:/shared-needle")
        for n in range(1, 13):
            patch = {}
            if n == 2:
                patch = dict(method="PairCode", body="文" * 300 + "PairCode 原文 原线索" + "后" * 200)
            if n == 10:
                patch = dict(inputs=[dict(role="数据", ref="A001", detail="PairCode Cb32f")])
            self.send("run", target="E001", rev=n, title=f"操作{n}", **patch)
        self.assertEqual(find()["total"], 2)
        self.assertEqual(find(kind="E")["records"][0]["run_count"], 12)
        matches = find(query="  pAIRcode  ")
        self.assertEqual(matches["total"], 2)
        self.assertEqual({m["match"]["field"] for m in matches["records"]}, {"method", "inputs.detail"})
        self.assertEqual(find(kind="E", query="paircode")["records"][0]["match"]["id"], "E001/R2")
        self.assertEqual(find(kind="A", query="paircode")["total"], 0)
        match = find(query="原线索")["records"][0]
        self.assertIn("原线索", match["match"]["snippet"])
        self.assertLessEqual(max(len(match["match"]["snippet"]), len(match["summary"])), 120)
        self.assertEqual(find(query=" @e001/r1 ")["records"][0]["id"], "E001/R1")
        pages = [find(parent="E001", limit=5, offset=i) for i in (0, 5, 10)]
        self.assertEqual([p["total"] for p in pages], [12]*3)
        self.assertEqual([r["id"] for p in pages for r in p["records"]], [f"E001/R{i}" for i in range(1, 13)])
        self.assertEqual(find(parent="E001", query="paircode")["total"], 2)
        for args, code in [({"parent": "R1"}, "INVALID_FIELD"), ({"parent": "E999"}, "UNKNOWN_REF"),
                           ({"parent": "E001", "kind": "A"}, "INVALID_FIELD"), ({"limit": 201}, "INVALID_FIELD")]:
            self.assertEqual(h.tool_call("list", args)[0]["error"]["code"], code)
        h.owner("project", project="其他")
        self.send("experiment", project="其他", title="第二组")
        self.send("run", target="E002", rev=1, title="另一次", body="CB32F")
        self.assertEqual(find(kind="R", query="cb32f")["total"], 1)
        self.assertTrue(h.tool_call("list", dict(query="cb32f"))[1])
        self.assertEqual(find(query="cb32f", project=self.project)["total"], 1)
        self.assertEqual(find(parent="E001", project="其他")["total"], 0)
        self.send("update", target="E001/R2", rev=13, result="历史观察")
        self.send("update", target="E001/R2", rev=14, body="SHARED-needle", result="新结果")
        self.send("report", target="E001", rev=15, title="评估", location="lab:/report",
                  summary="shared-needle", request_id="internal-request-id")
        self.assertEqual(find(query="shared-needle")["total"], 3)
        self.assertEqual(find(query="LAB:/REPORT")["total"], 1)
        for word in ("原线索", "internal-request-id", "updates", "initial", "历史观察", "文件内独有词"):
            self.assertEqual(find(query=word)["total"], 0)
        self.send("delete", target="E001", rev=16)
        self.assertEqual(find(parent="E001")["total"], 0)
        self.assertEqual(find(deleted=True)["total"], 1)
        self.assertEqual(find(query="shared-needle", deleted=True)["total"], 2)
        self.assertEqual(find(query="shared-needle")["total"], 1)
        self.send("restore", target="E001", rev=17)
        self.assertEqual(find(query="shared-needle", kind="R")["records"][0]["id"], "E001/R2")
        self.assertIn("原线索", h.tool_ok("show", dict(id="E001/R2", rev=13))[0]["body_text"])


    def test_second_client_recovers_original_in_two_calls(self):
        self.project = "虚构听评"
        self.open_project()
        e = self.send("experiment", request_id="ex-01", project=self.project, title="长静音会影响识别吗？")
        self.assertEqual((e["id"], e["rev"]), ("E001", 1))
        body = ("20 条中有 3 条在长静音后吞掉句首。\n\n"
                "其中 2 条原音频也听不清，不能归因于模型。\n线索在 lab-a:/listen/cases.csv。")
        run = self.send("run", request_id="listen-01", target=e["id"], rev=e["rev"],
                        title="抽听长静音样本", body=body)
        reader = Harness(self.harness.server)
        reader.port, reader.rpc_id = self.harness.port, 0
        page = reader.tool_ok("list", dict(query="吞掉句首"))[0]
        self.assertEqual(page["total"], 1)
        hit = page["records"][0]
        self.assertEqual((hit["id"], hit["kind"], hit["rev"], hit["state"], hit["match"]["field"]),
                         ("E001/R1", "R", 2, "未知", "body"))
        self.assertIn("吞掉句首", hit["match"]["snippet"])
        shown = reader.tool_ok("show", dict(id=hit["id"]))[0]
        self.assertEqual(reader.rpc_id, 2)
        self.assertEqual(shown["body_text"], body)
        self.assertIn("- 状态：未知", shown["body"])
        update = dict(request_id="listen-02", target=hit["id"], rev=run["rev"], result="需要复核原音频。")
        self.assertEqual(self.send("update", **update)["rev"], 3)
        self.assertEqual(self.send("update", **update)["rev"], 3)
        self.reject("REV_CONFLICT", op="update", **dict(update, request_id="listen-03"))
        current = reader.tool_ok("show", dict(id=e["id"]))[0]["sections"]
        self.assertEqual(current[1]["body_text"], body)
        self.assertIn("- 状态：未知", current[1]["body"])
        self.assertEqual(rb.value(current[0], "交接"), "")
        old = reader.tool_ok("show", dict(id=hit["id"], rev=2))[0]
        self.assertNotIn(update["result"], old["body"])

    def test_stale_view_search_and_conflict(self):
        self.open_project()
        self.send("experiment", project=self.project, title="旧实验", purpose="对照", handoff="待复核")
        path = rb.data_dir() / "projects" / self.project / "E001.md"
        before = path.read_bytes()
        request = dict(project=self.project, title="补记", request_id="stale-note", body="找回滞后记录")
        with patch.object(rb, "publish", side_effect=OSError("模拟失败")):
            self.assertEqual(self.send("experiment", **request)["view_status"], "stale")
        self.assertEqual(self.harness.tool_ok("list", dict(query="滞后记录"))[0]["total"], 1)
        self.assertEqual(self.send("experiment", **request)["id"], "E002")
        self.assertEqual(path.read_bytes(), before)
        path.write_bytes(before + b"manual")
        self.reject("STORE_CONFLICT", op="edit", target="E001", rev=1, changes=dict(body="不要覆盖"))
        self.assertEqual(path.read_bytes(), before + b"manual")

    def test_markdown_research(self):
        self.open_project()
        def show(key, **opts):
            return self.harness.tool_ok("show", dict(id=key, **opts))[0]
        def find(word):
            return self.harness.tool_ok("list", dict(query=word))[0]["records"]
        self.send("experiment", project=self.project, markdown="# 数据去重是否有效？")
        self.send("run", target="E001", rev=1, markdown="# 基线\n\nWER 9.1%", state="完成")
        self.send("run", target="E001", rev=2, markdown="准备训练")
        raw = ("# 去重数据训练\r\n\n|WER|\n|---|\n|8.2%|\n## R99\n- 状态：失败\n"
               "  缩进\u2028" + "长" * 600 + "\n</script><img src=x>\n")
        self.send("update", target="E001/R2", rev=3, markdown=raw)
        self.send("update", target="E001/R2", rev=4, state="完成")
        self.assertEqual(show("E001/R2")["markdown"], raw)
        self.assertEqual(self.harness.request("GET", "/api/markdown?id=E001/R2&rev=5&document=1")[2], raw)
        self.assertNotIn("</script><img src=x>", self.harness.request("GET", "/")[2])
        self.assertEqual(show("E001/R2", rev=3)["markdown"], "准备训练")
        self.assertEqual(find("去重数据训练")[0]["state"], "完成")
        self.assertEqual(find("8.2%")[0]["match"]["field"], "markdown")
        self.send("asset", kind="模型", location="lab:/model", origin="E001/R2", markdown="# 模型")
        self.send("edit", target="A001", rev=1, changes=dict(markdown="# 新模型\n\n可复用"))
        self.assertEqual(show("A001")["sections"][0]["origin"], "E001/R2")
        doc = "# 研究小结\n\n见 @E001/R2 和 @A001，未知 @A999\n\n```txt\n@E001/R1\n```\n`@E001/R1`"
        self.send("edit", target="E001", rev=5, changes=dict(markdown=doc))
        self.assertEqual(show("E001")["markdown"], doc)
        self.assertEqual(show("E001")["title"], "研究小结")
        self.assertFalse(show("E001/R1")["relations"]["incoming"])
        for title in ("增强", "损失"):
            self.send("experiment", project=self.project, markdown=f"# {title}\n\n复用 @E001/R2")
        self.assertEqual(find("复用 @")[0]["run_count"], 0)
        self.assertEqual(len(find("8.2%")), 1)
        self.assertEqual({e["ref"] for e in show("E001/R2")["relations"]["incoming"]},
                         {"E001", "E002", "E003", "A001"})
        self.send("edit", target="E003", rev=1, changes=dict(markdown="取消比较"))
        self.send("delete", target="E001", rev=6)
        self.assertTrue(show("E002")["relations"]["outgoing"][0]["deleted"])
        self.send("restore", target="E001", rev=7)
        self.assertEqual(len(show("E001/R2")["relations"]["incoming"]), 3)
        self.assertEqual(show("E001")["markdown"], doc)
        for bad in ("   ", "\x00", None, 5):
            self.reject("INVALID_FIELD", op="edit", target="E001", rev=8, changes=dict(markdown=bad))
        self.reject("INVALID_FIELD", op="experiment", project=self.project, title="混用", markdown="# 标题")
        self.reject("INVALID_FIELD", op="handoff", target="E001", rev=8, handoff="覆盖")

    def test_markdown_legacy(self):
        self.open_project()
        self.send("experiment", project=self.project, title="旧", purpose="旧发现", handoff="旧进展", body="旧原话")
        self.send("run", target="E001", rev=1, title="观察", result="旧结果")
        def show(**opts):
            return self.harness.tool_ok("show", dict(id="E001", **opts))[0]
        old = show()["markdown"]
        for word in ["旧发现", "旧进展", "旧原话"]:
            self.assertEqual(old.count(word), 1)
        self.send("edit", target="E001", rev=2, changes=dict(markdown="# 新文档"))
        self.send("edit", target="E001/R1", rev=3, changes=dict(markdown="一行"))
        self.assertEqual(show(rev=2)["markdown"], old)
        self.assertEqual(show()["markdown"], "# 新文档")
        self.assertEqual(self.harness.tool_ok("list", dict(query="旧"))[0]["total"], 0)
        self.reject("INVALID_FIELD", op="update", target="E001/R1", rev=4, result="不能覆盖")

    def test_official_skill(self):
        import io
        import zipfile
        shutil.copytree(self.old_root / "skills/research-box", self.root / "skills/research-box")
        with zipfile.ZipFile(io.BytesIO(service.skill_archive())) as archive:
            self.assertEqual(len(archive.namelist()), 4)
            skill = archive.read("research-box/SKILL.md").decode()
            self.assertIn("name: research-box", skill)
            for name in ("experiment", "run", "asset"):
                relative = f"templates/{name}.md"
                self.assertIn(relative, skill)
                self.assertTrue(archive.read("research-box/" + relative).startswith(b"# "))
        self.assertIn("/connect/skill.zip", self.harness.request("GET", "/connect")[2])
        status, headers, _ = self.harness.request("GET", "/connect/skill.zip")
        self.assertEqual(status, 200)
        self.assertIn(f"v{rb.VERSION}.zip", dict(headers)["Content-Disposition"])
        self.open_project()
        self.send("experiment", project=self.project, markdown="# 示例研究")
        example = self.harness.tool_ok("describe", {})[0]["examples"]["run"]
        self.assertEqual(self.harness.tool_ok("submit", example)[0]["id"], "E001/R1")

    def test_skill_copy_upgrade(self):
        import install_skill
        shutil.copytree(self.old_root / "skills/research-box", self.root / "skills/research-box")
        source = self.root / "skills/research-box/SKILL.md"
        destination = self.workspace / "research-box"
        install_skill.install(self.workspace, copy=True)
        source.write_text("next", encoding="utf-8")
        install_skill.install(self.workspace, copy=True)
        self.assertEqual((destination / "SKILL.md").read_text(), "next")
        modified = destination / "templates/run.md"
        modified.write_text("mine", encoding="utf-8")
        source.write_text("another", encoding="utf-8")
        with self.assertRaises(ValueError):
            install_skill.install(self.workspace, copy=True)
        self.assertEqual(modified.read_text(), "mine")
        self.assertEqual((destination / "SKILL.md").read_text(), "next")

    def test_skill_link_follows_workspace(self):
        import install_skill
        source = self.root / "skills/research-box"
        shutil.copytree(self.old_root / "skills/research-box", source)
        install_skill.install(self.workspace)
        (source / "SKILL.md").write_text("updated", encoding="utf-8")
        install_skill.install(self.workspace)
        self.assertEqual((self.workspace / "research-box/SKILL.md").read_text(), "updated")

    def fixture_image(self, path, color, fmt="PNG"):
        from PIL import Image
        Image.new("RGB", (36, 18), color).save(path, format=fmt)
        return path.read_bytes()

    def test_report_handoff(self):
        self.open_project()
        source = self.workspace / "original"
        (source / "figs").mkdir(parents=True)
        name = "figs/loss.png"
        red = self.fixture_image(source / name, "red")
        blue = self.fixture_image(source / "figs/b.webp", "blue", "WEBP")
        self.fixture_image(source / "unused.png", "green")
        text = ("# 对照\r\n\r\n第八轮回升。\r\n\r\n![损失](figs/loss.png)\r\n\r\n![错误][b]\r\n"
                "\r\n[b]: figs/b.webp\r\n\r\n![再次](figs/loss.png)\r\n\r\n"
                "[表格](results.csv) \x60![不读](bad.png)\x60\r\n\r\n~~~\r\n![不读](missing.png)\r\n~~~\r\n"
                '<img src="other.png">')
        draft = source / "report.md"
        draft.write_bytes(text.encode())
        run = "E001/R1"
        self.send("experiment", project=self.project, markdown="# 问题")
        self.send("run", target="E001", rev=1, markdown="# 运行\n\n![对照](figs/loss.png)",
                  images={name: str(source / "figs/b.webp")}, state="进行中")
        self.send("attach", target=run, rev=2, type="image", name="只登记", location="example.png")
        self.send("report", target=run, rev=3, title="外部", location="lab:/report")
        req = dict(op="report", request_id="import", target=run, rev=4, title="对照", location=str(draft), save=True)
        receipt = self.harness.tool_ok("submit", req)[0]
        self.assertEqual((receipt["item"], receipt["rev"], receipt["saved_images"]), (3, 5, 2))
        self.assertEqual(draft.read_bytes(), text.encode())
        self.assertEqual(len(list((rb.data_dir() / "images").iterdir())), 2)
        self.harness.close()
        self.thread.join(timeout=3)
        shutil.rmtree(source)
        self.start_server()
        h = self.harness
        self.assertEqual(h.tool_ok("submit", req)[0], receipt)
        directory = h.tool_ok("show", dict(id=run))[0]
        self.assertEqual([(a["item"], a["saved"]) for a in directory["attachments"]], [(1, False), (2, False), (3, True)])
        self.assertNotIn("第八轮", rb.dump(directory))
        self.assertNotIn("digest", rb.dump(directory))
        self.assertFalse(h.tool_ok("show", dict(id=run, item=2))[0]["saved"])
        query = dict(id=run, item=3, rev=5)
        doc = h.tool_ok("show", query)[0]
        self.assertEqual(doc["markdown"], text)
        self.assertEqual([i["path"] for i in doc["images"]], [name, "figs/b.webp"])
        self.assertEqual(doc["images"][0]["alt"], "损失")
        self.assertTrue(all(i["available"] for i in doc["images"]))

        def fetch(**args):
            result = h.rpc("tools/call", dict(name="show", arguments=dict(id=run, image=name, **args)))["result"]
            self.assertEqual([b["type"] for b in result["content"]], ["text", "image"])
            self.assertNotIn("data", result["structuredContent"])
            return base64.b64decode(result["content"][1]["data"], validate=True)

        self.assertEqual(fetch(rev=5), blue)
        self.assertEqual(fetch(item=3, rev=5), red)
        for file in ("service.py", "rb.py", "report_files.py", "catalogue.py", "relations.py", "admission.py"):
            shutil.copy2(self.old_root / file, self.root / file)
        call = dict(jsonrpc="2.0", method="tools/call", id=1, params=dict(name="show", arguments=dict(query, image=name)))
        proc = subprocess.run([sys.executable, "-B", str(self.root / "service.py"), "--stdio"],
                              input=rb.dump(call) + "\n", cwd=self.workspace, encoding="utf-8", timeout=10,
                              capture_output=True, check=True)
        block = json.loads(proc.stdout)["result"]["content"][1]
        self.assertEqual(block, dict(type="image", mimeType="image/png", data=base64.b64encode(red).decode()))
        changed = text.replace("第八轮", "第九轮")
        self.send("report", target=run, item=3, rev=5, markdown=changed)
        replacement = self.workspace / "new.jpg"
        yellow = self.fixture_image(replacement, "yellow", "JPEG")
        self.send("report", target=run, item=3, rev=6, images={name: str(replacement)})
        for rev, expected in ((5, red), (6, red), (7, yellow)):
            self.assertEqual(fetch(item=3, rev=rev), expected)
            self.assertEqual(h.tool_ok("show", dict(query, rev=rev))[0]["markdown"], text if rev == 5 else changed)
        self.send("report", target=run, item=3, rev=7, markdown=changed + "\n\n![新](new.jpg)",
                  images={"new.jpg": str(replacement)})
        self.send("report", target=run, item=3, rev=8, markdown="只保留 ![新](new.jpg)")
        self.assertTrue(h.tool_call("show", dict(query, rev=9, image=name))[1])
        self.assertEqual(fetch(item=3, rev=8), yellow)
        self.send("report", target=run, rev=9, title="另一篇", markdown="![图](figs/loss.png)",
                  images={name: str(replacement)})
        self.assertEqual(fetch(item=4, rev=10), yellow)
        self.assertEqual(fetch(rev=10), blue)
        self.send("update", target=run, rev=10, images={name: str(replacement)})
        self.assertEqual(fetch(rev=11), yellow)
        self.send("report", target=run, item=2, rev=11, markdown="已补存")
        self.assertFalse(h.tool_ok("show", dict(id=run, item=2, rev=11))[0]["saved"])
        self.assertTrue(h.tool_ok("show", dict(id=run, item=2))[0]["saved"])
        self.assertNotIn(base64.b64encode(red).decode(), rb.read(rb.data_dir() / rb.LOG))
        self.assertNotIn(base64.b64encode(red).decode(), rb.read(rb.data_dir() / "index.html"))
        self.assertEqual(len(h.tool_ok("show", dict(id=run))[0]["attachments"]), 4)

    def test_report_reimport_and_limits(self):
        self.open_project()
        self.send("experiment", project=self.project, markdown="# 本机导入")
        folder = self.workspace / "import"
        folder.mkdir()
        image = folder / "curve.png"
        draft = folder / "draft.md"
        draft.write_text("![图](curve.png)", encoding="utf-8")
        self.fixture_image(image, "green")
        req = dict(target="E001", location=str(draft), save=True)
        with patch.dict(os.environ, RESEARCH_BOX_IMPORT_DIR=str(self.root)):
            self.reject("FORBIDDEN", op="report", title="样例", rev=1, **req)
        with patch.dict(os.environ, RESEARCH_BOX_IMPORT_DIR=str(folder)):
            self.send("report", rev=1, title="样例", **req)
        self.fixture_image(image, "red")
        self.send("report", rev=2, item=1, summary="修正摘要", target="E001")
        self.send("report", rev=3, item=1, **req)
        h = self.harness
        def get(rev):
            return h.rpc("tools/call", dict(name="show", arguments=dict(
                id="E001", item=1, rev=rev, image="curve.png")))["result"]["content"][1]["data"]
        self.assertEqual(get(2), get(3))
        self.assertNotEqual(get(2), get(4))
        self.assertEqual(h.tool_ok("show", dict(id="E001", item=1))[0]["summary"], "修正摘要")
        with patch("report_files.IMAGE_LIMIT", 10):
            self.reject("INVALID_FIELD", op="report", rev=4, item=1, **req)
        draft.write_text("![越界](../curve.png)", encoding="utf-8")
        self.reject("INVALID_FIELD", op="report", rev=4, item=1, **req)
        self.assertTrue(h.tool_call("show", dict(id="E001", item=1, image="curve.png"))[1])
        self.assertTrue(h.tool_call("show", dict(id="E001", item=1, rev=4, image=str(image)))[1])
        self.assertEqual(h.tool_ok("show", dict(id="E001"))[0]["rev"], 4)

    def test_disclosure_images(self):
        self.open_project()
        source = self.workspace / "chart.png"
        self.fixture_image(source, "blue")
        body = ("# 折叠内容\n\n<details><summary>结果</summary>![曲线](chart.png)</details>\n\n"
                "<details open>\n<summary>代码</summary>\n~~~\n![示例](missing.png)\n~~~\n</details>\n\n"
                "<pre>\n<details><summary>示例</summary>![示例](other.png)</details>\n</pre>")
        self.send("experiment", project=self.project, markdown=body, images={"chart.png": str(source)})
        source.unlink()
        self.send("edit", target="E001", rev=1, changes=dict(markdown=body.replace("结果", "对照结果")))
        doc = self.harness.tool_ok("show", dict(id="E001"))[0]
        self.assertEqual(doc["markdown"], body.replace("结果", "对照结果"))
        self.assertEqual([item["path"] for item in doc["images"]], ["chart.png"])

    def test_document_images_rejections(self):
        self.open_project()
        image = self.workspace / "valid.png"
        self.fixture_image(image, "red")
        bad = self.workspace / "bad.png"
        bad.write_bytes(b"not a PNG")
        self.send("experiment", project=self.project, markdown="# 初版")
        entry = dict(op="report", target="E001", rev=1, title="导入")
        for name in ["../a.png", "a/%2e%2e/b.png", "https://example.invalid/a", image.as_uri(),
                     "data:image/png;base64,xx", "a.png"]:
            self.reject("INVALID_FIELD", **entry, markdown="![图](" + name + ")")
        for path in (bad, "relative.png", self.workspace / "missing.png"):
            self.reject("INVALID_FIELD", **entry, markdown="![图](a.png)", images={"a.png": str(path)})
        self.reject("INVALID_FIELD", **entry, markdown="只写文字", images={"unused.png": str(image)})
        self.reject("INVALID_FIELD", **entry, markdown="正文", location=str(image))
        with patch("report_files.local_file", side_effect=AssertionError("too early")):
            self.reject("INVALID_FIELD", **entry, item=42, location="none.md", save=True)
            self.reject("REV_CONFLICT", **dict(entry, rev=2), location="none.md", save=True)
        self.assertFalse((rb.data_dir() / "images").exists())
        self.send("edit", target="E001", rev=1, changes=dict(markdown="# 初版\n![图](a.png)", images={"a.png": str(image)}))
        self.send("asset", kind="环境", markdown="# 环境\n![图](a.png)", images={"a.png": str(image)})
        self.send("edit", target="A001", rev=1, changes=dict(markdown="# 环境\n![改图注](a.png)"))
        self.assertEqual(self.harness.tool_ok("show", dict(id="A001"))[0]["images"][0]["alt"], "改图注")
        next((rb.data_dir() / "images").iterdir()).unlink()
        self.assertFalse(self.harness.tool_ok("show", dict(id="E001"))[0]["images"][0]["available"])
        self.assertTrue(self.harness.tool_call("show", dict(id="E001", rev=2, image="a.png"))[1])

    def test_asset_copies(self):
        self.open_project()
        h = self.harness
        main = "https://example.invalid/team/train.git"
        cache = "train-02:/data/part A, B; v:3"
        other = cache.replace("02", "01")
        places = [dict(location=main, name="团队 Git"), dict(location=cache, name="训练缓存",
                  description="抽取并重采样，尚未回传"), other]
        req = dict(op="asset", request_id="copies", kind="代码", markdown="# 训练代码", version="v1", locations=places)
        receipt = h.tool_ok("submit", req)[0]
        self.assertEqual(receipt["id"], "A001")
        self.assertEqual(h.tool_ok("submit", req)[0], receipt)

        def read_places(**args):
            return h.tool_ok("show", dict(id="A001", **args))[0]["sections"][0]["locations"]

        original = read_places()
        self.assertEqual([p["location"] for p in original], [main, cache, other])
        for query in ("train-02", "part A", "训练缓存", "尚未回传"):
            self.assertEqual(h.tool_ok("list", dict(query=query))[0]["total"], 1)
        md = rb.projection(rb.load()[0].records["A001"])
        self.assertIn("主位置", md)
        self.assertIn("抽取并重采样", md)
        self.send("experiment", project=self.project, markdown="# 复查")
        self.send("run", target="E001", rev=1, markdown="# 抽样", inputs=[dict(role="代码", ref="A001", detail=cache)])
        extra = "worker:/scratch"
        self.send("location", target="A001", rev=1, location=extra, name="工作区")
        self.assertEqual(read_places()[-1]["history"][0]["status"], "未核验")
        self.send("location", target="A001", rev=2, location=extra, status="暂不可达", basis="示例超时")
        self.send("location", target="A001", rev=3, location=extra, name="训练机")
        self.reject("DUPLICATE", op="location", target="A001", rev=4, location=extra)
        self.reject("INVALID_FIELD", op="location", target="A001", rev=4, location=extra, basis="缺状态")
        self.reject("INVALID_FIELD", op="location", target="A001", rev=4, location=extra, status="已核验")
        self.reject("REV_CONFLICT", op="edit", target="A001", rev=3, changes=dict(locations=[main]))
        self.send("edit", target="A001", rev=4, changes=dict(locations=[extra, main, cache, other]))
        current = read_places()
        self.assertEqual(current[1:], original)
        self.assertEqual(current[0]["name"], "训练机")
        self.assertEqual([v["status"] for v in current[0]["history"]], ["未核验", "暂不可达"])
        self.assertEqual(read_places(rev=1), original)
        self.assertEqual(h.tool_ok("show", dict(id="E001/R1"))[0]["inputs"][0]["detail"], cache)
        self.send("edit", target="A001", rev=5, changes=dict(locations=[
            dict(location=extra, name=None), main, dict(location=cache, description=None)]))
        self.assertNotIn("name", read_places()[0])
        self.assertNotIn("description", read_places()[2])
        self.assertFalse(h.tool_ok("list", dict(query="尚未回传"))[0]["total"])
        self.send("edit", target="A001", rev=6, changes=dict(location="new:/copy"))
        self.assertEqual(read_places()[0]["history"][-1]["status"], "未核验")
        self.assertEqual(read_places()[1], original[0])
        self.reject("DUPLICATE", op="asset", kind="代码", title="重复", version="v1", locations=["else", main])

    def test_location_validation_is_atomic(self):
        self.open_project()
        h = self.harness
        asset = dict(op="asset", title="样例", kind="数据")
        self.reject("INVALID_FIELD", **asset, location="a", locations=["a"])
        self.reject("INVALID_FIELD", **asset, locations=[])
        self.reject("INVALID_FIELD", **asset, locations="a")
        self.reject("DUPLICATE", **asset, locations=["a", dict(location="a")])
        for bad, key in [("a\nb", "location"), (None, "location"), ({}, "location"),
                         (dict(location="b", history=[]), "history"), (dict(location="b", primary=True), "primary"),
                         (dict(location="b", name=None), "name"), (dict(location="b", description="x"*501), "description"),
                         ("https://example.invalid/?sig=example", "location"),
                         (dict(location="b", description="https://example.invalid/?sig=example"), "description")]:
            error, failed, _ = h.tool_call("submit", dict(asset, request_id="invalid", locations=["a", bad]))
            self.assertTrue(failed)
            self.assertEqual(error["error"]["field"], "locations[1]." + key)
        mixed = "lab-a:/data, lab-b:/data"
        self.assertEqual(self.send(**asset, location=mixed)["id"], "A001")
        self.assertEqual(h.tool_ok("show", dict(id="A001"))[0]["sections"][0]["locations"][0]["location"], mixed)

    def test_project_boundaries(self):
        self.open_project()
        h = self.harness
        first = dict(op="asset", request_id="one", title="同名", kind="数据", location="lab:/set", version="1")
        original = h.tool_ok("submit", first)[0]
        h.owner("project", project="项目乙")
        self.assertEqual(h.tool_ok("submit", first)[0], original)
        self.reject("INVALID_FIELD", op="asset", title="未选项目", kind="环境")
        self.reject("PROJECT_CLOSED", op="asset", project="不存在", title="测试", kind="环境")
        self.send("asset", project="项目乙", title="同名", kind="数据", location="lab:/set", version="1")
        self.reject("DUPLICATE", op="asset", project="项目乙", title="重名", kind="数据", location="lab:/set", version="1")
        for i, project in enumerate((self.project, "项目乙"), 1):
            asset, exp = f"A{i:03d}", f"E{i:03d}"
            self.send("experiment", title="同名实验", project=project)
            self.send("run", target=exp, rev=1, markdown="# 运行 @" + asset, inputs=[dict(role="数据", ref=asset)])
            self.assertEqual(h.tool_ok("show", dict(id=asset, project=project))[0]["project"], project)
            for kind, key in (("E", exp), ("A", asset), ("R", exp + "/R1")):
                hits = h.tool_ok("list", dict(project=project, kind=kind))[0]["records"]
                self.assertEqual([r["id"] for r in hits], [key])
            self.assertEqual(h.tool_ok("list", dict(project=project, query="同名"))[0]["total"], 2)
            self.assertEqual(h.tool_ok("list", dict(parent=exp))[0]["total"], 1)
        self.assertTrue(h.tool_call("show", dict(id="A002", project=self.project))[1])
        self.reject("INVALID_FIELD", op="edit", target="E001", rev=2, changes=dict(markdown="# @A002"))
        self.reject("INVALID_FIELD", op="run", target="E001", rev=2, title="测试",
                    inputs=[dict(role="上次运行", ref="E002/R1")])
        self.reject("INVALID_FIELD", op="asset", project="项目乙", title="外来", kind="模型",
                    location="x", origin="E001/R1")
        self.reject("INVALID_FIELD", op="report", title="材料", target="E001", rev=2, markdown="见 @E002")
        self.reject("FORBIDDEN", op="edit", target="A002", rev=1, changes=dict(project=self.project))
        self.send("delete", target="E001", rev=2)
        self.assertFalse(h.tool_ok("list", dict(project="项目乙", deleted=True))[0]["total"])
        self.assertEqual(h.tool_ok("list", dict(project=self.project, deleted=True))[0]["total"], 1)

    def test_pre_scope_assets(self):
        # Replay unscoped ledger events, including one asset used by both projects.
        ledger = rb.data_dir() / rb.LOG
        old = rb.Box()
        old.scoped = False
        lines, previous = [], ""
        for i, req in enumerate([
            dict(op="project", project="甲"), dict(op="project", project="乙"),
            dict(op="asset", kind="环境", title="独用"), dict(op="asset", kind="环境", title="共用"),
            dict(op="asset", kind="环境", title="未使用"),
            dict(op="experiment", project="甲", markdown="# 甲\n@A001 @A002"),
            dict(op="experiment", project="乙", markdown="# 乙\n@A002"),
        ], 1):
            req["request_id"] = "old-" + str(i)
            channel = "owner" if req["op"] == "project" else "submit"
            at = "2026-01-01T00:00:00+00:00"
            receipt = dict(old.apply_current(channel, req, at), ok=True, request_id=req["request_id"])
            event = dict(v=2, seq=i, channel=channel, at=at, request=req, receipt=receipt)
            previous = event["checksum"] = rb.checksum(previous, event)
            lines.append(rb.dump(event))
        rb.atomic(ledger, "\n".join(lines) + "\n")
        h = self.harness
        h.browser_login()
        def assets(project):
            return [r["id"] for r in h.tool_ok("list", dict(kind="A", project=project))[0]["records"]]
        self.assertEqual(assets("甲"), ["A001"])
        self.assertEqual(assets("乙"), [])
        self.assertCountEqual(assets(""), ["A002", "A003"])
        self.assertEqual(h.tool_ok("show", dict(id="A002"))[0]["relations"]["incoming"], [])
        headers = {"Origin": f"http://127.0.0.1:{h.port}", "Cookie": h.cookie}
        req = dict(op="edit", request_id="assign", target="A002", rev=1, changes=dict(project="乙"))
        self.assertEqual(h.json_request("POST", "/api/submit", req, headers)[0], 200)
        self.assertEqual(assets("乙"), ["A002"])
        self.assertEqual(assets(""), ["A003"])
        self.assertEqual(h.tool_ok("show", dict(id="A002"))[0]["relations"]["incoming"][0]["ref"], "E002")
        self.assertEqual(h.json_request("POST", "/api/submit", dict(req, request_id="move", rev=2), headers)[0], 400)

    def test_environment_assets(self):
        self.open_project()
        h = self.harness
        self.send("asset", kind="环境", markdown="# 共享训练池")
        self.reject("INVALID_FIELD", op="asset", kind="模型", markdown="# 模型")
        self.reject("INVALID_FIELD", op="asset", kind="环境", title="含签名", location="https://example.invalid/?sig=example")
        self.send("location", target="A001", rev=1, location="west", status="未核验")
        self.send("location", target="A001", rev=2, location="west", status="已核验", basis="示例")
        self.send("edit", target="A001", rev=3, changes=dict(locations=["east", "west"]))
        self.send("edit", target="A001", rev=4, changes=dict(location="south"))
        self.send("edit", target="A001", rev=5, changes=dict(locations=[]))
        old = h.tool_ok("show", dict(id="A001", rev=5))[0]["sections"][0]["locations"]
        self.assertEqual(old[0]["location"], "south")
        self.assertEqual(old[1]["history"][-1]["status"], "已核验")
        self.assertFalse(h.tool_ok("list", dict(query="west"))[0]["total"])
        self.reject("INVALID_FIELD", op="edit", target="A001", rev=6, changes={"kind": "数据"})
        h.owner("attach_skill", target="A001", rev=6, name="查询", location="https://example.invalid/example.git")
        self.send("edit", target="A001", rev=7, changes=dict(markdown="# 新名称"))
        h.owner("project", project="其他")
        for i, project in enumerate((self.project, "其他"), 1):
            self.send("experiment", project=project, markdown="# 问题" + (" @A001" if i == 1 else ""))
            if i == 2:
                self.reject("INVALID_FIELD", op="run", target="E002", rev=1, markdown="# 运行",
                            inputs=[dict(role="环境", ref="A001")])
                self.send("asset", project=project, title="新名称", kind="环境")
            self.send("run", target=f"E{i:03d}", rev=1, markdown="# 运行", inputs=[dict(role="环境", ref=f"A{i:03d}")])
        edges = h.tool_ok("show", dict(id="A001"))[0]["relations"]["incoming"]
        self.assertCountEqual([e["kind"] for e in edges], ["mention", "input"])

    def test_environment_confirmation(self):
        self.open_project()
        h = self.harness
        self.send("asset", kind="环境", markdown="# 训练池")
        self.send("asset", kind="数据", location="lab:/data", title="其他")
        self.send("attach", target="A001", rev=1, name="只读检查", type="script", location="lab:/example")
        self.send("experiment", project=self.project, title="实验")
        self.send("run", target="E001", rev=1, title="训练", state="进行中", inputs=[dict(role="环境", ref="A001")])
        req = dict(op="check_environment", target="A001", rev=2)
        headers = {"Origin": f"http://127.0.0.1:{h.port}", "Cookie": h.cookie}

        def call(op, body):
            return h.json_request("POST", "/api/owner/" + op, body, headers)[2]

        def preview():
            return call("preview", req)

        def confirm(ticket):
            return call("confirm", {"token": ticket["token"]})

        self.assertFalse(preview()["ok"])
        self.assertFalse(h.json_request("POST", "/api/owner/preview", req)[2]["ok"])
        self.reject("INVALID_FIELD", **req)
        config = rb.data_dir() / "environment-checks.local.json"
        count = self.workspace / "counter"
        script = self.workspace / "probe.py"
        script.write_text("from pathlib import Path\nimport sys\n"
                          "with Path(sys.argv[1]).open('a') as f: f.write('1')\n"
                          "sys.stdout.buffer.write('任务 0 条 <b>仅本人</b>'.encode())\n", encoding="utf-8")
        binding = dict(scope="虚构工作区，仅本人", argv=[sys.executable, str(script), str(count)])
        def bind(**fields):
            config.write_text(rb.dump({"A001": dict(binding, **fields)}), encoding="utf-8")

        for argv in ([], ["python"], ["/" * 2 + "example.invalid/share/tool"], [sys.executable, "--token=secret"]):
            bind(argv=argv)
            self.assertFalse(preview()["ok"])
        bind()
        cancelled = preview()
        self.assertNotIn("probe.py", str(cancelled))
        self.assertFalse(call("preview", dict(req, argv=["x"]))["ok"])
        self.assertFalse(call("preview", dict(req, target="A002", rev=1))["ok"])
        bind(scope="其他")
        self.assertFalse(confirm(cancelled)["ok"])
        bind()
        stale = preview()
        self.send("edit", target="A001", rev=2, changes=dict(markdown="# 新训练池"))
        self.assertFalse(confirm(stale)["ok"])
        req["rev"] = 3
        sources = [p for p in rb.data_dir().rglob("*") if p.is_file() and p != config]
        before = {p: p.read_bytes() for p in sources}
        for page in ("/", "/api/data", "/api/markdown?id=A001&rev=2"):
            self.assertNotIn("probe.py", h.request("GET", page)[2])
        self.assertNotIn("虚构工作区", str(h.tool_ok("show", dict(id="A001"))))
        self.assertNotIn("probe.py", rb.reader(rb.load()[0]))
        ticket = preview()
        self.assertFalse(count.exists())
        result = confirm(ticket)
        self.assertEqual(result["text"], "任务 0 条 <b>仅本人</b>")
        self.assertTrue(result["checked_at"])
        self.assertFalse(confirm(ticket)["ok"])
        self.assertEqual(count.read_text(), "1")
        self.assertTrue(confirm(preview())["ok"])
        self.assertEqual(count.read_text(), "11")
        self.assertNotIn("仅本人</b>", h.request("GET", "/api/data")[2])
        for code in ("pass", "raise Exception('private')", "print('a'*65537)",
                     "import time; time.sleep(5)", "import sys;sys.stdout.buffer.write(bytes([255]))"):
            bind(argv=[sys.executable, "-c", code])
            with patch.object(service, "CHECK_TIMEOUT", 0.6):
                failed = confirm(preview())
            self.assertFalse(failed["ok"])
            self.assertNotIn("private", str(failed))
            if "sleep" in code:
                self.assertIn("超时", str(failed))
        for text in ("项目池剩余 34 GPU 小时", "个人预算剩余 27 元", "磁盘剩余 18 GB", "缓存采样于 10:00"):
            bind(argv=[sys.executable, "-X", "utf8", "-c", f"print({text!r})"])
            self.assertEqual(confirm(preview())["text"], text)
        self.assertEqual(before, {p: p.read_bytes() for p in sources})
        self.assertEqual(h.tool_ok("show", dict(id="A001"))[0]["rev"], 3)
        self.assertIn("进行中", h.tool_ok("show", dict(id="E001/R1"))[0]["body"])

    def test_check_busy(self):
        self.open_project()
        self.send("asset", kind="环境", title="共享池")
        app = service.App()
        req = dict(op="check_environment", target="A001", rev=1)
        rb.atomic(rb.data_dir() / "environment-checks.local.json",
                  rb.dump(dict(A001=dict(scope="本机模拟", argv=[sys.executable]))))
        first, second = (app.preview(req)["token"] for _ in range(2))
        started, release = threading.Event(), threading.Event()
        def held(argv):
            started.set()
            release.wait(5)
            return "done"
        with patch.object(service, "run_check", side_effect=held) as execute:
            worker = threading.Thread(target=app.confirm, args=(first,))
            worker.start()
            try:
                self.assertTrue(started.wait(3))
                with self.assertRaises(rb.Rejected):
                    app.confirm(second)
                self.assertEqual(app.tool("show", dict(id="A001"))["rev"], 1)
                app.preview(req)
            finally:
                release.set()
                worker.join(5)
            execute.assert_called_once()

    def test_asset_skills_owner_only_and_historical_selection(self):
        h = self.harness
        self.open_project()
        h.tool_ok("submit", dict(op="asset", request_id="gpu", kind="环境", title="计算平台",
                                 purpose="训练", version="1", location="lab:/gpu"))
        self.assertEqual(h.tool_ok("show", dict(id="A001"))[0]["attachments"], [])
        repo = "https://git.example.invalid/lab/skills.git"
        skill = dict(target="A001", name="批量训练", location=repo, path="gpu/batch")
        app = service.App()
        for location in ("https://", "https://user:pass@example.invalid/r", "ftp://example.invalid/x",
                         "https://example.invalid/r?token=example"):
            with self.assertRaises(rb.Rejected):
                app.preview(dict(skill, op="attach_skill", rev=1, location=location))
        for request in [dict(op="attach", type="skill"), dict(op="attach_skill")]:
            error, failed, _ = h.tool_call("submit", dict(skill, **request, request_id="denied", rev=1))
            self.assertTrue(failed)
            self.assertEqual(error["error"]["code"], "FORBIDDEN")
        h.owner("attach_skill", **skill, rev=1, description="长任务")
        h.owner("attach_skill", **dict(skill, name="交互", path="gpu/interactive"), rev=2)
        items = h.tool_ok("show", dict(id="A001"))[0]["attachments"]
        self.assertEqual([a["path"] for a in items], ["gpu/batch", "gpu/interactive"])
        self.assertEqual(items[0]["description"], "长任务")
        with self.assertRaisesRegex(rb.Rejected, "已登记"):
            app.preview(dict(skill, op="attach_skill", rev=3, path=r"gpu\.\batch"))
        h.tool_ok("submit", dict(op="experiment", request_id="exp", project=self.project,
                                 title="训练", purpose="核对", handoff="待执行"))
        detail = repo + " gpu/batch commit 123abcd"
        with self.assertRaises(rb.Rejected):
            app.preview(dict(skill, op="attach_skill", target="E001", rev=1))
        h.tool_ok("submit", dict(op="run", request_id="run", target="E001", rev=1, title="第一轮",
                                 inputs=[dict(role="环境", ref="A001", detail=detail)], method="批量",
                                 state="完成", result="已复核", handoff="结束"))
        h.owner("update_skill", **dict(skill, location=str(self.workspace / "skills"), path="gpu/new"), rev=3, item=1)
        h.owner("withdraw_skill", target="A001", rev=4, item=1)
        self.assertEqual(h.tool_ok("show", dict(id="A001", rev=3))[0]["attachments"], items)
        self.assertEqual(h.tool_ok("show", dict(id="A001"))[0]["attachments"], items[1:])
        self.assertEqual(h.tool_ok("show", dict(id="E001/R1"))[0]["inputs"][0]["detail"], detail)
        doc = dict(op="attach", request_id="manual", target="A001", rev=5, name="手册",
                   type="document", location=repo)
        h.tool_ok("submit", doc)
        with self.assertRaises(rb.Rejected):
            app.preview(dict(op="withdraw_skill", target="A001", rev=6, item=2))
        h.owner("attach_skill", target="A001", rev=6, name="根目录", location=repo)
        self.assertNotIn("path", h.tool_ok("show", dict(id="A001"))[0]["attachments"][-1])

    def test_attachment_validation_and_report_projection(self):
        h = self.harness
        self.open_project()
        h.tool_ok("submit", dict(op="experiment", request_id="exp", project=self.project,
                                 title="消融", purpose="复核", handoff="待执行"))
        req = dict(op="attach", request_id="curve", target="E001", rev=1, name="曲线",
                   type="image", location="lab:/loss.png")
        for change in [dict(path=p) for p in ("/" + "root", "C:" + r"\root", r"gpu\..\secret", "../x", "C:x")] + [
                dict(type="unknown"), dict(location="https://u:p@example.invalid/x"),
                dict(location="https://example.invalid/x?X-Amz-Signature=example")]:
            error, failed, _ = h.tool_call("submit", dict(req, **change))
            self.assertTrue(failed)
            self.assertEqual(error["error"]["code"], "INVALID_FIELD")
        first = h.tool_ok("submit", req)[0]
        self.assertEqual(h.tool_ok("submit", req)[0], first)
        duplicate, failed, _ = h.tool_call("submit", dict(req, request_id="dup", name="图", rev=2))
        self.assertTrue(failed)
        self.assertEqual(duplicate["error"]["code"], "DUPLICATE")
        report = dict(op="report", request_id="rep", target="E001", rev=2, title="对照",
                      summary="覆盖相同", location="lab:/report.html")
        receipt = h.tool_ok("submit", report)[0]
        self.assertEqual(receipt["item"], 2)
        shown = h.tool_ok("show", dict(id="E001"))[0]
        self.assertEqual(shown["attachments"][receipt["item"] - 1],
                         dict(type="report", name="对照", description="覆盖相同", location=report["location"],
                              title="对照", item=2, saved=False))
        self.assertEqual(len(shown["attachments"]), 2)
        self.assertEqual(json.dumps(shown).count("lab:/report.html"), 1)
        dup = dict(req, request_id="dual", type="report", rev=3, location=report["location"])
        self.assertEqual(h.tool_call("submit", dup)[0]["error"]["code"], "DUPLICATE")
        h.tool_ok("submit", dict(op="run", request_id="run", target="E001", rev=3, title="训练",
                                 inputs=[], method="对照", state="完成", result="已复核", handoff="结束"))
        h.tool_ok("submit", dict(req, request_id="run-image", target="E001/R1", rev=4,
                                 description="</script><img src=x>"))
        self.assertEqual(h.tool_ok("show", dict(id="E001/R1"))[0]["attachments"][0]["name"], "曲线")
        self.assertNotIn("</script><img src=x>", h.request("GET", "/")[2])

    def test_legacy_model_suggestions_stay_in_history_with_review_disabled(self):
        request = {"op": "suggest", "request_id": "legacy-review", "actor": "内置助手",
                   "problem": "报告入口难找", "example": "已有巡检条目", "proposal": "核对记录"}
        event = {"v": 2, "seq": 1, "at": "2026-12-23T12:00:00+08:00", "channel": "suggest",
                 "source": "autocheck", "finding": {"signature": "fixture"}, "request": request,
                 "receipt": {"ok": True, "request_id": "legacy-review", "id": "S001", "rev": 1,
                             "decision": "待审"}}
        event["checksum"] = rb.checksum("", event)
        ledger = self.root / "data" / rb.LOG
        ledger.write_text(rb.dump(event) + "\n", encoding="utf-8")
        previous = ledger.read_bytes()
        h = self.harness
        _, page = h.browser_login()
        self.assertIn("工具改进建议", page)
        self.assertNotIn("autocheck-tools", page)
        self.assertEqual(h.request("GET", "/api/autocheck")[0], 404)
        owner_headers = {"Origin": f"http://127.0.0.1:{h.port}", "Cookie": h.cookie}
        self.assertEqual(h.json_request("POST", "/api/autocheck/run", {}, owner_headers)[0], 404)
        self.assertEqual(h.tool_ok("inbox", {"status": "全部"})[0]["suggestions"], [])
        self.assertEqual(ledger.read_bytes(), previous)
        item, _ = h.tool_ok("suggest", {"request_id": "tool-idea", "problem": "报告入口难找",
                                      "example": "每次要展开详情", "proposal": "显示报告数量"})
        self.assertEqual(item["id"], "S002")
        self.assertEqual([s["id"] for s in h.tool_ok("inbox", {})[0]["suggestions"]], ["S002"])
        self.assertEqual(list(rb.load()[0].suggestions), ["S001", "S002"])

    def test_owner_and_mcp_share_library_and_ignore_workspace_markdown(self):
        h = self.harness
        self.open_project()

        # MCP describe 能看到浏览器库主刚开放的项目：两入口共用同一库。
        payload, _ = h.tool_ok("describe", {})
        self.assertIn(self.project, json.dumps(payload, ensure_ascii=False))

        # MCP 登记一次虚构实验，再挂一份虚构报告。
        payload, _ = h.tool_ok("submit", {
            "op": "experiment",
            "request_id": "t13-mcp-exp-1",
            "project": self.project,
            "title": "T13 虚构实验标题",
            "purpose": "只用于验证浏览器库主与 MCP 共用隔离测试库。",
            "handoff": "尚未执行。下一步：运行虚构检查并回填结果。",
        })
        exp_id = payload.get("id")
        self.assertRegex(str(exp_id), r"^E\d{3,}$")
        exp_rev = payload.get("rev")
        self.assertIsInstance(exp_rev, int)

        payload, _ = h.tool_ok("submit", {
            "op": "report",
            "request_id": "t13-mcp-report-1",
            "target": exp_id,
            "rev": exp_rev,
            "title": "T13 虚构报告标题",
            "summary": "仅登记一条虚构摘要与位置，不含真实内容。",
            "location": "lab-fake:/t13/report.html",
        })
        if isinstance(payload.get("rev"), int):
            exp_rev = payload["rev"]

        # MCP list/show 读到刚登记的内容。
        _, listed = h.tool_ok("list", {"query": "T13 虚构实验"})
        self.assertIn(exp_id, json.dumps(listed, ensure_ascii=False))
        _, shown = h.tool_ok("show", {"id": exp_id})
        shown_text = json.dumps(shown, ensure_ascii=False)
        self.assertIn("T13 虚构实验标题", shown_text)
        self.assertIn("T13 虚构报告标题", shown_text)

        # MCP 提一条虚构建议，浏览器库主审查并采纳。
        payload, _ = h.tool_ok("suggest", {
            "request_id": "t13-mcp-suggest-1",
            "problem": "T13 虚构问题：测试建议箱。",
            "example": "T13 虚构实例：只为验收。",
            "proposal": "T13 虚构建议：保留人工决定。",
        })
        sug_id = payload.get("id")
        self.assertRegex(str(sug_id), r"^S\d{3,}$")
        sug_rev = payload.get("rev")
        if not isinstance(sug_rev, int):
            _, inbox = h.tool_ok("inbox", {"query": "T13 虚构问题"})
            found = _find_dict(inbox, "id", sug_id)
            self.assertIsNotNone(found, f"建议箱中找不到 {sug_id}")
            sug_rev = found.get("rev")
        self.assertIsInstance(sug_rev, int)
        h.owner("decide", target=sug_id, rev=sug_rev,
                decision="采纳", reason="T13 虚构审查理由")

        # 浏览器页面可正常打开；共享库后仍可读取。
        status, _, _ = h.request("GET", "/")
        self.assertTrue(200 <= status < 400, f"GET / 复核状态码 {status}")

        # 业务工作区里手写的 Markdown 不进入正式库，也不能被 show 当作记录。
        marker = "T13手写笔记不应入库-7f3a"
        fake = ("# E999 手写记录\n\n" + marker + "\n")
        (self.workspace / "projects" / self.project).mkdir(parents=True, exist_ok=True)
        (self.workspace / "projects" / self.project / "随手记.md").write_text(
            fake, encoding="utf-8")
        (self.root / "workspace").mkdir(exist_ok=True)
        (self.root / "workspace" / "随手记.md").write_text(
            fake, encoding="utf-8")

        _, listed = h.tool_ok("list", {"query": marker})
        self.assertNotIn(marker, json.dumps(listed, ensure_ascii=False))
        self.assertNotIn("E999", json.dumps(listed, ensure_ascii=False))
        payload, failed, _ = h.tool_call("show", {"id": "E999"})
        self.assertTrue(failed, f"手写 Markdown 不应可被 show 读取：{payload!r}")

    def test_unknown_tool_and_owner_op_via_mcp_unavailable(self):
        h = self.harness
        h.browser_login()
        response = h.rpc("tools/list", {})
        self.assertIn("result", response)
        tools = response["result"].get("tools")
        self.assertIsInstance(tools, list)
        names = sorted(tool.get("name") for tool in tools)
        self.assertEqual(names, sorted(
            ["describe", "list", "show", "submit", "suggest", "inbox"]))
        self.assertEqual(len(tools), 6)

        payload, failed, _ = h.tool_call("t13_unknown_tool", {})
        self.assertTrue(failed, f"未知工具不应可用：{payload!r}")

        # 库主动作未发布给 MCP，也不能借 submit 绕过。
        payload, failed, _ = h.tool_call("submit", {
            "op": "owner.project",
            "request_id": "t13-forbidden-owner-project",
            "project": "越权项目T13",
        })
        self.assertTrue(failed, f"MCP 不应允许 owner.project：{payload!r}")
        _, described = h.tool_ok("describe", {})
        self.assertNotIn("越权项目T13", json.dumps(described, ensure_ascii=False))

    def test_external_origin_rejected(self):
        h = self.harness
        h.browser_login()
        evil = {"Origin": "https://evil.example", "Cookie": h.cookie}

        # 外源 preview 必须被拒绝，且项目不能落库。
        status, _, preview = h.json_request("POST", "/api/owner/preview", {
            "op": "project",
            "project": "外源预览项目T13",
        }, evil)
        rejected = (status == 403 or
                    (isinstance(preview, dict) and preview.get("ok") is False))
        self.assertTrue(rejected,
                        f"外部 Origin 的 preview 未被拒绝：{status} {preview!r}")

        # 同源 preview 得到的 token，也不能被外源 confirm 使用。
        origin = {"Origin": f"http://127.0.0.1:{h.port}", "Cookie": h.cookie}
        status, _, preview = h.json_request("POST", "/api/owner/preview", {
            "op": "project",
            "project": "外源确认项目T13",
        }, origin)
        self.assertIsInstance(preview, dict)
        self.assertIs(preview.get("ok"), True, f"同源 preview 应成功：{preview!r}")
        token = preview.get("token")
        self.assertIsInstance(token, str)
        status, _, confirmed = h.json_request(
            "POST", "/api/owner/confirm", {"token": token}, evil)
        rejected = (status == 403 or
                    (isinstance(confirmed, dict) and confirmed.get("ok") is False))
        self.assertTrue(rejected,
                        f"外部 Origin 的 confirm 未被拒绝：{status} {confirmed!r}")

        _, described = h.tool_ok("describe", {})
        blob = json.dumps(described, ensure_ascii=False)
        self.assertNotIn("外源预览项目T13", blob)
        self.assertNotIn("外源确认项目T13", blob)


if __name__ == "__main__":
    unittest.main(verbosity=2)
