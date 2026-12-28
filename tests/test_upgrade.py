import json
import sys
from unittest.mock import patch
from pathlib import Path

import rb
from .service_fixture import ServiceFixture


class Upgrade(ServiceFixture):
    def install_fixture(self):
        fixture = json.loads(Path(__file__).with_name("legacy27.json").read_text(encoding="utf8"))
        rb.atomic(self.storage / rb.LOG, fixture["log"])
        for path, content in fixture["views"].items():
            rb.atomic(self.storage / path, content)
        return fixture

    def test_rebuild(self):
        fixture = self.install_fixture()
        with patch.object(sys, "argv", ["rb.py"]):
            rb.main()
        with patch.object(sys, "argv", ["rb.py", "check"]):
            rb.main()
        self.assertEqual(rb.read(self.storage / rb.LOG), fixture["log"])
        for name in ("assets/A001.md", "index.html"):
            content = rb.read(self.storage / name)
            self.assertNotIn("虚构旧依据", content)
            self.assertNotIn("未核验", content)

    def test_saved_027(self):
        fixture = self.install_fixture()
        h = self.harness
        def places(rev):
            return h.tool_ok("show", dict(id="A001", rev=rev))[0]["sections"][0]["locations"]
        self.assertEqual(places(1), places(2))
        self.assertEqual(places(4), [dict(location="east", name="副本"), dict(location="west")])
        self.assertEqual(h.tool_ok("show", dict(id="E001/R1"))[0]["inputs"][1]["ref_rev"], 4)
        old = json.loads(fixture["log"].splitlines()[2])
        self.assertEqual(h.tool_ok("submit", old["request"])[0]["rev"], 2)
        self.reject("INVALID_FIELD", **dict(old["request"], rev=4, request_id="new"))
        path = self.storage / "assets/A001.md"
        original = rb.read(path)
        update = dict(op="location", target="A001", rev=4, location="west", description="失效")
        rb.atomic(path, original.replace("虚构旧依据", "手改"))
        self.reject("STORE_CONFLICT", **update)
        self.assertEqual(rb.read(self.storage / rb.LOG), fixture["log"])
        rb.atomic(path, original)
        self.assertEqual(self.send(**update, request_id="next")["rev"], 5)
        self.assertIn("失效", rb.read(path))
        self.assertNotIn("旧依据", rb.read(path))
        self.assertNotIn("未核验", rb.read(path))
