import unittest

from check_paths import LOCAL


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

    def test_portable_examples(self):
        for value in ("./service.py", "../docs/interface.md", "docs/attachments.md",
                      "lab-a:/work/1", "https://example.invalid/home/abc",
                      "http://127.0.0.1:8765/mcp", "/api/owner/preview", "/connect/file.yml"):
            with self.subTest(value=value):
                self.assertIsNone(LOCAL.search(value))
