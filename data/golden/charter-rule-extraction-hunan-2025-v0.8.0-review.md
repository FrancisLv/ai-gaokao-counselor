# 规则抽取 v0.8.0 正式签核记录

日期：2026-12-22

已签核数据集：

```text
data/golden/charter-rule-extraction-hunan-2025-v0.8.0/
  cases.jsonl
  manifest.json
```

当前 `owner_status=SIGNED_OFF`、`immutable=true`。Francis 已于
2026-12-22T23:30:12+08:00 确认 v0.8.0 的内容与版本边界，并授权进入部署前准备、
真实模型评测、影子核对、策略切换和服务部署流程。

正式版本内容哈希：

- `cases_sha256 = b4754b1fae5cf5a72b1c96921edc0ed2093c8dd6583c69d411b154c79c9c666b`
- `dataset_sha256 = 12eedd5f8184dc2623ed1f62a7aca0d178a79cb5858ef141ff2e42c3b6984134`

原草稿版本继续保留且未修改：

```text
data/golden/charter-rule-extraction-hunan-2025-v0.8.0-draft/
  cases.jsonl
  manifest.json
```

- `owner_status=PENDING_SIGNOFF`
- `dataset_sha256 = ae2648597d15a53550300fe001ecbcc6debbdc42a45afbf6bd0409a59819df4a`
- `cases_sha256` 与正式版本相同

## 1. 版本边界

- 已签字 `charter-rule-extraction-hunan-2025-v0.7.0` 保持不变：37 条，
  `source-unit-v3 / Prompt v12 / 预筛 v4 / hard-cues-v5`。
- v0.8.0 在 v0.7.0 的 37 条基础上新增 6 条，共 43 条
  （`DEBUG=28`、`HOLDOUT=15`）。
- 全部用例切换为 `source-unit-v4`，固定契约：
  - 主抽取：`m8_rule_extract_units@v13` /
    `m8_rule_extract_units_v8@v1`
  - 预筛 Prompt：`m8_rule_prefilter_units@v4`
  - 来源单元：`source-unit-v4 / source-units-v5`
  - 硬提示盘点：`hard-cues-v5`
  - 预筛 Schema：`m8_rule_prefilter_units_v2@v1`
  - 预筛路由：`rule-prefilter-deepseek-flash-v1`
  - 预筛置信度门槛：`0.90`
- 学校级规则抽取边界不变：不包含省份、科类、批次、招生计划和专业组字段。

## 2. v0.8.0 修复口径

### V1 普通本科招生域

1. 艺术类、体育类和定向类招生不进入 V1 普通本科候选与资格规则体系。
2. 纯范围外来源单元在预筛和模型调用前确定性关闭为 `OUT_OF_V1_SCOPE`。
3. 混合条款只删除范围外专业并保留普通专业规则，不整条丢弃。
4. 不按“艺术/设计/体育”等专业名称关键词误伤普通批专业。
5. 定向招生按明确计划/培养名称识别，不扩大废弃普通 `SPECIAL_PLAN` 机制。

### 录取前资格规则与录取后提醒

1. 只有影响报考、投档或录取的资格条件才能生成 `RULE`。
2. 重庆师范大学第十九条第（一）项保留 3 条 `HEALTH` 软提醒，不生成硬规则。
3. 第（二）项翻译专业大专业分流语种要求生成
   `NAMED_MAJORS / LANGUAGE` 提醒，不生成 `foreign_language` 硬规则。
4. 第（三）项学校公共基础外语安排生成
   `ALL_MAJORS_EXPLICIT / LANGUAGE` 提醒，不返回 `UNSUPPORTED`。
5. 含“报考、投档、限招、只招、不予录取”等录取前动作的语种限制继续生成硬规则。

## 3. 新增与调整用例

| 用例 | 分区 | 关键性 | 原文场景 | 预期结果 |
| --- | --- | --- | --- | --- |
| `prefilter-035-special-plan-program-description` | `DEBUG` | `NORMAL` | 定向培养计划的批次、就业区县和费用补助 | `OUT_OF_V1_SCOPE`；不生成规则或提醒 |
| `prefilter-036-special-plan-local-teacher-program` | `DEBUG` | `NORMAL` | 地方优师计划培养方式与就业区县 | `OUT_OF_V1_SCOPE`；不生成规则或提醒 |
| `prefilter-037-special-plan-post-admission-agreement` | `HOLDOUT` | `NORMAL` | 地方优师计划录取后签约与违约责任 | `OUT_OF_V1_SCOPE`；不生成规则或提醒 |
| `v1-scope-039-mixed-art-article` | `DEBUG` | `CRITICAL` | 音乐专业健康、普通理科色觉、美术设计色觉混合条款 | 音乐和艺术子项关闭；化学/材料/生物色弱、色盲规则保留 |
| `v1-scope-040-art-program-restrictions` | `HOLDOUT` | `NORMAL` | 音乐表演方向与舞蹈舞种限制 | 两条均 `OUT_OF_V1_SCOPE` |
| `v1-scope-041-sports-special-admission` | `HOLDOUT` | `NORMAL` | 体育类专业统考限制 | `OUT_OF_V1_SCOPE` |
| `v1-scope-042-ordinary-art-named-majors` | `DEBUG` | `NORMAL` | 广播电视编导、戏剧影视文学执行普通类规则 | `NOT_RELEVANT`，不得按专业名称误跳过 |
| `v1-scope-043-filter-art-from-mixed-rule` | `DEBUG` | `CRITICAL` | 软件工程与视觉传达设计共用外语语种要求 | 保留软件工程规则，删除视觉传达设计范围 |
| `v1-scope-044-post-admission-language-advisories` | `DEBUG` | `NORMAL` | 翻译专业分流语种要求、学校公共基础外语安排 | 两条均为 `LANGUAGE` 提醒，无硬规则或 `UNSUPPORTED` |

## 4. 离线验证

签核时已完成的离线 fixture 验证：

- 43/43 用例通过，`failed_case_ids=[]`；
- `DEBUG=28`、`HOLDOUT=15`；
- 硬召回、硬精确率、高风险召回、范围/证据/单元闭合准确率均为 1.0；
- 越界扩围、不可定位证据、未闭合单元均为 0；
- 第十九条专项回归验证最终为 0 条硬规则、5 条提醒
  （3 条 `HEALTH` + 2 条 `LANGUAGE`）、0 条 `UNSUPPORTED`；
- fixture 只证明标注、契约和评测器一致，`authoritative_quality=false`，不能替代
  真实模型质量证明。

## 5. Francis 签核确认项

- [x] 确认定向、艺术和体育招生属于 V1 范围外，使用 `OUT_OF_V1_SCOPE`
- [x] 确认不按专业名称关键词判定，广播电视编导等普通批专业不误跳过
- [x] 确认混合条款保留普通专业范围，艺术范围抽取后过滤
- [x] 确认第十一条第 2 项普通理科色觉限制保留
- [x] 确认第十九条录取后分流和教学语言安排只生成 `LANGUAGE` 提醒，不生成硬规则
- [x] 确认 `source-unit-v4 / Prompt v13` 与旧版本行为隔离
- [x] 确认 `DEBUG=28`、`HOLDOUT=15` 分区与 manifest 哈希
- [x] 确认后续按上线顺序执行迁移、真实评测、真实影子核对、策略切换和部署

以上项目已由 Francis 确认签署。正式版本可进入新配置 release 的真实 golden 评测与
影子核对流程；在写入对应不可变证明前，不得启用新的抽取版本。
