# ADR-0134：Agent 轨迹 release 使用独立评测证据配置

## 状态

已采纳，2026-12-30。

## 背景

现有 `REPORT_EXPLAIN` 与 `READONLY_INQUIRY` 激活配置验证最终回答质量，但不能
同时证明 FR-28 Agent 的工具路径、参数绑定、停止条件、费用边界、故障恢复和相对
上一基线的变化。当前 active release 与历史签核证据必须保持不可变，不能为了新
门禁追溯补跑或改写。

## 决策

1. 新增独立证据配置 `AGENT_TRAJECTORY_EVAL`，不修改已有 release、历史
   EvalRun、当前 active release 或旧配置。
2. 该配置保留算法 golden、分布门禁与人工发布签核，并要求以下轨迹证据：
   - 目标 release 的已签核真实模型主集
     `agent-trajectory-eval-run-v1`；
   - 目标 release 的已签核故障注入恢复结果，独立统计且不得冒充真实模型质量；
   - 当前与上一基线的 `agent-trajectory-baseline-signoff-v1`；
   - 可从两份已签核 EvalRun 复算的
     `agent-trajectory-baseline-diff-v1`；
   - `versioned-agent-trajectory-release-signoff-v1` 人工发布签核。
3. 主集和故障 EvalRun 必须已持久化到 `eval_run_record`，与分布门禁使用相同、
   非全零的干净 Git 身份。主集必须保留有效的同 run 查询引用、完整人工审阅和
   费用确认；`CONTRACT_STUB`、未签核数据集、缺失/过期引用、篡改指标或摘要、
   跨 release、错误代码身份和未确认费用全部失败关闭。
4. 轨迹证据在 operation 中仍以单一 `AGENT_TRAJECTORY_EVAL` 类型审计；故障结果
   与基线 diff 的文件哈希、EvalRun 身份和摘要嵌套在该证据身份中，避免破坏旧
   profile 的精确类型集合。
5. 新增 `activate-agent-trajectory-eval` 与 Makefile 入口。所有 activation
   CLI 支持 `--dry-run`，只读校验并返回明确 `evidence_profile`；状态查询根据
   active release 最近一次 `ACTIVATE` 证据推导同名字段，旧无记录 release 返回
   `LEGACY_UNVERSIONED`。
6. `REPORT_EXPLAIN`、`READONLY_INQUIRY`、追加式操作账本和历史回滚规则保持不变。

## 后果

- 未来 FR-28 release 无需复用旧 report-explain 或只读查询签核，也不能以
  `CONTRACT_STUB` 或任意草稿数据解锁。
- 基线指标、案例回退和代码/数据集身份变化都有可复算审计依据；人工签核同时
  绑定所有原始证据文件。
- 激活前可以先运行无数据库写入的 dry-run，数据库写入仍只在同一事务中完成
  `PUBLISH` 与 `ACTIVATE`。
- 故障数据集仍需在正式发布前完成独立签核；本次实现只提供门禁和测试，不代替
  人类签核，也不激活任何 release。

## 被否决的备选

- **把轨迹评测伪装成 `READONLY_INQUIRY_EVAL`：** schema、故障分母和基线 diff
  无法被旧门禁验证，并会混淆审计类型。
- **只校验最终 EvalRun 指标，不读取故障结果与基线 diff：** 无法发现恢复路径、
  工具路径或相对基线的回归。
- **把故障结果并入主集质量分母：** 会混算真实模型质量与确定性恢复证明。
- **追溯修改当前 active release 或已签核 v0.1.1 文件：** 破坏不可变审计链。
