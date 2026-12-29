# 模型表现与稳定性对照

以下均为虚构数据。基线与增强组使用同一评测脚本。近讲 WER 从 6.2% 降到 5.9%，增强组远场缺测。S2 和 S3 的实测坐标重合。

![近讲和远场 WER，越低越好](figs/ablation.bar.json)

![速度与精度](figs/speed.scatter.json)

![识别混淆矩阵](figs/errors.heatmap.json)

![样本时长分布](figs/duration.histogram.json)

![延迟波动](figs/stability.boxplot.json)

热力图按真实类别分行，未经归一化。等宽桶按左闭右开计数，末桶包含右端点。箱线图每组取 20 次运行的延迟，须为第 5 和第 95 百分位。

![训练趋势](figs/loss.line.json)

## 验证集样本构成

100 个虚构样本按场景互斥划分，近讲占 45%。

![验证集样本构成](figs/composition.pie.json)

## 自定义雷达图

虚构场景准确率为近讲 92%、远场 74%、车内 81%。仅运行可信来源的图表。

![识别准确率对比](figs/radar.html)
