# Research Box 单项设计 · 附件与 Git Skill

**状态　已实现附件索引和 WebUI 管理。** 本文补充[主设计](interface.md)第 3、5、8 节。第 4 节的安装和版本管理由业务 Agent 在获得授权后完成。

普通 `attach` 默认只登记位置。获准保存原件时才加 `save:true`，`location` 须为服务本机可读的单文件绝对路径，最大 16 MiB。确认文件可留存且不含凭据或敏感原始数据。`report` 可另行保存 Markdown 和直接引用的插图，沿用附件序号。报告修订与读图以[正文图片与报告修订](report-files.md)为准。

## 1. 一个决定

实验 E、运行 R、资产 A 共用一个可选的 `attachments` 列表。每项指向一份已有材料。**Skill 是指向 Git 仓库中某个目录的附件。** 一个资产可以挂多份 Skill，同一份 Skill 可以被多个资产引用。无需独立 K 编号、Skill 目录页或安装状态表。

| 想表达的内容 | 放在哪里 |
|---|---|
| 这台机器是什么、用来做什么 | 环境资产 A 的正文 |
| 在这台机器上如何提交交互式任务或批处理任务 | A 下两份不同的 Skill，用说明区分适用场景 |
| 这次选择了什么方法，实际用了哪个版本 | R 的对应输入项 |
| 本次训练的 Loss 图 | 独立图片用 attach 加 save，结合文字分析时插入 R 正文 |
| 跨多次运行的消融分析 | E 的附件，摘要中引用相关运行 |

## 2. 附件字段

| 字段 | 要求 | 含义 |
|---|---|---|
| `name` | 必填 | 能让人和 Agent 区分用途的短名称 |
| `type` | 必填 | 初始支持 `document`、`report`、`image`、`audio`、`script`、`skill`、`other` |
| `location` | 必填 | 一般附件填原文件位置。Skill 填可克隆的 Git 仓库地址，允许本地 Git 路径 |
| `description` | 可选 | Skill 建议写适用场景。沿用现有 `report` 接口时由可选的结果摘要填入 |
| `save` | 可选 | 普通 attach 用布尔值 true 保存原件，省略或 false 不读文件 |
| `path` | 可选 | 仓库内相对路径。Skill 指向包含 `SKILL.md` 的目录，省略时使用仓库根目录 |

只导入 `location` 指向的文件。`path` 只作说明。可通过服务的 `RESEARCH_BOX_IMPORT_DIR` 限制目录。远程位置只能留索引。补存用最新 rev、新请求号和原名称、类型、位置、子路径，保留原说明与序号。已存文件不覆盖。`type="report"` 也只存原件，可编辑文章用 `report`。

先 `show(id)` 查看 `attachments`。有 `file` 的普通附件用 `show(id="E013/R2",rev=5,item=3)` 取图或读 UTF-8 文本。文本每页最多 4096 字符，按 `next_offset` 传下一页的 `offset`。取任意原件用 `show(id="E013/R2",rev=5,item=3,raw=true,offset=0)`，程序逐块解码 `base64` 后依次拼接，每块最多 24 KiB，按字节续读至 `has_more=false`。始终固定编号、修订和序号。只拿到元数据时不声称已读内容，不执行附件。

工作台按内容预览静态 PNG、JPEG、WebP（最多 2400 万像素）。其他文件只可下载。离线 HTML 和 Markdown 不含文件字节。升级前停止写入，备份整个数据目录，包含 `history.jsonl` 和 `images/`。旧库无需迁移。保存过新附件后，旧版可能无法重放新事件，禁止用旧版继续写入。回退时保留新版数据并恢复升级前备份。详见[附件保存与读取](attachment-files-task.md)。

归属由父对象确定。无附件时返回空列表，WebUI 不展示空栏目。Git 仓库位置和仓库内路径分开保存，方便多个 Skill 共用一次本地克隆。

以下为虚构环境资产的读取结果节选。两种提交方式各有适用场景，无需选出唯一默认值。

```yaml
id: A023
title: GPU 计算平台
attachments:
  - name: 平台手册
    type: document
    location: "lab-a:/docs/manual.pdf"
  - name: 交互式调试
    type: skill
    description: 已有交互节点时用于短时调试
    location: "https://git.example.invalid/lab/skills.git"
    path: gpu/interactive
  - name: 批量训练
    type: skill
    description: 通过队列提交长任务，适用于需保留任务号的训练
    location: "https://git.example.invalid/lab/skills.git"
    path: gpu/batch
```

## 3. 读写与防呆

通过 MCP `submit` 登记一份普通附件，例如

```json
{
  "op": "attach",
  "request_id": "curve-01",
  "target": "E013/R1",
  "rev": 2,
  "name": "验证集 Loss",
  "type": "image",
  "location": "lab-a:/runs/1/loss.png",
  "description": "第 8 轮后趋于稳定"
}
```

回执的 `item` 是该修订内从 1 开始的附件序号。MCP `show` 在返回对象顶层给出 `attachments`，读取整个 E 时各 R 的附件在对应的 `sections` 项内。旧式 CLI 另保留 `reports` 字段供兼容。子路径统一以 `/` 分隔，根目录省略 `path`。

库主在资产详情选择「挂载 Skill」，填写名称、仓库位置和可选的子目录与适用场景。展开已有 Skill 可修改或撤下。三个操作均需预览并确认，分别对应 WebUI 的 `attach_skill`、`update_skill` 和 `withdraw_skill`。修改和撤下以资产修订号和附件序号定位，修订变化时先刷新再操作。

- **读取**。MCP 的 `show` 随父对象返回附件元数据。WebUI 在详情页显示附件名和类型，展开可见说明、位置和仓库子目录。读取时不访问地址、不下载内容、不安装 Skill。
- **登记**。沿用 `submit` 的请求号、目标编号和修订号。增加一个 `attach` 动作，内容为一条附件。Agent 可挂普通材料。共享 Skill 只挂在资产下，由库主在 WebUI 确认挂载、改指向或撤下。撤下仅影响当前索引，保留历史，不删除本地文件或 Git 内容。
- **检查**。同一父对象内，相同的类型、位置和子路径只挂一次。不同子目录可以共用同一个仓库。子路径不得为绝对路径或包含 `..`。Skill 登记时只检查格式，实际安装时才核对目录和 `SKILL.md`。
- **兼容**。原有 `report(title, location, summary?)` 映射为 `type=report`，标题和摘要分别对应 `name` 与 `description`，只保存一份。已有简短操作说明和历史 K 引用继续可读，不强制迁移成 Git Skill。

## 4. Agent 如何使用和改进 Skill

1. **发现与选择**。读取 A023，按任务选择「批量训练」。若多份说明都适用且选择会改变执行方式，先说明差异再确定。普通附件不作为可安装 Skill。
2. **按需安装**。由业务 Agent 在本机复用已有克隆，缺少时在获得相应访问授权后克隆一次。核对目标子目录，把该目录软链接到当前 Harness 的 Skill 目录。已有正确链接则复用，遇到同名冲突不覆盖。若 Harness 不支持链接，沿用其原生安装方式并注明副本不会同步。Box 第一版无需提供安装器。
3. **记录实际版本**。如果本次实验依赖该 Skill，在对应资产输入的 `detail` 中写明仓库、子路径和实际使用的 Git commit。多份分别列出。存在未提交修改时还要注明改动或补丁位置。Box 的 `rev` 只描述索引变化，无法代替 Git commit。
4. **维护与回馈**。软链接让使用端与本地 Git 工作区共享内容。更新前检查本地改动，不能覆盖未提交工作。改进在本机完成，按授权提交、推送或发起合并请求。其他使用者在主动更新后获得新版。读取资产、安装或编辑均不触发自动拉取或推送。

如果两个任务需要不同提交，使用两个本地工作目录，避免切换共享克隆影响另一项任务。资产只保存长期入口，运行保留当时版本，安装状态由各 Harness 自行管理。

**授权边界。** 已登记的 Skill 说明怎样操作。安装、联网、访问服务器、推送 Git 仍遵守用户当次授权和工作区约束。附件不保存凭据或带签名的链接。

## 5. 最小验收

1. 无附件的数据资产正常显示。环境资产挂两份同仓不同路径的 Skill 后，一次 `show` 即可区分二者，读取不触发网络访问。
2. Agent 只选用其中一份。重复安装复用原克隆和链接，同名异源的链接保持原状。
3. 修改本地 Skill 后 Git 工作区能看到差异，未经授权没有推送。升级后，旧 R 仍能定位原提交和子目录。
4. 原有训练曲线和 HTML 报告可从所属 R 或 E 找到，附件列表不重复显示，也不执行外部内容。

## 音频附件

独立录音用 `type="audio"`，明确获准后加 `save:true`。仅位置不播放。无法识别时仅下载，旧 other 附件根据库内已存文件名和内容识别，不回读来源。普通附件不开放文章评论。见[音频交接](interface.md#音频交接)。
