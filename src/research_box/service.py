"""Local HTTP and stdio boundaries, owner sessions and confirmations."""
from datetime import datetime
from http import HTTPStatus
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock
from time import monotonic
from types import SimpleNamespace
from urllib.parse import parse_qs, quote, urlsplit
from pathlib import Path
import argparse
import ast
import base64
import gzip
import io
import os
import re
import secrets
import subprocess
import sys
import webbrowser
import zipfile

from . import VERSION, autocheck, questions, reading, review_log, rule_proposals, rule_tests, settings
from .catalogue import attachments
from .commands import commit, set_favorite, set_pin
from .environment import check_binding, run_check, web_checks
from .history import ReadCache, at_revision
from .projections import markdown
from .reader import public_row, read_document, reader, reader_data, show, starter_records
from .report_files import FORMATS, MIB, installed, mime_type
from .storage import SAMPLES_DISMISSED, SKILL_FILES, atomic, data_dir, dump, locked, read
from .tools import TOOLS, dispatch, read_args
from .validation import Rejected, ensure, parse_json


PORT = settings.DEFAULT_PORT
PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26")
COOKIE = "research_box_owner"
BODY_LIMIT = 128 * 1024
WIRE_LIMIT = BODY_LIMIT + 6 * MIB  # JSON can escape one byte as six ASCII characters.
UI_FILES = ("reading.js", "audio.js", "controls.js", "editor.js", "autocheck.js", "review-log.js", "rule-proposals.js", "rule-tests.js", "questions.js", "charts/index.js", "charts/engine.js")
CONNECT_FILES = {
    "/connect": ("connect.html", "text/html", None),
    "/connect.md": ("connect.md", "text/plain", None),
    "/connect/research-box.cordis.yml": ("research-box.cordis.yml", "text/yaml", "research-box.cordis.yml"),
    "/connect/research-box.stdio.cordis.yml": (
        "research-box.stdio.cordis.yml", "text/yaml", "research-box.stdio.cordis.yml"),
}


class App:
    def __init__(self):
        self.owner_cookie = secrets.token_urlsafe(32)
        self.reads = ReadCache()
        self.last_data = (None, None)
        self.pending = {}
        self.checking = set()
        self.lock = Lock()

    def tool(self, name, args):
        return dispatch(name, args, reads=self.reads)

    def preview(self, raw):
        ensure(isinstance(raw, dict) and "actor" not in raw and "request_id" not in raw,
               "INVALID_FIELD", "页面操作只接受业务字段")
        req = dict(raw)
        box, _, _ = self.reads.fork()
        if req.get("op") == "check_environment":
            binding = check_binding(box, req)
            title, scope, _ = binding
            label = req["target"] + " · " + title
            summary = {"检查范围": scope}
            impact = "本次只读查询，不修改实验或任务。请确认已获授权。"
            route = "check"
            req = (req, binding)
        elif req.get("op") == "dismiss_samples":
            ensure(set(req) == {"op"} and starter_records(box), "INVALID_STATE", "当前没有示例数据")
            label = "清除示例数据"
            summary = {}
            route = "samples"
            impact = "工作台将回到空白状态。之后可以新建自己的项目。"
        else:
            req["request_id"] = secrets.token_hex(16)
            target = req.get("target")
            label = req.get("project", "")
            if isinstance(target, str):
                row = box.records.get(target.split("/")[0]) or box.suggestions.get(target)
                label = f"{target} · {row.get('title', row.get('problem', ''))}" if row else target
            prior = attachments(box.sections[target]) if isinstance(target, str) and target in box.sections else []
            box.apply_current("owner", req, datetime.now().astimezone().isoformat(), tool_only=True)
            summary = {k: v for k, v in req.items() if k != "request_id"}
            if req["op"] in ("update_skill", "withdraw_skill"):
                old = prior[req["item"] - 1]
                summary["原 Skill"] = " · ".join(old[k] for k in ("name", "location", "path") if k in old)
            route = "owner"
            impact = {
                "project": "研究 Agent 可以在这个项目登记实验和资产。",
                "attach_skill": "将 Git Skill 挂到该资产。仅登记位置，不访问仓库或安装。",
                "update_skill": "替换当前 Skill 信息。留空的子目录表示仓库根目录，历史修订仍可查。",
                "withdraw_skill": "从当前资产撤下 Skill。保留历史，不删除本地文件或仓库内容。",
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
            if route == "samples":
                ensure(starter_records(self.reads.current()), "INVALID_STATE", "当前没有示例数据")
                atomic(data_dir() / SAMPLES_DISMISSED, "dismissed\n")
                del self.pending[token]
                return dict(ok=True)
            if route == "check":
                del self.pending[token]
                req, binding = req
                target = req["target"]
                ensure(target not in self.checking, "INVALID_STATE", "该环境正在检查，请勿重复启动")
                self.checking.add(target)
        if route == "owner":
            return commit("owner", req, lambda: True, source="web.owner", reads=self.reads)
        try:
            current = check_binding(self.reads.current(), req)
            ensure(current == binding, "INVALID_STATE", "绑定已改变，请重新预览")
            _, scope, argv = current
            text = run_check(argv)
            return dict(ok=True, target=target, scope=scope, text=text,
                        checked_at=datetime.now().astimezone().isoformat(timespec="seconds"))
        finally:
            with self.lock:
                self.checking.discard(target)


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
                    capabilities={"tools": {}}, serverInfo=dict(name="research-box", version=VERSION)))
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
        result = failure(exc)
    return tool_reply(reply, result)


def tool_reply(reply, result):
    blocks = []
    if isinstance(result, tuple):
        result, media = result
        blocks.append(dict(type=result["mime"].split("/")[0], mimeType=result["mime"], data=base64.b64encode(media).decode("ascii")))
    return dict(reply, result=dict(content=[dict(type="text", text=dump(result)), *blocks],
                structuredContent=result, isError=result.get("ok") is False))


def parse_message(raw, path):
    if len(raw) <= BODY_LIMIT:
        return parse_json(raw.decode("utf-8"))
    error = Rejected("INVALID_FIELD", "一般请求及报告正文以外的字段限制为 128 KiB")
    if path not in ("/mcp", "/api/submit") or len(raw) > WIRE_LIMIT:
        raise error
    try:
        message = parse_json(raw.decode("utf-8"))
        request = message
        if path == "/mcp":
            params = message["params"]
            if message["method"] != "tools/call" or params["name"] != "submit":
                raise error
            request = params["arguments"]
        if request["op"] == "edit" and "items" in request:
            error = Rejected("INVALID_FIELD", "批量 edit 请求超过 128 KiB，请自行分批")
        if request["op"] != "report" or not isinstance(request["markdown"], str):
            raise error
        text = request.pop("markdown")
        envelope_size = len(dump(message).encode("utf-8"))
        request["markdown"] = text
        size = len(text.encode("utf-8"))
    except (KeyError, TypeError, ValueError, RecursionError):
        raise error from None
    ensure(envelope_size <= BODY_LIMIT, "INVALID_FIELD", str(error))
    ensure(size <= MIB, "INVALID_FIELD", "报告 Markdown 不能超过 1 MiB", field="markdown")
    return message


WEB_VERSION = "web-version.local.json"
INSTALL = Path(__file__).resolve().with_name("__init__.py")


def version_parts(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,9}(?:\.[0-9]{1,9}){2}", value):
        raise ValueError
    return tuple(map(int, value.split(".")))


def installed_version():
    try:
        if INSTALL.stat().st_size > 65536:
            raise ValueError
        tree = ast.parse(read(INSTALL))
        version, = [ast.literal_eval(node.value) for node in tree.body
                    if isinstance(node, ast.Assign) and len(node.targets) == 1
                    and isinstance(node.targets[0], ast.Name) and node.targets[0].id == "VERSION"]
        version_parts(version)
    except (OSError, ValueError, SyntaxError, RecursionError):
        raise ValueError("无法确定当前安装版本，请等待安装完成") from None
    try:
        path = settings.current(settings.ROOT).data / WEB_VERSION
        if path.is_symlink() or path.resolve() != path or path.stat().st_size > 256:
            raise ValueError
        marker = parse_json(read(path))
        if not isinstance(marker, dict) or set(marker) != {"version"}:
            raise ValueError
        newer = version_parts(marker["version"]) > version_parts(version)
    except FileNotFoundError:
        return version
    except (OSError, ValueError, RecursionError):
        raise ValueError("同库网页版本标记异常，请核对安装与数据目录") from None
    if newer:
        raise ValueError(f"当前安装为 {version}，同库网页版本为 {marker['version']}，请先更新此安装")
    return version


def stdio_error(message, code, text):
    reply = dict(jsonrpc="2.0", id=message["id"])
    if message["method"] == "tools/call":
        return tool_reply(reply, failure(Rejected(code, text)))
    return dict(reply, error=dict(code=-32000, message=text, data=dict(code=code)))


class StdioSession:
    """Keep the client's pipes. Only an upgraded installation needs a worker."""
    def __init__(self):
        self.app = App()
        self.worker = None
        self.version = VERSION

    def close(self):
        proc, self.worker = self.worker, None
        self.version = VERSION
        if proc is not None:
            with proc:
                try:
                    proc.stdin.close()
                except OSError:
                    pass
                try:
                    proc.wait(3)
                except subprocess.TimeoutExpired:
                    proc.kill()

    def exchange(self, message):
        self.worker.stdin.write((dump(message) + "\n").encode())
        self.worker.stdin.flush()
        line = self.worker.stdout.readline()
        if not line.endswith(b"\n"):
            raise ValueError
        reply = parse_json(line.decode())
        if (not isinstance(reply, dict) or reply.get("id") != message["id"]
                or reply.get("jsonrpc") != "2.0" or ("result" in reply) == ("error" in reply)):
            raise ValueError
        return reply

    def switch(self, version):
        self.close()
        if version != VERSION:
            # Use the same interpreter and library. Ignore stale timestamp-based
            # bytecode when two same-size versions were installed in one second.
            root = settings.ROOT
            self.worker = subprocess.Popen(
                [sys.executable, "-B", "-X", f"pycache_prefix={root / '.stdio-no-cache'}",
                 str(root / "service.py"), "--stdio"],
                env=dict(os.environ, RESEARCH_BOX_DATA_DIR=str(data_dir())),
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            hello = self.exchange(dict(jsonrpc="2.0", id=0, method="initialize", params={}))
            if hello.get("result", {}).get("serverInfo", {}).get("version") != version:
                raise ValueError
            self.worker.stdin.write(b'{"jsonrpc":"2.0","method":"notifications/initialized"}\n')
            self.worker.stdin.flush()
        self.version = version

    def handle(self, message):
        if not (isinstance(message, dict) and message.get("jsonrpc") == "2.0"
                and isinstance(message.get("method"), str) and "id" in message):
            return rpc(self.app, message)
        try:
            version = installed_version()
        except ValueError as exc:
            return stdio_error(message, "SERVER_RESTART_REQUIRED", f"{exc}。本次请求未执行，修复后可直接重试。")
        if version != self.version or (self.worker and self.worker.poll() is not None):
            try:
                self.switch(version)
            except (OSError, ValueError, RecursionError):
                self.close()
                return stdio_error(message, "SERVER_RESTART_REQUIRED",
                                   f"无法加载 Research Box {version}。本次请求未执行，请检查安装后重试。")
        if self.worker is None:
            return rpc(self.app, message)
        try:
            return self.exchange(message)
        except (OSError, ValueError, RecursionError):
            # It may have committed before losing the reply. Never replay a call.
            self.close()
            return stdio_error(message, "SERVER_RESPONSE_LOST",
                               "新版服务未返回完整回执，执行结果未知。写入请用原 request_id 和原内容核对重试。")


def serve_stdio():
    session = StdioSession()
    try:
        stdio_loop(session)
    finally:
        session.close()


def stdio_loop(session):
    """Reserve stdout for newline-delimited MCP messages."""
    stdin, stdout = sys.stdin.buffer, sys.stdout.buffer
    while line := stdin.readline(WIRE_LIMIT + 3):
        try:
            message = parse_message(line.removesuffix(b"\n").removesuffix(b"\r"), "/mcp")
        except Rejected:
            while line and not line.endswith(b"\n"):
                line = stdin.readline(WIRE_LIMIT + 3)
            response = dict(jsonrpc="2.0", id=None, error=dict(code=-32600, message="Request too large"))
        except (ValueError, RecursionError):
            response = dict(jsonrpc="2.0", id=None, error=dict(code=-32700, message="Parse error"))
        else:
            response = session.handle(message)
        if response is not None:
            try:
                stdout.write((dump(response).replace("\u2028", "\\u2028").replace("\u2029", "\\u2029") + "\n").encode("utf-8", errors="backslashreplace"))
                stdout.flush()
            except BrokenPipeError:
                return


def skill_archive():
    root = settings.ROOT / "skills/research-box"
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name in SKILL_FILES:
            path = root / name
            ensure(path.resolve() == path and path.is_file(), "STORE_CONFLICT", "官方 Skill 文件缺失或被重定向")
            archive.write(path, "research-box/" + name)
    return out.getvalue()


def connection_document(name, port):
    template = read(settings.ROOT / "src/web" / name)
    return template.replace("@@ORIGIN@@", f"http://127.0.0.1:{port}").replace("@@VERSION@@", VERSION)


def failure(exc):
    if isinstance(exc, autocheck.Blocked):
        return exc.response
    return dict(ok=False, error=error_details(exc))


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

    def emit(self, status, content=b"", content_type="application/json; charset=utf-8", cookie=False, filename=None, original=None):
        if isinstance(content, (dict, list)):
            content = dump(content).encode()
        elif isinstance(content, str):
            content = content.encode()
        self.send_response(status)
        if self.path in ("/", "/api/data", "/echarts.min.js") and len(content) >= 4096:
            self.send_header("Vary", "Accept-Encoding")
            if "gzip" in [token.strip().lower() for token in self.headers.get("Accept-Encoding", "").split(",")]:
                if self.path == "/api/data":
                    # Match the complete response, including marks, file state and preferences.
                    previous, compressed = self.app.last_data
                    if previous != content:
                        compressed = gzip.compress(content, compresslevel=1)
                        self.app.last_data = (content, compressed)
                    content = compressed
                else:
                    content = gzip.compress(content, compresslevel=1)
                self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        if original:
            self.send_header("Content-Disposition", "attachment; filename=\"download\"; filename*=UTF-8''" + quote(original, safe=""))
        elif filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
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

    def body(self, path):
        ensure(self.headers.get_content_type() == "application/json" and
               not self.headers.get("Transfer-Encoding"), "INVALID_FIELD", "需要 JSON 请求")
        size = self.headers.get("Content-Length", "")
        ensure(size.isascii() and size.isdigit() and len(size) < 10 and int(size) > 0,
               "INVALID_FIELD", "请求体超出范围")
        length = int(size)
        if length > WIRE_LIMIT:
            # Windows resets sockets closed with unread bytes. Drain small overruns
            # without parsing them or accepting an unbounded Content-Length.
            if length <= WIRE_LIMIT + BODY_LIMIT:
                self.rfile.read(length)
            raise Rejected("INVALID_FIELD", "请求体过大")
        return parse_message(self.rfile.read(length), path)

    def fail(self, exc, status=None):
        error = error_details(exc)
        mapping = {"FORBIDDEN": 403, "REV_CONFLICT": 409, "REQUEST_CONFLICT": 409,
                   "STORE_CONFLICT": 409, "UNKNOWN_REF": 404}
        self.emit(status or mapping.get(error["code"], 400), failure(exc))

    def do_GET(self):
        try:
            self.boundary()
            target = urlsplit(self.path)
            path = target.path
            if path == "/mcp":
                self.emit(HTTPStatus.METHOD_NOT_ALLOWED)
            elif path == "/favicon.ico":
                self.emit(204)
            elif path == "/api/health":
                self.emit(200, {"service": "research-box"})
            elif path == "/connect/skill.zip":
                self.emit(200, skill_archive(), "application/zip", filename=f"research-box-skill-v{VERSION}.zip")
            elif path in CONNECT_FILES:
                name, media, download = CONNECT_FILES[path]
                content = connection_document(name, self.server.server_port)
                self.emit(200, content, media + "; charset=utf-8", filename=download)
            elif path == "/":
                self.emit(200, reader(self.app.reads.current(), web=True, checks=web_checks()), "text/html; charset=utf-8", cookie=True)
            elif path == "/echarts.min.js":
                library = settings.ROOT / "src/web/vendor/echarts.min.js"
                if not library.is_file():
                    self.emit(404, "ECharts unavailable", "text/plain")
                    return
                self.emit(200, library.read_bytes(), "text/javascript; charset=utf-8")
            elif path == "/ui.js" or path.startswith("/ui/"):
                web = settings.ROOT / "src/web"
                modules = {"/ui.js": "web.js"}
                modules.update({"/ui/" + file: file for file in UI_FILES})
                for name in installed(web):
                    file = f"charts/{name}.js"
                    modules["/ui/" + file] = file
                file = modules.get(path)
                if not file or not (web / file).is_file():
                    self.emit(404, "Module unavailable", "text/plain")
                    return
                self.emit(200, read(web / file), "text/javascript; charset=utf-8")
            elif path == "/api/data":
                self.emit(200, reader_data(self.app.reads.current(), web=True, checks=web_checks()))
            elif path in ("/api/asset", "/api/document", "/api/image", "/api/file", "/api/attachment"):
                args = parse_qs(target.query, keep_blank_values=True)
                ensure(all(len(values) == 1 for values in args.values()), "INVALID_FIELD", "重复参数")
                fields = {k: v[0] for k, v in args.items()}
                for key in ("rev", "item"):
                    if key in fields:
                        ensure(re.fullmatch(r"[0-9]{1,12}", fields[key]), "INVALID_FIELD", "修订或序号无效")
                        fields[key] = int(fields[key])
                ensure("rev" in fields and ("image" in fields) == (path == "/api/image") and
                       ("file" in fields) == (path == "/api/file"),
                       "INVALID_FIELD", "请提供修订及对应的图片名")
                if path == "/api/attachment":
                    preview = fields.pop("preview", "0")
                    ensure(preview in ("0", "1") and "item" in fields and
                           fields.keys() <= {"id", "rev", "project", "item"}, "INVALID_FIELD", "请指定附件编号、修订和序号")
                    query = read_args("show", fields, {})
                    file, data = read_document(self.app.reads.current(), query, download=True)
                    if preview == "1":
                        ensure(file["mime"] in FORMATS.values() and
                               mime_type(data, "item") == file["mime"], "INVALID_FIELD", "仅支持静态图片预览")
                        self.emit(200, data, file["mime"])
                    else:
                        self.emit(200, data, "application/octet-stream", original=file["name"])
                    return
                ensure("raw" not in fields, "INVALID_FIELD", "此接口不支持原件参数")
                query = read_args("show", fields, {})
                if path == "/api/asset":
                    ensure(set(fields) == {"id", "rev", "project"} and re.fullmatch(r"A[0-9]{3,}", query.id)
                           and query.project.strip(), "INVALID_FIELD", "请指定资产编号、项目和修订号")
                    original = at_revision(self.app.reads.current(), query)
                    self.emit(200, public_row(original.records[query.id], reading=True))
                    return
                result = read_document(self.app.reads.current(), query, raw=path == "/api/file",
                                          include_attachment=path == "/api/document")
                if path == "/api/file":
                    kind, content = result
                    name = fields["file"].split("/")[-1]
                    if kind in ("html", "audio"):
                        self.emit(200, content, "application/octet-stream", original=name)
                    else:
                        self.emit(200, content, "application/json", filename=quote(name))
                elif path == "/api/image":
                    meta, content = result
                    self.emit(200, content, meta["mime"])
                else:
                    self.emit(200, result)
            elif path == "/api/markdown":
                args = parse_qs(target.query)
                ident = args.get("id", [""])[0]
                box = self.app.reads.current()
                if "rev" in args:
                    rev = args["rev"][0]
                    ensure(rev.isascii() and rev.isdigit() and len(rev) <= 12, "INVALID_FIELD", "修订号无效")
                    document = args.get("document") == ["1"]
                    content = show(box, SimpleNamespace(id=ident, rev=int(rev), markdown=not document))
                    if document:
                        content = parse_json(content)["markdown"]
                    self.emit(200, content, "text/plain; charset=utf-8")
                    return
                record = (next((r for r in starter_records(box) if r["id"] == ident), None)
                          if args.get("scope") == ["starter"] else box.records.get(ident))
                ensure(record is not None, "UNKNOWN_REF", "记录不存在")
                self.emit(200, markdown({"rev": 1} | record), "text/plain; charset=utf-8")
            else:
                self.emit(404, {"ok": False, "error": {"code": "UNKNOWN_REF", "message": "页面不存在"}})
        except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
            # The reader may stop an in-flight file download when leaving the page.
            self.close_connection = True
        except (ValueError, OSError) as exc:
            self.fail(exc)

    def do_POST(self):
        try:
            path = urlsplit(self.path).path
            self.boundary(owner=path != "/mcp")
            req = self.body(path)
            if path == "/mcp":
                version = self.headers.get("MCP-Protocol-Version")
                ensure(version is None or version in PROTOCOLS, "INVALID_FIELD", "MCP 协议版本不支持")
                out = rpc(self.app, req)
                self.emit(202 if out is None else 200, b"" if out is None else out)
            elif path == "/api/owner/html-mode":
                self.emit(200, reading.html_mode(req))
            elif path == "/api/owner/experiments/read":
                self.emit(200, reading.confirm(req, self.app.reads.current))
            elif path == "/api/owner/experiments/changes":
                self.emit(200, reading.changes(req, self.app.reads.current))
            elif path == "/api/owner/favorite":
                self.emit(200, set_favorite(req, self.app.reads.current))
            elif path == "/api/owner/pin":
                self.emit(200, set_pin(req, self.app.reads.current))
            elif path == "/api/submit":
                ensure(isinstance(req, dict) and req.get("op") in ("edit", "delete", "restore", "run", "report"),
                       "FORBIDDEN", "不支持此操作")
                ensure(not req.keys() & {"images", "files", "save"} and
                       not (isinstance(req.get("changes"), dict) and req["changes"].keys() & {"images", "files"}),
                       "FORBIDDEN", "网页编辑不接受本机文件路径")
                if req["op"] == "report":
                    ensure("item" in req and "markdown" in req and "location" not in req,
                           "FORBIDDEN", "网页只支持修订报告正文")
                self.emit(200, commit("submit", req, source="web.submit", reads=self.app.reads))
            elif path == "/api/owner/questions/list":
                ensure(isinstance(req, dict), "INVALID_FIELD", "需要问题查询参数")
                self.emit(200, dispatch("inbox", {"kind": "question"} | req, snapshot=self.app.reads.current))
            elif path in ("/api/owner/questions/add", "/api/owner/questions/remove", "/api/owner/questions/reply"):
                self.emit(200, questions.change(path.rsplit("/", 1)[1], req, snapshot=self.app.reads.current))
            elif path == "/api/owner/autocheck/fallback":
                with locked():
                    saved = autocheck.set_fallback(data_dir(), req, atomic)
                self.emit(200, saved)
            elif path == "/api/owner/autocheck/history":
                self.emit(200, review_log.history(data_dir(), req, self.app.reads.audit))
            elif path == "/api/owner/autocheck/history/limit":
                raise Rejected("INVALID_FIELD", "审查记录已取消限额，请刷新页面")
            elif path in ("/api/owner/autocheck/stats", "/api/owner/autocheck/cases", "/api/owner/autocheck/feedback"):
                self.emit(200, review_log.query(data_dir(), req, self.app.reads.audit, path.rsplit("/", 1)[1]))
            elif path == "/api/owner/autocheck/read":
                ensure(req == {}, "INVALID_FIELD", "读取设置不需要参数")
                self.emit(200, autocheck.settings(data_dir()))
            elif path == "/api/owner/autocheck/models/test":
                with locked():
                    connection = autocheck.probe_connection(data_dir(), req)
                self.emit(200, autocheck.test_model(connection))
            elif path in ("/api/owner/autocheck/models/read", "/api/owner/autocheck/models/update"):
                with locked():
                    result = (autocheck.read_model(data_dir(), req) if path.endswith("/read")
                              else autocheck.update_model(data_dir(), req, atomic))
                self.emit(200, result)
            elif path in ("/api/owner/autocheck/models/add", "/api/owner/autocheck/models/effort"):
                with locked():
                    saved = autocheck.add_model(data_dir(), req, atomic, update_effort=path.endswith("/effort"))
                self.emit(200, saved)
            elif path in ("/api/owner/autocheck/tests/read", "/api/owner/autocheck/tests/decide",
                          "/api/owner/autocheck/tests/preview", "/api/owner/autocheck/tests/evaluate"):
                self.emit(200, rule_tests.dispatch(data_dir(), path.rsplit("/", 1)[1], req))
            elif path in ("/api/owner/autocheck/proposals/read", "/api/owner/autocheck/proposals/decide"):
                with locked():
                    result = (rule_proposals.read(data_dir(), req, owner=True) if path.endswith("/read")
                              else rule_proposals.decide(data_dir(), req))
                self.emit(200, result)
            elif path == "/api/owner/autocheck/save":
                ensure(isinstance(req, dict), "INVALID_FIELD", "需要设置对象")
                with locked():
                    rule_proposals.recover(data_dir())
                    saved = autocheck.settings(data_dir(), req, atomic)
                self.emit(200, saved)
            elif path == "/api/owner/preview":
                self.emit(200, self.app.preview(req))
            elif path == "/api/owner/confirm":
                ensure(isinstance(req, dict) and set(req) == {"token"}, "INVALID_FIELD", "确认参数无效")
                self.emit(200, self.app.confirm(req["token"]))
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


def make_server(port=None):
    if port is None:
        port = settings.current(settings.ROOT).port
    server = Server(("127.0.0.1", port), Handler)
    try:
        server.app = App()
        with locked():
            marker = data_dir() / WEB_VERSION
            ensure(not marker.is_symlink() and marker.resolve() == marker,
                   "STORE_CONFLICT", "网页版本标记不接受重定向")
            atomic(marker, dump(dict(version=VERSION)))
        return server
    except BaseException:
        server.server_close()
        raise


def main(open_browser=False):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--port", type=int)
    mode.add_argument("--stdio", action="store_true", help="run MCP on stdin/stdout for a local Harness")
    parser.add_argument("--open", action="store_true")
    args = parser.parse_args()
    data_dir()
    if args.stdio:
        if args.open or open_browser:
            parser.error("--open requires HTTP mode")
        serve_stdio()
        return
    with make_server(args.port) as server:
        origin = f"http://127.0.0.1:{server.server_port}"
        if open_browser or args.open:
            webbrowser.open(origin + "/")
        if sys.stdout is not None:
            print(origin, flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
