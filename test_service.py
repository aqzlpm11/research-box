"""T13 验收：浏览器库主 + MCP 共用同一本机库。

只使用标准库，要求 service.make_server(port=0) 且读取可 patch 的 rb.ROOT。
运行：python -m unittest test_service.py -v
"""
import http.client
import json
from pathlib import Path
import shutil
import tempfile
import threading
import unittest

import rb
import service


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
        base = Path(self.temp.name)
        self.root = base / "library"
        self.workspace = base / "workspace"
        self.root.mkdir()
        self.workspace.mkdir()
        # 服务读取 rb.ROOT/templates 渲染页面，空库需要空账本。
        source_root = Path(rb.__file__).resolve().parent
        shutil.copytree(source_root / "templates", self.root / "templates")
        (self.root / "history.jsonl").write_text("", encoding="utf-8")
        self.old_root = rb.ROOT
        rb.ROOT = self.root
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
        self.assertEqual((self.root / rb.LOG).read_bytes(), b"")
        _, _, data = h.json_request("GET", "/api/data")
        self.assertFalse(data["starter"])
        self.assertEqual(data["records"], [])
        self.assertTrue((self.root / rb.SAMPLES_DISMISSED).is_file())
        self.assertEqual(h.request("GET", "/api/markdown?id=E001&scope=starter")[0], 404)

    def test_first_project_replaces_starter_view(self):
        self.add_starter_fixture()
        self.open_project()
        _, _, data = self.harness.json_request("GET", "/api/data")
        self.assertFalse(data["starter"])
        self.assertEqual(data["projects"], [self.project])
        self.assertEqual(data["records"], [])
        self.assertFalse((self.root / rb.SAMPLES_DISMISSED).exists())

    def test_clean_checkout_initializes_ledger_on_first_write(self):
        ledger = self.root / rb.LOG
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
