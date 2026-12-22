# V1 招生域 v0.8.0 真实影子批次核对

日期：2026-12-22

| 项目 | 值 |
| --- | --- |
| 学校与章程 | 重庆师范大学 2025 年普通本科招生章程 |
| 导入批次 | `charter_import_e06deff262d5bdf5` |
| 配置 release | `rel_charter_extract_2025_v30`（`PUBLISHED`） |
| 隔离策略 | `rule_extract_2025_c4_v1_scope_v4_shadow_20261222`（非 ACTIVE） |
| 真实影子批次 | `fd6a136c-d848-4d96-a653-14204ad04c1c` |
| 来源快照 | `afc7fa60e8ce0c25fb12b0a0976639a7d7e68ab3784a9ddb41b813f4b42726e2` |
| 差异哈希 | `e691688fbf15778e52e12b1a15c6513efd9992c7a3bdc0437c36f90f97602110` |
| 不可变影子证明 | `chre_shadow_586a551c6279a3373c0d9874` |

批次固定使用：

- `source-unit-v4`
- 主抽取 `m8_rule_extract_units@v13`
- 预筛 `m8_rule_prefilter_units@v4`
- `hard-cues-v5`
- `deepseek-flash`
- 并发 4、预筛批量 32、同批次重打包开启

## 批次结果

58 个来源单元最终处置：

| 处置 | 数量 |
| --- | ---: |
| `NOT_RELEVANT` | 43 |
| `OUT_OF_V1_SCOPE` | 10 |
| `RULE` | 2 个来源单元，共 3 条硬规则 |
| `ADVISORY` | 3 个来源单元，共 5 条提醒 |
| `UNSUPPORTED` | 0 |

3 条硬规则：

1. 英语专业报考语种限英语。
2. 化学、材料类、生物科学、生物技术不招收色盲考生。
3. 化学、材料类、生物科学、生物技术不招收色弱考生。

## 重点条款

- 第六条、第七条定向培养内容及音乐、舞蹈、美术、设计、体育特招条款共 10 个来源单元
  为 `OUT_OF_V1_SCOPE`，没有生成规则或提醒。
- 第十一条第 2 项拆成色盲、色弱两条独立规则，范围均为化学、材料类、生物科学、生物技术。
- 第十九条第（一）项由 `soft-health-advisory-v1` 确定性生成 3 条健康提醒，没有调用主模型，
  没有出现 schema 拒绝或硬规则。
- 第十九条第（二）项生成 1 条 `NAMED_MAJORS / LANGUAGE` 提醒，作用专业为翻译。
- 第十九条第（三）项生成 1 条 `ALL_MAJORS_EXPLICIT / LANGUAGE` 提醒，没有返回
  `UNSUPPORTED`。

## 预筛核对

- 45 个来源单元进入预筛阶段；
- 模型建议 `SAFE_SKIP` 42 个，其中 38 个满足安全跳过条件；
- 38 个符合条件的候选最终全部为 `NOT_RELEVANT`，活跃规则候选、规则证据和提醒引用均为 0；
- `false_safe_skip_count=0`、`missed_rule_count=0`、`missed_evidence_count=0`、
  `missed_advisory_count=0`；
- 4 个 `SAFE_SKIP` 建议未生效：1 个命中 `AMBIGUITY` 门禁、1 个命中
  `V1_SCOPE_BOUNDARY` 门禁、2 个低于置信度门槛；
- 3 个阻断门禁分别为 `HARD_CUE`、`AMBIGUITY`、`V1_SCOPE_BOUNDARY`；
- `critical_diff_count=0`。

## 上线结论

真实影子结果满足激活条件：范围外条款未形成规则，普通色觉硬规则完整保留，第十九条只产生
5 条提醒，预筛零误跳、零漏规则、零漏证据。该批次随后用于绑定预筛质量证明
`chre_prefilter_107258ba8f08baa3045756fc` 并切换最终 ACTIVE policy。
