# Permission Risks R2 · G1 训练数据与模型身份

G1 的本地核查已完成，等待科研决策 Chat 独立审阅。144 份候选中有 121 份完成编译构图，23 份失败或超限有记录。本机已封存 P/F 权重，工程诊断和正式检测另行过关。

## 阅读顺序

1. [WorkReview.md](WorkReview.md) · [Changes.md](Changes.md)
2. [数据、分折和全部弱标签](Data/README.md) · [144 份逐成员清单](Data/Members.tsv) · [23 份失败和超限](Data/Failures.tsv)
3. [九条规则的实例](Cases/README.md) · [实际训练和标注源码](Code/README.md) · [训练回执和弱标签预测](Model/README.md)
4. [冻结、重放及 F030 差异](Evidence/README.md) · [48 份检测预留的摘要](Evidence/ReserveSummary.json) · [网页文件清单](Manifest.json)

## 能核对到哪一步

网页包含 121 张图的完整弱标签对象、144 份候选的冻结分折、九条标注规则的对应源码和图事实、实际训练代码及回执。可按数据清单复算样本、标签、用途以及已记录的弱标签测试结果。网页仅给出权重、编译原件和预留集的摘要，重放完整构图、独立校验权重字节或复算盲测逐份交集时需要本地原件。

将此目录下载到本地后，运行下列命令可核对网页文件摘要、数据分母、分折和两头弱标签计数。脚本只需 Python 标准库。

```text
python -B verify_web.py
```

正式检测结果仍待 G2、G3。G1 的弱标签一致率适用于本次有限的有标签状态。 [审阅问题和适用范围](WorkReview.md)
