"""Local library owner actions. Never expose this entry point to an agent."""
import ctypes
import sys
from uuid import uuid4

import rb


def main():
    parser = rb.Parser(description="库主专用，每次操作均在本机弹窗确认")
    cmds = parser.add_subparsers(dest="op", required=True)
    project = cmds.add_parser("project", help="开放实验项目")
    project.add_argument("project")
    project.add_argument("--request-id")
    cmds.add_parser("guide", help="从标准输入读取说明发布 JSON")
    cmds.add_parser("withdraw_guide", help="从标准输入读取说明撤下 JSON")
    cmds.add_parser("correct", help="从标准输入读取追加更正 JSON")
    cmds.add_parser("apply", help="从标准输入读取含 op 的库主 JSON")
    cmds.add_parser("skill", help="旧入口，已停用")
    decide = cmds.add_parser("decide")
    decide.add_argument("target")
    decide.add_argument("decision", choices=["采纳", "暂缓", "不采纳"])
    decide.add_argument("reason")
    decide.add_argument("--rev", type=int, required=True)
    decide.add_argument("--request-id")
    req = vars(parser.parse_args())
    op = req["op"]
    if op == "skill":
        raise rb.Rejected("FORBIDDEN", "独立 K 已停用，请使用 owner.py guide")
    if op in {"guide", "withdraw_guide", "correct", "apply"}:
        body = rb.request()
        rb.ensure("actor" not in body and (op == "apply" or body.get("op", op) == op),
                  "INVALID_FIELD", "请求不能覆盖入口操作或经手身份")
        req = body if op == "apply" else dict(body, op=op)
    else:
        req["request_id"] = req.get("request_id") or str(uuid4())

    def confirm():
        rb.ensure(hasattr(ctypes, "windll"), "FORBIDDEN", "库主确认需要 Windows 桌面")
        fields = ("op", "target", "project", "rev", "decision", "reason", "basis")
        context = "\n".join(f"{k}  {req[k]}" for k in fields if k in req)
        detail = "\n".join(f"{k}  {v}" for k, v in req.items() if k not in fields)
        if req["op"] == "decide":
            item = rb.load()[0].suggestions[req["target"]]
            detail += f"\n\n问题  {item['problem']}\n建议  {item['proposal']}"
        text = context + "\n" + detail
        print(text, file=sys.stderr, flush=True)
        prompt = text if len(text) <= 700 else context + "\n…请在终端核对完整内容。"
        return ctypes.windll.user32.MessageBoxW(None, prompt + "\n\n确认此操作？",
                                             "Research Box · 库主确认", 0x124) == 6

    print(rb.dump(rb.commit("owner", req, confirm)))


if __name__ == "__main__":
    rb.cli(main)
