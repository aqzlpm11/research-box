"""Refresh costs should follow changes, not the number of charts."""
from concurrent.futures import ThreadPoolExecutor
import gzip
import json
import hashlib
import os
from unittest.mock import patch

from src.research_box import commands, history, projections, tools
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
        def check_list(rev, date, run_date=None):
            for kind in ("E", "R"):
                item, = self.harness.tool_ok("list", dict(project=self.project, kind=kind))[0]["records"]
                self.assertEqual(item["rev"], rev)
                if kind == "R":
                    self.assertEqual(item["occurred_at"] or None, run_date or date)
                else:
                    self.assertEqual(item["display_date"] or None, date)

        with patch.object(history, "_replay", wraps=history._replay) as replay:
            check_list(3, None, run_date="未知")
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
        # Same-size and same-mtime damage must not match a previously sealed page.
        stamp = page.stat()
        content = page.read_bytes()
        manual = b"!" + content[1:]
        page.write_bytes(manual)
        os.utime(page, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        self.assertEqual(self.send(**req)["view_status"], "stale")
        self.assertEqual(self.send(**req)["view_status"], "stale")
        self.assertEqual(page.read_bytes(), manual)
        self.assertEqual(reads.current().sequence, initial.sequence + 1)

    def test_service_reuses_current_facts_only(self):
        self.open_project()
        self.send("experiment", project=self.project, markdown="# Before")
        h = self.harness
        reads = h.server.app.reads
        first = reads.current()
        headers = {"Cookie": h.cookie, "Origin": f"http://127.0.0.1:{h.port}"}

        def post(name, **req):
            status, _, result = h.json_request("POST", "/api/"+name, req, headers)
            self.assertEqual(status, 200, result)
            return result

        with patch.object(history, "_replay", wraps=history._replay) as replay:
            h.tool_ok("describe", {})
            h.tool_ok("inbox", {})
            post("owner/pin", target="E001", pinned=True)
            post("owner/experiments/read", project=self.project, items=[dict(id="E001", rev=1)])
            post("owner/autocheck/stats")
            post("owner/autocheck/history")
            post("submit", op="edit", target="E001", request_id="web", rev=1, changes=dict(markdown="# New"))
            self.assertEqual(h.request("GET", "/api/data")[0], 200)
            self.assertEqual(first.records["E001"]["title"], "Before")
            self.assertEqual(h.tool_ok("show", dict(id="E001"))[0]["title"], "New")
            self.assertEqual(replay.call_count, 0)
            for _ in range(2):
                post("owner/experiments/changes", project=self.project, id="E001", rev=2, read_rev=1)
            self.assertEqual(replay.call_count, 1)
            self.send("edit", target="E001", rev=2, changes=dict(title="Next"))
            result = post("owner/experiments/changes", project=self.project, id="E001", rev=3, read_rev=1)
            self.assertIn("Before", str(result))
            self.assertIn("Next", str(result))
            self.assertEqual(replay.call_count, 1)
        self.assertEqual(h.tool_ok("show", dict(id="E001", rev=2))[0]["title"], "New")
        self.assertEqual(reads.current().records, history.load()[0].records)

    def test_relations_follow_verified_snapshot(self):
        self.open_project()
        self.send("experiment", project=self.project, markdown="# Source")
        self.send("experiment", project=self.project, markdown="# Destination")

        def check_snapshot(linked):
            def query(name, **args):
                hot = self.harness.tool_ok(name, args)[0]
                self.assertEqual(hot, tools.dispatch(name, args))  # Independent replay.
                return hot

            matches = query("list", project=self.project, query="needle")["records"]
            incoming = query("show", id="E002")["relations"]["incoming"]
            self.assertEqual([r["id"] for r in matches], ["E001"] if linked else [])
            self.assertEqual([r["ref"] for r in incoming], ["E001"] if linked else [])

        check_snapshot(False)
        self.send("edit", target="E001", rev=1, changes=dict(markdown="# Source\n\nNeedle @E002"))
        check_snapshot(True)
        self.send("edit", target="E001", rev=2, changes=dict(markdown="# Source"))
        check_snapshot(False)

    def test_raw_chunks_recheck_original(self):
        self.open_project()
        self.send("experiment", project=self.project, markdown="# Data")
        source = self.workspace / "chunk.txt"
        source.write_bytes(b"a" * 30000)
        self.send("attach", target="E001", rev=1, type="document", name="chunk",
                  location=str(source), save=True)
        h = self.harness
        query = dict(id="E001", rev=2, item=1, raw=True)
        block = h.tool_ok("show", query)[0]
        path = self.storage / "images" / hashlib.sha256(source.read_bytes()).hexdigest()
        stamp = path.stat()
        path.write_bytes(b"b" * 30000)
        os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        self.assertTrue(h.tool_call("show", dict(query, offset=block["next_offset"]))[1])
        path.write_bytes(source.read_bytes())
        self.assertEqual(h.tool_ok("show", query)[0], block)

    def test_search_after_report_revision(self):
        self.open_project()
        self.send("experiment", project=self.project, markdown="# Search")
        self.send("report", target="E001", rev=1, title="Check", markdown="# Straße")
        def search(term):
            return self.harness.tool_ok("list", dict(project=self.project, query=term))[0]["records"]
        self.assertEqual(search("STRASSE")[0]["match"]["show"]["item"], 1)
        self.send("report", target="E001", rev=2, item=1, markdown="# Revised")
        self.assertFalse(search("STRASSE"))
        self.assertEqual(search("revised")[0]["match"]["show"]["rev"], 3)

    def test_data_compression_checks_preferences(self):
        self.open_project()
        self.send("experiment", project=self.project, markdown="# Subject\n\n"+"abc "*1800)
        h = self.harness

        def data():
            code, headers, raw = h.request("GET", "/api/data", headers={"Accept-Encoding":"gzip"}, binary=True)
            self.assertEqual(code, 200)
            self.assertEqual(dict(headers)["Content-Encoding"], "gzip")
            return json.loads(gzip.decompress(raw))["records"][0]

        self.assertFalse(data()["pinned"])
        self.assertFalse(data()["pinned"])
        headers = {"Cookie": h.cookie, "Origin": f"http://127.0.0.1:{h.port}"}
        h.json_request("POST", "/api/owner/pin", dict(target="E001", pinned=True), headers)
        self.assertTrue(data()["pinned"])

    def test_snapshot(self):
        fixtures.LineQuestions.prepare_run(self)
        self.harness.server.app.reads = history.ReadCache()  # cold concurrent requests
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
