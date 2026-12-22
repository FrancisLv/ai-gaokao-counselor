# 0104 · 显式继承范围契约、字段级反馈与安全归一化

- 状态：已接受（2026-12-22）
- 决策者：Francis
- 关联：ADR-0079、ADR-0088、ADR-0099

## 背景

白城师范学院 2025 年招生章程抽取中，色盲和颜色识别障碍两个来源单元被模型
标记为 `INHERITED`，但 `inherits_from` 没有满足服务端的显式承接引用校验，
连续返回 `RULE_MODEL_OUTPUT_MALFORMED: inherited scope requires an explicit
clause reference`。

排查确认当前链路存在三个空档：

1. 当前 DeepSeek 适配器只向供应商发送 `response_format.type=json_object`，注册的
   JSON Schema 是收到响应后由 LLM Gateway 校验，并没有下发为模型的原生结构化输出
   约束。
2. Prompt 只要求 `INHERITED` 填写 `inherits_from`，没有说明必须逐字复制原文中的
   显式承接片段；Schema 也只有字符串长度限制。
3. 服务端校验要求“第1条 / 上述 / 前述 / 前条 / 同”等显式引用，但校验失败的反馈
   只包含错误码和技术原因，没有字段路径、当前原文或可执行的修复示例。

模型因此被要求遵守一个没有完整告知它的输出约定。仅靠提示词不能保证模型永远输出
合法结构，仍然必须由服务端校验和确定性兜底保证结果安全。

## 决策

1. 升级不可变抽取契约为主 Prompt `m8_rule_extract_units@v10`、重抽 Prompt
   `m8_rule_reextract_units@v11`、Schema `m8_rule_extract_units_v7@v1`。旧
   `@v9` / `@v10` / `v6@v1` 保持只读兼容，不原地重新解释历史批次。
2. 新契约要求 `relation=INHERITED` 时的 `inherits_from` 必须逐字复制当前来源单元
   或该范围项证据所属来源单元中的显式承接片段，并包含“同 / 上述 / 前述 / 前条 /
   第1条”等承接词。只写被承接对象名称（例如只写“轻度色觉异常”而原文是
   “除同轻度色觉异常外”）无效。
3. Prompt 和 Schema 描述同步写入该约束。当前供应商路由只支持 `json_object`，
   因此 Schema 不新增会被 LLM Gateway 提前执行的 `pattern`：若网关先拒绝原始输出，
   Python 层就无法执行有审计的安全归一化。服务端严格校验仍作为最终门禁。
4. v7 服务端校验同时要求归一化后的 `inherits_from` 出现在范围证据对应来源单元
   原文中，禁止模型编造“上述第1条”等原文不存在的引用。
5. 增加受限确定性归一化：仅当模型已明确声明 `INHERITED`、原始值不含承接词、
   该值能在来源单元中唯一落入一个显式承接片段时，将字段替换为该原文片段。
   存在多个片段或原文没有显式承接词时保持原值并拒绝，不得依据常识补全继承。
6. 校验失败后的反馈包含字段路径、当前来源单元原文、可逐字填写的示例和“返回完整
   单元结果”的要求。继续使用现有单单元隔离和最多 2 次反馈重试，不增加无限重试。
7. 归一化事件写入检查点 `outcomes[].normalization_events`，只用于内部审计与指标，
   不写入规则语义，也不作为用户可见的内容级失败。事件类型为
   `INHERITED_SCOPE_REFERENCE_CUE_EXPANSION`。
8. 确定性体检规则兜底和严格证据校验继续保留。模型失败、归一化、重试和确定性恢复
   不能混为一谈：最终对外状态仍只按最终覆盖账本计算。

## 后果

- 模型能得到真正影响生成的字段约定；`inherits_from` 从“模型自由总结”改为“复制
  原文显式承接片段”，减少结构失败和不可核验引用。
- 白城师范学院“除同轻度色觉异常外”一类句式可以在模型只写对象名称时安全恢复为
  “同轻度色觉异常”，同时保留原始值、来源单元和字段路径用于审计。
- 无显式承接词、多个候选承接片段或原文不存在的引用不会自动放行。
- 无需新增数据库迁移；内部指标可从检查点 JSONB 查询。示例：

```sql
SELECT cp.batch_id,
       outcome->>'unit_id' AS unit_id,
       event
FROM rule_extraction_batch_checkpoint cp
CROSS JOIN LATERAL jsonb_array_elements(cp.outcomes) outcome
CROSS JOIN LATERAL jsonb_array_elements(
    COALESCE(outcome->'normalization_events', '[]'::jsonb)
) event
WHERE event->>'kind' =
      'INHERITED_SCOPE_REFERENCE_CUE_EXPANSION';
```

模型失败但最终被确定性规则恢复的数量可从检查点与最终覆盖账本联合统计，不能重新混入
用户可见的“内容级失败”：

```sql
SELECT cp.batch_id,
       outcome->>'unit_id' AS unit_id,
       outcome->>'failure_code' AS failure_code,
       disposition.disposition
FROM rule_extraction_batch_checkpoint cp
CROSS JOIN LATERAL jsonb_array_elements(cp.outcomes) outcome
JOIN rule_source_unit_disposition disposition
  ON disposition.batch_id = cp.batch_id
 AND disposition.unit_id = outcome->>'unit_id'
WHERE COALESCE(outcome->>'failure_code', '') <> ''
  AND disposition.disposition = 'RULE';
```

首次通过率、字段失败分布和反馈恢复率从检查点 `outcomes` / `recovery_path` 统计；
最终阻塞数从 `rule_source_unit_disposition` 的当前 `UNSUPPORTED + failure_code`
统计。所有指标均按 Prompt、Schema 和模型版本分组后再用于发布判断。
- 部署时必须先在目标 `STAGING` release 重新运行 `scripts/seed_llm_release.py`
  注册新 Prompt/Schema；已发布 release 和既有历史批次保持不可变。

## 被否决的备选

- **只在 Prompt 中增加一句“请输出合法 JSON”**：模型看不到未下发的 Schema 细节，
  失败会重复。
- **在 Schema 中只增加正则并假定模型会遵守**：当前供应商只收到 `json_object`；
  该正则只会在网关拦截，不会改善首轮输出，也会阻断后续安全归一化。
- **放宽 `inherits_from` 校验，只要非空就接受**：会把模型猜测的继承关系伪装成
  可核验事实。
- **对所有缺少承接词的输出自动补“同”或“上述”**：无法排除常识推断和歧义；归一化
  必须限定在原文中唯一存在的显式承接片段。
- **引入第二个模型做结构修补**：增加成本、延迟与新的幻觉面；现有字段级反馈和唯一
  归一化已能覆盖这一类可修复错误。
