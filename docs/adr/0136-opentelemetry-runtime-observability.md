# ADR-0136：运行时可观测性采用 OpenTelemetry 作为厂商中立契约

## 状态

已采纳，2026-12-30。

## 背景

系统已经具备持久 run、Agent checkpoint、工具幂等账本、LLM 预算与调用账本、
不可变 Agent 轨迹评测和发布门禁，但 Go 与 Python 服务之间还没有贯通的在线
Trace，也没有面向运行状态的 Prometheus 指标和统一 Dashboard。出现慢请求、
模型降级、worker 接管或发布失败时，只能分别查询 `run_event`、应用日志和 LLM
账本。

Langfuse 可以提供 LLM/Agent 专属 Trace UI，并且支持接收 OTLP；但项目已经有
自己的 `agent-trajectory-v1`、不可变 EvalRun、费用账本和发布签核。把 Langfuse
作为业务依赖或权威数据源，会重复这些能力，并引入额外的数据复制、自托管组件和
厂商耦合。

## 决策

1. OpenTelemetry 是运行时 Trace 和 Metrics 的唯一标准契约。业务代码只依赖
   OpenTelemetry API/SDK，不依赖 Langfuse SDK。
2. HTTP 和 gRPC 使用 W3C `traceparent` / `tracestate` 传播上下文。现有
   `common.v1.Trace` 继续表达 `run_id/session_id/node` 等业务关联，不充当
   OTel 父 span。
3. 异步 run 在创建时固化最小 OTel trace context，使 Gateway、Orchestrator、
   Algo、LLM Gateway 和后续 worker 恢复落在同一逻辑 Trace 中。worker 接管
   使用 Span Link 关联上一执行尝试，不构造虚假的未中断长 Span。
4. 在线 OTel Trace 只用于运行排障和演示；`agent-trajectory-v1` 继续作为不可变
   的语义评测与发布证据。两者可以通过 `trace_id` 关联，但不能互相替代。
5. 首版本地观测栈采用 OpenTelemetry Collector + Jaeger all-in-one +
   Prometheus + Grafana；Jaeger 的选择优先降低本地启动复杂度。之后切换到
   Tempo 等其他后端只修改 Collector 配置，不修改业务埋点。
6. Langfuse 仅作为 Collector 的可选 OTLP Exporter，默认关闭。启用时不得发送
   Prompt、完整回答、健康原文或敏感画像；Langfuse 也不是发布门禁或质量指标的
   权威来源。
7. Trace 与 Metrics 必须遵守隐私和基数边界：不记录敏感原文，不把 `run_id`、
   `session_id`、`principal_id` 等唯一身份作为 Prometheus label。Collector
   不可用时采用有界异步导出，不能阻塞业务或改变 run 终态。

## 被否决的备选

- **把 Langfuse 作为必需依赖：** 会增加自托管组件和厂商耦合，并与现有 Agent
  轨迹、费用账本及 EvalRun 重复；需要 LLM 专属 UI 时可以后接。
- **只扩展自有数据库事件表：** 可以改善查询，但无法提供标准的跨 Go/Python/
  provider 调用树、延迟分布和通用可观测后端生态。
- **用 Agent 轨迹代替运行时 Trace：** Agent 轨迹是不可变评测快照，生产 run
  不保存永久轨迹，也不覆盖数据库、队列、租约和发布事务的实时排障。
- **在业务代码中直接接入 Langfuse：** 会把展示后端变成核心依赖；Collector
  fan-out 已经可以在不修改服务的情况下增加或移除后端。

## 后果

- 服务保持厂商中立，Trace 后端和 Langfuse 可以按部署环境替换。
- 异步 Agent 恢复可以被观察和解释，但不会把 checkpoint 或 lease 内部身份暴露
  到客户端。
- 首版需要增加跨语言埋点、Collector 配置、指标导出、Dashboard 和脱敏回归，
  但不引入完整 APM、独立日志平台或强制 Langfuse 部署。
- 运行时 Trace 与离线 Agent 轨迹各自保持权威边界，避免“有 Trace 就等于质量
  已签核”的错误结论。
