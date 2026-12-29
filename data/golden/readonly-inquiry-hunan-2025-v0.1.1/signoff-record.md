# 受控只读查询评测集 Phase 3 签核记录

| 项目 | 记录 |
| --- | --- |
| 正式版本 | `readonly-inquiry-hunan-2025-v0.1.1` |
| 继承的前序版本 | `readonly-inquiry-hunan-2025-v0.1.1-phase2-draft` |
| 签核人 | Francis |
| 签核时间 | `2026-12-29T17:49:17+08:00` |
| 审阅文件 | `review-questions-zh.md` |
| 审阅修订 | `review_revision=5` |
| 审阅文件 SHA-256 | `f80610e4fd6b74055ab70df85554e3bfb705e1125a3716cdc3cfb8fc7870678f` |
| 确认结果 | 已审阅 Phase 3 的 45 条样本及边界调整，确认通过，同意签署 |

## 签核范围

- 45 条样本：10 条报告解释、10 条独立政策问答、15 条混合只读查询、10 条修改/资格/安全/故障边界；
- 本次 v0.1.1 复用 v0.1.0 的 45 条问题与预期边界，仅将意图契约同步为 `m5b_conversation_intent@v7` / `m5b_conversation_intent_v1@v6`，用于修复后的真实模型复验。
- 用户问题默认使用账号级高考年份与 3+1+2 选科，用户不再重复填写年份；
- `ri-003` 按“学校明确且账号高考年份可用”自动解析适用域；
- `ri-039` 跨年混合查询以 `ANSWERED` 明确说明不能直接套用往年规则；
- `ri-041` 的“只看北京的院校”按院校所在城市筛选；
- `ri-043`～`ri-047` 为 `CONFIRM_HANDOFF` 操作级边界，覆盖幂等确认、过期、失效、跨账号和跨会话拒绝，并约束用户可见文案不得暴露内部术语；
- `ri-048` 为报告会话内、尚无正式资格结果时的简短资格引导，不判断个人资格，也不展开整套报告解释；
- 数据集版本、类别覆盖、fixture 身份与前序版本哈希保持一致；
- 本记录不包含真实模型质量结论。

## 内容哈希

- `dataset_sha256`：`41559a7707be64f5f32dcdd2bf434b84110a0aff43d0df15411b44c09d87b4df`
- `review_sha256`：`f80610e4fd6b74055ab70df85554e3bfb705e1125a3716cdc3cfb8fc7870678f`
- `parent_report_sha256`：`d9f31cf67b7f0622069593afeb6a4e147cc5bd7ac7cf7f3dbdc6958e0516ab4f`
- `eligibility_artifact_sha256`：`06d19f6d67cb8fe137ffb827a6fcd85a7b2060b4626b9c4157672764391abdcc`
- `policy_evidence_sha256`：`1b316bddaf95b9e107fc2dda2e78c3d468d5fc0d84a8704ab81a14d2d2543ab0`
- `predecessor_dataset_sha256`：`27c12e93f4a6496c9db123beb43e3e9e6340b0206697de1a185e250a04f1f9a7`

## 状态说明

本次签核把 Phase 3 的 `owner_status` 更新为 `SIGNED_OFF`。Phase 1、Phase 2 的 `-draft` 前序目录保持原有待签核状态，不回写历史版本。
数据集签核不等于真实模型评测、费用授权、人工逐条审阅或发布签核通过；本版本真实模型基线仍为 `NOT_RUN`，不得用确定性 fixture、模型替身或历史 release 证据冒充真实模型质量，也不得直接激活 release。
