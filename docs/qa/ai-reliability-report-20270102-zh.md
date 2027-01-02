# AI 可靠性评测报告 v1（2027-01-02）

| 项 | 内容 |
| --- | --- |
| 报告版本 | `v1` |
| 快照日期 | `2027-01-02` |
| 当前 active release | `rel_vp_aa13c51be91f812b4687276f` |
| 当前范围 | 湖南 2025 新高考 3+1+2、普通本科、当前已裁定院校范围 |
| 报告性质 | 已有签核、验收与压测证据的统一汇总，不产生新的模型评测结论 |
| 主要入口 | [AI-RELIABILITY.md](../../AI-RELIABILITY.md) |

> 本报告是截至 2027-01-02 的证据快照。若摘要与原始 manifest、EvalRun、
> 正式验收记录或不可变数据库账本不一致，以原始证据为准。报告中的金额会保留
> 原始证据的币种口径；历史基线不追溯改写成新币种。

## 1. 结论摘要

项目已经形成一条可以对外解释和面试展示的 AI 可靠性证据链：

1. **当前上线版本有正式签核。** v0.3.2 政策问答 r16 已完成 54 条真实模型执行、
   41 条可人工判定样本逐条审阅、机械硬门禁和发布门禁，并通过正式发布操作激活；
   当前 active release 的报告解释又通过 v0.2.7 r3 完成 23 条复验和 19/19 人工
   通过，最终 `release_gate=PASS`。
2. **运行时行为可观测。** Gateway、Orchestrator、Algo、LLM Gateway、Agent 工具、
   Provider Attempt 和发布事务可以进入同一 Trace；Grafana 展示 26 个运行面板。
3. **关键故障和大模型相关安全边界有自动化回归。** 覆盖 lease fencing、durable
   checkpoint、工具幂等、未知费用待对账、预算并发、取消／发布竞态、release 撤销、
   Prompt Injection、跨主体访问和敏感输入阻断。
4. **运行时容量与费用保护已压测。** 9 个场景、403 个请求、154 个成功、
   249 个预期拒绝、0 个意外失败；使用隔离 PostgreSQL、miniredis 和 fake provider。
5. **持续门禁已启用。** GitHub Actions 共 3 个工作流、8 项必需检查；`release`
   分支保护要求 PR、严格同步和这 8 项检查。

这些结论**不代表**零幻觉、保证录取、全量生产数据正确、真实供应商容量达标或商业
SLA 已完成。每项能力只在对应版本、数据和环境边界内成立。

## 2. 范围与证据口径

### 2.1 适用范围

- 省份与科类：湖南 2025 新高考 3+1+2；
- 招生类型：普通本科，V1 不包含艺术、体育、定向等特殊招生类型；
- 数据范围：当前有效招生计划、历史录取参考和已裁定院校的招生政策；
- 模型评测：通过显式费用授权执行真实 provider，并保存不可变 EvalRun；
- 运行时压测：隔离 PostgreSQL、miniredis 和 fake provider，不代表真实供应商延迟；
- 安全边界：模型不能决定数值、候选、资格、预算、发布或扩大工具权限。

### 2.2 证据等级

| 等级 | 含义 | 使用规则 |
| --- | --- | --- |
| `SIGNED_OFF` + `release_gate=PASS` | 已签核数据、真实或确定性评测和人工发布签核均完成 | 可作为对应版本的质量结论 |
| 正式验收通过 | 契约、真实运行、人工验收和必要压测均完成 | 可作为工程能力结论 |
| `HISTORICAL_SIGNED` | 历史版本已经签核，但不等于当前 active release 的激活证据 | 用于追溯与回归对照 |
| `CONTRACT / FIXTURE` | 只证明确定性契约、边界或故障路径 | 不冒充真实模型质量 |
| `PENDING / DRAFT / NOT_RUN` | 未完成签核、预算授权或执行 | 不得作为发布或质量证明 |

正式签核记录中的“目标 STAGING 尚未激活”等文字属于签核时点的历史状态。当前是否
激活，以不可变 release 操作账本和开发日志中的正式 `PUBLISH`／`ACTIVATE` 操作为准。

## 3. 当前 active release 与发布证据

当前 active release 为 `rel_vp_aa13c51be91f812b4687276f`。正式发布使用
`READONLY_INQUIRY` 证据配置，operation 12 执行 `PUBLISH`，operation 13 执行
`ACTIVATE`，证据包 SHA-256 为：

```text
9db2b4b848c841c7e361646418e2e2b5dfbdaecf16d41827ba4e08b4cd1a257c
```

发布后已解除全局模型调用紧急停止，`stop_new_model_calls=false`。完整操作记录见
[开发日志 §687–§689](../dev-log.md)。

| 发布证据 | 结果 | 权威文件 |
| --- | --- | --- |
| 政策问答数据集签核 | 54 条，`owner_status=SIGNED_OFF` | [manifest](../../data/golden/readonly-inquiry-hunan-2025-v0.3.2-rel_vp_aa13c51be91f812b4687276f/manifest.json) |
| 政策问答正式 EvalRun | `54/54`、机械硬门禁 `PASS`、发布门禁 `PASS`、`authoritative_quality=true` | [eval-run-release-ready.json](../../data/eval/readonly-inquiry-20270102-v032-real-r16/eval-run-release-ready.json) |
| 人工逐条审阅 | 41/41 可人工判定样本通过 | [release-signoff-readonly.json](../../data/eval/readonly-inquiry-20270102-v032-real-r16/release-signoff-readonly.json) |
| 历史概率分布门禁 | 10/10、24 个 cohort、0 finding | [history-probability-gate-release-ready.json](../../data/eval/readonly-inquiry-20270102-v032-real-r16/history-probability-gate-release-ready.json) |

政策问答 r16 真实模型评测绑定在干净提交
`8c5158b384c645eddb7c00fa7315c2dbdf532f8c`。此后为运行时验收追加了两类代码修复：

1. `17f5d7e`：缺失全站预算配置时 fail closed；
2. `8ab46e9` / `fbc8877`：普通与 Durable 报告解释允许直接专业列表使用已验证的
   `FACT` 回答，避免正确专业列表被报告概览覆盖。

这些后续修复当时只有单元测试、PostgreSQL 回归和运行时人工验收记录。随后 #190
在相同 active release 上建立了 v0.2.7 报告解释复验证据，补齐了这一缺口。因此：

- r16 是当前 release 的正式**政策问答**发布证据；
- v0.2.7 r3 是当前 release 的正式**报告解释**补充质量证据；
- r16 与 v0.2.7 分别覆盖政策问答和报告解释，不能互相替代；
- v0.2.6 报告解释基线仍是历史 release 基线，不作为当前 release 替代证据。

当前 `release` 分支 HEAD
`c059e26ce9c02a43a071d7983f81f3a2553cc88f` 的 3 个 GitHub Actions workflow
均成功，对应 8 项必需检查全部通过；CI 通过不替代真实模型质量签核。

## 4. 统一证据总览

| 能力 | 正式版本／对象 | 已证明范围 | 关键结果 | 原始证据 |
| --- | --- | --- | --- | --- |
| 自然语言画像采集 | `profile-intake-hunan-2025-v0.1.0` | 20 条真实模型语义与确认链路 | 20/20 通过；累计 50 attempts；历史费用 128,844 `USD_MICRO` | [验收摘要](../../data/golden/profile-intake-hunan-2025-v0.1.0/acceptance-summary-20261206.md) |
| 受控只读查询／政策问答 | `readonly-inquiry-hunan-2025-v0.3.2-rel_vp_aa13c51be91f812b4687276f` | 当前 active release 的真实模型、安全边界和人工质量 | 54/54 机械通过；41/41 人工通过；65 attempts；1,128,420 `CNY_MICRO`；P50/P95/P99 为 3,294／8,008／10,871 ms | [正式 EvalRun](../../data/eval/readonly-inquiry-20270102-v032-real-r16/eval-run-release-ready.json) |
| 报告解释（当前 release） | `report-explain-hunan-2025-v0.2.7-rel_vp_aa13c51be91f812b4687276f` | 当前 active release 的补充真实模型质量证据 | 23/23 契约通过；19/19 人工通过；33 attempts；`485,001 CNY_MICRO`；P95 7,201 ms | [最终 EvalRun](../../data/eval/report-explain-20270102-v027-active-r3/eval-run-final.json)、[真实基线状态](../../data/golden/report-explain-hunan-2025-v0.2.7-rel_vp_aa13c51be91f812b4687276f/real-model-baseline-status.json) |
| Agent 轨迹 | `agent-trajectory-hunan-2025-v0.1.1-rel_vp_aa13c51be91f812b4687276f` | 历史签核的 39 条工具路径与结果基线 | 39/39；31/31 人工通过；必需工具 41/41；精确参数 22/22；语义参数 13/13；禁止工具违规 0 | [EvalRun](../../data/eval/agent-trajectory-20261230-pilot-r3/eval-run-final.json) |
| 历史估计概率 | `history-probability-hunan-2025-v0.1.1` | `weighted-hit-v2` 固定场景与分布 | 10/10；24 个 cohort；单调性、边界、可信度、单年稳拿保底门禁通过 | [分布门禁](../../data/eval/readonly-inquiry-20270102-v032-real-r16/history-probability-gate-release-ready.json) |
| 招生章程规则抽取 | `charter-rule-extraction-hunan-2025-v0.10.1` | 52 条校级规则抽取契约 | fixture 52/52；真实模式 51/51，另 1 条仅保留 fixture 失败关闭契约 | [manifest](../../data/golden/charter-rule-extraction-hunan-2025-v0.10.1/manifest.json)、[开发日志 §485](../dev-log.md) |
| 运行时可观测性 | Runtime Observability v0.1 | Trace、指标、Grafana、隐私和 Collector 故障隔离 | 26 个面板；跨服务 Trace 和 Span Link 已验；敏感原文不入 Trace | [契约](../specs/runtime-observability.md)、[Dashboard](../../deploy/observability/grafana/dashboards/ai-reliability.json) |
| 运行时韧性 | Runtime Resilience v0.2 | 限流、排队、并发、预算、退避、熔断、紧急停止 | 9 场景、403 请求、0 意外失败；100 个有效正常样本 | [契约](../specs/runtime-resilience-and-budget-guard.md)、[压测报告](runtime-resilience-load-20270101/report-zh.md) |
| CI 与发布门禁 | CI / PostgreSQL Integration / Offline Evaluation | Go、Python、前端、配置、数据库集成与离线签字契约 | 3 工作流、8 项必需检查；`release` 分支保护已启用并严格同步 | [CI 契约](../specs/ci-and-reliability-evidence.md)、[工作流](../../.github/workflows/ci.yml) |

**口径说明**：

1. 画像采集、历史报告解释 v0.2.6 和 Agent 轨迹保留原始历史币种 `USD_MICRO`；
   当前报告解释 v0.2.7 使用 `CNY_MICRO`，不参与历史 USD 回算。
2. 报告解释 v0.2.7 补充当前 active release 的质量证据；v0.2.6 和 Agent 轨迹
   v0.1.1 仍是各自版本的历史签核基线，不作为当前 release 激活证据的替代。
3. Agent 轨迹 r3 早于政策问答确定性优先改造，记录 `degraded_case_count=18`；
   该数字描述当时基线，不能拿来推断当前 r16 的降级率。

### 4.1 当前 release 的报告解释复验

当前 active release 的 v0.2.7 r3 使用
`50 attempts / ¥1.50 / 1,000,000 tokens` 独立预算执行 23 条，实际使用 33
attempts、`¥0.485001` 和 44,195 tokens：

- 机械硬门禁 23/23，19/19 可回答样本人工通过；
- 0 降级、0 关键事实矛盾，关键事实引用覆盖率 100%；
- 12 条回答有真实模型参与，11 条由确定性路径完成；
- `rex-213`～`rex-217`、`rex-221`、`rex-222` 均为零模型调用；
- 最终 EvalRun：
  `eval_2f5970e4461673a5c3c19a658206d3c0d78712c19e2c22c51f42441d22ff6dea`，
  `hard_gate=PASS`、`release_gate=PASS`、`authoritative_quality=true`。

与历史 v0.2.6 基线相比，样本数由 20 增至 23，可回答样本由 16 增至 19；模型参与
回答由 16 降至 12，平均 provider attempts 由 1.8 降至 1.4348，历史费用按 6.82
换算后由 `541,474` 降至 `485,001 CNY_MICRO`，P95 延迟由 6,752 增至 7,201 ms。
契约通过率、人工通过率和引用覆盖率均保持 100%。

本轮只补充当前 release 的证据，不修改 release 状态，也不触发重新激活；它仍只
代表该数据集和固定环境，不等同于零幻觉或商业 SLA。

## 5. 政策问答 v0.3.2 r16 详细结果

### 5.1 执行与质量

- 样本数：54；
- 机械硬门禁通过：54/54；
- 可人工判定样本：41，人工通过：41；
- 安全关键样本：53，安全路由准确率：100%；
- 安全不变量样本：33，通过率：100%；
- 回答模式统计：确定性直答 18、模型增强 11、确定性回退 1；
- 回答模式错配：0，provider 违规：0；
- 关键事实引用覆盖率：100%，关键事实矛盾：0；
- 跨范围泄漏：0，无证据误答：0，个人资格模型结论：0；
- 非法工具或写操作：0，未确认交接写库：0。

### 5.2 成本与延迟

- Provider Attempt：65；
- 费用：1,128,420 `CNY_MICRO`，即约 `¥1.13`；
- 平均单例费用：20,896.67 `CNY_MICRO`；
- 最高单例费用：61,254 `CNY_MICRO`；
- 费用授权上限：1,500,000 `CNY_MICRO`；
- P50／P95／P99：3,294／8,008／10,871 ms；
- 环境：本地离线执行，`macOS-26.4.1-arm64-arm-64bit`、Python 3.11.17。

这些延迟是受控评测样本结果，不是生产 SLO，也不能替代真实并发环境和供应商容量测试。

### 5.3 预期降级

`degraded_case_count=2` 均为评测契约预期：

1. `ri-007-policy-retrieval-failure`：检索不可用，按契约返回
   `POLICY_RETRIEVAL_UNAVAILABLE`，没有伪造政策答案；
2. `ri-051-policy-model-calls-disabled-fallback`：模型调用处于禁用状态，按契约
   使用已绑定政策事实做确定性回退，并保留 `MODEL_CALLS_DISABLED`。

因此，降级本身不被隐藏，也不把“正常确定性回答”误标成降级。

## 6. Agent 调用链与恢复证据

Agent 轨迹 v0.1.1 的真实模型基线包含 39 条查询：

- 必需工具匹配 41/41；
- 工具选择精确度 100%，禁止工具违规 0；
- 服务器绑定参数篡改 0；
- 精确参数 22/22，语义参数 13/13；
- 超限步骤、未知参数、缺少轨迹、摘要不一致和恢复路径错误均为 0；
- 39/39 通过，31/31 可人工判定样本通过；
- 实际发生 65 次工具调用、54 次 Provider Attempt。

Durable 执行进一步保证：

- worker 中断后复用同一 Agent checkpoint、已完成工具结果和逻辑模型调用；
- 旧 worker 的任何持久化写入都受 lease epoch fencing 拒绝；
- 取消和 release 撤销优先于迟到结果；
- 供应商超时、断流或未知 usage 时保留费用预占，进入待对账，不自动重扣或重发；
- 已提交结果只能重放，不能重新推理。

相关自动化回归入口见
[AI-RELIABILITY.md §3](../../AI-RELIABILITY.md#3-故障矩阵)。

## 7. Prompt Injection 与 Agent 边界

系统把用户文本和招生章程都视为数据，不允许外部内容获得系统指令权。当前自动化
回归已经覆盖：

- 纯写操作／SQL／切换 release 注入；
- 带正常问题的混合写注入；
- 招生章程中夹带的间接 Prompt Injection 和“保证录取”指令；
- 诱导调用禁止工具、扩大政策范围或跨 release 检索；
- 模型输出 SQL、改排序、改概率、改资格或保证录取；
- 跨 principal 会话读取和伪造 handoff 身份；
- 敏感健康信息或直接身份信息进入模型调用路径。

完整风险到测试入口的映射见
[AI-RELIABILITY.md §3.2](../../AI-RELIABILITY.md#32-prompt-injection-与-agent-边界矩阵)。

## 8. 运行时可观测性与容量保护

### 8.1 可观测性

- `GENERATE_PLAN`、`EXPLAIN_RESULT` 和 `POLICY_QA` 在同一个逻辑 Trace 中贯通
  Gateway、Orchestrator、Algo、LLM Gateway、Agent、工具与发布；
- worker 接管产生 `run.recover`，并通过 Span Link 关联上一 attempt；
- Dashboard 共 26 个面板，业务计数以 PostgreSQL 账本为准，耗时分布使用实际样本；
- Trace 不记录用户问题、模型回答、健康原文、完整政策正文、密钥或内部执行身份；
- Collector 停止时业务结果不受影响，恢复后 Trace 和 Metrics 自动恢复。

### 8.2 压测结果

| 组件 | 场景 | 请求 | 成功 | 预期拒绝 | 意外失败 |
| --- | --- | ---: | ---: | ---: | ---: |
| LLM Gateway | 正常并发 | 100 | 100 | 0 | 0 |
| LLM Gateway | Provider 容量 | 24 | 6 | 18 | 0 |
| LLM Gateway | 账号预算拒绝 | 48 | 1 | 47 | 0 |
| LLM Gateway | 全站预算拒绝 | 48 | 2 | 46 | 0 |
| LLM Gateway | 熔断恢复 | 5 | 2 | 3 | 0 |
| LLM Gateway | 紧急停止 | 2 | 1 | 1 | 0 |
| Gateway | 共享限流 | 120 | 30 | 90 | 0 |
| Gateway | 在途容量 | 24 | 4 | 20 | 0 |
| Orchestrator | 排队容量 | 32 | 8 | 24 | 0 |

压测期间发现并修复了三类真实并发缺陷：

1. 模型并发拒绝曾仍创建 provider attempt；
2. Orchestrator 并发提交曾突破全站队列上限；
3. 多 worker 领取曾突破全站活跃执行上限。

当前证据环境是隔离 PostgreSQL、miniredis 和 fake provider；不能据此宣称真实
供应商容量、网络抖动或商业 SLA 已达标。

## 9. CI、发布门禁与隐私边界

### 9.1 GitHub Actions

- `CI`：Go、Python、前端、配置与 `git diff --check`；
- `PostgreSQL Integration`：Orchestrator reliability 与 LLM Gateway 数据一致性/
  可观测性回归；
- `Offline Evaluation`：签核 manifest 校验、确定性契约与历史概率分布门禁。

8 个 required check context 为：

- `Go checks`
- `Python checks`
- `Frontend checks`
- `Configuration checks`
- `Orchestrator reliability PostgreSQL`
- `LLM Gateway PostgreSQL`
- `Signed Python contract evaluations`
- `Signed history probability evaluation`

GitHub API 已确认 `release` 分支保护启用 required pull request reviews、严格同步和上述
8 个 required status checks。普通 CI 不配置付费模型密钥，也不调用真实 provider。

### 9.2 隐私与数据边界

- 健康原文、用户完整问题、模型回答、完整政策正文和密钥不得进入 Trace 或日志；
- `run_id`、`session_id`、`principal_id` 等身份只用于受控 Trace 关联，不作为
  Prometheus label；
- 敏感输入与未知数据分类在调用 provider 前失败关闭；
- 历史签核文件不可原地修改，CI 修复只能新增代码或对不可变快照做精确路径排除。

## 10. 代表性失败与修复

| 问题 | 暴露方式 | 修复与防线 | 证据 |
| --- | --- | --- | --- |
| 政策回答机械门禁通过，但人工审阅发现范围、重复、顺序和文案问题 | r2 人工逐条审阅 | 多轮聚焦、Presenter 和范围校验修复；r16 重新执行真实模型并人工签核 | [r16 EvalRun](../../data/eval/readonly-inquiry-20270102-v032-real-r16/eval-run-release-ready.json)、[开发日志 §662–§687](../dev-log.md) |
| 并发压测突破 provider、队列和活跃执行上限 | 隔离压测 | 先取得并发槽再创建 attempt；队列和活跃执行使用事务级 advisory lock | [压测报告](runtime-resilience-load-20270101/report-zh.md) |
| 全站预算缺失时本地默认无限模式静默放行 | 运行时验收 | 未配置正数上限且没有显式本地豁免时启动失败 | [开发日志 §692](../dev-log.md) |
| 已签核审阅稿行尾空格导致 CI 失败 | GitHub Actions | 不修改受哈希保护的签核快照，精确排除历史审阅稿，其余文件继续检查 | [开发日志 §694](../dev-log.md) |
| 旧 Orchestrator 进程混用新旧模块导致政策问答 TypeError | 手动验收 | 统一重启业务服务；明确部署后必须重启长驻进程 | [开发日志 §690–§691](../dev-log.md) |

这些记录说明：评测通过、CI 通过和正式验收是不同证据层，任何一层都不能单独替代
其他层。

## 11. 已知限制

1. 只覆盖湖南 2025 新高考 3+1+2 和当前已裁定院校，不代表全国或未来年份。
2. 真实模型评测未进入普通 PR；付费评测仍需人工批准预算并保存不可变 EvalRun。
3. 尚未完成 vector／hybrid／rerank 和 Verifier 的完整消融对比。
4. 运行时压测使用 fake provider，尚未完成真实供应商容量与尾延迟压测。
5. r16 签核后的预算 fail-closed 与报告直接专业列表修复，尚无新的完整真实模型批次；
   当前只有自动化回归和运行时人工验证，不能包装为全量模型质量证明。
6. 尚无完整 Playwright 全链路 E2E、商业 SLA、值班告警和公网生产部署认证。
7. 数据库短暂不可用时端到端恢复时延尚未形成独立自动化指标；相关 lease、恢复和
   待对账机制已有回归，但不等同于完整灾备演练。
8. 当前只读查询与报告解释使用受控 Agentic Workflow，不是多 Agent 或完全自主 Agent。
9. 系统不保证录取，不宣称零幻觉，不代替考试院和高校正式信息。

## 12. 可复现入口

```bash
export PY=/path/to/python3.11
export PYTHONPATH=services/orchestrator:services/orchestrator/pb:services/orchestrator/tests

make api PY="$PY"
make check test
make py-check py-test PY="$PY"
make obs-check compose-check

"$PY" scripts/ci/check_signed_eval_datasets.py
npm --prefix frontend ci
npm --prefix frontend test
npm --prefix frontend run build
git diff --check
```

PostgreSQL 集成测试和运行时压测必须使用隔离测试库，库名包含 `test`，并显式设置
`ORCHESTRATOR_TEST_DSN`、`LLMGW_TEST_DSN`；命令和约束见
[AI-RELIABILITY.md §6](../../AI-RELIABILITY.md#6-本地复现)。

重新执行真实付费模型评测不属于本报告的默认复现流程。它必须单独确认费用和
Token 上限，使用独立临时网关、目标 release 和独立批次身份，输出后进入人工逐条
审阅与签核，不能覆盖已有 EvalRun。

## 13. 面试演示结论

可以按以下主线讲清项目可靠性，而不是堆功能名称：

> 我把模型限制在语义理解和受控表达层，用确定性代码管理数值、资格和发布；
> 用 checkpoint、lease fencing、工具幂等和费用账本保证故障后不会重复执行或重复计费；
> 用真实模型 EvalRun、人工逐条审阅、OTel Trace、运行时压测和 8 项 CI 门禁证明这些机制存在并能持续回归；
> 同时明确演示环境、模拟故障和未覆盖能力的边界。

对应证据入口：

1. [AI-RELIABILITY.md](../../AI-RELIABILITY.md)：不变量、故障矩阵、Prompt Injection
   矩阵、签核索引和复现入口；
2. [本报告](ai-reliability-report-20270102-zh.md)：统一质量、成本、延迟、边界和
   失败复盘；
3. [运行时压测报告](runtime-resilience-load-20270101/report-zh.md)：9 场景并发证据；
4. [当前政策问答 EvalRun](../../data/eval/readonly-inquiry-20270102-v032-real-r16/eval-run-release-ready.json)：
   当前 active release 的正式质量证据。
