# 规则抽取 v0.10.0 草稿：父子条款上下文与继承闭合契约

日期：2026-12-24

草稿数据集：

```text
data/golden/charter-rule-extraction-hunan-2025-v0.10.0-draft/
  cases.jsonl
  manifest.json
```

当前 `owner_status=PENDING_SIGNOFF`、`immutable=true`，尚未签核，不得用于真实模型
评测证明、上下文预筛证明或切换 ACTIVE policy。

- `cases_sha256 = 30a8c94aedbdd9f32ae81ed73e2f698a5b7309dad0e7888f2df1a2ca9c5822c2`
- `dataset_sha256 = 6bbd9985707a10c0780fc6f8c97ee5b612d66e4fa081096b0412e0c9b11cd23b`

## 1. 版本边界

- 已签核 `charter-rule-extraction-hunan-2025-v0.9.0` 保持不变：
  `cases_sha256=75675e15c1e4615b0702c85a6d747c81adec48286acac453799f82bab4e63c94`，
  `dataset_sha256=b90f75e5520688e11ee939ae3a7e2c5af8b9624a3ea372f1fe5f5b7e628e4779`。
- v0.10.0-draft 继承 v0.9.0 的 43 条基础用例、原始文本、模拟模型响应和预期结果，
  仅将用例切换到 `source-unit-v6 / Prompt v15`；原有语义标注不被放宽。
- 固定契约：
  - 主抽取：`source-unit-v6 / m8_rule_extract_units@v15 /
    m8_rule_extract_units_v9@v1`
  - 上下文分组：`complete-clause-context-v3`
  - 来源单元：`source-units-v5`
  - 硬提示盘点：`hard-cues-v5`
  - 上下文上限：`clause_context_max_input_chars=12000`
  - 预筛：`m8_rule_prefilter_units@v5 / m8_rule_prefilter_units_v2@v2`
  - 预筛路由：`rule-prefilter-deepseek-flash-v1`

## 2. 新增 8 条父子条款与继承闭合用例

| 用例 | 验证目标 |
| --- | --- |
| `context-045-parent-child` | 父标题与连续编号子项形成一个 `PARENT_CHILD_ITEMS` 上下文，同时父标题和两条子项各自保留规则结果 |
| `context-046-nested-items` | 嵌套子项与无编号续行按原文顺序进入同一上下文 |
| `context-047-parent-isolation` | 同一章节下不同父标题形成不同上下文，编号子项不串组 |
| `context-048-number-gap` | 编号从 2 跳到 4 时停止合并，4 保持独立上下文 |
| `context-049-table-boundary` | 表格行保持独立 `TABLE_ROW` 上下文，表格两侧文本不跨表合并 |
| `context-050-color-inheritance` | 色盲与颜色识别异常规则显式继承色弱、色盲专业范围，并记录目标规则键 |
| `context-051-model-unsupported-recovery` | 模型返回 `UNSUPPORTED` 时，确定性体检解析恢复三条规则并完成同一上下文继承闭合 |
| `context-052-inheritance-conflict` | 模型声明的关系与引用目标范围冲突时进入 `NEEDS_REVIEW / SCOPE_RELATION_CONFLICT` |

数据集共 51 条、51 个文档，分区为 `DEBUG=32`、`HOLDOUT=19`。

## 3. 评测与影子契约

- 评测报告记录上下文分组版本、上下文数量与成员顺序、超长降级计数、逐来源单元覆盖、
  失败项，以及每条规则的最终专业范围、继承引用、证据和编译状态。
- 影子运行器支持 `v4 → v5/v2` 与 `v5/v2 → v6/v3` 配对，明确记录基线与候选的
  Prompt、Schema、上下文分组版本和上下文审计。
- `complete-clause-context-shadow-v2` 额外记录 `context_mapping_changes`，将 v2 单成员
  或拆分上下文到 v3 合并上下文的映射变化生成逐项关键差异，交由人工签核。
- 影子报告记录规则库存、逐来源单元覆盖、失败单元、调用数、成本、耗时及
  `CONTEXT_SIZE_FALLBACK` 降级计数；`PENDING_HUMAN_REVIEW` 不得冒充 `PASS`。

## 4. 离线验证

本次只执行无模型费用的草稿校验：

- golden loader 加载成功：51 条，`cases_sha256` 与 `dataset_sha256` 一致；
- fixture 评测：51/51 通过，`failed_case_ids=[]`；
- `DEBUG=32`、`HOLDOUT=19`；
- 共形成 67 个 `complete-clause-context-v3` 上下文，超长降级为 0；
- 硬召回、硬精确率、高风险召回、范围/证据/单元闭合准确率均为 1.0；
- 未签核门禁返回 `BLOCKED_PENDING_SIGNOFF`，未写入真实评测、影子或预筛证明；
- v0.9 已签核版本未改动，两个版本的 dataset/cases 哈希保持独立。

## 5. Francis 签核确认项

- [ ] 接受 v0.9.0 的 43 条基础用例作为 v0.10 的回归基准
- [ ] 确认新增 8 条父子上下文、继承闭合、失败恢复与冲突失败关闭用例
- [ ] 确认 `source-unit-v6 / Prompt v15 / Schema v9@v1 /
  complete-clause-context-v3` 契约
- [ ] 确认预筛 `Prompt v5 / Schema v2` 和上下文上限 12000
- [ ] 确认 `DEBUG=32`、`HOLDOUT=19` 分区与 manifest 双哈希
- [ ] 授权另行生成正式签核副本，再执行真实评测、v5/v6 真实影子、预筛证明和回退演练

在以上项目获得 Francis 明确确认前，不允许把本草稿改为 `SIGNED_OFF`，也不允许把
fixture 通过或脚本化模型响应作为真实模型质量证明。
