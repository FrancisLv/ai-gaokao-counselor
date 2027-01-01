# 运行时可观测性 Runbook

本文对应 [Runtime Observability Contract](./specs/runtime-observability.md)，用于本地启动、
验收、故障定位和故障演练。它是排障入口，不是业务结果、费用或发布签核的权威来源。

## 1. 本地入口

观测 overlay 是可选能力，默认 `make up` 不启动观测组件。

| 组件 | 地址 | 用途 |
| --- | --- | --- |
| Jaeger | <http://localhost:16686> | 查询跨服务 Trace |
| Prometheus | <http://localhost:9090> | 查询指标与指标采集状态 |
| Grafana | <http://localhost:3000> | 查看 AI 可靠性 Dashboard |
| Collector health | <http://localhost:13133> | Collector 健康检查 |
| Collector metrics | <http://localhost:8889/metrics> | 查看转入 Prometheus 前的指标 |
| OTLP gRPC | `http://localhost:4317` | 服务上报 Trace/Metrics |
| OTLP HTTP | `http://localhost:4318` | 备用 OTLP 接收入口 |

Grafana 默认使用 `admin / admin`。该默认值仅用于本地，非本地环境必须通过
`GRAFANA_ADMIN_USER`、`GRAFANA_ADMIN_PASSWORD` 覆盖。Dashboard 自动加载，UID 为
`ai-gaokao-runtime-reliability`，数据源 UID 为 `prometheus`、`jaeger` 和
`application-postgres`。

## 2. 启动、关闭与配置校验

```bash
PY=/Users/francis/miniconda3/envs/ai-gaokao-counselor/bin/python3
make obs-check
make obs-up
```

`obs-up` 启动业务全栈以及 Collector、Jaeger、Prometheus、Grafana。停止时使用：

```bash
make obs-down
```

如果本机业务服务已经由 launchd 或其他进程管理器运行，不要同时用 `obs-up`
启动另一套占用相同端口的服务。应先停掉旧进程，或将同一组 `OTEL_*` 环境变量
注入现有服务后重启；前端本身不需要 OTel 配置。当前仓库的自动化验收不依赖
Docker 基础设施镜像，也不要求每个业务服务都由 Compose 启动。

只查看观测组件日志：

```bash
make obs-logs
```

首次启动后等待约 15 秒，让 Prometheus 完成第一轮 scrape。

## 3. 启动验证

发送一次无业务数据、无用户正文的 Trace 和 Metric 探针：

```bash
make obs-smoke
```

成功输出应包含：

```json
{
  "delivery_confirmed": true,
  "trace_exported": true,
  "metrics_exported": true
}
```

脚本输出的 `trace_id` 可用于 Jaeger 搜索。也可做以下检查：

1. Jaeger 的 service 下拉框出现 `svc-observability-smoke`，并能查到
   `observability.stack.smoke`。
2. <http://localhost:8889/metrics> 出现
   `observability_smoke_probes_total`。
3. Prometheus 查询 `sum(observability_smoke_probes_total)` 返回大于零。
4. Grafana 打开“AI 运行时可靠性与可观测性”Dashboard，无数据源报错。

## 4. 采样与关闭开关

本地默认 100% 采样。可通过标准 OpenTelemetry 环境变量调整：

```bash
OTEL_TRACES_SAMPLER=parentbased_traceidratio
OTEL_TRACES_SAMPLER_ARG=0.2
```

- 支持 `always_on`、`always_off`、`traceidratio`、
  `parentbased_traceidratio`、`parentbased_always_off`。
- 采样只作用于 Trace；Prometheus 指标仍按聚合结果上报。
- `OTEL_SDK_DISABLED=true` 可同时关闭 Trace 与 Metrics 的 SDK 上报。服务业务仍可运行。
- `OTEL_EXPORTER_OTLP_ENDPOINT` 为空时，服务保持 no-op，不依赖 Collector。

修改环境变量后，需要重建或重启对应服务容器使配置生效。

## 5. 三类常见故障定位

### 5.1 用户请求成功，但 Jaeger 没有 Trace

按以下顺序检查：

1. 确认服务实际连接了 Collector：
   `OTEL_EXPORTER_OTLP_ENDPOINT` 应为容器内地址 `http://otel-collector:4317`，
   不应写成容器无法访问的 `localhost`。
2. 检查 Collector 健康：

   ```bash
   curl -fsS http://localhost:13133/
   ```

3. 运行 `make obs-smoke`。探针失败时先看 Collector 是否运行、镜像配置是否可解析：

   ```bash
   make obs-logs
   ```

4. 探针成功但业务 Trace 缺失时，确认日志没有持续出现 SDK 初始化失败，且
   `OTEL_SDK_DISABLED` 不是 `true`。
5. 检查采样配置是否把该 trace 丢弃。
6. 对异步 run，查询数据库中固化的 Trace 身份：

   ```sql
   SELECT run_id,
          task_kind,
          state,
          stage,
          lease_owner,
          lease_epoch,
          otel_trace_id,
          otel_root_span_id,
          otel_last_attempt_span_id,
          otel_trace_sampled
   FROM run
   WHERE run_id = '<run_id>';
   ```

   新 run 的三个 OTel ID 字段应非空；历史 run 可能为 `NULL`，这是兼容设计。

### 5.2 Jaeger 有 Trace，但 Prometheus 没有指标

1. 等待至少一个 15 秒导出周期；Prometheus 默认也是 15 秒 scrape。
2. 检查 Collector 本地指标：

   ```bash
   curl -fsS http://localhost:8889/metrics |
     rg 'run_submitted_total|llm_provider_attempts_total'
   ```

3. 打开 <http://localhost:9090/targets>，确认 `otel-collector` target 为 `UP`。
4. 查询最小验证指标：

   ```promql
   sum(run_submitted_total)
   ```

5. 若 Trace 存在而指标不存在，优先检查服务 `MeterProvider` 初始化日志与
   `PeriodicExportingMetricReader`，不要把问题归因到 Dashboard。

### 5.3 worker 接管、旧 lease 或模型降级

worker 接管：

1. 在 Jaeger 搜索 service `svc-orchestrator`、operation `run.recover`。
2. 打开 Trace，确认：
   - 同一 `trace_id` 下至少有两个 `run.process`；
   - `run.recover` 的 Span Link 指向上一 attempt 的 `run.process`；
   - 最新 `run.process` 是 `run.recover` 的子 Span。
3. 对比数据库 `run.lease_epoch` 与
   `run.otel_last_attempt_span_id`。旧 epoch 不得覆盖最新 attempt Span ID。
4. `CALL_IN_PROGRESS` 是正常延迟领取，不应凭空产生新的 `run.recover`。

模型故障或降级：

1. 在 Jaeger 搜索 `llm.logical_call`，按 `stable_error_code` 查看
   `MODEL_TIMEOUT`、`MODEL_SCHEMA_FAILED`、`MODEL_BUDGET_EXHAUSTED` 等稳定错误码。
2. 下钻到 `llm.provider_attempt`；预算拒绝时不应增加 provider attempt。
3. 在 Grafana 查看“Agent 降级”“预算拒绝”“Provider 故障与异常状态”面板。
   “模型熔断状态”面板使用 `llm_provider_circuit_state`：`0=CLOSED`、
   `1=HALF_OPEN`、`2=OPEN`；额度管理后台同时展示最近恢复时间。
4. 可按稳定代码聚合：

   ```promql
   sum by (reason) (increase(agent_degraded_total[15m]))
   ```

费用只在 LLM Gateway 完成结算时累加一次；缓存命中与同逻辑调用重放不能重复增加
`llm_provider_cost_micro_cny_total`（单位 `CNY_MICRO`）。
该指标从币种迁移起替代旧 `llm_provider_cost_micro_usd_total` 序列，旧序列停止
新增，Dashboard 已统一查询 CNY 指标。

### 5.4 迁移后 PostgreSQL 面板仍报字段不存在

数据库列名切换后，如果 Grafana 页面仍显示旧标题或旧字段（例如 Provider 费用
趋势仍为 USD），说明 Grafana 进程尚未重新加载 provisioning 文件：

1. 重启 Grafana 容器：

   ```bash
   docker restart ai-gaokao-counselor-grafana-1
   ```

2. 等待 `/api/health` 正常后刷新 Dashboard。
3. Provider 费用趋势应显示“CNY”，查询 `llm_provider_attempt.cost_micro_cny`；
   全站日预算使用率应查询 `llm_platform_budget_period.*_micro_cny`。
4. 如果标题已更新而查询仍失败，再检查 Grafana PostgreSQL 数据源连接的数据库是否
   已执行对应迁移。

### 5.5 区分确定性政策直答、模型增强和真实回退

1. 在 Grafana 查看“政策回答模式（近 1 小时）”：每条序列为
   `answer_mode / status`。
   - `DETERMINISTIC`：正常确定性直答，不需要为政策块调用模型；
   - `LLM_ASSISTED`：政策问题经过模型增强且通过校验；
   - `DETERMINISTIC_FALLBACK`：本应使用模型但发生真实失败，已回退到确定性证据。
2. 在 Jaeger 搜索 operation `policy.answer`，只检查安全路由属性：
   `routing_version`、`answer_mode`、`policy_scope_kind`、`reason_code`。
   Span 不应包含用户问题、学校名、专业组、principal、session、run 或政策正文。
3. 若要实时查询 Prometheus counter：

   ```promql
   sum by (answer_mode, status) (increase(policy_answer_total[15m]))
   ```

4. 确定性直答不应产生为该政策块服务的 provider attempt；混合查询仍可能因报告
   事实块产生模型调用，这是正常现象。回退必须同时保留
   `answer_mode=DETERMINISTIC_FALLBACK`、`degraded=true` 和真实
   `degradation_reason`。

## 6. Collector 故障与恢复演练

以下演练只影响本机临时运行的观测组件，不修改业务数据库或 active release。

1. 停止 Collector：

   ```bash
   make obs-stop-collector
   ```

2. 在 Collector 不可达时运行有界探针：

   ```bash
   make obs-smoke SMOKE_ARGS="--allow-export-failure"
   ```

   预期脚本仍以 0 退出，JSON 中
   `trace_exported=false`、`metrics_exported=false`、
   `delivery_confirmed=false`。在默认 1000ms 导出超时下，SDK 可能因 gRPC 重试多耗时
   数秒，但调用会在有限时间内返回，不会无限等待。

3. 恢复 Collector：

   ```bash
   make obs-start-collector
   sleep 1
   make obs-smoke
   ```

   预期 `delivery_confirmed=true`。随后可在 Jaeger 和 Prometheus 查到这次新探针。

自动化回归不依赖本机 Collector：

- `test_observability_resilience.py` 验证失败的 Trace/Metric exporter 不改变发布事务、
  run 回执和取消结果；
- Go `internal/pkg/obs` 测试验证采样、传播和初始化；
- 发布 Span 不参与业务事务提交，观测导出失败不得回滚发布。

## 7. 隐私与数据边界

Trace 与 Metrics 允许保留运行关联和稳定状态，不允许写入：

- Prompt、系统消息、用户问题或模型完整回答；
- 健康、体检、色觉等原始画像内容；
- 完整招生章程正文或完整工具结果；
- API key、DSN、Cookie、签名；
- `principal_id`、checkpoint 线程、lease owner 等内部身份。

工具参数只写入复用 `agent-trajectory-v1` 规则后的摘要 SHA-256 与字节数。指标标签由
代码侧封闭枚举归一，未知值归为 `other`。`run_id`、`session_id` 只可作为 Trace
关联属性，不得成为指标 label。

排障时不要把完整用户原文、模型回答或鉴权头粘贴到工单、Dashboard 注释或共享日志。

## 8. 常用查询

最近 1 小时 run 总数：

```promql
sum(increase(run_submitted_total[1h]))
```

终态分布：

```promql
sum by (state, terminal_reason) (
  increase(run_terminal_total[15m])
)
```

队列等待精确 P95（Dashboard 口径，PostgreSQL）：

```sql
WITH first_running AS (
  SELECT r.run_id, r.created_at,
         MIN(e.occurred_at) FILTER (
           WHERE e.event_type = 'STATE_CHANGED'
             AND e.payload->>'to_state' = 'RUNNING'
         ) AS running_at
  FROM run r
  JOIN run_event e ON e.run_id = r.run_id
  GROUP BY r.run_id, r.created_at
)
SELECT percentile_cont(0.95) WITHIN GROUP (
  ORDER BY EXTRACT(EPOCH FROM (running_at - created_at))
) AS p95_seconds
FROM first_running
WHERE running_at > NOW() - INTERVAL '5 minutes'
  AND running_at <= NOW();
```

Prometheus 的 `histogram_quantile(run_queue_wait_seconds_bucket)` 继续用于实时
告警，但它是桶插值近似值，不作为 Dashboard 精确验收值。

当前待对账数量（PostgreSQL 权威账本）：

```sql
SELECT COALESCE(NULLIF(error_code, ''), 'other') AS reason,
       COUNT(*) AS pending
FROM llm_provider_attempt
WHERE status = 'PENDING_RECONCILIATION'
GROUP BY 1
ORDER BY 1;
```

不要对 `llm_reconciliation_pending` 直接做多实例 `sum()`；每个网关进程上报的
都是数据库全局快照，进程重启留下的旧序列会造成重复计数。

## 9. Langfuse 可选接入

Langfuse 默认关闭，不是运行时、测试或发布验收的必需依赖。启用时只切换 Collector
配置，不修改业务服务代码：

```bash
OTEL_COLLECTOR_CONFIG=otel-collector-langfuse.yaml \
LANGFUSE_OTLP_ENDPOINT=https://cloud.langfuse.com/api/public/otel \
LANGFUSE_AUTHORIZATION='<base64(public-key:secret-key)>' \
make obs-up
```

凭据只注入 Collector，不得写入仓库。Trace 仍会同时发送到 Jaeger；Langfuse 必须继续
遵守本文的隐私边界。关闭时去掉上述覆盖并执行 `make obs-up` 即可恢复默认配置。

## 10. 验收命令

```bash
PY=/Users/francis/miniconda3/envs/ai-gaokao-counselor/bin/python3
make obs-check
make compose-check
make build
make check test
make py-check py-test PY=$PY
```

PostgreSQL 观测回归至少运行：

```bash
ORCHESTRATOR_TEST_DSN=postgresql://francis@localhost:5432/ai_gaokao_ticket2_test \
PYTHONPATH=services/orchestrator:services/orchestrator/pb:services/orchestrator/tests \
$PY -m unittest \
  test_observability_e2e \
  test_report_explain_durable \
  test_observability_resilience \
  -v
```

这些测试使用确定性模型与内存 exporter，不调用真实付费模型，也不修改 active release。
