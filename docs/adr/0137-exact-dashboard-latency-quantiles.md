# 0137 · Dashboard 延迟分位数使用持久化样本而非低样本直方图插值

- 状态：已接受（2026-12-31）
- 决策者：Francis
- 关联：ADR-0136、`docs/specs/runtime-observability.md`

## 背景

在线 Dashboard 的队列等待、主动执行和 Agent 节点 P95 原先从 Prometheus
histogram 桶插值得到。真实流程只有 5 个 run 或 3～4 个节点样本时，
`histogram_quantile()` 可能返回高于全部样本总和的明显失真值；多实例残留的
`llm_reconciliation_pending` gauge 也会被 `sum()` 重复计算。

这些数字用于人工验收和容量判断，需要与 PostgreSQL 权威事件一致，不能把
抽样窗口误差、低样本桶插值和进程残留解释成业务延迟。

## 决策

- Dashboard 的队列等待与主动执行 P50/P95/P99 改为读取 PostgreSQL：
  - 队列等待由 `run.created_at` 到首次 `RUNNING` 事件计算；
  - 主动执行累计同一 run 的全部 `RUNNING` 状态区间；
  - 使用 `percentile_cont` 对 5 分钟窗口的实际样本直接计算分位数。
- Durable Report Explanation 与 Policy Answer 图完成后，追加一条脱敏
  `PROGRESS` 事件 `agent_node_duration_samples`，只保存节点名、状态、耗时和
  完成时间；同一 `agent_execution_id` 重放不重复追加。Dashboard 的 Agent
  节点 P95 从该事件展开计算精确样本分位数。
- 待对账面板从 `llm_provider_attempt` 与 `llm_attempt_reconciliation` 重建
  当前及最近一小时待对账数量，不再对多实例 `llm_reconciliation_pending`
  gauge 求和。
- 对预算拒绝和 worker 接管等首次出现即已有计数值的 counter，记录
  `*_series_start_time_seconds`；Dashboard 在序列首次出现于窗口内时使用当前
  counter，跨过窗口起点后使用 `increase`，并用 `or on()` 避免真实序列与
  零值兜底线同时出现。
- Prometheus histogram 与 gauge 继续保留，用于实时告警和外部观测工具；其
  近似分位数不作为 Dashboard 精确验收值。无事件的 counter 面板显式显示 0。

## 理由与权衡

- Dashboard 数值可由持久化账本直接复算，低样本、进程重启和多实例不会改变结果；
- Agent 节点样本只增加一条低基数、脱敏的事件记录，不引入新的数据库表；
- 成本是观测事件随 run 保留策略一起保留；若后续样本规模显著增长，再评估
  独立时序表或分析型后端，不在首版提前增加存储复杂度。

## 被否决的备选

- 继续用 `histogram_quantile`：在 3～5 个样本时仍可能得到物理上不可能的结果；
- 仅把面板改成“近似”：用户仍无法依据该数字判断真实流程耗时；
- 对多实例待对账 gauge 做 `sum`：每个实例已经上报数据库全局总数，求和必然
  重复；
- 把 Agent 节点原始耗时写入日志：不可结构化查询，也难以按窗口计算分位数。
