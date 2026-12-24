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

## 用 MCP 记录与检索

开始前调用 `describe` 确认项目，再查重。记得片段用 `list(query="吞掉句首")`，列某实验的运行用 `list(parent="E001")`，将返回的完整编号传给 `show(id="E001/R1")`。原文在 R 的 `body_text` 或 E/A 的 `sections[0].body_text`，旧 `body` 只含格式化字段行。

只记这次新知道的事。用 `body` 写原话，可含多段、标题和代码。实际用过的资产尽量登记在 `inputs`。整体判断、分工或下一步变化时再更新 `handoff`。不确定的事不要猜。交接前核对事实。

最小示例（项目已开放，每次新动作换请求号）

```json
{"op":"experiment","request_id":"ex-01","project":"虚构听评","title":"长静音会影响识别吗？"}
```
