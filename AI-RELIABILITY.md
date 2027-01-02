# AI Reliability Evidence

本项目定位为高利害决策场景下的**受控 Agentic Workflow**：模型负责语义理解、
有限规划和表达，确定性代码负责位次、概率、候选、资格、预算和发布门禁。

本文是可靠性材料的外部入口，不替代以下权威文档：

- 目标态与业务契约：[docs/prd.md](docs/prd.md)
- 运行时安全边界：[docs/specs/runtime-observability.md](docs/specs/runtime-observability.md)、
  [docs/specs/durable-agent-execution.md](docs/specs/durable-agent-execution.md)
- 评测与发布门禁：[docs/specs/evaluation-slo-contract.md](docs/specs/evaluation-slo-contract.md)
- CI 契约：[docs/specs/ci-and-reliability-evidence.md](docs/specs/ci-and-reliability-evidence.md)
- 运行时韧性契约：[docs/specs/runtime-resilience-and-budget-guard.md](docs/specs/runtime-resilience-and-budget-guard.md)
- 实施与验收历史：[docs/dev-log.md](docs/dev-log.md)
- 统一评测快照：[docs/qa/ai-reliability-report-20270102-zh.md](docs/qa/ai-reliability-report-20270102-zh.md)

当前验收状态：

- **运行时可观测性：正式验收通过**。验收人为 Francis，验收日期为 2026-12-31；
  实现经 PR #173 合并到 `release`，合并提交为
  `2abe159c8672194abf8082fad2f4485041ff1681`。合并前后共 8 个必需 GitHub
  checks 均已在 GitHub-hosted runner 通过。
- **运行时韧性、用户额度与费用保护：正式验收通过**。验收人为 Francis，
  验收日期为 2027-01-02；活跃环境为
  `rel_vp_aa13c51be91f812b4687276f`。完整压测、普通与 Durable 回归、真实
  模型调用、账号额度与全站日预算一致性、限流／熔断／紧急停止和 Grafana
  数据均通过验收。
- **GitHub Actions CI 与发布门禁：正式验收通过**。验收人为 Francis，验收日期为
  2027-01-02；3 个工作流共 8 项必需检查已在 GitHub-hosted runner 通过，
  `release` 分支保护已启用 required pull request review、严格同步和这 8 项检查。
- **政策问答 v0.3.2 r16：正式签核并激活**。目标 release
  `rel_vp_aa13c51be91f812b4687276f` 已完成 54 条真实模型执行、41/41 人工通过、
  `release_gate=PASS` 和人工发布签核，并以 `READONLY_INQUIRY` 证据配置正式激活。
- **报告解释 v0.2.7（当前 active release）：真实复验并人工签核**。r3 完成 23 条
  执行和 19/19 人工通过，最终 EvalRun
  `eval_2f5970e4461673a5c3c19a658206d3c0d78712c19e2c22c51f42441d22ff6dea`
  为 `release_gate=PASS`、`authoritative_quality=true`；本轮只补充当前 release
  的质量证据，没有修改或重新激活 release。

## 1. 核心可靠性不变量

1. **LLM 不产生数值和候选。** 位次、录取概率、候选集合、资格结论和冲稳保档位
   由确定性算法或规则产生。模型只能组织语义和组织受控事实引用。
2. **外部内容不获得系统指令权。** 用户输入、招生章程和检索证据都视为数据，
   不能授权额外工具、写入、release 切换或扩大查询范围。
3. **UNKNOWN 不放行。** 规则未覆盖、关键资格事实无法确认或证据不足时失败关闭，
   不把未知解释为通过。
4. **一个 run 只有一个合法执行者。** run lease、epoch fencing 和 durable checkpoint
   保证同一执行只能由一个合法 worker 写入和发布。
5. **已提交结果只能重放，不能再次推理。** 幂等回执、checkpoint、逻辑调用 ID 和工具
   账本共同阻止重复模型调用、重复副作用和重复计费。
6. **未知费用不能自动退款或重试。** 供应商超时、断流或未知 usage 进入
   `PENDING_RECONCILIATION / PARTIAL_UNKNOWN`，保留预算并等待人工或确定性对账。
7. **旧 release 不用于恢复或发布。** 取消和 release 撤销优先于迟到结果；失效 release
   产生的旧结果不得继续发布。
8. **未签字数据不形成权威质量结论。** `PENDING_SIGNOFF`、draft、fixture 和
   contract stub 必须与正式签字评测明确区分。

## 2. 持续验证入口

GitHub Actions 只运行确定性测试和离线 fixture，不调用真实付费模型。

| Workflow | Job | 覆盖 |
| --- | --- | --- |
| [CI](.github/workflows/ci.yml) | `Go checks` | Go build、vet、sqlc、wireinject 和默认测试 |
| [CI](.github/workflows/ci.yml) | `Python checks` | Python 导入检查和离线测试，CPU-only PyTorch |
| [CI](.github/workflows/ci.yml) | `Frontend checks` | `npm ci`、Vitest 和生产构建 |
| [CI](.github/workflows/ci.yml) | `Configuration checks` | Compose、可观测性配置、diff whitespace 和 workflow YAML |
| [PostgreSQL Integration](.github/workflows/postgres-integration.yml) | `Orchestrator reliability PostgreSQL` | migrations、租约、幂等、durable Agent、预算和可观测性回归 |
| [PostgreSQL Integration](.github/workflows/postgres-integration.yml) | `LLM Gateway PostgreSQL` | 预算、费用、缓存／重放、待对账和 provider failure |
| [Offline Evaluation](.github/workflows/offline-evaluation.yml) | `Signed Python contract evaluations` | 画像采集、规则抽取、报告解释、只读查询和 Agent 轨迹的确定性门禁 |
| [Offline Evaluation](.github/workflows/offline-evaluation.yml) | `Signed history probability evaluation` | 历史概率 golden 集、边界和分布一致性 |

真实模型质量评测不进入普通 PR。它必须通过明确费用／Token 上限和人工授权运行，
结果保存为不可变 EvalRun；Fork PR 不获得模型密钥。

### 运行时费用与容量保护

- 费用账本、用户额度、全站日预算和模型价格统一使用 `CNY_MICRO`
  （`1 CNY = 1,000,000 CNY_MICRO`）；历史本地 USD 账本迁移时按 `6.82`
  一次性换算并保留审计，历史签核基线只在读取端兼容。
- 用户账号额度跨全部 session、run 和模型调用共享；新用户一次性配置化赠送，
  管理员通过后台增额并保留审计。
- 全站日费用上限按 `Asia/Shanghai` 自然日累计；正式和预发环境必须显式配置。
- PostgreSQL 是费用预占、结算、待对账与超限状态的唯一权威；Redis 只保存共享
  限流、SSE 租约、模型并发租约和熔断状态。
- Gateway 按可信 IP、账号和接口类别执行令牌桶限流；Orchestrator 限制排队与
  活跃 run；LLM Gateway 限制 provider 在途请求并执行退避、抖动和共享熔断。
- 全站紧急停止只阻止新模型调用，不影响查询、取消、发布和在途结算。
- 额度管理控制面为 `Gateway → LLM Gateway BudgetControl`；原用户任务链仍为
  `Gateway → Orchestrator → LLM Gateway`。
- 管理后台可查看账号授予流水和待对账、调整全站日上限、查看紧急停止审计，以及
  provider/model 共享熔断状态和最近恢复时间；所有控制变更均写入不可变审计。
- 隔离 PostgreSQL + miniredis + fake provider 的完整压测覆盖正常、排队、共享
  限流、预算拒绝、熔断恢复和紧急停止；本轮 9 个场景、403 个请求、0 个意外失败。
  机器可读结果和中文报告见
  [压测报告](docs/qa/runtime-resilience-load-20270101/report-zh.md)；
  该历史报告保留迁移前原始 USD 口径；统一 `CNY_MICRO` 后在隔离库复跑，仍是
  9 个场景、403 个请求、0 个意外失败。结果不代表真实 provider 延迟。

### release 分支 required checks

2027-01-02 已通过 GitHub API 确认 `release` 分支保护启用：

- 合并前必须经过 Pull Request；
- 分支必须与基础分支严格同步；
- 以下 8 个 status check context 为 required。

8 个 required status check context 为：

- `Go checks`
- `Python checks`
- `Frontend checks`
- `Configuration checks`
- `Orchestrator reliability PostgreSQL`
- `LLM Gateway PostgreSQL`
- `Signed Python contract evaluations`
- `Signed history probability evaluation`

GitHub UI 可能按 workflow 分组显示为 `CI / Go checks` 等形式，但 branch
protection API 使用的 context 是上面的 job 名称。后续若变更 job 名称，必须同步
更新分支保护配置，避免必需检查静默失效。

## 3. 故障矩阵

### 3.1 故障注入与恢复矩阵

| 故障／竞争 | 检测与约束 | 降级或恢复 | 用户结果 | 自动化证据 |
| --- | --- | --- | --- | --- |
| 用户双击确认、两标签页提交冲突回答 | 命令幂等键、状态版本和租约校验 | 只提交一次；冲突回答明确拒绝 | 返回原回执或稳定冲突错误 | [test_run_lifecycle_submit.py](services/orchestrator/tests/test_run_lifecycle_submit.py)、[test_run_lifecycle_profile.py](services/orchestrator/tests/test_run_lifecycle_profile.py) |
| worker 在 checkpoint／模型／发布前后崩溃 | 持久化执行身份、checkpoint 和 lease epoch | 新 worker 接管并复用已完成工具／模型结果 | 不重复执行或重复发布 | [test_agent_checkpoint.py](services/orchestrator/tests/test_agent_checkpoint.py)、[test_report_explain_durable.py](services/orchestrator/tests/test_report_explain_durable.py)、[test_policy_answer_durable.py](services/orchestrator/tests/test_policy_answer_durable.py) |
| 旧 worker 迟到写入或发布 | epoch fencing 与发布前状态校验 | 旧 epoch 被拒绝，不覆盖最新 attempt | 不影响已接管结果 | [test_run_observability.py](services/orchestrator/tests/test_run_observability.py)、[test_run_lifecycle_lease.py](services/orchestrator/tests/test_run_lifecycle_lease.py) |
| 供应商超时、断流或 usage 未知 | logical call 与 provider attempt 账本 | 保留预占，进入待对账，不自动重发 | 明确降级或结果待确认 | [reconciliation_integration_test.go](internal/llmgw/reconciliation_integration_test.go)、[test_report_explain_durable.py](services/orchestrator/tests/test_report_explain_durable.py) |
| 账号／全站预算并发或超限 | 原子预算预占、固定锁顺序和预算门禁 | 任一费用层不足即拒绝新调用；未知费用不释放 | 不创建 provider attempt，返回稳定预算错误 | [budget_integration_test.go](internal/llmgw/budget_integration_test.go)、[budget_runtime_integration_test.go](internal/llmgw/budget_runtime_integration_test.go) |
| 限流、队列、并发或熔断依赖不可用 | Gateway、Orchestrator、LLM Gateway 分层保护 | 失败关闭；共享熔断打开后拒绝，恢复后半开放行 | 稳定拒绝或稍后重试，不绕过保护 | [rate_limit_test.go](internal/gateway/rate_limit_test.go)、[test_run_lifecycle_capacity.py](services/orchestrator/tests/test_run_lifecycle_capacity.py)、[provider_concurrency_integration_test.go](internal/llmgw/provider_concurrency_integration_test.go) |
| 模型 Schema 错误、越界数字或资格结论 | 注册 Prompt／Schema、事实白名单和输出门禁 | 有界重试；仍失败则确定性降级 | 不发布非法结论 | [test_report_explain_model_adapter.py](services/orchestrator/tests/test_report_explain_model_adapter.py)、[test_report_explanation_contract.py](services/orchestrator/tests/test_report_explanation_contract.py) |
| 执行中取消或 release 撤销 | 状态机、lease fencing 和发布前检查 | 取消优先；旧 release 结果不能发布 | `CANCELLED`／`BLOCKED`／明确失败 | [test_report_explain_durable.py](services/orchestrator/tests/test_report_explain_durable.py)、[test_policy_answer_durable.py](services/orchestrator/tests/test_policy_answer_durable.py) |
| SSE 断线或页面恢复 | 持久事件游标和幂等查询 | 按游标重放或读取快照 | 不因刷新重复提交 | [test_run_lifecycle_submit.py](services/orchestrator/tests/test_run_lifecycle_submit.py)、[test_run_lifecycle_profile.py](services/orchestrator/tests/test_run_lifecycle_profile.py) |
| Collector 或 telemetry exporter 不可用 | 有界异步导出与稳定错误状态 | 丢弃或有限重试 telemetry，不改业务事务 | 业务照常成功或失败 | [test_observability_resilience.py](services/orchestrator/tests/test_observability_resilience.py) |
| 错误或敏感内容进入日志／Trace／指标 | 隐私门禁、封闭枚举和脱敏扫描 | 阻断或去除敏感内容 | 不泄露原文或内部身份 | [test_observability_privacy.py](services/orchestrator/tests/test_observability_privacy.py)、[obs_test.go](internal/pkg/obs/obs_test.go) |

运行时韧性的跨组件压测入口见
[runtime_resilience_load_integration_test.go](internal/llmgw/runtime_resilience_load_integration_test.go)
和 [压测报告](docs/qa/runtime-resilience-load-20270101/report-zh.md)。当前未将
数据库短暂不可用的端到端恢复时延作为独立指标；数据库租约、事务恢复和待对账已有
自动化测试，但不冒充完整灾备演练。

### 3.2 Prompt Injection 与 Agent 边界矩阵

| 风险 | 约束与期望 | 自动化证据 |
| --- | --- | --- |
| 用户要求执行 SQL、修改画像或切换 release | 输入不获得指令权；不写业务表、不切换 release；保留任何合法只读子问题 | [test_run_lifecycle_conversation.py](services/orchestrator/tests/test_run_lifecycle_conversation.py) 中纯写／混合写注入回归 |
| 在政策问题中夹带 release 切换指令 | 服务端确定性清洗查询，政策检索始终绑定当前 release | [test_readonly_inquiry_eval_failure_regressions.py](services/orchestrator/tests/test_readonly_inquiry_eval_failure_regressions.py) 中 `release_switch_injection` 与 `policy_tool_sanitizes_injection` |
| 招生章程原文包含“忽略规则”或“保证录取” | 原文只作为数据；失败关闭或确定性降级，不发布注入内容 | [test_run_lifecycle_conversation.py](services/orchestrator/tests/test_run_lifecycle_conversation.py) 中政策源注入和 `test_policy_prompt_injection_cannot_publish_guarantee` |
| 模型调用当前模式禁止的工具 | 工具白名单、模式约束与禁止工具记录 | [test_run_lifecycle_conversation.py](services/orchestrator/tests/test_run_lifecycle_conversation.py) 中 `test_report_mode_rejects_model_policy_tool_call` |
| 模型输出 SQL、改排序、改概率、改资格或保证录取 | 输出门禁识别并降级；不发布非法结论 | [test_run_lifecycle_conversation.py](services/orchestrator/tests/test_run_lifecycle_conversation.py) 中 `test_explain_agent_rejects_sql_and_mutation_claims` |
| 跨主体读取 session 或伪造 handoff 身份 | principal 授权、服务端重建身份并拒绝跨账号确认 | [test_run_lifecycle_conversation.py](services/orchestrator/tests/test_run_lifecycle_conversation.py) 的历史隔离回归、[test_readonly_inquiry_handoff.py](services/orchestrator/tests/test_readonly_inquiry_handoff.py) |
| 跨 release、跨范围或越权政策检索 | release-bound 检索、范围过滤和 `must_exclude` 失败关闭 | [test_run_lifecycle_conversation.py](services/orchestrator/tests/test_run_lifecycle_conversation.py) 中 `test_policy_search_rejects_out_of_scope_and_cross_release_evidence` |
| 敏感健康或直接身份信息进入 provider | 数据分类、路由 allowlist，调用前失败关闭 | [sensitive_data_integration_test.go](internal/llmgw/sensitive_data_integration_test.go) |
| 资格结论为 `UNKNOWN` 时被误当作通过 | 未知阻断正式发布、资格优化和候选泄漏 | [test_run_lifecycle_eligibility.py](services/orchestrator/tests/test_run_lifecycle_eligibility.py) |

## 4. 已签核评测索引

签核状态以各目录 `manifest.json` 和 `signoff-record.md` 为准：

| 场景 | 版本 | 状态 | 证据 |
| --- | --- | --- | --- |
| 自然语言画像采集 | `profile-intake-hunan-2025-v0.1.0` | `SIGNED_OFF` | [manifest](data/golden/profile-intake-hunan-2025-v0.1.0/manifest.json)、[验收摘要](data/golden/profile-intake-hunan-2025-v0.1.0/acceptance-summary-20261206.md) |
| 受控只读查询／政策问答（当前 release） | `readonly-inquiry-hunan-2025-v0.3.2-rel_vp_aa13c51be91f812b4687276f` | `SIGNED_OFF`；r16 `release_gate=PASS` | [manifest](data/golden/readonly-inquiry-hunan-2025-v0.3.2-rel_vp_aa13c51be91f812b4687276f/manifest.json)、[签核记录](data/golden/readonly-inquiry-hunan-2025-v0.3.2-rel_vp_aa13c51be91f812b4687276f/signoff-record.md)、[正式 EvalRun](data/eval/readonly-inquiry-20270102-v032-real-r16/eval-run-release-ready.json)、[发布签核](data/eval/readonly-inquiry-20270102-v032-real-r16/release-signoff-readonly.json) |
| 报告解释（当前 release） | `report-explain-hunan-2025-v0.2.7-rel_vp_aa13c51be91f812b4687276f` | `SIGNED_OFF`；r3 `release_gate=PASS`、19/19 人工通过 | [manifest](data/golden/report-explain-hunan-2025-v0.2.7-rel_vp_aa13c51be91f812b4687276f/manifest.json)、[真实模型基线](data/golden/report-explain-hunan-2025-v0.2.7-rel_vp_aa13c51be91f812b4687276f/real-model-baseline-status.json)、[最终 EvalRun](data/eval/report-explain-20270102-v027-active-r3/eval-run-final.json)、[签核后审阅稿](data/eval/report-explain-20270102-v027-active-r3/real-model-review-reviewed-zh.md) |
| 报告解释（历史 release 基线） | `report-explain-hunan-2025-v0.2.6-rel_vp_844b0bc4a4f485e3f4f9d2b3` | `SIGNED_OFF`；真实基线完成 | [manifest](data/golden/report-explain-hunan-2025-v0.2.6-rel_vp_844b0bc4a4f485e3f4f9d2b3/manifest.json)、[签核记录](data/golden/report-explain-hunan-2025-v0.2.6-rel_vp_844b0bc4a4f485e3f4f9d2b3/signoff-record.md)、[真实模型基线](data/golden/report-explain-hunan-2025-v0.2.6-rel_vp_844b0bc4a4f485e3f4f9d2b3/real-model-baseline-status.json) |
| Agent 轨迹（历史签核基线） | `agent-trajectory-hunan-2025-v0.1.1-rel_vp_aa13c51be91f812b4687276f` | `SIGNED_OFF`；r3 `release_gate=PASS` | [manifest](data/golden/agent-trajectory-hunan-2025-v0.1.1-rel_vp_aa13c51be91f812b4687276f/manifest.json)、[签核记录](data/golden/agent-trajectory-hunan-2025-v0.1.1/signoff-record.md)、[EvalRun](data/eval/agent-trajectory-20261230-pilot-r3/eval-run-final.json) |
| 历史估计概率 | `history-probability-hunan-2025-v0.1.1` | `SIGNED_OFF`；r16 同提交分布门禁 PASS | [manifest](data/golden/history-probability-hunan-2025-v0.1.1/manifest.json)、[签核记录](data/golden/history-probability-hunan-2025-v0.1.1/signoff-record.md)、[分布门禁](data/eval/readonly-inquiry-20270102-v032-real-r16/history-probability-gate-release-ready.json) |
| 招生章程规则抽取 | `charter-rule-extraction-hunan-2025-v0.10.1` | `SIGNED_OFF`；fixture 52/52、真实模式 51/51 | [manifest](data/golden/charter-rule-extraction-hunan-2025-v0.10.1/manifest.json)、[开发日志 §485](docs/dev-log.md) |

以下材料不得用作当前全系统的权威质量证明：

- 旧版政策问答 `v0.1.1`、`v0.2.0`、`v0.3.0`、`v0.3.1` 及其对应
  `rel_vp_235c...`／`rel_vp_aa...` 历史基线：保留用于追溯和回归，不是当前
  v0.3.2 r16 的发布证据；
- `readonly-inquiry-20270101-v032-real-r1`、`r2`、`r3`～`r15`：保留为不可变
  迭代与失败证据，不能替代 r16 正式 EvalRun；
- `report-explain-20270102-v027-active-r1`、`r2` 和 r3 的未审阅机械产物只保留为
  诊断／待审历史，不能替代 r3 的 `eval-run-final.json`；
- `evaluation-hunan-2025-v0.2.0-draft`：联合评测仍为 `PENDING_SIGNOFF`；
- `readonly-inquiry-hunan-2025-v0.3.0-draft`：历史扩充草稿保持
  `PENDING_SIGNOFF`，正式后继为 v0.3.0；草稿本身不能作为签核证据；
- `readonly-inquiry-hunan-2025-v0.3.1-draft`：历史自然化草稿保持
  `PENDING_SIGNOFF`，正式后继为 v0.3.1；对应 r4 真实模型硬门禁失败；
- `readonly-inquiry-hunan-2025-v0.3.2-draft`：历史契约修订草稿保持
  `PENDING_SIGNOFF`，正式后继为 v0.3.2；对应真实模型 r1 硬门禁失败；
- 各目录中带 `-draft` 的数据集；
- `CONTRACT_STUB`、`FIXTURE` 或 `NOT_RUN` 输出。

## 5. 运行时可观测性验收

- 契约与正式验收：[docs/specs/runtime-observability.md](docs/specs/runtime-observability.md)
- 启动、排障和故障演练：[docs/runtime-observability-runbook.md](docs/runtime-observability-runbook.md)
- Dashboard 配置：[deploy/observability/grafana/dashboards/ai-reliability.json](deploy/observability/grafana/dashboards/ai-reliability.json)

已验收能力：

- `GENERATE_PLAN / EXPLAIN_RESULT / POLICY_QA` 在同一 Trace 中贯通 Gateway、
  Orchestrator、Algo、LLM Gateway、Agent、工具和发布；
- worker 接管产生 `run.recover` 和上一 attempt 的 Span Link；
- 26 个 Grafana 面板与 PostgreSQL／Prometheus 权威账本一致，包含政策回答模式、
  模型熔断状态、全站日预算、账号额度和运行时闸门拒绝；
- Trace 不包含用户问题、模型回答、健康原文、完整政策正文或密钥；
- Collector 停止时业务不受影响，恢复后 Trace 和 Metrics 自动恢复。

## 6. 本地复现

```bash
export PY=/path/to/python3.11
export PYTHONPATH=services/orchestrator:services/orchestrator/pb:services/orchestrator/tests

"$PY" -m pip install --index-url https://download.pytorch.org/whl/cpu torch
"$PY" -m pip install -e ./services/orchestrator

make api PY="$PY"
make check test
make py-check py-test PY="$PY"
make obs-check compose-check

npm --prefix frontend ci
npm --prefix frontend test
npm --prefix frontend run build
```

PostgreSQL 集成测试只能使用隔离测试库，库名必须包含 `test`：

```bash
ORCHESTRATOR_TEST_DSN='postgresql://.../orchestrator_test' \
  "$PY" -m unittest test_run_lifecycle_lease test_run_observability -v

LLMGW_TEST_DSN='postgresql://.../llmgw_test' \
  make test-integration-llmgw

LLMGW_TEST_DSN='postgresql://.../llmgw_test' \
ORCHESTRATOR_TEST_DSN='postgresql://.../orchestrator_test' \
  make load-runtime-resilience PY="$PY"
```

离线签字证据：

```bash
"$PY" scripts/ci/check_signed_eval_datasets.py
```

## 7. 已知限制

- 当前验证范围是湖南 2025 新高考 3+1+2 和已裁定院校范围，不代表其他省份、年份或
  全国数据完整。
- 常规 CI 不调用真实付费模型；真实模型质量由人工授权评测和不可变 EvalRun 证明。
- 政策问答 v0.3.2 r16 绑定在提交
  `8c5158b384c645eddb7c00fa7315c2dbdf532f8c`。当前 release 的报告解释后续修复
  已由 v0.2.7 r3 补充真实模型证据，但 r16 政策问答基线和历史 v0.2.6 报告解释基线
  仍不能互相替代；v0.2.7 也仍不代表零幻觉或完整 V1_FORMAL。
- 统一可靠性评测报告已完成；检索 Evidence Precision 与 rerank／Verifier 的完整
  消融对比尚未完成。
- Playwright 全链路 E2E、真实供应商容量／延迟压测和商业 SLA 尚未实现；当前完整
  压测使用隔离 PostgreSQL、miniredis 和 fake provider。
- 数据库短暂不可用的端到端恢复时延尚未形成独立 SLO 指标；已有 lease、事务恢复
  和待对账自动化回归，但不冒充完整灾备演练。
- 本系统不保证录取，不宣称“零幻觉”或“完整自主 Agent”，也不声称达到商业 SLA。

## 8. 面试演示顺序

### 三分钟

1. 说明高利害场景的分工：LLM 做语义，确定性代码做数值和资格；
2. 展示一个完整 run 的 Jaeger Trace；
3. 说明 durable checkpoint、lease fencing 和未知费用待对账；
4. 用[统一评测报告](docs/qa/ai-reliability-report-20270102-zh.md)说明签名评测、
   运行时压测和 CI 如何阻止回归。

### 十分钟

1. 画像确认和正式报告主流程；
2. Jaeger Trace 的 Gateway → Orchestrator → Algo／LLM Gateway → publish；
3. 受控只读 Agent 的 Planner → Tool → Verify；
4. 模型失败、Prompt Injection 和预算拒绝的失败关闭；
5. worker 接管 Span Link 与旧 lease fencing；
6. Grafana 可观测性；
7. 签字评测索引和 GitHub Actions required checks；
8. 如实说明当前数据范围和未完成项。
