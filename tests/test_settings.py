"""Per-user storage tests. Every process uses a temporary home and fictional data."""
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
from unittest.mock import patch

import rb
import service
from .service_fixture import ServiceFixture


class SettingsTests(ServiceFixture):
    def setUp(self):
        super().setUp()
        self.copy_runtime()
        self.profile = self.storage.parent
        self.config = self.profile / "config.json"

    def command(self, *args, ok=True):
        result = subprocess.run([sys.executable, "-X", "utf8", "-B", str(self.root / "rb.py"), *args],
                                cwd=self.workspace, capture_output=True, encoding="utf8", timeout=15)
        self.assertEqual(result.returncode == 0, ok, result.stdout + result.stderr)
        return result.stdout

    def test_new_user_home_survives_second_checkout(self):
        home = self.workspace / "new-home"
        with patch.dict(os.environ, USERPROFILE=str(home), HOME=str(home)):
            paths = json.loads(self.command("paths"))
            self.assertEqual(Path(paths["data_dir"]), home / ".research_box" / "data")
            self.command()
            page = Path(paths["data_dir"]) / "index.html"
            self.assertTrue(page.is_file())
            self.assertFalse((self.root / "data").exists())
            with patch.object(rb.settings, "ROOT", self.root.parent / "other-checkout"):
                self.assertEqual(rb.data_dir(), page.parent)

    def test_launchers_use_current_settings(self):
        with patch.object(service, "main") as start:
            runpy.run_path(str(self.old_root / "Open Research Box.pyw"), run_name="__main__")
            start.assert_called_once_with(open_browser=True)
        with patch.object(service, "main", side_effect=rb.Rejected("STORE_CONFLICT", "虚构配置错误")):
            with self.assertRaisesRegex(SystemExit, "虚构配置错误"):
                runpy.run_path(str(self.root / "service.py"), run_name="__main__")

    def test_shared_settings(self):
        self.assertEqual(rb.data_dir(), self.storage)
        self.assertEqual(json.loads(self.config.read_text()), {"data_dir": "data", "port": 8765})
        self.assertFalse((self.root / "data").exists())
        self.config.write_text(rb.dump(dict(data_dir="另一份库", port=8931)), encoding="utf8")
        self.assertEqual(rb.data_dir(), self.storage)  # Existing process stays on the same library.
        paths = json.loads(self.command("paths"))
        self.assertEqual(Path(paths["data_dir"]), self.profile / "另一份库")
        self.assertEqual(paths["port"], 8931)
        with patch.dict(os.environ, RESEARCH_BOX_DATA_DIR=str(self.workspace / "custom")):
            self.assertEqual(rb.data_dir(), self.workspace / "custom")
            with patch.object(service, "Server") as server:
                service.make_server()
                self.assertEqual(server.call_args.args[0], ("127.0.0.1", 8931))
                service.make_server(port=0)
                self.assertEqual(server.call_args.args[0], ("127.0.0.1", 0))

    def test_invalid_config_no_fallback(self):
        for raw in ("{", '{"port":1,"port":2}', '{"port":true}', '{"port":65536}', '{"data_dri":"typo"}',
                    '{"data_dir":".."}', '{"data_dir":""}', rb.dump(dict(data_dir=str(self.root / "data")))):
            self.config.write_text(raw, encoding="utf8")
            self.assertIn("STORE_CONFLICT", self.command("check", ok=False))
            self.assertEqual(self.config.read_text(encoding="utf8"), raw)
        self.assertFalse((self.root / "data").exists())

    def test_migrate_preserves_library(self):
        self.open_project()
        self.send("experiment", project=self.project, markdown="# 可恢复")
        source = self.workspace / "saved.txt"
        source.write_bytes(b"preserved")
        self.send("attach", target="E001", rev=1, type="document", name="材料", location=str(source), save=True)
        source.unlink()
        for name in ("questions.jsonl", ".starter-samples-dismissed", "images/fixture", "autocheck-policy.json",
                     "autocheck-review.local.sqlite3", "autocheck-recent.local.json"):
            rb.atomic(self.storage / name, "fixture")
        old = self.root / "data"
        self.storage.rename(old)
        before = {p.relative_to(old): p.read_bytes() for p in old.rglob("*") if p.is_file()}
        self.assertIn("migrate-data", self.command("describe", ok=False))
        self.assertFalse(self.storage.exists())
        self.assertIn("迁移完成", self.command("migrate-data"))
        self.assertIn("检查通过", self.command("check"))
        self.assertEqual(rb.load()[0].records["E001"]["title"], "可恢复")
        for name, content in before.items():
            self.assertEqual((self.storage / name).read_bytes(), content)
            self.assertEqual((old / name).read_bytes(), content)
        self.assertEqual(self.harness.tool_ok("show", dict(id="E001", rev=2, item=1))[0]["text"], "preserved")
        self.assertFalse((self.storage / ".rb.lock").exists())
        self.assertIn("已存在", self.command("migrate-data", ok=False))
        rb.atomic(old / rb.LOG, "changed")
        self.assertIn("迁移时不同", self.command("check", ok=False))

    def test_migration_rechecks_restored_source(self):
        self.open_project()
        self.send("experiment", project=self.project, markdown="# 可恢复")
        old = self.root / "data"
        self.storage.rename(old)
        self.assertIn("迁移完成", self.command("migrate-data"))
        # A restored file can differ while retaining both length and mtime.
        path = old / rb.LOG
        stamp = path.stat()
        original = path.read_bytes()
        changed = original.replace("可恢复".encode(), "不相同".encode())
        self.assertNotEqual(original, changed)
        self.assertEqual(rb.data_dir(), self.storage)
        path.write_bytes(changed)
        os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        self.assertEqual(path.stat().st_mtime_ns, stamp.st_mtime_ns)
        edit = dict(op="edit", target="E001", rev=1, changes=dict(title="已恢复"), request_id="after-restore")
        result, failed, _ = self.harness.tool_call("submit", edit)
        self.assertTrue(failed)
        self.assertEqual(result["error"]["code"], "STORE_CONFLICT")
        self.assertEqual((self.storage / rb.LOG).read_bytes(), original)
        path.write_bytes(original)
        self.assertEqual(self.send(**edit)["rev"], 2)

    def test_failure_keeps_source_and_destination(self):
        old = self.root / "data"
        rb.atomic(old / rb.LOG, "broken")
        self.assertIn("已存在", self.command("migrate-data", ok=False))
        self.assertEqual((self.storage / rb.LOG).read_bytes(), b"")
        self.storage.rename(self.workspace / "unrelated")
        self.command("migrate-data", ok=False)
        self.assertFalse(self.storage.exists())
        self.assertEqual(rb.read(old / rb.LOG), "broken")
