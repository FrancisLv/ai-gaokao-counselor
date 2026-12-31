# CI 与 AI 可靠性证据门禁契约

| 项 | 内容 |
| --- | --- |
| 版本 | v0.1 |
| 状态 | 已实施；已在 GitHub-hosted runner 完成正式验收（2026-12-31，Francis） |
| 上游 | `docs/production-and-agent-career-roadmap.md`、`docs/specs/runtime-observability.md`、`docs/specs/evaluation-slo-contract.md` |
| 关联 | `docs/specs/durable-agent-execution.md`、`docs/specs/report-policy-qa.md`、GitHub issue #151 |

## 1. 目标与边界

把已经存在的 Go、Python、前端、PostgreSQL、可观测性和离线评测能力接入 GitHub
持续门禁，并形成一份可审核、可复现、能够明确区分已签字与草稿状态的可靠性证据
入口。

本需求解决三个问题：

1. 当前仓库没有 `.github/workflows`，全部验证依赖开发者本机环境；
2. 可靠性测试、签字评测和架构说明分散，外部读者难以快速判断“已经证明什么”；
3. 数据库迁移、事务、lease fencing、预算账本和 pgvector 约束必须对每次提交自动
   回归，避免单元测试通过与真实 PostgreSQL 行为脱节。

不在本版本范围内：

- 在普通 PR 中调用真实付费模型；
- 自动部署服务、发布镜像或修改 active release；
- 通用限流、熔断、并发闸门和全站日费用上限；
- 浏览器 Playwright 全链路 E2E；
- 修改用户可见业务行为、算法、数据或资格规则。

## 2. CI 分层

### 2.1 PR 快速门禁

每个指向 `release` 的 PR 和推送到 `release` 的提交运行：

- Go：`go build ./...`、`go vet ./...`、默认 Go 测试和 `sqlc diff`；
- Python：语法、模块导入检查和离线测试；
- 前端：`npm ci`、`npm test`、`npm run build`；
- 配置：`make obs-check compose-check` 和 `git diff --check`；
- 生成物：proto／sqlc 生成物不得与应用代码漂移。

所有 PR job 不得配置模型 API Key，不得连接共享验收库或生产库，不得调用供应商。

### 2.2 PostgreSQL 集成门禁

使用临时 `pgvector/pgvector:pg16` 服务运行需要真实数据库的关键回归：

- 空库迁移和至少一条已存在的升级迁移路径；
- Run 状态机、幂等确认、取消／发布竞态和 lease fencing；
- Durable Agent、checkpoint 重放、工具幂等账本与 worker 接管 Span Link；
- LLM Gateway 预算预占、结算、缓存／重放、待对账和预算拒绝；
- 可观测性端到端、隐私、Collector 故障隔离和节点耗时样本；
- pgvector `0.8+` 与 `pg_trgm` 扩展可用性；扩展缺失或版本不足必须失败。

每个会重置 schema 的测试套件必须使用独立数据库或独立 job，不得并发共享可变
数据库。测试数据只来自合成夹具，不读取本地验收库、生产数据或真实用户画像。

### 2.3 离线评测门禁

运行冻结 fixture 和确定性替身即可完成的签字评测：

- 画像采集；
- 受控只读查询和政策问答；
- 报告解释；
- 历史概率；
- Agent 轨迹；
- 规则抽取契约。

评测门禁必须读取数据 manifest 的签核状态。`PENDING_SIGNOFF` 数据只能生成诊断
或契约结果，不能冒充 `authoritative_quality=true`，也不能作为正式发布质量结论。

### 2.4 收费真实模型评测

真实模型评测不进入普通 PR。后续如增加手动或定时工作流，必须满足：

- 只能通过 `workflow_dispatch` 或受控计划触发；
- 显式提供费用和 Token 上限；
- 密钥只来自 GitHub Secrets，Fork PR 不获得密钥；
- 保存不可变 EvalRun 并在达上限时停止；
- 工作流只负责安全调度，不绕过现有费用授权和签核门禁。

本版本不实际运行收费评测，只保证已有确定性门禁和证据链路稳定。

## 3. 运行环境与依赖

第一版固定以下运行时：

| 组件 | 版本／策略 |
| --- | --- |
| Go | `1.25`，与 `go.mod` 一致 |
| Python | `3.11`，与现场验收环境一致 |
| Node | `24`，使用 `frontend/package-lock.json` 和 `npm ci` |
| PostgreSQL | `pgvector/pgvector:pg16`；启动后校验 pgvector `>=0.8` 和 `pg_trgm` |

Python 依赖包含 `sentence-transformers`，CI 必须安装 CPU-only PyTorch，避免拉取
无用的 CUDA 运行时，同时不能跳过需要导入 `sentence-transformers` 的导入检查。
Go module、pip 和 npm 使用可失效的缓存，但测试数据库、用户主目录和验收环境变量
不得缓存或复用。

GitHub Actions 固定到明确版本；建议固定官方 action 的完整 commit SHA，并通过
受控更新机制升级。所有 workflow 使用最小权限 `contents: read`，设置
`concurrency` 取消同一分支的重复运行，并为每个 job 设置合理超时。

## 4. 可靠性证据入口

在仓库根目录新增 `AI-RELIABILITY.md`，作为外部读者进入可靠性材料的单一入口。
它至少包含：

1. 核心不变量：LLM 不产生数值与候选、`UNKNOWN` 不放行、关键事实失败关闭、
   单一合法执行者发布、未知费用不重试、旧 release 不用于恢复或发布；
2. 故障矩阵：故障点、检测方式、重试／降级、恢复方式、用户可见结果和对应测试；
3. 已签核评测索引：数据集、签核版本、EvalRun、指标摘要、适用范围和限制；
4. OTel／Prometheus／Grafana／隐私／Collector 故障演练的验收入口；
5. 本地与 GitHub Actions 的可复现命令；
6. 当前未完成能力，例如统一端到端评测、运行时限流和压测；
7. 三分钟说明和十分钟演示路径。

证据文档不得复制会快速漂移的大量指标；引用已签字 manifest、EvalRun 和测试文件。
若保留摘要数值，必须同时标注来源、版本和生成时间，并区分
`SIGNED_OFF / DRAFT / NOT_RUN`。

## 5. 分支与合入门禁

- 开发在从最新 `release` 创建的功能分支完成，验收后合并回 `release`；
- 第一版 required checks 至少包含 PR 快速门禁、PostgreSQL 集成门禁和离线评测
  门禁；
- 收费模型工作流不是普通 PR 的 required check；
- workflow 首次在远端运行后，由具备仓库管理权限的人配置 branch protection 和
  required checks；
- 文档必须列出稳定、可识别的 required check 名称，便于维护。

## 6. 验收标准

- [ ] 推送到 `release` 或创建 PR 后，快速门禁自动运行 Go、Python、前端、配置与
  生成物检查；
- [ ] 快速门禁在干净 GitHub-hosted runner 上通过，Python 使用 CPU-only PyTorch；
- [ ] PostgreSQL job 从临时 pgvector 数据库启动，验证空库迁移、核心可靠性和可观测
  性回归，并校验 pgvector `>=0.8` 与 `pg_trgm`；
- [ ] 会重置 schema 的测试套件使用隔离数据库或独立 job，不共享可变状态；
- [ ] 离线评测门禁只运行确定性 fixture，正确区分签核与草稿，不调用付费模型；
- [ ] PR job 无模型、数据库生产或其他秘密；Fork PR 不获得 Secrets；
- [ ] `AI-RELIABILITY.md` 可用于定位不变量、故障矩阵、签字证据、测试入口、已知
  限制和演示路径；
- [ ] README 链接到可靠性证据、CI 状态和本地复现命令；
- [ ] `make obs-check compose-check`、workflow 配置解析和工作流内命令在干净环境
  通过；
- [ ] 人为制造一个 Go／Python／PostgreSQL 门禁失败时，对应 check 明确变红并阻止
  合并；
- [ ] 实现不修改 active release、不调用真实付费模型、不改变用户可见业务行为。

## 7. 实施拆分

1. **基础 CI**
   - 运行时固定、缓存、CPU-only PyTorch；
   - Go、Python、前端、配置和生成物检查；
   - 最小权限、并发取消和超时。

2. **PostgreSQL 与可靠性集成 CI**
   - 临时 pgvector 服务、扩展版本校验和数据库隔离；
   - RunLifecycle、Durable Agent、LLMGW 预算／对账、可观测性关键套件；
   - 主分支定时或发布前运行更完整的数据库回归。

3. **离线签字评测门禁**
   - 选定当前真实签字的评测 manifest；
   - 执行确定性契约评测；
   - 验证签核状态、不可变哈希和失败门禁。

4. **可靠性与面试证据收口**
   - 新增根目录 `AI-RELIABILITY.md`；
   - 建立故障矩阵和测试索引；
   - 更新 README、演示顺序和已知限制。

收费真实模型工作流、Playwright E2E、部署／镜像发布、运行时限流与熔断作为后续
需求，不阻塞本规格。

## 8. 参考

- `docs/specs/evaluation-slo-contract.md`
- `docs/specs/runtime-observability.md`
- `docs/runtime-observability-runbook.md`
- `docs/production-and-agent-career-roadmap.md`
- `data/golden/*/manifest.json`
- `Makefile`
