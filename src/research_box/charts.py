"""Data contracts for bundled charts. Only summaries enter the document ledger."""
import math

from .validation import decode_chart, ensure, number


def label(text):
    return isinstance(text, str) and text.strip() and text.isprintable()


class Chart:
    anchor_kind = "chart"

    def __init__(self, name, title, axes, spec, example):
        self.name = name
        self.axes = axes
        self.INFO = dict(title=title, extension=f".{name}.json", format=spec + " 可选 x、y 轴名。",
                         markdown=f"![{title}](figs/demo.{name}.json)", single=example)

    def parse(self, content, path):
        return self.validate(decode_chart(content, path), path)


    def validate(self, data, path):
        def valid(condition, message):
            ensure(condition, "INVALID_FIELD", f"{path} · {message}", field="files." + path)

        kind = self.name
        if kind == "heatmap":
            keys = {"rows", "columns", "values"}
        elif kind == "histogram":
            keys = {"edges", "series"}
        elif kind == "scatter":
            keys = {"series"}
        else:
            keys = {"categories", "series"}
        optional = {"x", "y", "metric"} if kind == "heatmap" else {"x", "y"}
        valid(isinstance(data, dict) and keys <= data.keys() <= keys | optional,
              "需要 " + "、".join(sorted(keys)) + "，可选 " + "、".join(sorted(optional)))
        for key, default in zip(("x", "y", "metric"), self.axes):
            text = data.setdefault(key, default)
            valid(label(text) and len(text) <= 64, f"{key} 需要 1–64 个可见字符")

        def labels(key):
            values = data[key]
            valid(isinstance(values, list) and values and all(map(label, values)), key + " 需要非空可见标签数组")
            valid(len(set(values)) == len(values), key + " 标签不能重复")
            return len(values)

        def size(values, count, where):
            valid(isinstance(values, list), where + " 需要数组")
            valid(len(values) == count, f"{where} 有 {len(values)} 项，需要 {count} 项")

        actual = False
        if kind == "heatmap":
            height, width = labels("rows"), labels("columns")
            size(data["values"], height, "矩阵行")
            for i, row in enumerate(data["values"], 1):
                size(row, width, f"第 {i} 行")
                for j, value in enumerate(row, 1):
                    valid(value is None or number(value), f"第 {i} 行第 {j} 列需要有限数或 null")
                    actual |= value is not None
            valid(actual, "矩阵至少需要一个观测值")
            return data

        if kind == "histogram":
            edges = data["edges"]
            valid(isinstance(edges, list) and len(edges) >= 2 and all(map(number, edges)),
                  "edges 至少需要两个有限数")
            width = edges[1] - edges[0]
            for i, (a, b) in enumerate(zip(edges, edges[1:]), 1):
                valid(b > a and number(b-a) and math.isclose(b-a, width, rel_tol=1e-9),
                      f"第 {i} 桶边界须递增且等宽，非等宽区间请改用 bar")
            count = len(edges) - 1
        elif kind != "scatter":
            count = labels("categories")

        series = data["series"]
        valid(isinstance(series, dict) and series, "需要非空 series")
        if kind == "pie":
            valid(len(series) == 1, "饼图只接受一个系列")
        for name, values in series.items():
            valid(label(name), "系列名需要可见文字")
            valid(isinstance(values, list) and values, name + " 需要非空数组")
            if kind != "scatter":
                size(values, count, name)
            for i, value in enumerate(values, 1):
                where = f"{name} 第 {i} 项"
                if kind == "scatter":
                    valid(isinstance(value, list) and len(value) in (2, 3) and number(value[0])
                          and number(value[1]) and (len(value) == 2 or label(value[2])),
                          where + " 需要 [x,y] 或 [x,y,点名]，坐标须为有限数")
                elif kind == "histogram":
                    valid(type(value) is int and value >= 0 and number(value), where + " 计数应为非负整数")
                elif kind == "pie":
                    valid(number(value) and value >= 0, where + " 需要非负有限数")
                elif value is None:
                    continue
                elif kind == "boxplot":
                    valid(isinstance(value, list) and len(value) == 5 and all(map(number, value))
                          and value == sorted(value), where + " 需要非递减的 [下须,Q1,中位数,Q3,上须] 或整项 null")
                else:
                    valid(number(value), where + " 需要有限数或 null")
                actual = True
        if kind == "pie":
            total = sum(map(float, next(iter(series.values()))))
            valid(math.isfinite(total) and total > 0, "饼图合计须有限且大于零")
        valid(actual, "至少需要一个观测值")
        return data

    def chart_value(self, data, anchor):
        kind = self.name
        coords = anchor.keys() & {"series", "index", "column"}
        if not coords:
            return None
        expected = {"index", "column"} if kind == "heatmap" else {"series", "index"}
        ensure(coords == expected, "INVALID_FIELD", "图表元素定位字段不完整")
        i = anchor["index"]
        if kind == "heatmap":
            j = anchor["column"]
            ensure(i < len(data["rows"]) and j < len(data["columns"]), "INVALID_FIELD", "行列越界")
            name = f"{data['y']} {data['rows'][i]} · {data['x']} {data['columns'][j]}"
            value = data["values"][i][j]
            metric = data["metric"]
        else:
            series = anchor["series"]
            items = data["series"].get(series, [])
            ensure(i < len(items), "INVALID_FIELD", "系列或下标无效")
            value = items[i]
            metric = data["y"]
            if kind == "scatter":
                label = value[2] if len(value) == 3 else f"#{i+1}"
                return f"{series} · {label} · {data['x']} {value[0]} · {metric} {value[1]}"
            if kind == "histogram":
                end = "]" if i == len(items)-1 else ")"
                name = f"{series} · {data['x']} [{data['edges'][i]}, {data['edges'][i+1]}{end}"
            else:
                name = f"{series} · {data['categories'][i]}"
        ensure(value is not None, "INVALID_FIELD", "缺失值请标注整图")
        if kind == "boxplot":
            return f"{name} · {metric} 中位数 {value[2]} · 五数 {value}"
        return f"{name} · {metric} {value}"


    def summary(self, data):
        result = dict(x=data["x"], y=data["y"])
        if self.name == "heatmap":
            return dict(result, metric=data["metric"], rows=len(data["rows"]), columns=len(data["columns"]))
        result["series_count"] = len(data["series"])
        if self.name == "scatter":
            result["points"] = sum(map(len, data["series"].values()))
        elif self.name == "histogram":
            result["bins"] = len(data["edges"]) - 1
        else:
            result["categories"] = len(data["categories"])
        return result

    def page(self, data, offset, limit):
        ensure(0 <= offset and 1 <= limit <= 1000, "INVALID_FIELD", "offset ≥ 0，limit 需为 1–1000")
        result = dict(x=data["x"], y=data["y"], offset=offset, limit=limit)
        end = offset + limit
        if self.name == "scatter":
            return dict(result, series={k: dict(points=v[offset:end], total=len(v), has_more=end < len(v))
                                        for k, v in data["series"].items()})
        if self.name == "heatmap":
            total = len(data["rows"])
            result.update(rows=data["rows"][offset:end], values=data["values"][offset:end],
                          columns=data["columns"], metric=data["metric"])
        else:
            result["series"] = {k: v[offset:end] for k, v in data["series"].items()}
            if self.name == "histogram":
                total = len(data["edges"]) - 1
                result["edges"] = data["edges"][offset:end+1] if offset < total else []
            else:
                total = len(data["categories"])
                result["categories"] = data["categories"][offset:end]
        return dict(result, total=total, has_more=end < total)


PLUGINS = {c.name: c for c in (
    Chart("pie", "饼图", ("类别", "值"), "少量互斥类别的整体构成。categories 唯一，series 单系列等长非负原值，合计有限且大于零。按类别分页。",
          {"categories": ["近讲","远场","车内"], "series": {"样本数": [45,30,25]}}),
    Chart("bar", "分组柱状图", ("类别", "值"), "categories 类别数组，series 各组等长，缺失用 null。按类别分页。",
          {"categories": ["近讲"], "series": {"基线": [6.2]}}),
    Chart("scatter", "散点图", ("X", "Y"), "series 各组为 [x,y] 或 [x,y,点名] 数组，可重复。各组独立按点分页。",
          {"series": {"模型": [[24, 91.2, "S2"]]}}),
    Chart("heatmap", "热力图", ("列", "行", "值"), "rows 行名、columns 列名、values 行列矩阵，可含 null，可选 metric。按行分页。",
          {"rows": ["语音"], "columns": ["静音"], "values": [[8]]}),
    Chart("histogram", "等宽直方图", ("区间", "计数"), "edges 递增等宽边界，series 各组为非负整数计数，长度比边界少一。按桶分页。",
          {"edges": [0, 2], "series": {"原始": [12]}}),
    Chart("boxplot", "箱线图", ("类别", "值"), "categories 类别数组，series 各组等长，每项非递减 [下须,Q1,中位数,Q3,上须] 或 null。按类别分页。",
          {"categories": ["基线"], "series": {"延迟": [[11, 15, 18, 22, 29]]}}),
)}
