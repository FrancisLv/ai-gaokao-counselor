# Eligibility Advisory Contract

| 项 | 内容 |
| --- | --- |
| 版本 | v1.1 |
| 状态 | 已实现，湖南农业大学第十六条完成端到端验收 |
| 上游 | [PRD FR-18](../prd.md)、[ADR-0072](../adr/0072-display-structured-eligibility-advisories.md) |
| 关联 | [Eligibility Rules Contract](./eligibility-rules-contract.md)、[Charter Import Contract](./charter-import-contract.md)、[Evidence Contract](./evidence-contract.md) |

## 1. 目标与边界

本规格定义招生章程中非硬性、但考生应在填报前知悉的**资格风险提醒**。典型原文包括
“谨慎填报”“慎重报考”“不适宜”等。

资格风险提醒：

- 是用户可见的学校级提醒；
- 引用章程原文和当前招生计划专业；
- 不生成 `RuleVersion`；
- 不产生 `PASS / FAIL / UNKNOWN`；
- 不过滤、重排或阻断专业及院校专业组；
- 不触发画像补问或强制确认；
- 不改变录取概率、志愿表风险摘要或算法候选身份。

## 2. 领域模型

### 2.1 EligibilityAdvisory

学校级、与具体省份专业代码无关的提醒模板。

```text
EligibilityAdvisory
  advisory_id: stable string
  advisory_key: stable ASCII string
  revision_id: UUID
  source_unit_id: string
  kind: HEALTH | LANGUAGE
  condition_text: string
  message: string
  severity: CAUTION
  scope_basis: ALL_MAJORS_EXPLICIT | NAMED_MAJORS | POLICY_SCOPED
  major_names: string[]
  audience_field: string | null
  audience_values: string[]
  evidence_refs: EvidenceRef[]
  review_status: DRAFT | APPROVED | REJECTED
```

约束：

- `severity` 在 V1 只有 `CAUTION`，不制造高中低精度。
- `kind=HEALTH` 表示体检健康提醒；`kind=LANGUAGE` 表示外语语种、英文教材或英语授课等
  语言相关提醒。
- `audience_field/audience_values` 仅用于展示个性化，不用于资格裁决。
- `scope_basis=ALL_MAJORS_EXPLICIT` 时必须提供明确的全专业原文证据。
- `scope_basis=NAMED_MAJORS` 时专业名称必须逐字来自原文或由原文引用关系确定性继承。
- `scope_basis=POLICY_SCOPED` 时原文使用“相关专业”等政策转引表述，必须绑定一个或多个
  已审核共享政策条款，`major_names` 为空，不生成招生计划专业绑定。
- `message` 必须能从原文和结构化字段确定性渲染，不得添加诊断或录取结论。

### 2.2 EligibilityAdvisoryBinding

将学校级提醒确定性绑定到某个 release 的当年招生计划专业。

```text
EligibilityAdvisoryBinding
  advisory_binding_id: UUID
  advisory_id: string
  release_id: string
  province: string
  application_year: int
  category: string
  batch: string
  major_group: string
  major_code: string
  major_name: string
  dependency_sha256: string
```

绑定失败、专业名称歧义或依赖哈希变化时阻断发布；不得静默扩大成通用专业警告。
湖南 2025 计划适配器 `hunan-2025-v2` 对已审核的原文别名做确定性规范化：
“数据与大数据技术”映射为计划名称“数据科学与大数据技术”，两处
“（含中外合作办学）”在 V1 普通计划范围内映射到对应基础专业名称；原文证据保持不变。

### 2.3 原文引用继承

“除上述专业外，还包括……”必须解析为对前序提醒专业范围的明确引用。系统保存继承来源和
两条原始证据，审核的是合并后的最终专业集合。

## 3. 抽取与审核

1. 纯提醒来源单元使用 `ADVISORY` 处置；同一条款若同时包含硬规则和提醒，使用 `RULE`
   处置并同时保留 `rules` 与 `advisories`，两者独立校验和持久化。
2. 来源单元模型对提醒返回零到多条提醒对象；具有两个独立条件时返回两条。已发布的 v5
   传输 Schema 仍只发送 `HEALTH`，运行器可按条件文本把外语语种/授课语言提醒确定性归类
   为 `LANGUAGE`，不改变模型输入契约。
3. 确定性校验器验证证据 span、专业名称、全专业依据和引用继承。
   `POLICY_SCOPED` 还需验证政策身份唯一，并确认每个明确引用的政策条款都存在。
4. 审核页使用独立的“资格风险提醒”任务卡，不进入硬规则任务或覆盖类型签字。
5. 审核员确认提醒条件和最终专业范围；未审核提醒阻止章程规则集批准。
6. 提醒文案错误或范围错误时使用重新抽取或不可变修订，不改写已发布提醒。提醒重抽使用
   `MISSING_ADVISORY` 并只提交明确选中的来源单元；任务必须产生结构化提醒才可成功，
   不得要求同时生成硬规则候选。
7. 同一 `ADVISORY` 来源单元若没有生成任何可审核提醒，则抽取审核未完成。

## 4. 个性化匹配

画像匹配只决定“突出、一般、隐藏”三种展示状态，不决定资格状态。

| 画像状态 | 展示 |
| --- | --- |
| 明确命中提醒条件 | 突出显示“与你的信息相关” |
| 明确不命中且字段语义与条件完全一致 | 隐藏该提醒 |
| 未知、拒绝回答或字段无法精确表达 | 展示一般提醒 |

软提醒不得发起 `BACKFILL_ASK`。展示匹配由 orchestrator 读取已确认画像和 release 绑定后
确定性计算。

## 5. 页面与报告展示

### 5.1 正式报告专业组

- 汇总项按“命中提醒的唯一专业数”计算，而不是提醒条数。
- 示例：`3 个专业有体检提醒`。
- 专业名称后紧邻显示提醒标识，并位于“默认”等专业状态标签之前。`HEALTH` 显示
  `体检提醒`，`LANGUAGE` 显示 `语种提醒`，混合类型显示 `填报提醒 ×N`；同一类型多条
  时显示 `体检提醒 ×2`。
- 桌面端 hover 或键盘 focus、移动端 tap 标识时展示同一个紧凑浮层；不再通过点击展开
  撑高专业行。浮层只展示规则本身，不重复提醒文案、原文摘录或免责声明。
- 规则文本包含已绑定专业名单时，展示层确定性缩短，例如“色盲、色弱谨慎填报的专业：
  生物工程、农学……”显示为“色盲、色弱谨慎填报。”；无法可靠缩短时回退展示完整
  `condition_text`。完全重复的规则只展示一次。
- 画像明确命中时标识使用更醒目的警示色，浮层显示“与你的信息相关”；画像未知时保持
  一般提醒样式；明确不命中时隐藏。
- 所有专业级提醒都不得改变 `selectable`、`recommended` 或排序。
- 报告提醒与推荐候选必须优先按 `university_id` 匹配学校；学校主数据中的
  `enrollment_code` 与当年招生计划中的 `university_code` 属于不同编码体系，不能直接
  相等比较，否则会把已绑定提醒全部误过滤。

### 5.2 全校提醒

`ALL_MAJORS_EXPLICIT` 提醒只在报告的“填报提醒”区域展示一次，并在学校详情页保留入口；
不在每个院校专业组或专业行重复。

`POLICY_SCOPED` 提醒同样只在报告级展示一次，范围文案为“按相关政策条款核对拟报专业”；
不得展示成“全部专业”，也不进入专业级摘要或组级标签。

### 5.3 志愿草稿

- 拟填专业行展示该专业的提醒。
- 草稿摘要按已经选择的拟填专业计算唯一提醒专业数。
- 提醒不影响草稿保存、专业组数量、冲稳保摘要或风险确认。

### 5.4 PDF

PDF 与打印版无法使用 hover，继续完整展示已保存草稿中拟填专业适用的提醒规则、提醒文案
和“依据学校招生章程提醒，最终以学校审核为准”的说明。专业级提醒的原文摘录继续保留在
证据包与审计数据中，不因交互页精简而删除。

### 5.5 文案与可访问性

- 使用单一视觉级别 `CAUTION`，采用中性文字和图标，不只依赖颜色。
- 画像明确命中时使用更强的 `MATCHED` 警示色和“与你的信息相关”文字，不只依赖颜色。
- 提醒标识是可聚焦按钮；键盘 focus 展示同一浮层，`Esc` 关闭；触屏 tap 切换显示。
  按钮可访问名称包含提醒类型、命中状态和规则正文。
- 浮层挂载在页面顶层并按视口定位，不能被专业表格滚动容器裁切；滚出视口或触发重绘后
  自动关闭。
- “提醒不表示系统判定你不符合报考资格”的说明由报告风险提示、学校级提醒和 PDF 承担，
  专业 hover 不重复长免责声明。

## 6. 报告载荷

正式报告至少增加：

```text
section.advisories[]:
  advisory_id
  kind
  label
  message
  condition_text
  scope
  evidence
  personalization: MATCHED | GENERIC

section.advisory_summary:
  affected_major_count
  advisory_count

major.advisories[]:
  advisory_id
  label
  condition_text
  display_state: MATCHED | GENERIC | SUPPRESSED
```

提醒事实与原文证据进入正式证据包；模型叙事不得改写提醒条件、专业范围或个性化状态。

## 7. 湖南农业大学第十六条映射

| 原文 | 范围 | 个性化字段 | 展示 |
| --- | --- | --- | --- |
| 第 1 项：患有《指导意见》第一条六大类疾病，所有专业谨慎填报 | 全校专业 | 无匹配字段 | 报告级提醒一次，一般展示 |
| 第 2 项：色盲、色弱谨慎填报的 18 个专业 | 18 个具名专业 | `physical_exam.color_vision` | 组级汇总 + 专业行 |
| 第 3 项前段：不能识别指定颜色者，除第 2 项专业外另加 8 个专业 | 第 2 项 18 个专业 + 8 个专业，共 26 个 | `physical_exam.color_discrimination` | 组级汇总 + 专业行 |
| 第 3 项后段：不能识别显示器颜色数码、字母者，3 个专业 | 计算机科学与技术、智能科学与技术、原文“数据与大数据技术” | `physical_exam.color_discrimination` | 组级汇总 + 专业行；原文名称与当年计划名称不能精确匹配时必须审核绑定 |
| 末尾：原则上不予录取健康状况不符合相关专业要求者 | 条件与范围不明确 | — | 不生成提醒，保留 `UNSUPPORTED` 人工异常 |

第 2 项与第 3 项前段存在专业重叠时，专业行显示两项提醒；专业组摘要只按唯一专业计数。

## 8. 不变量

1. 提醒不是规则，任何提醒都不得进入资格表达式求值。
2. 提醒不得改变候选身份、专业可报状态、概率、排序或草稿风险摘要。
3. 用户可见提醒必须绑定同 release 的专业和可验证原文证据。
4. 未知画像只能得到一般提醒，不能推断用户命中风险。
5. 所有提醒审核和发布记录必须具名、不可变、可追溯。
