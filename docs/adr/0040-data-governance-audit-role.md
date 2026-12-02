# 0040 · 数据治理使用独立角色处理数据类审计发现

- 状态：已接受（2026-11-30）
- 决策者：Francis
- 关联：ADR-0032、ADR-0038、ADR-0039

## 背景

ADR-0038 把招生计划映射歧义和缺少受控画像字段分流到数据治理队列，但当时只有
`RULE_REVIEWER` 和 `RULE_PUBLISHER` 两种角色，数据问题无法由责任人正式关闭，审核流程仍会
停在无人可处理的阻断项上。

## 决策

1. 新增内部员工角色 `DATA_GOVERNANCE`，只能处理
   `AMBIGUOUS_MAPPING`、`UNSUPPORTED_FACT` 两类数据治理发现。
2. 数据治理角色使用 `DATA_HANDLED` 处置，必须填写理由；不能使用
   `NO_RULE_REQUIRED`、`COVERED_BY_RULE` 或 `RULE_CREATED`，不能批准规则、签署覆盖或发布。
3. `MISSING_REQUIREMENT`、`WRONG_SCOPE`、`WRONG_FIELD` 仍只允许 `RULE_REVIEWER` 处置，
   不能使用 `DATA_HANDLED`。
4. `SubmitRuleReview` 在单事务内按每条 finding 的实际类型校验处置结论和操作者角色；
   混合提交要求操作者同时具备所需角色。
5. `DATA_HANDLED` 仍是追加式审核结果，绑定当前计划和证据快照，不复制或重建计划。
6. 角色只能通过内部 `rule-admin grant-admin-role` CLI 授予或撤销。

## 后果

- 数据治理发现拥有明确责任方，审计记录可区分规则审核结论和数据修复确认。
- 审核员不能通过“无需规则”掩盖数据能力缺口。
- 数据治理角色不会获得规则生命周期、覆盖签字或发布权限。
- 迁移 70 扩展 `admin_account_role` 和 `rule_audit_resolution` 的约束。

## 被否决的备选

- **让规则审核员继续关闭数据问题**：责任与权限不匹配。
- **让数据治理角色复用 `NO_RULE_REQUIRED`**：会混淆“无需规则”和“数据已处理”。
- **数据治理直接发布规则**：越过规则审核与发布门禁。
- **只做 UI 分流、不校验后端权限**：调用方可绕过角色边界。
