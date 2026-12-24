# 完整条款上下文 v5/v6 影子验证、启用与回退运行手册

日期：2026-12-24

本手册对应 Ticket #126（v5）与 Ticket #132（v6 门禁及 v6 → v5 回退）。它只规定部署后
由人工执行的取证、签核、启用和回退步骤；代码提交不代替真实影子批次、真实模型评测、
人工签核或 ACTIVE policy 切换。

## 1. 固定版本与边界

| 角色 | 配置 |
| --- | --- |
| 基线抽取 | `source-unit-v4`、`m8_rule_extract_units@v13`、Schema `m8_rule_extract_units_v8@v1` |
| 候选抽取 | `source-unit-v5`、`m8_rule_extract_units@v14`、Schema `m8_rule_extract_units_v9@v1` |
| v6 候选抽取 | `source-unit-v6`、`m8_rule_extract_units@v15`、Schema `m8_rule_extract_units_v9@v1` |
| 来源单元 | `source-units-v5`、`hard-cues-v5` |
| 候选预筛 | `m8_rule_prefilter_units@v5`、Schema `m8_rule_prefilter_units_v2@v2` |
| 上下文上限 | `clause_context_max_input_chars=12000`（可按 policy 配置调整，必须为正整数） |
| 模型 | `deepseek-flash`（以当前已发布 release 的 `rule_extract` / `rule_prefilter` 路由为准） |

硬性边界：

- 不原地修改历史 policy、历史批次、历史检查点或已签核证明。
- 影子运行前后必须保持当前 ACTIVE policy 完全不变。
- 不为保定学院或其他学校增加特例开关；三类章程覆盖由通用报告门禁校验。
- 仅凭脚本化 fixture、调用方传入的 `PASS` 字典或未签署报告不能启用 v5 或 v6。
- v6 回退只创建新的 `SOURCE_UNIT / source-unit-v5` policy；原有
  `SOURCE_UNIT / source-unit-v4` 紧急回退继续保留。

## 2. 部署前准备

### 2.1 备份与迁移

1. 对目标数据库做完整备份，并执行 `pg_restore --list` 校验可读。
2. 确认迁移
   `149_rule_extraction_clause_contexts.sql`、
   `150_rule_extraction_prefilter_context_identity.sql`、
   `151_clause_context_input_limit.sql`、
   `152_rule_extraction_checkpoint_context_fallbacks.sql`
   已按序应用。Ticket #126 不新增数据库迁移。
3. 记录当前唯一 `ACTIVE` policy 的完整行快照；确认没有在途抽取批次。

### 2.2 配置 release

在已发布配置基础上创建新的 release，并确认以下配置均为 `ACTIVE`：

- Prompt：`m8_rule_extract_units@v14`、`m8_rule_reextract_units@v14`、
  `m8_rule_prefilter_units@v5`；
- Schema：`m8_rule_extract_units_v9@v1`、`m8_rule_prefilter_units_v2@v2`；
- `rule_extract` 与 `rule_prefilter` 路由均指向 `deepseek-flash`，并保留现有授权模型
  白名单；
- 发布后的 release 为 `PUBLISHED`，且不得覆盖历史 release。

### 2.3 隔离影子策略

为基线 v4 和候选 v5 分别准备**非 ACTIVE**的 `SOURCE_UNIT + SHADOW` 隔离 policy：

- v4 基线：`source-unit-v4 / v13 / schema_version=v1 / source-units-v5 /
  hard-cues-v5 / prefilter_mode=SHADOW / prefilter v4 / schema v1 / model=deepseek-flash`；
- v5 候选：`source-unit-v5 / v14 / schema_version=v1 / source-units-v5 /
  hard-cues-v5 / prefilter_mode=SHADOW / prefilter v5 / schema v2 /
  clause_context_max_input_chars=12000 / model=deepseek-flash`。

按既有隔离策略流程以 `SUPERSEDED` 归档态写入，不能占用唯一 ACTIVE 行。若已有同来源快照的
v4 真实批次，优先复用它作为基线，不必重复消耗 v4 模型调用。

## 3. 运行真实影子对比

### 3.1 选择章程

影子批次必须覆盖下列三类真实章程，并要求基线批次与 v5 候选批次具有相同的
`source_snapshot_sha256`：

1. 无 `第X条` 的编号章程（如保定学院）；
2. 普通 `第X条` 章程；
3. 含表格或附件的章程。

优先在同一导入批次中放入三份章程，使一份报告同时覆盖三类；也可以按同一
`source_snapshot_sha256` 的已签核批次逐类核对，但最终用于启用的报告必须满足三类覆盖。

### 3.2 复用既有 v4 基线并运行 v5 影子

```bash
PYTHONPATH=services/orchestrator/pb:services/orchestrator:scripts \
  /Users/francis/miniconda3/envs/ai-gaokao-counselor/bin/python3 \
  scripts/run_charter_clause_context_shadow.py \
  --dsn "$ORCHESTRATOR_TEST_DSN" \
  --gateway 127.0.0.1:9001 \
  --config-release-id "$CONFIG_RELEASE_ID" \
  --import-id "$SHADOW_IMPORT_ID" \
  --baseline-batch-id "$V4_BASELINE_BATCH_ID" \
  --shadow-policy-version "$V5_SHADOW_POLICY_VERSION" \
  --created-by "$OPERATOR" \
  --output /private/tmp/charter-clause-context-shadow-20261223.json
```

也可用 `--baseline-policy-version "$V4_SHADOW_POLICY_VERSION"` 成对运行 v4 与 v5 两个隔离
批次。脚本会在运行前后比较完整 ACTIVE policy 快照；任何变化立即失败，也不写入历史
策略、历史批次或证明。

### 3.3 核对报告

报告版本必须是 `complete-clause-context-shadow-v1`。人工至少核对：

1. `coverage_complete=true`，`coverage_categories` 同时包含：
   `NO_ARTICLE_NUMBER`、`ARTICLE_NUMBERED`、`TABLE_OR_ATTACHMENT`；
2. `clause_context_audit.mapping_available=true` 且 `valid=true`；
   `covered_unit_count == source_unit_count`，`uncovered_unit_ids` 与
   `duplicate_assignment_unit_ids` 为空；
   全锁定、未调用模型的条款上下文也会由来源单元和原文确定性重建后计入审计；
3. 保定学院第 13 条的原始行在 `contexts[].member_unit_ids` 中只属于一个完整上下文，
   成员顺序与原文一致；
4. `critical_diffs` 中所有硬规则新增/缺失/变化、资格提醒变化、专业范围变化、证据变化、
   覆盖变化和上下文映射异常均已逐项解释，不能有静默漏抽或错误合并；
5. `metrics` 记录完整条款上下文数、来源单元数、预筛/主模型调用数、失败率、耗时、
   超长降级次数及调用账本成本；`failure_count` 必须为 0。
   `cost_estimate_status=AVAILABLE` 仅在预筛观察、主模型 token、调用费用和价格表均完整时
   成立；否则必须保留 `UNAVAILABLE` 与原因，不得把实际成本当作无预筛基线；
6. `model_mode=REAL_MODEL`，无 fixture 或脚本化替身。
7. 报告记录基线/候选 Prompt、Schema、主模型与预筛模型的实际调用身份、配置 release 和
   `shadow_clause_context_max_input_chars`，且 `model_identity_equal=true`、
   `config_release_equal=true`。

## 4. 签核与持久化证据

### 4.1 签核影子报告

将每个关键差异的处置写入 `decisions.json`：

```json
[
  {
    "diff_id": "<critical_diffs[].diff_id>",
    "decision": "ACCEPTED",
    "note": "核对原文、专业范围和证据后确认该差异符合预期"
  }
]
```

`decision` 只能是 `ACCEPTED` 或 `RESOLVED`，且每项必须说明理由。无关键差异时传入 `[]`。

```bash
PYTHONPATH=services/orchestrator/pb:services/orchestrator:scripts \
  /Users/francis/miniconda3/envs/ai-gaokao-counselor/bin/python3 \
  scripts/sign_charter_clause_context_shadow.py \
  --report /private/tmp/charter-clause-context-shadow-20261223.json \
  --decisions /private/tmp/charter-clause-context-shadow-decisions.json \
  --reviewed-by "$REVIEWER" \
  --output /private/tmp/charter-clause-context-shadow-signed-20261223.json
```

命令会生成 `review_status=PASS` 的新报告并输出 `report_sha256`；原始报告不被修改。

持久化签名报告：

```python
from charter_rule_extraction_rollout import persist_shadow_attestation

row = persist_shadow_attestation(
    dsn,
    batch_id=signed_report["shadow_batch_id"],
    report=signed_report,
    reviewed_by="<REVIEWER>",
    review_status="PASS",
    real_batch=True,
)
```

不得用旧版 v3/v4 影子报告、未签名报告、fixture 批次或调用方自造的哈希替代。

### 4.2 v0.9 真实评测

准备并签核 `charter-rule-extraction-hunan-2025-v0.9` 数据集，manifest 至少固定：

```text
owner_status=SIGNED_OFF
immutable=true
evaluation_stage=SCHOOL_LEVEL_RULE_EXTRACTION
extraction_versions=["source-unit-v5"]
prompt_version="v14"
schema_key="m8_rule_extract_units_v9"
schema_version="v1"
unitization_version="source-units-v5"
hard_cue_inventory_version="hard-cues-v5"
prefilter_prompt_version="v5"
prefilter_schema_version="v2"
prefilter_route_version="rule-prefilter-deepseek-flash-v1"
clause_context_max_input_chars=12000
```

并保证 `DEBUG`、`HOLDOUT` 非空且 `dataset_sha256` 与 manifest 一致。然后显式执行真实评测：

```bash
PYTHONPATH=services/orchestrator/pb:services/orchestrator:scripts \
  /Users/francis/miniconda3/envs/ai-gaokao-counselor/bin/python3 \
  scripts/run_charter_rule_extraction_eval.py \
  --execute-real \
  --dataset data/golden/charter-rule-extraction-hunan-2025-v0.9.0 \
  --dsn "$ORCHESTRATOR_TEST_DSN" \
  --llm-gateway 127.0.0.1:9001 \
  --config-release-id "$CONFIG_RELEASE_ID" \
  --output /private/tmp/charter-rule-extraction-v0.9-real-eval.json
```

报告必须满足：

- `gate_status=PASS`、`quality_mode=REAL_MODEL`、`authoritative_quality=true`；
- `hard_recall=1.0`、`high_risk_recall=1.0`、范围与证据准确率为 1.0；
- `unsafe_scope_expansion_count=0`、`unlocatable_evidence_count=0`、
  `unresolved_unit_count=0`、`critical_failed_case_ids=[]`；
- 预筛至少产生一个 `SAFE_SKIP` 候选，且 `false_safe_skip_count=0`、
  `missed_rule_count=0`、`missed_evidence_count=0`；
- 无未知费用、未超预算，`DEBUG` 与 `HOLDOUT` 均有结果。

在隔离环境完成一次“创建 v4 policy → 切换 → 新 policy 回退”演练后，将演练结论
`rollback_drill_status="PASS"` 写入最终真实评测报告，再调用 `persist_eval_attestation`
落库。不得在正式证据中伪造演练结论。

### 4.3 上下文预筛质量证明

上下文预筛证明必须同时绑定上述真实评测证明和 v5 完整条款影子证明：

```python
from charter_rule_prefilter import persist_prefilter_attestation

prefilter = persist_prefilter_attestation(
    dsn,
    eval_attestation_id=eval_row["eval_attestation_id"],
    shadow_review_id=shadow_row["shadow_review_id"],
    verified_by="<REVIEWER>",
    prompt_version="v5",
    schema_version="v2",
    route_version="rule-prefilter-deepseek-flash-v1",
)
```

`persist_prefilter_attestation` 会重新读取不可变评测与影子证明，并核对：

- 评测数据集为 v5、模型为真实模型、零漏判且预算门禁通过；
- 影子报告为 `complete-clause-context-shadow-v1`、三类覆盖完整、上下文映射完整、
  无失败单元、所有关键差异已签核；
- 证明的 Prompt v5 / Schema v2 / 路由和上下文版本与 v5 一致。

任一项不满足时证明为 `BLOCKED`，不得继续启用。

## 5. 启用 `source-unit-v5`

仅在 4.1–4.3 全部通过后调用 `activate_rollout_policy`。示意参数：

```python
from charter_rule_extraction_rollout import activate_rollout_policy

# published_skill_sha256 从当前已发布抽取 Skill 读取。
policy = activate_rollout_policy(
    dsn,
    policy_version="<NEW_V5_POLICY_VERSION>",
    mode="SOURCE_UNIT",
    extraction_version="source-unit-v5",
    activated_by="<REVIEWER>",
    evidence={},
    eval_run_identity={
        "eval_attestation_id": eval_row["eval_attestation_id"],
        "report_sha256": eval_row["report_sha256"],
        "config_release_id": "<CONFIG_RELEASE_ID>",
    },
    eval_dataset_version=eval_row["dataset_version"],
    eval_dataset_sha256=eval_row["dataset_sha256"],
    shadow_batch_id=shadow_row["batch_id"],
    shadow_review_sha256=shadow_row["report_sha256"],
    prompt_version="v14",
    schema_version="v1",
    unitization_version="source-units-v5",
    hard_cue_inventory_version="hard-cues-v5",
    clause_context_max_input_chars=12000,
    model_id="deepseek-flash",
    extraction_skill_sha256=published_skill_sha256,
    batch_concurrency=4,
    prefilter_mode="ENABLED",
    prefilter_prompt_version="v5",
    prefilter_schema_version="v2",
    prefilter_route_version="rule-prefilter-deepseek-flash-v1",
    prefilter_attestation_id=prefilter["attestation_id"],
    prefilter_max_units_per_request=32,
    prefilter_repack_enabled=True,
)
```

该函数会重新从数据库读取不可变证明并重算门禁，然后在同一事务中：

激活门禁会逐项比对候选 policy 与评测/影子证据：Prompt v14 / Schema v9、来源单元与硬提示
版本、预筛 v5/v2 与路由、`clause_context_max_input_chars`、主模型/预筛模型身份和配置
release。任何一项不一致都会以 `CHARTER_RULE_ROLLOUT_ACTIVATION_BLOCKED` 失败关闭。

1. 将当前 ACTIVE policy 标记为 `SUPERSEDED`；
2. 插入新的 v5 `ACTIVE` policy；
3. 保存 v5、预筛 v5/v2、上下文上限、证明 ID 与完整版本字段。

历史 policy、历史批次、历史检查点和已签核证明保持不变。激活后重启/重新加载抽取服务，
确认新批次使用 v5；历史批次继续按原版本重放。

## 6. 回退到 `source-unit-v4`

发现 v5 影子/真实批次异常时，不修改 v5 policy，也不改代码回滚，而是创建新的 v4 policy：

```python
from charter_rule_extraction_rollout import (
    activate_rollback_to_source_unit_v4_policy,
)

rollback = activate_rollback_to_source_unit_v4_policy(
    dsn,
    policy_version="<NEW_V4_ROLLBACK_POLICY_VERSION>",
    activated_by="<REVIEWER>",
    reason="<可审计的回退原因>",
    source_policy_version="<历史已证明 v4 policy_version>",
)
```

`source_policy_version` 建议填写上一份已证明的 v4 policy，使回退同时恢复其 Prompt/Schema、
并发、上下文上限和预筛配置。若省略，则使用 `source-unit-v4 / Prompt v13 / Schema v1`
且关闭预筛的安全默认配置。新 policy 的 `predecessor_policy_version` 指向被替换的 v5
policy，所有历史数据保持不变。

## 7. 启用后验收

- 唯一 ACTIVE policy 为新的 v5 policy，旧 policy 为 `SUPERSEDED`；
- v0.9 真实评测、完整条款影子、上下文预筛三份不可变证明均回读 `PASS`；
- 影子报告的 `coverage_complete`、三类类别和上下文映射审计均为真，`failure_count=0`；
- 新批次记录 `source-unit-v5`、Prompt v14、Schema v9、预筛 v5/v2 和完整上下文计数；
- 历史 v4 批次的结果、检查点、规则和证据未被修改；
- 材料页与规则审核诊断同时显示“完整条款上下文”和“来源单元”两种口径；
- worker 日志显示空队列运行且无新的契约错误或预算异常。

## 8. `source-unit-v6` 门禁与回退（Ticket #132）

本节只启用门禁和回退能力，不执行 v6 激活。正式切换仍需 #133 的真实证据和人工签核。

### 8.1 v6 固定契约

- 抽取：`source-unit-v6 / Prompt v15 / Schema m8_rule_extract_units_v9@v1`；
- 上下文：`complete-clause-context-v3`、12000 字符上限；
- 预筛：Prompt v5 / Schema v2 / `rule-prefilter-deepseek-flash-v1`；
- 真实评测：正式 `charter-rule-extraction-hunan-2025-v0.10.1`，不得使用
  `-draft`、v0.9 或 fixture 报告；
- 影子：`complete-clause-context-shadow-v2`，固定基线 `v5/v2`、候选 `v6/v3`；
- Skill：`extraction_skill_sha256` 必须与数据库当前唯一 `PUBLISHED` 抽取 Skill
  的内容哈希完全一致。

### 8.2 激活门禁

`activate_rollout_policy` 对 v6 会从数据库重新读取并校验：

1. 正式 v0.10.1 真实评测 `SIGNED_OFF`、`PASS`，且 DEBUG/HOLDOUT、高风险召回、证据、
   范围与单元闭合均满足门禁；
2. v5/v6 影子报告为 v2，v2/v3 分组版本、基线与候选上下文映射审计、模型身份、配置
   release 均一致，`failure_count=0`，所有关键差异已逐项签核；
3. 预筛证明为 `PASS`，同时绑定该 v6 真实评测、v6 影子报告和 v2/v3 双上下文审计；
4. 回退演练结论为 `PASS`，且候选 policy 的抽取版本、Prompt v15、Schema v9、预筛
   v5/v2、12000 字符上限、模型和已发布 Skill 身份全部一致。

缺少任一证明时，激活在写入前失败关闭：不会创建 policy，也不会修改当前 ACTIVE policy。

### 8.3 v6 → 新 v5 回退

发现 v6 异常时，不修改 ACTIVE v6，也不回滚代码，而是创建新的 v5 policy：

```python
from charter_rule_extraction_rollout import (
    activate_rollback_to_source_unit_v5_policy,
)

rollback = activate_rollback_to_source_unit_v5_policy(
    dsn,
    policy_version="<NEW_V5_ROLLBACK_POLICY_VERSION>",
    activated_by="<REVIEWER>",
    reason="<可审计的回退原因>",
    source_policy_version="<历史已证明 v5 policy_version>",
)
```

指定 `source_policy_version` 时，新 policy 复制上一份已证明 v5 policy 的 Prompt/Schema、
模型、Skill、并发、上下文上限和预筛配置；省略时使用 `source-unit-v5 / Prompt v14 /
Schema v1 / prefilter_mode=DISABLED` 的安全默认配置。

回退在同一事务中把当前 ACTIVE v6 标记为 `SUPERSEDED` 并插入新的 ACTIVE v5，保证唯一
ACTIVE；原 v6、旧 v5 policy、历史批次与证明均不被改写。若需更底层紧急降级，继续使用
第 6 节的 `activate_rollback_to_source_unit_v4_policy`。
