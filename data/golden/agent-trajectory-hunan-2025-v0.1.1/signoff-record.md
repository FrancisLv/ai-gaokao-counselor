# Agent 轨迹评测集签核记录

| 项目 | 记录 |
| --- | --- |
| 正式版本 | `agent-trajectory-hunan-2025-v0.1.1` |
| 原草稿版本 | `agent-trajectory-hunan-2025-v0.1.1-draft` |
| 签核人 | Francis |
| 签核时间 | `2026-12-30T14:21:30+08:00` |
| 审阅文件 | `review-questions-zh.md` |
| 审阅修订 | `review_revision=2` |
| 审阅文件 SHA-256 | `5d8a8a2c4dfade799c55aab6d1da29edf1d8813309fb53f2d5fd1e20f46e9ec6` |
| 确认结果 | 已审阅 39 条样本的必需、可选和禁止工具划分，确认通过，同意签署 |

## 签核范围

- 39 条 Agent 查询：必需、可选、禁止工具对四个注册工具形成互斥完备划分；
- 候选档位、可信度和概率问题必需候选事实工具，总览仅为可选；
- 报告与政策混合问题同时要求候选事实和绑定政策检索；
- 跨年边界、无证据、澄清、资格引导和失败关闭路径不得虚设必需工具；
- 数据集保留 FR-28 已签核的问题与结果级预期，仅新增或修订 `expected.trajectory`；
- 本记录不包含真实模型评测质量结论。

## 内容哈希

- `dataset_sha256`：`940e8b86c2b90e137c5805d646cc25d929448db880a1cca2296359abc64f927f`
- `review_sha256`：`5d8a8a2c4dfade799c55aab6d1da29edf1d8813309fb53f2d5fd1e20f46e9ec6`
- `parent_report_sha256`：`d9f31cf67b7f0622069593afeb6a4e147cc5bd7ac7cf7f3dbdc6958e0516ab4f`
- `eligibility_artifact_sha256`：`06d19f6d67cb8fe137ffb827a6fcd85a7b2060b4626b9c4157672764391abdcc`
- `policy_evidence_sha256`：`1b316bddaf95b9e107fc2dda2e78c3d468d5fc0d84a8704ab81a14d2d2543ab0`
- `predecessor_dataset_sha256`：`940e8b86c2b90e137c5805d646cc25d929448db880a1cca2296359abc64f927f`

## 状态说明

本次签核将数据集状态更新为 `SIGNED_OFF`。原 `-draft` 草稿保持不变。数据集签核不等于真实模型评测、费用授权、人工逐条审阅或发布签核通过；目标 STAGING release 绑定、真实模型运行与基线签核仍须分别确认。
