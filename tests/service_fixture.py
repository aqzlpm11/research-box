"""Disposable service and client fixtures. No access to the installed library."""
import http.client
import json
import os
import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import rb
import service


def copy_runtime(source, destination):
    for name in ("service.py", "rb.py", "owner.py"):
        shutil.copy2(source / name, destination)
    shutil.copytree(source / "src/research_box", destination / "src/research_box",
                    ignore=shutil.ignore_patterns("__pycache__"), dirs_exist_ok=True)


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

    timeout = 5

    def __init__(self, server):
        self.server = server

    def request(self, method, path, body=None, headers=None, *, binary=False):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=self.timeout)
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
            return resp.status, resp.getheaders(), raw if binary else raw.decode("utf-8", "replace")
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


class ServiceFixture(unittest.TestCase):
    project = "虚构项目T13"

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="rb_t13_")
        # Windows runners can supply an 8.3 TEMP alias. Match the resolved production ROOT.
        base = Path(self.temp.name).resolve(strict=True)
        self.root = base / "library"
        self.workspace = base / "workspace"
        self.root.mkdir()
        self.workspace.mkdir()
        # 服务读取 rb.settings.ROOT/src/web 渲染页面，空库需要空账本。
        source_root = rb.settings.ROOT
        shutil.copytree(source_root / "src/web", self.root / "src/web")
        home = base / "home"
        self.storage = home / ".research_box" / "data"
        env = patch.dict(os.environ, HOME=str(home), USERPROFILE=str(home),
                         RESEARCH_BOX_DATA_DIR="", RESEARCH_BOX_IMPORT_DIR="")
        env.start()
        self.addCleanup(env.stop)
        self.storage.mkdir(parents=True)
        (self.storage / "history.jsonl").write_text("", encoding="utf-8")
        self.old_root = rb.settings.ROOT
        rb.settings.ROOT = self.root
        self.start_server()

    def start_server(self):
        try:
            made = service.make_server(port=0)
        except Exception:
            rb.settings.ROOT = self.old_root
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
            rb.settings.ROOT = self.old_root
            self.temp.cleanup()

    def copy_runtime(self):
        copy_runtime(self.old_root, self.root)

    def open_project(self):
        self.harness.browser_login()
        self.harness.owner("project", project=self.project)

    def environment(self, project=None):
        asset = self.send("asset", project=project or self.project, kind="环境", title="本地环境")
        return dict(role="环境", ref=asset["id"])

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

    def fixture_image(self, path, color, fmt="PNG"):
        from PIL import Image
        Image.new("RGB", (36, 18), color).save(path, format=fmt)
        return path.read_bytes()
