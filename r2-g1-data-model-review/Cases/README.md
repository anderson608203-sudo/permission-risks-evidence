# 九条标注规则的实例

每条规则选一个具有足够定位信息的 MIT 原源码实例。选择优先取源码体积最小者，供核对规则。
实例不构成独立人工标注。实际弱票、绑定的原图节点和路径标识已按原对象摘出。
源码锚点的 start 和 length 以 UTF-8 字节计。 [原图事实投影](RuleExamples.json)

|规则|任务与投票|原样本|状态节点|所在标签分片|
|---|---|---|---|---|
|<code>authored_aggregate_and_holder_update</code>|F 1|[F071](Sources/F071.sol)|<code>s:128</code>|[弱票](../Data/WeakLabels/Labels-09.json)|
|<code>authored_paired_ledger_and_observation</code>|F 1|[F121](Sources/F121.sol)|<code>s:74</code>|[弱票](../Data/WeakLabels/Labels-16.json)|
|<code>authorization_or_control_non_quantity</code>|F 0|[F143](Sources/F143.sol)|<code>s:3</code>|[弱票](../Data/WeakLabels/Labels-19.json)|
|<code>consumable_delegation_without_value_effect</code>|F 0|[F121](Sources/F121.sol)|<code>s:80</code>|[弱票](../Data/WeakLabels/Labels-16.json)|
|<code>non_quantity_metadata_storage</code>|F 0|[F108](Sources/F108.sol)|<code>s:337</code>|[弱票](../Data/WeakLabels/Labels-15.json)|
|<code>caller_bound_predicate</code>|P 1|[F143](Sources/F143.sol)|<code>s:3</code>|[弱票](../Data/WeakLabels/Labels-19.json)|
|<code>eligibility_control_of_observed_asset_action</code>|P 1|[F126](Sources/F126.sol)|<code>s:209</code>|[弱票](../Data/WeakLabels/Labels-17.json)|
|<code>only_amount_capacity_guard_in_authored_ledger</code>|P 0|[F121](Sources/F121.sol)|<code>s:74</code>|[弱票](../Data/WeakLabels/Labels-16.json)|
|<code>structural_delegation_consumption</code>|P 1|[F121](Sources/F121.sol)|<code>s:80</code>|[弱票](../Data/WeakLabels/Labels-16.json)|

[F030 冻结测试源码](Sources/F030.sol) · [F030 复核](../Evidence/README.md)
