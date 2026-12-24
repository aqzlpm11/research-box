# Research Box

Research Box 用 Markdown 记录研究。每个实验是一份持续修订的研究文档，每次运行保留原始观察，资产登记可复用的输入和产物。环境和代码资产可以附操作说明。「工具改进建议」用来审查 Research Box 的使用问题和改法。

实验、运行和资产都能挂[附件](docs/attachments.md)。Agent 用 `submit` 的 `attach` 动作登记普通材料，已有 `report` 也会出现在附件列表。库主在资产详情挂载、修改或撤下 Git Skill。展开附件可查看说明和位置，页面不会下载或执行内容。

[本机 WebUI](http://127.0.0.1:8765/) · [Agent 规约](AGENTS.md) · [接口及例子](docs/interface.md)

## 用 MCP 记录与检索

开始前调用 `describe` 确认项目，再查重。记得片段用 `list(query="吞掉句首")`，列某实验的运行用 `list(parent="E001")`，将返回的完整编号传给 `show(id="E001/R1")`。用 show 读取 markdown 和 rev。编辑时合并保留的内容，提交 changes.markdown 替换全文。

E 写研究问题、证据和判断。R 记录一次实际执行，A 登记可复用材料。用 Markdown 自由写作。引用已有结果写 @E001/R2，实际使用的资产登记在 inputs。研究认识有变化时再修订 E。不确定的事不要猜。交接前核对事实。

最小示例（项目已开放，每次新动作换请求号）

```json
{"op":"experiment","request_id":"ex-01","project":"虚构听评","markdown":"# 长静音会影响识别吗？"}
```

升级前备份整个数据目录。v0.0.4 可读取格式 1 和 2，无需迁移。写入新字段或省略旧必填项后，旧程序可能无法重放。请同步升级 WebUI 和 stdio 客户端，避免混用版本。

## 编辑与官方 Skill

点击「编辑」直接修改 Markdown，可切换预览。点弹窗外或按 Esc 可暂存编辑，重新打开同一条记录继续。草稿仅在当前页面内存中，点 ×、取消或重新加载页面会丢弃。引用记录默认折叠，展开可查看来源。阅读页使用本地 [Marked 18.0.5](https://github.com/markedjs/marked/tree/v18.0.5) 分词，只渲染允许的元素。[第三方许可](templates/vendor/marked.LICENSE)。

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
| 日常事实 | Agent 经检查提交 | 在已开放项目内建实验、追加运行、回填状态、修订研究文档。资产全库共享，限既有类型 |
| 详细材料 | Agent 自由撰写 | 放在业务仓库或原存储。Box 只收所属 E 或 R、标题、位置和可选摘要。默认折叠 |
| 改进建议 | Agent 提交，库主审查 | S 编号单独排队。不会进入实验检索、成为 Skill 或自动改变行为 |

实验页先呈现研究文档，再列出所属运行。每次运行只有一个所属实验，可以被多篇研究引用。模型、数据、代码仓、测试集、环境和评测方法用 A 编号。环境 A 记录稳定入口和可选说明，R 记实际节点或镜像。只使用一次的实例可以仅写在 R。位置和报告地址以文字登记。

## 第一次打开

双击 [Open Research Box.pyw](Open%20Research%20Box.pyw)。它启动本机服务并打开浏览器。机器需要 Python 3.10+。首次打开会在工作台选中带示例数据的「口语识别」项目，实验、资产和搜索都在同一个页面。点「清除示例数据」可从空白开始，随后点「新建项目」。直接新建项目也会自动退出示例，选中刚建的项目。示例数据不进入正式账本或 MCP。生成的 `data/index.html` 用于离线阅读。

调试服务时可在项目根目录运行 `python -B service.py --open`。服务只监听本机回环地址。WebUI 和 MCP 使用同一份正式记录。

## 让研究 Agent 使用

打开 [连接 Agent](http://127.0.0.1:8765/connect)，点「复制给 Agent」，或直接给本机 Agent [纯文本安装指南](http://127.0.0.1:8765/connect.md)。两种方式共用本机账本。日常记录可选 stdio，由 Harness 运行 `python -B service.py --stdio`，请确认 Harness 可以找到 Python 3.10+。从仓库根目录运行连接页上的 PowerShell 命令，脚本路径仅在使用者本机解析。需要连接已运行的服务时可选 Streamable HTTP。页面提供两种方式的 Codex 命令和 DSH 配置。

Streamable HTTP 的默认地址为 `http://127.0.0.1:8765/mcp`。使用其他端口时，从对应工作台进入「连接 Agent」。配置后先调用 `describe` 验证。Agent 还可以使用 `list`、`show`、`submit`、`suggest` 和 `inbox`。把业务仓 `AGENTS.md` 中的记录要求指到本库的 [Agent 规约](AGENTS.md)。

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

当前版本采用确定性规则。AutoCheck 和定期 Dream 已停用。旧模型巡检条目留在历史账本供重放。

## 编辑、补录和回收站

在实验、运行或资产详情点「编辑」即可修正事实，包括已结束的运行。点「历史版本」查看改动前的内容。实际重跑时新增运行。补录过去的运行可用「补录运行」，只知道日期时不用填时刻，实验文档保持不变。

实验可以移入回收站，随后可直接撤销，也可在「实验」页点击排序栏右侧的「回收站」，搜索并恢复已删除的实验。删除不会终止作业或删除原始文件。Agent 通过 `submit` 使用 `edit`、`delete`、`restore`，详见[专项说明](docs/edit-and-delete.md)。

## 记录与恢复

**默认使用仓库内的 `data/`，Git 忽略整个目录。** 程序、模板和示例留在仓库原位。删除仓库也会删除里面的数据，请另外备份。

- **新库**可直接启动。要把数据放在仓库外，在启动前把 `RESEARCH_BOX_DATA_DIR` 设为独立的本机绝对目录。PowerShell 示例为 `$env:RESEARCH_BOX_DATA_DIR = Join-Path $HOME 'ResearchBoxData'`。配置只对继承该环境的进程有效，请让 WebUI 和启动 stdio 的客户端使用相同设置。指向新目录不会自动搬运已有记录。
- **从 v0.0.1 升级**时，如果根目录已有 `history.jsonl`，先停止旧服务和其他写入者，备份旧库。在仓库根目录运行 `python rb.py migrate`，再运行 `python rb.py check`。迁移会校验原账本和副本，复制到空目标，保留原件。发现手工修改或非空目标时不会覆盖。旧账本留在原位时不要再用旧版写入，默认库检测到它被改动会报冲突。
- **迁移新版数据或备份**时先停止写入，完整复制数据目录（含隐藏文件），再切换目录并检查。恢复旧程序前保留新版数据，旧备份不包含迁移后新增的操作。附件原件另行备份。


- `history.jsonl` 是正式记录来源。全新检出从空库启动，首次提交时创建账本。正式账本和生成副本保存在本地。新版写入格式 2，旧格式按原规则重放。历史 K 仍可按完整编号读取。Markdown 和 `index.html` 是可重建副本，`templates/*.md` 供阅读参考。
- `python rb.py check` 重放历史，核对正式 Markdown 和阅读页的生成校验。若回执带有 `view_status=stale`，用 `show` 查已入账状态，再运行 `python rb.py`。刷新可重建缺失副本、更新已通过校验的旧页面，或修复正好落后一版且内容与历史一致的 Markdown。手工冲突和旧版未带校验的页面请先移到库外保留。账本异常请用可信备份恢复。
- `python -B -m unittest -v` 在临时空库运行回归测试。发号和提交串行执行，异常中止若遗留 `.rb.lock`，先确认没有活跃写入者。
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
