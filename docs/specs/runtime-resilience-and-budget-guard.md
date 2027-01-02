# 运行时韧性、用户额度与费用保护契约

| 项 | 内容 |
| --- | --- |
| 版本 | v0.2 |
| 状态 | 已实施；自动验证、完整压测与人工验收通过（Francis，2027-01-02） |
| 上游 | [PRD v1.3 FR-20/FR-21/FR-22](../prd.md)、[上线与求职路线图 R04](../production-and-agent-career-roadmap.md)、[ADR-0013](../adr/0013-governed-llm-enhancement-with-fallback.md)、[ADR-0127](../adr/0127-hide-internal-degradation-state-from-users.md)、[ADR-0136](../adr/0136-opentelemetry-runtime-observability.md)、[ADR-0138](../adr/0138-layered-budgets-and-runtime-resilience.md)、[ADR-0139](../adr/0139-cny-micro-as-llm-accounting-unit.md) |
| 关联 | GitHub issue #174、实现票 #175–#178、[LLM Gateway Contract](./llm-gateway-contract.md)、[Run Lifecycle Contract](./run-lifecycle.md)、[Runtime Observability Contract](./runtime-observability.md)、[Security and Retention Contract](./security-retention-contract.md) |

## 1. 目标与边界

本契约补齐 FR-21 的运行时保护，并把模型成本治理调整为商业化之前必需的两层
费用硬预算，同时保留 run 级执行边界：

1. 用户账号额度：同一账号跨全部 session、run、重试和模型调用共享，防止单个
   用户持续消耗造成直接亏损；
2. 全站日费用硬上限：作为平台保险丝，限制账号批量滥用、价格配置错误、并发
   竞态或异常重试造成的系统性费用风险；

现有固定 `principal + session` token／成本硬上限不再用于阻止新模型调用。它与
历史数据继续保留用于会话使用量统计和审计，不能因为用户仍有钱却因单会话额度
耗尽而被迫新建 session。单次执行的失控风险由 run 主动执行时限、步骤、工具和
模型调用次数上限控制。

同时补齐：

- Gateway 按 IP、账号和接口类别的共享令牌桶限流；
- Gateway、Orchestrator 与 LLM Gateway 的有界并发、排队和背压；
- 供应商瞬时故障的有限退避、抖动、熔断与半开恢复；
- 全站新模型调用紧急停止开关；
- 用户端剩余额度、管理后台审计增额、验收指标和至少 100 个有效样本的压测。

本版本面向受控邀请账号和面试演示，不实现真实支付。额度账本、增额命令和审计
结构必须允许未来接入套餐和支付回调，但不能在业务代码中临时新增旁路余额。

不在本版本范围内：

- 支付渠道、订单、发票、退款、优惠券和自动续费；
- 套餐到期自动重置、商业定价算法和企业多租户账本；
- HTTPS、公网端口隔离、内部 mTLS、备份恢复等部署硬化；
- Kubernetes、多区域调度、商业级网关或独立计费微服务；
- 改变资格、概率、事实校验、模型路由或发布门禁语义；
- 未经单独授权的真实付费模型压测或周期评测。

## 2. 分层保护与核心不变量

### 2.1 分层职责

| 层 | 控制目标 | 权威存储／执行方 | 说明 |
| --- | --- | --- | --- |
| 入口限流 | 限制请求频率和突发 | Gateway + Redis | 不表示费用余额 |
| run 排队与并发 | 限制可排队任务和同时执行数 | Orchestrator + PostgreSQL | 队列持久化，不因 Gateway 重启丢失 |
| run 执行边界 | 限制单次执行的主动时间、步骤、工具调用和模型调用数 | Orchestrator／Agent／LLM Gateway | 不是费用余额，保留现有每 run 防护 |
| 用户账号额度 | 限制账号累计模型费用 | LLM Gateway + PostgreSQL | 跨 session、run 和角色累计 |
| 全站日费用上限 | 限制平台每日供应商费用 | LLM Gateway + PostgreSQL | 商业亏损与账单异常保险丝 |
| 模型并发与熔断 | 保护供应商容量与故障传播 | LLM Gateway + Redis／PostgreSQL | 熔断不改变预算记费事实 |

### 2.2 核心不变量

1. **额度属于用户账号，不属于 session。** 同一用户账号的所有 session、run、
   修订和模型角色共享账号可用额度；创建新 session 不得产生新免费额度。
2. **免费额度只发一次。** 新用户初始额度由配置决定，绝不在登录、创建 session、
   重试或服务重启时自动重置。
3. **额度账本只追加，不直接改余额。** 初始赠送和管理员增额都写入不可变授予记录，
   当前余额由授予、预占、结算和待对账共同推导。
4. **预占先于供应商调用。** 账号和全站日费用两层预算必须在同一 PostgreSQL
   事务中成功预占；任一层失败都不得创建 provider attempt 或调用供应商。
5. **所有费用层同时记账。** 成功、失败、未知费用、重试和对账同时更新用户账号
   与全站日预算，并保留 session／run 的非阻断使用量记录。
6. **未知费用保持占用。** 超时、断流或 usage 未知时，账号和全站预占全部保留，
   直到完成供应商对账；不得先释放再重试。
7. **超额不被静默扩大。** 实际费用超过预留时，把受影响费用层标记为
   `BUDGET_OVERRUN`，停止后续新调用并保留未决记录；不能删除历史或静默提高上限。
8. **全站上限是硬保险丝。** 全站日费用达到上限或紧急停止开启时，任何新 provider
   attempt 都失败关闭；已在途调用可以完成结算，取消、查询和发布不受阻断。
9. **限流与熔断失败关闭。** Redis 限流状态不可用、预算账本不可用或熔断状态无法
   确认时，不绕过保护直接调用 provider。
10. **缓存命中不消耗供应商费用。** 缓存命中不产生 provider token、费用或新
    provider attempt，也不占用账号或全站额度；仍受身份、归属、入口限流和既有
    账号／全站 `BUDGET_OVERRUN` 锁存约束。正常额度耗尽、全站达到上限或紧急停止
    阻止新的 provider 调用，但不阻止符合条件的零成本缓存回放。
11. **用户界面不暴露内部实现。** 用户看到可理解的额度状态和恢复方式；不展示
    provider、模型价格、预算作用域、内部原因码或路由细节。

### 2.3 费用与价格口径

- 全系统唯一费用记账单位为 `CNY_MICRO`，`1 CNY = 1,000,000 CNY_MICRO`；
  账本、账号额度、全站日预算、API 和管理后台都不再混用美元金额。
- DeepSeek 国内 API 按人民币报价，当前价格表采用官方高峰时段、缓存未命中价格：
  `deepseek-v4-pro` 输入 `¥9/百万 tokens`、输出 `¥27/百万 tokens`；
  `deepseek-flash` 输入 `¥2/百万 tokens`、输出 `¥8/百万 tokens`。
- 迁移 `165_llm_accounting_currency_cny.sql` 对切换前的本地账本按
  `6.82 CNY/USD`、`ROUND_HALF_UP` 一次性换算，并在
  `llm_currency_migration_audit` 保留审计记录。这是历史数据迁移口径，不是实时
  汇率换算机制。
- 已签核的历史 golden、基线和开发日志保持原样；读取端口只在内存中兼容旧
  `*_micro_usd` 字段并映射为 CNY，不改写历史证据。新生成数据统一写 CNY。

## 3. 用户账号额度

### 3.1 初始免费额度和商业化形态

```text
AccountQuota
  principal_id
  currency_unit: CNY_MICRO
  eligible_granted_micro_cny: int64
  reserved_micro_cny: int64
  settled_micro_cny: int64
  pending_reconciliation_micro_cny: int64
  available_micro_cny =
    eligible_granted_micro_cny - reserved_micro_cny - settled_micro_cny
  status: ACTIVE | BUDGET_OVERRUN
```

- 用户额度统一使用整数 `CNY_MICRO`，不接受浮点金额；
- 默认赠送金额由部署配置提供。本版本初始示例为
  `DEFAULT_FREE_ACCOUNT_BUDGET_MICRO_CNY=3000000`，即 `¥3.00`；实施后应按真实
  使用成本校准，不作为永久商业定价；
- 初始免费额度是一次性授予，不按日或按月自动重置；
- 后续套餐周期额度、预付余额和支付回调继续使用同一授予账本与预算预留接口，
  但不在本版本实现；
- 账号额度层只适用于 `user_account` 对应的可信用户 principal。内部评测、规则
  抽取和系统后台 principal 不适用账号额度层且不获得初始赠送，但仍受 run 执行
  边界、全站日上限和运行时闸门约束。

### 3.2 授予账本

```text
AccountQuotaGrant
  grant_id
  principal_id
  amount_micro_cny: int64             # 必须 > 0
  source: INITIAL_FREE | ADMIN_GRANT
  idempotency_key
  expires_at: timestamp | null
  actor_employee_id: UUID | null      # ADMIN_GRANT 必填
  reason: string | null               # ADMIN_GRANT 必填
  created_at
```

规则：

- `INITIAL_FREE` 的稳定幂等键按用户 principal 唯一，例如
  `initial-free:<principal_id>`，重试不能重复赠送；
- `ADMIN_GRANT` 必须经已认证的员工后台发起，记录操作人、原因、金额和幂等键；
  相同幂等键和相同内容返回原授予结果，相同幂等键但内容不同返回冲突；
- 授予记录不可修改、不可删除；需要减少可用额度时先使用冻结或紧急停止，后续再
  设计带审计的负向调整；
- 授予可以带可选 `expires_at`。新预留按最早过期优先分配可用授予，并记录该次
  预占归属的授予；已在有效期内预占的调用在授予过期后仍可完成结算和对账。
  `eligible_granted_micro_cny` 只统计尚未过期的授予，`reserved_micro_cny` 包含
  有效预留和待对账预留；
- 新账号注册完成后，通过幂等命令初始化额度；命令失败时账号仍可登录，但在额度
  成功初始化前不能调用模型。部署功能时对现有 `ACTIVE` 用户执行一次可重入的
  backfill，历史调用不追溯扣费。

### 3.3 管理员增额

管理后台提供：

- 按用户名等受控条件检索用户，查看授予、可用、预占、已结算和待对账金额；
- 为用户增加额度：金额、原因、可选有效期和幂等键；
- 查看额度授予流水，不允许直接修改余额；
- 只有具备额度管理权限的员工可以操作，沿用现有员工登录、CSRF、角色校验和
  安全审计；普通规则审核员不能默认获得费用管理权限。

管理后台不能直接写 LLM Gateway 财务表，也不需要经过 Orchestrator 转发。新增
内部控制面调用：

```text
管理后台
  → Gateway（员工鉴权/CSRF）
  → LLM Gateway BudgetControl（内部 gRPC）
```

这条边只承载用户额度查询、管理员增额、全站预算和紧急停止等控制操作。现有用户
任务链路仍保持 `Gateway → Orchestrator → LLM Gateway`；两条路径最终都由
LLM Gateway 独占预算账本写入，不形成环。Orchestrator 不新增额度管理 API，也不
参与增额转发。Gateway 的 LLM Gateway 客户端只能连接受控内部端点，不得由浏览器
或公网直接访问。

## 4. 账号与全站预算预占、结算与全站日上限

### 4.1 两层硬预算关系

每次新的模型 logical call 使用同一份保守逻辑预占金额同时占用：

1. 用户账号的 `available_micro_cny`；
2. 全站当前计费周期的 `remaining_micro_cny`。

账号和全站只按 `CNY_MICRO` 记账；token 继续作为 usage 计量和排障字段，不再形成
独立 session token 上限。逻辑预占沿用现有公式，包含主模型、全部允许备用模型和
最大 provider attempt 数；因此备用模型与重试不会突破任何一层预留。每次 logical
call 仍保存 session、run、实际 token 和费用，用于使用量聚合与审计。

一次预占在同一个 PostgreSQL 事务中完成：

1. 确认用户账号、session、release、Prompt/Schema、价格表和路由身份有效；
2. 检查全站紧急停止开关和模型熔断状态，并在剩余超时内取得 provider 并发槽；
   无槽位时返回可重试容量错误，不创建预算记录或 provider attempt；
3. 按固定顺序锁定当前计费周期的全站预算和用户账号额度行，避免死锁；
4. 在事务内再次检查停止开关和熔断状态，并确认账号和全站额度均能容纳本次逻辑
   预占；
5. 创建 logical call、首个 provider attempt 与两层预占记录；
6. 提交事务后才允许调用 provider；若提交后到调用前的极短窗口内熔断打开或取消
   生效，必须释放槽位并把尚未发出的 attempt 记为未计费失败／释放预占。

任何检查失败都回滚整个事务。错误优先级保持稳定：

```text
EMERGENCY_STOP > GLOBAL_BUDGET_EXCEEDED > ACCOUNT_BUDGET_EXCEEDED
  > PRICE_UNAVAILABLE
```

### 4.2 结算、未知费用与超额

- 成功返回可信 usage 时，按现有公式计算实际费用，并在同一事务中替账号和全站
  预算释放未使用预占、增加已结算金额；操作按 logical call／attempt 幂等；
- 供应商明确未受理且未计费时，账号和全站预占全部释放；
- 超时、断流或 usage 未知时，账号和全站均保留预占并进入待对账；
- 实际费用高于逻辑预占时，用户账号和全站相关层级进入
  `BUDGET_OVERRUN`，保留原记录并阻止后续新调用；
- 人工对账只追加不可变对账记录，不能删除原始预占或结算记录；
- 账号可用额度增加后，立即允许新的预占；已有的 `BUDGET_OVERRUN` 需要明确审计
  处置后才能解除。

### 4.3 全站日费用上限

```text
PlatformDailyBudget
  budget_period_start: timestamp with time zone
  budget_period_end: timestamp with time zone
  timezone: string
  limit_micro_cny: int64
  reserved_micro_cny: int64
  settled_micro_cny: int64
  status: ACTIVE | HARD_LIMIT_REACHED | BUDGET_OVERRUN
```

- 默认计费时区为 `Asia/Shanghai`，周期为当地自然日；
- 每次预占在 logical call 上固化 `budget_period_start`。跨日结算和迟到对账仍
  写入原周期，不能把费用移动到新的一天；
- `reserved_micro_cny + settled_micro_cny` 不得超过 `limit_micro_cny`；达到上限
  后所有新 provider attempt 返回 `GLOBAL_BUDGET_EXCEEDED`；
- 已在途调用可以完成结算，新上限调整不追溯撤销已发生的预占或结算；
- 部署配置必须显式给出正数 `GLOBAL_DAILY_BUDGET_MICRO_CNY`（当前示例为
  `10000000`，即 `¥10.00`）；正式和预发环境
  缺少该配置时启动失败。只有 `APP_ENV=local/test` 可以在显式设置
  `GLOBAL_BUDGET_UNLIMITED_LOCAL=true` 时关闭本地上限，不能通过默认值静默关闭，
  正式和预发环境必须拒绝该开关；
- 达到 70%、85%、95% 时写结构化告警和指标状态，达到 100% 时硬拒绝；
- 管理员可以在后台查看当前周期、剩余额度和状态。调整上限必须记录操作者、
  原因、前值与现值；降低上限立即阻止新预占，但不中止在途调用。

### 4.4 紧急停止开关

- 全站提供一个紧急开关，开启后阻止所有新逻辑调用进入 provider；默认关闭；
- 开关开启不影响取消、读取、历史报告、报告发布和既有 provider attempt 的结算／
  对账；
- 无 provider 调用的确定性模板仍可按现有降级规则发布，并明确标记降级；
- 开关状态存放在 PostgreSQL 控制表并通过受审计的管理命令修改，下一次预算事务
  立即生效；不得依赖进程本地缓存延迟生效；
- 修改需管理员权限、CSRF、操作原因和审计事件，并同步暴露到 Dashboard。

## 5. 入口限流

### 5.1 限流维度与接口类别

Gateway 使用 Redis 共享令牌桶，在多实例间保持一致的限流结果。桶按以下维度
组合，不把唯一用户或 IP 作为 Prometheus 标签：

- IP；
- 已认证用户的 `principal_id`；
- 接口类别。

接口至少按以下类别分别配置：

| 类别 | 代表接口 | 关注点 |
| --- | --- | --- |
| `AUTH` | 注册、登录、重置密码、改密 | 防止暴力尝试和批量注册 |
| `GENERATION` | 创建报告、政策查询、会话消息、resume | 会进入模型或创建 run 的入口 |
| `STREAM` | `WatchRun` SSE | 长连接数量和重连风暴 |
| `READ` | run、报告、列表、学校页 | 普通读取与页面刷新 |
| `WRITE` | 志愿草稿保存、恢复和删除 | 状态写入与并发更新 |
| `ADMIN_UPLOAD` | 章程上传、解析、抽取 | 大请求体和后台资源 |
| `ADMIN_CONTROL` | 额度增额、全站上限、紧急停止 | 高风险控制操作 |

规则：

- 限流配置由服务端提供，不接受客户端覆盖；缺失配置不得被解释为无限；
- IP 只信任显式配置的代理链解析结果，不直接信任任意客户端伪造的
  `X-Forwarded-For`；
- 认证用户必须以服务端认证得到的 principal 为准，不能使用客户端传递的
  `x-principal-id`；登录前接口可同时按账号规范化标识与可信 IP 限流；
- 现有员工登录失败限流和用户登录失败内存限流迁移到同一共享限流机制，避免
  多实例绕过；
- Redis 操作使用服务端时钟的原子脚本或等价原子实现，并设置键过期时间；
- `/healthz`、`/readyz` 不进入业务限流，其他受保护入口在 Redis 不可用时
  fail closed，返回 `503 RATE_LIMITER_UNAVAILABLE`，不得退回进程内计数。

超过限流返回：

```text
HTTP 429
Retry-After: <seconds>
code: RATE_LIMITED
```

超限请求不得创建 run、写入业务表或调用 provider。

## 6. 并发闸门与排队

### 6.1 Gateway 并发保护

- 对 Gateway 入站请求设置实例级在途请求上限，保护连接和解析资源；
- 对 SSE 长连接设置账号级和全站级共享上限，租约带 TTL 和心跳，进程崩溃后不会
  永久占用；
- 共享 SSE 闸门超过上限时优先返回稳定的 `429 CAPACITY_EXCEEDED` 和
  `Retry-After`；已合法接受的 run 仍可通过 GET 查询结果。

### 6.2 Orchestrator 队列和 run 并发

- `SubmitRun` 继续持久化受理，队列状态使用现有 `QUEUED`，不得把同步等待伪装成
  已开始执行；
- PostgreSQL 事务中强制：
  - 全站最大 QUEUED 生成类 run 数；
  - 单用户最大排队和活跃生成类 run 数；
  - worker 最大 RECLAIM/RUNNING run 数；
- 达到排队上限时在创建 run 前返回 `429 CAPACITY_EXCEEDED`，并提供可重试时间；
  不得返回 500、不得部分创建 run；
- 队列已满不影响 already accepted run 的继续执行、取消、查询和发布；
- worker 获取租约时同时受全局并发槽约束；worker 崩溃后仍由既有 lease expiry
  和 fencing 接管，不产生双执行者；
- 活跃执行、排队等待和并发拒绝必须有可验证回归，并继续遵守“排队等待不从
  active execution 预算中扣除”的既有时长口径。

### 6.3 LLM Gateway 模型在途并发

- 对全局、供应商、model 和角色设置可配置的最大在途 provider attempt；
- 槽位获取必须发生在 provider 调用前，跨 LLM Gateway 实例生效；
- 无槽位时允许在请求剩余超时内做有界等待，超时返回可重试的
  `PROVIDER_CAPACITY_EXCEEDED`，不创建预算记录或 provider attempt；
- 等待时间计入 run 的主动执行时限，不计入额外 provider attempt；
- 取消请求必须尽快终止等待并释放槽位；槽位使用租约或等价机制，进程崩溃后
  有界回收；
- 并发限制不能改变已有的逻辑调用幂等、预算预占、未知费用和发布门禁。

## 7. 供应商退避、熔断与恢复

### 7.1 有限重试与抖动

- 现有每个 logical call 最多两个 provider attempt 的硬上限不变；
- 主模型可重试的运输错误、超时、429 和 5xx 才进入退避与备用模型尝试；
- 退避使用有上限的指数增长加随机抖动，并受 logical call 截止时间和 run 剩余
  主动执行时限约束；不得无限重试或超过 sleep；
- Prompt/Schema 配置错误、请求参数错误、敏感数据拒绝、输出事实或数字门禁失败
  不触发供应商熔断，不能被误判为供应商不可用；
- 单元测试通过可注入时钟和随机源固定退避结果，不在测试中实际 sleep。

### 7.2 熔断器

- 熔断键为 `provider + model_id`，状态为 `CLOSED / OPEN / HALF_OPEN`；
- 达到连续失败阈值或受控失败比例时打开，冷却期内直接跳过该模型，优先尝试 route
  允许的备用模型；
- 冷却结束后只放行有界探测请求；探测成功关闭，失败重新打开并延长冷却；
- 所有候选模型都处于 OPEN 时，不调用 provider，按现有 FR-22 使用确定性模板
  降级或明确失败；
- 熔断状态在多实例间共享，不能在每个实例各自累计而放大请求；
- 打开、半开探测和恢复都记录低基数指标、Trace 和审计日志，不记录 Prompt 原文。

## 8. 对外接口与用户展示

### 8.1 用户接口

新增或扩展只读接口：

```text
GET /v1/account/quota
```

返回用户可理解的额度状态，至少包含：

- 是否可用；
- 已使用和剩余展示值；
- 是否已耗尽；
- 下次可恢复方式；本版本只有管理员增额，不宣称自动重置。

前端在账号页展示“AI 服务额度”，不在用户页面展示 `CNY_MICRO`、provider、
模型费用、预算锁或内部原因码。额度耗尽时使用清晰、可执行的提示，例如：

> AI 服务额度已用完。当前不能发起新的智能问答，请联系管理员增加额度后继续使用；历史报告仍可查看。

### 8.2 管理接口

在既有员工后台身份和 CSRF 保护下增加：

```text
GET  /v1/admin/account-quotas?query=...
GET  /v1/admin/account-quotas/{account_id}
GET  /v1/admin/account-quotas/{account_id}/grants
POST /v1/admin/account-quotas/{account_id}:grant

GET  /v1/admin/platform-budget
POST /v1/admin/platform-budget:update
GET  /v1/admin/platform-budget/audits

GET  /v1/admin/runtime-controls
POST /v1/admin/runtime-controls:update
GET  /v1/admin/runtime-controls/audits

GET  /v1/admin/provider-circuits
```

管理端必须显示：

- 用户额度授予、可用、预占、已结算和待对账；
- 管理员增额表单与流水；
- 当前全站日周期、已用、预留和剩余；
- 当前全站日上限、紧急停止状态及最近修改审计；
- 熔断器状态和最近恢复事件摘要。

额度增额请求至少包含 `amount_micro_cny`、`reason`、`idempotency_key` 和可选
`expires_at`。金额必须为正整数；原因不能为空；请求必须有稳定幂等语义。

## 9. 可观测性

### 9.1 指标

沿用现有 OpenTelemetry、Prometheus、PostgreSQL 权威账本和 Grafana 体系，新增
以下低基数指标：

| 指标 | 类型 | 标签 |
| --- | --- | --- |
| `gateway_rate_limit_rejections_total` | Counter | `endpoint_class,reason` |
| `gateway_inflight_requests` | Gauge | `endpoint_class` |
| `gateway_sse_connections` | Gauge | `endpoint_class` |
| `run_queue_rejections_total` | Counter | `task_kind,reason` |
| `llm_provider_inflight_requests` | Gauge | `model_role,provider,model_id` |
| `llm_provider_circuit_state` | Gauge | `provider,model_id` |
| `llm_provider_retries_total` | Counter | `model_role,provider,reason` |
| `llm_budget_rejections_total` | Counter | `reason` |
| `llm_runtime_gate_rejections_total` | Counter | `gate,reason` |

- 指标标签只接受封闭枚举；禁止 `principal_id`、账号、IP、用户名、session/run ID；
- 用户额度、全站周期余额和拒绝原因分布由 PostgreSQL 权威账本读取；
- 全站日费用、余额和紧急停止状态进入现有 AI 可靠性 Dashboard；
- `llm_budget_rejections_total` 只表示 session／账号／全站费用预算拒绝；
  `EMERGENCY_STOP`、`CIRCUIT_OPEN` 和 `PROVIDER_CAPACITY_EXCEEDED` 使用
  `llm_runtime_gate_rejections_total`，不能混作费用账本；
- 费用 counter 只在结算时累加一次，预占、缓存重放和对账不能重复计费；
- Trace 可记录稳定错误码、`model_role/provider/model_id/attempt_no` 和操作类型，
  不记录 IP、账号、Prompt、响应或密钥。

### 9.2 日志和告警

结构化日志至少记录：

- 限流维度类别与接口类别，不记录具体 IP 或 principal 明文；
- 排队拒绝、worker 并发拒绝和在途模型容量拒绝；
- 账号额度拒绝、全站日上限拒绝和紧急停止拒绝；
- 熔断打开、半开、关闭；
- 管理员增额、全站上限变更和紧急停止审计事件。

全站日预算达到 70%、85%、95%、100% 时必须触发可查询的告警状态；本版本不要求
接入外部短信或值班平台。

## 10. 持久化与事务边界

新增 schema 必须使用 additive migration，不修改 `00`–`161` 历史迁移。历史
`llm_budget_scope` 和 `BUDGET_OVERRUN` 记录继续保留用于审计与会话使用量聚合，
但不再作为新模型调用的费用硬门禁。实现至少需要：

- 用户额度账户与授予账本；
- 每次 logical call 对账号额度和全站周期的预占／结算关联；
- 全站日周期预算与变更审计；
- 全站紧急停止控制与审计；
- 必要时为 run 排队和 worker 配额增加可锁定的控制行或等价并发安全实现。

规则：

- 金额与预留只以 PostgreSQL 账本为权威；Redis 不得保存唯一的用户余额或全站
  费用余额；
- 同一 logical call 的预占、结算、释放和对账必须幂等，重放不能重复扣减；
- 预占事务内不得执行 provider 网络调用；
- 用户账号和全站两层预算要共同提交或共同回滚；
- 数据库不可用时不得调用 provider，返回明确技术失败并保持已接受 run 可恢复；
- 保留期沿用现有安全与保留契约：费用、对账和控制审计按 180 天最小审计周期
  保留，不保存 Prompt、回答或健康原文。

## 11. 与现有契约的兼容和必须更新的文档

本契约改变 [LLM Gateway Runtime Contract](./llm-gateway-contract.md) 中
“每个 `principal + session` 使用固定 token／成本硬上限”的新调用语义：

- 新 session 不再获得独立费用上限，也不因创建 session 获得费用余额；
- 同一用户账号的多个 session 共享账号额度与全站日预算；
- 每个 logical call 仍保存 session、run、token 和成本，历史
  `llm_budget_scope` 数据不删除、不重写；
- 历史 session 的 `BUDGET_OVERRUN` 保留为审计事实，不再单独阻断新账号额度／
  全站预算事务；账号或全站超额仍按新规则失败关闭。

实施时必须同步更新：

1. `docs/prd.md` 的 FR-21，以及 FR-20 的多层预算关系；
2. `docs/specs/llm-gateway-contract.md` 的预算模型、错误码和 LG-01–LG-15 回归；
3. `docs/specs/runtime-observability.md` 的指标目录与 Dashboard 契约；
4. `GLOSSARY.md` 的账号额度、全站日上限、并发闸门和熔断术语；
5. `docs/gap-analysis.md`、`docs/dev-log.md` 和 `AI-RELIABILITY.md` 的实现状态；
6. 前端管理/账号页说明和运行时 runbook。
7. 服务依赖图、Gateway 与 LLM Gateway 的部署配置及内部调用说明，明确增加
   `Gateway → LLM Gateway BudgetControl` 控制面边，同时保留原用户任务链路。

## 12. 验收标准

- [x] 新账号只获得一次配置化初始免费额度；重复初始化、登录、创建 session 和服务
  重启均不重复赠送；
- [x] 同一用户创建多个 session 共享账号额度；不同用户额度隔离；账号仍有可用
  额度时，同一 session 的后续合法调用不受旧 50K token／session 成本记录阻断；
- [x] 管理后台可以按账号查询额度、增额并查看流水；重复幂等键不重复增额，同键异体
  返回冲突；
- [x] 管理员增额记录操作人、原因、金额、有效期和审计身份；普通员工无权操作；
- [x] 账号和全站两层预算在同一事务中预占；任一层不足都不创建 provider attempt；
- [x] 并发请求接近账号或全站上限时，原子预占不透支；
- [x] 供应商超时或 usage 未知时，账号和全站预占均保持待对账，不自动释放或重试；
- [x] 实际费用超过预留时相关层进入 `BUDGET_OVERRUN` 并阻止新调用；
- [x] 全站日预算按配置时区跨日，跨日迟到结算仍归属原计费周期；
- [x] 达到全站日硬上限或紧急停止开启时，所有新 provider 调用失败关闭；在途
  结算、取消、读取和发布不受影响；
- [x] 缓存命中不消耗账号或全站额度、不创建 provider attempt；常规额度耗尽和
  紧急停止后仍可按账号／全站 `BUDGET_OVERRUN`、归属与限流规则回放零成本缓存；
- [x] 按 IP、账号和接口类别的共享令牌桶在多 Gateway 实例下生效；Redis 不可用时
  受保护入口失败关闭；
- [x] 登录失败限流不再依赖单进程内存，多个实例不能绕过；
- [x] run 队列／活跃执行、SSE 连接和模型在途请求并发限制生效；容量不足返回稳定
  `429/503`，不出现 500 或部分建 run；
- [x] 瞬时供应商故障执行有界退避、抖动和备用路由；连续故障触发共享熔断，半开
  探测恢复；
- [x] Schema、敏感数据、事实或数字门禁失败不被误计为供应商健康故障；
- [x] 用户端显示清晰额度状态和恢复方式，不暴露内部费用计算和原因码；
- [x] 管理端可查看全站预算、紧急开关、熔断状态和相关审计；
- [x] Prometheus／Grafana 指标、Dashboard 与 PostgreSQL 权威账本一致，标签中无
  用户、IP、session 或 run 身份；
- [x] 隔离环境完成至少 100 个有效样本的并发压测，覆盖正常、排队、限流、预算拒绝、
  熔断和恢复，报告 P95/P99、错误率、队列和费用；见
  [完整压测报告](../qa/runtime-resilience-load-20270101/report-zh.md)；
- [x] 默认 CI 不调用真实付费模型；真实 provider 压力验证必须先获得显式费用授权；
- [x] 所有失败路径不绕过现有资格、事实、数字和发布门禁，不保证录取。
- [x] session／run 仍记录实际 token 和费用供聚合、展示与排障，但旧
  `llm_budget_scope` 硬上限不再阻止新调用；历史账本未被删除或追溯改写。

### 12.1 人工验收记录

- 验收结论：**通过**
- 验收日期：2027-01-02
- 验收人：Francis
- 验收环境：active release `rel_vp_aa13c51be91f812b4687276f`
- 验收请求：一次方案生成、一次政策问答、三次报告解释共 5 个 run 全部成功；
  4 次 provider attempt 全部成功，0 失败、0 本轮待对账、0 降级
- 本轮费用 `98,253 CNY_MICRO` 同时进入用户账号额度与全站日预算；全站日上限
  `10,000,000 CNY_MICRO` 生效，`unlimited_local=false`
- 限流、预算和运行时闸门拒绝均为 0；provider 在途请求为 0；熔断状态全部
  `CLOSED`；Grafana Dashboard 与 PostgreSQL 权威账本一致
- 历史已结算评测费用按验收人决定不追溯改账，不作为本次验收阻塞项

## 13. 实施拆分

1. **账号额度、全站预算与账本（#175）**
   - additive schema；
   - 账号和全站两层预算事务、授予、结算、对账和超额；
   - 旧 session 预算停止新调用阻断并保留统计／审计数据；
   - Gateway 到 LLM Gateway 的内部 `BudgetControl` gRPC；
   - 管理员增额与用户额度查询 API。

2. **共享限流与并发闸门（#176）**
   - Gateway Redis 令牌桶、登录共享限流和 SSE 租约；
   - Orchestrator 队列／活跃 run 上限；
   - LLM Gateway provider 在途并发。

3. **退避、熔断、全站上限与紧急停止（#177）**
   - 有界指数退避和抖动；
   - 共享熔断与半开恢复；
   - 全站日上限、阈值告警和紧急停止控制。

4. **界面、观测与验收（#178）**
   - 用户账号页与管理后台；
   - 指标、Trace 和 Dashboard；
   - 并发压测、CI、runbook 和正式验收记录。

## 14. 参考资料

- [PRD v1.3](../prd.md)
- [LLM Gateway Runtime Contract](./llm-gateway-contract.md)
- [Run Lifecycle Contract](./run-lifecycle.md)
- [Runtime Observability Contract](./runtime-observability.md)
- [Security and Retention Contract](./security-retention-contract.md)
- [上线、开源与 AI Agent 求职路线图](../production-and-agent-career-roadmap.md)
