# 0107 · 规则抽取主模型切换为 DeepSeek V4.1 Flash

- 状态：已接受（2026-12-22）
- 决策者：Francis
- 关联：ADR-0003、ADR-0104、ADR-0106
- 详细设计：[LLM Gateway 契约](../specs/llm-gateway-contract.md)、
  [抽取效率契约](../specs/charter-rule-extraction-efficiency.md)

## 背景

规则抽取此前使用 `deepseek-v4-pro` 作为主模型，预筛使用 `deepseek-flash`。供应商
`/models` 明确返回 `deepseek-flash` 的显示名称为 `DeepSeek-V4.1-Flash`，上下文窗口
1,048,576、最大输出 393,216，足以支持当前 16,384 的主抽取输出配置。

直接在旧配置上把主路由改为 `deepseek-flash` 时，已签字 v0.5.1 真实评测的 20/21
用例通过，但关键用例 `prefilter-022-language-advisory-protected` 失败：Flash 将
“英语授课、非英语考生审慎选择”判为 `NOT_RELEVANT`。根因是旧主抽取契约
`m8_rule_extract_units@v10` / `m8_rule_extract_units_v7@v1` 仍要求模型只输出
`HEALTH` 提醒，再在 Python 层按文本改写为语言提醒；Flash 按字面执行 Prompt，没有
输出 ADVISORY。切换到更便宜的模型不能以牺牲关键提醒召回为代价。

## 决策

1. **将规则抽取主路由切换到 DeepSeek V4.1 Flash。**
   - `rule_extract` 路由主模型改为 API model id `deepseek-flash`；
   - `deepseek-v4-pro` 保留为异常 fallback，正常抽取使用 Flash；
   - 预筛选模型保持 `deepseek-flash`，其他角色模型不变。
2. **升级主抽取契约以显式支持语言提醒。**
   - 主抽取 Prompt 升级为 `m8_rule_extract_units@v11`；
   - 重抽 Prompt 升级为 `m8_rule_reextract_units@v12`；
   - 输出 Schema 升级为 `m8_rule_extract_units_v8@v1`；
   - `advisories[].kind` 正式允许 `HEALTH` 与 `LANGUAGE`，英语授课、英文教材、
     外语语种和双语教学提醒明确归入 `LANGUAGE`，语言提醒不绑定体检画像字段。
3. **保留确定性兜底并重新验证。**
   - 运行器仍对历史模型输出按条件文本归一化语言提醒，但新契约不再依赖模型先误报为
     `HEALTH`。
   - 已签字 v0.5.1 真实评测在新路由上通过；另用同一 21 条用例对生产实际使用的
     Prompt v11 / Schema v8 执行不落证明的真实诊断，21/21 通过，所有质量指标为 1.0，
     无漏规则、漏证据或越界；该次诊断约 ¥0.4702，明显低于此前 Pro 评测成本。
4. **使用新配置与策略，不改历史批次。**
   - 配置 release 为 `rel_charter_extract_2025_v27`，保留历史 Prompt/Schema 供旧批次
     读取。
   - 新 ACTIVE policy 为 `rule_extract_2025_c4_deepseek_v41_flash_20261222`，Prompt
     v11、Schema v8、主模型 `deepseek-flash`，并继承预筛 v2、独立预筛批量 32、同批次
     重打包及其质量证明。
   - 历史 v2 批次与证明保持不可变；如需回退，创建新 policy 恢复
     `deepseek-v4-pro`、Prompt v10、Schema v7，不回滚代码或改写历史批次。

## 后果

- 规则抽取主模型与预筛模型统一使用 DeepSeek V4.1 Flash，降低主模型调用成本。
- 语言提醒不再依赖模型先输出错误类型再由代码猜测；健康与语言提醒在 Schema 中具有
  明确身份。
- `deepseek-v4-pro` fallback 只在 Flash 供应商调用失败时使用，正常质量路径仍由 Flash
  承担。
- 配置 release 从 v25 升级到 v27；v26 仅为未启用的试验配置，不用于生产。

## 被否决的备选

- **保持 `deepseek-v4-pro` 主模型**：质量稳定，但无法获得 V4.1 Flash 的成本收益。
- **只切换模型、不修正 Prompt/Schema**：真实评测已复现语言提醒丢失，不能接受。
- **把语言提醒继续伪装成 HEALTH**：会掩盖提醒类型并继续依赖后处理猜测。
- **让 Pro 成为主模型、Flash 仅作 fallback**：与本轮成本优化目标相反，且无法验证
  Flash 在完整契约下的主路径表现。
