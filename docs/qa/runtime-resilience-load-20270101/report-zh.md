# 运行时韧性完整压测报告

- 生成时间（UTC）：`2027-01-01T02:29:40.453164+00:00`
- Git SHA：`1b9d0d121ef3827a453af19b09abf5648ffabad5`
- 环境：隔离 PostgreSQL + miniredis + fake provider
- 真实付费模型调用：否
- 覆盖：正常并发、排队/容量拒绝、共享限流、账号/全站预算拒绝、熔断恢复、紧急停止

## 结论

**通过**

- 请求总数：403
- 成功：154
- 预期拒绝：249
- 意外失败：0
- 意外错误率：0.00%
- 场景数：9

## 场景结果

| 组件 | 场景 | 请求 | 成功 | 预期拒绝 | 意外失败 | 错误率 | P95 | P99 | 队列 | 费用 | 结论 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | ---: | --- |
| llm_gateway | normal | 100 | 100 | 0 | 0 | 0.00% | 21.582ms | 27.274ms | — | $0.0200 | 通过 |
| llm_gateway | provider_capacity | 24 | 6 | 18 | 0 | 0.00% | 176.510ms | 179.705ms | — | $0.0012 | 通过 |
| llm_gateway | account_budget_reject | 48 | 1 | 47 | 0 | 0.00% | 12.370ms | 30.099ms | — | $0.0002 | 通过 |
| llm_gateway | global_budget_reject | 48 | 2 | 46 | 0 | 0.00% | 18.958ms | 34.590ms | — | $0.0004 | 通过 |
| llm_gateway | circuit_recovery | 5 | 2 | 3 | 0 | 0.00% | 8.014ms | 8.014ms | — | — | 通过 |
| llm_gateway | emergency_stop | 2 | 1 | 1 | 0 | 0.00% | 4.483ms | 4.483ms | — | — | 通过 |
| gateway | shared_rate_limit | 120 | 30 | 90 | 0 | 0.00% | 6.578ms | 7.778ms | — | — | 通过 |
| gateway | gateway_inflight_capacity | 24 | 4 | 20 | 0 | 0.00% | 64.384ms | 64.400ms | — | — | 通过 |
| orchestrator | queue_capacity | 32 | 8 | 24 | 0 | 0.00% | 77.267ms | 78.801ms | 峰值 8 / 等待 P95 105.867ms | — | 通过 |

## 压测发现并已修复的问题

- LLM Gateway 模型并发拒绝曾仍创建 provider attempt；现改为在预算/attempt 写入前获取并发槽，并在所有拒绝和失败路径释放租约。
- Orchestrator 并发提交曾突破全站队列上限（上限 8、实测接受 12）；现以事务级 advisory lock 串行化容量检查和入队。
- Orchestrator 多 worker claim 曾突破全局活跃执行上限（上限 2、实测 8）；现以事务级 advisory lock 和活跃计数约束领取。

## 口径说明

- `expected_rejected` 是压测主动触发且符合契约的限流、容量或预算拒绝，不计入意外错误率。
- 延迟单位均为毫秒；P95/P99 使用 nearest-rank。
- 费用来自 PostgreSQL 权威账本的实际结算金额；该轮 fake provider 成本仅用于验证记账一致性。
- 正常场景包含 100 个有效成功样本；其他场景使用独立隔离 schema 运行，不修改 active release。
- 报告中不包含账号密码、Cookie、模型密钥、真实 IP 或用户数据。
