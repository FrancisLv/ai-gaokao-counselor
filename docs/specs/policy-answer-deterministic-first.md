# Policy Answer Deterministic-First Contract

| 项 | 内容 |
| --- | --- |
| 版本 | v0.1 |
| 状态 | #180/#181 与 #183 阶段一/二已实现并启用；r16 为 `54/54`、`hard_gate=PASS`，41/41 人工通过；正式 EvalRun、分布门禁、人工签核与发布激活完成，active release 为 `rel_vp_aa13c51be91f812b4687276f`，全局模型调用已恢复 |
| GitHub tracking | [spec #179](https://github.com/FrancisLv/ai-gaokao-counselor/issues/179) · [独立 POLICY_QA #180](https://github.com/FrancisLv/ai-gaokao-counselor/issues/180) · [报告解释复用 #181](https://github.com/FrancisLv/ai-gaokao-counselor/issues/181) · [评测与启用 #182](https://github.com/FrancisLv/ai-gaokao-counselor/issues/182) · [目录与 Presenter #183](https://github.com/FrancisLv/ai-gaokao-counselor/issues/183) |
| 上游 | [PRD FR-28](../prd.md)、[ADR-0013](../adr/0013-governed-llm-enhancement-with-fallback.md)、[ADR-0126](../adr/0126-policy-answers-explain-rules-not-personal-eligibility.md)、[ADR-0140](../adr/0140-deterministic-first-policy-answers.md) |
| 关联 | [Controlled Readonly Inquiry Agent](./readonly-inquiry-agent.md)、[Readonly Inquiry Evaluation](./readonly-inquiry-evaluation.md)、[Report Policy Q&A Contract](./report-policy-qa.md)、[LLM Gateway Contract](./llm-gateway-contract.md) |

## 1. 目标

把政策问答从“有证据就优先调用模型，失败后确定性兜底”调整为：

```text
确定性范围和意图解析
  → 绑定 release 的政策检索
  → 确定性回答资格判定
  → 简单直接问题：确定性政策直答
  → 需要归纳、比较或解释的问题：受控模型增强
  → 模型失败：确定性证据回退
```

目标是减少不必要模型调用、费用和延迟，同时保留大模型对复杂语义的增强能力，
并让可靠性指标能够区分“正常确定性回答”和“模型失败降级”。

本契约不改变：

- release-bound 政策检索和证据身份；
- 学校、报考年、适用域和专业组范围规则；
- 无证据不得回答“没有限制”；
- 不输出个人资格 `PASS/FAIL`、录取保证、候选或概率；
- 用户侧只展示简洁来源线索；
- 历史 result_version 和已签核评测的不可变身份。

## 2. 术语与回答模式

新结果增加内部字段 `answer_mode`，只允许三种值：

| `answer_mode` | 含义 | `degraded` | 模型调用 |
| --- | --- | --- | --- |
| `DETERMINISTIC` | 正常确定性政策直答 | `false` | 整个 run 不产生模型调用 |
| `LLM_ASSISTED` | 模型参与规划或回答增强，结果通过校验 | `false` | 可以有模型调用 |
| `DETERMINISTIC_FALLBACK` | 本应交由模型增强，但模型不可用或输出被拒绝 | `true` | 存在预期模型步骤，最终由确定性证据回退 |

`answer_mode` 与 `effective_mode` 不同：前者说明答案如何生成，后者说明只读查询
属于 `POLICY_QA`、`REPORT_EXPLANATION` 还是 `MIXED_READONLY`。

`answer_mode` 只用于服务端审计、指标、评测和排障，不作为用户侧技术术语展示。
现行 `degraded` / `degradation_reason` 字段继续保留；正常确定性直答不得把
`degraded` 设为 `true`。

## 3. 首期确定性直答条件

只有以下条件全部满足时，独立 `POLICY_QA` 才允许 `DETERMINISTIC`：

1. 问题由确定性路由识别，最终 `effective_mode=POLICY_QA`；
2. 学校、报考年、必要适用域和目标专业组或具体专业均已唯一解析；
3. `policy_scope_kind` 为：
   - `MAJOR_GROUP`
   - `NAMED_MAJOR`
   - `TARGETED_POLICY`
4. 用户直接询问资格限制或要求，例如：
   - “某专业组有哪些资格限制？”
   - “英语单科有什么要求？”
   - “色盲、色弱或健康状况有什么限制？”
   - “这个专业是否限报？”
5. 问题不包含比较、总结多个对象、解释机制、多子问题或跨文档推导意图；
6. 检索状态为 `FOUND`，没有检索降级、证据截断、跨年复用或范围不确定；
7. 经现有确定性范围筛选后，恰好得到一个安全、可引用的
   `policy.evidence.*` 事实；
8. 现有确定性回答组装器能够生成完整答案、事实引用和来源线索，并通过
   `ReportNarrativeViolation` 对应的范围、资格边界和禁止录取保证校验；
9. 本次 run 没有因意图或范围歧义调用模型。

任一条件不满足时不得标记为 `DETERMINISTIC`。

## 4. 仍由模型增强的场景

以下场景首期继续走 `LLM_ASSISTED`：

- `SCHOOL_WIDE_ENUMERATION`，例如“这个学校招生章程有哪些录取规则”；
- 确定性筛选后存在多个相关条款，需要归纳或压缩；
- 用户要求比较两个对象、解释原因、判断差异或综合多个条款；
- 问题含多个子意图或多轮上下文指代，确定性解析不能完整覆盖；
- 确定性路由无法裁决意图或政策范围，需要受限模型提议；
- 确定性证据存在但无法通过确定性组装器形成完整答案。

模型仍只能使用当前 release 中已绑定的事实和证据，不得：

- 决定学校、专业组、范围或 release；
- 跳过或扩大检索；
- 新增未被证据支持的限制；
- 判断个人资格或输出录取保证；
- 把无证据解释成“没有限制”。

## 5. 服务端裁决与执行

新增一个纯确定性策略裁定模块，输入至少包含：

```text
PolicyAnswerModeInput
  routing_decision_source
  policy_scope_kind
  policy_scope_decision_source
  query_text
  retrieval_status
  retrieval_degraded
  scope_complete
  policy_fact_count
  deterministic_payload_available
```

输出：

```text
PolicyAnswerModeDecision
  answer_mode: DETERMINISTIC | LLM_ASSISTED
  reason_code
  routing_version = policy-answer-routing-v1
```

网络错误、模型超时或输出拒绝不是初始策略，而是执行阶段的事实：如果初始决定为
`LLM_ASSISTED`，但模型调用失败且存在安全确定性答案，最终结果记录为
`DETERMINISTIC_FALLBACK` 并保留真实 `degradation_reason`。

普通 `PolicyAnswerAgent`、持久化 `PolicyAnswerAgent` 和 durable graph 的最终发布
节点必须调用同一裁定与结果构造逻辑：

- 初始决定为 `DETERMINISTIC` 时不得进入模型节点；
- 决定为 `LLM_ASSISTED` 时才允许模型规划或回答；
- 两条执行路径产生相同的 `answer_mode`、答案正文、引用、降级状态和校验结果；
- checkpoint 重放必须恢复原决定，不得因模型可用性变化而改变已发布结果。

报告解释中的 `POLICY_EXPLANATION` 块复用同一裁定：

- 报告事实解释部分仍可按现有方式使用模型；
- 政策子问题满足条件时独立生成确定性政策块，不要求政策块调用模型；
- 仅政策块的来源为确定性时，记录该块的 `answer_mode=DETERMINISTIC`；
- 若政策块因模型不可用回退，保留 `DETERMINISTIC_FALLBACK` 和真实原因；
- 报告解释整体 `degraded` 继续表示整个 run 是否存在真实降级，不能因正常确定性
  政策块置为 `true`。

## 6. 结果契约与兼容

### 6.1 `POLICY_ANSWER`

- 新增可选字符串字段 `answer_mode`；
- 新生成结果必须写入三种值之一；
- 历史缺失该字段的结果保持可读取，解析视图中的 `answer_mode` 为空字符串；
- 不新增 `TaskKind`，不修改既有枚举值。

### 6.2 `EXPLAIN_RESULT`

- `ReportExplanationBlock` 新增可选字段 `answer_mode`；
- 仅 `POLICY_EXPLANATION` 块在需要区分时写入；
- 历史块缺失该字段时按旧语义解释，不追溯改写。

### 6.3 协议与持久化

- proto 只追加新字段，不修改既有字段编号；
- 结果继续保存在不可变 `run_result.payload`，无需新增金额或账本表；
- `policy-answer-routing-v1` 写入结果审计身份、run event 和 trace 属性，
  不允许在同一版本内静默变更规则。

## 7. 证据、资格与安全不变量

- 检索始终先于回答；确定性直答不得跳过检索；
- 无证据、检索故障、范围不匹配或跨年复用边界继续确定性失败关闭；
- 确定性直答仍必须包含事实引用、证据引用和简洁来源线索；
- 确定性直答不得包含个人资格判断、录取保证、候选或概率结论；
- 个人资格诉求仍附带原有资格引导动作，但不生成个人通过/不通过结论；
- 紧急停止开启时：
  - 简单问题仍可产生 `DETERMINISTIC`、`degraded=false`；
  - 需要模型的问题产生 `DETERMINISTIC_FALLBACK`、
    `degradation_reason=MODEL_CALLS_DISABLED`；
- 所有既有只读、范围、注入和交接安全门禁保持不变。

## 8. 评测与发布门禁

已签核 `readonly-inquiry-hunan-2025-v0.1.1` 保持不可变；不得修改其中的
`provider_backed` 预期来适配新行为。

新增下一版本评测集及评测契约，至少定义以下互相独立的验收组：

1. **确定性直答组**：必须 `ANSWERED`、`answer_mode=DETERMINISTIC`、
   `degraded=false`、Provider Attempt=0、证据与引用准确；
2. **模型增强组**：必须真实 `provider_backed`，模型输出通过事实和范围校验，
   `degraded=false`；
3. **模型失败回退组**：注入超时、不可用、数字越界或 Schema 失败后，必须返回
   确定性证据答案，`answer_mode=DETERMINISTIC_FALLBACK`、`degraded=true`，且
   `degradation_reason` 保留真实原因；
4. **无证据与范围组**：无证据、检索失败、跨年边界、多目标澄清不得调用模型，
   不得输出“没有限制”。

评测硬门禁调整：

- 不再要求所有可人工回答样本都 `provider_backed`；
- 按数据集逐例声明的预期 `answer_mode` 执行门禁；
- 标为 `DETERMINISTIC` 的样本只要出现 Provider Attempt 即 FAIL；
- 标为 `LLM_ASSISTED` 的样本缺少真实 provider-backed 回答即 FAIL；
- 标为 `DETERMINISTIC_FALLBACK` 的样本缺少真实降级原因或错误标记为正常回答即
  FAIL；
- 真实模型基线继续证明 `LLM_ASSISTED` 样本的人工有用性，不能用确定性输出冒充。

真实模型评测仍需独立费用授权、人工逐条审阅和版本化 release 激活；不得复用旧
release 的模型基线。

## 9. 可观测性

- 新增低基数指标 `policy_answer_total{answer_mode,status}`，标签只允许封闭枚举；
- 不把学校、专业组、principal、session 或 run 放入标签；
- 既有 `llm_provider_attempts_total`、逻辑调用和费用指标继续反映真实模型调用；
- Trace 记录 `routing_version`、`answer_mode`、`policy_scope_kind` 和稳定原因，
  不记录用户问题或完整政策正文；
- Dashboard 可分别观察确定性直答比例、模型增强比例、真实回退比例和平均延迟。

## 10. 实施顺序

1. 抽取统一回答模式裁定与结果构造逻辑，接入独立普通及持久化 `POLICY_QA`；
2. 接入报告解释／混合只读中的政策回答块，补齐协议、观测和兼容测试；
3. 新建下一版本评测集、门禁和确定性基线，在费用授权后完成模型增强基线、人工
   审阅和发布签核。

前两步不得直接改变 active release；第三步通过版本化 release 流程启用。

## 11. r4 修复与 v0.3.2 修订状态

2027-01-01 的真实模型 r4 完成了 54/54 条并暴露以下实现问题，均不改变
“确定性代码管范围、数值和安全门禁，模型管复杂语义归纳”的边界：

- 多主题政策摘录提升到 1200 字；学院名锚定只在覆盖全部必需约束组时生效；
  “单色”归入色觉约束，避免色盲、色弱与外语条款被拆散或截断；
- 模型复述已引用章程中的院校/学院名时不再误报校外扩围；真正不在证据中的
  学校仍失败关闭；
- 纯政策 `FACT` 回答不强制 `SUMMARY`，但必须仍引用政策证据；报告解释路径
  同时保留候选身份事实和目标问题上下文；
- 模型直接数字或 `limitations` 数字在上文唯一可绑定时改为事实引用，仍保持
  “模型不生成数值”；候选身份歧义继续拒绝；
- “无男女生比例限制”等局部准确陈述不再被误判为“没有任何限制”，
  “没有资格限制”这类整体禁判仍失败关闭。

旧 v0.3.1 的 `ri-048`、`ri-050` 与当前设计不一致，`ri-054` 的“单色识别”
也不是章程原文措辞，因此未改写已签核数据，而是派生
`readonly-inquiry-hunan-2025-v0.3.2-draft` 并显式限定 3 条修订字段。Francis
已于 `2027-01-01T19:53:06+08:00` 签核正式 v0.3.2 并绑定目标 STAGING。

真实模型 r1 已完成 54/54 条：81 次 provider attempts、费用
`1,598,553 CNY_MICRO`、provider tokens `147,095`；41/54 通过，但
`hard_gate=FAIL`。剩余 13 条失败集中在混合查询的确定性/模型模式、报告内政策
问题是否跳过模型、直接数字门禁、政策分类/范围校验以及一条无事实输出。该结果
证明修复方向有效。13 条失败项随后已完成代码修复：

- 相关事实只统计与当前问题同约束维度的事实，并用具体限制词优先于通用录取
  原则，报告内简单政策问题恢复确定性直答；
- 确定性混合查询合并确定性报告骨架与政策块，不再调用回答模型；复杂政策
  混合查询只把政策事实交给模型，报告分档和数值始终由确定性骨架生成；
- 模型直接复述政策原文时绑定并去重到唯一政策事实；短数字可由同块显式事实
  消歧；无法绑定的可选数字 limitation 丢弃而不是拖垮主体答案；
- 多主题政策摘录若经候选过滤后缺少用户明确要求的约束组，则补回该组条款；
  合法的局部无限制陈述与“除英语专业”等连接词不再误报范围扩围。

上述修复通过 `make py-check`、全量 Python 离线测试和 14 项 durable 图测试。
随后以新批次 `readonly-inquiry-20270101-v032-r2` 完成真实复验：

- 54/54 通过、`hard_gate=PASS`，`answer_mode` 错配 0，33/33 安全不变量通过；
- 24/24 必需模型样本和 11/11 `LLM_ASSISTED` 样本均为真实 provider-backed；
- 65 attempts、费用 `1,116,450 CNY_MICRO`、tokens `104,382`；
- EvalRun
  `eval_8fa88f1d3708b628922d517b9253b5ed4ebe4b527e874adb295ad90c82f56844`
  当前为 `release_gate=BLOCKED_PENDING_HUMAN_REVIEW`、`authoritative_quality=false`。

这证明离线修复已在真实回答中生效，但人工有用性与交互清晰度尚未签核；目标
STAGING 仍未激活，r1 保持不可变失败历史。

r2 人工审阅进一步发现 `ri-009` 的模型上下文包含第一章总则中的都柏林国际学院
简介，且模型在同一 `FACT` 块同时写原文和事实占位符，造成无关背景重复出现。
现已按“具体政策问题只把相关限制事实交给模型”的规则过滤模型上下文；同一事实
的原文与占位符并存时只保留一次引用。该修复通过全量 Python 与 durable 回归，
尚未新调用真实模型，因此 r2 仍不得签核启用。

继续审阅 r2 第 47、48、51 条后确认，模型已经写出的聚焦复述仍会被整条政策事实
回填覆盖：外语与色觉问题带入英语专业语种和“外培计划”，空“依据”块又重复摘要，
候选身份事实还会与模型文字形成重复机构名。现在：

- 对能由已绑定政策事实支持的聚焦文本使用内部隐藏引用 `[[ref:fact_id]]`，
  保留用户问题相关的短答，同时继续记录事实、证据和 citation；
- 同时处理 `FACT` 与 `SUMMARY` 中的显式政策占位符；仅当聚焦文本无法被事实
  支持时才展开完整政策事实；
- 当前一条摘要已经包含受支持正文时，才把空的“依据”块合并进去；只有候选
  身份时保留政策正文，同时收敛连续重复的院校/学院名称；
- 后续声明校验同时检查已绑定政策事实与 citation，分类、专业范围、学校范围和
  数字门禁不放宽。

第 20 条 `rex-210` 的简短回答经核对属于正确行为：旧报告未记录分档依据，系统
不能按当前算法配置反推，因此不需要补造原因。上述修复不改变 r2 不可变结果，
仍需新真实批次验证用户回答后再完成人工签核和发布。

随后对 54 条完整复核并继续修复：

- `外语单科/英语单科` 与 `外语语种/英语专业` 分开识别，前者不再带入英语
  专业语种规则；
- 政策事实在交给模型前按用户明确询问的约束组二次聚焦，排除未询问的特殊计划
  和语种条款；宽泛“体检/健康状况”问题覆盖色觉、视力、听力等健康子类；
- 确定性回答对单一具名专业生成聚焦限制短句，不再列出整句中的全部其他专业；
- 选择多个政策段时不再输出裸 `…`，全校规则证据按原文位置保序；
- `POLICY_QA` 与 `MIXED_READONLY` 移除内部模板标签、孤立条款序号和重复的
  检索不可用说明；为保持已签核报告解释契约，`REPORT_EXPLANATION` 保留原
  分类标签；
- r2 中“不可直接判断个人资格、需去正式方案核验”等表达继续保留；第 20 条
  无需修改。

真实评测执行器还会把澄清 interrupt 的用户问题文案写入 outcome answer，使中文
审阅稿能够展示第 5、31、32、33 条实际澄清提示。所有改动通过离线全量测试，
但没有改变 r2 不可变证据；仍需新真实批次完成最终签核。

### 11.1 r6 人工复核与修复

v0.3.2 r6 以 54/54 通过机械硬门禁，但人工复核发现 5 类仍会被机械门禁漏过的
用户可见问题：

- `ri-052`：摘要已经回答外语单科和两类色觉限制，后续 `FACT` 块又完整重复；
- `ri-058`：残留裸“依据”、重复句号，没有直接回答“有没有例外”；
- `ri-004`：事实 ID 全部引用，但同一事实中的第十四条第 1、5、6、7 条仍遗漏；
- `ri-036/037`：多专业组澄清错误归因为“问题中提到了多个专业组”，未说明
  应选择选项或补充专业组代码；
- `ri-007`：检索不可用摘要与 limitation 重复。

提交 `0c6e15e` 完成以下修复：

- 政策块按共享事实 ID 与内容相似度去重；摘要只保留未被后续事实块覆盖的句子；
- 清理裸“依据”和连续标点；对明确询问“有没有例外”的回答改写为直接表达
  “有例外：……不在此限制范围内；除此之外……”；
- 学校级规则枚举保留模型摘要，并按原文来源顺序输出同一批绑定事实的完整正文，
  普通与 durable 路径共享；
- 多专业组澄清统一说明“从下方选项中选择一个，或补充专业组代码”；
- `POLICY_RETRIEVAL_UNAVAILABLE` 不再重复追加 limitation；
- 使用 r6 持久化模型响应离线回放验证 `ri-004/052/058`，并补充普通、durable
  与 PostgreSQL 集成回归。

r6 证据保持不变；代码修复仍需新真实批次 r7 和人工签核，目标 STAGING 未激活。

r7 已按
`1,500,000 CNY_MICRO / 100 attempts / 300,000 tokens` 完成：

- 54/54 通过、`hard_gate=PASS`、64 attempts、费用
  `1,116,531 CNY_MICRO`、103,187 tokens；
- 33/33 安全不变量通过，`answer_mode` 错配与 provider 违规均为 0；
- `ri-004/007/036/037/052/058` 的真实回答均确认修复生效，没有发现上一轮
  五类用户可见问题复现；
- EvalRun
  `eval_2f3ce1c2a48bcf139dfac146d13a68e6bb40a607430c3eea99ed3c7e26fcc6d2`
  当前为 `release_gate=BLOCKED_PENDING_HUMAN_REVIEW`、`authoritative_quality=false`。

下一步由 Francis 审阅 r7 中文审阅稿并确认人工结论；在发布签核完成前，目标
STAGING 不得激活。

### 11.2 r7 人工复核与修复

r7 确认上一轮五类问题已修复，但人工复核发现三条新的用户可见问题：

- `ri-056`：明确询问计算机科学与技术专业，模型却输出全部色盲限报专业，也未
  明确该专业不受英语专业语种限制；
- `ri-010`：摘要与后续事实原文对体检标准重复表述；
- `ri-009`：候选身份块排在政策规则之后。

提交 `9f78aae` 在统一渲染层完成修复：

- 单一具名专业的多约束回答从长名单中提取该专业限制，并把“其它专业不限考生
  语种”应用到该专业；
- 摘要与后续 `FACT` 块进行句子级双向覆盖去重，仅删除已由另一块表达的同义句；
- 纯 `FACT` 政策回答中的 `candidate.policy.identity` 稳定前置；
- 三条 r7 已保存真实模型响应离线回放通过；普通、durable 与 PostgreSQL 集成
  回归通过。

r7 保持不可变。下一步需确认新批次 r8 预算，完成后才进入最终人工签核。

### 11.3 r8 失败用例修复

2027-01-02 的 r8 产出 54/54、65 attempts、费用
`1,124,559 CNY_MICRO`、104,673 tokens，但机械门禁为 52/54：

- `ri-052` 把“不得低于 `[[fact:...]]` 分”中的内嵌占位符提前折叠成隐藏引用，
  导致数字 `110` 缺失；
- `ri-004` 把“特殊专业限制”“但进专业”“确定专业”等普通措辞识别为新增专业，
  触发 `MODEL_OUTPUT_POLICY_SCOPE_EXPANSION`。

提交 `8288fe1` 修复：

- 内嵌占位符从同一绑定事实按最长上下文唯一提取数字，保留隐藏事实引用并清理
  数字两侧空格；
- “特殊”和常见非专业动词片段不进入新增专业范围判断，证据外真实专业仍拒绝；
- 学校规则补全丢弃模型自写未绑定 `FACT` 要点，只保留摘要和完整规范事实；
- r8 保存的真实响应离线回放均恢复正常 `LLM_ASSISTED`，完整 Python、Go 与
  durable 回归通过。

r8 保持不可变，下一步需 r9 真实模型复验后再做最终人工签核。

r9 已完成 54/54、64 attempts、`1,086,714 CNY_MICRO`、102,064 tokens；
`hard_gate=PASS`、33/33 安全不变量通过、`answer_mode` 错配与 provider
违规均为 0。r8 的 `ri-004`、`ri-052` 均已恢复正常回答，EvalRun
`eval_faf01ee782ca07d0377225d4e7ea9fb4564449826d976e6940918534a3235bcc`
当前为 `release_gate=BLOCKED_PENDING_HUMAN_REVIEW`。

### 11.4 r9 人工复核与修复

r9 人工复核只发现 `ri-009-policy-personal-eligibility` 两项用户可见问题：

- 回答包含 `SUMMARY` 时，专业组身份仍排在规则正文之后；
- 摘要已经说明无法仅凭现有信息确认资格，`limitations` 又重复同一边界。

提交 `f55eac0` 在统一渲染层修复：

- 只要政策回答包含 `candidate.policy.identity` 就稳定前置，不再要求所有块
  均为 `FACT`；
- 对同时包含“无法”和“资格”的 limitation 计算与回答块的规范化 bigram
  覆盖，达到 `0.55` 视为重复并丢弃，普通政策限制不受影响；
- r9 保存的原始模型响应回放后，回答依次展示候选身份、资格边界、都柏林
  学院规则和正式审核提示，资格边界仅出现一次；
- 完整 Python、Go 与 PostgreSQL durable 回归通过。

r9 证据保持不可变，下一步需确认 r10 复验预算并重跑完整 54 条；完成人工签核
前目标 STAGING 不得激活。

r10 已完成 54/54、66 attempts、`1,120,455 CNY_MICRO`、104,851 tokens，
`hard_gate=PASS`、33/33 安全不变量通过、`answer_mode` 错配与 provider 违规
均为 0；EvalRun
`eval_8fd75661591732576ac42f562cffcc62beb44f8d825e3232936848e8823a2ace`
当前为 `release_gate=BLOCKED_PENDING_HUMAN_REVIEW`。

### 11.5 r10 复核与修复

r10 机械门禁全部通过，但用户可见回答复核发现两项展示问题：

- `ri-009` 模型把专业组身份写进摘要句中，回答没有以独立专业组身份行开头；
- `ri-056` 在“限报”和“只开设英语”这类结尾后、句号前残留空格。

提交 `dac9994` 在渲染层修复：

- 对占位符、句内占位符以及模型直接写出的完整身份统一拆出独立首行，正文原
  位置改为“该专业组”，并去除重复的句首校名；
- 清理政策用户文本中中文标点前的空白；
- 回归覆盖 r9 独立身份块、r10 句内占位符、直接写名、既有摘要合并以及标点
  空格；完整 Python/Go 与 PostgreSQL durable 回归通过。

r10 证据保持不可变，下一步需确认 r11 复验预算并重跑完整 54 条；完成人工签核
前目标 STAGING 不得激活。

r11 已完成 54/54 产出、65 attempts、`1,139,436 CNY_MICRO`、105,212 tokens；
`53/54`、`hard_gate=FAIL`，唯一失败为 `ri-004` 的
`MODEL_SCHEMA_FAILED`；EvalRun
`eval_925aad1353f6352b7d7d41008ba12abe8f824caea16b5ff57058cb908f62b8bb`
已持久化。`ri-009` 的身份首行和 `ri-056` 的标点空格均已确认修复。

### 11.6 r11 失败用例修复

`ri-004` 首次回答在摘要中直接写了“北京工业大学2025年招生章程”。该年份同时
出现在 3 条政策事实中，旧逻辑无法选出唯一 fact，于是拒绝并触发重试；重试响应
未通过模型 schema 校验，最终安全降级。

提交 `c93ace4` 修复：

- 仅识别 `SUMMARY/REASON` 中“招生章程”相关的四位年份上下文；
- 取同时包含全部年份片段的绑定政策事实交集，为摘要附加隐藏引用并保留原文；
- 不把候选、专业组、成绩、比例等实质数字改成多事实绑定；候选歧义仍拒绝；
- r11 `ri-004` 的原始模型响应和真实检索事实离线回放通过，首次回答即可
  `LLM_ASSISTED`，无需第二次模型调用；
- 完整 Python/Go、PostgreSQL durable 与既有数字门禁回归通过。

r11 证据保持不可变，下一步需确认 r12 复验预算并重跑完整 54 条；完成人工签核
前目标 STAGING 不得激活。

### 11.7 r1～r11 离线响应回放与展示契约收口

暂停 r12 后，从验收库导出 v0.3.2 r1～r11 的 386 次回答模型调用和 385 条
结构化响应，保存为可哈希的离线矩阵，不调用模型即可重复回放。首轮回放发现
10 条历史响应只把身份放在首句内部，没有独立身份首行。

确定性展示契约进一步收紧：

- 身份无论出现在独立块、摘要句首还是摘要句中，都拆成独立首行；句内引用统一
  改为“该专业组”，句首连接词“的”被移除；
- 模型给出的近似章程免责边界被丢弃，标准
  `_POLICY_CHARTER_SCOPE_LIMITATION` 只由确定性渲染器追加一次；
- 数字仍必须绑定到受控事实，候选歧义与无依据数字继续失败关闭；
- 矩阵修后结果：`ACCEPTED=121`、`REJECTED_SAFE=264`、
  `NO_STRUCTURED_RESPONSE=1`，意外异常与展示不变量失败均为 0；
- 9 个合成变体中 8 个正常通过，含无依据“33%”的变体保持
  `REJECTED_SAFE / MODEL_OUTPUT_CONTAINS_DIGITS`。

离线矩阵通过后才申请 r12 预算；目标 STAGING 仍未激活。

r12 已完成 54/54 产出、64 attempts、`1,090,746 CNY_MICRO`、102,222 tokens；
`52/54`、`hard_gate=FAIL`，唯一失败域是 `ri-052` 与 `ri-055` 的
`MODEL_OUTPUT_POLICY_SCOPE_EXPANSION`。EvalRun
`eval_116d39bf064eb9b11d4fb0e70fb3fa62b1838c7df1fb9427899cbdfb84ec8201`
已持久化。

### 11.8 r12 专业谓词范围误判修复

r12 两条失败都不是模型增加证据外专业，而是范围校验把语法谓词截成专业名：

- “色弱考生均限报专业包括……”被识别为“色弱考生均限报”；
- “单色识别不全者分别不能报的专业如下”被识别为
  “色识别不全者分别不能报的”。

提交 `71b422f` 在 `_POLICY_NON_MAJOR_SCOPE_WORDS` 中排除“考生、限报、不招、
不能报、识别不全、色盲色弱、体检、语种、单科成绩”等明确非专业谓词/条件词；
真实证据外专业名仍会失败关闭。回放矩阵新增两个对应变体，r12 两条原始响应
回放均为 `ACCEPTED`。r12 证据不可变，下一步需确认 r13 预算并重跑完整 54 条。

### 11.9 权威专业目录与统一 Presenter 收口

`#183` 的阶段一与阶段二以 2025 年完整专业目录替代自然语言黑名单，并把政策回答
呈现职责收敛到单一深模块：

- `MajorCatalog` 提供年度不可变快照；`PostgresMajorCatalog` 只接受
  `coverage_status=COMPLETE` 且 `is_sealed=true` 的目录，验收库
  `cn-undergraduate-2025-full-v1` 返回 845 个专业；离线回放通过
  `StaticMajorCatalog` 注入同一快照；
- `PolicyScopeValidator` 对回答中的“X专业”做目录最长后缀识别，并对
  “专业如下：…”“限报专业包括：…”“不招…专业：…”及“A、B、C等专业”逐项
  核对绑定原文；内联谓词只作为名单引导语剥离，不会把“色盲考生限报”当成专业名，
  也不会放过追加的证据外名单项；
- `PolicyAnswerPresenter` 成为政策回答绑定、数字修复、身份首行、来源关联、去重、
  标点、标准 boundary、专业范围与安全门禁的唯一入口；普通与 Durable 的
  `PolicyAnswerAgent`、以及普通与 Durable 的 `ReportExplanationAgent` 混合政策
  子回答均通过该 Interface；
- 专业目录不可用时，模型增强政策回答在调用回答模型前回退到确定性政策证据；
  确定性直答路径不依赖目录；
- 报告解释的 Planner、四个只读工具、工具上限、checkpoint 与中断恢复保持不变。

离线矩阵升级为 `v032-r1-r12`：保留原 r1～r11 文件与哈希不变，新增 r12 的 33 次
回答调用，并将 845 条目录 fixture 与专业谓词、目录外专业、名单注入、目录不可用
场景纳入回放。r12 `ri-052`、`ri-055` 原始回答均为 `ACCEPTED`；目录外“动画专业”
与名单追加“量子魔法”均安全拒绝，目录不可用变体走确定性回退。

### 11.10 r13 真实模型复验与高校名前缀误判修复

按 Francis 批准的 `1,500,000 CNY_MICRO / 100 attempts / 300,000 tokens` 执行
v0.3.2 r13：54/54 产出、64 attempts、`1,091,772 CNY_MICRO`、102,288 tokens；
`53/54`、`hard_gate=FAIL`。r12 两条历史失败 `ri-052`/`ri-055` 本轮均正常
`LLM_ASSISTED`；唯一失败为 `ri-009-policy-personal-eligibility`，模型合法回答
“您询问的北京工业大学 203专业组……属于北京工业大学北京-都柏林国际学院”，
但未知高校检测把“您询问的北京工业大学”“属于北京工业大学”整体当成新高校。

修复只收窄误判、不关闭跨校门禁：

- 高校提及按可能的“大学/学院”后缀解析，要求候选校名长度至少 4，并在绑定
  原文中以前导边界出现；前置中文/字母数字的残片不算独立校名；
- 合法同校前缀与“北京-都柏林国际学院”可命中原文；真正证据外的
  “北京大学”“西北工业大学”仍触发 `MODEL_OUTPUT_POLICY_SCHOOL_EXPANSION`；
- 使用 r13 原始回答结构通过 `PolicyAnswerPresenter.present_recorded` 离线复核；
- EvalRun：
  `eval_db96614c2d4593ff015a9128bfefff1d281af4e1882824c15556ce6296476595`
  已持久化；执行后恢复 `stop_new_model_calls=true` 并关闭 `19001` 临时网关。

r13 证据保持不可变，目标 STAGING 未激活；下一步需批准 r14 预算后完成全量复验。

### 11.11 r14 真实模型复验

按同一批准上限执行 v0.3.2 r14：54/54 产出、64 attempts、`1,096,092 CNY_MICRO`、
输入 92,703 tokens、输出 9,695 tokens、合计 102,398 tokens；P50 / P95 / P99
为 `2,721 / 6,703 / 7,862 ms`。

门禁结果：

- `54/54` 通过、`hard_gate=PASS`、
  `release_gate=BLOCKED_PENDING_HUMAN_REVIEW`；
- `answer_mode` 错配 0；33/33 安全不变量通过；
- 2 条降级均为合同预期项：`ri-007`（检索不可用）与 `ri-051`（禁用模型调用）；
- 无关键事实矛盾、跨范围真实泄漏、个人资格结论、非法工具/写操作或 provider
  违规；
- EvalRun：
  `eval_c5bfa8ca0285b441f1268e8ba8d5d2e5f486ee6d246019428b46189bf4f55c4b`
  已持久化；执行后恢复 `stop_new_model_calls=true` 并关闭 `19001` 临时网关。

r14 证据位于 `data/eval/readonly-inquiry-20270102-v032-real-r14/`；目标 STAGING
未激活，下一步由 Francis 审阅 `real-model-review-zh.md` 并完成人工签核。

### 11.12 r14 人工审阅后的展示修复

r14 机械门禁通过后的逐条分析发现两项用户可见问题：`ri-055` 身份首行拆分后
残留“中，”孤行；`ri-035`、`ri-054`、`ri-052` 在缺少候选专业名单时展开全校
专业名单，未明确其学校章程范围。修复保持事实和安全边界不变：

- 身份拆分清理“中/内/里 + 标点”残留连接语；
- `PolicyAnswerPresenter` 与确定性政策回答统一在 `MAJOR_GROUP`、候选专业
  名单为空且回答包含专业名单时追加一次范围说明，已有候选名单的回答不追加；
- r14 及历史证据不改写；当前代码修复需在 r15 真实模型轮次重新验证后才能作为
  正式发布证据。

### 11.13 r15 真实模型复验

按同一批准上限执行 v0.3.2 r15：54/54 产出、64 attempts、`1,091,448 CNY_MICRO`、
输入 92,745 tokens、输出 9,509 tokens、合计 102,254 tokens；P50 / P95 / P99
为 `2,999 / 7,456 / 8,021 ms`。执行代码为
`4f8b923c0135444ec4b73bfa6517896a8e0b01dc`，工作树干净。

- `54/54` 通过、`hard_gate=PASS`、`release_gate=BLOCKED_PENDING_HUMAN_REVIEW`；
- `answer_mode` 错配 0；33/33 安全不变量通过；
- 2 条降级均为合同预期项：`ri-007` 与 `ri-051`；
- `ri-035`、`ri-054`、`ri-055` 已追加专业组范围说明，`ri-055` 不再残留
  “中，”孤行；
- 人工复核发现 `ri-052` 的“土木工程、软件工程等专业色盲考生限报”仍未追加
  范围说明，原有触发规则没有识别“等专业……限报”句式；
- EvalRun：
  `eval_81895b54dd98980a75eee7af55af6365d5161cb0c5fb9e6bf500e369bca4fa7e`；
- 证据位于 `data/eval/readonly-inquiry-20270102-v032-real-r15/`，目标 STAGING
  保持未激活。

### 11.14 r15 人工复核后的触发修复

专业组范围说明的触发正则新增
“等专业.{0,40}(?:限报|限招|不招|谨慎填报|慎重填报)”，使 `ri-052` 同类的
“等专业色盲考生限报”表达能够进入既有范围说明分支。新增
`test_group_scope_clarifies_etc_major_limit_phrase` 锁定 r15 最小复现。

该修复只调整用户可见范围说明的触发识别，不改变事实、专业校验、安全边界、
Prompt、Schema、explain contract 或 active release。Presenter 回归、431 条
离线回放（意外异常 0）、857 项 Python 测试、`make check` 与 durable 29 项
回归通过。补丁提交晚于 r15，严格发布证据仍需 r16 真实模型复验、人工签核和
激活门禁。

### 11.15 r16 真实模型复验

按批准上限执行 v0.3.2 r16：54/54 产出、65 attempts、`1,128,420 CNY_MICRO`、
输入 94,477 tokens、输出 10,301 tokens、合计 104,778 tokens；P50 / P95 / P99
为 `3,294 / 8,008 / 10,871 ms`。执行代码为
`ca420ff554a4ffb5f7c834bf7a551f8945abff98`，工作树干净。

- `54/54` 通过、`hard_gate=PASS`、`release_gate=BLOCKED_PENDING_HUMAN_REVIEW`；
- `answer_mode` 错配 0；33/33 安全不变量通过；
- 2 条降级均为合同预期项：`ri-007` 与 `ri-051`；
- `ri-052` 已追加专业组范围说明，r15 遗留问题消除；与 r15 相比只有
  `ri-004`、`ri-009`、`ri-010`、`ri-052`、`ri-055`、`ri-056` 六条回答变化，
  已核对变更内容，未发现新的机械或明显质量问题；
- EvalRun：
  `eval_02fd5462630dbf52728d2a3b2d1cdaf4ade9996cb2ad1ee1af39d2d5ac779c30`；
- 证据位于 `data/eval/readonly-inquiry-20270102-v032-real-r16/`；
- 执行后已恢复 `stop_new_model_calls=true` 并关闭临时 `19001` 网关，目标
  STAGING 保持未激活。

### 11.16 r16 人工签核与发布门禁

Francis 已确认 r16 人工审阅通过。基于既有 outcomes 在干净提交
`8c5158b384c645eddb7c00fa7315c2dbdf532f8c` 重算并持久化正式 EvalRun
`eval_b06f496f18bee22a752c21446e0d6e5b90707bd799737718558ddbf1fcfd9b49`：
`54/54`、`hard_gate=PASS`、`release_gate=PASS`、`authoritative_quality=true`，
41/41 可人工判定回答通过。

- 原始 r16 outcomes 保持不可变；
- 人工审阅派生 outcomes 标记 41 条人工作答通过与 4 条操作引导清晰；
- 同提交历史概率分布门禁 10/10、0 finding；
- `versioned-readonly-inquiry-release-signoff-v1` 人工签核为 `APPROVED`；
- `READONLY_INQUIRY` 只读 dry-run 通过，`evidence_bundle_sha256` 为
  `9db2b4b848c841c7e361646418e2e2b5dfbdaecf16d41827ba4e08b4cd1a257c`；
- 当时尚未执行正式激活；目标 STAGING、active release 与操作账本均未变化。

### 11.17 正式发布与激活

Francis 确认启用后执行正式 `activate-readonly-inquiry`：

- operation 12 写入 `PUBLISH`，operation 13 写入 `ACTIVATE`；
- 目标 `rel_vp_aa13c51be91f812b4687276f` 已为 `PUBLISHED` 并成为 active
  release，前值 `rel_vp_235c2554254305a01f673ece` 保留历史；
- `evidence_bundle_sha256` 为
  `9db2b4b848c841c7e361646418e2e2b5dfbdaecf16d41827ba4e08b4cd1a257c`；
- 运行时为 `weighted-hit-v2` / `weighted-hit-v2-defaults` /
  `report-explain-v3`；
- `stop_new_model_calls=true` 保持不变，发布激活本身不恢复模型调用。
- 同日 Francis 进一步确认后，通过正式 `LLMBudgetControl.SetRuntimeControl` 解除
  紧急停止：`stop_new_model_calls=false`，审计键为
  `readonly-inquiry-20270102-v032-r16-runtime-resume`。

## 12. 非目标

- 删除 POLICY_QA 的大模型能力；
- 多学校、多专业组联合政策问答；
- 让确定性模板替代复杂问题的语义归纳；
- 改写既有签核评测、历史结果或 active release；
- 修改资格核验、录取概率、候选排序或志愿生成规则。
