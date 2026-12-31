"""Refresh costs should follow changes, not the number of charts."""
from concurrent.futures import ThreadPoolExecutor
import gzip
import hashlib
import os
from unittest.mock import patch

from src.research_box import commands, history, projections
from . import test_line_questions as fixtures
from .service_fixture import ServiceFixture


class Refresh(ServiceFixture):
    def test_time_edits_reuse_only_verified_bytes(self):
        fixtures.LineQuestions.prepare_run(self)
        reads = self.harness.server.app.reads
        before = reads.current()
        req = dict(op="edit", request_id="date", target=self.run_id, rev=3,
                   changes={"occurred_at": "2026-01-02"})
        def show():
            return self.harness.tool_ok("show", {"id": self.run_id})[0]
        def check_list(rev, date):
            for kind in ("E", "R"):
                item, = self.harness.tool_ok("list", dict(project=self.project, kind=kind))[0]["records"]
                self.assertEqual(item["rev"], rev)
                self.assertEqual(item["occurred_at" if kind == "R" else "display_date"] or None, date)

        with patch.object(history, "_replay", wraps=history._replay) as replay:
            check_list(3, None)
            self.assertEqual(show()["rev"], 3)
            first = self.send(**req)
            check_list(4, "2026-01-02")
            self.assertEqual(show()["occurred_at"], "2026-01-02")
            self.assertEqual(self.send(**req), first)
            self.reject("REV_CONFLICT", **dict(req, request_id="other"))
            self.send(**dict(req, request_id="clear", rev=4, changes={"occurred_at": None}))
            self.assertIsNone(show()["occurred_at"])
            check_list(5, None)
            self.assertEqual(replay.call_count, 0)
        self.assertEqual(before.records["E001"]["rev"], 3)
        self.assertEqual(reads.current().sequence, before.sequence + 2)
        full = history.load()[0]
        for field in ("records", "sections", "requests", "revisions", "checkpoint"):
            self.assertEqual(getattr(reads.current(), field), getattr(full, field))
        projections.inspect_page(full)
        self.assertEqual(self.harness.tool_ok("show", dict(id=self.run_id, rev=4))[0]["occurred_at"],
                         "2026-01-02")

        # Independent writer, then a same-size tamper with the original timestamp.
        external = fixtures.LineQuestions.stdio(self, "submit", **dict(req, request_id="external", rev=5))
        self.assertEqual(external["rev"], 6)
        check_list(6, "2026-01-02")
        self.assertEqual(show()["rev"], 6)
        path = self.storage / history.LOG
        stat, raw = path.stat(), path.read_bytes()
        path.write_bytes(raw.replace(b"2026-01-02", b"2026-01-03"))
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        self.reject("STORE_CONFLICT", **dict(req, request_id="invalid", rev=6))
        self.assertTrue(self.harness.tool_call("show", {"id": self.run_id})[1])

    def test_time_edit_failures_are_isolated(self):
        self.open_project()
        self.send("experiment", project=self.project, markdown="# Before")
        reads = self.harness.server.app.reads
        initial = reads.current()
        req = dict(op="edit", request_id="time", target="E001", rev=1,
                   changes={"occurred_at": "2026-01-02"})
        with patch.object(commands, "atomic", side_effect=OSError("full")):
            self.assertTrue(self.harness.tool_call("submit", req)[1])
        self.assertIs(reads.current(), initial)
        self.assertEqual(initial.records["E001"]["rev"], 1)
        path = self.storage / initial.records["E001"]["path"]
        original = path.read_bytes()
        path.write_bytes(b"manual")
        self.reject("STORE_CONFLICT", **req)
        self.assertEqual(path.read_bytes(), b"manual")
        path.write_bytes(original)
        page = self.storage / "index.html"
        page.write_bytes(b"manual")
        self.assertEqual(self.send(**req)["view_status"], "stale")
        self.assertEqual(self.send(**req)["view_status"], "stale")
        self.assertEqual(page.read_bytes(), b"manual")
        self.assertEqual(reads.current().sequence, initial.sequence + 1)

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
