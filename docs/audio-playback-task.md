# 正文与普通附件的音频试听

给「具体实现」的开发与验收任务。基线 v0.0.34（b08ecb6）。用户授权开发、验收、Git push 和正式发布。目标是在读结论时就能听到对应的几条样本，换一个 Agent 也能按原修订取回同一段声音。

**一份音频有两种放法，共用一个播放器和一套原件读取逻辑。** 要结合上下文解释的声音插入正文，独立材料放附件。同一份样本不要求重复登记。本期不做数据浏览器、目录扫描、波形、切片、同步播放、自动转写或转码。无需接入外部服务或 HTML 图表沙箱。

## 1. 给 Agent 的最小用法

先 `describe()` 查 `audio`。只保存获准留存在本库、可供对应客户端读取的样本。录音可能包含身份和谈话信息，优先选取必要、脱敏的短片段。以下编号和路径均为虚构。实际提交前用 `show` 查最新 `rev`，每个新动作换请求号。

### 在正文对照试听

~~~json
{
  "op": "report",
  "request_id": "listen-01",
  "target": "E013/R2",
  "rev": 4,
  "title": "句首识别对照",
  "markdown": "## 样本 17\n\n请对照两段录音开头的第一个字。\n\n![处理前](audio/17-before.wav)\n\n![处理后](audio/17-after.wav)",
  "files": {
    "audio/17-before.wav": "<本机绝对目录>/17-before.wav",
    "audio/17-after.wav": "<本机绝对目录>/17-after.wav"
  }
}
~~~

- E、R、A 和已保存 Markdown 报告共用 `![可读名称](audio/样本.wav)`。名字写清样本及差异。直接提交沿用 `markdown + files`，编辑用 `changes.files`。已有本机报告可用 `report(location=绝对路径,save=true)`，按原有边界导入正文直接引用的相对文件。
- 只改文字复用已存声音。只换音频用同一相对名传新的 `files`，报告带原 `item`，其他正文走 `edit`。旧版保留原声音。普通链接、路径文字、代码块和裸 `<audio>` 标签不触发导入或播放。

### 作为一份独立附件

~~~json
{
  "op": "attach",
  "request_id": "listen-02",
  "target": "E013/R2",
  "rev": 5,
  "name": "样本 18 · 远场原声",
  "type": "audio",
  "location": "<本机绝对目录>/18.wav",
  "save": true
}
~~~

复用 E/R/A 的 `attach`，新增用途 `type="audio"`。仅 `save:true` 保存原件。省略或 false 仍可登记远程位置，不读文件，不显示播放按钮，不自动下载。已有普通附件按原补存规则办理。已保存为 `other` 的老音频按已存文件名及实际内容识别，能确认就允许播放，无须重新登记或改写旧事件，绝不去找历史来源。

## 2. MCP 读取和能力发现

无需新增工具或要求 Agent 知道数据目录。`show(id)` 先看 `files` 与 `attachments`，已存报告先带 `item` 读正文清单。清单能区分音频、图表、图片、仅位置、原件缺失，列出可读名、MIME、字节数和相对名或序号。默认不返回音频内容。举例假设同一修订中报告为附件 3，普通录音为附件 4。

| 需要做什么 | 调用 |
| --- | --- |
| 读取 R 的正文清单 | `show(id="E013/R2")` |
| 听 R 正文中的一段，假设正文直接引用了该相对名 | `show(id="E013/R2",rev=6,file="audio/run.wav")` |
| 找到报告中的音频 | `show(id="E013/R2",rev=6,item=3)` |
| 听报告中的处理前样本 | `show(id="E013/R2",rev=6,item=3,file="audio/17-before.wav")` |
| 听独立附件 | `show(id="E013/R2",rev=6,item=4)` |
| 分块取回上述报告样本 | `show(id="E013/R2",rev=6,item=3,file="audio/17-before.wav",raw=true,offset=0)` |
| 分块取回独立附件 | `show(id="E013/R2",rev=6,item=4,raw=true,offset=0)` |

1. 每次只取指定的一段，必须带 `rev`，运行用父实验修订。`project` 若给出必须匹配。先按现有 `at_revision` 定位记录、报告或普通附件，再核对路径、类型、大小、摘要。出错不能回退到最新版本、同名文件或外部路径。
2. 正常取音频时，返回文本元数据与一个标准 MCP `audio` 内容块，包含 `type="audio"`、`mimeType="audio/wav"` 等实际类型和 `data`（原始音频字节的 Base64）。`structuredContent` 与文字结果只存元数据和取原件提示，避免重复传大段编码。沿用 [MCP 工具返回格式](https://modelcontextprotocol.io/specification/2025-11-25/server/tools#tool-result)，HTTP 和独立 stdio 一致。
3. 客户端不支持音频、文件较大或需要程序处理原始字节时，允许直接 `raw=true`。共享普通附件已有 24 KiB 分块逻辑，返回 `base64/offset/next_offset/total/has_more`，以字节计。固定原定位字段，逐块解码后顺序拼接，末块结束。普通听音请求禁止 `offset/limit`，原件模式只用 `offset`。不要让图表和 HTML 的分页被当成音频原件读取。
4. **取得原件不等于听过。** 只拿到路径、文本元数据或字节时，Agent 只能说明取得了什么。实际获得可理解的音频输入后才可给听感判断。不要把整段 Base64 写回报告、日志或对话，不自动上传到转写服务。
5. 在 `describe.audio` 给出支持的后缀、大小限制、`markdown` 引用、`files` 映射、附件请求、上述三种听音定位和 `raw` 续读示例。`describe.actions`、`submit/show` 工具说明和 schema 让未装 Skill 的 Agent 也能发现。音频沿用随文文件载体，独立于 `describe.plugins` 的图表名单。同步官方 `skills/research-box/SKILL.md`、AGENTS、README、接口和报告/附件说明，给出一组可运行的双样本示例。使用合成测试音，不使用真实语音资料。

## 3. WebUI 只做一个轻量播放器

- 正文引用处依次显示可读名称、播放控件和「下载原件」。已存音频附件在附件行就能播，原位置与说明仍可折叠。两处共用浏览器原生 `<audio controls>`，支持播放、暂停、拖动进度及平台提供的音量控制。禁止自动播放、自动连播和循环，不改系统音量。短标题和键盘操作可用，窄屏不撑宽正文。
- 打开页面、报告、附件或滚入视口都不传输音频本体。首次点「播放」才加载所选原件。`preload="none"` 只是[浏览器提示](https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Elements/audio#preload)，以真实请求数验收。首版针对小样本，直接用已校验的 `/api/file` 或 `/api/attachment` 下载字节，设为已识别的音频 MIME 并在本页创建 Blob URL 给播放器。无需新增媒体服务、流式接口或服务器转码。首次点击应直接开始播放。若浏览器拦截，保留可手动播放的控件。
- 同一工作台页面内最多一段在播，包括正文、报告、附件和抽屉。切换时暂停上一段，保留暂停位置。快速先点甲再点乙，迟到的甲不得抢播。收起所在运行或报告、关抽屉、切换记录、修订或重绘移除播放器时停止相关播放，取消悬挂请求并回收失效 Blob URL。禁止看不见的音频继续播放。
- 仅位置明确标注。已存但客户端无法解码时提示「当前浏览器无法播放，可下载原件」，保留下载。缺失或损坏单独提示，不能冒充解码失败。离线快照只给图注和回工作台试听提示，不嵌字节。下载不改文件名、音质或原始字节。
- 正文音频允许**整条评论**，延续悬停和键盘聚焦入口，不遮挡播放条。`anchor.kind="audio"`、`path`、可选标题，配原 `target/rev/item` 和服务端核对的文件摘要。不能冒用图片坐标、图表下标或自定义时间段。`inbox(kind="comment")` 与 `reply` 沿用原接口，接手时按原修订和 `file=anchor.path` 听取。替换同名样本后旧评论不漂移，查看评论不自动出声。评论范围仍限文章，独立附件不扩展评论入口。

## 4. 实现边界

**格式与保存。** 首版支持语音实验常见的 PCM WAV、MP3、FLAC 和 Ogg 容器的 Opus/Vorbis，后缀 `.wav/.mp3/.flac/.ogg/.opus` 大小写不敏感，优先保证 16 kHz 单声道 16 位 PCM WAV 全流程。MIME 对应 `audio/wav`、`audio/mpeg`、`audio/flac`、`audio/ogg`。依据实际容器和音频特征校验，不能只信文件名或 `type`。允许带常见元数据的文件。检测只决定格式和类型，能否解码由实际客户端决定。正文假音频、空文件、明显损坏或类型不匹配拒绝导入并指明相对名。普通附件保持通用原件保存语义，无法确认是支持的音频时保存为普通原件并回执「仅可下载」，不得伪造播放成功。复用单文件 16 MiB、单次随文导入 64 MiB、每篇 64 项、本机路径限制、去重与历史存储。只读登记的文件，不遍历同目录。

| 位置 | 在 v0.0.34 上需特别注意 |
| --- | --- |
| `validation.py`、`tools.py` | `SUBMIT_TYPES` 加 audio。`read_args` 当前仅允许普通附件用 raw，精确扩展为可按 file 取音频，实际类型在读取该修订后复核。禁止与 `image`、图表分页或错误的 `item` 混用 |
| `report_files.py`、`history.py` | 两种入口共用一个音频识别函数。随文使用 `figures` 的 `type="audio"`、`mime`、`size` 和原有 digest。`prepare`、`manifest` 对音频分流，不能要求存在 `charts/audio.js`，也不把它交给 JSON、HTML 或图片解析器。普通附件沿用 `attachment_file`，扩展 `apply_attachment` 的 MIME 校验，保持历史回执可重放。图片 `FORMATS` 保持专用，避免把音频当图片 |
| `reader.py`、`service.py` | `read_document` 的 file 分支优先识别音频，`read_attachment` 复用同一内容输出。区分 Web 下载原字节与 MCP raw 分块。`tool_reply` 目前把所有二元组硬编码为 image，按校验过的 MIME 区分 image 与 audio。图表及普通附件下载仍走原路，音频下载以附件形式返回，不能按 JSON 发送。清单避免逐条读完整音频，实际取件必须校验摘要 |
| `reader.js`、`reader.css`、`reader.html` | `illustration` 在图表分派前按已存音频标志分流，`attachmentView` 复用相同控件。采用 Blob 时仅给工作台 CSP 增加 `media-src blob:`，不放行任意 URL，不放宽 HTML 图表沙箱的 `media-src 'none'`。已有同名路径按修订存档类型解读，禁止绑错类型 |
| `questions.py`、`questions.js` | 补齐锚点校验、文章判定、显示定位和历史回看。按类型区分音频和图片，不能只检查存在 mime。原来只认文本、图片和图表的入口与报错同时更新 |

沿用 `commands.commit`，先判重再读来源，审查指纹纳入声音摘要。AutoCheck 只获原有正文、媒体名和用途等必要元数据，禁止把音频内容、Base64、导入绝对路径传给模型。重放不探测来源，不改旧事件。原件丢失不影响正文及其他样本。无需改数据目录布局。若新增模块，更新 `docs/development.md` 归属表及 Web 模块白名单。

## 5. 验收和发布

只用隔离临时库、合成测试音和假模型。保留生成方法，真实浏览器测试可静音，通过媒体状态和原始字节判断，不更改用户系统音量。

1. **陌生 Agent 交接。** 按 `describe.audio` 提交两段不同频率的合成 WAV 和一个音频附件。移走临时源，重启。分别经 HTTP 与独立 stdio 读取正文、报告、附件，核对 `audio` 块的 MIME 与解码字节。跨多块 raw 还原后与各自原件逐字节一致。无网页服务时 stdio 仍可查和取回。默认清单与 `structuredContent` 不重复夹带音频。
2. **实际播放。** Playwright + Chrome 打开多样本报告，确认点播前音频请求为 0。首点仅请求所选样本，验证 loadedmetadata、时长、currentTime 推进、暂停和跳转。先后及快速交替点击、折叠切页、窄屏、下载、仅位置、丢失和不支持的编码逐项验证。覆盖支持格式的识别和原件取回，分别列出已实际播放和只验证了识别的格式。不要用播放器图标出现代替播放验收。
3. **修订和权限。** 测 E/R/A、两种报告导入、补存、只改文字、同名换音、旧版整条评论与回复、运行移动和恢复。旧 `other` 已存音频仅查库内原件。错误项目、版本、序号、超限、伪文件、目录越界、远程路径、审查退回、相同请求重放和审查时换文件不串件、不重复入账。备份恢复后仍可听。
4. **回归。** 原七类图、HTML 沙箱、正文图片、普通附件、原评论、图表和 HTML 分页不变。按开发规约跑 Python、前端和浏览器回归，更新示例和官方 Skill。按根目录规约核对版本，提交本文和实现，推送提交及标签，创建中文正式 GitHub Release。说明备份完整数据目录、旧客户端回退兼容、格式与客户端限制。核对远端提交、标签、发布正文、状态和 CI，报告实际验收、未覆盖项及发布链接。
