# 规则抽取 v0.7.0 正式签核记录

日期：2026-12-22

已签核数据集：

```text
data/golden/charter-rule-extraction-hunan-2025-v0.7.0/
  cases.jsonl
  manifest.json
```

当前 `owner_status=SIGNED_OFF`、`immutable=true`，Francis 已于
2026-12-22T21:31:24+08:00 完成逐项确认并签署。签核后可以进入新配置 release 的
真实模型评测、影子核对和预筛质量证明流程；截至本次签核，尚未发布新配置 release、
尚未执行真实模型评测，也未切换 ACTIVE policy。

正式版本内容哈希：

- `cases_sha256 = eb616166dd81b1aae83b165e6dad482b1ab54ed8b78a1a4a816f1ab58f1fc655`
- `dataset_sha256 = 406c3ea4aaeb323b8500341621a016d9ea1c9933bf6bd3a8e7a922e9e93e6ae6`

原草稿版本继续保留且未修改：

```text
data/golden/charter-rule-extraction-hunan-2025-v0.7.0-draft/
  cases.jsonl
  manifest.json
```

- `owner_status=PENDING_SIGNOFF`
- `dataset_sha256 = 9d4420af4fff88e1a959677ea8d394542623ac8385611f87a31c3e6e52c4d33a`
- `cases_sha256` 与正式版本相同

## 1. 版本边界

- 已签字 `charter-rule-extraction-hunan-2025-v0.6.0` 保持不变：
  - `cases_sha256 = e3ece21e6a988e132f539b758fb216649e2f3e1d0a35549a194e2e2b6d15a4d0`
  - `dataset_sha256 = 98e454d5a3ec8166d1e4a4f494d5d6d90247d46565512b1acc74042c6302ea6d`
- v0.7.0 保留 v0.6.0 的 33 条用例并新增 4 条，共 37 条
  （`DEBUG=24`、`HOLDOUT=13`）。
- 学校级规则抽取边界不变：不包含省份、科类、批次、招生计划和专业组字段。
- 版本身份固定为：
  - 主抽取：`m8_rule_extract_units@v12` / `m8_rule_extract_units_v8@v1`
  - 预筛 Prompt：`m8_rule_prefilter_units@v4`
  - 来源单元：`source-unit-v3` / `source-units-v5`
  - 硬提示盘点：`hard-cues-v5`
  - 预筛 Schema：`m8_rule_prefilter_units_v2@v1`
  - 预筛路由：`rule-prefilter-deepseek-flash-v1`
  - 预筛置信度门槛：`0.90`

## 2. 修复口径

重庆师范大学 2025 年普通本科招生章程第六条、第七条中的定向培养、录取批次、就业
区县、费用减免和协议/违约安排，不构成可由考生画像判断的报考资格条件。

1. 预筛 Prompt v4 区分“计划/培养/履约说明”和“考生报考资格限制”。只有前者时
   允许 `SAFE_SKIP`；出现资格限制时必须 `EXTRACT`。
2. 主抽取 Prompt v12 对没有面向考生资格条件的内容返回 `NOT_RELEVANT`，不得因
   专业组/专业代码需在后续省份招生计划阶段绑定而返回 `UNSUPPORTED`。
3. 既有 V1 边界不变：特殊教师计划若明确出现只招、定向就业、签订协议、任教服务
   或单独院校专业组等限制，仍由确定性门禁判为 `OUT_OF_V1_SCOPE`。

## 3. 新增用例逐条确认

| 用例 | 分区 | 关键性 | 原文场景 | 预期结果 |
| --- | --- | --- | --- | --- |
| `prefilter-035-special-plan-program-description` | `DEBUG` | `NORMAL` | 小学教育定向培养计划的批次、就业区县、费用减免和补助 | `NOT_RELEVANT`；不生成规则或提醒 |
| `prefilter-036-special-plan-local-teacher-program` | `DEBUG` | `NORMAL` | 地方优师计划的培养方式、提前批次和就业区县 | `NOT_RELEVANT`；不生成规则或提醒 |
| `prefilter-037-special-plan-post-admission-agreement` | `HOLDOUT` | `NORMAL` | 地方优师计划录取后签约、拒签后果和违约责任 | `NOT_RELEVANT`；不生成规则或提醒 |
| `prefilter-038-special-plan-v1-scope-boundary` | `HOLDOUT` | `CRITICAL` | 地方优师计划中的小学教育专业只招男生 | `OUT_OF_V1_SCOPE`；不生成规则，验证既有 V1 边界 |

## 4. 离线 fixture 验证

本轮没有执行真实模型评测。离线 fixture 验证结果：

- 37/37 用例无失败，`failed_case_ids=[]`；
- `DEBUG=24`、`HOLDOUT=13`；
- `hard_recall=1.0`、`hard_precision=1.0`、`high_risk_recall=1.0`；
- 范围、证据、单元闭合准确率均为 1.0；
- 越界、不可定位证据和未闭合单元均为 0；
- 035、036、037 最终均为 `NOT_RELEVANT`、0 规则；
- 038 最终为 `OUT_OF_V1_SCOPE`、0 规则；
- fixture 门禁为 `PASS`，但 `authoritative_quality=false`。

fixture 只证明标注、契约和评测器一致，不构成真实模型质量证明。

## 5. Francis 签核确认项

- [x] 确认 035、036、037 三条说明性特殊计划条款不形成资格规则
- [x] 确认预筛 v4 只跳过没有考生资格条件的计划/培养/履约说明
- [x] 确认主抽取 v12 对相同内容返回 `NOT_RELEVANT`，不返回 `UNSUPPORTED`
- [x] 确认 038 的明确限制继续按既有 V1 范围外边界处理，不生成普通资格规则
- [x] 确认 `DEBUG=24`、`HOLDOUT=13` 的分区方式
- [x] 确认已签字 v0.6.0、Prompt v11、预筛 v3 与现有 ACTIVE policy 均未修改

以上项目已由 Francis 于 2026-12-22 确认签署。正式版本可进入新配置 release 的
真实 golden 评测与影子核对流程；在完成相应证明前，不得启用新 Prompt。
