# 规则抽取 v0.8.0 草稿：V1 艺术、体育与定向招生域

日期：2026-12-22

草稿数据集：

```text
data/golden/charter-rule-extraction-hunan-2025-v0.8.0-draft/
  cases.jsonl
  manifest.json
```

当前 `owner_status=PENDING_SIGNOFF`、`immutable=true`，尚未签核，不得用于真实模型
评测证明、影子证明或切换 ACTIVE policy。

- `cases_sha256 = b4754b1fae5cf5a72b1c96921edc0ed2093c8dd6583c69d411b154c79c9c666b`
- `dataset_sha256 = ae2648597d15a53550300fe001ecbcc6debbdc42a45afbf6bd0409a59819df4a`

## 1. 版本边界

- 已签字 `v0.7.0` 保持不变；本草稿复制其 37 条用例，全部切换到 `source-unit-v4`。
- v0.8.0-draft 共 43 条（`DEBUG=28`、`HOLDOUT=15`）。
- 沿用 `m8_rule_extract_units@v13`、Schema `m8_rule_extract_units_v8@v1`、
  `source-units-v5`、`hard-cues-v5` 和预筛 Prompt v4。
- `source-unit-v3` 保留旧门禁行为；只有 `source-unit-v4` 启用
  `v1-admission-scope-v2` 和 `admission-timing-v1`。

## 2. 原有重庆师范大学用例调整

| 用例 | v0.7.0 预期 | v0.8.0-draft 预期 | 原因 |
| --- | --- | --- | --- |
| `prefilter-035-special-plan-program-description` | `NOT_RELEVANT` | `OUT_OF_V1_SCOPE` | 定向培养计划属于 V1 不支持招生域 |
| `prefilter-036-special-plan-local-teacher-program` | `NOT_RELEVANT` | `OUT_OF_V1_SCOPE` | 地方优师计划属于定向类招生 |
| `prefilter-037-special-plan-post-admission-agreement` | `NOT_RELEVANT` | `OUT_OF_V1_SCOPE` | 地方优师计划履约内容不属于 V1 |

三条内容都应在预筛/主模型前关闭，不产生规则候选、提醒或人工异常。

## 3. 新增用例

| 用例 | 分区 | 原文场景 | 预期 |
| --- | --- | --- | --- |
| `v1-scope-039-mixed-art-article` | `DEBUG` | 第十一条音乐健康、普通理科色觉、美术设计色觉三个子项 | 音乐和艺术子项 `OUT_OF_V1_SCOPE`；化学/材料/生物子项保留色弱、色盲规则；引导语 `NOT_RELEVANT` |
| `v1-scope-040-art-program-restrictions` | `HOLDOUT` | 音乐表演方向限制、舞蹈专业舞种限制 | 两条均为 `OUT_OF_V1_SCOPE`，不生成规则 |
| `v1-scope-041-sports-special-admission` | `HOLDOUT` | 报考体育类专业并参加体育专业统考 | `OUT_OF_V1_SCOPE`，不调用模型 |
| `v1-scope-042-ordinary-art-named-majors` | `DEBUG` | 广播电视编导、戏剧影视文学执行普通类专业录取规则 | `NOT_RELEVANT`，不得因专业名称误判为艺术特殊招生 |
| `v1-scope-043-filter-art-from-mixed-rule` | `DEBUG` | 软件工程、视觉传达设计共用外语语种要求 | 保留软件工程规则，删除视觉传达设计范围，不丢弃整条规则 |
| `v1-scope-044-post-admission-language-advisories` | `DEBUG` | 第十九条翻译专业分流语种要求、学校公共基础外语安排 | 两条均为 `LANGUAGE` 提醒，不生成硬规则、不返回 `UNSUPPORTED` |

## 4. 离线 fixture 验证

- 43/43 用例通过，`failed_case_ids=[]`；
- `DEBUG=28`、`HOLDOUT=15`；
- 硬召回、精确率、高风险召回、范围/证据/单元闭合准确率均为 1.0；
- 越界扩围、不可定位证据、未闭合单元均为 0；
- 因尚未签核，门禁状态为 `BLOCKED_PENDING_SIGNOFF`。

## 5. Francis 签字确认项

- [ ] 确认定向、艺术和体育招生属于 V1 范围外，使用 `OUT_OF_V1_SCOPE`
- [ ] 确认不按专业名称关键词判定；广播电视编导等普通批专业不误跳过
- [ ] 确认混合条款保留普通专业范围，艺术范围抽取后过滤
- [ ] 确认第十一条第 2 项普通理科色觉限制保留
- [ ] 确认第十九条录取后分流/教学语言安排只生成 `LANGUAGE` 提醒，不生成硬规则
- [ ] 确认 `source-unit-v4` 新版本与 `source-unit-v3` 历史行为隔离
- [ ] 确认 `DEBUG=28`、`HOLDOUT=15` 分区与 manifest 哈希
