import rb
from . import test_line_questions as fixtures
from src.research_box import report_files


class Groups(fixtures.ServiceFixture):
    tool = fixtures.LineQuestions.tool
    stdio = fixtures.LineQuestions.stdio
    post = fixtures.LineQuestions.post
    inbox = fixtures.LineQuestions.inbox

    def setUp(self):
        super().setUp()
        fixtures.LineQuestions.prepare_run(self)

    def test_protocol(self):
        info = self.stdio("describe")["plugins"]["chart"]
        self.assertEqual(info,self.tool("describe")["plugins"]["chart"])
        path = next(iter(info["files"]))
        source = self.source/path
        source.write_text(rb.dump(info["multiple"]),encoding="utf8")
        self.stdio("submit",op="report",target=self.run_id,title="训练",request_id="group",rev=3,
                   markdown=info["markdown"],files={path:str(source)})
        args=dict(id=self.run_id,rev=4,item=2,file=path)
        for call in (self.tool,self.stdio):
            self.assertTrue(call("show",**args,limit=1)["has_more"])
            self.assertEqual(call("show",**args,plot=0)["series"]["增强"]["points"][1],[100,1.8])
            self.assertEqual(call("show",**args,plot=1,offset=1,limit=1)["series"]["增强"]["points"],[[200,15.2]])
        a=dict(kind="chart",path=path)
        req=dict(self.req,rev=4,item=2)
        for n,extra in enumerate(({},dict(plot=0),dict(plot=1,index=1,series="增强"))):
            self.post(**dict(req,request_id="p"+str(n),anchor=dict(a,**extra)))
        self.assertIn("15.2",self.inbox()[0]["chart_value"])
        for extra in [dict(plot=True),dict(plot=-1),dict(plot=2),dict(series="增强",index=1),
                      dict(plot=1,index=1),dict(plot=0,column=0,index=1)]:
            self.post(status=400,**dict(req,anchor=dict(a,**extra)))
        for extra in (dict(plot=True),dict(plot=-1),dict(plot=2),dict(plot=1,raw=True),dict(plot=1,limit=1001)):
            self.assertTrue(self.harness.rpc("tools/call",dict(name="show",arguments=args|extra))["result"]["isError"])
        source.write_text(rb.dump(info["mixed"]),encoding="utf8")
        self.send("report",target=self.run_id,rev=4,item=2,files={path:str(source)})
        self.assertEqual(self.tool(**args,plot=1)["plot_type"],"line")
        self.assertEqual(self.tool(**dict(args,rev=5),plot=1)["plot_type"],"heatmap")

    def test_validation(self):
        group=report_files.PLUGINS["chart"]
        plots=[dict(type=k,**m.INFO["single"]) for k,m in report_files.PLUGINS.items() if hasattr(m,"validate")]
        def parse(**fields):
            return group.parse(rb.dump(fields).encode(),"test.chart.json")
        self.assertEqual(len(parse(plots=plots)["plots"]),7)
        for bad in [dict(plots=[]),dict(plots=plots,columns=True),dict(plots=plots,sharex=True),
                    dict(plots=plots,sharex=0),dict(plots=[dict(type="html")]),dict(plots=[{}]),
                    dict(plots=[dict(plots[0],option={})]),dict(plots=[plots[0],dict(plots[0],x="ms")],sharex=True)]:
            with self.assertRaisesRegex(ValueError,"test.chart.json"):
                parse(**bad)

    def test_html_mode(self):
        from unittest.mock import patch
        h=self.harness
        url="/api/owner/html-mode"
        headers={"Cookie":h.cookie,"Origin":f"http://127.0.0.1:{h.port}"}
        def call(req,status=200):
            code,_,result=h.json_request("POST",url,req,headers)
            self.assertEqual(code,status)
            return result
        path=self.storage/"html-charts.local.json"
        self.assertFalse(call({})["auto"])
        self.assertFalse(path.exists())
        self.assertEqual(h.json_request("POST",url,{"auto":True})[0],403)
        call({"auto":1},400)
        self.assertTrue(call({"auto":True})["auto"])
        with patch("src.research_box.reading.atomic",side_effect=OSError):
            call({"auto":False},409)
        self.assertTrue(call({})["auto"])
        path.write_bytes(b"broken")
        call({},409)
        call({"auto":True},409)
        self.assertEqual(path.read_bytes(),b"broken")

    def test_evidence(self):
        figs=self.old_root/"examples/charts/figs"
        import json
        plots=[]
        for file in sorted(figs.glob("*.json")):
            name=report_files.plugin_name(file.name)
            if name=="chart":
                continue
            data=json.loads(file.read_text(encoding="utf8"))
            plots.append(dict(type=name,**data))
        self.assertEqual(len(plots),7)
        path="evidence.chart.json"
        source=self.source/path
        source.write_bytes(rb.dump(dict(plots=plots)).encode())
        self.doc=self.source/"group.md"
        self.doc.write_bytes(b"![evidence](evidence.chart.json)")
        self.send("report",target=self.run_id,title="组合",location=str(self.doc),save=True,rev=3)
        for i,plot in enumerate(plots):
            coords=dict(index=0,column=0) if plot["type"]=="heatmap" else dict(index=0,series=next(iter(plot["series"])))
            anchor=dict(kind="chart",path=path,plot=i,**coords)
            self.post(**dict(self.req,request_id="plot-"+str(i),anchor=anchor,rev=4,item=2))
            self.assertIn("子图 "+str(i+1),self.inbox()[0]["chart_value"])
        self.assertEqual(len(self.inbox()),7)
        for bad in (b'{"plots":[],"plots":[]}',b'{"plots":[{"type":"line","series":{"a":[[0,NaN]]}}]}',
                    b'{"plots":[{"type":"chart"}]}'):
            source.write_bytes(bad)
            self.reject("INVALID_FIELD",op="edit",target="E001",rev=4,
                        changes=dict(markdown="# 组合\n\n![图](evidence.chart.json)",files={path:str(source)}))
