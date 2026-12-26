"""Compatibility tests for research-box format-1 replay and recovery fixtures.

All fixtures are disposable temporary libraries; v1 is replayed only through raw
checksummed history lines, never through an active v1 write entry point.
"""
import argparse
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import rb


def v1_event(channel, request, at):
    return dict(v=1, channel=channel, at=at, request=request)


class LegacyLibrary(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.root = base / "library"
        home = base / "home"
        self.storage = home / ".research_box" / "data"
        for name in ("src/web", "examples"):
            shutil.copytree(rb.settings.ROOT / name, self.root / name)
        env = patch.dict(os.environ, HOME=str(home), USERPROFILE=str(home), RESEARCH_BOX_DATA_DIR="")
        env.start()
        self.addCleanup(env.stop)
        self.storage.mkdir(parents=True)
        self.log = self.storage / rb.LOG
        self.log.write_text("", encoding="utf-8")
        self.ctx = patch.object(rb.settings, "ROOT", self.root)
        self.ctx.start()
        self.addCleanup(self.ctx.stop)

    def write_fixture(self, requests):
        previous = ""
        lines = []
        for i, (channel, request) in enumerate(requests):
            at = f"2026-01-{i + 1:02d}T09:00:00+08:00"
            event = v1_event(channel, request, at)
            digest = rb.checksum(previous, event)
            event["checksum"] = digest
            lines.append(rb.dump(event))
            previous = digest
        self.log.write_text(("\n".join(lines) + "\n") if lines else "", encoding="utf-8")
        return lines, previous

    def full_requests(self):
        return [
            ("owner", dict(op="project", actor="库主", project="音频")),
            ("submit", dict(op="experiment", actor="甲", project="音频", title="去重",
                            purpose="复核旧投影", handoff="待运行")),
            ("submit", dict(op="asset", actor="甲", kind="数据", title="样本", purpose="测试",
                            version="v1", location="lab:/source")),
            ("submit", dict(op="location", actor="甲", target="A001", rev=1, location="./copy")),
            ("submit", dict(op="run", actor="乙", target="E001", rev=1, title="训练",
                            inputs="样本", method="默认参数", state="进行中",
                            result="job-1", handoff="等日志")),
            ("submit", dict(op="update", actor="丙", target="E001/R1", rev=2, state="失败",
                            result="显存不足", handoff="降低批量")),
            ("submit", dict(op="report", actor="丙", target="E001/R1", rev=3, title="曲线",
                            summary="与 @A001 对比", location="only-remote:/training/loss.png")),
            ("suggest", dict(op="suggest", actor="甲", problem="缺曲线", example="第 1 轮",
                             proposal="图 </script>")),
            ("owner", dict(op="decide", actor="库主", target="S001", decision="暂缓", reason="待复核")),
            ("owner", dict(op="decide", actor="库主", target="S001", decision="采纳", reason="已复核")),
            ("owner", dict(op="skill", actor="库主", title="检查样本", applies="@A001", verified="未验证",
                           steps="1. 核对\n2. 统计", verify="清单一致")),
        ]

    def recover(self):
        out = io.StringIO()
        with patch.object(sys, "argv", ["rb.py"]), contextlib.redirect_stdout(out):
            rb.main()
        return out.getvalue()


class LegacyCompatibilityTests(LegacyLibrary):
    def test_append_sparse_note_after_legacy_replay(self):
        self.write_fixture(self.full_requests())
        self.recover()
        path = self.storage / "projects" / "音频" / "E001.md"
        before = path.read_bytes()
        receipt = rb.commit("submit", dict(op="experiment", request_id="legacy-note",
                                           project="音频", title="新问题", body="补记"))
        self.assertEqual(receipt["id"], "E002")
        self.assertEqual(rb.load()[0].records["E001"]["rev"], 4)
        self.assertEqual(path.read_bytes(), before)

    def test_legacy_fixture_replays_and_projects(self):
        lines, last_digest = self.write_fixture(self.full_requests())
        box, log, previous = rb.load()
        self.assertEqual(previous, last_digest)
        self.assertEqual(log, self.log.read_text(encoding="utf-8"))
        self.assertEqual(len(log.splitlines()), len(lines))
        self.assertEqual(box.projects, ["音频"])
        self.assertEqual(set(box.records), {"E001", "A001", "K001"})
        self.assertEqual(box.records["E001"]["rev"], 4)
        self.assertEqual(box.records["A001"]["rev"], 2)
        self.assertEqual(len(box.records["A001"]["sections"][0]["body"].splitlines()), 5)
        self.assertEqual(box.records["E001"]["sections"][1]["key"], "E001/R1")
        run = box.records["E001"]["sections"][1]
        self.assertIn("- 状态：失败", run["body"])
        self.assertIn("- 结果：显存不足", run["body"])
        self.assertEqual(run["reports"][0]["title"], "曲线")
        self.assertEqual(run["reports"][0]["summary"], "与 @A001 对比")
        k = box.records["K001"]
        self.assertEqual(k["title"], "检查样本")
        self.assertIn("- 适用：@A001", k["sections"][0]["body"])
        self.assertIn("- 核验：未验证", k["sections"][0]["body"])
        self.assertEqual([s["label"] for s in k["sections"]], ["", "步骤", "验收"])
        suggestion = box.suggestions["S001"]
        self.assertEqual(suggestion["decision"], "采纳")
        self.assertEqual(suggestion["reason"], "已复核")
        self.assertEqual(suggestion["rev"], 3)
        self.assertEqual([d["decision"] for d in suggestion["decisions"]], ["暂缓", "采纳"])
        self.assertNotIn(("S001", 1), box.requests)
        self.assertEqual(box.requests, {})

    def test_legacy_reads_show_history_lists_and_inbox(self):
        self.write_fixture(self.full_requests())
        box, _, _ = rb.load()

        def run_show(ident, rev=None, md=False):
            args = argparse.Namespace(id=ident, rev=rev, markdown=md)
            with patch("rb.SHOW_HINT", create=True):
                return rb.show(box, args)

        current = run_show("E001/R1")
        current_obj = json.loads(current)
        self.assertEqual(current_obj["id"], "E001/R1")
        self.assertIn("- 状态：失败", current_obj["body"])
        self.assertIn("曲线", current)
        old = run_show("E001/R1", rev=2)
        old_obj = json.loads(old)
        self.assertIn("- 状态：进行中", old_obj["body"])
        self.assertNotIn("显存不足", old_obj["body"])
        self.assertIn("曲线", current)
        self.assertNotIn("曲线", old_obj["body"])
        a_old = json.loads(run_show("A001", rev=1))
        self.assertEqual(len(a_old["sections"][0]["body"].splitlines()), 4)
        self.assertNotIn("./copy", a_old["sections"][0]["body"])
        k_json = json.loads(run_show("K001"))
        self.assertEqual(k_json["id"], "K001")
        self.assertEqual(k_json["title"], "检查样本")
        self.assertIn("## 步骤", run_show("K001", md=True))

        listing = rb.list_records(box, argparse.Namespace(offset=0, limit=50, query="", kind=None, project=None))
        self.assertEqual({r["id"] for r in listing["records"]}, {"E001", "A001"})
        self.assertEqual(listing["total"], 2)
        self.assertNotIn("K001", json.dumps(listing, ensure_ascii=False))
        self.assertNotIn("S001", json.dumps(listing, ensure_ascii=False))
        k_list = rb.list_records(box, argparse.Namespace(offset=0, limit=50, query="K001", kind=None, project=None))
        self.assertEqual(k_list["records"], [])
        pending = rb.inbox(box, argparse.Namespace(id=None, query="", status=None))
        self.assertEqual(pending, [])
        everything = rb.inbox(box, argparse.Namespace(id=None, query="", status="全部"))
        self.assertEqual([s["id"] for s in everything], ["S001"])
        reviewed = rb.inbox(box, argparse.Namespace(id="S001", query="", status="采纳"))
        self.assertEqual([s["id"] for s in reviewed], ["S001"])
        self.assertIn("</script>", rb.reader(box))

    def test_projection_recovery_and_store_conflict(self):
        self.write_fixture(self.full_requests())
        box, _, _ = rb.load()
        expected = rb.views(box)
        with self.assertRaises(rb.Rejected) as missing:
            rb.inspect(expected)
        self.assertEqual(missing.exception.error["code"], "STORE_CONFLICT")
        self.recover()
        rb.inspect(expected)
        rb.inspect_page(box)
        e_path = self.storage / "projects/音频/E001.md"
        a_path = self.storage / "assets/A001.md"
        self.assertTrue(e_path.exists() and a_path.exists())

        e_path.unlink()
        self.recover()
        self.assertTrue(e_path.exists())
        rb.inspect(expected)

        a_path.write_text("手写内容", encoding="utf-8")
        with self.assertRaises(rb.Rejected) as bad:
            self.recover()
        self.assertEqual(bad.exception.error["code"], "STORE_CONFLICT")
        self.assertEqual(a_path.read_text(encoding="utf-8"), "手写内容")

        # Checksums detect a tampered history line even if it is syntactically
        # plausible; the active v2 write path must not bypass that check.
        a_path.unlink()
        self.recover()
        text = self.log.read_text(encoding="utf-8")
        self.log.write_text(text.replace("显存不足", "显存充足"), encoding="utf-8")
        with self.assertRaisesRegex(rb.Rejected, "校验不匹配"):
            rb.load()

    def test_legacy_replay_then_active_v2_write(self):
        calls = [
            ("owner", dict(op="project", actor="库主", project="音频")),
            ("submit", dict(op="experiment", actor="甲", project="音频", title="去重",
                            purpose="复核", handoff="待运行")),
            ("submit", dict(op="asset", actor="甲", kind="数据", title="样本", purpose="测试",
                            version="v1", location="lab:/source")),
        ]
        self.write_fixture(calls)
        before_bytes = self.log.read_bytes()
        self.recover()
        out = rb.commit("submit", dict(op="handoff", actor="甲", target="E001", rev=1,
                                       handoff="v2 接续", request_id="compat-req-001"))
        self.assertEqual(out, {"id": "E001", "rev": 2, "ok": True,
                               "request_id": "compat-req-001",
                               "autocheck": {"mode": "off", "policy_rev": 1, "outcome": "off", "rule_ids": []}})
        lines = self.log.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 4)
        event = json.loads(lines[-1])
        self.assertEqual(event["v"], 2)
        self.assertEqual(event["seq"], 4)
        self.assertEqual(event["channel"], "submit")
        self.assertEqual(event["request"]["request_id"], "compat-req-001")
        self.assertEqual(event["receipt"], {"id": "E001", "rev": 2, "ok": True,
                                            "request_id": "compat-req-001"})
        self.assertTrue(event["checksum"])
        self.assertEqual([json.loads(line)["v"] for line in lines], [1, 1, 1, 2])
        box2, log2, _ = rb.load()
        self.assertEqual(box2.records["E001"]["rev"], 2)
        self.assertIn("v2 接续", rb.markdown(box2.records["E001"]))
        rb.inspect(rb.views(box2))
        rb.inspect_page(box2)
        out_again = rb.commit("submit", dict(op="handoff", actor="甲", target="E001", rev=1,
                                             handoff="v2 接续", request_id="compat-req-001"))
        self.assertEqual(out_again, out)
        self.assertEqual(self.log.read_text(encoding="utf-8"), log2)
        with self.assertRaises(rb.Rejected) as conflict:
            rb.commit("submit", dict(op="handoff", actor="甲", target="E001", rev=1,
                                     handoff="changed", request_id="compat-req-001"))
        self.assertEqual(conflict.exception.error["code"], "REQUEST_CONFLICT")
        self.assertEqual(self.log.read_text(encoding="utf-8"), log2)
        self.assertEqual(self.log.read_text(encoding="utf-8").splitlines()[:3],
                         [rb.dump(e) for e in [json.loads(line) for line in lines[:3]]])

    def test_old_entry_points_are_not_active(self):
        self.write_fixture([])
        with self.assertRaises(rb.Rejected) as error:
            rb.commit("submit", dict(op="project", actor="库主", project="音频"))
        self.assertEqual(error.exception.error["code"], "INVALID_FIELD")
        self.assertEqual(self.log.read_text(encoding="utf-8"), "")
        with self.assertRaises(rb.Rejected) as error:
            rb.commit("owner", dict(op="skill", actor="库主", title="旧操作", applies="任意",
                                    verified="未验证", steps="步骤", verify="验收",
                                    request_id="legacy-op"))
        self.assertEqual(error.exception.error["code"], "FORBIDDEN")
        self.assertEqual(self.log.read_text(encoding="utf-8"), "")


if __name__ == "__main__":
    unittest.main()
