# 历史概率与报告解释 release 切换 Runbook

本文说明如何在不改写历史 release、run、报告或解释的前提下，显式启用
`weighted-hit-v2` 与当前 `report-explain-v3`，以及如何兼容旧 `report-explain-v2`
并回退历史路径。

## 1. 固定版本身份

| release manifest 字段 | 旧路径默认 | 新路径 |
| --- | --- | --- |
| `probability_algorithm_version` | `weighted-hit-v1` | `weighted-hit-v2` |
| `probability_parameter_version` | 空字符串 | `weighted-hit-v2-defaults`（或新签核参数版本） |
| `probability_parameters` | 不出现 | 与 golden 完全一致的实际窗口、衰减、阈值和门禁参数 |
| `report_explain_contract_version` | `report-explain-v1` | `report-explain-v3` |

缺少 `runtime_config` 的历史 release 一律按旧路径解释，不补写新字段。新 release 的
`runtime_config` 必须同时包含上述四项；任一未知或缺失都失败关闭。
`weighted-hit-v2-defaults` 只能绑定默认参数值；任何非默认参数都必须使用新的显式参数
版本。算法响应中携带的实际阈值必须与 release 绑定逐项一致，否则正式报告生成失败关闭。

解释契约映射：

| 契约版本 | Plan Prompt / Schema | Answer Prompt / Schema | 模型路由 |
| --- | --- | --- | --- |
| `report-explain-v1` | `m5b_report_explain_plan@v4` / `v3` | `m5b_report_explain_answer@v2` / `v1` | `report-explain-deepseek-v1` |
| `report-explain-v2` | `m5b_report_explain_plan@v4` / `v3` | `m5b_report_explain_answer@v3` / `v1` | `report-explain-deepseek-v1` |
| `report-explain-v3` | `m5b_report_explain_plan@v4` / `v3` | `m5b_report_explain_answer@v4` / `v1` | `report-explain-deepseek-v1` |

## 2. 启用前必须具备的五类证据

以下证据都必须是正式版本；`PENDING_SIGNOFF`、`CONTRACT_STUB`、`NOT_RUN` 或模型替身
不能通过门禁：

1. **算法 golden**：已签核目录（非 `-draft`），manifest 为 `SIGNED_OFF`、
   `immutable=true`，算法/参数与目标 release 一致，文件 hash 与
   `dataset_sha256` 可复算，覆盖 #139 要求的场景以及
   `plan_note_anomaly`，共 10 个固定场景。
2. **分布门禁**：`history-probability-eval-run-v1` JSON，绑定同一 golden
   `dataset_version/dataset_sha256`，`hard_gate_status=PASS`、
   `release_gate_status=PASS`、`authoritative_quality=true`，分布 finding 为零；
   `thresholds` 必须与 golden/release 参数一致，且 `git_sha` 非全零、
   `worktree_dirty=false`。
3. **真实模型解释评测**：`report-explain-eval-run-v2` JSON，
   `execution.execution_mode=REAL_MODEL`、数据集 `SIGNED_OFF`、
   `authoritative_quality=true`、release/contract 身份匹配，且已写入
   `eval_run_record`，不是临时文件；全部可回答且非降级的 `ANSWERED` 样本必须均有
   provider-backed 执行，`git_sha` 必须非全零、工作树干净，并与分布门禁的 `git_sha`
   完全一致。
4. **真实模型基线状态**：
   `schema_version=report-explain-real-baseline-status-v1`、`status=COMPLETED`、
   `execution_mode=REAL_MODEL`，并引用第 3 项相同的 `eval_run_id` 与
   `result_sha256`。
5. **人工签核**：JSON 记录签核人、时间、`decision=APPROVED`、三类版本以及前四项
   文件 SHA-256。

人工签核文件格式：

```json
{
  "schema_version": "versioned-report-release-signoff-v1",
  "decision": "APPROVED",
  "release_id": "rel_vp_...",
  "probability_algorithm_version": "weighted-hit-v2",
  "probability_parameter_version": "weighted-hit-v2-defaults",
  "report_explain_contract_version": "report-explain-v3",
  "signed_by": "Francis",
  "signed_at": "2026-12-25T18:30:00+08:00",
  "evidence_sha256": {
    "algorithm_golden": "<algorithm golden manifest.json 的 SHA-256>",
    "distribution_gate": "<分布门禁报告的 SHA-256>",
    "report_explain_eval": "<真实解释 EvalRun JSON 的 SHA-256>",
    "real_model_baseline": "<真实模型基线状态 JSON 的 SHA-256>"
  }
}
```

### 2.1 只读查询 release 的正式证据配置

当 release 的主要变更是受控只读查询，激活时使用 `READONLY_INQUIRY` 配置。它
保留算法 golden、分布门禁和人工签核，并用持久化的
`readonly-inquiry-eval-run-v1` 替代 report-explain EvalRun 与旧基线状态：

1. 已签核算法 golden；
2. 与目标 release 参数一致、PASS 且工作树干净的分布门禁；
3. 绑定目标 release、当前 Prompt/Schema 契约和对应数据集的
   `readonly-inquiry-eval-run-v1`；
4. `versioned-readonly-inquiry-release-signoff-v1` 人工签核。

只读查询 EvalRun 必须满足：

- `execution.execution_mode=REAL_MODEL`、数据集 `SIGNED_OFF`；
- `hard_gate_status=PASS`、`release_gate_status=PASS`、
  `authoritative_quality=true`；
- 全部可人工判定样本均已审阅且人工有用率不低于 90%；
- 已持久化到 `eval_run_record`，数据库列与 payload 身份一致；
- 与分布门禁使用相同、非全零的 `git_sha`，且 `worktree_dirty=false`。

人工签核格式：

```json
{
  "schema_version": "versioned-readonly-inquiry-release-signoff-v1",
  "decision": "APPROVED",
  "release_id": "rel_vp_...",
  "probability_algorithm_version": "weighted-hit-v2",
  "probability_parameter_version": "weighted-hit-v2-defaults",
  "report_explain_contract_version": "report-explain-v3",
  "signed_by": "Francis",
  "signed_at": "2026-12-29T18:30:00+08:00",
  "evidence_sha256": {
    "algorithm_golden": "<algorithm golden manifest.json SHA-256>",
    "distribution_gate": "<distribution gate JSON SHA-256>",
    "readonly_inquiry_eval": "<readonly inquiry EvalRun JSON SHA-256>"
  }
}
```

### 2.2 Agent 轨迹 release 的正式证据配置

未来 FR-28 release 使用 `AGENT_TRAJECTORY_EVAL` 配置。它继续要求算法 golden、
分布门禁和人工发布签核，并把以下内容绑定成一个 `AGENT_TRAJECTORY_EVAL` 证据：

1. 目标 release 的 `agent-trajectory-eval-run-v1` 真实模型主集，数据目录已签核，
   `execution.execution_mode=REAL_MODEL`、`authoritative_quality=true`，所有用例
   与人工审阅均通过，费用已由人工确认且总费用不超过确认上限；
2. 同一目标 release 的 `agent-trajectory-eval-run-v1` 故障注入结果，故障数据集
   已签核，`execution.execution_mode=FAULT_INJECTED`、恢复用例不少于 11 条且
   全部通过，不能冒充真实模型质量或产生 provider 调用；
3. 当前 Agent 轨迹的 `agent-trajectory-baseline-signoff-v1`、上一基线的
   EvalRun 与 `agent-trajectory-baseline-signoff-v1`；
4. `agent-trajectory-baseline-diff-v1`，实时复算指标变化、案例回退/改善和新增/
   移除用例；任何指标或摘要被改写都会失败关闭；
5. `versioned-agent-trajectory-release-signoff-v1` 人工发布签核，绑定算法
   golden、分布门禁、主集 EvalRun、当前基线签核、故障 EvalRun、上一基线
   EvalRun/签核与基线 diff 的文件 SHA-256。

主集与故障 EvalRun 都必须持久化到 `eval_run_record`，并与分布门禁使用相同、非
全零的干净 Git 身份。主集的每次 `search_bound_policy` 必须保留可解析且属于同
一次 run 的 `query_ref / replay_ref`；`CONTRACT_STUB`、`PENDING_SIGNOFF`、
缺失或过期查询引用、篡改指标或轨迹摘要、跨 release、代码身份不一致和未确认
费用全部失败关闭。

基线 diff 文件格式：

```json
{
  "schema_version": "agent-trajectory-baseline-diff-v1",
  "current": {
    "release_id": "rel_vp_...",
    "eval_run_id": "eval_...",
    "result_sha256": "...",
    "signoff_sha256": "..."
  },
  "baseline": {
    "release_id": "rel_vp_...",
    "eval_run_id": "eval_...",
    "result_sha256": "...",
    "signoff_sha256": "..."
  },
  "gate_status": {},
  "metric_deltas": {},
  "case_regressions": [],
  "case_improvements": [],
  "added_case_ids": [],
  "removed_case_ids": [],
  "generated_by": "Francis",
  "generated_at": "2026-12-30T16:35:00+08:00",
  "diff_sha256": "..."
}
```

人工发布签核格式：

```json
{
  "schema_version": "versioned-agent-trajectory-release-signoff-v1",
  "evidence_profile": "AGENT_TRAJECTORY_EVAL",
  "decision": "APPROVED",
  "release_id": "rel_vp_...",
  "probability_algorithm_version": "weighted-hit-v2",
  "probability_parameter_version": "weighted-hit-v2-defaults",
  "report_explain_contract_version": "report-explain-v3",
  "signed_by": "Francis",
  "signed_at": "2026-12-30T16:40:00+08:00",
  "evidence_sha256": {
    "algorithm_golden": "...",
    "distribution_gate": "...",
    "agent_trajectory_eval": "...",
    "agent_trajectory_signoff": "...",
    "fault_injected_eval": "...",
    "baseline_eval": "...",
    "baseline_signoff": "...",
    "baseline_diff": "..."
  }
}
```

## 3. 准备 STAGING release

先完成算法 golden 签核和分布门禁报告，然后从当前有效的基础 release 准备新版：

```bash
make versioned-release-prepare \
  DSN='postgresql://...' \
  BASE_RELEASE_ID='rel_current' \
  ACTOR='Francis' \
  ALGORITHM_GOLDEN='data/golden/history-probability-hunan-2025-v0.1.1'
```

该命令会：

- 按 manifest 内容计算新的 `release_id=rel_vp_<sha256[:24]>`；
- 从 golden manifest 读取并固化实际阈值参数到 `runtime_config`；
- 创建 `STAGING` release，不修改基础 release；
- 复制适用范围、组件、政策/模型配置、规则集链接、有效规则版本及当前的省级规则
  激活记录（规则版本键重映射到新 release 的新版本号）；
- 当基础 release 或 `POLICY_SOURCE_RELEASE_ID` 存在政策映射时，固化
  `policy_snapshot` 与 `policy_snapshot_sha256` 到 manifest 并参与
  `release_id` 计算；继承快照时默认沿用原历史检索时点与 `top_k/pool_k`，
  也可显式传 `POLICY_AS_OF`、`POLICY_TOP_K`、`POLICY_POOL_K` 生成新快照；
- 在目标 release 注册当前 `report-explain-v3` 所需的 Plan/Answer Prompt 与 Schema；
- 确认基础 release 已配置 `report_explain` 模型路由。

相同输入重放返回同一 release；manifest 冲突会失败，不覆盖已有内容。

验收库导入真实 2025 招生章程时，使用非破坏性政策快照路径，不重置数据库：

```bash
make real-policy-snapshot-import \
  SOURCE_DSN='postgresql://.../ai_gaokao_counselor' \
  TARGET_DSN='postgresql://.../ai_gaokao_ticket2_test' \
  POLICY_AS_OF='2025-11-19'
```

命令只追加新的不可变文档、chunk set、chunk 与 STAGING 政策快照，不修改 active
release、历史 release 或历史报告。超过 600 字的源分块会无损拆分并只重算子块
BGE embedding，输出按原因统计跳过文档、拆分源块与生成/复用 embedding 数量；
缺失 `school_id` 仅在剥离关闭清单中的章程页面类型后缀、并与 `university.name`
规范化全称唯一匹配时补全，无后缀多校区等歧义项继续跳过。新快照的相关性策略使用
`m4a-relevance-v2-anchors`，只有该版本启用具体限制词锚点门禁；旧 v1 快照保持
原始检索行为。
将输出的 `release_id` 作为
`POLICY_SOURCE_RELEASE_ID` 传入 `versioned-release-prepare`，即可把该快照绑定到
目标业务 release。`activate` 与 `rollback` 都会重新核对目标 release 的 live
政策配置与 manifest 快照；缺失、摘要不一致或索引配置漂移均失败关闭。

## 4. 执行并签核真实模型基线

针对刚生成的 `RELEASE_ID` 创建签核版解释数据集和真实模型执行结果，并持久化
EvalRun：

`report-explain-hunan-2025-v0.2.6` 已由 Francis 签核。后续发布使用 v0.2.6，
将该已签核目录机械绑定到刚创建的 `STAGING` release；v0.2.5 仅作为历史签核版本：

> 注意：v0.2.6 的条款相关性筛选（硬性专业名单与候选专业相交、医学类风险提醒由
> 专业目录兜底）与 v0.2.5 的旧 rex-215 契约不兼容。不得复用 v0.2.5 的旧
> outcomes 或旧 EvalRun。

```bash
PY=/Users/francis/miniconda3/envs/ai-gaokao-counselor/bin/python3
$PY scripts/bind_report_explain_eval_release.py \
  --dataset data/golden/report-explain-hunan-2025-v0.2.6 \
  --output data/golden/report-explain-hunan-2025-v0.2.6-rel_vp_<release-suffix> \
  --release-id '<target-staging-release-id>' \
  --dsn 'postgresql://...' \
  --confirmed-by Francis \
  --confirmed-at '<ISO-8601-with-timezone>'
```

该命令不调用模型，只执行以下只读校验：

- 确认输入评测集为 `SIGNED_OFF`，且输出目录不存在；
- 调用 `PostgresPolicyRetriever.preflight_evaluation` 校验目标 `STAGING`
  release 的 manifest/live 政策快照、embedding 模型与维度；
- 对政策样本按各自的 `scope` 执行真实 hybrid 检索，确认标题、章节、学校、
  来源和原文覆盖已审阅条款；章节路径按章节一致、条号被真实范围覆盖、副标题
  位于真实原文做语义校验；
- 仅把确认命中的真实 `evidence_id` 与 `fact_ref` 写入新绑定目录；预期无证据或
  澄清的样本若意外检索到章程，则绑定失败关闭；
- 具体限制词查询若无法在候选中覆盖用户显式提出的全部维度，则检索返回
  `NO_EVIDENCE`，不得仅凭学校名或宽泛向量相似度返回普通条款；
- 用绑定后的 fixture 回放一次确定性契约门禁，失败则不产出目录。

不能把 fixture 中的语义 ID 直接带进真实模型结果；那会让真实检索的内容哈希
证据身份无法通过机械门禁，也不能为了让门禁通过而改写 outcomes。

先取得目标 `STAGING` release 的固定评测身份：

```bash
$PY scripts/run_report_explain_real_eval.py \
  --dataset data/golden/report-explain-hunan-2025-v0.2.6-rel_vp_<release-suffix> \
  --print-binding
```

正常 `svc-llm-gateway` 继续拒绝 `STAGING` release。真实评测使用独立临时网关进程，
显式传入上一步输出的 release、主体、会话和 attempt 上限；该模式只允许匹配的
`report_explain` 调用，单次逻辑调用最多 1 次 provider attempt，并在账本事务中
硬限制总尝试次数。模型 key 仍只由 LLM Gateway 环境读取。
每个 `batch_id` 使用独立且确定性的评测 `session_id`、预算作用域和 run 身份；
不得复用已耗尽 attempts 的旧会话。重新获得明确授权后应使用新批次，旧批次的
账本和结果保持不变。

临时网关只绑定本机回环地址，执行完毕后立即停止：

```bash
LLM_PROVIDER_MODE=deepseek \
LLMGW_DSN='postgresql://...' \
go run ./cmd/llm-gateway \
  -conf configs/llm-gateway.yaml \
  -grpc-addr 127.0.0.1:19001 \
  -evaluation-release-id '<binding.release_id>' \
  -evaluation-principal-id '<binding.principal_id>' \
  -evaluation-session-id '<binding.session_id>' \
  -evaluation-max-provider-attempts 36
```

当前授权验收执行器另设 `1,300,000 USD_MICRO` 的保守费用上限（按 `1 USD = 7.69
CNY` 仍低于 10 元人民币），并拒绝通过参数提高该上限或 36 次 attempts 上限：

```bash
$PY scripts/run_report_explain_real_eval.py \
  --dataset data/golden/report-explain-hunan-2025-v0.2.6-rel_vp_<release-suffix> \
  --dsn 'postgresql://...' \
  --llm-gateway 127.0.0.1:19001 \
  --output /authorized/real-model-outcomes.jsonl \
  --batch-id <authorized-batch-id>
```

执行器只创建绑定额定 `STAGING` release 的合成 `BLOCKED/REPORT_EXPLAIN_EVAL`
run 与单一预算作用域，不让正常 worker 拾取，也不切换 active release。它保留
`human_reviewed=false`，真实回答必须由人逐条审阅后才能作为发布证据。真实执行器
拒绝 `PENDING_SIGNOFF` 数据集；政策评测集必须注入严格绑定目标 `STAGING` release
的真实 `PostgresPolicyRetriever`，缺少政策快照、embedding 模型或向量路时不会在
provider 调用前静默降级，也不会使用契约 fixture 代替真实检索。

完成真实执行和人工审阅后，再运行：

```bash
make report-explain-eval-real \
  DATASET='data/golden/report-explain-hunan-2025-v0.2.6-rel_vp_<release-suffix>' \
  OUTCOMES='/authorized/real-model-outcomes.jsonl' \
  OUTPUT='/authorized/report-explain-real-baseline.json' \
  DSN='postgresql://...'
```

真实执行必须由独立任务完成并包含人工逐条审阅；普通离线测试、契约 fixture 和模型
替身不能作为启用证据。完成审阅后，把对应基线的
`real-model-baseline-status.json` 更新为 `COMPLETED`，再生成上述人工签核 JSON。

## 5. 发布并切换

```bash
make versioned-release-activate \
  DSN='postgresql://...' \
  RELEASE_ID='rel_vp_...' \
  ACTOR='Francis' \
  ALGORITHM_GOLDEN='data/golden/history-probability-hunan-2025-v0.1.1' \
  DISTRIBUTION_GATE='/authorized/history-probability-gate.json' \
  REPORT_EXPLAIN_EVAL='/authorized/report-explain-real-baseline.json' \
  REAL_MODEL_BASELINE='/authorized/real-model-baseline-status.json' \
  HUMAN_SIGNOFF='/authorized/release-signoff.json'
```

只读查询 release 使用独立入口，禁止把其 EvalRun 传入
`REPORT_EXPLAIN_EVAL`：

```bash
make versioned-release-activate-readonly \
  DSN='postgresql://...' \
  RELEASE_ID='rel_vp_...' \
  ACTOR='Francis' \
  ALGORITHM_GOLDEN='data/golden/history-probability-hunan-2025-v0.1.1' \
  DISTRIBUTION_GATE='/authorized/history-probability-gate.json' \
  READONLY_INQUIRY_EVAL='/authorized/readonly-inquiry-eval.json' \
  HUMAN_SIGNOFF='/authorized/readonly-release-signoff.json'
```

Agent 轨迹 release 使用独立入口；`--dry-run` 只读校验完整证据并返回
`evidence_profile=AGENT_TRAJECTORY_EVAL`，不修改 release 或操作账本：

```bash
make versioned-release-activate-agent-trajectory \
  DSN='postgresql://...' \
  RELEASE_ID='rel_vp_...' \
  ACTOR='Francis' \
  ALGORITHM_GOLDEN='data/golden/history-probability-hunan-2025-v0.1.1' \
  DISTRIBUTION_GATE='/authorized/history-probability-gate.json' \
  AGENT_TRAJECTORY_EVAL='/authorized/agent-trajectory-eval.json' \
  AGENT_TRAJECTORY_SIGNOFF='/authorized/agent-trajectory-signoff.json' \
  FAULT_INJECTED_EVAL='/authorized/agent-fault-injected-eval.json' \
  BASELINE_EVAL='/authorized/previous-agent-trajectory-eval.json' \
  BASELINE_SIGNOFF='/authorized/previous-agent-trajectory-signoff.json' \
  BASELINE_DIFF='/authorized/agent-trajectory-baseline-diff.json' \
  HUMAN_SIGNOFF='/authorized/agent-release-signoff.json' \
  DRY_RUN=1
```

确认 dry-run 通过后去掉 `DRY_RUN=1` 再执行同一命令。`status` 输出始终包含当前
active release 的 `evidence_profile`；目录中无激活记录的旧 release 显示
`LEGACY_UNVERSIONED`，不会追溯补跑或改写历史证据。

`activate` 在一个事务内完成：

1. 校验 release manifest 的 canonical hash 与内容哈希 `release_id`；
2. 校验五类证据及身份/哈希；
3. 校验目标 release 中 Plan/Answer Prompt、Schema 与代码契约摘要一致；
4. 校验真实模型解释 EvalRun 已由 `eval_run_record` 持久化且身份一致；
5. 写入追加式 `PUBLISH` 与 `ACTIVATE` 操作记录；
6. 仅将目标 `STAGING` release 转为 `PUBLISHED`。

任一门禁失败时事务回滚，目标 release 保持原状态，active release 不变。

查看当前状态：

```bash
make versioned-release-status DSN='postgresql://...'
```

## 6. 回滚

```bash
make versioned-release-rollback \
  DSN='postgresql://...' \
  ACTOR='Francis' \
  REASON='real-model regression' \
  EVIDENCE='/authorized/rollback-evidence.json'
```

不指定 `TO_RELEASE_ID` 时回退到最近一次 `ACTIVATE/ROLLBACK` 的
`previous_release_id`。回滚只追加 `ROLLBACK` 记录并切换后续新 run 使用的 active
release：

- 不修改旧 release 的 manifest/status；
- 不重算或覆盖历史 run、结果、报告、解释；
- 历史报告继续按其绑定 release 的冻结事实解释；
- 回滚后的新 run 重新使用旧算法与旧解释契约。

## 7. 失败关闭清单

- `runtime_release_operation` 缺失或所选 release 非 `PUBLISHED`：
  active release 选择失败，不回退猜测；
- golden/分布报告未签核、失败、finding 非零或身份不匹配；
- `git_sha` 全零、工作树脏、算法分布与解释评测代码身份不一致，或实际阈值与
  golden/release 参数不一致；
- 标准配置的解释 EvalRun 或只读查询配置的 EvalRun 为 `CONTRACT_STUB`、
  `authoritative_quality=false`、缺少人工审阅、存在任何非 provider-backed 的
  可回答正常回答、未真实执行或未持久化；
- 真实基线仍为 `NOT_RUN` 或未引用同一 EvalRun；
- 只读查询 EvalRun 与分布门禁的 `git_sha` 不一致，或目标 release 缺少 EvalRun
  契约记录的对话意图 Prompt/Schema；
- Agent 轨迹主集或故障集未签核、为 `CONTRACT_STUB`、故障恢复不完整、查询引用
  缺失/过期、费用未确认、Git SHA 不一致、基线 diff 无法从两份已签核 EvalRun
  复算，或任一 EvalRun 未持久化；
- 人工签核缺失、驳回或任一证据文件哈希不匹配；
- 目标 release 缺少/篡改契约 Prompt、Schema 或模型路由；
- release manifest 与内容哈希 `release_id` 不一致。

当前专用验收库的 `rel_vp_d5061c4067507029d069c417` 已完成五类证据校验、真实模型
基线、人工逐条审阅、operation 2 `ACTIVATE` 与 9 项浏览器端到端验收；验收最后通过
operation 3 `ROLLBACK` 回到旧 release；Francis 确认人工验收后，使用新签核 bundle
经 operation 4/5 重新激活。回滚不修改历史 v2 报告或解释，只影响后续新
run；同一激活证据在回滚后不能重放覆盖较新切换。原 `v0.2.3/` 状态文件保持
`NOT_RUN`，未原地改写。

专用验收库已发布并激活绑定 `report-explain-v3` 的 release
`rel_vp_0d2ccb26cfae2855e1c22628`。其真实模型基线已完成：12/12 机械硬门禁通过、
11/11 可回答样本由 Francis 人工通过、21 次 provider attempts、费用
`41,558 USD_MICRO`；最终 EvalRun 为
`eval_aa332a78156769a91088e8ac37a1691afa4d7ba8815659c99f46b80003e9591f`。
经五类证据与人工发布签核校验后，operation 7 `ACTIVATE` 将 active 从
`rel_vp_d5061c4067507029d069c417` 切换为该 release；原 `v0.2.4/` 状态文件保持
`NOT_RUN`，历史 v2 报告及其解释保持不变。

专用验收库另已准备绑定 `report-explain-v3` 的 STAGING release
`rel_vp_844b0bc4a4f485e3f4f9d2b3`。其 v0.2.6 真实模型基线已完成：20/20 机械硬门禁
通过、16/16 可回答样本由 Francis 人工通过、36 次 provider attempts、费用
`79,395 USD_MICRO`；最终 EvalRun 为
`eval_fd34bcac715aa21844771e5ab04021f45a1fe054cb887bfe6a72f4f717f7b1a6`，
`release_gate=PASS`、`authoritative_quality=true`。五类证据与人工发布签核校验
通过后，operation 9 `ACTIVATE` 将 active 从
`rel_vp_0d2ccb26cfae2855e1c22628` 切换为该 release；原 `v0.2.6/` 状态文件保持
`NOT_RUN`，历史报告及其解释保持不变。
