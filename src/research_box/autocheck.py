"""Write-time model review. No ledger access, no background tasks."""
from dataclasses import dataclass
import hashlib
import http.client
import json
import os
import re
import ssl
import time
from urllib.parse import urlsplit

from . import local_key, review_log, report_files, audio
from .catalogue import report_at, value
from .validation import Rejected, ensure, parse_json, heading, document_title, DOCUMENT_FIELDS

POLICY = "autocheck-policy.json"
FALLBACK = "autocheck-fallback.local.json"
MODELS = "autocheck-models.local.json"
RETRIES = ".autocheck-retries.json"
TTL = 1800
MAX_CONTEXT = 2 * 1024 * 1024
SCOPES = ("实验标题", "实验正文", "运行标题", "运行正文", "运行输入", "资产标题", "资产正文", "报告", "其他")
DEFAULTS = (
    "同一次运行明确写明尚未开始却标为完成时指出冲突。任务结束不代表效果达标。",
    "正文明确说实际使用的模型或测试集与登记的输入冲突时指出。不要从计划或缺失信息猜测。",
    "指出把部分样本结果写成全量结论的情况。允许定性观察、失败和没有指标的记录。",
    "只检查本次运行。正文明确说实际使用了某项代码、数据、模型、测试集或评测方法，实际输入中却没有相应引用或说明时，指出原文并提醒登记。计划、对照背景、未使用、明确缺失和仅在讨论中提及的材料除外。不要要求每次都填齐所有角色。",
    "本次实际依赖可变代码或多版本材料，现有信息无法定位所用版本时，提示补充 commit、改动、具体副本或 checkpoint 等已知依据。材料已唯一明确、已说明无法核实或缺补丁时不要重复要求。不得猜测版本或要求远程核验。",
)
PROMPT = review_log.PROMPT


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def digest(obj):
    return hashlib.sha256(encode(obj)).hexdigest()


def local(path):
    if path.is_symlink() or path.resolve() != path or path.stat().st_size > 1024 * 1024:
        raise ValueError
    return parse_json(path.read_text(encoding="utf-8-sig"))


EFFORTS = ("none", "minimal", "low", "medium", "high", "xhigh")
ALIAS = re.compile(r"[\w.-]{1,80}")


def models(base):
    try:
        items = local(base / MODELS)
    except (ValueError, OSError, RecursionError):
        return {}
    if not isinstance(items, dict):
        return {}
    return {k: v for k, v in items.items() if ALIAS.fullmatch(k)}


def key_scope(config):
    return encode(["research-box/autocheck/v1", config["url"], config["model"]])


def binding(config, *, validate_only=False):
    if not isinstance(config, dict) or config.keys() - {"url", "model", "key_env", "timeout", "key_dpapi", "reasoning_effort"}:
        return None
    try:
        if "reasoning_effort" in config and config["reasoning_effort"] not in EFFORTS:
            return None
        raw = config["url"]
        if not isinstance(raw, str) or re.search(r"[\x00-\x20?#\\\x7f]", raw):
            return None
        url = urlsplit(raw)
        if url.scheme not in ("http", "https") or not url.hostname or not url.path or url.port == 0:
            return None
        if url.username is not None or url.netloc.endswith(":"):
            return None
        if ":" in url.hostname:
            # urlsplit checks the IPv6 literal; reject extra text after the bracket.
            if not re.fullmatch(r"\[[0-9A-Fa-f:.]+\](?::[0-9]+)?", url.netloc):
                return None
        elif not re.fullmatch(r"[\w.-]+(?::[0-9]+)?", url.netloc) or ".." in url.hostname or url.hostname.startswith("."):
            return None
        model = config["model"]
        timeout = config.get("timeout", 20)
        if not isinstance(model, str) or not model.strip() or type(timeout) not in (float, int) or not 0 < timeout <= 120:
            return None
        env = config.get("key_env")
        if env is not None and not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", env):
            return None
        if "key_dpapi" in config:
            if "key_env" in config or not isinstance(config["key_dpapi"], str) or not config["key_dpapi"]:
                return None
        if validate_only:
            return True
        key = os.environ.get(env) if env else None
        if "key_dpapi" in config:
            key = local_key.reveal(config["key_dpapi"], key_scope(config))
            if not key:
                return None
        if env and not key:
            return None
        result = dict(url=config["url"], model=model, timeout=timeout, key=key)
        if "reasoning_effort" in config:
            result["reasoning_effort"] = config["reasoning_effort"]
        return result
    except (KeyError, TypeError, ValueError, AttributeError, OSError):
        return None


def draft_model(req):
    ensure(isinstance(req, dict) and {"url", "model"} <= req.keys()
           and not req.keys() - {"alias", "url", "model", "timeout", "use_token", "api_key", "reasoning_effort"}
           and type(req.get("use_token", False)) is bool, "INVALID_FIELD", "请核对模型连接字段")
    config = dict(url=req["url"], model=req["model"], timeout=req.get("timeout", 20))
    effort = req.get("reasoning_effort", "")
    ensure(effort in ("", *EFFORTS), "INVALID_FIELD", "请选择有效的推理强度")
    if effort:
        config["reasoning_effort"] = effort
    ensure(binding(config) and urlsplit(config["url"]).path != "/", "INVALID_FIELD",
           "请填写完整的 HTTP(S) 接口地址和模型名，超时须大于 0 且不超过 120 秒。地址不能包含凭据、查询参数或片段。")
    key = req.get("api_key", "")
    ensure(isinstance(key, str) and re.fullmatch(r"[!-~]{0,4096}", key) and not (key and req.get("use_token")),
           "INVALID_FIELD", "API Key 仅支持无空格的可打印 ASCII 字符，不能同时选择环境变量")
    if req.get("use_token"):
        config["key_env"] = "RB_REVIEW_TOKEN"
        ensure(binding(config), "INVALID_FIELD", "请设置 RB_REVIEW_TOKEN 并重启 WebUI 和 stdio 服务")
    return config, key


def public_model(alias, config):
    connection = binding(config)
    entry = dict(alias=alias, available=bool(connection))
    if isinstance(config, dict) and config.get("reasoning_effort") in EFFORTS:
        entry["reasoning_effort"] = config["reasoning_effort"]
    return entry


MODEL_ERROR = "无法安全更新本机模型文件，请检查格式和写入权限"


def model_items(path):
    try:
        ensure(not path.is_symlink() and path.resolve() == path, "AUTOCHECK_CONFIG", MODEL_ERROR)
        items = local(path) if path.exists() else {}
        ensure(isinstance(items, dict) and all(ALIAS.fullmatch(k) and binding(v, validate_only=True)
                                               for k, v in items.items()), "AUTOCHECK_CONFIG", MODEL_ERROR)
        return items, str(path.stat().st_mtime_ns) if items else ""
    except (OSError, ValueError, RecursionError):
        raise Rejected("AUTOCHECK_CONFIG", MODEL_ERROR) from None


def save_models(path, items, write):
    try:
        encoded = encode(items)
        ensure(len(encoded) <= 1024 * 1024, "AUTOCHECK_CONFIG", MODEL_ERROR)
        write(path, encoded)
    except (OSError, ValueError, RecursionError):
        raise Rejected("AUTOCHECK_CONFIG", MODEL_ERROR) from None


def protect_key(config, key):
    try:
        config["key_dpapi"] = local_key.protect(key, key_scope(config))
    except (OSError, ValueError):
        raise Rejected("AUTOCHECK_CONFIG", "当前账户无法使用 Windows 加密保存，请检查系统或改用环境变量") from None


def add_model(base, req, write, *, update_effort=False):
    """Add a connection or handle the legacy effort-only update."""
    ensure(isinstance(req, dict) and isinstance(req.get("alias"), str) and ALIAS.fullmatch(req["alias"]),
           "INVALID_FIELD", "请核对模型别名")
    alias = req["alias"]
    if update_effort:
        ensure(set(req) == {"alias", "previous", "reasoning_effort"} and req["reasoning_effort"] in ("", *EFFORTS),
               "INVALID_FIELD", "请核对推理强度")
    else:
        config, key = draft_model(req)
    path = base / MODELS
    items, _ = model_items(path)
    if update_effort:
        config = items.get(alias)
        ensure(config and config.get("reasoning_effort", "") == req["previous"], "REV_CONFLICT",
               "模型设置已变化，请重新打开设置")
        if req["reasoning_effort"]:
            config["reasoning_effort"] = req["reasoning_effort"]
        else:
            config.pop("reasoning_effort", None)
    elif alias in items:
        existing = {"timeout": 20, **items[alias]}
        if key and "key_dpapi" in existing:
            # DPAPI uses randomized ciphertext. Compare the existing binding on retry.
            if (binding(existing) or {}).get("key") == key:
                config["key_dpapi"] = existing["key_dpapi"]
        ensure(existing == config, "INVALID_FIELD", "别名已占用，请换别名")
        return public_model(alias, config)
    else:
        policy = policy_at(base)
        ensure(policy["mode"] == "off" or policy["model"] != alias, "INVALID_STATE", "请先关闭检查再配置同名模型")
        if key:
            protect_key(config, key)
        items[alias] = config
    save_models(path, items, write)
    return public_model(alias, config)


def read_model(base, req):
    ensure(isinstance(req, dict) and set(req) == {"alias"} and isinstance(req["alias"], str),
           "INVALID_FIELD", "请指定模型别名")
    items, revision = model_items(base / MODELS)
    old = items.get(req["alias"])
    ensure(old, "UNKNOWN_REF", "未找到该模型")
    auth = "stored" if "key_dpapi" in old else "env" if old.get("key_env") else "none"
    return dict(alias=req["alias"], revision=revision, auth=auth, url=old["url"], model=old["model"],
                timeout=old.get("timeout", 20), reasoning_effort=old.get("reasoning_effort", ""))


def edited_model(base, req):
    """Resolve a complete draft under lock. The result is private to save/test."""
    required = {"alias", "revision", "url", "model", "timeout", "reasoning_effort"}
    ensure(isinstance(req, dict) and required <= req.keys() <= required | {"api_key", "confirm_reuse"}
           and isinstance(req["alias"], str) and type(req.get("confirm_reuse", False)) is bool,
           "INVALID_FIELD", "请核对模型编辑字段")
    items, revision = model_items(base / MODELS)
    old = items.get(req["alias"])
    ensure(old and req["revision"] == revision, "REV_CONFLICT", "模型设置已变化，请重新打开编辑")
    config, key = draft_model({k: v for k, v in req.items() if k not in ("revision", "confirm_reuse")})
    if not key and (old.get("key_env") or "key_dpapi" in old):
        ensure(old["url"] == config["url"] or req.get("confirm_reuse"), "INVALID_FIELD",
               "变更接口地址时请确认是否沿用原凭据")
        if old.get("key_env"):
            config["key_env"] = old["key_env"]
        elif key_scope(old) == key_scope(config):
            config["key_dpapi"] = old["key_dpapi"]
        else:
            key = (binding(old) or {}).get("key")
            ensure(key, "AUTOCHECK_CONFIG", "无法读取原密钥，请使用原账户或填写新密钥")
    return items, config, key


def update_model(base, req, write):
    items, config, key = edited_model(base, req)
    if key:
        protect_key(config, key)
    ensure(binding(config), "AUTOCHECK_CONFIG", "连接认证不可用，请核对环境变量或填写新密钥")
    items[req["alias"]] = config
    save_models(base / MODELS, items, write)
    return public_model(req["alias"], config)


def valid(ok):
    ensure(ok, "INVALID_FIELD", "请核对 AutoCheck 档位、模型和规则。已有规则的编号不能修改。")


def validate(policy, prior=None):
    valid(isinstance(policy, dict))
    # Only persisted policies may supply the allocation counter, never a settings request.
    last = policy.pop("last_rule_number", 0) if prior is None else prior.get("last_rule_number", 0)
    valid(type(last) is int and 0 <= last <= 999999)
    valid(set(policy) == {"policy_rev", "mode", "model", "rules"})
    valid(type(policy["policy_rev"]) is int and policy["policy_rev"] > 0)
    valid(policy["mode"] in ("off", "advisory", "required") and isinstance(policy["model"], str)
          and re.fullmatch(r"[\w.-]{0,80}", policy["model"]))
    rules = policy["rules"]
    valid(isinstance(rules, list) and len(rules) <= 100)
    known = {r["id"]:r for r in prior["rules"]} if prior else {}
    number = max(last, max((int(k[2:]) for k in known), default=0))
    seen = set()
    for r in rules:
        valid(isinstance(r, dict) and type(r.get("enabled")) is bool
              and isinstance(r.get("text"), str) and r["text"].strip() and len(r["text"]) <= 2000)
        if prior and "id" not in r:
            number += 1
            r["id"] = f"AC{number:02d}"
        elif prior:
            valid(isinstance(r["id"], str) and r["id"] in known)
        valid(set(r)-{"scope"} == {"enabled", "text", "id"} and isinstance(r["id"], str)
              and re.fullmatch(r"AC[0-9]{2,6}", r["id"]) and r["id"] not in seen)
        # Older owners may edit text without sending scope. Reset explicitly with all nine.
        previous = known.get(r["id"], {})
        if "scope" in r or "scope" in previous:
            scope = r.get("scope", previous.get("scope"))
            ensure(isinstance(scope,list) and scope and all(k in SCOPES for k in scope)
                   and len(scope)==len(set(scope)), "INVALID_FIELD", "规则适用范围不能为空、重复或含未知选项")
            if len(scope)==len(SCOPES):
                r.pop("scope", None)
            else:
                r["scope"] = [k for k in SCOPES if k in scope]
        seen.add(r["id"])
    if number > max((int(k[2:]) for k in seen), default=0):
        policy["last_rule_number"] = number
    valid(len(encode(policy)) < 1024 * 1024)
    ensure(policy["mode"] == "off" or any(r["enabled"] for r in rules), "INVALID_FIELD",
           "建议或强制检查至少需要一条启用规则。要删除所有规则，请先选择「不检查」。")
    valid(policy["mode"] == "off" or policy["model"])
    return policy


def policy_at(base):
    try:
        return validate(local(base / POLICY))
    except FileNotFoundError:
        return dict(policy_rev=1, mode="off", model="", rules=[
            dict(id=f"AC{i:02d}", enabled=True, text=text) for i, text in enumerate(DEFAULTS, 1)])
    except (OSError, ValueError, RecursionError) as exc:
        reason = "无法读取" if isinstance(exc, OSError) else "内容或格式无效"
        if isinstance(exc, json.JSONDecodeError):
            reason = f"第 {exc.lineno} 行第 {exc.colno} 列 JSON 格式无效"
        elif isinstance(exc, Rejected):
            reason = f"校验失败。{exc}"
        raise Rejected("AUTOCHECK_CONFIG", f"AutoCheck 策略文件 {POLICY} {reason}，请在设置 → AutoCheck 规则中修复。") from None


def fallback_enabled(base):
    # Independent of the policy so a broken policy cannot enable or erase this choice.
    try:
        opt = local(base / FALLBACK)
        return isinstance(opt, dict) and set(opt) == {"enabled"} and opt["enabled"] is True
    except (ValueError, OSError, RecursionError):
        return False


def set_fallback(base, req, write):
    ensure(isinstance(req, dict) and set(req) == {"enabled"} and type(req["enabled"]) is bool,
           "INVALID_FIELD", "请选择是否允许故障放行")
    path = base / FALLBACK
    ensure(not path.is_symlink() and path.resolve() == path, "AUTOCHECK_CONFIG", "故障设置文件不接受重定向")
    write(path, encode(req).decode())
    return req


def write_policy(base, policy, fallback, write):
    path = base / POLICY
    flag = base / FALLBACK
    change_flag = fallback != fallback_enabled(base)
    for target in [path, flag] if change_flag else [path]:
        ensure(not target.is_symlink() and target.resolve() == target and
               (not target.exists() or target.is_file()), "AUTOCHECK_CONFIG", "设置文件路径无效")
    previous = path.read_bytes() if change_flag and path.exists() else None
    write(path, encode(policy).decode())
    if change_flag:
        try:
            set_fallback(base, {"enabled": fallback}, write)
        except (OSError, ValueError):
            try:
                if previous is None:
                    path.unlink()
                else:
                    write(path, previous)
                if fallback_enabled(base) == fallback or (path.read_bytes() if path.exists() else None) != previous:
                    raise ValueError
            except (OSError, ValueError):
                raise Rejected("AUTOCHECK_CONFIG", "未能完整恢复设置，请重新打开核对策略和故障开关。") from None
            raise Rejected("AUTOCHECK_CONFIG", "故障开关保存失败，原策略已恢复。") from None


def prepare_policy(policy, changes, configs, revision):
    new = validate(dict(changes, policy_rev=revision), policy)
    valid(new["model"] in configs or (new["mode"] == "off" and new["model"] in ("", policy["model"])))
    ensure(new["mode"] == "off" or binding(configs[new["model"]]),
           "INVALID_FIELD", "请选择可用的审查模型并核对连接配置")
    return new


def settings(base, changes=None, write=None):
    error = ""
    try:
        policy = policy_at(base)
    except Rejected as exc:
        error = str(exc)
        policy = dict(policy_rev=0, mode="invalid", model="", rules=[])
    configs = models(base)
    aliases = [public_model(k, v) for k, v in configs.items()]
    if changes is not None:
        valid(isinstance(changes, dict) and type(changes.get("policy_rev")) is int)
        ensure(changes["policy_rev"] == policy["policy_rev"], "REV_CONFLICT", "策略已变化，请重读后比较草稿")
        valid(set(changes) != {"policy_rev"})
        changes = dict(changes)
        fallback = changes.pop("fallback_enabled", fallback_enabled(base))
        valid(type(fallback) is bool)
        if set(changes) == {"policy_rev"}:
            valid(error or (policy["mode"] != "off" and not binding(configs.get(policy["model"]))))
            set_fallback(base, {"enabled": fallback}, write)
            return dict(settings(base), fallback_only=True)
        revision = policy["policy_rev"] + 1 if not error else time.time_ns() // 1000000
        new = prepare_policy(policy, changes, configs, revision)
        write_policy(base, new, fallback, write)
        policy, error = new, ""
    return dict({k: v for k, v in policy.items() if k != "last_rule_number"}, models=aliases, config_error=error, scope_options=SCOPES,
                fallback_enabled=fallback_enabled(base))


def describe(base):
    try:
        policy = policy_at(base)
    except Rejected as exc:
        return dict(mode="invalid", error=exc.error, fallback_enabled=fallback_enabled(base))
    return dict(mode=policy["mode"], policy_rev=policy["policy_rev"], fallback_enabled=fallback_enabled(base),
                rules=[r for r in policy["rules"] if r["enabled"]],
                scope="scope 省略为全部，多选取并集。由服务按实际变更匹配，客户端不能指定。批量编辑退回后，30 分钟内符合条件的原通过项可自动复用，outcome=reused 表示本次未调用。",
                skip="拒绝时尚未写入，核实修正后换新 request_id 重交，勿重启实验。仅建议档返回 can_skip=true 后，30 分钟内原号原文加 skip_autocheck=true，明确拒绝还须提供 override_reason 说明保留依据，检查故障可省略。",
                feedback="误判用普通 suggest，附 rule_id 和 policy_rev。具体通用规则先 inbox(kind=rules) 查重，再用 suggest(kind=rules) 提案。等待库主批准，提交不生效。")


def chat(connection, context, rules, trace=None):
    url = urlsplit(connection["url"])
    cls = http.client.HTTPConnection if url.scheme == "http" else http.client.HTTPSConnection
    client = cls(url.hostname, url.port, timeout=connection["timeout"])
    headers = {"Content-Type": "application/json"}
    if connection["key"]:
        headers["Authorization"] = "Bearer " + connection["key"]
    messages = [dict(role="system", content=PROMPT + encode(rules).decode()),
                dict(role="user", content=encode(context).decode())]
    request = dict(model=connection["model"], messages=messages, stream=False)
    if "reasoning_effort" in connection:
        request["reasoning_effort"] = connection["reasoning_effort"]
    payload = encode(request)
    if len(payload) > MAX_CONTEXT:
        raise RequestTooLarge
    if trace is not None:
        trace["messages"] = messages
    try:
        client.request("POST", url.path, body=payload, headers=headers)
        response = client.getresponse()
        if response.status != 200:
            raise ModelHTTPError(response.status)
        raw = response.read(65537)
        if len(raw) > 65536:
            raise ValueError
        try:
            response = parse_json(raw)
            if trace is not None and isinstance(response, dict):
                trace["usage"] = review_log.usage(response.get("usage"))
            return response["choices"][0]["message"]["content"]
        except (ValueError, TypeError, IndexError, KeyError, RecursionError):
            raise ResponseError from None
    finally:
        client.close()


class ResponseError(ValueError):
    pass


class RequestTooLarge(ValueError):
    pass


class ModelHTTPError(ValueError):
    pass


def decision(raw, connection, rules, trace=None):
    if not isinstance(raw, str) or len(raw) > 65536:
        return None
    try:
        answer = parse_json(raw)
    except ValueError:
        raise ResponseError from None
    if not isinstance(answer, dict) or set(answer) != {"decision", "issues"}:
        return None
    issues = answer["issues"]
    if answer["decision"] == "allow" and issues == []:
        if trace is not None:
            trace["output"] = answer
        return []
    if answer["decision"] != "reject" or not isinstance(issues, list) or not issues:
        return None
    lookup = {r["id"]: r["text"] for r in rules}
    for issue in issues:
        if not isinstance(issue, dict) or set(issue) != {"rule_id", "field", "reason", "suggestion"}:
            return None
        if not all(isinstance(v, str) and v.strip() and len(v) <= 1000 for v in issue.values()):
            return None
        if connection["key"] and any(connection["key"] in v for v in issue.values()):
            return None
        if any(connection["url"] in v for v in issue.values()):
            return None
        encode(issue)
        if issue["rule_id"] not in lookup:
            return None
    if trace is not None:
        trace["output"] = answer
    return [dict(i, rule=lookup[i["rule_id"]]) for i in sorted(issues, key=lambda i: list(lookup).index(i["rule_id"]))]


def check(connection, context, rules, trace):
    if not connection:
        trace["error"] = "连接不可用，请核对模型配置和密钥"
        return None
    started = time.monotonic()
    try:
        raw = chat(connection, context, rules, trace=trace)
        issues = decision(raw, connection, rules, trace)
        if issues is None:
            raise ValueError
        trace["verdict"] = "reject" if issues else "allow"
        return issues
    except ModelHTTPError as exc:
        status = exc.args[0]
        hint = {401: "请核对 API Key", 403: "请核对模型权限", 404: "请核对完整接口路径和模型名",
                429: "请检查配额或稍后重试"}.get(status, "请核对接口、模型名和推理强度")
        message = f"HTTP {status}，{hint}"
    except RequestTooLarge:
        message = "请求过大，请缩短待审材料"
    except ResponseError:
        message = "响应无法解析，请核对接口及 JSON 格式"
    except TimeoutError:
        message = "连接或响应超时，请检查网络或增加超时秒数"
    except ssl.SSLError:
        message = "HTTPS 握手失败，请检查证书和域名"
    except (OSError, http.client.HTTPException):
        message = "无法连接模型，请检查地址、端口和网络"
    except (ValueError, KeyError, IndexError, TypeError, RecursionError):
        message = "返回格式不符合 AutoCheck 要求，请检查 Chat Completions 接口和模型的 JSON 输出"
    finally:
        if "messages" in trace:
            trace["elapsed_ms"] = round((time.monotonic() - started) * 1000)
    trace["error"] = message
    return None


def probe_connection(base, req):
    if isinstance(req, dict) and "revision" in req:
        _, config, key = edited_model(base, req)
    elif isinstance(req, dict) and "alias" in req:
        ensure(set(req) <= {"alias", "reasoning_effort"} and isinstance(req["alias"], str)
               and req.get("reasoning_effort", "") in ("", *EFFORTS), "INVALID_FIELD", "请核对模型和推理强度")
        connection = binding(models(base).get(req["alias"]))
        if connection and "reasoning_effort" in req:
            connection.pop("reasoning_effort", None)
            if req["reasoning_effort"]:
                connection["reasoning_effort"] = req["reasoning_effort"]
        return connection
    else:
        config, key = draft_model(req)
    connection = binding(config)
    if key and connection:
        connection["key"] = key
    return connection


def test_model(connection):
    """One explicit owner probe, outside the write lock. No research or policy data."""
    ensure(connection, "INVALID_FIELD", "连接不可用，请核对模型配置和密钥")
    rules = [dict(id="AC01", enabled=True, text="测试文字为“连接测试”时放行。")]
    trace = {}
    if check(connection, {"text": "连接测试"}, rules, trace) is None:
        raise Rejected("INVALID_FIELD", trace["error"])
    return {"ok": True}


def snapshot(section):
    """Only the current section. Exclude history, other runs, reports and local paths."""
    if not section:
        return {}
    state = {k: section[k] for k in ("markdown", "body_text", "inputs", "origin", "source", "occurred_at")
             if k in section}
    for line in section["body"].splitlines():
        label, sep, text = line.removeprefix("- ").partition("：")
        if sep and label in ("状态", "做法", "结果", "交接", "目的", "类型", "用途", "版本"):
            state[label] = text
    return state


def document_parts(state):
    text = state.get("markdown")
    if text is None:
        return state.get("title",""), state.get("body_text") or ""
    lines = text.splitlines()
    found = heading(text)
    if found:
        del lines[found[0]]
    return document_title(text), "\n".join(lines).strip("\n")


def changed_scopes(req, section, prior, after):
    op = req["op"]
    if op == "report":
        return {"报告"}
    if op not in ("experiment","run","asset","edit","update","handoff"):
        return {"其他"}
    key = section["key"]
    kind = "运行" if "/" in key else "资产" if key.startswith("A") else "实验"
    fields = req.get("changes", req)
    before_title, before_body = document_parts(prior)
    title, body = document_parts(after)
    result = set()
    if before_title != title:
        result.add(kind+"标题")
    if (body != before_body or any((prior.get(k) or "")!=(after.get(k) or "") for k in ("目的","用途","做法","结果","交接"))
            or prior.get("_figures",[])!=section.get("figures",[])):
        result.add(kind+"正文")
    if op in ("update","run") and "handoff" in fields and fields["handoff"]!=prior.get("_handoff"):
        result.add("实验正文")
    if kind=="运行" and prior.get("inputs")!=after.get("inputs"):
        result.add("运行输入")
    for k in fields.keys()-DOCUMENT_FIELDS-{"markdown","op","request_id","project","target","rev","occurred_at",
                                           "attachments","images","files","inputs"}:
        if k=="actor" and op!="edit":
            continue
        label = {"state":"状态","kind":"类型","version":"版本","actor":"经手"}.get(k,k)
        if (label not in after and label not in prior) or prior.get(label)!=after.get(label):
            result.add("其他")
    return result


def media_facts(base, figures, blobs):
    sources, facts = {}, []
    for entry in figures:
        kind = entry.get("type","image")
        item = dict(path=entry["path"], type=kind)
        if kind=="audio":
            key = entry["digest"]
            if key not in sources:
                try:
                    data = blobs.get(key) or report_files.stored(base,entry)
                    if audio.identify(entry["path"],data)==entry.get("mime"):
                        sources[key] = len(sources)+1
                except Rejected:
                    pass
            if key in sources:
                item.update(player=True, source=sources[key])
            else:
                item.update(player=False, status="缺失或损坏")
        facts.append(item)
    return facts


def applicable(policy, scopes):
    return [r for r in policy["rules"] if r["enabled"] and scopes.intersection(r.get("scope",SCOPES))]


def material(req, project, section, prior, document, scopes, base, blobs, figures, *, simulated=None):
    op = req["op"]
    changes = req.get("changes", req)
    fields = {k: v for k, v in changes.items()
              if k not in ("op", "request_id", "images", "files", "target", "project", "actor", "rev", "save")}
    if op in ("report", "attach") and "location" in fields:
        fields.pop("location")
        fields["has_location"] = True
    if op == "report" and changes.get("save"):
        fields["markdown"] = document["markdown"]
    for figure in (document or {}).get("figures", []):
        key = "files" if figure.get("type") else "images"
        if changes.get("save") or figure["path"] in changes.get(key, {}):
            fields.setdefault(key, []).append({k: v for k, v in figure.items() if k not in ("digest", "caption", "mime")})
    data = dict(op=op, target=req.get("target"), project=project, changes=fields)
    if op in ("experiment", "run", "asset", "update", "edit", "handoff") and not set(changes) <= {"images", "files"}:
        data["after"] = snapshot(section)
        if "title" in prior:
            data["after"]["title"] = prior["title"] if "markdown" not in changes else document_title(changes["markdown"])
        if op == "edit" and "title" in changes and "title" in prior:
            data["after"]["title"] = changes["title"]
            data["after"].pop("markdown", None)
            if "body" not in changes:
                data["after"].pop("body_text", None)
        data["before"] = {k: v for k, v in prior.items()
                          if not k.startswith("_") and k not in ("markdown", "body_text") and data["after"].get(k) != v}
    data["本次变更"] = [s for s in SCOPES if s in scopes]
    data["审查边界"] = "仅审本次变更，前后快照仅供核对一致性，不要求补写无关历史。"
    if scopes=={"运行输入"}:
        data["changes"] = {"inputs":section["inputs"]}
        data["before"] = {"inputs":prior.get("inputs",[])}
    if figures and op in ("experiment","asset","run","edit","update","report"):
        data["media"] = simulated if simulated is not None else media_facts(base, figures, blobs)
        data["媒体说明"] = ("按相对路径对应正文位置。player=true 表示有独立播放器入口，不代表已试听。"
                        "同一 source 仅表示同一音源，可提示核实，不能据此断定拼接。")
        if fields.keys() & {"files","images"} and "markdown" not in fields:
            doc = report_at(section, req["item"]) if op=="report" and simulated is None else section
            data["原文背景"] = doc.get("markdown","")
    return data


def retry_cache(path):
    try:
        cache = local(path)
        now = time.time()
        return {k: v for k, v in cache.items() if isinstance(v, dict)
                and isinstance(v.get("rule_ids"), list)
                and all(isinstance(i, str) and re.fullmatch(r"AC[0-9]{2,6}", i) for i in v["rule_ids"]) and
                type(v.get("expires")) in (float, int) and now < v["expires"] <= now + TTL}
    except (OSError, ValueError, RecursionError, AttributeError):
        return {}


def save_cache(path, cache, write):
    try:
        if path.is_symlink() or path.resolve() != path or len(encode(cache)) > 1024 * 1024:
            return False
        write(path, encode(cache).decode())
        return True
    except (ValueError, OSError, RecursionError):
        return False


PASSES = ".autocheck-passes.local.json"


class BatchPasses:
    """Short-lived, local-only evidence. Never grant a skip from this file."""
    def __init__(self, base):
        self.path = base / PASSES
        self.keys = {}
        self.entries = {}
        try:
            raw = local(self.path)
            now = time.time()
            if (isinstance(raw,dict) and isinstance(raw.get("entries"),dict)
                    and raw.get("checksum")==digest(raw["entries"])):
                self.entries = {k:t for k,t in raw["entries"].items() if type(t) in (int,float)
                                and now < t <= now+TTL and re.fullmatch("[a-f0-9]{64}", k)}
        except (OSError,ValueError,RecursionError):
            pass

    def match(self, index, evidence):
        key = self.keys[index] = digest(evidence)
        return self.entries.get(key,0) > time.time()

    def update(self, write, reviews=None):
        changed = False
        for i,k in self.keys.items():
            if reviews is None:
                changed |= self.entries.pop(k,None) is not None
            elif i in reviews and reviews[i].expires > time.time():
                self.entries[k] = reviews[i].expires
                changed = True
        if changed:
            save_cache(self.path, dict(entries=self.entries,checksum=digest(self.entries)), write)


class Blocked(Rejected):
    def __init__(self, request_id, code, message, **details):
        super().__init__(code, message)
        self.response = dict(ok=False, request_id=request_id, error=self.error, autocheck=details)


@dataclass
class Review:
    fingerprint: str
    connection: dict
    context: dict
    rules: list
    issues: list | None = None
    expires: float = 0

    def run(self, attempt):
        attempt.data["fingerprint"] = self.fingerprint
        attempt.rules = self.rules
        self.issues = check(self.connection, self.context, self.rules, attempt.data)
        if self.issues == [] and attempt.data.get("verdict")=="allow":
            self.expires = time.time()+TTL


def admit(base, write, key, req, project, section, prior, document, skip, reviewed, records, attempt, blobs, *, passes=None, evidence=None):
    """Under the library lock, either return work for the caller or settle a decision."""
    try:
        policy = policy_at(base)
    except Rejected:
        if reviewed is None:
            attempt.begin(req, project)
            attempt.data["error"] = "策略不可用，请检查设置并修复规则"
        if reviewed is not None or not fallback_enabled(base):
            raise
        return dict(mode="invalid", policy_rev=0, outcome="fallback", rule_ids=[],
                    warning="AutoCheck 策略不可用，已按故障放行设置写入，未审查。")
    mode, rev = policy["mode"], policy["policy_rev"]
    summary = dict(mode=mode, policy_rev=rev, outcome="off", rule_ids=[])
    if mode == "off" and reviewed is None:
        return summary
    name = section["key"]
    top = records[name.split("/")[0]]
    after = snapshot(section)
    after["title"] = section["label"].partition(" ")[2] if "/" in name else top["title"]
    scopes = changed_scopes(req,section,prior,after)
    rules = applicable(policy, scopes)
    if not rules and reviewed is None:
        return summary
    config = models(base).get(policy["model"])
    connection = binding(config)
    if reviewed is None:
        attempt.begin(req, project, mode, rev, policy["model"], connection, config)
    figures = ((document or {}) if req["op"]=="report" else section).get("figures", [])
    context = material(req, project, section, prior, document, scopes, base, blobs, figures)
    if reviewed is None:
        limited = {r["id"]:r["scope"] for r in rules if "scope" in r}
        if limited:
            attempt.data["scopes"] = limited
    if "/" in section["key"] and "after" in context:
        assets = {}
        for item in section.get("inputs", []):
            ref = item.get("ref", "")
            if ref.startswith("A") and ref in records and records[ref]["project"] == project:
                row = records[ref]
                top = row["sections"][0]
                assets[ref] = dict(title=row["title"], kind=value(top, "类型"), version=value(top, "版本"))
        context["当前资产目录（不证明实际使用版本）"] = assets
    material_key = digest([str(base), policy, rules, config, connection, context, document, figures,
                           PROMPT, evidence, fallback_enabled(base)])
    identity = digest([key, req, material_key])
    reusable = passes and passes.match(key[-1], [material_key, prior, req["changes"],req.get("actor")])
    path = base / RETRIES
    slot = digest(key)
    saved = retry_cache(path).get(slot,{}) if skip and reviewed is None else {}
    if reviewed is None:
        if mode == "advisory" and skip and saved.get("fingerprint") == identity:
            if saved.get("failure") == "AUTOCHECK_REJECTED" or saved.get("rule_ids"):
                why = attempt.override_reason
                if (not isinstance(why, str) or not why.strip() or len(why) > 500 or
                        not why.isprintable() or why != why.strip() or review_log.sensitive(why, attempt.private)):
                    attempt.data.clear()
                    raise Rejected("INVALID_FIELD", "尚未写入。保留原号、原内容及 skip_autocheck=true，补充 override_reason（1–500 字，不含敏感信息或首尾空白）", field="override_reason")
                attempt.data["override_reason"] = why
                attempt.data["original_id"] = saved.get("attempt_id")
                attempt.data["fingerprint"] = identity
            attempt.data["verdict"] = "skipped"
            return dict(summary, outcome="overridden", rule_ids=saved.get("rule_ids", []))
        if reusable:
            attempt.data["verdict"] = "reused"
            return dict(summary, outcome="reused")
        return Review(identity, connection, context, rules)
    if identity != reviewed.fingerprint:
        raise Blocked(key[1], "AUTOCHECK_CONTEXT_CHANGED", "尚未写入。策略、模型或待写入内容已变化，请重读最新内容和版本，合并后重新提交",
                      mode=mode, policy_rev=rev, can_skip=False, issues=[])
    issues = reviewed.issues
    if issues == []:
        return dict(summary, outcome="passed")
    if issues is None and fallback_enabled(base):
        return dict(summary, outcome="fallback", warning="AutoCheck 检查失败，已按故障放行设置写入，未审查。")
    if issues:
        code = "AUTOCHECK_REJECTED"
        message = "；".join(f"{i['rule_id']} {i['reason']}" for i in issues)
    else:
        code = "AUTOCHECK_UNAVAILABLE"
        message = attempt.data["error"]
    can_skip = False
    if mode == "advisory":
        cache = retry_cache(path)
        cache[slot] = dict(attempt_id=attempt.id, fingerprint=identity, policy_rev=rev, failure=code,
                           rule_ids=list(dict.fromkeys(i["rule_id"] for i in issues or [])),
                           expires=time.time() + TTL)
        can_skip = save_cache(path, cache, write)
    action = ("尚未写入。请核实问题，修正后用新 request_id 再次 submit。"
              if issues else "尚未写入。检查未完成，未判定内容有误。请排查故障后重试。")
    retry = action + ("逐条核实 issues 的原因和建议，按证据修改，不编造数据。"
                      if issues else "请检查模型连接、响应格式和材料大小。")
    retry += "更新前核对最新 rev。只重交记录，不重启实验。"
    if can_skip:
        action += "若核实后仍应保留原文，可强行写入。"
        retry += "若核实后仍应保留原文，可在 30 分钟内保留原 request_id、原 rev（如有）和全部内容，在顶层加 skip_autocheck=true 强行写入。"
        if issues:
            retry += "须同时提供 override_reason，简述保留原文的依据（1–500 字，不含敏感信息）。"
    else:
        reason = "强制档不可强行写入。" if mode == "required" else "未能保存跳过资格，请检查本机数据目录。"
        action += reason
        retry += reason
    retry += "请确认成功回执。未收到回执时只原号原样重试。仍无法登记时告知用户未写入及原因。"
    raise Blocked(key[1], code, action + message, mode=mode, policy_rev=rev, issues=issues or [],
                  can_skip=can_skip, retry=retry)


def clear_retries(base, keys, write):
    path = base / RETRIES
    cache = retry_cache(path)
    removed = {digest(k) for k in keys} & cache.keys()
    if removed:
        for slot in removed:
            del cache[slot]
        save_cache(path, cache, write)
