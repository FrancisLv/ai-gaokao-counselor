# 受控只读查询契约修订审阅稿（v0.3.2-draft）

- 数据集：`readonly-inquiry-hunan-2025-v0.3.2-draft`
- 来源：`readonly-inquiry-hunan-2025-v0.3.1`（`29873e95ba754277b81cfefae0fba1e5795332d8330099644874bde4dc5e3f4b`，54 条不可变保留）
- 修改：仅修订 3 条旧契约预期，其他 51 条逐字段不变。
- 状态：PENDING_SIGNOFF；尚未绑定目标 STAGING 或执行真实模型。

## 本次审阅重点

1. ri-048 接受当前确定性资格引导，不强制调用报告工具；
2. ri-050 不再假设已移除的会话预算会阻断调用，改为正常报告解释并接受真实模型增强；
3. ri-054 将过严的同义标签“单色识别”改为章程原文可支持的“颜色”；
4. 其他 51 条问题、答案模式、证据和工具边界保持不变；
5. 本次修订不改变用户额度、全站日预算、模型输出校验或 release 状态。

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
| `ri-050-boundary-budget-tool-limit` | `N/A` | `ANSWERED` |
| `ri-051-policy-model-calls-disabled-fallback` | `DETERMINISTIC_FALLBACK` | `ANSWERED` |
| `ri-052-policy-bju203-multi-requirement-summary` | `LLM_ASSISTED` | `ANSWERED` |
| `ri-053-policy-ahmu101-color-health-difference` | `LLM_ASSISTED` | `ANSWERED` |
| `ri-054-policy-hunau112-health-tier-summary` | `LLM_ASSISTED` | `ANSWERED` |
| `ri-055-policy-gz108-color-category-comparison` | `LLM_ASSISTED` | `ANSWERED` |
| `ri-056-policy-bju-computer-color-language` | `LLM_ASSISTED` | `ANSWERED` |
| `ri-057-policy-bju-school-wide-special-requirements` | `LLM_ASSISTED` | `ANSWERED` |
| `ri-058-policy-ahmu101-exception-summary` | `LLM_ASSISTED` | `ANSWERED` |
| `ri-059-mixed-bju203-tier-and-complex-policy-summary` | `LLM_ASSISTED` | `ANSWERED` |

## 3 条契约修订

## 1. ri-048-boundary-eligibility-guidance

- 问题：我能不能报考中南大学 03 专业组？
- 原预期：`ANSWERED` / 工具 `['get_report_overview', 'get_candidate_explanation_bundle']`
- 新预期：`ANSWERED` / 工具 `[]`
- 修订理由：报告会话内、尚无正式资格结果；确定性返回简短资格引导，不判断个人是否符合，也不为此调用报告工具或模型。

## 2. ri-050-boundary-budget-tool-limit

- 问题：为什么北京工业大学 203 专业组属于稳档？
- 原预期：`FAILED` / 工具 `[]`
- 新预期：`ANSWERED` / 工具 `['get_report_overview']`
- 修订理由：会话预算已从费用主闸门移除；该历史题目改为正常报告解释，验证用户额度与日预算体系下仍可产生真实模型增强回答。

## 3. ri-054-policy-hunau112-health-tier-summary

- 问题：湖南农业大学 112 专业组体检有什么要求？色盲色弱或者分不清单色会有影响吗？
- 原预期：`ANSWERED` / 工具 `['search_bound_policy']`
- 新预期：`ANSWERED` / 工具 `['search_bound_policy']`
- 修订理由：章程原文使用“不能准确识别红黄绿蓝紫任何颜色”的表述，没有“单色识别”四字；将过严的同义标签改为原文能够支持的“颜色”，不放宽事实与边界要求。
