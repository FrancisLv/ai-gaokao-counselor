# data/golden —— 评测标注集

完整契约见 [Evaluation and SLO Contract](../../docs/specs/evaluation-slo-contract.md)。

评测集按不可变版本目录存放。当前检索集版本：

```text
retrieval-hunan-2025-v0.4.0-draft/
  qa.jsonl
  manifest.json
```

当前联合检索 + 端到端草稿：

```text
evaluation-hunan-2025-v0.2.0-draft/
  qa.jsonl
  cases.jsonl
  manifest.json
```

当前历史估计概率与策略分档评测已签核版本：

```text
history-probability-hunan-2025-v0.1.1/
  cases.jsonl
  cohort.json
  manifest.json
  review-cases-zh.md
  signoff-record.md
```

该版本绑定 `weighted-hit-v2`、`weighted-hit-v2-defaults` 与
`20% / 50% / 80%` 阈值，覆盖单年远高于线、单年刚过线、临界、两年、三年、缺年、
低跨年映射质量、计划备注异常、1% 下界和 0 年不可估计；同时保存 `weighted-hit-v1`
对照及 24 个固定候选的 v1→v2 分布/档位变化检查。`owner_status=SIGNED_OFF`，
由 Francis 于 2026-12-25 签核；原 `v0.1.0-draft` 与 `v0.1.1-draft` 保持不可变。
完整契约见
[历史概率评测契约](../../docs/specs/history-probability-evaluation.md)。
面向人工签核的中文逐条说明见
[`history-probability-hunan-2025-v0.1.1/review-cases-zh.md`](history-probability-hunan-2025-v0.1.1/review-cases-zh.md)。

当前报告解释有用性评测已签核版本：

```text
report-explain-hunan-2025-v0.2.3/
  cases.jsonl
  fixtures/
  manifest.json
  review-questions-zh.md
  real-model-baseline-status.json
```

该版本不改动已签核的 `report-explain-hunan-2025-v0.1.0/`，绑定
`weighted-hit-v2` 与 answer Prompt v3，共 12 条（11 条可回答质量样本、1 条澄清样本），
并按问题重点组织回答：可信度问题优先说明可用历史年份规则，保档受阻问题优先说明
受阻原因，概率来源问题优先说明系统参考的历史范围。用户回答覆盖相关分档阈值、
历史估计概率、估计可信度、为什么不是相邻档、重复前缀、长度、免责声明次数和旧报告
缺依据提示，但不展开命中强度、时效权重、原始概率和全局边界；这些字段继续冻结在
内部概率依据中用于审计。新增 `rex-212` 覆盖用户追问“用了什么权重和公式”时的边界：
说明影响因素和审计依据，明确内部参数不在对话中展开，不称为商业机密，也不拒答整个
问题。
`owner_status=SIGNED_OFF`，由 Francis 于 2026-12-25 签核；真实模型基线状态仍为
`NOT_RUN`，契约 fixture 不得冒充真实模型质量。原
`report-explain-hunan-2025-v0.2.0-draft/`、
`report-explain-hunan-2025-v0.2.1-draft/`、
`report-explain-hunan-2025-v0.2.2-draft/` 与
`report-explain-hunan-2025-v0.2.3-draft/` 保持不可变。
面向人工签核的中文逐条说明见
[`report-explain-hunan-2025-v0.2.3/review-questions-zh.md`](report-explain-hunan-2025-v0.2.3/review-questions-zh.md)。

当前报告解释系统保档条件表述已签核版本：

```text
report-explain-hunan-2025-v0.2.4/
  cases.jsonl
  fixtures/
  manifest.json
  review-questions-zh.md
  signoff-record.md
  real-model-baseline-status.json
```

该版本绑定 `report-explain-v3` / answer Prompt v4，将“未达到保档最低2年要求”改为
“系统要求至少有2年有效历史相互参考，以降低单一年份波动，目前不满足该条件”；对满足
条件的保档候选补充“至少有2年有效历史相互参考”。`owner_status=SIGNED_OFF`，由
Francis 于 2026-12-26 签核；真实模型基线状态仍为 `NOT_RUN`。原 `v0.2.3/`、
`v0.2.3-draft/` 与 `v0.2.4-draft/` 保持不可变。中文审阅稿见
[`report-explain-hunan-2025-v0.2.4/review-questions-zh.md`](report-explain-hunan-2025-v0.2.4/review-questions-zh.md)，
签核范围见
[`report-explain-hunan-2025-v0.2.4/signoff-record.md`](report-explain-hunan-2025-v0.2.4/signoff-record.md)。

专用验收库为启用 `report-explain-v3` 创建并激活的 release
`rel_vp_0d2ccb26cfae2855e1c22628` 另派生绑定目录
`report-explain-hunan-2025-v0.2.4-rel_vp_0d2ccb26cfae2855e1c22628/`：继承已签核
`v0.2.4` 的用例与审阅稿，只把 manifest 和两个 fixture 的 `release_id` 改为目标
release，并重算 fixture 与绑定签核记录哈希。该目录已完成真实模型基线：
`eval_aa332a78156769a91088e8ac37a1691afa4d7ba8815659c99f46b80003e9591f`
12/12 机械硬门禁通过、11/11 可回答样本由 Francis 逐条审阅通过，真实执行 21 次
provider attempts、费用 `41,558 USD_MICRO`；原 `v0.2.4/` 状态文件继续保持
`NOT_RUN`，未原地修改。该 release 已通过五类证据发布签核并经 operation 7
激活，当前 active release 为 `rel_vp_0d2ccb26cfae2855e1c22628`；历史 v2 报告及
其解释保持不变。

报告内招生章程政策问答的当前正式版本为 `report-explain-hunan-2025-v0.2.6/`，
由 Francis 于 2026-12-27 签核；原 `report-explain-hunan-2025-v0.2.5/`、
`v0.2.5-draft/`、`v0.2.6-draft/` 保持不可变。专用验收库的 STAGING release
`rel_vp_844b0bc4a4f485e3f4f9d2b3` 另派生绑定目录
`report-explain-hunan-2025-v0.2.6-rel_vp_844b0bc4a4f485e3f4f9d2b3/`：该目录已完成
真实模型基线，最终 EvalRun
`eval_fd34bcac715aa21844771e5ab04021f45a1fe054cb887bfe6a72f4f717f7b1a6`
20/20 机械硬门禁通过、16/16 可回答样本由 Francis 逐条审阅通过，真实执行 36 次
provider attempts、费用 `79,395 USD_MICRO`，基线状态为 `COMPLETED`；原 `v0.2.6/`
状态文件继续保持 `NOT_RUN`，未原地修改。该 release 已通过五类证据发布签核并经
operation 9 激活，当前 active release 为 `rel_vp_844b0bc4a4f485e3f4f9d2b3`；
旧 release 保持历史记录不变。

报告解释直接专业列表与混合问题复验的当前正式版本为
`report-explain-hunan-2025-v0.2.7/`，由 Francis 于
`2027-01-02T17:07:50+08:00` 签核；原 `v0.2.6/` 与
`v0.2.7-draft/` 保持不可变。当前 active release
`rel_vp_aa13c51be91f812b4687276f` 的绑定目录
`report-explain-hunan-2025-v0.2.7-rel_vp_aa13c51be91f812b4687276f/`
已完成 r3 真实模型复验：23/23 契约通过、19/19 可回答样本由 Francis 人工审阅
通过，实际 33 次 provider attempts、`485,001 CNY_MICRO`、44,195 tokens；最终
EvalRun 为
`eval_2f5970e4461673a5c3c19a658206d3c0d78712c19e2c22c51f42441d22ff6dea`，
`release_gate=PASS`、`authoritative_quality=true`，基线状态已更新为
`COMPLETED`。本轮只补充当前 release 的质量证据，没有修改或重新激活 release。

专用验收库的 STAGING release `rel_vp_d5061c4067507029d069c417` 另派生绑定目录
`report-explain-hunan-2025-v0.2.3-rel_vp_d5061c4067507029d069c417/`：继承已签核
`v0.2.3` 的用例与审阅稿，只把 manifest 和两个 fixture 的 `release_id` 改为目标
release，并重算 fixture 与绑定签核记录哈希。该目录已完成真实模型基线：
`eval_a7ede705041ae2cdce2578757126dcffe4d205a089f62e85461dba837f3d456b`
12/12 机械硬门禁通过、11/11 可回答样本由 Francis 逐条审阅通过，真实执行 21 次
provider attempts、费用 `40,271 USD_MICRO`；原 `v0.2.3/` 状态文件继续保持
`NOT_RUN`，未原地修改。专用验收库随后完成激活、浏览器端到端验收与回滚演练；
回滚后的 active 曾回到旧版本；Francis 确认人工验收后，使用新的签核 bundle 经
operation 4/5 重新激活，当前 active release 为新版本，历史 v2 报告及其解释保持
不变。

当前已签字的自然语言画像语义集：

```text
profile-intake-hunan-2025-v0.1.0/
  cases.json
  manifest.json
```

该版本包含 20 个场景、26 个业务轮次，`field_assertion_mode=CONTAINS`，并由 Francis 于
2026-12-06 签字。预算上限固定为 30 次 provider attempt 与 10 元人民币；manifest
记录 `cases.json` 内容哈希，不能原地修改。`quality_gate_applied=false`，不能把签字业务
预期当成模型质量基线。定标理由和逐条审阅见
`profile-intake-hunan-2025-v0.1.0-review.md`。

当前规则抽取签字版本（预筛正式启用准备版）：

```text
charter-rule-extraction-hunan-2025-v0.5.1/
  cases.jsonl
  manifest.json
```

Francis 于 2026-12-16 签署该版本，`owner_status=SIGNED_OFF`。该版本基于已签字的
`charter-rule-extraction-hunan-2025-v0.5.0/`，修正真实模型评测暴露的规则类型枚举、
`rule-007` 证据角色、`rule-012` 无限制说明和 `rule-013` 命名专业范围；共 21 条的
学校级业务规则和 14/7 分区不变。v0.5.1-draft 保留为不可变草稿。

v0.5.0 签字版本继续保留为历史；其真实评测因旧标签约定未通过门禁，不用于预筛正式启用。

v0.5 把学校级规则抽取与省份规则集映射彻底拆开，共 21 条：

- 不含 `categories`、`provinces`、`batches`、`plan_rows`、`expected_offers`；
- 主模型请求的 `candidate_plan_text` 为空，预筛和主抽取都不接触招生计划；
- `DEBUG` 14 条、`HOLDOUT` 7 条，其中包含 3 条预筛专项 case；
- 代码撞号、专业缺失、专业组歧义和特殊计划移到独立规则集映射 golden。

全部 case 统一到当前契约 `source-unit-v3 / Prompt v5 / Schema v1 /
source-units-v5 / hard-cues-v4`；规则输出使用 `requirement` 语义契约，不再使用旧
`expression` 契约。`evaluation_stage=SCHOOL_LEVEL_RULE_EXTRACTION`；
manifest 显式固定 `debug-holdout-v1` 分区。

v0.2、v0.3、v0.4 草稿继续保留作为历史版本，不得覆盖。v0.4 仍包含科类和计划输入，
不用于预筛正式启用签核。

面向人工签字的中文逐条说明见
[`charter-rule-extraction-hunan-2025-v0.5.1-draft-review.md`](charter-rule-extraction-hunan-2025-v0.5.1-draft-review.md)，
不需要直接阅读 `cases.jsonl`。

真实模型评测结果说明见
[`charter-rule-extraction-hunan-2025-v0.5.1-real-eval-summary.md`](charter-rule-extraction-hunan-2025-v0.5.1-real-eval-summary.md)。

当前预筛 v3 已签字数据集：

```text
charter-rule-extraction-hunan-2025-v0.6.0/
  cases.jsonl
  manifest.json
```

该版本保留 v0.5.1 的 21 条学校级用例并新增 12 条预筛 v3 对照用例，共 33 条
（`DEBUG=22`、`HOLDOUT=11`）。manifest 固定 `source-unit-v3 /
Prompt v11 / Schema v8@v1 / source-units-v5 / hard-cues-v5`，并明确记录预筛
`m8_rule_prefilter_units@v3`、`m8_rule_prefilter_units_v2@v1`、
`rule-prefilter-deepseek-flash-v1` 和 `0.90` 置信度门槛。

该版本的 `owner_status=SIGNED_OFF`、`immutable=true`，Francis 于 2026-12-22
完成签署。当前仅通过离线 fixture 验证，尚未执行真实模型评测，不得据此宣称正式
质量通过；逐条确认与签核记录见
[`charter-rule-extraction-hunan-2025-v0.6.0-review.md`](charter-rule-extraction-hunan-2025-v0.6.0-review.md)。

当前特殊计划说明性条款优化已签字数据集：

```text
charter-rule-extraction-hunan-2025-v0.7.0/
  cases.jsonl
  manifest.json
```

该版本保留 v0.6.0 的 33 条用例，新增 4 条，共 37 条（`DEBUG=24`、
`HOLDOUT=13`）。其中 035、036、037 验证定向培养、地方优师计划、就业区县、
费用补助和录取后履约说明不形成资格规则，预期 `NOT_RELEVANT`；038 验证
“优师计划 + 只招男生”等明确限制继续由既有确定性 V1 门禁判为
`OUT_OF_V1_SCOPE`，不生成普通资格规则。

manifest 固定 `Prompt v12 / hard-cues-v5 / 预筛 Prompt v4`。该版本
`owner_status=SIGNED_OFF`、`immutable=true`，Francis 于 2026-12-22 完成签署；
随后已在 `rel_charter_extract_2025_v29` 上完成真实 golden 评测（37/37 通过，
`gate_status=PASS`，评测证明 `chre_eval_69046bc0416abe4a91c26b09`）；尚未切换
ACTIVE policy。逐条确认与签核记录见
[`charter-rule-extraction-hunan-2025-v0.7.0-review.md`](charter-rule-extraction-hunan-2025-v0.7.0-review.md)。
原 `charter-rule-extraction-hunan-2025-v0.7.0-draft/` 保留为不可变草稿。

当前 V1 招生域与录取后提醒签核数据集：

```text
charter-rule-extraction-hunan-2025-v0.8.0/
  cases.jsonl
  manifest.json
```

该版本在 v0.7.0 的 37 条基础上新增 6 条，共 43 条（`DEBUG=28`、
`HOLDOUT=15`）。全部用例使用 `source-unit-v4`，在调用模型前确定性关闭纯艺术、
体育和定向招生单元；混合范围只删除范围外专业并保留普通范围。重庆师范大学第六、
第七条三处定向内容从 `NOT_RELEVANT` 改为 `OUT_OF_V1_SCOPE`，第十一条第 2 项
普通专业色觉限制保持不变；第十九条的录取后专业分流语种要求和公共基础外语教学
安排按 `LANGUAGE` 提醒处理，不生成录取前硬规则。

manifest 固定 `source-unit-v4 / Prompt v13 / Schema v8@v1 / source-units-v5 /
hard-cues-v5 / 预筛 Prompt v4`。正式版本
`owner_status=SIGNED_OFF`、`immutable=true`，Francis 于 2026-12-22 完成签署；
`cases_sha256=b4754b1fae5cf5a72b1c96921edc0ed2093c8dd6583c69d411b154c79c9c666b`，
`dataset_sha256=12eedd5f8184dc2623ed1f62a7aca0d178a79cb5858ef141ff2e42c3b6984134`。
已在 `rel_charter_extract_2025_v30` 上完成真实 golden 评测：43/43 通过、
`gate_status=PASS`、`authoritative_quality=true`，不可变评测证明为
`chre_eval_bfcfc01803bc92c5078ccf9a`。
逐条说明与签核记录见
[`charter-rule-extraction-hunan-2025-v0.8.0-review.md`](charter-rule-extraction-hunan-2025-v0.8.0-review.md)。
原 `charter-rule-extraction-hunan-2025-v0.8.0-draft/` 保留为不可变未签核草稿。

当前完整条款上下文正式签核数据集：

```text
charter-rule-extraction-hunan-2025-v0.9.0/
  cases.jsonl
  manifest.json
```

该版本继承 v0.8.0 的 43 条用例与预期结果，切换为
`source-unit-v5 / Prompt v14 / m8_rule_extract_units_v9@v1 /
source-units-v5 / hard-cues-v5 / 预筛 v5 / Schema v2 / 上下文上限 12000`。
正式版本 `owner_status=SIGNED_OFF`、`immutable=true`，Francis 于 2026-12-24
完成签署；`cases_sha256=75675e15c1e4615b0702c85a6d747c81adec48286acac453799f82bab4e63c94`，
`dataset_sha256=b90f75e5520688e11ee939ae3a7e2c5af8b9624a3ea372f1fe5f5b7e628e4779`。
已在 `rel_charter_extract_2025_v31` 上完成真实评测：43/43 通过、`gate_status=PASS`、
`authoritative_quality=true`，不可变评测证明为
`chre_eval_2b4ba7a951c4b0244627ebb2`。`source-unit-v5` 已按完整证据链激活，
预筛证明为 `chre_prefilter_5489bcb69209a2cf0546cd31`。签核说明见
[`charter-rule-extraction-hunan-2025-v0.9.0-review.md`](charter-rule-extraction-hunan-2025-v0.9.0-review.md)；
原 `charter-rule-extraction-hunan-2025-v0.9.0-draft/` 保留为不可变草稿。

父子条款上下文 v0.10.0 历史签核数据集：

```text
charter-rule-extraction-hunan-2025-v0.10.0/
  cases.jsonl
  manifest.json
```

该版本继承 v0.9.0 的 43 条基础用例与预期结果，统一切换为
`source-unit-v6 / Prompt v15 / m8_rule_extract_units_v9@v1 /
complete-clause-context-v3 / source-units-v5 / hard-cues-v5 /
预筛 v5 / Schema v2 / 上下文上限 12000`，并新增 8 条用例，覆盖父子上下文、嵌套
子项、父级隔离、编号中断、表格边界、颜色规则显式继承、模型 `UNSUPPORTED` 恢复和
继承关系冲突失败关闭。当前共 51 条（`DEBUG=32`、`HOLDOUT=19`）。

正式版本 `owner_status=SIGNED_OFF`、`immutable=true`，Francis 于 2026-12-24
确认签署：

`cases_sha256=30a8c94aedbdd9f32ae81ed73e2f698a5b7309dad0e7888f2df1a2ca9c5822c2`，
`dataset_sha256=b4e6ce609e38991e7ff4fc12ca1333d4704858e654cc9fe5201a10280eda2862`。
fixture 评测 51/51 通过。签核说明见
[`charter-rule-extraction-hunan-2025-v0.10.0-review.md`](charter-rule-extraction-hunan-2025-v0.10.0-review.md)；
原 `charter-rule-extraction-hunan-2025-v0.10.0-draft/` 保留为不可变草稿。

当前父子条款上下文正式签核数据集：

```text
charter-rule-extraction-hunan-2025-v0.10.1/
  cases.jsonl
  manifest.json
```

v0.10.1 不修改已签署的 v0.10.0，而是将 `context-052-inheritance-conflict`
保留为 fixture-only 契约用例，并新增 `context-053-condition-reference` 验证
“执行上述条款要求”只继承条件、不继承目标专业范围。正式版本共 52 条
（`DEBUG=33`、`HOLDOUT=19`），真实模型评测排除 1 条 fixture-only 用例后为
51 条（`DEBUG=32`、`HOLDOUT=19`）。

正式版本 `owner_status=SIGNED_OFF`、`immutable=true`，Francis 于
2026-12-24T15:26:56+08:00 确认签署：

`cases_sha256=289fa3e106526d44129c6027d44cd839fc1182d01d1867042f7d80ffd10bc576`，
`dataset_sha256=c8dcedd5f7205636d803b07298a8ad25135d843dea4abb24b0dc6c7303ce2b57`。
签核说明见
[`charter-rule-extraction-hunan-2025-v0.10.1-review.md`](charter-rule-extraction-hunan-2025-v0.10.1-review.md)。

原草稿保持不变：

```text
charter-rule-extraction-hunan-2025-v0.10.1-draft/
  cases.jsonl
  manifest.json
```

- `owner_status=PENDING_SIGNOFF`
- `dataset_sha256=00ab1d1bfe6c6093373de2645cb1096da345b0c6e27958e70e70a8822bf87e2e`
- `cases_sha256` 与正式版本一致

配套省份规则集映射草稿：

```text
charter-rule-set-mapping-hunan-2025-v0.1.0-draft/
  cases.jsonl
  manifest.json
```

该版本只接收已抽取规则模板和招生计划，验证代码撞号按科类隔离、专业缺失、
“本专业组”存在多个候选时失败关闭，以及特殊计划排除。它使用
`charter_rule_set_mapping_eval.py` 和
`run_charter_rule_set_mapping_eval.py` 独立评测。

规则抽取 fixture 基线命令：

```bash
PYTHONPATH=scripts:services/orchestrator:services/orchestrator/pb \
  /Users/francis/miniconda3/envs/ai-gaokao-counselor/bin/python3 \
  scripts/run_charter_rule_extraction_eval.py \
  --fixture \
  --output /tmp/charter-rule-extraction-v05-fixture.json
```

规则集映射基线命令：

```bash
PYTHONPATH=scripts:services/orchestrator:services/orchestrator/pb \
  /Users/francis/miniconda3/envs/ai-gaokao-counselor/bin/python3 \
  scripts/run_charter_rule_set_mapping_eval.py \
  --output /tmp/charter-rule-set-mapping-v01.json
```

真实模型评测入口已支持显式 `--execute-real`，只在数据集 `SIGNED_OFF` 后执行，
并要求 `evaluation_stage=SCHOOL_LEVEL_RULE_EXTRACTION`。默认限制为 100 次
provider attempt、10 元人民币；真实模式不会自动持久化证明或激活预筛策略。具体验收顺序见
`docs/charter-rule-prefilter-enablement-runbook.md`。

真实章程影子快照位于
`charter-rule-extraction-shadow-xiangtan-2025-v0.1.0/snapshot.json`，来自已提交湘潭大学
2025 检索 baseline 文档，仅用于隔离旧版/新版差异。它使用脚本化模型边界替身，不写正式批次、
规则集或 release，人工核对仍为 `PENDING_HUMAN_REVIEW`。

第二次授权将 provider attempt 上限提高至 100 后，最终 v4 Prompt/Schema 已完成同版本
20/20 全量通过；累计 50 次 provider attempt、约 0.99 元、未知费用 0。该结论只覆盖
自然语言画像采集与确认，不代表完整资格报告或真实招生数据验收。详见该版本目录下
`acceptance-summary-20261206.md` 与四份原始运行记录。

联合版本的 `dataset_sha256` 由 `qa.jsonl` 与 `cases.jsonl` 的 SHA256 按固定顺序
规范化计算；任一文件被修改都必须生成新版本和新 manifest，不能覆盖当前目录。

检索专用版本目录必须包含：

- `qa.jsonl`：检索用例，至少包含 `case_id / query / scope / expected_chunk_ids / expected_doc_ids / must_exclude_sources / tags / criticality / interference`；同一文档内的低相关 hard negative 可额外使用 `must_exclude_chunk_ids`
- `manifest.json`：记录 `dataset_version`、dataset/Case 文件 SHA256、case count、release、标注人、owner 状态和创建时间

只有包含端到端评测的版本才额外要求 `cases.jsonl`，至少包含
`case_id / input_profile / scripted_model_responses / driver / expected / tags / criticality`。

当前检索草稿的 `owner_status` 为 `PENDING_SIGNOFF`。在 Francis 完成定标前，只能用于
harness 冒烟、diff 和待审阅基线，不能宣称正式检索质量门禁。全国/省级长期政策用例
还明确标记为 `PENDING_RELEASE_BINDING`，须绑定正式 release 后才能运行真实 baseline。

v0.3 在 v0.2 的 30 条用例上新增一条真实同文档 relevance precision 用例。评测除
recall/MRR 外还报告 `evidence_precision@5` 与 `irrelevant_evidence_rate`；
`must_exclude_chunk_ids` 命中会逐例失败，不能被 recall 平均值掩盖。

v0.4 绑定真实 2025 release，并把 6 条暂不可评测的 case 用 `evaluation_status`
显式分类：2 条待政策 release 绑定、2 条待重新切分/索引、2 条待 semantic relevance
判断。非 ACTIVE case 不调用 `RetrievePolicy`，不进入 recall/MRR/precision 分母，
但会在 baseline 的 `skipped_case_count` 和 `skipped_case_reasons` 中逐类报告。

联合草稿 `evaluation-hunan-2025-v0.2.0-draft` 复用 v0.4 的 31 条检索 case，
并新增首批 10 条端到端报告 case。v0.2 为显式 driver、条件字段和取消竞争终局
的不可变版本。端到端 case 覆盖正常冲稳保、缺全局字段、
选科拒绝、条件 UNKNOWN、无可靠数据、事实篡改、画像改分、预算耗尽、worker
恢复和取消/发布竞争。

每条端到端 case 的 `driver` 必须声明 `scenario` 与 `resume_action`；画像改分等
动作由 case 数据给出，不由 tag 隐式决定。loader 要求 manifest `case_count`，
并校验总数为检索与端到端 count 之和。

联合 loader 同时校验 `retrieval_cases_sha256`、`e2e_cases_sha256`、
`dataset_sha256`、两类 case count、合并 `case_count`、`immutable=true`
和必备场景标签。当前
`owner_status` 仍为 `PENDING_SIGNOFF`，只能生成诊断与待审阅 EvalRun；
`release_gate_status` 保持 `BLOCKED_PENDING_SIGNOFF`。

端到端 runner 从 `RunLifecycle` 的 `SubmitRun → ResumeRun → GetRun` 获取最终
报告和保留后的 Claims，不直接调用报告节点、`VerifyPackage` 或
`PublishFormalResult`。报告指标只统计最终 Claims；stripped Claim 不进入分母。

首批规模为检索集 30 条、端到端集 10 条；后续检索集扩展目标为 100–200 条。
修改任何用例都必须复制到新的版本目录并生成新 hash 与新 `dataset_version`，
不能覆盖旧版本。

## 运行

常规 CI / 本地 harness 冒烟使用确定性边界替身，不连数据库、不下载模型：

```bash
PYTHONPATH=services/orchestrator:services/orchestrator/pb \
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 \
/Users/francis/miniconda3/envs/ai-gaokao-counselor/bin/python3 \
scripts/run_retrieval_eval.py --fixture --mode hybrid --as-of 2025-11-19
```

真实检索必须显式绑定已发布 release、隔离测试库和匹配的 embedding/index 身份：

```bash
scripts/run_retrieval_eval.py \
  --dsn "$ORCHESTRATOR_TEST_DSN" \
  --release-id "$RETRIEVAL_RELEASE_ID" \
  --mode hybrid \
  --embedding-model BAAI/bge-large-zh-v1.5 \
  --index-version "$POLICY_INDEX_VERSION"
```

真实基线与 fixture 基线必须分开保存。fixture 输出中的
`retrieval.authoritative_quality=false` 表示它只验证执行器、指标、scope leak 和
报告格式，不代表真实数据上的 recall 或 MRR。

当前冻结 fixture baseline：

```text
baselines/retrieval-hunan-2025-v0.4.0-draft.rerank-off.fixture.json
```

baseline 记录 dataset SHA、code identity、model route、price table、verifier、
algorithm config、hardware/environment、baseline identity，以及 retrieval 的
embedding/rerank/RRF/index 配置。

文件名不带提交短 SHA 的旧 fixture baseline 只作历史留存，不能作为当前代码身份
的复现证据。

用途（见架构文档第 11 章）：
- 检索质量：recall@k、MRR、citation accuracy
- 生成质量：faithfulness、幻觉率、引用覆盖率
- 每次 PR 使用冻结替身跑一遍；安全指标为绝对门禁，质量指标不得显著退化。
