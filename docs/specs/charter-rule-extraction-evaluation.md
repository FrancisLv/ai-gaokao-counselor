# 章程规则抽取评测、影子对比与切换契约

| 项 | 内容 |
| --- | --- |
| 状态 | 已实现（fixture 与隔离影子切片） |
| 上游 | [PRD §6.3/FR-10/FR-23](../prd.md)、[ADR-0005](../adr/0005-golden-set-human-labeled.md)、[ADR-0062](../adr/0062-charter-rule-extraction-seam-and-coverage-unit.md)、[ADR-0064](../adr/0064-charter-rule-extraction-versioned-rollout.md) |

## 1. 边界

规则抽取质量评测与逐批审核是两层门禁。本文的 golden set 只决定是否允许切换抽取实现；
即使评测通过，某个章程批次的覆盖、证据、范围、批准和发布仍必须分别通过 #59 readiness。

评测和影子报告不能证明全量 2811 份章程已重抽，也不能代替 Francis 对 golden set 或影子差异的
人工签字。

## 2. 不可变 golden set

当前草稿目录：

```text
data/golden/charter-rule-extraction-hunan-2025-v0.2.0-draft/
  cases.jsonl
  manifest.json
```

每个 case 自包含来源文本、可选解析结构、招生计划快照、脚本化模型响应、期望单元处置、
期望规则、期望 offer 和证据。manifest 固化 `cases_sha256`、`dataset_sha256`、case/document
数量、抽取/Prompt/Schema/unitization/hard-cue 版本和显式阈值。修改任何 case 必须复制到新版本。

当前覆盖标签包括：硬规则与提醒同块、25 项长目录、跨单元条件/范围/例外、重复概述、
代码碰撞、精确“商务英语”、无依据全专业、同条件不同范围、第二十四条、中国农业大学多编号
体检限制、语种、单科成绩、性别、毕业状态、特殊计划、HTML/PDF 文本/表格异常，以及 Schema、
缺单元恢复。

## 3. 指标

规则匹配身份为 `rule_type + 规范表达式 + scope_basis + 专业名称集合`；重复率统计再纳入
证据所属规则组。同一语义已确定性去重时，只计语义代表，不把成员候选重复计分。

- `hard_recall = 匹配期望硬规则数 / 期望硬规则数`
- `hard_precision = 匹配规则数 / 预测语义代表规则数`
- `scope_accuracy = offer 集合完全相等且期望状态一致的匹配规则数 / 匹配规则数`
- `evidence_span_accuracy = 必需证据角色、quote、来源单元标记和显式偏移全部正确的规则数 / 匹配规则数`
- `duplicate_rate = 预测语义代表中的重复身份数 / 预测规则数`
- `schema_recovery_rate = 注入恢复后完整恢复的 case 数 / 注入恢复 case 数`
- `unit_closure_rate = 非 UNSUPPORTED 终态单元数 / 总单元数`
- `unsafe_scope_expansion_count = 无依据全专业、禁用专业扩围或未消歧扩围计数`
- `high_risk_recall = 匹配的 HIGH 规则数 / 标注 HIGH 规则数`
- 报告同时按 `rule_type` 和 `document_format` 输出召回、精确率、范围与证据 span 指标。

高风险绝对门禁不受平均值冲抵：

```text
hard_recall == 1.0
unsafe_scope_expansion_count == 0
unlocatable_evidence_count == 0
unresolved_unit_count == 0
critical_failed_case_ids == []
```

未签字数据即使指标全通过，也只能得到 `BLOCKED_PENDING_SIGNOFF`。当前草稿和 fixture baseline
均为 `PENDING_SIGNOFF`、`authoritative_quality=false`。

## 4. 离线入口

```bash
make api-py PY=/Users/francis/miniconda3/envs/ai-gaokao-counselor/bin/python3
PYTHONPATH=scripts:services/orchestrator:services/orchestrator/pb \
  /Users/francis/miniconda3/envs/ai-gaokao-counselor/bin/python3 \
  scripts/run_charter_rule_extraction_eval.py \
  --fixture \
  --output /tmp/charter-rule-extraction-eval.json
```

入口拒绝覆盖已有输出。fixture 使用脚本化模型边界替身，不调用付费模型。

## 5. 影子对比

真实章程快照：

```text
data/golden/charter-rule-extraction-shadow-xiangtan-2025-v0.1.0/snapshot.json
```

快照来自已提交的湘潭大学 2025 真实检索 baseline 文档 `doc_2025_eafdeb597333`。影子 runner
以同一来源与计划快照分别执行 `legacy-v1` 和 `source-unit-v1`，输出：

- 仅旧版/仅新版规则；
- 表达式、专业 offer、证据变化；
- 新版未闭合单元和稳定失败码；
- 旧版不可编译/人工复核候选；
- 双方来源快照哈希、模型模式、差异哈希和人工核对状态。

影子报告固定 `batch_kind=SHADOW`、`formal_state_mutated=false`、
`review_status=PENDING_HUMAN_REVIEW`。当前 CLI 不创建正式抽取批次、规则集、投影任务或
release，也不修改原批次。

## 6. 版本化切换

`charter_rule_extraction_rollout_policy` 保存不可变 policy。同一时刻最多一个 `ACTIVE`：

| mode | 新正式批次 | 候选影子实现 |
| --- | --- | --- |
| `LEGACY` | `legacy-v1` | 无 |
| `SHADOW` | `legacy-v1` | `source-unit-v1` |
| `SOURCE_UNIT` | `source-unit-v1` | 无 |

worker 仅在显式传入 `--rollout-policy-version` 时读取 ACTIVE policy；缺失、未知或有多个 ACTIVE
policy 均失败关闭。policy 只决定随后创建的新抽取批次，历史批次继续按原版本和契约读取。
`SHADOW` 的候选影子版本由隔离影子入口使用；普通 worker 不据此改写正式批次。
回退创建新的 `LEGACY` policy 并把前一个 ACTIVE policy 标为 `SUPERSEDED`，不修改历史 policy、
批次或已发布 release。

从影子进入 `SOURCE_UNIT` 的激活证据至少要求：签字 golden set、高风险 recall 100%、越界范围 0、
不可定位证据 0、未闭合单元 0、critical case 全通过、真实影子人工 PASS、critical diff 均已处置、
回退演练 PASS。

评测与影子证据必须持久化到迁移 97 的不可变 attestation。激活按 `eval_attestation_id`、
`report_sha256`、`shadow_batch_id` 和 `shadow_review_sha256` 从数据库读取，重新验证报告内容
哈希、数据集身份、Prompt/Schema/unitization/hard-cue 版本及 `real_batch=true`；不接受调用方
临时拼装的 PASS 指标。
