# 0118 · 已发布规则集继续携带时保留已复核的高风险结论

- 状态：已接受（2026-12-25）
- 决策者：Francis
- 关联：ADR-0033、ADR-0097、ADR-0098、ADR-0117

## 背景

每次发布新的章程规则集，`prepareCharterRuntimeRelease` 都会基于最新运行时配置生成一个
轻量 release，并把它携带的所有 `PUBLISHED` 规则集继续放入该 release。省份启用计划随后
要求这个 release 内涉及当前省份的全部规则集均达到 `ready_for_activation`。

安徽医科大学 2025 年规则集发布后，它所在的湖南 release 同时携带另外 3 所学校的已发布
规则集。安徽医科大学自身已经满足启用条件，但旧规则集的审批快照在当前代码和依赖快照
下无法重新计算为同一哈希，导致 `approval_valid=false`。原实现又在
`approval_valid=false` 时直接把 `high_risk_passed_count` 置为 0，没有使用这些规则集
已经存在、且与当前高风险投影哈希精确匹配的 `PASSED` 复核记录，最终错误产生
`HIGH_RISK_REVIEW_REQUIRED`，让整个湖南 release 无法启用。

## 决策

1. **已发布规则集不再因重复计算审批快照失配而隐藏已有高风险复核。**
   - `charterRuleSetReadiness` 对 `PUBLISHED` 规则集始终读取当前执行快照，并按当前
     高风险绑定哈希查找 `charter_rule_high_risk_review` 中的 `PASSED` 记录；
   - `approval_valid` 仍按真实审批快照计算并保留原值，不伪造为 `true`；
   - 已发布规则集只有高风险绑定哈希确实变化、复核为零或执行快照不一致时才阻断启用。
2. **继续严格要求全部高风险投影通过具名复核。**
   - `HighRiskPassedCount` 必须等于当前省份的 `HighRiskCount`；
   - 高风险哈希继续包含计划快照、投影哈希、匹配专业及专业类别解析/投影版本；
   - 不删除、重写或自动伪造历史复核记录。
3. **新规则集发布仍要求本次审批快照完整有效。**
   - `validateCharterRuleSetPublication` 对首次发布的新规则集保持现状；
   - 本决策只影响已经 `PUBLISHED`、被后续轻量 release 原样携带的规则集。
4. **不改变 release 携带全部已发布规则集的结构。**
   - 不新增数据库迁移，不拆省份 release，也不把旧规则集从运行清单移除；
   - 每个被携带规则集仍保存在 manifest 与执行快照中，可追溯、可审计。

## 被否决的备选

- **每次发布新规则集后要求所有旧规则集重新审批**：会把单校更新扩大为全量人工审批，
  且无法解释旧规则集语义未变。
- **只校验被启用的新规则集，跳过同 release 旧规则集**：会让 manifest 与真实运行规则
  集合不一致，也丢失高风险复核门禁。
- **仅凭 `approval_valid=false` 直接阻断启用**：审批快照会受无关依赖和版本化快照计算
  变化影响，不是高风险复核本身失效的证据。
- **把 `approval_valid` 直接改成 `true`**：会掩盖审批快照漂移并破坏审计语义。
- **删除或重写旧的 `PASSED` 记录**：破坏不可变审计与历史回放。

## 后果

- 安徽医科大学规则集启用湖南时，同 release 的旧规则集能基于匹配的已通过高风险记录
  参与 manifest，启用计划不再被错误标为 `HIGH_RISK_REVIEW_REQUIRED`。
- 任何高风险投影内容真正变化时，绑定哈希仍会变化，旧复核不会继续生效。
- 已发布规则集仍保留真实 `ApprovalValid` 与执行快照，不引入数据库迁移。
