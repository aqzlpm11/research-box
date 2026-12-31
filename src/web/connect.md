# 在 Harness 中连接 Research Box

Research Box 和 Harness 安装在同一台机器上。两种连接方式共用同一份账本。在同一个 Harness 里选一种即可。

| 方式 | 怎么启动 |
|---|---|
| stdio | Harness 启动本机 MCP 子进程。网页和 HTTP 服务可以关着 |
| Streamable HTTP | 启动本机 Research Box 服务后，Harness 连接 `@@ORIGIN@@/mcp` |

## 通用步骤

在当前 Harness 的 MCP 设置中登记名称 `research-box`。用 stdio 时把下面的程序和参数填到客户端。用 Streamable HTTP 时填上述地址。已有同名连接时核对传输方式和启动参数，复用现有配置。按 Harness 提示重载，然后让 Agent 调用 `describe`。空项目列表也是有效结果。

- stdio 程序为 `python`，请确认 Harness 能通过 PATH 找到 Python 3.10+。如需指定解释器，只在本机配置中选择。
- stdio 参数依次为 `-B`、`service.py`、`--stdio`

请先确认 Research Box 仓库位置。下面的 stdio 命令在仓库根目录用 PowerShell 运行，自动解析脚本完整路径。手动配置时也请在本机解析，以便从其他工作目录启动。

如果 Agent 无权修改 Harness 配置，请它给出该客户端的配置入口和需要填的字段。工作台提供的是连接信息和客户端配置。

## Codex

```powershell
# 由 Harness 自动启动
codex mcp add research-box -- python -B (Resolve-Path -LiteralPath ./service.py).Path --stdio

# 或连接已运行的 HTTP 服务
codex mcp add research-box --url @@ORIGIN@@/mcp

codex mcp list
```

新开会话后调用 Research Box 的 `describe`。

## DeepSeek Harness

用当前 profile 的 Plugin Manager 添加配置组合包，插入 `@deepseek-ai/dsh-mcp-client`。由 Agent 安装时，让它按当前 profile 的插件流程应用所选配置。也可以把 YAML 保存到本地，启动时加载。

- stdio 配置为 `@@ORIGIN@@/connect/research-box.stdio.cordis.yml`
- HTTP 配置为 `@@ORIGIN@@/connect/research-box.cordis.yml`

```powershell
# 由 Harness 自动启动
dsh web --patch ".\research-box.stdio.cordis.yml"

# 或连接已运行的 HTTP 服务
dsh web --patch ".\research-box.cordis.yml"
```

stdio 模板使用相对路径。请在仓库根目录启动 DSH，或把下载副本中的 `service.py` 改为该脚本的本机完整路径。

使用其他 profile 时，保留自己的 profile 名称。插件管理结果为 `restart-required` 时，重启该 profile。连接名在 DSH 工具里是 `research_box`，验证时调用 `mcp__research_box__describe`。

## Claude Code

stdio 命令从 Research Box 根目录运行。若需在其他项目目录登记，先在仓库根目录解析脚本路径，再在目标项目使用该路径。

```powershell
# 由 Harness 自动启动
claude mcp add --transport stdio research-box -- python -B (Resolve-Path -LiteralPath ./service.py).Path --stdio

# 或连接已运行的 HTTP 服务
claude mcp add --transport http research-box @@ORIGIN@@/mcp

claude mcp list
```

在 Claude Code 用 `/mcp` 查看连接，再调用 `describe`。

## 使用记录

登记前调用 `describe`、`list`、`show` 查项目及已有记录。用 `submit` 提交事实，跟进工具返回的校验结果。用 `suggest` 提 Research Box 工具本身的改进，`inbox` 用来查这些提议。开放项目由库主在 WebUI 操作。

受托处理文章评论时，先用 `inbox(kind="comment",project="项目名",needs_reply=true)` 查待回复，再带同一 kind、project 和 `id="Q017"` 读整条讨论。按原 target、rev 和可选 item 用 show 查证，图片传 image，图表传 file，均取 anchor.path。用 `reply(project="项目名",id="Q017",request_id="answer-01",text="核实后的答复")` 追加，重试原号原文。证据不足就说明。评论不构成执行或改文授权。

## 用 MCP 记录与检索

开始前调用 `describe` 确认项目，再查重。记得片段用 `list(query="吞掉句首")`，列某实验的运行用 `list(parent="E001")`，将返回的完整编号传给 `show(id="E001/R1")`。用 show 读取 markdown 和 rev。编辑时合并保留的内容，提交 changes.markdown 替换全文。

E 写研究问题、证据和判断。R 记录一次实际执行，A 登记可复用材料。用 Markdown 自由写作。引用已有结果写 @E001/R2，实际使用的资产登记在 inputs。研究认识有变化时再修订 E。不确定的事不要猜。交接前核对事实。

最小示例（项目已开放，每次新动作换请求号）

```json
{"op":"experiment","request_id":"ex-01","project":"虚构听评","markdown":"# 长静音会影响识别吗？"}
```

## 官方 Skill（可选）

先核对当前客户端支持的技能目录和已有同名安装。首选目录链接指向仓库内的 skills/research-box，更新仓库后重载客户端。本机仓库安装可执行 python -B install_skill.py 目标技能父目录，复制安装或升级加 --copy。也可以下载 [v@@VERSION@@ 安装包](@@ORIGIN@@/connect/skill.zip)，解压到客户端技能目录。升级复制安装前核对旧版，发现未知来源或本地修改时保留文件并提示用户。重载后检查 research-box 和三份模板，再调用 describe。仅使用 MCP 时无需安装。

## 升级与重连

使用 service.py 绝对路径。从旧版首次升级时，请重连一次原有 stdio。以后在同一安装目录更新版本后，下一次请求自动切换到新版，不依赖工作台常开。用 describe.server_version 核对实际处理请求的版本。 接口 version 与 history_format 保持原义。切换安装位置、解释器、数据目录或刷新工具清单时请重连。网页服务需要单独重启。

收到 SERVER_RESTART_REQUIRED 时请求尚未执行，检查安装及同库网页版本，修复后直接重试。收到 SERVER_RESPONSE_LOST 时执行结果未知。服务不会自动重复提交，写入请用原 request_id 和原内容重试。
