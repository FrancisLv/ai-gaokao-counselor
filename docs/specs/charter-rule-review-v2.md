# Charter Rule Review V2 Contract

| 项 | 内容 |
| --- | --- |
| 状态 | 第一版实现中 |
| 上游 | ADR-0053、ADR-0031、ADR-0033、ADR-0034 |
| 页面 | `/admin/charter-rule-review.html` |
| 旧页面 | `/admin/rules.html` 保持可用 |

## 1. 页面接口

```text
GET /v1/admin/charter-rule-reviews/{batch_id}?doc_id=...
POST /v1/admin/charter-rule-reviews/{batch_id}/feedback
POST /v1/admin/charter-rule-reviews/{batch_id}:complete
POST /v1/admin/rule-extraction-skills/{skill_version_id}:publish
```

## 2. 条款与规则

- 页面以完整章程条款为定位主轴。
- 条款与规则候选为多对多关系。
- 规则编号在左侧条款徽标和右侧规则卡片之间保持一致。
- 规则缺少可靠条款映射时不得猜测，必须提示人工检查。

## 3. 审核反馈

误抽：

- 原候选立即标记 `REJECTED`。
- 创建 `WRONG_RULE` 异步重新抽取任务。
- 任务发现替换规则时创建新候选；模型不同意时只显示保留意见，不自动恢复原候选。

漏抽：

- 审核员选择完整条款并提交 `MISSING_RULE`。
- 异步任务可生成一条或多条新候选。

两类反馈都必须包含中文原因、自由说明、条款证据、审核员和幂等键。

## 4. 异步任务

- 一个反馈对应一个任务。
- 状态：`QUEUED / RUNNING / SUCCEEDED / FAILED`。
- 任务固定来源快照和 `skill_version_id`。
- 页面轮询读取；刷新或离开页面不丢失任务。
- 模型输出必须重新经过 typed AST、字段目录和招生计划范围校验。

## 5. 经验与 Skill

- 反馈提交不等于经验成立。
- 只有任务成功并通过确定性校验后才创建不可变经验。
- 经验生成 `DRAFT` Skill 版本，不直接取代生产版本。
- `RULE_PUBLISHER` 发布后，后续新任务才绑定新版本。
- 初次抽取、遗漏审计和重新抽取都读取当前 `PUBLISHED` Skill，不能使用未发布草稿。
- 经验先归一为通用判断原则；与当前 Skill 已存在原则重复时只保留经验记录，不生成重复草稿。
- Skill 不得包含用户个人事实或某所学校的具体规则事实。

## 6. 完成状态

`rule_extraction_document_review.status=COMPLETED` 仅表示该份章程已完成人工抽取审核。
它不等于候选批准、覆盖 `FULL` 或 release 发布。
