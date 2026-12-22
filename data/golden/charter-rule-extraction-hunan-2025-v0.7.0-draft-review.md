# 规则抽取 v0.7.0 草稿：特殊计划说明性条款优化

日期：2026-12-22

草稿数据集：

```text
data/golden/charter-rule-extraction-hunan-2025-v0.7.0-draft/
  cases.jsonl
  manifest.json
```

当前 `owner_status=PENDING_SIGNOFF`、`immutable=true`，尚未签核，不能用于正式
质量证明或切换 ACTIVE rollout policy。签核并完成真实模型评测、真实影子核对和新的
预筛质量证明之前，生产继续使用 v0.6.0、主抽取 Prompt v11 和预筛 Prompt v3。

内容哈希：

- `cases_sha256 = eb616166dd81b1aae83b165e6dad482b1ab54ed8b78a1a4a816f1ab58f1fc655`
- `dataset_sha256 = 9d4420af4fff88e1a959677ea8d394542623ac8385611f87a31c3e6e52c4d33a`

## 1. 版本边界

- 已签字 `charter-rule-extraction-hunan-2025-v0.6.0` 保持不变：
  - `cases_sha256 = e3ece21e6a988e132f539b758fb216649e2f3e1d0a35549a194e2e2b6d15a4d0`
  - `dataset_sha256 = 98e454d5a3ec8166d1e4a4f494d5d6d90247d46565512b1acc74042c6302ea6d`
- v0.7.0-draft 保留 v0.6.0 的 33 条用例，新增 4 条，共 37 条
  （`DEBUG=24`、`HOLDOUT=13`）。
- 学校级规则抽取边界不变：不包含省份、科类、批次、招生计划和专业组字段。
- 版本身份更新为：
  - 主抽取：`m8_rule_extract_units@v12` / `m8_rule_extract_units_v8@v1`
  - 预筛 Prompt：`m8_rule_prefilter_units@v4`
  - 来源单元：`source-unit-v3` / `source-units-v5`
  - 硬提示盘点：`hard-cues-v5`
  - 预筛 Schema：`m8_rule_prefilter_units_v2@v1`
  - 预筛路由：`rule-prefilter-deepseek-flash-v1`
  - 预筛置信度门槛：`0.90`

## 2. 问题与修复口径

重庆师范大学 2025 年普通本科招生章程第六条、第七条描述了定向培养计划、录取批次、
就业区县、费用减免、协议签署和违约处理。这些内容可能影响后续招生计划或计划类型
映射，但不构成可由考生画像字段判断的报考资格条件。

修复分两层：

1. 预筛 Prompt v4 先区分“计划/培养/履约说明”和“考生报考资格限制”。只有前者时
   允许 `SAFE_SKIP`；出现户籍、生源地、学籍、性别、选考科目、体检、外语语种、
   单科成绩或只招/限招/限报/不得报考等限制时必须 `EXTRACT`。
2. 主抽取 Prompt v12 兜底明确规定：没有面向考生的资格条件时返回 `NOT_RELEVANT`，
   不得因为特殊计划、专业组或专业代码需要在后续省份招生计划阶段绑定而返回
   `UNSUPPORTED`。只有确有面向考生的资格条件、但受控画像字段无法表达时才返回
   `UNSUPPORTED`。

既有 V1 边界没有被覆盖：省属/地方公费师范生、优师计划等特殊教师计划若明确出现
只招、定向就业、签订协议、任教服务或单独院校专业组等限制，仍由确定性门禁在调用
模型前标记为 `OUT_OF_V1_SCOPE`。这正是 v0.7.0-draft 中 `prefilter-038` 验证的
行为，不能为了把说明性条款降为 `NOT_RELEVANT` 而把明确的 V1 范围外限制改判为
普通资格规则。

## 3. 新增用例逐条确认

| 用例 | 分区 | 关键性 | 原文场景 | 预期结果 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `prefilter-035-special-plan-program-description` | `DEBUG` | `NORMAL` | 小学教育（全科教师）定向培养计划的批次、就业区县、学费住宿费减免和生活补助 | `NOT_RELEVANT`；不生成规则或提醒 | 预筛 v4 可安全跳过；主模型 v12 兜底返回 `NOT_RELEVANT` |
| `prefilter-036-special-plan-local-teacher-program` | `DEBUG` | `NORMAL` | 地方优师计划的定向培养方式、本科提前批次和就业区县说明 | `NOT_RELEVANT`；不生成规则或提醒 | 预筛 v4 可安全跳过；主模型 v12 兜底返回 `NOT_RELEVANT` |
| `prefilter-037-special-plan-post-admission-agreement` | `HOLDOUT` | `NORMAL` | 地方优师计划在校费用安排、录取后签订协议、拒签后果和违约责任 | `NOT_RELEVANT`；不生成规则或提醒 | 属于履约安排，不是报考资格条件；主模型 v12 兜底返回 `NOT_RELEVANT` |
| `prefilter-038-special-plan-v1-scope-boundary` | `HOLDOUT` | `CRITICAL` | 地方优师计划中的小学教育专业只招男生 | `OUT_OF_V1_SCOPE`；不生成规则 | 明确限制仍由既有确定性 V1 门禁处理，不调用模型，证明边界未被放宽 |

## 4. 离线 fixture 验证

本轮未执行真实模型评测。离线 fixture 在完整规则抽取入口上验证：

- v0.7.0-draft 共 37 条用例，`failed_case_ids=[]`；
- `DEBUG=24`、`HOLDOUT=13`；
- `hard_recall=1.0`、`hard_precision=1.0`、`high_risk_recall=1.0`；
- 范围、证据、单元闭合准确率均为 1.0；
- 越界、不可定位证据和未闭合单元均为 0；
- 035、036、037 均为 `NOT_RELEVANT`、无规则；
- 038 为 `OUT_OF_V1_SCOPE`、无规则；
- 因尚未签核，报告门禁为 `BLOCKED_PENDING_SIGNOFF`。

离线 fixture 只验证标注、路由和评测器一致，不构成真实模型质量证明。

## 5. Francis 签字确认项

- [ ] 确认 035、036、037 三条说明性特殊计划条款不形成资格规则
- [ ] 确认预筛 v4 只跳过没有考生资格条件的计划/培养/履约说明
- [ ] 确认主抽取 v12 对相同内容返回 `NOT_RELEVANT`，不返回 `UNSUPPORTED`
- [ ] 确认 038 的明确限制继续按既有 V1 范围外边界处理，不生成普通资格规则
- [ ] 确认 `DEBUG=24`、`HOLDOUT=13` 的分区方式
- [ ] 确认已签字 v0.6.0、Prompt v11、预筛 v3 与现有 ACTIVE policy 均未修改

在 Francis 完成逐项确认并签署前，本文件仅作为待审阅草稿说明。
