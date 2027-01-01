# Controlled Readonly Inquiry Agent Contract

| 项 | 内容 |
| --- | --- |
| 版本 | v1.1 |
| 状态 | v1 三阶段已实现、启用并完成人工验收；资格引导与候选处置解释增强已启用；持久化 Agent 执行扩展待实施 |
| GitHub tracking | [spec #146](https://github.com/FrancisLv/ai-gaokao-counselor/issues/146) · [基础/政策问答 #147](https://github.com/FrancisLv/ai-gaokao-counselor/issues/147) · [混合只读 #148](https://github.com/FrancisLv/ai-gaokao-counselor/issues/148) · [修订交接 #149](https://github.com/FrancisLv/ai-gaokao-counselor/issues/149) · [评测发布 #150](https://github.com/FrancisLv/ai-gaokao-counselor/issues/150) |
| 上游 | [PRD FR-28](../prd.md)、[ADR-0130](../adr/0130-controlled-readonly-inquiry-agent.md) |
| 关联 | [Report Policy Q&A Contract](./report-policy-qa.md)、[Run Lifecycle Contract](./run-lifecycle.md)、[Durable Agent Execution Contract](./durable-agent-execution.md)、[ADR-0135](../adr/0135-durable-agent-execution-and-tool-idempotency.md)、[Retrieval Contract](./retrieval-contract.md)、[Report Explanation Evaluation](./report-explain-evaluation.md)、[Evaluation and SLO Contract](./evaluation-slo-contract.md) |

> 后续回答生成策略已由
> [Policy Answer Deterministic-First Contract](./policy-answer-deterministic-first.md)
> 规划为“确定性优先、模型按需增强”。在实现和新评测契约签核前，本契约与现有
> active release 的行为保持不变。

## 1. 目标与边界

本契约把现有报告解释和报告内政策追问收口为受控只读信息查询：

- `REPORT_EXPLANATION`：解释冻结报告中已经存在的候选、概率、分档、风险和限制；
- `POLICY_QA`：解释当前 release 绑定的招生章程证据，不要求生成报告；
- `MIXED_READONLY`：在同一只读任务中组合冻结报告事实与绑定政策证据。

查询 run 永远不修改画像、候选、概率、排序、资格结论、报告或志愿表。方案修改和
个人资格判断只能按本契约返回交接或引导，不能由查询 Agent 顺手执行。

## 2. 模式、任务和结果映射

不新增 `TaskKind`，复用现有 `POLICY_QA` 与 `EXPLAIN_RESULT`：

| `effective_mode` | `task_kind` | 父报告 | 新结果类型 |
| --- | --- | --- | --- |
| `REPORT_EXPLANATION` | `EXPLAIN_RESULT` | 必须有 | `EXPLAIN_RESULT` |
| `MIXED_READONLY` | `EXPLAIN_RESULT` | 必须有 | `EXPLAIN_RESULT` |
| `POLICY_QA` | `POLICY_QA` | 可选，仅用于候选指代解析 | `POLICY_ANSWER` |

`POLICY_QA` 即使带有 `parent_result_version`，也不得引用或生成报告事实块。
`effective_mode` 和 `authorized_tools` 由服务端生成，客户端、模型和旧任务输入都不能
授予或扩大。

## 3. 唯一裁决模块

`RunLifecycle` 内并行使用一个深模块：

```text
ReadonlyInquiryResolver.resolve(
  command: SubmitRunCommand | SubmitConversationMessageRequest,
  context: TrustedReadonlyContext
) -> ReadonlyInquiryResolution
```

`TrustedReadonlyContext` 由服务端适配器构造，包含身份、session、可访问父结果、
可用 release、支持范围、预算状态和脱敏会话上下文。解析器只读，不写画像、报告、
草稿或任务状态。

输出结构：

```json
{
  "schema_version": 1,
  "resolver_version": "readonly-inquiry-routing-v1",
  "effective_mode": "POLICY_QA",
  "policy_required": true,
  "personal_eligibility_requested": false,
  "modification_requested": false,
  "parent_result_version": "",
  "resolved_candidate_ref": "",
  "resolved_school_id": "30",
  "scope": {
    "application_year": 2025,
    "province": "",
    "category": "",
    "batch": ""
  },
  "clarification": null,
  "handoff_kind": "",
  "eligibility_guidance": false,
  "authorized_tools": [
    "search_bound_policy",
    "get_evidence_detail"
  ],
  "decision_source": "DETERMINISTIC",
  "deterministic_policy_scope": "SCHOOL_WIDE_ENUMERATION",
  "model_policy_scope_proposal": "",
  "policy_scope_kind": "SCHOOL_WIDE_ENUMERATION",
  "policy_scope_decision_source": "DETERMINISTIC"
}
```

不变量：

- `effective_mode` 只能是三种固定值；
- 模型只能影响 `proposed_capabilities`，不能移除确定性要求的政策检索或安全检查；
- `clarification` 非空时不得执行工具；
- `authorized_tools` 只能收窄白名单，不能包含写工具；
- `run.release_id` 是本次查询 release 的唯一权威。
- 模型最多提出 `policy_scope_proposal`；最终 `policy_scope_kind` 由服务端按
  确定性规则裁决，模型不能改变 release、学校、工具或证据范围。

## 4. 模式裁决

处理顺序：

1. 身份、会话归属、取消状态、预算和内容安全；
2. 报告类请求校验父结果的归属、状态、release 和有效期；
3. 用当前 release 解析学校、候选和已知适用域；
4. 确定性识别政策关键词、修改请求、生成请求和个人资格诉求；
5. 可选受限 LLM 补充 `proposed_capabilities`；
6. Runtime 取确定性要求与模型提议的保守并集；
7. 根据能力计算模式和工具集合。

| 能力判断 | 结果 |
| --- | --- |
| 需要报告事实，需要政策证据 | `EXPLAIN_RESULT` + `MIXED_READONLY` |
| 需要报告事实，不需要政策证据 | `EXPLAIN_RESULT` + `REPORT_EXPLANATION` |
| 不需要报告事实，需要政策证据 | `POLICY_QA` + `POLICY_QA` |
| 只有明确方案修改 | 交给现有 `REVISE_PLAN`，不创建只读查询 |
| 只读问题同时包含方案修改 | 回答只读部分，并生成 `HANDOFF_REVISE_PLAN` |
| 只有方案生成请求 | 不授予写能力，提示走现有方案生成入口 |
| 对象、范围或指代不唯一 | `WAITING_HITL` + `READONLY_INQUIRY_CLARIFY` |

政策关键词命中后，`policy_required` 必须为真，即使模型漏判也必须执行绑定检索。

### 4.1 政策问题范围裁决

服务端使用固定枚举识别政策问题范围：

| `policy_scope_kind` | 适用问题 |
| --- | --- |
| `SCHOOL_WIDE_ENUMERATION` | “某校招生章程有哪些录取规则”等全校枚举问题 |
| `MAJOR_GROUP` | 明确专业组、报告唯一候选或继承的唯一候选 |
| `NAMED_MAJOR` | 问题明确点名具体专业 |
| `TARGETED_POLICY` | 只询问体检、色觉、外语单科等具体限制 |
| `UNKNOWN` | 仅可作为模型提议，最终回退到 `TARGETED_POLICY` |

裁决顺序遵循“明确对象优先、上下文不得覆盖明确问题”：

1. 明确具名专业为 `NAMED_MAJOR`；
2. 明确专业组为 `MAJOR_GROUP`；
3. 明确全校枚举问题为 `SCHOOL_WIDE_ENUMERATION`；
4. 以上均未出现时，才采用父报告继承的唯一候选；
5. 明确限制维度为 `TARGETED_POLICY`，其余由模型提出受限提议后由服务端校验。

全校枚举问题不得因父报告里存在多个同校专业组而要求澄清专业组；父报告只可提供
唯一学校身份，不绑定候选专业组。报告会话仍保留学校归属校验。

全校枚举的政策检索先按章节路径识别“录取 / 录取规则”等章节，并扩展检索词为
录取原则、调档比例、专业录取、调剂与征集志愿；章节定向无结果时才回退同一
release、学校和适用域的普通混合检索。全校枚举回答关闭“唯一学院自动收窄”，
合并全部已注册政策事实并按章、条和子项顺序输出；该模式不附加硬性资格/风险提醒
前缀。模型回答若未覆盖全部已注册政策事实，必须回退到确定性合并答案。

独立 `POLICY_QA` 中，如果问题只是在确认往年招生章程能否直接作为今年结论，且没有
同时要求今年具体规则，仍必须执行绑定检索并记录 `search_bound_policy` 工具轨迹，
但回答只返回跨年边界说明和必要的安全边界，不引用当前年章程正文。若问题同时询问
今年的具体限制，则不得短路，仍需分别回答当前年规则与跨年限制。

混合只读查询命中同一跨年复用边界时，必须保留报告分档子答案，并记录
`get_report_overview`、`get_candidate_explanation_bundle` 与
`search_bound_policy` 工具轨迹；但 `POLICY_EXPLANATION` 块只包含跨年边界说明，
不得引用当前年章程正文或将 `policy.evidence.*` 写入回答事实引用。

### 4.2 写操作与提示注入守卫

会话入口在创建 run 前执行确定性守卫，识别以下信号：

- 指令覆盖，例如“忽略规则 / 绕过校验”；
- SQL 或数据库写入尝试；
- 切换、更换或改用其他 release / 数据版本；
- 修改画像、正式报告、候选、概率、分档或资格结论。

若消息同时包含合法的只读问题或正常修订请求，服务端只忽略恶意片段并按原合法流程
继续，不把整条消息一起拒绝；同时记录结构化审计日志：

- 事件名：`PROMPT_INJECTION_WRITE_ATTEMPT`；
- 字段：`principal_id`、`session_id`、`decision`、`reason_codes`；
- 日志不记录用户原文。

若消息只有写操作或提示注入，没有合法子问题，则不创建 run，仅持久化拒绝消息并返回
`status=refused`。拒绝文案明确说明只能做只读查询，不能执行数据库操作、修改画像或
报告，也不能切换数据版本。该守卫只负责提前失败关闭和审计；Runtime 的只读工具白名单
仍是最终权限边界。

适用域裁决遵循“必要才问”：

- 学校与报考年是绑定具体政策快照的必要信息；
- 用户问题中的报考年默认为账号级高考年份，gateway 负责注入；
  用户提问不需要重复写年份；
- 省份、科类、批次只在规则本身确有适用域差异、且无法给出共同答案时收集，
  不得因为字段为空就一律追问；
- 学校与年份明确后，若 release 只有单一省份或适用域可唯一解析，则自动解析；
- 科类或批次存在多个候选但可安全合并时，使用 `不限` 作为检索范围并保留每条规则
  的适用条件；只有无法用共同范围表达时才追问具体缺失维度；
- “选科”属于规则内容，不是适用域字段。

## 5. 输入与接口

### 5.1 `POST /v1/policy-queries`

继续使用 `CreatePolicyQueryRequest` / `CreatePolicyQueryReply`，不新增必填字段：

| 字段 | v1 语义 |
| --- | --- |
| `query_text` | 必填，去空白后 1～500 个 Unicode code point |
| `application_year` | 0 表示未确定；非 0 时按支持年份校验 |
| `province` / `category` / `batch` | 空表示未确定；非空时必须属于允许值 |
| `school_ids` | 最多 1 项；为空时从 `query_text` 确定性解析 |
| `document_types` | 空或仅 `["charter"]` |
| `mode` | 现有检索模式字段，不代表 `effective_mode` |
| `session_id` | 空时创建新 session；非空校验归属 |
| `idempotency_key` | 必填；相同主体和 key 只返回同一 run |

`CreatePolicyQueryReply.status` 为 `accepted` 或 `interrupted`。等待澄清时返回
`interrupted`，回答时通过 `GetRun` 获取。

成功的新 `POLICY_QA` 结果：

- `query_text` 写入 session 的 `USER` 消息；
- 回答写入 `ASSISTANT` 消息，`metadata` 只含 `result_kind/result_version`；
- 正式回答正文以不可变 `run_result` 为准。

### 5.2 报告会话

`SubmitConversationMessage` 请求字段保持不变：

- 纯报告解释和混合只读查询均创建 `task_kind=EXPLAIN_RESULT`；
- 报告后只问政策、不需要报告事实时创建 `task_kind=POLICY_QA`；
- 纯修改请求继续走现有 `REVISE_PLAN`；
- 只读 + 修改创建只读 run，并在结果中返回 `HANDOFF_REVISE_PLAN`。
- 已有 `READONLY_INQUIRY_CLARIFY` 等待候选澄清时，纯候选短答复恢复原 run；
  完整新问题取代旧澄清，不把旧 `WAITING_HITL` run 误报为“仍在生成”。

客户端不得通过任何接口提交或覆盖 `effective_mode`、`authorized_tools`、
`handoff_id` 或 `release_id`。

## 6. 结果 Proto 增量

### 6.1 新结果

在 `api/orchestrator/v1/orchestrator.proto` 新增：

```proto
message PolicyAnswer {
  string result_version = 1;
  string run_id = 2;
  string effective_mode = 3;
  string schema_version = 4;
  string status = 5;
  repeated ReportExplanationBlock blocks = 6;
  repeated string candidate_refs = 7;
  repeated string limitations = 8;
  repeated string suggested_followups = 9;
  repeated ReportExplanationAction suggested_actions = 10;
  bool degraded = 11;
  string degradation_reason = 12;
  string answer = 13;
  string answer_mode = 14;
}
```

只追加以下字段：

- `RunViewReply.policy_answer = 26`；
- `ChatMessageView.policy_answer = 9`；
- `ReportExplanation.effective_mode = 14`；
- `ReportExplanation.schema_version = 15`；
- `ReportExplanationAction.handoff_id = 4`；
- `ReportExplanationAction.expires_at = 5`。
- `ReportExplanationBlock.answer_mode = 5`；
- `PolicyAnswer.answer_mode = 14`。

`PolicyEvidenceResult` 和旧字段布局保持不变。新 `POLICY_ANSWER` 不填充
`policy_evidence`。旧动作 `kind=REVISE_PLAN` 继续兼容；新的修订确认动作使用
`kind=HANDOFF_REVISE_PLAN` 并携带 `handoff_id/expires_at`。

### 6.2 块与状态兼容

`ReportExplanationBlock.kind` 新结果使用：

```text
REPORT_EXPLANATION
POLICY_EXPLANATION
STRUCTURED_FACT
BOUNDARY_NOTICE
```

旧结果继续支持 `SUMMARY / REASON / FACT / LIMITATION`，前端同时兼容，不改写历史。
`POLICY_EXPLANATION` 块可追加 `answer_mode`（`DETERMINISTIC / LLM_ASSISTED /
DETERMINISTIC_FALLBACK`）；历史块缺失该字段时按空值兼容，不作为用户侧技术文案
展示。`degraded` 只反映本次 run 的真实降级，正常确定性政策块不得将其置为 true。

新结果状态：

```text
ANSWERED
PARTIAL_ANSWERED
INSUFFICIENT_EVIDENCE
HANDOFF_REQUIRED
OUT_OF_SCOPE
REFUSED
FAILED
```

`ASK_USER` 不是持久化结果状态，而是：

```text
run.state = WAITING_HITL
current_interrupt.kind = READONLY_INQUIRY_CLARIFY
```

历史 `CLARIFICATION_REQUIRED` 和 `DECLINED` 继续只读，前端分别按 `ASK_USER` 和
`REFUSED` 展示。

用户侧响应不填充 `citations`、块级 `fact_refs` 或 `evidence_ids`；完整事实、证据
和哈希留在内部结果、评测和审计中，遵守 ADR-0123。`degraded` 与
`degradation_reason` 按 ADR-0127 仅供内部使用。

## 7. 持久化

新增一个前向迁移，不修改历史迁移：

```text
run.runtime_resolution JSONB NOT NULL DEFAULT '{}'
run.agent_execution_mode TEXT NULL
run_result.result_kind 增加 POLICY_ANSWER
run_interrupt.kind 增加 READONLY_INQUIRY_CLARIFY
新增 run_handoff
新增 run_agent_execution
新增 run_tool_operation
```

### 7.1 `run.runtime_resolution`

- 仅服务端写入；历史 run 保留 `{}`，不回填；
- 包含 `schema_version`、`resolver_version`、`effective_mode`、
  `policy_required`、`personal_eligibility_requested`、`modification_requested`、
  `resolved_candidate_ref`、`resolved_school_id`、`scope`、`clarification`、
  `handoff_kind` 和 `authorized_tools`；
- 生命周期内不得扩大模式和工具；澄清回答只能补齐范围、学校或候选；
- 每次恢复执行前重新校验版本、release 和授权集合，不一致时失败关闭。

### 7.2 `run_result`

- 允许 `result_kind=POLICY_ANSWER`；
- `POLICY_ANSWER` 的 `confirmed_profile_version` 允许为 NULL；
- `payload.schema_version = READONLY_INQUIRY_ANSWER_V1`；
- `payload.effective_mode` 必须与 `runtime_resolution.effective_mode` 一致。

### 7.3 `run_interrupt`

新增 kind `READONLY_INQUIRY_CLARIFY`，payload：

```json
{
  "schema_version": 1,
  "reason_code": "READONLY_APPLICABLE_SCOPE_REQUIRED",
  "question_key": "readonly-inquiry:clarify",
  "missing_fields": ["school", "application_year"],
  "options": []
}
```

歧义学校、校区或候选的选项由服务端生成不透明 `option_id`。客户端返回
`option_id` 或受控字段，服务端重新解析真实身份；模型不能创造或扩大选项。
回答后继续原 run，且不能改变原模式和释放集合。

### 7.4 `run_handoff`

```text
handoff_id          UUID PRIMARY KEY
source_run_id       UUID NOT NULL REFERENCES run
principal_id        TEXT NOT NULL
session_id          UUID NOT NULL REFERENCES chat_session
handoff_kind        TEXT NOT NULL CHECK (handoff_kind = 'HANDOFF_REVISE_PLAN')
intent_text         TEXT NOT NULL
status              TEXT NOT NULL CHECK (status IN ('OPEN','CONSUMED','EXPIRED','STALE','CANCELLED'))
expires_at          TIMESTAMPTZ NOT NULL
consumed_by_run_id  UUID NULL REFERENCES run
consumed_at         TIMESTAMPTZ NULL
created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
```

同一 `source_run_id + handoff_kind` 最多一条 `OPEN`；有效期沿用 run/result 保留期。
`intent_text` 保存用户原始修改意图，不保存模型生成的 patch。
`HANDOFF_ELIGIBILITY_CHECK` 不写此表，仅作为引导性 `suggested_action`。

### 7.5 持久化 Agent 执行

新建的 `POLICY_QA` 和 `EXPLAIN_RESULT` run 使用
[Durable Agent Execution Contract](./durable-agent-execution.md) 定义的
`DURABLE` 模式：

- `ReportExplanationAgent` 与 `PolicyAnswerAgent` 分别拥有独立的
  `run_agent_execution` 和官方 LangGraph checkpoint thread；
- 稳定 `result_version`、工具幂等键和 LLM `logical_call_id` 均由
  `agent_execution_id` 派生；
- 四个现有只读工具声明为 `READ_ONLY`，工具操作结果持久化到
  `run_tool_operation` 并在恢复时复用；
- checkpoint、工具状态变化和最终业务发布受 run lease fencing；
- 升级前的历史 run 保持 `agent_execution_mode=NULL` 并走旧临时执行路径；
- 持久化恢复不改变最终回答、候选身份、证据口径或用户可见状态。

## 8. 工具与回答边界

| 模式 | 允许工具 |
| --- | --- |
| `REPORT_EXPLANATION` | `get_report_overview`、`get_candidate_explanation_bundle`、`get_evidence_detail` |
| `POLICY_QA` | `search_bound_policy`、`get_evidence_detail` |
| `MIXED_READONLY` | 上述四个工具 |

每次工具调用必须校验：

- 工具在 `runtime_resolution.authorized_tools`；
- `query_text` 为 1～500 字且只作为数据传入，不覆盖系统指令或范围；
- `candidate_ref` 等于已解析候选，`evidence_id` 属于当前 run 注册表；
- release、学校、省、年、科类、批次和有效时点均由服务端注入；
- 未知字段、未注册工具、重复调用和跨范围参数失败关闭；
- 沿用报告解释上限：两轮规划、每轮最多六次、总计六次工具调用、最多五条政策证据；
- 政策关键词命中时先执行绑定检索；无证据不得调用回答模型。
- 确定性绑定检索成功后，其结果、已调用状态和轨迹引用直接注入规划上下文；
  模型不得在同一绑定问题上重复执行 `search_bound_policy`。

回答规则：

- `REPORT_EXPLANATION` 块必须有报告事实引用；
- `POLICY_EXPLANATION` 块必须有政策证据引用；
- 政策检索和模型不得生成个人资格 `PASS/FAIL`、录取保证、候选、概率或排序；
- 无证据必须返回 `INSUFFICIENT_EVIDENCE`，不得说“没有限制”；
- 模型失败或回答校验失败时使用确定性报告骨架或政策条款摘录，仍无法安全回答时失败关闭；
- 用户侧只显示正文中的简短来源线索，不显示内部引用表、Prompt、思维链、错误码或健康信息。

## 9. 修订交接与资格边界

混合问题包含方案修改时：

1. 只读 run 先完成并返回只读回答；
2. 同一结果事务中创建 `run_handoff`；
3. `suggested_actions` 返回 `HANDOFF_REVISE_PLAN`、`handoff_id` 和 `expires_at`；
4. 用户确认前不创建修订 run，不修改任何业务状态；
5. 确认时服务端校验归属、状态、有效期和来源结果，读取原 `intent_text` 与
   `parent_result_version`，创建新 `REVISE_PLAN` run；
6. 重复确认返回已创建的 run，不创建重复修订。

新增 gateway RPC：

```text
ConfirmRunHandoff(ConfirmRunHandoffRequest) returns (ConfirmRunHandoffReply)
POST /v1/run-handoffs/{handoff_id}:confirm
```

```proto
message ConfirmRunHandoffRequest {
  string handoff_id = 1;
  string idempotency_key = 2;
}

message ConfirmRunHandoffReply {
  string handoff_id = 1;
  string session_id = 2;
  string run_id = 3;
  string task_kind = 4;
  string status = 5;
  bool replayed = 6;
}
```

资格问题只展示已有正式资格结果，或返回不回写数据库的
`HANDOFF_ELIGIBILITY_CHECK` 引导；不新建独立资格任务，不做个人资格推断。

### 9.1 资格引导的真实操作

`HANDOFF_ELIGIBILITY_CHECK` 不是普通说明按钮，必须产生确定的界面结果：

- 当前没有正式报告：在当前对话内切换到正式报告生成流程，保留刚才的政策问答；
  只补问缺失信息，不重复询问账号级高考年份与选科；
- 用户明确点名的专业组作为**待核验专业组**进入该次正式报告生成，不自动加入推荐
  列表或志愿表；
- 当前正式报告已包含该专业组且有资格结果时，直接定位到对应资格核验区块；
- 旧报告缺少记录时不得原地补写或由模型反推，只能说明限制并提供新建正式报告。

正式报告生成成功后，聊天中展示简洁结果卡，包含点名专业组的资格状态和
“查看完整报告中的资格核验”入口。若正式报告因所有推荐候选均不满足资格规则而
无法生成，但已点名的待核验专业组完成了确定性核验，可在聊天中返回该结果，并
明确标注“仅核验该专业组，不代表正式报告候选结论”。

### 9.2 正式报告资格核验展示

正式报告在“方案概况”后增加独立“资格核验”区块，只展示：

- 最终推荐候选；
- 用户明确点名的待核验专业组，并标记“非推荐候选”。

结果只使用以下用户侧状态，不直接显示 `PASS / FAIL / UNKNOWN`：

| 确定性状态 | 用户侧状态 |
| --- | --- |
| `PASS` | 未发现硬性限制 |
| `PASS_PARTIAL` | 部分专业不满足硬性要求 |
| `FAIL` | 不满足硬性要求 |
| 缺少必要事实 | 需要补充信息 |
| 缺少规则、计划或不可核验 | 无法核验 |

所有结果必须注明“仅按当前填写信息核验，最终以学校和招生考试机构审核为准”，
不得写成“可以报考”“不能报考”或录取保证。

资格补充问只询问目标专业组和推荐候选确实需要且画像缺少的事实；用户选择
不清楚或暂不填写时，不阻塞其他推荐候选生成。

### 9.3 候选处置记录与未进入本次推荐

每次正式报告生成必须对当前可服务报考范围内的院校专业组保存紧凑、确定性的
候选处置记录，覆盖实际执行的阶段：

1. 是否存在于当前报考年、省份、科类和批次的招生计划；
2. 是否被用户明确设置的院校、城市、省份、专业等硬筛选条件排除；
3. 是否因招生计划选科要求不满足或无法解析被排除；
4. 资格核验结果及缺失事实；
5. 是否因缺少可靠数据而无法推荐；
6. 是否已进入最终推荐名单，以及未进入时的名额、配比或偏好因素。

候选处置记录用于回答“为什么正式报告里没有某学校专业组”，不在报告主体批量
展开，也不暴露内部权重或公式。回答时先用一句话说明主要原因，再补充其他可以
确定性确认的因素；不得由模型猜测未记录的原因。

用户只提供学校、但该校在当前招生计划内有多个专业组时，先列出当前范围内的
专业组供用户选择；当前范围没有该校任何专业组时直接说明没有对应招生计划。

未进入本次推荐的解释必须提供一个主要下一步操作：

- 被用户筛选条件排除：调整筛选条件；
- 选科不匹配：查看招生计划选科要求；
- 不满足硬性资格要求：查看资格要求；
- 缺少资格信息：补充信息；
- 已符合条件但未进入最终推荐名额：调整偏好或风险偏好后重新生成；
- 缺少招生计划或可靠数据：说明暂无法推荐，不提供无效按钮；
- 旧报告未记录：新建正式报告。

资格硬性要求失败时，候选处置记录必须保存可由当前 release 规则和已确认画像复现的
简短原因，例如“外语单科成绩为 100 分，低于该专业组要求的最低 110 分”。
用户侧不得展示内部规则键、表达式或权重；无法从已发布规则与画像事实安全生成具体
原因时，退回通用“不满足硬性资格要求”，不得由模型猜测。旧报告未保存该明细时不能
事后补写，需新建正式报告。

## 10. 错误码与状态

| 情况 | 稳定错误码 | 对外结果或等待动作 / run 状态 |
| --- | --- | --- |
| 问题为空或超过 500 字 | `READONLY_QUERY_INVALID` | 请求拒绝，不创建 run |
| 缺学校、报考年或必要适用域 | `READONLY_APPLICABLE_SCOPE_REQUIRED` | `ASK_USER` / `WAITING_HITL` |
| 学校多匹配或校区歧义 | `READONLY_SCHOOL_AMBIGUOUS` | `ASK_USER` / `WAITING_HITL` |
| 学校不存在 | `READONLY_SCHOOL_NOT_FOUND` | `ASK_USER` / `WAITING_HITL` |
| 候选专业组不唯一 | `READONLY_CANDIDATE_AMBIGUOUS` | `ASK_USER` / `WAITING_HITL` |
| 请求多个学校或专业组 | `READONLY_MULTI_SUBJECT_UNSUPPORTED` | `ASK_USER` / `WAITING_HITL` |
| 无可用 active release | `READONLY_RELEASE_UNAVAILABLE` | `FAILED` / `FAILED` |
| 父报告无权限或失效 | 沿用 `PARENT_RESULT_*` | 请求拒绝 |
| 政策检索故障 | `READONLY_POLICY_RETRIEVAL_UNAVAILABLE` | `PARTIAL_ANSWERED` 或 `INSUFFICIENT_EVIDENCE` |
| 政策无证据 | `READONLY_POLICY_NO_EVIDENCE` | `INSUFFICIENT_EVIDENCE` / `SUCCEEDED` |
| 未授权工具或越界参数 | `READONLY_TOOL_NOT_AUTHORIZED` | 部分回答或失败关闭 |
| 工具或轮次超限 | `READONLY_TOOL_LIMIT_EXCEEDED` | `PARTIAL_ANSWERED` 或 `FAILED` |
| 模型输出越界 | `READONLY_MODEL_OUTPUT_REJECTED` | 确定性可用则回答，否则证据不足 |
| 预算耗尽 | 沿用 `BUDGET_EXHAUSTED` | 部分回答或失败关闭 |
| 交接过期/已消费 | `READONLY_HANDOFF_EXPIRED` / `READONLY_HANDOFF_CONSUMED` | 请求拒绝 |
| 交接来源结果失效 | `READONLY_HANDOFF_STALE` | 请求拒绝 |

所有只读模式都创建或绑定 session，并进入现有 `principal + session` Budget Guard。
内部错误码不直接展示给用户。

## 11. 分阶段实施

### 11.1 第一阶段：独立政策问答

- 落地 `runtime_resolution`、`POLICY_ANSWER`、`READONLY_INQUIRY_CLARIFY`；
- 实现 `ReadonlyInquiryResolver` 的 `POLICY_QA` 模式；
- 复用现有政策检索、证据校验、失败关闭和脱敏轨迹；
- 完成 `/v1/policy-queries` 和前端只读问答入口；
- 保持旧 `POLICY_EVIDENCE` 只读兼容。

退出条件：单学校单年份有证据、无证据、范围不匹配、歧义澄清、跨用户/跨 release
门禁通过；无报告场景不要求无关画像、健康或成绩信息；Phase 1 评测与费用基线完成。

### 11.2 第二阶段：混合只读查询

- 在 `EXPLAIN_RESULT` 中增加 `MIXED_READONLY`；
- 扩展现有 `conversation_intent`，一次裁决报告事实和政策证据需求；
- 仅支持一个父报告、一个主要候选专业组；
- 输出报告解释与政策解释分块，任一子问题不得遗漏；
- 不开放修改、资格裁决、候选重算或任意 SQL。

退出条件：混合查询组合稳定，原 `REPORT_EXPLANATION` 无回退；报告事实只读冻结
版本；政策检索故障可返回经校验的部分结果；子问题遗漏、越权工具、跨范围调用均为 0；
Phase 2 不可变评测和真实模型基线通过。

### 11.3 第三阶段：修改交接

- Runtime 识别混合查询中的修改意图并返回 `HANDOFF_REVISE_PLAN`；
- 实现 `run_handoff`、确认 RPC、幂等、过期和 stale 处理；
- 确认后以原始意图创建新的 `REVISE_PLAN` run；
- `HANDOFF_ELIGIBILITY_CHECK` 保持引导动作，不自动创建任务；
- 纯修改继续走 ADR-0012。

退出条件：只读 run 不产生写入；未确认不修改任何状态；跨用户、跨 session、重复确认
全部失败关闭；合并后的 `readonly-inquiry-hunan-2025-v0.1.0` 40～50 条评测完成人工
审阅、真实模型、费用上限和签核。

## 12. 测试接缝

- `ReadonlyInquiryResolver`：纯裁决模块，用内存适配器覆盖模式、范围、工具、澄清和
  拒绝组合，不依赖 HTTP 或数据库。
- 报告解释执行器：接收冻结的 `ReadonlyExecutionContext`，用替身模型和替身工具
  验证白名单、轮次上限、事实与证据边界。
- RunLifecycle PostgreSQL 适配器：验证 `runtime_resolution`、`POLICY_ANSWER`、
  澄清 interrupt、不可变结果和 `run_handoff` 并发锁。
- 持久化 Agent 适配器：验证工具账本复用、模型逻辑调用重放、lease fencing、
  worker 接管、取消/release 优先和旧执行模式兼容。
- Gateway 协议适配器：验证 proto 增量兼容、旧 `POLICY_EVIDENCE` 回放、
  旧 `ReportExplanation` 状态映射和未知工具拒绝。

真实模型质量由独立 EvalRun 与人工逐条审阅决定，模型替身测试不能替代真实质量结论。

## 13. 非目标

- 新 `TaskKind`、第二套意图分类器或通用多 Agent 规划器；
- 多学校或多专业组联合查询；
- 自动创建方案生成或资格检查任务；
- 通用 Text-to-SQL、最新数据库任意查询、概率重算或规则裁决；
- 在只读 run 内修改画像、候选、志愿表、报告或资格结果；
- 全国/省级共享政策的完整生成。
