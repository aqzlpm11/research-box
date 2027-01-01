"""End-to-end admission tests. Only temporary libraries and loopback fake models."""
import json
import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread
from unittest import skipUnless
from unittest.mock import patch

from src.research_box import autocheck as ac
import rb
from src.research_box import commands, review_log, rule_proposals as rp
import service
from .service_fixture import ServiceFixture

ALLOW = '{"decision":"allow","issues":[]}'
DENY = rb.dump(dict(decision="reject", issues=[
    dict(rule_id="AC03", field="markdown", reason="只覆盖部分样本", suggestion="限定样本范围")]))


def content_review(request):
    system, user = request["messages"]
    context = json.loads(user["content"])
    if context == {"text": "连接测试"}:
        return ALLOW
    markdown = context["changes"]["markdown"]
    if "模拟异常" in markdown:
        return "not-json"
    if "AC03" in system["content"] and "仅部分样本" in markdown:
        return DENY
    return ALLOW


class AutoCheckTests(ServiceFixture):
    def setUp(self):
        super().setUp()
        self.open_project()
        self.calls = []
        self.authorized = []
        self.replacement_used = []
        self.answer = ALLOW
        self.usage = None
        self.status = 200
        self.hold = Event()
        self.release = Event()
        case = self

        class Fake(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                case.authorized.append(self.headers.get("Authorization") == "Bearer fictitious-local-key")
                case.replacement_used.append(self.headers.get("Authorization") == "Bearer other-fictitious-token")
                case.calls.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                answer = case.answer(case.calls[-1]) if callable(case.answer) else case.answer
                if case.hold.is_set():
                    case.hold.clear()
                    case.release.wait(10)
                raw = rb.dump(dict(choices=[dict(message=dict(content=answer))], usage=case.usage)).encode()
                self.send_response(case.status)
                self.end_headers()
                try:
                    self.wfile.write(raw)
                except OSError:
                    pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
        Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.addCleanup(self.release.set)
        self.base = rb.data_dir()
        self.config = dict(model="private-model", url=f"http://127.0.0.1:{server.server_port}/chat",
                           timeout=5, key_env="RB_FAKE_TOKEN")
        os.environ["RB_FAKE_TOKEN"] = "fictitious-test-only"
        self.connect()
        self.req = dict(op="experiment", project=self.project, markdown="# 仅部分样本", request_id="review")
        self.start = self.count()

    def connect(self, **kwargs):
        rb.atomic(self.base / ac.MODELS, rb.dump(dict(fake=dict(self.config, **kwargs))))

    def count(self):
        return len((self.base / rb.LOG).read_bytes().splitlines())

    def totals(self, calls, events):
        self.assertEqual((len(self.calls), self.count() - self.start), (calls, events))

    def post(self, path, request, status=200):
        h = self.harness
        code, _, body = h.json_request("POST", "/api/" + path, request,
                                       {"Cookie": h.cookie, "Origin": f"http://127.0.0.1:{h.port}"})
        self.assertEqual(code, status, str(body)[:250])
        return body

    def mode(self, mode="advisory"):
        p = self.post("owner/autocheck/read", {})
        return self.post("owner/autocheck/save", dict(mode=mode, model="fake", rules=p["rules"],
                                                      policy_rev=p["policy_rev"]))

    def submit(self, error=None, request=None, **extra):
        result, failed, _ = self.harness.tool_call("submit", dict(request or self.req, **extra))
        self.assertEqual(failed, bool(error), str(result)[:300])
        if error:
            self.assertEqual(result["error"]["code"], error)
        return result

    def stdio(self, name, req):
        self.copy_runtime()
        msg = dict(jsonrpc="2.0", id=1, method="tools/call", params=dict(name=name, arguments=req))
        proc = subprocess.run([sys.executable, "-B", str(self.root / "service.py"), "--stdio"],
                              cwd=self.workspace, input=rb.dump(msg)+"\n", capture_output=True,
                              encoding="utf-8", timeout=15, check=True)
        self.assertFalse(proc.stderr)
        result = json.loads(proc.stdout)["result"]
        self.assertEqual(json.loads(result["content"][0]["text"]), result["structuredContent"])
        return result

    def test_trash_policy(self):
        asset = self.send("asset", kind="环境", title="临时")
        self.send("experiment", project=self.project, title="实验")
        self.send("run", occurred_at="未知", target="E001", rev=1, title="运行", inputs=[dict(role="环境", ref=asset["id"])])
        self.mode("required")
        self.answer = DENY
        for target, rev in (("A001", 1), ("E001/R1", 2)):
            req = dict(op="delete", target=target, rev=rev, request_id=target)
            self.submit("AUTOCHECK_REJECTED", request=req)
            self.assertTrue(self.post("submit", req)["deleted"])
            self.assertFalse(self.post("submit", dict(req, rev=rev+1, op="restore", request_id="undo"+target))["deleted"])
        self.assertEqual(len(self.calls), 2)

    def propose(self, **fields):
        return dict(kind="rules", request_id="p1", policy_rev=1, reason="限定抽样范围",
                    changes=[dict(id="AC03", text="样本内结论"), dict(text="检查口径")]) | fields

    def test_proposals(self):
        path = "owner/autocheck/proposals/"
        h = self.harness
        start = self.count()
        self.assertEqual(self.post(path+"read", dict(count_only=True)), {"count": 0})
        for action in ("read", "decide"):
            self.assertEqual(h.json_request("POST", "/api/"+path+action, {})[0], 403)
        req = self.propose()
        receipt = self.stdio("suggest", req)["structuredContent"]
        self.assertEqual(receipt["status"], "待审")
        self.assertFalse((self.base/ac.POLICY).exists())
        self.assertEqual(h.tool_ok("inbox", dict(kind="rules", query="AC03"))[0]["total"], 1)
        decision = dict(id="RP001", policy_rev=1, accept=[dict(index=1, text="仅限定范围")])
        result = self.post(path+"decide", decision)
        self.assertEqual(result["status"], "部分接受")
        self.assertEqual(self.post(path+"decide", decision), result)
        self.post(path+"decide", dict(id="RP001", reject=True), 409)
        self.assertEqual(h.tool_ok("suggest", req)[0], receipt)
        self.assertTrue(h.tool_call("suggest", dict(req,reason="不同理由"))[1])
        second = self.propose(policy_rev=2, request_id="p2", changes=[dict(text="口径一"),dict(text="口径二")])
        h.tool_ok("suggest", second)
        detail = self.stdio("inbox", dict(kind="rules", id="RP001"))["structuredContent"]
        self.assertEqual(detail["results"], [dict(index=1, accepted=True, edited=True, id="AC03"),
                                             dict(index=2, accepted=False)])
        self.assertNotIn("仅限定范围", rb.dump(detail))
        saved = self.post(path+"decide", dict(id="RP002",policy_rev=2,accept=[dict(index=2),dict(index=1)]))
        self.assertEqual(saved["applied_rev"], 3)
        policy = ac.policy_at(self.base)
        self.assertEqual(policy["mode"], "off")
        self.assertEqual(policy["rules"][2]["text"], "仅限定范围")
        self.assertEqual([(r["id"],r["text"]) for r in policy["rules"][-2:]], [("AC06","口径一"),("AC07","口径二")])
        self.assertEqual((self.count(),len(self.calls)), (start,0))
        self.mode("required")
        self.submit()
        self.assertIn("仅限定范围", self.calls[-1]["messages"][0]["content"])

    def test_proposal_validation(self):
        path = "owner/autocheck/proposals/"
        h = self.harness
        current = ac.policy_at(self.base)
        bad = [dict(reason=" "), dict(policy_rev=True), dict(model="fake"), dict(skip_autocheck=True, override_reason='已限定抽样范围'),
               dict(accept=True), dict(changes=[]), dict(changes=[dict(text="x")]*101)]
        bad.extend(dict(changes=changes) for changes in (
            [dict(text="a", enabled=True)], [dict(text="a", id="AC99")], [dict(text=" ")],
            [dict(text="a"*2001)], [dict(text="a"),dict(text="a")],
            [dict(text="a",id="AC03"),dict(text="b",id="AC03")],
            [dict(text=current["rules"][0]["text"])]))
        for fields in bad:
            self.assertTrue(h.tool_call("suggest", self.propose(**fields))[1], fields)
        self.assertTrue(h.tool_call("submit", self.propose())[1])
        self.assertFalse((self.base / rp.FILE).exists())
        h.tool_ok("suggest",self.propose())
        req = dict(id="RP001",policy_rev=1)
        for choices in ([], [dict(index=True)], [dict(index=0)], [dict(index=3)],
                        [dict(index=1,text="")], [dict(index=1,id="AC02")], [dict(index=1)]*2):
            self.post(path+"decide",dict(req,accept=choices),400)
        self.post(path+"decide",dict(req,accept=[dict(index=1)],reject=True),400)
        self.assertEqual(current,ac.policy_at(self.base))
        current["rules"][0]["text"] = "无关变化"
        self.post("owner/autocheck/save",current)
        self.post(path+"decide",dict(req,accept=[dict(index=1)]),409)
        self.assertFalse(self.post(path+"read",dict(id="RP001"))["changes"][0]["blocked"])
        current["policy_rev"]=2
        current["rules"][2]["enabled"]=False
        self.post("owner/autocheck/save",current)
        self.assertTrue(self.post(path+"read",dict(id="RP001"))["changes"][0]["blocked"])
        self.post(path+"decide",dict(req,policy_rev=3,accept=[dict(index=1),dict(index=2)]),409)
        self.assertEqual(len(ac.policy_at(self.base)["rules"]),5)
        self.assertTrue(h.tool_call("suggest", self.propose(request_id="p2",policy_rev=3))[1])
        decision=dict(req,policy_rev=3,accept=[dict(index=2)])
        with ThreadPoolExecutor(2) as pool:
            results=list(pool.map(lambda _:self.post(path+"decide",decision),range(2)))
        self.assertEqual(results[0],results[1])
        self.assertEqual(ac.policy_at(self.base)["policy_rev"],4)
        self.assertEqual(len(ac.policy_at(self.base)["rules"]),6)

    def test_proposal_reject_retry(self):
        policy=self.mode()
        self.answer=DENY
        self.submit("AUTOCHECK_REJECTED")
        req=self.propose(policy_rev=policy["policy_rev"])
        self.harness.tool_ok("suggest", req)
        saved=(self.base/ac.POLICY).read_bytes()
        self.post("owner/autocheck/proposals/decide", dict(id="RP001",reject=True))
        self.assertEqual((self.base/ac.POLICY).read_bytes(),saved)
        self.submit(skip_autocheck=True, override_reason='已限定抽样范围')
        self.totals(1,1)

    def test_proposal_capacity(self):
        path="owner/autocheck/proposals/"
        req=self.propose(changes=[dict(text="新增一"), dict(text="新增二")])
        self.harness.tool_ok("suggest",req)
        rules=ac.policy_at(self.base)["rules"]+[dict(enabled=True,text=f"测试{i}") for i in range(94)]
        self.post("owner/autocheck/save",dict(policy_rev=1,rules=rules,mode="off",model=""))
        self.post(path+"decide",dict(id="RP001",policy_rev=2,accept=[dict(index=1),dict(index=2)]),400)
        self.assertEqual(len(ac.policy_at(self.base)["rules"]),99)
        self.assertEqual(self.post(path+"read",dict(count_only=True))["count"],1)
        self.post(path+"decide",dict(id="RP001",policy_rev=2,accept=[dict(index=1)]))
        self.assertEqual(len(ac.policy_at(self.base)["rules"]),100)

    def test_proposal_mismatch(self):
        self.harness.tool_ok("suggest", self.propose())
        request=dict(id="RP001",policy_rev=1,accept=[dict(index=2)])
        with patch.object(ac,"write_policy",side_effect=OSError):
            self.post("owner/autocheck/proposals/decide",request,409)
        alternate=ac.policy_at(self.base)
        alternate["rules"][1]["text"]="外部恢复的规则"
        rb.atomic(self.base/ac.POLICY,rb.dump(alternate))
        self.post("owner/autocheck/proposals/read",{},409)
        self.post("owner/autocheck/save",alternate,409)
        self.assertEqual(ac.policy_at(self.base),alternate)

    def test_proposal_recovery(self):
        path="owner/autocheck/proposals/"
        self.harness.tool_ok("suggest",self.propose())
        req=dict(id="RP001",policy_rev=1,accept=[dict(index=2)])
        for fail in (1,2,3):
            calls=[]
            def interrupt(target,content):
                calls.append(target)
                if len(calls)==fail:
                    raise OSError
                rb.atomic(target,content)
            with patch.object(rp,"atomic",side_effect=interrupt):
                self.post(path+"decide",req,409)
            result=self.stdio("inbox",dict(kind="rules",id="RP001"))["structuredContent"]
            self.assertEqual(result["status"],"部分接受" if fail==3 else "待审")
            self.assertEqual(ac.policy_at(self.base)["policy_rev"],2 if fail==3 else 1)
        self.post(path+"decide",req)
        self.assertEqual(len(ac.policy_at(self.base)["rules"]),6)
        rb.atomic(self.base/rp.FILE,"{")
        self.post(path+"read",{},409)
        self.assertTrue(self.harness.tool_call("suggest",self.propose())[1])
        self.assertEqual(rb.read(self.base/rp.FILE),"{")
        self.submit()
        self.totals(0,1)

    def test_t01_off(self):
        with patch.object(ac, "chat", side_effect=AssertionError):
            self.assertEqual(self.submit()["autocheck"]["outcome"], "off")
            self.send("edit", target="E001", rev=1, changes=dict(markdown="# 已修改"))
            self.submit("INVALID_FIELD", skip_autocheck=1)
            self.reject("INVALID_FIELD", op="run", occurred_at="未知", target="E001", rev=2, title="无环境")
        self.totals(0, 2)

    def prepare_batch(self):
        env = self.environment()
        for title in ("原始", "另一个", "未整理"):
            self.send("experiment", project=self.project, markdown="# "+title+"\n\n保留此文")
        self.send("run", occurred_at="未知", target="E001", rev=1, markdown="# 基线复测", inputs=[env])
        example = self.harness.tool_ok("describe", {})[0]["actions"]["submit"]["edit"]["items"]["example"]
        example["project"] = self.project
        for item, rev in zip(example["items"], [2, 2, 1, 1]):
            item["rev"] = rev
        self.start = self.count()
        return example

    def scoped(self, *scopes, mode="required"):
        current = self.post("owner/autocheck/read", {})
        rules = [dict(rule, scope=scope) for rule, scope in zip(current["rules"], scopes)]
        return self.post("owner/autocheck/save", dict(policy_rev=current["policy_rev"], mode=mode, model="fake", rules=rules))

    def test_scope_compatibility(self):
        p = self.scoped(["资产标题"],["资产正文"],["实验正文"])
        path = "owner/autocheck/save"
        old = dict(policy_rev=p["policy_rev"], mode="required", model="fake",
                   rules=[{k:v for k,v in r.items() if k!="scope"} for r in p["rules"]])
        for invalid in ([],None,"全部",["未知"],["报告","报告"]):
            with self.assertRaises(rb.Rejected):
                ac.validate(dict(old,rules=[dict(old["rules"][0],scope=invalid)]),p)
        saved = self.post(path,old)
        self.assertEqual(saved["rules"],p["rules"])
        self.post(path,old,409)
        self.harness.tool_ok("suggest",self.propose(policy_rev=saved["policy_rev"]))
        self.post("owner/autocheck/proposals/decide",dict(id="RP001",policy_rev=saved["policy_rev"],
                                                        accept=[dict(index=1,text="仅限定范围")]))
        self.assertEqual(ac.policy_at(self.base)["rules"][2]["scope"],["实验正文"])
        self.send("asset",project=self.project,kind="环境",markdown="# 临时")
        self.send("edit",target="A001",rev=1,changes=dict(markdown="# 临时\n内容"))
        self.send("edit",target="A001",rev=2,changes=dict(title="改名"))
        self.assertEqual([json.loads(c["messages"][1]["content"])["本次变更"] for c in self.calls],
                         [["资产标题","其他"],["资产正文"],["资产标题"]])
        self.send("experiment",project=self.project,markdown="# 标题")
        (self.base/ac.MODELS).write_text("bad")
        self.send("run",target="E001",rev=1,inputs=[dict(role="环境",ref="A001")],title="一次",occurred_at="未知")
        self.reject("INVALID_FIELD",op="edit",target="E001/R1",rev=2,changes=dict(inputs=[]))
        self.assertEqual(len(self.calls),3)

    def test_rule_scopes(self):
        env = self.environment()
        policy = self.scoped(["实验标题"],["实验正文","运行正文","报告"],["运行标题"],["运行输入"],["其他"])
        self.assertEqual(self.harness.tool_ok("describe", {})[0]["autocheck"]["rules"],policy["rules"])
        self.send("experiment",project=self.project,markdown="# 问题")
        self.send("edit",target="E001",rev=1,changes=dict(markdown="# 问题\n正文"))
        self.send("edit",target="E001",rev=2,changes=dict(title="修改"))
        self.send("edit",target="E001",rev=3,changes=dict(markdown="# 修改二\n说明"))
        self.send("run",target="E001",rev=4,markdown="# 运行",occurred_at="未知",inputs=[env],state="进行中")
        self.send("update",target="E001/R1",rev=5,markdown="# 运行\n比较",inputs=[env])
        self.send("edit",target="E001/R1",rev=6,changes=dict(inputs=[dict(env,detail="临时")]))
        self.send("report",target="E001/R1",rev=7,title="报告",markdown="报告正文")
        ids = [[r["id"] for r in json.loads(c["messages"][0]["content"].split(ac.PROMPT)[1])] for c in self.calls]
        self.assertEqual(ids,[["AC01"],["AC02"],["AC01"],["AC01","AC02"],["AC03","AC04","AC05"],
                              ["AC02"],["AC04"],["AC02"]])
        self.answer = DENY
        self.submit("AUTOCHECK_UNAVAILABLE",dict(op="edit",target="E001",rev=8,changes=dict(title="改名"),request_id="x"))
        self.totals(9,9)
        row = self.post("owner/autocheck/history",{})["items"][1]
        self.assertEqual(self.post("owner/autocheck/history",dict(id=row["id"]))["scopes"],{"AC02":policy["rules"][1]["scope"]})

    def test_batch_reuse_boundaries(self):
        req = self.prepare_batch()
        image = self.workspace/"sample.png"
        self.fixture_image(image,"blue")
        req["items"][1]["changes"] = dict(markdown="# 基线复测\n![图](sample.png)",images={"sample.png":str(image)})
        req["items"][3]["changes"] = dict(title="待修")
        self.mode("required")
        self.answer = lambda call: DENY if "待修" in str(call) else ALLOW
        def blocked(n):
            self.submit("AUTOCHECK_REJECTED",req,request_id="batch-"+str(n))
            self.assertEqual(len(self.calls),n)
        blocked(3)
        path = self.base/ac.PASSES
        original = rb.read(path)
        for private in ("待修","基线复测","fictitious-test-only","sample.png","E001","batch-3"):
            self.assertNotIn(private,original)
        blocked(4)
        self.assertEqual(rb.read(path),original)
        self.fixture_image(image,"green")
        blocked(6)
        self.post("submit",dict(op="edit",request_id="dependency",target="A001",rev=1,changes=dict(title="环境2")))
        blocked(8)
        self.mode("required")
        blocked(11)
        self.connect(timeout=4)
        blocked(14)
        rb.atomic(path,"bad")
        blocked(17)
        with patch.object(ac,"TTL",0):
            blocked(20)
        self.assertEqual(self.count()-self.start,1)
        self.submit(request=dict(req["items"][0],op="edit",request_id="single"))
        self.assertEqual(len(self.calls),21)

    def test_batch_reused_dependency_race(self):
        req = self.prepare_batch()
        self.mode("required")
        req["items"][3]["changes"] = dict(title="待修")
        self.answer = lambda call: DENY if "待修" in str(call) else ALLOW
        self.submit("AUTOCHECK_REJECTED",req)
        self.totals(3,0)
        self.answer = ALLOW
        self.hold.set()
        self.release.clear()
        with ThreadPoolExecutor() as pool:
            future = pool.submit(self.submit,"AUTOCHECK_CONTEXT_CHANGED",request=req,request_id="repeat")
            try:
                for _ in range(300):
                    if not self.hold.is_set():
                        break
                    self.release.wait(.01)
                self.assertFalse(self.hold.is_set())
                self.post("submit",dict(op="edit",request_id="race",target="A001",rev=1,changes=dict(title="环境2")))
            finally:
                self.release.set()
            future.result()
        self.totals(4,1)

    def test_batch_scope_and_reuse(self):
        env = self.environment()
        self.submit()
        for n in range(1,23):
            self.send("run",target="E001",rev=n,inputs=[env],occurred_at="未知",title=f"运行{n}")
        self.start = self.count()
        self.scoped(["实验正文"],["实验标题"],["运行正文","报告"])
        items = [dict(target=f"E001/R{i}",rev=23,changes=dict(inputs=[dict(env,detail="补充")])) for i in range(1,23)]
        req = dict(op="edit",request_id="inputs",project=self.project,items=items)
        self.submit(request=req)
        self.totals(0,22)
        self.assertEqual(self.post("owner/autocheck/history",{})["attempts"],0)
        self.scoped(["实验正文"],["实验标题"],["运行输入"])
        for i,item in enumerate(items):
            item.update(rev=45,changes=dict(inputs=[dict(env,detail="待修正" if i==3 else "更新")]))
        self.answer = lambda call: DENY if "待修正" in str(call) else ALLOW
        self.submit("AUTOCHECK_REJECTED",req,request_id="blocked")
        self.totals(22,22)
        items[3]["changes"]["inputs"][0]["detail"]="已修正"
        retry = dict(req,request_id="fixed",items=items[::-1])
        result = self.stdio("submit",retry)["structuredContent"]
        self.assertEqual(sum(d["outcome"]=="reused" for d in result["autocheck"].values()),21)
        self.assertEqual(self.submit(request=retry),result)
        self.totals(23,44)
        rows = self.post("owner/autocheck/history",{})["items"]
        reused = [r for r in rows if r["verdict"]=="reused"]
        self.assertEqual(len(reused),21)
        self.assertTrue(all(r["written"] and r["usage"]=={} and r["elapsed_ms"] is None for r in reused))
        rule, = self.post("owner/autocheck/stats",{})["versions"]
        self.assertEqual((rule["participated"],rule["triggered"]),(23,1))

    def test_batch_review(self):
        req = self.prepare_batch()
        for key, rev, goal in [("E001", 2, 12), ("E002", 1, 8), ("E003", 1, 4)]:
            for i in range(rev, goal):
                self.send("edit", target=key, rev=i, changes=dict(occurred_at=f"2025-01-{i:02d}"))
        for item, rev in zip(req["items"], (12, 12, 8, 4)):
            item["rev"] = rev
        self.start = self.count()
        self.mode("required")
        with (patch.object(commands, "publish", wraps=commands.publish) as publish,
              patch.object(commands, "_store", wraps=commands._store) as store):
            result = self.submit(request=req)
            self.assertEqual((store.call_count, publish.call_count), (1, 1))
        self.assertEqual(result["revs"], {"E001":14,"E002":9,"E003":5})
        self.assertEqual(list(result["autocheck"]), ["E001","E001/R1","E003"])
        context = json.loads(self.calls[0]["messages"][-1]["content"])
        self.assertNotIn("保留此文", str(context))
        self.assertEqual(context["before"]["title"], "原始")
        self.assertEqual(context["after"]["title"], req["items"][0]["changes"]["title"])
        self.assertEqual(result, self.stdio("submit", req)["structuredContent"])
        self.assertEqual(result, self.submit(request=req))
        self.totals(3, 4)
        for rev, changed in ((13, False), (14, True)):
            run = self.harness.tool_ok("show", dict(id="E001/R1", rev=rev))[0]
            self.assertEqual("10 条" in run["markdown"], changed)
        self.assertTrue(all(x["written"] for x in self.post("owner/autocheck/history", {})["items"]))

    def test_batch_stale(self):
        req = self.prepare_batch()
        self.mode("required")
        with patch.object(commands,"publish",side_effect=OSError):
            self.assertEqual(self.submit(request=req)["view_status"],"stale")
        rows = self.post("owner/autocheck/history", {})["items"]
        self.assertEqual(len({r["batch"]["id"] for r in rows}),1)
        self.assertTrue(all(r["written"] and "first" not in r["batch"] for r in rows))
        self.totals(3,4)

    def test_batch_store_failure(self):
        req = self.prepare_batch()
        self.mode("required")
        with patch.object(review_log.store,"write_detail",side_effect=OSError):
            result = self.submit(request=req)
        self.assertEqual(result,self.submit(request=req))
        self.totals(3,4)
        self.assertTrue((self.base / review_log.FAILED).exists())

    def test_batch_override(self):
        req = self.prepare_batch()
        self.mode()
        self.answer = lambda call: DENY if "10 条" in str(call) else ALLOW
        issue, = self.submit("AUTOCHECK_REJECTED", request=req)["error"]["issues"]
        self.assertEqual((issue["index"], issue["target"]), (1,"E001/R1"))
        self.assertTrue(issue["autocheck"]["can_skip"])
        self.totals(3, 0)
        path = "owner/autocheck/history"
        rows = self.post(path, {})["items"]
        self.assertFalse(any(x["written"] for x in rows))
        initial, = {r["batch"]["id"] for r in rows}
        self.assertEqual({r["batch"]["position"] for r in rows}, {1, 2, 4})
        for row in rows:
            self.assertEqual(row["batch"]["total"], 4)
            self.assertEqual(row["batch"]["first"]["target"], "E001/R1")
            self.assertNotIn("failures", row)
            detail = self.post(path, dict(id=row["id"]))
            self.assertEqual(detail["batch_request"], req["request_id"])
            failure, = detail["failures"]
            self.assertEqual((failure["position"],failure["issues"][0]["rule_id"]), (2,"AC03"))
        denied = req["items"][1]
        denied["skip_autocheck"] = True
        self.submit("INVALID_FIELD", request=req)
        denied["override_reason"] = "已注明样本范围"
        moved = [denied, req["items"][0], *req["items"][2:]]
        self.submit("AUTOCHECK_REJECTED", request=dict(req, items=moved))
        self.submit("AUTOCHECK_REJECTED", request=dict(denied, op="edit", request_id=req["request_id"]))
        self.totals(5, 0)
        result = self.stdio("submit", req)["structuredContent"]
        self.assertEqual(result["autocheck"]["E001/R1"]["outcome"], "overridden")
        self.assertEqual(result["autocheck"]["E001"]["outcome"], "reused")
        self.totals(5, 4)
        paired, = [x for x in self.post(path, {})["items"] if x.get("paired")]
        self.assertEqual(self.post(path, dict(id=paired["id"]))["override_reason"], denied["override_reason"])
        self.assertNotEqual(paired["batch"]["id"], initial)
        self.assertNotIn("first", paired["batch"])
        self.assertEqual(self.post(path, dict(id=paired["original_id"]))["batch"]["id"], initial)
        self.assertNotIn(initial, rb.read(self.base / rb.LOG))
        stats = self.post("owner/autocheck/stats", dict(days=7, project=self.project, op="edit"))
        rule, = [r for r in stats["versions"] if r["rule"] == "AC03"]
        self.assertEqual((rule["participated"], rule["triggered"], rule["overridden"]), (5, 3, 1))
        self.assertNotIn(denied["override_reason"], rb.read(self.base / rb.LOG))

    def test_batch_file_and_unrelated_write(self):
        req = self.prepare_batch()
        image = self.workspace / "sample.png"
        self.fixture_image(image, "blue")
        req["items"][1]["changes"] = dict(markdown="# 基线复测\n![图](sample.png)",
                                         images={"sample.png":str(image)})
        self.mode("required")
        with ThreadPoolExecutor() as pool:
            for i in range(2):
                self.hold.set()
                self.release.clear()
                future = pool.submit(service.App().tool, "submit", req)
                try:
                    for _ in range(300):
                        if not self.hold.is_set():
                            break
                        self.release.wait(.01)
                    self.assertFalse(self.hold.is_set())
                    if not i:
                        self.fixture_image(image, "red")
                    else:
                        self.send("experiment", project=self.project, markdown="# 无关修改")
                finally:
                    self.release.set()
                if not i:
                    with self.assertRaises(rb.Rejected) as failure:
                        future.result()
                    self.assertEqual(failure.exception.error["code"], "AUTOCHECK_CONTEXT_CHANGED")
                    self.totals(3, 0)
                else:
                    self.assertEqual(future.result()["count"], 4)
        self.totals(7, 5)
        self.assertEqual(rb.load()[0].records["E004"]["title"], "无关修改")

    def test_batch_required_failure(self):
        req = self.prepare_batch()
        self.mode("required")
        self.answer = DENY
        issues = self.submit("AUTOCHECK_REJECTED", request=req)["error"]["issues"]
        self.assertEqual(len(issues), 3)
        self.assertTrue(all(not i["autocheck"]["can_skip"] for i in issues))
        self.totals(3, 0)
        self.status = 429
        self.submit("AUTOCHECK_UNAVAILABLE", request=req)
        self.totals(6, 0)
        self.post("owner/autocheck/fallback", dict(enabled=True))
        result = self.submit(request=req)
        self.assertTrue(all(x["outcome"] == "fallback" for x in result["autocheck"].values()))
        self.totals(9, 4)

    def test_batch_races(self):
        req = self.prepare_batch()
        self.mode("required")
        for i, code in enumerate(("AUTOCHECK_CONTEXT_CHANGED", "REV_CONFLICT")):
            self.hold.set()
            self.release.clear()
            with ThreadPoolExecutor() as pool:
                future = pool.submit(self.submit, code, request=req)
                try:
                    for _ in range(200):
                        if not self.hold.is_set():
                            break
                        self.release.wait(.01)
                    self.assertFalse(self.hold.is_set())
                    if not i:
                        self.mode("advisory")
                    else:
                        self.post("submit", dict(op="edit", request_id="parallel", target="E002", rev=1,
                                                 changes=dict(occurred_at="2026-03-01")))
                finally:
                    self.release.set()
                future.result()
                latest = self.post("owner/autocheck/history", {})["items"][0]
                self.assertEqual(latest["batch"]["first"]["code"], code)
                if i:
                    self.assertEqual(latest["batch"]["first"]["target"], "E002")
        self.totals(6, 1)

    def test_archive_review_boundary(self):
        self.send("experiment", project=self.project, markdown="# 实验")
        self.send("report", target="E001", rev=1, title="原报告", markdown="可追溯")
        self.send("experiment", project=self.project, markdown="# 对照")
        self.start = self.count()
        self.mode("required")
        self.answer = DENY
        change = dict(attachments=[dict(item=1, archived=True)], occurred_at="2025-10-10")
        req = dict(op="edit", request_id="archive", target="E001", rev=2, changes=change)
        self.submit("INVALID_FIELD", request=req, skip_autocheck=True)
        self.submit("INVALID_FIELD", request=req, changes=dict(attachments=[dict(item=1, archived=1)]))
        result = self.submit(request=req)
        self.assertNotIn("autocheck", result)
        self.assertEqual(result, self.stdio("submit", req)["structuredContent"])
        self.assertEqual(self.stdio("show", dict(id="E001"))["structuredContent"]["archived_count"], 1)
        restore = dict(attachments=[dict(item=1, archived=False)])
        batch = dict(op="edit", request_id="recover", project=self.project,
                     items=[dict(target="E001", rev=3, changes=restore)])
        self.assertNotIn("autocheck", self.submit(request=batch))
        self.totals(0, 2)
        self.submit("AUTOCHECK_REJECTED", request=req, request_id="mixed", rev=4,
                    changes=dict(change, markdown="# 新题"))
        self.totals(1, 2)
        edits = [dict(target="E001", rev=4, changes=change),
                 dict(target="E002", rev=1, changes=dict(title="新对照"))]
        self.submit("AUTOCHECK_REJECTED", request=batch, request_id="mixed-batch", items=edits)
        self.totals(2, 2)
        self.assertEqual(self.harness.tool_ok("show", dict(id="E001"))[0]["rev"], 4)

    def test_time_only_edit(self):
        env = self.send("asset", kind="环境", title="本机")
        self.send("experiment", project=self.project, markdown="# 实验")
        self.send("run", occurred_at="未知", target="E001", rev=1, markdown="# 运行",
                  inputs=[dict(role="环境", ref=env["id"])])
        self.mode("required")
        self.answer = DENY
        rev = 2
        for target in ("E001", "E001/R1"):
            for stamp in ("2026-01-02", None):
                req = dict(op="edit", request_id=f"time-{rev}", target=target, rev=rev,
                           changes=dict(occurred_at=stamp))
                result = self.submit(request=req)
                self.assertNotIn("autocheck", result)
                self.assertEqual(result, self.submit(request=req))
                rev += 1
                self.assertEqual(result["rev"], rev)
        self.submit("REV_CONFLICT", request=req, request_id="stale-time")
        self.submit("INVALID_FIELD", request=req, request_id="bad-time", rev=rev,
                    changes=dict(occurred_at="2026-02-30"))
        self.totals(0, 7)
        for i, fields in enumerate((dict(markdown="# 2026-01-02"),
                                    dict(occurred_at="2026-01-02", markdown="# 新正文"),
                                    dict(occurred_at="2026-01-02", state="完成"))):
            self.submit("AUTOCHECK_REJECTED", request=req, request_id=f"mixed-{i}",
                        rev=rev, changes=fields)
        self.totals(3, 7)

    def test_t02_allow_replay(self):
        self.mode()
        receipt = self.submit()
        self.assertEqual(receipt["autocheck"]["outcome"], "passed")
        self.assertEqual(receipt, self.submit(skip_autocheck=True, override_reason='已限定抽样范围'))
        self.submit("REQUEST_CONFLICT", markdown="其他")
        self.totals(1, 1)

    def test_t03_override(self):
        self.mode()
        self.answer = DENY
        result = self.submit("AUTOCHECK_REJECTED")
        self.assertTrue(result["autocheck"]["can_skip"])
        self.assertEqual(result["autocheck"]["issues"][0]["rule"], ac.DEFAULTS[2])
        self.totals(1, 0)
        self.assertNotIn(self.req["markdown"], rb.read(self.base / ac.RETRIES))
        receipt = self.submit(skip_autocheck=True, override_reason='已限定抽样范围')
        self.assertEqual(receipt["autocheck"]["outcome"], "overridden")
        self.assertEqual(receipt, self.submit())
        self.assertEqual(rb.load()[0].sections["E001"]["markdown"], self.req["markdown"])
        self.assertEqual(ac.retry_cache(self.base / ac.RETRIES), {})
        self.totals(1, 1)

    def test_t04_no_implicit_skip(self):
        self.mode()
        self.answer = DENY
        self.submit("AUTOCHECK_REJECTED", skip_autocheck=True, override_reason='已限定抽样范围')
        self.submit("AUTOCHECK_REJECTED")
        self.totals(2, 0)

    def test_t05_unavailable(self):
        self.mode()
        for i, answer in enumerate(("not json", DENY.replace("AC03", "AC99"), DENY.replace("reject", "allow"),
                                    DENY.replace("只覆盖部分样本", ""), ALLOW)):
            self.answer = answer
            req = dict(self.req, request_id=str(i), markdown=f"# 样本{i}")
            if answer == ALLOW:
                self.connect(timeout=0.15)
                self.hold.set()
            error = self.submit("AUTOCHECK_UNAVAILABLE", req)
            self.assertTrue(error["autocheck"]["can_skip"])
            self.assertEqual(error["autocheck"]["issues"], [])
            self.assertEqual(self.submit(None, req, skip_autocheck=True)["autocheck"]["outcome"], "overridden")
        self.totals(5, 5)

    def test_t06_required(self):
        self.mode("required")
        self.answer = DENY
        self.assertFalse(self.submit("AUTOCHECK_REJECTED")["autocheck"]["can_skip"])
        self.connect(timeout=0.15)
        self.hold.set()
        self.assertFalse(self.submit("AUTOCHECK_UNAVAILABLE", skip_autocheck=True, override_reason='已限定抽样范围')["autocheck"]["can_skip"])
        self.totals(2, 0)
        self.answer = ALLOW
        result = self.submit(skip_autocheck=True, override_reason='已限定抽样范围')
        self.assertEqual(result, self.submit())
        self.assertEqual(result["autocheck"]["outcome"], "passed")
        self.totals(3, 1)
        passed, timeout, denied = self.diagnostics()
        self.assertTrue(passed["written"])
        self.assertFalse(timeout["written"])
        self.assertIn("超时", timeout["error"])
        self.assertGreaterEqual(timeout["elapsed_ms"], 100)
        self.assertEqual(denied["verdict"], "reject")

    def test_t07_identity(self):
        self.submit()
        self.harness.owner("project", project="乙")
        self.send("asset", kind="环境", project="乙", title="其他")
        self.mode()
        self.answer = DENY
        self.reject("REV_CONFLICT", op="edit", target="E001", rev=2, changes={"markdown": "改"})
        self.reject("INVALID_FIELD", op="run", occurred_at="未知", target="E001", rev=1, title="缺少环境")
        self.reject("INVALID_FIELD", op="run", occurred_at="未知", target="E001", rev=1, title="跨项目",
                    inputs=[dict(role="环境", ref="A001")])
        self.totals(0, 3)
        path = self.workspace / "chart.png"
        self.fixture_image(path, "red")
        req = dict(op="report", target="E001", rev=1, request_id="r", title="对比",
                   markdown="![图](chart.png)", images={"chart.png": str(path)})
        for change in ("space", "id", "image", "time", "model", "rule", "mode"):
            self.submit("AUTOCHECK_REJECTED", req)
            other = dict(req, skip_autocheck=True, override_reason='已限定抽样范围')
            if change == "space":
                other["markdown"] += " "
            if change == "id":
                other["request_id"] += "2"
            if change == "image":
                self.fixture_image(path, "blue")
            if change == "time":
                (self.base / ac.RETRIES).write_text(rb.dump({k: dict(v, expires=1) for k, v in
                                                             ac.retry_cache(self.base / ac.RETRIES).items()}))
            if change == "model":
                self.connect(model="other")
            if change == "rule":
                p = ac.policy_at(self.base)
                p["rules"][2]["text"] = "新规则"
                self.post("owner/autocheck/save", p)
            if change == "mode":
                self.mode("required")
            self.submit("AUTOCHECK_REJECTED", other)
        self.totals(14, 3)
        self.assertFalse((self.base / "images").exists())
        self.assertNotIn(str(path), rb.dump(self.calls))
        self.assertFalse(rb.load()[0].sections["E001"].get("reports"))

    def test_media_background(self):
        from examples.audio.generate import generate
        from hashlib import sha256
        generate(self.workspace)
        first, other = (self.workspace / f"{hz}.wav" for hz in (440,660))
        ext = "flac" if shutil.which("ffmpeg") else "wav"
        ref = self.workspace / ("source."+ext)
        if ext=="flac":
            subprocess.run(["ffmpeg","-loglevel","error","-i",str(first),str(ref)],check=True)
        else:
            ref.write_bytes(first.read_bytes())
        image = self.workspace / "sample.png"
        self.fixture_image(image,"blue")
        env = self.environment()
        self.scoped(["实验正文","运行正文","报告"])
        doc = f"# 比较\n![甲](a.{ext}) ![乙](b.{ext}) ![图](sample.png)"
        files = {f"a.{ext}":str(ref), f"b.{ext}":str(ref)}
        self.send("experiment", project=self.project,markdown=doc,files=files,images={"sample.png":str(image)})
        key = sha256(ref.read_bytes()).hexdigest()
        ref.unlink()
        self.send("edit",target="E001",rev=1,changes=dict(markdown=doc+"\n沿用"))
        for call in self.calls:
            facts = json.loads(call["messages"][1]["content"])["media"]
            self.assertEqual(facts[0]["source"],facts[1]["source"])
            self.assertTrue(facts[0]["player"])
            self.assertEqual(facts[2],dict(path="sample.png",type="image"))
        self.assertEqual(len(self.calls),2)
        stored = self.base/"images"/key
        original = stored.read_bytes()
        stored.write_bytes(b"bad")
        self.send("edit",target="E001",rev=2,changes=dict(markdown=doc+"\n缺失"))
        self.assertFalse(json.loads(self.calls[-1]["messages"][1]["content"])["media"][0]["player"])
        # Without FFmpeg the next WAV import shares the exact same content address.
        stored.write_bytes(original)
        self.send("run",target="E001",rev=3,inputs=[env],occurred_at="未知",markdown="# 测试\n![甲](a.wav) ![乙](b.wav)",
                  files={"a.wav":str(first),"b.wav":str(first)})
        self.send("edit",target="E001/R1",rev=4,changes=dict(files={"b.wav":str(other)}))
        ctx = json.loads(self.calls[-1]["messages"][1]["content"])
        self.assertNotEqual(ctx["media"][0]["source"],ctx["media"][1]["source"])
        self.assertEqual(len(ctx["changes"]["files"]),1)
        self.send("report",target="E001/R1",rev=5,title="报告",markdown="![甲](a.wav)",files={"a.wav":str(first)})
        self.send("report",target="E001/R1",rev=6,item=1,markdown="沿用 ![甲](a.wav)")
        self.assertTrue(json.loads(self.calls[-1]["messages"][1]["content"])["media"][0]["player"])
        for private in (str(self.workspace), key, "UklGR"):
            self.assertNotIn(private,rb.dump(self.calls))
        self.totals(7,8)

    def test_audio_review(self):
        from examples.audio.generate import generate
        self.submit()
        self.mode()
        self.answer = DENY
        generate(self.workspace)
        path = self.workspace / "440.wav"
        req = dict(op="report", request_id="audio", target="E001", rev=1, title="试听",
                   markdown="![例](sample.WAV)",files={"sample.WAV":str(path)})
        self.submit("AUTOCHECK_REJECTED", req)
        path.write_bytes((self.workspace/"660.wav").read_bytes())
        self.submit("AUTOCHECK_REJECTED", req, skip_autocheck=True, override_reason='已限定抽样范围')
        self.assertFalse((self.base/"images").exists())
        self.submit(request=req, skip_autocheck=True, override_reason='已限定抽样范围')
        self.totals(2,2)
        for data in (rb.dump(self.calls),self.diagnostic_text()):
            self.assertNotIn(str(path.parent.name),data)
            self.assertNotIn("UklGR",data)

    def test_html_review(self):
        self.submit()
        self.mode()
        self.answer = DENY
        path = self.workspace / "chart.html"
        req = dict(op="report", request_id="html", target="E001", rev=1, title="图表",
                   markdown="![例](chart.html)",files={"chart.html":str(path)})
        path.write_bytes(b"<script>const private_value=45</script>")
        self.submit("AUTOCHECK_REJECTED", req)
        path.write_bytes(b"<script>const private_value=46</script>")
        self.submit("AUTOCHECK_REJECTED", req, skip_autocheck=True, override_reason='已限定抽样范围')
        self.assertFalse((self.base/"images").exists())
        self.submit(request=req, skip_autocheck=True, override_reason='已限定抽样范围')
        self.totals(2,2)
        for data in (rb.dump(self.calls),self.diagnostic_text(),rb.read(self.base/rb.LOG)):
            self.assertNotIn("private_value",data)

    def test_attachment_review(self):
        self.submit()
        self.mode()
        self.answer = DENY
        path = self.workspace / "private.txt"
        path.write_bytes(b"private payload")
        req = dict(op="attach", request_id="attachment", target="E001", rev=1, type="document",
                   location=str(path), name="文档", save=True)
        self.submit("AUTOCHECK_REJECTED", req)
        path.write_bytes(b"changed payload")
        self.submit("AUTOCHECK_REJECTED", req, skip_autocheck=True, override_reason='已限定抽样范围')
        self.assertFalse((self.base/"images").exists())
        receipt = self.submit(request=req, skip_autocheck=True, override_reason='已限定抽样范围')
        self.assertEqual(receipt["autocheck"]["outcome"], "overridden")
        self.answer = ALLOW
        self.hold.set()
        with ThreadPoolExecutor() as pool:
            future = pool.submit(self.submit, "AUTOCHECK_CONTEXT_CHANGED", dict(req, request_id="next", rev=2, type="other"))
            for _ in range(300):
                if not self.hold.is_set():
                    break
                Event().wait(0.01)
            self.assertFalse(self.hold.is_set())
            path.write_bytes(b"another payload")
            self.release.set()
            future.result()
        self.totals(3, 2)
        blob, = (self.base/"images").iterdir()
        self.assertEqual(blob.read_bytes(), b"changed payload")
        for text in (rb.dump(self.calls), self.diagnostic_text()):
            for private in (path.name, blob.name, "payload"):
                self.assertNotIn(private, text)

    def test_t08_stdio(self):
        self.submit()
        self.req = dict(op="edit", request_id="edit", target="E001", rev=1, changes=dict(markdown="复核内容"))
        self.start = self.count()
        self.mode()
        self.answer = DENY
        result = self.stdio("submit", self.req)
        self.assertTrue(result["isError"])
        self.assertTrue(result["structuredContent"]["autocheck"]["can_skip"])
        self.post("submit", dict(self.req, skip_autocheck=True, override_reason='已限定抽样范围'), 400)
        receipt = self.submit(skip_autocheck=True, override_reason='已限定抽样范围')
        self.assertEqual(self.stdio("submit", self.req)["structuredContent"], receipt)
        self.totals(1, 1)
        other = self.workspace / "separate"
        other.mkdir()
        for file in (ac.POLICY, ac.MODELS):
            rb.atomic(other / file, rb.read(self.base / file))
        with patch.dict(os.environ, RESEARCH_BOX_DATA_DIR=str(other)):
            rb.commit("owner", dict(op="project", project=self.project, request_id="p"), lambda: True)
            self.answer = ALLOW
            rb.commit("submit", dict(op="experiment", request_id="initial", title="另一库", project=self.project))
            self.answer = DENY
            self.submit("AUTOCHECK_REJECTED", skip_autocheck=True, override_reason='已限定抽样范围')
        self.totals(3, 1)

    def test_t09_races(self):
        self.submit()
        self.mode("required")
        req = dict(op="edit", target="E001", rev=1, changes={"markdown": "慢修改"}, request_id="slow")
        with ThreadPoolExecutor() as pool:
            for i, code in enumerate(("AUTOCHECK_CONTEXT_CHANGED", "REV_CONFLICT")):
                self.release.clear()
                self.hold.set()
                future = pool.submit(service.App().tool, "submit", req)
                for _ in range(200):
                    if not self.hold.wait(0):
                        break
                    Event().wait(0.01)
                self.assertFalse(self.hold.is_set())
                if i == 0:
                    self.send("experiment", project=self.project, title="其他")
                    self.mode("advisory")
                else:
                    self.send("edit", target="E001", rev=1, changes={"markdown": "更快的修改"})
                self.assertFalse(future.done())
                self.release.set()
                with self.assertRaises(rb.Rejected) as err:
                    future.result(5)
                self.assertEqual(err.exception.error["code"], code)
        self.assertEqual(rb.load()[0].sections["E001"]["markdown"], "更快的修改")
        self.totals(4, 3)
        rows = self.diagnostics()
        self.assertEqual(len(rows), 4)
        slow = [r for r in rows if r["request_id"] == "slow"]
        self.assertEqual(len(slow), 2)
        self.assertTrue(all(not r["written"] and r["output"]["decision"] == "allow" for r in slow))

    def test_t10_feedback(self):
        h = self.harness
        self.answer = DENY
        for i, mode in enumerate(("off", "advisory", "required"), 1):
            p = self.mode(mode)
            req = dict(request_id=f"feedback-{i}", problem=f"规则问题{i}", example="抽听", proposal="允许定性",
                       rule_id="AC03", policy_rev=1)
            self.assertEqual(len(h.tool_ok("inbox", dict(query="AC03"))[0]["suggestions"]), i-1)
            receipt = h.tool_ok("suggest", req)[0]
            h.owner("decide", target=receipt["id"], rev=1, decision="采纳", reason="合理")
            self.assertEqual(p, self.post("owner/autocheck/read", {}))
        policy = ac.policy_at(self.base)
        policy["rules"].reverse()
        policy["rules"].append(dict(text="新增规则", enabled=True))
        self.post("owner/autocheck/save", policy)
        self.post("owner/autocheck/save", policy, 409)
        actual = h.tool_ok("describe", {})[0]
        self.assertEqual(actual, self.stdio("describe", {})["structuredContent"])
        self.assertIn("inputs", actual["actions"]["submit"]["run"]["required"])
        self.assertEqual(actual["autocheck"]["rules"][-1]["id"], "AC06")
        self.totals(0, 6)
        self.submit("AUTOCHECK_REJECTED")
        self.assertTrue(self.stdio("submit", self.req)["isError"])
        for call in self.calls:
            self.assertIn("新增规则", call["messages"][0]["content"])
        self.totals(2, 6)

    def test_delete_rules_preserves_ids_and_feedback(self):
        path = "owner/autocheck/save"
        p = self.mode("required")
        old = p["rules"][-1]
        feedback = dict(request_id="old-rule", problem="规则异议", example="虚构示例", proposal="更新规则",
                        rule_id=old["id"], policy_rev=p["policy_rev"])
        self.harness.tool_ok("suggest", feedback)
        req = dict(policy_rev=p["policy_rev"], mode="required", model="fake", rules=p["rules"][:-1])
        self.post(path, dict(req, rules=[]), 400)
        self.post(path, dict(req, last_rule_number=0), 400)
        updated = self.post(path, req)
        self.post(path, req, 409)
        self.assertEqual(updated["rules"], req["rules"])
        self.assertEqual(self.stdio("describe", {})["structuredContent"]["autocheck"]["rules"], req["rules"])
        self.assertEqual(self.harness.tool_ok("inbox", dict(query=old["id"]))[0]["suggestions"][0]["rule_id"], old["id"])
        self.submit()
        self.assertNotIn(old["text"], self.calls[0]["messages"][0]["content"])
        off = self.post(path, dict(req, policy_rev=updated["policy_rev"], mode="off", rules=[]))
        self.assertEqual(self.post("owner/autocheck/read", {})["rules"], [])
        self.post(path, dict(req, policy_rev=off["policy_rev"], rules=[old]), 400)
        new = self.post(path, dict(req, policy_rev=off["policy_rev"], rules=[dict(enabled=True, text="替代规则")]))
        self.assertEqual(new["rules"][0]["id"], "AC06")
        self.totals(1, 2)

    def test_t11_owner(self):
        self.environment()
        self.start = self.count()
        self.submit()
        self.mode()
        self.answer = DENY
        req = dict(op="correct", target="A001", rev=1, statement="修正", basis="证据")
        token = self.post("owner/preview", req)["token"]
        self.totals(0, 1)
        with patch.object(ac, "admit", side_effect=AssertionError), patch.object(ac, "snapshot", side_effect=AssertionError):
            done = self.post("owner/confirm", dict(token=token))
            self.assertNotIn("autocheck", done)
            self.assertEqual(self.post("owner/confirm", dict(token=token)), done)
            self.mode("required")
            edit = dict(op="edit", target="E001", rev=1, request_id="web-edit", changes=dict(markdown="# 人工"))
            self.assertNotIn("autocheck", self.post("submit", edit))
            self.post("submit", dict(edit, request_id="stale"), 409)
            delete = dict(op="delete", target="E001", rev=2, request_id="delete")
            self.assertNotIn("autocheck", self.post("submit", delete))
            self.assertFalse(self.post("submit", dict(delete, request_id="noop", rev=3))["changed"])
            rb.atomic(self.base / ac.POLICY, "{")
            self.post("submit", dict(op="restore", target="E001", rev=3, request_id="restore"))
        self.totals(0, 5)

    def test_content_driven_model(self):
        self.answer = content_review
        self.mode("required")
        self.post("owner/autocheck/models/test", dict(alias="fake"))
        self.submit("AUTOCHECK_REJECTED")
        rejected = self.stdio("submit", dict(self.req, skip_autocheck=True, override_reason='已限定抽样范围'))["structuredContent"]
        self.assertFalse(rejected["autocheck"]["can_skip"])
        self.submit("AUTOCHECK_UNAVAILABLE", request_id="broken", markdown="# 模拟异常")
        self.totals(4, 0)
        fixed = dict(self.req, request_id="fixed", markdown="# 已限定样本")
        result = self.stdio("submit", fixed)["structuredContent"]
        self.assertEqual(result["autocheck"]["outcome"], "passed")
        self.assertEqual(self.submit(request=fixed), result)
        self.totals(5, 1)

    def test_explicit_fault_fallback(self):
        path = "owner/autocheck/fallback"
        history = "owner/autocheck/history"
        self.mode("required")
        self.answer = content_review
        self.post(path, dict(enabled=1), 400)
        self.assertFalse(self.post("owner/autocheck/read", {})["fallback_enabled"])
        self.post(path, dict(enabled=True))
        self.submit("AUTOCHECK_REJECTED", skip_autocheck=True, override_reason='已限定抽样范围')
        bad = dict(self.req, markdown="# 模拟异常")
        receipt = self.submit(request=bad)
        self.assertEqual(receipt["autocheck"]["outcome"], "fallback")
        self.assertEqual(self.post(history, {})["items"][0]["target"], "E001")
        self.assertEqual(self.stdio("submit", bad)["structuredContent"], receipt)
        self.totals(2, 1)
        rb.atomic(self.base / ac.POLICY, "{")
        self.assertIn("策略文件", self.post("owner/autocheck/read", {})["config_error"])
        self.assertTrue(self.harness.tool_ok("describe", {})[0]["autocheck"]["fallback_enabled"])
        self.submit("INVALID_FIELD", request_id="invalid", source="web.submit")
        second = self.submit(request_id="second")
        self.assertEqual(second["autocheck"]["mode"], "invalid")
        self.post(path, dict(enabled=False))
        self.submit("AUTOCHECK_CONFIG", request_id="third", markdown="# 新的问题")
        rb.atomic(self.base / ac.FALLBACK, '{"enabled":1}')
        self.submit("AUTOCHECK_CONFIG", request_id="third", markdown="# 新的问题")
        self.totals(2, 2)

    def test_combined_save(self):
        path = "owner/autocheck/save"
        policy = self.mode("required")
        req = {k:policy[k] for k in ("mode","model","rules","policy_rev")}
        req["fallback_enabled"] = True
        before = (self.base/ac.POLICY).read_bytes()
        self.post(path, dict(req, fallback_enabled=1), 400)
        self.post(path, dict(req, rules=[]), 400)
        self.post(path, dict(req, policy_rev=1), 409)
        self.assertFalse(ac.fallback_enabled(self.base))
        def fail_flag(target, data):
            if target.name == ac.FALLBACK:
                raise OSError
            rb.atomic(target, data)
        with self.assertRaisesRegex(rb.Rejected, "已恢复"):
            ac.settings(self.base, req, fail_flag)
        self.assertEqual(before, (self.base/ac.POLICY).read_bytes())
        self.assertFalse(ac.fallback_enabled(self.base))
        saved = self.post(path, req)
        self.assertEqual(saved["policy_rev"], policy["policy_rev"]+1)
        self.assertTrue(saved["fallback_enabled"])
        rb.atomic(self.base/ac.MODELS, "{}")
        saved = self.post(path, dict(policy_rev=saved["policy_rev"],fallback_enabled=False))
        self.assertTrue(saved["fallback_only"])
        self.assertEqual(saved["mode"], "required")
        rb.atomic(self.base/ac.POLICY, "{")
        saved = self.post(path, dict(policy_rev=0,fallback_enabled=True))
        self.assertTrue(saved["config_error"])
        self.assertTrue(saved["fallback_enabled"])
        self.assertEqual(rb.read(self.base/ac.POLICY), "{")

    def diagnostics(self):
        with review_log.store.connect(self.base) as db:
            review_log.checked(db,[],0)
            return [review_log.detail(db,r[0]) if not r[1] else json.loads(r[2])
                    for r in db.execute("SELECT id,bypass,summary FROM attempts ORDER BY n DESC")]

    def diagnostic_text(self):
        return (self.base/review_log.DB).read_bytes().decode("utf8","ignore")

    def test_review_history(self):
        path = "owner/autocheck/history"
        self.assertEqual(self.harness.json_request("POST", "/api/"+path, {})[0], 403)
        self.assertEqual(self.post(path, {})["items"], [])
        self.mode()
        self.usage = dict(prompt_tokens=420,completion_tokens=160,total_tokens=580)
        self.answer = DENY
        self.submit("AUTOCHECK_REJECTED")
        self.stdio("submit", dict(self.req, skip_autocheck=True, override_reason='已限定抽样范围'))
        self.submit()
        self.mode("required")
        skipped, = self.post(path, {})["items"]
        self.assertTrue(skipped["paired"])
        self.assertNotIn("messages", skipped)
        self.assertEqual((skipped["written"],skipped["outcome"],skipped["usage"]), (True,"overridden",self.usage))
        row = self.post(path, dict(id=skipped["original_id"]))
        self.assertIsNone(row["target"])
        self.assertEqual(row["messages"], self.calls[0]["messages"])
        self.assertEqual(row["usage"], self.usage)
        self.assertEqual(row["output"], json.loads(DENY))
        self.assertFalse(row["written"])
        self.usage = dict(prompt_tokens=0,completion_tokens=3,total_tokens=False)
        self.answer = "untrusted-upstream"
        self.submit("AUTOCHECK_UNAVAILABLE", request_id="invalid", markdown="# 独立记录")
        bad = self.post(path, {})["items"][0]
        self.assertEqual(bad["usage"]["total_tokens"], 3)
        self.assertEqual(bad["usage"]["prompt_tokens"], 0)
        self.assertIn("解析",bad["error"])
        self.status = 429
        self.submit("AUTOCHECK_UNAVAILABLE", request_id="quota", markdown="# 仅有虚构数据")
        self.assertIn("429", self.post(path, {})["items"][0]["error"])
        self.status = 200
        self.answer = ALLOW
        self.usage = None
        self.stdio("submit",dict(self.req, request_id="ok",markdown="# 修正记录"))
        passed = self.post(path, {})["items"][0]
        self.assertEqual(passed["usage"], {})
        self.assertTrue(passed["written"])
        self.assertEqual(self.post(path, dict(id=row["id"])), row)
        self.assertNotIn("untrusted-upstream", self.diagnostic_text())
        self.totals(4,2)

    def test_history_is_private_and_best_effort(self):
        self.mode("required")
        self.answer = DENY.replace("只覆盖部分样本","fictitious-test-only")
        self.submit("AUTOCHECK_UNAVAILABLE", markdown="# fake\nAuthorization: Bearer unsafe-material")
        self.answer = DENY
        self.submit("AUTOCHECK_REJECTED",markdown="# fake\nhttps://example.invalid/path?sig=fake-signature")
        raw = self.diagnostic_text()
        for secret in ("fictitious-test-only", "unsafe-material", "fake-signature", self.config["url"]):
            self.assertNotIn(secret,raw)
        self.assertIn(review_log.OMITTED,raw)
        self.answer = ALLOW
        with patch.object(review_log.store,"insert",side_effect=OSError):
            receipt = self.submit()
            self.assertEqual(self.submit(),receipt)
        rb.atomic(self.base / review_log.FILE,"bad")
        self.assertIn("warning", self.post("owner/autocheck/history", {}))
        self.submit(request_id="fresh",markdown="# 其他实验")
        self.totals(4,2)

    def test_history_no_connection(self):
        self.mode("required")
        rb.atomic(self.base / ac.MODELS, rb.dump(dict(fake="bad")))
        self.submit("AUTOCHECK_UNAVAILABLE")
        self.post("owner/autocheck/fallback", dict(enabled=True))
        self.assertEqual(self.submit()["autocheck"]["outcome"], "fallback")
        saved, blocked = self.diagnostics()
        self.assertTrue(saved["written"])
        self.assertFalse(blocked["written"])
        for item in (saved, blocked):
            self.assertIsNone(item["elapsed_ms"])
            self.assertNotIn("messages", item)
            self.assertIn("连接不可用",item["error"])
        self.totals(0,1)

    def test_retry_guidance(self):
        self.mode()
        self.answer = content_review
        def http(req):
            return self.harness.rpc("tools/call", dict(name="submit", arguments=req))["result"]

        for i, call in enumerate((http, lambda req: self.stdio("submit", req)), 1):
            raw = call(dict(self.req, request_id=f"bad{i}"))
            self.assertTrue(raw["isError"])
            result = raw["structuredContent"]
            self.assertEqual(json.loads(raw["content"][0]["text"]), result)
            for key in ("尚未写入", "新 request_id", "强行写入", "AC03", "只覆盖部分样本"):
                self.assertIn(key, result["error"]["message"])
            audit = result["autocheck"]
            self.assertIn("限定样本范围", str(audit["issues"]))
            self.assertIn("skip_autocheck=true", audit["retry"])
            self.assertIn("新 request_id", audit["retry"])
            self.assertTrue(call(dict(self.req, request_id=f"good{i}", markdown=f"# 抽样{i}"))["structuredContent"]["ok"])
            self.totals(i*2, i)
        with patch.object(ac, "save_cache", return_value=False):
            result = self.submit("AUTOCHECK_REJECTED")
            self.assertNotIn("skip_autocheck", str(result))
            self.assertIn("未能保存", result["error"]["message"])
        self.mode("required")
        for code in ("AUTOCHECK_REJECTED", "AUTOCHECK_UNAVAILABLE"):
            result = self.submit(code)
            self.assertNotIn("skip_autocheck", str(result))
            self.assertIn("尚未写入", result["error"]["message"])
            self.status = 429
        self.assertIn("未完成", result["autocheck"]["retry"])
        self.assertIn("429", result["error"]["message"])

    def test_override_recovery(self):
        path = "owner/autocheck/history"
        self.mode()
        self.answer = DENY
        self.usage = dict(total_tokens=580)
        self.submit("AUTOCHECK_REJECTED")
        with patch.object(review_log.store, "insert", side_effect=OSError):
            saved = self.submit(skip_autocheck=True, override_reason='已限定抽样范围')
        self.assertEqual(saved, self.stdio("submit", self.req)["structuredContent"])
        self.totals(1, 1)
        forced, denied = self.post(path, {})["items"]
        self.assertEqual((forced["outcome"], forced["usage"], forced["ledger"]), ("overridden", {}, True))
        self.assertEqual((denied["verdict"], denied["usage"]), ("reject", self.usage))
        self.status = 429
        self.post("owner/autocheck/fallback", dict(enabled=True))
        self.submit(request_id="other", markdown="# 故障")
        file = self.base / review_log.FILE
        fallback, reject = self.diagnostics()
        fallback.pop("seq")
        fake = dict(fallback, outcome="overridden", id="fake")
        (self.base/review_log.DB).unlink()
        rb.atomic(file, rb.dump([fake, fallback, reject]))
        rows = self.post(path, {})["items"]
        self.assertEqual([r["outcome"] for r in rows], ["fallback", "overridden", "blocked"])
        self.assertIn("429", rows[0]["error"])
        (self.base/review_log.DB).unlink()
        rb.atomic(file, "bad")
        bad = self.post(path, {})
        self.assertIn("warning", bad)
        self.assertEqual([r["outcome"] for r in bad["items"]], ["fallback", "overridden"])
        self.assertEqual(rb.read(file), "bad")
        self.totals(2, 2)

    def test_large_history(self):
        path = "owner/autocheck/history"
        self.mode()
        self.answer = DENY
        self.submit("AUTOCHECK_REJECTED")
        denied, = self.diagnostics()
        (self.base/review_log.DB).unlink()
        rows = [dict(denied,id=str(i),at="2020-01-01T00:00:00+00:00",messages="x"*9000,
                     verdict="reject" if i%2 else "unavailable") for i in range(1005)]
        file = self.base/review_log.FILE
        rb.atomic(file,rb.dump(dict(limit=200,items=rows)))
        snapshot = file.read_bytes()
        # Only the first owner read imports the entire 9 MiB legacy snapshot.
        with patch.object(self.harness,"timeout",30):
            first = self.post(path,{})
        self.assertEqual(first["migrated"],1005)
        self.assertGreater(first["detail_bytes"],8*1024*1024)
        self.submit("AUTOCHECK_REJECTED",request_id="last",markdown="# 最后一项")
        page = first
        ids = []
        while True:
            ids.extend(r["id"] for r in page["items"])
            if "cursor" not in page:
                break
            page = self.post(path,dict(cursor=page["cursor"]))
        self.assertEqual(ids,[r["id"] for r in rows])
        self.assertEqual(self.post(path,dict(id="1004"))["messages"],"x"*9000)
        self.assertEqual(self.post(path,{})["attempts"],1006)
        self.assertEqual(file.read_bytes(),snapshot)

    def test_history_limits(self):
        path = "owner/autocheck/history"
        for i in range(201):
            record = review_log.Attempt()
            record.begin(dict(self.req,request_id=str(i)),self.project)
            record.data.update(messages="x"*50000,elapsed_ms=12)
            record.finish(self.base)
        rows = self.diagnostics()
        self.assertEqual(len(rows),201)
        self.assertEqual(rows[-1]["request_id"],"0")
        self.assertEqual(rows[-1]["elapsed_ms"],12)
        self.assertIn("messages",rows[-1])
        for bad in (20,True,1.2,"3",0,-1,None,"",2**53):
            self.post(path+"/limit",dict(limit=bad),400)
        self.assertEqual(self.post(path,{})["total"],201)

    def test_exact_review_link(self):
        path = "owner/autocheck/"
        self.mode()
        self.answer = DENY
        for action in ("stats","feedback","cases"):
            self.assertEqual(self.harness.json_request("POST","/api/"+path+action,{})[0],403)
        self.assertIn("override_reason",self.stdio("describe",{})["structuredContent"]["autocheck"]["skip"])
        self.submit("INVALID_FIELD",override_reason="不应接收")
        result = self.stdio("submit",self.req)["structuredContent"]
        self.assertIn("override_reason",result["autocheck"]["retry"])
        self.submit("INVALID_FIELD",skip_autocheck=True)
        self.submit("AUTOCHECK_REJECTED")
        second,first = self.diagnostics()
        for i in range(101):
            attempt = review_log.Attempt()
            attempt.begin(dict(self.req,request_id=str(i)),self.project)
            attempt.finish(self.base)
        saved = self.submit(skip_autocheck=True,override_reason="核实过了")
        self.assertEqual(saved,self.submit(skip_autocheck=True))
        self.assertEqual(saved,self.submit(skip_autocheck=True,override_reason="不能覆盖"))
        h = self.post(path+"history",{})
        self.assertEqual((h["total"],h["attempts"]),(103,104))
        self.assertEqual(h["items"][0]["original_id"],second["id"])
        self.assertEqual(h["items"][0]["override_reason"],"核实过了")
        self.assertEqual(self.post(path+"history",dict(cursor=h["cursor"]))["items"][-1]["id"],first["id"])
        self.totals(2,1)
        self.submit("AUTOCHECK_REJECTED",request_id="old",markdown="# 模拟旧资格")
        cache = ac.retry_cache(self.base/ac.RETRIES)
        for item in cache.values():
            item.pop("attempt_id")
        rb.atomic(self.base/ac.RETRIES,rb.dump(cache))
        old = dict(self.req,request_id="old",markdown="# 模拟旧资格",skip_autocheck=True)
        self.assertTrue(self.stdio("submit",old)["isError"])
        self.submit(request=old,override_reason="旧资格续交")
        self.assertEqual(self.post(path+"stats",{})["unpaired"],{"AC03":1})
        self.totals(3,2)

    def test_review_day(self):
        from datetime import datetime,timedelta
        class Earlier(datetime):
            @classmethod
            def now(cls):
                return datetime.now()-timedelta(days=9)

        self.mode()
        self.answer = DENY
        with patch.object(review_log,"datetime",Earlier):
            self.submit("AUTOCHECK_REJECTED")
        self.submit(skip_autocheck=True,override_reason="沿用原文")
        path = "owner/autocheck/"
        self.assertTrue(self.post(path+"history",dict(days=7))["items"][0]["paired"])
        for days,expected in [(7,0),(30,1)]:
            versions = self.post(path+"stats",dict(days=days))["versions"]
            current = next(v for v in versions if v["rule"]=="AC03")
            self.assertEqual(current["overridden"],expected)
            self.assertEqual(len(self.post(path+"cases",dict(rule="AC03",days=days))["items"]),expected)
        # Recreate the previous JSON pair without a link or reason.
        forced,denied = self.diagnostics()
        forced.pop("original_id")
        forced.pop("override_reason")
        denied["at"] = forced["at"]
        (self.base/review_log.DB).unlink()
        rb.atomic(self.base/review_log.FILE,rb.dump(dict(limit=5000,items=[forced,denied])))
        paired, = self.post(path+"history",{})["items"]
        self.assertTrue(paired["paired"])
        self.assertEqual(paired["override_reason"],"旧版未记录")

    def test_rule_versions(self):
        path = "owner/autocheck/"
        p = self.mode()
        self.answer = DENY
        original = p["rules"][2]["text"]
        for i,text in enumerate((original,"改写后",original)):
            p["rules"][2]["text"] = text
            p = self.post(path+"save",dict(policy_rev=p["policy_rev"],model="fake",mode="advisory",rules=p["rules"]))
            self.submit("AUTOCHECK_REJECTED",request_id=str(i))
        stats = self.post(path+"stats",dict(days=30))
        found = {v["text"]:v for v in stats["versions"] if v["rule"]=="AC03"}
        self.assertEqual(found[original]["participated"],2)
        self.assertEqual(found["改写后"]["participated"],1)
        self.assertEqual(len(self.post(path+"cases",dict(rule="AC03",version=found[original]["version"]))["items"]),2)
        self.assertFalse(self.post(path+"cases",dict(rule="AC03",op="edit"))["items"])
        self.assertEqual(self.post(path+"cases",dict(rule="AC03",project="另一项目"))["distribution"],{})
        p["rules"].pop(2)
        self.post(path+"save",dict(policy_rev=p["policy_rev"],model="fake",mode="advisory",rules=p["rules"]))
        self.assertEqual(len(self.post(path+"cases",dict(rule="AC03"))["items"]),3)

    def test_rule_statistics(self):
        self.mode()
        self.submit(request_id="accepted",markdown="# 已通过")
        self.answer = rb.dump(dict(decision="reject",issues=[
            dict(rule_id=rule, field=field,reason="抽样",suggestion="限定范围")
            for rule,field in [("AC01","a"),("AC01","b"),("AC02","a")]]))
        self.submit("AUTOCHECK_REJECTED")
        cache = (self.base/ac.RETRIES).read_bytes()
        for bad in (None,False," ", "a"*501,"password=hidden"):
            self.submit("INVALID_FIELD",skip_autocheck=True,override_reason=bad)
            self.assertEqual(cache,(self.base/ac.RETRIES).read_bytes())
        result = self.stdio("submit",dict(self.req,skip_autocheck=True,override_reason="样本范围明确"))["structuredContent"]
        self.assertEqual(result,self.submit())
        self.assertNotIn("样本范围明确",rb.read(self.base/rb.LOG))
        self.totals(2,2)
        def call(action,status=200,**kw):
            return self.post("owner/autocheck/"+action,kw,status)
        h = call("history")
        self.assertEqual((h["total"],h["attempts"]),(2,3))
        self.assertEqual(h["items"][0]["override_reason"],"样本范围明确")
        versions = call("stats",days=7,project=self.project,op="experiment")["versions"]
        for row in versions:
            if row["rule"] in ("AC01","AC02"):
                self.assertEqual((row["participated"],row["triggered"],row["overridden"]),(2,1,1))
        item, = call("cases",rule="AC01")["items"]
        self.assertTrue(item["paired"])
        args = dict(rule="AC01",id=item["hit_id"])
        for mark,old,status in [("mistaken","",200),("mistaken","",200),("valid","",409),
                                ("valid","mistaken",200),("","valid",200)]:
            call("feedback",status,mark=mark,previous=old,**args)
        self.assertEqual(call("cases",rule="AC02")["items"][0]["mark"],"")

    def test_fallback_failures_visible(self):
        self.mode("required")
        path = "owner/autocheck/history"
        self.post("owner/autocheck/fallback", dict(enabled=True))
        self.connect(timeout=0.15)
        self.hold.set()
        self.submit()
        self.release.set()
        self.hold.clear()
        self.answer = "bad json"
        self.submit(request_id="json", markdown="# 无效返回")
        rb.atomic(self.base / ac.MODELS, rb.dump(dict(fake="bad")))
        self.submit(request_id="unreachable", markdown="# 无连接")
        rb.atomic(self.base / ac.POLICY, "{")
        self.submit(request_id="policy", markdown="# 策略错误")
        rows = self.post(path, {})["items"]
        self.assertEqual(len(rows), 4)
        self.assertTrue(all(r["written"] and r["outcome"] == "fallback" for r in rows))
        self.assertIn("超时", rows[-1]["error"])
        self.totals(2, 4)
        rb.atomic(self.base / rb.LOG, "bad")
        self.post(path, {}, 409)

    def test_ledger_only_fallback(self):
        path = "owner/autocheck/history"
        self.mode("required")
        self.post("owner/autocheck/fallback", dict(enabled=True))
        self.status = 429
        self.submit()
        file = self.base / review_log.FILE
        row, = self.diagnostics()
        row.pop("seq")
        (self.base/review_log.DB).unlink()
        rb.atomic(file, rb.dump([row]))
        with patch.object(review_log.store, "insert", side_effect=OSError):
            receipt = self.submit(request_id="another", markdown="# 另一项")
        rows = self.post(path, {})["items"]
        self.assertEqual(len(rows), 2)
        self.assertIn("429", rows[1]["error"])
        detail = self.post(path, dict(id=rows[0]["id"]))
        self.assertTrue(detail["ledger"])
        self.assertEqual(detail["target"], receipt["id"])
        self.assertNotIn("另一项", rb.dump(detail))
        file.unlink()
        (self.base/review_log.DB).unlink()
        self.assertTrue(all(r["ledger"] for r in self.post(path, {})["items"]))
        (self.base/review_log.DB).unlink()
        rb.atomic(file, "bad")
        bad = self.post(path, {})
        self.assertIn("warning", bad)
        self.assertEqual(len(bad["items"]), 2)
        self.assertEqual(rb.read(file), "bad")
        self.totals(2, 2)

    def test_t12_recovery(self):
        self.mode("required")
        self.answer = "untrusted-response"
        result = self.submit("AUTOCHECK_UNAVAILABLE")
        p = self.post("owner/autocheck/read", {})
        rb.atomic(self.base / ac.POLICY, "{corrupt")
        self.submit("AUTOCHECK_CONFIG")
        settings = self.post("owner/autocheck/read", {})
        self.assertTrue(settings["config_error"])
        self.harness.tool_ok("inbox", {})
        rb.reader(rb.load()[0])
        self.post("owner/autocheck/save", dict(policy_rev=0, rules=[], model="", mode="off"))
        for private in ("untrusted-response", self.req["markdown"], "fictitious-test-only", self.config["url"],
                        "private-model"):
            self.assertNotIn(private, rb.dump([p, result, settings, rb.read(self.base / rb.LOG)]))
        self.totals(1, 0)

    def test_remote_model_endpoints(self):
        path = "owner/autocheck/models/add"
        for index, host in enumerate(("models.example.invalid:8443", "192.0.2.5:8000",
                                      "[2001:db8::2]:9000", "localhost:8080", "[::1]:8888")):
            scheme = "https" if not index else "http"
            endpoint = "v1/chat/completions"
            url = f"{scheme}://{host}/{endpoint}"
            alias = f"server-{index}"
            with patch.object(ac, "chat") as chat:
                self.assertEqual(self.post(path, dict(alias=alias, model="demo", url=url)),
                                 dict(alias=alias, available=True))
                chat.assert_not_called()
            with patch.object(ac.http.client, "HTTPSConnection") as tls, patch.object(ac.http.client, "HTTPConnection") as plain:
                config = ac.models(self.base)[alias]
                self.assertEqual(config["url"], url)
                client = tls if scheme == "https" else plain
                resp = client.return_value.getresponse.return_value
                resp.status = 200
                resp.read.return_value = b'{"choices":[{"message":{"content":"ok"}}]}'
                connection = ac.binding(dict(config, key_env="RB_FAKE_TOKEN"))
                self.assertEqual(ac.chat(connection, {}, []), "ok")
                name, port = host.rsplit(":", 1)
                client.assert_called_once_with(name.strip("[]"), int(port), timeout=20)
                request = client.return_value.request
                self.assertEqual(request.call_args.args, ("POST", "/" + endpoint))
                self.assertEqual(request.call_args.kwargs["headers"]["Authorization"], "Bearer fictitious-test-only")
                resp.status = 302
                with self.assertRaises(ValueError):
                    ac.chat(connection, {}, [])
                self.assertEqual(request.call_count, 2)
        self.totals(0, 0)

    def test_advisory_cache_failure(self):
        self.assertIsNone(ac.binding(dict(self.config, url="http://127.0.0.1@other.invalid/chat")))
        self.mode()
        self.answer = DENY
        with patch.object(ac, "save_cache", return_value=False):
            out = self.submit("AUTOCHECK_REJECTED")
            self.assertFalse(out["autocheck"]["can_skip"])
        self.submit("AUTOCHECK_REJECTED", skip_autocheck=True, override_reason='已限定抽样范围')
        self.totals(2, 0)

    def test_file_rechecked_and_identical_concurrent_request(self):
        self.submit()
        self.mode("required")
        image = self.workspace / "result.png"
        self.fixture_image(image, "blue")
        report = self.workspace / "draft.md"
        report.write_text("# 图\n![图](result.png)", encoding="utf-8")
        req = dict(op="report", target="E001", rev=1, request_id="same", title="图",
                   location=str(report), save=True)
        with ThreadPoolExecutor() as pool:
            for i in range(3):
                self.release.clear()
                self.hold.set()
                future = pool.submit(service.App().tool, "submit", req)
                for _ in range(300):
                    if not self.hold.is_set():
                        break
                    Event().wait(0.01)
                self.assertFalse(self.hold.is_set())
                if i == 0:
                    self.fixture_image(image, "red")
                elif i == 1:
                    report.write_text("# 新图\n![图](result.png)", encoding="utf-8")
                else:
                    done = self.submit(None, req)
                self.release.set()
                if i < 2:
                    with self.assertRaises(ac.Blocked) as err:
                        future.result(5)
                    self.assertEqual(err.exception.error["code"], "AUTOCHECK_CONTEXT_CHANGED")
                    self.assertFalse(err.exception.response["autocheck"]["can_skip"])
                    self.assertFalse((self.base / "images").exists())
                else:
                    self.assertEqual(future.result(5), done)
        self.assertNotIn(str(report), rb.dump(self.calls))
        self.totals(4, 2)

    def test_review_uses_current_run_only(self):
        env = self.environment()
        self.submit()
        self.send("run", occurred_at="未知", target="E001", title="运行", inputs=[env], rev=1, result="原观察", state="进行中")
        self.mode("required")
        self.send("update", target="E001/R1", state="完成", rev=2)
        data = json.loads(self.calls[-1]["messages"][1]["content"])
        self.assertEqual(data["after"]["inputs"], [env])
        self.assertEqual(data["after"]["结果"], "原观察")
        self.assertEqual(data["before"]["状态"], "进行中")
        self.assertNotIn(self.req["markdown"], rb.dump(data))
        self.totals(1, 4)

    def test_actual_runs_only(self):
        planned = self.environment()
        actual = self.send("asset", kind="环境", project=self.project, markdown="# 实际环境")
        env = dict(role="环境", ref=actual["id"])
        self.send("experiment", project=self.project, markdown="# 计划 @A001")
        self.mode("required")
        self.start = self.count()
        req = dict(op="run", occurred_at="未知", target="E001", rev=1, inputs=[env], markdown="# 已启动", request_id="started")
        undated = {k: v for k, v in req.items() if k != "occurred_at"}
        self.submit("INVALID_FIELD", undated)
        self.submit("INVALID_FIELD", undated, occurred_at="2026-02-30")
        self.submit("INVALID_STATE", req, state="待执行")
        self.submit("INVALID_FIELD", req, inputs=[])
        self.totals(0, 0)
        receipt = self.submit(request=req, state="进行中")
        self.assertEqual(receipt, self.submit(request=req, state="进行中"))
        self.submit("REV_CONFLICT", req, request_id="stale")
        self.reject("INVALID_STATE", op="update", target="E001/R1", rev=2, state="待执行")
        self.reject("INVALID_STATE", op="edit", target="E001/R1", rev=2, changes=dict(state="待执行"))
        self.totals(1, 1)
        for rev, state in enumerate(("完成", "失败", "未知"), 2):
            self.submit(request=req, state=state, rev=rev, request_id=state, markdown="# " + state)
        self.totals(4, 4)
        self.assertEqual(self.stdio("list", dict(input=planned["ref"]))["structuredContent"]["total"], 0)
        self.assertEqual(self.harness.tool_ok("list", dict(input=env["ref"]))[0]["total"], 4)
        self.assertNotIn("待执行", rb.reader_data(rb.load()[0])["enums"]["states"])

    def test_prior_format_plan(self):
        planned = self.environment()
        self.submit()
        req = dict(op="run", target="E001", rev=1, state="待执行", inputs=[planned],
                   markdown="# 旧计划", request_id="old-run")
        # Generate a format-2 event using the previous admission rules.
        with patch.object(commands, "check_start"), patch.object(commands, "check_run_state", return_value=False) as legacy:
            receipt = self.submit(request=req)
            legacy.assert_called_once()
        self.send("report", target="E001/R1", title="旧报告", markdown="保留这段", rev=2)
        self.assertEqual(receipt, self.submit(request=req))
        def show(**kw):
            return self.harness.tool_ok("show", kw)[0]
        old = show(id="E001/R1", rev=2)
        self.assertEqual(old["inputs"], [planned])
        self.assertNotIn("input", [e["kind"] for e in old["relations"]["outgoing"]])
        self.send("edit", target="E001/R1", rev=3, changes=dict(markdown="# 新说明"))
        self.send("experiment", project=self.project, markdown="# 另一项")
        self.send("edit", target="E001/R1", rev=4, changes=dict(parent="E002", parent_rev=1))
        target = "E002/R1"
        self.assertFalse(self.harness.tool_ok("list", dict(input="A001"))[0]["total"])
        self.assertEqual(show(id=target, item=1)["markdown"], "保留这段")
        self.reject("INVALID_FIELD", op="update", target=target, rev=2, state="进行中")
        self.reject("INVALID_FIELD", op="edit", target=target, rev=2, changes=dict(state="完成"))
        self.send("edit", target="A001", rev=1, changes=dict(markdown="# 新环境说明"))
        self.send("update", target=target, rev=2, state="进行中", inputs=[planned])
        self.assertEqual(show(id=target)["inputs"][0]["ref_rev"], 2)
        self.assertEqual(self.harness.tool_ok("list", dict(input="A001"))[0]["total"], 1)

    def test_input_revision_and_filter(self):
        h = self.harness
        env = self.environment()
        self.send("asset", project=self.project, kind="代码", markdown="# 训练代码", location="lab:/old")
        for rev in range(1, 7):
            self.send("edit", target="A002", rev=rev, changes=dict(markdown=f"# 修改{rev}"))
        self.submit()
        code = dict(role="代码", ref="A002")
        self.send("run", occurred_at="未知", rev=1, target="E001", inputs=[env, code], state="进行中", markdown="# 运行甲")
        self.send("edit", target="A002", rev=7, changes=dict(locations=[dict(location="lab:/new")]))
        self.send("update", rev=2, target="E001/R1", inputs=[dict(code, detail="commit abc"), env, code])
        self.send("experiment", project=self.project, markdown="# 目标")
        self.send("edit", target="E001/R1", rev=3, changes=dict(parent="E002", parent_rev=1))
        def show(id, **kw):
            return h.tool_ok("show", dict(id=id, **kw))[0]
        self.assertIn("lab:/old", rb.dump(show("A002", rev=7)))
        self.assertIn("lab:/new", rb.dump(show("A002")))
        self.assertEqual(show("E002")["sections"][1]["inputs"][0]["ref_rev"], 7)
        self.send("edit", target="E002/R1", rev=2, changes=dict(parent="E001", parent_rev=4))
        inputs = show("E001/R1")["inputs"]
        self.assertEqual([i["ref_rev"] for i in inputs], [7, 1, 7])
        self.assertNotIn("_input_revs", rb.dump(show("E001")))
        self.assertNotIn("ref_rev", rb.read(self.base/rb.LOG))
        self.reject("INVALID_FIELD", op="edit", target="E001/R1", rev=5, changes=dict(inputs=inputs))
        self.send("edit", target="E001/R1", rev=5, changes=dict(inputs=[env]))
        self.send("edit", target="E001/R1", rev=6, changes=dict(inputs=[env, code, code]))
        self.assertEqual(show("E001/R1")["inputs"][1]["ref_rev"], 8)
        previous = dict(role="上次运行", ref="E001/R1")
        self.send("run", occurred_at="未知", target="E001", rev=7, markdown="# 使用乙 @A002", inputs=[env, previous, dict(role="其他",detail="A002")])
        self.send("edit", target="E001/R1", rev=8, changes=dict(parent="E002", parent_rev=3))
        h.owner("project", project="另一项目")
        other = self.environment("另一项目")
        def find(**kw):
            args = dict(project=self.project, **kw)
            result = h.tool_ok("list", args)[0]
            self.assertEqual(result, self.stdio("list", args)["structuredContent"])
            return result
        for alias in ("E001/R1", "E002/R1"):
            self.assertEqual(find(input=alias, parent="E001", query="使用乙")["total"], 1)
        self.assertEqual(find(input="A002")["total"], 1)
        self.assertEqual(find(input="A001", limit=1, offset=1)["total"], 2)
        self.assertEqual(find(input="A002", parent="E001")["total"], 0)
        for args in (dict(input=[]), dict(input="A002", kind="E"), dict(input="E001"),
                     dict(input=other["ref"]), dict(input="A999")):
            args["project"] = self.project
            error = h.tool_call("list", args)[0]["error"]["code"]
            self.assertEqual(error, "UNKNOWN_REF" if args["input"] in (other["ref"],"A999") else "INVALID_FIELD")
            self.assertEqual(error, self.stdio("list", args)["structuredContent"]["error"]["code"])
        self.send("delete", target="E001", rev=9)
        self.assertEqual(find(input="E002/R1", deleted=True)["total"], 1)

    def test_effort_and_connection_probe(self):
        path = "owner/autocheck/models/"
        draft = dict(model="demo", url=self.config["url"], api_key="fictitious-local-key",
                     reasoning_effort="high")
        before = (self.base/ac.MODELS).read_bytes()
        self.assertEqual(self.harness.json_request("POST", "/api/"+path+"test", draft)[0], 403)
        self.post(path+"test", dict(draft, reasoning_effort="invalid"), 400)
        self.post(path+"test", dict(alias="fake", url=draft["url"]), 400)
        self.post(path+"test", dict(draft, key_env="HOME"), 400)
        self.totals(0, 0)
        result = self.post(path+"test", draft)
        self.assertTrue(result["ok"])
        self.assertTrue(self.authorized[0])
        self.assertNotIn(self.req["markdown"], rb.dump(self.calls))
        self.assertNotIn(ac.DEFAULTS[0], rb.dump(self.calls))
        self.assertEqual(self.calls[0]["reasoning_effort"], "high")
        self.post(path+"test", dict(alias="fake"))
        self.assertNotIn("reasoning_effort", self.calls[-1])
        self.assertEqual((self.base/ac.MODELS).read_bytes(), before)
        self.totals(2, 0)
        saved = self.post(path+"add", dict(alias="new", model="demo", url=draft["url"], reasoning_effort="low"))
        self.assertEqual(saved["reasoning_effort"], "low")
        change = dict(alias="fake", previous="", reasoning_effort="medium")
        self.post(path+"effort", change)
        self.post(path+"effort", change, 409)
        self.post(path+"effort", dict(change, url=draft["url"]), 400)
        self.assertEqual(ac.models(self.base)["fake"], dict(self.config, reasoning_effort="medium"))
        self.mode("required")
        self.submit()
        self.assertEqual(self.calls[-1]["reasoning_effort"], "medium")
        self.totals(3, 1)
        self.post(path+"effort", dict(change, previous="medium", reasoning_effort=""))
        self.assertEqual(ac.models(self.base)["fake"], self.config)

    def test_effort_change_invalidates_skip(self):
        self.mode()
        self.answer = DENY
        first = self.submit("AUTOCHECK_REJECTED")
        self.assertTrue(first["autocheck"]["can_skip"])
        self.post("owner/autocheck/models/effort", dict(alias="fake", previous="", reasoning_effort="high"))
        self.submit("AUTOCHECK_REJECTED", skip_autocheck=True, override_reason='已限定抽样范围')
        self.totals(2, 0)

    def test_probe_errors_never_echo_private_material(self):
        path = "owner/autocheck/models/test"
        self.answer = "private-reply"
        for failure, hint in [(None, "格式"), (TimeoutError("private"), "超时"),
                              (ConnectionRefusedError("private"), "连接")]:
            with patch.object(ac, "chat", side_effect=failure, return_value=self.answer) as call:
                result = self.post(path, dict(alias="fake"), 400)
                self.assertIn(hint, result["error"]["message"])
                self.assertNotIn("private", rb.dump(result))
                call.assert_called_once()
        with patch.object(ac.http.client, "HTTPConnection") as client:
            client.return_value.getresponse.return_value.status = 401
            with self.assertRaisesRegex(rb.Rejected, "401"):
                ac.test_model(ac.probe_connection(self.base, dict(alias="fake")))

    def test_model_add(self):
        path = "owner/autocheck/models/add"
        config = dict(alias="test", model="fictitious", url=self.config["url"])
        file = self.base/ac.MODELS
        old = file.read_bytes()
        self.assertEqual(self.harness.json_request("POST", "/api/"+path, config)[0], 403)
        with patch.dict(os.environ, RB_REVIEW_TOKEN=""):
            for changes in (dict(key_env="HOME"), dict(use_token=True), dict(timeout=121),
                            dict(url="ftp://remote.invalid/chat"), dict(url="https://remote.invalid/"),
                            *[dict(url="http://"+host) for host in ("/chat", "bad..host/chat", "host:/chat",
                              "remote.invalid/chat#secret", "bad\\host/chat", "127.0.0.1:0/chat",
                              "127.0.0.1:99999/chat", "a@127.0.0.1/chat", "127.0.0.1/chat?q")]):
                self.post(path, dict(config, **changes), 400)
        self.assertEqual(old, file.read_bytes())
        for _ in range(2):
            self.assertEqual(self.post(path, config), dict(alias="test", available=True))
        self.post(path, dict(config, model="other"), 400)
        self.assertEqual(ac.models(self.base)["fake"], self.config)
        self.mode("required")
        rb.atomic(file, "{}")
        self.post(path, dict(config, alias="fake"), 400)
        self.mode("off")
        for corrupt in ('{"bad":{}}', 'broken'):
            rb.atomic(file, corrupt)
            self.post(path, config, 400)
            self.assertEqual(rb.read(file), corrupt)
        self.totals(0, 0)

    def test_review_merged_markdown(self):
        env = self.environment()
        self.send("asset", project=self.project, kind="代码", markdown="# 代码标题\n保密正文",
                  location="lab:/not-forwarded", version="v3")
        self.submit()
        inputs = [env, dict(role="代码", ref="A002")]
        self.send("run", occurred_at="未知", target="E001", markdown="# 其他运行", inputs=[env], rev=1)
        self.start = self.count()
        self.mode()
        self.send("run", occurred_at="未知", target="E001", markdown="# 启动", state="进行中", inputs=inputs, rev=2)
        req = dict(op="edit", target="E001/R2", changes=dict(markdown="# 修改"), request_id="edit-review", rev=3)
        self.answer = DENY
        self.submit("AUTOCHECK_REJECTED", req)
        self.submit("AUTOCHECK_REJECTED", req, changes=dict(markdown="# 另一内容"), skip_autocheck=True, override_reason='已限定抽样范围')
        self.totals(3, 1)
        self.submit("AUTOCHECK_REJECTED", req)
        receipt = self.submit(request=req, skip_autocheck=True, override_reason='已限定抽样范围')
        self.assertEqual(receipt, self.submit(request=req))
        self.mode("required")
        self.answer = ALLOW
        self.send("update", target="E001/R2", rev=4, markdown="# 更新")
        self.totals(5, 3)
        for call in self.calls:
            text = call["messages"][1]["content"]
            self.assertEqual(json.loads(text)["after"]["inputs"], inputs)
            self.assertIn("代码标题", text)
            for other in ("其他运行", "保密正文", "not-forwarded"):
                self.assertNotIn(other, text)

    @skipUnless(sys.platform == "win32", "Requires Windows DPAPI")
    def test_protected_api_key(self):
        path = "owner/autocheck/models/add"
        key = "fictitious-local-key"
        request = dict(alias="protected", model="reviewer", url=self.config["url"], api_key=key)
        receipt = self.post(path, request)
        self.assertEqual(receipt, dict(alias="protected", available=True))
        file = self.base / ac.MODELS
        original = file.read_bytes()
        self.assertEqual(self.post(path, request), receipt)
        self.post(path, dict(request, api_key="different"), 400)
        self.assertEqual(file.read_bytes(), original)
        config = ac.models(self.base)["protected"]
        encrypted = config["key_dpapi"]
        self.assertIsNone(ac.binding(dict(config, url=self.config["url"]+"2")))
        self.assertIsNone(ac.binding(dict(config, key_dpapi="corrupt")))
        self.assertIsNone(ac.binding(dict(config, key_env="RB_FAKE_TOKEN")))
        self.assertNotIn(key, rb.read(file))
        policy = dict(ac.policy_at(self.base), model="protected", mode="required")
        saved = self.post("owner/autocheck/save", policy)
        self.totals(0, 0)
        self.submit()
        result = self.stdio("submit", dict(self.req, markdown="# 第二次", request_id="second"))
        self.assertTrue(result["structuredContent"]["ok"])
        self.assertEqual(self.authorized, [True, True])
        self.totals(2, 2)
        visible = rb.dump([saved, result, self.post("owner/autocheck/read", {}),
                           self.harness.tool_ok("describe", {})[0], rb.read(self.base / rb.LOG),
                           rb.read(self.base / "index.html")])
        for private in (key, encrypted):
            self.assertNotIn(private, visible)

    def test_edit_env_and_plain_model(self):
        path = "owner/autocheck/models/"
        query = dict(alias="fake")
        for action in ("read", "update"):
            self.assertEqual(self.harness.json_request("POST", "/api/"+path+action, query)[0], 403)
        info = self.post(path+"read", query)
        self.assertEqual(set(info), {"alias","revision","auth","url","model","timeout","reasoning_effort"})
        self.assertEqual(info.pop("auth"), "env")
        self.assertNotIn("RB_FAKE_TOKEN", rb.dump(info))
        self.mode()
        self.answer = content_review
        self.submit("AUTOCHECK_REJECTED")
        for extra in (dict(api_key=" "), dict(api_key=None), dict(key_env="unsafe"), dict(key_dpapi="unsafe"),
                      dict(url=info["url"]+"2"),dict(confirm_reuse=1)):
            for action in ("update","test"):
                self.post(path+action, info | extra, 400)
        self.totals(1, 0)
        change = dict(info, api_key="", url=info["url"]+"2", confirm_reuse=True)
        self.post(path+"test", change)
        self.assertEqual(ac.models(self.base)["fake"], self.config)
        self.post(path+"update", change)
        self.assertEqual(ac.models(self.base)["fake"]["key_env"], "RB_FAKE_TOKEN")
        self.submit("AUTOCHECK_REJECTED", skip_autocheck=True, override_reason='已限定抽样范围')
        self.totals(3, 0)
        self.post(path+"add", dict(alias="plain", url=self.config["url"], model="local"))
        plain = self.post(path+"read", dict(alias="plain"))
        self.assertEqual(plain.pop("auth"), "none")
        self.post(path+"update", dict(plain, url=plain["url"]+"2"))
        self.assertIsNone(ac.binding(ac.models(self.base)["plain"])["key"])

    @skipUnless(sys.platform == "win32", "Requires Windows DPAPI")
    def test_edit_stored_credentials(self):
        path = "owner/autocheck/models/"
        old, new = "fictitious-local-key", "other-fictitious-token"
        query = dict(alias="fake")
        exposed = []
        def read():
            info = self.post(path+"read", query)
            exposed.append(dict(info))
            self.assertEqual(info.pop("auth"), "stored")
            return info
        def cipher():
            return ac.models(self.base)["fake"]["key_dpapi"]
        info = self.post(path+"read", query)
        info.pop("auth")
        exposed.append(self.post(path+"update", dict(info, api_key=old)))
        self.assertEqual(os.environ["RB_FAKE_TOKEN"], "fictitious-test-only")
        original = cipher()
        stale = read()
        exposed.append(self.post(path+"update", dict(stale, timeout=10, reasoning_effort="high", api_key="")))
        self.assertEqual(cipher(), original)
        self.post(path+"test", query)
        draft = dict(read(), model="changed")
        exposed.append(self.post(path+"update", draft))
        self.assertNotEqual(cipher(), original)
        self.post(path+"test", query)
        draft = read()
        changed = dict(draft, url=draft["url"]+"-new")
        for action in ("test","update"):
            exposed.append(self.post(path+action, changed, 400))
        self.totals(2, 0)
        changed["confirm_reuse"] = True
        exposed.append(self.post(path+"test", changed))
        self.assertEqual(read(), draft)
        exposed.append(self.post(path+"update", changed))
        self.post(path+"test", query)
        self.assertEqual(self.authorized, [True]*4)
        draft = dict(read(), api_key=new)
        self.post(path+"test", draft)
        self.post(path+"test", query)
        self.assertEqual(self.authorized[-2:], [False, True])
        before = (self.base/ac.MODELS).read_bytes()
        with patch.object(ac.local_key, "protect", side_effect=OSError(new)):
            exposed.append(self.post(path+"update", draft, 400))
        self.assertEqual((self.base/ac.MODELS).read_bytes(), before)
        with patch.object(ac.local_key, "reveal", side_effect=OSError(old)):
            exposed.append(self.post(path+"update", dict(draft, api_key="", model="again"), 400))
        exposed.append(self.post(path+"update", draft))
        for action in ("test","update"):
            exposed.append(self.post(path+action, draft, 409))
        self.assertEqual(ac.binding(ac.models(self.base)["fake"])["key"], new)
        self.mode("required")
        self.assertTrue(self.stdio("submit", self.req)["structuredContent"]["ok"])
        self.assertEqual(self.replacement_used, [False]*4+[True, False, True])
        self.totals(7, 1)
        exposed.extend([self.post("owner/autocheck/read", {}), rb.read(self.base / rb.LOG),
                        rb.read(self.base/"index.html"), self.harness.tool_ok("describe", {})[0]])
        for secret in (old, new, original, cipher(), "Authorization", "key_dpapi"):
            self.assertNotIn(secret, rb.dump(exposed))

    def test_api_key_failure_is_closed(self):
        path = "owner/autocheck/models/add"
        file = self.base / ac.MODELS
        original = file.read_bytes()
        req = dict(alias="secure", model="reviewer", url=self.config["url"], api_key="fake-only")
        for change in (dict(use_token=True), dict(api_key=True), dict(api_key="a\nb"),
                       dict(key_dpapi="injected")):
            self.post(path, dict(req, **change), 400)
        with patch.object(ac.local_key, "protect", side_effect=OSError("fake-only")):
            error = self.post(path, req, 400)
            self.assertNotIn("fake-only", rb.dump(error))
        self.assertEqual(original, file.read_bytes())
        self.totals(0, 0)
