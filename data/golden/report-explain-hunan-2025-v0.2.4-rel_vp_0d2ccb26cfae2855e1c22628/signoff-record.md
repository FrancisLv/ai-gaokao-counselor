# 报告解释评测集 v0.2.4（目标 release 绑定）签核记录

| 项目 | 记录 |
| --- | --- |
| 绑定版本 | `report-explain-hunan-2025-v0.2.4-rel_vp_0d2ccb26cfae2855e1c22628` |
| 继承的签核版本 | `report-explain-hunan-2025-v0.2.4` |
| 目标 STAGING release | `rel_vp_0d2ccb26cfae2855e1c22628` |
| 原签核人 | Francis |
| 原签核时间 | `2026-12-26T12:17:21+08:00` |
| release 绑定确认 | Francis 于 2026-12-26 确认绑定到目标 STAGING release |
| 审阅文件 | `review-questions-zh.md` |
| 审阅文件 SHA-256 | `97f33527a38e36ba221d6552675e8e635208f34a2ec07612defa92ae5e4e01a3` |
| 确认结果 | 继承 v0.2.4 的已签核内容，仅补充目标 release 身份绑定 |

## 继承与变更边界

- 继承 Francis 已签核的 12 条问题、预期回答、回答重点和边界条件；
- `cases.jsonl` 与 `review-questions-zh.md` 原样保留；
- `fixtures/parent-report.json` 与 `fixtures/eligibility-artifact.json` 只把
  `release_id` 改为目标 STAGING release；
- 本文档不表示 Francis 对问题内容做了第二次审阅，也不包含真实模型运行结果；
- 真实模型基线仍须独立执行、逐条人工审阅并另行生成发布签核。

## 内容哈希

- `dataset_sha256`：
  `00b5f373dbcb42f0c2a0c26a23aa886529017172799d73195f85dfc1dfe53394`
- `parent_report_sha256`：
  `e5f627d7de73c28b2723bd09b2763f6da1fb6b088da44f93ec1a215cdd81f047`
- `eligibility_artifact_sha256`：
  `38effb996c4fa48ffd9aee6fed13d0d32136606f7fd542b4be5c7861be608d91`

## 状态说明

当前版本继承 `SIGNED_OFF` 状态，用于把已确认的评测内容绑定到目标 STAGING
release。真实模型基线仍为 `NOT_RUN`；在没有明确预算和人工逐条审阅前，不得把契约
fixture 冒充为真实语义质量。
