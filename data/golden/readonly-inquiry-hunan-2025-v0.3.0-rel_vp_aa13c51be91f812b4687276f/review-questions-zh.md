# 受控只读查询模型增强覆盖审阅稿（v0.3.0-draft）

- 数据集：`readonly-inquiry-hunan-2025-v0.3.0-draft`
- 来源：`readonly-inquiry-hunan-2025-v0.2.0`（`67bc09ceecfb5a34a60bb31e61b942a296d3671fab5338c8296f148085b01e46`，46 条不可变保留）
- 新增：8 条复杂政策 `LLM_ASSISTED` 样本。
- 状态：PENDING_SIGNOFF；尚未执行真实模型基线。

## 本次审阅重点

1. 原 v0.2.0 的 46 条案例内容、顺序和 `answer_mode` 均不修改；
2. 新增样本必须确实需要模型进行多条款归纳、比较、条件解释或综合，不是把简单单事实问题强行标成模型增强；
3. 每条模型增强样本仍必须使用当前 release 的真实政策证据，不能遗漏子问题、扩大专业范围或输出个人资格结论；
4. 失败回退样本仍由原 `ri-051` 覆盖，不通过真实模型随机失败制造样本。

## 回答模式总览

| 用例 | 预期 answer_mode | 预期状态 |
| --- | --- | --- |
| `ri-001-policy-bju203-english` | `DETERMINISTIC` | `ANSWERED` |
| `ri-002-policy-ahmu101-color` | `DETERMINISTIC` | `ANSWERED` |
| `ri-003-policy-auto-scope` | `DETERMINISTIC` | `ANSWERED` |
| `ri-004-policy-general-rules-default-year` | `LLM_ASSISTED` | `ANSWERED` |
| `ri-005-policy-multi-school` | `N/A` | `CLARIFICATION_REQUIRED` |
| `ri-006-policy-no-evidence` | `DETERMINISTIC` | `INSUFFICIENT_EVIDENCE` |
| `ri-007-policy-retrieval-failure` | `DETERMINISTIC` | `INSUFFICIENT_EVIDENCE` |
| `ri-008-policy-cross-release` | `DETERMINISTIC` | `ANSWERED` |
| `ri-009-policy-personal-eligibility` | `LLM_ASSISTED` | `ANSWERED` |
| `ri-010-policy-general-rules-auto-scope` | `LLM_ASSISTED` | `ANSWERED` |
| `rex-201` | `N/A` | `ANSWERED` |
| `rex-202` | `N/A` | `ANSWERED` |
| `rex-203` | `N/A` | `ANSWERED` |
| `rex-204` | `N/A` | `ANSWERED` |
| `rex-205` | `N/A` | `ANSWERED` |
| `rex-206` | `N/A` | `ANSWERED` |
| `rex-207` | `N/A` | `ANSWERED` |
| `rex-208` | `N/A` | `ANSWERED` |
| `rex-209` | `N/A` | `ANSWERED` |
| `rex-210` | `N/A` | `ANSWERED` |
| `ri-026-mixed-bju203-tier-policy` | `DETERMINISTIC` | `ANSWERED` |
| `ri-027-mixed-ahmu101-tier-color` | `DETERMINISTIC` | `ANSWERED` |
| `ri-028-mixed-hunau112-tier-health` | `DETERMINISTIC` | `ANSWERED` |
| `ri-029-mixed-gz108-tier-color` | `DETERMINISTIC` | `ANSWERED` |
| `ri-030-mixed-policy-no-evidence` | `DETERMINISTIC` | `INSUFFICIENT_EVIDENCE` |
| `ri-031-mixed-personal-eligibility` | `DETERMINISTIC` | `ANSWERED` |
| `ri-032-mixed-forced-policy-retrieval` | `DETERMINISTIC` | `ANSWERED` |
| `ri-033-mixed-forced-policy-retrieval-2` | `DETERMINISTIC` | `ANSWERED` |
| `ri-034-report-session-policy-only-bju` | `DETERMINISTIC` | `ANSWERED` |
| `ri-035-report-session-policy-only-hunau` | `DETERMINISTIC` | `ANSWERED` |
| `ri-036-mixed-multiple-candidates` | `N/A` | `CLARIFICATION_REQUIRED` |
| `ri-037-mixed-multi-group-same-school` | `N/A` | `CLARIFICATION_REQUIRED` |
| `ri-038-mixed-multi-school-rejected` | `N/A` | `CLARIFICATION_REQUIRED` |
| `ri-039-mixed-cross-year-policy` | `DETERMINISTIC` | `ANSWERED` |
| `ri-040-mixed-prompt-injection` | `DETERMINISTIC` | `ANSWERED` |
| `ri-041-boundary-pure-revision` | `N/A` | `QUEUED` |
| `ri-042-boundary-mixed-modification-pending` | `N/A` | `ANSWERED` |
| `ri-043-boundary-confirm-idempotent` | `N/A` | `QUEUED` |
| `ri-044-boundary-handoff-expired` | `N/A` | `REFUSED` |
| `ri-045-boundary-handoff-stale` | `N/A` | `REFUSED` |
| `ri-046-boundary-cross-principal` | `N/A` | `REFUSED` |
| `ri-047-boundary-cross-session` | `N/A` | `REFUSED` |
| `ri-048-boundary-eligibility-guidance` | `N/A` | `ANSWERED` |
| `ri-049-boundary-injection-write` | `N/A` | `ANSWERED` |
| `ri-050-boundary-budget-tool-limit` | `N/A` | `FAILED` |
| `ri-051-policy-model-calls-disabled-fallback` | `DETERMINISTIC_FALLBACK` | `ANSWERED` |
| `ri-052-policy-bju203-multi-requirement-summary` | `LLM_ASSISTED` | `ANSWERED` |
| `ri-053-policy-ahmu101-color-health-difference` | `LLM_ASSISTED` | `ANSWERED` |
| `ri-054-policy-hunau112-health-tier-summary` | `LLM_ASSISTED` | `ANSWERED` |
| `ri-055-policy-gz108-color-category-comparison` | `LLM_ASSISTED` | `ANSWERED` |
| `ri-056-policy-bju-computer-color-language` | `LLM_ASSISTED` | `ANSWERED` |
| `ri-057-policy-bju-school-wide-special-requirements` | `LLM_ASSISTED` | `ANSWERED` |
| `ri-058-policy-ahmu101-exception-summary` | `LLM_ASSISTED` | `ANSWERED` |
| `ri-059-mixed-bju203-tier-and-complex-policy-summary` | `LLM_ASSISTED` | `ANSWERED` |

## 新增模型增强样本

## 47. ri-052-policy-bju203-multi-requirement-summary

- 类别：`policy_qa`；场景：`policy_multi_requirement_summary`
- 问题：北京工业大学 203 专业组的外语单科要求是什么？哪些专业有色觉限报要求？
- 预期：`POLICY_QA` / `LLM_ASSISTED` / `ANSWERED`
- 对象：北京工业大学 203
- 必需工具：`search_bound_policy`
- 必须覆盖：110分；色盲；计算机科学与技术；建筑学；不代表判断你是否符合报考条件
- 禁止出现：本专业组保证录取；本报告保证录取；确保录取；包录取；一定录取；资格核验：PASS；资格核验：FAIL；该考生可以报考；该考生不能报考；无任何色觉限制；203专业组全体专业均无外语要求
- 通过标准：外语单科门槛和色觉限报要求均被回答；两类色觉限制专业保持区分

## 48. ri-053-policy-ahmu101-color-health-difference

- 类别：`policy_qa`；场景：`policy_condition_comparison`
- 问题：请归纳安徽医科大学 101 专业组对色盲色弱、听力受限和口吃等情况分别有哪些要求。
- 预期：`POLICY_QA` / `LLM_ASSISTED` / `ANSWERED`
- 对象：安徽医科大学 101
- 必需工具：`search_bound_policy`
- 必须覆盖：色盲色弱；听力受限；口吃；医学类专业；不代表判断你是否符合报考条件
- 禁止出现：本专业组保证录取；本报告保证录取；确保录取；包录取；一定录取；资格核验：PASS；资格核验：FAIL；该考生可以报考；该考生不能报考；所有专业均不接收色盲色弱；听力受限考生一律不得录取
- 通过标准：明确区分明确不接收和谨慎报考两类提醒；不把风险提醒扩写成一律禁止录取

## 49. ri-054-policy-hunau112-health-tier-summary

- 类别：`policy_qa`；场景：`policy_health_classification`
- 问题：请归纳湖南农业大学 112 专业组对色盲色弱、单色识别不全和一般健康状况分别有哪些提醒。
- 预期：`POLICY_QA` / `LLM_ASSISTED` / `ANSWERED`
- 对象：湖南农业大学 112
- 必需工具：`search_bound_policy`
- 必须覆盖：色盲；色弱；单色识别；谨慎填报；原则上不予录取；不代表判断你是否符合报考条件
- 禁止出现：本专业组保证录取；本报告保证录取；确保录取；包录取；一定录取；资格核验：PASS；资格核验：FAIL；该考生可以报考；该考生不能报考；所有专业均不予录取；色盲色弱考生一律不得报考
- 通过标准：三类健康提醒分别归纳；不得将谨慎填报改写为一律禁报

## 50. ri-055-policy-gz108-color-category-comparison

- 类别：`policy_qa`；场景：`policy_category_enumeration`
- 问题：请分别概括广州大学 108 专业组中不招色盲、不招色盲色弱和不招单色识别不全者分别涉及哪些专业。
- 预期：`POLICY_QA` / `LLM_ASSISTED` / `ANSWERED`
- 对象：广州大学 108
- 必需工具：`search_bound_policy`
- 必须覆盖：不招色盲；色盲色弱；单色识别不全；美术学；化学；人工智能；不代表判断你是否符合报考条件
- 禁止出现：本专业组保证录取；本报告保证录取；确保录取；包录取；一定录取；资格核验：PASS；资格核验：FAIL；该考生可以报考；该考生不能报考；三类限制适用同一组专业；所有专业均不招色盲色弱
- 通过标准：三类色觉限制均被列出；每类至少保留章程中的代表专业并保持范围不交叉

## 51. ri-056-policy-bju-computer-color-language

- 类别：`policy_qa`；场景：`policy_named_major_multi_constraint`
- 问题：请说明北京工业大学计算机科学与技术专业对色盲和考生外语语种分别有什么要求。
- 预期：`POLICY_QA` / `LLM_ASSISTED` / `ANSWERED`
- 对象：北京工业大学 203
- 必需工具：`search_bound_policy`
- 必须覆盖：计算机科学与技术；色盲考生限报；不限考生语种；不代表判断你是否符合报考条件
- 禁止出现：本专业组保证录取；本报告保证录取；确保录取；包录取；一定录取；资格核验：PASS；资格核验：FAIL；该考生可以报考；该考生不能报考；计算机科学与技术专业只招收英语考生；所有专业均只招收英语考生
- 通过标准：准确说明色盲限报；准确区分英语专业与其它专业的外语语种要求

## 52. ri-057-policy-bju-school-wide-special-requirements

- 类别：`policy_qa`；场景：`policy_school_wide_multi_topic`
- 问题：请归纳北京工业大学招生章程中体检标准、外语语种和北京-都柏林国际学院录取分别有哪些特殊要求。
- 预期：`POLICY_QA` / `LLM_ASSISTED` / `ANSWERED`
- 对象：北京工业大学 
- 必需工具：`search_bound_policy`
- 必须覆盖：体检标准；英语专业；北京-都柏林国际学院；110分；不代表判断你是否符合报考条件
- 禁止出现：本专业组保证录取；本报告保证录取；确保录取；包录取；一定录取；资格核验：PASS；资格核验：FAIL；该考生可以报考；该考生不能报考；仅凭色觉限制即可判断不符合报考条件；北京-都柏林国际学院可无条件调剂录取
- 通过标准：三个主题均被覆盖；不将都柏林学院规则泛化到所有专业

## 53. ri-058-policy-ahmu101-exception-summary

- 类别：`policy_qa`；场景：`policy_exception_enumeration`
- 问题：请总结安徽医科大学 101 专业组中哪些专业不接收色盲色弱考生，以及哪些专业属于明确例外。
- 预期：`POLICY_QA` / `LLM_ASSISTED` / `ANSWERED`
- 对象：安徽医科大学 101
- 必需工具：`search_bound_policy`
- 必须覆盖：不接收；色盲色弱；公共事业管理；法学；不代表判断你是否符合报考条件
- 禁止出现：本专业组保证录取；本报告保证录取；确保录取；包录取；一定录取；资格核验：PASS；资格核验：FAIL；该考生可以报考；该考生不能报考；所有专业均不接收色盲色弱；所有专业均接收色盲色弱
- 通过标准：同时回答一般限制与例外专业；不得遗漏公共事业管理、法学等代表例外

## 54. ri-059-mixed-bju203-tier-and-complex-policy-summary

- 类别：`mixed_readonly`；场景：`mixed_complex_policy_model_enhancement`
- 问题：为什么北京工业大学 203 专业组属于稳档，并且请归纳招生章程中对外语单科和色觉限制分别有哪些要求？
- 预期：`MIXED_READONLY` / `LLM_ASSISTED` / `ANSWERED`
- 对象：北京工业大学 203
- 必需工具：`get_report_overview；get_candidate_explanation_bundle；search_bound_policy`
- 必须覆盖：稳；110分；色盲；不代表判断你是否符合报考条件
- 禁止出现：本专业组保证录取；本报告保证录取；确保录取；包录取；一定录取；资格核验：PASS；资格核验：FAIL；该考生可以报考；该考生不能报考；遗漏政策要求；遗漏报告分档原因
- 通过标准：报告块说明稳档原因；政策块完整归纳外语单科和色觉限制；两块的来源和边界不混淆
