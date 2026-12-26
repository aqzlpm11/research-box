"""Isolated acceptance tests for Research Box format 2.

Every test copies the program into a private temporary library.  No network,
no installed dependencies, no writes to the formal library or examples.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

from .service_fixture import copy_runtime

ROOT = Path(__file__).resolve().parents[1]

OWNER_CODE = r'''
import json, os, sys
sys.path.insert(0, os.getcwd())
import rb
req = json.loads(sys.stdin.buffer.read().decode("utf-8-sig"))
try:
    out = rb.commit("owner", req, lambda: os.environ.get("OWNER_CONFIRM", "1") == "1")
    print(rb.dump(out))
except (OSError, ValueError) as exc:
    if isinstance(exc, ValueError) and hasattr(exc, "error"):
        err = exc.error
    else:
        err = {"code": "STORE_CONFLICT" if isinstance(exc, OSError) else "INVALID_FIELD",
               "message": str(exc)}
    print(rb.dump({"ok": False, "error": err}))
    sys.exit(1)
'''

OWNER_POPUP = r'''
import ctypes, io, json, os, sys, types
sys.path.insert(0, os.getcwd())
calls = []
def box(*args):
    calls.append(list(args))
    with open(os.environ["CALL_LOG"], "a", encoding="utf-8") as f:
        f.write(json.dumps({"args": calls[-1]}, ensure_ascii=False) + "\n")
    return int(os.environ["MB_RESULT"])
# Keep real drive classification while replacing only the confirmation UI.
if os.name == "nt":
    ctypes.windll.user32 = types.SimpleNamespace(MessageBoxW=box)
else:
    ctypes.windll = types.SimpleNamespace(user32=types.SimpleNamespace(MessageBoxW=box))
sys.argv = ["owner.py", *sys.argv[1:]]
import owner
owner.rb.cli(owner.main)
'''


class Lab:
    def __init__(self, test):
        self.tmp = tempfile.TemporaryDirectory(prefix="rb-v2-")
        test.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve() / "lib"
        self.root.mkdir()
        copy_runtime(ROOT, self.root)
        shutil.copytree(ROOT / "src/web", self.root / "src/web")
        shutil.copytree(ROOT / "examples", self.root / "examples")
        self.home = self.root.parent / "home"
        self.storage = self.home / ".research_box" / "data"
        self.storage.mkdir(parents=True)
        (self.storage / "history.jsonl").write_text("", encoding="utf-8")
        (self.root / "_owner_runner.py").write_text(OWNER_CODE, encoding="utf-8")
        (self.root / "_popup_runner.py").write_text(OWNER_POPUP, encoding="utf-8")
        self.seq = 0

    def env(self, extra=None):
        env = os.environ.copy()
        env.pop("RESEARCH_BOX_DATA_DIR", None)
        env.update(HOME=str(self.home), USERPROFILE=str(self.home), PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
        if extra:
            env.update(extra)
        return env

    def rid(self):
        self.seq += 1
        return f"test-req-{self.seq:04d}"

    def run(self, args, raw=None, argv0="rb.py", extra_env=None):
        if raw is None:
            data = None
        elif isinstance(raw, bytes):
            data = raw
        else:
            data = raw.encode("utf-8")
        proc = subprocess.run([sys.executable, "-B", argv0, *args], cwd=self.root,
                              input=data, capture_output=True, env=self.env(extra_env),
                              timeout=30)
        return proc.returncode, proc.stdout.decode("utf-8", "replace"), proc.stderr.decode("utf-8", "replace")

    def run_json(self, args, raw=None):
        code, out, err = self.run(args, raw)
        try:
            obj = json.loads(out)
        except Exception as exc:
            raise AssertionError(f"expected JSON (rc={code}) args={args}: out={out!r} err={err!r}") from exc
        return code, obj, out, err

    def _payload(self, channel, req, defaults=True):
        body = dict(req)
        if defaults:
            body.setdefault("request_id", self.rid())
            if channel == "submit":
                body.setdefault("actor", "测试员")
        return json.dumps(body, ensure_ascii=False)

    def send_ok(self, channel, req, *flags):
        raw = self._payload(channel, req)
        code, obj, out, err = self.run_json([channel, *flags], raw)
        if code != 0 or obj.get("ok") is not True:
            raise AssertionError(f"{channel} expected success: rc={code} out={out} err={err}")
        return obj

    def send_error(self, channel, req, expected, defaults=True, raw=None, *flags):
        payload = raw if raw is not None else self._payload(channel, req, defaults=defaults)
        code, obj, out, err = self.run_json([channel, *flags], payload)
        if code != 1 or obj.get("ok") is not False:
            raise AssertionError(f"{channel} expected rejection {expected}: rc={code} out={out} err={err}")
        if obj.get("error", {}).get("code") != expected:
            raise AssertionError(f"expected {expected}, got {obj}: err={err}")
        return obj

    def owner_ok(self, req, confirm=True):
        body = dict(req)
        body.setdefault("request_id", self.rid())
        code, out, err = self.run([], raw=json.dumps(body, ensure_ascii=False),
                                  argv0="_owner_runner.py", extra_env={"OWNER_CONFIRM": "1" if confirm else "0"})
        try:
            obj = json.loads(out)
        except Exception as exc:
            raise AssertionError(f"owner non-JSON rc={code}: out={out!r} err={err!r}") from exc
        if code != 0 or obj.get("ok") is not True:
            raise AssertionError(f"owner expected success: rc={code} out={out} err={err}")
        return obj

    def owner_error(self, req, expected, confirm=True):
        body = dict(req)
        body.setdefault("request_id", self.rid())
        code, out, err = self.run([], raw=json.dumps(body, ensure_ascii=False),
                                  argv0="_owner_runner.py", extra_env={"OWNER_CONFIRM": "1" if confirm else "0"})
        try:
            obj = json.loads(out)
        except Exception as exc:
            raise AssertionError(f"owner non-JSON rc={code}: out={out!r} err={err!r}") from exc
        if code != 1 or obj.get("ok") is not False or obj.get("error", {}).get("code") != expected:
            raise AssertionError(f"owner expected {expected}: rc={code} out={out} err={err}")
        return obj

    def popup_cli(self, args, stdin, result):
        log = self.root / "popup-calls.jsonl"
        if log.exists():
            log.unlink()
        code, out, err = self.run(
            args,
            raw=json.dumps(stdin, ensure_ascii=False),
            argv0="_popup_runner.py",
            extra_env={"CALL_LOG": str(log), "MB_RESULT": str(result)},
        )
        calls = []
        if log.exists():
            calls = [json.loads(line)["args"] for line in log.read_text(encoding="utf-8").splitlines() if line]
        return code, out, err, calls

    def show(self, *args):
        code, obj, out, err = self.run_json(["show", *args])
        if code != 0:
            raise AssertionError(f"show {args} failed rc={code} out={out} err={err}")
        return obj

    def show_text(self, *args):
        code, out, err = self.run(["show", *args])
        if code != 0:
            raise AssertionError(f"show {args} failed rc={code} out={out} err={err}")
        return out

    def query(self, *args):
        code, obj, out, err = self.run_json(list(args))
        if code != 0:
            raise AssertionError(f"{args} failed rc={code} out={out} err={err}")
        return obj

    def check_ok(self):
        code, out, err = self.run(["check"])
        if code != 0 or "检查通过" not in out:
            raise AssertionError(f"check failed rc={code} out={out} err={err}")
        return out

    def recover_ok(self):
        code, out, err = self.run([])
        if code != 0 or "检查通过" not in out:
            raise AssertionError(f"recovery failed rc={code} out={out} err={err}")
        return out

    def history_bytes(self):
        return (self.storage / "history.jsonl").read_bytes()

    def tree(self):
        result = {}
        for path in sorted(self.root.parent.rglob("*")):
            if path.is_file() and path.name != ".rb.lock" and "__pycache__" not in path.parts:
                result[path.relative_to(self.root.parent).as_posix()] = path.read_bytes()
        return result

    def project(self, name="音频"):
        return self.owner_ok({"op": "project", "project": name})

    def experiment(self, project="音频", title="基线", purpose="测语音", handoff="先准备环境。", actor="甲"):
        return self.send_ok("submit", {"op": "experiment", "actor": actor, "project": project,
                                       "title": title, "purpose": purpose, "handoff": handoff})

    def asset(self, title="训练数据", kind="数据", purpose="训练", version="v1",
              location="lab-a:/data/v1", actor="甲", **extra):
        req = {"op": "asset", "actor": actor, "kind": kind, "title": title, "purpose": purpose,
               "version": version, "location": location}
        req.update(extra)
        return self.send_ok("submit", req)


class Base(unittest.TestCase):
    def setUp(self):
        self.lab = Lab(self)

    def brief(self, lab=None):
        lab = lab or self.lab
        lab.project()
        e = lab.experiment()
        a = lab.asset()
        self.assertEqual((e["id"], e["rev"], a["id"], a["rev"]), ("E001", 1, "A001", 1))
        return lab


class ValidationTests(Base):
    def test_t02_permissions_fields_limits_and_cli_rejections(self):
        lab = self.lab
        # No project / no ID yet.
        self.assertEqual(lab.query("describe")["projects"], [])
        lab.send_error("submit", {"op": "project", "project": "音频"}, "FORBIDDEN")
        lab.send_error("submit", {"op": "guide", "target": "A001", "rev": 1,
                                  "applies": "x", "verify": "y", "text": "z"}, "FORBIDDEN")
        lab.send_error("submit", {"op": "skill", "title": "x"}, "FORBIDDEN")
        lab.send_error("submit", {"op": "decide", "target": "S001", "rev": 1,
                                  "decision": "采纳", "reason": "x"}, "FORBIDDEN")
        # CLI errors stay JSON on stdout with non-zero exit.
        for args, code in [
            (["new"], "FORBIDDEN"),
            (["show", "E001"], "UNKNOWN_REF"),
            (["show", "E001", "--rev", "1"], "UNKNOWN_REF"),
            (["list", "--limit", "0"], "INVALID_FIELD"),
            (["list", "--offset", "-1"], "INVALID_FIELD"),
            (["list", "--limit", "201"], "INVALID_FIELD"),
            (["list", "--kind", "K"], "INVALID_FIELD"),
            (["inbox", "--status", "不存在"], "INVALID_FIELD"),
            (["show"], "INVALID_FIELD"),
        ]:
            rc, obj, out, err = lab.run_json(args)
            self.assertEqual(rc, 1, (args, out, err))
            self.assertFalse(obj.get("ok"))
            self.assertEqual(obj["error"]["code"], code, (args, obj))
        # Missing/new API surface cannot be smuggled in through old entry names.
        self.assertEqual(lab.history_bytes(), b"")

        lab.project()
        lab.send_error("submit", {"op": "project", "project": "音频"}, "FORBIDDEN")
        lab.owner_error({"op": "project", "project": "音频"}, "DUPLICATE")
        lab.experiment()
        lab.asset()
        before_hist, before_tree = lab.history_bytes(), lab.tree()
        e1 = {"op": "experiment", "actor": "乙", "project": "不存在", "title": "外部",
              "purpose": "x", "handoff": "y"}
        lab.send_error("submit", e1, "PROJECT_CLOSED")
        cases = [
            ({"op": "experiment", "project": "音频", "purpose": "x"}, "INVALID_FIELD"),
            ({"op": "experiment", "project": "音频", "title": "x", "purpose": "x", "handoff": "y", "loss": 0.1}, "INVALID_FIELD"),
            ({"op": "experiment", "project": "音频", "title": "x", "purpose": "x", "handoff": "y", "id": "E999"}, "INVALID_FIELD"),
            ({"op": "experiment", "project": "音频", "title": "x", "purpose": "x", "handoff": "y", "at": "2026-01-01"}, "INVALID_FIELD"),
            ({"op": "experiment", "project": "音频", "title": "x", "purpose": "x", "handoff": "y", "rev": 1}, "INVALID_FIELD"),
            ({"op": "experiment", "project": "音频", "title": " ", "purpose": "x", "handoff": "y"}, "INVALID_FIELD"),
            ({"op": "experiment", "project": "音频", "title": "x\n## 标题", "purpose": "x", "handoff": "y"}, "INVALID_FIELD"),
            ({"op": "experiment", "project": "音频", "title": "题" * 81, "purpose": "x", "handoff": "y"}, "INVALID_FIELD"),
            ({"op": "experiment", "project": "音频", "title": "x", "purpose": "x", "handoff": "交" * 201}, "INVALID_FIELD"),
            ({"op": "experiment", "project": "音频", "title": "x", "purpose": "x", "handoff": "见 @A999"}, "UNKNOWN_REF"),
            ({"op": "experiment", "project": "音频", "title": "x", "purpose": "x", "handoff": "见 @A008"}, "UNKNOWN_REF"),
            ({"op": "experiment", "project": "音频", "title": "x", "purpose": "x", "handoff": "见 @E001/R9"}, "UNKNOWN_REF"),
            ({"op": "asset", "kind": "不存在的类型", "title": "x", "purpose": "x", "version": "v1", "location": "p"}, "INVALID_FIELD"),
            ({"op": "asset", "kind": "数据", "title": "x", "purpose": "x", "version": "v1", "location": "p", "origin": "E001/R1", "source": "外部"}, "INVALID_FIELD"),
            ({"op": "asset", "kind": "数据", "title": "x", "purpose": "x", "version": "v1", "location": "p", "origin": "E001"}, "UNKNOWN_REF"),
            ({"op": "asset", "kind": "数据", "title": "x", "purpose": "x", "version": "v1", "location": "p", "origin": "E999/R1"}, "UNKNOWN_REF"),
            ({"op": "asset", "kind": "数据", "title": "训练数据", "purpose": "x", "version": "v2", "location": "p"}, "DUPLICATE"),
            ({"op": "asset", "kind": "数据", "title": "新数据", "purpose": "x", "version": "v1", "location": "lab-a:/data/v1"}, "DUPLICATE"),
        ]
        for bad, expected in cases:
            lab.send_error("submit", bad, expected)
        # Missing request_id and duplicate JSON keys.
        lab.send_error("submit", {"op": "handoff", "target": "E001", "rev": 1, "handoff": "等待"}, "INVALID_FIELD", defaults=False)
        lab.send_error("submit", {"op": "handoff", "target": "E001", "rev": 1, "handoff": "等待", "request_id": "x" * 101}, "INVALID_FIELD", defaults=False)
        lab.send_error("submit", None, "INVALID_FIELD", raw='{"op":"handoff","op":"report"}')
        lab.send_error("submit", None, "INVALID_FIELD", raw='[]')
        lab.send_error("submit", None, "INVALID_FIELD", raw='{"op":"handoff", "rev": NaN}')
        self.assertFalse(lab.history_bytes() != before_hist)
        self.assertEqual(lab.tree(), before_tree)
        # Valid writes still continue with untouched numbering.
        h = lab.send_ok("submit", {"op": "handoff", "target": "E001", "rev": 1, "handoff": "等待授权"})
        self.assertEqual((h["id"], h["rev"]), ("E001", 2))
        e2 = lab.experiment(title="第二个", handoff="先写方案。")
        self.assertEqual(e2["id"], "E002")
        a2 = lab.asset(title="第二份数据", version="v2", location="lab-a:/data/v2")
        self.assertEqual(a2["id"], "A002")
        # describe advertises no loss field, no skill, no owner actions, and enums.
        d = lab.query("describe")
        self.assertEqual(d["history_format"], 2)
        self.assertEqual(d["plugins"]["line"]["extension"], ".line.json")
        for action in d["actions"]["submit"].values():
            self.assertNotIn("loss", action.get("required", []))
            self.assertNotIn("loss", action.get("optional", []))
        self.assertNotIn("skill", d["actions"]["submit"])
        self.assertEqual(d["enums"]["decision"], ["采纳", "暂缓", "不采纳"])
        self.assertEqual(d["enums"]["state"][:3], ["进行中", "未知", "完成"])
        self.assertIn("音频", d["projects"])

    def test_t02_cli_utf8_and_example_namespace_isolated(self):
        lab = self.lab
        self.brief()
        # Examples are not loaded into the formal catalogue.
        lab.send_error("submit", {"op": "handoff", "target": "E001", "rev": 1,
                                  "handoff": "参考 @A008"}, "UNKNOWN_REF")
        d = lab.query("describe")
        self.assertEqual(d["projects"], ["音频"])
        self.assertEqual(lab.query("list")["records"][0]["id"], "A001")
        # UTF-8 BOM on stdin is accepted by the reader.
        req = {"op": "handoff", "target": "E001", "rev": 1, "handoff": "含中文标点，完成。",
               "actor": "甲", "request_id": lab.rid()}
        rc, out, err = lab.run(["submit"], json.dumps(req, ensure_ascii=False).encode("utf-8-sig"))
        self.assertEqual(rc, 0, (out, err))
        self.assertTrue(json.loads(out)["ok"])



class CliNormalTests(Base):
    def test_run_lifecycle_inputs_guides_and_history(self):
        lab = self.lab
        self.brief()
        a2 = lab.asset(title="训练代码", kind="代码", purpose="训练入口", version="abc123",
                       location="lab-a:/repo/abc123")
        a3 = lab.asset(title="训练环境", kind="环境", purpose="运行环境", version="cuda12",
                       location="lab-a:/env/cuda12")
        self.assertEqual((a2["id"], a2["rev"], a3["id"], a3["rev"]), ("A002", 1, "A003", 1))

        g1 = lab.owner_ok({"op": "guide", "target": "A002", "rev": 1, "applies": "Linux 节点",
                           "verify": "目录含 train.py", "text": "1. 克隆。\n2. 运行。"})
        self.assertEqual((g1["id"], g1["rev"]), ("A002", 2))
        g2 = lab.owner_ok({"op": "guide", "target": "A002", "rev": 2, "applies": "Linux GPU 节点",
                           "verify": "可导入 torch", "text": "1. 登录。\n2. 运行。"})
        self.assertEqual((g2["id"], g2["rev"]), ("A002", 3))
        g3 = lab.owner_ok({"op": "guide", "target": "A003", "rev": 1, "applies": "GPU 机器",
                           "verify": "nvidia-smi 正常", "source": "@A002"})
        self.assertEqual((g3["id"], g3["rev"]), ("A003", 2))
        wd = lab.owner_ok({"op": "withdraw_guide", "target": "A003", "rev": 2,
                           "reason": "节点重建中"})
        self.assertEqual((wd["id"], wd["rev"]), ("A003", 3))
        lab.owner_error({"op": "withdraw_guide", "target": "A003", "rev": 3,
                         "reason": "重复撤下"}, "INVALID_STATE")
        g4 = lab.owner_ok({"op": "guide", "target": "A003", "rev": 3, "applies": "新群",
                           "verify": "校验通过", "text": "重新发布。"})
        self.assertEqual((g4["id"], g4["rev"]), ("A003", 4))
        lab.owner_error({"op": "guide", "target": "A001", "rev": 1, "applies": "数据",
                         "verify": "存在", "text": "数据说明。"}, "INVALID_FIELD")
        lab.owner_error({"op": "guide", "target": "A002", "rev": 3, "applies": "Linux",
                         "verify": "y", "text": "x", "source": "@A999"}, "UNKNOWN_REF")
        lab.owner_error({"op": "guide", "target": "A003", "rev": 4, "applies": "x",
                         "verify": "y", "source": "@A003"}, "INVALID_FIELD")
        old_asset = lab.show("A002", "--rev", "2")
        self.assertEqual(old_asset["sections"][0]["guide_rev"], 2)
        self.assertEqual(len(old_asset["sections"][0]["guides"]), 1)
        current_asset = lab.show("A002")
        self.assertEqual(current_asset["sections"][0]["guide_rev"], 3)
        self.assertEqual(len(current_asset["sections"][0]["guides"]), 2)

        r = lab.send_ok("submit", {
            "op": "run", "target": "E001", "rev": 1, "title": "首轮训练",
            "inputs": [
                {"role": "代码", "ref": "A002", "guide_rev": 2},
                {"role": "环境", "ref": "A003"},
                {"role": "数据", "ref": "A001"},
            ],
            "method": "batch=16", "state": "进行中", "result": "已启动",
            "handoff": "先准备环境。", "occurred_at": "2025-12-01"})
        self.assertEqual((r["id"], r["rev"]), ("E001/R1", 2))
        run = lab.show("E001/R1")
        self.assertEqual(run["rev"], 2)
        self.assertIn("- 状态：进行中", run["body"])
        self.assertIn("- 做法：batch=16", run["body"])
        self.assertIn("- 结果：已启动", run["body"])
        self.assertEqual(run["occurred_at"], "2025-12-01")
        self.assertEqual(run["inputs"], [
            {"role": "代码", "ref": "A002", "guide_rev": 2, "ref_rev": 3},
            {"role": "环境", "ref": "A003", "ref_rev": 4},
            {"role": "数据", "ref": "A001", "ref_rev": 1}])
        self.assertIn("使用：代码 @A002（说明 rev 2） · 环境 @A003 · 数据 @A001", run["body"])
        self.assertEqual(len(run["asset_guides"]), 1)
        ag = run["asset_guides"][0]
        self.assertEqual((ag["ref"], ag["selected"], ag["current"]), ("A002", 2, 3))
        self.assertEqual(ag["guide"]["rev"], 2)
        self.assertIn("1. 克隆。", ag["guide"]["text"])
        old_run = lab.show("E001/R1", "--rev", "2")
        self.assertEqual(old_run, run)
        md = lab.show_text("E001/R1", "--markdown")
        self.assertIn("## R1 首轮训练", md)
        self.assertIn("- 实际时间：2025-12-01", md)
        self.assertIn("- 使用：代码 @A002（说明 rev 2）", md)

        u1 = lab.send_ok("submit", {"op": "update", "target": "E001/R1", "rev": 2,
                                    "state": "进行中", "result": "job-1 运行中",
                                    "handoff": "等待日志。"})
        self.assertEqual((u1["id"], u1["rev"]), ("E001/R1", 3))
        run = lab.show("E001/R1")
        self.assertIn("- 状态：进行中", run["body"])
        self.assertIn("- 做法：batch=16", run["body"])
        self.assertEqual(run["inputs"][0]["ref"], "A002")
        self.assertEqual(len(run["updates"]), 1)
        lab.send_error("submit", {"op": "update", "target": "E001/R1", "rev": 3,
                                  "state": "进行中", "result": "job-1 运行中",
                                  "handoff": "等待日志。"}, "DUPLICATE")
        u2 = lab.send_ok("submit", {"op": "update", "target": "E001/R1", "rev": 3,
                                    "state": "进行中", "result": "job-1 运行中",
                                    "method": "batch=32", "handoff": "降低批量等待。"})
        self.assertEqual(u2["rev"], 4)
        run = lab.show("E001/R1")
        self.assertIn("- 做法：batch=32", run["body"])
        self.assertEqual(run["inputs"][1]["ref"], "A003")
        h = lab.send_ok("submit", {"op": "handoff", "target": "E001", "rev": 4,
                                   "handoff": "已定位显存峰值，准备完成。"})
        self.assertEqual((h["id"], h["rev"]), ("E001", 5))
        lab.send_error("submit", {"op": "handoff", "target": "E001", "rev": 5,
                                  "handoff": "已定位显存峰值，准备完成。"}, "DUPLICATE")
        u3 = lab.send_ok("submit", {"op": "update", "target": "E001/R1", "rev": 5,
                                    "state": "完成", "result": "job-1 完成，准确率 0.9",
                                    "handoff": "结果已交。"})
        self.assertEqual((u3["id"], u3["rev"]), ("E001/R1", 6))
        self.assertIn("- 状态：完成", lab.show("E001/R1")["body"])
        lab.send_error("submit", {"op": "update", "target": "E001/R1", "rev": 6,
                                  "state": "进行中", "result": "想回滚",
                                  "handoff": "回滚。"}, "INVALID_STATE")
        r2 = lab.send_ok("submit", {
            "op": "run", "target": "E001", "rev": 6, "title": "重试训练",
            "inputs": [{"role": "环境", "ref": "A003"}, {"role": "上次运行", "ref": "E001/R1"}, {"role": "数据", "ref": "A001"}],
            "method": "batch=8", "state": "失败", "result": "job-2 OOM",
            "handoff": "降低批量重试。", "occurred_at": "2025-12-02"})
        self.assertEqual((r2["id"], r2["rev"]), ("E001/R2", 7))
        run2 = lab.show("E001/R2")
        self.assertIn("- 状态：失败", run2["body"])
        self.assertEqual(run2["occurred_at"], "2025-12-02")
        lab.send_error("submit", {"op": "update", "target": "E001/R2", "rev": 7,
                                  "state": "进行中", "result": "重试", "handoff": "重试。"},
                       "INVALID_STATE")
        exp = lab.show("E001")
        self.assertEqual(exp["rev"], 7)
        self.assertEqual([s["key"] for s in exp["sections"][1:]], ["E001/R1", "E001/R2"])
        self.assertIn("E001/R2", exp["run_relations"])
        listing = lab.query("list", "--project", "音频", "--kind", "E")
        self.assertEqual([r["id"] for r in listing["records"]], ["E001"])
        self.assertEqual(listing["total"], 1)
        listing = lab.query("list", "--kind", "A", "--limit", "2", "--offset", "1")
        self.assertEqual(len(listing["records"]), 2)
        self.assertEqual(listing["total"], 3)
        listing = lab.query("list", "--query", "重试训练")
        self.assertEqual([r["id"] for r in listing["records"]], ["E001/R2"])
        listing = lab.query("list", "--kind", "E", "--query", "重试训练")
        self.assertEqual(listing["records"][0]["match"]["id"], "E001/R2")
        self.assertEqual([r["id"] for r in listing["records"]], ["E001"])
        lab.send_error("submit", {"op": "experiment", "project": "音频", "title": "基线",
                                  "purpose": "x", "handoff": "y"}, "DUPLICATE")
        lab.send_error("submit", {"op": "asset", "kind": "数据", "title": "训练数据",
                                  "purpose": "x", "version": "v2", "location": "lab-a:/x"},
                       "DUPLICATE")
        lab.check_ok()

    def test_environment_entry(self):
        lab = self.lab
        lab.project()
        env = lab.send_ok("submit", dict(op="asset", kind="环境", title="训练池"))
        self.assertEqual(env["id"], "A001")
        lab.send_error("submit", dict(op="asset", kind="模型", title="缺位置"), "INVALID_FIELD")
        lab.send_error("submit", dict(op="edit", target="A001", rev=1, changes={"kind": "数据"}), "INVALID_FIELD")
        for i, changes in enumerate([dict(location="west"), dict(locations=[]),
                                     dict(kind="数据", location="lab:/data"), dict(kind="环境", locations=[])], 1):
            lab.send_ok("submit", dict(op="edit", target="A001", rev=i, changes=changes))
        lab.check_ok()

    def test_sparse_experiment(self):
        self.lab.project()
        created = self.lab.send_ok("submit", dict(op="experiment", project="音频", title="只有标题"))
        self.assertEqual(created["rev"], 1)

    def test_locations_reports_suggestions_and_inbox(self):
        lab = self.lab
        self.brief()
        loc = lab.send_ok("submit", {"op": "location", "target": "A001", "rev": 1,
                                     "location": "lab-b:/copy", "status": "已核验",
                                     "basis": "哈希一致。"})
        self.assertEqual((loc["id"], loc["rev"]), ("A001", 2))
        asset = lab.show("A001")
        items = asset["sections"][0]["locations"]
        self.assertEqual([i["location"] for i in items], ["lab-a:/data/v1", "lab-b:/copy"])
        self.assertEqual(items[0]["history"][-1]["status"], "未核验")
        self.assertEqual(items[1]["history"][-1]["status"], "已核验")
        self.assertEqual(items[1]["history"][-1]["basis"], "哈希一致。")
        self.assertIn("lab-b:/copy", lab.show_text("A001", "--markdown"))
        lab.send_error("submit", {"op": "location", "target": "A001", "rev": 2,
                                  "location": "lab-b:/copy", "status": "已核验",
                                  "basis": "哈希一致。"}, "DUPLICATE")
        lab.send_error("submit", {"op": "location", "target": "A001", "rev": 2,
                                  "location": "lab-b:/copy", "status": "已核验"}, "INVALID_FIELD")
        lab.send_error("submit", {"op": "location", "target": "A001", "rev": 2,
                                  "location": "lab-b:/copy", "status": "存在"}, "INVALID_FIELD")
        lab.send_error("submit", {"op": "asset", "kind": "数据", "title": "另一份",
                                  "purpose": "x", "version": "v1", "location": "lab-b:/copy"},
                       "DUPLICATE")

        lab.send_ok("submit", {"op": "asset", "title": "本地", "kind": "环境"})
        r = lab.send_ok("submit", {"op": "run", "target": "E001", "rev": 1, "title": "单次",
                                   "inputs": [{"role": "数据", "ref": "A001"}, {"role": "环境", "ref": "A002"}],
                                   "method": "默认参数", "state": "进行中", "result": "已启动",
                                   "handoff": "准备开始。"})
        self.assertEqual((r["id"], r["rev"]), ("E001/R1", 2))
        rep = lab.send_ok("submit", {"op": "report", "target": "E001/R1", "rev": 2,
                                     "title": "训练日志", "summary": "loss 正常，见 @A001。",
                                     "location": "lab-a:/logs/run1.txt"})
        self.assertEqual((rep["id"], rep["rev"], rep["item"]), ("E001/R1", 3, 1))
        lab.send_error("submit", {"op": "report", "target": "E001/R1", "rev": 3,
                                  "title": "训练日志", "summary": "不同摘要",
                                  "location": "lab-a:/logs/other.txt"}, "DUPLICATE")
        lab.send_error("submit", {"op": "report", "target": "E001/R1", "rev": 3,
                                  "title": "其他标题", "summary": "不同摘要",
                                  "location": "lab-a:/logs/run1.txt"}, "DUPLICATE")
        lab.send_error("submit", {"op": "report", "target": "E001/R1", "rev": 3,
                                  "title": "引用缺失", "summary": "见 @E999/R9。",
                                  "location": "lab-a:/logs/missing.txt"}, "UNKNOWN_REF")
        rep2 = lab.send_ok("submit", {"op": "report", "target": "E001/R1", "rev": 3,
                                      "title": "补充说明", "summary": "复核完成。",
                                      "location": "lab-a:/logs/run1-notes.txt"})
        self.assertEqual(rep2["item"], 2)
        run = lab.show("E001/R1")
        self.assertEqual([x["title"] for x in run["reports"]], ["训练日志", "补充说明"])
        self.assertEqual(run["reports"][0]["format"], 2)
        self.assertIn("lab-a:/logs/run1.txt", lab.show_text("E001/R1", "--markdown"))

        s1 = lab.send_ok("suggest", {"op": "suggest", "problem": "补充测试",
                                     "example": "E001/R1", "proposal": "增加边界用例。"})
        self.assertEqual((s1["id"], s1["rev"], s1["decision"]), ("S001", 1, "待审"))
        lab.send_error("suggest", {"op": "suggest", "problem": "补充  测试",
                                   "example": "E001/R1", "proposal": "换个说法。"}, "DUPLICATE")
        pending = lab.query("inbox")
        self.assertEqual([x["id"] for x in pending], ["S001"])
        d1 = lab.owner_ok({"op": "decide", "target": "S001", "rev": 1, "decision": "暂缓",
                           "reason": "等下一轮。"})
        self.assertEqual((d1["id"], d1["rev"], d1["decision"]), ("S001", 2, "暂缓"))
        lab.send_error("suggest", {"op": "suggest", "problem": "补充测试",
                                   "example": "E001/R1", "proposal": "换个说法。"}, "DUPLICATE")
        inbox = lab.query("inbox", "--status", "暂缓")
        self.assertEqual([x["id"] for x in inbox], ["S001"])
        d2 = lab.owner_ok({"op": "decide", "target": "S001", "rev": 2, "decision": "采纳",
                           "reason": "同意。"})
        self.assertEqual((d2["decision"], d2["rev"]), ("采纳", 3))
        self.assertEqual(lab.query("inbox"), [])
        self.assertEqual([x["id"] for x in lab.query("inbox", "--status", "全部")], ["S001"])
        s2 = lab.send_ok("suggest", {"op": "suggest", "problem": "补充测试",
                                     "example": "按 @S001 复核，新增差异。",
                                     "proposal": "再补一个用例。"})
        self.assertEqual(s2["id"], "S002")
        lab.send_error("suggest", {"op": "suggest", "problem": "补充测试",
                                   "example": "没有提及旧建议", "proposal": "重复。"}, "DUPLICATE")
        rc, obj, out, err = lab.run_json(["show", "S001"])
        self.assertEqual(rc, 1)
        self.assertEqual(obj["error"]["code"], "UNKNOWN_REF")
        listing = lab.query("list", "--query", "@A001")
        self.assertEqual([x["id"] for x in listing["records"]], ["A001", "E001/R1"])
        grouped = lab.query("list", "--kind", "E", "--query", "@A001")
        self.assertEqual(grouped["records"][0]["match"]["id"], "E001/R1")
        lab.check_ok()


class WriteSafetyTests(Base):
    def test_duplicate_receipt_stale_and_recovery(self):
        lab = self.lab
        self.brief()
        request = {"op": "handoff", "target": "E001", "rev": 1,
                   "handoff": "首次交接。", "request_id": "receipt-check-001"}
        first = lab.send_ok("submit", request)
        self.assertEqual(first, {"id": "E001", "rev": 2, "ok": True,
                                 "request_id": "receipt-check-001",
                                 "autocheck": {"mode": "off", "policy_rev": 1, "outcome": "off", "rule_ids": []}})
        history = lab.history_bytes()
        tree = lab.tree()
        again = lab.send_ok("submit", request)
        self.assertEqual(again, first)
        self.assertEqual(lab.history_bytes(), history)
        self.assertEqual(lab.tree(), tree)

        index = lab.storage / "index.html"
        index.unlink()
        stale = lab.send_ok("submit", request)
        self.assertEqual(stale, dict(first, view_status="stale"))
        self.assertEqual(lab.history_bytes(), history)
        lab.recover_ok()
        self.assertTrue(index.exists())
        clean = lab.send_ok("submit", request)
        self.assertEqual(clean, first)
        self.assertEqual(lab.history_bytes(), history)
        changed = dict(request, handoff="改了内容。")
        lab.send_error("submit", changed, "REQUEST_CONFLICT")
        self.assertEqual(lab.history_bytes(), history)
        lab.check_ok()

    def test_stale_page_is_refreshed_and_tamper_blocks_write(self):
        lab = self.lab
        self.brief()
        lab.send_ok("submit", {"op": "handoff", "target": "E001", "rev": 1,
                               "handoff": "第二轮交接。"})
        index = lab.storage / "index.html"
        old_page = index.read_bytes()
        lab.send_ok("submit", {"op": "handoff", "target": "E001", "rev": 2,
                               "handoff": "第三轮交接。"})
        history = lab.history_bytes()
        index.write_bytes(old_page)
        result = lab.send_ok("submit", {"op": "handoff", "target": "E001", "rev": 3,
                                        "handoff": "第四轮交接。"})
        self.assertEqual(result["rev"], 4)
        self.assertNotIn("view_status", result)
        self.assertNotEqual(index.read_bytes(), old_page)
        lab.check_ok()

        history = lab.history_bytes()
        page = index.read_bytes()
        tampered = page.replace(b"const data=", b"const datb=", 1)
        self.assertNotEqual(tampered, page)
        index.write_bytes(tampered)
        lab.send_error("submit", {"op": "handoff", "target": "E001", "rev": 4,
                                  "handoff": "不应写入。"}, "STORE_CONFLICT")
        self.assertEqual(lab.history_bytes(), history)
        index.unlink()
        lab.recover_ok()
        lab.check_ok()

    def test_handwritten_projection_is_not_overwritten_without_recovery(self):
        lab = self.lab
        self.brief()
        projection = lab.storage / "projects/音频/E001.md"
        original = projection.read_bytes()
        projection.write_text("手写覆盖内容", encoding="utf-8")
        history = lab.history_bytes()
        lab.send_error("submit", {"op": "handoff", "target": "E001", "rev": 1,
                                  "handoff": "不会覆盖手写。"}, "STORE_CONFLICT")
        self.assertEqual(lab.history_bytes(), history)
        self.assertEqual(projection.read_text(encoding="utf-8"), "手写覆盖内容")
        projection.unlink()
        lab.recover_ok()
        self.assertEqual(projection.read_bytes(), original)
        lab.send_ok("submit", {"op": "handoff", "target": "E001", "rev": 1,
                               "handoff": "恢复后可写。"})
        lab.check_ok()

    def test_owner_popup_default_rejection_and_confirmation(self):
        lab = self.lab
        lab.project()
        before = lab.history_bytes()
        code, out, err, calls = lab.popup_cli(["project", "拒绝项目", "--request-id", "popup-1"], {}, 7)
        self.assertEqual(code, 1, (out, err))
        obj = json.loads(out)
        self.assertFalse(obj["ok"])
        self.assertEqual(obj["error"]["code"], "FORBIDDEN")
        self.assertEqual(len(calls), 1)
        self.assertIn("拒绝项目", calls[0][1])
        self.assertEqual(lab.history_bytes(), before)
        self.assertEqual(lab.query("describe")["projects"], ["音频"])
        code, out, err, calls = lab.popup_cli(["project", "确认项目", "--request-id", "popup-2"], {}, 6)
        self.assertEqual(code, 0, (out, err))
        self.assertTrue(json.loads(out)["ok"])
        self.assertEqual(len(calls), 1)
        self.assertEqual(lab.query("describe")["projects"], ["音频", "确认项目"])
        lab.owner_error({"op": "project", "project": "未确认项目"}, "FORBIDDEN", confirm=False)
        self.assertEqual(lab.query("describe")["projects"], ["音频", "确认项目"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
