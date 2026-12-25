# 规则抽取 v0.9.0 草稿：完整条款上下文契约

日期：2026-12-24

草稿数据集：

```text
data/golden/charter-rule-extraction-hunan-2025-v0.9.0-draft/
  cases.jsonl
  manifest.json
```

当前 `owner_status=PENDING_SIGNOFF`、`immutable=true`，尚未签核，不得用于真实模型
评测证明、上下文预筛证明或切换 ACTIVE policy。

- `cases_sha256 = 75675e15c1e4615b0702c85a6d747c81adec48286acac453799f82bab4e63c94`
- `dataset_sha256 = 9b6d0ba48402fbf6db74f629befb107746b350fb715a0fd08fc7ba7abee69fdc`

## 1. 版本边界

- 已签核 `charter-rule-extraction-hunan-2025-v0.8.0` 保持不变：
  `cases_sha256=b4754b1fae5cf5a72b1c96921edc0ed2093c8dd6583c69d411b154c79c9c666b`，
  `dataset_sha256=12eedd5f8184dc2623ed1f62a7aca0d178a79cb5858ef141ff2e42c3b6984134`。
- v0.9.0-draft 复制 v0.8.0 的 43 条用例及全部预期规则、范围、证据和关键性标注，
  仅切换版本字段；`DEBUG=28`、`HOLDOUT=15` 的分区保持不变。
- 固定契约：
  - 主抽取：`source-unit-v5 / m8_rule_extract_units@v14 /
    m8_rule_extract_units_v9@v1`
  - 来源单元：`source-units-v5`
  - 硬提示盘点：`hard-cues-v5`
  - 上下文上限：`clause_context_max_input_chars=12000`
  - 预筛：`m8_rule_prefilter_units@v5 / m8_rule_prefilter_units_v2@v2`
  - 预筛路由：`rule-prefilter-deepseek-flash-v1`
- `rule-019-color-discrimination-vs-color-blind` 原先显式固定旧
  `m8_rule_extract_units_v4`；本草稿统一为 `m8_rule_extract_units_v9`，避免真实评测中
  该用例绕过 v0.9 主抽取契约。

## 2. 预期行为保持

v0.9 聚焦完整条款上下文的输入组织、模型调用和证据映射，不修改 v0.8 已签核的学校级
规则语义。因此草稿不增加新的规则标注，仍用同一组 43 条用例验证：

- 硬规则、资格提醒、录取后提醒和 V1 范围外内容的处置；
- 专业范围、原文证据、例外、跨单元条件、表格及格式异常；
- 预筛安全跳过与保守送主模型的零漏判边界；
- 完整条款上下文启用后，既有语义结果不得回归。

完整条款上下文的成员归并、三类章程覆盖、全锁定上下文重建、成员顺序与映射审计由
已签核的三校真实影子证明 `chre_shadow_da9476a94ce67d6334e51363` 负责验证。

## 3. 离线验证

本次只执行无模型费用的草稿校验：

- golden loader 加载成功：43 条，`cases_sha256` 与 `dataset_sha256` 一致；
- fixture 评测：43/43 通过，`failed_case_ids=[]`；
- `DEBUG=28`、`HOLDOUT=15`；
- 硬召回、硬精确率、高风险召回、范围/证据/单元闭合准确率均为 1.0；
- 越界扩围、不可定位证据、未闭合单元均为 0；
- 未签核门禁正确返回 `BLOCKED_PENDING_SIGNOFF`；
- 在临时副本上将状态改为 `SIGNED_OFF` 后，v0.9 真实评测契约校验通过；
- 正式草稿保持 `PENDING_SIGNOFF`，未写入任何评测或影子证明。

## 4. Francis 签核确认项

- [ ] 接受以 v0.8.0 的 43 条预期结果作为 v0.9 的回归基准
- [ ] 确认 `source-unit-v5 / Prompt v14 / Schema v9@v1` 版本契约
- [ ] 确认预筛 `Prompt v5 / Schema v2` 和上下文上限 12000
- [ ] 确认 `DEBUG=28`、`HOLDOUT=15` 分区与 manifest 双哈希
- [ ] 授权另行生成正式签核副本，并依次执行真实评测、回退演练、证据落库和 v5 激活

在以上项目获得 Francis 明确确认前，不允许把本草稿改为 `SIGNED_OFF`，也不允许执行
真实模型评测或启用 `source-unit-v5`。
