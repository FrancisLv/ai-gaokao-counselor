# ADR-0132：只读查询 release 使用独立真实评测证据配置

## 状态

已采纳，2026-12-29。

## 背景

受控只读查询 release 需要绑定新的对话意图 Prompt/Schema、真实政策快照和
`readonly-inquiry-eval-run-v1` 真实模型评测。现有版本化 release 激活门禁只接受
`report-explain-eval-run-v2`、解释真实模型基线状态和五类签核证据。

如果把本次 45 条真实评测伪装成旧的 report-explain EvalRun，或复用历史
`v0.2.6` 签核，会破坏证据身份与代码、release、数据集之间的不可变绑定。
为了激活只读查询 release 再重复执行一套未变化的 report-explain 真实评测，
也不会增加目标功能的验证强度。

## 决策

1. 保留现有 `REPORT_EXPLAIN` 五类证据配置，不修改其任何校验。
2. 新增 `READONLY_INQUIRY` 正式证据配置，要求：
   - 已签核算法 golden；
   - 与目标 release 参数一致且 PASS 的算法分布门禁；
   - 绑定目标 release、契约、代码身份和数据集的
     `readonly-inquiry-eval-run-v1`；
   - 该 EvalRun 已完成费用授权、真实模型执行、人工逐条审阅、
     `hard_gate=PASS`、`release_gate=PASS`、`authoritative_quality=true`；
   - 已持久化到 `eval_run_record`，且数据库列与 payload 身份一致；
   - `versioned-readonly-inquiry-release-signoff-v1` 人工签核。
3. 只读查询证据与算法分布门禁必须在同一干净 Git 提交上生成；Git SHA 不一致、
   工作树脏、release/契约/数据集不匹配均失败关闭。
4. 激活前仍校验目标 release 的 manifest、政策快照和已注册报告解释契约，并额外
   校验 EvalRun 契约中记录的对话意图 Prompt/Schema 在目标 release 中为 ACTIVE。
5. 激活使用显式命令 `activate-readonly-inquiry`；操作记录仍写入同一
   `runtime_release_operation`，并在证据引用中保留 `READONLY_INQUIRY_EVAL`。
6. 回滚、追加式审计、历史 release 和报告不可变规则保持不变。

## 后果

- 只读查询功能无需重新调用模型或复用旧 report-explain 签核，即可完成正式激活
  前校验。
- 激活审计会明确区分 `REPORT_EXPLAIN` 与 `READONLY_INQUIRY` 两种证据配置。
- 仍然必须满足算法 golden、分布门禁、真实模型质量、人工审阅、数据库持久化和
  人工签核，没有增加无证据放行路径。
- 每次 release 的真实模型证据仍独立生成；本次 EvalRun 不能跨 release 复用。

## 被否决的备选

- **把只读查询 EvalRun 作为 report-explain 证据传入旧命令：** 两种 schema 和
  数据集契约不同，会被误分类或需要削弱完整性校验。
- **直接复用 `report-explain-hunan-2025-v0.2.6` 的真实模型证据：** 其 release、
  代码身份和目标功能均不匹配，不能证明本次只读查询改动。
- **为了激活只读 release 重跑一套未变化的 report-explain 真实评测：** 增加模型
  费用，但不能覆盖只读问答、混合查询和注入边界。
- **跳过算法分布门禁或人工签核：** 会削弱既有发布不变量，不能因证据类型新增而
  被省略。
