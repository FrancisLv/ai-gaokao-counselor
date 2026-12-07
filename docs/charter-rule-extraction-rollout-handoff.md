# 章程规则抽取切换运营交接

日期：2026-12-07

## 本票已完成

- 建立 18 个 case 的不可变规则抽取 golden 草稿（`v0.2.0-draft`），覆盖卫生、语种、单科、性别、毕业状态、
  特殊计划、长目录、代码碰撞、精确专业名、无依据全专业和三种格式异常。
- 实现硬召回、精确率、范围、证据 span、重复、Schema 恢复、单元闭合和越界扩围指标。
- 在已提交的湘潭大学真实章程快照上完成隔离旧版/新版脚本化影子对比，保存差异与失败单元。
- 实现版本化 rollout policy、worker 显式读取、快速 LEGACY 回退和 activation gate 语义。

## 尚未完成，不得冒充完成

1. **人工签字**：`charter-rule-extraction-hunan-2025-v0.2.0-draft` 仍为
   `PENDING_SIGNOFF`。需 Francis 逐条复核期望规则、范围、证据和 criticality，签字后复制为
   新版本目录并更新 manifest；不得原地改草稿。
2. **真实模型评测**：当前 baseline 使用脚本化模型替身，只能证明 harness、指标和失败定位。
   需在授权费用与模型路由后运行真实 source-unit 抽取，保存真实 baseline。
3. **真实影子批次人工核对**：当前影子使用真实快照但脚本化模型。需在隔离数据库创建
   `SHADOW`/`CANDIDATE` 批次，对真实旧版/新版差异逐项记录核对人、时间和 `PASS/FAIL`；
   不得写正式规则集、投影任务或 release。
4. **回退演练**：需在隔离环境激活一个 `SOURCE_UNIT` policy，再创建新 `LEGACY` policy 回退，
   验证已有批次和 release 不变。
5. **全量迁移**：2811 份章程重抽、人工运营迁移和省份启用不在本票完成声明内。

## 上线前检查

```text
[ ] golden set owner_status=SIGNED_OFF
[ ] HIGH 规则 recall=1.0
[ ] unsafe_scope_expansion_count=0
[ ] unlocatable_evidence_count=0
[ ] unresolved_unit_count=0
[ ] 真实影子 batch 人工 PASS
[ ] critical diff 逐项处置
[ ] 回退演练 PASS
[ ] #59 逐批 readiness 对所有新版批次生效
```

任一项缺失时保持 `LEGACY` 或 `SHADOW`，不得激活 `SOURCE_UNIT`。

评测和影子通过后，分别写入迁移 97 的不可变 attestation。激活调用必须携带 attestation
ID、报告哈希、数据集版本/哈希；服务端读取数据库报告并重新核对内容哈希、版本字段、
`SIGNED_OFF`、绝对门禁和真实批次状态。调用方临时构造的 PASS 字典不能激活策略，脚本化
fixture 也不能作为真实影子证据。
