# 完整条款上下文 v5 影子测评核对记录

日期：2026-12-23

## 当前结论

本次影子测评已完成三轮迭代，当前仍**不能签核或启用 `source-unit-v5`**。

- 最新报告状态：`PENDING_HUMAN_REVIEW`
- 契约阻塞：`SHADOW_EXTRACTION_FAILED`
- 三类章程覆盖、144/144 来源单元上下文映射、模型真实性和配置一致性均通过
- 候选失败单元已从 4 条降到 1 条
- 当前唯一失败是外语口试要求缺少受控画像字段，属于产品画像能力边界，不是 v5 上下文
  分组或模型输出格式缺陷
- 当前 ACTIVE 策略保持 `source-unit-v4` 不变，未签核任何影子证明

## 最新执行身份

| 项 | 值 |
| --- | --- |
| 配置 release | `rel_charter_extract_2025_v31` |
| 导入批次 | `charter_import_dd298554ac2e9335` |
| 来源快照 | `15a5621b0830a5678c434fa4fe97aa0e2ba43fc95f4d567e8a86a6427b36c4d7` |
| v4 基线策略 | `rule_extract_2025_c4_clause_context_v4_shadow_20261223` |
| v4 基线批次 | `6eb816c0-60a4-4142-a4f2-bd2894c2796c` |
| v5 候选策略 | `rule_extract_2025_c4_clause_context_v5_shadow_20261223` |
| v5 候选批次 | `110f26bc-80d9-4c91-bdf2-ec73b8ba2842` |
| 最新报告 | `/private/tmp/charter-clause-context-shadow-20261223-v3.json` |
| 报告文件 SHA-256 | `41fef1320989a6356f797316a1cee18554e85690c1f5000c7bc537c8d4a63766` |

## 样本与上下文覆盖

| 学校 | 来源单元 | 特征 |
| --- | ---: | --- |
| 安徽工程大学 | 40 | `NO_ARTICLE_NUMBER` |
| 兰州交通大学 | 41 | `ARTICLE_NUMBERED` |
| 湖南师范大学 | 63 | `ARTICLE_NUMBERED` + `TABLE_OR_ATTACHMENT` |

最新候选批次形成 93 个完整条款上下文，覆盖 144/144 个来源单元：

- `mapping_available=true`、`valid=true`
- `uncovered_unit_ids=[]`
- `duplicate_assignment_unit_ids=[]`
- `fallback_context_ids=[]`
- `size_fallback_count=0`

## 最新指标

| 指标 | v4 基线 | v5 候选 |
| --- | ---: | ---: |
| 来源单元 | 144 | 144 |
| 完整条款上下文 | 144 | 93 |
| 预筛调用 | 6 | 6 |
| 主模型调用 | 17 | 15 |
| 耗时 | 35.11 秒 | 37.07 秒 |
| 实际费用（microUSD） | 74,330 | 81,745 |
| 失败单元 | 4 | 1 |

本轮候选估算净节省为 `-18,428 microUSD`，尚未观察到成本收益。

## 四轮失败处理结果

| 来源单元 | 原失败 | 最新处置 |
| --- | --- | --- |
| `rsu_308d5b82e0b7c641f144f48c` | `RULE_MODEL_OUTPUT_MALFORMED: all-major advisory requires explicit scope evidence` | `RULE`，正常生成英语专业语种规则和公共外语提醒 |
| `rsu_a30f71db68437a3ec54603ed` | `RULE_MODEL_OUTPUT_MALFORMED: all-major advisory requires explicit scope evidence` | `ADVISORY`，由确定性后录取语言提醒门禁识别，不调用主模型 |
| `rsu_7f657361a3692605ba430ec0` | `RULE_UNIT_UNKNOWN` | `NOT_RELEVANT`，确定性识别为连续编号子项的条款引导语 |
| `rsu_b7ef6d79e262318f98f6de8e` | `RULE_MODEL_UNSUPPORTED` | 仍为 `RULE_MODEL_UNSUPPORTED` |

剩余单元原文要求报考外国语言文学相关专业的考生参加省级外语口试且成绩合格，但当前受控
画像字段没有“外语口试参加情况/口试成绩”。模型返回 `UNSUPPORTED` 是符合当前契约的
正确行为；不得把它伪装成普通规则、提醒或无关条款来绕过影子门禁。

## 最新 12 个关键差异

### 语言提醒与覆盖改进（5 项）

- `ADVISORY_ADDED_IN_SHADOW` 2 项：兰州交通大学公共外语提醒、湖南师范大学各专业只开设
  英语公共课提醒
- `COVERAGE_CHANGED` 3 项：上述两项从基线的抽取失败变为候选的 `RULE` / `ADVISORY`；
  安徽工程大学“不能准确识别颜色”条款从基线 `UNSUPPORTED` 变为候选规则

### 色觉规则修正（4 项）

- `RULE_MISSING_IN_SHADOW` 1 项：基线错误的色弱规则
  `color_weak_forbidden_majors`
- `RULE_ADDED_IN_SHADOW` 2 项：正确色弱规则和“不能准确识别颜色”规则
- `RULE_CHANGED` 1 项：色盲规则规则 key 变化，原专业范围与表达式保持一致

### 其余规则差异（3 项）

- 安徽工程大学英语专业语言要求：基线 1 条，候选包含安徽工程大学与兰州交通大学各 1 条
- 湖南师范大学艺术设计学（中外合作办学）外语单科 75 分要求：仅规则 key 变化
- 兰州交通大学色盲规则：条件、规则 key 和专业范围一致，候选少了 1 条重叠截取的专业
  范围证据

## 已完成修复

- `39f3670`：`clause_contexts_json` 纳入公开章程 Prompt 变量白名单；修复影子快照 SQL
  的 `DISTINCT` 排序；失败候选批次不再继续生成报告。
- `a4d5ae6`：v5 语言提醒识别扩展、全校范围证据兜底；结构引导语失败对账改为可恢复
  `NOT_RELEVANT`，且新增行为仅作用于 `source-unit-v5`。
- `5bb0d37`：将结构引导语对账接入并发批次收尾路径，并用并发 1/4 双路径回归覆盖。

## 当前需要决策

剩余 1 条不是代码缺陷，有三种处理方式：

1. 扩展受控画像，增加外语口试参加情况/成绩字段，并补齐用户采集与回填流程；
2. 若本次只验证 v5 的完整条款上下文分组能力，使用新的三校真实批次，避开当前画像字段
   无法表达的资格条件；
3. 放宽影子门禁，不再把语义明确的 `UNSUPPORTED` 计为失败，但会改变已确认的验收标准，
   需要单独设计和签署，不建议在本轮直接执行。
