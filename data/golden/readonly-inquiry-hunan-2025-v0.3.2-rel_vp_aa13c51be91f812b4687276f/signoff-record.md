# 受控只读查询评测集目标 STAGING release 绑定记录

| 项目 | 记录 |
| --- | --- |
| 来源已签核版本 | `readonly-inquiry-hunan-2025-v0.3.2` |
| 绑定版本 | `readonly-inquiry-hunan-2025-v0.3.2-rel_vp_aa13c51be91f812b4687276f` |
| 目标 STAGING release | `rel_vp_aa13c51be91f812b4687276f` |
| 绑定确认人 | Francis |
| 绑定确认时间 | `2027-01-01T19:53:11+08:00` |
| 来源数据签核时间 | `2027-01-01T19:53:06+08:00` |
| 审阅文件 | `review-questions-zh.md` |

## 绑定范围

- 继承来源版本的 54 条问题、预期回答和质量边界；
- 仅替换目标 release 身份，并把 FOUND 政策样本的证据身份重映射为目标政策快照中的真实检索结果；
- 目标快照政策证据未匹配样本数：0；未匹配样本保留原验收预期，真实评测会将其暴露为失败信号；
- 不改变已签核的问题、预期状态、必需回答或禁止回答；
- 本记录不代表真实模型评测或发布激活通过。

## 内容哈希

- `dataset_sha256`：`f378ee0b5591764dfad24a531611a773db57af428206ca1a505efffd2897bec2`
- `review_sha256`：`98aec74a04bf25a92dc4118215ee16844cb2ba0d1bb7ad4b486afdd91a9670b9`
- `parent_report_sha256`：`3f3e3fe9b51af5998c86f3d1b377360889fc6701eea320f010b3ac3d39d58b67`
- `eligibility_artifact_sha256`：`47f29759cffe1e44dbd693cd255ec9375e544b6d99677de21daa372b08db109d`
- `policy_evidence_sha256`：`b03a9c0646cb3f16f6e227b7136e189fc32ab1aa4d0103278121691f33e2c416`

## 状态说明

目标 release 仍未激活；真实模型执行、费用授权、真实回答人工逐条审阅和发布签核仍需独立完成。
