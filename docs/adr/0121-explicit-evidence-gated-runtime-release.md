# 0121 · 概率与解释版本按证据门禁的 release 显式切换

- 状态：已接受（2026-12-25）
- 决策者：Francis
- 关联：ticket #139、#140；ADR-0004、ADR-0119、ADR-0120

## 背景

新概率算法和解释契约需要可独立发布、切换和回退，同时不能在证据不足时改变默认
路径，也不能通过修改旧 release 或历史报告来“回滚”。仅靠运行参数或最新发布时间
无法证明启用时使用了哪份签核与真实模型证据。

## 决策

- 新 release 的不可变 manifest 显式绑定概率算法版本、参数版本和报告解释契约版本；
  无 `runtime_config` 的历史 release 继续解析为 `weighted-hit-v1` +
  `report-explain-v1`。
- 创建新 release 时复制基础配置与已发布规则，生成内容哈希 `release_id`，阶段为
  `STAGING`；已发布 release、run 和报告不被修改。
- 启用前必须同时校验五类证据且身份/哈希匹配：算法 golden、分布门禁、真实模型解释
  评测、真实模型基线状态、人工签核。任何一项缺失、未签核、fixture 或版本不匹配都
  失败关闭，且真实模型评测必须是已持久化的 `REAL_MODEL` EvalRun。
- 证据必须来自真实非全零提交且 `worktree_dirty=false`；算法与解释评测的 `git_sha`
  必须一致。真实模型解释评测要求全部可回答且非降级的 `ANSWERED` 样本都有
  provider-backed 执行，不能以单条真实调用混合 fixture 通过。release、golden、
  分布报告和实际算法响应中的阈值参数必须一致。
- 发布、切换与回滚写入只追加的 `runtime_release_operation`：记录操作身份、目标/
  前一 release、三类版本、证据引用与 bundle hash。`ACTIVATE` 与 `ROLLBACK` 的最新
  记录决定后续新 run 的 active release；无操作记录时回退到原“最新 PUBLISHED”规则。
- 回滚只追加新 `ROLLBACK` 记录指向已发布旧 release，不更新旧 release，不改写历史
  run、历史结果或历史解释。

## 理由与权衡

- 发布条件与证据可机器验证，避免 fixture、草稿或未签核数据被用于正式切换；
- 内容哈希 release 与追加式操作账本保留完整审计链和回退路径；
- 代价是发布流程比改单一配置项更重，但比修改历史数据安全且可追溯。

## 被否决的备选

- 直接修改服务默认配置或 Prompt：缺少 release 级证据绑定，回滚会污染历史身份；
- 原地将 `PENDING_SIGNOFF` 数据改成 `SIGNED_OFF`：破坏既有评测集不可变性；
- 只记录“当前 release”单行指针：无法审计切换/回滚操作人和当时证据。
