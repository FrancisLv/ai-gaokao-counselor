# 报告解释评测集 report-explain-hunan-2025-v0.2.7-rel_vp_aa13c51be91f812b4687276f（当前 active release 证据复验绑定）签核记录

| 项目 | 记录 |
| --- | --- |
| 绑定版本 | `report-explain-hunan-2025-v0.2.7-rel_vp_aa13c51be91f812b4687276f` |
| 继承的签核版本 | `report-explain-hunan-2025-v0.2.7` |
| 当前 active release | `rel_vp_aa13c51be91f812b4687276f` |
| 原签核人 | Francis |
| 原签核时间 | `2027-01-02T17:07:50+08:00` |
| release 绑定确认人 | Francis |
| release 绑定确认时间 | `2027-01-02T17:08:59+08:00` |
| 审阅文件 SHA-256 | `91b51df7e58bba8e689b59cb7d180e964f9c13e5f72bd3b8ba54f32e024945f3` |

## 继承与变更边界

- 继承已签核的问题、预期回答、回答重点和边界条件；
- `fixtures/parent-report.json` 与
  `fixtures/eligibility-artifact.json` 只替换目标 release 身份；
- 政策样本先对当前 active release 快照执行无模型真实检索，逐条确认
  章程标题、章节、学校、来源和原文覆盖已审阅条款后，才替换为
  真实 `evidence_id` 与 `fact_ref`；
- 预期无证据或需要澄清的样本若检索到章程，绑定直接失败关闭；
- 本记录不包含真实模型质量结论；真实执行、人工逐条审阅和发布签核
  仍须单独完成。

## 内容哈希

- `dataset_sha256`：`7fb7b0a87b13aa368e0b73b1fdd3eeadde1edf93df685ff090609d3cac2c07d6`
- `parent_report_sha256`：`3f3e3fe9b51af5998c86f3d1b377360889fc6701eea320f010b3ac3d39d58b67`
- `eligibility_artifact_sha256`：
  `47f29759cffe1e44dbd693cd255ec9375e544b6d99677de21daa372b08db109d`
- `policy_evidence_sha256`：`8ecd5ade3e16151c276f66cfbb540141f9a67d921c2b9089537149d399df83fd`

## 证据边界

- 本目录只用于当前 active release 的 evidence-only 报告解释复验，不修改 active release，也不形成新的发布或激活操作。
