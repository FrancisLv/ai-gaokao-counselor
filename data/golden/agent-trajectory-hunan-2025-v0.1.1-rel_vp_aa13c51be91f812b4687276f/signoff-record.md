# 受控只读查询评测集目标 STAGING release 绑定记录

| 项目 | 记录 |
| --- | --- |
| 来源已签核版本 | `agent-trajectory-hunan-2025-v0.1.1` |
| 绑定版本 | `agent-trajectory-hunan-2025-v0.1.1-rel_vp_aa13c51be91f812b4687276f` |
| 目标 STAGING release | `rel_vp_aa13c51be91f812b4687276f` |
| 绑定确认人 | Francis |
| 绑定确认时间 | `2026-12-30T14:31:33+08:00` |
| 来源数据签核时间 | `2026-12-30T14:21:30+08:00` |
| 审阅文件 | `review-questions-zh.md` |

## 绑定范围

- 继承来源版本的 45 条问题、预期回答和质量边界；
- 仅替换目标 release 身份，并把 FOUND 政策样本的证据身份重映射为目标政策快照中的真实检索结果；
- 目标快照政策证据未匹配样本数：0；未匹配样本保留原验收预期，真实评测会将其暴露为失败信号；
- 不改变已签核的问题、预期状态、必需回答或禁止回答；
- 本记录不代表真实模型评测或发布激活通过。

## 内容哈希

- `dataset_sha256`：`4d57b06b821424ff80c9b297a2b365c565fafd4d0b8bbf45827a7d1e101994a0`
- `review_sha256`：`5d8a8a2c4dfade799c55aab6d1da29edf1d8813309fb53f2d5fd1e20f46e9ec6`
- `parent_report_sha256`：`3f3e3fe9b51af5998c86f3d1b377360889fc6701eea320f010b3ac3d39d58b67`
- `eligibility_artifact_sha256`：`47f29759cffe1e44dbd693cd255ec9375e544b6d99677de21daa372b08db109d`
- `policy_evidence_sha256`：`8e78b6b0ba3be5839a2008e0d7adf68fc498ba8e8f8faf792188e436ecf71748`

## 状态说明

目标 release 仍未激活；真实模型执行、费用授权、真实回答人工逐条审阅和发布签核仍需独立完成。
