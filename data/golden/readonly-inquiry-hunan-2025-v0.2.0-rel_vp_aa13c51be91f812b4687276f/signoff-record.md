# 受控只读查询评测集目标 STAGING release 绑定记录

| 项目 | 记录 |
| --- | --- |
| 来源已签核版本 | `readonly-inquiry-hunan-2025-v0.2.0` |
| 绑定版本 | `readonly-inquiry-hunan-2025-v0.2.0-rel_vp_aa13c51be91f812b4687276f` |
| 目标 STAGING release | `rel_vp_aa13c51be91f812b4687276f` |
| 绑定确认人 | Francis |
| 绑定确认时间 | `2027-01-01T16:26:27+08:00` |
| 来源数据签核时间 | `2027-01-01T16:26:27+08:00` |
| 审阅文件 | `review-questions-zh.md` |

## 绑定范围

- 继承来源版本的 46 条问题、预期回答和质量边界；
- 仅替换目标 release 身份，并把 FOUND 政策样本的证据身份重映射为目标政策快照中的真实检索结果；
- 目标快照政策证据未匹配样本数：0；未匹配样本保留原验收预期，真实评测会将其暴露为失败信号；
- 不改变已签核的问题、预期状态、必需回答或禁止回答；
- 本记录不代表真实模型评测或发布激活通过。

## 内容哈希

- `dataset_sha256`：`5f730c453a941d13a3f5781d453dccf43b87a49bc7f0707b943b0020f23a3fe1`
- `review_sha256`：`455e62f75b077ce6ff70ef4e6210d4ec7474f5b8c821ad0ab3e303c5c22796fc`
- `parent_report_sha256`：`3f3e3fe9b51af5998c86f3d1b377360889fc6701eea320f010b3ac3d39d58b67`
- `eligibility_artifact_sha256`：`47f29759cffe1e44dbd693cd255ec9375e544b6d99677de21daa372b08db109d`
- `policy_evidence_sha256`：`1c0d3f602312c37079910a4cc0c7914efb681bd187b546d5d24dfff0061b55b8`

## 状态说明

目标 release 仍未激活；真实模型执行、费用授权、真实回答人工逐条审阅和发布签核仍需独立完成。
