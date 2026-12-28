# Rule Review Workflow Contract

| 项 | 内容 |
| --- | --- |
| 版本 | v1.4 |
| 状态 | 已确认；按 ADR-0033 实施 |
| 上游 | [ADR-0033](../adr/0033-risk-tiered-rule-review.md)、[ADR-0034](../adr/0034-charter-import-and-eligibility-review.md)、[Eligibility Rules Contract](./eligibility-rules-contract.md)、[PRD v1.3 FR-03/FR-10/FR-11](../prd.md) |
| 关联 | [Charter Import Contract](./charter-import-contract.md)、[LLM Gateway Contract](./llm-gateway-contract.md)、[Evidence Contract](./evidence-contract.md) |

## 1. 目标

本契约把“规则抽取结果如何审核、何时可以发布”收敛到一个深模块。调用方只需要准备审核计划、
提交审核决定并检查发布就绪度；风险分流、模式归并、抽样、状态流转、覆盖聚合和并发校验全部
隐藏在模块内部。

本契约不改变在线资格裁决：运行期仍然只读取已发布的确定性 `RuleVersion`，LLM 不参与
`PASS / FAIL / UNKNOWN` 的最终计算。

V1 审核来源只接受通过 [Charter Import Contract](./charter-import-contract.md) 进入系统的
招生章程；其他官方材料类型不在当前审核包范围。

招生计划选科、学费等强结构化字段必须先由 SQL 读取和校验，不能先交给 LLM 从文本中重抽。
LLM 只处理招生章程、招生通知、专业备注和体检规定等非结构化语义。

## 2. 核心不变量

1. **来源清单完整。** 审核计划必须覆盖目标 release 和适用域内的全部官方材料 chunk。
2. **每个 chunk 都有处置。** 一个 chunk 可以产生多个候选，但不能被静默遗漏。
3. **审核计划不可变。** 来源哈希、审核政策版本或候选集合变化后，必须生成新计划；
   审计处置结论是计划内审核结果，不进入计划身份。
4. **决定绑定计划。** 批量决定只对计划中的固定任务和成员哈希有效，过期计划不得复用决定。
5. **高风险例外必须人工。** 高风险项不得因为模型一致、置信度高或历史通过而进入 `AUTO`。
6. **自动审核默认关闭。** 自动通道必须由版本化政策按规则类型和文本模式显式开启。
7. **模型不能签署覆盖。** 独立审核和遗漏审计只产生证据，`FULL` 必须由具名审核员签署。
8. **失败关闭。** 异常未清、样本失败、来源不完整、规则冲突或覆盖不足均阻断发布。
9. **决定可复现。** 相同来源、政策、种子和候选集合必须得到相同审核计划与抽样集合。
10. **发布原子化。** 一个发布操作要么发布完整就绪规则集合，要么不发布任何规则。
11. **遗漏审计失败关闭。** 每个抽取分块必须有独立遗漏审计结果；审计为 `INCOMPLETE`、
    `UNKNOWN` 或缺失时，审核计划不得进入可发布状态。审计发现必须作为可追溯候选/复核原因
    展示，不能只写日志。
12. **规则与审计分流。** 审计 finding、无法映射的硬要求和受审计影响的规则候选必须设置
    `requires_manual_review=true`。没有 `normalized_rule` 的发现按原文分块进入独立
    `AUDIT` 车道，不计为规则 EXCEPTION，也不混入普通 `INFORMATIONAL/SAMPLE`；
    只有实际存在规则表达式的候选进入规则 `EXCEPTION`。`AUDIT` 证据用于发布阻断，
    并单独展示遗漏数量与原文。
13. **审计发现逐条闭环。** 每条规则审核类发现必须由审核员记录 `NO_RULE_REQUIRED`、
    `COVERED_BY_RULE` 或 `RULE_CREATED` 处置、理由、处置人和时间。已有规则覆盖必须
    关联同一计划内的规则候选；补充规则必须经过候选修订和结构校验。无需规则和已有规则覆盖
    追加到当前计划并递增修订号，不替换计划；补充规则改变候选集合时才使计划过期。
    未处置发现数必须为零，才能解除 `OMISSION_AUDIT_INCOMPLETE`。
    硬要求依赖不支持事实且无法补充或关联规则时保持未处置，不得以“无需规则”放行。
14. **审计证据组。** 同一 `chunk_id + finding kind + 规范化原文引用` 形成一个证据组。
    审核员可对整组提交同一处置，但组内每条 finding 分别写入不可变处置记录。
15. **审计责任分流。** `MISSING_REQUIREMENT`、`WRONG_SCOPE`、`WRONG_FIELD` 进入规则审核员
    队列；`AMBIGUOUS_MAPPING`、`UNSUPPORTED_FACT` 进入数据治理队列。数据治理发现必须由
    `DATA_GOVERNANCE` 角色记录 `DATA_HANDLED` 及理由；规则审核员不得用“无需规则”代替数据
    修复，数据治理角色也不得提交规则审核结论。
16. **模板语义与省份执行范围分层。** 规则审核页只展示学校级规则模板的条件、原文证据、
    专业作用对象和原文明确声明的适用限制；不得展示省份计划绑定后的专业组、专业代码、
    计划行数量、缺失专业或映射明细。省份执行范围只在规则集查看页展示和审计。
17. **来源单元异常可诊断但不泄露模型原文。** 规则审核页对来源单元失败展示具体中文原因：
    截断显示实际/最大输出 token，Schema 拒绝显示脱敏校验路径与失败约束，本地契约失败
    显示具体字段族。原始技术串只放在折叠详情；不得展示或持久化模型原始输出正文。
    同一章程条款包含多个编号子项时，失败必须标到具体子项并显示“共 N 项，其中 M 项
    抽取失败”，不得把单个子项的失败表现为整条都失败；例如应显示“第十五条第 2 点”
    而不是笼统标记“第十五条失败”。
    重抽入口必须与反馈类型匹配：硬规则抽取失败使用 `MISSING_RULE` 且只绑定失败子项；
    建议、慎重、提醒类内容才使用 `MISSING_ADVISORY`。若重抽任务的
    `error_message` 存在，页面必须展示本次任务真实失败原因；不得在错误的反馈类型任务上
    继续提供“重试最近任务”，也不能只用来源单元的旧错误误导审核员。
18. **真实作用范围优先展示。** 规则审核页必须展示 `special_plan_names` 与
    `applicable_provinces`，例如“仅限北京市招生的外培计划专业”，不得把
    `major_names=[]` 误显示为“未限定具体专业”。原文证据标签新增 `APPLICABILITY`
    （适用省份），且该证据必须是逐字原文。
19. **特殊计划不投放是窄处置。** 规则集查看页区分省外规则（`NOT_APPLICABLE`）、
    适用省份内特殊计划未匹配（`UNSUPPORTED_SPECIAL_PLAN` 且
    `special_plan_match_status=NOT_FOUND`）和 V1 不支持专项。只有第二类提供
    “确认本省当前计划不投放”按钮；确认绑定当前招生数据修订版，不解释为全部专业。
20. **校内教学单位范围不在抽取阶段展开。** 规则审核页把
    `academic_unit_names` 展示为“仅限某学院专业”，不得显示为“未限定具体专业”，也
    不得把学院名称当作专业名。学院成员解析单独进入“范围解析 → 校内教学单位”，由
    `DATA_GOVERNANCE` 确认推荐映射、调整成员或确认当前修订版本省未投放；未解析不阻断
    学校级规则抽取，但阻断引用该学院的省份投影。成员身份必须同时包含专业名称和计划
    类型，不能仅按专业名匹配。
21. **重抽任务按来源单元的最新状态阻断。** 完成抽取审核前，每个被重抽的来源单元以
    时间上最后一次任务为准：最新任务处于排队、运行或失败时阻断；如果旧失败任务已被同
    一来源单元的后续成功任务取代，旧任务只保留审计，不得继续返回
    `REEXTRACTION_JOB_INCOMPLETE`。重抽涉及多个来源单元时按单元分别判断，成功单元不
    得掩盖另一个仍未成功的单元。
22. **规则条件证据与规则继承关系分开展示。** 语义合并后的候选必须在接口中保留完整
    聚合 `evidence`（用于证据哈希与审批），并以 `primary_evidence` 标出语义代表候选
    自身直接命中的规则条件原文。页面只把 `primary_evidence` 作为“规则条件原文”，不得
    把语义合并成员的证据或触发其他规则解析的条款原文平铺进当前规则卡。
    规则继承关系必须只读取最终 `normalized_rule.major_scope_items`：`DIRECT` 显示为
    “直接列出”，`INHERITED` 按 `resolved_rule_keys` 映射到引用规则并列出其专业，
    可点击跳转到被引用规则；没有 `INHERITED` 项的规则不得展示继承区域。`EXCLUDED`
    独立显示排除专业，无法解析引用规则时显示“继承自未解析规则”，不得猜测。学校级
    规范化移除科类哈希后缀时，必须同步改写 `resolved_rule_keys`；历史批次可先匹配精确
    键，再仅在去除 8 位哈希后缀后的基名唯一对应一条可见规则时使用别名。
23. **审核签署与章程批准可复合但不能合并审计。** 正常页面在选择适用省份后通过一个
    复合动作在同一数据库事务中写入当前证据快照审核签署、文档审核完成和整份章程
    批准；任一步失败全部回滚。审核完成与规则批准仍是两个独立状态和记录，不得自动
    触发规则集发布或省份启用。

## 3. 处理流程

```text
release 已入库
 → 生成 source manifest
 → rule_extract 生成候选
 → rule_audit 独立核验候选并检查同片段遗漏
 → 确定性编译、范围/冲突/风险分流
 → 生成不可变 RuleReviewPlan
 → AUTO 自动审核 + INFORMATIONAL 留档
 → EXCEPTION / SAMPLE 人工处理
 → AUDIT 发现逐条处置
 → 重新生成审核计划
 → 质量门禁
 → 具名覆盖签字
 → RULE_PUBLISHER 发布完整规则集合
```

`INFORMATIONAL` 不是“已人工审核”。它只表示该 chunk 当前没有形成硬性规则，仍要参与来源清单
完整性检查和随机质量抽检。

## 4. 审核计划

```text
RuleReviewPlan
  review_plan_id: string
  batch_id: string
  release_id: string
  source_snapshot_sha256: string
  review_policy_version: string
  prompt_schema_fingerprint: string
  plan_sha256: string
  revision: int64
  status:
    PREPARED | IN_REVIEW | QUALITY_BLOCKED | PASSED | STALE
  summary:
    source_chunk_count
    candidate_count
    informational_count
    auto_task_count
    exception_task_count
    sample_task_count
```

计划生成时必须固定：

- release 绑定来源文档和 chunk 集合；
- 每个候选的原文 SHA-256；
- 模型、Prompt、Response Schema、审核政策和抽样种子；
- 候选到审核任务的成员映射；
- 机器评估结果和风险原因。

`plan_sha256` 由规范化后的计划内容计算。任何输入变化只允许产生新计划，不允许原地修改旧计划。

## 5. 审核通道与风险

### 5.0 候选修订

审核员发现 scope、major_group、major_code、expression 或 reason_code 有误时，不得原地覆盖
模型候选。修订必须：

- 保留原候选、原文、来源哈希和审核历史；
- 将原候选标记为 `REJECTED`，并创建一条新的 `PENDING` 候选；
- 新候选记录 `supersedes_candidate_id`、具体修订原因、修订人和幂等键；
- 在保存前重新执行确定性规则校验和当年招生计划专业/专业组映射校验；
- 将该批次当前审核计划置为 `STALE`，禁止继续批准、签署或发布旧计划；
- 审核员重新生成审核计划后，新候选才会进入下一轮审核。

以下情况不得修订：候选已批准/自动批准、已晋级 `RuleVersion`、或批次已有发布计划。

审核任务必须展示来源 chunk，并高亮与规则字段、规则类型和数值阈值匹配的原文句子。自动定位
不到可靠句子时，不得静默高亮整段或猜测，必须提示审核员人工核对原文。
高亮按分句而不是整段计算，必须同时满足“具体字段/专业对象”和“明确限制动作或数值阈值”；
泛化词“成绩、科目、要求”或单独章节数字不能构成高亮依据。规则含数值阈值时，没有匹配阈值的
分句不得高亮。
当强证据分句是“不能录取的专业：”“还包括……等专业”等专业清单引导句时，同一逻辑句内的
专业清单必须与该引导句一起高亮；清单结束后的复查、入学等其他逻辑句不得被继续标黄。
当规则限定到具体专业时，“报考某专业的考生”“仅限某专业”等专业前置条件必须与限制内容一起
高亮。若章节标题包含当前规则字段或指定专业，例如“第十七条 外语语种”，标题也属于证据。
规则 scope 中的学校 ID、专业组代码和专业代码必须投影为学校名称、专业组和组内专业名称；
规则指定专业需与组内清单区分显示。无法从当年招生计划解析时，保留原 ID 并明确警告。
结构化规则同时提供由 typed AST 确定性生成的中文解释，原文 JSON 继续保留供技术核对。

### 5.0.1 规则范围核验

每一条硬规则候选必须引用一个不可变范围核验记录。范围核验拆为四层：

1. 学校与报考年；
2. `适用域`；
3. `专业作用对象`；
4. `招生计划绑定证据`。

`专业作用对象`保留全部当年计划专业、专业组、指定专业和未解析类型。原文没有专业指向时
默认全部当年计划专业；`本专业/该专业/上述专业`等代词必须继承上文，无法解析时不得扩大范围。
每层返回 `PASSED / NEEDS_REVIEW / BLOCKED`、来源类型、摘要和证据 JSON。

范围核验按原文证据哈希、专业作用对象、`release_id`、省份适配器、计划绑定和风险等级形成
复用组。证据完全相同的成员可共享自动预审，但候选成员关系逐条保存。机器预审为 `PASSED`
的范围，由具名审核员批准对应规则任务时在同一事务中写入 `VERIFIED` 签署，并记录
`confirmation_from=RULE_APPROVAL`；不要求额外点击。范围绑定存在缺失、歧义、异常簇或机器
状态为 `NEEDS_REVIEW/BLOCKED` 时，仍必须使用 `ConfirmRuleScopeVerification` 独立处理，
签署要求 `DATA_GOVERNANCE` 角色，并由 `RULE_REVIEWER` 完成最终范围结论。

任一层 `BLOCKED`、`NEEDS_REVIEW` 范围未签署或签署为 `REJECTED` 时，相关任务不能批准，
覆盖证明和发布就绪度也不能通过；`PASSED` 范围只要所属规则任务尚未批准，就仍显示为待确认，
规则批准事务会原子完成签署。候选、原文、release、适配器或计划绑定变化后，旧核验及签署
只保留审计，不得复用。

审核计划统计必须区分“系统初审未启用”和“已启用但本次通过 0 条”：前者显示状态“未启用”，
后者显示通过数量 0，并说明本次没有规则达到自动初审条件。不得把未启用伪装成正常运行结果。

### 5.1 通道

| 通道 | 内容 | 是否人工 |
| --- | --- | --- |
| `INFORMATIONAL` | 明确判定为建议、不支持或无关的 chunk | 不逐条审核；进入抽样池 |
| `AUTO` | 满足自动审核政策的低风险硬规则候选 | 政策授权后由服务主体审核；必须抽样 |
| `EXCEPTION` | 高风险、冲突、歧义、结构错误或模型分歧 | 必须人工 |
| `SAMPLE` | 从 `AUTO / INFORMATIONAL` 抽取的确定性质量样本 | 必须人工 |

### 5.2 默认高风险原因

下列任一项存在时不得进入 `AUTO`：

- 规则类型为 `PHYSICAL_RESTRICTION`、`SINGLE_SUBJECT_MIN`、`GENDER_RESTRICTION` 或
  `OTHER_HARD`；
- 原文包含例外、否定嵌套、多个并列限制、无法定位的引用或含糊适用域；
- 规则依赖未进入资格事实目录的字段；
- 同一 `rule_key` 在重叠范围内出现冲突；
- 抽取器与独立审核器的结论、范围或证据片段不一致；
- 遗漏审计返回 `UNKNOWN` 或发现其他硬要求；
- chunk 有 OCR、编码、截断或来源身份异常。

高风险规则类型可以由政策改为中风险，但必须经过独立 ADR 或明确的政策版本评审，不能仅在 UI
中改标签。

### 5.3 任务归并

审核任务按稳定的规则模式归并，归并键至少包含：

```text
rule_type
rule_key
expression_version
canonical_expression
required_profile_fields
risk_reasons
review_policy_version
```

有 `rule_template_id` 的候选优先以模板 ID 为审核单位；模板绑定成员可跨越不同省份或科类，
但必须逐项展示。无模板候选按上述规则模式归并，具体 scope 不作为归并键。

`rule_pattern_family_id` 由规则类型、所需画像字段和规范化表达式 AST 计算。低风险
`SUBJECT_REQUIREMENT` 候选按模式族跨校归并；高风险规则仍按模板 ID 审核。模式族成员必须
分别保留学校、原文、专业范围和覆盖签字，任何成员原文或绑定变化都使计划需要重新生成。

学校级规则抽取不依赖省份适配器。适配器缺失时仍保留规则原文和语义候选，但必须跳过招生计划
绑定，并记录 `PROVINCE_BINDING_DEFERRED`。省份绑定必须使用目标报考年的版本化省份适配器；
准备生成绑定时缺少适配器必须失败关闭。绑定记录保存 `adapter_version` 与内容 SHA-256，
审核页面展示该来源。
省份适配器不包含用户数据，不使用 LLM 推断缺失别名。

绑定异常按 release、省份、年份、科类、批次、异常类型、规范化专业名称和适配器版本形成
稳定 `binding_exception_cluster`；学校、模板和计划行作为簇成员保留。审核计划只汇总簇数量，
簇级自动关闭和处置传播必须绑定具名责任人及不可变处置记录。

`ALIAS_TO_MAJOR` 处置只能由活跃 `DATA_GOVERNANCE` 角色提交，作为后续省份绑定的专业别名；
历史绑定不原地修改。`NO_PLAN_MATCH_CONFIRMED` 和 `MANUAL_REVIEW_REQUIRED` 不产生跨校全局
别名，避免把单一学校计划差异误扩展为全省结论。

审核计划响应包含当前批次相关异常簇。页面可列出簇状态、成员绑定数、适配器来源和处置历史；
只有数据治理角色可提交处置。别名处置后必须重新抽取或重新绑定才影响候选结果。

规则模式归并键不包含学校、专业组或专业代码；适用域不同的成员可以出现在同一模式组，但页面
必须展示每个成员的学校、年份、批次和来源片段，覆盖证明仍按学校独立签署。
只要组内任一项属于 `EXCEPTION`，该项就拆成独立任务；批量批准不得跨越不同风险等级。

## 6. 自动审核

### 6.1 政策

自动审核政策是版本化配置，至少声明：

```text
review_policy_version
enabled_rule_types: list<string>
enabled_pattern_keys: list<string>
minimum_verifier_agreement: float
require_omission_audit: bool
sample_rate: float
minimum_sample_size: int
max_noncritical_sample_error_rate: float
```

初始发布时 `enabled_rule_types` 和 `enabled_pattern_keys` 均为空。开启某个规则类型前，必须完成
分层影子试运行；试运行报告由 `RULE_REVIEWER` 签字后才能生成新的政策版本。

### 6.2 自动审核结果

自动审核只能产生以下结果：

- `ELIGIBLE`：满足当期政策全部条件，可自动推进到 `REVIEWED`；
- `EXCEPTION`：任一条件不满足，进入人工异常队列；
- `BLOCKED`：来源、结构或证据无效，不可发布。

服务主体写入的生命周期事件格式必须能识别为自动决策，例如
`actor=system:rule-review@<policy_version>`。不能把系统主体伪装成具体自然人。

### 6.3 影子模式

`auto-review-shadow-v1` 只统计满足低风险结构条件的候选：

- 硬规则且确定性编译为 `VALID`；
- 无审计人工复核标志；
- 规则类型为 `SUBJECT_REQUIREMENT`；
- 来源 SHA-256 有效；
- scope 包含省份、年份、科类、批次和学校。

影子模式不得创建 `AUTO` 任务、修改候选审核状态或计入自动通过数量。页面必须明确显示
“影子候选，不会自动批准”。

## 7. 质量抽样

### 7.1 抽样

- 抽样种子为 `SHA256(batch_id + review_policy_version + plan_sha256)`；
- 默认按 `document_type × rule_type × review_route` 分层；
- 默认抽样率为 5%，每层至少 20 条；不足 20 条时整层全检；
- 高风险例外不抽样，直接 100% 审核；
- 同一计划重复生成时抽样集合必须完全一致。

### 7.2 门禁

任何关键漏抽、错误自动审核或错误排除立即阻断整个自动通道：

- 漏掉硬性资格要求或将建议性提醒晋级为硬规则，属于关键错误；
- 关键错误数必须为 0；
- 非关键错误率不得超过政策阈值，初始上限为 1%；
- 样本失败后，受影响的 `AUTO` 任务全部回到 `EXCEPTION`，并生成新计划；
- 未完成样本审核不得签署 `FULL`。

抽样用于发现系统性错误，不能替代来源清单完整性和高风险例外审核。

## 8. 深模块接口

规则审核模块对 gateway 暴露四个业务接口；HTTP、gRPC、CLI 和数据库仓储都是适配器。

```text
PrepareRuleReview(
  batch_id,
  expected_source_snapshot_sha256,
  review_policy_version
) -> RuleReviewPlan

SubmitRuleReview(
  review_plan_id,
  expected_revision,
  decisions: list<ReviewDecision>,
  coverage_signoff: CoverageSignoff | null
) -> RuleReviewResult

EvaluateRuleRelease(
  review_plan_id
) -> RuleReleaseReadiness

PublishRuleReview(
  review_plan_id
) -> RuleReviewPlan
```

```text
ReviewDecision
  task_id
  expected_plan_sha256
  decision: APPROVED | REJECTED
  reason
```

模块内部隐藏：

- 候选到任务的归并与风险分流；
- 自动审核政策求值；
- 独立审核和遗漏审计结果校验；
- 抽样选择；
- 质量门禁；
- `RuleVersion` DRAFT 晋级与生命周期事件；
- 完整审核计划的单事务批量发布；
- 覆盖状态聚合和发布就绪度。

`SubmitRuleReview` 必须在单个数据库事务中验证并写入决定、自动审核结果、`PASSED` 范围随规则
批准产生的签署和覆盖签字。如果 `expected_revision` 或 `expected_plan_sha256` 已过期，返回
`REVIEW_PLAN_STALE`，不得部分应用。

## 9. 持久化建议

新增迁移只追加，不修改历史迁移：

- 来源清单优先复用 `release_policy_doc / policy_chunk`；若现有映射不能证明完整覆盖，则另建
  release-bound manifest，不能在计划中只记录文档数量；
- `rule_review_plan`：计划身份、政策版本、来源快照、计划哈希和状态；
- `rule_review_task`：通道、风险原因、规则模式键、状态和最终决定；
- `rule_review_task_member`：任务与 `rule_extraction_candidate` 的不可变成员映射；
- `rule_review_quality_gate`：样本集合、抽样种子、错误计数和门禁结果；
- `rule_review_event`：计划创建、决定、抽样失败、覆盖签字和过期事件；
- `rule_coverage_attestation` 追加 `review_plan_id` 和 `quality_gate_id`。

`rule_extraction_candidate.review_status` 可追加：

```text
PENDING | AUTO_APPROVED | APPROVED | REJECTED | EXCLUDED
```

`EXCLUDED` 只允许用于机器判定为非硬规则的候选，并保留 `clause_classification` 与原因。
审批字段、计划状态和覆盖签字需有数据库约束，不能只依赖前端按钮。

## 10. API 与后台

现有逐候选接口保留为迁移适配器，但新页面不得以它为主要工作流。新增接口：

- `PrepareRuleReview`
- `GetRuleReviewPlan`
- `SubmitRuleReview`
- `ConfirmRuleScopeVerification`
- `ListAcademicUnitResolutions` / `DecideAcademicUnitResolution`
- `EvaluateRuleRelease`
- `PublishRuleReview`

所有 `/v1/admin/*` 请求只接受独立 `employee_session`，并使用 `counselor_admin_csrf`。
用户账号的 `counselor_session` 不能读取或修改审核计划。员工可在具备对应角色时兼任审核与
发布，不要求不同员工完成双人复核。

后台页面按以下顺序展示：

1. 来源完整性与机器处置概览；
2. 异常队列，按风险原因和规则模式分组；
3. 自动审核状态与政策版本；
4. 质量抽样队列及分层统计；
5. 覆盖清单与阻断原因；
6. 已审核规则和发布操作。

页面不得提供无条件“全部批准”。批量操作必须显示成员数量、原文哈希、风险原因和计划版本。
后台“范围解析”将原“专业类别解析”扩展为“专业类别 / 校内教学单位”两个页签，复用
状态、证据和审计流程；学院成员调整只允许选择当前招生计划中存在的
“专业名称 + 计划类型”，并重新排队相关投影任务。

## 11. 状态与并发

```text
EXTRACTING
 → MACHINE_ASSESSING
 → REVIEW_READY
 → REVIEWING
 → QUALITY_BLOCKED | READY_TO_PUBLISH
 → PUBLISHED
```

- `STALE`：来源、政策或候选集合已变化；
- `QUALITY_BLOCKED`：样本或确定性门禁失败；
- `READY_TO_PUBLISH`：异常队列为空、样本通过且覆盖签字有效；
- 发布失败时保留 `READY_TO_PUBLISH`，不得谎报部分发布成功；
- 发布后任何规则修改都创建新规则版本，不回写已发布计划。

## 12. 试运行与上线门禁

第一阶段只做影子审核，`AUTO` 保持关闭：

- 分层选取至少 300 份文档、覆盖全部规则类型和文档类型；
- 人工完成全量基线，与机器分流结果逐项比较；
- 报告漏抽率、误映射率、模型分歧率、异常率和每小时人工任务数；
- 任何人都不能以试运行结论代替正式 golden set 或覆盖签字。

只有同时满足以下条件，才允许开启第一个规则类型的 `AUTO`：

- 影子集关键漏抽为 0；
- 所有高风险项均被人工作出决定；
- 同规则模式跨文档结果稳定；
- 独立审核器与遗漏审计均启用；
- 覆盖清单、异常队列和抽样链路有端到端审计记录。

若真实指标不达标，继续使用 `INFORMATIONAL + EXCEPTION + SAMPLE` 的分层人工模式，不降低质量
门槛换取自动化比例。

## 13. 验收场景

| ID | 场景 | 期望 |
| --- | --- | --- |
| RR-01 | 30k chunk 批次生成审核计划 | 每个 chunk 有处置，计划哈希稳定；不生成 30k 个默认人工卡片 |
| RR-02 | 非硬规则 chunk | 进入 `INFORMATIONAL`，计入抽样池，不要求逐条批准 |
| RR-03 | 体检限制候选 | 进入 `EXCEPTION`，模型置信度再高也不能自动审核 |
| RR-04 | 相同规则模式跨 50 份文档 | 生成一个可审计审核任务，页面列出全部成员和来源 |
| RR-05 | 成员原文哈希变化 | 旧计划失效，旧决定不能复用到新计划 |
| RR-06 | 自动政策未开启 | 所有硬规则必须人工处理，不能默认放行 |
| RR-07 | 自动审核样本发现漏抽 | 自动通道整体阻断，相关任务转例外 |
| RR-08 | 异常队列未清零 | 覆盖最多 `PARTIAL`，不能签署 `FULL` |
| RR-09 | 覆盖签字缺失 | `EvaluateRuleRelease` 返回 `COVERAGE_NOT_ATTESTED` |
| RR-10 | 相同计划重复生成 | 任务、成员和抽样集合完全一致 |
| RR-11 | 发布请求包含一条未审核规则 | 整个发布事务回滚，返回稳定阻断原因 |
| RR-12 | 普通用户访问审核计划 | 返回 `EMPLOYEE_SESSION_REQUIRED`；只有独立员工会话和角色可以进入 |
| RR-13 | 原文未点名专业 | 专业作用对象绑定当前 release 的全部当年计划专业，不能标记范围未知 |
| RR-14 | 原文写“本专业”但上下文无法唯一解析 | 四层范围进入人工异常，不能扩大为全校专业 |
| RR-15 | 计划缺少指定专业或存在映射异常簇 | 计划绑定层为 `NEEDS_REVIEW`，必须有数据治理责任后签署 |
| RR-16 | 范围自动预审通过但未人工签署 | 相关任务不能批准，readiness 返回 `SCOPE_VERIFICATION_PENDING` |
| RR-17 | 已签署范围后原文或计划快照变化 | 旧签署失效；旧计划过期并必须生成新核验记录 |
| RR-18 | 完全相同的证据快照批量确认 | 每个候选保存独立成员引用，但共享同一不可变核验记录和签署 |

## 14. 非目标

- 不让 LLM 直接生成用户资格结果；
- 不把“模型没有发现问题”当作覆盖证明；
- 不取消高风险规则的人工作业；
- 不修改招生计划、历史录取或候选身份；
- 不在本契约内实现新的规则类型或资格事实字段。
