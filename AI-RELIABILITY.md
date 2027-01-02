# AI Reliability Evidence

本项目定位为高利害决策场景下的**受控 Agentic Workflow**：模型负责语义理解、
有限规划和表达，确定性代码负责位次、概率、候选、资格、预算和发布门禁。

本文是可靠性材料的外部入口，不替代以下权威文档：

- 目标态与业务契约：[docs/prd.md](docs/prd.md)
- 运行时安全边界：[docs/specs/runtime-observability.md](docs/specs/runtime-observability.md)、
  [docs/specs/durable-agent-execution.md](docs/specs/durable-agent-execution.md)
- 评测与发布门禁：[docs/specs/evaluation-slo-contract.md](docs/specs/evaluation-slo-contract.md)
- CI 契约：[docs/specs/ci-and-reliability-evidence.md](docs/specs/ci-and-reliability-evidence.md)
- 实施与验收历史：[docs/dev-log.md](docs/dev-log.md)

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

### 管理员启用 required checks

Workflow 首次在 GitHub 运行后，需要在仓库设置中给 `release` 分支启用保护：

GitHub branch protection 中对应的 8 个 required status check context 为：

- `Go checks`
- `Python checks`
- `Frontend checks`
- `Configuration checks`
- `Orchestrator reliability PostgreSQL`
- `LLM Gateway PostgreSQL`
- `Signed Python contract evaluations`
- `Signed history probability evaluation`

GitHub UI 可能按 workflow 分组显示为 `CI / Go checks` 等形式，但 branch
protection API 使用的 context 是上面的 job 名称。

配置步骤：

1. Settings → Branches → 添加或编辑 `release` 保护规则；
2. 要求向 `release` 合并前必须通过 Pull Request；
3. 将上面 8 个稳定 check 名称设为 required；
4. 要求当前分支与基础分支同步；
5. 保留管理员显式绕过能力，但绕过必须具名并保留审计理由。

## 3. 故障矩阵

| 故障／竞争 | 检测与约束 | 降级或恢复 | 用户结果 | 自动化证据 |
| --- | --- | --- | --- | --- |
| 用户双击确认、两标签页提交不同回答 | 命令幂等键、版本和租约校验 | 只提交一次；冲突回答拒绝 | 返回原回执或明确冲突 | `test_run_lifecycle_submit`、`test_run_lifecycle_profile` |
| worker 在 checkpoint／模型／发布前后崩溃 | 持久化执行身份、checkpoint 和 lease epoch | 新 worker 接管并复用已完成工具／模型结果 | 不重复执行或重复发布 | `test_agent_checkpoint`、`test_report_explain_durable`、`test_policy_answer_durable` |
| 旧 worker 迟到写入 | epoch fencing | 旧 epoch 被拒绝，不覆盖最新 attempt | 不影响已接管结果 | `test_run_observability`、`test_run_lifecycle_lease` |
| 供应商超时或流中断，费用未知 | logical call 与 provider attempt 账本 | 保留预占，进入待对账，不自动重发 | 明确降级或结果待确认 | `internal/llmgw/reconciliation_integration_test.go`、`test_report_explain_durable` |
| 预算并发或超限 | 原子预算预占与预算门禁 | 拒绝新调用；已发生的未知费用不释放 | 不调用 provider，返回预算拒绝 | `internal/llmgw/budget_integration_test.go` |
| 模型 Schema 错误、越界数字或资格结论 | 注册 Prompt／Schema、事实白名单和输出门禁 | 有界重试一次；仍失败则确定性降级 | 不发布非法结论 | `test_report_explain_model_adapter`、`test_report_explanation_contract` |
| 执行中取消或 release 撤销 | 状态机、lease fencing 和发布前检查 | 取消优先；旧 release 结果不能发布 | `CANCELLED`／`BLOCKED`／明确失败 | `test_report_explain_durable`、`test_policy_answer_durable` |
| 用户或政策文本 Prompt Injection | 输入隔离、工具白名单、写操作拒绝和事实门禁 | 不扩大权限、不写业务表、不发布保证 | 正常只读回答或明确拒绝 | `test_run_lifecycle_conversation`、`test_readonly_inquiry_eval_failure_regressions` |
| SSE 断线或页面恢复 | 持久事件游标和幂等查询 | 按游标重放或读取快照 | 不因刷新重复提交 | `test_run_lifecycle_submit`、`test_run_lifecycle_profile` |
| Collector 或 telemetry exporter 不可用 | 有界异步导出与稳定错误状态 | 丢弃或有限重试 telemetry，不改业务事务 | 业务照常成功或失败 | `test_observability_resilience` |
| 错误或敏感内容进入日志／Trace／指标 | 隐私门禁、封闭枚举和脱敏扫描 | 阻断或去除敏感内容 | 不泄露原文或内部身份 | `test_observability_privacy`、`internal/pkg/obs/obs_test.go` |

## 4. 已签核评测索引

签核状态以各目录 `manifest.json` 和 `signoff-record.md` 为准：

| 场景 | 版本 | 状态 | 证据 |
| --- | --- | --- | --- |
| 自然语言画像采集 | `profile-intake-hunan-2025-v0.1.0` | `SIGNED_OFF` | [manifest](data/golden/profile-intake-hunan-2025-v0.1.0/manifest.json)、[验收摘要](data/golden/profile-intake-hunan-2025-v0.1.0/acceptance-summary-20261206.md) |
| 受控只读查询／政策问答 | `readonly-inquiry-hunan-2025-v0.1.1-rel_vp_235c2554254305a01f673ece` | `SIGNED_OFF` | [manifest](data/golden/readonly-inquiry-hunan-2025-v0.1.1-rel_vp_235c2554254305a01f673ece/manifest.json)、[签核记录](data/golden/readonly-inquiry-hunan-2025-v0.1.1-rel_vp_235c2554254305a01f673ece/signoff-record.md) |
| 确定性优先政策回答 | `readonly-inquiry-hunan-2025-v0.2.0-rel_vp_aa13c51be91f812b4687276f` | `SIGNED_OFF` | [manifest](data/golden/readonly-inquiry-hunan-2025-v0.2.0-rel_vp_aa13c51be91f812b4687276f/manifest.json)、[签核记录](data/golden/readonly-inquiry-hunan-2025-v0.2.0-rel_vp_aa13c51be91f812b4687276f/signoff-record.md)、[确定性契约基线](data/eval/readonly-inquiry-v020-deterministic-20270101/eval-run.json)；真实模型基线待费用授权，目标 STAGING 尚未激活 |
| 政策模型增强覆盖 | `readonly-inquiry-hunan-2025-v0.3.0-rel_vp_aa13c51be91f812b4687276f` | `SIGNED_OFF` | [manifest](data/golden/readonly-inquiry-hunan-2025-v0.3.0-rel_vp_aa13c51be91f812b4687276f/manifest.json)、[签核记录](data/golden/readonly-inquiry-hunan-2025-v0.3.0-rel_vp_aa13c51be91f812b4687276f/signoff-record.md)、[契约基线](data/eval/readonly-inquiry-v030-contract-20270101/eval-run.json)；真实模型基线待费用授权，目标 STAGING 尚未激活 |
| 政策模型增强覆盖（自然化措辞） | `readonly-inquiry-hunan-2025-v0.3.1-rel_vp_aa13c51be91f812b4687276f` | `SIGNED_OFF` | [manifest](data/golden/readonly-inquiry-hunan-2025-v0.3.1-rel_vp_aa13c51be91f812b4687276f/manifest.json)、[签核记录](data/golden/readonly-inquiry-hunan-2025-v0.3.1-rel_vp_aa13c51be91f812b4687276f/signoff-record.md)、[契约基线](data/eval/readonly-inquiry-v031-contract-20270101/eval-run.json)、[真实模型 r4](data/eval/readonly-inquiry-20270101-v031-real-r4/eval-run.json)；r4 为 `hard_gate=FAIL`、35/54 通过，不能作为发布或激活证据 |
| 政策回答 r4 契约修订 | `readonly-inquiry-hunan-2025-v0.3.2-rel_vp_aa13c51be91f812b4687276f` | `SIGNED_OFF` | [manifest](data/golden/readonly-inquiry-hunan-2025-v0.3.2-rel_vp_aa13c51be91f812b4687276f/manifest.json)、[签核记录](data/golden/readonly-inquiry-hunan-2025-v0.3.2-rel_vp_aa13c51be91f812b4687276f/signoff-record.md)、[离线契约基线](data/eval/readonly-inquiry-v032-contract-20270101/eval-run.json)、[真实模型 r1（FAIL）](data/eval/readonly-inquiry-20270101-v032-real-r1/eval-run.json)、[真实模型 r2（机械硬门禁 PASS）](data/eval/readonly-inquiry-20270101-v032-real-r2/eval-run.json)；r2 为 54/54 通过、`release_gate=BLOCKED_PENDING_HUMAN_REVIEW`，54 条人工审阅发现的回答范围、重复、文案、顺序和澄清稿问题已修复并通过离线回归，待新真实批次验证，不得用于激活 |
| 报告解释 | `report-explain-hunan-2025-v0.2.6-rel_vp_844b0bc4a4f485e3f4f9d2b3` | `SIGNED_OFF` | [manifest](data/golden/report-explain-hunan-2025-v0.2.6-rel_vp_844b0bc4a4f485e3f4f9d2b3/manifest.json)、[签核记录](data/golden/report-explain-hunan-2025-v0.2.6-rel_vp_844b0bc4a4f485e3f4f9d2b3/signoff-record.md) |
| Agent 轨迹评测 | `agent-trajectory-hunan-2025-v0.1.1` | `SIGNED_OFF` | [manifest](data/golden/agent-trajectory-hunan-2025-v0.1.1/manifest.json)、[签核记录](data/golden/agent-trajectory-hunan-2025-v0.1.1/signoff-record.md) |
| 历史估计概率 | `history-probability-hunan-2025-v0.1.1` | `SIGNED_OFF` | [manifest](data/golden/history-probability-hunan-2025-v0.1.1/manifest.json)、[签核记录](data/golden/history-probability-hunan-2025-v0.1.1/signoff-record.md) |
| 招生章程规则抽取 | `charter-rule-extraction-hunan-2025-v0.9.0` | `SIGNED_OFF` | [manifest](data/golden/charter-rule-extraction-hunan-2025-v0.9.0/manifest.json) |

以下材料不得用作当前全系统的权威质量证明：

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
- 统一端到端可靠性报告、检索 Evidence Precision 和 rerank／Verifier 消融尚未完成。
- Playwright 全链路 E2E、真实供应商容量／延迟压测和商业 SLA 尚未实现；当前完整
  压测使用隔离 PostgreSQL、miniredis 和 fake provider。
- 本系统不保证录取，不宣称“零幻觉”或“完整自主 Agent”，也不声称达到商业 SLA。

## 8. 面试演示顺序

### 三分钟

1. 说明高利害场景的分工：LLM 做语义，确定性代码做数值和资格；
2. 展示一个完整 run 的 Jaeger Trace；
3. 说明 durable checkpoint、lease fencing 和未知费用待对账；
4. 说明签名评测与 CI 如何阻止回归。

### 十分钟

1. 画像确认和正式报告主流程；
2. Jaeger Trace 的 Gateway → Orchestrator → Algo／LLM Gateway → publish；
3. 受控只读 Agent 的 Planner → Tool → Verify；
4. 模型失败、Prompt Injection 和预算拒绝的失败关闭；
5. worker 接管 Span Link 与旧 lease fencing；
6. Grafana 可观测性；
7. 签字评测索引和 GitHub Actions required checks；
8. 如实说明当前数据范围和未完成项。
