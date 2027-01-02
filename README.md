# AI Gaokao Counselor · AI 高考志愿智能决策系统

[![CI](https://github.com/FrancisLv/ai-gaokao-counselor/actions/workflows/ci.yml/badge.svg?branch=release)](https://github.com/FrancisLv/ai-gaokao-counselor/actions/workflows/ci.yml)
[![PostgreSQL Integration](https://github.com/FrancisLv/ai-gaokao-counselor/actions/workflows/postgres-integration.yml/badge.svg?branch=release)](https://github.com/FrancisLv/ai-gaokao-counselor/actions/workflows/postgres-integration.yml)
[![Offline Evaluation](https://github.com/FrancisLv/ai-gaokao-counselor/actions/workflows/offline-evaluation.yml/badge.svg?branch=release)](https://github.com/FrancisLv/ai-gaokao-counselor/actions/workflows/offline-evaluation.yml)

> 面向需求模糊的考生与家长，提供可解释、可溯源的高考志愿决策支持。
>
> 核心原则：**LLM 负责语义理解与生成，确定性代码负责规则、资格门禁、数值与发布治理。**

当前仓库是一个**可本地运行、可完整验收的工程化版本**：用户端已经覆盖从自然语言画像采集、
冲稳保方案生成、资格校验、报告与志愿表到多轮修订的主流程；管理端已经覆盖招生章程导入、
解析、规则抽取、人工审核、高风险复核、规则集发布、省份启用和运行时版本管理。

本项目不会承诺录取，也不替代考试院或高校发布的信息。数据缺失、规则未覆盖或资格无法判断时，
系统明确失败关闭，不猜测、不编造结果。

可靠性不变量、故障矩阵、签字评测、CI 门禁和已知限制统一见
[AI-RELIABILITY.md](AI-RELIABILITY.md)。截至 2027-01-02 的统一质量、成本、延迟、
运行时韧性和失败复盘见
[AI 可靠性评测报告](docs/qa/ai-reliability-report-20270102-zh.md)。

---

## 已实现能力

### 1. 对话式志愿决策（用户端）

- 自然语言收集省份、年份、科类、分数、偏好和限制条件，支持补问、确认卡和纯表单降级。
- 当前验收范围为**湖南 2025 新高考 3+1+2**；省份或年份没有完整数据时明确返回错误，不回退、
  不伪造推荐。
- 根据位次换算、历史录取数据、招生计划和当前有效资格规则，生成冲 / 稳 / 保专业组方案。
- 支持多轮修订，例如调整地域、专业、学校、风险偏好、冲稳保数量；修订会形成新的不可变结果。
- 报告包含推荐理由、概率与位次依据、资格约束、风险提示、官方来源、免责声明和打印 / PDF 导出。
- 资格风险提醒会显示在对应专业旁，鼠标悬停可查看规则原文；体检提醒不会伪装成硬性淘汰条件。
- 支持志愿草稿编辑、专业组增删与重排、草稿风险预检、历史版本恢复和已保存志愿表。
- 全局严重疾病前置条款会在个性化推荐前要求用户确认；无法确认时停止生成个性化方案。
- 支持敏感信息授权与撤销、账户安全、历史结果恢复和数据删除流程。

### 2. 资格规则与确定性决策

- `svc-algo` 提供位次换算、录取概率估计、选科约束检查、资格评估、冲稳保优化和志愿草稿汇总。
- 选科要求以当年招生计划中的结构化 `subject_req` 为唯一执行来源；缺失或无法解析时返回 UNKNOWN，
  不允许相关候选绕过。
- 招生章程发布后的外语语种、单科成绩、体检、性别、毕业状态等资格规则按发布版本执行。
- 体检规则支持色弱、色盲、颜色识别障碍等条件拆分，以及原文显式声明的范围继承和排除关系。
- 规则支持 `DIRECT`、`INHERITED`、`EXCLUDED`、`ALL_MAJORS` 和
  `ALL_MAJORS_EXPLICIT` 等范围语义；“除若干专业外，其余专业”会同时保留全专业范围和精确
  排除清单。
- 无法唯一绑定招生计划的宽泛风险提醒不会按关键词扩围；审核员可以提交计划范围核对，或在
  确认无法精确映射后具名改为忽略。
- 资格结果区分 PASS / FAIL / UNKNOWN；任一必须满足的规则为 UNKNOWN 时仍按失败关闭处理。

### 3. 招生章程与规则治理（管理端）

- 支持人工上传、批量导入、原文对象存储、解析质量诊断、修订、更正和作废。
- 解析链路识别章节、条款、父子子项和完整语义上下文；当前规则抽取契约使用
  `source-unit-v6` 完整条款上下文。
- 规则抽取采用“预筛选模型 + 主模型”的分层流程，支持：
  - 规则召回门禁与按上下文统一分流；
  - 并发抽取、批量检查点、断点续跑和进度展示；
  - 超长上下文降级、Schema 反馈重试、截断恢复和单来源单元重抽；
  - 按配置 release 固定 Prompt、Schema、模型、硬提示清单和回滚版本。
- 抽取结果包含原文证据、条件表达式、专业范围、排除项、继承引用和规则模板，不由模型直接写
  计划代码。
- 规则审核页支持：
  - 逐条核对原文证据、判断逻辑、适用范围和继承关系；
  - 处理漏抽、错抽、资格风险提醒和计划范围无法核验；
  - 对全局严重疾病前置条款进行政策基线核对；
  - 高风险规则具名复核、规则集查看确认和整份章程批准。
- 规则集发布后支持按省份启用 / 暂停、运行时 release manifest、执行快照、规则版本和覆盖声明。
- 已发布规则集被后续 release 原样携带时，会复用与当前高风险绑定哈希精确匹配的复核记录；
  规则、计划或类别投影真实变化时旧结论仍会失效并阻断启用。
- 支持招生计划分页查询、每页条数切换、总数 / 总页数返回、专业组筛选，以及从规则审核页携带
  规则点名的专业和省份条件进行计划核对。

### 4. 专业类别与目录解析

- 支持导入国家本科专业目录，建立标准专业类及成员专业版本。
- 支持发现和导入学校年度招生目录，维护学校级专业类别定义。
- 支持从招生计划专业名称、公共专业备注、国家和学校目录自动解析专业类别成员，并保存证据、
  版本、依赖哈希和重算事件。
- 无法自动唯一确认时进入人工范围解析，不根据模糊词义猜测专业成员；V1 不支持的类别处理结果
  单独留痕。

### 5. 模型网关与发布治理

- `svc-llm-gateway` 统一持有模型密钥并管理模型调用，支持 DeepSeek provider 与 fail-closed 模式。
- 每次调用绑定：
  - 角色、模型路由和 allowlist；
  - 注册的 Prompt / Schema 版本；
  - 数据分类与敏感输入检查；
  - token / 成本预算预占与结算；
  - 主备模型 attempt、幂等、缓存、失败恢复和未知费用对账。
- 规则抽取、预筛、画像理解、报告生成等不同场景使用独立模型角色，不在业务服务中直连模型。
- 仓库包含画像采集、检索、规则抽取和联合评测 golden set、真实评测 / 影子报告、不可变证明、
  rollout policy 和回滚门禁。
- 管理后台使用独立员工身份与 `RULE_REVIEWER` / `RULE_PUBLISHER` / `DATA_GOVERNANCE`
  角色；模型审核、发布、省份启用和数据治理均保留具名审计记录。

---

## 系统架构

```text
浏览器 / 管理后台
        │
        ▼
svc-gateway（Go · Kratos）
  HTTP API / SSE / 用户与员工会话 / 管理后台 / 规则治理入口
        │
        ▼
svc-orchestrator（Python · LangGraph）
  画像采集 / 运行状态机 / 检索 / HITL / 资格编排 / 报告 / 验证与发布
        │                         │
        ▼                         ▼
svc-llm-gateway（Go）        svc-algo（Go）
  模型路由 / Prompt / Schema    位次 / 概率 / 资格 / 约束 / 优化
  预算 / 缓存 / 记账 / 对账
        │
        ▼
DeepSeek（仅调用 release allowlist 中注册的模型）

后台任务：
  charter-import / charter-extract-worker
  major-category-discovery / rule-admin
```

| 组件 | 位置 | 语言 | 主要职责 |
| --- | --- | --- | --- |
| Gateway | `cmd/gateway`, `internal/gateway` | Go · Kratos | 用户 API、SSE、账户、管理后台、规则集发布与省份启用 |
| Orchestrator | `services/orchestrator` | Python · LangGraph | RunLifecycle、画像、检索、资格与报告编排、证据验证 |
| LLM Gateway | `cmd/llm-gateway`, `internal/llmgw` | Go · Kratos | 模型路由、Prompt/Schema 治理、预算、缓存、重试与对账 |
| Algo | `cmd/algo`, `internal/algo` | Go · Kratos | 位次、概率、选科、资格、冲稳保优化和草稿汇总 |
| 章程抽取 worker | `scripts/process_charter_extractions.py` | Python | 分批抽取、预筛、并发、检查点、重抽和进度 |
| 专业目录 worker | `cmd/major-category-discovery` | Go | 学校年度专业目录发现与专业类别重算 |
| 前端 | `frontend` | Vue 3 · Vite | 用户端对话 / 报告 / 志愿表 / 账户，以及管理后台 |

服务边界仍然遵循：

- 服务间只通过 `api/` 中的 proto 生成客户端 / 服务端契约通信；
- LLM 不计算位次、概率、配额或资格结论；
- 强结构化数据只走 SQL，不允许拼字符串读取；
- 无可靠数据、无规则覆盖或关键事实无法验证时明确返回 UNKNOWN / 拒绝推荐。

---

## 当前范围与边界

- **当前数据范围**：湖南 2025 新高考 3+1+2。省份适配器与数据表按可扩展方式设计，但其他省份
  没有对应适配器和完整数据时会明确拒绝，不回退到湖南数据。
- **年份**：默认配置为 2025；请求其他年份时明确提示当前系统不支持，不混用历史数据。
- **V1 招生类型**：普通本科专业。艺术类、体育类、定向类等特殊类型规则会标记为 V1 暂不支持，
  不进入可执行资格规则。
- **招生数据**：当前版本直接读取“当前有效招生数据”，不复制整套招生计划快照；规则集和
  运行时 release 保留规则版本、覆盖声明、执行快照与数据修订标识。
- **部署状态**：仓库已提供本地运行、Compose 和验收脚本，但不应直接视为面向公网的完整生产
  运维方案。上线前仍需按 [上线前步骤](上线前步骤.md) 完成迁移、配置、密钥和发布检查。
- 系统仅提供决策支持，不代替官方填报，也不保证录取结果。

---

## 目录结构

```text
ai-gaokao-counselor/
├── AI-RELIABILITY.md         # 可靠性不变量、故障矩阵、签字评测与复现入口
├── api/                     # proto 单一事实来源（Go / Python 共用）
├── cmd/                     # gateway / llm-gateway / algo / 导入与目录工具
├── internal/                # Go 服务实现：gateway / llmgw / algo
├── services/orchestrator/   # Python LangGraph 编排、检索、验证与报告
├── frontend/                # Vue 3 用户端和管理后台
│   ├── admin/               #   /admin/* 管理页面
│   └── src/admin/           #   规则审核、规则集、材料、计划、类别解析
├── scripts/                 # 数据导入、规则抽取 worker、评测与验收工具
├── migrations/              # 有序数据库迁移（历史迁移只增不改）
├── configs/                 # 服务配置、省份适配器与模型路由配置
├── data/                    # golden set、共享政策、测试数据资产
├── deploy/                  # Docker / Compose 配置
└── docs/                    # PRD、ADR、算法、开发指南和验收记录
```

主要页面：

- 用户端：`/index.html`（对话与推荐）、`/report.html`、`/wishlists.html`、`/account.html`
- 管理端：
  - `/admin/materials.html`：招生章程材料
  - `/admin/charter-rule-review.html`：抽取批次与规则审核
  - `/admin/rule-set-view.html`：规则集查看、发布和省份启用
  - `/admin/enrollment-plans.html`：招生计划查询与核对
  - `/admin/major-class-resolutions.html`：校内教学单位和专业类别解析
  - `/admin/account.html`：员工账户与安全

---

## 快速开始

### 前置依赖

- Go 1.25（以 `go.mod` 为准）及系统 `protoc`
- Python 3.11+，依赖见 `services/orchestrator/pyproject.toml`
- Node.js 20.19+（推荐 24）及 npm
- PostgreSQL 16+；本地开发不强制使用 Docker

```bash
export PY="$(conda info --base)/envs/ai-gaokao-counselor/bin/python3"

# 仅在修改 proto 后执行
make api PY="$PY"

# 构建 Go 服务与内部工具
make build

# 默认测试
make check test
make py-check py-test PY="$PY"

# 前端依赖、测试与构建
npm --prefix frontend ci
npm --prefix frontend test
npm --prefix frontend run build
```

本地分别启动核心服务：

```bash
make run-gateway
make run-llm-gateway
make run-algo
make run-orchestrator PY="$PY"

npm --prefix frontend run dev
```

模型密钥只放在 `.env` 或部署密钥中，并由 `svc-llm-gateway` 持有。示例变量见
[.env.example](.env.example)；真实 DeepSeek 调用需设置 `LLM_PROVIDER_MODE=deepseek` 和
`DEEPSEEK_API_KEY`，默认 `fail_closed` 模式不会外发请求。

规则抽取常驻 worker：

```bash
make charter-extract-worker \
  PY="$PY" \
  DSN="postgresql://USER@localhost:5432/DATABASE" \
  CONFIG_RELEASE_ID="rel_charter_extract_2025_v32" \
  EXTRACTION_VERSION="source-unit-v6"
```

更完整的环境配置、数据库迁移、验收启动和故障排查见
[开发指南](docs/development-guide.md) 与 [上线前步骤](上线前步骤.md)。

---

## 验证入口

```bash
make build && make check test
make py-check py-test PY="$PY"
npm --prefix frontend test
npm --prefix frontend run build
```

真实数据库集成测试必须显式配置隔离或只读 DSN，不应直接指向生产库：

```bash
export ALGO_TEST_DSN='postgres://USER@localhost:5432/TEST_DB?sslmode=disable&default_transaction_read_only=on'
make test-integration test-race

export GATEWAY_TEST_DSN='postgres://USER@localhost:5432/TEST_DB?sslmode=disable'
go test -tags integration ./internal/gateway -count=1
```

---

## 文档

- [PRD](docs/prd.md)：目标态与验收边界
- [开发指南](docs/development-guide.md)：架构、配置、运行和测试
- [算法说明](docs/algorithms.md)：位次、概率、资格和冲稳保口径
- [现状与差距分析](docs/gap-analysis.md)：目标能力与代码现状
- [AI 可靠性证据入口](AI-RELIABILITY.md)：不变量、故障矩阵、签核索引与复现入口
- [AI 可靠性评测报告](docs/qa/ai-reliability-report-20270102-zh.md)：统一质量、成本、延迟和边界快照
- [架构决策 ADR](docs/adr/)：关键取舍与否决方案
- [开发与验收记录](docs/dev-log.md)：真实问题、修复和验证证据
- [招生章程导入与抽取](docs/charter-import-acceptance.md)
- [规则审核契约](docs/specs/rule-review-contract.md)
- [规则抽取评测契约](docs/specs/charter-rule-extraction-evaluation.md)
- [上线前步骤](上线前步骤.md)

本项目是工程实践与面试展示项目，优先选择可验证的工程闭环、明确的失败边界和可回放证据，
而不是把模型输出包装成不可审查的“智能结论”。
