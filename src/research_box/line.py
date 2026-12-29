"""Line chart data, with a small catalogue summary and opt-in point reads."""
import math

from .validation import decode_chart, ensure, number

anchor_kind = "line"
INFO = {
    "title": "折线图", "extension": ".line.json",
    "format": "series 为名称到 [横坐标, 数值或 null] 数组的映射，每组横坐标严格递增。可选 x、y 轴名，smooth 为 0–0.99 的显示系数。只提交原始数据。",
    "markdown": "![验证集 Loss](figs/valid.line.json)",
    "single": {"series": {"基线": [[0, 2.4], [500, 1.25]]}},
    "multiple": {"x": "step", "y": "Loss", "smooth": 0.6, "series": {"基线": [[0, 2.4], [500, 1.25]], "增强": [[0, 2.38], [400, 1.32]]}},
    "files": {"figs/valid.line.json": "<本机绝对路径>"},
    "show": {"id": "E001/R1", "rev": 2, "file": "figs/valid.line.json", "offset": 0, "limit": 200},
}


def parse(content, path):
    return validate(decode_chart(content, path), path)


def validate(data, path):
    def valid(condition, message):
        ensure(condition, "INVALID_FIELD", f"{path} · {message}", field="files." + path)

    valid(isinstance(data, dict) and not data.keys() - {"x", "y", "smooth", "series"}, "只接受 x、y、smooth、series")
    axis = data.get("x", "step")
    metric = data.get("y", "值")
    for label in (axis, metric):
        valid(isinstance(label, str) and label.strip() and label.isprintable() and len(label) <= 64,
              "轴名需要 1–64 个可见字符")
    smooth = data.get("smooth", 0)
    valid(number(smooth) and 0 <= smooth <= 0.99, "smooth 应为 0–0.99")
    series = data.get("series")
    valid(isinstance(series, dict) and series, "需要非空 series")
    for name, points in series.items():
        valid(name.strip() and name.isprintable() and isinstance(points, list), "曲线需要非空名称和点数组")
        previous = -math.inf
        actual = False
        for i, point in enumerate(points, 1):
            label = f"{name} 第 {i} 个点"
            valid(isinstance(point, list) and len(point) == 2, label + " 需要 [横坐标, 数值]")
            x, y = point
            valid(number(x) and (x >= 0 or axis not in ("step", "epoch")), label + " 横坐标应为有限数，步数和轮次非负")
            valid(x > previous, f"{label} 的 {axis}={x} 与前一点重复或倒退")
            valid(y is None or number(y), label + " 数值应为有限数或 null")
            actual |= y is not None
            previous = x
        valid(actual, name + " 至少需要一个实测点")
    return dict(x=axis, y=metric, smooth=smooth, series=series)


def summary(data):
    return dict(x=data["x"], y=data["y"], smooth=data["smooth"], series=[
        dict(name=name, count=sum(y is not None for _, y in points),
             last=next(p for p in reversed(points) if p[1] is not None))
        for name, points in data["series"].items()
    ])


def page(data, offset, limit):
    ensure(0 <= offset and 1 <= limit <= 1000, "INVALID_FIELD", "offset ≥ 0，limit 需为 1–1000")
    return dict(x=data["x"], y=data["y"], smooth=data["smooth"], offset=offset, limit=limit, series={
        name: dict(points=points[offset:offset+limit], total=len(points), has_more=offset+limit < len(points))
        for name, points in data["series"].items()
    })


def chart_value(data, anchor):
    if "index" in anchor:
        name, index = anchor.get("series"), anchor["index"]
        points = data["series"].get(name, [])
        ensure("column" not in anchor and index < len(points) and points[index][1] is not None,
               "INVALID_FIELD", "该曲线没有此实测点")
        x, value = points[index]
        return f"{name} · {data['x']} {x} · {data['y']} {value}"
    ensure(anchor.get("axis") == data["x"] and anchor.get("metric", data["y"]) == data["y"]
           and "value" in anchor and
           [anchor.get("x"), anchor["value"]] in data["series"].get(anchor.get("series"), []),
           "INVALID_FIELD", "该曲线没有此实测点")
