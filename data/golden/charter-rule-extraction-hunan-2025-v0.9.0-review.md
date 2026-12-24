# 规则抽取 v0.9.0 正式签核记录：完整条款上下文契约

日期：2026-12-24

已签核数据集：

```text
data/golden/charter-rule-extraction-hunan-2025-v0.9.0/
  cases.jsonl
  manifest.json
```

当前 `owner_status=SIGNED_OFF`、`immutable=true`。Francis 已于
2026-12-24T10:16:36+08:00 确认签署，并授权进入真实模型评测、回退演练、证据落库和
策略激活流程。

- `cases_sha256 = 75675e15c1e4615b0702c85a6d747c81adec48286acac453799f82bab4e63c94`
- `dataset_sha256 = b90f75e5520688e11ee939ae3a7e2c5af8b9624a3ea372f1fe5f5b7e628e4779`

原草稿保持不变：

```text
data/golden/charter-rule-extraction-hunan-2025-v0.9.0-draft/
  cases.jsonl
  manifest.json
```

- `owner_status=PENDING_SIGNOFF`
- `dataset_sha256 = 9b6d0ba48402fbf6db74f629befb107746b350fb715a0fd08fc7ba7abee69fdc`
- `cases_sha256` 与正式版本一致

## 1. 版本边界

- 正式版本继承已签核 v0.8.0 的 43 条用例及全部预期规则、范围、证据和关键性标注，
  `DEBUG=28`、`HOLDOUT=15` 不变。
- 固定契约：
  - 主抽取：`source-unit-v5 / m8_rule_extract_units@v14 /
    m8_rule_extract_units_v9@v1`
  - 来源单元：`source-units-v5`
  - 硬提示盘点：`hard-cues-v5`
  - 上下文上限：`clause_context_max_input_chars=12000`
  - 预筛：`m8_rule_prefilter_units@v5 / m8_rule_prefilter_units_v2@v2`
  - 预筛路由：`rule-prefilter-deepseek-flash-v1`
- `rule-019-color-discrimination-vs-color-blind` 统一使用 Schema v9，避免绕过 v0.9
  主抽取契约。
- 完整条款上下文的成员归并、三类章程覆盖、全锁定上下文重建和映射审计由已签核影子
  证明 `chre_shadow_da9476a94ce67d6334e51363` 负责验证。

## 2. 签核时离线验证

- golden loader 和 v0.9 真实评测契约校验通过；
- fixture 评测 43/43 通过，`gate_status=PASS`，`failed_case_ids=[]`；
- 硬召回、硬精确率、高风险召回、范围/证据/单元闭合准确率均为 1.0；
- 越界扩围、不可定位证据、未闭合单元均为 0；
- fixture 只证明标注、契约和评测器一致，不能替代真实模型证明。

## 3. Francis 签核确认项

- [x] 接受 v0.8.0 的 43 条预期结果作为 v0.9 的回归基准
- [x] 确认 `source-unit-v5 / Prompt v14 / Schema v9@v1` 版本契约
- [x] 确认预筛 `Prompt v5 / Schema v2` 和上下文上限 12000
- [x] 确认 `DEBUG=28`、`HOLDOUT=15` 分区与 manifest 双哈希
- [x] 授权执行真实评测、回退演练、证据落库，以及门禁全部通过后激活 v5

正式版本可以进入真实模型评测和后续启用流程；在对应不可变证据全部通过前，不得激活
`source-unit-v5`。
