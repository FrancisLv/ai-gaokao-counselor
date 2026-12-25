# 规则抽取 v0.10.0 正式签核记录：父子条款上下文与继承闭合

日期：2026-12-24

已签核数据集：

```text
data/golden/charter-rule-extraction-hunan-2025-v0.10.0/
  cases.jsonl
  manifest.json
```

当前 `owner_status=SIGNED_OFF`、`immutable=true`。Francis 已于
2026-12-24T14:42:48+08:00 确认签署，并授权进入 v6 部署、真实影子、真实评测、预筛
证明、回退演练和正式启用流程。

- `cases_sha256 = 30a8c94aedbdd9f32ae81ed73e2f698a5b7309dad0e7888f2df1a2ca9c5822c2`
- `dataset_sha256 = b4e6ce609e38991e7ff4fc12ca1333d4704858e654cc9fe5201a10280eda2862`

原草稿保持不变：

```text
data/golden/charter-rule-extraction-hunan-2025-v0.10.0-draft/
  cases.jsonl
  manifest.json
```

- `owner_status=PENDING_SIGNOFF`
- `dataset_sha256 = 6bbd9985707a10c0780fc6f8c97ee5b612d66e4fa081096b0412e0c9b11cd23b`
- `cases_sha256` 与正式版本一致

## 1. 版本边界

- 正式版本继承已签核 v0.9.0 的 43 条基础用例、原文与预期结果，不修改 v0.9.0。
- 新增 8 条父子条款上下文与继承闭合用例，共 51 条：
  - `DEBUG=32`
  - `HOLDOUT=19`
- 固定契约：
  - 抽取：`source-unit-v6 / m8_rule_extract_units@v15 /
    m8_rule_extract_units_v9@v1`
  - 上下文：`complete-clause-context-v3`，上限 12000
  - 来源单元 / 硬提示盘点：`source-units-v5 / hard-cues-v5`
  - 预筛：`m8_rule_prefilter_units@v5 /
    m8_rule_prefilter_units_v2@v2`
  - 预筛路由：`rule-prefilter-deepseek-flash-v1`

## 2. 新增用例

| 用例 | 验证目标 |
| --- | --- |
| `context-045-parent-child` | 父标题与连续编号子项形成同一上下文，父标题和子项保留独立结果 |
| `context-046-nested-items` | 嵌套子项和无编号续行按原文顺序进入同一上下文 |
| `context-047-parent-isolation` | 不同父标题形成不同上下文，不串组 |
| `context-048-number-gap` | 编号中断时停止合并 |
| `context-049-table-boundary` | 表格行保持独立上下文 |
| `context-050-color-inheritance` | 显式继承前两条颜色规则范围并关联规则身份 |
| `context-051-model-unsupported-recovery` | 模型 `UNSUPPORTED` 时确定性恢复并完成继承闭合 |
| `context-052-inheritance-conflict` | 模型与引用目标冲突时进入 `NEEDS_REVIEW` |

## 3. 签核时离线验证

- golden loader 和 v0.10 真实评测契约校验通过；
- fixture 51/51 通过，`gate_status=PASS`，`failed_case_ids=[]`；
- 67 个 `complete-clause-context-v3` 上下文，超长降级为 0；
- 硬召回、硬精确率、高风险召回、范围、证据和单元闭合准确率均为 1.0；
- 越界扩围、不可定位证据、未闭合单元均为 0；
- fixture 只证明标注、契约和评测器一致，不能替代真实模型证明。

## 4. Francis 签核确认项

- [x] 接受 v0.9.0 的 43 条基础用例作为 v0.10 回归基准
- [x] 确认新增 8 条父子上下文、继承闭合、失败恢复和冲突失败用例
- [x] 确认 `source-unit-v6 / Prompt v15 / Schema v9@v1 /
  complete-clause-context-v3` 契约
- [x] 确认预筛 `Prompt v5 / Schema v2` 和上下文上限 12000
- [x] 确认 `DEBUG=32`、`HOLDOUT=19` 分区与 manifest 双哈希
- [x] 授权生成正式副本，并继续执行真实影子、真实评测、预筛证明、回退演练和 v6 启用

正式版本可以进入 Ticket #133 的部署和真实证据阶段；在任何门禁未通过前不得激活
`source-unit-v6`。
