"""Local HTTP and stdio boundaries, owner sessions and confirmations."""
from datetime import datetime
from http import HTTPStatus
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Event, Lock, Thread
from time import monotonic
from types import SimpleNamespace
from urllib.parse import parse_qs, quote, urlsplit
import argparse
import base64
import io
import re
import secrets
import subprocess
import sys
import webbrowser
import zipfile

from . import autocheck, questions, rb
from .admission import KINDS, WRITABLE_STATES
from .catalogue import attachments
from .report_files import MIB, installed
from .validation import (
    CLEARABLE, CREATIONS, DECISIONS, EDIT_FIELDS, LOCATION_GUIDE, LOCATION_STATES, ROLES, Rejected,
    SCHEMAS, SUBMIT_TYPES, ensure
)


PORT = rb.settings.DEFAULT_PORT
PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26")
COOKIE = "research_box_owner"
BODY_LIMIT = 128 * 1024
WIRE_LIMIT = BODY_LIMIT + 6 * MIB  # JSON can escape one byte as six ASCII characters.
TEXT = {"type": "string"}
POSITIVE = {"type": "integer", "minimum": 1}
CONNECT_FILES = {
    "/connect": ("connect.html", "text/html", None),
    "/connect.md": ("connect.md", "text/plain", None),
    "/connect/research-box.cordis.yml": ("research-box.cordis.yml", "text/yaml", "research-box.cordis.yml"),
    "/connect/research-box.stdio.cordis.yml": (
        "research-box.stdio.cordis.yml", "text/yaml", "research-box.stdio.cordis.yml"),
}


def schema(properties, required=()):
    return dict(type="object", properties=properties, required=list(required), additionalProperties=False)


def location_schema(editing=False):
    address = dict(type="string", minLength=1, maxLength=1000, pattern=r"^[^\r\n]+$")
    metadata = ["string", "null"] if editing else "string"
    item = schema(dict(location=address, name=dict(type=metadata, maxLength=80),
                       description=dict(type=metadata, maxLength=500)), ["location"])
    hint = "完整列表，按地址保留历史，省略备注保留原值，null 清空。" if editing else ""
    return dict(type="array", items={"oneOf": [item, address]}, description=hint + LOCATION_GUIDE)


def action_schema(channel):
    branches = []
    inputs = dict(type="array", items=schema(dict(role=dict(type="string", enum=ROLES),
                  ref=TEXT, detail=TEXT, guide_rev=POSITIVE), ["role"]))
    typed = dict(parent_rev=POSITIVE, parent=dict(type="string", pattern="^E[0-9]{3,}$"), item=POSITIVE, policy_rev=POSITIVE, rule_id=dict(type="string", pattern="^AC[0-9]{2,6}$"), save=dict(type="boolean", description="仅本次从本机绝对路径导入 Markdown 及目录内插图"),
                 files=dict(type="object", minProperties=1, additionalProperties=TEXT,
                            description="正文相对 图名.插件名.json到本机绝对路径的映射"),
                 images=dict(type="object", minProperties=1, additionalProperties=TEXT,
                             description="仅新增或替换的正文图片，键为相对图名，值为获准导入的本机绝对路径"),
                 markdown=dict(type="string", minLength=1, description="完整 Markdown 文档。标题从文档提取，不与旧写作字段混用。一般请求 128 KiB，report 的 markdown 另限 UTF-8 1 MiB"),
                 body=dict(type="string", description="自由正文，保留换行和缩进。整条请求至多 128 KiB"), rev=POSITIVE, inputs=inputs, kind=dict(type="string", enum=KINDS),
                 type=dict(type="string", enum=SUBMIT_TYPES),
                 state=dict(type="string", enum=WRITABLE_STATES), status=dict(type="string", enum=LOCATION_STATES))
    changes = {k: typed.get(k, TEXT) for fields in EDIT_FIELDS.values() for k in fields}
    changes["locations"] = location_schema(editing=True)
    for field in CLEARABLE:
        changes[field] = {"type": ["string", "null"]}
    exclusive = {"required": ["location", "locations"]}
    typed["changes"] = {**schema(changes), "dependentRequired": {"parent": ["parent_rev"], "parent_rev": ["parent"]}, "minProperties": 1, "not": exclusive}
    combined = {}
    for op, (need, may) in SCHEMAS[channel].items():
        props = {name: typed.get(name, TEXT) for name in (*need.split(), *may.split(), "request_id", "actor")}
        props["op"] = dict(type="string", const=op)
        required = ["request_id", *need.split()]
        if channel == "submit":
            required.append("op")
            props["skip_autocheck"] = dict(type="boolean", description="仅建议档明确返回 can_skip=true 后原样续交")
        branches.append(schema(props, required))
        if op in CREATIONS:
            branches[-1]["oneOf"] = [{"required": ["markdown"]}, {"required": ["title"]}]
        if op == "run":
            branches[-1]["required"].append("inputs")
            props["inputs"] = dict(inputs, description="至少登记一个本项目环境资产，其他输入可选",
                                   contains={"required": ["role", "ref"], "properties": {"role": {"const": "环境"}}})
        if op == "report":
            branches[-1]["not"] = {"required": ["location", "markdown"]}
            branches[-1]["if"] = {"required": ["save"], "properties": {"save": {"const": True}}}
            branches[-1]["then"] = {"required": ["location"], "not": {"anyOf": [{"required": ["images"]}, {"required": ["files"]}]}}
            branches[-1].update(description="新建需要 title 和 location 或 markdown，修订按 item 指定。默认仅登记位置。",
                                anyOf=[{"required": ["item"]}, {"required": ["title", "location"]},
                                       {"required": ["title", "markdown"]}])
        if op == "asset":
            props["project"] = dict(type="string", description="资产所属项目，只有一个开放项目时才可省略")
            props["locations"] = location_schema()
            props["location"] = dict(type="string", description="单地址简写，不能与 locations 同传")
            branches[-1].update({"not": exclusive,
                                 "if": {"properties": {"kind": {"const": "环境"}}},
                                 "else": {"anyOf": [{"required": ["location"]}, {"required": ["locations"]}],
                                          "properties": {"locations": {"minItems": 1}}}})
        if op == "location":
            branches[-1]["description"] = "按完整地址追加或更新，省略状态保留历史。非默认状态须附 basis，不能单传 basis。"
        combined.update(props)
    if len(branches) > 1:
        combined["op"] = {"type": "string", "enum": list(SCHEMAS[channel])}
        return dict(type="object", properties=combined, oneOf=branches)
    return branches[0]


TOOLS = {
    "describe": ("查看接口、字段、枚举、开放项目与 plugins 支持的可视化插件和格式。示例 {}", schema({})),
    "list": ('按项目定位 E/R/A。多项目时必填 project 或 parent。list(query="吞掉句首") 直接返回运行，list(parent="E001") 按登记顺序列运行。按 input 筛实际使用，命中后用 match.show 读取。',
             schema(dict(project=TEXT, kind=dict(type="string", enum=["E", "R", "A"], description="E 按实验汇总，R 只查运行"),
                         input=dict(type="string", pattern=r"^(A[0-9]{3,}|E[0-9]{3,}/R[1-9][0-9]*)$", description="单个实际输入，隐含 R"),
                         parent=dict(type="string", pattern=r"^E[0-9]{3,}$", description="所属实验编号，隐含 R"),
                         query=dict(type="string", description="编号或原文片段，不区分大小写"),
                         deleted=dict(type="boolean"), offset={"type": "integer", "minimum": 0}, limit=dict(POSITIVE, maximum=200, default=50)))),
    "show": ('读原文和图片清单，可带 project 校验归属。item 指定报告。带 rev 和 image 读图，file 指定插件数据文件，按点、类别、桶或矩阵行分页，offset 从 0 开始。示例 {"id":"E001/R1"}',
             schema(dict(id=TEXT, project=TEXT, rev=POSITIVE, item=POSITIVE, image=TEXT, file=TEXT,
                         offset=dict(type="integer", minimum=0), limit=dict(POSITIVE, maximum=1000)), ["id"])),
    "submit": ('E 写研究，R 记运行，A 管资产。可视化先查 describe.plugins，按 图名.插件名.json 引用，趋势 line、类别 bar、双变量 scatter、矩阵 heatmap、等宽频数 histogram、五数 boxplot。用 files 交数据，正文写来源和判断。用 markdown 写文档，编辑用 changes.markdown 替换全文。移动运行用 edit 的 changes.parent 和 parent_rev，按回执新编号继续。'
               '实际尝试后才建 R，计划写 E。ref_rev 只读，现场版本写 detail。新运行须在 inputs 引用本项目环境资产，其他输入可选，引用 @E001/R2 可复用已有结果。示例 '
               '{"op":"run","request_id":"listen-01","target":"E001","rev":1,"inputs":[{"role":"环境","ref":"A001"}],"markdown":"# 抽听句首缺失样本"}', action_schema("submit")),
    "suggest": ('提出工具改进建议，规则异议可附 rule_id 和 policy_rev。示例 {"request_id":"idea-1","problem":"报告入口难找",'
                '"example":"归档时每次都要展开运行详情才能找到材料",'
                '"proposal":"在运行列表显示材料数量"}', action_schema("suggest")),
    "inbox": ('默认查工具建议。受托查看标注时用 inbox(kind="question",project="项目名")，按原 rev 核对。',
              schema(dict(id=TEXT, query=TEXT, kind=dict(type="string", enum=["question"]),
                          project=TEXT, target=TEXT, item=POSITIVE, page_only=dict(type="boolean"),
                          status=dict(type="string", enum=["全部", "待审", *DECISIONS, "待处理", "已撤下"])))),
}


def read_args(name, args, defaults):
    if name == "inbox" and "kind" not in args:
        ensure(set(args) <= {"id", "query", "status"} and args.get("status") not in ("待处理", "已撤下"),
               "INVALID_FIELD", '查询问题请指定 kind="question"')
    if name == "show":
        ensure(not ("image" in args and "file" in args) and
               ("file" in args or not args.keys() & {"offset", "limit"}), "INVALID_FIELD", "请检查取图或取数参数")
    props = TOOLS[name][1]["properties"]
    ensure(set(args) <= props.keys(), "INVALID_FIELD", "存在未开放的查询字段")
    ensure(set(TOOLS[name][1]["required"]) <= args.keys(), "INVALID_FIELD", "缺少查询字段")
    for key, val in args.items():
        spec = props[key]
        matches = ((isinstance(val, str) and len(val) <= 500) if spec["type"] == "string"
                   else type(val) is bool if spec["type"] == "boolean"
                   else type(val) is int and val >= spec["minimum"])
        ensure(matches and ("enum" not in spec or val in spec["enum"]), "INVALID_FIELD", f"{key} 无效")
    return SimpleNamespace(**(defaults | args))


CHECK_TIMEOUT = 30
CHECK_LIMIT = 64 * 1024


def local_checks():
    path = rb.data_dir() / "environment-checks.local.json"
    try:
        if path.is_symlink():
            raise ValueError
        if not path.exists():
            return {}
        if not path.is_file() or path.stat().st_size > BODY_LIMIT:
            raise ValueError
        config = rb.parse_json(rb.read(path))
        if not isinstance(config, dict) or not all(re.fullmatch(r"A[0-9]{3,}", k) for k in config):
            raise ValueError
        return config
    except (OSError, ValueError, RecursionError):
        raise Rejected("INVALID_FIELD", "本机环境检查配置无法读取，请库主核对") from None


def web_checks():
    try:
        return set(local_checks())
    except Rejected:
        # A damaged file must not break browsing or silently choose another method.
        return None


def check_binding(box, req):
    ensure(set(req) == {"op", "target", "rev"} and isinstance(req["target"], str)
           and type(req["rev"]) is int, "INVALID_FIELD", "仅接受环境编号和修订号")
    row = box.target(req, r"A[0-9]{3,}")
    ensure(rb.value(row["sections"][0], "类型") == "环境", "INVALID_FIELD", "只能检查正式环境")
    config = local_checks()
    ensure(req["target"] in config, "INVALID_STATE", "该环境未绑定本机检查")
    item = config[req["target"]]
    message = "本机绑定无效，请库主核对范围和固定程序"
    ensure(isinstance(item, dict) and set(item) == {"scope", "argv"}, "INVALID_FIELD", message)
    scope, argv = item["scope"], item["argv"]
    ensure(isinstance(scope, str) and scope.strip() and isinstance(argv, list) and argv
           and all(isinstance(v, str) and "\x00" not in v for v in argv), "INVALID_FIELD", message)
    for part in [scope, *argv]:
        rb.check_location(part)
        ensure(not re.search(r"(?i)(?:^|[\s-])(?:password|token|api[_-]?key|secret|authorization)(?:\s|[:=]|$)",
                             part), "INVALID_FIELD", message)
    program = Path(argv[0])
    ensure(program.is_absolute() and not argv[0].replace("\\", "/").startswith("//")
           and program.suffix.lower() not in (".cmd", ".bat"), "INVALID_FIELD", message)
    return row["title"], scope, tuple(argv)


def run_check(argv):
    """Read only bounded stdout. Never put the command or stderr in diagnostics."""
    failure = "本机检查程序不可用或执行失败，任务状态未确认"
    try:
        process = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL, shell=False, bufsize=0,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, ValueError):
        raise Rejected("INVALID_STATE", failure) from None
    output = bytearray()
    finished = Event()

    def collect():
        try:
            with process.stdout as stream:
                while len(output) <= CHECK_LIMIT:
                    chunk = stream.read(min(8192, CHECK_LIMIT + 1 - len(output)))
                    if not chunk:
                        process.wait()
                        break
                    output.extend(chunk)
        except OSError:
            output.clear()
        finally:
            finished.set()

    try:
        Thread(target=collect, daemon=True).start()
        ensure(finished.wait(CHECK_TIMEOUT), "INVALID_STATE", "本次检查超时，任务状态未确认")
        ensure(len(output) <= CHECK_LIMIT, "INVALID_STATE", "检查摘要超过 64 KiB")
        ensure(process.returncode == 0, "INVALID_STATE", failure)
        try:
            text = output.decode("utf-8").strip()
        except UnicodeDecodeError:
            raise Rejected("INVALID_STATE", "检查结果需要 UTF-8 文本") from None
        ensure(text, "INVALID_STATE", "检查未返回摘要，任务状态未确认")
        return text
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()


class App:
    def __init__(self):
        self.owner_cookie = secrets.token_urlsafe(32)
        self.pending = {}
        self.checking = set()
        self.lock = Lock()

    def tool(self, name, args):
        ensure(name in TOOLS, "FORBIDDEN", "未开放的 MCP 工具")
        ensure(isinstance(args, dict), "INVALID_FIELD", "arguments 需要对象")
        if name in ("submit", "suggest"):
            if name == "suggest":
                args = {"op": "suggest"} | args
            return rb.commit(name, args, source=f"mcp.{name}")
        box, _, _ = rb.load()
        if name == "describe":
            read_args(name, args, {})
            return rb.describe(box)
        if name == "list":
            return rb.list_records(box, read_args(name, args, dict(project=None, kind=None, query="", offset=0,
                                                                  limit=50, deleted=False)))
        if name == "show":
            query = read_args(name, args, dict(rev=None, markdown=False))
            if args.keys() & {"image", "file", "item"}:
                return rb.read_document(box, query)
            return rb.parse_json(rb.show(box, query, legacy=False))
        if args.get("kind") == "question":
            return questions.inbox(box, vars(read_args("inbox", args, {})))
        return {"suggestions": rb.inbox(box, read_args(name, args, dict(id=None, query="", status=None)))}

    def preview(self, raw):
        ensure(isinstance(raw, dict) and "actor" not in raw and "request_id" not in raw,
               "INVALID_FIELD", "页面操作只接受业务字段")
        req = dict(raw)
        box, _, _ = rb.load()
        if req.get("op") == "check_environment":
            binding = check_binding(box, req)
            title, scope, _ = binding
            label = req["target"] + " · " + title
            summary = {"检查范围": scope}
            impact = "本次只读查询，不修改实验或任务。请确认已获授权。"
            route = "check"
            req = (req, binding)
        elif req.get("op") == "dismiss_samples":
            ensure(set(req) == {"op"} and rb.starter_records(box), "INVALID_STATE", "当前没有示例数据")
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

    def confirm(self, token, skip=False):
        ensure(isinstance(token, str), "INVALID_FIELD", "需要确认标记")
        with self.lock:
            pending = self.pending.get(token)
            ensure(pending and pending[0] > monotonic(), "FORBIDDEN", "确认已过期，请重新预览")
            _, route, req = pending
            ensure(type(skip) is bool and (not skip or route == "owner"),
                   "INVALID_FIELD", "确认参数无效")
            if route == "samples":
                ensure(rb.starter_records(rb.load()[0]), "INVALID_STATE", "当前没有示例数据")
                rb.atomic(rb.data_dir() / rb.SAMPLES_DISMISSED, "dismissed\n")
                del self.pending[token]
                return dict(ok=True)
            if route == "check":
                del self.pending[token]
                req, binding = req
                target = req["target"]
                ensure(target not in self.checking, "INVALID_STATE", "该环境正在检查，请勿重复启动")
                self.checking.add(target)
        if route == "owner":
            try:
                return rb.commit("owner", dict(req, skip_autocheck=skip), lambda: True, source="web.owner")
            except autocheck.Blocked as exc:
                # A review retry never extends the owner's preview authorization.
                info = exc.response["autocheck"]
                remaining = max(0, int(pending[0] - monotonic()))
                if info["can_skip"]:
                    info.update(can_skip=remaining > 0, skip_seconds=remaining,
                                retry=f"本次确认剩余 {remaining} 秒，过期后请重新预览。")
                raise
        try:
            current = check_binding(rb.load()[0], req)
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
                    capabilities={"tools": {}}, serverInfo=dict(name="research-box", version=rb.VERSION)))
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
    blocks = []
    if isinstance(result, tuple):
        result, image = result
        blocks.append(dict(type="image", mimeType=result["mime"], data=base64.b64encode(image).decode("ascii")))
    return dict(reply, result=dict(content=[dict(type="text", text=rb.dump(result)), *blocks],
                structuredContent=result, isError=result.get("ok") is False))


def parse_message(raw, path):
    if len(raw) <= BODY_LIMIT:
        return rb.parse_json(raw.decode("utf-8"))
    error = Rejected("INVALID_FIELD", "一般请求及报告正文以外的字段限制为 128 KiB")
    if path not in ("/mcp", "/api/submit") or len(raw) > WIRE_LIMIT:
        raise error
    try:
        message = rb.parse_json(raw.decode("utf-8"))
        request = message
        if path == "/mcp":
            params = message["params"]
            if message["method"] != "tools/call" or params["name"] != "submit":
                raise error
            request = params["arguments"]
        if request["op"] != "report" or not isinstance(request["markdown"], str):
            raise error
        text = request.pop("markdown")
        envelope_size = len(rb.dump(message).encode("utf-8"))
        request["markdown"] = text
        size = len(text.encode("utf-8"))
    except (KeyError, TypeError, ValueError, RecursionError):
        raise error from None
    ensure(envelope_size <= BODY_LIMIT, "INVALID_FIELD", str(error))
    ensure(size <= MIB, "INVALID_FIELD", "报告 Markdown 不能超过 1 MiB", field="markdown")
    return message


def serve_stdio():
    """Reserve stdout for newline-delimited MCP messages."""
    app = App()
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
            response = rpc(app, message)
        if response is not None:
            try:
                stdout.write((rb.dump(response).replace("\u2028", "\\u2028").replace("\u2029", "\\u2029") + "\n").encode("utf-8", errors="backslashreplace"))
                stdout.flush()
            except BrokenPipeError:
                return


def skill_archive():
    root = rb.settings.ROOT / "skills/research-box"
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name in rb.SKILL_FILES:
            path = root / name
            ensure(path.resolve() == path and path.is_file(), "STORE_CONFLICT", "官方 Skill 文件缺失或被重定向")
            archive.write(path, "research-box/" + name)
    return out.getvalue()


def connection_document(name, port):
    template = rb.read(rb.settings.ROOT / "src/web" / name)
    return template.replace("@@ORIGIN@@", f"http://127.0.0.1:{port}").replace("@@VERSION@@", rb.VERSION)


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

    def emit(self, status, content=b"", content_type="application/json; charset=utf-8", cookie=False, filename=None):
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
        if filename:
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
                self.emit(200, skill_archive(), "application/zip", filename=f"research-box-skill-v{rb.VERSION}.zip")
            elif path in CONNECT_FILES:
                name, media, download = CONNECT_FILES[path]
                content = connection_document(name, self.server.server_port)
                self.emit(200, content, media + "; charset=utf-8", filename=download)
            elif path == "/":
                self.emit(200, rb.reader(rb.load()[0], web=True, checks=web_checks()), "text/html; charset=utf-8", cookie=True)
            elif path == "/echarts.min.js":
                library = rb.settings.ROOT / "src/web/vendor/echarts.min.js"
                if not library.is_file():
                    self.emit(404, "ECharts unavailable", "text/plain")
                    return
                self.emit(200, library.read_bytes(), "text/javascript; charset=utf-8")
            elif path == "/ui.js":
                web = rb.settings.ROOT / "src/web"
                script = rb.read(web / "web.js")
                for module in ("editor", "autocheck", "questions"):
                    script = script.replace(f"/*{module.upper()}*/", rb.read(web / (module + ".js")))
                charts = [web / (name + ".js") for name in installed(web)]
                if (web / "charts.js").is_file():
                    charts.insert(0, web / "charts.js")
                script = script.replace("/*CHARTS*/", "\n".join(rb.read(p) for p in charts))
                self.emit(200, script, "text/javascript; charset=utf-8")
            elif path == "/api/data":
                self.emit(200, rb.reader_data(rb.load()[0], web=True, checks=web_checks()))
            elif path in ("/api/document", "/api/image", "/api/file"):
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
                result = rb.read_document(rb.load()[0], read_args("show", fields, {}), raw=path == "/api/file",
                                          include_attachment=path == "/api/document")
                if path == "/api/file":
                    self.emit(200, result, "application/json", filename=quote(fields["file"].split("/")[-1]))
                elif path == "/api/image":
                    meta, content = result
                    self.emit(200, content, meta["mime"])
                else:
                    self.emit(200, result)
            elif path == "/api/markdown":
                args = parse_qs(target.query)
                ident = args.get("id", [""])[0]
                box, _, _ = rb.load()
                if "rev" in args:
                    rev = args["rev"][0]
                    ensure(rev.isascii() and rev.isdigit() and len(rev) <= 12, "INVALID_FIELD", "修订号无效")
                    document = args.get("document") == ["1"]
                    content = rb.show(box, SimpleNamespace(id=ident, rev=int(rev), markdown=not document))
                    if document:
                        content = rb.parse_json(content)["markdown"]
                    self.emit(200, content, "text/plain; charset=utf-8")
                    return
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
            req = self.body(path)
            if path == "/mcp":
                version = self.headers.get("MCP-Protocol-Version")
                ensure(version is None or version in PROTOCOLS, "INVALID_FIELD", "MCP 协议版本不支持")
                out = rpc(self.app, req)
                self.emit(202 if out is None else 200, b"" if out is None else out)
            elif path == "/api/owner/pin":
                self.emit(200, rb.set_pin(req))
            elif path == "/api/submit":
                ensure(isinstance(req, dict) and req.get("op") in ("edit", "delete", "restore", "run", "report"),
                       "FORBIDDEN", "不支持此操作")
                ensure(not req.keys() & {"images", "files", "save"} and
                       not (isinstance(req.get("changes"), dict) and req["changes"].keys() & {"images", "files"}),
                       "FORBIDDEN", "网页编辑不接受本机文件路径")
                if req["op"] == "report":
                    ensure("item" in req and "markdown" in req and "location" not in req,
                           "FORBIDDEN", "网页只支持修订报告正文")
                self.emit(200, rb.commit("submit", req, source="web.submit"))
            elif path == "/api/owner/questions/list":
                ensure(isinstance(req, dict), "INVALID_FIELD", "需要问题查询参数")
                self.emit(200, self.app.tool("inbox", dict(req, kind="question")))
            elif path in ("/api/owner/questions/add", "/api/owner/questions/remove"):
                self.emit(200, questions.change(path.rsplit("/", 1)[1], req))
            elif path == "/api/owner/autocheck/read":
                ensure(req == {}, "INVALID_FIELD", "读取设置不需要参数")
                self.emit(200, autocheck.settings(rb.data_dir()))
            elif path == "/api/owner/autocheck/models/add":
                with rb.locked():
                    saved = autocheck.add_model(rb.data_dir(), req, rb.atomic)
                self.emit(200, saved)
            elif path == "/api/owner/autocheck/save":
                ensure(isinstance(req, dict), "INVALID_FIELD", "需要设置对象")
                with rb.locked():
                    saved = autocheck.settings(rb.data_dir(), req, rb.atomic)
                self.emit(200, saved)
            elif path == "/api/owner/preview":
                self.emit(200, self.app.preview(req))
            elif path == "/api/owner/confirm":
                ensure(isinstance(req, dict) and set(req) in ({"token"}, {"token", "skip_autocheck"}), "INVALID_FIELD", "确认参数无效")
                self.emit(200, self.app.confirm(req["token"], req.get("skip_autocheck", False)))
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
        port = rb.settings.current(rb.settings.ROOT).port
    server = Server(("127.0.0.1", port), Handler)
    server.app = App()
    return server


def main(open_browser=False):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--port", type=int)
    mode.add_argument("--stdio", action="store_true", help="run MCP on stdin/stdout for a local Harness")
    parser.add_argument("--open", action="store_true")
    args = parser.parse_args()
    rb.data_dir()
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
