# G1 数据与分折

逐成员表保留冻结 ID、原来源及源码 SHA、目标合约与编译器、来源克隆组、构图状态和实际用途。实际角色列区分梯度更新、验证选轮次、封存后弱标签测试、构图成功但无标签，以及失败或超限。 [汇总与计数](Audit.json) · [逐成员](Members.tsv) · [Train](Train.tsv) · [Validation](Validation.tsv) · [Test](Test.tsv) · [失败或超限](Failures.tsv)

[冻结候选及家族划分](CorpusPlan.json) · [构图回执](BuildResults.json) · [数据索引](DatasetIndex.json) · [实际逐图 State 标签](WeakLabels/README.md)

原语料来自固定 DISL 修订，经许可、原家族、源码 SHA、标准化合约和已知部署身份预筛。选样后用标准化 7-token 片段的近克隆重叠进行合组，分折在弱标签之前。已记录的来源、标准化指纹、克隆组和分折可以从网页交叉核查。对全部源码重算相似度需要原归档。 [上游版本和分片](DISLIdentity.json) · [DISL 固定修订](https://huggingface.co/datasets/ASSERT-KTH/DISL/tree/2d5770aab6b92920e21ff0ea6c870160243a7c25) · [家族分割代码](../Code/split_corpus.py)

P/F 标签为程序产生的弱监督。Unknown 包含弃权，出现相反票时也保留冲突状态；失败条目没有弱标签。成员清单中填有原始编译件留存数量。 [标注与标签示例](../Cases/README.md)
