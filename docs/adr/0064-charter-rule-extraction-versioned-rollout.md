# 0064 · 章程规则抽取使用签字 golden gate 与版本化 rollout policy

- 状态：已接受（2026-12-07）
- 决策者：Francis
- 关联：ADR-0005、ADR-0033、ADR-0056、ADR-0062、ADR-0063

## 背景

`legacy-v1` 与 `source-unit-v1` 已通过同一高层 seam 返回完整结果，但进程级
`--extraction-version` 只能表示一次启动参数，不能证明 golden set、真实影子差异、critical
失败处置和回退演练已经满足切换条件，也无法审计某个新批次为什么选择该版本。

## 决策

1. 抽取 golden set 是不可变数据资产。未签字版本只输出诊断和 fixture baseline，门禁状态必须
   为 `BLOCKED_PENDING_SIGNOFF`。
2. 高风险规则 recall、越界范围、不可定位证据和未闭合单元使用绝对门禁，不允许被 precision、
   平均召回或 case 平均分抵消。
3. 新旧抽取影子对比必须绑定同一真实来源和计划快照，并输出具体差异、失败单元和原因。影子
   结果不能写正式批次、规则集、投影任务或 release。
4. 新批次版本由数据库 `charter_rule_extraction_rollout_policy` 决定。`LEGACY`、`SHADOW`、
   `SOURCE_UNIT` 是版本化 policy；同一时刻最多一个 ACTIVE，缺失、未知或重复 ACTIVE 失败关闭。
5. policy 只影响之后创建的批次。历史批次继续按已固化契约读取；已发布 release 不受切换影响。
6. 回退通过创建新的 `LEGACY` policy 完成，前一个 policy 只能由 ACTIVE 转为 SUPERSEDED，
   不原地修改历史 policy、历史批次或 release。
7. `SOURCE_UNIT` 激活要求签字 golden set、真实影子人工 PASS、critical diff 全部处置和回退
   演练 PASS；单批 readiness 仍按 ADR-0056/#59 独立执行。

## 被否决的备选

- **用进程环境变量直接切换**：没有 eval、影子、操作者和回退审计身份。
- **fixture 通过即正式切换**：fixture 只证明结构行为，不证明真实模型或真实章程质量。
- **修改历史批次记录切换版本**：破坏不可变性和历史复现。
- **一个 ACTIVE policy 直接原地改 mode 回退**：无法审计切换时间线和操作责任。
- **golden 总平均通过即放行**：会把高风险漏抽和扩围隐藏在平均分下。

## 后果

切换和回退都留下新 policy 版本与操作证据；默认仍可保持 LEGACY。真实签字、真实模型评测、
真实影子人工核对和 2811 份重抽作为运营交接，不由本决策冒充完成。
