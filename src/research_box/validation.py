"""Admission rules for format 2. Format 1 remains in admission.py for replay."""
from datetime import date, datetime
import json
import math
import re
from pathlib import PureWindowsPath
from urllib.parse import urlsplit

from .admission import LIMIT, norm, require

RECORD_ID = r"[EAK][0-9]{3,}"
RUN_ID = r"E[0-9]{3,}/R[1-9][0-9]*"
REF = re.compile(rf"@({RUN_ID}|{RECORD_ID})(?![\w/])", re.ASCII)
ROLES = ("代码", "环境", "数据", "模型", "测试集", "评测方法", "上次运行", "其他")
DECISIONS = ("采纳", "暂缓", "不采纳")
SUBMIT_TYPES = ("document", "report", "image", "audio", "script", "other")
ATTACHMENT_TYPES = (*SUBMIT_TYPES, "skill")
SKILL_ACTIONS = ("attach_skill", "update_skill", "withdraw_skill")
EDIT_FIELDS = {
    "E": ("attachments", "markdown", "images", "files", "body", "title", "purpose", "handoff", "occurred_at"),
    "R": ("attachments", "parent", "parent_rev", "markdown", "images", "files", "body", "title", "occurred_at", "actor", "state", "inputs", "method", "result"),
    "A": ("attachments", "markdown", "images", "files", "body", "title", "kind", "purpose", "version", "origin", "source", "location", "locations"),
}
CLEARABLE = ("purpose", "handoff", "method", "result", "version", "occurred_at", "source", "origin", "body")
SCHEMAS = {
    "submit": {
        "experiment": ("project", "markdown images files title purpose handoff body occurred_at"),
        "asset": ("kind", "project locations location markdown images files title purpose version body origin source"),
        "location": ("target rev location", "name description"),
        "run": ("target rev", "markdown images files title inputs method state result handoff body occurred_at"),
        "edit": ("target rev changes", ""),
        "delete": ("target rev", ""),
        "restore": ("target rev", ""),
        "update": ("target rev", "markdown images files state result handoff inputs method body"),
        "handoff": ("target rev handoff", ""),
        "report": ("target rev", "item title location summary save markdown images files"),
        "attach": ("target rev name type location", "description path save"),
    },
    "suggest": {"suggest": ("problem example proposal", "rule_id policy_rev")},
    "owner": {
        "project": ("project", ""),
        "attach_skill": ("target rev name location", "description path"),
        "update_skill": ("target rev item name location", "description path"),
        "withdraw_skill": ("target rev item", ""),
        "guide": ("target rev applies verify", "text source"),
        "withdraw_guide": ("target rev reason", ""),
        "decide": ("target rev decision", "reason"),
        "correct": ("target rev statement basis", ""),
    },
}
LIMITS = LIMIT | {"request_id": 100, "text": 4000, "ref": 32, "role": 12, "name": 80}
MENTION_FIELDS = {
    "purpose", "handoff", "method", "result", "summary", "description", "applies", "verify", "text", "statement",
}
MENTION_LABELS = {"目的", "交接", "用途", "做法", "结果"}


def number(v):
    try:
        return type(v) in (int, float) and math.isfinite(v)
    except OverflowError:
        return False


def decode_chart(content, path):
    try:
        return parse_json(content.decode("utf-8"))
    except (ValueError, RecursionError):
        raise Rejected("INVALID_FIELD", f"{path} 需要 UTF-8 严格 JSON，不能有重复键或非有限数", field="files." + path) from None


def parse_json(raw):
    def unique(pairs):
        require(len(dict(pairs)) == len(pairs), "JSON 中有重名字段")
        return dict(pairs)
    def reject_constant(token):
        raise ValueError("不是有效 JSON 数值 " + token)
    return json.loads(raw, object_pairs_hook=unique, parse_constant=reject_constant)


class Rejected(ValueError):
    def __init__(self, code, message, **details):
        super().__init__(message)
        self.error = dict(code=code, message=message, **details)


def ensure(condition, code, message, **details):
    if not condition:
        raise Rejected(code, message, **details)


def check_body(text, field="body"):
    ensure(isinstance(text, str) and text.strip() and not re.search(
        r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff]", text),
        "INVALID_FIELD", "正文需要非空文本，不含非法控制字符", field=field)


DOCUMENT_FIELDS = {"title", "purpose", "handoff", "body", "method", "result"}
CREATIONS = {"experiment", "asset", "run"}


def heading(source):
    for index, line in outside_code(source, numbered=True):
        match = re.match(r"^ {0,3}#\s+(.+?)\s*$", line)
        if match:
            return index, match.start(1), re.sub(r"\s+#+$", "", match[1]).strip() or match[1]
    return None


def document_title(source):
    found = heading(source)
    if found:
        return found[2]
    lines = [line for line in outside_code(source) if line.strip()]
    return (lines or source.strip().splitlines())[0].strip()


def rename_document(source, title):
    short("title", title)
    found = heading(source)
    if found:
        index, start, old = found
        parts = re.split(r"(\r\n|\r|\n)", source)
        line = parts[2 * index]
        parts[2 * index] = line[:start] + title + line[start + len(old):]
        updated = "".join(parts)
    else:
        newline = re.search(r"\r\n|\r|\n", source)
        updated = "# " + title + (newline[0] if newline else "\n") * 2 + source
    ensure(document_title(updated) == title, "INVALID_FIELD", "标题无法原样保存，请使用单行标题")
    return updated


def document_fields(fields):
    if "markdown" not in fields:
        return fields
    check_body(fields["markdown"], "markdown")
    ensure(not fields.keys() & DOCUMENT_FIELDS, "INVALID_FIELD", "markdown 与旧内容字段不能同时提交")
    title = document_title(fields["markdown"])
    # The directory label is bounded. The document itself is never trimmed.
    label = "".join(c if c.isprintable() else " " for c in title).strip()
    return dict(fields, title=label[:LIMITS["title"]].strip() or "未命名")


def set_body(section, fields):
    if "markdown" in fields:
        section["markdown"] = fields["markdown"]
        section.pop("body_text", None)
    if "markdown" in section:
        section["body"] = "\n".join(line for line in section["body"].splitlines()
                                    if not line.startswith(("- 目的：", "- 交接：", "- 做法：", "- 结果：", "- 用途：")))
    if "body" in fields:
        if fields["body"] is None:
            section.pop("body_text", None)
        else:
            section["body_text"] = fields["body"]


def short(name, value):
    limit = LIMITS.get(name, 500)
    ensure(isinstance(value, str) and 0 < len(value) <= limit and value == value.strip(),
           "INVALID_FIELD", f"{name} 需要 1–{limit} 个字符，首尾不留空白", field=name)
    ensure(all(c.isprintable() or (name == "text" and c == "\n") for c in value),
           "INVALID_FIELD", f"{name} 含换行或控制字符", field=name)
    return value


def positive(name, value):
    ensure(type(value) is int and value > 0, "INVALID_FIELD", f"{name} 必须是正整数", field=name)


def outside_code(text, numbered=False):
    fence = None
    for index, line in enumerate(text.replace("\r\n", "\n").replace("\r", "\n").split("\n")):
        if fence:
            if re.fullmatch(r" {0,3}" + fence[0] + "{" + str(len(fence)) + r",}[ \t]*", line):
                fence = None
        elif match := re.match(r"^ {0,3}(\x60{3,}|~{3,})", line):
            fence = match[1]
        elif not line.startswith(("    ", "\t")):
            yield (index, line) if numbered else line


def mentions(text):
    if "@" not in text:
        return
    plain = "\n".join(outside_code(text))
    yield from REF.findall(re.sub(r"(?<!\x60)(\x60+)(?!\x60).*?(?<!\x60)\1(?!\x60)", "", plain, flags=re.S))


def check_place_fields(fields):
    ensure(not fields.keys() & {"status", "basis"}, "INVALID_FIELD",
           "位置核验已取消，请把实际情况写入 description")


def validate(channel, req):
    ensure(isinstance(req, dict), "INVALID_FIELD", "请提交一个 JSON 对象")
    op = req.get("op")
    schema = SCHEMAS[channel]
    ensure(isinstance(op, str), "INVALID_FIELD", "op 必须是动作名", field="op")
    if op == "skill":
        raise Rejected("FORBIDDEN", "独立 K 已停用，库主可在资产上发布操作说明")
    if op in SCHEMAS["owner"] and channel != "owner":
        raise Rejected("FORBIDDEN", "该动作仅允许库主入口")
    ensure(op in schema, "INVALID_FIELD", "该入口可用动作：" + "、".join(schema), field="op")
    if op in ("location", "asset"):
        check_place_fields(req)
    required, optional = schema[op]
    required = set(required.split()) | {"op", "request_id"}
    if op in CREATIONS and "markdown" not in req:
        required.add("title")
    unknown = req.keys() - required - set(optional.split()) - {"actor"}
    missing = required - req.keys()
    ensure(not (unknown or missing), "INVALID_FIELD", f"缺少 {sorted(missing)}，未开放 {sorted(unknown)}",
           missing_fields=sorted(missing), unknown_fields=sorted(unknown))
    for name, value in req.items():
        if name in ("rev", "item", "policy_rev"):
            positive(name, value)
        elif name == "rule_id":
            ensure(isinstance(value, str) and re.fullmatch(r"AC[0-9]{2,6}", value),
                   "INVALID_FIELD", "规则编号示例 AC03", field=name)
        elif name == "save":
            ensure(type(value) is bool, "INVALID_FIELD", "save 需要布尔值")
        elif name in ("images", "files"):
            check_files(name, value)
        elif name in ("body", "markdown"):
            check_body(value, name)
        elif name == "changes":
            ensure(isinstance(value, dict) and value, "INVALID_FIELD", "changes 需要非空对象", field=name)
        elif name in ("inputs", "locations"):
            ensure(isinstance(value, list), "INVALID_FIELD",
                   LOCATION_HINT if name == "locations" else "inputs 必须是数组", field=name)
        elif name == "location" and op in ("asset", "location"):
            address(value)
        else:
            short(name, value)
    if "project" in req:
        project = req["project"]
        canonical = norm(project)
        ensure(re.fullmatch(r"[\w-][\w .-]*", project) and not project.endswith(".")
               and not re.match(r"^(con|prn|aux|nul|com[0-9]|lpt[0-9])(?:\.|$)", canonical, re.I),
               "INVALID_FIELD", "项目名必须是安全的本地目录名", field="project")
    if "occurred_at" in req:
        check_date(req["occurred_at"])
    return op


def check_files(name, images):
    ensure(isinstance(images, dict) and images, "INVALID_FIELD", f"{name} 需要非空的相对名到本机文件映射", field=name)
    for path, source in images.items():
        short("image", path)
        short("location", source)
        check_location(source)


START_HINT = ("occurred_at 为开始时间。可填 2026-04-09、未知，或到秒且带时区的 "
              "2026-04-09T13:25:46+08:00、2026-04-09T05:25:46Z。"
              "截去小数秒，无时区只填确知日期，新建及补录 R 必填顶层 occurred_at，日期无法确认填未知，E 选填，编辑用 null 清空。")


def check_start(value, *, run=False):
    """Current admission only. Do not tighten the replay parser below."""
    pattern = r"[0-9]{4}-[0-9]{2}-[0-9]{2}(?:T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9]))?"
    if value == "未知":
        return
    try:
        if not isinstance(value, str) or not re.fullmatch(pattern, value):
            raise ValueError
        datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        hint = ("运行尚未登记。请填写实际开始时间 occurred_at，例如 2026-04-09T13:25:46+08:00。"
                "只知日期填 2026-04-09，无法确认填「未知」。核对父实验版本后换新请求号补交记录，不要重新启动任务。")
        raise Rejected("INVALID_FIELD", hint if run else START_HINT, field="occurred_at") from None


def check_date(occurred):
    if occurred != "未知":
        try:
            if len(occurred) == 10:
                date.fromisoformat(occurred)
            else:
                stamp = occurred[:-1] + "+00:00" if occurred.endswith("Z") else occurred
                datetime.fromisoformat(stamp)
            valid_date = bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}(?:[T ][\d:+.Z-]+)?", occurred))
        except ValueError:
            valid_date = False
        ensure(valid_date, "INVALID_FIELD", "occurred_at 请填写 ISO 日期、时间或未知", field="occurred_at")


def check_location(location, skill=False):
    ensure(not re.search(r"(?i)(?:[?&](?:[\w.-]*(?:signature|token|credential)|sig|api[_-]?key|password)=|"
                         r"://[^/?#\s]*:[^/?#\s]*@|https?://[^/?#\s]*@)", location),
           "INVALID_FIELD", "位置不能包含凭据或签名链接", field="location")
    if not skill:
        return
    valid = not location.startswith("-") and "::" not in location
    if "://" in location:
        try:
            url = urlsplit(location)
            valid = (url.scheme in {"https", "http", "git", "ssh", "file"}
                     and (url.hostname or url.scheme == "file") and url.path.strip("/")
                     and not url.query and not url.fragment and not re.search(r"\s", location)
                     and url.port != 0)
        except ValueError:
            valid = False
    elif ":" in location and not PureWindowsPath(location).drive:
        valid = valid and re.fullmatch(r"(?:[\w.-]+@)?[\w.-]+:[^:\s].*", location)
    ensure(valid, "INVALID_FIELD", "请填写 Git 仓库地址或本地路径", field="location")


LOCATION_HINT = '每个位置单独一项，例如 "locations":[{"location":"lab-a:/data"},{"location":"lab-b:/data"}]'
LOCATION_GUIDE = ("每处一项，首项为日常维护的主位置，其余为副本。远程写清机器或平台，共享目录写清存储或工作区。"
                  "name 为简称，description 记录来源、加工、缺失或未回传改动，不确定时注明。同步前先核对差异和授权。"
                  "环境仅登记访问入口，可为空，不分主副。")


def address(text):
    try:
        return short("location", text)
    except Rejected as exc:
        raise Rejected("INVALID_FIELD", f"{exc}。{LOCATION_HINT}", field="location") from None
