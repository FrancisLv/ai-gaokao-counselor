# Durable Agent Execution Contract

| 项 | 内容 |
| --- | --- |
| 版本 | v0.1 |
| 状态 | 已实施（v0.1） |
| 上游 | [PRD FR-07/FR-20/FR-28](../prd.md)、[ADR-0002](../adr/0002-langgraph-official-postgres-saver.md)、[ADR-0130](../adr/0130-controlled-readonly-inquiry-agent.md)、[ADR-0135](../adr/0135-durable-agent-execution-and-tool-idempotency.md) |
| 关联 | [Run Lifecycle Contract](./run-lifecycle.md)、[Controlled Readonly Inquiry Agent Contract](./readonly-inquiry-agent.md)、[Security and Retention Contract](./security-retention-contract.md) |

## 1. 目标与边界

为新建的 `POLICY_QA` 和 `EXPLAIN_RESULT` run 提供持久化 Agent 执行、工具
幂等和 worker 中断恢复：

- worker 崩溃、进程重启或 lease 到期后，新 worker 只从最后一个已提交边界继续；
- 已完成工具操作和 LLM 逻辑调用在恢复时复用，不重复计费或改变模型决策路径；
- 旧 lease epoch 不能写入工具结果、checkpoint 或最终业务结果；
- 图完成后若业务发布中断，只重放发布事务，不重新运行图；
- 不新增用户可见 interrupt，不改变候选、概率、资格、结果格式或页面流程。

“中断”仅指基础设施执行中断。用户可见澄清仍由现有
`READONLY_INQUIRY_CLARIFY` 在 Agent 启动前处理。

本契约不承诺任意外部系统上的通用 exactly-once。写工具必须显式实现幂等契约，
否则不得进入持久化 Agent。

## 2. 领域模型与身份

```text
run
  └─ run_agent_execution
       ├─ official LangGraph checkpoint thread
       ├─ LLM logical calls
       └─ run_tool_operation
```

身份链：

```text
run_id
  → agent_execution_id
      → checkpoint_thread_id = agent:{agent_execution_id}
      → result_version
      → logical_call_id = agent-execution:{agent_execution_id}:...
      → tool operation_id
```

不变量：

- 一次 `run_agent_execution` 从创建到终态只使用一个 ID、一个
  `result_version` 和一个 checkpoint thread；
- 同一 `run_id + graph_name` 最多一条 `ACTIVE` 执行记录，终态记录保留审计；
- 恢复只把 `resume_count` 加一，不创建新的执行实例或结果版本；
- 客户端、模型和工具不能提交或覆盖上述服务端身份；
- 不同图不能共享 `thread_id=run_id`；画像图 thread 与 Agent thread 必须隔离。

## 3. 持久化契约

### 3.1 Run 执行模式

`run` 增加：

```text
agent_execution_mode: DURABLE | NULL
```

- 新创建的 `POLICY_QA` 与 `EXPLAIN_RESULT` run 写入 `DURABLE`；
- 历史 run 保持 `NULL`，继续使用旧临时执行路径直到终态；
- 其他 task kind 不因本契约自动切换执行实现。

### 3.2 `run_agent_execution`

```text
agent_execution_id       UUID PRIMARY KEY
run_id                   UUID NOT NULL REFERENCES run
graph_name               TEXT NOT NULL
graph_version            TEXT NOT NULL
state_schema_version     TEXT NOT NULL
input_sha256             CHAR(64) NOT NULL
result_version           UUID NOT NULL UNIQUE
checkpoint_thread_id     TEXT NOT NULL UNIQUE
status                   TEXT NOT NULL
result_sha256            CHAR(64) NULL
terminal_reason          TEXT NULL
resume_count             INTEGER NOT NULL DEFAULT 0
last_resumed_at          TIMESTAMPTZ NULL
created_at               TIMESTAMPTZ NOT NULL
completed_at             TIMESTAMPTZ NULL
updated_at               TIMESTAMPTZ NOT NULL
```

- `status` 只允许 `ACTIVE / COMPLETED / FAILED / CANCELLED`；
- `terminal_reason` 只保存第 12 节定义的稳定错误码或 `CANCELLED_BY_USER`；
- `graph_name` 初始值：
  - `report_explanation_agent`
  - `policy_answer_agent`
- `checkpoint_thread_id` 固定为 `agent:{agent_execution_id}`；
- 部分唯一索引约束同一 `run_id + graph_name` 最多一条 `ACTIVE`；
- `input_sha256` 覆盖 run、task kind、规范化任务输入、父结果版本、release、
  runtime resolution、画像/资格版本和适用的合同身份；
- `COMPLETED` 在图最终 checkpoint 提交后写入；`result_sha256` 对应最终
  checkpoint 中冻结的候选结果正文。

`run_agent_execution` 不保存第二份完整用户回答；最终用户结果仍由 `run_result`
唯一持有。

### 3.3 `run_tool_operation`

```text
agent_execution_id       UUID NOT NULL REFERENCES run_agent_execution
operation_id             CHAR(64) NOT NULL
node_name                TEXT NOT NULL
decision_round           INTEGER NOT NULL
call_ordinal             INTEGER NOT NULL
tool_name                TEXT NOT NULL
tool_version             TEXT NOT NULL
effect_class             TEXT NOT NULL
request_hash             CHAR(64) NOT NULL
result_schema_version    TEXT NOT NULL
result_payload           JSONB NULL
result_sha256            CHAR(64) NULL
status                   TEXT NOT NULL
attempt_count            INTEGER NOT NULL DEFAULT 1
last_lease_epoch         BIGINT NOT NULL
error_code               TEXT NULL
started_at               TIMESTAMPTZ NOT NULL
completed_at             TIMESTAMPTZ NULL
PRIMARY KEY (agent_execution_id, operation_id)
```

约束：

- `status` 只允许 `IN_PROGRESS / SUCCEEDED / REJECTED / FAILED`；
- `operation_id` 由服务端按以下身份计算：

  ```text
  sha256(canonical_json([
    agent_execution_id,
    node_name,
    decision_round,
    call_ordinal
  ]))
  ```

- `request_hash` 绑定 `tool_name`、`tool_version`、`effect_class`、规范化参数、
  release_id 和 `result_schema_version`；
- 相同 `operation_id + request_hash` 返回既有状态或结果；相同
  `operation_id` 但不同 `request_hash` 返回 `TOOL_OPERATION_CONFLICT`；
- 终态一旦写入不得覆盖；
- `SUCCEEDED` 包括 `NO_EVIDENCE` 等正常工具返回，业务结果保存在
  `result_payload`；
- `REJECTED` 表示参数、权限或注册检查在工具执行前拒绝；
- `FAILED` 表示已经捕获并交给 Agent 处理工具失败的确定结果；
- 只读 `IN_PROGRESS` 可由更高 lease epoch 重新执行；写工具遗留
  `IN_PROGRESS` 必须失败关闭并进入对账；
- `result_payload` 使用该工具注册的最大大小和结构版本，不保存 Prompt、
  思维链、模型改写原文或健康原文。

### 3.4 官方 checkpoint

- 继续使用 `langgraph-checkpoint-postgres` 的官方表、迁移、序列化与 pending
  write 语义；
- 不新增或自研 checkpoint 表，不改写官方 schema；
- 只通过 `checkpoint_thread_id` 与 `run_agent_execution` 关联；
- checkpoint ID 只存在于服务端 adapter 和内部审计，不进入客户端协议。

## 4. Agent state 与图边界

### 4.1 `agent-state-v1`

checkpoint state 必须是纯 JSON 可表示、带 `schema_version` 的结构：

- 列表中只允许基本类型、列表和对象；
- 不持久化 Python dataclass、tuple、异常或包对象；
- 节点开始时把 JSON 结构还原为领域对象，节点结束时再规范化为 JSON；
- 只保存恢复所需事实、引用、计数和候选结果；
- 父正式报告通过 `parent_result_version` 读取不可变 `run_result`，不在 state
  中复制整份报告；
- 不保存 Prompt、思维链、原始体检/健康明细和完整政策原文。

恢复时 `graph_version`、`state_schema_version` 或 `input_sha256` 与当前执行
不一致，失败关闭并保留原 checkpoint 到保留期结束。

### 4.2 `ReportExplanationAgent`

```text
prepare → plan → execute_tools（有界循环）→ compose_answer → finalize → END
```

| 节点 | 职责 |
| --- | --- |
| `prepare` | 校验父结果/release/模式；执行确定性绑定政策预检索；构建初始 state |
| `plan` | 调用规划模型；校验工具白名单、参数、重复调用和预算；写入 `pending_calls` |
| `execute_tools` | 逐个调用工具幂等执行器；合并事实、输出引用与轨迹 |
| `compose_answer` | 必要时补跑白名单只读工具；调用回答模型或确定性兜底；生成候选 payload |
| `finalize` | 只读投影、资格引导、推荐追问和最终脱敏 payload |

原有两轮规划、六次工具调用、模型调用上限和 stop condition 不变；计数器保存在
checkpoint 中，恢复不得清零。

### 4.3 `PolicyAnswerAgent`

```text
prepare → compose_answer → finalize → END
```

| 节点 | 职责 |
| --- | --- |
| `prepare` | 校验 school/scope/release；执行一次确定性绑定政策检索 |
| `compose_answer` | 有证据时调用回答模型；无证据、失败或不可用时走既有确定性边界/兜底 |
| `finalize` | 资格引导、推荐追问和最终脱敏 payload |

### 4.4 业务发布边界

最终 `run_result`、`chat_message`、`run_handoff`、run 状态和事件仍由
RunLifecycle 在图外同一个 PostgreSQL 事务发布。Agent 图不得直接写业务结果。

## 5. 工具注册与幂等执行

### 5.1 工具注册元数据

每个 Agent 工具必须静态声明：

```text
tool_name
tool_version
effect_class
result_schema_version
max_result_bytes
```

`effect_class` 只允许：

- `READ_ONLY`：可安全重试；
- `IDEMPOTENT_WRITE`：下游必须原子落实服务端幂等键；
- `NON_IDEMPOTENT_WRITE`：禁止作为 Agent 工具。

未注册、缺版本或声明为非幂等写的工具在执行前拒绝。首版四个既有工具全部注册为
`READ_ONLY`：

- `get_report_overview`
- `get_candidate_explanation_bundle`
- `search_bound_policy`
- `get_evidence_detail`

### 5.2 执行协议

1. 按工具位置生成 `operation_id` 和 `request_hash`；
2. 在 fenced 事务中读取或创建 `run_tool_operation`；
3. `SUCCEEDED / REJECTED / FAILED` 直接复用结果；
4. 不存在记录时写 `IN_PROGRESS` 并提交；
5. 工具执行不在长数据库事务中运行；
6. 工具返回后在 fenced 事务中写入唯一终态；
7. 崩溃留下的只读 `IN_PROGRESS` 由新 lease 重试并增加 `attempt_count`。

节点重放时按原调用顺序复用终态工具操作。已经形成业务结论的工具结果不得重新
计算，否则恢复可能改变 Agent 路径。

## 6. LLM 调用幂等与恢复错误

`logical_call_id` 使用 `agent_execution_id`，不再只用 `run_id`：

```text
agent-execution:{agent_execution_id}:plan:{round}
agent-execution:{agent_execution_id}:answer
```

- 已结算调用恢复时由 LLM Gateway 返回原结果，不新增 provider attempt；
- `CALL_IN_PROGRESS` 不立即生成降级回答，而是释放 lease 并以
  `lease_expires_at` 作为下一次可领取时间；run 保持 `RUNNING`，该等待不消耗
  主动执行预算；
- 退避建议从 500ms 开始，按 1s、2s、4s 增长，最大 5s；退避等待时间不计入
  `active_execution_remaining_ms`，每次重新领取后的实际检查/处理耗时计入预算，
  预算耗尽且原调用仍未结算时返回 `EXECUTION_TIMEOUT`；
- `RECONCILIATION_REQUIRED / PARTIAL_UNKNOWN` 不再次调用供应商。存在合法确定性
  兜底时按现有降级策略完成，否则失败关闭；
- Schema、合同、敏感数据和预算拒绝继续使用既有稳定映射。

## 7. Lease、Heartbeat 与 Fencing

### 7.1 Fenced checkpoint

官方 `AsyncPostgresSaver` 外增加薄 `FencedCheckpointSaver` adapter。每次
`aput` / `aput_writes` 在同一个 PostgreSQL 事务中：

1. 根据 thread 解析 `run_agent_execution` 和 `run`；
2. 对 `run` 行取得 `FOR SHARE` 锁；
3. 校验 `state=RUNNING`、当前 `lease_owner` / `lease_epoch`、
   `cancel_requested_at IS NULL` 和 release 未撤销；
4. 只有校验通过才委托官方 saver 提交；
5. 校验失败回滚，不写入 checkpoint、blob 或 pending write。

`FOR SHARE` 与 claim、cancel、最终发布的 `FOR UPDATE` 串行化，避免检查与提交之间
lease 换人。

### 7.2 Heartbeat

- Agent 执行期间以 lease 时长的三分之一周期运行后台 heartbeat；
- heartbeat 只按当前 owner/epoch 延长 `lease_expires_at`；
- 不增加 `state_version`，不写用户事件，不额外扣主动执行预算；
- 行更新失败说明 lease 已丢失或状态不可继续，当前执行必须在安全点停止，
  后续持久化写入由 fencing 拒绝。

### 7.3 工具与业务写入

工具操作开始、进入终态以及最终业务发布都执行同等 lease 校验。旧 worker 迟到
返回不得更新工具结果、checkpoint、`run_result`、消息或 handoff。

## 8. 恢复流程与提交顺序

固定顺序：

1. claim 新 lease；
2. 为 `DURABLE` run 创建或加载 `run_agent_execution`；
3. 固化并校验 `agent_execution_id`、`result_version`、输入摘要和图/状态版本；
4. 按以下规则恢复：
   - 没有执行记录：创建新执行，记录 `resume_count=0`；
   - `ACTIVE` 且无任何工具操作、无 checkpoint：允许首次启动；
   - `ACTIVE` 有工具操作但缺 checkpoint：`AGENT_CHECKPOINT_MISSING`；
   - checkpoint 版本或输入不匹配：`AGENT_CHECKPOINT_INCOMPATIBLE` /
     `AGENT_EXECUTION_IDENTITY_MISMATCH`；
   - `COMPLETED`：跳过图，直接重放业务发布；
5. 启动 heartbeat；
6. 从 checkpoint 恢复图；每个工具调用经过工具幂等执行器；
7. 节点完成时由 fenced saver 提交 checkpoint；
8. 图到达 END 并提交最终 checkpoint 后写 `COMPLETED`；
9. 在一个业务事务中发布结果、消息、handoff，并写 run 终态。

边界恢复行为：

| 中断位置 | 恢复行为 |
| --- | --- |
| 执行记录已建、首个工具前 | 安全首次启动 |
| 工具执行中 | 只读工具以新 lease 重试；写工具失败关闭 |
| 工具完成、checkpoint 前 | 复用 `SUCCEEDED/REJECTED/FAILED` 结果 |
| 模型返回、checkpoint 前 | 复用同一 `logical_call_id` 的已结算结果 |
| checkpoint 后、下一节点前 | 从下一节点恢复 |
| 最终 checkpoint 后、业务发布前 | 只重放业务发布 |
| 业务发布已提交 | run 已终态，不再恢复 |
| 旧 worker 迟到 | lease fencing 拒绝全部写入 |

## 9. 取消、Release 与终态

- 每个节点开始前、工具执行前和最终发布前都检查取消与 release 有效性；
- 用户取消优先，run 进入 `CANCELLED / CANCELLED_BY_USER`；
- release 撤销进入现有 `RELEASE_REVOKED` 失败语义；
- 即使 Agent 已得到最终模型结果，取消或撤销后也不得发布；
- 已完成 checkpoint 只保留到对应保留期结束，不转成用户可见结果。

## 10. 保留、删除与安全

- `run_agent_execution`、`run_tool_operation` 和派生 checkpoint thread 随 run
  清理：
  - `SUCCEEDED`：终态后 30 天删除；
  - `FAILED / EXPIRED / CANCELLED`：终态后 7 天删除；
- 账户删除按 `run_id` 找到全部 Agent thread 并清理执行记录、工具账本和官方
  checkpoint 表；
- 清理器不再只按 `thread_id=run_id` 查找；
- 工具结果属于私有执行数据，只进入 PostgreSQL 和官方 checkpoint blob；
- 日志、事件、轨迹和错误响应只包含稳定身份、摘要、错误码、计数与耗时；
- 不记录 Prompt、思维链、完整政策原文、健康原文或未脱敏用户原文。

## 11. 可观测性与 Agent 轨迹

- 真实 worker 接管时增加一次 `resume_count` 和 `last_resumed_at`；
- 只有真实接管才记录一条内部恢复 `PROGRESS` 事件，复用领取新 lease 产生的
  `state_version`；
- 该事件映射为 `agent-trajectory-v1` 的一条 `RECOVERY` 步骤；
- 正常无中断执行、heartbeat、工具结果复用和 `CALL_IN_PROGRESS` 退避不产生
  额外用户可见事件；
- 不向客户端暴露 checkpoint ID、lease owner 或内部 thread 名。

## 12. 稳定错误码

| 错误码 | 场景 |
| --- | --- |
| `AGENT_CHECKPOINT_MISSING` | 已有工具操作或执行进度，但 checkpoint 缺失/损坏 |
| `AGENT_CHECKPOINT_INCOMPATIBLE` | graph/state 版本与当前执行不兼容 |
| `AGENT_EXECUTION_IDENTITY_MISMATCH` | 输入摘要、release、父结果或身份不一致 |
| `AGENT_EXECUTION_MODE_INVALID` | 非 `DURABLE` run 试图进入持久化 Agent 路径 |
| `AGENT_EXECUTION_FENCED` | 内部 fencing 拒绝旧 lease、取消或非运行状态写入 |
| `AGENT_STATE_INVALID` | state/工具参数不是合法 JSON 或超出结构边界 |
| `TOOL_OPERATION_CONFLICT` | 同 operation ID 被绑定到不同请求 |
| `TOOL_OPERATION_PENDING_RECONCILIATION` | 写工具遗留不确定的执行状态 |
| `TOOL_OPERATION_MISSING` | 未登记开始状态就提交工具终态 |
| `TOOL_REGISTRATION_INVALID` | 工具未注册、缺版本或效果类别不允许 |
| `TOOL_RESULT_INVALID` | 工具结果类型、结构或大小不符合注册契约 |
| `EXECUTION_TIMEOUT` | 主动执行预算或恢复等待最终超限 |
| `CANCELLED_BY_USER` | 用户取消优先 |
| `RELEASE_REVOKED` | 绑定 release 被撤销 |

底层内部 fencing 拒绝可用于日志与测试，但不能作为用户可见错误文本；用户侧继续
使用现有通用失败/状态提示。

## 13. 兼容与实施顺序

实施顺序：

1. 迁移 `run.agent_execution_mode`、执行记录和工具操作账本；
2. 实现 JSON state codec、工具注册元数据和幂等执行器；
3. 实现官方 saver 的 fencing adapter、heartbeat 和退避调度；
4. 迁移 `ReportExplanationAgent`；
5. 迁移 `PolicyAnswerAgent`；
6. 接入恢复轨迹、保留、删除和旧路径兼容；
7. 完成 PostgreSQL 故障注入、并发和回归验证。

兼容要求：

- `agent_execution_mode IS NULL` 的历史 run 不追溯切换；
- 已有 `REPORT_EXPLAIN` / `READONLY_INQUIRY` release 与用户结果保持兼容；
- 旧 `plan_checkpoint` 仍是业务审计快照，不改变其职责；
- 未启用 `DURABLE` 的 run 不创建 Agent execution、工具账本或派生 thread。

## 14. 验收与测试接缝

- 状态编解码：JSON round-trip、禁止对象类型、版本冲突和输入摘要冲突；
- 工具注册：元数据完整性、效果类别、未注册拒绝和操作键唯一性；
- 工具账本：四态转换、结果复用、同键异请求冲突、只读重试与写工具失败关闭；
- LLM 恢复：同 `logical_call_id` 复用、`CALL_IN_PROGRESS` 退避、
  `RECONCILIATION_REQUIRED` 不重试；
- Lease：heartbeat、并发接管、旧 epoch 拒绝 checkpoint 与工具提交、
  cancel/release 优先；
- 崩溃注入：执行创建后、工具中、工具后 checkpoint 前、模型后 checkpoint 前、
  最终 checkpoint 后发布前、发布提交后；
- 数据库：真实 PostgreSQL + 官方 `AsyncPostgresSaver` 恢复；
- 兼容：升级前 RUNNING run 继续旧路径，新 run 使用 DURABLE；
- 保留/删除：30/7 天、CANCELLED、账户删除和派生 thread 清理；
- 轨迹：正常路径无额外步骤，真实接管有一次 `RECOVERY`，不泄漏 checkpoint ID。

测试使用确定性模型/工具替身和隔离 PostgreSQL，不要求真实模型调用。

## 15. 非目标

- 通用多 Agent 调度器或跨 run 记忆；
- 为任意外部系统提供通用 exactly-once；
- 自研 checkpoint 存储引擎；
- 新增用户可见 Agent 中断或新的澄清流程；
- 在恢复时重新规划或改变原模型计划；
- 改变报告解释、政策问答、候选、概率、资格或结果格式。

## 16. 实施记录

截至 2026-12-30，本契约已按 `#158`～`#162` 完成：

- `migrations/159_durable_agent_execution.sql` 提供执行模式、执行记录和工具操作
  账本；
- `agent_execution.py` / `agent_execution_store.py` 提供执行身份、JSON 契约、
  工具注册与状态仓库；
- `agent_checkpoint.py` 提供官方 `AsyncPostgresSaver` 的事务化 lease fencing、
  heartbeat 和 `CALL_IN_PROGRESS` 有界退避；
- `report_explain_durable.py` 实现报告解释五节点图，`policy_answer_durable.py`
  实现政策问答三节点图。确定性短路仍保留同名图节点，只条件跳过后继模型/工具
  阶段；
- 新建 `EXPLAIN_RESULT` / `POLICY_QA` run 写 `DURABLE`；升级前 `NULL` run
  继续使用原临时路径；
- 执行记录到达 `COMPLETED` 时发布重放只校验 run/release/lease 与取消状态，
  不再要求 execution 保持 `ACTIVE`，也不会重跑 Plan/Tools/Answer；
- 真实 worker 接管事件映射到 `agent-trajectory-v1` 的 `RECOVERY` 步骤；
- 数据保留与账户删除同时覆盖 `run_id` 和全部派生
  `agent:{agent_execution_id}` checkpoint thread。

运维排查与恢复约束见
[Durable Agent Execution Runbook](../durable-agent-execution-runbook.md)。
