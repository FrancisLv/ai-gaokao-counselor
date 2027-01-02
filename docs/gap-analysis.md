# Gap Analysis：PRD 需求 × 代码现状

| 项 | 值 |
| --- | --- |
| 文档版本 | v1.0 |
| 目的 | 把 `prd.md` 的 27 条 FR 逐条对照**真实代码**，给「现状 / 证据文件 / 剩余工作」，并合并 `agent-architecture-review.md` 的 19 项问题，作为拆票与 Codex 上下文的事实底座 |
| 基准 | 现状以**仓库代码实测**为准；目标态以 `prd.md` **v1.3** 为准（已修正矛盾与发布范围、为目标态唯一权威）；决策理由以 `docs/adr/` 为准；`agent-architecture-review.md` 已降级为历史存档 |
| 方法 | 通读 gateway / orchestrator / algo / llmgw / rag / migrations 源码，grep 调用点与表名，不轻信任何登记文本（含审查报告本身） |
| 生成时间 | 2026-11-18 |

> 本文档只做**只读分析**。原 6 项开放决策已于 2026-11-18 全部拍板，集中在 §6，正式记录见 `docs/adr/0001`~`0006`。

---

## 0. 图例

| 标记 | 含义 |
| --- | --- |
| ✅ 已实现 | 代码已落地且可独立验证（多为 svc-algo 与离线 RAG） |
| 🟡 部分 | 有骨架 / 离线可用 / 契约已定，但未接线或未覆盖全部口径 |
| ⛔ 缺失 | 仅有 TODO 桩或完全没有 |
| 🔵 设计目标 | PRD 已按审查回填为需求，代码尚未实现（默认态，不得对外声称为已具备能力） |

四服务一句话快照：

- **svc-algo（Go）**：既有四 RPC 全部实现（`RankConvert / EstimateProb / CheckConstraints / OptimizeWishlist`）；`EvaluateEligibility` 已具备 release-bound 规则、生命周期、覆盖声明、受限 AST、条件字段 typed facts，以及专业五态与组级硬门禁。组内任一 FAIL 使整组不可推荐；薄 service + biz usecase 分层，仍是当前最成体系的已实现能力。
- **svc-orchestrator（Python/LangGraph）**：RunLifecycle 已提供持久 run/interrupt/租约、画像补问与确认、算法执行和事实验证；`RetrievePolicy`、受控报告叙事及报告后意图分类已接线，后两者通过 llmgw 调用。首次服务端自然语言画像已由独立 `intake.py` 和 worker 接线（默认灰度关闭），具备类型化补问、显式降级和重新确认；完整 POLICY_QA 答案和 Critic 仍未实现，真实语义质量待授权评测。旧 `graph/nodes` 草图不能作为生产能力依据。
- **svc-gateway（Go）**：`CreatePlan / ConfirmProfile / BackfillProfile` 已转发 RunLifecycle，并有身份校验、CSRF 和事件接口。`CreatePlan` 已追加与旧 `user_text` 结构化 JSON 互斥的类型化自然语言输入；`ResumeRun` 薄转发补问／修正，principal 取鉴权上下文，不在 gateway 调模型。
- **svc-llm-gateway（Go）**：🟢 治理 seam 与 DeepSeek provider 已具备可信 principal、session/run/release 校验、封闭角色与消息协议白名单、release-bound route/模型白名单/价格、注册 prompt/schema、结构化输出、六类数据分类、原子预算、主备 attempt、未知费用对账、缓存及类型化 `Chat/StreamChat`；报告叙事和模糊意图分类已接 orchestrator，失败时确定性降级。真实调用仍需注入 DeepSeek key；账单对账 adapter 和真实付费模型质量评测需继续补。

---

### 当前执行：湖南 2025 历史小闭环

优先完成限定院校范围的“输入 → 补问 → 确认 → 推荐 → 解释 → 修订”，不扩展通用政策答案、Critic、平台功能或公网部署，也不把内部闭环等同于 PRD 的 `V1_DEMO`／`V1_FORMAL` 发布达标。

只读盘点仍未找到可直接验收的统一 release：主库规则及覆盖为空；`ai_gaokao_migration_2025` 仅中国农业大学有 5 条已发布规则、2 条限定该校的 `FULL` 声明。规则绑定 `rel_charter_import_7644d58806338fa58b3d`，招生计划／历史／一分一段绑定 `rel_charter_import_f1c5a3c8b98c977da9eb`，两者不能互相替代。当前 staging 的章程数量也不再等于下文历史迁移报告中的数量。

[只读盘点](dev-log.md#湖南-2025-历史小闭环只读数据盘点)保留盘点时点事实，本轮后续未重查源库。六校候选范围已确认：中国农业大学、湘潭大学、湖南科技大学、长沙理工大学、湖南农业大学、中南林业科技大学；这不是 `FULL` 覆盖签字。

已实现精确历史 release 锁定、manifest／候选集合门禁、历史范围展示、服务端类型化采集和前端补问／确认／表单降级。画像采集问题使用稳定身份跨轮保留，模型只能提交带本轮原文依据的解决提议；专业身份按当前画像 scope 校验。修订基线取父结果的服务端确认画像；SSE 游标恢复与轮询并行。合成隔离库已验证锁定不回退、父画像防篡改、回答幂等、worker 在解析后中断恢复及租约 fencing。离线浏览器已验证补问重试、表单不被轮询覆盖、刷新仍需确认、历史报告／打印范围；不能算真实模型验收。完整合成库回归 491 项通过、1 项真实 algo 测试跳过，浏览器 13 项通过、4 项真实 gateway 场景跳过；分层结果及复现命令见 [实施记录](dev-log.md#湖南-2025-历史小闭环实现与分层验证)。

[Profile 契约 §10–11](specs/profile-contract.md#10-历史小闭环自然语言采集增量)和 [20 条语义评测集](../data/golden/profile-intake-hunan-2025-v0.1.0/manifest.json)已补齐，语义预期已由 Francis 签字。第一次 30 次授权完成首轮全量与修复定位；第二次将累计 attempt 上限提高至 100 后，最终 v4 同版本 20/20 全量通过，累计 50 次 provider attempt、约 0.99 元、未知费用 0。该结果不替代真实材料审核、隔离统一正式 release、全省一分一段分母及内容完整性证明和完整资格报告验收；历史 `FULL_PROVINCE` manifest 声明不能代替完整性证明。

## 1. FR × 现状矩阵

> 「证据」列给出实测文件与行号；「关联」列指向审查报告问题编号（见 §2）。

### 1.1 交互与任务底座（FR-01 ~ FR-07）

| FR | 现状 | 证据（文件:行） | 剩余工作 | 关联 | 里程碑 |
| --- | --- | --- | --- | --- | --- |
| FR-01 对话式画像采集（P0） | 已接线，真实验收待完成 | `intake.py`、`intake_state.py`、追加 proto、gateway 和 `useConversation.ts`：先受理再解析、稳定问题身份、白名单／证据校验、不可变 revision、补问／确认、显式表单降级；服务端／前端独立灰度默认关闭，旧结构化路径保留 | 用户定标语义集；已审核统一历史 release 与授权真实模型下的多轮质量和费用验证 | P1-02, P1-14, §9.2 | 历史小闭环实施中 |
| FR-02 画像确认 HITL（P0） | ✅ 前后端已接 | `migrations/09_profile_run_lifecycle.sql`、`app/run_lifecycle` 实现不可变画像 revision、确认卡 interrupt 与 ResumeRun；gateway `/v1/plans/{session_id}/profile:confirm` 和前端画像卡已真实联调 | 后续仅补更多条件必需字段的确认交互 | P1-03, P1-13, §9.1 | M2 已接 |
| FR-03 条件必需按需补问（P0） | 🟡 有冲突 | `graph/nodes/check_conditional.py:15` 现实现为「问所有条件字段」，`:13` TODO 注明应由候选硬要求驱动 | 改为候选驱动（候选无体检限制则不问体检）；接 backfill interrupt；UNKNOWN 不放行 | P1-02 | M2 |

> 2026-11-24 状态补记：正式 RunLifecycle 已改为由 `EvaluateEligibility` 返回的
> `missing_fields` 驱动 `BACKFILL_ASK`，按字段合并补问、最多 6 轮，回答后创建新
> `profile_version` 并重新确认和评估；前端已提供补问卡、敏感体检数据同意与“不提供”出口。
> 迁移 56/57 新增体检事实、规则抽取批次、候选审核、覆盖证明和候选晋级 DRAFT 审计。
> `graph/nodes/check_conditional.py` 仍是未接入生产 run 的旧草图，不能作为现状依据。
> 规则审核、覆盖证明和发布已有独立 `/admin/rules.html` 后台。2026-12-01 起管理后台改用
> 独立 `employee_account`、`employee_role` 和员工登录会话；旧 `admin_account_role` 不再
> 产生管理权限，普通用户账号不能进入。
> 当前剩余工作是把目标报考年的全部候选官方材料实际跑完 `rule_extract → 人工审核 → 发布`
> 数据流程；代码闭环本身已完成。
> 2026-11-24 审核方式已按 ADR-0033 实现首个纵向闭环：迁移 59 增加不可变审核计划、
> 分组任务、成员映射、质量门禁和覆盖签字；gateway 新增计划生成、批量决定、就绪度检查
> 与原子发布接口；`/admin/rules.html` 改为按任务审核。`AUTO` 仍关闭，下一步是基于
> 影子试运行引入自动审核政策，不能把当前“机器分流”等同于“模型已自动审核”。
> 2026-11-30 按 ADR-0038 收窄人工任务粒度：规则模式跨学校归并；遗漏审计按同一文本块、
> 同一发现类型和同一原文引用形成证据组；映射歧义和缺失画像字段转数据治理队列，仍阻断
> 发布但不能由规则审核员用“无需规则”关闭。按 ADR-0040 已增加 `DATA_GOVERNANCE` 角色和
> `DATA_HANDLED` 处置，后端按 finding 类型校验角色。按 ADR-0041 已增加模板级审核归并和
> `auto-review-shadow-v1` 影子统计；按 ADR-0042 已增加跨校规则模式族，低风险选科规则可按
> 语义族归并。按 ADR-0043 已增加版本化省份适配器和绑定来源记录，当前只配置湖南 2025。
> 2026-12-11 按 ADR-0069 收口：3+1+2 选科约束以 `enrollment_plan.subject_req` 为唯一执行
> 来源，章程选科表和叙述性选科要求不进入规则来源单元、候选、模板或覆盖账本；计划选科字段
> 缺失或无法解析时相关专业组失败关闭。
> 按 ADR-0044 已增加绑定异常簇持久化和计划统计；簇级处置传播仍未实现。真实 `AUTO` 任务
> 仍未实现，影子候选不会自动批准。按 ADR-0045 已增加 CLI 簇处置和安全专业别名传播，
> 按 ADR-0046 已接入管理 API 与审核页异常簇面板；历史绑定重算仍依赖重新抽取或重新绑定。
> 2026-11-24 章程导入已按 ADR-0034 实现首个闭环：迁移 60、材料导入 API、不可变修订版、
> 自动解析、对象存储本地适配器、CLI、材料页、更正/作废、抽取排队和独立抽取 worker。
> 仍需完成生产对象存储适配器、真实 llm-gateway 配置下的抽取验收、全量旧数据迁移和
> 影子质量评估；旧 `ingest_charters.py` 仍是直接写库脚本，不能当作新目标态。
> 2026-11-24 已完成 2025 章程官网 URL 批量补全和人工搜索复核：2877 份中 2869 份官方
> URL 已确认，8 份仍缺失、1 份搜索误匹配被拒绝；已生成 2811 份唯一章程导入包。全量
> 实际入库、规则抽取、审核和发布尚未执行。
> 同日完成 100 份真实章程 staging 迁移验收：96 份解析成功，4 份无 URL 保持
> `UNVERIFIED_SOURCE`，0 失败；尚未调用 LLM 抽规则。详见
> `docs/charter-pilot-migration-report.md`。
> 2026-11-24 全量 staging 迁移完成：批次 `charter_import_2a1c900e9d28c519` 共 2811
> 个唯一身份，2806 份 `PARSED`、5 份 `UNVERIFIED_SOURCE`、0 失败；迁移 61 将湖南
> 2025 本科批 6 个旧校名共 86 行计划回填到当前院校身份。仍有 32 所计划学校无 2025
> 章程资产，必须 fail closed。规则抽取、审核和发布仍未执行。详见
> `docs/charter-full-migration-report.md`。
> 2026-11-24 已完成真实 `rule_extract` 20 份文档级试点：发布 v5 配置 release，修复公开章程
> 敏感词误拒，增加画像字段/计划专业/typed AST/原文语义的确定性校验，并把同一导入批次收敛为
> 单一共享 release 与抽取批次。15 份汇总批次 188 条候选中 74 条硬规则待人工审核；两份章程
> 聚合计划为 14 条 `EXCEPTION`、12 条信息/样本、`AUTO=0`。尚无人工决定、覆盖签字或规则发布。
> 详见 `docs/charter-extraction-pilot-report.md`。
> 2026-12-07 已建立 `CharterRuleExtraction` 高层 seam，并按 #52 从完整解析文本确定性枚举
> 规则来源单元、保存 `hard-cues-v1` 硬提示清单和单文档覆盖汇总；审核读取接口及页面可展示
> 未处置/零候选单元。当前仍使用 legacy chunk 级模型语义，只有正文完全对应的候选才形成
> 单元处置；集成分支后续 #53 已增加逐单元模型 Schema、递归拆分与异常持久化；
> 精确规则证据和最终覆盖批准门禁仍分别由 #55/#59 收口。
> 2026-12-07 #56 已将逐单元规则模型收敛为 `scope_basis + major_names + evidence`，
> 模型不得返回专业组或代码；抽取模块内新增确定性专业编译器，按完整省年科批组码名身份
> 生成 offer，并以 `COMPILED/PARTIAL/ALL_MAJORS/NOT_APPLICABLE/AMBIGUOUS/NEEDS_REVIEW`
> 阻断问题范围。迁移 92 保存不可变编译和具名全部专业确认；审核页展示诊断与服务端
> blocker，省份发布按专业组拆分同模板执行规则。精确证据持久化仍归 #55，覆盖总门禁仍归
> #59；当前没有执行全量 2811 份章程重抽或人工范围签署。
> 2026-12-07 #54 已把解析结构接入同一链路：新导入并行保存 `parsed-text-v1` 与
> `parsed-structure-v1`，审核接口/页面展示 `parse_quality`，无候选但绑定 release 的文档仍可见；
> `EMPTY_BODY` 阻止抽取，`EMPTY_BODY/TABLE_RELATION_LOST` 阻止审核完成与章程批准。#52 在结构
> artifact 存在时从正文块生成来源单元并保存 `structure_block_id`，家具区不进入证据，关系丢失
> 表格降级为待处理段落。上述结论来自合成 fixture 与隔离库定向测试，真实 2811 份章程质量重算
> 和人工处置尚未执行。
> 2026-12-07 #60 已建立 18 个 case 的不可变规则抽取 golden 草稿及 fixture harness，覆盖硬
> 规则/提醒、长目录、跨单元证据、代码碰撞、精确专业名、范围扩张、第二十四条、多编号体检、
> 语种/单科/性别/毕业状态/特殊计划和三种格式异常；指标包含硬召回、精确率、范围、证据 span、
> 重复率、Schema 恢复和未闭合单元。高风险绝对门禁已编码，但数据集仍为 `PENDING_SIGNOFF`，
> fixture baseline `authoritative_quality=false`。
> #60 另在已提交的湘潭大学真实章程快照上完成隔离脚本化新旧影子对比，新版发现英语语种硬规则、
> 旧版判为说明；报告不写正式批次/规则集/release，人工差异核对仍待完成。迁移 96 与
> `charter_rule_extraction_rollout_policy` 实现 `LEGACY/SHADOW/SOURCE_UNIT` 新批次切换与
> LEGACY 新版本回退；真实模型评测、真实影子批次人工 PASS、正式签字、2811 份重抽和全量运营
> 迁移仍是明确交接项，不能冒充完成。技术契约与交接见
> [规则抽取评测契约](specs/charter-rule-extraction-evaluation.md) 和
> [运营交接](charter-rule-extraction-rollout-handoff.md)。
> 2026-12-07 review 修复进一步闭合：ADR 重抽决策改为唯一的 `0065`；解析结构标注章节、
> 条款和上下文角色，来源单元按真实条款建立规则组；worker 不再自行枚举单元/盘点硬提示；
> rollout policy 的 Prompt/Schema/unitization/hard-cue 版本进入抽取请求；`MAJOR_GROUP`
> 按组上下文编译，`ALL_MAJORS_EXPLICIT` 扣除例外 offer；source-unit 路径接入确定性体检
> 规则；跨批上下文连续传递；golden `v0.2.0-draft` 显式保存证据单元标记与偏移，并按规则
> 类型/文档格式/高风险拆分指标。`NO_RULE_EXPLAINED` 改由审核员具名接口产生，页面区分
> 机器判定的 `NOT_RELEVANT`。迁移 97 持久化不可变评测/真实影子证明，activation 只读取
> 数据库证明并核对报告、数据集和版本身份。真实模型评测与真实影子人工 PASS 仍未完成。
> 迁移 107 增加 `OUT_OF_V1_SCOPE` 来源单元处置与独立覆盖计数：艺术、体育等 V1 普通本科
> 候选域之外的条款在模型调用前确定性关闭，不生成候选或异常门禁。
| FR-04 多轮修正与协商探索（P1） | 🟡 报告后筛选修订已接 | 报告后消息由 orchestrator 路由：解释创建绑定父结果的 `EXPLAIN_RESULT`，省份/城市/专业/学校层次/院校排除/风险变化创建 `REVISE_PLAN`；省份与城市分别使用独立硬约束。专业“想学 / 喜欢”只写受控名称软兴趣，“只看 / 仅限”才写 `required_major_names` 精确硬限定，相关专业扩围必须用户明确接受。明确“增加冲档”由 deterministic 规则直接写入偏冲刺与 `MORE_RUSH`，即使风险偏好已是偏冲刺也执行目标档门禁；含义模糊时才进入受限 LLM，意图调用只携带当前风险偏好和冲稳保数量。若修订后目标档没有实际增加则以 `TARGET_ALLOCATION_UNSATISFIED` 保留旧报告。无关问题与范围外问题分别返回 `off_topic / out_of_scope`，安全危机输入优先 `safety_support`，三者均不创建 run。同一 session 记录 `parent_result_version`，重新确认画像并完整重算，旧结果不可变。大区表达使用 release 绑定的七区目录和结构化 `SELECT_PROVINCES` 澄清；未确认时不创建修订 run，确认后只固化具体省份，显式取消才可绕过该限制 | 任意自然语言约束抽取、Critic 协商与软偏好增量复用仍待增强；当前不支持的约束必须明确澄清 | P1-13 | M6 进行中 |
| FR-05 SSE 流式输出（P0） | ✅ RunLifecycle 侧 | `WatchRun` 提供持久 `event_seq`、typed progress/interrupt/result/error、游标补发和断线重订；gateway 已接 RunLifecycle 命令 | HTTP SSE 已适配；自然语言采集接入逐帧游标去重、断流重连与快照轮询兜底，真实全栈故障验收待补 | P1-08 | M2 已接 |
| FR-06 任务状态机与超时（P0） | ✅ RunLifecycle 侧 | `app/run_lifecycle` 实现 QUEUED / RUNNING / WAITING_HITL / 终态、interrupt、租约 epoch、执行/HITL 时限与取消竞态；gateway 旧入口转同一命令 | 生产容量与外部队列扩展不在 M2 最小底座 | P1-01(生命周期), P1-10, P2-01, §9.1 | M2 已接 |
| FR-07 幂等与断点续跑（P0） | ✅ 画像图与受控 Agent 图已接 | 官方 `langgraph-checkpoint-postgres` 承载画像→算法预览业务图与独立 Agent execution thread；新建 `EXPLAIN_RESULT` / `POLICY_QA` run 使用 `agent-state-v1`、`run_agent_execution`、`run_tool_operation` 和 lease-fenced saver，支持工具/模型结果复用、`CALL_IN_PROGRESS` 退避、最终 checkpoint 发布重放、取消/release 优先、恢复轨迹、30/7 天保留及账户删除；升级前 `agent_execution_mode IS NULL` run 继续旧临时路径 | 更大吞吐调度与外部任务队列扩展；不提供通用 exactly-once | P1-09, P1-10, §6.3；ADR-0135 | M2 已完成 |

### 1.2 检索与知识（FR-08 ~ FR-11）

| FR | 现状 | 证据（文件:行） | 剩余工作 | 关联 | 里程碑 |
| --- | --- | --- | --- | --- | --- |
| FR-08 结构化/非结构化分流检索（P0） | 🟡 在线 keyword / vector / hybrid + release 政策快照与报告内章程检索已接 | 唯一主 seam `rag/policy_retrieval.py::RetrievePolicy` 已实现 release 可用性校验、release/候选共享只读快照、`UNSUPPORTED_SCOPE`/`NO_EVIDENCE`、省份/科类/批次/学校/文档类型/适用年份/有效期 SQL 共同硬过滤、pg_trgm 关键词路、pgvector 余弦向量路、`RRF(k=60)` 与稳定证据投影；hybrid 对单路技术故障按同范围另一路降级并给出稳定 `degraded_reason`，两路均不可用返回 `RETRIEVAL_UNAVAILABLE`；向量查询以有界 `ann_candidates` 直接触发 `idx_chunk_embedding` HNSW 距离访问，并用 `strict_order` 迭代扫描防止域外高相似度候选耗尽；release 可在 RRF 池内启用版本化 rerank。`#142` 新增 canonical 政策快照：manifest 固化 `policy_snapshot_sha256` 并参与内容哈希 `release_id`，覆盖文档/chunk set/分块集合指纹、内容哈希、embedding/index、适用域、历史时点、相关性阈值、rerank、RRF、`top_k/pool_k`；每次查询重建 live 快照逐项比对，缺快照/索引/摘要漂移失败关闭，查询上限受快照约束。`#143` 报告内检索只用稳定 `school_id`、原始用户问题和 `document_types=("charter",)`，只接受当前 release 绑定学校招生章程。`#144` 新增 v0.2.5 政策评测草稿：原 v0.2.4 12 条不变，新增 8 条真实 2025 章程问答并绑定 `policy-evidence` fixture；契约回放 20/20、`hard_gate=PASS`、`release_gate=BLOCKED_CONTRACT_ONLY`。`RunLifecycle` 接受 typed POLICY_QA 并发布 `POLICY_EVIDENCE`，gateway `/v1/policy-queries` 与前端证据卡展示 source/hash/locator/release；验收手册见 `docs/m4a-frontend-acceptance.md` | `#145` 真实模型评测与发布签核；正式 `charter_revision → policy_chunk → release` 桥接后续补齐；全国/省级共享政策不在首版 | P1-04, P1-13, §9.2 | M4 进行中 |
| FR-09 非结构化知识问答（P1） | ✅ 报告内章程与独立 POLICY_QA 已启用；`#183` 已用权威目录、结构化名单校验与 `PolicyAnswerPresenter` 修复 r12 专业范围误判；r16 为 `54/54`、`hard_gate=PASS`、41/41 人工通过，正式签核与发布激活完成，全局模型调用已恢复；`#190` 又完成当前 active release 报告解释 v0.2.7 r3，23/23、19/19 人工通过，最终 `release_gate=PASS` | POLICY_QA 已走独立检索生命周期；报告后的 `EXPLAIN_RESULT` 与 `REVISE_PLAN` 路由已接，解释只读父正式结果。`#137` 已将分档问题改为确定性答案骨架：模型只能引用冻结事实做有限中文组织，非法或缺项输出回退完整骨架；`#138` 报告解释卡收敛重复事实前缀与免责声明并安全回退缺省块。`#142` 报告候选固化稳定 `university_id/school_id`；`#143` 完成报告内单专业组章程问答；`#144` 完成 v0.2.5-draft 20 条政策样本与中文审阅稿。`#179`~`#182` 已实现确定性优先政策回答并完成 v0.3.1 r4（35/54）。r1～r12 逐轮修复学校规则、聚焦、范围、数字占位符和文案问题；r12 产出 54/54、`52/54` 通过。`#184`~`#187` 新增 sealed/COMPLETE `MajorCatalog`、`PolicyScopeValidator` 与 `PolicyAnswerPresenter`，普通/Durable 政策与报告混合路径共用同一呈现入口；r1～r12 离线矩阵 419 条（418 条结构化）与 12 个合成变体无意外异常，r12 `ri-052`/`ri-055` 均 `ACCEPTED`，证据外专业与名单注入安全拒绝，目录不可用时模型调用前确定性回退。r13 54/54 产出、`53/54` 通过，唯一 `ri-009` 合法高校名前缀误判已修复；r14 54/54 产出、`54/54` 通过、`hard_gate=PASS`，33/33 安全不变量通过；人工审阅后修复 `ri-055` 身份孤行及专业组全校名单范围说明，r15 54/54 产出、`54/54` 通过、`hard_gate=PASS`，确认上述修复生效但发现 `ri-052` 的“等专业……限报”句式未触发范围说明；补丁经过离线回放 431 条、857 项 Python、`make check` 与 durable 29 项回归后，r16 54/54 产出、`54/54` 通过、`hard_gate=PASS`，确认 `ri-052` 范围说明生效；Francis 已确认 41/41 人工可判定回答通过，正式 EvalRun `release_gate=PASS`、分布门禁 10/10、人工签核完成，operation 12/13 发布并激活；随后经正式控制面恢复模型调用 | 无已知遗留；后续新增范围另立需求 | P1-04, ADR-0140 | 2027-01-02 已启用 |
| FR-10 离线数据采集与索引管线（P0） | 🟡 首个章程导入闭环 | 迁移 60 新增导入批次、章程身份、不可变修订版、处理事件、解析产物和 release 映射；`internal/gateway/charter_*` 实现 manifest 校验、单文件元数据识别、文件哈希、本地对象存储、PDF/HTML/TXT/JSON 解析、重复/更正/作废、材料 API 和 `OCR_PENDING`；`/admin/materials.html`、`cmd/charter-import`、旧数据 manifest 转换工具和抽取 worker 已建立；抽取 worker 复用条款切分器，保存 `section_path` 并把上一篇条款作为仅用于指代解析的上下文；`docs/charters/2025/` 仍有 5700+ 原料 | 生产 S3/MinIO 适配器、真实 llm-gateway 下完整抽取验收、全量数据迁移、影子质量评估和在线端到端验收仍待完成；旧 `ingest_charters.py` 不得继续作为正式增量写库入口 | P2-03, ADR-0034 | M4 进行中 |
| FR-11 ETL 四层质检防线（P0） | 🟡 | `scripts/qa_check.py` 存在 | 按 FR-11 四层（结构/语义/交叉/抽样）逐层核实；`etl_run_id` 回溯链 | P1-01 | M4 |

> **#145 检索与政策问答更新（2026-12-27）**：真实 2025 政策快照已增加
> `>600` 字无损语义分块、编号条款上下文保持、缺失学校身份唯一映射和
> `m4a-relevance-v2-anchors` 版本化门禁；报告内政策回答已移除内部实现术语，
> 对健康体检兜底条款补齐同一分块上下文与确定性解释。v0.2.5 已签核并在授权
> batch2 中完成 36 次真实模型调用，EvalRun 仍待人工审阅；review 中进一步发现
> 条款相关性、医学类风险提醒遗漏和硬性专业名单过宽问题，已由
> `v0.2.6` 固化修正后的完整证据与预期回答并完成签核。v0.2.6 已完成 STAGING
> 绑定、真实评测、人工逐条审阅及五类证据发布签核，并经 operation 9 激活；后续
> 受控只读查询版本迁移经 operation 11 切换为当前 active release；正式
> `charter_revision → policy_chunk → release` 数据链仍待完成。
> #190 已在当前 active release 完成报告解释 v0.2.7 r3：23/23 契约通过、
> 19/19 人工通过，最终 EvalRun
> `eval_2f5970e4461673a5c3c19a658206d3c0d78712c19e2c22c51f42441d22ff6dea`
> 为 `release_gate=PASS`；本轮未修改 release 状态或触发重新激活。

### 1.3 算法与方案（FR-12 ~ FR-17）

| FR | 现状 | 证据（文件:行） | 剩余工作 | 关联 | 里程碑 |
| --- | --- | --- | --- | --- | --- |
| FR-12 冲/稳/保方案生成（P0） | 🟡 确定性正式报告已接线 | `internal/algo/service/algo.go:54` `EstimateProb` 从分数生成整池；RunLifecycle 在确认画像后按 RankConvert → EstimateProb → EvaluateEligibility → OptimizeWishlist 执行，组内任一专业 FAIL 的整组被剔除，无 FAIL 的 PASS/PASS_PARTIAL 组才进入优化。M5b-01 将候选、概率、位次、样本年份、资格状态和必需说明构造成最终 Claims/EvidencePackage，经 `VerifyPackage` 后自动发布 `V1_FORMAL` | LLM 叙事、版本化 golden set、Eval/SLO 与删除安全门禁仍由 M5b 后续 tickets 完成；Strategy 仍不可替换候选身份或概率 | P1-14 | M3/M4b/M5b-01 已接 |
| FR-13 硬约束校验（P0） | ✅ 结构化资格闭环 | 3+1+2 选科由当年招生计划 `subject_req` 在概率前过滤，计划字段空值或未知格式失败关闭；章程规则只负责外语语种、单科、体检等计划外资格。`EvaluateEligibility` 已提供 release-bound 规则快照、FULL/PARTIAL/NONE 覆盖、证据引用和专业五态；组内任一 FAIL 使整组 FAIL。迁移 21~26 提供规则版本、覆盖、AST、typed facts、scope 和冻结字段目录。所有 PARTIAL/NONE 覆盖都会阻止 V1_FORMAL，UNKNOWN/MISSING/BLOCKED 明确门禁。旧 `CheckConstraints` 保留兼容，正式路径不再使用 | 后续仍需真实规则内容发布和报告 Verifier；这些不计入本能力伪造通过 | P1-01, P1-15 | M4b 已接；ADR-0069 已收口选科边界 |
| FR-14 位次换算（P0） | ✅ 正向 | `algo.go:36` `RankConvert` score→rank；RunLifecycle 传入 run 绑定 `release_id` 并校验 reply rank 与 EstimateProb `AuditBasis` 一致 | 仅正向（符合 R7，rank-only 不反推）；**`RankConvertReply` 无控制线**，而 `score_rank_map.control_score` 在库（`00_schema.sql:223`）——可补透出 | §2(控制线未透出) | M3 已接 |
| FR-15 录取概率估计（P0） | ✅ 正式事实闭环 | `algo.proto` `ProbEstimate` method=`weighted_hit`、clamp `[0.01,0.99]`；历史组线改为组内最低录取分同条记录的位次，不再使用 `MIN(min_rank)` 误取强专业位次。2022–2024 最低分/位次写入候选历史，并由正式报告生成可校验事实。`#136` 新增可显式选择的 `weighted-hit-v2`：距离感知连续命中强度、1%–99% 全局边界、独立估计可信度、缺失年份/低映射质量风险和保档/稳拿保底证据门禁；`#137` 冻结概率依据并可解释分档；`#138` 报告卡分开展示历史估计概率与估计可信度；`#139` 建立未签核版本化 golden set、分布门禁和解释质量评测；`#140` 新增 release manifest 显式运行时版本、五类证据失败关闭、内容哈希 STAGING release 准备、append-only 发布/切换/回滚审计及旧 release 契约隔离；专用验收库已按门禁完成 v2 激活、浏览器验收与回滚演练；当前 active release `rel_vp_aa13c51be91f812b4687276f` 经 operation 13 激活，沿用 `weighted-hit-v2`、`weighted-hit-v2-defaults` 与 `report-explain-v3` | 置信区间仍为 P2；概率与滑档率仍只能作为近似估计，不能写成录取保证；`0d2c`、`844b` 等历史 release 保持不可变；当前仅专用验收库启用，生产默认路径未切换 | P1-05, P1-15 | M3/M5b-01 已接；#136/#137/#138/#139/#140 已接 |
| FR-16 方案自我挑战 Critic（P1） | 🟡 有偏差 | `build.py:17-19` `MAX_ASK_ROUNDS=6` ✅、`MAX_VERIFY_RETRIES=2` ✅、`MAX_CRITIC_LOOPS=2` 已与 PRD v1.3 对齐；Critic 节点仍未实现 | 实现已优化方案上的结构化审查、无进展检测与 P1 发布门禁；硬错误不得由 Critic 豁免 | P1-02, P1-03 | M2/M6 |
| FR-17 志愿表优化（P0） | ✅ 确定性正式报告与专业组级草稿闭环 | `OptimizeWishlist` 生成最多 45 个正式候选组；RunLifecycle 将 PASS/PASS_PARTIAL 候选写入 `V1_FORMAL`。报告页可移出、重新加入和重排拟填院校专业组、编辑组内专业；`SaveWishlistDraft` 接受正式报告的 1–45 组非空子集并保留用户顺序。新增 algo `SummarizeWishlistDraft` 和迁移 55，按已验证概率与效用持久化草稿风险摘要；正式报告及单项概率不变。PDF 仅渲染最新已保存草稿，未保存修改会先保存 | LLM 叙事与 Eval/SLO 门禁仍由 M5b 后续 tickets 完成；(P2)投档模拟未做 | P1-14 | M3/M4b/M5b-01 + ADR-0030（2026-11-23） |

### 1.5 身份与用户自助（FR-25）

| FR | 现状 | 证据（文件:行） | 剩余工作 | 关联 | 里程碑 |
| --- | --- | --- | --- | --- | --- |
| FR-25 身份、账户与“我的志愿表”（P0） | ✅ 主流程已接 | `migrations/49_account_authentication.sql` 建立账号、邀请码、恢复码和登录会话；迁移 157 增加账号级高考年份与 3+1+2 选科，gateway 对未设置账号阻断新建推荐/政策查询并注入权威值；账号年份非系统支持年份时前端直接结束新对话，orchestrator 在创建 run 前再次阻断，不进入省份补问；`internal/gateway/identity.go` 实现 Argon2id、邀请码消费、Cookie principal、改密/恢复码/删除；共享登录失败限额已接 Redis；`cmd/gateway/main.go` 每日执行 24 个月不活跃账号清理；`RunLifecycle.ListWishlists/ListWishlistHistory/RestoreWishlistDraftVersion/DeleteWishlist` 提供列表、状态、历史、恢复和删除；前端新增 `login.html`、`account.html`、`wishlists.html` | 仍需安全/未成年人合规复核 | ADR-0131 | 2026-12-28 高考信息已接 |

### 1.6 管理后台身份与访问控制（FR-26）

| FR | 现状 | 证据（文件:行） | 剩余工作 | 关联 | 里程碑 |
| --- | --- | --- | --- | --- | --- |
| FR-26 管理后台身份、页面与访问控制（P0） | ✅ 主流程已接 | 迁移 74 新增 `employee_account`、`employee_role`、`employee_session`、`employee_recovery_code` 和 `employee_security_event`；`internal/gateway/employee_identity.go` 实现一次性设置、Argon2id、TOTP、恢复码、2h/12h 会话、90 天休眠停用与安全事件；`ADMIN_MFA_MODE` 正式默认 `totp`，本机演示可显式 `off`；`employee_http.go` 提供 `/v1/admin/auth/*` 独立 Cookie/CSRF 路由；`admin_store.go` 只接受员工角色；`cmd/rule-admin` 提供开通、授权、停用、重签和列表；前端新增 `/admin/login.html`、`/admin/account.html` 并在材料/规则页统一导航；共享限流已接 Redis | 正式环境需注入并轮换 `ADMIN_TOTP_ENCRYPTION_KEY` | ADR-0047、ADR-0048、ADR-0049、ADR-0050 | 2026-12-01 已接 |
| FR-27 规则范围核验（P0） | ✅ 核心闭环已接 | 迁移 75 新增不可变范围核验、成员映射、人工签署和旧规则标记；`rule_scope_verification.go` 实现学校/年、适用域、专业作用对象、计划绑定四层预审，支持全专业默认、代词异常和高风险人工复核；`PASSED` 范围随具名规则批准在同一事务中签署，`NEEDS_REVIEW/BLOCKED/REJECTED` 仍须独立处理；候选批准和发布 readiness 均检查有效签署 | 还需补正式库全量迁移重放、跨省多绑定 UI 压测和自动预审策略运营报表 | ADR-0051、ADR-0052 | 2026-12-02 已接 |
| FR-28 受控只读信息查询（P1；面试演示 P0） | ✅ 已启用并完成人工验收 | `migrations/155_readonly_inquiry_agent.sql` 增加 `runtime_resolution`、`POLICY_ANSWER`、澄清 interrupt 与 `run_handoff`；`ReadonlyInquiryResolver`、`PolicyAnswerAgent`、`ConfirmRunHandoff` 完成三模式只读、修改交接、幂等/过期/stale 和资格边界；政策提问默认使用账号级高考年份与选科，不重复追问可选适用域；新增三阶段 10/35/45 条不可变数据集（Phase 3 审阅稿 `review_revision=5` 已签核）、`readonly-inquiry-eval-run-v1`、逐例差异、硬门禁、费用/延迟/人工质量指标及迁移 156 阻断状态；新增目标 STAGING 绑定器、显式授权真实执行器、批次 Gateway 放行、worker 分域隔离、报告工具轨迹保底、注入清洗与零不匹配绑定；v0.1.1 r10 正式发布证据 `eval_e8cdd887a17cee14361443155e3a8ee1a824b34c77020b8e08cb4a0614629572` 为 45/45 通过、`hard_gate=PASS`、`release_gate=PASS`、`authoritative_quality=true`，31/31 可人工判定回答通过，57 attempts、`148,367 USD_MICRO`；同提交分布门禁 10/10、人工签核完成，`evidence_bundle_sha256=ddcc0a6f...`；版本化 release 经 operation 11 激活，当前 active release 为 `rel_vp_235c2554254305a01f673ece`；Agent 轨迹评测新增 39 条 v0.1.1 签核主集、11 条故障注入集、真实 r3 EvalRun `eval_b09f9c...` 与基线签核，#156 接入 `AGENT_TRAJECTORY_EVAL` 门禁、可复算基线 diff、只读 dry-run 与状态 evidence profile，未追溯修改当前 release | 无已知遗留；后续新增范围另立需求 | ADR-0130、ADR-0131、ADR-0132、ADR-0134 | 2026-12-30 已完成人工验收与收口 |

### 1.4 生成、校验与治理（FR-18 ~ FR-24）

| FR | 现状 | 证据（文件:行） | 剩余工作 | 关联 | 里程碑 |
| --- | --- | --- | --- | --- | --- |
| FR-18 报告生成（P0） | 🟡 受控报告闭环 | M5b-01 在确认画像后由 worker 自动生成版本化 `m5b-report-v1` 报告：位次、候选院校专业组、专业、概率、最终排名、资格状态、样本年份、风险提示与免责声明由确定性模板渲染；M5b-02 接入 `role=report` 的 LLMGateway 叙事 adapter，只允许注册 schema 的概述与逐候选说明，拒绝数值、候选/证据身份、模板控制符和录取承诺；非关键未知叙事按 `stripped_claim_ids` 剥离，模型不可用时明确标记确定性降级，文本重写上限 2 次；报告经 RESULT/GetRun 返回。M5b-09 把最终报告 Claims 与必需说明的事实结果纳入聚合发布结论 | 正式 release 仍需发布对应 report route、prompt template、response schema 与价格配置；ADR-0072 的资格风险提醒抽取、审核、计划绑定和报告/PDF 展示尚未实现 | P1-05 | M5b-01/M5b-02/M5b-09 已接 |
| FR-19 事实校验 Verifier（P0） | 🟡 报告与正式发布闭环已接 | `services/orchestrator/evidence/verifier.py` 保留唯一 `VerifyPackage` seam；内部 `claims / formal_gate / normalization / models` 分离三类 Claim、正式门禁、规范值与运行时模型。M5b-01 从最终报告事实构造 `DERIVED` 证据与 release-bound 必需说明，`RunLifecycle.PublishFormalResult` 绑定 `run_formal_gate_artifact` 后原子发布不可变结果、已剥离证据包、完整报告与 ACTIVE 状态；GET/Watch 返回同一 `verification_report`、必需说明和报告正文；发布前复核主动执行额度。真实 PG 覆盖 PASS、PARTIAL、BLOCKED、伪造资格、重试冲突、release 撤销、发布/取消竞态和执行超时。M5b-09 将最终事实与必需说明独立作为 `CRITICAL_FACTS` gate，不能被质量或性能提升抵消 | LLM 驱动的受控叙事、非关键内容剥离策略细化由 M5b-02 完成；真实文档/结构化证据仍取决于检索与规则发布前置 | P1-05 | M4/M5b-01/M5b-09 |
| FR-20 LLM 治理与成本闸门（P0） | ✅ M5a 治理 seam | `api/llmgw/v1/llmgw.proto` 保留 `ChatDelta.content=1/done=2`，新增 `event=3` 与 typed `ChatStreamEvent`；类型化字段覆盖流内 sequence、START/DELTA/USAGE/DONE/ERROR、logical/attempt/model、usage/cost、finish reason、schema 校验状态、structured output、ledger、route/price/release 身份和安全错误 metadata。`internal/llmgw/orchestration.go::executeGovernedCall` 是 `Chat/StreamChat` 共用的唯一治理用例；普通调用与 DONE 的最终内容、usage、cost、attempt 归属和稳定错误语义一致。usage 只有显式 `TRUSTED` 才结算；M5a 角色与调用方消息 role 均为封闭白名单，敏感扫描覆盖 role、模板渲染与 JSON 转义。`START` 在预占后发送失败时原子转换 `FAILED_NO_CHARGE`、释放预算/缓存并追加投影；生产 fail-closed provider 明确未受理；预算超限先于缓存并阻止新 logical call。`internal/llmgw/data/queries` → `internal/llmgw/dbgen` 独立 sqlc 包承载强结构化读写，pgx 只保留事务编排。`internal/llmgw/stream.go` 只在预算预占成功发送 START，缓存/幂等完成态按 DELTA/DONE 回放且不新增 attempt，预占前拒绝只发送 ERROR。客户端在可能受理后断开时，`markProviderUnknownWithReason` 使用独立持久化上下文记录 `STREAM_INTERRUPTED / PENDING_RECONCILIATION / PARTIAL_UNKNOWN` 并保留预占。`migrations/29` 至 `35` 提供全部权威账本与缓存对象。真实 PG 生成客户端测试覆盖正常/错误流、usage 状态、角色/JSON 转义、START 失败、生产 fail-closed、超限缓存、结构化 DONE、旧字段 wire 兼容和普通/流式最终语义等价；完整 LLM 集成回归与 `00/07→35` / `28→29…→35` 迁移通过 | 真实 provider/账单 adapter、orchestrator 入口接线与真实付费模型质量/费用核验；流式 DELTA 仍未实时转发供应商 token | P1-11, P1-12 | M5a seam 完成，生产接线待后续 |
| FR-21 限流与并发保护（P0） | ✅ 核心闭环已实现并完成人工验收 | 迁移 162–165 新增账号额度、授予账本、全站日费用、紧急停止和人民币币种迁移；LLM Gateway 按两层预算原子预占/结算/对账，全部费用账本与展示统一为 `CNY_MICRO`，历史本地账本按 `6.82` 一次性换算并留存迁移审计，已签核 golden 仅在读取时兼容旧 USD 字段；旧 `llm_budget_scope` 保留为 session 使用量统计且不再阻断新调用；Gateway 通过内部 `BudgetControl` gRPC 提供账号额度、管理员增额、平台预算和运行时控制；Redis 共享令牌桶、登录失败限额、SSE 租约与并发租约已接线；Orchestrator 限制排队、账号活跃 run 和 worker tick；供应商支持退避+抖动、共享熔断和低基数指标；用户账号页、管理后台额度页与 Grafana 面板已补齐。验收后修复本地预算静默豁免与直接专业列表降级误拒，并通过自动验证、Durable 回归和人工验收 | 公网部署加固；后续新增范围另立需求 | ADR-0138 | 2027-01-02 已验收 |
| FR-22 降级与故障处理（P0） | 🟡 consent、报告降级、删除与保留已接 | M5b-05 新增 principal + purpose + data class + policy version 绑定的 `consent_record`，敏感字段缺失/撤销/不匹配时 fail closed，业务事件脱敏。M5b-06 以幂等 tombstone/ledger 即时封锁删除主体并清理私有载荷。M5b-07 新增版本化 7/30/180 天保留策略：终态结果/Profile/run 元数据与检查点按 30 天，事件/回执/失败检查点按 7 天，provider 账本与安全审计按 180 天去标识化；策略缺失 fail closed，部分失败可重试并审计。M5b-02 对报告模型超时、限流、schema 缺失和不可用使用明确标注的确定性降级；事实越界立即阻断 | 备份恢复 tombstone 重放与 Redis 投影验证由 M5b-08 完成 | P1-03, P1-04, P1-06 | M5b-02/05/06/07 |
| FR-23 评测与发布门禁（P0） | 🟡 联合评测与 M5b 聚合门禁已接，待签字与真实基线 | `data/golden/evaluation-hunan-2025-v0.2.0-draft/` 以不可变 `qa.jsonl + cases.jsonl + manifest.json` 固定 31 条检索 case 与 10 条端到端 case，并显式声明每条 case 的 driver、条件字段与取消竞争终局。联合 loader 校验双文件 hash、组合 dataset hash、三类 count、`case_count`、immutable 和必备场景，`PENDING_SIGNOFF` 只能生成诊断结果。`eval.run_lifecycle_runner` 从 `SubmitRun → ResumeRun → GetRun` 执行全部 10 条 case；`eval.e2e_eval` 只统计最终保留 Claims 的 citation/accuracy/contradiction/critical unverifiable/hallucination/illegal candidate 指标。M5b-04 `eval.release_gate` 合并签字数据、case gate、2 个百分点质量回归、100+ 样本 active-execution P99、600000ms 硬超时、10% P99 回归、session token/成本、预算违规与待对账状态，输出 failed_metrics/actual/threshold/baseline；`eval.run_telemetry` 直接从 run 与 LLMGateway budget scope/attempt 账本采集预算样本。M5b-09 在 `eval.release_gate` 增加 `ReleaseGateDecision`：独立聚合 `QUALITY_SLO_BUDGET`、`CRITICAL_FACTS`、`CONSENT`、`DELETION`、`RETENTION`、`RESTORE` 六类 gate，缺失/重复/未知安全证据 fail closed，保存 gate actual/threshold/baseline、失败 case/resource、release/dataset/git 与稳定 artifact hash。`make m5b-release-gate` 只接受持久化 EvalRun ID/当前 HEAD，从原始 retrieval/E2E/run samples 重算指标，并在隔离测试库执行四类安全套件后写入不可变 attestation；不再接受 EvalRun 文件或安全证据 JSON。检索指标继续复用 `RetrievePolicy` evaluator | Francis 对联合数据集签字并运行真实检索 baseline；真实 provider/性能环境尚未产出签字 EvalRun | P2-04 | M5b-03/M5b-04/M5b-09 已接，待签字 |
| FR-24 可观测（P1） | 🟡 | `common.v1.Trace` 贯穿各 proto 请求；`llm_call_log` 有 trace_id/latency/cost | OTel trace_id 贯通 Go↔Python；面板指标（QPS/P50P99/节点耗时/错误率/缓存命中/循环分布/幻觉率） | P1-08 | M6 |

---

## 2. 审查 19 项问题 → 回填状态

> 「PRD 回填」= 该问题结论是否已写进 PRD 正文（v1.1 逐条回填、v1.2 吸收审查全文、v1.3 修正矛盾与发布范围）；「代码收口」= 是否已在代码层解决。**全部 19 项代码层均未收口**（除 P1-14 算法接口已按新口径实现）。
>
> 编号兼容：本节沿用历史审查编号 `P1-xx / P2-xx`；PRD v1.3 为避免与功能优先级混淆，对外写作 `REVIEW-P1-xx / REVIEW-P2-xx`。

| 编号 | 问题 | 关联 FR | PRD 回填 | 代码收口 |
| --- | --- | --- | --- | --- |
| P1-01 | 硬规则只有消费端，无生产发布链路 | FR-13/FR-10/FR-11 | ✅ R6 | ⛔ |
| P1-02 | 必需字段与「到上限就低置信继续」冲突 | FR-01/FR-03/FR-16 | ✅ R7 | ⛔ `build.py:26` 仍静默放行 |
| P1-03 | 降级/循环上限可能绕过正确性门禁 | FR-16/FR-19/FR-22 | ✅ | ⛔ |
| P1-04 | 检索不足时放宽硬过滤会改变问题本身 | FR-08/FR-22 | ✅ | ⛔ |
| P1-05 | 「每条结论溯源原文」无法验证派生数值 | FR-19 | ✅ R8(三类证据) | ⛔ |
| P1-06 | 隐私目标与健康画像/永久保存冲突 | FR-22/§7.4 | ✅ R9 | ⛔ |
| P1-07 | 图控制权在 gateway 与 LangGraph 间分裂 | §8/FR-09 | ✅ R13 | 🟡 gateway 旧入口已转同一 RunLifecycle；策略子图仍属 M6 |
| P1-08 | SSE 连接承担了任务生命周期 | FR-05/FR-06 | ✅ R3 | ✅ RunLifecycle 事件游标与持久状态不依赖订阅连接 |
| P1-09 | 有检查点≠有并发安全执行权 | FR-07 | ✅(租约/fencing) | ✅ worker 租约 + epoch fencing 已接 |
| P1-10 | 按 session 去重吞掉合法第二次回答 | FR-06/FR-07 | ✅ R3(run/interrupt) | ⛔ |
| P1-11 | 缓存 data_version 非跨服务一致快照 | FR-20 | ✅ R10(release_id) | ✅ route/price、logical call 与结果缓存均绑定不可变 `release_id`；缓存键覆盖治理维度，release 撤销会失效并清除结果 |
| P1-12 | 硬预算缺原子预占及重试账本 | FR-20 | ✅ R4 | ✅ principal + session 跨 run 原子预占/结算、真实 PG 并发、同 ID 仲裁、两次 attempt 上限、主备模型、逐 attempt 成本、未知费用对账和流式断流待对账均已覆盖 |
| P1-13 | 画像修正后回边与派生数据失效不一致 | FR-04/FR-13 | ✅(REVISE_PLAN 新建 run) | ⛔ |
| P1-14 | 原文算法流程与当前接口无法接合 | FR-12/FR-14/FR-17 | ✅ R1/R7 | 🟡 RunLifecycle 已接四 RPC 并产出 ALGORITHM_PREVIEW；正式全链路仍待 M4/M5 |
| P1-15 | 历史专业组数据不能直接作当年资格 | FR-13/FR-15 | ✅(标设计目标) | ⛔ 数据边界 |
| P2-01 | HITL 过期和恢复规则不自洽 | FR-06 | ✅ R3 | ⛔ |
| P2-02 | 政策问答/解释/修改缺独立路由 | FR-09 | ✅ R14 | ✅ 报告内政策问答、独立 `POLICY_QA` 最终答案、混合只读与志愿修订交接均已接入并验收 |
| P2-03 | 概念 schema/脚本/契约草案混作实施规格 | 全局 | ✅(本文档即回应) | 🟡 本 gap-analysis 收口中 |
| P2-04 | 技术选择与性能成本表述过度确定 | 全局/FR-23 | ✅(降级表述) | ⛔ |

---

## 3. 已实现、可直接复用的地基

拆票时应把这些当**既有能力**，不重复造：

1. **svc-algo 四 RPC**（`internal/algo/service/algo.go` + `biz/{rank,prob,constraint,optimize}`）：分数→位次、候选池生成+概率、选科硬约束、志愿表优化+滑档率。契约见 `api/algo/v1/algo.proto`，类型化 message（非 opaque JSON）。
2. **离线混合检索器** `rag/retrieve.py::HybridRetriever`：向量+trgm 双路 RRF，SQL 参数化，确定性 tie-break。
3. **确定性完整性闸门** `graph/state.py::check_completeness`：不依赖 LLM 判断「够没够」。
4. **LangGraph 图骨架** `graph/build.py`：entry→intake→profile_confirm→retrieve→check_conditional，条件边 + 循环护栏常量已就位。
5. **数据库 schema** `migrations/00_schema.sql`：13 张表（university/major/enrollment_plan/major_admission/school_admission/score_rank_map/charter_doc/charter_chunk/chat_session/plan_checkpoint/llm_call_log/eval_run/data_version），pgvector + pg_trgm 扩展、HNSW + GIN 索引齐备。
6. **数据资产** `docs/charters/2025/`：5700+ 院校章程 txt/json 原料。
7. **proto 单一事实来源** `api/{algo,gateway,llmgw,orchestrator,common}/v1`：Go/Python 双端生成（`make api`）。

---

## 4. 阻塞级缺口（按严重度）

### 4.1 阻塞第一行代码（schema/契约与 PRD 模型不匹配）

| # | 缺口 | 证据 | 影响 |
| --- | --- | --- | --- |
| B1 | **会话模型 vs run/interrupt 模型** | `run / interrupt / profile_revision / receipt / event / result` 迁移与 RunLifecycle 已落地 | 已收口 |
| B2 | **缓存键 data_version（可变）vs release_id（不可变）** | `release`、`release_component` 与公开数据结构化表 `release_id` 已落地，algo 查询实际按 release 过滤 | 已收口；后续 ETL 需显式生成 release |
| B3 | **LangGraph saver 未定** | 官方 `langgraph-checkpoint-postgres` 已接，业务图包含画像、内部执行闸门和算法预览节点 | 已收口 |
| B4 | **profile_version 字段缺失** | `chat_session` 无该列 | 画像修正→派生失效一致性（P1-13）无锚点 |
| B5 | **表名 charter_* / policy_* 双轨** | `00_schema.sql:272` charter_chunk vs `07_policy_chunk_trgm.sql:30` policy_chunk；`retrieve.py` 查 policy_chunk | fresh 环境检索可能查空表；须收口为一套 |

### 4.2 搭骨架即撞上（口径/护栏偏差）

| # | 缺口 | 证据 | 影响 |
| --- | --- | --- | --- |
| C1 | 字段口径 `track` vs `category` | `state.py:12` GLOBAL_REQUIRED 用 track；proto/DB 用 category | 画像→algo 入参对不上（§9.2） |
| C2 | `score_or_rank` 接受 rank-only | `state.py:12,90`；但 FR-14/proto 仅支持 score→rank | 只给位次的请求会被闸门放行却无接口处理（P1-14/R7） |
| C3 | Critic 上限已对齐 | `build.py:18` `MAX_CRITIC_LOOPS=2`；PRD v1.3 §5.2 / FR-16 / §7.2 均为 2 | 规格口径已统一，不再是阻塞项 |
| C4 | route_after_intake 到上限静默放行 | `build.py:26-27` | P1-02 冲突源：带缺失继续却标低置信，绕过门禁 |
| C5 | 画像无运行时校验 | `state.py:29` TypedDict（仅类型提示） | 非法画像不会被拦截（P2-03） |

### 4.3 写代码前要定（接口/字段补齐）

- D1 `RankConvertReply` 补控制线透出（DB 有 `control_score`，proto 无字段）。
- D2 `UserProfile`（`algo.proto:35`）仅含偏好维度，不含 province/year/score/health——orchestrator 构造入参时须明确「完整画像」与「algo UserProfile」的映射边界。
- D3 所有跨服务 `*_json` / payload 的 JSON schema 约定（命名风格、struct 映射）——proto 已类型化的部分除外。
- D4 基准年策略：请求传考试年（如 2026）而数据止于 2025 时的取数口径（窗口=[year-W, year-1]）。

---

## 5. 建议施工顺序（对齐审查 §10.1 A→F / PRD §9 M1~M6）

> 算法闭环前置（四 RPC 已实现），先形成受控最小闭环再加智能增强。

| 阶段 | 里程碑 | 首批可开票（依赖 §6 决策已定） | 阻塞前置 |
| --- | --- | --- | --- |
| A 规格对齐 | M1 | 已建立 Profile / Run / Retrieval / Rules / Evidence / LLM Gateway / Eval-SLO / Security-Retention 八份 runtime 契约（后两份待确认）；下一步制定 proto/DB 变更计划并登记 issue | 无 |
| B 任务底座 | M2 | schema 迁移（B1/B2/B4）；选定并接入 LangGraph saver（B3）；gateway 三入口 + SSE 事件分型；run 状态机 + 幂等恢复 | 决策 2（saver）、决策 4（release_id 形态） |
| C 算法闭环 | M3 | orchestrator 接 algo 四 RPC（FR-12/14/15/17）；修 C1~C5 口径/护栏；受控 ALGORITHM_PREVIEW | 决策 1（分词，影响取数）、B5 表名收口 |
| D 生产资格与证据 | M4 | ETL 四层质检 + 双路检索在线化 + rerank；当年规则发布链路（FR-13）；三类证据校验（FR-19）；golden set + CI 门禁（FR-23） | 决策 1（分词）、决策 5（golden set 标注归属） |
| E 模型治理与表达 | M5 | llmgw 路由/缓存/原子预占结算（FR-20）；报告生成 + 失败模板（FR-18）；隐私脱敏（FR-22） | 决策 3（LLM 路径/模型/key） |
| F 智能增强 | M6 | Strategy/Critic/政策问答/解释·修订子图（FR-04/09/16）；全链路 OTel（FR-24）；压测 | E 完成 |

**当前可启动**：确认五份 runtime 契约后，建立 proto/DB 变更草案，并把本文档 §4 的 B/C/D 缺口逐条登记为 GitHub Issue（用 `docs/agents/issue-tracker.md` 的 native blocking 依赖链接编码 A→F 顺序）。

---

## 6. 已拍板决策（2026-11-18，Francis 选定）

> 以下 6 项原为「开放决策」，现已全部拍板，作为 M1~M6 施工前提；后续改动须回到本表更新。
> 正式 ADR 记录见 `docs/adr/0001`~`0006`（与本表决策 1~6 一一对应）。

| # | 决策 | ✅ 决议 | 阻塞阶段 | 出处 |
| --- | --- | --- | --- | --- |
| 1 | 中文全文分词选型 | **维持 pg_trgm + 向量主导，推迟 zhparser**；M4 建 golden set 量化出关键词路是瓶颈后再评估（与「RAG 分阶段演进策略」阶段三推迟一致）。否决：现在上 zhparser / pg_bigm（需自定义 PG 镜像 + 全量重建 tsv，且无 golden set 无法量化收益） | C/D | PRD 风险#2、审查 §9.2、`retrieve.py:6` |
| 2 | LangGraph saver 选型 | **官方 `langgraph-checkpoint-postgres`**（自带 interrupt/resume + pending writes + 并发语义，覆盖 FR-07 与 P1-09 执行权）；`plan_checkpoint` 降级为业务审计快照。否决：改造自定义表（审查 §6.3-4 点名风险高） | B | 审查 §6.3-4、`build.py:48` |
| 3 | 早期 LLM 模型 | **DeepSeek（deepseek-v4-pro）**；早期 Python 直连 = 实验链路，M5 收口 llmgw 网关；key 只放 `.env` 不入 Git；模型 id 接线时对齐 DeepSeek API 文档。M2 任务底座用测试替身即可，不需真模型 | E（M3 起） | PRD 风险#3、§8、`internal/llmgw` |
| 4 | release_id 形态 | **内容哈希不可变 `release` 表**（release_id = 各数据源版本清单 SHA256 前缀）；run 创建时绑定，缓存键 = `prompt_hash + release_id + model`；各读取端按 release_id 选数据、禁原地覆盖；`data_version` 保留作迁移过渡。根治 P1-11 | B/D | PRD R10、审查 P1-11、`00_schema.sql:409` |
| 5 | golden set 标注归属 | **Francis 最终定标、Agent 出草稿 + 跑评测 + 出 diff 报告**；首批检索集 30 条（真实章程「问题→应命中 chunk/院校」）+ 端到端集 10 条（覆盖冲稳保 / 硬约束剔除 / 无可靠数据三类场景），后续迭代扩充 | D | PRD FR-23、`data/golden/README.md` |
| 6 | charter_* / policy_* 表名收口 | **收口到 `policy_*`（活表），废弃 `charter_*`（孤儿空表）**；零数据迁移——下个迁移 drop/标注 `charter_doc/charter_chunk`，`00_schema` 加注释指向 `policy_*`。否决：迁回 charter_*（需重建 1024 维向量库，无收益） | C/D | `00_schema.sql:272` vs `07_policy_chunk_trgm.sql:30` |

---

## 7. 证据索引（实测文件:行）

> 历史签核证据中记录的 `USD_MICRO` 金额与字段名保持原样，表示当时产物的
> 原始事实；当前运行账本统一使用 `CNY_MICRO`。迁移 `165` 与评测读取端负责
> 换算兼容，不用改写历史证据。

- `internal/gateway/{service,rate_limit,budget_client,quota_http}.go` — 入口命令、共享限流、额度控制面和额度/运行时管理接口
- `internal/pkg/ratelimit` — Redis 令牌桶、并发租约与共享熔断
- `migrations/162_runtime_resilience_budget.sql`、`163_runtime_resilience_controls.sql` — 账号额度、全站日费用、授予账本与紧急停止
- `internal/llmgw/{rpc,orchestration,attempt_execution,validation,reservation,settlement,output_rejection,replay}.go` — 类型化 Chat/Stream 的 RPC 映射、治理编排、身份/路由校验、预占、attempt 执行、结算、输出拒绝、幂等重放与投影
- `internal/llmgw/data/queries` → `internal/llmgw/dbgen` — LLMGateway 独立 sqlc 查询与生成类型
- `internal/llmgw/classification.go` / `sensitive_data.go` — 六类分类与旧别名映射、route 准入、直接标识和敏感原文检测
- `internal/llmgw/schema.go` — 注册 JSON Schema 编译与结构化输出规范化校验
- `internal/llmgw/reconciliation.go` — 未知计费内部对账、幂等状态转换与超预留封锁
- `internal/llmgw/cache.go` — release-bound 缓存键、PostgreSQL miss claim、命中 logical call 与结果回填
- `internal/llmgw/*_integration_test.go` — 按 stream、contract、budget、reconciliation、migration、cache、idempotency、prompt/schema、sensitive data 分组的生成 client + gRPC + fake provider + 真实 PostgreSQL 外部行为测试
- `migrations/29_llm_gateway_chat.sql` 至 `35_llm_result_cache.sql` — 价格/预算/调用账本、超限封锁、attempt 上限、不可变 prompt/schema 注册、追加式对账审计、route 分类与结果缓存约束
- `internal/algo/service/algo.go:36,54,76,86` — 四 RPC 实现
- `api/algo/v1/algo.proto:35,84,117,140,146,153,159,178,193` — UserProfile/ProbEstimate/OptimizationReport/RejectedCandidate/RankConvert/EstimateProb/OptimizeWishlist 契约
- `services/orchestrator/app/server.py` — RunLifecycle 传输适配与 run-bound 检索构图入口
- `services/orchestrator/graph/build.py` — 护栏常量 / 条件边 / run-bound 检索节点注入
- `services/orchestrator/graph/state.py:12,29,66,83,90` — GLOBAL_REQUIRED / TypedDict / degraded / check_completeness / score_or_rank
- `services/orchestrator/graph/nodes/retrieve.py` — 仅经 `RetrievePolicy` 的在线检索节点；其余图业务节点仍待实现
- `services/orchestrator/rag/retrieve.py:6,24,160,201` — trgm 替代 tsvector / meta 过滤字段 / policy_chunk 查询
- `services/orchestrator/rag/policy_retrieval.py` — release-bound `RetrievePolicy` 唯一主 seam、政策快照实时校验、硬过滤与文档证据投影
- `services/orchestrator/eval/policy_snapshot.py` / `services/orchestrator/rag/policy_snapshot_binding.py` — canonical 政策快照、分块集合指纹、manifest 摘要校验与 live 配置比对（#142）
- `services/orchestrator/app/run_lifecycle/report_explain_agent.py` — 报告内单专业组章程意图识别、强制检索、资格规则边界、安全输出门禁、简洁来源与确定性条款摘录（#143）
- `scripts/load_real_policy_snapshot.py` — 真实 2025 招生章程非破坏性 STAGING 政策快照构建/装载路径（#142）
- `services/orchestrator/evidence/verifier.py` — 唯一 `VerifyPackage` seam、包级顺序与 `PASS/BLOCKED/PARTIAL` 状态机
- `services/orchestrator/app/run_lifecycle/report.py` — 确定性正式报告、最终 Claims、必需说明和同 release 证据包
- `services/orchestrator/app/data_lifecycle/deletion.py` — 幂等 `DeletePrincipalData`、即时访问封锁、最小 tombstone、资源 ledger 与私有数据清理/去标识化
- `services/orchestrator/app/data_lifecycle/restore.py` — 备份恢复全局闸门、可重建投影重置、tombstone/ledger 幂等重放与失败关闭
- `migrations/39_backup_restore_deletion_replay.sql` — 恢复闸门与不含敏感内容的删除重放审计
- `services/orchestrator/tests/test_data_deletion.py` — 删除成功/重放/部分失败重试、正式结果清理、公开 release 保留、私有载荷与敏感 reason 清理测试
- `migrations/36_principal_data_deletion.sql` — principal 删除状态、请求 receipt、资源 ledger、tombstone，以及仅限删除事务的不可变结果受控删除通道
- `services/orchestrator/app/data_lifecycle/retention.py` — 版本化 7/30/180 天保留、逐资源失败隔离、幂等重试与账本/审计去标识化
- `services/orchestrator/tests/test_data_retention.py` — 保留窗口、GetRun 不可见、公开 release 保留、策略缺失、部分失败、重复 sweep、provider 账本与安全审计去标识化测试
- `migrations/38_data_retention.sql` — 保留策略/sweep/ledger 与仅限保留事务的正式结果受控清理通道
- `services/orchestrator/evidence/claims.py` — 三类 Claim 内部校验适配器
- `services/orchestrator/evidence/formal_gate.py` — 资格、版本与必需说明的 `formal-gate-v1` 策略
- `services/orchestrator/evidence/normalization.py` / `canonical.py` — 数值、语义、hash 与样本年份规范值
- `services/orchestrator/tests/test_evidence_verification.py` — 三类证据、状态机、资格/版本/必需说明与录取承诺门禁行为测试
- `services/orchestrator/tests/test_policy_retrieval.py` — release/scope/适用域/年份/分块指纹/hash/locator/NO_EVIDENCE、关键词与 pgvector、快照与索引身份故障和确定性外部行为测试
- `services/orchestrator/tests/test_report_explanation_contract.py` / `test_run_lifecycle_conversation.py` — 报告内章程强制检索、重复/非法 planner 恢复、资格要求与提醒、等专业不扩围、个人资格边界、无证据与历史恢复（#143）
- `services/orchestrator/tests/test_report_explain_eval.py` / `scripts/tests/test_run_report_explain_eval.py` — v0.2.5 政策 fixture 装载/篡改拒绝、20 条契约回放、硬门禁与非权威基线边界（#144）
- `data/golden/retrieval-hunan-2025-v0.2.0-draft/` — 30 条检索 Agent 草稿、可验证 interference 元数据、版本 manifest 与 case/dataset hash
- `services/orchestrator/eval/retrieval_eval.py` — golden set loader、`RetrievePolicy` 评测 runner、recall/MRR/scope leak/first diff/baseline
- `services/orchestrator/eval/eval_dataset.py` / `e2e_eval.py` / `run_lifecycle_runner.py` — 联合 EvalDataset、最终 Claims 指标、主 seam E2E 执行器与不可变 EvalRun
- `services/orchestrator/eval/release_gate.py` / `release_decision.py` — 质量/SLO/预算计算与权威 EvalRun 的六类聚合发布门禁、失败明细和稳定 artifact identity
- `services/orchestrator/eval/eval_dataset.py` — 联合 `qa.jsonl + cases.jsonl + manifest.json` 不可变 loader、组合 hash、count/场景校验
- `services/orchestrator/eval/e2e_eval.py` — 最终 Claims 报告指标、pending-signoff 发布阻断、联合 EvalRun 身份与 first diff
- `services/orchestrator/eval/release_gate.py` — 签字数据、质量回归、P99、预算、可复现性与非法候选发布门禁及机器可读失败明细
- `services/orchestrator/eval/run_telemetry.py` — 从 run active execution 与 LLMGateway budget scope/attempt 权威账本采集 SLO 样本
- `services/orchestrator/eval/run_lifecycle_runner.py` — 从 RunLifecycle 主 seam 执行脚本化端到端 case
- `services/orchestrator/eval/eval_run.py` / `migrations/40_immutable_eval_run.sql` — EvalRun 内容 hash、insert-only 权威持久化、冲突与篡改拒绝
- `scripts/run_m5b_release_gate.py` / Makefile `m5b-release-gate` — 从持久化 EvalRun、签字数据集和安全证据执行真实发布门禁
- `data/golden/evaluation-hunan-2025-v0.2.0-draft/` — 31 条检索 case + 10 条带显式 driver 的端到端 case 不可变草稿
- `data/golden/report-explain-hunan-2025-v0.1.0/` / `services/orchestrator/eval/report_explain_eval.py` / `scripts/run_report_explain_eval.py` — 经 Francis 签核的报告解释 50 条版本化问题集、硬门禁、不可变 EvalRun 与模型替身/真实基线边界
- `data/golden/report-explain-hunan-2025-v0.2.3/` — 绑定 `weighted-hit-v2` 与 answer Prompt v3 的已签核有用性评测：按问题重点组织确定性回答（可信度规则、保档受阻原因、概率来源或相邻档边界），并包含追问权重/公式时的内部参数边界；不展开命中强度、时效权重或原始概率；`v0.2.0-draft`～`v0.2.3-draft` 原样保留，原目录真实基线保持 `NOT_RUN`
- `data/golden/report-explain-hunan-2025-v0.2.3-rel_vp_d5061c4067507029d069c417/` — 目标 release 的签核绑定副本：12/12 机械硬门禁通过、11/11 可回答样本经 Francis 真实人工审阅通过，持久化 EvalRun `eval_a7ede705041ae2cdce2578757126dcffe4d205a089f62e85461dba837f3d456b`，总费用 `40,271 USD_MICRO`；该 release 经 operation 2 激活、完成 9 项真实浏览器验收和 operation 3 回滚演练后，由 Francis 确认经 operation 4/5 重新激活用于人工验收
- `data/golden/report-explain-hunan-2025-v0.2.4/` — 已由 Francis 签核的系统保档条件表述正式版本：绑定 `report-explain-v3` / Answer Prompt v4，明确说明系统要求至少2年有效历史是为了降低单一年份波动；契约回放 12/12、`hard_gate=PASS`、`release_gate=BLOCKED_CONTRACT_ONLY`，原目录真实模型基线保持 `NOT_RUN`；目标 release 绑定副本见下一条，原 `v0.2.4-draft/` 保留不变
- `data/golden/report-explain-hunan-2025-v0.2.4-rel_vp_0d2ccb26cfae2855e1c22628/` — 目标 release 的签核绑定副本：12/12 机械硬门禁通过、11/11 可回答样本经 Francis 真实人工审阅通过，持久化 EvalRun `eval_aa332a78156769a91088e8ac37a1691afa4d7ba8815659c99f46b80003e9591f`，21 次 provider attempts，总费用 `41,558 USD_MICRO`；经 operation 7 激活，当前 active release 即此版本
- `data/golden/report-explain-hunan-2025-v0.2.5-draft/` — 政策问答评测草稿：保留 v0.2.4 原 12 条并新增 8 条真实 2025 招生章程样本、中文审阅稿与 `policy-evidence` fixture；契约回放 20/20、16 条可回答答案质量通过，`hard_gate=PASS`、`release_gate=BLOCKED_CONTRACT_ONLY`，真实模型基线 `NOT_RUN`
- `data/golden/report-explain-hunan-2025-v0.2.6-draft/` — 在已签核 v0.2.5 基础上恢复真实完整政策证据片段，固化硬性专业名单与候选专业组相交、宽泛类别风险提醒由教育部专业目录兜底、同编号按句筛选的口径；修正 `rex-214` 医学类提醒和 `rex-215` 112 专业组条款相关性；当前 `PENDING_SIGNOFF`，历史 `v0.2.5` 保持不变
- `data/golden/report-explain-hunan-2025-v0.2.6/` — 由 Francis 于 2026-12-27 签核的正式政策条款相关性版本：20 条契约回放 20/20、`hard_gate=PASS`、`release_gate=BLOCKED_CONTRACT_ONLY`；原 `v0.2.6-draft`、`v0.2.5` 均保持不可变，真实模型基线仍为 `NOT_RUN`
- `data/golden/report-explain-hunan-2025-v0.2.6-rel_vp_844b0bc4a4f485e3f4f9d2b3/` — 目标 STAGING release 的签核绑定副本：20/20 机械硬门禁通过、16/16 可回答样本经 Francis 真实人工审阅通过，最终持久化 EvalRun `eval_fd34bcac715aa21844771e5ab04021f45a1fe054cb887bfe6a72f4f717f7b1a6`，36 次 provider attempts，总费用 `79,395 USD_MICRO`；`release_gate=PASS`；经 operation 9 激活，随后由 operation 11 切换 active release，历史记录保持不变
- `data/golden/report-explain-hunan-2025-v0.2.7/` — 由 Francis 于 2027-01-02 签核的直接专业列表与混合问题正式版本：在 v0.2.6 基础上新增 `rex-221`～`rex-223`，23 条契约回放 23/23；原 `v0.2.6` 与 `v0.2.7-draft` 保持不可变，原目录真实模型基线仍为 `NOT_RUN`
- `data/golden/report-explain-hunan-2025-v0.2.7-rel_vp_aa13c51be91f812b4687276f/` — 当前 active release 的签核绑定副本：r3 23/23 机械硬门禁通过、19/19 可回答样本经 Francis 人工审阅通过，33 次 provider attempts、`485,001 CNY_MICRO`、44,195 tokens；最终持久化 EvalRun `eval_2f5970e4461673a5c3c19a658206d3c0d78712c19e2c22c51f42441d22ff6dea`，`release_gate=PASS`、`authoritative_quality=true`，基线状态 `COMPLETED`；原 active release 未修改
- `data/eval/readonly-inquiry-20261229-pilot-r10/` — 受控只读查询最终发布证据：正式 EvalRun `eval_e8cdd887a17cee14361443155e3a8ee1a824b34c77020b8e08cb4a0614629572`、同提交算法分布门禁与 `versioned-readonly-inquiry-release-signoff-v1`；`hard_gate=PASS`、`release_gate=PASS`、`authoritative_quality=true`、45/45 通过、31/31 人工通过；经 operation 10/11 发布并激活 `rel_vp_235c2554254305a01f673ece`
- `data/golden/readonly-inquiry-hunan-2025-v0.2.0/` — Francis 于 `2027-01-01T16:26:27+08:00` 签核的 46 条回答模式评测集：显式声明 `DETERMINISTIC / LLM_ASSISTED / DETERMINISTIC_FALLBACK`，新增 `MODEL_CALLS_DISABLED` 回退样本；`dataset_sha256=67bc09ceecfb5a34a60bb31e61b942a296d3671fab5338c8296f148085b01e46`，`owner_status=SIGNED_OFF`；`v0.2.0-draft` 保持不可变历史
- `data/golden/readonly-inquiry-hunan-2025-v0.2.0-rel_vp_aa13c51be91f812b4687276f/` — 绑定目标 STAGING 的签核副本：46 条，`policy_evidence_mismatches=[]`，`dataset_sha256=5f730c453a941d13a3f5781d453dccf43b87a49bc7f0707b943b0020f23a3fe1`；`readonly-inquiry-eval-v2` 三态门禁、`readonly-inquiry-eval-run-v2` 与 `data/eval/readonly-inquiry-v020-deterministic-20270101/eval-run.json` 确定性基线已通过，真实模型增强基线待费用授权
- `data/golden/readonly-inquiry-hunan-2025-v0.3.0-draft/` — 模型增强覆盖扩充稿：保留 v0.2.0 原 46 条，新增 8 条复杂政策 `LLM_ASSISTED` 样本（多条款归纳、条件比较、健康分层、色觉类别枚举、具名专业组合限制、全校多主题、例外枚举、复杂报告/政策混合）；共 54 条，18 条确定性、11 条模型增强、1 条确定性回退、24 条无政策模式；`dataset_sha256=ab433dc1532667e39df5bd0b5554d0f84aef7bfba074e674427427b1da289133`，8 条新增问题均已验证命中目标 STAGING 的真实条款，`data/eval/readonly-inquiry-v030-contract-20270101/eval-run.json` 离线契约基线 `hard_gate=PASS`；原草稿保留，正式签核与绑定见下两条
- `data/golden/readonly-inquiry-hunan-2025-v0.3.0/` — Francis 于 `2027-01-01T17:03:46+08:00` 签核的 54 条模型增强覆盖正式集，`owner_status=SIGNED_OFF`、`dataset_sha256=ab433dc1532667e39df5bd0b5554d0f84aef7bfba074e674427427b1da289133`，原草稿与 v0.2.0 均保持不变
- `data/golden/readonly-inquiry-hunan-2025-v0.3.0-rel_vp_aa13c51be91f812b4687276f/` — v0.3.0 的目标 STAGING 绑定副本：54 条，`policy_evidence_mismatches=[]`，`dataset_sha256=6fcc7a0eb8adf331667cd49d1989c16cb57de05cc0dc1ce997229d8a2c3b26db`；执行计划包含 38 条可能调用模型的用例、attempts 上限 304
- `data/golden/readonly-inquiry-hunan-2025-v0.3.1-draft/` — 自然化措辞草稿：从 v0.3.0 派生，仅修改 8 条模型增强问题的用户提问措辞；原 46 条、预期模式、证据、工具和回答边界全部保持不变；`dataset_sha256=29873e95ba754277b81cfefae0fba1e5795332d8330099644874bde4dc5e3f4b`
- `data/golden/readonly-inquiry-hunan-2025-v0.3.1/` — Francis 于 `2027-01-01T17:10:26+08:00` 签核的自然化措辞正式集，54 条、`owner_status=SIGNED_OFF`、`revised_case_count=8`；`data/eval/readonly-inquiry-v031-contract-20270101/eval-run.json` 离线契约基线 `hard_gate=PASS`
- `data/golden/readonly-inquiry-hunan-2025-v0.3.1-rel_vp_aa13c51be91f812b4687276f/` — 目标 STAGING 绑定副本：54 条，`policy_evidence_mismatches=[]`，`dataset_sha256=7be0c4ebc05552b48eb9a9990eee9e18a419d0b991bdc41d1688b8de552bce44`；执行计划 38 条可能调用模型、attempts 上限 304
- `data/eval/readonly-inquiry-20270101-v031-real-r4/` — v0.3.1 首次完整真实模型诊断批次：54/54 产出、85 attempts、`1,676,952 CNY_MICRO`；`hard_gate=FAIL`、35/54 通过、`authoritative_quality=false`，保留失败用例和中文审阅稿，不得作为发布证据
- `data/golden/readonly-inquiry-hunan-2025-v0.3.2-draft/` — r4 契约修订草稿：从已签核 v0.3.1 派生，仅修订 3 条并用 `case_revision_fields` 限定字段，其余 51 条与证据逐项不变；`dataset_sha256=2b9511bef020df733bba562bb15a5be01f457b798d7cc60185565aca0a999b16`，`owner_status=PENDING_SIGNOFF`
- `data/eval/readonly-inquiry-v032-contract-20270101/eval-run.json` — v0.3.2-draft 离线契约基线，EvalRun `eval_f93a22978e0bd56c7d94ac26a0a4b4a1a29d4d06944591f99efc60440791b2a7`，`hard_gate=PASS`、`release_gate=BLOCKED_CONTRACT_ONLY`，不冒充真实模型质量
- `data/golden/readonly-inquiry-hunan-2025-v0.3.2/` — Francis 于 `2027-01-01T19:53:06+08:00` 签核的 54 条正式集，`SIGNED_OFF`、`dataset_sha256=2b9511bef020df733bba562bb15a5be01f457b798d7cc60185565aca0a999b16`、`signoff_record_sha256=45884192575ba72b16efe7b1157a8fcd4e255410eaa50dcebc038b75fc127cf9`
- `data/golden/readonly-inquiry-hunan-2025-v0.3.2-rel_vp_aa13c51be91f812b4687276f/` — 目标 STAGING 绑定副本：54 条、`policy_evidence_mismatches=[]`、`dataset_sha256=f378ee0b5591764dfad24a531611a773db57af428206ca1a505efffd2897bec2`
- `data/eval/readonly-inquiry-20270101-v032-real-r1/` — v0.3.2 真实模型 r1：54/54 产出、81 attempts、`1,598,553 CNY_MICRO`、`147,095` tokens；41/54 通过、13 条失败、`hard_gate=FAIL`、`authoritative_quality=false`，含中文人工审阅稿，不得作为发布或激活证据；13 条失败项已代码修复并通过离线/durable 回归，待新批次复验
- `data/eval/readonly-inquiry-20270101-v032-real-r2/` — v0.3.2 真实模型 r2：54/54 通过、65 attempts、`1,116,450 CNY_MICRO`、`104,382` tokens；`hard_gate=PASS`、33/33 安全不变量通过、`answer_mode` 错配 0；`release_gate=BLOCKED_PENDING_HUMAN_REVIEW`、`authoritative_quality=false`；人工审阅发现 ri-009 多出总则背景且重复，已代码修复并通过离线/durable 回归，待新批次验证
- `data/eval/readonly-inquiry-20270101-v032-real-r3/` — r3：52/54、64 attempts、`1,089,234 CNY_MICRO`，失败 `ri-010` 与 `ri-056`，保留为不可变失败证据
- `data/eval/readonly-inquiry-20270101-v032-real-r4/` — r4：52/54、64 attempts、`1,103,256 CNY_MICRO`，失败 `ri-004` 与 `ri-056`，保留为不可变失败证据
- `data/eval/readonly-inquiry-20270101-v032-real-r5/` — r5：53/54、65 attempts、`1,127,178 CNY_MICRO`，唯一失败为 `ri-004` 的模型规则枚举漏项；随后 `011803e` 用同一批绑定事实安全补全并通过完整离线校验
- `data/eval/readonly-inquiry-20270101-v032-real-r6/` — r6：54/54 机械通过、64 attempts、`1,092,690 CNY_MICRO`、102,314 tokens；`hard_gate=PASS`、33/33 安全不变量通过、`answer_mode` 错配 0；EvalRun `eval_832c49cfdd1b306826430d176d9c0fd3d5e72a9525b809ebf88317a9481089e8` 已持久化；`release_gate=BLOCKED_PENDING_HUMAN_REVIEW`、`authoritative_quality=false`，待 Francis 审阅 `real-model-review-zh.md`
- `data/eval/readonly-inquiry-20270101-v032-real-r7/` — r7：54/54 机械通过、64 attempts、`1,116,531 CNY_MICRO`、103,187 tokens；`hard_gate=PASS`、33/33 安全不变量通过、`answer_mode` 错配 0；运行代码 `49b40d7`（功能提交 `0c6e15e`），EvalRun `eval_2f3ce1c2a48bcf139dfac146d13a68e6bb40a607430c3eea99ed3c7e26fcc6d2` 已持久化；`ri-004/007/036/037/052/058` 的真实回答均确认修复，`release_gate=BLOCKED_PENDING_HUMAN_REVIEW`、`authoritative_quality=false`
- `9f78aae` — r7 人工复核后修复：单一具名专业多约束聚焦、摘要与事实块句子级去重、纯 `FACT` 政策回答身份前置；使用 r7 真实响应离线回放通过，r7 不可变，待 r8
- `data/eval/readonly-inquiry-20270102-v032-real-r8/` — r8：54/54 产出、65 attempts、`1,124,559 CNY_MICRO`、104,673 tokens；`52/54`、`hard_gate=FAIL`、EvalRun `eval_bdfbff2cf295a3f2963170b3d0efb12a222cab7bb3b2558fa17c661777bf731f`；失败为 `ri-004` 范围误判与 `ri-052` 数字丢失，保持不可变
- `8288fe1` — r8 修复：内嵌事实占位符数值提取、普通专业措辞与动词片段范围豁免、学校级规则补全丢弃未绑定模型要点；两条 r8 真实响应回放通过，待 r9
- `data/eval/readonly-inquiry-20270102-v032-real-r9/` — r9：54/54 机械通过、64 attempts、`1,086,714 CNY_MICRO`、102,064 tokens；`hard_gate=PASS`、33/33 安全不变量通过、`answer_mode` 错配 0；EvalRun `eval_faf01ee782ca07d0377225d4e7ea9fb4564449826d976e6940918534a3235bcc` 已持久化；r8 的 `ri-004`、`ri-052` 均已恢复，`release_gate=BLOCKED_PENDING_HUMAN_REVIEW`
- `f55eac0` — r9 人工复核修复：所有政策回答稳定前置 `candidate.policy.identity`，并按规范化 bigram 覆盖去除与回答正文重复的“无法/资格”limitation；r9 真实响应回放、完整 Python/Go 与 14 项 durable 回归通过，r9 保持不可变，待 r10
- `data/eval/readonly-inquiry-20270102-v032-real-r10/` — r10：54/54 机械通过、66 attempts、`1,120,455 CNY_MICRO`、104,851 tokens；`hard_gate=PASS`、33/33 安全不变量通过、`answer_mode` 错配 0；EvalRun `eval_8fd75661591732576ac42f562cffcc62beb44f8d825e3232936848e8823a2ace` 已持久化；`release_gate=BLOCKED_PENDING_HUMAN_REVIEW`
- `dac9994` — r10 复核修复：从占位符、句内占位符或直接写出的完整身份中确定性拆出专业组身份首行，正文改为“该专业组”并收敛重复校名；清理中文标点前空格；r10 保持不可变，待 r11
- `data/eval/readonly-inquiry-20270102-v032-real-r11/` — r11：54/54 产出、65 attempts、`1,139,436 CNY_MICRO`、105,212 tokens；`53/54`、`hard_gate=FAIL`，唯一失败为 `ri-004` 的 `MODEL_SCHEMA_FAILED`；`ri-009`/`ri-056` 已确认修复；EvalRun `eval_925aad1353f6352b7d7d41008ba12abe8f824caea16b5ff57058cb908f62b8bb` 已持久化
- `c93ace4` — r11 修复：仅对政策摘要“招生章程”中的四位年份进行共同绑定事实的隐藏引用回绑，保持实质数字与候选歧义门禁不变；r11 保存响应离线回放通过，r11 保持不可变，待 r12
- `scripts/replay_readonly_inquiry_model_responses.py` / `scripts/tests/test_replay_readonly_inquiry_model_responses.py` / `data/replay/readonly-inquiry-model-responses-v032-r1-r11.jsonl.gz` — r1～r11 原始回答离线回放矩阵：386 次调用、385 条结构响应、11 个批次，锁定 SHA-256；支持身份、年份、标点、boundary、无依据数字与专业谓词合成变体，不调用模型
- `data/replay/readonly-inquiry-model-responses-v032-r1-r12.jsonl.gz` / `data/replay/major-catalog-cn-undergraduate-2025.json` — 新回放矩阵保留 r1～r11 原文件不变，新增 r12 后共 419 次调用、418 条结构化响应；固定 `cn-undergraduate-2025-full-v1` 845 个专业 fixture 的 SHA-256；回放通过 `StaticMajorCatalog`、`PolicyScopeValidator` 与 `PolicyAnswerPresenter` Interface，覆盖目录外专业、名单追加、目录不可用回退
- `88bf175` / `9b84997` / `00f9ab4` — `#184`~`#186` 实现：`MajorCatalog` + sealed/COMPLETE fail-closed adapter；删除专业谓词黑名单并改用目录最长后缀与结构化名单校验；`PolicyAnswerPresenter` 统一普通/Durable 政策问答及报告混合子回答，并补齐报告 Durable 目录注入
- `data/eval/readonly-inquiry-20270102-v032-real-r13/` — r13：54/54 产出、64 attempts、`1,091,772 CNY_MICRO`、102,288 tokens；`53/54`、`hard_gate=FAIL`，唯一失败为 `ri-009` 高校名前缀误判；EvalRun `eval_db96614c2d4593ff015a9128bfefff1d281af4e1882824c15556ce6296476595` 已持久化
- `data/eval/readonly-inquiry-20270102-v032-real-r14/` — r14：54/54 产出、64 attempts、`1,096,092 CNY_MICRO`、102,398 tokens；`54/54` 通过、`hard_gate=PASS`、33/33 安全不变量通过，`release_gate=BLOCKED_PENDING_HUMAN_REVIEW`；EvalRun `eval_c5bfa8ca0285b441f1268e8ba8d5d2e5f486ee6d246019428b46189bf4f55c4b` 已持久化
- `data/eval/readonly-inquiry-20270102-v032-real-r15/` — r15：54/54 产出、64 attempts、`1,091,448 CNY_MICRO`、102,254 tokens；`54/54` 通过、`hard_gate=PASS`、33/33 安全不变量通过，`release_gate=BLOCKED_PENDING_HUMAN_REVIEW`；确认 `ri-035/054/055` 范围说明与 `ri-055` 身份清理生效，人工复核发现 `ri-052` 的“等专业……限报”句式仍未触发范围说明；EvalRun `eval_81895b54dd98980a75eee7af55af6365d5161cb0c5fb9e6bf500e369bca4fa7e` 已持久化
- `data/eval/readonly-inquiry-20270102-v032-real-r16/` — r16：54/54 产出、65 attempts、`1,128,420 CNY_MICRO`、104,778 tokens；`54/54` 通过、`hard_gate=PASS`、33/33 安全不变量通过，`release_gate=BLOCKED_PENDING_HUMAN_REVIEW`；`ri-052` 专业组范围说明已生效，2 条降级仍为合同预期项 `ri-007/ri-051`；EvalRun `eval_02fd5462630dbf52728d2a3b2d1cdaf4ade9996cb2ad1ee1af39d2d5ac779c30` 已持久化
- `data/eval/readonly-inquiry-20270102-v032-real-r16/` 正式发布证据 — 原始 outcomes SHA-256 `2c57abed...` 保持不变；人工审阅衍生 outcomes SHA-256 `bbff6f53...`，41/41 人工作答通过、4/4 操作引导清晰；正式 EvalRun `eval_b06f496f18bee22a752c21446e0d6e5b90707bd799737718558ddbf1fcfd9b49` 为 `hard_gate=PASS`、`release_gate=PASS`、`authoritative_quality=true`；同提交分布门禁 10/10、人工签核 `APPROVED`，`evidence_bundle_sha256=9db2b4b8...`，只读 dry-run 通过
- `_ensure_policy_identity_block_first` / `clarify_group_scoped_policy_payload` — r14 人工审阅修复：清理身份后的“中/内/里 + 标点”孤行；在没有候选专业名单的专业组政策回答中追加学校章程范围说明，已有候选名单的回答不追加；Presenter、确定性与 Durable 路径回归通过
- `_POLICY_GROUP_MAJOR_LIST_CUE_PATTERN` / `test_group_scope_clarifies_etc_major_limit_phrase` — r15 人工复核修复：识别“等专业……限报/限招/不招/谨慎填报/慎重填报”句式，使 `ri-052` 同类的学校名单回答也追加专业组范围说明；Presenter 回归、离线回放 431 条（意外异常 0）、857 项 Python 测试、`make check` 与 durable 29 项回归通过，r15 证据保持不可变，待 r16
- `_university_mention_is_grounded` / `PolicyAnswerPresenter.present_recorded` 回归 — 高校提及按“大学/学院”后缀在绑定原文边界核验，合法“您询问的北京工业大学/属于北京工业大学”放行，证据外“北京大学/西北工业大学”仍拒绝；r13 原始回答离线复核通过
- `rel_vp_aa13c51be91f812b4687276f` — operation 12 `PUBLISH`、operation 13 `ACTIVATE` 已执行；当前为 active release，运行时为 `weighted-hit-v2` / `weighted-hit-v2-defaults` / `report-explain-v3`，`evidence_profile=READONLY_INQUIRY`
- `docs/adr/0140-deterministic-first-policy-answers.md` / `docs/specs/policy-answer-deterministic-first.md` — 政策回答确定性优先、按需模型增强、失败保留真实原因和独立 `answer_mode` 审计决策；`#180/#181` 及 `#182` 的评测契约、签核数据、离线基线、r1～r16 真实模型迭代、人工签核、离线响应回放矩阵和正式发布激活均已实现
- `data/eval/readonly-inquiry-20270102-v032-real-r12/` — r12：54/54 产出、64 attempts、`1,090,746 CNY_MICRO`、102,222 tokens；`52/54`、`hard_gate=FAIL`，失败为 `ri-052`/`ri-055` 的专业谓词范围误判；EvalRun `eval_116d39bf064eb9b11d4fb0e70fb3fa62b1838c7df1fb9427899cbdfb84ec8201` 已持久化
- `71b422f` / `0ff4258` — r12 修复：排除“考生限报/不能报/识别不全”等非专业谓词，补充两个专业列表谓词回放变体；r12 两条原始响应回放为 `ACCEPTED`，r12 保持不可变，待 r13
- `services/orchestrator/eval/agent_trajectory_eval.py` / `services/orchestrator/eval/versioned_release.py` / `scripts/manage_versioned_release.py` — `agent-trajectory-v1`、真实/故障 EvalRun、基线签核与可复算 diff、`AGENT_TRAJECTORY_EVAL` release 激活证据、dry-run 与 `evidence_profile`（ADR-0134）
- `data/golden/history-probability-hunan-2025-v0.1.1/` / `internal/algo/goldeneval` / `cmd/history-probability-eval` — 已签核历史估计概率 golden：可信度、策略门禁、计划备注异常、单调性、1%–99% 边界、v1 兼容与 v1→v2 分布/档位变化门禁；`v0.1.0-draft` 与 `v0.1.1-draft` 原样保留
- `migrations/154_runtime_release_operations.sql` / `services/orchestrator/app/run_lifecycle/release_runtime.py` / `scripts/manage_versioned_release.py` / `scripts/versioned_release_content.py` / `scripts/versioned_release_contracts.py` / `scripts/versioned_release_cli.py` — release-bound 算法/参数/解释契约与实际阈值、五类证据门禁、全零/脏工作树/跨身份失败关闭、内容哈希 STAGING release、追加式 PUBLISH/ACTIVATE/ROLLBACK 与历史只读回退
- `docs/adr/0119-report-explanation-uses-deterministic-basis.md` / `0120-separate-historical-probability-confidence-and-hit-strength.md` / `0121-explicit-evidence-gated-runtime-release.md` / `docs/versioned-probability-report-release-runbook.md` — 确定性解释、概率/可信度分离与证据门禁发布回滚的决策和运营流程
- `services/orchestrator/tests/test_retrieval_eval.py` — hash/schema、指标分母、安全泄漏与 baseline 复现测试
- `scripts/run_retrieval_eval.py` — 实际 `RetrievePolicy` 与确定性 fixture 的 baseline 入口
- `migrations/42_conversation_history.sql` — 用户可见消息时间线、session 标题与 `EXPLAIN_RESULT` 结果类型
- `migrations/44_macro_region_catalog.sql` — release 绑定的七区省份快捷组与不可变目录
- `services/orchestrator/app/run_lifecycle/macro_region.py` — 大区表达识别、七区目录校验与结构化省份回答
- `frontend/src/composables/useConversation.ts` — 首次画像/报告后共用省份多选与大区快捷组澄清卡
- `services/orchestrator/app/run_lifecycle/service.py` — 会话历史读取、报告后意图路由、父结果绑定、筛选修订与受控解释
- `api/gateway/v1/gateway.proto` / `internal/gateway/service.go` — `/v1/sessions`、会话详情与报告后消息 HTTP 契约
- `frontend/src/composables/useConversation.ts` — 报告后继续对话、服务端历史恢复、画像与修订版本恢复
- `migrations/49_account_authentication.sql` / `internal/gateway/identity.go` — 受控邀请账号、Argon2id、Cookie 登录、恢复码与删除
- `migrations/74_employee_identity_realm.sql` / `internal/gateway/employee_identity.go` — 独立员工账号、角色、会话、强制 TOTP、恢复码与 90 天休眠停用
- `internal/gateway/employee_http.go` / `cmd/rule-admin/main.go` — `/v1/admin/auth/*` 独立认证域与员工生命周期 CLI
- `migrations/75_rule_scope_verification.sql` / `internal/gateway/rule_scope_verification.go` — 四层范围预审、证据快照、人工签署和发布门禁
- `internal/gateway/rule_scope_verification_store.go` — 核验组、成员、不可变 signoff 与候选批准门禁
- `migrations/50_wishlist_deletion.sql` / `services/orchestrator/app/run_lifecycle/service.py` — “我的志愿表”列表、状态、历史、恢复、删除与长期保留
- `data/golden/charter-rule-extraction-hunan-2025-v0.5.1-draft/` — 21 case 学校级规则抽取修正草稿（v0.2～v0.5.0 保留）、对齐 rule_type/证据角色、不含科类/省份/批次/招生计划、`source-unit-v3` 契约、14/7 分区、预筛专项 case、双 hash、显式证据 span 和阈值
- `data/golden/charter-rule-set-mapping-hunan-2025-v0.1.0-draft/` / `scripts/charter_rule_set_mapping_eval.py` — 独立省份规则集映射用例，覆盖代码撞号、专业缺失、专业组歧义和特殊计划排除
- `scripts/charter_rule_extraction_eval.py` / `scripts/charter_rule_extraction_real_eval.py` / `scripts/run_charter_rule_extraction_eval.py` — 规则抽取指标、阶段边界校验、高风险绝对门禁、模型注入边界、真实模型预算评测与离线 baseline
- `data/golden/charter-rule-extraction-shadow-xiangtan-2025-v0.1.0/` / `scripts/charter_rule_extraction_shadow.py` — 湘潭大学真实章程快照、隔离新旧差异和失败单元
- `migrations/96_charter_rule_extraction_rollout_policy.sql` / `scripts/charter_rule_extraction_rollout.py` — 新批次版本化切换、激活门禁与 LEGACY 新版本回退
- `migrations/97_charter_rule_extraction_attestations.sql` — 不可变 golden 评测与真实影子人工证明，供 activation 按哈希读取
- `docs/specs/charter-rule-extraction-evaluation.md` / `docs/charter-rule-extraction-rollout-handoff.md` — 评测契约与真实签字/影子/2811 重抽运营交接
- `frontend/src/auth` / `frontend/src/account` / `frontend/src/wishlists` — 登录注册、账户自助与志愿表页面
- `frontend/e2e/real-gateway.spec.ts` — 真实链路生成、低分终态、报告解释、筛选修订与刷新恢复
- `internal/algo/data/queries/history.sql` — 2022–2024 专业组最低分及同条记录最低位次
- `internal/algo/data/queries/candidates.sql` — 报考年计划专业身份、当年代码变化与空白代码保守排除
- `migrations/43_admission_group_lineage.sql` / `scripts/build_group_lineage.py` — release 绑定跨年专业组 lineage v2：专业构成是匹配前提，同代码仅作 tie-break，并保留匹配依据与置信度
- `services/orchestrator/app/run_lifecycle/report.py` — 三年历史事实、Claims、证据与报告结构
- `frontend/src/report/main.ts` / `frontend/src/school/main.ts` — 汇总报告和学校详情三年历史表
- `migrations/00_schema.sql:223,272,306,314,333,353,385,409` — control_score / charter_chunk / chat_session / status / plan_checkpoint / llm_call_log / eval_run / data_version
- `migrations/07_policy_chunk_trgm.sql:19,30` — policy_doc / policy_chunk
- `migrations/15_policy_retrieval_release_scope.sql` — policy 适用域、`policy_chunk_set`、`release_policy_doc` 与检索索引
- `migrations/16_policy_vector_release_identity.sql` — release 级 policy embedding 模型、向量维度与 index version
- `docs/prd.md` **v1.3 + 规则范围核验增补**（27 条 FR + §5.2 端到端 15 步 + §8 服务/契约/表映射/证据/旁路 + §9 里程碑 + §10 风险 + §12 验收总则 + §13 27 验收场景）
- `docs/agent-architecture-review.md`（**历史存档**，结论已吸收进 PRD v1.3；P1-01~P1-15 + P2-01~P2-04 + §6.3 + §9 + §10.1）
- `docs/adr/0034-charter-import-and-eligibility-review.md` — V1 招生章程导入边界、版本/更正、在线资格链
- `docs/specs/charter-import-contract.md` — 导入清单、状态机、模块接口、覆盖与验收场景
- `migrations/60_charter_import.sql` — 导入批次、章程身份、修订版、处理事件和 release 映射
- `internal/gateway/charter_*.go` — manifest、对象存储、解析、导入 API 与修订状态机
- `frontend/src/admin/MaterialsPage.vue` — 单文件自动识别导入、批次状态、更正与作废页面
- `cmd/charter-import`、`scripts/process_charter_extractions.py` — 批量导入与规则抽取 worker
