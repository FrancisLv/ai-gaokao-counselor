# ADR-0139：LLM 费用账本统一使用 `CNY_MICRO`

## 状态

已采纳，2027-01-01。

## 背景

当前模型供应商为 DeepSeek，国内 API 官方价格以人民币报价，但运行时账本、
用户额度、全站预算和模型价格表此前统一使用 `USD_MICRO`。这会造成三个问题：

- 人民币报价必须先换算成美元，再写入账本，增加不必要的汇率假设；
- DeepSeek 中英文价格页币种不同，管理后台和用户额度展示容易出现口径混用；
- 商业化账号额度以人民币获得和展示时，数据库却保存美元金额，财务解释不直观。

历史本地账本、已签核 golden 和评测基线已经存在，币种切换必须可追溯且不能改写
历史证据。

## 决策

1. 全系统唯一费用记账单位为 `CNY_MICRO`，`1 CNY = 1,000,000 CNY_MICRO`；
   API、用户额度、全站预算、价格表、调用账本、审计和可观测指标统一使用该单位。
2. DeepSeek 国内 API 直接采用官方人民币高峰、缓存未命中价格：
   - `deepseek-v4-pro`：输入 `¥9/百万 tokens`，输出 `¥27/百万 tokens`；
   - `deepseek-flash`：输入 `¥2/百万 tokens`，输出 `¥8/百万 tokens`。
3. 迁移 `165_llm_accounting_currency_cny.sql` 对所有金额列做受控改名，
   并按 `6.82 CNY/USD` 对切换前本地账本一次性换算（`ROUND_HALF_UP`）；
   换算比例、起止币种和执行时间写入 `llm_currency_migration_audit`。
4. 历史已签核 golden、基线和开发日志保留原字段与原始金额。读取端口仅在内存中
   将旧 `*_micro_usd` 映射为 `CNY_MICRO`；新生成数据统一写 CNY。
5. 指标改名为 `llm_provider_cost_micro_cny_total`。Prometheus 不为旧 USD 序列
   伪造连续数据，Dashboard 与告警统一查询新指标。
6. 初始免费额度示例为 `¥3.00`，全站日预算示例为 `¥10.00`；运行时仍要求正式、
   预发环境显式配置，不能在代码中静默放开。

## 被否决的备选

- **继续使用 `USD_MICRO` 并在调用时实时换汇：** DeepSeek 国内账单本身就是
  人民币，额外换汇不提升准确性，还引入汇率来源、时点和舍入误差。
- **同时保留 USD 与 CNY 两套账本：** 会产生双账、对账和展示口径冲突，当前只有
  一个国内供应商，没有必要。
- **直接改写历史 golden 和基线：** 会破坏已签核证据的哈希与可追溯性。
- **用浮点金额保存费用：** 会引入精度误差和幂等、对账不一致；整数 micro 单位
  更适合原子预算与审计。

## 后果

- 这是一次破坏性内部 API 和数据库列名变更，Gateway、LLM Gateway、Orchestrator、
  前端和运维配置必须同时部署。
- 历史本地账本按固定比例换算并审计；已签核评测数据保持原样，通过读取兼容层
  继续验证。
- 新价格直接反映 DeepSeek 国内人民币报价，不再依赖历史汇率字段。
- 旧 Prometheus USD 指标序列停止新增；Dashboard 改用 CNY 指标后重新积累数据。
- 正式与预发环境必须显式配置 `DEFAULT_FREE_ACCOUNT_BUDGET_MICRO_CNY` 和
  `GLOBAL_DAILY_BUDGET_MICRO_CNY`。
