"""Refresh costs should follow changes, not the number of charts."""
from concurrent.futures import ThreadPoolExecutor
import gzip
import hashlib
import os
from unittest.mock import patch

from src.research_box import history
from . import test_line_questions as fixtures
from .service_fixture import ServiceFixture


class Refresh(ServiceFixture):
    def test_snapshot(self):
        fixtures.LineQuestions.prepare_run(self)
        url = "/api/file?id=E001/R1&rev=3&item=1&file=" + fixtures.PATH

        def get(path):
            return self.harness.request("GET", path, binary=True)

        with patch.object(history, "_replay", wraps=history._replay) as replay:
            with ThreadPoolExecutor(4) as pool:
                responses = list(pool.map(get, ["/", "/api/data", url, url]))
            self.assertEqual([r[0] for r in responses], [200] * 4)
            self.assertEqual(responses[-1][2], self.file.read_bytes())
            self.assertEqual(replay.call_count, 1)
            status, headers, data = self.harness.request(
                "GET", "/", headers={"Accept-Encoding": "gzip"}, binary=True)
            self.assertEqual(status, 200)
            self.assertEqual(dict(headers)["Content-Encoding"], "gzip")
            self.assertIn(fixtures.PATH.encode(), gzip.decompress(data))
            self.assertEqual(replay.call_count, 1)

        # A new revision must invalidate the snapshot, but keep old URLs usable.
        self.send("report", target=self.run_id, item=1, rev=3, markdown="已撤图")
        self.assertEqual(get(url.replace("rev=3", "rev=4"))[0], 404)
        self.assertEqual(get(url)[2], self.file.read_bytes())
        self.assertIn("已撤图".encode(), get("/api/data")[2])
        blob = self.storage / "images" / hashlib.sha256(self.file.read_bytes()).hexdigest()
        blob.write_bytes(b"!" * blob.stat().st_size)
        self.assertEqual(get(url)[0], 404)

        path = self.storage / history.LOG
        original, before = path.read_bytes(), path.stat()
        path.write_bytes(original.replace(b"sparse-1", b"sparse-X", 1))
        os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
        self.assertEqual(get("/api/data")[0], 409)
        path.write_bytes(original)
        self.assertEqual(get("/api/data")[0], 200)
