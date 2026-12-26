"""Research Box v1. Only typed actions can change the catalogue."""
import re
import unicodedata

AGENT = {
    "experiment": "project title purpose handoff",
    "asset": "title kind purpose version location",
    "location": "target rev location",
    "run": "target rev title inputs method state result handoff",
    "update": "target rev state result handoff",
    "handoff": "target rev handoff",
    "report": "target rev title summary location",
}
SUGGEST = {"suggest": "problem example proposal"}
OWNER = {"project": "project", "skill": "title applies verified steps verify",
         "decide": "target decision reason"}
SCHEMAS = {"submit": AGENT, "suggest": SUGGEST, "owner": OWNER}
KINDS = ("代码", "数据", "模型", "测试集", "评测方法", "环境", "预测", "其他")
NEXT = {
    "待执行": {"进行中", "完成", "失败", "中断", "未知"},
    "进行中": {"进行中", "完成", "失败", "中断", "未知"},
    "未知": {"进行中", "完成", "失败", "中断"},
    "完成": set(), "失败": set(), "中断": set(),
}
WRITABLE_STATES = [state for state in NEXT if state != "待执行"]
LIMIT = dict(actor=40, project=50, title=80, handoff=200, result=240, summary=160,
             location=1000, steps=4000, target=32, state=8, decision=8)
REF = re.compile(r"@([EAK]\d+(?:/R\d+)?)", re.I | re.ASCII)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def norm(value):
    return "".join(unicodedata.normalize("NFKC", value).casefold().split())


def validate(channel, req):
    require(isinstance(req, dict), "请提交一个 JSON 对象")
    schema = SCHEMAS[channel]
    op = req.get("op")
    require(isinstance(op, str) and op in schema, "该入口只接受 " + " / ".join(schema))
    fields = set(schema[op].split()) | {"op", "actor"}
    require(set(req) == fields, f"缺少 {sorted(fields - req.keys())}，未开放 {sorted(req.keys() - fields)}")
    for name, value in req.items():
        if name == "rev":
            require(type(value) is int and value >= 1, "rev 必须为当前正整数版本")
            continue
        limit = LIMIT.get(name, 500)
        require(isinstance(value, str) and value.strip() and value == value.strip()
                and len(value) <= limit, f"{name} 需要 1–{limit} 个字符，首尾不留空白")
        require(all(c.isprintable() or (name == "steps" and c == "\n") for c in value),
                f"{name} 含换行或控制字符")
        require(not re.search(r"〈.*?〉|^\s*#{1,6}\s", value, re.M), f"{name} 含模板占位符或标题")
        if name in {"title", "actor"}:
            require(not REF.search(value), "请把编号引用写在正文")
    if "project" in req:
        project = req["project"]
        require(re.fullmatch(r"[\w-][\w .-]*", project) and not project.endswith(".")
                and not re.match(r"^(con|prn|aux|nul|com[0-9]|lpt[0-9])(?:\.|$)", project, re.I),
                "项目名必须是一个安全的本地目录名")
    return op


class Box:
    def __init__(self):
        self.projects = []
        self.records = {}
        self.suggestions = {}
        self.sections = {}

    def add(self, prefix, title, body, project=""):
        for other in self.records.values():
            if not other.get("deleted") and other["project"] == project and other["id"][0] == prefix:
                require(norm(title) != norm(other["title"]), "同名记录已存在 " + other["id"])
        key = f"{prefix}{1 + sum(k[0] == prefix for k in self.records):03d}"
        folder = {"E": "projects/" + project, "A": "assets", "K": "skills"}[prefix]
        top = dict(key=key, label="", body=body)
        self.sections[key] = top
        self.records[key] = dict(id=key, project=project, title=title, path=f"{folder}/{key}.md",
                                 sections=[top], rev=1)
        return key

    def check_location(self, version, location):
        for row in self.records.values():
            if row["id"][0] == "A":
                lines = row["sections"][0]["body"].splitlines()
                require(not (f"- 版本：{version}" in lines and f"- 位置：{location}" in lines),
                        "相同位置与版本已有 " + row["id"])

    def apply(self, channel, req, at):
        """Apply to a private in-memory copy. Persist only after all checks pass."""
        op = validate(channel, req)
        target = req.get("target", "")
        title = req.get("title", "")
        who = at[:10] + " · " + req["actor"]
        if op == "project":
            project = req["project"]
            require(norm(project) not in map(norm, self.projects), "项目已存在")
            self.projects.append(project)
            return dict(project=project)
        if op == "suggest":
            for s in self.suggestions.values():
                require(norm(req["problem"]) != norm(s["problem"]), "相同问题已登记 " + s["id"])
            key = f"S{len(self.suggestions) + 1:03d}"
            self.suggestions[key] = dict(req, id=key, at=at, decision="待审", reason="")
            return dict(id=key, decision="待审")
        if op == "decide":
            s = self.suggestions.get(target)
            require(s and s["decision"] in {"待审", "暂缓"}, "没有可审查的这条建议")
            require(req["decision"] in {"采纳", "暂缓", "不采纳"}, "请选择采纳、暂缓或不采纳")
            s.update(decision=req["decision"], reason=req["reason"], reviewed=at)
            return dict(id=target, decision=s["decision"])

        for field, val in req.items():
            if field not in {"title", "actor", "project"} and isinstance(val, str):
                for ref in REF.findall(val):
                    require(ref in self.sections, "引用不存在 @" + ref)
        if op == "experiment":
            require(req["project"] in self.projects, "项目未开放，请先提交建议")
            key = self.add("E", title, f"- 目的：{req['purpose']}\n- 交接：{req['handoff']}", req["project"])
        elif op == "asset":
            require(req["kind"] in KINDS, "资产类型未开放，可选 " + "、".join(KINDS))
            self.check_location(req["version"], req["location"])
            key = self.add("A", title, f"- 类型：{req['kind']}\n- 用途：{req['purpose']}\n"
                           f"- 版本：{req['version']}\n- 位置：{req['location']}")
        elif op == "skill":
            key = self.add("K", title, f"- 适用：{req['applies']}\n- 核验：{req['verified']}")
            for label, content in [("步骤", req["steps"]), ("验收", req["verify"])]:
                self.records[key]["sections"].append(dict(key=key, label=label, body=content))
        else:
            return self.amend(req, who)
        return dict(id=key, rev=1)

    def amend(self, req, who):
        target, op = req["target"], req["op"]
        key = target.split("/")[0]
        require(target in self.sections, f"目标不存在 {target}")
        row = self.records[key]
        require(req["rev"] == row["rev"], f"记录已变化，重读 {key}，当前 rev={row['rev']}")
        top = row["sections"][0]
        if op == "location":
            require(key.startswith("A") and key == target, "只能给资产追加位置")
            self.check_location(top["body"].splitlines()[2].removeprefix("- 版本："), req["location"])
            top["body"] += "\n- 位置：" + req["location"]
        elif op == "report":
            require(key.startswith("E"), "材料必须归属实验或运行")
            reports = self.sections[target].setdefault("reports", [])
            require(all(norm(r["title"]) != norm(req["title"]) and r["location"] != req["location"]
                        for r in reports), "同一处已有同名或同位置材料")
            reports.append(dict(title=req["title"], summary=req["summary"], location=req["location"], who=who))
        else:
            require(key.startswith("E"), "交接与运行必须归属实验")
            require((op == "update") == ("/" in target), "update 需要 E编号/R编号，其他操作需要 E编号")
            handoff = req["handoff"]
            require(op != "handoff" or not top["body"].endswith("- 交接：" + handoff), "交接无变化")
            if op != "handoff":
                target = self.run(row, req, who)
            top["body"] = top["body"].splitlines()[0] + "\n- 交接：" + handoff
        row["rev"] += 1
        return dict(id=target, rev=row["rev"])

    def run(self, row, req, who):
        state = req["state"]
        require(state in NEXT, "非法状态，可选 " + "、".join(NEXT))
        if req["op"] == "run":
            number = len(row["sections"])
            target = f"{row['id']}/R{number}"
            section = dict(key=target, label=f"R{number} {req['title']}")
            row["sections"].append(section)
            self.sections[target] = section
            method = f"- 使用：{req['inputs']}\n- 做法：{req['method']}"
        else:
            target = req["target"]
            section = self.sections[target]
            lines = section["body"].splitlines()
            old = lines[0].removeprefix("- 状态：")
            require(state in NEXT[old], f"禁止 {old} → {state}，重试请新增运行")
            method = "\n".join(lines[2:4])
        section["body"] = f"- 状态：{state}\n- 经手：{who}\n{method}\n- 结果：{req['result']}"
        return target
