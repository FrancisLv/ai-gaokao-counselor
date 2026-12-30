# Durable Agent Execution Runbook

| 项 | 内容 |
| --- | --- |
| 适用版本 | 迁移 `159_durable_agent_execution.sql` 及之后 |
| 适用任务 | 新建的 `EXPLAIN_RESULT`、`POLICY_QA` |
| 契约 | [Durable Agent Execution Contract](./specs/durable-agent-execution.md) |

## 1. 部署前检查

1. 先应用迁移 `159_durable_agent_execution.sql`，确认 `run.agent_execution_mode`、
   `run_agent_execution`、`run_tool_operation` 存在。
2. 确认官方 `langgraph-checkpoint-postgres` 表可写。应用首次进入 durable saver
   路径时会执行官方 `setup()`，表结构仍由官方 saver 管理，不手工复制或修改。
3. 不要修改 active release 来启用 durable 模式。新 run 由 `SubmitRun` 写入
   `agent_execution_mode='DURABLE'`。
4. 升级前已经运行且 `agent_execution_mode IS NULL` 的 run 会继续使用旧临时路径，
   不会补建 execution 或 checkpoint。

## 2. 快速定位

避免在日志或客户端响应中查找 checkpoint ID、thread 名或 lease owner；这些
身份只用于服务端内部 fencing。

查看执行分布：

```sql
SELECT graph_name, status, COUNT(*)
FROM run_agent_execution
GROUP BY graph_name, status
ORDER BY graph_name, status;
```

查看可接管但尚未完成的运行：

```sql
SELECT run_id, task_kind, state, lease_epoch, lease_expires_at
FROM run
WHERE state = 'RUNNING'
  AND agent_execution_mode = 'DURABLE'
  AND (lease_expires_at IS NULL OR lease_expires_at <= NOW())
ORDER BY updated_at;
```

查看待对账或长时间 `IN_PROGRESS` 的工具操作：

```sql
SELECT operation_id, node_name, tool_name, status,
       attempt_count, last_lease_epoch, started_at
FROM run_tool_operation
WHERE status = 'IN_PROGRESS'
ORDER BY started_at;
```

查看真实 worker 接管事件：

```sql
SELECT run_id, state_version, payload
FROM run_event
WHERE event_type = 'PROGRESS'
  AND payload ->> 'kind' = 'agent_execution_recovery'
ORDER BY occurred_at DESC;
```

恢复事件只包含 `reason` 和 `resume_count`，不应包含 checkpoint ID、thread 名或
lease owner。工具轨迹使用 `report_explain_tool_trace`，字段已脱敏。

## 3. 常见状态与处理

- `ACTIVE` + run `RUNNING`：正常执行中。heartbeat 会延长 lease；不要手工抢占。
- `CALL_IN_PROGRESS`：同一 LLM 逻辑调用仍在结算。worker 会释放 lease 并以
  500ms～5s 有界退避重领，run 不降级、不增加恢复事件；等待网关完成即可。
- `RECONCILIATION_REQUIRED` / `PARTIAL_UNKNOWN`：供应商费用或结果不确定。系统
  不会再次调用供应商，只走确定性兜底或失败关闭；先按 LLM Gateway 对账流程处理。
- execution `COMPLETED`，run 仍 `RUNNING`：最终 checkpoint 已提交但业务发布
  中断。新 worker 只重放 `run_result`、消息、handoff 和 run 终态，不重新检索、
  规划或调用模型。
- `AGENT_CHECKPOINT_MISSING`：已有工具操作或完成状态但缺少 checkpoint。保持
  失败关闭，保留现场；不要删除工具账本后重试同一 run。
- `AGENT_CHECKPOINT_INCOMPATIBLE` / `AGENT_EXECUTION_IDENTITY_MISMATCH`：图、
  状态、输入摘要或父结果身份不一致。禁止静默清空 checkpoint 重跑，应保留审计并
  重新发起新 run。
- `AGENT_EXECUTION_FENCED`：旧 worker、旧 lease epoch、run 已终止或 lease 已换人。
  这是内部保护，不是用户可见结果；不要把旧 worker 的迟到结果写回。
- `RELEASE_REVOKED`：绑定 release 已撤销。不得发布已完成 checkpoint；重新选择
  有效 release 并创建新 run。
- `CANCELLED_BY_USER`：取消优先，不发布结果，也不创建 run_result。

## 4. 幂等与工具约束

- `run_tool_operation` 的 `operation_id` 绑定
  `agent_execution_id + node_name + decision_round + call_ordinal`；
  `request_hash` 绑定规范化参数、工具版本和 release。
- 四个现有工具均为 `READ_ONLY`。只读 `IN_PROGRESS` 可由新 lease 重试；终态
  `SUCCEEDED / REJECTED / FAILED` 只能复用，不能覆盖。
- 未来写工具必须注册为 `IDEMPOTENT_WRITE` 并实现下游原子幂等键。遗留
  `IN_PROGRESS` 写工具会以 `TOOL_OPERATION_PENDING_RECONCILIATION` 失败关闭。
- 不得直接把新的 `NON_IDEMPOTENT_WRITE` 工具加入 Agent 注册表。

## 5. 取消、撤销与保留

- 用户取消和 release 撤销在 Agent 节点、工具开始/完成、checkpoint 和最终业务
  发布前校验。已完成 checkpoint 也不得越过取消或撤销。
- 成功 run 的执行记录、工具账本及派生 checkpoint 在终态后 30 天清理。
- `FAILED / EXPIRED / CANCELLED` 的执行记录、工具账本及派生 checkpoint 在终态
  后 7 天清理。
- 账户删除按 `run_id` 找出所有 `agent:{agent_execution_id}` thread，同时清理
  官方 checkpoint 表、`run_tool_operation` 和 `run_agent_execution`。

## 6. 禁止操作

- 不手工改写官方 checkpoint 表、`run_tool_operation.result_payload` 或
  `run_agent_execution.result_sha256`。
- 不通过删除 checkpoint 让失败 run 从头重跑；应保留错误并新建 run。
- 不把 checkpoint ID、thread 名、lease owner 或原始 Prompt/模型输出写入公开事件
  和用户响应。
- 不绕过 lease fencing 执行 SQL 补写结果。
