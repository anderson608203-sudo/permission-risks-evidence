# G1 回执与核验范围

- 原归档、模型和方法来源摘要。 [ArchiveIdentity.json](ArchiveIdentity.json) · [TrainingSourceIdentity.json](TrainingSourceIdentity.json)
- 基于原字节复核 144 份候选的克隆分组、15 份旧工程来源和 48 份预留来源的现有排重边界。 [固定划分复核](LineageReplay.txt) · [预留冻结摘要](ReserveSummary.json)
- 121 张冻结图在原序列化上重算标签全部一致，固定种子 314159 从编译件重建也全部一致。同权重测试输出在 43 个 State 上最大绝对差约 7.45×10⁻⁹。 [冻结图重算](FrozenLabelReplay.json) · [固定种子重放](RebuildSeed314159.json)
- 首次重放的 JSON 输入顺序与训练流水线不同，调整后仍发现 F030 的哈希种子敏感性。固定编译材料、两次路径数量和明确的归一化遍历上限均有回执。 [首次重放](RebuildAttempt1.json) · [第二次重放](RebuildAttempt2.json) · [F030 种子 314159](F030-Seed314159.json) · [F030 种子 3](F030-Seed3.json)
- 四份已经执行的 R1 接线诊断及 G1、G2、G3 状态。 [接线原回执摘要](DevelopmentWiring.json) · [关口状态](GateStatus.json)

上述回执由本地工程过程保存。网页校验器直接核对网页的证据对象和一致性。进行需要完整原件的独立验证时，可按发现的具体差异索取对应输入与权重。
