"""Isolated Chrome acceptance for the owner-only proposal comparison."""
from pathlib import Path
import json

from .browser_session import browser_case


def main():
    pairs = [
        ("结论旁至少提供 3 组同句对照。", "结论旁至少提供 1 组同句对照。"),
        ("请仅限本组", "请限本组"),
        ("记录依据", "记录样本依据"),
        ("成功率 12.3%\n  仅用 👩‍🔬，减小", "成功率 10.8%\n  复核 👨‍🔬，减小"),
        ("甲" * 1200 + "乙" * 600, "乙" * 600 + "甲" * 1200),
        ("不应发布", "可以发布 <img src=x onerror=alert(1)> **原样**"),
        ("只看旧样本", "只看新样本"),
    ]
    with browser_case("rbproposal") as (case, cli, run, profile):
        case.open_project()
        h = case.harness

        def save(rev, rules):
            status, _, policy = h.json_request("POST", "/api/owner/autocheck/save",
                dict(policy_rev=rev, mode="off", model="", rules=rules),
                {"Cookie": h.cookie, "Origin": f"http://127.0.0.1:{h.port}"})
            case.assertEqual(status, 200, policy)
            return policy["rules"]

        rules = save(1, [dict(enabled=True, text=old) for old, _ in pairs])
        changes = [dict(id=r["id"], text=text) for r, (_, text) in zip(rules, pairs)]
        for i, items in enumerate((changes, [dict(text="另外一条")])):
            h.tool_ok("suggest", dict(kind="rules", request_id=f"test-{i}", policy_rev=2,
                                      reason=f"虚构提案 {i}", changes=items))
        rules[0]["text"] = "当前另有规则"
        rules[1]["enabled"] = False
        del rules[2]
        save(2, rules)
        cli("open", f"http://127.0.0.1:{h.port}/", "--browser=chrome", "--profile="+profile)
        script = Path(__file__).with_name("proposal-diff.browser.js").read_text(encoding="utf8")
        run("const pairs=" + json.dumps(pairs) + ";\n" + script)
        print("Proposal diff, conflicts, copy, rapid switching and fallback passed")


if __name__ == "__main__":
    main()
