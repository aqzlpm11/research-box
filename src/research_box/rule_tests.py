"""Synthetic, agent-readable rule tests. Never load records, user files or review history."""
from copy import deepcopy
from datetime import datetime
import re

from . import autocheck as ac, review_log
from .storage import atomic, locked
from .validation import Rejected, ensure, parse_json, positive, short, rename_document, document_title

FILE = "autocheck-tests.local.json"
LOGIC = 1
EXPECT = ("allow", "reject", "not_applicable")
EXAMPLE = dict(name="只改输入", sample=dict(op="edit", target="E001/R1",
               before=dict(markdown="# 基线", inputs=[dict(role="环境",ref="A001")]),
               changes=dict(inputs=[dict(role="环境",ref="A001"),dict(role="模型",ref="A002")])),
               expect={"AC01":"not_applicable"}, basis="仅当此规则限定为实验标题时使用")
INFO = dict(logic=LOGIC, expect=EXPECT, example=EXAMPLE,
            usage="仅限可供本库 Agent 阅读的合成材料。inbox(kind=tests) 查正式用例、提案和历史。"
                  "suggest(kind=tests,case=...,policy_rev=...,request_id=...) 仅待审。"
                  "evaluate 可能产生费用，每例每侧至多调用一次，指定 rule_id、case_ids、all=true 或 temporary。"
                  "candidate 可替换所选规则 text 或 scope。新规则用 NEW 和临时例。重试保持原号原文。")

UNSAFE = re.compile(r"(?i)(?:[a-z][\w+.-]*://|www\.|(?:^|[\s('\"=：])[/\\]|[A-Za-z]:[/\\]|"
                    r"\.\.[/\\]|~[/\\]|<\s*/?\s*(?:script|iframe|object|embed|svg|img|link|style)\b|"
                    r"javascript:|data:|file:|{{|{%|<%|\bon\w+\s*=|\$\{|\x00)", re.M)
TARGET = r"(?:E\d{3,}(?:/R[1-9]\d*)?|A\d{3,})"
LABELS = dict(state="状态",purpose="目的",method="做法",result="结果",handoff="交接",kind="类型",version="版本")


def valid(ok, message="请核对合成用例字段"):
    ensure(ok,"INVALID_FIELD",message)


def public(v, private=()):
    if isinstance(v,dict):
        return all(public(k,private) and public(x,private) for k,x in v.items())
    if isinstance(v,list):
        return all(public(x,private) for x in v)
    return not isinstance(v,str) or not (UNSAFE.search(v) or review_log.sensitive(v,private))


def text(v, limit=2000):
    valid(isinstance(v,str) and v.strip() and len(v)<=limit)


def fields(data, report):
    valid(isinstance(data,dict) and set(data)<=(LABELS.keys()|{"markdown","body","title","inputs","media","summary"}))
    valid(report or "markdown" not in data or not data.keys() & {"title","body","purpose","handoff","method","result"})
    for key,v in data.items():
        if key=="inputs":
            valid(isinstance(v,list) and len(v)<=40)
            for item in v:
                valid(isinstance(item,dict) and {"role"}<=item.keys()<={"role","ref","detail"}
                      and item.keys() & {"ref","detail"})
                for value in item.values():
                    text(value,500)
                valid("ref" not in item or re.fullmatch(TARGET,item["ref"]))
        elif key=="media":
            valid(isinstance(v,list) and len(v)<=64)
            paths = set()
            for f in v:
                valid(isinstance(f,dict) and {"type","path"}<=f.keys()<={"type","path","player","source"})
                path = f["path"]
                text(path,500)
                valid(re.fullmatch(r"[\w. -]+(?:/[\w. -]+)*",path)
                      and not {".",".."} & set(path.split("/")) and path not in paths)
                paths.add(path)
                if f["type"]=="audio":
                    valid(type(f.get("player")) is bool and f["player"]==("source" in f))
                    if f["player"]:
                        positive("source",f["source"])
                else:
                    valid(f["type"]=="image" and len(f)==2)
        else:
            text(v,16000 if key in ("markdown","body") else 2000)


def state(values, asset):
    result = {}
    for k,v in values.items():
        if k=="media":
            continue
        if k=="purpose" and asset:
            result["用途"] = v
        else:
            result[LABELS.get(k,"body_text" if k=="body" else k)] = v
    return result


def prepare(sample):
    """Construct the same review context from static data only. No import or ledger lookup."""
    valid(isinstance(sample,dict) and {"op","changes"}<=sample.keys()<={"op","target","before","changes","assets"})
    op = sample["op"]
    valid(op in ("experiment","asset","run","report","edit","update"))
    target = sample.get("target",{"experiment":"E001","asset":"A001","run":"E001"}.get(op))
    valid(isinstance(target,str) and re.fullmatch(TARGET,target))
    before, delta = sample.get("before",{}),sample["changes"]
    fields(before, op=="report")
    fields(delta, op=="report")
    valid(delta and (not before or op in ("edit","update","report")))
    if op=="run":
        valid(re.fullmatch(r"E\d{3,}",target))
        target += "/R1"
    if op in ("asset","experiment","update"):
        valid({"asset":target.startswith("A"),"experiment":target.startswith("E") and "/" not in target,
               "update":"/" in target}[op])
    valid("/" in target or "inputs" not in before.keys()|delta.keys())
    assets = sample.get("assets",{})
    valid(isinstance(assets,dict))
    for name,entry in assets.items():
        valid(re.fullmatch(r"A\d{3,}",name) and isinstance(entry,dict)
              and {"title","kind"}<=entry.keys()<={"title","kind","version"})
        for v in entry.values():
            text(v,500)
    prior = state(before,target.startswith("A"))
    after = prior | state(delta,target.startswith("A"))
    if "markdown" in prior:
        prior["title"] = document_title(prior["markdown"])
        if "title" in delta:
            after["markdown"] = rename_document(prior["markdown"],delta["title"])
    if "markdown" in after:
        after["title"] = document_title(after["markdown"])
    media = delta.get("media",before.get("media",[]))
    valid(all(f["path"] in after.get("markdown",after.get("body_text","")) for f in media),"模拟媒体须在正文中引用")
    prior["_figures"] = before.get("media",[])
    section = dict({"body": ""}, **after, key=target, figures=media)
    changes = {k:v for k,v in delta.items() if k!="media"}
    if "media" in delta:
        for f in media:
            changes.setdefault("files" if f["type"]=="audio" else "images",{})[f["path"]]=True
    req = dict(op=op,target=sample.get("target"))
    req.update(dict(changes=changes) if op=="edit" else changes)
    scopes = ac.changed_scopes(req,section,prior,after)
    valid(scopes,"样例没有可审查的变更")
    figures = [dict(path=f["path"],**({"type":"audio"} if f["type"]=="audio" else {})) for f in media]
    context = ac.material(req,"合成示例",section,prior,dict(figures=figures),scopes,None,{},figures,simulated=media)
    if "after" in context:
        context["after"] = after.copy()
        if "title" in delta and op=="edit":
            context["after"].pop("markdown",None)
            context["after"]["title"]=delta["title"]
        if "/" in target:
            refs = {item.get("ref") for item in after.get("inputs",[])}
            context["当前资产目录（不证明实际使用版本）"] = {k:v for k,v in assets.items() if k in refs}
    return context, scopes


def check_case(case, rules):
    valid(isinstance(case,dict) and set(case)=={"name","sample","basis","expect"})
    text(case["name"],150)
    text(case["basis"])
    expect = case["expect"]
    valid(isinstance(expect,dict) and expect and all(k in rules and v in EXPECT for k,v in expect.items()),
          "每个用例至少关联一条可用规则并指定预期")
    prepare(case["sample"])


def load(base):
    path = base/FILE
    try:
        if path.is_symlink() or path.resolve()!=path:
            raise ValueError
        doc = parse_json(path.read_bytes())
        data = doc["data"]
        if (set(data)!={"cases","proposals","evaluations","requests"} or not all(isinstance(v,dict) for v in data.values())
                or ac.digest(data)!=doc["checksum"]):
            raise ValueError
        return data
    except FileNotFoundError:
        return dict(cases={},proposals={},evaluations={},requests={})
    except (OSError,ValueError,TypeError,KeyError,RecursionError):
        raise Rejected("STORE_CONFLICT","用例文件损坏或不可读取，请核对本机备份") from None


def save(base,data):
    atomic(base/FILE,ac.encode(dict(data=data,checksum=ac.digest(data))).decode())


def get(rows,key):
    ensure(isinstance(key,str) and key in rows,"UNKNOWN_REF","未找到对应的测试编号")
    return rows[key]


def current(data):
    return [v[-1] for v in data["cases"].values() if not v[-1].get("removed")]


def enabled(policy):
    return {r["id"]:r for r in policy["rules"] if r["enabled"]}


def now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def connection(base, policy):
    config = ac.models(base).get(policy["model"])
    conn = ac.binding(config) if policy["mode"]!="off" else None
    return conn, ac.digest([LOGIC,ac.PROMPT,policy,config,conn])


def evaluation(data,key,signature):
    saved = get(data["evaluations"],key)
    return dict(saved["result"],current=saved["signature"]==signature and saved["set"]==members(data,saved["result"].get("rule_id")))


def members(data,rule):
    return sorted((c["id"]+"."+str(c["rev"])) for c in current(data) if not rule or rule in c["expect"])


def read(data,req,policy,signature):
    rule = req.get("rule_id")
    if "id" in req:
        valid(set(req)<={"id","rev"} and isinstance(req["id"],str))
        key = req["id"]
        if key.startswith("TC"):
            history = get(data["cases"],key)
            rev = req.get("rev",len(history))
            positive("rev",rev)
            ensure(rev<=len(history),"UNKNOWN_REF","用例版本不存在")
            return history[rev-1]
        valid("rev" not in req)
        if key.startswith("TP"):
            return get(data["proposals"],key)
        return evaluation(data,key,signature)
    valid(not req or (set(req)=={"rule_id"} and isinstance(rule,str)))
    cases = [c for c in current(data) if not rule or rule in c["expect"]]
    proposals = [p for p in reversed(data["proposals"].values()) if not rule or rule in p["case"]["expect"]]
    scores, evaluations = {}, []
    for key in reversed(data["evaluations"]):
        ev = evaluation(data,key,signature)
        rid = ev.get("rule_id")
        if rule and rid!=rule:
            continue
        evaluations.append({k:v for k,v in ev.items() if k in ("id","at","rule_id","current","calls","policy_rev")})
        group = ev["groups"]["formal"]
        if (ev["current"] and rid and group["cases"] and not ev["groups"]["temporary"]["cases"]
                and group["cases"]==len(members(data,rid)) and group["baseline"] and not group["baseline"]["errors"]
                and not (group["candidate"] or {}).get("errors")):
            scores.setdefault(rid,dict(id=key,correct=group["baseline"]["correct"],total=group["baseline"]["total"]))
    return dict(policy_rev=policy["policy_rev"],rules=list(enabled(policy).values()),scope_options=ac.SCOPES,
                cases=cases,proposals=proposals,evaluations=evaluations,scores=scores,
                pending=sum(p["status"]=="待审" for p in proposals))


def version(data,req):
    if "case_id" not in req:
        valid("rev" not in req)
        return None
    case = get(data["cases"],req["case_id"])[-1]
    positive("rev",req.get("rev"))
    ensure(not case.get("removed") and case["rev"]==req["rev"],"REV_CONFLICT","用例已变化，请重新查看")
    return case


def propose(data,req,policy):
    valid({"request_id","case","policy_rev"}<=req.keys()<=
          {"request_id","case","case_id","rev","policy_rev","evaluation_id"})
    check_case(req["case"],enabled(policy))
    version(data,req)
    if "evaluation_id" in req:
        result = get(data["evaluations"],req["evaluation_id"])["result"]
        valid(any(row["case"]==req["case"] for row in result["groups"]["temporary"]["rows"]),
              "请关联包含此临时样例的真实评测")
    key = f'TP{len(data["proposals"])+1:03d}'
    data["proposals"][key] = dict({k:v for k,v in req.items() if k!="request_id"},
                                  id=key,at=now(),status="待审",rules=list(enabled(policy).values()))
    return dict(id=key,status="待审")


def decide(data,req,policy):
    valid({"request_id","policy_rev","action"}<=req.keys()<=
          {"request_id","policy_rev","action","id","case","case_id","rev"})
    action = req["action"]
    valid(action in ("save","remove","reject") and ("case" in req)==(action=="save"))
    proposal = None
    if "id" in req:
        proposal = get(data["proposals"],req["id"])
        ensure(proposal["status"]=="待审","REV_CONFLICT","此提案已处理")
        if action=="reject":
            valid("case_id" not in req and "rev" not in req)
            proposal.update(status="已拒绝",decided=now())
            return dict(id=req["id"],status="已拒绝")
        valid(action=="save")
        ensure(proposal["policy_rev"]==policy["policy_rev"] and proposal["rules"]==list(enabled(policy).values())
               and all(req.get(k)==proposal.get(k) for k in ("case_id","rev")),
               "REV_CONFLICT","提案依据已变化，请重读后另建草稿")
    old = version(data,req)
    key = old["id"] if old else f'TC{len(data["cases"])+1:03d}'
    rev = old["rev"]+1 if old else 1
    if action=="remove":
        valid(old)
        item = dict(old,removed=True,rev=rev)
    else:
        valid(action=="save")
        check_case(req["case"],enabled(policy))
        item = dict(req["case"],id=key,rev=rev)
    data["cases"].setdefault(key,[]).append(item)
    if proposal:
        proposal.update(status="已批准",decided=now(),approved=dict(id=key,rev=rev))
    return dict(id=key,rev=rev,status="已移除" if item.get("removed") else "已批准")


def plan(data,req,policy):
    valid(set(req)<={"request_id","policy_rev","rule_id","candidate","case_ids","temporary","all"})
    rule = req.get("rule_id")
    rules = enabled(policy)
    if "rule_id" in req:
        valid(isinstance(rule,str) and (rule in rules or rule=="NEW" or any(rule in c["expect"] for c in current(data))))
    candidate = req.get("candidate")
    trial = None
    if "candidate" in req:
        valid(rule and (rule in rules or rule=="NEW") and isinstance(candidate,dict)
              and candidate and set(candidate)<={"text","scope"})
        trial = deepcopy(policy)
        trial.pop("last_rule_number", None)
        if rule=="NEW":
            valid("text" in candidate)
            trial["rules"].append(dict(candidate,enabled=True))
        else:
            next(r for r in trial["rules"] if r["id"]==rule).update(candidate)
        ac.validate(trial,policy)
        if rule=="NEW":
            trial["rules"][-1]["id"]="NEW"
    if "all" in req:
        valid(req["all"] is True and not req.keys() & {"rule_id","case_ids","temporary"})
    valid(rule or req.keys() & {"case_ids","temporary","all"},"请明确选择评测集合")
    formal, temporary = [],req.get("temporary",[])
    valid(isinstance(temporary,list) and (temporary or "temporary" not in req))
    if rule=="NEW":
        valid(trial and temporary and "case_ids" not in req)
    for case in temporary:
        check_case(case,enabled(trial or policy))
        valid(not rule or rule in case["expect"])
    if "case_ids" in req:
        keys = req["case_ids"]
        valid(isinstance(keys,list) and keys and all(isinstance(k,str) for k in keys) and len(set(keys))==len(keys))
        for key in keys:
            case = get(data["cases"],key)[-1]
            valid(not case.get("removed") and (not rule or rule in case["expect"]))
            formal.append(case)
    elif not temporary:
        formal = [c for c in current(data) if not rule or rule in c["expect"]]
    valid(formal or temporary,"暂无正式用例")
    return rule, trial, formal, temporary


def run_side(context,scopes,rules,conn):
    side = dict(scopes=sorted(scopes),applied=[r["id"] for r in rules],issues=[],elapsed_ms=None,usage={})
    if not rules:
        return side
    trace = {}
    issues = ac.check(conn,context,rules,trace)
    side.update(elapsed_ms=trace.get("elapsed_ms"),usage=trace.get("usage",{}))
    if issues is None:
        side["error"] = trace.get("error","检查未完成")
    elif not public(trace["output"]["issues"],tuple(v for v in (conn["url"],conn.get("key")) if v)):
        side["error"] = "回复含敏感或不安全内容，已省略"
    else:
        side["issues"] = trace["output"]["issues"]
    return side


def score(side,policy,key,expected,stats):
    if side is None:
        return None
    if key not in enabled(policy):
        actual = "unavailable"
    elif key not in side["applied"]:
        actual = "not_applicable"
    elif side.get("error"):
        actual = "error"
    else:
        actual = "reject" if any(i["rule_id"]==key for i in side["issues"]) else "allow"
    if stats is not None:
        if actual in ("error","unavailable"):
            stats["errors"] += 1
        else:
            stats["total"] += 1
            if actual==expected:
                stats["correct"] += 1
            elif "not_applicable" in (expected,actual):
                stats["scope_mismatch"] += 1
            else:
                stats["false_positive" if actual=="reject" else "false_negative"] += 1
    return actual


def compare(cases,policy,trial,rule,conn):
    def stats():
        return dict(total=0,correct=0,errors=0,false_positive=0,false_negative=0,scope_mismatch=0)
    group = dict(cases=len(cases),calls=0,rows=[],baseline=stats() if policy else None,candidate=stats() if trial else None)
    for case in cases:
        context,scopes = prepare(case["sample"])
        row = dict(case=case,shared=False,assertions=[],baseline=None,candidate=None)
        sent = None
        for name,side_policy in (("baseline",policy),("candidate",trial)):
            if not side_policy:
                continue
            rules = ac.applicable(side_policy,scopes)
            if rules==sent:
                row.update(shared=True,candidate=row["baseline"])
            else:
                row[name] = run_side(context,scopes,rules,conn)
                group["calls"] += int(bool(rules))
            sent = rules
        for key,expected in case["expect"].items():
            counted = not rule or rule==key
            a = score(row["baseline"],policy,key,expected,group["baseline"] if counted else None)
            b = score(row["candidate"],trial,key,expected,group["candidate"] if counted else None)
            if {a,b} & {"error","unavailable"}:
                change = "错误"
            elif None in (a,b):
                change = "单侧"
            elif a==b:
                change = "不变"
            elif a==expected or b==expected:
                change = "退化" if a==expected else "改善"
            else:
                change = "其他变化"
            row["assertions"].append(dict(rule_id=key,expected=expected,before=a,after=b,change=change,counted=counted))
        group["rows"].append(row)
    return group


def dispatch(base,action,req):
    valid(isinstance(req,dict))
    with locked(base):
        data = load(base) if action!="preview" else None
        policy = ac.policy_at(base)
        conn,signature = connection(base,policy)
        if action=="read":
            return read(data,req,policy,signature)
        private = tuple(v for v in ((conn or {}).get("key"),(conn or {}).get("url")) if v)
        valid(public(req,private),"请移除路径、链接、脚本或敏感信息，仅使用可公开的合成材料")
        if action=="preview":
            valid(set(req)=={"sample"})
            context,scopes = prepare(req["sample"])
            return dict(context=context,scopes=sorted(scopes),applied=[r["id"] for r in ac.applicable(policy,scopes)])
        valid(action in ("suggest","decide","evaluate"))
        slot = ac.digest([action,short("request_id",req.get("request_id"))])
        identity = ac.digest(req)
        old = data["requests"].get(slot)
        if old:
            ensure(identity==old["identity"],"REQUEST_CONFLICT","请求号已用于其他内容")
            if action=="evaluate":
                ensure("evaluation" in old,"STORE_CONFLICT","已开始过此评测，不会重复调用。请查已有结果")
                return evaluation(data,old["evaluation"],signature)
            return old["receipt"]
        positive("policy_rev",req.get("policy_rev"))
        ensure(req["policy_rev"]==policy["policy_rev"],"REV_CONFLICT","策略已变化，请重新读取")
        if action!="evaluate":
            result = (decide if action=="decide" else propose)(data,req,policy)
            data["requests"][slot] = dict(identity=identity,receipt=result)
            save(base,data)
            return result
        rule,trial,formal,temporary = plan(data,req,policy)
        ensure(conn,"AUTOCHECK_CONFIG","请先开启审查并选择可用模型。评测可能产生费用")
        snapshot = sorted(c["id"]+"."+str(c["rev"]) for c in formal) if formal else members(data,rule)
        data["requests"][slot] = dict(identity=identity)
        save(base,data)  # Reserve before any call. Never repeat an interrupted paid request.

    baseline = None if rule=="NEW" else policy
    groups = dict(formal=compare(formal,baseline,trial,rule,conn),temporary=compare(temporary,baseline,trial,rule,conn))
    with locked(base):
        data = load(base)
        token = data["requests"].get(slot)
        ensure(token==dict(identity=identity),"STORE_CONFLICT","用例存储发生变化，请核对评测记录")
        key = f'EV{len(data["evaluations"])+1:03d}'
        result = dict(id=key,at=now(),policy_rev=policy["policy_rev"],model=policy["model"],logic=LOGIC,
                      groups=groups,rules=list(enabled(policy).values()),calls=sum(g["calls"] for g in groups.values()))
        if rule:
            result["rule_id"] = rule
        if trial:
            result["candidate"] = enabled(trial)[rule]
        token["evaluation"] = key
        data["evaluations"][key] = dict(result=result,signature=signature,set=snapshot)
        save(base,data)
        return evaluation(data,key,connection(base,ac.policy_at(base))[1])
