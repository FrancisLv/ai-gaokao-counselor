# 规则抽取 v0.10.1 正式签核记录：条件继承与专业范围继承分离

日期：2026-12-24

已签核数据集：

```text
data/golden/charter-rule-extraction-hunan-2025-v0.10.1/
  cases.jsonl
  manifest.json
```

当前 `owner_status=SIGNED_OFF`、`immutable=true`。Francis 已于
2026-12-24T15:26:56+08:00 确认签署，并授权继续执行 v0.10.1 真实评测和 v6 启用门禁。

- `cases_sha256 = 289fa3e106526d44129c6027d44cd839fc1182d01d1867042f7d80ffd10bc576`
- `dataset_sha256 = c8dcedd5f7205636d803b07298a8ad25135d843dea4abb24b0dc6c7303ce2b57`
- 共 52 条用例：`DEBUG=33`、`HOLDOUT=19`
- 真实模型评测适用 51 条：`DEBUG=32`、`HOLDOUT=19`

原草稿保持不变：

```text
data/golden/charter-rule-extraction-hunan-2025-v0.10.1-draft/
  cases.jsonl
  manifest.json
```

- `owner_status=PENDING_SIGNOFF`
- `dataset_sha256 = 00ab1d1bfe6c6093373de2645cb1096da345b0c6e27958e70e70a8822bf87e2e`
- `cases_sha256` 与正式版本一致

## 为什么需要 v0.10.1

v0.10.0 真实评测暴露了 `context-052-inheritance-conflict` 的标注问题：

- 该用例期望模型把“翻译专业”错误标为继承项，再用 `SCOPE_RELATION_CONFLICT`
  验证失败关闭；
- 真实模型不会稳定产生这份脚本化错误，因此真实模型评测不能用它作为固定预期；
- 同时，真实模型在“商务英语专业继续执行上述第 1 条要求”上会把“英语专业”
  写入 `INHERITED` 专业范围，暴露出系统没有区分“继承要求”与“继承专业范围”。

v0.10.0 已签署且不可变，因此创建独立的 v0.10.1，不修改历史版本。

## v0.10.1 调整

1. `context-052-inheritance-conflict` 保留为 fixture-only 契约用例：
   - 原文明确写成“继续执行上述第 1 条所列专业要求”；
   - `evaluation_modes=["FIXTURE"]`；
   - 继续验证错误范围关系生成 `SCOPE_RELATION_CONFLICT`。
2. 新增 `context-053-condition-reference` 真实模型用例：
   - 原文为“商务英语专业继续执行上述第 1 条要求”；
   - 正确语义是商务英语继承英语语种要求，但不继承“英语专业”范围；
   - 预期为英语、商务英语、翻译三条有效规则。
3. 评测器新增 `evaluation_modes`：
   - fixture 评测执行全部 52 条；
   - 真实模型评测显式排除 fixture-only 用例，并在报告中记录
     `excluded_case_ids`、`evaluated_case_count` 和 `evaluation_mode`。
4. v6 上下文继承区分两类引用：
   - “要求／条件／规定／规则”只表示条件继承，不把目标规则的专业范围并入当前规则；
   - “所列专业／列出专业”以及颜色范围引用才允许继承目标规则的专业范围；
   - 模型误写的条件继承范围项会被移除并记录
     `INHERITED_SCOPE_CONDITION_REFERENCE_DROPPED`，不直接丢弃整条规则。

## 离线验证

- fixture 评测 52/52 通过，`failed_case_ids=[]`，形成 68 个 v3 上下文；
- 真实模式筛选后 51/51 通过，`context-052-inheritance-conflict` 被明确排除，
  `partition_case_counts={"DEBUG": 32, "HOLDOUT": 19}`；
- 硬召回、硬精确率、高风险召回、范围、证据、单元闭合均为 1.0；
- 越界扩围、不可定位证据、未闭合单元均为 0。

## Francis 签核确认项

- [x] 确认将关系冲突保留为 fixture-only 契约用例，不计入真实模型质量指标
- [x] 确认新增 `context-053-condition-reference`，真实语义只继承要求、不继承专业范围
- [x] 确认 `v0.10.1-draft` 双哈希、52 条用例及 `DEBUG=33 / HOLDOUT=19` 分区
- [x] 授权生成正式 `v0.10.1` 并重跑真实评测

正式版本已生成并签核，可以继续 Ticket #133 的 v0.10.1 真实评测和后续启用门禁。
