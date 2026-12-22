# 预筛 v4 真实影子批次中文核对清单

日期：2026-12-22

本清单用于 v0.7.0 / 预筛 Prompt v4 / 主抽取 Prompt v12 的真实影子核对。当前已完成
配置 release、真实 golden 评测和真实 SHADOW 批次；**尚未写入不可变影子证明和预筛
质量证明，也尚未创建或激活 v4 ENABLED policy**。ACTIVE policy 仍为 v3。

> 后续 ADR-0108 已决定把定向招生纳入 V1 范围外。v0.8.0-draft 将把第六、七条改为
> `OUT_OF_V1_SCOPE`；本文件保留 v0.7.0 时代“无资格条件 → `NOT_RELEVANT`”的历史
> 核对结果，不修改该次影子批次数据。

| 项目 | 值 |
| --- | --- |
| 正式配置 release | `rel_charter_extract_2025_v29`（`PUBLISHED`） |
| v0.7.0 真实评测证明 | `chre_eval_69046bc0416abe4a91c26b09`（`PASS`） |
| v0.7.0 评测报告 | `/private/tmp/charter-rule-extraction-hunan-2025-v0.7.0-real-eval-v29-20261222.json` |
| 临时 SHADOW policy | `rule_extract_2025_c4_prefilter_v4_shadow_20261222`（非 ACTIVE） |
| 真实影子批次 | `b52f7f6e-25c4-48dc-b7d1-e2fb455a1588` |
| 影子差异哈希 | `9a76e13b644ec5e24b1ca6b6bf4d6baeab17e297a935b98c588948685e02444b` |
| 当前 ACTIVE policy | `rule_extract_2025_c4_prefilter_v3_enabled_final_20261222` |

## 1. 学校与批次

| 项目 | 内容 |
| --- | --- |
| 学校与章程 | 重庆师范大学 2025 年普通本科招生章程 |
| 导入批次 | `charter_import_e06deff262d5bdf5` |
| 来源修订 | `55837116-6f6a-4fdb-8f2d-6b30b829f989` |
| 对照旧批次 | `8a8cffa4-106a-4b57-b4ef-45489a44e2be`（Prompt v11 / 预筛 v3 ENABLED） |
| 新影子批次 | `b52f7f6e-25c4-48dc-b7d1-e2fb455a1588`（Prompt v12 / 预筛 v4 SHADOW） |
| 来源快照 | `afc7fa60e8ce0c25fb12b0a0976639a7d7e68ab3784a9ddb41b813f4b42726e2` |
| 主抽取模型 | `deepseek-flash` |
| 预筛模型 | `deepseek-flash` |
| 预筛模式 | `SHADOW`（只记录建议，不产生生产安全跳过） |
| 并发 / 预筛批量 / 重打包 | `4 / 32 / true` |

## 2. 本次目标条款

旧批次中三条内容均被主模型错误返回 `UNSUPPORTED / RULE_MODEL_UNSUPPORTED`。
新影子批次结果如下：

| 来源单元 | 条款 | 旧批次 | v4 模型建议 | 生效处理 | 主模型最终处置 |
| --- | --- | --- | --- | --- | --- |
| `rsu_3f1fc7910259135e09359aa3` | 第六条：小学教育定向培养计划、批次、就业区县、费用补助 | `UNSUPPORTED` | `SAFE_SKIP`，0.90 | 可安全跳过（SHADOW 下实际仍为 `EXTRACT`） | `NOT_RELEVANT`；0 规则、0 证据 |
| `rsu_40277956cd7928480904d8a4` | 第七条第一段：地方优师计划培养方式、批次和就业区县 | `UNSUPPORTED` | `SAFE_SKIP`，0.90 | 可安全跳过（SHADOW 下实际仍为 `EXTRACT`） | `NOT_RELEVANT`；0 规则、0 证据 |
| `rsu_0b6dcced717601303561d9cd` | 第七条第二段：费用、录取后签约、拒签后果、违约责任 | `UNSUPPORTED` | `SAFE_SKIP`，0.88 | 低于 0.90，拒绝安全跳过并回退主模型 | `NOT_RELEVANT`；0 规则、0 证据 |

第六条、第七条第二段不再形成 `UNSUPPORTED` 候选；第七条第一段也从
`UNSUPPORTED` 变为 `NOT_RELEVANT`。第三条在预筛阶段被安全地保守回退，而不是
直接跳过。

## 3. 批次整体结果

58 个来源单元中：

- 1 个（`rsu_5da4fee3fe44880a1b0b1ffb`，艺术类省级统考）在进入预筛前被确定性判为
  `OUT_OF_V1_SCOPE`；
- 57 个进入预筛观察：
  - 47 个建议 `SAFE_SKIP`；
  - 10 个建议 `EXTRACT`；
  - 41 个最终符合安全跳过条件；
  - 3 个因置信度低于 0.90 被拒绝；
  - 3 个虽被模型建议 `SAFE_SKIP`，但被确定性门禁覆盖为 `EXTRACT`。

`SHADOW` 模式下 57 个观察的生效路由均为 `EXTRACT`，实际安全跳过数为 0。
41 个符合条件的 `SAFE_SKIP` 建议全部与主模型最终结果一致：

- 最终处置均为 `NOT_RELEVANT`；
- 活跃候选引用 0；
- 规则证据引用 0；
- 提醒证据引用 0；
- 错误安全跳过 0、漏规则 0、漏证据 0、漏提醒 0、critical diff 0。

规则结果为 4 条硬规则和 3 条资格风险提醒，与旧批次一致。候选总数从旧批次的
11 条（4 `HARD_REQUIREMENT` + 7 `UNSUPPORTED`）降至 8 条（4 + 4），减少的
3 条正是第六条、第七条三条说明性内容的错误 `UNSUPPORTED` 候选。

保留的 4 条 `UNSUPPORTED` 中，`rsu_8c6c39c8f8e23f2a8e056239`（“学校以英语作为
公共基础外语安排教学”）在旧批次同样为 `RULE_MODEL_OUTPUT_MALFORMED`，不是本轮
优化引入的新失败。

## 4. 确定性阻断门禁

共有 8 个来源单元命中确定性阻断门禁，全部最终保持 `EXTRACT`，且生效原因与独立重算
结果一致：

| 来源条款 | 门禁原因 | 模型建议 | 生效路由 / 原因 | 结论 |
| --- | --- | --- | --- | --- |
| 第十一条第 2 项（色弱、色盲） | `HARD_CUE` | `EXTRACT` | `EXTRACT / HARD_CUE` | 一致 |
| 第十一条第 3 项（色盲） | `HARD_CUE` | `EXTRACT` | `EXTRACT / HARD_CUE` | 一致 |
| 第十二条（音乐表演声乐等） | `HARD_CUE` | `EXTRACT` | `EXTRACT / HARD_CUE` | 一致 |
| 第十三条（舞蹈学、舞蹈表演） | `HARD_CUE` | `EXTRACT` | `EXTRACT / HARD_CUE` | 一致 |
| 第十九条（师范类体检提醒） | `HARD_CUE` | `EXTRACT` | `EXTRACT / HARD_CUE` | 一致 |
| 第十四条（综合评优原则） | `V1_SCOPE_BOUNDARY` | `SAFE_SKIP` | `EXTRACT / V1_SCOPE_BOUNDARY` | 门禁覆盖成功 |
| 第十四条（“原则上”投档规则） | `AMBIGUITY` | `SAFE_SKIP` | `EXTRACT / AMBIGUITY` | 门禁覆盖成功 |
| 第十四条（艺术类录取规则） | `V1_SCOPE_BOUNDARY` | `SAFE_SKIP` | `EXTRACT / V1_SCOPE_BOUNDARY` | 门禁覆盖成功 |

确定性门禁共覆盖了 3 个模型错误建议 `SAFE_SKIP` 的单元。

## 5. 费用与投影

真实 SHADOW 批次实际调用与费用：

- 预筛 2 次调用，7,453 microUSD；
- 主模型 10 次调用（5 个原始批次，其中 1 个批次发生 schema 恢复），31,625 microUSD；
- SHADOW 合计 39,078 microUSD（按验收汇率约 ¥0.3009）。

按同批次真实 token 密度和当前价格表投影到 ENABLED：

- 主模型来源单元 57 → 16；
- 主模型批次 5 → 2；
- 预估主模型费用 8,877 microUSD；
- 预筛费用保守沿用 SHADOW 实际值 7,453 microUSD；
- 预估总费用 16,330 microUSD；
- 相对无预筛基线估算净节省 15,295 microUSD（约 ¥0.1178）。

该效率值是同一批次线性投影，不是正式计费证明；正式费用以 LLM Gateway 账本为准。

## 6. 等待确认

在写入不可变影子证明和预筛质量证明前，需要 Francis 确认：

- [ ] 41 个符合条件的 `SAFE_SKIP` 建议与主模型最终处置一致，无规则、证据或提醒引用
- [ ] 3 个低置信建议被拒绝，未直接安全跳过
- [ ] 3 个模型错误建议 `SAFE_SKIP` 的单元被确定性门禁覆盖为 `EXTRACT`
- [ ] 第六条、第七条三条内容全部不再形成 `UNSUPPORTED` 候选
- [ ] 4 条硬规则、3 条资格风险提醒与旧批次一致
- [ ] 当前 ACTIVE policy 仍为 v3 ENABLED，尚未切换生产

确认通过后，才会写入不可变影子证明与预筛质量证明，并继续创建新的 v4 ENABLED
policy。
