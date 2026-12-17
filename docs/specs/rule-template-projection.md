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

LLM 建议写入 `rule_binding_alias_suggestion`，初始状态为 `PENDING`。建议中的专业代码必须
已经存在于当前招生计划；数据治理员接受建议后仍通过异常簇处置流程形成别名，不直接修改
可执行 DSL。

## 4. 质量分类

```text
CLEAN      完整匹配、无缺失、无歧义、无异常；普通规则可按需质量抽检
HIGH_RISK  完整匹配，但属于体检、单科、性别等高风险规则；人工处理
EXCEPTION  无匹配、部分匹配、歧义、缺失或异常簇；全量人工处理
PENDING    尚未完成确定性分类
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
- 招生计划行快照 SHA-256。

依赖变化时必须生成新投影。已激活省份的投影依赖发生变化时，省份激活状态自动转为
`SUSPENDED`，原因记录为 `PROJECTION_CHANGED`。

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
- 适配器损坏或身份冲突：拒绝生成投影。
- 投影未通过门禁：省份保持 `PENDING` 或 `SUSPENDED`。
- 运行时只加载已激活省份的 `RuleVersion`，未激活省份必须返回 `UNKNOWN` 或不可推荐。
