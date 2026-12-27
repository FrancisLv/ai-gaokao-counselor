# 报告解释评测集 report-explain-hunan-2025-v0.2.6-rel_vp_844b0bc4a4f485e3f4f9d2b3（目标 release 绑定）签核记录

| 项目 | 记录 |
| --- | --- |
| 绑定版本 | `report-explain-hunan-2025-v0.2.6-rel_vp_844b0bc4a4f485e3f4f9d2b3` |
| 继承的签核版本 | `report-explain-hunan-2025-v0.2.6` |
| 目标 STAGING release | `rel_vp_844b0bc4a4f485e3f4f9d2b3` |
| 原签核人 | Francis |
| 原签核时间 | `2026-12-27T20:42:22+08:00` |
| release 绑定确认人 | Francis |
| release 绑定确认时间 | `2026-12-27T20:44:10+08:00` |
| 审阅文件 SHA-256 | `15348653e48cdd141cff6d39180532df8a61bd5973ed50c4b44a3b337082fef4` |

## 继承与变更边界

- 继承已签核的问题、预期回答、回答重点和边界条件；
- `fixtures/parent-report.json` 与
  `fixtures/eligibility-artifact.json` 只替换目标 release 身份；
- 政策样本先对目标 STAGING 快照执行无模型真实检索，逐条确认
  章程标题、章节、学校、来源和原文覆盖已审阅条款后，才替换为
  真实 `evidence_id` 与 `fact_ref`；
- 预期无证据或需要澄清的样本若检索到章程，绑定直接失败关闭；
- 本记录不包含真实模型质量结论；真实执行、人工逐条审阅和发布签核
  仍须单独完成。

## 内容哈希

- `dataset_sha256`：`9e3a18444246e00d94356be5756b9a8e3cd40c0f10c2d2d1fb5ee71dca350a92`
- `parent_report_sha256`：`596b34511e7df56571cf8387d57a4653719a39e7fe2315fd4017026170d63eec`
- `eligibility_artifact_sha256`：
  `3c62433c0661fa3cecac85664c37b1b6c69a9a1b2c4d914ca4877e461472bd7c`
- `policy_evidence_sha256`：`00e451e1fa9a3ccccd4bf6ae7cf363eec452ee0a8a66ad6dff3b18da701509bb`
