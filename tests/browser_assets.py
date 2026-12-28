"""Run python -B -m tests.browser_assets with playwright-cli and Chrome."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from unittest.mock import patch
from threading import Thread
import uuid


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
                # The browser CLI blocks file URLs. Serve only the generated offline bytes.
                class Offline(BaseHTTPRequestHandler):
                    def do_GET(self):
                        self.send_response(200)
                        self.send_header("Content-Type", "text/html; charset=utf-8")
                        self.end_headers()
                        self.wfile.write((rb.data_dir() / "index.html").read_bytes())

                with HTTPServer(("127.0.0.1", 0), Offline) as server:
                    worker = Thread(target=server.serve_forever, daemon=True)
                    worker.start()
                    try:
                        cli("goto", f"http://127.0.0.1:{server.server_port}/#records/E001/R1")
                    finally:
                        server.shutdown()
                        worker.join()
                (Path(tmp)/"offline.js").write_text("""async page=>{
                  const row=page.locator('.run').first();
                  await row.waitFor();
                  if(await row.locator('.input-asset').count() ||
                     !(await row.textContent()).includes('A002 · 登记时的资产 · rev 3'))
                    throw Error('offline asset reference');
                }""", encoding="utf8")
                cli("run-code", "--filename=offline.js")
                print("Asset preview, trash and restore passed")
            finally:
                cli("close")
        finally:
            case.tearDown()
            case.doCleanups()


if __name__ == "__main__":
    main()
