"""Run python -B -m tests.browser_assets with playwright-cli and Chrome."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from unittest.mock import patch
from threading import Thread
import uuid


def check_order(case, cli, tmp):
    from src.research_box import commands, service
    from src.research_box.reader import reader
    loaded = service.load()
    box = loaded[0]
    sample = box.records.pop("E001")
    top, run = sample["sections"][:2]
    for index, (key, day) in enumerate([("E010", 1), ("E1000", 3), ("E002", 4), ("E999", 2),
                                        ("E011", 5), ("E012", 6)], 1):
        stamp = f"2025-02-0{index}T00:00:00+00:00"
        sections = [dict(top, key=key, occurred_at=f"2025-01-0{day}", markdown="# 排序 "+key)]
        if index in (1, 3):
            sections.append(dict(run, key=key+"/R1", deleted=True, deleted_at=stamp, updated_at=stamp))
        box.records[key] = dict(sample, id=key, title="排序 "+key, sections=sections,
                                updated_at=stamp, deleted=index>4, deleted_at=stamp if index>4 else None)
    shutil.copyfile(Path(__file__).with_name("order.browser.js"), Path(tmp)/"order.js")
    with patch.object(service, "load", return_value=loaded), patch.object(commands, "load", return_value=loaded):
        cli("goto", f"http://127.0.0.1:{case.harness.port}/#records/E010")
        cli("run-code", "--filename=order.js")
    open_offline(cli, reader(box), "E010")
    cli("run-code", "--filename=order.js")
    print("Online and offline experiment order passed")


def open_offline(cli, html, target):
    # The browser CLI blocks file URLs. Serve only the generated offline bytes.
    class Offline(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(html.encode())

    with ThreadingHTTPServer(("127.0.0.1", 0), Offline) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            cli("goto", f"http://127.0.0.1:{server.server_port}/#records/{target}")
        finally:
            server.shutdown()
            worker.join()


def main():
    executable = shutil.which("playwright-cli")
    if not executable:
        raise SystemExit("Install playwright-cli and Chrome")
    env = os.environ.copy()
    session = "-s=assets" + uuid.uuid4().hex[:10]
    with tempfile.TemporaryDirectory() as tmp, patch.dict(
            os.environ, HOME=tmp, USERPROFILE=tmp, RESEARCH_BOX_DATA_DIR="", RESEARCH_BOX_IMPORT_DIR=""):
        from .test_service import ServiceAcceptanceT13, rb
        case = ServiceAcceptanceT13()
        case.setUp()

        def cli(*args):
            p = subprocess.run([executable, session, *args], cwd=tmp, env=env, timeout=90,
                               capture_output=True, encoding="utf8", errors="replace")
            if p.returncode or "### Error" in p.stdout:
                raise RuntimeError(p.stdout + p.stderr)

        try:
            case.input_assets()
            case.harness.owner("project", project="空项目")
            shutil.copyfile(Path(__file__).with_name("assets.browser.js"), Path(tmp)/"assets.js")
            cli("open", f"http://127.0.0.1:{case.harness.port}/#records/E001/R1", "--browser=chrome")
            try:
                cli("resize", "1400", "900")
                cli("run-code", "--filename=assets.js")
                shutil.copyfile(Path(__file__).with_name("trash.browser.js"), Path(tmp)/"trash.js")
                cli("run-code", "--filename=trash.js")
                open_offline(cli, (rb.data_dir() / "index.html").read_text(encoding="utf8"), "E001/R1")
                (Path(tmp)/"offline.js").write_text("""async page=>{
                  const row=page.locator('.run').first();
                  await row.waitFor();
                  if(await row.locator('.input-asset').count() ||
                     !(await row.textContent()).includes('A002 · 登记时的资产 · rev 3'))
                    throw Error('offline asset reference');
                }""", encoding="utf8")
                cli("run-code", "--filename=offline.js")
                print("Asset preview, trash and restore passed")
                check_order(case, cli, tmp)
            finally:
                cli("close")
        finally:
            case.tearDown()
            case.doCleanups()


if __name__ == "__main__":
    main()
