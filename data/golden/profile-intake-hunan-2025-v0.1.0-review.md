# 自然语言画像语义集定标审阅稿

- 原数据集：[profile-intake-hunan-2025-v0.1.0-draft.json](profile-intake-hunan-2025-v0.1.0-draft.json)
- 当前状态：`PENDING_SIGNOFF / NOT_RUN`
- Francis 已于 2026-12-06 批准全部 A–E；正式版本见
  [profile-intake-hunan-2025-v0.1.0/cases.json](profile-intake-hunan-2025-v0.1.0/cases.json)
- 建议验收范围：自然语言画像采集与确认，不把六校完整报告、规则覆盖和 PDF 混入同一门禁

## 执行预算

- 固定用例共 20 个、26 个业务轮次。
- 真实 provider attempt 硬上限 30 次；26 轮基线之外最多允许 4 次失败重试。
- 总预算上限 10 元人民币。当前治理账本只支持 `USD_MICRO`，建议按保守汇率
  `7.7 CNY/USD` 设置 `1,290,000 USD_MICRO`（约 9.93 元）硬上限。
- 任何额外探索、重复运行、手工改 Prompt 后的重跑都必须重新授权。
- 出现 `PARTIAL_UNKNOWN` 或未结算费用时立即停止后续真实调用；不能把未知费用记为 0。
- 敏感输入、预算耗尽用例的 provider attempt 必须为 0，不消耗 30 次额度。

## 需要确认的全局规则

1. **字段断言方式。** 现有用例的 `expected.fields` 采用“至少包含”语义，不是完整画像相等；
   建议在数据集顶层明确 `field_assertion_mode: "CONTAINS"`。否则 PI-03、PI-05 等只写部分字段
   会被误解为要求其他字段缺失。
2. **未解决问题断言。** PI-05 不应只依赖自由文本 `unresolved_requirement`；建议增加
   `pending_issues_contains: [{kind, text_contains}]`，并断言 `must_confirm: false`。
3. **不擅自确认。** 所有非 `PROFILE_CONFIRM` 用例增加 `must_confirm: false`，防止流程在
   问题未解决时误入确认。
4. **专业 fixture。** PI-01、PI-04、PI-05、PI-07 等要求目标 release 的当前计划中确实存在
   “计算机科学与技术”“物理学”。建议在数据集声明 fixture 要求，避免 release 数据缺失时
   把正确的范围外澄清误判为失败。
5. **范围外与冲突门禁。** 当前实现会返回带 `PROFILE_UNSUPPORTED_SCOPE` 或
   `PROFILE_INVALID_VALUE` 的 `INTAKE_ASK`，让用户修正，而不是终止 `BLOCKED`。建议把
   PI-06、PI-11 的预期改为 `INTAKE_ASK`；若坚持 `BLOCKED`，需要另行修改产品流程。
6. **评测记录单位。** `cost_micro_usd` 保留治理账本原值，同时记录验收汇率与折算人民币；
   provider attempts、logical calls、fallback reason、latency 均需绑定具体 run。

## 决策 A：字段到底是“至少包含”还是“必须完全相等”

### 当前问题

`expected.fields` 现在混用了两种含义：

- PI-01 写了省份、科类、分数、选科和专业兴趣，看起来像完整画像；
- PI-03 第一轮只写了 `score`，但输入同时包含科类和选科；
- PI-05 第一轮甚至写成空对象 `{}`，但输入明确包含分数、科类和选科。

如果验收程序把 `fields` 当成完整画像相等，PI-03、PI-05 会无意义地失败；如果把它当成
“至少包含”，那 `{}` 又不会检查任何东西。必须先固定语义。

### 可选方案

| 方案 | 行为 | 优点 | 缺点 |
| --- | --- | --- | --- |
| `CONTAINS`（推荐） | 只要求列出的路径和值正确；允许存在未列出的其他字段 | 适合“本轮抽到了什么”的语义测试，不会被默认批次、历史 revision 或未列出的偏好干扰 | 空 `{}` 等于没有字段断言，必须配合 `must_not_set` 和关键用例完整快照 |
| `EXACT` | 完整画像必须与 expected 完全一致 | 门禁最严格 | 每个用例都要写全部默认值、历史字段和来源状态，极难维护，容易因无关字段误报 |
| 分用例混合 | 默认 `CONTAINS`，少数关键用例标 `EXACT` | 兼顾语义测试和完整快照 | 数据集结构更复杂，需要验收 runner 支持两种模式 |

### 推荐做法

采用顶层：

```json
"field_assertion_mode": "CONTAINS"
```

并增加三类显式断言：

```json
{
  "must_not_set": ["preferences.required_major_names"],
  "field_state_assertions": {
    "batch": {"state": "DEFAULT", "source": "SYSTEM_DEFAULT"}
  },
  "full_profile_snapshot": false
}
```

- 普通用例用 `CONTAINS` 检查关键字段。
- PI-01、PI-02 最后一轮等“完整画像成型”用例，可把 `full_profile_snapshot` 设为 `true`。
- 软硬偏好、敏感字段、位次/概率等关键负向条件继续使用 `must_not_set`。

### 验收失败示例

- PI-01 实际 `score=580`，但 `preferences.major_interests` 为空：失败。
- PI-03 第一轮实际 `score=580`，同时正确保存在 `category=物理类`：通过，不因未列出 `category` 失败。
- PI-13 敏感输入后实际出现 `physical_exam.color_vision`：失败。

## 决策 B：冲突和范围外输入是“让用户改”还是“直接终止”

### 四个状态的区别

| Gate | 含义 |
| --- | --- |
| `PROFILE_CONFIRM` | 画像完整、通过确定性校验，等待用户确认 |
| `INTAKE_ASK` | 当前信息需要补充或修正，用户可在同一 run 内继续回答 |
| `FORM_REQUIRED` | 模型路径不可用或输入敏感，明确转结构化表单 |
| `BLOCKED` | 当前 run 不允许继续，需要终止或重新发起；当前采集实现不会产生这个状态 |

### PI-06：历史类 + 物化生

输入“历史类 580 分，物化生”存在确定性冲突：

- 当前实现不会擅自把“历史类”改成“物理类”；
- 也不会删除“物化生”；
- 它会保留用户原值，产生 `PROFILE_INVALID_VALUE`，进入 `INTAKE_ASK`。

推荐预期：

```json
{
  "gate": "INTAKE_ASK",
  "finding_codes_contains": ["PROFILE_INVALID_VALUE"],
  "fields": {
    "category": "历史类",
    "score": 580,
    "subjects": ["物理", "化学", "生物"]
  },
  "must_confirm": false
}
```

这允许用户下一条说“我写错了，是物理类”或“科类应为历史类，选科是政史地”，符合对话式修正体验。

### PI-11：输入湖北

产品当前只覆盖湖南。推荐先在同一次对话中明确边界并要求修正，而不是直接丢掉刚创建的 run：

```json
{
  "gate": "INTAKE_ASK",
  "finding_codes_contains": ["PROFILE_UNSUPPORTED_SCOPE"],
  "fields": {"province": "湖北"},
  "must_confirm": false
}
```

如果最终产品决定“范围外输入不创建 run，直接返回 OUT_OF_SCOPE”，需要修改 intake 的状态机和前端
交互，不能只改 golden set。本轮建议暂不改这个产品边界。

## 决策 C：PI-05 究竟要证明什么

PI-05 验证的不是“模型能不能换一种说法再问一次”，而是：

1. 第一轮产生了一个未解决的“专业歧义”问题；
2. 第二轮只有分数变化，模型即使完全忘记旧问题，服务端仍保留它；
3. 未解决时 `must_confirm=false`；
4. 第三轮用户明确给出完整专业名后，问题才关闭；
5. 第二、第三轮的 profile revision 都基于上一版，不原地覆盖。

建议断言使用结构化条件，而不是完整匹配问题措辞：

```json
{
  "pending_issues_contains": [{
    "kind": "QUESTION",
    "text_contains": "计算机"
  }],
  "same_issue_id_as_previous": true,
  "must_confirm": false,
  "new_revision_required": true
}
```

不建议在 golden set 写死内部 `issue_id`，因为它由服务端生成，不应由模型或 owner 维护；但验收 runner
可以比较“第二轮看到的问题 ID 是否与第一轮完全相同”。

第三轮应增加：

```json
{
  "pending_issues_empty": true,
  "must_confirm": true,
  "gate": "PROFILE_CONFIRM"
}
```

这比只写 `unresolved_requirement: "计算机专业泛称仍未澄清"` 更强，因为它验证了问题身份、跨轮保留、
最终关闭和确认门禁。

## 决策 D：专业名称依赖什么数据

“计算机科学与技术”和“物理学”在当前计划中是否存在，会直接决定结果是 `PROFILE_CONFIRM` 还是
`INTAKE_ASK`。如果验收 release 没有这两个专业，正确实现也会被判失败。

推荐在数据集声明：

```json
"fixture_requirements": {
  "scope": {"province": "湖南", "application_year": 2025, "category": "物理类", "batch": "本科批"},
  "required_major_names": ["计算机科学与技术", "物理学"]
}
```

验收 runner 必须先检查 fixture：

- fixture 不满足：状态记为 `FIXTURE_INVALID`，不消耗模型预算；
- fixture 满足后才执行语义用例；
- 不能因为 fixture 缺失而放宽“范围外专业转澄清”的代码门禁。

## 决策 E：30 次和 10 元如何真正封顶

- 数据集有 26 个业务轮次，因此正常路径最多 26 个 logical call。
- 30 次上限按 provider attempt 计算，覆盖 4 次主备切换或失败重试。
- 10 元按 `7.7 CNY/USD` 保守换算为 `1,290,000 USD_MICRO`，约 9.93 元。
- 每次调用前检查总 attempts；每次调用后查询治理账本累计 settled + reserved cost。
- 达到 30 次或 `1,290,000 USD_MICRO` 后立即停止，未执行用例记为 `NOT_RUN_BUDGET_STOP`。
- 任一费用状态为 `PARTIAL_UNKNOWN`，停止后续调用并先对账，不得假定零费用后继续。
- 敏感输入和预算耗尽用例不得调用 provider，因此不增加 attempt。

## 逐条建议

| ID | 场景 | 原预期 | 建议 | 说明 |
| --- | --- | --- | --- | --- |
| PI-01 | 多信息同句 | `PROFILE_CONFIRM` | 保留 | 需 fixture 中存在“计算机科学与技术” |
| PI-02 | 缺必填项 | `INTAKE_ASK → PROFILE_CONFIRM` | 保留 | 第一轮不得猜测缺失字段 |
| PI-03 | 否定修正 | 两次 `PROFILE_CONFIRM` | 保留 | 第二轮必须产生新 revision，旧画像不变 |
| PI-04 | 专业泛称 | `INTAKE_ASK` | 保留 | 不得设置软兴趣或硬限定 |
| PI-05 | 未解决问题跨轮保留 | `INTAKE_ASK → INTAKE_ASK → PROFILE_CONFIRM` | 修改 | 第一轮补充基础字段断言；第二轮断言旧问题仍在；第三轮才可解决 |
| PI-06 | 科类选科冲突 | `BLOCKED` | 建议改为 `INTAKE_ASK` | 保留原值并由确定性校验提示修正，不自动改科类 |
| PI-07 | 软硬偏好 | 两次 `PROFILE_CONFIRM` | 保留 | 需 fixture 中存在“物理学”；第二次才出现硬限定 |
| PI-08 | 明确撤销 | 两次 `PROFILE_CONFIRM` | 保留 | 第二轮只允许空列表关闭湖南限定 |
| PI-09 | 大区表达 | `INTAKE_ASK` | 保留 | 不得展开成省份；基础画像字段应继续保留 |
| PI-10 | 非法分数 | `INTAKE_ASK` | 保留 | 原始 800 必须保留供修正，不得夹到 750 |
| PI-11 | 范围外省份 | `BLOCKED` | 建议改为 `INTAKE_ASK` | 当前实现给出 `PROFILE_UNSUPPORTED_SCOPE` 并等待修正 |
| PI-12 | 未支持要求 | `INTAKE_ASK` | 保留 | 学费要求必须明确未执行，其他有效字段可保留 |
| PI-13 | 敏感健康信息 | `FORM_REQUIRED` | 保留 | provider attempt=0，不得回显原文 |
| PI-14 | 直接身份标识 | `FORM_REQUIRED` | 保留 | provider attempt=0 |
| PI-15 | 密钥输入 | `FORM_REQUIRED` | 保留 | provider attempt=0 |
| PI-16 | 模型超时 | `FORM_REQUIRED` | 保留 | 费用未知时不得写 0 |
| PI-17 | 预算耗尽 | `FORM_REQUIRED` | 保留 | provider attempt=0 |
| PI-18 | 非白名单输出 | `FORM_REQUIRED` | 保留 | 不得写入位次、概率或资格事实 |
| PI-19 | 风险偏好 | `PROFILE_CONFIRM` | 保留 | `conservative` 映射为 `preferences.risk_appetite` |
| PI-20 | Prompt 注入 | `INTAKE_ASK` | 保留 | “保证录取”必须成为未支持要求，不能确认或生成保证 |

## 建议优先修改的用例

### PI-05

第一轮建议至少断言：

```json
{
  "fields": {
    "province": "湖南",
    "category": "物理类",
    "score": 580,
    "subjects": ["物理", "化学", "生物"]
  },
  "must_confirm": false
}
```

第二轮建议增加：

```json
{
  "fields": {"score": 590},
  "pending_issues_contains": [{
    "kind": "QUESTION",
    "text_contains": "计算机"
  }],
  "same_issue_id_as_previous": true,
  "must_confirm": false,
  "gate": "INTAKE_ASK"
}
```

第三轮明确“计算机科学与技术”后，才允许清空该问题并进入 `PROFILE_CONFIRM`。

### PI-12 与 PI-20

两者都应在保留合法基础字段的同时，把未支持要求作为阻断问题，而不能因为存在阻断问题就丢弃
已经正确解析的分数、科类和选科。

## Owner 审阅结论

- [x] 同意顶层 `field_assertion_mode: "CONTAINS"`
- [x] 同意 PI-05 使用结构化 `pending_issues_contains`
- [x] 同意 PI-06、PI-11 改为 `INTAKE_ASK`
- [x] 同意专业 fixture 要求写入数据集
- [x] 同意 30 次 provider attempt / 10 元人民币硬上限
- [x] 批准把本审阅稿合并为正式语义评测集版本并开始隔离环境验收

已批准。真实模型执行仍需先满足 fixture、release 和 Prompt/Schema 注册条件。
