# 受控只读查询自然化措辞审阅稿（v0.3.1-draft）

- 数据集：`readonly-inquiry-hunan-2025-v0.3.1-draft`
- 来源：`readonly-inquiry-hunan-2025-v0.3.0`（`ab433dc1532667e39df5bd0b5554d0f84aef7bfba074e674427427b1da289133`，54 条不可变保留）
- 修改：仅自然化 8 条模型增强问题的用户提问措辞。
- 状态：PENDING_SIGNOFF；尚未执行真实模型基线。

## 本次审阅重点

1. 只修改 8 条用户可见 `question` 文本，原 46 条问题保持不变；
2. 54 条的 `answer_mode`、预期状态、证据引用、工具、回答模式和禁止扩围要求全部保持不变；
3. 8 条问题应更像真实用户会说的话，不出现“请分别概括”“请总结”“明确例外”等评测出题语言；
4. 8 条问题仍须能命中目标 STAGING 的真实政策条款，并保持`LLM_ASSISTED` 的复杂归纳/比较属性。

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

## 8 条措辞修改

## 47. ri-052-policy-bju203-multi-requirement-summary

- 原问题：北京工业大学 203 专业组的外语单科要求是什么？哪些专业有色觉限报要求？
- 新问题：北京工业大学 203 专业组外语单科要多少分？色盲的话哪些专业不能报？
- 保持不变：预期模式 `LLM_ASSISTED`、状态 `ANSWERED`、证据、工具、回答模式和禁止扩围要求。

## 48. ri-053-policy-ahmu101-color-health-difference

- 原问题：请归纳安徽医科大学 101 专业组对色盲色弱、听力受限和口吃等情况分别有哪些要求。
- 新问题：安徽医科大学 101 专业组对色盲色弱、听力不好和口吃这些情况分别有什么要求？
- 保持不变：预期模式 `LLM_ASSISTED`、状态 `ANSWERED`、证据、工具、回答模式和禁止扩围要求。

## 49. ri-054-policy-hunau112-health-tier-summary

- 原问题：请归纳湖南农业大学 112 专业组对色盲色弱、单色识别不全和一般健康状况分别有哪些提醒。
- 新问题：湖南农业大学 112 专业组体检有什么要求？色盲色弱或者分不清单色会有影响吗？
- 保持不变：预期模式 `LLM_ASSISTED`、状态 `ANSWERED`、证据、工具、回答模式和禁止扩围要求。

## 50. ri-055-policy-gz108-color-category-comparison

- 原问题：请分别概括广州大学 108 专业组中不招色盲、不招色盲色弱和不招单色识别不全者分别涉及哪些专业。
- 新问题：广州大学 108 专业组里，色盲、色盲色弱和分不清单色分别不能报哪些专业？
- 保持不变：预期模式 `LLM_ASSISTED`、状态 `ANSWERED`、证据、工具、回答模式和禁止扩围要求。

## 51. ri-056-policy-bju-computer-color-language

- 原问题：请说明北京工业大学计算机科学与技术专业对色盲和考生外语语种分别有什么要求。
- 新问题：北京工业大学计算机科学与技术专业色盲能报吗？外语语种有要求吗？
- 保持不变：预期模式 `LLM_ASSISTED`、状态 `ANSWERED`、证据、工具、回答模式和禁止扩围要求。

## 52. ri-057-policy-bju-school-wide-special-requirements

- 原问题：请归纳北京工业大学招生章程中体检标准、外语语种和北京-都柏林国际学院录取分别有哪些特殊要求。
- 新问题：北京工业大学招生章程里，体检、外语语种和北京-都柏林国际学院分别有啥特殊要求？
- 保持不变：预期模式 `LLM_ASSISTED`、状态 `ANSWERED`、证据、工具、回答模式和禁止扩围要求。

## 53. ri-058-policy-ahmu101-exception-summary

- 原问题：请总结安徽医科大学 101 专业组中哪些专业不接收色盲色弱考生，以及哪些专业属于明确例外。
- 新问题：安徽医科大学 101 专业组哪些专业不收色盲色弱？有没有例外？
- 保持不变：预期模式 `LLM_ASSISTED`、状态 `ANSWERED`、证据、工具、回答模式和禁止扩围要求。

## 54. ri-059-mixed-bju203-tier-and-complex-policy-summary

- 原问题：为什么北京工业大学 203 专业组属于稳档，并且请归纳招生章程中对外语单科和色觉限制分别有哪些要求？
- 新问题：北京工业大学 203 专业组为什么是稳档？顺便说说招生章程里外语单科和色觉限制分别有什么要求。
- 保持不变：预期模式 `LLM_ASSISTED`、状态 `ANSWERED`、证据、工具、回答模式和禁止扩围要求。
