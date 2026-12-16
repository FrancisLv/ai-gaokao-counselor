# 章程规则预筛正式启用准备清单

日期：2026-12-16

**当前状态：已正式启用。** 测试环境 ACTIVE 策略为
`rule_extract_2025_c4_prefilter_enabled_20261216`，`prefilter_mode=ENABLED`，绑定预筛
质量证明 `chre_prefilter_9e2247ad1e6e01a778d98a9d`。原 `SHADOW` 策略
`rule_extract_2025_c4_prefilter_shadow_20261215` 已变为 `SUPERSEDED`。
后续新创建的抽取批次才会使用 `SAFE_SKIP`，历史批次不受影响。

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
  --config-release-id rel_charter_extract_2025_v19 \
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
