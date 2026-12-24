# Research Box 的 PR 审查

## 本地使用

在仓库里打开 Codex，按需要发送下列任一句。若技能列表尚未刷新，重启 Codex 再试。

- `$research-box-review 只审查暂存区，按影响排序。`
- `$research-box-review 审查当前功能分支相对 main 的改动，重点检查重复提交和旧 rev。`

第二种用法需要本地有 main 且当前分支有独立提交。未提交的改动不会进入分支对比。其他 Agent 可以直接读取[审查技能](../.agents/skills/research-box-review/SKILL.md)，使用同一份清单。

## 将来为所有 GitHub PR 开启审查

1. 将本页、[审查技能](../.agents/skills/research-box-review/SKILL.md)和 [AGENTS.md](../AGENTS.md) 一起合入目标仓库。GitHub 上的 Codex 按适用的 AGENTS.md 审查，因此核心规则直接写在 Code Review Rules 中。详细清单供 Agent 按需读取。
2. 由有 GitHub 推送或管理权限的人将目标仓库连接到 Codex。打开 Codex 设置的 Code review，选择 `aqzlpm11/research-box`。
3. 在仓库的 Review code 中开启 Automatic review，选择 **All PRs**。若选择 Follow personal preferences，覆盖范围会取决于个人设置。仅开启自己的 Personal preferences 无法保证覆盖其他作者。
4. 如果希望同一 PR 每次推送后都复审，检查 Review trigger 中可用的触发时机，选择覆盖后续推送的选项。实际可选项以该仓库和账号界面为准。单独在本地执行 git commit 不会触发 GitHub PR 审查。

## 验收与排查

用不含真实记录的普通 PR 验证。先不留言，观察是否自动收到 Codex 审查，再向同一 PR 推送新提交，核对新提交是否被审查。若要验证跨作者覆盖，请检查另一位作者的 PR。不要仅凭首次审查成功就认定后续推送也已覆盖。

若没有响应，检查仓库授权、自动审查范围和触发时机。可以在 PR 评论中输入 `@codex review` 单独验证手动审查。手动成功只能证明接入可用。自动审查不会自行建立合并门禁，测试和审批仍按仓库原有流程执行。

配置依据见 OpenAI 的 [GitHub 审查指南](https://developers.openai.com/codex/integrations/github/) 和 [技能发现规则](https://developers.openai.com/codex/skills/)。
