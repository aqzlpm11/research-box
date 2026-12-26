# Research Box

Research Box 用 Markdown 记录研究。每个实验是一份持续修订的研究文档，每次运行保留原始观察，资产登记可复用的输入和产物。环境和代码资产可以附操作说明。「工具改进建议」用来审查 Research Box 的使用问题和改法。

实验、运行和资产都能挂[附件](docs/attachments.md)。Agent 用 `submit` 的 `attach` 动作登记普通材料，已有 `report` 也会出现在附件列表。库主在资产详情挂载、修改或撤下 Git Skill。展开附件可查看说明和位置，页面不会下载或执行内容。

[本机 WebUI](http://127.0.0.1:8765/) · [Agent 规约](AGENTS.md) · [接口及例子](docs/interface.md)

## 仓库布局

维护工具代码前请先读[开发规约](docs/development.md)，按职责表选择入口和验收用例。

应用代码在 `src/research_box/`，网页和连接页资源在 `src/web/`，隔离测试在 `tests/`。根目录保留原有启动和维护命令。运行时请保留完整的 `src/` 目录，个人配置和正式数据默认保存在用户主目录 `~/.research_box/`。

## 用 MCP 记录与检索

开始前调用 `describe` 确认项目，再查重。记得片段用 `list(project="口语识别", query="吞掉句首")`，列某实验的运行用 `list(parent="E001")`，将返回的完整编号传给 `show(id="E001/R1")`。用 show 读取 markdown 和 rev。编辑时合并保留的内容，提交 changes.markdown 替换全文。

新建 R 必须在 `inputs` 中引用至少一个本项目的环境资产，例如 `[{"role":"环境","ref":"A003"}]`。先查找环境，尚未登记时先建环境 A。实际启动或尝试失败后再登记 R。计划和排队任务按需写入 E。旧待执行仅作历史计划，转为实际状态时须显式提交完整实际输入。模型、数据、测试集等其他输入可选。替换 `inputs` 时提交完整列表，保留环境。旧运行仍可查阅和修订。

用 `list(project="口语识别", input="A005", query="长静音")` 按实际输入查 R。将 `match.show` 原样传给 `show` 读取命中版本。写入前另查当前编号和最新 rev。

`ref_rev` 是登记时的资产修订，只读。在运行的「登记的输入」中点「登记时的资产」可在抽屉中回看当时的正文、位置和附件，点「当前资产」查看最新版本。用 `show(id="A005", rev=7)` 回看当时的说明和位置。现场版本写 `detail`，替换输入时去掉 `ref_rev`。

E 写研究问题、证据和判断。R 记录一次实际执行，A 登记可复用材料。用 Markdown 自由写作。引用已有结果写 @E001/R2，实际使用的资产登记在 inputs。研究认识有变化时再修订 E。不确定的事不要猜。交接前核对事实。

最小示例（项目已开放，每次新动作换请求号）

```json
{"op":"experiment","request_id":"ex-01","project":"虚构听评","markdown":"# 长静音会影响识别吗？"}
```

实际启动后，假设 E001 的 rev 为 1，A003 是本项目环境，可提交以下记录。

```json
{"op":"run","target":"E001","rev":1,"request_id":"run-01","state":"进行中","inputs":[{"role":"环境","ref":"A003"}],"markdown":"# 抽听任务 18372 已启动"}
```

升级前备份整个数据目录。v0.0.25 可读取格式 1 和 2，无需迁移。写入新字段或省略旧必填项后，旧程序可能无法重放。请同步升级 WebUI 和 stdio 客户端，避免混用版本。

## 编辑与官方 Skill

点击「编辑」直接修改 Markdown，可切换预览。点弹窗外或按 Esc 可暂存编辑，重新打开同一条记录继续。草稿仅在当前页面内存中，点 ×、取消或重新加载页面会丢弃。引用记录默认折叠，展开可查看来源。阅读页使用本地 [Marked 18.0.5](https://github.com/markedjs/marked/tree/v18.0.5) 分词，只渲染允许的元素。[第三方许可](src/web/vendor/marked.LICENSE)。

在「连接 Agent」页面复制官方 Skill 安装指令或下载压缩包。也可把客户端的 research-box 技能目录链接到 [skills/research-box](skills/research-box/SKILL.md)。随仓库升级后重载客户端，验证能找到三个模板并调用 describe。仅复制安装时先对照上次安装的版本，保留有改动的副本。MCP 可独立使用。

在仓库根目录执行以下命令之一。参数指向已存在的本机技能父目录。

~~~text
python -B install_skill.py "<客户端技能目录>"
python -B install_skill.py "<客户端技能目录>" --copy
~~~

第一条使用目录链接。Windows 缺少符号链接权限时，自动尝试本机目录联接。第二条适用于不支持链接的客户端，重复运行可升级。复制模式只同步官方文件并在安装目录保存版本和校验值。发现同名目录来源不明或本地修改时会停止，不覆盖原内容。

## 环境检查

在「资产 → 环境」登记共享环境，可不填访问入口。只挂只读脚本或 Skill 时，可以复制检查请求交给已获授权的 Agent。库主也可在当前数据目录配置 environment-checks.local.json。绑定固定本机程序后，点「检查一次」核对目标和范围，再确认执行。结果只在本次弹窗中显示，不写账本。不做后台检查。

脚本以本机服务的权限执行，没有沙箱。只绑定已审查、只读、非交互并输出脱敏 UTF-8 摘要的程序。配置和记录都不授予远程权限。详见[环境检查配置与边界](docs/environment-live.md)。

## 谁能决定什么

| 范围 | 准入方式 | 界限 |
|---|---|---|
| 库主动作 | 本机确认 | 开放项目、发布或撤下操作说明、追加更正和审查建议 |
| 日常事实 | Agent 经检查提交 | 在已开放项目内建实验、追加运行、回填状态、修订研究文档。资产归属同一项目，限既有类型 |
| 详细材料 | Agent 自由撰写 | 放在业务仓库或原存储。普通材料登记位置，Markdown 报告可连同正文插图保存。默认折叠 |
| 改进建议 | Agent 提交，库主审查 | S 编号单独排队。不会进入实验检索、成为 Skill 或自动改变行为 |

实验页先呈现研究文档，再列出所属运行。每次运行只有一个所属实验，可以被多篇研究引用。模型、数据、代码仓、测试集、环境和评测方法用 A 编号。环境 A 记录稳定入口和可选说明，R 记实际节点或镜像。一次性实例信息可写在环境输入的 detail。位置和报告地址以文字登记。

## Markdown 阅读

外部网址只有写成 `[说明](https://example.invalid)` 或 Markdown 引用式链接时才可点击。直接粘贴的网址、`www` 地址和尖括号包裹的网址保留原文。内部记录引用仍使用 `@A001` 等编号。

折叠内容可单独起一行写 `<details><summary>查看结果</summary>这里是正文</details>`。支持多行、嵌套和 Markdown 排版。使用 `<details open>` 可默认展开。

## 保存报告与正文插图

在运行服务和 stdio MCP 的 Python 环境中执行 `python -m pip install -r requirements.txt`，再重启服务、重连 MCP。正文插图使用 `![验证曲线](figs/curve.png)`。支持静态 PNG、JPEG 和 WebP。

- 已写好的本机 Markdown 报告用 `report` 提交标题、文件绝对路径 `location` 和 `save:true`。只读取这次明确导入的报告与该目录树内直接引用的图片和图表数据。普通链接、普通附件及仅登记位置的报告不会自动导入。
- 直接提交 E、R、A 或报告正文时用 `markdown` 和 `images`。只需给出新图或替换图的来源。工作台展开已存报告可原位看图、放大、下载、修改正文和查看历史。
- 仅向受信任的本机客户端开放 MCP。默认可显式导入服务账号可读的本机普通文件。可将 `RESEARCH_BOX_IMPORT_DIR` 设为单个本机绝对目录来限制来源，HTTP 和 stdio 进程需分别继承此设置。仅在有权导入时提交，不能使用远程地址或链接重定向。
- 备份整个数据目录，包含 `history.jsonl` 和 `images/`。旧账本无需迁移，不会自动补图。单独复制离线 HTML 只能保留文字与图注。详见[报告与图片](docs/report-files.md)。

## 随文科研图表

在仓库根目录运行 `python -B examples/charts/preview.py`，浏览器会打开六种图表的虚构示例。示例使用临时库和随机回环端口，按 Ctrl+C 退出并清除改动。

工作台按需从本机加载 [Apache ECharts 6.0.0](https://registry.npmjs.org/echarts/-/echarts-6.0.0.tgz) 的 `dist/echarts.min.js`，无需 Node 或 CDN。发行文件 SHA-256 为 `baa8dfe7e1d9336b98e8986ba7e20ea15e7cdbea1ef42a59d59478632fa45a1d`，随附 [LICENSE](src/web/vendor/echarts.LICENSE)、[NOTICE](src/web/vendor/echarts.NOTICE) 和 [D3 许可](src/web/vendor/echarts.LICENSE-d3)。

先查 `describe.plugins`。趋势用 line，类别对比用 bar，双变量关系用 scatter，混淆矩阵或参数网格用 heatmap，等宽区间频数用 histogram，中位数与离散度用 boxplot。只交有证据的数值，正文写来源、单位和判断。简单结果直接写文字或表格。

在 Markdown 里写 `![消融对比](figs/ablation.bar.json)`，将以下数据单独保存为 `figs/ablation.bar.json`。

```json
{"x":"测试集","y":"WER (%)","categories":["近讲","远场"],"series":{"基线":[6.2,12],"增强":[5.9,null]}}
```

直接提交时用 `files` 将相对名映射到本机绝对路径，导入本机 Markdown 报告时用 `save:true`。在工作台展开图表查看数据或下载原件。参见[六图混排报告](examples/charts/report.md)、[数据格式](docs/research-charts-task.md)和[分页与标注](docs/interface.md#随文可视化与文章评论)。

## 项目隔离

切换项目会同时切换实验、资产、计数、搜索和回收站。同一仓库或算力池供多个项目使用时，在各项目分别登记 A，可填写相同的名称、版本和位置。项目间不建立引用或输入关系。

用 `describe` 确认项目名。多项目时创建资产和检索都传 `project`，例如 `list(project="口语识别", kind="A")`。通过 `parent` 列运行时自动沿用实验项目。`show` 可带 `project` 核对编号归属。

升级前备份数据目录，无需改写账本。旧资产只关联一个项目时沿用该项目。无关联且库里只有一个项目时归入该项目。多项目共用或无法判断的旧资产在项目菜单的「待归属资产」中，库主可打开资产点「指定项目」。确认后不可再移动。旧原文和编号保留，外部文件不变。

同一库仍由一位库主管理，编号全库唯一，按编号可直达所属项目。项目划分不提供账号权限隔离，离线 HTML 也包含全库内容。需要分开授权时请使用不同数据目录和访问权限。

## 资产位置

一个资产可登记[主位置和多个副本](docs/asset-locations.md)。展开资产编辑中的「元数据」，每行填一个地址，可批量粘贴。首行是日常维护的主位置，点击「设为主位置」可调整顺序。已知的加工或未回传改动写在该行说明中。登记只记录信息，不检查、复制或同步文件。环境仅显示访问入口。

## 第一次打开

双击 [Open Research Box.pyw](Open%20Research%20Box.pyw)。它启动本机服务并打开浏览器。机器需要 Python 3.10+。首次打开会在工作台选中带示例数据的「口语识别」项目，实验、资产和搜索都在同一个页面。点「清除示例数据」可从空白开始，随后点「新建项目」。直接新建项目也会自动退出示例，选中刚建的项目。示例数据不进入正式账本或 MCP。数据目录生成的 `index.html` 用于离线阅读。

调试服务时可在项目根目录运行 `python -B service.py --open`。服务只监听本机回环地址。WebUI 和 MCP 使用同一份正式记录。

## 让研究 Agent 使用

点左上角 Research Box → 连接 Agent，或打开 [连接 Agent](http://127.0.0.1:8765/connect)，点「复制给 Agent」，或直接给本机 Agent [纯文本安装指南](http://127.0.0.1:8765/connect.md)。两种方式共用本机账本。日常记录可选 stdio，由 Harness 运行 `python -B service.py --stdio`，请确认 Harness 可以找到 Python 3.10+。从仓库根目录运行连接页上的 PowerShell 命令，脚本路径仅在使用者本机解析。需要连接已运行的服务时可选 Streamable HTTP。页面提供两种方式的 Codex 命令和 DSH 配置。

Streamable HTTP 的默认地址为 `http://127.0.0.1:8765/mcp`。使用其他端口时，从对应工作台进入「连接 Agent」。配置后先调用 `describe` 验证。Agent 还可以使用 `list`、`show`、`submit`、`suggest`、`inbox` 和 `reply`。把业务仓 `AGENTS.md` 中的记录要求指到本库的 [Agent 规约](AGENTS.md)。

例如先开放「口语识别」项目，再让 Agent 调用 MCP `submit`，参数如下。

```json
{
  "op": "experiment",
  "request_id": "speech-dedup-exp-01",
  "actor": "甲",
  "project": "口语识别",
  "markdown": "# 复核训练集去重\n\n用同一测试集和计分规则比较基线。"
}
```

`show` 可按编号和历史 `rev` 读取。更新携带当前 `rev`。提交超时可重发原请求。经手人是可选的自报字段。

## 什么值得升级成规则

| 场景 | 眼下怎么记 | 什么时候值得讨论升级 |
|---|---|---|
| 训练想看 Loss | R 下挂图或看板，结果写趋势与异常 | 多次需要用同一轴、同一口径查看 |
| 模型要覆盖标准测试集 | 测试集与评测方法建 A，R 引用模型和对应版本，附覆盖清单 | 漏测反复发生，且已明确哪些模型适用 |
| 多模型对比 | 报告摘要引用各次运行，正文说明测试版本、解码、计分和覆盖差异 | 已能稳定判断哪些分数可比 |
| 消融分析 | 整个 E 挂一份文章或 HTML，列对照、变量、观察和限制 | 结构已反复复用，人工整理开始出错 |

**先有实例，再谈标准。** 偶发需求留在材料。重复且值得统一的需求，先选一个项目试用一份可选报告模板。只有跨项目都必须依赖、含义稳定、能明确检查且旧记录仍可读时，再考虑改变公共字段。优先复用或替换已有规则。每一次改动都要回答，如果不再使用，旧记录还能否看懂。

## 工具改进建议

用 MCP 的 `suggest` 提交 Research Box 工具本身的改进提议。WebUI 的「工具改进建议」提供审查与「复制给 Agent」。待审和暂缓可以再次决定，采纳只登记决定。

## 提交校验

服务在 `submit` 写入前本地校验字段、引用、修订和状态迁移。报告摘要可选，有观察时建议写下，便于检索。MCP 直接把错误码、描述和适用的字段信息返回给提交者。Agent 可以修正后再提交。

### 文章评论

在正文或已保存的报告里选中文字点「评论」（Alt+Q），也可点图片或图表旁的评论按钮选位置或实测点。每个 Q 独立讨论，网页和 Agent 都能回复。旧 Q 与原版证据保留，旧页面和字段标注从「历史评论」查看。备份时保留 `questions.jsonl`。升级无需迁移，请同步重启服务并刷新 MCP 工具列表。详见[文章评论](docs/page-questions.md)。

### AutoCheck（默认不检查）

点左上角 Research Box → 模型配置添加本机或远程连接，再到「AutoCheck 规则」选择档位、审查模型和启用的规则。保存后对当前库所有项目的 Agent 提交生效。网页人工编辑和库主确认操作无需模型审查，仍执行权限与数据校验。读取、已成功请求重放、反馈和修改设置都不会调用模型。旧巡检和 Dream 保持停用。

- **不检查**只执行原有程序校验。
- **建议**默认遇到拒绝或故障先不写入。Agent 核实反馈后可以修改，也可在收到 `can_skip=true` 的 30 分钟内原样续交并加 `skip_autocheck=true`。
- **强制**默认要求模型本次放行。模型明确拒绝时不可跳过。

在「AutoCheck 规则」里可以单独勾选**故障时允许未经审查写入**。此选项默认关闭，切换立即生效。开启后，策略损坏、模型不可用、超时或响应格式无效时，建议档和强制档都允许通过程序校验的 Agent 提交直接写入。工作台顶部显示警告，回执及历史事件标注 `autocheck.outcome="fallback"`。这类记录未经模型审查，请核对后修复配置。模型明确拒绝仍按原档位处理。

若出现策略错误，请确认工作台和 stdio 已升级到同一版本并使用同一数据目录。备份后在「设置 → AutoCheck 规则」核对并修复。测试连接只验证模型接口，无法验证已保存的审查策略。

规则表中可逐条删除已有规则，保存前可点「撤销」。点击「保存策略」后生效，原有审查记录和异议保留。新规则不会复用已删除的编号。建议和强制档至少要保留一条启用规则，要清空规则请先选择「不检查」。

点击左上角 Research Box，在设置侧栏选择「模型配置 → 添加模型」。Windows 用户可直接填写 API Key，保存后输入框清空。服务使用当前用户的 Windows DPAPI 加密，密文保存在数据目录的 `autocheck-models.local.json`。WebUI 和 stdio 应由同一台电脑的同一账户启动。更换电脑、账户、接口或密钥时，请用新别名重新配置并在「AutoCheck 规则」中切换模型。加密不可用时拒绝保存密钥。

「推理强度」选「模型默认」时沿用服务端设置。新模型可在保存前点「测试连接」，已有模型可选新强度，测试通过后点「保存强度」，无需重填密钥。每次测试发送一次固定示例，检查接口能否返回 AutoCheck 所需的 JSON，可能产生费用。测试不发送科研记录或自定义规则，也不保存更改。若模型不支持指定强度，请切回默认再试。

无需认证时留空。也可以勾选环境变量方式，让 WebUI 和 stdio 进程继承 `RB_REVIEW_TOKEN`。非 Windows 系统请用环境变量。保存连接不会测试或启用模型。也可在本机数据目录创建 `autocheck-models.local.json`。支持本机、局域网和远程 HTTP(S) 地址，可填域名、IPv4 或带方括号的 IPv6。填写完整 Chat Completions 路径，不在 URL 中填写凭据、查询参数或片段。不会跟随重定向。启用后会向所选接口发送规则和待审材料，请只选择获准接收这些内容的服务。远程连接建议使用 HTTPS，HTTP 会明文传输待审材料和认证信息。手写配置时通过环境变量提供密钥，无需认证时省略 `key_env`。可用状态仅检查配置和环境变量，不试发材料。

```json
{
  "local-review": {
    "url": "https://models.example.invalid/v1/chat/completions",
    "model": "example-reviewer",
    "key_env": "RB_REVIEW_TOKEN",
    "timeout": 20
  }
}
```

模型会收到启用规则和待审文字，可能包括项目、输入、报告、操作说明及位置。不要写入秘密或未授权材料。图片只发相对图名与替代文字。策略保存在 `autocheck-policy.json`，短期重试摘要保存在 `.autocheck-retries.json`。这些文件都只放在本机数据目录。故障选项独立保存在 `autocheck-fallback.local.json`，该文件缺失或损坏均按关闭处理。

从 v0.0.11 升级无需迁移，更新完整仓库后重启 WebUI 和 stdio 进程。用 `describe` 核对档位和规则。建议先在临时库试用。详见[接口](docs/interface.md)和[设计与验收清单](docs/autocheck.md)。

## 实验置顶

在实验列表悬停或用键盘聚焦一行，点击右侧图钉即可置顶，再点取消。触屏和实验详情页直接显示图钉。置顶实验排在当前筛选结果前面，两组各自按「最近更新」或「发生时间」排序。搜索保持原有顺序。实验移入回收站时隐藏置顶，恢复后重新生效。

置顶仅供本机 WebUI 使用，保存在数据目录的 `pinned-experiments.local.json`，其他浏览器刷新后可见。它不改变实验版本、更新时间、账本、Markdown 或离线阅读页。

## 编辑、补录和回收站

在实验、运行或资产详情点「编辑」即可修正事实，包括已结束的运行。点「历史版本」查看改动前的内容。实际重跑时新增运行。补录过去的运行可用「补录运行」，只知道日期时不用填时刻，实验文档保持不变。

实验可以移入回收站，随后可直接撤销，也可在「实验」页点击排序栏右侧的「回收站」，搜索并恢复已删除的实验。删除不会终止作业或删除原始文件。Agent 通过 `submit` 使用 `edit`、`delete`、`restore`，详见[专项说明](docs/edit-and-delete.md)。

## 记录与恢复

**配置和正式数据默认与代码分开。** 同一系统用户的多个检出默认共用一个库。首次运行会创建 `~/.research_box/config.json`，数据目录按需创建。Windows 下 `~` 指当前用户的主目录，可在 PowerShell 用 `Join-Path $HOME '.research_box'` 查看位置。

```json
{
  "data_dir": "data",
  "port": 8765
}
```

- `data_dir` 相对配置文件所在目录解析，默认指向 `~/.research_box/data/`。也可填仓库外独立的本机绝对路径。非空环境变量 `RESEARCH_BOX_DATA_DIR` 优先，仍须是本机绝对路径。禁止网络路径、重定向和上级目录跳转。
- `port` 为工作台和 HTTP MCP 共用端口。启动参数 `--port` 优先，服务只监听本机回环地址。用 `python rb.py paths` 查看当前配置文件、有效数据目录和配置端口。修改后重启工作台和 stdio 客户端，确保它们使用同一环境。配置有误会报错。
- **从仓库内的 data/ 升级**时，停止所有服务和写入者，备份整个旧目录。运行 `python rb.py paths` 确认目标尚不存在，再执行 `python rb.py migrate-data` 和 `python rb.py check`。迁移会复制账本、生成副本、随文文件、问题历史、设置和隐藏文件，校验后启用新库，保留旧库。目标已存在时停止，不覆盖或合并。若检查提示缺少副本或页面过期，运行 `python rb.py` 重建再检查。核对项目和历史报告后再归档旧库，不要继续用旧版本写入。
- **已有外部库**保持原环境变量或将同一路径填到配置中即可。改路径不会自动搬运数据。备份时同时保留配置文件和实际数据目录，尤其是自定义目录。配置目录和数据目录只应由库主访问。
- **从 v0.0.1 升级**时，如果根目录已有 `history.jsonl`，先停止旧服务和其他写入者，备份旧库。在仓库根目录运行 `python rb.py migrate`，再运行 `python rb.py check`。迁移会校验原账本和副本，复制到空目标，保留原件。发现手工修改或非空目标时不会覆盖。旧账本留在原位时不要再用旧版写入，默认库检测到它被改动会报冲突。
- **迁移新版数据或备份**时先停止写入，完整复制数据目录（含隐藏文件），再切换目录并检查。恢复旧程序前保留新版数据，旧备份不包含迁移后新增的操作。附件原件另行备份。


- `history.jsonl` 是正式记录来源。新用户首次启动时为空库，首次提交时创建账本。正式账本和生成副本保存在本地。新版写入格式 2，旧格式按原规则重放。历史 K 仍可按完整编号读取。Markdown 和 `index.html` 是可重建副本，`templates/*.md` 供阅读参考。
- `python rb.py check` 重放历史，核对正式 Markdown 和阅读页的生成校验。若回执带有 `view_status=stale`，用 `show` 查已入账状态，再运行 `python rb.py`。刷新可重建缺失副本、更新已通过校验的旧页面，或修复正好落后一版且内容与历史一致的 Markdown。手工冲突和旧版未带校验的页面请先移到库外保留。账本异常请用可信备份恢复。
- `python -X utf8 -B -m unittest discover` 在临时空库运行回归测试，`node --test tests/test_markdown.js` 检查 Markdown 渲染。发号和提交串行执行，异常中止若遗留 `.rb.lock`，先确认没有活跃写入者。
- WebUI 以已提交账本为准。`index.html` 是本地离线快照。报告和资产地址按文字显示。维护命令与旧历史读取器保留给库主恢复和测试。

## 本机路径检查

代码、示例、测试和共享配置使用相对路径或运行时解析的路径。连接页、复制文案和下载模板不得输出服务端的解释器或仓库目录。个人安装路径只写入本机客户端配置。

在仓库根目录运行 `python check_paths.py` 检查已跟踪的工作区文件，运行 `python check_paths.py --staged` 检查完整暂存区。扫描覆盖 Windows 盘符、UNC、文件 URI 和常见 Unix 绝对路径。它按文本模式匹配，无法判断所有动态拼接的路径。连接页另有 HTTP 响应测试。

支持 `git hook list` 的 Git 可在每个克隆中执行以下命令。配置仅作用于该仓库，保留已有的密钥检查。

```sh
git config --local hook.research-box-paths-commit.command "python check_paths.py --staged"
git config --local hook.research-box-paths-commit.event pre-commit
git config --local hook.research-box-paths-push.command "python check_paths.py --push"
git config --local hook.research-box-paths-push.event pre-push
git hook list pre-commit
git hook list pre-push
```

提交前检查暂存区，推送前检查待推送的提交快照。GitHub Actions 的 Portability 工作流检查检出版本和连接文档，不依赖开发者安装本地钩子。

## 版本与发布说明

工作台左上角的 Research Box 图标和名称旁显示小号版本标记，例如 `v0.0.2`。连接页显示当前服务版本，离线阅读页显示生成快照时的版本。每个新版本标签都配套发布[中文 Release 说明](https://github.com/aqzlpm11/research-box/releases)，升级前请查看对应版本的迁移提示。

## 权限边界

研究 Agent 在业务工作区使用 MCP；开放项目、发布说明和审查建议通过本机 WebUI 确认。两者共用一套准入规则。同系统权限的程序仍可直接访问本机文件。资产地址及操作说明仅供参考，远程访问须由库主当次授权。

## 纠正运行归属

在 Run 的「编辑 → 元数据 → 所属实验」中选择同项目的另一份实验。保存后可立即撤销，或从「历史版本 → 归属历史」撤销上次移动。原编号仍可定位同一个 Run，移回时恢复原编号。移动与撤销都保留历史、报告和评论。只想用另一份实验的结果做对照时，在 Markdown 中引用它即可。
