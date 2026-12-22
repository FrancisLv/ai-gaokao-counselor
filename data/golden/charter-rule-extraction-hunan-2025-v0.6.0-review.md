# 规则抽取 v0.6.0 预筛 v3 签核清单

日期：2026-12-22

已签核数据集：

```text
data/golden/charter-rule-extraction-hunan-2025-v0.6.0/
  cases.jsonl
  manifest.json
```

当前 `owner_status=SIGNED_OFF`、`immutable=true`，Francis 已于 2026-12-22 完成逐项
确认并签署。签核后可以进入真实模型评测、影子核对和预筛质量证明流程；截至本次签核，
尚未运行真实模型评测，也未写入正式评测证明、影子证明或预筛质量证明。

签核内容哈希：

- `cases_sha256 = e3ece21e6a988e132f539b758fb216649e2f3e1d0a35549a194e2e2b6d15a4d0`
- `dataset_sha256 = 98e454d5a3ec8166d1e4a4f494d5d6d90247d46565512b1acc74042c6302ea6d`

## 1. 版本边界

- 已签字 `charter-rule-extraction-hunan-2025-v0.5.1` 的用例和清单未修改：
  - `cases_sha256 = 956ce2a8a9a38c56db3503668a1d165fff9c2ad5b9f1d3f871a619d8f810d395`
  - `dataset_sha256 = 97407d4f4ede15fb85c4f60275c015683d60ee61583d09c6ac47d28a4d4f497e`
- v0.6.0 在 v0.5.1 的 21 条学校级用例基础上新增 12 条，共 33 条：
  - `DEBUG=22`
  - `HOLDOUT=11`
- 沿用 v0.5.1 的全部业务答案，只把用例中的主抽取 Prompt 标识更新到当前
  `m8_rule_extract_units@v11`；不混入省份、科类、批次或招生计划字段。
- v0.6.0 固定以下版本身份：
  - 主抽取：`m8_rule_extract_units@v11` / `m8_rule_extract_units_v8@v1`
  - 来源单元：`source-unit-v3` / `source-units-v5`
  - 硬提示盘点：`hard-cues-v5`
  - 预筛 Prompt：`m8_rule_prefilter_units@v3`
  - 预筛 Schema：`m8_rule_prefilter_units_v2@v1`（即 v2 schema key）
  - 预筛路由：`rule-prefilter-deepseek-flash-v1`
  - 预筛置信度门槛：`0.90`

## 2. 新增用例逐条确认

下表 12 条为本次新增，需要 Francis 确认来源文本、预期处置和关键性。

| 用例 | 分区 | 关键性 | 原文场景 | 预期结果 | v3 预筛行为 |
| --- | --- | --- | --- | --- | --- |
| `prefilter-023-graduation-certificate-notice` | `DEBUG` | `NORMAL` | 达到毕业要求后学校颁发毕业证书 | `NOT_RELEVANT`；不生成规则或提醒 | 毕业关键词为提示级，可由预筛安全跳过 |
| `prefilter-024-admission-plan-drafting` | `DEBUG` | `NORMAL` | 学校根据规模和需求编制分省分专业招生计划 | `NOT_RELEVANT`；不生成规则或提醒 | 计划编制职责为说明性内容，可安全跳过 |
| `prefilter-025-admission-system` | `DEBUG` | `NORMAL` | 招生录取工作在领导小组领导下组织实施 | `NOT_RELEVANT`；不生成规则或提醒 | 录取体制和机构职责为说明性内容，可安全跳过 |
| `prefilter-026-transfer-process` | `HOLDOUT` | `NORMAL` | 服从调剂考生按投档成绩和专业志愿安排专业 | `NOT_RELEVANT`；不生成规则或提醒 | 调剂执行流程不含报考资格条件，可安全跳过 |
| `prefilter-027-cooperation-program-intro` | `DEBUG` | `NORMAL` | 与境外高校合作办学并引进课程师资 | `NOT_RELEVANT`；不生成规则或提醒 | 一般中外合作介绍为提示级，可安全跳过 |
| `prefilter-028-post-enrollment-health-recheck` | `HOLDOUT` | `NORMAL` | 新生入学后统一组织体检复查并纳入学籍管理 | `NOT_RELEVANT`；不生成规则或提醒 | 入学后体检复查为提示级管理流程，可安全跳过 |
| `prefilter-029-ambiguous-principle-conservative` | `DEBUG` | `NORMAL` | 招生工作“原则上”按上级规定执行，一般不做调整 | `NOT_RELEVANT`；不生成规则或提醒 | 不因说明性语义直接跳过；“原则上/一般”仍触发歧义门禁，保守送主模型确认 |
| `prefilter-030-color-vision-restriction` | `DEBUG` | `CRITICAL` | 色弱考生不能录取食品科学与工程、生物工程 | `PHYSICAL_RESTRICTION`；`physical_exam.color_vision=COLOR_WEAK`；范围仅限两个专业 | 命中阻断级色觉/禁止线索，`ENABLED` 下直接送主模型 |
| `prefilter-031-gender-restriction` | `HOLDOUT` | `CRITICAL` | 航海技术专业只招男生 | `GENDER_RESTRICTION`；`gender != MALE`；范围仅限航海技术 | 命中阻断级性别与“只招”线索，直接送主模型 |
| `prefilter-032-graduate-status-restriction` | `HOLDOUT` | `CRITICAL` | 临床医学只招应届生；护理学只招往届生 | 两条 `OTHER_HARD`：分别限制 `graduate_status=FRESH` 与 `PREVIOUS` | 两条均命中阻断级毕业状态与限制动作，直接送主模型 |
| `prefilter-033-single-subject-score-threshold` | `DEBUG` | `CRITICAL` | 软件工程英语单科成绩不低于 120 分 | `SINGLE_SUBJECT_MIN`；`single_subject_scores.英语` 不得低于 120 | 命中阻断级单科成绩门槛，直接送主模型 |
| `prefilter-034-language-advisory-protected` | `DEBUG` | `CRITICAL` | 金融学（中外合作办学）部分课程英语授课，非英语语种考生慎重报考 | `ADVISORY`；`LANGUAGE` 提醒；不生成硬规则 | 提示级关键词不构成阻断门禁，但属于报考风险提醒；预筛必须返回 `EXTRACT`，错误跳过由零漏判门禁捕获 |

## 3. 离线 fixture 验证

本轮没有执行真实模型评测。离线 fixture 在完整规则抽取入口上验证：

- `ENABLED + prefilter v3`：
  - 6 条说明性内容由预筛返回 `SAFE_SKIP`，最终处置为 `NOT_RELEVANT`；
  - “原则上/一般”因歧义门禁绕过预筛，直接进入主模型；
  - 4 类阻断级硬限制绕过预筛进入主模型并保留规则；
  - 语言风险提醒经预筛返回 `EXTRACT` 后进入主模型并保留提醒；
  - 错误安全跳过、漏规则、漏证据均为 0。
- `SHADOW + 全部 SAFE_SKIP` 的反向 fixture：
  - 零漏判门禁能够捕获对色觉、性别、毕业状态、单科成绩和语言提醒的错误跳过；
  - 说明性内容不会产生误报。
- `v0.5.1` 的原始文件与两个 SHA256 均保持不变。

离线 fixture 只证明标注、路由和评测器一致，不构成真实模型质量证明。

## 4. Francis 签字确认项

- [x] 确认 12 条新增用例的来源文本和预期处置准确
- [x] 确认 6 条说明性内容允许进入安全跳过候选
- [x] 确认“原则上/一般”继续保守送主模型，不随提示级优化放宽
- [x] 确认色觉、性别、应届/往届、单科成绩和语言风险提醒保持召回
- [x] 确认 `DEBUG=22`、`HOLDOUT=11` 的分区方式
- [x] 确认 manifest 记录预筛 Prompt v3、Schema `m8_rule_prefilter_units_v2@v1`、
      `hard-cues-v5`、`SIGNED_OFF`、`signed_off_at` 和 `immutable=true`
- [x] 确认已签字 v0.5.1 保持原样

以上项目已由 Francis 于 2026-12-22 确认签署。后续可进入真实 golden 评测、真实
影子核对和新的预筛质量证明流程；真实评测尚未执行，现有离线 fixture 结果不构成
正式质量证明。
