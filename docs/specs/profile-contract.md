# Profile Runtime Contract

| 项 | 内容 |
| --- | --- |
| 版本 | v1.0 |
| 状态 | 待确认；确认后作为 M1/M2 实现基线 |
| 上游 | [PRD v1.3 §4、§6.1、§13](../prd.md)、[GLOSSARY.md](../../GLOSSARY.md) |
| 关联 | [Run Lifecycle Contract](./run-lifecycle.md)、[algo.proto](../../api/algo/v1/algo.proto) |

## 1. 目标与边界

本规格定义一个考生画像如何被创建、补全、校验、确认、版本化和映射为算法输入。

它保证：

- LLM 不能决定画像是否完整；
- 用户修改分数等字段后，旧画像及下游产物不会被悄悄复用；
- `UNKNOWN / DECLINED` 不会被当成满足条件；
- Profile 到 `EstimateProbRequest` 的字段转换只有一个确定入口。

不在本规格内：

- 认证和用户数据删除；
- 候选级资格规则；
- LLM prompt 与追问文案；
- run 生命周期和 interrupt 状态。

## 2. 核心不变量

1. **Profile revision 不可变。** 每次字段变化创建新 revision，已确认 revision 不原地修改。
2. **服务端生成版本。** `profile_version` 和 `revision_no` 由服务端生成，客户端不能指定。
3. **确认绑定具体版本。** `PROFILE_CONFIRM` 只对指定 `profile_version` 生效。
4. **下游只消费确认版本。** `EstimateProb` 及后续规则、证据和报告不得读取 `DRAFT`。
5. **全局必需字段不可用 UNKNOWN / DECLINED 代替。** 无法补齐时结束为 `INCOMPLETE_PROFILE`，不能进入个性化推荐。
6. **条件字段只在规则需要时阻断。** 未被当前候选规则要求的缺失条件字段不产生额外追问。
7. **算法推导值不覆盖用户事实。** `rank`、`percentile`、`batch_control_line` 只能以 `DERIVED` 状态写入。
8. **字段名唯一。** V1 使用 `application_year`、`category`、`score`；禁止继续使用 `track`、`score_or_rank`。

## 3. Runtime 数据结构

```text
ProfileRevision
  profile_version: opaque string        # UUID，服务端生成
  session_id: UUID
  revision_no: int64                    # session 内单调递增
  based_on: string | null               # 上一 profile_version
  lifecycle: DRAFT | CONFIRMED | SUPERSEDED
  fields: map<field_key, ProfileField>
  created_at: RFC3339 UTC
  confirmed_at: RFC3339 UTC | null

ProfileField<T>
  state: PROVIDED | UNKNOWN | DECLINED | DERIVED | DEFAULT
  source: USER_TEXT | USER_FORM | ALGORITHM | SYSTEM_DEFAULT
  value: T | null
```

约束：

- `ProfileField.value != null` 当且仅当 `state` 为 `PROVIDED / DERIVED / DEFAULT`。
- 字段 key 不存在表示服务端从未采集该字段；`UNKNOWN` 和 `DECLINED` 是用户明确表达。
- revision 的 `fields`、`based_on`、`session_id` 和 `revision_no` 创建后不可修改。
- `CONFIRMED` revision 只能变为 `SUPERSEDED`；内容仍保持不变。

## 4. 字段目录

### 4.1 全局必需

| field_key | 类型 | 规则 |
| --- | --- | --- |
| `province` | string | V1 仅允许 `湖南` |
| `application_year` | int32 | 必须由 release 清单声明为支持 |
| `category` | string | `物理类` 或 `历史类` |
| `batch` | string | V1 仅允许 `本科批`；缺失时写 `DEFAULT`，确认后生效 |
| `score` | int32 | `0 <= score <= 750`；V1 只接受分数，不接受 rank-only |
| `subjects` | list<string> | 恰好 3 门且互不重复；首选必须与 `category` 一致，再选恰好 2 门 |

选科合法值：

- 首选：`物理`、`历史`；
- 再选：`化学`、`生物`、`政治`、`地理`。

例如：

- `物理类 + ["物理","化学","生物"]` 合法；
- `历史类 + ["历史","政治","地理"]` 合法；
- 重复科目、只有 2 门、首选与科类不一致均返回 `PROFILE_INVALID_VALUE`。

### 4.2 可推导字段

| field_key | 类型 | 产生方式 |
| --- | --- | --- |
| `rank` | int32 | `RankConvert` 或算法内部换算后写回 |
| `percentile` | double | `rank / total_count` |
| `batch_control_line` | int32 | 当前 release 对应一分一段表 |

这些字段只能由 `ALGORITHM` 写入，且不得作为用户必须回答的问题。

### 4.3 条件事实

条件事实使用稳定 field key，后续规则只能引用这里声明或由新版本 spec 扩展的 key。

| field_key | 类型 | 说明 |
| --- | --- | --- |
| `physical_exam.color_vision` | `NORMAL / COLOR_WEAK / COLOR_BLIND` | 色觉结论 |
| `single_subject_scores.<subject>` | int32 | 单科成绩；范围由规则 spec 校验 |
| `foreign_language` | string | 外语语种 |
| `gender` | `MALE / FEMALE` | 用户可拒绝，拒绝值记录为 `DECLINED` |
| `graduate_status` | `FRESH / PREVIOUS` | 应届或往届 |
| `household_province` | string | 户籍省份，用于专项计划资格 |
| `school_registration_province` | string | 学籍省份，用于专项计划资格 |

条件字段规则：

- 未被任何当前候选规则要求时可以缺失；
- 规则要求但字段缺失、为 `UNKNOWN` 或 `DECLINED` 时，该规则结果为 `UNKNOWN`；
- 条件字段缺失不得被解释为“无要求”或“满足要求”。

### 4.4 可选偏好

| field_key | 类型 | 缺省行为 |
| --- | --- | --- |
| `preferences.risk_appetite` | `conservative / balanced / aggressive` | 不阻断；算法使用自身默认值，并标记来源为系统默认 |
| `preferences.preferred_cities` | list<string> | 空列表 |
| `preferences.major_interests` | list<string> | 受控本科专业名称或用户明确确认的相关专业名称；空列表 |
| `preferences.required_major_names` | list<string> | 仅由“只看 / 仅限 / 必须”产生；按当前计划专业名称精确包含 |
| `preferences.priority_dims` | subset of `tier / major / location / strength` | 空列表 |
| `preferences.preferred_tiers` | subset of `985 / 211 / 双一流` | 空列表 |
| `preferences.max_tuition_cny_per_year` | decimal >= 0 | 空；**当前 algo proto 尚无此字段，V1 不得声称已执行学费过滤** |

可选偏好缺失不改变“画像是否可用”，只影响确定性默认值或后续排序。不得再使用无法量化的“低置信”概念替代字段状态。

确定性默认值：

- `risk_appetite=balanced`；
- `preferred_cities=[]`；
- `major_interests=[]`；
- `required_major_names=[]`；
- `priority_dims=[]`，由 algo 配置的 `DefaultWeights` 决定效用权重；
- `preferred_tiers=[]`；
- `max_tuition_cny_per_year=null`。

## 5. 确定性校验

```text
Validate(profile_version, release_scope) -> ProfileValidationReport
```

`ProfileValidationReport`：

```text
readiness: READY_FOR_CONFIRMATION | NEEDS_INPUT | UNSUPPORTED | CONFIRMED
findings:
  - code
  - field_keys
  - blocking: bool
    message_key: stable i18n key
```

校验顺序固定：

1. 校验 revision 存在且属于当前 session。
2. 校验全局字段状态和值。
3. 校验 province / year / category / batch 是否被 release 支持。
4. 校验选科组合。
5. 校验可选偏好值。
6. 返回排序稳定的 findings。

稳定错误码：

| code | blocking | 含义 |
| --- | --- | --- |
| `PROFILE_REQUIRED_MISSING` | 是 | 全局必需字段不存在或状态为 UNKNOWN/DECLINED |
| `PROFILE_INVALID_VALUE` | 是 | 类型、范围或枚举非法 |
| `PROFILE_UNSUPPORTED_SCOPE` | 是 | 省 / 年 / 科 / 批不在当前 release 支持范围 |
| `PROFILE_UNSUPPORTED_INPUT` | 是 | 仅提供位次或其它 V1 未支持输入 |
| `PROFILE_OPTIONAL_IGNORED` | 否 | 偏好已采集但当前算法不消费 |
| `PROFILE_CONDITIONAL_NOT_READY` | 条件性 | 条件字段缺失或不确定，仅供规则层使用 |

`READY_FOR_CONFIRMATION` 只说明画像可供用户确认，不代表候选资格已通过。

## 6. 修改与确认

### 6.1 修改

- 修改只能作用于 `DRAFT` revision；
- 每次修改产生新 `profile_version` 和递增的 `revision_no`；
- 已确认版本收到修改请求时，必须由新 run 创建基于旧版本的新 draft；
- 修改请求携带作为修改基础的 `base_profile_version`；只有当前 session 的最新 `DRAFT` 能作为 base，否则返回 `PROFILE_VERSION_CONFLICT`。

### 6.2 确认

- 只有 `Validate` 返回 `READY_FOR_CONFIRMATION` 的 draft 能确认；
- 确认记录包含 `profile_version`、`confirmed_at`、`principal_id`；
- 确认后 `confirmed_profile_version` 才能传给算法；
- 确认期间生成新版本时，旧确认命令返回 `PROFILE_VERSION_CONFLICT`；
- 画像任一字段变化都会使旧候选、规则、证据、优化和报告失效；V1 不在同一 run 内复用。

## 7. Module Interface

Profile 是一个深模块。调用方只通过以下接口使用它：

```text
CreateDraft(session_id, base_profile_version?) -> ProfileRevision
ApplyPatch(session_id, base_profile_version, patch, idempotency_key)
    -> ProfileRevision
Validate(profile_version, release_scope) -> ProfileValidationReport
Confirm(profile_version, actor) -> ConfirmedProfile
ToAlgoInput(confirmed_profile_version) -> EstimateProbInput
```

隐藏在本模块内部：

- revision 编号和版本冲突；
- 字段 merge 与 source 优先级；
- 选科规范化；
- release 支持范围校验；
- 修改后的 draft 复制；
- 错误排序和 Message key。

`Confirm` 和 `ApplyPatch` 是唯一外部写操作；读取其他模块时只能使用不可变 revision。

## 8. 算法映射

`ToAlgoInput` 是 Profile 到现有 `EstimateProbRequest` 的唯一适配器。

| Profile | algo |
| --- | --- |
| `province` | `province` |
| `application_year` | `year` 的十进制字符串 |
| `category` | `category` |
| `batch` | `batch` |
| `score` | `score` |
| `subjects` | `subjects` |
| `preferences.risk_appetite` | `profile.risk_appetite` |
| `preferences.priority_dims` | `profile.priority_dims` |
| `preferences.major_interests` | `profile.interests` |
| `preferences.required_major_names` | `profile.required_major_names` |
| `preferences.preferred_cities` | `profile.preferred_cities` |
| `preferences.preferred_tiers` | `profile.preferred_tiers` |
| `preferences.max_tuition_cny_per_year` | 暂无映射 |

映射失败必须返回稳定错误，不允许产生零值请求。

## 9. 验收测试

| ID | 场景 | 期望 |
| --- | --- | --- |
| PC-01 | 完整湖南物理类画像 | `READY_FOR_CONFIRMATION`，映射字段一致 |
| PC-02 | 缺 `application_year` | `PROFILE_REQUIRED_MISSING` |
| PC-03 | 只给位次 | `PROFILE_UNSUPPORTED_INPUT`，不反推分数 |
| PC-04 | 选科只有两门或科类不一致 | `PROFILE_INVALID_VALUE` |
| PC-05 | 未给 batch | 生成 `DEFAULT=本科批`，确认后可用 |
| PC-06 | 非本科批 | `PROFILE_UNSUPPORTED_SCOPE` |
| PC-07 | release 不覆盖请求年份 | `PROFILE_UNSUPPORTED_SCOPE`，不回退 |
| PC-08 | 未确认直接调用算法映射 | `PROFILE_NOT_CONFIRMED` |
| PC-09 | 两个请求基于同一版本修改 | 一个成功，另一个 `PROFILE_VERSION_CONFLICT` |
| PC-10 | 已确认后修改分数 | 产生新 draft，旧确认版本保持不可变 |
| PC-11 | 条件字段 UNKNOWN | 画像本身可继续，规则层不得按 PASS 处理 |
| PC-12 | 学费预算存在 | 返回值保留该字段，但标记 `PROFILE_OPTIONAL_IGNORED` |
| PC-13 | “我想学物理学” | `major_interests=["物理学"]`，不推断 `category` 或相关专业 |
| PC-14 | “我只想看物理学” | `required_major_names=["物理学"]`，只匹配当前计划中名称精确命中的专业 |

## 10. 历史小闭环自然语言采集增量

### 10.1 兼容入口与状态

- `SubmitRunRequest.natural_language_input`（新增字段 10）与 `profile_input` 互斥；gateway `CreatePlanRequest.natural_language_input`（字段 2）与旧 `user_text` 结构化 JSON 路径互斥。旧编号和调用语义不变，不把新业务对象塞回 `user_text`。
- `NaturalLanguageInput.text` 必须非空且不超过 2000 字符。受理阶段只绑定 principal/session/release，写入版本化 JSONB 输入并返回 run；gateway 和受理事务内不调用模型。
- `ResumeRunRequest.answer.natural_language_answer`（字段 12）通过 `POST /v1/runs/{run_id}:resume` 薄转发。仅允许回答 `INTAKE_ASK` 或修正 `PROFILE_CONFIRM`，不能表示确认、不能回答 `BACKFILL_ASK`。
- 回答必须携带 interrupt、`expected_state_version`、`profile_version` 和幂等 key。先持久受理，再由 worker 解析；重复提交复用原回执，模型返回后中断恢复复用同一 logical call ID。revision 与 interrupt 的应用在同一受 fencing 保护的事务内完成。
- `IntakeParseView` 记录 `PARSED / NEEDS_CLARIFICATION / FORM_REQUIRED`、reason、questions、unsupported requirements 和逐字段 evidence；它不是画像完整性或资格判定。只有 `ProfileRuntime` 验证通过且无未解决采集问题才进入确认。
- 未解决采集项具有稳定 `issue_id`、类型（`QUESTION / UNSUPPORTED_REQUIREMENT`）和规范化文本。模型只可对已有 `issue_id` 提交带本轮逐字依据的解决提议；服务端把未解决项与新提议合并，模型漏掉旧问题不会关闭门禁。完整表单经用户显式确认可取代整轮采集。

### 10.2 提取边界

独立模块 `app/run_lifecycle/intake.py` 只接受六个基础字段与风险、专业、地域偏好白名单。所有 patch 字段必须有本轮逐字 evidence；分数和年份须与原文整数一致，不能裁剪非法分数。字段变更写 `USER_TEXT`，默认湖南／2025／本科批／balanced 写 `SYSTEM_DEFAULT` 并展示。

- 文本明确出现“物理类／历史类”“N 分”或“省份 + 科类”时，即使模型漏抽，服务端也必须从原文补齐 `category / score / province` 并保留逐字依据；这不能覆盖模型已提交的冲突值，冲突仍由 `ProfileRuntime` 阻断。
- “喜欢”只提议软偏好，“只看／仅限”才提议硬限定；明确撤销列表约束使用空列表。
- 专业名必须逐字出现在依据中且与冻结计划完整名称精确匹配；匹配同时绑定当前画像的省份、报考年、科类和批次。泛称、不匹配或范围外专业转澄清，不擅自扩为相关专业。
- 大区需澄清具体省份。学费和保证类要求必须明确未执行，不能假装已过滤。
- 不向模型发送位次、概率、候选、条件资格、同意记录；不接受模型输出这些字段。敏感文本由 llmgw 确定性拦截，转安全表单；敏感资格仍只走 consent + `BACKFILL_ASK`。
- 模型关闭、超时、预算拒绝或非法输出为 `FORM_REQUIRED`，不以浏览器正则伪装成功。补问达到既有上限后停止模型采集并转表单。
- 待澄清问题传入下一轮模型上下文；完整表单可显式取代本轮采集，部分表单修改不能清除 `_intake` 门禁。多轮语义是否正确保留／撤销问题仍需待签字评测验证，Prompt 不是质量证明。

### 10.3 前端与可信修订

`PROFILE_INTAKE_ENABLED=false` 与 `VITE_PROFILE_INTAKE_ENABLED=false` 默认关闭，前者还需 `LLM_GATEWAY_ADDR`。前端开关只控制是否发起新的自然语言采集 run；关闭时旧结构化入口和手工编辑保持原行为。已恢复且带 `IntakeParseView` 的采集 run 不依赖当前前端开关而继续显示补问／降级。

普通 `NEEDS_CLARIFICATION` 以对话追问为唯一默认交互，具体问题直接显示在助手消息中并聚焦底部输入框；补问阶段不渲染画像卡、字段网格或完整表单。结构化表单只在 `FORM_REQUIRED` 时自动展开；信息补全进入 `PROFILE_CONFIRM` 后才展示完整画像核对区，手工修改保留为次级“改用结构化表单填写”入口。

表单以 interrupt ID 隔离，轮询不覆盖未提交编辑；失败重试复用幂等 key。SSE 每帧推进游标并去重，仅唤醒权威 `GetRun` 快照读取；断流期间继续轮询。旧 run、较低版本及卸载后的迟到快照不会覆盖当前页面。刷新恢复后仍需用户明确确认，SSE 不自动应用画像或确认。

报告后 `SubmitConversationMessage` 的修订基线来自调用者有权读取的父 `V1_FORMAL` 结果及其 `CONFIRMED` revision；客户端 profile 仅保留兼容，不得替换父事实。修订沿用父历史 release，重新确认，旧结果不可变；失败不能静默放宽限制或删除旧报告。

### 10.4 语义评测与证据等级

[profile-intake-hunan-2025-v0.1.0](../../data/golden/profile-intake-hunan-2025-v0.1.0/manifest.json) 含 20 个场景、26 个业务轮次及逐轮业务预期，Francis 已于 2026-12-06 签字。字段断言采用 `CONTAINS`，并固定 30 次 provider attempt／10 元人民币上限；`NOT_RUN` 的费用／延迟／错误数保留 null。签字只确认业务预期，不代表真实模型质量已经通过。

授权后的每次评测另存记录：绑定 dataset hash、release、Prompt/Schema、模型及 logical call IDs；对比字段错误、澄清轮数、明确确认后的完成率，记录 fallback、provider attempts、账本 `CNY_MICRO` 成本与延迟。超时未知费用保留未知，不能填 0；替身结果与真实结果分开。截至 2026-12-06 已产生真实运行证据，但因最终版本尚未全量复跑，仍不能形成可签字的质量基线。

2026-12-06 两次授权的真实 DeepSeek 验收（当时账本口径）累计使用 50 次 provider attempt、128,844 `USD_MICRO`（约 0.99 元），未知费用为 0；该历史数字保持原样。第一次 30 次授权完成首轮全量与失败定位；第二次将累计 attempt 上限提高至 100 后，最终 v4 Prompt/Schema 在同一隔离 release 上完成 20/20 全量通过。该结论只覆盖自然语言画像采集与确认，不代表完整资格报告、真实招生材料或公网发布验收。

## 11. 历史 release 与展示契约

`HISTORICAL_DEMO_RELEASE_ID` 留空保留旧行为；设置后锁定确切已发布且未撤销的版本，拒绝损坏 manifest、范围不符或候选清单与物理计划不符，不回退“最新已发布”。

manifest 的 `kind=HISTORICAL_DEMO`，`historical_demo` 必含：

- `schema_version=1`，湖南／2025／物理类／本科批；
- `history_years=[2022,2023,2024]`，`rank_population_scope=FULL_PROVINCE`；
- 2025 年内的 `retrieval_as_of`、非空去重 `source_release_ids`；
- 非空院校清单：正整数 `university_id`、完整 `name`、去重 `major_groups`。

历史检索时点取 manifest，不覆盖审核时间或系统时钟。`HistoricalDemoView` 随确认卡和正式报告传输，确认卡、报告和打印页提示“2025 历史参考、限定院校范围”，展示冻结版本、来源版本、院校／组和历史窗口。前端不得静态假设历史模式；`HISTORICAL_DEMO_RELEASE_ID` 留空时确认卡和报告不显示历史标记。该标记不改变既有结果类型或发布门禁。

当前门禁验证的是范围、发布状态和物理候选集合；`FULL_PROVINCE` 声明本身不证明分母完整。真实 release 准备仍必须核对全省一分一段源数据与复制结果的行数／分母／内容摘要、排除 2025 结果泄漏，并完成六校材料、规则及覆盖审核。合成测试库不构成上述证明；在证明完成前不能宣布真实数据闭环可用。
