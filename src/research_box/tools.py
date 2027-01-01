"""Shared MCP schema, discovery and tool dispatch."""
from types import SimpleNamespace
from . import VERSION, audio, autocheck, questions, report_files, rule_proposals, rule_tests, settings
from .admission import KINDS, NEXT, WRITABLE_STATES
from .commands import commit
from .history import load
from .reader import inbox, read_document, show_record
from .retrieval import list_records
from .storage import FORMAT, data_dir, locked
from .validation import (
    ATTACHMENT_TYPES, CLEARABLE, CREATIONS, DECISIONS, EDIT_FIELDS, LIMITS, LOCATION_GUIDE,
    ROLES, SCHEMAS, START_HINT, SUBMIT_TYPES, ensure
)


def action_metadata(channel):
    """Project the public tool schema without tightening the historical SCHEMAS."""
    spec = TOOLS[channel][1]
    actions = {}
    for branch in spec.get("oneOf", [spec]):
        if "op" not in branch["properties"]:
            actions["rules"] = dict(required=branch["required"], optional=[], kind="rules")
            continue
        op = branch["properties"]["op"]["const"]
        if op == "edit":
            branch = branch["oneOf"][0]
        # The suggest tool supplies op when omitted. describe documents the full event.
        required = ["op", *(key for key in branch["required"] if key != "op")]
        optional = [key for key in branch["properties"] if key not in required]
        action = actions[op] = dict(required=required, optional=optional)
        if "oneOf" in branch:
            action["one_of"] = [choice["required"][0] for choice in branch["oneOf"]]
    return actions


AUDIO_HINT = ("音频见 describe.audio，正文 ![说明](audio/440.wav) 用 files，附件 type=audio + save:true。"
              "show 固定 rev 和 file 或 item，客户端不支持音频可用 raw=true 按字节续取。")
FILE_HINT = AUDIO_HINT + "新图优先 .chart.json，见 describe.plugins.chart。plots 每项 type 加原字段，可选 sharex。show 带 rev 和 file 看概览，加 plot 从零取子图。HTML 可能自动运行。特殊展示见 describe.plugins.html，正文用 ![图名](figs/name.html)，通过 files 提交，自带 echarts，禁止外链。file 带 rev 分页读取源码。"


EDIT_HINT = ("单条用 target、rev、changes。批量先确认 describe.actions.submit.edit.items，"
             "同项目用 project 和有序 items，每项仅 target、rev、changes，同父共用批前 rev。"
             "用 list 查标题、occurred_at 和版本。title 只换标题，修改正文先 show，再传含标题的完整 markdown。"
             "可叠加元数据。changes.attachments 按真实 item 局部归档或恢复材料，每项只需 item 和布尔 archived。"
             "纯时间或归档免审，其余按规则范围逐项检查。整批退回后换号修正，30 分钟内未变的通过项可自动复用（outcome=reused），勿自行声明。整包 128 KiB，不能移动。"
             "冲突重读后换号，超时原号原样重试，stale 已入账。仅 can_skip=true 的项可在该项加跳审参数。")


def describe(box):
    actions = {channel: action_metadata(channel) for channel in ("submit", "suggest")}
    actions["submit"]["edit"]["items"] = dict(usage=EDIT_HINT, required=["target", "rev", "changes"],
        example=dict(op="edit", project="虚构听评", request_id="cleanup-01", items=[
            dict(target="E001", rev=12, changes=dict(title="长静音对句首识别的影响")),
            dict(target="E001/R1", rev=12, changes=dict(markdown="# 基线复测\n\n本轮只抽听了 10 条样本。")),
            dict(target="E002", rev=8, changes=dict(occurred_at="2026-12-02")),
            dict(target="E003", rev=4, changes=dict(markdown="# 降噪复测\n\n样本已整理，结果待核对。",
                                                 occurred_at="2026-12-03"))]))
    for op in ("experiment", "run", "asset", "update", "edit", "report"):
        actions["submit"][op]["files"] = FILE_HINT + "新标准图格式为 图名.chart.json，键为相对名，值为本机绝对路径。edit 使用 changes.files。"
        actions["submit"][op]["images"] = "新增或替换的相对图名到本机源文件绝对路径的映射。edit 使用 changes.images。"
    run = actions["submit"]["run"]
    run["usage"] = START_HINT + "实际启动或尝试后才登记，计划写 E。历史待执行转实必须显式提交完整实际 inputs。inputs 至少一项 role 为环境，ref 指向本项目环境资产。其他输入可选。"
    actions["submit"]["asset"].update(project="限已开放项目。仅有一个项目时可省略，否则必填。", locations=LOCATION_GUIDE, location="单地址简写，与 locations 二选一")
    actions["submit"]["attach"]["usage"] = AUDIO_HINT + "默认仅位置。save:true 保存获准的本机绝对路径单文件，最大 16 MiB，同一普通附件可补存。用 show(id,rev,item) 读取。"
    actions["submit"]["report"]["usage"] = ("新建填 title 和 location（只登记）或 markdown。save:true 从本次本机绝对路径导入报告及相对插图。"
                                            "修订带 item 和最新 rev，只提交变化。images 将正文相对图名映射到本机绝对路径。")
    for op in ("delete", "restore"):
        actions["submit"][op]["usage"] = "先 show 核对编号和 rev。删除单次运行用完整 E001/R2 和父实验 rev，不能用 E001 代替。删除不停止任务、不操作文件。"
    actions["submit"]["location"]["usage"] = "按完整地址追加或更新简称和说明。"
    actions["submit"]["edit"]["parent"] = ("移动 R 到同项目另一 E，changes 同传 parent 和目标 parent_rev，顶层 rev 用当前 E 的版本。"
                                           "按回执 id 继续。show 的 moves 保留历史，撤销时用最新双版本移回原 E。")
    actions["submit"]["edit"]["locations"] = "完整列表，换主位置把该项移到首行。按地址保留历史，name、description 可用 null 清空。"
    actions["submit"]["edit"]["attachments"] = ("changes.attachments 按当前修订的真实 item 局部更新归档状态。"
        "数组非空，每项恰好包含正整数 item 与布尔 archived：true 归档，false 原位恢复，禁止反转操作。"
        "序号不得重复，未列材料原样保留；拒绝空值、越界、额外字段和非布尔值，不能添加、替换、重排或移除材料。"
        "适用于 E、R 的报告和普通附件及 A 的普通附件；Skill 须走库主专用操作，直接拒绝。"
        "只改归档或同时整理 occurred_at 免审，不传跳审参数；混入其他编辑照常审查。用 show(id,include_archived=true) 查完整清单，list 同名开关包含归档材料。")
    return dict(occurred_at=START_HINT + "E 记实际着手时间，R 记实际启动或尝试时间。display_date 可据运行推算，不回填。",
                version=1, server_version=VERSION, autocheck=dict(autocheck.describe(data_dir()), tests=rule_tests.INFO), history_format=FORMAT, projects=box.projects, actions=actions, edit_fields=EDIT_FIELDS,
                audio=dict(formats=audio.MIME, max_bytes=16*1024*1024,
                           markdown="![低音 440 Hz](audio/440.wav)", files={"audio/440.wav":"<获准的本机绝对路径>"},
                           attach=dict(op="attach",request_id="sound-1",target="E013/R2",rev=5,name="样本",
                                       type="audio",location="<获准的本机绝对路径>",save=True),
                           show=[dict(id="E013/R2", rev=6, **where) for where in (
                               dict(file="audio/440.wav"), dict(item=3,file="audio/440.wav"), dict(item=4),
                               dict(item=4,raw=True,offset=0))],
                           usage="只交获准脱敏样本。先 show 查清单和 rev。E/R/A 或报告用 markdown + files，"
                                 "或 report(save=true) 导入。换音用 edit.changes.files 或原报告 item + files，"
                                 "沿用相对名，最新 rev，新请求号。只改文字无需重传。省略 save 的附件仅位置。"
                                 "听音返回 audio 块，不支持时原参数加 raw=true，逐块解码 base64，"
                                 "按 next_offset 续读至 has_more=false。仅取得字节不能声称听过，不上传。"),
                plugins={name: module.INFO for name, module in report_files.installed(settings.ROOT / "src/web").items()}, questions='受托时用 inbox(kind="comment", project="项目名", needs_reply=true)，按 id 读讨论，按原 rev 核对后用 reply 回复。',
                show="先读 id 查看 attachments，默认只列未归档材料，存在归档时给出 archived_count；加 include_archived=true 看完整清单，归档项标 archived:true，item 始终为真实序号。普通文件带 rev 和 item 取图或分页读文本，raw=true 按字节取原件，按 next_offset 续读。带 item 读报告，带 rev 和 image 相对图名按需读一张原图。指定 id、rev、item 可直接读取该版归档材料，无需再传 include_archived。",
                listing=dict(scope="多项目时须传 project 或指定 parent。实验、运行和资产均按项目隔离。", parameters=["project", "kind", "parent", "input", "query", "offset", "limit", "deleted", "include_archived"],
                             include_archived="默认排除已归档报告正文、标题和所有归档附件元数据对命中及摘要的贡献；true 时纳入并保留实际编号、修订与原始 item，命中已归档项标 archived:true。",
                             input="按单个 A 或完整 R 编号筛实际输入，隐含 R。命中后用 match.show 原样读取。",
                             kinds=["E", "R", "A"], parent="完整实验编号，隐含 kind=R",
                             examples=[dict(query="吞掉句首"), dict(parent="E001")]),
                examples=dict(rules=dict(kind="rules", request_id="rule-idea-01", policy_rev=1,
                                         reason="避免误判抽样", changes=[dict(text="区分样本内结论与全量结论。")]),
                              asset=dict(op="asset", project=box.projects[0] if box.projects else "示例项目", request_id="code-01", kind="代码", markdown="# 训练代码",
                                         locations=[dict(location="team:/train", name="团队仓库"),
                                                    dict(location="node:/train", description="补丁尚未回传")]),
                              run=dict(op="run", request_id="listen-01", target="E001", rev=1, occurred_at="2026-04-09",
                                       inputs=[dict(role="环境", ref="A001")], markdown="# 抽听\n\n长静音后吞掉句首，原音频待核对。"),
                              show=dict(id="E001/R1", item=1, rev=3, image="figs/curve.png")),
                markdown="show 读取 markdown，用 changes.markdown 替换全文。标题从文档提取，勿混用旧内容字段。",
                limits=dict(default=500, markdown="一般请求 128 KiB，report 的 markdown 另限 UTF-8 1 MiB", body="按整条 MCP 请求限制 128 KiB", **LIMITS), enums=dict(kind=KINDS, role=ROLES, state=WRITABLE_STATES,
                transitions={state: sorted(targets) for state, targets in NEXT.items()},
                decision=DECISIONS, type=ATTACHMENT_TYPES,
                submit_attachment_types=SUBMIT_TYPES),
                inputs=dict(ref_rev="只读，登记时资产修订。现场版本写 detail，替换输入时移除 ref_rev。", required=["role"], optional=["ref", "detail", "guide_rev"]))


TEXT = {"type": "string"}
POSITIVE = {"type": "integer", "minimum": 1}


def schema(properties, required=()):
    return dict(type="object", properties=properties, required=list(required), additionalProperties=False)


ATTACHMENT_ARCHIVE = dict(
    type="array", minItems=1,
    description=("按真实序号局部更新归档状态，每项恰好 item 与布尔 archived（true 归档，false 原位恢复），"
                 "非空且序号不重复，未列材料保留；不能添加、替换、重排或移除材料，Skill 拒绝。"),
    items=schema(dict(item=POSITIVE, archived=dict(type="boolean", description="true 归档；false 原位恢复")),
                 ["item", "archived"]))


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
    typed = dict(parent_rev=POSITIVE, parent=dict(type="string", pattern="^E[0-9]{3,}$"), item=POSITIVE, policy_rev=POSITIVE, rule_id=dict(type="string", pattern="^AC[0-9]{2,6}$"), save=dict(type="boolean", description="attach 保存本机单文件，report 导入本机 Markdown 及随文文件"),
                 files=dict(type="object", minProperties=1, additionalProperties=TEXT,
                            description=FILE_HINT + "相对名到本机绝对路径的映射"),
                 images=dict(type="object", minProperties=1, additionalProperties=TEXT,
                             description="仅新增或替换的正文图片，键为相对图名，值为获准导入的本机绝对路径"),
                 markdown=dict(type="string", minLength=1, description="完整 Markdown 文档。标题从文档提取，不与旧写作字段混用。一般请求 128 KiB，report 的 markdown 另限 UTF-8 1 MiB"),
                 body=dict(type="string", description="自由正文，保留换行和缩进。整条请求至多 128 KiB"), rev=POSITIVE, inputs=inputs, kind=dict(type="string", enum=KINDS),
                 type=dict(type="string", enum=SUBMIT_TYPES),
                 state=dict(type="string", enum=WRITABLE_STATES))
    typed["occurred_at"] = dict(type="string", description=START_HINT)
    changes = {k: typed.get(k, TEXT) for fields in EDIT_FIELDS.values() for k in fields}
    changes["locations"] = location_schema(editing=True)
    for field in CLEARABLE:
        changes[field] = {"type": ["string", "null"]}
    changes["occurred_at"]["description"] = START_HINT
    changes["attachments"] = ATTACHMENT_ARCHIVE
    exclusive = {"required": ["location", "locations"]}
    incompatible = {"anyOf": [exclusive, {"required": ["title", "markdown"]},
                              {"required": ["attachments", "parent"]}]}
    typed["changes"] = {**schema(changes), "dependentRequired": {"parent": ["parent_rev"], "parent_rev": ["parent"]}, "minProperties": 1, "not": incompatible}
    combined = {}
    for op, (need, may) in SCHEMAS[channel].items():
        props = {name: typed.get(name, TEXT) for name in (*need.split(), *may.split(), "request_id", "actor")}
        props["op"] = dict(type="string", const=op)
        required = ["request_id", *need.split()]
        if channel == "submit":
            required.append("op")
            props["override_reason"] = dict(type="string", minLength=1, maxLength=500,
                                             description="建议档明确拒绝后强行写入必填，简述保留依据，不能含敏感材料")
            props["skip_autocheck"] = dict(type="boolean", description="仅建议档明确返回 can_skip=true 后原样续交")
        branches.append(schema(props, required))
        if op in CREATIONS:
            branches[-1]["oneOf"] = [{"required": ["markdown"]}, {"required": ["title"]}]
        if op == "run":
            branches[-1]["required"].extend(["inputs", "occurred_at"])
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
            branches[-1]["description"] = "按完整地址追加或更新简称和说明。"
        combined.update(props)
        if op == "edit":
            single = branches[-1]
            local = {k: v for k, v in changes.items() if k not in ("parent", "parent_rev")}
            entry = {k: props[k] for k in ("target", "rev", "skip_autocheck", "override_reason")}
            entry["changes"] = {**schema(local), "minProperties": 1, "not": incompatible}
            item = schema(entry, ["target", "rev", "changes"])
            item.update(dependentRequired={"override_reason": ["skip_autocheck"]})
            many = dict(op=props["op"], project=TEXT, request_id=TEXT, actor=TEXT,
                        items=dict(type="array", minItems=1, items=item, description=EDIT_HINT))
            branches[-1] = dict(type="object", properties=props | many, description=EDIT_HINT,
                                oneOf=[single, schema(many, ["op", "project", "request_id", "items"])])
            combined.update(many)
    if len(branches) > 1:
        combined["op"] = {"type": "string", "enum": list(SCHEMAS[channel])}
        return dict(type="object", properties=combined, oneOf=branches)
    return branches[0]


def suggestion_schema():
    plain = action_schema("suggest")
    text = dict(type="string", minLength=1, maxLength=2000)
    item = schema(dict(id=dict(type="string", pattern="^AC[0-9]{2,6}$"), text=text), ["text"])
    proposal = schema(dict(kind=dict(type="string", const="rules"), request_id=TEXT, policy_rev=POSITIVE,
                           reason=text, evaluation_id=TEXT, changes=dict(type="array", items=item, minItems=1, maxItems=100)),
                      ["kind", "request_id", "policy_rev", "reason", "changes"])
    tests = schema(dict(kind=dict(type="string", const="tests"), request_id=TEXT, policy_rev=POSITIVE,
                        case=dict(type="object"), case_id=TEXT, rev=POSITIVE, evaluation_id=TEXT),
                   ["kind", "request_id", "policy_rev", "case"])
    props = plain["properties"] | proposal["properties"] | tests["properties"]
    props["kind"] = dict(type="string", enum=["rules", "tests"])
    return dict(schema(props), oneOf=[plain, proposal, tests])


TOOLS = {
    "describe": ("查看接口、字段、枚举、开放项目与 plugins 支持的可视化插件和格式。示例 {}", schema({})),
    "list": ('按项目定位 E/R/A。多项目时必填 project 或 parent。list(query="吞掉句首") 直接返回运行，list(parent="E001") 按登记顺序列运行。按 input 筛实际使用，命中后用 match.show 读取。默认不命中已归档报告正文、标题和归档附件元数据，也不让其进入摘要；加 include_archived=true 可查归档材料，命中带 archived:true 并保留真实编号、修订和 item。',
             schema(dict(project=TEXT, kind=dict(type="string", enum=["E", "R", "A"], description="E 按实验汇总，R 只查运行"),
                         input=dict(type="string", pattern=r"^(A[0-9]{3,}|E[0-9]{3,}/R[1-9][0-9]*)$", description="单个实际输入，隐含 R"),
                         parent=dict(type="string", pattern=r"^E[0-9]{3,}$", description="所属实验编号，隐含 R"),
                         query=dict(type="string", description="编号或原文片段，不区分大小写"),
                         deleted=dict(type="boolean"), include_archived=dict(type="boolean", description="包含已归档报告及附件参与命中和摘要，默认 false"), offset={"type": "integer", "minimum": 0}, limit=dict(POSITIVE, maximum=200, default=50)))),
    "show": ((FILE_HINT + '读原文和图片清单，可带 project 校验归属。默认 attachments 只列未归档材料，存在归档时给 archived_count；include_archived=true 返回完整清单，归档项带 archived:true，主记录和嵌套 R 一致，item 固定为真实序号。item 指定报告或附件，直接读取归档材料无需 include_archived。普通文件用 id、rev、item 读图片或 UTF-8 文本（每次 4096 字符），raw=true 分块取 Base64（每次 24 KiB 原始字节）。按 next_offset 续读。带 rev 和 image 读图，file 指定插件数据文件，按点、类别、桶或矩阵行分页，offset 从 0 开始。示例 {"id":"E001/R1"}'),
             schema(dict(id=TEXT, project=TEXT, rev=POSITIVE, item=POSITIVE, image=TEXT, plot=dict(type="integer", minimum=0,description="组合图的子图下标，须带 rev 和 file"), file=dict(type="string",description="随文图表或音频的相对路径。.chart.json 带 rev，plot 可选。"+AUDIO_HINT), raw=dict(type="boolean",description="附件或随文音频按字节分块"),
                         include_archived=dict(type="boolean", description="包含已归档材料并标出 archived:true；默认只看当前项"),
                         offset=dict(type="integer", minimum=0), limit=dict(POSITIVE, maximum=1000)), ["id"])),
    "submit": ('E 写研究，R 记运行，A 管资产。' + FILE_HINT + '可视化先查 describe.plugins，按 图名.chart.json 引用，趋势 line、类别 bar、双变量 scatter、矩阵 heatmap、等宽频数 histogram、五数 boxplot、互斥类别构成 pie。用 files 交数据，正文写来源和判断。用 markdown 写文档，编辑用 changes.markdown 替换全文。移动运行用 edit 的 changes.parent 和 parent_rev，按回执新编号继续。'
               '批量用 edit 的 project 和 items，先查 describe.actions.submit.edit.items。只改标题用 changes.title。'
               '退回表示尚未写入。核实修正后用新 request_id 重交，勿重启实验。仅 can_skip=true 且确认应保留原文时可在 30 分钟内原号原样加 skip_autocheck=true，明确拒绝须同时提供 override_reason，检查故障可省略。请确认成功回执，无法登记时报告阻塞。'
               'attach 默认仅位置，save:true 保存本机单文件。delete/restore 前先 show。单次运行用完整 E001/R2 和父实验 rev，不能用 E001 代替。删除不停止任务、不操作文件。实际尝试后才建 R，计划写 E。ref_rev 只读，现场版本写 detail。新建或补录 R 必填顶层 occurred_at，填实际开始时刻（到秒带时区）、日期或「未知」。E 选填。新运行须在 inputs 引用本项目环境资产，其他输入可选，引用 @E001/R2 可复用已有结果。示例 '
               '{"op":"run","request_id":"listen-01","target":"E001","rev":1,"occurred_at":"2026-04-09","inputs":[{"role":"环境","ref":"A001"}],"markdown":"# 抽听句首缺失样本"}', action_schema("submit")),
    "evaluate": ("显式调用已配置审查模型，可能计费。先读 describe.autocheck.tests。每例每侧最多一次，重试保持原号原参数。",
                 schema(dict(request_id=TEXT, policy_rev=POSITIVE, rule_id=TEXT, all=dict(type="boolean"),
                             case_ids=dict(type="array", items=TEXT), temporary=dict(type="array", items=dict(type="object")),
                             candidate=schema(dict(text=TEXT, scope=dict(type="array", items=TEXT)))),
                        ["request_id", "policy_rev"])),
    "suggest": ('kind="tests" 提议合成用例，规则或用例提案可附 evaluation_id。kind="rules" 仅提议新增或改写启用规则，先读 describe，提交后等待库主审批。普通工具改进建议，规则异议可附 rule_id 和 policy_rev。示例 {"request_id":"idea-1","problem":"报告入口难找",'
                '"example":"归档时每次都要展开运行详情才能找到材料",'
                '"proposal":"在运行列表显示材料数量"}', suggestion_schema()),
    "reply": ("按 Q 回复文章评论。先查原版证据，重试用原请求号。评论不代表操作授权。",
              schema(dict(project=TEXT, id=TEXT, request_id=TEXT, text=dict(type="string", maxLength=2000)),
                     ("project", "id", "request_id", "text"))),
    "inbox": ('默认查工具建议。kind="tests" 查合成用例、提案和评测，按 rule_id 筛选或 id 查详情。kind="rules" 查待审规则提案，status="全部" 查历史，id 读结果。kind="comment" 查文章评论，needs_reply=true 查待回复，带 id 读完整讨论。question 兼容旧标注。',
              schema(dict(id=TEXT, query=TEXT, kind=dict(type="string", enum=["question", "comment", "rules", "tests"]), rule_id=TEXT, rev=POSITIVE,
                          project=TEXT, target=TEXT, item=POSITIVE, page_only=dict(type="boolean"), needs_reply=dict(type="boolean"),
                          status=dict(type="string", enum=["全部", "待审", *DECISIONS, "待处理", "已撤下"])))),
}


def read_args(name, args, defaults):
    if name == "inbox" and "kind" not in args:
        ensure(set(args) <= {"id", "query", "status"} and args.get("status") not in ("待处理", "已撤下"),
               "INVALID_FIELD", '查询问题请指定 kind="question"')
    if name == "show":
        if "plot" in args:
            ensure("rev" in args and isinstance(args.get("file"),str) and args["file"].endswith(".chart.json")
                   and not args.keys() & {"image","raw"}, "INVALID_FIELD", "plot 需带 rev 与 .chart.json 文件")
        ordinary = "item" in args and "rev" in args and not args.keys() & {"image", "file"}
        ensure(not ("image" in args and "file" in args) and ("raw" not in args or ordinary or ("file" in args and "rev" in args))
               and ("limit" not in args or "file" in args)
               and ("offset" not in args or ordinary or "file" in args),
               "INVALID_FIELD", "请检查附件、取图或取数参数")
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


def dispatch(name, args, *, snapshot=None, reads=None):
    ensure(name in TOOLS, "FORBIDDEN", "未开放的 MCP 工具")
    ensure(isinstance(args, dict), "INVALID_FIELD", "arguments 需要对象")
    if name == "evaluate":
        return rule_tests.dispatch(data_dir(), "evaluate", args)
    if name in ("suggest", "inbox") and args.get("kind") == "tests":
        return rule_tests.dispatch(data_dir(), "suggest" if name == "suggest" else "read",
                                   {k: v for k, v in args.items() if k != "kind"})
    if name in ("suggest", "inbox") and args.get("kind") == "rules":
        with locked():
            if name == "suggest":
                return rule_proposals.suggest(data_dir(), args)
            return rule_proposals.read(data_dir(), {k: v for k, v in args.items() if k != "kind"})
    if reads is not None:
        snapshot = reads.current
    if name == "reply":
        return questions.change("reply", args, by="agent", snapshot=snapshot)
    if name in ("submit", "suggest"):
        if name == "suggest":
            args = {"op": "suggest"} | args
        return commit(name, args, source=f"mcp.{name}", reads=reads)
    box = snapshot() if snapshot else load(collect_previous=False)[0]
    if name == "describe":
        read_args(name, args, {})
        return describe(box)
    if name == "list":
        return list_records(box, read_args(name, args, dict(project=None, kind=None, query="", offset=0,
                                                              limit=50, deleted=False, include_archived=False)))
    if name == "show":
        query = read_args(name, args, dict(rev=None, markdown=False, include_archived=False))
        if args.keys() & {"image", "file", "item"}:
            return read_document(box, query)
        return show_record(box, query)
    if args.get("kind") in ("question", "comment"):
        return questions.inbox(box, vars(read_args("inbox", args, {})))
    return {"suggestions": inbox(box, read_args(name, args, dict(id=None, query="", status=None)))}
