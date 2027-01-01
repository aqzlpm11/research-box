# Research Box 操作规约

这里是本机科研记录库。遵守上级工作区的所有约束。以下规约用于管理真实实验，阅读、讨论方案和维护工具本身无需创建实验。

**只在本机写记录。** 资产位置和操作说明都不授予访问权限。未经用户当次明确授权，不得连接、探测或操作任何远程主机。指定环境不可用时报告阻塞，不自行换机。代码、配置、脚本、文档一律本地改，再按授权同步。记录不含密码、令牌、带签名的 URL 或原始敏感数据。

## 维护 Research Box 代码

修改工具代码前先读 [开发规约](docs/development.md)，确定本次变更归属、调用入口和最小验收例。优先沿用现有路径，业务规则只维护一份。历史重放与新写入准入分开，正式记录统一提交。图表差异写在类型模块，通用引擎只处理共同行为。只用隔离临时库验证。交付时列出实际测试、未覆盖项和受影响的兼容行为。若改变模块边界，同步更新规约中的归属表。

## 接手

先用 `describe` 确认当前项目。创建 E、A 和调用 `list` 时带 `project`，按 `parent` 列 R 可省略。`show` 可带 `project` 校验归属。只在同一项目内引用、登记输入和来源。共享环境或代码也要在各项目分别登记 A。旧资产归属不明确时由库主在「待归属资产」里确认。

1. 从业务工作区调用本机 Research Box MCP。先用 `describe` 查开放项目和动作，用 `list` 按关键词查编号、标题、路径或提交号，用 `show` 读取 E、R 或 A。示例库、旧调研和聊天不能充当正式记录。
2. 同一问题沿用 E，独立问题新建 E。能单独复用、查找或需要保管的东西才建 A。仓库和环境的长期操作说明由库主发布到 A。历史 K 可用 `show` 读取。正文用 `@A001`、`@E001/R2` 提及记录，实际输入在 `inputs` 中写角色与编号。
3. 用 MCP `submit` 提交事实，收到校验错误时按回执修正。报告摘要可选，建议写实际观察，原文件位置填在 `location`。用 `suggest` 提 Research Box 工具改进建议或规则提案。每次新动作使用唯一 `request_id`，超时后用原号原样重发。变更已有记录要带刚查到的 `rev`。正式编号由服务分配。账本和生成副本由服务维护。字段见 [接口](docs/interface.md)。

用 `list(project="口语识别", input="A005", query="长静音")` 按实际输入查 R。将 `match.show` 原样传给 `show` 读取命中版本。写入前另查当前编号和最新 rev。记得片段用 `list(project="口语识别", query="吞掉句首")`，列某实验的运行用 `list(parent="E001")`，将返回的完整编号传给 `show(id="E001/R1")`。用 show 读取 markdown 和 rev。编辑时合并保留的内容，提交 changes.markdown 替换全文。

最小示例（项目已开放，每次新动作换请求号）

```json
{"op":"experiment","request_id":"ex-01","project":"虚构听评","markdown":"# 长静音会影响识别吗？"}
```

AutoCheck 退回表示尚未写入。核实问题，按证据修正后用新 `request_id` 再次 `submit`，编辑前重读最新 `rev`。不编造数据，不重启实验。检查未完成时先排查故障。仅在建议档明确返回 `can_skip=true` 且有理由保留原文时，30 分钟内保留原号、原版本和全部内容，顶层加 `skip_autocheck:true`。明确拒绝后强写还必须加 `override_reason`，用 1–500 字说明保留依据，不含敏感信息。缺理由时原号原文补齐即可。检查故障后跳过可省略理由。强制档不能绕过。未收到回执只原号原样重试，不能循环空试。确认成功回执后停止提交，向用户区分 `outcome=overridden`（Agent 强行写入）和 `fallback`（故障按设置放行），两者均非模型通过。仍无法登记时说明未写入及具体阻塞。单次误判的规则异议先用 `inbox(query="AC03")` 查重，再用独立请求号调用 `suggest`，附 `rule_id`、`policy_rev` 和最小示例。

要提议具体通用规则，先读 `describe.autocheck` 和 `inbox(kind="rules", query="AC03")`。用 `suggest(kind="rules", request_id="rule-01", policy_rev=7, reason="避免误判抽样", changes=[{"id":"AC03","text":"仅在样本结论被推及全量时提醒。"}])`，替换为实际版本和启用编号，新增时省略 id。只写脱敏理由和通用文字。用 `inbox(kind="rules", id="RP001")` 查处理结果。提交仅待审，不自动重提，不代表科研记录获准。

规则测试用例用 `inbox(kind="tests", rule_id="AC08")` 查看启用规则、正式用例、提案、评测和正式成绩，用 `id` 查 `TC`、`TP` 或 `EV` 详情，`TC` 可带 `rev` 回看旧版。临时试跑或对比用 `evaluate`，先向用户说明可能产生的模型费用、样例数和最多调用次数，确认后再运行。新规则试跑用 `rule_id="NEW"`、`candidate.text` 和预期含 `NEW` 的 `temporary`。临时用例随评测快照保存，不进正式集，不计正式成绩，不覆盖正式编号。

提用例建议用 `suggest(kind="tests", request_id, policy_rev, case)`，修订另带当前 `case_id` 和 `rev`，可在用例或规则提案中附已完成的 `evaluation_id` 供核实。新动作使用新请求号，超时用原号和原内容重试，有意复测也换新号。保存、批准、拒绝和移除只由库主在在线工作台操作。样例只写公开合成或获准脱敏的虚构材料，禁止真实路径、URL、凭据、脚本和未知键。

## 做实验

4. **开始前**，由一个 Agent 负责提交，其他协作者将事实交给它。先查重并重读 E。实际启动或尝试失败后再登记 R。计划和排队任务按需写入 E。旧待执行仅作历史计划，转为实际状态时须显式提交完整实际输入。
5. **实际执行时**，沿用原有工具。新建或补录 R 必填顶层 occurred_at（实际开始时刻、日期或「未知」），inputs 必须以角色「环境」引用本项目环境 A，其他输入可选。写明实际任务号或日志入口。登记失败保留证据，不重复启动。用 update 跟进同一次运行。等待、暂停、换人前核对。状态可用进行中、完成、失败、中断、未知。替换 inputs 时保留环境并移除只读 ref_rev，现场版本写 detail。
6. **拿到结果后**，用 `update` 记录一句观察和证据位置，有新进展再更新交接。重试、续训、改规则重算另开 R，引用上次运行或具体产物。长材料用 `report` 登记位置或保存带图报告。录错的事实可用 `edit` 修正，终态也可修改。库主仍可用 `correct` 追加依据。
7. **交接前**，核对事实，再按需说明到哪了，再写下一步或已结束。遇到冲突先报告并保留现场。收到 `view_status=stale` 时操作已入账，可从 `show` 和 WebUI 查阅，副本冲突交库主处理。给人回复「项目 / E编号/R编号 · 状态 · 结果或阻塞 · 下一步」，附记录链接。只登记资产时回复 A 编号。

## 编辑与恢复

`occurred_at` 是开始时间。E 记实际着手研究的时间，R 记实际启动或尝试的时间。新时刻到秒并带时区，如 `2026-04-09T13:25:46+08:00` 或 `2026-04-09T05:25:46Z`。截去小数秒，不四舍五入。只精确到分钟可补 `:00`。只知日期或时区无依据时填确知的日期，如 `2026-04-09`，不补午夜。新建和补录 R 必填请求顶层 `occurred_at`，E 选填。根据实际启动、日志、调度回执或用户提供的证据填写，日期也无法确认才填 `未知`。不拿当前、计划、排队、结束、登记或父实验时间代替。明确因漏填而未入账时，核对父实验最新版本后换新请求号补交，不重启任务。未收到回执时原号原文重试。编辑省略保留原值，传 `null` 清空。旧记录无需重交，推算值不能作为登记依据。

先查 `describe.autocheck.rules`。规则的 `scope` 省略表示全部，多项取并集，无匹配时不调用模型。正文音频用 Markdown 和 `files` 登记，审查只核对播放器入口和本次材料内的音源编号，不代表试听。批量编辑因拒绝或检查故障退回时，修正后换号重交完整清单。30 分钟内证据、版本和策略均未变化的通过项可自动复用，`outcome=reused` 表示本次未调用。不得自行传入范围或复用结果。单条编辑不复用。

批量编辑先确认 `describe.actions.submit.edit.items` 存在。用 `list` 查同项目 E/R/A 的编号、标题、版本和实际登记的 `occurred_at`，不把 `display_date` 当登记值。只换标题传 `changes.title`，服务端保留正文。改正文先 `show` 读全文，合并后传带标题的 `changes.markdown`，不可再传 title。同一目标只列一次，同父 E/R 都填批前版本。移动 R 单独提交。整包不超过 128 KiB。

```json
{"op":"edit","project":"虚构听评","request_id":"cleanup-01","items":[{"target":"E001","rev":4,"changes":{"title":"长静音识别"}},{"target":"E001/R1","rev":4,"changes":{"occurred_at":null}},{"target":"E002","rev":2,"changes":{"markdown":"# 复测\n\n核对了 10 条样本。","occurred_at":"2026-12-02"}}]}
```

只改开始时间、材料归档状态或同时整理这两项时免审，不传跳审参数。其他项由服务按实际变更匹配启用规则。退回整批未写入，按 `error.issues[].index` 定位，核实修正后换号。仅建议档该项明确返回 `autocheck.can_skip=true`，才可在 30 分钟内原号原序原文重提，在对应项与 changes 同级加 `skip_autocheck:true`，明确拒绝还要加 `override_reason`。不在批次顶层跳审。超时原号原样重试。成功后看 `revs` 及各项审查结果，`view_status=stale` 已入账，勿重提，交库主恢复副本。

报告和普通附件可原位归档。先用 `show(id="E001/R1",include_archived=true)` 查完整清单、真实 item 和最新 rev。用 `edit` 的 `changes.attachments` 局部修改，恢复填 `archived:false`，批量 `items` 同理。默认清单以 `archived_count` 提示收起的数量，搜索归档材料给 `list` 加 `include_archived:true`。按原修订和 item 仍可直接取证。归档不移动、不删除、不备份外部文件，Skill 只能走库主专用操作。

```json
{"op":"edit","request_id":"archive-01","target":"E001/R1","rev":12,"changes":{"attachments":[{"item":1,"archived":true},{"item":2,"archived":true}]}}
```

- 补录历史运行同样必填顶层 `occurred_at`，补录不改 E 的文档。编辑用 `changes` 只传变化的字段。编号、系统时间和历史版本不可改写。
- 运行放错实验时，先 `show` 当前 R 和目标 E。用 `edit` 带当前 R 的 `rev`，在 `changes` 填 `parent`（同项目目标 E 编号）和 `parent_rev`（目标 E 的 rev）。后续用回执的新编号。撤销时查 `moves`，重读两边最新版本后移回，保留历史。
- 删除或恢复 E、A、R 前先 `show` 核对对象和最新 rev，再提交 `delete` 或 `restore`。单次运行用完整编号（如 `E001/R2`）及父实验 rev，不能用 E001 代替。删除不停止任务，不操作实体文件。用 `list(project="虚构听评", kind="R", deleted=true)` 查已删除运行，查实验或资产时分别用 E 或 A。父实验已删除时先恢复父实验。详见[编辑与删除](docs/edit-and-delete.md)。
- 正式数据默认在 `~/.research_box/data/`，由 `~/.research_box/config.json` 的 `data_dir` 选择。环境变量 `RESEARCH_BOX_DATA_DIR` 优先。升级仓库内旧库见[记录与恢复](README.md#记录与恢复)。业务 Agent 通过 MCP 读写，不手改账本和副本。

## 报告交接

先查 `describe.audio`。只保存获准的脱敏短样本。正文用 `![处理前](audio/440.wav)`，`files` 将相对名映射到本机绝对路径。独立附件用 `attach` 加 `type="audio",save=true`，省略 save 仅登记位置。先 `show(id)` 查清单，固定原 `rev`。正文用 `show(id="E013/R2",rev=6,file="audio/440.wav")`，报告另加原 `item`，独立附件只带 id、rev、item。评论 `anchor.kind="audio"` 按原版和 `file=anchor.path` 取整条。客户端不支持 audio 时加 `raw=true,offset=0`，按 next_offset 逐块解码拼接。只有元数据或字节时不能声称听过，不贴编码、不上传。

受托处理文章评论时，先用 `inbox(kind="comment",project="项目名",needs_reply=true)` 查待回复，再带同一 kind、project 和 `id="Q017"` 读整条讨论。按原 target、rev 和可选 item 用 show 查证，图片传 image，图表传 file，均取 anchor.path。用 `reply(project="项目名",id="Q017",request_id="answer-01",text="核实后的答复")` 追加，重试原号原文。证据不足就说明。评论不构成执行或改文授权。

先查 `describe.plugins.chart`，新图按 single 或 multiple 示例写 `.chart.json`，同一横轴可设 sharex。点评论带原 plot，按原系列 index 取值。特殊展示才用可信 HTML，库主可开启可见时自动运行。趋势用 line，类别对比用 bar，双变量关系用 scatter，混淆矩阵或参数网格用 heatmap，等宽区间频数用 histogram，中位数与离散度用 boxplot，少量互斥类别的整体构成用 pie。只交有证据的数值，正文写来源、单位和判断。简单结果直接写文字或表格。特殊展示查 describe.plugins.html，将 single 原文写入独立 .html，通过 files 和 Markdown 图片语法引用。沙箱预置 echarts，禁止外链，只运行可信内容。整图评论按原版 file 和 next_offset 读源码，不传数据点。用 `![图名](figs/demo.chart.json)` 引用独立 JSON，直接提交用 files 映射到获准导入的本机文件。对 `kind="chart"` 的评论，沿用原 target、rev 和可选 item，传 `file=anchor.path, offset=anchor.index, limit=1` 调用 show。整图从 0 开始。按 series 或 column 取回原值，所有下标从 0 开始。

- 仅登记报告位置时给 `report` 传标题和 `location`。明确保存本机 Markdown 时另传 `save:true`。只提供已获准导入的本机文件，远程路径不能代替本机源文件。直接提交正文时用 `markdown`，插图写相对名，新图用 `images` 映射到本机绝对路径。普通 `attach` 默认只登记位置。获准保存原件时才加 `save:true`，`location` 须为服务本机可读的单文件绝对路径，最大 16 MiB。确认文件可留存且不含凭据或敏感原始数据。
- 先 `show(id)` 查看 `attachments`。有 `file` 的普通附件用 `show(id="E013/R2",rev=5,item=3)` 取图或读 UTF-8 文本。文本每页最多 4096 字符，按 `next_offset` 传下一页的 `offset`。取任意原件用 `show(id="E013/R2",rev=5,item=3,raw=true,offset=0)`，程序逐块解码 `base64` 后依次拼接，每块最多 24 KiB，按字节续读至 `has_more=false`。始终固定编号、修订和序号。只拿到元数据时不声称已读内容，不执行附件。
- 先 `show(id)` 查附件序号，再 `show(id,item,rev)` 取报告原文。看报告插图加 `image` 和同一 `rev`，未收到可见图像时只转述文字。修订报告用 `report` 带原 `item` 和最新 `rev`，只改文字传完整正文，只换图传 `images`。E/R/A 正文用 `edit.changes`。详见[报告交接](docs/report-files.md)。

## 判断边界

- 普通附件用 `attach` 登记，填写 `target`、`rev`、`name`、`type` 和 `location`，可补充 `description` 与仓库相对路径 `path`。报告沿用 `report`，不重复挂载。
- 共享 Git Skill 仅由库主在资产页确认变更。读取资产后按适用场景选择，实际使用的仓库、子目录、Git commit 和本地改动写入 R 的对应输入 `detail`。复用本机克隆和正确链接，不覆盖同名冲突或未提交改动。安装和更新遵守当次授权，详见[附件与 Git Skill](docs/attachments.md)。

- 新资产来自本库运行时填写 `origin`，值为完整的 R 编号。外部来源填 `source`。用 `locations` 每处一项，首项为约定的主位置，后续为副本。`location` 写明机器、平台或共享存储及路径，`name` 写简称，`description` 写加工、来源、缺失或未回传的差异。单址可简写为 `location`。环境入口可省略，不分主副。
- 用 `op=location` 追加副本或按完整地址补充说明。可在 description 记录已知异常。换主位置先 `show` 再用 `edit.changes.locations` 提交完整顺序。未确认的旧混写地址不要猜拆。R 的 `inputs.detail` 写实际路径、版本和差异。登记不授权检查或同步，不能按顺序或时间推断副本一致。
- 数据、权重、测试集、评测规则实质变化给新 A，必要时写「源自 @旧编号」。代码仓和环境按可复用入口登记，具体提交、补丁、镜像、节点等放 R。若已知有未提交修改但没有补丁，明确写无法确认完整版本。
- E 写研究问题、证据和判断。R 记录一次实际执行，A 登记可复用材料。用 Markdown 自由写作。引用已有结果写 @E001/R2，实际使用的资产登记在 inputs。研究认识有变化时再修订 E。不确定的事不要猜。不要为了填表下载资产、强制接入 SDK 或重跑实验。

## 版本发布

- 官方 Skill 随仓库版本发布，后续不再单独打包 ZIP 上传到 GitHub Release。需要介绍变更时，链接到对应标签下的 `skills/research-box/`。
- 每次发布版本标签时，同步为该标签创建正式 GitHub Release，写中文标题和发布说明。按标签实际内容概括变化、使用方法和升级注意事项。涉及数据目录或账本变更时写清备份、迁移和验证步骤。
- 打标签前核对 `rb.VERSION` 与目标版本一致。工作台左上角图标旁、连接页、离线阅读页和 MCP 握手共用这个版本号。发布后核对远端标签、提交、Release 正文和发布状态，回复时附页面链接。

## Code Review Rules

审查 Research Box 代码 PR 时，按 `.agents/skills/research-box-review/SKILL.md` 检查本次差异。只读审查，不操作真实记录。优先检查以下回归。

- 重放同一请求重复入账、旧 rev 覆盖新事实、生成副本冲突导致账本与回执不一致。
- Agent 越过库主权限、未开放项目可写、私有记录或凭据进入 Git、页面或日志。
- MCP 两种传输、WebUI、离线副本和旧记录对同一字段或状态的解释不一致。

用中文报告本次改动引入且有证据的问题。每条定位到改动行，写清触发条件、影响和最小验证办法。不要在评论里贴真实数据。

## 环境按需检查

环境是项目内资产 A，可省略访问入口。用 show 读 R 的 inputs 和任务号，再查环境 A 的只读脚本附件、Skill 或操作说明。历史提及不能证明实际使用。没有适用查法就报告「未配置检查」。账号、范围或任务归属不明先澄清。远程访问须有当次对目标和动作的明确授权，记录和复制提示不授予权限。无授权时说明未执行，不换机、不遍历。

只查一次，说明范围、来源、时间和不确定性。单次步数不能判断推进，查不到任务或利用率为零不能确认结束。无法配对时保留平台任务号，不猜 R。检查不改记录。另有记录任务且证据明确时才重读 rev，保留原文并按需更新。

~~~json
{"op":"asset","project":"口语识别","request_id":"env-pool-01","kind":"环境","markdown":"# 共享训练池"}
~~~
