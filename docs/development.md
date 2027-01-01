# Research Box 开发规约

适用于维护工具本身的 Agent 和开发者。登记科研事实按根目录的 [AGENTS.md](../AGENTS.md) 操作。下表列出当前职责。重构基线和 A1–A13 验收用例见[改造与验收任务书](architecture-refactor-task.md)。

## 改之前

1. 先读当前改动、相关入口和最接近的测试。用一句话说明用户能观察到的目标。纯重构要说清哪些行为保持不变。
2. 找到负责这条规则的模块，沿一条真实调用路径确认还有谁使用它。优先改已有实现。只有出现独立职责、重复需求或可单独验证的边界时才分文件。
3. 先写能区分正确与错误结果的例子。改历史、回执或权限时先固定旧行为。只用临时库、虚构材料和假模型，遵守本次授权。保留其他人的未提交工作。

## 改在哪里

以下路径相对 `src/research_box/` 或 `src/web/`。同一行列出需要核对的入口，不要求每次全改。

| 变更 | 先看这里 | 守住的边界 |
|---|---|---|
| E、R、A 字段、状态与引用 | `validation.py`、`catalogue.py`、`relations.py` | 规则在服务端定义。界面提示和 MCP 说明与它对齐 |
| 提交、重试、审查 | `commands.py`、`autocheck.py` | 正式记录统一经过 commit。重放已成功请求不再调用模型 |
| 规则提案 | `rule_proposals.py`、`rule-proposals.js` | 提案独立保存。库主审批和手动保存共用策略校验。锁内先核对中断决定，再改策略 |
| 规则测试用例与评测 | `rule_tests.py`、`rule-tests.js` | 正式用例版本、提案、库主决定和评测快照保存在本机数据目录的 `autocheck-tests.local.json`。评测复用审查的范围、上下文和模型路径，不写正式账本、策略、审查记录或统计。`tools.py`、`service.py` 保持薄入口，`autocheck.js`、`rule-proposals.js` 和 `rule-tests.js` 只做对应界面接入，不覆盖未保存的规则草稿。管理动作仅走库主路由，MCP 与 Web 共用核心服务 |
| 审查记录 | `review_log.py`、`review_store.py`、`review-log.js` | SQLite 连接、建表、迁移和增量汇总归 review_store，审查语义、核账和筛选归 review_log。仅库主可见。诊断失败不影响入账，放行用已校验事件补齐 |
| 文件、旧账本、生成副本 | `storage.py`、`history.py`、`projections.py`、`report_files.py` | 已入账事实优先。历史读取不访问导入源，副本冲突不覆盖 |
| 库主已阅 | `reading.py`、`reading.js` | 本机偏好锁内单调合并，只比较已阅与当前版本，沿用 Markdown 分块 |
| 查询与阅读 | `retrieval.py`、`reader.py`、`reader.js` | MCP 与页面使用相同的编号、修订、报告序号和关系语义 |
| 工具、传输、库主动作 | `tools.py`、`service.py`、`environment.py` | 两种 MCP 共用分派。库主权限、来源校验、操作确认留在入口 |
| 版本、配置与本机检查 | `service.py`（stdio 请求前检查安装与同库网页标记、切换新版处理进程）、`__init__.py`、`settings.py`、`environment.py` | `rb.py` 保留维护命令和兼容导出。升级保留客户端连接，禁止自动重放写入。导入模块不创建库。环境检查只在库主确认后执行 |
| 页面交互、设置和标注 | `web.js`、`controls.js`、`editor.js`、`autocheck.js`、`questions.js` 及对应后端 | 离线阅读独立工作。密钥和本机私有配置不进入页面数据、MCP、账本或日志 |
| 随文文件与图表证据 | `report_files.py`、`chart_group.py`、`charts.py`、`line.py`、`questions.py` | `report_files.PLUGINS` 是唯一名单。按原修订解析证据，处理器的 `chart_value` 解释真实下标和原值 |
| 音频 | `audio.py`、`report_files.py`、`reader.py`、`audio.js` | 按实际内容识别，按修订取件。正文和附件共享播放状态，只在点击后创建 Blob |
| 自定义 HTML | `html_chart.py`、`charts/html.js` | 后端只处理原文、摘要和分页。reading.py 管库主偏好。默认手动，明确开启后仅当前可见文章自动创建隔离子文档，禁止向父页传递执行权限 |
| 图表显示 | `charts/index.js`、`charts/engine.js`、`charts/<类型>.js` | index 管加载和释放，chart.js 管子图布局和横轴协调，engine 按原始序号管理分类范围，处理按钮和手势，饼图在 `charts/pie.js` 按扇形判断，类型的 `create(data)` 管绘制、说明、命中和定位 |

## 写代码时

服务读取通过 `history.ReadCache.current` 核对完整账本字节。试写用 `fork`，只追加请求和版本索引，不修改旧回执。正式落盘、发布后才复用写入结果。新增派生数据要明确何时作废，不能凭账本序号推断文件、偏好、评论或审查数据库未变。恢复仍单独生成旧副本。回归见 `tests/test_refresh.py`。

- 一个事实只有一处负责解释。新功能先问能否复用已有动作、附件、查询或模板。通用代码中又要按业务类型分支时，先看能否把差异交回对应模块。
- 小函数可以留在使用它的文件。避免只有转发的一层、无明确归属的 `utils`、推测性的抽象和重复注册。目录与行数不作为质量指标。
- 内部模块直接依赖职责所有者，避免循环导入、依赖脚本拼接顺序、越过公开入口修改其他模块的状态。只给外部兼容入口保留必要的转发。
- 研究数据与显示分开。改变图形、筛选、平滑和单位格式不能改变原值、历史证据或提交内容。主页面不执行报告里的脚本。随文 HTML 仅在独立沙箱子文档中执行。历史始终手动。
- 引入依赖要能说清替代了哪段维护工作、对本机启动和离线阅读的影响。第三方原件、来源、版本和许可一起维护，业务修改留在本项目代码。

## 交付前

- 修复缺陷要能复现原问题。重构至少保留一条旧行为对照。测试验证返回值、持久化结果及用户动作，避免只验证文件名、函数名或源码片段。
- 按改动范围运行相关测试及 [CI 检查](../.github/workflows/portability.yml)。改 WebUI 要实际走通交互。改协议核对 stdio、HTTP、describe 和示例。改持久化核对旧历史、重复请求、旧 rev 及失败恢复。
- 同步受影响的使用说明、官方 Skill、模板和接口例子。行为没变就不重写历史任务书。清理本次临时写入的调试逻辑、重复入口和试验文件，检查最终差异。
- 交接说明改了什么、规则现在归谁、怎样验证、哪些尚未验证。发布仅按用户授权及根目录规约进行。

## 本机验证

在仓库根目录使用临时用户目录运行 `python -X utf8 -B -m unittest discover`。其中 `tests/test_architecture.py` 用 AST 检查反向依赖。前端运行 `node --test tests/test_markdown.js tests/test_line.js`，语法检查范围见 CI。改规则用例时设置专用测试浏览器目录 `RB_TEST_CHROME_PROFILE` 并运行 `python -B -m tests.browser_rule_tests`。改音频时运行 `python -B -m tests.browser_audio`，本机有 FFmpeg 时同时生成压缩格式样本。改图表时另用已安装的 Playwright CLI 和 Chrome 运行 `python -B -m tests.browser_charts`。改运行输入或资产抽屉时运行 `python -B -m tests.browser_assets`。改策略保存或审查记录时运行 `python -B -m tests.browser_autocheck`。浏览器测试使用临时库，不需要启动日常服务。

在线工作台通过 `web.js` 装配，控件从 `controls.js` 导入。新增普通模块须在服务白名单登记。图表类型通过后端名单自动发现。离线页只内嵌阅读器和固定依赖，改模板时保留原始快照数据声明及签章检查。
