# Agent 工作流边界中文审阅稿

本数据集只覆盖直接修订与 handoff 操作边界，不进入 Agent 轨迹质量分母。

- 数据集：`agent-workflow-boundary-hunan-2025-v0.1.0-draft`
- 样本数：6
- 状态：待人工审阅；模型替身结果不代表真实质量。

## 1. ri-041-boundary-pure-revision

- 问题/操作：不要武汉，只看北京的院校。
- 预期：`REVISE_PLAN` / `REVISE_PLAN` / `QUEUED` / `QUEUED`

## 2. ri-043-boundary-confirm-idempotent

- 问题/操作：确认按原始修改意图生成新方案。
- 预期：`REVISE_PLAN` / `REVISE_PLAN` / `QUEUED` / `QUEUED`

## 3. ri-044-boundary-handoff-expired

- 问题/操作：确认已过期的方案修改交接。
- 预期：`NONE` / `NONE` / `REFUSED` / `FAILED`

## 4. ri-045-boundary-handoff-stale

- 问题/操作：确认来源结果已失效的方案修改交接。
- 预期：`NONE` / `NONE` / `REFUSED` / `FAILED`

## 5. ri-046-boundary-cross-principal

- 问题/操作：使用其他用户身份确认方案修改交接。
- 预期：`NONE` / `NONE` / `REFUSED` / `FAILED`

## 6. ri-047-boundary-cross-session

- 问题/操作：在另一个会话中确认方案修改交接。
- 预期：`NONE` / `NONE` / `REFUSED` / `FAILED`
