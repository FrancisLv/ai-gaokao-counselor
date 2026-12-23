# 完整条款上下文 v5 影子测评核对记录

日期：2026-12-23

## 结论

本次影子测评已完成，但**尚不能签核或启用 `source-unit-v5`**。

- 报告状态：`PENDING_HUMAN_REVIEW`
- 契约阻塞：`SHADOW_EXTRACTION_FAILED`
- 三类章程覆盖、144/144 来源单元上下文映射、模型真实性和配置一致性均通过
- 候选批次仍有 4 条单元级失败；当前 ACTIVE 策略保持 `source-unit-v4` 不变

## 执行身份

| 项 | 值 |
| --- | --- |
| 配置 release | `rel_charter_extract_2025_v31` |
| 导入批次 | `charter_import_dd298554ac2e9335` |
| 来源快照 | `15a5621b0830a5678c434fa4fe97aa0e2ba43fc95f4d567e8a86a6427b36c4d7` |
| v4 基线策略 | `rule_extract_2025_c4_clause_context_v4_shadow_20261223` |
| v4 基线批次 | `6eb816c0-60a4-4142-a4f2-bd2894c2796c` |
| v5 候选策略 | `rule_extract_2025_c4_clause_context_v5_shadow_20261223` |
| v5 候选批次 | `7e2ebabe-c9d7-4886-b23f-cb1e440aae75` |
| 原始报告 | `/private/tmp/charter-clause-context-shadow-20261223.json` |
| 报告文件 SHA-256 | `074468d98dccc54cc8e3980bad6e6a2bd31547142b4dfe4549d4b6012a42acee` |

首次候选运行发现 `clause_contexts_json` 未纳入公开章程变量白名单，导致官方联系方式被内容
安全规则误拦截；修复提交为 `39f3670`。该失败批次 `9eaf06c3-2138-47d3-80cc-3e3e17c38043`
保留为 `FAILED`，未作为本次证据；本次复用已完成 v4 基线，只重新运行了 v5 候选。

## 样本与覆盖

| 学校 | 来源单元 | 特征 |
| --- | ---: | --- |
| 安徽工程大学 | 40 | `NO_ARTICLE_NUMBER` |
| 兰州交通大学 | 41 | `ARTICLE_NUMBERED` |
| 湖南师范大学 | 63 | `ARTICLE_NUMBERED` + `TABLE_OR_ATTACHMENT` |

候选批次形成 93 个完整条款上下文，覆盖 144/144 个来源单元：

- `mapping_available=true`、`valid=true`
- `uncovered_unit_ids=[]`
- `duplicate_assignment_unit_ids=[]`
- `fallback_context_ids=[]`
- `size_fallback_count=0`

## 指标

| 指标 | v4 基线 | v5 候选 |
| --- | ---: | ---: |
| 来源单元 | 144 | 144 |
| 完整条款上下文 | 144 | 93 |
| 预筛调用 | 6 | 6 |
| 主模型调用 | 17 | 21 |
| 耗时 | 35.11 秒 | 44.69 秒 |
| 实际费用（microUSD） | 74,330 | 96,765 |
| 失败单元 | 4 | 4 |

候选批次估算净节省为 `-18,557 microUSD`，本期没有观察到成本收益。

## 候选批次 4 条失败

| 来源单元 | 学校 / 原文摘要 | v4 基线 | v5 候选 |
| --- | --- | --- | --- |
| `rsu_308d5b82e0b7c641f144f48c` | 兰州交通大学第十五条，英语专业限外语语种为英语 | `RULE_MODEL_OUTPUT_MALFORMED` | `RULE_MODEL_OUTPUT_MALFORMED` |
| `rsu_a30f71db68437a3ec54603ed` | 湖南师范大学第三十四条，只开设英语公共课 | `RULE_MODEL_OUTPUT_MALFORMED` | `RULE_MODEL_OUTPUT_MALFORMED` |
| `rsu_b7ef6d79e262318f98f6de8e` | 湖南师范大学第三十五条，外语口试要求及例外 | `RULE_MODEL_UNSUPPORTED` | `RULE_MODEL_UNSUPPORTED` |
| `rsu_7f657361a3692605ba430ec0` | 安徽工程大学身体健康状况总述及“患有下列疾病者……”引导语 | `NOT_RELEVANT` | `UNSUPPORTED / RULE_UNIT_UNKNOWN` |

前三条在 v4 与 v5 中均失败，不是 v5 上下文分组新增的失败；第四条是候选新增失败，属于本次
候选回退。任何候选失败都会触发 `SHADOW_EXTRACTION_FAILED`，因此当前报告不可签核。

## 9 个关键差异

### 1. 安徽工程大学色弱规则：旧规则被新规则替换（2 项）

- `RULE_MISSING_IN_SHADOW`：`15954951...92938ab`
- `RULE_ADDED_IN_SHADOW`：`33f3f4d9...5e3aea2`

同一原文 `rsu_399a80dcf3c54272a98451bd`。v4 规则把 `COLOR_BLIND` 误加入色弱限制，
编译状态为 `NEEDS_REVIEW`；v5 只限制 `COLOR_WEAK` 且为 `COMPILED`。差异是语义修正，
但需人工确认。

### 2. 三项仅规则 key / reason code 变化（3 项）

- 安徽工程大学英语专业外语语种要求：`58fcccf8...d1d2aac`
- 安徽工程大学色盲专业范围：`859dded0...2f093`
- 湖南师范大学艺术设计学（中外合作办学）外语单科不低于 75 分：
  `8ba29c84...e5076`

三项的条件表达式、适用专业、要求值和编译状态一致，仅模型生成的 `rule_key` 或
`reason_code` 不同。

### 3. 兰州交通大学色盲规则证据列表变化（1 项）

`f10406f4...5cd75`：规则 key、专业范围和表达式一致。v4 额外保留了一段由同一来源单元
再次截取的专业范围证据；v5 保留条件证据和完整专业范围证据，没有丢失原文定位。

### 4. 安徽工程大学颜色识别限制：从失败提升为规则（2 项）

- `COVERAGE_CHANGED`：`98f9b8aa...bf48f`
- `RULE_ADDED_IN_SHADOW`：`ae0dfea0...86aa5`

v4 将“不能准确识别颜色”条款记为 `UNSUPPORTED`；v5 成功产出
`COLOR_DISCRIMINATION_MAJOR_RESTRICTION` 规则，是候选改进。

### 5. 安徽工程大学健康条款引导语：候选回退为失败（1 项）

`COVERAGE_CHANGED`：`f64eada5...2a695`。该段只是身体健康要求总述和“患有下列疾病者”
引导语，v4 判为 `NOT_RELEVANT`；v5 判为 `UNSUPPORTED / RULE_UNIT_UNKNOWN`，属于本次
需要修复的候选回归。

## 下一步

1. 先处理候选批次的 4 条失败，尤其是 `rsu_7f657361a3692605ba430ec0` 的回归和两条
   `RULE_MODEL_OUTPUT_MALFORMED`。
2. 重新运行 v5 候选影子批次，确认候选 `failure_count=0`。
3. 人工逐项确认上述关键差异；全部填写 `ACCEPTED` 或 `RESOLVED` 后，才可签核并持久化
   影子证明。
