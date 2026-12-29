"""Run the sample in an isolated, disposable local Research Box."""
import os
from pathlib import Path
import sys
import tempfile
import webbrowser


def main():
    folder = Path(__file__).resolve().parent
    sys.path.insert(0, str(folder.parents[1]))
    with tempfile.TemporaryDirectory(prefix="rb-chart-demo-") as home:
        os.environ.update(HOME=home, USERPROFILE=home, RESEARCH_BOX_DATA_DIR=str(Path(home) / "data"))
        from src.research_box import rb, service

        project = "虚构图表示例"
        rb.commit("owner", dict(op="project", project=project, request_id="open"),
                  lambda: True, source="web.owner")
        with service.make_server(0) as server:
            server.app.tool("submit", dict(
                op="experiment", project=project, request_id="example",
                markdown=(folder / "report.md").read_text(encoding="utf8"),
                files={p.relative_to(folder).as_posix(): str(p) for p in (folder / "figs").iterdir()
                       if p.name=="radar.html" or p.suffix==".json" and not p.name.endswith(".chart.json")}))
            server.app.tool("submit", dict(
                op="experiment", project=project, request_id="groups",
                markdown=(folder / "group.md").read_text(encoding="utf8"),
                files={p.relative_to(folder).as_posix(): str(p) for p in (folder / "figs").iterdir()
                       if p.name.endswith((".chart.json", ".html"))}))
            url = f"http://127.0.0.1:{server.server_port}/#records/E002"
            print(url, "临时库，按 Ctrl+C 结束并清除示例改动", flush=True)
            if "--no-open" not in sys.argv:
                webbrowser.open(url)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass


if __name__ == "__main__":
    main()
