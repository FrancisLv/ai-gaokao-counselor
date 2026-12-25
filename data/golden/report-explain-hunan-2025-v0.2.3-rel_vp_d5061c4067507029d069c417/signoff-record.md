# 报告解释评测集 v0.2.3（目标 release 绑定）签核记录

| 项目 | 记录 |
| --- | --- |
| 绑定版本 | `report-explain-hunan-2025-v0.2.3-rel_vp_d5061c4067507029d069c417` |
| 继承的签核版本 | `report-explain-hunan-2025-v0.2.3` |
| 目标 STAGING release | `rel_vp_d5061c4067507029d069c417` |
| 原签核人 | Francis |
| 原签核时间 | `2026-12-25T23:17:03+08:00` |
| release 绑定确认 | Francis 于 2026-12-26 确认绑定到目标 STAGING release |
| 审阅文件 | `review-questions-zh.md` |
| 审阅文件 SHA-256 | `bacf27f633665766421134d3c7f61b2031449c37e9d637e5ad219d28525560ef` |
| 确认结果 | 继承 v0.2.3 的已签核内容，仅补充目标 release 身份绑定 |

## 继承与变更边界

- 继承 Francis 已签核的 12 条问题、预期回答、回答重点和边界条件；
- `cases.jsonl` 与 `review-questions-zh.md` 原样保留；
- `fixtures/parent-report.json` 与 `fixtures/eligibility-artifact.json` 只把
  `release_id` 改为目标 STAGING release；
- 本文档不表示 Francis 对问题内容做了第二次审阅，也不包含真实模型运行结果；
- 真实模型基线仍须独立执行、逐条人工审阅并另行生成发布签核。

## 内容哈希

- `dataset_sha256`：
  `1ce64e55da916ee10cc28459c0be106203fbf9858630f7183f8fb34d22f3a078`
- `parent_report_sha256`：
  `16271537a93f15a15f6768b3a5df9e0275e60d633e60e6f56c4e835f81b3a2ed`
- `eligibility_artifact_sha256`：
  `81679188baf9dab3d8fde75a138008b32e90003bb4109b20df334522a3dadc88`

## 状态说明

当前版本继承 `SIGNED_OFF` 状态，用于把已确认的评测内容绑定到目标 STAGING
release。真实模型基线仍为 `NOT_RUN`；在没有明确预算和人工逐条审阅前，不得把契约
fixture 冒充为真实语义质量。
