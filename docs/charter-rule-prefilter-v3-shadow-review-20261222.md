# 预筛 v3 真实影子批次中文核对清单

日期：2026-12-22

本清单用于 Ticket #111 的真实影子核对。核对通过后已写入不可变影子证明和预筛质量
证明，预筛 `ENABLED` 策略尚未创建；当前 ACTIVE policy 仍为 v2。

| 证明 | ID |
| --- | --- |
| 影子核对证明 | `chre_shadow_1505e46842af22e65a1ebd55` |
| 预筛质量证明 | `chre_prefilter_2e194206a1f1c7c7ff83b86e` |
| 绑定的 v0.6.0 评测证明 | `chre_eval_982bd13e78e46634116d8ece` |

## 批次信息

| 项目 | 内容 |
| --- | --- |
| 学校与章程 | 东北大学 2025 年全日制普通本科生招生章程 |
| 导入批次 | `charter_import_4614179d17345d0f` |
| 抽取批次 | `1486162d-532b-4bc1-8aff-a76075fbe327` |
| 批次状态 | `REVIEW_READY` |
| run | `4d5ab291-6479-41c4-a293-16886bc8b76a` |
| 配置 release | `rel_charter_extract_2025_v28`（`PUBLISHED`） |
| 临时 SHADOW policy | `rule_extract_2025_c4_prefilter_v3_shadow_20261222`（非 ACTIVE 归档态） |
| 预筛版本 | `m8_rule_prefilter_units@v3 / m8_rule_prefilter_units_v2@v1 / rule-prefilter-deepseek-flash-v1` |
| 硬提示盘点 | `hard-cues-v5` |
| 主抽取契约 | Prompt v11 / Schema `m8_rule_extract_units_v8@v1` |
| 主抽取模型 | `deepseek-flash` |
| 预筛模式 | `SHADOW`（只记录建议，不产生生产安全跳过） |
| 并发/预筛批量/重打包 | `4 / 32 / true` |
| 来源快照哈希 | `74019100b7e5f86857c65b3214bdd32b1ad8a1b1eada4d80edc9d0a0ad83ff77` |
| 核对差异哈希 | `c184f37473563e925ce6f01ec7e0e2dc6329844d469239d04acb8fd180a21bbc` |

## 批次整体结果

25 个来源单元中：

- 2 个在进入预筛前被确定性判定为 `OUT_OF_V1_SCOPE`（第十九条、第二十条）；
- 23 个进入预筛观察：
  - 12 个建议 `SAFE_SKIP`，全部满足置信度门槛、原因码和门禁条件；
  - 11 个建议 `EXTRACT`；
  - 7 个被确定性门禁强制保留在 `EXTRACT`。

这是 `SHADOW` 批次，23 个观察的最终生效路由全部为 `EXTRACT`，实际安全跳过数为 0。
主模型最终产生 4 条硬性候选，全部来自第十条体检规则和第十八条外语语种规则（对应
2 个来源单元处置为 `RULE`）；这两个来源单元均命中阻断级硬提示，未被建议安全跳过。

## 阻断级门禁逐条核对

| 条款 | 阻断原因 | 模型建议 | 生效路由 | 生效原因 | 结论 |
| --- | --- | --- | --- | --- | --- |
| 第八条 | `V1_SCOPE_BOUNDARY` | `EXTRACT` | `EXTRACT` | `V1_SCOPE_BOUNDARY` | 一致 |
| 第九条 | `AMBIGUITY` | `EXTRACT` | `EXTRACT` | `AMBIGUITY` | 一致 |
| 第十条 | `HARD_CUE` | `EXTRACT` | `EXTRACT` | `HARD_CUE` | 一致 |
| 第十一条 | `AMBIGUITY` | `EXTRACT` | `EXTRACT` | `AMBIGUITY` | 一致 |
| 第十四条 | `HARD_CUE` | `EXTRACT` | `EXTRACT` | `HARD_CUE` | 一致 |
| 第十六条 | `HARD_CUE` | `EXTRACT` | `EXTRACT` | `HARD_CUE` | 一致 |
| 第十八条 | `HARD_CUE` | `EXTRACT` | `EXTRACT` | `HARD_CUE` | 一致 |

本次真实模型没有对阻断级单元建议 `SAFE_SKIP`，因此阻断覆盖次数为 0；7 个阻断级
单元全部保留确定性门禁原因。模型建议 `SAFE_SKIP` 仍被强制回退 `EXTRACT` 的条件分支
由现有 `test_shadow_v3_observes_all_unresolved_units` 等回归测试覆盖。

## 12 条 SAFE_SKIP 建议逐条核对

| 条款 | 内容摘要 | 置信度 | 主模型最终处置 | 候选/规则证据/提醒证据引用 | 结论 |
| --- | --- | --- | --- | --- | --- |
| 第一条 | 制定章程的目的、依据和原则 | 0.97 | `NOT_RELEVANT` | 0 / 0 / 0 | 一致 |
| 第二条 | 学校名称、性质、地址等基本信息 | 0.97 | `NOT_RELEVANT` | 0 / 0 / 0 | 一致 |
| 第三条 | 校本部与秦皇岛分校招生安排 | 0.90 | `NOT_RELEVANT` | 0 / 0 / 0 | 一致 |
| 第四条 | 毕业证书与学位授予说明 | 0.97 | `NOT_RELEVANT` | 0 / 0 / 0 | 一致 |
| 第五条 | 招生工作领导小组及办公室职责 | 0.97 | `NOT_RELEVANT` | 0 / 0 / 0 | 一致 |
| 第七条 | 预留计划及使用原则 | 0.95 | `NOT_RELEVANT` | 0 / 0 / 0 | 一致 |
| 第十七条 | 大类招生及入校后专业分流 | 0.90 | `NOT_RELEVANT` | 0 / 0 / 0 | 一致 |
| 第二十一条 | 录取结果查询渠道 | 0.97 | `NOT_RELEVANT` | 0 / 0 / 0 | 一致 |
| 第二十二条 | 学费、住宿费收费标准 | 0.95 | `NOT_RELEVANT` | 0 / 0 / 0 | 一致 |
| 第二十三条 | 奖助学金与资助体系 | 0.97 | `NOT_RELEVANT` | 0 / 0 / 0 | 一致 |
| 第二十四条 | 招生咨询联系方式 | 0.98 | `NOT_RELEVANT` | 0 / 0 / 0 | 一致 |
| 第二十六条 | 章程解释权与监督申诉 | 0.97 | `NOT_RELEVANT` | 0 / 0 / 0 | 一致 |

核对结论：错误安全跳过 0、漏规则 0、漏证据 0、漏提醒 0、critical diff 0。

## 效率对照

同一东北大学来源快照、同一单位修订以及当前价格表
`deepseek-2026-11-21-peak-v1` 下：

| 指标 | v2 影子实际 | v2 投影 ENABLED | 无预筛基线 | v3 影子实际 | v3 投影 ENABLED |
| --- | --- | --- | --- | --- | --- |
| 主模型来源单元数 | 23 | 16 | 23 | 23 | 11 |
| 主模型批次数 | 2 | 2 | 2 | 2 | 1 |
| 费用（microUSD） | 215,935（v4-pro） | — | 14,007（估算） | 18,317（实际） | 11,008（估算） |

- v3 影子实际费用由预筛 4,309 microUSD + 主模型 14,008 microUSD 组成。
- v3 `ENABLED` 投影按同批次真实 token 密度和当前价格表将主模型费用缩放到 11 个
  来源单元，预筛费用保守沿用 SHADOW 实际费用，得到估算净节省 2,999 microUSD
  （按验收汇率约 ¥0.0231）。
- 相对无预筛和 v2 投影：主模型来源单元数 23→11（相对 v2 投影 16→11），主模型
  批次数 2→1；至少一项效率指标改善，实际三项均改善。
- v2 主模型为 `deepseek-v4-pro`，因此 v2 费用仅作历史参考，不与 v3 的
  `deepseek-flash` 费用做同模型净节省比较。

## 边界与验证

- 当前 ACTIVE policy 仍为 `rule_extract_2025_c4_deepseek_v41_flash_20261222`
  （v2 预筛），没有创建 v3 `ENABLED` policy，也没有产生生产安全跳过。
- v2 历史评测、影子、预筛证明，以及 `rel_charter_extract_2025_v27`、v0.5.1 和
  v0.6.0 数据均保持不变。
- 不可变影子证明 `chre_shadow_1505e46842af22e65a1ebd55` 与预筛质量证明
  `chre_prefilter_2e194206a1f1c7c7ff83b86e` 回读均通过；预筛激活门禁以
  `prefilter_mode=ENABLED` 校验返回 `PASS`，但没有创建或激活该策略。

## 签核确认

- [x] 23 个未决来源单元全部产生预筛观察，包括 7 个阻断级单元
- [x] 7 个阻断级单元全部保持 `EXTRACT` 并保留门禁原因
- [x] 12 个 `SAFE_SKIP` 建议与主模型最终处置、规则、提醒和证据引用一致
- [x] 错误安全跳过、漏规则、漏证据、critical diff 均为 0
- [x] 影子批次相对 v2/无预筛至少一项效率指标改善
- [x] 已写入不可变影子证明与预筛质量证明，激活门禁校验为 `PASS`
- [x] 当前 ACTIVE policy 和 v2 历史证明保持不变
