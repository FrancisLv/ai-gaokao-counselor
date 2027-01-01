# 2025 招生章程规则抽取试点报告

## 结论

已完成真实 DeepSeek `rule_extract` 的 20 份文档级试点。最终 v5 契约引入了受控画像字段
目录、当年招生计划专业映射、严格 typed AST 和确定性候选校验；结构不合规、字段语义近似
替代或计划范围不匹配的候选会进入 `NEEDS_REVIEW`，不会成为可发布的 `PENDING` 规则。

本轮没有自动批准任务、没有签署 `FULL` 覆盖、没有发布规则。真实审核决定仍由具名
`RULE_REVIEWER` 完成。

## 试点范围

| 项 | 结果 |
| --- | --- |
| 文档级试点 | 20 份 |
| v5 配置 release | `rel_charter_extract_2025_v5` |
| Prompt / Schema | `m8_rule_extract@v5` / `m8_rule_extract_v1@v5` |
| 模型 | `deepseek-v4-pro`，fallback `deepseek-flash` |
| 汇总批次 | `charter_import_a71b0ea692bacfe1` |
| 汇总文档 | 15 |
| 汇总候选 | 188 |
| 汇总批次状态 | 15/15 `REVIEW_READY` |

前四次单文档试运行分别暴露并修复了以下问题，旧配置版本保留为不可变审计记录：

1. v1：公开章程正文被通用敏感信息规则拒绝。
2. v2：模型使用了未注册字段和错误的表达式键。
3. v3：数值、AST 已修正，但部分条件被错误映射到近似字段或漏掉专业范围。
4. v4：加入招生计划专业映射，但专业组格式和“单色识别不全”仍需确定性保护。
5. v5：最终验证通过，作为当前试点配置。

## v5 候选结果

15 份汇总批次共生成 188 条候选：

| 分类 | 编译状态 | 数量 |
| --- | --- | ---: |
| `HARD_REQUIREMENT` | `PENDING` | 74 |
| `HARD_REQUIREMENT` | `NEEDS_REVIEW` | 6 |
| `ADVISORY` | `NEEDS_REVIEW` | 4 |
| `UNSUPPORTED` | `NEEDS_REVIEW` | 23 |
| `NOT_RELEVANT` | `NEEDS_REVIEW` | 81 |

`PENDING` 仍表示“等待人工审核”，不是已批准或可发布。`NEEDS_REVIEW` 表示确定性校验已发现
字段、表达式、专业范围或原文语义问题。

### 失败关闭与降级

首都医科大学首次抽取时有 1 个文件因部分 chunk 模型输出不符合 Schema 而失败。重试后仍出现
同类问题时，worker 将具体 chunk 记为：

```text
clause_classification = UNSUPPORTED
compile_status = NEEDS_REVIEW
compile_reason = RULE_EXTRACT_SCHEMA_REJECTED
```

原文和哈希仍被保留，其余 chunk 继续抽取，最终该文件也进入 `REVIEW_READY`。这样既不会把
格式错误当成有效规则，也不会因一个 chunk 丢弃整份章程。

### 调用成本

15 份汇总批次实际消耗约 42.95 万 provider tokens，按当时价格账本约 0.6277 USD（历史
原始口径；当前新账本统一使用 `CNY_MICRO`）。该数值只覆盖
这批 15 份文档，不包含前四次契约调试试运行。

## 聚合审核

早期单文档试运行用于验证契约；最终 worker 已改为同一个章程导入批次共享一个 staging
release 和 `rule_extraction_batch`，避免全量时产生每份章程一个审核计划。

使用两份新章程完成聚合实测：

| 项 | 结果 |
| --- | --- |
| 章程导入批次 | `charter_import_0e762371f83580ab` |
| 共享 release | `rel_charter_import_66151eb92ddae3e336d6` |
| 共享抽取批次 | `e4b00d50-6f6e-4a57-90f3-1bb8b3c9ea24` |
| 审核计划 | `review_f0b54ff24e2ff7b2` |
| 候选 | 26 |
| `EXCEPTION` | 14 |
| `INFORMATIONAL / SAMPLE` | 12 |
| `AUTO` | 0 |

`AUTO=0` 是当前策略的预期结果：自动审核尚未经过影子基线和签字政策开启。后续人工工作应集中在
14 条异常任务和 12 条质量样本，而不是逐 chunk 浏览全部原文。

## 确定性保护

当前 worker 在候选入库前执行以下检查：

- 字段必须来自 release 绑定画像目录；
- `rule_key`、`reason_code` 必须稳定且格式合法；
- 表达式只接受 `op/left/right/child/field/value/values/subject_req`；
- `required_profile_fields` 必须与实际引用字段完全一致；
- 专业组和专业代码必须存在于湖南 2025 本科批招生计划；
- 专业组括号差异可安全规范化，专业名称不能冒充专业代码；
- 原文必须出现引用字段对应的事实类型；
- “单色识别不全”、婚姻、年龄、左利手、镜片度数等无精确字段条件不能映射到近似字段。

## 尚未完成

- 真实 `RULE_REVIEWER` 尚未对 14 条异常任务作出决定；
- 质量样本尚未审核，覆盖证明尚未签署；
- 规则尚未晋级、发布或绑定最终正式 release；
- 15 份汇总批次使用聚合改造前的单文档抽取批次，因此仅用于契约质量统计；
- 新的聚合 worker 只完成 2 份文档实测，尚需在正式全量抽取前做更大规模容量验证。
