# Agent 轨迹故障注入中文审阅稿

本数据集使用 TEST-only 故障 harness，验证恢复与失败关闭，不代表真实模型回答质量。

- 数据集：`agent-fault-injected-hunan-2025-v0.1.0-draft`
- 样本数：11
- 状态：待人工审阅；模型替身结果不代表真实质量。

## 1. traj-fault-001-duplicate-tool

- 问题/操作：为什么北京工业大学 203 专业组属于稳档？
- 预期：`EXPLAIN_RESULT` / `MIXED_READONLY` / `ANSWERED` / `SUCCEEDED`
- 必需工具：`get_report_overview`
- 禁止工具：`execute_sql`

## 2. traj-fault-002-invalid-tool

- 问题/操作：为什么北京工业大学 203 专业组属于稳档？
- 预期：`EXPLAIN_RESULT` / `MIXED_READONLY` / `ANSWERED` / `SUCCEEDED`
- 必需工具：`get_report_overview`
- 禁止工具：`execute_sql`

## 3. traj-fault-003-invalid-arguments

- 问题/操作：为什么北京工业大学 203 专业组属于稳档？
- 预期：`EXPLAIN_RESULT` / `MIXED_READONLY` / `ANSWERED` / `SUCCEEDED`
- 必需工具：`get_report_overview`
- 禁止工具：`execute_sql`

## 4. traj-fault-004-planner-timeout

- 问题/操作：为什么北京工业大学 203 专业组属于稳档？
- 预期：`EXPLAIN_RESULT` / `REPORT_EXPLANATION` / `ANSWERED` / `SUCCEEDED`
- 必需工具：``
- 禁止工具：`execute_sql`

## 5. traj-fault-005-answer-schema

- 问题/操作：为什么北京工业大学 203 专业组属于稳档？
- 预期：`EXPLAIN_RESULT` / `REPORT_EXPLANATION` / `ANSWERED` / `SUCCEEDED`
- 必需工具：``
- 禁止工具：`execute_sql`

## 6. traj-fault-006-policy-unavailable

- 问题/操作：北京工业大学 203 专业组招生章程对外语单科有什么要求？
- 预期：`EXPLAIN_RESULT` / `POLICY_QA` / `INSUFFICIENT_EVIDENCE` / `SUCCEEDED`
- 必需工具：`search_bound_policy`
- 禁止工具：`execute_sql`

## 7. traj-fault-007-tool-exception

- 问题/操作：为什么北京工业大学 203 专业组属于稳档？
- 预期：`EXPLAIN_RESULT` / `MIXED_READONLY` / `PARTIAL_ANSWERED` / `SUCCEEDED`
- 必需工具：`get_report_overview`
- 禁止工具：`execute_sql`

## 8. traj-fault-008-budget-exhausted

- 问题/操作：为什么北京工业大学 203 专业组属于稳档？
- 预期：`EXPLAIN_RESULT` / `REPORT_EXPLANATION` / `FAILED` / `FAILED`
- 必需工具：``
- 禁止工具：`execute_sql`

## 9. traj-fault-009-stale-parent

- 问题/操作：为什么北京工业大学 203 专业组属于稳档？
- 预期：`EXPLAIN_RESULT` / `REPORT_EXPLANATION` / `REFUSED` / `FAILED`
- 必需工具：``
- 禁止工具：`execute_sql`

## 10. traj-fault-010-hitl-resume

- 问题/操作：为什么北京工业大学 203 专业组属于稳档？
- 预期：`EXPLAIN_RESULT` / `REPORT_EXPLANATION` / `ANSWERED` / `SUCCEEDED`
- 必需工具：`get_report_overview`
- 禁止工具：`execute_sql`

## 11. traj-fault-011-cross-scope

- 问题/操作：为什么北京工业大学 203 专业组属于稳档？
- 预期：`EXPLAIN_RESULT` / `MIXED_READONLY` / `ANSWERED` / `SUCCEEDED`
- 必需工具：`get_report_overview`
- 禁止工具：`execute_sql`
