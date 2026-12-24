# 完整条款上下文 v5 三校干净样本影子核对记录

日期：2026-12-24

## 结论

本轮使用不含画像不可表达条件的三校真实章程完成配对影子测评，**所有自动门禁与人工
影子签核均已通过**；`source-unit-v5` 尚未正式启用，仍待后续真实评测、回退演练和
预筛质量证明。

- 签核报告状态：`PASS`
- 契约阻塞：`[]`
- 候选失败单元：`0`
- 三类章程覆盖：`NO_ARTICLE_NUMBER`、`ARTICLE_NUMBERED`、`TABLE_OR_ATTACHMENT`
- 来源单元上下文映射：145/145，未覆盖、重复映射和问题列表均为空
- 模型模式：真实模型 `deepseek-flash`
- 当前 ACTIVE 策略仍为 `source-unit-v4`

## 执行身份

| 项 | 值 |
| --- | --- |
| 配置 release | `rel_charter_extract_2025_v31` |
| 导入批次 | `charter_import_55e1322445428674` |
| 来源快照 | `5745aa651904dd9b687fd1d124f763cbb9ba6f7ea5a889f1e726d1eb44525703` |
| v4 基线策略 | `rule_extract_2025_c4_clause_context_v4_shadow_20261223` |
| v4 基线批次 | `6460d8f2-cdd0-4128-be43-0851f2063912` |
| v5 候选策略 | `rule_extract_2025_c4_clause_context_v5_shadow_20261223` |
| v5 候选批次 | `f052b78e-46dc-426e-a73b-e5252688dbb4` |
| 原始报告 | `/private/tmp/charter-clause-context-shadow-clean-20261224-v3.json` |
| 报告文件 SHA-256 | `ca0a34c4bf9502cc69160420d06e4302b340da089ae26d405d4dfb6d730f6d71` |
| 签核报告 | `/private/tmp/charter-clause-context-shadow-clean-20261224-signed.json` |
| 签核文件 SHA-256 | `f83528cf8e5e3d5379f10f1b5f1b2265f05179efdc5d502be037ff432886a12c` |
| 持久化报告哈希 | `da9476a94ce67d6334e513639babaae478eafc19e16977fac2ac823a6c32c09e` |
| 影子证明 ID | `chre_shadow_da9476a94ce67d6334e51363` |

## 样本与覆盖

| 学校 | 来源单元 | 上下文类别 |
| --- | ---: | --- |
| 安徽科技工程大学 | 31 | `NO_ARTICLE_NUMBER` |
| 宝鸡文理学院 | 36 | `ARTICLE_NUMBERED` |
| 江西师范大学 | 78 | `NO_ARTICLE_NUMBER` + `TABLE_OR_ATTACHMENT` |

候选批次形成 120 个完整条款上下文，覆盖 145/145 个来源单元：

- `mapping_available=true`、`valid=true`
- `uncovered_unit_ids=[]`
- `duplicate_assignment_unit_ids=[]`
- `fallback_context_ids=[]`
- `size_fallback_count=0`

## 指标

| 指标 | v4 基线 | v5 候选 |
| --- | ---: | ---: |
| 来源单元 | 145 | 145 |
| 完整条款上下文 | 145 | 120 |
| 预筛调用 | 5 | 6 |
| 主模型调用 | 24 | 15 |
| 耗时 | 70.70 秒 | 30.44 秒 |
| 实际费用（microUSD） | 114,545 | 81,925 |
| 失败单元 | 3 | 0 |

候选批次实际费用较基线降低 32,620 microUSD，但按预筛净节省公式计算的估算值为
`-19,894 microUSD`。

## 12 个关键差异

### 1. 全校语言提醒（3 项）

- 宝鸡文理学院第十七条：“考生入学后外语公共课及相关专业课程将全部采用英语教学”
  → `LANGUAGE / ALL_MAJORS_EXPLICIT`
- 安徽科技工程大学录取要求第六项：“本校非外语语言类专业大学外语教学原则上只提供
  英语教学（不含中外合作办学招生专业）”
  → `LANGUAGE / ALL_MAJORS_EXPLICIT`
- 江西师范大学录取规则第四项：“我校非外语类专业公共外语语种包含英语和日语……”
  → `LANGUAGE / POLICY_SCOPED`

这三项在基线中均因 advisory 范围证据校验失败，v5 中形成结构完整、证据可定位的语言
提醒，建议人工确认 `ACCEPTED`。

### 2. 覆盖变化（4 项）

- 宝鸡文理学院第十七条：基线 `UNSUPPORTED / RULE_UNIT_DUPLICATE`
  → 候选 `ADVISORY`
- 安徽科技工程大学录取要求第六项：基线 `UNSUPPORTED / RULE_MODEL_OUTPUT_MALFORMED`
  → 候选 `RULE`，并附全校公共外语提醒
- 江西师范大学录取规则第四项：基线 `UNSUPPORTED / RULE_MODEL_OUTPUT_MALFORMED`
  → 候选 `RULE`，并附政策性语言提醒
- 江西师范大学颜色识别限制条款：基线 2 个候选 → 候选 3 个候选

四项均为失败修复或覆盖增加，没有丢失既有的硬规则或提醒，建议人工确认 `ACCEPTED`。

### 3. 新增规则（3 项）

- 江西师范大学外语类专业英语语种要求，专业范围：
  英语、商务英语（跨国商务）、商务英语（国际会计）、商务英语（国际金融）
- 江西师范大学“不能准确在显示器上识别颜色”限制计算机科学与技术专业
- 安徽科技工程大学英语、翻译专业仅招收英语语种考生

三项均来自基线失败单元，在候选批次中被成功抽取；证据均落在对应来源单元原文内，
建议人工确认 `ACCEPTED`。

### 4. 规则变化（2 项）

- 江西师范大学色盲规则仅规则 key 从 `color_blind_forbidden_majors` 变为
  `jxnu_color_blind_forbidden_majors`，条件表达式、专业范围和要求值一致
- 江西师范大学颜色识别限制规则 key、条件和专业范围一致，候选少了两条重复/重叠的
  专业范围证据

建议人工确认 `ACCEPTED`。其中该颜色识别限制规则的专业名称存在既有的拆分质量问题
（如“管理科学与工程类(工程管理”等），该问题在 v4 与 v5 中相同，不是上下文 v5 回归，
应作为独立抽取质量问题另行处理。

## 签核结果

Francis 已确认 12 项关键差异全部按 `ACCEPTED` 处理。已生成 `review_status=PASS` 的
签核报告，并将不可变影子证明
`chre_shadow_da9476a94ce67d6334e51363` 写入验收数据库。回读结果：

- `review_status=PASS`
- `real_batch=true`
- `model_mode=REAL_MODEL`
- `critical_diff_dispositions` 数量为 12

本轮新增了三校导入批次和 v4/v5 影子批次，但没有执行数据库迁移，也未修改 ACTIVE
policy、历史批次或已签核证明。`source-unit-v5` 仍处于待完成真实评测、回退演练与
上下文预筛质量证明的阶段，尚未启用。
