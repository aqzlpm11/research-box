"""Exercise the sidebar with real wheel events before any automatic click scrolling."""
from pathlib import Path

from .browser_assets import open_offline
from .browser_session import browser_case


def main():
    with browser_case("rbsidebar") as (case, cli, run, profile):
        case.open_project()
        for n in range(8):
            case.harness.tool_ok("suggest", dict(request_id=f"demo-{n}", problem=f"建议 {n}",
                                                 example="示范操作。" * 24, proposal="更易阅读。"))
        for n in range(1, 27):
            body = "".join(f"\n\n长文内容第{i}段" for i in range(100)) if n == 1 else ""
            case.send("experiment", project=case.project, markdown=f"# 列表实验 {n}{body}")
        cli("open", f"http://127.0.0.1:{case.harness.port}/#records/E001",
            "--browser=chrome", "--profile=" + profile)
        check = Path(__file__).with_name("sidebar.browser.js").read_text(encoding="utf8")
        run(check)
        open_offline(cli, (case.storage / "index.html").read_text(encoding="utf8"), "E001")
        run(check)


if __name__ == "__main__":
    main()
