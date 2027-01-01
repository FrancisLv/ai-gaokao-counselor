# Runtime Observability Contract

| 项 | 内容 |
| --- | --- |
| 版本 | v0.1 |
| 状态 | 已实施；已完成本地故障演练并通过正式验收（2026-12-31，Francis） |
| 上游 | [PRD v1.3](../prd.md)、[ADR-0136](../adr/0136-opentelemetry-runtime-observability.md)、[ADR-0137](../adr/0137-exact-dashboard-latency-quantiles.md) |
| 关联 | [Run Lifecycle Contract](./run-lifecycle.md)、[Durable Agent Execution Contract](./durable-agent-execution.md)、[Controlled Readonly Inquiry Agent Contract](./readonly-inquiry-agent.md)、[Security and Retention Contract](./security-retention-contract.md) |

## 1. 目标与边界

本契约给 `gateway → orchestrator → { algo, llm-gateway } → publish`
增加可复现的在线可观测性：

- 一个请求的 HTTP/gRPC 调用、run 生命周期、Agent 节点、工具、模型调用/provider
  attempt 和发布事务进入同一逻辑 Trace；
- Prometheus 暴露稳定、低基数的运行指标；
- 本地可通过 Collector、Jaeger、Prometheus 和 Grafana 查看 Trace 与 Dashboard；
- worker 接管、旧 lease 拒绝、模型降级和待对账可以从观测面定位；
- 观测失败不影响业务状态、费用、发布或用户结果。

不在 v1 范围内：

- 独立日志平台或日志全文检索；
- 把 Prompt、模型回答、健康原文或完整政策正文写入 Trace；
- 用运行时 Trace 替代不可变 `agent-trajectory-v1`、EvalRun 或发布签核；
- 全站 APM、浏览器 RUM、自动告警值班或商业 SLA；
- 把 Langfuse 作为必选运行时依赖。

## 2. 术语与身份

### 2.1 运行 Trace 与 Agent 轨迹

- **运行 Trace（run trace）**：OpenTelemetry 生成的分布式执行链路，用于在线
  排障、延迟分析、费用/失败定位和演示。允许按环境采样，后端保留期独立于业务
  结果保留期。
- **Agent 轨迹（agent trajectory）**：评测器从权威事件和账本重建的
  `agent-trajectory-v1` 不可变语义快照，用于断言、基线 diff 和发布门禁。

两者通过 `trace_id` 关联，但运行 Trace 不是质量签核依据；Agent 轨迹也不承担
收集数据库/队列/网络 Span 的职责。

### 2.2 Trace 上下文

- 使用 W3C Trace Context：`traceparent`、`tracestate`；
- `trace_id` 是 32 位小写十六进制，Span ID 是 16 位小写十六进制；
- `common.v1.Trace` 保留业务语义，不把其中的 `trace_id/session_id` 直接定义
  为 OTel parent；
- 用户问题、Prompt、模型回答、健康明细和工具原始参数都不属于 Trace 身份。

### 2.3 异步 run 身份

`run_id` 与 OTel `trace_id` 是不同概念：

```text
trace_id
  └─ run_id
       └─ lease_epoch / worker attempt
            └─ agent_execution_id（适用时）
```

为了让 `SubmitRun` 返回后异步 worker 仍处于同一 Trace，run 创建时必须固化最小
OTel 上下文：

```text
run.otel_trace_id                 CHAR(32) NULL
run.otel_root_span_id             CHAR(16) NULL
run.otel_last_attempt_span_id     CHAR(16) NULL
run.otel_trace_sampled            BOOLEAN NULL
```

- 历史 run 保持 `NULL`；新 run 在创建时从入站 W3C context 取得，缺失时由
  orchestrator 创建根 Span；
- worker attempt 以 `otel_root_span_id` 为远端父上下文，并把本次 attempt span
  写入 `otel_last_attempt_span_id`；
- 接管 worker 以相同 `trace_id` 创建新 attempt，并以 Span Link 指向上一
  attempt；
- 这些字段只更新观测元数据，不改变 `state_version`、业务结果或公开 API；
- `otel_last_attempt_span_id` 的写入必须受当前 lease owner/epoch fencing
  保护，旧 worker 不能覆盖；
- 持久化失败不得让当前 run 失败，但必须影响本次 Trace 的完整性并可按配置记录。

## 3. 上下文传播

### 3.1 服务边界

- Gateway 入站 HTTP 提取 W3C context；没有时创建根 Span；
- Gateway 到 Orchestrator、Orchestrator 到 Algo/LLM Gateway 的 gRPC 客户端
  自动注入 W3C context；
- Go gRPC server 与 Python gRPC server 提取上下文并创建 server Span；
- 同步请求中所有子调用自然继承当前 Span；
- 异步 run 中从持久化字段重建远端父上下文；
- 出站 provider 调用不得把未经脱敏的请求正文写入 trace attribute；
- `common.v1.Trace` 继续透传业务关联，不产生第二套 OTel parent 逻辑。

### 3.2 传播失败

- 缺失入站 context 时创建新 trace，不拒绝业务请求；
- 无效 `traceparent` 被忽略并创建新 trace；
- 服务间传播失败时保留本地 Span，不改变业务错误；
- 不使用应用级 `run_id` 伪造 W3C `traceparent`。

## 4. Span 契约

### 4.1 必埋点

| 边界 | Span | 说明 |
| --- | --- | --- |
| Gateway HTTP | `http.server.request` | 入站请求、route、status、耗时 |
| Gateway → Orchestrator | `rpc.client` / `rpc.server` | RPC method、状态和耗时 |
| Orchestrator | `run.submit` | 创建 run、receipt 和初始事件 |
| Orchestrator | `run.claim` | 获取租约；记录 lease epoch、是否接管 |
| Orchestrator | `run.process` | 一次 worker 处理区间 |
| Orchestrator | `run.recover` | 真实 worker 接管；以 Span Link 关联上一 attempt；本次 `run.process` 作为其子 Span |
| Orchestrator | `run.publish` | `run_result`、消息、handoff 和 run 终态事务 |
| 受控 Agent | `agent.node` | `prepare/plan/execute_tools/compose_answer/finalize` |
| 受控 Agent | `agent.tool` | 工具名、状态、耗时；参数只记录脱敏摘要 |
| 受控 Agent | `agent.model_call` | 角色、逻辑调用 ID 摘要、状态、耗时 |
| 政策回答 | `policy.answer` | 回答模式、路由版本、政策范围与稳定原因；不含问题或政策正文 |
| Algo | `algo.rpc` | RPC method、状态和耗时 |
| LLM Gateway | `llm.logical_call` | 逻辑调用、缓存/重放、预算和状态 |
| LLM Gateway | `llm.provider_attempt` | provider/model、attempt 序号、状态、耗时 |
| LLM Provider | `llm.provider.request` | 仅保存模型与安全的 usage/状态，不保存原文 |

### 4.2 Span 状态与属性

- Span 成功只使用 `OK`；失败使用 `ERROR` 并写稳定错误码；
- 错误文本只记录稳定原因，不记录堆栈、SQL 或 provider 原文；
- 允许属性：
  - `run_id`、`session_id`（仅 Trace，不作为指标 label）；
  - `task_kind`、`stage`、`graph_name`、`node_name`；
  - `lease_epoch`、`resume_count`、`recovery_reason`；
  - `tool_name`、`tool_effect_class`、`tool_status`；
  - `candidate_ref`、`evidence_id`；
  - `model_role`、`model_id`、`provider`、`attempt_no`；
  - `input_tokens`、`output_tokens`、`cost_micro_cny`；
  - `degraded`、`degradation_reason`、`stable_error_code`；
  - `routing_version`、`answer_mode`、`policy_scope_kind`、`reason_code`；
- 禁止属性：
  - Prompt、系统消息、用户原文、模型完整回答；
  - 健康、体检、色觉等原始画像内容；
  - 完整招生章程正文、完整工具结果；
  - API key、DSN、token、Cookie、签名；
  - checkpoint ID、checkpoint thread、lease owner。

工具参数必须复用 `agent-trajectory-v1` 的脱敏与摘要函数，禁止为 OTel 另写
一套更宽松的参数记录规则。

## 5. Metrics 契约

### 5.1 指标清单

| 指标 | 类型 | 标签 | 说明 |
| --- | --- | --- | --- |
| `run_submitted_total` | Counter | `task_kind` | 受理 run 数 |
| `run_terminal_total` | Counter | `task_kind,state,terminal_reason` | 终态分布 |
| `run_queue_wait_seconds` | Histogram | `task_kind` | QUEUED 到首次 claim |
| `run_active_execution_seconds` | Histogram | `task_kind,state` | 活跃执行耗时，不含 HITL |
| `agent_node_duration_seconds` | Histogram | `graph_name,node_name,status` | Agent 节点耗时 |
| `agent_tool_calls_total` | Counter | `tool_name,effect_class,status` | 工具调用与终态 |
| `agent_model_calls_total` | Counter | `model_role,model_id,status` | Agent 模型逻辑调用 |
| `agent_recovery_total` | Counter | `graph_name,reason` | 真实 worker 接管 |
| `agent_recovery_series_start_time_seconds` | Gauge | `graph_name,reason` | 恢复 counter 某标签序列首次被观测的时间 |
| `agent_degraded_total` | Counter | `task_kind,reason` | Agent 降级结果 |
| `llm_provider_attempts_total` | Counter | `model_role,model_id,provider,status` | 供应商 attempt |
| `llm_provider_cost_micro_cny_total` | Counter | `model_role,model_id,provider` | 已结算费用（`CNY_MICRO`） |
| `llm_provider_tokens_total` | Counter | `model_role,model_id,provider,direction` | 已结算输入/输出 token |
| `llm_budget_rejections_total` | Counter | `reason` | 预算拒绝和耗尽 |
| `gateway_rate_limit_rejections_total` | Counter | `endpoint_class,reason` | Gateway 限流、容量和限流依赖拒绝 |
| `run_queue_rejections_total` | Counter | `task_kind,reason` | Orchestrator 全站队列或单账号活跃上限拒绝 |
| `llm_runtime_gate_rejections_total` | Counter | `gate,reason` | 紧急停止、模型并发或熔断拒绝 |
| `llm_provider_inflight_requests` | Gauge | `model_role,provider,model_id` | 当前 provider 在途请求数 |
| `llm_provider_circuit_state` | Gauge | `provider,model_id` | 当前共享熔断状态：0 CLOSED、1 HALF_OPEN、2 OPEN |
| `llm_budget_rejections_series_start_time_seconds` | Gauge | `reason` | 预算拒绝 counter 某标签序列首次被观测的时间 |
| `llm_reconciliation_pending` | Gauge | `reason` | 待对账数量 |
| `eligibility_gate_results_total` | Counter | `task_kind,status` | 每次资格门禁的真实结果；有效状态为 `COMPLETE/PARTIAL/BLOCKED`，`ERROR/UNKNOWN` 仅用于无效或不可用结果 |
| `policy_answer_total` | Counter | `answer_mode,status` | 政策回答的模式与结果状态；模式只允许 `DETERMINISTIC/LLM_ASSISTED/DETERMINISTIC_FALLBACK` |
| `run_queue_wait_series_start_time_seconds` | Gauge | `task_kind` | 队列等待 histogram 某标签序列首次被观测的时间 |
| `run_active_execution_series_start_time_seconds` | Gauge | `task_kind,state` | 主动执行 histogram 某标签序列首次被观测的时间 |
| `agent_node_duration_series_start_time_seconds` | Gauge | `graph_name,node_name,status` | Agent 节点 histogram 某标签序列首次被观测的时间 |

### 5.2 基数与更新规则

- 指标标签只接受封闭枚举；未知值统一归一为 `other`；
- 禁止在指标 label 中使用：
  - `run_id`、`session_id`、`principal_id`、`agent_execution_id`；
  - `result_version`、`parent_result_version`；
  - 原始错误消息、query、Prompt、模型名自由文本或文件路径；
- 费用只在 LLM Gateway 完成结算时累加一次；预算预占、缓存 replay 和重试不得
  重复计入；
- attempt、工具、恢复指标按实际发生次数累加；
- `llm_reconciliation_pending` 表示单个实例从数据库读取的全局快照，不是本实例
  局部计数；多实例查询不得直接 `sum`，Dashboard 使用 PostgreSQL 历史账本，
  外部 PromQL 至少应使用 `max by (reason)`；
- 指标更新不能等待数据库或 Collector，必须有超时和有界内存；
- Histogram bucket 使用秒，Go 与 Python 必须保持同一组有序、无重复边界；
  至少覆盖 0.1 到 600 秒并包含无穷大桶。耗时类指标需对亚秒、多秒和分钟级
  run 均有细分桶，避免 P95 长期落在过宽区间；
- Collector 的 Prometheus exporter 必须把 `metric_expiration` 设为至少
  `168h`，避免服务空闲后既有 counter/histogram 序列被删除，导致窗口起点
  丢失。长时间空闲后若序列仍不存在，窗口查询必须显示 0/无数据，不得用当前
  生命周期累计值代替窗口增量。

## 6. Dashboard 契约

首版 Grafana Dashboard 至少包含：

1. 最近 1 小时/24 小时 run 总数、成功率和失败原因；
2. 队列等待和主动执行 P50/P95/P99；
3. 模型调用、provider attempt、超时、预算拒绝和待对账；
4. token 与费用趋势；
5. 工具调用次数、失败率与效果类别；
6. worker 接管/恢复次数；
7. 资格 `UNKNOWN`、规则门禁拒绝和非法输出拦截；
8. 最近失败/慢请求列表，可通过 `trace_id` 打开 Jaeger Trace。
9. 全站日预算使用率、账号额度账户数、Gateway 限流拒绝和模型运行时闸门拒绝。
10. 政策回答模式分布，区分确定性直答、模型增强和真实回退。

Dashboard 的业务计数与结果以 PostgreSQL 权威账本为准，通过独立的
`application-postgres` 数据源读取；这些面板不得用 Prometheus counter 外推
冒充精确次数。覆盖 Run 总数/成功率/状态/失败原因、Provider attempt、Agent
模型逻辑调用、token、费用、工具调用、资格门禁结果、政策回答模式和 Agent 降级。资格门禁
结果同步持久化到 `run_eligibility_gate_result`；部署环境应通过
`GRAFANA_POSTGRES_*` 注入专用只读账号。
业务趋势面板必须先按 1 分钟生成评估时间点，再为每个时间点计算完整滚动窗口
总数（5 分钟、30 分钟或 1 小时），不能只返回“当前分钟发生了什么”。例如
Agent 工具调用在 14:26 与 14:29 各发生一次时，14:30 的 5 分钟窗口应显示
累计 2 次，而不是因跨分钟各显示 1 次。

Prometheus 继续暴露耗时 histogram、预算拒绝、worker 接管和待对账 gauge，
供实时告警及外部观测工具消费；这些 histogram 分位数是桶内近似值，不作为
Dashboard 的精确 SLO 数字。

Dashboard 的延迟分布以 PostgreSQL 中的实际样本为准：

- 队列等待使用 `run.created_at` 到该 run 首次进入 `RUNNING` 的事件时间；
- 主动执行累计同一 run 全部 `RUNNING` 状态区间，不含排队和 `WAITING_HITL`；
- Durable Report Explanation 与 Policy Answer 图完成后，为本次
  `agent_execution_id` 追加一条脱敏 `PROGRESS`
  `agent_node_duration_samples` 事件，记录节点名、状态、耗时和完成时间；
  同一执行重放不得重复追加；
- P50/P95/P99 使用 PostgreSQL `percentile_cont` 计算 5 分钟滚动窗口的精确样本
  分位数，不再由低样本 histogram 桶插值；
- 待对账数量使用 `llm_provider_attempt` 当前 `PENDING_RECONCILIATION` 与
  `llm_attempt_reconciliation` 的已解决时间重建小时区间，不能对多个进程重复
  上报的全局 gauge 求和；
- 预算拒绝和 worker 接管等事件计数在无事件时显式显示 `0`，不把“无采集序列”
  与“真实零值”混为一谈；counter 系列首次出现时没有零基线，因此必须记录
  `*_series_start_time_seconds`：序列在窗口内首次出现时使用当前 counter，
  已跨过窗口起点时才使用 `increase`。counter 与系列起点必须按
  `service_instance_id` 绑定，避免已退出进程的陈旧 counter 被当前进程的起点
  带入汇总。兜底表达式必须使用 `or on()`，避免真实序列存在时仍同时显示
  “无拒绝/无接管”的静态零线。

顶部 stat 面板只展示最终数值，不展示迷你趋势图或重复查询标签。成功率按
0–100 的值域显式着色；队列等待和主动执行 P95 必须说明统计窗口和精确样本
来源。`run_active_execution_seconds` Prometheus 指标仍按同一 run 先前已消费
额度与当前活跃阶段累计，等待 HITL、排队和退避时间不计入。
`LLM Provider Attempts`、`Agent 模型逻辑调用`、延迟分位数与待对账数量直接按
PostgreSQL 权威账本或持久化事件统计，不再从 counter/gauge 多实例结果估算。
“政策回答模式”面板从 `run_result.payload.answer_mode` 或
`policy_answer_routing.answer_mode` 读取精确历史结果；`policy_answer_total`
保留给 Prometheus 实时聚合与外部告警，不用于精确历史总数。

## 7. 隐私、采样与保留

- 本地和演示环境默认 100% Trace 采样；
- 其他环境通过标准 `OTEL_TRACES_SAMPLER` / `OTEL_TRACES_SAMPLER_ARG`
  配置；代码不硬编码生产比例；
- Metrics 不做样本采样，按指标聚合；
- Collector、Jaeger、Prometheus、Grafana 均按部署环境显式配置；
- Trace 中的 `run_id/session_id` 是内部关联属性，不进入用户响应；
- 账户删除和保留清理不依赖外部观测后端；观测后端不得成为用户数据恢复源；
- 日志、Trace、Metrics 和 `agent-trajectory-v1` 各自遵守同一数据分类与脱敏
  规则；
- 启用 Langfuse 时使用单独的 Collector Exporter 和最小权限凭据，默认关闭；
  Langfuse 中也不得出现被本契约禁止的正文或敏感字段。

## 8. 导出与不可用行为

- 使用 OTLP 推送到 Collector，服务端不直接依赖 Jaeger、Prometheus 或 Langfuse；
- Batch Span Processor 必须有有界队列、导出超时和优雅关闭；
- Collector 不可达、TLS 失败或导出超时时：
  - 记录本地脱敏错误日志；
  - 丢弃或按配置重试 telemetry，不阻塞请求；
  - 不改变 run 状态、费用、工具结果、发布事务或用户响应；
- 应用关闭时在限定时间内 flush，但不得无限期等待 Collector；
- 单元测试默认禁用真实 OTLP 导出，使用内存 exporter；真实后端只在集成验收时
  启动。

## 9. 部署拓扑

v1 使用以下本地拓扑：

```text
Gateway / Orchestrator / Algo / LLM Gateway
                  │ OTLP
                  ▼
          otel-collector
           ├── traces  → Jaeger
           └── metrics → Prometheus → Grafana
                                 ↗
           Application PostgreSQL（业务计数账本）

可选、默认关闭：
          └── traces  → Langfuse OTLP endpoint
```

要求：

- 固定 Collector/Jaeger/Prometheus/Grafana 镜像版本，不使用 `latest`；
- 通过 `deploy/docker-compose.yml` 和观测 overlay 或 profile 启动，不破坏现有
  单服务启动方式；
- `OTEL_EXPORTER_OTLP_ENDPOINT`、`OTEL_SERVICE_NAME`、
  `OTEL_TRACES_SAMPLER`、`OTEL_SDK_DISABLED` 由环境配置；
- Grafana 的 `application-postgres` 数据源通过 `GRAFANA_POSTGRES_*`
  环境变量配置，部署环境应提供只读数据库账号；未配置时使用 Compose
  本地开发默认值；
- Jaeger all-in-one 作为首版 Trace 查看后端；切换 Tempo 时只改 Collector
  exporter；
- Langfuse 使用独立可选 profile/配置，不是默认启动或 release 验收依赖。

## 10. 验证与验收

### 10.1 自动化

- Go 与 Python 使用内存 exporter 验证：
  - W3C `traceparent` 提取/注入；
  - gRPC server/client 同一 trace；
  - HTTP 无效/缺失 context 安全降级；
  - 优雅关闭 flush；
- 真实 PostgreSQL + 官方 `AsyncPostgresSaver` 恢复测试验证：
  - claim、执行、接管使用同一逻辑 trace；
  - 接管 Span 包含指向上一 attempt 的 Link；
  - 旧 lease epoch 不覆盖 `otel_last_attempt_span_id`；
- 指标测试验证：
  - 所有 label 来自封闭枚举；
  - 无 `run_id/session_id/principal_id` 标签；
  - 费用只在结算时累加一次；
  - Collector 不可用不改变业务结果；
- 隐私测试扫描所有 span attributes、attributes 事件和日志，确认不含 Prompt、
  回答、健康原文、完整政策正文、密钥或内部 checkpoint/lease 身份；
- Dashboard JSON 可被 Grafana provisioning 校验；关键 PromQL 在固定指标输入
  下输出预期结果。

### 10.2 端到端验收

在隔离 PostgreSQL 和确定性模型/retriever 替身下发起一次
`EXPLAIN_RESULT` 或 `POLICY_QA`，必须能从同一个 `trace_id` 看到：

```text
Gateway HTTP
→ Orchestrator SubmitRun / claim
→ 受控 Agent prepare / plan / tools / compose / finalize
→ LLM Gateway logical call / provider attempt
→ run publish
```

故障场景至少验证：

- 模型超时或 Schema 失败：Span 为 ERROR，错误码稳定，Dashboard 降级率增加；
- 预算耗尽：不产生 provider attempt 计数，预算拒绝计数增加；
- `CALL_IN_PROGRESS`：没有额外恢复事件；后续领取仍可关联原逻辑 Trace；
- worker 崩溃后接管：出现 `run.recover`，Span Link 指向上一 attempt；
- 取消/release 撤销优先：发布 Span 不存在，终态指标归入 CANCELLED/RELEASE_REVOKED；
- Collector 停止：run 仍成功/失败于原业务结果，业务不报观测错误。

验收不要求真实付费模型调用，也不修改 active release。

## 11. 实施拆分

1. **OTel 基础与传播**
   - Go/Python Provider、W3C propagation、gRPC/HTTP instrumentation、run 字段
     和 Collector。
2. **核心 Span 与 Metrics**
   - RunLifecycle、Agent、Algo、LLMGW、provider attempt、publish。
3. **本地观测栈与 Dashboard**
   - Jaeger、Prometheus、Grafana、provisioning、Dashboard JSON。
4. **隐私、故障回归与 Runbook**
   - 脱敏测试、Collector 不可用、恢复 Span Link、演示步骤和 Langfuse 可选配置。

### 11.1 实施落点

- 基础初始化与传播：`internal/pkg/obs/`、`services/orchestrator/app/observability.py`；
- Run/Agent/LLM 埋点与指标：`services/orchestrator/app/observability_metrics.py`、
  `internal/pkg/obs/metrics.go`、`internal/llmgw/observability.go`、
  `internal/algo/service/observability.go`；
- 本地栈：`deploy/docker-compose.observability.yml` 与
  `deploy/observability/`；
- 隐私、故障隔离与确定性端到端回归：
  `test_observability_privacy.py`、`test_observability_resilience.py`、
  `test_observability_e2e.py`；
- 启动、排障与故障演练：[Runtime Observability Runbook](../runtime-observability-runbook.md)。

## 12. 验收记录

| 项 | 内容 |
| --- | --- |
| 验收结论 | 通过 |
| 验收日期 | 2026-12-31 |
| 验收人 | Francis |
| 已验收实现 | `b9eb2e20bc0c83611f0c506a4470d11bff6baab5` |
| 验收范围 | 本契约 §10.1 自动化门禁与 §10.2 端到端、故障隔离和隐私边界 |

六步人工验收结果：

1. Grafana Dashboard version 19，共 20 个面板；实际数据与 PostgreSQL／
   Prometheus 权威账本逐项一致，进程级 counter 与 series start 按
   `service_instance_id` 隔离；
2. OTel 探针贯通 Collector、Jaeger 和 Prometheus，Trace 与 Metric 均可见；
3. 业务流程在 Jaeger 中以同一 `trace_id` 覆盖 Gateway、Orchestrator、Algo、
   LLM Gateway、受控 Agent、工具、模型和发布事务；`run.process` 包裹
   `run.claim`、Agent 调用和 `run.publish`；
4. Prometheus 指标名称、低基数标签和 Histogram 桶满足契约，未发现用户身份、
   正文或内部 checkpoint/lease 标签；
5. 最近 50 条业务 Trace、1450 个 Span 的隐私扫描无禁止字段、用户问题、
   模型回答、健康原文、密钥或内部身份泄露；
6. Collector 停止时有界探针快速失败并正常退出，业务服务和 exporter 故障
   回归不受影响；恢复后 Trace 与 Metric 重新上报；
7. `make obs-check compose-check`、`make build`、`make check test`、
   `make py-check py-test` 全部通过；PostgreSQL 可观测性组合回归 18 项、
   run 可观测性 4 项、LLM Gateway 可观测性集成 2 项全部通过。
