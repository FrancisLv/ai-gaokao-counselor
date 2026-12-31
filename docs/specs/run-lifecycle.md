# Run Lifecycle Runtime Contract

| 项 | 内容 |
| --- | --- |
| 版本 | v1.1 |
| 状态 | 已确认；作为 M2 实现基线；持久化 Agent 执行扩展待实施 |
| 上游 | [PRD v1.3 §5.2、§6.2、§8.2、§13](../prd.md)、[GLOSSARY.md](../../GLOSSARY.md) |
| 关联 | [ADR-0002](../adr/0002-langgraph-official-postgres-saver.md)、[ADR-0135](../adr/0135-durable-agent-execution-and-tool-idempotency.md)、[ADR-0136](../adr/0136-opentelemetry-runtime-observability.md)、[Profile Contract](./profile-contract.md)、[Durable Agent Execution Contract](./durable-agent-execution.md)、[Runtime Observability Contract](./runtime-observability.md) |

## 1. Module

`RunLifecycle` 是一个深模块：对外暴露运行命令、事件读取与对话历史操作，内部隐藏状态机、租约、幂等、事件序号、中断消费、检查点关联和发布条件。

worker 的正式发布使用内部命令 `PublishFormalResult`。它不是新增客户端入口：
调用方只提交绑定当前 run 的 `EvidencePackage`，`RunLifecycle` 通过唯一
`VerifyPackage` seam 取得报告后决定发布或失败，不能自行声明报告已通过。发布前还必须
复核本 run 的不可变资格/配置 artifact；调用方提交的资格摘要不能作为通过依据。

```text
SubmitRun(command)  -> RunReceipt
ResumeRun(command)  -> RunReceipt
WatchRun(query)     -> stream<RunEvent>
GetRun(query)       -> RunView
CancelRun(command)  -> RunReceipt
ListSessions(query) -> tuple<ChatSessionSummary>
GetSession(query)   -> ChatSessionView
SubmitConversationMessage(command) -> ConversationSubmission
```

这个 seam 是 caller 和测试共同使用的接口。Gateway、worker 和测试不得绕过它直接修改 run 状态。

LangGraph checkpointer 是内部 adapter：

- `langgraph-checkpoint-postgres` 保存图进度；
- `plan_checkpoint` 只保存业务审计快照；
- 外部调用方永远不接触框架 checkpoint ID。

## 2. 身份与实体

```text
Principal
  principal_id: trusted identity

Session
  session_id: UUID
  principal_id
  title
  created_at

ChatMessage
  message_id: UUID
  session_id
  run_id: UUID | null
  role: USER | ASSISTANT | SYSTEM
  kind: TEXT | PROGRESS | RESULT | ERROR
  content
  metadata
  created_at

Run
  run_id: UUID
  session_id
  principal_id
  parent_result_version: string | null
  task_kind: GENERATE_PLAN | POLICY_QA | EXPLAIN_RESULT | REVISE_PLAN
  state
  stage
  terminal_reason: string | null
  state_version: int64
  working_profile_version: string | null
  confirmed_profile_version: string | null
  release_id: string
  agent_execution_mode: DURABLE | null
  lease_owner: string | null
  lease_epoch: int64
  lease_expires_at: RFC3339 UTC | null
  active_execution_remaining_ms: int64
  cancel_requested_at: RFC3339 UTC | null
  result_version: string | null
  result_kind: ALGORITHM_PREVIEW | V1_DEMO | V1_FORMAL | null
  created_at / updated_at
```

约束：

- `principal_id` 只来自可信认证上下文，不接受请求正文自称。
- `session_id` 是容器，不是恢复幂等键。
- 一个 session 可有多个 run；修订和新生成都创建新 run。
- 用户可见消息保存在 `chat_message`；`run_event` 仍是执行审计事件，两者不能互相冒充。
- 历史列表与详情只按可信 `principal_id` 读取；消息正文不进入 gateway 业务裁决。
- `state_version` 每次对外可见状态变化递增，用于乐观并发控制。
- `lease_epoch` 每次 worker 取得执行权递增；旧 epoch 不得提交状态、事件或结果。
- `release_id` 在 `SubmitRun` 时绑定当前有效 release；绑定后不可变。范围变化必须创建新 run。
  active release 优先取 `runtime_release_operation` 最新的 `ACTIVATE/ROLLBACK` 目标；
  没有任何操作记录时才兼容回退到原“最新 PUBLISHED”选择。所选目标必须仍为
  `PUBLISHED` 且未撤销，否则失败关闭。
- `result_version` 属于 run，发布后不可变。
- `agent_execution_mode=DURABLE` 只用于新创建的 `POLICY_QA` / `EXPLAIN_RESULT`
  run；历史 run 保持 `null` 并继续旧临时执行路径。
- LLM 预算作用域固定为 `principal_id + session_id`；创建新 run、修订或重试都不重置额度。

## 3. 状态机

公开状态：

```text
QUEUED | RUNNING | WAITING_HITL | EXPIRED | SUCCEEDED | FAILED | CANCELLED
```

`EXPIRED / SUCCEEDED / FAILED / CANCELLED` 是终态，不可恢复。

| 当前状态 | 事件 | 新状态 | 原子副作用 |
| --- | --- | --- | --- |
| 无 | `SubmitRun` | `QUEUED` | 创建 session（如需）、run、receipt、初始事件 |
| `QUEUED` | worker claim | `RUNNING` | 写 lease_owner、递增 lease_epoch、写开始事件 |
| `RUNNING` | 创建人工中断 | `WAITING_HITL` | 先保存 checkpoint，再创建 interrupt 和 interrupt 事件 |
| `WAITING_HITL` | 合法 `ResumeRun` | `QUEUED` | 消费 interrupt、保存回答命令、写恢复事件 |
| `WAITING_HITL` | 30 分钟到期 | `EXPIRED` | 关闭 interrupt，写终态事件 |
| `RUNNING` | 验证并发布成功 | `SUCCEEDED` | 保存不可变结果、验证摘要和 result 事件 |
| `RUNNING` | 不可恢复失败 | `FAILED` | 写 terminal_reason 和 error 事件 |
| `QUEUED / WAITING_HITL` | 合法取消 | `CANCELLED` | 关闭 interrupt，写终态事件 |
| `RUNNING` | 取消请求 | 保持 `RUNNING` | 写 `cancel_requested_at`；worker 在安全检查点转 CANCELLED |

并发规则：

- 所有状态提交使用 `WHERE run_id = ? AND state_version = expected`。
- 发布与取消竞争时，只有一个条件提交成功。
- 若发布先提交，后到取消返回 `RUN_ALREADY_TERMINAL`；若取消先提交，worker 不得发布结果。
- RUNNING 期间租约过期时，新 worker 可递增 `lease_epoch` 接管，旧 worker 的后续写必须失败。

## 4. 运行时间

- `active_execution_remaining_ms` 初始为 600000，即主动执行 10 分钟。
- 只有 RUNNING 且由当前 lease epoch 执行的耗时计入此额度。
- WAITING_HITL 不消耗主动执行额度。
- 单次模型调用不超过 30000ms，也不得超过剩余执行额度。
- 单次人工中断等待 30 分钟；每个 run 同时最多一个 `OPEN` interrupt。
- 达到主动执行上限转 `FAILED / EXECUTION_TIMEOUT`。

## 4.1 持久化 Agent 执行

`POLICY_QA` 与 `EXPLAIN_RESULT` 的持久化执行规则以
[Durable Agent Execution Contract](./durable-agent-execution.md) 为准：

- 每次 Agent 执行由 `run_agent_execution` 持有独立身份、稳定 `result_version`
  和独立 checkpoint thread，不与画像图共享 `thread_id=run_id`；
- 官方 `langgraph-checkpoint-postgres` 仍负责图 checkpoint，但所有 Agent
  checkpoint 写入必须经过 run lease fencing；
- 工具调用由 `run_tool_operation` 记录稳定幂等键与终态结果，恢复时复用已完成
  结果；
- worker 接管、取消或 release 撤销后，旧 lease epoch 不得推进 checkpoint、
  工具状态、事件或最终结果；
- Agent 执行完成后只在图外同一业务事务发布 `run_result`、消息和 handoff；
- 不向客户端暴露 Agent execution ID、checkpoint ID 或 checkpoint thread。

## 5. 接口契约

### 5.1 SubmitRun

```text
SubmitRunCommand
  principal_id: from trusted context
  session_id: UUID | null
  task_kind
  input: TextInput | StructuredProfileInput | ResultReferenceInput
  idempotency_key: string

RunReceipt
  accepted: bool
  reason: string | null
  run_id
  session_id
  state
  stage
  state_version
  first_event_seq
  replayed: bool
```

规则：

- `accepted=true` 只表示持久受理，不表示图已运行或方案已完成。
- 未传 session 时创建新 session。
- 传入 session 时必须校验 principal 所有权。
- `GENERATE_PLAN / REVISE_PLAN` 最终必须产生已确认 Profile；`POLICY_QA` 只能要求问题所需范围；`EXPLAIN_RESULT` 必须绑定父 result。

### 5.2 ResumeRun

```text
ResumeRunCommand
  principal_id: from trusted context
  run_id
  interrupt_id
  expected_state_version
  profile_version: required for ConfirmProfile
  answer:
    AnswerFields | ConfirmProfile | RejectOrEditProfile | DeclineFields
  idempotency_key
```

规则：

- interrupt 必须属于该 run，状态必须为 `OPEN` 且未过期。
- `expected_state_version` 必须匹配。
- 同一 interrupt 只能被一个命令消费。
- 命令成功后 run 转为 `QUEUED`，由 worker 在 checkpoint 上应用一次回答。
- Resume 不等待图执行完成。

### 5.3 WatchRun

```text
WatchRunQuery
  principal_id
  run_id
  after_event_seq: int64
```

事件：

```text
RunEvent
  run_id
  event_seq: int64
  type: STATE_CHANGED | PROGRESS | INTERRUPT | RESULT | ERROR
  stage
  state_version
  occurred_at
  payload_version
  payload
```

规则：

- `event_seq` 在 run 内严格递增且无空洞。
- 先持久化事件，再通知订阅者。
- SSE heartbeat 不是业务事件，不占 `event_seq`。
- 业务事件保留 7 天；游标早于窗口返回 `EVENT_CURSOR_EXPIRED`，客户端应调用 `GetRun`。
- WatchRun 不推进图。

### 5.4 GetRun

```text
RunView
  run_id / session_id / task_kind
  state / stage / terminal_reason
  state_version
  release_id
  confirmed_profile_version
  active_execution_remaining_ms
  cancel_requested_at: RFC3339 UTC | null
  current_interrupt: InterruptView | null
  result: { result_version, result_kind } | null
  created_at / updated_at
  expires_at
```

`GetRun` 必须执行 principal 所有权校验。未完成 run 的结果引用为 null。
`state`、`state_version` 与 `current_interrupt` 必须来自同一数据库快照；不得返回
旧 run 状态配新 interrupt 的混合视图。状态与 interrupt 组合不一致时，调用方无法
安全构造 `ResumeRun`。

### 5.5 CancelRun

```text
CancelRunCommand
  principal_id
  run_id
  idempotency_key
```

- QUEUED / WAITING_HITL 直接转 CANCELLED。
- RUNNING 写 cancel 标志；当前 worker 在安全点停止并将 run 转 CANCELLED。
- 终态 run 返回 `accepted=false`、`reason=RUN_ALREADY_TERMINAL`，不改变终态。

## 6. Interrupt

```text
Interrupt
  interrupt_id: UUID
  run_id
  kind: INTAKE_ASK | PROFILE_CONFIRM | BACKFILL_ASK
  state: OPEN | CONSUMED | EXPIRED | CANCELLED
  question_key: stable key
  payload_version
  payload
  answer_schema_version
  created_at
  expires_at
  consumed_by_command_id
```

- 人类展示文案和字段 key 分离。
- `ConfirmProfile` 必须绑定 `profile_version`。
- 服务端不得根据自由文本猜测用户是在确认还是改分数字段。
- interrupt 必须“先有 durable checkpoint，后对外可见”。

### 6.1 报告后继续对话

- 解释类输入创建绑定父 `V1_FORMAL` 的 `EXPLAIN_RESULT` run；不重新计算候选、概率或排序。
- 新正式报告的候选分区冻结 `weighted-hit-v2` 返回的历史估计概率、估计可信度、
  概率依据、数据质量风险、策略分档门禁/依据及算法/参数版本，并通过 `GetRun` 的
  `FormalReportSection` 兼容新增字段返回。解释 Agent 只读取父报告中这些冻结事实，
  不读取当前算法配置。
- 旧报告保持原概率和原分档不变；缺少冻结分档依据时，解释明确说明
  “该报告未记录分档依据”，不得按当前阈值、可信度或门禁反推。
- 候选解析同时识别院校名称、院校代码和专业组编号；专业组支持 `203专业组`、
  `（203）专业组`、`专业组（203）` 等常见写法。同校多组时必须由用户给出的专业组
  编号唯一定位，仅写学校名且存在多组时继续失败关闭并澄清。
- “为什么某专业组属于冲/稳/保”由确定性代码生成完整回答骨架，必须包含结论、适用
  阈值、历史估计概率依据、可信度/数据质量、为什么不是相邻档和风险提示。骨架正文
  最多四条、约 150–250 字，同一事实只出现一次，通用风险声明只出现一次。
- 用户问“这份方案包含哪些院校专业组”时，由确定性代码按当前报告顺序遍历全部候选，
  直接返回数量、每个院校专业组名称与所属档位，不调用模型、不截断为前几个候选，
  也不复述方案生成方法或候选详情正文；回答后不得再次推荐同一个问题。
- 当概率达到保档门槛但有效历史年份不足时，必须说明“系统要求至少有 N 年有效历史
  相互参考，以降低单一年份波动”，不得压缩成未解释的“最低 N 年要求”，也不得表述
  为学校或考试院的录取政策；满足条件时同样说明已具备相互参考的有效历史年份。
- 模型只能引用骨架事实做有限中文组织；缺必填事实、重复事实、夹带自创原因、直接写
  数字/身份/分档结论、超过四条或正文长度越界时不得发布，回退到完整确定性骨架而非
  泛化降级文案。
- 同一 session 的连续解释追问只携带同父 `result_version` 的最近四条问答和上一轮明确引用的
  候选/证据标识；不从历史消息无限拼接完整工具结果、完整报告 JSON 或跨 session 记忆。
  “它 / 这所学校 / 该专业组”只由确定性代码绑定到上一轮唯一且仍在当前报告中的候选，
  无引用或多候选时直接澄清。可能含敏感资格信息的用户历史消息不发送给模型。
- 同一 session 同时只允许一个活跃 `EXPLAIN_RESULT` run；快速并发追问返回稳定提示，
  每个独立问题仍重新获得单次两轮/六次工具预算。
- `WAITING_HITL` 的 `READONLY_INQUIRY_CLARIFY` 不表示模型正在生成：用户发送
  “203专业组”等候选短答复时恢复原解释 run；用户发送包含完整新问题的消息时，
  取消已失效的候选澄清并创建新的 `EXPLAIN_RESULT` run。只有 `QUEUED` 或
  `RUNNING` 的解释任务继续触发“正在生成”的并发保护。
- 报告解释和独立政策问答每次实际工具调用只向现有 `run_event` 追加脱敏
  `PROGRESS` 轨迹：`agent-trajectory-v1` 步骤号、动作、决策轮次、工具名、候选标识、
  参数摘要/引用、状态、耗时、证据 ID、输出引用、恢复关系和稳定错误码。真实用户
  查询文本只保存带版本密钥的 HMAC，不在事件中保存原文；合成评测可按公开数据集
  摘要。评估轨迹时拆分语义摘要和执行摘要，不记录完整 Prompt、原文摘录、健康明细
  或模型思维链。
  服务端结果、评测和审计继续保留 `degraded` / `degradation_reason`；面向用户的解释卡
  不展示内部降级标识或原因码，只展示通用阶段进度以及用户能理解的内容限制、证据不足
  或适用范围说明。
- 面向用户的报告解释响应不填充 `citations`、顶层/分块 `fact_refs` 和
  `evidence_ids`，前端也不展示“证据来源”清单；完整原始数据继续保留在服务端持久化
  结果、校验门禁与后续追问上下文中。普通报告卡、完整报告页和导出 PDF 不展示
  “查看分档依据”或“查看概率与分档依据”，也不向用户展开原始概率、命中强度、
  时效权重、映射置信度、门禁代码及算法/参数版本；用户报告只展示历史估计概率、
  估计可信度、所属档位、用户能理解的数据限制和风险提示。完整依据仍保留在服务端，
  用于解释、复算与内部审计；旧报告不在报告界面补写“未记录分档依据”，对话中询问
  分档原因时仍按历史报告缺少冻结依据回答。
- 正式报告首次发布时，服务端在结果消息的 `metadata.initial_followups` 中生成初始
  提问示例，由报告卡在“你可以继续问我”下展示，并固定放在冲稳保候选项、风险提示
  和完整报告入口之后；用户读完报告内容后再决定是否继续提问。点击只填入输入框，
  用户发送后仍走同一 `EXPLAIN_RESULT` 流程。初始示例优先给出首个候选的
  “录取风险是什么？”，再按目标 release 的政策覆盖选择“有哪些资格限制？”，
  无政策覆盖且有明确档位时选择“为什么……属于……档？”，最后给出“这份方案包含
  哪些院校专业组？”。不再推荐无法给出候选级结论的“这份方案最重要的风险提示是
  什么？”，也不在待核验数据尚无稳定写入和确定性回答前推荐“有哪些待核验数据？”。
  初始示例属于可重建的聊天消息元数据，不写入不可变报告结果，也不触发模型调用或
  修改任何候选、概率与档位。
- 报告解释完成后的推荐追问由服务端按当前报告、候选解析结果、本会话已问问题和
  可回答能力白名单生成，
  不直接展示模型自由生成的 `suggested_followups`。只有 `ANSWERED` 且未降级、上下文
  明确且具备对应数据或政策覆盖时才生成，默认 2–3 条，无合格项则隐藏；候选级追问
  使用完整院校专业组标签，已问过的内容不重复。只有用户问题确实包含方案修改意图时，
  才通过 `suggested_actions` 返回带 `handoff_id` 的 `HANDOFF_REVISE_PLAN`
  “确认调整方案”；普通只读解释不附加通用“调整当前方案”按钮，也不伪装成推荐追问。
  方案级回答后的推荐只使用已确认可稳定回答
  的候选风险与院校专业组清单，不用通用免责声明或尚未落地的数据能力凑数量。
- 模型输出 SQL、保证录取、直接资格结论、候选身份/关键数字或越界改写排序、概率、档位时
  一律拒绝正常发布，改为确定性降级解释或证据不足结果；工具计划非法、重复或超预算时
  不调用回答模型。
- `MODEL_OUTPUT_CONTAINS_DIGITS` 首次出现时先做确定性事实回绑：逐一把模型直接
  写出的数字片段与当前事实包按规范化上下文匹配，只有唯一且上下文有明确优势的原子
  事实才允许替换为 `[[fact:<fact_id>]]`。`report.candidate_index` 是重复汇总多个
  候选身份的复合视图，不参与直接数字回绑，避免与当前候选身份形成假歧义。
- 无法唯一回绑的未知、歧义或跨事实数字不得猜测；此时携带具体违规数字片段，以新的
  `answer:retry:1` 逻辑调用 ID 自动重试一次，要求只使用事实占位符；第二次仍违规
  才进入确定性降级。自动回绑后若暴露其他结构错误，保留原始语义文本供既有受控政策
  事实恢复再次校验，不关闭数字门禁，也不把数字格式错误伪装成供应商重试。
- 对 `report-explain-v3` 下已精确解析到单个候选的“录取风险/滑档风险”问题，由确定性
  代码直接基于该候选的估计可信度、历史年份、分档门禁、资格摘要和风险提示组织聚焦回答，
  不调用回答模型；通用降级路径同样必须按院校专业组精确限定候选，不得带入同校其他
  专业组。
- v3 候选解释事实中的 `risk` 提供录取风险摘要；v1/v2 仍保持旧的专项资格提醒语义，
  避免静默改写历史契约行为。
- 50 条版本化报告解释评测集、硬门禁、不可变 EvalRun 与真实模型/模型替身边界见
  [Report Explanation Evaluation Contract](./report-explain-evaluation.md)。
- 旧父结果被新正式结果替代、父结果转为 `STALE` 或 release 撤销时，新追问失败关闭；
  历史解释卡保留可追溯正文，但明确标记为非当前结论。
- 省份、城市、专业、学校层次、院校排除、风险偏好等筛选变化创建 `REVISE_PLAN` run，并记录
  `parent_result_version`。
- 专业表达分为软兴趣与硬限定：“想学 / 喜欢 / 感兴趣”只写
  `preferences.major_interests`；“只看 / 仅限 / 必须”才写
  `preferences.required_major_names`。相关专业扩围必须由用户明确接受，不能从
  “物理学”静默扩展为应用物理学等名称。
- 明确否定表达（如“不想去北京”“不想学物理学专业”）直接形成画像 patch，不先追问
  解释或重做；问号、语气词不能覆盖明确筛选语义。
- 精确专业排除与专业关键词排除是不同字段；用户指定“物理学专业”时不能误伤名称相近
  或包含该词的其它专业。
- 修订沿用同一 session，旧结果不可变；新结果必须重新确认画像并走完整资格、算法、
  Verifier 与正式发布门禁。
- 意图采用确定性规则优先；无法可靠区分时可调用受限 LLM 分类器输出
  `EXPLAIN_RESULT / REVISE_PLAN / CLARIFY` 和结构化 patch。LLM 不可用、输出越界或
  服务端校验失败时返回澄清消息，不猜测为修订或解释。
- deterministic 产生零变化 patch 后仍进入一次 LLM 兜底；意图模型只收到当前风险偏好和
  冲/稳/保数量摘要。“增加几个冲”映射为偏冲刺，不生成任意数量。
- 天气、编程、娱乐等无关问题返回 `off_topic`；其他省份、年份、考研、留学、艺术体育
  等返回 `out_of_scope`。两者只写对话历史，不创建 run、不改变画像或报告。
- 自伤、自杀、现实人身危险等输入返回 `safety_support`，不调用普通意图分类。
- “北方”“南方”“华南”等大区表达进入 `SELECT_PROVINCES` 结构化澄清；首次画像
  在 `INTAKE_ASK` 中断中等待，报告后不创建 `REVISE_PLAN`。用户确认具体省份后才写
  `required_provinces / excluded_provinces`；未解决原因固定为
  `MACRO_REGION_SCOPE_UNRESOLVED`，只有明确取消限制才可继续。
- 首次生成允许目标档候选不足并以结构化告警发布；已有报告后的明确增档修订若目标档
  实际数量未增加，以 `TARGET_ALLOCATION_UNSATISFIED` 终止且不发布新版。
- 用户调整拟填院校专业组、专业组顺序或组内拟填专业时，不创建 `REVISE_PLAN`；系统保存独立
  `wishlist_draft_version`，绑定父 `result_version + release_id`。草稿保存 1–45 个正式报告
  候选组的非空子集（可等于全集），并保留用户组顺序；正式报告、候选身份、组级概率和专业级概率保持不变。
- 专业组集合或顺序变化后，RunLifecycle 调用 algo `SummarizeWishlistDraft`，仅用草稿保留组的
  已验证概率和效用重算组数、冲稳保数量、稳拿保底、滑档率与期望满意度。风险不足允许保存并告警，
  不自动补回已移出的组。
- 报告页保存前先调用 `PreviewWishlistDraftRisk`，该调用只计算风险、不创建草稿版本。稳拿保底
  不足或估算滑档率达到高风险阈值时，必须展示风险摘要并由用户显式确认后才调用保存；用户可返回
  调整。保存成功后同一风险摘要随新草稿版本持久化。
- 草稿显式保存并携带 expected version：首次创建为 0，后续版本不匹配返回
  `DRAFT_VERSION_CONFLICT`；相同幂等键与相同内容重放返回原版本，不同内容返回
  `IDEMPOTENCY_CONFLICT`。
- 保存时要求推荐中的每个组均保留 1–6 个不重复、资格 PASS 且属于该 release 报考年
  计划的专业；空组、未知专业、不可填专业或超过 6 个均返回 `DRAFT_SELECTION_INVALID`。
- 旧版正式报告缺少结构化专业字段时返回 `REPORT_STRUCTURED_MAJORS_MISSING`，提示重新生成，
  不从报告正文正则猜测专业资格。
- LLM 调用失败不得阻断确定性推荐主流程。报告叙事失败退回
  `DETERMINISTIC_FALLBACK` 并在正式报告中记录原因；意图失败退回规则/澄清并在消息
  metadata 记录降级。模型输出不得冒充确定性事实。
- 对话消息默认保留 30 天；保留清理删除正文，principal 删除由 session 级联清理。

## 7. Idempotency 与 Receipt

幂等作用域：

```text
principal_id + operation + target_run_id(or session_id) + idempotency_key
```

保存内容：

```text
request_hash
response_receipt
created_at
expires_at
```

规则：

- 同 key、同 request_hash：返回原 receipt，`replayed=true`；不重复执行。
- 同 key、不同 request_hash：返回 `IDEMPOTENCY_CONFLICT`。
- 不同 key、同一已消费 interrupt：返回 `INTERRUPT_CONSUMED`。
- 命令回执保留 7 天。

## 8. Release 与 Profile 绑定

- Submit 时可以尚不知道省年科批，但必须绑定当前有效、不可变的 `release_id`；没有可用 release 时返回 `RELEASE_UNAVAILABLE`。
- 画像解析完成后，校验其省年科批是否被已绑定 release 支持；不支持时失败，不能换成另一个 release。
- 同一 run 内不得切换 release；release 更新或画像范围变化必须创建新 run。
- 每次 Resume 和发布前都校验 release 未撤销。
- 撤销时恢复命令返回 `RELEASE_REVOKED`；已运行 worker 不得继续发布。
- 算法节点只接受 `CONFIRMED` 的 `confirmed_profile_version`。
- 正式报告可注入 `role=report` 的受控叙事 adapter；其 prompt/schema 必须由
  LLMGateway 按当前 release 注册。叙事不得写候选、数值、顺序、资格或 EvidenceRef；
  越界输出 fail closed，超时/限流/不可用使用明确标注的确定性模板降级。

## 9. 持久化与原子性

至少需要以下逻辑记录：

| 记录 | 职责 |
| --- | --- |
| `run` | 生命周期、stage、版本、release、租约、结果引用 |
| `interrupt` | 当前和历史上的人工中断 |
| `command_receipt` | 写命令幂等回执 |
| `run_event` | 持久事件与单调 `event_seq` |
| `profile_revision` | 不可变画像版本 |
| `run_formal_gate_artifact` | EvaluateEligibility 结果、可信 release 配置、Verifier 版本与适用日期快照，insert-only |
| `result_version` | 已通过门禁的不可变结果引用 |
| `run_evidence_package` | `V1_FORMAL` 已剥离证据包正文与输入/发布摘要，insert-only |
| `run_verification_report` | `V1_FORMAL` 完整 `VerificationReport` 与摘要，insert-only |
| `run_result_state_event` | 发布结果后的 `ACTIVE / STALE` 独立追加状态 |
| `wishlist_draft_version` | 绑定正式结果的不可变拟填院校专业组草稿版本、用户组顺序、组内专业、算法风险摘要、幂等键与内容摘要；不属于正式推荐结果 |
| `data_retention_policy` | 版本化 7/30/180 天保留策略与 DELETE/DEIDENTIFY 动作 |
| `data_retention_sweep` / `data_retention_ledger` | 保留清理的非敏感审计、逐资源结果与行数 |
| `runtime_release_operation` | 概率算法/报告解释契约的不可变发布、切换与回滚记录，绑定操作人、版本和证据引用 |
| `run_agent_execution` | 一次 run 内单个持久化 Agent 执行的稳定身份、图/状态版本、结果版本、执行状态和恢复计数 |
| `run_tool_operation` | Agent 执行内一次逻辑工具操作的幂等键、请求摘要、效果类别、状态和可恢复结果 |

事务要求：

- 状态、事件和 outbox 在同一提交中写入，或通过可恢复事务 outbox 等价实现。
- 创建 interrupt 前，LangGraph checkpoint 必须已经持久化；若跨存储不能共事务，必须有幂等物化和恢复对账。
- 创建 Agent 执行前必须固化稳定 `result_version`；已有工具操作的执行不得在
  checkpoint 缺失、图/状态版本不兼容或输入摘要变化时静默从零重启。
- Agent 的 checkpoint、工具操作状态变化和最终业务发布必须校验当前
  `lease_owner + lease_epoch`；旧 epoch 的迟到提交全部失败关闭。
- Resume receipt、interrupt 消费和 QUEUED 状态必须原子提交。
- 结果发布必须同时校验 lease epoch、state_version、confirmed profile 和 release 有效性。
- 正式发布必须从 `run_formal_gate_artifact` 复核资格摘要、release manifest 配置、
  Verifier 版本和 `applicable_as_of`；缺失、摘要不一致或 artifact hash 冲突均 fail closed。
- release manifest 的 `runtime_config` 显式绑定概率算法版本、参数版本、v2 实际阈值
  参数和报告解释契约版本；缺少时按历史旧路径解析，存在但不完整、未知、参数漂移或
  与响应不一致时失败关闭。`weighted-hit-v1` 拒绝非空参数版本，旧路径也拒绝服务端
  返回 v2 或未知算法身份。
- `applicable_as_of` 固定取持久化 `run.created_at` 的日期，不取 worker 当前时钟；
  同一 run 在不同日期重建 artifact 时摘要必须稳定。
- `V1_FORMAL` 必须在同一事务写入结果、证据包、验证报告、`run.state=SUCCEEDED`、
  `result_version`、ACTIVE 状态和 RESULT 事件；数据库触发器拒绝重写正文。
- GET、Watch 与 RESULT 事件必须返回同一完整 `verification_report`，并原样返回
  `disclaimer / risk_notice / no_admission_guarantee`。
- 正式结果响应还以 additively added `report` 返回版本化、已通过门禁的确定性报告章节；
  报告中的候选身份、数值、单位和样本年份必须与已固化证据包一致。
- 可读报告的每个 section 返回 `citations`，至少包含 `evidence_id`、
  `content_sha256`、`release_id` 和可用的 source locator；当前算法产物未提供当前
  招生计划数时必须显式列入 `unverified_facts`，不得从历史录取人数推断。
- 同一 `result_version` 只能映射一份规范化输入摘要；重试重放原结果与事件，摘要冲突
  返回 `RESULT_VERSION_CONFLICT`。发布与取消竞争只有一个终态提交成功。
- Redis 仅作通知或可重建投影，不是权威状态。
- 保留清理只允许在显式 `app.retention_cleanup=on` 的事务中删除正式结果；普通业务
  写入仍不可改写。30 天后 run/session 保留去标识化 stub，不返回原用户私有数据。

## 10. 稳定错误码

| reason | 场景 |
| --- | --- |
| `RUN_NOT_FOUND` | run 不存在或不可见 |
| `RUN_FORBIDDEN` | principal 不拥有 session/run |
| `RUN_STATE_CONFLICT` | expected_state_version 不匹配 |
| `RUN_ALREADY_TERMINAL` | 对终态执行不允许的命令 |
| `INTERRUPT_NOT_FOUND` | interrupt 不属于该 run |
| `INTERRUPT_CONSUMED` | interrupt 已被其他命令消费 |
| `INTERRUPT_EXPIRED` | interrupt 已过期 |
| `IDEMPOTENCY_CONFLICT` | 同幂等键对应不同请求 |
| `RELEASE_REVOKED` | 绑定 release 已撤销 |
| `RELEASE_UNAVAILABLE` | Submit 时没有可绑定的有效 release |
| `RELEASE_RUNTIME_CONFIG_INVALID` | release manifest 的运行时版本配置不完整或不受支持 |
| `RELEASE_MISMATCH` | 正式证据包与 run 绑定的 release 不一致 |
| `FORMAL_GATE_ARTIFACT_MISSING` | 本 run 缺少权威资格/配置 artifact |
| `FORMAL_GATE_ARTIFACT_MISMATCH` | 权威 artifact hash 不一致 |
| `FORMAL_GATE_ARTIFACT_CONFLICT` | 同一 run 试图写入不同 artifact |
| `QUALIFICATION_ARTIFACT_MISMATCH` | 调用方资格摘要与权威资格产物不一致 |
| `APPLICABLE_DATE_MISMATCH` | package 与权威 artifact 的适用日期不一致 |
| `PROFILE_VERSION_MISMATCH` | 正式证据包与 run 的确认 Profile 不一致 |
| `RESULT_VERSION_CONFLICT` | `result_version` 已绑定不同输入摘要或其他 run |
| `DELETION_IN_PROGRESS` | principal 删除处理中，禁止私有读取与新命令 |
| `PRINCIPAL_DELETED` | principal 已完成删除，禁止私有读取与新命令 |
| `PROFILE_NOT_CONFIRMED` | 数据依赖节点尝试读取未确认画像 |
| `QUEUE_OVERLOADED` | 无可用执行容量 |
| `EVENT_CURSOR_EXPIRED` | Watch 游标超出保留窗口 |
| `RESTORE_IN_PROGRESS` | 备份恢复尚未完成删除 ledger/tombstone 重放，业务读取保持关闭 |
| `DEPENDENCY_UNAVAILABLE` | 下游不可用且无合法回放 |
| `CONSENT_REQUIRED` | 使用敏感资格字段但缺少当前有效同意 |
| `CONSENT_REVOKED` | 当前 policy 下的敏感数据同意已撤销 |
| `SENSITIVE_DATA_NOT_ALLOWED` | 敏感原文试图进入不允许的数据边界 |

## 11. Terminal Reason

`FAILED` 和 `EXPIRED` 必须携带稳定原因：

- `INCOMPLETE_PROFILE`
- `UNSUPPORTED_SCOPE`
- `NO_RELIABLE_DATA`
- `RULE_COVERAGE_BLOCKED`
- `VALIDATION_FAILED`
- `BUDGET_EXHAUSTED`
- `EXECUTION_TIMEOUT`
- `HITL_TIMEOUT`
- `RELEASE_REVOKED`
- `DEPENDENCY_UNAVAILABLE`
- `CONSENT_REQUIRED`
- `CONSENT_REVOKED`
- `SENSITIVE_DATA_NOT_ALLOWED`
- `INTERNAL_ERROR`

`CANCELLED` 固定原因 `CANCELLED_BY_USER`。原因写入 `terminal_reason`，不得只存在于日志。

## 12. 验收测试

| ID | 场景 | 期望 |
| --- | --- | --- |
| RL-01 | 两次 Submit 使用同 key 和同内容 | 返回同一 receipt，`replayed=true` |
| RL-02 | 同 key 不同 user_text | `IDEMPOTENCY_CONFLICT` |
| RL-03 | 双击同一确认 | 只消费一次 interrupt，第二次返回原 receipt |
| RL-04 | 两标签页提交不同回答 | 一个成功，另一个 `INTERRUPT_CONSUMED` |
| RL-05 | interrupt 可见前进程崩溃 | 不出现对外 OPEN 但无 checkpoint 的 interrupt |
| RL-06 | 回答受理后 worker 崩溃 | 接管 worker 只应用一次回答 |
| RL-07 | 旧 lease epoch 迟到提交 | 提交被拒绝，不覆盖新 worker |
| RL-08 | gateway 重启后重新订阅 | run 继续执行，可从 event_seq 补发 |
| RL-09 | 同一 run 并发发布与取消 | 仅一个终态提交成功 |
| RL-10 | 事件游标超过 7 天 | `EVENT_CURSOR_EXPIRED`，GetRun 仍可读 |
| RL-11 | Resume 时 release 已撤销 | `RELEASE_REVOKED`，不推进 |
| RL-12 | 主动执行累计超 10 分钟 | `FAILED / EXECUTION_TIMEOUT`，人工等待不计入 |
| RL-13 | 未确认画像传给算法 | `PROFILE_NOT_CONFIRMED` |
| RL-14 | 非所有者查询、订阅、恢复、取消 | 全部拒绝且不泄露画像 |
| RL-15 | 同一 session 连续创建多个修订 run | 预算跨 run 累计；新 run 或重试不重置额度 |
| RL-16 | 无可用 release 时 SubmitRun | `RELEASE_UNAVAILABLE`，不创建 run |
| RL-17 | 运行期间发布新 release | 当前 run 继续使用原 release，不混读 |
| RL-18 | 持久化 Agent 工具完成后、checkpoint 前 worker 崩溃 | 新 worker 复用工具终态结果，不重复执行 |
| RL-19 | Agent 模型返回后、checkpoint 前 worker 崩溃 | 使用同一 `logical_call_id` 复用模型结果，不重复计费 |
| RL-20 | 旧 worker 在新 lease 接管后迟到写状态 | checkpoint、工具结果和最终发布全部被 fencing 拒绝 |
| RL-21 | Agent 最终 checkpoint 已提交但业务发布前崩溃 | 只重放发布事务，不重新执行 Agent |
| RL-22 | Agent 执行期间用户取消或 release 撤销 | 取消/撤销优先，已完成 checkpoint 不发布为用户结果 |

## 13. 非目标

- 不在本规格定义业务节点内部的算法；
- 不在本规格定义 LLM 预算预占和供应商重试；
- 不在本规格定义 SSE HTTP 细节、网关鉴权协议和前端重连实现；
- 不把 LangGraph checkpoint 编号暴露给客户端。
