"""Audio handoff with no external services or real recordings."""
import base64
import json
import shutil
import subprocess
import sys

import rb
from examples.audio.generate import generate
from . import test_line_questions as fixtures


def samples(case):
    generate(case.source/"audio")
    doc = (case.old_root/"examples/audio/report.md").read_text(encoding="utf8")
    files = {f"audio/{hz}.wav":str(case.source/f"audio/{hz}.wav") for hz in (440,660)}
    case.send("experiment",project=case.project,markdown=doc,files=files)
    case.doc.write_bytes(doc.encode())
    case.send("report",target="E002",rev=1,title="合成音",location=str(case.doc),save=True)
    case.send("attach",target="E002",rev=2,name="独立音",type="audio",location=files["audio/660.wav"],save=True)
    case.send("attach",target="E002",rev=3,name="仅位置",type="audio",location="远端 /sample.wav")
    return doc, files


class Audio(fixtures.ServiceFixture):
    def setUp(self):
        super().setUp()
        fixtures.LineQuestions.prepare_run(self)

    tool = fixtures.LineQuestions.tool
    post = fixtures.LineQuestions.post
    inbox = fixtures.LineQuestions.inbox

    def test_audio_handoff(self):
        info = self.tool("describe")["audio"]
        doc, files = samples(self)
        self.assertIn(info["markdown"],doc)
        self.copy_runtime()
        a,b = [(self.source/path).read_bytes() for path in files]
        self.harness.close()
        self.thread.join(timeout=3)
        shutil.rmtree(self.source)
        backup = self.storage.with_name("backup")
        self.storage.rename(backup)
        shutil.copytree(backup,self.storage)
        for http in (False,True):
            if http:
                self.start_server()
            def call(**args):
                if http:
                    return self.harness.rpc("tools/call",dict(name="show",arguments=args))["result"]
                msg = dict(jsonrpc="2.0",method="tools/call",id=1,params=dict(name="show",arguments=args))
                run = subprocess.run([sys.executable,"-B",str(self.root/"service.py"),"--stdio"],
                                     input=rb.dump(msg)+"\n",encoding="utf8",cwd=self.workspace,
                                     check=True,timeout=20,capture_output=True)
                return json.loads(run.stdout)["result"]
            for where, data in [(dict(file="audio/440.wav"),a),(dict(item=1,file="audio/660.wav"),b),(dict(item=2),b)]:
                where.update(id="E002",rev=4)
                result = call(**where)
                text, block = result["content"]
                self.assertEqual((block["type"],block["mimeType"]),("audio","audio/wav"))
                self.assertEqual(base64.b64decode(block["data"]),data)
                self.assertEqual(json.loads(text["text"]),result["structuredContent"])
                self.assertNotIn(block["data"],text["text"])
                raw = bytearray()
                while True:
                    page = call(**where,raw=True,offset=len(raw))["structuredContent"]
                    raw.extend(base64.b64decode(page["base64"]))
                    self.assertEqual(len(raw),page["next_offset"])
                    if not page["has_more"]:
                        break
                self.assertEqual(raw,data)
        for bad in [dict(item=3,raw=True),dict(item=2,file="audio/440.wav"),dict(image="audio/440.wav"),
                    dict(file="audio/440.wav",limit=1),dict(file="audio/440.wav",offset=0),
                    dict(file="audio/440.wav",project="错误")]:
            self.assertTrue(self.harness.tool_call("show",dict(id="E002",rev=4,**bad))[1])

    def test_revisions(self):
        doc, files = samples(self)
        self.send("asset",project=self.project,kind="环境",markdown=doc,files=files)
        self.assertEqual(self.tool(id="A002")["files"][0]["mime"],"audio/wav")
        self.send("edit",target=self.run_id,rev=3,changes=dict(markdown=doc,files=files))
        req = dict(op="report",request_id="sound",target=self.run_id,rev=4,title="试听",markdown=doc,files=files)
        receipt = self.tool("submit",**req)
        key = "audio/440.wav"
        anchor = dict(kind="audio",path=key)
        args = dict(self.req,item=2,rev=5,anchor=anchor)
        self.post(status=400,**dict(args,anchor=dict(anchor,index=1)))
        self.post(status=404,**dict(args,anchor=dict(anchor,kind="image")))
        self.post(**args)
        self.tool("reply",project=self.project,id=self.inbox()[0]["id"],request_id="reply",text="已核对")
        self.send("report",target=self.run_id,rev=5,item=2,markdown=doc+"说明")
        self.assertFalse(self.inbox()[0]["replaced"])
        self.send("report",target=self.run_id,rev=6,item=2,files={key:files["audio/660.wav"]})
        self.assertTrue(self.inbox()[0]["replaced"])
        self.send("edit",target=self.run_id,rev=7,changes=dict(parent="E002",parent_rev=4))
        new = "E002/R1"
        self.send("delete",target=new,rev=5)
        self.send("restore",target=new,rev=6)
        shutil.rmtree(self.source)
        self.assertEqual(receipt,self.tool("submit",**req))
        def chunk(target,rev,item=None):
            extra = dict(item=item) if item else {}
            return self.tool(id=target,rev=rev,file=key,raw=True,**extra)["base64"]
        self.assertEqual(chunk(self.run_id,5,2),chunk(new,7))
        self.assertNotEqual(chunk(self.run_id,5,2),chunk(new,7,2))
        self.assertEqual(self.inbox(target=new)[0]["current_target"],new)

    def test_invalid_and_old(self):
        from unittest.mock import patch
        generate(self.source/"audio")
        path = self.source/"audio/440.wav"
        data = path.read_bytes()
        req = dict(op="report",title="测试",target=self.run_id,rev=3)
        for invalid in (b"",b"RIFF",b"not audio",data[:-10],b"x"*(16*1024*1024+1)):
            path.write_bytes(invalid)
            self.reject("INVALID_FIELD",**req,markdown="![例](x.wav)",files={"x.wav":str(path)})
        path.write_bytes(data)
        self.reject("INVALID_FIELD",**req,markdown="![例](x.wav)",files={"x.wav":"https://example.invalid/x.wav"})
        self.reject("FORBIDDEN",**req,markdown="![例](x.wav)",files={"x.wav":str(self.storage/rb.LOG)})
        for name in ("x.mp3","x.ogg","x.opus","x.flac","../x.wav"):
            self.reject("INVALID_FIELD",**req,markdown=f"![例]({name})",files={name:str(path)})
        attach = dict(target=self.run_id,name="旧录音",type="other",location=str(path))
        self.send("attach",rev=3,**attach)
        with patch("src.research_box.report_files.audio.identify",return_value=None):
            self.send("attach",rev=4,save=True,**attach)
        path.write_bytes(b"fake")
        self.assertEqual(self.tool(id=self.run_id)["attachments"][-1]["file"]["mime"],"audio/wav")
        self.assertEqual(self.tool(id=self.run_id,rev=5,item=2)["mime"],"audio/wav")
        fake = self.source/"wrong.wav"
        fake.write_bytes(b"fake")
        saved = self.send("attach",rev=5,target=self.run_id,name="不支持",type="audio",location=str(fake),save=True)
        self.assertIn("仅可下载",saved["warning"])
        self.assertTrue(self.harness.tool_call("show",dict(id=self.run_id,item=1,rev=6,file=fixtures.PATH,raw=True))[1])
