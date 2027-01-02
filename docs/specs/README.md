# 可执行规格索引

| 项 | 内容 |
| --- | --- |
| 状态 | M1 runtime 契约已确认，M5b 发布门禁已按契约接线 |
| 目标态来源 | [PRD v1.3](../prd.md) |
| 术语来源 | [GLOSSARY.md](../../GLOSSARY.md) |
| 决策来源 | [docs/adr/](../adr/) |

本目录把 PRD 的产品要求落成可实现、可测试的 runtime 契约。规格中的 `MUST / MUST NOT` 是接口不变量；示例、proto 草案和持久化建议都必须服从这些不变量。

## 已建立

| 规格 | 覆盖 | 状态 |
| --- | --- | --- |
| [Profile Contract](./profile-contract.md) | 画像字段、字段状态、版本、确认、算法映射 | 已确认 |
| [Macro Region Resolution Contract](./macro-region-resolution.md) | 大区表达、省份快捷组、澄清回答与未解决状态 | 已确认 |
| [Run Lifecycle Contract](./run-lifecycle.md) | run/interrupt/event、接口、状态机、幂等、恢复与发布 | 已确认 |
| [Durable Agent Execution Contract](./durable-agent-execution.md) | Agent 执行实例、官方 checkpoint、工具幂等、lease fencing 与中断恢复 | 已实施 |
| [Runtime Observability Contract](./runtime-observability.md) | 跨 Go/Python 的 OTel Trace、Metrics、Dashboard、隐私与恢复观测 | 已实施并完成本地故障演练 |
| [Retrieval Contract](./retrieval-contract.md) | 适用域、release、双路召回、RRF、降级与索引发布 | 已确认 |
| [Eligibility Rules Contract](./eligibility-rules-contract.md) | 结构化规则、覆盖声明、三态判定、发布与回滚 | 已确认 |
| [Charter Import Contract](./charter-import-contract.md) | 招生章程人工/批量导入、修订、处理状态、覆盖与在线资格链 | 已确认 |
| [Rule Review Workflow Contract](./rule-review-contract.md) | 审核计划、风险分层、自动审核、质量抽样与发布就绪度 | 已确认 |
| [Charter Rule Review V2 Contract](./charter-rule-review-v2.md) | 完整条款对照、误抽/漏抽异步重抽取、经验与 Skill 版本 | 实施中 |
| [Rule Template Projection Contract](./rule-template-projection.md) | 规则模板适用范围、确定性省份投影、依赖失效与省份激活 | 实施中 |
| [Evidence Contract](./evidence-contract.md) | 文档/结构化/派生证据、claim 验证与发布门禁 | 已确认 |
| [LLM Gateway Contract](./llm-gateway-contract.md) | 角色路由、预算预占结算、缓存、重试与调用账本 | 已确认 |
| [Runtime Resilience and Budget Guard Contract](./runtime-resilience-and-budget-guard.md) | 账号额度、全站费用上限、共享限流、并发闸门、退避熔断与紧急停止 | 已实施；自动验证、完整压测与人工验收通过 |
| [Evaluation and SLO Contract](./evaluation-slo-contract.md) | golden set、指标公式、基线、CI 与发布门禁 | 已确认 |
| [Charter Rule Extraction Evaluation](./charter-rule-extraction-evaluation.md) | 规则抽取 golden set、影子差异、指标与版本化切换 | 已实现切片 |
| [Charter Rule Extraction Efficiency](./charter-rule-extraction-efficiency.md) | 来源单元有界并发、失败隔离、批次检查点、恢复与独立预筛门禁 | 已实现，待按门禁启用 |
| [Charter Clause Context Extraction](./charter-clause-context-extraction.md) | 完整条款上下文、上下文级预筛、成员覆盖与子项隔离重抽 | 设计已确认 |
| [Major Category Discovery](./major-category-discovery.md) | 国家目录、学校年度类别范围、官方目录发现与省份类别计划绑定 | 设计已确认 |
| [Shared Official Policy Reference V1](./shared-official-policy-reference-v1.md) | 共享官方政策正文、完整条款索引、引用绑定与用户展示 | 设计已确认 |
| [Controlled Readonly Inquiry Agent Contract](./readonly-inquiry-agent.md) | 报告解释、独立政策问答、混合只读查询、服务端能力裁决与修订交接 | 已实现、启用并完成人工验收 |
| [Controlled Readonly Inquiry Evaluation Contract](./readonly-inquiry-evaluation.md) | 三阶段不可变评测集、真实模型基线、硬门禁与发布签核 | 已实现、启用并完成人工验收 |
| [Policy Answer Deterministic-First Contract](./policy-answer-deterministic-first.md) | 政策问答回答模式、确定性直答边界、模型按需增强与新评测门禁 | 已实现并签核绑定 v0.3.1；真实模型 r4 `hard_gate=FAIL`（35/54），待修复复验 |
| [Operation Error Feedback Contract](./operation-error-feedback.md) | 操作失败弹窗、字段校验提示与后台状态异常的边界 | 已确认 |
| [Security and Retention Contract](./security-retention-contract.md) | 身份授权、同意、敏感数据、删除与保留策略 | 已确认 |
| [Proto and Database Change Plan](./proto-db-change-plan.md) | 迁移顺序、proto 演进和 GitHub issue 依赖图 | 执行中 |

## 后续

1. 按迁移计划完成 proto/DB 变更。
2. 按 issue 阻塞关系实施 M2–M5。

## 冲突裁决

1. 目标行为与范围以 PRD 为准。
2. 领域术语以 `GLOSSARY.md` 为准。
3. 已接受决策的理由以 ADR 为准。
4. 本目录负责把上述来源转成可执行细节；如果发现冲突，必须修订 PRD、ADR 或本规格，不能默默选择其中一方。
