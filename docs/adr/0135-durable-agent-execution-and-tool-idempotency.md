# ADR-0135：持久化 Agent 执行、工具幂等与 lease-fenced 恢复

## 状态

已采纳，2026-12-30。

## 背景

受控报告解释与政策问答已经使用 LangGraph 组织 Agent，但当前 Agent 图只在单个
worker 调用内运行，没有接入官方 checkpointer。worker 崩溃或租约到期后，新
worker 会从头重新规划、重新执行工具并再次调用模型。

LLM Gateway 已按 `logical_call_id` 保证语义调用幂等，现有工具也均为只读；但
工具结果、Agent 图进度和 worker 执行权尚未形成同一条可恢复链路。未来增加写
工具时，也不能用“重跑一次”冒充幂等。

## 决策

1. 为新建的 `POLICY_QA` 和 `EXPLAIN_RESULT` run 增加显式 `DURABLE` Agent
   执行模式。升级前已存在的 run 继续走旧临时图路径直到终态，不追溯切换。
2. 每次 Agent 执行创建一个 `run_agent_execution`，独占式固化
   `agent_execution_id`、`result_version`、图/状态版本和输入摘要。同一 run 与
   图类型最多一个 `ACTIVE` 执行实例；恢复复用同一实例和同一 checkpoint
   thread，不创建新运行或新结果版本。
3. 继续使用官方 `langgraph-checkpoint-postgres` 保存图进度。Agent 使用独立
   thread，不与画像图的 `thread_id=run_id` 混用；checkpoint state 使用版本化
   JSON 结构 `agent-state-v1`，不持久化 Python 对象图。
4. 新增 `run_tool_operation` 账本。工具操作键由服务端按
   `agent_execution_id + node_name + decision_round + 节点内调用序号` 生成，
   `request_hash` 绑定工具名、工具版本、规范化参数和 release。同键不同请求
   失败关闭。工具必须声明 `READ_ONLY`、`IDEMPOTENT_WRITE` 或
   `NON_IDEMPOTENT_WRITE`；未注册工具和不可幂等写工具不得进入 Agent。
5. 工具终态结果持久化到私有 PostgreSQL 表，恢复时复用；只有只读工具的
   `IN_PROGRESS` 遗留可在新 lease 下重试。模型调用继续使用 LLM Gateway 幂等，
   `logical_call_id` 改由 `agent_execution_id` 派生。
6. 官方 saver 外增加薄 fencing adapter。每次 checkpoint、pending write、
   工具状态变化和最终业务发布，都必须在同一 PostgreSQL 事务中锁定对应
   `run` 行并校验当前 `lease_owner + lease_epoch + state + cancel + release`。
   旧 worker 不得推进任何持久化状态。
7. Agent 执行期间运行 lease heartbeat，只延长租约，不增加 `state_version`、
   不消耗额外主动执行预算。`CALL_IN_PROGRESS` 通过释放 lease 并设置短退避
   到期时间恢复，不提前生成降级回答；`RECONCILIATION_REQUIRED /
   PARTIAL_UNKNOWN` 不重试供应商，只允许确定性兜底或失败关闭。
8. 用户取消和 release 撤销优先于已完成结果。最终 `run_result`、消息和 handoff
   仍由图外单一业务事务发布；图到达 END 后只允许重放该发布，不得重新执行
   Agent 或模型。
9. 仅真实 worker 接管记录内部恢复事件和 `agent-trajectory-v1` 的 `RECOVERY`
   步骤。不新增用户可见 interrupt，不向客户端暴露 LangGraph checkpoint ID。
10. `run_agent_execution`、`run_tool_operation` 和派生 checkpoint thread 随 run
    清理：成功 30 天，失败/过期/取消 7 天；账户删除立即关联清理。

## 后果

- worker 崩溃后，已完成的工具结果与模型调用可被恢复和复用，不再重复计费或
  改变 Agent 决策路径。
- checkpoint、工具账本和最终业务结果具有一致的 worker fencing，不会由旧
  epoch 回滚状态。
- 当前只读工具可以安全恢复；未来写工具必须显式证明幂等，系统不提供虚假的
  通用“恰好一次”承诺。
- 新增执行与工具表、lease heartbeat、退避调度和 fence 测试，复杂度高于简单
  “失败重跑”，但这是可恢复受控 Agent 的必需成本。
- 报告解释、政策问答、最终结果格式和用户交互不发生功能语义变化。

## 被否决的备选

- **继续在图外整段重跑 Agent：** 会重复规划、检索和模型调用，也无法支持写工具。
- **只靠 LLM Gateway 幂等：** 只能减少重复模型计费，不能保存图步骤和工具结果，
  也不能阻止旧 worker 覆盖新状态。
- **自研 checkpoint 表或复制官方 saver：** 与 ADR-0002 冲突，并再次承担并发、
  interrupt 与 pending write 正确性风险。
- **把每个工具拆成一个 LangGraph 节点：** 会改变现有“一次规划多个工具调用”
  的语义和循环上限结构；工具账本已经足以支持节点内逐调用恢复。
- **只在写入前检查 lease：** 检查与写入之间仍有 lease 换人的竞态；必须把校验
  与持久化提交放进同一 PostgreSQL 事务。
- **恢复时静默从零重跑：** 在已有工具结果或副作用时可能改变决策或重复执行；
  缺失或不兼容的 checkpoint 应失败关闭。
