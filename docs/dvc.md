# 留待以后学习的 DVC 流水线

适合已经稳定、重复执行的处理过程。Research Box 记录某次实际做了什么，DVC 描述满足哪些依赖时可以重新构建结果。即使中途换了机器，依赖的文件仍需在执行环境中真实可用。

## 从两步开始理解

下面是概念示例。假设业务仓里已有两个脚本，可以在该仓库的 `dvc.yaml` 声明它们的输入输出。无需在脚本里添加指标 SDK。

```yaml
stages:
  clean:
    cmd: python clean.py raw.jsonl clean.jsonl
    deps: [clean.py, raw.jsonl]
    outs: [clean.jsonl]
  split:
    cmd: python split.py clean.jsonl splits
    deps: [split.py, clean.jsonl]
    outs: [splits]
```

两步通过 `clean.jsonl` 连起来。改了 `split.py`，清洗输入未变时通常只需重新划分。改了清洗脚本，若清洗结果也变了，下游会受影响。隐含依赖若没声明，DVC 无法凭空知道。

1. 看[官方阶段定义](https://doc.dvc.org/user-guide/pipelines/defining-pipelines)，先熟悉 `cmd`、`deps`、`outs`。
2. 用 [dvc dag](https://doc.dvc.org/command-reference/dag) 理解依赖图。看 [dvc.yaml 与 dvc.lock](https://doc.dvc.org/user-guide/project-structure/dvcyaml-files) 区分流程定义和锁定的状态。
3. 在自己的本地可丢弃样本上先读 [dvc repro --dry](https://doc.dvc.org/command-reference/repro) 给出的计划。实际重跑默认可能先移除阶段原输出，初学时不要拿唯一副本做试验。
4. 阅读[外部依赖与输出](https://doc.dvc.org/user-guide/pipelines/external-dependencies-and-outputs)。DVC 3 对外部输出能跟踪变化，但不将它们存入普通版本缓存。登记一条服务器路径不能代替保留文件。涉及远端的操作仍需当次授权。

接入时只在对应 R 中写业务仓编号、提交、阶段、输入和实际产物位置。流水线里已经描述的细节无需再抄一遍。如果只需要记一次人工操作，直接写 R 就够了。
