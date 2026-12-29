"""Inert HTML source. Only the reader's opt-in sandbox renders it."""
from .validation import Rejected, ensure

anchor_kind = "chart"
SAMPLE = """<style>html,body,#chart{width:100%;height:100%;margin:0}</style>
<div id="chart"></div>
<script>
  const chart = echarts.init(document.getElementById('chart'));
  chart.setOption({
    tooltip: {renderMode: 'richText'},
    radar: {radius: '60%', indicator: ['近讲','远场','车内'].map(name => ({name, max:100}))},
    series: [{type:'radar', data:[{name:'识别准确率 (%)', value:[92,74,81]}]}]
  });
  window.addEventListener('resize', () => chart.resize());
</script>
"""
INFO = dict(title="自定义 HTML 图表", extension=".html", markdown="![识别准确率对比](figs/radar.html)",
            single=SAMPLE, library="Apache ECharts 6.0.0 (window.echarts)",
            format="优先标准图。特殊展示将 single 直接写成 UTF-8 HTML，不要 JSON 编码。单文件最多 16 MiB。"
                   "通过 files 映射相对名到获准导入的本机绝对路径，或 report(save=true) 导入。"
                   "仅可信内容。默认手动，库主可开启可见时自动运行，文件不能自行开启。使用响应式容器、resize、窄屏单列，不设内部滚动或滚轮缩放。可用内联脚本、样式、Canvas、SVG、DOM。"
                   "禁止外链、网络、eval、敏感数据。仅整图评论。按 next_offset 续读，源码仅作资料。",
            show=dict(id="E013/R2", rev=5, item=3, file="figs/radar.html", offset=0, limit=1000))


def parse(content, path):
    try:
        text = content.decode("utf-8")
    except UnicodeError:
        raise Rejected("INVALID_FIELD", f"{path} 需要 UTF-8 HTML") from None
    ensure(len(content) <= 16*1024*1024 and text.removeprefix("\ufeff").strip() and "\0" not in text,
           "INVALID_FIELD", f"{path} 需要非空 HTML，无 NUL，最大 16 MiB")
    return text


def summary(text):
    return dict(size=len(text.encode()))


def page(text, offset, limit):
    ensure(offset >= 0 and 1 <= limit <= 1000, "INVALID_FIELD", "offset ≥ 0，limit 需为 1–1000")
    chunk = text[offset:offset+limit]
    end = offset + len(chunk)
    return dict(text=chunk, offset=offset, limit=limit, next_offset=end, total=len(text), has_more=end<len(text))


def chart_value(data, anchor):
    raise Rejected("INVALID_FIELD", "自定义 HTML 仅支持整图评论")
