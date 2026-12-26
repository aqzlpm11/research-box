# 文章评论

v0.0.24 起，工作台只在 E、R、A 的 Markdown 正文和已保存的报告中提供新建入口。选中文字点击浮标或按 Alt+Q。悬停或用键盘聚焦时点击图角的评论图标，触屏可直接点图标。进入点选后选图片位置、图表实测点或整图。重叠点按系列与原值选择，按 Esc 取消。点「评论 n」查看该篇讨论，n 不计回复。点 × 撤下整条讨论，历史仍可查。

每处首评对应一个独立的 Q。按写入顺序显示人和 Agent 的回复。最后发言为人且仍可回复时 needs_reply 为真，不代表处理结论。再次打开卡片可看到新消息。评论不触发模型，不修改记录或修订号。

受托处理文章评论时，先用 `inbox(kind="comment",project="项目名",needs_reply=true)` 查待回复，再带同一 kind、project 和 `id="Q017"` 读整条讨论。按原 target、rev 和可选 item 用 show 查证，图片传 image，图表传 file，均取 anchor.path。用 `reply(project="项目名",id="Q017",request_id="answer-01",text="核实后的答复")` 追加，重试原号原文。证据不足就说明。评论不构成执行或改文授权。

用 `status="全部"` 或 `status="已撤下"` 查历史。旧编号、原始版本和报告序号保持不变。移过的运行另有 current_target，原文或图变化时请点「查看原版」。折线图按系列与横坐标查原值，其他图表以 anchor.index 为 offset，取 limit=1。只读历史页面和字段标注可用 `inbox(kind="question",project="项目名")` 查询，公共页面用 `page_only=true` 代替项目。

本机 `questions.jsonl` 保存首评、回复、撤下事件和请求回执，备份时一并保留。旧文件无需迁移。更新后同步重启 WebUI、MCP 并刷新工具列表。旧版本无法完整显示回复。详见[接口](interface.md#随文可视化与文章评论)与[验收任务](article-comments-task.md)。
