import unittest

from check_paths import LOCAL, check


class PathGuardTests(unittest.TestCase):
    def test_machine_paths(self):
        slash = "/"
        back = chr(92)
        for path in [
            "C:" + back + "Users" + back + "someone",
            "D:" + slash + "project with spaces",
            "E:" + back * 2 + "work" + back * 2 + "script.py",
            back * 2 + "server" + back + "share",
            "file:" + slash * 3 + "example",
            *(slash + root + slash + "someone" for root in ("Users", "home", "mnt", "custom")),
        ]:
            with self.subTest(path=path):
                self.assertIsNotNone(LOCAL.search("路径：" + path))

    def test_vendor_paths(self):
        import contextlib
        import io
        name = "src/web/vendor/marked.umd.js"
        pattern = b"x.replace(" + b"/".join([b"", b"word", b"g,''); "]) + br"[\s\S]".replace(b"\\", b"\\\\")
        self.assertTrue(check(name, pattern))
        self.assertTrue(check("abc0123456:" + name, pattern))
        with contextlib.redirect_stderr(io.StringIO()):
            for path in ("D:" + chr(92) + "project", "/" + "home/user", chr(92)*2 + "host" + chr(92) + "share"):
                self.assertFalse(check(name, pattern + b" " + path.encode()))

    def test_portable_examples(self):
        for value in ("~/.research_box/config.json", "./service.py", "../docs/interface.md", "docs/attachments.md",
                      "lab-a:/work/1", "https://example.invalid/home/abc",
                      "http://127.0.0.1:8765/mcp", "/api/owner/preview", "/connect/file.yml"):
            with self.subTest(value=value):
                self.assertIsNone(LOCAL.search(value))
