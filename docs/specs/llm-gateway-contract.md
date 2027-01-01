# LLM Gateway Runtime Contract

| 项 | 内容 |
| --- | --- |
| 版本 | v1.1 |
| 状态 | 已确认；作为 M5 LLM 治理实现基线 |
| 上游 | [PRD v1.3 FR-20/FR-21/FR-22](../prd.md)、[ADR-0003](../adr/0003-deepseek-early-llm-experimental.md)、[ADR-0004](../adr/0004-immutable-content-hash-release-id.md)、[ADR-0139](../adr/0139-cny-micro-as-llm-accounting-unit.md) |
| 关联 | [Run Lifecycle Contract](./run-lifecycle.md)、[Evidence Contract](./evidence-contract.md) |

## 1. 目标与边界

本规格定义模型调用、角色路由、缓存、预算预占、结算、重试账本、流式事件与敏感数据边界。

LLM Gateway 是模型供应商的唯一适配层。调用方不得持有供应商 key，不得指定任意模型，不得根据供应商返回值自行决定预算是否允许。

不在本规格内：

- 画像解析、方案生成、报告生成等业务逻辑；
- 本地 embedding / rerank；
- 评测指标和 golden set；
- 供应商模型能力评测；
- 前端 SSE 协议。

## 2. 核心不变量

1. **模型由服务端路由。** 调用方只传 `role`，不能传供应商 key、任意 base URL 或任意模型名。
2. **预算硬上限先于供应商调用。** 未成功原子预占时不得发起请求。
3. **会话使用量跨 run 累计，财务额度跨 session 累计。** 旧
   `principal_id + session_id` 账本保留为使用量统计；真实费用硬预算为用户账号额度
   和全站日费用上限，创建新 session 不获得新余额。
4. **逻辑调用与供应商尝试分离。** `logical_call_id` 对应用户语义上的一次模型调用；`attempt_id` 对应每次供应商请求。
5. **未知费用不能立即释放。** 超时、断流或供应商未明确计费时，预占保持待对账状态。
6. **缓存必须版本化。** 命中条件包含 prompt、schema、路由、模型、release 和敏感数据策略。
7. **敏感字段默认不进入云模型。** 健康等敏感信息必须先本地脱敏或转换成规则结论。
8. **结构化输出必须由服务端校验。** schema 校验失败不能作为成功结果返回。
9. **流结束必须有账本。** 正常完成、供应商错误和客户端断流都要记录可对账状态。
10. **只记录必要数据。** 不把完整敏感 prompt、模型 key 或未脱敏响应写入日志。
11. **system prompt 只来自注册模板。** 调用方 messages 中不得夹带 system 角色；
    prompt 模板按 release + key + version 解析。
12. **结构化授权只来自注册 schema。** 旧 `json_schema` 字段保留 wire 兼容，但不能
    授权、覆盖或改变已注册 response schema。

## 3. 预算模型

### 3.1 作用域

```text
BudgetScope
  budget_scope_id: opaque string
  principal_id: trusted identity
  session_id: UUID
  currency: CNY_MICRO
  token_limit: 50000
  cost_limit_micro_cny: 1023000     # 旧 $0.15 按迁移口径换算后的历史默认值
  provider_tokens_settled: int64
  provider_tokens_reserved: int64
  cost_settled_micro_cny: int64
  cost_reserved_micro_cny: int64
  budget_status: ACTIVE | BUDGET_OVERRUN
  overrun_at: timestamp | null
```

- `budget_scope_id` 由服务端根据 principal 与 session 生成，不接受客户端覆盖。
- `llm_budget_scope` 继续记录 session 的 token 和费用使用量，但
  `token_limit`／`cost_limit_micro_cny` 不再是新调用硬门禁；历史
  `BUDGET_OVERRUN` 不删除、不改写。
- 真实费用硬预算由用户账号额度和全站日费用上限执行，统一使用 `CNY_MICRO`。
  两层预占、结算、待对账和 `BUDGET_OVERRUN` 在同一个 PostgreSQL 事务中提交，
  固定锁顺序为 session 使用量 → 账号 → 全站。
- 并发调用接近账号或全站上限时必须原子裁决，禁止先查余额再无条件更新。
- 缓存命中不产生 provider token、费用或新 attempt，也不占用账号或全站额度。
- `Gateway → LLM Gateway BudgetControl` 是内部管理与额度控制面，不经过 Orchestrator；
  用户任务链仍为 `Gateway → Orchestrator → LLM Gateway`。
- `BudgetControl` 除额度预占与紧急停止外，还提供账号授予流水、全站日上限调整
  审计、紧急停止审计和 provider/model 共享熔断状态；这些管理查询不得由 Gateway
  直接读取或修改预算权威表。

### 3.2 价格表

```text
PriceTable
  price_table_version: string
  effective_at: RFC3339 UTC
  currency_unit: CNY_MICRO
  exchange_rate_version: string | null
  models:
    model_id
    input_micro_cny_per_million_tokens
    output_micro_cny_per_million_tokens
```

- 价格必须来自已发布的 `price_table_version`。
- DeepSeek 国内 API 直接采用人民币官方价格，不再由美元价换算；当前高峰、
  缓存未命中价格为 `deepseek-v4-pro` 输入 `¥9`／输出 `¥27` 每百万 tokens，
  `deepseek-flash` 输入 `¥2`／输出 `¥8` 每百万 tokens。
- 仅当未来供应商以外币报价且需要内部换算时，才记录汇率版本。
- 缺少当前价格时返回 `PRICE_UNAVAILABLE`，不得按旧价格猜测。
- 价格更新不得改变已经结算的调用账本。

### 3.3 预占公式

```text
input_token_bound = utf8_byte_count(canonical_request_payload)
output_token_bound = max_output_tokens

attempt_cost_bound =
  max over primary and fallback models of:
    ceil(input_token_bound * input_rate / 1_000_000)
    + ceil(output_token_bound * output_rate / 1_000_000)

logical_reservation =
  attempt_cost_bound * max_attempts
```

- `max_attempts` 默认 2，包含备用模型和 SDK 内部自动重试。
- UTF-8 字节数是 V1 的保守 token 上界；tokenizer 版本升级时可以降低过度预占，但不能削弱硬上限。
- 预占前还检查 `(input_token_bound + max_output_tokens) * max_attempts` 是否会使 session token 超过 50000。
- 预算不足返回 `BUDGET_EXCEEDED`，不调用供应商。
- 进入预算预占事务前必须先取得当前候选模型的 provider 并发租约；无槽位时返回
  `PROVIDER_CAPACITY_EXCEEDED`，不写 logical call、预算预占或 provider attempt。
  首个 attempt 与预算预占同事务提交；备用 attempt 也必须在取得对应槽位后再创建。
- 创建 `IN_PROGRESS` logical call、首个 `IN_PROGRESS` provider attempt 与预算预占
  在同一个 PostgreSQL 事务内提交；只有提交成功后才会退出事务并调用 provider。

### 3.4 结算公式

```text
actual_cost =
  ceil(actual_input_tokens * input_rate / 1_000_000)
  + ceil(actual_output_tokens * output_rate / 1_000_000)
```

- 成功返回 usage 时按实际值结算。
- 成功后释放该逻辑调用未使用的预占。
- 供应商明确返回“请求未受理且未计费”时，标记 attempt `FAILED_NO_CHARGE`、
  logical call `FAILED`，并在同一事务释放全部 token/cost 预留。
- 超时/断流且 usage 未知时，对应 attempt 保持 `PENDING_RECONCILIATION`，预占不释放。
- 实际费用或实际 provider tokens 超过预占时，尝试进入
  `PENDING_RECONCILIATION / BUDGET_OVERRUN`，作用域锁存
  `budget_status = 'BUDGET_OVERRUN'`；既有预留保持待人工对账，后续调用在
  provider 零调用下返回 `BUDGET_OVERRUN`，不得静默扩大上限。

## 4. 路由与能力

```text
RoleRoute
  role: profile | strategy | critic | report | report_explain | verify | policy_qa
  primary_model_id
  fallback_model_ids: list<string>
  route_version: string
  max_output_tokens
  timeout_ms
  requires_response_schema: bool
  price_table_version
  allowed_data_classes:
    subset of PUBLIC_DATA | PRINCIPAL_DATA | INQUIRY_DATA | OPERATIONAL_DATA
```

规则：

- 模型白名单、顺序和 token 上限只来自服务端配置/release；
- 调用方不得覆盖；
- 结构化角色必须使用支持 JSON Schema 的模型；
- 备用模型只有在主模型发生可重试故障时使用；
- 每次 attempt 记录实际模型；
- 切换备用模型属于同一 `logical_call_id` 的新 `attempt_id`；
- M5a 核心硬上限为每个 logical call 最多两个 provider attempt；route
  `max_attempts` 只能配置 1 或 2，数据库同时约束 attempt 序号不超过 2；
- 模型价格表中不存在的模型不得启用；
- route 必须明确声明允许的数据类别；`SENSITIVE_ELIGIBILITY_DATA` 与 `SECRET`
  不能进入该集合，任意调用方声明这两个类别都返回 `SENSITIVE_DATA_NOT_ALLOWED`。

## 5. 请求与响应

### 5.1 ChatRequest

```text
ChatRequest
  trace_id
  principal_id: from trusted context
  session_id
  run_id
  role
  release_id
  prompt_template_key
  prompt_template_version
  prompt_variables: map<string, string>
  messages: list<Message>
  json_schema: legacy wire compatibility only
  response_schema_key: string | null
  response_schema_version: string | null
  temperature: double
  max_output_tokens: int32
  timeout_ms: int32
  data_class: PUBLIC_DATA | PRINCIPAL_DATA | INQUIRY_DATA
             | SENSITIVE_ELIGIBILITY_DATA | OPERATIONAL_DATA | SECRET
  data_classification: legacy string compatibility only
  logical_call_id: stable string
```

约束：

- 新调用必须引用 release 内 `ACTIVE` 的 prompt template key/version，并可提交模板
  变量；未注册、已撤销或版本不存在返回 `PROMPT_TEMPLATE_NOT_ALLOWED`。
- `system` message 必须由注册模板生成；调用方 messages 中出现 system 角色返回
  `PROMPT_TEMPLATE_NOT_ALLOWED`。非 system messages 只能在服务端模板之后追加。
- 新调用使用 typed `data_class`，值必须是六类之一且被 route 允许；未知值 fail
  closed。旧 string `data_classification` 仍可传六类值，或显式兼容
  `PUBLIC -> PUBLIC_DATA`、`INTERNAL -> PRINCIPAL_DATA`、
  `SENSITIVE -> SENSITIVE_ELIGIBILITY_DATA`；新旧字段同时出现必须映射一致。
- `SENSITIVE_ELIGIBILITY_DATA`、`SECRET`、route 未允许的类别，以及无法可靠
  分离的手机号/身份证号/邮箱/健康等直接敏感原文，均在持久化和 provider 调用前
  返回 `SENSITIVE_DATA_NOT_ALLOWED`。
- `rule_extract / rule_prefilter / rule_audit + PUBLIC_DATA` 的 Prompt 变量使用显式
  公开材料白名单：`source_text`、`context_text`、`units_json`、
  `clause_contexts_json`、`candidate_plan`、`extraction_output`、学校/年份/章节和画像
  字段目录按公开招生材料处理，允许“色盲、色弱、视力”等政策词及官方联系邮箱/电话；
  居民身份证号、密钥和其他未知 Prompt 变量仍按严格规则拒绝。
- 已脱敏规则只发送字段语义与 `PASS/FAIL/UNKNOWN` 结论，不发送原始健康、色觉、
  视力、性别、户籍或学籍事实。provider 回显未脱敏内容时按实际 usage 结算后
  丢弃响应并返回同一稳定错误。
- `provider_request_id` 是供应商/网关生成的调用元数据，不是用户输入或模型输出
  内容，不参与手机号、证件号或健康敏感词扫描；即使其 UUID 片段恰好形成
  `1[3-9]` 开头的 11 位数字，也不得因此丢弃合法响应。
- 符合严格 UUID 规范形式的协议 `trace_id` 同样是调用元数据，不参与手机号、
  证件号或健康敏感词扫描；其他自由文本 trace 值仍按原敏感输入规则检查。
- `max_output_tokens` 不能超过角色路由上限。
- `timeout_ms` 不能超过当前 run 剩余执行时间。
- `release_id` 必须有效且用于缓存与模型配置解析。
- `requires_response_schema=true` 或调用方提交 schema 引用时，必须使用 release
  内 `ACTIVE` 的 response schema key/version。原始 `json_schema` 不能代替注册引用。

### 5.2 ChatResponse

```text
ChatResponse
  content: string
  structured_output: canonical object | null
  model_id
  route_version
  cache_hit: bool
  finish_reason: STOP | LENGTH | CONTENT_FILTER | ERROR
  usage:
    input_tokens
    output_tokens
  cost:
    currency: CNY_MICRO
    actual_micro_cny
    settlement_status
  attempts: list<AttemptSummary>
  ledger_entry_id
  prompt_template_key / prompt_template_version
  response_schema_key / response_schema_version
```

`AttemptSummary`：

```text
attempt_id
model_id
provider_status
latency_ms
input_tokens / output_tokens | null
provider_request_id | null
```

`structured_output` 必须通过 response schema 校验；字段结构失败返回
`SCHEMA_VALIDATION_FAILED`，不得作为成功内容。若 `finish_reason=length`、输出达到请求
token 上限且结构不完整，或 JSON 在闭合前意外结束，则必须返回
`RULE_MODEL_OUTPUT_TRUNCATED`，不得归为普通 Schema 结构失败。

### 5.3 Prompt template 与 response schema 注册

`migrations/32_llm_prompt_schema_registry.sql` 建立两张 release-bound 注册表：

- `llm_prompt_template`：`release_id + prompt_template_key + prompt_template_version`
  唯一，保存不可变 `system_template / user_template / template_sha256 / status`；
- `llm_response_schema`：`release_id + response_schema_key + response_schema_version`
  唯一，保存不可变 JSON Schema、内容摘要和 `status`；
- `llm_role_route.requires_response_schema` 明确该角色是否必须结构化输出；
- `llm_logical_call` 冻结本次调用实际使用的 prompt/schema key、version 和摘要。

模板变量使用 `{{variable_name}}`，变量值作为数据替换；缺失变量或格式无效时不预占
预算、不访问 provider。解析后的 system/user messages，连同 prompt/schema 的
key、version 和摘要进入 request hash。模板内容只能在发布新 version 时变化；撤销
只允许 `ACTIVE -> REVOKED`，不能恢复或原地改写。

结构化调用要求供应商返回 JSON object。网关在 provider 返回后、成功响应和结算前用
同一注册 schema 校验：

- 通过时 `structured_output` 返回规范化 object，并返回 prompt/schema/route/model/
  price 身份；
- 不通过时返回 `SCHEMA_VALIDATION_FAILED`，logical call 记为 `FAILED`，不返回
  structured output；
- 截断时返回 `RULE_MODEL_OUTPUT_TRUNCATED`，同样按真实 usage 结算，并记录
  `finish_reason`、实际输出 token 和请求上限；
- schema 失败仍按供应商真实 usage 原子结算并释放差额；`llm_call_log` 只记录失败
  投影与稳定 reason，不作为预算权威。

## 6. 缓存

缓存键的 canonical 输入：

```text
prompt_template_key + prompt_template_version
+ canonical_redacted_messages
+ response_schema_key + response_schema_version
+ role + route_version + ordered_model_ids + model_id
+ temperature + max_output_tokens
+ release_id
+ data_classification + allowed_data_classes + data_policy
+ cache_schema_version
```

规则：

- `llm_role_route.allow_result_cache` 默认 `FALSE`；仅 `temperature=0`、数据类别为
  `PUBLIC_DATA` 且 route 明确允许缓存时读写共享缓存；
- 缓存值保存最终内容、结构化结果、模型、route、schema 和 usage 类型；
- 缓存命中不创建 provider attempt，provider token 和实际费用为 0；
- 缓存命中仍记录 logical call、命中来源和本地延迟；
- 模型、schema、prompt、路由或 release 变化自然产生新键；
- 不缓存供应商原始错误、未脱敏响应或 prompt 原文；审计 manifest 只保存模板/
  schema 摘要与规范化 messages 的 SHA-256；
- `llm_result_cache` 以 `cache_key_hash` 唯一，记录 release、key hash、治理身份、
  `IN_PROGRESS / READY / FAILED / INVALIDATED` 与失效依据；首次 miss 用数据库
  唯一 claim 抢占，claim 租约覆盖 route 允许的全部 provider attempt；同键并发
  请求不得触发第二个 provider；
- 缓存命中另建 `SUCCEEDED` logical call，`cache_hit=true`、
  `settlement_status=CACHE_HIT`，零预算预占、零 provider attempt、零 token/cost；
  同 `logical_call_id` 完成态仍是幂等重放，保持原 attempt 与首次 usage/cost；
- release 撤销时 `llm_result_cache` 转为 `INVALIDATED / RELEASE_REVOKED` 并清除
  结果；即使缓存行仍存在，Chat 也必须先按当前 `release.status` fail closed；
- 清理缓存或其失效只操作 `llm_result_cache`，不得修改
  `llm_budget_scope / llm_logical_call / llm_provider_attempt` 的负债、预留、
  attempt 或已结算费用。

## 7. 幂等与重试

### 7.1 逻辑调用幂等

作用域：

```text
principal_id + session_id + logical_call_id
```

- 同 `logical_call_id`、同 request hash：返回已存在的结果或在途状态。
- 同 `logical_call_id`、不同 request hash：`IDEMPOTENCY_CONFLICT`。
- 已完成调用再次请求：返回同一最终响应，不重复产生供应商费用。
- 已知终态失败再次请求：返回同一稳定原因且不新增 attempt；`PARTIAL_UNKNOWN`
  返回待对账原因，只有 `RESERVED / IN_PROGRESS` 返回 `CALL_IN_PROGRESS`。
- 进行中的调用返回 `CALL_IN_PROGRESS`，不并发重复发起。

### 7.2 供应商重试

| 错误 | 重试 |
| --- | --- |
| 连接失败、429、5xx、明确未受理 | 可进入下一 attempt，总 attempt 不超过 2 |
| 参数错误、schema 不支持、认证失败 | 不重试 |
| 超时且可能已计费 | attempt 标记待对账，不立即释放预占 |
| 客户端断流 | 标记 `STREAM_INTERRUPTED`，对账前保持预占 |

格式错误导致的语义修复必须新建 `logical_call_id` 或进入业务层重写预算，不能伪装成网络重试。

- Provider adapter 必须关闭供应商 SDK 内部自动重试；网关的一次 `Provider.Chat`
  对应一次供应商请求，因此 SDK 重试不能绕过 attempt 上限。
- Adapter 只有在已确认“未受理且未计费”时才返回 typed `ProviderFailure`；
  `Retryable=true` 才允许按 route 使用下一模型。参数错误、认证失败和 schema
  不支持返回不可重试的稳定原因；任何未分类连接异常、超时或断流仍按未知计费处理，
  不由网关猜测为免费。

## 8. 流式接口

```text
ChatStreamEvent
  sequence: int64
  type: START | DELTA | USAGE | DONE | ERROR
  logical_call_id
  attempt_id
  model_id
  delta_text: string | null
  finish_reason: string | null
  usage: Usage | null
  error_code: string | null
```

规则：

- `START` 在预算预占成功后发送；
- token delta 只做展示，业务方不得把未完成内容作为最终结果；
- `DONE` 必须包含 usage、ledger id 和 schema 校验结果；
- `ERROR` 必须包含稳定错误码；
- 客户端断开时网关停止发送，但不能假设供应商取消或免计费；
- 流式缓存命中以后可以单个 `DELTA + DONE` 回放；
- 事件序号由网关为本次流生成，不等同于 run 的 `event_seq`。

### 8.1 M5a wire 与实现口径

- 保留 `ChatDelta.content = 1` 与 `ChatDelta.done = 2`；加法新增
  `ChatStreamEvent event = 3`。旧客户端继续从 `content/done` 读取增量与终止，
  新客户端从 `event` 读取严格类型化字段。
- `ChatStreamEvent` 固定包含 `sequence/type/logical_call_id/attempt_id/model_id/
  delta_text/finish_reason/usage/cost/ledger_entry_id/error_code/
  schema_validated/structured_output/content/attempts`，并携带 route、price、
  release、response schema identity、cache hit 与安全错误 metadata。
- 正常新调用发送 `START -> DELTA* -> USAGE -> DONE`。`START` 只在预算预占事务
  提交后出现；`DONE` 只在最终输出通过敏感与 schema 守卫、预算结算并持久化结果后
  出现。调用结果为缓存命中或已完成幂等重放时，不重新预占，按
  `DELTA -> DONE` 回放；缓存命中不发送 `USAGE`，且 attempt 为零。
- `Chat` 与 `StreamChat` 都调用同一个 `executeGovernedCall` 治理用例；流式 handler
  只负责把同一个 `ChatResponse` 映射为事件，不复制路由、预算、缓存、重试或
  结算逻辑。
- 预占前拒绝发送单个 `ERROR`，不发送 `START` 且 provider 零调用。预占后发生的
  供应商错误、schema 失败与敏感输出拒绝不再发送 `DELTA`，发送稳定 `ERROR` 后
  以相同 gRPC 状态终止。
- 客户端在 provider 请求可能已受理后断开时，服务端使用独立持久化上下文把 attempt
  推进为 `PENDING_RECONCILIATION`、logical call 推进为 `PARTIAL_UNKNOWN`，
  error code 为 `STREAM_INTERRUPTED`，预占保持待对账。断开后无法保证客户端收到
  `ERROR` 事件。
- 当前 `Provider` adapter 仍是一次请求返回最终结果的内部 seam，因此 `DELTA` 是
  通过最终敏感/schema 守卫后的完整内容块，不宣称供应商 token 实时转发。接入
  真实流式 adapter 时必须继续保持“流式片段仅展示、DONE 才可业务成功”的边界。

## 9. 调用账本

### 9.1 LogicalCall

```text
logical_call
  logical_call_id
  principal_id
  session_id
  run_id
  role
  release_id
  prompt_template_key/version
  response_schema_key/version
  request_hash
  route_version
  cache_hit
  status: RESERVED | IN_PROGRESS | SUCCEEDED | FAILED | PARTIAL_UNKNOWN | BUDGET_OVERRUN
  reservation_micro_cny
  created_at / updated_at
```

### 9.2 ProviderAttempt

```text
provider_attempt
  attempt_id
  logical_call_id
  model_id
  provider
  request_started_at / finished_at
  input_tokens / output_tokens
  cost_micro_cny
  status:
    RESERVED |
    SUCCEEDED |
    FAILED_NO_CHARGE |
    PENDING_RECONCILIATION
  provider_request_id
  error_code
```

- `ProviderResponse` 必须显式标记 usage 是否可信；缺失、全零且未声明可信，
  或 adapter 标记不可信的 usage 都不得进入成功结算。
- 账本是预算结算的唯一来源；
- `llm_call_log` 只能作为查询投影，不得以事后累加代替原子预占；
- `llm_call_log` 缺失、延迟修复或投影值与权威账本不一致时，不得改变
  `llm_budget_scope / llm_logical_call / llm_provider_attempt` 的预算裁决；
- 未知计费记录必须能按 `logical_call_id + attempt_id` 对账；
- 任何预算覆盖不足必须报告，不能删除历史记录修正。

### 9.3 未知计费对账

```text
ReconciliationRequest
  logical_call_id
  attempt_id
  outcome: CHARGED | NO_CHARGE
  input_tokens / output_tokens    # CHARGED 必填
  evidence_ref                    # 明确账单行或未受理证明的内部引用
```

- 对账是 LLM Gateway 内部 adapter，不新增公共 RPC；调用方只通过 `Chat` 错误
  details 中的 `logical_call_id / attempt_id / ledger_entry_id` 保留后续等待身份。
- `CHARGED` 按 attempt 绑定的不可变价格表计算实际成本。成本与 token 均不超过
  原 logical 预留时，在同一事务释放全部预留、增加实际结算，并追加
  `llm_attempt_reconciliation` 审计行；没有可信最终内容时 logical call 保持
  `FAILED / RECONCILED_CHARGED`，不能伪装成成功响应。
- `NO_CHARGE` 在同一事务释放全部 logical 预留，attempt 与 logical call 进入
  `FAILED_NO_CHARGE / FAILED`。
- 实际 usage 超过原 logical 预留时，attempt 保持 `PENDING_RECONCILIATION`，
  logical call 与预算作用域进入 `BUDGET_OVERRUN`，保留原预留并阻止后续新调用。
- 首次受理时冻结 `reserved_provider_tokens`，包含全部允许 attempt 的 token
  预占。迁移前旧行保持 `NULL`，不猜测回填；对账明确拒绝缺少该审计总额的旧行。
- attempt、logical call 与预算在同一行锁事务中转换；重复提交相同依据返回原
  结果，不同依据返回 `RECONCILIATION_CONFLICT`，不得二次扣费或二次释放。
- 审计行追加后不可更新或删除，至少保留原 attempt 状态、原错误码、原预留金额、
  明确 usage/cost 和 evidence ref。

## 10. 数据与日志

- 日志记录 trace、principal/session/run 身份、role、模型、usage、成本、延迟和错误码；
- 默认不记录完整 messages、模型原始响应和敏感字段；
- 如需调试 prompt，只记录模板 key/version、脱敏后的 hash 和样本 ID；
- 敏感资格数据在到达网关前必须已转换为脱敏规则结论；
- 模型 key 只在 gateway 进程中通过 secrets 注入；
- 供应商 URL 和模型 id 不能被请求覆盖。

## 11. 稳定错误

| reason | 行为 |
| --- | --- |
| `BUDGET_EXCEEDED` | 不发起请求 |
| `ACCOUNT_BUDGET_EXCEEDED` | 用户账号额度不足，不调用 provider |
| `GLOBAL_BUDGET_EXCEEDED` | 全站日费用额度不足，不调用 provider |
| `MODEL_CALLS_DISABLED` | 紧急停止生效，不创建新 provider attempt |
| `PROVIDER_CAPACITY_EXCEEDED` | 模型在途并发不足，不调用 provider，不创建 logical call、预算预占或 provider attempt |
| `PROVIDER_CIRCUIT_OPEN` | provider/model 熔断打开，按备用路由或失败关闭 |
| `PROVIDER_CIRCUIT_UNAVAILABLE` | 熔断状态不可确认，失败关闭 |
| `PRICE_UNAVAILABLE` | 不发起请求 |
| `MODEL_NOT_ALLOWED` | 拒绝路由 |
| `PROMPT_TEMPLATE_NOT_ALLOWED` | 拒绝未注册 system prompt |
| `RESPONSE_SCHEMA_NOT_ALLOWED` | 拒绝未注册/撤销 schema 或 raw schema 绕过 |
| `SENSITIVE_DATA_NOT_ALLOWED` | 分类/route/原文不允许；拒绝持久化与 provider，或丢弃不安全输出 |
| `IDEMPOTENCY_CONFLICT` | 同 key 不同请求 |
| `CALL_IN_PROGRESS` | 同逻辑调用正在执行 |
| `SCHEMA_VALIDATION_FAILED` | 不返回成功结构化结果，按真实 usage 结算 |
| `RULE_MODEL_OUTPUT_TRUNCATED` | 结构化输出达到长度上限或 JSON 未闭合；按真实 usage 结算，不返回成功结果 |
| `PROVIDER_TIMEOUT` | 记录 attempt 与待对账状态 |
| `PROVIDER_RATE_LIMITED` | 可重试或切换备用模型 |
| `PROVIDER_UNAVAILABLE` | 可重试或失败 |
| `STREAM_INTERRUPTED` | 保持预占待对账 |
| `RECONCILIATION_REQUIRED` | 费用未知，保持预占并等待内部对账 |
| `BUDGET_OVERRUN` | 停止后续调用并进入人工对账 |

`PROVIDER_TIMEOUT` 与 `RECONCILIATION_REQUIRED` 是可能已计费的受控错误，错误
details 必须携带 `logical_call_id`、`attempt_id` 和 `ledger_entry_id`。错误
message 不得拼接供应商原始正文。

## 12. 验收测试

| ID | 场景 | 期望 |
| --- | --- | --- |
| LG-01 | 并发调用同时接近账号或全站上限 | 原子预占，总量不超上限 |
| LG-02 | 同一账号在多个 session/run 调用 | 账号额度跨 session 累计，session 只记录使用量 |
| LG-03 | 新 session 使用同一 principal | 不获得新费用余额 |
| LG-04 | 账号或全站预算不足 | 对应预算拒绝，provider 零调用 |
| LG-05 | 同缓存键重复调用 | 命中缓存，provider attempt 为 0 |
| LG-06 | release 改变 | 缓存键变化，不命中旧结果 |
| LG-07 | 同 logical_call_id 同请求 | 返回原结果，不重复计费 |
| LG-08 | 同 logical_call_id 异请求 | `IDEMPOTENCY_CONFLICT` |
| LG-09 | 首次 attempt 超时且计费未知 | 保持待对账，不释放预占 |
| LG-10 | 主模型 503 后备用模型成功 | attempt 数、模型和费用分别入账 |
| LG-11 | 结构化输出不符合 schema | `SCHEMA_VALIDATION_FAILED`，不返回成功结果 |
| LG-11a | 结构化输出达到 token 上限或 JSON 未闭合 | `RULE_MODEL_OUTPUT_TRUNCATED`，保存脱敏 token/截断诊断 |
| LG-12 | 请求包含 SENSITIVE 数据 | 拒绝云调用 |
| LG-13 | 客户端断开流 | 记录 `STREAM_INTERRUPTED`，可对账 |
| LG-14 | release 撤销 | 拒绝新模型调用 |
| LG-15 | 实际费用超过预占 | `BUDGET_OVERRUN`，停止后续调用并告警 |
| LG-16 | 调用方自带 system message | `PROMPT_TEMPLATE_NOT_ALLOWED`，provider 零调用 |
| LG-17 | prompt 未注册、撤销或版本不存在 | `PROMPT_TEMPLATE_NOT_ALLOWED`，provider 零调用 |
| LG-18 | raw `json_schema` 未引用注册 schema | `RESPONSE_SCHEMA_NOT_ALLOWED`，provider 零调用 |
| LG-19 | 合法结构化 object | 返回 canonical `structured_output` 与全部治理身份 |
| LG-20 | 输出不符合 schema | `SCHEMA_VALIDATION_FAILED`，无成功结果但结算真实 usage |
| LG-21 | prompt/schema version 变化 | request hash 与逻辑调用身份变化，不复用旧语义 |

## 13. 历史画像采集调用增量

`app/run_lifecycle/intake.py::GrpcIntakeParser` 复用 `profile` role，不新增自由工具或自主图控制。调用在持久 run 受理后的 worker 内进行，绑定可信 principal、session、run、release：

| 项 | 值／行为 |
| --- | --- |
| Prompt | `historical_profile_intake` / `v4` |
| Schema | `historical_profile_intake_v4` / `v4` |
| 数据分类 | typed 与 legacy 均为 `PRINCIPAL_DATA`，不得降为公开数据 |
| 用户消息 | 仅本轮原文，不能携带 system message |
| 模板变量 | `profile`：非敏感字段白名单；`pending_issues`：带稳定 `issue_id`、类型和文本的未解决问题 |
| logical call ID | 初始 `profile-intake:{run_id}:initial`；恢复 `profile-intake:{run_id}:{interrupt_id}` |
| 输出 | 仅 patch、逐字 evidence、questions、unsupported_requirements，以及对已有 `issue_id` 的逐字解决依据 |
| 失败 | orchestrator 转 `FORM_REQUIRED`，不自动确认，不回显供应商原文 |

`seed_llm_release.py --include-profile-intake` 从同一模块注册 Prompt/Schema，只允许为尚未发布的 `STAGING` release 添加采集契约，需配置 orchestrator 的 `PYTHONPATH`。注册过程不是发布或人工规则签字；不能向既有已发布 release 补写模板。实际执行该命令属于隔离数据准备，需先明确目标库，不能为跑测试修改业务 release。

已有输入及渲染后敏感检查仍生效：体检事实、证件和密钥不得发往 provider，模板上下文同样检查；不扩大公开章程角色的例外。报告模型仍遵守 ADR-0013 的原有最小数据边界。预算不足、未注册契约、超时、非法结构化输出分别保留治理失败与费用状态；前端降级不能把超时等同零费用。

本次离线 adapter 测试核对绑定身份、Schema、最小上下文和错误脱敏；合成 PostgreSQL + bufconn 测试验证画像输入和待澄清上下文中的敏感内容在模型逻辑调用持久化前拒绝、provider 零调用。它们不证明真实语义质量或真实供应商费用，真实验收仍需授权和已审核 release。

## 规则抽取单位契约 v8

- Prompt：`m8_rule_extract_units@v11`；重抽 Prompt：
  `m8_rule_reextract_units@v12`；Schema：`m8_rule_extract_units_v8@v1`。
- `relation=INHERITED` 时，`inherits_from` 必须逐字复制来源单元中的显式承接片段
  并包含“同、上述、前述、前条或第1条”等承接词。只写被承接对象名称无效；v7
  服务端还校验该片段确实出现在范围证据对应来源单元中。
- `advisories[].kind` 正式支持 `HEALTH` 与 `LANGUAGE` 两种取值。体检健康提醒使用
  `HEALTH`；外语语种、英文教材、英语授课和双语教学等提醒使用 `LANGUAGE`。语言提醒
  的 `audience_field` 为 null、`audience_values` 为空数组。
- 服务端只允许在模型已声明 `INHERITED` 且该值能唯一落入原文一个显式承接片段时
  做确定性归一化；歧义、无承接词或编造引用保持拒绝。归一化事件写入检查点
  `outcomes[].normalization_events`，不进入规则语义，也不作为内容级失败展示。
- 校验失败反馈必须包含字段路径、当前来源原文、可逐字填写的承接片段，并要求模型
  返回完整来源单元结果；重试仍受单来源单元隔离与最多两次反馈重试约束。
- 主/重抽 Prompt 与 Schema 均由同一不可变发布版本注册；历史
  `@v9` / `@v10` / `@v11` / `m8_rule_extract_units_v6@v1` /
  `m8_rule_extract_units_v7@v1` 批次继续按原版本读取，不原地改写。
- 每条规则必填 `special_plan_names`、`academic_unit_names` 与
  `applicable_provinces`；证据角色新增 `APPLICABILITY`。`SPECIAL_PLAN` 要求
  `major_names=[]` 且计划名称与 DIRECT/INHERITED 范围条目一致；非特殊计划要求
  `special_plan_names=[]`。
- `NAMED_ACADEMIC_UNITS` 用于学院、学部、书院等校内教学单位作用范围，要求
  `academic_unit_names` 非空、`major_names=[]`、`special_plan_names=[]`，且每个学院名
  均出现在逐字 `MAJOR_SCOPE` 证据中；非该范围必须输出 `academic_unit_names=[]`。
- 同一条款同时包含不可执行的志愿/调剂要求与可执行的资格限制时，只输出后者；不得因
  前半句把整个来源单元标为无关，也不得把学院名称写入 `major_names`。
- `applicable_provinces` 只允许中国大陆省级行政区规范简称；一旦非空，规则必须附逐字
  `APPLICABILITY` 证据，并由服务端再次校验证据确实支持所填省份。
- 受控画像新增 `single_subject_scores.外语`。`requirement` 使用“外语成绩/外语单科成绩”
  时绑定该字段；`single_subject_scores.英语` 仅用于明确写“英语成绩/英语单科成绩”的原文。

## 报告解释 Agent 的 `report_explain` 调用增量

`report_explain` 只用于当前正式报告后的只读解释，不参与画像确认、候选计算或方案修订。
调用方必须保留模型失败后的确定性降级，不能把模型失败当成业务成功。

| 项 | 值／行为 |
| --- | --- |
| 角色 | `report_explain` |
| 契约版本 | 由父报告绑定 release 的 `runtime_config.report_explain_contract_version` 决定；旧 release 无配置时为 `report-explain-v1`，历史目标 release 可为 `report-explain-v2`，新 release 显式为 `report-explain-v3` |
| 规划 Prompt/Schema | `m5b_report_explain_plan@v4` / `m5b_report_explain_plan_v1@v3`；提供四个白名单只读工具、候选解析结果、有限对话上下文和当前轮次 |
| 回答 Prompt/Schema | `report-explain-v1`：`m5b_report_explain_answer@v2` / `m5b_report_explain_answer_v1@v1`；`report-explain-v2`：`m5b_report_explain_answer@v3` / `m5b_report_explain_answer_v1@v1`；`report-explain-v3`：`m5b_report_explain_answer@v4` / `m5b_report_explain_answer_v1@v1`。新契约的分档问题须按确定性答案骨架逐项引用事实，模型只能做有限中文组织；v3 额外要求明确解释保档所需有效历史年份是系统稳定性要求，而非外部录取政策 |
| 数据分类 | `PRINCIPAL_DATA`；只发送用户问题、有限近期消息、必要引用标识、最小报告事实与工具结果，不发送敏感资格或健康信息 |
| logical call ID | 规划：`report-explain:{run_id}:plan:{round_no}`；回答：`report-explain:{run_id}:answer` |
| 工具边界 | 仅允许 `get_report_overview`、`get_candidate_explanation_bundle`、`search_bound_policy` 与 `get_evidence_detail`；最多两轮工具决策、六次不重复调用 |
| 候选绑定 | 候选由确定性解析唯一绑定；候选工具只能使用已解析的 `candidate_ref`；歧义或无匹配时直接返回澄清 |
| 政策检索 | `search_bound_policy` 只接受 `query_text`，服务端硬绑定父报告 `release_id`、省份、报考年、科类、批次和已解析候选学校；最多返回五条有效证据，范围不匹配或跨 release 证据一律过滤 |
| 证据详情 | `get_evidence_detail` 只接受一至三个 `evidence_id`，且只能读取当前报告或本轮绑定检索已命中的注册证据；未知、重复或跨 release 标识失败关闭 |
| 会话上下文 | 每轮只携带同 session、同父 `result_version` 的最近四条问答和上一轮明确引用的候选/证据标识；不携带完整报告 JSON、完整工具结果或跨 session 记忆 |
| 并发顺序 | 同一 session 同时只允许一个活跃 `EXPLAIN_RESULT` run；快速并发追问返回稳定提示，不产生并行乱序回答 |
| 工具轨迹 | 每次工具调用追加 `PROGRESS` run event，只记录 `tool_name`、`candidate_ref`、状态、耗时、命中 `evidence_ids` 和稳定错误码；不记录 Prompt、原文摘录或健康信息 |
| 无证据与降级 | 没有有效证据、范围不匹配时返回 `INSUFFICIENT_EVIDENCE`，不让模型补写政策结论；检索不可用或模型越界时返回带稳定原因的降级证据不足结果 |
| 失败 | 角色/路由/模型/Prompt/Schema 未注册、预算不足或敏感输入时在调用 provider 前失败关闭；模型不可用、超时、Schema 失败、保证录取、SQL、资格/排序/概率改写、未知事实或非法工具计划均退出正常回答路径 |

已发布 release 的 Prompt/Schema 不原地修改。`manage_versioned_release.py prepare`
只在新的 `STAGING` release 中补齐所选契约版本所需记录；模型 key 仍只存在于
LLM Gateway。

为在正式激活前执行解释或只读查询质量证据，`cmd/llm-gateway` 支持默认关闭的
独立评测放行策略。普通启动不配置策略时仍拒绝全部 `STAGING` 调用。

- 单会话报告解释评测继续支持
  `evaluation-release-id`、`evaluation-principal-id`、`evaluation-session-id`
  与正数 `evaluation-max-provider-attempts`，角色固定为 `report_explain`。
- 多会话批次评测使用 `evaluation-policy-file`，JSON 显式列出 `release_id`、
  `principal_id`、`session_ids`、`roles` 和 `max_provider_attempts`；策略文件不能
  与单会话参数混用。

两种模式均只放行精确 release、精确评测主体和绑定身份；批次模式还必须同时命中
会话集合和角色集合。评测模式将单次逻辑调用限制为 1 次 provider attempt，并在
预算事务锁内按 release 与主体统计跨全部绑定会话和角色的 `llm_provider_attempt`
总数，达到硬上限后在任何 provider 调用前拒绝。
