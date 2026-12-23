"""Research Box loopback WebUI and stateless Streamable HTTP MCP."""
from datetime import datetime
from http import HTTPStatus
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Lock, Thread
from time import monotonic
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit
import argparse
import secrets
import sys
import webbrowser

import rb
from autocheck import AutoCheck, call_model
from catalogue import DECISIONS, KINDS, LOCATION_STATES, NEXT, ROLES, SCHEMAS, Rejected, ensure

PORT = 8765
PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26")
COOKIE = "research_box_owner"
BODY_LIMIT = 128 * 1024
TEXT = {"type": "string"}
POSITIVE = {"type": "integer", "minimum": 1}


def schema(properties, required=()):
    return dict(type="object", properties=properties, required=list(required), additionalProperties=False)


def action_schema(channel):
    branches = []
    inputs = dict(type="array", items=schema(dict(role=dict(type="string", enum=ROLES),
                  ref=TEXT, detail=TEXT, guide_rev=POSITIVE), ["role"]))
    typed = dict(rev=POSITIVE, inputs=inputs, kind=dict(type="string", enum=KINDS),
                 state=dict(type="string", enum=list(NEXT)), status=dict(type="string", enum=LOCATION_STATES))
    combined = {}
    for op, (need, may) in SCHEMAS[channel].items():
        props = {name: typed.get(name, TEXT) for name in (*need.split(), *may.split(), "request_id", "actor")}
        props["op"] = dict(type="string", const=op)
        required = ["request_id", *need.split()]
        if channel == "submit":
            required.append("op")
        branches.append(schema(props, required))
        combined.update(props)
    if len(branches) > 1:
        combined["op"] = {"type": "string", "enum": list(SCHEMAS[channel])}
        return dict(type="object", properties=combined, oneOf=branches)
    return branches[0]


TOOLS = {
    "describe": ("查看接口、字段、枚举与开放项目。示例 {}", schema({})),
    "list": ('查询正式记录。示例 {"kind":"E","query":"去重"}',
             schema(dict(project=TEXT, kind=dict(type="string", enum=["E", "A"]), query=TEXT,
                         offset={"type": "integer", "minimum": 0}, limit=POSITIVE))),
    "show": ('读正式 E/R/A 及关联或指定修订。示例 {"id":"E001/R1"}',
             schema(dict(id=TEXT, rev=POSITIVE), ["id"])),
    "submit": ('提交事实。示例 {"op":"handoff","request_id":"handoff-1","target":"E001","rev":1,'
               '"handoff":"已确认输入。下一步发起运行。"}', action_schema("submit")),
    "suggest": ('提出改进。示例 {"request_id":"idea-1","problem":"难找曲线","example":"三轮未见曲线位置",'
                '"proposal":"试用固定报告标题"}', action_schema("suggest")),
    "inbox": ('查建议。示例 {"status":"暂缓"}',
              schema(dict(id=TEXT, query=TEXT, status=dict(type="string", enum=["全部", "待审", *DECISIONS])))),
}


def read_args(name, args, defaults):
    props = TOOLS[name][1]["properties"]
    ensure(set(args) <= props.keys(), "INVALID_FIELD", "存在未开放的查询字段")
    ensure(set(TOOLS[name][1]["required"]) <= args.keys(), "INVALID_FIELD", "缺少查询字段")
    for key, val in args.items():
        spec = props[key]
        matches = ((isinstance(val, str) and len(val) <= 500) if spec["type"] == "string"
                   else type(val) is int and val >= spec["minimum"])
        ensure(matches and ("enum" not in spec or val in spec["enum"]), "INVALID_FIELD", f"{key} 无效")
    return SimpleNamespace(**(defaults | args))


class App:
    def __init__(self, model):
        self.owner_cookie = secrets.token_urlsafe(32)
        self.pending = {}
        self.lock = Lock()
        self.autocheck = AutoCheck(rb.ROOT, model)
        self.last_activity = monotonic()

    def tool(self, name, args):
        ensure(name in TOOLS, "FORBIDDEN", "未开放的 MCP 工具")
        ensure(isinstance(args, dict), "INVALID_FIELD", "arguments 需要对象")
        self.last_activity = monotonic()
        if name in ("submit", "suggest"):
            if name == "suggest":
                args = {"op": "suggest"} | args
            return rb.commit(name, args, source=f"mcp.{name}")
        box, _, _ = rb.load()
        if name == "describe":
            read_args(name, args, {})
            return rb.describe(box)
        if name == "list":
            return rb.list_records(box, read_args(name, args, dict(project=None, kind=None, query="", offset=0, limit=50)))
        if name == "show":
            return rb.parse_json(rb.show(box, read_args(name, args, dict(rev=None, markdown=False))))
        return {"suggestions": rb.inbox(box, read_args(name, args, dict(id=None, query="", status=None)))}

    def preview(self, raw):
        ensure(isinstance(raw, dict) and "actor" not in raw and "request_id" not in raw,
               "INVALID_FIELD", "页面操作只接受业务字段")
        req = dict(raw)
        box, _, _ = rb.load()
        if req.get("op") == "dismiss_samples":
            ensure(set(req) == {"op"} and rb.starter_records(box), "INVALID_STATE", "当前没有示例数据")
            label = "清除示例数据"
            summary = {}
            route = "samples"
            impact = "工作台将回到空白状态。之后可以新建自己的项目。"
        elif req.get("op") == "autocheck":
            req.pop("op")
            req = self.autocheck.settings(req, box.projects)
            label = "巡检设置"
            summary = {k: v for k, v in req.items() if k != "api_key"}
            if "api_key" in req:
                summary["credential"] = "更新凭据" if req["api_key"] else "清除凭据"
            route = "autocheck"
            impact = ("允许巡检向所选接口发送下面范围的片段。" if req["enabled"] else "暂停后续模型调用。")
        else:
            req["request_id"] = secrets.token_hex(16)
            target = req.get("target")
            label = req.get("project", "")
            if isinstance(target, str):
                row = box.records.get(target.split("/")[0]) or box.suggestions.get(target)
                label = f"{target} · {row.get('title', row.get('problem', ''))}" if row else target
            box.apply_current("owner", req, datetime.now().astimezone().isoformat())
            summary = {k: v for k, v in req.items() if k != "request_id"}
            route = "owner"
            impact = {
                "project": "研究 Agent 可以在这个项目登记实验。",
                "guide": "后续运行可以引用新版说明，历史版本可回看。",
                "withdraw_guide": "撤下当前说明，保留历史版本供旧运行查看。",
                "correct": "在原记录旁追加更正及依据。",
                "decide": "记录决定和理由，供后续复核。",
            }[req["op"]]
        token = secrets.token_urlsafe(24)
        with self.lock:
            now = monotonic()
            self.pending = {key: value for key, value in self.pending.items() if value[0] > now}
            ensure(len(self.pending) < 100, "INVALID_STATE", "待确认操作太多，请稍后重试")
            self.pending[token] = (now + 180, route, req)
        return dict(ok=True, token=token, label=label, change=summary, impact=impact)

    def confirm(self, token):
        ensure(isinstance(token, str), "INVALID_FIELD", "需要确认标记")
        with self.lock:
            pending = self.pending.get(token)
            ensure(pending and pending[0] > monotonic(), "FORBIDDEN", "确认已过期，请重新预览")
            _, route, req = pending
            if route == "autocheck":
                del self.pending[token]
                return dict(ok=True, **self.autocheck.configure(req))
            if route == "samples":
                ensure(rb.starter_records(rb.load()[0]), "INVALID_STATE", "当前没有示例数据")
                rb.atomic(rb.ROOT / rb.SAMPLES_DISMISSED, "dismissed\n")
                del self.pending[token]
                return dict(ok=True)
            return rb.commit("owner", req, lambda: True, source="web.owner")


def rpc(app, msg):
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
        return dict(jsonrpc="2.0", id=None, error=dict(code=-32600, message="Invalid Request"))
    method = msg["method"]
    if "id" not in msg:
        return None
    ident, params = msg["id"], msg.get("params", {})
    reply = dict(jsonrpc="2.0", id=ident)
    if not isinstance(params, dict):
        return dict(reply, error=dict(code=-32602, message="Invalid params"))
    if method == "initialize":
        version = params.get("protocolVersion")
        return dict(reply, result=dict(protocolVersion=version if version in PROTOCOLS else PROTOCOLS[0],
                    capabilities={"tools": {}}, serverInfo=dict(name="research-box", version="1.0")))
    if method == "ping":
        return dict(reply, result={})
    if method == "tools/list":
        return dict(reply, result=dict(tools=[dict(name=name, description=description, inputSchema=inputs)
                    for name, (description, inputs) in TOOLS.items()]))
    if method != "tools/call":
        return dict(reply, error=dict(code=-32601, message="Method not found"))
    try:
        name = params.get("name")
        ensure(isinstance(name, str), "INVALID_FIELD", "工具名无效")
        result = app.tool(name, params.get("arguments", {}))
    except (Rejected, OSError, ValueError) as exc:
        result = dict(ok=False, error=error_details(exc))
    return dict(reply, result=dict(content=[dict(type="text", text=rb.dump(result))],
                structuredContent=result, isError=result.get("ok") is False))


def error_details(exc):
    return exc.error if isinstance(exc, Rejected) else dict(
        code="STORE_CONFLICT" if isinstance(exc, OSError) else "INVALID_FIELD", message=str(exc))


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    @property
    def app(self):
        return self.server.app

    def log_message(self, fmt, *args):
        pass

    def emit(self, status, content=b"", content_type="application/json; charset=utf-8", cookie=False):
        if isinstance(content, (dict, list)):
            content = rb.dump(content).encode()
        elif isinstance(content, str):
            content = content.encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        if cookie:
            self.send_header("Set-Cookie", f"{COOKIE}={self.app.owner_cookie}; Path=/; HttpOnly; SameSite=Strict")
        self.end_headers()
        if content:
            self.wfile.write(content)

    def boundary(self, owner=False):
        host = self.headers.get("Host", "")
        port = self.server.server_port
        origin = self.headers.get("Origin")
        ensure(host in {f"127.0.0.1:{port}", f"localhost:{port}"},
               "FORBIDDEN", "仅接受本机服务地址")
        ensure(origin is None or origin == f"http://{host}", "FORBIDDEN", "请求来源不匹配")
        if owner:
            try:
                cookie = SimpleCookie(self.headers.get("Cookie", "")).get(COOKIE)
            except CookieError:
                cookie = None
            ensure(origin == f"http://{host}" and cookie and
                   secrets.compare_digest(cookie.value, self.app.owner_cookie),
                   "FORBIDDEN", "请在本机 WebUI 确认")

    def body(self):
        ensure(self.headers.get_content_type() == "application/json" and
               not self.headers.get("Transfer-Encoding"), "INVALID_FIELD", "需要 JSON 请求")
        size = self.headers.get("Content-Length", "")
        ensure(size.isascii() and size.isdigit() and len(size) < 10 and 0 < int(size) <= BODY_LIMIT,
               "INVALID_FIELD", "请求体超出范围")
        return rb.parse_json(self.rfile.read(int(size)).decode("utf-8"))

    def fail(self, exc, status=None):
        error = error_details(exc)
        mapping = {"FORBIDDEN": 403, "REV_CONFLICT": 409, "REQUEST_CONFLICT": 409,
                   "STORE_CONFLICT": 409, "UNKNOWN_REF": 404}
        self.emit(status or mapping.get(error["code"], 400), dict(ok=False, error=error))

    def do_GET(self):
        try:
            self.boundary()
            target = urlsplit(self.path)
            path = target.path
            self.app.last_activity = monotonic()
            if path == "/mcp":
                self.emit(HTTPStatus.METHOD_NOT_ALLOWED)
            elif path == "/api/health":
                self.emit(200, {"service": "research-box"})
            elif path == "/":
                self.emit(200, rb.reader(rb.load()[0], web=True), "text/html; charset=utf-8", cookie=True)
            elif path == "/ui.js":
                self.emit(200, rb.read(rb.ROOT / "templates/web.js"), "text/javascript; charset=utf-8")
            elif path == "/api/data":
                self.emit(200, rb.reader_data(rb.load()[0], web=True))
            elif path == "/api/autocheck":
                self.emit(200, self.app.autocheck.public())
            elif path == "/api/markdown":
                args = parse_qs(target.query)
                ident = args.get("id", [""])[0]
                box, _, _ = rb.load()
                record = (next((r for r in rb.starter_records(box) if r["id"] == ident), None)
                          if args.get("scope") == ["starter"] else box.records.get(ident))
                ensure(record is not None, "UNKNOWN_REF", "记录不存在")
                self.emit(200, rb.markdown({"rev": 1} | record), "text/plain; charset=utf-8")
            else:
                self.emit(404, {"ok": False, "error": {"code": "UNKNOWN_REF", "message": "页面不存在"}})
        except (ValueError, OSError) as exc:
            self.fail(exc)

    def do_POST(self):
        try:
            path = urlsplit(self.path).path
            self.boundary(owner=path != "/mcp")
            req = self.body()
            self.app.last_activity = monotonic()
            if path == "/mcp":
                version = self.headers.get("MCP-Protocol-Version")
                ensure(version is None or version in PROTOCOLS, "INVALID_FIELD", "MCP 协议版本不支持")
                out = rpc(self.app, req)
                self.emit(202 if out is None else 200, b"" if out is None else out)
            elif path == "/api/owner/preview":
                self.emit(200, self.app.preview(req))
            elif path == "/api/owner/confirm":
                ensure(isinstance(req, dict) and set(req) == {"token"}, "INVALID_FIELD", "确认参数无效")
                self.emit(200, self.app.confirm(req["token"]))
            elif path == "/api/autocheck/run":
                ensure(req == {}, "INVALID_FIELD", "立即检查无需参数")
                ensure(self.app.autocheck.start(), "INVALID_STATE", "巡检未启用或已有检查正在进行")
                self.emit(202, {"ok": True})
            else:
                self.emit(404, {"ok": False, "error": {"code": "UNKNOWN_REF", "message": "操作不存在"}})
        except (OSError, ValueError) as exc:
            # The body may be unread after a rejected Origin or header.
            self.close_connection = True
            self.fail(exc)


class Server(ThreadingHTTPServer):
    def get_request(self):
        client, address = super().get_request()
        client.settimeout(15)
        return client, address


def make_server(port=PORT, model=call_model):
    server = Server(("127.0.0.1", port), Handler)
    server.app = App(model)
    return server


def main(open_browser=False):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--open", action="store_true")
    args = parser.parse_args()
    with make_server(args.port) as server:
        origin = f"http://127.0.0.1:{server.server_port}"
        stopping = Event()

        def daily():
            while not stopping.wait(15):
                if monotonic() - server.app.last_activity >= 10:
                    server.app.autocheck.start(automatic=True)

        Thread(target=daily, daemon=True).start()
        if open_browser or args.open:
            webbrowser.open(origin + "/")
        if sys.stdout is not None:
            print(origin, flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            stopping.set()


if __name__ == "__main__":
    main()
