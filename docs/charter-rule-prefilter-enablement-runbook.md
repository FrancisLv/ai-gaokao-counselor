# 章程规则预筛正式启用准备清单

日期：2026-12-16

**当前状态（2026-12-22）：v2 预筛优化继续启用。** 验收环境当前 ACTIVE 策略为
`rule_extract_2025_c4_deepseek_v41_flash_20261222`，配置 release
`rel_charter_extract_2025_v27`；主抽取模型为 `deepseek-flash`，该策略继承 v2 预筛：
`prefilter_mode=ENABLED`、预筛 Prompt/Schema v2、独立预筛批量 32、
`prefilter_repack_enabled=true`，绑定预筛质量证明
`chre_prefilter_9b4bc629a8b26c7f56f87dd5`。迁移 147 已应用，相关服务均已重启。

**v1 启用记录（2026-12-16）：已正式启用。** 当时测试环境 ACTIVE 策略为
`rule_extract_2025_c4_prefilter_enabled_20261216`，`prefilter_mode=ENABLED`，绑定预筛
质量证明 `chre_prefilter_9e2247ad1e6e01a778d98a9d`。原 `SHADOW` 策略
`rule_extract_2025_c4_prefilter_shadow_20261215` 已变为 `SUPERSEDED`。
后续新创建的抽取批次才会使用 `SAFE_SKIP`，历史批次不受影响。

> 本文第 1–5 节保留为 v1 启用历史；v2 的重新证明、配置和部署结果见第 6 节。

## 1. 审阅并签核 golden 草稿

已签字版本：

```text
data/golden/charter-rule-extraction-hunan-2025-v0.5.1/
```

Francis 已于 2026-12-16 签署该修正版本，`v0.5.1-draft` 保留为不可变草稿。
`v0.5.0` 签字版本因旧标签约定未通过首次真实评测，保留为历史，不再作为预筛证明输入。

该版本共 21 条，统一使用当前契约 `source-unit-v3 / Prompt v5 / Schema v1 /
source-units-v5 / hard-cues-v4`，分区为 14 个 `DEBUG`、7 个 `HOLDOUT`。
学校级规则抽取不含科类、省份、批次和招生计划；loader 会拒绝重新混入这些字段。

Francis 需要逐条确认：

- 每条期望规则的条件、原文专业范围和证据引用；
- 高风险 case 的 criticality；
- 3 条预筛专项 case 的预期：明显无关条款可跳过，硬规则和语言风险提醒不可跳过。

省份、科类和招生计划映射单独审阅
`data/golden/charter-rule-set-mapping-hunan-2025-v0.1.0-draft/`，不混入规则抽取答案卷。

真实模型入口只接受 `owner_status=SIGNED_OFF` 的版本，避免未签字数据消耗付费预算。

## 2. 执行真实模型评测

在签字版本上运行：

```bash
PYTHONPATH=scripts:services/orchestrator:services/orchestrator/pb \
  /Users/francis/miniconda3/envs/ai-gaokao-counselor/bin/python3 \
  scripts/run_charter_rule_extraction_eval.py \
  --execute-real \
  --dataset data/golden/<signed-version> \
  --dsn "$ORCHESTRATOR_TEST_DSN" \
  --llm-gateway 127.0.0.1:9001 \
  --config-release-id rel_charter_extract_2025_v22 \
  --provider-attempt-limit 100 \
  --cost-limit-cny 10 \
  --output /private/tmp/charter-rule-extraction-real-eval.json
```

门禁要求：

- `gate_status=PASS`；
- `quality_mode=REAL_MODEL` 且 `authoritative_quality=true`；
- 高风险规则 recall 为 1.0，越界扩围、不可定位证据、未闭合单元均为 0；
- `DEBUG` 与 `HOLDOUT` 均通过，critical case 无失败；
- 预筛至少产生一个 `SAFE_SKIP` 候选，假跳过、漏规则、漏证据均为 0；
- 无 `PARTIAL_UNKNOWN` 费用，预算未超限。

真实评测脚本只输出报告，不自动写入质量证明。报告经人工确认后，才可调用
`persist_eval_attestation` 写入不可变评测证明。

规则集映射可用独立 fixture 前瞻验证：

```bash
PYTHONPATH=scripts:services/orchestrator:services/orchestrator/pb \
  /Users/francis/miniconda3/envs/ai-gaokao-counselor/bin/python3 \
  scripts/run_charter_rule_set_mapping_eval.py \
  --output /private/tmp/charter-rule-set-mapping.json
```

## 3. 补齐真实影子证据

预筛质量证明同时绑定评测证明和真实影子人工核对证明。需要基于真实模型批次（包括
`rule_extraction_prefilter_observation` 的模型建议与实际执行结果）逐项核对
`SAFE_SKIP` 候选：

- 主模型最终处置确实为 `NOT_RELEVANT`；
- 不产生规则、不携带提醒、不被任何规则引用为证据；
- critical diff 全部为 `ACCEPTED` 或 `RESOLVED`；
- 记录核对人、时间、真实批次 ID、模型模式和 `PASS/FAIL`。

人工 `PASS` 后调用 `persist_shadow_attestation` 写入不可变影子证明。

当前已确认的真实影子批次清单见
[`charter-rule-prefilter-shadow-review-20261216.md`](charter-rule-prefilter-shadow-review-20261216.md)：
东北大学 2025 招生章程批次 `43175181-7ad2-4c26-aac1-45d14028d996` 的 7 个
`SAFE_SKIP` 建议全部与主模型最终处置一致。影子证明为
`chre_shadow_33897d80bceb70ab54b1469a`，状态 `PASS`。

## 4. 生成预筛质量证明并启用

调用 `persist_prefilter_attestation`，绑定：

```text
eval_attestation_id
shadow_review_id
Prompt m8_rule_prefilter_units@v1
Schema m8_rule_prefilter_units_v1@v1
Route rule-prefilter-deepseek-flash-v1
```

只有服务端重新验证评测证明、影子证明、分区覆盖、模型真实性、零漏抽和全部绝对门禁后，
才会写入 `gate_status=PASS` 的预筛证明。随后调用 `activate_prefilter_policy` 创建新的
`ENABLED` 策略并绑定该证明 ID；不得直接改数据库状态，也不得用 fixture 报告替代真实证明。

当前已写入的预筛证明为 `chre_prefilter_9e2247ad1e6e01a778d98a9d`，绑定评测证明
`chre_eval_a42d15fef0656c0db1a229db` 和影子证明
`chre_shadow_33897d80bceb70ab54b1469a`；激活前门禁校验为 `PASS`。

## 5. 当前完成度

已完成：

- `v0.5.0` 学校级规则抽取签字与首次真实评测（暴露旧规则类型标注问题）；
- `v0.5.1` 技术标签修正、签字、21 条用例和 14/7 分区；
- `v0.5.1` 真实评测：`hard_recall=1.0`、预筛零漏判；唯一失败为 `rule-003` 三处句末标点被模型省略；
- 真实评测器画像字段目录、浮点整数归一化、隔离 run lease 修复；
- 证据 quote 确定性补回紧邻句末标点，真实失败模式回归测试通过；
- 同条款组单一规则的独立例外句确定性补全 `EXCEPTION` 证据；
- v0.5.1 最终真实评测 `PASS`：21/21 全通过，预筛 38 个安全跳过且零漏判；
- 不可变评测证明 `chre_eval_a42d15fef0656c0db1a229db` 已落库；
- 真实影子核对 `PASS`，影子证明 `chre_shadow_33897d80bceb70ab54b1469a` 已落库；
- 预筛质量证明 `chre_prefilter_9e2247ad1e6e01a778d98a9d` 已落库，激活门禁为 `PASS`；
- `rule_extract_2025_c4_prefilter_enabled_20261216` 已创建并激活，绑定
  `chre_prefilter_9e2247ad1e6e01a778d98a9d`，`activated_by=Francis`；
- 常驻抽取 worker 已重启并加载最新版，当前空闲运行、无在途批次；
- `charter-rule-set-mapping-hunan-2025-v0.1.0-draft` 独立映射用例和确定性评测；
- v0.5 规则抽取评测请求不再传入招生计划；抽取器已支持无计划运行，确定性体检规则可在无计划时先产出学校级规则；
- `evaluate_dataset` 的模型工厂注入边界；
- 真实模型评测 CLI、预算门禁和未签字 fail-closed 保护；
- 本地测试库 v19 路由/Prompt/Schema/模型白名单只读预检。

后续验收：

- 新建一份章程抽取批次，确认预筛产生的安全跳过单元实际使用
  `effective_route=SAFE_SKIP`、`disposition_source=PREFILTER_SAFE_SKIP_V1`，且不调用主模型；
- 硬提示、上下文依赖、歧义、低置信和预筛失败仍必须回退主模型；
- 历史批次的 `SHADOW` 观察和结果保持不变。

## 6. v2 预筛优化的重新证明与启用（已完成）

2026-12-22 已完成全部步骤，实际结果：

- 正式配置 release：`rel_charter_extract_2025_v25`（`PUBLISHED`），保留历史
  Prompt v5 / Schema v4 兼容，同时包含主抽取 v10 / Schema v7 与预筛 v2；
- 真实 golden 评测：21 条全部通过，`hard_recall=1.0`、`high_risk_recall=1.0`、
  证据/范围准确率 1.0，预筛 38 个 `SAFE_SKIP`、零漏判；评测证明
  `chre_eval_6af88bf69842060dfec0a25b`；
- 真实影子批次：东北大学
  `507d39ba-3590-4179-bc0d-d5d6d86a54cf`，7 个 `SAFE_SKIP` 全部与主模型
  `NOT_RELEVANT` 一致，规则/证据/提醒引用均为 0；影子证明
  `chre_shadow_2f67b1e36cfa9f06ee96a9b7`；
- 新预筛质量证明：`chre_prefilter_9b4bc629a8b26c7f56f87dd5`，激活门禁 `PASS`；
- 正式 ACTIVE 策略：`rule_extract_2025_c4_prefilter_v2_repack_20261222`。

Prompt/Schema v2 引入以下变化：

- 预筛 Prompt `m8_rule_prefilter_units@v2`；
- 预筛 Schema `m8_rule_prefilter_units_v2@v1`；
- `SAFE_SKIP` 只允许 `reason_code=NO_ELIGIBILITY_CONTENT`；原因码不一致时只对问题单元
  做一次单单元重试，仍失败则回退主模型；
- rollout policy 独立设置 `prefilter_max_units_per_request`（优化策略计划使用 32）和
  `prefilter_repack_enabled=true`。

v1 的质量证明只绑定 Prompt/Schema v1，不得用来激活 v2。按以下顺序重新取得证明：

1. 在目标环境应用迁移
   `migrations/147_rule_extraction_prefilter_repack.sql`。旧策略默认保持
   `prefilter_max_units_per_request=12`、`prefilter_repack_enabled=false`。
2. 创建新的 `STAGING` 配置 release，复制当前历史配置并在其中注册 v2 Prompt 与
   Schema。不得覆盖 v1，也不得直接修改已发布 release。
3. 使用已签字 golden 重新执行真实模型评测，确认至少产生 `SAFE_SKIP` 候选，假跳过、
   漏规则、漏证据均为 0，且没有截断或结构错误上升。
4. 在新策略身份下执行真实影子批次并人工核对，确认重打包、上下文衔接和 v2 原因码
   约束结果一致；不能复用 v1 的影子证明。
5. 写入绑定 v2 Prompt/Schema/Route 的新预筛质量证明，再创建并激活新 rollout policy：
   `prefilter_mode=ENABLED`、`prefilter_max_units_per_request=32`、
   `prefilter_repack_enabled=true`，并绑定该新证明 ID。
6. 新批次验收重点：
   - 安全跳过后的主模型批组确实按原文顺序重打包；
   - 重打包首单元仍使用原序列紧邻前一个单元的上下文；
   - 原因码不一致时，日志只出现一个受影响单元的单单元重试；
   - 原因码重试不占主模型恢复预算；
   - 历史 v1 批次、检查点与 v1 证明保持不变。

## 7. 下一版预筛 v3 启用清单（实现、签核、真实评测与影子证明已完成，待启用）

v3 的目标是把硬提示拆成阻断级 `BLOCKING` 与提示级 `HINT`，在保持零漏判的前提下
减少“毕业证书、招生计划编制、退档说明、一般中外合作介绍”等无规则内容进入主模型。
本轮仍使用 v2，不得在现有策略上原地修改。

当前进度（2026-12-22）：`hard-cues-v5` 与预筛 Prompt v3 已实现；已签核数据集
`data/golden/charter-rule-extraction-hunan-2025-v0.6.0/` 已准备，共 33 条
（`DEBUG=22`、`HOLDOUT=11`），`owner_status=SIGNED_OFF`，Francis 已于
2026-12-22 确认签署。签核用例逐条说明见
[`charter-rule-extraction-hunan-2025-v0.6.0-review.md`](../data/golden/charter-rule-extraction-hunan-2025-v0.6.0-review.md)。

已完成配置与真实 golden 评测：

- 配置 release `rel_charter_extract_2025_v28` 已发布。它完整复制 v27 的 Prompt、
  Schema、6 个角色路由、模型白名单和地区目录，并新增
  `m8_rule_prefilter_units@v3`；主抽取仍为 Prompt v11 / Schema v8，历史主 Prompt v5
  和预筛 v1/v2 保持兼容。
- 使用已签字 v0.6.0 在 v28 上执行真实模型评测：
  - `gate_status=PASS`、`quality_mode=REAL_MODEL`、`authoritative_quality=true`；
  - 33/33 用例通过，`DEBUG=22`、`HOLDOUT=11` 全覆盖，无失败 case；
  - `hard_recall=1.0`、`high_risk_recall=1.0`、证据/范围/单元闭合准确率均为 1.0，
    越界、不可定位证据和未闭合单元均为 0；
  - 预筛产生 51 个 `SAFE_SKIP` 建议，`false_safe_skip_count=0`、
    `missed_rule_count=0`、`missed_evidence_count=0`、`zero_miss=true`；
  - 74 次 provider attempt / 74 次逻辑调用，费用 92,892 microUSD（按验收汇率约
    ¥0.7153），未知费用 0；
  - 评测 run `345ddd90-f486-439e-a4a0-147f03f81a64`。
- 不可变评测证明 `chre_eval_982bd13e78e46634116d8ece` 已落库并回读
  `gate_status=PASS`，绑定 v0.6.0 的 dataset hash
  `98e454d5a3ec8166d1e4a4f494d5d6d90247d46565512b1acc74042c6302ea6d`。
- 本次未切换 ACTIVE policy：仍为 v2 预筛；v2 评测、预筛和影子证明，以及 v27 配置与
  v0.5.1 数据集均保持不变。v3 尚未启用。

已完成真实影子核对与质量证明（Ticket #111）：

- 创建非 ACTIVE 的隔离 SHADOW policy
  `rule_extract_2025_c4_prefilter_v3_shadow_20261222`，绑定 v28、Prompt v3、
  `hard-cues-v5`、预筛批量 32、重打包开启和批次并发 4；当前 v2 ACTIVE policy
  原行未变化。
- 在东北大学同一真实章程上执行新影子批次
  `1486162d-532b-4bc1-8aff-a76075fbe327`：25 个来源单元中 23 个进入预筛观察
  （2 个为 `OUT_OF_V1_SCOPE`），模型建议 12 个 `SAFE_SKIP`、11 个 `EXTRACT`；
  SHADOW 模式下实际生效 `SAFE_SKIP` 为 0，7 个阻断级单元全部保持 `EXTRACT` 并保留
  门禁原因。
- 12 个 `SAFE_SKIP` 建议均与主模型最终 `NOT_RELEVANT` 及 0 候选/规则证据/提醒证据
  引用一致：错误安全跳过 0、漏规则 0、漏证据 0、critical diff 0。
- 效率投影：相对 v2/无预筛，主模型来源单元 23→11，主模型批次 2→1，估算净节省
  2,999 microUSD（约 ¥0.0231）；完整结果见
  [`charter-rule-prefilter-v3-shadow-review-20261222.md`](charter-rule-prefilter-v3-shadow-review-20261222.md)。
- 不可变影子证明 `chre_shadow_1505e46842af22e65a1ebd55` 与预筛质量证明
  `chre_prefilter_2e194206a1f1c7c7ff83b86e` 已落库并回读通过；以
  `prefilter_mode=ENABLED` 预检激活门禁返回 `PASS`，但未创建 v3 `ENABLED` policy。

取得新的启用资格应按以下顺序执行：

1. （已完成）将硬提示盘点升级为 `hard-cues-v5`，并保留结构门禁不放宽；同步升级预筛 Prompt
   为 `m8_rule_prefilter_units@v3`，Schema 保持
   `m8_rule_prefilter_units_v2@v1`，置信度门槛保持 0.90。
2. （已完成）保留 v0.5.1 不变，创建新的 `charter-rule-extraction-hunan-2025-v0.6.0`
   修订数据集，补充弱提示、说明性内容和保留强限制的对照用例；由 Francis 签字后再
   执行真实评测。
3. （已完成）先以 `SHADOW` 策略运行新版本，使所有尚未被确定性逻辑直接处理的
   单元都获得预筛观察；再运行真实影子批次，确认错误安全跳过、漏规则、漏证据均为
   0。
4. （已完成）核验效率：按预筛建议重打包后的主模型来源单元数、批次数或估算净成本
   至少一项较 v2 下降，并在现有批次诊断区域展示只读预筛效率摘要。
5. （质量证明已完成；ENABLED 策略待 Ticket #112）写入绑定新 Prompt/硬提示版本的
   预筛质量证明，再激活 `ENABLED` 策略。新策略下 `BLOCKING` 单元直接进入主模型，
   提示级和无提示单元先进入预筛模型。
6. 新版本失败时先创建回退 v2 的新 policy；只有 v2 本身失效时才关闭预筛。跨批次预筛
   缓存不在本期范围内。
