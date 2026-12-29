"""A single file with ordered, independently validated plots."""
from .validation import decode_chart, ensure


class Group:
    anchor_kind = "chart"
    INFO = dict(
        title="组合图", extension=".chart.json", recommended=True,
        format="新图优先。plots 非空，每项 type 和可选 title 加对应插件原字段，参照 plugins[type].single。columns 为最多列数，默认最多两列。缺测按类型用 null，不补零。",
        sharex="默认 false。true 要求 x 名含单位且一致。line/scatter 按实测 x，bar/boxplot/heatmap 要类目同序，histogram 要 edges 相同，pie 独立。",
        markdown="![训练对照](figs/training.chart.json)", files={"figs/training.chart.json":"<本机绝对路径>"},
        read="省略 plot 分页看概览。plot 从零开始，报告另带 item。点评论按原 rev、path、plot、index 取原值。",
        show=dict(id="E001", rev=1, file="figs/training.chart.json", plot=1, offset=1, limit=1),
        single={'plots': [{'type': 'bar', 'categories': ['近讲', '远场'], 'y': 'WER (%)', 'series': {'基线': [6.2, 13.8]}}]},
        multiple={'columns': 2, 'sharex': True, 'plots': [{'type': 'line', 'title': '训练损失', 'x': 'step', 'y': 'Loss', 'series': {'基线': [[0, 3.2], [100, 2.1], [200, 1.5]], '增强': [[0, 3.1], [100, 1.8], [200, 1.2]]}}, {'type': 'line', 'title': '验证集词错率', 'x': 'step', 'y': 'WER (%)', 'series': {'基线': [[0, 26.0], [200, 17.5]], '增强': [[0, 25.5], [200, 15.2]]}}]},
        mixed={'columns': 2, 'plots': [{'type': 'pie', 'title': '样本构成', 'categories': ['近讲', '远场'], 'series': {'条数': [45, 30]}}, {'type': 'heatmap', 'title': '混淆矩阵', 'rows': ['近讲', '远场'], 'columns': ['近讲', '远场'], 'metric': '条数', 'values': [[41, 4], [5, 25]]}]},

    )

    def __init__(self, handlers):
        self.handlers = handlers
        self.INFO = dict(self.INFO, types=list(handlers))

    def parse(self, content, path):
        data = decode_chart(content, path)
        def valid(condition, message):
            ensure(condition, "INVALID_FIELD", f"{path} · {message}", field="files."+path)

        valid(isinstance(data, dict) and data.keys() <= {"plots","sharex","columns"}, "仅接受 plots、columns、sharex")
        plots = data.get("plots")
        valid(isinstance(plots,list) and plots, "plots 需要非空数组")
        columns = data.get("columns", min(2,len(plots)))
        share = data.get("sharex",False)
        valid(type(columns) is int and columns>0, "columns 需要正整数")
        valid(type(share) is bool, "sharex 需要布尔值")
        result = []
        for i, plot in enumerate(plots):
            key = f"plots[{i}]"
            valid(isinstance(plot,dict),key+" 需要对象")
            kind = plot.pop("type",None)
            valid(isinstance(kind,str) and kind in self.handlers,key+".type 需要标准图类型")
            handler = self.handlers[kind]
            if "title" in plot:
                title = plot.pop("title")
                valid(isinstance(title,str) and title.strip() and title.isprintable(), key+".title 需要可见文字")
            else:
                title = f"子图 {i+1} · "+handler.INFO["title"] if len(plots)>1 else ""
            values = handler.validate(plot,path+"."+key)
            if share and len(plots)>1:
                axis = (values["x"],values.get("categories",values.get("columns")),values.get("edges"))
                if not i:
                    first = axis
                valid(kind!="pie" and axis==first,key+" 横轴 x、类别顺序或桶边界不兼容，饼图无共享轴，可去掉 sharex")
            result.append(dict(plot=i,type=kind,title=title,data=values))
        return dict(columns=columns,sharex=share,plots=result)

    def summary(self,data):
        return dict(columns=data["columns"],sharex=data["sharex"],plot_count=len(data["plots"]),
                    types=list(dict.fromkeys(p["type"] for p in data["plots"])))

    def select(self,data,index):
        ensure(type(index) is int and 0<=index<len(data["plots"]),"INVALID_FIELD","plot 越界")
        p=data["plots"][index]
        return p,self.handlers[p["type"]]

    def page(self,data,offset,limit,plot=None):
        ensure(1<=limit<=1000,"INVALID_FIELD","limit 需为 1–1000")
        if plot is not None:
            p,handler=self.select(data,plot)
            return dict(plot=plot,plot_type=p["type"],plot_title=p["title"],
                        **handler.page(p["data"],offset,limit))
        plots=data["plots"]
        rows=[]
        for p in plots[offset:offset+limit]:
            d=p["data"]
            summary=self.handlers[p["type"]].summary(d)
            if "series" in summary:
                summary.update(series_count=len(summary.pop("series")),points=sum(map(len,d["series"].values())))
            rows.append(dict(plot=p["plot"],type=p["type"],title=p["title"],**summary))
        return dict(self.summary(data),plots=rows,total=len(plots),offset=offset,limit=limit,has_more=offset+limit<len(plots))

    def chart_value(self,data,anchor):
        p,handler=self.select(data,anchor.get("plot"))
        prefix = f"子图 {p['plot']+1} · "
        name = prefix + (p["title"].removeprefix(prefix) or handler.INFO["title"])[:150]
        if not anchor.keys() & {"index","series","column"}:
            return name
        ensure("index" in anchor,"INVALID_FIELD","缺少 index")
        return name+" · "+handler.chart_value(p["data"],anchor)
