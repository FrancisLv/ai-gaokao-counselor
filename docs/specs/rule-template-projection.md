# 规则模板省份投影契约

## 1. 边界

规则模板是学校级语义审核单位；省份投影是规则模板、版本化省份适配器和 release 招生计划快照
共同生成的确定性编译产物。投影不是第二次规则审核，也不能反向修改规则模板。

来源决策：

- [ADR-0036](../adr/0036-cross-province-rule-templates.md)
- [ADR-0043](../adr/0043-versioned-province-adapter.md)
- [ADR-0055](../adr/0055-review-rule-template-once-and-project-province-bindings.md)

## 2. 适用范围

`rule_template.applicability_mode` 只允许：

```text
ALL_PLAN_PROVINCES
LISTED_PROVINCES
EXCLUDED_PROVINCES
```

- `ALL_PLAN_PROVINCES`：适用于学校当年招生计划中出现的全部省份。
- `LISTED_PROVINCES`：只适用于明确列出的省份。
- `EXCLUDED_PROVINCES`：适用于招生计划省份中排除明确省份后的集合。
- 省份限制必须从原文或具名审核结论取得，不能由模型猜测。
- 原文只限制部分省份时进入 `LISTED_PROVINCES`。审核员选择的规则集省份只能与原文
  适用范围取交集，投影任务不得把所选省份反向扩大为规则适用范围。湖南不在“仅北京”
  规则范围内时直接表现为 `NOT_APPLICABLE`，不得阻断湖南规则集。

### 2.1 特殊计划作用范围

规则模板以 `special_plan_names` 保存学校级特殊计划完整名称，`major_selectors` 保持为空；
招生计划表不新增特殊计划字段。省内投影按以下顺序匹配当前省份、科类、批次的计划行：

1. `plan_program_type`；
2. 规范化专业名称；
3. 公共专业备注。

只匹配完整规范短语，保留“计划”等核心词，不使用“外培”等缩写做模糊子串匹配。
`NORMAL`、`OTHER`、`UNKNOWN` 本身不能自动视为任何特殊计划。

空 `major_names` 绝不再代表全部专业；只有
`source_scope_basis=ALL_MAJORS_EXPLICIT` 才可覆盖全部专业。`MAJOR_GROUP` 只有在
唯一专业组上下文时可以作为组选择器。

### 2.2 校内教学单位作用范围

规则模板以 `source_scope_basis=NAMED_ACADEMIC_UNITS` 与 `academic_unit_names` 保存
学院、学部、书院等学校级范围；`major_names` 必须为空。学院不能写入专业选择器，也不能
在规则抽取阶段展开成员专业。

学院成员由独立、不可变的 `academic_unit_resolution` 版本按学校、报考年和规范学院名
解析，成员身份为 `major_name + plan_program_type`，以区分同名但不同计划类型的专业。
解析状态只允许：

- `AUTO_VERIFIED`：当前招生计划的专业名或公共备注明确写出学院名，或已有可核验名册；
- `PROPOSED`：根据章程事实与当前计划推导出唯一候选，必须由 `DATA_GOVERNANCE` 确认；
- `CONFIRMED`：数据治理确认或调整后的可执行成员集合；
- `UNRESOLVED`：证据不足或候选跨招生范围多个专业组，失败关闭；
- `STALE`：依赖变化后不可复用。

投影只把已确认成员中“专业名称 + 计划类型”同时匹配的当前省份计划行纳入绑定。学院
解析未确认时不阻断学校级规则抽取和整份章程审核，但引用该学院的省份投影保持
`PENDING + UNRESOLVED_ACADEMIC_UNIT`；不得用专业名相似度、模型记忆或上一年度映射
补齐。解析成功但本省没有投放任何成员专业时，结果为 `NOT_APPLICABLE`。

### 2.3 专业类别解析的目录身份

专业类别解析的三层模型、自动发现、同名作用域和计划绑定细节见
[专业类别程序化发现与三层解析契约](./major-category-discovery.md)。

`major_class_resolution` 只有取得标准专业类代码时才能绑定
`catalog_version + standard_class_code`。当证据不足以确定具体代码、状态为
`UNRESOLVED`，或处置为 `CONFIRMED_NOT_OFFERED` 时，两者必须保持为空；不能仅因系统
查阅过国家目录就把目录版本写入解析记录。未解析类别继续由数据治理在“范围解析 →
专业类别”中调整成员或确认当前范围未投放，并阻断对应省份投影，而不是让投影任务因
数据库约束失败。

## 3. 投影流程

```text
rule_template
  + province adapter
  + release enrollment_plan snapshot
  + approved alias snapshot
  → deterministic province binding projection
```

对每个 `province + category + batch`：

1. 选择模板适用省份中的招生计划行。
2. 加载目标年份版本化省份适配器；缺失时记录绑定延后，不生成可执行投影。
3. 规范化科类、批次和专业名称，执行确定性的专业匹配。
4. 保存完整匹配、缺失专业、歧义专业、异常簇及适配器身份。
5. 计算计划快照、依赖和投影哈希。

不允许 LLM 直接写入专业代码或最终投影。LLM 只能提供别名和歧义建议；新别名进入已批准
别名库后才参与确定性重算。

特殊计划先在适用省份的完整计划行中确定候选，再服从 ADR-0068 的 V1 类型约束：只有
`NORMAL` / `OTHER` 可形成可执行投影；最终只命中不支持的国家/地方/高校专项时仍返回
`UNSUPPORTED_SPECIAL_PLAN`，不得绕过 V1 限制。

LLM 建议写入 `rule_binding_alias_suggestion`，初始状态为 `PENDING`。建议中的专业代码必须
已经存在于当前招生计划；数据治理员接受建议后仍通过异常簇处置流程形成别名，不直接修改
可执行 DSL。

## 4. 质量分类

```text
CLEAN      完整匹配、无缺失、无歧义、无异常；普通规则可按需质量抽检
HIGH_RISK  完整匹配，但属于体检、单科、性别等高风险规则；人工处理
EXCEPTION  无匹配、部分匹配、歧义、缺失或异常簇；全量人工处理
PENDING    尚未完成确定性分类
NOT_APPLICABLE 当前招生数据修订下无适用计划行，或审核员已确认本省未投放特殊计划
UNSUPPORTED_SPECIAL_PLAN 特殊计划未匹配，或最终只命中 V1 不支持的专项计划
STALE      依赖变化后旧投影不再可执行
```

`sample_status`：

```text
NOT_REQUIRED | PENDING | PASSED | FAILED
```

普通 `CLEAN` 投影默认 `NOT_REQUIRED`。只有 `CLEAN` 投影可进入可选质量抽检；异常和
高风险投影不能通过抽检旁路，仍须全量人工处理。

质量抽检记录保存于 `rule_binding_sample`：

- 初始阶段：抽取 10%，每省至少 5 条；
- 稳定阶段：抽取 2%，每省至少 2 条；
- 抽检按投影哈希确定性选取，重复生成不会创建同一投影的重复样本；
- 未抽检或待复核不阻断省份启用；
- 实际抽检失败会把对应绑定标记为 `sample_status=FAILED`，阻断该规则集启用并暂停已激活
  省份。

执行快照只反映可执行规则与映射内容，不绑定可选质量抽检状态：普通 `CLEAN` 投影在快照
中固定规范化为 `PENDING`，非普通投影固定规范化为 `NOT_REQUIRED`。因此未抽检、发起
抽检或抽检状态更新不会使已签署的查看确认与高风险复核失效；实际抽检 `FAILED` 仍由
readiness 独立阻断启用。

## 5. 依赖与失效

投影依赖至少包含：

- 规则模板语义哈希和模板 ID；
- 模板适用范围；
- release ID；
- 省份、报考年、科类、批次；
- 省份适配器版本和内容 SHA-256；
- 已批准专业别名快照；
- 当前学院专业集合解析快照及本省本数据修订版的学院不投放确认；
- 招生计划行快照 SHA-256。

依赖变化时必须生成新投影。已激活省份的投影依赖发生变化时，省份激活状态自动转为
`SUSPENDED`，原因记录为 `PROJECTION_CHANGED`。

### 5.1 特殊计划不投放确认

适用省份内找不到特殊计划时，投影返回 `NO_MATCH + UNSUPPORTED_SPECIAL_PLAN` 并阻断
该省；若仅命中 V1 不支持专项，则仍为不可执行但不提供“不投放”处置。

对“未找到”场景，审核员可以记录省份级具名处置 `CONFIRMED_NOT_OFFERED`：

- 记录绑定当前 `rule_set_id`、`template_id`、`province`、`application_year` 和
  `data_revision_id`；
- 仅解除该招生数据修订版的匹配阻断，不得解释成全部专业；
- 计划内容变化产生新 `data_revision_id` 后，旧确认自动失效并重新阻断；
- 不恢复通用省份映射异常簇面板，不与其他专业映射异常混用；
- 确认后对应绑定变为 `NOT_APPLICABLE`，可继续发布/启用规则集。

### 5.2 校内教学单位不投放确认

学院专业集合已确认、但当前省份没有投放任一成员专业时，投影直接返回
`NOT_APPLICABLE`。对尚未解析的学院范围，`DATA_GOVERNANCE` 可以按省份记录绑定当前
招生数据修订版的“校内教学单位不投放确认”：

- 确认只作用于当前 `normalized_unit_name + province + data_revision_id`；
- 若当前省份仍存在该学院的已知成员专业，后端拒绝确认，不能用人工处置覆盖真实投放；
- 数据修订变化后旧确认失效，学院重新进入待处理状态；
- 依赖哈希只纳入当前规则引用、当前省份和当前修订版的确认，其他省份或学院的确认不得
  使无关投影失效。

## 6. 省份激活

统一不可变 release 可包含多个省份投影，每个省份独立维护：

```text
PENDING | ACTIVE | SUSPENDED
```

激活门禁：

- 该省至少存在一条投影；
- 投影质量只允许 `CLEAN`、`HIGH_RISK`（人工复核通过）及 `NOT_APPLICABLE`；
- 不存在异常、待处理或失效投影；
- 高风险投影已全部完成当前投影绑定内容的具名复核；身份校验兼容 ADR-0097 前不含
  `data_revision_id` 的旧签名，但招生计划、专业组或专业映射内容变化后旧复核仍失效；
- 不存在实际质量抽检的 `sample_status=FAILED`；
- 规则集已发布且当前执行快照已完成发布前查看确认；
- 适配器版本和 SHA-256 完整且一致；
- 计划快照依赖完整。

未生成抽检、抽样待复核或 `CLEAN` 投影默认 `NOT_REQUIRED` 均不阻断启用；异常投影或未
完成复核的高风险投影存在时必须阻断激活。

运行期资格加载必须检查 `rule_province_activation`。没有 `ACTIVE` 记录的省份返回
`RULE_PROVINCE_NOT_ACTIVE`，不得回退加载该 release 下其他省份的规则。

管理命令：

```bash
rule-admin activate-rule-province \
  --release-id <release> \
  --province 湖南 \
  --application-year 2025 \
  --actor <employee> \
  --reason <reason>

rule-admin suspend-rule-province \
  --release-id <release> \
  --province 湖南 \
  --application-year 2025 \
  --actor <employee> \
  --reason <reason>
```

抽样管理接口：

```text
GET  /v1/admin/rule-province-projections?release_id=...
GET  /v1/admin/rule-binding-samples?release_id=...&province=...&application_year=...
POST /v1/admin/rule-binding-samples:generate
POST /v1/admin/rule-binding-samples/{sample_id}:review
```

## 7. 失败关闭

- 缺少适配器：不生成投影，记录绑定延后。
- 非 `ALL_MAJORS_EXPLICIT` 且没有有效专业/专业组/特殊计划选择器：返回阻断，
  不得兜底为全部专业。
- 原文范围不含当前省份：返回 `NOT_APPLICABLE`，不得创建扩围绑定或阻断其他省份。
- 特殊计划名称未在计划类型、专业名和公共备注中找到：返回
  `UNSUPPORTED_SPECIAL_PLAN`；只有审核员确认本省当前计划不投放后才转为
  `NOT_APPLICABLE`。
- 校内教学单位成员尚未确认或无法唯一解析：返回
  `PENDING + UNRESOLVED_ACADEMIC_UNIT`，不得扩大为全部专业，也不得把学院名称按普通
  专业名模糊匹配。
- 适配器损坏或身份冲突：拒绝生成投影。
- 投影未通过门禁：省份保持 `PENDING` 或 `SUSPENDED`。
- 运行时只加载已激活省份的 `RuleVersion`，未激活省份必须返回 `UNKNOWN` 或不可推荐。
