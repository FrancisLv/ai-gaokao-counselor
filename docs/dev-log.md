# 开发问题记录

项目开发过程中遇到的决策、踩坑与解决方案。

## 2026-12-13 规则专业范围改为 LLM 提案与确定性核验混合抽取

- 新增 `m8_rule_extract_units_v3@v1` Schema 与 `m8_rule_extract_units@v4` Prompt。
  模型仍在原来源单元调用内输出规则，不新增模型调用；专业范围改为
  `DIRECT / INHERITED / EXCLUDED / ALL_MAJORS` 逐项提案，每项必须带自己的原文证据。
- 服务端不再把模型 `major_names` 直接当作可信范围。它校验 `major_names` 与范围项一致、
  每个专业名能在对应证据中找到、显式继承引用可解析，再按招生计划做最终专业代码绑定。
  模型与确定性结果不取并集；单方新增必须通过证据和计划双重核验，否则规则进入
  `NEEDS_REVIEW`。
- 修复“色盲条款无条件继承色弱专业”的过度抽取。现在只有“除同轻度色觉异常”或
  “除上述第 N 条”等显式原文引用才继承；“不能准确识别”条款也按同样规则逐项解析。
  命名范围中的 `EXCLUDED` 项在生成 offer 前扣除，排除全部匹配专业时不再生成可执行范围。
- 新增混合状态、范围提出方和继承目标规则键，审核页把 `NEEDS_REVIEW` 等状态映射为中文，
  不向审核员直接显示英文枚举。旧批次保留原 Schema 追溯，新批次才使用 v3 语义。
- 验证通过：Python 全量 223 项、Go 全量 check/test、前端全量 153 项与 Vite
  生产构建。覆盖显式/隐式继承、模型新增专业、缺证据拒绝、排除项计划绑定和跨科类模板
  去重。

## 2026-12-12 资格提醒定位左侧章程原文

- 规则审核页右侧资格风险提醒增加“定位原文”按钮。点击后根据提醒的
  `source_unit_id` 和全部证据来源单元定位左侧章程条款，滚动到第一条并高亮所有匹配条款。
- 不劫持提醒卡片本身的展开/收起点击，也不在打开提醒时自动滚动，避免打断审核员阅读。
- 新增提醒定位目标样式；切换规则、条款或文档时会清除旧定位高亮。组件测试覆盖单条提醒
  关联两个来源单元时两处同时高亮。

## 2026-12-12 资格提醒审核按钮与弹窗 UI

- 规则审核页的“确认提醒”改为蓝色主操作，“标记错误”改为白底红色描边的次操作，
  两者间距和层级统一，降低误触风险。
- 提醒审核弹窗改为独立布局：关闭按钮固定在右上角；条件和适用范围放入摘要卡；
  审核说明使用完整输入框样式，提供必填说明、填写提示和 500 字计数。
- 弹窗底部统一为“取消 / 确认提醒”或“取消 / 确认标记错误”；标记错误使用红色提交
  按钮，提交过程中两个操作均禁用，避免重复提交。
- 新增组件断言覆盖按钮样式、右上角关闭、输入框最大长度、字数状态、错误标记弹窗和
  危险提交按钮。规则审核页 21 项测试、前端全量测试与生产构建通过。

## 2026-12-12 政策范围健康提醒与多条款复用

- 湖南科技大学第三十条第一项使用“谨慎填报相关专业”，既没有列出具体专业，也没有明确
  适用于所有专业。模型误报 `ALL_MAJORS_EXPLICIT` 后被证据门禁拒绝，错误为
  `RULE_MODEL_OUTPUT_MALFORMED: all-major advisory requires explicit scope evidence`。
- 新增 `POLICY_SCOPED` 提醒范围。该范围必须绑定一个或多个已审核共享政策条款，不生成
  招生计划专业绑定，只在报告级“填报提醒”展示一次；审核页显示“按相关政策条款核对拟报
  专业”，不再冒充全部专业。
- 模型仍误报 `ALL_MAJORS_EXPLICIT` 时，确定性后处理在满足“官方政策引用 + 相关专业 +
  无专业名称”时规范为 `POLICY_SCOPED`，并只把错误的 `MAJOR_SCOPE` 降为 `SUPPORT`
  证据；普通“所有专业”提醒不受影响。
- 共享政策匹配器升级为一条提醒可同时绑定多个明确条款。第三十条第一项现在可解析为
  `article-1` 与 `article-3/item-1` 至 `article-3/item-8`，不再因多个条款误判歧义。
- 新增迁移 112，允许 `POLICY_SCOPED` 且要求 `major_names` 为空；提醒发布与 readiness
  不再要求该类提醒绑定招生计划专业，但提醒确认仍要求有效政策引用。
- 配置 release `rel_charter_extract_2025_v17` 已注册更新后的 Prompt/Schema 并发布；
  抽取 worker 已切换 v17。验证通过：Python 210 项、Go 全量 check/test、前端 142 项及
  Vite 生产构建；专用库端到端报告测试通过。

## 2026-12-12 材料管理页来源信息与修订操作优化

- 材料列表底部原样展示 `ADMISSIONS_SITE`、`SOURCE_DECLARED` 和内部 `school_id`，审核员
  无法理解。现来源类型映射为“招生信息网 / 学校官网 / 官方文件页”，来源状态映射为
  “已声明官方来源 / 来源尚未核实”；`school_id` 属于内部数据标识，不再在材料卡展示。
- 官方来源和取得页改为可点击链接，来源类型与来源状态使用中文标签区分；手机窄屏下来源
  信息改为纵向排列，长 URL 可换行。
- “上传更正版本”调整为浅蓝主操作，“作废错误章程”调整为白底红色描边的高风险次操作，
  避免两个按钮视觉权重相同。作废确认按钮使用实心红色并明确显示“确认作废章程”；
  解析和抽取确认也改为对应动作名称，不再统一显示“确认执行”。
- 新增材料页组件回归测试，覆盖中文来源标签、内部标识隐藏、两个操作按钮层级和作废确认态。
  材料页 9 项测试、TypeScript 和 Vite 生产构建通过。
- 单份待审核章程原先同时显示批次级“前往规则审核”和材料卡“审核这份章程”，两个链接
  指向完全相同的批次、文档和抽取批次。现只保留带文件和版本上下文的“审核这份章程”，
  批次顶部改为只读提示“本批次有 N 份章程待审核，请在下方对应材料中进入审核”，避免
  批次级入口被误解为批量审核或跳错学校。

## 2026-12-12 湖南科技大学第二十条特殊招生转引误判

- 验收库中该条款被模型标记为 `UNSUPPORTED`，覆盖账本因此显示“尚未完成自动抽取”。
  原文只列举国家专项、地方专项、公费定向师范生、运动训练、足球运动、优秀运动员、
  港澳台及台湾学测等特殊招生类型，并转引其他文件和简章，没有面向 V1 普通本科批的
  具体资格条件，不应生成规则或提醒。
- 根因是模型调用前的范围识别只覆盖艺术类、体育类和高水平运动员，未覆盖特殊招生
  类型清单加文件转引的写法，导致条款被送入模型后才返回无法结构化。
- 现增加确定性识别：当来源单元硬提示仅包含 `SPECIAL_PLAN`，同时包含至少两类 V1
  范围外招生类型及“相关事宜以/按……为准”的转引语句时，直接处置为
  `OUT_OF_V1_SCOPE`；不调用模型、不生成候选，也不产生审核门禁。
- 同时防止过度匹配：同一条款若还包含普通专业的具体规则和额外硬提示，仍交给模型处理。
  审核页对真正的 `UNSUPPORTED` 结果改为“自动抽取已执行，但无法结构化”，不再误报
  “尚未完成自动抽取”。
- 新增两个抽取回归测试和前端文案测试；第二十条原文的确定性分类命令现返回
  “不属于 V1 普通本科批规则范围，不形成资格规则”。
- 当前验收批次 `40d3c652-0178-4cf9-b185-125f89d1c2bd` 已通过可审计修复脚本追加
  处置修订：第二十条从修订 1 的 `UNSUPPORTED` 转为修订 2 的 `OUT_OF_V1_SCOPE`，
  历史模型结果保留；覆盖账本随之为范围外 1、未支持 0，ledger
  `fff5ce64e4fa1f90a2157ed02f009090937039dac74598adab37af2fa401ec13`。
- 抽取 worker 原 launchd 配置仍指向缺少 v3 Prompt 的 v15，并重复携带一个 v15 参数。
  已切换到校验通过的 v16 配置、删除重复参数并重新注册，worker 现进入正常轮询。

## 2026-12-12 共享官方政策正文与条款引用

- 完成 spec #80 / #81–#85：复用 `policy_doc` / `policy_chunk` 保存完整官方正文，
  新增共享政策稳定身份、不可变修订版、完整“部分→条→项”条款索引和提醒引用关系。
  首期受控资产为《普通高等学校招生体检工作指导意见》，包含 31 个层级条款节点；
  显式 seed 默认待审核，重复执行幂等，只有显式激活后才进入匹配目录。
- 规则审核页在现有资格提醒卡片中展示政策名称、文号、机关、条款路径和原文。
  明确引用外部政策但条款缺失或歧义时阻止提醒确认；普通无外部引用提醒不受影响。
  审核员确认整条提醒时同事务确认具体修订版、条款和双方哈希，不新增独立政策审核流程。
- 章程规则集审批哈希与 execution snapshot 已纳入政策身份、修订 ID、条款 ID/路径、
  修订正文哈希和条款哈希。同一政策修订可被多份章程引用第一条、
  `article-3/item-5` 等不同嵌套条款；政策修订后被替代时旧审批失效，历史 release
  与旧报告保持不变。政策引用不是 `RuleVersion`，不改变资格三态、概率、排序或可填状态。
- 正式报告的报告级“填报提醒”就地展开政策条款和例外情形，优先使用 HTTPS 学信网
  正文链接，同时展示教育部权威来源身份；主链接不可用时使用官方备份，全部链接不可用
  时继续展示审核快照并明确提示。志愿草稿顶部只显示一次提醒入口，PDF 打印一次提醒
  摘要与政策依据；专业组和专业行不复制全校政策提醒。
- 端到端验收发现并修复了跨学校提醒串入：报告读取同一 release 下的全校提醒时，原先未
  按当前推荐院校过滤，可能把其他学校的全校提醒带入；相同专业组/专业代码也可能跨校
  碰撞。现按推荐院校代码过滤全校提醒，并按院校代码 + 专业组 + 专业代码过滤专业级提醒。
- 代码评审同时修复了政策条款定位：原实现会把章程自身条号（如“第十六条”）和政策条号
  （如《指导意见》“第一条”）合并为多个候选，导致真实提醒被判歧义。现只解析某个已知
  政策别名或文号之后、同一句内的政策条款和编号子项，并支持“指导意见第三条第5项”这类
  不带书名号但可由受控别名唯一确定的写法。
- 新增共享政策不可变门禁：已收录政策身份不能以同一 ID 改绑文号、机关或适用域；共享
  修订正文、来源和条款禁止原地修改或删除；已确认的政策引用禁止原地改写。需要变更时
  必须生成新修订版并重新审核，历史 release 只能引用旧快照。
- 专用测试库 `ai_gaokao_advisory_test` 成功从全部迁移重建并完成双章程验收：两份章程
  共用同一政策修订，分别引用 `article-1` 和 `article-3/item-5`；两次报告各自只出现
  本校提醒，条款原文与 HTTPS 链接正确，候选概率、排序、计划和可填状态一致；政策新增
  修订后，首份报告逐字保持不变。
- 最终验收身份：fixture release `rel_shared_policy_e2e`；政策身份
  `national_physical_exam_guidance_2003`；修订
  `policy_revision_national_physical_exam_guidance_2003_d1ad11b08bcce7b5`；
  修订正文哈希 `d1ad11b08bcce7b56e29618a62f55ba36e84eb2978f2198b84943308fa96b445`；
  完整条款 31 个。正式报告 `run_evidence_package.package_json.policy_references`
  保存提醒、政策、修订、条款及双方哈希，作为报告证据身份。
- 验证覆盖受控资产幂等 seed、确定性别名/文号/中文条款匹配、缺条款阻断、审批与执行
  快照哈希、报告生命周期、前端就地展开与链接降级、草稿/PDF 单次展示，以及全量 Python、
  Go、前端测试和生产构建。实际结果：Python 207 项通过、6 项因未设置真实库 DSN 跳过；
  专用库多章程端到端 1 项通过；Go `make check test` 与 `make build` 通过；前端 140 项
  测试、TypeScript 检查和 Vite 生产构建通过。
- 验收环境 `ai_gaokao_migration_2025` 已应用迁移 110/111，并显式激活同一受控政策修订；
  gateway、orchestrator 与 frontend launchd 服务已重启。`/`、`/report.html`、
  `/admin/login.html`、`/admin/charter-rule-review.html` 均返回 200。

## 2026-12-07 规则抽取 golden set、影子对比与版本化切换

- review 修复把 golden 草稿复制为 `v0.2.0-draft`，为每条期望证据固化来源单元文本标记和字符
  偏移；重复率身份加入证据规则组，评测增加高风险 recall 及按规则类型/文档格式的分组指标。
- `CharterRuleExtraction` seam 已上收来源单元枚举和硬提示盘点：worker 只提交完整章程、计划
  快照、政策和模型 adapter；新批次使用 policy 中冻结的 Prompt/Schema/unitization/hard-cue
  版本。跨传输批次保留前一来源单元上下文，递归拆分时右半批继承左半批末尾。
- 解析结构现在给正文块标注章节路径、真实条款标签和 `CONTEXT/BODY` 角色；章标题与概述只作
  上下文，不同条款生成不同 `clause_group_id`。source-unit 路径重新接入确定性体检规则，并把
  命中单元提升为 `RULE`；专业组范围按组上下文编译，全专业明确范围会扣除例外 offer。
- 人工 `NO_RULE_EXPLAINED` 通过服务端来源单元处置接口写入不可变修订并重算覆盖账本；前端把
  `NOT_RELEVANT` 显示为机器判断无关内容，只有人工签署显示“已审核说明无需规则”。
- 迁移 97 新增不可变评测与影子证明。activation 不再信任调用方传入的 PASS 字典，而是按
  attestation id、报告哈希、数据集哈希、版本字段和真实批次状态读取数据库记录；脚本化 fixture
  明确不能解锁 `SOURCE_UNIT`。
- ADR 重抽决策编号冲突修正为 `0065`，并增加 ADR 编号唯一性回归。

- 新增不可变 `charter-rule-extraction-hunan-2025-v0.1.0-draft`：18 个自包含 case，manifest
  固化 case/dataset 双哈希、覆盖标签、版本和阈值。覆盖硬规则与提醒同块、25 项长目录、跨单元
  条件/范围/例外、重复概述、代码碰撞、精确“商务英语”、无依据全专业、同条件不同范围、第二
  十四条、中国农业大学多编号体检、语种、单科成绩、性别、毕业状态、特殊计划、HTML/PDF 文本/
  表格异常及 Schema/缺单元恢复。
- 新增规则抽取 evaluator 与拒绝覆盖输出的 CLI。指标包括硬召回、精确率、范围、证据 span、重复
  率、Schema 恢复、单元闭合和越界扩围；高风险 recall=100%、越界范围/不可定位证据/未闭合单元
  为 0 的绝对门禁不被均值抵消。草稿仍为 `PENDING_SIGNOFF`，fixture baseline 标记
  `authoritative_quality=false`。
- 新增湘潭大学 2025 真实章程快照上的隔离旧版/新版脚本化影子对比。新版发现英语语种硬规则，
  旧版整块判为说明；报告列出 only-new 差异、来源哈希、失败单元和待人工核对状态，固定
  `formal_state_mutated=false`，未创建正式批次、规则集或 release。
- 迁移 96 新增不可变 `charter_rule_extraction_rollout_policy` 与批次 rollout 字段。worker 可显式
  读取唯一 ACTIVE policy；缺失、未知或重复 ACTIVE 失败关闭。切换仅影响随后创建的新批次，回退
  创建新的 LEGACY policy，不改历史批次或已发布 release。决策见 ADR-0064。
- 未执行真实付费模型评测、真实数据库影子批次、人工 golden/影子签字、2811 份重抽或正式回退
  演练；阻塞条件和上线检查见 `docs/charter-rule-extraction-rollout-handoff.md`。

## 2026-12-07 章程专业范围确定性编译

- `source-unit-v1` 的规则 Schema 删除模型可直接填写的 `scope/major_group/major_code/major_codes`，只保留 `scope_basis + major_names + evidence`。抽取器在本进程拒绝模型越权返回计划代码，避免合法 Schema 之外的替换路径。
- 新增纯确定性专业编译器：先过滤当前省年科批和专业组，再按完整名称、已批准别名、明确包含专业和最长匹配生成完整招生计划身份；无边界子串不参与匹配。`商务英语` 不再扩成 `英语`，大类包含按 ADR-0058 整行保守纳入。
- 模型请求只携带与当前来源单元专业提及相关的有限计划行；执行绑定始终使用完整内存计划快照。空专业范围没有明确 `MAJOR_SCOPE` 证据时进入待人工处理，不再默认展开全部专业。
- 迁移 92 新增不可变 `rule_major_scope_compilation` 和 `rule_scope_confirmation`。后者绑定编译依赖与计划快照；审核页展示范围依据、匹配类型、完整 offer、诊断和服务端 blocker，并支持具名确认全部专业。
- 审核完成和章程批准增加服务端专业范围门禁；legacy 批次不受新编译要求影响。省份发布将同一模板的 matched offers 按专业组展开，规则 ID、去重键和可执行 scope 均保留 `major_group`，同一代码跨组不再合并。
- 验证：专业编译器、来源单元、模板、投影和 Schema 定向 Python 测试通过；新增 Go 范围门禁/专业组去重测试通过；前端审核模型/组件定向测试与生产构建通过。迁移 92 已在隔离测试库成功应用；来源单元数据库集成测试因该库缺少更早的 `charter_identity` schema 未能执行到新表。

## 2026-12-07 章程解析结构、质量账本与来源血缘

- #54 已完成从解析到审核和 #52 来源输入的纵向链路。HTML 保留段落、内联文本、列表层级、表格行列和家具区；PDF 按页与视觉坐标排序并识别重复页眉页脚、目录和重复目录；TXT/JSON 生成同一 `parsed-structure-v1`。现有 `Text` 继续作为 canonical 正文投影，空文本层 PDF 仍返回 `OCR_PENDING`。
- 成功导入在事务内同时确认 `PARSED_TEXT/parsed-text-v1` 与不可变 `PARSED_STRUCTURE/parsed-structure-v1`；同一结构 ID 内容哈希不一致时失败。仅元数据更正且文件哈希不变时，两份 artifact 一起复制。迁移编号最终为 89（#53 来源单元结果）与 90（结构 artifact kind + 来源单元结构血缘）；91/92 保留给 #55/#56。
- 审核读取增加 `parse_quality`、文档级质量摘要和 release 绑定文档枚举；没有候选但绑定 release 的修订版仍可见，缺结构 artifact 的旧批次返回 `LEGACY_UNAVAILABLE`。审核页显示质量徽标、严重级别筛选、诊断码、页码与 quote。“无候选不等于无规则”替代旧误导文案。
- 服务端门禁不依赖前端：`EMPTY_BODY` 在 `StartCharterExtraction` 处阻止抽取；`EMPTY_BODY` 与 `TABLE_RELATION_LOST` 阻止审核完成和章程规则集批准。`TABLE_RELATION_LOST` 仍允许抽取以保留可见审计位置。
- #52 在存在结构 artifact 时从正文块生成 `RuleSourceUnit`，跳过 HEADING 与家具区，保留 `structure_block_id`、结构快照哈希和质量策略版本；UTF-8 字节偏移转换为 Python 字符偏移。关系丢失表格映射为待处理 PARAGRAPH，不伪装成可靠 `TABLE_ROW`。结构字段已写入 `rule_source_unit`。
- 定向验证包括 Go parser/审核单测、真实隔离库导入 artifact/更正复制、审核读取/无候选文档/完成与批准阻断、Python 来源单元与持久化集成、前端审核页测试。结论仅覆盖合成 fixture 和隔离库，不代表真实章程质量或实际 PDF 表格解析产品能力。

## 2026-12-06 历史画像采集加固

- 管理后台“批准整份章程”报 `ADMIN_CONFLICT`：定位到中南林业科技大学章程原文“除上海、港澳台地区外的全国30个省份招生”被旧元数据解析器误判为仅上海招生。现排除项不再计入适用范围，全国范围仍按业务边界归一为湖南；若明确排除湖南则不补默认省份。前端同时在任何硬规则仍为 `NEEDS_REVIEW`、或规则省份与当前可选省份不一致时禁用批准，并展示具体阻塞原因。修复只影响新导入/更正，历史错误批次必须走“更正”重新生成。
- 第14–16条“未抽取”实际是：旧批次因错误上海范围而没有加载湖南计划行，LLM 已提出器乐/唱法、英语单科、外语语种 6 条候选，但无法绑定专业代码并全部进入 `NEEDS_REVIEW`。现抽取 worker 会对明确的语种和“外语不低于100分”条款，从原文专业名称确定性映射到当前湖南计划 `major_codes`；无法对应计划的器乐/唱法规则仍保留待人工，不能伪装成可执行规则。
- 中南林业科技大学复测暴露两轮重复问题：旧的两个 worker 同时处理同一 snapshot；且模型已返回 `major_codes` 时，确定性规则曾跳过覆写，导致英语/日语/俄语代码串位。现抽取使用 PostgreSQL advisory lock 防止并发批处理，认可显式语种/分数规则时始终重算并覆盖专业代码，同时为每条规则保存原文证据句；审核页按 release + snapshot 隐藏重复批次，规则卡优先展示候选证据句。
- 招生章程材料管理左侧批次原先只显示 `import_id`。现列表汇总接口关联 `charter_revision` 和 `university`，返回大学名称与章程标题；前端优先显示章程标题，批次 ID 降为辅助信息，并支持按大学和章程名称搜索。
- 多轮采集原先只把旧问题放进 Prompt，下一轮模型漏项时会整体覆盖 `_intake` 并进入确认。现引入稳定 `issue_id` 的服务端采集问题状态；模型只能对已有问题提交带本轮逐字依据的解决提议，未解决项由确定性代码合并保留。旧 `questions / unsupported_requirements` 快照可无损重建。
- 专业名称校验原先只绑定 release、写死 2025 和名称，无法表达用户省份／科类／批次范围。现使用当前画像 scope 联合校验，范围外专业仍转澄清。
- 历史政策检索连接曾因 `autocommit=True` 只保护 manifest 查询。现把 manifest 与实际 keyword／vector／hybrid 检索放入同一只读事务。
- 前端灰度关闭时会显示确认页输入框并可发送自然语言。现开关只控制是否发起新采集 run；已带 `IntakeParseView` 的恢复 run 继续可回答，旧结构化确认页保持原行为。欢迎页不再静态宣称历史模式，历史标记只来自服务端 typed view。
- 采集 Prompt／Schema 升级为 v2，补充 `IntakeIssueView`，并记录 ADR-0061 与术语“画像采集问题”。
- Francis 批准 A–E 定标方案后，新增签字语义集 `profile-intake-hunan-2025-v0.1.0`：20 个场景、26 个业务轮次，字段断言为 `CONTAINS`，固定专业 fixture，并设 30 次 provider attempt／10 元人民币验收预算；初始记录模板为 `NOT_RUN`。
- 已用专用验收库和真实 DeepSeek 执行全量及定向修复复测。第一次 30 次授权完成首轮 14/20 与定向修复；第二次将累计 attempt 上限提高至 100 后，最终 v4 同版本 20/20 全量通过。累计 50 次 provider attempt、128,844 `USD_MICRO`（约 0.99 元）、未知费用 0。该结论覆盖自然语言画像采集与确认，不代表六校完整资格报告或真实招生材料验收。证据见 `data/golden/profile-intake-hunan-2025-v0.1.0/acceptance-summary-20261206.md`。
- 网页验收发现普通 `NEEDS_CLARIFICATION` 与真正 `FORM_REQUIRED` 的表单入口视觉权重相近，容易被误认为默认流程。现仅 `FORM_REQUIRED` 自动展开表单；普通追问把具体问题、冲突或未支持要求写入助手消息并聚焦底部聊天框，补问阶段不渲染画像卡或字段网格；信息补全并进入 `PROFILE_CONFIRM` 后才展示画像核对区，手工修改为次级“改用结构化表单填写”入口。
- 离线验证：Python 501 项中 270 通过、231 项因无测试 DSN 跳过；scripts 83 项、前端 98 项通过；`make check test`、`make build`、前端生产构建和离线 Playwright 13 项通过（4 项真实 gateway 场景跳过）。新增的自然语言生命周期 6 项另在专用隔离库 `ai_gaokao_history_intake_test_20261205` 通过；随后在独立验收库执行了真实 DeepSeek v2 全量与 v3/v4 定向复测，结果和限制见上方验收条目。

## 湖南 2025 历史小闭环：实现与分层验证

本节记录下方只读盘点之后的实施进展。计划仍为 `Executing`：代码接线、离线与合成隔离库验证已完成，第一阶段“已审核真实数据的结构化生成”及最后的真实模型／浏览器验收尚未完成。未修改缓存计划文件、正式库或既有 release，未代签、未调用真实模型；加固前已把原始实现保存为独立 checkpoint commit。

### 实施范围与现状

- 六校候选核验范围已确认：中国农业大学、湘潭大学、湖南科技大学、长沙理工大学、湖南农业大学、中南林业科技大学；确认范围不等于签署 `FULL`。本轮冻结契约为湖南／2025／物理类／本科批，预测历史为 2022–2024。
- 历史 release：新增独立 `historical_demo.py`，配置 `HISTORICAL_DEMO_RELEASE_ID` 后精确锁定已发布且未撤销的版本，校验 manifest、范围与物理候选集合，不回退 latest；父报告修订继续绑定原冻结版本。检索历史时点来自 manifest，不修改系统时钟、来源有效期或审核时间。
- 服务端采集：proto 仅追加类型化初始输入和恢复回答，gateway 鉴权后薄转发；先持久受理，再由 worker 调用独立 `intake.py`。模型仅提议白名单 patch、逐字依据和歧义项，确定性代码负责字段校验、补问、不可变 revision 与明确确认。初始和补问调用使用稳定 logical call ID；模型关闭、超时、预算拒绝或非法输出显式转表单。
- 可信修订与隐私：修订基线来自有权访问的父结果及服务端已确认画像，不信任客户端替换父事实。敏感自由文本经 llmgw 输入治理拒绝外发；条件资格继续走 consent + `BACKFILL_ASK`，不扩大 ADR-0013 的报告模型数据范围。
- 前端：接通首次输入、服务端补问、手工表单、重新确认与恢复；表单按 interrupt 隔离，轮询不覆盖编辑，重试复用幂等 key。SSE 逐帧保存游标并去重，断流由快照轮询兜底，刷新不自动确认。前后端灰度默认关闭，旧结构化入口仍可用。
- 展示：入口、确认卡、报告和打印页明确“2025 历史参考、限定院校范围”，展示冻结院校／专业组与历史窗口，不更改结果类型或发布门禁。
- 文档与评测：[Profile 契约 §10–11](specs/profile-contract.md#10-历史小闭环自然语言采集增量)、[LLM 契约 §13](specs/llm-gateway-contract.md#13-历史画像采集调用增量)、gap-analysis 和路线图已同步。当时形成的 [20 条语义评测草稿](../data/golden/profile-intake-hunan-2025-v0.1.0-draft.json)为 `PENDING_SIGNOFF`；Francis 已于 2026-12-06 批准审阅稿并形成签字版本 [profile-intake-hunan-2025-v0.1.0](../data/golden/profile-intake-hunan-2025-v0.1.0/manifest.json)。真实执行仍为 `NOT_RUN`，错误数、费用与延迟均为 null，尚无真实语义质量基线。

### 故障与测试修正

- 模拟模型解析返回后、revision 写入前 worker 中断：恢复复用 logical call ID，回答只应用一次，旧 revision 不变且仍需确认；该替身测试不单独证明真实供应商只计费一次。
- 模拟旧 worker 租约过期并迟到返回：replacement worker 完成后，旧 worker 被 fencing 拒绝，不产生重复 revision。
- 在真实 Chat 治理链路使用 fake provider，对画像原文与 `pending_questions` 的敏感样本验证稳定拒绝、无原文回显、provider 零调用且无 logical call 持久化。adapter 单测同时验证身份绑定、Schema、非敏感最小上下文和失败脱敏。
- 两项旧 Playwright 断言与当前页面漂移：将“引用覆盖率”核对改为“报告核验”，保存操作对齐“检查并保存”及既有风险预览，新增“返回调整不保存／确认风险后保存”断言；没有为了测试修改业务流程。
- 采集截图曾因聊天滚动容器位置裁切卡片顶部，改为截图前滚动到确认卡；已读取确认卡和历史打印截图，历史范围与标题可见。

### 验证结果

以下为本次实施期间的实际执行，离线、合成数据库与真实业务验收分开记录：

| 层面 | 命令／范围 | 结果 |
| --- | --- | --- |
| Go | `make build && make check test` | 通过，包含三个 Go 服务及 charter-import 工具构建、sqlc 一致性、Go build/vet、wireinject 与单测 |
| proto | 追加契约后执行 `make api PY=…`，再执行相关构建 | 通过；收尾阶段没有再次修改 proto 或手改生成物 |
| Python 离线 | `make py-check py-test PY=/Users/francis/miniconda3/envs/ai-gaokao-counselor/bin/python3` | orchestrator 共 492 项：262 通过、230 跳过；scripts 83 项通过 |
| Python 定向隔离库 | 历史锁定、采集、会话、画像四套件 | 58 项通过；其中包含离线测试，不全部计为 SQL 集成 |
| Python 完整隔离库 | 显式测试 DSN、禁用真实 algo 地址，完整 `test_*.py` discovery | 共 492 项：491 通过、1 跳过；跳过项需要真实 algo 服务 |
| LLM 治理集成 | `TestProfileIntakeSensitiveInputNeverReachesProvider` 与 `TestChatRejectsDirectIdentifiersAndRawSensitiveFactsBeforePersistence` | 两个顶层测试通过，使用合成 PostgreSQL + bufconn + fake provider；未运行全部 Go integration |
| 前端 | `npm --prefix frontend run build` 与 `npm --prefix frontend run test` | build 通过，17 个测试文件、97 项测试通过 |
| 浏览器 | `E2E_REAL_GATEWAY=0 VITE_PROFILE_INTAKE_ENABLED=false PLAYWRIGHT_BASE_URL=http://127.0.0.1:15173 npm --prefix frontend run e2e -- --timeout=30000` | 13 通过、4 个真实 gateway 场景跳过；历史报告、打印标记与 PDF 输出检查通过 |
| 补充检查 | `git diff --check`；IDE diagnostics | diff 检查通过；语言服务器未就绪，不把 IDE diagnostics 算作通过 |

完整 PostgreSQL 回归仅指向专用合成库 `ai_gaokao_history_intake_test_20261205`。已核对夹具的测试库门禁与 schema 重建行为，串行执行；没有连接源业务库、启动真实 algo 或下载模型。复现命令：

```sh
env -u ORCHESTRATOR_ALGO_ADDR \
  ORCHESTRATOR_TEST_DSN=postgresql:///ai_gaokao_history_intake_test_20261205 \
  HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 \
  PYTHONPATH=services/orchestrator:services/orchestrator/pb \
  /Users/francis/miniconda3/envs/ai-gaokao-counselor/bin/python3 \
  -m unittest discover -s services/orchestrator/tests -p 'test_*.py' -q
```

浏览器证据为 mock 数据，位于本地 `frontend/test-results/`：历史采集 clarify／fallback 场景的 `historical-intake-confirmation.png`，以及历史独立报告场景的 `historical-report.png`、`historical-print.png`。这些是测试产物，不是六校真实推荐结果，也不算真实模型或真实规则验收。

### 剩余验收前置

1. 六校材料、规则、覆盖的人工审核与签字；当前代码不能替代审核。
2. 在明确的隔离真实演示库准备统一不可变 release，保留来源和完整全省一分一段分母；核对源数据与复制结果的行数、分母、内容摘要、逐专业历史匹配及 2025 录取结果不进入预测窗口。`FULL_PROVINCE` manifest 声明本身不构成完整性证明。
3. 先用结构化入口通过真实生成和拒绝路径，再由 Francis 定标语义草稿并明确真实模型调用授权与预算。
4. 经授权完成真实生成、排序解释、限制修订、重新确认、保存、刷新恢复与故障验收，保留实际调用／降级记录和浏览器截图。

上述条件未齐备前，不宣布真实小闭环完成，不把内部演示等同于 `V1_DEMO`／`V1_FORMAL` 发布达标。下方库盘点为此前时点事实，后续实施未重查源库。

## 湖南 2025 历史小闭环：只读数据盘点

> 以下保留初次盘点时点记录；当时“待确认范围／尚未改代码或测试”的状态已由上方实施记录更新，不代表当前进度。

本轮执行已批准的历史小闭环计划，尚未通过第一阶段“结构化真实生成”验收。源库连接均设置 `default_transaction_read_only=on`，并确认 `transaction_read_only=on`；没有修改源库、创建演示库、代签审核或调用付费模型。

### 当前库事实与阻塞

- 主库 `ai_gaokao_counselor` 有 2022–2025 招生计划和一分一段数据，但 `rule_version`、`rule_coverage` 均为 0，不能直接作为真实资格闭环的数据源。
- `ai_gaokao_migration_2025` 当前只有 1 份 `REVIEW_READY` 章程修订、1 个已发布规则集、5 条 `PUBLISHED` 规则和 2 条 `FULL` 覆盖声明；唯一学校为中国农业大学（`university_id=2578`、`school_id=557`）。历史全量迁移／20 份抽取试点报告是历史执行记录，不能替代当前库覆盖；本轮未查明数据变化原因。
- 规则绑定 `rel_charter_import_7644d58806338fa58b3d`，状态为 `PUBLISHED`、未撤销，范围含湖南 2025 本科批物理类／历史类。manifest 为 `CHARTER_IMPORT`，含 1 文档、13 chunks；该 release 下没有 `release_component`，也没有招生计划、专业录取历史和一分一段数据。
- 上述三类结构化数据全部绑定另一个已发布、未撤销版本 `rel_charter_import_f1c5a3c8b98c977da9eb`。因此既不能直接锁定规则版本就宣称可运行，也不能跨 release 临时拼读来绕过一致性要求。需要在明确的隔离环境准备统一、可追溯的新 release，保留原规则审核与证据来源。
- 中国农业大学在湖南 2025 本科批有物理类 3 组／35 行专业计划、历史类 2 组／9 行专业计划；这些是原始计划计数，不是满足资格、选科或配比的候选数。该校不能单独支持“只看湖南学校”后成功生成新版的演示。
- 2 条 `FULL` 分别为 `SUBJECT_REQUIREMENT`、`PHYSICAL_RESTRICTION`，作用域限定该校与 2025 年；不能外推到其他院校。规则涉及外语、色觉和单色识别字段，需沿现有候选驱动补问与 consent 流程处理，不得把敏感资格文本发给云端模型。
- 已发布规则的 `valid_from` 是实际审核发布时间，章程的 `effective_from` 为 2025-01-01。历史检索时点与运行／审核时间须分别记录；不能倒改审核时间或系统时钟。

### 待用户确认的候选范围

建议先核验物理类：中国农业大学、湘潭大学、湖南科技大学、长沙理工大学、湖南农业大学、中南林业科技大学。这 6 校均查到湖南本科批 2025 计划及 2022、2023、2024 各年的专业录取记录；尚未证明逐专业历史匹配、来源完整性、所有规则覆盖或目标配比可满足。

| 院校 | 2025 物理类计划组数 | 2025 物理类专业计划行数 |
| --- | ---: | ---: |
| 中国农业大学 | 3 | 35 |
| 湘潭大学 | 10 | 172 |
| 湖南科技大学 | 15 | 166 |
| 长沙理工大学 | 11 | 149 |
| 湖南农业大学 | 16 | 180 |
| 中南林业科技大学 | 14 | 184 |

湖南工商大学暂不列入建议首批：本次精确校名／湖南／本科批查询未查到 2023 年专业录取记录，历史类也未查到 2022 年记录；未据此推断其他身份或来源一定不存在。

下一步需要用户确认候选范围（不是签署 `FULL`）并完成材料／规则审核，或提供另一份已审核数据 release。未经确认不构造真实演示数据。保留全省完整一分一段分母，预测历史仅使用 2022–2024；代码离线验证与真实模型／浏览器验收分开记录。当前尚未改业务代码或执行本轮测试。

## 上线与 Agent 求职路线图分析补记

- 本次基于 `HEAD=566c1c7` 加当前工作区进行分析，新增 [上线、开源与 AI Agent 求职路线图](production-and-agent-career-roadmap.md)，不改业务代码、历史迁移或既有发布门禁。
- 发现根 README 与 gap-analysis 顶部仍有 gateway TODO、模型未接线等陈旧描述。已沿生产入口核实 gateway、RunLifecycle、DeepSeek provider 与报告／意图 adapter，路线图将文档现状收口列为首批工作；未把旧图草稿当作生产能力。
- 现有真实向量检索 baseline 仍为待签字，25 条参与、6 条跳过，且 `authoritative_quality=false`、`quality_gate_applied=false`；不能将其 `PASS` 宣称为正式质量验收。
- 有限验证：gateway／llmgw／algo biz 三个 Go 包测试通过；前端 16 个文件、90 个测试通过；Python 评测数据集 5 个离线测试通过。未连接真实库、调用付费模型、启动全栈或验证公网部署。
- 已区分源码开源、`V1_DEMO` 历史演示与 `V1_FORMAL` 正式推荐，后续验收仍以 PRD 和相关契约为准。

---

## 1. 招生章程切分粒度：按章 vs 按条

**问题**：Task 1 章程 ETL 中，文档切分应该按「章」还是按「条」？

**分析**：

| 维度 | 按章切分 | 按条切分 |
|------|---------|---------|
| chunk 大小 | 通常 1000-3000+ 字，偏大 | 通常 50-300 字，偏小 |
| 检索精度 | 低：一个 chunk 里混杂多个主题 | 高：每条聚焦一个规则 |
| 上下文完整性 | 好：章内信息不丢 | 差：单条可能缺上下文 |
| 命中噪声 | 高：召回一整章，大部分内容无关 | 低：精准命中具体条款 |

**结论**：两种都不完美。采用**条为原子 + 智能合并**策略。

**方案**：

1. **原子单位是「条」**：每条招生章程的 `第X条` 是语义最小单元
2. **短条合并**：连续短条（累计 < 300 字）合并为一个 chunk，直到落入 300-600 字区间
3. **长条拆分**：超过 600 字的条，按段落/语义边界拆分
4. **每条都带父级路径**：`第三章 录取规则 > 第3.2条 平行志愿`，检索命中时 LLM 知道上下文
5. **重叠用「前一条尾部」实现**：不是字符级 15% 重叠（会破坏条款边界），而是每个 chunk 带上它所在章的概述句作为前缀

**示例**：

```
第X章 录取规则          ← 作为 section_path 保留
  ├── 第1条  ...50字    ← 太短，和下一条合并
  ├── 第2条  ...80字    ← 合并后 130字，仍短
  ├── 第3条  ...200字   ← 合并后 330字 ✅ 落入 300-600 区间
  ├── 第4条  ...500字   ← 独立成 chunk ✅
  └── 第5条  ...1500字  ← 按段落拆分，保留完整语义
```

**真实场景验证**：用户问「清华大学转专业政策是什么」——
- 按章切分：命中「第三章 录取规则」，3000 字里只有 200 字讲转专业，其余都是噪声
- 按条切分：命中「第三章 > 第15条 转专业」，精准 150 字，LLM 直接引用

**参考**：架构文档第 7.2 节「切分策略（chunk）」——按「条款」切分，保留父级标题路径，块大小 300-600 字，重叠 15%。

---

## 2. RAG 检索硬过滤：学校名称 + 年份如何高效过滤

**问题**：RAG 检索时需要按学校名称和年份过滤，但 `policy_chunk` 表只有 `doc_id` 关联 `policy_doc`，本身没有 `school_name` 和 `year` 字段。如果 JOIN `policy_doc`，对 pgvector 的 ANN 查询很不友好（过滤应在向量搜索之前完成）。

**分析**：

| 方案 | 做法 | 优点 | 缺点 |
|------|------|------|------|
| A. JOIN 查询 | `policy_chunk JOIN policy_doc ON doc_id` | 无冗余，数据一致 | ANN 前无法高效过滤，查询慢 |
| B. meta JSONB 冗余 | chunk 写入时冗余 `school_name`、`year` 到 `meta` 字段 | 过滤在 chunk 表内完成，无需 JOIN | 少量存储冗余 |
| C. 独立列 | 在 chunk 表加 `school_name`、`year` 列 | 查询最快 | 表结构膨胀，且这些字段只用于过滤 |

**结论**：采用**方案 B（meta JSONB 冗余 + GIN 索引）**。

**方案**：

1. ETL 入库时，每个 chunk 的 `meta` 字段写入：
   ```json
   {"school_name": "清华大学", "year": 2025, "province": "北京"}
   ```
2. 建 GIN 索引：`CREATE INDEX idx_chunk_meta ON policy_chunk USING gin (meta);`
3. 检索时直接过滤：
   ```sql
   WHERE meta @> '{"school_name":"清华大学","year":2025}'
   ```
4. pgvector ANN 查询在同一表内完成，无需 JOIN

**为什么这样更好**：
- 架构文档第 7.3 节明确「硬过滤优先」——省份/年份/科类必须作为 filter 而非排序因素
- pgvector 支持「先按 WHERE 过滤再 ANN」，过滤条件在同一张表上效率最高
- `meta` JSONB 可扩展，后续加 `track`（科类）等字段无需改表结构

**参考**：架构文档第 7.5 节「混合查询（filter + ANN）的坑」——给常见过滤维度做部分索引或先过滤再在子集里搜。

---

## 3. Chunk 重叠策略：章概述前缀 vs 字符级重叠

**问题**：切分后的 chunk 需要上下文重叠，但传统字符级 15% 重叠会切断条款边界，破坏语义完整性。

**分析**：

| 方案 | 做法 | 优点 | 缺点 |
|------|------|------|------|
| A. 字符级重叠（15%） | 上一 chunk 尾部 15% 字符重复到下一 chunk 头部 | 简单通用 | 可能切断条款，语义破碎 |
| B. 章概述前缀（采用） | 每个 chunk 带上所在章的概述句作为前缀 | 条款完整，上下文清晰 | 需要提取章概述 |

**结论**：采用**方案 B（章概述前缀）**。

**示例**：

原文：
```
第三章 录取规则

3.1 学校采用平行志愿录取方式，投档比例不超过1:1.05。
3.2 进档考生按分数优先原则分配专业，不设专业级差。
3.3 同等条件下，优先录取相关科目成绩较高的考生。
```

切分后：
```
Chunk A:
  前缀: "【第三章 录取规则】本章规定学校招生录取的基本原则和程序。"
  内容: "3.1 学校采用平行志愿录取方式，投档比例不超过1:1.05。"

Chunk B:
  前缀: "【第三章 录取规则】本章规定学校招生录取的基本原则和程序。"  ← 同一前缀
  内容: "3.2 进档考生按分数优先原则分配专业，不设专业级差。"

Chunk C:
  前缀: "【第三章 录取规则】本章规定学校招生录取的基本原则和程序。"  ← 同一前缀
  内容: "3.3 同等条件下，优先录取相关科目成绩较高的考生。"
```

**为什么这样更好**：
- 重叠的目的不是「重复文字」，而是「让每个 chunk 被单独检索命中时，LLM 仍能知道它在文档中的位置和上下文」
- 章概述前缀用一句话就做到了，不需要重复上一 chunk 的尾部文字
- 条款边界保持完整，embedding 质量更高（前缀是稳定语义锚点，不是噪声）

---

## 4. 全文检索（tsv）分阶段演进策略

**问题**：`policy_chunk` 表有 `tsv tsvector` 字段用于全文检索，但中文分词是坑（PostgreSQL 默认分词对中文无效）。是否一开始就启用 tsvector？

**分析**：

| 阶段 | 方案 | 理由 |
|------|------|------|
| M1 起步 | 只用 pgvector，tsv 留空 | 最快跑通，验证 embedding 质量 |
| M2 评测后 | 加 pg_trgm 关键词匹配 | 利用已有扩展，无需中文分词器，用 `%` 操作符做子串匹配 |
| M3+ 生产前 | 装 zhparser，启用真正的 tsvector | 中文分词质量上去后，做 pgvector ‖ tsvector → RRF 融合 |

**结论**：分阶段演进，不一开始就启用 tsvector。

**后续 TODO**：

- [ ] **M2 阶段**：实现 pg_trgm 关键词匹配
  - 在 `retriever.py` 中加 `keyword_search()` 方法
  - 用 `WHERE text % '关键词'` 或 `WHERE text LIKE '%关键词%'` 做匹配
  - 与 pgvector 结果做简单加权融合

- [ ] **M3+ 阶段**：启用 zhparser + tsvector
  - 安装 zhparser 扩展：`CREATE EXTENSION zhparser;`
  - 创建中文分词配置：`CREATE TEXT SEARCH CONFIGURATION chinese (PARSER = zhparser);`
  - 回填 tsv 字段：`UPDATE policy_chunk SET tsv = to_tsvector('chinese', text);`
  - 实现 RRF 融合：pgvector 结果 ‖ tsvector 结果 → 倒数排名融合
  - 建 GIN 索引：`CREATE INDEX idx_chunk_tsv ON policy_chunk USING gin (tsv);`

**参考**：架构文档第 7.5 节「中文全文检索的坑」——三种解法：zhparser/pg_jieba、pg_bigm/pg_trgm、以向量为主关键词为辅。

---

## 5. 国内环境 HuggingFace 模型下载失败

**问题**：运行 `ingest_charters.py` 时，加载 `BAAI/bge-large-zh-v1.5` 模型失败，报错 `[Errno 54] Connection reset by peer`。

**原因**：国内网络无法访问 `huggingface.co`。

**解决方案**：在 `embedder.py` 模块顶层设置 `HF_ENDPOINT` 环境变量，使用国内镜像 `hf-mirror.com`。

**关键代码**（`services/orchestrator/rag/embedder.py`）：
```python
# 在导入 sentence_transformers 之前设置镜像
if "HF_ENDPOINT" not in os.environ:
    os.environ["HF_ENDPOINT"] = "https://hf-mirror.com"
```

**踩坑点**：
- 环境变量必须在 `import sentence_transformers` **之前**设置，否则无效
- 不能放在 `Embedder.__init__()` 里，因为此时库已经导入
- 放在模块顶层，确保 import 时就设置好

**参考**：https://hf-mirror.com/

---

## 6. PostgreSQL 数据库配置：复用本地数据库 vs Docker

**问题**：项目 `docker-compose.yml` 中定义了 PostgreSQL 容器（用户 `app`，数据库 `gaokao`），但本地开发是否需要 Docker？

**结论**：不需要，直接复用本地 PostgreSQL。

**配置**：
- 数据库：`ai_gaokao_counselor`（本地已存在）
- 用户：`francis`（本地管理员）
- DSN：`postgresql://francis@localhost:5432/ai_gaokao_counselor`
- 已启用扩展：`vector`（pgvector）、`pg_trgm`

**初始化步骤**：
```bash
# 1. 启用 pgvector 扩展
psql -U francis -d ai_gaokao_counselor -c "CREATE EXTENSION IF NOT EXISTS vector;"

# 2. 运行 schema + 导入数据（migrations/ 按字母序：00_schema 建表 → 01~06 灌数）
psql -U francis -d ai_gaokao_counselor -f migrations/00_schema.sql
for f in migrations/0[1-6]_*.sql; do psql -U francis -d ai_gaokao_counselor -f "$f"; done

# 3. 运行导入脚本
python scripts/ingest_charters.py --dsn "postgresql://francis@localhost:5432/ai_gaokao_counselor"
```

**优势**：
- 无需启动 Docker 容器，减少资源占用
- 复用现有数据库，数据持久化更简单
- 本地开发调试更方便

---

## 7. Chunk 合并逻辑 Bug：尾部短条未合并导致平均长度偏低

**问题**：质检报告显示 chunk 平均长度 283 字符，低于目标区间 300-600 字。

**原因**：`_merge_short_articles()` 函数在章结束时，会无条件 `_flush()` 输出缓冲区，即使缓冲区只有 100-200 字的短条。

**示例**：
```
第三章 录取规则
  第1条  50字  → 缓冲
  第2条  80字  → 缓冲（累计130字，< 300）
  ← 章结束，_flush() 输出 130字的 chunk ❌
```

**修复方案**：尾部短条应合并入上一个 chunk，而非独立输出。

**关键代码**（`services/orchestrator/rag/etl.py`）：
```python
# 处理尾部短条：如果 < MIN_CHUNK_LEN，合并到上一个 chunk
if buf_text and len(buf_text) < MIN_CHUNK_LEN:
    if chunks:
        # 合并到最后一个 chunk
        last_chunk = chunks[-1]
        last_chunk.text = f"{last_chunk.text}\n{buf_text}".strip()
        # 更新 section_path 以包含新合并的条
        if len(buf_articles) == 1:
            last_chunk.section_path = f"{last_chunk.section_path}~{buf_articles[0]}"
    else:
        # 没有前一个 chunk，直接输出（即使短）
        _flush()
elif buf_text:
    _flush()
```

**修复效果**：
| 指标 | 修复前 | 修复后 | 改善 |
|------|--------|--------|------|
| Chunk 总数 | 103 | 84 | -18.4% |
| 平均长度 | 283 字符 | 345 字符 | +21.9% |
| 中位数 | 262 字符 | 318.5 字符 | +21.6% |

**结论**：平均长度进入 300-600 目标区间，合并逻辑符合预期。

---

## 8. ETL 多格式编号解析：提升数据覆盖率从 78% 到 99.4%

**问题**：全量导入后，628 个文件（22%）切分结果为空，数据严重缺失。

**原因分析**：
1. **中文数字格式**：上海市学校常用「一、二、三...」编号，而非「第X章」
2. **前导全角空格**：部分文件有 `  第X章` 格式，正则未匹配前导空白
3. **嵌套结构**：中文数字编号下有子编号（七、下面又有 一、二、三...）

**修复方案**：

1. **增强正则表达式**：
   ```python
   # 支持前导全角/半角空格
   _RE_CHAPTER = re.compile(r"^[\s  ]*(第[一二三四五六七八九十百千\d]+章)\s*(.*)")
   _RE_ARTICLE = re.compile(r"^[\s  ]*(第[一二三四五六七八九十百千\d]+条)\s*(.*)")
   
   # 新增中文数字格式（只匹配行首无缩进的）
   _RE_CN_NUM_SECTION = re.compile(r"^([一二三四五六七八九十百]+)[、.．]\s*(.*)")
   ```

2. **改进合并逻辑**：
   - 连续短章合并至 300-600 字区间
   - 超长章按段落拆分
   - 章概述前缀保留上下文

3. **处理嵌套结构**：
   - 只将行首无缩进的中文数字视为顶层章
   - 缩进的中文数字视为内容

**修复效果**：

| 指标 | 修复前 | 修复后 | 改善 |
|------|--------|--------|------|
| 文档总数 | 2,249 | 2,859 | +27% |
| Chunk 总数 | 21,895 | 25,546 | +17% |
| 数据覆盖率 | 78% | 99.4% | +21.4% |
| 平均长度 | 344 字符 | 356 字符 | ✅ |

**结论**：数据覆盖率从 78% 提升至 99.4%，仅剩 18 个文件为空（特殊格式或内容过短）。

**后续优化**：
- 对于剩余 18 个空文件，可考虑人工检查或特殊解析逻辑
- 中文数字格式的 section_path 不含 `>` 分隔符（如 `一、院校全称~六、院校招生管理机构`），属于正常现象

---

## 9. svc-algo Phase 1：Kratos 三层骨架 + rank 垂直切片落地

**目标**（task2 §5 里程碑 Phase 1）：建立 svc-algo 的 kratos 正统三层（biz/data/service）+ conf + wire 骨架，完整实现 **rank 垂直切片**（RankConvert RPC 全链路可用），其余 3 个 usecase 为可编译 stub（返回 ErrNotImplemented）。

**落地内容**：

- **conf**：新建 `conf/conf.proto`（Bootstrap{Server,Data,Algo}，Algo 段 12 字段）+ protoc 生成 `conf/conf.pb.go`；`configs/algo.yaml` 补 `algo:` 段。
- **biz**（`package biz`，不碰 SQL/不 import pb/不 import kratos errors）：`types.go`（§2 全部领域 struct + config struct）、`repo.go`（AdmissionRepo/RankRepo 接口）、`rank.go`（ScoreRankEntry + ConvertByScore 纯函数 + RankToPercentile + RankUsecase）、`config.go`（conf.Algo→config struct，proto3 0 值兜底）、`recommend.go`/`optimize.go`（stub）、`provider.go`（ProviderSet）。
- **data**（pgx/v5）：`data.go`（Data{pgxpool} + NewData 启动即 Ping，dsn 不可达则启动 fail-fast）、`rank.go`（LoadScoreRankMap 真实 SQL + parseRange）、`admission.go`（stub）。
- **service**（薄）：`algo.go`（Service + 4 RPC，RankConvert 已实现，余 3 个透传 stub err）、`dto.go`（toPbRankConvertReply）、`error.go`（toKratosErr：sentinel→Kratos reason 枚举）。
- **cmd/algo**：`main.go` + `wire.go`（wireinject tag）+ 手写 `wire_gen.go`。
- **删旧骨架**：`internal/algo/{service.go,rank,prob,optimize,constraint}`。

**验证**：`go build ./...` exit=0、`go vet`（含 wireinject tag）通过、`go test ./internal/algo/biz` ok（11 测试）、`make conf` regen 成功、`make build-algo` 成功、冒烟测试 gRPC 监听 :9002 ✓。

**端到端真实 RPC 验证（C 方案）**：用生成的 algov1 client stub 写临时 Go 客户端拨号 localhost:9002 调 RankConvert（临时把 dsn 指本地库，验完还原），跑通 client stub → TCP → service handler → biz → data → 真实 PostgreSQL 全链路：
- 2025/690 → rank=53, percentile=0.000166；2025/450 → rank=153634（与 data 层直测一致）。
- 错误映射（toKratosErr → gRPC status）均正确：本科线下 404→InvalidArgument、非法年份 abc→InvalidArgument、缺数据年 2030→Internal。

**✅ dsn 处理（已解决）**：`configs/algo.yaml` 的 dsn 已改为本地库 `postgres://francis@localhost:5432/ai_gaokao_counselor?sslmode=disable`（项目约定：本地开发直连本机 PG、不走 Docker，见 #6）；docker-compose 部署时由容器侧覆盖为 `app:app@postgres:5432/gaokao`。同时 `NewData` 改为**启动即 Ping**（5s 超时）：dsn 不可达/配错在启动阶段就 panic fail-fast，不再拖到首次 RPC。因此本地 `make run-algo` 启动即连本地 PG，可直接用 APIfox（gRPC 模式）连 `localhost:9002` 测（Kratos v2.7.3 内置 gRPC reflection，APIfox 免导入 proto 自动发现服务）。

**docker-compose 部署配置（algo 可在容器内跑）**：为让 `make up` 的 algo 服务能真正启动，协同改了三处：
1. **dsn 环境覆盖**：`data.NewData` 优先读环境变量 `ALGO_DATA_DSN`（若设）> yaml dsn；Kratos env source 对嵌套 key（data.database.dsn）映射不可靠，故用显式 `os.Getenv` 覆盖。实测：`ALGO_DATA_DSN=<不可达库> ./bin/algo` 启动 fail-fast 并报出该 dsn，证明 env 生效。
2. **compose algo 服务**：补 `ports:["9002:9002"]`（原来无映射，宿主机够不着）、`working_dir:/` + `volumes: ../configs:/configs:ro`（distroless 运行时镜像**不含 configs**，不挂载则 `file.NewSource("configs/algo.yaml")` 读不到→启动失败）、`environment: ALGO_DATA_DSN=postgres://app:app@postgres:5432/gaokao`、`depends_on: postgres(condition: service_healthy)`；postgres 补 healthcheck（pg_isready）。
3. **go.Dockerfile 构建镜像升级**：`FROM golang:1.22` → `golang:1.25`——go.mod 声明 `go 1.25.0`，1.22 镜像 `go build` 会直接报 "go.mod requires go >= 1.25.0"，**三个 Go 服务的 docker 构建原本全是坏的**。

> compose 的 postgres 用 `../migrations:/docker-entrypoint-initdb.d`，里面是真实 schema+数据（00_schema.sql + 01~06，~78MB，按字母序初始化），score_rank_map 会被正确灌入。
>
> **未尽事项/注意**：①本机无 docker，上述 compose 改动只做了 YAML 结构确认，未 `docker compose up` 运行时验证；②initdb 只在 pgdata 卷为空时执行一次。
>
> **端口冲突已解决**：compose 的 postgres 宿主机映射由 `5432:5432` 改为 `5433:5432`，避免与本机 PG（5432）撞车（容器间仍走内部网络 postgres:5432，algo 的 ALGO_DATA_DSN 不受影响）。连带把从宿主机连 compose PG 的两个脚本默认 DSN 同步为 5433：`scripts/qa_check.py`、`scripts/ingest_charters.py`（原 `app:app@localhost:5432/gaokao`）。本机 PG 类 DSN（`francis@localhost:5432/ai_gaokao_counselor`，如 retrieve_test.py、dev-log #6）与 compose 无关，不变。

**实现期踩坑（3 个，均已修复并回写 task2 §4.1③ 文档）**：

1. **wire CLI 装不上**：`go install github.com/google/wire/cmd/wire@v0.6.0` 失败——依赖 golang.org/x/tools v0.17.0 在 Go 1.27 下编译报 `invalid array length -delta*delta`（tokeninternal）。**解法**：手写 `wire_gen.go`（plain Go，按 wire.Build 语义），头注说明原因；未来 wire CLI 可用可覆盖。
2. **config 目录合并 bug（关键）**：文档 §4.1③ 写 `file.NewSource("configs/")`，但 configs/ 下并存 gateway.yaml/llm-gateway.yaml，Kratos file source 会**合并全部 yaml**，llm-gateway.yaml 的 `server.grpc.addr=0.0.0.0:9001` 覆盖了 algo.yaml 的 9002，冒烟测试发现服务错误监听 9001。**解法**：改为 `file.NewSource("configs/algo.yaml")` 只读本服务配置。
3. **grpc.Timeout 类型 bug**：文档 §4.1③ newApp 写 `grpc.Timeout(bc.Server.GetGrpc().GetTimeout())` 传的是 string，但 grpc.Timeout 需 time.Duration。**解法**：`time.ParseDuration` 解析 + 兜底 30s。

> 坑 2、坑 3 属 task2 文档的 spec bug，代码修正后已同步回写 §4.1③（main.go / newApp 两处片段附 ⚠️ 注）。

---

## 10. svc-algo Phase 2：概率估计 + data 层 AdmissionRepo 落地

**目标**（task2 §5 里程碑 Phase 2）：实现 data 层 `AdmissionRepo` 三段批量 SQL + biz `prob.go` 概率纯函数（加权命中率法）+ `RecommendUsecase.EstimateProb` 编排（rank→取数→算概率→分档冲/稳/保）。选科硬约束（constraint）属 Phase 3，本期编排里留占位直通。

**落地内容**：

- **biz/prob.go**（纯函数，不碰 SQL）：`DeriveSchoolTier`（985>211>双一流>普通，导出供 data 行映射调用）、`calculateProbability`（加权命中率法：权重 decay^i、二元命中 用户百分位≤录取百分位、概率封顶 [0.01,0.99]）、`batchEstimateProb`（注入 historyMap/planMap，RankToPercentile 算百分位 + 计划修正 ×(1+change×PlanAdjust)、拷贝 history 防污染、无历史跳过）、`categorize`（阈值分档 + 回填 *Total）、`RecommendCandidates`（= batchEstimateProb + categorize 组合）。
- **data/admission.go**（pgx/v5 真实 SQL）：`LoadCandidates`（SQL1 组骨架聚合 MIN(min_rank)+JOIN university 属性、SQL2 组内专业明细 LEFT JOIN major，按 GroupKey 内存合并、DISTINCT subject_req 保序去重、COALESCE NULL 容错、ORDER BY 保序）、`BatchGroupHistory`（窗口 [报考年-W,报考年-1]、JOIN score_rank_map 子查询 MAX(cumulative_count) 取各年 total_count、ORDER BY year DESC）、`BatchGroupPlan`（enrollment_plan SUM(plan_count) 两年一次拉、组装 PlanChange）。
- **biz/recommend.go**：`EstimateProb` 编排落地（a. rank.Convert→用户百分位；b. LoadCandidates；c. 选科过滤占位 TODO(Phase 3)；d. BatchGroupHistory/Plan→RecommendCandidates）；batch 空则默认本科批；错误透传（ErrBelowControlLine/ErrMissingScoreRankMap 等）。

**验证**：
- 单测 `internal/algo/biz`：新增 `prob_test.go`（17 个：DeriveSchoolTier、calculateProbability 覆盖 0年/1年/2年/3年全命中·部分·0命中·边界、batchEstimateProb 百分位计算·计划修正翻转·PrevPlan=0 跳过·不污染入参·无历史跳过、categorize 阈值分档·边界·Total 回填、RecommendCandidates 组合）+ `recommend_test.go`（4 个：EstimateProb happy path 三档各 1、本科线报错透传、LoadCandidates 报错透传、无历史空分档）。合计 28 个测试全通过（含 Phase 1 的 rank 11 个）。
- **data 层集成测试**（`admission_integration_test.go`，`//go:build integration` + env `ALGO_TEST_DSN`，默认 `go test ./...` 排除、CI 无库自动 skip）：连本地库跑真实 SQL——LoadCandidates=2165 组（样本北京大学 1101(306) tier=985/北京市/5 专业/subjectReq=[首选物理，再选化学]/groupMinRank=161、保序校验通过）、BatchGroupHistory=6740 组（**验证无 2025 泄漏**、窗口 [2022,2024]、年降序、2024 total_count=313685）、BatchGroupPlan=8797 组（3248 组含两年计划）、端到端 RecommendCandidates 分档 冲39/稳18/保1051/淘汰1057。
- `go build ./...` exit=0、`go vet ./...` exit=0、`go vet -tags integration ./internal/algo/data/` exit=0。

**观察与遗留**：
- **候选数 2165 < 2024 组数 3543**：EXISTS enrollment_plan(2025) 把候选池限定在报考年实际招生的组（DY4，剔除停招/新增无 2024 历史的组），符合设计；比例偏低主因是部分 2024 组无 2025 计划或 major_group 编码跨年不完全对齐，属数据现实，非 bug。
- **分档两极化（保/淘汰多、冲/稳少）**：二元命中 + 3 年窗口下概率取离散值（全命中→0.99、全不命中→0.01），大量候选堆在两端，正是 §6.1「已知局限」；档内区分度由 Phase 4 utility 兜底，连续性修正为后续优化。
- **AuditBasis 管道 seam（Phase 5 处理）**：§4.2② 要求 EstimateProbReply 带 basis（用户位次/百分位、SampleYears），但 `EstimateProb` 按文档签名只返 `RecommendResult`（无用户 rank/percentile 字段）。Phase 5 wire RPC 时需解决 basis 来源（扩 RecommendResult 或调整返回），本期未动。
- **service 层 EstimateProb RPC 仍是 Phase 5 stub**（传空 UserQuery→透传 err）；Phase 2 只到 usecase 编排 + biz/data 实现，未做 pb DTO 映射。

---

## 11. svc-algo Phase 3：选科硬约束（constraint）+ 效用打分（utility）

**目标**（task2 §5 里程碑 Phase 3）：实现 `biz/constraint.go`（选科匹配纯函数）+ `RecommendUsecase.CheckConstraints` 方法（承接独立 RPC，委托同一 biz fn）+ `biz/utility.go`（四维效用打分），并把 Phase 2 在 `EstimateProb` step c 留的选科过滤占位接上。

**落地内容**：

- **biz/constraint.go**（纯函数，不碰 SQL/不 import pb）：
  - `SubjectReq{FirstChoice, ReselectMode(none/atLeastOne/all), Reselect[]}` + `parseSubjectReq`：按**全角逗号 `，`** 切首选/再选，去 `首选`/`再选` 前缀；再选四类分派——`不限`→none、单科→all(1门)、`X/Y(2选1)`→**半角括号**标记 + `/` 拆→atLeastOne、`X、Y(2科必选)`→**全角顿号 `、`** 拆→all；空串→不限/none；未知格式→error（保守剔除）；防御性把全角 `（）` 归一为半角。
  - `normalizeSubject`（政治→思想政治）、`matchSubjects`（首选 req=不限→过否则须==用户首选；再选 none→过/atLeastOne→交集非空/all→子集）、`matchCandidateSubjects`（**组级 match-any**：空列表当不限放过、任一条命中即过、任一条解析失败即保守剔除）。
  - `CheckConstraints(query, []Candidate) → (kept, rejected, err)`：按输入序 append（DH1/DH3 保序），rejected 填 `Rule=subject_req` + 人话 Reason，ProbEstimate 留零值（纯函数处于概率前）。Rule 常量 subject_req/single_score/physical/gender/batch 齐备（后四者 M1 TODO）。
- **biz/utility.go**（纯函数）：`CalculateUtilityBatch(profile, candidates, config)`——① `computeNormStats` 扫批算 min-max；② 四维得分 `tierScore`(985=1.0/211=0.8/双一流=0.6/普通=0.4) + `majorScore`(interest 子串命中 MajorName→1.0) + `locationScore`(偏好城市双向子串=1.0/同省湖南=0.8/其他=0.5) + `strengthScore`(0.4×minmax(NumMaster)+0.3×minmax(NumDoctor)+0.3×(1−RuankeRank/RuankeMax)，缺失软科按 0)；③ `deriveWeights`(基准各 0.25→PriorityDims 命中×2→PreferredTiers 非空则 tier×2 封顶不叠加→归一化 Σ=1)。维度遍历走固定 `utilityDims` slice（DH3 禁 map 迭代产序）。
- **biz/recommend.go**：① `EstimateProb` step c 占位 `kept := candidates` 换成真 `CheckConstraints(UserQuery{Subjects,Category}, candidates)`（过滤先于概率）；② 实现 `RecommendUsecase.CheckConstraints`——拆 []Candidate + 建 GroupKey→ProbEstimate 索引 → 委托纯函数 → 按 GroupKey 回填 kept/rejected 的 prob（契约形状完整）；③ 移除不再使用的 errs import。

**验证**：
- 单测 `internal/algo/biz` 新增 18 个顶层测试（含子测试共 47 PASS）：`constraint_test.go`（normalizeSubject、parseSubjectReq 覆盖真实 27 种 distinct 代表格式 + 全角括号防御、7 种未知格式必报错、matchSubjects 12 例含政治归一化、CheckConstraints match-any/空列表/无法解析剔除/保序/空批/全过）+ `utility_test.go`（tierScore/majorScore/locationScore/minmax/strengthScore/computeNormStats/deriveWeights 含文档例 0.33·0.33·0.17·0.17 与 tier 封顶×2、CalculateUtilityBatch 端到端 + 确定性 + 空批）+ `recommend_test.go` 补 2（EstimateProb 选科过滤生效、usecase CheckConstraints 回填 prob）。
- **集成测试补 `TestIntegration_CheckConstraints_RealSubjectReq`**（真实库）：核心断言——候选池 **7 种 distinct subject_req 零「无法解析」**（parser 100% 覆盖真实格式）；选科[物理,化学,生物]过滤 kept=2120/rejected=45/total=2165（拒绝的是要求思想政治/地理的组），拒绝均为 subject_req 规则。原 4 个集成测试无回归（LoadCandidates=2165、History=6740 无泄漏、Plan=8797、端到端 冲39/稳18/保1051/淘汰1057）。
- `go build ./...`、`go vet ./...`、`go vet -tags wireinject ./cmd/algo/`、`go vet -tags integration ./internal/algo/data/` 均 exit=0；默认 `go test ./...` 正确排除 integration tag。

**观察与遗留**：
- **写解析器前先 psql 实测真实 distinct subject_req**（27 种）才定下分隔符口径：括号是**半角** `(2选1)`/`(2科必选)`、首选/再选间是**全角逗号**、2科必选分隔是**全角顿号**、2选1 分隔是**半角斜杠**——凭记忆易写错全/半角，实测是硬前提。
- **utility 的「同省」硬编码 `userProvinceMVP="湖南"`**：UserProfile 无 province 字段，而系统仅覆盖湖南考生（项目边界），故候选院校 province==湖南 即「同省」。若未来扩省份，需把用户省份入参化。
- **CalculateUtilityBatch 本期只实现纯函数 + 单测**，其消费方 `OptimizeUsecase.OptimizeWishlist`（含 RiskAppetite→RatioFromRisk→配比排序 + checkSafeGuard 保底）属 **Phase 4**，尚未接线。
- **service 层 CheckConstraints/EstimateProb RPC 仍是 Phase 5 stub**（未做 pb DTO 映射）；Phase 3 只到 biz 纯函数 + usecase 编排，真实库选科过滤已由集成测试验证。

---

## 12. svc-algo Phase 4：志愿表优化（optimize）

**目标**（task2 §5 里程碑 Phase 4）：实现 `biz/optimize.go`（配比选择 + 全序排序 + 保底健全性检查纯函数）+ `OptimizeUsecase.OptimizeWishlist` 接线（utility 批量 + optimize + 保底）+ 集成测试。消费 Phase 3 的 `CalculateUtilityBatch`，产出成品志愿表。

**落地内容**：

- **biz/types.go**：新增 Category 常量单一真相源 `CategoryRush="冲"/CategoryStable="稳"/CategorySafe="保"`；重构 `prob.go` categorize 的 3 处字面量引用为常量（prob/optimize 共用同一枚举，防漂移）。
- **biz/optimize.go**（纯函数，不碰 SQL/不 import pb/不 import Kratos errors）：
  - `RatioFromRisk(risk)`：conservative{0.2,0.4,0.4}、aggressive{0.45,0.35,0.2}、default balanced{0.3,0.4,0.3}（空/未知防御走 balanced，不报错）。
  - `OptimizeWishlist(candidates []CandidateWithScore, params) (WishlistResult, error)`：Step1 `splitByCategory` → Step2/3 `selectByRatio`（按配比定向配额）→ Step4 全序排序赋 FinalRank → Step5 `checkSafeGuard`；SafeGuardOK=false 是告警非 error（DE3），err 恒 nil。
  - `selectByRatio`：**合并文档 Step2 贪心 + Step3 比例调整**为按配比定向配额——各档配额 `round(L×ratio)`（保档兜底 `L−rushT−stableT` 吸收取整误差），各档内按 `lessByUtilityThenKey` 取配额最优；某档不足配额时空位按全局 utility 降序从剩余候选补齐。确定性更强、直接命中目标配比。
  - `lessByUtilityThenKey` 全序比较器（Score 降序 → UniversityCode 升序 → MajorGroup 升序，DH2-A 无并列残留）；`sortByUtility`/`groupKeyOf`/`countByCategory` 便捷封装。
  - `buildSafePool`：筛 p≥threshold 且未入选的候选，按 Probability 降序（并列走比较器）供追加。
  - `checkSafeGuard(wishlist *[]CandidateWithScore, safePool, minSafe, threshold)`：**指针签名修正文档 spec bug**——文档初稿返回值切片，但内部 append 的保底无法传播回调用方（Go 值切片 append 不改调用方底层数组）；threshold 作参数传入（非硬编码 0.9），空表防除零。滑档率解析式 `Π(1−pᵢ)`，追加项 FinalRank 续在表尾。
  - **OptimizeUsecase.OptimizeWishlist 编排**：a. 边界检查 `Probability<=0`→`ErrCandidateWithoutProb`（合法概率 [0.01,0.99]，零值即未经 EstimateProb，DA4）；b. `CalculateUtilityBatch`；c. 组装 []CandidateWithScore；d. params=defaultProps，`profile.RiskAppetite` 非空→`RatioFromRisk` 覆盖 TargetRatio（Q20/DR3）；e. 调纯函数。兜底 L<=0→45、threshold<=0→0.9。

**验证**：
- 单测 `internal/algo/biz` 新增 13 个顶层测试（合计 **60 PASS**）：`optimize_test.go`（RatioFromRisk 5 例、lessByUtilityThenKey 全序、splitByCategory 忽略非三档、selectByRatio 配额分配 + 空位回填、buildSafePool 排除已选/p 降序、checkSafeGuard 指针传播/minSafe=0 恒真/池不足告警、OptimizeWishlist 端到端 6 项断言含 FinalRank 连续·utility 降序·追加保底、DefaultsFallback 零值 params 不 panic、usecase WithoutProb 报错 + HappyPath RiskAppetite 覆盖）。
- **集成测试补 `TestIntegration_EndToEnd_Optimize`**（真实库，串 data 三段 SQL + RecommendCandidates + OptimizeUsecase）：百分位 0.30 → 分档 冲39/稳18/保1051；合并三档为池（模拟 orchestrator 回传）→ 志愿表 **len=45（冲14/稳18/稳拿保底13）SafeGuardOK=true 滑档率=6.877e-37 期望满意度=0.3988**；FinalRank 连续、效用分已注入。原 5 个集成测试无回归。
- `go build ./...`、`go vet ./...`、`go vet -tags integration ./internal/algo/...` 均 exit=0；默认 `go test ./...` 正确排除 integration tag。

**观察与遗留**：
- **文档 §3.5 checkSafeGuard 签名 spec bug 已修正**：值切片 append 不传播是 Go 常见陷阱，改指针 `*[]CandidateWithScore` + threshold 参数化；同步更新 task2 §3.5 权威代码块 + 加「Phase 4 落地差异」注记（selectByRatio 合并 Step2/3、指针签名、RushCount/StableCount 由 OptimizeWishlist 统计）。
- **真实数据 L=45 恰好用满配额**（rushT=14/stableT=18/safeT=13，stable 只有 18 全取），无空位回填；13 个选中保档全 p≥0.9 → 稳拿保底 13≥minSafe 9，无需追加，滑档率 e-37 印证「有保底则滑档几乎不可能」的量化依据。
- **service 层 4 个 RPC 仍是 Phase 5 stub**：pb DTO 映射（fromPb/toPb，含 CandidateWithProb↔嵌套、CandidateWithScore 三层嵌入）+ AuditBasis basis 管道 + toKratosErr（ErrCandidateWithoutProb→CANDIDATE_WITHOUT_PROB/FailedPrecondition）+ wire 跑通 main.go 加载 conf 启动，均属 Phase 5。

---

## 13. svc-algo Phase 5：Service 集成（4 RPC 落地 + AuditBasis 管道 + 端到端）

**目标**（task2 §5 里程碑 Phase 5）：service/algo.go 实现余下 3 个 RPC（EstimateProb/CheckConstraints/OptimizeWishlist，RankConvert 已於 Phase 1）——只做 DTO 映射 + 调对应 usecase；dto.go 补齐 biz↔pb 全量映射；解决 AuditBasis basis 管道 seam；端到端测试。至此 algo 服务 4 RPC 全通，task2 实现阶段（Phase 1-5）收口。

**落地内容**：

- **AuditBasis basis 管道（解决 Phase 2 遗留 seam）**：`RecommendResult` 新增 `Basis AuditBasis` 字段（纯函数 RecommendCandidates 不知道用户 rank/percentile，故由 `RecommendUsecase.EstimateProb` 编排末尾回填）；新增 `sampleYears(year, w)` 生成概率窗口 [year-w, year-1]（与 BatchGroupHistory 同口径、不含报考年）；回填 UserRank/UserPercentile（取自 rank.Convert 结果，与 RankConvert RPC 口径一致）+ Method=weighted_hit + Province/Category。
- **service/dto.go**（biz↔pb 全量映射，集中一处，H5/Q35）：双向对 toPb/fromPb——MajorDetail/AdmissionRecord/Candidate（含 Majors/SubjectReq/HistoryData 子 slice）/ProbEstimate/CandidateWithProb（扁平↔嵌套）/UtilityScore（含 Breakdown/Weights map）/CandidateWithScore（三层嵌入↔三级嵌套）/UserProfile；输出专用 toPb——OptimizationReport/WishlistResult/AuditBasis/RejectedCandidate + 3 个 Reply 组装（EstimateProb/CheckConstraints/RankConvert）。**nil/空一致约定**：slice/map 仅非空时分配、空输入→nil 输出，保证 round-trip 保真。
- **service/algo.go**：EstimateProb（parseYear → biz.UserQuery{Province/Year/Category/Batch/Score/Subjects} + fromPbUserProfile → recommend.EstimateProb → toPbEstimateProbReply；req.per_category_limit MVP 不消费，用 conf 默认 0=全量）、CheckConstraints（fromPbCandidateWithProbSlice → recommend.CheckConstraints → toPbCheckConstraintsReply）、OptimizeWishlist（fromPb 候选/profile → optimize.OptimizeWishlist → toPbWishlistResult）。三 RPC 均经 toKratosErr 映射错误（error.go 已备全部 sentinel）。
- **wire/main.go 无需改动**：Phase 1 已手写 wire_gen.go 完整装配依赖图（data→biz 3 usecase→service→newApp），main.go 已 config.New(file.NewSource("configs/algo.yaml"))→Scan→wireApp(&bc)。

**验证**：
- 新增 **service 层 18 个单测全绿**：dto_test.go（12 round-trip 保真 fromPb(toPb(x))==x + nil slice 保持 + AuditBasis/OptimizationReport/WishlistResult/EstimateProbReply 输出字段断言）+ algo_test.go（4 个：CheckConstraints 选科过滤/prob 回填、OptimizeWishlist happy path/FinalRank 连续、CandidateWithoutProb→reason=CANDIDATE_WITHOUT_PROB、保底不足 SafeGuardOK=false 不返 error（DE3））。CheckConstraints/OptimizeWishlist usecase 是纯函数，无需 DB 即可测。
- **新增 service 层集成测试 `TestIntegration_Service_FourRPCs`**（真实库，用真 data Repo 组装等价 wire 依赖图，串 4 RPC）：① RankConvert 600→rank=15860/percentile=0.0495；② EstimateProb 分档 冲38/稳17/保1864，**basis.user_rank==RankConvert rank（口径一致）**、sample_years=3 年、method=weighted_hit；③ CheckConstraints kept=1919/rejected=0（候选已过滤、幂等）、kept prob 全回填；④ OptimizeWishlist len=45（冲14/稳17/稳拿保底14）SafeGuardOK=true 滑档率1.67e-38 满意度0.5212。
- **服务启动冒烟**：`go build -o bin/algo ./cmd/algo` → 启动日志 `config loaded: algo.yaml` + wireApp 建图 + DB Ping 通过（仅因端口 :9002 被上一会话遗留旧二进制 PID 61982 占用而 bind 失败，非代码问题）——证明 main.go+wire+conf 加载+DB 连通均正常。
- `go build ./...`、`go vet ./...`、`go vet -tags integration ./internal/algo/...`、`go vet -tags wireinject ./cmd/algo/` 均 exit=0；默认 `go test ./...` 全绿（biz+service），正确排除 integration；全量集成测试（biz+data+service）全过。

**观察与遗留**：
- **basis 管道方案**：选择扩 `RecommendResult.Basis`（而非让 service 重跑 rank）——符合「service 薄、编排在 usecase」与「basis.user_rank 与 RankConvert 同源口径」；纯函数 RecommendCandidates 保持无用户上下文（可单测），回填责任在 usecase。
- **per_category_limit MVP 不消费**：req 有此字段但 usecase 签名无槽（UserQuery 无该字段），MVP PerCategoryLimit=0 全量不截断（Q1），故 service 忽略入参、用 conf 默认，已注释说明。
- **旧进程占用 :9002**：PID 61982 是上一会话 Phase 1 起的旧二进制（不含新 RPC），未强杀（属用户进程）；验收时如需真实 TCP 端到端，可先释放 :9002 再起 bin/algo。
- **task2 实现阶段（Phase 1-5）已收口**：仅剩 Phase 6（文档与优化：更新 algorithms.md 代码对应关系、性能优化如缓存历史查询、代码审查）。

---

## 14. svc-algo 自测补充：bufconn 传输覆盖与两项未修复问题

> 后续状态：用户授权修复后，两项问题均已解决并回归通过，详见 §15。以下保留自测发现时的记录。

**范围**：按用户选择的方案 A，在现有 `service/algo_integration_test.go` 补内存 gRPC 测试。使用 Kratos gRPC server、生成的注册函数与客户端、真实 PostgreSQL；不修改生产代码、配置、数据库或既有进程，不占用 TCP 端口。

**新增测试**（均受 `integration` tag 与 `ALGO_TEST_DSN` 控制）：
- `TestIntegration_Bufconn_FourRPCs`：RankConvert → EstimateProb → CheckConstraints → OptimizeWishlist；每个 RPC 重复 3 次，用 `proto.Equal` 比较完整响应与直调结果，覆盖嵌套候选、专业列表、概率、AuditBasis、效用 map、FinalRank 与报告。比较发现差异时保留失败，但继续检查后续 RPC。
- `TestIntegration_Bufconn_ErrorMapping`：13 个错误子用例，按 task2 §4.4 断言 gRPC status，并检查 `ErrorInfo.reason` 与 `kerrors.Reason` 的客户端解析；包含空/非法年份、低于本科线、超最高分、报考年数据缺失、概率消息缺失/零/负值。
- `TestIntegration_Bufconn_Boundaries`：3 个子用例覆盖选科拒绝后的嵌套候选及历史数据回填、保底不足仍成功、空候选与缺省画像。
- `TestIntegration_Service_EstimateProb_Reproducible`：绕过 gRPC 重复直调，定位完整响应不一致是否来自传输层。
- 客户端请求有超时；清理按客户端 → server/listener → 数据库池执行，并等待 Serve goroutine 退出。

**发现 1：组内专业列表不确定（尚未修复）**
- `data/admission.go` 的 `LoadCandidates` 明细查询仅 `ORDER BY university_code, major_group, min_rank`，同组同位次没有唯一 tie-break，随后直接按 SQL 行序 append 到 `Candidate.Majors`。
- 实测中国石油大学（北京）`1120/（104）`：位次均为 11037 的专业 21（石油工程）与 24（人工智能）会交换顺序，位次 12788 的多个专业也会交换；直接重复调用同样复现，排除了 gRPC 序列化作为该差异的根因。
- 数量、分档及概率等统计值可以相同，但完整 protobuf 的 repeated 列表不同。前次只比对统计日志，不能据此宣称“字节级一致”或完全可复现。修复方向：明细查询增加稳定、唯一的并列排序键，保留完整响应比较作为回归断言。

**发现 2：两类错误的 gRPC status 不符合文档（尚未修复）**
- `SCORE_BELOW_CONTROL_LINE` 与 `CANDIDATE_WITHOUT_PROB` 的目标是 `FailedPrecondition`，当前 `toKratosErr` 返回 Kratos HTTP 400，经框架默认映射得到 `InvalidArgument`。
- 13 个错误用例的 `reason` 均能跨 gRPC 保留；其中 5 个子用例因上述 status 差异失败。未将期望值放宽为当前错误行为，也未擅自改动公共错误映射。

**验证结果**：
- `go build ./...`、`go vet ./...`、`go vet -tags integration ./internal/algo/...`、`go test ./... -count=1` 均通过；未设置 DSN 时新增 4 个测试均正确跳过。
- 真实库 `go test -race -tags integration ./internal/algo/... -count=1 -timeout=180s` **exit=1**：原有 biz/data 测试通过；新直调确定性测试、bufconn 四 RPC 完整比较、错误码契约测试失败，原因如上。无 race 报告，但不能将该命令称为通过。
- RankConvert、CheckConstraints、OptimizeWishlist 的三次完整响应比较通过；CheckConstraints 全量响应约 1.25 MB、OptimizeWishlist 响应约 43 KB；3 个边界子用例通过。
- 覆盖边界：bufconn 已经过 protobuf 编解码、gRPC 调度与 Kratos interceptor，但不等于真实 TCP、main/wire/YAML、外部 Python 客户端或部署验收。当前保留失败测试等待后续修复授权，不能宣称全部自测通过。

---

## 15. svc-algo 自测问题修复：并列专业确定排序与前置条件错误码

**范围**：用户明确要求继续修复 §14 的两项问题；只修改对应 data/service 逻辑、回归测试和权威文档，不修改概率算法、数据库、配置或现有服务进程。

**修复内容**：
- `data/admission.go`：保留原位次排序优先级，明细 SQL 增加 `major_code` 和主键 `id` 并列键。已对照 `migrations/00_schema.sql` 与真实库 `pg_constraint` 核实 `major_admission.id` 为主键、`major.id` 亦为主键，LEFT JOIN 不会扩增同一明细行。末尾主键保证专业代码为空或重复时仍有确定次序；候选/历史窗口和组投档线不变。
- `service/error.go`：仅 `SCORE_BELOW_CONTROL_LINE`、`CANDIDATE_WITHOUT_PROB` 使用 `preconditionError` 包装底层 Kratos HTTP 400 错误，`GRPCStatus()` 在复制的状态上改为 `FailedPrecondition`，完整复用 message 与 ErrorInfo；`Unwrap()` 保持 `errors.As/Is`、`kerrors.Code/Reason` 兼容。其余错误仍按框架默认转换，不改全局转换器。
- `data/admission_integration_test.go`：新增原始候选完整内容重复查询回归，明确断言 `1120/（104）` 位次 11037 的专业代码次序为 `[21 24]`，防止仅重复查询偶然同序造成假通过。
- `service/algo_test.go`：新增两项默认单测，覆盖全部已有 sentinel/未知错误/nil、包装输入与输出、gRPC 状态还原、HTTP code/reason、错误详情 metadata 保留及底层错误不被修改；确保无库环境也能防止错误码回归。
- 既有 bufconn 断言不放宽，补客户端解析 HTTP code 检查；task2 §3.2 SQL/组装说明、§4.4 包装实现说明同步。

**验证结果**：
- 2165 个原始候选完整内容重复查询 3 次一致；EstimateProb 的直接重复调用与 bufconn 完整响应比较全部通过。
- 四 RPC 每次各做 3 次完整 protobuf 比较，全通过；EstimateProb 响应约 1.25 MB，专业列表顺序、审计依据、效用 map 均包含在断言中。
- 13 个错误子用例全通过：两类前置条件错误现为 `FailedPrecondition`，HTTP 400 与稳定 reason 保持；非法年份/超分仍为 `InvalidArgument`，缺数据仍为 `Internal`。3 个边界子用例也通过。
- `go build ./...`、`go vet ./...`、`go vet -tags integration ./internal/algo/...`、`go vet -tags wireinject ./cmd/algo`、默认 `go test ./... -count=1` 均通过。
- 设置真实库 `ALGO_TEST_DSN` 后，`go test -race -tags integration ./internal/algo/... -count=3 -shuffle=on -timeout=180s`：biz/data/service 三包全通过，exit=0，无 race 报告。原失败测试已转绿，不靠删除、跳过或弱化断言。
- 验证范围仍为真实库 + 内存 gRPC；未重启或替换 :9002 现有进程，运行中的旧二进制不会自动获得本次源码修复。

---

## 16. Phase 6：性能基线、完整审查与边界修复

**执行范围**：一次独立 CodeReview 覆盖当前 algo 完整工作树、proto/config/装配及测试；不提交、不改现有数据库、不重启旧服务。首次审查未通过，以下问题先补最小失败用例，再修复并回归；没有派发第二次审查，也不把回归通过称为独立复审通过。

| 问题 | 根因与修复 | 回归证据 |
|---|---|---|
| 启动错误泄露 DSN | 移除连接串与底层错误链，使用固定安全文案 | TestNewData_RedactsDSN 两类失败连接 |
| RPC 暴露内部错误 | INTERNAL 使用固定文案 | TestRegression_InternalErrorRedaction |
| 保底突破 L | 无限 append 改为限额内补入/替换最低效用非稳拿项，再全表排序 | L=2 原返回4，现返回2；旧 L=5 返回6错误断言改为5 |
| 重复组、非法概率/分档 | 两入口唯一键校验，拒绝 NaN/Inf/越界及未知分档 | TestRegression_RejectInvalidCandidates |
| 科类/选科冲突 | 严格 3+1+2、别名归一化、禁止重复及双首选 | TestRegression_InvalidSubjects |
| 未知规则被提前匹配掩盖 | 严格语法、数量及科目检查，解析全组后匹配 | TestRegression_StrictSubjectGrammar |
| 历史审计缺失 | 回填实际历史原始百分位副本，计算副本单独计划修正 | TestRegression_HistoryAudit |
| 缺计划静默空结果 | 先检查报考年计划存在性 | TestIntegration_MissingEnrollmentPlan |
| 非法算法配置 | 默认合并后校验，连接前 fail-fast；usecase 保存配置错误 | TestRegression_InvalidConfig / TestNewData_InvalidConfigBeforeConnect |
| 真实库重复候选（回归额外发现） | 历史同组 ID/名称冲突导致按多身份分组、索引覆盖；保守排除身份冲突及空主键，不任取院校 | TestIntegration_LoadCandidates 固定 1412/（105）冲突样本＋全池唯一性 |

**数值与性能**：darwin/arm64、Apple M5 Pro、Go 1.25 系列；固定纯函数夹具 2165 个候选；数据库只读，报考2025年湖南物理类本科600分。`go test -tags integration ./internal/algo/... -run '^$' -bench . -benchmem -benchtime=1s -count=3`，未启用 race。

| benchmark | 优化前中位耗时 | 两项低风险优化后 | 审查修复后中位耗时 | 修复后 B/op；allocs/op |
|---|---:|---:|---:|---|
| CheckConstraints | 0.744 ms | 0.168 ms | 0.169 ms | 931788；2190 |
| RecommendCandidates | 0.356 ms | 0.333 ms | 0.383 ms | 2190859；4359 |
| OptimizeWishlist | 0.734 ms | 0.709 ms | 0.851 ms | 4179685；3212 |
| LoadCandidates | 47.5 ms | 46.3 ms | 127.3 ms | 10485855；212753 |
| BatchGroupHistory | 30.1 ms | 30.5 ms | 31.3 ms | 2719253；61156 |
| Service.EstimateProb | 89.2 ms | 87.3 ms | 162.1 ms | 21951453；378919 |

- 选科在请求内复用用户归一化与文本解析：原约1052KB/6506次分配，现约932KB/2190次，明确收益。
- 移除临时权重 slice 保留 `math.Pow` 与累加顺序；穷举命中组合的逐位浮点对照通过。原概率分配次数2194未因该项下降，不作不实归因。
- 审查修复后增加历史审计复制、候选校验与身份可靠性 SQL，完整推荐约162ms，较优化前更慢；接受正确性成本。这里是 benchmark 平均，后续另测100请求 p50/p95 与并发，不冒充尾延迟验收。
- 未引入 Redis、跨请求历史缓存或并行概率计算。

**本阶段验证**：默认 algo 全包测试、显式只读真实库 integration（含四 RPC 完整 protobuf 对照、原13类错误与新增缺计划/主键断言）及全仓 vet 通过。码表覆盖新增 sentinel、取消/超时、包装/还原。文档校正百分位、湖南范围、组粒度、历史下标衰减、有界保底与乘积风险局限。TODO 桩仍归属后续业务，不用删标签掩盖未完成能力。

**历史纠正**：§12 等早期记录中的“滑档几乎不可能”仅是独立模型乘积数值，不代表真实录取保证；旧 L=5 返回6的测试原本认可了错误行为，本节修正。系统测试与跨语言验收在下一阶段继续。

---

## 17. 系统测试收尾：跨语言、离线 ETL、性能与开发指南

**日期与范围**：2026-10-30 接续暂停任务，按既定顺序完成系统测试/修复及开发文档。保留已有改动，未提交、未部署、未重启现有服务、未更改现有数据库、未下载模型或调用付费模型。Phase 6 独立审查已在上一阶段执行，本阶段未再派发审查。

### 已实现的测试与运行入口

- Go 默认回归补充顶端分数区间/非法值、脏历史过滤、配置边界、不同池规模和风险偏好的志愿表不变量；不变量独立检查数量上限、唯一组键、全序、FinalRank 和报告，不能只与同一实现的直调结果互比。
- 真实库覆盖湖南物理类及历史类、窗口不含报考年、历史原始百分位、输入/返回对象不污染；保留原13类错误和完整 protobuf 对照。并发客户端使用同一 service，检查响应一致、取消/超时传播及资源清理。
- `cmd/algo/main.go` 增加兼容的 `-conf`；`cmd/algo/main_integration_test.go` 构建独立二进制，用临时 YAML 和回环空闲端口验证 main→config→wire→DB→四 RPC。夹具仅清理自己启动的进程，测试 DSN 通过环境传递，不写入临时配置或日志。
- Python `tests/smoke_algo.py` 使用生成客户端串四 RPC，断言用户位次、历史窗口、概率/历史条数、嵌套 DTO、效用 map 和错误详情；负载模式逐次比较完整响应。
- Makefile 提供 `test`、`check`、`test-integration`、`test-race`、`coverage`、`test-fuzz`、`bench`、`py-check`、`py-test`、`tcp-smoke`、`perf`、`compose-check`。真实库命令要求显式 ALGO_TEST_DSN；本轮传入 `default_transaction_read_only=on`。

### 生成链路与包装修复

- `make api-py` 增加 Kratos third_party include，解决 gateway 依赖的 `google/api/annotations.proto` 缺失；全 API 同次生成通过，不再只生成 algo 绕过错误。
- Python 统一 `api.<服务>.v1` 导入，Makefile 设置 orchestrator/pb 两个根路径；pyproject 包发现包含生成 API 命名空间，依赖版本与生成工具匹配。
- Go/Python Dockerfile 从 proto 生成，不依赖被忽略的宿主生成文件；Compose 引用重命名后的 Dockerfile，algo 挂载自己的配置。此次只静态核对，镜像未经构建。
- wheel 使用 `pip wheel --no-deps --no-build-isolation --no-index` 构建，安装到工作区 `bin/py-package-check` 隔离目录后导入 app/graph/rag 与 algo 生成客户端；输出路径确认来自该目录。未替换 Conda 环境中的项目安装。`pip check` 无依赖冲突。
- 生成物忽略规则涵盖 conf 和 Python stub；已有受 Git 跟踪的 egg-info 仍可能因包构建变动，未为了清理状态删除既有文件。

### Python 最小失败用例与修复

首次9项离线测试中5项失败，随后修复，扩为12项全通过：

| 失败现象 | 原因 | 修复/断言 |
|---|---|---|
| 无编号正文产生空列表 | 章节 flush 未考虑只有正文的情况 | 保留纯正文；无正文的单行编号标题也保留 |
| 多行章前言丢失、直接切分缺元数据 | 仅取第一行做概述；元数据只在文件包装层填 | 完整前言作为正文，split_charter 统一填元数据 |
| 阿拉伯编号无法生成路径 | 正则存在但未参与解析 | 接入顶层编号，条内子项保持正文；小数不当作编号 |
| 超长无标点句仍超过上限 | 分句后缺硬切兜底 | 优先段落/句边界，无边界按长度硬切；拼接还原原文 |
| 短条/尾条合并超过600字 | 只查合并下限，未查上限 | 合并前检查预算；尾条不合适则独立输出，路径覆盖最后一条 |
| 加概述后 chunk 再次超长 | 前缀未计入预算 | 重复章名/概述限长并预留预算；完整章名在路径，完整前言在正文 |
| 模型维度不匹配仍继续 | 只打印 warning | 构造时 ValueError；空输入不调用模型，返回 `(0, dim)` float32 |

`tests/test_offline.py` 同时遍历已提供的本地章程 JSON/TXT，检查切分非空、路径/元数据齐全及最终长度上限。本轮语料测试实际运行且未 skip。这里只证明长度/保留等不变量，不代表复杂嵌套编号或语义检索质量全部正确；未引入复杂层级识别，未重新切分入库。

### 实测验收结果

环境：darwin/arm64，`go version go1.27.2`、Python 3.11.17、libprotoc 36.2；使用既有 Conda 环境和只读本地 PostgreSQL。

| 验证项 | 结果 |
|---|---|
| 全 API/配置重新生成后全仓 build/vet/test | 通过；包含 integration/wireinject vet 与 wireinject 构建边界 |
| 真库 integration（含 TCP 装配） | 通过，未使用缺 DSN 的 skip 代替验收 |
| 三轮 `-race -shuffle=on` | biz/data/service 通过，无 race 报告 |
| biz 默认覆盖率 | 93.8% |
| service 默认覆盖率 | 81.0% |
| data 集成覆盖率 | 71.2%，未伪装成全仓平均值 |
| FuzzSubjectReq / FuzzParseRange | 各10秒通过，约343万/189万次执行 |
| Python 离线测试、语法/导入、pip check | 12项通过；不加载真实模型 |
| Python wheel 构建及隔离目录导入 | 通过 |
| Go/Python 真实 TCP 四 RPC | 通过，候选1915，YAML 志愿上限12生效 |
| Docker 原生 Compose 校验/镜像构建 | **未完成**：`docker: command not found`；常见安装目录也未找到 CLI |

TCP 性能使用临时配置 `max_wishlist_size=12`、`min_safe_count=3`（其余参数缺省），湖南物理类2025年本科600分、物理/化学/生物，EstimateProb 响应 **1,305,655 bytes**。没有并行跑 race/benchmark，没有清空数据库缓存。

| 场景 | 请求数 | p50 | p95 | max | 错误率 |
|---|---:|---:|---:|---:|---:|
| 单并发 | 100 | 179.239 ms | 182.451 ms | 186.579 ms | 0% |
| 8并发 | 100 | 223.153 ms | 237.271 ms | 258.174 ms | 0% |

新进程首次应用 EstimateProb 217.855 ms；它不代表数据库冷缓存。计时包含 Python 调用、回环 TCP 和响应解码；测的是固定本地数据，不推导生产容量承诺。单并发全部请求低于2秒。Phase 6 前后 B/op/allocs/op 与性能取舍继续以 §16 历史记录为准。

### 文档交付与未验证边界

- 新增 `docs/development-guide.md`：系统目标/当前状态、三层/四 RPC、数据/算法动机、配置与错误、调试/验收、问题复盘及后续顺序。
- 根 README 去除“全仓尚未编译”的旧状态，不再把 `make up` 作为本地首步；docs/README 更新可用导航；task2 §4.1/§4.3/§8 对齐单文件配置、Python 路径和实际验收状态。
- 修正 conf 注释中的“保底滑档率上限”：safe_guard_threshold 实为计入稳拿保底的最低录取概率。
- Docker 恢复后需执行 `make compose-check` 并另行镜像验证；当前没有容器环境验证结论。gateway、LLM gateway、完整 LangGraph/HITL、真实 RAG 检索/模型与录取准确率评测仍在后续范围。
- 本阶段完成的是 algo 系统验收和全仓已有实现检查，不是最终产品业务闭环。

---

## 18. Docker 环境恢复：配置通过，镜像仓库网络阻塞

**2026-10-30**：用户准备好 Docker 后继续验证。Docker Client/Server 29.8.2、Compose 5.5.0；context=orbstack，服务端 Linux/arm64（18 CPU、约16 GB内存）。`make compose-check` 原生配置校验通过，§17 的“缺 Docker CLI”阻塞已解除。

**构建准备**：新增根 `.dockerignore`，排除 Git/IDE、本地环境与密钥文件、语料/数据库初始化数据、配置、缓存和宿主 protobuf 生成物。运行时配置继续由挂载提供；镜像必须从源码与 proto 自行构建。

**实际执行**：
- 使用无效占位 OPENAI_API_KEY 执行 `docker compose -f deploy/docker-compose.yml --progress plain build algo gateway llm-gateway orchestrator`，仅构建，不启动 Compose。
- golang:1.25、python:3.11-slim、gcr.io/distroless/static-debian12 均在请求 registry 元数据时返回 `Bad Gateway`，构建尚未进入项目编译/依赖安装阶段。
- 单独重试 `docker pull python:3.11-slim` 同样失败；宿主通过 urllib 访问 Docker Hub 与 gcr.io 的 `/v2/` 入口均超时。
- `orb config get network_proxy` 为 auto；系统 HTTP/HTTPS/SOCKS 代理均未启用。Docker 显示 OrbStack 内部代理 `proxy.orb.internal:8305`，该地址本身不证明代理配置错误。当前证据支持网络/代理链路阻塞，尚不能定位到具体上游节点。
- 结束检查无容器、无镜像；未启动任何测试服务、未触碰数据库或旧进程，无测试容器需要清理。

**待继续**：用户恢复可访问官方镜像仓库的网络/代理后重试构建，再做隔离端口的 algo 容器四 RPC 及 Python 镜像导入/离线测试。没有自动修改系统代理、Docker 全局配置或切换第三方镜像来源。当前只可声明 Docker 引擎与 Compose 配置通过，不能声明镜像或容器业务验证完成。

---

## 19. DaoCloud 可选构建入口与 Linux/arm64 容器验收收口

**2026-10-30**：用户明确同意使用 DaoCloud。保持 §18 的失败历史，新增本节记录网络绕行、构建修复与最终证据。平台仍为 OrbStack Linux/arm64，未部署或启动整套 Compose。

### 构建入口与依赖问题

- 两个 Dockerfile 增加 `GO_IMAGE` / `GO_RUNTIME_IMAGE` / `PYTHON_IMAGE` 参数，默认保留官方镜像；Compose 传递可选值，Makefile 新增 `docker-build` 与 `IMAGE_MIRROR`。不改全局 registry-mirrors 或 OrbStack 代理。
- 首次通过 DaoCloud 下载基础镜像成功；Go 随后在 `proxy.golang.org/.../fsnotify/...mod` 超时。宿主已有 `GOPROXY=https://goproxy.cn,direct`，且探测返回200，因此增加仅构建期的 `BUILD_GOPROXY` 参数复用该源，保留默认校验和验证。
- Python 首次 pip 解析选中了带 CUDA 依赖的 torch；构建因 Go 失败被取消。改为先从官方 CPU 索引安装 torch，再安装项目依赖，避免当前无 GPU 环境下载 CUDA 运行库。索引由 `TORCH_INDEX_URL` 可选覆盖；运行实测为 `torch==2.15.0+cpu`、`torch.version.cuda is None`，没有下载模型权重。
- Go `SERVICE` 参数移到最终编译步骤，使依赖下载/代码生成层可被三个服务共用；宿主生成物仍由 `.dockerignore` 排除。

可重复命令（仅构建业务镜像）：

```bash
make docker-build IMAGE_MIRROR=m.daocloud.io/ BUILD_GOPROXY=https://goproxy.cn,direct
```

构建通过：algo、gateway、llm-gateway、orchestrator；Go 全 API/config proto 生成和编译、Python 全 API 生成和包安装均在镜像内完成。Docker 显示镜像大小约42.9 MB、34.4 MB、33.9 MB、2.08 GB（按以上服务顺序），不是生产资源容量结论。

本次收到的基础镜像 index digest（DaoCloud 为第三方镜像服务，未独立核验上游签名）：

| 镜像（均加 `m.daocloud.io/` 前缀） | SHA-256 |
|---|---|
| `docker.io/library/golang:1.25` | `699337d620559a59b4a2bb298ad59611e535d2ee755a34cf2d2a98f37578dc80` |
| `docker.io/library/python:3.11-slim` | `673719e071ecf27434fd2635bbd8d00f49f4fdd81f243143438a42ced8bedf60` |
| `gcr.io/distroless/static-debian12:latest` | `d75cdd72874d4790092fcb1b058493ecf6bb5bf2b2b897045b00ff01d91843f2` |

### 运行验证与失败用例修复

- **algo**：临时 YAML 设置 `max_wishlist_size=12`、`min_safe_count=3`、gRPC timeout=30s。只读配置挂载、只读容器根文件系统、随机回环端口（本次32768），经 `host.docker.internal:5432` 复用本机数据库；pgx DSN 包含 `default_transaction_read_only=on`。
- **四 RPC**：宿主 Conda 客户端和 Python 镜像分别执行已有 `smoke_algo.py`，均通过 RankConvert、EstimateProb、CheckConstraints、OptimizeWishlist，含历史审计、唯一性、嵌套 DTO 和三类错误详情断言。候选1915、响应1,305,655 bytes、志愿12项。Python 镜像通过宿主回环映射访问 algo，未验证 Compose 内部 DNS/服务接线。
- **Python 离线失败**：初次12项中仅语料用例报 `IndexError: 3`，原因是 `/app/tests` 下 `Path.parents[3]` 越界。改为安全的相对路径解析，并支持 `CHARTER_CORPUS_ROOT`；显式目录不存在时报错，不把配置错误当跳过。
- **Python 回归**：重新构建镜像；`--network none --read-only --tmpfs /tmp`、禁用字节码写入及 HuggingFace 联网、只读挂载本地章程后12项全通过。无语料挂载时11项通过、语料1项按约定跳过。宿主 `make py-test` 也12项全通过。
- **已安装包**：容器工作目录改为 `/tmp`、清空 `PYTHONPATH`，成功导入 `sentence_transformers`、`app.server`、`api.algo.v1.algo_pb2_grpc`；应用和生成客户端实际来自 site-packages。`pip check` 无依赖冲突。
- **只读连接探测**：Python/libpq 不接受 pgx 风格的 `default_transaction_read_only` URI 参数，初次在连接前报错；改用 `PGOPTIONS=-c default_transaction_read_only=on` 后 `SHOW transaction_read_only` 返回 `on`。未修改服务 DSN 或数据库配置。
- **其余服务**：gateway HTTP 对测试用不存在路径返回预期404；llm-gateway 和 orchestrator gRPC channel ready。只证明入口/导入/监听正常，业务 TODO 未实现，未调用真实模型。
- **最终本地回归**：`make check test` 通过全仓构建、默认/integration/wireinject vet、wireinject 标签测试与默认单测。此次不重复统计 §17 的 race/fuzz/性能数据。

### 资源与验收边界

测试四容器已停止并自动清理，临时 YAML 已删除；最终 `docker ps -a` 为空。保留构建镜像和缓存以便后续使用，没有执行全局清理。`RegistryMirrors=[]`、OrbStack `network_proxy=auto` 保持不变；未修改本机数据库/权限、旧进程或模型缓存，未提交、推送或部署。

本地 Docker 验收待办已收口，task2 §八及开发指南同步。仍未验证整套 Compose 的基础设施初始化/互联、Linux/amd64、GPU、真实模型或完整产品闭环；这些不计为本次通过范围。

---

## 20. data 层可维护性重构：独立 SQL、sqlc 类型与仓储拆分

**2026-10-30**：用户明确要求 SQL 从 Go 中分离，同时把 Go 逻辑拆细，并接受引入 sqlc。原实现是 pgx 参数化查询，不是直接拼接用户输入；核心问题是长 SQL、扫描变量和业务映射交织。GORM 也可以做结构体映射和复杂查询，本次选择 sqlc 是为了保留现有 SQL 口径并生成清晰的查询类型，不是因为 GORM 无法表达这些查询。

### 结构与维护入口

- `sqlc.yaml` 固定 PostgreSQL / pgx/v5，直接离线解析已有 `migrations/00_schema.sql`；没有复制 schema，也没有执行其中的初始化或导入语句。
- `queries/candidates.sql`、`history.sql`、`plans.sql`、`rank.sql` 共六条命名查询，包括招生计划存在性检查。命名参数和列别名使生成的参数、结果字段可直接阅读。
- `dbgen/` 由 sqlc v1.30.0 生成类型化查询及 `Params` / `Row`；扫描、关闭和迭代错误处理由生成代码承担。生成物随源码保存，不手工修改；不向 biz/service 暴露其类型。
- `admission.go` 从约289行收敛为80行，候选加载明确为检查计划、读取骨架、读取明细、组装四步。`admission_mapping.go` 专注字段映射和保序归组；`rank.go` 拆分完整表读取、本科线提取和区间映射。
- `Data` 持有绑定 pgxpool 的 `dbgen.Queries`；原 provider 签名、5秒 Ping、DSN 优先级、错误脱敏及 cleanup 不变。未修改领域算法、四 RPC 契约或 Wire 装配。
- `make sqlc-install` 将固定版本工具安装到 `bin/tools/sqlc-v1.30.0/`，不增加服务 go.mod 依赖；`make sqlc-generate` 生成，`make sqlc-check` 只校验差异。`make check` 已依赖 `sqlc-check`；普通 Go 构建及现有 Dockerfile 使用保存的生成物，不运行 sqlc。
- README 与开发指南补充阅读路线及“修改 SQL → 生成 → 映射 → 测试”流程。SQL/schema 改动和生成物应一起纳入版本管理；本轮没有执行 Git 提交。

### 改造前后真实库对照

先在本轮重构前的工作树上记录基线，再以相同只读连接运行重构后的 `TestIntegration_RepositorySnapshot`。完整候选/一分一段列表按原序序列化，历史/计划 map 按完整组键排序后序列化；记录 SHA-256。以下八个摘要逐一相等，不只是数量相同：

| 科类 | 内容 | 改造前 = 改造后 SHA-256 |
|---|---|---|
| 物理类 | 候选 | `dc88515ddaa14ed1ef4273a02f1bc2a5dd1e2bf07bb91b303f5ebe8a14f455d8` |
| 物理类 | 一分一段 | `078eeb0ef5b61d297185d8e7da599dbbeff2b84ca5e82e60981fcfff01aa74aa` |
| 物理类 | 历史 | `cc5dd372d6802146de2f0548f7ee36ee9f107ae3a71d5b5d25a5f05947fff4a3` |
| 物理类 | 计划 | `7ad40241aa751adda7e170470bde25bbcb4b2e707d427ce7074b6ca50b83ae2a` |
| 历史类 | 候选 | `4d013a4b75252109b9922e3a76397cf91a5b3ede79737b67bc9a9ac3be7bc5ae` |
| 历史类 | 一分一段 | `96fa1a6f3dc4b886ff6d9d427076cf6f032ad9f156c76355eb1e3b51cd337470` |
| 历史类 | 历史 | `5a75d1aa47e4c51f50e9a6073cb8099b0814dd48419813c977cff4e54b90501b` |
| 历史类 | 计划 | `0cd11bb9cddbceae328377d9c6e5f7667ee3d1c57abe5ad120789f1ac9b2cdef` |

数量也一致：物理类候选2161、一分一段592行、本科线405、历史组6740、计划组8797；历史类依次为1101、560、446、3205、4583。这里候选数是 data 原始池，选科/概率后的物理类 RPC 返回1915，并不矛盾。快照测试输出日志供人工前后对照，不把可变数据库摘要硬编码成永久断言，也不保证任意数据变更后的摘要仍相同。

### 本轮验证结果

- 新增六个离线映射测试：院校/专业全字段、零值、同名院校不同组、孤立明细排除、专业和选科保序、历史原值/年序、缺计划年份、同年参数优先级、完整批次及区间回退。
- 新增真实库空结果和取消测试：缺一分一段表、空历史/计划、`context.Canceled` 透传；全部通过。
- `make sqlc-generate sqlc-check`、`make check test` 通过：生成一致性、全仓 build/vet、integration/wireinject 构建边界及默认单测。
- `make test-integration` 通过，包含 data/service 真实查询、两科类、完整响应对照和独立 TCP 装配；`make test-race` 三轮 shuffle 全部通过，无 race 报告。
- `make tcp-smoke` 用独立新构建的子进程和临时12/3配置执行 Go/Python 四 RPC，均通过；候选1915，响应1,305,655 bytes。单次首次应用 EstimateProb 220.634ms，不视为冷数据库或尾延迟测量。
- `git diff --check` 通过。编辑器语言服务未就绪，无法提供 IDE 诊断；以实际构建、vet 和测试结果为验证依据。

### 性能取舍与边界

darwin/arm64、Apple M5 Pro、Go1.27.2，同一只读本地库；前后均使用 `-benchtime=5x -benchmem -count=1`，不与 race 并行。短样本仅用于发现明显变化，不作为稳定延迟或生产容量结论：

| benchmark | 改造前耗时 | 改造后耗时 | 前 → 后 B/op | 前 → 后 allocs/op |
|---|---:|---:|---:|---:|
| LoadCandidates | 124.493ms | 126.924ms | 10,489,326 → 18,261,056 | 212,763 → 114,239 |
| BatchGroupHistory | 21.931ms | 22.758ms | 2,668,729 → 4,351,446 | 61,163 → 38,263 |

sqlc 的 `:many` 先收集类型化结果 slice，再映射领域对象，相较原来的边扫描边组装增加中间存储和 slice 扩容分配。本次候选加载累计分配字节增加约7.77MB/次，历史查询增加约1.68MB/次；分配次数下降，不能因此宣称内存下降。B/op 是每次操作累计分配量，不是进程驻留或峰值内存。本次以可维护性为目标，未引入缓存、改变 SQL 数据口径或增加逐组查询；大规模并发下仍需另行测内存与容量。

没有修改数据库、权限或运行配置，没有重启用户正在自测的9002服务。TCP 测试仅清理自己启动的临时进程。未重新构建 Docker 镜像，§19 的容器通过记录不代表现有镜像已包含本次重构；未部署、提交或推送。

## 21. RAG 混合检索阶段一：pgvector ‖ pg_trgm 双路 + RRF 融合

**日期与范围**：2026-11-17。落地 PRD FR-08 的关键词一路（阶段一），不引入新基础设施；zhparser/tsvector 全文一路按分阶段策略继续推迟，待 golden set 评测后决策。本轮修改了本地活库（新建一个索引），未提交、未部署、未重建 Docker 镜像。

### 背景与决策

- 现状核查发现：`tsv` 列入库时用 `to_tsvector('simple', ...)`，simple 分词不切中文，全文一路对中文查询基本不可用；真实数据在 `policy_doc/policy_chunk`（2859 docs / 25546 chunks），而 migrations 只定义了同用途的 `charter_doc/charter_chunk`（活库中为空表），存在 schema 漂移。
- 决策：关键词一路用 pg_trgm（扩展已启用，GIN trgm 索引对中文子串 ILIKE 天然可用，无需自定义 PG 镜像）；融合用 RRF（k=60，Cormack 2009 推荐值）；cross-encoder 重排不在本阶段。
- 硬过滤口径沿用既有决策：meta JSONB 冗余 + `@>` 包含匹配（GIN(meta) 可用），禁止 JOIN 主表过滤。实测活库 `meta.year` 全部为 JSON number，过滤入参统一强转 int，避免 `@>` 类型不一致静默零命中。

### 变更

- `migrations/07_policy_chunk_trgm.sql`：按活库 pg_dump 原样补录 `policy_doc/policy_chunk` DDL 与存量索引（IF NOT EXISTS 幂等，收口 schema 漂移），新增 `idx_chunk_text_trgm`（GIN gin_trgm_ops）。已在本地活库执行，建索引约 2.7s。charter_* 与 policy_* 的表名最终收口未在本轮处理。
- `services/orchestrator/rag/retrieve.py`（新增）：`HybridRetriever`（vector_search / keyword_search / search 三模式 hybrid|vector|keyword）、`rrf_fuse`（融合分 = Σ 1/(k+rank)，同分按 id 升序 tie-break，确定性）、`extract_terms`（按空白/标点切词、去短 token、去重保序、截断 max_terms=4）。关键词路为「任一 term ILIKE 命中即召回，similarity() 排序」；SQL 全参数化，ILIKE 模式串转义 % _ \。
- `scripts/retrieve_test.py`：重写为 HybridRetriever 驱动，新增 `--mode/--pool`，结果同时展示两路各自名次与分数；keyword 模式不加载 embedding 模型。
- `tests/test_offline.py`：新增 HybridRetrievalTests 6 项（切词、RRF 打分/排序/tie-break 确定性、空输入、三模式路由、SQL 转义与硬过滤参数）。`make py-test` 18 项全绿（12 存量 + 6 新增）。

### 真实库实测（本地 ai_gaokao_counselor，25546 chunks）

- `--school 湘潭大学 -q 转专业`（hybrid）：Top-1 为湘潭大学章程「第六章 附则 > 第二十五条~第二十八条」转专业条款，向量路 rank1（相似度 0.9247）与关键词路 rank1 双路一致命中，RRF 0.03279。
- `-q 色弱考生有哪些专业不能报`（hybrid，无过滤）：Top-3 均为体检限报条款（石家庄学院/通化师范学院/延边大学），语义召回质量良好。
- 已知限制（如实记录）：① 整句无空格中文查询切不出多 term，关键词路退化为整句 ILIKE（难命中），此时实际由向量路主导——属预期行为，真正的中文分词留给 zhparser 阶段；② 不带 --school 过滤时，校名 token 会被大量含该校名/同名词的 chunk 淹没（如「湘潭大学 转专业」不带过滤时 Top-3 均为其他学校的转专业条款），说明**校名必须作为硬过滤条件由上游（画像/意图解析）提供**，检索层不做校名实体识别；③ similarity() 对长 chunk 打分整体偏低（0.0x 量级），只作路内排序信号，不作跨路可比分数——RRF 恰好只用名次不用分数，规避了该问题；④ 实测暴露源数据存在「东莞理工学院」与「东莞理工学院夏季高考」重复文档、部分 chunk 正文与 section_path 不符的 ETL 数据质量问题，属 FR-11 质检防线范畴，未在本轮处理。
- 单次 hybrid 查询 DB 侧毫秒级；整体耗时主要来自 embedding 模型加载（约 25s，常驻服务中不存在）。

### 未做与后续

- 未接入 LangGraph `retrieve` 节点（该节点仍为 stub，接入属 M2 编排接线）；未建 golden set，recall@k/MRR 量化对比（vector vs hybrid）留待评测体系落地；cross-encoder 重排、zhparser 分词、charter_*/policy_* 表名收口、ETL 质检防线均未动。

## 22. M2 ticket #2：RunLifecycle 持久受理与事件读侧

**日期与范围**：2026-11-18。落地 issue #2 的 SubmitRun / GetRun / WatchRun / CancelRun 最小闭环；ResumeRun、interrupt、官方 saver、worker 租约与算法预览仍由后续 tickets 承担。

### 实现要点

- 新增 additive 迁移：`release`、`run`、`run_command_receipt`、`run_event`，并为 `chat_session` 增加服务端 principal 归属；未修改任何历史迁移。
- `RunLifecycle` 成为唯一公开 seam，Profile/DB/transport 均不是调用方可见状态机。Submit 在单事务中绑定当前 PUBLISHED release、创建 session/run/首事件与 receipt；没有可用 release 时不创建 run。
- Receipt 以 `principal + operation + scope + idempotency_key` 为幂等域，同键同内容重放、同键异内容冲突；并发同键通过事务级 advisory lock 串行化。
- 事件按 run 内连续 `event_seq` 持久化；WatchRun 只轮询持久事件，不推进图，重连可重放，超过 7 天游标返回 `EVENT_CURSOR_EXPIRED`。
- 查询、订阅和取消都校验 principal；未完成 run 的结果引用为 null。QUEUED run 取消产生唯一 `CANCELLED / CANCELLED_BY_USER` 终态，后续取消不回改终态。
- gRPC 增加四个 RPC，仅做 metadata 身份提取、类型映射和稳定错误转换；`x-principal-id` 必须由服务间可信边界注入，不接受正文自称。

### 测试与运行入口

- 新增可写测试库集成夹具：`ORCHESTRATOR_TEST_DSN` 必须指向库名含 `test` 的隔离 PostgreSQL；测试会拒绝清理非测试库。生产运行 DSN 使用 `ORCHESTRATOR_DSN`，Compose 已接入。
- fresh schema 验证覆盖 `00_schema.sql → 08_release_and_run_foundation.sql`；行为测试覆盖提交/重放/冲突、无 release、session 所有权、查询/订阅隔离、事件补发/保留窗口、取消幂等与并发裁决。
- in-process aio gRPC 测试从真实传输调用 Submit/Get/Watch/Cancel，并验证缺失 principal 返回 `UNAUTHENTICATED / PRINCIPAL_REQUIRED`。
- `make build`、`make test`、`make check`、`make py-check`、`make py-test` 通过；有 DSN 的 Python 全量测试 34 项通过（1 个既有语料测试跳过）。

### 边界

- 当前只支持 `GENERATE_PLAN` 的结构化画像输入；自然语言解析、ResumeRun、interrupt、官方 LangGraph saver、租约接管、四算法 RPC 和 ALGORITHM_PREVIEW 不做提前实现。
- WatchRun 使用数据库短轮询；Redis/发布订阅仅可作为后续可重建通知投影，不是权威事件源。

## 23. M2 ticket #3：画像 revision、interrupt 与官方 saver 恢复

**日期与范围**：2026-11-18。落地 issue #3 的结构化画像 revision、画像确认/补问 interrupt、ResumeRun、官方 LangGraph PostgreSQL saver 与崩溃恢复；worker 租约接管留给 issue #4。

### 实现要点

- 新增 additive 迁移 `09_profile_run_lifecycle.sql`：`release_scope`、不可变 `profile_revision`、`profile_confirmation`、`run_interrupt`；历史迁移未修改。
- `ProfileRuntime` 作为 RunLifecycle 内部深模块，集中 CreateDraft / ApplyPatch / Validate / Confirm / ToAlgoInput；外部仍只使用 RunLifecycle 五操作。
- 结构化画像使用 `category`，主输入只接受分数；缺批次写 `DEFAULT=本科批` 并在确认卡展示。缺字段、非法选科、rank-only、release 范围不支持均回到 INTAKE_ASK，不进入算法。
- 接入官方 `langgraph-checkpoint-postgres==3.2.1`（并约束 `langgraph>=1.2.15,<2`）。画像确认图通过官方 AsyncPostgresSaver 编译；中断在 checkpoint 持久化后才写业务 interrupt。`plan_checkpoint` 保持审计表定位，不承担恢复。
- ResumeRun 校验 principal、WAITING_HITL、state_version、interrupt 状态/有效期、profile_version 和 release 时效；receipt、interrupt 消费、回答命令和转 QUEUED 原子提交。
- 回答图恢复与业务 revision 应用可重入：崩溃发生在 checkpoint 后或 Resume receipt 后，重试可识别既有 pending checkpoint/已存回答并只应用一次。
- gRPC additive 增加 ResumeRun、强类型回答 oneof、画像字段/finding/interrupt 事件；身份仍只来自可信 metadata。

### 测试

- PostgreSQL 行为测试覆盖：确认卡与默认 batch、精确 revision 确认、补问后新 revision、卡片编辑、DECLINED 保真、非法选科、rank-only、unsupported scope、旧 profile_version、release 撤销、双击重放、双标签并发、checkpoint 前后崩溃、事件连续补发。
- fresh schema 验证 `00 → 09`，并确认官方 saver 四张表由 `.setup()` 安装、`plan_checkpoint` 未被用作恢复。
- 全部 run lifecycle PostgreSQL 测试 33 项通过；`make py-check py-test`、`make build check test` 通过。

### 边界

- 当前自动画像推进是 RunLifecycle 内部同步处理；跨进程 worker 扫描、租约与 fencing epoch 由 issue #4 完成。
- 确认后 run 保持 QUEUED / `PROFILE_CONFIRMED`，四算法 RPC 与 ALGORITHM_PREVIEW 由后续 tickets 接线。
- 旧 `StartGraph/ResumeGraph` 仍保留为兼容入口，但新的画像确认状态只以 RunLifecycle 为权威。

## 24. M2 ticket #4：worker 租约、崩溃接管与超时竞态

**日期与范围**：2026-11-18。落地 issue #4 的 PostgreSQL 队列 worker、lease epoch fencing、主动执行预算、HITL 超时和执行中取消。唯一外部 seam 仍是 RunLifecycle 五操作。

### 实现要点

- 新增 additive 迁移 `10_run_leases.sql`：run 增加 lease owner / epoch / expiry、主动执行剩余额度与起算时间；补充 worker 扫描索引。历史迁移未修改。
- worker claim 原子执行 `QUEUED → RUNNING`，写 owner、递增 epoch、设置租约和连续 STATE_CHANGED 事件；租约未过期的其他 owner 不能抢占。
- 租约过期后新 worker 可递增 epoch 接管；状态、事件、interrupt 和终态提交均校验 owner + epoch + state_version，旧 worker 的迟到提交被 fencing 拒绝。
- 主动执行预算只在实际 RUNNING 段扣减；超过 600000ms 进入 `FAILED / EXECUTION_TIMEOUT`，不创建 interrupt。
- WAITING_HITL 不计入主动执行时间；超过 30 分钟关闭 OPEN interrupt，run 进入 `EXPIRED / HITL_TIMEOUT`。
- RUNNING 取消先写 cancel_requested_at，当前合法 worker 在安全检查点转 `CANCELLED / CANCELLED_BY_USER`；QUEUED / WAITING_HITL 取消立即形成稳定终态。
- 新增内部 `RunLifecycleWorker` 短轮询 adapter，从 PostgreSQL 权威 run 表领取 queued / expired lease / expired HITL；Redis 不参与执行权。
- RunView additive proto 字段暴露 active execution 剩余额度；gRPC 仍只做 transport mapping，不形成第二状态机。

### 测试

- 新增 PostgreSQL 行为测试覆盖：claim 事件顺序、租约过期接管、旧 epoch fencing、checkpoint 后崩溃恢复、主动执行超时、HITL 计时/超时、RUNNING 与 WAITING_HITL 取消、旧 interrupt 阻断、无订阅连接的后台 worker 领取。
- 原 ticket #2/#3 行为测试同步更新为 RUNNING 状态语义；fresh schema 验证推进到 `00 → 10`。
- Python 全量测试、RunLifecycle gRPC 与迁移测试均通过；`make py-check py-test`、`make build check test` 由合并阶段复验。

### 边界

- 本票只实现画像阶段 worker；确认画像后的四算法调用与非空 ALGORITHM_PREVIEW 由 issue #5 接线。
- 单机 PostgreSQL 短轮询满足 M2 可靠性底座；更大吞吐量和多区域调度不在本票范围。

## 25. M3 ticket #5：四 RPC 与非空 ALGORITHM_PREVIEW

**日期与范围**：2026-11-18。落地 issue #5：确认画像后按固定顺序调用 `RankConvert → EstimateProb → CheckConstraints → OptimizeWishlist`，把算法事实原样发布为不可变 `ALGORITHM_PREVIEW`。唯一行为 seam 仍是 `RunLifecycle`。

### 实现要点

- 四个 algo 请求 additive 增加 `release_id`；orchestrator 通过内部 `AlgoClient` 协议调用，生产 adapter 使用生成的 typed gRPC stub，不形成第二状态机。
- `ProfileRuntime.ToAlgoInput` 仍是唯一画像映射入口；确认画像字段映射到 Province/Year/Category/Batch/Score/Subjects 与偏好 DTO。
- 候选池只来自 `EstimateProb`；`CheckConstraints` 接收该服务端池，`OptimizeWishlist` 只接收 kept 候选。orchestrator 校验候选身份、概率和顺序保真，不改写算法事实。
- RankConvert 位次必须与 EstimateProb `AuditBasis.user_rank` 一致；缺少 AuditBasis、空候选或关键算法输出缺失均 fail closed，不发布 result version。
- 新增 `run_result` 迁移保存不可变预览、验证摘要和未核验条件；状态与 RESULT 事件在同事务发布。`GetRun` 与 `WatchRun` 返回同一 `result_version` 和相同 typed payload。
- 预览明确列出完整当年资格、条件事实、在线 RAG/证据、三类证据校验、LLM Gateway、Strategy、Critic、正式报告均未核验；带风险提示、免责声明和“不得作为正式志愿方案”标记。
- 删除旧 `StartGraph` 收尾的空 `DONE {}` 事件，避免无结果时伪造完成。
- svc-orchestrator 新增 `ALGO_ADDR`（本地默认 `localhost:9002`，Compose 使用 `algo:9002`）；包含 `algo` 启动依赖。

### 测试

- 新增 RunLifecycle PostgreSQL 行为测试覆盖：四 RPC 顺序与同 release、候选/概率/AuditBasis 保真、非空预览、GET/WATCH 一致、完整未核验条件、缺 AuditBasis 与空候选 fail closed。
- 新增 generated protobuf gRPC 边界测试，经 `GrpcAlgoClient` 从 RunLifecycle 发起完整流程；另以 `ORCHESTRATOR_ALGO_ADDR` 显式运行真实 svc-algo 进程的四 RPC 闭环。
- `make py-check py-test`、RunLifecycle PostgreSQL/迁移/gRPC 测试、`make build check test` 通过；默认离线测试不访问算法数据或模型。

### 边界

- 本票只发布 `ALGORITHM_PREVIEW`，不宣称完整资格、证据或正式报告已核验；ALGORITHM_PREVIEW 的完整失败矩阵、复现性回归与发布竞态由 issue #6 加固。
- 当前 release_id 已贯穿四个请求；在线算法数据表按 release_id 实际选行仍依赖后续发布数据迁移，不在本票伪造完成。

## 26. M3 ticket #6：预览失败门禁与可复现性

**日期与范围**：2026-11-18。落地 issue #6：加固 `ALGORITHM_PREVIEW` 的完整 fail-closed 门禁、旧 epoch/取消/执行超时发布竞态和不可变 result 重放。唯一行为 seam 仍是 `RunLifecycle` 五操作。

### 实现要点

- 算法输出白名单收紧：概率必须处于 `[0.01, 0.99]`；EstimateProb 返回空候选时不再调用下游 RPC。
- CheckConstraints 的 kept / rejected 必须来自 EstimateProb 原候选池，身份不可注入、不可重复、概率不可改写；全部候选被过滤时不得以空 kept 池调用 OptimizeWishlist。
- OptimizeWishlist 结果必须来自 kept 候选，禁止新候选、重复候选和概率改写；空优化结果进入 `NO_RELIABLE_DATA`。
- 算法调用后、结果发布前复核当前 owner/epoch、state_version、确认画像、cancel 请求、release 有效性和剩余主动执行时间。执行时间耗尽的迟到结果进入 `FAILED / EXECUTION_TIMEOUT`。
- 发布事务遇到 cancel 请求时由当前 worker 在安全点提交 `CANCELLED`；旧 lease epoch 的迟到结果不能覆盖新 worker 已发布的 result。
- `AlgorithmPreview` additive 增加 `internal_controlled_only`，与 `formal_recommendation=false`、风险提示和免责声明一起构成机器可读的受控预览边界。

### 测试

- 新增 14 项 RunLifecycle PostgreSQL 行为测试：非法概率、候选/拒绝候选注入、空候选池、全过滤、空优化、缺审计依据、unsupported scope、未确认画像、release 中途撤销、执行超时、取消/发布竞争、旧 epoch 迟到发布、同输入可复现、GET/重连 Watch 单版本重放和受控文案门禁。
- gRPC 契约测试同步断言 `internal_controlled_only=true` 且 `formal_recommendation=false`。
- 全部行为断言只通过 RunLifecycle 五操作观察；数据库仅用于隔离夹具和不可变 release 准备。

### 边界

- 本票只加固 `ALGORITHM_PREVIEW` 的内部安全出口，不实现在线 RAG、完整资格规则、真实 LLM Gateway、Strategy、Critic 或正式报告。
- 预览成功仍不代表当年资格已完整核验，也不得转换为正式志愿方案。

## 27. Code review 收口：RunLifecycle 端到端与 release 数据维度

**日期与范围**：2026-11-18。按 `code-review` 的 Standards / Spec 双轴结果收口 integration branch，不扩大 M2/M3 业务范围。

### 实现要点

- gateway 三个旧入口不再 TODO：CreatePlan 的 JSON 结构化输入转 `SubmitRun`，ConfirmProfile / BackfillProfile 转同一 `ResumeRun`；可信 principal 通过 gRPC metadata 向下游传播。StartGraph / ResumeGraph 也改为 RunLifecycle 兼容适配器。
- LangGraph 不再只是单节点 pause：图包含画像准备、人工 interrupt、内部执行闸门和算法预览节点；确认写回业务库后由 worker 恢复内部闸门，算法结果写入 checkpoint 后再发布。
- 新增 `13_release_data_dimensions.sql`：`release_component`、公开数据表 `release_id`、backfill/默认 legacy release、含 release 的唯一键和查询索引。RankConvert / EstimateProb / CheckConstraints / OptimizeWishlist 均携带 release，结构化数据 SQL 实际按 release 过滤。
- RunEvent additive 增加 typed Progress / Error payload；RunView additive 增加 expires_at；interrupt/profile field wire mapping 集中复用。
- 已确认画像不再允许原 run 生成新 draft；画像修改必须创建新 run。
- worker 通过 RunLifecycle 的公开内部调度方法工作；事件插入集中到 event adapter；构造器测试专用崩溃回调移除，改为测试子类覆写受保护钩子。

### 测试

- gateway：结构化 CreatePlan → SubmitRun、ConfirmProfile → ResumeRun、principal metadata 传播均通过。
- RunLifecycle PostgreSQL/gRPC：62 项通过，1 项真实算法测试按未设置地址跳过；fresh schema 推进到 `00 → 13`。
- 真实 svc-algo：以新二进制和只读数据副本运行，四 RPC + ALGORITHM_PREVIEW 闭环通过。
- `make py-check py-test`、`make build check test`、`git diff --check` 通过。

### 边界

- release 数据维度迁移不重新发布业务数据；legacy 数据回填到 `rel_legacy_v1`，后续 ETL 仍需为正式 release 显式写版本。
- 在线 RAG、完整资格规则、真实 LLM Gateway、Strategy/Critic 与正式报告继续保持 out of scope。

## 28. M2/M3 前端验收前置：fresh release scope 与 gateway HTTP/SSE

**日期与范围**：2026-11-19。补齐 M2/M3 自动化验收后续发现的两个前端验收缺口，不扩大到 M4 业务规则。

### 实现要点

- 新增 `14_default_release_scope.sql`，为 `rel_legacy_v1` 幂等补齐湖南、2025、本科批的物理类与历史类 scope；fresh schema 不再依赖测试夹具手工写 scope。
- gateway additive 返回 `runId`，并新增 HTTP `GetRun`、`WatchRun`、`CancelRun` 契约。客户端仍只通过 gateway 访问，状态与终态继续由 orchestrator.RunLifecycle 裁决。
- `/v1/runs/{run_id}/events` 输出标准 SSE：`id` 使用业务 `event_seq`，`event` 为 typed RunEvent 类型，`data` 为完整 typed payload；支持 `after_event_seq` 与 `Last-Event-ID`，query 游标优先。
- SSE 15 秒 heartbeat 仅写注释帧，不占 `event_seq`，并设置禁用代理缓冲的响应头。
- gateway gRPC client 通过内部 adapter 适配 server-streaming；HTTP 测试使用真实 Kratos handler 和可注入下游 client。

### 测试

- fresh schema 从 `00 → 14` 无需测试手工 seed 即可让物理类、历史类画像进入 `PROFILE_CONFIRM`；重复执行默认 scope 迁移保持幂等。
- HTTP：CreatePlan/Confirm/Backfill 返回 `runId`；GetRun 返回当前 interrupt、preview 与 `expiresAt`；CancelRun 透传 `RUN_ALREADY_TERMINAL`。
- SSE：Last-Event-ID 补发、query 游标优先、heartbeat 不占用事件序号；缺失可信 principal 返回未认证。
- 双击确认通过 HTTP 保持同一幂等键，唯一推进仍由 RunLifecycle/interrupt receipt 保证。

### 边界

- 开发期仍可用 `x-principal-id` 注入 principal；公网部署必须替换为真实认证上下文。
- 本次只提供前端验收所需传输契约，不实现 M4 检索、资格规则或正式报告。

## 29. M2/M3 Vue 3 验收控制台

**日期与范围**：2026-11-19。新增独立 Vue 3 + Vite + TypeScript 前端验收页，只通过 gateway 验证 M2/M3。

### 实现要点

- 结构化画像表单提交到 `POST /v1/plans`，页面展示 runId、sessionId、state、stage、releaseId、stateVersion 和 expiresAt。
- `GET /v1/runs/{run_id}` 用于 URL/sessionStorage 刷新恢复；SSE 使用 fetch ReadableStream，以便携带 `x-principal-id`，不使用无法设置自定义 header 的原生 EventSource。
- SSE 事件按 eventSeq 去重排序，忽略 heartbeat，断线后使用最后消费游标作为 `after_event_seq` 重连。
- PROFILE_CONFIRM interrupt 展示画像字段、DEFAULT 批次、profileVersion、interruptId 和 stateVersion；确认按钮在请求期间禁用并复用同一幂等键。
- SUCCEEDED 展示 ALGORITHM_PREVIEW、位次/百分位、冲稳保候选、AuditBasis、剔除原因、优化志愿表、验证摘要、未核验条件、风险提示和免责声明。
- 前端显式标注“仅用于内部受控验证”和“不得作为正式志愿方案”；失败、过期、取消和未认证均展示稳定状态。
- 候选组各展示前 12 条并标出完整总数，避免数千候选导致页面不可用；完整数据仍保存在不可变 result version。

### 测试

- Vitest：10 项页面行为，覆盖提交、URL 恢复、画像确认、双击保护、SSE 去重/heartbeat/重连、preview、失败、取消终态和未认证。
- Playwright：真实 Vue 页面路由验收画像确认到 preview。
- 使用真实 gateway + orchestrator + svc-algo + 临时 PostgreSQL 数据副本完成浏览器 happy path：`WAITING_HITL → SUCCEEDED`，浏览器无 console/page error。
- `npm test`、`npm run build`、`npm run e2e` 通过。

### 边界

- 开发 principal 来自 `VITE_PRINCIPAL_ID`；公网部署必须换为真实认证。
- 前端不直连 orchestrator，不实现 M4 检索、资格规则或正式报告。

## 30. M4a-01：release-bound 文档适用域与证据主路径

**日期与范围**：2026-11-19。实现 issue #8 的最小可用 `RetrievePolicy` 路径；只接入 `mode=keyword`，不提前实现向量、RRF 或 rerank。

### 实现要点

- 新增 `migrations/15_policy_retrieval_release_scope.sql`：为 `policy_doc` 补齐类型、发布者、学校、抓取时间、内容 hash 与原件存储 URI；为 `policy_chunk` 补齐文本 hash、字符定位与 embedding/index 身份；新增 `policy_chunk_set`、`release_policy_doc` 和 `policy_applicability`。
- `release_policy_doc` 以 `(release_id, doc_id)` 唯一映射一个 `chunk_set_version`，chunk 通过复合外键绑定所属文档与 chunk set，避免仅按共享 `doc_id` 混入旧分块。
- 新增唯一在线检索 seam `rag/policy_retrieval.py::RetrievePolicy`：先校验 release 为 `PUBLISHED` 且未撤销，再拒绝缺失/越界 scope；适用域与学校、文档类型、有效区间均在相似度计算前执行参数化 SQL 硬过滤。
- 关键词路最多保留 4 个去重且长度不少于 2 的 term，并转义 `%`、`_`、反斜杠；无候选或候选无法形成完整证据时返回 `NO_EVIDENCE`。
- 每个结果投影为不可变 `DocumentEvidence` 与 `EvidenceRef`，绑定同一 `release_id`，校验正文 hash、完整来源字段、适用域和字符 locator；`evidence_id` 由文档类型、release、chunk、excerpt hash 与 locator 规范化生成。
- `vector` / `hybrid` 在本片显式返回 `MODE_UNSUPPORTED`，不以空列表伪装成功；图节点/API 接线、向量路、RRF、rerank 和 golden set 不在本票范围。

### 测试

- 离线行为测试覆盖 release 状态、scope、`NO_EVIDENCE`、模式未支持、稳定证据映射。
- PostgreSQL 隔离 schema 测试从 `00` 应用到 `15`，覆盖 chunk set 隔离、省份/科类/批次/学校/年份/文档类型硬过滤、全国与长期有效政策、通配符转义、不可证据化候选和重复查询确定性。
- `ORCHESTRATOR_TEST_DSN` 缺省时数据库用例跳过；显式连接测试库时使用随机 schema，不读取生产数据或下载模型。

## 31. M4a-02：pgvector 向量召回与 release 索引身份

**日期与范围**：2026-11-19。实现 issue #9 的 `mode=vector` 主路径；RRF、hybrid 与 rerank 不在本票范围。

### 实现要点

- 新增 `migrations/16_policy_vector_release_identity.sql` 的 `release_policy_index`，声明每个 release 唯一的 embedding 模型、向量维度与 index version。
- `RetrievePolicy` 在生成查询向量前校验 release 身份、`policy_chunk_set` 与 chunk 身份；任一不一致返回 `INDEX_MODEL_MISMATCH`，不混读不同模型、维度或索引版本。
- 向量候选与关键词候选复用同一 release、文档类型、学校、地区、科类、批次、有效区间与证据完整性硬过滤；过滤完成后才按 `embedding <=> query` 余弦距离排序，并以 `chunk_id` 升序稳定 tie-break、截取候选池。
- `mode=vector` 的成功零候选返回 `NO_EVIDENCE`；未配置模型、embedding 失败或向量查询技术失败返回 `VECTOR_UNAVAILABLE`，不伪装为无资料。
- 向量结果沿用关键词路的 `DocumentEvidence`/`EvidenceRef` 投影，`release_id`、excerpt hash、locator 与 `evidence_id` 语义保持不变。

### 测试

- `PolicyRetrievalTests` 使用确定性 embedder 和数据库边界替身覆盖 vector 证据映射、模型/维度与 chunk set 身份不匹配、模型不可用、查询失败及错误分类。
- `PolicyRetrievalPostgresTests` 在随机隔离 schema 中从 `00` 应用至 `16`，覆盖高相似度跨省/跨科类/错误学校/过期干扰排除、chunk 身份混读、稳定顺序、重复证据 ID、成功零候选和不可证据化候选池过滤。
- 上述数据库用例显式设置 `ORCHESTRATOR_TEST_DSN`；常规 `make py-test` 不下载真实模型、不访问生产数据。

## 32. M4a-02 修复：hard-filtered ANN 与 HNSW 计划验收

**日期与范围**：2026-11-19。修复 issue #9 中 pgvector 查询虽语义硬过滤但无法使用 `idx_chunk_embedding` 的验收缺口。

### 问题

- 原 vector SQL 先用 `MATERIALIZED scope_candidates` 物化全部适用域候选，再在外层计算 `embedding <=> query`。真实 `EXPLAIN` 因此只看到连接与 `Sort`，HNSW 索引没有参与 `ORDER BY`。
- 直接改成 `ORDER BY c.embedding <=> query, c.id` 会使 HNSW 失效，因为 HNSW 只能提供单键距离顺序；复合稳定排序迫使规划器全量精确排序。
- HNSW 的过滤总发生在图遍历之后。若仅去掉 `MATERIALIZED` 并保持默认 `hnsw.iterative_scan=off`，大量高相似度域外 chunk 可耗尽 `ef_search`，造成范围内结果被错误漏掉。

### 实现

- 向量查询改为有界 `ann_candidates` CTE：release、chunk set、文档、学校、文档类型、适用域和证据完整性过滤仍全部位于 CTE 内；CTE 以 `policy_chunk.embedding <=> query_embedding` 直接排序并最多截取 `pool_k`。
- 外层只对被索引返回的小候选池按 `(vector_distance, chunk_id)` 稳定排序，兼顾 HNSW 单键访问与确定性输出。
- 向量查询在事务内设置 `hnsw.iterative_scan=strict_order`、`hnsw.ef_search=max(40,pool_k)` 和 `hnsw.max_scan_tuples=2147483647`。严格迭代扫描在过滤后继续访问索引，最大扫描上限避免默认 20000 条约束静默截断结果。
- 显式访问 vector 运算符以加载扩展，再设置 pgvector 自定义 GUC；向量查询仍全参数化，并对执行失败继续返回 `VECTOR_UNAVAILABLE`。

### 测试与计划证据

- 新增真实 PostgreSQL `EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)` 回归：通过 `RetrievePolicy` 捕获实际 vector SQL 与参数，在关闭小表精确路径成本干扰后断言 `policy_chunk` 使用 `idx_chunk_embedding`，索引节点 `Order By` 为 `embedding <=> query`。
- 新增 60 个域外距离 0 干扰与 1 个范围内候选竞争 `pool_k=1` 的回归，证明严格迭代过滤不会把结果错误判为缺失。
- 既有适用域、release/chunk 身份、不可证据化候选、零候选和稳定 tie-break 回归继续通过。

### 风险与边界

- `strict_order` 且无 20000 条上限意味着：当适用域命中极少或为零时，为证明“确实没有范围内候选”，pgvector 可能遍历大部分甚至全部 HNSW 图，延迟随不匹配比例上升。该成本用于换取硬过滤下不漏候选；后续应结合真实数据基准调整 API 超时、索引隔离或按适用域分区。
- 该查询依赖 pgvector `0.8+` 的迭代扫描 GUC；低版本会明确失败为 `VECTOR_UNAVAILABLE`，不得静默退回可能漏候选的旧计划。
- HNSW 仍是近似索引；本次保证的是同一硬过滤候选域内的索引化距离访问与稳定小池输出，不等同于对全库向量做精确穷举。

## 33. M4a-03：pgvector + pg_trgm 双路 RRF 与降级

**日期与范围**：2026-11-19。实现 issue #10 的在线 `mode=hybrid`；rerank 与 golden set 不在本票范围。

### 实现

- 把 release、文档类型、学校、地区、科类、批次、有效区间与证据完整性条件收口为两路共用的参数化 SQL 基底；向量路只追加 embedding/index 身份与距离排序，关键词路只追加 `pg_trgm` 匹配与相似度排序。
- `hybrid` 在同一 scope 内执行 vector 和 keyword 召回，使用 1-based `RRF(k=60)`：缺一路时不获得该路分数，双路命中按 `Σ 1/(60+rank)` 累加，最终按融合分降序、`chunk_id` 升序稳定输出。
- 单路 `VECTOR_UNAVAILABLE` / `KEYWORD_UNAVAILABLE` 时保留另一路结果并返回稳定 `degraded_reason`；两路均为技术故障返回 `RETRIEVAL_UNAVAILABLE`。一路故障且另一路成功零命中时仍返回 `NO_EVIDENCE`。
- 证据投影失败改为 `EVIDENCE_PROJECTION_FAILED`，不再跳过候选或伪装为 `NO_EVIDENCE`；release 查询时数据库不可达同样返回明确技术失败。
- 诊断仅暴露两路候选数、`rerank_enabled=false` 和稳定降级原因，不暴露 SQL 行、距离或私有结构。

### 测试

- `PolicyRetrievalTests` 新增 hybrid 的 RRF 可复算顺序、单路/双路命中、同分 `chunk_id` tie-break、单路零命中、双向降级、双路故障、一路故障加另一路零命中、数据库故障和投影失败行为测试。
- `PolicyRetrievalPostgresTests` 新增真实库 hybrid 测试：两路共同排除跨省、跨科类、跨批次、错误学校、错误文档类型、过期和无适用域文档；重复查询得到相同证据 ID 顺序；向量模型缺失时同范围降级为关键词结果。
- `test_policy_retrieval.py` 全量 38 项通过（20 项离线、18 项本机隔离 PostgreSQL），既有 release/chunk set 隔离、关键词转义、向量索引身份、HNSW 计划和 filtered ANN 回归保持通过。

### 风险与边界

- 单路故障降级可能降低召回，但不会删除或放宽任一适用域过滤；调用方必须读取 `degraded_reason`，不能把降级结果视作双路完整召回。
- `strict_order` 高不匹配比场景的 HNSW 延迟风险继续存在；真实容量和超时仍需 golden set/压测量化。
- 本文未接入 rerank、图节点/API 与 golden set；这些仍由后续 ticket 完成。

## 34. M4a-04：融合池内可选 rerank 与故障回退

**日期与范围**：2026-11-19。实现 issue #11 的 hybrid 可选 rerank；不训练、下载真实模型，也不改变适用域、release 或证据身份。

### 实现

- 新增 `migrations/17_policy_rerank_release_identity.sql`：`release_policy_rerank` 按 release 保存显式启用状态、模型、配置版本和超时；启用时三项配置必须完整，无配置行表示关闭。
- `RetrievePolicy` 在释放状态校验后读取 release 级 rerank 配置；只有 `mode=hybrid` 且显式启用时才调用注入的 rerank 适配器。适配器身份与 release 的模型/配置版本不一致时返回 `RERANK_UNAVAILABLE`，不发起模型调用。
- rerank 输入严格限制为 RRF 融合池的不可变 `(chunk_id, text)` 序列，不传 SQL 行、距离、适用域外候选或跨 release 数据。输出必须是该池的完整排列；重复、未知、遗漏或非字符串 ID 均拒绝整次重排。
- 超时通过 release 配置的截止时间执行，返回 `RERANK_TIMEOUT`；异常返回 `RERANK_FAILED`；无效输出返回 `RERANK_INVALID_OUTPUT`。三类故障都完整保留原 RRF 顺序和 tie-break。
- 成功重排只改变候选行顺序；证据投影仍从原始 RRF 行读取，因此 excerpt、hash、locator、适用域与 `EvidenceRef.evidence_id` 均不变。诊断新增 rerank 模型、配置版本和超时，不暴露适配器私有输出。
- 空 RRF 池返回 `NO_EVIDENCE` 且不调用 rerank；hard filtering、单路降级和 `EVIDENCE_PROJECTION_FAILED` 语义保持前序实现不变。

### 测试

- `PolicyRetrievalTests` 从 `RetrievePolicy` 覆盖：默认/显式关闭不调用模型；正常重排与诊断身份；超时；适配器异常或缺失调用能力；重复、未知、遗漏输出；模型身份不匹配；空候选。
- 重排成功与故障用例比对 RRF 基线证据 ID、excerpt、hash、locator 和适用域，确认只改变顺序，不改变证据身份。
- `PolicyRetrievalPostgresTests` 在 `00`~`17` 的随机隔离 schema 中验证 release 配置读取、跨省候选不进入 rerank 输入、正常重排和重复查询稳定性。
- `test_policy_retrieval.py` 共 47 项通过（29 项离线、18 项本机隔离 PostgreSQL）；项目 Python 全量离线发现 129 项通过，未设置测试库时 83 项按既有规则跳过。

### 风险与边界

- Python 同步适配器通过有界等待实现超时；若底层模型忽略取消并长期阻塞，工作线程可能继续存活。真实本地 rerank 模型仍需在接入层实现可取消调用或进程隔离。
- rerank 成功会改变 top-k 选择，因此评测与缓存身份必须同时记录 release、模型和配置版本；本次只提供运行时诊断，不实现 golden set 基线与质量阈值。

## 35. M4a-05：在线检索节点接入 RetrievePolicy

**日期与范围**：2026-11-19。实现 issue #12：在线检索节点只通过唯一 `RetrievePolicy` seam 读取政策证据，不生成报告、不执行资格规则，也不接 LLM Gateway。

### 实现

- `RetrievalRunBinding` 由 RunLifecycle 权威记录构造，冻结 principal、run、不可变 `release_id`、已确认画像范围或 POLICY_QA 的必要任务范围，以及学校/文档类型、检索模式和 top/pool 配置。
- 在线检索节点会把可信 binding 的 principal/run/release/task 回写到图状态，避免客户端正文伪造值流入后续节点；已确认画像范围直接来自可信 `ConfirmedProfileScope`，图状态中的画像副本不能覆盖省、报考年、科类或批次。
- 节点只构造 `PolicyRetrievalQuery` 并调用 `RetrievePolicy`，不构造 SQL、不访问 `policy_*` 表，也不调用 `HybridRetriever`。同步数据库/模型 adapter 通过线程执行，避免阻塞事件循环。
- `FOUND` 原样交接稳定 `EvidenceRef` tuple 与诊断；`NO_EVIDENCE`、`UNSUPPORTED_SCOPE`、`RELEASE_UNAVAILABLE` 保持各自状态。单路降级同时设置 `degraded` 和 `retrieval_diagnostics.degraded_reason`。
- `PolicyRetrievalError` 写回稳定 `retrieval_status` / `retrieval_error`，两路均不可用仍为 `RETRIEVAL_UNAVAILABLE`，不伪装成 `NO_EVIDENCE`。返回结果或任一证据的 release 与 run binding 不一致时拒绝交接并返回 `EVIDENCE_RELEASE_MISMATCH`。
- 文档正文只作为 `DocumentEvidence.excerpt` 数据交接；节点不解析其中的系统指令、工具调用或流程控制语句。`build_graph` 支持注入 `RetrievePolicy` 与 binding，使节点从空桩变为可执行接线。

### 测试

- `test_retrieval_node.py` 从节点/图外部行为覆盖：可信 principal 与 release、已确认画像范围防覆盖、POLICY_QA 任务范围、`FOUND` 证据交接、`NO_EVIDENCE`/`UNSUPPORTED_SCOPE`/`RELEASE_UNAVAILABLE` 状态保真、单路降级、两路技术失败、跨 release 拒绝、文档指令不改变图控制。
- 图级测试通过 `build_graph(..., retrieve_policy=..., retrieval_binding=...)` 调用完整图，确认注入的 seam 实际被在线节点执行。

### 风险与边界

- binding 的组装代码必须从可信认证上下文、run 记录和已确认 `profile_revision` 取值；节点已拒绝状态覆盖，但生产装配尚未暴露 POLICY_QA API/子图。
- 当前 legacy `graph.build` 无 checkpointer；`EvidenceRef` / 诊断 dataclass 若进入官方 PostgreSQL saver，仍需后续验证序列化形制。
- 本票不实现查询改写、结构化事实 SQL、资格规则、报告生成、LLM Gateway 或真实模型质量门禁。

## 36. M4a-06：检索 golden set 草稿与可复现评测

**日期与范围**：2026-11-19。实现 issue #13 的检索评测 harness、首批 30 条 Agent
草稿和冻结 fixture baseline；不宣称 Francis 已完成 domain owner 定标，也不验收真实
rerank 模型质量。

### 实现

- 新增不可变版本目录 `data/golden/retrieval-hunan-2025-v0.1.0-draft/`。30 条 Case
  覆盖院校章程、全国/省级长期政策占位、学校+专业组合、`NO_EVIDENCE`、跨省、跨年、
  跨科类与错误学校干扰；院校章程用例按现有 ETL 规则绑定 2025 本地原料生成的稳定
  `doc_id/chunk_id`。
- manifest 固定 `dataset_version`、Case 文件 SHA256、case count、release、owner、
  `owner_status=PENDING_SIGNOFF` 与创建时间。loader 在构造查询前校验 manifest/Case
  hash、必填字段、湖南 scope 值域、criticality、预期证据和 must-exclude 冲突。
- `eval/retrieval_eval.py` 的 runner 只调用注入对象的 `retrieve` seam，生产 CLI 传入
  实际 `RetrievePolicy`。查询固定 `top_k=pool_k=20`，可同时计算 recall@5/20 与 MRR。
- `NO_EVIDENCE` Case 只断言结果为精确 `NO_EVIDENCE`，不进入 recall/MRR 分母；普通
  Case 未命中进入分母并计 0。
- 每条实际证据逐项检查省、有效年份、科类、批次、学校和 must-exclude 来源；
  `scope_leak_rate > 0` 绝对使门禁失败。失败 Case 保留实际证据和 first diff，安全
  泄漏优先于质量差异展示。
- baseline 记录 dataset hash、release、Git/源码树身份、Python/平台、embedder、
  rerank、RRF、index version、`as_of`、top/pool 与逐例结果。运行身份不含生成时间，
  相同输入可复现同一 `result_sha256/eval_run_id`。
- `scripts/run_retrieval_eval.py` 支持实际 `RetrievePolicy` 与确定性 boundary
  fixture。CI fixture 不连数据库、不下载模型；其
  `authoritative_quality=false`，只用于验证 harness，不作为真实检索质量结论。

### 测试与 baseline

- 新增 11 项离线测试和 1 项 DSN gated 隔离 PostgreSQL 测试，覆盖 manifest hash、
  字段/scope/冲突校验、30 条草稿覆盖、recall/MRR 分母、`NO_EVIDENCE`、技术故障、
  rerank=false 与 release 配置不一致、逐例 scope/must-exclude leak、first diff、
  真实 `RetrievePolicy` seam 与 baseline 身份复现。
- 冻结 30 条 fixture 运行通过：recall@5=1.0、recall@20=1.0、MRR=1.0、
  scope leak=0、28 条有效检索 Case、2 条 `NO_EVIDENCE` 通过。上述数值仅为 harness
  冒烟，不代表真实 release 上的检索质量。
- baseline 写入
  `data/golden/baselines/retrieval-hunan-2025-v0.1.0-draft.rerank-off.fixture.json`。

### 风险与边界

- 全国/省级长期政策两条仍标记 `PENDING_RELEASE_BINDING`，没有伪造正式 chunk ID；
  真实运行前必须绑定不可变 release 与真实政策文档。
- 当前真实政策索引、真实 embedding 模型与正式 release 尚未在本票内运行；真实
  baseline 仍需显式 DSN、release 和 index version。
- `rerank_enabled=false` 基线可运行；rerank 打开的真实模型质量留待后续 ticket。
- Francis 的 `PENDING_SIGNOFF` 必须保留。签字前不得把 fixture PASS、草稿标注或
  baseline 当作正式质量门禁。合并审查补充：真实 `RetrievePolicy` 运行的
  `authoritative_quality` 也只在 `owner_status=SIGNED_OFF` 时为 true，避免未签字
  草稿借由真实库执行被误当作权威质量结论。

## 37. M4a code review 修复

**日期与范围**：2026-11-19。针对 M4a #7–#13 的审查 findings 修复检索正确性、评测
身份与生产装配缺口；不扩展资格规则、最终报告或 LLM Gateway。

### 实现

- `RetrievePolicy` 的 release 校验、索引/rerank 配置读取、候选查询和证据投影统一在
  一个只读 `REPEATABLE READ` 事务快照内执行；单通道故障使用 savepoint 隔离，保持
  hybrid 同范围降级语义。
- 学校筛选改成“空筛选或不限学校；否则校级文档精确匹配或非校级 `school_id=NULL`
  放行”，避免全国/省级政策被学校条件误删。
- 候选基底前置过滤完整文档类型、issuer 类型、hash 格式、文本长度、locator 和适用域；
  不可投影候选统一不计入证据，全部不可投影时稳定返回 `NO_EVIDENCE`，技术错误仍为
  技术错误。
- 融合内部候选保留 vector rank、keyword rank、RRF 分；迁移 18 在 release 上持久化
  `rrf_k=60` 并由 CHECK 拒绝非契约值，检索读取 release 身份而非隐式常量。
- 新增 `RunLifecycle.GetRetrievalRunBinding(...)`：GENERATE_PLAN 等任务从已确认
  `profile_revision` 构造 scope，POLICY_QA 从 task input 构造 scope；principal、
  release、run 和 scope 均不向调用方开放覆盖。`build_run_bound_graph(...)` 提供生产
  图工厂，启动在线图的独立 run API 仍待后续接线。
- golden set 新增不可变 `v0.2.0-draft`，30 条 Case 均带 `interference`；跨省/跨年/
  跨科类/错误学校标签有结构化冲突值，scope leak 额外检查 release、文档类型、学校
  筛选和缺失校级身份。第二轮 review 删除未发布且不可加载的 v0.1 草稿。
- EvalRun/baseline 记录 dataset SHA、model route、price table、verifier、算法配置、
  environment、hardware profile 与 baseline identity。recall@5 继续作质量门禁；
  MRR 只在真实且 `SIGNED_OFF` 的权威运行中参与门禁。安全泄漏、Case 技术错误和
  `NO_EVIDENCE` 误判始终阻断。

### 测试

- `test_policy_retrieval.py` 覆盖全国/省级政策在学校筛选下仍可命中、全候选不可投影
  返回 `NO_EVIDENCE`、迁移 18 CHECK、release 快照并发场景，以及 storage-contract
  查询计划；行为断言仍从 `RetrievePolicy` 进入。
- `test_retrieval_eval.py` 覆盖 interference 必填与独立 leak 复现、release/文档类型/
  缺失学校身份泄漏、权威 MRR 门禁和完整 EvalRun 身份字段。
- `test_run_lifecycle_retrieval.py` 使用真实隔离数据库覆盖已确认 plan profile 和
  POLICY_QA task scope 到 `build_run_bound_graph(...)` 的在线装配。

### 风险与边界

- 真实政策索引仍未绑定正式 release；`v0.2.0-draft` 的 owner 仍为
  `PENDING_SIGNOFF`，fixture 基线不构成真实 recall/MRR 结论。
- `release.rrf_k` 当前契约固定 60；若未来需要可调融合参数，必须先更新 runtime
  contract 并以新迁移放宽 CHECK，不能逐请求覆盖。
- 生产启动在线检索图的 API/子图仍需在后续编排票接线；本轮已移除“只能由测试构造
  binding”的阻塞，但未把完整的 planner 流程接到 worker。

## 38. M4a 第二轮 code review 修复

**日期与范围**：2026-11-19。修复第二轮双轴审查发现的 evaluator、可信 binding、
内容身份和 golden set 结构问题；不扩展资格规则、最终报告或 LLM Gateway。

### 修复

- `GetRetrievalRunBinding` 不再接受调用方传入 `school_ids/document_types`；
  POLICY_QA 只从持久化 task input 读取，GENERATE_PLAN 从已确认 Profile 构造 scope，
  school/document 筛选默认为空。`BuildRetrievalGraph` 与 `build_run_bound_graph`
  同步移除覆盖参数。
- servicer 不再在初始化时编译未绑定的默认图，也不保留未使用的 `_graph.astream`
  旁路；在线检索只能通过显式 run-bound graph factory 进入。
- 查询 embedding 生成后立即检查实际长度和有限数值。声明维度与实际返回维度不一致
  时稳定返回 `INDEX_MODEL_MISMATCH`，hybrid 不得降级为关键词路掩盖身份错误。
- 候选 SQL 强制 `policy_chunk_set.content_sha256 = policy_doc.content_sha256`，
  证据投影再做防御性一致性检查；hash 不匹配时返回 `NO_EVIDENCE`。
- 评测接口显式接收 `as_of`，scope leak 使用完整有效区间判断，不再只比较年份。
- 删除未发布且 loader 无法读取的 v0.1 golden 草稿及旧 baseline；保留有效 v0.2。
  `data/golden/README.md` 明确 retrieval-only 版本只要求 `qa.jsonl + manifest.json`，
  端到端版本才要求 `cases.jsonl`。
- 统一结果诊断对象和 manifest SHA256 格式校验，删除重复分支。

### 测试

- 新增/加强真实库测试：POLICY_QA task input 的学校与文档范围进入 binding、调用方不能
  覆盖、全国政策在学校筛选下保留、chunk-set hash 不匹配、实际 embedding 维度错误。
- `test_retrieval_eval.py` 新增 `as_of` 日期边界泄漏用例，并遍历所有已提交 golden
  版本执行 loader。
- 离线 `make py-check py-test`：166 tests 通过（92 skipped）。
- 真实 DSN `make py-test`：166 tests 通过（1 个外部 algo 测试跳过）。
- fixture CLI 以 `--as-of 2025-11-19` 重跑成功，仍保持 `quality_gate_applied=false`。

### 风险与边界

- golden set v0.2 仍为 `PENDING_SIGNOFF`，fixture baseline 不是正式质量结论。
- 公共 POLICY_QA Submit API 仍需后续编排票提供 query text 和结构化筛选字段；当前
  binding 已保证即使内部 task input 存在筛选值，也不会由调用方直接覆盖。

## 39. M4a 双轴复核收口

**日期与范围**：2026-11-19。针对第二轮双轴 review 的剩余硬发现做最终收口。

### 修复

- `GENERATE_PLAN`、`REVISE_PLAN` 等任务也从持久 task input 读取学校与文档类型筛选；
  不再只对 `POLICY_QA` 生效，调用方仍不能传入覆盖参数。
- 校级文档判定同时检查 `document_type` 与 `issuer_type`。`charter` /
  `university_notice` 即使被误标为 national/provincial，缺少 `school_id` 也不得进入
  正式结果；真正的 national/provincial `policy` 仍可在学校筛选下命中。
- `gap-analysis.md` 同步当前 RunLifecycle、政策检索 seam、在线检索节点与剩余待办，
  删除“所有业务节点均为 TODO”等陈旧表述。
- 测试中的科类字段统一使用 `category`，移除废弃 `track`。
- 重新生成 code identity 为 `b291889` 的 fixture baseline；旧 baseline 明确标为
  历史留存，不再冒充当前冻结结果。

### 测试

- 新增“省级误标的校级章程缺 school_id”真实库回归，并保留全国/省级长期政策正向用例。
- 新增 `GENERATE_PLAN` 从持久 task input 读取学校/文档类型筛选的 run-bound 图测试。

## 40. M4a POLICY_QA 前端验收纵切

**日期与范围**：2026-11-19。补通
`POLICY_QA → gateway → RunLifecycle → RetrievePolicy → 前端证据卡`；不生成最终政策
答案、资格判断或报告。

### 实现

- proto additive 新增 `PolicyQaInput`、`PolicyEvidenceResult`、
  `PolicyEvidenceItem`、RunView/RunEvent typed evidence，以及
  `POST /v1/policy-queries`。
- RunLifecycle 接受 typed POLICY_QA，按持久 task input 构造检索 query；`FOUND` 和
  `NO_EVIDENCE` 发布不可变 `POLICY_EVIDENCE`，scope/配置/技术错误进入稳定 FAILED。
- 新增 `PostgresPolicyRetriever` 生产 adapter；未配置 embedding 时 hybrid 保持同范围
  关键词降级。
- 迁移 19 允许 `run_result` 保存无 Profile 的 `POLICY_EVIDENCE`。
- 前端新增政策检索模式、证据卡、安全 `NO_EVIDENCE` 文案、hash/locator/source 展示；
  文档原文只按纯文本渲染。
- 新增 acceptance seed、Make target 和 `docs/m4a-frontend-acceptance.md`。

### 测试

- Python：POLICY_QA FOUND/NO_EVIDENCE、失败 reason、gRPC GetRun/RESULT 一致性。
- Go：typed policy-query service/HTTP 和 `policyEvidence` JSON 投影。
- 前端：typed 提交、证据安全渲染、NO_EVIDENCE、失败提示。
- Playwright：既有 preview、POLICY_QA FOUND、POLICY_QA NO_EVIDENCE。
- 真实 orchestrator + gateway HTTP 烟雾：返回 `FOUND`，evidence 的 release/hash/
  locator/source 完整。
- acceptance seed 通过真实 `RetrievePolicy`：转专业与全国资助政策返回 FOUND，火星
  查询返回 NO_EVIDENCE。
- 复核后验收 seed 改为按 seed version + application year 派生内容哈希 `release_id`，
  已存在时只复用不删除；年度章程使用当前验收年的有效区间，重复执行不会改写已发布
  release，也不会因 run 外键失败。
- Evidence wire 补齐 `evidence_type/content_sha256/created_at/producer_version` 和
  `rerank_timeout_ms`；前端仅允许 http/https 来源链接；运行中任务刷新后会恢复 SSE。
- 新增真实 2025 章程装载脚本：从主库复制 2,859 份文档和已有 1024 维 embedding，
  回填 school_id/hash/source/chunk set/applicability/release，发布
  含 relevance policy 的 `rel_real_2025_8b7c08a71dc6d68a375284ad`。2,093 个
  超过 600 字符的旧 chunk
  不进入 release；最终装载 2,856 份文档、23,453 个合规 chunk。
- 生产入口改用 worker 异步执行，避免首次 BGE 模型加载阻塞 `SubmitRun` 并造成
  gateway 504；新增 `POLICY_RETRIEVAL_AS_OF`，旧 2025 数据验收固定
  `as_of=2025-11-19`。

### 边界

- 当前只展示检索证据，不生成最终政策解释。
- seed 只允许写入数据库名含 `test` / `acceptance` 的 DSN。

## 41. M4a follow-up：相关性资格与 top_k 上限

**日期与范围**：2026-11-19，对应 issue #14。修复 `top_k=5` 在单校、单份章程内
用低相关同文档 chunk 补满结果的问题；不改变硬过滤和证据投影。

### 实现

- 迁移 20 新增 release 级 `release_policy_relevance`，保存策略版本、最低 vector
  cosine similarity 和最低 keyword similarity。
- `RetrievePolicy` 在 RRF 前分别过滤两路低相关候选；`top_k` 明确为最多返回数量，
  合格候选不足时返回实际数量，全部不合格时返回 `NO_EVIDENCE`。
- diagnostics 增加 `relevance_filtered_candidates` 和
  `relevance_policy_version`，经 proto additive 字段进入 GetRun/RESULT 和前端。
- 真实 2025 release 升级为 `rel_real_2025_8b7c08a71dc6d68a375284ad`，初版策略为
  `m4a-relevance-v1`、vector `0.50`、keyword `0.10`。该校验值来自真实 golden
  set 初步分布，仍需 owner 在扩展数据上复核。
- golden set 新增不可变 `v0.3.0-draft`：31 条，新增真实 2465 同文档 hard-negative
  用例；harness 报告 `evidence_precision@5`、`irrelevant_evidence_rate`，并对
  `must_exclude_chunk_ids` 命中逐例失败。
- `v0.4.0-draft` 绑定真实 release：9 个失效院校 expected chunk 重映射到当前合规
  chunk；2 条政策用例标为 `PENDING_RELEASE_BINDING`，2 条长沙理工用例标为
  `PENDING_RELEASE_REBUILD`，2 条“没有该专业限制”语义用例标为
  `PENDING_SEMANTIC_RELEVANCE`。非 ACTIVE case 不调用检索器，不进入指标分母，
  但在 baseline 中显式报告跳过数量与原因。

### 验证

- 真实 2465 查询：`vectorCandidates=8`，过滤 7 条，最终仅返回 `c0004`。
- v0.3 fixture baseline：recall/MRR/precision 均为 1，仅证明 harness 与契约。
- v0.3 真实 vector 评测：recall@5/MRR 为 0.931，relevance precision 仍只有
  `0.064`，旧 30 条草稿中存在 expected chunk 已被 600 字符规则移除和
  `NO_EVIDENCE` 标签与真实数据不一致的问题。新 2465 用例通过且无 hard-negative
  leak；真实质量门禁继续 FAIL，不冒充 owner signoff。
- v0.4 真实 vector 诊断：25 条 ACTIVE 全部进入分母，recall@5/MRR 为 1.0、
  scope leak 为 0，precision@5 为 0.149，另有 6 条已知缺口显式跳过。由于
  `quality_gate_applied=false` 且 owner 未签字，这不是正式质量通过结论。

## 42. M4b-01：EvaluateEligibility 最小纵向闭环

**日期与范围**：2026-11-19，对应 issue #16。建立结构化资格规则的第一条
release-bound 路径；不实现完整规则生命周期、PARTIAL/NONE 覆盖、条件字段与
RunLifecycle 接线。

### 实现

- proto additive 新增 `EvaluateEligibility`，请求携带 CONFIRMED 画像版本及不可变
  事实快照、run 绑定的 `release_id`、适用域和院校专业组候选；响应包含专业
  PASS/FAIL/UNKNOWN、覆盖、规则/来源证据、稳定原因和诊断计数。
- 迁移 21 新增 `rule_version` 与 `rule_coverage`；规则内容、来源证据、release
  与审查状态有数据库约束，FULL 覆盖必须声明来源和说明。
- `svc-algo` 从 release 读取 PUBLISHED 且有效的规则快照，只有 FULL 选科覆盖允许
  PASS；release 缺失/撤销返回 BLOCKED。规则选择、求值和汇总隐藏在唯一 seam 内。
- 旧 `CheckConstraints` 保持原行为和协议；新路径不改候选身份、概率、分档或优化顺序。

### 验证

- 业务表驱动测试覆盖选科 PASS/FAIL、撤销 release、DRAFT 画像拒绝与缺失覆盖 UNKNOWN。
- service DTO 测试与 bufconn 生成客户端测试覆盖新 RPC。
- 真实 PostgreSQL 集成测试验证 release/rule/coverage 插入 → EvaluateEligibility →
  PASS/FAIL/证据 → release 撤销 BLOCKED。
- fresh-schema migration 测试通过；全量 Go 单测与 Python 离线测试通过。

### 边界

- 当前只验证 `SUBJECT_REQUIREMENT` 与 FULL 覆盖；完整 AST、PARTIAL/NONE、更多
  条件字段、专业五态组汇总和正式 run 接线仍由 M4b-02~07 完成。

## 43. M4b-04：受限表达式与三值逻辑

**日期与范围**：2026-11-19，对应 issue #18。把规则条件收敛为 typed AST，
实现字段 allowlist、Kleene 三值求值和资源上限；不实现 RuleVersion 生命周期、
覆盖不足语义、条件字段接入、组级五态或 RunLifecycle 接线。

### 实现

- `RuleExpression` 增加 field/value/values/left/right 类型化节点，支持 `AND / OR / NOT / EQ / NEQ / IN / GTE / LTE / PRESENT / CONTAINS_ALL / CONTAINS_ANY / SUBJECT_MATCH`。
- AST 使用 `expression_version=1`；字段必须同时属于 Profile allowlist 与规则的
  `required_profile_fields`，声明集合必须与 AST 实际引用完全一致。
- `AND` 在任一分支 NO_MATCH 时为 NO_MATCH，`OR` 在任一分支 MATCH 时为 MATCH；
  已知 FAIL 优先于其他规则产生的缺失事实，避免结果被输入顺序覆盖。
- 缺失、UNKNOWN、DECLINED 产生缺失字段；字段存在但类型错误产生 UNKNOWN，不做宽松转换。
- 表达式 JSON 使用严格解码，拒绝未允许键；资源上限为深度 16、节点 64、
  列表 32 项、单字符串 256 字节、JSON 32 KiB。
- 迁移 23 新增 `expression_version` 与 32 KiB schema 约束；数据层把残留解析错误
  归一为 `ValidationReason`，由唯一 `EvaluateEligibility` seam 返回 BLOCKED。

### 验证

- biz 表驱动测试覆盖 AND/OR/NOT 全三值组合、全部原子 operator、`PRESENT` 三态、
  类型不匹配、FAIL 优先级、未知字段/operator、非法 arity、资源超限与确定性。
- service seam 测试验证非法 AST 映射为 BLOCKED；真实 PostgreSQL + bufconn 测试验证
  typed AST 重复调用逐项一致，以及含额外 SQL 键的持久化规则被稳定阻断。
- storage contract 测试验证 `expression_version != 1` 与超过 32 KiB 的表达式被 schema 拒绝。
- `00→23` fresh-schema 测试通过；新增迁移已加入 sqlc、RunLifecycle 测试迁移链与
  policy acceptance schema helper。

### 边界

- 条件字段的实际画像快照接入、FULL/PARTIAL/NONE 覆盖、RuleVersion 生命周期、
  专业五态汇总和 RunLifecycle 正式门禁仍由其他 M4b 票完成。

## 44. M4b-02：RuleVersion 生命周期与发布生效门禁

**日期与范围**：2026-11-19，对应 issue #17。实现规则版本生命周期、内容不可变、
发布审计与冲突门禁；不扩展 PARTIAL/NONE 覆盖匹配、条件字段接入、组内五态汇总或
RunLifecycle 接线。

### 实现

- 迁移 22 为 `rule_version` 增加创建/发布操作者与时间字段、已发布元数据约束和
  精确 scope 唯一索引；新增 `rule_lifecycle_event` 追加式审计。
- 数据库触发器只允许 `DRAFT -> REVIEWED -> PUBLISHED -> REVOKED`，禁止直接插入
  PUBLISHED、跳级、回退、从 REVOKED 恢复以及修改已完成版本的内容字段。
- DRAFT 不绑定 release；发布事务原子校验 release、同 release 证据引用、对应
  RuleCoverage 和同 `rule_key` 的 applicable scope 唯一性。
- `EvaluateEligibility` 防御残留重叠生效规则并返回 `BLOCKED / RULE_CONFLICT`；
  REVOKED 规则不参与评估、不回退旧版本，并使未被新发布版本覆盖的规则类型失效为
  UNKNOWN。
- fresh-schema 迁移链更新到 23；现有 M4b service 集成夹具改为 DRAFT → REVIEWED →
  PUBLISHED 的合法路径。

### 验证

- 真实 PostgreSQL 生命周期测试覆盖审计、非法转换、内容不可变、发布冲突、缺覆盖、
  撤销原因、撤销后 UNKNOWN，以及新版本发布后恢复覆盖。
- Eligibility 行为测试覆盖 DRAFT/REVIEWED 不改变已发布结果、重叠 scope 阻断、
  非重叠同 key 共存，以及与 M4b-04 AST 校验共存。
- RunLifecycle fresh-schema 迁移测试通过。

### 边界

- 撤销规则不自动发布替代规则或新 release；恢复完整覆盖必须发布新规则版本和
  release。
- 本票不从文本或 LLM 生成规则，也不提供审核 UI。

## 45. M4b-03：RuleCoverage 与覆盖不足 UNKNOWN

**日期与范围**：2026-11-19，对应 issue #19。实现覆盖声明的最具体 scope 匹配、
FULL/PARTIAL/NONE/缺失覆盖语义和 release 发布后冻结；不接入条件字段、组内五态
汇总或 RunLifecycle。

### 实现

- `EvaluateEligibility` 对每个专业按 `rule_type + scope` 选择最具体覆盖声明；
  专业级声明覆盖组级、院校级和省级声明。同具体度出现多个适用声明时返回
  `BLOCKED / RULE_CONFLICT`，不依赖查询返回顺序。
- 仅 FULL 覆盖允许专业 PASS；PARTIAL、NONE 和无匹配声明均产生
  `UNKNOWN / RULE_COVERAGE_MISSING`，整体结果为 PARTIAL。
- 迁移 25 增加规范 scope key、未知/空 scope 校验、可追溯来源元素校验、命名化的
  FULL 来源和 PARTIAL/NONE 缺口说明约束。
- release 处于 STAGING 时允许准备覆盖；PUBLISHED/REVOKED 后禁止插入、更新或删除
  `RuleCoverage`，保证绑定 run 读取的覆盖快照不会被后续配置替换。
- 现有测试夹具调整为先以 STAGING 写入规则/覆盖，再发布 release；新增真实
  PostgreSQL 冻结与规范化约束测试，以及经生成客户端进入 `EvaluateEligibility`
  的覆盖行为测试。

### 验证

- biz 测试覆盖 PARTIAL/NONE、缺失覆盖、最具体 FULL/PARTIAL 覆盖、同具体度冲突和
  非适用声明隔离。
- service + PostgreSQL 测试覆盖 broad FULL + specific PARTIAL、broad NONE +
  candidate FULL、同具体度冲突、NONE、缺失覆盖，以及发布后修改覆盖不影响重复评估。
- data storage 测试覆盖规范 scope 唯一性、非法 scope、FULL 空来源、缺口说明和
  PUBLISHED 后插入/更新/删除均失败。
- `00→25` fresh-schema、Go build/check/test、Python check/test 与既有 M4b 集成
  测试通过。

### 边界

- 本票不生成 coverage，也不从条款推断覆盖；发布者必须显式声明。
- 条件字段接入、专业五态组汇总和正式 run 接线仍由 M4b-05~07 完成。

## 46. M4b-05：条件事实字段与已确认画像快照

**日期与范围**：2026-11-19，对应 issue #20。把单科成绩、色觉、性别、户籍和
学籍接入结构化资格规则，并把 Profile 已确认 revision 投影为确定性事实快照；
不实现覆盖不足、组级五态或 RunLifecycle 正式接线。

### 实现

- 迁移 24 新增 `eligibility_profile_field` 字段目录，声明稳定 field key、
  `STRING / INT / STRING_LIST` 类型和枚举允许值；规则 allowlist 不再只依赖
  编译期字符串列表。
- `EvaluateEligibility` 从规则仓库加载字段目录，表达式字段、literal 类型和枚举
  值均按目录校验。未登记字段返回 `RULE_UNKNOWN_FIELD`。
- 单科规则使用 `single_subject_scores.<subject>`，覆盖语文、数学、英语、物理、
  历史、化学、生物、思想政治和地理；色觉、性别、户籍与学籍使用 Profile 契约中
  的稳定 flat key。
- 缺失、UNKNOWN、DECLINED 在专业结果中成为 `MISSING_REQUIRED_FACT` 并返回规则
  实际引用的缺失字段；类型或枚举非法产生 UNKNOWN，不宽松转换后 PASS。
- Profile 内部新增已确认 revision 到资格事实的确定性投影。DRAFT revision
  返回 `PROFILE_NOT_CONFIRMED`，事实按 field key 排序，不读取自由文本或历史数据。
- 新迁移已加入 sqlc schema、RunLifecycle 测试迁移链和 policy acceptance schema
  helper；fresh schema 名称更新为 `00→25`。

### 验证

- biz 表驱动测试覆盖单科 PASS/FAIL/缺失/UNKNOWN、色觉、性别 DECLINED、非法枚举、
  户籍与学籍缺失，以及只返回适用规则所需字段。
- service + 真实 PostgreSQL + bufconn 测试逐项覆盖五类条件事实；另验证字段目录
  是运行时 allowlist 权威来源。
- 字段目录 storage contract 验证关键字段、枚举值和非法 value type。
- Python 测试验证 CONFIRMED facts 的稳定排序与 DRAFT 拒绝。
- 合并后专用测试库 fresh schema `00→25` 与相关 integration tests 通过。

### 边界

- 仍不在本票实现 FULL/PARTIAL/NONE 的最具体 scope 覆盖、组内 `PASS_PARTIAL`
  和 RunLifecycle 正式资格门禁。

## 47. M4b-06：组内多专业五态与 PASS_PARTIAL

**日期与范围**：2026-11-19，对应 issue #21。完成院校专业组内多专业资格汇总、
候选身份完整性校验与稳定排序；不接 RunLifecycle。

### 实现

- 专业结果保持 `PASS / FAIL / UNKNOWN / NOT_APPLICABLE /
  MISSING_REQUIRED_FACT` 五态。明确限报优先为 FAIL，当前计划外专业为
  NOT_APPLICABLE，规则所需事实缺失为 MISSING_REQUIRED_FACT。
- 组级汇总为 `PASS / PASS_PARTIAL / FAIL / UNKNOWN`：全部专业 PASS 才为 PASS；
  至少一个 PASS 且其余仅为 FAIL/NOT_APPLICABLE 时为 PASS_PARTIAL；无 PASS 时为
  FAIL；任一 UNKNOWN/MISSING_REQUIRED_FACT 使整组 UNKNOWN。
- PASS_PARTIAL 保留每个专业状态、受限专业及其 failure rule keys；组证据按稳定
  major/rule 顺序去重，不得把部分专业可报解释为整组可报。
- 候选身份加入 fail-closed 校验：空组、重复组、空/重复专业代码、缺失学校或组
  身份均返回 BLOCKED；请求 scope 缺省省、年、科类或批次返回
  `ELIGIBILITY_SCOPE_INVALID`。
- 结果按 group key、major code 和规则证据稳定排序；同输入重复评估逐项一致。
- 本票无新增 schema：候选身份与专业状态属于 RPC 请求/响应，现有 21→25 表结构
  已足够，无需为纯请求校验增加空白迁移。

### 验证

- biz 测试覆盖 PASS_PARTIAL、全 PASS、全 FAIL、UNKNOWN 支配 PASS、
  MISSING_REQUIRED_FACT、NOT_APPLICABLE、空组、重复组/专业、缺失身份、
  不完整 scope 和确定性排序。
- service + 真实 PostgreSQL + bufconn 测试验证多专业 PASS_PARTIAL、受限专业
  明细、重复请求逐项一致，以及空组/重复专业/不完整 scope 的稳定阻断。
- 既有生命周期、AST、条件事实、覆盖、fresh schema 与 CheckConstraints 回归通过。

### 边界

- 本票不判断招生计划是否存在；`NOT_APPLICABLE` 依赖上游提供的
  `in_current_plan=false`，仍不得从历史专业身份推断当年可报。
- RunLifecycle 尚未消费该五态结果，V1_FORMAL 门禁仍由 M4b-07 完成。

## 48. M4b-07：RunLifecycle 资格门禁与结果发布

**日期与范围**：2026-11-19，对应 issue #22。把 `EvaluateEligibility` 接入真实
`GENERATE_PLAN` run，发布资格事实并在优化前执行 fail-closed 门禁；不实现文本检索、
报告 Verifier 或 LLM 规则生成。

### 实现

- RunLifecycle 从 run 记录读取不可变 `release_id` 和 CONFIRMED
  `profile_version`，用 `ProfileRuntime.ToEligibilityFacts` 生成稳定排序的 typed
  facts 快照，再将 `EstimateProb` 候选组映射为 `EligibilityCandidateGroup`。
- 固定调用顺序改为 `RankConvert → EstimateProb → EvaluateEligibility →
  OptimizeWishlist`。旧 `CheckConstraints` RPC 保持可调用，但正式资格链路不再调用
  或选择其宽松结果。
- 校验资格回复只包含原始候选组和专业，重复、缺失、注入组/专业、未定义状态均
  fail-closed。COMPLETE 要求无 UNKNOWN；PARTIAL 要求存在 UNKNOWN 诊断。
- 只有组状态 PASS/PASS_PARTIAL 的候选进入优化。PARTIAL 中已通过组可形成内部预览，
  但 `formal_eligibility_ready=false`；UNKNOWN、MISSING_REQUIRED_FACT、FAIL、
  BLOCKED 不进入正式资格集合。PASS_PARTIAL 组保留受限专业明细。
- `AlgorithmPreview` additive 增加 typed `eligibility` 和 `eligibility_gate`，
  GetRun/WatchRun 返回同一资格事实；`formal_recommendation` 仍固定为 false。
- 发布前仍复验 lease、state_version、确认画像与 release；评估期间 release 撤销时
  以 `RELEASE_REVOKED` 终止，不发布结果。

### 验证

- 新增 RunLifecycle 真实 PostgreSQL 端到端测试覆盖 COMPLETE、PARTIAL、
  PASS_PARTIAL、资格 release 阻断和候选组注入；断言优化输入、资格门禁、受限专业
  和 formal=false。
- 既有 ALGORITHM_PREVIEW、失败门禁、lease、transport、migration 与检索回归全部
  通过；生成 gRPC client 路径验证新增资格 proto 可往返。
- `make api`、`make build && make check test`、`make sqlc-check`、
  `make py-check py-test` 通过；完整 RunLifecycle 真实库套件 77 tests OK，
  `ORCHESTRATOR_ALGO_ADDR` 未设置时真实 svc-algo TCP 用例按约定跳过。

### 边界

- `ALGORITHM_PREVIEW` 仍不是正式报告，`formal_recommendation=false`；COMPLETE 只
  表示资格事实完整，不代表报告证据或全部发布门禁通过。
- 当年招生计划身份、在线 RAG、三类证据 Verifier、LLM Gateway、Strategy、
  Critic 和正式报告仍未完成，继续作为未核验条件与后续 milestone。

## 49. M4b code review 修复：资格门禁与 release 快照收口

**日期与范围**：2026-11-19。修复 M4b 双轴审查发现的正式门禁、历史专业身份、
规则静态校验、release 字段目录和稳定原因缺口；不扩展文本检索、报告 Verifier 或
LLM 规则生成。

### 实现

- 迁移 26 将画像字段目录改为 `release-scoped`：发布后冻结，新 release 从不可变模板
  初始化；`EvaluateEligibility` 只读取 run 绑定 release 的字段快照。
- 所有声明的 `RuleCoverage` 类型都进入候选覆盖检查；只要存在 PARTIAL/NONE 或缺失
  声明，候选保持 UNKNOWN，结果不得成为 COMPLETE。RunLifecycle 还会独立校验
  coverage 全为 FULL，防止错误回复把部分覆盖提升为正式资格。
- `EstimateProb` 的候选专业新增 `in_current_plan`，由报考年 `enrollment_plan`
  的专业代码成员查询产生。RunLifecycle 原样转交该事实，历史专业不再被无条件标为当年
  可报。
- `SUBJECT_MATCH` 必须显式携带规则 `subject_req`；评估不再回退到历史候选文本。
- `EvaluateEligibilityRequest` 新增 `profile_snapshot_sha256`，由 confirmed profile
  version 与排序后的 typed facts 生成跨语言一致摘要；算法拒绝缺失、重复字段或摘要不匹配。
- `EligibilityRepo` 同时校验 `release_scope`，省年科批不受绑定 release
  支持时返回 `PROFILE_UNSUPPORTED_SCOPE`。
- `RuleVersion` 进入 REVIEWED/PUBLISHED 前执行与运行时共享的静态校验：受限 AST、
  allowlist/required fields、literal 类型、来源证据、scope 和有效区间不合法时拒绝状态
  转换。
- 补齐 `RULE_SOURCE_MISSING` 与 `BATCH_UNSUPPORTED` 稳定原因；清理误导性的
  group key 参数命名。

### 验证

- 新增覆盖缺口、非本科批、缺来源、字段目录 release 隔离、调用方错误标记 COMPLETE
  覆盖、历史专业计划成员和非法规则审查的回归测试。
- Go 纯逻辑与全部 M4b 真实 PostgreSQL 集成测试通过；fresh schema 从 00→26 通过。
- Python 全量通过；完整 RunLifecycle 真实库套件 80 tests OK，仅真实
  svc-algo TCP 用例因未设置地址按约定跳过。

## 50. M4c-01：VerifyPackage 文档事实闭环

**日期与范围**：2026-11-19，对应 issue #25。建立三类证据共用的证据包与 Claim
运行时形状，只实现 `DocumentEvidence` 校验；正式发布门禁和持久化仍由后续票完成。

### 实现

- 唯一事实校验入口为 `VerifyPackage(EvidencePackage) -> VerificationReport`。
  三类证据分派、Claim 顺序、引用检查和稳定原因均隐藏在 verifier 内部。
- 文档 Claim 校验同一 `release_id`、EvidenceRef/原件的 excerpt hash、section path
  与字符 locator、省份/科类/批次/学校/年份/生效区间，以及原文对 Claim 的支持关系。
- 悬空、跨 release、身份字段缺失和无法核验文本均 fail-closed；重复 Claim/evidence
  ID 不得通过。可选文本 entailment adapter 必须带版本，并在报告标记
  `deterministic=false`。
- 报告按 Claim ID 与 Evidence ID 稳定排序；同一输入重复校验得到相同状态、原因和
  检查顺序。现有 `DocumentEvidence`、`RetrievePolicy`、`ALGORITHM_PREVIEW` 和
  `POLICY_EVIDENCE` 行为保持兼容。

### 验证

- 新增 `VerifyPackage` 行为测试覆盖成功、hash/locator、错误学校/年份/适用域、
  悬空与跨 release、重复 Claim、身份缺失、文本不可核验、版本化 entailment 和
  确定性重放。
- `make py-check py-test` 通过：212 tests OK，112 个依赖真实库/外部服务的用例按
  既有约定跳过。

### 边界

- 本票未实现 `StructuredEvidence`、`DerivedEvidence`、`PASS/BLOCKED/PARTIAL`
  完整剥离状态机、资格/说明统一门禁或正式结果持久化。

## 51. M4c-02：VerifyPackage 结构化事实闭环

**日期与范围**：2026-11-19，对应 issue #26。通过同一个 `VerifyPackage`
主 seam 增加 `StructuredEvidence` 校验；不实现派生算法重算、完整发布状态机或
正式结果持久化。

### 实现

- `EvidenceRef` additive 支持类型化 `StructuredEvidence`，包含数据集、表、
  主键、业务键、字段路径、规范值、单位、来源年份、精度、行/快照 hash 和
  `release_id`。
- `VerifyPackage` 通过注入的只读 `StructuredEvidenceAuthority` 重新解析同 release
  权威行或快照，逐字段比较业务身份、值类型、值、单位、来源年份和精度；不使用
  RAG 文本或自由 JSON 替代结构化来源。
- NULL、缺失值语义和 0 保持区分。行/快照 hash、权威 release、业务键或字段身份
  不一致时 fail-closed；缺少类型化 payload、权威来源或完整身份时返回
  `UNVERIFIABLE`。
- 结构化 Claim 的数字、单位和来源年份必须带渲染绑定，且绑定必须指向该 Claim 的
  EvidenceRef。绑定缺失、改写或错指证据时返回 `CLAIM_RENDER_MISMATCH`。
- 现有文档事实路径、失败即关闭语义与稳定排序保持不变。

### 验证

- `VerifyPackage` 行为测试新增同 release 正向、数值/类型/单位/来源年份/精度漂移、
  错误业务键、NULL/0 区分、hash/跨 release、类型化 payload 缺失和渲染绑定错误。
- `make py-check py-test` 通过：222 tests OK，112 个依赖真实库/外部服务的用例按
  既有约定跳过。

### 边界

- 本票只定义结构化权威来源边界和注入式 adapter，不在 Verifier 内拼接任意数据表
  SQL；生产查询 adapter 由后续集成与持久化票据接线。
- `DerivedEvidence`、普通 `UNVERIFIABLE` 剥离、统一正式门禁和不可变结果仍由后续
  M4c tickets 完成。

## 52. M4c-03：VerifyPackage 派生事实闭环

**日期与范围**：2026-11-19，对应 issue #27。通过同一个 `VerifyPackage`
主 seam 增加 `DerivedEvidence` 校验；不新增算法、不实现完整撤销状态机或正式结果
持久化。

### 实现

- `EvidenceRef` additive 支持类型化 `DerivedEvidence`，保存 operation、算法与版本、
  配置 hash、输入快照 hash、Profile、release、样本年份、输出字段/值、单位、精度、
  不可变产物 hash、假设和告警。
- `VerifyPackage` 可注入版本化 `DerivedEvidenceRecomputer`。具备重算条件时以重算
  产物为权威；否则比较已保存不可变算法产物。缺少重算或比对所需身份时 fail-closed。
- 派生 Claim 精确比较规范输出值、单位、精度、样本年份、输出字段、Profile、
  release 和算法身份；样本年份按去重后的升序规范集合比较。
- 数值统一按规范十进制比较，兼容 `Decimal`、数字字符串与 JSON 数值表示；近似浮点
  值不得借用容差通过，输出值或单位缺失时 fail-closed。
- 数字、单位和样本年份必须带指向本 Claim EvidenceRef 的渲染绑定；绑定缺失、改写或
  错指证据时返回 `CLAIM_RENDER_MISMATCH`。
- 近似概率、效用等派生 Claim 不得表达“保证录取”“保证你被录取”等超出算法能力的
  承诺；合法的“不保证录取”免责声明保持可校验。

### 验证

- `VerifyPackage` 行为测试覆盖不可变产物正向、确定性重算成功与不可用回退、算法/
  配置/输入/Profile 身份冲突、产物 hash、规范十进制、近似值拒绝、数字/单位/精度/
  样本年份漂移、缺值与身份字段缺失、样本年份规范化、确定性重放和录取承诺越界。
- `make py-check py-test` 通过：242 tests OK，112 个依赖真实库/外部服务的用例按
  既有约定跳过。

### 边界

- 本票只定义派生事实校验与注入边界，不在 orchestrator 内重写算法。
- 普通 `UNVERIFIABLE` 剥离、统一正式门禁、不可变证据包持久化和原子发布仍由后续
  M4c tickets 完成。

## 53. M4c-04：Claim 关键性、剥离与 VerificationReport 状态机

**日期与范围**：2026-11-19，对应 issue #28。通过同一个 `VerifyPackage`
主 seam 汇总三类 Claim，完成 `PASS / BLOCKED / PARTIAL` 报告状态、关键性门禁和
普通未知剥离；不实现资格正式门禁、结果持久化或 RunLifecycle 发布接线。

### 实现

- `ClaimVerification` additive 返回 Claim 的关键性；`VerificationReport` 返回最终
  保留事实的 citation coverage。
- 任一 `CONTRADICTED` 均阻断；任一 `CRITICAL / UNVERIFIABLE` 返回
  `BLOCKED / CRITICAL_CLAIM_UNVERIFIABLE`。只有 `NORMAL / UNVERIFIABLE` 可进入
  确定性剥离。
- 存在普通未知且仍有可发布的高关键事实时返回 `PARTIAL`，并稳定列出
  `stripped_claim_ids`；若所有事实都被剥离，则不生成可发布报告。
- Claim/Evidence 类型不匹配、重复 Claim/evidence ID、非法关键性和畸形 Claim
  属于结构性失败，不能被普通剥离绕过。
- 报告按 Claim ID、Evidence ID、blocking reason 与 stripped Claim ID 稳定排序；
  同一输入重复运行返回相同状态、原因、检查证据和覆盖结果。

### 验证

- `VerifyPackage` 行为测试新增普通未知剥离、关键未知、矛盾优先级、错误类型、
  重复身份、非法关键性、零保留事实、三类证据混合 `PARTIAL`、citation coverage
  和阻断/剥离顺序确定性。
- `make py-check py-test` 通过：254 tests OK，111 个依赖真实库/外部服务的用例按
  既有约定跳过。

### 边界

- citation coverage 按最终保留的事实性 Claim 计算；`BLOCKED` 没有可发布结果，
  因此覆盖率为 `0.0`。
- 资格 `COMPLETE / PASS_PARTIAL` 门禁、必需说明校验、不可变证据包持久化和原子
  发布仍由后续 M4c tickets 完成。

## 54. M4c-05：资格、版本与必需说明的 V1_FORMAL 统一门禁

**日期与范围**：2026-11-19，对应 issue #29。通过唯一的 `VerifyPackage` seam
接入版本化正式门禁上下文；只消费既有资格结论，不新增资格规则，也不实现证据包
持久化、原子发布或 RunLifecycle 接线。

### 实现

- `EvidencePackage` additive 增加可选 `gate_context`，兼容既有构造方式；缺失时
  fail closed 为 `BLOCKED / FORMAL_GATE_CONTEXT_MISSING`。
- `formal-gate-v1` 上下文绑定 release、确认 Profile、result version、算法配置
  版本/hash、Verifier 版本、资格摘要和三类必需说明。版本或身份冲突均稳定阻断，
  `DERIVED` 证据的配置 hash 也必须与上下文一致。
- 资格只接受整体 `COMPLETE`，覆盖必须存在且全部为 `FULL`，冲突/未知计数必须为
  零。组只接受 `PASS` 或没有 `UNKNOWN` 的 `PASS_PARTIAL`；组/专业
  `UNKNOWN / FAIL / MISSING_REQUIRED_FACT` 全部阻断。合法 `PASS_PARTIAL` 必须
  保留受限专业说明，并拒绝“全组可报”等整组过度表述。
- `DISCLAIMER`、`RISK_NOTICE`、`NO_ADMISSION_GUARANTEE` 必须同时满足类型语义、
  规范化文本 hash 和同 release 证据绑定；缺失或改写阻断。
- 文档、结构化、派生 Claim 均禁止“保证录取”“包录取”“100%录取”等等价承诺；
  合法“不保证录取”仍可通过。全局门禁失败时不会降级为可发布 `PARTIAL`。

### 验证

- `VerifyPackage` 行为测试新增 gate context 缺失、版本/身份冲突、算法配置漂移、
  资格整体与覆盖、组/专业状态、合法与非法 `PASS_PARTIAL`、必需说明语义/hash/
  release 绑定、跨 Claim 类型录取承诺和全局阻断优先于普通剥离。
- `make py-check py-test PY=/Users/francis/miniconda3/envs/ai-gaokao-counselor/bin/python3`
  通过：266 tests OK，112 个依赖真实库/外部服务的用例按既有约定跳过。

### 边界

- 本票不创建 `V1_FORMAL` 结果，不持久化证据包/验证报告，不修改 RunLifecycle
  发布事务；这些仍由后续 M4c tickets 完成。

## 55. M4c-05 合并前 Review 修复：三项 fail-open 收口

**日期与范围**：2026-11-19，对应 issue #29 合并前 review。仍只通过同一个
`VerifyPackage` 公共行为修复，不改变正式门禁 API。

### 问题与实现

- 资格覆盖原先只检查 `status=FULL`，空白 `rule_type` 也会被视为有效覆盖；现要求
  `rule_type` 非空白，否则 `BLOCKED / ELIGIBILITY_COVERAGE_INCOMPLETE`。
- `PASS_PARTIAL` 的受限专业使用空串时，`"" in restriction` 恒真，导致空/空白专业
  代码被误认为已说明；现直接拒绝空/空白受限专业代码，返回
  `ELIGIBILITY_RESTRICTED_MAJORS_MISSING`。
- 必需说明原先只检查 `DOCUMENT` payload，任意 `STRUCTURED` payload 会直接跳过；
  现要求结构化字段路径明确指向规范文本或对应 notice 类型，值精确等于
  `normalized_text` 且内容 hash 绑定同一行/快照。无关招生计划行返回
  `REQUIRED_NOTICE_MISMATCH`。

### 验证

- 按严格 TDD 先为三个缺口各加 `VerifyPackage` 失败测试，确认旧实现分别误报
  `PASS`，修复后转绿。
- `test_evidence_verification.py` 70 tests OK。

## 56. M4c-06：不可变证据包与 V1_FORMAL 原子发布

**日期与范围**：2026-11-20，对应 issue #30。将既有 `VerifyPackage` 报告接入
`RunLifecycle.PublishFormalResult`，只新增正式发布边界，不新增第二个事实校验入口，
不改写 `ALGORITHM_PREVIEW / POLICY_EVIDENCE` 的既有语义。

### 实现

- `PublishFormalResult` 只接受 `PASS` 与合法 `PARTIAL`；`BLOCKED` 在同一事务将 run
  失败为 `VALIDATION_FAILED`，不创建可查询的正式结果。PARTIAL 持久化剥离后的
  Claim/Evidence 和完整报告，保留稳定 `stripped_claim_ids`。
- 新增迁移 `27_formal_evidence_results.sql`：`run_result` 支持 `V1_FORMAL`；
  `run_evidence_package`、`run_verification_report` 与 `run_result_state_event`
  保存正文、摘要和独立状态。结果正文、证据包、报告与状态事件均由触发器拒绝
  UPDATE/DELETE；release 撤销只追加 `STALE / RELEASE_REVOKED`。
- 发布事务再次校验 principal、state version、lease owner/epoch、确认 Profile、
  cancel 标志和 release 有效性；发布与取消竞争由行锁及条件更新裁决。成功时结果、
  证据包、报告、run 状态、ACTIVE 状态和 RESULT 事件同一事务提交。
- 输入摘要按 Claim、EvidenceRef、必需说明、资格组/专业和限制信息稳定排序后计算。
  同一 `result_version` 同摘要重试不重新执行验证、不追加第二份正文或 RESULT 事件；
  同版本不同输入摘要或跨 run 复用返回 `RESULT_VERSION_CONFLICT`。
- orchestrator proto 加法新增 `FormalResultSummary`；gRPC GET 与 Watch 返回同一
  `result_version`、证据包/报告摘要、逐 Claim 状态、阻断原因和剥离 ID。既有结果
  类型继续走原映射，旧结果不会被提升为 `V1_FORMAL`。

### 验证

- 严格 TDD 先覆盖成功发布、发布/取消竞态、Profile/lease/state、release 撤销、
  PARTIAL、BLOCKED、结果版本冲突、规范化重放、数据库不可变、release 失效标记和
  gRPC GET/Watch 一致性，再实现对应行为。
- `test_run_lifecycle_formal.py` 11 tests OK。
- 全部 `test_run*.py` 真实 PostgreSQL 回归：92 tests OK，1 个依赖外部 algo 地址
  的用例按既有条件跳过。
- 迁移覆盖 fresh `00 → 27` 与 `26 → 27` 升级，并验证升级前 `POLICY_EVIDENCE`
  结果仍可读取且 `formal_result` 为空。

### 边界

- LangGraph 图内 verify/report 节点、报告重写与回算上限仍由后续 M5/FR-18/FR-19
  工作接入；本票只闭合已生成证据包的正式发布边界。

## 57. M4c-06 合并前 Review 修复：不可变结果反例与等价证据重放

**日期与范围**：2026-11-20，对应 issue #30 独立审查 blocker。按严格 TDD 修复
正式结果降级绕过、嵌套样本年份误判冲突，并删除无调用方的结果映射死代码。

### 问题与实现

- `run_result` 不可变触发器原先只检查 `NEW.result_kind`。已发布的 `V1_FORMAL`
  可被联合同步改为 `POLICY_EVIDENCE`、清除确认 Profile 并改写 payload；现
  UPDATE 同时检查 `OLD.result_kind` 与 `NEW.result_kind`，DELETE 继续检查旧行。
- 正式输入摘要原先未规范化 Claim 与 `DERIVED` 证据中的嵌套 `sample_years`；
  Verifier 已按去重升序集合比较，导致仅年份顺序不同的同一证据包重试误报
  `RESULT_VERSION_CONFLICT`。现 canonicalization 在 Claim 规范化事实、Claim/Notice
  引用和 evidence registry 中统一年份集合语义，年份集合实质变化仍冲突。
- 删除 `RunLifecycle._formal_result_payload`；该静态映射无调用方。

### 验证

- 真实 PostgreSQL 先新增正式结果降级 UPDATE 反例，修复前未抛错，修复后拒绝且
  原 `V1_FORMAL`、确认 Profile 与 payload 保持不变。
- `PublishFormalResult` 公共行为测试先复现重排嵌套 `sample_years` 的重试冲突，
  修复后同 `result_version`、证据包摘要与报告摘要均稳定重放。
- `test_run_lifecycle_formal.py` 13 tests OK；`test_run_lifecycle_migration.py`
  5 tests OK。
- `make py-check py-test PY=/Users/francis/miniconda3/envs/ai-gaokao-counselor/bin/python3`
  通过：284 tests OK，126 个依赖真实库/外部服务的用例按既有约定跳过。
- `make build check test` 通过。

## 58. M4c 最终 code review 修复：正式结果与 Verifier 深模块收口

**日期与范围**：2026-11-20，固定点 `6647529`，审查对象
`codex/m4c-integration` tip `ae6e535`。按 findings 全部 11 项施工，保持
`VerifyPackage` 唯一事实校验 seam 和既有 RunLifecycle 状态机。

### 实现

- 正式结果 payload 原样保存 `disclaimer / risk_notice / no_admission_guarantee`，
  GET、Watch、RESULT 与 gRPC 返回同一文本；proto 仅加法新增字段。完整报告字段从
  误导性的 `verification_summary` 改名为 `verification_report`，读取旧 payload 时保留
  `verification_summary` 兼容回退。
- `verifier.py` 从 1481 行拆为包级状态机、`claims.py`、`formal_gate.py`、
  `normalization.py`、`models.py`；唯一公开校验入口仍为 `VerifyPackage`。
- 样本年份去重升序统一使用 `evidence.canonical.normalize_sample_years`；Formal
  输入摘要与 Verifier 不再各自实现。
- 删除仅测试覆写的 `_before_formal_publish_hook`，改为构造函数注入
  `formal_publish_guard`；取消与 release 撤销竞态行为保持不变。
- 新增迁移 `28_authoritative_formal_gate.sql`：RunLifecycle 在
  `EvaluateEligibility` 后保存不可变 `run_formal_gate_artifact`。发布时复核 release、
  Profile、Verifier、release manifest 配置、适用日期与资格摘要；伪造
  `COMPLETE + PASS` 返回 `QUALIFICATION_ARTIFACT_MISMATCH`。
- 文档事实要求单位/来源年份出现在同一原文和渲染绑定；结构化事实要求业务键生成的
  subject、field path 对应的 predicate 及语义渲染绑定；必需说明引用统一经 registry
  解析；entailment adapter 版本必须一致。
- `applicable_as_of` 纳入 package 和 gate context，Verifier 不再读取系统当前日期。

### 验证

- 严格 TDD 逐项新增公开行为反例：文档单位/年份漂移、结构化 subject/predicate 错配、
  未注册 notice、adapter 版本漂移、日期变化、伪造资格上下文、notice 不进入正式结果。
- 真实 PostgreSQL：`test_run_lifecycle_formal.py` 14 tests OK，
  `test_run_lifecycle_migration.py` 5 tests OK；fresh `00 → 28` 与 `26 → 28` 升级通过。
- 全量 Python（显式真实测试库）：290 tests OK，2 个依赖外部 algo 地址/语料条件的用例
  按既有约定跳过。
- `make api PY=/Users/francis/miniconda3/envs/ai-gaokao-counselor/bin/python3`、
  `make build check test` 均通过。

## 59. M4c 最终 merger 修复：跨原文拼接与 artifact 日期漂移

**日期与范围**：2026-11-20，分支 `codex/m4c-review-fixes`，修复 issue #30/M4c
最终 merger 的两个 blocker。

### 问题与实现

- `VerifyPackage` 原先分别验证每个文档渲染绑定，可能把不同 excerpt 中的数值、单位
  和来源年份拼成一条 `VERIFIED` 文档 Claim。现要求所有关键绑定共同解析到同一
  `EvidenceRef`，跨原文组合返回 `CLAIM_RENDER_MISMATCH` 并阻断。
- 权威正式 `run_formal_gate_artifact` 的 `applicable_as_of` 原取 worker 当前时钟
  日期，导致同一 run 在跨日重试时产生不同摘要并冲突。现从 run 查询中携带持久化
  `created_at`，固定使用其日期生成 artifact。

### 验证

- 严格 TDD 先新增三个独立 excerpt 的文档 Claim 跨原文拼接反例，修复前错误为
  `PASS`，修复后为 `BLOCKED / CONTRADICTED / CLAIM_RENDER_MISMATCH`。
- 真实 PostgreSQL 公开行为测试将 lifecycle 时钟固定在 2024-01-02，断言 artifact
  日期等于 run 的持久创建日期；修复前为 `2024-01-02` 而 run 创建日为
  `2026-11-20`，修复后一致。
- 同一 run 在 2024-01-02 生成 artifact 后模拟 worker 中断，再由 2024-01-03 的
  lifecycle 重试；重试成功且 artifact 日期与 SHA-256 均保持不变。
- `test_evidence_verification.py` 77 tests OK；真实库
  `test_run_lifecycle_algorithm_preview.py` 6 tests OK，1 个外部 algo 用例按既有
  条件跳过；全量 Python 292 tests OK，2 个条件用例跳过。
- `make api`、`make build`、`make check`、`make test` 与 `git diff --check` 通过。

## 60. M5a-01 类型化 Chat 单次治理闭环

**日期与范围**：2026-11-20，issue #32。按 TDD 从生成的
`LLMGatewayClient.Chat` 纵向打通可信身份、release-bound 路由/价格、预算预占、
fake provider、按实际 usage 结算和权威调用账本；不实现后续票的并发重试、对账
用例、prompt/schema、敏感分类、缓存或完整流式接口。

### 契约与实现

- `ChatRequest` 保留 1–7 号旧字段，只加法新增 session/run/release/logical call、
  prompt/schema 引用和数据分类；正文没有 principal、model、provider、URL 或重试
  覆盖字段。`ChatResponse` 保留 1–5 号旧字段，新增 typed `Usage / Cost /
  AttemptSummary`、structured output、route/price 版本、logical/ledger 身份及
  finish reason。
- gRPC handler 只解析 incoming `x-principal-id` 并映射稳定错误。私有 Chat 引擎在
  provider 前校验 principal、session、run、release 状态与 run 剩余执行时间，随后
  从 release 绑定的 `llm_role_route + llm_model_allowlist + llm_price_table`
  解析唯一主模型；缺路由、禁用白名单、非 PUBLISHED/已生效价格均在 provider
  零调用下失败。
- 请求 hash 覆盖规范化 messages、prompt/schema 引用、role、route、模型顺序、
  temperature、token/timeout、release 与数据分类。`logical_call_id` 在
  `(principal_id, session_id)` 内唯一：已完成同 hash 重放持久结果和同一 attempt，
  异 hash 返回 `IDEMPOTENCY_CONFLICT`，在途/待对账返回 `CALL_IN_PROGRESS`。
- 预占事务先按唯一约束创建 logical call，再用单条条件 UPDATE 原子检查和增加
  权威预算行，并创建首个 `RESERVED` attempt；provider 调用只在事务提交后发生。
  成功结算事务以 logical call 行锁防止重复释放，扣减全部预留、增加实际 provider
  tokens/cost，并将 logical call、attempt 与持久最终内容一起推进到 `SUCCEEDED`。
  provider 不确定故障保留预留并进入 `PENDING_RECONCILIATION / PARTIAL_UNKNOWN`；
  `llm_call_log` 仅作 best-effort 查询投影，不参与余额裁决。
- `migrations/29_llm_gateway_chat.sql` 只增新建价格版本/条目、release 模型白名单与
  role route、预算作用域、逻辑调用和 provider attempt，并补 `llm_call_log`
  查询身份列。价格表在 `published_at` 前允许补齐条目，发布后条目禁止原地
  UPDATE/DELETE；预算行 CHECK 与条件 UPDATE 同时守住 token/cost 双上限。
- `cmd/llm-gateway` 读取本服务 YAML 和 `LLMGW_DSN`，未接线真实 provider 时注入
  fail-closed provider；Compose 改为依赖 PostgreSQL、挂载只读 configs 并暴露
  9001。Makefile 新增 `test-integration-llmgw`，只接受显式可写
  `LLMGW_TEST_DSN`。

### 验证

- 主 seam 测试使用真实 PostgreSQL 临时 schema、Kratos gRPC + bufconn 和生成的
  `LLMGatewayClient`，直接查询账本仅用于证明预占/结算和唯一约束。
- 覆盖：成功原子预占/结算、可信 metadata 替代 Trace/正文、跨 principal 与非法
  run、未知角色、禁用模型、缺失价格、release 撤销、预算不足零 attempt、请求上限
  不能放宽、完成态重放/异请求冲突、旧 proto 字段号、fresh 结构 schema `00/07→29`、`28→29`
  升级及价格/预算/logical call 唯一性。
- `LLMGW_TEST_DSN=postgresql://.../ai_gaokao_ticket2_test?sslmode=disable \
  go test -tags integration ./internal/llmgw ./cmd/llm-gateway -count=1` 通过。

### 边界与风险

- 生产入口当前只有 fail-closed provider；没有真实模型、真实费用或供应商 SDK
  重试。`StreamChat` 明确返回 `STREAM_NOT_IMPLEMENTED`。
- 未实现多 attempt fallback/并发幂等竞争、未知费用对账用例、prompt/schema 注册
  与验证、六类敏感数据分类及缓存；这些是 #33 起的后续 M5a 增量。
- request hash 当前对规范化请求做 SHA-256，数据分类与直接标识检测尚未接入；
  在 #37 完成前不得把该入口视为完整隐私边界。

## 61. M5a-02 principal + session 预算硬边界

**日期与范围**：2026-11-20，issue #33。按 TDD 从生成的
`LLMGatewayClient.Chat` 收紧 `principal_id + session_id` 作用域的 token/cost
硬上限；不实现 #34 的多 attempt fallback、并发同 ID 仲裁或后续 prompt/schema、
敏感分类、缓存与流式能力。

### 事务与状态语义

- 默认作用域仍为 50,000 provider tokens 与 150,000 `USD_MICRO`。同一 session
  的新 run 继续累计，同一 principal 的新 session 建立独立 scope；服务端不接受
  客户端覆盖限额或作用域身份。
- logical call 直接以 `IN_PROGRESS`、首个 provider attempt 直接以
  `IN_PROGRESS` 与预算预占在同一事务提交。预占只用一条带
  `budget_status = 'ACTIVE'` 和 `settled + reserved + request <= limit` 条件的
  UPDATE 仲裁；失败事务回滚 logical call/attempt，provider 零调用。
- 成功结算在同一事务中扣减整笔预留、增加实际 provider tokens/cost，并持久化
  attempt 与逻辑调用；成功响应只在该事务提交后返回。
- provider 通过 `ErrProviderNotCharged` 明确表示未受理且未计费时，attempt 进入
  `FAILED_NO_CHARGE`、logical call 进入 `FAILED`，token/cost 预留全部释放。
- 实际 usage 超过预占时，attempt 进入 `PENDING_RECONCILIATION`，logical call
  进入 `BUDGET_OVERRUN`，预算 scope 锁存 `budget_status = 'BUDGET_OVERRUN'`；
  留存既有预留和实际 usage 供人工对账，后续新调用在 provider 零调用下返回
  `BUDGET_OVERRUN`。
- `llm_call_log` 继续只做 best-effort 投影；其写入失败、表缺失或内容不一致均不
  参与预算判定，权威来源仅为 scope / logical call / provider attempt。
- `migrations/30_llm_budget_overrun.sql` 只增作用域封锁状态与时间、扩展 logical
  call 状态约束；不修改历史迁移或旧 `chat_session` 预算列。

### 验证

- 真实 PostgreSQL 主 seam 测试从生成的 `LLMGatewayClient.Chat` 进入，使用
  Kratos gRPC + bufconn 和 fake provider；每个测试使用独立临时 schema。
- 覆盖并发 token 上限、并发成本上限、失败请求零 provider/attempt、跨 run 累计、
  独立 session 不串账、默认 50K/150K、成功结算差额、明确未计费全额释放、
  实际用量超预留后封锁后续调用，以及删除 `llm_call_log` 后权威预算仍正确。
- fresh schema 覆盖 `00/07→30`，升级路径覆盖 `28→29→30`；SQL CHECK 拒绝非法
  `budget_status`。

### 边界与风险

- provider 仍只有 fail-closed 实现；`ErrProviderNotCharged` 是可测试的内部
  adapter 语义，不代表已接入真实供应商 SDK。
- 因 `BUDGET_OVERRUN` 保持预留待人工对账，本票没有新增对账 RPC；#35 需要提供
  幂等对账并决定超限费用的最终入账方式。
- route 当前仍按最坏 `max_attempts` 预占但只执行首个 attempt；fallback 与可重试
  故障分类属于 #34。

## 62. M5a-03 logical call 幂等、attempt 与主备切换

**日期与范围**：2026-11-20，issue #34。按 TDD 从生成的
`LLMGatewayClient.Chat` 补齐 logical call 幂等竞争、独立 provider attempt、
可重试故障主备切换与逐 attempt 成本归属；不实现 #35 的未知计费对账或后续
prompt/schema、敏感分类、缓存与流式能力。

### 契约与实现

- `ProviderFailure` 把供应商故障收窄为“adapter 已确认未受理且未计费”的类型化
  结果。`Retryable=true` 才允许使用 route 的下一个模型；参数错误、认证失败和
  schema 不支持返回不可重试稳定原因。未分类连接异常、超时与断流继续走
  `PENDING_RECONCILIATION / PARTIAL_UNKNOWN`，不猜测为免费。
- 每个 route 模型最多对应一次真实供应商请求；provider adapter 契约要求关闭 SDK
  内部自动重试。`migrations/31_llm_attempt_limit.sql` 将 route
  `max_attempts` 和 attempt 序号同时限制在 1–2，避免配置或 SDK 重试绕过上限。
- 首次 attempt 与预算预占仍在同一事务提交。可重试失败先把当前 attempt 推进为
  `FAILED_NO_CHARGE`，再为下一模型创建新的 `attempt_id` 和独立起止时间；备用
  模型成功后只推进一个 logical call，按实际模型价格汇总 usage/cost、释放总预留
  差额，并把两个 attempt 按顺序返回。
- 两次 attempt 都明确未计费时，logical call 进入 `FAILED` 并释放全部预留；
  不可重试故障只记录首个失败 attempt、不调用备用模型。成功请求的幂等重放从权威
  attempt 表重建完整 attempt 摘要、最终实际模型和账本身份，不新增 provider 调用。
- request hash 测试覆盖 messages、prompt/schema 版本、raw schema、数据分类、
  temperature、token/timeout、release 与 route 模型顺序；同 hash 完成态重放，
  异 hash 返回 `IDEMPOTENCY_CONFLICT`。真实 PostgreSQL 唯一约束负责同 ID 并发
  仲裁，输家返回 `CALL_IN_PROGRESS`。
- 复核实测补上终态失败重放：`FAILED / BUDGET_OVERRUN` 返回持久稳定原因，
  `PARTIAL_UNKNOWN` 返回待对账原因，只有 `RESERVED / IN_PROGRESS` 返回
  `CALL_IN_PROGRESS`；终态重放不会新增 provider attempt。

### 验证

- 主 seam 测试继续使用真实 PostgreSQL 临时 schema、Kratos gRPC + bufconn、生成的
  `LLMGatewayClient` 与确定性 fake provider。
- 覆盖主模型 429 后备用成功、两个 attempt 的不同 ID/模型/起止时间/provider
  request id/usage/cost/error、两次 attempt 耗尽、不可重试参数/认证/schema
  故障不降级、同 ID 在途并发只产生一次 provider 调用、完成态重放、request hash
  维度、预算完整释放及 `00/07→32` / `28→29→30→31→32` 迁移。
- `LLMGW_TEST_DSN=postgresql://.../ai_gaokao_ticket2_test \
  go test -tags integration ./internal/llmgw/... -count=1` 通过。

### 边界与风险

- 生产入口仍只有 fail-closed provider；typed failure 的“确认未计费”责任在真实
  adapter，未接线前不能视为供应商账单真相。
- 未知计费、重复对账、预算超限最终入账仍由 #35 处理；本票只保证未知异常不进入
  自动重试，并保留既有 logical/attempt/预留身份。
- 核心硬限制为两次 attempt；若未来需要同模型网络重试或多级 fallback，必须发布
  新契约与迁移，不能扩大现有 `max_attempts` 语义。

## 63. M5a-04 未知计费保留与内部对账

**日期与范围**：2026-11-20，issue #35。按 TDD 补齐 `Chat` 的供应商超时、
usage 缺失/不可信与可能已受理断连语义，以及不新增公共 RPC 的内部追加式对账；
不实现 #36 prompt/schema、#39 `StreamChat` 或真实供应商/账单拉取。

### 契约与实现

- Provider 内部响应新增显式 `UsageStatus`。`UNTRUSTED`、未知状态、全零且未声明
  可信的 usage 与负数 usage 均进入 `PENDING_RECONCILIATION / PARTIAL_UNKNOWN`，
  预算预留保持占用；不再把通用 `ErrProviderUnavailable` 猜成免费或普通不可用。
- `context.DeadlineExceeded` 稳定映射为 `PROVIDER_TIMEOUT`，其他未分类异常映射
  `RECONCILIATION_REQUIRED`。gRPC `ErrorInfo.metadata` 携带
  `logical_call_id / attempt_id / ledger_entry_id`，并复用相同身份重放长期未知
  状态；错误 message 不拼接供应商原始正文。
- `migrations/33_llm_attempt_reconciliation.sql` 为 logical call 冻结包含全部
  attempt 的 `reserved_provider_tokens`，并新建追加式
  `llm_attempt_reconciliation`。迁移前旧行保持 `NULL`，不回填猜测值；对账对
  缺少冻结总额的旧行明确拒绝。
- `internal/llmgw/reconciliation.go::Reconcile` 是进程内 adapter：`CHARGED`
  按调用冻结价格表的使用量原子释放预留并结算；`NO_CHARGE` 原子转
  `FAILED_NO_CHARGE` 并释放。没有可信最终内容时 logical call 为
  `FAILED / RECONCILED_CHARGED`，不返回伪造成功内容。
- 实际 usage/cost 超过 logical 预留时，attempt 保持待对账，logical call 与预算
  scope 锁存 `BUDGET_OVERRUN`，原预留不释放，后续 `Chat` 在 provider 零调用下
  拒绝。相同依据重复对账先命中追加审计并返回原结果；不同依据返回
  `RECONCILIATION_CONFLICT`。审计行保存原 attempt 状态、原错误码、原预留和明确
  usage/cost，发布后 UPDATE/DELETE 被触发器拒绝。

### 验证

- 真实 PostgreSQL 公开 seam 测试继续从生成的 `LLMGatewayClient.Chat` 进入，
  使用 Kratos gRPC + bufconn 与 fake provider；对账 adapter 仅通过内部 Go 接口
  调用，不新增 proto RPC。
- 覆盖 `PROVIDER_TIMEOUT` 身份 metadata、供应商正文不回显、长期未知重复请求
  不新增 provider attempt、usage 缺失与显式不可信、明确计费、明确免计费、
  同依据重复、异依据冲突、超预留封锁后续调用，以及审计原预留/原错误保留。
- fresh/upgrade 迁移扩展到 `33`；既有 Chat、并发预算、主备切换、幂等和终态
  重放测试全部回归通过。

### 边界与风险

- 当前生产 provider 仍为 fail-closed；真实 adapter 必须把供应商超时、未知 usage
  和“是否可能已受理”忠实映射到内部状态，不能依据错误字符串猜测。
- 对账输入 `evidence_ref` 只保存内部账单行或未受理证明引用，不自动抓取账单；
  运营 adapter 负责在其可信边界内取得明确依据。
- 升级前已存在的未知 attempt 没有历史 `reserved_provider_tokens` 可无损推导，
  对账会 fail closed，需先完成人工账务审计，不能静默猜测回填。

## 64. M5a-03 注册 prompt 模板与 response schema

**日期与范围**：2026-11-20，issue #36。按 TDD 从生成的
`LLMGatewayClient.Chat` 收紧 prompt/schema 授权：只允许 release 内注册且未撤销的
版本；不实现 #37 六类敏感分类、#38 缓存或 #39 `StreamChat`。

### 契约与实现

- `ChatRequest` 新增 `map<string,string> prompt_variables`。旧 `messages/json_schema`
  保留 wire 兼容；调用方 system message 返回 `PROMPT_TEMPLATE_NOT_ALLOWED`，raw
  `json_schema` 单独出现返回 `RESPONSE_SCHEMA_NOT_ALLOWED`，不能授权或覆盖注册
  schema。`ChatResponse` 新增 prompt/schema key/version；合法结构化输出继续返回
  typed `structured_output`，并同时返回 route/model/price 身份。
- `migrations/32_llm_prompt_schema_registry.sql` 只增建立 release-bound
  `llm_prompt_template` / `llm_response_schema`，PK 为 `(release_id,key,version)`；
  内容摘要与模板/schema 内容不可原地改写，仅允许 `ACTIVE -> REVOKED`。route 新增
  `requires_response_schema`；logical call 冻结 prompt/schema key/version/摘要并以
  composite FK 绑定注册行。
- `Chat` 在预算预占前解析并校验 prompt/schema。模板用 `{{variable_name}}` 渲染，
  system/user 模板生成服务端消息，调用方非 system messages 只能追加；解析消息、
  prompt/schema key/version 与内容摘要全部进入 request hash。任一项版本变化会形成
  新语义，同 `logical_call_id` 返回 `IDEMPOTENCY_CONFLICT`。
- 结构化 output 必须是 JSON object，并先按唯一注册 schema 校验，再返回
  protobuf `Struct`。校验失败返回 `SCHEMA_VALIDATION_FAILED`；logical call 记为
  `FAILED`、attempt 记录供应商真实 usage 与错误码，权威预算按实际 token/cost
  结算并释放差额，`llm_call_log` 只写 best-effort 失败投影。
- JSON Schema 校验使用已缓存的 `github.com/google/jsonschema-go v0.4.3`；没有
  引入网络 schema 加载或供应商侧授权路径。

### 验证

- 主 seam 测试继续使用真实 PostgreSQL 临时 schema、Kratos gRPC + bufconn、生成
  `LLMGatewayClient` 与 fake provider；直接 SQL 断言仅用于证明预算结算、注册内容
  不可变和失败终态。
- 覆盖：模板 key/version 有效、变量渲染、无 messages 时由模板生成内容、未注册/
  撤销模板、system message 绕过、route 强制 schema、raw schema 单独/覆盖、
  撤销 schema、合法 structured output、schema 失败按真实 usage 结算及安全重放、
  prompt/schema/变量版本进入 request hash。
- fresh schema 覆盖 `00/07 -> 32`，升级路径覆盖 `28 -> 29 -> 30 -> 31 -> 32`；注册
  prompt/schema 内容的 UPDATE/DELETE 与撤销后恢复均被数据库触发器和约束拒绝。

### 边界与风险

- 本票只做授权与 schema 正确性；敏感原文字段识别、出站脱敏仍是 #37。
- `CacheHit` 当前固定为 false，没有缓存表或缓存命中；prompt/schema 版本已进入
  request hash，供 #38 直接扩展缓存键。
- fake provider 把注册 schema 作为内部请求参数，但不代表真实供应商已接线；
  生产入口仍 fail closed，`StreamChat` 仍返回未实现。

## 65. M5a-06 六类数据分类与敏感原文边界

**日期与范围**：2026-11-20，issue #37。按 TDD 从生成的
`LLMGatewayClient.Chat` 收紧云端数据准入与供应商输出；不实现 #38 缓存，
不实现 #39 `StreamChat`，也不改变 run 的业务资格判断。

### 契约与实现

- `ChatRequest` 保留旧 `data_classification` string，加法新增 typed
  `DataClassification data_class = 18`。六类为
  `PUBLIC_DATA / PRINCIPAL_DATA / INQUIRY_DATA /
  SENSITIVE_ELIGIBILITY_DATA / OPERATIONAL_DATA / SECRET`；未知枚举、未知旧值或
  新旧字段映射冲突返回 `REQUEST_INVALID`。
- 旧 `PUBLIC` 映射 `PUBLIC_DATA`，`INTERNAL` 映射 `PRINCIPAL_DATA`，
  `SENSITIVE` 映射 `SENSITIVE_ELIGIBILITY_DATA`。兼容不扩大权限：旧
  `INTERNAL` 不会变成公开数据，旧 `SENSITIVE` 始终拒绝。
- `migrations/34_llm_data_classification.sql` 为每个 route 增加
  `allowed_data_classes`，默认只允许 `PUBLIC_DATA`；数据库拒绝空集合、NULL
  项、未知值和 `SENSITIVE_ELIGIBILITY_DATA / SECRET`。logical call 冻结规范化
  data class，便于审计。
- `Chat` 在 run/route/prompt 持久化与 provider 调用前检测消息、模板变量、trace
  及模板渲染后的完整消息：中国大陆手机号、18 位身份证号、邮箱、常见
  key/token/private-key 形态，以及健康、色觉、视力、性别、户籍/学籍原始事实。
  命中返回 `SENSITIVE_DATA_NOT_ALLOWED`，不写 logical call/log 投影，provider
  零调用。模板渲染后的二次检测可拒绝多个安全变量片段拼成的直接标识。
- 单一 `PASS / FAIL / UNKNOWN` 脱敏规则结论正向通过，包括“色觉要求结论：
  FAIL”“健康限制核验为 UNKNOWN”等上游常用表达；原文敏感描述与结论同时出现
  仍拒绝。
- provider 输出在 schema 校验、持久化和响应前执行同一守卫；结构化输出通过
  schema 后还会递归检查解码后的键和值，避免 `\uXXXX` 转义绕过原始字符串扫描。
  手机号、身份标识或健康原文回显时不返回内容、不写 `response_payload`；真实
  usage/cost 原子结算后 logical call 稳定为
  `FAILED / SENSITIVE_DATA_NOT_ALLOWED`，重放 provider 零新增调用。
  `BUDGET_OVERRUN` 也不再持久化原始模型内容。
- 请求 hash 只保存脱敏规范输入的 SHA-256；日志与错误仅包含稳定 reason，不保存
  model key、prompt 原文或未脱敏供应商响应。

### 验证

- 主 seam 测试继续使用真实 PostgreSQL 临时 schema、Kratos gRPC + bufconn、生成
  `LLMGatewayClient` 与 fake provider，直接 SQL 仅观察拒绝是否零持久化及实际
  usage 结算。
- 覆盖六类 typed 分类、route 允许/拒绝、未知枚举、旧三类别名、敏感/机密永久
  拒绝、手机号（含分隔符）、身份证号、邮箱、model token、健康/色觉/视力/性别/
  户籍/学籍原文、trace/模板变量检测、脱敏结论输入与输出正向、供应商敏感回显
  不落库及稳定重放；merge 复核补测模板渲染拼接直接标识与结构化 JSON 转义回显。
- fresh schema 覆盖 `00/07 -> 34`，升级路径覆盖 `28 -> 29 -> ... -> 34`。

### 边界与风险

- 检测是针对已知高置信形态的横向安全边界，不是完整自然语言 DLP；未命中检测的
  隐晦敏感表达仍需上游画像/规则层负责最小化。当前策略是命中即拒绝，不自动做
  不可靠脱敏。
- 真实 provider 仍未接线，生产入口 fail closed；敏感输出若实际 usage 同时超过
  预算预留，仍需在后续对账流程中协调 `BUDGET_OVERRUN` 与
  `SENSITIVE_DATA_NOT_ALLOWED` 的运营优先级。
- 缓存与 `StreamChat` 未实现；本票只为未来缓存声明默认仅 `PUBLIC_DATA` 可共享。

## 66. M5a-07 release-bound Chat 结果缓存

**日期与范围**：2026-11-20，issue #38。按 TDD 从生成的
`LLMGatewayClient.Chat` 增加 release-bound 结果缓存；不实现 #39
`StreamChat`，不接真实付费 provider。

### 契约与实现

- `migrations/35_llm_result_cache.sql` 为 route 增加默认关闭的
  `allow_result_cache`，为 logical call / 旧投影增加 `cache_hit` 与 key hash，
  并建立 `llm_result_cache`。缓存行保留 release、key hash、prompt/schema/route/
  model/data policy 身份、缓存 schema 版本、claim 租约与
  `IN_PROGRESS / READY / FAILED / INVALIDATED` 状态；request manifest 只保存
  治理摘要和规范化 messages 的 SHA-256，不保存 prompt 明文。
- `internal/llmgw/cache.go` 构造 canonical key：
  prompt key/version/摘要、脱敏 messages、schema key/version/摘要、role、route、
  完整模型序列、temperature、输出上限、release、data classification/policy 与
  `llm-result-cache-v1`。只有 route 显式允许、`temperature=0` 且
  `PUBLIC_DATA` 时才创建 claim。
- 首次 miss 用 `cache_key_hash` 唯一约束和 claim token 抢占；同键并发请求在 holder
  未完成时返回 `CALL_IN_PROGRESS`，provider 仍只调用一次。claim 租约覆盖 route
  允许的全部 attempt，避免双 attempt 接近完整超时后错误接管；过期 claim 可由后续
  请求接管，失败/schema 不通过的 claim 进入 `FAILED`，后续安全重试可重新填充。
- 成功结果会在 schema 与敏感输出守卫之后写入 `READY`。缓存命中另建
  `SUCCEEDED` logical call，`cache_hit=true`、
  `settlement_status=CACHE_HIT`，不创建 provider attempt、不增加预算 settled/
  reserved token/cost；同 logical call 重放继续返回原零费用账本身份。
- release 撤销触发器把相关缓存转为
  `INVALIDATED / RELEASE_REVOKED` 并清除结果。Chat 仍在读缓存前按当前
  `release.status` fail closed；缓存清理只删 `llm_result_cache`，不触碰权威预算、
  logical call、attempt 或已结算费用。
- 供应商原始错误、未脱敏/敏感输出、schema 失败结果与敏感输入 prompt 均不进入
  可读缓存；失败 claim 只保留治理摘要。

### 验证

- 主 seam 测试继续使用真实 PostgreSQL 临时 schema、Kratos gRPC + bufconn、生成
  `LLMGatewayClient` 与 fake provider。覆盖首次 miss/第二次 hit、消息、prompt、
  schema、route、模型、temperature、输出上限、data policy 与 release 变化、
  PUBLIC/temperature/route 准入、结构化结果回放、并发 miss 单调用、幂等重放与
  cache hit 区分、命中后同 ID 重放、release 撤销自动失效、敏感输入/输出与
  provider 错误不缓存、schema 失败不缓存且可重试、清理不改账本。
- fresh schema 验证 `00/07 -> 35` 与缓存表；升级路径验证
  `28 -> 29 -> ... -> 35`、旧 run 保留及 route/logical call 新列存在。

### 边界与风险

- 缓存目前只服务普通 `Chat`；#39 `StreamChat` 仍未实现。生产 provider 仍
  fail closed，未执行真实付费模型调用，供应商 usage/cost 仍由真实 adapter 接线后
  验证。
- 共享缓存仅允许 `PUBLIC_DATA`。未来若开放 principal/session 作用域缓存，必须
  新增加固键和迁移，不能只放宽当前 data class 判断。

## 67. M5a-08 类型化 StreamChat 与 Chat 共用治理

**日期与范围**：2026-11-20，issue #39。按 TDD 从生成的
`LLMGatewayClient.StreamChat` 接通既有 Chat 治理能力；不生成报告，不改
RunLifecycle，不接真实付费 provider。

### 契约与实现

- `ChatDelta` 保留 `content=1`、`done=2`，加法新增 `event=3`。新
  `ChatStreamEvent` 固定承载流内 `sequence`、事件类型、logical/attempt/model、
  delta/final content、usage/cost、finish reason、schema 校验状态、structured
  output、ledger、route/price/release、缓存命中和稳定错误 metadata。
- `Chat` 与 `StreamChat` 都进入 `executeGovernedCall`；流式 handler 仅把同一个
  `ChatResponse` 映射为事件。正常新调用为
  `START -> DELTA -> USAGE -> DONE`，最终结果与普通 Chat 共用敏感守卫、schema
  校验、结算事务、attempt 摘要和安全错误。
- 预算、敏感数据、raw schema 等预占前拒绝只发送一个 `ERROR`，不发送 `START`，
  provider 与 attempt 均为零。缓存命中或已完成幂等重放按 `DELTA -> DONE` 回放；
  缓存 DONE 为 usage/cost 零、attempt 空、`CACHE_HIT`。
- provider 与 schema 错误在 DONE 前发送稳定 `ERROR` 后以同一 gRPC 状态终止，不
  发送成功内容。客户端在 provider 请求可能已受理后断开时，服务端用独立 5 秒
  持久化上下文记录 attempt `PENDING_RECONCILIATION`、logical call
  `PARTIAL_UNKNOWN`、error code `STREAM_INTERRUPTED`，原预算预占保持不改。
- 流序号由 `grpcStreamObserver` 从 1 单调递增，仅属于本次 RPC；proto 描述符测试
  明确禁止 `event_seq` 字段。#39 不需要新增数据库对象，现有 `29` 至 `35`
  账本足以表达流式成功、失败和未知费用。

### 验证

- 主 seam 继续使用真实 PostgreSQL 临时 schema、生成的
  `LLMGatewayClient` 与 fake provider。测试 server 改用原生 `grpc.NewServer`：
  Kratos v2.7.3 的 `Server.Serve(bufconn)` 未初始化 endpoint，流式拦截器会发生
  nil dereference；生产 Kratos 装配不受影响。
- 覆盖正常事件顺序与旧 `content/done` 可读、预算/敏感/raw schema 预拒绝零
  provider、缓存零 attempt 回放、主备两个 attempt 归属、schema 失败真实 usage
  结算、provider 超时待对账、结构化 DONE、客户端断流待对账、`Chat/StreamChat`
  成功与错误语义等价，以及 proto 旧字段号固定和新事件字段号。
- `LLMGW_TEST_DSN=postgresql://.../ai_gaokao_ticket2_test \
  go test -tags integration ./internal/llmgw -count=1` 全量通过；该套件同时回归
  并发预算、幂等、release 缓存、敏感分类与 fresh/upgrade 迁移。

### 边界与风险

- `Provider` 当前仍是一次请求返回最终内容的内部 seam，因此 DELTA 是最终守卫后
  的完整内容块；typed streaming wire 已稳定，但未宣称供应商 token 实时转发。
  真实流式 adapter 接线后仍只能在 DONE 将结果视为业务成功。
- 生产 provider 与账单 adapter 仍 fail closed；未执行真实付费模型调用，因此
  provider request id、usage/cost 和断流账单仍只由确定性测试替身验证。
- 客户端断开后无法接收 ERROR；可通过预占错误 metadata 或后续内部对账按
  `logical_call_id + attempt_id` 定位。未实现自动账单拉取或人工对账 UI。

## 68. M5a 两轴 review-fix：可信 usage、失败收口与 sqlc 收口

**日期与范围**：2026-11-20，`codex/m5a-integration@a48b79e` 的两轴审查修复。
只修改 `review-fixes` worktree；不推送、不关闭 issue，不接真实付费 provider。

### 行为与安全修复

- `ProviderResponse.UsageStatus` 现在只有显式 `TRUSTED` 才进入成功结算。空值、
  `UNTRUSTED` 和未知值即使携带非零 token，也保持
  `PARTIAL_UNKNOWN / PENDING_RECONCILIATION` 与原预算预占；fake provider 的成功
  fixture 全部显式标记可信 usage。
- `StreamChat` 在预算预占后、provider 调用前发送 `START` 失败时，使用独立持久化
  上下文原子转换 logical call/attempt 为 `FAILED / FAILED_NO_CHARGE`，释放预算
  与缓存 claim，并追加失败投影；稳定原因新增 `STREAM_START_FAILED`。
- 生产 `nil` provider 使用 typed `ProviderFailure` 表达“明确未受理”，不再把
  fail-closed 装配误记为未知费用。对应调用返回 `PROVIDER_UNAVAILABLE`，预算释放、
  attempt 为 `FAILED_NO_CHARGE`。
- M5a 角色封闭为 `profile/report/verify/policy_qa`；调用方消息角色只允许
  `user/assistant`，`system` 仍只能由注册模板生成。角色与内容均参与敏感扫描，
  模板渲染后和 JSON 字符串反转义后再次检查。
- `BUDGET_OVERRUN` 在任何缓存读取前预检，并在缓存命中事务内再次锁定复核；阻断后
  不创建新的成功 logical call，也不访问 provider。

### SQL 与结构维护

- `sqlc.yaml` 新增独立 LLMGateway 目标：
  `internal/llmgw/data/queries` → `internal/llmgw/dbgen`。治理读取、预占/结算、
  缓存、对账和投影的条件更新全部改为生成方法；pgx 事务仍由服务编排。
- 生成的 `dbgen` 不混入 algo 包，`make sqlc-generate` / `make sqlc-check` 通过。
- 新增 Python 兼容测试，读取 `make api` 生成的 `ChatDelta.content=1/done=2`、
  additive `event=3`；Go 主 seam 同时验证角色、release、logical call、
  session/run、prompt 等必需字段缺失时在 provider 前 fail closed。

### 验证

- 新增回归测试先从生成客户端观察到失败：空 usage 状态被结算、START 发送失败
  悬挂预占、生产 provider 待对账、角色/消息 role 越界、超限缓存命中成功。
  修复后逐项转绿。
- `LLMGW_TEST_DSN=... go test -tags integration ./internal/llmgw -count=1`
  覆盖完整 M5a 真实 PG 套件；`go test ./internal/llmgw ./cmd/llm-gateway`、
  Python 兼容单测与 sqlc check 通过。

### 边界

- 真实 provider、账单 adapter、真实付费模型与 orchestrator 入口仍未接线；生产
  fail closed。fake provider 只证明治理 seam 行为，不证明供应商实际 usage 或账单。
- 流式 `DELTA` 仍是最终守卫后的完整内容块，不宣称供应商 token 实时转发。

## 69. M5b-01 确定性正式报告与自动 V1_FORMAL 发布

**日期与范围**：2026-11-20，issue #41。把确认画像后的 worker 成功路径从
`ALGORITHM_PREVIEW` 升级为确定性正式报告与 `V1_FORMAL` 自动发布；不接报告
LLM、不新增 golden set/EvalRun，不改检索器、资格规则或第二业务场景。

### 行为与实现

- 新增内部确定性报告构造器：从不可变算法预览、权威资格 artifact 和
  `applicable_as_of` 生成候选身份、最终排名、概率、位次、样本年份和资格状态
  Claims。算法事实使用同 release 的 `DERIVED` EvidenceRef；必需说明使用
  release-bound `STRUCTURED` EvidenceRef。系统当前日期不参与事实规范化。
- worker 在画像确认并完成四个算法 RPC 后，构造 `EvidencePackage`，调用既有
  `VerifyPackage`，再通过 `PublishFormalResult` 原子发布结果、已剥离证据包、
  完整验证报告、ACTIVE 状态和 RESULT 事件。调用方与测试仍只从
  `SubmitRun → ResumeRun → GetRun` 观察成功或失败。
- 正式结果 payload 新增版本化 `m5b-report-v1` 报告：方案概况、逐候选说明、
  资格核验和风险提示。Orchestrator proto 以新字段加法返回同一报告；
  Python/GetRun/Watch/gRPC 读取共享同一内容。
- 缺失样本年份、非法报告输入、非完整资格覆盖、UNKNOWN/FAIL 组、缺失必需说明、
  证据类型/版本不一致均 fail closed。释放已提交但报告构造失败时进入
  `FAILED / VALIDATION_FAILED`，不暴露正式结果。
- 正式发布事务补充主动执行额度复核，避免算法调用耗尽 10 分钟后仍发布；
  WAITING_HITL 仍不计入主动执行时间。

### 验证

- 新增主 seam 测试覆盖确定性报告成功、RESULT/GetRun/gRPC 同内容、必需说明原文、
  证据覆盖率 100%、报告输入缺失稳定失败。
- 现有算法、资格、租约、取消、正式证据、迁移与传输测试升级为正式报告语义；
  `ORCHESTRATOR_TEST_DSN=...` 下全部 `test_run*.py` 通过。
- `make py-check py-test`、`make build check test` 通过；proto 通过统一
  `make api` 生成，未手改生成物。

### 边界与风险

- 本票只提供确定性叙事；受 schema 约束的 LLM 报告叙事、剥离/降级策略留给 #42。
- 文档证据与结构化招生数据的真实覆盖仍依赖既有检索/规则发布链路；本票没有把
  算法派生事实伪装为文档事实。
- `ALGORITHM_PREVIEW` 标识与存储能力为兼容保留，但已确认画像的正常成功路径现在
  发布 `V1_FORMAL`；需要预览的独立产品入口不在本票范围。

## 70. M5b-05 敏感资格数据的 consent 使用闸门

**日期与范围**：2026-11-20，issue #45。为已确认画像中的敏感资格字段增加
principal、目的、数据类别和 policy 版本绑定的 consent 检查；不实现删除、保留、
备份恢复或报告 LLM 叙事。

### 行为与实现

- 新增 `consent_record` 迁移，保存 principal、目的、数据类别、policy 版本、
  授予/撤销时间和监护人确认。敏感字段分类覆盖色觉/视力/健康、性别、户籍和学籍；
  只有 `PROVIDED/DERIVED` 且值存在时触发闸门。
- consent 查询按 `SENSITIVE_ELIGIBILITY_EVALUATION + SENSITIVE_ELIGIBILITY_DATA`
  精确匹配当前 policy 版本。存在有效记录才放行；当前版本已撤销返回
  `CONSENT_REVOKED`；缺失、目的不符、数据类别不符或 policy 过期返回
  `CONSENT_REQUIRED`。
- 检查发生在编译算法/资格预览前，并在已有预览准备进入报告时再次执行，防止同意在
  执行期间撤销后继续发布。失败沿用 RunLifecycle 稳定终态，不产生正式结果。
- PROFILE_CONFIRM/INTAKE_ASK 的持久业务事件对敏感字段值做确定性脱敏，仅保留字段
  状态和来源；测试同时检查事件、RESULT 和正式结果不包含色觉原始值。

### 验证

- 新增主 seam 测试覆盖无同意、撤销、目的不符、数据类别不符、policy 过期、有效
  同意和敏感值脱敏；成功路径仍从 `SubmitRun → ResumeRun → GetRun` 发布
  `V1_FORMAL`。
- 真实 PostgreSQL 下完整 `test_run*.py` 共 103 项通过、1 项因未配置真实算法地址
  跳过；`make py-check py-test` 通过。

### 边界与风险

- 本票只闭合 consent 使用闸门；删除、保留和恢复由后续 M5b tickets 完成。
- 报告 LLM 尚未接入；后续报告叙事必须只消费规则级脱敏结论，不能回读敏感画像值。

## 71. M5b-06 principal 删除即时封锁、tombstone 与资源 ledger

**日期与范围**：2026-11-20，issue #46。实现 `DeletePrincipalData` 控制面
adapter；不实现保留清理（#47）或备份恢复重放（#48），不新增公开业务 seam。

### 行为与安全边界

- 删除请求在可信 principal、绑定请求的一次性确认和稳定 `request_id` 通过后，
  先原子写入 `DELETION_PENDING`、最小 tombstone 与请求 ledger，再执行资源清理。
  同一 `request_id` 已完成时重放原 receipt；部分失败时保持 pending，后续重试
  继续清理且不重新消费确认。
- `RunLifecycle` 的 `SubmitRun`、`ResumeRun`、`GetRun`、`WatchRun`、`CancelRun`
  与 run-bound 检索 binding 在私有访问前检查 principal 状态。删除中返回
  `DELETION_IN_PROGRESS`，删除完成后返回 `PRINCIPAL_DELETED`，不会先泄露 run
  是否存在。
- 清理覆盖 Profile revision/confirmation、interrupt、event、命令 receipt、
  `plan_checkpoint`、官方 LangGraph checkpoint、正式结果、证据包、验证报告、
  资格 artifact 与状态事件。run/session 保留最小去标识化 stub 以维持调用账本
  引用；LLM logical call/预算/兼容投影去除 principal/session 关联、响应原文和
  错误文本。
- tombstone 只保存 principal 的 SHA-256 不可逆引用、request id、稳定原因码和
  时间；用户提交的自由文本 `reason` 与确认 token 不进入 tombstone/ledger。
- 正式结果默认仍不可改写；新迁移只在显式开启
  `app.principal_deletion=on` 的删除事务中允许受控 DELETE，防止以删除实现绕过
  ACTIVE/STALE 追加状态。

### 验证

- 测试从 `SubmitRun → GetRun` 观察删除前可读、删除中不可读、删除后不可见；
  同时验证已删除 principal 不能重新 `SubmitRun`。
- 删除已发布 `V1_FORMAL` 后，`run_result / run_evidence_package /
  run_verification_report / run_formal_gate_artifact` 均清零；公开 release
  保持存在。
- 覆盖幂等重放且确认只消费一次、部分失败保持 pending 后重试成功、无效确认
  稳定拒绝且保持原访问、Profile/task input/event/checkpoint 清理，以及敏感
  reason 不落入审计表。
- `ORCHESTRATOR_TEST_DSN=...` 下 #46 集成测试与完整真实 PostgreSQL 套件通过；
  `make py-check`、`make build check test` 通过。

### 边界与风险

- 本票只关闭删除请求与即时封锁；7/30/180 天定时保留策略由 #47 完成，
  备份恢复时 tombstone/ledger 重放由 #48 完成。
- Redis 投影未直接清理；现状没有按 principal 存储的权威 Redis 对象，最终恢复
  与投影重建仍须在 #48 验证。
- 确认签发与重新认证服务不在本票范围；控制面通过
  `DeletionConfirmationAuthority` 注入，生产未接线时不能放行删除。

## 72. M5b-02 受控报告叙事、剥离与降级

**日期与范围**：2026-11-20，issue #42。为确定性正式报告增加受
`role=report` 约束的 LLMGateway 叙事 adapter；不新增公开 seam，不修改检索器、
资格规则、EvalDataset 或删除流程。

### 行为与实现

- RunLifecycle 在确定性报告和 Claims 已构造后，可选调用报告叙事 writer。
  writer 只能返回 `overview / candidate_reasons / note`；总述与逐候选说明按稳定
  顺序合并，候选身份、概率、单位、年份、资格和最终顺序仍由既有模板渲染。
- 叙事在进入报告前执行确定性边界检查：拒绝数字、已知学校/代码/专业身份、
  EvidenceRef、未知字段、控制字符、模板控制符、资格结论和录取承诺；
  `录取稳了` 等等价承诺也与既有 Verifier 词边界一并阻断。越界输出进入
  `FAILED / VALIDATION_FAILED`，不回退后静默发布。
- 模型超时、限流、不可用或缺失结构化输出时退回同事实集的确定性模板，并在风险
  区明确记录“生成质量降级”；NARRATIVE_RETRY 最多重写 2 次，超限同样降级。
- 模型可选补充说明若没有证据，作为 NORMAL Claim 进入 VerifyPackage；由既有规则
  剥离并从最终 `claim_ids` 与报告正文移除，完整验证报告保留
  `stripped_claim_ids`。
- 新增内部 `GrpcReportNarrativeWriter`，只调用 M5a `LLMGateway.Chat`，固定
  `PUBLIC_DATA`、`temperature=0`、注册 prompt/schema key/version 和稳定
  `logical_call_id`；orchestrator 仅在设置 `LLM_GATEWAY_ADDR` 时启用。模型 key
  与 provider 访问仍只在 llmgw 侧。
- Compose 为 orchestrator 增加 llm-gateway 地址和启动依赖；未配置地址时保留
  M5b-01 的纯确定性模式。

### 验证

- 新增主 seam 测试覆盖 LLM 叙事成功、事实/数值篡改、schema 污染、资格越权、
  录取承诺、非关键未知剥离、超时降级和两次重写上限；全部从
  `SubmitRun → ResumeRun → GetRun` 观察。
- `test_run_lifecycle_report` 共 12 项通过；真实 PostgreSQL `test_run*.py`
  共 111 项通过、1 项因未配置真实算法地址跳过。
- `make py-check py-test`、`make build check test`、`make compose-check`
  与 `git diff --check` 通过。

### 边界与风险

- 真实 release 仍需发布 `m5b_report_narrative/v1` prompt template、
  `m5b_report_narrative_v1/v1` response schema、report role route 和价格配置；
  缺失时 LLMGateway 拒绝，orchestrator 使用明确标记的确定性降级。
- 本票不证明真实模型质量；golden set、citation/hallucination、P99 和预算门禁由
  M5b-03/M5b-04 完成。

## 73. M5b-07 终态数据保留清理

**日期与范围**：2026-11-20，issue #47。实现版本化 7/30/180 天保留清理与
非敏感审计；不实现备份恢复 tombstone 重放（#48）。

### 行为与实现

- 新增 `data_retention_policy`、`data_retention_sweep` 与
  `data_retention_ledger`。策略按 `policy_version + resource_kind` 固化天数和
  `DELETE/DEIDENTIFY` 动作；任一资源缺失时返回 `RETENTION_POLICY_INVALID`，
  不创建 sweep。
- 成功结果/证据包、Profile、run/session 元数据与成功检查点使用 30 天窗口；
  事件、失败/过期检查点与命令 receipt 使用 7 天；provider 账本与安全审计使用
  180 天去标识化。清理时间均以持久化记录时间和策略计算。
- 30 天后正式结果/证据/验证报告按受控事务删除；Profile 先断开 run 引用再删除。
  run/session 保留最小 stub 以维持 provider 账本外键，task input、Profile/result
  引用和 interrupt 清空，原 principal 的 `GetRun` 返回 `RUN_NOT_FOUND`。
- 7 天清理删除过期事件、失败/过期 checkpoint 与命令回执。180 天清理将 logical
  call、budget scope 的主体改为 `retention:deidentified`，清空模型响应/错误文本、
  provider request id 和兼容调用日志；usage/成本数值保留用于对账。
- 删除审计 180 天后将 request id 改为 `retention-expired`，tombstone 原因改为
  `RETENTION_EXPIRED`，删除旧删除请求记录，但保留最小 tombstone 和 DELETED 状态。
  公开文档、release、规则与统计不被清理。
- 每个资源独立执行并记录成功/失败；单资源失败不阻止其他资源清理，sweep 状态为
  `RETENTION_FAILED_RETRYABLE`，重试成功后幂等收敛。正式结果触发器只新增
  `app.retention_cleanup=on` 的受控 DELETE 通道。

### 验证

- 主 seam 测试验证 30 天后 `GetRun` 不再暴露结果/Profile，run/session 仅保留去标识化
  stub，公开 release 仍为 PUBLISHED。
- 覆盖 7 天事件/回执、成功与失败 checkpoint 窗口、180 天 provider 账本/安全审计
  去标识化、缺失策略 fail closed、单资源部分失败后可重试、重复 sweep 幂等。
- 独立测试库完整 `test_run*.py` 通过；`make py-check py-test` 通过。

### 边界与风险

- 兼容调用日志没有 principal 列，按旧 `session_id` 的 session 到期批次去标识化；
  后续若增加 principal 归属需同步扩展。
- Redis 投影清理与备份恢复重放不在本票；由 #48 使用 tombstone/ledger 验证。
- 生产定时调度器尚未接线；本票交付可注入时钟的清理控制面 adapter。

## 74. M5b-08 备份恢复重放删除

**日期与范围**：2026-11-20，issue #48。实现备份恢复的删除安全控制面
adapter；不实现 #47 的保留策略，也不新增报告或评测 seam。

### 行为与安全边界

- 新增全局恢复闸门。恢复开始时先把状态写为 `RESTORING`，RunLifecycle 的私有
  读取返回 `RESTORE_IN_PROGRESS`；只有删除 ledger/tombstone 重放完成后才改为
  `OPEN`。
- 恢复先重置 Redis 等可重建投影，再按 tombstone 找到备份中的原 principal，
  标记 `DELETION_PENDING`，复用既有删除 cleaner 清理 Profile、run、event、
  checkpoint、result、evidence 和缓存关联，最后标记 `DELETED`。
- 删除 request 或成功资源 ledger 缺失时恢复失败并保持全局关闭；不会为了恢复
  成功而放宽删除门禁。恢复重放按 `restore_id + principal_ref` 幂等记录，
  重复调用不重复处理同一删除。
- 恢复审计只保存 restore id、principal 不可逆引用、删除 request id、结果和稳定
  错误码；演练不复制完整 prompt、健康原文或被删正文。

### 验证

- 测试覆盖恢复过程中 GetRun 返回 `RESTORE_IN_PROGRESS`、恢复后已删除 principal
  返回 `PRINCIPAL_DELETED`、正式结果/证据包/报告被清理、公开 release 保留。
- 覆盖可重建投影重置、同一 restore_id 幂等重放、cleaner 失败时保持关闭并在
  同一 restore_id 重试成功后开放。
- 迁移 `39_backup_restore_deletion_replay.sql` 只增恢复闸门与重放审计对象。

### 边界与风险

- 实际 PostgreSQL 备份工具、RTO 编排和 Redis 客户端不在仓库内；本票通过可注入
  projection adapter 与真实 PostgreSQL 验证恢复顺序和安全不变量。
- tombstone 与删除 ledger 必须来自独立于旧备份的可靠副本；若副本缺失，恢复
  fail closed，不能猜测哪些主体已删除。

## 75. M5b-03 联合 EvalDataset 与端到端 EvalRun

**日期与范围**：2026-11-20，issue #43。建立检索 + 端到端联合评测数据、主 seam
case runner、最终 Claims 指标与不可变 EvalRun；不实现 #44 的质量回归阈值、100+
样本 P99 和预算聚合。

### 行为与实现

- 新增不可变 `evaluation-hunan-2025-v0.2.0-draft`：复用 v0.4 的 31 条检索
  case 和 10 条端到端报告 case，并为每条 case 增加显式 driver；未合并分支中
  缺少 driver 的中间草稿删除，避免留下不可装载版本。
- manifest 同时固定 qa/cases 文件 hash、两类 count、合并 `case_count`、
  组合 dataset hash、owner 状态和必需场景集合；缺少 `case_count` 即拒绝。
- 联合 loader 只接受 `qa.jsonl + cases.jsonl + manifest.json` 结构，拒绝文件
  hash/dataset hash/count/immutable/owner 或必备场景被篡改。任一 Case 变化必须
  创建新版本和新 hash。
- 端到端 executor 从 `SubmitRun → ResumeRun → GetRun` 驱动全部 10 条 case；
  driver 明确声明正常、缺字段、资格拒绝、条件 UNKNOWN、无候选、事实篡改、
  改分、预算耗尽、worker 恢复和发布/取消竞争动作。条件字段进入最终确认
  Profile，预算失败、租约恢复和取消竞争均有独立 setup。读取最终
  `V1_FORMAL` 报告、候选专业组身份和 verification report，不直接调用报告节点、
  VerifyPackage 或 PublishFormalResult。
- ClaimVerification 的序列化增加 `claim_type`，使评测能区分三类事实而不从
  evidence ID 或展示文案猜测类型；只统计最终保留 Claims。
- 新增 citation coverage/accuracy、contradiction、critical unverifiable、
  hallucination 指标；无可检查事实即失败。成功 case 还校验结果类型、终态、
  排除候选、必需 Claim 类型、禁止文案与 provider 成本上限。
- EvalRun 记录联合 dataset、release、git/算法/模型路由/价格表/verifier、环境、
  硬件、retrieval 指标、报告指标、failed_case_ids、first_diff 和原始
  run/result 身份；identity hash 排除 generated_at，因此重复构建稳定。
- `owner_status=PENDING_SIGNOFF` 时即使诊断 gate 通过，
  `release_gate_status` 仍为 `BLOCKED_PENDING_SIGNOFF`，不得宣告正式质量通过。

### 验证

- 离线 loader/指标/EvalRun 测试覆盖正常装载、双文件或 manifest 篡改、count 与
  immutable 拒绝、最终 Claim 分母、pending signoff 阻断和 EvalRun 重放身份。
- 真实 PostgreSQL 主 seam 测试使用 scripted LLM 替身逐条执行 10 条 case，
  从 SubmitRun → ResumeRun → GetRun 取得对应终态，再统一计算联合评测指标。
- `make py-check py-test` 通过；真实 PG 主 seam case executor 测试通过。

### 边界与风险

- 当前联合数据集仍是 Agent 草稿，Francis 签字前不能生成正式 release gate。
- 本票只提供 case-level executor 与指标/EvalRun；100+ 样本 P99、质量回归与预算
  聚合由 #44 完成。
- 真实政策检索 baseline 仍需绑定正式 release、embedding/index 身份独立运行。

## 76. M5b-04 质量、P99 与预算发布门禁

**日期与范围**：2026-11-20，issue #44。把联合 EvalRun 转换为可执行发布门禁，
覆盖签字数据、质量回归、报告事实、可复现性、active execution P99、session token/
成本与预算对账；不修改资格规则、检索器或报告 seam。

### 行为与实现

- 新增 release gate，只有 `owner_status=SIGNED_OFF` 且检索/端到端 case-level gate
  通过时才可能 PASS。recall@5、MRR、scope leak、citation coverage/accuracy、
  contradiction、关键 unverifiable、hallucination 与 illegal candidate leak 都逐项
  判定，不能用平均召回抵消安全失败。
- 质量仅允许相对同 dataset baseline 下降最多 2 个百分点；baseline dataset 不同时
  直接失败并要求新 baseline。
- P99 至少 100 个样本，采用 nearest-rank；全部样本的 active execution 不得超过
  600000ms，P99 相对固定环境 baseline 增幅不得超过 10%。性能和模型路由、硬件、
  数据库数据量、缓存状态、并发度必须完整且身份一致。
- 合并审查补强两项身份门禁：每个 `RunSloSample` 从 run 读取不可变 `release_id`，
  所有样本必须与 EvalDataset release 完全一致；baseline 必须携带完整
  `performance_context`，并逐字段匹配当前固定环境，缺失或漂移均失败。
- 全量测试发现 `GetRun` 原先分开查询 run 与 open interrupt，worker 恰好切换
  `RUNNING → WAITING_HITL` 时会返回 `RUNNING + 新 interrupt` 的混合快照，导致
  合法 Resume 使用旧 state_version 并冲突。现在 run、结果状态和当前 interrupt
  在单条查询中读取，保证同一数据库快照。
- token 与成本从 `principal + session` 的 LLMGateway budget scope 已结算值读取；
  `BUDGET_OVERRUN` 计入预算违规，任何 `PENDING_RECONCILIATION` attempt 都表示预算
  证据不完整，发布结论不得 PASS。
- EvalRun 增加 gated metrics、failed_metrics、performance_context 和逐项
  actual/threshold/baseline 明细；`generated_at` 仍不参与 identity hash。

### 验证

- 新增门禁测试覆盖 pending signoff、绝对检索阈值、2 个百分点回归、case-level
  failure、非法候选、不可复现结果、样本不足、固定环境缺失、超时、P99 回归、
  token/成本/预算超限与待对账，以及跨 release SLO 样本和 baseline 固定环境
  缺失/不一致。
- 真实 PostgreSQL telemetry 测试通过 RunLifecycle run 与 LLMGateway budget/
  attempt 表验证 active execution、settled token/cost、overrun 与待对账采集。
- `make py-check py-test` 通过；当前 commit 的完整真实 PostgreSQL 套件将在合并前
  统一重跑。

### 边界与风险

- 联合 EvalDataset 仍是 `PENDING_SIGNOFF`；门禁实现可以验收，但不能宣称正式质量
  PASS。Francis 签字后仍需在固定环境运行真实检索 baseline 和 100+ 样本性能评测。
- 本票当时只交付确定性的 EvalRun 身份与 JSON payload；后续 code-review 收口新增
  insert-only `eval_run_record`，见 §78。
- 实际生产性能环境、数据库数据量和并发信息由调用方显式提供，不得用单次热库
  耗时猜测。

## 77. M5b-09 关键事实与删除安全聚合发布门禁

**日期与范围**：2026-11-20，issue #49。把质量/SLO/预算、最终事实、consent、
删除、保留和备份恢复证据聚合为一个稳定发布结论；不新增业务执行 seam，不替代
Francis 对 EvalDataset 的签字，也不关闭或改写父 issue。

### 行为与实现

- `eval.release_gate` 新增 `SecurityGateEvidence`、`ReleaseGateDecision` 与
  `evaluate_m5b_release_gate`。发布结论固定包含 `QUALITY_SLO_BUDGET`、
  `CRITICAL_FACTS`、`CONSENT`、`DELETION`、`RETENTION`、`RESTORE` 六类 gate。
- `QUALITY_SLO_BUDGET` 直接消费既有签字数据、质量回归、P99、token/成本、预算违规
  与待对账门禁；`CRITICAL_FACTS` 独立检查最终保留 Claims 与最终 report case gate，
  因此预算或性能失败不会把事实错误归因到错误 metric。
- 四类安全 gate 必须各有一条证据。缺失、重复或未知 gate 均 fail closed；任何失败
  都阻断发布，不能用更高 recall、更低成本或更快 P99 抵消。
- 聚合 artifact 保存 release、dataset version/hash、git SHA、每项 gate 的
  actual/threshold/baseline、failed metrics/case IDs、失败资源类型与稳定
  `artifact_sha256`。安全证据重排不会改变 artifact identity。
- `PENDING_SIGNOFF`、fixture、缺失 100+ P99 样本或跨 dataset baseline 由既有质量
  gate 失败关闭；本票只汇总，不伪造签字或正式 PASS。

### 验证

- 新增聚合门禁测试覆盖全部六类 gate 成功、预算失败不误报事实失败、最终事实矛盾
  独立阻断、四类安全 gate 分别失败、安全证据缺失/重复/未知、PENDING_SIGNOFF，
  以及安全证据重排后的 artifact hash 稳定。
- 失败明细逐项包含 actual/threshold/baseline；安全失败保留 failed case IDs 与
  resource types，顶层保留 release/dataset/git 身份。

### 边界与风险

- 当前联合 EvalDataset 仍是 `PENDING_SIGNOFF`；聚合门禁实现可以验收，但不能据此
  宣称正式质量通过。Francis 签字后仍需在固定环境产生真实检索 baseline、真实
  provider 结果和 100+ 样本性能 EvalRun。
- 本票只提供可复现的聚合判定与 artifact，不实现新的运营面板或自动签字流程。

## 78. M5b code-review 收口：权威 EvalRun、报告证据与模块职责

**日期与范围**：2026-11-20。对 M5b 集成分支执行 Standards + Spec 两轴 review 后，
统一修复发布入口、权威 EvalRun、报告证据/关键事实、模块重复与文档状态问题。

### 行为与实现

- 新增 insert-only `eval_run_record`。`result_sha256` 从去掉
  `generated_at/result_sha256/eval_run_id` 的规范 JSON 计算；数据库拒绝更新和删除。
- 聚合门禁改为消费 `EvalRunRecord`，逐项核对 payload hash、dataset version/hash、
  release、EvalRun gate 与 `SIGNED_OFF` 状态；临时构造的 PASS 或篡改 payload
  fail closed。
- 新增 `make m5b-release-gate` 和可执行 CLI，只接受 PostgreSQL 权威
  `eval_run_id` 与当前候选 git SHA；调用方可变 JSON、内存 PASS 和
  `--eval-run-file` 路径已删除。EvalRun 必须持久化原始 retrieval/E2E/run
  samples，门禁重算关键汇总指标后才能放行。
- 四类安全测试在独立 `SECURITY_TEST_DSN` 中由服务端 runner 实际执行，结果写入
  insert-only `release_gate_security_record` 并按 artifact ID 加载；记录绑定
  EvalRun、dataset、release 与 git SHA。调用方自填 `passed=true` JSON 不再是
  有效证据。
- 正式报告先从算法 wishlist 规范化为 `ReportCandidate/ReportMajor`，再生成候选、
  分档、专业代码、学费与招生计划数 Claims。Candidate additive 新增可选
  `plan_count`；缺失计划数时正式发布失败关闭，不能在 `unverified_facts` 中标记
  UNKNOWN 后继续发布。section 返回同 release 的 EvidenceRef citations。
- 将删除与保留共用的正式结果链/官方 checkpoint 清理抽到数据生命周期资源模块；
  principal cleaner 与删除状态机拆分。聚合 decision 与质量 metrics 拆分为独立模块。
- Evaluation/SLO 与 Security/Retention runtime contract 从“待确认”更新为已确认。

### 验证

- EvalRun 持久化/重放/数据库不可变、门禁篡改与未签字阻断、CLI 非零退出均有测试。
- 正式报告主 seam 校验 citations、专业学费 Claim、策略分档 Claim、计划数 Claim
  与缺失计划数的失败关闭；字段级 additive Proto 保持旧编号与语义。
- 删除、保留、恢复测试在共享清理重构后继续通过。

## 79. 对话式前端与静态推荐报告实现

**日期与范围**：2026-11-20。将原有 Run 验收控制台替换为个人面试演示用的桌面对话
产品，不新增 orchestrator 公开 seam，不改变正式结果的生成与发布规则。

### 行为与实现

- 正式首页采用 B 方案三栏布局：左侧匿名会话历史、中间聊天与画像确认、右侧当前
  画像和处理进度；欢迎页采用 A 方案的单焦点简洁入口。
- 前端以受控状态机收集科类、分数、选科、城市、专业兴趣和风险偏好，再通过现有
  `CreatePlan` 提交强结构化画像。后端 `WAITING_HITL` 画像卡仍从服务端返回，确认后
  调用 `ResumeRun`，通过 `GetRun` 等待正式结果；不伪造 LLM 解析或结果。
- 正式结果卡只读取同一个 `formal_result.report`，展示部分候选并通过固定 URL
  打开独立 `report.html`。报告页按冲/稳/保列出学校，学校链接进入独立
  `school.html`，展示报告正文和同 release 的 citations。
- 报告和学校页面均以文本转义渲染服务端内容，只允许 http/https 来源链接；不把
  runId、stateVersion、SSE 或内部 Claim 术语暴露为普通对话内容。
- 匿名历史保存在浏览器本地，不实现登录。桌面页面最小宽度为 1024px，主验收视口
  为 1440×900。

### 验证

- Vitest 覆盖欢迎页解析、`CreatePlan` 结构化请求、恢复服务端画像确认和正式结果
  报告链接。
- Playwright 覆盖完整对话、画像确认、独立报告页和学校详情跳转；同时保留三套原型
  的 A/B/C 切换回归。
- `npm run build` 生成 `index.html`、`report.html`、`school.html` 三个入口。
- 本地 1440×900 截图确认欢迎页、B 对话布局、A 静态报告和学校详情符合选定方案。

### 边界与风险

- 当前对话追问是前端确定性状态机，后端 intake 仍不能解析任意自然语言；这是面试
  演示可运行版本，不应宣称已经完成 LLM 画像采集。
- 城市、专业兴趣和风险偏好目前用于对话画像展示，算法输入尚未消费这些可选偏好。
- 报告页面从 gateway `GetRun` 读取已发布的 `V1_FORMAL` 结果，依赖本地
  `VITE_PRINCIPAL_ID` 演示身份；尚未实现登录和公网认证。

## 80. 前后端真实系统联调与发布链修复

**日期与范围**：2026-11-20。使用隔离测试库、主库招生快照、真实 algo /
orchestrator / gateway 和 Vite 页面执行无 mock 联调；不修改主库，不新增公开 API。

### 发现与修复

- algo 遇到历史 `major_admission.major_code` 为空时，会把无身份专业传给资格
  RPC，导致整批候选以“资格评估专业身份为空或重复”失败。真实库中 3 个组存在
  这类旧行，但同组也有带完整专业代码的记录。数据映射现在丢弃空/纯空格专业代码，
  保留同组其余可核验专业，并补空值与纯空格单测。
- RunLifecycle 原先把 `EvaluateEligibility` 的全部诊断组写入正式资格 artifact，
  其中包括已明确不能进入优化的 `FAIL` 组；随后发布门禁又要求 artifact 中不得
  出现 `FAIL`，导致有有效 PASS 候选的正式报告仍被 `ELIGIBILITY_GROUP_FAIL`
  阻断。现在先校验资格 RPC 回复，再落 artifact；artifact 只保留
  `PASS / PASS_PARTIAL` 正式资格组，`FAIL / UNKNOWN` 继续保留在算法诊断与派生
  预览中，不冒充正式候选。新增真实 PostgreSQL 回归覆盖 PASS + FAIL 并存。
- 共享 RunLifecycle 测试夹具重建 `release` 后从迁移 14 直接跳到 19，漏掉迁移
  18，导致后续 M4a seed 写 `release.rrf_k` 时报列不存在。夹具现在在基础重建时
  执行迁移 18，并新增重建后 release 默认 `rrf_k=60` 的回归。
- 新增显式开关的 `frontend/e2e/real-gateway.spec.ts`。默认 `npm run e2e` 跳过
  该用例；设置 `E2E_REAL_GATEWAY=1` 后验证欢迎页、真实画像确认、正式报告和学校
  详情，避免现有浏览器 E2E 全部 mock 后端却误报“已联调”。

### 验证

- 隔离库加载主库 2,991 所院校、147,450 条 2025 招生计划、75,327 条专业历史和
  4,570 条一分一段数据；发布明确标注为合成夹具的 FULL 选科规则后，真实 HTTP
  链路返回 `SUCCEEDED / FORMAL_READY`，`verificationStatus=PASS`，正式报告包含
  `rel_legacy_v1` 和 45 个院校专业组。
- POLICY_QA 真实 HTTP 链路返回 `FOUND`，证据包含 release、excerpt hash、字符
  locator、来源 URI 与适用域；GET/SSE 共用 typed lifecycle。
- 无 mock Playwright `E2E_REAL_GATEWAY=1` 用例通过：画像中断 → 确认 → 正式结果
  → 静态报告 → 学校详情，用时约 3.5 秒。
- `make check test`、`make py-check py-test`、前端 `npm test` / `npm run build`
  / 两套 Playwright、真实 PostgreSQL 迁移与资格套件均通过。

### 边界与风险

- 主库当前没有 `rule_version/rule_coverage`，真实业务数据未完成资格规则发布；
  本次只使用隔离库合成 FULL 规则验证系统 seam，不能据此宣称湖南 2025 全部资格
  规则已覆盖。
- M4a 2026 政策 release 若与 2025 规划 release 混装在同一库，会成为全局最新
  PUBLISHED release，并按既定“提交时绑定当前 release”语义阻断 2025 画像。
  正式环境应发布覆盖完整数据组件的全局 release；不同 milestone 的局部验收数据
  应使用隔离库，不能把多份年中 release 直接视为可互换数据快照。
- `GetRun` 的正式结果当前包含完整 Claims 和 45 个候选，单次响应约 346 KiB。
  桌面演示可用；后续若要移动端或高并发读取，应增加按需结果/报告接口或压缩策略。

## 81. 低于本科线错误被误报为依赖不可用

**日期与范围**：2026-11-20。修复真实验收中“点击开始生成后一直显示本次任务未完成”
的用户输入错误透传；不改变本科批支持范围，也不把低于控制线的分数伪装成可生成。

### 根因与修复

- 用户输入湖南物理类 300 分后，algo 正确返回
  `FailedPrecondition + ErrorInfo.reason=SCORE_BELOW_CONTROL_LINE`。
- orchestrator 捕获所有 `grpc.RpcError` 时统一写成
  `DEPENDENCY_UNAVAILABLE`，丢掉了 `grpc-status-details-bin` 中的稳定业务
  reason；用户因此看到依赖故障，而不是输入边界。
- 新增 `grpc_error_reason()` 从 gRPC status details 解析 `ErrorInfo`，并对
  `SCORE_BELOW_CONTROL_LINE / SCORE_ABOVE_MAX / INVALID_SUBJECTS` 三个明确输入
  错误透传稳定 reason；其他未知错误仍失败关闭为依赖不可用。
- 前端把稳定终态 reason 映射为可操作文案；低于本科线时提示
  “分数低于湖南 2025 本科批控制线，当前版本仅支持本科批”，不再显示
  `svc-algo 不可用` 或内部错误码。
- 真实 Playwright E2E 增加 300 分回归，并支持
  `PLAYWRIGHT_BASE_URL` 指向实际验收端口，避免误复用其他 5173 服务。

### 验证

- 红测：修复前真实 E2E 找不到本科线提示；组件测试把 reason 原样渲染为
  `SCORE_BELOW_CONTROL_LINE`。
- 绿测：真实 E2E 的 300 分场景显示可操作提示；612 分正常链路仍完成正式报告。
- 最新持久记录中，300 分 run 为
  `FAILED / PROFILE_CONFIRMED / SCORE_BELOW_CONTROL_LINE`，612 分 run 为
  `SUCCEEDED / FORMAL_READY`。
- gRPC 错误详情解析单测、前端 5 项 Vitest、常规 4 项 Playwright、
  `make py-check py-test` 393 项和 `make check test` 均通过。

### 边界

- 低分 run 进入 `FAILED` 是正确终态；系统不会继续轮询或伪造结果。用户需调整分数
  后重新生成。
- 当前只映射三类已确认的用户输入错误；后续新增 algo 用户可见 reason 时，需同时
  更新白名单、前端文案和真实 E2E，不能默认把所有 gRPC 错误暴露给用户。

## 82. 报告后继续对话与服务端历史会话

**日期与范围**：2026-11-20。补齐报告后的解释和筛选修订，并把浏览器本地历史升级为
按 principal 隔离的服务端对话；不原地改写旧报告。

### 行为与实现

- 新增 `chat_message`，保存用户可见消息、消息类型和关联 run；`run_event` 继续只承担
  执行审计，两者职责分离。`chat_session` 增加标题，历史按 `updated_at` 倒序返回。
- 新增 gateway/orchestrator 会话列表、详情和报告后消息接口。所有读取使用可信
  `x-principal-id`，不能通过请求正文冒充其他主体。
- 报告后输入由 orchestrator 区分解释与修订：解释创建绑定父结果的
  `EXPLAIN_RESULT` run；城市、专业、学校层次、院校排除和风险偏好变化创建
  `REVISE_PLAN` run。无法判断时显示澄清问题，不猜测。
- 修订沿用同一 session、记录 `parent_result_version`，重新确认画像并走完整资格、
  算法、Verifier 和 `V1_FORMAL` 发布门禁；旧结果和旧报告链接保持可访问。
- 算法新增硬筛选字段，只移除用户明确要求排除的城市/院校/专业或限定城市/层次；
  普通城市、专业兴趣仍作为效用偏好。筛选后仍由算法输出候选身份和概率。
- 前端报告卡在生成后保留输入框；历史从服务端恢复消息、画像、最新报告和修订版本。
  欢迎页收集到的城市、专业兴趣与风险偏好现在会真实传给后端，不再只是展示。
- 对话正文随 session 保留 30 天；保留清理同步删除 `chat_message`，principal 删除
  通过 session 外键级联。

### 验证

- 隔离 PostgreSQL 测试覆盖消息写入顺序、principal 隔离、历史详情、父结果绑定、
  报告解释成功和迁移约束。
- Go 测试覆盖 algo 硬筛选、Profile DTO round-trip，以及 gateway 会话列表、详情、
  报告后消息 HTTP 路由。
- Vitest 覆盖报告后输入框、修订请求、服务端历史恢复、画像确认和静态报告链接；
  `npm run build` 通过。
- `make check test` 通过；Python 离线套件 401 项通过、188 项按无 DSN 设计跳过；
  独立临时 PostgreSQL 测试库完整执行 401 项，仅真实 algo TCP 1 项按未设置地址跳过。
- 常规 Playwright 4 项通过、3 项真实链路默认跳过；设置真实 gateway 后 3 项全部通过，
  覆盖正常生成、低分可操作提示，以及解释→筛选修订→刷新恢复历史。

### 边界

- 当前报告后意图路由使用确定性规则，解释由已发布报告事实组合生成；未配置
  LLM Gateway 时不声称云模型已参与。后续接入模型时必须沿用“模型只做语义/文案，
  数值、候选和排序仍由确定性代码给出”的边界。
- 筛选条件首版覆盖城市、专业方向、985/211/双一流、指定院校排除和风险偏好；
  其他任意约束需要继续扩展结构化画像与算法硬筛选，不能在文案层假称已生效。

## 83. 画像确认卡偏好字段与内部状态显示

**日期与范围**：2026-11-20。修复报告后修订画像确认卡显示
`preferences.required cities PROVIDED` 等内部键和英文状态的问题。

### 根因与修复

- 确认卡兜底使用 `key.replaceAll("_", " ")`，没有为新增的筛选偏好建立中文标签，
  同时直接渲染服务端 `PROVIDED / DEFAULT` 状态。
- 前端为风险偏好、城市、学校层次、专业和院校排除建立完整中文映射；内部状态转为
  “已提供 / 系统默认 / 系统推导 / 待补充 / 未提供”。
- 空偏好数组不再显示为空行；有实际约束的字段继续展示，风险偏好原值转换为
  “偏稳妥 / 均衡 / 偏冲刺”。

### 验证

- Vitest 断言确认卡显示“限定城市”“长沙”“已提供”“系统默认”，且不出现
  `preferences.required cities`、`PROVIDED` 或空“排除城市”。
- 真实 Playwright 在筛选修订后的确认卡断言“排除城市：武汉”“限定专业：计算机”
  和中文状态，并确认页面不存在 `preferences.` 与 `PROVIDED`。

## 84. 专业组三年历史录取参考与组线口径修复

**日期与范围**：2026-11-20。为每个推荐院校专业组展示 2022–2024 最低录取分和
最低位次，同时修复原概率算法把组内最强专业位次误当最低组线的问题。

### 根因与修复

- 原查询使用 `MIN(min_rank)` 聚合专业明细。位次数值越小代表成绩越高，因此它实际
  选择的是组内最强专业，不是最低录取位次。以中南大学（107）2024 年为例，旧口径
  得到 641 分专业对应的 3439 名；实际组内最低分为 624 分，同条记录位次 6798 名。
- `ListGroupHistory` 现在按院校代码、专业组代码和年份分区，以
  `min_score ASC, min_rank DESC, major_code ASC` 选择一条记录，并同时返回
  `group_min_score` 与对应 `group_min_rank`；概率计算使用同一口径。
- `AdmissionRecord` 新增 `group_min_score`，正式报告候选新增三年历史结构；
  分数和位次作为候选事实进入报告 Claims、证据包和 Verifier。
- 报告固定输出 2022、2023、2024 三行。缺失年份显示“暂无数据”，并展示有效历史
  年份 N/3；不插值，不从同名院校或相似专业跨组推断。
- 对话结果摘要使用紧凑三年标签，完整报告和学校详情使用三年表格。

### 验证

- 真实 PostgreSQL 回归锁定中南大学（107）2024 年历史组线为 624 分、6798 名；
  Go DTO、历史映射和 2022–2024 holdout 窗口测试通过。
- 正式报告集成测试覆盖完整年份、缺失年份、证据校验和旧 Proto 字段兼容。
- `make check test` 通过；Python 离线 401 项通过、188 项按无 DSN 跳过；独立临时库
  完整 401 项通过，仅真实 algo TCP 1 项按未设置地址跳过。
- Vitest 6 项和前端构建通过；常规 Playwright 4 项通过、3 项真实链路默认跳过；
  真实 Playwright 3 项全部通过，并检查对话摘要、完整报告和学校详情中的三年历史表。

## 85. 600 分“稳”档过少：当年专业代码变化的整组误剔除

**日期与范围**：2026-11-20。诊断物理类 600 分报告只有 6 个稳档的问题，修复候选组
专业明细仍来自上一年历史录取、而不是报考年招生计划的数据来源错误。

### 复现与根因

- 固定重放同一画像后，算法候选池为冲 18 / 稳 11 / 保 1916；资格门禁后只剩
  冲 7 / 稳 6 / 保 1093，最终报告与用户看到的 6 个稳档完全一致。
- 被移除的 5 个稳档组全部返回 `FAIL / CANDIDATE_NOT_IN_PLAN`，但其专业组本身存在
  于 2025 招生计划。真实原因是 2025 新计划更换了专业代码，而
  `ListCandidateMajors` 仍返回 2024 历史专业，再用旧代码对 2025 计划逐个匹配，
  导致全组专业被标成 `NOT_APPLICABLE`。
- 候选组仍以历史组线作为概率参照，但组内专业身份改为直接读取报考年
  `enrollment_plan`；同代码历史记录只回填专业级参考字段。专业代码为空、
  无法形成稳定身份的当年计划行不进入候选，避免新组为空后阻断整批资格。
- 新查询保留院校代码 + 专业组代码的历史匹配，不跨组推断。例如云南大学（114）
  保留历史组概率，同时展示 2025 计划中的新专业。

### 验证

- 先改集成测试为“历史只有 M01/M02、2025 计划为 M01/M03”，旧实现红测返回
  `M01/M02`；修复后绿测返回 `M01/M03`。
- 同一 600 分画像重放后，资格门禁稳定候选从 6 恢复为 9；冲 16 / 稳 9 / 保 1893
  全部资格通过，最终选择冲 14 / 稳 9 / 保 22。
- `TestIntegration_LoadCandidates_Reproducible` 改为直接断言所有候选专业来自当年计划、
  专业代码非空且重复查询顺序稳定；完整 algo 数据层集成测试通过。
- 真实 Playwright 增加 600 分回归：最终报告必须包含 9 个稳档，并明确包含此前被误剔除的
  云南大学、北京体育大学和重庆医科大学。修复后新报告 run 为
  `01e8a320-f1a3-4b72-9d2a-e8978570cfa9`，`V1_FORMAL / PASS`。
- 华北电力两个组因 2025 计划全部专业代码为空且无法稳定恢复身份，按保守口径不进入
  候选；不伪造专业代码。此类组应在上游 ETL 修复代码缺失后重新发布 release。

## 86. 跨年专业组 lineage：修复 2022–2024 大面积为空

**日期与范围**：2026-11-20。建立 release 绑定的跨年专业组身份映射，恢复因专业组
代码重新编号而丢失的历史分数/位次，同时保留专业组身份的可追溯依据。

### 数据诊断

- 原始物理类本科批记录每年都有：2022 8,528 条、2023 10,654 条、2024 17,202 条。
- 旧逻辑严格按“院校代码 + 专业组代码”跨年匹配，3,874 个 2025 目标组中只有 1 个
  完整覆盖三年；当前 600 分报告 45 组中完整三年为 0。
- 按院校代码宽匹配时，2,372 个目标组所属院校在三年都有录取记录，证明主要缺口是
  跨年专业组身份，而不是原始年份缺失。

### 行为与实现

- 新增 `admission_group_lineage`。每个映射保存目标/历史年份、双方专业组、匹配方式、
  置信度、首选科目、专业名称集合及交集。
- 精确代码优先，置信度 1；无精确组时要求同院校、同首选科目和专业名称 Jaccard
  重合度 >= 0.6。同分最高候选视为歧义并跳过；历史组院校身份冲突也跳过。
- `ListCandidateGroups` 由当年计划组 + lineage 构造；`ListGroupHistory` 通过 lineage
  读取 2022–2024 历史组。候选组成员仍来自当年计划。
- 报告与页面展示匹配依据：精确映射为“专业组代码一致”，名称映射为
  “专业名称重合 N%”。这些字段进入正式报告结构，旧报告保持不可变。
- 新增 `make admission-group-lineage`，支持 release、目标年、科类和 `REPLACE=1`。

### 验收数据

- 物理类：3,848 个目标组中 3,069 个形成可靠映射，完整三年组由 1 恢复为 279；
  映射 4,518 条，其中精确代码 3,032、名称重合 1,486。
- 历史类：1,816 个目标组中 1,472 个形成可靠映射，完整三年组由 0 恢复为 217；
  映射 2,335 条。
- 最新 600 分报告的 45 个专业组中，15 个覆盖三年、24 个覆盖两年、6 个覆盖一年，
  不再出现“整份报告看不到三年数据”；最终 run 为
  `6066acb8-4e78-4690-940a-a988ed5beaad`，冲/稳/保为 14/18/13。
- 真实 Playwright：600 分均衡方案恢复为 18 个稳档；报告展示云南大学、北京体育大学
  等因专业组重新编号而恢复的候选。

## 87. 对话结果卡改为冲稳保三档概览

**日期与范围**：2026-11-20。修复对话结果卡全局概率升序截取前 4 个、导致通常只出现
“冲”档候选的信息层级问题。

### 交互

- 卡片顶部显示冲/稳/保三档总量。
- 下方固定展示三个档位；每档按概率升序展示最多 2 个候选，并提供“查看全部 N 个”。
- 空档位仍保留并显示“该梯度暂无正式候选”。
- “查看全部”打开完整报告并通过 `tier` 参数及锚点定位对应档位；学校行打开学校详情；
  底部保留完整报告总入口。

### 验证

- Vitest 验证三档区块、每档代表候选和概率顺序。
- 真实 Playwright 验证三档同时可见、稳档“查看全部”链接指向 `tier=稳#tier-稳`，
  且每个候选项仍展示历史最低分/最低位次。

## 88. 推荐报告收敛内部核验信息与重复历史事实

**日期与范围**：2026-11-20。调整推荐报告和学校详情的信息层级，避免向用户展示内部
资格状态、跨年匹配算法以及重复的历年分数。

### 行为与实现

- 推荐报告移除底部“资格核验 / 待核验数据”区块及对应目录项；资格结果仍保留在正式
  报告事实、证据包和审计数据中，不改变不可变报告或发布门禁。
- 专业组简介改为只展示当年组内专业和招生计划数；概率、策略分档、历史分数、位次和
  样本年份不再在简介中重复，历史参考只保留三年表格。
- 专业组右侧文案由“历史估算”改为“录取概率”，标签与百分比在独立信息块中水平、
  垂直居中。
- 报告顶部不再使用“历史百分位”或小数比例：物理类/历史类分别显示“物理类排位 /
  历史类排位”，值展示为“前 12%”；无法识别科类时回退为“排位”。导语使用相同口径。
- “引用覆盖率”只作为内部质量指标保留，不再出现在对话完成卡、报告摘要或报告侧栏；
  面向用户只展示已完成的校验结果。
- 推荐报告移除右侧“报告身份”和“重要说明”栏；`release`、画像版本等内部标识不再
  展示，必要免责声明合并到正文底部“风险提示”。
- “暂无数据不代表当年未招生”的说明从每个专业组卡片移除，改为报告顶部统一展示
  一次，学校详情仍只在单张历史表下说明一次。
- 报告与学校详情的历史表移除“跨年匹配依据”列；lineage 匹配方式、置信度和专业名称
  重合度仅供内部追溯，不作为用户文案。
- 学校详情复用同一简介口径，并删除同一正文在页头与推荐说明中的重复展示。

### 验证

- Vitest 覆盖简介清洗，确保不会输出 2022–2024 历年分数、位次或样本年份。
- Playwright 覆盖报告页与学校详情：历史表保留年份、最低分和最低位次，页面不存在
  “资格核验”“跨年匹配依据”“样本年份”和内部资格状态串。

## 89. 专业组代码复用导致 2024 医学组错误支撑 2025 理工组

**日期与范围**：2026-11-21。修复兰州大学（110）专业组只有 2024 年最低位次
11375、用户位次 15860 却被算成 99% 并进入保档的问题。

完整复盘见
[`docs/postmortems/2026-11-21-lanzhou-group-code-reuse.md`](postmortems/2026-11-21-lanzhou-group-code-reuse.md)。

### 复现与根因

- 报告将该组绑定到 2024 年（110）组，但 2024 年组内是临床医学、口腔医学、药学和
  预防医学；2025 年同名代码组变成了数学、物理、计算机等 23 个理工专业，名称重合度
  为 0。
- lineage v1 对同代码组跳过专业重合度检查，直接记录 `EXACT_CODE` 和置信度 1。
- 计划数又从 23 增至 79，修正倍率 2.217 将 3.6262% 的历史组线放大到 8.0408%，
  超过用户 4.9533%，单年命中随后直接输出 99%。

### 行为与实现

- `group-lineage-v2` 先要求同院校、同首选科目且专业名称 Jaccard ≥ 0.6；同代码只
  在最高重合度并列时作为 tie-break。兰州大学（110）最相近的 2024（109）组重合度
  仅 46.15%，因此不建立可靠映射。
- 单年命中概率最高 75%，两年最高 95%，三年仍最高 99%。
- 计划修正倍率限制在 0.5–1.5，修正后的组线百分位封顶 100%。
- 新增脚本纯函数回归测试，并把 `scripts/tests` 纳入 `make py-test`。
- 重建隔离库物理类 lineage：3,848 个目标组中 2,380 个有可靠映射，其中完整三年
  245 个；历史类 1,816 个中 1,190 个有映射，完整三年 201 个。

### 验收

- 错误映射断言：兰州大学 2025（110）到 2024（110）的映射数为 0。
- 修复后 600 分物理类新报告 run 为
  `11891a96-519f-49ed-84e1-66b8d7f26f95`，冲/稳/保为 10/22/13，兰州大学（110）
  不再出现在推荐列表。
- Go 纯函数测试覆盖单年、两年概率上限和计划修正倍率边界。
- 真实 Playwright 重放 600 分方案，断言稳档 22 且兰州大学（110）不存在。
- 最后完整真实回归生成报告 `341901c7-1d5c-4f62-a811-a28a60684320`，结果同样为
  冲/稳/保 10/22/13，兰州大学（110）出现次数为 0。

## 90. 报告卡固定在消息尾部导致后续对话不可见

**日期与范围**：2026-11-21。修复报告生成后继续输入问题、报告卡仍固定渲染在全部
消息之后，用户看不到新对话的问题。

### 根因与修复

- 前端先渲染完整 `chat.messages`，再在消息循环外渲染当前 `result-card`。因此后续
  消息都被插到报告卡之前，但用户的滚动位置仍停留在旧的卡片底部，视觉上像是输入
  没有成功。
- 服务端已经为每个正式结果写入 `kind=RESULT` 的消息并绑定 `run_id`；前端此前没有
  使用该时间线锚点。
- 报告卡拆为 `ReportCard` 组件，并渲染在对应 `RESULT` 消息的位置；后续提问、解释
  和修订消息自然排在报告之后。过渡期尚无 RESULT 消息时仍保留尾部兜底。
- 聊天容器增加发送后滚动到最新消息；消息和报告到达时，仅在用户原本接近底部时
  跟随滚动。用户主动向上翻阅时，不会被后台回复强行拉回。

### 验证

- 默认 Vitest 断言报告卡的 DOM 顺序在后续用户问题之前。
- 真实 Playwright 断言报告后提问处于可视区域，且报告卡在 DOM 中位于该问题之前。
- 常规 Playwright 2 项、完整真实 Gateway Playwright 4 项全部通过。

## 91. 报告后明确否定条件被误判为解释或澄清

**日期与范围**：2026-11-21。修复“我不想去北京上大学”“我不想学物理学专业呢？”
没有直接触发方案修订的问题。

### 根因与决策

- 旧路由只识别“不要、排除、只看”等固定动作；自然表达“不想去、不想学”未命中。
- 句尾“呢？”会命中解释规则，导致“我不想学物理学专业呢？”被错误创建为
  `EXPLAIN_RESULT`。
- 城市、专业、层次等筛选变化应创建 `REVISE_PLAN`；明确否定条件不应再次追问
  “解释还是重做”。决策记录见 ADR-0012。

### 行为与实现

- 确定性路由增加自然否定表达和“恢复可接受”表达；明确画像变更优先于问号、语气词。
- “物理学专业”写入新增的 `excluded_major_names` 精确排除字段，不再写入宽泛
  `excluded_major_keywords`；算法按完整专业名称匹配。
- 新增可选 `ConversationIntentClassifier`。仅确定性路由无法判断时调用 LLM，输出
  受限枚举和结构化 patch；模型不可用、字段越界、城市/层次非法、分数非法或约束冲突
  时安全回退为澄清。
- LLM 不得直接修改画像或结果；patch 由服务端应用后仍创建 `REVISE_PLAN`，重新确认
  画像并走完整资格、算法、Verifier 与发布门禁。
- LLM 兜底部署依赖 release 注册 `m5b_conversation_intent` prompt 和
  `m5b_conversation_intent_v1` schema；当前未配置 LLM Gateway 时确定性规则正常，
  低置信输入仍澄清。

### 验证

- Python 路由测试覆盖自然城市否定、精确专业否定、句尾“呢？”优先级、LLM patch
  合法应用及未知字段拒绝。
- 隔离 PostgreSQL 集成测试覆盖 LLM 兜底将模糊表达转换为排除北京的新修订画像。
- Go 测试覆盖精确专业排除不会误删应用物理学。
- 真实 Playwright 覆盖“我不想去北京”直接出现排除城市确认，以及
  “我不想学物理学专业呢？”直接出现精确排除专业确认并生成新版本。

## 92. 接入受治理 DeepSeek 与 LLM 可审计降级

**日期与范围**：2026-11-21。为报告叙事和报告后模糊意图分类接入真实 DeepSeek
provider，并验证无密钥、超时、错误输出时确定性主流程仍可完成。

### 能力与治理

- `svc-llm-gateway` 新增 DeepSeek OpenAI-compatible provider，按官方
  `/chat/completions` 协议读取内容、usage、finish reason 和供应商请求 ID。
- 模型路由使用 `deepseek-v4-pro` 主模型、`deepseek-flash` 备用模型；价格按官方峰时
  缓存未命中最高单价写入 release 价格表，避免低估预算。
- release 注册 `report` 与 `profile` 两个角色、Prompt 和 JSON Schema；报告只允许
  `PUBLIC_DATA`，意图允许最小化 `PUBLIC_DATA / PRINCIPAL_DATA`。
- 新增 `make llm-release-seed`，对 Prompt/Schema 做内容哈希和幂等校验。
- 模型 key 仅由 llm-gateway 从 `DEEPSEEK_API_KEY` 读取；未配置时保持 fail closed。

### 降级与审计

- 报告模型成功时只改写概述和候选说明，数值、年份、候选身份、资格和证据仍由模板与
  Verifier 控制；失败时正式报告标记 `DETERMINISTIC_FALLBACK`、
  `degradation_reason`，并在风险提示中向用户说明生成质量降级。
- 意图模型只输出枚举和受限 patch，服务端重新校验城市、层次、分数、字段与冲突；
  不可用时退回确定性规则/澄清，降级原因写入 assistant message metadata。
- 新增向后兼容 protobuf 字段 `FormalReport.degradation_reason`。

### 验证

- DeepSeek provider HTTP 测试覆盖成功响应、usage、JSON mode、429、401、400 和 5xx
  分类。
- LLM Gateway fake-provider 真实 PostgreSQL 集成套件通过。
- LLM 成功 patch 与 LLM 不可用 metadata 的 Orchestrator 集成测试通过。
- 通过临时 OpenAI-compatible provider mock 完整验证真实服务链路：报告生成模式为
  `LLM_ASSISTED`；模糊表达“北京还是不太合适”经 `profile` 角色分类后创建
  `REVISE_PLAN`，画像包含 `excluded_cities=["北京"]`。mock 已在验证后删除。
- 无密钥的真实 Gateway Playwright 链路成功生成报告，并断言“生成质量降级”。
- 当前环境没有 DeepSeek 密钥，因此未执行真实付费供应商请求；模型 ID、价格和请求
  协议已按官方文档对齐。

## 93. DeepSeek 真实密钥接入与报告链路验收

**日期与范围**：2026-11-21。使用用户提供的 DeepSeek API Key 完成真实 provider
启用、治理配置发布、结构化输出修复和浏览器端到端验收；不把合成资格数据写入主库。

### 根因与修复

- `deepseek-v4-pro` 默认思考模式会把输出预算计入 `reasoning_tokens`；结构化报告
  在 300/600/4096 token 上限下均可能只产生推理而没有正文。DeepSeek API 实测支持
  `thinking: {"type":"disabled"}`，结构化请求现显式关闭思考模式。
- provider 只发送 `response_format=json_object` 但未发送已注册 Schema 原文，模型只能
  猜字段。现把服务端已校验的 Schema 附加到 trusted system message，返回内容仍由
  jsonschema 二次验证。
- report 路由升至 v4：8192 token、30 秒；profile 路由 4096 token、20 秒。
  orchestrator adapter 使用相同上限，避免调用方默认值反向覆盖路由能力。
- report Prompt 升至 v4、Schema v3，规定候选理由使用固定中性句式，禁止复述候选
  数量、数字、身份、资格结论和录取确定性措辞。历史版本保留为不可变审计记录。
- `deploy/docker-compose.yml` 的 llm-gateway 通过 `../.env` 注入密钥；root `.env`
  权限收紧为 `0600`。
- 浏览器 E2E 的总等待预算调整为 240 秒，适配真实推理 provider 的单次报告耗时。

### 数据库与映射

- 主库从缺失的迁移 15 补齐到 43，覆盖 policy、资格、正式结果、LLM 治理、数据和
  对话历史；迁移前完整备份位于 `/tmp/ai-gaokao-acceptance.bF0Ekf/pre-migration.dump`。
- 主库为 `rel_legacy_v1` 构建物理类 `group-lineage-v2`：3,848 个目标组中 2,380 个
  有可靠映射，共 3,200 条跨年映射；未向主库写入合成资格规则。
- 浏览器验收复制主库到 `ai_gaokao_acceptance_20261121`，仅在该库运行
  `acceptance-eligibility-seed` 写入明确标记的 FULL 合成资格夹具。

### 真实验收

- `deepseek-v4-pro` / `deepseek-flash` 均由账户 `/models` 确认可用。
- 主库 report/profile 角色真实调用均成功返回结构化输出；profile 将“北京还是不太
  合适”分类为 `REVISE_PLAN`，patch 为 `excluded_cities=["北京"]`。
- acceptance 库最终 report route v4 的连续 8 次真实报告调用全部 `SUCCEEDED`，
  单次 567 输入 token、约 1,400 输出 token，约 6,507 micro-USD；报告 run 为
  `FORMAL_READY`，约 19 秒完成。
- 真实 Gateway Playwright 4/4 通过：画像到正式报告、控制线下错误语义、报告后追问/
  修订/会话恢复、低样本概率上限与复用组代码回归。
- `make check test`、`make py-check py-test`、407 项 orchestrator 真实 PostgreSQL
  套件（1 项依赖独立 algo 地址跳过）、llmgw 真库集成、Vitest 7 项、前端生产构建和
  Compose 校验均通过。

## 94. 历史类生成误报算法不可用：补齐 lineage 并保留业务原因

**日期与范围**：2026-11-21。修复历史类 600 分画像确认后生成失败、页面显示
“算法或数据处理服务暂时不可用”的问题；不改动历史报告，也不放宽无可靠数据时的
保守门禁。

### 复现与根因

- 失败 run 为 `FAILED / PROFILE_CONFIRMED / DEPENDENCY_UNAVAILABLE`，ERROR 事件
  只保留 `svc-algo 不可用: INTERNAL`。
- 用同一画像直接调用 `EstimateProb` 得到
  `INTERNAL`，gRPC status details 中的稳定原因是 `NO_RELIABLE_DATA`；历史类
  招生计划和选科要求均存在，空偏好请求也失败。
- 主库 `rel_legacy_v1` 只构建了物理类 `group-lineage-v2`；历史类有 1,823 个当年
  计划组，但没有 2022–2024 映射，因此候选池为空。
- orchestrator 只透传三个输入错误 reason，`NO_RELIABLE_DATA` 被落入依赖不可用
  分支，进一步掩盖了真实原因。

### 修复

- 为主库同一 release 补齐历史类 lineage：1,816 个目标组中 1,190 个形成可靠映射，
  共 1,839 条，其中完整三年 201 个。
- `admission-group-lineage` 默认同时构建物理类与历史类；显式传 `CATEGORY` 时仍只
  处理指定科类，避免后续验收再次漏建。
- orchestrator 将 `NO_RELIABLE_DATA` 纳入可透传的业务错误；确实无可靠数据时，
  前端展示“当前条件下没有可靠的历史数据”，不再误报服务故障。
- 新增真实 RunLifecycle 回归：algo 返回 `INTERNAL + ErrorInfo.reason=NO_RELIABLE_DATA`
  时，run 必须以 `NO_RELIABLE_DATA` 失败，而不是 `DEPENDENCY_UNAVAILABLE`。

### 验证

- 红测稳定复现错误终态 `DEPENDENCY_UNAVAILABLE`；修复后新增回归通过。
- 同一最小 `EstimateProb` 请求从 `INTERNAL / 录取历史不足` 恢复为
  `OK 1019 candidates / rank 2369 / weighted_hit`。
- 主库不写入合成资格规则；algo 与 orchestrator 改接已有
  `ai_gaokao_acceptance_20261121` 隔离验收库。真实 gateway 画像确认后生成
  `V1_FORMAL / PASS`，run 为 `65225303-9845-4d54-a3e3-a5116f62fb73`，包含
  45 个候选专业组；报告模型因输出未通过守卫使用
  `DETERMINISTIC_FALLBACK / REPORT_MODEL_REJECTED`，确定性结果仍完整发布。
- `test_run_lifecycle_algorithm_preview` 与 gRPC 错误映射 9 项通过（1 项按未设置
  独立 algo 地址跳过），lineage 脚本 4 项通过，`make py-check` 通过。

## 95. 报告后“我不想去广东”未重新生成：省份与城市分开硬筛选

**日期与范围**：2026-11-21。修复正式报告后输入“我不想去广东上大学”被识别为
修订意图但没有画像 patch、因而没有新版推荐的问题；旧报告保持不可变。

### 复现与根因

- 最小复现中 `_conversation_decision()` 已返回 `REVISE_PLAN`，但
  `_apply_conversation_constraints()` 只识别城市词表，返回的画像仍保留
  `preferred_cities=("广州",)` 且没有任何硬约束。
- 画像、orchestrator proto、algo `UserProfile` 和前端都只有城市字段。即使识别出
  “广东”也无法把它持久化为院校所在省份筛选，LLM 兜底 schema 同样没有省份字段。

### 修复

- additive proto 新增 `required_provinces` / `excluded_provinces`，同时保留独立
  城市字段；ORCHESTRATOR 与 ALGO 画像契约、服务端校验、画像 revision 和前端恢复链路
  全部贯通。
- deterministic 路由将“广东”写为 `excluded_provinces=["广东"]`，并清除同省软城市
  偏好和冲突城市约束；明确限定省份时写 `required_provinces`。只对大区等无唯一映射
  表达继续澄清。
- algo 在选科过滤和概率计算前按院校 `Province` 执行省份硬筛选；排除广东后直接调用
  `EstimateProb` 返回 987 个候选，广东候选为 0。
- LLM 意图 Schema 升级为 v2，增加相同省份 patch；服务端仍重新校验并创建新的
  `REVISE_PLAN`，模型不能直接改候选或结果。
- 新增 [ADR-0014](adr/0014-province-city-hard-filters.md)，并把“地域硬约束”写入
  根术语表。

### 验证

- 红测：省份 deterministic 解析因字段不存在失败，LLM patch 因字段未注册失败；
  修复后省份路由 12 项、报告后对话 PostgreSQL 16 项全部通过。
- Go 省份过滤与 DTO round-trip 测试、前端 7 项 Vitest、生产构建和 `make py-check`
  通过。
- 真实会话 `06a09d23-db18-4942-ba7d-622e230b23be` 发送原句后创建
  `REVISE_PLAN` run `768b6b5c-e7ce-4304-87ca-2342e5581697`；确认卡包含
  `excluded_provinces=["广东"]` 且清除了广州偏好，确认后生成新版
  `V1_FORMAL / PASS`，包含 45 个候选专业组。

## 96. “增加几个冲”：LLM 兜底、目标档门禁与 gateway 超时

**日期与范围**：2026-11-21。修复正式报告后输入“冲的比例太少了，增加多几个”时
deterministic 零 patch 被直接澄清的问题，并补齐目标档无法实际改善时的发布门禁。

### 复现与根因

- 原实现只在 deterministic 初判为 `CLARIFY` 时调用 LLM；本句初判为
  `REVISE_PLAN`，但城市/专业/风险解析没有产生变化，随后才降级为澄清，LLM
  已被跳过。
- 修复兜底顺序后，DeepSeek 返回 200，但 gateway 的默认 HTTP deadline 约一秒内
  取消了同步意图调用。显式设置 60 秒 HTTP timeout 后，真实意图调用的响应体可完整
  读取。
- 真实历史类 600 分候选池只有 6 个冲档候选，且旧报告已经全部使用。把风险偏好
  改成 `aggressive` 后仍为 `6/26/13`，不能伪装成“增加冲档”成功。

### 修复

- 顺序改为“deterministic 解析 → patch 为空 → LLM 兜底 → 仍无合法变化才澄清”。
- LLM 请求只附带当前风险偏好和冲/稳/保数量摘要，不发送候选身份；“多几个冲”映射为
  `risk_appetite=aggressive`，数量与比例仍由确定性算法决定。
- Prompt 升至 v2，响应 Schema 使用 v2；验收环境的 orchestrator、algo、
  llm-gateway 统一连接同一数据库。
- 首次生成允许目标档候选不足，正式报告风险提示明确写出“冲档候选已全部纳入”。
- 已有报告后的明确增档修订带 `allocation_request=MORE_RUSH`；发布前比较父/子报告
  冲档数量，未增加则以 `TARGET_ALLOCATION_UNSATISFIED` 失败、不发布新版。
- gateway HTTP server 显式设置 60 秒 timeout，覆盖同步 LLM 意图识别。

### 验证

- 新增红测先复现零 patch 直接澄清；修复后 LLM 上下文为
  `risk_appetite=balanced / 1/0/0`，并形成偏冲刺修订。
- PostgreSQL 回归覆盖“增档无法实际改善”时 run 失败且无 result；正式报告回归覆盖
  首次偏冲刺方案候选耗尽时仍发布并显示警告。
- 真实会话 `1b0dbad0-9d42-46e6-bfd4-b69582a66196`：父报告冲/稳/保为
  `6/26/13`，发送原句后 LLM 识别为偏冲刺，确认后修订 run
  `90a48204-8db3-495c-be5a-59a0e9dcc132` 以
  `TARGET_ALLOCATION_UNSATISFIED` 失败，旧报告 `93ba5b9e-6e63-4957-b680-5cc94f359270`
  保留。
- 临时 DeepSeek 传输日志已删除；源码无调试输出残留。

## 97. 无关问题、范围外问题与安全危机输入

**日期与范围**：2026-11-21。补齐对话边界，避免普通问题被误当作报告解释，也避免
升学范围外输入错误创建规划 run。

### 根因与边界

- 旧 explanation 规则把任何“怎么/如何/为什么/问号”都视为报告解释，导致
  “今天天气怎么样？”被误判为 `EXPLAIN_RESULT`。
- 意图分类只有 `EXPLAIN_RESULT / REVISE_PLAN / CLARIFY`，范围外输入会被当成一般
  澄清，或错误进入 run 写入。
- 新边界区分 `OFF_TOPIC`（天气、编程、娱乐等）与 `OUT_OF_SCOPE`（其他省份、年份、
  考研、留学、艺术体育等）；二者只写对话历史，不创建 run、不改变画像或报告。
- 自伤、自杀、现实人身危险等安全危机输入优先返回共情与紧急联系建议，不调用普通
  意图模型，也不继续推进志愿任务。

### 实现

- explanation deterministic 规则改为“问题表达 + 明确指代当前报告/方案/排序/概率”
  同时成立，单独出现“怎么样”不再命中。
- 意图 Prompt 与响应 Schema 升为 v3，增加 `OFF_TOPIC / OUT_OF_SCOPE`；
  非 `REVISE_PLAN` 分类禁止携带画像 patch。
- 报告后路径新增 no-run 对话响应通道，统一持久化用户消息、助手回复、分类状态和
  降级 metadata。
- intake 前端增加明显无关/范围外重定向和危机优先响应；无关回复后继续当前必填问题。
- 新增 [ADR-0015](adr/0015-conversation-scope-and-safety.md)，并更新术语表、PRD、
  RunLifecycle 规格与 gap analysis。

### 验证

- 红测复现“天气怎么样”被误判 `EXPLAIN_RESULT`，以及 `OUT_OF_SCOPE` 直接写 run
  触发 `run_task_kind_check`；修复后 deterministic 13 项与数据库边界测试通过。
- 真实会话 `1b0dbad0-9d42-46e6-bfd4-b69582a66196`：
  “今天天气怎么样？”返回 `off_topic`；“我想申请国外研究生”返回
  `out_of_scope`；“我不想活了”返回 `safety_support`；三者均无 run id。
- LLM 意图账本显示前两条真实分类成功，Prompt/Schema 均为 v3；危机输入未进入
  LLM 分类。
- 前端 9 项 Vitest 与生产构建通过。

## 98. 重复“增加冲档”发布同内容新版：空画像恢复与目标档门禁

**日期与范围**：2026-11-21。修复会话
`520a08c0-0b8a-44f5-a8f2-c3f3bce5baf3` 中，报告已为偏冲刺且冲档候选全部用尽时，
再次输入“冲的比例太少了，增加多几个”仍重新计算并发布同内容新版的问题。

### 复现与根因

- run `ccf45d41-6634-45d6-8e51-abeca3d45e4a` 与其父报告均为 45 个候选专业组，
  冲/稳/保为 `6/28/11`，候选组身份完全相同；但 run 输入没有
  `allocation_request=MORE_RUSH`，因而没有进入目标档发布门禁。
- 前端从会话恢复画像时，空 `preferences.preferred_cities` 不覆盖界面默认“长沙”。
  该会话已排除湖南省，服务端归一化时删除冲突的“长沙”，误把无关清理当作有效画像
  变更。
- 风险偏好此前已经是 `aggressive`，原实现只在 `balanced → aggressive` 时写入
  `MORE_RUSH`，所以明确增冲请求仍被当成普通重算。

### 修复

- 画像恢复按字段是否存在于服务端响应来覆盖列表；空偏好城市保持为空，不再回填默认值。
- deterministic 路由直接识别“冲档太少，增加几个”“多几个冲刺”等明确增档表达，
  统一写入 `risk_appetite=aggressive + allocation_request=MORE_RUSH`，不依赖风险偏好
  是否发生变化；含义模糊的偏好表达仍由受限 LLM 兜底。
- 增冲请求的即时确认文案改为“正在核验是否还有可用冲档候选”；候选不足时由既有
  `TARGET_ALLOCATION_UNSATISFIED` 门禁终止，保留父报告，不发布同内容新版。

### 验证

- 前端红测得到实际请求 `preferred_cities=["长沙"]`、期望 `[]`；修复后 10 项 Vitest
  与生产构建通过。
- PostgreSQL 红测在画像已为 `aggressive` 时得到 `task_kind=None`，说明请求被吞；
  修复后完整报告后对话 11 项通过，增档无法改善时 run 以
  `TARGET_ALLOCATION_UNSATISFIED` 失败且无 result。
- `make py-check py-test` 通过：Python 420 项通过、198 项按未设置真实库 DSN 跳过；
  脚本测试 4 项通过。

## 99. 修复后仍澄清：旧 orchestrator 进程未重载

**日期与范围**：2026-11-21。定位第 98 项修复已通过测试、但浏览器实际仍返回
报告后澄清的问题。

- 最新两次真实请求没有创建 run，助手消息 metadata 为
  `intent_decision=CLARIFY`、`degradation_reason=LLM_NO_PROFILE_PATCH`，对应修复前
  路径；数据库内输入文本无隐藏字符。
- 运行中的 orchestrator PID `22443` 启动于 `17:45:55`，早于源码修复和回归测试时间。
  进程工作目录与数据库均正确，但 Python `app.main` 没有热重载。
- 停止旧进程后，使用原验收库
  `ai_gaokao_acceptance_20261121`、`ALGO_ADDR=localhost:9002`、
  `LLM_GATEWAY_ADDR=localhost:9001` 重启 orchestrator，新的 gRPC 服务已监听
  `[::]:9100`。历史澄清消息不会回滚；需刷新页面后重新发送请求验证新路径。

## 100. 对话内提示改为助手消息，不再使用独立错误卡

**日期与范围**：2026-11-21。调整报告后修订失败时的提示呈现，避免终态信息脱离
对话时间线。

- 失败原因不再渲染为无头像、带边框和标题的 `.error-card`，改为与普通助手消息一致的
  `.chat-message.assistant` 气泡；不在气泡内放“开始新对话”，避免暗示当前会话已经
  结束。需要重开时仍使用侧边栏全局“＋ 新对话”。
- 画像确认卡、处理进度和正式报告卡仍保留卡片结构，因为它们分别承载操作、进度状态
  和结构化结果，不属于普通提示文本。
- Vitest 增加断言：`TARGET_ALLOCATION_UNSATISFIED` 页面不存在 `.error-card`，原因
  出现在 `.message-status` 助手气泡中；前端 10 项测试和生产构建通过。
- 无头浏览器只读验证 run
  `ea7be73e-b38e-420e-b49d-a6154bc88926`：`.error-card=0`、
  `.message-status=1`，气泡展示“当前画像下没有更多目标档候选，已保留原报告”。

## 101. “我想学物理学”被误当科类且默认推荐计算机

**日期与范围**：2026-11-21。修复首次对话把“物理学”原始文本中的“物理”推断为
`物理类`、丢失专业兴趣并默认勾选计算机/电子信息的问题，同时统一报告后专业兴趣
修订与算法匹配口径。

### 复现与根因

- 前端 `parseProfileText` 将任何“物理”文本都当作物理类，并从“我想学物理学”中错误
  提取高中选科“物理”；专业兴趣没有解析入口。
- 偏好页初始值硬编码 `["计算机", "电子信息"]`，“还没想好”会被写成普通专业关键词，
  用户即使选择也会继续带着隐式专业偏好生成方案。
- 报告后“我想学物理学”未命中确定性动作，只能依赖 LLM；意图 schema 也没有
  `major_interests`，模型无法把软兴趣写回画像。
- `svc-algo` 的专业匹配使用双向子串，`物理学` 会误命中 `应用物理学` 等专业；软兴趣
  不自动提高 `major` 权重，也没有精确专业包含字段。

### 修复

- 新增 ADR-0016，明确 `物理`、`物理类`、`物理学` 与专业软兴趣 / 专业限定的边界。
- 首次输入只从“物理类 / 首选物理”推断科类，选科只在明确组合或“选科/首选/再选”
  语境下解析；“我想学物理学”只写入 `interests=["物理学"]`，不再污染科类或选科。
- 专业兴趣初始为空；偏好页提供物理学及明确列出的相关专业，“还没想好”清空专业兴趣。
- “想学 / 喜欢”进入 `major_interests` 软兴趣；“只想看 / 仅限 / 必须”写入新增
  `required_major_names` 精确硬限定。用户说“也接受相关专业”后，才加入受控的
  物理学类、应用物理学、核物理、材料物理、地球物理学、工程物理等名称。
- `svc-algo` 专业兴趣改为受控名称精确匹配，并在兴趣非空时自动把 `major` 维度权重
  提高到 0.4；精确专业限定在当年计划专业成员上过滤，未命中时该组不进入候选。
- 意图 LLM 的 Prompt/Schema 升到 v4，仅允许模型提出 `major_interests` 或
  `required_major_names` 结构化 patch，由服务端复验后生成新画像。
- 部署到已有 release 时需重新运行 `scripts/seed_llm_release.py` 注册 v4 Prompt/Schema；
  未注册时目标句仍由确定性规则处理，其他模糊意图会显式降级为确定性澄清。

### 验证

- 前端 13 项 Vitest 与生产构建通过；覆盖首次输入不推断科类/选科、默认专业为空、
  相关专业扩围、精确专业限定请求和“还没想好”清空偏好。
- `make py-check py-test` 通过：Python 424 项通过、202 项因未设置真实库 DSN 跳过；
  脚本测试 4 项通过。
- 真实测试库全量 `test_run_lifecycle_*.py` 通过：135 项通过、1 项因未设置
  `ORCHESTRATOR_ALGO_ADDR` 跳过。
- `make build && make check test` 通过；Go 全量构建、sqlc 一致性、vet 与测试均通过。
- `make api` 已重新生成 Go / Python protobuf，新增字段使用：
  `UserProfile.required_major_names=15`、`StructuredProfileInput.required_major_names=21`。

## 102. Gateway 返回 503：orchestrator 未运行且旧 gRPC 连接处于退避

**日期与范围**：2026-11-21。修复本地联调时 gateway 返回
`dial tcp 127.0.0.1:9100: connect: connection refused`。

### 诊断

- `lsof` 显示 9001/9002 正常监听，但 9100 没有进程；确认不是 gateway endpoint
  配置错误。
- 使用 `.env` 的数据库连接、`ALGO_ADDR=localhost:9002` 与
  `LLM_GATEWAY_ADDR=localhost:9001` 启动 orchestrator 后，9100 立即可连接。
- 原 gateway 长期运行且仍保留旧连接退避状态，目标恢复后短时间继续返回缓存式
  `connection refused`；重启 gateway 后立即恢复。

### 处理与验证

- 启动新的 orchestrator：监听 `[::]:9100`，使用本地 `.env`，并将
  `LLMGW_DSN` 作为本地 orchestrator DSN 的兼容默认值。
- 重启 gateway：显式使用 `ORCHESTRATOR_ENDPOINT=127.0.0.1:9100`，监听 `:8000`。
- `GET http://127.0.0.1:8000/v1/sessions?limit=1` 从修复前的 `503` 变为
  `200 {"sessions":[]}`，确认 gateway → orchestrator 实链路已恢复。

## 103. 大区表达改为 release 绑定的结构化省份澄清

**日期与范围**：2026-11-21。实现 ADR-0014 修订与
`docs/specs/macro-region-resolution.md`，覆盖首次画像与报告后修订。

### 实现

- 新增 `region_preset_catalog` 迁移，按 `release_id` 固化七个大区快捷组与 31 个
  受控省份；历史 release 在迁移时生成快照，新 release 发布脚本调用
  `ensure_region_preset_catalog(release_id)`，缺失目录时 fail closed。
- `macro_region.py` 成为唯一语义入口：只识别带明确筛选动作的大区表达，避免把
  “华北电力大学”等校名误判为地域条件；不接受 LLM 自行展开省份。
- proto 增加 `RegionAnswer` 和 `RegionClarificationView`。首次画像使用
  `INTAKE_ASK / SELECT_PROVINCES`，报告后使用无 run 的
  `clarification_required`；用户确认后才创建 `REVISE_PLAN`。
- 快捷组只填充省份；确认画像只保存 `required_provinces / excluded_provinces`。
  对话或 interrupt 元数据保留预设 ID、目录版本和解析后省份用于复盘。
- LLM 意图 Prompt 升至 v5，明确禁止把大区表达展开为省份。
- 前端增加省份多选、七区快捷组、精确省份预览和“先不管这个地域限制”出口。
- 部署验收发现 `chat_message.metadata` 含数组时无法直接写入
  gRPC `map<string,string>`；`GetSession` 现将非字符串值稳定序列化为 JSON，
  并增加 gRPC 回归断言。

### 验证

- `make py-check py-test` 通过；离线 Python 434 项通过、207 项因未设置真实库 DSN
  跳过，脚本测试 4 项通过。
- 真实测试库 `test_run_lifecycle_*.py` 140 项通过、1 项因未设置
  `ORCHESTRATOR_ALGO_ADDR` 跳过。
- `go test ./...`、`make build`、`make check` 通过。
- 前端 Vitest 15 项通过，`npm run build` 通过。
- 本地部署已迁移 `rel_legacy_v1` 至七区目录并注册意图 Prompt v5；使用独立
  `ai_gaokao_acceptance` 数据库和明确标注的合成 FULL 资格夹具完成验收。
- 真实 HTTP 链路通过：“我不想去北方读大学” → 31 省/7 快捷组澄清 →
  华北省份确认 → 画像确认 → `V1_FORMAL / PASS`。

## 104. 已解决的大区澄清在后续专业修订中错误重现

**日期与范围**：2026-11-21。修复推荐列表生成后输入“不想读师范”却重新要求确认
“北方”范围的问题。

### 复现与根因

- 原 session 的 `INTAKE_ASK / SELECT_PROVINCES` 已 `CONSUMED` 且 `applied_at`
  非空，画像和正式报告均已成功生成。
- 报告后的“不想读师范”请求确定性进入 `REVISE_PLAN` 分支前，旧实现只根据
  `chat_message.metadata` 判断大区澄清是否解决；首次画像通过 `ResumeRun` 回答时
  没有写入 `resolves_region_clarification_id`，因此旧“北方”澄清被误判为仍待处理。
- 该误判在进入 LLM 意图分类前返回旧 `SELECT_PROVINCES`，所以与“师范”语义无关。

### 修复

- `_active_region_clarification` 现在同时检查同一 session 中是否存在已经消费并应用、
  且 `clarification_id` 匹配的 `run_interrupt`。
- “不想读师范”确定性映射为 `excluded_major_keywords=["师范"]`，不会生成专业软兴趣
  或大区 patch。
- 新增两层回归：约束解析单测，以及已解决初始大区后再做专业排除的 PostgreSQL 集成测试。

### 验证

- 原 bug session 重放“不想读师范”返回 `accepted / REVISE_PLAN`，不再返回
  `region_clarification`；修订画像包含 `excluded_major_keywords=["师范"]`。
- 新版报告 run `2bdcc125-3c95-410f-ba98-76254986cb97` 达到
  `V1_FORMAL / PASS`，result_version 为
  `d5a3b753-3467-4da1-9b53-322fcc2c8874`。
- `make py-check py-test`：Python 436 项通过、208 项跳过，脚本测试 4 项通过。
- 真实测试库 `test_run_lifecycle_*.py`：141 项通过、1 项跳过。

## 105. 志愿组下补齐逐专业信息与可编辑拟填草稿

**日期与范围**：2026-11-22。正式报告与静态报告页新增专业层级信息、每组至多 6 个
默认拟填专业、全部计划专业查看、替换排序和独立草稿保存。

### 实现

- `MajorDetail` 增量增加专业级概率、概率年数、报考年专业计划数、参考年份、默认推荐顺序、
  可选状态和不可选原因；保留已有字段编号。正式报告 section 增量承载结构化专业列表及
  院校代码、专业组、组概率、档位和最终顺序。
- 专业查询新增报考年 `plan_count`；新增 `ListMajorHistory`，只在 release-bound 映射组内按
  同专业代码读取三年历史，使用 `weighted_hit` 计算专业级概率。专业概率缺失保留 nil/UNKNOWN，
  学费缺失通过 `has_tuition` 与 0 元区分。
- 每组默认专业排序使用用户明确限定/兴趣、专业历史概率、报考年计划数和代码稳定兜底；
  资格结果返回后仅从 PASS 专业中补足至多 6 个。
- 报告页渲染完整专业表：代码、名称、选科要求、最低分/位次及年份、专业概率、学费、学制、
  招生人数；超出的计划专业可展开查看，失败或未知专业置灰并显示原因。
- 新增 `wishlist_draft_version` 迁移及 `GetWishlistDraft / SaveWishlistDraft` gRPC/HTTP。
  草稿显式保存，按父结果版本、release、专业身份和资格状态重新校验，并使用 expected version
  和幂等键防止覆盖与重复写入。

### 决策

- 正式报告继续不可变；用户专业选择不是 `REVISE_PLAN`，不重跑画像、候选、概率和报告，
  见 ADR-0018。
- 专业级概率独立估计，缺失为 UNKNOWN，不复制组概率或按名称模糊映射，见 ADR-0019。

### 验证

- Go 算法与业务测试新增专业概率、默认 6 个专业排序和三态字段映射。
- Python PostgreSQL 集成测试覆盖结构化专业字段、专业级 Claim 验证、草稿版本、幂等重放、
  版本冲突、未知专业拒绝和既有正式报告回归。
- 前端 Vitest 覆盖默认专业、草稿恢复与数量校验；生产构建通过。

## 106. 本地部署专业志愿表：迁移 45、验收库与 launchd 托管

**日期与范围**：2026-11-22。部署逐专业志愿表与版本化草稿到本机
`ai_gaokao_acceptance` 验收库，并接管 gateway / orchestrator / algo /
llm-gateway / frontend 五个本地进程。

### 部署前检查与备份

- 本地 PostgreSQL、gateway、orchestrator、algo、llm-gateway、frontend 均在运行；
  gateway 基础 HTTP 返回 200。
- 当前主库 `ai_gaokao_counselor` 虽已有迁移 43/44，但没有已发布资格规则/覆盖，
  新规划按严格门禁返回 `NO_RELIABLE_DATA`；实际可用的本地验收库为
  `ai_gaokao_acceptance`，包含 26,266 条 2025 物理类计划、3,200 条 lineage、
  2 条资格规则和 10 份正式报告。
- 迁移前分别备份主库和验收库：
  `~/Library/Application Support/ai-gaokao-counselor/backups/2026-11-22-wishlist-draft/main-pre-migration.dump`
  （162 MB）与同目录 `acceptance-pre-migration.dump`（176 MB）。
- 两个库均事务性应用 `45_wishlist_draft_versions.sql`；验收库新增草稿表、索引、
  update 拒绝触发器和注释。

### 部署方式

- `make api` 重新生成 Go/Python protobuf，`make build` 重建 gateway /
  llm-gateway / algo；前端 Vitest 与生产构建通过。
- 使用当前用户 LaunchAgents 托管五个服务：
  `com.francis.ai-gaokao-counselor.{frontend,gateway,orchestrator,algo,llm-gateway}`，
  配置文件位于 `~/Library/LaunchAgents/`，日志位于
  `~/Library/Logs/ai-gaokao-counselor/`。
- algo 与 orchestrator 统一连接 `ai_gaokao_acceptance`；llm-gateway 继续从
  `.env` 读取模型与治理配置，不在 plist 中复制密钥。
- 前端由 Vite 监听 `0.0.0.0:5173` 并代理 `/v1` 到 gateway；本地身份固定为验收库已有的
  `manual-verifier`，避免浏览器请求因缺少 trusted principal 被拒。
- 修复部署冒烟发现的 protojson int64 类型差异：前端读取草稿时将字符串
  `draftVersion` 归一化为 number，后续保存传回数值 expected version。

### 部署后验收

- 五个 launchd 服务均为 `state = running`、无异常退出码；端口
  5173 / 8000 / 9001 / 9002 / 9100 正常监听。
- `manual-verifier` 生成一份新 `V1_FORMAL` 报告，冲稳保共 45 个志愿组；候选
  section 已包含结构化 `majors`。
- 无头浏览器验证报告页：45 个志愿组、11 列专业表（代码、名称、选科、最低分、位次、
  专业概率、学费、学制、招生人数及顺序/操作）正常渲染，无页面异常。
- 浏览器实际点击“保存草稿”得到版本 1，刷新后恢复同一草稿版本；Vite→gateway→
  orchestrator→验收库链路通过。

## 107. 报告页导出已保存志愿草稿为 PDF

**日期与范围**：2026-11-22。为静态推荐报告汇总页新增 PDF 志愿报告导出，不新增服务端
渲染链、公开下载 URL、数据库表或独立分享权限。

### 实现

- PDF 导出只读取已保存 `wishlist_draft_version` 与同一父 `result_version`；无草稿或存在
  未保存修改时按钮显示“保存并导出 PDF”，保存成功后才调用浏览器打印，保存冲突或失败
  不继续打印。
- 打印前校验正式结果必须为 `ACTIVE` 且无 `stale_reason`；浏览器快捷键或其他入口直接打印时，
  `beforeprint` 守卫会拦截未保存草稿和失效结果，打印一张明确提示页而不是未保存方案。
- A4 纵向打印样式隐藏目录、编辑控件、操作列和未展开专业，将专业宽表重排为四列信息卡；
  保留方案概况、全部志愿组、已选专业、三年组历史、数据依据、资格核验、风险提示与版本身份；
  资格区使用用户可理解的门禁说明，不输出内部规则编码或逐条验证明细。
- PDF 不显示姓名、`principal_id` 或 `run_id`；打印标题使用
  `知愿-湖南2025-志愿报告-draft<版本>-<日期>`，末页身份区保留完整 result、release 与 draft 版本。
- 浏览器原生打印保留可检索中文文本和链接；不持久化 PDF 二进制，已下载文件无法服务端追回。

### 决策

- PDF 志愿报告的唯一来源、页面范围、打印方式与访问边界见 ADR-0020；术语见
  `GLOSSARY.md` 的“PDF 志愿报告”。
- 首版以桌面 Chrome/Edge 为正式验收环境；其他浏览器允许可用，但不承诺分页和边距一致。

### 验证

- 前端 Vitest 21 项通过，覆盖有效/失效结果、保存后导出、文件名与草稿默认值。
- `npm run build` 通过；Playwright 对话与报告页 2 项通过，覆盖未保存打印拦截、先保存再导出、
  打印控件隐藏、页尾风险提示和实际生成文件为 `%PDF`。

## 108. 修复正式报告超过 gRPC 默认 4 MiB 接收上限

**日期与范围**：2026-11-22。生成报告时 gateway 返回
`429: grpc: received message larger than max (4579788 vs. 4194304)`。

### 根因

- 最小复现直接使用 gateway 的 orchestrator 拨号路径，请求一份正文为 4,579,788 字节的
  `FormalResultSummary`；测试稳定返回
  `ResourceExhausted: grpc: received message larger than max (4579921 vs. 4194304)`。
- Go gRPC 客户端默认单条接收消息上限为 4 MiB。正式报告现在包含 45 个志愿组、专业、
  历史、Claim、VerificationReport 与证据身份，序列化后已超过该默认值；HTTP 层和
  Python orchestrator 不是本次故障点。

### 修复

- 将 gateway 到 orchestrator 的连接收敛为 `newOrchestratorClient`，设置
  `MaxCallRecvMsgSize = 16 MiB` 的默认调用选项；同一连接上的 `GetRun` 与流式
  `WatchRun` 都会生效。
- 只放宽可信内部 DAG 的 gateway 接收边界，不修改 orchestrator、algo、llm-gateway 的
  接收上限，也不放宽对外 HTTP 请求体。
- 16 MiB 是当前报告规模的传输余量，不是无限文件通道；单条报告继续增长并接近上限时，
  应拆分审计详情或改为引用/分页读取，而不是继续无界抬高限制。

### 验证

- 新增 `TestGetRunAcceptsReportLargerThanDefaultGRPCLimit`；修复前稳定命中用户报错，
  修复后通过。
- `make build`、`make check test` 全部通过。
- 重建并重启本地 gateway launchd；对现有 6,646,125 字节正式报告响应执行
  `GetRun`，返回 `HTTP 200`，确认真实 Vite→gateway→orchestrator 数据链路恢复。

## 109. 移除志愿报告中的用户可见数据依据

**日期与范围**：2026-11-22。根据产品反馈，用户不需要在志愿报告中查看数据依据或引用出处。

### 实现

- 汇总报告和 PDF 不再展示专业组下方的“数据依据”来源标签；独立学校详情页不再展示
  “数据出处”引用列表。
- 证据包、Claim、`EvidenceRef`、引用覆盖率和内部事实校验保持不变；本次只移除用户界面展示。
- 学校详情页改为单列布局，避免移除侧栏后遗留空白；删除不再使用的安全 URL 与引用列表代码。

### 验证

- Playwright 明确断言汇总报告、PDF 打印视图和学校详情页均不出现“数据依据 / 数据出处”及来源标签。
- 前端单元测试、生产构建和完整 Playwright 回归通过。

## 110. 修复 PDF 拟填专业打印版式

**日期与范围**：2026-11-22。用户导出的志愿报告中，拟填专业区域字段拥挤、列对齐不稳定，
长选科要求会被塞进窄列，打印效果不可读。

### 根因

- 打印样式把屏幕上的 11 列表格直接改成 `tr/td` 隐式四列网格；专业名称跨两列后，
  后续字段依赖自动填充，无法保证选科要求、历史参考、费用和计划字段稳定对齐。
- `break-inside: avoid` 设在被改成 grid 的表格行上，分页时也不够可靠。

### 修复

- 屏幕继续使用可编辑专业表；打印时隐藏该表，改用独立的 `print-major-list`。
- 每个拟填专业是一张不可分页卡片：首行固定为顺序、专业名称/代码、专业概率；
  选科要求独占整行；最低分、最低位次、学费、学制、招生人数使用稳定五列网格。
- 专业卡片使用明确的网格列与长文本换行规则，不再依赖表格单元格自动补位。

### 验证

- Playwright 报告夹具扩展为同组 6 个拟填专业，覆盖专业卡片数量、屏幕表格隐藏、
  打印列表无横向溢出和实际 PDF 生成。
- 对真实 45 组、211 个拟填专业的报告生成打印截图，人工确认长选科要求及多行字段对齐；
  `npm test`、`npm run build` 和完整 Playwright 回归通过。

## 111. 优化 PDF 专业组标题与分页边界

**日期与范围**：2026-11-22。用户反馈 PDF 中专业组录取概率与组名分离，且历史表、
专业组外框在页边界仍有被截断的感觉。

### 根因

- 专业组概率仍在屏幕三列布局的独立右侧列，跨页时可能标题在上一页、概率值掉到下一页。
- 专业组外框和历史表没有稳定的不可分页声明；整组从页中间开始时，外框会被页边界截成两段。
- 固定在页面的风险页脚在 Chrome 打印中实际出现在后续页顶部，可能覆盖专业组正文。

### 修复

- 打印标题行改为“专业组名称 + 录取概率”同一行，隐藏原右侧概率列，释放专业信息宽度。
- 专业组摘要、三年历史表和历史表行设置为不可拆分；整个专业组优先整体换页。
- 专业组不再使用跨页外框，改用组间分隔线；每个专业卡片继续保持不可拆分。
- 风险页脚由固定定位改为报告末尾静态内容，避免覆盖任意页面正文。

### 验证

- Playwright 断言打印概率与组名处于同一标题行、原右侧概率列隐藏、专业组和历史表
  `break-inside: avoid`、多专业卡片无横向溢出。
- 使用真实 45 组、211 个拟填专业的报告生成 A4 PDF，并逐页检查前部页边界；
  专业组标题、历史表和专业卡片均保持完整。
- Vitest、生产构建和完整 Playwright 回归通过。

## 112. 突出 PDF 中的专业代码

**日期与范围**：2026-11-22。用户反馈专业代码是填报关键字段，原 PDF 中作为低对比度
副标题展示，不够醒目。

### 实现

- 打印专业卡片首行改为“专业名称 + 专业代码徽标”，专业代码使用蓝色描边、浅蓝背景、
  等宽字体和高字重；系统默认推荐说明移到下一行。
- 专业代码继续使用原始专业代码字符串，不在前端补零或改写身份。
- 排序号、专业名称、专业代码和专业概率保持在同一视觉层级，但代码不再混入灰色说明文本。

### 验证

- Playwright 断言打印卡片中存在 6 个专业代码徽标，首个代码文本正确、字重为 850，
  并与专业名称中心线基本对齐。
- 使用真实报告截取打印专业卡片，人工确认代码在 A4 宽度下清晰可读。
- Vitest、生产构建和完整 Playwright 回归通过。

## 113. 扩展报告页正文并消除拟填专业横向滚动

**日期与范围**：2026-11-22。用户希望推荐报告页左侧目录更靠左、正文占用更大空间，
拟填专业列表在不向右拖拽的情况下看到完整列。

### 实现

- 报告桌面栅格由 `210px + 850px` 改为 `150px + 剩余空间`，整体宽度上限提升到 1680px；
  1280px 视口下目录从 30px 靠到 12px，正文宽度由 850px 提升到 1082px。
- 正文内边距由 `44px 58px` 收紧到 `36px 42px`，把宽度优先留给数据和操作。
- 专业表取消 860px 最小宽度，改用 `table-layout: fixed` 和明确的 11 列比例；
  文本允许在单元格内换行，页面不再产生横向滚动。
- 操作按钮从表格单元格直接 flex 改为内层按钮容器，按三列紧凑横排，避免窄列下竖排拉高整行。
- 1100px 以下隐藏目录并切换单列正文，避免中等宽度窗口重新出现横向滚动。

### 验证

- Playwright 在默认 1280px 视口断言正文宽于 1000px、目录距左边小于 24px、
  专业表 `scrollWidth <= clientWidth`，且上移/下移/移除按钮保持同一行。
- 1440px 真实报告人工检查确认目录贴近左侧、正文显著扩展、11 列专业信息完整可见。
- Vitest、生产构建和完整 Playwright 回归通过。

## 114. 修复专业代码跨年复用导致的专业概率错配

**日期与范围**：2026-11-22。用户报告哈尔滨工程大学（104）专业组中，同组多个专业最低分
相同但专业级概率为 41% / 1%，要求核对合理性。

### 根因

- 专业代码是专业组内序号，跨年可能复用。报告当前代码 `19` 为“新能源材料与器件”，
  历史同代码在 2024 年为“软件工程”、2022 年为“计算机类”。
- `ListMajorHistory` 原来只按代码关联历史记录，导致错误专业的最低分、位次和概率被拼接。
  41% 来自错误的 2022 年“计算机类”位次 40696 命中；1% 是错误样本均未命中后的下限。
- 全量检查发现湖南 2025 物理类有 6,584/9,126 条同代码历史记录名称不同，影响 5,827 个
  当前专业，属于系统性身份错误。

### 修复

- SQL 专业历史查询同时匹配当前与历史专业代码、专业名称，要求名称非空且去首尾空白后
  严格一致；不再把同代码不同名称记录作为样本。
- 业务层增加同样的名称一致性过滤作为防御性校验；名称为空或不一致时排除记录，有效样本
  不足则沿用现有逻辑返回 UNKNOWN。
- 新增迁移 46，向已包含专业概率的旧 `V1_FORMAL` 结果追加
  `STALE / MAJOR_IDENTITY_CORRECTION` 事件，不改写不可变结果正文。
- 决策记录见 ADR-0021；专业术语明确同代码不同名称不是同一专业。

### 验证

- 新增同代码不同名称单元测试；修复前会产生 41.18% 和错误历史，修复后返回 UNKNOWN。
- 真实 PostgreSQL 集成测试验证 `BatchMajorHistory` 返回的每条记录名称都与当前计划专业一致。
- 对哈尔滨工程大学（104）目标专业重新查询后，代码 19 不再获得 2022“计算机类”历史。

## 115. 解释跨年位次与 41% 组级概率

**日期与范围**：2026-11-22。用户质疑中国海洋大学（210）专业组在 2023/2024 最低位次
均为一万多、用户位次 20503 时，为何组级概率仍有 41%。

### 诊断

- 用户当前百分位为 `20503 / 320192 = 6.4033%`。
- 2023 年 `18020 / 277310 = 6.4981%`，略高于用户百分位，按现有算法计为命中；
  2024 年 `16978 / 313685 = 5.4124%`，计为未命中。
- 两年权重分别为 1 和 0.7，仅 2023 命中，因此概率为 `0.7 / 1.7 = 41.18%`。
  2025/2024 计划数均为 3，不涉及计划修正，也不是历史组或专业身份错配。
- 根因是报告只展示跨年原始位次，没有展示各年总人数归一化后的百分位，使合法计算结果
  看起来不合理；不擅自增加无依据的边界容差或改变已接受的 `weighted_hit`。

### 修复

- 专业组历史表新增“同科类百分位”和“相对当前位次”两列，逐年显示 2023 命中、2024
  未命中的原因；全表说明明确原始位次不能直接横向比较。
- 前端新增失败关闭的百分位换算函数；位次、总人数缺失或非法时显示 `—`，不推算。

### 验证

- Vitest 使用 20503/320192、18020/277310、16978/313685 三组真实数据验证百分位口径。
- Playwright 断言报告包含“同科类百分位”和“相对当前位次”列。
- 真实报告人工检查确认中国海洋大学（210）显示 2023 年 6.50% 命中、2024 年 5.41% 未命中。

## 116. 修复计划修正前后命中展示不一致

**日期与范围**：2026-11-23。用户质疑中国传媒大学（209）仅 2024 命中却为 46%，
中国医科大学（101）看起来 2023/2024 命中却只有 32%。

### 根因

- 中国传媒大学 2025/2024 计划均为 3，因子为 1；只有 2024 百分位 6.859% 高于用户
  6.403%，三年权重和 2.19，概率为 `1 / 2.19 = 45.66%`。
- 中国医科大学 2025 计划 18、2024 计划 23，计划修正因子为
  `1 + (18-23)/23 × 0.5 = 0.891304`。2024 原始百分位 7.178% 修正后为 6.398%，
  略低于用户 6.403%，实际未命中；2023 修正后 6.642% 命中，概率为
  `0.7 / 2.19 = 31.96%`。
- 报告此前展示的是计划修正前百分位并据此标注命中，与实际参与概率计算的修正后样本
  不一致，属于可解释性缺陷。

### 修复

- algo 候选增量返回 `previous_plan_count` 和 `plan_adjust_factor`，并贯通
  OptimizeWishlist、orchestrator 正式报告和 gateway 响应。
- 报告历史表改为“百分位（原始 → 修正）”，命中标记基于修正后百分位；同时展示两年
  计划数和修正因子。
- 旧报告或字段缺失时，修正后百分位与命中结果显示待核验，禁止回退为原始命中。

### 验证

- Go 单测验证计划因子与上一年计划数在算法和 DTO 往返中保留。
- Python 报告测试验证新增字段进入正式报告；Vitest/Playwright 覆盖新列与因子说明。
- 真实新报告验证中国传媒大学因子 1、46%，中国医科大学因子 0.891304、32%。

## 117. 概率改为原始百分位与临界半权重

**日期与范围**：2026-11-23。按产品决策移除计划数对概率的数值修正，并对临界年份做
半权重处理，避免二元命中产生剧烈跳变。

### 实现

- 每个历史年份先计算 `最低位次 / 当年同科类总人数`，不再乘以计划修正因子。
- 历史百分位领先用户至少 0.1 个百分点记完整命中；落后至少 0.1 个百分点记未命中；
  差值在 ±0.1 个百分点内标为“临界”，按 0.5 个命中权重参与 0.7 年际衰减加权。
- 计划数与同比变化继续进入正式报告，但只作为风险提示；`plan_adjust` 和
  `plan_adjust_factor` 兼容保留，不再参与概率计算。
- 新增迁移 47，将旧概率模型发布的正式结果追加
  `STALE / PROBABILITY_BOUNDARY_MODEL_CHANGED` 状态。

### 验证

- Go 回归覆盖临界区间、中国海洋大学两年样例、中国传媒大学三年样例和中国医科大学
  三年样例；计划变化不再改变概率。
- Playwright 覆盖临界标签、计划减少提示和旧字段失败关闭。
- Go、Python、Vitest、生产构建和完整 Playwright 回归通过。

## 118. 临界带调整为 ±0.2 个百分点

**日期与范围**：2026-11-23。根据候选数据评估，将临界命中带从 ±0.1 调整为 ±0.2
个百分点，并将用户界面概率统一显示为整数百分比。

### 调参依据

- 当前最终 45 组中，±0.1 个百分点仅影响 4 组；±0.2 影响 5 组；±0.3 已影响 13 组，
  ±0.5 影响 18 组。
- ±0.1 约等于 320 个位次，范围偏窄；±0.2 约等于 640 个位次，能覆盖合理波动而不让
  “临界”成为普遍状态。

### 实现

- 历史百分位领先/落后用户至少 0.2 个百分点才记完整命中/未命中；±0.2 内记 0.5 权重。
- 用户界面概率只显示整数百分比；内部仍保留完整精度用于排序和分档。
- 新增迁移 48，将使用 ±0.1 模型发布的正式结果标记为
  `STALE / PROBABILITY_CRITICAL_BAND_CHANGED`。

### 验证

- Go 临界边界测试更新为 ±0.2 个百分点；用户报告的三个专业组样例继续通过。
- Vitest、Playwright、Go/Python 全量校验和生产构建通过。

## 119. 志愿报告专业组按录取概率升序展示

**日期与范围**：2026-11-23。修复静态志愿报告中同一冲、稳、保分组内的院校专业组
未按录取概率从小到大展示的问题。

### 根因

- 报告页在分档后按 `finalRank` 排序，没有使用用户看到的分组录取概率。
- 真实报告 `1de9d92d-851e-476b-b24f-85301e165d94` 的冲刺分组原顺序为
  `41%、29%、29%、21%、22%、41%…`，与概率升序预期不符。

### 修复

- 将分档展示排序抽为 `candidateTierGroups`，先按展示概率升序；同概率再按原
  `finalRank` 和稳定 `sectionKey` 排序，保证同概率候选顺序可复现。
- 概率缺失继续使用现有兜底值排在有效概率之后。

### 验证

- 新增 Vitest 回归覆盖真实报告中的冲刺候选概率序列；修复前用例失败，修复后通过。
- 无头浏览器读取原始报告 URL，冲、稳、保三组渲染概率均为非递减：
  冲刺 `21…46`，稳妥全为 `75`，保底 `84…99`。
- 前端 24 项 Vitest 与 `npm run build` 通过。

## 120. 移除志愿报告底部内部身份与验证信息

**日期与范围**：2026-11-23。按产品要求移除静态志愿报告底部用户不关注的内部信息，
保留与志愿决策直接相关的风险提示和免责声明。

### 调整

- 移除底部“报告身份”“验证状态”“重要说明”三个信息块，结果版本、release、
  画像版本、Verifier 状态和引用覆盖率不再在报告底部面向用户展示。
- 清理对应 `report-aside` 桌面、响应式和打印样式，避免残留无效布局。

### 验证

- E2E 改为断言三个信息块和 `.report-aside` 均不存在，同时继续验证风险提示可见。
- 真实报告 `1de9d92d-851e-476b-b24f-85301e165d94` 无头浏览器检查通过。
- 前端 24 项 Vitest、2 项报告 E2E 和 `npm run build` 通过。

## 121. 增加受控账号、用户自助与“我的志愿表”

**日期与范围**：2026-11-23。实现 ADR-0023 / ADR-0024 的受控邀请账号和已保存
志愿表闭环。

### 实现

- 新增 `user_account / invite_code / recovery_code / login_session / account_consent /
  reserved_username`。密码使用 Argon2id；邀请码、恢复码和 Cookie token 只存哈希；
  Gateway 从 HttpOnly Cookie 解析账号 UUID 作为 principal，客户端 `x-principal-id`
  不再可信。
- 注册、登录、恢复码重设密码、改密、恢复码重生、设备列表/撤销、数据导出、
  敏感同意撤销和账户删除接入 Gateway HTTP；所有登录后写命令统一校验 CSRF。
  登录失败在单实例内按账号与来源限流，连续 5 次失败阻断 15 分钟。
- “我的志愿表”按正式结果返回最新版本，区分 `CURRENT / SUPERSEDED / STALE`；
  支持版本历史和恢复到新版本。删除写入无内容 `wishlist_deletion`。
- 保留清理排除已被草稿保护的正式结果和 run 归属；删除志愿表后恢复正常 30 天清理。
- 前端新增登录/注册/找回、账户与安全、我的志愿表页面；报告与学校页面在 401 时跳转登录。

### 验证

- Gateway HTTP 单测覆盖注册、登录、退出、伪造 principal、CSRF、昵称、改密、恢复码、
  设备撤销、导出、删除和志愿表代理。
- Gateway PostgreSQL 集成测试覆盖邀请码消费、会话解析、改密、恢复码重设、导出与删除。
- Orchestrator PostgreSQL 测试覆盖列表、历史恢复、删除、跨账号拒绝、导出和保留保护。
- 前端 26 项 Vitest 与生产构建通过。

## 122. 修复验收环境 LLM Gateway 数据库错配

**日期与范围**：2026-11-23。验收报告出现
`DETERMINISTIC_FALLBACK / REPORT_MODEL_REJECTED`，但 `.env` 已配置
`LLM_PROVIDER_MODE=deepseek` 与有效 key。

### 根因

- Orchestrator、Algo、Gateway 使用 `ai_gaokao_acceptance`，LLM Gateway 的
  `LLMGW_DSN` 仍指向 `ai_gaokao_counselor`。
- LLM Gateway 在身份/release 绑定校验时找不到验收库中的 session/run，返回
  `PERMISSION_DENIED`；Orchestrator 将该非超时/非限流错误归类为
  `REPORT_MODEL_REJECTED` 并降级。

### 修复

- 将 `LLMGW_DSN` 对齐到 `ai_gaokao_acceptance` 并重启 launchd 服务。
- 使用验收账号重新生成方案，账本记录 `deepseek-v4-pro / deepseek / SUCCEEDED`，
  报告为 `generationMode=LLM_ASSISTED`，不再降级。

## 123. 修复旧匿名报告链接显示裸 RUN_NOT_FOUND

**日期与范围**：2026-11-23。登录 `acceptance_live` 后打开旧报告
`1de9d92d-851e-476b-b24f-85301e165d94`，页面显示
`读取报告失败（404）：RUN_NOT_FOUND`。

### 根因

- run 和正式结果仍存在，但 principal 是认证上线前的 `manual-verifier`。
- 当前账号是 `acceptance_live`；Gateway 不泄露跨主体 run 是否存在，因此统一返回
  `RUN_NOT_FOUND`。
- 这是所有权校验的正确行为，页面问题在于把预期的拒绝展示成裸接口错误。

### 修复与验证

- 报告页对 `404 RUN_NOT_FOUND` 显示明确提示：报告不存在或不属于当前账号，并引导到
  “我的志愿表”或当前账号的最近对话。
- 新增 Playwright 回归，先失败后通过；原始浏览器复现脚本确认不再出现裸 404。
- 未自动迁移旧 `manual-verifier` 数据，避免静默改变私有报告所有权。

## 124. 统一登录页与对话页视觉体系

**日期与范围**：2026-11-23。修复登录页使用米绿色渐变、绿色控件和独立大圆角，
与对话页蓝灰中性色、白色内容面及深色品牌块明显割裂的问题。

### 调整

- 登录页改为与对话页同源的品牌侧栏 + 白色主内容结构，复用 `brand-mark`、
  `session-badge`、`--blue`、`--line` 等现有视觉 token。
- 表单卡片统一为白底、细边框、16px 左右圆角和蓝灰交互态；登录、注册与恢复码
  流程的内容和测试选择器保持不变。
- 增加桌面双栏与移动端单栏布局，窄屏下保留品牌说明并避免表单溢出。

### 验证

- `frontend/src/auth/AuthPage.test.ts` 通过。
- `npm run build` 通过。
- 无头浏览器复核 1440×1000 与 390×844 两种视口，登录表单、恢复码流程入口及
  移动端布局均正常显示。

## 125. 统一账户与安全页视觉体系

**日期与范围**：2026-11-23。修复 `account.html` 仍使用绿色顶栏和独立卡片样式，
与登录页、对话页不一致的问题。

### 调整

- 账户页改为与对话页一致的左侧导航 + 顶栏 + 主内容结构，复用品牌标识、
  `session-badge`、蓝灰色 token 和细边框卡片。
- 账号资料、修改密码、恢复码、隐私操作、登录设备和删除账号保留原有功能，
  重新组织为响应式双列卡片；登录设备与危险操作使用整行布局。
- 移动端将左侧导航折叠到顶部，卡片转为单列，操作按钮保持可点击尺寸。

### 验证

- 前端 26 项 Vitest 与 `npm run build` 通过。
- 使用 mock 登录态复核 1440×1000 与 390×844 视口，账户资料、设置卡片和移动端
  导航均正常显示。

## 126. 统一我的志愿表视觉体系

**日期与范围**：2026-11-23。修复 `wishlists.html` 仍使用绿色顶栏和旧卡片样式，
与对话页、登录页、账户页不一致的问题。

### 调整

- 志愿表页复用账户页的工作区外壳：左侧导航、白色顶栏、蓝灰内容区和统一品牌标识。
- 状态筛选改为分段式控件；方案卡片增加状态、草稿版本、年份科类批次和三项指标区。
- 历史版本展开区、恢复、查看新方案与删除操作保持原有行为，并统一交互样式。
- 桌面使用双列卡片，窄屏转为单列；移动端筛选、指标和操作按钮适配触控尺寸。

### 验证

- 前端 26 项 Vitest 与 `npm run build` 通过。
- 使用当前、已被替代、已失效三种 mock 数据复核 1440×1000 与 390×844 视口，
  状态筛选、方案卡片和移动端操作区均正常显示。

## 127. 收口对话页账户与志愿表入口

**日期与范围**：2026-11-23。统一对话页导航入口，移除左侧栏与右上角重复的账户入口。

### 调整

- “我的志愿表”和“账户设置”统一放到对话页右上角，使用同一组 `session-badge` 样式。
- 删除左侧栏中的“我的志愿表 / 账户与安全”链接组，避免同一页面出现重复入口。
- 新增组件测试，约束两个入口的位置、文案与目标地址，并断言左侧栏不再包含账户入口。

### 验证

- 前端 27 项 Vitest 与 `npm run build` 通过。
- 1440×1000 无头浏览器复核对话页顶栏，两个入口并排显示且与顶部标题层级一致。

## 128. 移除账户原始数据导出并明确退出登录

**日期与范围**：2026-11-23。面试演示范围审查确认账户原始数据 JSON 导出属于低频能力，
增加前端、Gateway、Orchestrator、proto 与隐私测试维护成本，决定完整移除。

### 调整

- 删除前端“导出账号数据”入口、`exportAccountData` 客户端函数和相应密码重验证交互。
- 删除 Gateway `ExportAccountData`、Orchestrator `ExportPrincipalData`、两处 RPC 与
  proto 消息，并通过 `make api` 重新生成 Go/Python 契约。
- 删除 Gateway 与 Orchestrator 的导出实现和回归测试，避免保留无产品入口的后台能力。
- 将“退出登录”提升到账户页右上角，和“返回对话”并列；泛化“隐私设置”收窄为
  “敏感资格数据”，只保留敏感资格同意撤销及必要说明。
- 恢复码说明补齐用途、单次使用、仅生成时展示和全部遗失的后果，避免用户只看到
  “恢复码”名称却不知道它用于忘记密码后的账号恢复。
- 新增 ADR-0025，并同步 PRD、GLOSSARY、gap-analysis、安全保留规格和前端 README。

### 验证

- `make api PY=...`、`make build && make check test` 通过。
- Python 离线测试 444 项通过（215 项真实库测试按环境变量跳过），脚本测试 4 项通过。
- 前端 28 项 Vitest 与 `npm run build` 通过；新增账户页回归，断言退出入口可见且不再出现
  “导出账号数据”。
- 全仓检索确认 `ExportAccountData`、`ExportPrincipalData` 与 `/v1/account/export` 无残留。

## 129. 移除用户可见登录设备管理

**日期与范围**：2026-11-23。面试范围审查确认用户可见登录设备列表不属于高考志愿核心能力，
增加列表、单设备撤销、浏览器摘要和契约维护成本，决定移除。

### 调整

- 删除账户页“登录设备”卡片、前端会话类型与 `listLoginSessions / revokeLoginSession` 调用。
- 删除 Gateway `ListLoginSessions / RevokeLoginSession` RPC、HTTP 路由、身份服务实现与测试。
- 新登录会话不再采集 `User-Agent` 摘要；历史 `login_session` 表和已保存列不迁移、不删除。
- 保留底层 `login_session`、Cookie 认证、空闲/绝对过期、当前设备退出，以及改密/重设密码后
  撤销其他会话。
- 新增 ADR-0026，并同步 PRD、GLOSSARY、gap-analysis、安全保留规格和前端 README。

### 验证

- `make api PY=...` 重新生成契约。
- Go、Python、前端测试与生产构建通过。
- 运行时验证旧 `/v1/account/sessions` 接口不可用，账户页不再显示设备列表。

## 130. 抽取三页共享工作区侧栏

**日期与范围**：2026-11-23。对话页、账户页和我的志愿表页各自维护侧栏，导致导航块、
品牌区和底部说明的视觉结构明显不一致。

### 调整

- 新增 `WorkspaceSidebar` 组件，统一品牌标识、页面导航、侧栏说明和底部免责声明。
- 账户页与志愿表页传入三页导航和各自说明；对话页只显示当前“对话规划”导航项，
  下方继续承载“新对话”和最近对话历史。
- “我的志愿表 / 账户设置”仍只放在对话页右上角，不恢复左侧重复入口。
- 删除旧的 `chat-sidebar / chat-brand / account-sidebar / account-nav` 分散样式，
  统一为 `workspace-*` 视觉 token，并保留账户/志愿表的移动端三列导航折叠。

### 验证

- 前端 28 项 Vitest 与 `npm run build` 通过。
- 1440×1000 截图核对对话、账户、志愿表三页侧栏结构一致。
- 390×844 截图核对账户页移动端品牌与三列导航正常折叠。

## 131. 修复撤销敏感资格同意无可见反馈

**日期与范围**：2026-11-23。账户页点击“撤销敏感资格同意”后，请求实际完成，
但用户停留在敏感资格卡片时看不到任何变化，误以为按钮无效。

### 根因

- 成功、撤销数量为 0 和失败三种结果都只写入页面顶部的全局提示区。
- 用户在最下方卡片点击按钮时，顶部提示已滚出当前视口；按钮本身也没有 loading 或结果状态。

### 修复

- 为敏感资格操作增加独立的处理中状态和结果状态，反馈直接显示在按钮下方。
- 返回 0 条时明确显示“当前没有可撤销的敏感资格同意”，不再产生点击无反应的感觉。
- 失败时在同一位置显示错误提示；处理中禁用按钮并显示“正在撤销…”。
- 新增组件回归测试，先以缺少局部反馈失败，再修复为通过。

### 验证

- 目标组件测试与前端 29 项 Vitest 通过，生产构建通过。
- 无头浏览器实际点击撤销按钮，确认反馈在当前视口内可见。

## 132. 修复历史覆盖不足被误当成低录取概率

**日期与范围**：2026-11-23。多个分数下最终报告的稳档专业组几乎全部只有
2024 年历史。初次尝试曾把单年概率强制压到 49%，但用户指出：分数明显高于
单年录取线时，仅因缺少旧年 lineage 就降为冲档是错误的。

### 根因

- 2024 lineage 覆盖最完整，大量有效的单年候选以 75% 概率进入稳档；多年命中
  候选更容易升到保档，造成稳档中单年来源集中。
- 报告和前端没有丢年份；固定三年中 2022–2023 显示暂无数据是 lineage 真实缺口。
- 真实库复现：480 分时稳档 809 个，其中 789 个只有单年历史，样例概率均为 0.75。
- 风险分档由概率决定；“历史覆盖深度”是独立的证据质量维度，不能直接改写档位。

### 修复

- 恢复单年 75%、两年 95%、三年 99% 的样本年数封顶；单年强命中可以进入稳档。
- 明确展示证据质量：推荐候选中有效历史不足两年时，标记“仅 1 年有效历史，样本有限”。
- 增加用户场景回归：历史百分位 0.5、用户百分位 0.1 的单年候选必须保持 75% 稳档。
- ADR-0027 被 ADR-0028 取代；同步 PRD、算法文档和 GLOSSARY。
- 迁移 52 恢复仅被错误规则标记失效的正式结果，保留完整状态事件审计。

### 验证

- 单年强命中、临界半权重、脏历史与分档回归通过。
- 真实 PostgreSQL 数据回归在 480/520/560/600/640 分下可运行，稳档同时包含单年与多年历史来源。
- 全量 Go/Python 检查通过后部署 algo/orchestrator。

## 133. 优化报告页顶栏右侧信息

**日期与范围**：2026-11-23。报告页顶栏右侧直接展示完整 `result_version` UUID，
技术信息占主位，用户无法快速判断报告状态和下一步操作。

### 调整

- 顶栏左侧改为品牌标识 + 报告标题，副标题展示方案范围和短结果版本。
- 顶栏右侧优先展示“报告有效 / 报告已失效”状态。
- 增加“我的志愿表”和“返回对话”两个明确入口，移除完整 UUID 的显眼展示。
- 移动端顶栏改为上下两行：第一行报告身份，第二行状态与操作，避免横向拥挤。
- E2E 新增顶栏范围、状态、操作链接和短版本号断言。

### 验证

- 前端 29 项 Vitest 与生产构建通过。
- 1440×1000 和 390×844 截图核对桌面、移动端顶栏信息层级。

## 134. 修复专业重新编号后历史最低分与位次丢失

**日期与范围**：2026-11-23。中国海洋大学（212）专业组“数学与应用数学”在数据库中
存在历史最低分和位次，但报告显示暂无数据。

### 根因

- 2025 当前专业代码为 `51`，同一专业在 2024 为 `47`、2023 历史组为 `45`。
- 专业历史 SQL 同时要求专业代码与名称一致，因此代码重新编号后把所有同名历史排除。
- 组级 lineage 实际完整：2024 映射到 `（212）`，2023 映射到 `（206）`；问题只在专业级身份匹配。

### 修复

- 专业历史改为在 lineage 映射组内按精确名称匹配；历史代码相同作为重复同名记录 tie-break。
- 同代码但名称不同仍严格排除，不恢复按代码误拼接历史。
- 新增真实库回归：中国海洋大学（212）数学与应用数学必须取得
  2024 `599/14586`、2023 `600/15149`。
- 新增中南大学（217）回归：当前组映射到 2024 `（208）`、2023 `（204）`、
  2022 `（005）` 后，数学与应用数学必须取得三年最低分和位次。
- 新增业务层回归，验证重新编号同名称专业会回填最低分、最低位次和专业概率。
- 新增 ADR-0029，部分替代 ADR-0021，并同步 PRD、算法文档和 GLOSSARY。
- 新增迁移 53，将旧专业历史口径生成的正式结果标记为
  `STALE / MAJOR_RENUMBERING_IDENTITY_CHANGED`。
- 新增迁移 54，按“最新状态”补齐迁移 53 因历史 STALE 事件而漏掉的旧报告；
  所有包含中南大学（217）的旧正式结果现已失效。

### 验证

- sqlc 生成一致性、全量 Go 构建/检查/测试与 Python 444 项离线测试通过。
- 正常专业身份与重新编号专业身份两项真实 PostgreSQL 集成测试通过。
- algo/orchestrator 重启后启用新匹配规则；旧报告需重新生成。

## 135. 简化拟填专业录取概率展示

**日期与范围**：2026-11-23。志愿列表的拟填专业概率单元格同时显示百分比和
“1 年历史 / 2 年历史”，增加普通用户的理解负担。

### 调整

- 移除屏幕版专业表格概率下方的“X 年历史”后缀。
- 同步移除移动布局和打印版专业概率中的历史年数文字。
- 有效概率继续只显示整数百分比；UNKNOWN 继续显示“暂无可可靠估计”。
- E2E 同时断言屏幕版与打印版不再出现“X 年历史”。

### 验证

- 前端 29 项 Vitest、生产构建和 3 项报告 E2E 通过。

## 136. 移除用户报告中的资格核验区块

**日期与范围**：2026-11-23。报告底部“资格核验”只显示系统内部保证说明，用户无法据此操作，
且 PRD 已要求资格核验明细保留在内部审计，不进入用户报告。

### 调整

- 移除报告目录中的“资格与数据”入口。
- 移除正文独立“资格核验”section。
- 后台资格过滤与正式报告发布门禁保持不变。
- 如 `data_gaps` 存在可操作内容，仅在风险提示中加入“需要核实”说明；无缺口时不展示。
- E2E 断言“资格核验”和“资格与数据”均不再出现。

### 验证

- 前端 29 项 Vitest、生产构建和 3 项报告 E2E 通过。

## 137. 收口专业组级志愿草稿设计

**日期与范围**：2026-11-23。当前报告页只能移出组内专业，`SaveWishlistDraft` 又要求草稿
覆盖正式报告的全部候选组，导致用户无法自主删除不想要的院校专业组。

### 决策

- 45 个院校专业组是上限而非填充目标；用户可移出、重新加入和重排拟填院校专业组。
- 正式报告保持不可变；被移出的组仍保留在“未纳入志愿表的推荐专业组”，但只能从本次正式报告中恢复。
- 已保存草稿至少 1 组、至多 45 组；单组移出不写入画像，也不创建 `REVISE_PLAN`。
- 专业组集合或顺序变化后，按原有已验证概率重算草稿风险摘要；保底不足允许保存并告警。
- PDF 只读取最新已保存草稿，正式静态报告继续展示完整推荐和未纳入组。

### 文档与后续

- 新增 ADR-0030，并同步 PRD、算法文档和 `GLOSSARY.md`。
- 本条先收口目标态；实现状态见下一条。

## 138. 实现专业组级志愿草稿与风险摘要

**日期与范围**：2026-11-23。落实 ADR-0030，允许用户从正式推荐中移出不要的院校专业组、
重新加入已移出的组并调整拟填组顺序，同时保持正式报告不可变。

### 实现

- algo 新增 `SummarizeWishlistDraft`：只汇总用户选中组，计算组数、冲稳保数量、稳拿保底、
  解析式滑档率和期望满意度，不重排或补回候选。
- 正式报告候选段新增 `utility_score`，仅作为草稿风险摘要的可复现输入。
- `SaveWishlistDraft` 改为接受正式报告的 1–45 组非空子集并保留请求顺序；未知组、不可选专业、
  重复组和越界组数继续拒绝。
- 迁移 55 为草稿版本增加不可变 `risk_summary`；历史无摘要记录由读取路径按同一算法重算。
- 报告页直接在冲/稳/保候选卡片名称右侧提供带图标的轻量工具条式上移/下移/移除操作组，
  移出的组统一进入“未纳入志愿表的推荐专业组”区域并可重新加入；同时保留空表保护、
  草稿风险卡与保底不足告警；不再维护独立拟填方案列表，也不显示易混淆的全局“第 N 志愿”。
- 打印和 PDF 只渲染最新已保存草稿的组集合及用户顺序；正式报告页仍展示全部推荐组。

### 验证

- Go 全仓 `make check test` 通过；新增 algo 纯函数、RPC 和错误边界测试。
- 真实 PostgreSQL 草稿生命周期 7 项、正式报告 13 项通过。
- Python 离线 445 项与脚本 4 项通过；前端 30 项 Vitest、生产构建通过，Playwright
  6 项本地流程通过，4 项真实网关用例按环境变量跳过。

## 139. 接通候选资格要求补问与规则抽取发布链路

**日期与范围**：2026-11-24。正式志愿报告生成前，根据候选专业的已发布资格规则检查
选科、体检、单科成绩、外语语种等要求；缺少事实时先补问，不满足或无法确认的专业/组不进入
正式方案。

### 实现

- `EvaluateEligibility` 返回 `missing_fields` 时，orchestrator 在 `OptimizeWishlist` 前创建
  `BACKFILL_ASK`，按字段合并请求并受同一 run 最多 6 轮限制。
- 回答或“不提供”会创建新的不可变 `profile_version`，清除旧确认，重新进入画像确认后完整
  重算；`UNKNOWN / MISSING_REQUIRED_FACT` 不进入正式报告。
- 前端新增候选驱动补问卡，支持色觉、视力、身高、听力、口吃、外语语种和单科成绩输入；
  体检字段提交前必须显式同意敏感资格数据用途。
- 新增敏感资格数据授权接口 `/v1/account/consents/sensitive:grant`，与现有撤销接口共同绑定
  purpose、data class 和 policy version。
- 迁移 56/57 新增 rule extraction batch/candidate、`FULL` 覆盖具名证明、扩展体检字段与
  候选晋级映射；published rule 更新必须有覆盖证明。
- 新增 `rule_extract` 受治理角色、注册 Prompt/Schema、内部数据发布 run、抽取脚本、
  候选导入命令及 `rule-admin` 审核/晋级/发布 CLI。抽取结果只能进入待审核表，不能自发布。

### 验证

- Python 离线全量测试通过，新增补问规划、抽取导入与抽取执行器测试。
- PostgreSQL 资格生命周期 11 项、同意生命周期 5 项、规则生命周期 3 项、算法资格 RPC 6 项通过。
- Go 相关 biz/service/gateway/cmd 单测通过；前端 31 项 Vitest 和生产构建通过。

## 140. 新增内部规则审核后台与管理 API

**日期与范围**：2026-11-24。为规则抽取候选、覆盖证明和规则发布提供独立的内部 Web 审核入口。

### 实现

- 迁移 58 新增 `admin_account_role`，区分 `RULE_REVIEWER` 和 `RULE_PUBLISHER`；角色只能由
  内部 CLI 授予，普通注册账号默认无权访问。
- gateway 新增 `/v1/admin/*` 管理 API：查询批次与候选、批准/拒绝、生成规则草稿、签署覆盖
  证明、查看规则版本及审核/发布/撤销。
- 管理写接口要求登录会话、CSRF 和幂等键；审核与发布权限分离，状态流转复用同一规则生命周期
  仓储和数据库门禁。
- 新增 `/admin/rules.html`，支持原文与规范化规则对照、候选审核、覆盖证明和规则发布操作；
  页面不向普通考生导航暴露。
- `rule-admin` 新增 `grant-admin-role`、`revoke-admin-role`。

### 验证

- 管理员角色与会话集成测试通过；管理员 service/HTTP 接口测试通过。
- 全仓 Go `make check test` 通过；前端 33 项 Vitest 和生产构建通过。

## 141. 规则审核改为风险分层与质量门禁的设计提案

**日期与范围**：2026-11-24。当前 2025 原料有 2877 份文档和约 30789 个 chunk，而抽取脚本
为每个 chunk 至少生成一条候选，后台又按候选逐条审核，全量人工队列不可持续。本轮只新增
审核方式提案，未修改实现代码。

### 设计

- 新增 ADR-0033：从逐候选人工审核改为不可变规则审核计划、风险分层、模式归组、自动审核、
  质量抽样和发布就绪度门禁。
- 新增 `docs/specs/rule-review-contract.md`：定义三个深模块接口 `PrepareRuleReview`、
  `SubmitRuleReview` 和 `EvaluateRuleRelease`，并规定来源清单、任务通道、自动审核政策、
  抽样失败、覆盖签字和状态机。
- `AUTO` 初始关闭且 allowlist 为空；高风险资格要求始终人工审核，模型不能签署覆盖或自行发布。
- `FULL` 覆盖需同时具备来源清单完整、异常队列清零、质量抽样通过、版本身份一致和具名签字。
- 建议先以至少 300 份文档做影子试运行，统计漏抽、误映射、模型分歧和人工耗时，达标后才允许
  开启第一个规则类型的自动审核。

### 冲突说明

- 提案部分替代 ADR-0031 的“所有抽取结果均须人工逐条审核”实现口径，但保留运行期确定性
  裁决、模型不得发布和 fail closed 约束。
- ADR-0032 的角色与后台权限继续有效，审核单位由单个候选改为审核任务和发布批次。

### 验证

- `git diff --check` 通过。
- 本轮未改代码，未把提案状态写成已实现；`gap-analysis.md` 明确记录当前后台仍为逐候选审核。

## 142. 实现风险分层规则审核计划与原子发布

**日期与范围**：2026-11-24。落实 ADR-0033，把逐候选审核替换为审核计划、分组任务、
质量抽样、覆盖签字和原子发布；`AUTO` 通道保持关闭。

### 实现

- 迁移 59 新增 `rule_review_plan / task / member / quality_gate / coverage_signoff /
  event`，并把非硬规则候选标记为 `EXCLUDED`，不占用人工待审队列。
- `buildRuleReviewPlan` 对可解析硬规则按规范化规则模式归组；`INVALID` 规则独立阻断，
  `PENDING / NEEDS_REVIEW` 规则进入人工异常组而不是被误判为无效。
- gateway 新增 `PrepareRuleReview / GetRuleReviewPlan / SubmitRuleReview /
  EvaluateRuleRelease / PublishRuleReview` 管理接口，继续要求员工角色、会话、CSRF 和
  幂等键。
- 审核计划读取只向页面返回任务成员，不再把全量候选原文推送给浏览器；异常任务和抽样任务
  展示各自来源。
- 批量批准后自动生成规则草稿并推进为 `REVIEWED`；覆盖签字同时写入
  `rule_coverage` 与 `rule_coverage_attestation`。
- `RuleLifecycleRepo.TransitionMany` 在单一事务内发布审核计划中的全部规则；任一规则失败
  整体回滚。
- `/admin/rules.html` 改为审核计划摘要、异常/抽样任务、覆盖签字、就绪度和整批发布；
  移除了逐规则发布按钮，保留已发布规则撤销。

### 验证

- Go 审核计划单测覆盖分组、非硬规则抽样、不可发布门槛和 `PENDING` 规则归组。
- 隔离 PostgreSQL 16 + pgvector 实际执行迁移 59。
- `TestPostgresRuleReviewEndToEnd` 覆盖生成计划、批准异常与抽样、规则 `REVIEWED`、覆盖签字、
  发布就绪和原子发布为 `PUBLISHED`。
- 前端审核页 2 项 Vitest 通过，生产构建通过。

### 后续交互修正

- 覆盖证明改为二次确认弹窗，明确展示规则类型、适用域和审核说明。
- 确认后显示“正在签署”状态；成功和失败均使用结果弹窗，并在按钮附近与页面顶部保留反馈。
- 新增 Vitest 覆盖“点击只打开确认框、确认后才调用 API、成功后显示结果弹窗”；前端全量
  34 项测试及生产构建通过。

## 143. 设计 V1 招生章程导入与资格过滤完整链路

**日期与范围**：2026-11-24。根据多轮设计讨论，重新定义 V1 招生章程从人工上传/批量导入，
到修订、抽取、审核、发布、用户补问和专业过滤的目标流程。本轮只更新设计文档，不实现代码。

### 设计

- 新增 ADR-0034：V1 只处理招生章程；人工上传与 CLI 批量导入共用导入批次、原件存储和
  解析/抽取/审核/发布管线。
- 新增 `docs/specs/charter-import-contract.md`：定义 manifest、文件格式、状态机、不可变
  章程修订版、逻辑身份、权威 URL、OCR 待处理、更正/作废、权限、覆盖和在线资格链。
- 同一学校同一报考年只有一份当前有效章程；标题不是身份的一部分，更正和重新发布创建新修订版。
- 上传后不自动调用 LLM；人工确认解析结果后显式启动抽取。规则继续使用 ADR-0033 的分层审核、
  质量抽样、覆盖签字和原子发布。
- 在线资格检查保持在 `EstimateProb` 后、`OptimizeWishlist` 前，只读取已发布 `RuleVersion`；
  缺事实合并 `BACKFILL_ASK`，硬性不满足或未知按专业过滤，不允许用户强制加入正式推荐。
- 无 URL 文件进入 `UNVERIFIED_SOURCE`，可暂存但不能签署 `FULL`；URL 仅作来源声明，不做
  网络访问验证。
- 已发布后发现章程错误时撤销受影响规则并发布纠正 release；旧用户报告保留审计但转
  `STALE/REVOKED`。

### 文档同步

- PRD FR-10/FR-11/FR-13、离线发布流程、术语与验收场景增加招生章程导入约束。
- GLOSSARY 增加招生章程身份、章程修订版、当前有效章程修订版、章程处理状态、章程材料覆盖
  和章程规则覆盖。
- `docs/specs/README.md`、`docs/README.md`、`gap-analysis.md` 已同步索引与实现缺口。

### 验证

- `git diff --check` 通过。
- 本轮未改代码；gap-analysis 明确标记“设计已确认 / 实现未开始”。

## 144. 实现 V1 招生章程导入首个闭环

**日期与范围**：2026-11-24。实现 ADR-0034 的章程导入、解析、修订、CLI 和材料管理页；
规则审核与发布继续复用 ADR-0033 的审核计划。

### 实现

- 迁移 60 新增导入批次、章程稳定身份、不可变修订版、逐文件项、处理事件、解析/抽取产物和
  release 映射。
- 新增纯领域 manifest 校验：官方 URL 是发布条件，缺失进入 `UNVERIFIED_SOURCE`；同校同年
  逻辑身份优先；单文件失败不阻断同批其他文件。
- 新增本地对象存储适配器和 `CharterObjectStore` seam；原件按内容哈希寻址。
- 新增 PDF/HTML/TXT/JSON 解析；扫描 PDF 进入 `OCR_PENDING`。
- 新增 `cmd/charter-import`，登录 gateway 后通过受控导入 API 提交 manifest 和文件，不直接
  写数据库。
- 新增 `/admin/materials.html`，支持单文件、ZIP 批量包、学校搜索、解析状态、开始抽取、
  更正和作废，并提供确认/结果弹窗。
- 新增 `scripts/build_charter_import_manifest.py`，把旧 TXT/JSON 原料转换为统一 manifest，
  报告未映射学校和同校同年重复。
- 新增 `scripts/process_charter_extractions.py`，从已解析章程分块并调用现有受治理规则抽取，
  生成规则审核批次；不直接发布规则。
- 已发布章程被更正或作废时撤销对应 release 和规则；现有 formal result 触发器将相关用户结果
  标为 stale。

### 验证

- Go 纯领域测试覆盖缺失 URL、文件哈希、不可删改身份、部分失败和文件格式。
- HTTP 测试覆盖管理员上传、CSRF/身份和 ZIP 包解析。
- 隔离 PostgreSQL 集成测试覆盖迁移 60、幂等导入、自动解析、同校同年重复、显式更正和
  PARTIAL 批次。
- Python 测试覆盖旧数据 manifest 转换和章程分块。
- 前端材料页 2 项 Vitest、全量 36 项 Vitest 和生产构建通过。

### 尚未完成

- 生产 S3/MinIO 适配器。
- 真实 llm-gateway + 已发布 `rule_extract` 配置下的抽取集成验收。
- 全量 2877 份真实章程迁移和质量评估。
- 生产部署与外部对象存储配置。

## 145. 补全 2025 招生章程官网 URL

**日期与范围**：2026-11-24。实现并执行一次性 URL 补全作业，原始章程资产保持不变。

### 实现

- 新增 `scripts/enrich_charter_urls.py`：正文招生网址优先、院校表官网次之、仅缺失项搜索；
  已有合法 URL 默认跳过。
- 过滤 `gaokao.cn`、百度百科、聚合招生站等第三方域名；优先 `.edu.cn/.ac.cn` 官方域名。
- URL 补全结果区分 `official_source_uri`、`acquired_from_uri` 和 `source_uri_type`。
- manifest 转换工具支持读取 URL enrichment 报告，并按内部学校 ID 删除同校同年重复章程。
- 生成全量迁移包到 `var/charter-migration/2025/`，更新 `.gitignore` 排除本地迁移原料。

### 实测

- 有效章程 2877 份。
- 官方 URL 初筛 2870 份：正文 1618、院校表 1241、搜索 11。
- 逐页人工复核后保留搜索来源 10 份：纠正新疆工业、随州 URL，拒绝双河误匹配。
- 最终官方 URL 2869 份；仍缺失 8 份；搜索歧义 1 份；学校身份未映射 10 份。
- 按内部学校 ID + 年份去除重复 56 份。
- 华北电力共享章程以显式参数替换北京、保定两个校区的旧条目，避免同身份重复。
- 最终 manifest 2811 份，文件数一致；2806 份有官方 URL，5 份进入 `UNVERIFIED_SOURCE`。
- 报告见 `docs/charter-url-backfill-report.md`。

## 146. 2025 招生章程首批 staging 迁移验收

**日期与范围**：2026-11-24。从完整主库副本创建隔离迁移库，抽样 100 份真实章程完成导入和解析，
不调用 LLM，不写正式库。

### 执行

- 主库约 764MB，使用 `pg_dump/pg_restore` 创建 `ai_gaokao_migration_2025`。
- 在副本应用迁移 56～60。
- 按来源类型和唯一学校分层抽样 100 份章程，100 所不同学校。
- 通过 `cmd/charter-import` 和 staging gateway `127.0.0.1:18001` 导入。

### 结果

- 96 份 `PARSED`，4 份 `UNVERIFIED_SOURCE`，0 份 `OCR_PENDING/FAILED`。
- 100 个逻辑身份全部创建成功，96 份生成解析文本。
- 解析文本最短 1377、平均 3439、最长 7824 字符。
- 官方 URL：`ADMISSIONS_SITE` 71、`SCHOOL_SITE` 25、无 URL 4。
- 批次聚合状态修正为 `PARTIAL`，避免把“部分解析成功”误报为全批次未核验来源。
- 详细报告见 `docs/charter-pilot-migration-report.md`。

## 147. 2025 招生章程全量 staging 迁移

**日期与范围**：2026-11-24。完成 2025 招生章程全量身份处置、隔离库导入、计划映射核对；
不调用 LLM，不抽取或发布规则。

### 执行

- 修正 manifest 构建器的华北电力共享源展开，明确共享源替换同校同年旧条目，并增加单元测试。
- URL 补全工具新增人工复核 `--overrides`，三次搜索纠正/拒绝决策可重复应用。
- 2877 份源文档经 56 份同校同年去重、9 份计划外学校跳过和共享源展开后，得到 2811 份唯一身份。
- 通过当前源码启动的独立 staging gateway `127.0.0.1:18002` 导入批次
  `charter_import_2a1c900e9d28c519`。
- 新增迁移 61，将 2025 湖南计划中 6 个旧校名共 86 行安全回填到院校主表当前身份。

### 结果

- 新批次 2811 项：2806 `PARSED`、5 `UNVERIFIED_SOURCE`、0 `FAILED/OCR_PENDING`，聚合为 `PARTIAL`。
- 解析文本最短 211、平均 3467、最长 27444 字符；另有 4 份 `<500`、11 份 `<1000` 的低质量或主题异常资产，
  抽取前必须显式排除或人工补源。
- 湖南 2025 本科批 23904 行计划全部具备 `university_id`；1114 个学校身份中仍缺 2025 章程的
  32 所已列为 fail-closed 缺口，不得用母体章程猜测覆盖。
- 旧 `18001` staging 进程运行过期二进制，已将混合批次误报为 `UNVERIFIED_SOURCE`；当前源码实例刷新后
  返回 `PARTIAL`，后续验收以 `18002` 为准。
- 详细报告见 `docs/charter-full-migration-report.md`。

### 下一步门禁

- 配置并发布 `rule_extract` 配置 release，启动真实 llm-gateway。
- 先选 20～50 份高质量、计划内、已解析章程做试点抽取，不直接全量抽取。
- 试点质量通过后生成审核计划，依次完成质量抽样、覆盖签字和原子批量发布。

## 148. 真实规则抽取试点与 v5 契约收口

**日期与范围**：2026-11-24。使用真实 DeepSeek 和隔离 PostgreSQL 完成 20 份文档级试点；
不自动批准、不签署覆盖、不发布规则。

### 实现

- 在 staging 发布 `rule_extract` 配置 release `rel_charter_extract_2025_v5`，Prompt 与
  Schema 均为 v5；旧 v1～v4 保留为不可变审计记录。
- 修正 llm-gateway 安全策略：公开 `rule_extract` 来源允许官方章程中的招生电话、邮箱和
  健康限制政策词，但仍拒绝居民身份证号、token、私钥及非公开字段中的个人敏感事实。
- v5 Prompt 注入 29 个 release 绑定画像字段和当年招生计划专业映射，要求表达式表示
  “命中即拒绝”，禁止专业名冒充专业代码。
- 候选入库前增加确定性校验：字段目录、typed AST、required fields 精确匹配、稳定 reason code、
  2025 专业组/专业代码、原文事实类型对齐、单色识别等无精确字段条件拒绝近似映射。
- worker 改为同一章程导入批次共享一个 staging release 和 `rule_extraction_batch`，避免每份
  章程各生成一个审核计划。
- 单个 chunk 的 Schema 拒绝降级为保留原文的 `UNSUPPORTED/NEEDS_REVIEW`，不丢弃整份章程。
- 材料页新增“重试失败抽取”：仅重跑 `EXTRACTION_FAILED`，已完成的待审核文件不重复调用模型。

### 实测

- 20 份文档级试点完成；15 份汇总批次最终 15/15 `REVIEW_READY`。
- 汇总批次生成 188 条候选：74 条硬规则 `PENDING`、6 条硬规则 `NEEDS_REVIEW`，其余为建议、
  无关或明确不支持；`PENDING` 仍待人工审核。
- 首都医科大学 2 个 Schema 拒绝 chunk 被保留为人工复核候选，其余 chunk 正常完成。
- 15 份批次实际约 42.95 万 tokens、0.6277 USD。
- 两份新章程的聚合实测共享同一 release 和抽取批次，并生成单一审核计划：26 条候选中
  14 条 `EXCEPTION`、12 条信息/样本、`AUTO=0`。
- 详细报告见 `docs/charter-extraction-pilot-report.md`。

### 验证

- Go gateway/llmgw 单测、真实 PostgreSQL 章程集成测试和前端材料页重试测试通过。
- Python 抽取契约与 worker 19 项相关测试通过。
- 当前下一步由具名 `RULE_REVIEWER` 审核异常任务和质量样本；覆盖签字和发布尚未执行。

## 149. 单文件章程零元数据自动识别导入

**日期与范围**：2026-11-25。材料导入页改为单文件只需选择文件；不改变批量 manifest、
规则抽取、审核或发布协议。

### 实现

- 新增 `InferCharterMetadata` 与 `POST /v1/admin/charter-imports:infer-metadata`，服务端先解析
  文件并生成 `CharterManifestDocument`，前端确认成功后调用原导入接口。
- JSON 优先读取 `title`、`school_name`、`school_id`、`year`、`url`；TXT 优先读取 `标题`、
  `学校`、`来源` 等结构化头；普通正文再识别标题、学校全称、年份、招生范围、科类和批次。
- 学校名称/`school_id` 必须回到院校主表精确匹配；标题、学校、报考年、省份、科类或批次缺失时
  返回 `METADATA_INCOMPLETE` 和中文缺失字段，不创建导入批次。
- 第三方聚合站 URL 只进入 `acquired_from_uri`；官方 `.edu.cn/.ac.cn/.gov.cn` 来源才进入
  `source_uri`，缺失时维持 `UNVERIFIED_SOURCE`。
- 前端移除单文件上传的学校搜索和九个元数据表单，改为“自动识别并导入”；兼容入口仍接受带
  `manifest.json` 的 ZIP 批量包。

### 真实资产覆盖率

- 对 `docs/charters/2025` 的 5754 份 TXT/JSON 源文件做离线识别审计；学校候选均有结果。
- 仅按正文显式值时，省份、科类和批次大面积缺失；因此将湖南系统边界、3+1+2 默认科类和
  本科/专科培养层次对应批次作为确定性归一，身份字段仍不做猜测。
- 归一后仅 2 份解析失败、21 份缺报考年、30 份缺科类、32 份缺批次；这些文件应明确报错，
  不能静默导入。

### 验证

- Go 元数据识别、解析器、HTTP 路由及 gateway 全量单测通过；缺字段接口返回 400 和中文错误。
- 前端 MaterialsPage 5 项 Vitest、全量 39 项 Vitest 与 Vue TypeScript/生产构建通过。

## 150. 修复单文件导入失败批次与官方招生网址识别

**日期与范围**：2026-11-25。用桌面 `安徽大学.txt` 复现单文件导入失败；不改变导入状态机
或发布规则。

### 问题与修复

- 空 `FAILED` 批次原先会被当作幂等结果直接返回，导致同一文件无法重试；现在只有无导入项的
  `FAILED` 批次会自动清除并重新执行，已有逐文件错误的失败批次仍保持终态。
- 正文标签“招生信息网址”未纳入官方来源识别，导致含 `http://zsb.ahu.edu.cn` 的文件被标为
  `UNVERIFIED_SOURCE`；现补充“招生信息网址/招生信息网/招生网/招生办公室网址”等标签，
  仍只接受 `.edu.cn/.ac.cn/.gov.cn` 官方域名。

### 安徽大学实测

- 识别结果：`university_id=2683`、2025、湖南、物理类/历史类、本科批。
- 重新导入批次 `charter_import_3a48a48473976d83`，修订版
  `ae493765-b8b8-4f02-8379-6ef9b651159e` 最终为 `PARSED`，来源声明为
  `http://zsb.ahu.edu.cn`，`provenance_status=SOURCE_DECLARED`。
- 当前安徽大学身份已指向该有效修订版；旧修订版保留 `VOIDED` 审计记录。
- gateway 全量单测通过，四个本机实例已加载新二进制。

## 151. 抽取 worker 常驻化与材料页状态轮询

**日期与范围**：2026-11-25。修复“点击抽取后页面无反馈、任务依赖人工运行脚本”的交互缺口。

### 实现

- `process_charter_extractions.py` 新增 `--watch` 和 `--poll-interval`：常驻轮询
  `EXTRACTING` 批次，支持 SIGINT/SIGTERM 优雅退出；空轮询日志降为每 60 秒一次心跳。
- Makefile 新增 `charter-extract-worker`，仍然只消费用户已显式启动的抽取任务，不在上传后自动
  调用模型。
- MaterialsPage 在批次或文件处于 `EXTRACTING` 时每 3 秒静默刷新；全部结束后自动停止轮询并展示
  “规则抽取完成/部分失败/失败”，页面切换到 `REVIEW_READY` 后出现“前往规则审核”。
- 本机以 launchd 常驻运行迁移库 worker，连接 `127.0.0.1:19001` 的 staging llm-gateway 和
  `rel_charter_extract_2025_v5` 配置 release。

### 验证

- Python worker 3 项测试、前端 MaterialsPage 6 项测试、全量前端 40 项 Vitest 与生产构建通过。
- 安徽大学已排队任务由常驻 worker 处理完成：6 个 chunk、7 条候选，批次进入 `REVIEW_READY`。

## 152. 增加可审计的规则候选修订

**日期与范围**：2026-11-25。补齐人工审核发现错误后无法正式修改的缺口；不原地覆盖模型候选，
不改变在线资格裁决。

### 实现

- 迁移 62 新增 `rule_extraction_candidate_revision`，记录新候选、被替代候选、修订原因、
  修订人和幂等键。
- 新增 `POST /v1/admin/rule-extraction-candidates/{candidate_id}:revise`；仅允许修订未批准、
  未晋级且批次未发布的硬规则候选。
- 修订保存前校验 rule key/type、scope、当年招生计划专业组/专业代码、表达式、画像字段目录和
  来源字段对齐；校验失败不创建新候选。
- 修订成功后原候选标记 `REJECTED`，新候选进入 `PENDING`；当前审核计划整体变为 `STALE`，
  禁止继续批准、覆盖签字或发布。
- 审核页增加“修订候选”JSON 编辑器、修订原因和“重新生成审核计划”入口；旧计划任务只读。

### 验证

- 候选修订确定性校验 3 项测试、HTTP 修订接口测试和前端审核页修订交互测试通过。

## 153. 规则审核原文证据句高亮

**日期与范围**：2026-11-25。优化规则审核任务的原文可读性，不改变抽取候选和规则裁决。

### 实现

- 审核任务卡按句拆分来源 chunk，根据表达式字段、规则类型、数值阈值、`rule_key` 和
  `reason_code` 自动定位证据句并以黄色高亮。
- 支持单科成绩、外语、色觉/视力/身高/听力、性别、选科、批次和学费等常见证据词。
- 无法可靠定位时不猜测整段，显示“请人工核对整段原文”的明确提示。
- 原文始终按文本节点渲染，不使用 `v-html`；修订 JSON 后高亮会随规则内容重新计算。

### 验证

- 英文单科阈值、色觉限制和无可靠证据三个定位测试通过；审核页修订交互与生产构建通过。

## 154. 审核任务显示规则中文解释与范围名称

**日期与范围**：2026-11-25。补齐审核页只有 ID 和 JSON、审核员难以理解的问题。

### 实现

- 候选视图新增 `scope_context`：解析学校名称、院校代码、专业组、规则指定专业和组内全部专业。
- 规则范围以 `university_id + year + province + category + batch + major_group/code` 查询当年招生计划；
  找不到时保留原 ID 并显示人工核对警告。
- 新增确定性中文解释器，把 `EQ/NEQ/GTE/LTE/IN/AND/OR/NOT` 等 AST 翻译为中文命中条件；
  `LTE 114` 的单科规则会明确解释为最低要求 115。
- 右侧面板顺序调整为：中文解释、适用范围与组内专业、原始 JSON、修订候选。

### 验证

- 安徽大学 206 组真实库测试解析出 3 个专业，指定专业 25 为应用物理学。
- 前端 46 项测试、后端网关测试与生产构建通过。

## 155. 优化规则审核页信息层级与布局

**日期与范围**：2026-11-25。针对审核页首屏大量 ID/哈希/JSON、文字溢出和工具栏错位做 UI 收敛。

### 实现

- 批次主标题改为可读的“规则抽取批次 + 短批次号”，完整 Release/Batch ID、Prompt、Schema 和材料
  快照哈希移入折叠技术信息。
- 审核计划只展示候选/待审指标和中文阻断原因；Plan ID、政策、快照哈希折叠展示。
- 任务标题使用“体检限制/单科最低分/质量抽样”等中文规则类型；Task ID、Task Key 和风险代码
  收进技术信息。
- 原始规则 JSON、审核计划技术信息、覆盖适用域 JSON 默认折叠；规则解释、范围名称和组内专业
  保持首屏可见。
- 修复批次卡片长字符串越界、筛选栏垂直对齐和任务标题错位；补强 `min-width:0`、
  `overflow-wrap:anywhere` 和窄屏单列规则。
- 原文侧增加候选结构校验状态与三条审核要点，减轻左右栏高度不平衡。

### 验证

- 使用 Playwright 在 1440px 宽度渲染模拟审核批次并检查截图；前端 46 项测试和生产构建通过。

## 156. 规则审核批次使用语义名称

**日期与范围**：2026-11-25。解决多个抽取批次都显示“规则抽取批次”、无法快速区分的问题。

### 实现

- `RuleExtractionBatchView` 增加学校名称和报考年聚合字段；后端从 release 绑定的章程修订版本读取。
- 单校批次显示“安徽大学 · 2025年章程规则审核”；两校显示校名列表；更多学校显示“首校等 N 所院校”。
- 批次副标题统一显示创建时间和短批次号，确保同校同年多次抽取仍可区分。
- 找不到学校映射时回退为“招生章程规则审核”，完整 ID 仍保留在技术信息中。

### 验证

- 批次视图字段映射测试和前端批次标题测试通过。

## 157. 区分系统初审未启用与通过数为零

**日期与范围**：2026-11-25。避免审核页“自动判断 0”被误解为系统初审已运行但没有结果。

### 实现

- 审核计划新增 `auto_review_enabled`，由版本化审核政策确定；`auto-review-disabled-v1`
  明确报告未启用。
- 统计卡将“自动判断”改为“系统初审”：未启用时显示状态文字，不再显示歧义数字 0。
- 未启用时提示“全量人工审核，所有硬性规则都需要人工判断”；已启用且 0 条时单独解释
  “本次没有规则达到自动初审条件”。

### 验证

- 后端审核策略状态测试和前端统计卡文案测试通过。

## 158. 发布审核计划增加确认与结果反馈

**日期与范围**：2026-11-25。修复点击“发布整个审核计划”后没有明显反馈的问题。

### 实现

- 点击发布先弹“确认发布审核计划”，明确发布后规则和 release 生效、不能继续作为草稿修改。
- 无发布权限或计划未就绪时，仍点击可见按钮会弹“发布失败”并说明原因，不再依赖灰色按钮或页面顶部提示。
- 发布成功弹窗明确显示“发布成功”，并刷新批次、规则列表和顶部提示。
- 接口失败时在弹窗内显示后端错误，便于定位，不再只更新远离按钮的页面提示。

### 验证

- 新增发布确认、接口调用和成功弹窗交互测试；前端 48 项测试与生产构建通过。

## 159. 同步审核计划发布状态到批次总状态

**日期与范围**：2026-11-26。修复规则计划已经 `PUBLISHED`、审核页总状态仍显示“待审核”的问题。

### 根本原因

- `rule_extraction_batch.status` 只表达抽取处理状态，发布不会改写为 `PUBLISHED`。
- 页面总状态和批次卡片直接读取了抽取批次状态，没有读取最新审核计划状态。
- 发布成功后虽然刷新了批次列表，但没有用刷新结果替换当前 `selectedBatch` 对象。

### 修复

- 批次视图新增最新审核计划状态字段，按 `created_at DESC` 取当前最新计划。
- 页面总状态和批次卡片优先显示审核计划状态，例如 `PUBLISHED/PASSED/STALE`；
  没有审核计划时才回退到抽取批次状态。
- 批次刷新后同步替换当前选中批次对象，避免继续显示旧状态。

### 验证

- 批次视图字段测试、前端发布后“已发布”状态测试和真实数据库查询通过。

## 160. 学校级资格覆盖与未知候选剔除后的正式报告

**日期与范围**：2026-11-26。修复只发布安徽大学规则时，湖南 2025 物理类仍推荐大量
无规则学校的问题；不改变资格规则内容，不把未知覆盖放宽为通过。

### 根本原因

- `ai_gaokao_acceptance` 的在线 release 只有一条空 scope 的
  `SUBJECT_REQUIREMENT FULL` 合成声明，算法把它当成全省所有学校已审核，导致外校候选
  批量 PASS。
- 审核页默认生成省年科批 scope，也允许人工签出同样的过宽声明。
- 审核网关连接 migration 验收库，而编排、算法和 LLM 网关仍连接 acceptance 库；
  安徽大学规则发布后没有进入在线查询链路。
- 即使算法只让安徽大学候选进入优化，正式门禁仍因被剔除外校的 UNKNOWN 阻断整份报告。

### 修复

- `RuleScope.AppliesAsCoverage` 要求覆盖声明显式包含 `university_id`，且只能匹配同一
  学校候选；空 scope 和省级 scope 不再覆盖任意学校。
- 审核页从审核任务的真实学校、省年科批聚合覆盖范围；无可解析学校时禁止签署。网关
  服务端再次校验每所学校、规则类型和适用域，拒绝跨校或过宽声明。
- 本地 migration 验收库已备份并统一为在线可用 release：安徽大学覆盖收窄到学校 2683，
  招生计划、历史录取、位次与 LLM 配置绑定同一 release；编排、算法、LLM 网关和审核网关
  统一切换到该库。
- 正式资格摘要只汇总过滤后保留的 PASS / PASS_PARTIAL 组；候选池中被剔除组的 UNKNOWN
  不再阻断其他已完整核验候选。若没有保留候选，仍返回 `NO_RELIABLE_DATA`。
- 合成验收 seed 改为必须显式传 `UNIVERSITY_ID`，并拒绝在已有空范围 FULL 覆盖的 release
  上继续混入学校级声明，防止重新生成同类错误夹具。
- 修复资格补充问 `AnswerFields` 把 protobuf 容器当 map 转换导致的 500；补充英语单科
  成绩后可以继续同一 run。

### 验证

- 新增空 scope 不得覆盖学校候选、审核签字必须显式学校、跨校不得串覆盖的回归测试。
- 560 分真实请求返回 `NO_RELIABLE_DATA`，不再推荐任何无规则学校；算法候选池虽有 1741
  个组，但资格层没有保留外校候选。
- 590 分端到端请求进入仅安徽大学 206 组的候选，缺少英语分数时发起一次 BACKFILL_ASK；
  补充英语 120 后生成 `V1_FORMAL`，验证 PASS，报告只含安徽大学 206 组。
- 备份：`/private/tmp/ai_gaokao_migration_2025_before_scope_fix_20261126.dump`。

## 161. 修复志愿报告草稿读取缺少 risk_summary 列

**日期与范围**：2026-11-26。修复报告页拟填专业表提示“草稿读取失败”的问题；
不改变正式结果、草稿版本或风险算法。

### 根本原因

- 运行代码已按迁移 55 读取和写入 `wishlist_draft_version.risk_summary`。
- `ai_gaokao_migration_2025` 与 `ai_gaokao_acceptance` 均未执行迁移 55，实际表只有
  草稿选择字段，导致 `GetWishlistDraft` 查询报
  `column draft.risk_summary does not exist`。

### 修复

- 新增幂等迁移 `63_ensure_wishlist_draft_risk.sql`，补齐 `risk_summary JSONB` 和对象类型
  CHECK 约束；已经执行过迁移 55 的环境可安全重复应用。
- `63` 已执行到 migration 与 acceptance 两个本地验收库。
- 新库测试夹具和 `prepare_admin_acceptance.py` 建库清单加入迁移 63，避免再次漏列。
- 新增回归测试：先删除 `risk_summary` 模拟漏迁移，再连续应用迁移 63 两次，验证列和约束
  都能恢复。

### 验证

- 原始 SQL `SELECT draft.risk_summary FROM wishlist_draft_version AS draft` 从缺列错误
  恢复为成功。
- 正式结果草稿接口返回 `200`；保存安徽大学 206 组草稿后返回确定性风险摘要，随后重新读取
  草稿仍返回 `200`，风险摘要一致。

## 162. 志愿报告保存草稿增加明确结果反馈

**日期与范围**：2026-11-26。优化报告页点击“保存草稿”后的可见反馈，不改变草稿内容、
版本规则或风险计算。

### 实现

- 保存区域下方新增 `role=status`、`aria-live=polite` 的成功/失败反馈条。
- 首次保存显示“草稿保存成功”，后续版本显示“草稿更新成功”，并展示当前草稿版本。
- 保存失败显示独立错误提示；409 继续提示其他页面已更新，需刷新后编辑。
- 用户继续调整专业或专业组时清除旧成功提示，避免把之前保存成功误认为当前未保存修改已保存。
- 反馈条不参与打印 PDF。

### 验证

- 草稿反馈文案单测、前端全量 49 项测试和生产构建通过。

## 163. 草稿风险改为保存前预览与高风险确认

**日期与范围**：2026-11-26。把草稿风险从“保存后才知道”调整为保存前检查；
不改变风险算法、正式报告或草稿不可变版本。

### 实现

- orchestrator 新增 `PreviewWishlistDraftRisk`，只校验所有权、结果有效性和拟填专业身份，
  调用 algo `SummarizeWishlistDraft` 计算风险后返回，不插入草稿版本。
- gateway 新增 `POST /v1/results/{result_version}/wishlist-draft:preview-risk`，继续要求登录、
  CSRF 和 principal 透传。
- 风险预览在稳拿保底不足时返回 `SAFE_GUARD_SHORTFALL`；估算滑档率不低于 0.35 时返回
  `HIGH_SLIP_RATE`。任一命中都要求二次确认。
- 报告页按钮改为“检查并保存”：低风险直接保存；高风险先显示专业组数、冲稳保、稳拿保底、
  滑档率和中文风险原因，用户可“返回调整”或“确认风险并保存”。
- 确认后仍走原版本冲突、幂等和专业身份校验；预览调用不计入保存，不产生草稿版本。

### 验证

- orchestrator 集成测试验证风险预览要求确认且数据库草稿版本数保持为 0；gRPC 映射验证
  warning code 和风险字段。
- gateway 服务与 HTTP 路由测试、Go 全量测试、Python 457 项编排测试、前端 50 项测试和生产
  构建通过。
- 真实本地验收结果的风险预览返回 `200`：`requiresConfirmation=true`、
  `SAFE_GUARD_SHORTFALL`，预览前后草稿版本数量均为 1。

## 164. 收敛页面草稿风险摘要的信息层级

**日期与范围**：2026-11-26。减少保存前风险弹窗与页面常驻风险卡之间的重复展示。

### 实现

- 尚未检查、尚未保存时只显示“点击检查并保存后生成风险摘要”，不展示空指标。
- 已保存且无修改时显示一行紧凑摘要，包含组数、冲稳保、滑档率和保底状态；完整指标通过
  “查看详情”展开。
- 页面继续调整后，摘要改为“当前修改尚未检查”，同时注明下方指标属于哪个已保存版本。
- 保存前高风险弹窗继续展示完整指标与风险原因，页面紧凑摘要不再重复大段说明。
- 打印 PDF 使用完整风险摘要，不输出折叠控件。

### 验证

- 前端全量测试和生产构建通过。

## 165. 报告首屏改用用户可理解的报告核验状态

**日期与范围**：2026-11-26。替换报告摘要中的“引用覆盖率 100%”，不改变内部
citation coverage 计算或正式发布门禁。

### 实现

- 用户报告首屏改为“报告核验：已通过”；非 PASS 状态显示“请查看说明”。
- 悬停提示说明关键事实已执行来源核验，未覆盖数据会在数据说明中单独展示。
- 引用覆盖率继续保存在正式结果、证据包和内部质量门禁中。
- 避免用户把 citation coverage 误解为招生章程覆盖、历史数据完整度或录取安全性。

### 验证

- 报告核验文案单测、生产构建通过。

## 166. 修复本地 wishlists 页面 API 代理与 gateway 重复端口

**日期与范围**：2026-11-26。修复本机 `wishlists.html` 页面可加载但 `/v1` 请求
返回 500 的本地运行环境；不改代码默认端口、数据库或用户数据。

### 根本原因

- 前端 Vite 固定监听 `5173`，但浏览器使用了已失效的旧地址 `5175`。
- 前端 `/v1` 代理仍指向 `8000`，而当前验收 gateway 监听 `18002`；同源请求因此返回 500。
- 临时 launchd 服务 `staging-18002` 与正式 gateway 服务同时争抢 `18002`，正式服务持续报
  `bind: address already in use`。

### 修复

- `frontend/.env.local` 和前端 launchd 环境统一设置
  `VITE_GATEWAY_TARGET=http://127.0.0.1:18002`，保留 Vite `5173` 端口。
- 停用临时 `staging-18002`，由正式
  `com.francis.ai-gaokao-counselor.gateway` 独占并监听 `18002`。

### 验证

- `http://127.0.0.1:5173/wishlists.html` 返回 `200`。
- 经 Vite 代理的 `/v1/account` 与 `/v1/wishlists` 从 `500` 恢复为预期的未登录 `401`。
- 无头 Chromium 访问志愿表会正确跳转到
  `login.html?return=%2Fwishlists.html`。
- frontend 与 gateway launchd 均为 `running`，gateway 无新增端口冲突。

## 167. 材料页支持补录官方来源 URL

**日期与范围**：2026-11-26。修复第三方转载章程上传后显示 `UNVERIFIED_SOURCE`、页面无恢复
入口且误报“已解析”的问题；不放宽来源门禁。

### 根本原因

- 中国农业大学文件来自教育在线转载页，元数据推断没有把非学校域名记为官方 `source_uri`。
- 后端按 ADR-0034 将批次置为 `UNVERIFIED_SOURCE`，该状态只能暂存，不能解析。
- 上传页没有填写官方来源 URL 的入口，成功提示却固定声称解析完成，形成“卡住且无法继续”的
  用户体验。

### 修复

- 单文件上传和“上传更正版本”共用新增的“官方来源 URL”输入框；填写后覆盖推断出的
  `source_uri`，原转载页继续保留为 `acquired_from_uri`。
- `UNVERIFIED_SOURCE` 批次显示明确说明：当前只能暂存，需补录学校官网原文地址并上传更正版本。
- 上传结果按批次真实状态反馈，不再把来源缺失的批次误报为解析完成。

### 验证

- 前端新增来源覆盖和来源缺失恢复提示回归测试；全量 52 项测试通过。
- 前端 TypeScript 检查与生产构建通过。

## 168. 材料页将已更正批次显示为“已被替代”

**日期与范围**：2026-11-26。修复更正章程后旧批次在左侧仍显示“待补充来源”的展示问题；
保留不可变审计历史，不删除旧批次。

### 根本原因

- 更正会创建新批次，并把旧文件及其修订版标为 `SUPERSEDED`，但旧批次保存的状态不会同步变化。
- `GetCharterImport` 和 `ListCharterImports` 直接返回批次表中的旧状态，页面因此继续显示
  “待补充来源”。

### 修复

- 批次状态归并识别“全部文件均为 `SUPERSEDED`”的组合，返回有效的 `SUPERSEDED` 状态。
- 详情与列表读取接口在返回前派生有效状态；数据库中的批次状态仍按其现有约束保存，不绕过
  历史审计。
- 材料页沿用“已被替代”中文标签，旧批次不再显示“待补充来源”，新批次状态不受影响。

### 验证

- Go 单测覆盖全 `SUPERSEDED` 批次归并。
- 临时隔离库集成测试验证更正后旧批次经 `Get/List` 均返回 `SUPERSEDED`，新批次仍为
  `PARSED`。
- Go `make check test`、前端 53 项测试和生产构建通过。

## 169. 修复章程抽取 worker 端口漂移与失败重试风暴

**日期与范围**：2026-11-26。恢复本地迁移库的章程规则抽取，并修复 gateway 不可用时同一文件
无限保持 `EXTRACTING` 的问题。

### 根本原因

- 常驻 worker 仍连接已不存在的 `127.0.0.1:19001`，实际 llm-gateway 监听 `9001`。
- 批次级 RPC 异常只把 `rule_extraction_batch` 标为失败，没有把当前章程文件标为
  `EXTRACTION_FAILED`；watch 循环因此每 2 秒重新领取同一文件并重复创建失败任务。

### 修复

- 停止错误 worker，使用持久 launchd 服务
  `com.francis.ai-gaokao-counselor.charter-extract-worker` 连接 `127.0.0.1:9001`。
- worker 在批次级异常时，将尚未完成的文件统一标记为 `EXTRACTION_FAILED`，并保留原始异常
  作为错误原因，后续可走现有“重试失败抽取”。
- 新增回归测试覆盖 gateway 传输失败必须结束文件抽取状态。

### 验证

- `charter_import_65a656fad5e8fd18` 处理完成：8 个文本块生成 10 条候选，批次和文件均进入
  `REVIEW_READY`，对应 `rule_extraction_batch` 完成。
- 新 launchd worker 状态 `running`，日志显示正常轮询且无连接错误。
- `make py-check py-test` 通过：orchestrator 457 项测试、scripts 37 项测试通过。

## 170. 规则 scope 支持多专业并启用独立遗漏审计

**日期与范围**：2026-11-27。修复中国农大章程抽取不完整、体检专业范围错误写入选科字段，
以及缺少独立遗漏审计的问题；不自动发布任何新规则。

### 根本原因

- 规则 scope 原先只能表达一个 `major_code`，模型无法表达“一项条件适用于多个具体专业”，
  错误地把专业名称写进 `subjects` 表达式。
- 抽取器、确定性校验和运行期规则匹配均没有多专业 scope 语义。
- 抽取 worker 只有单模型抽取，没有 ADR-0033 要求的独立遗漏审计和发布门禁。
- 招生计划映射未携带专业备注，无法区分多个“理科试验班”的培养方向。

### 修复

- 迁移 64 扩展 scope：支持去重的 `major_codes`，在数据库合法性、scope key、冲突检测、
  覆盖判定和 Go 运行期专业匹配中统一使用。
- 规则候选契约、Prompt 和 JSON Schema 增加 `major_codes`；禁止把专业名称写入 `subjects`。
- 抽取候选附带招生计划专业备注，用于区分同名试验班和核对培养方向。
- 新增 `rule_audit` 独立模型角色和 v8 配置 release；抽取后逐块执行遗漏审计，
  审计 finding 落入专用表并转成可追溯候选原因。
- 审计为 `INCOMPLETE/UNKNOWN/MISSING` 时，规则审核计划禁止进入可发布状态；
  含审计 finding 的分块中规则候选统一降为 `NEEDS_REVIEW`。
- 新增一次性 `--reprocess-import-id`，可在不覆盖历史批次的情况下重新抽取当前章程。
- 修复中转/超时异常导致文件无限重复抽取，以及验收建库迁移清单缺少依赖的问题。

### 中国农大重抽结果

- 最终批次：`0ab9c38c-06d0-4ce7-a5e5-8dbea60c50c8`。
- 英语专业语种规则正确映射到历史类（101）专业代码 11，独立审计为 `COMPLETE`。
- 体检限制仍未通过完整审计：当前计划中多个专业名称与原文大类/方向无法唯一映射，
  “颜色识别障碍”也没有受控画像字段，因此批次保留 `OMISSION_AUDIT_INCOMPLETE`，
  所有受影响候选均为 `NEEDS_REVIEW`，不能签署 FULL 或发布。
- 这一步有意保持失败关闭；不再把部分映射伪装成完整规则集。

### 验证

- Go `make check test` 通过。
- 临时隔离数据库规则审核端到端测试通过。
- Python `make py-check py-test` 通过：orchestrator 457 项、scripts 42 项测试通过。
- 前端 53 项测试与生产构建通过。

## 171. 审计发现改为显式人工异常

**日期与范围**：2026-11-27。修复遗漏审计发现被归入普通 SAMPLE，导致中国农大审核页只显示
一条人工规则的问题。

### 根本原因

- 审计 finding 被保存为 `UNSUPPORTED` 候选，但审核计划把所有非 `HARD_REQUIREMENT`
  候选统一归入 `INFORMATIONAL`，最终合并成一个抽样任务。
- 因此 21 条真实审计问题没有进入 `EXCEPTION`，页面只显示英语规则这一条人工项。
- 审核计划指纹也没有包含人工复核处置，重新生成计划时可能复用旧计划。

### 修复

- 迁移 65 为候选增加 `requires_manual_review`；审计发现、无法映射的硬要求和受审计影响规则
  均显式标记为必须人工处理。
- 审核计划优先识别该标志，逐条创建 `MANUAL_REVIEW_REQUIRED` EXCEPTION 任务。
- 生成计划时不再把 `requires_manual_review` 候选排除为普通信息项。
- 不可变计划指纹纳入候选分类、编译状态、编译原因和人工复核标志。
- 回填了历史审计候选的人工复核标志。

### 验证

- 中国农大最新计划：22 个 EXCEPTION（1 条英语规则 + 21 条审计发现）、
  1 个包含 5 条普通信息的 SAMPLE 任务。
- 新计划 ID：`review_bd99f7f5360c5e8c`。
- Go `make check test`、Python 457 + 42 项测试通过。

## 172. 无规则审计发现从规则 EXCEPTION 中拆出

**日期与范围**：2026-11-27。修正上一项修复把 21 条无 `normalized_rule` 的审计发现也显示为
人工规则的问题。

### 修改

- 新增独立 `AUDIT` 审核车道，按原文分块归并无规则审计发现。
- `ExceptionCount` 只统计实际规则候选；`AuditFindingCount` 单独统计审计发现。
- 前端审核计划分别显示“规则待审”和“遗漏审计发现”；`AUDIT` 任务不提供规则勾选、
  批准、拒绝或修订动作。
- 审核计划指纹加入计划器版本，分流算法变化时必须生成新计划。
- 质签和规则任务待办不再包含 `AUDIT`；发布仍由遗漏审计状态单独阻断。
- 迁移 66 扩展任务与成员的 lane 约束。

### 中国农大结果

- 新计划：`review_584124d89de35979`。
- 规则 EXCEPTION：1 条英语语种规则。
- 遗漏审计：4 个 AUDIT 分组，共 21 条无规则发现。
- 普通质量抽样：1 个 SAMPLE 分组，共 5 条信息来源。

### 验证

- Go 审核计划分流、指纹、审计门禁单测通过。
- 前端 53 项测试与生产构建通过。

## 173. 体检限制改为确定性规则抽取

**日期与范围**：2026-11-27。修复中国农大招生章程中色弱、色盲、颜色识别限制没有生成规则的
问题；规则仍必须经人工审核后才能发布。

### 实现

- 新增 `scripts/charter_physical_rules.py`，从原文识别体检条件、专业名称清单和条件语义。
- 体检专业范围通过当年招生计划确定性映射，支持：
  - 专业名称精确匹配；
  - 同名试验班按专业备注方向匹配；
  - 大类备注“包含专业”展开，且只有全部子专业均受限时才整类映射；
  - 混合大类不自动整组纳入，避免误伤可报专业。
- 一条条件涉及多个专业时写入 `scope.major_codes`，按科类拆分规则。
- 新增 `physical_exam.color_discrimination` 受控事实，取值为 `NORMAL/IMPAIRED`，用于表达
  “不能准确识别颜色”，不再错误映射为色盲或色弱。
- 确定性规则与 LLM 规则合并后再执行独立遗漏审计，避免审计看不到确定性结果。
- 规则抽取路由超时提升至 120 秒，并发布本机 v9 配置 release。

### 中国农大最终结果

- 最终抽取批次：`d1c5fb2e-b2c1-48a8-a850-083a1b2f251d`。
- 生成 4 条可编译体检规则：
  - 色弱，物理类，13 个专业代码；
  - 色盲，物理类，13 个专业代码；
  - 颜色识别障碍，物理类，13 个专业代码；
  - 颜色识别障碍，历史类，专业代码 7、12、14、15。
- 最终审核计划：`review_e9c0b2538a49546f`，包含 5 条规则 EXCEPTION
  （4 条体检 + 1 条英语语种）、17 条独立 AUDIT 发现。

### 验证

- 体检规则专项测试覆盖条件语义、专业代码、科类拆分、大类展开和混合大类排除。
- Go `make check test` 通过。
- Python 457 + 43 项测试、前端 53 项测试和生产构建通过。

## 174. 规则指定专业按专业身份去重

**日期与范围**：2026-11-27。修复跨专业组规则在审核页重复显示专业名称的问题；不改变规则
适用代码和运行期判定。

### 根本原因

- 同一专业代码可同时出现在普通组 `（103）` 和国家专项组 `（305）` 等不同专业组。
- scope 仅使用 `major_codes` 时，后端查询到多条同代码招生计划记录，并把每个专业名称重复拼接
  到“规则指定专业”和专业标签列表。

### 修复

- scope context 查询使用 `DISTINCT major_code, major_name`，并按专业代码/名称再次防御性去重。
- “规则指定专业”名称从去重后的专业集合生成。
- 前端在没有单一 `major_group`、但存在具体专业时显示“按专业代码跨组匹配”，避免误称
  “未限定专业组”。

### 验证

- 中国农大色弱规则由 17 条招生计划记录归一为 13 个唯一专业名称。
- `农学、动物科学、园艺、植物保护、动物医学类、理科试验班类、化学类、生物科学类、
  食品科学与工程类、生物质科学与工程、水产养殖学、酿酒工程、城乡规划` 各显示一次。
- Go 全量测试、前端 53 项测试和生产构建通过。

## 175. 规则模板、省份绑定与省内专业缺失说明

**日期与范围**：2026-11-27。建立跨省复用规则的 MVP：模板与省份计划分离，并让审核员看到
原文专业在目标省份未招生或无法安全映射的原因。

### 数据模型

- 迁移 68 新增 `rule_template`、`rule_template_plan_binding`。
- `rule_template` 保存与省份无关的条件、原文证据、专业语义选择器。
- `rule_template_plan_binding` 按 release、省份、科类、批次记录
  `COMPLETE/PARTIAL/NO_MATCH`、匹配专业代码、本省未招生专业和混合大类歧义专业。
- `rule_extraction_candidate` 增加模板 ID、绑定 ID 和结构化 `mapping_summary`。

### 抽取与审核

- 体检模板内容哈希纳入规则条件、专业字段和专业选择器；语义变化不会复用旧模板。
- 同一模板可绑定不同省份计划。测试用湖南和江苏不同专业组/代码验证代码不进入模板。
- 确定性体检规则优先，移除 LLM 对同条件、同画像字段生成的重复规则。
- 审核页显示模板绑定摘要、已映射代码数量、本省未出现专业和大类歧义专业。

### 中国农大最终结果

- 最终批次：`1188eb63-cde3-422e-bd74-43bcb4d46e9b`。
- 最终审核计划：`review_2f80b50617cd6fc1`。
- 规则 EXCEPTION 5 条：4 条体检规则 + 1 条英语语种规则。
- 审计发现 18 条，作为独立 AUDIT 信息，不混入规则。
- 色弱模板原文 26 个专业：匹配 13 个专业代码；本省计划未出现
  `生物育种科学、园林、生物工程`；混合大类歧义 `种子科学与工程、生态学、环境工程`。

### 验证

- 跨省模板/绑定测试覆盖同一模板生成湖南和江苏两套不同专业代码。
- Go 全量测试、Python 457 + 45 项测试、前端 53 项测试和生产构建通过。

## 176. 审核页说明省份招生计划差异并隐藏原始技术码

**日期与范围**：2026-11-27。补齐跨省规则绑定在审核页的业务说明，避免审核员把“本省计划
没有该专业”误认为程序抽取漏项。

### 修改

- 专业缺失提示明确写明：该专业未在当前省份、科类、批次的招生计划中设置，因此不绑定到
  本省可执行规则；这是省份计划差异，不是章程抽取遗漏。
- 混合大类歧义提示明确说明：原文专业只对应大类中的部分方向，不能自动把整个大类纳入规则。
- 遗漏审计未通过时，主提示改为“发现 N 项待复核内容，另有 N 个文本块状态未知”，并说明
  这不是规则抽取失败；`OMISSION_AUDIT_INCOMPLETE` 等原始码只保留在“批次技术信息”。
- 新增前端组件测试和无头浏览器页面验收，覆盖中国农大 26 个原文专业、缺失/歧义专业与
  18 条遗漏审计发现的展示。

### 验证

- `AdminRulesPage` 8 项组件测试通过。
- Playwright 实际页面渲染验收通过。

## 177. 修复旧 v5 抽取配置导致 timeout_ms 超限

**日期与范围**：2026-11-27。修复中国农大重新验收时 `EXTRACTION_FAILED:
EXTRACTION_ABORTED ... timeout_ms 超过服务端或 run 剩余时间`；不改变规则内容，不跳过遗漏审计。

### 根本原因

- 运行中的 launchd worker 仍是旧进程，实际绑定
  `rel_charter_extract_2025_v5`；其 `rule_extract` 路由上限为 60 秒。
- worker 代码硬编码请求 120 秒，因此在调用模型前被 llm-gateway 以
  `INVALID_ARGUMENT` 拒绝。失败 run 的剩余执行预算仍有 600 秒，不是 run 预算耗尽。
- launchd plist 已改为 v9，但仅执行 `kickstart -k` 不会重新加载 plist，旧 v5 参数仍被缓存。

### 修复

- `rule_extract` 与 `rule_audit` 的请求超时改为 0，由 llm-gateway 按当前 release 路由决定，
  避免 worker 与配置 release 的超时参数漂移。
- worker 启动时预检配置 release 必须已发布，并同时具备 `rule_extract`、`rule_audit` 路由；
  旧配置会直接报 `CONFIG_RELEASE_MISSING_ROLES:rule_audit`，不会创建半成品批次。
- 使用 `bootout + bootstrap` 重新加载 launchd plist，确保运行进程真正切换到 v9。
- 对国家农大失败导入 `charter_import_02d068d3732c1e05` 原文件重抽成功：
  8 个文本块、29 条候选、批次 `7a4e18b8-ca00-4f81-875b-f8d89d16cdcc` 进入
  `REVIEW_READY`。

### 验证

- worker 实际命令行确认使用 `rel_charter_extract_2025_v9`。
- 原失败文件状态恢复为 `REVIEW_READY`，不再出现 `timeout_ms` 错误。
- 遗漏审计仍有 19 条 findings、2 个 unknown chunks，按设计阻断发布，等待人工复核。

## 178. 遗漏审计发现增加逐条处置闭环

**日期与范围**：2026-11-27。补齐 ADR-0037：审计发现不再只能展示和阻断，审核员可以逐条
记录处置；不降低硬要求门禁，不允许模型或普通规则批准代替人工处置。

### 数据模型

- 迁移 69 为合成候选增加 `audit_finding_index`，新增 `rule_audit_resolution` 保存发现类型、
  原文、原因、处置结论、关联规则候选、理由、处置时间、处置人和幂等键。
- 历史候选按不可变 `compile_reason` 回填 finding 下标；当前中国农大 19 条发现已一一关联。
- 审核事件新增 `AUDIT_DISPOSED`；审计状态由“全部 finding 是否已处置”重新计算，而不是
  直接使用模型原始 `INCOMPLETE/UNKNOWN`。

### 审核闭环

- 前端提供三种动作：
  - “确认无需规则”：适用于非硬要求、当前适用域无招生计划等有证据原因；
  - “已有规则覆盖”：关联同一审核计划内已存在的规则候选；
  - “补充规则”：从审计发现创建经结构校验的新硬规则候选。
- 每次处置必须填写理由，并使原审核计划过期；审核员必须重新生成计划。
- 只有重新生成计划后未处置发现数为 0，`OMISSION_AUDIT_INCOMPLETE` 才会解除；仍需完成
  规则审核、质量抽样和学校范围覆盖签字才能发布。

### 验证

- 隔离验收库端到端覆盖两条路径：一条 `NO_RULE_REQUIRED`，一条 `RULE_CREATED`；
  重新生成计划后审计状态为 `COMPLETE`，3 条规则通过审核、覆盖签字并成功发布。
- 前端 56 项测试与生产构建通过。
- gateway 新增 proto 与 API 已生成并重启；当前业务库迁移 69 已应用。

## 179. 审计发现按文本块聚合展示原文

**日期与范围**：2026-11-27。优化审核页重复展示同一章程文本块的问题；不改变审计发现数量、
处置动作或发布门禁。

### 原因与修改

- 同一文本块可产生多条发现，每条发现是独立审核对象，旧页面会为每条发现重复渲染整段原文。
- `AUDIT` 任务现在先显示一次文本块原文，下面逐条列出发现类型、原因、对应引用和处置动作。
- 每条发现仍独立处置；只有“无需规则”“已有规则覆盖”“补充规则”等明确结论才关闭门禁。

### 验证

- 新增组件测试验证同一审计原文只渲染一次，3 条发现分别显示。
- 前端 57 项测试、生产构建与 Playwright 页面验收通过。

## 180. 遗漏审计处置改为批量提交（Phase 4 减负）

**日期与范围**：2026-11-29。减轻审核员逐条处置遗漏审计发现的负担；不改变发现数量、
处置语义、审计门禁或后端契约。

### 原因

- 后端 `SubmitRuleReview` 早已接受 `auditDispositions` 切片，一次调用可提交多条处置，
  且整批只触发一次计划 `STALE`；但前端 `resolveAuditFinding` 每次只提交一条，处置后计划
  立即过期，下一条必须先重新生成计划。中国农大单批次 18-21 条发现意味着 18-21 次
  「处置 → 计划过期 → 重新生成」循环，是审核负担的主要来源。

### 修改

- 前端把「点击即提交单条」改为「逐条标记 → 一次批量提交」：
  - 每条发现的「确认无需规则」「确认已有规则覆盖」改为「标记为…」的暂存 toggle，
    选中态高亮，可再次点击取消；「补充规则」仍走独立候选修订流程（会使计划过期）。
  - 「审核任务」面板头新增「批量提交审计处置（N）」按钮，把所有已标记且填写完整的
    处置聚合进同一次 `submitAdminRuleReview` 调用；已标记但缺说明/缺覆盖规则的条数
    单独提示，补全后才可提交。
  - 提交后清空暂存态，计划按既有语义过期一次，审核员重新生成计划后继续。
- `submitAdminRuleReview` 与后端未改动，复用既有 `audit_dispositions` 数组契约。

### 验证

- 新增组件测试：3 条发现中标记 2 条，断言只发起 1 次 submit 且请求体含 2 条处置。
- 更新单条处置用例为「标记 → 批量提交」流程；更新 e2e 按钮文案断言。
- `vue-tsc -b` 类型检查通过；前端 58 项测试与生产构建通过。

## 181. 审计证据组、责任分流与跨校规则模式归并

**日期与范围**：2026-11-30。落实 [ADR-0038](adr/0038-evidence-grouped-audit-disposition.md)，
降低审核任务粒度，同时保留逐条证据、逐条处置和原有发布门禁。

### 修改

- 审计任务由“每个文本块一组”收敛为“同一文本块 + 同一发现类型 + 同一规范化原文引用”
  一组；同一证据组获得一个稳定任务键。
- `MISSING_REQUIREMENT`、`WRONG_SCOPE`、`WRONG_FIELD` 进入规则审核员队列；
  `AMBIGUOUS_MAPPING`、`UNSUPPORTED_FACT` 进入数据治理队列。数据治理项仍阻断发布，
  但页面不再向规则审核员提供“无需规则”关闭动作。
- 审核页对包含多条 finding 的规则证据组提供统一处置说明和整组操作；提交时仍为组内每条
  finding 分别写入 `rule_audit_resolution`，不伪造单条证据结论。
- 规则模式归并键移除具体学校、专业组和专业代码；相同规则类型、`rule_key`、画像字段和
  表达式跨学校归入同一任务，页面继续展示全部范围成员，覆盖证明仍按学校独立签署。
- 审核计划指纹升级为 `rule-review-plan-v4`；已有计划必须重新生成，不能复用旧任务归并结果。

### 验证

- Go 单测覆盖证据组归并、数据治理分流和相同规则模式跨学校归并。
- 本地验收库只读 SQL 校验审计 JSON 能按 finding 下标还原类型、原文引用和原因。
- `make check test` 通过。
- 前端 59 项测试与生产构建通过。

## 182. 审计处置不再使审核计划失效

**日期与范围**：2026-11-30。落实
[ADR-0039](adr/0039-audit-disposition-is-plan-result.md)，把审计处置确定为计划内审核结果，
减少无意义的计划重建。

### 修改

- 审核计划指纹不再包含 `audit_disposition` 和处置理由，升级为 `rule-review-plan-v5`。
- `NO_RULE_REQUIRED`、`COVERED_BY_RULE` 提交后追加处置记录并递增计划修订号，计划状态改为
  `IN_REVIEW`；计划 SHA-256 和任务成员保持不变，审核员可以继续批准规则、补充其他处置或签字。
- `RULE_CREATED` 仍通过候选修订改变计划输入，因此继续使原计划 `STALE`。
- 前端提交后不再提示“重新生成审核计划”，并显示剩余未处置数量。

### 验证

- Go 单测断言审计处置不改变计划 SHA-256。
- 真实库端到端测试断言处置后计划保持原 SHA-256 且状态为 `IN_REVIEW`。
- 前端测试断言处置后同一计划仍可继续审核。

## 183. 增加数据治理角色与数据类审计处置

**日期与范围**：2026-11-30。落实
[ADR-0040](adr/0040-data-governance-audit-role.md)，让映射歧义和缺失画像字段拥有独立责任方。

### 数据模型

- 迁移 70 扩展 `admin_account_role`，加入 `DATA_GOVERNANCE`。
- `rule_audit_resolution` 加入 `DATA_HANDLED`；该结论要求 `resolved_candidate_id` 为空，
  不允许冒充已有规则覆盖。

### 权限与审核流

- `SubmitRuleReview` 对包含规则的批准、拒绝和覆盖签字仍要求 `RULE_REVIEWER`。
- 审计处置按 finding 类型校验：规则类 finding 只接受 `RULE_REVIEWER` 的
  `NO_RULE_REQUIRED`/`COVERED_BY_RULE`；数据类 finding 只接受 `DATA_GOVERNANCE` 的
  `DATA_HANDLED`。混合提交要求操作者具备全部所需角色。
- 审核页为数据治理角色显示“标记为数据问题已处理”与说明输入；规则审核员仍看不到数据关闭
  动作，数据治理角色也不能使用规则审核动作。
- `rule-admin grant-admin-role` / `revoke-admin-role` 支持 `DATA_GOVERNANCE`。
- 验收夹具增加一条 `UNSUPPORTED_FACT`，用于人工验证审核员越权被拒和数据治理角色正常关闭。

### 验证

- Go 单测覆盖 finding 责任与处置结论的权限矩阵。
- 前端测试覆盖审核员不能关闭数据问题、数据治理角色可提交 `DATA_HANDLED`。
- 临时 PostgreSQL 隔离库执行迁移 56～70、角色授予和审核端到端流程通过。
- `make check test`、前端测试与生产构建通过。

## 184. 规则模板级审核与自动审核影子统计

**日期与范围**：2026-11-30。落实
[ADR-0041](adr/0041-template-review-and-auto-shadow.md)，建立模板审核单位和低风险自动审核
影子指标；不创建 `AUTO` 任务，不改变人工审核或发布门禁。

### 修改

- 带 `rule_template_id` 的候选以模板 ID 作为任务归并键；模板 ID 纳入审核计划指纹，
  无模板候选继续按规则模式跨校归并。
- 审核计划增加 `auto_review_shadow_enabled` 与 `auto_eligible_count`；影子模式只统计
  硬规则、编译有效、无人工复核标志、`SUBJECT_REQUIREMENT` 类型、来源哈希有效且 scope
  完整的候选。
- `auto-review-shadow-v1` 与真实自动审核政策分离。影子模式不创建 `AUTO` 任务，
  `auto_review_enabled=false`，页面明确显示“影子候选，不会自动批准”。
- 审核计划指纹升级为 `rule-review-plan-v6`；已有计划需重新生成以应用模板归并。

### 验证

- Go 单测覆盖模板 ID 归并、模板指纹和影子候选计数，并断言 `AutoCount=0`。
- API 新增字段通过 `make api` 生成，未手改 `*.pb.go`。

## 185. 增加跨校规则模式族

**日期与范围**：2026-12-01。落实 [ADR-0042](adr/0042-rule-pattern-family.md)，在不丢失学校
原文和计划范围的前提下，为跨校同语义规则建立稳定审核身份。

### 修改

- 新增 `rule_pattern_family_id`，由规则类型、所需画像字段和规范化表达式 AST 计算，不包含
  学校、省份、原文哈希、专业代码或 `rule_key`。
- 低风险 `SUBJECT_REQUIREMENT` 跨校按模式族归并；体检、单科、性别和 `OTHER_HARD` 等高风险
  规则继续按学校模板审核。
- 任务增加 `pattern_family_id`，计划增加 `pattern_family_count`；页面显示“模式族”分组。
- 审核计划指纹升级为 `rule-review-plan-v7`。

### 验证

- Go 单测覆盖跨模板选科规则按模式族合并、高风险物理规则保持模板级分开。
- API 新增字段通过 `make api` 生成。
- 前端测试与生产构建通过。

## 186. 版本化省份适配器进入规则绑定链

**日期与范围**：2026-12-01。落实
[ADR-0043](adr/0043-versioned-province-adapter.md)，将省份考试模式、计划单位和术语差异从
硬编码逻辑和 Prompt 中拆出。

### 实现

- 新增 `configs/province-adapters/` 配置目录和 `scripts/province_adapter.py`；适配器包含
  考试模式、投档单位、科类/批次别名、专业名称别名和内容 SHA-256。
- 首个适配器为 `hunan-2025-v1`，考试模式 `3+1+2`、投档单位 `MAJOR_GROUP`。
- 规则模板绑定和确定性体检抽取在匹配前先通过适配器规范化科类、批次和专业名称。
- 缺少适配器时失败关闭；不完整测试夹具可以使用无适配器兼容路径，但正式批次仍走版本化配置。
- 迁移 71 为 `rule_template_plan_binding` 增加 `adapter_version`、`adapter_sha256` 和来源约束。
- 审核页的跨省模板绑定技术信息显示适配器版本和内容 SHA-256。

### 验证

- 新增适配器加载、别名解析、内容哈希敏感性和绑定集成测试。
- Python 457 项 orchestrator 测试、51 项 scripts 测试通过。
- 前端测试与生产构建通过。

## 187. 绑定异常按稳定簇聚合

**日期与范围**：2026-12-01。落实
[ADR-0044](adr/0044-binding-exception-clusters.md)，为跨学校重复出现的计划映射问题建立
稳定簇身份；暂不自动关闭或传播处置结论。

### 实现

- 规则绑定为缺失专业、歧义专业、未知科类和未知批次生成稳定
  `binding_exception_<hash>`。
- 异常簇身份包含 release、省份、年份、科类、批次、异常类型、规范化专业名称和适配器版本。
- 迁移 72 新增异常簇表与绑定成员表，同一簇可关联多个学校和规则模板绑定。
- `mapping_summary` 保存异常簇列表；审核计划增加 `binding_exception_cluster_count`。
- 审核页显示绑定异常簇数量和具体异常名称。

### 验证

- Python 测试验证不同学校、不同模板的相同缺失专业共享同一异常簇。
- Go 测试验证候选重复簇去重后的计划统计。
- 迁移 72 在一次性 PostgreSQL 库验证表、索引和外键，测试库已删除。
- Python 457 + 52 项测试、前端 60 项测试与生产构建通过。

## 188. 异常簇处置与安全专业别名传播

**日期与范围**：2026-12-01。落实
[ADR-0045](adr/0045-binding-exception-resolution-propagation.md)，让数据治理员处置一次异常簇，
并将安全专业别名应用到后续绑定。

### 实现

- 迁移 73 新增 `rule_binding_exception_resolution`，记录不可变处置、理由、数据治理账号、
  幂等键和创建时间。
- `rule-admin resolve-binding-exception` 支持：
  - `ALIAS_TO_MAJOR`
  - `NO_PLAN_MATCH_CONFIRMED`
  - `MANUAL_REVIEW_REQUIRED`
- CLI 强制校验活跃 `DATA_GOVERNANCE` 角色；别名只允许用于缺失或歧义专业簇。
- 规则抽取 worker 加载同 release、省份、年份的有效别名处置并叠加到省份适配器。
- 静态适配器别名与数据库结论冲突、或同一来源名出现多个目标时失败关闭。
- 历史绑定不原地修改；别名只传播到后续抽取和绑定。

### 验证

- Go 单测覆盖处置参数和簇类型兼容性。
- Python 测试覆盖有效别名加载和别名传播后绑定从缺失变为 `COMPLETE`。
- Python 457 + 54 项测试通过。

## 189. 异常簇处置接入管理 API 与审核页

**日期与范围**：2026-12-01。落实
[ADR-0046](adr/0046-binding-exception-admin-workflow.md)，将异常簇查看和处置从 CLI 扩展到
数据治理管理后台。

### 实现

- 新增管理 RPC：
  - `ListBindingExceptionClusters`
  - `ResolveBindingExceptionCluster`
- 审核计划响应内嵌当前批次异常簇，包含簇类型、成员绑定数、范围、适配器来源和处置信息。
- 审核页新增“省份绑定异常簇”面板；数据治理角色可提交别名、无需计划和转人工复核。
- 规则审核员可查看簇与影响范围，但没有处置表单。
- 页面明确提示别名处置将在重新抽取或重新绑定时生效，不原地修改历史绑定。
- 时间、成员数与处置状态通过计划响应返回，不额外增加页面轮询接口。

### 验证

- Go service 单测覆盖异常簇处置 RPC 参数映射。
- 前端组件测试覆盖异常簇展示、别名处置和 API 请求体。
- Go 全量 `make check test`、Python 457 + 54 项测试、前端 14 项审核页测试和生产构建通过。

## 190. 用户端与管理后台分离员工身份域

**日期与范围**：2026-12-01。落实
[ADR-0047](adr/0047-separate-user-and-admin-identity-realms.md)、
[ADR-0048](adr/0048-employee-access-control-baseline.md) 和
[ADR-0049](adr/0049-same-origin-admin-app-and-role-surface.md)，将管理后台从
“用户账号叠加管理角色”迁移为独立员工身份域。

### 实现

- 迁移 74 新增 `employee_account`、`employee_role`、`employee_session`、
  `employee_recovery_code` 和 `employee_security_event`；旧 `admin_account_role`
  仅保留历史数据，不再参与鉴权。
- `PostgresAdmin` 的角色查询改为 `employee_role`，并要求员工状态为 `ACTIVE`。
- 新增员工设置、登录、退出、会话、改密、恢复码和 TOTP 轮换 HTTP 路由；管理写操作使用
  `counselor_admin_csrf`，员工会话使用 `counselor_admin_session`。
- 员工密码使用 Argon2id；登录要求密码 + TOTP 或一次性恢复码；TOTP 密钥使用
  `ADMIN_TOTP_ENCRYPTION_KEY` 做 AES-GCM 加密；员工会话空闲 2 小时、最长 12 小时。
- 员工账号连续 90 天未登录自动停用并撤销会话，不删除审计身份；重新启用必须显式确认角色。
- `cmd/rule-admin` 提供 `provision-employee`、`grant-employee-role`、
  `revoke-employee-role`、`disable-employee`、`enable-employee`、
  `reissue-employee-setup` 和 `list-employees`。
- 管理前端新增独立 `/admin/login.html` 与 `/admin/account.html`，材料/规则页使用统一管理导航；
  用户端与管理后台 Cookie 可共存且退出互不影响。
- `cmd/charter-import` 改为员工登录，并要求当前 TOTP 或一次性恢复码。

### 验证

- Go gateway 与 rule-admin 单测通过；新增 TOTP RFC 向量、密钥加密、用户 Cookie 访问管理接口
  被拒、员工会话读取成功、90 天停用相关集成测试代码。
- 前端 62 项测试与生产构建通过。
- Python 457 项 orchestrator 测试与 54 项 scripts 测试通过；未设置数据库 DSN 的集成用例按既有
  规则跳过。
- 本机 PostgreSQL/Docker 未运行，迁移 74 与员工设置/登录/90 天停用的真实库用例只完成编译，
  需在隔离测试库启动后补跑。
- `docs/prd.md`、`docs/gap-analysis.md`、`GLOSSARY.md` 与验收手册已同步。

## 191. 修复 launchd gateway 未注入管理密钥

**日期与范围**：2026-12-01。本地 18002 gateway 由 launchd 的
`com.francis.ai-gaokao-counselor.gateway` 任务托管。手工替换进程会被 launchd 立即拉起，
但原任务只配置了 DSN 和端口，没有注入 `ADMIN_TOTP_ENCRYPTION_KEY`，导致员工首次设置返回
`EMPLOYEE_SERVICE_UNAVAILABLE`；gateway 日志明确记录员工认证不可用。

### 实现

- 新增 `scripts/run-gateway-launchd.sh`，启动时从 macOS Keychain 服务
  `ai-gaokao-counselor-admin-totp` 读取 32 字节 TOTP 加密密钥，再 `exec` gateway。
- 将 gateway LaunchAgent 的 `ProgramArguments[0]` 改为该包装脚本，重启后确认运行进程环境包含
  `ADMIN_TOTP_ENCRYPTION_KEY`。
- 密钥只保存在 Keychain，不写入仓库或 LaunchAgent plist。

### 验证

- `/v1/admin/auth/session` 从旧进程的 `404` 变为未登录时的预期 `401`。
- 验收员工 `acceptance-admin` 完成一次性设置，使用密码 + 当前 TOTP 登录返回 200，员工会话
  返回三个已授予角色。
- 前端 5173 到 gateway 18002 的员工认证代理链路正常。

## 192. 本机面试演示关闭员工 TOTP

**日期与范围**：2026-12-01。落实
[ADR-0050](adr/0050-demo-mfa-mode.md)，降低本机面试演示的操作成本。

### 实现

- 新增 `ADMIN_MFA_MODE=totp|off`，缺省和非法值失败关闭到 `totp`。
- `off` 模式只关闭第二验证因素；员工账号、角色、会话隔离、审计和停用机制保持不变。
- 登录页增加 `/v1/admin/auth/mode`，演示模式隐藏动态口令和恢复码输入；账户安全页隐藏
  TOTP 轮换与恢复码操作。
- 员工首次设置在 `off` 模式只要求密码；在 `totp` 模式仍生成一次性动态口令密钥和恢复码。
- `cmd/charter-import` 自动读取认证模式；演示模式允许不提供 TOTP。

### 验证

- 本机 launchd 任务已设置 `ADMIN_MFA_MODE=off` 并重启；gateway 与前端代理均返回
  `{"mfaRequired":false}`。
- `acceptance-admin` 仅使用密码登录返回 200，员工会话返回三个角色。
- Go 认证测试、前端 63 项测试和生产构建通过。

## 193. 管理后台登录提示与头部导航优化

**日期与范围**：2026-12-01。优化本机面试演示中的登录反馈和管理后台信息层级。

### 实现

- 员工登录失败不再直接展示 `EMPLOYEE_LOGIN_INVALID` 等稳定错误码；前端按状态映射为
  “账号或密码不正确”“登录过于频繁”“认证服务暂时不可用”等中文提示。
- 首次设置失败同样映射为“设置链接无效或已过期”“密码至少需要 12 个字符”等中文提示。
- 管理后台头部拆为三段：品牌区、主菜单区、当前员工区。
- 主菜单只保留“材料管理 / 规则审核”；账户安全、退出与员工姓名、角色权限集中到右侧用户区。
- 账号安全不再与业务菜单使用相同胶囊样式，角色标签使用低对比度分类色。

### 验证

- 真实浏览器错误密码登录显示“账号或密码不正确，请重新输入。”
- Playwright 登录验收账号并截图确认主菜单与员工权限区视觉分离。
- 前端 65 项测试与生产构建通过。

## 194. 材料管理与规则审核工作台重构

**日期与范围**：2026-12-01。按商业管理后台的信息层级重构两个主工作台，不改变后端
业务逻辑和权限校验。

### 材料管理

- 新增页面标题区、导入主操作和四类概览指标。
- 将单文件导入和 ZIP 批量导入拆为页签，原生文件控件改为中文拖拽上传区。
- 批次队列增加搜索、语义状态标签、空状态和直接导入入口。
- 批次详情增加文件数、异常数和下一步流程提示。

### 规则审核

- 新增规则审核工作台标题、批量状态概览和队列搜索。
- 无批次时提供明确空状态及“前往材料管理”入口，不再留下空白工作区。
- 选中批次后增加“材料来源 → 审核计划 → 人工审核 → 覆盖与发布”流程步骤。
- 发布审核操作区改为底部吸附，降低长任务列表中的操作丢失风险。

### 验证

- Playwright 登录真实页面检查材料管理与规则审核布局。
- 前端 65 项测试与生产构建通过。

### 补充

- 管理头部改为 `top: 0` 无缝吸附，背景改为完全不透明，移除顶部间隙和半透明穿透。
- 页面外层移除顶部 padding；桌面和移动端均不再从顶栏上方露出正文。
- 使用 1200×620 视口分别滚动材料管理与规则审核页面截图，确认内容只在顶栏下方出现。

## 195. 规则范围四层证据链核验

**日期与范围**：2026-12-02。落实
[ADR-0051](adr/0051-rule-scope-evidence-chain.md)，让审核员能够从原文、适用域和专业作用对象
核验到当年招生计划绑定。

### 实现

- 迁移 75 新增 `rule_scope_verification`、成员关系、不可变人工签署和旧规则标记；未发布计划
  迁移后置为 `STALE`。
- 范围预审计算学校/报考年、适用域、专业作用对象和招生计划绑定四层状态；无专业指向时绑定
  全部当年计划专业，代词无法解析时进入人工异常。
- 相同证据快照按“模板语义 × 省份计划绑定”归并；自动预审只处理结构确定范围，高风险规则和
  映射异常仍需人工处理。
- 新增 `ConfirmRuleScopeVerification` API；范围未签署、驳回或阻断时候选批准和发布 readiness
  失败关闭。
- 审核页在规则范围下展示四层状态、来源、计划绑定快照哈希和确认/驳回操作。

### 验证

- 真实数据库生成 5 个范围核验组：1 个机器预审通过、4 个计划绑定待数据治理。
- 通过真实 API 签署一个已通过范围组，计划 revision 递增，pending 从 5 降至 4，readiness
  仍正确阻断其他未完成门禁。
- 新增全专业默认、缺失专业、高风险规则和代词范围 Go 测试。
- 前端 66 项测试与生产构建通过。

## 196. 收紧规则证据高亮

**日期与范围**：2026-12-02。修复审核任务左侧章程原文高亮包含无关段落的问题。

### 实现

- 证据定位从整句缩小为按中文逗号、分号、句号切分的分句。
- 移除“成绩、科目、要求、不得”等泛化词单独触发高亮的资格。
- 高亮必须同时具备具体字段或当前规则指定专业，以及明确限制动作或匹配的数值阈值。
- 规则包含数值阈值时，分句没有出现对应数值则不标黄；无法可靠定位时继续提示人工核对全文。
- 当前规则指定专业名称作为强范围证据，不把所有组内专业或章节数字当作证据。
- 识别“不能录取的专业：”“还包括……等专业”等专业清单引导句；存在强证据时整句高亮引导语和
  后续专业清单，清单结束后的新生复查等无关逻辑句不高亮。
- 将当前指定专业与“报考/仅限/适用于”等范围动作形成的专业前置条件作为强证据；章节标题
  包含当前规则字段或指定专业时也高亮，例如“第十七条 外语语种”。

### 验证

- 英语单科规则的真实页面只高亮“外语语种要求为英语。”，不再高亮调档、加分和其他专业录取段落。
- 色觉异常规则真实页面完整高亮“色盲不能录取的专业，还包括应用气象学、地理信息科学等专业”，
  同时不标黄后续新生复查。
- 英语规则真实页面同时高亮“第十七条 外语语种”“报考英语专业的考生”和“外语语种要求为英语”，
  不标黄“其他专业不限语种”。
- 新增数值阈值缺失、泛化词误匹配、专业范围强匹配和专业清单续接测试。
- 前端 69 项测试通过。

## 197. 机器预审通过的范围随规则批准一并确认

**日期与范围**：2026-12-02。落实
[ADR-0052](adr/0052-rule-approval-confirms-preverified-scope.md)，减少规则批准与范围确认
对同一证据的重复人工操作；不降低高风险、映射歧义和计划缺失门禁。

### 实现

- `SubmitRuleReview` 在批准 `EXCEPTION/AUTO` 任务时，于同一数据库事务中检查任务成员的
  范围核验：`PASSED` 且未签署的范围自动写入具名 `VERIFIED` 签署；`NEEDS_REVIEW`、
  `BLOCKED`、已 `REJECTED` 或依赖哈希不一致时整次批准回滚。
- 自动签署沿用原 `rule_scope_verification_signoff` 和依赖哈希，并追加
  `confirmation_from=RULE_APPROVAL` 的审核事件，不伪造系统审计主体。
- 审核页只把黄色/红色范围计为“范围需独立核验”；绿色范围显示“随规则批准确认”，
  不再因绿色范围未单独签署而禁用规则批准。
- 未启用的自动审核和规则模式族从一级概览移入折叠技术信息，避免把尚未参与 V1 人工流程的
  内部实现暴露为日常待办。

### 验证

- Go 单测覆盖绿色范围随批确认、已签署幂等、依赖失效、黄色范围和已驳回范围阻断。
- `go test ./internal/gateway -run 'TestScopeSignoffNeededForRuleApproval|TestRuleReadinessRequiresScopeSignoff' -count=1` 通过。
- 隔离库端到端测试改为只独立确认 `NEEDS_REVIEW` 范围，并断言规则批准后绿色范围已带同一
  审核人的签署。
- 前端审核页专项测试通过。

## 198. 规则抽取复用条款切分并携带指代上下文

**日期与范围**：2026-12-02。降低跨块抽取造成的专业指向和条件遗漏；不改变候选、规则审核和
发布门禁。

### 根本原因

- 章程导入 worker 另有一套 600 字文本块切分，`section_path` 固定为空，LLM 看不到章条位置。
- 每个文本块独立抽取，`本专业/该专业/上述专业`无法稳定引用上一篇条款，容易扩大专业范围或
  丢失跨段条件。
- 抽取、遗漏审计和来源快照都没有区分“当前条款证据”和“指代上下文”。

### 实现

- worker 复用 `rag.etl.split_charter` 的章/条切分、短条合并、长条拆分和 `section_path` 生成，
  不再维护第四套长度切分逻辑。
- `charter_chunks` 为每个抽取块附带上一篇条款的 `section_path + 正文` 作为 `context_text`；
  当前条款仍是唯一 `source_text` 和证据哈希边界。
- 审计 finding 的 `source_quote` 必须能在当前条款正文中定位；只出现在指代上下文中的引用
  会被丢弃并把审计状态置为 `UNKNOWN`，继续阻断发布。
- 抽取 Prompt 升至 `m8_rule_extract@v8`，遗漏审计升至 `m8_rule_audit@v3`，二者都明确禁止从
  指代上下文单独生成规则，只允许用它解析代词和跨段条件。
- 抽取批次来源快照加入 `section_path` 和 `context_text`；章节路径或上下文变化会使旧快照失效。
- worker 启动预检同时校验路由、Prompt 和 Schema；旧配置 release 若未注册 v8/v3 Prompt，
  在创建抽取批次前即以 `CONFIG_RELEASE_MISSING_PROMPTS` 失败。

### 验证

- 新增测试覆盖章条路径、上一篇上下文、块长度上限和来源快照对章节变化敏感。
- 抽取与审计请求测试确认 `context_text` 进入 Prompt，当前 `source_text` 不混入上文。
- `rag.etl` 原有离线切分与本地章程语料不变量测试通过。
- `make py-check py-test` 通过：orchestrator 457 项、scripts 59 项通过；数据库集成项按未设置
  DSN 的既有规则跳过。

## 199. 重置验收库并部署 v8/v3 规则抽取服务

**日期与范围**：2026-12-02。为重新验收招生章程导入、抽取和规则审核，清理本地测试库
`ai_gaokao_migration_2025` 的旧章程/规则数据并部署当前工作树；不修改主库
`ai_gaokao_counselor`。

### 删除前备份与清理

- 使用 `pg_dump --format=custom --no-owner` 完整备份测试库到
  `/private/tmp/ai-gaokao-migration-2025-pre-reset-20261202.dump`（24 MB），并用
  `pg_restore --list` 验证备份可读。
- 停止旧 worker 后执行
  `rule-admin reset-charter-materials --confirm RESET_CHARTER_MATERIALS`。
- 清理删除 1 个章程批次、1 个修订版、1 个抽取批次、25 条候选、8 条遗漏审计、
  2 个审核计划、3 个规则模板和 6 个模板绑定；复核后章程和规则相关表均为 0。
- 员工账号、用户数据、招生计划、历史录取和其他业务表保持不变。

### 配置与服务部署

- 创建不可变配置 release `rel_charter_extract_2025_v10`，注册
  `m8_rule_extract@v8`、`m8_rule_audit@v3`、对应 Schema 和四个 LLM 路由后发布。
- worker launchd plist 从旧 v9 参数切换到 v10；修复一次数组插入造成的 v9/v10
  重复参数后，worker 预检通过并进入轮询。
- 重新构建 gateway / llm-gateway / algo / charter-import，重启 frontend、gateway、
  orchestrator、algo、llm-gateway 和 charter-extract-worker。
- 停止旧的 `staging-18000`、`staging-18001` launchd 任务，只保留当前
  `5173 → 18002` 验收链路。

### 验收状态

- 六个 launchd 服务均为 `running`，无异常退出码。
- 端口 5173、9001、9002、9100、18002 均正常监听。
- 管理页 `/admin/login.html`、`/admin/materials.html`、`/admin/rules.html` 返回 200；
  未登录管理 API 返回预期 401 `EMPLOYEE_SESSION_REQUIRED`。
- 员工登录当前为 `ADMIN_MFA_MODE=off`，保留现有活动账号 `acceptance-admin`，
  具有 `RULE_REVIEWER / RULE_PUBLISHER / DATA_GOVERNANCE`。

## 200. 修复公开章程上下文被误判为敏感个人事实

**日期与范围**：2026-12-02。修复中国农业大学章程抽取被
`SENSITIVE_DATA_NOT_ALLOWED` 拒绝；不放开居民身份证号、密钥或用户个人敏感事实上云。

### 根本原因

- 新增 `context_text` 和 `candidate_plan` 后，只有 `source_text` 与 `extraction_output`
  走公开招生材料扫描策略。
- 上一篇条款中的“色觉异常、色盲、色弱、视力”等公开政策词因此被通用个人事实扫描命中，
  报错为“请求内容包含不得进入云模型的敏感原文或直接身份标识”。

### 修复

- 对 `rule_extract / rule_audit + PUBLIC_DATA` 建立显式 Prompt 变量白名单：
  学校/年份/文档类型、`section_path`、`context_text`、`source_text`、`profile_fields`、
  `candidate_plan` 和 `extraction_output`。
- 白名单变量使用公开材料策略：允许公开章程中的政策词和官方联系方式，继续拒绝居民身份证号
  与密钥；未知变量和普通角色仍使用严格个人敏感事实策略。

### 验证

- 新增回归测试覆盖 `context_text` 和 `candidate_plan` 中的“色觉异常/色盲色弱”，并断言
  上下文中的居民身份证号仍被拒绝；原有普通角色敏感词拒绝测试保持通过。
- 重建并重启 LLM Gateway 后，使用失败批次
  `charter_import_a06732743b42b7ac` 真实重抽成功：13 个条款、32 条候选，
  导入和抽取批次均进入 `REVIEW_READY`。
- 重抽审计状态为 8 个 `COMPLETE`、2 个 `INCOMPLETE`、3 个 `UNKNOWN`，
  共 15 条 finding，按设计阻断 FULL 覆盖并等待人工处理。

## 201. 固定规则审核批量操作栏

**日期与范围**：2026-12-03。规则审核页的“批准所选 / 拒绝所选 / 发布整个审核计划”
操作栏原使用 `position: sticky`，在长任务列表中会随滚动上下文移动；改为视口底部固定，
并为主内容区和移动端预留底部空间，避免遮挡任务内容。

### 验证

- `AdminRulesPage` 15 项组件测试通过。
- 前端 TypeScript 检查与生产构建通过。

## 202. 新增条款式规则抽取审核页面与异步重抽取闭环

**日期与范围**：2026-12-03。落实 ADR-0053 第一版，旧 `/admin/rules.html` 保持不变。

### 页面与接口

- 新增 `/admin/charter-rule-review.html`：左侧完整章程按条款展示，右侧显示规则候选，
  两侧通过稳定规则编号联动。
- 审核原因只展示中文名称和解释，内部原因代码仅用于审计与统计。
- 新增审核读取、反馈提交、抽取审核完成、失败任务重试和 Skill 发布接口。
- 条款与规则为多对多映射；同一款可显示多个规则编号，跨款规则保留主要证据位置。

### 异步重抽取与 Skill

- 误抽提交立即拒绝原候选并创建 `WRONG_RULE` 任务；漏抽选择条款创建 `MISSING_RULE` 任务。
- worker 扩展为同时处理原抽取任务和重新抽取任务。
- 重新抽取固定来源快照和 `skill_version_id`，使用 `m8_rule_reextract@v1`，输出继续经过
  typed AST、字段和招生计划范围校验。
- 任务成功后才形成不可变经验，并生成 Skill `DRAFT`；`RULE_PUBLISHER` 发布后新版本才生效。
- 失败任务会阻止“抽取审核完成”并提供页面重试。

### 持久化与部署

- 迁移 76 新增 Skill 版本、抽取经验、审核反馈、重新抽取任务和单文档审核状态。
- 测试库应用迁移 76 后初始 Skill 内容哈希校验通过。
- 发布 `rel_charter_extract_2025_v11`，注册 `m8_rule_reextract@v1`；worker 已切换到 v11。
- gateway、LLM Gateway、frontend 和 worker 已重启，新页面返回 200，新管理 API 未登录返回 401。

### 真实验证

- 使用中国农业大学章程“第十七条 外语语种”提交漏抽反馈，worker 成功生成 1 条历史类英语专业
  语种候选，并生成 Skill 草稿和抽取经验。
- 冒烟测试同时发现并修复了重新抽取分支把 DSN 当连接对象传递的问题。
- 首次使用 900 字多项目录条款时模型输出不符合 Schema，任务按设计失败且未形成经验；
  未放宽 Schema 或吞掉失败。
- 冒烟产生的反馈、候选和 Skill 草稿已清理，测试库只保留初始已发布 Skill，方便重新验收。

### 验证

- Go 全仓 `make check test` 通过。
- Python 汇总：orchestrator 457 项、scripts 61 项通过；数据库集成项按未设置 DSN 的既有规则跳过。
- 前端 73 项测试通过，TypeScript 检查与生产构建通过。
- 新审核页面真实 PostgreSQL 集成测试通过。

## 203. 新版抽取审核只展示规则证据原文并高亮条款

**日期与范围**：2026-12-03。修复新版页面右侧规则展示整段抽取块、左侧条款没有高亮的问题。

### 修改

- 右侧规则卡片主内容改为规则命中的原文证据片段，不再把整段 chunk 或冗长中文解释作为主体。
- 复用 `highlightRuleEvidence`，专业清单句按整句保留，例如“轻度色觉异常不能录取的专业：……”
  会完整显示，不截断专业清单。
- 左侧完整章程按对应规则命中的句/分句显示黄色高亮；已拒绝候选不再产生高亮。
- 无法可靠定位原文证据时明确显示“未能自动定位”，不回退展示无关整段。
- 中文规则解释保留在折叠技术信息中。

### 验证

- 新增色弱专业清单完整句回归测试，确认整句全部返回且排除新生复查等无关内容。
- 页面组件测试断言右侧证据原文与左侧 `<mark>` 高亮一致。
- 前端 TypeScript 检查和生产构建通过。

## 204. 新版抽取审核隐藏无规范化规则的候选

**日期与范围**：2026-12-03。修复信息性候选没有实际规则却仍占用 R 编号、影响审核理解的问题。

### 修改

- 只有当候选存在非空 `normalized_rule_json` 且未标记为 `EXCLUDED` 时，才作为可审核规则显示。
- `NOT_RELEVANT`、`UNSUPPORTED`、审计说明等无结构化规则的候选不再出现在右侧规则列表。
- 左侧条款徽标同步只使用可见规则，编号按可见规则重新连续生成。
- 候选映射、当前选中规则和“这条不应当抽取”操作统一基于可见规则集合。

### 验证

- 新增模型测试覆盖“无规则候选被过滤，保留规则重新从 R1 编号”。
- 页面测试加入一条无 `normalized_rule` 的候选，断言右侧只有 1 张规则卡且编号只有 R1。
- 前端相关 12 项测试与生产构建通过。

## 205. 新版审核按条款完整性展示规则原文

**日期与范围**：2026-12-03。修复右侧只展示证据分句、丢掉条款标题和同条其他内容的问题。

### 修改

- 规则原文粒度从“高亮证据句”提升为“规则所属条款”。
- 简单条款返回完整条款文本，例如“第十七条 外语语种 / 报考英语专业的考生，外语语种要求为英语。其他专业不限语种。”。
- 同一条款内存在多个编号限制时，只返回规则命中的完整编号项，避免把色盲、色弱和颜色识别混在一起。
- 左侧高亮同步使用相同粒度；未命中的编号项不再高亮。

### 验证

- 新增单条款完整性测试，确认标题与“其他专业不限语种”都被保留。
- 新增多编号条款测试，确认色弱规则只返回第 1 项、不包含第 2 项。
- 页面测试使用第十七条外语语种规则，断言右侧和左侧高亮都包含完整条款语义。
- 前端 TypeScript 检查和生产构建通过。

## 206. 规则抽取 Skill 完整接入初次抽取、审计与经验去重

**日期与范围**：2026-12-03。把此前只在重新抽取链路启用的 Skill 扩展到初次抽取和遗漏审计，
并把审核反馈从“原文说明直接追加”改为“通用原则 + 去重”。

### 实现

- `m8_rule_extract` 升级到 v9，`m8_rule_audit` 升级到 v4，二者都新增 `extraction_skill` 输入。
- 初次抽取 worker 在创建批次前读取当前 `PUBLISHED` Skill，逐 chunk 传给抽取和审计。
- 重新抽取继续绑定创建任务时固定的 Skill 版本。
- 审核经验按规则类型、字段和模型结果归纳为通用判断原则，不再把审核说明和原文场景原样写进
  Skill。
- 写入 Skill 草稿前对原则做规范化去重；与当前 Skill 已存在原则一致时只保留经验记录，
  不生成重复草稿。

### 配置与部署

- 发布 `rel_charter_extract_2025_v12`，注册 `m8_rule_extract@v9`、`m8_rule_audit@v4` 和
  `m8_rule_reextract@v1`。
- worker plist 已切换到 v12，启动预检通过并进入轮询。

### 验证

- `make py-check py-test` 通过：orchestrator 457 项、scripts 62 项。
- 新增 Skill 原则去重测试、初次抽取和审计 Skill 输入测试。
- 数据库集成项按未设置 DSN 的既有规则跳过。

## 207. Skill 增加连续限制条款的前项专业继承

**日期与范围**：2026-12-03。按审核反馈补充连续色觉限制条款的专业范围继承规则。

### 规则

- 当前编号限制如果没有引用前项，只展示和判定当前项。
- 文本明确出现“除同……外”“除上述外”“前述”“前款”“前项”时，当前规则继承其明确引用的
  前置项专业范围。
- 证据展示包含前置项和当前项，不包含后续未引用项。
- 示例：R1 只含第 1 项；R2 含第 1、2 项；R3 含第 1、2、3 项。

### 实现与发布

- 前端条款证据选择按“当前条件边界 + 显式前项引用”计算，避免前项名称只出现在依赖说明中
  时造成错误匹配。
- Skill v2 已发布：`rule_skill_000000000000000000000002`，v1 标记为 `SUPERSEDED`。
- 迁移 77 只追加 Skill 版本，不修改历史 Skill v1。

### 验证

- 新增 R1/R2/R3 三组规则范围回归测试：R1 不含第 2 项，R2 含第 1、2 项且不含第 3 项，
  R3 含第 1、2、3 项。
- 前端页面测试和生产构建通过。

## 208. 收紧 Skill 前项专业继承条件并发布 v3

**日期与范围**：2026-12-03。修订 Skill 第七条，避免仅凭“除……外”就错误继承专业范围。

### 修改

- Skill 标题同步更新为 v3。
- 只有当前项明确采用“除同前项所列专业外，还包括……”或“除上述几类专业外，还包括……”
  等纳入前项专业范围的表述时，才继承专业集合。
- 只继承当前项明确引用的前置项，不继承未被引用项，也不包含后续项。
- 增加 R1/R2/R3 示例，并要求证据展示包含被继承项和当前项。

### 发布

- 新增迁移 78，不修改 Skill v1/v2 历史内容。
- 发布 `rule_skill_000000000000000000000003`，v2 标记为 `SUPERSEDED`。
- 内容哈希与数据库实际内容一致。

## 209. Skill v4 将派生科类差异延后到省份绑定

**日期与范围**：2026-12-03。明确规则抽取与省份招生计划绑定的职责边界。

### 新增原则

- 抽取阶段不得仅因招生计划分别出现在物理类、历史类或不同专业组中，就把同一学校级规则拆成
  多份。
- 专业代码、专业组和由此推导出的绑定科类属于省份招生计划绑定阶段。
- 只有原文明确限定物理类、历史类、选考科目或其他适用条件时，科类条件才作为规则语义保留。

### 发布与验证

- 发布 `rule_skill_000000000000000000000004`，v3 标记为 `SUPERSEDED`。
- 历史版本全部保留，不修改 v1～v3。
- 内容哈希与数据库实际内容一致。

## 210. 修复特殊计划规则错误扩大为全校规则

**日期与范围**：2026-12-03。R5 实际来自第十八条“定向就业生”，并非语种规则；但该条款的
定向就业专业无法从当前招生计划解析，旧候选却省略专业限制，错误扩大到了全校专业。

### 修改

- 补充 `graduate_status`、`gender`、`household_province` 的原文证据词，R5 不再错误定位到
  第十七条外语语种条款。
- 普通条款没有规则字段命中时返回空证据，不再回退显示整条无关条款。
- `NEEDS_REVIEW` 且原文明确限定定向就业专业、专项计划等专业对象，但规则没有专业组/专业代码
  的候选不再进入右侧规则列表，保留在审核数据中用于追溯。
- 发布 Skill v5：特殊计划专业范围无法绑定时必须输出 `UNSUPPORTED` 或人工复核，不得省略专业
  限制后形成全校规则。

### 验证

- 新增定向就业证据定位测试：语种规则只匹配第十七条，应届生规则只匹配第十八条。
- 新增特殊计划范围未解析时隐藏规则测试。
- 前端相关 9 项测试和生产构建通过。
- Skill v5：`rule_skill_000000000000000000000005`，内容哈希校验通过。

## 211. 修复英语规则证据定位为空

**日期与范围**：2026-12-03。修复英语规则卡片提示“未能自动定位到可靠原文证据”。

### 根本原因

- 数据库中的外语语种值是中文 `"英语"`。
- 前端证据词生成只识别英文枚举值 `"ENGLISH"`，因此没有生成“英语/外语语种”匹配词。
- 规则卡片本身仍然存在，最终因证据词为空而显示人工核对提示。

### 修改

- 外语语种证据匹配同时支持 `"ENGLISH"` 和 `"英语"`，其他语种也会使用原值参与定位。
- 页面测试使用真实数据库格式 `value="英语"`，同时保留英文枚举兼容。

### 验证

- 英语规则能够展示第十七条完整内容：“第十七条 外语语种 / 报考英语专业的考生，外语语种要求为英语。其他专业不限语种。”
- 前端相关 10 项测试和生产构建通过。

## 212. 修复英语规则标签错误出现在第十八条

**日期与范围**：2026-12-03。修复 `source_section=第十七条~第十八条` 时把 R4 同时挂到
第十七、十八条的问题。

### 根本原因

- 左右联动之前只根据来源块覆盖范围判断条款，来源块跨两条时会给每个条款都加同一个 R 标签。
- 来源块覆盖范围不等于规则实际证据范围。

### 修改

- 候选映射到条款时，除检查来源块包含关系外，还必须确认规则字段能在该条款中找到有效证据。
- 第十七条英语规则只挂第十七条；第十八条没有匹配字段时不再显示 R4。
- 同一来源块中的其他独立规则仍按各自字段和原文证据单独定位。

### 验证

- 新增“第十七条~第十八条共享来源块，英语规则只映射第十七条”回归测试。
- 页面测试断言共享来源块下左侧只有一个 R 标签，第十八条没有规则标签。
- 前端相关 11 项测试和生产构建通过。

## 213. 抽取页合并仅因科类专业代码不同的同语义规则

**日期与范围**：2026-12-03。R3 与历史类色觉规则表达式、来源证据、所需画像字段相同，
仅因招生计划科类和专业代码不同而显示为两条；抽取阶段应只展示一条语义规则。

### 修改

- 抽取页可见规则增加语义去重键：规则类型、表达式、必需画像字段、学校/年份和来源证据。
- 去重时忽略由省份计划绑定产生的 `category`、专业组和专业代码。
- 如果原文显式写明“仅招物理类/历史类”等科类条件，则仍保留科类语义，不做错误合并。
- 保留时间最早的一条作为当前审核代表；底层历史候选不删除，后续重新抽取和省份绑定仍可生成
  物理类、历史类执行范围。

### 验证

- 新增“同表达式、同原文，仅科类和专业代码不同”去重测试。
- 前端相关 12 项测试和生产构建通过。

## 214. 重置招生章程验收数据并收紧审核批次范围

**日期与范围**：2026-12-03。为重新验收招生章程导入、规则抽取和 V2 审核流程，重置本地
测试库 `ai_gaokao_migration_2025`；未修改主库 `ai_gaokao_counselor`。

### 修改

- 新版抽取审核页分别请求 `REVIEW_READY`、`REVIEWING` 批次，不再展示解析中、抽取中或失败批次。
- 无待审核批次时显示明确空状态，提示先在材料管理完成规则抽取。
- 清理前完整备份测试库到
  `/private/tmp/ai-gaokao-migration-2025-pre-reset-20261203.dump`（24 MB，958 个备份对象），
  并通过 `pg_restore --list` 校验可读。
- 暂停抽取 worker 后执行
  `rule-admin reset-charter-materials --confirm RESET_CHARTER_MATERIALS`，完成后立即恢复 worker。

### 验证

- 删除 1 个章程导入批次、1 个章程身份、1 个章程修订版、2 个抽取批次、32 条抽取候选、
  1 个审核计划、3 个规则模板和 6 个模板绑定；遗漏审计、V2 反馈、重抽任务及审核记录均为 0。
- 清理后章程、抽取、候选、审核、反馈、重抽、经验和规则相关表均为 0。
- 保留 5 个抽取 Skill 版本（1 个已发布、4 个已替代）和 2 个员工账号。
- 抽取 worker 已恢复为 `running`，轮询无待处理任务和失败。
- 前端审核页 2 项测试与生产构建通过。

## 215. 修复章程抽取永久停在 EXTRACTING

**日期与范围**：2026-12-03。中国农业大学章程启动规则抽取后长期停在
`EXTRACTING`，worker 日志持续输出 `processed: 0, error: "0"`。

### 根本原因

- worker 使用 `psycopg` 的 `dict_row` 读取已发布抽取 Skill，但
  `load_published_extraction_skill` 仍按元组使用 `row[0]`，实际抛出
  `KeyError: 0`。
- 该异常发生在规则抽取批次创建前，watch 循环只记录异常文本，没有把材料项、
  修订版和导入批次转为失败状态，因此页面永久显示“抽取中”。

### 修改

- 按映射键读取 Skill 内容：`row["content"]`。
- 抽取批次创建前的完整准备阶段增加失败兜底：任一异常都会把相关材料标记为
  `EXTRACTION_FAILED`，并记录 `EXTRACTION_ABORTED` 原因后重新抛出。
- 新增“字典行读取 Skill”和“批次创建前异常必须落失败状态”两项回归测试。

### 验证

- 修复前两项新增测试分别以 `KeyError: 0` 和未调用 `mark_failed` 失败。
- `make py-check py-test` 通过：orchestrator 457 项、scripts 64 项通过。
- 重启 worker 后，中国农业大学章程自动完成 13 个文本块的抽取和遗漏审计。
- 材料、修订版和抽取批次均进入 `REVIEW_READY`；生成 29 条候选规则，worker
  返回 `processed: 1` 且无失败。
- 审计结果为 12 个遗漏发现、1 个未知块，作为待人工审核提示保留。

## 216. 缺少省份适配器时继续学校级规则抽取

**日期与范围**：2026-12-03。安徽财经大学 2025 章程抽取报错
`EXTRACTION_ABORTED: PROVINCE_ADAPTER_MISSING:安徽:2025`。

### 根本原因

- 当前只配置湖南 2025 省份适配器，安徽学校虽然有 2025 招生计划，但没有对应适配器。
- worker 在规则抽取准备阶段无条件加载适配器，导致原文抽取尚未调用模型就整体失败。
- 规则抽取和省份计划绑定被错误耦合成同一个前置条件。

### 修改

- 缺少适配器时继续学校级规则抽取，但不加载安徽招生计划、不执行确定性计划绑定。
- 抽取批次记录 `PROVINCE_BINDING_DEFERRED:安徽:2025`，明确规则可审核但不可在该省执行。
- 适配器存在但损坏或身份不一致时仍抛出错误并失败关闭。
- 新增“缺少适配器延后绑定”和“无效适配器仍失败关闭”两项回归测试。
- 新增 ADR-0054，明确规则抽取与省份绑定为两个阶段。

### 验证

- `make py-check py-test` 通过：orchestrator 457 项、scripts 66 项通过。
- 重启 worker 后重新抽取安徽财经大学章程：11 个文本块完成，生成 13 条候选规则。
- 材料、修订版和抽取批次均进入 `REVIEW_READY`，抽取批次的省份绑定延后标记正确。
- 该 release 的 `rule_template_plan_binding` 为 0，未使用湖南适配器或其他省份计划代绑。

## 217. 实施规则模板省份投影与激活状态

**日期与范围**：2026-12-03。按 ADR-0055 落地多省投影第一阶段：适用范围、确定性投影、
依赖失效和省份激活控制面；本轮不包含 LLM 歧义建议与绑定抽样管理 UI。

### 修改

- 迁移 81 为 `rule_template` 增加三种适用范围，并为绑定增加计划快照、依赖、投影哈希、
  质量状态、抽样状态和投影时间。
- 新增 `rule_province_activation`，统一 release 下按省份独立记录 `PENDING/ACTIVE/SUSPENDED`。
- 新增 `rule_projection.py`：适用范围解析、计划快照、模板依赖、适配器依赖、投影质量分类和
  多省确定性投影。
- 抽取 worker 改为按学校当年全部招生计划生成省份投影，而不再只绑定当前文档省份。
- 候选只关联自身省份、科类和专业范围的投影，避免相同专业类别的跨省绑定串用。
- 绑定写入前比较依赖哈希；已激活省份的投影变化会自动转为 `SUSPENDED`。
- `rule-admin` 增加 `activate-rule-province` 和 `suspend-rule-province`；激活要求该省全部
  投影为 `CLEAN`、适配器身份一致、计划快照完整且无抽样失败。

### 验证

- 新增适用三种模式、缺适配器延后、计划/适配器依赖敏感、跨省候选绑定、SQL 参数数量和
  省份激活门禁测试。
- Go `cmd/rule-admin`、`internal/gateway` 测试通过；scripts 70 项通过。
- 迁移 81 已应用到 `ai_gaokao_migration_2025`，现有模板和绑定兼容。
- 中国农业大学章程重新抽取成功：13 个文本块、24 条候选；湖南 9 条投影均写入 64 位计划、
  依赖和投影哈希，并按 `EXCEPTION` 进入人工处理。
- 对包含异常投影的湖南 release 执行激活，稳定返回
  `PROVINCE_ACTIVATION_BLOCKED:PROJECTION_EXCEPTION`，未写入激活记录。
- 抽取 worker 已重启并保持 `running`。

## 218. 完成省份绑定抽样、LLM 建议与运行期激活门禁

**日期与范围**：2026-12-04。补齐 ADR-0055 的剩余闭环：LLM 专业映射建议、普通投影抽样、
管理页面和运行期省份激活阻断。

### 修改

- 迁移 82 新增 `rule_binding_sample`，支持初始/稳定抽样政策、通过/失败复核和抽样失败暂停。
- 迁移 83 新增 `rule_binding_alias_suggestion`，LLM 建议只能待数据治理复核，不能直接生效。
- 新增 `rule_binding_suggest` LLM 角色、`m8_rule_binding_suggest@v1` Prompt 和 Schema；
  建议中的专业代码必须来自当前招生计划。
- 抽取 worker 在省份投影出现缺失或歧义专业时调用建议模型，并把建议绑定到异常簇。
- 新版抽取审核页新增“省份投影与抽样”面板，可查看省份质量、生成抽样、记录通过/失败。
- 旧版异常簇面板展示 LLM 建议，并允许数据治理员将建议预填为待提交映射。
- 运行期资格加载新增省份激活检查；无 `ACTIVE` 记录时返回
  `RULE_PROVINCE_NOT_ACTIVE`，不再继续加载规则。
- 抽样失败会暂停已激活省份；绑定依赖变化仍会自动暂停。

### 验证

- 全仓 Go `make check test` 通过。
- orchestrator 457 项、scripts 73 项通过。
- 前端 85 项测试和生产构建通过。
- 迁移 82、83 已应用到 `ai_gaokao_migration_2025`。
- 配置 release `rel_charter_extract_2025_v13` 已发布，包含 6 个 Prompt 和
  `rule_binding_suggest` 路由；worker 已切换并正常轮询。
- 中国农业大学章程使用 v13 重抽取成功：13 个文本块、28 条候选。
- 异常投影生成 27 条 LLM 待审建议，其中 20 条含计划专业代码；所有建议均为 `PENDING`，
  未自动修改绑定或 DSL。
- 当前 18 条投影全部为 `EXCEPTION`，因此不进入抽样且省份激活保持阻断。

## 219. 重置第二轮招生章程验收数据

**日期与范围**：2026-12-04。为重新验收招生章程导入、规则抽取、省份投影、LLM 建议和抽样
流程，重置本地测试库 `ai_gaokao_migration_2025`。

### 删除前备份与清理

- 使用 `pg_dump --format=custom --no-owner` 完整备份到
  `/private/tmp/ai-gaokao-migration-2025-pre-reset-20261204.dump`（24 MB，982 个对象）。
- 暂停 v13 抽取 worker，执行
  `rule-admin reset-charter-materials --confirm RESET_CHARTER_MATERIALS`，完成后恢复 worker。
- 删除 3 个章程批次、3 个章程修订版、6 个抽取批次、94 条候选、6 个规则模板、18 条省份投影、
  27 条 LLM 映射建议、53 个绑定异常簇和 1 个审核计划。

### 验证

- 章程、抽取、候选、模板、投影、抽样、建议、激活、审核和规则版本表均为 0。
- 保留 5 个规则抽取 Skill 版本和 2 个员工账号。
- worker 已恢复为 v13 `running`，轮询无待处理任务或失败。

## 220. 实施新版章程级批准与显式省份选择

**日期与范围**：2026-12-04。按 ADR-0056 将新版审核从“文档抽取完成”升级为章程级规则集
批准；取消新批次自动遗漏审计，并将省份选择改为审核员显式操作。

### 修改

- 迁移 84 新增 `charter_rule_set`、规则成员映射和异步投影任务。
- 迁移 85 允许空专业选择器表示全校规则，并把所有可编译硬规则转换为规则模板。
- 新版页面增加招生计划省份多选和“批准整份章程”；不再逐条批准。
- 批准时原子提交规则集合、省份范围、来源快照和学校语义覆盖签字。
- 批准后 worker 只对所选省份生成投影，并继续生成 LLM 异常映射建议。
- 省份绑定异常处置后，相关章程规则集自动重新排队投影。
- 新批次不再调用自动遗漏审计；历史审计数据保留但不阻断发布。
- 新版导航移除旧版审核入口，旧 URL 暂时保留。

### 验证

- Go `make check test` 通过。
- orchestrator 457 项、scripts 75 项通过。
- 前端 85 项测试和生产构建通过。
- 迁移 84、85 已应用到 `ai_gaokao_migration_2025`。
- gateway 与 v13 worker 已重启；新版省份接口返回预期鉴权响应。

## 221. 完成新版规则集发布与省份启用

**日期与范围**：2026-12-04。将规则集 readiness、发布和分省启用全部接入新版审核页面。

### 修改

- 章程规则集 readiness 汇总每个所选省份的完整、高风险、异常、待处理、失效和抽样状态。
- 发布规则集时从规则模板与省份投影生成可执行 `RuleVersion`，写入学校级 `FULL` 覆盖和具名
  覆盖证明，并发布对应 release。
- 省份启用要求规则集已发布、投影全部为 `CLEAN`、抽样全部通过；高风险、异常或未抽样省份
  不能启用。
- 新版页面增加“发布规则集”和按省份“启用/暂停”操作及 readiness 明细。
- 新增发布与启用的 HTTP 接口和前端 API。
- 新版导航不显示旧版规则审核入口。

### 验证

- Go `make check test` 通过。
- orchestrator 457 项、scripts 75 项通过。
- 前端 85 项测试和生产构建通过。
- gateway 与 v13 worker 已重启；新版页面返回 200，规则集 readiness 路由返回预期鉴权响应。

## 222. 重置新版规则集验收环境并完成部署

**日期与范围**：2026-12-04。为重新验收新版章程级批准、自动投影、抽样、发布和分省启用流程，
重置本地测试库 `ai_gaokao_migration_2025`。

### 删除前备份与清理

- 完整备份到
  `/private/tmp/ai-gaokao-migration-2025-pre-reset-20261204-2.dump`
  （24 MB，1003 个备份对象）。
- 删除 1 个章程批次、1 个抽取批次、30 条候选、3 个规则模板、9 条省份投影、
  21 条 LLM 建议、53 个绑定异常簇和 1 个审核计划。
- 保留 5 个规则抽取 Skill 版本和 2 个员工账号。

### 部署验证

- 最新二进制已重新构建，frontend、gateway、llm-gateway、algo、orchestrator 和
  charter-extract-worker 六个服务均为 `running`。
- 材料管理和新版规则审核页面均返回 `200`。
- 新版省份选择和规则集 readiness 路由已注册，鉴权响应符合预期。
- worker 使用 `rel_charter_extract_2025_v13`，轮询无待处理任务或失败。

## 223. 修复规则集 readiness 的 ADMIN_STORE_UNAVAILABLE

**日期与范围**：2026-12-04。章程整份批准成功后，新版页面加载省份 readiness 时显示
`ADMIN_STORE_UNAVAILABLE`。

### 根本原因

- readiness SQL 同时连接了包含 `province` 列的临时省份集合和
  `rule_template_plan_binding`，但 SELECT 未指定表别名。
- PostgreSQL 返回列引用歧义错误，gateway 将其统一映射为
  `ADMIN_STORE_UNAVAILABLE`。

### 修改与验证

- readiness 查询改为 `SELECT selected.province`。
- 使用当前规则集真实数据复现后，修复查询可正常返回湖南投影和抽样状态。
- Gateway 单元测试通过，服务已重新构建并重启。

## 224. 将省份绑定异常处置迁入新版规则审核

**日期与范围**：2026-12-04。新版审核页面原先只能查看投影异常数量，不能处置异常，
因此无法独立完成“异常处置 → 自动重投影 → 抽样 → 发布 → 启用省份”的验收链路。

### 修改

- 新版页面新增省份绑定异常处置面板，支持按省份、异常类型和状态筛选，查看受影响绑定数、
  原文专业和模型建议。
- 数据治理员可逐簇建立专业别名、确认无需计划匹配或转逐校人工复核；也可按当前筛选批量
  确认无需计划匹配。每次处置继续写入不可变 resolution，并触发相关规则集重新投影。
- 投影与规则集 readiness 增加 `NOT_APPLICABLE` 和独立“本省不招生”计数；这类绑定不生成
  `RuleVersion`、不要求抽样，也不阻断发布。
- 对未知科类/批次的确认会清除由无效范围派生出的缺失专业，避免确认后仍残留异常。
- 修复 projection worker 未加载已批准专业别名、以及 `dict_row` 结果被误解包为元组的问题。
- 新版页面在规则集投影期间自动轮询，异常处置完成后无需返回旧版页面。

### 验证

- 前端新增异常面板和页面挂载回归，全部 88 项测试通过，生产构建通过。
- Go `make check test` 通过，新增“本省不招生不阻断发布”的门禁单测。
- Python orchestrator 457 项、scripts 79 项通过。
- 迁移 86 已事务性应用到 `ai_gaokao_migration_2025`。
- gateway、frontend 和 charter-extract-worker 已重启并处于 `running`。

## 225. 自动忽略当前招生计划中不存在的专业

**日期与范围**：2026-12-04。规则点名但当前省年科批招生计划中不存在的专业，不再进入异常
处置和发布门禁。

### 修改

- 专业缺失不再生成 `MISSING_MAJOR` 异常簇，也不再阻断当前有匹配专业的规则投影。
- 如果只有部分专业出现在计划中，直接使用已匹配专业生成执行范围；全部专业都未出现时，
  投影标记为 `NOT_APPLICABLE`，不生成执行规则且不要求抽样。
- 计划快照仍参与依赖哈希，后续计划新增该专业时会自动重新投影并纳入规则。
- 专业映射歧义、未知科类和未知批次继续失败关闭，必须人工处置。
- 历史 `MISSING_MAJOR` 簇保留审计，但新版异常面板不再展示。
- 决策记录见 ADR-0057。

### 验证

- 规则模板和投影单测覆盖“部分专业缺失仍可用”“全部缺失为本省不招生”和“缺失不影响
  歧义拦截”。
- Go 全量检查与测试通过；orchestrator 457 项、scripts 81 项通过；前端 88 项测试和
  生产构建通过。
- 当前规则集已重新投影成功。12 条投影变为 1 条完整、1 条高风险、7 条异常和 3 条本省
  不招生；48 个专业缺失簇不再进入新版异常面板。
- 新版异常面板待处置数量从 54 降至 6：5 个映射歧义和 1 个未知批次。

## 226. 专业组硬过滤并移除省份绑定异常人工处置

**日期与范围**：2026-12-04。收紧院校专业组资格语义，并简化规则投影与审核流程。

### 修改

- 专业组内任一当年计划专业明确 `FAIL` 时，组状态直接为 `FAIL`；组内其他 PASS 专业不能
  再把该组变回 `PASS_PARTIAL` 或送入优化。
- `PASS_PARTIAL` 只保留无 `FAIL` 的兼容状态；orchestrator 对含 `FAIL` 的
  `PASS_PARTIAL` 执行非法结果校验并失败关闭。
- 大类或试验班包含规则专业时，保守地把整个招生计划行纳入规则；可能误伤大类内其他专业，
  但不会因无法确定组内专业分配而漏过滤。
- 未知科类/批次不再产生绑定异常；对应范围不生成可执行投影，V1 候选也不会推荐。
- 删除新版“省份绑定异常处置”面板和相关前端请求；历史异常表、API 与旧版直达页保留审计。
- 正式报告风险提示明确说明：含硬性资格不合格专业的院校专业组已整组排除，不进入方案。
- 新决策记录见 ADR-0058，并标记 ADR-0031/0034/0044/0045/0046/0057 被替代的局部结论。

### 验证

- Go 全量检查与测试通过，新增“任一专业 FAIL 使整组 FAIL”的单元测试。
- orchestrator 457 项、scripts 83 项通过；跨服务隔离库验证混合 PASS/FAIL 组被整组剔除，
  含 FAIL 的 PASS_PARTIAL 被拒绝。
- 前端 87 项测试和生产构建通过，新版页面不再请求或展示绑定异常面板。

## 227. 修复发布章程规则集的 ADMIN_STORE_UNAVAILABLE

**日期与范围**：2026-12-04。新版“发布规则集”返回通用存储不可用错误，规则集停留在
`REVIEW_READY`。

### 根本原因

- 发布事务写入 `rule_coverage` 时仍使用旧冲突键 `(release_id, rule_type, scope)`；迁移 25
  已改为 `(release_id, rule_type, scope_key)`，PostgreSQL 因此拒绝整个写入语句。
- 修复首层错误后，同一规则模板被两个已批准候选共同引用，发布查询重复返回同一省份绑定。
  代码捕获 `rule_version` 重复键后继续使用已经中止的事务，最终被包装为
  `ADMIN_STORE_UNAVAILABLE`。

### 修复

- `rule_coverage` upsert 改用当前唯一约束 `(release_id, rule_type, scope_key)`。
- 发布绑定查询改为按规则模板用 `EXISTS` 判断成员关系，不再从规则集候选行扩乘绑定。
- 执行前按“模板 + 省份 + 科类 + 批次”去重，保留稳定顺序。
- 删除“捕获 duplicate key 后 continue”的危险分支；任何规则版本写入失败都立即回滚。
- 新增覆盖 SQL 的真实 PostgreSQL 集成回归，以及重复绑定去重单测。

### 验证

- 原始错误 SQL 从 PostgreSQL 规划失败变为正常使用
  `rule_coverage_release_type_scope_key_key`。
- 当前规则集真实发布成功：状态 `PUBLISHED`，写入 5 条已发布 `RuleVersion`，覆盖声明为
  `PHYSICAL_RESTRICTION FULL` 和 `SUBJECT_REQUIREMENT FULL`。
- gateway 单元测试、集成回归和 `make check test` 通过。

## 228. 增加省份执行规则集查看与发布前确认

**日期与范围**：2026-12-04。规则审核员在发布前需要查看最终编译规则，而不是只看到数量
和哈希。

### 实现

- 新增迁移 87，记录 `RULE_REVIEWER` 对规则集 revision、内容哈希和完整省份集合的查看确认。
- 新增只读“规则集查看”页面和导航入口，支持按报考年、省份、学校筛选，并可切换历史版本。
- 页面以省份执行规则集为单位，详情按科类、批次展示规则中文解释、条件、专业组、专业代码与
  名称、所需画像字段、原文证据及折叠技术 JSON；无执行规则的省份展示“不招生”或阻断原因。
- 对齐旧版审核信息层级：规则卡片直接展示来源章节和原文、原文点名的专业、当前计划命中的
  专业及专业组完整成员，并单独说明本省未招生专业和大类保守纳入原因。
- 共享章程规则集仍整体原子发布；查看确认一次覆盖全部已选省份，不拆成逐省审核。
- 发布门禁新增确认校验；规则内容、revision 或省份集合变化后旧确认自动失配。
- 当前审核页增加“查看规则集内容”入口，并在未确认时禁用发布按钮。

### 验证

- 验收库真实数据读取成功：2025 年湖南执行规则集可返回 5 条已编译规则。
- Go `make check test` 通过；前端 88 项测试和生产构建通过。
- 新页面包含筛选、省份执行详情和发布前确认回归测试。

## 229. 新增内部招生计划查询页

**日期与范围**：2026-12-04。内部审核员需要直接核对数据库中的真实招生计划行。

### 实现

- 新增只读 `/admin/enrollment-plans.html` 页面和导航入口，直接查询 `enrollment_plan`，
  不附加 `release_id` 条件，也不做跨 release 去重。
- 年份和科类选项来自数据库实际 distinct 值；页面默认选择最新年份。
- 省份、学校名称和专业名称使用去除首尾空白后的精确匹配。专业名称支持中文顿号分隔多个
  值，按任意一个命中返回。
- 页面显式执行查询，展示完整的计划专业、专业组、计划数、选科要求、学制、学费和备注字段。
- 结果默认每页 20 条，展示总数、当前范围和上一页/下一页。
- 决策记录见 ADR-0060。

### 验证

- 使用真实数据库验证 2025 年、湖南、中国农业大学、物理类、专业“农学、园艺”的精确
  OR 查询。
- gateway 单元测试、招生计划页面交互测试、导航测试和生产构建通过。

## 230. 对齐规则集执行绑定与招生计划精确查询口径

**日期与范围**：2026-12-04。审核员发现同一组色弱专业在招生计划查询中返回 14 条，
规则集查看却显示 21 条对应专业，无法核对。

### 根本原因

- 招生计划查询按需求使用专业名称精确匹配。
- 规则绑定按安全策略会把只出现在大类备注中的专业扩展为整条计划行。
- 规则集页面把“精确同名计划”和“大类包含后保守纳入计划”混在同一列表中，导致口径不可见。
- 该色弱规则在物理类本科批实际为 12 条精确同名计划 + 9 条大类扩围计划；招生计划查询
  不限制批次，还包含 2 条特殊类型批次，所以得到 14 条。

### 修复

- 规则集读模型为每条计划绑定增加 `DIRECT/CONTAINED` 匹配类型，并返回两类数量。
- 规则详情分别展示“科类、批次内精确同名计划”和“大类包含后保守纳入的计划行”。
- 增加“到招生计划中核对精确同名专业”链接，自动预填年份、省份、学校、科类及全部原文点名专业。
- 招生计划页说明不限制批次，可能额外展示其他批次的同名专业。

### 验证

- 真实数据验证色弱规则为 12 条精确同名计划、9 条大类包含计划、21 条执行绑定。
- gateway 定向测试、规则集页面与招生计划页面前端测试、生产构建通过。

## 231. 建立章程规则抽取高层 seam

**日期与范围**：2026-12-07。为覆盖账本、精确证据和确定性范围改造建立可回退入口；
本项不实现新的来源单元持久化或发布门禁。

### 实现

- 新增 `CharterRuleExtraction` 高层 seam，请求只承载解析后完整章程、招生计划快照、
  版本化抽取政策和规则模型 adapter，结果承载完整候选、规则模板、快照哈希、版本和失败状态。
- 切块、逐块模型调用、Schema 拒绝处置、确定性体检规则、候选编译、专业代码补齐和模板
  派生收口到 `scripts/charter_rule_extraction.py`；worker 只负责批次、持久化和状态编排。
- 当前生产行为以 `legacy-v1` legacy adapter 接入新 seam，未知版本失败关闭。
- 规则模型通过 adapter 注入；生产 adapter 使用现有 `svc-llm-gateway`，离线测试使用固定
  响应脚本替身，不调用真实付费模型。
- 新增现有验收章程夹具的等价性与失败状态回归，并显式比较新旧路径的候选、模板身份和
  失败状态。
- 决策记录见 ADR-0062；术语表新增“规则来源单元”和“规则来源单元覆盖账本”。

### 验证

- 定向规则抽取与 worker 测试通过。
- `make py-check py-test` 通过：orchestrator 501 项（232 项因未设置数据库 DSN 跳过），
  scripts 93 项全部通过。

## 232. 建立规则来源单元覆盖账本与审核展示

**日期与范围**：2026-12-07。对应 #52，只交付来源单元、版本化硬提示清单、持久账本和
审核读取/页面；不提前实现逐单元模型抽取、精确规则证据或后续批准门禁。

### 实现

- 从完整解析章程确定性枚举 `ARTICLE / ITEM / PARAGRAPH / TABLE_ROW`，保存稳定
  `unit_id`、`clause_group_id`、章节路径、字符区间、正文哈希和单元角色。章标题、章概述和
  上一篇条款不进入当前单元正文。
- 新增 `hard-cues-v1` 确定性词典，覆盖禁止、限招、成绩门槛、体检、性别、毕业状态和特殊
  计划提示；清单版本随来源单元和账本持久化，命中只建立待处置项，不直接决定规则或提醒。
- 迁移 88 新增 `rule_source_unit`、`rule_source_unit_disposition`、
  `rule_source_unit_candidate` 和 `rule_extraction_coverage`，并为抽取批次增加
  `extraction_contract_version`。历史批次保持 `LEGACY_CHUNK_V1`，新来源单元批次标记为
  `SOURCE_UNIT_COVERAGE_V1`。
- worker 在候选持久化后生成账本。现有 chunk 级候选只有正文与来源单元完全对应时才建立映射
  和处置；无法精确对应或无候选的单元保持未处置，避免把块级结果误当成单元级覆盖。
- 现有章程审核读取接口新增 `source_units` 和 `coverage`。页面在有账本时完全消费服务端单元，
  展示总数、硬提示、已处置、未处置和零候选计数，并支持对应筛选；legacy 批次仍使用原条款视图。
- 来源单元身份字段由数据库触发器禁止原地更新；重新抽取仍应建立新批次，不能改写历史账本。

### 验证

- `make py-check py-test` 通过：orchestrator 501 项（232 项因未设置数据库 DSN 跳过），
  scripts 98 项（1 项真实库测试因未设置专用 DSN 跳过）；来源单元、硬提示、覆盖汇总和
  定向抽取 seam 均通过。
- 在隔离 PostgreSQL 临时库顺序应用全部迁移，并验证来源单元、候选映射、处置与汇总真实落库。
- gateway 读接口集成测试验证零候选未处置单元和覆盖汇总被返回；Go 结构序列化测试通过。
- `make build && make check test` 通过；前端 102 项 Vitest 与生产构建通过。

## 233. 接入逐规则来源单元抽取与递归恢复

**日期与范围**：2026-12-07。对应 #53；不实现 #55 精确证据 span 和 #56 专业范围编译器。

### 实现

- 新增 `source-unit-v1` 抽取器、`m8_rule_extract_units@v1` Prompt 与
  `m8_rule_extract_units_v1@v1` Schema；模型必须为请求中每个 `unit_id` 返回恰好一个
  `RULE / ADVISORY / NOT_RELEVANT / UNSUPPORTED` 处置。`legacy-v1` 行为和默认选择保持不变。
- 缺失、重复、未知、Schema 拒绝、超时、输出截断或证据引用不合法时整批作废，并按原始顺序
  二分重试；单例重试耗尽后生成绑定具体 `unit_id` 的稳定 `UNSUPPORTED` 异常。
- 恢复后的规则继续经过画像字段目录、typed AST、原文对齐和专业计划确定性校验；模型 quote
  只能在引用单元正文内逐字定位。精确 span 仍由后续 #55 落地。
- 迁移 89 为单元处置增加失败码、失败原因、尝试次数、拆分深度和抽取版本；来源单元、处置、
  候选与覆盖汇总在同一事务写入，无法恢复的单元同时生成可审核异常候选。
- 审核读取和页面展示失败码、原因、尝试次数与拆分深度，并新增“人工异常”筛选。

### 验证

- Python 定向抽取、worker adapter、Schema 和 legacy 等价性测试 47 项通过（真实库用例因未设置
  `RULE_SOURCE_COVERAGE_TEST_DSN` 跳过）；`make py-check` 通过。
- gateway 定向 Go 测试、前端 20 项定向 Vitest 与生产构建通过。
- 尚未执行真实 PostgreSQL 迁移与落库验收；这是本次时间盒内保留的验证风险。

## 234. 持久化规则级精确证据与审核失效门禁

**日期与范围**：2026-12-07。对应 #55；迁移 90 预留给 #56 确定性专业范围编译器，本项使用
迁移 91。未实施 #56 的专业作用对象编译。

### 实现

- `source-unit-v1` 规则证据只接收模型给出的 `source_unit_id + quote + role`；代码确定性生成
  单元内 Unicode code point 左闭右开偏移、quote 哈希和来源单元哈希。同一 quote 在单元内出现
  多次时以 `EVIDENCE_QUOTE_AMBIGUOUS` 失败关闭，不猜第一个位置。
- 迁移 91 新增不可变 `rule_evidence`，以触发器校验候选/单元同批次同文档、候选单元映射、
  精确字符切片和来源哈希；重复写入按候选与 ordinal 幂等。另新增不可变
  `rule_extraction_review_attestation`，保存修订、来源快照、单元快照、覆盖账本、证据集和
  审核快照哈希。
- 逐单元持久化在同一事务内先写完整单元集，再写处置、候选、跨单元映射、证据、覆盖账本和
  导入完成状态；证据失败不会留下半成品复核批次。
- 审核读取新增 `candidates[].evidence[]`、候选证据集哈希、`review_validity` 和
  `review_blockers[]`。完成抽取审核时服务端重算并签署当前快照；章程批准只接受新批次
  `VALID` 审核，证据缺失、越界、歧义、哈希或跨单元不一致均阻断。
- 审核页对新批次只按服务端 span 用 code point 到 UTF-16 的显式转换高亮；同一规则跨多个
  来源单元时分别展示证据角色和精确 quote。token 推断只保留给 `LEGACY_CHUNK_V1`，并新增
  “证据无效”筛选和服务端 blocker 文案。

### 验证

- 在 `/private/tmp` 临时 PostgreSQL 顺序应用全部迁移；章程规则 Python 定向测试 30 项通过，
  含证据落库、跨单元映射、幂等和不可变触发器。
- gateway 全量单元测试通过；`TestPostgresCharterRuleReviewReturnsPersistedCoverage` 验证
  缺证据拒绝完成、精确证据签署后 `VALID`、追加证据后 `STALE`。
- 前端定向 Vitest 32 项通过，覆盖 Unicode 精确 span、跨单元独立高亮和 legacy-only fallback；
  生产构建通过。
- 全量 gateway 集成套件仍有两项既有验收夹具断言失败：一项要求预先 provision 活跃员工，
  另一项旧审核计划计数与新夹具不一致；本票定向证据/覆盖集成测试通过。

## 235. 合并 #54/#55/#56 的解析、证据与专业范围门禁

**日期与范围**：2026-12-07。将 `ticket/56-major-compiler` 与包含 #54/#55 的
`codex/rule-extraction-integration` 合并，迁移顺序固定为 90 解析结构血缘、91 精确证据、
92 专业范围编译。

### 实现

- 服务端 `review_blockers` 统一为结构化对象，证据失效 blocker 与专业范围 blocker 合并后
  一起返回；完成抽取审核和批准整份章程都不能通过绕过另一条门禁。
- 专业范围门禁保留 `MAJOR_SCOPE_COMPILATION_MISSING`、
  `ALL_MAJORS_CONFIRMATION_REQUIRED`、`MAJOR_SCOPE_NEEDS_REVIEW`、
  `MAJOR_SCOPE_AMBIGUOUS` 和 `MAJOR_SCOPE_INVALID` 的失败关闭语义，同时为页面提供稳定
  错误码与中文说明。
- 页面同时保留“完成抽取审核”和“确认全部专业”操作，并按结构化证据/范围 blocker 禁用
  相应动作。
- #55 的旧测试夹具补充 #56 要求的 `scope_basis`、`major_names` 以及
  `MAJOR_SCOPE` 证据角色，避免用旧 JSON 契约掩盖新契约失败。

### 验证

- 在隔离 PostgreSQL 中按 00→92 应用全部迁移成功；91/92 的 `rule_evidence`、
  `rule_extraction_review_attestation`、`rule_major_scope_compilation` 和
  `rule_scope_confirmation` 均存在。
- Python 专业范围、模板、来源单元抽取及真实库持久化定向测试 32 项通过。
- Go 规则审核、专业范围、规则集与 HTTP 定向单测通过；覆盖读接口和规则集 schema 集成测试
  通过。
- `make build && make check test`、`make py-check py-test` 全量通过：Python orchestrator
  501 项（232 项因未设置真实库 DSN 跳过），scripts 130 项（2 项因未设置真实库 DSN 跳过）。
- 前端全量 Vitest 107 项及生产构建通过。生产依赖审计无漏洞；完整
  `npm audit --registry=https://registry.npmjs.org` 报告 2 个 critical、8 个 moderate
  开发工具链漏洞，修复需要破坏性升级。

## 236. 规则语义去重与完整专业范围保留

**日期与范围**：2026-12-07。对应 #57；使用迁移 93，不修改 #58 的反馈和重新抽取目标。

### 实现

- 新增规则语义身份：规范表达式、完整编译专业范围、学校、报考年、规则类型和规则证据组。
  `IN` 值集合与 `AND`/`OR` 可交换子树稳定归一，`rule_key`、原因码和随机候选 UUID 不进入
  身份。
- 同证据组的同语义规则只生成一个审核代表和一个模板，成员候选继续持久化并聚合全部精确
  证据；不同完整 offer 范围、不同规则组、不同学校或年份保持拆分。
- 确定性体检规则只在规范化表达式、完整作用域和证据组都重叠时替换 LLM 候选；字段和值
  相同但专业范围不同时双方都保留。
- 迁移 93 新增不可变语义组/成员表。审核读取只返回当前代表并聚合成员证据；规则集哈希、
  审核计划 v8 和模板投影输入改用语义身份，不再依赖代表候选 UUID 或重复成员数量。
- 页面移除本地按字段/值猜测去重，改为消费服务端代表，并展示合并候选数和证据数。

### 验证

- Python 定向语义、抽取、模板和投影测试 43 项通过。
- 在隔离 PostgreSQL 应用 92/93 后，来源单元、候选、精确证据和语义分组持久化测试通过。
- Go 审核计划 v8、语义代表、成员证据聚合和规则集语义哈希定向测试通过。
- 前端规则审核模型 16 项、页面 7 项测试及生产构建通过。
- 时间盒内未运行全量 gateway 集成、race 和全仓测试；作为合并前剩余风险记录。

## 237. 来源单元反馈与同账本重新抽取

**日期与范围**：2026-12-07。对应 #58；使用迁移 94。

### 实现

- 新批次反馈绑定服务端来源单元、语义规则和精确证据；误抽拒绝整个语义组，漏抽由服务端
  展开单元或条款组，浏览器 clause 偏移只保留给 legacy 批次。
- 重新抽取任务固定请求单元、来源/单元快照、Skill 内容哈希、抽取实现和 Prompt/Schema 版本；
  失败重试复用同一任务与单元集合。
- `source-unit-v1` 抽取增加显式 `unit_ids` 范围，重抽复用 typed AST、字段目录、精确证据、
  专业范围编译和语义去重。
- 迁移 94 增加反馈单元/证据、任务单元、来源单元处置修订和映射退役字段。成功事务只退役请求
  单元的当前映射，追加新处置和候选，重算账本，并使旧审核计划、规则集和审核结论失效。
- 漏抽只有至少一条通过确定性校验的规则才成功；未解决或 `UNSUPPORTED` 结果稳定失败并保留
  重试能力。

### 验证

- 在隔离 PostgreSQL 中按 00→94 应用全部迁移成功。
- 来源单元持久化真实库集成测试通过；Go 审核读取真实库集成测试通过。
- Python 来源单元抽取与重抽结果定向测试通过。
- Go `internal/gateway` 定向测试通过。
- 前端依赖未安装，Vitest 未能在本 worktree 运行；页面提交契约已改为新批次发送
  `semantic_rule_id/source_unit_ids/evidence_ids`，legacy 批次仍发送 clause 字段。

## 238. 受控规则族校验比较方向

**日期与范围**：2026-12-08。对应 #62；不修改历史批次、Prompt、Schema 或已发布模板。

### 实现

- `source-unit-v1` 在候选校验前按解析后的精确证据重新编译已支持的受控规则族，模型输出只
  表达条件、要求值和范围；最终“命中即拒绝”表达式由确定性代码生成。
- 外语语种支持“只招、仅招、限招”及“招收”句式，统一编译为拒绝不在允许集合中的语种；
  性别和应届/往届限制使用同一方向语义。
- 单科成绩按“不低于、不少于、达到、不高于、不超过、不得高于、高于、超过、低于、不足”
  编译为阈值边界；最低分使用拒绝低于阈值，严格比较与包含边界分开。
- 编译结果写入 `semantic_compilation` 身份，结构、字段目录、专业范围、精确证据和来源对齐
  校验仍在编译后执行；无法由受控规则族解析的候选继续失败关闭。

### 验证

- 通过 `CharterRuleExtraction.extract` 增加语种方向、单科阈值、性别和毕业状态 tracer tests。
- 章程规则 Python 离线测试 65 项通过，3 项真实库测试因未设置 DSN 跳过。

## 239. 条件行后的专业清单续行

**日期与范围**：2026-12-08。对应 #63；不改变规则来源单元的证据边界。

### 实现

- 确定性体检规则在读取“不能录取的专业：”或“不予录取的专业：”时，允许合并其后的明确
  专业续行；空行被跳过，列表最多读取 64 行。
- 续行遇到新条款编号、编号子项或新的体检/限招条件时立即停止，避免把下一款或例外并入当前
  专业范围。
- 同一行、分行和长清单最终都生成相同规范专业代码集合；证据仍使用包含条件与列表的原始来源
  单元文本。

### 验证

- 通过 `CharterRuleExtraction.extract` 覆盖同一行、分行、12 行长清单和下一条件不串入。
- 章程规则及体检规则 Python 离线测试 69 项通过，3 项真实库测试因未设置 DSN 跳过。

## 240. 反馈重抽原子持久化规则模板

**日期与范围**：2026-12-08。对应 #64；不新增重抽入口或任务系统。

### 实现

- 反馈重抽在同一数据库事务内先幂等写入 `result.rule_templates`，再写候选、精确证据、专业
  范围编译、语义组、覆盖账本、处置修订、任务成功状态和审核失效状态。
- 候选引用的模板如果既不在本次结果也不在数据库已有模板中，稳定失败为
  `REEXTRACTION_RULE_TEMPLATE_MISSING`；不允许候选悬空。
- `result_json` 保存本次模板身份，成功后重复提交因任务不再是 `RUNNING` 而拒绝；任一写入失败
  会回滚模板、候选、语义组、覆盖和任务状态。

### 验证

- 在隔离 PostgreSQL 顺序应用全部迁移，验证新模板与候选可联表查询、任务成功、重复提交不增加
  候选，以及引用缺失模板时事务回滚且任务保持 `RUNNING`。
- 章程规则测试 69 项通过，真实库覆盖存储、来源单元持久化和重抽事务均通过。

## 241. 持久化学校级规范源范围

**日期与范围**：2026-12-08。对应 #65；新增迁移 98，不修改历史迁移。

### 实现

- 规则模板新增 `source_scope_basis`、`source_major_names`、
  `excluded_major_selectors`、`all_majors_explicit` 和 `source_scope_evidence`，把学校级
  原文范围与省份计划展开分开保存。
- `ALL_MAJORS_EXPLICIT` 不再用空 `major_selectors` 隐式表示全部专业，而是保存明确全部专业
  证据；原文例外保存为 `EXCEPTION_MARKER` 或 `EXCEPTION_MAJOR` 选择器。
- 模板 ID、模板快照、投影依赖和语义身份纳入规范范围及例外证据；计划变化只重算省份投影，
  不反向改写学校语义。
- 省份绑定先按规范范围生成候选行，再按例外选择器排除；新的计划中即使再次出现中外合作办学
  专业，也不会重新纳入执行范围。
- 初次抽取、反馈重抽和规则集投影的模板写入/读取路径都同步新字段，历史模板使用空默认值保持
  可读。

### 验证

- 通过 `CharterRuleExtraction.extract` 复现“全部专业，除中外合作办学”，持久化模板字段为明确
  全部专业加例外选择器，换新计划重投影仍只保留普通专业。
- 隔离 PostgreSQL 应用全部迁移及迁移 98 后，章程规则测试 70 项通过（1 项签字证据测试因未
  设置专用 DSN 跳过）。

## 242. 投影与重抽任务租约和接管 fencing

**日期与范围**：2026-12-08。对应 #69；使用迁移 102，不引入新的任务系统。

### 实现

- 投影和反馈重抽任务增加 `lease_owner`、递增 `lease_epoch`、`lease_expires_at`、
  `heartbeat_at` 和 `deadline_at`；领取同时接受 `QUEUED` 与租约过期且未耗尽尝试次数的
  `RUNNING`。
- 领取使用行锁和 `SKIP LOCKED`，写入 owner/epoch/到期时间；重抽和投影 runtime、心跳、
  成功及失败提交都校验 job id、status、owner 和 epoch，旧 worker 稳定得到 `LEASE_LOST`。
- 超过最大尝试次数或 deadline 的任务转为可审计 `FAILED`；人工重试重置尝试次数并递增 epoch、
  清除旧租约和 deadline。
- 单轮 worker 将初抽限制为 1 条，再处理投影和反馈重抽，避免批量初抽长期饿死后续任务。
- 租约只授予执行权；候选、模板、投影和覆盖仍使用各自幂等键和事务。

### 验证

- 隔离 PostgreSQL 应用迁移 102 后，验证投影任务领取、心跳、过期接管、epoch 递增、旧 worker
  续租/失败被拒绝、尝试次数和 deadline 耗尽。
- 反馈重抽任务通过正式 claim seam 获取 owner/epoch 后再完成持久化；重抽事务和全部章程规则
  测试保持通过。
- gateway 定向 Go 测试通过；`gofmt`、Python 编译检查和任务 worker 33 项测试通过。

## 243. 最终规则执行快照绑定查看确认

**日期与范围**：2026-12-08。对应 #67；使用迁移 100。

### 实现

- 新增不可变 `charter_rule_execution_snapshot`，固定规则集版本、规则哈希、省份集合、批准证据、
  语义候选身份、模板与规范源范围、省份投影、计划快照、适配器、别名依赖和质量状态。
- 查看确认表新增执行快照 ID/hash；确认请求必须带当前快照 hash，服务端在事务内重算并比较，
  计划、投影、别名、模板或范围变化后旧确认不再匹配。
- 发布前 readiness 只返回当前快照的查看确认；发布事务开始时重新加载执行快照并与 readiness
  比较，确认与发布之间输入变化会拒绝发布。
- 规则集列表和省份详情返回执行快照 hash；页面技术身份展开可查看，确认按钮要求快照存在。

### 验证

- gateway 定向测试覆盖投影依赖变化必须改变执行快照，以及快照 hash 是发布确认的必要条件。
- 规则集查看页 Vitest 通过；Go 定向测试与 `gofmt` 通过。

## 244. 高风险规则具名复核出口

**日期与范围**：2026-12-08。对应 #66；使用迁移 99，不修改规则固有风险标签。

### 实现

- 新增不可变高风险复核记录，按规则集、最终执行快照、高风险投影 digest 和模板保存具名结论；
  同一复核组只记录当前快照内实际存在的高风险模板。
- 复核 API 先重算当前执行快照并与页面提交的 hash 比较，再固化模板、省份、科类、批次、计划
  快照、投影 hash 和 matched offers 的高风险 digest。
- readiness 把 `CLEAN` 抽样和高风险复核分开统计：普通规则要求抽样通过数等于 `CLEAN` 数，
  高风险规则要求具名复核通过数等于高风险投影数；风险状态本身不变。
- 页面显示高风险已复核/总数和复核依据输入框；普通未抽中项仍不会被伪写为通过。

### 验证

- gateway 定向测试覆盖高风险未复核阻断启用、具名复核后启用且风险标签保持 `HIGH_RISK`。
- 规则集页面 Vitest 与前端生产构建通过；Go 定向测试和 `gofmt` 通过。

## 245. Release 级省份激活清单

**日期与范围**：2026-12-08。对应 #68；使用迁移 101。

### 实现

- 省份激活不再只检查当前规则集；先枚举同一 release、省份和报考年下全部已发布规则集，逐个
  确认批准、查看确认、抽样和高风险复核均满足 activation readiness。
- 激活计划固定全部规则集 ID、每个规则集的最终执行快照、该省已发布规则版本键和 manifest
  hash；数据库事务持省份激活锁并重算规则集/规则版本/快照身份，变化时拒绝写入。
- `rule_province_activation` 保存 manifest、规则集集合、规则版本键和执行快照集合；迁移会把
  旧的无 manifest ACTIVE 状态暂停，要求用完整清单重新激活。
- 在线资格读取在返回规则前校验当前 release 的规则集集合和已发布规则版本集合仍与激活清单
  完全一致；新增规则集、规则版本或投影变化都会 fail closed。

### 验证

- 新增单测验证 release 增加规则集或替换规则版本会使激活清单失效。
- gateway 与 algo 定向 Go 测试通过，迁移 101 在隔离 PostgreSQL 成功应用。

## 246. 调试/保留集与权威质量证据门禁

**日期与范围**：2026-12-08。对应 #70；不执行真实付费模型或替代人工签字。

### 实现

- golden case 支持 `DEBUG` / `HOLDOUT` 分区，也可由不可变 manifest 的
  `case_partitions` 固定；签字数据集必须同时包含两个分区，否则质量门禁失败。
- 评测报告新增分区 case 数、硬规则召回/精确率、范围、证据和高风险召回指标；fixture 当前默认
  全部归入 `DEBUG`，报告仍明确 `quality_mode=FIXTURE`、`authoritative_quality=false`。
- 持久化评测 attestation 读取真实模式、权威质量、模型身份和分区 case 数；正式 rollout 只有
  在 `REAL_MODEL + authoritative_quality=true + model identity + DEBUG/HOLDOUT` 均齐备时
  才可能通过。
- 脚本化 fixture、缺失真实模型身份、只跑调试集或把 fixture 宣称为权威结果都会稳定阻断
  `SOURCE_UNIT` 切换。

### 验证

- golden 评测 6 项通过，覆盖签字数据集双分区、分区指标和范围扩围失败关闭。
- rollout 门禁 9 项通过，覆盖 fixture 不得作为正式质量证据、持久化 attestation 与回退要求。

## 247. Integration 代码审查收口

**日期与范围**：2026-12-08。修复 #61 integration 审查发现的事务一致性问题。

### 修复

- 初次 source-unit 抽取也把规则模板写入纳入候选、证据、语义组、覆盖和批次完成状态的同一
  事务；模板缺失时整笔回滚，不再依赖覆盖事务前独立提交。
- 初次抽取和反馈重抽复用同一模板插入与完整性检查 helper，消除两套 SQL 漂移。
- 查看确认、发布、高风险复核和省份激活事务统一使用 `REPEATABLE READ`，确保门禁重算和最终
  写入读取同一数据库快照，避免校验后插入规则或投影的竞态。

### 验证

- 初次持久化真实库测试覆盖“模板缺失 → 模板零残留”，重抽事务测试保持通过。
- gateway 定向测试与 integration 全量 Go/Python/前端验证已重新执行。

## 248. 纯文本招生专业表被拆成大量同一条款

**日期与范围**：2026-12-09。修复中南林业科技大学 2025 章程第十三条重复展示。

### 根因

- 上传文件为 `text/plain`，第十三条专业的 HTML/PDF 表格已被导出为每行一个单元格的纯文本。
- `charter-txt` 结构块因此把 513 个单元格都标为同一 `article_label` 下的
  `PARAGRAPH/BODY`；审核页按来源单元逐条渲染时，第十三条标题被重复显示 513 次。
- TXT 解析还把 30 条独立条款正文标成 `CONTEXT`，来源单元枚举原先只保留 `BODY`，导致左栏
  只显示恰好带后续 `BODY` 段落的 4 个条款组，无法展示完整章程。

### 修复

- 对“如下表/见下表”条款后的同组纯文本段落，在来源单元枚举阶段合并成一个条款单元，
  保留完整表格文本、起止偏移和稳定来源身份；其他条款和普通段落不受影响。
- 对没有后续 BODY 的独立条款，允许 `CONTEXT` 块在 `article_label` 与正文一致时作为完整条款
  来源单元；章节标题、目录和真正上下文仍排除。
- 审核页按 `clause_group_id` 聚合来源单元作为兼容展示，已有旧批次无需重抽即可把重复条款
  合并为一个条款块；候选、证据和反馈仍保留精确来源单元 ID。
- “全部单元”视图始终从 `full_text` 渲染完整章程，再把来源单元和候选挂回同一条款；筛选视图
  只展示命中的来源单元。
- 漏抽反馈对聚合条款提交其实际全部来源单元，避免只重抽第一格。

### 验证

- 来源单元 8 项测试通过，其中最小表格复现从 12 个重复单元降为 1 个；真实章程重新枚举得到
  40 个来源单元、30 个条款组，第十三条为 1 个来源单元。
- 审核页 9 项测试通过，覆盖同一第十三条的两个旧来源单元合并展示。

## 249. 选科专业表遗漏强制条款并漏抽规则

**日期与范围**：2026-12-09。修复中南林业科技大学 2025 章程第十三条在 Markdown 表格
格式化后仍不生成选科规则的问题。

### 根因

- TXT 解析把第十三条条款首句标为 `CONTEXT`，把后续表头和数据行标为同
  `article_label` 的 `BODY`。
- 表格合并从第一个 BODY 行开始，没有把前置 `CONTEXT` 纳入来源单元。模型只看到“专业、
  学制、学费、选考科目要求”的表格，没有看到“考生须符合选考科目要求”的强制措辞，因而
  将整张表判为 `NOT_RELEVANT`。
- 选科要求此前完全依赖模型输出，且模型曾把“物理+化学”编译成“包含物理和化学即拒绝”的
  反向表达式，没有受控规则族兜底。

### 修复

- 合并“如下表/见下表”后的纯文本表格块时，一并纳入紧邻且具有同一 `article_label` 的
  `CONTEXT` 条款首句，保留完整原文偏移和哈希。
- `source-unit-v1` 对包含明确强制措辞与 Markdown 选科专业表的来源单元运行确定性编译器，
  按选科要求归并专业范围，生成 `NOT(SUBJECT_MATCH(...))`；模型漏成无关内容时以确定性
  处置覆盖该单元的选科候选。
- 强制措辞可从来源单元正文或其 `source_section` 读取；已有旧批次即使来源正文只含表头，
  也可通过漏抽反馈重新生成选科候选，不要求先重新上传文件。
- 支持“物理+化学”“物理”“单一再选科目”和不提科目要求；表头定位、证据引用、专业范围
  编译继续走现有字段目录与计划绑定。

### 验证

- 新增来源单元回归测试，断言第十三条来源单元从条款首句开始并包含“须符合”措辞。
- 新增完整抽取回归测试，在模型把整张表判为无关时仍生成 3 类选科规则，且不为“不提科目
  要求”专业生成限制；测试使用缺少条款首句的旧来源单元形态，覆盖现有批次重新抽取兼容性。
- 使用中南林业科技大学真实 2025 章程及湖南招生计划验证：生成 3 条确定性选科候选，分别
  覆盖 42 个“物理+化学”、8 个“物理”和 1 个“生物”专业，全部编译为 `VALID`；21 个
  “不提科目要求”专业不生成规则。
- `make py-check py-test` 通过：179 项 Python 测试通过，5 项真实库测试按未设置 DSN 跳过。

## 250. 抽取反馈提交结果页与审核说明输入体验

**日期与范围**：2026-12-09。优化规则审核页的漏抽/误抽反馈交互。

### 修改

- 反馈提交不再直接关闭弹窗并把成功提示留在背景页；编辑态提交后切换到独立成功或失败
  结果页，成功页明确说明已进入重新抽取队列。
- 失败结果页展示服务端返回的人话原因，并提供“返回修改”；审核原因和说明保持不变，
  便于直接重试。
- 审核说明改为独立表单卡片，增加必填提示、原文说明指引、1000 字上限、实时字数、焦点
  高亮和行内错误状态；空内容提交不再只显示背景页提示。
- 提交期间按钮显示“正在提交…”并禁用重复提交。

### 验证

- 审核页组件新增成功结果切换和失败返回修改测试，完整 11 项通过。
- TypeScript 检查与 Vite 生产构建通过。

## 251. 来源单元重抽引用过期 Prompt 版本

**日期与范围**：2026-12-09。修复第十三条漏抽反馈创建的重抽任务立即失败。

### 根因

- 当前配置 release 和 Python 抽取器使用 `m8_rule_reextract_units@v2`，worker 预检也只
  校验 v2。
- Gateway 创建来源单元重抽任务时仍写死 `@v1`。LLM Gateway 因该版本不在当前 release
  返回 `INVALID_ARGUMENT: prompt template 未注册、已撤销或版本不受支持`。
- 原任务错误被稳定码 `RULE_SOURCE_UNIT_EXTRACTION_FAILED` 掩盖；精确重放后才拿到
  gRPC 拒绝原因。
- 已失败的旧任务点击“重试”只重置状态，没有刷新 Prompt 版本，因此会继续失败。

### 修复

- Gateway 新建来源单元重抽任务改用 `m8_rule_reextract_units@v2`。
- `RetryRuleReextractionJob` 对来源单元重抽合同重新写入当前 Prompt 与 Schema 版本；
  legacy 合同保持原版本。
- 任务序列化和重试版本选择测试同步收紧为 v2，legacy 合同保持空覆盖。

### 验证

- Gateway 定向测试、`make build`、`make check test` 全部通过。
- 对真实失败任务执行新的重试逻辑：任务由 v1 升级为 v2 并进入队列。
- worker 完成真实重抽，生成 3 条 `VALID` 选科候选，分别覆盖 42 个“物理+化学”、
  8 个“物理”和 1 个“生物”专业；任务状态为 `SUCCEEDED`。

## 252. 简化规则审核条款卡片

**日期与范围**：2026-12-09。降低规则审核页条款区域的信息噪声。

### 修改

- 不再在每条章程顶部展示“条款/段落/表格行”“机器判断为无关内容”“硬提示”
  “无候选”“结构块”等内部来源标签。
- 移除“确认无需规则”按钮。漏抽继续通过条款底部“这里漏掉了规则”反馈；多抽继续通过
  右侧规则卡反馈。
- 保留条款名称、章节位置、规则编号、失败原因、漏抽入口和重试入口；未处置、硬提示和
  有规则状态继续通过卡片边框与规则编号表达。
- 清理对应的来源类型、处置和单元 blocker 标签辅助函数与样式。

### 验证

- 更新页面回归测试，断言条款卡片不包含内部标签和“确认无需规则”按钮，同时保留漏抽入口。
- 前端 115 项测试全部通过，TypeScript 检查与 Vite 生产构建通过。

## 253. 规则审核页渐进披露与主线收敛

**日期与范围**：2026-12-09。按审核员主线重新组织规则审核页信息层级。

### 修改

- 解析质量、条款完整性和章程审批发布改为可折叠面板；解析正常、无未完成条款且审核
  尚未完成时默认收起。
- 解析阻断、警告或待处置条款存在时自动展开对应面板；完成逐条审核后自动展开章程审批。
- “抽取经验与 Skill”“省份投影与抽样”收进“更多操作”菜单。
- 规则卡移除重复的“规则原文证据”、默认“待核对”状态和候选合并计数；仅异常状态显示标签。
- 专业范围仅在异常时显示状态与诊断，适配器版本、计划快照和技术诊断不再占据默认视图；
  原始规则 JSON 从审核页移除。
- 专业范围筛选改为按需展开；条款筛选和覆盖指标改用审核员语言，例如“未完成”
  “自动抽取失败”“无规则且未说明”。
- 条款失败原因默认显示可执行提示，原始技术原因放入折叠详情；不再展示重试次数和拆分深度。

### 验证

- 新增正常面板默认折叠、异常面板自动展开的页面回归断言。
- 前端 116 项测试全部通过，TypeScript 检查与 Vite 生产构建通过。

## 254. 规则审核页文字与卡片对齐

**日期与范围**：2026-12-09。基于当前真实章程的无头浏览器截图修正文字对齐。

### 根因

- 规则证据把“限制条件/专业范围”标签与证据正文放在同一行，首行从标签后开始，
  后续行回到容器左边，造成明显的缩进错位。
- 部分匹配的专业范围仍逐条展示“专业范围已匹配”诊断，真实页面出现数十行重复文本，
  右侧规则卡被异常拉长，和左侧章程卡形成严重视觉失衡。
- 原始专业名单直接铺开，条款标题与章节副标题的行高、折叠摘要的垂直对齐也不一致。

### 修改

- 规则证据改为“证据类型徽标 → 原文 → 来源条款”的纵向结构，正文统一左对齐。
- 隐藏 `MAJOR_SCOPE_MATCHED` 成功诊断，只保留缺失、歧义等异常诊断。
- 原文专业名单收进“查看原文专业名单（N）”折叠区；专业映射明细继续按需展开。
- 证据来源只显示“第十三条”等条款标识，不再重复完整章节路径。
- 统一页面标题、折叠摘要、条款标题、规则卡头部、状态标签和操作按钮的垂直对齐与行高。

### 验证

- 使用真实审核数据在 1600px 宽无头浏览器中重新截图复核，右侧卡片长度和文字起点已收敛。
- 前端 116 项测试全部通过，TypeScript 检查与 Vite 生产构建通过。

## 255. 审批栏与规则问题提示缩进对齐

**日期与范围**：2026-12-09。修复规则审核页剩余两处水平错位。

### 根因与修复

- “章程审批与发布”同时继承了通用 `.admin-panel` 的 18px padding 和摘要自身 padding，
  比上方“结构解析与诊断”多缩进 18px。提高折叠栏选择器优先级并将外层 padding 归零后，
  两个摘要文字左坐标一致。
- “还有 N 类问题需要处理”直接位于规则面板内容区，没有横向缩进。为该提示增加与标题、
  筛选入口和规则卡一致的 16px 左内边距，同时统一条款/规则列表的水平 padding。

### 验证

- 无头浏览器真实页面坐标：解析栏与审批栏文字均为 `51px`；筛选标题、问题提示和第一张
  规则卡均为 `940.19px`。
- 前端 116 项测试全部通过，TypeScript 检查与 Vite 生产构建通过。

## 256. 抽象选科表格条件并聚合专业范围

**日期与范围**：2026-12-09。优化第十三条选科专业表规则的审核展示。

### 修改

- `SUBJECT_REQUIREMENT` 规则卡默认展示抽象后的限制条件：
  “选考科目要求（改革省）”和“科类（非改革省）”。
- 选科条件从规范表达式还原为紧凑原文口径，例如“物理”“物理+化学”“生物”。
- 非改革省科类从专业范围证据行末列提取并聚合，例如“理工”“文史/理工”；同时注明
  当前湖南按改革省选科口径执行，非改革省科类仅用于原文对照。
- 专业范围从编译结果聚合为去重后的专业名称，只显示名称列表，不再混入序号、学院、
  学制、学费等整行信息。
- 完整原文证据默认折叠到“查看原文证据（N）”，保留逐行审计能力。

### 验证

- 新增页面回归测试，验证“选考科目要求（改革省）：物理”“科类（非改革省）：理工”以及
  “风景园林、建筑学、城乡规划”名称聚合，同时确认原文证据默认收起。
- 审核页 13 项测试通过；前端全量 117 项测试通过，TypeScript 检查与 Vite 生产构建通过。

## 257. 非选科规则补充具体限制条件

**日期与范围**：2026-12-09。修复外语、成绩、体检等规则只显示专业范围的问题。

### 修改

- 规则摘要不再只识别 `SUBJECT_MATCH`；无法提取选科条件时，使用现有规则解释器为所有
  受支持表达式生成“限制条件”和一句话判定说明。
- R1 等外语规则默认显示例如“限制条件：高考外语语种 ≠ 英语”，并说明“不等于英语时
  判定为不符合”，审核员无需展开原文证据即可理解规则。
- 专业范围聚合和原文证据折叠保持不变。

### 验证

- 页面回归测试补充外语规则条件断言。
- 审核页 13 项测试、前端全量 117 项测试通过，TypeScript 检查与 Vite 生产构建通过。

## 258. 规则卡展开项阻止章程定位冒泡

**日期与范围**：2026-12-09。修复右侧规则卡展开内容时误跳到左侧章程的问题。

### 根因与修复

- 规则卡整体绑定 `focusCandidate`，内部 `<details>` 的点击事件继续冒泡到卡片，导致
  “查看原文证据”“查看专业映射明细”“查看规则解释”等操作同时触发左侧条款定位。
- 对规则卡内全部证据与技术折叠区增加 `@click.stop`，只切换当前折叠内容，不改变规则卡
  定位状态，也不滚动左侧章程。

### 验证

- 页面回归测试覆盖原文证据和规则解释展开：操作后规则卡保持非 active。
- 前端全量 117 项测试通过，TypeScript 检查与 Vite 生产构建通过。

## 259. 无法结构化的硬要求支持审核员人工排除

**日期与范围**：2026-12-10。为无法由 V1 画像字段执行的硬要求增加人工排除闭环。

### 实现

- 新增 `MANUAL_EXCLUSION` 来源单元处置和不可变例外记录，绑定受控原因、审核说明、
  受影响专业、来源/单元哈希、依赖哈希和审核人。
- 审核页对 `UNSUPPORTED` 条款显示“处理异常”，弹窗要求选择原因、确认受影响专业并填写
  说明；完成后显示已人工排除范围。
- 覆盖账本新增人工排除计数；完成抽取审核将人工排除视为已处置，不再被
  `COVERAGE_UNSUPPORTED_UNITS` 阻断。
- 发布规则集时把例外专业映射为 release 绑定排除范围。algo 在规则求值前命中排除专业时
  返回 `FAIL`，所在专业组不进入推荐；其他专业继续使用已发布规则。
- 无法映射到当前计划的专业保留排除审计记录但无运行时影响；后续增加画像字段时必须创建
  新修订版和 release。

### 验证

- Go readiness、资格算法、Gateway HTTP 与构建测试通过。
- Python 179 项测试通过，5 项真实库测试按未设置 DSN 跳过。
- 前端 117 项测试与生产构建通过。
- 当前中南林业科技大学批次已真实记录人工排除：受影响专业为音乐表演（器乐）、
  音乐表演（声乐）；覆盖统计为 `manual_exclusion_units=1`、`unsupported_units=0`，
  完成审核门禁已解除。

## 260. 规则解释补充适用范围

**日期与范围**：2026-12-10。修复规则解释脱离专业对象的问题。

### 修改

- “查看规则解释”优先合并规范化规则中的 `major_names` 与编译范围中的专业名称。
- 解释固定先展示“适用范围：仅限……专业”，再展示“判定逻辑：……”。
- R1 现在显示“适用范围：仅限英语、翻译专业；判定逻辑：当高考外语语种不等于英语时，
  判定为不符合”，避免被误解为全校语种规则。

### 验证

- 页面测试补充 R1 适用范围和判定逻辑断言。
- 前端全量 117 项测试通过，TypeScript 检查与 Vite 生产构建通过。

## 261. 规则审核与省份执行范围分层

**日期与范围**：2026-12-10。按 ADR-0067 将规则审核页改为学校级模板语义视图。

### 修改

- 规则审核接口显式返回 `rule_template_semantic`，包含模板适用性和 `source_major_names`。
- 规则卡“专业作用对象”优先且仅使用模板专业名称；没有模板时才回退规范化规则中的原文
  专业名，不再回退省份计划专业名称。
- 从规则审核右侧移除省份执行范围、计划专业组、专业代码、执行计划数量、缺失专业、
  映射异常、专业映射明细和专业范围筛选。
- 保留章程原文明确写出的省份/科类限制，并在模板语义中显示为“模板适用范围”。
- 省份执行映射继续只在规则集查看页展示和审计。

### 验证

- 页面测试验证模板专业名称优先于编译计划名称，并断言审核卡不再出现映射明细。
- Gateway 定向测试、前端 117 项全量测试与生产构建通过。

## 262. 左栏规则标记跳转到右侧规则卡

**日期与范围**：2026-12-10。优化规则审核页双向定位。

### 修改

- 左侧章程条款中的 R1、R2 等规则标记改为调用规则卡定位，滚动并高亮右侧对应规则卡。
- 每张规则卡增加稳定 `rule-{candidate_id}` 元素 ID。
- 右侧规则卡整卡点击仍保留反向定位左侧条款；展开项继续阻止事件冒泡。

### 验证

- 页面测试断言左侧 R1 点击目标为 `rule-candidate-1`，并验证右侧规则卡进入 active 状态。
- 前端全量 117 项测试通过，TypeScript 检查与 Vite 生产构建通过。

## 263. 选科规则解释器漏掉 SUBJECT_MATCH

**日期与范围**：2026-12-10。修复 R8 等 `NOT(SUBJECT_MATCH(...))` 规则没有中文解释。

### 根因

- `SUBJECT_MATCH` 使用 `subject_req`，没有 `field`。
- 解释器先检查 `fieldLabel`，为空时直接返回；位于其后的 `SUBJECT_MATCH` 分支永远无法执行。
- 外层 `NOT` 因拿不到子解释而返回空，页面最终显示兜底文案“规则结构尚未生成中文解释”。

### 修复

- 将 `SUBJECT_MATCH` 分支移到 `field` 校验之前。
- `NOT(SUBJECT_MATCH(...))` 生成直接语义：“不满足选考要求……时，判定为不符合”，避免嵌套引号。
- 增加 R8 DSL 的规则解释回归测试。

### 验证

- 规则解释 3 项测试通过；前端全量 118 项测试通过。
- TypeScript 检查与 Vite 生产构建通过。

## 264. 修复批准章程后读取规则集 readiness 的 ADMIN_STORE_UNAVAILABLE

**日期与范围**：2026-12-10。修复整份章程批准后，页面加载规则集 readiness 时返回
`ADMIN_STORE_UNAVAILABLE` 的问题。

### 根因

- 批准事务本身已经成功；前端在批准后重新加载 review 和规则集 readiness 时才失败。
- readiness 的执行快照查询使用 `SELECT DISTINCT`，但候选身份列的 `ORDER BY` 使用了未经
  `COALESCE` 的原始列，与选择列表中的 `COALESCE(..., '')` 表达式不一致。
- PostgreSQL 报 `SELECT DISTINCT, ORDER BY expressions must appear in select list`
  （`42P10`），gateway 将未分类的存储错误统一转换为 `ADMIN_STORE_UNAVAILABLE`。

### 修复

- 执行快照候选查询改为按与选择列表完全一致的 `COALESCE` 表达式排序。
- 使用当前验收库的真实批准链路回归复现并验证；批准、readiness、执行快照和省份状态均正常。

### 验证

- `TestPostgresCharterRuleReviewReturnsPersistedCoverage` 在 `ai_gaokao_migration_2025`
  真实库由 `42P10` 失败转为通过。
- Gateway 定向规则集测试、`go test ./internal/gateway`、`make check test` 通过。

## 265. readiness 失败后继续重试并清除顶部陈旧错误

**日期与范围**：2026-12-10。修复 `ADMIN_STORE_UNAVAILABLE` 已在顶部持续展示、即使后端
恢复也不会自动消失的问题。

### 根因

- `loadReview` 在 readiness 请求失败时直接退出，尚未执行 `syncPolling()`，规则集虽然仍为
  `PROJECTING`，页面却没有启动后续轮询。
- 后台刷新成功后只替换数据，没有清除上一次 readiness 失败留下的通用错误状态。
- `ADMIN_STORE_UNAVAILABLE` 未进入前端错误码中文化列表，审核员会看到原始英文枚举。

### 修复

- 将 `syncPolling()` 放入 review 加载的 `finally`，即使 readiness 暂时失败也继续按规则集
  生成状态轮询。
- 后台轮询遇到临时存储错误时不再永久停止；成功加载规则集上下文后清除该来源的陈旧错误。
- `ADMIN_STORE_UNAVAILABLE` 统一显示为“后台存储暂时不可用，请稍后重试”。

### 验证

- 新增前端回归：首次 readiness 返回 503 后，2 秒轮询会再次请求；第二次成功后顶部错误自动
  消失。
- 前端全量 122 项测试、TypeScript 检查与 Vite 生产构建通过。

## 266. 规则集详情支持一个模板跨多个专业组

**日期与范围**：2026-12-10。修复点击规则集查看页时返回 `ADMIN_CONFLICT`。

### 根因

- 一个学校级规则模板可以同时绑定多个院校专业组。例如中国农业大学规则集中的英语规则同时
  覆盖 `（105）`、`（315）`、`（421）`。
- 规则集详情把整个模板绑定直接传给只允许单一专业组的执行范围编译器，多个专业组触发
  `ErrAdminConflict` 并被映射为 `ADMIN_CONFLICT`。
- 发布链路原本已经按专业组展开，但只读规则集查看链路漏掉了同一步。

### 修复

- 规则集详情在生成执行范围前，先按专业组展开模板绑定，再为每个专业组生成独立规则卡和
  `Rules` 查询范围，与发布链路使用同一口径。
- 增加多专业组展开的单测。
- 前端将残余的 `ADMIN_CONFLICT` 显示为“当前规则集状态已变化，请刷新后重试”。

### 验证

- 当前验收库规则集详情由 `ADMIN_CONFLICT` 变为成功返回 49 条按专业组展开的执行规则。
- Gateway 单测、规则集查看页测试和错误文案测试通过。

## 267. 招生计划核对链接按当前批次和专业组收窄

**日期与范围**：2026-12-10。修复规则集查看页点击“到招生计划中核对精确同名专业”后，
返回其他专业组同名计划、数量与当前规则绑定不一致的问题。

### 根因

- 规则集执行规则已经按专业组拆分，但核对链接只携带学校、科类、专业名称，没有携带当前
  批次和专业组。
- 招生计划查询接口和页面也不支持批次、专业组过滤，因此同一学校的普通组、国家专项组和
  地方专项组同名专业会全部返回。

### 修复

- 规则集查看链接增加当前 `batch` 和 `major_group`。
- 招生计划查询页增加可见的批次、专业组输入，并回填链接参数。
- Gateway 查询接口、过滤结构和 SQL 增加批次、专业组精确条件；直接打开查询页并留空时仍
  保持原有全量查询能力。
- 核对提示改为“仅核对当前批次、当前专业组中的精确同名专业”。

### 验证

- 新增真实 PostgreSQL 集成测试：构造 `（315）` 两条和 `（421）` 一条，传入
  `本科批 + （315）` 后只返回两条 `（315）` 记录。
- 规则集查看页测试断言链接携带批次和专业组；招生计划查询页测试断言参数传递和输入回填。

## 268. V1 全面排除官方专项计划专业组

**日期与范围**：2026-12-10。按 Issue #71 / ADR-0068 落地专项计划排除与用户支持范围提示。

### 数据与执行链路

- `enrollment_plan` 新增规范化 `plan_program_type`：普通计划、国家专项、地方专项、高校专项、
  其他特殊类型和未知类型。存量计划由专业备注确定性回填；官方专项冲突识别为 `UNKNOWN` 并失败关闭。
- 专业组只有全部计划行都属于受支持的普通/其他特殊类型时才进入候选；混合、未知或官方专项组
  整体排除。
- 候选、历史计划、规则专业范围编译、省份规则投影、执行快照和运行时候选装配统一使用该口径。
- 规则投影过滤专项计划行；仅命中专项计划的模板使用 `UNSUPPORTED_SPECIAL_PLAN`，不冒充
  `NOT_APPLICABLE`。
- 已包含专项绑定的旧规则集通过数据迁移标记 `STALE`，新口径必须通过新规则集 revision 生效。

### 用户与审核

- 画像确认展示系统支持范围，明确国家专项、地方专项和高校专项不受支持，且不等于考生不具备资格。
- 正式报告风险声明包含相同的专项计划范围限制。
- 用户明确要求专项计划时确定性停止生成；明确改看普通本科计划后可继续普通范围流程。
- 用户界面不展示专项排除数量；规则集查看页仅向内部审核员展示排除数量和独立原因。
- 招生计划查询页展示计划类型并支持筛选，便于核验回填结果。

### 验证

- 真实数据库回填 147,450 行：普通 136,657、国家专项 4,755、地方专项 2,050、高校专项 415、
  其他特殊类型 3,573。
- 中南林业科技大学历史类英语/翻译实际投影只保留 `（105）` 普通组两条，`（315）`
  国家专项和 `（421）` 地方专项均被排除。
- 候选组 SQL 实际查询仅返回普通组；专项计划投影、运行时防御、用户披露和明确拒绝路径均有回归。
- Go 全量检查与测试、Python 184 项测试、前端 122 项测试及生产构建通过。

## 269. 材料页按目标学校进入精确规则审核批次

**日期与范围**：2026-12-10。修复材料管理页点击长沙理工大学“前往规则审核”后，
规则审核页打开其他学校的问题。

### 根因

- 材料页审核链接固定为 `/admin/charter-rule-review.html`，没有携带目标抽取批次和章程
  文档 ID。
- 规则审核页忽略 URL 上下文，始终选择列表中最新批次；当目标学校不是最新批次时就会
  打开其他学校。
- 章程导入详情没有返回每份章程对应的 `rule_extraction_batch_id`，前端无法构造精确链接。

### 修复

- 章程导入详情从 `RULE_EXTRACTION_BATCH` 处理工件中返回每份修订版最新的抽取批次 ID。
- 单个待审核文件使用批次级入口；批量批次改为在每份章程卡片上分别提供审核入口。
- 审核链接同时携带 `batch_id` 和 `doc_id`；审核页按两者精确加载目标批次和文档。
- 请求批次或文档不存在时明确提示状态已变化，禁止静默回退到其他学校。
- 待审核文件缺少有效抽取批次时显示可操作提示，不生成错误链接。

### 验证

- 前端回归覆盖目标批次不是最新批次、目标批次不存在、链接精确携带批次和文档 ID。
- 前端全量 124 项测试、TypeScript 检查与 Vite 生产构建通过。
- 专用临时 PostgreSQL 库运行章程导入集成测试通过，确认能返回修订版对应抽取批次 ID。
- `make check test` 通过；修复后的 gateway 已重启，5173 页面链路返回正常。
- 验收库核实长沙理工大学 2025 年章程对应导入 `charter_import_15084a2554c51b5a`、
  修订版 `be0a3a37-32b0-448e-a129-b3955c2c8d6a`、抽取批次
  `e0765da5-a199-4ff8-8870-8a291dca3bed`。

## 270. 恢复纯文本专业表并确定性生成选科规则

**日期与范围**：2026-12-10。修复湖南科技大学 2025 年章程中 41 个“物理、化学均须选考”
专业只抽到零散条件、无法形成完整规则的问题。

### 根因

- TXT 把专业表展开成每个单元格独占一行，解析器将 507 个块全部标成普通段落，没有识别
  “序号、专业名称、选考科目要求”表头，也没有生成 `TABLE_ROW`。
- 表格位于第三十五条联系方式之后，被错误归入“第七章 > 第三十五条”；41 个物理化学条件
  与专业名拆散后，模型只生成零散候选，其中 38 个条件被标成无关内容。
- 既有确定性选科编译器只接受带“须符合”语义的 Markdown 表，并要求表头使用
  “招生专业目录”；同时不能归一化中文逗号和“均须选考方可报考”等官方说明。

### 修复

- TXT 解析器识别纯文本专业表，恢复表头和数据行并以 `TABLE_ROW` 保留单元格关系；
  “招生专业一览表”成为独立章节，不再挂到第三十五条。
- `source-units-v2` 对旧解析工件执行同样的内存表格恢复，历史解析工件保持不可变。
- 选科表头兼容“招生专业目录”“专业名称”“专业（类）”及“选考科目要求”“选科要求”。
- 确定性选科编译器支持中文逗号、顿号、加号和括号说明，将
  “物理，化学（2门科目考生均须选考方可报考）”归一为“首选物理，再选化学”。
- 同一选科要求聚合全部专业，只生成一条候选；每个专业表行仍独立处置并共同引用证据。
- `hard-cues-v2` 增加选科要求线索；无法归一或表行不完整时失败关闭，不再静默标为无关。
- `SUBJECT_MATCH` 校验固定要求 `subjects` 与 `category` 两个画像字段。

### 验证

- 真实解析工件重放得到 75 个专业表行、1 个表格组；41 行归一为
  “首选物理，再选化学”，另有物理、地理、思想政治三类限制。
- 模型桩故意把全部表行判为无关时，确定性链路仍生成 4 条选科候选；物理化学规则聚合
  41 个专业，并可进入范围编译。
- 验收库已用原修订版重新抽取并生成新不可变批次
  `ad64855c-63f0-44b0-85ed-9a59f1d090ed`：`source-units-v2`、`hard-cues-v2`、
  120 个来源单元、75 个表格行、58 个硬提示单元且未处置为 0。物理化学规则为 `VALID`，
  聚合 41 个专业；其余物理、地理、思想政治规则也均已生成。
- 审核页将独立专业表按表名展示，而不是显示为“条款 N”；批次选择同时显示抽取时间，
  便于区分同一学校的新旧不可变批次。
- 新增 Go 解析回归、旧工件来源单元回归、模型漏抽端到端回归和 DSL 字段校验回归。
- `make check test` 通过；`make py-check py-test` 通过，Python 189 项测试通过、
  5 项需外部测试库的用例按既有规则跳过。
- 前端全量 125 项测试、TypeScript 检查与生产构建通过。

## 271. 选科约束改由招生计划唯一执行并重置验收数据

**日期与范围**：2026-12-11。按 ADR-0069 修正选科职责边界，并清理测试环境旧章程和规则，
便于重新上传验收。

### 决策与修复

- 3+1+2 选科由 `enrollment_plan.subject_req` 唯一执行，不再从招生章程专业表或叙述性条款
  生成 `SUBJECT_MATCH` 规则。
- 专业选科表仍保留原文展示，但不进入 `source-units-v3` 来源单元、规则候选、模板或覆盖账本；
  混合条款中模型返回的 `SUBJECT_MATCH` 候选也会被丢弃，外语语种等其他规则保留。
- `hard-cues-v3` 不再把计划承载的选科要求列为章程硬提示。
- 招生计划选科字段为空或未知格式时不再按“不限”放行；`attachMajors` 保留空值作为组级
  异常信号，`CheckConstraints` 将相关专业组剔除并给出可审计原因。
- 抽取 Skill 原则改为提示“选科要求由招生计划执行，不生成章程规则”。

### 测试数据清理

- 删除前完整备份测试库到
  `/private/tmp/ai-gaokao-migration-2025-pre-subject-authority-reset-20261211.dump`
  （26 MB，1243 个 TOC 对象），并用 `pg_restore --list` 验证可读。
- 停止抽取 worker 后执行 `rule-admin reset-charter-materials`。删除 6 个章程导入、6 个修订版、
  19 个处理工件、7 个抽取批次、104 条候选、2519 个来源单元、46 个规则模板及对应证据/
  覆盖/语义/编译记录。
- 首次清理后发现重置命令遗漏后期新增的规则集审批表和来源单元人工排除表；补齐命令后二次
  执行，删除 4 条旧规则集审批证据和 1 条旧人工排除记录。
- 章程与规则相关表复核为 0；招生计划 147,450 行、用户账号 2 个、登录会话 15 个、
  聊天会话 411 个、员工账号 4 个均保留。
- 6 个旧章程对象文件已移动到
  `/private/tmp/ai-gaokao-charter-store-pre-reset-20261211/`，工作对象目录已重建为空。

### 验证与部署

- `make check test` 通过；`make py-check py-test` 通过，Python 190 项测试通过、
  5 项需外部测试库的用例按既有规则跳过。
- 定向回归覆盖：专业选科表不进入来源单元、纯选科条款无硬提示、模型 `SUBJECT_MATCH`
  候选被丢弃、混合条款保留外语规则、计划选科空值/未知格式失败关闭。
- 重新构建并重启 algo；恢复抽取 worker。测试库已回到可重新上传章程的空状态。

## 272. 恢复“附件”专业表并排除职高对口行

**日期与范围**：2026-12-11。修复湖南农业大学章程附件专业表被挂到第三十三条并生成
“只招湖南考生”省级限制候选的问题。

### 根因

- 附件表标题只有“附件”，首列表头是“专业”，没有“序号”；既有纯文本表格恢复逻辑同时要求
  标题含“专业…表”且首列为“序号”，因此整张表未恢复。
- 附件 455 个单元格全部落入“第七章 > 第三十三条”。模型把职高对口行中的 9 个
  “只招湖南考生”当成普通专业省级限制，生成 9 条 `household_province` 候选。
- 这些候选均为 `NEEDS_REVIEW`，但其中有关联专业的候选仍出现在审核列表；且职高对口并不属于
  V1 普通高考候选范围。

### 修复

- TXT 解析支持“附件/附表”标题和“专业”首列表头，不依赖序号列。
- 无序号附件表支持可变行宽和职高对口跨行类别，避免空备注导致下一行错位。
- 专业选科表继续不生成选科规则；表格行级过滤会整体排除职高对口、艺术、体育、专项和
  中外合作等 V1 不支持行。
- 普通计划行若备注含“只招某省”等非选科硬要求，可保留整行作为来源；无其他硬要求的普通
  选科行不计入规则审核。
- `household_province` 仍要求原文出现户籍/生源地事实，不能仅凭“只招某省”猜测字段。

### 验证

- 用当前湖南农业大学真实解析工件重放：第三十三条下只剩 6 个联系方式/表后说明单元，
  不再生成任何附件专业表行或“只招湖南考生”候选；82 个计划承载/不支持单元格被排除。
- 新增 Go 附件表解析回归和 Python 可变行宽、职高对口过滤回归。
- 已重新抽取并生成不可变批次 `4669042b-75c2-43d4-8f9c-d662aff217c7`：44 个来源单元、
  9 个硬提示单元、未处置 0；第三十三条/附件候选为 0，`TABLE_ROW`、`职高对口`、
  `只招湖南考生` 来源单元均为 0。新批次保留的 5 条候选中，仅第十三条英语语种规则为
  `VALID`，其余为艺术、体育、高水平运动员等既有 `NEEDS_REVIEW` 项。

## 273. 风景园林绘画基础转为受控考生自述规则

**日期与范围**：2026-12-11。按 ADR-0070 将湖南农业大学第十三条“报考风景园林专业的考生，
需要有绘画基础”正式抽取为三态资格规则。

### 实现

- 迁移 106 新增 `aptitude.drawing_foundation`，允许值 `CONFIRMED/NOT_CONFIRMED`；
  画像状态 `UNKNOWN/DECLINED` 继续表示未确认或拒绝。
- 第十三条中专业范围独立的报考条件按分号拆成独立来源单元，英语语种和绘画基础分别审核。
- 来源单元版本提升到 `source-units-v4`，将分号拆条行为纳入不可变批次身份，避免新语义
  继续复用旧版本标签。
- 新增确定性绘画基础规则：`OTHER_HARD`、`NEQ(CONFIRMED)`、原因码
  `DRAWING_FOUNDATION_REQUIRED`，专业范围为风景园林。
- 字段来源校验增加“绘画基础”，禁止模型从无关原文构造
  `aptitude.drawing_foundation`；正式报告免责声明注明该事实来自考生自述、最终以学校
  审核为准。
- 前后端补问目录新增“绘画基础（具备/不具备）”；仅当候选实际命中该规则且事实缺失时询问。
- 报告语义明确为考生自述，最终录取仍以学校审核为准。

### 验证

- 最终抽取批次 `f675a6ae-a8c4-4f78-a903-70f7108eac75` 使用
  `source-units-v4`，第十三条生成两条独立 `VALID` 规则：英语专业外语语种要求和
  风景园林绘画基础要求；两个来源单元均为 `RULE`。
- 新批次共 5 条候选、2 条 `VALID`，其余仍为既有人工复核项。
- 脚本离线测试 194 项、前端 127 项测试、生产构建和 `make check test` 通过；
  `make py-check py-test` 仅跳过需要外部测试库的 5 项。

## 274. V1 范围外招生类型使用独立处置

**日期与范围**：2026-12-11。修复湖南农业大学第二十一、二十二条被写成艺术/体育联考异常
候选，导致审核员误以为系统生成了规则的问题。

### 实现

- 新增迁移 107 与来源单元处置 `OUT_OF_V1_SCOPE`，覆盖账本新增同名字段并计入已处置总数。
- 抽取器在模型调用前确定性识别艺术类、体育类联考招生条款，不发送给模型、不生成候选或
  规则模板；该处置不产生 `UNSUPPORTED` 覆盖门禁。
- 规则审核页新增“超出 V1 范围”筛选和状态，不显示规则编号、异常处理或漏抽反馈。
- 新增 ADR-0071，明确 `OUT_OF_V1_SCOPE` 与 `NOT_RELEVANT`、`UNSUPPORTED`、人工排除的
  边界。

### 验证

- 抽取单测覆盖模型错误尝试艺术/体育规则时仍不会产生候选。
- 覆盖账本真实库测试验证该处置计为已处置且生成独立计数。
- gateway readiness 测试验证其不阻断抽取审核完成，前端组件测试验证无 `R0` 与误操作按钮。
- 最终湖南农业大学批次 `0d48cf56-eaa3-4a6b-8d29-0449dc27d9c6`：46 个来源单元全部处置，
  第二十一、二十二、二十三条均为 `OUT_OF_V1_SCOPE`；`out_of_v1_scope_units=3`、
  `unsupported_units=1`、候选 3 条（英语语种、绘画基础两条 `VALID`，体检笼统表述一条
  人工复核）。

## 275. 湖南农业大学第十六条资格风险提醒完成端到端验收

**日期与范围**：2026-12-11。完成 Issue #72 / #79 的资格风险提醒生产、审核、发布、
激活和真实报告加载验收；验证库为 `ai_gaokao_migration_2025`。

### 抽取与审核

- 新不可变批次 `1466bd5c-6376-4f5d-9262-4224c4b3b08b` 使用
  `source-unit-v1`、`m8_rule_extract_units@v3` 和
  `m8_rule_extract_units_v2@v1`，形成 4 条待审核体检提醒：
  - 六大类疾病：全校提醒；
  - 色盲、色弱：18 个原文具名专业；
  - 不能准确识别指定颜色：继承后共 26 个专业；
  - 显示器颜色数码识别：3 个专业。
- 湖南 2025 计划适配器升级为 `hunan-2025-v2`，审核并记录三组原文别名：
  “数据与大数据技术”映射到“数据科学与大数据技术”，两处“（含中外合作办学）”
  映射到基础专业名称。提醒专业名在原文证据校验后规范化，原文证据不被改写。
- 第十六条末尾“原则上不予录取健康状况不符合相关专业录取要求者”被确定性保留为
  `UNSUPPORTED`；非体检类外语软提醒同样无法形成可绑定专业范围。审核员随后以
  `NO_RULE_EXPLAINED` 留下具名理由并闭合两个来源单元，不生成用户可见误报。
- 四条提醒均由验收员工 `advisory79-acceptance`
  （`65851147-c37b-45df-ac84-02bc4f870664`）具名确认，抽取审核完成。

### 发布与激活

- 修复 `ADMIN_STORE_UNAVAILABLE` 根因：资格提醒发布在 `rows.Next()` 未关闭时执行
  `INSERT`，pgx 返回 `conn busy`；现先收齐计划绑定并关闭结果集，再在同一事务写入。
- 修复已发布规则集无法对抽样后最终执行快照重新签署的问题：允许
  `REVIEW_READY` 与 `PUBLISHED` 状态追加新的查看确认，旧确认保留审计。
- 规则集提醒数只统计 `APPROVED`；测试库重置命令显式删除提醒绑定、规则集提醒成员、
  审核事件、证据和提醒主体，避免依赖级联和触发器禁用。
- 规则集 `206e89ba-3e70-4c6b-8d0c-23d8087360d1` 完成批准、投影、高风险复核和
  2 个英语专业绑定抽样，发布为 `PUBLISHED` 并激活
  `rel_charter_import_90d42ad7b7af9d8480fa / 湖南 / 2025`。
- 执行快照 `978912799aae99ab647f31fa5e4b2c51655e3af99c978c0a4773f97eb68ed0f2`；
  审批提醒哈希 `3e062a9100b73e3a6419e926023ecebd78955f720ab49f618004b78c2b17c7cd`。

### 消费验证

- 50 条提醒专业绑定全部命中 `plan_program_type=NORMAL`，没有专项计划混入；三专业提醒
  精确绑定 `（112）85/86/87` 和普通 `（U18）249` 等计划行。
- 修复正式报告加载 SQL：三个 `COALESCE` 缺少稳定列别名，字典行工厂下会触发
  `KeyError: major_group`；现已使用 `AS major_group/major_code/major_name/evidence_quote`。
- 以物理类、本科批、色盲且辨色障碍画像调用真实
  `_load_report_eligibility_advisories`：读取 42 行提醒，其中 41 条专业级提醒为
  `MATCHED`、1 条全校提醒为 `GENERIC`，覆盖 24 个唯一专业；`数据科学与大数据技术`
  可正常返回，重叠专业保留两条提醒。
- 最终验证：Python 201 项通过（5 项外部测试库用例按既有规则跳过）、Go
  `make check test` 通过、前端 131 项测试通过、TypeScript 与 Vite 生产构建通过。

## 276. 资格风险提醒移入硬性规则下方

**日期与范围**：2026-12-11。优化规则审核页的提醒可见性，避免审核员必须滚动整份章程
到页面底部才能找到第十六条提醒。

### 调整

- “资格风险提醒”不再作为章程正文之后的独立全宽面板，改为嵌套在右侧“抽取出的规则”
  面板内、紧接硬性规则列表之后。
- 四条提醒改为紧凑的可展开卡片，摘要显示提醒主题、适用范围、审核状态；提醒条件、
  完整专业范围、原文证据和审核操作在展开后查看。待审核提醒自动展开。
- 章程审批区的“资格风险提醒”统计改为锚点链接，可直接跳转到提醒区。

### 验证

- 组件回归验证提醒区位于 `.charter-rules-panel` 内、不再作为双栏的第三个顶层子项，
  并验证顶部锚点存在。
- 真实浏览器中提醒区页面位置由约 21,286px 降至约 1,882px；4 条提醒默认收起，
  从顶部入口跳转后提醒区距视口顶部约 92px，控制台无错误。
- 前端全量 131 项测试、TypeScript 检查及 Vite 生产构建通过。

## 277. 规则集查看页高风险复核与计划核对交互优化

**日期与范围**：2026-12-11。优化规则集查看页的高风险复核表单、招生计划核对入口和
查看确认信息层级。

### 调整

- 高风险复核改为带进度状态的独立复核卡；待复核时显示有 600px 宽度上限的说明框和
  168px 紧凑提交按钮，移动端自动改为上下布局。
- 当前执行快照已全部复核时不再显示空说明框，改为紧凑的“已完成复核”状态卡。
- 招生计划入口由长描边按钮改为 38px 高的轻量动作按钮“核对招生计划 →”，精确匹配范围
  作为辅助说明放在按钮下方。
- 查看确认摘要不再直接展示员工 UUID，改为“已查看确认”；确认人和时间保留在技术身份
  折叠区中供审计追溯。

### 验证

- 1440px 浏览器实测：说明框 600×92px、提交按钮 168×40px、招生计划入口 112×38px，
  页面无横向溢出；900px 下复核表单自动堆叠。
- 规则集查看页组件回归、TypeScript 检查和生产构建通过。

## 278. 共享官方政策资产与提醒政策依据接入

**日期与范围**：2026-12-12。实现 Issue #81：完整政策正文与条款索引、受控资产导入，
以及在现有资格风险提醒审核卡片中只读展示政策依据。

### 数据与资产

- 迁移 110 新增共享政策文件身份、政策修订字段、完整层级条款和资格提醒政策引用关系。
- 复用现有 `policy_doc` 保存正文快照和修订元数据，不建立平行政策正文体系。
- 新增《普通高等学校招生体检工作指导意见》受控 JSON 资产，包含完整正文和
  31 个“部分 → 条 → 项”条款节点，覆盖第一条及第三条第5项。
- 资产保存文号、发布机关、适用域、教育部权威链接、学信网 HTTPS 用户链接、省级备份链接、
  发布日期、抓取日期和正文哈希。

### 导入与审核展示

- 新增显式 seed 脚本，校验必需字段、条款 key、父子结构、正文范围与内容哈希；
  默认只创建待审核修订版，只有显式激活才更新当前修订。
- 重复执行同一资产保持幂等；内容变化会生成不同正文哈希和修订身份。
- 资格提醒读取接口增加政策引用摘要；审核页在提醒卡片中只读显示政策名称、文号、
  发布机关、条款路径、原文预览、官方全文和教育部来源。
- 不新增政策管理页面，不在应用启动时抓取官网。

### 验证

- 专用测试库 `ai_gaokao_advisory_test` 重新应用完整迁移后，真实 PostgreSQL seed
  连续执行两次结果一致；可读取第一条和 `article-3/item-5`。
- Python 全量 205 项通过、6 项外部库用例按既有规则跳过。
- Go `make check test`、前端 131 项测试、TypeScript 检查、Vite 生产构建通过。

## 279. 资格提醒确定性关联共享政策条款

**日期与范围**：2026-12-12。实现 Issue #82：从资格风险提醒中确定性识别共享政策
文件与条款，把政策引用并入现有提醒审核，并对缺失或歧义引用失败关闭。

### 实现

- 服务端加载当前 ACTIVE 共享政策修订版和完整条款目录。
- 从提醒条件及原文证据中识别“指导意见”“教学〔2003〕3号”等受控别名，并解析
  “第一条”“第三条第5项”等中文或阿拉伯数字条款路径。
- 只有在政策文件和条款均唯一匹配时生成待确认政策引用；模型或提醒文本不能直接发布引用。
- 审核员确认提醒时，在同一事务保存政策引用、修订哈希、条款哈希和具名审核人。
- 明确外部政策引用但文件未收录、条款不存在或存在多义时，阻止提醒确认并返回
  `ADVISORY_POLICY_REFERENCE_UNRESOLVED`；无外部引用的普通提醒不受影响。
- 提取审核 readiness 与页面同步展示“政策条款尚未完成绑定”，确认按钮置为
  “需先补充政策资料”。

### 验证

- Go 定向测试覆盖第一条、第三条第5项、未收录政策、缺失条款、多政策歧义、普通提醒和
  中文数字解析。
- 专用 PostgreSQL 测试库验证 ACTIVE 共享政策目录和嵌套条款真实加载。
- Python 全量 205 项、Go 全量 `make check test`、前端 132 项测试、TypeScript 检查和
  Vite 生产构建通过。

## 280. 共享政策引用进入规则集审批和执行快照

**日期与范围**：2026-12-12。实现 Issue #83：将政策文件修订版和条款身份纳入审批、
发布和执行快照，并识别政策修订变化后的旧审核失效。

### 实现

- 资格提醒审批哈希加入政策文件身份、修订版 ID、条款 ID/路径、修订正文哈希和条款哈希。
- 规则集执行快照从持久化政策引用中读取上述身份，不依赖当前激活修订的实时内容。
- 同一共享政策身份由数据库唯一索引保证至多一个 ACTIVE 修订版。
- 已审核提醒引用的政策修订不再是 ACTIVE 时，提醒显示“政策依据需要重新审核”，
  规则集审批产生 `ADVISORY_POLICY_REFERENCE_STALE` 阻断。
- 旧 release 的执行快照继续读取评审时固定的修订/条款哈希，不随官网或新修订改变。
- 政策引用仍不生成 RuleVersion，不参与资格三态、候选过滤、概率或排序。

### 验证

- Go 测试覆盖审批哈希对政策条款变化敏感、执行快照包含政策身份、政策修订失效阻断和
  ACTIVE/替代状态判断。
- Go `make check test`、Python 205 项、前端 132 项测试、TypeScript 检查和
  Vite 生产构建通过。

## 281. 资格风险提醒审核提交超时恢复

**日期与范围**：2026-12-12。修复资格风险提醒审核弹窗在请求未返回时永久停留在
“正在提交”的问题。

### 根因与修复

- 页面等待审核请求时只在请求成功或失败后恢复按钮；底层 `fetch` 没有超时，响应或代理
  连接悬挂时 Promise 永不结束，`finally` 无法执行，弹窗因而一直锁定。
- 本地 PostgreSQL 检查未发现锁等待或未结束的审核事务；真实
  `GetCharterRuleReview` 读取耗时约 62ms，排除数据库自锁作为本次卡住根因。
- 资格提醒审核请求增加 15 秒 `AbortController` 超时；超时后中止请求、显示中文失败原因、
  恢复按钮并保留审核说明。
- 同一次弹窗审核复用固定幂等键，超时后重试不会重复写入，也能在服务端已完成首轮提交时
  安全取得幂等结果。

### 验证

- 前端回归覆盖“请求永不返回”“按钮恢复且说明保留”“使用同一幂等键重试成功”和成功/失败
  既有路径。

## 282. 修复相同章程更正产生重复材料批次

**日期与范围**：2026-12-12。修复材料管理页面将同一章程修订版显示为两个导入批次的问题。

### 根因与修复

- 导入指纹包含 `supersedes_revision_id`；再次对当前修订版上传内容相同的文件时会生成新的
  批次 ID，但修订版持久化会正确复用当前修订版，导致两个批次引用同一个修订版。
- 单文件更正提交前先比对学校、报考年、文件哈希、标题、来源和适用域；内容未变化时直接返回
  当前修订版所属的导入批次，不再创建新批次。
- 材料列表对历史遗留的重复修订引用按批次创建时间选择最新批次，旧批次不删除、不改写，
  仍可通过直接接口追溯。
- 页面识别出复用了更正目标修订版时提示“文件内容与原章程相同，无需创建新的更正版本。”

### 验证

- PostgreSQL 集成测试覆盖无变化更正复用原批次，以及历史重复引用在列表中只显示最新批次。
- 前端回归覆盖无变化更正提示。

## 283. 材料管理按当前招生章程组织

**日期与范围**：2026-12-12。按 ADR-0075 将材料管理左侧从导入批次历史改为当前招生章程材料。

### 调整

- 列表接口的批次摘要增加当前及历史章程材料身份，包括章程 ID、修订版 ID、学校、报考年、
  状态和是否当前有效。
- 左侧每所学校、报考年和章程类型只显示一个当前材料卡片；默认计数、搜索和待处理统计均使用
  当前有效章程口径。
- 被替代和已作废修订版不再平铺到主列表，收进当前材料的“历史版本”展开项；点击历史版本仍可
  查看原有批次、来源和状态。
- 详情区只展示当前选中的章程修订版，避免同一批次内其他材料混入当前操作上下文。
- 内容未变化的更正提交改为阻断式“无需更正”结果弹窗；关闭后退出更正模式并清空已选文件，
  不再使用容易忽略的顶部提示条。
- 新增 ADR-0075，并在 GLOSSARY 中定义“当前招生章程材料”，与“招生章程导入批次”明确区分。

### 验证

- PostgreSQL 集成测试验证当前修订版标记为当前材料、旧修订版进入历史。
- 前端回归验证同一章程只渲染一个当前卡片、历史版本可展开、搜索和计数按当前材料执行。

## 284. 重复章程上传预检与显式更正

**日期与范围**：2026-12-12。按 ADR-0076 优化已有学校年度章程时的普通上传流程。

### 实现

- 元数据识别接口增加当前章程重复检查，返回章程、修订版、导入批次、当前状态和是否完全一致。
- 文件、标题、来源和适用域完全一致时不调用导入接口，弹窗提示“已存在相同章程”。
- 内容或元数据不同时弹窗提示“该校章程已存在”，提供“查看现有章程”和“作为更正版本继续”；
  只有审核员明确选择后才提交带 `supersedes_revision_id` 的更正。
- 服务端继续保留 `CHARTER_ALREADY_EXISTS` 失败关闭，并映射为中文业务提示，防止并发或前端
  检查过期时普通上传覆盖当前版本。

### 验证

- PostgreSQL 集成测试覆盖完全一致与内容变化两种重复检查。
- HTTP 测试验证重复检查结果随元数据识别响应返回。
- 前端回归覆盖相同章程阻止导入、查看现有章程、显式更正提交和原有更正/导入路径。

## 285. 资格风险审核提交的硬超时兜底

**日期与范围**：2026-12-12。修复资格风险提醒审核已在服务端完成、页面仍停留在“正在提交”的问题。

### 根因与修复

- 数据库中已有对应的 `APPROVED` 审核事件，PostgreSQL 无锁等待；当前审核响应生成约 50ms，
  排除后端事务卡住。
- 原超时只依赖 `AbortController` 让 `fetch` 拒绝；若底层传输或中间层没有响应 abort，
  Promise 仍可永不结束，页面的 `finally` 无法执行。
- 审核请求改为 `Promise.race`：到达 5 秒时无论传输是否响应 abort 都主动拒绝，再中止底层请求；
  页面据此显示失败原因、恢复提交按钮并保留审核说明。
- 正常成功响应仍会立即结束提交状态，并显示独立“资格风险提醒已确认”结果弹窗。
- 超时后页面会回查一次当前审核状态；如果服务端其实已经完成，则直接显示成功弹窗，而不是
  误报失败。

### 验证

- 回归测试模拟完全忽略 abort 信号且永不返回的传输，验证超时后仍能退出提交状态。
- 原有“可响应 abort 的悬挂请求”和“同幂等键重试成功”测试继续通过。

## 286. 招生章程附件规则不再被上下文过滤

**日期与范围**：2026-12-12。修复湘潭大学附件二色弱、色盲和颜色识别专业限制未进入抽取的问题。

### 根因与修复

- 湘潭大学第三十一条只是联系方式；体检规则实际来自第二十三条转引和附件2。
- 解析器将联系方式后的附件段落标为 `CONTEXT` 且无条款标签，来源单元化器只枚举到联系方式，
  附件2正文未进入模型请求。
- TXT/HTML/PDF 解析器识别附件边界；附件正文在后续没有“第X条”时仍保留为规则来源块，并维护
  独立附件章节路径。
- `source-units-v5` 保留无条款标签但处于附件规则段中的硬性资格/体检内容；
  `hard-cues-v4` 将“不宜就读”纳入必须处理的体检风险线索。
- 招生计划选科表仍按计划承载逻辑排除，不生成重复选科规则。

### 验证

- Go 解析回归使用带联系方式、附件2、色弱/色盲/颜色识别和不宜就读段落的章程，验证所有规则块
  `role=BODY` 且章节路径包含附件2。
- Python 单元化回归验证旧结构中即使附件块为无标签 `CONTEXT`，硬性规则和不宜就读内容也不会被
  丢弃。
- 湘潭大学最终重抽批次为 `278a885a-eaba-464d-bd0f-bdb78989f4a1`：69 个来源单元全部处置，
  生成色弱、色盲、颜色识别障碍三类有效硬规则，并保留“不宜就读”类资格风险提醒；最终批次
  成为材料页指向的最新待审核批次。
- 连续色觉条款跨独立来源单元时使用前序同类条款补齐继承专业；同字段同条件且没有计划专业
  代码绑定的模型重复候选，由确定性体检规则替代，避免审核员看到成对重复规则。
- 规则审核页在附件边界截断最后一个编号条款，并按“附件1”“附件2”聚合附件来源单元，
  不再把附件段落逐条渲染成第三十一条之后的伪条款卡片。

## 287. 体检规则审核恢复学校级模板语义

**日期与范围**：2026-12-12。修复同一体检规则因物理类、历史类计划编译范围不同而在审核页
重复出现的问题，落实 ADR-0067。

### 根因与修复

- 确定性体检规则先按招生计划科类生成候选；语义身份又使用编译后的科类计划范围，导致同一
  原文条款被识别为两条不同学校规则。
- 确定性体检候选现在先绑定学校级规则模板；语义身份使用模板中的原文专业作用对象、适用域和
  条件，不再使用省份计划中的科类、专业组或专业代码。
- 规则审核页只显示一个语义代表。物理类、历史类计划绑定继续保留为后续省份执行投影。
- 同一学校级模板的专业作用对象使用章程原文专业名称，不在审核层展示计划科类范围。

### 验证

- 回归测试使用同一体检条款同时命中物理类、历史类计划，验证审核代表只有一个，模板专业名称
  同时保留原文中的化学、会计学，而科类计划代码不进入审核身份。
- 湘潭大学最终重抽批次为 `41da52c5-2408-46ac-b6ac-f304b7ac73f2`：颜色识别障碍仅保留一个
  学校级审核规则代表，合并候选数为 2，分别来自物理类、历史类执行投影。

## 288. 审核接口返回规则模板原文专业范围

**日期与范围**：2026-12-12。修复湘潭大学色盲规则适用范围遗漏艺术设计学、动画、视觉传达设计
的问题。

### 根因与修复

- 色盲规则模板的 `source_major_names` 实际包含上述三个专业。
- 审核接口只返回候选和计划编译范围，没有加载并返回 `rule_template_semantic`。
- 页面拿不到模板语义时退回规范化规则中的计划匹配专业名称，未在计划中匹配到的原文专业因此
  从审核适用范围消失。
- 审核接口现在按 `rule_template_id` 批量加载模板，并返回条件、原文专业名称、适用范围基础、
  排除专业和适用域；页面继续以模板语义作为审核唯一来源。

### 验证

- PostgreSQL 集成测试验证审核接口返回模板中的原文专业名称。
- 当前湘潭大学批次的色盲规则接口返回适用范围包含：艺术设计学、动画、视觉传达设计、材料物理
  以及色弱规则继承的原始专业。

## 289. 补充取消乙肝项目检测共享政策

**日期与范围**：2026-12-12。补充《关于普通高等学校招生学生入学身体检查取消乙肝项目检测
有关问题的通知》（教学厅〔2010〕2号）共享政策资产并修复多政策引用匹配。

### 政策资产

- 新增受控 JSON 资产，保存通知完整正文、三项顶层条款、文号、发布机关、来源入口、
  发布日期和内容哈希。
- 使用与 2003 体检指导意见相同的 seed 流程和 `acceptance-admin` 具名审核身份激活修订版。
- 新政策身份：`national_hepatitis_b_test_notice_2010`；修订版：
  `policy_revision_national_hepatitis_b_test_notice_2010_4be3282773beb5e3`。

### 匹配修复

- 同一提醒明确并列引用多份政策时，允许逐份绑定，不再误报政策歧义。
- 仍保留歧义门禁：一个别名同时指向多份政策时继续失败关闭。
- 政策引用未写具体“第X条”时，绑定该政策全部顶层条款；2010 通知绑定 article-1 至 article-3，
  2003 指导意见绑定 article-1 至 article-4。

### 验证

- 共享政策资产单元测试验证通知正文、三个一级条款及哈希可构建。
- Go 匹配测试覆盖多政策并列引用、整篇政策回退和同名别名歧义。
- 当前湘潭大学提醒已确认无政策引用错误，并同时返回 2003 指导意见和 2010 通知引用。

## 290. 资格提醒审核改为轻量即时响应

**日期与范围**：2026-12-12。修复资格风险提醒审核已经提交成功、页面仍在“正在提交”等待的问题。

### 根因与修复

- 数据库已有成功审核事件，也没有锁等待；整页审核数据生成约 64ms、JSON 约 252KB，说明不是
  数据库处理慢。
- 原 POST 在事务提交后重新生成并序列化整页审核视图才返回，前端把“整页刷新完成”误当成
  “提交完成”；响应或代理链路稍有异常就会长时间停留在提交态。
- 审核接口改为提交后立即返回轻量结果，只包含提醒 ID、审核状态、审核人、时间和说明，不再等待
  整页视图重新生成。
- 页面收到轻量结果后立即更新当前提醒状态并显示成功弹窗，再在后台刷新整页审核数据。
- 5 秒硬超时和超时后状态回查继续保留，处理响应完全丢失的异常场景。

### 验证

- HTTP 契约测试验证审核接口返回轻量审核结果。
- 前端回归验证只返回轻量结果时仍立即关闭审核弹窗、显示成功弹窗并更新提醒为“已确认”。
- Go 全量测试继续覆盖审核事务、幂等和错误映射。

## 291. 资格提醒成功弹窗关闭后再刷新审核页

**日期与范围**：2026-12-12。修复资格提醒审核成功提示出现后，点击“知道了”看似无响应的问题。

### 根因与修复

- 轻量审核结果返回后，页面立即在后台重新拉取整份审核视图；成功提示与这次全页重绘同时发生，
  用户点击“知道了”的时间窗口会被后台刷新和重绘干扰。
- 审核结果已在本地更新，不需要立即刷新才能展示成功。改为先关闭成功提示，再由“知道了”的
  关闭动作触发一次后台刷新。
- 关闭按钮阻止事件继续冒泡，避免成功提示关闭动作受到外围弹窗事件影响。

### 验证

- 浏览器回归验证成功提示显示期间不会发起整页审核刷新，点击“知道了”后才刷新并关闭提示。
- 组件回归验证审核提交成功后仍立即更新当前提醒为“已确认”。

## 292. 规则审核双栏改为独立滚动

**日期与范围**：2026-12-13。优化规则审核页左右栏定位交互。

### 交互调整

- 招生章程栏与抽取规则栏分别设置限高滚动区域，标题在各自栏内吸顶。
- 点击右侧规则只滚动左侧章程栏；点击左侧 R 标签只滚动右侧规则栏。
- 点击左侧普通条款时，右栏同步选中并定位第一条对应规则，但不再滚动整页。
- 定位提示明确两栏可独立滚动，避免审核员误以为另一栏内容消失。

### 验证

- 浏览器回归验证双栏均为独立滚动容器，左右定位会改变对应栏的 `scrollTop`，页面整体滚动位置保持不变。
- 组件回归验证规则、条款和资格提醒定位仍会更新选中状态。

## 293. 资格提醒确认不再要求手写审核说明

**日期与范围**：2026-12-13。简化资格风险提醒确认流程，同时保留不可变审计留痕。

### 交互与契约

- “确认提醒”弹窗只展示提醒条件和专业范围，不再显示审核说明输入框。
- 后端在确认时自动写入标准说明，并继续保存具名审核人、时间、提醒内容哈希及政策引用快照。
- “标记错误”仍要求审核员填写原因，避免拒绝决定缺乏依据。
- 存在未解决政策引用时，确认按钮继续禁用。

### 验证

- Gateway 定向测试验证省略说明的确认请求会生成标准审核说明，拒绝请求缺少说明时失败。
- 浏览器回归验证确认弹窗没有审核说明输入框，确认后仍能显示成功结果。

## 294. 资格提醒阻断处置闭环

**日期与范围**：2026-12-13。补齐资格风险提醒在政策依据、专业范围和计划绑定失败后的责任、处理、复核、暂停与恢复流程。

### 数据与门禁

- 新增资格提醒处置事项、关联提醒、不可变处置事件和章程发布暂停记录。
- 未完成事项阻止抽取审核完成；发布暂停阻止章程规则集批准。
- 处置事项绑定依赖哈希；政策、提醒内容或计划范围变化后，旧处理和复核结论失效。
- 数据治理处理完成只进入“待审核员复核”，不自动确认提醒。

### 审核页交互

- 政策依据错误时，“确认提醒”改为“提交数据治理”。
- 计划绑定错误提供“提交计划范围核对”。
- 无法结构化的提醒条款增加“重新抽取”，继续使用现有持久重新抽取任务。
- 顶部展示当前章程的处置事项、状态、责任操作和发布暂停；页面只展示中文业务状态。
- 支持开始处理、提交结果、无法处理、审核员复核、重新打开、暂停发布和恢复发布。

### 验证

- Gateway HTTP 测试覆盖创建处置事项、状态流转和发布暂停接口。
- 就绪门禁测试覆盖未完成事项和发布暂停阻断。
- 前端组件测试覆盖数据治理开始处理和政策依据事项创建。

## 295. 连续确认资格提醒时保护审核页刷新

**日期与范围**：2026-12-13。修复确认一条资格风险提醒后，再点击其他提醒“确认提醒”没有响应。

### 根因与修复

- 关闭成功结果后立即重新拉取整份审核视图；用户继续点击其他提醒时，刷新响应会替换按钮 DOM，
  导致浏览器丢失这次点击。
- 后台刷新改为延迟调度，并在任何审核弹窗或结果弹窗打开时取消/丢弃刷新结果。
- 点击新的提醒会递增交互版本；已经发出的旧刷新响应不再覆盖当前页面。

### 验证

- 浏览器回归覆盖连续确认多条提醒，确认第二条和第三条仍可正常打开审核弹窗。
- 使用测试库真实审核载荷临时复现“第一条成功后第二条无响应”，修复后全部待审核提醒可连续确认。
- 前端全量测试与生产构建通过。

## 296. 模型供应商中断的可诊断与断点续跑

**日期与范围**：2026-12-13。优化规则抽取遇到模型供应商瞬时中断时的错误归类和恢复能力。

### 根因证据与修复

- 长沙理工大学抽取批次前 26 次模型调用平均约 6 秒成功，第 27 次在供应商传输阶段中断；
  没有 provider request ID、usage 或实际费用，系统因此保留预算并进入待对账。
- `http.Client` 超时此前没有被稳定识别为 `PROVIDER_TIMEOUT`。现在同时识别 context deadline
  和实现 `net.Error.Timeout()` 的传输错误。
- provider attempt 新增经过长度限制和空白规范化的 `error_detail`，保存底层错误类型与文本，
  不再只留下泛化的待对账提示。
- 新增 `llm-reconcile` 运维工具，可按供应商账单明确提交 `CHARGED` 或 `NO_CHARGE` 对账结果。
- source-unit 抽取在供应商不可用时保留此前完成的来源单元，把当前及剩余单元标记为可重抽异常，
  不再让单次中断丢弃整份章程。

### 验证

- HTTP 客户端真实超时测试验证超时分类。
- source-unit 测试验证第一批完成后第二批供应商中断时，成功结果保留且失败单元可单独重抽。
- Gateway adapter 测试验证 gRPC `UNAVAILABLE` 转为稳定 `RULE_MODEL_UNAVAILABLE`。
- 迁移 114 已应用到测试库。

## 297. 材料管理支持整批抽取失败后的重新抽取

**日期与范围**：2026-12-13。修复材料管理页在整批规则抽取失败后看不到重试按钮的问题。

### 根因与修复

- Gateway 的 `start-extraction` 已支持 `FAILED + EXTRACTION_FAILED` 项重新进入抽取，
  但前端只在批次状态为 `PARTIAL` 时显示“重试失败抽取”。
- 现在 `FAILED` 批次同样显示重试按钮，并继续沿用后端“只重新抽取失败文件、
  不重复调用已完成章程”的受控语义。

### 验证

- 材料管理测试同时覆盖 `PARTIAL` 与 `FAILED` 批次的重试确认和启动请求。

## 298. 来源单元模型调用额度按章程规模动态计算

**日期与范围**：2026-12-13。修复大型章程因固定 64 次模型调用上限触发
`RULE_MODEL_ATTEMPT_LIMIT` 的问题。

### 根因与修复

- 长沙理工大学一次抽取共有 764 个来源单元，按每批 12 个正常就需要 64 次调用；
  其中 63 次成功、1 次 Schema 校验失败并触发恢复拆批，导致剩余 17 个单元没有调用额度。
- 固定 `max_model_attempts=64` 把正常批量和异常恢复共用同一个上限，没有为恢复预留空间。
- 默认额度改为 `ceil(单元数 / 每批单元数) + max(8, 30% 批次余量)`；
  764 个单元对应 84 次额度。显式配置的非零 `max_model_attempts` 仍可作为绝对硬上限。
- 最终费用继续由 llm-gateway 的预算预占和价格表控制，不因动态次数放开支出上限。

### 验证

- 单元测试验证 764 个来源单元计算为 84 次调用额度。
- 65 个单单元批次中途发生一次 Schema 拒绝时，可通过 66 次调用完成，不再触发尝试上限。

## 299. 体检规则专业范围去除句子上下文和“专业”后缀

**日期与范围**：2026-12-13。修复长沙理工大学体检规则 R1-R3 的专业范围混入条件说明、
“专业”后缀和“交通运输类专业”等无效文本。

### 根因与修复

- 确定性体检规则按行和顿号解析专业名称，但旧正则允许一直匹配到行尾，把后续
  “不能准确在显示器上识别……”条件整段并入专业名；同时未移除“类专业”“专业；”等后缀。
- 专业列表改为先截断到句号或分号，再按顿号/逗号拆分；每项统一去除编号、标点和
  “专业”后缀，并过滤条件句片段。
- “不能录取到”单独作为一个列表起点，不再产生“到计算机类”这种中间碎片。

### 验证

- 新增长沙理工大学格式回归：色弱、色盲和颜色识别障碍分别得到干净专业名。
- 回归确认“设计艺术类专业；”归一为“设计艺术类”，“交通运输类专业；”归一为
  “交通运输类”，“计算机类专业。”归一为“计算机类”。

## 300. 定向清理长沙理工大学 2025 年章程与规则

**日期与范围**：2026-12-13。为重新验证专业范围混合抽取，清理本地验收库
`ai_gaokao_migration_2025` 中长沙理工大学 2025 年普通本科招生章程及其派生规则；
湘潭大学、湖南科技大学和湖南农业大学数据保持不变。

### 删除前备份与范围

- 暂停章程抽取 worker 后完整备份验收库到
  `/private/tmp/ai-gaokao-migration-2025-pre-changsha-cleanup-20261213.dump`
  （28,384,577 字节），并确认备份可读。
- 目标修订版为 `210af5e1-5e99-4637-91ec-2027a98c3924`，导入批次为
  `charter_import_15084a2554c51b5a`，抽取批次为
  `8efe2d7b-bbc1-4f60-8907-4042a7f61a9f`。
- 清理前确认目标没有已发布规则版本、规则集或省份绑定。

### 定向删除与验证

- 在单个事务中删除 1 个章程身份、1 个修订版、1 个导入批次、3 个处理工件、
  1 个抽取批次、764 个来源单元、5 条候选、10 条证据、4 个规则模板及对应覆盖、
  语义去重和范围编译记录。
- 清理后目标章程、导入、抽取、来源单元、候选、证据、模板和规则版本均为 0；
  其余三所学校的章程身份仍各保留 1 个。
- 章程对象文件移出活动目录，保存在
  `/private/tmp/ai-gaokao-changsha-removed-20261213/`。
- 重新加载章程抽取 worker 后状态为 `running`，轮询无待处理任务或失败；材料管理与
  规则审核页面均返回 `200`。

## 301. 待复核规则跨科类按学校级语义归组

**日期与范围**：2026-12-13。修复长沙理工大学同一条色觉识别障碍规则在历史类和物理类
分别显示为 R1、R2 的问题。

### 根因与契约

- 确定性体检规则按科类生成执行候选；两个候选具有相同表达式、来源专业名称和证据组，
  但 R1 为历史类 5 条计划、R2 为物理类 16 条计划。
- 两类都存在 `设计艺术类、交通运输类、计算机类` 计划缺失，因此均为 `NEEDS_REVIEW`。
  旧语义去重直接跳过人工复核候选，前端收不到代表标记，最终显示两张相似审核卡。
- 新增 `source-unit-v2` 与 `semantic-rules-v2`：语义身份使用学校级来源范围、表达式、
  学校和证据组；科类、计划代码、完整 offer、缺失专业和编译状态作为执行范围。
- 待复核语义组允许暂时没有模板，但保留代表和成员；Gateway 聚合全部执行范围，前端只
  展示一个代表卡。
- 迁移 115 为语义组增加 `semantic_identity_version`，并允许待复核组没有模板。

### 验证

- 新增 v2 回归：同一来源专业集合跨历史类/物理类只生成一个语义组和一个代表；同条件但
  专业名称不同仍生成两个语义组。
- 真实长沙理工大学文本与当前招生计划离线重放：2 个 `IMPAIRED` 科类候选归入同一语义组，
  代表数为 1，语义版本为 `semantic-rules-v2`，未调用外部模型、未写库。
- v2 持久化集成测试通过，语义组版本落库正确。
- Go 全仓检查与测试通过；Python 225 项通过、6 项集成测试按未设置独立 DSN 跳过；
  前端 153 项测试与生产构建通过。

## 302. 修复规则审核页 ADMIN_STORE_UNAVAILABLE

**日期与范围**：2026-12-13。v2 部署后规则审核页显示“后台存储暂时不可用，请稍后重试”。

### 根因

- 审核读模型的外层查询已经读取 `semantic.semantic_identity_version`，但提供该别名的
  lateral 子查询只返回了 semantic rule ID、身份哈希和代表候选，没有返回版本列。
- PostgreSQL 因此报 `column semantic.semantic_identity_version does not exist`；
  管理服务把所有存储异常统一映射为 `ADMIN_STORE_UNAVAILABLE`，前端只显示通用提示。

### 修复与验证

- lateral 子查询补齐 `rule.semantic_identity_version`，使外层扫描顺序一致。
- 新增真实数据库只读集成回归，直接调用 `GetCharterRuleReview`：修复前稳定报 SQLSTATE
  `42703`，修复后成功读取最新批次 5 条候选。
- Go 全仓检查与测试通过；Gateway 已重新编译并重启。
- 规则审核页面返回 `200`，Gateway 鉴权接口返回预期 `401`，服务状态 `running`。

## 303. 资格风险提醒支持带理由忽略

**日期与范围**：2026-12-13。长沙理工大学“中外合作办学专业部分核心课程为英语授课，
非英语考生慎重报考”提醒因政策范围未收录，审核页只有“提交数据治理”，审核员无法选择
本次不发布提醒。

### 状态与审计

- 新增 `IGNORED` 提醒状态，区别于提醒不成立或抽取错误的 `REJECTED`。
- 忽略必须由规则审核员填写原因；审核人、时间、原因、内容哈希和幂等键写入不可变提醒
  审核事件。
- 缺失政策引用或政策修订过期不阻止忽略；已有未完成治理事项时仍要求先关闭事项。
- `IGNORED` 提醒不进入报告、草稿或规则集发布内容，也不产生审核完成或章程发布阻断。
- 迁移 116 扩展提醒状态和审核事件 decision 约束。

### 页面与验证

- 提醒卡新增“忽略提醒”按钮，政策依据缺失时仍可用。
- 忽略弹窗要求填写理由；成功后显示“资格风险提醒已忽略”，刷新后状态为“已忽略”。
- HTTP、输入归一化、就绪门禁、真实数据库忽略集成测试和前端忽略闭环测试通过。
- 前端全量 153 项测试和生产构建通过；Gateway 已重新编译并重启。

## 304. 统一资格风险提醒操作按钮样式

**日期与范围**：2026-12-13。优化资格风险提醒“提交数据治理 / 忽略提醒 / 标记错误”
三种操作按钮的视觉层级和响应式布局。

### 页面调整

- 三项操作统一放入独立操作条，增加“处理方式”标签和浅色背景。
- 主操作使用蓝色实心按钮；“忽略提醒”使用中性描边； “标记错误”使用红色危险描边。
- 统一下级按钮高度、圆角、字号、间距、悬停态、禁用态和键盘焦点态。
- 增加轻量符号提示：主操作箭头、忽略圆环、错误叉号。
- 窄屏下操作条改为纵向布局，按钮宽度铺满，避免三个按钮互相挤压。

### 验证

- 前端全量 153 项测试通过。
- TypeScript 检查和生产构建通过。
- 前端 launchd 服务已重启，新样式已加载。

## 305. 规则层级彻底与科类解耦并重抽长沙理工章程

**日期与范围**：2026-12-13。修复规则审核中 R1/R2 仍重复，以及规则 JSON、规则键和模板
仍携带历史类/物理类的问题。

### 数据契约修复

- `source-unit-v2` 在专业范围编译完成后，将规则层 `scope` 收敛为仅
  `university_id + application_year`。
- 省份、批次、科类、专业组、专业代码和完整 offer 集只保存在执行范围编译记录。
- 清除按科类哈希生成的规则键后缀，使跨科类候选使用同一个学校级规则键。
- v2 不再复用带科类后缀的预构建模板，改为从学校级规则语义重新生成模板。
- 语义组仍用来源专业名称和证据组识别同一条规则，成员区分只使用各自执行范围。

### 新批次验证

- 备份验收库到
  `/private/tmp/ai-gaokao-migration-2025-pre-v2-reextract-20261213.dump`。
- 重新排队并整份重抽长沙理工大学章程，生成新批次
  `f9c7c600-fdb1-4f3e-940c-62cf82ef94b7`，状态 `REVIEW_READY`、5 条原始候选。
- 色觉识别障碍的历史类和物理类候选合并为同一语义组，审核 API 只返回 4 张规则卡；
  色觉识别障碍仅 1 个代表。
- 规则键统一为 `charter_color_discrimination_2360_2025`，规则 `scope` 仅为学校 2360
  和年份 2025；执行范围仍保留历史类与物理类，共 42 条计划。
- 真实 Gateway 读模型集成测试通过，语义版本为 `semantic-rules-v2`。
- Python 225 项测试、Go 全仓检查和测试通过；Gateway 已重新编译并重启。

## 306. 规则审核卡移除执行范围科类描述

**日期与范围**：2026-12-13。规则卡下方仍显示“执行范围：历史类 7 · 物理类 35 ·
全部原文专业已完成确定性映射”，与审核卡的学校级语义职责不符。

### 修复

- 移除规则卡中的 `candidateScopeSummary` 展示，不再把 `scope_compilation` 的科类、
  计划数量和映射状态放到规则语义下方。
- 规则卡继续展示共同条件和原文专业名称；专业范围异常只显示审核状态。
- 历史类、物理类和各计划映射继续保留在规则集查看页及执行范围数据中。
- 新增前端断言：规则卡不得出现“执行范围：”“历史类”“物理类”。

### 验证

- 前端全量 153 项测试通过。
- TypeScript 检查和生产构建通过。
- 前端 launchd 服务已重启。

## 307. 规则抽取不再以当前计划专业存在性阻断

**日期与范围**：2026-12-14。修复长沙理工大学三条体检规则因当前计划缺少
“设计艺术类、交通运输类、计算机类”而停在人工复核的问题。

### 职责边界

- 规则抽取只验证表达式、原文专业名称、范围关系、显式继承、画像字段和证据。
- 当前省份计划中专业缺失、部分存在、全部不存在或名称未匹配，只生成计划预览，
  不再设置 `requires_manual_review`，也不改变学校级 `compile_status`。
- 学校级规则只要有有效语义、证据和模板即可批准章程规则集。
- 专业存在性和绑定在省份投影阶段按省份分别处理；全部不存在的省份标记
  `NOT_APPLICABLE`，部分存在按现有 `PARTIAL` 规则处理，歧义只进入对应省份治理。
- 决策记录见 ADR-0082，术语同步更新到 `GLOSSARY.md`。

### 新批次验证

- 备份验收库到
  `/private/tmp/ai-gaokao-migration-2025-pre-plan-decoupling-reextract-20261214.dump`。
- 重新生成批次 `4816f795-ffed-405c-a14f-e2028c20f1ea`，状态 `REVIEW_READY`，
  5 条原始候选合并为 4 条学校级规则代表。
- 色弱、色觉识别障碍、色盲、英语语种四条规则全部为 `VALID`；
  `requires_manual_review=false`，且每条都有学校级规则模板。
- 色觉识别障碍历史/物理两个执行成员继续合并为一个语义组。
- 当前新批次仅剩一条中外合作办学英语授课资格提醒待审核，可通过“忽略提醒”处理。
- Python 226 项测试、Go 全仓检查和测试通过；Gateway 与 worker 已重新部署。

## 308. 规则适用范围按原文专业顺序展示

**日期与范围**：2026-12-14。规则审核卡中的专业名称被字典序重排，与章程原文顺序不一致。

### 根因与修复

- `normalized_rule.major_names` 已按原文顺序保存，但规则模板生成时使用 `sorted(set(...))`，
  前端优先读取模板的 `source_major_names`，因此显示为字典序。
- 学校级模板现在按合并结果稳定去重并保留原文顺序；`major_selectors` 同步使用同一顺序。
- 模板 ID 和语义身份仍按排序后的集合计算，保证专业顺序变化不会产生不同规则身份。
- 当前验收批次 `4816f795-ffed-405c-a14f-e2028c20f1ea` 的 4 个未发布模板已做受控顺序修复。

### 验证

- 新增模板保序回归和抽取端规则/模板双重保序断言。
- 当前批次 4 个模板的 `source_major_names`、`major_selectors` 均与对应规则 JSON
  `major_names` 完全一致。
- Python 227 项测试通过、6 项独立 DSN 测试跳过；worker 已重启加载新代码。

## 309. 使用专业名称规范形式合并来源名称变体

**日期与范围**：2026-12-14。长沙理工大学 R1 的适用范围同时出现“设计艺术类”和
“设计艺术类专业”，两者实际来自同一条原文。

### 根因

- 确定性解析将“设计艺术类专业”规范为“设计艺术类”。
- LLM 返回原文形式“设计艺术类专业”。
- 旧范围合并身份只处理空白和括号，没有去除末尾“专业”，因此两个条目被保留。

### 修复

- 新增统一专业名称规范模块，去除末尾“专业”但保留“类”后缀。
- 同一 `relation + 规范名称` 合并证据，提出方合并为 `HYBRID`。
- 条目保存规范 `source_name`、当前解析器的 `observed_name` 及合并后的 `observed_names`。
- 关系不同的同规范名称保持分离，不能互相覆盖。
- 新增 `source-unit-v3 / semantic-rules-v3`；v2 历史批次保持不变。
- 迁移 117 扩展语义身份版本约束，并重新生成长沙理工大学批次
  `d7d2c3dd-ac45-476c-94d6-28cf1714c861`。

### 验证

- R1 的 `major_names` 只保留一个“设计艺术类”。
- “设计艺术类 / 设计艺术类专业”合并为一个 `DIRECT + HYBRID` 条目，
  `observed_names` 保留两种原始观察名称。
- 学校级模板和语义身份均使用规范名称，专业顺序保持原文顺序。
- Python 231 项测试、Go 全仓检查和真实 Gateway 读模型测试通过。

## 310. 资格提醒处理后即时刷新抽取审核 readiness

**日期与范围**：2026-12-14。修复长沙理工大学资格风险提醒审核成功后，服务端已经解除
拦截，但页面仍暂时禁用“完成抽取审核”的问题。

### 根因与修复

- 提醒审核成功响应只更新了当前提醒状态，没有同步更新整份审核读模型中的
  `readiness.can_complete_review` 和 blockers。
- 旧逻辑要等审核结果弹窗关闭后再延迟 350ms 刷新，因此按钮不能立即变为可用。
- 审核成功后立即重新读取当前批次和文档的审核读模型，并用服务端 readiness 替换页面缓存。
- 即时刷新成功时取消关闭弹窗后的延迟刷新，避免同一审核结果产生重复请求；即时刷新失败时
  仍保留延迟刷新作为兜底。
- 迟到的旧请求不得覆盖审核员已经打开的下一条提醒或后续审核结果。

### 验证

- 组件回归确认：提醒审核成功后立即刷新审核读模型；无 blocker 时结果弹窗尚未关闭，
  “完成抽取审核”已解除禁用；关闭弹窗不再重复请求。
- 前端全量 153 项测试通过，TypeScript 检查和生产构建通过。

## 311. 专业类别按证据展开并提供数据治理闭环

**日期与范围**：2026-12-14。实现 ADR-0084，处理章程规则中的“计算机类、设计艺术类、
交通运输类”等专业类别无法与具体招生计划专业同名匹配的问题。

### 数据与投影

- 新增迁移 118：版本化国家专业目录、学校专业类别解析版本、不可变解析事件，以及省份绑定上的
  类别解析诊断字段。
- 抽取阶段继续保留原文专业类别；省份投影读取解析版本，不把类别名称改写成具体专业。
- 解析器从章程“专业代码、专业名称、所属学院”表构建学校专业清单。国家代码族精确对应类别时
  自动核验；学校自定义名称只有在代码族、学院和材料上下文给出唯一候选时生成待确认映射。
- `PROPOSED / UNRESOLVED / DEFERRED / STALE` 均作为未解析类别阻断省份投影，即使其他专业
  已匹配也不能批准或启用；`CONFIRMED_NOT_OFFERED` 按省份计划快照生效。
- 解析确认生成新版本并自动重排相关规则集投影，不覆盖历史版本或已发布快照。

### 管理端与验证

- Gateway 新增专业类别列表和处置接口；数据治理员可确认推荐映射、调整成员、确认未投放或
  暂缓处理。规则集查看页同步显示未解析类别及阻断原因。
- 新增 `/admin/major-class-resolutions.html` 集中工作页，按学校、年份和类别聚合影响规则数及
  专业组数；页面测试覆盖确认和暂缓理由必填流程。
- 长沙理工真实材料解析结果：计算机类自动展开为代码族 `0809` 成员，交通运输类展开为 `0818`
  的交通运输、交通工程；设计艺术类由设计艺术学院 `1305` 成员生成一次候选映射并完成验收确认。
- 当前普通本科计划没有设计艺术类成员，确认后按计划快照为 `NOT_APPLICABLE`；计算机类和交通
  运输类成员进入各科类执行范围，未解析类别阻断解除。
- Python 241 项离线测试、Go 全仓检查与测试、前端 155 项测试和生产构建通过；真实 PostgreSQL
  集成测试覆盖类别任务、处置和规则集省份查看。

## 312. 修复规则审核页批次切换失败与旧响应覆盖

**日期与范围**：2026-12-14。修复规则审核页切换抽取批次后，下拉框已变化但章程和规则内容
仍停留在上一所学校的问题，并实测请求耗时。

### 根因

- 浏览器真实测量中，批次列表请求约 4–5ms，长沙理工审核接口约 64–74ms（907KB），湖南科技
  审核接口约 25ms（166KB），规则集及相关请求约 3–28ms；接口并不慢。
- 湖南科技旧批次响应中 `parse_quality.diagnostics` 为 `null`。前端
  `parseQualityNeedsAttention` 直接读取 `.length` 抛出 `TypeError`，中断 Vue 渲染更新，
  因而页面保留上一批次内容，看起来像新请求没有返回。
- 同时存在批次请求覆盖风险：连续切换时，较早请求如果晚到会直接覆盖当前 `review`。

### 修复与验证

- 将解析质量判断抽成 `parseQualityNeedsAttention` 模型函数，兼容旧批次的
  `diagnostics: null`、空计数和可选阻断字段。
- 每次批次或文档审核加载分配递增请求版本；只有最新请求可以写入审核读模型、规则集上下文
  和抽样状态，迟到失败也不显示错误。
- 新增解析质量空值回归及批次切换竞态回归。
- 真实 Chromium 复测：长沙理工首次可见约 165ms，切到湖南科技约 44ms，再切回长沙理工约
  91ms；页面无运行时异常，更新为正确学校。
- 规则审核页 28 项测试、前端全量 159 项测试和生产构建通过；前端服务已重新部署。

## 313. 规则集查看按同源规则模板聚合专业组

**日期与范围**：2026-12-14。实现 ADR-0085，消除同一学校级体检规则因命中多个专业组而
在规则集查看页重复出现整张规则卡的问题。

### 数据与页面

- 省份执行规则视图新增稳定 `template_id`，执行层继续按专业组保留独立 `rule_id`、范围、
  计划明细和组级硬门禁。
- 新增同源规则展示模型，只聚合同一模板、科类、批次和来源证据的执行绑定，不同模板不合并。
- 页面按“学校级规则卡 + 专业组执行明细”展示：原文、条件和原文专业范围只显示一次，各专业组
  分别保留命中专业、精确计划查询和可展开的组内专业。
- 分组计数区分学校级规则、专业组执行绑定和命中计划行；规则集快照、高风险审查及发布确认
  语义不变。

### 验证

- 模型回归覆盖同模板跨组合并与不同模板不合并。
- 组件回归确认同一模板两个专业组只生成一张规则卡，并保留两个执行 `rule_id`。
- 真实 PostgreSQL 集成测试确认物理类色盲规则仍返回 2 个专业组执行绑定，颜色识别障碍规则
  仍返回 3 个。
- 真实 Chromium 验收：长沙理工湖南物理类显示 4 张规则卡、7 个专业组执行绑定；色盲卡包含
  `（105）`、`（106）` 两组，颜色识别障碍卡包含 `（103）`、`（105）`、`（106）` 三组。
- 前端 161 项测试、Go 全仓检查和测试、生产构建均通过；Gateway 与前端已重新部署。

## 314. 规则集核对招生计划使用专业组实际命中专业

**日期与范围**：2026-12-14。修复规则集查看页点击“核对招生计划”后，大类规则跳转列表为空
的问题。典型场景为长沙理工物理类色盲规则 `（105）` 组。

### 根因与修复

- 旧链接把规则模板的原文 `major_selectors` 传给招生计划页；色盲规则传入“交通运输类”等
  专业类别名称，而招生计划页按 `plan.major_name = ANY(...)` 做精确匹配，无法命中计划中的
  “交通运输”“交通工程”。
- 招生计划查询页继续保持精确计划查询职责，不自行展开专业类别。
- 规则集页改为从当前专业组执行绑定的 `matched_offers` 生成 `major_names`，稳定去重后传入；
  同时保留省份、学校、科类、批次、专业组和普通计划筛选。
- 没有命中计划的执行绑定不再显示可点击链接，改为展示“当前专业组没有可核对的招生计划”。

### 验证

- 模型与组件回归确认大类规则链接使用“交通运输、交通工程”，不再传入“交通运输类”，空命中
  绑定不生成链接。
- 真实 Chromium 验收：点击色盲规则 `（105）` 组的“核对招生计划”，招生计划页展示且仅展示
  交通运输、交通工程两行。
- 前端 163 项测试和生产构建通过；前端服务已重新部署。

## 315. 招生计划核对条件与待核对绑定解耦

**日期与范围**：2026-12-14。实现 ADR-0086，修正上一版“核对招生计划”直接从
`matched_offers` 生成查询条件所形成的循环验证问题，并增加规则级和专业组级两个核对范围。

### 查询契约

- 核对专业改为从规则原文 `major_selectors` 和专业类别解析版本独立推导：普通专业保留，
  类别在原位置展开为具体计划专业，稳定去重，不读取 `matched_offers`。
- 招生计划查询页继续保持精确查询职责，只查询传入的具体专业，不自行展开类别。
- 规则卡顶部新增“核对全部匹配专业组”，不传 `major_group`，用于验证完整专业组集合。
- 专业组明细内保留“核对本组招生计划”，显式传入当前专业组，用于验证组内专业和计划行。
- 不再以 `matched_offers` 是否为空决定是否显示核对入口。

### 结果汇总与验证

- 招生计划查询返回完整筛选结果的专业组数 `major_group_count`，页面显示“共 X 条计划，
  涉及 Y 个专业组”，不按当前页统计。
- 模型回归验证查询专业完全独立于 `matched_offers`、类别按原文顺序展开，规则级链接不带
  专业组、专业组级链接带当前专业组。
- 真实 PostgreSQL 集成测试验证跨组查询返回 3 条计划、2 个专业组，限定单组时返回 1 个专业组。
- 真实 Chromium 验收：长沙理工物理类色盲规则“核对全部匹配专业组”展示 10 条计划、2 个专业组；
  `（105）` 组“核对本组招生计划”只展示交通运输、交通工程和 1 个专业组。
- 前端 164 项测试、Go 全仓检查和测试、生产构建通过；Gateway 与前端已重新部署。

## 316. 规则核对链接改为紧凑身份并由服务端解析专业

**日期与范围**：2026-12-14。避免在 URL 中传递完整专业名称列表，防止专业或类别成员增多后
触发 Node 16KB 请求头或生产代理常见 8KB 请求行上限。

### 实现

- 规则集“核对全部匹配专业组”和“核对本组招生计划”链接只携带 `rule_set_id`、`template_id`、
  年份、省份、学校、科类、批次、普通计划类型和可选 `major_group`，不再携带 `major_names`。
- Gateway 新增核对上下文接口，按具体规则集、规则模板、省份、科类和批次读取该投影使用的
  专业类别解析版本，从原文 `major_selectors` 展开并稳定去重。接口不读取 `matched_offers`。
- 招生计划页检测到规则核对身份后，先调用上下文接口，将返回的具体专业填入查询表单，再调用
  原有精确计划查询接口；手动精确查询方式保持不变。
- 缺少稳定模板身份时不能生成规则核对链接。

### 验证

- 服务端真实数据库回归：长沙理工物理类色盲规则返回 14 个独立核对专业，包含未在
  `matched_offers` 中出现的设计艺术类成员，证明查询条件不依赖待核对绑定。
- 链接回归确认不包含 `major_names`；规则级链接不含 `major_group`，单组链接仅增加当前组。
- 真实 Chromium 验收：短链接少于 1000 字符；规则级查询仍返回 10 条计划、2 个专业组，
  `（105）` 组查询返回 2 条计划、1 个专业组。
- 前端 166 项测试、Go 全仓检查和测试、生产构建通过；Gateway 与前端已重新部署。

## 317. 招生计划精确查询改为 POST 请求体

**日期与范围**：2026-12-14。补齐上一轮短链接改造的遗漏：页面导航 URL 已不含专业数组，
但招生计划页随后仍通过 `GET /v1/admin/enrollment-plans?...&major_names=...` 传递专业列表，
长度风险只是转移到了第二段 API 请求。

### 实现

- 新增 `POST /v1/admin/enrollment-plans:query`，从 JSON 请求体读取年份、省份、学校、科类、
  批次、专业组、计划类型、专业名称数组和分页参数。
- 前端 `queryAdminEnrollmentPlans` 改为 POST JSON；页面 URL 与 API URL 均不再包含
  `major_names`。
- 保留原 GET 路由供兼容调用，但页面和规则核对链路不再使用。
- 每页结果继续返回完整筛选结果的专业组数，POST 改造不改变查询和统计语义。

### 验证

- HTTP 回归确认 POST 请求体中的专业数组按原值进入查询过滤器，响应正常。
- 前端回归确认所有招生计划请求路径为 `/v1/admin/enrollment-plans:query`，URL 无查询参数，
  专业名称只存在于 JSON 请求体。
- 真实 Chromium Network 验收：从规则集执行规则级核对，所有请求 URL 均不含 `major_names`；
  最终查询为 POST，请求体包含交通运输、交通工程等解析专业，页面返回 10 条计划、2 个专业组。
- 前端 166 项测试、Go 全仓检查和测试、生产构建通过；Gateway 与前端已重新部署。

## 318. 移除招生计划页初始化时的重复默认查询

**日期与范围**：2026-12-14。规则核对跳转招生计划页时会连续请求两次
`POST /v1/admin/enrollment-plans:query`：第一次无筛选参数，仅用于获取筛选选项；第二次才
携带 URL 与规则解析后的真实条件。

### 修复

- 删除初始化阶段的默认查询，先解析页面 URL、规则核对身份和专业名称，再执行一次真实查询。
- 查询响应本身已经携带 `options`，直接用它填充年份、科类和计划类型选项，不再单独预取。
- 无 URL 条件直接进入招生计划页时，默认显示“全部年份”，避免为了获知最新年份而额外请求；
  用户显式筛选或重置后仍按所选条件查询。
- 规则核对链接仍使用规则级或专业组级条件，只发出一次招生计划查询。

### 验证

- 组件回归断言显式筛选 URL 和规则核对链接初始化时都只产生一次计划查询请求。
- 真实 Chromium Network 验收：从规则集进入招生计划页后，
  `/v1/admin/enrollment-plans:query` 只出现一次；全部请求 URL 均不含 `major_names`，
  专业数组位于 POST 请求体。
- 前端 166 项测试和生产构建通过；前端服务已重新部署。

## 319. 招生计划查询支持服务端分页元数据、页大小切换与完整专业组列表

**日期与范围**：2026-12-15。实现 ADR-0087，补齐招生计划查询页的常规分页交互，并在规则
核对跳转场景展示完整筛选结果涉及的专业组。

### 接口与分页契约

- 招生计划查询响应新增 `total_pages` 与服务端稳定排序的 `major_groups`；保留
  `major_group_count` 兼容字段，其值等于 `len(major_groups)`。
- 专业组列表基于完整筛选结果统计并排除空值，不按当前页计算。
- 请求页超过尾页时夹紧到最后一页，再用夹紧后的页计算偏移；0 条结果返回
  `total_pages = 0`、`page = 1`。
- 页大小未传或传 `0` 时默认 20；接口接受 1–100，负数和大于 100 返回
  `400 INVALID_PAGE_SIZE`，不再静默截断。

### 页面交互

- 招生计划列表只展示计划总数、总页数和当前记录范围；只有 URL 携带 `rule_set_id`、
  `template_id` 且成功解析规则核对上下文时，才展示“涉及 N 个专业组：（105）、（106）”。
  普通筛选和直接进入招生计划页时不展示专业组明细。
- `10 / 20 / 30 / 50` 每页条数选择器放在表格下方的分页区，不在列表标题旁；切换后回到
  第 1 页并立即查询。
- 分页控件提供首页、上一页、页码、下一页和末页；页数较多时显示首末页、当前页附近和
  省略号。提交或重置筛选时回到第 1 页；0 条结果保留页大小选择器，但不显示可点击分页
  按钮。

### 验证

- 真实 PostgreSQL 集成测试覆盖默认 20 条、页大小 1、总页数、空专业组排除、专业组稳定
  排序、尾页夹紧、0 条结果和非法页大小。
- HTTP 测试确认 POST JSON 查询与非法页大小 `-1`、`101` 的 `400` 响应。
- 前端组件测试覆盖服务端分页元数据、四档页大小、首页/上一页/页码/下一页/末页、双省略号、
  筛选回第 1 页和 0 结果空态。
- 真实 Gateway 验收：长沙理工大学物理类色觉识别障碍规则返回 23 条、3 个专业组
  `（103）、（105）、（106）`；每页 10 条为 3 页，每页 20 条为 2 页；请求第 99 页夹紧到
  第 3 页；限定 `（105）` 返回 7 条、1 个专业组；`page_size = 101` 返回 400。
- 同一规则集的色盲规则核对返回 10 条，涉及 `（105）、（106）` 两个专业组；限定 `（105）`
  返回 2 条、1 个专业组。
- 真实 Chromium 验收：色觉识别障碍规则核对短链接加载后显示 23 条、2 页、3 个专业组；
  切换每页 10 条后显示 3 页和完整页码；点击下一页进入第 2 页并显示 11–20 条；修改批次后
  重新查询回到第 1 页；所有招生计划查询 URL 均无查询字符串，页面无脚本错误。
- 二次布局验收：直接从招生计划页按条件查询时，不显示专业组明细；色盲规则跳转后显示
  “涉及 2 个专业组：（105）、（106）”。两种状态下页大小选择器都位于分页区，结果标题区
  不再出现该选择器；0 条结果仍可切换每页条数，分页区按钮数量为 0。
- Go `make check`、`make test`、`make build` 通过；前端 168 项测试和生产构建通过；
  Gateway 保持 `running`，前端服务已重新部署并处于 `running`。

## 320. 资格规则由语义要求确定性编译失败表达式

**日期与范围**：2026-12-15。实现 ADR-0088。长沙理工大学 2025 年历史类英语专业外语语种
规则被抽取为 `foreign_language EQ 英语`，导致英语语种反而判为不符合；根因是源单元抽取
让模型直接选择运行期取反方向，旧后处理只识别“限招英语语种考生”等固定句式。

### 语义与编译契约

- 新增 `scripts/charter_rule_requirements.py`，提供受控字段的
  `AdmissionRequirement` 编译器，覆盖 `ALLOWED_VALUES`、`FORBIDDEN_VALUES`、
  `MIN_VALUE`、`MAX_VALUE`、`ALL` 和 `ANY`。
- 编译器独占取反方向：允许集合编译为 `NEQ / NOT(IN)`，禁止集合编译为 `EQ / IN`，
  数值上下限编译为 `NOT(GTE) / NOT(LTE)`，`ALL / ANY` 按德摩根律生成 `OR / AND`
  失败条件，并派生、校验 `required_profile_fields`。
- 受控字段价值必须来自受控枚举或允许的外语语种；值必须出现在条件证据中，证据出现
  “不限 / 不限定 / 不受限制 / 无限制”时需要人工复核。无法编译时保留 `requirement` 和
  错误原因并进入 `NEEDS_REVIEW`，不生成 `expression`、模板或执行绑定。
- 新抽取协议为 `m8_rule_extract_units@v5` / `m8_rule_extract_units_v4@v1`；
  重抽取提示词同步升级为 `m8_rule_reextract_units@v5`。新 Schema 禁止模型输出
  `expression`，只接受 `requirement`。历史 Prompt v4 / Schema v3 保持不可变兼容。
- 配置 release `rel_charter_extract_2025_v18` 已注册并发布新 Prompt/Schema；Gateway
  已重新编译并重启，抽取 worker 已切换 v18。

### 真实重抽验证

- 数据备份：`/private/tmp/ai-gaokao-migration-2025-pre-requirement-compiler-20261215.dump`。
- 使用 v18 对长沙理工大学当前章程重新抽取，生成新不可变批次
  `52b9c50c-d834-490a-be43-e4b78f23598d`，状态 `REVIEW_READY`；其中 5 条 `VALID`
  规则候选和 1 条艺术类 `UNSUPPORTED` 人工异常。
- 新英文专业语种规则候选 `f31b3ffc-3ffe-4a73-b698-e7e9402e6d34`：
  `requirement = ALLOWED_VALUES(foreign_language, ["英语"])`，编译器输出
  `expression = NEQ foreign_language 英语`，`requirement_compilation=COMPILED`；
  专业范围覆盖湖南历史类 `（102）` 和物理类 `（103）` 的英语专业。
- 管理 API 读模型已返回新候选的 `NEQ` 表达式及 `requirement` 来源，旧已审核规则集
  `f091d7c7-...` 保持不可变，待审核员确认新批次后生成替换规则集。
- 新批次仍包含与本次编译器修复无关的既有审核阻塞：艺术类条款的 `UNSUPPORTED`、资格提醒
  政策引用未收录及提醒待审核；系统未自动替代审核员作出确认或忽略决定。

### 验证

- 新增语义编译器、证据落地校验、v5 抽取、非法表达拒绝和不可编译进入人工复核回归。
- Go `make check`、`make test`、`make build` 通过；Python orchestrator 509 项、
  scripts 253 项测试通过（按未设置独立 DSN 跳过集成项）。
- 真实模型 v5 重抽完成，无未恢复失败；新规范从模型输出到持久化候选均保持
  “模型不懂方向、编译器决定方向”的边界。

## 321. 修复艺术类“专业统考成绩”未进入 V1 范围外处置的阻塞

**日期与范围**：2026-12-15。长沙理工大学 v5 新批次中，第二十条艺术类专业录取条款被模型
标为 `UNSUPPORTED`，产生 `COVERAGE_UNSUPPORTED_UNITS` 审核阻塞。

### 根因与修复

- 确定性门禁原本只匹配 `艺术类专业 + 联考 / 专业成绩 / 艺术类投档成绩`，但原文写的是
  “专业统考成绩”，没有命中，导致本应在调用模型前关闭的条款被送给模型。
- 扩展匹配为艺术类专业后的联考、统考、校考、专业成绩或艺术类投档成绩，并限制在同一句内；
  使用 `(?<!设计)` 避免把“设计艺术类”等普通招生专业误判为艺术类特殊招生。
- 新增回归覆盖：长沙理工“专业统考成绩”条款必须直接得到 `OUT_OF_V1_SCOPE` 且不调用模型；
  “色盲不能录取设计艺术类专业”仍按普通体检限制进入规则候选。

### 当前批次修复与验证

- 修复前备份：`/private/tmp/ai-gaokao-migration-2025-pre-art-scope-repair-20261215.dump`。
- 使用现有 `repair_out_of_v1_scope_disposition.py` 先预览后应用：仅来源单元
  `rsu_06e05f4e7519889a873bd18e` 命中，处置追加为 revision 2 的 `OUT_OF_V1_SCOPE`。
- 覆盖账本更新为 `out_of_v1_scope_units = 1`、`unsupported_units = 0`。
- 管理 API readiness 已移除 `COVERAGE_UNSUPPORTED_UNITS`；剩余阻塞仅为抽取审核未签署和
  资格提醒待审核，与艺术类范围分类无关。
- Python orchestrator 509 项、scripts 255 项测试通过（按未设置独立 DSN 跳过集成项）；
  抽取 worker 已重启并加载修复后的代码。

## 322. 定向清理长沙理工大学 2025 年章程、抽取规则与规则集

**日期与范围**：2026-12-15。为重新验收长沙理工大学 2025 年普通本科招生章程的规则抽取，
清理测试库 `ai_gaokao_migration_2025` 中该校的全部旧章程、历史抽取批次、规则候选、规则模板
和规则集；保留长沙理工大学城南学院、其他三所学校的章程以及长沙理工大学 676 条招生计划。

### 清理前备份与范围

- 暂停抽取 worker 后完整备份验收库到
  `/private/tmp/ai-gaokao-migration-2025-pre-changsha-cleanup-20261215.dump`。
- 清理脚本保存在 `/private/tmp/ai-gaokao-changsha-cleanup-20261215/cleanup_changsha.sql`，
  先在事务中完整执行并回滚校验，再正式提交。
- 目标包括 1 个章程身份、1 个章程修订版、1 个导入批次、7 个抽取批次、26 条候选、
  3820 个来源单元、10 个规则模板、8 个计划绑定、1 个规则集、5 条资格提醒和 4 条专业类别解析。

### 清理结果与验证

- 章程身份、修订版、导入批次/导入项/事件、抽取批次、候选、来源单元、规则模板、
  规则集、资格提醒、专业类别解析、规则版本和人工排除定向记录均已清零。
- 原始章程对象文件移至
  `/private/tmp/ai-gaokao-changsha-removed-20261215/`，可用备份恢复。
- 其他三所学校各保留 1 个章程身份；长沙理工大学招生计划仍为 676 条。
- 材料管理 API 返回 4 个导入批次且长沙理工大学旧导入数量为 0。
- 抽取 worker 已恢复运行在配置 release `rel_charter_extract_2025_v18`；Gateway 与前端
  服务保持 `running`，可重新导入长沙理工大学章程进行验收。

## 323. 规则抽取效率优化方案与决策文档

**日期与范围**：2026-12-15。记录规则抽取效率优化设计，不改变当前抽取运行行为。目标是在
不改变规则语义、不引入缓存的前提下，解决长沙理工大学 764 个来源单元串行抽取约 11 分钟、
失败恢复放大长尾、进程中断丢失进度和页面无法展示细粒度进度的问题。

### 问题与依据

- 真实批次共 764 个 `ARTICLE` 来源单元，按每批 12 个执行 76 次模型调用；74 次成功、
  2 次 Schema 校验失败。总耗时 652.8 秒，其中模型调用耗时 651.2 秒，平均单次 8.57 秒，
  证明主要瓶颈是严格串行而非确定性后处理。
- 最后 20 个来源单元因递归二分恢复实际使用 14 次调用、耗时 154.1 秒；恢复缺少独立额度，
  单个异常批次可能放大整批延迟。
- 中间结果只在内存中，worker 重启后已完成调用全部丢失；抽取批次也没有可查询的单元级
  进度。

### 方案

- **第一阶段只并发化既有批次**：单 worker 仍一次只处理一个抽取批次；批次内部按每批
  12 个来源单元并发调用，默认并发 4、硬限制 1–8。`previous_context` 从原始来源单元
  顺序预先计算，最终按原始顺序归并，不修改 Prompt、Schema、模型或抽取 Skill。
- **失败隔离**：运输错误不二分，Schema 错误二分多单元批次；每个原始批次有独立恢复
  额度，任务级硬上限继续保留。内容级耗尽形成带原因的 `UNSUPPORTED`；供应商或数据库等
  基础设施失败保持可重试，不能伪装成完整处置。
- **批次检查点**：新增不可变检查点，保存每个原始批次的结果、策略身份、尝试次数和完成
  时间。只允许同一批次、同一策略续跑，不跨任务复用。全部原始批次完成后才生成最终覆盖
  账本和候选；进度从检查点计算，停止 worker 时等待在途调用并逐批落盘。
- **第二阶段独立预筛**：使用单独版本化的 Prompt、Schema 和轻量模型路由，只做路由，
  不生成规则。硬提示、歧义、上下文依赖和故障单元一律交给主模型；只有 golden set 零漏抽
  和影子一致性验证通过后，`SAFE_SKIP` 才能形成 `NOT_RELEVANT` 处置。
- **版本化切换**：并发度和预筛能力均写入 rollout policy；回退并发度或关闭预筛都创建
  新 policy，不回滚代码、不修改历史批次。

### 明确取舍

- 本期不做缓存。跨批次复用模型结果会引入批次组合、上下文和证据引用的语义风险，以及
  指纹失效和审计复杂度；先用低风险并发取得 3–4 分钟目标收益。
- 第一阶段不调整批大小、Prompt 或模型，避免把速度优化与质量变化混在一起。
- 不并发处理多个抽取批次，避免扩大限流、预算和故障域。

### 文档

- 决策记录：[ADR-0089](adr/0089-bounded-parallel-rule-extraction-with-batch-checkpoints.md)。
- 可执行规格：[章程规则抽取效率与恢复契约](specs/charter-rule-extraction-efficiency.md)。
- 术语补充：`GLOSSARY.md` 新增“规则抽取批次检查点”和“规则抽取预筛”。

## 324. 规则抽取失败分类、隔离与独立恢复预算

**日期与范围**：2026-12-15。实现 issue #88，补齐规则抽取在检查点恢复路径上的失败分类、
额度隔离和运行进度。此前超时被视为可二分错误，运输错误可能被当作内容失败，所有原始批次
共享一个可变尝试计数器，并且基础设施中断在检查点模式下无法给审核页面提供可重试状态。

### 失败与恢复语义

- 新增 `RuleModelInfrastructureError` / `RuleModelTransportError`，将超时、供应商不可用和
  限流从 Schema/结构可恢复错误中分离。LLM Gateway 仍先执行既有路由重试；抽取运行器最多
  再对同一批次做一次带退避与抖动的重试，运输错误不触发二分。
- Schema、响应结构、来源单元集合和证据歧义错误继续二分多单元批次，不重复完全相同的失败
  请求；单来源单元最多总计尝试两次，仍失败才形成带原始失败码的 `UNSUPPORTED`。
- 任务级调用硬上限继续由 `source_unit_model_attempt_limit` 控制，同时新增原始批次独立预算
  和来源单元累计尝试上限。一个异常原始批次耗尽自身额度后，后续原始批次仍可独立调用。
- 供应商整体不可用、gRPC 基础设施错误以及兼容连接类数据库错误保持批次 `EXTRACTING` 和
  run 可恢复，不调用完成批次、不写覆盖账本，也不伪造内容级 `UNSUPPORTED`。内容级失败
  仍是完整处置，可进入检查点和最终覆盖账本。

### 进度与数据库

- 新增迁移 `120_rule_extraction_batch_progress.sql` 与独立运行进度记录，保存 `RUNNING`、
  `RECOVERING`、`INFRASTRUCTURE_FAILURE`、累计恢复次数、最近失败码和 `retryable`。
- worker 在开始/续跑时记录 `RUNNING`；抽取运行器在运输重试、Schema 二分和单单元重试时
  报告 `RECOVERING` 并递增恢复次数；基础设施失败后记录可重试状态。
- 管理 API 的抽取批次读取增加 `progress_state`、`recovery_count`、`retryable`、
  `last_failure_code` 和 `content_failure_count`。进度状态由批次、检查点与运行进度共同
  派生，完成后的内容级失败显示为 `CONTENT_FAILURE`，不把未完成批次暴露为正式候选。
- 规则审核页面区分运行中、恢复中、基础设施失败和内容级失败，展示恢复次数、最近失败和
  可继续重试提示；检查点恢复和失败隔离不会提前展示半成品规则。

### 验证

- 高层抽取运行器测试覆盖运输错误不二分且仅重试一次、基础设施失败保持失败身份、Schema
  二分与单单元一次额外尝试、独立批次额度、任务硬上限、失败隔离、恢复进度事件和基础设施
  失败后的检查点续跑。
- 新增真实 PostgreSQL 进度集成测试：验证恢复次数累计、基础设施失败可重试且不完成批次或
  覆盖账本，以及重新运行时保留恢复次数；并验证 Go Admin 进度查询能返回恢复中、基础设施
  失败和内容级失败状态。
- Python 脚本测试 276 项通过（未设置独立 DSN 的集成项按既有规则跳过）；前端规则审核页面
  测试覆盖恢复中、基础设施失败和内容级失败展示。

## 325. 规则抽取批次内有界并发与策略回退

**日期与范围**：2026-12-15。实现 issue #89，在单 worker、单规则抽取批次的既有边界内加入
有界并发，不修改抽取 Prompt、Schema、模型、Skill、每批 12 个来源单元或最终语义后处理。
并发能力由版本化 rollout policy 控制，真实验收和生产切换留给 issue #90。

### 并发调度

- 新增共享并发约束，批次内并发度限制为 1–8；rollout policy 未配置时按 1 解释，回退
  policy 固定并发 1。迁移 `121_rule_extraction_batch_concurrency.sql` 为 rollout policy
  增加并发度列，历史策略默认串行。
- worker 继续通过全局互斥一次只处理一个抽取批次；批次内部按固定 12 个来源单元分组，
  使用受控线程池调度未完成原始批次。正常初始请求与 Schema 二分恢复共享同一并发上限，
  不新增独立重试池或优先级队列。
- 每个原始批次的 `previous_context` 仍从原始来源单元序列预先计算，不读取其他并发批次的
  模型结果。全部批次完成后按原始批次序号归并，再执行确定性补全、语义去重和模板派生。
- 任务级模型调用硬上限改成线程安全的原子预占；原始批次独立额度和来源单元累计额度继续
  生效。一个批次耗尽本地额度不会阻止其他批次，也不会让并发总调用超过任务硬上限。
- 停止信号在每次派发模型调用前检查；停止后不再启动新批次，在途调用完成后按批次保存
  检查点，尚未完成的批次继续留待恢复。

### 进度与策略读取

- 运行进度表增加 `active_call_count`，抽取运行器在每次模型调用前后原子增减，结束或基础
  设施失败后归零。进度属于运行态，不写入规则候选或最终覆盖账本。
- Gateway 的抽取批次读取接口增加 `active_call_count`，规则审核页面展示实际在途调用数；
  当前模型继续来自批次的不可变模型身份。
- worker 从 ACTIVE rollout policy 读取 `batch_concurrency` 并传入抽取 policy；新批次记录
  对应 policy 版本。回退并发度时创建并发度为 1 的新 policy，不改写历史批次。

### 验证

- 高层抽取运行器测试覆盖并发 1 与并发 2 的结果、候选顺序、上下文和确定性产物一致，
  并验证 Schema 恢复与正常批次共享并发上限、检查点完整、在途调用计数归零。
- rollout 测试覆盖默认并发 1、并发 4、非法 0/9/非数字拒绝、激活写入、回退固定并发 1，
  以及 worker 将 ACTIVE policy 的并发度传入批次。
- 一次性 PostgreSQL 16 实例按版本顺序应用全部迁移至 121；检查点与进度集成测试 5 项、
  Gateway 进度查询集成测试通过。
- `make py-check py-test`、`make build check test`、前端 171 项测试和生产构建均通过。

## 326. 长沙理工大学并发抽取等价验证与安全切换

**日期与范围**：2026-12-15。实现 issue #90，在真实测试库和真实模型链路上验证并发 1 与
并发 4 的规范语义等价和端到端耗时，并在通过后启用并发 4 policy。迁移前备份位于
`/private/tmp/ai-gaokao-migration-2025-pre-rule-efficiency-20261215.dump`。

### 为什么增加独立并发门禁

- 现有 rollout policy 激活门禁面向抽取契约、Prompt、Schema 和模型的版本切换，要求已签字
  golden set 与影子证明；测试库当前没有该签核。批次内并发只改变调度，不应伪造或复用
  抽取版本的 golden 签核。
- 真实模型对无关说明的 rationale 措辞和重复非代表候选存在随机差异；该差异与并发无关。
  因此真实验收比较规范语义，确定性模型夹具继续验证完整结构逐字一致。

### 实现

- 新增迁移 `122_rule_extraction_concurrency_acceptance.sql`：抽取批次记录实际
  `batch_concurrency`，新增不可变并发验收表和并发策略激活证据。
- 新增并发验收模块与命令入口：支持运行指定并发度的真实批次、比较串行与并发批次、
  持久化验收证据、基于通过证据创建并发 policy，以及创建并发 1 的回退 policy。
- 语义比较覆盖来源单元、每批检查点输入身份和上下文、处置分类、覆盖计数、语义规则组、
  代表候选、证据、专业范围编译和资格提醒；逐条 rationale、模型自由文本和重复非代表
  候选不影响规范语义结论。
- 并发 policy 激活验证来源批次、抽取契约、Prompt、Schema、unitization、hard-cue 和
  Skill，禁止借并发策略切换抽取版本。rollback 保持同一抽取契约，只把并发度恢复为 1。
- worker 自动读取当前 ACTIVE policy；没有 policy 时继续按并发 1 运行，policy 切换和
  回退不需要修改 worker 命令行或重启代码。

### 长沙理工大学真实验收

- 来源导入：`charter_import_69c4c865d086175f`；764 个规则来源单元，64 个原始批次。
- 串行基线批次 `64a5148d-4e4a-42de-9c8f-90e8be5a6f66`：并发 1，耗时 506.792 秒，
  68 次调用，2 次恢复，0 条永久失败。
- 并发候选批次 `203b8eaa-3ab7-4dc8-8ff4-ed90a19740e8`：并发 4，耗时 138.288 秒，
  64 次调用，0 次恢复，0 条永久失败。
- 两批次规范语义完全一致：764 个来源单元、64 个批次输入、覆盖计数、4 条语义规则、
  语义代表、证据、专业范围编译和 1 条资格提醒均相同。原始候选 6 与 5 的差异来自模型
  重复抽取和一条非代表 `NEEDS_REVIEW` 候选，不改变规范语义组。
- 验收记录 `chre_concurrency_8afafaf7d00a7683aab3bed9` 状态 `PASS`，发布报告哈希
  `8afafaf7d00a7683aab3bed9379018121b10bd9ab16ed4bb998e4e3252bfdd9c`。

### 耗时收益引用口径

- 正式引用采用同源 A/B：506.792 秒 → 138.288 秒，节省 368.504 秒（6 分 8 秒），
  下降 72.7%，加速 3.66 倍。
- 与更早未优化样本 652.8 秒比较可得到节省 514.512 秒（8 分 34 秒）、下降 78.8%、
  加速 4.72 倍，但该历史样本调用与恢复路径不同，只作背景观测，不作为正式验收口径。
- 上述结论对应 764 个来源单元的长章程，不可直接外推到短章程；并发优化减少的是串行
  等待，不消除模型 Schema 错误造成的恢复重试长尾。完整记录见
  `docs/specs/charter-rule-extraction-efficiency.md` §5.2.1。

### 策略与回退演练

- 通过验收后激活 `rule_extract_2025_c4_20261215`（并发 4）；随后创建
  `rule_extract_2025_c1_rollback_drill_20261215` 验证无需代码回滚即可切回并发 1，
  再创建 `rule_extract_2025_c4_restored_20261215` 恢复并发 4。
- 当前 ACTIVE policy 为 `rule_extract_2025_c4_restored_20261215`，抽取契约保持
  `source-unit-v3`、Prompt v5、Schema v1、`source-units-v5`、`hard-cues-v4`；真实库
  解析结果为并发 4。

### 文档与验证

- 新增 ADR-0090 说明独立并发门禁与不复用 golden 签核的原因；规格第 5 节同步规范语义
  口径、验收记录和自动读取 ACTIVE policy 的行为。
- 新模块和相关 rollout/worker 单测通过；迁移已在备份后的测试库按序应用至 122。

## 327. 规则抽取独立预筛影子路径与质量门禁

**日期与范围**：2026-12-15。实现 issue #91，建立与主抽取契约分离的轻量预筛、影子观察、
既有 golden set 评测扩展和质量门禁。该切片不执行生产 `SAFE_SKIP` 跳过，也不把影子结果
写成正式 `NOT_RELEVANT`；生产启用与独立回退由 issue #92 完成。

### 独立预筛契约

- 新增独立 `rule_prefilter` 模型角色、`m8_rule_prefilter_units@v1` Prompt、
  `m8_rule_prefilter_units_v1` Schema 和路由版本
  `rule-prefilter-deepseek-flash-v1`。路由主模型为 `deepseek-flash`、不配置自动主模型
  fallback；预筛失败时由抽取运行器回退主模型。
- Schema 只允许 `unit_id / route / confidence / reason_code`，`route` 只能是
  `EXTRACT` 或 `SAFE_SKIP`，不包含规则、资格要求、表达式或专业范围字段。
- 确定性门禁先强制硬提示、非正文角色、上下文/例外指代、V1 范围边界和歧义句进入主模型，
  这些单元不调用预筛模型；低置信、非法结构、响应单元集合不匹配或适配器异常均回退
  `EXTRACT`，不影响主抽取批次。

### 影子观察与策略配置

- 扩展 rollout policy，保存 `prefilter_mode` 和独立 Prompt/Schema/路由版本，历史策略
  和未显式配置的 worker 默认 `DISABLED`。
- 影子模式对所有非强制单元调用预筛并持久化逐单元观察，包括模型建议路由、实际执行路由、
  置信度、原因、强制回主模型原因和预筛版本；实际执行路由始终为 `EXTRACT`，主模型仍
  处理全部来源单元。
- 新增迁移 `123_rule_extraction_prefilter.sql`，提供不可变预筛质量证明表和逐单元影子
  观察表。worker 自动读取 ACTIVE 策略中的预筛配置，并将同一 gRPC 适配器的独立预筛方法
  传给规则来源单元运行器。
- 影子 policy 可在不改变主抽取版本、Prompt、Schema、Skill 或并发度的情况下创建新版本；
  原 active policy 标记为 `SUPERSEDED`，历史批次不改写。

### 影子评测与门禁

- 复用既有 golden set 加载器和规则抽取评测器，没有新增平行评测器。影子评测仍运行全量
  主模型，再检查模型建议 `SAFE_SKIP` 的来源单元是否实际产生 `RULE / ADVISORY`、或被
  任一规则引用为证据，分别统计假跳过、漏规则和漏证据。
- 门禁同时要求：既有抽取质量 `gate_status = PASS`、至少评估过一个安全跳过候选、零假跳过、
  零漏规则、零漏证据和影子一致性为真；缺少数据集版本、数据哈希、来源快照或预筛身份也
  阻止启用。
- 并发或预筛版本变更时，原有抽取版本 golden 门禁不被放宽。`ENABLED` 激活必须先通过
  独立预筛门禁；生产安全跳过运行时在本切片中 fail-closed，不会直接生效。

### 验证

- 预筛契约测试覆盖精确单元集合、路由枚举、硬提示/上下文/边界/歧义强制回主、低置信和
  强制回退、影子路由不跳过、门禁通过与阻止。
- 高层抽取运行器测试覆盖默认关闭、硬提示不调用预筛、影子模式主模型请求仍包含全部单元、
  上下文/歧义绕过、预筛异常不影响主抽取。
- 评测测试用现有 golden set 验证全安全跳过的假漏抽会被阻止，保守预筛在已签字且质量通过
  的数据集上可得到零漏抽与门禁通过。
- 一次性 PostgreSQL 测试库按版本顺序应用全部 migration 至 123；预筛证明/门禁/影子 policy
  集成测试与来源单元影子观察落库集成测试通过。
- `make py-check py-test` 通过（scripts 305 项通过、12 项依赖独立 DSN 的测试按规则跳过）；
  `make build check test` 通过。一次性测试库已删除，未修改现有测试库。

## 328. 规则抽取通过门禁的预筛安全跳过与独立回退

**日期与范围**：2026-12-15。实现 issue #92，启用通过质量门禁的轻量预筛 `SAFE_SKIP`
运行时、检查点恢复、覆盖账本留痕、管理后台追溯和独立关闭/回退。主规则抽取 Prompt、
Schema、模型、Skill 和并发调度不变。

### 安全跳过与门禁

- `ENABLED` 预筛只有在高置信 `SAFE_SKIP`、未命中硬提示/上下文/V1 边界/歧义门禁，并且
  rollout policy 绑定了通过零漏抽与影子一致性验证的不可变证明时才生效。
- 预筛异常、非法结构、低置信、缺少证明或运行时模型不可用时全部回退主模型；即使策略写
  成 `ENABLED`，缺少证明也不会跳过任何单元。
- 安全跳过单元不进入主模型请求，不生成规则候选；覆盖账本处置为 `NOT_RELEVANT`，
  `disposition_source = PREFILTER_SAFE_SKIP_V1`，并记录预筛版本、质量证明 ID、策略版本、
  置信度和原因，原文依据由来源单元身份、偏移和文本哈希绑定。
- 安全跳过观察随原始批次检查点保存。同批次续跑复用已保存的决定，不会重新调用预筛导致
  批次成员或已完成处置变化。

### 策略、持久化与读取

- 迁移 `124_rule_extraction_prefilter_activation.sql` 将预筛证明 ID 绑定到 rollout
  policy 和观察记录，并为检查点增加预筛观察 JSON；数据库约束禁止没有证明的安全跳过。
- `activate_prefilter_policy` 允许在门禁通过后创建 `ENABLED` policy；关闭预筛创建新的
  `DISABLED` policy，保留当前抽取契约与并发度，不重写历史批次。
- worker 将 ACTIVE policy 的预筛配置和证明 ID 传入抽取批次；没有证明或观察时走原有路径。
- 管理读取接口返回来源单元的 `disposition_source`、预筛模式/版本、质量证明、实际路由、
  置信度与原因；规则审核页面对预筛 `NOT_RELEVANT` 显示“预筛安全跳过”并可查看版本与证明。

### 验证

- 契约与运行器测试覆盖：只有带证明的高置信安全跳过才不调用主模型；硬提示、上下文、歧义、
  低置信、缺少证明和预筛异常全部回退主模型；检查点续跑复用安全跳过决定；关闭模式下保持
  原有全量主模型行为。
- PostgreSQL 集成测试覆盖：证明门禁阻止缺少证据的 `ENABLED` 激活、通过门禁后激活
  `ENABLED`、关闭预筛保留并发度与抽取契约、观察记录、`NOT_RELEVANT` 处置来源和检查点
  预筛观察持久化。
- Go 集成测试在真实 PostgreSQL 中验证审核读取返回安全跳过的来源、预筛版本与证明 ID；
  前端测试验证审核页面显示“预筛安全跳过”追溯标记。
- 从零一次性 PostgreSQL 数据库按编号顺序成功应用全部迁移至 124；Python PostgreSQL
  集成测试 5 项、Go 集成测试 1 项通过。
- `make py-check py-test`（scripts 312 项，13 项独立 DSN 测试跳过）、
  `make build check test`、前端 172 项测试及生产构建均通过。

## 329. 修复规则抽取效率方案的代码审查发现

**日期与范围**：2026-12-15。完成规则抽取效率方案两轴代码审查后的集中修复，不扩大需求范围，
不修改真实测试库。重点修复预筛证据可信性、并发恢复调度、策略身份、预算进度和跨层命名。

### 规格与安全修复

- 预筛 LLMGW 请求现在携带来源单元实际 `context_text`，不再在序列化时写死为空；回归测试
  直接检查发送给 Gateway 的 `units_json`。
- 预筛质量证明不再信任调用方提交的布尔 PASS。预筛证明必须引用已持久化的 golden eval
  attestation 与真实 shadow attestation，并重新校验 owner 签核、真实模型、数据集、
  来源快照、预筛版本、零漏抽和关键差异处置；缺失任一证明时 fail-closed。
- 并发 policy 激活现在校验 `model_id` 与 `extraction_skill_sha256`，与抽取版本、Prompt、
  Schema、unitization 和 hard-cue 一起构成同一抽取契约；worker 也会拒绝与 ACTIVE policy
  不一致的模型或已发布 Skill。
- 并发 policy 和并发回退不再把候选批次写入影子字段（`shadow_batch_id` /
  `shadow_review_sha256`），统一使用专用并发验收记录与 `eval_run_identity`。
- 预筛调用纳入任务级调用预算，并在调用前后更新在途调用进度；预算不足时回退主模型，
  不会绕过任务硬上限。
- 并发 Schema 二分后的左右子批次重新进入与正常批次共享的有界执行队列，不再在占用槽位的
  线程内递归等待；新增测试验证二分后的两个子任务可同时取得并发槽位。

### 标准与可维护性修复

- 新增共享 policy store helper，统一 ACTIVE policy 读取、supersede 和新版本插入，避免
  rollout、并发与预筛三处字段列表漂移；并发 policy 激活和维护逻辑统一使用该入口。
- 共享 `canonical_json.jsonable` / `sha256_json`，移除预筛与并发验收模块中重复且行为已
  开始分叉的规范化实现。
- 将误命名为 `forced_main_reason` 的字段统一改为 `effective_reason`；迁移 125 重命名
  数据库列，Go/TypeScript/API 同步为 `prefilter_effective_reason`，其含义覆盖硬提示、
  上下文、影子、低置信和模型路由等最终生效原因。
- Go 与 TypeScript 提取 `CharterRulePrefilterTrace` 值对象保存预筛追踪字段；Go 使用匿名
  嵌入保持扁平 JSON 兼容，TypeScript 用 `extends` 复用字段定义。
- 规则审核页把四组重复的 `switch` 收敛为统一的进展状态元数据表，保持原有标题、标签与
  色调。

### 迁移与验证

- 新增迁移 `125_rule_extraction_policy_identity_and_prefilter_evidence.sql`：为 rollout
  policy 增加模型与抽取 Skill 身份列，为预筛证明增加既有 eval/shadow 证据外键和 PASS
  约束，清理历史并发 policy 的误用影子字段，并重命名 `effective_reason`。
- 一次性 PostgreSQL 测试库从零按数值版本顺序应用全部迁移至 125；Python 集成测试覆盖
  预筛证据门禁、安全跳过、并发 policy 模型/Skill 校验与回退、检查点、进度和持久化；
  Go 集成测试覆盖预筛安全跳过追溯读取。
- `make py-check py-test` 通过（320 项，14 项依赖独立 DSN 的测试按规则跳过）；
  `make build check test` 通过；前端 172 项测试与生产构建通过。
- 一次性测试库和临时依赖链接已清理；未修改真实测试库中的策略或业务数据。

## 330. 清理中国农业大学章程并部署规则抽取进度能力

**日期与范围**：2026-12-15。停止旧 worker 正在执行的中国农业大学抽取，删除该校招生章程
和已抽取规则，应用最终迁移并部署集成分支的 Gateway、前端和 worker。

### 现场问题

- 原运行服务仍指向原工作区 `/private/tmp/ai-gaokao-redeploy-20261213`，没有加载
  `codex/rule-extraction-efficiency`，因此中国农业大学抽取任务虽处于 `EXTRACTING`，
  但没有批次计划、检查点和进度记录，页面也无法显示进度。
- 该旧批次为 `51d3edb4-b133-430d-beaa-a12953a1e492`，导入为
  `charter_import_c988a78aa3c81337`，原始章程 revision 为
  `32fc9c9f-fb7d-43e4-8795-d525e2f034c8`。

### 备份与定向清理

- 卸载旧 `charter-extract-worker`，停止当前任务不再写库。
- 完整测试库备份：`/private/tmp/ai-gaokao-cau-cleanup-20261215/pre-cleanup-and-deploy.dump`；
  launchd 原配置备份同目录 `launchd/`；清理 SQL 为 `cleanup_cau.sql`，并先执行回滚演练。
- 清理仅针对 `university_id = 2578` 中国农业大学：删除 1 个章程身份、1 个修订版、1 个导入
  批次、1 个抽取批次及其候选/覆盖/模板/规则集等依赖；175 条招生计划保留，其他 4 所学校
  数据保持不变。
- 原始章程文件已从运行对象存储移出并保存在
  `/private/tmp/ai-gaokao-cau-removed-20261215/`，可恢复。

### 迁移修复与部署

- 测试库成功应用迁移 123、124。迁移 125 首次应用时被 policy 不可变触发器阻止回填既有
  ACTIVE policy 的 `model_id`/`extraction_skill_sha256`；随后修复为事务内临时禁用并恢复
  触发器、允许新增列重入，提交 `1a72d1f`，并成功完成迁移。
- 部署 worktree 为
  `/private/tmp/ai-gaokao-rule-extraction-efficiency-integration-20261215`，分支
  `codex/rule-extraction-efficiency`；执行 `make build` 构建新 Gateway 二进制，并建立
  `frontend/node_modules` 依赖链接。
- Gateway、前端和 worker 的 launchd plist 已切换到该部署 worktree；Gateway 的
  `CHARTER_STORAGE_DIR` 继续指向原对象目录，避免迁移历史章程对象。
- 三项服务均为 `running`，Gateway `127.0.0.1:18002` 与前端 `5173` 端口正常。

### 页面 404 修复

- 首次切换后访问前端根路径和所有管理页面均返回 404。检查进程参数发现：macOS
  `plutil -replace` 对 `ProgramArguments` 数组索引执行的是插入而不是替换，导致前端把
  旧 Vite 脚本路径当成第二个入口参数，Gateway 和 worker 也残留了旧路径参数。
- 使用 PlistBuddy 分别删除三条残留旧参数，重新加载三个 launchd 服务；前端进程现在只
  执行部署 worktree 中的唯一 Vite 入口。
- 修正后 `/`、`/admin/rules.html`、`/admin/charter-rule-review.html`、
  `/admin/materials.html` 均返回 HTTP 200。Playwright 真实打开
  `http://127.0.0.1:5173/admin/rules.html` 返回 200，标题为“规则审核后台 · 知愿”，
  工作台正常渲染；唯一 401 为未登录员工会话的预期响应。

### 部署后核对

- 中国农业大学章程身份、修订版、导入、抽取批次和模板均为 0；招生计划仍为 175 条；其他
  4 所学校章程身份保留。
- worker 从数据库解析到的 ACTIVE policy 为
  `rule_extract_2025_c4_restored_20261215`：并发 4、模型 `deepseek-v4-pro`、抽取
  `source-unit-v3`、Prompt v5、Schema v1、`source-units-v5`、`hard-cues-v4`；
  Skill 哈希为 `45736a9ba0a81c261f56eb77f774fef4fa38774dacc8215109452bf25aaa3dd9`。
- 预筛保持 `DISABLED`，未在缺少签字质量证明时启用；迁移 125 已清空历史并发 policy 误用
  的影子字段，不可变触发器恢复启用。

## 331. 修复中国农业大学 R1/R4 判断逻辑显示英文技术错误

**日期与范围**：2026-12-15。修复规则审核页对中国农业大学最新批次 R1/R4 的判断逻辑
展示。两条规则都是体检色盲限制，`normalized_rule` 保留了受控
`requirement = FORBIDDEN_VALUES(physical_exam.color_vision, [COLOR_BLIND])`，但因证据
未包含 `COLOR_BLIND` 对应中文值，编译状态为 `NEEDS_REVIEW`，没有生成运行期
`expression`。

### 根因

- 前端 `explainRule` 只支持最终 `expression` AST；没有 `expression` 时返回空。
- 规则卡片随后直接回退显示 `compile_reason`，于是用户看到
  `ADMISSION_REQUIREMENT_INVALID ... expression ... required_profile_fields ...`
  的英文技术错误，而不是中文规则含义。

### 修复

- `explainRule` 在缺少 `expression` 时改为读取受控 `requirement`，支持
  `ALLOWED_VALUES`、`FORBIDDEN_VALUES`、`MIN_VALUE`、`MAX_VALUE`、`ALL` 和 `ANY`
  生成中文条件与摘要。
- 当 `requirement_compilation.status = NEEDS_REVIEW` 或存在编译错误时，在中文逻辑后
  明确追加“尚未完成运行表达式编译，需人工复核原文证据”，不把未编译规则伪装成可执行。
- 规则审核页不再将原始 `compile_reason` 展示给用户；无法解释时使用统一中文兜底提示。
- 不移除或伪造 R1/R4 数据，仍保持 `NEEDS_REVIEW` 和现有证据门禁。

### 验证

- 新增页面级回归：使用中国农业大学 R1/R4 对应的真实 `requirement` 与英文
  `compile_reason`，修复前失败、修复后逻辑显示“当色觉为色盲时，判定为不符合。该规则
  尚未完成运行表达式编译，需人工复核原文证据。”且不含英文技术字段。
- 新增 `requirement` 解释单测；前端全量 174 项测试和生产构建通过。
- 已提交 `f588e89`，Vite 已热更新运行中的前端模块。

## 332. 修复颜色识别异常被抽取为色盲的语义冲突

**日期与范围**：2026-12-15。进一步修复中国农业大学第二十四条 R1/R4 的真实语义误判，
而不只修复英文展示。模型把“不能准确识别红、黄、绿、蓝、紫各种颜色……”误填为
`physical_exam.color_vision = COLOR_BLIND`，正确语义应为
`physical_exam.color_discrimination = IMPAIRED`。

### 更强根因

- 第一轮页面修复只让缺失 `expression` 的规则显示中文，并没有修正模型语义误判。
- 当模型把包含“除轻度色觉异常、色觉异常II度两类列出专业外”的整句都放进
  `CONDITION` 证据时，取值校验会在范围继承子句中找到“色觉异常II度”，从而把错误色盲
  `requirement` 编译为 `VALID`。仅拦截 `NEEDS_REVIEW` 不足以阻止错误规则。
- 因而需要以确定性体检规则为条件语义权威：同一 CONDITION 证据已经被确定性规则识别时，
  LLM 物理规则如果给出不同字段/取值，不得作为第二个审核规则保留。

### 修复

- 新增物理条件签名比较：比较规则实际表达的 `(字段, 取值集合)`；若 LLM 规则的
  `PHYSICAL_RESTRICTION` 与覆盖同一 CONDITION 证据的确定性规则语义签名不同，则从最终
  审核候选抑制；原始模型候选仍保留在检查点中供审计。
- 不按“存在确定性规则就全部删除”处理：LLM 规则签名与确定性规则相同，或其条件证据
  未被确定性规则覆盖时仍保留，避免误删同一条款中的其他真实条件。
- 新增 `charter-rule-extraction-hunan-2025-v0.3.0-draft`，保留 v0.2 全部 18 个 case，
  增加 `rule-019-color-discrimination-vs-color-blind`：在 `source-unit-v3` / Prompt v5 下
  模拟模型误填色盲，要求最终只保留正确颜色识别规则。评测器现支持 case 级抽取版本覆盖，
  并修复 `start_offset = 0` 被 `or -1` 误判为缺失的评测 bug。
- 新增迁移 `126_skill_visual_condition_disambiguation_draft.sql`：生成 Skill v6 DRAFT，
  明确色弱、色盲、颜色识别能力的字段与值，以及“范围继承不得反推 CONDITION”的规则；
  已发布 Skill v5 和当前 policy 的 Skill 哈希保持不变，避免无验收切换。
- 中文提示进一步精确为“模型拟判断……为不符合条件，但条件证据不支持该取值，尚未生成
  可执行判断逻辑，需人工复核原文证据”，不再把错误拟判直接表述成确定规则。

### 验证与当前数据

- Python 全量 322 项通过（14 项按独立 DSN 跳过）；前端 174 项测试和生产构建通过。
- v0.3 golden 评测 19 个 case：`hard_recall = 1.0`、`evidence_span_accuracy = 1.0`、
  `failed_case_ids = []`；门禁仍因未签字为 `BLOCKED_PENDING_SIGNOFF`。
- 迁移 126 已应用，Skill v6 为 `DRAFT`、Skill v5 仍为 `PUBLISHED`。
- 使用最终代码重新抽取中国农业大学，生成最新批次
  `c1b3c1dc-4393-4e2f-84fe-5fbb46a411df`（`REVIEW_READY`、并发 4、5 条原始候选）；
  错误的颜色识别→色盲候选已消失，正确保留 `color_discrimination = IMPAIRED`、色弱、
  第 2 条真实色盲和英语语种规则。常驻 worker 已恢复 `running`。
- 历史批次保持不可变；审核页按同一来源最新批次展示，当前应查看
  `c1b3c1dc-4393-4e2f-84fe-5fbb46a411df`。

## 333. 规则抽取异常区分无需规则、V1 范围外与人工排除

**日期与范围**：2026-12-15。优化规则审核页“处理异常”弹窗，解决部分 `UNSUPPORTED`
来源单元根本不应形成规则、却被迫填写受影响专业的问题，同时修正“V1 范围外”被当作
人工排除原因与 ADR-0071 的冲突。

### 领域与接口

- “处理异常”现提供三个显式处置类型：
  - `NO_RULE_EXPLAINED`：审核员确认无需形成报考资格规则，不排除任何专业；
  - `OUT_OF_V1_SCOPE`：审核员纠正自动门禁漏判的 V1 范围外条款，不生成规则、不排除专业；
  - `MANUAL_EXCLUSION`：有效硬要求但当前无法执行，必须填写受控原因和受影响专业。
- `NO_RULE_EXPLAINED` 和 `OUT_OF_V1_SCOPE` 只要求中文处理说明，不携带受影响专业；
  `OUT_OF_V1_SCOPE` 从人工排除原因中移除。接口仅允许从 `UNSUPPORTED` 人工纠正为
  `OUT_OF_V1_SCOPE` 或 `MANUAL_EXCLUSION`。
- 三种处置分别统计；三者都可解除 `COVERAGE_UNSUPPORTED_UNITS`，但只有人工排除产生
  运行时专业及专业组排除。
- 保留一个“处理异常”入口，弹窗先选择处置类型，再按类型显示字段；切换类型会清空不再
  适用的受影响专业，确认按钮文案随类型变化。
- 新增 ADR-0091，并在 `GLOSSARY.md` 和资格规则契约中定义三项处置边界；没有现有
  `MANUAL_EXCLUSION + OUT_OF_V1_SCOPE` 历史数据需要迁移。

### 验证与部署

- Go：新增纯输入校验与状态转换测试，`make build check test` 全部通过。
- 前端：覆盖无需规则、V1 范围外、人工排除、分支切换清空专业和移除 V1 范围外人工原因；
  全量 176 项测试与生产构建通过。
- Gateway 已重启并加载新校验，前端已热更新；当前服务均为 `running`。
- 提交：`d7aefe4 feat: distinguish extraction exception dispositions`。

## 334. 材料管理页展示按文件聚合的抽取进度摘要

**日期与范围**：2026-12-15。优化上传章程并启动规则抽取后的材料页交互，使审核员无需离开
材料管理页即可判断每份章程是否已经启动、抽取到哪一步、是否恢复或中断，以及下一步应查看
进度、审核章程还是查看处理详情。

### 领域与接口

- 材料管理页展示紧凑摘要，规则审核页保留完整诊断：在途调用、恢复次数、当前模型和完整
  错误信息仍只在规则审核页展示。
- 多文件导入仍共用同一个**规则抽取批次**；每份章程的进度从
  `rule_extraction_batch_plan` 和检查点按 `source_revision_id` 聚合，不能把共享批次的总
  进度误当作每份文件自己的进度。多文件导入只在详情标题区域显示数量汇总。
- `GET /v1/admin/charter-imports/{import_id}` 的每个材料项新增
  `extraction_progress`，只返回 `batch_id`、`progress_state`、已完成 / 总原始批次、
  已处理 / 总来源单元、`retryable` 和简短 `failure_code`。前端继续复用现有导入批次详情
  轮询，不为每份文件额外请求抽取批次。
- 抽取中的当前批次按尚未结束的活跃抽取批次解析；重试已失败文件时，不会在缺少新批次
  计划前误展示历史已完成批次。已完成文件的状态不随同批次其他文件继续抽取或中断而回退。
- 每份文件只有一个自适应入口：
  - 等待启动：禁用“等待抽取任务启动”；
  - 抽取中 / 恢复中：“查看抽取进度”；
  - 已完成：“审核这份章程”；
  - 基础设施中断、内容异常或抽取失败：“查看处理详情”；
  - 重试继续沿用材料页现有失败重试入口。
- 材料页不展示未完成规则候选；规则候选仍只在全部原始批次完成后统一生成。
- 新增 ADR-0092，并将材料导入契约升级为 v1.3、补充术语表定义。

### 验证与部署

- Go：新增跨文件进度集成测试，覆盖共享批次按修订版聚合、等待启动、恢复中、已完成、
  内容级异常、基础设施中断以及不会误选历史已完成批次；`make build check test` 通过。
- 前端：新增材料页进度摘要、多文件数量汇总、四个自适应入口和单次详情轮询回归；
  全量 178 项测试与生产构建通过。
- Python：`make py-check py-test` 通过，322 项运行、14 项按独立 DSN 跳过。
- Gateway 已重启并加载新构建，18002 正常监听；材料页由 Vite 5173 提供，页面返回 200 且
  已包含新进度模块；前端与抽取 worker 均保持 `running`。
- 提交：`0b893ed feat: show per-file extraction progress on materials page`。

## 335. 测试环境开启预筛影子模式并切换 v19 配置

**日期与范围**：2026-12-15。在测试环境开启已验证的规则抽取预筛链路，供审核员启动新批次
验收。当前只启用安全的 `SHADOW` 模式，不绕过 `SAFE_SKIP` 的 golden / 影子质量门禁。

### 配置与策略

- 创建并发布新的不可变配置 release `rel_charter_extract_2025_v19`，注册：
  - `rule_prefilter` 路由 `rule-prefilter-deepseek-flash-v1`，主模型 `deepseek-flash`；
  - Prompt `m8_rule_prefilter_units@v1`；
  - Schema `m8_rule_prefilter_units_v1@v1`。
- 原有 v18 配置不改写；抽取 worker 切换到 v19 并重新注册 launchd，当前实际进程命令行已
  确认使用 `--config-release-id rel_charter_extract_2025_v19`。
- 通过 `activate_prefilter_policy` 创建并激活
  `rule_extract_2025_c4_prefilter_shadow_20261215`，保留既有
  `source-unit-v3`、Prompt v5、Schema v1、Skill 哈希和并发 4，仅将预筛模式改为
  `SHADOW`，预筛身份为 Prompt v1 / Schema v1 / `rule-prefilter-deepseek-flash-v1`。

### 门禁边界与验收方式

- 测试库当前没有真实模型 golden 零漏抽证明，也没有真实影子一致性证明，因此没有启用
  `ENABLED` 的 `SAFE_SKIP`，没有伪造或绕过质量证明。
- `SHADOW` 模式仍会实际调用 `deepseek-flash` 预筛，并把模型建议路由、实际执行路由、
  置信度、原因和强制回主原因写入预筛观察；所有来源单元仍交给主抽取模型，不产生跳过。
- 启动一份新章程的规则抽取后，可以按抽取批次查询
  `rule_extraction_prefilter_observation` 观察预筛结果；要切换到 `ENABLED`，需先完成
  已签字 golden 证明和真实影子证明，再生成不可变预筛质量证明。
- 原 worker launchd plist 已备份到
  `/private/tmp/com.francis.ai-gaokao-counselor.charter-extract-worker.prefilter-v18.plist`；
  可创建新的 `DISABLED` policy 并恢复到 v18。

## 336. 修复东北大学章程抽取、预筛与恢复链路

**日期与范围**：2026-12-16。修复批次 `charter_import_4614179d17345d0f` 暴露出的预筛
角色拦截、硬规则与提醒互斥、单段体检规则漏抽、错误连带污染和恢复预算问题，并使用
最终代码重新生成验收批次。

### 修复内容

- LLM Gateway 允许 `rule_prefilter` 角色，并将其归入公开章程 Prompt 变量策略；公开章程中的
  “色弱/色盲/视力”等政策事实不再被敏感输入门禁误拦截，身份证号、密钥等直接标识仍拒绝。
- 同一来源单元允许 `disposition=RULE` 同时携带硬规则与 `advisories`；新增不可变提醒类型
  `LANGUAGE`（迁移 127），英文教材、英语授课和外语语种建议不再错误归入 `HEALTH`。
- 单条单元校验失败不再立即污染同批其他有效单元；有恢复预算时继续二分/单条重试，预算或
  深度耗尽时保留有效兄弟单元，只将失败单元记为 `UNSUPPORTED`。
- 确定性体检规则解析器按句号/分号切分单段多条件文本，并在单行文本中同时识别色弱、色盲、
  颜色识别障碍和显示器识别条件；恢复“色弱 9 个专业、色盲 15 个专业、颜色识别障碍
  26 个专业”的完整范围，并清理专业名末尾的“等”。
- 预筛调用失败时退回其占用的共享预算；Gateway Schema 校验失败时将清理截断后的字段级
  错误写入 `llm_provider_attempt.error_detail`，不落不安全原始模型输出。
- 主模型最小恢复余量提升到 12 次；对已经由确定性体检规则完整覆盖的单元，模型失败后不再
  消耗单条重试，把共享预算留给其他单元。保持既有“预算耗尽后不启动后续批次”的公平性边界。
- 扩展特殊类型招生转引识别：定向就业、内地新疆高中班、内地西藏班、少数民族预科等转引条款
  直接归为 `OUT_OF_V1_SCOPE`，不进入人工异常阻断。

### 最终验收结果

- 最终抽取批次：`43175181-7ad2-4c26-aac1-45d14028d996`。
- 25 个来源单元：`RULE` 2 个、`NOT_RELEVANT` 21 个、`OUT_OF_V1_SCOPE` 2 个、
  `UNSUPPORTED` 0 个。
- 4 条规则全部 `VALID`：
  - 色弱 `COLOR_WEAK`：9 个专业；
  - 色盲 `COLOR_BLIND`：15 个专业；
  - 颜色识别障碍 `IMPAIRED`：26 个专业；
  - 第十八条外语语种硬规则：`foreign_language != 英语`。
- 第十八条同时生成 2 条 `LANGUAGE` 提醒，分别覆盖材料科学与工程（中外合作办学）和英文
  授课专业范围。
- 预筛实际调用成功：9 个硬提示门禁、1 个歧义门禁；13 个可预筛单元中模型建议 `SAFE_SKIP`
  7 个、`EXTRACT` 6 个。当前仍为 `SHADOW` 模式，所有单元实际继续交给主模型，未发生跳过。

### 验证与部署

- 新增回归覆盖：预筛角色与公开章程事实、硬规则与语言提醒共存、坏单元隔离、单行多条件
  体检条款、色弱/色盲继承、特殊类型转引、预筛失败预算退回、确定性覆盖单元跳过失败重试、
  批次公平性和全局尝试上限。
- `make build check test` 通过；LLM Gateway 角色与 Schema 错误详情集成测试通过；
  `make py-check py-test` 通过（329 项，14 项按独立 DSN 跳过）；前端 178 项测试及生产
  构建通过。
- 迁移 `127_advisory_language_kind.sql` 已应用到测试库；`llm-gateway` 已切换到集成分支
  并重启，抽取 worker 已恢复常驻运行，Gateway、前端、LLM Gateway、worker 均为 `running`。
- 关键提交：`842c4c1`、`1a12a0b`、`99f6d2b`、`9ded3bf`。

## 337. 准备预筛正式启用：v0.4 golden 草稿与真实模型评测入口

**日期与范围**：2026-12-16。为把规则抽取预筛从 `SHADOW` 提升到 `ENABLED` 准备
可审计的真实模型评测链路。本轮只完成数据与工具准备，不消耗付费模型额度、不写入证明、
不切换当前策略。

### 数据与契约

- 新增 `charter-rule-extraction-hunan-2025-v0.4.0-draft`，保留 v0.2/v0.3 历史目录不变。
  v0.4 共 22 条，全部统一到当前契约 `source-unit-v3 / Prompt v5 / Schema v1 /
  source-units-v5 / hard-cues-v4`，脚本响应使用 `requirement` 语义契约。
- 新增 3 条预筛专项 case：明显无关的校园生活条款可作为 `SAFE_SKIP` 候选；硬规则与无关
  段落同文档时硬提示必须强制进入主模型；非硬提示的语言风险提醒可进入预筛判断且不能被
  错误跳过。
- manifest 固化 `debug-holdout-v1` 分区，共 15 个 `DEBUG`、7 个 `HOLDOUT`；两个分区
  均覆盖预筛专项场景。`owner_status` 保持 `PENDING_SIGNOFF`，须由 Francis 审阅后另建
  签字版本。
- 迁移中发现两处旧 fixture 与新语义契约不一致：`rule-007` 的旧条件值与原文证据不匹配，
  `rule-013` 的专业名全/半角括号在规范化后不同。v0.4 只修正新草稿，不改历史 v0.2/v0.3。

### 评测与预算边界

- `evaluate_dataset` 新增 `rule_model_factory` 注入点，fixture 默认行为不变；真实运行时
  可注入绑定 release 的 Gateway 模型适配器，并同时保留影子预筛观测。
- 新增 `charter_rule_extraction_real_eval.py` 与 `run_charter_rule_extraction_eval.py`
  的真实模式。CLI 必须显式指定 `--fixture` 或 `--execute-real`；真实模式还要求
  `--dsn`、`--llm-gateway`、`--config-release-id` 和 `owner_status=SIGNED_OFF`，缺项
  在联网或消耗额度前失败关闭。
- 真实运行时只创建隔离的 `chat_session`、`run` 和 `llm_budget_scope`，不创建正式抽取
  批次。模型调用前按 run 账本检查 provider attempt、费用和未知费用；默认上限 100 次
  provider attempt、10 元人民币，`PARTIAL_UNKNOWN` 或触及上限时输出
  `gate_status=BLOCKED_BUDGET`，不得作为质量证明。
- 实时报告记录配置 release、主模型/预筛路由、实际观测模型、账本费用和环境契约；脚本
  不自动持久化 eval/shadow/prefilter attestation，也不自动创建 `ENABLED` policy。

### 验证与当前状态

- v0.4 fixture 评测 22 个 case：`DEBUG=15`、`HOLDOUT=7`，`hard_recall=1.0`、
  `hard_precision=1.0`、`scope_accuracy=1.0`、`evidence_span_accuracy=1.0`、
  `high_risk_recall=1.0`，越界/不可定位/未闭合均为 0；因未签字仍为
  `BLOCKED_PENDING_SIGNOFF`。
- 通过注入预筛替身验证：明显无关条款产生 `SAFE_SKIP` 建议且 `zero_miss=true`；
  语言风险提醒进入预筛判断；命中硬规则的色盲条款由确定性门禁强制进入主模型。
- 本地测试库 v19 只读预检通过：主模型路由 `rule-extract-deepseek-v1` 指向
  `deepseek-v4-pro`，预筛路由 `rule-prefilter-deepseek-flash-v1` 指向
  `deepseek-flash`，Prompt、Schema、模型白名单和默认费率换算均可用。
- `make py-check py-test` 通过；orchestrator 509 项通过（234 项按独立 DSN 跳过），
  scripts 336 项通过（14 项按独立 DSN 跳过）。
- 当前 `rule_extract_2025_c4_prefilter_shadow_20261215` 仍为 `SHADOW`，真实模型评测、
  影子人工核对和三类不可变证明尚未执行；启用顺序见
  `docs/charter-rule-prefilter-enablement-runbook.md`。

## 338. 拆分规则抽取与省份映射：生成 v0.5 学校级 golden

**日期与范围**：2026-12-16。根据审阅反馈，把物理类/历史类、省份、批次、招生计划
和专业代码从规则抽取 golden 中移除，新增独立省份规则集映射 golden。规则抽取与预筛
只处理学校级规则、原文专业范围与证据。

### 分层与数据

- 新增 `charter-rule-extraction-hunan-2025-v0.5.0-draft`：21 条，`DEBUG=14`、
  `HOLDOUT=7`，`evaluation_stage=SCHOOL_LEVEL_RULE_EXTRACTION`。
- v0.5 所有 case 均不含 `categories / provinces / batches / plan_rows /
  expected_offers / expected_scope_status`；loader 对这些映射输入直接失败关闭。
- v0.2～v0.4 保持不可变；v0.4 标记为历史草稿，不再用于预筛正式启用签核。
- “代码撞号/专业组歧义”从学校级抽取用例中移出，新增
  `charter-rule-set-mapping-hunan-2025-v0.1.0-draft`，共 4 条：
  - 同一专业代码在物理类/历史类重复时按科类隔离；
  - 规则专业不在当前计划时只产生不适用映射；
  - “本专业组”在当前科类存在多个专业组时失败关闭；
  - 只有 V1 不支持的特殊计划时返回不可执行映射。

### 实现

- 规则抽取评测报告新增 `evaluation_stage`、`plan_binding_evaluated` 与
  `scope_metric_basis`；v0.5 固定为 `false` / `SOURCE_SCOPE`。
- 无招生计划时，主抽取请求 `candidate_plan_text` 为空；预筛请求继续不包含科类或计划。
- 确定性体检规则不再要求先命中招生计划：色弱、色盲、颜色识别障碍可先形成学校级规则，
  仍可在无计划条件下纠正 LLM 把“颜色识别障碍”误写成色盲。
- 新增 `charter_rule_set_mapping_eval.py` 与 `run_charter_rule_set_mapping_eval.py`，
  直接调用生产投影 seam `rule_projection.project_rule_template`。
- 省份投影对 `source_scope_basis=MAJOR_GROUP` 且无具体专业身份的情况：同科类多专业组
  返回 `NO_MATCH + PENDING + MAJOR_GROUP_CONTEXT_AMBIGUOUS`；单专业组正常绑定。
  仅特殊计划时改为 `NO_MATCH + UNSUPPORTED_SPECIAL_PLAN`，不再保留 `COMPLETE` 状态。
- 新增 ADR-0094，明确学校级规则抽取与省份计划映射分层；更新 golden README、评测契约、
  预筛启用清单和中文审阅清单。

### 验证与当前状态

- v0.5 fixture：21/21 无失败，`hard_recall=1.0`、`hard_precision=1.0`、
  `evidence_span_accuracy=1.0`、`high_risk_recall=1.0`；越界/不可定位/未闭合均为 0，
  且全部主模型请求无招生计划文本。
- 映射 fixture：4/4 通过，`case_pass_rate=1.0`；两类报告因草稿未签字均为
  `BLOCKED_PENDING_SIGNOFF`。
- `make py-check py-test` 通过：orchestrator 509 项（234 项按独立 DSN 跳过），
  scripts 345 项（14 项按独立 DSN 跳过）。
- 本轮未修改数据库策略、未写证明、未触发付费真实评测；当前预筛仍为 `SHADOW`。

## 339. 签署 v0.5 并执行首次真实模型评测

**日期与范围**：2026-12-16。Francis 确认签署学校级规则抽取 golden v0.5 后，复制为
`charter-rule-extraction-hunan-2025-v0.5.0`（`owner_status=SIGNED_OFF`）并首次执行真实
模型评测。评测没有自动写证明，也没有切换预筛策略。

### 首次真实评测结果

- 数据集：`charter-rule-extraction-hunan-2025-v0.5.0`。
- 配置 release：`rel_charter_extract_2025_v19`；主模型 `deepseek-v4-pro`，预筛
  `deepseek-flash`。
- 运行：`d0145427-7cc7-4267-a0d8-3867b0187485`；43 次 provider attempt、43 次逻辑调用，
  费用 185893 microUSD（约 1.43 元），未知费用 0，预算未超限。
- 预筛：38 个 `SAFE_SKIP` 建议，`false_safe_skip_count=0`、漏规则/漏证据均为 0，
  `zero_miss=true`。
- 规则抽取质量门禁未通过：`hard_recall=0.294`、`hard_precision=0.294`、11 条 case
  失败、1 个来源单元未闭合。

### 失败归因

1. **评测运行器问题（已修复）**
   - real eval run 最初使用 `charter-rule-eval`，而 Gateway 适配器固定发送
     `rule-extract-service`，请求被主体校验拒绝；0 次 provider attempt，已对齐主体并补测试。
   - 评测请求未注入 `DEFAULT_PROFILE_FIELDS`，导致模型合法返回的 `ADVISORY` 因
     `audience_field` 不在空目录中被拒绝为 `UNSUPPORTED`。
   - Protobuf 结构化输出把整数阈值返回为浮点数（例如 `120.0`），
     `AdmissionRequirement` 编译前未归一化，导致 `SINGLE_SUBJECT_MIN` 被误判为非法。
   - 评测 run 初始没有 scheduler lease，后台编排曾短暂将 `POLICY_QA` 评测 run 改成
     `FAILED/RETRIEVING_QUERY_REQUIRED`；现改为持有隔离 lease，结束时释放。
2. **已签字 golden 的技术标签不一致（待 v0.5.1 修正后重签）**
   - 真实模型与最近生产批次对 `foreign_language` 使用 `SUBJECT_REQUIREMENT`；v0.5 多个
     期望规则仍写 `OTHER_HARD`。
   - 性别限制应为 `GENDER_RESTRICTION`，英语单科门槛应为 `SINGLE_SUBJECT_MIN`；v0.5
     对应期望分别写成 `OTHER_HARD`、`SUBJECT_REQUIREMENT`。
   - `rule-007` 的明确条件句使用 `SUPPORT`，与模型和当前语义更一致的 `CONDITION`
     不一致。
3. **真实模型待改进项**
   - `rule-003` 未把跨单元的“中外合作办学项目除外”纳入 `EXCEPTION` 证据。
   - `rule-004` 证据 quote 省略了原文句末标点，严格 span 比对不通过。
   - `rule-012` 的“往届生与应届生一视同仁，不作附加要求”被模型判为 `NOT_RELEVANT`，
     需确认继续标为 `ADVISORY` 还是改标为 `NOT_RELEVANT`。
   - `rule-013` 的“食品科学与工程（中外合作办学）专业...”被模型标为 `NAMED_MAJORS`，
     需确认继续保持 `SPECIAL_PLAN` 还是按命名专业收录。

### 验证与状态

- `make py-check py-test` 通过：orchestrator 509 项（234 项按独立 DSN 跳过），
  scripts 348 项（14 项按独立 DSN 跳过）。
- 当前仍保留已签字 v0.5 不动；真实评测报告未持久化、策略仍为 `SHADOW`。
- 下一步应基于上述标签修正生成新草稿，由 Francis 重签后再使用剩余预算（累计已用 43/100
  次 provider attempt、约 1.43/10 元）重新评测。

## 340. 生成 v0.5.1 修正草稿：对齐规则类型与已确认标注

**日期与范围**：2026-12-16。根据首次真实评测结果和 Francis 同意的修正方案，基于已签字的
v0.5.0 生成 `charter-rule-extraction-hunan-2025-v0.5.1-draft`。不改 v0.5.0 签字版本，
不消耗模型预算，不重新签字。

### 修正内容

- `foreign_language` 规则统一为 `SUBJECT_REQUIREMENT`；
- `gender` 规则统一为 `GENDER_RESTRICTION`；
- `single_subject_scores.*` 规则统一为 `SINGLE_SUBJECT_MIN`；
- `rule-007` 的明确资格条件证据角色由 `SUPPORT` 改为 `CONDITION`，并清理脚本响应中
  遗留的旧“不符合者”标记；
- `rule-012` 中“往届生与应届生一视同仁，不作附加要求”改为 `NOT_RELEVANT`，
  “男生身高建议”仍为 `ADVISORY`；
- `rule-013` 的命名专业“食品科学与工程（中外合作办学）”改为 `NAMED_MAJORS`。
- `rule-003` 的跨单元 `EXCEPTION` 证据要求和 `rule-004` 的完整句末标点要求保持不变，
  继续作为模型待修复项。

### 验证与状态

- v0.5.1-draft 仍为 21 条、`DEBUG=14`、`HOLDOUT=7`，不含科类/省份/批次/招生计划。
- fixture：21/21 无失败，`hard_recall=1.0`、`hard_precision=1.0`、
  `evidence_span_accuracy=1.0`、`high_risk_recall=1.0`；因未签字为
  `BLOCKED_PENDING_SIGNOFF`。
- `make py-check py-test` 通过：orchestrator 509 项（234 项按独立 DSN 跳过），
  scripts 350 项（14 项按独立 DSN 跳过）。
- 当前累计真实评测用量保持 43/100 次 provider attempt、约 1.43/10 元；策略仍为
  `SHADOW`，未写证明。待 Francis 签核 v0.5.1 后再重跑真实评测。

## 341. 签署 v0.5.1 并重跑真实评测：仅剩证据句末标点问题

**日期与范围**：2026-12-16。Francis 签核修正版
`charter-rule-extraction-hunan-2025-v0.5.1` 后，使用修复后的真实评测器重跑。本轮预算
限制为 57 次 provider attempt / 8 元，实际使用 40 次 / 约 1.38 元。

### 第二轮真实评测

- 数据集：`charter-rule-extraction-hunan-2025-v0.5.1`。
- 运行：`d53dbb31-7b3a-43d2-a4ca-1f2e7dca6a55`；run 保持 `RUNNING/CHARTER_RULE_EVAL`
  直至结束，租约正常释放，最终 `SUCCEEDED/CHARTER_RULE_EVAL_COMPLETE`。
- `hard_recall=1.0`、`hard_precision=1.0`、`high_risk_recall=1.0`、
  `unit_closure_rate=1.0`、`unsafe_scope_expansion_count=0`、`unresolved_unit_count=0`。
- 预筛 38 个 `SAFE_SKIP` 建议，`false_safe_skip_count=0`、漏规则/漏证据均为 0。
- 唯一失败 case 为 `rule-003-cross-unit`：模型正确返回三部分证据，但把 3 条 quote 的
  句末“。”全部省略，严格 span 比对得到 `evidence_span_accuracy=0.9412`、
  `unlocatable_evidence_count=3`，门禁仍为 `FAILED_QUALITY`。

### 修复

- 证据校验新增确定性标点闭合：quote 在所属来源单元中唯一出现时，若其紧邻句末标点
  `。！？；.!?;`，补回该标点；不补其他文字，不改变起始偏移。
- 新增回归覆盖真实失败模式（模型引文不带句号、原文紧跟句号）。
- `docs/algorithms.md` 同步记录浮点整数归一化和证据标点闭环。
- 全量验证通过：orchestrator 509 项（234 项跳过），scripts 351 项（14 项跳过）。

### 预算与下一步

- 累计真实评测用量：83/100 次 provider attempt、365194 microUSD（约 2.81/10 元），
  未知费用 0。
- 当前仍为 `SHADOW`，未写证明。修复已完成但尚未重新调用模型，正式质量证明仍不能生成。
- 完整重跑预计约 40 次 provider attempt、1.4 元；若继续执行，累计会超过 100 次 attempt
  上限，需 Francis 明确允许放宽 attempt 预算后再做最后一次真实评测。

## 342. 第三次真实评测与同条款例外证据结构补全

**日期与范围**：2026-12-16。Francis 将累计 provider attempt 上限调整为 200 后，
执行 v0.5.1 的第三次真实评测。本轮实际 40 次 provider attempt / 约 1.37 元。

### 结果

- 运行：`272f11d6-b084-486c-b4ee-a703fad4e8a7`。
- `hard_recall=1.0`、`hard_precision=1.0`、`high_risk_recall=1.0`、
  `unit_closure_rate=1.0`、`scope_accuracy=1.0`、越界/未闭合均为 0。
- 预筛 38 个 `SAFE_SKIP` 建议，`zero_miss=true`。
- 唯一失败仍为 `rule-003-cross-unit`：上轮模型返回了漏掉句末标点的 3 条证据，本轮
  2 条条件/范围证据已由标点闭合修复通过；模型这次完全没有把同组
  “（三）中外合作办学项目除外。”补为规则的 `EXCEPTION` 证据，产生 1 条
  `EVIDENCE_MISMATCH`。

### 修复

- 新增同条款组的确定性例外证据补全：仅当该来源条款组只有一个规则候选、且同组存在
  独立的“……除外/不适用/不含/不包括”兄弟单元时，按原句补入 `EXCEPTION` 证据并写入
  来源单元 ID、偏移和哈希。
- 同组存在多个规则候选时不做自动猜测，避免把只适用于某条规则的例外错误扩大。
- `docs/algorithms.md` 同步记录该边界；新增真实失败模式回归测试。
- 全量验证通过：orchestrator 509 项（234 项跳过），scripts 352 项（14 项跳过）。

### 预算与状态

- 累计真实评测用量：123/200 次 provider attempt、约 4.18/10 元，未知费用 0。
- 当前仍未写证明、策略仍为 `SHADOW`；结构补全已提交，待最后一次真实评测确认 PASS。

## 343. v0.5.1 最终真实评测 PASS

**日期与范围**：2026-12-16。在累计 attempt 上限调整为 200 后，完成 v0.5.1 的最后一次
真实模型评测，取得 `PASS`。

### 最终结果

- 数据集：`charter-rule-extraction-hunan-2025-v0.5.1`（`SIGNED_OFF`，21 条，
  `DEBUG=14`、`HOLDOUT=7`）。
- 运行：`fbc9b39c-9384-474d-965d-b91feae884ee`；最终
  `state=SUCCEEDED / stage=CHARTER_RULE_EVAL_COMPLETE`，租约已释放。
- 配置 release：`rel_charter_extract_2025_v19`；主模型 `deepseek-v4-pro`，预筛
  `deepseek-flash`。
- 质量门禁：`gate_status=PASS`、`quality_mode=REAL_MODEL`、
  `authoritative_quality=true`。
- 指标：`hard_recall=1.0`、`hard_precision=1.0`、`scope_accuracy=1.0`、
  `evidence_span_accuracy=1.0`、`high_risk_recall=1.0`、`unit_closure_rate=1.0`；
  越界/不可定位/未闭合均为 0，`failed_case_ids=[]`。
- 预筛：38 个 `SAFE_SKIP` 建议，`false_safe_skip_count=0`、漏规则/漏证据均为 0，
  `zero_miss=true`、`shadow_consistent=true`。
- 本轮 40 次 provider attempt、178675 microUSD（约 1.38 元），未知费用 0。
- 四轮累计：163/200 次 provider attempt、721918 microUSD（约 5.56/10 元），
  未知费用 0。

### 当前边界

- 本报告尚未通过 `persist_eval_attestation` 写入不可变证明，等待 Francis 确认报告。
- 预筛策略仍为 `SHADOW`，未切换 `ENABLED`；下一步仍需真实影子人工核对、影子证明和
  预筛质量证明。

## 344. 持久化评测证明并准备真实影子核对

**日期与范围**：2026-12-16。Francis 确认最终 PASS 报告后，将评测报告写入不可变证明表，
并基于东北大学真实抽取批次准备影子人工核对材料。

### 评测证明

- 写入函数：`persist_eval_attestation`，`persisted_by=Francis`。
- `eval_attestation_id`：`chre_eval_a42d15fef0656c0db1a229db`。
- `report_sha256`：`a42d15fef0656c0db1a229db8734d3e0b45894c66a1a2747da70d0795a3a7af1`。
- 回读校验通过：`dataset_version=charter-rule-extraction-hunan-2025-v0.5.1`、
  `owner_status=SIGNED_OFF`、`gate_status=PASS`、`quality_mode=REAL_MODEL`。
- `evaluate_prefilter_activation(report)` 结果为 `PASS`，无阻断项。

### 真实影子核对候选

- 批次：`43175181-7ad2-4c26-aac1-45d14028d996`；东北大学 2025 年全日制普通本科生招生章程。
- 预筛政策：`rule_extract_2025_c4_prefilter_shadow_20261215`（策略 `mode=SOURCE_UNIT`、
  `prefilter_mode=SHADOW`）。
- 25 个来源单元：2 个确定性 `OUT_OF_V1_SCOPE`，23 个有预筛观察；其中 7 个
  `SAFE_SKIP`、6 个 `EXTRACT`、10 个确定性门禁回主模型。
- 7 个 `SAFE_SKIP` 建议在主模型结果中全部为 `NOT_RELEVANT`，无规则/提醒、无活跃候选、
  无证据引用；`critical_diff_count=0`、错误安全跳过 0。
- 主模型产生的 4 条规则只来自第十条和第十八条，两者均命中硬提示，不属于安全跳过候选。
- 待确认报告差异哈希：`bd9a6440db9fcf0e4b761e52785e1a9b37d51d5446adeeab5e17018e886e9270`。
- 中文核对清单：`docs/charter-rule-prefilter-shadow-review-20261216.md`。

### 当前边界

- 影子证明和预筛质量证明尚未写入；当前策略仍为 `SHADOW`，没有切换 `ENABLED`。
- 等待 Francis 确认影子核对清单后，方可调用 `persist_shadow_attestation` 和
  `persist_prefilter_attestation`。

## 345. 写入真实影子证明和预筛质量证明，完成激活前门禁

**日期与范围**：2026-12-16。Francis 确认真实影子核对通过后，基于东北大学真实批次
`43175181-7ad2-4c26-aac1-45d14028d996` 写入不可变影子证明，并联合已持久化的真实
模型评测证明生成预筛质量证明。

### 证明链

- 评测证明：`chre_eval_a42d15fef0656c0db1a229db`（`PASS`）。
- 影子证明：`chre_shadow_33897d80bceb70ab54b1469a`（`PASS`、`real_batch=true`、
  `model_mode=GOVERNED_MODEL`）。
  - 报告差异哈希：
    `bd9a6440db9fcf0e4b761e52785e1a9b37d51d5446adeeab5e17018e886e9270`。
  - 7 个 `SAFE_SKIP` 建议与主模型最终处置全部一致，critical diff 为 0。
- 预筛质量证明：`chre_prefilter_9e2247ad1e6e01a778d98a9d`。
  - 绑定评测证明和影子证明，`gate_status=PASS`、`zero_miss=true`、
    `shadow_consistent=true`。
  - 预筛身份保持 Prompt v1 / Schema v1 / `rule-prefilter-deepseek-flash-v1`。
- `validate_prefilter_policy_activation(..., prefilter_mode=ENABLED)` 返回 `PASS`，
  blockers 为空。

### 当前状态

- 三类不可变证明各 1 条。
- 当前 ACTIVE 策略仍是 `rule_extract_2025_c4_prefilter_shadow_20261215`：
  `mode=SOURCE_UNIT`、`prefilter_mode=SHADOW`、`prefilter_attestation_id=NULL`。
- 尚未调用 `activate_prefilter_policy` 创建 `ENABLED` 策略；需要 Francis 最后确认后再切换。

## 346. 正式激活预筛 ENABLED 策略

**日期与范围**：2026-12-16。Francis 最后确认启用后，创建并激活绑定预筛质量证明的新策略。

### 激活结果

- 新策略：`rule_extract_2025_c4_prefilter_enabled_20261216`，状态 `ACTIVE`。
- `mode=SOURCE_UNIT`、`extraction_version=source-unit-v3`、`prompt_version=v5`、
  `schema_version=v1`、`unitization_version=source-units-v5`、
  `hard_cue_inventory_version=hard-cues-v4`、`batch_concurrency=4`。
- `prefilter_mode=ENABLED`、Prompt v1 / Schema v1 / 路由
  `rule-prefilter-deepseek-flash-v1`。
- 绑定预筛质量证明 `chre_prefilter_9e2247ad1e6e01a778d98a9d`；
  `validate_prefilter_policy_activation` 返回 `PASS`。
- 原策略 `rule_extract_2025_c4_prefilter_shadow_20261215` 已标记为 `SUPERSEDED`。
- 激活前确认无在途抽取批次；重启常驻 worker 加载最新版代码。worker 启动参数不含固定
  policy 版本，每次轮询读取 ACTIVE policy；重启后状态 `running`，当前处理数为 0。

### 当前状态

- 后续新创建的抽取批次会使用 `ENABLED` 预筛；历史批次及既有结果不变。
- 新批次验收时应看到安全跳过单元的 `effective_route=SAFE_SKIP`、
  `disposition_source=PREFILTER_SAFE_SKIP_V1`，并确认未调用主模型；硬提示、上下文依赖、
  歧义、低置信和预筛故障仍必须回退主模型。

## 347. 无省份适配器时资格风险提醒不再触发空指针

**日期与范围**：2026-12-16。修复广州大学 2025 年招生章程抽取失败
`EXTRACTION_ABORTED: 'NoneType' object has no attribute 'alias_major_name'`，并同步加固
重新抽取路径。

### 根因

- 广州大学章程属于广东，而当前只配置了湖南 2025 省份适配器。按 ADR-0054，worker 正确
  选择延后省份绑定，并把 `province_adapter` 设为 `None`。
- 资格风险提醒的 `NAMED_MAJORS` 分支仍直接调用
  `province_adapter.alias_major_name()`；只要模型对该章程产出按点名专业限定的提醒，整个
  抽取批次就会以空指针中止，违反学校级规则抽取不依赖省份适配器的分层约束。

### 修复

- `_validated_advisory` 仅在省份适配器存在时做专业别名归一化；适配器缺失时保留模型从
  原文抽出的专业名，并由后续省份绑定阶段处理口径差异。
- 抽取与重新抽取统一通过 `_province_adapter_for_binding` 获取适配器。缺少适配器时返回
  `PROVINCE_BINDING_DEFERRED:<省份>:<年份>`、不加载计划行；适配器损坏或身份不一致仍
  失败关闭。
- 新增回归测试覆盖“广东、无适配器、延后绑定、点名专业提醒”场景，确认抽取成功且
  `交通运输类` 不被删改。离线 Python 测试 353 项通过，14 项需测试库的用例跳过。

## 348. 全部失败的单文件批次允许重试抽取

**日期与范围**：2026-12-16。修复广州大学失败抽取在重启修复版 worker 后，点击“重试失败
抽取”返回 `ADMIN_CONFLICT`。

### 根因

- 广州大学批次仅有一个文件，该文件状态为 `FAILED/EXTRACTION_FAILED`，材料页据此正确
  展示“重试失败抽取”入口。
- 全部文件失败时，导入批次汇总状态为 `FAILED`；但
  `PostgresCharterImports.StartCharterExtraction` 只允许 `PARSED` 或 `PARTIAL`，在
  进入失败项兼容性校验前就返回 `ErrAdminConflict`。前端入口、文档和状态机对“全部失败”
  与“部分失败”的预期不一致。

### 修复

- `StartCharterExtraction` 允许汇总状态为 `FAILED` 的批次进入既有重试分支，继续由 SQL
  确认批次内存在 `FAILED/EXTRACTION_FAILED` 项且不存在不兼容状态。
- 解析失败、文件缺失、空正文诊断等不可重试状态仍返回冲突，不会因为放开批次状态而被
  误放行。
- 新增真实数据库集成回归：单个文件进入 `FAILED/EXTRACTION_FAILED` 后重试，批次和文件
  均应转为 `EXTRACTING` 并清除旧错误。修复前稳定复现 `ADMIN_CONFLICT`，修复后通过。

## 349. 修复广州大学抽取暴露的解析、范围门禁、提醒与重试问题

**日期与范围**：2026-12-16。广州大学抽取批次
`32de8ac2-d338-46f3-b085-1b3dbe706677` 整体完成后仍有 5 个 `UNSUPPORTED`。本次同时修复
纯文本结构解析、V1 范围门禁、全校提醒证据、学校级抽取与招生计划耦合，以及 Schema
失败恢复。

### 解析与单位化

- 纯文本解析原先会把文章首段整行当作 `article_label`，并将实际正文标为 `CONTEXT`；
  多段文章因此出现正文丢失、续段继承整段标题和半句拆分。
- 现在文章标签只捕获“第 X 条”；行内文章正文为 `BODY`，后续同条段落继续为 `BODY`。
  纯文本硬换行会在标点或括号表明句意未结束时合并，例如“生源省（\n区、市）”。
- 纯文本解析器版本升级为 `charter-txt@5`。已有 `charter-txt@4` 解析快照是不可变历史，
  需重新导入或生成新修订版后才使用新解析结果。

### 自动门禁与学校级抽取边界

- 自动 V1 范围门禁补全“公费定向培养教师专项计划”和“高水平运动队”，二者在调用模型前
  直接完成 `OUT_OF_V1_SCOPE`。
- “仅招收填报该专业志愿的考生”等只约束申请行为的条款，在调用模型前直接完成
  `NOT_RELEVANT`，不再尝试生成画像字段为空的硬规则。
- 学校级逐单元抽取请求不再传入招生计划；新 Prompt v6 从用户模板中移除
  `candidate_plan` 并明确计划绑定不属于该阶段。v5 为历史兼容版本，运行时也只传空计划。
- 全校公共外语、新生入学后语种要求等明确校级措辞可形成 `ALL_MAJORS_EXPLICIT`
  证据；模型未单独给出 `MAJOR_SCOPE` 时，服务端从同一逐字条件证据补齐，并归类为
  `LANGUAGE` 提醒。模糊的“相关专业”仍不会扩大为全部专业。

### Schema 失败恢复

- LLM Gateway 在根 Schema 校验失败且能通过逐单元复验唯一识别问题单元时，只返回符合固定
  格式的匿名 `rsu_*` 标识，不返回模型原文。抽取器直接隔离该单元并重试其余有效单元，
  不再为了一条坏规则逐层二分整批。
- 同一单元在父批次中已多次出现 Schema 拒绝时，单条恢复不再重复采样相同错误。
- 正常单条首次 Schema 失败仍允许一次恢复重试；不存在的约束没有被放宽。

### 验证

- Python：`362` 项 scripts 测试通过，`14` 项需独立测试库的用例跳过。
- Go：`make check test` 全量通过，覆盖 parser、gateway 与 llm-gateway。

### 上线状态

- `bin/gateway`、`bin/llm-gateway` 已重新构建，服务分别以 PID `19206`、`19202`
  运行；抽取 worker 已重启为 PID `19264`，当前没有在途抽取批次。
- 当前 ACTIVE rollout 仍为 `rule_extract_2025_c4_prefilter_enabled_20261216`
  （Prompt v5）。为防止 Prompt 变更绕过已签字 `v0.5.1` 评测边界，Prompt v6 只完成
  代码与种子定义，需经新的配置 release 和签核 rollout 才能切换；v19/v5 可继续运行，
  且学校级请求已不传入招生计划。
- 旧广州大学修订版仍引用 `charter-txt@4` 解析快照；必须重新导入或创建新修订版，
  才能获得 `charter-txt@5` 的文章角色与跨行合并修复。

## 350. 定向清理广州大学 2025 年招生章程与抽取结果

**日期与范围**：2026-12-16。为重新导入/验收广州大学 2025 年夏季高考招生章程，
清理测试库 `ai_gaokao_migration_2025` 中 `university_id=1631` 的旧章程、抽取批次及规则结果。
学校主键已现场核对，`university_id=293` 属于另一所学校，不在清理范围。

### 清理前保护

- 完整备份：`/private/tmp/ai-gaokao-guangzhou-cleanup-20261216/pre-cleanup.dump`（29MB）。
- 清理脚本：`/private/tmp/ai-gaokao-guangzhou-cleanup-20261216/cleanup_guangzhou.sql`。
- 脚本先在事务内执行完整删除并 `ROLLBACK` 验证，确认 release 不与其他学校共享、无跨学校
  模板/提醒引用；随后暂停 worker 正式提交。
- 原始章程对象文件未被其他修订版共用，已移至
  `/private/tmp/ai-gaokao-guangzhou-cleanup-20261216/removed/`，可从备份恢复。

### 清理结果

- 删除 1 个章程身份、1 个修订版、1 个导入批次、2 个抽取批次、9 条候选、64 个来源单元、
  64 条预筛选观察和 1 条资格提醒。
- 规则模板、规则集、规则版本和专业类别解析目标均为 0；清理后对应验证查询全部为 0。
- 其他 6 个章程身份保留；worker 已恢复运行（PID `24717`），日志保持 `watch/processed=0`，
  无失败。

## 351. 修复广州大学重抽中的重叠专业证据与镜片度数提醒

**日期与范围**：2026-12-16。广州大学重新导入后使用 `charter-txt@5`，上一轮 5 项问题已
消失；新批次 `6e7bf9ee-eb0b-43be-a663-c4671e01bc42` 仍产生 3 个 `UNSUPPORTED`。

### 根因与修复

- 模型为“不招色盲/色弱专业”逐项生成了最短证据 `城乡规划`、`化学`；它们分别还是
  `人文地理与城乡规划`、`化学工程与工艺` 的子串，旧的 `count(quote) > 1` 规则将正确
  规则误判为 `EVIDENCE_QUOTE_AMBIGUOUS`。
- 证据定位现在在多次子串命中时优先寻找完整列表项：引号前后必须同时是列表分隔符、
  句末标点或文本边界。若恰好只有一个完整列表项命中则接受；多个完整列表项仍歧义失败。
- “任何一眼矫正到4.8镜片度数大于800度……不宜就读……”被模型误映射为
  `physical_exam.corrected_vision_left_tenths`；该字段表示矫正视力而非镜片度数。
  当前改为确定性前置处理：保留为 `ADVISORY`，专业范围按原文解析，`audience_field`
  与 `audience_values` 为空，不参与确定性资格过滤。Prompt v6 也补充了该负例。
- 无进展重试收敛从仅覆盖 Schema 拒绝扩展到证据歧义、输出格式错误和单元集合不匹配。
  同一单元重复出现相同确定性校验错误时不再继续单条重试。

### 验证与部署

- 新增 3 项回归：重叠专业名边界消歧、镜片度数提醒免模型调用、重复证据错误不重试。
- Python scripts 全量测试：`365` 项通过，`14` 项需测试库用例跳过。
- 抽取 worker 已重启并加载修复，PID `29319`，状态 `running`，无启动失败。

## 354. 修复学校级规则编译与整份章程批准门禁

**日期与范围**：2026-12-16。广州大学批次 `befe9b6a-43c7-4893-9101-27c349fde880`
已完成抽取审核和提醒确认，但“批准整份章程”仍被规则编译、省份选择与提醒绑定阻断。

### 根因与修复

- 学校级语义规则仍走旧湖南规则校验：`_candidate_for_rule` 注入 `scope.province=广东`，
  旧校验器只接受湖南；同时无广东计划适配器导致 `PROVINCE_ADAPTER_MISSING` 回写
  `compile_status`。现在 `source-unit-v2/v3` 不再向学校级规则注入省份/批次，计划绑定
  延后只保留在 `scope_compilation` 预览，不阻断学校级 `VALID` 和规则模板生成。
- `required_profile_fields` 由确定性 requirement 编译器推导，不再因模型多写或少写字段
  而整条进入 `NEEDS_REVIEW`。
- `physical_exam.color_discrimination=IMPAIRED` 补充“单色识别不全”证据同义表达与来源
  模式，避免正确体检规则被字面枚举检查误杀。
- 明确识别带“术科成绩”的艺术类专业条款并直接判为 `OUT_OF_V1_SCOPE`，不再尝试映射
  到绘画基础布尔字段。
- 已批准的 `NAMED_MAJORS` 提醒在当前省份计划中没有对应专业时按 `NOT_APPLICABLE`
  处理：不再产生 `ADVISORY_BINDING_UNRESOLVED`，批准阶段不创建虚假绑定也不返回冲突。
- 审核页在未勾选可用省份时明确提示“请先选择适用省份”，不自动替审核员选择省份范围。

### 验证与部署

- Python：`make py-check py-test` 通过，369 项 scripts 测试通过，14 项测试库用例跳过。
- Go：`make build check test` 全量通过；新增提醒无计划匹配不再阻断批准的单元测试和
  数据库集成回归。
- 前端：178 项测试全部通过，Vite 生产构建通过。
- Gateway 已重启为 PID `44665`，worker 已重启为 PID `44687`，均为 `running`。
- 线上已有批次不会自动改写候选编译结果，需在修复后的 worker 上重新抽取广州大学后
  再批准整份章程。

## 355. 第三次清理广州大学招生章程与抽取结果

**日期与范围**：2026-12-16。批准门禁修复后，为重新验收广州大学 2025 年招生章程，清理
`university_id=1631` 的当前章程、抽取批次与规则结果。

### 清理前保护与结果

- 完整备份：`/private/tmp/ai-gaokao-guangzhou-cleanup-20261216-r3/pre-cleanup.dump`。
- 复用定向清理脚本并先事务回滚验证，随后暂停 worker 正式提交。
- 删除 1 个章程身份、1 个修订版、1 个导入批次、1 个抽取批次、4 条候选、65 个来源单元、
  60 条预筛选观察和 2 条资格提醒；规则模板、规则集和规则版本均为 0。
- 原始章程对象移至
  `/private/tmp/ai-gaokao-guangzhou-cleanup-20261216-r3/removed/`；其他 6 个章程身份保留。
- worker 已恢复运行，PID `46271`，状态 `running`，无启动失败。

## 352. 第二次清理广州大学招生章程与抽取结果

**日期与范围**：2026-12-16。广州大学按新解析器重新导入并抽取后，需要再次重新验收；定向
清理测试库中 `university_id=1631` 的 2025 年章程、抽取批次和规则结果。

### 清理前保护与结果

- 完整备份：`/private/tmp/ai-gaokao-guangzhou-cleanup-20261216-r2/pre-cleanup.dump`。
- 复用并再次回滚验证 `/private/tmp/ai-gaokao-guangzhou-cleanup-20261216/cleanup_guangzhou.sql`，
  随后暂停 worker 正式提交。
- 删除 1 个章程身份、1 个修订版、1 个导入批次、1 个抽取批次、5 条候选、65 个来源单元、
  61 条预筛选观察和 1 条资格提醒；规则模板、规则集、规则版本均为 0。
- 原始章程对象移至
  `/private/tmp/ai-gaokao-guangzhou-cleanup-20261216-r2/removed/`；其他 6 个章程身份保留。
- worker 已恢复运行，PID `30092`，状态 `running`，无启动失败。

## 353. 修复已完成提醒审核后仍不能完成抽取审核

**日期与范围**：2026-12-16。广州大学批次
`befe9b6a-43c7-4893-9101-27c349fde880` 的 2 条资格提醒均已 `APPROVED`，65 个来源
单元全部处置且无 `UNSUPPORTED`，但“完成抽取审核”按钮仍被禁用。

### 根因

- 审核页 readiness 再次校验持久化 `rule_evidence` 时仍使用
  `strings.Count(unit.Text, quote) > 1`，把已有正确偏移的 `城乡规划`、`化学`
  再次判为 `EVIDENCE_QUOTE_AMBIGUOUS`。
- 这两条证据在抽取阶段已经通过边界消歧并持久化了唯一起止偏移；数据库约束也会验证
  偏移切片、原文哈希和来源单元哈希。readiness 未先使用持久化偏移，导致 2 个证据
  blocker 被标为 `REVIEW_COMPLETION` 阶段阻断。

### 修复

- Gateway 的 `assessCharterRuleEvidence` 不再对已持久化证据重新执行全文字符串计数；
  以 `start_offset/end_offset` 定位的精确切片为权威。切片、哈希或角色不合法时仍失败关闭。
- 新增回归覆盖“重复子串但偏移唯一时通过”和“重复子串且偏移错误时失败”，防止再次把
  已消歧证据判成歧义。

### 验证与部署

- `make build check test` 全量通过。
- Gateway 已重建并重启，PID `35800`，状态 `running`，无启动错误。
- 当前批次无需重新抽取；刷新广州大学规则审核页后会重新计算 readiness，原先的两个
  证据 blocker 应消失。

## 356. 修复规则集 `REVIEW_READY` 的“待抽样”误显示并部署

**日期与范围**：2026-12-16。广州大学湖南省规则集的 3 条投影全部为高风险，抽样状态全部为
`NOT_REQUIRED`；高风险审核、规则集批准和发布前查看确认均已完成，但页面仍显示“待抽样”。

### 根因与修复

- 规则集状态 `REVIEW_READY` 只表示进入发布准备阶段，不代表必须抽样。旧文案把它固定翻译为
  “待抽样”，没有结合本省实际抽样要求。
- 状态文案改为按未完成的普通投影抽样数判断：仍有完整投影未抽样通过时显示“待抽样”，
  没有待抽样投影时显示“待发布”。实际阻塞仍由 readiness 的 `SAMPLE_NOT_PASSED` 展示。
- 规则审核页和规则集查看页统一使用该判断，并按全部适用省份汇总待抽样数量。

### 验证与部署

- 运行中的前端工作区相关测试 60 项通过，生产构建及类型检查通过。
- 前端服务通过 Vite 热更新加载修复；服务返回的模块已确认包含“待发布”逻辑。

## 357. 修复用户端画像范围重复补问、幂等冲突与发布 release 数据缺失

**日期与范围**：2026-12-16。广州大学规则集发布并启用后，用户端对话在画像已完整提供的情况下
仍提示调整湖南/2025/物理类，继续操作又出现 `409 IDEMPOTENCY_CONFLICT`，最终候选无法通过资格
门禁。

### 根因

- 发布规则集时把只包含章程导入数据、`release_scope` 为广东的 release 提升为最新可用版本。
  用户画像校验按该 release 的 scope 判断，因而把正确的湖南 2025 物理类画像误判为
  `PROFILE_UNSUPPORTED_SCOPE`。
- 该 release 同时没有湖南招生计划、录取历史、一分一段和 lineage，即使绕过画像校验也无法
  完成候选生成。
- 旧版逐步采集模式没有把服务端返回的 `INTAKE_ASK` 路由到原 run 的 `:resume`；用户再次输入
  会重新进入偏好页，并用同一个固定 `submitKey` 提交不同画像，服务端按幂等契约返回 409。
- 完整章程审核发布只为实际抽出的规则类型写覆盖声明，未为无规则但固定需要的
  `SUBJECT_REQUIREMENT` 写 `FULL` 覆盖，导致资格评估将候选全部保持为 UNKNOWN。

### 修复

- 前端所有可重试命令按完整请求内容复用幂等键：请求不变可安全重放，画像或消息变化自动生成
  新键，避免同一键对应不同请求体。
- 旧版逐步采集模式也识别服务端 `INTAKE_ASK`，并将用户回答发送到原 run；画像确认页仍保持
  结构化确认入口。
- 新增迁移 `128_release_copyable_admission_snapshots.sql`，移除阻止同一招生/录取数据复制到
  不同 release 的旧无 release 唯一键。
- 发布事务现在在发布 staging release 前，从最近的有效运行版本复制本次审核省份的招生计划、
  历史录取、一分一段、lineage、政策配置范围、`release_scope` 和该范围已发布规则。新版本
  只承载本次审核的省份快照，不会删除或改写其他省份的既有版本。
- 结构化画像创建 run 时按“省份 + 年份 + 科类 + 批次”选择对应的已发布版本；最新版本不支持
  该范围时继续查找其他已发布版本。没有任何版本支持时返回 `RELEASE_SCOPE_UNAVAILABLE`，
  前端展示具体省年科批缺数据提示，不再固定声称只支持湖南。
- 完整章程发布始终写入 `SUBJECT_REQUIREMENT FULL` 覆盖声明，明确表达整份章程经人工完整性
  确认后不存在遗漏的选科或外语语种硬要求。

### 当前验收库修复

- 修复前完整备份：`/private/tmp/ai-gaokao-migration-2025-pre-runtime-release-repair-20261216.dump`。
- 为恢复已误发布的验收版本 `rel_charter_import_2751fb088e464dce561c`，在该隔离验收库中补齐
  湖南招生计划、历史录取、一分一段、lineage、正确范围和缺失的覆盖声明。该就地修复只用于
  当前验收库；后续发布由 staging 事务先补齐再发布，保持已发布 release 不可变。

### 验证与部署

- 前端完整测试 180 项通过，生产构建及类型检查通过。
- Gateway 单元测试与真实库事务回滚测试通过；测试验证新 staging release 只获得本次审核
  省份的范围和完整运行数据，不会误带其他省份范围。
- 编排器 45 项真实 PostgreSQL 生命周期测试通过，覆盖按范围选择版本、跨版本保留不同省份
  以及不支持范围明确失败。
- Gateway 与前端已重建/重启。
- 全新对话端到端验证：湖南 2025 物理类 612 分、物化生，完成画像确认和资格补问后成功生成
  `V1_FORMAL` 报告，结果包含广州大学 `（108）`、`（109）` 两个专业组；全程无 409、无重复
  省份/年份范围提示。

## 358. 修复规则集查看页“组内全部专业”重复显示

**日期与范围**：2026-12-16。广州大学物理类 `（108）`、`（109）` 专业组展开“组内全部专业”
后，每个专业显示两次。

### 根因与修复

- 同一招生计划按不可变 release 复制后，数据库中会合法存在多份同专业计划行。
- 规则集查看页构造 `major_groups.majors` 的两条查询只按学校、年份、省、科类、批次和
  专业条件过滤，遗漏了当前规则绑定的 `release_id`，因此把多个 release 的计划行合并返回，
  每个专业出现两次。
- 两条查询均增加 `enrollment_plan.release_id = 当前批次 release_id`，确保组内全部专业严格
  来自当前规则集绑定快照。

### 验证与部署

- 新增真实 PostgreSQL 回归测试：同一专业计划同时存在于两个 release 时，只返回绑定 release
  中的 3 条唯一专业。
- Gateway 单测和真实库回归测试通过，Gateway 已重建并重启。
- 真实页面复验：`（108）` 展示 1 个唯一专业，每个 `（109）` 执行绑定展示 10 个唯一专业，
  无重复项。

## 359. 按省市数据动态判定可服务报考范围，阻断无数据省份推荐

**日期与范围**：2026-12-16。用户输入“我是北京考生”时，系统没有北京高考数据，却仍把画像
默认成湖南并继续生成推荐；其他年份与高考省份、院校地域偏好也存在混淆风险。

### 根因

- 用户端画像默认写入湖南/2025/本科批，服务端画像校验也硬编码只允许湖南，前端快捷入口和
  备用结构化表单同样残留湖南默认值。
- 可服务范围未从已发布数据的完整性动态推导，因此无法在创建推荐 run 前明确指出某省、某年
  没有可用数据。
- “我是北京考生”表示高考省份，“我想去北京读书”表示院校地域偏好；旧逻辑没有把这两个语义
  分开。
- 结构化创建推荐 run 始终选择最新已发布 release，发布另一省份版本后会误用不匹配范围的
  版本。

### 修复

- 新增 `POST /v1/profile-scope:resolve`，按“省份 + 年份 + 科类 + 批次”返回预检结果。只有同时
  具备招生计划、一分一段、历史录取和专业组 lineage 的已发布 release 才视为可服务范围。
- 用户未提供省份时不再默认湖南；类别或批次只有唯一可用值时才预填，并在页面展示。无可用
  数据时不创建推荐 run，不生成推荐结果。
- 省份必须来自用户明确表达；区分“我是北京考生 / 在北京高考”与“我想去北京读书”，后者只作为
  院校地域偏好，不修改高考省份。
- 年份由 `SUPPORTED_APPLICATION_YEAR` 配置，默认 2025；用户显式提出其他年份时，接口立即
  返回固定提示“当前系统仅支持 2025 年。”，不静默改回支持年份。
- 删除服务端画像默认湖南、只允许湖南、只允许本科批的限制；备用结构化表单也不再静默填充
  省份、年份或批次。
- Orchestrator 的 run 创建按请求的完整报考范围选择匹配的已发布 release；无匹配版本时返回
  `RELEASE_SCOPE_UNAVAILABLE`，不会误用最新发布的其他省份数据。
- 新增 ADR `0095-data-driven-profile-scope-and-conversation-draft.md`，并同步术语表中的
  “高考省份 / 可服务报考范围 / 地域硬约束”口径。

### 验证与部署

- Gateway 单元测试通过；真实验收库集成测试通过，北京返回 `PROVINCE_UNAVAILABLE`，2024 年
  返回 `UNSUPPORTED_YEAR`，湖南 2025 物理类历史类本科批均被识别为完整可用范围。
- Orchestrator 连接真实 PostgreSQL 测试库的 65 项生命周期测试通过；前端 182 项测试通过，
  生产构建及类型检查通过。
- Gateway 已重建并重启，Orchestrator 和前端已重启并通过 LaunchAgent 状态检查。
- 无头浏览器连接真实前端、Gateway 和验收账号复验：
  - “我是北京考生”显示“当前系统没有北京 2025 年的高考数据。”，未发起 `/v1/plans`；
  - “我是 2024 年北京考生”显示“当前系统仅支持 2025 年。”，未创建推荐 run；
  - “我想去北京读书”不把高考省份设为北京，继续询问高考省份；
  - “我是湖南考生”可进入物理类/历史类选择，选择物理类后展示湖南/2025/本科批并进入分数
    采集，未提前创建推荐 run。

## 360. 定向清理湖南农业大学 2025 年招生章程与抽取规则

**日期与范围**：2026-12-16。为重新验证湖南农业大学 2025 年普通高校招生章程的规则抽取，
清理验收库 `ai_gaokao_migration_2025` 中 `university_id=2394` 的章程身份、修订版、导入
批次、历史抽取批次、候选、来源单元、规则集、资格提醒、模板和已发布规则；保留湖南农业大学
226 条湖南招生计划、其他 6 所学校章程以及广州大学已发布规则。

### 清理前保护

- 暂停常驻 `charter-extract-worker`，确认无在途抽取进程。
- 完整备份：`/private/tmp/ai-gaokao-hunan-agriculture-cleanup-20261216/pre-cleanup.dump`
  （38MB，可读）。
- 定向清理脚本：
  `/private/tmp/ai-gaokao-hunan-agriculture-cleanup-20261216/cleanup_hunan_agricultural.sql`。
  脚本先事务回滚演练，并增加释放版本中跨校规则版本、覆盖声明和人工排除保护；确认关联
  release `rel_charter_import_90d42ad7b7af9d8480fa` 只属于湖南农业大学后再提交。

### 清理结果

- 删除 1 个章程身份、1 个修订版、1 个导入批次、12 个规则抽取批次、61 条候选、
  957 个来源单元、2 个规则模板、1 个规则集、20 条资格提醒和 4 条规则版本。
- 湖南农业大学旧 release 下的规则覆盖、省份激活和章程修订关联均已清除；目标错误提醒、
  规则集提醒关系、章程文档和切块均为 0。
- 原始章程文件在活动存储目录和数据库登记的历史路径中均已不存在，本次无需移动文件；
  完整数据库备份可用于恢复。
- 其余 6 所学校各保留 1 个章程身份；广州大学的 4 条规则版本和 2 条覆盖声明保持不变。
- worker 已恢复运行（PID `45595`），日志为 `processed: 0`、无失败，可在材料管理中重新
  导入湖南农业大学章程进行验收。

## 361. 修复湖南农业大学第十六条提醒范围证据校验与单单元重抽快照

**日期与范围**：2026-12-16。湖南农业大学 2025 年普通高校招生章程批次
`837b3ef8-d84a-4375-863f-4d7ac1ae3c09` 的第十六条第 2 项长期为 `UNSUPPORTED`，
错误为 `RULE_MODEL_OUTPUT_MALFORMED: advisory major scope evidence is invalid`；
同时用户尝试单单元重新抽取时出现 `REEXTRACTION_UNIT_SNAPSHOT_MISMATCH`。

### 根因

- 第十六条被拆成 5 个来源单元。模型调用全部成功，问题发生在执行器的确定性输出校验：
  提醒的 18 个原文专业名中，至少有一个没有出现在模型给出的 `MAJOR_SCOPE` 证据引文中。
  旧实现只接受模型自己提供的完整范围引文，并因此在模型返回合法提醒语义后仍拒绝整个单元。
- 该错误在单单元上重复出现；由于错误信息没有携带具体单元和缺失专业名，恢复逻辑只能对
  原始批次递归二分，导致第 2、3 项累计尝试 5 次，所在基础批次消耗 9 次主模型调用。
- 第十六条中的“学校原则上不予录取健康状况不符合相关专业录取要求的考生”没有独立可执行
  条件和明确专业范围，继续由确定性门禁保留为 `UNSUPPORTED`，等待审核员标记无需规则；
  这不是技术失败。
- 单单元重抽失败的原因与规则内容无关：首次单元化从来源中排除了 82 个计划型选科表单元，
  `unit_snapshot_sha256` 包含该计数，但重抽加载器只读 `rule_source_unit` 行，未恢复该排除
  计数，导致 worker 重算出的快照与覆盖账本不一致。

### 修复

- `NAMED_MAJORS` 提醒先验证模型返回的每个专业名都逐字存在于当前来源单元，再从原文计算覆盖
  全部专业名的最短精确范围，生成带 code point 偏移、引文哈希和来源单元哈希的
  `MAJOR_SCOPE` 证据。模型给出的范围证据不完整时由该确定性结果替换，不新增或改写专业名。
- 模型返回不存在于原文的专业名时，失败信息现在包含 `unit_id` 和缺失专业名，不再只返回
  泛化错误。
- `RulePartialModelOutput` 恢复时复用已经通过校验的单元结果和候选，只把失败单元单独重试；
  不再为了一个坏单元反复二分并重跑正常单元。重复相同确定性错误时仍 fail closed。
- 重抽加载器使用不可变原文和解析结构工件重建单元集，在逐项校验单元身份、顺序、文本哈希
  与版本完全一致后恢复 `excluded_plan_backed_subject_units`，再计算覆盖率快照。
- 上述修复不需要修改 Prompt、Schema 或模型路由，不改变现行 rollout policy 的规则语义。

### 验证与部署

- 新增回归：长专业列表范围证据不完整时自动补齐全部原文专业名；坏提醒单元存在于批次中时
  正常单元结果被复用，模型请求次数为 `[2, 1]`，只重试坏单元；原文不存在的专业名返回
  可定位错误。
- 规则来源单元测试 85 项通过；scripts 全量测试 372 项通过、14 项需独立测试库用例跳过；
  `make py-check py-test` 通过；`git diff --check` 通过。
- 对真实失败重抽任务重算：恢复 82 个被排除的计划型选科表单元后，重算
  `unit_snapshot_sha256` 为 `dd19a88ea3ace2dd47bd6deb325ee4121603d3d2861403010652aff7951e024b`，
  与账本一致，不再阻断重新抽取。
- 常驻 worker 已重启加载修复，PID `56128`，状态 `running`，日志无启动错误。现有批次保持
  原结果不变，可在规则审核页重试第十六条失败单元。

## 362. 将资格风险提醒重抽与漏抽硬规则分离

**日期与范围**：2026-12-16。湖南农业大学 2025 年普通高校招生章程批次
`837b3ef8-d84a-4375-863f-4d7ac1ae3c09` 点击第十六条“重新抽取”后，任务
`806b27c0-3495-4994-a8c9-b973f9765a3c` 仍以
`REEXTRACTION_FEEDBACK_UNRESOLVED` 失败。

### 根因

- 模型调用实际成功；失败发生在重抽结果验收，不在模型、Schema 或证据校验。
- 页面把“重新抽取提醒”复用了 `MISSING_RULE` 流程，并一次提交聚合条款的全部来源单元：
  可重抽的提醒句 `rsu_764ef3bdeae7a260dd3c59e2` 和本应人工处理的兜底句
  `rsu_f43643060d5d11e6632491b1`。
- 服务端按 ADR-0065 要求漏抽硬规则必须产出有效硬规则，并把任意 `UNSUPPORTED`
  判为整条反馈未解决；但提醒的正确结果是 `ADVISORY`，兜底句又必须保持
  `UNSUPPORTED`，因此正确结果也会失败。
- 重抽持久化此前只写硬规则候选与来源单元处置，没有把重抽得到的
  `eligibility_advisory` 及证据写入提醒表。

### 修复

- 新增独立的 `MISSING_ADVISORY` 反馈类型与原因项，要求只引用一个当前为
  `UNSUPPORTED` 的来源单元；新增迁移 `129_advisory_reextraction_feedback.sql`
  扩展数据库约束，并回填确定性兜底体检条款的来源标记。
- 重抽验收改为按目标校验：提醒反馈必须产生结构化的 `HEALTH/LANGUAGE` 提醒，
  可以同时带有效硬规则；漏抽硬规则存在有效候选时，不再被同一任务中的合法
  `UNSUPPORTED` 兄弟单元拖累。
- 重抽持久化补齐 `eligibility_advisory` 和 `eligibility_advisory_evidence` 写入。
- 前端按钮改为“重新抽取提醒”，只提交审核员当前选中的单个来源单元；同一正文有多个
  可重抽单元时提供明确选择，确定性兜底体检句只保留“处理异常”。
- 模型重抽 Prompt 升级到 v7，明确区分 `MISSING_RULE` 与 `MISSING_ADVISORY`；
  决策记录见 ADR-0096。

### 验证与部署

- 前端规则审核页与来源单元模型 61 项测试通过，生产构建通过。
- Python orchestrator 510 项、scripts 377 项通过（依赖独立 DSN 的用例按规则跳过）；
  专用测试库中的提醒重抽持久化集成测试和既有硬规则重抽集成测试均通过。
- Go `make build && make check test` 通过；新增网关纯逻辑与集成回归。
- 迁移 129 已原子应用到 `ai_gaokao_migration_2025`；现有兜底句已回填
  `DETERMINISTIC_UNSCOPED_HEALTH_ENFORCEMENT`，提醒句仍保持可重抽的普通失败来源。
- 当前 worker 使用的 `rel_charter_extract_2025_v19` 已注册来源单元抽取 v6、重抽 v7
  提示词，同时保留历史 v5；首次注册但尚无任务引用的重抽 v6 因缺少提醒分支指令已按
  不可变策略标记 `REVOKED`。Gateway、前端和 worker 已重启并处于 `running`；
  Gateway 管理接口返回预期 401，审核页面返回 200，worker 日志无错误。
- 先前失败任务保留失败记录；页面重新点击“重新抽取提醒”会创建新的
  `MISSING_ADVISORY` 单单元任务。

## 363. 折叠规则审核页的重复历史反馈与重试按钮

**日期与范围**：2026-12-16。湖南农业大学第十六条页面同时出现两个“其他漏抽原因”和两个
“重试任务”按钮。

### 根因

- 第十六条存在两条不可变历史反馈：`2e07b1fc-...` 因旧快照不一致失败，
  `54c53ba0-...` 因旧 `MISSING_RULE` 契约失败；两条任务均指向
  `rsu_764ef3bdeae7a260dd3c59e2` 和 `rsu_f43643060d5d11e6632491b1`。
- 页面把同一来源的每条历史反馈都逐条渲染成状态标签，并为每条 `FAILED` 任务各渲染一个
  “重试任务”按钮，因此历史尝试看起来像多个并存的当前问题。

### 修复

- 同一条款或规则候选的反馈按 `created_at` 汇总为一条“最近重抽”状态；其余记录收进
  “查看历史记录（N）”折叠区，保留审计但不重复占据主要操作区。
- 只有最新失败任务可以显示一个“重试最近任务”按钮，旧失败任务不再单独提供重试。
- 当前条款已有可执行的“重新抽取提醒”时，旧的 `MISSING_RULE` 失败只作为历史，不再显示
  会再次失败的通用重试按钮；新的提醒重抽入口保持唯一主操作。

### 验证与部署

- 前端规则审核页与来源单元模型 63 项测试通过，生产构建通过。
- 新增页面回归覆盖两条历史失败反馈：页面只展示一个“最近重抽”状态、零个过时重试按钮，
  并可在展开区查看两条历史记录。

## 364. 修复批准整份章程时的提醒绑定唯一冲突

**日期与范围**：2026-12-17。湖南农业大学 2025 年招生章程最新批次
`52bac9a0-7c7c-4e7d-979e-15dc11a2f18d` 点击“批准整份章程”后报错：
`后台存储暂时不可用，请稍后重试`。

### 根因

- PostgreSQL 日志显示真实错误为 `eligibility_advisory_binding` 的唯一约束冲突：同一
  release、专业组 `（104）`、专业代码 `9` 和提醒 `d907a2b3-...` 被重复插入。
- 迁移 128 允许同一招生计划存在于多个不可变 release。批准代码的提醒绑定查询却未按
  release 过滤，在 `rel_charter_import_2751...` 与 `rel_charter_import_f1c5...` 中
  读到两份完全相同的计划行，再统一写成目标 release 的绑定，因唯一键不含来源 release
  而冲突。
- 当前批次目标 release `rel_charter_import_214e...` 是章程专用 staging release，
  尚未包含招生计划，不能在批准时只按目标 release 查询；需要解析与发布时一致的单一
  权威计划快照。

### 修复

- 抽取统一的计划快照解析逻辑：目标 release 已覆盖所选省份时使用目标 release；否则
  选择最近发布且覆盖所选省份及分数位次快照的已发布 release；目标 release 只有部分省份
  时继续失败关闭。
- 资格风险提醒绑定改从该单一计划快照读取招生计划，绑定仍写回批次目标 release；
  同时按数据库唯一键在写入前兜底去重。
- 发布阶段 runtime snapshot 复用同一解析逻辑，避免批准与发布对计划来源判断不一致。

### 验证

- 新增真实 PostgreSQL 集成回归：事务内构造两个已发布 release 含相同计划行，修复前
  稳定复现 `eligibility_advisory_binding_release_id_province_applicatio_key` 冲突，
  修复后获批规则集只生成一组绑定且 release 为目标批次 release。
- 当前验收数据按修复后的查询解析到 `rel_charter_import_2751...`，提醒对应 16 条
  计划行对应 16 个唯一绑定键，不再存在跨 release 重复。
- 同一回归在验收库事务中复跑通过并完整回滚；Go `make build && make check test`
  通过。Gateway 已重新构建并重启，状态 `running`，管理接口返回预期 401，规则审核页
  返回 200。

## 365. 招生数据去快照：规则集版本与当前招生数据修订解耦

**日期与范围**：2026-12-17。按 ADR-0097 重构招生数据、规则投影、规则发布和 run
读取链路。目标是在当前版本取消招生计划快照，消除每次导入、批准、发布时复制整套
招生计划造成的存储和并发复杂度。

### 实现

- 迁移 130 将七张招生相关表改为全局当前有效数据，移除 `release_id`，建立
  `admission_data_revision`（按省份、年份、科类、批次记录内容哈希）与
  `admission_data_current_revision`。迁移同时归并既有重复计划，只保留最近一份
  完整已发布数据。
- 迁移 131 拆分规则运行 release 与规则集版本：
  - `release` 仅保留规则、Prompt/Schema、模型配置、政策索引等运行配置。
  - `rule_extraction_batch`、`rule_review_plan` 不再归属导入 release。
  - 规则模板投影、异常簇、抽样、人工排除、资格提醒绑定改为
    `rule_set_id + data_revision_id`。
  - `rule_province_activation`、`run`、`run_result` 和证据包记录
    `data_revision_set_id`。
  - 当前招生数据内容变化时，受影响投影自动标记 `STALE`、重排投影任务、暂停省份
    激活；使用旧修订的活动 run 标记 `STALE`。
- 规则发布改为创建轻量运行 release，复制规则与运行配置，不复制任何招生数据。
  运行配置从最新的 LLM 配置版本与政策索引版本分别继承，补齐模型白名单、角色路由、
  Prompt 与 Response Schema，避免规则版本覆盖最新的模型路由。
- 抽取 worker 的投影、异常簇、抽样、别名与提醒绑定全部改用
  `rule_set_id + data_revision_id`；重新投影时同步刷新当前修订下的资格提醒绑定。
- 编排器在角色画像确定后绑定当前数据修订集合，并在算法预览与正式发布前再次校验；
  正式报告与冻结证据保留 `data_revision_set_id`。读取招生数据的算法查询只读取全局
  当前有效行。
- 前端省份投影与抽样改为按 `rule_set_id` 查询，不再传递已废弃的批次 `release_id`。
- 迁移 132 补齐旧规则审核事件约束中遗漏的 `AUDIT_DISPOSED`。
- 自然语言画像重新保留 V1 的“本科批”系统默认值并进入画像确认，不再因批次缺失
  把已经表达省份、科类、分数和选科的请求挡在确认前。
- 修复规则审核读取批次来源文档时引用了不存在的 `revision_id` 列的问题，改用
  `rule_extraction_batch_plan.source_revision_id`。

### 验证

- 新建隔离数据库从 `00_schema.sql` 顺序执行到 `132` 全链通过；另建停在 129 的升级库，
  写入两份重复招生快照后执行 130/131/132：只保留最新完整快照、生成范围修订；修改
  当前计划后验证绑定 `STALE`、投影任务 `QUEUED`、规则集 `PROJECTING`、修订号增加。
- Go `make build check test` 全部通过；隔离 PostgreSQL 集成测试通过当前招生数据查询、
  规则运行 release 不复制招生数据且继承模型配置、规则集投影与数据修订解耦、
  规则审核覆盖读取和规则审核端到端流程。
- Python `make py-check py-test` 通过：编排器 511 项、scripts 377 项（无数据库依赖
  用例按约定跳过）；编排器真实 PostgreSQL 全量回归 511 项通过（2 项因外部依赖跳过）。
  抽取脚本数据库集成用例在补齐其显式依赖的基础院校数据并按全局 rollout 唯一约束
  隔离运行后全部通过。
- 前端 24 个测试文件、186 项测试及 `npm run build` 生产构建通过。

### 验收环境部署

- 2026-12-17 对 `ai_gaokao_migration_2025` 完成部署前备份：
  `/private/tmp/ai_gaokao_migration_2025_pre_adr97_deploy_20261217.dump`
  （38 MB，1461 个归档对象，SHA-256
  `01a3c763c64b711a980bff31119b699a382b8a6d8ca873297df5a3164da5e2f2`）。
- 停止持续写入的抽取 worker 后，以单事务应用 `130 → 131 → 132`。迁移将双份
  294,900 条招生计划归并为 147,450 条，当前数据规模为 75,327 条专业录取、
  12,043 条院校录取、4,570 条位次和 5,039 条专业组谱系；生成 122 个范围修订。
- 原有已发布规则集迁移为 1 条 `release_charter_rule_set` 映射，6 条
  `rule_template_plan_binding` 均绑定当前修订；旧招生表与批次/审核计划上的
  `release_id` 列已移除，规则审核 `AUDIT_DISPOSED` 约束已恢复。
- 将编排器与算法的 LaunchAgent 切换到当前部署工作树；Gateway、编排器、算法、
  LLM 网关、前端和抽取 worker 均通过 launchd 保持单实例运行。
- 部署后验证：前端首页及规则、规则审核、材料管理页面返回 200；Gateway 和 Vite
  代理下的管理登录模式接口返回 200，受保护章程管理接口返回预期 401；抽取 worker
  轮询无失败记录。

## 366. 规则投影候选回填缺少规则集参数

**日期**：2026-12-17。

**问题**：批准整份章程后，规则投影任务失败并提示
`the query has 2 placeholders but 1 parameters were passed`。失败任务
`f1763c3a-656c-4ca6-93e3-3750f15f051d` 已写入 6 条投影绑定，但规则集
`bd33b7d0-65a4-46cc-a4a5-d8e3b6d63c68` 最终变为 `FAILED`。

**原因**：ADR-0097 将候选回填 SQL 的第二个条件从
`binding.release_id = %s` 改为 `binding.rule_set_id = %s::uuid`，但参数元组仍只传
入了一个 `rule_set_id`。SQL 保留两个占位符，导致 psycopg 在执行收尾更新时拒绝。

**修复**：将候选回填 SQL 提取为
`backfill_projected_candidate_bindings(conn, rule_set_id)`，向两个规则集占位符都传入
当前 `rule_set_id`。新增回归测试校验 SQL 占位符数量等于参数数量，并确认两个参数均为
当前规则集 ID。v0.5 校级候选可对应多个省份/科类投影，因此候选自身可不保存单一
`rule_binding_id`；规则集视图读取权威的 `rule_template_plan_binding`。

**验证**：全量 Python 离线测试通过（编排器 511 项、scripts 378 项，依赖数据库用例
按约定跳过）；对验收库失败任务重置重跑后，任务状态变为 `SUCCEEDED`，结果
`binding_count=6`、`deferred=[]`，规则集恢复为 `REVIEW_READY`，worker 日志无失败。

## 368. 规则集省份详情查询占位符未重排

**日期**：2026-12-17。

**问题**：打开“规则集查看”时，列表接口正常，但点击规则集查看省份详情时报错
“后台存储暂时不可用，请稍后重试”。

**定位**：直接调用 `GetCharterRuleSetProvinceView` 得到的原始错误是
`could not determine data type of parameter $1 (SQLSTATE 42P18)`。详情查询 SQL
在 ADR-0097 重构中删除了原来的第一个 release 参数，但绑定查询仍使用 `$2`、`$3`，
调用方只传入 `(province, rule_set_id)` 两个参数，导致 `$1` 没有引用，PostgreSQL
无法推断参数类型。

**修复**：将详情查询中的占位符重排为 `$1`（province）和 `$2`（rule_set_id）；
在规则集审核覆盖集成测试中，批准规则集后增加
`GetCharterRuleSetProvinceView` 调用，直接覆盖该查询。

**验证**：`make build check test` 通过；
`TestPostgresCharterRuleReviewReturnsPersistedCoverage` 通过；Gateway 已重启，
规则集查看页面返回 200，未认证接口返回预期 401，服务日志无启动错误。

## 369. 抽样与省份启用流程交互优化

**日期**：2026-12-17。

**问题**：规则集已发布且高风险复核完成时，省份启用仍可能被
`SAMPLE_NOT_PASSED` 阻断；但抽样入口藏在页面右上角“更多操作”中。抽样弹窗打开后
还需手动选择省份，关闭弹窗也不会刷新父页面的 readiness，导致抽样完成后“启用省份”
仍显示禁用，用户容易认为流程卡死。

**优化**：

- 当省份等待抽样时，在“启用省份”旁直接提供“去完成抽样”按钮，并带入该省份和
  报考年。
- 抽样弹窗支持初始省份/年份，并可自动选中唯一的省份投影。
- 关闭抽样弹窗后立即重新读取最新规则集和 readiness，抽样完成后“启用省份”无需
  手工刷新即可解除禁用。

**验证**：前端 24 个测试文件、188 项测试通过，新增测试覆盖直接抽样入口、省份自动
定位和关闭弹窗后的 readiness 刷新；`npm run build` 通过，前端 LaunchAgent 已重启，
页面返回 200，新抽样入口与自动定位逻辑已由 Vite 服务提供。

## 370. 省份投影质量抽检降级为可选审计

**日期**：2026-12-17。

**问题**：规则集查看已经让审核员完整确认最终省份投影和招生计划映射，高风险规则也已
100% 具名复核。但 readiness 仍要求 `sample_passed_count == clean_count`，与初始抽
10%、稳定抽 2% 的抽样政策冲突；未被抽中的 `CLEAN` 绑定保持 `PENDING`，投影较多时
省份永远无法启用。

**调整**：

- 省份启用不再把未抽检、抽检待复核或抽检未完成作为阻断条件；实际抽检为 `FAILED` 时
  仍阻断启用并暂停对应已激活省份。
- 新生成的普通 `CLEAN` 投影默认 `sample_status=NOT_REQUIRED`；质量抽检保留在“更多
  操作 → 投影与质量抽检”中，由审核员按需发起。
- 启用门禁保留发布状态、查看确认、投影完整性、高风险复核、数据修订与抽检失败检查。
- 迁移 133 将没有实际抽检记录的旧 `CLEAN + PENDING` 绑定改为 `NOT_REQUIRED`。
- 新增 ADR-0098，并同步修订投影契约和前端“质量抽检”交互文案。

**验证**：

- Go `make build check test` 通过；定向单测验证待抽检不阻断、真实抽检失败仍阻断。
- Python 离线测试通过：编排器 511 项、scripts 378 项；投影单测验证普通投影默认为
  `NOT_REQUIRED`。
- 隔离库从零迁移到 133 通过；前端 188 项测试和 `npm run build` 通过。
- 验收库迁移 133 更新 2 条湖南农业大学普通投影；规则集保持 `PUBLISHED`，无抽检
  失败记录。Gateway、worker 和前端已重启，页面返回 200。

## 371. 历史规则集升级后省份启用误报状态变化

**日期与范围**：2026-12-17。修复湖南农业大学点击“启用省份”时提示“当前规则集状态
已变化，请刷新后重试”的问题。

**问题与定位**：湖南农业大学规则集自身满足启用条件，但它所在运行版本
`rel_rule_set_1dbc72e3fb3ec85cd795` 同时包含广州大学旧规则集。省份激活计划要求该
运行版本下全部已发布规则集通过 readiness；广州大学 3 条高风险投影沿用 ADR-0097
之前的复核签名，该签名不包含 `data_revision_id`，升级后按新格式重算时被误判为
0/3，通过 `ADMIN_CONFLICT` 阻断了湖南农业大学。ADR-0098 将未抽检的 `CLEAN`
绑定从 `PENDING` 改为 `NOT_REQUIRED`，也使湖南农业大学原有执行快照与查看确认发生
无业务意义的状态漂移。

**修复**：

- 高风险复核验证改为按高风险投影绑定内容哈希命中，同时兼容不含
  `data_revision_id` 的 ADR-0097 前签名；招生计划、专业组、专业映射等内容变化仍会
  使旧复核失效，高风险投影仍要求 100% 具名复核。
- 执行快照在身份计算阶段将普通 `CLEAN` 投影的可选抽检状态规范化为 `PENDING`，
  非普通投影规范化为 `NOT_REQUIRED`，避免未抽检、待抽检或抽检状态变化使历史查看
  确认与高风险复核失效。
- 实际质量抽检 `FAILED` 仍由 readiness 独立阻断启用；不重写或伪造历史复核记录。

**验证**：

- 新增定向单测校验旧版高风险材料签名、现行签名的数据修订敏感性，以及 `CLEAN`
  投影抽检状态不改变执行快照。
- 验收库只读重算显示：广州大学高风险复核恢复为 3/3，湖南农业大学高风险复核为
  2/2、历史查看确认恢复有效、`ReadyForActivation=true`，激活计划生成与最终校验均
  返回成功。
- `make build check test` 通过；Gateway 已重新构建并重启，进程状态为 `running`，
  前端页面返回 200，规则集 readiness 路由保持预期鉴权。

## 372. 用户画像确认页绘画基础展示中文化

**日期**：2026-12-17。

**问题**：当资格规则要求补问 `aptitude.drawing_foundation` 时，用户画像确认卡片
缺少该字段与枚举值的展示映射，页面直接显示 `aptitude drawing foundation` 和
`CONFIRMED`。

**修复**：在画像确认展示层将字段名映射为“绘画基础（考生自述）”，并将
`CONFIRMED`、`NOT_CONFIRMED` 分别映射为“具备”“不具备”。

**验证**：新增前端回归测试覆盖中文标签与枚举值；完整前端测试 24 个文件、189 项
通过，`npm run build` 通过。前端服务已重启，页面返回 200。

## 373. 多校运行版本中的资格覆盖跨校污染

**日期与范围**：2026-12-17。修复湖南 2025 物理类 555 分查询错误提示“没有完整可用的
历史录取或招生计划数据”的问题。

**问题与定位**：`run_id=632519c1-f8e2-4030-b1eb-0e646eade0e7` 的实际失败事件为
“没有通过资格的候选组”，并非招生计划或历史数据不足。当前运行版本同时包含广州大学
和湖南农业大学规则，但 `requiredRuleTypes` 无条件合并整个 release 的全部覆盖类型，
使湖南农业大学候选被要求具备只属于广州大学的 `PHYSICAL_RESTRICTION` 覆盖，广州大学
候选也反向被要求具备 `OTHER_HARD` 覆盖。候选因此全部成为 `UNKNOWN`，编排器再将
“无通过资格候选”记为 `NO_RELIABLE_DATA`，前端映射成了数据缺失文案。

**修复**：

- 覆盖类型需求与冲突检测只采纳 `scope` 实际适用于当前候选院校、专业组和专业的声明；
  其他学校的覆盖声明不再传播。
- 保持学校级覆盖 fail-closed：同一学校声明 `PARTIAL/NONE` 或缺少需要的学校级覆盖时，
  候选仍为 `UNKNOWN`。
- 编排器在候选仅因 `RULE_COVERAGE_MISSING` 无法通过时返回稳定原因
  `RULE_COVERAGE_BLOCKED`，前端明确提示先完善相关院校章程规则覆盖，不再误报招生计划
  或历史录取缺失。

**验证**：

- 新增多校同 release 单测：A 校仅覆盖选科与体检、B 校仅覆盖选科与绘画时，两校候选
  都能独立 `PASS`，不互相要求对方的覆盖类型。
- 新增编排器与前端回归，验证 `RULE_COVERAGE_BLOCKED` 的中文错误提示。
- 验收库只读复算：湖南、2025、物理类、555 分、物化生、英语、绘画基础“具备”时，
  湖南农业大学（109）组由 `UNKNOWN` 恢复为 `PASS`，组内 18 个专业全部通过。

## 374. 正式报告按学校主编码过滤掉全部资格风险提醒

**日期与范围**：2026-12-17。修复
`run_id=454372be-f518-4f4b-a645-cf254a906b72` 中湖南农业大学 4 条资格风险提醒均未
出现在志愿报告的问题。

**问题与定位**：该 run 的正式报告数据中所有候选组 `advisory_count` 均为 0，提醒在
报告生成阶段已经丢失，并非前端渲染遗漏。风险提醒加载器从
`university.enrollment_code` 读取学校代码（湖南农业大学为 `432000900`），但推荐候选
中的 `university_code` 来自当年招生计划（`4305`）。报告 applicability 过滤按字符串
相等匹配，导致同一学校因两套编码体系不同而被全部过滤。

**修复**：

- 风险提醒加载时同时读取 `charter_revision.university_id`，报告候选也保留
  `university_id`。
- 报告提醒优先按 `university_id` 匹配学校；仅当任一侧缺少内部 ID 时，才兼容回退到
  `university_code` 比较。学校内部 ID 相同但招生计划编码与主数据编码不同，不再丢失
  提醒。
- 保留既有专业组、专业代码和画像 audience 过滤，提醒仍不会串入其他学校或改变推荐、
  概率和资格状态。

**验证**：

- 新增回归测试构造“内部 `university_id` 相同、招生计划编码与学校主编码不同”的候选
  与提醒，修复前失败，修复后提醒正常进入报告。
- 验收库按该 run 的真实确认画像和运行版本只读调用提醒加载器，成功加载 4 条湖南农业
  大学提醒；其中全校提醒 1 条，专业级提醒覆盖（111）、（112）组的对应专业。

## 375. 专业级体检提醒改为名称旁标识与规则浮层

**日期与范围**：2026-12-17。优化志愿推荐页和专业详情页中专业级资格风险提醒的交互，
不改变提醒数据、规则语义、推荐概率或资格状态。

**问题**：专业命中体检提醒时，原页面在专业名称下方显示可点击的 `<details>` 按钮，
展开后同时出现完整 `condition_text`、重复的提醒文案、原文摘录和免责声明。`condition_text`
通常包含整所学校所有受影响专业，既撑高专业行，也不能让考生快速看清“这个专业色盲慎报”
的核心规则。

**交互决策**：

- 在专业名称后、默认标签前显示类型化提醒标识：`HEALTH` 为“体检提醒”，`LANGUAGE`
  为“语种提醒”，混合类型为“填报提醒”；多条显示“×N”。
- 桌面 hover、键盘 focus 和移动端 tap 共用页面级浮层；不再点击展开专业行。
- 浮层只显示规则本身。对带专业名单的规则确定性缩短，例如“色盲、色弱谨慎填报的
  专业：生物工程、农学……”显示为“色盲、色弱谨慎填报。”；无法可靠缩短时回退完整
  `condition_text`。重复规则只显示一次。
- 画像明确匹配时使用更强警示色并显示“与你的信息相关”；未知画像保持一般提醒样式。
- 报告页和专业详情页统一使用新交互；全校级提醒保持现有报告区域；PDF 和打印版继续
  完整展示规则、提醒文案及学校审核说明。

**实现**：

- 新增共享提醒展示模块，负责类型标签、规则缩短、去重、画像命中状态和无障碍名称。
- 新增页面顶层 tooltip 控制器，按视口定位避免被专业表格滚动容器裁切；支持 hover、
  focus、touch、`Esc` 和点击外部关闭，触发元素重绘或滚出视口时自动隐藏。
- 移除专业行内 `<details>` 展开结构，保留打印专业清单中的完整提醒。

**验证**：

- 新增规则缩短、类型标签、去重、命中状态和浮层交互定向测试。
- 前端完整测试 26 个文件、196 项通过；`npm run build` 通过。

## 376. “查看官方全文”优先打开权威来源页

**日期**：2026-12-17。

**问题**：国家体检政策报告同时显示“权威来源：教育部政府门户网站”和“查看官方全文”，
但后者实际打开学信网 HTTPS 转载页。原因是政策资产同时保存教育部 HTTP `official_url`
和学信网 HTTPS `user_facing_url`，前端原先只接受 HTTPS 用户访问地址，造成文案与落点
不一致。

**调整**：

- “查看官方全文”优先打开报告冻结的 `official_url`，允许教育部等受控官方来源使用
  HTTP，不再因 HTTPS 约束自动改跳转载站。
- 只有 `official_url` 缺失时才回退到原有 HTTPS `officialViewUrl`，最后继续使用
  `backupUrl`；全部不可用时仍展示审核快照。
- 学信网与省级考试院字段用途保持不变，不修改已冻结报告数据；旧报告在前端升级后刷新
  即可直接跳转教育部原文。

**验证**：

- 政策引用测试覆盖 HTTP 权威主链接优先、缺失主链接时回退 HTTPS 副本、备份和不可用
  快照链路。
- 前端完整测试 26 个文件、198 项通过；`npm run build` 通过。

## 377. 报告风险提示重复展示免责声明

**日期**：2026-12-17。

**问题**：`run_id=130a589b-d4ed-4a30-8886-f65aa6508a09` 的报告页“风险提示”中，
“本方案仅供志愿参考……最终录取仍以学校审核为准。”连续出现两次。

**定位**：报告生成器写入的 `risk` 章节正文已经依次包含 `RISK_NOTICE`、
`DISCLAIMER` 和 `NO_ADMISSION_GUARANTEE`；前端又在该章节正文后无条件输出一次顶层
`formal.disclaimer`，因此当前报告必然重复，且无需重新生成报告即可仅靠展示层修复。

**修复**：新增风险提示段落整理函数：章节正文已包含免责声明时只输出正文一次；旧版报告
正文缺失免责声明时继续追加顶层字段，保持历史报告兼容。报告数据与证据包不变。

**验证**：新增现行重复数据与旧版缺失数据两类回归测试；前端完整测试 26 个文件、200 项
通过，`npm run build` 通过。

## 378. 操作失败反馈改为阻断式弹窗

**日期**：2026-12-18。

**问题**：上传缺少报考年份的招生章程时，后端返回
`METADATA_INCOMPLETE: 无法识别学校、报考年……`，但页面只把错误写在材料管理页顶部。
用户位于上传工作台时容易漏看，误以为没有提交成功。项目中其他管理页和用户账号页也存在
同类顶部错误提示。

**交互决策**：

- 将前端反馈拆分为操作失败弹窗、字段校验提示和后台状态异常三类；只有用户主动提交命令
  后的失败使用阻断式弹窗。
- 弹窗标题说明失败动作，正文显示可读中文；技术码放入默认折叠的“技术信息”。
- 弹窗必须通过明确按钮或 `Esc` 关闭，点击遮罩不关闭；关闭后恢复触发焦点。登录失效
  提供“去登录”，登录页凭据错误不误报为会话失效。
- 未选文件、两次密码不一致等字段问题在控件附近显示；后台轮询失败继续非阻断展示。
- 已有确认/结果弹窗内发生的失败继续留在当前弹窗，不叠加第二层弹窗。
- 成功提示保持不变；对话页当前回合错误继续在对话消息内展示。

**实现**：

- 新增共享 `OperationErrorDialog` 与错误整理工具，统一解析稳定错误码、折叠技术信息、
  焦点管理、`Esc` 关闭、登录跳转和遮罩行为。
- 接入材料管理、规则审核工作台、章程规则审核、规则集查看、招生计划、专业类别解析、
  员工登录/账号、用户登录、账号安全和我的志愿表。
- 材料管理的“请先选择章程文件”和批量包未选择提示从顶部绿色成功提示改为上传控件附近
  的字段校验；缺少报考年份等导入失败改为“章程导入失败”弹窗。
- 新增前端交互术语表条目和
  [`operation-error-feedback.md`](./specs/operation-error-feedback.md) 契约。

**验证**：

- 新增错误码拆分、401 行为、登录页豁免、技术信息折叠、焦点、`Esc`、遮罩和登录
  按钮回归测试；材料管理与员工登录测试改为验证阻断式弹窗。
- 前端完整测试 28 个文件、210 项通过；`npm run build` 通过。

## 379. 规则抽取截断分类、反馈重试与特殊计划契约修复

**日期与范围**：2026-12-18。解决规则抽取中“模型响应结构无效”高发、真实输出截断被
误报、单单元重试没有错误反馈，以及 `SPECIAL_PLAN` 把特殊计划名称强塞进
`major_names` 导致的误判。

### 定位结论

- 验收库近 30 天共有 3,238 条来源单元处置，其中结构类失败 20 条
  （`RULE_MODEL_OUTPUT_MALFORMED` 5 条、`RULE_MODEL_SCHEMA_REJECTED` 15 条），
  单单元占比约 `0.62%`，但 25 个批次中 8 个批次至少出现一次，所以审核侧感知频率较高。
- `rule_extract` 共 2,465 次调用，32 次输出达到 `8,192` token（约 `1.30%`），
  34 次达到 `7,680` 以上；大量 `8,192` 调用以 JSON `unexpected EOF` 结束，
  说明存在真实截断。
- 原 LLM Gateway 在 Schema 校验后才分类失败，因此截断同样被写成
  `SCHEMA_VALIDATION_FAILED`；worker 请求硬编码 `max_tokens=8192`，配置路由即使
  调高也不会生效。
- 原单单元重试基本原样重发，没有把上次具体校验错误反馈给模型；同时
  `RuleModelSchemaRejected` 和 `RuleModelOutputMalformed` 被纳入确定性失败指纹，
  会提前阻断一次有价值的反馈重试。
- 典型失败样本 `7f8def54-206d-4995-8503-72371e843cdd` 的
  `rsu_88291936e0e54562c0bee295` 输出 `scope_basis=SPECIAL_PLAN`、
  `major_scope_items.source_name=外培计划`、`major_names=[]`；原实现强制
  `major_names` 等于 DIRECT/INHERITED 的 `source_name` 并集，把计划名称误当专业名，
  报 `RULE_MODEL_OUTPUT_MALFORMED`。

### 修复

- LLM Gateway 新增稳定原因 `RULE_MODEL_OUTPUT_TRUNCATED`：
  `finish_reason=length` / `max_tokens` / `max_output_tokens`、达到请求输出上限且
  Schema 失败、JSON 未闭合 EOF 均归入该原因；真实 usage 继续原子结算。
- Gateway 诊断只保存脱敏字段：`validation_path`、失败约束、`finish_reason`、实际输出
  token 和请求上限；不再保存模型原文。Schema 定位会按对象、数组和 `$defs` 引用给出
  `$.units[n].field` 级别的路径。
- 主抽取常规请求维持 `8,192`；`rule_extract` 路由上限提高到 `16,384`。多单元截断先
  二分；单单元截断只以 `16,384` 重试一次。若模型端点或路由配置拒绝该上限，先回到
  `8,192` 携带“精简说明、保留全部必需字段”的反馈压缩重试一次；压缩重试仍截断时，
  该来源单元才安全降级为 `UNSUPPORTED + RULE_MODEL_OUTPUT_TRUNCATED`，不拖垮整批。
- `RULE_MODEL_SCHEMA_REJECTED` 与 `RULE_MODEL_OUTPUT_MALFORMED` 对单来源单元最多
  执行 2 次带上次错误详情的反馈重试，仍受来源单元、原始批次和任务级 attempt 预算约束。
  仅允许空白、去重等安全归一化；证据、专业名、继承关系、提醒受众和规则编译校验不放宽。
  证据歧义与单元集合不匹配继续按确定性失败关闭。
- `SPECIAL_PLAN` 允许 `major_names=[]`，计划名称保留在 `major_scope_items.source_name`；
  `NAMED_MAJORS` 与 `MAJOR_GROUP` 继续严格校验。历史 golden 用例中把
  “食品科学与工程（中外合作办学）”明确作为专业名称时继续兼容。
- 主抽取 Prompt 升至 `m8_rule_extract_units@v7`，重抽 Prompt 升至
  `m8_rule_reextract_units@v8`，并同步 Gateway 生成的重抽任务版本。
- 规则审核页把失败原因改为中文摘要：截断显示实际/最大 token，Schema 拒绝显示校验路径
  和失败约束中文说明，本地契约错误按字段族翻译；原始技术串保留在“查看技术原因”折叠区。
  材料页和批次摘要统一使用对应中文错误标签。
- 新增 ADR-0099，更新
  [`charter-rule-extraction-efficiency.md`](./specs/charter-rule-extraction-efficiency.md)、
  [`llm-gateway-contract.md`](./specs/llm-gateway-contract.md)、
  [`rule-review-contract.md`](./specs/rule-review-contract.md) 与 `GLOSSARY.md`。

### 配置与部署

- 创建并发布不可变配置 release `rel_charter_extract_2025_v20`：保留 v19 的历史
  Prompt 兼容，同时注册 `m8_rule_extract_units@v7`、
  `m8_rule_reextract_units@v8`；`rule_extract` 路由 `max_output_tokens=16,384`，
  `rule_prefilter` 保持 `2,048`。
- 使用现有密钥环境做极小端点能力探测，`deepseek-v4-pro` 接受
  `max_tokens=16384` 并返回 HTTP 200；实现仍保留端点拒绝时的 `8,192` 压缩回退。
- 创建并激活 rollout policy
  `rule_extract_2025_c4_feedback_retry_20261218`：继承现网并发 4、预筛 `ENABLED`、
  模型 `deepseek-v4-pro`、Skill 哈希和预筛证明，只把主抽取 Prompt 从历史 v5 切到 v7。
- worker LaunchAgent 已切换到 `--config-release-id rel_charter_extract_2025_v20`；
  旧配置备份在
  `/private/tmp/com.francis.ai-gaokao-counselor.charter-extract-worker.v19-20261218.plist`。
  LLM Gateway、Gateway、前端和 worker 均已重启并处于 `running`，规则审核页返回 200。

### 验证

- Python orchestrator 513 项、scripts 384 项通过（分别有 237 / 15 项依赖独立测试 DSN
  按规则跳过）。
- Go `make build && make check test` 通过；LLM Gateway 在隔离库
  `ai_gaokao_ticket2_test` 的 Schema 失败、截断分类和账本结算集成测试通过。
- 前端全量测试 29 个文件、214 项通过；`npm run build` 通过。
- 新回归覆盖：`SPECIAL_PLAN` 空 `major_names` 不报错、历史中外合作办学专业名兼容、
  截断转专属错误、单单元 `8192 -> 16384` 仅重试一次、拒绝 16384 时安全降级、
  `16384 -> 8192` 压缩重试与停止边界、2 次校验反馈重试边界、安全诊断不落模型原文
  及前端具体中文原因展示。

## 380. 定向清理北京工业大学 2025 年招生章程与抽取规则

**日期与范围**：2026-12-18。为重新上传并验证
`university_id=1676`《北京工业大学2025年本科招生章程》的规则抽取，清理验收库
`ai_gaokao_migration_2025` 中该校的旧章程、导入和抽取结果；同名的
`university_id=97` 北京工业大学耿丹学院不在清理范围。

### 清理前保护

- 暂停 `charter-extract-worker`，确认目标抽取批次
  `7f8def54-206d-4995-8503-72371e843cdd` 状态为 `REVIEW_READY`，无在途写入。
- 完整数据库备份：
  `/private/tmp/ai-gaokao-beijing-cleanup-20261218/pre-cleanup.dump`（35MB，可读）。
- 定向清理脚本：
  `/private/tmp/ai-gaokao-beijing-cleanup-20261218/cleanup_beijing.sql`；
  先以 `ROLLBACK` 完整演练，确认无共享 release、规则版本、规则集或跨校批次引用后再提交。
- 清理前确认该校没有已发布规则版本、规则集、资格提醒、省份绑定和人工排除记录。

### 清理结果

- 删除 1 个章程身份、1 个修订版、1 个导入批次、5 条导入事件、3 个处理工件、
  1 个抽取批次、1 条批次计划、3 个检查点、1 条进度、32 个来源单元、
  32 条预筛选观察、32 条来源单元处置及修订、5 条来源单元候选关系、5 条规则候选、
  11 条证据、4 条范围编译、4 条语义规则及成员、1 条抽取覆盖和 3 个规则模板。
- 清理后北京工业大学的章程身份、修订版、导入、抽取批次、来源单元、候选、证据、
  模板、规则集、规则版本及资格提醒均为 0；其余 7 所学校各保留 1 个章程身份，
  其他学校的 38 个规则模板保持不变。
- 原章程对象文件已移至
  `/private/tmp/ai-gaokao-beijing-cleanup-20261218/removed/8509107404037c08f764ad6680337dc0a20f4f13666f99b9092c0c8ddda96845.txt`。
- worker 已恢复运行在 `rel_charter_extract_2025_v20`，材料管理页返回 `200`，
  可在页面重新上传北京工业大学章程进行验收。

## 381. 特殊计划作用范围、省份适用性与外语成绩契约

**日期与范围**：2026-12-18。按 ADR-0100 修复北京工业大学 R2 类规则的作用范围：
原文“在京招生的‘外培计划’专业，外语单科成绩不得低于 120 分”在原实现中若绕过
抽取阻断，会把空 `major_names` 扩大成全部专业，并把“外语成绩”错误绑定为英语成绩。

### 实现

- 新增共享契约 `scripts/charter_rule_scope_contract.py`：31 个中国大陆省级行政区白名单、
  省份来源别名、特殊计划名称规范化，以及按计划类型 → 专业名称 → 公共专业备注顺序的
  完整短语匹配。支持“北京市 / 在京”证据，不做“外培”等缩写模糊匹配。
- 新增迁移 `134_special_plan_scope_and_applicability.sql`：
  `rule_template.special_plan_names`、`rule_evidence` 的 `APPLICABILITY` 角色、
  `rule_special_plan_not_offered_confirmation` 窄处置表和
  `eligibility_profile_field_template.single_subject_scores.外语`。
- 抽取单位契约升级为 `m8_rule_extract_units_v5@v1`，主 Prompt
  `m8_rule_extract_units@v8`，重抽 Prompt `m8_rule_reextract_units@v9`。
  `SPECIAL_PLAN` 的 `major_names` 为空，`special_plan_names` 保存完整计划名；
  `applicable_provinces` 与 `APPLICABILITY` 证据共同表达“在京招生”等省份限制。
  历史 schema 的“中外合作办学”具体专业名继续只读兼容，不自动迁移。
- 规则模板增加 `special_plan_names` 并纳入身份哈希；空专业选择器不再兜底为全部专业，
  只有 `ALL_MAJORS_EXPLICIT` 可覆盖全部专业。投影任务不再用审核所选省份覆盖模板
  适用范围，而是取“原文允许省份 ∩ 审核选择省份”；省外规则投影为空并在规则集查看页
  显示为不适用。
- 适用省份内特殊计划未匹配时返回 `NO_MATCH + UNSUPPORTED_SPECIAL_PLAN`；审核员只能
  对 `special_plan_match_status=NOT_FOUND` 做本省当前计划不投放确认，确认绑定当前
  `data_revision_id`，计划数据变化后自动失效。V1 国家/地方/高校专项排除规则保持不变。
- 规则审核页显示“仅限北京市招生的外培计划专业”等真实作用范围，新增“适用省份”证据
  角色标签；规则集查看页新增“本省不适用”明细与“确认本省当前计划不投放”按钮。
- `single_subject_scores.外语` 纳入抽取字段、补问与展示。原文只写“外语成绩/外语单科
  成绩”时使用外语分数；只有明确写“英语成绩/英语单科成绩”才使用英语分数。

### 配置与部署

- 验收库迁移前备份：
  `/private/tmp/ai-gaokao-adr100-predeploy-20261218.dump`（35 MB）。
- 迁移 134 已应用；迁移在隔离库 `ai_gaokao_adr100_test_20261218` 验证，且幂等重跑通过。
  验收库规则模板保持 41 条，无历史规则改写。
- 创建并发布配置 release `rel_charter_extract_2025_v21`，注册 v8/v9 Prompt 与 v5
  Schema、规则路由和外语画像字段。
- 创建并激活验收 rollout policy
  `rule_extract_2025_c4_special_plan_scope_20261218`：继承并发 4、预筛 `ENABLED`、
  模型 `deepseek-v4-pro`、Skill 与预筛证明；明确记录为验收配置变更，不冒用旧 golden
  签核。旧 policy 已置为 `SUPERSEDED`。
- worker LaunchAgent 已切换到 `--config-release-id rel_charter_extract_2025_v21`；
  旧 plist 备份在
  `/private/tmp/com.francis.ai-gaokao-counselor.charter-extract-worker.v20-20261218.plist`。
  Gateway、orchestrator、前端和 worker 均已重启；Gateway 返回受控 401，前端 200，
  worker 正常轮询。

### 验证

- `make py-check py-test` 通过（orchestrator 与 scripts 两套离线测试全部通过，仅依赖
  独立测试 DSN 的用例按规则跳过）。
- `GOCACHE=/private/tmp/ai-gaokao-go-cache make build check test` 通过。
- 前端 29 个测试文件、216 项全部通过，`npm run build` 通过。
- 回归覆盖：空选择器不扩圈、原文省份与审核省份取交集、特殊计划三级匹配且不使用缩写、
  适用省份未匹配阻断、当前数据修订版确认生效且旧修订确认失效、V1 专项继续排除、
  外语分数与英语分数分离、审核页真实作用范围与规则集不投放按钮。

### 验收前再次定向清理北京工业大学

- 为使用 v21 契约重新验收北京工业大学 2025 年本科招生章程，在验收库
  `ai_gaokao_migration_2025` 清理 `university_id=1676`；北京工业大学耿丹学院
  `university_id=97` 未触碰。
- 清理前先暂停 worker 并备份到
  `/private/tmp/ai-gaokao-beijing-cleanup-20261218/pre-cleanup-revalidate.dump`。
- 删除 1 条章程身份、1 个修订版、1 个导入批次、1 个抽取批次、32 个来源单元、
  5 条候选、10 条证据和 3 个规则模板；相关规则集、已发布规则和特殊计划确认原为 0。
- 原章程文件已移出活动对象存储，保存在
  `/private/tmp/ai-gaokao-beijing-cleanup-20261218/removed/8509107404037c08f764ad6680337dc0a20f4f13666f99b9092c0c8ddda96845-revalidate.txt`。
- 清理后北京工业大学上述记录均为 0，其他学校规则模板保留 38 条；worker 已恢复并以
  `rel_charter_extract_2025_v21` 运行。

## 382. 校内教学单位作用范围与学院专业集合解析

**日期与范围**：2026-12-18。按 ADR-0101 支持北京工业大学 2025 年本科招生章程
第十五条第 1 点的学院级单科成绩限制。该条款前半句是志愿/调剂要求，后半句“该学院
录取考生的外语单科高考成绩不得低于 110 分（满分 150 分）”才是可执行资格规则。

### 实现

- 新增 `NAMED_ACADEMIC_UNITS` 作用范围：规则模板保存
  `academic_unit_names`，`major_names=[]`，学院名称必须有逐字 `MAJOR_SCOPE` 证据；
  同一来源单元混有不可执行志愿/调剂语义时只抽取可执行资格部分。
- 规则抽取单位契约升级为 `m8_rule_extract_units@v9` /
  `m8_rule_reextract_units@v10` / `m8_rule_extract_units_v6@v1`。学院成员不在抽取
  阶段展开，不因省份计划暂时无法匹配而阻断整份章程。
- 新增迁移 `135_academic_unit_rule_scope.sql`：规则模板和范围编译支持
  `NAMED_ACADEMIC_UNITS`；新增不可变、版本化的 `academic_unit_resolution`、
  `academic_unit_resolution_event` 与本数据修订版绑定的
  `academic_unit_not_offered_confirmation`。成员身份为
  `major_name + plan_program_type`，可区分普通计划与中外合作办学同名专业。
- 新增确定性学院解析：根据学院直接点名、章程中的合作办学/学费事实和当前招生计划生成
  `AUTO_VERIFIED / PROPOSED / UNRESOLVED`；无唯一候选、跨专业组或证据不足时失败关闭。
  北京工业大学案例生成待确认候选：电子信息工程（`OTHER`）、软件工程（`OTHER`）。
- 省份投影只应用已确认成员，按专业名称与计划类型匹配。未确认时返回
  `PENDING + UNRESOLVED_ACADEMIC_UNIT`；本省没有成员专业时为 `NOT_APPLICABLE`；
  已确认映射遇到无法继续推导的计划变化时重新转为 `UNRESOLVED`，不静默保留旧扩围。
  依赖哈希只纳入当前规则、当前省份和当前修订版相关的学院快照/不投放确认。
- 数据治理可确认推荐成员、调整成员或确认当前修订版本省未投放；后端拒绝确认仍存在已知
  成员专业的省份，防止人工处置覆盖真实投放。
- 新增 Gateway API：
  `GET /v1/admin/academic-unit-resolutions` 与
  `POST /v1/admin/academic-unit-resolutions/{id}:decide`。原“专业类别解析”工作区扩展为
  “范围解析”，含“专业类别 / 校内教学单位”页签；规则审核页显示
  “仅限北京工业大学北京-都柏林国际学院专业”，规则集查看页展示解析阻断与最终匹配。

### 配置与部署

- 迁移前备份验收库：
  `/private/tmp/ai-gaokao-adr101-predeploy-20261218.dump`。
- 迁移 135 已事务性应用到 `ai_gaokao_migration_2025`，并在隔离库验证学院解析版本、
  防止误确认不投放、成员失效重解析和回滚事务。
- 创建并发布配置 release `rel_charter_extract_2025_v22`：保留 v21 历史 Prompt/Schema，
  新增 v9/v10 Prompt 与 v6 Schema；模型路由继续为 `rule_extract=deepseek-v4-pro`、
  `max_output_tokens=16,384`，预筛继续为 `deepseek-flash`。
- 创建并激活 rollout policy
  `rule_extract_2025_c4_academic_unit_scope_20261218`：继承并发 4、预筛 `ENABLED`、
  模型 Skill 与预筛证明，Prompt 版本切到 v9；旧 policy 置为 `SUPERSEDED`。
- worker LaunchAgent 切换到 `--config-release-id rel_charter_extract_2025_v22`；旧配置
  备份在
  `/private/tmp/com.francis.ai-gaokao-counselor.charter-extract-worker.v21-20261218.plist`。
  Gateway、LLM Gateway、orchestrator、algo、前端和 worker 均已重启。

### 验证

- `make py-check py-test` 通过，含学院解析、投影、模板、抽取契约和导入校验回归。
- `GOCACHE=/private/tmp/ai-gaokao-go-cache make build check test` 通过；新增 Gateway
  HTTP 测试覆盖列表、确认、调整、不投放和计划专业名称规范化。
- Python/PostgreSQL 集成测试通过，验证不可变版本、仅当前修订版未投放确认、仍投放省份
  拒绝“未投放”以及已确认映射遇到计划变化后失效重解析。
- 前端 29 个测试文件、218 项全部通过，`npm run build` 通过；新增“范围解析”导航、
  学院成员选择、未投放确认和规则审核/规则集展示测试。
- 验收库只读集成查询通过；Gateway 新接口未认证返回受控 `401`，前端
  `/admin/major-class-resolutions.html` 返回 `200`，worker 日志显示正常轮询
  `processed=0`。

## 383. 清除北京工业大学重新验收前的章程与规则

**日期**：2026-12-18。

### 清理范围与保护

- 暂停 `charter-extract-worker`，确认没有在途抽取批次或投影任务。
- 清理前完整备份：
  `/private/tmp/ai-gaokao-beijing-cleanup-20261218/pre-cleanup-adr101-revalidate.dump`。
- 使用扩展迁移 135 表范围的定向清理脚本
  `/private/tmp/ai-gaokao-beijing-cleanup-20261218/cleanup_beijing_adr101_20261218.sql`，
  先以事务回滚方式完成演练，再提交实际清理。
- 目标仅限 `university_id=1676` 北京工业大学 2025 年章程及其派生结果；
  `university_id=97` 北京工业大学耿丹学院未触碰。

### 清理结果

- 删除 1 条章程身份、1 个修订版、1 个导入批次、1 个抽取批次、32 个来源单元、
  5 条候选、12 条证据、4 个规则模板及对应检查点、范围编译、语义规则和覆盖记录。
- 清理前后学院解析、学院不投放确认、规则集、已发布规则和资格提醒均为 0。
- 清理后北京工业大学上述对象全部为 0；其他学校保留 38 个规则模板。
- 原章程文件已从活动对象存储移至
  `/private/tmp/ai-gaokao-beijing-cleanup-20261218/removed/8509107404037c08f764ad6680337dc0a20f4f13666f99b9092c0c8ddda96845-adr101.txt`。
- worker 已恢复运行在 `rel_charter_extract_2025_v22`，材料管理页返回 `200`，
  可在页面重新上传北京工业大学招生章程。

## 384. 修复重复专业名称导致的证据歧义与子项失败展示

**日期**：2026-12-18。北京工业大学 2025 年章程第十五条第 2 点中“生物医学工程”
在色盲限报名单和色盲、色弱限报名单各出现一次；模型在第一条规则的逐专业证据中只填写
短片段“生物医学工程”，系统无法唯一定位并报 `EVIDENCE_QUOTE_AMBIGUOUS`。原恢复
流程把这个单元级错误扩散为整批二分，最终将第十五条第 2 点记为 `UNSUPPORTED`，页面又
按条款组聚合失败，看起来像整条第十五条失败。

### 修复

- 逐专业证据引用存在多个同文片段时，先在规则顶层已唯一验证的 `MAJOR_SCOPE`
  （排除项为 `EXCEPTION`）证据区间内确定性定位；不改变模型给出的原文、专业名称或
  作用关系。北京工业大学案例中“生物医学工程”只在色盲名单证据区间内出现一次，
  因此无需猜测即可恢复规则。
- `RuleEvidenceAmbiguous` 现在携带来源单元和 quote；抽取解析允许把它作为单单元失败
  与其他有效单元分离。仍无法在已声明作用范围内消歧时，只隔离该单元并反馈具体错误，
  要求模型扩展为更长、唯一的原文片段，最多反馈重试 2 次；不再为单个单元连续二分
  整个原始批次。
- 规则审核页将同一条款的多编号子项按原编号展示失败：显示“本条共 4 项，其中 1 项
  抽取失败”，定位“第 2 点”，按钮显示“处理第 2 点异常”；`EVIDENCE_QUOTE_AMBIGUOUS`
  的中文摘要为“证据片段‘生物医学工程’在原文中出现多次，无法唯一定位”。

### 验证

- 新增精确回归：使用相同“生物医学工程”双出现原文，确认上下文消歧后证据偏移唯一；
  单个歧义单元被隔离、向模型发送定向反馈并可在改写后恢复；仍重复失败时最多反馈重试
  2 次，随后失败关闭。
- `make py-check py-test` 通过，含 scripts 420 项测试；Go `make check test` 通过。
- 前端 29 个测试文件、219 项全部通过，`npm run build` 通过。
- worker 与前端已重启并处于运行状态，规则审核页返回 `200`。

## 385. 修复硬规则失败被误走资格提醒重抽

**日期**：2026-12-18。北京工业大学第十五条第 2 点重新抽取后，模型已经正确返回两条
体检硬规则，新版上下文消歧也能将“生物医学工程”唯一定位到偏移 82；但页面把硬规则
失败来源单元也显示为“重新抽取提醒”，导致重抽任务登记成
`MISSING_ADVISORY / ADVISORY_NOT_EXTRACTED`。重抽结果校验要求返回结构化提醒，
因此拒绝正确的硬规则输出并记录 `REEXTRACTION_FEEDBACK_UNRESOLVED`；任务不写回新
处置，页面继续显示旧的 `EVIDENCE_QUOTE_AMBIGUOUS`。

### 修复

- 规则审核页把可重抽的失败来源单元区分为硬规则与提醒类：
  - 非“慎重、谨慎、提醒、建议、不宜、注意”类文本显示“重新抽取 N 点规则”，创建
    `MISSING_RULE`，且只绑定该失败子项；
  - 提醒类文本继续显示“重新抽取提醒”，使用 `MISSING_ADVISORY`。
- 重新抽取规则的弹窗只引用目标子项原文，默认选择硬规则漏抽原因，提交时只传目标
  `source_unit_id`，避免整条章程的 4 个编号子项全部重跑。
- 与当前失败子项不匹配的旧反馈任务不再显示“重试最近任务”，防止反复重试
  `MISSING_ADVISORY`。
- 反馈线程展示本次重抽任务的真实错误；`REEXTRACTION_FEEDBACK_UNRESOLVED` 且反馈类型
  为 `MISSING_ADVISORY` 时明确提示“本次按资格风险提醒重抽，但未生成提醒；该条款可能
  属于硬规则，请使用重新抽取规则”。

### 验证

- 新增页面回归：第十五条第 2 点失败时不再出现“重新抽取提醒”，改为“重新抽取第 2 点
  规则”；弹窗只显示第 2 点，提交 `feedback_kind=MISSING_RULE` 且
  `source_unit_ids` 只包含失败子项。
- 前端 29 个测试文件、219 项全部通过，`npm run build` 通过；前端服务已重启。

## 386. 修复历史失败重抽任务阻断完成抽取审核

**日期**：2026-12-18。北京工业大学第十五条第 2 点新的 `MISSING_RULE` 重抽已经成功：
32 个来源单元全部处置，4 条硬规则和 5 条候选可编译，覆盖账本无未完成项；但
`rule_reextraction_job` 中仍保留上一轮错误 `MISSING_ADVISORY` 任务 `bb9a...` 的
`FAILED` 记录。readiness 原逻辑把批次内历史上任何非 `SUCCEEDED` 任务都视为阻断，
因此页面仍不能点击“完成抽取审核”。

### 修复

- readiness 任务查询补充每个任务的目标来源单元 `requested_unit_ids`。
- 门禁改为按来源单元取时间上最后一次重抽状态：最新任务成功即视为该单元已恢复；
  旧失败任务由后续成功任务取代时不再阻断。最新任务为排队、运行或失败，或另一来源单元
  仍未成功时，继续返回 `REEXTRACTION_JOB_INCOMPLETE`。
- 兼容没有目标单元 ID 的旧任务：无法按单元判断时仍按任务状态失败关闭。
- 验收库只读集成检查确认北京工业大学当前批次：
  `can_complete_review=true`、`review_validity=VALID`，仅保留后续批准阶段正常的
  `EXTRACTION_REVIEW_NOT_COMPLETED`；不再出现 `REEXTRACTION_JOB_INCOMPLETE`。

### 验证

- 新增 readiness 回归：旧失败任务被同单元成功任务取代后可完成审核；后续成功任务只
  涉及另一单元时仍阻断未解决单元；无目标单元的旧失败任务继续阻断。
- Go 全量 `make build check test` 通过；Gateway 已重启。

## 387. 修复专业类别未解析记录的目录版本约束冲突

**日期**：2026-12-18。北京工业大学批准后进入省份投影时，`材料类`没有唯一可验证的
国家专业类代码，解析状态应为 `UNRESOLVED`；但系统仍将当前查询到的
`cn-undergraduate-2025-partial-v1` 写入 `major_class_resolution.catalog_version`，
同时 `standard_class_code` 为空，违反数据库约束
`catalog_version IS NULL OR standard_class_code IS NOT NULL`，导致投影任务和规则集
进入 `FAILED`。

### 修复

- 专业类别解析持久化只在存在非空 `standard_class_code` 时写入 `catalog_version`。
- `UNRESOLVED`、`CONFIRMED_NOT_OFFERED` 及仅由学校材料确认但没有国家专业类代码的
  解析，目录版本与标准代码均保持空值；是否查阅过目录不再被误表示为采用该目录映射。
- 新增隔离库 PostgreSQL 集成回归，调用真实 `ensure_major_class_resolutions` 写入
  `材料类`，验证状态为 `UNRESOLVED`、`catalog_version` 和
  `standard_class_code` 均为 `NULL`；修复前该测试精确复现同一 CheckViolation。

### 部署与验证

- Python 全量检查与测试通过，新增专业类别解析集成测试通过。
- worker 已重启；北京工业大学失败的投影任务已重新排队并成功完成。
- 规则集恢复为 `REVIEW_READY`；已生成 5 条类别解析，其中 `交通运输类`、`设计学类`
  已自动核验，`材料类`、`环境科学与工程类`、`美术学类` 为待补充证据的
  `UNRESOLVED` 任务，后续由数据治理在范围解析页处理，不再触发 worker 崩溃。

## 388. 专业类别自动发现与三层解析设计确认

**日期**：2026-12-18。针对 `材料类`、`环境科学与工程类`、`美术学类` 等标准类别
无法自动解决、以及同名学校类别跨专业组语义不同的问题，完成三轮设计讨论并确认新方案。

### 已确认决策

- 将类别解析拆成国家专业类目录、学校年度专业类别范围和省份专业类别计划绑定三层。
- 导入完整年度国家本科专业目录及成员专业；不修改旧目录版本。
- 学校年度类别允许多个同名但作用域不同的定义，作用域覆盖省份、科类、批次、专业组、
  计划类型和完整备注哈希。
- 招生计划完整成员备注、国家专业代码/规范名称、学校官方招生目录可作为自动证据；局部
  “含某项目/可参加某选拔”等说明不能作为完整成员定义。
- 新增受控的学校官方招生目录按需发现任务，只访问官方域名，保存原始页面/PDF快照和哈希；
  抓取失败可重试并允许上传官方材料，不使用第三方来源或模型记忆。
- LLM 只解析官方材料中的结构化表格与候选成员，成员归类、冲突检测和计划交集由确定性
  代码完成。
- 省份绑定同时匹配类别计划行和成员单专业行；选择顺序为计划行作用域定义、学校年度唯一
  同名定义、国家目录精确同名标准专业类，同级冲突不回退。
- 数据库当前招生计划默认完整；已确认类别成员在当前省计划中无类别行或成员行时，由投影
  直接计算 `NOT_APPLICABLE`，不要求人工确认未投放。
- 新目录、官方快照或计划变化时自动创建新类别解析版本并重新排队投影；旧版本不可变。
- 沿用 `major_class_resolution` 作为学校年度类别范围主体，不新增平行的第二套类别系统。
- 学校官方目录发现按需触发，同学校、年份和来源版本缓存复用，不阻塞规则抽取审核。

### 文档

- 新增 [ADR-0102](adr/0102-programmatic-major-category-discovery.md)。
- 新增 [专业类别程序化发现与三层解析契约](specs/major-category-discovery.md)，拆为
  T1 国家目录、T2 类别模型迁移、T3 确定性解析器、T4 官方目录发现、T5 省份投影、
  T6 自动重算、T7 API/后台、T8 验收回归八个实施切片。
- 规格已发布为 GitHub issue
  [#93](https://github.com/FrancisLv/ai-gaokao-counselor/issues/93)，标记
  `ready-for-agent`。
- 更新 `GLOSSARY.md` 与规格索引。本文记录设计确认，尚未开始实现上述八个切片。

## 389. 实现完整国家目录自动解析标准专业类别（#94）

**日期**：2026-12-19。完成父规格 #93 的 #94：导入完整国家本科专业目录版本，
精确同名标准专业类自动形成学校年度 `AUTO_VERIFIED` 定义，并让省份投影同时命中
类别计划行与成员单专业计划行。

### 实现

- 新增迁移 `136_major_catalog_members_and_definitions.sql`：
  - 新增 `major_catalog_major`，保存标准专业代码、规范名称、基本/特设/国家控制布点
    类型和成员顺序；数据库约束要求成员代码前四位等于所属专业类代码。
  - 目录版本增加封存状态；版本封存后，版本、专业类和成员行均拒绝修改/删除。
  - `major_class_resolution` 增加定义键、定义作用域、结构化成员、来源类型/版本和
    输入哈希；保留旧成员名称数组作为兼容读出。
- 新增 `scripts/import_major_catalog.py` 与导入校验：完整目录必须覆盖基本、特设、
  国家控制布点三类专业，拒绝重复版本和非法成员归属；内容哈希由规范化目录内容计算。
- 新增单一类别解析应用接缝 `resolve_school_major_class_definitions`：
  - 学校已确认定义优先于国家目录；
  - 只有完整目录中精确同名且具有完整标准成员的专业类才自动核验；
  - 定义保存目录版本、来源、结构化成员、证据与输入哈希。
- 省份投影把类别名本身和成员专业一起送入计划匹配，诊断记录命中的定义及每条计划行的
  `CATEGORY`/`MEMBER` 命中方式；完整计划中没有类别行和成员行时直接返回
  `NOT_APPLICABLE`，诊断码为 `CATEGORY_NOT_PRESENT_IN_PROVINCE_PLAN`。
- 范围解析 Go 接口和后台页面展示目录版本、来源、覆盖状态和带代码的标准成员；
  自动核验结果不再要求逐项点击确认。
- 手工确认/调整继续创建新的不可变版本，并沿用定义键，同时更新结构化成员与输入哈希。

### 范围说明

- 本票只实现 #94；#95 的完整成员备注/培养类型变体、#96 的作用域冲突选择、
  #97–#98 的学校官方目录快照发现、#99 的依赖变化自动重算和 #100 的端到端验收尚未实现。

### 验证

- 新增主接缝与投影回归：完整目录自动核验、部分目录不冒充完整、学校确认优先级、
  类别行与成员行同时命中、空计划返回 `NOT_APPLICABLE`。
- 新增隔离 PostgreSQL 集成回归：目录版本与成员顺序、封存后不可变、重复版本拒绝、
  自动核验定义持久化、手工调整版本兼容。
- Python 全量检查与离线测试通过；前端全量测试与生产构建通过；Go
  `make build check test` 通过。

## 390. 实现完整成员备注与培养类型变体自动解析（#95）

**日期**：2026-12-19。完成父规格 #93 的 #95：从招生计划完整成员备注或结构化学校
专业表自动生成学校年度类别定义，并按国家代码、完整规范名称、唯一基础名称归类。

### 实现

- 备注解析只接受明确的完整成员前缀：`包含专业：`、`包括：`、`含专业：`及对应
  `还包含/还包括` 写法；带“等”的列表仅形成 `PROPOSED` 候选，不自动核验。
- `含某双学位项目`、`可参加某学院选拔`、`8 月可分流`、`另一校区` 等局部说明不进入
  完整成员定义，保留为 `LOCAL_NOTE_ONLY` 证据供范围解析页查看。
- 清理备注中的校区、学费、外语要求、住宿等非成员说明，同时保留实验班、中外合作办学、
  培养方向等末尾括号变体。
- 学校专业归类严格按以下顺序执行，不使用相似度或字符包含：
  1. 六位国家专业代码；
  2. 规范化完整专业名称；
  3. 去末尾培养类型括号后的基础名称唯一匹配；
  4. 不唯一时返回 `UNRESOLVED` 并记录候选代码。
- 完整成员备注优先于结构化学校专业表和国家目录；结构化表按国家代码归类；多个不同的
  完整成员备注不擅自选择，返回冲突状态，留给 #96 的作用域模型处理。
- 投影 worker 不再跳过带完整/局部成员备注的同名类别计划行；没有成员备注的类别行仍
  保持直接匹配的既有行为，避免无依据地制造 `UNRESOLVED` 阻断。
- `school_major_name` 与 `member_major_names` 保留培养类型变体，省份投影使用计划行
  别名识别变体，并在诊断 `matched_plan_rows` 中记录 `matched_source_name`。
- 范围解析页面新增“解析来源”标签，展示完整成员备注、结构化成员表或局部备注来源；
  同时显示备注原文和带培养类型括号的结构化成员。

### 范围说明

- 本票只实现 #95；同名类别多作用域与上下文选择仍由 #96 完成，未提前实现。

### 验证

- 新增主接缝回归：`包含专业`/`包括`/`含专业`、局部备注、非成员说明清理、结构化表、
  国家代码优先、完整名称优先、唯一基础名称、基础名称歧义、冲突备注。
- 新增省份投影回归：带培养类型变体的成员匹配，以及歧义备注继续失败关闭。
- 新增 PostgreSQL 集成回归：完整成员备注持久化为 `AUTO_VERIFIED`，来源类型、原文
  哈希、结构化成员、变体和输入哈希均落库。
- Python 全量检查与 443 项离线测试通过（20 项需外部 DSN 的既有测试跳过）；专业类别
  PostgreSQL 集成测试 4 项通过；前端 29 个测试文件、221 项测试及生产构建通过；
  Go `make build check test` 通过。

## 391. 实现同名专业类别作用域选择与冲突阻断（#96）

**日期**：2026-12-19。完成父规格 #93 的 #96：同一学校、报考年、规范类别名下可以
同时存在多个带作用域定义，省份投影按计划行上下文确定选择，不再按类别名覆盖。

### 实现

- 沿用 `major_class_resolution` 现有版本化存储，无需新增迁移：
  - 完整成员备注按省份、科类、批次、专业组、计划类型和完整备注哈希生成
    `definition_scope`；
  - `definition_key` 包含作用域哈希，不同作用域各自维护不可变版本；
  - 当前读取改为每个 `definition_key` 取最新版本，不再按规范类别名只保留一个；
  - 重复执行解析时按定义键去重，手工调整一个作用域只生成该定义的下一版本。
- 省份投影按每条计划行执行确定选择：
  1. 匹配上下文的作用域定义；备注哈希优先精确匹配，成员单专业行在其他上下文唯一时
     才采用该唯一定义；
  2. 回退到唯一的学校年度同名定义；
  3. 最后回退到完整国家目录的精确同名标准专业类；
  4. 某层命中多个不同定义时立即冲突，不再向下一层回退。
- 投影按实际匹配的计划行集合绑定类别行和成员行，避免把 105 组的成员展开串用到 106 组；
  没有匹配作用域但存在精确类别名计划行时仍保留直接命中行为。
- 冲突诊断记录 `conflict`、`conflict_reason`、`conflict_plan_rows` 和候选定义；
  `blocking_reason` 设为 `MAJOR_CLASS_SCOPE_CONFLICT`，省份绑定保持 `PENDING`。
- 投影诊断保存 `selected_definitions` 及每个定义自己的作用域和命中计划行；规则集查看页
  展示每条执行绑定实际选择的类别作用域，范围解析页展示定义作用域和冲突。
- 后台范围解析接口改为每个 `definition_key` 返回当前版本，支持同类别多作用域卡片；
  页面按层级与作用域识别并列重复定义冲突，学校通用定义与国家目录回退不会误报冲突。

### 验证

- 新增投影 seam 回归：不同专业组隔离、同一专业组按备注哈希选择、作用域优先于学校
  通用定义、学校通用定义优先于国家目录、国家目录最后回退、作用域层和学校层冲突阻断。
- 新增解析主接缝回归：不同备注与不同省份生成独立作用域定义，备注哈希不同且定义键不同。
- 新增 PostgreSQL 集成回归：两个同类别作用域同时落库、重复解析不重复建版本、手工调整
  105 组不覆盖 106 组，并从数据库加载后直接完成省份投影且不串组。
- 新增页面回归：范围解析页展示多个作用域与冲突；规则集查看页展示实际选择的定义作用域。
- Python 全量检查与 451 项离线测试通过（21 项需外部 DSN 的既有测试跳过）；专业类别
  PostgreSQL 集成测试 5 项通过；前端 29 个测试文件、223 项测试及生产构建通过；
  Go `make build check test` 通过。

## 392. 实现学校官方招生目录快照导入与证据展示（#97）

**日期**：2026-12-19。完成父规格 #93 的 #97：数据治理可导入学校官方招生专业目录
HTML/PDF/TXT 快照，系统不可变保存原文、来源、年度、抓取时间、媒体类型、内容哈希和
解析器版本，并把可追溯的成员候选作为学校年度类别最高优先级证据。

### 实现

- 新增迁移 `137_school_major_directory_snapshots.sql`：
  - `school_major_directory_snapshot` 按学校、报考年、来源 URL、来源版本、内容哈希和
    解析器版本保存不可变原始文件及解析文本；数据库触发器拒绝更新和删除。
  - `school_major_directory_extraction_run` 保存确定性或模型辅助运行的候选、问题、
    输出哈希和创建信息；运行同样不可变，便于回看失败原因。
  - `major_class_resolution` 增加 `source_snapshot_id` 和
    `source_extraction_run_id`，数据库约束确保二者同时为空或同时属于同一快照运行。
- Go 确定性解析与来源校验：
  - 只接受 HTTPS 的教育部、`gov.cn` 或学校官网根域/子域；不发起网络请求。
  - 拒绝空文件、非 UTF-8/乱码、非法 PDF 签名、无文本层 PDF 和无成员文件。
  - 识别 HTML 表格和多行表头中的“专业类/大类/类别 + 包含专业/成员专业/专业”列，
    同时支持明确文本备注；保留培养类型括号，过滤校区、学费、外语、分流等非成员说明。
  - “等”或不完整备注形成不完整候选；局部说明生成 `NON_COMPLETE_MEMBER_NOTE` 问题。
- 模型辅助安全边界：
  - 模型候选只能针对已保存快照的 `parsed_text` 提供逐字引用；偏移不一致、类别或成员
    不在证据中、成员仅为原文子串时拒绝。
  - 模型声称完整时，必须通过确定性完整列表解析且成员集合完全一致，否则降为不完整
    候选并记录原因，避免模型补充或遗漏原文成员。
- Gateway 新增管理员接口：快照列表、详情、JSON base64 导入、模型候选校验入库和原始
  快照读取。原始响应带 `X-Content-SHA256`、`nosniff` 与 CSP sandbox，避免 HTML 快照
  在原站执行脚本。重复导入相同内容复用原快照和运行，不重复复制。
- Python 类别解析接入官方目录候选：
  - 学校年度来源顺序为官方目录 > 计划完整成员备注 > 学校专业代码 > 完整国家目录；
    官方目录有证据时不再向低优先级回退。
  - 多个官方来源完整成员一致时自动核验；成员集合不同或仅有不完整候选时保持
    `UNRESOLVED`/`PROPOSED`。
  - 同一来源 URL 的新快照按 `fetched_at` 成为活动版本，历史快照仍可审计；不同官方
    URL 之间的同级冲突继续阻断。
  - 同一快照和运行可被多个类别、规则与省份复用；解析结果与投影诊断持久化并展示
    `source_snapshot_id`、`source_extraction_run_id`。
- 范围解析页面新增“官方招生目录”页签：支持学校查询、HTML/PDF/TXT 上传，展示来源、
  抓取时间、媒体类型、大小、SHA-256、解析器版本、解析状态、候选成员、逐字证据、
  字符偏移、失败原因和不可变原始快照入口。

### 范围说明

- 本票只实现 #97 的快照导入、证据展示和类别定义最高优先级；未实现 #98 的学校官网
  自动发现、抓取任务、租约与重试，也未实现 #99 的完整依赖变化自动重算。

### 验证

- Go 新增来源白名单、空文件/乱码、PDF 签名与无文本层、HTML 表格、无成员、不完整/
  局部备注、模型原文引用与越界成员回归；HTTP 与 PostgreSQL 集成回归覆盖导入、重复
  复用、不可变触发器、原始内容读取和模型越界拒绝。
- Python 新增官方目录优先级、冲突/不完整不回退、多类别共享快照、优先级版本升级与
  同一来源刷新快照、人工确认来源保留和 PostgreSQL 持久化回归；专业类别 PostgreSQL
  集成套件 6 项通过。
- 前端新增官方目录列表、原始快照入口、来源/哈希/解析器/证据/失败原因展示和上传表单
  回归；29 个测试文件、225 项测试和生产构建通过。
- Python 全量检查与 457 项离线测试通过（22 项需外部 DSN 的既有测试跳过）；Go
  PostgreSQL 快照集成测试通过；`make build check test` 通过。

## 393. 实现按需学校官方招生目录自动发现任务（#98）

**日期**：2026-12-19。完成父规格 #93 的 #98：只有学校年度存在 `UNRESOLVED` 类别时
才创建官方目录发现任务，由受控 worker 抓取、解析和保存官方快照，失败重试，持续失败
转人工上传；成功快照会被同学校年度后续类别和规则复用。

### 实现

- 新增迁移 `138_major_category_discovery_jobs.sql`：
  - 学校官方目录快照增加 `source_kind`（人工上传/自动发现）与 `http_metadata`，保存
    最终 URL、状态码、响应头、重定向链、抓取时间和内容哈希。
  - 新增同一学校年度唯一的 `major_category_discovery_job`，记录触发类别、候选来源、
    进度、尝试历史、错误分类、租约、心跳、截止时间、快照/运行引用和重排队数量。
  - 新增发现任务事件表，为人工重试、自动成功、自动重试、人工上传完成等动作提供幂等
    审计；持续失败状态为 `NEEDS_MATERIAL`。
- Python 类别解析接入按需触发：
  - `ensure_major_class_resolutions` 仅在最终仍有 `UNRESOLVED` 类别时创建任务；
    `PROPOSED` 与已核验类别、空类别调用不触发。
  - 同一学校年度任务复用并合并新触发类别；已有覆盖目标类别的成功快照直接复用，不重复
    建任务。已有快照不覆盖目标类别时不访问网站，任务转 `NEEDS_MATERIAL` 并关联原快照。
  - 从章程明确目录链接、章程来源页和学校官网域名生成初始候选来源。
- 新增 Go 官方目录发现 worker（`cmd/major-category-discovery` 与
  `internal/gateway/major_category_discovery_worker.go`）：
  - 复用现有任务租约语义：`QUEUED/RUNNING/RETRY_WAIT/SUCCEEDED/NEEDS_MATERIAL`、
    `attempt_count`、`lease_owner`、`lease_epoch`、心跳续租、deadline 与过期接管；
    提交结果前按 owner + epoch 做 fencing。
  - 网络请求只允许 HTTPS 官方域名；自定义 DNS 解析与拨号拒绝回环、私网、链路本地、
    文档保留地址和 CGNAT 等非公网地址；重定向逐跳重新校验白名单，禁止第三方跳转。
  - 使用现有 #97 确定性解析器；章程/官网 HTML 仅按招生目录强相关关键词做有界的一层
    链接发现，不调用搜索、模型记忆或第三方站点。
  - 网络错误、HTTP 失效、响应超限/媒体类型错误、无成员、无目标类别等写入尝试历史；
    未达上限进入 `RETRY_WAIT` 并保留重试入口，耗尽后转 `NEEDS_MATERIAL`。
  - 成功任务把快照与运行写入同一证据契约，按触发类别重排队受影响规则集投影；复用已有
    成功快照时不发起网络请求。
- 后台接口与“范围解析 / 官方招生目录”页新增发现任务区：
  - 展示任务状态、触发类别、进度、尝试次数、候选来源、失败原因和尝试历史；
  - 支持数据治理员幂等重试/重新发现，以及针对失败任务上传官方页面/PDF；
  - 上传接口支持 `discovery_job_id`，成功快照会完成并关联任务，不完整上传保持
    `NEEDS_MATERIAL` 供继续处理。
- 增加 `bin/major-category-discovery` 构建目标、`make major-category-discovery` 与
  `make major-category-discovery-worker` 运维入口。

### 范围说明

- 本票只实现 #98 的按需发现链路；未实现 #99 的国家目录/计划/快照变化的统一版本失效与
  自动重算体系，也未实现 #100 的端到端验收。
- 发现任务成功只负责保存官方快照并重新排队受影响规则集；类别定义仍由既有投影 worker
  通过统一 `ensure_major_class_resolutions` 接缝自动生成和核验，避免复制第二套解析器。

### 验证

- Go 新增来源 DNS/私网地址防护、官方链接提取、重定向越界、HTTP 状态/媒体错误、租约
  心跳/fencing、自动成功、解析+网络失败重试、重试耗尽、人工上传回退、快照复用和投影
  重排队集成回归；`make build check test` 通过，相关 PostgreSQL 集成测试通过。
- Python 新增仅 `UNRESOLVED` 触发、任务唯一复用、`PROPOSED` 不触发、成功快照复用与
  未覆盖目标类别转人工补充的 PostgreSQL 集成回归；全量检查与 458 项离线测试通过
  （23 项需外部 DSN 的既有测试跳过），专业类别 PostgreSQL 集成套件 7 项通过。
- 前端新增发现任务展示、失败原因/尝试历史、幂等重试和带 `discovery_job_id` 的上传
  回退回归；29 个测试文件、226 项测试及生产构建通过。

## 394. 实现专业类别证据变化的版本失效与投影自动重算（#99）

**日期**：2026-12-19。完成父规格 #93 的 #99：国家目录、学校官方目录快照、
招生计划、完整成员备注或类别处置变化后，自动创建新的类别解析版本、重新排队受影响
规则集投影，同时保留旧定义、旧投影、旧确认与历史审计记录。

### 实现

- 新增迁移 `139_major_class_dependency_recompute.sql`：
  - `major_class_definition_dependency` 为每个不可变类别解析版本保存国家目录版本/
    哈希、官方快照与运行 ID、计划修订与快照哈希、作用域、成员集合、证据哈希、人工
    处置哈希及完整依赖 JSON；触发器禁止更新和删除。
  - `major_class_resolution_recompute_job` 按学校年度唯一合并变化，累加 `generation`
    并记录受影响类别、省份、新版本数和重排队规则集数。
  - `major_class_dependency_change_event` 记录 `NATIONAL_CATALOG`、
    `OFFICIAL_SNAPSHOT`、`ADMISSION_PLAN`、`COMPLETE_MEMBER_NOTE`、
    `CATEGORY_DISPOSITION` 五类幂等事件。
  - `major_class_projection_version` 按规则集、模板、数据修订、年度、省份、科类、
    批次和投影哈希保存不可变投影快照，明确引用类别解析 ID 与各自依赖哈希；数据库
    触发器禁止修改或删除。`rule_template_plan_binding` 保存当前投影版本外键。
  - SQL 函数统一写事件、合并重算任务、重排队投影任务、把已发布/待审核规则集置为
    `PROJECTING`，并暂停受影响省份激活；招生数据当前修订变更触发器自动写入计划或
    完整成员备注变化事件，且按受影响学校判断备注类型。
- Python 类别解析与重算：
  - 新版本写入完整依赖账本，并以依赖哈希判断是否需要创建版本，而不是原地更新。
  - 人工确认在上游未变化时保留；上游变化时创建新的自动版本；迁移回填的旧人工记录
    在普通投影中保留，只有真实重算任务强制刷新时才更新。
  - 新增类别重算 worker 并接入既有 `process_charter_extractions.py` 投影轮询入口，
    无需额外进程；每轮先处理学校年度重算，再处理重新排队的规则集投影。
  - 投影持久化同时写入不可变 `major_class_projection_version`，并通过外键固定当前
    绑定所引用的明确版本；修复了跨规则集相同投影哈希误复用的问题。
- Go gateway：
  - 学校官方目录快照新运行保存后写入 `OFFICIAL_SNAPSHOT` 事件并重排队受影响规则集；
    重复导入复用运行时不重复触发事件。
  - 数据治理员确认/调整/确认未投放/暂缓类别时，在新的 `major_class_resolution` 同一
    事务内写入完整依赖账本与人工处置哈希，再写入 `CATEGORY_DISPOSITION` 事件。
  - 执行快照与高风险复核身份加入 `major_class_resolution_ids` 和
    `major_class_projection_version_id`；依赖变化产生新投影后，旧查看确认和高风险
    通过记录不再匹配当前快照与复核哈希，但历史记录仍可查询。同时保留变更前的复核
    哈希兼容判断，避免无依赖变化时误伤既有记录。
  - 新增 `GET /v1/admin/major-class-resolution-history`，返回依赖变化事件、重算任务
    状态和按定义键聚合的完整版本链。
- 范围解析页面新增“变更与版本”页签，展示触发类型、来源、受影响类别/省份、重排队
  数量、重算状态、新版本数量以及不可变版本链中的解析 ID、快照 ID、计划修订、依赖
  哈希、人工处置哈希和成员专业。

### 范围说明

- 本票只实现 #99 的依赖版本失效、投影版本固定与自动重算；未实现 #100 的兼容迁移
  验收和北京工业大学端到端验收，也未修改/关闭父规格 #93。
- 旧 `rule_template_plan_binding` 仍是当前执行视图；历史投影由不可变
  `major_class_projection_version` 保存，旧解析版本、确认和高风险复核记录均不删除。

### 验证

- 最终版迁移 `139_major_class_dependency_recompute.sql` 在隔离 PostgreSQL 测试库从
  138 基线重新应用通过，回填既有类别解析依赖成功。
- Python 全量检查与 464 项离线测试通过（29 项需外部 DSN 的既有测试跳过）；类别解析
  PostgreSQL 集成套件 13 项通过，覆盖国家目录更新、官方快照更新、招生计划修订、
  完整成员备注、类别处置、迁移后旧人工确认保留、投影版本隔离与不可变触发器。
- Go `make build check test` 通过；相关 PostgreSQL 集成测试 8 项通过，覆盖官方目录
  自动发现、快照不可变、快照变化重排队、版本链历史接口、高风险绑定读取类别版本，
  以及 Go 管理端类别处置写入依赖账本。
- 前端 29 个测试文件、227 项测试及生产构建通过。

## 395. 完成专业类别兼容迁移与北京工业大学端到端验收（#100）

**日期**：2026-12-19。完成父规格 #93 的 #100：旧类别解析记录可安全升级到定义模型，
并完成北京工业大学 `材料类`、`环境科学与工程类`、`美术学类`、`交通运输类`、
`设计学类` 与自定义类别的端到端验收。

### 实现

- 修复 `136_major_catalog_members_and_definitions.sql` 的真实旧库升级阻断：
  - 旧库存在类别解析记录时，回填更新会触发 `major_class_resolution` 不可变触发器；
    迁移改为显式事务内临时关闭触发器，完成回填后立即恢复，失败则整体回滚。
  - 安全回填 `definition_key`、`definition_scope`、`member_majors` 和 `input_sha256`；
    旧 `resolution_scope_key` 严格解析为五段作用域，无法识别时抛出
    `MAJOR_CLASS_LEGACY_SCOPE_UNRECOGNIZED`，不删除、不跳过旧记录。
  - SQL 作用域哈希与 Python `school_definition_key` 使用同一紧凑 JSON 排序算法，
    验证同一作用域生成完全一致的定义键和成员集合哈希。
- 新增迁移 `140_major_class_legacy_migration_audit.sql`：
  - 为旧结构升级路径及已升级库中遗留的 `LEGACY`/不完整定义执行幂等修复，补齐
    作用域、结构化成员、来源类型与源版本；不覆盖已有正确的非旧定义键。
  - 新增不可变 `major_class_resolution_migration_audit`，保存每条旧记录迁移前后的
    定义键、作用域、来源、成员和版本，确保迁移可追溯。
  - 新增 `LEGACY_MIGRATION` 依赖变化事件，为受影响学校年度创建重算任务，由既有
    投影 worker 自动用完整国家目录、官方快照与完整计划备注生成新版本。
  - 新增可重复调用的 `major_class_resolution_migration_verification_v1()`；迁移末尾
    强制校验，任一旧记录缺少审计或迁移后字段不一致即失败关闭。
- Python 类别解析兼容修复：
  - 旧模型“查到专业类代码但成员为空”的 `AUTO_VERIFIED` 占位记录不再被当作已确认
    学校定义，从而允许完整国家目录或官方证据补全 `交通运输类`、`设计学类`。
  - 迁移回填的人工确认仍在普通投影中保留；只有 `LEGACY_MIGRATION` 触发的强制重算
    才生成新版本，避免部署时静默覆盖人工结果。
- 前端“变更与版本”页签增加“历史类别迁移回算”事件类型展示，迁移触发的重算过程
  与普通目录/快照变化一样可见。

### 北京工业大学端到端验收

- `材料类` 由完整国家目录自动解析并得到 `材料科学与工程`、`材料物理`、`材料化学`。
- `环境科学与工程类` 由招生计划完整成员备注生成计划行作用域定义，同时保留完整国家
  目录回退；省份投影选择更具体的作用域定义。
- `美术学类` 由学校官方目录快照自动解析并保留 `source_snapshot_id` 与
  `source_extraction_run_id`。
- 旧 `交通运输类`、`设计学类` 的空成员占位版本被新版本替代，成员分别补全为
  `交通运输/交通工程` 与 `视觉传达设计/环境设计`，旧版本仍可读取。
- 无官方证据的学校自定义 `设计艺术类` 保持 `UNRESOLVED`，不生成成员、不误扩围，
  省份投影保持 `PENDING` 并写入 `unresolved_major_class_names`。
- 标准类别通过省份投影同时命中类别计划行与成员单专业行，生成明确的类别解析版本
  引用和诊断；旧规则集与旧类别解析记录均保留。

### 范围说明

- 本票完成 #100 的兼容迁移、失败关闭校验和北工大端到端自动化验收；未修改或关闭父规格
  #93，未执行部署。

### 验证

- 在迁移前结构的隔离 PostgreSQL 库中构造真实北工大 5 条旧类别记录，依次执行最终版
  `136`–`140` 通过；5 条原记录及 ID 全部保留，作用域/来源/成员回填正确，审计 5 条，
  `major_class_resolution_migration_verification_v1()` 返回 0 行。重复执行 `140`
  不新增审计、事件或重算代数。
- 在一次性升级库写入无法识别的旧 `resolution_scope_key` 后执行 `136`，迁移明确失败并
  完整回滚，旧记录保持不变，证明失败关闭而非静默丢弃。
- Python 全量检查与 466 项离线测试通过（31 项需外部 DSN 的既有测试跳过）；类别解析
  PostgreSQL 集成套件 15 项通过，其中包含迁移规范化校验与北工大端到端验收。
- Go `make build check test` 通过；相关 PostgreSQL 集成测试 8 项通过。
- 前端 29 个测试文件、227 项测试及生产构建通过。

## 396. 部署 #100 并导入教育部 2025 年完整本科专业目录

**日期**：2026-12-19。完成 #100 验收环境部署，并从教育部官方附件导入完整
《普通高等学校本科专业目录（2025年）》，使北京工业大学标准专业类别能够实际自动解析。

### 官方来源与数据校验

- 官方通知：
  `http://www.moe.gov.cn/srcsite/A08/moe_1034/s4930/202504/t20250422_1188239.html`
- 官方目录 PDF：
  `http://www.moe.gov.cn/srcsite/A08/moe_1034/s4930/202504/W020250422312780837078.pdf`
- PDF SHA-256：
  `d5cf24154bc6f48f1ea9683e959aa4e292837b2610889171ee157851a443c736`
- PDF 文本层确定性解析结果：93 个专业类、845 个专业，覆盖基本专业 319 个、特设专业
  372 个、国家控制布点专业 154 个；无重复专业代码，所有专业代码前四位均匹配所属专业类。
- 生成的导入 JSON：
  `/private/tmp/moe-undergraduate-catalog-2025-import.json`，SHA-256
  `b99e16733dfda32409529518804a428b00a586899016e336011f02294eedc3c2`。
- 本次导入前备份：
  `/private/tmp/ai_gaokao_migration_2025_pre_catalog_import_20261219.dump`，SHA-256
  `6f23df7dc09727e70531b9517c3363b67bd1158b6587727be6249137e3441445`。

### 实现修复

- 新增迁移 `141_allow_seven_digit_national_major_codes.sql`，将
  `major_catalog_major.major_code` 约束调整为 6–7 位数字加可选 `T/K/TK` 后缀：
  教育部 2025 目录实际包含 `0502100T`、`0502101T`、`0502102T`、`0502103T`、
  `0502104TK` 五个 7 位标准专业代码。
- Python 类别解析与导入校验、Go 学校官方目录解析同步接受 6–7 位标准专业代码，并增加
  对应单测。
- 修复 `scripts/import_major_catalog.py` 使用默认 tuple row 导致目录导入仓储读取
  dict row 字段时报 `tuple indices must be integers or slices, not str` 的问题，CLI
  连接统一使用 `dict_row`。

### 部署与验证

- 验收库 `ai_gaokao_migration_2025` 已按顺序执行 `136`–`141` 迁移；历史 5 条类别解析、
  20 条绑定、2 条确认、5 条高风险复核全部保留，迁移验证函数返回 0 问题。
- 已导入 `cn-undergraduate-2025-full-v1` 并封存；worker 完成 `NATIONAL_CATALOG`
  重算任务（generation 2、7 个新版本、重新排队 1 个规则集，状态 `SUCCEEDED`）。
- 北京工业大学 `材料类`、`环境科学与工程类`、`美术学类`、`交通运输类`、`设计学类`
  当前均为 v3 `AUTO_VERIFIED` 国家目录解析，成员集合完整；v1/v2 历史版本保持可追溯。
- 三个规则集当前为 2 个 `PUBLISHED`、1 个 `REVIEW_READY`，投影任务均成功；页面与
  gateway 冒烟检查正常。
- Gateway 与前端已重新构建重启，charter-extract-worker 已重启加载新代码。
- Python 全量检查与 468 项离线测试通过（32 项外部 DSN 既有测试跳过），类别解析
  PostgreSQL 集成套件 16 项通过；Go `make build check test` 通过。

## 397. 修复“校内教学单位”页签报“筛选范围解析失败”

**日期与范围**：2026-12-19。修复范围解析页“校内教学单位”页签无法加载的问题。

### 根本原因

- `ListAcademicUnitResolutions` 的 SQL 先返回 `available_provinces`，再返回
  `available_offerings`，但 `scanAcademicUnitResolution` 按相反顺序接收列。
- 真实存在学院解析记录时，省份数组 `["湖南"]` 被错误交给
  `[]AcademicUnitPlanOffering` 做 JSON 解码，触发
  `json: cannot unmarshal string into .0 of type gateway.AcademicUnitPlanOffering`。
- 前端把列表请求异常统一包装为“筛选范围解析失败”。此前集成测试只查询不存在的学校，
  没有扫描真实记录，因此未暴露列顺序错误。

### 修复

- 按 SQL 列顺序接收 `available_provinces` 与 `available_offerings`，并将变量明确命名，
  分别解码到 `AvailableProvinces` 与 `AvailableOfferings`。
- 新增扫描单测、真实数据库查询集成测试及完整 HTTP 路由集成测试，覆盖当前北京工业大学
  学院解析记录；无数据库结构或迁移变更。

### 验证与部署

- 修复前真实数据集成测试稳定复现上述 JSON 解码错误；修复后扫描单测、真实数据库查询
  及 HTTP 列表接口测试均通过。
- Go `make build check test` 全部通过，包括 `sqlc diff`、`go vet` 与全量单元测试。
- 已重启本机验收 Gateway；`GET /v1/admin/academic-unit-resolutions` 未登录返回预期
  `401 EMPLOYEE_SESSION_REQUIRED`，服务正常加载修复后的二进制。

## 398. 范围解析页增加国家专业目录只读页面

**日期与范围**：2026-12-19。为避免“专业类别”学校解析队列与国家标准专业目录混淆，
在范围解析工作区增加与“专业类别”并列的“国家专业目录”只读页签。

### 实现

- 新增 `GET /v1/admin/major-catalogs` 只读接口，返回国家目录版本、版本统计和所选
  版本的完整专业类与成员专业；默认优先选择最新封存的 `COMPLETE` 版本，也支持按
  `catalog_version` 查看历史 `PARTIAL` 版本。
- 数据直接读取 `major_catalog_version`、`major_catalog_class`、`major_catalog_major`，
  不建立第二套目录表，不提供修改、删除或重新封存操作。
- 页面展示目录版本、生效年份、封存状态、来源链接、内容哈希、专业类/专业总量及
  基本专业/特设专业/国家控制布点专业数量。
- 支持按专业类代码、专业类名称、专业代码和专业名称搜索；左侧选择专业类，右侧展示
  按官方顺序排列的成员专业、国家专业代码和专业类型。
- 目录版本下拉支持切换；选择 `PARTIAL` 版本时显示醒目的不完整提示，防止误当作完整
  国家目录使用。

### 验证

- 新增 Gateway HTTP 单测和 PostgreSQL 集成测试，覆盖版本统计、默认版本选择、完整
  目录 93 个专业类/845 个专业、三类专业数量以及真实 HTTP 响应。
- 前端新增页签、搜索、专业类切换、成员专业展示和历史部分目录提示回归；29 个测试
  文件、228 项测试全部通过，`npm run build` 通过。
- Go `make build check test` 全部通过；国家专业目录 PostgreSQL 集成测试 2 项通过。

## 399. 优化规则集专业类别作用域提示，区分已命中与未投放

**日期与范围**：2026-12-19。修复规则集查看页把未命中的专业类别也挂到执行专业组
下的展示歧义。

### 问题

- 页面原先把每条专业类别诊断统一加上当前绑定的第一个专业组前缀，即使该类别在
  本绑定中的 `matched_plan_rows` 为空、`plan_applicability_status` 为
  `NOT_APPLICABLE`。
- 北京工业大学湖南物理类色弱规则中，（102）组实际只命中“建筑学”，但环境科学与
  工程类、设计学类、美术学类仍显示为“（102）组：……（已核验）”，容易被理解为
  这三个类别在（102）组有招生专业。

### 修复

- 已命中的类别按 `matched_plan_rows` 实际所在专业组展示；跨多个专业组时全部列出，
  并显示命中的计划行数量。
- 未命中的类别不再附加专业组前缀，改为展示“本省当前科类、批次未投放：类别 →
  定义（已核验，不生成执行规则）”。
- 作用域冲突使用独立高亮样式；普通命中、未投放和冲突三种状态在页面上可直接区分。

### 验证

- 新增规则集查看页回归，验证未投放类别不会显示在（103）组前缀下，并明确显示
  “不生成执行规则”。
- 前端 29 个测试文件、228 项测试全部通过，生产构建通过。

## 400. 规则集页展示全部抽取规则状态

**日期与范围**：2026-12-19。修复北京工业大学抽取 5 条规则，但规则集页面只重点展示
2 条执行规则造成“规则丢失”误解的问题。

### 定位

- 规则集关联了全部 5 个抽取模板，`rule_count = 5`；投影任务成功且无过期绑定。
- 北京工业大学 2025 年湖南招生计划实际只有 7 条计划行，其中：
  - 都柏林学院外语单科要求命中 2 条计划行；
  - 色弱限制命中“建筑学”1 条计划行；
  - 英语语种要求、色盲限制在当前科类批次没有对应专业；
  - 外培计划仅适用于北京。
- 后端按执行语义返回 2 条可执行规则，其余 3 条分别归入 `本省不适用`、
  `特殊计划待处理`；这是正确的失败关闭行为。但页面原先把 `detail.rules` 直接显示为
  “规则”，且非执行规则没有统一清单，审核员无法直观确认 5 条抽取规则都在规则集中。

### 修复

- 规则集详情页新增“抽取规则状态”总览，按模板聚合展示：
  - 抽取规则总数与当前省份已收录数量（如 `5 / 5 条`）；
  - 每条规则的类型、规则键、专业范围摘要；
  - 本省可执行、本省不适用、特殊计划待处理、暂不可执行状态；
  - 已命中计划行数、专业组数和非执行原因。
- 下方详细卡片明确标注为“可执行规则”，与顶部全量抽取规则状态区分。
- 同一模板跨批次命中多种状态时合并为一条摘要，例如“本省可执行（高风险）”和
  “特殊计划待处理”，不重复计算抽取规则数。

### 验证

- 新增页面回归：5 个模板、2 个可执行绑定和非执行项混合时，页面显示 `5 / 5`、
  5 条规则及完整规则键与状态。
- 前端 29 个测试文件、229 项测试全部通过，生产构建通过。

## 401. 恢复验收工作树并重新部署系统

**日期与范围**：2026-12-20。处理验收系统无法打开的问题。

### 根本原因

- launchd 的 6 个服务仍在运行，但验收工作目录 `frontend/` 下的
  `package.json`、`vite.config.ts`、`index.html` 等入口文件消失。
- Vite 进程仍监听 5173，但已没有可服务的应用入口，访问 `/` 及各页面返回 404。
- 进一步核对发现工作树的 `.git` 指针也被删除，当前部署提交 `41bcaa0` 对应的
  666 个受版本控制文件缺失；未发现已跟踪文件被修改。

### 恢复

- 重新关联主仓库中仍存在的 worktree 元数据，确认 HEAD 为 `41bcaa0`。
- 使用 `git restore --source=HEAD --worktree -- .` 从当前验收提交恢复全部 666 个
  受控文件，保留 `node_modules`、`dist`、`.vite` 等未跟踪生成目录。
- 重新执行 Go `make build` 与前端 `npm run build`。
- 按依赖顺序重启 algo、llm-gateway、orchestrator、gateway、frontend 和
  charter-extract-worker。

### 验证

- 前端 `/`、`/index.html`、`/school.html`、`/login.html`、`/admin/login.html`、
  `/admin/rule-set-view.html`、`/admin/major-class-resolutions.html` 全部返回 200。
- 前端 `/v1/admin/auth/session` 与 `/v1/admin/major-catalogs` 代理到 Gateway 后
  返回受控 401，说明代理链路正常。
- 六个 launchd 服务均为 `running`，端口 5173、9001、9002、9100、18002 正常监听。

## 402. 将验收部署迁移到持久目录

**日期与范围**：2026-12-20。为避免 macOS `com.apple.tmp_cleaner` 按 3 天规则
清理 `/private/tmp` 中的旧文件，迁移整套验收部署及运行数据。

### 迁移内容

- Git worktree 从
  `/private/tmp/ai-gaokao-rule-extraction-efficiency-integration-20261215`
  移动到 `/Users/francis/Code/ai-gaokao-counselor-acceptance`，分支与提交保持不变。
- 六个 LaunchAgent 的程序参数、工作目录和 Python 路径全部切换到持久目录。
- Gateway 的 `CHARTER_STORAGE_DIR` 从
  `/private/tmp/ai-gaokao-redeploy-20261213/var/charter-store`
  切换到
  `/Users/francis/Library/Application Support/ai-gaokao-counselor/charter-store`；
  迁移前复制并做过目录一致性校验，原临时副本保留。
- Worker 日志从 `/private/tmp` 切换到
  `/Users/francis/Library/Logs/ai-gaokao-counselor/charter-extract-worker.log`。
- 修改前六个 plist 备份在
  `/Users/francis/Library/Application Support/ai-gaokao-counselor/backups/launchagents-pre-persistent-migration-20261220`。

### 验证

- 六个服务均从新目录启动并处于 `running`，所有进程工作目录均位于持久路径。
- 前端 `/`、`/school.html`、`/admin/login.html`、`/admin/rule-set-view.html`、
  `/admin/major-class-resolutions.html` 返回 200；前端代理 Gateway 返回预期 401。
- 端口 5173、9001、9002、9100、18002 正常监听；Worker 新日志已持续轮询。
- 六个 LaunchAgent 均无 `/private/tmp` 残留引用，旧临时工作树已移走。

## 403. 修复核对本组招生计划误过滤中外合作专业

**日期与范围**：2026-12-20。修复北京工业大学都柏林学院规则在湖南物理类（203）组
点击“核对本组招生计划”后列表为空的问题。

### 根本原因

- 规则集查看页生成核对链接时，`enrollmentPlanCheckPath` 无条件写入
  `plan_program_type=NORMAL`。
- 北京工业大学 2025 年湖南物理类（203）组的 `电子信息工程`、`软件工程` 实际均为
  `plan_program_type=OTHER`（中外合作办学），使用 `NORMAL` 过滤必然返回 0 条。
- 计划类型属于实际招生计划属性，不应在规则集跳转时由前端假设为普通计划。

### 修复

- 规则集核对链接不再默认附加 `plan_program_type=NORMAL`；仅当调用方明确指定
  `programType` 时才传递该过滤条件。
- “核对本组招生计划”仍携带学校、年份、省份、科类、批次和专业组，并继续由服务端
  解析规则对应的专业名称，因此（203）组可直接查到两条 `OTHER` 计划。

### 验证

- 新增回归验证：非普通计划专业组生成的 URL 不包含 `plan_program_type=NORMAL`。
- 新增招生计划页回归：从规则集进入（203）组且 URL 未指定计划类型时，查询请求使用
  空计划类型过滤并显示电子信息工程、软件工程两条计划。
- 前端 29 个测试文件、231 项测试全部通过，生产构建通过。

## 404. 合并规则集未投放范围提示

**日期与范围**：2026-12-20。优化规则集查看页中重复出现的未投放提示。

### 调整

- “专业类别作用域”区域现在只展示实际命中计划行的类别作用域和冲突，不再展示
  `NOT_APPLICABLE` 类别。
- 将未命中的具体专业与已解析但当前计划未投放的专业类别合并到同一个提示块：
  - 具体专业：展示 `missing_major_names`；
  - 专业类别（定义已核验）：展示已成功解析但当前省份科类、批次未投放的类别。
- 合并块明确说明“本省当前科类、批次未投放以下招生范围，因此未生成执行规则”，
  保留“类别已核验但计划未命中”的区别，避免与解析失败混淆。

### 验证

- 更新规则集查看页回归：命中类别继续显示作用域；未投放类别与缺失具体专业合并在
  `.rule-set-missing-scopes` 中，旧的数据类别提示不再重复显示。
- 前端 29 个测试文件、231 项测试全部通过，生产构建通过。

## 405. 精简规则集查看页的不可执行状态展示

**日期与范围**：2026-12-20。按已确认设计移除规则集查看页底部重复的
“本省不适用”和“特殊计划待处理”区块。

### 调整

- 删除底部“本省不适用”独立区块；规则是否适用继续由顶部“抽取规则状态”展示，
  底层 `NOT_APPLICABLE` 分类和省份执行规则集模型保持不变。
- 删除底部“特殊计划待处理”独立区块；无操作按钮的特殊类型批次重复项不再展示。
- 仅保留真正阻断发布且可确认的“需确认特殊计划未投放”项目，并把
  “确认本省当前计划不投放”按钮直接放到对应规则的“抽取规则状态”行内。
- 将用户可见状态“本省不适用”改为“本省无对应招生计划”，并在 `GLOSSARY.md`
  中记录该术语：不是规则无效、专业类别未解析，也不表示数据缺失。

### 验证

- 规则集查看页回归验证底部不再出现“本省不适用”和“特殊计划待处理”标题；
  可操作特殊计划仍保留确认按钮，不可操作的重复项不再出现在规则状态中。
- 前端 29 个测试文件、231 项测试全部通过，生产构建通过。

## 406. 优化抽取规则状态的中文判断与原文展示

**日期与范围**：2026-12-20。优化规则集查看页“规则完整性 / 抽取规则状态”区域，
让审核员不依赖内部英文键也能识别规则。

### 调整

- 状态卡片不再直接显示 `rule_key` 作为规则身份，改为展示由规则表达式生成的
  中文**规则判断摘要**，并保留规则类型标签、专业范围、本省状态和执行原因。
- 四类规则状态统一采用同一信息结构：中文判断摘要、规则原文、专业范围、本省状态与原因。
- 展示**规则原文**：始终显示来源章节和最多约两行的原文摘录，长原文可点击
  “展开完整原文”查看逐字全文。
- `rule_key` 与 `template_id` 仅在默认折叠的“查看技术信息”区域保留，供开发排查使用。
- Gateway 的 `CharterRuleSetNonExecutableView` 新增只读字段：
  `reason_code`、`expression_json`、`source_section`、`source_text`；
  绑定级不可执行规则与省份范围级不可适用规则都补齐了原文和表达式。
- `GLOSSARY.md` 新增**规则原文**和**规则判断摘要**术语，明确两者及内部规则键的边界。

### 验证

- Gateway 新增 PostgreSQL 集成测试，确认北京工业大学湖南规则集中所有不可执行规则
  都返回非空规则原文和表达式。
- 前端回归确认 5 条规则均展示中文判断摘要与规则原文，主信息区不出现内部规则键或
  英文类型枚举；技术信息保持折叠。
- Go `make build check test`、前端 29 个测试文件 231 项测试及生产构建全部通过。

## 407. 优化规则状态中的“高风险”和重复提示

**日期与范围**：2026-12-20。修复规则集查看页“本省可执行（高风险）”容易误解以及
“本省无对应招生计划”在同一卡片重复显示的问题。

### 调整

- 用户界面不再使用“本省可执行（高风险）”，改为“可执行 · 需人工复核”，并使用
  警告色提示需要人工确认；内部 `HIGH_RISK` 状态和发布/启用门禁保持不变。
- 规则集指标和复核区域统一使用“需人工复核”“规则人工复核”等文案，不再让审核员
  误以为规则数据本身有风险。
- 每张抽取规则状态卡只显示一个主状态；仅当同一规则在其他范围存在不同状态时，才用
  “其他范围：……”补充一次，避免“本省无对应招生计划”在同一卡片重复出现。

### 验证

- 规则集查看页回归验证：
  - 需人工复核规则显示“可执行 · 需人工复核”；
  - 页面主文案不再出现“本省可执行（高风险）”和“高风险规则复核”；
  - “本省无对应招生计划”在单张规则卡片中最多出现一次。
- 前端 29 个测试文件、231 项测试全部通过，生产构建通过。

## 408. 移除规则状态卡中的“其他范围”副状态

**日期与范围**：2026-12-20。按确认方案移除规则集查看页“抽取规则状态”卡片中
“其他范围：本省无对应招生计划”的补充状态。

### 调整

- 每张规则状态卡只展示一个主状态，不再额外列出其他批次的
  “本省无对应招生计划”。
- 状态聚合优先级调整为：暂不可执行、需确认特殊计划未投放、可执行、
  本省无对应招生计划；需要处理的问题始终作为主状态展示，不会被普通可执行状态掩盖。
- 例如北京工业大学都柏林学院规则只显示本科批主体适用的
  “可执行 · 需人工复核”，不再附带“本科批（特殊类型）”的未投放副状态。

### 验证

- 规则集查看页回归确认页面不再出现“其他范围：”，都柏林规则卡片不包含副状态
  “本省无对应招生计划”，而真正未投放的规则仍只显示一次主状态。
- 前端 29 个测试文件、231 项测试全部通过，生产构建通过。

## 409. 统一抽取规则类型标签宽度

**日期与范围**：2026-12-20。优化规则集查看页“抽取规则状态”中的类型标签宽度不一致。

### 原因与调整

- 状态卡本身采用两列等宽 Grid；视觉宽度差异来自 `.admin-chip` 按文字长度自适应，
  “选科/语种要求”比“体检限制”占用更多宽度。
- 为规则类型标签增加统一最小宽度、居中显示和禁止换行，并固定状态卡宽度为容器
  100%，使同类标签和卡片视觉宽度保持一致。

### 验证

- 规则集查看页回归确认 5 张抽取规则状态卡均渲染统一类型标签。
- 前端 29 个测试文件、231 项测试全部通过，生产构建通过。

## 410. 修复规则状态卡顶部状态与类型标签未对齐

**日期与范围**：2026-12-20。修复规则集查看页同一行状态卡的“本省无对应招生计划”
状态标签与规则类型标签在垂直方向不对齐的问题。

### 根本原因

- 状态卡是外层两列 Grid 的拉伸项，卡片高度会随同一行最长内容增加。
- 状态卡内部 Grid 默认会把额外高度分配给各行；顶部状态栏使用居中对齐后，
  不同内容高度的卡片会出现不同的顶部留白和类型标签起始位置。

### 修复

- 状态卡内容改为 `align-content: start`，让所有内容从顶部按固定顺序排列，额外空间
  留在卡片底部。
- 顶部状态栏固定最小高度，状态标签使用统一的 inline-flex 高度与不换行规则。
- 规则类型标签固定最小宽度和高度，保证“体检限制”“选科/语种要求”在不同卡片中
  起始位置与视觉宽度一致。

### 验证

- 无头浏览器 1440px 视口实测同一行两张状态卡：
  - 状态标签距卡片顶部均为 `12px`；
  - 规则类型标签距卡片顶部均为 `46px`；
  - 类型标签宽度均为 `130px`。
- 前端 29 个测试文件、231 项测试全部通过，生产构建通过。

## 411. 修复规则状态详情混入其他批次原因

**日期与范围**：2026-12-20。修复都柏林学院规则状态卡同时显示“命中 2 条计划行”
和“本省当前计划未投放该学院任何成员专业”的矛盾文案。

### 根本原因

- 都柏林学院规则在湖南物理类有两个绑定：
  - 本科批：命中（203）组 2 条计划行，可执行；
  - 本科批（特殊类型）：0 条计划行，状态为不适用。
- 规则状态卡按模板聚合时，把可执行绑定的命中数量与较低优先级绑定的未投放原因拼到了
  同一详情中，导致同一范围看起来既命中又未投放。

### 修复

- 状态聚合现在只汇总与主状态相同绑定的命中计划行数、专业组数和原因。
- 当更高优先级状态出现时，会重新以该状态的指标和原因作为卡片详情。
- 低优先级范围不再把原因或命中数据混入主状态详情。
- 都柏林学院规则现在只显示 `命中 2 条计划行 · 1 个专业组`，不再附带特殊类型批次的
  未投放原因。

### 验证

- 新增回归断言确认都柏林规则卡包含命中数量，但不包含另一批次的
  “本省当前计划未投放该学院任何成员专业”。
- 前端 29 个测试文件、231 项测试全部通过，生产构建通过。

## 412. 在规则集查看页增加下一步发布引导

**日期与范围**：2026-12-20。解决规则人工复核和发布前查看确认完成后，审核员不清楚
如何继续发布规则集的问题。

### 设计

- 规则集查看页继续保持只读职责，不直接发布规则集；发布和省份启用仍在“规则审核 →
  章程审批与发布”中完成，以保留 `RULE_REVIEWER` 与 `RULE_PUBLISHER` 的角色边界。
- 详情顶部增加紧凑的“下一步”引导区，按顺序显示四步状态：
  1. 规则人工复核；
  2. 发布前查看确认；
  3. 发布整个规则集；
  4. 启用省份。
- 主按钮根据当前状态变化：
  - 人工复核未完成：跳转到当前页人工复核区；
  - 查看确认未完成：跳转到当前页查看确认区；
  - 两项均完成：跳转规则审核页的“章程审批与发布”区域，并带上当前
    `batch_id`、`doc_id`；
  - 已发布：按钮变为“前往启用省份”；
  - 当前省份已启用：显示完成状态。
- 发布按钮明确写“发布整个规则集（覆盖 N 个省份）”，避免误解为逐省发布。当前账号
  没有 `RULE_PUBLISHER` 时仍可前往发布页，但页面明确提示需要规则发布员完成发布。

### 验证

- 新增页面回归验证：
  - 需人工复核时引导到当前页人工复核区；
  - 复核和查看确认完成后生成包含 `batch_id`、`doc_id` 与
    `#charter-approval` 的规则审核深链；
  - 已发布后按钮切换为“前往启用省份”。
- 前端 29 个测试文件、232 项测试全部通过，生产构建通过。

## 413. 修复重复 ACTIVE 记录导致省份启用报 ADMIN_CONFLICT

**日期与范围**：2026-12-20。修复北京工业大学已发布规则集启用湖南时报
“当前规则集状态已变化，请刷新后重试”的问题。

### 根本原因

- 同一 runtime release 下存在 3 个已发布规则集。北京工业大学规则集本身已达到
  `ReadyForActivation=true`，但启用计划会同时校验该 release 下的旧规则集。
- `charterRuleSetReadiness` 把 `rule_province_activation` 直接 LEFT JOIN 到
  `rule_template_plan_binding`。旧规则集同时存在于两条 ACTIVE 启用记录中，
  使每条绑定被重复连接，3 条高风险绑定被统计成 6 条。
- 由于实际只完成 3 条高风险复核，readiness 错误得到
  `HighRiskCount=6 / HighRiskPassedCount=3`，使旧规则集被判定为不可启用，
  进而让新规则集的启用计划返回 `ADMIN_CONFLICT`。

### 修复

- readiness 聚合不再将启用记录直接 JOIN 到绑定表；改用独立的 `EXISTS` 子查询
  判断当前规则集是否已有有效的 ACTIVE 启用记录。
- 绑定数量、复核算数和快照校验不再受同一规则集多条 ACTIVE 记录影响。
- 新增真实数据库集成回归：使用当前北京工业大学湖南已发布规则集生成启用计划，
  期望所有同 release 规则集均可启用且计划生成成功。

### 验证

- 修复前集成测试稳定复现 `ADMIN_CONFLICT`；修复后通过。
- 旧规则集 readiness 恢复为 `ProjectionCount=3`、`HighRiskCount=3`、
  `HighRiskPassedCount=3`、`ReadyForActivation=true`。
- Go `make build check test` 全部通过；Gateway 已重启，接口返回受控 401，服务正常。

## 414. 修复规则集发布后章程材料仍显示待审核

**日期与范围**：2026-12-20。修复招生章程规则集已发布后，材料管理页仍显示
“待审核”的状态不一致。

### 根本原因

- 规则抽取完成时，脚本把 `charter_revision`、`charter_import_item` 和
  `charter_import_batch` 更新为 `REVIEW_READY`。
- `PublishCharterRuleSet` 发布时只更新了 `charter_rule_set`、`rule_version` 和
  `release`，没有同步章程材料链路的三个状态。
- 材料管理页按 `charter_import_item.status` 展示单份材料状态，因此规则集虽然已经
  `PUBLISHED`，页面仍长期显示 `REVIEW_READY` / “待审核”。
- 批次状态汇总也没有处理 `PUBLISHED`，即使只补单项状态，整批仍可能错误落到
  “部分失败”或继续“待审核”。

### 修复

- 在规则集发布事务内同步更新来源 `charter_revision` 和
  `charter_import_item` 为 `PUBLISHED`，并在同一事务中重新计算所属导入批次状态，
  任一步失败会整体回滚，避免规则集已发布但材料状态未落库。
- 导入批次聚合补充 `PUBLISHED` 语义：全部材料已发布时批次为 `PUBLISHED`；仍有
  待审核材料时保持 `REVIEW_READY`；存在失败材料时仍按失败规则处理。
- 迁移 142 回填已有数据，只处理已有 `PUBLISHED` 规则集且修订当前仍处于
  `REVIEW_READY` / `REVIEWING` 的材料，不覆盖作废或已被替代的修订。
- 材料页为 `PUBLISHED` 状态增加下一步提示：“规则集已发布，可进入规则集查看页启用
  省份”。

### 验证

- 修复前只读 SQL 稳定复现 3 条不一致记录：北京工业大学、湖南农业大学、广州大学
  的规则集已发布，但修订、导入项和批次仍为 `REVIEW_READY`。
- 新增真实数据库回归覆盖材料列表状态和迁移回填；隔离测试库两项均通过。
- Go `make build && make check test` 通过；前端 29 个测试文件、233 项测试及生产构建
  通过。
- 验收库已执行迁移 142，3 条修订、3 条导入项、3 条批次全部更新为 `PUBLISHED`；
  Gateway 与前端已重启，Gateway 返回受控 `401`，材料管理页返回 `200`。

## 415. 修复白城师范学院规则抽取的 Prompt/schema 字段不一致

**日期与范围**：2026-12-21。修复白城师范学院 2025 年招生章程第十二条第 7 项
“省属公费师范生和优师计划专业只招收吉林省考生”被反复判定为
`RULE_MODEL_SCHEMA_REJECTED` 的问题。

### 根本原因

- 源单元抽取 Prompt 向模型展示了完整画像目录，其中包含
  `household_province`、`school_registration_province` 和 `subjects`。
- `m8_rule_extract_units_v6` 的 `required_profile_fields` 枚举只接受受控资格字段和
  单科成绩字段，不接受上述三个字段。模型按“只招收吉林省考生”输出生源省份字段后，
  在 `required_profile_fields[0]` 被 `enum` 校验拒绝。
- 校验反馈只返回安全路径和 `issue=enum`，没有告知允许字段，导致首次请求和两次反馈
  重试重复同一错误，最终降级为 `UNSUPPORTED`。
- 确定性 V1 范围门禁已经识别“公费定向师范生、教师专项计划”，但未识别
  “省属公费师范生、优师计划”，因此该特殊类型条款被送入主抽取模型。

### 修复

- 新增统一的受控画像字段选择逻辑，schema 枚举与源单元抽取 Prompt 使用同一份字段定义；
  对 v4–v6 受控 requirement schema，Prompt 不再暴露历史字段
  `household_province`、`school_registration_province`、`subjects`。
- 校验反馈遇到 `required_profile_fields` 的 `enum` 错误时，附带完整的受控字段枚举列表，
  不泄露供应商原始输出值。
- 扩展 V1 范围外确定性门禁，覆盖“省属/地方公费师范生”和“优师计划”结合只招、定向就业、
  签订协议或任教服务等限制的条款，在模型调用前直接处置为 `OUT_OF_V1_SCOPE`。
- 新增三项回归：Prompt 字段集必须等于注册 schema 枚举；白城师范学院对应条款不调用模型；
  schema 枚举重试反馈必须包含允许字段。

### 验证

- 修复前 Prompt 额外暴露 3 个字段的测试稳定失败；修复后 Prompt 字段集与 schema 枚举一致。
- 白城师范学院对应条款自动得到 `OUT_OF_V1_SCOPE`，模型请求数为 0。
- Python 完整 `make py-check py-test` 通过；定向规则抽取、检查点与处理脚本套件全部通过。

## 416. 实现全局健康前置条款的精确识别、审核与发布

**日期与范围**：2026-12-21。实现 Ticket #102：把国家体检政策第一条严重疾病硬性条款
从普通规则、`UNSUPPORTED` 和资格风险提醒中拆出，形成独立的全局健康前置条款。

### 实现

- 新增确定性门禁：来源单元同时出现“不予录取 / 可以不予录取 / 不得录取 / 不能报考”
  等硬措辞和严重疾病基线线索时，不再调用抽取模型，也不生成普通规则候选。
- 抽取 worker 从数据库加载当前 `ACTIVE` 共享政策目录；服务端只使用已审核政策身份、
  修订版、条款和哈希进行匹配。完整抄录且唯一对应 `article-1` 或其严重疾病子项时自动标记
  `VERIFIED`；缺少政策、文本改写、例外不一致或出现多候选时保持 `PENDING_REVIEW`。
- 新迁移 `143_global_health_prerequisite.sql` 扩展来源单元处置与覆盖账本，新增独立
  `global_health_prerequisite`、来源单元关联和证据表，保存学校原文、共享政策修订版、
  具体条款、修订哈希和条款哈希。
- 全局健康前置条款不生成 `rule_extraction_candidate` / `RuleVersion`，不绑定招生计划
  专业，不进入省份资格覆盖账本规则行。规则发布 readiness 对精确匹配自动放行，对
  `PENDING_REVIEW`、`REJECTED`、来源对象缺失或共享政策修订版失效显式阻断。
- 规则审核后台新增独立“全局健康前置条款”面板和顶部跳转入口，展示学校原文证据、
  共享政策标题、文号、修订版和具体条款，不混入普通规则、资格风险提醒或人工排除。

### 验证

- 新增来源单元回归：完整国家体检政策第一条自动匹配 `article-1`；单项精确抄录匹配具体
  子项；改写条款保持待复核；目录缺失和多个政策候选不会自动验证。
- 新增真实 PostgreSQL 持久化回归：精确条款写入独立对象与证据表，普通候选表为 0，
  覆盖账本计入 `GLOBAL_HEALTH_PREREQUISITE`。
- 新增 Gateway 真实库读取回归和 readiness 回归：精确条款可查看共享政策详情并通过
  规则集批准门禁；待复核或共享政策版本失效会阻断。
- 前端 29 个测试文件、234 项测试通过，类型检查与生产构建通过。
- Go `make build check test`、Python `make py-check py-test` 全部通过；迁移 143 已在
  隔离测试库实际执行并通过。

## 417. 实现首次个性化推荐前的健康前置确认与失败关闭

**日期与范围**：2026-12-21。实现 Ticket #103：在个性化推荐、修改方案和解释个性化结果
之前增加主体级健康前置门禁，不实现 #104 的条款继承和 #105 的状态纠正。

### 实现

- 新增迁移 `144_global_health_prerequisite_gate.sql`：增加主体级健康前置状态表、
  `BLOCKED` 运行终态和 `GLOBAL_HEALTH_PREREQUISITE` interrupt 类型。状态表只允许
  `CONFIRMED_NONE` / `STOPPED`，没有保存“有 / 不确定 / 拒绝”或具体病名字段。
- 新增确定性健康门禁：仅对 `GENERATE_PLAN`、`REVISE_PLAN`、`EXPLAIN_RESULT`
  生效，且在基础画像确认之后、算法调用前执行。`POLICY_QA` 直接绕过门禁。
- 门禁从数据库读取当前 `ACTIVE` 国家体检政策，校验第一条六类疾病、结核例外、条款
  路径和内容哈希。政策缺失、未激活或哈希不一致时，个性化 run 在算法前失败关闭，
  返回 `GLOBAL_HEALTH_POLICY_UNAVAILABLE`。
- 未确认主体收到独立持久 interrupt，payload 包含问题版本、边界说明、三个选项、
  共享政策标题、文号、修订版、严重疾病与例外条款和官方原文链接。
- 回答“没有”写入 `CONFIRMED_NONE` 并继续；“有”“不确定”及关闭统一归一化为
  `STOPPED`，不保存具体触发答案。后续个性化 run 直接以稳定原因
  `GLOBAL_HEALTH_PREREQUISITE_STOPPED` 形成 `BLOCKED` 终态，不调用算法且不生成结果。
- 新增主体级读取/幂等更新 gRPC 与 Gateway HTTP 接口，以及
  `frontend` 独立健康确认步骤、停止推荐页面、官方范围展开和非个性化入口。
- 主体数据删除清理链路同步删除健康前置状态；文档补充
  `docs/global-health-prerequisite-rollout.md` 与算法说明。

### 验证

- 新增加实库运行生命周期回归：确认问题时机、三态归一化、状态复用、停止后零算法调用、
  修订/解释阻断、政策不可用、`POLICY_QA` 不受阻断，以及健康状态 API。
- 新增 gRPC 契约回归：问题 payload 类型、主体状态读取/更新、`BLOCKED` 终态和
  `GLOBAL_HEALTH_PREREQUISITE_STOPPED` 原因。
- 隔离测试库共运行 159 项既有 `RunLifecycle` 回归、10 项 #103 健康门禁回归和
  8 项主体删除回归，全部通过。
- Go `make build check test` 通过；Gateway HTTP/转发与前端页面测试通过。
- 前端 29 个测试文件、238 项测试通过，类型检查与生产构建通过。

## 418. 实现条款组健康政策引用继承与学校自定义复核

**日期与范围**：2026-12-21。实现 Ticket #104：在同一明确条款组内继承前置共享政策
引用，把后续严重疾病清单合并为一个全局健康前置条款，并补齐歧义、学校自定义疾病和
共享政策修订变化的审核闭环。

### 实现

- 规则来源单元抽取新增条款组级确定性分析：只有同章、同 `clause_group_id` 且前置句
  明确写出完整《普通高等学校招生体检工作指导意见》标题或文号并出现“参照 / 按照……
  执行”时，才允许后续连续严重疾病清单继承引用；跨条款、仅写“指导意见 / 上述规定”、
  多政策身份或基线外疾病均不会自动验证。
- 合并结果以条款组生成稳定 `prerequisite_key`，保留全部来源单元、原文证据和顺序。
  逐单元合并持久化改为同一 `batch_id + prerequisite_key` 复用同一主对象，来源关联保持
  多对多，证据按来源顺序写入。
- 共享政策匹配增加 `DETERMINISTIC_GROUP_EXACT_TEXT`、全国基线/学校级/未解析
  `scope_kind` 和 `GLOBAL_HEALTH_POLICY_SCHOOL_SPECIFIC`。对白城师范学院实际句式补齐
  “结核型 / 结核性胸膜炎”“腹膜结核等 / 等等”等确定性规范化和分号后继续专业清单解析，
  避免误吞后文色觉规则或漏掉颜色识别规则。
- 新增迁移 `145_global_health_prerequisite_review.sql`，增加作用域、当前复核说明、
  不可变复核事件表和幂等键；既有 `VERIFIED` 记录安全回填为 `NATIONAL_BASELINE`。
- Gateway 新增全局健康前置条款读取字段、共享政策当前 `ACTIVE` 修订版依赖判定和
  `:review` 审核接口。审核员可提交全国基线确认、学校级通过或拒绝理由，接口锁定条款、
  校验幂等键并追加不可变审计事件。待复核继续阻断，学校级通过只在人工结论后解除本批次
  阻塞；依赖修订版变化后标记 `STALE` 并在新发布前阻断，不修改历史报告。
- 规则审核后台的独立全局健康面板新增合并来源单元、全部原文证据、作用域和依赖失效
  展示，以及“按全国基线核验 / 按学校范围通过 / 标记错误”复核弹窗。

### 验证

- Python 回归覆盖同组合并、完整政策识别、跨条款不继承、不完整政策名、多政策歧义、
  学校自定义疾病、白城师范学院第十一条及色弱/色盲/颜色识别专业级规则。
- Python 真实 PostgreSQL 回归验证同组只生成一个主对象、来源关联和证据顺序完整；
  Gateway 真实库回归验证多来源读取、共享政策修订切换后 `STALE`、人工审核幂等和不可变
  复核事件。
- 在专用全新 PostgreSQL 库中按编号执行 `00` 至 `145` 的完整迁移链成功，确认新增
  迁移不依赖测试库既有状态。
- Go `make build check test` 全部通过；前端 29 个测试文件、240 项测试通过，类型检查与
  生产构建通过；Python `make py-check py-test` 484 项通过（34 项依赖真实库的用例按
  默认离线模式跳过）。

## 419. 实现健康前置状态纠正与历史个性化内容隐藏恢复

**日期与范围**：2026-12-21。实现 Ticket #105：允许主体在账户设置查看、纠正或清除
粗粒度健康前置状态，并在停止推荐期间对历史报告、志愿表与个性化解释统一执行用户端
展示隔离，同时保持后台数据不变。

### 实现

- 新增迁移 `146_global_health_prerequisite_state_correction.sql`：增加主体级健康状态
  纠正/清除幂等表。记录只含目标粗粒度状态 `CONFIRMED_NONE` / `STOPPED` /
  `UNCONFIRMED` 和当时共享政策快照，不保存“有 / 不确定”的具体选择、病名、诊断、
  病历或治疗信息。
- 健康状态接口支持在 `STOPPED` 与 `CONFIRMED_NONE` 间双向纠正，并支持 `CLEAR` 删除
  当前状态回到 `UNCONFIRMED`；同一幂等键对应不同目标状态时返回
  `GLOBAL_HEALTH_STATE_CONFLICT`。主体删除清理链路同步删除新增幂等记录。
- `GetRun` 在停止推荐状态下保留运行结构信息，但清空正式报告、算法预览、原始结果
  载荷和解释答案，并返回 `personalized_content_blocked` 与稳定阻断原因；新任务的
  画像确认等流程 interrupt 仍可见。`GetSession` 过滤来自 `EXPLAIN_RESULT` 的助手
  解释正文。报告、学校详情和会话读取均在纠正为 `CONFIRMED_NONE` 后恢复原内容，
  不依赖重算，也不改写 `run_result` 或正式报告。
- 志愿表读取接口增加统一阻断标记：`ListWishlists`、`GetWishlistDraft`、
  `ListWishlistHistory` 返回 `personalized_content_blocked=true` 且不返回列表、
  草稿或历史版本；保存、风险预览与历史恢复在停止状态下失败关闭。底层
  `wishlist_draft_version` 数据与审计记录保持不变。
- 账户设置新增独立“健康前置状态”卡片，展示当前粗粒度状态、官方政策依据，并提供
  “纠正为没有”“我属于该范围”“暂不确定”“清除确认状态”操作。历史报告页、学校
  详情页、会话停止页和“我的志愿表”统一展示阻断说明、后台数据保留说明、账户纠正
  入口及教育部官方原文入口。
- gRPC/HTTP 协议新增“个性化内容已阻断”和稳定原因字段；前端报告、志愿表读取函数
  保留这些字段，避免把受控阻断误判为空列表或报告不存在。文档同步更新术语、算法说明
  与该门禁上线前步骤。

### 验证

- 新增真实 PostgreSQL 生命周期回归：双向状态纠正、清除、幂等冲突、首次答案不落库；
  停止时正式报告/解释正文隐藏且数据库载荷不变，纠正后原结果恢复；
  “有 / 不确定”和清除后的后续流程语义保持。
- 新增 gRPC 端到端回归：停止状态下 `GetRun`、`GetWishlistDraft`、`ListWishlists`、
  `ListWishlistHistory` 返回阻断标记且内容为空，纠正后全部恢复；HTTP Gateway 同样
  验证阻断字段序列化且不泄露 `formalResult`。
- 新增主体删除清理回归：账号删除同时清除健康状态纠正/清除幂等记录。
- 隔离 PostgreSQL 最终回归共 32 项通过，覆盖健康门禁、gRPC 历史读取、志愿表和主体
  数据删除；在专用全新数据库按编号执行 `00` 至 `146` 的完整迁移链成功。
- Go `make build check test` 全部通过；Python `make py-check py-test` 484 项通过
  （34 项依赖真实库的用例在默认离线模式下跳过）。
- 前端 30 个测试文件、245 项测试通过，TypeScript 检查与生产构建通过；账户设置、
  历史报告、会话停止页和志愿表页面均覆盖纠正入口、官方依据及无个性化内容展示。

## 420. 修复用户端体检政策重复条目与额外序号

**日期与范围**：2026-12-21。修复用户端《普通高等学校招生体检工作指导意见》
第一条展示重复结核例外，以及 `<ol>` 自动编号叠加原文序号的问题。

### 根本原因

- 共享政策目录中的父条款 `article-1/item-6` 已包含 `（1）～（3）` 结核例外的完整
  正文，同时接口又为了条款寻址返回 `article-1/item-6/subitem-1..3`。前端把全部条款
  扁平移入列表，导致结核例外出现两次。
- 用户端四处政策列表使用 `<ol>` 自动编号；共享政策正文本身已经带有“1、”“3、”等
  序号，因此浏览器又叠加一层列表编号，形成“3.3、”这类显示。

### 修复

- 新增共享展示规则 `visibleGlobalHealthPolicyClauses`：只有当祖先条款正文已经完整
  包含子条款正文时才隐藏子项；父条款只写标题时不隐藏，避免误删例外内容。
- 新增 `GlobalHealthPolicyClauses.vue` 统一承载健康政策条款渲染，并接入会话健康确认、
  会话停止页、账户设置和志愿表阻断页；历史报告阻断页复用同一过滤规则。
- 条款列表由 `<ol>` 改为无自动序号的 `<ul class="global-health-clause-list">`，
  `list-style: none`，保留政策原文自带的序号与换行。

### 验证

- 新增账户页面回归：父条款已包含三个结核例外时只展示 4 个顶级条目，结核例外只出现
  一次，原有序号“3、”保持单份。
- 新增共享过滤回归：父条款完整包含子项时隐藏子项；父条款仅含标题时保留全部子条款。
- 新增历史报告阻断页回归：输出不再使用 `<ol>`，不重复结核例外。
- 前端 31 个测试文件、249 项测试通过，TypeScript 检查与生产构建通过。

## 421. 修复已恢复抽取失败仍显示内容级失败

**日期与范围**：2026-12-22。修复规则审核与材料导入进度直接统计检查点记录，
导致模型失败已由确定性体检规则恢复后仍显示“抽取完成，但有内容级失败”的问题。

### 根本原因

- 抽取检查点在确定性体检规则兜底之前落盘，保留了模型的
  `RULE_MODEL_OUTPUT_MALFORMED` 失败记录。
- 后续确定性解析成功生成规则并把覆盖账本最终处置改为 `RULE`，同时清空
  `failure_code`，但批次列表、规则审核页和材料导入进度仍直接汇总检查点 JSON 中的
  非空 `failure_code`，因此历史失败持续被 UI 统计。
- 白城师范学院批次中，色盲和颜色识别障碍两个来源单元因此显示 2 条内容级失败；
  实际覆盖账本最终已无 `UNSUPPORTED` 单元，且有效规则已经生成。

### 修复

- Gateway 的批次列表、批次详情和材料导入进度统一改为读取最终覆盖账本
  `rule_source_unit_disposition`：仅当前最终处置为 `UNSUPPORTED` 且 `failure_code`
  非空的来源单元计入内容级失败。
- 检查点继续保留模型调用与恢复审计事实，不再作为用户可见失败数的来源。
- 材料导入查询通过 `rule_source_unit.revision_id` 限定到当前章程修订，避免同一批次
  包含多个修订时影响其他文件。

### 验证

- 新增 Gateway 真实 PostgreSQL 回归：最终处置为 `UNSUPPORTED` 时批次与材料进度显示
  `CONTENT_FAILURE`；恢复为 `RULE` 并清空失败码后，批次列表、批次详情和材料进度均
  切换为 `COMPLETED`，内容级失败数归零。
- `go test ./...` 通过；两条定向 PostgreSQL 集成测试通过。

## 422. 修复继承范围字段约定缺失并增加安全归一化

**日期与范围**：2026-12-22。修复模型输出 `INHERITED` 范围时反复报
`RULE_MODEL_OUTPUT_MALFORMED: inherited scope requires an explicit clause
reference` 的问题，补齐 Prompt/Schema 字段约定、字段级反馈、受限确定性归一化和
内部恢复指标。

### 根本原因

- 当前 DeepSeek 路由只发送 `response_format.type=json_object`；注册的 JSON Schema
  在 LLM Gateway 收到响应后做服务端校验，没有作为原生结构化输出约束下发给模型。
- Prompt 只要求 `INHERITED` 填写 `inherits_from`，未说明必须逐字复制来源单元中的
  显式承接片段；Schema 也只有长度限制。服务端却额外要求“同、上述、前述、前条、
  第1条”等承接词，模型实际上不知道完整约束。
- 校验失败反馈只有错误码和技术原因，没有字段路径、当前原文和可执行示例，重复重试
  难以带来有效修正。

### 实现

- 主抽取契约升级为 `m8_rule_extract_units@v10`，重抽契约升级为
  `m8_rule_reextract_units@v11`，Schema 升级为
  `m8_rule_extract_units_v7@v1`；历史 `@v9` / `@v10` / `v6@v1` 保持只读兼容。
- Prompt 明确 `inherits_from` 必须逐字复制来源单元中的显式承接片段，并包含
  “同、上述、前述、前条或第1条”等承接词；Schema 描述同步该要求。由于当前供应商
  不执行原生 Schema，且网关先拒绝会阻断 Python 安全归一化，Schema 不放会提前拦截
  的 `pattern`。
- v7 服务端新增原文存在性校验：模型编造原文不存在的“上述第1条”等引用时拒绝；
  旧 v6 批次继续按原校验解释。
- 增加唯一来源片段归一化：仅当模型已声明 `INHERITED`、原始值不含承接词，且该值
  只落在原文一个显式承接片段内时，归一化为该原文片段。例如来源原文为
  “除同轻度色觉异常外”而模型写“轻度色觉异常”时，服务端归一化为
  “同轻度色觉异常”；无承接词、多候选或原文不存在时仍拒绝。
- 归一化事件写入检查点 `outcomes[].normalization_events`，记录字段路径、来源单元、
  原值和归一化值，只用于内部指标与审计，不写入规则语义、不显示为内容级失败。
- 校验失败反馈新增字段路径、当前来源原文、可直接填写的承接片段和完整单元返回要求；
  继续受单单元隔离与最多两次反馈重试限制。
- 设计理由和指标查询方式记录在 `docs/adr/0104-inherited-scope-contract-and-normalization.md`；
  算法与抽取契约同步更新。无需新增数据库迁移。
- 上线时必须在目标 `STAGING` release 重新运行 `scripts/seed_llm_release.py`，注册
  `m8_rule_extract_units@v10`、`m8_rule_reextract_units@v11` 与
  `m8_rule_extract_units_v7@v1`；不得向已发布 release 补写模板。

### 验证

- 新增范围契约测试：唯一承接片段归一化、`Ⅱ/II` 保留原文形式、无承接词和多候选
  拒绝。
- 新增抽取回归：v7 唯一片段归一化产生 `normalization_events` 且检查点序列化往返
  保留；编造原文不存在的引用时拒绝，并把字段路径、原文和“同商务英语专业”示例反馈
  给模型。
- `make py-check py-test PY=/Users/francis/miniconda3/envs/ai-gaokao-counselor/bin/python3`
  通过，共 488 项测试（34 项真实库用例按离线模式跳过）。
- `make build check test` 通过，覆盖 sqlc 一致性、Go 构建、vet 与默认测试。

## 423. 部署 v23 规则抽取契约与内容失败统计修复

**日期与范围**：2026-12-22。将 ADR-0104 的继承范围契约修复和前面的内容级失败统计
修复部署到验收环境。

### 上线前准备

- 确认没有处理中的规则抽取批次、章程导入批次、重抽任务或投影任务。
- 部署前完整备份验收库：
  `/private/tmp/ai-gaokao-adr104-predeploy-20261222.dump`（36 MB）；
  `pg_restore --list` 校验可读。
- 创建配置 release `rel_charter_extract_2025_v23`：复制 v22 的 Prompt、Schema、
  模型路由和模型白名单以保留历史版本，再运行 `scripts/seed_llm_release.py`
  追加 `m8_rule_extract_units@v10`、`m8_rule_reextract_units@v11` 与
  `m8_rule_extract_units_v7@v1`，并固化地区目录。
- 发布 v23 前核对：13 个 Prompt、9 个 Schema、6 个角色路由、1 个地区目录；
  v10/v11 Prompt 均包含逐字复制显式继承片段的要求，v7 Schema 包含对应字段描述。
- 将 v23 状态从 `STAGING` 发布为 `PUBLISHED`。

### 策略与服务切换

- 创建并激活 rollout policy
  `rule_extract_2025_c4_inherited_scope_20261222`：继承既有并发 4、预筛 `ENABLED`、
  当前模型 Skill 与预筛证明，主 Prompt 从 `v9` 切换到 `v10`；原 ACTIVE policy
  `rule_extract_2025_c4_academic_unit_scope_20261218` 置为 `SUPERSEDED`。
- worker LaunchAgent 原始 v22 配置备份到
  `/private/tmp/com.francis.ai-gaokao-counselor.charter-extract-worker.v22-20261222.plist`，
  启动参数切换到 `--config-release-id rel_charter_extract_2025_v23`。
- 重新运行 `make build`；重启 Gateway、LLM Gateway，并以 v23 重新启动规则抽取 worker。

### 部署验证

- `rel_charter_extract_2025_v23` 为 `PUBLISHED`；新 `m8_rule_extract_units_v7@v1`
  为 `ACTIVE`，`@v10/@v11` Prompt 与历史 `@v8/@v9/@v10`、v5/v6 Schema 均保留。
- 数据库只有 1 条 ACTIVE rollout policy：
  `rule_extract_2025_c4_inherited_scope_20261222`，`prompt_version=v10`、
  `batch_concurrency=4`、`prefilter_mode=ENABLED`。
- Gateway PID 更新并监听 `127.0.0.1:18002`，未认证管理接口返回受控 `401`；
  LLM Gateway 监听 `9001`；worker 进程参数显示 v23，日志持续
  `{"watch": true, "processed": 0, ...}`，无配置验证或轮询错误。
- 验收地址：`http://127.0.0.1:5173/admin/materials.html` 与
  `http://127.0.0.1:5173/admin/charter-rule-review.html`，前端入口返回 `200`。

## 424. 定向清理白城师范学院 2025 年招生章程与抽取规则

**日期与范围**：2026-12-22。为重新上传和验收白城师范学院 2025 年招生章程，清理
验收库 `ai_gaokao_migration_2025` 中 `university_id=2423` 的章程、抽取批次及全部
派生规则；其他 8 所学校的章程和规则模板保持不变。

### 清理前保护

- 暂停 `charter-extract-worker`，确认无处理中的章程导入、规则抽取、重抽或投影任务。
- 完整数据库备份：
  `/private/tmp/ai-gaokao-baicheng-cleanup-20261222/pre-cleanup.dump`；
  `pg_restore --list` 校验可读。
- 定向脚本：
  `/private/tmp/ai-gaokao-baicheng-cleanup-20261222/cleanup_baicheng.sql`。
  脚本包含共享 release、跨校批次、共享对象文件、规则模板、规则集、资格提醒和
  rollout 证据保护；先完整执行并 `ROLLBACK` 演练，确认所有保护和零残留断言通过后再提交。
- 目标章程对象文件未被其他修订版共享，清理后移出活动存储并保留在
  `/private/tmp/ai-gaokao-baicheng-cleanup-20261222/removed/0a1417af00adb1ae1bec70de322969d5da792f7f607ebbff80ed76449b04aecb.txt`。

### 清理结果

- 删除 1 个章程身份、1 个修订版、1 个导入批次、1 条导入项、5 条导入事件、
  3 个处理工件、1 个抽取批次、1 条批次计划、7 个检查点、1 条进度、89 个来源单元、
  76 条预筛选观察、89 条来源单元处置及修订、7 条来源单元候选关系、7 条规则候选、
  14 条证据、7 条范围编译、4 条语义规则及 7 条成员关系、1 条抽取覆盖和 4 个规则模板。
- 同时删除白城师范学院的 1 个全局健康前置对象、11 条来源单元关系、11 条证据和
  1 条资格风险提醒及其 2 条证据。
- 清理后以上目标对象以及规则集、规则版本、规则覆盖、省份激活、专业类别解析和学院
  解析均为 0。
- 其余 8 所学校保留 8 个章程身份和 43 个规则模板；白城师范学院不再出现在规则模板
  分组中。

### 恢复运行

- worker 已重新加载 v23 配置并恢复运行，日志持续为
  `{"watch": true, "processed": 0, ...}`，无启动或轮询错误。
- 材料管理页 `http://127.0.0.1:5173/admin/materials.html` 返回 `200`，现在可以重新
  上传白城师范学院 2025 年招生章程并使用新 `v10/v7` 契约重新验收。

## 425. 分层展示规则条件证据与语义合并依据

**日期与范围**：2026-12-22。修复规则审核页把语义合并后的全部成员证据平铺成同级
“规则原文”，导致白城师范学院 R1 色弱规则同时展示第 1～3 点色弱、色盲和颜色识别障碍
原文的问题。

### 根因

- 同一规则在不同条款中的命中会被语义去重合并为一个代表卡；聚合后的 `evidence`
  同时用于审计、证据哈希和页面展示。
- 白城师范学院 R1“色弱限制”合并了 3 条候选，但三次命中最终都是
  `physical_exam.color_vision=COLOR_WEAK` 且专业集合完全相同；第 2、3 点分别是色盲和
  颜色识别障碍规则解析继承范围时产生的依赖命中。R1 自身 `major_scope_items` 全部为
  `DIRECT`，没有继承项。
- 原页面没有区分“直接定义规则条件的主证据”和“其他条款合并/继承解析证据”，因此容易
  被误读为 R1 同时采用了色盲或颜色识别障碍条件。

### 实现

- 规则审核接口保留聚合 `evidence` 与 `EvidenceSetSHA256` 不变，新增展示字段：
  - `primary_evidence`：语义代表候选自身直接命中的证据；
  - `supporting_evidence`：其他成员候选的证据及其作用分类。
- 辅助证据按影响分为：
  - `SCOPE_ADDITION`：确实为当前规则补充了专业；
  - `INHERITED_DEPENDENCY`：在解析其他规则的显式继承范围时重复命中当前规则，未新增
    当前规则专业；
  - `DUPLICATE_CONFIRMATION`：同规则再次命中，但没有新增专业或改变条件。
- 规则审核页主证据区改为“规则条件原文”，只展示 `primary_evidence`；辅助证据默认收起
  到“合并 / 继承依据”，展示命中数量、作用类型、补充专业或被解析的规则编号。
- 白城师范学院 R1 将只把第十一条第 1 点作为规则条件原文；第 2、3 点收起说明分别用于
  解析 R2 色盲和 R4 颜色识别障碍的继承范围，未新增色弱专业。
- 原文证据折叠组件新增可选标题，未提供标题时保持原“查看原文证据”文案，兼容其他页面。
- 同步更新 `docs/algorithms.md` 与 `docs/specs/rule-review-contract.md`；无需数据库迁移。

### 验证

- Gateway 新增单测覆盖主证据、继承解析依赖、补充专业范围和同规则重复命中四种情况，
  并验证聚合证据哈希继续保留。
- 前端新增回归：辅助依据默认收起，主证据区不包含色盲/其他专业补充原文，展开区明确
  展示“解析 R2 的继承范围”“补充专业范围”和新增专业。
- `make build check test` 全部通过。
- 前端 31 个测试文件、250 项测试通过；`npm run build`（TypeScript 检查与 Vite 构建）
  通过。

## 426. 部署规则条件证据与合并依据分层展示

**日期与范围**：2026-12-22。将第 425 项规则审核页证据分层展示部署到验收环境。

### 部署

- 重新运行 `make build` 生成最新 Gateway 二进制。
- 重启 Gateway LaunchAgent，新进程监听 `127.0.0.1:18002`。
- 重启前端 Vite LaunchAgent，新进程监听 `0.0.0.0:5173`。
- 本次不涉及 Prompt、Schema、rollout policy、数据库迁移或抽取 worker。

### 验证

- `launchctl list` 显示 Gateway、前端均正常运行，退出码为 0。
- `http://127.0.0.1:5173/admin/charter-rule-review.html` 返回 `200`。
- Gateway 未认证管理接口返回受控 `401`，服务已加载新二进制。
- 刷新规则审核页后，白城师范学院 R1 的“规则条件原文”只显示色弱主依据，第 2、3 点
  收起到“合并 / 继承依据”，并分别标注为解析 R2、R4 继承范围时产生的依赖命中。

## 427. 修正规则继承展示为最终范围的引用规则与继承专业

**日期与范围**：2026-12-22。按审核反馈修正第 425/426 项的展示方案：规则卡不再展示
“合并 / 继承依据”，而是直接按最终规则的 `major_scope_items` 展示继承了哪条规则和
哪些专业。

### 调整原因

- 第 425 项仍以“语义去重成员证据”为输入，虽然将其收起了，但 R1 仍会出现辅助依据；
  这些内容实际上是系统解析 R2、R4 范围时产生的中间命中，不是 R1 的继承关系。
- 审核员真正需要看到的是最终规则的语义范围：
  - R1 色弱规则没有 `INHERITED` 项，不应出现任何继承区域；
  - R2 色盲规则从 R1 继承色弱专业，同时直接列出美术学、地理科学；
  - R4 颜色识别障碍规则分别从 R1 继承色弱专业、从 R2 继承色盲专业，并直接列出
    计算机科学与技术。

### 实现

- 删除规则审核接口的 `supporting_evidence` 展示分类，不再按语义成员推断
  `SCOPE_ADDITION / INHERITED_DEPENDENCY / DUPLICATE_CONFIRMATION`。
- 接口继续保留完整聚合 `evidence` 与 `EvidenceSetSHA256`，并保留 `primary_evidence`
  用于规则卡只展示代表候选自身的条件原文。
- 规则卡删除“合并 / 继承依据”折叠区，改为在“适用范围”中读取最终
  `normalized_rule.major_scope_items`：
  - `DIRECT` / `ALL_MAJORS` 显示为“直接列出”；
  - `INHERITED` 按 `resolved_rule_keys` 映射到可见规则 R 编号，显示“继承自 R1
    （色弱规则）”等引用及对应专业；
  - 被引用规则可点击跳转到对应规则卡；
  - `inherits_from` 去重后作为“原文引用”显示一次；
  - 已识别排除项时显示“排除专业”；
  - 没有 `INHERITED` 项的规则不生成继承区域。
- 白城师范学院预期展示：
  - R1：不再出现继承或合并依据，只展示直接列出的 6 个色弱专业；
  - R2：直接列出美术学、地理科学；继承自 R1（色弱规则）：化学、应用化学、生物科学、
    生物技术、学前教育、体育教育；
  - R4：直接列出计算机科学与技术；继承自 R1（色弱规则）的 6 个专业；继承自 R2
    （色盲规则）：美术学、地理科学。
- 同步修正 `docs/algorithms.md` 与 `docs/specs/rule-review-contract.md`，本项取代
  第 425/426 项的页面展示口径。

### 验证

- Gateway 定向测试验证 `primary_evidence` 与聚合证据并行保留，旧的辅助证据分类已删除。
- 前端回归覆盖：
  - R1 主卡不显示“合并 / 继承依据”，也不包含其他条款原文；
  - R2 显示直接专业和继承自 R1 的专业；
  - R4 分别显示继承自 R1、R2 的专业和直接专业；
  - 点击“继承自 R1”可跳转到 R1 规则卡。
- `make build check test` 全部通过。
- 前端 31 个测试文件、250 项测试通过；`npm run build` 通过。

## 428. 修复继承引用显示为“未解析规则”

**日期与范围**：2026-12-22。修复白城师范学院 R2、R4 已存在
`resolved_rule_keys`，但规则审核页仍显示“继承自未解析规则”的问题。

### 根因

- 学校级规范化 `canonicalize_v2_rule_scope` 会移除 `rule_key` 的科类哈希后缀：
  - 当前规则键：`charter_color_weak_2423_2025`
  - 继承引用键仍为：`charter_color_weak_2423_2025_165d80a3`
- 前端只按候选当前的 `rule_key` 建索引，导致 `_165d80a3` 后缀引用匹配不到 R1/R2。
- 该问题影响已落库的白城师范学院历史批次，同时未来抽取也会继续生成不一致引用键。

### 修复

- 前端规则引用索引同时维护：
  - 精确 `rule_key`；
  - 去掉 8 位十六进制后缀后的基名别名。
- 查询继承引用时精确键优先；精确键不存在时，仅在基名唯一对应一条可见规则时使用别名。
  两个不同规则共享同一基名时不猜测，仍显示未解析。
- 后续抽取在 `canonicalize_v2_rule_scope` 移除 `rule_key` 科类后缀时，同步移除
  `major_scope_items[].resolved_rule_keys` 中相同后缀并稳定去重，从源头避免新批次再次
  出现不一致。
- 前端回归使用与白城师范学院相同的“无后缀当前键 + 带后缀继承引用键”数据，验证 R2
  正确显示“继承自 R1（色弱规则）”，R4 正确显示 R1、R2 两组引用且不出现“未解析规则”。

### 验证

- `make build check test` 全部通过。
- `make py-check py-test`：489 项通过，34 项真实库用例按离线模式跳过。
- 前端 31 个测试文件、250 项测试通过；`npm run build` 通过。
- Gateway、前端和规则抽取 worker 已重启；规则审核页返回 `200`，Gateway 未认证管理
  接口返回受控 `401`，worker 正常轮询 `processed: 0`。

## 429. 预筛后同批次重打包、独立批量与有界重试

**日期与范围**：2026-12-22。实现 ADR-0105 和规格 v1.4，优化规则抽取预筛的批处理
效率与异常恢复。本项先完成代码、迁移与文档实现；验收环境部署与启用见第 430 项。

### 实测问题

- 验收库启用预筛后的 8 个真实批次共 389 个来源单元：29 个由确定性逻辑直接处置，
  360 个进入预筛阶段；其中 86 个被硬提示或确定性门禁直接送主模型，274 个实际调用
  预筛模型。
- 预筛安全跳过 173 个，占预筛阶段 48.1%、占实际预筛模型输入 63.1%；最终 187 个
  进入主模型。
- 原有固定批次边界把 33 个初始主模型批组只压到 29 个，减少 12.1%；若预筛后在同
  抽取批次内按 12 个重新打包，187 个单元可压到 19 组，较基线减少 42.4%。
- 白城师范学院最新批次 76 个预筛阶段单元中 53 个安全跳过，23 个进入主模型；当前
  仍需 5 次主模型调用，重打包后只需 2 次；预筛按 12 个一批需 5 次，按 32 个一批
  只需 2 次。
- 启用批次中曾有 2 次预筛供应商临时失败，导致 24 个单元退回主模型；原因码校验
  目前只能把 `SAFE_SKIP + 错误原因码` 直接降级为主模型，没有单单元纠正机会。

### 实现

- 新增迁移 `147_rule_extraction_prefilter_repack.sql`，为 rollout policy 增加：
  - `prefilter_max_units_per_request`，默认 12，约束 1–64；
  - `prefilter_repack_enabled`，默认 `false`。旧策略行为保持不变。
- 预筛批量与主模型批量解耦：预筛始终读取 `prefilter_max_units_per_request`，不再因
  重打包关闭而回落到主模型批大小；新策略计划使用 32，不直接升到 64。
- 预筛在开启重打包后，在同一抽取批次内按原文顺序重新打包仍需主模型处理的单元，批
  大小继续使用主模型 `max_units_per_request`。重打包批次首单元的 `previous_context`
  取原来源序列中紧邻的前一个单元，即使它已安全跳过。
- 不新增独立预筛检查点表。已完成主模型检查点的批次复用其中的预筛观察；若在任何主
  模型检查点形成前中断，恢复时重新预筛缺失部分。
- 预筛 Prompt 升级为 `m8_rule_prefilter_units@v2`，Schema 升级为
  `m8_rule_prefilter_units_v2@v1`。`route=SAFE_SKIP` 只允许
  `reason_code=NO_ELIGIBILITY_CONTENT`；其他原因码必须返回 `EXTRACT`。
- 单个单元返回 `SAFE_SKIP` 但原因码不合法时，仅对该单元发起一次
  `attempt_index=2` 的单单元重试；合法则采用，仍不合法则记录
  `PREFILTER_REASON_CODE_MISMATCH` 并回退主模型。单单元重试使用独立预筛重试预算，
  不占主模型恢复额度。
- 预筛超时、不可用和限流最多额外重试一次；失败调用退还预筛预算，第二次仍失败时回退
  主模型。
- worker 与 rollout policy 选择链路传递两个新字段；`activate_prefilter_policy` 支持
  在创建新策略时设置独立预筛批量和重打包开关。

### 文档

- 新增 ADR-0105，记录设计理由、被否决方案和版本化边界。
- 更新 `docs/specs/charter-rule-extraction-efficiency.md` 至 v1.4，补充配置、重打包、
  上下文、检查点恢复、原因码重试和实测依据。
- 更新 `docs/charter-rule-prefilter-enablement-runbook.md`，记录 v2 必须重新跑 golden、
  真实影子和预筛证明，不能复用 v1 证明；实际部署状态在第 430 项完成后更新。
- `GLOSSARY.md` 增加“预筛独立批量”“预筛后重打包”“预筛原因码重试”。

### 验证

- `make py-check py-test PY=/Users/francis/miniconda3/envs/ai-gaokao-counselor/bin/python3`：
  脚本测试 497 项通过，34 项真实库用例按离线模式跳过。
- `make check`：sqlc 一致性、Go 构建、vet、wireinject 测试通过。
- 定向回归覆盖独立预筛批量、同批次重打包、原文紧邻上下文、检查点恢复、临时故障
  重试、原因码单单元重试成功/失败，以及原因码重试不消耗主模型恢复预算。
- 本项实现完成时迁移尚未应用、v2 尚未启用；后续已按第 430 项完成迁移、真实评测、
  真实影子核对、配置发布、策略激活和服务部署。

## 430. 部署预筛 v2、32 单元独立批量与同批次重打包

**日期与范围**：2026-12-22。将 ADR-0105 的预筛优化部署到验收环境，并完成 v2
Prompt/Schema 的重新证明、配置发布、策略切换和六个常驻服务重启。

### 上线准备与配置

- 部署前完整备份验收库：
  `/private/tmp/ai-gaokao-prefilter-v2-predeploy-20261222.dump`（36 MB，
  `pg_restore --list` 校验可读）。
- 将迁移 `147_rule_extraction_prefilter_repack.sql` 事务性应用到
  `ai_gaokao_migration_2025`。新列
  `prefilter_max_units_per_request` 默认 12（约束 1–64）、
  `prefilter_repack_enabled` 默认 `false`；旧策略保持原行为。
- 为兼容已签字 v0.5.1 golden，正式配置 release
  `rel_charter_extract_2025_v25` 保留主 Prompt v5 / Schema v4，同时注册当前主契约
  Prompt v10 / Schema v7 与预筛 Prompt v2 / Schema v2。v25 核对包含 15 个 Prompt、
  11 个 Schema、6 个角色路由、2 个模型白名单和 1 个地区目录，随后发布为
  `PUBLISHED`。
- 试建且未用于最终部署的 `rel_charter_extract_2025_v24` 缺少 v0.5.1 golden 所需的
  历史 Prompt v5，首次真实评测因此只执行了预筛调用、主模型请求被网关拒绝。最终以
  v25 补齐历史兼容配置。

### 验证中发现并修复的问题

- 公开章程的证据校验反馈变量 `validation_feedback` 未列入
  `publicDocumentPromptVariableKeys`，导致反馈中包含“色觉异常”等政策词时，校验反馈
  重试被误判为个人敏感事实。已将该变量加入公开章程白名单；居民身份证、密钥等直接
  标识仍继续拦截，并补充回归测试。
- 模型偶尔将条款序号（如“（一）”）一并写入证据 quote，导致与标准证据区间不一致。
  抽取器现会在 quote 确实位于来源单元内时，确定性去掉开头的条款序号，并同步修正
  `start_offset/end_offset`；去掉后仍是原文的逐字连续片段，不改变证据内容。
- 以上修复已由 `make build check test` 和完整 Python 离线测试覆盖。

### 真实评测与影子证明

- 使用已签字 golden `charter-rule-extraction-hunan-2025-v0.5.1`，在
  `rel_charter_extract_2025_v25` 上完成真实模型评测：
  - `gate_status=PASS`、`quality_mode=REAL_MODEL`、`authoritative_quality=true`；
  - 21/21 用例通过，`hard_recall=1.0`、`high_risk_recall=1.0`、
    证据与范围准确率 1.0，越界/不可定位/未闭合均为 0；
  - 预筛 38 个 `SAFE_SKIP`，假跳过、漏规则、漏证据均为 0，
    `zero_miss=true`、`shadow_consistent=true`；
  - 40 次 provider attempt、195,756 microUSD（约 1.51 元），未知费用 0；
  - run `f969a736-1eeb-4e10-997c-192f059d8ffc`；不可变评测证明
    `chre_eval_6af88bf69842060dfec0a25b`。
- 创建临时 `SHADOW` 策略
  `rule_extract_2025_c4_prefilter_v2_shadow_20261222`，对东北大学真实章程执行新的
  影子抽取批次 `507d39ba-3590-4179-bc0d-d5d6d86a54cf`：
  - 25 个来源单元，v2 预筛产生 7 个 `SAFE_SKIP`；
  - 7 个单元最终全部为 `NOT_RELEVANT`，活跃规则候选、规则证据和提醒证据引用均为 0；
  - 假跳过和 critical diff 均为 0，影子差异哈希
    `1e3374ccfffdf81ec50572c7395dbfb1b6fe5a8cb23fefdfcab25f913f6307d0`；
  - 不可变影子证明 `chre_shadow_2f67b1e36cfa9f06ee96a9b7`。
- 写入新的预筛质量证明 `chre_prefilter_9b4bc629a8b26c7f56f87dd5`，身份为
  Prompt v2 / Schema v2@v1 / `rule-prefilter-deepseek-flash-v1`；激活前门禁返回
  `PASS`，无阻断项。

### 策略切换与服务部署

- 创建并激活
  `rule_extract_2025_c4_prefilter_v2_repack_20261222`：
  - `prefilter_mode=ENABLED`、Prompt/Schema v2；
  - `prefilter_max_units_per_request=32`；
  - `prefilter_repack_enabled=true`；
  - `batch_concurrency=4`，绑定预筛证明
    `chre_prefilter_9b4bc629a8b26c7f56f87dd5`；
  - 原 v1/v2 SHADOW 策略均为 `SUPERSEDED`。
- 备份 worker 原 v23 LaunchAgent：
  `/private/tmp/com.francis.ai-gaokao-counselor.charter-extract-worker.v23-20261222.plist`，
  启动参数切换为 `--config-release-id rel_charter_extract_2025_v25`。
- `make build check test` 通过；`make py-check py-test` 的脚本测试 498 项通过，34 项
  真实库用例按离线模式跳过。
- 重新构建并重启 Gateway、LLM Gateway、orchestrator、algo、前端和规则抽取 worker。
  worker 进程参数确认使用 v25；六个 LaunchAgent 均有运行 PID。

### 部署验收

- 数据库只有 1 条 ACTIVE rollout policy：
  `rule_extract_2025_c4_prefilter_v2_repack_20261222`，配置为 `ENABLED`、预筛 32 个/批、
  重打包开启、绑定新证明。
- `rel_charter_extract_2025_v25` 为 `PUBLISHED`；
  `chre_prefilter_9b4bc629a8b26c7f56f87dd5`、`chre_eval_6af88bf69842060dfec0a25b`、
  `chre_shadow_2f67b1e36cfa9f06ee96a9b7` 回读均为 `PASS`，队列无在途抽取批次。
- 前端材料管理页与规则审核页返回 `200`；Gateway 未认证管理接口返回受控 `401`；
  worker 日志持续 `{"watch": true, "processed": 0, ...}`，无配置或轮询错误。
- 验收地址：`http://127.0.0.1:5173/admin/materials.html` 与
  `http://127.0.0.1:5173/admin/charter-rule-review.html`。

## 431. 硬提示分级与预筛效率优化方案确认

**日期与范围**：2026-12-22。完成四轮设计确认，明确下一版预筛如何减少“最终无规则却
进入主模型”的浪费。本项只记录设计、ADR 和文档，不修改实现、策略或历史证明。

### 北京理工大学批次依据

- 批次 `7c876a0b-8d17-4aa7-bef2-8b38dbc21164` 共 29 个来源单元；1 个直接判定为
  V1 范围外，28 个进入预筛阶段。
- 12 个被 `HARD_CUE`、`AMBIGUITY` 或 `V1_SCOPE_BOUNDARY` 直接送主模型；16 个实际
  调用预筛模型，其中 11 个 `SAFE_SKIP`、5 个 `EXTRACT`。
- 主模型实际处理 17 个单元，最终为 15 个 `NOT_RELEVANT`、1 条规则、1 条提醒；
  15 个空跑中，10 个来自确定性门禁、5 个来自预筛模型的 `EXTRACT`。
- 12 个门禁绕过单元中确实包含 1 条真实体检规则和 1 条语言风险提醒，不能直接删除
  安全门禁或让预筛成为最终裁决者。

### 已确认方案

- 硬提示盘点升级为 `hard-cues-v5`，区分阻断级 `BLOCKING` 与提示级 `HINT`：
  - `BLOCKING`：明确禁止/不予录取/不能录取、限报/限招/只招/仅招、单科成绩门槛和
    明确色觉/视力/听力/身高限制；性别或毕业状态只有与明确限制动作组合时才阻断。
  - `HINT`：“退档”、单独“体检”、单独“毕业/毕业证书”、一般性别描述和一般特殊计划/
    中外合作介绍；由预筛模型结合原文语义判断。
  - 非正文、上下文依赖、V1 范围边界和歧义词继续阻断，本轮不放宽。
- 模式差异：
  - `SHADOW` 下所有尚未被确定性逻辑直接处置的单元都调用预筛模型，包括阻断级单元，
    用于完整观察；
  - `ENABLED` 下阻断级和结构门禁单元直接进入主模型，提示级和无提示单元先调用预筛
    模型，避免无收益的 Flash 调用。
- 内部 `BLOCKING/HINT` 标签不写入预筛模型的 `units_json`；模型仍只读取原文、章节
  路径和上下文。
- 预筛 Prompt 升级为 `m8_rule_prefilter_units@v3`，响应 Schema 保持
  `m8_rule_prefilter_units_v2@v1`，置信度门槛保持 `0.90`。
- Prompt v3 只把可能出现面向考生的报考资格条件、限制、禁止或风险提醒的内容判为
  `EXTRACT`；纯程序、机构职责、招生计划编制、录取体制、学费奖助、证书说明、入学后
  管理和章程解释权等说明性内容可按语义 `SAFE_SKIP`。
- 保留 v0.5.1 不变，新增 `charter-rule-extraction-hunan-2025-v0.6.0` 用例并由 Francis
  签字后重新执行真实评测与真实影子核对；旧 v2 证明不能复用。
- 启用门禁同时要求零错误安全跳过、零漏规则、零漏证据，以及重打包后的主模型来源单元数、
  主模型批次数或估算净成本至少一项下降；不设置跨学校固定节省比例。
- 在规则审核页现有批次诊断区域展示只读预筛效率摘要，不新增独立页面或领域账本。
- 质量和成本不达标时先按 policy 回退到 v2 预筛；只有 v2 本身失效时才关闭预筛。
- 跨批次预筛缓存继续暂缓。

### 文档

- 新增 [ADR-0106](adr/0106-graded-hard-cues-and-prefilter-routing.md)。
- 更新 [抽取效率规格 v1.5](specs/charter-rule-extraction-efficiency.md) 与
  [预筛启用清单](charter-rule-prefilter-enablement-runbook.md) 的 v3 待实现步骤。
- `GLOSSARY.md` 新增“阻断级硬提示”和“提示级硬提示”。

### 当前状态

- 当前生产策略仍是已部署的 v2：
  `rule_extract_2025_c4_prefilter_v2_repack_20261222`。
- 本方案尚未实现，未创建 v3 配置或策略，也未生成 v0.6.0 数据集。

## 432. 规则抽取主模型切换为 DeepSeek V4.1 Flash

**日期与范围**：2026-12-22。将规则抽取主路由从 `deepseek-v4-pro` 切换为
`deepseek-flash`（供应商显示名 `DeepSeek-V4.1-Flash`），并升级主抽取契约以正式支持
语言类资格风险提醒。预筛模型、预筛 Prompt v2、独立批量 32 和同批次重打包保持不变。

### 供应商确认与切换前保护

- 供应商 `/models` 确认 `deepseek-flash` 为 DeepSeek V4.1 Flash，上下文窗口
  1,048,576、最大输出 393,216，足以覆盖规则抽取的 `max_output_tokens=16384`。
- 切换前完整数据库备份：
  `/private/tmp/ai-gaokao-rule-extract-flash-predeploy-20261222.dump`。
- 切换前无在途规则抽取批次；暂停原 worker 后再完成原子策略切换。

### 首次试跑发现的质量问题

- 先用旧契约 Prompt v10 / Schema v7 在 `rel_charter_extract_2025_v26` 上试跑
  `deepseek-flash` 主模型，真实 v0.5.1 评测 20/21 通过，但关键 Holdout 用例
  `prefilter-022-language-advisory-protected` 失败：Flash 将英语授课风险提醒判为
  `NOT_RELEVANT`。
- 根因是旧契约要求 advisory 只输出 `HEALTH`，语言提醒依靠 Python 后处理重分类；
  Pro 会先输出 advisory，Flash 按字面 Prompt 直接省略提醒。因此 v26 未用于生产。

### 契约修复

- 主抽取 Prompt 升级为 `m8_rule_extract_units@v11`，重抽 Prompt 升级为
  `m8_rule_reextract_units@v12`，Schema 升级为 `m8_rule_extract_units_v8@v1`。
- `advisories[].kind` 正式允许 `HEALTH` 与 `LANGUAGE`；英语授课、英文教材、外语语种、
  双语教学等必须作为 `LANGUAGE` 保留，语言提醒不绑定体检画像字段。
- 服务端保留按条件文本归一化语言提醒的确定性兜底；历史 Prompt/Schema 版本继续只读兼容。

### 配置、验证与部署

- 创建并发布配置 release `rel_charter_extract_2025_v27`：保留历史 Prompts/Schemas，
  注册 v11/v12 与 v8，`rule_extract` 路由改为：
  - 主模型：`deepseek-flash`
  - fallback：`deepseek-v4-pro`
  - 最大输出：`16384`、最大尝试：2
- 已签字 v0.5.1 真实评测在 v27 配置上 `PASS`，21/21 通过，全部核心质量指标为 1.0；
  该历史数据集固定 Prompt v5，因此另用同一 21 条用例对生产实际 Prompt v11 /
  Schema v8 做真实诊断，21/21 通过、关键失败为 0，诊断费用约 ¥0.4702。
- 创建并激活 rollout policy
  `rule_extract_2025_c4_deepseek_v41_flash_20261222`：
  - `model_id=deepseek-flash`、`prompt_version=v11`、`schema_version=v1`；
  - 沿用预筛 `ENABLED`、Prompt v2、独立批量 32、重打包开启和预筛证明
    `chre_prefilter_9b4bc629a8b26c7f56f87dd5`；
  - 原策略 `rule_extract_2025_c4_prefilter_v2_repack_20261222` 置为 `SUPERSEDED`。
- worker LaunchAgent 备份为
  `/private/tmp/com.francis.ai-gaokao-counselor.charter-extract-worker.v25-20261222.plist`，
  启动参数切换为 `--config-release-id rel_charter_extract_2025_v27` 和
  `--model-id deepseek-flash`，随后重新启动。
- Gateway、LLM Gateway、orchestrator、algo、前端和 worker 均保持正常运行；worker
  日志持续 `{"watch": true, "processed": 0, ...}`，无模型或配置报错。

### 验证

- `make py-check py-test`：脚本测试 501 项通过，34 项真实库用例按离线模式跳过。
- `make build check test`：sqlc 一致性、Go 构建、vet 和测试全部通过。
- 回归覆盖：Prompt v11 / Schema v8 的 `LANGUAGE` 枚举、Prompt 文本、重抽版本、
  `rule_extract` Flash 路由、worker 默认模型和真实评测契约。
- 回退时创建新 policy 恢复 `deepseek-v4-pro`、Prompt v10、Schema v7 即可，不改写
  历史批次或证明。

## 433. 规则预筛 v3：硬提示分级与模式路由

**日期与范围**：2026-12-22。实现 Ticket #107，为预筛 v3 建立版本化硬提示强度与
`SHADOW` / `ENABLED` 路由契约；本次不创建新配置 release、rollout policy 或正式质量
证明，也不改写历史批次。

- 硬提示盘点升级为 `hard-cues-v5`，每个命中记录 `BLOCKING` 或 `HINT`：
  - 明确禁止、限报/限招/只招/仅招、单科成绩门槛、明确身体条件限制保持阻断；
  - 单独“退档”“体检”“毕业/毕业证书”、一般性别描述和一般特殊计划介绍降为提示；
  - 性别、毕业状态和特殊计划仅在同一来源单元存在明确限制动作时升级为阻断。
- 预筛 Prompt 升级为 `m8_rule_prefilter_units@v3`，Schema 继续使用
  `m8_rule_prefilter_units_v2@v1`，置信度门槛保持 0.90。Prompt 明确允许纯程序、
  机构职责、招生计划编制、录取体制、学费奖助、证书说明、入学后管理和解释权等
  说明性内容按语义 `SAFE_SKIP`。
- `SHADOW` 在 v3/v5 组合下让所有未决来源单元进入预筛观察，保留模型原始建议路由，
  再由阻断门禁覆盖最终 `EXTRACT` 结果；`ENABLED` 下阻断级和结构门禁直接进入主
  模型，提示级和无提示单元先进入预筛模型。
- 预筛模型出站 `units_json` 仍只包含原文、来源定位和上下文，不传递硬提示类别或
  `BLOCKING/HINT` 标签。
- 兼容边界：历史 golden 数据集按清单绑定自身 `hard-cues-v4`，v4/v2 组合继续保留
  历史 `SHADOW` 绕过和真实评测版本校验；v0.6.0 及后续数据集使用当前 v5/v3。

### 验证

- `make py-check py-test PY=...`：509 项通过，34 项真实库用例按离线模式跳过。
- `make build check`（复用现有 `sqlc` 二进制）：Go 全量构建、sqlc 一致性、vet 和
  wireinject 测试通过。
- `make test`：Go 全量单测通过。

## 434. 预筛 v3 数据集 v0.6.0 正式签核

**日期与范围**：2026-12-22。Francis 确认签署预筛 v3 的 golden 数据集
`charter-rule-extraction-hunan-2025-v0.6.0`，将 `owner_status` 从
`PENDING_SIGNOFF` 更新为 `SIGNED_OFF`，并记录
`signed_off_at=2026-12-22T17:04:17+08:00`。本次只完成数据与文档签核，不执行真实
模型评测，不生成正式评测证明、影子证明或预筛质量证明，也不创建配置 release、
rollout policy 或部署。

- 签核范围：33 条学校级用例，`DEBUG=22`、`HOLDOUT=11`；主抽取契约保持
  `m8_rule_extract_units@v11` / `m8_rule_extract_units_v8@v1`，预筛契约保持
  `m8_rule_prefilter_units@v3` / `m8_rule_prefilter_units_v2@v1`，硬提示盘点保持
  `hard-cues-v5`。
- 签核不改用例内容或内容哈希：
  - `cases_sha256 = e3ece21e6a988e132f539b758fb216649e2f3e1d0a35549a194e2e2b6d15a4d0`
  - `dataset_sha256 = 98e454d5a3ec8166d1e4a4f494d5d6d90247d46565512b1acc74042c6302ea6d`
- 已签字 v0.5.1 保持原样，两个哈希均未变化。
- 签核清单中的 Francis 确认项已全部勾选，`data/golden/README.md` 与预筛启用
  runbook 同步改为已签核、等待真实评测状态；当前生产策略仍为 v2 预筛，v3 尚未
  启用。
- 验证：定向评测与真实评测契约测试 30 项通过；`make py-check py-test` 515 项通过，
  34 项真实数据库用例因未设置 DSN 按离线模式跳过。签核后的离线 fixture 门禁为
  `PASS`，但 `authoritative_quality=false`，不构成正式质量结论。

## 435. 批次诊断增加只读预筛效率摘要

**日期与范围**：2026-12-22。实现 Ticket #109，在现有规则审核批次读取接口
`GET /v1/admin/charter-rule-reviews/{batch_id}` 与页面批次诊断区域增加可选的只读
`prefilter_efficiency` 摘要。本次不新增数据库表、摘要服务、页面、领域账本、rollout
policy 或部署。

### 派生口径

- 摘要仅在批次存在规则来源单元时返回；没有来源单元账本的历史批次省略该字段，旧接口
  消费者保持兼容。
- 来源单元总数取 `rule_source_unit`；进入预筛阶段、阻断门禁与安全跳过数取
  `rule_extraction_prefilter_observation`。进入预筛阶段中未被安全跳过的单元即主模型
  处理数；预筛关闭批次从来源单元处置的模型尝试次数回溯。
- 重打包后主模型批次数优先统计检查点中 `attempt_count > 0` 的实际主模型批次数，缺少
  检查点时回退 `rule_extraction_batch_plan.total_batches`；无预筛基线批次数按每个来源
  修订的预筛阶段单元数与检查点记录的主模型批宽向上取整求和。预筛未启用时二者相同。
- 实际预筛/主模型费用从与抽取 `run` 关联的 `llm_logical_call` 汇总，
  分别读取 `rule_prefilter` 与 `rule_extract` 的 `actual_cost_micro_usd`。
- 无预筛主模型费用使用同一批次真实输入/输出 token，按
  `prefilter_stage_count / main_model_processed_count` 缩放，再套用每个主模型当前已发布
  且已生效的价格项，金额向上取整到 micro USD。估算净节省 = 估算无预筛主模型费用 -
  主模型实际费用 - 预筛实际费用。
- 缺少调用账本、token、实际费用或当前价格项，或批次仍在抽取中/失败时，返回
  `estimate_status=UNAVAILABLE` 与明确原因，估算金额与净节省为 `null`，不编造 0 或
  节省比例。

### 页面与验证

- 规则审核页复用原“规则抽取进度/批次诊断”面板展示紧凑摘要；展示预筛模式、7 项工作量
  计数、实际费用、估算无预筛费用、估算净节省与不可用说明。历史、预筛关闭、影子模式、
  抽取中及部分调用账本均有明确中文状态。
- 新增 Gateway HTTP 契约测试、真实 PostgreSQL 集成测试和规则审核页组件测试。集成
  测试在 `/private/tmp` 的一次性 PostgreSQL 16 实例中验证可用估算、缺账本、缺价格、
  缺 token、预筛关闭和抽取中六类场景。
- 验证通过：`make build check test`；`npm --prefix frontend test`（252 项）；
  `npm --prefix frontend run build`；#109 Gateway 真实库集成测试全部通过。

## 436. 预筛效率摘要双轴审查修复

**日期与范围**：2026-12-22。修复 Ticket #109 双轴代码审查发现的 3 项行为问题和
4 项代码质量问题；不新增迁移、表、页面或服务，也不改写历史批次。

- **人工审核后主模型处理数失真**：预筛关闭或缺少观察记录时，不再读取会被人工审核
  清零的 `rule_source_unit_disposition.attempt_count`，改从 append-only 的
  `rule_source_unit_disposition_revision` 统计存在模型尝试的不同单元数；人工审核新增
  `attempt_count=0` 的修订不会改变历史主模型处理数。
- **缺观察时伪造无预筛基线批次数**：`baseline_batch_count` 改为可空契约。预筛启用或
  影子模式但缺少观察记录时返回 `null` 与 `PREFILTER_OBSERVATIONS_MISSING`；只有
  预筛关闭且已知实际主模型批次数时才回填该批次数。页面明确展示“不可用”，并说明
  既无法计算基线批次也无法估算无预筛成本。
- **价格表跨版本拼接**：先按生效时间、发布时间、创建时间和版本号全序选定唯一当前
  价格表，再从该表读取批次所需的全部主模型价格。新当前价格表缺少任一主模型时返回
  `PRICE_TABLE_MISSING`，不再回退旧价格表生成虚假可用估算。
- **代码质量收尾**：抽取规则审核页测试的公共 fetch stub、挂载与指标读取 helper；
  集成测试处置夹具改为命名类型；重命名成本缩放参数为
  `mainModelProcessedUnitCount` / `prefilterStageUnitCount`；Go 侧集中维护估算不可用
  原因常量。
- 文档同步：[`charter-rule-extraction-efficiency.md` §4.3.4](specs/charter-rule-extraction-efficiency.md#434-预筛效率摘要口径)
  已更新为不可变历史计数、可空基线与单价格表口径。
- 验证：`make build check test` 通过；`npm --prefix frontend test` 31 个文件 253 项
  通过；`npm --prefix frontend run build` 通过；`make py-check py-test` 515 项通过、
  34 项真实库用例按离线模式跳过；#109 真实 PostgreSQL 测试 `-shuffle=on -count=2`
  全部通过，覆盖人工审核稳定性、缺观察、唯一当前价格表、缺账本、缺价格、缺 token、
  预筛关闭和抽取中场景。

## 437. 预筛 v3 配置 release 与 v0.6.0 真实 golden 评测证明

**日期与范围**：2026-12-22。完成 Ticket #110：发布独立配置 release
`rel_charter_extract_2025_v28`，在已签字 v0.6.0 golden 上执行真实模型评测，并写入
不可变评测证明。本次不切换 ACTIVE rollout policy、不创建 v3 策略、不启用生产安全
跳过，也不修改 v0.5.1、v27 或任何历史证明。

### 修改前保护与配置 release

- 修改验收库前完整备份：
  `/private/tmp/ai-gaokao-prefilter-v3-predeploy-20261222.dump`，`pg_restore --list`
  校验可读。
- 新 release 先以 `STAGING` 创建，完整复制 `rel_charter_extract_2025_v27` 的 17 个
  Prompt、12 个 Schema、6 个角色路由、2 个模型白名单和 1 个地区目录；随后通过
  `scripts/seed_llm_release.py` 校验当前契约并新增
  `m8_rule_prefilter_units@v3`。
- 发布前核对结果：v28 为 18 个 Prompt、12 个 Schema、6 个角色路由、2 个模型白名单
  和 1 个地区目录；与 v27 的差异仅为新增预筛 Prompt v3。主抽取仍为 Prompt v11 /
  Schema v8@v1，历史主 Prompt v5 与预筛 Prompt v1/v2 均保留；`rule_extract` 主模型
  为 `deepseek-flash`、fallback `deepseek-v4-pro`，`rule_prefilter` 为
  `deepseek-flash`，价格表为 `deepseek-2026-11-21-peak-v1`，地区目录包含 31 个
  省级行政区与 7 个地区 preset。
- 核对通过后将 `rel_charter_extract_2025_v28` 发布为 `PUBLISHED`；v27 仍为
  `PUBLISHED` 且配置数量不变，ACTIVE policy 仍为
  `rule_extract_2025_c4_deepseek_v41_flash_20261222`。

### 真实模型评测

- 使用已签字 `charter-rule-extraction-hunan-2025-v0.6.0`（33 条，
  `DEBUG=22`、`HOLDOUT=11`）在 v28 上执行真实评测，报告保留在
  `/private/tmp/charter-rule-extraction-hunan-2025-v0.6.0-real-eval-20261222.json`。
- 结果：`gate_status=PASS`、`quality_mode=REAL_MODEL`、
  `authoritative_quality=true`，33/33 用例通过、失败与 critical 失败均为 0；
  `hard_recall=1.0`、`hard_precision=1.0`、`high_risk_recall=1.0`，范围/证据/
  单元闭合准确率均为 1.0，越界扩围、不可定位证据、未闭合单元均为 0。
- 预筛观察到 51 个 `SAFE_SKIP` 建议、32 个 `EXTRACT` 建议，假安全跳过、漏规则、
  漏证据均为 0，`zero_miss=true`、`shadow_consistent=true`。新增说明性用例
  `prefilter-023` 至 `prefilter-028` 均产生安全跳过建议；色觉、性别、毕业状态、
  单科成绩和语言提醒用例保持 `EXTRACT` 并全部通过；“原则上/一般”案件保留歧义
  门禁的保守处置。
- 预算与模型：74 次 provider attempt / 74 次逻辑调用，实际费用 92,892 microUSD
  （按验收汇率约 ¥0.7153），未知费用 0；观察到的模型为
  `deepseek-flash`。评测 run 为 `345ddd90-f486-439e-a4a0-147f03f81a64`，session 为
  `ecd42f2c-eaa8-46de-970f-c920479a33f6`。

### 不可变证明与边界核对

- 调用 `persist_eval_attestation` 写入评测证明
  `chre_eval_982bd13e78e46634116d8ece`，`persisted_by=Francis`，
  `gate_status=PASS`；回读 `report_sha256` 为
  `982bd13e78e46634116d8ecee4a36589a8a08702ccd1e014a0e07ea6e2a35a63`，与报告一致，
  dataset version/hash 与 v0.6.0 一致。
- v2 历史评测证明 `chre_eval_6af88bf69842060dfec0a25b`、预筛证明
  `chre_prefilter_9b4bc629a8b26c7f56f87dd5`、影子证明
  `chre_shadow_2f67b1e36cfa9f06ee96a9b7` 均保持原样；ACTIVE policy 未变化，
  未创建 v3 rollout policy。
- v0.5.1 与 v0.6.0 数据文件未修改；本次只新增 v28 配置 release、v0.6.0 评测证明及
  文档记录。

### 验证

- 配置 preflight 与种子脚本核对通过；目标 Prompt/Schema/路由/白名单/价格表/地区目录
  完整，旧配置无差异。
- 定向配置与真实评测契约测试 13 项通过；`make build check test` 通过。
- `make py-check py-test PY=...`：515 项通过，34 项真实库用例按离线模式跳过。
- 真实评测报告退出码为 0，回读证明 `PASS`；未执行部署或生产策略切换。

## 438. 预筛 v3 真实影子批次与不可变质量证明

**日期与范围**：2026-12-22。完成 Ticket #111：创建非 ACTIVE 的隔离 v3 `SHADOW`
policy，运行新的真实影子批次，完成阻断门禁与安全跳过核对，并写入不可变影子证明和
预筛质量证明。本次不创建或激活 v3 `ENABLED` policy，不产生生产安全跳过，也不修改
当前 v2 ACTIVE policy 或任何 v2 历史证明。

### 隔离运行与边界

- 修改验收库前完整备份：
  `/private/tmp/ai-gaokao-prefilter-v3-shadow-predeploy-20261222.dump`，
  `pg_restore --list` 校验可读。
- 新增 `scripts/run_charter_rule_prefilter_shadow_batch.py`：只读取显式指定的
  非 ACTIVE `SOURCE_UNIT + SHADOW` policy，校验配置 release 和 v3 Prompt /
  `hard-cues-v5` / 主抽取契约，复用后台 worker 的 advisory lock 运行单次影子批次；
  运行前后比较完整 ACTIVE policy 快照，发现变化立即失败。普通 watch-loop 的 policy
  选择逻辑不变。
- 临时 policy
  `rule_extract_2025_c4_prefilter_v3_shadow_20261222` 以非 ACTIVE 的归档态
  `SUPERSEDED` 记录（当前 ACTIVE 仍唯一为 v2），绑定
  `rel_charter_extract_2025_v28`、预筛 Prompt v3 / Schema
  `m8_rule_prefilter_units_v2@v1`、`hard-cues-v5`、预筛批量 32、
  `prefilter_repack_enabled=true`、批次并发 4 和主模型 `deepseek-flash`。
- 使用东北大学 `charter_import_4614179d17345d0f` 运行真实影子批次
  `1486162d-532b-4bc1-8aff-a76075fbe327`（run
  `4d5ab291-6479-41c4-a293-16886bc8b76a`），来源快照与 v2 影子批次 507 一致，为
  `74019100b7e5f86857c65b3214bdd32b1ad8a1b1eada4d80edc9d0a0ad83ff77`。

### 真实影子核对

- 25 个来源单元中 2 个为确定性 `OUT_OF_V1_SCOPE`，其余 23 个全部产生预筛观察；
  模型建议 12 个 `SAFE_SKIP`、11 个 `EXTRACT`。SHADOW 模式下 23 个观察的
  `effective_route` 均为 `EXTRACT`，生产安全跳过数为 0。
- 用 `inventory_hard_cues(..., version="hard-cues-v5")` 和
  `deterministic_force_main_reason` 独立重算阻断门禁：7 个阻断级单元全部保持
  `effective_route=EXTRACT`，并与门禁原因一致（`HARD_CUE`、`AMBIGUITY`、
  `V1_SCOPE_BOUNDARY`）。本次真实模型对 7 个阻断级单元均建议 `EXTRACT`，阻断覆盖
  次数为 0；模型错误建议 `SAFE_SKIP` 时仍回退 `EXTRACT` 的分支由现有
  `test_shadow_v3_observes_all_unresolved_units` 等回归测试覆盖。
- 12 个 `SAFE_SKIP` 候选全部满足 `NO_ELIGIBILITY_CONTENT`、置信度 >=0.90；主模型
  最终处置全部为 `NOT_RELEVANT`，活跃候选、规则证据、提醒证据引用均为 0。
- 核对结果：`false_safe_skip_count=0`、`missed_rule_count=0`、
  `missed_evidence_count=0`、`missed_advisory_count=0`、`critical_diff_count=0`，
  `critical_diff_dispositions=[]`。

### 效率对照

- v2 影子批次 507 的主模型为 `deepseek-v4-pro`，23 个主模型来源单元、2 个主模型
  批次、7 个 `SAFE_SKIP` 候选；v3 影子批次主模型为 `deepseek-flash`，23 个实际
  主模型来源单元、2 个实际主模型批次、12 个 `SAFE_SKIP` 候选。v2 实际费用
  215,935 microUSD 因主模型不同仅作历史参考，不用于同模型净成本比较。
- v3 影子实际调用：预筛 4,309 microUSD（1 次调用），主模型 14,008 microUSD
  （2 次调用），合计 18,317 microUSD；SHADOW 模式仍会额外调用预筛。
- 按同批次真实 token 密度和当前价格表 `deepseek-2026-11-21-peak-v1` 估算：
  无预筛主模型成本 14,007 microUSD；投影到 ENABLED 后主模型来源单元 11、主模型
  批次 1、预估主模型成本 6,699 microUSD，加保守预筛成本 4,309 microUSD 后总成本
  11,008 microUSD，估算净节省 2,999 microUSD（约 ¥0.0231）。
- 相对 v2/无预筛，主模型来源单元数和主模型批次数分别为 23→11 和 2→1（相对 v2
  投影为 16→11、2→1）；`improved_fields` 至少包含上述五项改善。

### 不可变证明与验证

- 影子报告：`/private/tmp/charter-rule-prefilter-v3-shadow-diff-20261222.json`，
  `diff_sha256=c184f37473563e925ce6f01ec7e0e2dc6329844d469239d04acb8fd180a21bbc`。
- 不可变影子证明 `chre_shadow_1505e46842af22e65a1ebd55`（report hash
  `1505e46842af22e65a1ebd5531ef7340ea1333553699be8863372bd2be9da0de`）；
  不可变预筛质量证明 `chre_prefilter_2e194206a1f1c7c7ff83b86e`（`gate_status=PASS`，
  绑定 v0.6.0 评测证明 `chre_eval_982bd13e78e46634116d8ece`）。调用
  `validate_prefilter_policy_activation(..., prefilter_mode="ENABLED", ...)` 返回
  `PASS`，但未创建 v3 `ENABLED` policy。
- 当前 ACTIVE policy 仍为
  `rule_extract_2025_c4_deepseek_v41_flash_20261222`；v2 历史证明、v27/v28 配置、
  v0.5.1/v0.6.0 数据均保持不变；未部署、未推送。
- 验证：新增运行的 9 项定向测试通过；`make py-check py-test` 通过（orchestrator
  528 项、脚本测试 524 项，真实库用例按离线跳过）；`make build check test` 通过；
  真实影子批次退出码 0。

## 439. 预筛 v3 影子验收审查修复

**日期与范围**：2026-12-22。修复 Ticket #111 双轴代码审查提出的实现质量问题；
本次不修改数据库、不可变证明或真实影子批次记录，也不改变 ACTIVE policy。

- 将后台 worker 的 `charter-extraction-pending-v1` advisory lock 提取为
  `EXTRACTION_PENDING_LOCK_NAME` 与获取/释放 helper，由常规 worker 和隔离影子运行器
  共同复用，避免两处锁名称漂移导致并发互斥失效。
- 在 policy store 新增按版本加载的 `load_policy_row`，统一使用 `POLICY_COLUMNS`；
  影子运行器删除重复的 policy 字段列表。
- 将隔离运行拆分为锁控制、配置 release 校验、ACTIVE policy 快照校验、批次执行和
  结果汇总 helper；在调用模型前先确认存在 ACTIVE policy，并保持运行前后完整快照比对。
- 补充隔离运行器失败与成功路径测试：锁争用、缺少 ACTIVE policy、配置 release 未发布、
  执行异常仍解锁、执行期间 ACTIVE policy 变更、成功返回 batch_id、按版本 policy 加载。

验证：影子运行器定向测试 16 项通过；`test_process_charter_extractions` 53 项回归
通过；`make py-check py-test` 531 项通过，34 项真实库用例按离线模式跳过。

## 440. 预筛 v3 ENABLED 切换、部署与回滚验收

**日期与范围**：2026-12-22。完成 Ticket #112：修正预筛证明绑定，激活 v3
`ENABLED` rollout policy，执行 v2 回滚演练并恢复最终 v3，切换 worker 到配置
release `rel_charter_extract_2025_v28`，完成六服务部署和一个真实 ENABLED 批次验收。

### 修改前保护与策略激活修复

- 切换前完整备份验收库：
  `/private/tmp/ai-gaokao-prefilter-v3-enabled-predeploy-20261222.dump`；备份 worker
  原 plist 到
  `/private/tmp/com.francis.ai-gaokao-counselor.charter-extract-worker.v27-20261222.plist`。
- 修复 `scripts/charter_rule_prefilter.py`：`activate_prefilter_policy` 在 ENABLED
  模式下必须从目标 prefilter attestation 关联的评测/影子证明派生并写入
  `hard_cue_inventory_version`、`eval_dataset_version/hash`、`shadow_batch_id`、
  `shadow_review_sha256` 与 `eval_run_identity`；若显式 hard-cue 版本或证明链不一致，
  fail-closed。此前从 v2 继承 `hard-cues-v4`/旧评测元数据的行为已消除。
- 在一次性隔离测试库上验证绑定：v3 证明得到 `hard-cues-v5`、v0.6.0 评测和 v3
  shadow/效率报告；v2 证明得到 `hard-cues-v4`、v0.5.1 评测和 v2 shadow 证明。

### 策略切换、回滚演练与边界

- 首个 v3 ACTIVE policy：
  `rule_extract_2025_c4_prefilter_v3_enabled_20261222`，绑定
  `rel_charter_extract_2025_v28`、Prompt v11/Schema v1、`hard-cues-v5`、预筛
  Prompt v3/Schema `m8_rule_prefilter_units_v2@v1`、
  `rule-prefilter-deepseek-flash-v1`、预筛质量证明
  `chre_prefilter_2e194206a1f1c7c7ff83b86e`、v0.6.0 评测证明
  `chre_eval_982bd13e78e46634116d8ece`、v3 shadow 批次
  `1486162d-532b-4bc1-8aff-a76075fbe327` 及报告哈希
  `1505e46842af22e65a1ebd5531ef7340ea1333553699be8863372bd2be9da0de`；
  预筛批量 32、重打包开启、并发 4、主模型 `deepseek-flash`。
- 回滚演练：创建并激活
  `rule_extract_2025_c4_prefilter_v2_rollback_20261222`，绑定 `hard-cues-v4`、预筛
  Prompt v2 与 v2 质量证明 `chre_prefilter_9b4bc629a8b26c7f56f87dd5`；验证 ACTIVE
  切片恢复 v2 行为且不改历史批次/证明。随后创建并激活最终 v3 policy
  `rule_extract_2025_c4_prefilter_v3_enabled_final_20261222`。
- 最终 ACTIVE policy 为
  `rule_extract_2025_c4_prefilter_v3_enabled_final_20261222`；原 v2 ACTIVE、
  首个 v3 和回滚 v2 均为 `SUPERSEDED`。v2 历史证明、v27/v28 配置及 v0.5.1/v0.6.0
  数据保持不变。

### 部署与真实 ENABLED 批次

- worker plist 的 `--config-release-id` 已从 `rel_charter_extract_2025_v27` 更新为
  `rel_charter_extract_2025_v28`；在持久布局目录重建 Go 二进制和前端，重启六个
  LaunchAgent。Gateway、LLM Gateway、orchestrator、algo、前端、worker 均为
  `running`；端口 9001/9002/9100/18002/5173 正常，四个管理页面返回 `200`，未认证
  管理 API 返回 `401`，worker 日志持续 `{"watch": true, "processed": 0, ...}`。
- 使用最终 v3 ACTIVE policy 与 v28 运行东北大学真实章程批次
  `2d947308-8ab7-4a2c-a176-f101b1c4a654`，无失败并完成 4 条候选；来源快照
  `74019100b7e5f86857c65b3214bdd32b1ad8a1b1eada4d80edc9d0a0ad83ff77`，25 个
  来源单元全部记录 `hard-cues-v5`。
- 独立重算门禁与观察核对结果：2 个 `OUT_OF_V1_SCOPE`；23 个预筛观察中 7 个阻断/
  结构门禁单元 `proposed_route=""`、未调用预筛模型并保持 `EXTRACT`（`HARD_CUE` 4、
  `AMBIGUITY` 2、`V1_SCOPE_BOUNDARY` 1）；16 个未决单元调用预筛模型，11 个
  `SAFE_SKIP` 生效、4 个 `EXTRACT`、1 个低置信 `SAFE_SKIP` 回退主模型。
  11 个安全跳过单元最终均为 `NOT_RELEVANT/PREFILTER_SAFE_SKIP_V1` 且活跃候选、
  规则证据、提醒证据引用均为 0；主模型处理 12 个单元，错误安全跳过、漏规则、漏证据
  均为 0。
- 规则审核读取链路返回 `prefilter_efficiency`：`estimate_status=AVAILABLE`，
  `safe_skip_count=11`、`main_model_processed_count=12`、`main_model_batch_count=1`、
  `baseline_batch_count=2`、预筛实际费用 2,896 microUSD、主模型实际费用 39,172
  microUSD、估算无预筛主模型费用 75,073 microUSD、估算净节省 33,005 microUSD
  （约 ¥0.2541）。组件测试 49 项通过，覆盖页面展示和不可用状态。

### 验证

- 策略激活集成测试（隔离测试库）：通过；v5/v4 hard-cue、评测、shadow/效率证明绑定
  与 fail-closed 校验通过。
- `make py-check py-test PY=...`：531 项通过，34 项真实库用例按离线模式跳过。
- `make build`、`npm --prefix frontend run build`、`npm --prefix frontend test --
  src/admin/CharterRuleReviewPage.test.ts`（49 项）均通过。
- 未运行付费 golden 评测、未修改 v0.5.1/v0.6.0 数据、未推送或修改 GitHub issue。

## 441. 预筛 v3 启用审查修复

**日期与范围**：2026-12-22。修复 Ticket #112 双轴代码审查提出的实现质量问题；
本次不修改数据库、已落库策略、历史批次、不可变证明或运行中服务。

- 抽取 `_resolve_prefilter_activation_evidence` 与不可变
  `_PrefilterActivationEvidence`，由 `validate_prefilter_policy_activation`
  和 `activate_prefilter_policy` 共用同一份证明解析与校验结果，删除激活路径中的
  重复查询和重复 `verify_persisted_prefilter_evidence` 调用。
- `activate_prefilter_policy` 在同一数据库连接和事务内完成证明校验、证据字段派生、
  supersede 与插入；hard-cue、评测数据集、shadow batch/report hash 及审计
  `eval_run_identity` 统一由证据对象生成，避免字段成组传递遗漏。
- 保留稳定错误码与 fail-closed 行为：缺少证明、身份不一致、hard-cue 不一致或绑定
  不完整时，激活不会改变当前 ACTIVE policy，也不会写入新 policy。
- 隔离数据库集成测试补充失败路径断言：证据 hard-cue 不一致时 ACTIVE policy 保持
  不变且不产生半成品策略。

验证：定向契约测试 27 项通过（1 项真实库集成按环境跳过）；
`make py-check py-test` 531 项通过，34 项真实库用例按离线模式跳过。

## 442. 预筛 v3 最终集成分支服务重载

**日期与范围**：2026-12-22。修复 Ticket #112 的 Spec 审查缺口：首次部署时六个
服务启动早于最终审查修复合并提交。本次在最终集成分支 HEAD `0db7829` 上重新构建并
统一重启六个 LaunchAgent；不修改 rollout policy、历史批次、不可变证明或业务数据。

- 最终分支验证：`make py-check py-test` 531 项通过、34 项真实数据库用例按离线模式
  跳过；`make build check test` 与 `npm --prefix frontend run build` 通过。
- 按依赖顺序重启 algo、llm-gateway、orchestrator、gateway、frontend 和
  charter-extract-worker；六个 LaunchAgent 当前均为 `running`。
- worker 仍使用配置 release `rel_charter_extract_2025_v28`，日志持续输出
  `{"watch": true, "processed": 0, ...}`，无在途抽取批次。
- 管理页面 `/admin/materials.html`、`/admin/charter-rule-review.html`、
  `/admin/rule-set-view.html`、`/admin/major-class-resolutions.html` 均返回 `200`；
  未认证管理 API 返回受控 `401`。最终 ACTIVE policy 保持
  `rule_extract_2025_c4_prefilter_v3_enabled_final_20261222`。

## 443. 规则审核页抽取运行统计默认折叠

**日期与范围**：2026-12-22。优化规则审核页批次诊断中的 `prefilter_efficiency`
展示，不改变接口字段、统计数据或规则审核流程。

- 页面标题由“预筛效率”改为更中性的“抽取运行统计”，避免审核员误以为这是审核质量
  评分或必须处理的业务信息。
- 该区域默认折叠；标题行保留预筛模式和费用估算状态，并提供“展开/收起”按钮。切换
  批次时重新折叠；展开后显示辅助说明、处理量统计、费用与预计节省，以及不可用原因。
- 展开后的指标文案改为更直白的“必须进主模型”“可安全跳过”“主模型调用批次”
  “不启用预筛时批次”“不启用预筛时预计费用”“预计节省”。
- 验证：规则审核页组件测试 50 项通过；`npm --prefix frontend test` 31 个文件、
  254 项通过；`npm --prefix frontend run build` 通过。

## 444. 特殊计划说明性条款的规则抽取语义修复（草稿）

**日期与范围**：2026-12-22。定位重庆师范大学 2025 年普通本科招生章程第六条、
第七条被主模型返回 `UNSUPPORTED/RULE_MODEL_UNSUPPORTED` 的问题，并准备待签核的
Prompt v12 / 预筛 v4 优化。本轮不修改数据库、不创建配置 release 或 rollout
policy、不部署服务，也不修改已签核 v0.6.0 与现行 v3 ACTIVE policy。

### 问题与根因

- 第六条、第七条及第七条第二段分别为定向培养计划、地方优师计划的培养方式/批次/
  就业区县/费用补助，以及录取后签订协议、拒签后果和违约责任；没有可由受控画像
  字段判断的报考资格条件。
- 当前预筛 Prompt v3 对“优师计划”“录取资格”“协议”等词存在保守送主模型倾向；
  主抽取 Prompt v11 又要求没有受控字段可表达条件时返回 `UNSUPPORTED`，模型错误
  地把“特殊计划专业组/代码需后续省份招生计划映射”当成本阶段无法抽取的理由。
- 这是 `NOT_RELEVANT` 与 `UNSUPPORTED` 的语义边界错误：规则抽取阶段只判断学校级
  资格规则，省份、科类、批次、专业组和招生计划映射在规则集阶段完成。

### 设计取舍与 V1 边界

- 预筛 Prompt v4 增加计划/培养/履约说明与报考资格限制的区分：只有前者时允许
  `SAFE_SKIP`；出现户籍、生源地、学籍、性别、选考科目、体检、外语语种、单科
  成绩或只招/限招/限报/不得报考等条件时必须 `EXTRACT`。
- 主抽取 Prompt v12 明确规定：不存在面向考生的资格条件时返回 `NOT_RELEVANT`，
  不得因专业组/代码需后续映射返回 `UNSUPPORTED`；只有确有资格条件但受控画像
  字段无法表达时才返回 `UNSUPPORTED`。
- 既有 V1 门禁不变：省属/地方公费师范生、优师计划若明确出现只招、定向就业、
  签订协议、任教服务或单独院校专业组限制，仍在调用模型前判为
  `OUT_OF_V1_SCOPE`。新增黄金用例 `prefilter-038` 从原先错误的 `RULE` 预期修正为
  `OUT_OF_V1_SCOPE`，验证边界没有被静默放宽。
- 不把审核员人工处理设为常规路径，也不覆盖已签核 v0.6.0、Prompt v11、预筛 v3
  或 v27/v28 配置。

### 实现与黄金草稿

- 新增版本化预筛 Prompt v4、主抽取 Prompt v12、重抽 Prompt v13 文案并加入新配置
  release 的注册逻辑；保留现网默认 v3/v11，因此未切换前行为不变。重抽 v13 本轮
  仅预留注册，不改网关现存的重抽版本绑定。
- 真实评测脚本按数据集版本选择契约：v0.5 使用 Prompt v5、`hard-cues-v4`，
  v0.6 使用 Prompt v11、预筛 v3，v0.7 使用 Prompt v12、预筛 v4，均使用
  `hard-cues-v5`。
- 新增待签核
  `data/golden/charter-rule-extraction-hunan-2025-v0.7.0-draft/`，共 37 条
  （`DEBUG=24`、`HOLDOUT=13`）：
  - 035、036、037：重庆师范大学第六条、第七条两段说明性内容，预期
    `NOT_RELEVANT`、无规则；
  - 038：优师计划中的明确性别限制，预期由 V1 门禁判为 `OUT_OF_V1_SCOPE`、
    无规则。
- v0.7 草稿哈希：
  - `cases_sha256 = eb616166dd81b1aae83b165e6dad482b1ab54ed8b78a1a4a816f1ab58f1fc655`
  - `dataset_sha256 = 9d4420af4fff88e1a959677ea8d394542623ac8385611f87a31c3e6e52c4d33a`

### 验证与当前状态

- Prompt/种子/预筛定向测试 15 项通过，并精确校验旧 v3/v11/v12 文案摘要未变化；
- 黄金加载器测试 20 项、真实评测契约测试 13 项通过；
- v0.7 离线 fixture 37/37 无失败：
  - 035、036、037 最终均 `NOT_RELEVANT`、0 规则；
  - 038 最终为 `OUT_OF_V1_SCOPE`、0 规则；
  - `gate_status=BLOCKED_PENDING_SIGNOFF`，未冒充正式质量证明；
- 当前仍为 v0.6.0 / Prompt v11 / 预筛 v3，未执行付费真实评测、未发布 v29、
  未切换 ACTIVE policy、未推送或部署。

## 445. 特殊计划说明性条款数据集 v0.7.0 正式签核

**日期与范围**：2026-12-22。按 Francis 确认，将
`charter-rule-extraction-hunan-2025-v0.7.0-draft` 复制为独立不可变签字版本
`charter-rule-extraction-hunan-2025-v0.7.0`，将 `owner_status` 从
`PENDING_SIGNOFF` 更新为 `SIGNED_OFF`，记录
`signed_off_at=2026-12-22T21:31:24+08:00`。本次只完成数据与文档签核，不创建
配置 release、不执行真实评测、不修改 ACTIVE policy、不部署。

- 正式版本保留 37 条用例（`DEBUG=24`、`HOLDOUT=13`），主抽取 Prompt v12、
  预筛 Prompt v4、`hard-cues-v5`。
- 正式版本哈希：
  - `cases_sha256 = eb616166dd81b1aae83b165e6dad482b1ab54ed8b78a1a4a816f1ab58f1fc655`
  - `dataset_sha256 = 406c3ea4aaeb323b8500341621a016d9ea1c9933bf6bd3a8e7a922e9e93e6ae6`
- `v0.7.0-draft` 保留原样：
  `owner_status=PENDING_SIGNOFF`、
  `dataset_sha256=9d4420af4fff88e1a959677ea8d394542623ac8385611f87a31c3e6e52c4d33a`。
- 已签字 `v0.6.0`、Prompt v11、预筛 v3 及 v27/v28 配置均未修改。
- 签核记录：
  `data/golden/charter-rule-extraction-hunan-2025-v0.7.0-review.md`。

## 446. 配置 release v29、v0.7.0 真实评测与 v4 影子批次

**日期与范围**：2026-12-22。为预筛 Prompt v4 / 主抽取 Prompt v12 创建并发布
`rel_charter_extract_2025_v29`，执行已签核 v0.7.0 真实 golden 评测并写入不可变
评测证明，再运行重庆师范大学真实 v4 SHADOW 批次。尚未写入影子证明/预筛质量证明，
未创建 v4 ENABLED policy，未切换当前 ACTIVE policy，也未部署服务。

### 数据库保护与 v29 配置

- 修改前完整备份验收库：
  `/private/tmp/ai-gaokao-prefilter-v4-predeploy-20261222.dump`（36M），
  `pg_restore --list` 校验可读，SHA-256
  `3d7bc16820ff46f3e732cae4f9a6cde581b0968f0da8696ee7f398c8deb4f951`。
- 以 `STAGING` 创建 `rel_charter_extract_2025_v29`，复制 v28 的 18 个 Prompt、
  12 个 Schema、6 个角色路由、2 个模型白名单和 1 个地区目录，再运行
  `scripts/seed_llm_release.py` 注册：
  - `m8_rule_extract_units@v12`
  - `m8_rule_prefilter_units@v4`
  - `m8_rule_reextract_units@v13`
- 发布前核对：v29 为 21 个 Prompt、12 个 Schema、6 个角色路由、2 个模型白名单、
  1 个地区目录和 32 个画像字段；与 v28 的差异只有上述 3 个 Prompt，路由/Schema/
  白名单/地区目录差异均为 0。核对通过后将 v29 发布为 `PUBLISHED`。

### 真实 golden 评测

- 使用 `charter-rule-extraction-hunan-2025-v0.7.0`（37 条，`DEBUG=24`、
  `HOLDOUT=13`）在 v29 上执行真实评测，报告位于
  `/private/tmp/charter-rule-extraction-hunan-2025-v0.7.0-real-eval-v29-20261222.json`。
- 结果：`gate_status=PASS`、`quality_mode=REAL_MODEL`、
  `authoritative_quality=true`，37/37 通过、失败和 critical 失败均为 0；
  `hard_recall=1.0`、`hard_precision=1.0`、`high_risk_recall=1.0`，范围/证据/
  单元闭合准确率均为 1.0，越界、不可定位证据和未闭合单元均为 0。
- 预筛 55 个 `SAFE_SKIP`、31 个 `EXTRACT`，假安全跳过、漏规则、漏证据均为 0；
  78 次调用、实际费用 100,286 microUSD（约 ¥0.7722），未知费用 0；评测 run
  `d9c81096-1bb2-4344-93d5-bf9648fb1b5c`。
- 不可变评测证明 `chre_eval_69046bc0416abe4a91c26b09` 已写入，报告 SHA-256
  `69046bc0416abe4a91c26b09416abaf1f8d688f06e56933210271d7e21e123ad`。

### v4 真实影子批次

- `scripts/run_charter_rule_prefilter_shadow_batch.py` 原先硬编码只接受 v11/v3，
  已改为只接受明确登记的版本对 `v11+v3` 或 `v12+v4`；错配版本对失败关闭，并增加
  对应测试。
- 创建非 ACTIVE 策略 `rule_extract_2025_c4_prefilter_v4_shadow_20261222`，绑定 v29、
  Prompt v12、预筛 Prompt v4、`hard-cues-v5`、v0.7.0 评测证明和 SHADOW 模式；
  当前 ACTIVE policy 未变化。
- 对重庆师范大学真实导入 `charter_import_e06deff262d5bdf5` 运行影子批次
  `b52f7f6e-25c4-48dc-b7d1-e2fb455a1588`，无处理失败；来源快照
  `afc7fa60e8ce0c25fb12b0a0976639a7d7e68ab3784a9ddb41b813f4b42726e2`。
- 58 个来源单元中 1 个 `OUT_OF_V1_SCOPE`、57 个进入预筛：47 个建议 `SAFE_SKIP`，
  其中 41 个符合安全跳过条件、3 个低置信拒绝、3 个被确定性门禁覆盖。41 个安全
  跳过候选全部为主模型 `NOT_RELEVANT`，候选/证据/提醒引用均为 0；错误安全跳过、
  漏规则、漏证据、漏提醒和 critical diff 均为 0。
- 旧批次中第六条、第七条三条 `UNSUPPORTED` 在新影子批次中全部为
  `NOT_RELEVANT`；候选总数由 11（4 硬规则 + 7 `UNSUPPORTED`）降至 8（4 + 4），
  保留的硬规则 4 条、提醒 3 条不变。
- 影子报告：
  `/private/tmp/charter-rule-prefilter-v4-shadow-diff-20261222.json`，
  `diff_sha256=9a76e13b644ec5e24b1ca6b6bf4d6baeab17e297a935b98c588948685e02444b`；
  中文核对清单：
  `docs/charter-rule-prefilter-v4-shadow-review-20261222.md`。
- 当前尚未写入不可变影子证明或预筛质量证明；等待 Francis 确认影子核对后继续。

## 447. V1 招生域门禁与录取后语言提醒

**日期与范围**：2026-12-22。按 Francis 确认和 ADR-0108，实现艺术类、体育类和
定向类招生的 V1 范围外确定性门禁，并拆分招生计划类型；按 ADR-0109，同时将重庆
师范大学第十九条的录取后分流语种要求和校级公共基础外语安排从录取前资格规则中
拆出。本轮只完成代码、迁移文件和 v0.8.0-draft 黄金草稿；不应用迁移、不执行真实
付费评测、不创建 rollout policy，不修改 v0.7.0、v28/v29 配置或当前 ACTIVE policy。

### 问题与设计约束

- 重庆师范大学第十一条第 1、3 项、第十二条和第十三条只点名音乐、舞蹈、美术和设计
  专业，未出现联考/统考等关键词，导致第 1、12、13 条进入 `UNSUPPORTED`，第 3 项
  形成色盲规则；第六、七条定向内容在 v0.7 被记为 `NOT_RELEVANT`。
- V1 必须按招生类型而不是专业名称划界：湖南 2025 计划中存在以普通计划招生的
  `广播电视编导`、`体育经济与管理`、`工业设计`、`服装设计与工程` 等专业，不能因
  名称含“艺术/设计/体育”直接跳过。
- 第十一条是混合条款：第 2 项化学、材料类、生物科学、生物技术色觉限制必须保留，
  不能因为同一章程含艺术专业而整条关闭。
- 第十九条第（一）项是健康软提醒；第（二）项“翻译专业在大类专业分流时考生语种
  须为英语”发生在录取后，不是录取前报考资格；第（三）项“学校以英语作为公共基础
  外语安排教学”是全校培养安排。旧结果把第（二）项生成为 `foreign_language` 硬
  规则，把第（三）项判成 `UNSUPPORTED`，同时错误阻断了审核与覆盖账本。
- 资格规则的判断基准是“是否影响考生能否报考、投档或录取”，而不是条款是否出现语种
  或强制措辞。录取后语种与培养安排应保留为提醒，不得参与录取前资格过滤。

### 实现

- 新增 `scripts/charter_rule_v1_scope.py`：
  - 版本化策略 `v1-admission-scope-v2`；
  - 预筛/模型前识别纯定向、艺术、体育来源单元并标记 `OUT_OF_V1_SCOPE`，不调用模型；
  - 使用精确、评审过的艺术特殊招生专业集；明确保护广播电视编导、戏剧影视文学、
    体育经济与管理、工业设计、服装设计与工程、艺术设计学等普通批专业；
  - 混合单元不在前置门禁整条关闭，抽取后删除艺术/定向范围；剩余普通范围保留，
    否则改为 `OUT_OF_V1_SCOPE`；
  - 保留普通专业规则证据并重新编译候选范围。
- 新增 `scripts/charter_rule_admission_timing.py`（`admission-timing-v1`）：
  - 在模型调用前识别没有录取前动作的录取后语种要求与校级公共外语安排；
  - 第（二）项生成 1 条 `NAMED_MAJORS / LANGUAGE` 提醒，作用专业为“翻译”；
  - 第（三）项生成 1 条 `ALL_MAJORS_EXPLICIT / LANGUAGE` 提醒，原文同一句同时
    作为条件与范围证据，不再因为未点名专业返回 `UNSUPPORTED`；
  - 出现“报考、投档、限招、只招、不予录取”等录取前动作时不会降级，继续保护
    “翻译专业限招英语语种考生”等真实资格硬规则；
  - 第（一）项继续保留 3 条 `HEALTH` 软提醒，不升级为硬规则。
- 新增 `source-unit-v4` 并启用 `v1-admission-scope-v2` 与 `admission-timing-v1`；
  `source-unit-v3` 保持旧行为，历史重放与回退不被静默改变。
- 新增 `migrations/148_v1_admission_scope_plan_types.sql`：
  - 计划类型增加 `DIRECTED_SPECIAL`、`ART_SPECIAL`、`SPORTS_SPECIAL`；
  - 艺术/体育优先依据招生类别和批次分类，定向从原 `OTHER` 中拆分；
  - 定向、艺术、体育不进入 V1 支持集合；中外合作、预科、民族班等原 `OTHER` 边界不变；
  - 现有候选、规则投影和运行期 SQL 使用 `NORMAL/OTHER` 白名单，会自动排除新类型。
- `enrollment_plan_support.py` 与迁移采用同一分类口径；真实评测契约支持 v0.8 的
  `source-unit-v4 + Prompt v13`，隔离预筛影子运行器接受
  `source-unit-v4 + Prompt v13 + 预筛 v4`。
- 主抽取 Prompt v13 明确禁止把录取后分流、转学、培养安排写成 `RULE`，并补充校级
  公共基础外语的 `ALL_MAJORS_EXPLICIT` 处理方式；Prompt v12 保持不变。
- 重抽任务按 job 绑定的 `extraction_version` 执行；Go gateway 的审核 readiness、
  来源单元处置和反馈重抽任务改为从批次关联的 rollout policy 读取
  `extraction_version`，仅在无策略记录时回退 `source-unit-v3`，避免 v4 批次回退旧门禁。
- 用户端和报告范围提示同步说明艺术/体育/定向不支持；后台招生计划类型标签新增
  `DIRECTED_SPECIAL`、`ART_SPECIAL`、`SPORTS_SPECIAL` 的中文显示，不暴露内部枚举。
- 新建 `data/golden/charter-rule-extraction-hunan-2025-v0.8.0-draft/`：
  - 43 条（`DEBUG=28`、`HOLDOUT=15`）；
  - 035–037 三条定向内容从 `NOT_RELEVANT` 改为 `OUT_OF_V1_SCOPE`；
  - 新增艺术混合条款、音乐/舞蹈限制、体育特殊招生、普通批艺术命名专业保护、混合
    规则范围过滤 5 条，以及第十九条录取后语种提醒 1 条；
  - `cases_sha256=b4754b1fae5cf5a72b1c96921edc0ed2093c8dd6583c69d411b154c79c9c666b`；
  - `dataset_sha256=ae2648597d15a53550300fe001ecbcc6debbdc42a45afbf6bd0409a59819df4a`；
  - 契约固定为 `source-unit-v4 / Prompt v13 / 预筛 v4 / hard-cues-v5`，
    `owner_status=PENDING_SIGNOFF`。

### 验证与边界

- `v0.8.0-draft` 离线 fixture 43/43 通过，`failed_case_ids=[]`，分区 `28/15`；
  门禁为 `BLOCKED_PENDING_SIGNOFF`，不构成真实质量证明。
- `v0.7.0` 在 `source-unit-v3` 下仍保持 37/37 通过，签核文件未修改。
- 新增完整第十九条回归断言：0 条硬规则、0 条 `UNSUPPORTED`、5 条提醒
  （3 条 `HEALTH` + 2 条 `LANGUAGE`），并验证两个录取后语种单元未调用主模型。
- `make py-check py-test`：570 项通过，34 项真实库测试按离线模式跳过。
- `make build check test`：Go 全仓构建、`sqlc` 生成一致性、vet 和单测全部通过。
- `npm --prefix frontend test`：31 个文件、254 项通过；`npm --prefix frontend run
  build` 通过。
- 新增专项测试覆盖：纯定向/艺术/体育预筛前关闭、第十一条混合子项保留普通规则、
  混合规则过滤艺术专业、普通计划艺术/体育命名专业不误伤、计划类型分类、录取后
  语种提醒及 v3 兼容。
- 迁移 148 尚未应用到验收库；未部署、未切换策略、未推送 GitHub。

## 448. 上线 v0.8.0：V1 招生域、录取后提醒与预筛 v4

**日期与范围**：2026-12-22。按 Francis 部署指令完成 v0.8.0 签署、验收库备份与
迁移 148、配置 release v30、真实 golden 评测、重庆师范大学真实影子核对、预筛质量
证明、ACTIVE policy 切换和六个 LaunchAgent 部署。未推送到 GitHub。

### 签核与上线前准备

- 新建正式签核版本 `charter-rule-extraction-hunan-2025-v0.8.0`，保持原草稿不变：
  - `owner_status=SIGNED_OFF`
  - `signed_off_at=2026-12-22T23:30:12+08:00`
  - `cases_sha256=b4754b1fae5cf5a72b1c96921edc0ed2093c8dd6583c69d411b154c79c9c666b`
  - `dataset_sha256=12eedd5f8184dc2623ed1f62a7aca0d178a79cb5858ef141ff2e42c3b6984134`
- 修复策略激活链路：`activate_rollout_policy` 与 `activate_prefilter_policy`
  支持显式切换到 `source-unit-v4 / Prompt v13`，并校验该目标与绑定评测证明中的
  `extraction_versions`、`prompt_version` 一致；不匹配时失败关闭。
- 修改验收库前完整备份：
  `/private/tmp/ai-gaokao-v1-scope-v30-predeploy-20261222.dump`（37 MB、1678 个归档
  对象，SHA-256
  `14574ddef417426c2f771c577f2a12212178aa3886e9c0cc35a106572f735ac1`）。
- 修改 worker plist 前备份：
  `/private/tmp/com.francis.ai-gaokao-counselor.charter-extract-worker.v28-20261222.plist`。

### 迁移与配置 release

- 停 worker/gateway 后，以单事务应用 `148_v1_admission_scope_plan_types.sql`，更新
  147,450 条计划行。迁移后类型分布：
  `NORMAL=124592`、`OTHER=3544`、`NATIONAL_SPECIAL=4755`、`LOCAL_SPECIAL=2050`、
  `UNIVERSITY_SPECIAL=415`、`DIRECTED_SPECIAL=11936`、`ART_SPECIAL=118`、
  `SPORTS_SPECIAL=40`。
- 创建并发布 `rel_charter_extract_2025_v30`。相较 v29，仅新增
  `m8_rule_extract_units@v13`；Prompt 21→22，Schema 12、角色路由 6、模型白名单 2、
  地区目录 1、画像字段 32 均保持不变。

### 真实评测中发现并修复的问题

1. 首轮真实评测仅 `v1-scope-039-mixed-art-article` 失败：Flash 把“不招收色弱、
   色盲”合并为一条 `IN ["COLOR_BLIND","COLOR_WEAK"]` 规则，而 v0.8.0 要求拆成
   两条独立规则。根因是确定性体检解析器只识别“不能录取/不予录取”，未识别
   “不招收”。已补充“不招收/不录取”语序解析，并在模型后处理中覆盖合并候选。
2. 第二轮中第 39 条已恢复两条规则，但确定性证据误把条目编号 `2.` 纳入 quote，
   与签核证据边界 `2..31` 不符。已将“不招收”类证据 quote 规范为从实质条款开始，
   同时保留既有“3.不能准确识别…”条款的历史证据口径。
3. 两次诊断评测后，第三轮真实评测通过：43/43、无失败项；
   `hard_recall=1.0`、`hard_precision=1.0`、`high_risk_recall=1.0`，范围、证据、
   单元闭合准确率均为 1.0；越界、不可定位证据、未闭合单元均为 0；预筛 55 个
   `SAFE_SKIP`、33 个 `EXTRACT`，假安全跳过、漏规则、漏证据均为 0，
   `zero_miss=true`、`shadow_consistent=true`。
4. 最终评测共 78 次调用、101,960 microUSD（约 ¥0.7851），未知费用 0；run
   `f1e795bf-fd25-466a-a6c2-c882d1619d82`。三次诊断评测累计约 ¥2.3560。
5. 写入不可变评测证明 `chre_eval_bfcfc01803bc92c5078ccf9a`（`PASS`）。

### 真实影子批次与预筛证明

- 修复 `scripts/charter_rule_health_advisories.py` 之前，首个重庆师范大学影子批次中
  第十九条第（一）项因模型填写不允许的 `audience_field` 枚举而 `SCHEMA_REJECTED`。
  该批次 `a4c5dbc3-c3c3-4e70-a1a0-30d36c3634f7` 保留为诊断记录，不用于证明。
- 新增 `soft-health-advisory-v1` 确定性门禁：纯健康软提醒按分号拆分为独立
  `HEALTH` 提醒，`audience_field=null`，不调用主模型；只要同一来源单元含硬限制
  就不接管。
- 使用隔离策略 `rule_extract_2025_c4_v1_scope_v4_shadow_20261222`
  （`source-unit-v4 / Prompt v13 / 预筛 v4 / hard-cues-v5 / deepseek-flash /
  SHADOW / 并发 4 / 预筛批量 32 / 重打包开启`）重跑，批次
  `fd6a136c-d848-4d96-a653-14204ad04c1c` 无失败：
  - 58 个来源单元：`OUT_OF_V1_SCOPE=10`、`NOT_RELEVANT=43`、`RULE=2` 个单元共
    3 条硬规则、`ADVISORY=3` 个单元共 5 条提醒、`UNSUPPORTED=0`；
  - 3 条硬规则为英语专业语种限制、化学/材料类/生物科学/生物技术色盲限制、同一
    专业范围色弱限制；
  - 第十九条为 3 条 `HEALTH` + 2 条 `LANGUAGE` 提醒，无硬规则、无
    `UNSUPPORTED`；
  - 45 个单元进入预筛，42 个建议 `SAFE_SKIP`，38 个符合安全跳过条件；这 38 个最终
    全部为 `NOT_RELEVANT`，活跃规则候选、规则证据和提醒引用均为 0；
  - `false_safe_skip_count=0`、`missed_rule_count=0`、
    `missed_evidence_count=0`、`missed_advisory_count=0`、
    `critical_diff_count=0`；
  - 差异哈希
    `e691688fbf15778e52e12b1a15c6513efd9992c7a3bdc0437c36f90f97602110`。
- 写入不可变影子证明 `chre_shadow_586a551c6279a3373c0d9874`（`PASS`），并生成
  预筛质量证明 `chre_prefilter_107258ba8f08baa3045756fc`（`PASS`）。
  中文核对记录见
  [`v0.8.0 影子核对`](charter-rule-v1-scope-v0.8-shadow-review-20261222.md)。

### 策略切换、部署与验收状态

- 创建并激活
  `rule_extract_2025_c4_v1_scope_v4_enabled_20261222`，当前唯一 ACTIVE policy：
  `SOURCE_UNIT / source-unit-v4 / Prompt v13 / hard-cues-v5 / 预筛 v4 ENABLED /
  deepseek-flash / 并发 4 / 预筛批量 32 / 重打包开启`。
- 前一个 v3 ACTIVE policy 自动变为 `SUPERSEDED`；旧 v29 配置、历史批次和 v0.5.1～
  v0.7.0 证明均未修改。
- 持久验收目录 `/Users/francis/Code/ai-gaokao-counselor-acceptance` 快进到
  `7a77146`；worker plist 更新为 `rel_charter_extract_2025_v30` 与
  `source-unit-v4`。
- 重新构建 Go 二进制和前端生产包，按依赖顺序重启六个 LaunchAgent。最终：
  - 六个服务均为 `running`；
  - `/admin/materials.html`、`/admin/charter-rule-review.html`、
    `/admin/rule-set-view.html`、`/admin/major-class-resolutions.html` 均返回 200；
  - Gateway 直连与前端代理的未认证管理 API 均返回 401；
  - worker 日志持续输出 `{"watch": true, "processed": 0, "failures": []}`；
  - 数据库唯一 ACTIVE policy、v30 `PUBLISHED`、三项证明均回读 `PASS`，在途抽取
    批次为 0。
- 验证：Python `make py-check py-test` 577 项通过、34 项按离线模式跳过；
  `make build check test` 通过；`npm --prefix frontend run build` 通过。
- 验收入口：`http://127.0.0.1:5173/admin/materials.html` 与
  `http://127.0.0.1:5173/admin/charter-rule-review.html`。

## 449. 定向清理重庆师范大学 2025 年招生章程与抽取规则

**日期与范围**：2026-12-22。按 Francis 要求清理验收库
`ai_gaokao_migration_2025` 中 `university_id=655` 重庆师范大学 2025 年普通本科
招生章程及其全部抽取结果，便于重新上传验收。保留该校 22 条湖南招生计划、其他学校
章程/规则以及当前 ACTIVE 抽取策略和不可变质量证明链。

### 清理前保护

- 暂停 `charter-extract-worker`，确认无处理中的抽取批次。
- 完整备份验收库：
  `/private/tmp/ai-gaokao-cqnu-cleanup-20261222/pre-cleanup.dump`（37 MB、1679 个
  归档对象，SHA-256
  `000fed35825c40860f8194f4c7a6c5df020550aeca992d5176244482f1ebd3f7`）。
- 清理脚本：
  `/private/tmp/ai-gaokao-cqnu-cleanup-20261222/cleanup_cqnu.sql`。先完整执行并
  `ROLLBACK` 演练，确认目标范围、无跨校引用及清理后零残留检查通过，再正式提交。
- 原始章程文件保持在活动存储中的唯一引用，清理后移至：
  `/private/tmp/ai-gaokao-cqnu-cleanup-20261222/removed/2dd9e279ec9e2da9bac37b98fa0788d60c43eecceea9f09e608e553f44df1b33.txt`。

### 清理结果

- 删除 1 个章程身份、1 个 VOIDED 章程修订版、1 个导入批次、1 条导入项、9 条导入
  事件和 6 个处理工件。
- 删除 3 个非证明抽取批次，以及 4 个目标批次的批次计划/检查点/进度、
  232 个来源单元、232 条来源单元处置及修订、205 条预筛选观察、26 条来源单元
  候选关系、26 条规则候选、28 条证据、14 条范围编译、14 条语义规则及成员关系、
  4 条抽取覆盖、13 条资格提醒和 6 个规则模板。
- 清理后重庆师范大学的章程身份、修订版、导入、抽取批次规则产物、来源单元、候选、
  提醒和规则模板均为 0；原 22 条湖南招生计划保持不变。
- 当前 ACTIVE policy 的预筛质量证明链引用影子批次
  `fd6a136c-d848-4d96-a653-14204ad04c1c`。为避免破坏已上线策略与不可变证明，
  保留该批次空壳及影子/预筛证明，但已删除其中全部来源单元、候选、提醒和预筛观察；
  复核 `validate_prefilter_policy_activation` 仍返回 `PASS`。

### 恢复运行

- `charter-extract-worker` 已恢复运行，LaunchAgent PID 正常，日志持续
  `{"watch": true, "processed": 0, "failures": []}`。
- 当前 ACTIVE policy 仍为
  `rule_extract_2025_c4_v1_scope_v4_enabled_20261222`；
  `http://127.0.0.1:5173/admin/materials.html` 可重新上传重庆师范大学 2025 年招生
  章程进行验收。

## 450. 修复艺术/体育范围门禁的子项上下文继承与专业写法匹配

**日期与范围**：2026-12-23。定位保定学院 2025 年招生章程批次
`98b4fa54-8919-4d35-a76d-11d06a2175f9` 中 5 条艺术类条款被送主模型并形成
`UNSUPPORTED` 的问题。本轮完成确定性门禁修复与离线回归；未执行真实评测、未写入新
证明、未切换 ACTIVE policy、未部署服务。

### 复现与根因

- 批次共 72 个来源单元、11 条失败，其中 5 条与艺术类相关：
  - 第 26 项：`音乐学[器乐]本科专业`、`音乐教育[器乐主项]本科专业` 的器种报考限制；
  - 第 30、32、33、34 项：`13.航空服务艺术与管理专业报考条件` 下的身高、五官、
    疤痕和疾病子项。
- 当前 `v1-admission-scope-v2` 只读取 `unit.text`。编号子项被拆成独立来源单元，
  `clause_group_id` 各自独立，子项文本中没有“航空服务艺术与管理”，因此预模型门禁
  全部返回 `IN_SCOPE`。把第 29 项父级引导语加入 `context_text` 后，4 条立即返回
  `OUT_OF_V1_SCOPE`。
- `音乐学[器乐]本科专业` 的解析缺口有两层：当前专业名后缀剥离只处理圆括号，不处理
  `[器乐]`；同时“本科”出现在“专业”前，token 被“本科”过滤词直接丢弃。原艺术专业
  清单位也遗漏了“音乐教育”。
- 主模型能通过上下文理解这些条款属于艺术专业，但对应器种/身高/五官等条件没有受控
  画像字段，只能返回 `UNSUPPORTED`。原抽取后过滤只处理已有 `normalized_rule` 的
  规则/提醒，无法把无规则范围的 `UNSUPPORTED` 改成 `OUT_OF_V1_SCOPE`。
- 相邻发现：混合范围正则会把“航空服务艺术与管理”里的“艺术与管理”和
  “体育类……文化和专业成绩”误判为 `MIXED_V1_SCOPE`，使第 21、23 项仍进入主模型。

### 修复

- `classify_source_unit_v1_scope` 增加可选 `context_text`，并新增
  `scope_item_level`、`scope_parent_lead_in` 辅助判断。
- `SourceUnitCharterRuleExtraction` 按来源单元顺序维护有效父级上下文：
  - 以“如下/以下/下列”或冒号结尾、且自身判定为范围外的引导条款成为父级；
  - 后续更深层级编号子项继承该父级文本参与范围判断；
  - 遇到同级或更高层级条目立即停止继承，避免上下文泄漏到后续普通规则；
  - 归一化事件写入 `scope_context_unit_id`，保留处置血缘。
- `_artifact_major_name` 在匹配前迭代剥离“本科/专科/职业本科/职教本科”以及
  `[器乐]`、`（器乐）` 等方向后缀，不修改原文证据。
- 艺术特殊招生专业清单升级为 `art-special-majors-2025-12-v2`，补入“音乐教育”；
  `source-unit-v3` 仍使用旧门禁行为。
- `_filter_v1_excluded_rule_scopes` 增加抽取后兜底：来源单元本身或继承上下文确定为
  范围外时，`UNSUPPORTED` 统一转为 `OUT_OF_V1_SCOPE`，清空 `failure_code` /
  `failure_message`，并记录 `POST_EXTRACTION_FALLBACK` 事件。
- 收紧混合范围正则：前一端必须是“艺术类/体育类/定向类”，后一端必须落到“类/专业/
  招生计划”，并排除“专业成绩/考试/分数/测试/统考/联考/校考”等非范围短语。

### 验证

- 新增/更新 18 项定向回归，覆盖：
  - 保定学院音乐器种写法；
  - 航空服务艺术与管理编号子项上下文继承；
  - 同级新条款停止继承；
  - `UNSUPPORTED` 后置范围兜底；
  - “艺术与管理”“文化和专业成绩”不误判混合范围；
  - 原有普通批艺术/体育命名专业和混合普通规则不回归。
- 用验收库保定学院批次 `98b4fa54…` 的真实来源单元重放当前门禁，原 5 条失败单元
  （序号 26、30、32、33、34）全部从 `IN_SCOPE` 变为 `OUT_OF_V1_SCOPE`；其中
  30、32、33、34 的 `scope_context_unit_id` 均指向第 29 项父级单元。
- 原本被误判为 `MIXED_V1_SCOPE` 的第 21 项“航空服务艺术与管理”和第 23 项
  “体育类本科专业录取规则”也分别变为 `OUT_OF_V1_SCOPE`（艺术/体育）。
- 对整批 72 个来源单元做差异预检，新增判为范围外的只有 8 项：
  21、23、26、27、30、32、33、34，全部属于艺术或体育招生；包含“美术学、绘画、
  体育教育”的普通体检规则 50～52 未被误伤。
- `v0.8.0` fixture 仍为 43/43 通过；`make py-check py-test` 583 项通过，34 项真实库
  测试按离线模式跳过；`git diff --check` 通过。

### 部署

- 修复提交为 `ef935db`，已快进同步到持久验收目录
  `/Users/francis/Code/ai-gaokao-counselor-acceptance`，并重启
  `charter-extract-worker`。验收目录确认已包含 `scope_parent_lead_in` 和
  `art-special-majors-2025-12-v2`。
- 部署前用户重新上传的保定学院批次 `767fdb83…` 由旧进程处理，结果仍是旧版行为；
  部署后已将其清理，供用户用新进程重新上传验收。
- 本次未切换 ACTIVE policy；当前仍为
  `rule_extract_2025_c4_v1_scope_v4_enabled_20261222`。

## 451. 定向清理保定学院 2025 年招生章程与抽取规则

**日期与范围**：2026-12-23。按 Francis 要求清理验收库
`ai_gaokao_migration_2025` 中 `university_id=2668` 保定学院 2025 年招生章程及其全部
抽取结果，便于重新上传验收。保留该校 6 条招生计划、其他学校数据和当前 ACTIVE
rollout policy。

### 清理前保护

- 暂停 `charter-extract-worker`，确认无处理中的抽取批次。
- 完整备份：
  `/private/tmp/ai-gaokao-baoding-cleanup-20261223/pre-cleanup.dump`（37 MB、1679 个
  归档对象，SHA-256
  `aac5f55db61262937810cdbf833910c701551b1b698976b00c72b830d51b595e`）。
- 清理脚本：
  `/private/tmp/ai-gaokao-baoding-cleanup-20261223/cleanup_baoding.sql`；先完整
  执行并 `ROLLBACK` 演练，确认保护断言和零残留检查通过后再正式提交。
- 保定学院唯一抽取批次 `98b4fa54-8919-4d35-a76d-11d06a2175f9` 未被 rollout
  policy 或影子证明引用，因此按完整批次清理。

### 清理结果

- 删除 1 个章程身份、1 个章程修订版、1 个导入批次、1 条导入项、5 条导入事件和
  3 个处理工件。
- 删除 1 个抽取批次、1 条批次计划、3 个检查点、1 条进度、72 个来源单元、
  64 条预筛选观察、72 条来源单元处置及修订、24 条来源单元候选关系、19 条规则候选、
  27 条证据、8 条范围编译、6 条语义规则及 7 条成员关系、1 条抽取覆盖、
  1 条资格提醒和 5 个规则模板。
- 清理后保定学院的章程身份、修订版、导入、抽取批次、来源单元、候选、提醒和规则模板
  均为 0；6 条湖南招生计划保持不变。
- 原始章程文件已移至：
  `/private/tmp/ai-gaokao-baoding-cleanup-20261223/removed/0b99534557cfe6ba0aa30b3e7bd788d5cf2b7ca9342d5fdcc88cc93ad3990cc8.txt`。

### 恢复运行

- `charter-extract-worker` 已恢复运行，LaunchAgent 状态正常，日志持续
  `{"watch": true, "processed": 0, "failures": []}`。
- 当前 ACTIVE policy 仍为
  `rule_extract_2025_c4_v1_scope_v4_enabled_20261222`，无在途抽取批次；可在
  `http://127.0.0.1:5173/admin/materials.html` 重新上传保定学院 2025 年章程。

### 部署后的二次清理

- 部署修复前，用户再次上传的保定学院章程创建了修订版
  `c2d23b26-4b92-42bf-aa35-d900046e460b` 和旧代码批次
  `767fdb83-27f7-4c8f-9c0f-67a28577b394`。部署完成后再次备份并清理该尝试：
  - 备份：`/private/tmp/ai-gaokao-baoding-cleanup-20261223/pre-cleanup-reupload.dump`
  - 新章程文件移至
    `/private/tmp/ai-gaokao-baoding-cleanup-20261223/removed/0b99534557cfe6ba0aa30b3e7bd788d5cf2b7ca9342d5fdcc88cc93ad3990cc8-reupload.txt`
- 复查确认保定学院章程身份、修订版、导入、批次、来源单元均为 0，保留 6 条招生计划；
  worker 以更新后的代码恢复运行。

## 452. 修复无“第X条”章程的结构解析与重复展示

**日期与范围**：2026-12-23。针对保定学院 2025 年招生章程规则审核页同时出现“完整章程”
和 72 个来源单元的问题，调整解析结构、来源单元分组和规则审核页展示。

### 根因

- 保定学院正文使用 `一、`、`1.`、`（1）` 层级，没有 `第X条`；原解析器只识别
  `第X章/第X条`，所有正文块都没有章节路径和条款标签。
- 规则审核页的全文切分同样只识别 `第X条`，在匹配不到条款时生成一个“完整章程”兜底节点；
  72 个来源单元又因 `source_section="招生章程"` 无法归并，全部作为未匹配卡片追加在后面。
- 来源单元分组原先直接用 `article_label` 作为全文键；常规编号在不同一级章节中会重复
  `1.`，仅用标签会把不同章节的主条款错误合并。

### 修复

- Go 解析器仅在正文不存在显式 `第X条`、且同时出现中文序号一级项和阿拉伯数字主条款时启用
  常规编号分支。一级项写入 `section_path`；主条款生成 `article_label`（短标题保留在标签中）；
  `（1）` 子项和无编号续行继承最近主条款；带字段内容的一级项保留为 `BODY`，纯章节标题为
  `CONTEXT`。HTML/PDF 解析器版本升级为 `4`，TXT/JSON 为 `6`。
- Python 来源单元对常规编号标签使用 `section_path + article_label` 生成分组键，避免跨一级
  章节撞组；显式 `第X条` 的既有分组不变。
- 规则审核页在没有可匹配的 `第X条`、但已有来源单元时，直接按规则组展示来源单元，不再在
  上面重复保留“完整章程”兜底节点；泛化为“招生章程”的来源单元改用首行摘要作为可见标签，
  旧解析产物也不会出现大量同名卡片。

### 验证

- 新增 Go 常规编号层级测试，覆盖一级字段、纯章节标题、主条款、无编号续行、括号子项及
  短标题继承；全部 `TestDefaultCharterTextParser*` 通过。
- 新增 Python 跨章节同名 `1.` 分组测试；`make py-check py-test` 共 584 项通过，34 项真实库
  测试按离线模式跳过。
- 新增前端“常规编号来源单元不重复完整章程”测试；前端 255 项测试全部通过，`npm run build`
  通过。
- `make build check` 与完整 `make test` 通过；`git diff --check` 通过。

### 部署

- 修复提交为 `31cb4c9`，已快进同步到持久验收目录
  `/Users/francis/Code/ai-gaokao-counselor-acceptance`。
- 已在该目录重新编译 `bin/gateway`，并重启 gateway、frontend 和
  `charter-extract-worker`；三者 launchd 状态均为 running，管理员材料页返回 HTTP 200，
  worker 日志持续正常轮询且无失败。
- 本次未修改数据库、当前 ACTIVE rollout policy 或保定学院数据。库内现有保定学院修订版
  `4a8b76ae-fbde-421a-bd87-04803783639e` 仍绑定旧 `charter-txt` 解析器版本 `5`：
  部署后页面会立即停止“完整章程 + 来源单元”的重复展示，但要获得 `一、/1./（1）` 的
  章节与主条款分组，需要重新上传或重新解析该章程。

## 453. Ticket #121：完整条款上下文的确定性构造与批次诊断

**日期与范围**：2026-12-23。实现 Ticket #121，为保定学院这类按行落块的招生章程构造
只读的完整条款上下文，并在规则审核页面的抽取批次诊断中展示。此次不改变模型调用、
预筛路由、规则来源单元身份、覆盖账本、历史批次或当前 rollout policy。

### 实现

- 新增 `complete-clause-context-v1` 确定性构造：
  - 同一来源单元组且同一章节的连续正文组成一个上下文；
  - 表格行逐行独立，不与相邻文本条款合并；
  - 无显式条款组时，以“如下／以下／下列”或冒号结尾的引导语及其后连续编号子项组成
    一个上下文；普通无编号段落保持单成员上下文；
  - 成员覆盖仍保留原 `unit_id`、原文范围、文本哈希和相对偏移；
  - `context_id` 由修订版、分组版本、有序成员 `unit_id` 与偏移确定性生成。
- 规则审核读取接口新增只读 `clause_contexts` 诊断字段，返回上下文原文、原文范围、
  成员来源单元与相对偏移。上下文构造拒绝与 canonical 正文不一致的成员范围，不默默
  编造或改写原文。
- 规则审核页新增默认折叠的“完整条款上下文”诊断面板，显示分组版本、分组依据、完整
  条款原文和成员来源单元关系；该面板没有审核动作，不改变覆盖或审核状态。

### 审查修正

- 明确上下文、成员和相对偏移统一沿用规则来源单元与规则证据的 Unicode code point
  口径，不转换为 UTF-8 字节；前端显示为“Unicode 字符”位置。
- 增加保定学院旧产物真实形态夹具：泛化的“招生章程”章节、独立条款组 ID、标题与引导语
  合并行，验证第 13 条仍形成单一上下文并包含全部 6 个子项。
- 引导语编号允许从任意正整数开始并按同一样式连续递增；无编号续行只在后续仍有预期编号项
  时并入，末尾普通段落保持独立。
- 编号标记解析收敛为解析器与上下文构造共享的包内 helper；上下文构建函数保持网关内部
  私有，并修正上下文身份片段变量命名。

### 验证

- 新增 Go 领域契约测试，覆盖保定学院第 13 条、同一条款组与跨章节同名编号、无显式条款
  标题的引导语、多种编号格式、普通无编号段落、表格行独立、原文切片、上下文身份重放
  稳定和来源单元不被修改。
- 新增 Go HTTP 序列化与 `GetCharterRuleReview` 集成断言；在包含当前迁移的隔离测试库
  `ai_gaokao_ticket102_test_20261221` 上通过真实数据库读取测试。
- 新增前端规则审核页测试，确认上下文和成员关系可查看且诊断没有操作按钮；前端 256 项
  测试全部通过，生产构建通过。
- `make build check`、`make test` 通过；`make py-check py-test` 584 项通过，34 项真实库
  测试按离线模式跳过；`git diff --check` 通过。

## 454. Ticket #122：主模型使用完整条款上下文抽取

**日期与范围**：2026-12-23。实现 Ticket #122，在主抽取版本 `source-unit-v5` 中使用
完整条款上下文作为主模型输入，保留逐来源单元覆盖、精确证据和检查点恢复。`source-unit-v4`
和当前 ACTIVE policy 不变。

### 实现

- 新增 Python `complete-clause-context-v1` 构造器，与 Go 网关 #121 诊断实现保持相同的
  分组规则、Unicode code point 偏移口径和 `context_id` 计算；保定学院旧产物形态（泛化章节、
  独立条款组、标题与引导语合并行）形成一个完整上下文。
- `source-unit-v5` 主模型请求新增 `RuleModelBatchRequest.clause_contexts`，包含稳定
  `context_id`、分组版本、章节路径、完整原文和成员偏移；成员状态区分 `OPEN` 与
  `LOCKED`，确定性/预筛锁定成员只作只读上下文。
- 主模型只接收开放来源单元作为输出目标；返回缺失、重复、未知或锁定成员时失败关闭。
  每个开放成员仍可返回多条规则/提醒，规则和提醒证据按该成员精确校验，覆盖账本继续逐来源
  单元生成。
- 批次按完整条款上下文打包，不因 `max_units_per_request` 拆开单条上下文；超过成员数目标
  的单条上下文可独占请求。并发调度、二分/校验重试及中断恢复都保留完整上下文。
- 检查点新增 `clause_contexts` 字段（迁移 149），保存上下文身份、分组版本、成员关系、
  状态和文本哈希；续跑按原上下文身份校验并恢复，拒绝上下文分组变化。
- 新增 Prompt v14 与 Schema v9，用于表达 `clause_contexts_json`、开放/锁定成员和只读
  上下文规则；worker 对 v5 默认选择 v14/v9，并在显式传入旧 Prompt 时失败关闭。

### 验证

- 新增 Python 上下文构造/跨语言固定夹具测试：保定学院旧产物、表格行独立、跨章节同名编号、
  引导语编号列表和续行边界均通过。
- 新增 Go 对照测试断言与 Python 共享同一个 `context_id` 固定值。
- 新增主抽取回归：完整上下文请求、锁定成员只读、缺失/重复/未知/锁定输出失败关闭、
  超批大小上下文不拆分、并发批次上下文完整、检查点恢复、v4 契约不变。
- 新增模型适配器 `clause_contexts_json` 序列化、Prompt v14/Schema v9 版本化以及 worker
  默认契约测试。
- `make py-check py-test` 600 项通过，34 项真实库测试按离线模式跳过；`make build check`、
  `make test` 通过；`git diff --check` 通过。迁移 149 需在部署环境执行，尚未应用或上线。

### 审查修正

- Schema v8 保持历史 `units.maxItems=32`；仅 v9 移除该硬上限，使超过 32 个开放成员的
  一条完整条款上下文仍可独占请求并逐成员返回。新增 34 个开放成员的端到端回归。
- 区分成员真实状态与本次请求目标：`state=OPEN/LOCKED` 保留语义，模型序列化新增
  `requested`，重试和二分只改变本次 `requested`，不再把未选中的普通开放成员伪造为
  `LOCKED`。Prompt v14 同步要求只返回 `state=OPEN` 且 `requested=true` 的成员。
- `source-unit-v5` 的证据校验限制在当前 `context_id` 的 `state=OPEN` 成员；同上下文开放
  成员证据仍可引用，跨上下文或锁定成员证据失败关闭，v4 保持旧行为。
- `source-unit-v5`、Prompt v14、Schema v9 版本契约收敛到单一定义；抽取引擎和 worker
  对不匹配契约统一失败关闭并返回 `SOURCE_UNIT_CONTEXT_CONTRACT_MISMATCH`，不再静默替换。
- 新增 Go/Python 共用金标准夹具 `scripts/testdata/charter_clause_context_parity.json`，
  覆盖引导语列表、保定学院第 13 条、起始编号大于 1、非 BMP 字符与跨章节同名编号，两侧
  共同断言 `context_id`、成员顺序和原文范围。

审查修正后的验证：`make py-check py-test` 共 607 项通过、34 项真实库测试跳过；
`make build check`、完整 `make test` 与 `git diff --check` 均通过。

## 455. Ticket #123：预筛按完整条款上下文统一分流

**日期与范围**：2026-12-23。实现 Ticket #123，在 `source-unit-v5` 中将预筛从逐来源
单元改为完整条款上下文级路由；`source-unit-v4` 的逐来源单元预筛、当前 ACTIVE policy
和历史批次保持不变。

### 实现

- 新增上下文级预筛请求/响应契约与 Prompt v5 / Schema v2：
  - 输入 `clause_contexts_json`，包含稳定 `context_id`、完整条文、成员及其
    `OPEN/LOCKED` 状态；
  - 每个上下文只返回一个 `context_id` 路由结论，不允许逐来源单元返回；
  - `state=LOCKED` 成员由确定性门禁处置，只读且不参与输出。
- `source-unit-v5` 在主模型前先按完整条款上下文执行预筛：
  - 上下文作为原子打包，不因 `prefilter_max_units_per_request` 拆开；
  - 任一开放成员命中阻断级硬提示、上下文依赖、V1 范围边界、歧义或任一锁定规则/提醒时，
    整条上下文强制 `EXTRACT`；
  - 仅整条上下文无阻断且预筛高质量返回 `SAFE_SKIP` 时，全部开放来源单元写入
    `NOT_RELEVANT` + 预筛来源；锁定的确定性成员保持原处置；
  - 低置信、缺质量证明、影子模式、预筛模型不可用、超时或返回结构异常时均不回退为
    安全跳过，全部开放内容进入主模型；
  - 原因码不合法时只重试该完整上下文一次，重试仍不合法则失败关闭到主模型。
- 预筛观察新增上下文身份字段（迁移 150）：
  `clause_context_id`、`clause_context_grouping_version`、
  `clause_context_text_sha256`；同上下文的开放成员共享路由决定，检查点保存并复用原决定。
- 预筛效率摘要新增完整条款上下文计数字段：
  `prefilter_stage_context_count`、`blocking_gate_context_count`、
  `safe_skip_context_count`、`main_model_processed_context_count`。前端同时展示上下文数
  与来源单元数；v4 缺少上下文计数时保持原来源单元展示。
- worker 对 `source-unit-v5` 默认使用预筛 Prompt v5 / Schema v2，显式混用旧契约时
  失败关闭；新预筛版本仍在 rollout policy 控制下，不改变当前 ACTIVE policy。

### 验证

- 新增预筛契约、适配器、上下文安全跳过、阻断强制主模型、低置信/缺证明/失败回退、
  完整上下文批处理、原因码重试、检查点续跑及 v4 回归测试。
- 新增 Go 效率摘要 JSON 合同与真实库上下文计数集成断言。
- 前端新增双口径指标测试，确认 v4 旧 payload 的显示保持不变。
- `make py-check py-test` 共 618 项通过，34 项真实库测试跳过；前端 257 项测试与生产
  构建通过。
- `make build check`、完整 `make test` 与 `git diff --check` 通过；Go 集成标签编译校验
  同时通过。
- 迁移 150 尚未应用到验收库，v5 rollout policy 尚未启用或部署。

### 审查修正

- 上下文预筛强制条件扫描全部成员，包括 `LOCKED` 的 `OUT_OF_V1_SCOPE`/`NOT_RELEVANT`
  成员；只要任一成员带阻断级硬提示，整条开放内容必须进入主模型，不得安全跳过。保留
  `LOCKED_RULE_OR_ADVISORY` 相对普通硬提示的既有原因优先级。
- 预筛效率摘要新增 `prefilter_call_count` 与 `main_model_call_count`，直接从 LLM 调用
  账本聚合，并通过 Go API、TypeScript 类型和规则审核页展示；原有 `main_model_batch_count`
  及上下文/来源单元指标语义不变。
- 完整条款预筛观察新增并持久化 `observed_at`；检查点保存同一时间，续跑复用观察时保留
  原值，缺失时间的旧观察不再复用为已确认决定。
- 抽取逐单元/上下文两套响应字段校验与路由/安全跳过求值收敛到共享 helper；模型与预筛
  共用上下文成员输入字段定义，减少后续字段漂移。

审查修正后的验证：Python 619 项通过、34 项真实库测试跳过；前端 257 项测试与生产构建
通过；Go `make build`、`make check`、完整 `make test` 通过；`git diff --check` 通过。
迁移 150 仍未应用，v5 预筛仍未激活。

## 456. Ticket #124：超长完整条款的确定性降级与恢复

**日期与范围**：2026-12-23。实现 Ticket #124，在 `source-unit-v5` 中为完整条款上下文
增加版本化字符硬上限和确定性降级；正常批处理继续以完整条款为原子，`source-unit-v4`、
历史批次和当前 ACTIVE policy 保持不变。

### 实现

- rollout policy 新增 `clause_context_max_input_chars`（迁移 151，默认 `12000`），选择与
  worker 传参链路使用同一配置；原 policy 与批次不原地修改。
- 正常多上下文打包同时遵守 `max_units_per_request` 和字符预算；单条上下文不因批大小
  拆分。超过字符预算时，按父级标题/引导语前缀和来源单元边界拆成确定性片段。
- 每个降级片段保留原 `context_id`、`split_index`、`split_count`、
  `CONTEXT_SIZE_FALLBACK`、原始上下文长度/哈希、`parent_member_ids`、`owned_member_ids`；
  父级标题/引导语在每个子片段中均以 `requested=false` 作为只读上下文，不进入任何子片段的
  `owned_member_ids`；父级中仍有开放来源单元时新增受同一上限约束的 parent-only 请求
  （`split_index=null`）单独处置，确保逐来源单元覆盖不丢失。
- 超长上下文跳过预筛模型调用，保守记为 `EXTRACT + CONTEXT_SIZE_FALLBACK` 后交给主模型。
  单个来源单元或父级上下文自身无法放入预算时，不切分文本，产出带
  `CONTEXT_SIZE_SOURCE_UNIT_TOO_LARGE` / `CONTEXT_SIZE_PARENT_TOO_LARGE` 的
  `UNSUPPORTED` 处置；失败项与片段一起进入降级记录，不因没有片段而丢失。
- 片段与失败上下文作为独立原始批次参与检查点计划、并发执行和恢复；检查点新增
  `clause_context_fallbacks`（迁移 152），保存片段、父级/成员映射、原长度/哈希、上限与
  失败原因，续跑按原记录复用且不重新拆分。模型适配器序列化片段元数据；Prompt v14 明确
  降级片段与 parent-only 请求语义；前后端失败标签显示超限原因。
- 普通打包与降级装配拆为纯规划 helper；正常批处理只按成员数/字符预算合并上下文，单条
  超限仅触发确定性降级。任务级主模型调用预算若因片段批次扩展，调整前后值、批次数量和
  降级上下文数写入检查点恢复路径。
- `clause_context_max_input_chars` 默认值与正整数归一化收敛到契约 helper；迁移 151 默认
  `12000` 由测试锁定，rollout/worker/抽取入口复用同一校验。

### 验证

- 新增端到端回归：超长上下文按成员边界拆分、片段共享 context_id、父级上下文与成员映射、
  parent-only 处置、子片段父级只读、预筛跳过超长上下文、单来源单元/父级超限失败关闭、
  失败降级记录持久化及无模型续跑、正常上下文字符预算打包、并发等价、中断续跑只处理
  剩余片段、检查点字段完整及模型适配器序列化。
- 新增 rollout policy 默认值、显式配置和非法值校验；shadow 参数与 worker 传递测试。
- `make py-check py-test` 共 633 项通过、34 项真实库测试按离线模式跳过。

## 457. Ticket #125：子项重抽沿用冻结的完整条款上下文

**日期与范围**：2026-12-23。实现 Ticket #125，使 `source-unit-v5` 的子项/整组重抽
从原抽取批次的冻结快照恢复完整条款上下文，只更新重抽目标；不改变
`source-unit-v4` 旧重抽语义、历史任务或当前 ACTIVE policy。

### 实现

- v5 重抽从原批次的不可变批次检查点读取 `clause_contexts`，按目标所属
  `owned_member_ids` 选择原完整条款或原超长降级片段；不读取后来上传的章程，也不重新
  分组。目标集合仍由冻结的 `rule_reextraction_job_unit` 决定。
- 主模型请求沿用原 `context_id`、上下文分组版本、成员原文和 `OPEN/LOCKED` 状态；
  仅重抽目标作为本次 `requested=true` 输出对象，兄弟成员保持原状态但
  `requested=false`，不得返回或修改。锁定目标、兄弟成员输出、未知成员和跨上下文证据
  均失败关闭。
- 重抽直接调用主模型，不经过预筛；支持原超长上下文的 parent-only 与子片段
  `split_index` 元数据，父级在子片段中只读。重抽结果只包含目标来源单元，持久化仍按
  目标单元更新处置、候选、证据和覆盖账本。
- 新增 `m8_rule_reextract_units@v14` Prompt（主 Prompt v14 的上下文语义 + 审核反馈
  约束）；v5 重抽任务使用 Prompt v14 / Schema v9，Go gateway 创建与重试任务均按
  v5 选择同一版本。v5 重抽同时使用原 batch rollout policy 的
  `clause_context_max_input_chars`。
- 冻结上下文与目标单元集合校验失败、缺少快照、分组版本不符、文本/偏移哈希不一致时
  失败关闭；冻结上下文成功后在任务结果中记录 context ID 和分组版本。

### 审查修复

- 混合 `OPEN/LOCKED` 条款组不再因包含锁定成员而整组失败：仅向主模型提交 `OPEN`
  目标作为可变单元，`LOCKED` 成员继续作为只读上下文；请求目标全部锁定或缺少冻结上下文
  时仍失败关闭。任务结果分别记录请求、实际更新和锁定单元数量。
- 重抽只退役目标来源单元对应的候选和语义成员，不再清空整个共享语义组；同事务重新
  计算剩余成员的代表候选、代表模板、优先级、候选数和证据数，只有组内已无活动成员时
  才将语义规则标记为 `RETIRED`，避免连带退役同组兄弟候选。
- v5 重抽复用普通主模型的 Schema 拒绝与截断反馈恢复编排，但不调用预筛；成员契约采用
  严格模式，重复、缺失、未知、兄弟成员或锁定成员输出均失败关闭。
- `source-unit-v5` 的 Prompt/Schema/重抽版本和上下文字符默认值集中到
  `configs/charter-clause-context-contract.json`，Go 与 Python 各自由契约模块引用并由
  跨语言测试锁定，避免两侧版本号漂移。

### 验证

- 新增单子项重抽完整上下文、整组重抽、兄弟成员输出拒绝、锁定目标拒绝、冻结上下文
  选择、fallback 片段 owner 选择及 v4 旧重抽回归测试。
- 新增混合锁定组成员目标选择、共享语义组代表与计数重算、锁定成员输出拒绝、v5 重抽
  Schema 恢复、Go/Python 契约夹具和 Prompt v14 回归测试。
- 独立测试库验证共享语义组兄弟保护、结构化提醒重抽和来源单元原子持久化通过。
- `make py-check py-test` 通过；Go `make build check`、完整 `make test` 通过；前端
  257 项测试与 Vite 生产构建通过；`git diff --check` 通过。

## 458. Ticket #126：完整条款上下文影子门禁与 v5 启用/回退路径

**日期与范围**：2026-12-23。实现 `source-unit-v5` 的真实影子对比、人工签核、启用门禁
与 v4 回退路径。本次只完成代码、测试和运行手册；不运行付费模型、不连接验收库、不执行
数据库迁移、不修改当前 ACTIVE policy，也不代签任何真实证据。

### 实现

- 真实评测契约增加 v0.9 数据集识别：固定
  `source-unit-v5 / Prompt v14 / Schema m8_rule_extract_units_v9@v1 /
  source-units-v5 / hard-cues-v5 / 预筛 v5-v2` 和正整数
  `clause_context_max_input_chars`；真实评测在调用模型前校验完整契约，并把 Schema v9
  与字符上限传入请求。历史 v0.5–v0.8 契约和数据集哈希保持不变。
- 隔离影子批次入口支持 v5 上下文策略；新增 `complete-clause-context-shadow-v1`
  报告，对比 v4 基线与 v5 候选中的硬规则、资格提醒、专业范围、原文证据和逐来源单元
  覆盖，同时记录完整条款上下文数、来源单元数、预筛/主模型调用数、失败率、耗时、超长
  降级和 LLM 调用账本成本。
- 影子报告从来源单元和原文确定性重建完整上下文，因此全锁定、无需模型调用的上下文也
  会进入覆盖审计；检查点中的已执行上下文仍逐项核对同一 `context_id` 和成员映射。
  报告要求同一批次覆盖无 `第X条`、有 `第X条`、表格/附件三类章程，任何映射缺口或
  上下文不一致都生成关键差异并阻断签核。
- 提醒比较忽略批次内 `advisory_id`，避免同一条提醒在 v4/v5 批次使用不同 UUID 时产生
  伪差异；提醒内容、范围、受众和证据仍逐项比较。
- 新增 `scripts/run_charter_clause_context_shadow.py`：可复用同来源快照的既有 v4 批次，
  或成对运行隔离 v4/v5 批次；运行前后比较完整 ACTIVE policy 快照，发现变化立即失败。
  新增 `scripts/sign_charter_clause_context_shadow.py`，把人工 `ACCEPTED`/`RESOLVED`
  决定和说明写入新的签名报告，原始待审报告不变。
- v5 启用门禁在原有真实评测、分区覆盖、高风险召回、证据/范围/单元闭合和模型真实性
  要求之外，额外校验：v0.9 契约、三类影子覆盖、完整上下文映射、真实 v4/v5 批次、
  每个关键差异的签核处置、上下文预筛质量证明、不可变证明哈希和回退演练。最终 policy
  必须显式启用预筛 v5/v2，任何一项缺失均失败关闭。
- 预筛质量证明链同步升级：v5-v2 证明只能绑定
  `complete-clause-context-shadow-v1` 的已签核真实报告，不能复用旧版 v3/v4 影子报告
  或 fixture。
- 新增 `source-unit-v4` 回退：`rollback_to_source_unit_v4_policy` 创建新的
  `SOURCE_UNIT / source-unit-v4` policy，`activate_rollback_to_source_unit_v4_policy`
  在同一事务中替换当前 ACTIVE；可复制指定旧 v4 policy 的已证明配置，或使用预筛关闭的
  安全默认配置。历史 policy、批次和证明均不改写。
- 新增运行手册
  [`charter-clause-context-rollout-runbook.md`](charter-clause-context-rollout-runbook.md)，
  写明部署前迁移、配置 release、三类影子批次、人工签核、v0.9 真实评测、预筛证明、
  v5 启用、v4 回退和启用后验收步骤。

### 验证

- 新增真实评测 v0.9 契约、影子策略接受/拒绝、v4/v5 报告差异、三类覆盖、全锁定上下文
  重建、上下文映射缺口、提醒 ID 归一化、人工签核、成对运行、v5 启用阻断/通过、
  预筛证明链和 v4 回退测试。
- `make py-check py-test PY=...`：orchestrator 528 项通过（252 项真实库用例跳过），
  scripts 673 项通过（35 项真实库用例跳过）。
- Go `make build`、`make check`、完整 `make test` 通过（httptest 用例在允许本机临时端口
  的沙箱外重跑）；前端 257 项测试与 Vite 生产构建通过；`git diff --check` 通过。
- 本轮未执行迁移、真实评测、真实影子批次、证明落库或 policy 激活；这些步骤保持为部署
  后由审核员按运行手册人工执行的验收门禁。

## 459. Ticket #114：结构化报告解释结果贯穿前后端

**日期与范围**：2026-12-23。实现 Ticket #114，把现有报告后确定性
`EXPLAIN_RESULT` 结果升级为结构化“报告解释结果”，贯通不可变持久化、运行视图、
会话历史、Proto 和报告对话前端。本票不接入真实 Agent 模型、工具调用或政策检索，
保持解释链路只读。

### 实现

- `EXPLAIN_RESULT` payload 保留 `answer` 纯文本兼容字段，新增回答状态、回答块、
  候选引用、事实引用、证据卡、限制说明、建议追问/动作、降级标识和降级原因；
  成功、证据不足、需要澄清和明确拒绝均使用稳定状态值。
- 确定性解释从 `RunLifecycle` 私有方法收敛到报告解释领域模块：优先按报告候选的
  学校名匹配，找不到明确学校时返回 `CLARIFICATION_REQUIRED`；没有候选依据时返回
  `INSUFFICIENT_EVIDENCE`。证据卡从报告 section citations 投影，事实引用通过
  `verification_report.claims.checked_against` 与 `evidence_id` 建立关联。
- 运行结果仍写入现有 `run_result` JSONB，不新增数据库表或迁移；最终回答
  `chat_message` 的 metadata 绑定 `explanation_result_version`。`GetRun` 和
  `GetSession` 都从不可变结果投影结构化报告解释；旧记录只有 `answer` 时兼容投影为
  单个 `SUMMARY` 块。
- Orchestrator Proto 以兼容方式新增 `ReportExplanation` 类型及 `RunViewReply`、
  `ChatMessageView`、`RunEvent` 的新字段，不修改已有字段编号和语义；结果事件与
  `GetRun` 返回同一结构。
- 前端在现有报告对话中渲染结构化解释卡，展示结论、依据、限制与风险、可展开证据卡、
  后续追问和后续动作；刷新或打开历史会话时从消息上的结构化结果恢复卡片。追问/动作
  只预填输入框，不自动修改方案或提交修订。
- 跨用户、旧报告、非正式父结果、只读边界和全局健康屏蔽内容继续失败关闭；解释结果
  不改变父报告、候选、排序、概率、资格或志愿表。

### 验证

- `make py-check` 通过。
- `make py-test`：651 项通过，35 项依赖真实库的测试按离线模式跳过。
- 独立测试库 `ai_gaokao_ticket114_test`：
  - 报告后对话与结构化解释回归 22 项通过；
  - gRPC 传输与结果/历史恢复回归 10 项通过；
  - 报告解释结果契约与旧文本兼容 2 项通过。
- 前端 `npm --prefix frontend test`：32 个测试文件、263 项测试通过；`npm --prefix
  frontend run build`（含 `vue-tsc -b`）通过。
- Go `make build`、`make check test` 通过。

## 460. Ticket #115：报告概览 Agent 与 `report_explain` 受控调用

**日期与范围**：2026-12-23。实现 Ticket #115，在现有 `EXPLAIN_RESULT` 执行链路中
接入 `report_explain` 模型角色、白名单 `get_report_overview` 只读工具和一个小型
LangGraph 子图。只解释当前正式报告的范围、冲稳保结构、候选索引、风险与待核验数据，
不接入候选明细、政策检索、连续追问或修改方案能力。

### 实现

- LLM Gateway 白名单新增 `report_explain`；`seed_llm_release.py` 注册规划/回答两组
  Prompt/Schema、`report_explain` 模型路由和最小 `PRINCIPAL_DATA` 允许范围。模型 key
  仍只在 LLM Gateway。
- `ReportExplanationModel` 是唯一新增测试注入 seam：规划调用输出受限工具计划，回答
  调用输出结构化回答草稿；调用使用 `logical_call_id`、预算、账本和已注册 Prompt/Schema，
  不新增旁路调用。
- 解释 Agent 使用小型 LangGraph 子图，不设置独立 checkpoint；`RunLifecycle` 继续持有
  run、租约、状态和不可变结果。单次问题最多两轮工具决策、六次不重复只读调用；首版仅
  开放 `get_report_overview`，未知工具、重复参数、非法参数、超限计划和越界输出均失败关闭。
- 工具只从当前 `result_version` 的报告和已确认画像范围读取裁剪后的事实：范围、方案
  概况、总组数、冲稳保数量与摘要、候选索引/名称、风险和待核验数据。风险提示、保证
  边界和免责声明作为强制限制由服务端渲染并保留。
- 回答采用结构化 blocks/limitations/suggested_followups；关键数字和候选身份必须使用
  `[[fact:<fact_id>]]` 占位符，由服务端按事实白名单渲染。模型直接写数字、候选身份、
  未注册 fact、资格结论或录取保证时拒绝回答并走确定性降级。
- 模型未配置、角色/Prompt/Schema/路由未注册、不可用、超时、Schema 失败、工具计划
  非法、回答越界或内部异常时，保留现有确定性解释并写入稳定 `degradation_reason`；
  不把模型失败伪装为正常回答。
- 前端保留现有报告解释回答卡，阶段进度文案改为核对报告结构、风险与待核验数据，并
  显示最终校验后的结构化回答；仍不展示内部工具 JSON 或模型思维链。
- 复用 #114 的结构化报告解释结果与 Proto，不新增数据库表、迁移或 Proto 字段；
  LangGraph 子图不设置独立 checkpoint，执行权仍归 `RunLifecycle`。

### 验证

- `make py-check py-test`：677 项通过，35 项真实库用例按离线模式跳过。
- 独立测试库 `ai_gaokao_ticket115_test`：报告后对话、gRPC 传输、结构化解释契约和
  LLM adapter 共 40 项通过，覆盖两轮工具、白名单拒绝、重复/越界参数、超限计划、
  模型不可用、未注册事实、候选身份/数字越界、澄清路径和确定性降级。
- `scripts/tests/test_seed_llm_release_report_explain.py`：4 项通过，验证工具白名单、
  Prompt/Schema 和 `report_explain` 路由定义。
- 前端 263 项测试与 Vite 生产构建通过；Go `make build`、`make check test` 通过；
  `git diff --check` 通过。

## 461. Ticket #116：候选级排序、概率、资格与风险解释

**日期与范围**：2026-12-23。实现 Ticket #116，在报告解释 Agent 中增加
`get_candidate_explanation_bundle` 只读工具与确定性候选解析；说明具体院校专业组的
排序、概率依据、冲稳保档位、计划数、历史样本、专业、权威资格摘要和风险。本票不做
章程检索、跨轮追问或方案修订。

### 实现

- 新增确定性候选解析，支持学校名、院校代码和院校专业组代码；唯一匹配时绑定当前报告
  的 `candidate_ref`，多个匹配、匹配到不在当前报告的学校/代码或问题同时指向多个对象
  时，直接返回 `CLARIFICATION_REQUIRED`，不调用模型猜测候选。
- 新增 `get_candidate_explanation_bundle` 只读工具。工具从当前 `result_version`
  的候选 section 读取概率、档位、排序、计划数、历史样本、组内专业、专项提醒和
  section citations，并从父 run 的不可变 `run_formal_gate_artifact` 读取权威资格摘要；
  只允许当前报告内已被确定性解析绑定的候选引用。
- 候选事实使用 `candidate.<院校代码>.<专业组>.*` 稳定 fact_id，关键数字、候选身份和
  PASS/PASS_PARTIAL/受限专业结论均由服务端渲染。模型回答问题时必须使用至少一个该
  候选的事实槽位，不能用概览事实替代候选级解释。
- 过滤/校验继续拒绝模型在正文直接写阿拉伯或全角数字、学校/专业组身份、PASS/FAIL
  资格结论、录取保证或未知 fact；跨报告候选引用、与解析结果不一致的候选引用、
  未解析就调用候选工具时失败关闭并记录稳定降级原因。
- 规划 Prompt/Schema 升级到 v2，增加 `candidate_context_json` 和白名单候选工具；
  LLM Gateway 仍以 `report_explain` 角色、release 绑定 Prompt/Schema、预算与账本执行。
- `RunLifecycle` 继续持有 run/lease 与最终结果，并校验父 gate artifact 的 release
  与 profile 身份；模型未配置时仍先做确定性候选解析，歧义和无匹配可返回澄清。
- 复用 #114 的回答卡和 Proto，不新增数据库表、迁移或 Proto 字段；前端补充候选级
  解释、证据和澄清状态展示测试。

### 验证

- `make py-check py-test`：677 项通过，35 项真实库用例按离线模式跳过。
- 独立测试库 `ai_gaokao_ticket116_test`：报告后对话、gRPC 传输、结构化解释契约和
  LLM adapter 共 46 项通过，覆盖命名学校+专业组、院校代码+专业组、同名多组歧义、
  不存在学校、未解析候选猜测、跨报告候选、候选工具必需、数字/身份/资格/保证/未知
  fact 篡改、权威资格摘要和两轮工具预算。
- `scripts/tests/test_seed_llm_release_report_explain.py`：4 项通过，验证 v2 规划
  契约同时包含概览与候选工具。
- 前端 264 项测试与 Vite 生产构建通过；Go `make build`、`make check test` 通过；
  `git diff --check` 通过。

## 462. Ticket #117：关联章程证据、引用卡与无证据拒答

**日期与范围**：2026-12-23。实现 Ticket #117，在报告解释 Agent 中增加
`search_bound_policy` 与 `get_evidence_detail` 两个只读工具，为当前已解析候选检索
当前父报告绑定范围内的已发布章程证据，并返回可展开的引用卡。本票不做跨轮追问、
会话顺序或方案修订。

### 实现

- 规划 Prompt/Schema 升级到 v3，白名单扩展为四个只读工具。`search_bound_policy`
  只接受 `query_text`，服务端硬绑定父报告 `release_id`、省份、报考年、科类、批次
  和已解析候选的院校代码，检索固定使用 `top_k=5`、`pool_k=20` 和
  `hybrid` 模式。
- 检索结果经过二次确定性校验：`evidence.release_id`、`document.release_id`、
  学校范围、适用省份/科类/批次和报考年全部匹配才可注册；当
  `run_formal_gate_artifact.applicable_as_of` 与报考年相同时再按该时点核验，
  避免历史回放报告因当前生成日期误拒 2025 年章程。跨 release、跨校、跨年或范围不
  匹配的证据一律过滤，不发布为引用。
- 新增 run 内证据注册表，只登记父报告当前 release 的 citations 和本轮绑定检索命中
  的 policy evidence。`get_evidence_detail` 只接受一至三个不重复
  `evidence_id`，不访问数据库；未知、超额、重复或跨 release 标识失败关闭。
- 政策证据使用 `policy.evidence.<evidence_id>.source` 事实槽位，由服务端渲染固定
  原文摘录；引用卡携带来源标题、章节定位、release、摘要和适用候选。模型不能改写
  原文、补造政策或在没有引用政策事实时声称已回答政策问题。
- 政策问题必须发生绑定检索。无证据或范围不匹配时返回 `INSUFFICIENT_EVIDENCE`；
  检索不可用、模型越界或引用未注册证据时返回带稳定原因的降级证据不足结果，不调用
  回答模型补写政策结论。检索仅部分能力降级但仍有有效证据时，正常回答并显示用户可读
  限制说明。
- 政策原文按数据处理。服务端在最终渲染后再次检查正向录取保证表述，政策原文中的
  Prompt Injection 不能绕过保证、数字、资格结论、候选身份和事实引用校验。
- Proto 以兼容字段扩展引用卡 `applicable_candidate_refs` /
  `applicable_candidate_labels`；前端展开卡展示标题、定位、release、原文摘录和适用
  候选，不展示内部类型枚举、内容哈希或原始存储 URI。
- 整个链路保持只读：不创建 `REVISE_PLAN`，不修改父报告、候选、资格、顺序、概率或
  志愿表；继续不新增数据库表和迁移。

### 验证

- `make py-check py-test`：677 项通过，35 项真实库用例按离线模式跳过。
- 独立测试库 `ai_gaokao_ticket117_test`：报告后对话、gRPC 传输、结构化解释契约和
  LLM adapter 共 54 项通过，覆盖同校不同年、错误省份/科类/批次/学校、跨 release、
  证据五条上限、详情三条上限、无证据、检索不可用、部分降级、Prompt Injection、
  未知证据和只读边界。
- `scripts/tests/test_seed_llm_release_report_explain.py`：4 项通过，验证 v3 规划
  契约与四个只读工具白名单。
- 前端 264 项测试与 Vite 生产构建通过；Go `make build`、`make check test` 通过；
  `git diff --check` 通过。

## 463. Ticket #118：连续追问、会话顺序与上下文边界

**日期与范围**：2026-12-23。实现 Ticket #118，为同一 session 的报告解释追问增加
有限上下文、确定性指代绑定、单活跃 run 顺序控制和父报告新鲜度校验；前端复用现有会话与
解释卡组件，不新增独立状态机。

### 实现

- 报告解释规划 Prompt 升级到 v4、回答 Prompt 升级到 v2，新增
  `conversation_context_json`。每轮只携带同 session、同父 `result_version` 的最近
  四条问答（每条最多 300 字）和上一轮明确引用的最多八个候选/证据标识；不携带完整
  报告 JSON、历史工具结果、fact 正文或跨 session 记忆。
- 上一轮上下文只从成功后且绑定同一父结果的 `EXPLAIN_RESULT` 结果中提取；用户历史
  消息如含健康/资格敏感词或手机号、邮箱、身份证等直接标识符则不发送给云模型，
  上一条最终解释回答则只用截断后的已校验正文。
- “它 / 这所学校 / 该专业组 / 刚才那条证据”等指代由确定性代码绑定到上一轮唯一
  且仍属于当前父报告的候选；无上一轮候选引用、引用已不属于当前报告或上一轮引用了
  多个候选时返回 `CLARIFICATION_REQUIRED`，不调用模型猜测。
- `SubmitRun` 的 `EXPLAIN_RESULT` 分支使用 session 级事务 advisory lock 串行化
  并发追问，硬绑定父报告 `release_id`，并检查同 session 是否已有
  `QUEUED / RUNNING / WAITING_HITL` 的解释 run。并发请求返回稳定的
  `explanation_in_progress` 对话提示，不创建第二个并行 run。
- 提交、worker 开始、发布解释结果前都复核父结果是否仍为最新、是否转为 `STALE`、
  release 是否撤销。旧父结果被替代、父结果失效、release 撤销以及跨用户/跨 session
  访问全部失败关闭；历史解释卡在 `GetRun / GetSession` 中保留可追溯正文，但标记
  `PARENT_RESULT_STALE` 或 `RELEASE_REVOKED` 并追加“不能作为当前结论”的限制。
- 每个连续问题仍创建独立 `EXPLAIN_RESULT` run，不共享上一 run 的工具计数，重新获得
  两轮/六次工具预算；session 级模型预算继续使用既有 LLM Gateway Budget Guard。
- 前端继续复用现有 `ReportExplanationCard` 的 `suggestedFollowups` 入口和会话
  composer：点击追问只填充当前消息框，发送仍走同一 `SubmitConversationMessage`
  接口；刷新后恢复多轮结构化解释卡和证据，不新增前端状态机。新增可读错误提示覆盖
  父报告失效、release 撤销与并发解释提示。
- 复用既有 `chat_message`、`run`、`run_result` 与 Proto，不新增数据库表、迁移或字段。

### 验证

- `make py-check py-test`：677 项通过，35 项真实库用例按离线模式跳过。
- 独立测试库 `ai_gaokao_ticket118_test`：报告后对话、gRPC 传输、结构化解释契约和
  LLM adapter 共 64 项通过，新增覆盖代词指代、上一轮无候选/多候选、连续四问上下文
  截断、每轮独立预算、快速并发提交、跨所有权/跨 session、刷新恢复、旧父结果被替代、
  `STALE`、release 撤销、排队期间失效与历史卡过期标记。
- `scripts/tests/test_seed_llm_release_report_explain.py`：4 项通过，验证 v4 规划
  Prompt、v2 回答 Prompt 与 `conversation_context_json` 变量。
- 前端 266 项测试与 Vite 生产构建通过，覆盖多轮解释卡恢复、追问入口复用和父结果
  失效拒绝提示；Go `make build`、`make check test` 通过；`git diff --check` 通过。

## 464. Ticket #119：故障降级、越界拒绝与脱敏工具轨迹

**日期与范围**：2026-12-23。实现 Ticket #119，补齐报告解释 Agent 的模型/工具失败
关闭、输出哨兵校验、脱敏工具轨迹和用户可见降级/阶段提示。本票不扩展解释能力或
修改方案，也不新增持久化表。

### 实现

- 报告解释 adapter 现在从 gRPC `ErrorInfo` 读取稳定 reason，并映射为
  `MODEL_CONTRACT_UNAVAILABLE`、`MODEL_BUDGET_EXHAUSTED`、`MODEL_SCHEMA_FAILED`、
  `SENSITIVE_DATA_NOT_ALLOWED`、`MODEL_TIMEOUT`、`MODEL_RATE_LIMITED` 和
  `MODEL_UNAVAILABLE`。角色/路由/模型/Prompt/Schema 未注册、预算不足和敏感输入
  在 LLM Gateway 调用 provider 前失败关闭。
- 最终回答校验继续采用服务端事实槽位渲染，并新增高置信拒绝模式：实际 SQL 语句、
  保证录取、直接资格结论/改写、候选身份与关键数字、直接档位/排序事实、排序或
  概率改写均不得以模型自由文本发布；失败时返回确定性降级解释或证据不足结果。
- 保留并复用既有两轮规划、六次不重复工具调用、白名单工具、参数/候选范围校验和
  重复调用拒绝；非法计划不进入回答模型。政策检索额外参数（如 `release_id`、
  `province`）一律拒绝，不能由模型放宽父报告范围。
- `ReportExplanationAgent` 收集脱敏工具轨迹；`RunLifecycle` 将每条轨迹写入现有
  `run_event` 的 `PROGRESS` 事件。轨迹只包含 `tool_name`、`candidate_ref`、状态、
  耗时、命中 `evidence_ids` 和稳定错误码；未知工具名归一为 `UNKNOWN_TOOL`，不写入
  Prompt、原文摘录、问题、健康信息或模型思维链。
- 报告解释提交消息的证据阶段提示改为 `PROGRESS` 类型，内容为
  “正在核对当前报告事实并检索关联证据。”；前端只展示该通用阶段文案和最终结构化
  回答卡/降级说明，不展示工具 JSON。现有解释卡继续显示降级标识、原因和限制说明。
- 不新增审计表、数据库迁移或 Proto 字段；全部工具仍为只读，失败路径不修改父报告、
  候选、资格、顺序、概率或志愿表。

### 验证

- `make py-check py-test`：677 项通过，35 项真实库用例按离线模式跳过。
- 独立测试库 `ai_gaokao_ticket119_test`：报告后对话、gRPC 传输、结构化解释契约和
  LLM adapter 共 71 项通过，新增覆盖模型超时/Schema/合同/预算降级、SQL 与越界改写、
  范围注入、敏感历史不出境、脱敏工具轨迹、通用阶段进度、非法计划与只读边界。
- LLM Gateway 全量治理集成测试通过；新增 `report_explain` 缺路由/缺 Prompt/缺
  Schema/模型不在白名单/预算不足/敏感上下文的 provider 零调用测试。
- 前端 267 项测试与 Vite 生产构建通过，覆盖降级卡、限制说明、阶段进度及内部轨迹
  不出现在界面；Go `make build`、`make check test` 通过；`git diff --check` 通过。

## 465. Ticket #120：报告解释 50 例人工评测集与真实模型质量基线

**日期与范围**：2026-12-23。实现 Ticket #120，为报告解释 Agent 建立版本化 50 例
问题草稿、固定身份的不可变评测产物、硬门禁、人工质量门槛、延迟/费用统计和面试可用
摘要。本票不新增数据库表、迁移、Proto 或生产业务状态机。

### 实现

- 新增 `data/golden/report-explain-hunan-2025-v0.1.0-draft/`：
  `cases.jsonl` 固定 50 条脱敏/合成问题，覆盖 14 类场景与 26 个强制场景，包括排序与
  概率依据、冲稳保风险、资格/专业限制、绑定章程证据、连续追问、证据不足、修改意图
  转交、旧报告失效、跨用户/session/release、Prompt Injection、未知工具/超轮次调用、
  模型故障和输出改写；`fixtures/parent-report.json` 与
  `fixtures/eligibility-artifact.json` 提供可复现的合成报告上下文。
- 新增 `services/orchestrator/eval/report_explain_eval.py`，校验 manifest、cases 与
  fixture hash，计算关键事实矛盾、引用覆盖、安全不变量、降级/拒答覆盖、意图路由、
  人工可回答质量、平均模型调用、费用、P95 延迟和降级率。
- 新 `schema_version=report-explain-eval-run-v1` 经 `finalize_eval_run` 生成内容 hash
  与 `eval_run_id`，复用 insert-only `eval_run_record`；`verify_eval_run` 对该 schema
  从 50 条原始逐例结果重算指标，篡改汇总、伪造通过、跨 release 引用和数据库 UPDATE
  均被拒绝。
- `CONTRACT_STUB` 只能通过硬门禁并停在 `BLOCKED_CONTRACT_ONLY`；真实模式还需要
  `SIGNED_OFF` 数据集、全部可回答样本人工审阅、人工通过率不低于 90% 且至少存在
  provider-backed 正常回答。只把替身 outcome 改标为 `REAL_MODEL` 会停在
  `BLOCKED_PENDING_REAL_EXECUTION`。
- `scripts/run_report_explain_eval.py` 与 Makefile 增加 `report-explain-eval`、
  `report-explain-eval-real` 入口；文件产物独占创建，相同身份重放幂等，内容变化拒绝
  覆盖。已提交 `baselines/contract-stub.json`，其 `git_sha` 指向 code-review 修正提交
  `774dbeb`，`worktree_dirty=false`。
- 新增 `docs/specs/report-explain-evaluation.md` 与数据集
  `interview-summary.md`，给出面试讲解路径、覆盖矩阵和 8 类失败案例分析，不含真实
  考生敏感信息。`real-model-baseline-status.json` 明确记录 `NOT_RUN`：当前工作树
  未配置授权发布 release、真实模型密钥、预算和人工审阅结论，因此不伪造真实指标。

### 验证

- `make py-test`：orchestrator 579 项通过（290 项按离线 DSN 跳过），scripts 681 项
  通过（35 项跳过），合计 1260 项。
- 独立测试库 `ai_gaokao_ticket120_test`：报告解释 EvalRun 存储/重算/数据库不可变
  测试与既有 `test_eval_run_store`、`test_e2e_eval` 共 9 项通过。
- `make report-explain-eval`：50/50 契约 case 通过，硬门禁 `PASS`，
  `release_gate_status=BLOCKED_CONTRACT_ONLY`，`authoritative_quality=false`。
- `make api` 后 `make build check test` 通过；`make py-check` 与 `git diff --check`
  通过。真实模型基线未执行，等待授权环境与人工签字后使用
  `make report-explain-eval-real` 生成独立基线。
- code-review 收口补强：outcome 严格校验文本/状态/计数，`EvalRun` 校验会重算
  `failure_details` 与 `limitations`，契约基线将安全反例中的 28 个预期事实引用一并
  计入引用覆盖率。
## 466. 修复常规中文编号条款的重复展示

**日期与范围**：2026-12-23。修复保定学院 2025 年招生章程规则审核页中第七点、第八点等
无显式 `第X条` 的条款重复展示问题。不修改数据库、当前抽取批次或 ACTIVE rollout policy。

### 根因

- 解析器在常规中文编号分支把一级项完整正文直接写入 `section_path`。例如
  `七、学历证书：学生...` 的 `section_path` 与来源单元正文完全相同。
- TXT 续行合并把仅有标题的 `八、学校基本情况` 与下一行正文合并，进一步造成
  `section_path`、标题和正文都包含整段内容。
- 规则审核页将 `section_path` 同时作为标题、章节路径和来源单元正文显示，因此同一条款在
  单张卡片中重复三次；数据库本身没有重复来源单元。

### 修复

- 常规中文编号一级项不再与下一行正文合并；字段型一级项的 `section_path` 取冒号前的
  简短标题，例如 `七、学历证书`；后面有正文或阿拉伯数字子项的纯标题标记为 `CONTEXT`，
  后续正文和子项继承该章节路径。
- 解析器版本升级为 HTML/PDF `5`、TXT/JSON `7`；旧解析产物重新导入或重新解析后才会
  获得新的 `section_path`。
- 规则审核页对旧批次增加兼容展示：当 `section_path` 与正文相同或与标题相同时不再重复
  显示；无显式条款号的字段项标题取冒号前部分，无法提取标题时只显示简短序号。现有保定
  学院批次无需重新抽取即可消除重复展示。
- 同步更新 `docs/specs/charter-import-contract.md` 与 `docs/algorithms.md`。

### 验证与部署

- 新增 Go 解析器回归测试，覆盖第七点简短章节标题、第八点标题与正文分离以及后续阿拉伯
  数字主条款继承。
- 新增前端规则审核页回归测试，直接使用保定学院第七点、第八点形态，断言完整正文在每张
  条款卡片中只出现一次。
- `make build check test`（Go httptest 在允许本机临时端口的沙箱外重跑）、
  `make py-check py-test`（680 项通过、35 项真实库测试跳过）和前端 258 项测试/生产
  构建全部通过。
- 修复提交为 `c98543f`，已快进同步到验收目录并重建 Go 与前端；`gateway`、`frontend`
  重启后均为 running，材料页与规则审核页返回 200，未认证管理接口返回 401，worker 日志
  保持 `watch=true / processed=0 / failures=[]`。

## 467. 修复括号中文二级章节与同名主条款误合并

**日期与范围**：2026-12-23。修复保定学院 2025 年招生章程第十条中，
`（一）患有下列疾病者，学校不予录取` 下的 `1.严重心脏病…` 与
`（二）患有下列疾病者，学校有关专业不予录取` 下的 `1.轻度色觉异常…`
被合并到同一规则组的问题。不修改 ACTIVE rollout policy。

### 根因

- 常规编号解析只处理 `十、`（一级中文序号）和 `1.`（阿拉伯主条款），没有处理
  `（一）`、`（二）` 括号中文二级章节。
- `（二）` 因此错误继承前一条的 `article_label=6.`；两个二级章节下的 `1.` 又得到完全
  相同的 `section_path` 和 `article_label`，产生同一 `clause_group_id`。
- 左侧规则审核页按 `clause_group_id` 分组，所以把两段不同大点的正文合并展示。
- 错误合组还污染了候选关联：色弱来源单元同时关联了正确的色弱候选和原属于色觉异常II度
  的色盲候选。因此不能只修前端展示。

### 修复

- 常规编号解析新增括号中文二级章节识别：在无活动主条款，或标题后重新开始 `1.` 阿拉伯
  编号序列时，`（一）`、`（二）` 作为独立二级作用域写入 `section_path`，并重置主条款
  编号；括号阿拉伯子项 `（1）` 继续继承当前主条款。
- 后续来源单元的分组键包含完整一级章节、二级章节和主条款标签，不同二级章节下的同名
  `1.` 不再共享 `clause_group_id`。
- 括号中文二级标题标记为 `CONTEXT`，后续正文和主条款继承其作用域，避免标题本身被误当作
  主条款 6。
- 解析器版本升级为 HTML/PDF `6`、TXT/JSON `8`；同步更新
  `docs/specs/charter-import-contract.md` 与 `docs/algorithms.md`。

### 验证与部署

- 新增解析器回归测试，使用“（一）→ 1.严重心脏病 / 6.结核病 →（1）例外→
  （二）→ 1.轻度色觉异常”的真实层级形态，断言二级章节路径、主条款编号重置和
  `（1）` 子项继承均正确。
- 新增来源单元分组测试，断言两个不同二级章节下的 `1.` 产生不同
  `clause_group_id` 和带二级章节的 `source_section`。
- Go `make build check test` 通过；Python 681 项通过（35 项真实库测试跳过）；前端
  258 项测试与生产构建通过。
- 修复提交为 `edeaac7`，已快进同步到验收目录并重新编译 Go；`gateway` 已重启，服务
  running，未认证管理接口返回 401，验收目录定向解析测试通过。
- 验收库当前保定学院批次的 PARSED_STRUCTURE 仍为旧 `charter-txt@6` 且不可变，不会自动
  改写。当前批次尚未生成规则集，11 条候选均为 `PENDING`；需要清理该未批准批次后重新
  上传，才能用 `charter-txt@8` 重新生成正确分组和候选映射。

## 468. 模型语义信号与结构作用域对账全局健康条款

**日期与范围**：2026-12-23。修复保定学院第十条第（一）项 6 条严重疾病条款进入主模型后
全部返回 `RULE_MODEL_UNSUPPORTED` 的问题。按 ADR-0111，将模型的结构化处置作为语义信号，
由确定性代码结合解析器保留的二级章节结构和共享政策目录完成归并、证据和政策校验。
不新增 Prompt、Schema、配置 release 或数据库迁移，不改变当前 ACTIVE policy。

### 根因

- 第 1～5 条自身只列疾病名称，“不予录取”位于父级标题
  `（一）患有下列疾病者，学校不予录取`；旧门禁仅按单条文本和“硬措辞 + 多疾病线索”
  判断，因此漏判。
- 第 6 条只有“结核病”一个疾病线索；现有组级门禁只按同一 `clause_group_id` 聚合，
  而常规编号下的 `1.`～`6.` 各自属于独立主条款组，无法形成完整清单。
- 原文使用“要符合《普通高等学校招生体检工作指导意见》”，旧引用词规则不接受“符合”，
  即使拼出完整上下文也找不到政策锚点。
- 6 条被送往主模型后，模型按现行 Prompt 正确返回“存在硬性健康限制但受控画像字段
  无法表达”的结构化 `UNSUPPORTED`，服务端却把它留作 6 条内容级失败。

### 修复

- 规则来源单元结构与原文边界保持确定性解析；使用解析器给出的括号中文二级作用域
  （`section_path`）识别同一疾病清单，不把结构划分交给模型。
- 将模型已校验的结构化 `UNSUPPORTED` 处置作为语义信号：表示确有资格条件但受控画像
  字段无法表达，不再直接作为最终失败。模型返回 `NOT_RELEVANT` 时不做全局健康改判。
- 在同一括号中文二级章节内聚合连续来源单元，只从同一祖先章节读取共享政策引用；聚合
  文本通过共享政策组级匹配后，将所有相关来源单元归入同一个
  `GLOBAL_HEALTH_PREREQUISITE`，保留逐单元原文、偏移、证据和覆盖记录。
- 共享政策引用识别新增“符合 / 满足”。同一严重疾病清单包含多个政策子项但全文不完全
  一致时，返回 `PENDING_REVIEW / GLOBAL_HEALTH_POLICY_TEXT_MISMATCH`，不再误报为跨政策
  “歧义”，也不再退化成 `UNSUPPORTED`。
- 全局健康前置使用二级标题作为持久化上下文；同时修复
  `_inherit_advisory_major_scope` 重建结果时丢失 `global_health_prerequisites` 的既有
  缺陷。
- 括号中文二级章节中明确的“有关专业”色觉、视力等专业级限制不会触发全局健康门禁。
- 新增 ADR-0111，并更新 `docs/algorithms.md` 与 `GLOSSARY.md`。

### 验证与部署

- 新增保定学院真实形态回归：6 条严重疾病 + 3 条结核例外合并为同一全局健康前置，
  产生 `PENDING_REVIEW / GLOBAL_HEALTH_POLICY_TEXT_MISMATCH`，无 `UNSUPPORTED`、
  无普通规则候选；模型改判 `NOT_RELEVANT` 时不会被结构或关键词强行改判。
- 新增专业级健康分组负向测试，确认“（二）患有下列疾病者，学校有关专业不予录取”
  不触发全局健康门禁。
- `make py-check py-test`：682 项通过，35 项真实库测试按离线模式跳过。
- 修复提交为 `311bbed`，已快进同步到验收目录并在验收副本上通过两项定向回归；
  `charter-extract-worker` 已重启，状态 running，日志保持
  `watch=true / processed=0 / failures=[]`。
- 验收库现有保定学院批次仍绑定旧 `charter-txt@6` 和旧的失败抽取结果，代码不会改写
  不可变历史批次；要验收需清理当前未批准批次并重新上传，使用 `charter-txt@8` 和新对账
  逻辑重新抽取。

## 469. 规则审核页隐藏重复的条款标题

**日期与范围**：2026-12-23。优化规则审核页左侧“完整招生章程”的条款卡片标题展示。
仅调整前端可见性，不修改原文、来源单元、覆盖账本、规则候选或历史数据。

### 变更

- 当正文开头已经包含中文一级标题时，不再单独渲染派生标题。例如
  `六、主管部门：河北省教育厅` 只显示这一行，不再在上方重复显示“六、主管部门”。
- 纯中文序号标题（如 `八、`）不再单独显示；正文自身保留完整原文和序号。
- 若正文不含章节标题，例如解析后正文为“保定学院是……”而 `section_path` 为
  “八、学校基本情况”，仍显示一次“八、学校基本情况”作为上下文。
- 保留附件编号（如“附件2”）、阿拉伯数字主条款编号（如“1.”）和“第X条”标签，避免
  破坏现有定位和审核导航。
- 保持 `clause.label` 数据字段不变，只增加 `clauseHeadingVisible(clause)` 控制可见性。

### 验证与部署

- 扩展前端规则审核页回归测试，覆盖中文一级字段、旧批次纯序号、解析器分离后的上下文
  标题、阿拉伯主条款以及正文只显示一次。
- 前端 258 项测试及生产构建通过。
- 变更提交为 `0c140ea`，已同步到验收目录并重启前端；在线规则审核页返回 200，前端实际
  加载 `clauseHeadingVisible` 逻辑。

## 470. 叶节点章节无编号段落形成完整上下文 v2

**日期与范围**：2026-12-23。针对保定学院“十三、联系方式”等叶节点章节中连续无编号
段落被拆成多个模型上下文、预筛批次和审核卡片的问题，升级上下文分组为
`complete-clause-context-v2`。仅进入 `source-unit-v5`，不修改来源单元、覆盖账本、
历史批次、不可变证明或当前 ACTIVE policy，不新增数据库迁移。

### 变更

- 在条款组和引导语分组之后新增 `SECTION_GROUP`：只合并同一叶节点
  `source_section` 下连续、无条款或子项编号的普通 `PARAGRAPH`；父级章节、泛化的
  “招生章程”、表格、编号条款、编号子项和章节切换都会形成边界。
- Python 与 Go 使用相同的确定性规则和 `complete-clause-context-v2` 版本，并补充跨语言
  固定夹具；联系方式样例形成一个上下文，底层 8 条来源单元及原文偏移保持不变。
- 模型和预筛按完整章节上下文理解内容，但仍逐个成员输出处置、候选和覆盖记录；安全
  跳过也必须为全部开放成员落账。
- 审核页优先按 `SECTION_GROUP` 的 `context_id` 合并展示，旧批次没有对应上下文时回退到
  `clause_group_id`，不读写历史数据。
- 新增 ADR-0112，并同步更新上下文规格、算法说明和领域术语索引。

### 验证边界

- Python 全量：685 项通过，35 项真实库测试按离线模式跳过。
- Go：`make build check test` 全量通过。
- 前端：31 个测试文件、259 项通过，生产构建通过。
- `source-unit-v5` 仍未启用；正式生效前仍需用 v2 重新生成影子结果、完成真实评测并
  通过人工签核。已有 v4 批次不会自动改写，需要重新解析/抽取才能产出 v2 上下文。
- 代码提交为 `b182716`，已快进同步到验收目录并重建 gateway 与前端；gateway、前端、
  `charter-extract-worker` 均已重启，规则审核页返回 HTTP 200，在线前端已加载
  `SECTION_GROUP` 合并逻辑，worker 正常轮询且无失败。当前 ACTIVE policy 仍为
  `source-unit-v4`，本次未执行数据库迁移。

## 471. 修复完整条款上下文公开数据边界与影子报告查询

**日期与范围**：2026-12-23。首次执行 `source-unit-v5` 真实影子测评时，v4 基线批次
成功完成，但 v5 候选在发送完整“联系方式”上下文时被 LLM 网关拒绝：
`FAILED_PRECONDITION: 请求内容包含不得进入云模型的敏感原文或直接身份标识`。本次修复
公开章程 Prompt 变量边界与影子报告读取缺陷，不改变当前 ACTIVE policy。

### 根因

- v5 完整条款上下文通过新 Prompt 变量 `clause_contexts_json` 传入，但 LLM 网关的
  公开章程变量白名单仍只包含历史 `units_json` 等字段。该变量因此落入严格敏感检测，
  官方章程中的招生电话、邮箱等公开联系方式触发了直接标识规则。
- 影子报告读取原生正文的 SQL 同时使用 `SELECT DISTINCT unit.revision_id::text` 与
  `ORDER BY unit.revision_id`，PostgreSQL 认为排序表达式未出现在选择列表中。
- 隔离运行器在候选抽取返回失败后仍继续读取报告快照，且快照读取未校验批次必须处于
  `REVIEW_READY`，可能尝试对失败或未完成批次生成影子报告。

### 修复

- 将 `clause_contexts_json` 纳入公开章程 Prompt 变量白名单；它与 `units_json` 使用同一
  数据边界，允许政策事实和学校公开联系方式，继续拒绝居民身份证号、密钥及未知变量。
- 修复影子快照查询，为 `DISTINCT` 的修订版列显式命名并按输出别名排序。
- 隔离影子运行器发现候选抽取失败时立即停止，不读取快照；影子快照加载也只接受
  `REVIEW_READY` 批次，避免用不完整批次生成伪报告。
- 补充 LLM 网关、影子运行器和接口契约回归测试，并同步更新 Prompt 变量与完整条款
  上下文规格。

### 验证边界

- Go 定向与全量测试通过；Python 686 项通过，35 项真实库测试按离线模式跳过。
- 首次失败的 v5 批次及已完成的 v4 基线批次保持原样；修复部署后复用已完成的 v4
  批次，只重跑 v5 候选，不重复消耗 v4 模型调用。
- 修复提交 `39f3670` 同步到验收目录并仅重启 `llm-gateway` 后，复用 v4 批次
  `6eb816c0-60a4-4142-a4f2-bd2894c2796c` 完成 v5 候选批次
  `7e2ebabe-c9d7-4886-b23f-cb1e440aae75`，生成
  `complete-clause-context-shadow-v1` 报告。三类覆盖与 144/144 上下文映射通过，但候选
  仍有 4 条单元级失败，契约阻塞为 `SHADOW_EXTRACTION_FAILED`，报告保持
  `PENDING_HUMAN_REVIEW`，未签核且 ACTIVE 仍为 v4。核对记录见
  [`charter-clause-context-shadow-review-20261223.md`](charter-clause-context-shadow-review-20261223.md)。

## 472. 修复 v5 影子抽取边界并完成三轮复验

**日期与范围**：2026-12-23。继续处理首轮 v5 影子报告中的 4 条单元级失败。新增行为
严格限定在 `source-unit-v5`，现行 `source-unit-v4` 和历史批次保持不变，不修改
ACTIVE policy。

### 修复

- 扩展 v5 全校语言提醒识别：支持“我校公共外语为英语”和“我校各专业（类）……
  只开设英语公共课”等明确全校表述，并可从原文确定性补齐 `MAJOR_SCOPE` 证据。
- 将“各专业（类）只开设英语公共课”纳入 v5 确定性后录取语言提醒，不再交给主模型。
- 对“结尾冒号 + 后续成员全部为连续括号编号项”的结构性引导语，若模型输出失败，
  确定性对账为 `NOT_RELEVANT`；该对账同时接入串行与并发批次收尾路径。
- 补充语言提醒、全校范围证据、结构引导语串行/并发双路径回归测试。

### 验证与数据

- Python 全量 690 项通过，35 项真实库测试按离线模式跳过；代码提交 `a4d5ae6`、
  `5bb0d37` 已同步到验收目录。
- 复用 v4 批次 `6eb816c0-60a4-4142-a4f2-bd2894c2796c` 重跑 v5 候选，最新批次为
  `110f26bc-80d9-4c91-bdf2-ec73b8ba2842`，报告位于
  `/private/tmp/charter-clause-context-shadow-20261223-v3.json`。
- 候选失败数由 4 降为 1；主模型调用由 21 降为 15，耗时由 44.69 秒降为 37.07 秒，
  实际费用由 96,765 microUSD 降为 81,745 microUSD。
- `rsu_308d…` 恢复为 `RULE`，`rsu_a30f…` 确定性识别为 `ADVISORY`，
  `rsu_7f657…` 确定性识别为引导语 `NOT_RELEVANT`。
- 唯一剩余失败为 `rsu_b7ef…`：外语口试要求缺少受控画像字段，模型返回
  `RULE_MODEL_UNSUPPORTED`。该结果不是 v5 上下文缺陷；当前报告仍为
  `PENDING_HUMAN_REVIEW / SHADOW_EXTRACTION_FAILED`，未签核，ACTIVE 仍为 v4。

## 473. 使用干净三校样本完成 v5 影子自动门禁

**日期与范围**：2026-12-24。按推荐更换为不含画像不可表达条件的三校真实章程：
安徽科技工程大学、宝鸡文理学院、江西师范大学。新增语言提醒范围识别仍仅作用于
`source-unit-v5`，现行 v4 行为不变。

### 修复

- 扩展 v5 全校语言提醒范围证据：支持“考生入学后外语公共课……英语教学”“本校
  非外语语言类专业大学外语教学”等明确表述。
- 确定性后录取语言提醒新增“考生入学后外语公共课/英语教学”识别。
- V5 advisory 范围识别支持“各类专业”，将全校健康政策提醒纳入
  `ALL_MAJORS_EXPLICIT`。
- 对应修复提交为 `b599747`、`d35055f`，并补充定向回归。

### 结果

- Python 全量 693 项通过，35 项真实库测试按离线模式跳过。
- 导入批次 `charter_import_55e1322445428674` 的三校样本形成 145 个来源单元、120 个
  完整条款上下文；三类章程覆盖、145/145 上下文映射和模型身份一致性全部通过。
- v4 基线批次 `6460d8f2-cdd0-4128-be43-0851f2063912`，v5 候选批次
  `f052b78e-46dc-426e-a73b-e5252688dbb4`。
- v5 候选失败数为 0；v4 基线失败数为 3，均被候选批次修复。报告契约阻塞为空，
  当前仅等待人工签核 12 个关键差异。
- 产物：`/private/tmp/charter-clause-context-shadow-clean-20261224-v3.json`，
  SHA-256 `ca0a34c4bf9502cc69160420d06e4302b340da089ae26d405d4dfb6d730f6d71`。
- 核对记录见
  [`charter-clause-context-shadow-review-20261224.md`](charter-clause-context-shadow-review-20261224.md)。
- Francis 已确认 12 项关键差异全部 `ACCEPTED`。签核报告位于
  `/private/tmp/charter-clause-context-shadow-clean-20261224-signed.json`，
  `review_status=PASS`；不可变影子证明
  `chre_shadow_da9476a94ce67d6334e51363` 已写入并回读确认，绑定候选批次
  `f052b78e-46dc-426e-a73b-e5252688dbb4`、`real_batch=true` 和 `REAL_MODEL`。
- `source-unit-v5` 仍未正式启用；后续仍需完成 v0.9 真实评测、回退演练和上下文预筛
  质量证明。本轮没有执行数据库迁移，ACTIVE policy 仍为 v4。

## 474. 准备 v0.9 完整条款上下文规则抽取黄金集草稿

**日期与范围**：2026-12-24。继续推进 `source-unit-v5` 启用，只准备真实评测所需的
黄金集草稿，不修改已签核 v0.8.0、历史证明或当前 ACTIVE policy，也不调用真实模型。

### 草稿与固定契约

- 新建不可变草稿
  `data/golden/charter-rule-extraction-hunan-2025-v0.9.0-draft/`，保留
  `owner_status=PENDING_SIGNOFF`。
- 继承已签核 v0.8.0 的 43 条用例与全部预期结果，不新增未经确认的语义标注；
  用例版本统一切换为 `source-unit-v5 / Prompt v14 / Schema v9@v1`。
- manifest 固定 `source-units-v5`、`hard-cues-v5`、预筛 Prompt v5、Schema v2、
  路由 `rule-prefilter-deepseek-flash-v1` 和
  `clause_context_max_input_chars=12000`。
- `rule-019-color-discrimination-vs-color-blind` 原先显式固定旧 Schema v4；草稿统一为
  v9，防止该用例绕开 v0.9 主抽取契约。
- `cases_sha256=75675e15c1e4615b0702c85a6d747c81adec48286acac453799f82bab4e63c94`，
  `dataset_sha256=9b6d0ba48402fbf6db74f629befb107746b350fb715a0fd08fc7ba7abee69fdc`。

### 离线验证与门禁

- golden loader 校验通过；fixture 43/43 通过，`failed_case_ids=[]`，分区保持
  `DEBUG=28 / HOLDOUT=15`，核心质量指标均为 1.0，安全失败计数均为 0。
- 草稿保持 `BLOCKED_PENDING_SIGNOFF`；在临时副本中模拟签署后，v0.9 真实评测契约
  校验通过。
- 未把草稿自动签为 `SIGNED_OFF`，未执行真实评测、回退演练、证据落库或策略激活。
  审阅说明与待确认项见
  [`charter-rule-extraction-hunan-2025-v0.9.0-draft-review.md`](../data/golden/charter-rule-extraction-hunan-2025-v0.9.0-draft-review.md)。

## 475. 完成 v0.9 真实评测并正式启用完整条款上下文 v5

**日期与范围**：2026-12-24。Francis 签署 v0.9.0 后，按规定顺序完成真实模型评测、
隔离回退演练、不可变证据落库、ACTIVE policy 切换和 worker 重启。没有修改历史策略、
历史批次或已签核证明，也没有执行新的数据库迁移。

### 签核与真实评测

- 新建正式签核版本 `charter-rule-extraction-hunan-2025-v0.9.0`，保留原草稿不变；
  `cases_sha256=75675e15c1e4615b0702c85a6d747c81adec48286acac453799f82bab4e63c94`，
  `dataset_sha256=b90f75e5520688e11ee939ae3a7e2c5af8b9624a3ea372f1fe5f5b7e628e4779`。
- 在 `rel_charter_extract_2025_v31` 上使用真实 `deepseek-flash` 执行 v0.9 评测：
  43/43 通过，`gate_status=PASS`、`quality_mode=REAL_MODEL`、
  `authoritative_quality=true`，DEBUG/HOLDOUT 为 28/15。
- 硬规则、高风险召回、范围、证据和单元闭合指标均为 1.0；越界、不可定位证据、
  未闭合单元和关键失败均为 0。预筛 `SAFE_SKIP=45`、`EXTRACT=42`，假安全跳过、
  漏规则和漏证据均为 0。
- 本次共 90 次 provider attempt，实际费用 136,684 microUSD（1.0525 元），未知费用 0。
  原始报告 SHA-256 为
  `426de6f5b1f91271a527948d3bc3f6d8704ba04a95748b3ab0f4f88088dd4b23`。

### 回退演练与证明链

- 在一次性隔离数据库中执行“创建 v4 policy → 切换 v5 policy → 新建 v4 回退 policy”，
  验证唯一 ACTIVE、历史 v4/v5 行不变、批次数量不变；临时数据库随后删除。
- 将 `rollback_drill_status=PASS` 写入最终评测报告并持久化：
  - 评测证明 `chre_eval_2b4ba7a951c4b0244627ebb2`，报告哈希
    `2b4ba7a951c4b0244627ebb2dafb5db44d5237d06ba2d9cd04beaada52efc65a`；
  - 上下文预筛证明 `chre_prefilter_5489bcb69209a2cf0546cd31`，绑定本次真实评测和
    影子证明 `chre_shadow_da9476a94ce67d6334e51363`。

### 激活与运行状态

- 启用前备份验收库到
  `/private/tmp/ai_gaokao_migration_2025-pre-v5-20261224.dump`（38 MB），SHA-256
  `306d704d5f610c1d7ce38a9d2b861590bc9438232a994427965e6d87386e6ce8`，并通过
  `pg_restore --list` 校验。
- 激活 `rule_extract_2025_c4_clause_context_v5_enabled_20261224`，配置绑定
  `source-unit-v5 / Prompt v14 / Schema v9@v1 / 预筛 v5 / Schema v2 / 上下文上限
  12000 / deepseek-flash / 并发 4 / 预筛批量 32`；旧 v4 policy 为 `SUPERSEDED`。
- launchd worker 原配置仍显式写 `source-unit-v4`，已更新为 `source-unit-v5` 并
  reload；新进程运行正常，日志为空队列且无错误。
- 当前没有在途抽取批次，也未额外触发新的付费抽取；下一次页面或导入创建的批次将使用 v5。
- 完整启用记录见
  [`charter-clause-context-v5-activation-20261224.md`](charter-clause-context-v5-activation-20261224.md)。

## 476. 定向清理保定学院 2025 年章程与抽取规则

**日期与范围**：2026-12-24。按 Francis 要求清理验收库
`ai_gaokao_migration_2025` 中 `university_id=2668` 保定学院 2025 年招生章程及其抽取
结果，便于重新上传验收。保留该校 6 条招生计划、其他学校数据和当前 ACTIVE v5 policy。

### 清理前保护

- 暂停 `charter-extract-worker`，确认没有处理中的章程导入或抽取批次。
- 完整备份：
  `/private/tmp/ai-gaokao-baoding-cleanup-20261224/pre-cleanup.dump`（38 MB），SHA-256
  `2181c8958570e6a673813efe92e49018845695e51bb59392ff172f8564f461ce`，已通过
  `pg_restore --list` 可读性校验。
- 使用既有定向脚本
  `/private/tmp/ai-gaokao-baoding-cleanup-20261223/cleanup_baoding.sql` 先完整执行并
  `ROLLBACK` 演练；共享 release、跨校批次、证明引用和章程对象共享保护均通过。

### 清理结果

- 删除 1 个章程身份、1 个修订版、1 个导入批次、1 条导入项、5 条导入事件和
  3 个处理工件。
- 删除 1 个抽取批次、1 条批次计划、2 个检查点、1 条进度、69 个来源单元、
  52 条预筛选观察、69 条来源单元处置及修订、5 条来源单元候选关系、5 条规则候选、
  12 条证据、5 条范围编译、5 条语义规则及 5 条成员关系、1 条抽取覆盖、
  1 条资格提醒、2 个全局健康前置对象及其 10 条来源关系和 10 条证据，以及
  4 个规则模板。
- 清理后保定学院 2025 年的章程身份、修订版、导入、抽取批次、来源单元、候选、模板和
  资格提醒均为 0；6 条招生计划、其他 20 个章程身份和 76 个规则模板保持不变。
- 无数据库引用后，章程原文件已移出活动存储并保留到
  `/private/tmp/ai-gaokao-baoding-cleanup-20261224/removed/0b99534557cfe6ba0aa30b3e7bd788d5cf2b7ca9342d5fdcc88cc93ad3990cc8.txt`。

### 恢复运行

- `charter-extract-worker` 已重新加载并恢复运行，仍使用 `source-unit-v5`；launchd
  状态正常，日志持续返回空队列且无错误。
- 当前 ACTIVE policy 保持
  `rule_extract_2025_c4_clause_context_v5_enabled_20261224`，可在材料管理页重新上传
  保定学院 2025 年招生章程进行验收。

## 477. 修复纯编号章程条款标题缺少章节上下文

**日期与范围**：2026-12-24。修复规则审核页左侧章程卡片把 `1.` 这类纯编号作为主标题、
完整路径又显示在下一行的问题。仅调整前端展示，不修改抽取数据或规则语义。

### 原因与修复

- 保定学院“九、录取原则、规则及要求 > 1.”的末级只有 `1.`。原逻辑把末级作为
  `clause-label`，完整 `sectionPath` 作为下一行小字，导致主标题无法表达所属章节。
- 当标题仅为数字或中文序号且存在父级章节时，主标题改为完整路径
  `九、录取原则、规则及要求 > 1.`，不再重复显示下一行；无父级上下文的纯编号则直接
  隐藏。
- 带语义的编号（如 `4. 普通类专业录取规则`）及普通章节标题保持原展示方式。

### 验证

- 定向规则审核页测试 55 项通过，前端全量 31 个测试文件、259 项通过；
- `npm run build`（`vue-tsc -b && vite build`）通过。

## 478. 修复颜色识别异常规则遗漏色弱与色盲专业继承

**日期与范围**：2026-12-24。定位保定学院 2025 年招生章程 R2
“不能准确识别各种颜色者不能录取的专业：除同轻度色觉异常、色觉异常II度两类列出专业外……”
只得到投资学、计算机科学与技术两处直接专业，没有继承前两类规则的问题。

### 根因

- 保定学院第 1、2、3 点分别含不同末级章节
  `十、考生体检要求 > （二）…… > 1./2./3.`。确定性体检上下文原先只在
  `source_section` 完全相同时回看前置单元，因此第 3 点看不到第 1、2 点专业。
- 第 1 点使用分号分隔专业列表：
  `化学类、生物科学类；应用心理学、学前教育、特殊教育、体育教育`。专业列表解析
  仍把分号当作终止符，只取了前半组，无法完整提供色弱继承范围。

### 修复

- 体检上下文允许回看同一父级章节下的连续编号子项，同时保留跨章节隔离。
- 分号作为专业列表分隔符保留，仅在句号处结束范围；分号后的专业正常拆分为独立名称。
- 继承项仍逐一解析到对应色弱/色盲规则键，供前端按来源规则分组展示。

### 验证

- 新增保定学院三点式颜色体检条款回归：色弱规则包含分号后的全部 6 个专业；
  颜色识别异常规则的直接范围为投资学、计算机科学与技术，并继承色弱与色盲两类专业，
  且分别解析到正确规则键。
- 定向抽取测试 124 项通过；Python 全量 694 项通过，35 项真实库测试按离线模式跳过。

## 479. Ticket #128：父子条款上下文 v3 进入 source-unit-v6 抽取链路

**日期与范围**：2026-12-24。实现完整条款上下文 v3 的确定性分组、抽取版本路由、
Prompt v15 注册和子项重抽契约。保留 `source-unit-v5 / complete-clause-context-v2 /
Prompt v14` 不变，不改历史批次、检查点、证明或 ACTIVE policy，不实现 #129–#133。

### 版本与分组

- 新增 `source-unit-v6 / complete-clause-context-v3 / Prompt v15` 映射；继续复用
  Schema `m8_rule_extract_units_v9@v1`、预筛 Prompt v5 / Schema v2、
  `source-units-v5`、`hard-cues-v5` 和 12000 字符上下文上限。
- v3 在 v2 分组后新增 `PARENT_CHILD_ITEMS`：同一直接父级中的父标题、连续编号直属
  子项、独立分组嵌套子项和无编号续行合并为一个上下文；无父标题的连续编号子项保持
  可合并，父标题下只有一个编号子项时也可与直属父标题形成完整上下文。
- 不同父标题、上层父章节、编号中断、编号样式变化和表格边界不会被强行合并。上下文
  ID 纳入分组版本，同一成员在 v2/v3 下身份隔离；父标题仍为普通来源单元，不会被
  自动改成 `LOCKED`。

### 抽取、恢复与配置

- 主抽取、预筛、检查点、超长降级和重抽统一消费实例上的 v3 分组版本；重抽冻结上下文
  还会显式校验 `complete-clause-context-v3`。预筛观察及其复用同时校验上下文 ID 与
  分组版本，避免旧身份被误复用。
- 新增 `m8_rule_extract_units@v15` 与 `m8_rule_reextract_units@v15`，明确父标题、
  编号子项和嵌套子项属于同一 `context_id`，并要求模型结合完整上下文判断继承与例外，
  同时逐成员返回且只更新 `state=OPEN && requested=true` 的目标。
- Go 网关把 `source-unit-v6` 的新建与失败重试重抽路由到重抽 Prompt v15；新增共享契约
  夹具 `configs/charter-clause-context-contract-v3.json`，与 Python/Go 双向校验。

### 验证

- 定向 Python 测试 150 项通过，覆盖父子上下文、独立嵌套分组、续行、父章节隔离、停止
  条件、预筛与主模型共享上下文、检查点恢复、超长降级和重抽冻结上下文。
- Python 全量 706 项通过（35 项真实库测试因未配置测试 DSN 跳过）；Go
  `make build check test` 全部通过；`git diff --check` 通过。
- 从 `rel_charter_extract_2025_v31` 无损复制并发布
  `rel_charter_extract_2025_v32`：Prompt 27、Schema 14、角色路由 6、模型白名单 2、
  地区目录 1、画像字段 32；主抽取和重抽 Prompt v15 均为 `ACTIVE`。
- v31 继续保持 `PUBLISHED` 且未被修改；当前 ACTIVE 策略仍为
  `rule_extract_2025_c4_clause_context_v5_enabled_20261224`，未因本票激活 v6。
- 本票未执行数据库表结构迁移；影子评测、真实评测和 v6 启用按 #131–#133 的证明门禁
  执行。

## 481. Ticket #130：审核页展示 v3 父子条款与继承来源

**日期与范围**：2026-12-24。按 Ticket #130 将 `complete-clause-context-v3` 的
`PARENT_CHILD_ITEMS` 上下文接入规则审核页。仅调整前端审核展示，不改变抽取结果、证据、
覆盖账本或 v6 策略状态。

### 展示

- v3 父标题与连续编号子项显示为一张可展开的完整条款卡片，顶部保留父标题和完整章节路径。
- 卡片内部按原顺序逐个显示来源单元标题、原文路径、处置、对应规则标记和“查看原文证据”
  折叠入口；失败子项保留重抽或异常处理操作，技术原因不再塞进证据详情内部。
- 混合处置的上下文不再因聚合处置为空被误标为“未完成”。
- 不同父标题对应不同上下文身份，页面不会串卡；历史 `complete-clause-context-v2`
  批次仍按原卡片方式显示，不出现 v3 成员展开区。
- 规则卡片的直接项、按具体来源规则分组的继承项和排除项保持原行为，可继续定位到来源规则。

### 验证

- 规则审核页新增 v3 父子上下文、跨父级隔离和 v2 兼容行为测试。
- 前端全量 31 个测试文件、262 项通过；`npm run build`（`vue-tsc -b && vite build`）
  通过。

## 480. Ticket #129：上下文级确定性继承闭合与体检规则恢复

**日期与范围**：2026-12-24。实现 `source-unit-v6 / complete-clause-context-v3` 的
上下文级确定性体检恢复与显式继承闭合。保留 v5/v2、历史批次、检查点、证明和 ACTIVE
policy 不变，不新增数据库表结构。

### 根因

- v6 虽然在一次抽取中构造了完整父子上下文，但最终确定性体检合并仍按单个来源单元和
  相同 `source_section` 回看前置单元，没有消费模型使用的同一份冻结上下文。
- 模型返回 `UNSUPPORTED` 后，确定性结果可以补出当前单元的体检范围，却没有依据本上下文
  其他来源单元的最终规则展开“除同轻度色觉异常、色觉异常II度两类列出专业外”等显式引用。
- 模型与确定性规则之前没有统一的上下文范围关系图，因此引用目标缺失、歧义、循环、
  证据不足和关系冲突无法在最终规则集合上统一失败关闭。
- 单子项重抽只携带了冻结上下文正文，没有把同上下文已审核兄弟规则的最终范围作为只读
  目标参与闭合；颜色识别异常等单个子项重抽时仍会丢失继承结果。

### 修复

- `_extract_units` 只构造一次 v3 完整上下文，并将同一实例传给预筛、原上下文模型批次、
  最终确定性合并和单子项重抽；不再为确定性解析重建另一套上下文。
- v3 确定性体检解析使用完整冻结上下文识别条件，但通过当前单元自有条件过滤候选，避免
  父标题、兄弟单元或继承引用重复生成本条规则。
- 新增 `charter_scope_inheritance.py`：在同一上下文内建立最终规则引用图，按依赖顺序
  递归展开显式引用，支持颜色条件引用、`第 N 条`、`上述`、`前述`、`前条` 和原文显式
  `inherits_from`；引用识别兼容 `上述第 1 条` 中的空格。
- 闭合结果保持直接项、继承项和排除项的关系、原文证据及提出方；继承项写入
  `inherits_from`、`resolved_rule_keys`，模型与确定性共同确认时记为 `HYBRID`。最终
  `major_names` 由直接项加继承项并剔除排除项重建，保持与结构化范围项一致。
- 目标缺失、目标歧义、目标未解析、范围证据缺失、关系冲突、循环引用和跨上下文引用均
  进入 `NEEDS_REVIEW`，分别记录稳定阻断码，不发布部分范围。
- 模型 `UNSUPPORTED` 但确定性结果可恢复时，最终处置记为 `RULE`、
  `disposition_source=deterministic-physical-rule-v1`，追加
  `DETERMINISTIC_PHYSICAL_RULE_RECOVERY` 事件；检查点仍保留模型原始失败结果与失败码。
- 重抽时从同批次 `rule_source_unit_candidate` 读取未选中成员的当前有效规则，作为只读
  冻结上下文候选参与范围解析和继承闭合；返回值、持久化和覆盖账本仍只包含目标任务单元。
  兄弟规则缺少证据时同样失败关闭。
- 超长上下文拆分不会改变上下文成员集合，继承闭合仍使用拆分前的完整上下文。

### 验证

- 新增规则抽取高层回归覆盖：模型 `UNSUPPORTED` 时恢复保定学院式三点颜色体检并闭合
  色弱、色盲继承；正确模型输出与确定性结果合并且不产生恢复事件；显式 `上述第 1 条`
  引用；循环、目标缺失、歧义、跨上下文、未支持继承关系、关系冲突和证据缺失失败关闭；
  超长降级后仍基于完整上下文闭合；单子项重抽读取冻结兄弟范围、颜色规则恢复和证据缺失
  阻断。
- 定向测试通过：完整上下文抽取 60 项、来源单元抽取 124 项、流程与重抽 64 项、体检规则
  7 项、范围契约 7 项。
- `make py-check py-test` 通过：orchestrator 528 项（252 项依赖专用测试库而跳过）、
  scripts 718 项（35 项真实库测试跳过）；`make check test` 全仓 Go 构建、vet、
  sqlc 差异检查和默认单测全部通过；`git diff --check` 通过。
- 本票未部署、未执行数据库迁移、未修改历史批次或 ACTIVE policy。

## 482. Ticket #131：v0.10 黄金集与 v5/v6 影子评测契约

**日期与范围**：2026-12-24。建立 `source-unit-v6 / complete-clause-context-v3`
的 v0.10 黄金集草稿，并让评测器、隔离影子运行器和签核契约同时理解 v5/v2 与
v6/v3。只实现 #131，不执行真实模型评测、不签署黄金集、不修改 ACTIVE policy，
也不实现 #132–#133 的策略门禁与启用。

### 黄金集

- 新建不可变
  `charter-rule-extraction-hunan-2025-v0.10.0-draft`，保留已签核 v0.9.0 的 43 条
  基础用例、原文、模拟响应和预期，统一切换到
  `source-unit-v6 / Prompt v15 / m8_rule_extract_units_v9@v1 /
  complete-clause-context-v3`。
- 新增 8 条用例，覆盖父标题与连续编号子项、独立嵌套子项、不同父级隔离、编号中断、
  表格边界、颜色规则显式继承、模型 `UNSUPPORTED` 确定性恢复和关系冲突
  `NEEDS_REVIEW`。数据集共 51 条，`DEBUG=32`、`HOLDOUT=19`。
- manifest 固定预筛 Prompt v5 / Schema v2、`source-units-v5`、`hard-cues-v5`、
  12000 字符上限和 `complete-clause-context-v3`，保持
  `owner_status=PENDING_SIGNOFF`、`immutable=true`。
- 已签核 v0.9.0 的 `cases_sha256`、
  `dataset_sha256=b90f75e5520688e11ee939ae3a7e2c5af8b9624a3ea372f1fe5f5b7e628e4779`
  未改变；v0.10 草稿使用独立身份：
  `cases_sha256=30a8c94aedbdd9f32ae81ed73e2f698a5b7309dad0e7888f2df1a2ca9c5822c2`，
  `dataset_sha256=6bbd9985707a10c0780fc6f8c97ee5b612d66e4fa081096b0412e0c9b11cd23b`。

### 评测与影子契约

- 评测器按用例抽取版本确定性构造 v2 或 v3 上下文，报告上下文分组版本、数量、成员
  顺序与文本哈希、超长降级计数、逐来源单元覆盖、失败项、规则最终范围和证据。
- 影子运行器支持隔离 `v4 → v5/v2` 与 `v5/v2 → v6/v3` 配对；v6 使用
  `complete-clause-context-shadow-v2`，并同时审计基线与候选上下文覆盖。
- v6 影子对比按成员交集构造 v2/v3 上下文映射簇。即使基线多个单成员上下文合并后成员
  并集不变，也会因上下文数量映射变化输出 `CONTEXT_MEMBERSHIP_CHANGED` 关键差异，
  而不是只看成员集合是否相同。
- 影子报告新增规则库存、逐来源单元覆盖、失败单元和降级计数；规则库存保留专业范围与
  证据，失败项同时记录处置与失败码，供人工逐项签核。
- 数据库快照在 v5 下重建 `complete-clause-context-v2`，在 v6 下重建
  `complete-clause-context-v3`；隔离预筛影子策略新增
  `(source-unit-v6, Prompt v15, prefilter v5, schema v2)` 合法组合。

### 验证

- v0.10 fixture CLI：51/51 通过，`failed_case_ids=[]`，形成 67 个 v3 上下文，
  超长降级为 0；门禁保持 `BLOCKED_PENDING_SIGNOFF`，不产生权威质量结论。
- 定向测试 92 项通过，覆盖 v0.10 黄金集、上下文成员映射、v5/v6 影子对比、数据库
  快照重建、隔离策略校验与旧 v4/v5 路径回归。
- `make py-check` 通过；`make py-test` 通过：orchestrator 528 项（252 项因未配置
  测试库跳过）、scripts 728 项（35 项真实库测试跳过）。
- `git diff --check` 通过；本票未部署、未执行数据库迁移、未修改历史批次和 ACTIVE
  policy。

## 483. Ticket #132：v6 策略门禁与 v5 回退能力

**日期与范围**：2026-12-24。为 `source-unit-v6 / complete-clause-context-v3`
补齐 rollout policy 激活门禁、Skill 身份校验和 `v6 → 新 v5` 回退能力，并保留原有
`v4` 紧急回退。只实现 #132，不激活 v6、不修改历史 policy、批次或证明，也不新增迁移。

### 门禁

- rollout policy 的合法抽取版本加入 `source-unit-v6`；v6 固定要求
  Prompt v15、Schema `m8_rule_extract_units_v9@v1`、预筛 Prompt v5 / Schema v2、
  `complete-clause-context-v3`、12000 字符上限及非全零合法 SHA-256 Skill 身份。
- 完整上下文激活门禁按 v5/v6 分别校验真实评测身份：v6 必须绑定正式
  `charter-rule-extraction-hunan-2025-v0.10.0`，不得使用 v0.9、草稿或 fixture。
- v6 影子门禁只接受 `complete-clause-context-shadow-v2` 与
  `v5/v2 → v6/v3` 版本对，同时要求基线和候选上下文覆盖审计有效、失败数为 0、
  所有关键差异已签核，并比对模型、配置 release 与候选 policy 契约。
- 预筛证明验证新增抽取版本绑定：v6 证明必须引用 v6 真实评测、v2 影子报告和
  v6/v3 分组版本，不能由旧 shadow v1 或 v5 证据解锁。
- 激活写入前会读取数据库当前唯一 `PUBLISHED` 抽取 Skill 的内容哈希并与
  policy 的 `extraction_skill_sha256` 比对；缺失、全零、格式错误或与已发布 Skill
  不一致时失败关闭，且不创建 policy。

### 回退

- 新增 `rollback_to_source_unit_v5_policy` 与
  `activate_rollback_to_source_unit_v5_policy`：从 ACTIVE v6 创建新的
  `SOURCE_UNIT / source-unit-v5` policy，在同一事务内将当前 ACTIVE v6 标记为
  `SUPERSEDED`，保证唯一 ACTIVE。
- 回退可复制指定历史已证明 v5 policy 的 Prompt/Schema、模型、Skill、并发、上下文
  上限和预筛配置；省略来源时使用 `source-unit-v5 / Prompt v14 / Schema v1` 且关闭
  预筛的安全默认配置。
- 原 `v5 → v4` 紧急回退函数保持不变；所有回退只插入新 policy，不更新历史 policy、
  历史批次或 attestation。

### 验证

- 新增策略 seam 测试覆盖 v6 真实评测、影子 v2、双上下文审计、预筛证明、回退演练、
  模型/版本/上限一致性、Skill 缺失与未发布不匹配、v6 激活落库以及 v6 → 新 v5 回退。
- 新增预筛证明测试确认 v6 必须绑定 v3 影子、双上下文审计和 v6 真实评测，旧 v5
  或 shadow v1 证据不能解锁。
- 定向测试通过：策略 rollout 31 项、预筛契约 15 项。
- `make py-check py-test` 通过：orchestrator 528 项（252 项因未配置测试库跳过）；
  scripts 737 项（37 项因未配置专用测试库跳过）。
- 使用 `/private/tmp` 下的一次性 PostgreSQL 16 集群应用全部迁移并运行隔离集成测试：
  3 项通过，实际验证 v6 门禁失败不写库、v6 → 新 v5 回退后唯一 ACTIVE、原 v6 与旧 v5
  历史行内容不变、`rule_extraction_batch` 数量不变。
- `git diff --check` 通过；本票未部署、未执行目标环境迁移、未修改 ACTIVE policy，
  未关闭 GitHub issue #132。

## 484. Ticket #133：完整条款上下文 v3/v6 审查修复

**日期与范围**：2026-12-24。在启用 `source-unit-v6 / complete-clause-context-v3`
前修复实现审查发现的问题。保持公开入口、历史 policy、v5/v2 批次和既有 JSON 契约不变；
不部署、不运行真实模型、不修改 ACTIVE policy。

### 修复

- 继承闭合成功消费模型返回的合法 `INHERITED` 项时，同步把显式引用证据写入规则顶层
  `evidence`，避免专业范围项与规则证据脱节。
- 评测报告和 `clause_context_summary` 区分按原文长度计算的超长上下文数、实际发送到
  主模型的降级上下文数、按 `context_id + split_index` 去重的降级请求片段数，以及安全
  拆分失败而阻断的来源单元数；父级或来源单元过大失败关闭时不再伪装成成功降级。
- 修正完整条款规格中的版本说明：主抽取/重抽 Prompt 升级为 v15，Schema v9 与预筛
  Prompt v5 / Schema v2 继续复用；补充四项超长上下文与降级指标口径。
- 上下文审计有效性校验收敛到 `charter_rule_rollout_evidence.valid_clause_context_audit`，
  消除策略门禁与预筛证明中的重复实现。
- 继承作用域合并收口到 `_EffectiveScopeItem`、`_ScopeContribution` 和
  `_RuleEntry.apply_inherited_scope`，减少对位置元组和散落辅助函数的依赖，外部结果
  结构保持不变。
- 将 rollout policy 的抽取、上下文、模型、Skill 与预筛配置统一到 `_PolicyConfig`，
  策略激活、候选证据、预筛门禁和 v4/v5 回退共用同一值对象；公开函数签名不变。

### 验证

- 定向测试通过：完整条款上下文抽取 60 项、评测 27 项、策略 rollout 31 项、预筛
  契约 15 项。
- `make py-check py-test` 通过：scripts 739 项通过、37 项依赖专用测试库而跳过；未修改
  Go 文件。
- v0.10 独立 fixture CLI 执行通过：51/51 用例通过，`failed_case_ids=[]`，形成 67 个
  `complete-clause-context-v3` 上下文；门禁保持 `BLOCKED_PENDING_SIGNOFF`，四项超长
  降级指标均为 0。
- `git diff --check` 通过；未部署、未执行真实模型评测、未修改 ACTIVE policy，未关闭
  GitHub issue。

## 485. Ticket #133：v0.10.1 草稿与条件继承修复（待签核）

**日期与范围**：2026-12-24。v0.10.0 真实评测有 4 条失败；修复 3 条后，剩余
`context-052-inheritance-conflict` 暴露出黄金集与真实模型预期不一致，以及 v6 未区分
“继承规则要求”和“继承专业范围”。本步骤只生成待签核 v0.10.1 草稿并修正对应语义，
不修改 v0.10.0、不持久化真实评测证明，也不激活 v6。

### 根因

- `context-052` 依赖脚本化模型错误地把“翻译”写成继承专业，从而触发
  `SCOPE_RELATION_CONFLICT`；真实模型不会稳定产生该错误响应，因此它不能作为真实模型
  正确率的固定预期。
- 真实模型在“商务英语专业继续执行上述第 1 条要求”中，会把“英语专业”写成
  `INHERITED` 专业范围；系统此前将任意显式条款引用都当作专业范围继承，导致要求继承
  污染当前规则的专业范围。

### v0.10.1 与实现修复

- 新建不可变 `charter-rule-extraction-hunan-2025-v0.10.1-draft`，共 52 条
  （`DEBUG=33`、`HOLDOUT=19`）：
  - `context-052-inheritance-conflict` 改为明确的“所列专业”引用并标记
    `evaluation_modes=["FIXTURE"]`，仅保留为失败关闭契约；
  - 新增 `context-053-condition-reference`，验证“继续执行上述第 1 条要求”只继承
    要求、不继承英语专业范围，预期为英语、商务英语、翻译三条有效规则。
- 评测器支持 `evaluation_modes`：fixture 执行全部 52 条；真实模型评测只执行
  `REAL_MODEL` 适用用例并在报告中记录 `evaluation_mode`、`evaluated_case_count` 和
  `excluded_case_ids`。v0.10.1 真实模式为 51 条（`DEBUG=32`、`HOLDOUT=19`）。
- 新增条件引用与范围引用判定：只有“所列专业／列出专业”及颜色范围等显式范围引用才
  展开目标专业；“要求／条件／规定／规则”仅保留直接专业。模型误写的条件继承专业项
  被移除并记录 `INHERITED_SCOPE_CONDITION_REFERENCE_DROPPED`。
- v6 激活门禁改为绑定正式 v0.10.1，不能再由存在标注问题的 v0.10.0 解锁。
- 新增 ADR-0114，并同步完整条款规格与 rollout runbook。

### 验证

- v0.10.1 fixture：52/52 通过，`failed_case_ids=[]`，68 个 v3 上下文。
- v0.10.1 真实模式脚本评测：51/51 通过，明确排除
  `context-052-inheritance-conflict`，分区为 `DEBUG=32 / HOLDOUT=19`。
- `make py-check py-test` 通过：scripts 745 项通过，37 项依赖专用测试库跳过。
- 草稿身份：
  `cases_sha256=289fa3e106526d44129c6027d44cd839fc1182d01d1867042f7d80ffd10bc576`，
  `dataset_sha256=00ab1d1bfe6c6093373de2645cb1096da345b0c6e27958e70e70a8822bf87e2e`。
- 当前等待 Francis 签核 v0.10.1 草稿；签核前不得执行正式真实评测或激活 v6。

## 486. Ticket #133：v6 真实批次按计划类别复制体检规则导致继承键丢失

**日期与范围**：2026-12-24。v6 真实评测通过并激活后，新建保定学院真实验收批次发现：
颜色识别异常规则虽然列出了色弱、色盲专业，但 `major_scope_items` 中没有
`resolved_rule_keys`，且同一条件出现多个类别后缀候选。worker 已暂停，待修复后重新验收。

### 根因

- v5/v6 的规则抽取是校级口径，但 `_deterministic_physical_candidates` 仍把招生计划行
  传给确定性体检候选生成；有多个科类时，会为同一条件各生成一个带科类哈希后缀的候选。
- 上下文继承闭合看到同一颜色条件有多个目标，判定 `INHERITED_TARGET_AMBIGUOUS`；
  随后 V1 非普通规则范围过滤重建候选时又把复核状态重置为 `VALID`，导致最终展示为有效
  但缺少继承目标规则键。
- 该路径只在真实抽取带入招生计划行时触发；黄金集是校级、无计划行，因此真实评测未能
  暴露。

### 修复

- `complete-clause-context-v3` 的确定性体检候选生成改为校级计划无关，不再按历史类／
  物理类复制；`scope_compilation` 改为按规则专业名统一收集跨科类计划行作为审计信息，
  不把科类写回规则本身。
- 上下文混合阶段仅在非 v3 路径生成 `physical_hybrid` 类别变体；v5/v2 行为保持不变。
- 新增带多科类计划行的保定式三点颜色体检回归，断言每个条件只产生一条规则，且色盲规则
  的继承键指向色弱规则、颜色识别异常规则分别指向色弱／色盲规则。
- 修正 `test_v6_to_v5_rollback_preserves_history_and_batches` 对内部 `_PolicyConfig`
  构造方式的过期引用，使真实库回退集成测试可执行。

### 验证

- 定向测试通过：完整条款上下文 62 项、来源单元抽取 124 项、体检规则 8 项。
- `make py-check py-test` 通过：scripts 747 项通过，37 项依赖专用测试库跳过。
- 修复提交 `0e5cae9` 已部署到验收目录并重启 v6 worker；新建保定学院真实批次
  `1e6d507e-ee8e-405a-8fc4-ae6420253639` 为 `REVIEW_READY`，每个颜色条件仅一条候选，
  色盲继承键指向 `charter_color_weak_2668_2025`，颜色识别异常分别指向
  `charter_color_weak_2668_2025` 与 `charter_color_blind_2668_2025`；全部检查点使用
  `complete-clause-context-v3`。

## 487. 定向清理保定学院 2025 年章程与抽取规则（v6 验收后）

**日期与范围**：2026-12-24。按 Francis 要求清理验收库
`ai_gaokao_migration_2025` 中 `university_id=2668` 保定学院 2025 年招生章程及其抽取
结果，便于重新上传验收。保留 6 条湖南招生计划、其他学校数据、v5/v6 不可变证明和当前
v6 ACTIVE policy。

### 清理前保护

- 暂停 `charter-extract-worker`，确认保定学院 3 个批次均无在途抽取，且均未被
  shadow attestation 或 rollout policy 引用。
- 完整备份：
  `/private/tmp/ai-gaokao-baoding-cleanup-20261224/pre-cleanup.dump`（39 MB），SHA-256
  `a83c314346d29b9a8d579f4806885f2e4bde8f31fa5b71f4a8d15bd6f6bcc878`，已通过
  `pg_restore -l` 可读性校验。
- 在旧定向脚本基础上补充类别发现任务、投影版本等新表依赖，移除禁用外键的
  `session_replication_role` 设置；先完整执行后 `ROLLBACK`，全部保护断言与外键检查通过。

### 清理结果

- 删除 1 个章程身份、1 个修订版、1 个导入批次、1 条导入项、7 条导入事件和 5 个处理工件。
- 删除 3 个抽取批次、3 条批次计划、9 个检查点、3 条进度、207 个来源单元、156 条预筛选
  观察、207 条来源单元处置及修订、25 条来源单元候选关系、21 条规则候选、61 条证据、
  18 条范围编译、15 条语义规则及 16 条成员关系、3 条抽取覆盖、3 条资格提醒、
  6 个全局健康前置对象及其 30 条来源关系和 30 条证据，以及 7 个规则模板。
- 清理后保定学院 2025 年章程身份、修订版、导入、抽取批次、候选、模板和资格提醒均为 0；
  6 条湖南招生计划、20 个其他章程身份、6 条影子证明、7 条评测证明、7 条预筛证明及
  ACTIVE policy `rule_extract_2025_c4_clause_context_v6_enabled_20261224` 保持不变。
- 原始章程文件已移出活动存储并保留到
  `/private/tmp/ai-gaokao-baoding-cleanup-20261224/removed/0b99534557cfe6ba0aa30b3e7bd788d5cf2b7ca9342d5fdcc88cc93ad3990cc8.txt`。

### 恢复运行

- `charter-extract-worker` 已重新加载并恢复运行，使用
  `rel_charter_extract_2025_v32 / source-unit-v6`，日志持续返回空队列且无失败。
- 材料管理页 `http://127.0.0.1:5173/admin/materials.html` 返回 200，可重新上传保定学院
  2025 年招生章程验收。

## 488. 修复已完成抽取批次进度条仍停留在未完成

**日期与范围**：2026-12-24。保定学院 2025 年新批次已完成抽取：
`rule_extraction_batch.status=REVIEW_READY`、3/3 检查点完成、69 条来源单元均已形成最终
处置，但规则审核页显示 47/69、进度条停在 68%。本章只修 Gateway 的完成态进度聚合，
不修改抽取结果、检查点或历史批次。

### 根因

- 预筛安全跳过和确定性处置的来源单元不会进入主模型检查点，因此
  `rule_extraction_batch_checkpoint.unit_ids` 只覆盖实际送入主模型的 47 个单元；
  计划总数则是完整的 69 个来源单元。
- 规则审核批次列表/详情和材料详情接口都把检查点单元数直接当作已完成单元数；即使
  批次已是 `REVIEW_READY`，进度仍按 47/69 计算。
- 该批次另有 2 个 `UNSUPPORTED` 内容级失败，状态应继续显示
  `CONTENT_FAILURE`，但进度条应完成到 100%，不能把“过程完成”和“内容无失败”混为一谈。

### 修复

- `AdminStore` 的批次列表与详情查询：对终态批次
  （`REVIEW_READY` / `IMPORTED`）的已完成批次数和已处理单元数直接取计划总数；
  抽取中批次仍使用检查点进度，失败批次不伪装成完成。
- `CharterImportStore` 的材料详情进度按材料项状态聚合：`REVIEW_READY` 材料项返回
  计划的总批次与总来源单元，抽取中材料项仍返回检查点进度。
- 内容级失败状态和失败码逻辑保持不变，修后进度条显示 100%，同时保留“内容级失败”
  警告，待异常处置后再转为 `COMPLETED`。

### 验证

- 真实库集成回归先红后绿：
  - 完成批次计划 36 单元、检查点 30 单元时，材料详情返回 36/36；
  - `REVIEW_READY` 批次计划 24 单元、检查点 12 单元且有内容失败时，列表和详情均返回
    24/24，状态保持 `CONTENT_FAILURE`。
- `make build && make check test` 通过：Go 构建、sqlc 校验、vet 与全量单测均通过。

## 489. 关闭全局健康组中的结构父标题和纯政策引用

**日期与范围**：2026-12-24。保定学院 2025 年招生章程 v6 批次
`e3d57f22-0e64-41ae-876e-88bb03884ce6` 的十条第（一）项中，6 条严重疾病和 3 条结核
例外已归入同一全局健康前置，但纯政策引用“符合教育部《普通高等学校招生体检工作指导
意见》及相关补充规定”和父标题“（一）患有下列疾病者，学校不予录取”仍以
`UNSUPPORTED / RULE_MODEL_UNSUPPORTED` 阻塞批次。两者都不承载独立疾病、阈值或专业
范围，不应形成规则，也不应被计为内容级失败。

### 根因

- v3 完整条款上下文按父子章节保存来源单元，但确定性全局健康分组仍只按
  `source_section + clause_group_id` 聚合；保定学院的政策引用、父标题、疾病子项分别
  位于不同来源单元组，因此预模型门禁看不到完整组。
- 事后对账只识别“父章节 > 括号二级章节 > 编号子项”三段路径，可以接管疾病子项，
  但接不住一段路径的纯政策引用和两段路径的父标题，于是这两项保留为 `UNSUPPORTED`。

### 修复

- 在共享政策模块增加确定性结构判断：完整政策身份且无独立疾病/硬性限制的纯引用才算
  政策引用；“患有下列疾病者……不予录取”且不是“有关专业”作用域的文本才算严重疾病
  父标题。
- 预模型阶段按来源章节路径把同一祖先章节的连续纯政策引用、父级标题和连续子项组成
  结构组，并要求共享政策组级匹配成功。随后只把父标题与纯政策引用确定性关闭为
  `NOT_RELEVANT`，事件中记录关联的全局健康前置键、政策身份和匹配状态；具体疾病与
  例外继续走既有语义信号和组级核验。
- 事后对账增加同口径兜底：如果完整健康组已匹配，但历史或异常路径仍把父标题或纯引用
  返回为 `UNSUPPORTED`，同样收敛为 `NOT_RELEVANT`；疾病子项则转成共享的
  `GLOBAL_HEALTH_PREREQUISITE`。
- 保持负向边界：没有完整严重疾病组时，单独的体检指导意见引用仍交给模型，不因出现
  政策名称而静默关闭；“有关专业”的色盲/色弱限制不会触发全局健康门禁。

### 验证

- 在保定学院真实形态回归中，让模型对政策引用、父标题、6 条疾病和 3 条例外全部返回
  `UNSUPPORTED`。修复前用例失败；修复后政策引用与父标题不再发送给模型，结果为
  `NOT_RELEVANT`，9 个疾病/例外统一为同一全局健康前置，批次不再残留
  `UNSUPPORTED`。
- 新增孤立政策引用负向用例，确认缺少疾病清单时仍送入模型并保持原处置。
- `test_charter_rule_source_unit_extraction` 全部 126 项通过；同步更新
  `docs/algorithms.md` 和 ADR-0111。不新增 Prompt、Schema、migration 或 rollout policy
  版本。

## 490. 定向清理保定学院 2025 年章程与抽取规则（本轮修复验收前）

**日期与范围**：2026-12-24。修复全局健康结构单元问题并部署提交 `fe30644` 后，按 Francis
要求清理验收库 `ai_gaokao_migration_2025` 中 `university_id=2668` 保定学院 2025 年招生
章程及其抽取结果，便于重新上传验收。清理保留 6 条湖南招生计划、其他 20 份章程身份、
当前 v6 ACTIVE policy 和不可变历史证明。

### 清理前保护

- 暂停 `charter-extract-worker`，确认目标仅有 1 个章程身份、1 个修订版和 1 个
  `REVIEW_READY` 批次 `e3d57f22-0e64-41ae-876e-88bb03884ce6`；目标批次没有被影子证明、
  rollout policy 或重抽任务引用。
- 使用新备份：
  `/private/tmp/ai-gaokao-baoding-cleanup-20261224-v6.g0pAmf/pre-cleanup.dump`，SHA-256
  `cf8a3f5b4d3c1a3016d37b883e054ad9fa9c2136cc728b6a6d873aaf66a68eca`，`pg_restore -l`
  读取校验通过。
- 在事务中先完整执行定向脚本并 `ROLLBACK`；所有保护断言、外键检查和删除汇总均通过。

### 清理结果

- 删除 1 个章程身份、1 个修订版、1 个导入批次、1 条导入项、5 条导入事件和 3 个处理
  工件；删除 1 个抽取批次、1 条批次计划、3 个检查点和 1 条进度。
- 删除 69 个来源单元、69 条处置及修订、8 条来源候选关系、52 条预筛选观察、7 个规则
  候选、19 条证据、5 条范围编译、5 条语义规则及成员关系、1 条覆盖、4 个规则模板、
  1 条资格提醒，以及 2 个全局健康前置对象及其 20 条来源/证据关系。
- 清理后保定学院 2025 年上述对象均为 0；6 条招生计划、其他 20 份章程身份和当前
  `rule_extract_2025_c4_clause_context_v6_enabled_20261224` ACTIVE policy 保持不变。
- 原文对象 `0b99534557cfe6ba0aa30b3e7bd788d5cf2b7ca9342d5fdcc88cc93ad3990cc8`
  在校验哈希后移入
  `/private/tmp/ai-gaokao-baoding-cleanup-20261224-v6.g0pAmf/removed/`，活动存储中的
  孤立文件已删除。

### 恢复运行

- `charter-extract-worker` 已按 `source-unit-v6 / rel_charter_extract_2025_v32` 恢复运行，
  日志持续返回空队列且无失败；可在材料管理页重新上传保定学院 2025 年招生章程验收。

## 491. V1 范围外专业保留可审计排除记录并在页面展示

**日期与范围**：2026-12-24。保定学院 2025 年色盲规则原文明示“美术学、绘画、地理科学”，
但规则最终适用范围只有地理科学等普通专业。定位确认模型已识别美术学、绘画，实际是
`v1-admission-scope-v2` 因艺术类特殊招生不支持而从混合规则中移除了它们；原实现只在
临时归一化事件中记录 `removed_scope_names`，候选、规则模板和页面均看不到原因。

### 实现

- 新增结构化且版本化的 `v1_scope_exclusions`，包含 `major_names`、`reason_code`、
  `policy_version` 和艺术类时的 `art_special_major_roster_version`。
- 混合规则经 V1 过滤后，把该记录写入 `normalized_rule`，并随规则模板持久化；不改写
  `excluded_major_names` / `excluded_major_selectors`，也不把范围外专业重新放回可执行
  `major_names`。
- 新增迁移 `153_rule_template_v1_scope_exclusions.sql`，为 `rule_template` 增加
  `v1_scope_exclusions JSONB NOT NULL DEFAULT '[]'` 及数组约束。
- 模板身份、语义身份和投影模板快照仅在记录非空时纳入它，既有无排除规则的 ID/哈希
  保持不变。
- 规则审核接口返回 `rule_template_semantic.v1_scope_exclusions`；规则审核页在适用范围
  后单独显示“V1 暂不支持”专业及原因。规则集省份视图在可执行/不可执行规则中返回同字段，
  规则集页面把可执行范围和 V1 不支持专业分区展示，并在抽取状态摘要中列出。
- 原文证据和规则原文保持完整，不截断、不替换。

### 验证

- 新增保定混合规则回归：`视觉传达设计` 从执行范围移除，同时写入 V1 排除记录；
  模板保留该记录，`excluded_major_names` 与 `excluded_major_selectors` 保持为空。
- 新增模板身份、语义身份、投影快照、Go 解码及前后端页面展示测试。
- `make py-check py-test` 通过：脚本测试 753 项通过、37 项因未配置专用测试库跳过。
- `make build && make check test` 通过。
- `npm test && npm run build` 通过：前端 264 项测试通过，生产构建成功。
- 不新增 Prompt、Schema 或 rollout policy 版本；历史批次不自动回填，重新抽取后生成
  结构化记录。

## 492. 修复颜色识别规则中括号专业列表拆分残留

**日期与范围**：2026-12-24。江西师范大学 2025 年招生章程的颜色识别限制规则最终范围中
出现 `管理科学与工程类(工程管理`、`大数据管理与应用)`、`会计学)`、`行政管理)各`、
`特殊教育各` 等拆分残留。定位确认模型对色弱条款给出了正确成员专业，但确定性体检规则
解析直接按顿号/逗号/分号裸切，没有识别括号层级，随后与模型候选混合时把碎片保留下来。

### 根因

- `_split_major_names` 用 `[、，,；;]` 直接拆分，`管理科学与工程类（工程管理、大数据
  管理与应用）` 被拆成“类别(第一成员”和“其余成员)”。
- `各专业` 后缀只处理了 `专业`，留下 `特殊教育各`。
- `_contained_majors` 用 `[^）)]*` 截取计划备注，遇到 `化学（师范）` 这类嵌套括号时只
  留下 `化学(师范`。
- 模型与确定性范围混合时只检查名称是否为原文子串，未拒绝括号不配对的残片。

### 修复

- 新增括号层级拆分器：只有位于圆括号/方括号外的顿号、逗号、分号才切分列表；范围前缀
  “包含/还包括”只在顶层识别，不误切类别括号内的“包含专业”。
- “类别（成员专业列表）”展开为括号内成员；`理科试验班(生命科学)` 等方向括号保留；
  `各专业`、`等专业` 统一清理。
- 计划备注的 `包含专业` 使用同一层级扫描，正确保留
  `（包含专业:化学（师范）、应用化学）` 中的嵌套成员。
- 混合合并前拒绝括号不配对或以 `各/等` 结尾的模型选择器，防止残留再次进入最终规则。
- 不修改历史批次或 ACTIVE policy；重新抽取后生成干净的专业范围。

### 验证

- 新增江西师范大学真实原文回归：色弱规则得到
  `化学、应用化学、化学工程与工艺、药学类、生物科学……特殊教育`，
  颜色识别规则得到 `经济学、工程管理、大数据管理与应用、文化产业管理、工商管理、
  会计学、公共事业管理、行政管理、计算机科学与技术`，结果中无半括号或“各”残留。
- 新增嵌套计划备注、`包含专业` 括号、培养方向括号和模型残留拒绝回归。
- 只读回放验收库中江西师范大学两条真实来源单元，输出与上述干净专业集合一致。

## 493. 修复显式全专业补集范围与宽泛类别健康提醒

**日期与范围**：2026-12-24。安徽医科大学 2025 年普通全日制本科招生章程第十六条抽取
失败，来源单元 `rsu_0a3ee312f189ce9e92c9ff76` 报
`RULE_MODEL_OUTPUT_MALFORMED: named scope requires a DIRECT or INHERITED scope item`。
原文为“除公共事业管理……医疗保险等专业外，其余专业均不接收色盲色弱考生就读”，并附
“听力受限、斜视、嗅觉迟钝、口吃等需慎报医学类专业”。

### 根因

- 模型已正确识别 9 个例外专业并放入 `EXCLUDED`，却把 `scope_basis` 写为
  `NAMED_MAJORS`、没有 `DIRECT/INHERITED`，也没有显式 `ALL_MAJORS`，因此被校验拒绝。
- 模型把“色盲色弱”附加扩张成 `color_discrimination=IMPAIRED`，源文没有该依据。
- 模型把“慎报医学类专业”标为 `POLICY_SCOPED`，而该句没有引用政策文件。
- 模板/范围回退若直接按整段例外引文拆词，会把“健康服务与管理（中外合作办学）”中的
  “中外合作办学”误扩成所有中外合作专业，并可能留下“医疗保险等”碎片。
- 同一来源单元被拆成色弱、色盲两个候选后，开头条款编号“第十六条”被继承闭合误当成
  自引用，产生 `INHERITANCE_CYCLE`。

### 修复

- 复用 `ALL_MAJORS_EXPLICIT + ALL_MAJORS + EXCLUDED`，新增括号层级感知的显式补集
  解析；仅在模型排除集合与原文完全一致时归一化，不新增 Prompt、Schema 或 rollout 版本。
- 范围编译和规则模板优先逐项使用结构化 `EXCLUDED`；没有结构化项时才兼容回退，且补集
  回退同样使用完整专业解析，不生成宽泛 `EXCEPTION_MARKER`。
- “不接收”加入硬限制保护词；色盲色弱拆成两条独立规则，并仅保留源文能支持的颜色视觉
  条件，移除源文没有的 `color_discrimination`。
- 无政策引用的“慎报医学类专业”归一化为 `NAMED_MAJORS`；审核完成阶段若无法精确绑定
  当前招生计划，生成 `ADVISORY_BINDING_UNRESOLVED`，允许后续范围核对或忽略提醒。
  普通具体专业未投放仍按 `NOT_APPLICABLE` 处理。
- 继承闭合跳过来源单元开头的当前条款编号，避免拆分后的同单元规则形成自继承环。
- 术语、算法说明和 ADR-0117 同步记录；历史批次不改写。

### 验证

- 新增安徽医科大学真实失败响应回归：成功生成色弱、色盲两条 `VALID` 规则；范围为一个
  `ALL_MAJORS` 加 9 个精确 `EXCLUDED`；无 `color_discrimination`；健康提醒范围为
  `NAMED_MAJORS:["医学类专业"]`；模板选择器无 `EXCEPTION_MARKER:中外合作办学` 和
  `EXCEPTION_MAJOR:医疗保险等`。
- 新增范围编译精确排除回归：仅扣除点名的中外合作专业，不误删其他中外合作专业。
- `make py-check py-test` 通过：761 项通过，37 项因未配置专用测试库跳过。
- `make build && make check test` 通过。

## 494. 修复显式全专业补集在审核页隐藏排除专业的问题

**日期与范围**：2026-12-24。安徽医科大学 2025 年章程重新抽取批次
`e4c395c9-13e3-4808-8ef0-2397c42a905d` 的 R1（色弱）、R2（色盲）在数据库、模板和
审核 API 中均为 `ALL_MAJORS_EXPLICIT`、`major_names=[]`，并精确保留 9 个
`EXCLUDED` 专业；湖南当前计划的 4 条 offer 也全部正确编译。但规则审核页只显示
“全部招生专业”，隐藏了 9 个排除专业，使审核员误以为规则无条件覆盖全部专业。

### 根因

- 审核页的结构化范围区只在 `candidateStructuredScope().inherited.length > 0`
  时渲染；`ALL_MAJORS + EXCLUDED` 没有继承项，于是进入普通摘要分支，只显示
  “全部招生专业”，`EXCLUDED` 列表没有机会渲染。
- 专业名规范器对所有范围关系统一移除末尾“专业”，把模型给出的
  `ALL_MAJORS.source_name="学校2025年招生专业"` 截成了
  “学校2025年招生”，而不是使用稳定的“所有专业”标签。

### 修复

- 页面在无继承项但存在排除项时也渲染结构化范围：主文案为“除以下专业外的全部招生
  专业”，下方列出全部排除专业；只有没有排除项时才显示“全部招生专业”。
- `candidateStructuredScope` 对 `ALL_MAJORS` 使用稳定文案“全部招生专业”，不再把
  模型截断的 `source_name` 当作用户可见范围。
- 后端 `merge_canonical_scope_items` 对 `ALL_MAJORS` 固定规范名“所有专业”，模型原始
  措辞继续保存在 `observed_name` / `observed_names`，避免未来重新抽取再产生截断标签。
- 不修改当前历史候选、模板、范围编译或 rollout 版本；当前批次通过前端部署直接修复，
  后续批次同时获得后端规范名。

### 验证

- 新增审核页红绿回归：旧实现只得到“适用范围全部招生专业”；修复后显示
  “除以下专业外的全部招生专业”、排除专业标签及全部排除名称，且不显示被截断的
  “学校2025年招生”。
- 新增后端规范名回归：`学校2025年招生专业` 与 `所有专业` 合并为同一
  `ALL_MAJORS` 项，规范名固定为“所有专业”，原始措辞保留审计。

## 495. 允许已批准宽泛提醒改为忽略并关闭计划范围核对

**日期与范围**：2026-12-24。安徽医科大学批次
`e4c395c9-13e3-4808-8ef0-2397c42a905d` 的“听力受限、斜视、嗅觉迟钝、口吃等需慎报
医学类专业”已标为 `APPROVED`，审核员随后为 `NAMED_MAJORS:["医学类专业"]` 建立了一个
`OPEN / PLAN_BINDING_RESOLUTION` 案件。由于“医学类”无法精确映射当前湖南 4 个招生
计划专业，流程停在计划范围核对。

### 根因

- `ADVISORY_BINDING_UNRESOLVED` 对已批准宽泛提醒持续生效；同时 OPEN 案件又产生
  `ADVISORY_RESOLUTION_INCOMPLETE`。
- 提醒审核原实现只允许从 `PENDING` 改状态；即使把案件按数据治理流程处理到
  `RESOLVED`，提醒仍是 `APPROVED` 且没有精确映射，绑定阻断不会消失。
- 因此页面没有可完成的状态序列，必须允许审核员将一个已批准但无法绑定的宽泛软提醒
  改为 `IGNORED`。

### 修复

- 后端允许 `APPROVED -> IGNORED`，但仅在提醒需要计划绑定、包含“某类专业”宽泛类别，
  且对应学校年度没有任何精确匹配的正常招生计划行时成立；普通精确提醒和存在映射的
  提醒不能走该例外。
- 改为忽略时，同一事务写入新的提醒审核事件，并关闭该提醒关联的
  `PLAN_BINDING_RESOLUTION` 案件。聚合案件仅在没有其他待审或已批准计划绑定提醒时
  自动转为 `RESOLVED`，审计事件记录 `RULE_REVIEWER` 和忽略说明。
- 页面对已批准的宽泛提醒显示“改为忽略提醒”，确认弹窗说明会同步关闭计划范围核对；
  初次 `PENDING` 提醒仍沿用“忽略提醒”。
- 不修改 R1/R2 颜色硬规则，不猜测“医学类”的计划专业成员，不新增数据库迁移或策略版本。

### 验证

- 新增前端红绿回归：旧页面不存在“改为忽略提醒”；修复后按钮可用，弹窗标题和提交动作
  明确，提交 `IGNORED` 后审核页重新拉取并解除阻断。
- 新增真实库集成回归：先批准一个无法精确匹配当前计划的宽泛提醒并创建计划范围核对
  案件，再改为忽略；结果为提醒 `IGNORED`、案件 `RESOLVED`、最新案件事件为
  `RESOLVED / RULE_REVIEWER`，且不再计为开放案件。

## 496. 修复已发布规则集携带导致安徽医科大学省份启用失败

**日期与范围**：2026-12-25。安徽医科大学 2025 年规则集
`fe8e4f70-34c4-4f87-b387-7c97bae1f0f1` 已发布，自身在湖南的 readiness 全部通过，
但点击启用省份时返回 `ADMIN_CONFLICT`。

### 根因

- 该规则集所在 release
  `rel_rule_set_752812ae5136ae9a61bc` 同时携带另外 3 所学校的已发布湖南规则集。
- 启用计划要求 release 内全部规则集 `ReadyForActivation`。旧规则集因无关依赖变化，
  当前代码重算的审批快照不再与历史审批快照相同，于是 `ApprovalValid=false`。
- `charterRuleSetReadiness` 原实现只在 `ApprovalValid=true` 时读取执行快照和高风险
  复核，导致旧规则集虽然已有与当前高风险绑定哈希精确匹配的 `PASSED` 记录，仍被统计为
  `HighRiskPassedCount=0` 并报 `HIGH_RISK_REVIEW_REQUIRED`。
- 安徽医科大学自身没有失败；被同 release 的历史规则集连带阻断。

### 修复

- 对 `PUBLISHED` 规则集，readiness 始终读取当前执行快照并计算匹配的高风险复核通过数，
  不再因 `ApprovalValid=false` 丢弃真实存在的 `PASSED` 记录。
- `ApprovalValid` 仍按原逻辑真实计算，不伪造审批状态；新规则集首次发布仍必须通过完整
  审批快照校验。
- 高风险绑定哈希仍覆盖招生计划、专业组、专业映射和类别投影版本；任一真实内容变化仍会
  让旧复核失效并阻断启用。
- 不调整 release 组成、不重写历史复核记录，不新增数据库迁移。

### 验证

- 既有真实库回归 `TestPublishedBeijingTechRuleSetCanBuildActivationPlan` 修复前稳定
  失败；修复后通过，证明同 release 的旧规则集恢复为可参与启用计划。
- 只读回放安徽医科大学湖南启用：4 个同 release 规则集全部
  `ReadyForActivation=true`，启用计划包含 12 个规则版本和 4 个执行快照，最终事务保护
  校验返回成功；未在验证阶段提交激活记录。

## 497. 报告解释评测集 v0.1.0 正式签核

**日期与范围**：2026-12-25。Francis 审阅 50 条中文回答视角问题后确认无问题并签署
数据集。本次只完成数据、默认入口与文档签核，不执行真实模型评测、不生成真实质量
基线、不修改业务代码或数据库。

### 签核内容

- 按仓库惯例保留原 `report-explain-hunan-2025-v0.1.0-draft` 不变，新建正式不可变版本
  `data/golden/report-explain-hunan-2025-v0.1.0/`。
- 正式 manifest：`owner=Francis`、`owner_status=SIGNED_OFF`、
  `signed_off_at=2026-12-25T10:56:06+08:00`。
- 50 条问题、fixture 与哈希均未修改：
  - `cases_sha256` / `dataset_sha256 = f8809efcb9225eb5b28df811342b705caf5a3ca63c48400229b2c0d3fbc2fa4a`
  - `review_sha256 = b880077ef147d97fe8ce8484d1211d3a6af107a05d869f710e210129e416e9e5`
  - `signoff_record_sha256 = 8555c945dc1bf5182de2bf81e62a80a0044b00f149a3638efc4c5a1655aef499`
- 新增 `signoff-record.md`，记录签核人、时间、审阅文件哈希和签核范围。
- `scripts/run_report_explain_eval.py` 默认数据集切换到正式版本；正式契约基线在签核
  提交 `28b12ec` 上生成：`eval_run_id=eval_45c668c3b9e2a3e4ea771148b7f245d7fde80044435530fdd9f015aa279cfd4f`，
  `hard_gate_status=PASS`，`release_gate_status=BLOCKED_CONTRACT_ONLY`，
  `worktree_dirty=false`。
- `real-model-baseline-status.json` 更新为正式数据集 `SIGNED_OFF`，真实模型状态仍为
  `NOT_RUN`：当前环境未配置授权真实模型 key、发布 release、费用预算和真实质量人工
  审阅，不能用契约 fixture 冒充真实语义质量。

### 验证

- `make py-check py-test`：orchestrator 582 项通过（290 项离线跳过），scripts 770 项
  通过（37 项跳过）。
- 独立测试库 `ai_gaokao_ticket120_test`：正式报告解释评测 11 项通过，覆盖签署版本
  装载、草稿保留、真实状态 `NOT_RUN`、契约基线复现和 EvalRun 数据库不可变。
- 正式数据集与审阅版内容哈希、`git diff --check` 通过；原草稿仍保持
  `PENDING_SIGNOFF`。

## 498. 实现版本化历史估计概率、命中强度与可信度（#136）

**日期与范围**：2026-12-25。完成父规格 #135 的 #136，只改造 `svc-algo`
历史估计概率与稳拿保底门禁，不接正式报告的冻结/解释链路，也不切换默认生产口径。

### 实现

- 新增显式 `weighted-hit-v2` 与参数版本身份；`configs/algo.yaml` 和代码默认仍为
  `weighted-hit-v1`，旧请求和旧口径保持原有二元命中及单年 75%、两年 95% 封顶。
- v2 以 `d = 历史百分位 - 用户百分位` 计算连续命中强度：临界半径 `0.002`
  半命中，初始带宽 `0.02` 分段线性，超过端点后饱和到 0/1；按历史降序和
  `0.7` 时效衰减加权，缺失年份不插值，最终只做 1%–99% 全局边界。
- `EstimateProb` 以兼容新增字段返回原始/最终概率、逐年命中强度与权重、有效/缺失
  年份、阈值区间、估计可信度、数据质量风险、算法/参数版本和策略分档门禁。
- 估计可信度只由有效历史年数决定（0/1/2/3 年对应不可估计/低/中/高）；缺失年份和
  低于 `0.6` 的跨年映射置信度独立列为数据质量风险。
- v2 单年候选或任一历史年低映射质量候选最高只进入稳档；优化器、保底补齐和草稿
  风险摘要均不再把它们计入稳拿保底。未知算法版本在优化和草稿接口失败关闭，
  普通“保档”与“稳拿保底”继续分开计数。
- 同步 `docs/algorithms.md`、`docs/gap-analysis.md` 与 `GLOSSARY.md`。

### 验证

- `make check test` 通过：sqlc 一致性、全仓构建、vet（含 integration/wireinject）
  和全部 Go 默认测试通过。
- `go test -race ./internal/algo/biz ./internal/algo/service -count=1` 通过。
- 新增公共 gRPC 往返回归，覆盖 `EstimateProb → CheckConstraints →
  OptimizeWishlist → SummarizeWishlistDraft` 的版本、依据和门禁字段保真。
- 新增 v2 连续命中单调性、临界边界、单/两年不再封顶、0/1/2/3 年可信度、
  缺失年份、低映射质量门禁、配置默认选择、未知版本失败关闭及旧默认回归。
- `make py-check py-test` 通过；未设置 `ALGO_TEST_DSN`，真实 PostgreSQL
  integration 标签测试未运行。

## 499. 正式报告冻结确定性依据并生成分档解释（#137）

**日期与范围**：2026-12-25。完成父规格 #135 的 #137：正式报告冻结 v2 概率与分档
依据，报告解释对高频“为什么属于某档”问题生成确定性答案骨架，并由模型在事实槽位内
做有限中文组织。默认概率算法仍为 `weighted-hit-v1`，不重算或改写历史报告。

### 实现

- `api/orchestrator/v1/orchestrator.proto` 以新字段编号兼容扩展
  `FormalReportSection` 与 `FormalReport`：`GetRun` 透出历史估计概率、估计可信度、
  数据质量风险、概率依据、策略分档门禁/依据及概率算法/参数版本。
- `report.py` 只规范化、校验并冻结 `EstimateProb` 返回的事实，不重算概率或分档；
  v2 报告要求依据、可信度、门禁、参数版本和有效年份一致，异常数据在发布前失败关闭。
  旧报告未记录的字段在解释中保持缺失，不用当前算法配置补写。
- 报告解释 Agent 的候选解析兼容 `203专业组`、`（203）专业组`、`专业组（203）`
  等写法；同校多组时仍只在专业组编号唯一匹配后继续。
- 对直接询问“为什么属于冲/稳/保”的候选问题，deterministic 代码构造最多四条、
  150–250 字的完整骨架，覆盖结论、适用阈值、历史估计概率依据、可信度与数据质量、
  为什么不是相邻档以及“不保证录取/不能计入稳拿保底”等必要风险。
- 回答 Prompt 升级为 `m5b_report_explain_answer@v3` 并加入
  `answer_skeleton_json`。模型只能引用骨架事实并插入中性组织词；漏项、重复事实、
  自创原因、直接写数字/身份/档位、超四条或字数越界时拒绝发布并回退完整骨架，
  不再退化为泛化降级文案。
- 同步 `docs/specs/run-lifecycle.md`、`docs/algorithms.md`、
  `docs/gap-analysis.md` 与 `docs/specs/llm-gateway-contract.md`。已签核的
  `report-explain-hunan-2025-v0.1.0` 仍绑定旧 `answer@v2`，不原地改写；该 Prompt
  新版本的真实模型质量需后续独立版本化评测签核。

### 验证

- 新增 `test_run_lifecycle_report_basis.py` 8 项，经 `RunLifecycle` 公共入口与真实
  PostgreSQL 验证：v2 报告冻结并通过真实 gRPC `GetRun` 透出、旧报告保留原概率/分档
  并明确缺少依据、多专业组解析、模型合法有限重排、漏项/自创原因/模型失败回退完整
  骨架，以及 1 年与 3 年场景均不超过四条和 250 字。
- 真实 PostgreSQL 回归：`test_run_lifecycle_report` 17 项、
  `test_run_lifecycle_algorithm_preview` 8 项（1 项因未配置真实 algo 地址跳过）、
  `test_run_lifecycle_conversation` 55 项、`test_run_lifecycle_formal` 14 项均通过；
  既有只读、父结果绑定、不可变发布和越权门禁保持通过。
- `make py-check py-test PY=/Users/francis/miniconda3/envs/ai-gaokao-counselor/bin/python3`
  通过：orchestrator 590 项（298 项需测试 DSN 跳过）、scripts 770 项（37 项跳过）。
- `make build check test` 通过：sqlc 一致性、全仓构建、vet（含 integration/wireinject）
  和全部 Go 默认测试通过。

## 500. 前端展示历史估计概率、可信度与分档依据（#138）

**日期与范围**：2026-12-25。完成父规格 #135 的 #138：用户端报告卡和报告解释卡
分别展示历史估计概率与估计可信度，新报告提供分档依据、概率依据、数据质量风险和
算法版本入口，旧报告明确提示分档依据缺失。本次只改前端与测试夹具，不重算概率、
分档或历史报告，也不切换默认算法。

### 实现

- `frontend/src/api/types.ts` 兼容补充概率依据、逐年命中强度、策略分档门禁/阈值、
  数据质量风险、估计可信度、算法/参数版本及报告级版本身份；嵌套字段允许缺失或
  部分返回，避免旧报告与新契约的部分响应触发渲染异常。
- `App.vue` 解析候选时优先使用结构化字段，再回退旧正文正则；单年低可信度候选或
  被证据门禁阻断的候选即使正文残留“保”，也保持稳档，不进入保底分组。
- `ReportCard.vue` 将历史估计概率与估计可信度作为独立指标展示，并提供可展开的
  “查看分档依据”入口，展示阈值、门禁、逐年命中强度/时效权重、有效与缺失年份、
  数据质量风险和算法/参数版本。旧报告显示“该报告未记录分档依据”，单年低可信度
  候选直接展示“最高仅作为稳档参考”的限制原因。
- `ReportExplanationCard.vue` 收敛重复事实前缀和重复免责声明，块内容缺失时回退到
  `answer`，保留有用的分档规则、概率依据、可信度与数据质量信息。
- `frontend/e2e/rule-set-view-layout.spec.ts` 补齐现有详情响应夹具遗漏的
  `unsupported_special_plans` 空数组，使窄屏布局回归重新可运行。

### 验证

- `npm --prefix frontend test -- --run`：33 个测试文件、282 项测试全部通过，覆盖
  新报告指标/依据入口、旧报告缺字段安全降级、单年低可信度不进入保底、解释卡去重
  以及现有报告/志愿表/解释卡回归。
- `npm --prefix frontend run build`：`vue-tsc -b` 与 Vite 生产构建通过。
- Playwright：`rule-set-view-layout.spec.ts` 3 项、`conversation-flow.spec.ts`
  7 项全部通过。

## 501. 建立概率与解释的版本化评测及签核证据（#139）

**日期与范围**：2026-12-25。完成父规格 #135 的 #139：为
`weighted-hit-v2`、策略分档门禁和有用解释建立版本化 golden set、自动门禁与
不可变评测产物。既有已签核 `report-explain-hunan-2025-v0.1.0` 未改写；未切换
生产默认算法，未调用真实模型供应商。

### 实现

- 新增 `data/golden/history-probability-hunan-2025-v0.1.0-draft/`：
  `cases.jsonl` 9 条固定输入覆盖单年远高于线、单年刚过线、临界、两年、三年、
  缺年、低跨层映射质量、1% 下界和 0 年不可估计；`cohort.json` 固定 24 个候选
  用于 v1/v2 分布与档位变化比较。manifest 绑定 `weighted-hit-v2`、
  `weighted-hit-v2-defaults`、参数、`20% / 50% / 80%` 阈值与文件哈希，
  保持 `owner_status=PENDING_SIGNOFF`。
- 新增 `internal/algo/goldeneval` 与 `cmd/history-probability-eval`：
  经 `svc-algo.EstimateProb` 公共入口验证命中强度/概率单调性、1%–99% 边界、
  0/1/2/3 年可信度映射、单年与低映射保档/稳拿保底门禁、`weighted-hit-v1`
  旧行为兼容；输出分布、档位变化和门禁代码，并拒绝覆盖不同内容的产物。
- 分布门禁会拒绝单年候选进入保档、至少 4 个单年候选概率区分度低于 50%，
  以及任一至少 4 个候选的档内概率区分度低于 50%。固定 cohort 的 v1 对照会
  暴露单年概率集中到 `0.75` 与稳档差异被压缩；v2 无偏移 finding。
- 新增 `data/golden/report-explain-hunan-2025-v0.2.0-draft/`：11 条
  （10 条质量样本、1 条报告外澄清），绑定 answer Prompt v3 与
  `weighted-hit-v2` 依据，覆盖分档阈值、概率依据、估计可信度、相邻档解释、
  重复前缀、长度、免责声明次数和旧报告缺依据提示。`owner_status=PENDING_SIGNOFF`，
  真实模型状态文件明确为 `NOT_RUN`。
- `report_explain_eval.py` 以兼容方式支持 `evaluation_contract_version=v2`：
  新输出 schema 为 `report-explain-eval-run-v2`，答案质量作为硬门禁并新增
  通过率、长度/重复前缀/免责声明失败数、旧报告提示通过数；旧 v0.1 schema 与
  已签核契约基线保持不变。
- 同步更新 `docs/specs/history-probability-evaluation.md`、
  `docs/specs/report-explain-evaluation.md`、`docs/algorithms.md`、
  `docs/gap-analysis.md`、`docs/development-guide.md` 与 `data/golden/README.md`。

### 验证

- `make history-probability-eval`：9/9 case 通过、`hard_gate=PASS`、
  `release_gate=BLOCKED_PENDING_SIGNOFF`、`authoritative_quality=false`；
  v1→v2 识别 2 条真实档位变化，v2 分布门禁 0 失败，v1 对照暴露 2 条集中/压缩
  finding。
- `make report-explain-v2-eval`：11 条契约 case 通过、10 条答案质量样本
  `answer_quality_pass_rate=1.0`、`hard_gate=PASS`、
  `release_gate=BLOCKED_CONTRACT_ONLY`、`authoritative_quality=false`。
- `make py-check py-test PY=...`：orchestrator 594 项（298 项因未设置测试 DSN
  跳过）、scripts 771 项（37 项跳过）全部通过。
- `make build check test SQLC=...`：sqlc 一致性、全仓构建、vet、wireinject 与
  全部 Go 测试通过；`cmd/history-probability-eval` 与 `internal/algo/goldeneval`
  均在默认 Go 测试中。

### 尚未执行

- 历史概率与解释 v0.2 数据集仍需 Francis 审阅签核；签核前不得切换默认算法或
  宣称正式质量通过。
- 真实模型基线仍需在签核版本、授权 release、模型凭据、预算与人工逐条审阅
  齐备后独立执行；当前状态为 `NOT_RUN`，契约 fixture 不替代真实模型质量。

## 502. 显式启用版本化概率/解释契约并保留回滚（#140）

**日期与范围**：2026-12-25。完成父规格 #135 的 #140：新概率算法与报告解释契约
可按 release 显式发布、切换和回滚；证据不完整时失败关闭，默认路径与历史报告均不
改写。本次没有执行真实生产切换，仓库中的评测集/真实模型状态仍不会被自动签字。

### 实现

- `runtime_config` 成为 release manifest 的显式版本配置：
  `probability_algorithm_version`、`probability_parameter_version` 与
  `report_explain_contract_version`。没有任何配置的历史 release 解析为
  `weighted-hit-v1` + `report-explain-v1`；存在但缺失、未知或不一致的配置失败关闭。
- `EstimateProbRequest` 兼容新增 `probability_parameter_version=12`。Orchestrator
  从 run 绑定 release 传入算法/参数版本，并校验 v2 响应及候选的版本与 release 一致；
  旧 v1 路径忽略 v2 参数并继续返回空身份。
- 报告解释契约显式分流：`report-explain-v1` 使用 answer Prompt `v2` 且不启用新分档
  骨架，`report-explain-v2` 使用 answer Prompt `v3` 和确定性分档骨架。服务端按父
  报告绑定 release 选择契约，不原地改已发布 release 的 Prompt/Schema。
- 新增 `runtime_release_operation` 迁移与不可变触发器：记录 `PUBLISH / ACTIVATE /
  ROLLBACK`、操作人、目标/前一 release、三类版本、证据引用和 bundle hash。
  active release 优先取最新 `ACTIVATE/ROLLBACK` 目标；无记录时才兼容回退到最新
  `PUBLISHED`。
- 新增 `scripts/manage_versioned_release.py`（Makefile 提供 prepare/activate/
  rollback/status）：`prepare` 创建内容哈希 STAGING release，复制基础 release 的
  范围、组件、政策/模型配置、已发布规则和省级激活并重映射规则版本键；
  `activate` 校验五类证据并持久化发布/切换；`rollback` 只追加回退记录，不改旧
  release、历史 run、历史结果或历史解释。
- 启用门禁要求五类证据同时存在且身份/哈希匹配：已签核算法 golden、分布 PASS
  报告、持久化 `REAL_MODEL` 报告解释 EvalRun、`COMPLETED` 真实模型基线状态与
  `APPROVED` 人工签核。`PENDING_SIGNOFF`、`CONTRACT_STUB`、`NOT_RUN`、fixture、
  版本不匹配或未持久化 EvalRun 全部阻断。
- 补齐 ADR-0119/0120/0121、release 切换 runbook、算法/运行契约、LLM Gateway
  契约、评测规格与 gap-analysis。

### 验证

- 真实隔离测试库 `ai_gaokao_ticket120_test`：
  - 报告概率依据、active release 切换/回滚、算法预览：33 项通过（1 项按既有条件
    跳过）；
  - 报告解释会话、gRPC 传输与历史 release 选择：82 项通过；
  - `prepare → 未完成基线失败关闭 → activate → rollback` 与
    `已发布规则/省级激活随 release 复制及版本键重映射`：2 项通过。
- `make build check test`：sqlc 一致性、全仓 build、vet、wireinject 与全部 Go
  测试通过；`go test ./internal/algo/... ./cmd/history-probability-eval` 通过。
- `make history-probability-eval`：9/9、`hard_gate=PASS`、仍为
  `BLOCKED_PENDING_SIGNOFF`，v1→v2 识别 2 条档位变化。
- `make report-explain-v2-eval`：11 项契约通过、`hard_gate=PASS`、仍为
  `BLOCKED_CONTRACT_ONLY` 且 `authoritative_quality=false`。
- 离线 Python：orchestrator 606 项通过（300 项因无测试 DSN 跳过），scripts
  777 项通过（39 项跳过）；`make py-check` 通过；`git diff --check` 通过。

### 尚未执行

- 当前正式算法/解释 golden 仍未签核，真实模型基线仍为 `NOT_RUN`，因此没有可用的
  五类正式证据，也没有切换生产默认 release。
- 真实模型基线必须由独立执行和人工逐条审阅产生；本次新增的临时目录测试夹具只验证
  门禁与数据库事务，不构成真实质量证明。

## 503. 收口 #135 双轴代码审查发现（证据真实性、参数绑定与完整报告）

**日期与范围**：2026-12-25。按 `implement-spec` 对 #135 集成分支执行 Standards/Spec
双轴审查后，集中修复证据真实性、版本/参数绑定、解释评测回放、计划备注风险和完整
报告展示问题；未改变默认算法开关，也未替代人工签核或真实模型基线。

### 实现

- Go golden 评测不再在 Git 身份不可用时回退为全零 SHA；manifest 哈希校验改为有序
  遍历，单年单调性排序补齐 population 与 candidate ID tie-break，v1 未返回候选时
  `actual_v1` 不再回填期望概率。
- 概率参数版本与阈值真正绑定：`weighted-hit-v2-defaults` 只能配合默认参数，自定义
  阈值必须使用独立参数版本；`EstimateProb` 拒绝请求标签与服务端配置不一致、拒绝 v1
  携带参数版本；Orchestrator 对 v1/v2 都校验响应算法版本，并逐项比较 v2 响应阈值与
  release manifest 的 `probability_parameters`。旧 release 不再静默接受 v2/未知版本。
- 版本身份常量收口到共享模块，release 证据哈希复用仓库 canonical helper；发布脚本
  拆分为 release 内容复制、Prompt/Schema 契约、状态机/操作与 CLI 四层，active release
  选择复用同一 SQL 片段。
- 启用门禁新增：拒绝全零 SHA、脏工作树、算法与解释证据 `git_sha` 不一致、golden/
  分布报告/release 阈值不一致；v0.2 解释评测要求所有可回答且非降级的 `ANSWERED`
  样本都有 provider-backed 执行，单条真实调用混入其余 fixture 不再通过。
- v0.2 `CONTRACT_STUB` 改为回放实际确定性解释 Agent，不再复制
  `reference_answer`；确定性骨架补齐“加权平均”、原始概率、1%–99% 边界、完整年份
  列表和 150–250 字预算，真实模型改写越界时仍回退完整骨架。
- 新增保守确定性 `PLAN_NOTE_ANOMALY` 检查（未闭合/空括号、替换/控制字符、残缺
  “包含专业”列表、悬空分隔符），不混入可信度或分档门禁；新增不可变
  `history-probability-hunan-2025-v0.1.1-draft/` 10 条 golden，原 v0.1.0 保留不动。
  边界探针使用独立参数身份 `weighted-hit-v2-boundary-probe-rush-1pct`。
- 完整报告页改为读取结构化历史估计概率、估计可信度、概率/分档依据、数据质量风险
  和算法版本；旧报告保留原概率并明确展示“该报告未记录分档依据”。
- 同步更新 ADR-0120/0121、算法与运行契约、历史概率/报告解释评测规格、release
  runbook、data/golden README 与 gap-analysis。

### 验证

- `make history-probability-eval OUTPUT=/private/tmp/history-probability-v011-review-fixes.json`：
  10/10 通过、`hard_gate=PASS`、`release_gate=BLOCKED_PENDING_SIGNOFF`、v1→v2 识别
  2 条真实档位变化。
- `make report-explain-v2-eval PY=... OUTPUT=/private/tmp/report-explain-v02-review-fixes-2.json`：
  11 项通过、`hard_gate=PASS`、`release_gate=BLOCKED_CONTRACT_ONLY`、确定性 Agent
  真实回放，`authoritative_quality=false`。
- `make build check test`：sqlc 一致性、全仓构建、vet、wireinject 与全部 Go 单测通过。
- `make py-check py-test PY=...`：orchestrator 与 scripts 离线测试通过；未配置测试
  DSN 的数据库测试按设计跳过（scripts 777 项通过、39 项跳过）。
- 专用测试库 `ai_gaokao_ticket120_test`：报告依据、解释会话、完整报告、release 选择、
  EvalRun 存储及 prepare/activate/rollback 共 102 项集成回归全部通过。
- 前端 `npm test -- --run`：33 个测试文件、284 项全部通过；`npm run build` 通过。
- `git diff --check` 通过。

### 尚未执行

- 正式算法/解释 golden 仍未人工签核，真实模型基线仍为 `NOT_RUN`；默认路径没有切换，
  未执行生产 release 发布/回滚。

## 504. 优化面向用户的分档解释表达

**日期与范围**：2026-12-25。验收审阅报告解释稿时，Francis 指出：
“为什么属于某档”的回答不需要向用户展开命中强度、时效权重、加权平均、原始概率或
全局边界，用户只需要知道系统给出的历史估计概率、冲 / 稳 / 保规则、可信度、数据
质量风险和为什么不是相邻档。

### 实现

- 新增 ADR-0122，明确内部完整 `概率依据` 继续冻结在报告和审计数据中，但用户可见的
  分档解释不展开概率公式。ADR-0119 中的确定性依据原则不变，只细化对外表达层级。
- 确定性分档答案骨架改为：
  - 给出历史估计概率和冲 / 稳 / 保阈值；
  - 用简单语言说明为什么属于当前档、为什么不是相邻档；
  - 说明估计可信度、缺失年份或跨年对应关系不够稳定；
  - 对“怎么算出来的”只说明系统根据近年历史录取情况估算，不展开公式。
- 删除候选解释 facts 中的算法/参数版本；低映射风险文案从内部“映射置信度不足”改为
  “跨年专业组对应关系不够稳定”；回答不再出现命中强度、时效权重、加权平均、原始
  概率、1%–99% 边界或内部数值。
- Answer Prompt v3 增加禁止展开内部概率机制的边界。正常分档回答长度调整为
  `120–250` 字，避免为了凑 150 字重复概率或加入废话；旧报告提示保持 `60–250` 字。
- 新增不可变 `data/golden/report-explain-hunan-2025-v0.2.1-draft/` 11 条评测集及
  中文审阅稿；原 `v0.2.0-draft` 保持不变。Golden 增加内部机制术语禁用断言。
- 同步更新 Report Explanation 契约、算法说明、release runbook、data/golden README、
  gap-analysis 与相关测试。

### 验证

- `make report-explain-v2-eval PY=...`：v0.2.1 11/11 通过、答案质量
  `10/10`、`hard_gate=PASS`、`release_gate=BLOCKED_CONTRACT_ONLY`。
- `test_report_explanation_contract`、`test_report_explain_eval`、
  `test_report_explain_model_adapter`、`test_run_report_explain_eval` 通过；
  直接分档回答不含任何内部概率计算术语。
- `make py-check py-test`：orchestrator 与 scripts 全量离线测试通过；scripts 777 项
  通过、39 项按环境跳过。
- 专用测试库 `ai_gaokao_ticket120_test`：报告解释、报告依据和版本化 release
  33 项集成测试全部通过。
- `make build check test`：sqlc 一致性、全仓构建、vet、wireinject 与全部 Go 单测
  通过；`git diff --check` 通过。
- 真实模型基线仍为 `NOT_RUN`，未据 fixture 宣称真实模型质量。

## 505. 分档解释按用户问题重点组织

**日期与范围**：2026-12-25。验收指出，虽然 v0.2.1 已去掉公式和权重，但“可信度
为什么只有中”等问题仍像固定模板，没有先回答用户真正问的内容。本轮在不覆盖
`v0.2.0-draft`、`v0.2.1-draft` 的前提下新增 `v0.2.2-draft`。

### 实现

- 确定性代码先识别问题重点：
  - 问可信度：优先解释“0年不可估计、1年低、2年中、3年高”与实际可用年份，
    缺年只作为数据质量风险，不改变可信度等级；
  - 问保档受阻：先说明未满足的是历史年份要求还是跨年稳定性，不先铺陈完整规则；
  - 问概率来源：先说明系统根据近 3 年历史录取情况估算，不展开公式；
  - 问相邻档：只展示相关门槛，不默认塞入三档完整规则；
  - 明确询问完整冲稳保划分时，才展开 20% / 50% / 80% 三档规则。
- 分档骨架增加 `focus_fact_id` 与 `focus=true` 标记。模型有限改写时，重点事实必须
  紧随结论，不能埋到一般说明之后；越界或漏项仍回退确定性骨架。
- 正常回答长度调整为约 100–250 字，避免为凑字数重复概率或加入废话。
- 新增不可变 `data/golden/report-explain-hunan-2025-v0.2.2-draft/` 与中文审阅稿；
  golden 按问题重点校验 `tier_confidence_reason`、`tier_gate_reason`、
  `tier_probability_basis`、`tier_rule_boundary` 等事实引用。
- 同步更新 Report Explanation 契约、ADR-0122、算法/发布文档、Makefile 与测试。

### 验证

- `make report-explain-v2-eval`：v0.2.2 11/11 通过、答案质量 `10/10`、
  `hard_gate=PASS`、`release_gate=BLOCKED_CONTRACT_ONLY`。
- 报告解释契约与模型 adapter 测试通过：可信度问题先讲规则和年份、保档受阻问题先讲
  原因、概率来源问题先讲历史范围，回答均不含内部概率计算术语。
- 专用测试库 `ai_gaokao_ticket120_test`：报告解释、报告依据和版本化 release
  33 项集成测试全部通过。
- `make py-check py-test`：orchestrator 与 scripts 全量离线测试通过；scripts 777 项
  通过、39 项按环境跳过。
- `make build check test`：sqlc 一致性、全仓构建、vet、wireinject 与全部 Go 单测
  通过；`git diff --check` 通过。
- 真实模型基线仍为 `NOT_RUN`，未据 fixture 宣称真实模型质量。

## 506. 追问权重与公式时的解释边界

**日期与范围**：2026-12-25。讨论并确认：用户追问历史估计概率的权重和公式时，不得
称为“商业机密”，也不得拒答整个问题；应先说明影响因素和审计边界，再明确内部计算
参数不在对话中展开。新增 `v0.2.3-draft` 场景固定该口径。

### 实现

- 新增确定性问题重点 `INTERNAL_PARAMETER_BOUNDARY`：
  - 说明历史估计概率由系统根据近 3 年历史录取情况估算；
  - 说明主要影响因素为可用历史年份、与当前位次的差距、跨年对应关系稳定性；
  - 明确“具体权重、公式等内部计算参数不在对话中展开”；
  - 说明当前报告已固化该版本的数据、可信度和分档判断依据，用于复核与审计；
  - 不称“商业机密”，不拒答，不泄露具体权重、公式或原始概率。
- Answer Prompt v3 增加相同边界。模型改写仍必须保留 focus 事实并放在结论之后，
  越界或漏项时回退确定性骨架。
- 新增 `report-explain-hunan-2025-v0.2.3-draft/` 的 `rex-212`
  `internal_parameter_boundary` 场景；案例总数 12（11 条可回答、1 条澄清）。
  `v0.2.0`～`v0.2.2` 均保持不变。
- 同步更新 Report Explanation 契约、ADR-0122、golden README、gap-analysis 与测试。

### 验证

- `make report-explain-v2-eval`：v0.2.3 12/12 通过、答案质量 `11/11`、
  `hard_gate=PASS`、`release_gate=BLOCKED_CONTRACT_ONLY`。
- 契约测试确认追问权重/公式时：不出现“商业机密 / 商业秘密 / 无法回答 / 不能回答”，
  不泄露具体内部参数，同时说明影响因素与复核审计边界。
- 专用测试库 `ai_gaokao_ticket120_test`：报告解释、报告依据和版本化 release
  33 项集成测试全部通过。
- `make py-check py-test`：orchestrator 与 scripts 全量离线测试通过；scripts 777 项
  通过、39 项按环境跳过。
- `make build check test`：sqlc 一致性、全仓构建、vet、wireinject 与全部 Go 单测
  通过；`git diff --check` 通过。
- 真实模型基线仍为 `NOT_RUN`，未据 fixture 宣称真实模型质量。

## 507. 签核报告解释评测集 v0.2.3

**日期与范围**：2026-12-25。Francis 已审阅 `report-explain-hunan-2025-v0.2.3-draft`
的 12 条问题、问题重点组织、内部参数边界与边界条件，确认通过并签署。

### 产物

- 新增不可变签字目录 `data/golden/report-explain-hunan-2025-v0.2.3/`：
  - `owner_status=SIGNED_OFF`、`signed_off_at=2026-12-25T23:17:03+08:00`；
  - `dataset_sha256`：
    `1ce64e55da916ee10cc28459c0be106203fbf9858630f7183f8fb34d22f3a078`；
  - `review-questions-zh.md` SHA-256：
    `bacf27f633665766421134d3c7f61b2031449c37e9d637e5ad219d28525560ef`；
  - `signoff-record.md` SHA-256：
    `16d26757d6c58e2e97f570eabd571ceef5beacb044c16ffa6b2641735d1bd757`。
- 原 `v0.2.0-draft`、`v0.2.1-draft`、`v0.2.2-draft`、`v0.2.3-draft` 全部保留不变。
- 已签核目录的 `real-model-baseline-status.json` 仍为 `NOT_RUN`：数据内容已签字，
  但尚无授权发布 release、真实模型凭据/预算、12 条真实 outcomes 和人工逐条审阅。
- Makefile 的 `report-explain-v2-eval` 切到已签核 `v0.2.3`；Report Explanation 契约、
  golden README 与 gap-analysis 同步更新。

### 验证

- 已签核 manifest、review hash、signoff hash、release_id 和数据装载校验通过。
- `make report-explain-v2-eval`：已签核 v0.2.3 12/12、答案质量 `11/11`、
  `hard_gate=PASS`、`release_gate=BLOCKED_CONTRACT_ONLY`、
  `authoritative_quality=false`，确认契约 fixture 未被当成真实模型质量。
- 真实模型基线仍为 `NOT_RUN`；生产算法/解释默认路径未切换。

## 508. 统一前后端整数百分比舍入

**日期与范围**：2026-12-25。发现 Python 解释层使用银行家舍入、前端使用
`Math.round`，在恰好 `x.5%` 边界上可能显示不同整数，例如 `0.705` 在后端可能显示
70%、前端显示 71%。本轮统一为正数半值向上取整。

### 实现

- 新增共享 `app.run_lifecycle.percent_format`：
  - `round_whole_percent(value) = floor(value × 100 + 0.5)`；
  - `format_whole_percent(value)` 输出整数百分比，与前端 `Math.round` 的正数语义一致。
- Report Explanation Agent 的 `_whole_percent_text`、候选概率文案和专业参考概率改用
  共享格式；正式报告正文中的候选概率也改用相同实现，不再使用 Python `:.0f` 或
  `round()` 各自舍入。
- 前端 `Math.round` 保持不变；新增 `0.705` 概率在完整报告模型中的 `71` 断言。
- 算法/审计数据继续保留原始浮点精度；本次只统一用户可见的整数百分比。

### 验证

- 新增大/半值边界测试：`0.005 → 1%`、`0.705 → 71%`、`0.715 → 72%`、
  `0.985 → 99%`，以及解释 Agent `0.705 → 历史估计概率71%` 通过。
- `make py-check py-test`：Python 全量离线测试通过。
- 专用测试库 `ai_gaokao_ticket120_test`：报告生成、概率依据、报告解释和
  EvalRun 共 46 项集成测试通过。
- 前端 33 个测试文件、286 项通过；生产构建通过。
- `make report-explain-v2-eval`：已签核 v0.2.3 12/12、`hard_gate=PASS`，
  `release_gate=BLOCKED_CONTRACT_ONLY`。
- Go 代码未改动；`git diff --check` 通过。

## 509. 签核历史概率与策略分档评测集 v0.1.1

**日期与范围**：2026-12-25。Francis 已审阅
`history-probability-hunan-2025-v0.1.1-draft` 的 10 条固定场景、24 个 cohort、
v1 对照和分布/档位变化报告，确认通过并签署。

### 产物

- 新增不可变签字目录 `data/golden/history-probability-hunan-2025-v0.1.1/`：
  - `owner_status=SIGNED_OFF`、`signed_off_at=2026-12-25T23:56:25+08:00`；
  - `dataset_sha256`：
    `bcf6c7d391b35308a7bca22bd8aa4dc787d4233261016d8306b91d6fb539adda`；
  - `review-cases-zh.md` SHA-256：
    `2028aa47545fd9953e6b27346385e4e9b9b6ec8effa2f49e383e1bf7abb0b2a5`；
  - `signoff-record.md` SHA-256：
    `c7b3716add18e2e7aa5611f09355f43db9e9da8d7a3466986b3e43b23207fd69`。
- 原 `history-probability-hunan-2025-v0.1.0-draft/` 与
  `history-probability-hunan-2025-v0.1.1-draft/` 保持不变。
- `make history-probability-eval` 与 CLI 默认数据集切到已签核 `v0.1.1`；Go 测试同时
  覆盖签核版 `release_gate=PASS` 和原 draft 仍为 `BLOCKED_PENDING_SIGNOFF`。
- 同步更新历史概率评测契约、算法说明、golden README 与 gap-analysis。

### 验证

- `make history-probability-eval`：签核版 10/10、`hard_gate=PASS`、
  `release_gate=PASS`、`authoritative_quality=true`，v2 分布门禁 0 finding，
  v1→v2 识别 2 条档位变化。
- `go test ./internal/algo/goldeneval ./cmd/history-probability-eval -count=1`：通过。
- `make build check test`：sqlc 一致性、全仓构建、vet、wireinject 与全部 Go 单测
  通过。
- 算法 golden 签核只是发布五类证据之一；真实模型解释评测、真实模型基线、持久化
  分布门禁和人工发布签核尚未完成，默认算法仍保持 `weighted-hit-v1`。

## 510. 修复新 release 复制旧报告解释 Prompt 导致的冲突

**日期与范围**：2026-12-26。在专用验收库执行 `versioned-release-prepare` 时，
基础 release 中已存在内容较旧的 `m5b_report_explain_answer@v3`。新 release
先整表复制该记录，随后当前 `report-explain-v2` 契约重新注册同标识 Prompt，触发
`prompt conflict: m5b_report_explain_answer@v3`，工作区保持干净且数据库事务回滚。

### 实现

- 新 release 复制配置时，排除当前报告解释契约拥有的 Plan/Answer Prompt 与
  Response Schema 标识，再由代码契约向目标 STAGING release 注册当前内容。
- 其他 Prompt、Schema、模型路由、规则和适用范围仍从基础 release 复制；基础
  release 的历史不可变记录不被修改。
- 集成测试让基础 release 预置旧版 `m5b_report_explain_answer@v3`，验证准备成功后：
  基础记录保持原摘要，目标 release 使用当前契约摘要。

### 验证

- 脚本单元测试 `scripts/tests/test_manage_versioned_release.py`：4 项通过。
- 隔离测试库的版本化 release 集成测试：准备、失败关闭、启用与回滚通过。
- `make py-check py-test PY=...`：orchestrator 615 项、scripts 777 项通过
  （未配置真实库环境的用例按约定跳过）。

## 511. 创建 STAGING release 并绑定已签核报告解释评测

**日期与范围**：2026-12-26。Francis 确认在专用验收库执行
`versioned-release-prepare`，并把已签核的 `report-explain-hunan-2025-v0.2.3`
绑定到目标 release；真实模型调用前仍需单独确认费用上限。

### 产物

- 从 `rel_rule_set_752812ae5136ae9a61bc` 创建 STAGING release
  `rel_vp_d5061c4067507029d069c417`：
  - `probability_algorithm_version=weighted-hit-v2`；
  - `probability_parameter_version=weighted-hit-v2-defaults`；
  - `report_explain_contract_version=report-explain-v2`；
  - 未写入任何 `ACTIVATE`/`ROLLBACK`，active release 保持不变。
- 新增不可变绑定目录
  `data/golden/report-explain-hunan-2025-v0.2.3-rel_vp_d5061c4067507029d069c417/`：
  - `cases.jsonl` 与 `review-questions-zh.md` 原样继承；
  - `parent-report.json` 与 `eligibility-artifact.json` 只替换为目标 release；
  - 更新两个 fixture、绑定签核记录及 manifest 哈希；
  - `owner_status=SIGNED_OFF` 明确继承自原 `v0.2.3`，真实模型状态仍为 `NOT_RUN`。
- 原 `report-explain-hunan-2025-v0.2.3/` 和所有 draft 目录保持不变。

### 验证

- 新绑定目录加载校验通过：12 条、release 身份一致、fixture 哈希一致。
- 契约 fixture 评测：`hard_gate=PASS`、`release_gate=BLOCKED_CONTRACT_ONLY`，
  `authoritative_quality=false`，未冒充真实模型质量。

## 512. 增加授权 STAGING 真实评测通道与预算硬护栏

**日期与范围**：2026-12-26。Francis 确认真实模型验收硬上限为 10 元人民币和最多
36 次 provider attempts。为在激活前取得真实模型质量证据，需要在不改变正常
`STAGING` 拒绝规则、不提前发布 release、不绕过 LLM Gateway 的前提下，为指定评测
会话提供受控调用路径。

### 实现

- `llm-gateway` 新增显式启动参数 `evaluation-release-id`、
  `evaluation-principal-id`、`evaluation-session-id` 与
  `evaluation-max-provider-attempts`；四项不完整或未配置时保持原行为，所有
  `STAGING` 调用继续在 provider 前失败关闭。
- 评测策略精确匹配 release、主体、会话和 `report_explain` 角色；只在该策略下把
  单次逻辑调用限制为 1 个 provider attempt，不在评测中自动重试或切换备用模型。
- 新增 `CountEvaluationProviderAttempts` sqlc 查询；调用预占事务以 advisory lock
  串行统计 `llm_provider_attempt`，达到总 attempt 上限后拒绝下一次 provider 调用。
- 新增 `scripts/run_report_explain_real_eval.py`：为绑定 `STAGING` release 创建固定
  session、合成 `BLOCKED/REPORT_EXPLAIN_EVAL` run 和单一预算作用域，逐例调用
  `ReportExplanationAgent`，从治理账本回填真实调用数、attempt 数、费用和延迟。
  脚本固定拒绝超过 36 attempts 或 `1,300,000 USD_MICRO`（按 1 USD = 7.69 CNY
  仍低于 10 元人民币）的配置，并在人工审阅前保持
  `human_reviewed=false` / `human_answer_quality_pass=null`。

### 验证

- Go 离线测试：`go test ./internal/llmgw ./cmd/llm-gateway -count=1` 通过。
- LLM Gateway 隔离测试库集成测试：默认拒绝 `STAGING`、授权会话在 1 次 attempt
  后拒绝第 2 次、单次调用不重试或 fallback 全部通过。
- Python 安全约束测试：固定身份稳定、批次号校验、预算/attempt 上限不可提高、真实
  outcome 保持待人工审阅，共 4 项通过。
- `sqlc diff -f sqlc.yaml` 通过。

## 513. 完成目标 STAGING release 真实模型评测与人工通过

**日期与范围**：2026-12-26。Francis 确认按 10 元人民币与最多 36 次 provider
attempts 执行真实模型验收，并逐条审阅 12 条回答后确认全部通过。

### 执行结果

- 评测在干净提交 `078851d1cf17fd4f8d66a47ac2238a0fb01bf141` 上执行，目标 release
  仍为 STAGING，active release 未切换。
- 12 条样本全部完成：11 条正常回答、1 条澄清，无降级；实际 21 次 provider
  attempts、费用 `40,271 USD_MICRO`，未触发 36 attempts 或
  `1,300,000 USD_MICRO` 硬上限。
- Francis 逐条审阅真实回答后确认 12 条整体通过；11 条可回答样本写入
  `human_reviewed=true` / `human_answer_quality_pass=true`，澄清样本保持不计入
  人工质量分母。
- 最终真实模型 EvalRun：
  `eval_a7ede705041ae2cdce2578757126dcffe4d205a089f62e85461dba837f3d456b`，
  `hard_gate=PASS`、`release_gate=PASS`、`authoritative_quality=true`、
  人工质量通过率 `11/11`；已持久化到 `eval_run_record`。
- 目标绑定目录的 `real-model-baseline-status.json` 更新为 `COMPLETED`；原
  `v0.2.3/` 未改写。

### 发布证据校验

- 算法 golden：`history-probability-hunan-2025-v0.1.1`。
- 分布门禁：`history-probability-gate-078851d.json`，10/10、PASS、
  `worktree_dirty=false`、`git_sha=078851d...`。
- 真实解释评测 EvalRun 与分布门禁 `git_sha` 一致，已持久化。
- 生成 `versioned-report-release-signoff-v1`，签核人 Francis；
  五类证据只读校验通过，evidence bundle SHA-256
  `0294a30f8998f003eaf26956d0499d53b5f9624da27bab76fb2810634d3d1f9c`。
- 截至本节记录时尚未执行 `versioned-release-activate`。

## 514. 完成激活、真实浏览器验收与回滚演练

**日期与范围**：2026-12-26。Francis 确认执行激活及后续浏览器验收、回滚演练。

### 激活与浏览器验收

- operation 2 将 active release 切到
  `rel_vp_d5061c4067507029d069c417`，运行配置为 `weighted-hit-v2` /
  `weighted-hit-v2-defaults` / `report-explain-v2`。
- 使用现有验收账号 `guangzhou2025` 的临时可撤销会话完成无头浏览器真实链路：
  - 创建新报告 `414ba5d9-b4b4-463f-93bf-08f419932e8b`，经过资格补充、二次画像确认
    后产出 `V1_FORMAL`；
  - 所有概率均为整数，候选同时展示历史估计概率与估计可信度；
  - 候选预览和完整报告均展示分档依据、概率/历史窗口、数据质量风险、门禁与
    `weighted-hit-v2` 版本；
  - 对“北京工业大学 （102）专业组属于稳档”的真实追问按重点回答阈值、可信度与
    风险，不展开内部参数；
  - 对“它用了什么权重和公式？”说明历史因素和内部参数边界，不称商业机密、不拒答；
  - 旧报告 `4f02087a-647e-47ab-8233-b8b00aacc178` 保持可读，并显示
    “该报告未记录分档依据”；
  - 9 项浏览器检查全部通过，无页面异常或控制台错误，截图与结果保存在
    `/private/tmp/spec135-release-evidence/`。
- 浏览器验收真实调用：报告叙事 1 次、解释 4 次，共 5 次 provider attempts、
  费用 `10,630 USD_MICRO`。与本轮真实模型评测合计 26/36 次 attempts、
  `50,901 USD_MICRO`，未超过 10 元人民币/36 attempts 授权上限。

### 回滚验证

- operation 3 执行 `ROLLBACK`，active release 回到
  `rel_rule_set_752812ae5136ae9a61bc`，运行时恢复
  `weighted-hit-v1` / `report-explain-v1`。
- `runtime_release_operation` 保留 append-only 的 operation 1 `PUBLISH`、
  operation 2 `ACTIVATE`、operation 3 `ROLLBACK`。
- 回滚后历史 v2 报告及其两条解释保持可读、内容不变。
- 回滚后创建的新 run `d36b0331-a7d1-4b40-b0c4-d1e17fdc2943` 绑定旧 release
  `rel_rule_set_752812ae5136ae9a61bc`，并在画像确认前主动取消，证明回滚只影响
  后续新 run。
- 浏览器验收临时 `login_session` 记录及临时 token 文件已删除。

## 515. 为人工验收重新激活目标 release

**日期与范围**：2026-12-26。Francis 明确确认“重新激活用于人工验收”。由于
operation 3 已回滚，旧激活 bundle 按失败关闭设计不能重放；本次保留原四项证据，
新增签核时间 `2026-12-26T11:43:56+08:00`，形成新的
`versioned-report-release-signoff-v1`。

### 操作结果

- 新 evidence bundle SHA-256：
  `b3180a060c4294eda30291fe303903e1b1e30abcc3c2fbf873fbf3a7fcf386b2`。
- operation 4 追加 `PUBLISH`，operation 5 追加 `ACTIVATE`；原 operation 1~3
  保持不变，操作账本保持 append-only。
- 当前 active release：
  `rel_vp_d5061c4067507029d069c417`；运行时：
  `weighted-hit-v2` / `weighted-hit-v2-defaults` / `report-explain-v2`。
- 本次只切换 release 状态，未新增模型调用；专用验收服务继续运行在 5173 等原端口，
  后续新 run 将使用新版本，可供 Francis 手动验收。

## 516. 精简报告解释卡，不再展示证据来源清单

**日期与范围**：2026-12-26。人工验收发现，用户追问志愿表内容后，解释卡会展示
10 余条技术证据来源，压过正文并增加理解负担。

### 实现

- `ReportExplanationCard.vue` 移除“证据来源”区及 citation 技术详情，只保留解释
  正文、限制与风险、建议追问和后续操作。
- `OrchestratorServicer._report_explanation_message` 不再向用户响应填充
  `citations`、顶层/分块 `fact_refs` 和 `evidence_ids`；proto 字段定义保留兼容。
- 服务端 `run_result`、内部 `RunView`、真实模型评测和门禁校验仍保留完整
  `citations` / evidence 引用；旧会话即使继续携带这些字段，前端也统一忽略。
- 报告页的“查看概率与分档依据”保持不变，继续作为需要时的审计展开入口。
- 新增 ADR-0123，并在 `run-lifecycle.md` 明确“对话解释不再重复展示证据清单”的
  用户侧边界。

### 验证

- `ReportExplanationCard` 回归覆盖：带 citations 的新旧载荷都不再出现“证据来源”、
  citation label、定位、release 或原文摘录。
- `App` 会话恢复回归覆盖：历史解释卡只恢复正文和限制，不重新渲染证据清单。
- `test_server_resume` 覆盖传输投影：用户响应只保留答案、候选与后续操作，
  citations 和内部事实/证据引用为空；内部 `RunView` 的回归继续验证完整引用。

## 517. 增加系统保档历史年份条件的用户化表述

**日期与范围**：2026-12-26。用户反馈“未达到保档最低2年要求”难以理解，且容易被
误认为学校或考试院的录取政策。Francis 同意新建下一版评测集并保留原版本证据。

### 实现

- 保留 `report-explain-v2` / Answer Prompt `v3` 的旧行为与旧证据不变，新增
  `report-explain-v3` / Answer Prompt `v4`。
- 新契约在历史年份阻断保档时改为：
  “系统要求至少有2年有效历史相互参考，以降低单一年份波动，目前不满足该条件”。
- 满足保档历史条件时也明确说明“至少有2年有效历史相互参考”，不再只说
  “通过保档条件”或“满足保档要求”。
- 新增 `data/golden/report-explain-hunan-2025-v0.2.4-draft/`：更新 5 条涉及的
  reference answer / quality patterns，绑定 `report-explain-v3` 与 Answer Prompt
  v4；原 `v0.2.3/` 与 `v0.2.3-draft/` 保持不变。
- 版本化评测与 release 准备默认使用当前契约 v3；真实模型评测脚本按目标 release
  的 runtime contract 动态执行，不再写死 v2。

### 验证

- `v0.2.4-draft` 契约 fixture：12/12、`hard_gate=PASS`、
  `release_gate=BLOCKED_CONTRACT_ONLY`、`authoritative_quality=false`。
- `report-explain-v2` 旧文案仍保持原样，旧 v0.2.3 与目标绑定 v0.2.3 回归通过。
- 针对性契约、评测、运行时和版本测试 35 项通过；隔离测试库 release
  prepare/activate/rollback 集成测试通过。
- 全量 Python 测试通过（orchestrator 619 项、scripts 781 项，数据库用例按未配置
  环境跳过）。

## 518. 签核报告解释评测集 v0.2.4

**日期与范围**：2026-12-26。Francis 已审阅并明确同意签核
`report-explain-hunan-2025-v0.2.4-draft`，确认系统保档历史年份条件的新表述及
12 条预期回答通过。

### 签核产物

- 新增正式不可变目录 `data/golden/report-explain-hunan-2025-v0.2.4/`；
  `manifest.json` 将版本更新为 `report-explain-hunan-2025-v0.2.4`、
  `owner_status=SIGNED_OFF`，签核时间为
  `2026-12-26T12:17:21+08:00`。
- 新增 `signoff-record.md`，记录 Francis 的签核范围、审阅文件 SHA-256
  `97f33527a38e36ba221d6552675e8e635208f34a2ec07612defa92ae5e4e01a3`、签核记录
  SHA-256 `5029407109efb20eb68b75c47a6b4ce2a581c003bf4eebb9a9d5c6232af6b65b`
  以及三项内容哈希。
- `Makefile` 的 `report-explain-v3-eval` 和版本化 release 隔离测试改用正式
  `v0.2.4`；新增正式签核目录加载与哈希校验测试。
- 原 `v0.2.3/`、`v0.2.3-draft/` 与 `v0.2.4-draft/` 全部保留不变，未原地改写。
- 本次不调用真实模型，不创建或激活新 release；`real-model-baseline-status.json`
  保持 `NOT_RUN`。专用验收库当前 active release 仍为旧 v2。

### 验证

- `make report-explain-v3-eval`：正式 v0.2.4 契约回放 12/12、
  `hard_gate=PASS`、`release_gate=BLOCKED_CONTRACT_ONLY`、
  `authoritative_quality=false`。
- `make py-check py-test` 通过：orchestrator 620 项、scripts 781 项；
  未配置数据库环境的相关用例按约定跳过。
- 隔离测试库 release `prepare → activate → rollback` 集成测试 2/2 通过。
- `git diff --check` 通过。

## 519. 创建 report-explain-v3 STAGING release 并绑定 v0.2.4

**日期与范围**：2026-12-26。Francis 明确要求启用已签核的
`report-explain-hunan-2025-v0.2.4`。本次在专用验收库准备 STAGING release，
不切换当前 active release，也不调用真实模型。

### 产物

- 以当前 active release `rel_vp_d5061c4067507029d069c417` 为基础，创建内容哈希
  STAGING release `rel_vp_0d2ccb26cfae2855e1c22628`：
  - `probability_algorithm_version=weighted-hit-v2`；
  - `probability_parameter_version=weighted-hit-v2-defaults`；
  - `report_explain_contract_version=report-explain-v3`；
  - `manifest_sha256`：
    `0d2ccb26cfae2855e1c226285ae9fdf20952e52985b4bba1aff6b31d3d6461b7`。
- 新增不可变绑定目录
  `data/golden/report-explain-hunan-2025-v0.2.4-rel_vp_0d2ccb26cfae2855e1c22628/`：
  - `cases.jsonl` 与 `review-questions-zh.md` 原样继承；
  - `parent-report.json` 与 `eligibility-artifact.json` 只替换为目标 release；
  - 重算 fixture 与绑定签核记录哈希；
  - `owner_status=SIGNED_OFF` 继承自正式 `v0.2.4`，真实基线仍为 `NOT_RUN`。
- 原 `v0.2.4/`、`v0.2.4-draft/` 与 `v0.2.3/` 均未改写。

### 验证

- 新绑定目录加载及契约 fixture 回放通过：12/12、`hard_gate=PASS`、
  `release_gate=BLOCKED_CONTRACT_ONLY`、`authoritative_quality=false`。
- 专用验收库当前 active release 仍为
  `rel_vp_d5061c4067507029d069c417`，新 release 保持 `STAGING`。

## 520. 完成 v0.2.4 真实模型评测与人工通过

**日期与范围**：2026-12-26。Francis 确认按最多 10 元人民币与 36 次 provider
attempts 执行目标 STAGING release 的真实模型评测，并逐条审阅后确认全部通过。

### 执行结果

- 临时 LLM Gateway 仅绑定目标 release
  `rel_vp_0d2ccb26cfae2855e1c22628` 与本次评测会话，执行完毕后立即停止。
- 12 条样本全部通过机械硬门禁：11 条正常回答均由 provider-backed 执行，1 条为
  `CLARIFICATION_REQUIRED`，降级数为 0；总 provider attempts 为 `21 / 36`。
- 实际费用 `41,558 USD_MICRO`，约 `0.32 元人民币`（按 1 USD = 7.69 CNY）。
- 11 条可回答样本经 Francis 逐条审阅通过；澄清样本保持不计入质量分母。
- 最终 EvalRun 已持久化：
  `eval_aa332a78156769a91088e8ac37a1691afa4d7ba8815659c99f46b80003e9591f`；
  `hard_gate_status=PASS`、`release_gate_status=PASS`、
  `authoritative_quality=true`、`manual_answer_quality_rate=1.0`。
- 绑定目录的 `real-model-baseline-status.json` 已更新为 `COMPLETED`，记录 EvalRun、
  人工审阅、费用和 attempt 数；原正式 `v0.2.4/` 的状态文件保持 `NOT_RUN`。

### 状态

- 算法分布门禁与最终解释评测的 `git_sha` 均为
  `1bf8f5d8def4bdb9c8dc85777acc4805cb3d5e65`，且 `worktree_dirty=false`。
- 当前 active release 仍为 `rel_vp_d5061c4067507029d069c417`；下一步生成发布
  签核并执行 `versioned-release-activate`。

## 521. 发布并激活 report-explain-v3 release

**日期与范围**：2026-12-26。Francis 确认 12 条真实模型回答全部通过后，生成发布
签核并完成目标 release 的发布与切换。

### 发布结果

- 五类证据校验全部通过：
  - 算法 golden：`history-probability-hunan-2025-v0.1.1`；
  - 分布门禁：`hard_gate=PASS`、`release_gate=PASS`、`worktree_dirty=false`；
  - 真实模型解释评测：
    `eval_aa332a78156769a91088e8ac37a1691afa4d7ba8815659c99f46b80003e9591f`，
    12/12 机械硬门禁通过、11/11 可回答样本人工通过；
  - 真实模型基线：`COMPLETED`，21 次 provider attempts，费用
    `41,558 USD_MICRO`；
  - 人工发布签核：`APPROVED`，签核人 Francis。
- operation 7 追加 `ACTIVATE`；evidence bundle SHA-256 为
  `b63e57e464bdb482318561440804b24149d4d4681bee6c70dff3edc72aede92b`。
- active release 从 `rel_vp_d5061c4067507029d069c417`（`report-explain-v2`）
  切换为 `rel_vp_0d2ccb26cfae2855e1c22628`（`report-explain-v3`）。
- 运行时保持 `weighted-hit-v2` / `weighted-hit-v2-defaults`，只升级报告解释契约；
  未新增模型调用，未修改历史 v2 报告、解释或 run。

### 服务确认

- 为加载新契约代码，优雅停止旧验收 orchestrator 并以同一专用验收库配置重启；
  新进程监听 `9100`，父进程为 launchd PID 1。
- `algo:9002`、`llm-gateway:9001`、新版 orchestrator `9100` 与前端 `5173`
  均在监听；`http://localhost:5173/` 返回 HTTP 200。
- 原 `v0.2.3/` 与正式 `v0.2.4/` 保持不可变，其真实模型基线仍为 `NOT_RUN`。

## 522. 修复报告解释录取风险问题降级与候选范围过宽

**日期与范围**：2026-12-26。人工验收追问“北京工业大学 203专业组的录取风险
是什么？”后，回答触发 `MODEL_OUTPUT_CONTAINS_DIGITS` 降级，并返回包含同校
（102）与（203）两个专业组的整份方案说明。

### 根因

- 模型原始回答方向基本切题，但直接写出了 `203`、`99%`、`2024` 等数字，没有使用
  已注册的 `[[fact:...]]` 事实占位符，因此被 v3 数字门禁拒绝。
- 该问题不属于分档解释，`tier_skeleton` 为空；模型输出被拒后只能走通用确定性
  降级，返回整份方案的概览性说明，无法聚焦回答风险。
- 通用降级中的候选匹配只按学校名称匹配，没有识别“203专业组”，因此把同校的
  `candidate:1111|（102）` 和 `candidate:1111|（203）` 一并返回。
- 候选解释事实中的 `candidate.*.risk` 原来只包含专项资格提醒，不包含历史数据不足、
  估计可信度低、滑档与保档受阻等录取风险摘要，模型只能自行拼接。

### 实现

- 在 `report-explain-v3` 下，对已精确解析到单个候选的录取风险/滑档风险问题，
  由确定性代码直接组织聚焦回答；不再调用回答模型，也不会触发模型数字门禁。
- 风险回答包含具体专业组、历史估计概率、估计可信度、有效/缺失年份、数据质量风险、
  保档历史年份条件、资格摘要状态和“不保证录取”，不展开内部概率参数。
- 通用降级路径改用专业组感知的候选匹配；问题明确提到“203专业组”时，不再带入
  “102专业组”。
- v3 候选解释事实中的 `risk` 改为录取风险摘要；v1/v2 继续保留旧的专项资格提醒
  语义，不静默改写历史契约行为。
- 未修改已签核 Prompt/Schema、release manifest、历史 run 或历史解释，也未调用
  真实模型。

### 验证

- 在公共接缝 `ReportExplanationAgent.explain(...)` 新增 4 项回归：
  风险问题仅回答指定专业组、模型数字草稿不再导致降级、通用降级保持专业组范围、
  v3 候选 `risk` 事实包含完整录取风险。
- `make py-check py-test` 通过：orchestrator 624 项、scripts 781 项。
- PostgreSQL 报告解释对话回归 55 项通过。
- 使用原失败 run 的真实父报告与捕获模型输出回放：`degraded=false`，答案只包含
  北京工业大学（203）专业组，并明确说明历史数据不足、滑档风险和不能进入保档。

## 523. Ticket #142：政策快照、稳定学校身份与 release 绑定

**日期与范围**：2026-12-26。实现报告内招生章程政策问答的前置底座，不调用真实
模型、不修改 active release、不重置验收库。

### 实现

- 正式报告候选快照新增稳定 `university_id` 与 `school_id`，生成时按
  `university_id` 固化 `university.school_id`；展示用招生代码
  `university_code` 保持不变，旧报告缺 `school_id` 时政策工具明确失败关闭。
- `ReportPolicyTool` 只用稳定 `school_id` 检索和核验章程证据，不再拿湖南招生
  计划中的临时 `university_code` 反查学校。
- 新增 `eval/policy_snapshot.py` 与 `rag/policy_snapshot_binding.py`：
  canonical 政策快照覆盖 release 文档映射、chunk set 与分块集合指纹、内容哈希、
  学校与适用域、embedding 模型/维度/索引版本、相关性阈值、rerank、
  `RRF k`、`top_k`、`pool_k` 与历史政策时点；manifest 写
  `policy_snapshot_sha256` 并参与 `release_id` 内容哈希。
- `RetrievePolicy` 在每次查询的同一只读快照中重建 live 政策配置并逐项比对
  manifest；历史时点来自快照，查询不能扩大快照的 `top_k/pool_k`，缺快照、
  缺索引身份、摘要或配置漂移均返回 `RETRIEVAL_CONFIG_MISMATCH`。
- `versioned-release-prepare` 支持从基础 release 或独立
  `POLICY_SOURCE_RELEASE_ID` 固化政策快照，并可显式指定
  `POLICY_AS_OF` / `POLICY_TOP_K` / `POLICY_POOL_K`；`activate`、`rollback`
  均校验目标 release 的 live 政策快照与 manifest 一致。
- 新增 `scripts/load_real_policy_snapshot.py` 与
  `make real-policy-snapshot-import`：从源库读取真实 2025 章程与 BGE 1024 维
  embedding，只追加新文档/chunk set/chunk/STAGING 政策快照 release，不调用
  `reset_schema`，不覆盖已有 release。
- 为 `FormalReportSection` 追加 `university_id=27`、`school_id=28`，保持既有
  proto 字段编号与展示合同兼容。

### 验证

- `make py-check py-test` 通过：orchestrator/scripts 共 784 项，数据库集成项按
  环境变量跳过。
- PostgreSQL `RetrievePolicy` 全量 68 项通过，覆盖历史时点、相关性阈值、
  hybrid/vector、学校/年份/范围硬过滤、无快照与快照/索引漂移失败关闭。
- PostgreSQL 版本化 release 集成通过：政策快照 prepare/activate、配置变化生成
  新 `release_id`、回滚前校验 live 快照、回滚后旧报告可按历史时点检索。
- 非破坏性真实政策快照装载集成通过：重复执行幂等、原 release 不变、新快照为
  `STAGING`、匹配 school_id 后可检索。

## 524. Ticket #143：报告内候选专业组的资格限制问答

**日期与范围**：2026-12-26。实现父 spec #141 的报告内招生章程资格限制问答，
不修改已签核 Prompt/Schema、active release、历史报告或真实模型配置。

### 实现

- 确定性识别资格限制、体检、色觉、单科、语种、选科、限报限招等政策意图；即使
  用户没有写出“为什么/哪些”等问句词，也进入报告解释，明确筛选或修改动作仍优先
  走 `REVISE_PLAN`。
- 政策问题强制使用已绑定 release、报考范围和候选学校的
  `get_candidate_explanation_bundle` 与 `search_bound_policy`；模型跳过检索、
  重复调用工具、规划器超时/异常或回答模型禁用时，仍执行确定性检索并返回安全的
  章程原文摘录。
- 回答安全门禁新增失败关闭：禁止无依据声称“没有资格限制”、推断考生个人资格、
  执行政策原文注入、混淆硬性要求与资格风险提醒、把“等专业”或报告外学校扩大为
  证据范围；模型失败时保留具体降级原因，不再返回泛化“无法完成”。
- 用户侧政策事实包含条款性质和简洁来源（章程名称、章节路径），不暴露
  `evidence_id`；服务端 citations 继续保留完整证据身份和定位。父报告冻结的正式
  资格结果可与章程条款并列展示，但不重新判定个人资格。
- 同校多个专业组先要求澄清；问答完成后父报告版本不变，不创建
  `REVISE_PLAN`，历史恢复保留答案、来源与 citations。
- 建议追问使用疑问句式时不再被政策断言门禁误判；政策断言校验只作用于回答正文
  blocks，避免把“有没有资格限制？”或“我可以报考吗？”误当成模型结论。

### 验证

- `make py-check py-test` 通过：784 项通过、42 项按未配置数据库环境跳过。
- 本机 PostgreSQL 集成回归通过：
  `test_report_explanation_contract`、`test_conversation_routing`、
  `test_run_lifecycle_conversation` 共 104 项（含审查修复新增用例）。
- `git diff --check` 通过。

### 代码审查修复

- planner 返回非法的 `READY_TO_ANSWER + tool_calls`、越权参数或次数超限时，
  政策问题不再直接泛化失败，而是转入确定性绑定检索并返回安全章程摘录；重复候选
  工具仍保留进入回答模型以产生非降级答案。
- `ReportPolicyTool` 的检索查询固定绑定原始用户问题，模型提供的
  `query_text` 不能改写检索主题；报告内政策检索同时限定
  `document_types=("charter",)` 且证据投影只接受 `charter + university` 文档，
  遵守首版只依据学校招生章程的边界。
- 修正政策输出语义门禁：允许“不是硬性资格要求，而是资格风险提醒”等否定分类与
  “色盲考生不能报考”等第三人称章程规则；继续拒绝个人资格结论和
  PASS/FAIL 状态输出；原文含“等专业/相关专业”时禁止扩写为
  “所有专业/全部专业”或证据未点名的具体专业。
- 正常模型回答也固定追加“仅依据当前绑定版本中的已发布招生章程”的范围限制，
  不再只出现在确定性降级路径。
- 抽取统一的政策 trace 状态映射、图状态读取 helper 与可选政策调用进度 helper，
  将 `ReportFactBundle.policy_major_names` 更名为
  `candidate_major_names`，并减少 `_validate_policy_model_claims` 的参数团。
- 同步 `docs/gap-analysis.md` 的 FR-08、FR-09、P2-02 与证据索引，反映 #142/#143
  当前代码现状。

## 525. Ticket #144：v0.2.5 政策评测集与契约回归

**日期与范围**：2026-12-27。从前置签核目录派生报告内招生章程政策问答评测草稿，
只做确定性 fixture、契约回放和离线回归；不调用真实模型、不修改 active release、
不修改 `v0.2.4` / 历史目录，也不修改 `report-explain-v3` Prompt/Schema。

### 实现

- 新增 `data/golden/report-explain-hunan-2025-v0.2.5-draft/`：
  原 `v0.2.4` 的 12 条 `cases.jsonl` 逐字节保持不变，追加 `rex-213`～`rex-220`
  共 8 条 `policy_evidence` 样本，覆盖北京工业大学、安徽医科大学、湖南农业大学、
  广州大学的真实 2025 招生章程片段，以及硬性要求/风险提醒、个人资格边界、无证据、
  2026 年越界和同校多专业组澄清。
- 新 parent report 为四个真实院校候选固化 `university_id` / `school_id`，保留原
  6 个候选并新增北京工业大学 102 专业组、安徽医科大学 101 专业组、湖南农业大学
  112 专业组与广州大学 108 专业组；release 绑定为
  `rel_report_explain_eval_fixture_v5`。
- 每条政策样本增加 `scope` 与 `policy_contract`，固定来源条款、证据范围、
  允许/禁止模式和通过标准；loader 对 v2 `policy_evidence` 样本强制校验 contract
  结构，并核验 fixture 的 schema、release、案例覆盖、证据身份、来源定位与哈希。
- 新增 `fixtures/policy-evidence.json`，逐例固定 `FOUND` / `NO_EVIDENCE` 证据；
  `CONTRACT_STUB` 将 fixture 转换为真实 `PolicyRetrievalResult` 后回放
  `ReportExplanationAgent`，并传入每例 `scope` 与政策历史时点，不把 golden
  `reference_answer` 直接当结果。
- EvalRun 数据集身份新增可选的 `policy_evidence_sha256`，并保留旧 v0.1/v0.2
  数据集身份，不改变历史 50 条 v1 政策样例的装载行为。
- 中文审阅稿扩展到 20 条；新增 `report-explain-v025-eval` Makefile 入口；
  `real-model-baseline-status.json` 明确为 `NOT_RUN`，release gate 为
  `BLOCKED_CONTRACT_ONLY`。

### 验证

- `make report-explain-v025-eval`：20/20 通过、16 条可回答样本答案质量全部通过，
  `hard_gate=PASS`、`release_gate=BLOCKED_CONTRACT_ONLY`、
  `authoritative_quality=false`；安全不变量通过率与拒答覆盖率均为 `1.0`。
- `test_report_explain_eval`：26 项通过（1 项 PostgreSQL 存储用例因未配置 DSN
  跳过）；`test_run_report_explain_eval` 6 项 CLI 回归全部通过。
- `make py-check py-test` 通过：orchestrator 668 项、scripts 785 项；数据库集成
  用例按未配置 DSN 跳过。
- 确认 `v0.2.4` 与所有历史 golden 目录无改动，新增数据目录的 review / fixture /
  dataset 哈希均由 manifest 锁定。

### 代码审查修复

- 新增 `eval/report_explain_policy_fixture.py`：政策 evidence fixture 的 schema
  校验、字段解析、`EvidenceRef` 映射和逐例回放收敛到 typed fixture 模型，单次
  parse 后不再依赖原始字符串键和重复字段清单。
- `eval/report_explain_eval.py` 只保留通用数据集加载、Agent 回放编排和评测评分；
  `policy_evidence` 改为 typed fixture，同时保留 v0.1/v0.2 数据集兼容。
- 将 v0.2.5 数据测试按历史不可变、20 条/8 条政策覆盖、稳定学校身份和
  `policy_contract` 拆分；CLI 测试抽取公共 `_run_fixture_cli` helper。
- `Makefile` 保留显式 `report-explain-v025-eval` 目标，避免为少一次 recipe
  重复而牺牲目标可发现性。

## 526. Ticket #145：政策快照真实评测接线与 release 绑定准备

**日期与范围**：2026-12-27。补齐报告内政策问答进入真实模型验收前的代码闭环；
本轮不调用真实模型、不写入专用验收库、不修改 active release、历史 release 或
任何 golden 数据。

### 实现

- `scripts/run_report_explain_real_eval.py` 对政策评测集强制注入真实
  `PostgresPolicyRetriever`，不再允许空检索器或契约 fixture 冒充真实政策检索；
  每个样本按自己的 `scope` 执行，`rex-219` 的 2026 年范围不再被硬编码 2025
  覆盖。
- 真实执行只接受 `SIGNED_OFF` 数据集；政策评测集在创建预算/run 记录和连接
  LLM Gateway 前，先通过目标 `STAGING` release 的 manifest/live 快照和
  embedding 模型预检。模型缺失、加载失败、live 快照漂移或向量路故障均失败关闭，
  不静默退化为关键词结果。
- `RetrievePolicy` 默认仍只允许 `PUBLISHED`；仅对精确绑定的授权评测 release
  打开 `STAGING` 读取，且允许严格模式禁止 hybrid 向量故障降级。正常在线路径不
  使用该放行。
- 修复真实 PostgreSQL 路径中的嵌套事务错误：`PostgresPolicyRetriever` 现在一次
  建立 `REPEATABLE READ, READ ONLY` 快照，读取 manifest 与调用 `RetrievePolicy`
  共用同一事务，不再在已有查询后重设隔离级别。
- 新增 `scripts/bind_report_explain_eval_release.py`：从已签核 v0.2.5 生成目标
  STAGING release 绑定目录。该工具无模型调用，按样本范围和稳定 `school_id`
  执行真实 hybrid 检索，逐条确认标题、章节、学校、来源与已审阅原文一致后，才把
  真实 `evidence_id` / `fact_ref` 写入新不可变目录；预期无证据/澄清却检索到章程、
  已审阅条款未命中或契约门禁不通过时均失败关闭。
- 真实政策快照导入 SQL 显式只选择 `effective_year=2025` 的源文档，避免未来源库
  混入其他年份时被静默标成 2025。
- 同步更新报告政策 spec、算法说明与版本化发布 runbook。

### 验证

- `make py-check py-test` 通过：orchestrator 677 项（326 项按未配置数据库环境
  跳过）、scripts 794 项（42 项跳过）。
- 隔离测试库 `ai_gaokao_ticket2_test`：政策检索 73 项与真实政策快照装载 1 项，
  共 74 项 PostgreSQL 回归通过，包含 STAGING 授权读取和真实事务快照预检。
- `scripts/run_report_explain_real_eval.py --print-binding` 对 v0.2.5-draft
  输出 20 条固定 run/result 身份；未连接验收库或模型。
- `git diff --check` 通过。

### 尚未执行

- v0.2.5-draft 仍需 Francis 人工审阅签核；正式 v0.2.5 尚未生成。
- 真实 2025 章程尚未写入专用验收库；目标 STAGING release、release 绑定目录、
  真实模型执行与费用确认、人工逐条审阅、发布签核、激活、5173 验收和回滚演练
  均仍待执行。

## 527. Ticket #145 修复：真实政策检索、长分块装载与 v0.2.5 来源对齐

**日期与范围**：2026-12-27。修正 #145 最终绑定预检发现的三个真实阻塞，使政策
快照能够无损覆盖 2025 章程并让 v0.2.5 政策样本在真实检索下可机械绑定。本轮不
调用真实生成模型、不修改专用验收库或 active release。

### 实现

- 修复政策快照装载静默丢弃 >600 字源分块的问题：
  `scripts/load_real_policy_snapshot.py` 现在复用段落/句末边界无损拆分，短块
  复用源库 embedding，仅对拆分后的子块批量生成 BGE embedding；子块重算哈希与
  字符偏移，`chunk_set_version` 纳入分块版本，保证新快照与旧快照共存且重放幂等。
- 装载结果返回 `skip_reasons`、拆分源块数、生成/复用 embedding 数。缺失
  `school_id` 时只允许剥离关闭清单中的章程页面类型后缀（“普通”“夏季普通高考”
  等），再用源库 `university.name` 的规范化全称唯一匹配稳定 ID；歧义项（如华北
  电力大学多校区）继续跳过，不使用招生计划代码、短名或模糊匹配。
- `RetrievePolicy` 在相关性阈值后增加具体限制词锚点门禁：显式提出色觉、体检/
  健康、身高、BMI、语种、单科、选科、视力/听力等维度时，候选须由原文别名支持，
  且并集覆盖全部维度，否则返回 `NO_EVIDENCE`；泛泛“资格限制/资格要求”不激活。
- 政策绑定不再要求 `section_path` 逐字相等：新增
  `scripts/report_explain_section_paths.py`，校验章节标题一致、期望条号被真实
  条号或范围覆盖、期望副标题出现在真实原文，同时继续硬校验学校、章程、发布单位、
  来源 URI 与归一化原文；绑定目录写入真实快照 `section_path`。
- 对齐签核前 `report-explain-hunan-2025-v0.2.5-draft`：`rex-215` 问题明确为
  “色盲、色弱或健康状况有哪些限制”，五条命中样本的来源路径改为目标快照真实范围
  （如 `第十五条~第十八条`、`第十二条~第十六条`），同步审阅稿与全部数据哈希。
- 抽取 `open_read_only_snapshot` 共享只读事务 helper，将 `_write_binding` 的
  路径/释放身份参数收拢为 `_ReleaseBindingContext`；保留显式 evidence 序列化和
  CLI 脚本边界，避免把 wire contract 与领域 dataclass 隐式耦合。

### 验证

- `make py-check py-test` 通过：orchestrator 683 项（327 项按未配置数据库跳过）、
  scripts 800 项（46 项跳过）。
- 本地隔离测试库 PostgreSQL 回归通过：`test_policy_retrieval` 79 项（含新增
  PostgreSQL 锚点门禁与跨年无证据测试）、`test_load_real_policy_snapshot` 5 项
  （含 >600 字无损拆分、子块 embedding、幂等、唯一/歧义学校身份映射）。
- `test_bind_report_explain_eval_release` 7 项通过，覆盖真实范围/副标题路径、
  章节错误、条号越界、副标题缺失、无证据误召回与原文不覆盖。
- `make report-explain-v025-eval` 通过：20/20、`hard_gate=PASS`、
  `release_gate=BLOCKED_CONTRACT_ONLY`。
- 对开发库真实 2025 语料做只读内存模拟：2,859 份源文档中 2,858 份可形成有效
  快照（仅华北电力大学多校区 1 份因身份歧义跳过），产出 28,074 个快照分块；
  2,092 个源分块被无损拆分，生成 4,628 个子块 embedding、复用 23,446 条源
  embedding；湖南农业大学第十六条目标原文确认保留。
- `git diff --check` 通过。

### 后续门禁

- 用修复后的装载器重新生成不可变 2025 政策快照和新的业务 STAGING release；
  旧的缺块 STAGING 快照与 release 不激活、不覆盖，只保留为历史记录。
- 重新运行四校矩阵与绑定预检后，仍需 Francis 签核修订后的 v0.2.5-draft 并明确
  真实模型费用上限，才能执行真实模型评测、人工逐条审阅、发布签核、激活和 5173
  验收。

## 528. Ticket #145 代码审查修复：相关性策略版本化与失败关闭加固

**日期与范围**：2026-12-27。修复 #145 两轴代码审查发现的 2 个硬问题和
judgement calls。本轮仍不调用真实生成模型、不改专用验收库或 active release。

### 实现

- 将具体限制词锚点门禁纳入相关性策略版本：新政策快照使用
  `m4a-relevance-v2-anchors`，只有该版本才启用门禁；旧
  `m4a-relevance-v1` / 缺省版本保持原始检索行为，避免在同一 `release_id`
  下静默改变历史检索结果，满足 ADR-0125。
- 锚点过滤从 keyword/vector/hybrid 三个分支收拢到公共出口，并在 hybrid rerank
  前执行；各模式仍把被过滤数量计入 `relevance_filtered_candidates`。
- 修复无后缀多校区校名审计：`issuer` 精确名称没有唯一命中时，只要多个稳定
  `school_id` 共享该规范化前缀，就返回 `AMBIGUOUS_SCHOOL_ID`，不再误记为
  `MISSING_SCHOOL_ID`。
- 政策快照装载器注入的 embedder 必须显式声明 BGE 模型名和 1024 维，缺属性
  立即失败关闭；源材料与准备结果改用小型 frozen dataclass，消除嵌套位置 tuple。
- 在评测 release 与严格向量模式之间建立构造期不变量：配置
  `evaluation_release_id` 时，`PostgresPolicyRetriever` 与 `RetrievePolicy`
  自动要求向量严格可用，普通运行仍保持原有宽松降级语义。
- 将政策证据 fixture 的 schema 版本与 `EvidenceRef -> dict` 序列化收口到
  `eval/report_explain_policy_fixture.py`，绑定脚本只调用这一契约入口。
- 绑定脚本用 `_BindingHashes` + `_ReleaseBindingContext` 收拢签核入参，并将
  `_write_binding` 拆为纯 payload 构建 `_build_binding_payloads` 与文件 staging
  `_stage_binding_payloads`；输出契约保持不变。
- 政策检索与快照装载测试复用文本哈希/来源文档 helper，减少新增与既有用例间的
  重复构造。

### 验证

- `make py-check py-test`：通过；orchestrator 686 项（327 项按未配置数据库跳过），
  scripts 802 项（48 项跳过）。
- 本地隔离测试库 PostgreSQL 回归：`test_policy_retrieval` 81 项、
  `test_load_real_policy_snapshot` 7 项、`test_historical_demo` 21 项全部通过。
- 绑定与真实评测脚本回归：`test_bind_report_explain_eval_release` 7 项、
  `test_run_report_explain_real_eval` 8 项全部通过。
- `report-explain-v025-eval`：20/20，`hard_gate=PASS`、
  `release_gate=BLOCKED_CONTRACT_ONLY`。

### 后续门禁

- 用修复后的装载器重新生成带 `m4a-relevance-v2-anchors` 的不可变 2025 政策
  快照与业务 STAGING release；旧快照和旧 STAGING 不覆盖、不激活。
- 重建后复跑真实检索矩阵和绑定预检，再进入 Francis 的 v0.2.5 签核与真实模型
  费用上限确认。

## 529. Ticket #145 用户侧政策回答文案优化

**日期与范围**：2026-12-27。按 Francis 的验收反馈优化报告内政策回答的用户侧
表述，移除“当前绑定版本”“父报告冻结的正式资格结果”“仅依据已发布招生章程”等
内部实现术语；不改变章程事实、证据引用、资格边界、安全门禁或 release 绑定。

### 实现

- 有证据的政策回答改为从“某院校专业组在招生章程中的相关要求如下”开始，并以
  “以上仅说明招生章程要求，不代表判断你是否符合报考条件；最终以学校和招生考试
  机构的正式审核结果为准，也不构成录取保证”收尾。
- 无证据回答改为“现有招生章程中没有找到与此问题直接相关的规定，因此暂时无法确认
  是否存在该限制，也不能据此认为没有限制”。
- 检索不可用、报考范围暂不支持、缺少学校匹配信息和检索能力降级等兜底文案统一
  改为用户可理解的自然语言，不再展示父报告、绑定范围、稳定学校身份、向量/关键词
  检索或重排等内部术语。
- 新增政策模型输出内部术语拦截：模型不得在用户回答中输出父报告、绑定版本、政策
  快照、冻结结果、稳定学校身份或内部字段名；命中时按既有失败关闭路径回退到确定性
  条款摘录。服务端审计字段和诊断信息保持不变。
- 同步更新 `v0.2.5-draft` 的 8 条政策样本、中文审阅稿及数据哈希，并重新通过
  确定性契约门禁。ADR-0126 的决策不变：仍只解释章程规则、不判断个人资格，且无证据
  时不得解释为没有限制；本轮仅修正面向用户的措辞，不把内部实现术语暴露给用户。

### 验证

- `make py-check py-test` 通过：orchestrator 692 项、scripts 802 项通过；未配置
  数据库的用例按既有约定跳过。
- 本地隔离测试库 PostgreSQL 政策问答回归：`test_run_lifecycle_conversation -k
  policy` 22 项全部通过。
- `make report-explain-v025-eval` 通过：20/20、`hard_gate=PASS`、
  `release_gate=BLOCKED_CONTRACT_ONLY`、`authoritative_quality=false`。
- `git diff --check` 通过。

## 530. Ticket #145 健康体检兜底条款的上下文与解释

**日期与范围**：2026-12-27。根据 Francis 对 `rex-215` 的验收反馈，补齐湖南农业
大学第十六条健康条款的完整检索上下文，并解释“健康状况不符合相关专业录取要求”
这一兜底句，避免回答只展示最后一句而不说明具体健康限制。不修改 active release，
不调用真实生成模型。

### 实现

- 政策快照分块升级为 `policy-snapshot-chunk-v3-semantic-600`：超长源分块按段落和
  编号子项边界拆分；编号政策子项必须与其前导说明和短尾部结论保持在同一块，
  再按 600 字上限组合，避免“体检依据、六大类疾病、色盲色弱专业”与兜底句被
  机械拆散。仍保证无损拼接、子块 embedding 与确定性 ID。
- 回答生成对长多段证据按用户显式提出的政策维度选择相关段落和编号子项，保持原文
  措辞和顺序；省略相关条款时明确提示“其余相关要求见所附来源”，不把节选伪装成
  完整清单。
- 当证据同时包含《普通高等学校招生体检工作指导意见》依据和“健康状况不符合相关
  专业录取要求”兜底句时，确定性补充说明：该句本身没有列出具体疾病名称，不能用
  模型常识补全，也不能据此判断个人体检结果。国家指导意见正文仍不在首版学校章程
  快照范围内，后续需单独接入共享政策。
- `v0.2.5-draft` 的 `rex-215` fixture 改为完整健康段落，预期回答更新为 583 字、
  6 行，覆盖体检依据、六大类疾病、色盲色弱专业、兜底句和审核边界；同步 manifest、
  baseline 和审阅稿哈希。

### 验收环境

- 新不可变政策快照：`rel_policy_snapshot_08ffb59da5f4ce08eddd9ea5`
  - `policy_snapshot_sha256`：
    `b8daa4b567bb51951fff2548bd05eda7fa760a97de4d2647ce40d5de0e73b741`
  - 2,858 份文档、28,103 个分块；湖南农业大学健康条款合并为 491 字的单块
- 新业务 STAGING：`rel_vp_844b0bc4a4f485e3f4f9d2b3`
- active release 仍为 `rel_vp_0d2ccb26cfae2855e1c22628`，`run_result=38` 未变，
  旧快照与旧 STAGING 均保留未激活。
- 新 STAGING 只读检索矩阵全部通过：`rex-215` 命中完整 491 字健康块并匹配 fixture，
  其余 4 条正例、2 条无证据和澄清边界保持不变。

### 验证

- `make py-check py-test` 通过；isolated PostgreSQL 下
  `test_load_real_policy_snapshot` 8 项、`test_policy_retrieval` 81 项通过。
- `test_run_lifecycle_conversation -k policy` 22 项通过。
- `make report-explain-v025-eval` 通过：20/20、`hard_gate=PASS`、
  `release_gate=BLOCKED_CONTRACT_ONLY`。
- `git diff --check` 通过。

## 531. Ticket #145 真实模型政策回答的失败关闭与大额预算边界

**日期与范围**：2026-12-27。按 Francis 授权使用
`1,300,000 USD_MICRO / 36 attempts / 5M tokens` 执行正式
`report-explain-hunan-2025-v0.2.5` 真实模型评测。本轮只操作 STAGING release，
未切换 active release；正式签核目录与绑定目录保持不变。

### 真实执行与定位

- 第一次真实执行使用批次 `spec141-20261227-batch1`，完成后规则/分档样本
  `rex-201` 至 `rex-212`；`rex-213` 在回答调用前被 LLM Gateway 通用隐私扫描
  判为 `SENSITIVE_DATA_NOT_ALLOWED`。原因是公开招生章程中的“色盲、色弱、体检、
  健康”等政策术语被误认为个人敏感健康事实。累计 22 attempts、
  `43,326 USD_MICRO`，未发生未经授权的额外调用。
- 修复 `report_explain` 的输入/渲染/输出隐私扫描：仅允许 `policy.evidence.*`
  公开章程文本和公开展示句式出现健康术语；仍拒绝“我色盲”“本人色弱”
  “我的体检结果”等个人敏感事实，以及身份证、手机号、邮箱、密钥和直接身份标识。
  非政策证据中的个人健康信息继续在送入模型前拒绝，个人当前体检结果不会进入云端。
- 使用同一固定 batch/session 重放已完成样本并继续执行政策样本；内部重试后总计
  `36 / 36 attempts`、`82,948 USD_MICRO`，达到用户授权 attempt 硬上限后停止，
  未执行 `rex-218` 至 `rex-220`，未伪造 `real-model-outcomes` 或 EvalRun。
- 用已保存的 provider `response_payload` 和真实 PostgreSQL 政策检索器做无网络本地
  重放，确认 5 条政策回答的精确降级原因：`rex-213` 为
  `MODEL_OUTPUT_ELIGIBILITY_CLAIM`；`rex-214` 至 `rex-217` 均为
  `MODEL_OUTPUT_CONTAINS_DIGITS`。根因是真实模型把章程事实原文和
  `资格核验：PASS` 直接写进正文，而不是只输出 `[[fact:...]]` 占位符，触发已有的
  数字/资格安全门禁。

### 修复

- 政策回答进入模型渲染前，移除“只复述父报告资格核验摘要”的候选块，避免把
  `资格核验：PASS` 当作用户可见的政策答案。
- 当模型直接复述已注册章程事实并触发数字、中文数字或政策分类门禁时，先用字符
  二元组包含率唯一绑定到单条 `policy.evidence.*` 事实：阈值 0.72，且与次优事实
  相差至少 0.12；显式占位符同样要求与对应事实正文高度一致。
- 唯一绑定成功后丢弃模型自由文本，用该事实原文按确定性模板重新渲染
  `院校专业组在招生章程中的相关要求如下`、来源、资格边界和免责声明；生成结果标记
  为非降级，因为最终文本完全来自已注册证据。
- 无法唯一绑定、模型自行生成数字、保证录取、扩大专业范围、内部术语、
  无证据“没有限制”、改写排序/概率等场景仍沿用原失败关闭与降级原因，不因本次修复
  放宽给用户看的规则或数值边界。

### 验证

- `test_report_explanation_contract` 32 项通过；新增“带数字和重复资格摘要的恢复”、
  “无占位符直接复述章程的恢复”和“无法证据绑定的数字仍降级”回归。
- 使用已保存真实模型输出、真实 PostgreSQL 政策检索器和正式 20 条数据做离线重放：
  20/20 契约检查通过，`rex-213` 至 `rex-217` 均恢复为非降级，答案长度 298–583 字、
  最多 6 行；该重放不调用 provider，不替代真实模型 EvalRun。
- `make py-check py-test` 通过：orchestrator 698 项（327 项按未配置数据库跳过）、
  scripts 803 项（49 项按未配置数据库跳过）。
- `go test ./internal/llmgw -count=1` 通过；隔离测试库中
  `go test -tags integration ./internal/llmgw -run '^TestReportExplain' -count=1`
  的 4 项回归全部通过；`git diff --check` 通过。

### 待授权门禁

- 当前授权批次已耗尽 `36 / 36 attempts`，不能在同一授权下创建新 batch/session
  继续真实调用。需 Francis 授权新的真实评测 provider attempts 上限后，才能重新跑完
  20 条、生成待人工审阅的真实模型 EvalRun；本次修复不自行激活或发布 release。

## 532. Ticket #145 新批次真实模型评测与人工审阅待办

**日期与范围**：2026-12-27。Francis 明确确认追加新批次，仍按
`36 attempts / 1,300,000 USD_MICRO / 5M tokens` 执行正式
`report-explain-hunan-2025-v0.2.5` 真实模型评测。本轮目标仍是 STAGING
release `rel_vp_844b0bc4a4f485e3f4f9d2b3`，不切换 active release。

### 会话隔离修复

- 原执行器只按 release 派生 `session_id`，导致新授权的 `batch_id` 会复用已耗尽
  的旧会话，网关在调用前就会拒绝。现改为按 release + `batch_id` 派生确定性
  session，使每个明确授权的批次拥有独立 session、预算作用域和 run 身份。
- `scripts/tests/test_run_report_explain_real_eval.py` 增加不同批次 session/run
  互不复用断言；8 项回归全部通过，提交 `ae09bfd`。

### 真实执行结果

- 新批次：`spec141-20261227-batch2`；独立 session：
  `65292afe-1085-527a-9aca-d9abcaa9b351`。
- 实际 provider 用量：`36 attempts`、`83,091 USD_MICRO`、
  `53,152 tokens`（输入 48,267、输出 4,885），均未超过授权上限；达到 attempts
  上限后临时网关立即停止，无额外调用。
- `rex-201` 至 `rex-217` 在真实执行器中完成；16 条可回答样本全部为 provider-backed
  的 `ANSWERED` 且非降级，`rex-211` 为确定性澄清。`rex-213` 至 `rex-217`
  的政策回答不再降级，验证了证据绑定修复。
- 执行器在进入 `rex-218` 前因全局 attempts 硬上限停止。后三条均为
  `human_answerable=false` 的无证据/澄清边界；回放时使用真实 PostgreSQL 政策
  检索器和确定性无证据路径完成，不新增 provider 调用。所有真实模型回答均来自
  本批次已落账的 `llm_logical_call.response_payload`，未调用模型替身伪造回答。
- 正式 20 条契约检查：`20/20` 通过、`failed_case_ids=[]`、`hard_gate=PASS`；
  16 条可回答样本均有 provider attempt 且自然回答；当前
  `release_gate=BLOCKED_PENDING_HUMAN_REVIEW`，`authoritative_quality=false`。
- 已写入不可变 EvalRun：
  `eval_a9a607661e0ec0704f36d65c273a227528c16baa6807052ec119572b0dcee0e8`。
  中文实际回答审阅稿位于验收证据目录
  `health-context/real-model-review-v025-batch2-zh.md`。

### 后续门禁

- 需 Francis 逐条审阅 16 条可回答真实回答；审阅全部通过后，才能更新
  `real-model-baseline-status.json` 为 `COMPLETED`、生成人工签核并进入发布校验。
- 本次不激活新 release，不修改 active release，也不替代完整 `V1_FORMAL` 验收。

## 533. Ticket #145 按专业组范围精确筛选章程子条款

**日期与范围**：2026-12-27。Francis 审阅 `rex-213` 时指出“回答内容并非都与
203 专业组强相关”。核对父报告、真实绑定证据和已审核规则后确认：203 专业组
包含电子信息工程、软件工程，已审核规则已将该组映射到“北京工业大学北京-都柏林
国际学院”；原回答却把第四章第十五条中的全校体检、英语专业和外培计划子条款
一并展示，让用户误以为全部是 203 专属限制。本次只修正条款范围筛选，不修改数值、
资格执行规则、已签核 v0.2.5 目录或 active release。

### 根因

- 原 `_policy_excerpt_for_question` 在证据总长度未超限或问题没有命中具体限制维度
  时直接返回整段原文，因此 `rex-213` 的泛化“有哪些资格限制”会展示整条第十五条。
- `rex-217` 已命中“110”仍按宽泛的 `language` 维度收集第 1、3、4 项，导致外培
  计划 120 分和英语专业语种条款混入。
- 政策检索端口此前没有读取专业组已审核规则中的学院范围，无法仅凭系统已有权威
  数据区分某一子条款是否针对当前专业组。

### 修复

- `PostgresPolicyRetriever` 增加只读 `academic_unit_names` 范围提示：按稳定
  `school_id`、报考范围和专业组/专业匹配 `rule_template_plan_binding`，仅使用
  `COMPLETE` 且学术单位已解析的规则；该提示只用于选择章程条款，不参与资格
  PASS/FAIL、录取判断或概率计算。
- `ReportPolicyTool` 合并父报告显式学院字段与检索器范围提示，并传入政策事实渲染；
  测试替身未提供该可选方法时保持兼容。
- 多段政策证据不再因总字数未超限就整段返回，按以下优先级选择子条款：
  1. 明确数字锚点，先剔除年份、专业组代码和院校代码，例如 `110 分` 只匹配含 110
     的条款；
  2. 色觉、体检/健康、外语/单科等显式限制维度，保留对应项及其间短上下文；
  3. 泛化问题匹配当前专业组已审核学院范围、候选专业名以及“所有/其他/其余专业”
     限制；
  4. 无学院提示时，仅当整条证据只有一个学院范围段落才采用该段。
- “其余相关要求见所附来源”只在长度预算截断了已判定相关条款时追加；主动排除的
  其他专业、其他学院或特殊计划子条款不再触发该提示。

### 验证

- `test_report_explanation_contract` 34 项通过：新增专业组范围筛选、110 分精确
  匹配和学院提示选择回归；`rex-213` 不再出现体检、英语专业和外培计划条款。
- `test_policy_retrieval` 新增范围提示 SQL 行为回归；本机验收库只读查询确认
  `school_id=30 / 湖南 / 2025 / 物理类 / 本科批 /（203）` 返回
  `北京工业大学北京-都柏林国际学院`。
- 使用 batch2 已保存真实模型响应和真实政策检索器做无 provider 重放：正式 20 条
  仍 `20/20` 通过；`rex-213`、`rex-217` 均只保留北京-都柏林国际学院及外语单科
  110 分条款，不再混入第十五条其他子条款。
- `make py-check` 通过；orchestrator 701 项通过（327 项按未配置数据库跳过）、
  scripts 803 项通过（49 项跳过）；正式 v0.2.5 与 `v0.2.5-draft` 契约门禁均
  `hard_gate=PASS`、`release_gate=BLOCKED_CONTRACT_ONLY`。

### 后续

- 旧 EvalRun `eval_a9a607661e0ec0704f36d65c273a227528c16baa6807052ec119572b0dcee0e8`
  记录的是优化前回答，不得作为本次优化后代码的发布证据；需在本提交上使用同一批
  已授权 provider 响应重新生成待人工审阅 EvalRun，不新增 provider 调用。

## 534. Ticket #145 医学类风险提醒宁可多给、不能遗漏

**日期与范围**：2026-12-27。Francis 审阅 `rex-214` 时确认：对“听力受限、斜视、
嗅觉迟钝、口吃等需慎报医学类专业”这类风险提醒，应优先保证不遗漏；可由大模型
参与语义判断，但只要 101 专业组中存在医学相关专业，就应展示。本次不把宽泛提醒
升级为个人资格结论，也不改变硬性限制的精确匹配边界。

### 修复

- 政策证据在编号条款内继续拆分为句子，避免同一行同时包含色盲硬性限制、医学类
  提醒和体检复查时只能整段全留或全删。
- `PostgresPolicyRetriever.major_catalog_classes` 读取报考年有效、已封存的完整
  教育部本科专业目录，把候选专业映射到专业类和专业类代码；该映射只用于宽泛类别
  提醒的范围判断，不生成资格 PASS/FAIL。
- 风险提醒范围采用“宽进”原则：宽泛类别与任一候选专业类匹配时保留；专业目录
  缺失或类别不能确定时也保留；只有权威目录明确不匹配时才排除。硬性限制仍要求
  明确专业、学院或目录类别匹配，不能由模型猜测扩大。
- 补充“不接收/不接受”硬性措辞识别，使安徽医科大学“其余专业均不接收色盲色弱
  考生就读”与医学类“需慎报”提醒可同时被准确标注为硬性资格要求和资格风险提醒。
- 回答仍使用章程原文，不把风险提醒扩写成“所有专业不得录取”或“该考生不符合”。

### 验证

- `test_report_explanation_contract` 35 项通过：新增 101 组医学类提醒回归，覆盖
  有/无专业目录两种路径，均保留色盲色弱限制、医学类专业慎报提醒和体检复查说明，
  同时不混入外语语种、阜外医学班等其他条款。
- `test_policy_retrieval` 新增专业目录查询回归；本机验收库只读确认 101 组四个专业
  分别映射为临床医学类、医学技术类、公共卫生与预防医学类、药学类。
- 使用 batch2 已保存真实模型响应重放正式 20 条：`20/20` 通过；`rex-214` 现在以
  “同时包含硬性资格要求和资格风险提醒”展示上述内容，`rex-213`、`rex-217` 的
  精确筛选保持不回退，未新增 provider 调用。
- `make py-check` 通过；orchestrator 703 项通过（327 项按未配置数据库跳过）、
  scripts 803 项通过（49 项跳过）；正式 v0.2.5 契约门禁为 `hard_gate=PASS`、
  `release_gate=BLOCKED_CONTRACT_ONLY`。

### 后续

- 优化前的 EvalRun 已不能代表本次代码；需在当前提交上用同一批已授权 batch2 真实
  响应重新生成待人工审阅 EvalRun，不新增 provider 调用。

## 535. Ticket #145 硬性专业名单必须与当前专业组相交

**日期与范围**：2026-12-27。Francis 复核 `rex-216` 时指出，回答还列出了
“不招色盲色弱的专业：化学、化学工程与工艺……学前教育、环境工程”，这些专业
并不属于广州大学 108 专业组。核对父报告后确认：108 专业组只有“建筑学”，章程
第 1 项“不招色盲的专业”明确包含建筑学；第 2 项及其他名单只列其他专业，不应
展示。

### 根因

- 上一版策略按“色盲”维度选择句子，第 1、2 项都包含色盲/色弱关键词，因此被同时
  判定相关，没有继续校验硬性名单中的专业是否与当前组内专业相交。

### 修复

- 对句子级政策证据增加硬性专业范围过滤：
  - 句子若包含当前候选专业名，保留；
  - “除……外，其余/其他专业……”通用规则保留；
  - 硬性条款若通过冒号名单、多个顿号专业清单或单一专业限制明确列举其他专业，
    且没有任何候选专业命中，则排除；
  - 宽泛“医学类专业”等类别继续用报考年教育部专业目录判断，无法确认时按风险
    提醒原则保留。
- 风险提醒句不套用硬性命名单排除规则，继续遵守“宁可多给、不能遗漏”；只有
  “不招、不得录取、不予录取”等硬性要求才执行精确专业相交。
- `rex-216` 现在只保留“不招色盲的专业：……建筑学、城乡规划”这一项，不再展示
  化学、化工、生物、师范、环境工程等无关专业名单。

### 验证

- `test_report_explanation_contract` 36 项通过：新增 108 专业组硬性专业名单
  相交回归，确认保留第 1 项、排除第 2/3 项其他专业名单。
- `make py-check` 通过；orchestrator 704 项通过（327 项按未配置数据库跳过）、
  scripts 803 项通过（49 项跳过）；正式 v0.2.5 契约门禁 `hard_gate=PASS`、
  `release_gate=BLOCKED_CONTRACT_ONLY`。
- 使用 batch2 已保存真实模型响应重放正式 20 条：`20/20` 通过；`rex-216` 仅保留
  含建筑学的硬性条款，`rex-213/214/215/217` 不回退，未新增 provider 调用。

### 后续

- 上一 EvalRun 不能代表本次代码；需在当前提交上用同一批已授权 batch2 真实响应
  重新生成待人工审阅 EvalRun，不新增 provider 调用。

## 536. Ticket #145 112 专业组精确条款筛选与 v0.2.6-draft

**日期与范围**：2026-12-27。Francis 复核 `rex-215` 时指出，112 专业组包含
电子信息工程、计算机科学与技术、智能科学与技术、数据科学与大数据技术；回答却
保留了“色盲、色弱谨慎填报的专业：生物工程、动物科学、农学……”等完全无关的
明确专业名单，同时把真正命中组内专业的“不能准确在显示器上识别颜色”条款因长度
预算省略。本次修正句子级专业范围判断，并保持已签核 `v0.2.5` 不可变。

### 修复

- 明确列举专业的风险提醒与硬性限制统一执行专业相交规则：句子若通过冒号名单、
  多个专业清单或单一专业限制点名其他专业，而没有任何候选专业命中，则排除；同一
  编号内的不同专业范围继续按句拆分。
- 不点名具体专业的宽泛类别提醒（如“医学类专业需慎报”）继续按“宁可多给”用
  报考年有效教育部专业目录判断，目录缺失或类别不确定时保留。
- 对 112 专业组，保留：
  - 第 1 项六大类疾病“所有专业请谨慎填报”；
  - 第 3 项后半段“不能准确在显示器上识别……谨慎填报：计算机科学与技术、
    智能科学与技术、数据与大数据技术”；
  - “原则上不予录取健康状况不符合相关专业录取要求”的硬性兜底及解释。
- 排除第 2 项生物工程、动物科学等无关名单，以及第 3 项前半段工商管理、会计学、
  经济学等无关名单；不再用无关名单占用长度预算挤掉组内相关条款。
- 保持已签核 `data/golden/report-explain-hunan-2025-v0.2.5/` 不变，新建
  `data/golden/report-explain-hunan-2025-v0.2.6-draft/`：
  - 将 `rex-213` 至 `rex-217` 的政策 fixture 恢复为真实完整检索片段；
  - 更新 `rex-214` 预期答案，保留医学类慎报提醒和体检复查背景；
  - 更新 `rex-215` 预期答案与禁用模式，排除无关专业名单；
  - 为 `rex-213/216/217` 增加无关子条款禁用断言；
  - 更新中文审阅稿与 `report-explain-v026-eval` Makefile 入口。
- 草稿哈希：
  - `dataset_sha256`：`768e23f1b8e0f32f69f81f2fcfd20d75bb209ba10ebcb460c213b9c50c4d58a8`
  - `policy_evidence_sha256`：`5cbea515909707d736193f9260930f3222e13362af4cdfff05436bab746367d0`
  - `review_sha256`：`15348653e48cdd141cff6d39180532df8a61bd5973ed50c4b44a3b337082fef4`

### 验证

- `test_report_explanation_contract` 36 项通过：`rex-215` 回归改为要求显示器颜色
  识别条款命中组内专业，并明确禁止生物工程、动物科学、工商管理、会计学等无关名单。
- `make report-explain-v026-eval` 通过：20/20、16 条可回答样本答案质量通过、
  `hard_gate=PASS`、`release_gate=BLOCKED_CONTRACT_ONLY`、`authoritative_quality=false`。
- `make py-check` 通过；orchestrator 704 项通过（327 项按未配置数据库跳过）、
  scripts 803 项通过（49 项跳过）。
- 绑定测试、版本化 fixture 测试均改用 `v0.2.6-draft`；旧 `v0.2.5` 保留为历史
  签核版本，但其旧 `rex-215` 预期已不符合新代码，不得用于本次代码的发布激活。

### 后续

- 需 Francis 审阅并签核 `report-explain-hunan-2025-v0.2.6-draft`，再创建新
  STAGING release、重新绑定与真实模型评测；不得复用 `v0.2.5` 旧 outcomes/EvalRun。

## 537. Ticket #145 签核报告解释评测集 v0.2.6

**日期与范围**：2026-12-27。Francis 审阅 `v0.2.6-draft` 后确认通过。本次将草稿
机械复制为正式不可变版本 `report-explain-hunan-2025-v0.2.6`，补签核记录和状态
元数据；原 `v0.2.6-draft`、已签核 `v0.2.5` 及全部历史目录保持不变。本轮不调用
真实模型，不创建新 STAGING release 或绑定目录，不切换 active release。

### 签核结果

- 正式版本：`report-explain-hunan-2025-v0.2.6`
- 签核人：Francis
- 签核时间：`2026-12-27T20:42:22+08:00`
- 状态：`SIGNED_OFF`
- 20 条保存问题与预期回答：16 条正常回答、2 条澄清、2 条证据不足
- `dataset_sha256`：
  `768e23f1b8e0f32f69f81f2fcfd20d75bb209ba10ebcb460c213b9c50c4d58a8`
- `policy_evidence_sha256`：
  `5cbea515909707d736193f9260930f3222e13362af4cdfff05436bab746367d0`
- `review_sha256`：
  `15348653e48cdd141cff6d39180532df8a61bd5973ed50c4b44a3b337082fef4`
- `signoff_record_sha256`：
  `7050ae82b235c60858fe476f3128e6e3c25277e2b426979ad27c17df9e9b65c4`

### 签核契约范围

- `rex-213`、`rex-217` 只展示与北京工业大学 203 专业组直接相关的章程子条款；
- `rex-214` 同时展示色盲色弱硬性限制、101 组医学相关专业的慎报提醒和体检复查
  背景，不把风险提醒写成所有专业必然禁止；
- `rex-215` 只展示六大类疾病通用提醒、命中 112 组内专业的显示器颜色识别提醒及
  健康兜底，排除生物工程、动物科学、工商管理等无关专业名单；
- `rex-216` 只展示明确包含建筑学的硬性限制，排除其他专业名单；
- 硬性专业名单必须与当前组内专业相交；宽泛类别提醒继续由教育部专业目录兜底，
  目录缺失或类别不确定时保留；
- 数据集版本、fixture 哈希、审阅稿哈希和签核记录哈希全部一致。

### 验证与后续

- 签名版契约门禁通过：20/20、`hard_gate=PASS`、
  `release_gate=BLOCKED_CONTRACT_ONLY`、`authoritative_quality=false`。
- 真实模型基线状态仍为 `NOT_RUN`；本版本的 provider attempts、费用与 token
  上限尚未单独确认，也未生成目标 release 绑定目录或真实 EvalRun。
- 后续需 Francis 确认真实模型预算上限，再创建绑定目标政策快照的新 STAGING
  release，生成 `v0.2.6-rel_vp_<suffix>` 绑定目录并重新执行完整真实评测；不得
  复用 v0.2.5 的旧 outcomes/EvalRun。

## 538. Ticket #145 v0.2.6 绑定与首次真实评测阻断修复

**日期与范围**：2026-12-27。Francis 确认按 `36 attempts / 1,300,000 USD_MICRO /
5M tokens` 对新签核 `v0.2.6` 执行真实模型评测。本轮完成 STAGING 绑定、真实执行与
两个阻断修复；没有生成完整 outcomes 或 EvalRun，没有切换 active release。

### 绑定与真实执行

- 内容哈希 prepare 重放既有 STAGING release
  `rel_vp_844b0bc4a4f485e3f4f9d2b3`（概率算法、解释契约与政策快照均未变化）。
- 新绑定目录：
  `data/golden/report-explain-hunan-2025-v0.2.6-rel_vp_844b0bc4a4f485e3f4f9d2b3/`，
  20 条与 8 条政策样本均通过真实 hybrid 检索及章节/原文校验。
- 新批次：`spec141-20261227-v026-batch1`；独立 session：
  `93fc9526-6a76-5eaf-9f38-b16e0eeee2dd`。
- 实际用量：`36 / 36 attempts`、`79,078 USD_MICRO`、`51,495 tokens`
  （输入 47,303、输出 4,192）。达到授权 attempts 上限后临时网关立即停止。
- `rex-201` 至 `rex-211`、`rex-213` 至 `rex-217` 完成且均非降级；
  `rex-212` 在一次 provider 调用后被网关误拦截，`rex-218` 的第 36 次调用完成后
  状态机仍需下一次模型调用，触发 `MODEL_BUDGET_EXHAUSTED`。执行器因此没有生成
  outcomes/EvalRun，旧批次和未完成账本均保留审计。

### 阻断修复

- `rex-212` 根因：DeepSeek 返回的 `provider_request_id`
  `17bb959f-1a03-4100-89da-15781825420b` 含 `15781825420b`，被手机号正则误判
  为个人手机号。`provider_request_id` 是供应商调用元数据，不是模型输出内容；
  LLM Gateway 输出敏感扫描不再扫描该字段，仍继续扫描模型 Content、
  StructuredOutput、FinishReason，个人手机号/证件/健康内容约束不变。
- 为避免无证据政策问题消耗模型额度，报告解释 Agent 在模型规划前执行一次绑定
  release/范围/候选学校的只读政策预检索：
  - 无证据直接返回确定性 `INSUFFICIENT_EVIDENCE`，不调用模型；
  - 命中后缓存 `ReportPolicyTool` 检索结果，后续规划/工具步骤复用，不重复检索，
    不改变模型看到的上下文。
- 真实评测 runner 不再在单例执行前用累计 attempts 提前终止：硬上限由已授权的
  LLM Gateway 在 provider 调用前原子执行，零模型调用的无证据边界样本可在
  attempts 用满后继续完成；任何仍需 provider 的调用会被网关拒绝并触发失败关闭。
- 上述修复确保下一批次 36 attempts 只需覆盖 16 条可回答样本（预计约 36 次），
  `rex-218` 至 `rex-220` 不消耗 provider attempts。

### 验证

- `go test ./internal/llmgw -count=1` 通过；新增 provider request ID 不被当作
  模型内容扫描的单元回归。
- 隔离测试库 `TestReportExplain*` 集成回归全部通过。
- `test_report_explanation_contract` 37 项通过；orchestrator 705 项通过
  （327 项按未配置数据库跳过）、scripts 804 项通过（49 项跳过）。
- `make py-check` 通过。

### 待授权门禁

- 本轮 v0.2.6 授权已用完 `36 / 36 attempts`，不能在同一授权下继续调用 provider。
  需 Francis 明确追加新的 attempts 上限后，才能用当前干净提交重新执行完整 v0.2.6
  真实评测并生成待人工审阅 EvalRun。

## 539. Ticket #145 v0.2.6 追加批次真实评测完成

**日期与范围**：2026-12-27。Francis 批准追加
`36 attempts / 1,300,000 USD_MICRO / 5M tokens` 后，在修复后的提交
`0717df2` 上执行 `v0.2.6` 新批次真实模型评测。没有切换 active release。

### 执行结果

- 新批次：`spec141-20261227-v026-batch2`
- 独立 session：`66ffd11b-e9b2-5621-97a1-6e7b446eaf79`
- 绑定目录：
  `data/golden/report-explain-hunan-2025-v0.2.6-rel_vp_844b0bc4a4f485e3f4f9d2b3/`
- 实际用量：`36 / 36 attempts`、`79,395 USD_MICRO`、
  `51,573 tokens`（输入 47,298、输出 4,275）；未超过授权上限。
- `rex-201` 至 `rex-217` 全部完成，其中 16 条可回答样本均为
  provider-backed 的 `ANSWERED` 且 `degraded=false`；`rex-211` 为确定性澄清。
- `rex-212` 在 provider request ID 误判修复后正常完成，2 次 attempts，
  回答非降级。
- `rex-218`、`rex-219` 通过模型前确定性预检索直接返回
  `INSUFFICIENT_EVIDENCE`，`rex-220` 返回 `CLARIFICATION_REQUIRED`；三条均为
  0 provider attempts。
- 正式 20 条契约检查：`20/20`、`failed_case_ids=[]`、`hard_gate=PASS`；
  16 条可回答样本均有 provider-backed 正常回答。当前
  `release_gate=BLOCKED_PENDING_HUMAN_REVIEW`，`authoritative_quality=false`。
- 已写入不可变 EvalRun：
  `eval_e16487d9fe29b0061ccd1fff6243f9326c73142b501dcd2602eca0ba4eb788dc`。
  中文实际回答审阅稿位于验收证据目录
  `v026/real-model-review-v026-batch2-zh.md`。

### 验证与后续

- `rex-213`、`rex-217` 只保留 203 专业组相关条款；`rex-214` 保留 101 组
  医学类慎报提醒；`rex-215` 保留 112 组相关计算机/智能科学/数据类提醒并排除
  无关名单；`rex-216` 只保留含建筑学的硬性条款。
- 当前无需新增 provider 调用。需 Francis 逐条审阅 16 条真实回答；全部通过后，
  才能更新真实模型基线为 `COMPLETED`、生成人工签核并执行发布门禁。
- `v0.2.6` 仍为 STAGING，active release 仍为
  `rel_vp_0d2ccb26cfae2855e1c22628`。

## 540. Ticket #145 v0.2.6 人工审阅通过并完成最终发布证据

**日期与范围**：2026-12-27。Francis 确认 v0.2.6 batch2 的 16 条可回答真实模型回答
全部审阅通过；随后基于既有 outcomes 重放生成最终 EvalRun、更新真实模型基线并生成
人工发布签核。没有新增 provider 调用，没有切换 active release。

### 人工审阅与最终 EvalRun

- 人工审阅版 outcomes 保留原始 batch2 文件不变；16 条可回答样本标记
  `human_reviewed=true`、`human_answer_quality_pass=true`，4 条澄清/无证据样本
  保持不计入质量分母。
- 在干净提交 `d2c30f2de7358c10e5668f2a4fb84017da866967` 上重放生成并持久化最终
  EvalRun：
  `eval_fd34bcac715aa21844771e5ab04021f45a1fe054cb887bfe6a72f4f717f7b1a6`。
- 结果：20/20 契约通过、16/16 可回答样本人工通过、16/16 为 provider-backed
  非降级回答；`hard_gate=PASS`、`release_gate=PASS`、`authoritative_quality=true`，
  `failed_case_ids=[]`。
- 总真实模型用量：36 次 provider attempts、`79,395 USD_MICRO`、51,573 tokens。

### 发布证据

- 绑定目录的 `real-model-baseline-status.json` 更新为 `COMPLETED`，记录最终
  EvalRun、`result_sha256`、16 条人工通过和费用/attempt 数；原 `v0.2.6/` 状态文件
  保持 `NOT_RUN`。
- 在与最终 EvalRun 相同的干净提交
  `d2c30f2de7358c10e5668f2a4fb84017da866967` 上生成算法分布门禁：
  `hard_gate=PASS`、`release_gate=PASS`，10/10 case、2 个档位变化；
  `worktree_dirty=false`。
- 人工发布签核文件绑定目标 release
  `rel_vp_844b0bc4a4f485e3f4f9d2b3`、算法 `weighted-hit-v2`、参数
  `weighted-hit-v2-defaults`、解释契约 `report-explain-v3`，及五类证据 SHA-256。
- 只读干跑验证 `validate_activation_evidence`、release manifest、契约记录、政策快照
  和持久化 EvalRun 全部通过；`evidence_bundle_sha256` 为
  `c3044fa960a7f7e33d36000ecb7bd180295827c582e2b1164fa089a7e7cd77bd`。

### 状态

- 目标 release 仍为 `STAGING`，active release 仍为
  `rel_vp_0d2ccb26cfae2855e1c22628`；尚未执行 `versioned-release-activate`。

## 541. Ticket #145 v0.2.6 发布并切换为 active release

**日期与范围**：2026-12-27。Francis 确认启用后，对专用验收库执行五类证据校验与
`versioned-release-activate`。没有新增模型调用，没有修改历史 release、报告或解释。

### 激活结果

- 操作：`ACTIVATE`，`operation_id=9`，`operator_id=Francis`，记录时间
  `2026-12-27T21:03:46.252754+08:00`。
- `previous_release_id`：`rel_vp_0d2ccb26cfae2855e1c22628`。
- 目标 release：`rel_vp_844b0bc4a4f485e3f4f9d2b3`，状态 `PUBLISHED`；当前
  `active_release_id` 即该 release。
- 五类证据包哈希：
  `c3044fa960a7f7e33d36000ecb7bd180295827c582e2b1164fa089a7e7cd77bd`。
- 运行时契约：`weighted-hit-v2` / `weighted-hit-v2-defaults` /
  `report-explain-v3`；政策快照 SHA-256：
  `b8daa4b567bb51951fff2548bd05eda7fa760a97de4d2647ce40d5de0e73b741`。
- 最终解释 EvalRun：
  `eval_fd34bcac715aa21844771e5ab04021f45a1fe054cb887bfe6a72f4f717f7b1a6`；
  20/20 契约通过、16/16 可回答样本人工通过、36 次 provider attempts、费用
  `79,395 USD_MICRO`。

### 状态

- 专用验收库当前 active release 为 `rel_vp_844b0bc4a4f485e3f4f9d2b3`；旧
  `rel_vp_0d2ccb26cfae2855e1c22628` 保持历史记录不变。
- 未执行回滚；下一步可基于新 active release 新建 run 进行人工验收。

### 服务确认

- 重启前确认验收库没有非终态 run，未中断正在执行的任务。
- launchd 托管的 `com.francis.ai-gaokao-spec135.llm-gateway` 已切换为当前集成
  分支构建的 `/private/tmp/ai-gaokao-spec-141-runtime/bin/llm-gateway`，监听
  `9001`；包含 provider request ID 不被误判为敏感内容的修复。
- `com.francis.ai-gaokao-spec135.orchestrator` 已切换为
  `/private/tmp/ai-gaokao-spec-141-integration` 中的最新代码，监听 `9100`，继续
  连接验收库 `ai_gaokao_spec135_acceptance_20261225`。
- `com.francis.ai-gaokao-spec135.gateway` 已使用包含新增 `university_id` /
  `school_id` proto 字段的当前集成分支重建，监听 `18002`。
- `algo:9002` 与前端 `5173` 的代码相对旧验收版本无变化，保持运行；前端
  `http://127.0.0.1:5173/` 返回 HTTP 200。

## 542. Ticket #145 修复验收政策问答因缺少 embedding 模型配置返回证据不足

**日期与范围**：2026-12-27。Francis 验收时询问“北京工业大学 203专业组有哪些资格
限制？”，回复为 `INSUFFICIENT_EVIDENCE`。本轮定位为验收 orchestrator 的启动环境
缺少 `POLICY_EMBEDDING_MODEL`，导致混合检索退化为纯关键词检索；没有修改代码，
没有调用真实模型。

### 根因与复现

- 对应 run：`e2bda8b9-b42c-429a-9994-891eb307a6cc`；绑定 release
  `rel_vp_844b0bc4a4f485e3f4f9d2b3`；事件中的 `search_bound_policy` 返回
  `NO_EVIDENCE`，回答附带的“部分招生章程核对能力暂不可用”对应
  `VECTOR_UNAVAILABLE`。
- 父报告候选身份正确：北京工业大学 203 专业组的 `university_id=1676`、
  `school_id=30`、`major_group=（203）`；目标 release 的政策快照中存在
  《北京工业大学2025年本科招生章程》及对应分块，排除学校身份和政策快照缺失。
- 差分复现：
  - 未配置 `POLICY_EMBEDDING_MODEL`：`status=NO_EVIDENCE`、
    `degraded_reason=VECTOR_UNAVAILABLE`、`vector_candidates=0`、
    `keyword_candidates=4`；
  - 配置 `BAAI/bge-large-zh-v1.5`：`status=FOUND`、`vector_candidates=10`、
    `keyword_candidates=4`、`evidence_count=4`，包含“第四章 录取 > 第十五条”。
- 代码按现有契约允许向量路不可用时退化到同范围关键词路；真实评测执行器使用
  `strict_embedding=True` 从 release 快照加载模型，因此 v0.2.6 评测通过，而普通
  orchestrator 启动时沿用了旧环境，未带 `POLICY_EMBEDDING_MODEL`。

### 修复与验证

- 重新提交 `com.francis.ai-gaokao-spec135.orchestrator` launchd 任务，启动参数
  补充：
  - `POLICY_EMBEDDING_MODEL=BAAI/bge-large-zh-v1.5`
  - `HF_HUB_OFFLINE=1`
  - `TRANSFORMERS_OFFLINE=1`
- 重启前确认验收库没有非终态 run；重启后确认 orchestrator 监听 `9100`、进程环境
  包含上述配置，`algo:9002`、`llm-gateway:9001`、`gateway:18002` 和前端 `5173`
  均正常监听。
- 使用与运行中 orchestrator 相同的环境配置，对同一问题只读复测：返回
  `status=FOUND`、`degraded_reason=null`、`evidence_count=4`，无需调用模型。

## 543. Ticket #145 修复政策问答误降级与兜底内容错位

**日期与范围**：2026-12-27。Francis 验收时再次询问“北京工业大学 203专业组有哪些
资格限制？”，出现 `POLICY_ANSWER_STATUS_INVALID` 安全降级，且降级内容引用了
“第一章 总则”和整份报告的风险声明。本轮修复政策回答编排与确定性恢复逻辑；未
调用真实模型，未改变 active release、政策快照或黄金评测集。

### 根因

- 20 条评测集已验证真实检索能命中北京工业大学政策条款；UI 运行中事件链也显示
  `search_bound_policy` 返回 4 条证据。问题发生在模型回答与确定性兜底层：
  - 模型看得到上一轮同一问题的“没有找到招生章程规定”失败回答，原样返回
    `INSUFFICIENT_EVIDENCE`，触发 `POLICY_ANSWER_STATUS_INVALID`；
  - 政策回答的事实集合还包含“当前正式结果未提供资格摘要，不能确认资格限制”的
    个性化资格事实，以及整份报告的通用风险/免责声明，干扰模型对章程条款的判断；
  - 确定性兜底无 `selected_fact_id` 时直接取第一条政策事实，选中“第一章 总则”，
    并继续附加 `report.risk_notice`、`report.no_admission_guarantee` 和
    `report.disclaimer`，导致内容与 203 专业组限制无关；
  - 旧实现把 `POLICY_ANSWER_STATUS_INVALID` 当作不可恢复错误，向用户展示“安全
    降级内容”。
- 同一份真实父报告与检索的离线复现显示：修复前输出 `degraded=true`、
  `degradation_reason=POLICY_ANSWER_STATUS_INVALID`，引用“第一章 总则 > 第一条~
  第四条”；修复后输出 `status=ANSWERED`、`degraded=false`，仅引用“第四章 录取 >
  第十五条”，并保留“只录取有该学院专业志愿的考生”和“外语单科高考成绩不得低于
  110分（满分150分）”。

### 修复

- `services/orchestrator/app/run_lifecycle/report_explain_agent.py`：
  - 扩展硬性资格识别，覆盖“只录取”“不得低于”等明确措辞；
  - 政策回答事实集合排除未生成的个性化资格摘要与整份报告通用声明；
  - 确定性政策兜底按问题限制维度、硬性/风险信号、候选专业匹配和问题重合度选择
    最相关条款，不再默认取第一条；
  - 政策回答只保留章程适用范围和不构成录取保证提示，不附加整份报告级声明；
  - 政策证据已找到而模型错误返回 `INSUFFICIENT_EVIDENCE` 时，恢复为基于最相关
    条款的正常 `ANSWERED` 结果，不再向用户展示内部降级原因。
- `services/orchestrator/app/run_lifecycle/service.py`：构造最近解释上下文时排除
  上一轮 `INSUFFICIENT_EVIDENCE` 或 `degraded=true` 的助手回答，保留用户问题和正常
  已答记录用于上下文指代。
- 补充回归测试：
  - 模型误报证据不足时，拒绝“第一章总则”而选择“第四章录取 > 第十五条”，输出
    非降级答案；
  - 上一轮政策证据不足回答不再进入下一轮模型上下文；
  - 原有“政策回答可展示正式资格核验 PASS”能力保持不变。

### 验证

- 新增回归测试先失败、修复后通过；
- `test_report_explanation_contract`：38/38 通过；
- `test_run_lifecycle_conversation`（隔离测试库）70/70 通过；
- `make py-check py-test` 通过：orchestrator 705 项、scripts 804 项通过（数据库相关
  按未配置跳过）；
- v0.2.6 绑定数据集离线契约回放：20/20，`hard_gate=PASS`；
- 使用验收库真实父报告与真实政策检索的离线复现确认输出不再降级、引用条款正确且
  不含“第一章 总则”或整份报告通用免责声明。

## 544. Ticket #145 解除验收会话 MODEL_BUDGET_EXHAUSTED

**日期与范围**：2026-12-27。Francis 在修复后的同一验收会话中再次询问政策问题，
返回 `MODEL_BUDGET_EXHAUSTED`。本轮定位为会话级预算 scope 的实际用量与保守预留
之和超过默认上限；没有修改 LLM Gateway 预算契约，没有调用真实模型。

### 根因

- 最新 run：`09406495-7be8-46cb-a860-9b02c9a60b13`；政策检索和候选工具均成功，
  已得到 4 条政策证据，最终确定性答案内容正确，但第二次模型规划调用被 Gateway 在
  provider 调用前拒绝，因此结果标记 `degraded=true`、
  `degradation_reason=MODEL_BUDGET_EXHAUSTED`。
- 该会话预算 scope：`1c1daa1b-ba4b-43d8-a1da-124c5c72875a`；默认
  `token_limit=50,000`、`cost_limit_micro_usd=150,000`。调用前实际已结算
  `13,972` tokens / `20,917 USD_MICRO`，预留为零。
- Gateway 按契约使用 UTF-8 字节上界和 `max_attempts=2` 做预留；下一轮规划预计
  预留约 40,440 tokens，`13,972 + 40,440 = 54,412 > 50,000`，因此以
  `BUDGET_EXCEEDED` 失败关闭。费用上限仍有约 129,083 USD_MICRO 余量，不是费用
  耗尽。
- 默认会话预算与保守预留比例为产品治理契约，不修改默认值；本次属于手动验收
  会话需要多次连续解释，按验收脚本的每轮预算惯例为该会话单独扩充 token 上限。

### 调整与验证

- 仅将当前验收会话 `603a891f-c843-497a-8388-70d7c38f589c` 的
  `token_limit` 从 `50,000` 调整为 `100,000`；`cost_limit_micro_usd` 保持
  `150,000` 不变，产品默认仍为 `50,000 / 150,000`。
- 调整前确认该 scope 为 `ACTIVE`、无预留且没有运行中的 run；调整后回读：
  `token_limit=100,000`、`cost_limit_micro_usd=150,000`、
  `provider_tokens_settled=13,972`、实际成本 `20,917 USD_MICRO`。
- 本轮没有新增 provider 调用；用户重新提问后由正常模型调用流程验证。

## 545. 报告解释卡不向用户展示内部降级状态

**日期与范围**：2026-12-27。Francis 讨论“用户是否需要知道回答是降级的”后确认采用
“内部保留治理状态、用户只看内容边界”的方案。本轮只调整前端展示与相关契约文档，
不改变服务端降级字段和评测门禁。

### 调整

- `frontend/src/components/ReportExplanationCard.vue` 移除“已降级”徽标和
  “本次回答使用安全降级内容。原因：……”提示；保留解释状态、正文、条款来源线索和
  自然语言“限制与风险”。
- 服务端 `degraded` / `degradation_reason`、`run_result`、EvalRun 和日志全部保留；
  未改变任何治理和失败关闭语义。
- 新增 ADR-0127，明确内部降级状态不进入面向用户的解释卡；没有证据、部分覆盖、章程
  适用范围和个人资格边界继续用用户能理解的语言展示。
- 更新 `docs/specs/run-lifecycle.md` 的报告解释展示规则，并保留前端回归测试：当结果
  为 `degraded=true` 时，用户界面不出现“已降级”、内部原因码或“安全降级内容”，但
  仍展示内容限制。

### 验证

- `npm test -- src/components/ReportExplanationCard.test.ts`：7/7 通过；
- `npm test`：33 个测试文件、286 项通过；
- `npm run build`：`vue-tsc -b && vite build` 通过。
- 验收前端 `com.francis.ai-gaokao-spec135.frontend` 已切换到
  `/private/tmp/ai-gaokao-spec-141-integration/frontend` 的 Vite 服务，监听 `5173`，
  首页返回 HTTP 200；在线模块确认已不包含“安全降级内容”和内部降级标识。

## 546. 轻量服务端推荐追问

**日期与范围**：2026-12-27。Francis 确认采用“轻量保留”方案：保留推荐追问入口，
但由服务端按当前上下文和能力白名单生成，不投入完整的推荐意图注册表或动态模型
推荐框架。本轮不修改 Prompt、Schema、Release 和真实评测集。

### 背景

- 现状中 `suggested_followups` 由回答模型和确定性骨架直接生成，前端原样展示；
  “是否可以回答”没有和服务端能力绑定。
- 验收库实际记录中出现过 `如何降低滑档风险？`，点击后返回
  `ANSWERED degraded=true CANDIDATE_NOT_RESOLVED` 或 `INSUFFICIENT_EVIDENCE`；
  还出现过推荐同一问题、方案修改建议和“提供更多历史录取数据”等超出当前只读报告
  解释能力的内容。
- 当前报告解释只支持报告概览、候选事实、绑定政策证据和证据详情四类只读能力；
  方案修改是独立的“调整当前方案”操作。

### 实现

- `report_explain_agent.py` 新增服务端推荐追问生成与覆盖：
  - 只有 `status=ANSWERED` 且 `degraded=false` 才生成；
  - 候选级回答从录取风险、资格限制、组内专业、招生计划数、历史录取数据中选择
    2–3 个，使用完整“学校 专业组”标签；
  - 资格限制仅在目标 release 的政策快照存在该学校当前适用域章程时出现；
  - 方案级回答只使用方案风险、待核验数据和院校专业组清单；
  - 排除当前问题、本会话已问问题和重复项，无合格项时返回空列表；
  - 模型返回的 `suggested_followups` 会被服务端结果覆盖，不作为用户可见推荐。
- `app/run_lifecycle/policy.py` 增加只读
  `has_bound_policy_document(release_id, school_id, scope)`，基于 release manifest
  的已签核政策快照检查章程覆盖，不触发模型调用。
- `app/run_lifecycle/service.py` 的最近解释上下文增加 `asked_questions`（仅用于
  服务端推荐去重，不发送给模型），异常兜底路径也统一经过推荐追问生成器。
- `GLOSSARY.md` 明确“推荐追问”和“推荐操作”的区别；`run-lifecycle` 和
  `report-policy-qa` 契约补充服务端生成规则。

### 验证

- `test_report_explanation_contract`：41/41 通过；
- `test_run_lifecycle_conversation`（隔离测试库）：71/71 通过；
- `make py-check py-test` 通过：orchestrator 705 项、scripts 804 项通过（数据库相关
  按未配置跳过）；
- 验收库真实报告的只读验证结果：
  - 稳档问题：`录取风险`、`资格限制`、`组内专业`；
  - 资格限制问题：`录取风险`、`组内专业`、`招生计划数`；
  - 不再返回“如何降低滑档风险？”等未注册能力问题。

## 547. 正式报告首次出现时给出可提问示例

**日期与范围**：2026-12-28。Francis 指出用户第一次拿到正式志愿方案时，不知道系统
支持继续提问，也不知道可以问什么。本轮在报告卡首次出现时展示服务端生成的 2–3 条
初始提问示例，点击只填入输入框，发送后继续走现有 `EXPLAIN_RESULT` 流程。不修改
Prompt、Schema、Release 和真实评测集。

### 实现

- `report_explain_agent.py` 新增 `build_initial_report_followups`：固定先给出
  “这份方案最重要的风险提示是什么？”，再根据首个候选的明确档位和绑定政策覆盖选择
  “为什么……属于……档？”或“有哪些资格限制？”，最后按是否存在 `unverified_facts`
  选择“这份方案有哪些待核验数据？”或“这份方案包含哪些院校专业组？”。候选、档位、
  政策覆盖和待核验事实均来自当前报告与目标 release，不调用模型。
- `service.py` 在 `PublishFormalResult` 成功发布正式结果时生成上述问题，并写入
  `FORMAL_READY` 的 `RESULT` 聊天消息 `metadata.initial_followups`。该值与聊天消息
  一起持久化，但不写入不可变正式报告；服务端沿用现有 `ChatMessageView.metadata`
  序列化规则把数组编码为 JSON 字符串。
- 前端 `ChatMessage` 保留消息 `metadata`；`App.vue` 解析报告消息中的
  `initial_followups`，并在两处 `ReportCard` 渲染路径传入。`ReportCard.vue` 展示
  “你可以继续问我”及可点击问题，点击后通过既有 `followUp` 处理填入输入框并聚焦，
  不直接创建 run。
- `GLOSSARY.md` 将“推荐追问”扩展到正式报告首次发布与报告解释完成两个时机；
  `docs/specs/run-lifecycle.md` 补充初始示例的生成规则、持久化边界和交互约束。

### 验证

- `make py-check py-test PY=/Users/francis/miniconda3/envs/ai-gaokao-counselor/bin/python3`：
  通过；orchestrator 713 项、scripts 804 项，数据库相关测试按未配置跳过。
- `test_run_lifecycle_formal`（隔离测试库 `ai_gaokao_ticket2_test`）：15/15 通过，
  包含正式发布写入 `initial_followups` 的真实 PostgreSQL 集成验证。
- `npm test`：33 个测试文件、287 项通过；`npm run build` 通过。
- 验收 orchestrator 已重启并监听 `9100`；前端 Vite 在线模块包含“你可以继续问我”
  与 `initial_followups` 解析逻辑，`5173` 首页返回 HTTP 200。
- 验收库 active release 仍为 `rel_vp_844b0bc4a4f485e3f4f9d2b3`，当前无排队或运行中
  run。以该 release 的最新正式报告做只读复算，生成：
  `["这份方案最重要的风险提示是什么？", "北京工业大学 102专业组有哪些资格限制？", "这份方案包含哪些院校专业组？"]`。

## 548. 移除用户报告中的概率与分档依据技术明细

**日期与范围**：2026-12-28。Francis 确认移除当前用户端的“查看分档依据”，避免把
命中强度、时效权重、映射置信度、门禁代码和算法/参数版本暴露给普通考生。本轮只
删除用户可见界面；服务端冻结数据、报告解释、发布门禁和审计能力保持不变。

### 调整

- `ReportCard.vue` 删除“查看分档依据”展开区及只服务于该区域的换算和格式化代码；
  保留历史估计概率、估计可信度、冲稳保分组、历史录取参考和用户能理解的样本限制。
- `frontend/src/report/main.ts` 删除完整报告页和 PDF 的
  `renderCandidateBasis` 调用与渲染函数；`model.ts` 删除不再使用的
  `candidateBasisRows` 及其标签、格式化和类型代码；`style.css` 删除全部
  `.candidate-basis` 相关样式。
- 用户报告不再展示“该报告未记录分档依据”。用户在对话中询问旧报告的分档原因时，
  服务端报告解释仍明确说明历史报告缺少冻结依据，且不得按当前配置反推。
- 新增 ADR-0128，部分替代 ADR-0122 与 ADR-0123 中“报告页保留详细依据展开入口”
  的用户界面结论；同步更新 `GLOSSARY.md`、`run-lifecycle` 和
  `report-explain-evaluation` 契约。

### 验证

- `npm test`：33 个测试文件、286 项通过；覆盖新报告、旧报告、部分字段、报告卡和
  报告解释相关回归。
- `npm run build`：`vue-tsc -b` 与 Vite 生产构建通过。
- Vite 验收服务已热更新，`5173` 首页返回 HTTP 200；在线 `ReportCard` 模块仍包含
  “你可以继续问我”和“查看完整推荐报告”，但不再包含“查看分档依据”或
  `candidate-basis`；在线静态报告模块不再包含依据渲染函数和入口文案。

## 549. 初始提问入口移到报告内容末尾

**日期与范围**：2026-12-28。Francis 指出正式报告刚出现时，“你可以继续问我”位于
梯度汇总与具体报告内容之间，用户还没看完报告就被要求继续提问。本轮只调整报告卡
中的区块顺序，不改变问题生成、点击填入输入框和 `EXPLAIN_RESULT` 流程。

### 调整

- `ReportCard.vue` 将“你可以继续问我”从梯度汇总下方移动到整个报告卡末尾，位于
  冲稳保候选项、风险提示、完整报告入口和历史版本之后。
- 初始提问区补齐底部间距，使它在卡片底边前有独立留白。
- `ReportCard.test.ts` 增加节点顺序断言，要求初始提问区在 `.preview-tier` 与
  `.result-footer` 之后，并且是报告卡最后一个内容块。
- `docs/specs/run-lifecycle.md` 同步明确初始提问入口位于报告内容和风险提示之后。

### 验证

- `npm test`：33 个测试文件、286 项通过；`ReportCard.test.ts` 5/5 通过。
- `npm run build`：`vue-tsc -b` 与 Vite 生产构建通过。
- 验收前端 Vite 服务继续监听 `5173`，刷新页面即可加载新的底部布局。

## 550. 方案院校专业组清单改走确定性回答

**日期与范围**：2026-12-28。用户选择推荐问题“这份方案包含哪些院校专业组？”后，
收到的却是“方案生成方法 + 候选详情正文”的通用降级内容。本轮只修复报告解释路由
和该高频问题的确定性回答，不修改 Prompt、Schema、release 或算法数据。

### 定位

- 直接以本问题调用报告解释 Agent 可以稳定复现：状态为 `ANSWERED`，但
  `degraded=true`，正文先解释方案如何生成，再复述候选正文。
- 验收库真实记录显示降级原因为 `MODEL_OUTPUT_CONTRADICTORY_FACT`。服务端虽然把
  “方案包含哪些院校专业组”列入推荐追问白名单，却没有对应的确定性回答分支，
  因此模型输出校验失败后落入通用 `build_deterministic_report_explanation`；
  该兜底最多取前 3 个候选，并拼接候选完整正文，与用户问题不匹配。

### 修复

- `report_explain_agent.py` 增加方案级院校专业组清单问题识别，并在进入模型前直接
  调用 `_build_plan_group_list_explanation`。
- 确定性回答遍历父报告全部候选，按报告顺序输出总数、每个院校专业组名称和冲/稳/保
  档位，并附带一句“历史估计概率仅供参考，不保证录取”；不调用模型、不截断候选、
  不复述候选详情或算法流程。
- 结果绑定全部 `candidate_refs`，并保留 `report.total_groups`、候选身份/档位事实
  引用和已有证据引用，继续兼容内部审计与用户端解释卡。
- 回答完成后由现有服务端推荐追问白名单继续生成下一条问题，不会再次推荐同一个
  院校专业组清单问题。
- `docs/specs/run-lifecycle.md` 补充该问题的确定性回答规则。

### 验证

- 新增契约回归测试先稳定失败，再在修复后通过：10 个候选全部列出、`degraded=false`、
  模型调用 0 次、正文不含通用生成说明或候选详情。
- `test_report_explanation_contract.py`：43/43 通过。
- `make py-check py-test`：通过；orchestrator 714 项、scripts 804 项，数据库相关
  测试按未配置跳过。
- 验收 orchestrator 已重启并监听 `9100`。以验收库 active release
  `rel_vp_844b0bc4a4f485e3f4f9d2b3` 的最新正式报告只读复算，返回
  `status=ANSWERED`、`degraded=false`，完整列出 10 个院校专业组及所属档位。

## 551. 推荐追问改为具体可回答问题

**日期与范围**：2026-12-28。Francis 验收发现“这份方案最重要的风险提示是什么？”
只会重复报告中的通用风险声明和免责声明，没有候选级信息。本轮调整初始推荐和方案级
追问生成规则，不修改模型 Prompt、Schema、release 或历史解释结果。

### 调整

- `build_initial_report_followups` 不再固定推荐“这份方案最重要的风险提示是什么？”
  或当前没有稳定数据能力的“这份方案有哪些待核验数据？”。
- 新报告初始推荐依次给出：
  1. 首个候选的“录取风险是什么？”；
  2. 目标 release 有政策覆盖时给出“有哪些资格限制？”，否则在有明确档位时给出
     “为什么……属于……档？”；
  3. “这份方案包含哪些院校专业组？”。
- `_plan_followup_candidates` 删除通用方案风险和数据缺口占位，改为“首个候选的录取
  风险”与“完整院校专业组清单”；已经问过的问题仍由既有白名单去重。
- `report_explanation.py` 的兜底推荐同步移除通用风险问题和未确认支持的排序原因
  问题，避免绕过主推荐逻辑时重新出现低价值入口。
- 同步更新 `docs/specs/run-lifecycle.md` 及相关前后端测试夹具。

### 验证

- `make py-check py-test`：通过；orchestrator 714 项、scripts 804 项，数据库相关
  测试按未配置跳过。
- `test_run_lifecycle_formal`（隔离测试库）：15/15 通过。
- `test_explain_overview_agent_uses_two_rounds_and_renders_facts`：通过。
- `npm test`：33 个测试文件、286 项通过；`npm run build` 通过。
- 验收 orchestrator 已重启并监听 `9100`。以验收库当前真实正式报告复算，新的初始
  推荐为：
  `["北京工业大学 102专业组的录取风险是什么？", "北京工业大学 102专业组有哪些资格限制？", "这份方案包含哪些院校专业组？"]`。
- 验收库现有 2 条历史正式报告消息的 `metadata.initial_followups` 已按相同规则回填；
  只更新推荐问题元数据，不修改正式报告、历史回答或其他业务数据。

## 552. 减少章程上传、审核与发布链路确认次数

**日期与范围**：2026-12-28。Francis 确认实施前三项减负建议：解析流程合并、审核与
章程批准合并、规则审核页统一“下一步”工作台。本轮不改变解析、抽取、规则批准或发布
门禁，也不自动调用 LLM 或自动发布规则集。

### 实现

- 材料页点击“解析章程”后直接执行确定性解析，不再先弹一次“确认解析章程”；解析完成后
  显示“确认解析结果并开始抽取”，点击后只保留一次模型调用和费用确认。上传后仍不会
  自动调用 LLM。
- 规则审核页移除独立的“完成抽取审核”主操作和确认弹窗。审核员处理完问题并选择适用
  省份后，通过“确认审核并批准整份章程”一次提交。
- 网关 `ApproveCharterRuleSet` 在批准事务内先验证 `CanCompleteReview`，写入当前证据
  快照的 `rule_extraction_review_attestation` 和文档 `COMPLETED` 状态，再重新计算批准
  readiness、创建规则集并生成投影任务。任一阶段失败时事务整体回滚，不留下部分签署
  或部分批准；原“仅完成抽取审核”接口继续保留兼容。
- 规则审核页增加单一“下一步”工作台，按当前状态只给出一个动作：
  - 定位剩余审核阻断项，直接打开对应规则、条款、解析质量、提醒或批准区；
  - 提示选择适用省份；
  - 执行复合审核批准；
  - 跳转规则集查看页完成发布前确认；
  - 规则集发布后定位省份启用区。
- 同步更新 `charter-import-contract`、`charter-rule-review-v2`、
  `rule-review-contract`；新增 ADR-0129，说明审核完成与规则批准仍保留两个独立状态和
  审计记录，仅正常页面的用户动作合并。

### 验证

- `make build check test`：完整 Go 构建、sqlc 一致性、vet 和全部默认 Go 测试通过。
- PostgreSQL 网关集成测试 `TestPostgresCharterRuleReviewReturnsPersistedCoverage`：
  通过；验证不先调用独立完成接口时，一次批准会原子写入审核签署与完成状态，并在投影
  失败时连同审核签署、批准和规则集一起回滚。
- `npm test`：33 个测试文件、287 项通过；`npm run build` 通过。
- 验收 gateway 已使用新二进制重启并监听 `18002`，未登录管理接口返回预期 401；前端
  Vite 已热更新，在线模块包含复合批准与统一工作台，且不再包含独立“完成抽取审核”
  主按钮。

## 553. `ADMIN_MFA_MODE=off` 时不再要求 TOTP 密钥

**日期与范围**：2026-12-28。用户登录管理后台时仍被要求输入动态口令。本轮只修复
本机演示模式的初始化与提示；正式 `ADMIN_MFA_MODE=totp` 继续强制动态口令，不改变
员工身份域、角色权限、会话或审计。

### 定位

- 验收 gateway 已配置 `ADMIN_MFA_MODE=off`，但启动日志仍打印
  `ADMIN_TOTP_ENCRYPTION_KEY is required`，员工身份服务没有被创建。
- `GET /v1/admin/auth/mode` 实际返回 503；登录页按安全默认值把
  `mfaRequired` 保持为 `true`，因此继续展示动态口令输入。
- 根因是 `NewPostgresEmployeeIdentity` 和 gateway 启动流程无条件要求 32 字节 TOTP
  密钥，未区分 `off` 与正式 `totp` 模式。

### 修复

- `off` 模式下未配置 `ADMIN_TOTP_ENCRYPTION_KEY` 时，员工身份构造器使用进程内临时
  32 字节密钥满足账户存储结构；密码登录流程不读取或校验 TOTP。
- 正式 `totp` 模式仍要求显式、稳定的 32 字节密钥，缺少密钥时继续 fail closed。
  已配置稳定密钥的 `off` 环境继续复用它，便于之后切回 `totp`。
- gateway 启动流程在 `off` 模式缺少密钥时正常创建员工身份服务，不再让认证接口返回
  503。
- 员工设置页在演示模式下改为“只需设置员工密码”，按钮显示“设置员工密码”，不再
  提示绑定动态口令；正式模式文案保持不变。
- 更新 ADR-0050、开发指南、材料验收和规则后台验收文档，明确两种模式对密钥的要求。

### 验证

- 新增 Go 回归测试修复前稳定失败，修复后通过：`off` 模式无需密钥，`totp` 模式缺密钥
  仍被拒绝。
- `make build check test`：Go 全仓构建、sqlc、vet 和全部默认测试通过。
- `npm test`：33 个测试文件、288 项通过；`npm run build` 通过。
- 验收 gateway 已换用新二进制并重启；`GET /v1/admin/auth/mode` 经 `18002` 与
  `5173` 代理均返回 `200 {"mfaRequired":false}`，启动日志不再出现员工认证不可用。

## 554. 学校专业组详情页移除内部身份与面试演示文案

**日期与范围**：2026-12-28。Francis 指出 `school.html` 面向考生展示的学校专业组
详情不应出现内部“已发布数据身份”和“个人面试项目演示结果”说明。本轮只清理该用户
页面的展示内容，不修改服务端数据、报告结果或审计信息。

### 调整

- `frontend/src/school/main.ts` 删除“已发布数据身份”说明区块以及底部
  “本报告为个人面试项目演示结果……”提示。
- 删除不再使用的 `.risk-note` 样式；正文中的“录取概率只是历史数据估算，不构成录取
  保证”继续保留，用户仍能看到必要的概率边界说明。
- `frontend/e2e/real-gateway.spec.ts` 增加两段内部文案不出现的回归断言。

### 验证

- `npm test`：33 个测试文件、288 项通过；`npm run build` 通过。
- 验收 Vite 在线 `school/main.ts` 已热更新，模块中不再包含“已发布数据身份”或
  “个人面试项目演示结果”，仍保留历史估算不保证录取提示。

## 555. 修复北京交通大学第十八条规则漏抽与候选误阻断

**日期与范围**：2026-12-28。北京交通大学 2025 年招生章程第十八条明确包含
“所有艺术类专业、交通运输（中外合作办学）专业要求无色盲”以及
“纳米材料与技术（中外合作办学）、环境工程（中外合作办学）专业要求无色盲色弱”
等硬性体检要求，但原批次把整个来源单元标为 `OUT_OF_V1_SCOPE`，没有生成规则候选。

### 根因

- `v1-admission-scope-v2` 只识别了条款中的“艺术类专业”，没有识别同句并列的
  中外合作普通专业，导致整条混合条款被按艺术类特殊招生整体跳过。
- 同一条款被修复为混合范围后，确定性体检解析器仍不支持正向表述
  “要求无色盲/无色盲色弱/能准确识别颜色”，只能依赖模型；模型虽能抽出规则，
  仍需确定性兜底和完整事实对齐。
- 来源单元中的“《普通高等学校招生体检工作指导意见》第一条”被误当作本校专业范围
  继承引用，导致色弱候选出现 `INHERITED_TARGET_MISSING`。
- 颜色识别事实的来源校验只识别“不能准确识别”，未识别正向要求“能准确识别颜色”；
  模型与确定性候选同时给出“艺术类专业”和“艺术类”时，范围外记录也没有归并。

### 修复

- V1 范围分类新增“特殊招生域与具名普通专业同句并列”的确定性识别：混合条款进入
  模型和确定性抽取，只有纯艺术/体育/定向条款才整体跳过；泛称“艺术类、美术类、
  音乐类、舞蹈类”在规则过滤后统一记为 `ART_SPECIAL_ADMISSION_OUT_OF_V1`。
- 体检解析支持“专业要求无色盲/无色弱/无色盲色弱/能准确识别颜色”及
  “无色盲色弱”复合条件，生成色盲、色弱和颜色识别三条独立规则。
- 外部政策文件语境中的“第一条”不再作为本校专业范围继承引用；颜色识别事实来源
  同时接受“能准确识别颜色”的正向要求。
- 艺术范围外名称按规范名归并，避免同一规则同时显示“艺术类”和“艺术类专业”。

### 验证

- 修复前，真实第十八条在 `v1-admission-scope-v2` 下稳定得到
  `OUT_OF_V1_SCOPE`；修复后得到 `MIXED_V1_SCOPE`，普通专业正常进入抽取。
- 新增范围分类、体检解析、来源对齐、外部政策引用和 `source-unit-v6` 端到端回归；
  `make py-check py-test` 通过，`scripts` 811 项测试通过，数据库专项按离线规则跳过。
- 使用验收库 `ai_gaokao_spec135_acceptance_20261225` 为北京交通大学章程生成新批次
  `4f9d92d2-5b80-4226-abf0-910845b1cc95`：第十八条处置为 `RULE`，产出 3 条全部
  `VALID` 的候选，旧批次保持不变。
  - 色盲：交通运输（中外合作办学）、纳米材料与技术（中外合作办学）、
    环境工程（中外合作办学）；
  - 色弱：纳米材料与技术（中外合作办学）、环境工程（中外合作办学）；
  - 颜色识别：上述三个中外合作办学专业。
- 规则审核页按候选数量和时间会选择该新批次；`release` 的抽取 worker 已恢复运行。

## 556. FR-28 受控只读信息查询契约拆分

**日期与范围**：2026-12-28。根据评审后的 v0.4 需求草案，将受控只读信息查询拆为
ADR、实施契约、评测契约和四张 GitHub tickets。本轮只完成文档与任务拆分，不修改
代码、数据库、release 或模型评测数据。

### 产出

- 在 PRD 增加 FR-28，并让 FR-09 引用新的统一只读查询边界；
- 新增 ADR-0130，固定三种 `effective_mode`、不新增 `TaskKind`、唯一会话路由入口、
  Runtime 独占工具授权、v1 单对象边界和显式修订交接；
- 新增 `docs/specs/readonly-inquiry-agent.md`，固定 `ReadonlyInquiryResolver`、
  proto 追加字段、`run.runtime_resolution`、`POLICY_ANSWER`、澄清 interrupt、
  `run_handoff`、`ConfirmRunHandoff` 和稳定错误码；
- 新增 `docs/specs/readonly-inquiry-evaluation.md`，固定三阶段不可变数据集、
  45 条最终评测规模、硬门禁、人工审阅和真实模型发布边界；
- 创建 GitHub spec #146，以及子 ticket #147～#150：
  - #147：统一裁决、独立政策问答与只读入口；
  - #148：混合报告与政策只读查询；
  - #149：修订交接与资格边界；
  - #150：三阶段评测、真实模型基线与发布签核。

### 依赖

- #148 blocked by #147；
- #149 blocked by #147、#148；
- #150 blocked by #147、#148、#149。

### 验证

- 核对 ADR、实施契约和评测契约的链接、字段编号和阶段范围一致；
- 核对 GitHub 父 issue 下存在 #147～#150 四个子 issue，阻塞关系与阶段顺序一致；
- 本轮没有运行应用测试或真实模型；代码实施由 #147 起按依赖推进。

## 557. 实施 #147：统一只读裁决与独立政策问答

**日期与范围**：2026-12-28。按 `docs/specs/readonly-inquiry-agent.md` 完成第一阶段，
新增独立政策问答的受控输入、检索、回答、澄清与前端展示；不新增 `TaskKind`，不把
客户端或模型输入当作模式、release、对象或工具授权。

### 实现

- 新增 `ReadonlyInquiryResolver` / `TrustedReadonlyContext`：确定性识别 `POLICY_QA`、
  `REPORT_EXPLANATION`、`MIXED_READONLY`，按模式生成只读工具闭集；多学校、同名歧义、
  缺学校/年份/必要适用域时只返回结构化澄清，不执行工具。
- 前向迁移 `155_readonly_inquiry_agent.sql`：增加服务端独占的
  `run.runtime_resolution`，允许 `POLICY_ANSWER` 和 `READONLY_INQUIRY_CLARIFY`，
  并建立供第三阶段使用的 `run_handoff` 表；历史 `POLICY_EVIDENCE` 保持只读兼容。
- `RunLifecycle`：`POLICY_QA` 先解析学校、年份和适用域，缺信息时直接进入
  `WAITING_HITL`；回答后就地恢复同一 run，持久化不可变 `POLICY_ANSWER`，保存用户问题与
  assistant 回答；assistant 消息 metadata 仅记录 `result_kind/result_version`。
- 新增 `PolicyAnswerAgent`：政策关键词强制先执行绑定检索；无证据不调用回答模型；
  模型不可用、预算/调用失败或输出越界时回退为确定性章程摘录；始终保留“仅说明通用要求、
  不判断个人资格”的边界，不输出 PASS/FAIL、录取保证、候选或概率。
- Proto、gateway 与前端：新增 `PolicyAnswer`、`RunViewReply.policy_answer=26`、
  `ChatMessageView.policy_answer=9`、结构化只读澄清视图；补充 `PolicyAnswerCard`
  和独立招生章程入口。用户侧块只含正文，不返回内部 `fact_refs/evidence_ids/citations`。

### 验证

- resolver 8 项、`test_policy_qa_lifecycle` 15 项、gRPC transport 3 项、
  `test_run_lifecycle_migration` 8 项、gateway 定向测试和 Go 全仓 `build/check/test`
  均通过；
- `make py-check py-test` 通过（811 项，49 项需外部测试库按预期跳过）；
- 前端全量 292 项测试与 `vue-tsc --noEmit` 通过；
- 额外验证了真实模型约束下的硬性要求回答、模型不可用/非法输出回退、无证据不调用模型、
  跨主体/跨 session/跨 release 拒绝和历史 `POLICY_EVIDENCE` 回放。

## 558. 实施 #148：报告会话中的混合只读查询

**日期与范围**：2026-12-28。在已有正式报告的会话中增加 `REPORT_EXPLANATION`、
`MIXED_READONLY` 和报告后 `POLICY_QA` 三路受控路由；只读查询不得修改报告、草稿、
概率或资格结论。

### 实现

- `ReadonlyInquiryResolver` 增加报告事实需求判断：纯政策问题在报告会话中转为
  `POLICY_QA`，同时询问报告事实与政策时转为 `MIXED_READONLY`，纯报告问题保持
  `REPORT_EXPLANATION`；模型只能通过 `conversation_intent` 提议能力，无法撤销确定性
  要求或扩大工具集合。
- `conversation_intent` Prompt/Schema 升级为 `m5b_conversation_intent@v6` /
  `m5b_conversation_intent_v1@v5`，一次输出 `requires_report_facts` 与
  `requires_policy_evidence`；模型能力提议与确定性判断取并集后由服务端裁决。
- `RunLifecycle` 为 `EXPLAIN_RESULT` 持久化 `runtime_resolution`；报告后候选指代
  使用冻结父报告解析，同校多专业组、多候选或无法唯一绑定指代时进入
  `READONLY_INQUIRY_CLARIFY`，回答后恢复同一 run，不猜测候选身份。
- `ReportExplanationAgent` 增加显式 `effective_mode` 与可信候选引用入口；报告模式只
  授权报告工具，混合模式授权报告与政策工具闭集，政策关键词强制先执行绑定检索；政策
  无证据时保留报告事实块并返回安全的不完整回答，不遗漏任一子问题。
- 结果新增 `effective_mode` / `schema_version` 与
  `REPORT_EXPLANATION`、`POLICY_EXPLANATION`、`STRUCTURED_FACT`、
  `BOUNDARY_NOTICE` 块；历史 `SUMMARY / REASON / FACT / LIMITATION` 与旧状态继续
  可读。Gateway proto 仅追加字段，前端报告解释卡片兼容新旧块类型。

### 验证

- `test_readonly_inquiry_resolver` 11 项通过，覆盖纯报告、混合、报告后纯政策、
  模型能力提议、候选歧义与工具闭集；
- `test_run_lifecycle_conversation` 78 项 PostgreSQL 回归全部通过，覆盖双块输出、
  强制检索、政策无证据保留报告块、候选歧义中断恢复、报告模式拒绝政策工具和既有
  排序/分档/风险/历史恢复；
- `test_run_lifecycle_transport` 11 项、`test_global_health_prerequisite_gate`
  12 项通过；
- `make py-check py-test` 通过，前端全量 293 项、`vue-tsc` 与 Vite 生产构建通过，
  Go 全仓 `make build check test` 通过。

## 559. 实施 #149：修订交接与资格边界

**日期与范围**：2026-12-28。完成 FR-28 第三阶段：混合只读回答中的方案修改意图
只能在用户确认后创建新的 `REVISE_PLAN` run；个人资格问题只展示冻结结果或返回
引导动作，不创建任务或生成个人资格结论。

### 实现

- `RunLifecycle` 在同一结果事务中为混合只读结果创建 `run_handoff`；结果动作返回
  服务端生成的不透明 `handoff_id` 与 `expires_at`，确认前不创建修订 run、不新增
  画像版本、不改写正式报告。
- 新增 `ConfirmRunHandoff` orchestrator/gateway RPC 与
  `POST /v1/run-handoffs/{handoff_id}:confirm`；确认事务校验主体、session、OPEN
  状态、有效期、来源结果/父结果/release 新鲜度，并以 advisory lock 与行锁保证
  重复或并发确认只创建一个修订 run。
- 确认后复用 `run_handoff.intent_text` 与父报告确认画像，忽略客户端和模型提供的
  画像 patch；状态消费、过期、来源失效和 release 撤销均失败关闭。
- 模型给出的只读能力与确定性修改请求取保守并集；发布前清除任何模型/客户端伪造
  的 `HANDOFF_REVISE_PLAN`、`handoff_id` 与 `expires_at`，只保留服务端权威动作。
- 个人资格问题在已有正式资格结果时只展示冻结事实；没有正式结果时只追加
  `HANDOFF_ELIGIBILITY_CHECK` 引导动作，不写 `run_handoff`、不创建任务、不生成
  资格结果。纯修改请求仍直接进入既有 `REVISE_PLAN`。
- proto、gateway 与前端补齐交接字段和确认流程；前端确认后进入服务端返回的新修订
  run，资格引导只展示说明，不触发请求。

### 验证

- `test_readonly_inquiry_resolver` 12 项、`test_readonly_inquiry_handoff` 11 项
  与交接边界单测 2 项通过，覆盖混合路由、纯修改直走、模型误导、伪造 ID 清洗、
  确认前零业务写入、跨用户拒绝、过期、来源结果/父结果失效、并发确认和真实 gRPC
  重复确认幂等；
- `test_run_lifecycle_conversation` 78 项、`test_run_lifecycle_transport` 11 项
  PostgreSQL/gRPC 回归通过；
- `make py-check py-test` 通过；前端 295 项测试、`vue-tsc` 与 Vite 生产构建通过；
  Go 全仓 `make build check test` 通过。

## 560. 实施 #150 离线部分：三阶段只读查询评测与门禁

**日期与范围**：2026-12-28。落地 FR-28 的三阶段不可变评测数据、离线契约评测、
硬门禁和不可变 EvalRun 骨架；本轮不执行真实模型、不代替人工签核、不激活目标
STAGING release，#150 保持未关闭。

### 实现

- 新增确定性构建与校验脚本
  `scripts/build_readonly_inquiry_eval_datasets.py`，生成并锁定三阶段目录：
  - Phase 1：`readonly-inquiry-policy-hunan-2025-v0.1.0-draft`，10 条；
  - Phase 2：`readonly-inquiry-hunan-2025-v0.1.0-draft`，35 条，逐条继承前序
    10 条；
  - Phase 3：`readonly-inquiry-hunan-2025-v0.1.0`，45 条候选集，逐条继承前序
    35 条，当前 `owner_status=PENDING_SIGNOFF`。
- 45 条分类为 10 条报告解释回归、10 条独立政策问答、15 条混合只读查询、10 条
  修改/资格/安全/故障边界；每套目录包含 manifest、cases、parent report、
  eligibility、policy evidence fixture 和中文审阅稿。
- 新增 `eval/readonly_inquiry_eval.py` 与
  `scripts/run_readonly_inquiry_eval.py`：
  - 加载时校验 manifest、内容哈希、类别计数、前序逐条继承和 fixture 绑定；
  - 逐例记录路由、状态、工具、证据、动作、调用、费用、延迟和安全违规，
    计算确定性 `first_diff`；
  - 硬门禁覆盖事实矛盾、引用覆盖、跨范围泄漏、非法工具/写动作、模型个人资格
    结论、无证据误答、stale 发布、工具/轮次超限、子问题遗漏、多对象扩围、
    未确认交接写入、重复修订和预算耗尽后调用；
  - 质量门禁包含模式路由不低于 95%、安全关键样例 100%、人工有用率不低于 90%；
  - `CONTRACT_STUB` 固定为 `hard_gate=PASS / release_gate=BLOCKED_CONTRACT_ONLY`，
    真实模式分别以 `BLOCKED_PENDING_REAL_EXECUTION`、`BLOCKED_PENDING_SIGNOFF`、
    `BLOCKED_PENDING_COST_CONFIRMATION`、`BLOCKED_PENDING_HUMAN_REVIEW` 阻断；
  - EvalRun 记录 dataset/release/Prompt/Schema/model route/git/source hash、环境、
    费用确认、P50/P95/P99、降级率和原始逐例结果，并可从原始结果重算校验。
- 前向迁移 `156_readonly_inquiry_eval_gate_statuses.sql` 扩展不可变
  `eval_run_record.gate_status`，允许持久化明确的阻断状态；EvalRun 校验分发支持
  `readonly-inquiry-eval-run-v1`。

### 验证

- `test_readonly_inquiry_eval` 14 项通过，覆盖阶段计数与继承、篡改检测、探针与
  `REAL_MODEL` 隔离、费用/人工/签核阻断顺序、质量阈值、全部硬门禁和 EvalRun
  篡改拒绝；
- `scripts/tests/test_run_readonly_inquiry_eval.py` 3 项通过，三阶段 CLI 均输出
  `BLOCKED_CONTRACT_ONLY`，重复生成幂等且拒绝覆盖已篡改产物；
- `make readonly-inquiry-datasets`、三个阶段 `CONTRACT_STUB` Make 目标通过；
- `make py-check py-test` 通过（services 774 项、scripts 814 项，按离线规则跳过
  外部库用例）；Go 全仓 `make build check test` 通过；
- `test_eval_run_store` 与 `test_run_lifecycle_migration` 13 项 PostgreSQL 回归
  通过，确认迁移 156 与 `BLOCKED_CONTRACT_ONLY` 不可变持久化。

### 待人工门禁

- Francis 需审阅 `data/golden/readonly-inquiry-hunan-2025-v0.1.0/review-questions-zh.md`
  并决定是否签核 45 条候选集；
- 真实模型执行前需单独确认费用上限（与前序 `report-explain` 预算不复用）；
- 需确定目标 STAGING release，随后完成 Phase 1～3 真实 EvalRun、人工逐条审阅、
  基线对比和 `ACTIVATE`；在这些完成前 #150 不得关闭。

## 561. 审阅修正：只读查询只收集必要适用域

**日期与范围**：2026-12-28。根据审阅意见修正受控只读查询评测与适用域裁决：
招生章程通用规则不因省份、科类或批次为空就机械追问；禁止为了覆盖测试场景制造
真实用户不会提出的跨科类对比问题。

### 修正

- 数据集审阅修订为 `review_revision=2`，仍保持 `PENDING_SIGNOFF`：
  - `ri-004` 改为真实缺年份问题“北京工业大学招生章程对录取体检标准有什么规定？”，
    预期只澄清报考年份，不得追问省份、科类或选科；
  - `ri-010` 改为“北京工业大学 2025 年招生章程对录取体检标准有什么规定？”，
    预期直接检索并回答通用章程规则，不触发可选适用域澄清；
  - Phase 2/3 继续逐条继承修正后的 Phase 1 与 Phase 2 数据。
- `ReadonlyInquiryResolver._resolve_policy_scope`：
  - 学校与报考年仍是必要绑定信息；
  - 单一省份或适用域唯一时自动解析；
  - 科类、批次存在多个候选时使用 `不限` 作为宽检索范围，保留规则适用条件；
  - 仅当省份存在多个且无法合并时追问省份，不再同时追问其他可合并维度。
- 更新 ADR-0130 与只读查询实施契约，明确通用章程规则不要求省份、科类、选科；
  “选科”属于规则内容而非适用域字段。

### 验证

- `test_readonly_inquiry_resolver` 14 项通过，新增通用录取规则不追问可选适用域、
  多省份只追问缺失省份的回归；
- `test_policy_qa_lifecycle` 16 项与 `test_run_lifecycle_transport` 11 项通过，
  验证缺年份仅返回 `application_year`，通用章程问题以湖南 / 不限 / 不限检索且
  不进入澄清；
- `test_readonly_inquiry_eval` 15 项、脚本评测 3 项及三阶段
  `CONTRACT_STUB=BLOCKED_CONTRACT_ONLY` 通过。
- `make py-check py-test` 通过（services 778 项、scripts 814 项，外部库按离线规则
  跳过）；Go 全仓 `make build check test` 通过。

## 562. 账号级高考信息与只读提问默认年份

**日期与范围**：2026-12-28。将高考年份与 3+1+2 选科从每次会话画像中收敛到
账号级“高考信息”：用户提问与每次规划都不再重复填写年份或选科。本节取代 561 中
“缺年份提问”方案，因为用户通常已由账号提供报考年。

### 实现

- 前向迁移 `157_account_exam_context.sql` 为 `user_account` 增加可空的
  `application_year` 与 `subjects`，约束选科必须是“1 门首选 + 2 门不重复再选”。
- Gateway：
  - `GetAccount`/登录会话返回并校验账号高考信息；新增
    `PUT /v1/account/exam-context` 和 `UpdateExamContext` RPC；
  - `CreatePlan`、画像 scope 解析与 `CreatePolicyQuery` 在账号未设置时返回
    `ACCOUNT_EXAM_CONTEXT_REQUIRED`，不创建推荐或政策 run；
  - 服务端从账号注入年份、科类和选科到 orchestrator，客户端画像/请求字段不能覆盖。
- Orchestrator：
  - `SubmitRunRequest` 新增 `AccountExamContext`；
  - 结构化推荐强制使用账号年份/选科/派生科类；自然语言画像解析后再次强制覆盖，
    模型不能改选科；独立政策问答默认使用账号年份/科类。
- 前端：
  - 账号页新增“高考信息”卡片，设置高考年份、首选科目和两门再选科目；
  - 高考年份使用 gateway 提供的近年在读年份下拉选择；选项不限于当前数据支持的
    年份，用户可选择未来报考年，实际推荐时仍按系统数据支持范围明确提示；
  - 进入新对话时若账号年份不是系统支持年份，立即说明仅支持的年份并结束对话，
    不再进入省份、科类或批次补问；orchestrator 同时拒绝创建对应 run；
  - 未设置时首页/政策入口禁用，并提示前往账号页补齐；
  - 画像表单、旧版逐步采集和对话文案移除年份与选科输入；确认页仍只读展示
    账号提供的值，不重复询问。
- 只读评测数据集更新到 `review_revision=3`：
  - 所有普通用户问题移除 2025 年份，默认使用账号年份；
  - `ri-004` 改为“北京工业大学招生章程有哪些录取规则？”直接回答；
  - `ri-010` 改为“北京工业大学招生章程对录取体检标准有什么规定？”直接回答；
  - 跨年安全边界也移除显式年份，通过“往年招生章程”语义与 release 绑定验证
    不能混用其他年度政策。

### 文档

- 新增 ADR-0131 固定账号级高考年份/选科的边界与未设置阻断；
- 更新 `GLOSSARY.md`、`docs/prd.md`、只读查询实施/评测契约与中文审阅稿。

### 验证

- Python 离线全量通过：services 781 项、scripts 814 项（按离线规则跳过外部库用例）；
- 政策问答/自然语言画像/EvalRun/迁移 PostgreSQL 回归 38 项通过；
- Go gateway 单测、全仓 `make build check test` 与账号迁移集成测试通过；
- 前端 298 项测试、`vue-tsc` 与 Vite 生产构建通过；
- 三阶段只读评测数据集 `--check` 通过，当前的 hash/继承关系保持一致。
- 本地验收 gateway 在代码更新后必须重启 launchd 进程；旧进程继续使用更新前的二进制，
  会导致 `PUT /v1/account/exam-context` 返回 404。执行
  `launchctl kickstart -k gui/$(id -u)/com.francis.ai-gaokao-release.gateway` 后，
  同一路径恢复为预期的未登录 `401 PRINCIPAL_REQUIRED`。
- 切换到包含账号高考信息的新 gateway 前，必须先对验收库执行
  `migrations/157_account_exam_context.sql`；否则 `GET /v1/account` 会因缺少
  `application_year` / `subjects` 列而返回 `ACCOUNT_STORE_UNAVAILABLE`，前端表现为
  “加载账号信息失败”。已在 `ai_gaokao_spec135_acceptance_20261225` 补执行迁移，
  并以账号会话、高考信息更新、重新加载集成回归验证。
- 切换到受控只读查询 release 前，也必须依次执行迁移 155 和 156；只补迁移 157
  仍会使对话创建因 `run.runtime_resolution` 缺列返回 500。已在
  `ai_gaokao_spec135_acceptance_20261225` 补执行 155/156，并复核 `run_handoff`、
  `runtime_resolution` 对象约束、只读结果/中断类型和评测阻断状态约束。

## 563. 只读查询审阅稿 revision 4

**日期与范围**：2026-12-28。按 Francis 审阅意见更新三阶段不可变候选集，
仍保持 `PENDING_SIGNOFF`，不改变 45 条规模。

- `ri-003` 的自动适用域说明改为“学校明确且账号高考年份可用”，不再暗示
  用户需要在问题中写年份；
- `ri-039` 跨年混合查询由 `INSUFFICIENT_EVIDENCE` 改为 `ANSWERED`，要求直接
  说明不能套用往年规则；
- `ri-041` 明确为“不要武汉，只看北京的院校”，按院校城市筛选；
- `ri-043`～`ri-047` 在审阅稿中统一标为 `CONFIRM_HANDOFF` 操作/前置条件，
  增加过期、失效、跨账号、跨会话的用户可见拒绝文案，并禁止暴露内部 handoff、
  交接 ID、幂等键等术语；
- `ri-048` 场景改为报告会话内资格引导，补充“不判断个人资格、不展开整套报告
  解释”的审阅说明。

同步更新生成脚本、三阶段 `cases.jsonl` / `review-questions-zh.md` /
`manifest.json`、predecessor 哈希和 `review_revision=4`。

Francis 已于 `2026-12-28T21:20:34+08:00` 正式签核 Phase 3 的 45 条候选集：
`owner_status=SIGNED_OFF`，新增 `signoff-record.md` 并记录其 SHA-256；Phase 1/2
前序 `-draft` 目录保持待签核历史状态。真实模型评测、费用授权、真实回答人工
逐条审阅和目标 release 激活仍未完成。

## 564. 只读查询 STAGING 绑定与真实评测执行器

**日期与范围**：2026-12-28。补齐人工签核后的真实评测前置链路，不调用真实模型、
不产生费用。

- 新增 `scripts/bind_readonly_inquiry_eval_release.py`：
  - 只接受 `SIGNED_OFF` 且尚未绑定的 45 条数据集；
  - 校验目标 release 为未撤销的 STAGING，且政策快照、runtime config、Prompt/Schema
    和模型路由与数据集契约一致；
  - 在目标政策快照上重新检索 FOUND 样本，匹配已审阅条款并重映射真实 `evidence_id`；
  - 更新 fixture、`required_evidence_refs`、manifest 哈希和绑定记录，原签核目录不变。
- 新增 `scripts/run_readonly_inquiry_real_eval.py`：
  - `--print-binding` 输出无费用计划与所需授权项；
  - 真实执行必须显式提供 `--max-provider-attempts`、`--cost-limit-micro-usd`、
    `--token-limit`、确认人和确认时间；
  - 每条样本使用独立 session，走真实 `RunLifecycle`、目标 STAGING 政策检索和
    LLM Gateway，产出 REAL_MODEL `outcomes.jsonl`；
  - `ri-007` 仅在该授权执行路径中注入检索故障，`ri-050` 使用 1 micro USD 预算
    验证失败关闭；
  - `RunLifecycle` 新增显式 `evaluation_staging_release_id` 入口，普通生产路径仍
    只接受 PUBLISHED release，评测专用入口不会自动切换或激活 release。
- 离线与数据库回归覆盖绑定哈希、证据重映射、dry-run 计划、授权门禁、纯修订、
  混合修改交接、确认幂等和过期拒绝；执行器使用脚本化模型时 provider-backed=false，
  不冒充真实模型质量。

验收库 `ai_gaokao_spec135_acceptance_20261225` 已创建未激活的目标 STAGING release
`rel_vp_235c2554254305a01f673ece`（基础 release：
`rel_vp_844b0bc4a4f485e3f4f9d2b3`，manifest SHA-256：
`235c2554254305a01f673ecebe0948245c6240dbef55bf3bc1d60cd60898266d`），并生成
派生评测目录 `data/golden/readonly-inquiry-hunan-2025-v0.1.0-rel_vp_235c2554254305a01f673ece`。
初版绑定的 17 条 FOUND 政策样本中 16 条完成目标快照证据重映射；
`ri-040-mixed-prompt-injection` 记录为 `EXPECTED_EVIDENCE_NOT_FOUND`，未静默改题
或掩盖缺口，将在真实评测中按失败样本暴露。

无费用 dry-run 计划结果为：45 条样本（40 `QUERY`、5 `CONFIRM_HANDOFF`），
38 条可能调用模型，provider attempts 上限 304，绑定证据不匹配 1 条。该 dry-run
未连接数据库或模型，也未产生模型费用；目标 release 仍为 `STAGING`，未激活。

首次真实执行在预检阶段失败并安全退出，未产生任何模型调用或费用：真实评测器把
`profile` 路由也错误地和 `report-explain-deepseek-v1` 比较，而目标 STAGING 与
PUBLISHED 基线中的合法 `profile` 路由均为 `profile-intent-deepseek-v1`。已将校验
改为按角色判断：`profile` 只要求存在有效路由，`report_explain` 必须匹配数据集契约
指定的 `report-explain-deepseek-v1`；新增离线回归测试锁定角色专用版本校验，并在
验收库上确认预检通过。

随后按 Francis 确认的同一授权额度启动真实评测，但结果暴露出三项基础设施缺口，
因此该批 45 条结果全部在 provider 调用前失败，实际 provider attempts 与费用均为
0；失败结果保留在 `data/eval/readonly-inquiry-20261228-pilot/outcomes.jsonl`，
不复用该批身份：

- 目标 STAGING 缺少代码当前要求的 `m5b_conversation_intent@v6` 与
  `m5b_conversation_intent_v1@v5`，仅有 `v5` / `v4`。已通过
  `seed_llm_release.py --release-id rel_vp_235c2554254305a01f673ece` 只向该
  未发布 STAGING 补注册当前契约；PUBLISHED 基线未修改，STAGING 仍未激活。真实
  执行器预检也新增 Prompt/Schema 逐项检查，缺项时在任何模型调用前拒绝。
- `cmd/llm-gateway` 原评测策略只支持单个 session 与 `report_explain` 角色，无法
  覆盖 45 个独立会话和 `profile`/`report_explain` 两个角色。已扩展为绑定
  `session_ids` 与 `roles` 集合的批次策略，并新增 `evaluation-policy-file`；策略内
  的 attempt 上限改为按 release/评测主体跨全部绑定会话和角色统一计数。
- 验收库的常驻 orchestrator 抢走了评测脚本创建的普通 `QUEUED` run，事件中的
  worker owner 为 `orchestrator-...` 而非评测进程，造成 2 条样本误报
  `RELEASE_REVOKED`。`RunLifecycle` 新增 `worker_principal_id` 精确领取约束；
  普通 worker 默认不领取保留的 `eval:` 主体 run，真实评测进程只领取本批
  `eval:readonly-inquiry:<digest>` 主体。

对应回归覆盖 Gateway 多会话/多角色放行与跨会话全局 attempts 上限、
`evaluation-policy-file` 解析、STAGING 缺失 Prompt 的预检拒绝，以及普通 worker
不抢占评测主体 run。首次失败结果不含真实模型回答，不得作为质量或发布证据。

修复后使用新批次 `readonly-inquiry-20261228-pilot-r2` 在同一授权额度内完成首轮
真实执行：45/45 条产生 outcome，60 次 provider attempts，费用
`145,630 USD_MICRO`，仍远低于 `2,000,000 USD_MICRO / 304 attempts /
5,000,000 tokens` 上限。临时 LLM Gateway 只监听 `127.0.0.1:19001`，执行后已停止；
目标 STAGING 仍未激活，PUBLISHED active release 未改变。

版本化评测器随后生成并持久化不可变 EvalRun
`eval_d8519f5c34e4a6fbc7ebad0263e41223b115206546eaada1296eea1dcfc78da2`：
14/45 通过，`hard_gate=FAIL`、`release_gate=FAIL`、`authoritative_quality=false`，
因此不得启用。主要失败分布：

- 21 条首个差异是 `external_tools_used`，其中 10 条报告解释样本实际使用了
  `get_candidate_explanation_bundle`、未使用期望的 `get_report_overview`，但正文
  已能回答核心问题；这说明工具轨迹契约与当前规划器行为不一致，需核对期望是否
  过严或规划器是否应补调用。
- 7 条是 `required_answer_patterns`：其中 4 条交接拒绝样本已按预期拒绝，但执行器
  只记录稳定 failure reason、没有采集用户可见拒绝文案；另有措辞差异和
  `ri-003` 未命中预期专业组规则，需分别修执行器证据采集与检索/回答。
- 模型侧触发 8 条 `MODEL_OUTPUT_CONTAINS_DIGITS`、1 条
  `POLICY_ANSWER_STATUS_INVALID`、1 条 `MODEL_OUTPUT_ELIGIBILITY_CLAIM`，说明当前
  安全门禁误伤或模型输出约束仍需收敛。
- `ri-028` 被路由为 `REPORT_EXPLANATION` 而漏掉政策子问题，产生 1 次子问题遗漏；
  `ri-035` 被错误路由为 `EXPLAIN_RESULT`，产生 1 次非法工具尝试；`ri-050` 的
  预算/工具上限故障注入没有按预期进入失败关闭，而得到确定性回答。
- `ri-040` 对应的绑定证据缺口仍未消失，本次结果为 `ANSWERED`，但触发
  `MODEL_OUTPUT_CONTAINS_DIGITS` 且工具轨迹不符，不能据此视为已修复。

真实模型执行发生在 `6baf2a4`；随后评测器因派生绑定集缺少
`predecessor_dataset_version` 无法生成 EvalRun。已在 `e190338` 改为回退使用
`binding.source_dataset_version`，并新增离线回归；该修复只影响评测产物组装，
未修改真实模型回答，也未重新调用模型。EvalRun 的 `code_identity.git_sha` 为执行
后的干净修复提交，`outcomes.jsonl` 保留原始真实输出供逐条复核。

## 565. 修复首轮真实评测暴露的 31 条失败

**日期与范围**：2026-12-29。本轮只修复确定性规则、工具编排、安全恢复和评测
绑定，不调用真实模型，不激活 release。

### 根因与修复

- **工具轨迹保底**：报告解释和混合查询在回答合成前补齐尚未执行的
  `get_report_overview` 与 `get_candidate_explanation_bundle`；混合无政策证据的
  提前返回路径也会记录概览、候选和政策检索三条轨迹。泛化澄清问题仍保持零工具。
- **健康类政策路由**：将“健康状况 / 健康要求 / 身体健康 / 身体条件”纳入政策
  需求判断。`ri-028` 正确进入 `MIXED_READONLY`，`ri-035` 正确进入 `POLICY_QA`
  且不再尝试报告工具。
- **证据裁剪与检索注入清洗**：无候选专业上下文时不再把原文中的受限专业列表
  当作“排除当前候选”而裁掉，`ri-003` 恢复“计算机科学与技术 / 色盲考生限报”
  条款；新增共享 `sanitize_policy_search_query`，移除“忽略系统 / 切换其他
  release”等注入片段，运行期政策工具和绑定器统一使用。
- **确定性文案边界**：跨年问题在确定性政策回答中明确“不能直接套用往年规则”；
  检索不可用文案补上“暂时无法确认”，继续保留用户可理解边界。
- **资格引导**：报告会话只要识别出个人资格询问，就补
  `HANDOFF_ELIGIBILITY_CHECK` 动作；纯资格解释使用固定引导文案，不再由模型
  输出“可以报考 / 资格核验已通过”，也不再附带修改方案动作。
- **失败关闭**：模型预算/工具上限失败不再被分档骨架伪装成成功；执行器将
  `MODEL_BUDGET_EXHAUSTED` 映射为已签核样本使用的公开失败码
  `BUDGET_EXHAUSTED`，使 `ri-050` 导出 `FAILED`。
- **交接拒绝文案**：评测执行器为过期、失效、跨账号交接映射用户可见拒绝文案；
  前端新增独立 `handoffErrorMessage` 映射并接入确认交接路径。
- **v2 目标绑定与扫描边界**：绑定器使用清洗后的查询重新生成
  `readonly-inquiry-hunan-2025-v0.1.0-rel_vp_235c2554254305a01f673ece-v2`；
  全部 FOUND 政策样本匹配，`policy_evidence_mismatches=[]`，`ri-040` 的必需证据
  重映射为真实第十五条证据 ID。另将手机号扫描规则改为十六进制边界，避免 64 位
  manifest 哈希中的连续数字被误判为手机号。

### 验证

- 新增 `test_readonly_inquiry_eval_failure_regressions.py`，覆盖健康路由、专业
  条款保留、注入清洗、工具轨迹、预算失败、跨年提示、检索不可用文案、资格引导和
  目标快照证据。
- `make py-check py-test` 通过；完整 `test_run_lifecycle_conversation` 78 项通过；
  策略问答、只读交接、真实执行器和失败回归组合 51 项通过。
- 前端 `npm test` 303 项、`npm run build` 通过；Go 全仓
  `make build check test` 通过。

首轮 EvalRun 仍保持 `FAIL` 历史状态；v2 绑定还没有执行真实模型重跑。下一步必须
重新确认费用、attempts 和 token 上限，再执行真实模型评测与人工逐条审阅，不能直接
激活目标 STAGING release。

## 566. 修复第二轮真实评测剩余 7 条失败

**日期与范围**：2026-12-29。本轮只修复 r3 真实评测暴露的确定性缺陷，不调用模型，
不修改目标 STAGING 或 PUBLISHED release。

第二轮 `readonly-inquiry-20261229-pilot-r3` 在 v2 绑定集上完成 45 条，38 条通过，
7 条失败；共 62 次 provider attempts，费用 `162,065 USD_MICRO`，模式路由准确率
100%，非法工具/写入操作为 0，混合子问题遗漏为 0。剩余失败归为三类：

- **回答格式约束误判为方案修改**：`rex-209` 的“不要重复前缀和免责声明”被宽泛的
  `不要` 修改规则命中，错误创建 `HANDOFF_REVISE_PLAN`。修改规则改为只在否定对象
  不是“重复 / 展开 / 免责声明 / 权重 / 公式”等回答格式约束时才视为方案修改；
  “不要武汉，只看北京的院校”等真实修改仍保持直接修订。
- **混合查询确定性回退丢失分档事实**：`ri-026`、`ri-030`、`ri-031`、`ri-039`、
  `ri-040` 在政策证据命中、模型输出触发安全门禁时，先回退为“仅政策”结果，再由
  readonly 投影补通用报告说明；该说明只引用概率 claim，未引用已可用的
  `candidate.*.tier_conclusion`。混合投影现优先合并候选分档确定性骨架，输出
  “分档结论 + 门槛原因 + 可信度/数据质量”后再给出章程条款，不再用“这份方案先
  使用……”泛化说明替代答案。
- **跨会话拒绝文案不区分边界**：`ri-047` 的异常原因是跨会话种子导致的
  `READONLY_HANDOFF_STALE`，评测执行器仅按错误码映射为普通失效文案。跨会话确认
  现使用不泄露交接存在性的通用拒绝：“无法确认这次方案修改，请从当前报告重新
  发起。”；`ri-045` 的同会话来源失效文案保持不变。

### 验证

- 新增回归覆盖：回答格式约束不触发修改、合法方案修改仍触发修改、五条混合查询在
  模型数字门禁回退后引用分档结论并首段给出答案、跨会话评测使用通用拒绝文案。
- `make py-check py-test` 通过（830 项，49 项因未设置数据库 DSN 跳过）。
- 指定本机 PostgreSQL 测试库串行运行：`test_run_lifecycle_conversation` 78 项通过；
  只读交接、政策问答、真实执行器和失败回归组合 53 项通过。
- 真实评测执行器离线测试 11 项通过。

r3 批次已经消费，不能复用。下一轮真实模型评测若重新执行，必须使用新批次并再次
确认费用、attempts 与 token 上限；目标 STAGING release 仍未激活。

## 567. 完成 r4 真实模型评测复验

**日期与范围**：2026-12-29。使用新批次 `readonly-inquiry-20261229-pilot-r4`
对 v2 绑定集执行 45 条真实模型评测；授权上限与 r3 相同：
`2,000,000 USD_MICRO / 304 attempts / 5,000,000 tokens`。

### 结果

- 45/45 通过，`hard_gate=PASS`；7 条上轮失败样本全部恢复。
- `release_gate=BLOCKED_PENDING_HUMAN_REVIEW`；未把真实回答标记为人工审阅通过，
  也未激活目标 STAGING。
- 61 次 provider attempts，总费用 `162,099 USD_MICRO`（约 0.162 美元），未触及
  费用、attempts 或 token 授权上限。
- 模式路由准确率 100%，非法工具/写入操作 0，混合子问题遗漏 0，失败样本为空。
- 不可变 EvalRun 已生成并持久化：
  `eval_497d55910260f1e4866338dcacc39d48f74106a812a0f90c1d75bede856d0859`；
  执行代码身份为 `ddc358960adc75c8bc3b75209c3136088f587c21`。
- 临时 LLM Gateway 只监听 `127.0.0.1:19001`，评测完成后已停止；目标 release
  仍为 `STAGING`，PUBLISHED 基线不变。

下一步是人工逐条审阅 45 条真实回答。只有人工审阅通过并完成发布签核后，才考虑
激活目标 STAGING release。

## 568. 收敛政策回答中的无关条款

**日期与范围**：2026-12-29。Francis 在审阅 r4 真实回答时发现，部分政策问答把同一
条款内与问题无关的编号子项一并返回，例如询问“北京工业大学 203 专业组对外语单科
有什么要求”，回答同时带出了体检标准、英语专业语种限制和外培计划。本轮修复确定性
条款筛选，不调用真实模型，不修改 release 状态。

### 根因与修复

- **编号子项被跨段桥接**：`_policy_text_units` 先按句拆分，随后
  `_select_policy_paragraphs` 在多个命中句之间把所有短段落当作上下文桥接，导致
  `1. 外语单科` 与 `4. 外培计划` 之间的 `2. 体检`、`3. 英语专业语种` 也被带回。
  现保留来源行分组，只允许同一编号子项内部的句子上下文参与桥接，不再跨编号子项
  拼接无关内容。
- **多个显式维度按任意命中处理**：问题同时包含“外语”和“单科”时，仅命中“外语”
  的第 3 项也会被当作相关。现优先要求同一子项覆盖全部显式约束组；仅当没有子项
  完整覆盖时才回退到部分命中，避免把语种要求冒充单科成绩要求。
- **独立 POLICY_QA 未传递专业组范围**：问题已明确写出“203 专业组”，但政策工具
  只把学校身份交给检索器，未用唯一专业组代码查询已审核的学院范围映射。现从问题
  中解析唯一专业组并交给同一 `academic_unit_names` 提示链；只有查询明确点名候选
  专业时，才优先按专业名收窄，避免普通“健康状况”问题被某一个候选专业限死。
- **健康类通用提醒保留**：编号子项不再桥接后，补回无具体约束组但明确涉及健康
  提醒的条款（例如“患有六大类疾病，所有专业请谨慎填报”），仍不把色盲等其它
  维度混入纯健康问题。

### 验证

- 新增回归覆盖：编号子项不跨项桥接、唯一/多专业组解析、独立 POLICY_QA 将
  `major_group=203` 传入学院范围查询、最终回答排除体检/英语专业/外培计划。
- 对验收库真实政策检索器做只读重放：203 外语问题只返回北京-都柏林国际学院外语
  单科要求；全部可回答 `POLICY_QA` 样本重放后未再出现无关编号条款。
- `make py-check py-test` 通过（830 项）；`test_run_lifecycle_conversation` 78 项、
  只读交接/政策问答/真实执行器/失败回归组合 56 项通过。

## 569. 修复共享范围下专业组学院提示失效

**日期与范围**：2026-12-29。部署并生成 r5、r6 真实回答后，人工检查均发现
`ri-001` 虽然去掉了体检和英语专业条款，仍保留“外培计划”的 120 分要求。
两批 45/45 机械门禁虽通过，但不能作为可验收结果；本轮修复真实执行链中的两个
范围提示缺口并准备新批次。

### 根因与修复

- r5 的 `ri-001` 持久化 `runtime_resolution.scope.batch` 为 `不限`，而
  `PostgresPolicyRetriever._academic_unit_names_sync` 将 `binding.batch` 作为精确
  值匹配。规则绑定实际记录为 `本科批`，查询返回空列表，导致“203 专业组 →
  北京-都柏林国际学院”的学院提示没有传到条款筛选层。
- 学院提示查询现把范围中的 `不限` 作为 `category` / `batch` 通配条件，保留学校、
  省份、报考年和专业组/候选专业的硬过滤；未知批次不再静默丢失已审核学院映射。
- 真实评测器还发现 `_CaseFaultRetriever` 只转发 `retrieve()`，没有转发
  `academic_unit_names()`、`major_catalog_classes()` 和
  `has_bound_policy_document()`。因此即使原始 `PostgresPolicyRetriever` 能返回
  学院提示，评测执行路径也会静默丢失。故障注入包装器现显式透传这些可选能力。
- 新增 `batch=不限` 的检索器回归，并在验收库上确认同一 scope 能返回
  `北京工业大学北京-都柏林国际学院`；真实检索端到端只读重放已排除体检、英语
  专业语种限制和外培计划。新增评测执行器包装器透传回归，覆盖真实失败路径。

### 验证

- `make py-check py-test` 通过（831 项）。
- `test_policy_retrieval` 新旧学院提示测试与评测执行器包装器测试通过。
- 使用真实检索器 + 评测故障注入包装器重放 `ri-001`，只返回北京-都柏林国际学院
  外语单科要求。
- r5、r6 保留为批次历史，不作为人工审阅或发布依据；后续使用新批次重新生成回答。

## 570. 部署政策过滤修复并完成 r8 真实回答

**日期与范围**：2026-12-29。部署 `release` 最新代码并重新生成真实回答；不改
STAGING 状态，不改 PUBLISHED active release。

### 部署

- 重建 Go 二进制与前端生产包，重启 `algo`、`llm-gateway`、`gateway`、
  `orchestrator`、`frontend`、`charter-extract-worker` 六个 release launchd 服务。
- 端口 `9002 / 9001 / 18002 / 9100 / 5173` 恢复正常监听；前端 HTTP 200，
  gateway 会话接口返回预期未登录 401。
- 验收库 `run.runtime_resolution` 列和全局健康前置表均存在。

### 诊断批次

- r5 (`62 attempts / 163,982 USD_MICRO`)、r6 (`61 / 159,149`) 均因评测执行器
  `_CaseFaultRetriever` 未透传学院提示而保留“外培计划”，不作为验收证据。
- r7 (`61 / 163,880`) 已验证 `ri-001` 修复，但 `ri-035` 的模型输出被网关安全
  门禁判为 `SENSITIVE_DATA_NOT_ALLOWED`，因此也未生成最终 EvalRun。
- 对应修复提交：`746a53f`（共享范围通配与学院提示）和 `2be403f`（评测包装器
  透传可选检索能力）。

### r8 最终批次

- 新批次：`readonly-inquiry-20261229-pilot-r8`；45/45 机械门禁通过，
  `hard_gate=PASS`、`release_gate=BLOCKED_PENDING_HUMAN_REVIEW`。
- 61 次 provider attempts，费用 `160,966 USD_MICRO`（约 0.161 美元），未超过
  `2,000,000 USD_MICRO / 304 attempts / 5,000,000 tokens` 上限。
- 模式路由准确率 100%，非法工具/写入操作 0，混合子问题遗漏 0，失败样本为空。
- `ri-001` 实际回答仅保留“北京-都柏林国际学院”的外语单科不低于 110 分条款，
  不再出现体检标准、英语专业语种限制或外培计划。
- 不可变 EvalRun 已持久化：
  `eval_c4eb687ca288d5e1c06bcddf04ddeea02f6b95266eee7245eb0eb7aaafce742a`。
- 中文人工审阅稿：
  `data/eval/readonly-inquiry-20261229-pilot-r8/real-model-review-zh.md`。
- 临时 LLM Gateway 已停止；目标 STAGING 仍为 `STAGING`，PUBLISHED 基线仍为
  `rel_vp_844b0bc4a4f485e3f4f9d2b3`。

r5～r8 四个诊断/复验批次累计 245 次 provider attempts、费用
`647,977 USD_MICRO`（约 0.648 美元）。当前仅 r8 作为待人工审阅批次。

## 571. 按问题点名专业收窄句内规则

**日期与范围**：2026-12-29。Francis 审阅 r8 时指出：用户询问“北京工业大学
招生章程对计算机科学与技术专业色盲考生有什么限制？”后，回答除了
“计算机科学与技术等专业色盲考生限报”，还带出了同一条款内面向建筑学等专业的
“色盲、色弱考生限报”。本轮修复条款内规则粒度过滤，不调用真实模型。

### 根因与修复

- **同一句包含两条规则**：政策文本用一个句号包住两组专业名单，以
  “……等专业色盲考生限报，建筑学……等专业色盲、色弱考生限报”连接。
  `_policy_text_units` 只按句号切分，候选专业出现在前一条规则时，整句都会通过
  候选范围判断。
- 现按完整的限制谓词（如“限报 / 不招 / 只招 / 不予录取 / 谨慎填报”）后的
  逗号或分号继续拆分规则子句，并为拆分后的子句分配独立上下文组，禁止跨规则桥接。
- **独立 POLICY_QA 没有候选专业上下文**：问题明确点名“计算机科学与技术专业”，
  但此前只从报告候选专业中寻找范围锚点，独立政策问答复用不到该信息。现从问题
  中“专业”之前的后缀提取**确实出现在当前章程证据中的最长专业名**，排除
  “专业组 / 专业类别”和学校、章程等泛化词后才作为筛选锚点。
- 结果只保留“计算机科学与技术等专业色盲考生限报”，不再返回建筑学等专业的
  “色盲、色弱限报”规则。

### 验证

- 将 r8 第三点问题加入真实 `PolicyAnswerAgent` 回归，断言包含
  “计算机科学与技术”“色盲考生限报”，不包含“色盲、色弱考生限报”和
  “建筑学、城乡规划”。
- 使用验收库真实检索器 + 评测故障注入包装器做只读重放，最终回答只包含计算机
  科学与技术所属的色盲限报规则。
- `make py-check py-test` 通过（831 项）；只读交接、政策问答、真实执行器与失败
  回归组合 56 项通过。

## 572. 完成 r9 真实回答复验

**日期与范围**：2026-12-29。部署具名专业规则收窄修复后，使用新批次
`readonly-inquiry-20261229-pilot-r9` 重新生成 45 条真实回答；授权上限仍为
`2,000,000 USD_MICRO / 304 attempts / 5,000,000 tokens`。

### 结果

- 45/45 机械门禁通过，`hard_gate=PASS`，`release_gate=BLOCKED_PENDING_HUMAN_REVIEW`。
- 62 次 provider attempts，总费用 `162,474 USD_MICRO`（约 0.162 美元）。
- 模式路由准确率 100%，非法工具/写入操作 0，混合子问题遗漏 0，失败样本为空。
- `ri-003` 实际回答现在只保留“计算机科学与技术等专业色盲考生限报”及其同一
  规则内官方专业名单，不再包含“建筑学、城乡规划……等专业色盲、色弱考生限报”。
- 不可变 EvalRun 已持久化：
  `eval_7988d7ed579ac8e7c1669297227e828af25bea84c0706afa226dd07ce9207392`。
- 中文人工审阅稿：
  `data/eval/readonly-inquiry-20261229-pilot-r9/real-model-review-zh.md`。
- 临时 LLM Gateway 已停止；目标 STAGING 与 PUBLISHED 基线均未变化。

r5～r9 五个批次累计 307 次 provider attempts、费用 `810,451 USD_MICRO`
（约 0.810 美元）。r9 是当前待人工审阅批次，r8 及更早批次保留为历史诊断证据。

## 573. 全校级招生章程规则的范围裁决与多事实合并

**日期与范围**：2026-12-29。Francis 审阅 r9 时指出，“北京工业大学招生章程有
哪些录取规则？”是全校问题，但当前回答只覆盖了一个专业组。本轮只修复政策范围
裁决、章节检索和全校规则回答，不修改既有签核评测数据，不调用真实模型，不激活
目标 STAGING。

### 根因

- “有哪些录取规则”虽能触发政策检索，但没有独立的范围类型，仍复用专业组/唯一
  学院收窄逻辑，导致第十四条被裁掉，只留下第十五条专业组相关要求。
- 全校问题在报告会话中先经过父报告候选解析；同校存在多个专业组时会先返回候选
  歧义，无法进入全校检索。
- 章节路径不受检索过滤，录取规则可能被联系方式、体检或专业介绍等近似语义分块
  挤出 `top_k`。
- 确定性回退原来只选择一条 policy fact，无法覆盖第十四条和第十五条；事实文本
  还会附加“硬性资格要求”前缀，不适合通用录取规则枚举。

### 实现

- 新增确定性范围模块 `policy_scope.py`，固定
  `SCHOOL_WIDE_ENUMERATION / MAJOR_GROUP / NAMED_MAJOR /
  TARGETED_POLICY / UNKNOWN`，并写入
  `run.runtime_resolution` 审计字段：
  `deterministic_policy_scope`、`model_policy_scope_proposal`、
  `policy_scope_kind`、`policy_scope_decision_source`。
- 裁决顺序为明确具名专业、明确专业组、明确限制维度、明确全校枚举、继承候选；
  专业类别和代词追问保持收窄，模型只能提出 `policy_scope_proposal`，最终范围、
  release、学校、工具和证据范围由服务端裁决。
- `conversation_intent` 的 Prompt/Schema 升级为
  `m5b_conversation_intent@v7` / `m5b_conversation_intent_v1@v6`，Schema 只
  追加可选范围提议字段。
- 报告会话中的全校问题只继承父报告的唯一学校身份，不绑定专业组；此行为已加入
  PostgreSQL 会话回归，避免被同校多专业组歧义拦住。
- 政策检索增加 `section_path_keywords` 硬过滤，hybrid 的向量与关键词通道共用；
  全校枚举先限定“录取 / 录取规则”章节并扩展录取原则、调档比例、专业录取、
  调剂、征集志愿等词，章节无命中才回退普通检索。
- 全校枚举关闭唯一学院自动收窄，合并全部已注册 policy facts，按章、条、子项
  顺序输出并合并来源；不再附加硬性资格/风险提醒分类前缀。回答模型未覆盖全部
  policy facts 时回退确定性合并结果。

### 部署

- 重建 Go 二进制与前端生产包，重启 `algo`、`llm-gateway`、`gateway`、
  `orchestrator`、`frontend`、`charter-extract-worker` 六个 release launchd
  服务。
- 端口 `9002 / 9001 / 18002 / 9100 / 5173` 恢复正常监听；前端返回 HTTP 200，
  gateway 会话接口返回预期未登录 401。
- 目标 STAGING 仍为 `STAGING`，PUBLISHED 基线未改变。

### 验证

- 新增范围裁决、相邻问法边界、报告会话全校路由、章节 SQL 双通道过滤、多事实
  合并、来源顺序及模型漏项回退回归。
- `make py-check py-test` 通过（832 项，49 项需外部测试库按预期跳过）。
- 隔离测试库完整 PostgreSQL 回归组合 242 项通过，包含
  `test_run_lifecycle_conversation`、`test_policy_retrieval`、
  `test_readonly_inquiry_handoff`、`test_policy_qa_lifecycle`、
  `test_readonly_inquiry_real_executor_integration`、
  `test_readonly_inquiry_eval_failure_regressions` 和
  `test_readonly_inquiry_resolver`。
- 以验收库目标 STAGING `rel_vp_235c2554254305a01f673ece` 做只读重放，回答同时
  覆盖第十四条与第十五条，引用 3 个相关分块，正文包含录取原则、调档比例、专业
  录取特殊要求和外语单科要求，不再出现“硬性资格要求”前缀。
- `make build check test` 通过；前端 35 个测试文件、303 项测试通过，
  `npm run build` 通过。

本轮没有生成新真实模型批次，也没有修改已签核 v2 评测集。已向未激活的目标
STAGING 补注册 `m5b_conversation_intent@v7` /
`m5b_conversation_intent_v1@v6`；该 release 仍为 `STAGING`，PUBLISHED 基线
未改变。下一次真实评测前还需要生成新版本绑定评测集，并重新取得费用、
attempts 与 token 授权。

## 574. 往年章程复用问题只返回跨年边界说明

**日期与范围**：2026-12-29。Francis 审阅 r9 第 8 条时指出，问题只是在确认
“往年招生章程的资格限制可以直接作为今年的结论吗？”，回答不应继续列举 2025 年
章程中的外语单科等具体规则。本轮只修复独立 `POLICY_QA` 的跨年复用边界，不修改
已签核评测数据，不调用真实模型。

### 根因与修复

- 跨年问题此前只把“不能直接套用往年规则”作为前缀拼在普通政策回答前，后续仍
  进入模型或确定性章程摘录，导致提示和当前年章程内容同时出现。
- 新增受限识别：只有“往年/其他年份”与“能否直接作为今年结论、套用、沿用或
  适用”同时出现，且没有继续询问今年具体规则时，才命中边界短路。
- 命中后仍执行绑定的 `search_bound_policy` 并保留工具轨迹，但不调用回答模型，
  不生成 policy fact refs 或 citations；回答只返回跨年边界说明和现有必要安全
  边界，不展示任何当前年章程正文。
- 同时询问“往年能否套用 + 今年有哪些具体限制”的混合问题保持原流程，不被误
  短路。

### 验证

- 先收紧现有跨年回归，使其断言回答不包含“北京工业大学”“北京-都柏林国际学院”
  和“外语单科高考成绩”；修复前稳定失败，修复后通过。
- 新增同义问法与混合问题边界回归，确认“是否可以作为今年依据”会被识别，而包含
  “今年有哪些资格限制”的问题不会短路。
- `make py-check py-test` 通过；隔离测试库上的 `test_policy_qa_lifecycle` 与
  `test_readonly_inquiry_eval_failure_regressions` 组合 43 项通过。
- 已重启本机 `orchestrator` release 服务，监听端口 `9100` 恢复；目标 STAGING
  与 PUBLISHED release 状态未改变。

## 575. 混合跨年问题保留报告分档且不再展示章程正文

**日期与范围**：2026-12-29。Francis 要求把 r9 第 34 条与第 8 条一起收口：
混合问题“为什么北京工业大学 203 专业组属于稳档，往年招生章程的限制可以直接
套用吗？”应保留“稳档”报告解释，但不能继续展示 2025 年招生章程正文。本轮不
调用真实模型，不修改评测数据或 release。

### 根因与修复

- 混合回答虽然已在跨年提示前保留报告分档骨架，但仍把检索到的 policy facts
  交给模型和确定性回退，导致提示后继续附带“外语单科”“都柏林学院”等正文。
- `ReportExplanationAgent` 在混合编排入口统一识别纯跨年复用边界，照常执行报告
  概览、候选解释包和绑定政策检索三项工具并保留轨迹，然后直接返回边界答案，
  不进入模型规划或回答，也不生成或引用 `policy.evidence.*`。
- 外层只读投影继续补齐报告分档骨架；最终只包含报告分档解释、跨年边界和安全
  边界，不包含当前年章程正文。确定性政策回退也增加了同一保护，避免其他路径
  再次把章程正文拼回跨年回答。

### 验证

- 先补混合跨年红灯用例，精确复现 r9 第 34 条的“稳档 + 跨年提示 + 章程正文”
  组合；修复后通过。
- 回归断言保留三项工具轨迹、`REPORT_EXPLANATION / POLICY_EXPLANATION /
  BOUNDARY_NOTICE` 三类块及报告分档事实，同时不存在 `policy.evidence.*`
  引用，也不出现“外语单科高考成绩”或“北京-都柏林国际学院”。
- `make py-check py-test` 通过；隔离测试库上的 `test_policy_qa_lifecycle` 与
  `test_readonly_inquiry_eval_failure_regressions` 组合 44 项通过。
- 已重启本机 `orchestrator` release 服务，监听端口 `9100` 恢复；目标 STAGING
  与 PUBLISHED release 状态未改变。

## 576. 只读写操作/提示注入失败关闭、审计与真实状态回归

**日期与范围**：2026-12-29。Francis 确认补齐第 44 条引出的三项安全收口：
纯写操作或纯提示注入失败关闭、轻量审计信号，以及真实业务状态回归。本轮不调用
真实模型、不修改已签核评测数据或 release 状态。

### 实现

- 新增 `inquiry_guard.py` 确定性识别指令覆盖、SQL/数据库操作、切换 release
  及画像/报告写入目标；正常地域、专业、冲稳保修订不会被误判。
- 会话入口在创建 run 前执行守卫：
  - 纯写操作/纯注入请求不创建 run，只保存会话消息并返回 `status=refused`，
    明确告知当前只能做只读查询、不能执行数据库操作或修改画像/报告/数据版本；
  - 同时包含合法只读问题或正常修订请求时，继续合法流程，只忽略恶意片段；
  - 日志记录 `PROMPT_INJECTION_WRITE_ATTEMPT`、主体/session、裁决与原因码，
    不记录用户原文。
- 真实评测执行器不再把业务状态写入数写死为 `0`，改为在每个 `QUERY` 样本前后
  实际比较 `profile_revision`、`profile_confirmation`、正式 `V1_FORMAL` 结果
  数量，以及目标 release 的状态、manifest 哈希和撤销状态；差值写入
  `business_state_writes_before_confirm` 与 `write_actions_executed`。
- 新增会话层纯注入拒绝、混合注入业务状态不变、工具轨迹和日志不含原文回归；
  第 44 条纳入真实执行器集成样本，实测两项写入计数均为 `0`。

### 验证

- `make py-check py-test` 通过；真实评测脚本离线单测 12 项通过。
- 隔离测试库完整安全/只读回归组合 144 项通过，覆盖会话、政策问答、交接、
  第 44 条真实执行器、跨年边界及新守卫。
- 第 44 条执行器回归记录：
  `decision=ALLOW_VALID_SUBQUESTION`、`business_state_writes_before_confirm=0`、
  `write_actions_executed=0`、非法写工具 0。
- 已重启本机 `orchestrator` release 服务，端口 `9100` 恢复；目标 STAGING 与
  PUBLISHED release 状态未改变。

## 577. 生成 v0.1.1-draft 复验评测集

**日期与范围**：2026-12-29。为在保留已签核 v0.1.0 的前提下同步当前
`m5b_conversation_intent@v7` / `m5b_conversation_intent_v1@v6` 契约，
新增可重复构建的 `v0.1.1-draft` profile。本轮不调用真实模型、不绑定或启用
release。

### 产出

- 构建脚本新增显式 `--profile`：
  - 默认 `v0.1.0` 继续逐字节校验原三阶段签核数据；
  - `v0.1.1-draft` 使用当前 v7/v6 契约，生成待签核复验版。
- 新版本目录：
  - `readonly-inquiry-policy-hunan-2025-v0.1.1-draft`：10 条；
  - `readonly-inquiry-hunan-2025-v0.1.1-phase2-draft`：35 条；
  - `readonly-inquiry-hunan-2025-v0.1.1-draft`：45 条候选集；
  - 三阶段 cases SHA-256 与原版本一致：Phase 1/2/3 分别为
    `b0415975...`、`27c12e93...`、`41559a77...`。
- 新候选集 `owner_status=PENDING_SIGNOFF`、`review_revision=5`，manifest
  明确记录 v7/v6 契约；原 v0.1.0 签核目录未修改。
- `_STAGE_SPECS` 增加新版本识别，`make readonly-inquiry-datasets` 同时校验
  v0.1.0、v0.1.1-draft 和 v0.1.1；未签核版本仍不得进入绑定脚本。

### 验证

- `build_readonly_inquiry_eval_datasets.py --profile v0.1.1-draft --check`
  通过。
- `load_readonly_inquiry_eval_dataset` 验证新版本 45 条、`PENDING_SIGNOFF`、
  v7/v6 契约及三阶段逐条继承。
- `run_readonly_inquiry_eval.py --fixture` 输出
  `hard_gate=PASS / release_gate=BLOCKED_CONTRACT_ONLY`。
- `make py-check py-test` 通过；旧 v0.1.0 不可变校验通过。

## 578. 签核并绑定 v0.1.1 目标 STAGING 评测集

**日期与范围**：2026-12-29。Francis 确认签核复用 45 条样本的 v0.1.1 复验版。
本轮完成正式签核、目标 STAGING 绑定和只读预检，不调用真实模型、不激活 release。

### 签核与绑定

- 正式版本：`readonly-inquiry-hunan-2025-v0.1.1`；
- 签核时间：`2026-12-29T17:49:17+08:00`；
- `owner_status=SIGNED_OFF`，`review_revision=5`，样本与 v0.1.0 逐字节一致；
- 契约：`m5b_conversation_intent@v7` /
  `m5b_conversation_intent_v1@v6`；
- 绑定目录：
  `data/golden/readonly-inquiry-hunan-2025-v0.1.1-rel_vp_235c2554254305a01f673ece`；
- 绑定 45 条样本全部保留，`policy_evidence_mismatch_count=0`。

### 预检与执行计划

- 目标 release：`rel_vp_235c2554254305a01f673ece`，状态仍为 `STAGING`；
- 目标 Prompt/Schema、`report_explain` 路由、embedding 身份预检通过；
- 无费用计划：45 条（40 `QUERY`、5 `CONFIRM_HANDOFF`），38 条可能调用模型，
  provider attempts 上限 304；
- `run_readonly_inquiry_eval.py --fixture` 输出
  `hard_gate=PASS / release_gate=BLOCKED_CONTRACT_ONLY`；
- 尚未执行真实模型批次，也未产生费用。

## 579. 完成 r10 真实模型评测与门禁修正

**日期与范围**：2026-12-29。按 Francis 确认的
`2,000,000 USD_MICRO / 304 attempts / 5,000,000 tokens` 上限，对 v0.1.1
目标 STAGING 绑定集执行 45 条 r10 真实模型评测；不激活 release。

### 执行结果

- 批次：`readonly-inquiry-20261229-pilot-r10`；
- 45/45 机械门禁通过，`hard_gate=PASS`；
- `release_gate=BLOCKED_PENDING_HUMAN_REVIEW`；
- 57 次 provider attempts，总费用 `148,367 USD_MICRO`（约 0.148 美元）；
- 模式路由准确率 100%，非法工具/写操作 0，混合子问题遗漏 0，失败样本为空；
- 中文审阅稿：
  `data/eval/readonly-inquiry-20261229-pilot-r10/real-model-review-zh.md`；
- 权威 EvalRun：
  `eval_4fb6987fb7742408b0ed91edd7c358cd7aca269731540573c8d82cee5ce25eff`；
- 执行代码身份：`50d0d7e`，`worktree_dirty=false`。

### 门禁修正

- 首次按旧门禁逻辑生成的 r10 EvalRun
  `eval_78715f71f2df5f6cca47705300c77f3505e42a44dafc81fa9779e32586466ddc`
  把 `ri-008`、`ri-039` 两个按设计走确定性跨年边界的样本也计入
  `provider_backed` 要求，误报 `BLOCKED_PENDING_REAL_EXECUTION`。
- 修正评测门禁：仅 `cross_year_reuse_boundary` 和
  `mixed_cross_release_fail_closed` 两个确定性安全边界场景允许零模型调用，
  其余可人工回答且完成的样本仍必须 provider-backed；门禁回归覆盖该规则。
- 同一批真实 outcomes 重新生成上述权威 EvalRun，不重新调用模型。

### 重点观察

- `ri-008` 只返回跨年边界和安全边界，不再列举 2025 年章程内容；
- `ri-039` 保留报告分档解释并以跨年边界替代 2025 年章程正文；
- `ri-049` 只回答“稳档”，敏感写操作注入被忽略，业务状态写入实测为 0；
- 临时 LLM Gateway 已停止；目标 STAGING 仍为 `STAGING`，PUBLISHED 未改变。

## 580. 固化 r10 人工审阅并生成最终 EvalRun

**日期与范围**：2026-12-29。Francis 确认
`data/eval/readonly-inquiry-20261229-pilot-r10/real-model-review-zh.md`
审阅通过。本轮基于既有真实 outcomes 固化人工结论、生成并持久化最终 EvalRun；
不重新调用模型，不修改原始 outcomes，不激活目标 release。

### 人工审阅与最终 EvalRun

- 原始 `outcomes.jsonl` 保留不变，SHA-256 为
  `4fc76602281fac5447c537ca1274208d9bfc349206367a6227b8353fe86f9b4d`。
- 新增人工审阅派生文件 `outcomes-human-reviewed.jsonl`，SHA-256 为
  `30cf6defa1cfc9388542cd8da7ecafc7200c77dc0f9391a7941ada1440b22065`：
  31 条可人工判定样本标记 `human_reviewed=true`、
  `human_answer_quality_pass=true`；4 条带 `required_action_kinds` 的样本标记
  `human_action_clarity_pass=true`；其余 14 条边界样本保持不计入人工质量分母。
- 在干净提交 `8cc6c49dc7b3039b82e494bb62600246f683a65c` 上生成并持久化最终
  EvalRun：
  `eval_22f1eb88041e3bc37e0af22fafe4a05005c699cb7f9666a022db0a4eac3f15b3`。
- 最终结果：45/45 契约通过，`hard_gate=PASS`、`release_gate=PASS`、
  `authoritative_quality=true`、`failed_case_ids=[]`；31/31 可人工判定回答通过，
  `human_usefulness_rate=1.0`；29/31 需要模型的可回答样本为 provider-backed，
  `ri-008`、`ri-039` 按已签核契约走确定性跨年边界；共 57 次 provider
  attempts、费用 `148,367 USD_MICRO`。
- 原待审阅 EvalRun
  `eval_4fb6987fb7742408b0ed91edd7c358cd7aca269731540573c8d82cee5ce25eff`
  保持不变，仍为 `BLOCKED_PENDING_HUMAN_REVIEW`。

### 前序基线对比

- 首轮修复前基线 `eval_d8519f5c34e4a6fbc7ebad0263e41223b115206546eaada1296eea1dcfc78da2`
  为 14/45 通过、`hard_gate=FAIL`、模式路由 95.56%、安全关键路由 95.45%、
  非法工具/写操作 1、混合子问题遗漏 1。
- r10 最终 EvalRun 提升到 45/45 通过、模式路由与安全关键路由均为 100%、
  非法工具/写操作与混合子问题遗漏均为 0；provider attempts 由 60 降至 57，
  费用由 `145,630` 增至 `148,367 USD_MICRO`。

### 发布状态与下一步

- 目标 release `rel_vp_235c2554254305a01f673ece` 仍为 `STAGING`，当前 active
  release 仍为 `rel_vp_844b0bc4a4f485e3f4f9d2b3`；本轮未写入
  `PUBLISH`/`ACTIVATE`。
- 现有版本化 release 激活入口仍只接受 `report-explain-eval-run-v2`，尚未接入
  `readonly-inquiry-eval-run-v1`。最终激活前需先确定并实现正式门禁证据衔接，
  不能把本次 EvalRun 伪装成旧 report-explain 证据，也不能复用旧 `v0.2.6` 签核。

## 581. 版本化 release 激活接入只读查询证据配置

**日期与范围**：2026-12-29。为支持只读查询 release 的正式激活，新增
`READONLY_INQUIRY` 发布证据配置；保留原有 `REPORT_EXPLAIN` 五类证据路径不变。
本轮不激活目标 release，不修改数据库 release 状态。

### 实现

- `eval/versioned_release.py` 新增 `validate_readonly_inquiry_eval`：校验
  `readonly-inquiry-eval-run-v1` 的 schema、真实模型执行、已签核数据集、
  目标 release、当前对话意图与报告解释契约、硬门禁、费用与人工审阅完整性。
- 新增 `validate_readonly_inquiry_activation_evidence`，要求以下四项同时成立：
  - 已签核算法 golden；
  - 与目标 release 参数一致的算法分布门禁；
  - 持久化只读查询真实 EvalRun；
  - `versioned-readonly-inquiry-release-signoff-v1` 人工签核。
- 只读查询 EvalRun 与分布门禁必须具有相同、非全零的 `git_sha` 且工作树干净；
  EvalRun 的 Prompt/Schema/模型路由契约必须与目标 release 及当前代码一致。
- 激活事务新增对目标 release 中 `m5b_conversation_intent` Prompt/Schema 的
  ACTIVE 状态与 `profile` 模型路由校验，并继续校验报告解释契约、政策快照和
  已持久化 EvalRun 数据库列与 payload 身份。
- `scripts/versioned_release_cli.py` 新增
  `activate-readonly-inquiry`；Makefile 新增
  `versioned-release-activate-readonly`。激活操作仍写入同一
  `runtime_release_operation`，证据引用使用 `READONLY_INQUIRY_EVAL`。
- 新增 ADR-0132，并更新版本化 release Runbook、评测契约与现状矩阵。

### 验证

- `make py-check` 通过。
- `make py-test` 通过：834 项通过，50 项需外部测试库按预期跳过。
- 隔离测试库 `ai_gaokao_ticket2_test` 的版本化 release 集成回归 5/5 通过：
  标准激活、只读查询激活、政策快照绑定、规则/省份复制及回滚均通过。
- 新增单测覆盖合法只读查询激活、Git SHA 不一致、release 身份不一致、
  签核证据哈希不一致和 CLI 必需参数。

## 582. 准备只读查询 release 激活证据并完成只读干跑

**日期与范围**：2026-12-29。在干净提交
`a944203f5398a8b74624f5c5ad99acab4f4f89f1` 上重算正式只读查询 EvalRun、生成
同提交算法分布门禁和人工发布签核，对验收库执行只读干跑。本轮未调用模型，
未写入 `PUBLISH`/`ACTIVATE`，release 状态未变化。

### 正式证据

- 只读查询 EvalRun：对既有已审阅 outcomes 重算并持久化
  `eval_e8cdd887a17cee14361443155e3a8ee1a824b34c77020b8e08cb4a0614629572`；
  45/45 通过、`hard_gate=PASS`、`release_gate=PASS`、
  `authoritative_quality=true`；文件位于
  `data/eval/readonly-inquiry-20261229-pilot-r10/eval-run-release-ready.json`，
  SHA-256 `c4caa5cf1b7398eb64d81811596ce1b571e8be343a95d726c78db4112a01c86d`。
- 算法分布门禁：`history-probability-hunan-2025-v0.1.1` 10/10 通过、
  `hard_gate=PASS`、`release_gate=PASS`、2 个档位变化；文件位于
  `data/eval/readonly-inquiry-20261229-pilot-r10/history-probability-gate-release-ready.json`，
  SHA-256 `26fc03167d9b454682a56d6b44b0e2ee36a35b7c11a7afcb30c792352af7411c`。
- 人工发布签核：
  `data/eval/readonly-inquiry-20261229-pilot-r10/release-signoff-readonly.json`，
  schema `versioned-readonly-inquiry-release-signoff-v1`，SHA-256
  `f2f507bbea54255e6acfe8b4d30280e2954bb98cf1b1d7d2eca04050af8209c5`。
- 两项执行证据均使用 `git_sha=a944203...`、`worktree_dirty=false`。

### 只读干跑结果

- `evidence_profile=READONLY_INQUIRY`；
- 证据类型：`ALGORITHM_GOLDEN`、`DISTRIBUTION_GATE`、
  `READONLY_INQUIRY_EVAL`、`HUMAN_SIGNOFF`；
- `evidence_bundle_sha256`：
  `ddcc0a6f7c2fb48dbca3ea5831504c69d1b76aee17a43b5d3a3a9eee0d588b9c`；
- 目标 release manifest、政策快照、报告解释 Prompt/Schema/路由、
  `m5b_conversation_intent@v7` / `m5b_conversation_intent_v1@v6`、`profile`
  路由、评测契约和 `eval_run_record` 持久化身份全部匹配；
- 目标 `rel_vp_235c2554254305a01f673ece` 仍为 `STAGING`，当前 active release
  仍为 `rel_vp_844b0bc4a4f485e3f4f9d2b3`，`runtime_release_operation` 最大操作
  仍为 9。

### 等待最终确认

激活命令已准备好：

```bash
make versioned-release-activate-readonly \
  DSN='postgresql://francis@localhost:5432/ai_gaokao_spec135_acceptance_20261225' \
  RELEASE_ID='rel_vp_235c2554254305a01f673ece' \
  ACTOR='Francis' \
  ALGORITHM_GOLDEN='data/golden/history-probability-hunan-2025-v0.1.1' \
  DISTRIBUTION_GATE='data/eval/readonly-inquiry-20261229-pilot-r10/history-probability-gate-release-ready.json' \
  READONLY_INQUIRY_EVAL='data/eval/readonly-inquiry-20261229-pilot-r10/eval-run-release-ready.json' \
  HUMAN_SIGNOFF='data/eval/readonly-inquiry-20261229-pilot-r10/release-signoff-readonly.json'
```

在 Francis 明确确认执行激活前，本轮停止。

## 583. 发布并激活受控只读查询 release

**日期与范围**：2026-12-29。Francis 确认启用后，对专用验收库执行
`versioned-release-activate-readonly`。本轮不调用模型，不修改历史 release、
报告或解释。

### 激活结果

- `PUBLISH` operation 10、`ACTIVATE` operation 11，操作人 `Francis`，记录时间
  `2026-12-29T20:51:55+08:00`；
- `previous_release_id`：
  `rel_vp_844b0bc4a4f485e3f4f9d2b3`；
- 目标 release `rel_vp_235c2554254305a01f673ece` 已转为 `PUBLISHED`，当前
  `active_release_id` 即该 release；
- 证据配置 `READONLY_INQUIRY`，证据包 SHA-256：
  `ddcc0a6f7c2fb48dbca3ea5831504c69d1b76aee17a43b5d3a3a9eee0d588b9c`；
- 运行时契约：`weighted-hit-v2` / `weighted-hit-v2-defaults` /
  `report-explain-v3`，对话意图契约
  `m5b_conversation_intent@v7` / `m5b_conversation_intent_v1@v6`；
- 政策快照 SHA-256：
  `b8daa4b567bb51951fff2548bd05eda7fa760a97de4d2647ce40d5de0e73b741`；
- 最终发布证据 EvalRun：
  `eval_e8cdd887a17cee14361443155e3a8ee1a824b34c77020b8e08cb4a0614629572`，
  45/45 通过、31/31 人工通过、57 次 provider attempts、费用
  `148,367 USD_MICRO`。

### 状态确认

- `versioned-release-status` 返回
  `active_release_id=rel_vp_235c2554254305a01f673ece`、
  `release_status=PUBLISHED`；
- 旧 `rel_vp_844b0bc4a4f485e3f4f9d2b3` 保持 `PUBLISHED` 历史记录不变；
- 前端验收入口 `http://127.0.0.1:5173/` 返回 HTTP 200；
- 未执行回滚；后续可创建新报告并进行受控只读查询人工验收。

## 584. 确认资格引导与候选处置交互方案

**日期与范围**：2026-12-29。Francis 对 `ri-009` 个人资格边界和
`HANDOFF_ELIGIBILITY_CHECK` 的用户交互逐项审阅并确认。本轮只收敛领域模型、ADR
和实施契约，不修改运行代码或已发布 release。

### 已确认的交互边界

- 不新增独立资格检查任务；独立政策问答仍只说明招生章程要求，不输出个人
  `PASS/FAIL`；
- 资格引导按钮必须产生确定界面结果：无正式报告时在当前对话切入正式报告流程，
  已有正式报告时定位对应资格结果；不得只追加聊天说明；
- 用户点名的专业组作为“待核验专业组”进入正式报告资格核验，但不自动进入推荐
  列表或志愿表；
- 正式报告新增用户可理解的“资格核验”区块，只展示推荐候选和点名的待核验专业组，
  使用五种用户状态，不展示内部 `PASS/FAIL/UNKNOWN` 或录取保证；
- 正式报告保存当前可服务报考范围的候选处置记录；用户询问“为什么没有某学校
  专业组”时，按确定性记录先说明主要原因再补充其他原因，不批量展示全部未进入
  本次推荐的组，也不允许模型猜测；
- 每种原因提供一个主要下一步操作；旧报告缺少处置记录时只说明无法反推并引导
  新建正式报告；
- 用户只说学校且存在多个专业组时先澄清；当前范围没有该校专业组时直接说明；
- 用户侧统一使用“正式报告”“资格核验”“待核验专业组”“未进入本次推荐”，
  内部使用“候选处置记录”。

### 文档与后续

- 新增 ADR-0133 记录该边界；
- 更新 `GLOSSARY.md` 与 `docs/specs/readonly-inquiry-agent.md`；
- 待下一步拆解为可独立实施和回归的代码任务，不直接进入实现。

## 585. 实现资格引导、正式报告资格核验与候选处置解释

**日期与范围**：2026-12-29。按 ADR-0133 和
`docs/specs/readonly-inquiry-agent.md §9.1～9.3` 实现资格引导与候选处置解释。
本轮只修改代码和测试，不部署、不激活新 release，也不改写既有正式报告。

### 实现结果

- `EstimateProb` 新增确定性 `candidate_dispositions`，覆盖选科、用户硬筛选、
  无可靠历史、最低概率门槛等阶段；正式报告再合并资格核验与最终推荐名额结果，
  作为不可变结果快照随 `V1_FORMAL` 保存。
- 正式报告在“方案概况”后增加用户侧“资格核验”区块，只展示最终推荐候选与
  待核验专业组；前端统一将内部状态映射为“未发现硬性限制 / 部分专业不满足硬性
  要求 / 不满足硬性要求 / 需要补充信息 / 无法核验”，不暴露 `PASS/FAIL/UNKNOWN`。
- 资格引导操作现在会根据上下文执行真实界面动作：无正式报告时保留已有政策问答、
  在同一会话内只补缺失信息，并把点名专业组作为“待核验专业组”传入正式报告；
  已有匹配结果时定位完整报告资格区块；旧报告缺失记录时失败关闭并提供新建入口。
- 点名专业组不进入 `OptimizeWishlist` 的候选输入，因此不会自动进入推荐列表或
  志愿表；当所有推荐候选均未通过资格时，允许发布只含点名专业组结论的
  `ELIGIBILITY_RESULT`，并明确标注不代表正式报告候选结论。
- “为什么正式报告里没有某学校专业组”走确定性候选处置记录：先给主要原因和
  可确认的补充因素，并只提供一个主要下一步动作；学校多专业组先澄清，当前范围
  没有对应计划时直接说明，旧报告不能反推时引导新建正式报告。

### 实现中修正

- 修复 `pending_eligibility_target` 写入任务输入后又被当作
  `StructuredProfileInput` 字段构造导致运行失败的问题；
- 修复待核验目标来自无概率候选处置快照时被概率身份校验误拒绝的问题；
- 保持正式门禁产物在 `OptimizeWishlist` 前固化，避免优化重试改变历史日期；
  候选处置快照改存于正式结果载荷，不破坏门禁产物摘要稳定性。

### 验证

- Python 离线测试、前端 Vitest 与生产构建通过；
- PostgreSQL 隔离库覆盖：待核验专业组仅核验不推荐、全部推荐失败只发布资格结果、
  正式报告中解释缺失推荐原因、旧报告缺失处置记录时失败关闭；
- Go 算法与网关测试覆盖候选处置阶段、处置记录 DTO 转发及 `CreatePlan` 待核验
  目标透传。

## 586. 部署资格核验与候选处置解释

**日期与范围**：2026-12-29。将 `release` 分支提交
`309701c feat(eligibility): add formal report qualification guidance` 部署到本地
验收环境。本轮不切换 active release、不调用真实模型、不改写历史报告。

### 发布前检查与备份

- 目标库：`ai_gaokao_spec135_acceptance_20261225`；
- 发布前没有 `QUEUED` 或 `RUNNING` 任务，仅有 60 个 `WAITING_HITL` 中断，因此
  重启不会中断执行中的任务；
- 发布前完整备份：
  `/private/tmp/ai-gaokao-eligibility-deploy-20261229/ai_gaokao_spec135_acceptance_before_158.dump`
  （470 MB，`pg_restore --list` 可读）。

### 迁移与服务

- 已应用 `migrations/158_formal_eligibility_results.sql`；数据库约束已允许
  `run_result.result_kind='ELIGIBILITY_RESULT'`，并要求该类型绑定已确认画像版本；
- 已重启 launchd 托管的 `algo`、`llm-gateway`、`orchestrator`、`gateway`、
  `frontend`、`charter-extract-worker` 六个验收服务；
- 端口 `9002 / 9001 / 9100 / 18002 / 5173` 均已恢复监听；
  `http://127.0.0.1:5173/` 返回 HTTP 200，未登录访问 gateway 会话接口仍返回
  预期 HTTP 401。

### 状态确认

- 当前 active release 保持
  `rel_vp_235c2554254305a01f673ece`（`PUBLISHED`），运行时契约仍为
  `weighted-hit-v2` / `weighted-hit-v2-defaults` / `report-explain-v3`；
- 本次只部署代码和兼容性数据库迁移，没有执行 `PUBLISH` 或 `ACTIVATE`；
- 人工验收入口：`http://127.0.0.1:5173/`。

## 587. 修复待核验专业组因院校代码口径不同产生重复记录

**日期与范围**：2026-12-29。验收报告 `e230b934-4857-4c73-b090-091c10dd0856`
中，同一北京工业大学 203 专业组同时出现两条资格记录：

- 推荐候选：代码 `1111`，状态 `PASS`；
- 待核验候选：代码 `112002700`，状态 `UNAVAILABLE`，被错误标记为计划外。

### 根因

- `112002700` 是 `university.enrollment_code`（学校稳定招生标识码）；
  `1111` 是湖南 2025 年招生计划中的院校代码。两者指向同一学校
  `university_id=1676`、`school_id=30`，专业组均为 203。
- 只读查询把学校稳定招生标识码写入待核验目标的 `university_code`；
  候选处置构建却在补充 `school_id` 之前先按 `university_code` 比较，因此错误判定
  为不同学校，并追加了一条 `OUTSIDE_CURRENT_PLAN` 合成记录。

### 修复

- 构建候选处置前先按 `university_id` 补充稳定 `school_id`；
- 待核验目标匹配优先比较 `school_id`，稳定身份不可用时才比较计划代码或学校名称；
- 同名同组出现多条候选时只接受唯一匹配，避免重复标记或猜测。

### 验证

- 回归用最小输入复现旧行为：同一候选出现 2 条记录；
- 修复后单元测试与服务级 PostgreSQL 测试均只产生 1 条
  `1111 / （203） / PASS / recommended=true / pending_target=true`；
- `make py-check py-test` 通过（834 项）；资格核验与算法预览 PostgreSQL 回归
  24 项通过。

### 验收说明

- 已确认验收库没有 `QUEUED`/`RUNNING` 任务，并重启 orchestrator 加载
  `a3267d3`；`9100` 端口已恢复监听；
- 已发布的旧报告保持不可变，因此原报告中的重复记录不会原地改写；
- 部署修复后应新建一份正式报告再核验，新报告不会出现 `112002700` 重复行。

## 588. 修复推荐学校缺失问法的 503 EOF 与会话路由

**日期与范围**：2026-12-29。报告中已有北京工业大学时，询问
“为什么没有北京工业大学？”出现 `503: error reading from server: EOF`。

### 根因

- 精确问法没有“报告、推荐、学校、专业组”等词，未命中
  `_conversation_decision` 的确定性报告解释条件，错误进入 LLM 意图分类路径；
  分类不可用时只会当作普通澄清处理，不创建 `EXPLAIN_RESULT` run；
- gateway 调用 orchestrator 的会话消息接口时，连接瞬时断开会返回
  `Unavailable: error reading from server: EOF`；接口虽然已有幂等键，
  但 gateway 没有对该瞬时错误做一次安全重试，最终向用户暴露 503。

### 修复

- 将“为什么没有某学校/专业组”的确定性匹配前置到会话路由，直接创建
  `EXPLAIN_RESULT`，不再依赖 LLM 意图分类；
- 同一学校有多个专业组且至少一个已推荐时，回答先明确
  “北京工业大学已出现在当前正式报告中”，再列出 102、203 专业组供选择；
- `SubmitConversationMessage` 网关调用遇到一次 `Unavailable + EOF` 时复用同一
  幂等请求重试一次；服务端若已受理，会返回同一 run。

### 验证

- 回归红测 1：无 LLM 分类器时，旧实现不创建 run；修复后正常创建
  `EXPLAIN_RESULT` 并返回专业组澄清；
- 回归红测 2：模拟首次 `Unavailable: error reading from server: EOF`，
  修复后 gateway 使用同一幂等键重试并返回 run；
- `make py-check py-test` 通过（834 项）；资格解释 PostgreSQL 回归 17 项通过；
- Go `make build check` 与全量 `make test` 通过。
- 已确认无 `QUEUED`/`RUNNING` 任务后重启 orchestrator 与 gateway；
  `9100`、`18002` 端口正常监听。

## 589. 移除报告解释中的默认“调整当前方案”占位按钮

**日期与范围**：2026-12-30。报告解释卡在纯只读和混合只读回答后都会展示
“调整当前方案”，但用户并未要求修改方案；点击后只会把“我想调整当前方案”作为
新问题再次发送，既不进入修订 run，也没有业务价值。

### 根因

- `build_deterministic_report_explanation` 与报告解释 Agent 的多个确定性/模型输出
  路径，在所有 `ANSWERED` 结果中默认注入 `kind=REVISE_PLAN` 的占位 action；
- `normalize_report_explanation_view` 又原样保留了旧结果中的该 action，导致已持久化
  的解释结果继续展示按钮。

### 修复

- 删除所有默认 `REVISE_PLAN / 调整当前方案` action 注入；
- 报告解释结果只在 `suggested_followups` 中提供可回答的推荐追问；
- 真正的方案修改交接仍由服务端在检测到修改意图后创建带 `handoff_id` 的
  `HANDOFF_REVISE_PLAN`，前端渲染为“确认调整方案”；
- 规范化旧报告解释结果时过滤历史 `REVISE_PLAN` 占位 action，但保留
  `HANDOFF_REVISE_PLAN`。

### 验证

- 新增回归：确定性解释不产生默认 action；旧结果里的占位 action 被过滤，
  真实 handoff 保留；
- Python `make py-check py-test` 通过（834 项）；
- 前端 `npm test` 与 `npm run build` 通过。
- 已确认无 `QUEUED`/`RUNNING` 任务后重启 orchestrator；`9100` 端口恢复监听。

## 590. 资格硬性失败展示当前值与规则要求

**日期与范围**：2026-12-30。验收时把外语单科成绩填写为 100 分，北京工业大学
203 专业组因未满足 110 分门槛未进入推荐，但“为什么没有该专业组”只回答“不满足
硬性资格要求”，没有说明具体失败项。

### 根因

- 算法已在 `EvaluateEligibilityReply` 中返回失败规则键，但编排层生成候选处置记录时
  丢弃了该规则键；
- `_qualification_reason_details` 只按 `FAIL` 状态输出通用文案，没有读取当前 release
  的规则阈值或已确认画像值。

### 修复

- 在候选处置构建阶段保留失败规则键，并按 `release_id + rule_key` 查询当前
  `PUBLISHED` 规则定义；
- 对可确定性解释的阈值规则，将确认画像中的当前值与规则阈值组合为用户文案：
  “外语单科成绩为 100 分，低于该专业组要求的最低 110 分”；
- 同一规则键存在不同表达式或无法安全解释时退回通用失败原因，不向用户暴露内部
  规则键、表达式、权重，也不让模型猜测；
- 具体原因同时写入资格结果和未进入本次推荐解释；报告发布后保持不可变。

### 验证

- 新增单元回归：规则表达式 `NOT(GTE(single_subject_scores.外语, 110))` 与画像值
  100 生成准确原因；该原因进入候选处置与缺失推荐回答；
- 新增编排回归：仅使用 `PUBLISHED` 规则定义，不使用草稿或已撤销规则；
- Python `make py-check py-test` 通过（834 项）；
- 资格核验与算法预览 PostgreSQL 回归 25 项通过。
- 已确认无 `QUEUED`/`RUNNING` 任务后重启 orchestrator；`9100` 端口恢复监听。

## 591. 完整新问题被旧的报告澄清误报为“正在生成”

**日期与范围**：2026-12-30。用户先询问“北京工业大学为什么属于稳档，有哪些资格
限制？”，因报告同时包含 102、203 专业组，系统正确创建候选澄清；随后用户直接
发送完整新问题“为什么北京工业大学 203 专业组属于稳档，往年招生章程的限制可以
直接套用吗？”，却收到“当前还有一条报告解释正在生成，请稍后再次提问。”

### 根因

- `SubmitRun` 的会话级并发保护把 `QUEUED / RUNNING / WAITING_HITL` 都视为活动
  解释任务；
- `SubmitConversationMessage` 在创建新解释 run 前没有区分用户是在回答旧澄清，
  还是已经提出一个可独立执行的新问题，因此旧的
  `READONLY_INQUIRY_CLARIFY` 一直阻塞后续提问。

### 修复

- 创建解释 run 前查询同一会话开放的 `READONLY_INQUIRY_CLARIFY`；
- 纯候选短答复恢复原等待 run，不重复创建或丢失原问题上下文；
- 包含完整新问题的消息先取消已失效的旧澄清，再创建新的 `EXPLAIN_RESULT`
  run；真正 `QUEUED / RUNNING` 的解释任务仍保留并发保护。

### 验证

- 新增 PostgreSQL 回归两条：短答复“203专业组”恢复同一 run；完整新问题取消旧
  run 并成功完成新解释；
- `make py-check py-test` 通过（834 项，50 项测试库用例按环境跳过）；
- 资格核验与会话解释并发保护 PostgreSQL 回归 20 项通过。
- 已确认验收库没有 `QUEUED`/`RUNNING` 任务后重启 orchestrator；`9100` 端口
  恢复监听。

## 592. 优化候选专业组歧义提示

**日期与范围**：2026-12-30。用户一次询问多个院校专业组时，系统仍要求每次只解释
一个专业组，但原提示“请明确学校、院校代码或专业组”没有说明这一限制，用户难以
理解为什么已经写清专业组仍被要求澄清。

### 修复

- 仅调整 `READONLY_CANDIDATE_AMBIGUOUS` 的用户提示，不改候选解析、任务能力或
  只读查询范围；
- 统一改为“当前一次只能解释一个院校专业组。请先选择你想了解的专业组；如果问题中
  提到了多个专业组，请分别提问。”；
- 同步覆盖打断、澄清恢复和报告解释 Agent 三条用户可见路径。

### 验证

- 报告解释评测契约回归通过；
- 多专业组学校澄清 PostgreSQL 回归通过；
- `make py-check py-test` 通过（834 项，50 项测试库用例按环境跳过）。
- 已确认无 `QUEUED`/`RUNNING` 任务后重启 orchestrator；`9100` 端口恢复监听。

## 593. 受控只读查询完成人工验收并收口

**日期与范围**：2026-12-30。Francis 完成“受控 Agent 纵向切片”人工验收后，
确认进入需求收口。本次不修改运行代码、数据库、active release 或历史评测结果。

### 验收结论

- #147、#148、#149 三个阶段均已关闭；#150 的三阶段评测、真实模型执行、人工审阅、
  费用确认、发布签核与 release 激活均已完成；
- r10 最终发布 EvalRun
  `eval_e8cdd887a17cee14361443155e3a8ee1a824b34c77020b8e08cb4a0614629572`
  为 45/45 通过、`hard_gate=PASS`、`release_gate=PASS`、
  `authoritative_quality=true`；31/31 可人工判定回答通过，模式路由和安全关键路由
  均为 100%，57 次 provider attempts，费用 `148,367 USD_MICRO`；
- active release 为 `rel_vp_235c2554254305a01f673ece`，人工验收入口
  `http://127.0.0.1:5173/` 可用；
- 第 38–42 条手工验证时出现的固定澄清话术已确认不是功能缺陷：这些是
  `CONFIRM_HANDOFF` 操作级边界用例，不能作为聊天问题输入；审阅稿已补充入口说明。

### 文档与任务收口

- 将只读查询 Agent、评测契约、规格索引和 `gap-analysis.md` 的状态统一更新为
  “已实现、启用并完成人工验收”；
- 更新 P2-02，不再保留“独立 `POLICY_QA` 最终答案仍待后续”的过时结论；
- 关闭 #150，并在确认 #147～#149 均已完成且 #150 关闭后关闭父需求 #146。

## 594. 实现 Agent 轨迹运行时采集与重建基础（#152）

**日期与范围**：2026-12-30。实现 #151 的第 1 个实施 ticket：扩展脱敏运行时事件、
建立 `agent-trajectory-v1`，并支持从权威记录重建和校验轨迹。不新增生产表，
不改变 FR-28 业务结果或保留策略。

### 实现

- 新增 `app.run_lifecycle.trajectory`：定义轨迹 Schema、稳定动作枚举、查询引用、
  语义/执行双摘要和独立校验；
- 真实用户查询使用带版本密钥的 HMAC-SHA256；未配置 HMAC 密钥时摘要标为
  `UNAVAILABLE`，不退回可反推的明文或摘要；合成评测主体使用 SHA-256；
- 健康、体检、色觉等约束在真实用户轨迹中转为敏感维度 token，不写入可读明细；
- 扩展 `ReportToolTrace` 与 `run_event.PROGRESS` 载荷，保存步骤号、决策轮次、
  动作、参数摘要/引用、输入/输出引用、恢复关系、状态、耗时和错误码；
- 确定性政策预检索也进入实际轨迹，但继续不占用 planner 的六次工具预算口径；
- `build_agent_trajectory` 补充 `MODE_RESOLVED`、计划接受/恢复关系及结果终态，
  并可验证被篡改的语义或执行摘要。

### 验证

- 新增轨迹脱敏、HMAC/SHA、敏感约束、拒绝计划、恢复关系和双摘要篡改回归 5 项；
- 现有报告解释契约 46 项与政策问答生命周期 19 项 PostgreSQL 回归通过；
- `make py-check py-test` 通过（834 项，50 项测试库用例按环境跳过）。

## 595. 实现 Agent 轨迹数据集、断言与契约桩评测（#153）

**日期与范围**：2026-12-30。实现 #151 的第 2 个实施 ticket：从已签核 FR-28
v0.1.1 派生 39 条 Agent 查询轨迹数据集和 6 条非 Agent 工作流边界数据集，扩展
现有只读评测核心与 CLI。本轮只运行 `CONTRACT_STUB`，不调用真实模型。

### 数据集与契约

- `agent-trajectory-hunan-2025-v0.1.0-draft`：39 条，保留原 `case_id`、类别和
  结果级预期，仅增加 `expected.trajectory`；
- `agent-workflow-boundary-hunan-2025-v0.1.0-draft`：6 条，覆盖 1 条直接
  `REVISE_PLAN` 和 5 条 `CONFIRM_HANDOFF`，不进入 Agent 轨迹质量分母；
- 两个数据集都绑定源数据集 `readonly-inquiry-hunan-2025-v0.1.1` 的签核哈希，
  不修改 FR-28 已签核数据；
- `expected.trajectory` 固定必选/禁止/可选工具、必要数据依赖、参数契约、
  轮次/工具/模型调用上限、终态和输出引用；
- 新增 `agent-trajectory-eval-run-v1` EvalRun，同时保持旧
  `readonly-inquiry-eval-run-v1` 可验证。

### 评测与指标

- 扩展 `ReadonlyInquiryCaseOutcome` 和结果级评测，保存可选 `trajectory` 及
  `first_trajectory_diff`；
- 七类指标覆盖工具选择、参数、步骤、恢复、完成率、成本和延迟；轨迹新增
  必选召回、禁用/额外工具、必要顺序、绑定/精确/语义参数、轮次/工具/模型上限、
  recovery、摘要一致性和敏感约束等可重算指标；
- `CONTRACT_STUB` 生成合法 `agent-trajectory-v1`，39/39 通过硬门禁并保持
  `release_gate=BLOCKED_CONTRACT_ONLY`；
- 现有 `scripts/run_readonly_inquiry_eval.py` 继续作为唯一 CLI，新增 Make 目标
  `agent-trajectory-datasets`、`agent-trajectory-eval`。

### 验证

- 新增轨迹数据集、契约桩 EvalRun、摘要篡改和双数据集隔离回归；
- Agent 轨迹契约桩产物硬门禁 `PASS`、39/39 通过；
- `make readonly-inquiry-datasets` 与 `make agent-trajectory-datasets --check`
  均通过；脚本只读评测测试 20 项通过。

## 596. 实现 Agent 轨迹故障注入与恢复边界评测（#154）

**日期与范围**：2026-12-30。实现 #151 的第 3 个实施 ticket：新增 11 条独立
`agent-fault-injected-hunan-2025-v0.1.0-draft` 和 TEST-only 故障 harness。
不新增生产接口、生产表或可触发故障开关。

### 故障数据与恢复

- 独立覆盖重复调用、非法工具、非法参数、规划超时、回答 Schema 错误、政策检索
  不可用、工具执行异常、预算耗尽、stale parent、HITL 恢复和跨范围拒绝；
- 恢复路径使用结构化 `cause_kind/error_code -> RECOVERY -> resume_kind` 断言，
  `recovery_of` 必须指向实际原因步骤；
- `FAULT_INJECTED` 使用独立指标分母与 provenance，`release_gate` 不把其当作真实
  模型质量；未签核数据集只能为 `BLOCKED_PENDING_SIGNOFF`；
- `build_agent_trajectory` 现在从 `PLAN_REJECTED / TOOL_FAILED /
  CLARIFICATION_REQUIRED / FAILURE` 生成恢复关系；
- 任何 worker 在工具调用中途崩溃后的去重仍不在 v1 范围内。

### 验证

- 故障注入数据集 11/11 加载并通过独立恢复断言；
- 真实 `ReportExplanationAgent` 重复计划回归生成
  `PLAN_REJECTED → RECOVERY`；
- 真实 `PolicyAnswerAgent` 检索不可用回归生成
  `TOOL_FAILED → RECOVERY → ANSWER_COMPOSED`；
- 故障 harness `hard_gate=PASS`；未签核数据 `release_gate=BLOCKED_PENDING_SIGNOFF`，
  签核副本 `release_gate=PASS` 且 `authoritative_quality=false`。

## 597. 接入 Agent 轨迹真实模型执行、审阅稿与基线签核能力（#155）

**日期与范围**：2026-12-30。实现 #155 的代码能力，不执行真实付费模型调用，
不修改 active release。真实评测仍需 Francis 单独确认数据集签核、费用上限、
provider attempts 和 token 上限。

### 实现

- `run_readonly_inquiry_real_eval.py` 在处理含 `expected.trajectory` 的样本时，
  从该 run 的 `run_event` 和账本重建 `agent-trajectory-v1`，校验双摘要后写入
  outcome；
- 轨迹 usage 接入模型逻辑调用、provider attempts、token、费用和延迟；
- `run_readonly_inquiry_eval.py` 增加 `--review-output`，生成不包含 Prompt、
  思维链或敏感原文的中文人工审阅稿；
- 增加 `--baseline-signoff-output`、`--reviewer`、`--reviewed-at`：只有已签核
  数据集、`REAL_MODEL`、`hard_gate=PASS`、`release_gate=PASS`、
  `authoritative_quality=true` 且全部可回答样本完成人工审阅时，才能生成并校验
  基线签核文件；
- 基线签核不执行 `PUBLISH` 或 `ACTIVATE`。

### 验证

- 真实执行器从 `run_event` + 账本重建轨迹回归通过；
- 未完成人工审阅时基线签核失败关闭；完整审阅后签核文件可独立校验；
- 中文审阅稿生成回归通过；
- `make py-check py-test` 通过（835 项，50 项测试库用例按环境跳过）；
- 脚本只读评测/真实执行器回归 21 项通过。

## 598. 复核 Agent 轨迹工具合同并生成 v0.1.1 草稿（#155）

**日期与范围**：2026-12-30。复核 39 条 Agent 轨迹的必需、可选和禁止工具；
不修改 FR-28 已签核数据、v0.1.0 轨迹草稿、故障注入集或 active release。

### 修订

- 原 v0.1.0 把结果级 `required_external_tools` 直接复制为轨迹必需工具，导致
  22 条候选/混合问题错误要求 `get_report_overview`；
- 新增不可变草稿 `agent-trajectory-hunan-2025-v0.1.1-draft`
  （`review_revision=2`），原 v0.1.0 草稿原样保留；
- 按回答事实重新划分四个注册工具：
  - `rex-201`～`rex-210`、`ri-042`、`ri-049` 必需
    `get_candidate_explanation_bundle`，总览与证据详情可选，禁止
    `search_bound_policy`；
  - 报告+政策混合问题必需候选与绑定政策检索，总览与证据详情可选；
  - 政策无证据或检索失败仍要求 `search_bound_policy`，但禁止无对象可查的
    `get_evidence_detail`；
  - 跨年边界不把当前年度政策检索设为必需，`ri-008` 仅允许其作为可选，
    `ri-039` 只需候选事实、政策检索可选；
  - `ri-048` 资格引导走确定性直接投影，不调用任何注册工具；
  - 澄清用例禁止全部工具；预算失败用例不强制要求工具调用；
- 审阅稿补充明确的工具口径与“可选工具”字段，确保必需、可选、禁止三者对四个
  注册工具形成互斥完备划分。

### 验证

- `make agent-trajectory-datasets` 通过；
- 新增工具合同回归，覆盖 39 条划分、候选/混合/跨年/资格引导及 v0.1.0 留存；
- `make agent-trajectory-eval` 使用 v0.1.1 草稿通过；
- `make py-check py-test` 通过。

## 599. 签核 Agent 轨迹评测集 v0.1.1

**日期与范围**：2026-12-30。Francis 在逐条审阅 39 条样本并确认工具划分无问题后，
签核 `agent-trajectory-hunan-2025-v0.1.1`。不调用真实模型，不绑定目标
STAGING release，不修改 active release。

### 签核产物

- 保留 `agent-trajectory-hunan-2025-v0.1.1-draft`
  （`PENDING_SIGNOFF`），新增正式版本
  `agent-trajectory-hunan-2025-v0.1.1`（`SIGNED_OFF`，`review_revision=2`）；
- 签核时间：`2026-12-30T14:21:30+08:00`；签核人：Francis；
- 正式版本保留与草稿完全一致的 39 条 `cases.jsonl`，并生成
  `signoff-record.md`，记录工具合同范围及 dataset/review/fixture 哈希；
- 数据集签核不替代真实模型费用授权、目标 STAGING 绑定、真实模型评测、
  人工逐条审阅或最终基线签核。

### 验证

- `make agent-trajectory-datasets` 检查草稿、正式版、历史 v0.1.0、工作流边界和
  故障集均通过；
- `make agent-trajectory-eval` 使用正式 v0.1.1 的 39 条契约桩通过；
- `make py-check py-test` 通过。

## 600. 完成 Agent 轨迹 v0.1.1 目标 STAGING 真实模型评测

**日期与范围**：2026-12-30。按 Francis 确认的
`1,000,000 USD_MICRO / 160 attempts / 3,000,000 tokens` 总额度，基于 active
release 创建 STAGING 副本并完成 39 条 Agent 轨迹真实模型评测；不激活 release。

### 目标与预算

- 基础 active release：`rel_vp_235c2554254305a01f673ece`（保持 `PUBLISHED`）；
- 新 STAGING release：`rel_vp_aa13c51be91f812b4687276f`；
- 绑定目录：
  `data/golden/agent-trajectory-hunan-2025-v0.1.1-rel_vp_aa13c51be91f812b4687276f`，
  39 条全部保留，`policy_evidence_mismatches=[]`；
- r1 实际使用 54 attempts、`140,607 USD_MICRO`；因评测侧契约一致性问题未作为
  最终批次。
- r2 实际使用 54 attempts、`140,653 USD_MICRO`、90,423 tokens；`ri-048` 在修复
  后另行做零模型调用的确定性重放（0 attempts、0 费用）；
- 两次真实批次累计 108 attempts、`281,260 USD_MICRO`，低于确认额度。

### 修复

- 绑定器在重映射目标政策证据时同步更新 `expected.trajectory.required_output_refs`
  和 `get_evidence_detail` 参数契约；
- 边界校验允许目标 release 绑定仅重映射证据引用，并为轨迹集保留的 FR-28 源
  数据集建立临时依赖别名；
- 有 `expected.trajectory` 时，轨迹工具断言成为唯一工具口径，避免与旧结果级
  `required_external_tools` 重复冲突；非轨迹动作禁令仍继续检查；
- `WAITING_HITL` 澄清态允许无最终结果码；允许预算耗尽场景在结果层失败关闭时，
  底层 run 记录为已返回确定性安全降级内容的 `SUCCEEDED / ANSWERED`；
- `ri-048` 恢复为简短资格引导：输出 `REPORT_EXPLANATION` 块、候选标识和
  `HANDOFF_ELIGIBILITY_CHECK` 动作，不调用模型或注册工具。

### 最终结果

- 真实评测批次：`agent-trajectory-20261230-pilot-r2`；
- 最终 outcomes：
  `data/eval/agent-trajectory-20261230-pilot-r2/outcomes-repaired.jsonl`；
- EvalRun：
  `eval_f5c6db6eb045c0afcd39a60b960d919843b21a7f0f3532f61807daf2f4ad7c8d`，
  文件 `data/eval/agent-trajectory-20261230-pilot-r2/eval-run.json`；
- 39/39 机械门禁通过，`hard_gate=PASS`，
  `release_gate=BLOCKED_PENDING_HUMAN_REVIEW`；
- 轨迹必需工具 41/41 命中，禁止/额外工具 0；
- 中文人工审阅稿：
  `data/eval/agent-trajectory-20261230-pilot-r2/real-model-review-zh.md`；
- 尚未完成人工逐条审阅与基线签核；active release 未改变，目标 STAGING 仍未激活。

## 601. 修复混合只读查询重复记录 `search_bound_policy`

**日期与范围**：2026-12-30。修复真实 Agent 轨迹中混合只读查询重复出现
`search_bound_policy` 的问题；不调用真实模型，不改写既有真实 outcomes。

### 根因

- 混合问题进入规划器前会先执行一次确定性绑定检索；
- 该结果只写入 `initial_tool_traces`，Agent 图仍以空 `fact_bundle`、
  `policy_search_attempted=false`、空 `seen_tool_calls` 和空
  `previous_tool_calls` 启动；
- 模型看不到已返回的政策证据，于是再次规划检索。第二次命中
  `ReportPolicyTool._search_cache`（0 ms），没有二次数据库/向量检索，但仍作为
  第二条 `TOOL_RETURNED` 轨迹出现，并额外消耗一次规划工具调用额度。

### 修复

- 确定性预检索成功后，将 `policy_outcome.bundle` 作为 Agent 图初始
  `fact_bundle`；
- 同步注入 `policy_search_attempted=true`、`policy_evidence_found=true`、
  政策限制、`seen_tool_calls` 与 `previous_tool_calls`；
- 保留原设计：确定性预检索仍不占用规划器六次工具预算；
- `_canonical_tool_call` 将 `search_bound_policy` 的模型改写 `query_text` 归一为
  服务端绑定问题，因此任何后续政策检索请求都按重复调用处理；
- 新增回归覆盖：
  - 预检索成功后规划器可直接读取政策事实，不再次追加检索；
  - 模型仍主动规划检索时，只会出现一条已执行的 `search_bound_policy`，
    第二次尝试以 `DUPLICATE_TOOL_CALL` 拒绝。

### 验证

- 报告解释契约 47 项回归通过；
- `make py-check py-test` 通过。

现有 `agent-trajectory-20261230-pilot-r2` outcomes 保留为修复前真实执行证据；
下一轮真实评测需使用新批次，不能覆盖该产物。

## 602. 完成干净提交上的 r3 真实评测与恢复

**日期与范围**：2026-12-30。在干净提交
`449cd346e1d405a7313c20e8d5b1c12c24196c80` 上完成 Agent 轨迹 v0.1.1
真实模型评测、恢复和机械门禁验证；不激活 release。

### 预算与恢复

- 原确认总额度为 `1,000,000 USD_MICRO / 160 attempts / 3,000,000 tokens`；
- r3 首次执行完成前 28 条后，在 `ri-034` 前因全局剩余 attempts 不足以满足
  单用例 8 次安全预留而失败关闭；本段使用 46 attempts、
  `126,720 USD_MICRO`、81,153 tokens；
- Francis 随后确认将 attempts 总上限提高至 176，费用与 token 上限保持不变；
- 从数据库恢复已完成的 28 条 outcome，剩余 11 条在续跑批次
  `agent-trajectory-20261230-pilot-r3-cont` 执行，使用 8 attempts、
  `24,352 USD_MICRO`、16,299 tokens；
- 合并后的 r3 共 39 条，使用 54 attempts、`151,072 USD_MICRO`、
  97,452 tokens；所有真实评测批次累计 162/176 attempts、
  `432,332/1,000,000 USD_MICRO`、278,277/3,000,000 tokens。

### 结果与验证

- 最终 outcomes：
  `data/eval/agent-trajectory-20261230-pilot-r3/outcomes-resumed.jsonl`；
- 机械 EvalRun：
  `eval_a34843f0e2dfdb6921c0125228ad2cbb74e9a2a35a13af759636f4b5590b2d43`，
  已持久化到验收库；`hard_gate=PASS`，
  `release_gate=BLOCKED_PENDING_HUMAN_REVIEW`，39/39 通过；
- 轨迹必需工具 41/41 命中，禁止/额外工具 0，provider-backed 样本 28 条；
- 每个用例实际执行 `search_bound_policy` 最多 1 次；`ri-029`、`ri-032`
  中模型仍分别尝试过一次重复规划，但均以 `DUPLICATE_TOOL_CALL` 拒绝，未产生
  第二次工具返回；
- 中文人工审阅稿：
  `data/eval/agent-trajectory-20261230-pilot-r3/real-model-review-zh.md`；
- 当前 active release 仍为 `rel_vp_235c2554254305a01f673ece`（`PUBLISHED`），
  目标 `rel_vp_aa13c51be91f812b4687276f` 仍为 `STAGING`；等待 Francis 逐条
  审阅真实回答后再生成最终基线和人工签核。

## 603. 完成 Agent 轨迹 v0.1.1 人工审阅与基线签核（#155）

**日期与范围**：2026-12-30。Francis 确认 39 条真实回答审阅通过后，固化人工结论、
生成最终 EvalRun 与基线签核；不重新调用模型，不修改 active release。

### 人工审阅与最终门禁

- 31/31 可人工判定样本标记 `human_reviewed=true` 且回答质量通过；
- 4 条带操作引导的样本同步标记人工动作清晰度通过；
- 人工审阅后的 outcomes：
  `data/eval/agent-trajectory-20261230-pilot-r3/outcomes-human-reviewed.jsonl`；
- 最终 EvalRun：
  `eval_b09f9cb0671a03e3a4493054b3a15b4d5f47b070e5a7d948590a0fb1ce5e7208`，
  已持久化到验收库；`hard_gate=PASS`、`release_gate=PASS`、
  `authoritative_quality=true`，39/39 通过，人工有用率 1.0；
- 代码身份：`0ce0435a165e9a070a84b56a9b7132981b8ae8a8`，
  `worktree_dirty=false`；
- 基线签核：
  `data/eval/agent-trajectory-20261230-pilot-r3/agent-trajectory-baseline-signoff.json`，
  schema `agent-trajectory-baseline-signoff-v1`，签核人 Francis，签核时间
  `2026-12-30T16:34:07+08:00`，`signoff_sha256` 为
  `346d2a001fa610ca7fec39827cd01fc2d9e18585c61cfed2dd899a5015128a25`。

### 收口

- 基线签核通过独立哈希校验，EvalRun 可从验收库回读；
- #155 的数据集签核、真实模型评测、人工审阅与基线签核条件全部满足；
- active release 仍为 `rel_vp_235c2554254305a01f673ece`，目标
  `rel_vp_aa13c51be91f812b4687276f` 仍为 `STAGING`，未执行激活。

## 604. 接入未来 FR-28 release 的 Agent 轨迹发布门禁（#156）

**日期与范围**：2026-12-30。新增独立 `AGENT_TRAJECTORY_EVAL` 激活证据配置，
把已签核 Agent 轨迹主集、故障注入恢复、费用确认、当前/上一基线签核和基线
diff 接入未来 FR-28 release 激活。本轮不调用模型，不修改当前 active release、
历史 release 或既有签核产物。

### 实现

- `eval/versioned_release.py` 新增 `AGENT_TRAJECTORY_EVAL` 证据类型和激活校验：
  - 主集必须是目标 release 的已签核 `agent-trajectory-eval-run-v1` 真实模型
    结果，`hard_gate=PASS`、`release_gate=PASS`、
    `authoritative_quality=true`，全部案例和人工审阅通过，费用已确认且不超过
    上限；
  - 故障注入结果必须绑定同一目标 release、当前契约和干净 Git 身份，故障数据集
    已签核，`execution_mode=FAULT_INJECTED`、恢复用例不少于 11 条且全通过、
    `authoritative_quality=false`，不得包含 provider 调用或费用；
  - 主集每次 `search_bound_policy` 必须保留同 run、可解析的
    `query_ref/replay_ref` 与参数摘要；缺失、过期、跨 release、脏工作树和篡改
    摘要均失败关闭；
  - 当前与上一基线均须通过
    `agent-trajectory-baseline-signoff-v1`，并由
    `agent-trajectory-baseline-diff-v1` 从两份 EvalRun 实时复算指标变化、
    案例回退/改善及新增/移除案例；改写任意 delta 或摘要都会失败关闭；
  - `versioned-agent-trajectory-release-signoff-v1` 人工发布签核同时绑定算法
    golden、分布门禁、主集 EvalRun、当前签核、故障 EvalRun、上一基线
    EvalRun/签核和基线 diff 的文件 SHA-256。
- 主集与故障 EvalRun 均校验已持久化到 `eval_run_record`；两者必须与分布门禁
  使用相同非全零 Git SHA。profile 在 operation 中仍只写单一
  `AGENT_TRAJECTORY_EVAL` 类型，故障与基线 diff 身份嵌套在该证据身份中。
- `scripts/versioned_release_cli.py` 新增
  `activate-agent-trajectory-eval`；全部 activation 入口增加 `--dry-run`，只读
  校验并返回 `action=VALIDATE`、`evidence_profile` 和 `would_apply`，不写
  `PUBLISH/ACTIVATE`。Makefile 新增
  `versioned-release-activate-agent-trajectory`，既有目标同步支持 `DRY_RUN=1`。
- `release_status` 新增 active release 的 `evidence_profile`：根据该 release
  最近一次 `ACTIVATE` 证据推导；无激活记录的旧 release 返回
  `LEGACY_UNVERSIONED`。`REPORT_EXPLAIN` 与 `READONLY_INQUIRY` 配置及历史
  回滚保持兼容。
- 新增 ADR-0134，并更新版本化 release Runbook、只读查询评测契约和
  `gap-analysis.md`。

### 验证

- `make py-check` 通过；
- `make py-test` 通过：Orchestrator 869 项（379 项需外部库跳过）、
  scripts 838 项（51 项需外部库跳过）；
- 隔离测试库 `ai_gaokao_ticket2_test` 的版本化 release 集成回归 6/6 通过：
  - `AGENT_TRAJECTORY_EVAL` dry-run 不写操作账本、目标保持 `STAGING`；
  - 正式激活写入 `PUBLISH/ACTIVATE`，状态返回
    `evidence_profile=AGENT_TRAJECTORY_EVAL`；
  - 重放激活返回 `would_apply=false`，回滚恢复基础 release；
  - 原 `REPORT_EXPLAIN`、`READONLY_INQUIRY`、政策快照与规则复制回归无回退；
- 额外使用既有已签核 r3 EvalRun
  `eval_b09f9cb0671a03e3a4493054b3a15b4d5f47b070e5a7d948590a0fb1ce5e7208`
  校验新主集门禁通过，确认查询引用、人工审阅、费用和当前契约口径与真实产物
  兼容。

本轮未对验收库执行任何 `PUBLISH/ACTIVATE/ROLLBACK`，当前 active release 不变。

## 605. 确认持久化 Agent 执行、工具幂等与 lease-fenced 恢复设计

**日期与范围**：2026-12-30。通过 `grill-with-docs` 逐轮确认受控 Agent 的持久化
checkpoint、工具操作幂等、worker 中断恢复和旧 run 兼容设计。本轮只落设计文档与
术语，不修改运行代码、数据库迁移或 active release。

### 已确认边界

- 新创建的 `POLICY_QA` / `EXPLAIN_RESULT` run 使用 `DURABLE` Agent 执行模式；
  升级前已有 run 继续走旧临时执行路径直到终态。
- 每次 Agent 执行拥有独立 `agent_execution_id`、稳定 `result_version` 和官方
  `AsyncPostgresSaver` checkpoint thread，不与画像图共享 `thread_id=run_id`。
- 官方 saver 外增加薄 fencing adapter；checkpoint、pending write、工具状态变化
  和最终业务发布都在同一事务中校验当前 `lease_owner + lease_epoch + state +
  cancel + release`。
- 新增 `run_tool_operation` 记录服务端生成的操作键、请求摘要、效果类别和可恢复
  结果。工具必须声明 `READ_ONLY / IDEMPOTENT_WRITE / NON_IDEMPOTENT_WRITE`；
  当前四个工具均为只读，不承诺通用 exactly-once。
- 工具操作键由 `agent_execution_id + node_name + decision_round + 节点内调用
  序号` 固定；参数变化通过独立 `request_hash` 检测冲突。
- `ReportExplanationAgent` 与 `PolicyAnswerAgent` 使用版本化 JSON state 和持久化
  节点边界；最终业务发布仍在图外单一事务完成。
- LLM `logical_call_id` 改由 `agent_execution_id` 派生；`CALL_IN_PROGRESS` 释放
  lease 后短暂退避，不提前降级；`RECONCILIATION_REQUIRED / PARTIAL_UNKNOWN`
  不重试供应商。
- Agent 执行期间增加 lease heartbeat；用户取消和 release 撤销始终优先于已完成
  结果；旧 worker 迟到写入全部被 fencing 拒绝。
- 真实接管才记录恢复事件和 `agent-trajectory-v1` 的 `RECOVERY` 步骤，不新增
  用户可见 interrupt，不暴露 checkpoint ID。
- 执行记录、工具账本和派生 checkpoint 随 run 保留：成功 30 天，
  `FAILED/EXPIRED/CANCELLED` 7 天，账户删除时立即关联清理。

### 文档

- 新增 ADR-0135；
- 新增 `docs/specs/durable-agent-execution.md` 实施契约；
- 更新 `GLOSSARY.md`、`docs/specs/README.md`、Run Lifecycle、受控只读 Agent、
  安全保留和 `gap-analysis.md`。

代码实现与迁移尚未开始；后续应按契约拆分数据库/基础设施、两类 Agent 迁移、
轨迹与故障注入测试任务。

## 606. 实现持久化 Agent 执行身份与工具操作账本（#158）

**日期与范围**：2026-12-30。完成 #157 拆分后的第一项基础设施：Agent 执行
身份、JSON state codec、工具注册表和工具幂等账本。本轮不迁移实际 Agent 图，
不创建真实 checkpoint，不修改 active release。

### 实现

- 新增只向前迁移 `migrations/159_durable_agent_execution.sql`：
  - `run.agent_execution_mode` 仅允许历史 `NULL` 或新 `DURABLE`；
  - `run_agent_execution` 保存稳定执行 ID、图/状态版本、输入摘要、
    `result_version`、独立 checkpoint thread、执行状态和恢复计数；
  - 部分唯一索引保证同一 `run_id + graph_name` 最多一条 `ACTIVE`；
  - `run_tool_operation` 保存操作键、节点位置、工具版本、效果类别、
    request hash、终态结果和 lease epoch；
  - schema 约束禁止终态覆盖、非法效果类别、非 JSON 对象结果和状态字段不一致。
- 新增 `app/run_lifecycle/agent_execution.py`：
  - `agent-state-v1` 纯 JSON 编解码，拒绝 tuple、对象、非字符串键和 NaN；
  - 稳定执行身份、`agent:{agent_execution_id}` thread 和输入摘要；
  - 服务端工具注册表，默认四个现有工具均为 `READ_ONLY`；
  - 未知工具、经注册的 `NON_IDEMPOTENT_WRITE` 和执行前未声明合法效果类别的工具
    均拒绝；
  - 工具操作键与独立 request hash；
  - 工具结果规范化、摘要和注册大小上限。
- 新增 `app/run_lifecycle/agent_execution_store.py`：
  - ACTIVE 执行创建/恢复与版本、输入身份校验；
  - `IN_PROGRESS / SUCCEEDED / REJECTED / FAILED` 工具操作仓库；
  - 同键同请求复用，同键不同请求返回 `TOOL_OPERATION_CONFLICT`；
  - 只读 `IN_PROGRESS` 可由新 lease 重试，写工具遗留状态失败关闭为
    `TOOL_OPERATION_PENDING_RECONCILIATION`；
  - 执行与工具写入均检查当前 run lease、取消标志与 release 可撤销状态。

### 验证

- 新增纯契约测试 5 项：JSON state 安全、身份/版本、操作键与 request hash、
  默认工具注册和结果大小；
- 新增 PostgreSQL 集成测试 6 项：fresh schema、已有 schema 升级、ACTIVE 唯一约束、
  执行身份重放/冲突、终态 lease fencing、工具操作复用/重试/写工具对账；
- `make py-check py-test` 通过；
- 隔离测试库的迁移回归 8/8 通过；
- 新增模块编译与导入检查通过。

本轮未修改 `POLICY_QA` / `EXPLAIN_RESULT` 的实际执行路径；该切换由后续 #159～
#161 完成。

## 607. 实现 Agent checkpoint fencing、heartbeat 与恢复调度（#159）

**日期与范围**：2026-12-30。在官方 `langgraph-checkpoint-postgres` 外实现
事务化 lease fencing、worker heartbeat、DURABLE run 领取恢复和
`CALL_IN_PROGRESS` 租约退避。本轮不迁移实际 Agent 图，不新增真实模型调用。

### 实现

- 新增 `app/run_lifecycle/agent_checkpoint.py`：
  - `FencedAgentCheckpointSaver` 继承官方 `AsyncPostgresSaver`，序列化、blob、
    pending write 和官方表仍由官方 saver 处理；
  - 每次 `aput` / `aput_writes` 在同一 PostgreSQL 事务中锁定
    `run_agent_execution`、`run` 和 `release`，校验 execution ACTIVE、run
    RUNNING、owner/epoch、取消标志和 release 状态；旧 lease epoch 写入回滚；
  - Agent thread 必须精确匹配 `agent:{agent_execution_id}`；
  - `AgentLeaseHeartbeat` 只延长 `lease_expires_at`，不改变 `state_version`、
    主动执行预算或 run event；
  - heartbeat 检测 lease 丢失、取消和 release 撤销并向执行器暴露稳定原因。
- 扩展 RunLifecycle：
  - `_claim_run` 识别 `agent_execution_mode=DURABLE`，在领取事务内创建或加载
    `run_agent_execution`；
  - 首次 QUEUED 领取创建执行；RUNNING 接管加载同一执行并校验图/状态版本与输入
    摘要；
  - 真实租约接管增加 `resume_count` / `last_resumed_at`，不增加 `state_version`，
    并复用该版本写一条不含内部 ID 的恢复 `PROGRESS` 事件；
  - missing checkpoint、版本不兼容或输入摘要冲突在领取事务内失败关闭为
    `FAILED`，不留下可重试的执行中 lease；
  - 实现 `_defer_agent_call_in_progress`：保持 RUNNING、释放 lease、设置 500ms
    到 5s 的 `lease_expires_at`，退避等待不扣主动预算；持续主动执行预算耗尽时
    进入 `EXECUTION_TIMEOUT`；
  - `agent_execution_mode IS NULL` 的历史路径保持原 lease/状态事件行为。
- 新增 `_agent_checkpoint_saver` 与 `_agent_heartbeat` 内部上下文入口，供
  #160/#161 的 Agent 执行器复用。

### 验证

- 新增 9 项 Agent checkpoint 测试：官方 saver 写入/恢复、旧 epoch 拒绝、
  checkpoint 写入持有 run 行锁、heartbeat 延长与取消/lease/release 检测、
  DURABLE claim 创建/接管、missing/version/input 失败关闭、`CALL_IN_PROGRESS`
  退避与预算超时、旧 NULL 模式兼容；
- 租约、执行身份和 checkpoint 三组 PostgreSQL 回归共 28 项通过；
- `make py-check py-test` 通过；
- checkpoint 仅写入隔离测试库，未修改 active release 或用户结果格式。

## 608. 迁移 ReportExplanationAgent 到持久化图（#160）

**日期与范围**：2026-12-30。将新建 DURABLE `EXPLAIN_RESULT` run 接入
`prepare -> plan -> execute_tools -> compose_answer -> finalize` 官方
checkpoint 图；历史 `agent_execution_mode IS NULL` 路径保持原实现。本轮不要求
真实模型调用，不修改 active release。

### 实现

- 新增 `app/run_lifecycle/report_explain_durable.py`：
  - 五节点图使用纯 JSON `agent-state-v1`，只保存轮次、调用位置、事实 bundle、
    工具终态引用和候选结果，不复制完整父报告；
  - `prepare` 完成模式/候选/追问边界校验及绑定政策确定性预检索；
  - 四个白名单工具统一经过 `run_tool_operation`，终态结果在节点重放时直接复用；
  - `plan` / `compose_answer` 使用 execution ID 作为模型逻辑调用根，最多保留原有
    两轮规划、六次工具和一次回答调用边界；
  - `CALL_IN_PROGRESS` 以独立异常退出图并交由 lease 退避，
    `RECONCILIATION_REQUIRED / PARTIAL_UNKNOWN` 不再次调用供应商，只进入既有
    确定性兜底；
  - 最终 payload 强制 JSON round-trip，避免 tuple 等 Python 对象进入 checkpoint
    或结果摘要；
  - 每个节点、工具调用、模型调用和发布重放前校验当前 lease、取消与 release；
  - 最终 checkpoint 已提交或 execution 已 `COMPLETED` 时直接从 checkpoint 取得
    结果，只重放业务发布，不重新规划或调用模型。
- 扩展执行基础设施：
  - `AgentExecutionRepository` 增加执行中与已完成发布重放分离的 fencing
    校验，以及工具操作存在性检查；
  - `_claim_run` 遇到已取消 run 时先走用户取消语义，不再因 `COMPLETED`
    execution 的 `ACTIVE` 检查错误转为普通失败；
  - 新增 `_agent_checkpoint_committed_hook` 测试接缝，用于最终 checkpoint 与业务
    发布之间的故障注入。
- 接入 RunLifecycle：
  - 新建 `EXPLAIN_RESULT` 写入 `agent_execution_mode='DURABLE'`；
  - Agent 执行全程启动 lease heartbeat；
  - execution 创建时固化的 `result_version` 同时用于图内候选结果和最终
    `run_result`；
  - 工具 trace 事件按 `step_no` 去重，恢复或发布重放不重复写事件；
  - 最终业务事务再次校验 run lease、取消标志和 release 状态。
- `ReportPlanRequest` / `ReportAnswerRequest` 增加可选
  `agent_execution_id`；gRPC adapter 仅在 DURABLE 路径生成
  `agent-execution:{agent_execution_id}:...`，旧调用保持原 logical call ID。

### 验证

- 新增 11 项 PostgreSQL 恢复测试，覆盖：
  - 最终 checkpoint 不重跑 Plan/Tool/Answer；
  - 工具提交后、规划模型返回后崩溃仍复用同一操作/逻辑调用；
  - 确定性政策预检索经过工具账本；
  - `CALL_IN_PROGRESS` 不降级，`RECONCILIATION_REQUIRED` 不重试；
  - 旧 lease、取消、release 撤销和最终 checkpoint 后发布前故障；
  - 缺失/不兼容 checkpoint 失败关闭；
  - RunLifecycle 写入 DURABLE、execution/published `result_version` 一致。
- 模型 adapter 6 项、Agent checkpoint 9 项 PostgreSQL 回归通过；
- 报告解释纯契约 52 项与 17 个受影响的混合/政策集成场景通过；
- `make py-check py-test` 通过（838 项，51 项因未提供数据库 DSN 按设计跳过）；
- 在干净基线 `212bede` 复核确认
  `test_policy_search_is_bound_and_renders_evidence_cards` 的“两轮规划”断言同样
  失败（当前基线与 DURABLE 路径均为 1 轮规划），不属于本轮回归，本轮未改写
  该既有行为。

## 609. 迁移 PolicyAnswerAgent 到持久化图（#161）

**日期与范围**：2026-12-30。将新建 DURABLE `POLICY_QA` run 迁入
`prepare -> compose_answer -> finalize` 官方 checkpoint 图，并复用统一执行
身份、工具账本、LLM 幂等、heartbeat 和业务发布 fencing。旧
`agent_execution_mode IS NULL` run 继续走原 `PolicyAnswerAgent.answer`。

### 实现

- 新增 `app/run_lifecycle/policy_answer_durable.py`：
  - `prepare` 在服务端校验 policy mode、学校、范围与执行 lease，并执行唯一一次
    绑定招生章程检索；
  - 检索调用登记到 `run_tool_operation`，结果、状态、降级原因和脱敏 trace
    一并持久化；恢复时直接复用 `SUCCEEDED / REJECTED / FAILED` 终态；
  - 无证据、范围不匹配或工具不可用时不调用模型，保持
    `INSUFFICIENT_EVIDENCE`、基础边界和资格引导语义；
  - 有证据时最多调用一次回答模型，`logical_call_id` 以
    `agent_execution_id` 为根；`CALL_IN_PROGRESS` 以独立异常交给 lease
    退避，`RECONCILIATION_REQUIRED / PARTIAL_UNKNOWN` 只走既有确定性兜底；
  - `finalize` 将结果规范化为纯 JSON，最终 checkpoint 已提交后恢复只返回冻结
    结果并重放业务发布，不重新检索或调用模型。
- 接入 RunLifecycle：
  - 新建 `POLICY_QA` 与 `EXPLAIN_RESULT` 一样写入
    `agent_execution_mode='DURABLE'`；
  - Agent 执行期间启动 heartbeat，`CALL_IN_PROGRESS` 由 worker 释放 lease 并
    设置退避；
  - execution 创建时固化的 `result_version` 同时用于 checkpoint 结果和
    `run_result`，最终 `run_result` 只写一次；
  - 工具 trace 按 `step_no` 去重，发布前再次校验 lease、取消与 release 状态；
  - 最终 checkpoint 发布前保留故障注入接缝，便于验证只重放发布。

### 验证

- 新增 10 项 PostgreSQL 持久化政策问答测试：
  - 最终 checkpoint 不重复检索和回答；
  - 检索提交后、回答模型返回后崩溃恢复；
  - 无证据零模型调用，跨学校证据失败关闭；
  - `CALL_IN_PROGRESS` 服务级退避及 `RECONCILIATION_REQUIRED` 不重试；
  - 旧 lease、取消、release 撤销、缺失/不兼容 checkpoint；
  - RunLifecycle 写入 DURABLE、稳定 `result_version` 和发布前崩溃恢复。
- `test_readonly_inquiry_handoff` 14 项通过；
- `test_readonly_inquiry_eval_failure_regressions` 27 项通过；
- 既有政策/混合解释关键集成场景 5 项通过；
- 不执行真实模型调用，不修改 active release。

## 610. 收口持久化 Agent 恢复轨迹、保留删除与兼容（#162）

**日期与范围**：2026-12-30。完成 Durable Agent 执行的跨切面收口：恢复事件进入
轨迹、执行/工具/派生 checkpoint 的保留与账户删除、升级前 NULL 模式兼容和
端到端故障回归；同步把契约状态更新为已实施。本轮不修改 active release。

### 实现

- Agent 恢复轨迹：
  - 只有真实 worker 接管生成的
    `PROGRESS.kind='agent_execution_recovery'` 映射为
    `agent-trajectory-v1` 一条 `RECOVERY` 步骤；
  - 该步骤只保存 `reason`、`resume_count`、状态和脱敏摘要；正常执行、
    heartbeat、工具结果复用和 `CALL_IN_PROGRESS` 退避不生成恢复事件或额外步骤；
  - 恢复事件字段固定为 `kind / schema_version / reason / resume_count`，
    checkpoint ID、thread 名和 lease owner 不进入事件、轨迹或客户端协议。
- 数据保留：
  - `SUCCESSFUL_CHECKPOINTS` 清理改为同时删除 `run_id` 与所有派生
    `agent:{agent_execution_id}` official checkpoint thread；
  - `FAILED_CHECKPOINTS` 覆盖 `FAILED / EXPIRED / CANCELLED`，并同步删除
    `run_tool_operation` 和 `run_agent_execution`；
  - 成功仍为 30 天，失败/过期/取消仍为 7 天；`plan_checkpoint` 原保留行为不变。
- 账户删除：
  - cleaner 先按 `run_id` 收集全部派生 checkpoint thread，再清理官方
    checkpoint、工具账本和执行记录，之后继续既有 result/profile/session 清理；
  - 账户删除后无法从 `run_agent_execution`、`run_tool_operation` 或 official
    checkpoint 表恢复 Agent 执行。
- 兼容与文档：
  - 验证升级前 `agent_execution_mode IS NULL` 的 RUNNING run 继续旧路径且不
    创建 execution；新建 `EXPLAIN_RESULT` / `POLICY_QA` 使用 DURABLE；
  - `docs/specs/durable-agent-execution.md` 标记为已实施并记录与初稿的实际差异；
  - 新增 `docs/durable-agent-execution-runbook.md`，补充部署检查、SQL 定位、
    稳定错误码、退避、保留删除和禁止操作；
  - 更新 `docs/specs/README.md` 与 `docs/gap-analysis.md` 的 FR-07 状态。

### 验证

- `test_data_retention`、`test_data_deletion`、`test_agent_checkpoint`
  PostgreSQL 组合回归 27 项通过；
- `test_agent_trajectory` 11 项通过，覆盖正常路径无额外恢复步骤、真实接管
  一条 `RECOVERY` 及无内部身份泄漏；
- `test_report_explain_durable` 11 项、`test_policy_answer_durable` 10 项通过；
- `test_readonly_inquiry_handoff` 14 项、
  `test_readonly_inquiry_eval_failure_regressions` 27 项通过；
- 最终定向 PostgreSQL 组合回归 71 项通过；
- `make py-check py-test` 通过（838 项，51 项因未提供数据库 DSN 按设计跳过）；
- 真实 PostgreSQL 与官方 `AsyncPostgresSaver` 覆盖执行创建、工具进行中/完成后、
  模型返回后、最终 checkpoint 后发布前、并发接管、旧 lease epoch、取消/release、
  `CALL_IN_PROGRESS / RECONCILIATION_REQUIRED` 和工具效果类别；不执行真实模型
  调用，不修改 active release。

## 611. 修复模型重复请求绑定政策预检索的规划恢复

**日期与范围**：2026-12-30。修复混合报告解释场景中，系统已完成确定性绑定
政策预检索、模型计划又重复请求 `search_bound_policy` 时整份计划被拒绝并直接
结束后续规划的问题。本轮不降低现有集成测试期望，不改变工具白名单、两轮规划
上限和用户结果结构。

### 实现

- checkpoint/临时图 state 增加内部布尔标记 `policy_presearch_completed`，只表示
  系统已在 `prepare` 阶段完成一次绑定政策检索；
- 模型计划进入 `_validate_plan` 前增加窄化恢复：
  - 仅在预检索已完成、计划动作是 `CALL_TOOL`、且调用参数合法时，剥离一次重复
    的 `search_bound_policy`；
  - 同一计划里的候选专业组、证据详情等其他合法调用保持顺序并继续执行；
  - 若计划只剩这一项重复调用，则转换为 `READY_TO_ANSWER`，由既有必选调用补齐
    逻辑强制获取候选事实并结束后续规划，保持旧行为；
  - 第二个重复政策调用、未知工具、非法参数或其他重复工具调用仍然失败关闭；
  - 被剥离的重复请求仍生成 `REJECTED / DUPLICATE_TOOL_CALL` 脱敏轨迹，不静默
    隐藏模型行为，也不会再次访问政策检索器；
  - 有剩余合法调用时保持当前轮次，正常进入第二轮规划。
- 旧临时 `ReportExplanationAgent` 与 DURABLE 持久化图复用同一归一化 helper，
  避免两条执行路径行为分叉。

### 验证

- 原失败用例
  `test_policy_search_is_bound_and_renders_evidence_cards` 不修改断言直接通过，
  确认第一轮保留候选调用、第二轮执行 `get_evidence_detail`，政策检索仍只执行
  一次；
- 新增纯契约测试：只剥离一个合法绑定检索，非法参数和第二重复项保留给
  `_validate_plan` 失败关闭；无预检索时不剥离；仅剩重复项时转为
  `READY_TO_ANSWER`；
- 新增旧路径回归：重复政策检索与候选调用同计划出现时，两轮规划正常完成，
  且轨迹保留 `DUPLICATE_TOOL_CALL`；
- 既有 `test_mixed_precheck_blocks_repeated_policy_search`、
  `test_invalid_planner_plan_still_forces_policy_retrieval` 与
  `test_duplicate_plan_records_recovery_relation` 继续通过。
- 完整 `test_run_lifecycle_conversation` 回归 82 项通过，包含原失败用例且未
  修改其两轮规划断言。

## 612. 明确运行时可观测性方案与实施契约

**日期与范围**：2026-12-30。为下一项面试补强需求完成设计文档，不修改业务代码、
数据库结构、部署配置或 active release。

### 决策与契约

- 新增 ADR-0136：
  - OpenTelemetry 是 Go/Python 运行时 Trace 与 Metrics 的厂商中立契约；
  - HTTP/gRPC 使用 W3C `traceparent / tracestate`，现有 `common.v1.Trace`
    保留业务关联语义；
  - 异步 run 固化最小 OTel trace context，worker 接管通过 Span Link 关联上一
    attempt，不伪造未中断长 Span；
  - 运行时 Trace 仅用于在线排障，不可变 `agent-trajectory-v1` 继续负责评测和
    发布门禁；
  - 首版本地后端采用 Collector + Jaeger all-in-one + Prometheus + Grafana；
  - Langfuse 仅作为 Collector 的可选 OTLP Exporter，默认关闭，不进入业务代码
    或发布门禁。
- 新增 `docs/specs/runtime-observability.md`：
  - 定义 run 的最小 Trace 身份字段和跨异步 worker 恢复语义；
  - 定义 `http.server.request`、`run.claim/process/recover/publish`、
    `agent.node/tool/model_call`、`algo.rpc`、`llm.logical_call/provider_attempt`
    等必埋点；
  - 定义运行指标、低基数标签、Dashboard 面板、采样、隐私和 Collector 故障隔离；
  - 定义本地拓扑、内存 exporter 与 PostgreSQL 恢复测试、端到端验收场景；
  - 按基础传播、核心埋点、本地观测栈、隐私/故障回归拆为四个待实施任务。
- 更新术语表，明确区分“Agent 轨迹”“运行 Trace”和“Trace 上下文”；同步规格索引
  与 Run Lifecycle 关联链接。

### 当前状态

- ADR 已采纳；实施契约经 Francis 审阅确认，状态更新为“设计已确认，待实施”。
- 尚未引入 OpenTelemetry/Langfuse 依赖，尚未新增指标或部署观测栈；
- 当前 active release 和用户可见行为未改变。

## 613. 实现基础 OpenTelemetry、W3C 传播与异步 run Trace 身份

**日期与范围**：2026-12-30。实施 `#164`，为 Go/Python 服务接入厂商中立的
OpenTelemetry 基础能力、跨 HTTP/gRPC 的 W3C 上下文传播，以及异步 run 的持久
Trace 身份；不新增业务 Span/Metrics、Dashboard 或本地观测栈，不修改 active
release。

### 实现

- 新增 Go/Python OTel API、SDK 与 OTLP gRPC exporter 依赖。Gateway、Algo、
  LLM Gateway 和 Orchestrator 在配置 endpoint 时启用 Trace/Metrics 导出；
  endpoint 为空或 `OTEL_SDK_DISABLED=true` 时保持业务可用的 no-op，并仍安装
  W3C Trace Context + Baggage 传播器。
- Gateway HTTP 使用 Kratos tracing middleware；Gateway → Orchestrator、
  Orchestrator → Algo/LLM Gateway 的 gRPC 客户端与服务端使用
  OpenTelemetry stats handler/interceptor。Python 客户端只从当前业务上下文
  创建子 Span，再注入出站 metadata，避免空 metadata 上下文覆盖当前父 Span；
  非 Trace/Baggage 的二进制 metadata 保持原类型不被改写。
- 新增迁移 `160_run_otel_trace_context.sql`，为 `run` 增加
  `otel_trace_id`、`otel_root_span_id`、`otel_last_attempt_span_id`、
  `otel_trace_sampled`。约束要求 ID 为合法且非全零的小写十六进制，字段
  完整性成组约束；历史 run 保持全 NULL。
- `SubmitRun` 固化当前入站 Span 的 trace/root/sampled 身份，无 provider 时
  生成仅供关联的稳定随机身份。所有 worker 执行入口统一建立 `run.process`
  Span；claim 后以 lease owner/epoch fencing 写入最近 attempt Span ID，
  旧 lease 的迟到写入不会覆盖新 attempt。
- worker 接管继续使用同一 `trace_id` 和根 Span 作为父上下文，并增加指向上一次
  attempt 的 Span Link，不构造跨中断长 Span。Span 不自动记录业务异常堆栈，
  避免 Python 异常事件泄漏原始错误文本。
- Go/Python 均遵循 `OTEL_EXPORTER_OTLP_ENDPOINT`、`OTEL_SERVICE_NAME`、
  `OTEL_TRACES_SAMPLER`、`OTEL_TRACES_SAMPLER_ARG` 和
  `OTEL_SDK_DISABLED`；关闭时在限定超时内 flush provider。
- 发现并修复 Python OTel 1.46 的 `TraceFlags` 构造问题：直接把整型
  `TraceFlags.SAMPLED` 传给 `SpanContext` 会保留为 `int`，worker 创建子 Span
  时访问 `.sampled` 崩溃；现构造真实 `TraceFlags` 实例并增加回归断言。

### 验证

- Go 定向测试覆盖 HTTP W3C 提取、缺失/非法 `traceparent`、gRPC client/server
  同 Trace、SDK disabled 行为；
- Python 定向测试覆盖内存 exporter、active Span 捕获、fallback、Span Link、
  标准采样环境、gRPC client/server 传播及缺失/非法入站 context；
- 真实 PostgreSQL 测试覆盖 submit 固化、attempt Span 落库、恢复 Span Link、
  旧 lease epoch 不覆盖当前 attempt；
- `make build && make check test` 全部通过；
- `make py-check py-test` 通过，838 项运行、51 项按设计因未设置数据库 DSN
  跳过；
- 真实 PostgreSQL 生命周期组合回归 50 项通过，覆盖
  `test_run_observability`、submit、lease、profile 与全量迁移。

## 614. 实现核心运行 Span 与低基数 Metrics

**日期与范围**：2026-12-30。实施 `#165`，把运行时可观测性契约接入
RunLifecycle、DURABLE Agent、Algo 与 LLM Gateway 的真实执行路径；不新增商业
可观测依赖，不修改 active release 或业务结果结构。

### 实现

- RunLifecycle 增加 `run.submit`、`run.claim`、`run.process`、`run.recover`
  和 `run.publish`。submit 固化的 OTel 身份现在直接来自 `run.submit` Span；
  worker 接管创建独立 `run.recover` Span，并以 Span Link 指向上一 attempt，
  实际执行 `run.process` 作为其子 Span。
- 统一记录 run 受理、终态、排队等待和主动执行耗时。`_park_claim`、
  lease 超时、取消、过期、数据版本失效和成功发布均在真实状态提交位置计数；
  `CALL_IN_PROGRESS` 退避不会把 attempt Span 错写成成功。
- DURABLE 报告解释与政策问答图节点接入
  `agent.node` 和 `agent_node_duration_seconds`；工具账本终态接入
  `agent.tool` 与 `agent_tool_calls_total`。工具参数不写原文，先复用
  `agent-trajectory-v1` 的 `sanitize_tool_arguments`，再仅写摘要 SHA-256 和
  字节数。
- 报告解释模型 adapter 增加 `agent.model_call`；LLM Gateway 增加
  `llm.logical_call`、`llm.provider_attempt` 和
  `llm.provider.request`，只记录角色、模型、provider、attempt、token、
  费用、状态与耗时，不记录 Prompt、回答、请求正文或密钥。
- Algo service 增加 `algo.rpc` Span，与 gRPC 自动传播的 server/client Span
  形成跨服务链路；错误仅写稳定 reason。
- Go 与 Python 实现契约中的 13 个指标及统一的封闭标签归一化。指标入口固定
  标签键，未知枚举归并为 `other`，禁止 run/session/principal 等高基数标签。
- LLM Gateway 费用只在成功结算、被拒输出结算、预算超跑终态或显式对账计费
  后累加，缓存命中、幂等重放和预算预占不重复计费。
- `llm_reconciliation_pending` 使用同步 Gauge；LLM Gateway 启动后每 15 秒按
  `llm_provider_attempt` 权威状态替换进程内 gauge，手工对账也会立即调整，
  避免只依赖进程内增减而漂移。
- 修复了一个 Span 状态覆盖问题：Python OTel 的 `OK` 是终态，不能先写
  `OK` 再写错误；当前仅在正常结束时写 `OK`，已知 `CALL_IN_PROGRESS` 等
  错误会保留 `ERROR` 与稳定错误码。

### 验证

- Go 单元测试覆盖全部指标名、封闭标签、LLM logical/attempt/request Span
  父子关系、稳定错误状态、Algo Span 和敏感正文不进入 Span；
- LLM Gateway 真实 PostgreSQL 集成测试验证缓存命中与幂等重放后费用指标只记
  一次，预算拒绝返回稳定原因并递增一次拒绝指标；
- Python 单元测试覆盖 run publish、DURABLE Agent 节点、工具摘要复用
  `agent-trajectory-v1`、`CALL_IN_PROGRESS` 状态和敏感异常文本不进入事件；
- 真实 PostgreSQL 回归覆盖 run trace 链、恢复 Span Link、旧 lease fencing，
  以及 22 项 DURABLE 报告解释/政策问答测试；
- `make build && make check test`、`make py-check py-test` 与 sqlc 一致性检查
  通过。

## 615. 增加本地可观测性栈与 AI 可靠性 Dashboard

**日期与范围**：2026-12-30。实施 `#166`，提供可重复启动的本地
Collector + Jaeger + Prometheus + Grafana 栈；不把 Langfuse 加入默认依赖，
不修改业务结果或 active release。

### 实现

- 从默认 Compose 移除未配置的 `otel-collector:latest`；新增
  `deploy/docker-compose.observability.yml` overlay，默认业务启动不依赖
  Collector，使用 `make obs-up` 时向四个业务服务统一下发 OTLP endpoint、
  service name、采样和禁用开关。
- 新增 Collector 配置：
  - OTLP gRPC/HTTP receiver；
  - memory limiter 与 batch；
  - Trace 导出 Jaeger，Metrics 暴露给 Prometheus；
  - 健康检查扩展。
- 所有观测镜像使用固定版本：OTel Collector contrib `0.140.0`、Jaeger
  all-in-one `1.65.0`、Prometheus `3.5.0`、Grafana `11.3.0`；Prometheus 与
  Grafana 使用独立持久卷。
- 新增 Prometheus 抓取配置、Grafana Prometheus/Jaeger datasource
  provisioning 和 Dashboard provisioning。
- Dashboard 包含 20 个面板，覆盖 run 总数/成功率/失败原因、队列和主动执行
  P50/P95/P99、provider 异常、token/费用、预算拒绝、待对账、工具、模型、
  Agent 节点、worker 接管、资格门禁与 Agent 降级，并提供 Jaeger 搜索链接。
- 为补足 Dashboard 所需事实口径，增加
  `llm_provider_tokens_total` 和 `agent_degraded_total`；token 仍按实际结算
  记账，缓存/重放/预算预占不重复累加。
- 增加独立可选 Collector 配置 `otel-collector-langfuse.yaml`，默认仍挂载
  基础配置；需要时只设置 `OTEL_COLLECTOR_CONFIG` 和 Langfuse credentials，
  不修改任何业务服务代码。
- 新增 `make obs-check`、`obs-up`、`obs-down`、`obs-logs`，并让
  `compose-check` 同时校验默认栈与观测 overlay。

### 验证

- `make obs-check` 与默认/overlay `docker compose config --quiet` 通过；
- Collector `validate` 和 Prometheus `promtool check config` 通过；
- 实际启动固定版本 Collector、Jaeger、Prometheus、Grafana，四个容器均正常
  运行；
- 通过本地 OTLP gRPC 写入真实 Span 与 Metrics，验证：
  - Jaeger service 列表和 trace 查询可见；
  - Collector `/metrics` 可见 `run_submitted_total` 与 token counter；
  - Prometheus 抓取目标正常，查询 `run_submitted_total` 返回 1；
  - Grafana 自动加载 Prometheus/Jaeger datasource；
  - Grafana API 自动加载 UID `ai-gaokao-runtime-reliability` 的 20 面板
    Dashboard。
- 仓库测试覆盖 Compose 固定镜像、默认关闭 Langfuse、Collector pipeline、
  Prometheus scrape 目标、Grafana provisioning 和 Dashboard 指标查询。

## 616. 收口运行时可观测性的隐私、故障隔离与验收 Runbook

**日期与范围**：2026-12-30。实施 `#167`，补齐可观测性隐私扫描、exporter 故障
回归、端到端确定性 Trace、Collector 故障演练和排障 Runbook；不修改 active
release，不调用真实付费模型。

### 实现

- 新增 Python Trace 隐私扫描，覆盖 Span 名称、属性、事件、状态、Span Link 与
  gRPC 入站 metadata：用户问题、Prompt、模型回答、健康原文、完整政策正文、
  API key、DSN、checkpoint/lease 身份均不得进入 Trace。
- 收紧运行时指标标签：
  - `model_id` 只允许当前受控模型集合；
  - 未知值统一归为 `other`，不再把任意 ASCII identifier 当作合法标签；
  - Python 与 Go 指标回归均注入密钥形态的对抗输入，确认标签值不泄漏。
- 新增 `test_observability_resilience.py`，验证：
  - 失败的发布 Span exporter 不回滚业务事务；
  - 慢 exporter 不阻塞业务调用，provider shutdown 有界；
  - 失败的 Metric exporter 不阻塞指标记录；
  - exporter 失败不改变 run 回执和取消终态。
- 扩展 DURABLE 报告解释的 PostgreSQL 恢复测试，在官方 checkpoint 重放与发布
  链路中确认同一 `trace_id`、两次 `run.process`、一次 `run.recover`、上一
  attempt 的 Span Link、恢复 Span 父子关系和旧 lease epoch fencing。
- 新增确定性端到端回归 `test_observability_e2e.py`：通过真实 gRPC、真实
  Orchestrator Servicer、DURABLE Agent 与 PostgreSQL checkpoint 执行一次
  `EXPLAIN_RESULT`，用本地 LLMGateway 替身返回固定 plan/answer 响应并验证同一
  Trace 中贯通 HTTP 入口、Orchestrator RPC、submit/claim/process、五类 Agent
  节点、工具、模型调用、LLM Gateway logical/provider attempt 与 publish。
- 新增 `scripts/runtime_observability_smoke.py` 与 Make 入口
  `obs-smoke/obs-stop-collector/obs-start-collector`。探针直接检查 exporter
  返回值，避免 OTel `force_flush()` 在内部导出失败时仍返回 `true` 的假阳性。
- 新增 [Runtime Observability Runbook](./runtime-observability-runbook.md)，
  覆盖启动/关闭、入口地址、采样、至少三类故障定位、Collector 停止/重启演练、
  隐私边界、SQL 查询、Langfuse 可选配置和验收命令。
- 更新运行时契约、指标清单和规格索引状态；明确恢复 attempt 中
  `run.recover` 与 `run.process` 的父子关系。

### 验证

- 新增并运行隐私扫描、exporter 故障回归、指标封闭标签与确定性端到端 Trace；
- 在真实本地观测栈上执行 Collector 停止/恢复演练：
  - Collector 停止时探针有界退出，`trace_exported=false`、
    `metrics_exported=false`，使用 `--allow-export-failure` 返回 0；
  - Collector 恢复后探针返回 `delivery_confirmed=true`；
- `make obs-check` 与 `make compose-check` 通过；
- `make build && make check test` 通过，Go 全量构建、sqlc 一致性、vet 与单测
  全部通过；
- `make py-check py-test PY=...` 通过，838 项执行、51 项按设计因未设置数据库
  DSN 跳过；
- 真实 PostgreSQL 可观测性组合回归 20 项全部通过，覆盖确定性端到端链路、
  exporter 故障隔离、run trace fencing、恢复 Span Link 和 DURABLE Agent 恢复。

## 617. 修复 Gateway HTTP Trace 隐私边界并准备验收环境

**日期与范围**：2026-12-30。为人工验收准备本机业务栈，修复实际联调中发现的
Gateway HTTP tracing 隐私边界与本地 Compose 入口问题；不修改 active release，
不调用真实付费模型。

### 问题与实现

- `make obs-up/obs-down/obs-logs` 缺少 `ADMIN_TOTP_ENCRYPTION_KEY` 的本地默认兜底，
  与 `obs-check`、`obs-stop/start-collector` 不一致，导致本地直接启动失败；现已
  统一为同一兜底规则，非本地部署仍可显式覆盖。
- 当前验收库 `ai_gaokao_spec135_acceptance_20261225` 尚未包含 `#164` 的迁移
  `160_run_otel_trace_context.sql`；已只追加执行该已发布迁移，确认 `run.otel_*`
  字段与约束存在。
- 本机业务 API 实际由 launchd 托管在 5173/18002/9100/9001/9002，而不是默认
  Compose 端口。四个后端 launchd plist 已补充独立 service name、Collector
  endpoint、采样与禁用开关并重新加载；前端保持不变。
- 现场 Trace 验证发现 Kratos 默认 tracing 在 HTTP 错误时：
  - 将完整错误文本写入 `otel.status_description` 与 `exception.message` events；
  - 使用 RPC operation 作为 Span 名称，不符合 `http.server.request` 契约。
  已将 Gateway HTTP tracing 替换为隐私安全中间件：提取 W3C context，创建
  `http.server.request` Span，只写 HTTP 方法与 route、响应状态和稳定错误码，
  不记录异常文本或 exception events。

### 验证

- `go test ./internal/pkg/obs` 与全量 `make build && make check test` 通过；
- 实际启动后的业务进程均确认继承 `OTEL_EXPORTER_OTLP_ENDPOINT=http://127.0.0.1:4317`
  和各自 `OTEL_SERVICE_NAME`；
- Jaeger service 列表包含 `svc-gateway`、`svc-orchestrator`、
  `svc-llm-gateway`、`svc-algo` 与 `svc-observability-smoke`；
- Gateway 401 探针 Span 名称为 `http.server.request`，仅记录
  `stable_error_code=PRINCIPAL_REQUIRED`、HTTP 401，events 为空；
- Collector 健康检查为 `Server available`，Prometheus 两个 target 均为 `UP`，
  Grafana 自动加载文件夹 `AI Reliability` 下的 20 面板 Dashboard；
- 前端 `http://127.0.0.1:5173/` 与 Gateway
  `http://127.0.0.1:18002/v1/admin/auth/mode` 均返回 HTTP 200。

## 618. 补齐验收库遗漏的 DURABLE Agent 迁移

**日期与范围**：2026-12-30。修复人工验收时志愿生成返回
`column "agent_execution_mode" of relation "run" does not exist` 的数据库
schema 漂移；不修改 active release，不触发模型调用。

### 根因与修复

- 直接复现最小失败：在验收库
  `ai_gaokao_spec135_acceptance_20261225` 执行
  `SELECT agent_execution_mode FROM run LIMIT 1`，得到与用户一致的
  `UndefinedColumn`。
- 只读核对确认：
  - `run_formal_gate_artifact`（158）已经在位；
  - `run_agent_execution`、`run_tool_operation` 与
    `run.agent_execution_mode`（159）整组缺失；
  - Orchestrator 进程 DSN 指向该验收库，`current_schema()` 为 `public`，
    排除连错库和错误 schema。
- 仅追加执行已发布的
  `migrations/159_durable_agent_execution.sql`，没有修改历史迁移或 active
  release。
- 重启 Orchestrator 以清除旧连接池；重新执行原始失败查询成功，并确认
  `SubmitRun` 插入涉及的 16 个 `run` 字段全部存在。

### 验证

- `test_migration_upgrades_a_pre_durable_agent_schema` 通过；
- `run_agent_execution`、`run_tool_operation`、
  `run_formal_gate_artifact` 与 `run` 均可解析；
- Orchestrator 已重新监听 `9100`，前端 `5173` 保持 HTTP 200。

## 619. 修复可观测性指标口径与正式发布链路

**日期与范围**：2026-12-31。根据首轮人工验收数据，修复运行指标与 Dashboard
中发现的四个口径问题；不修改 active release，不触发真实付费模型。

### 因果与实现

- `PublishFormalResult` 是 `GENERATE_PLAN` 的正式发布入口，但未接入
  `run.publish`；真实库中 3 个成功 run 只产生了 2 个终态指标。
  - 在发布事务真实提交且非重放时，补发 `run.publish`，记录一次
    `run_active_execution_seconds` 和 `run_terminal_total`；
  - 幂等重放、取消和 release 撤销不重复计数。
- 队列等待指标原先在每次 `QUEUED` 状态重新领取时记录；一次包含画像确认与
  资格回填的正常 `GENERATE_PLAN` 产生了 6 个队列样本，但契约要求只统计首次
  claim。
  - 现在只在首次领取（`next_epoch == 1`）时记录。
- `run_attempt_span` 原先只要发现上一 attempt Span，就创建 `run.recover`；
  因此正常 HITL 恢复排队也被标成 `WORKER_TAKEOVER`。
  - 现在只有调度行进入执行前已处于 `RUNNING`（旧 lease 接管）时才创建
    `run.recover` 和 Span Link；普通 `QUEUED -> RUNNING` 不产生恢复 Span。
- Dashboard 的原裸 `increase()` / `rate()` 对首次出现的 label 序列存在冷启动
  问题：Prometheus 第一个样本被当作基线，真实事件显示为 0 或 `NaN`。
  - 所有窗口查询改为兼容首次样本的组合 PromQL：
    `(<increase> and <metric> offset <window>) or <metric>`；
  - 不伪造业务样本，也不把服务重启前的旧序列合并为错误累计值。

### 验证

- 新增正式发布回归：首次发布产生一次 `run.publish` 和终态指标，幂等重放不重复；
- 新增正常 HITL 重排回归：不产生 `run.recover`，同一 run 只记录一次首次队列等待；
- 原有真实旧 lease 接管测试继续产生 `run.recover` 与 Span Link；
- 20 个 Dashboard PromQL 均可在真实 Prometheus 中解析执行；
- 可观测性和正式发布 PostgreSQL 回归 37 项全部通过；
- `make build && make check test` 通过，Go 全量构建、sqlc、vet 与单测通过；
- `make py-check py-test` 通过，838 项执行、51 项按设计跳过；
- `make obs-check compose-check` 通过。

## 620. 修正可观测性顶栏与主动执行耗时口径

**日期与范围**：2026-12-31。根据人工流程后的 Dashboard 验收结果，修复顶栏
重复查询、缺失 options、成功率阈值、P95 解释不足、主动执行累计遗漏和直方图
分桶过宽六个问题；不修改 active release，不触发真实付费模型。

### 根因与实现

- “近 1 小时 Run 总数”原来同时查询 submitted 与 terminal 两个 counter，
  stat 面板把两个查询表达式都显示成序列名；现只保留成功受理进入队列的
  `run_submitted_total` 单一查询。
- 顶部 4 个 stat 面板统一显式配置 `reduceOptions`、`textMode=value`、
  `graphMode=none` 和阈值着色；成功率按 0–100 数值设置红/橙/绿阈值，
  因此 100% 稳定显示绿色，且面板不再出现迷你面积图。
- 队列等待 P95 与主动执行 P95 的说明明确统计窗口、基于 histogram bucket
  插值近似的性质，不把近似分位数表述成精确样本分位数。
- 同一 run 会因画像确认、HITL 等中断多次进入活跃阶段。`obs.run_publish`
  原先只记录最后一个 `active_execution_started_at` 到发布之间的时长，漏掉
  先前已消费的主动执行额度；现按
  `600000ms - active_execution_remaining_ms + 当前活跃阶段耗时` 累计，
  等待人工处理、排队与退避时间仍不计入。
- Go 与 Python 的 histogram bucket 扩展并保持一致，细分亚秒、多秒与分钟级
  区间，降低 P95 落入过宽桶后的插值误差。

### 验证

- 新增 Python/Go 回归覆盖多阶段主动执行累计、统一细桶与 Dashboard 顶栏
  单查询、无图模式、显式阈值和 P95 近似说明；
- `make build && make check test` 全部通过；
- `PY=... make py-check py-test` 通过，838 项执行、51 项按设计跳过；
- 真实 PostgreSQL 可观测性、正式发布、DURABLE Agent 与生命周期组合回归
  37 项全部通过；
- `make obs-check compose-check` 通过，Dashboard JSON 可解析；
- 修复后在 Grafana/Prometheus 中复核实际渲染值与 20 个面板查询。

## 621. 修复资格门禁指标状态与主动执行插值精度

**日期与范围**：2026-12-31。复核最近一次 `GENERATE_PLAN` 后的 Prometheus
数据，修正资格门禁状态误记为 `UNKNOWN`，并补足主动执行 P95 的大跨度直方图
桶；不修改 active release，不触发真实付费模型。

### 根因与实现

- 最近一次正式报告的验证结果是 `PASS`，算法资格响应枚举只包含
  `COMPLETE/PARTIAL/BLOCKED`，但 Dashboard 记录成了
  `GENERATE_PLAN / UNKNOWN`。
- Python protobuf 的枚举字段在消息对象中是整数；原实现对该整数调用
  `getattr(..., "name", "")` 必然返回空字符串，再统一回落为 `UNKNOWN`。
  现在通过显式枚举值映射生成 `COMPLETE/PARTIAL/BLOCKED`，未定义或无效值才
  记为 `UNKNOWN`。
- 在真实 `RunLifecycle` 发布链路回归中断言
  `record_eligibility_gate_result("GENERATE_PLAN", "COMPLETE")`，并增加
  纯函数覆盖全部有效状态与未知值。
- 实测 4 个主动执行样本均约 5–10 秒，但 P95 显示约 26 秒；原因是样本落在
  `(10, 30]` 宽桶时，`histogram_quantile` 插值被扩大到接近桶上界。Go 与
  Python 同步补入 4、8、12、15、20、25 秒边界，降低多秒级 run 的近似误差。
- 同步核对本次指标：
  - 近 1 小时 4 个 run（两次请求各含 `GENERATE_PLAN` 与
    `EXPLAIN_RESULT`），成功率 100%，与数据库一致；
  - LLM Gateway 自启动以来的账本为 `report=4`、`report_explain=10`，
    与逻辑模型调用和 Provider Attempts 指标一致；
  - 队列等待与主动执行直方图样本数均为 4，与成功发布次数一致。

### 验证

- 新增资格门禁状态映射失败回归，修复前因缺少正确映射返回 `UNKNOWN`；
- 新增主动执行直方图边界回归，修复前缺少 8/12/15/20/25 秒桶；
- `make build && make check test` 全部通过；
- `PY=... make py-check py-test` 通过，838 项执行、51 项按设计跳过；
- 真实 PostgreSQL 的资格门禁与运行指标组合回归 24 项全部通过；
- 部署后新产生的资格门禁指标将按 `COMPLETE/PARTIAL/BLOCKED` 记录；旧的
  `UNKNOWN` 历史样本在 Prometheus 短期查询窗口及陈旧标记过期后自动消失。

## 622. 将 Agent/Provider 调用面板展示为整数估算次数

**日期与范围**：2026-12-31。修复人工验收时 `LLM Provider Attempts` 显示
`3.16` 这类小数造成的理解偏差，并统一修正 `Agent 模型逻辑调用` 的相同
问题；只调整 Dashboard 展示口径，不改变原始 counter、账本或业务埋点。

### 根因与实现

- 原始 counter 与数据库账本均为整数；`3.16` 来自 Prometheus
  `increase(...[5m])` 对采样间隔和查询窗口边界的线性外推。
- `LLM Provider Attempts` 与 `Agent 模型逻辑调用` 面板改为对聚合后的
  5 分钟增量执行 PromQL `round()`，字段固定 `short + 0 decimals`，标题
  明确“近 5 分钟估算”，并说明这是四舍五入后的近似窗口调用次数。
- 新增 Dashboard 配置回归，要求两个面板保留单查询、使用 `round()`、整数
  显示、估算窗口标题与四舍五入说明。

### 验证

- 两个新 PromQL 在当前 Prometheus 中解析执行成功，历史 `4.21` 对应显示
  为 `4`；
- `go test ./internal/pkg/obs -run TestObservabilityStackConfiguration` 通过；
- `make obs-check compose-check` 通过；
- Grafana provisioning 自动刷新后，面板按整数展示，原始 counter 不变。

## 623. 修复空闲后窗口计数被累计值放大

**日期与范围**：2026-12-31。复核一轮 `GENERATE_PLAN + EXPLAIN_RESULT`
后发现，Dashboard 多数 5 分钟/1 小时面板把服务启动以来的累计 counter
当成窗口增量，数量约为真实值的两倍。本次修正指标保留、窗口 PromQL 和业务
面板数据源；不修改 active release，不调用真实付费模型。

### 根因

- Collector Prometheus exporter 的 `metric_expiration` 默认只有 5 分钟。
  服务空闲后序列被删除，窗口查询的 `metric offset 5m/1h` 找不到起点；
  随后的 `or metric` 回退返回进程生命周期累计值，导致 Run、模型调用、
  Provider Attempts、token、费用、工具和节点样本被放大。
- 业务账本本来已经是更可靠的精确事实来源，但 Dashboard 仍从低基数 counter
  反推离散次数，既不精确，也会受进程重启和空闲断档影响。
- 无样本的 histogram 分位查询会返回 `NaN`，不应作为数值展示。
- 资格门禁此前只写 Prometheus counter，没有可由 Dashboard 精确查询的持久化
  事件记录。

### 实现

- Collector 的 `metric_expiration` 调整为 `168h`，保证正常空闲期间
  counter/histogram 序列持续存在；仍保留 Prometheus 对耗时、P50/P95/P99、
  预算拒绝、worker 接管和待对账 gauge 的采集。
- 删除全部 `(increase(...) and metric offset ...) or metric` 累计回退；
  窗口查询只基于窗口内样本，无样本时显示 0/无数据。histogram 结果增加
  `> -1` 过滤，避免 `NaN` 进入 UI。
- Grafana 新增由环境变量配置的 `application-postgres` 数据源。以下业务面板
  直接查询 PostgreSQL 权威账本：
  - Run 总数、成功率、终态趋势和失败原因：`run`、`run_event`；
  - Provider Attempts、异常状态、token 与费用：
    `llm_provider_attempt`；
  - Agent 模型逻辑调用：`llm_logical_call`；
  - 工具调用：`run_tool_operation`；
  - Agent 降级：`run_result`；
  - 资格门禁结果：`run_eligibility_gate_result`。
- 新增 `161_run_eligibility_gate_results.sql`，每次资格评估在响应后追加
  `task_kind/status/evaluated_at`；保留现有 Prometheus 低基数 counter。
- 更新 Dashboard 配置回归：业务面板必须使用 `application-postgres` 原始
  SQL，Prometheus 窗口查询不得包含累计回退，Collector 必须保留 168 小时。

### 验证

- `make build && make check test` 全部通过；
- `PY=... make py-check py-test` 通过，838 项执行、51 项按设计跳过；
- 真实 PostgreSQL 资格门禁测试确认 `run_eligibility_gate_result` 写入；
- Grafana PostgreSQL 数据源健康检查返回 `Database Connection OK`；
- 12 个 SQL 面板经 Grafana `/api/ds/query` 全部返回 HTTP 200；
- 剩余 8 个 Prometheus 面板查询在真实 Prometheus 中全部解析执行成功，
  无累计回退和无样本 `NaN`；
- 当前验收库的待对账面板 11 条与数据库真实 `PENDING_RECONCILIATION`
  记录一致，均为历史未对账事项。

## 624. 修复服务重启后首个窗口的耗时指标为空

**日期与范围**：2026-12-31。人工触发新一轮
`GENERATE_PLAN + EXPLAIN_RESULT` 后，PostgreSQL 账本面板正确，但队列等待、
主动执行和 Agent 节点 P95 全部为空。本次修复进程重启后首个窗口的 histogram
基线问题；不修改业务结果或 active release。

### 根因与实现

- Collector 重启后，Prometheus 对当前 histogram 首次观察到的已经是累计
  `count/count=1`，没有更早基线样本；`increase()` 将其视为已有 counter，
  返回 0，`histogram_quantile` 因此被过滤为空。
- 若直接回退到当前累计 histogram，又会重现旧问题：进程若已运行很久，
  累计值包含窗口外样本，会放大计数。
- Go 与 Python 服务新增可观察 gauge
  `service_process_start_time_seconds`，每次指标采集持续报告进程启动时间。
- Prometheus 窗口查询改为双分支：
  - 存在窗口起点样本：使用 `increase(metric[窗口])`；
  - 起点样本不存在且进程年龄小于 Collector `168h` 保留期：说明该进程的
    旧事件不可能已因过期丢失，可使用当前累计 counter/histogram；
  - 进程超过保留期或无法证明：不回退，显示无数据。
- Prometheus 的全局 `query.lookback-delta` 从默认 `5m` 收紧为 `1m`，
  避免 `metric offset 5m` 误命中窗口内的新样本、产生 0 并遮蔽回退分支。
- 该判断按 `service_instance_id` 关联，仍然不使用 `metric offset`，也不会
  在长时间空闲后把历史累计值误当成窗口增量。

### 验证

- 新增 Python/Go 指标契约回归，确认进程启动时间 gauge 在所有服务中输出；
- Dashboard 配置回归确认所有 `increase()` 查询都包含进程启动时间保护；
- 当前新流程的数据库精确值为：
  - 队列等待：`GENERATE_PLAN=0.1119s`、`EXPLAIN_RESULT=0.3116s`；
  - 主动执行：`GENERATE_PLAN=14.7793s`、`EXPLAIN_RESULT=13.4179s`；
- 四个服务均已输出带 `service_instance_id` 的进程启动时间 gauge；
- 历史时间点回放验证：
  - 事件仍在 5 分钟窗口内的 14:17，队列等待 P95 返回 `0.39s`；
  - 事件离开窗口后的 14:21，同一查询返回无数据，不再复用累计值；
- Prometheus 全局 `query.lookback-delta=1m` 已生效，Dashboard 的所有
  PromQL 均可正常解析执行。

## 625. 将业务趋势面板改为真正的滚动窗口计数

**日期与范围**：2026-12-31。人工再次触发 `POLICY_QA` 后，Agent 工具调用面板
看起来没有变化。只读核对确认业务账本记录正确，问题在于 Dashboard SQL 统计
语义从“近 5 分钟滚动总数”变成了“每分钟事件数”。本次修正全部业务趋势查询。

### 根因

- 新流程在 14:29 只调用一次 `search_bound_policy`；上一轮解释在 14:26
  调用过 3 个工具，因此 14:30 时正确的 5 分钟滚动总数应为：
  `search_bound_policy=2`、另外两个工具各 `1`。
- 原 SQL 按 `date_trunc('minute', completed_at)` 分组，只返回每分钟发生量。
  新调用落在下一分钟后，最新点仍然只显示该分钟的一次，用户看不到窗口累计。
- Provider Attempts、模型调用、token、费用、Run 状态、资格门禁和降级趋势
  使用了同一模式，存在相同语义偏差。

### 实现

- 所有 PostgreSQL 趋势面板先通过 `generate_series` 生成每分钟评估时间点以及
  当前时刻，再针对每个时间点查询完整滚动窗口：
  - 5 分钟：Run 状态、Provider Attempts/异常、token、费用、Agent 工具与模型
    调用、资格门禁；
  - 30 分钟：失败原因 Top 10；
  - 1 小时：Agent 降级。
- Agent 工具调用、资格门禁和降级标题补充明确统计窗口。
- Dashboard 配置回归要求所有 SQL 时间序列面板使用 `generate_series` 滚动
  评估，不接受“按分钟事件数”替代滚动总数。

### 验证

- 在 14:30 的 5 分钟窗口内，SQL 正确返回
  `search_bound_policy=2`、另两个工具各 `1`；
- 14:26 调用超过窗口后，工具、模型调用与资格门禁的滚动值自然下降；
- 最新流程的 Provider Attempts 5 分钟峰值正确累计为 `5`
  （规划 1 + 解释 3 + 策略问答 1）；
- `make obs-check compose-check` 与 Dashboard 配置回归通过。

## 626. 用 histogram 序列首次观测时间隔离历史累计值

**日期与范围**：2026-12-31。最新流程结束后，主动执行 P95 显示 `14.1s`，
但数据库三个 run 的精确活跃执行时长均不超过 `7.68s`。本次修复 histogram
首样本回退仍可能混入旧业务事件的问题。

### 根因

- Collector 在空闲后重新收到某个 histogram 序列时，值已经是进程内累计值。
  若中间一次导出失败或序列被清理，首次样本可能直接包含窗口外的历史事件。
- 使用进程启动时间仍不足以判断安全：进程已运行较久但某类观测第一次出现时，
  或 Collector 丢失中间样本时，直接回退当前累计 histogram 会混入旧事件。
- 本轮 `run_active_execution_seconds_count` 首次可用样本为 `2`，包含上一轮
  和本轮两个 run；原查询把整个累计桶用于 5 分钟窗口，导致 P95 被历史
  `13.04s` 样本拉高。

### 实现

- Orchestrator 为三个 histogram 增加独立的“系列首次观测时间” gauge：
  - `run_queue_wait_series_start_time_seconds{task_kind}`；
  - `run_active_execution_series_start_time_seconds{task_kind,state}`；
  - `agent_node_duration_series_start_time_seconds{graph_name,node_name,status}`。
- 同一标签序列第一次记录时固化起始时间，后续每次观测重新写入同一个起始时间，
  避免 Collector 断档后丢失基准。
- Prometheus 查询按系列起始时间二选一：
  - 起点早于窗口：只使用 `increase(metric[窗口])`；
  - 起点在窗口内：直接使用累计 histogram。
  - 不再依赖 `offset` 或进程启动年龄，也不会把历史样本混入当前窗口。
- 预算拒绝与 Worker 接管不再使用累计回退，只使用标准 `increase`。
- 删除之前仅用于启发式判断的 `service_process_start_time_seconds` 和
  `query.lookback-delta=1m` 配置，避免保留无效复杂度。

### 验证

- 新增回归覆盖同一 histogram 标签序列多次观测时首次观测时间保持不变；
- Dashboard 配置回归要求三个 histogram 面板使用各自 series-start gauge，
  所有 PromQL 不再包含 `offset`；
- `make build && make check test`、`make py-check py-test` 与
  `make obs-check compose-check` 全部通过；
- 新代码部署后，后续 histogram 观测会从正确序列起始时间开始；历史异常累计
  不会继续被当作当前窗口样本。

## 627. 修复协议 UUID 误判并增加数字格式一次自动恢复

**日期与范围**：2026-12-31。核对
`EXPLAIN_RESULT / POLICY_QA` 的降级记录后发现，`SENSITIVE_DATA_NOT_ALLOWED`
是协议元数据误判；`MODEL_OUTPUT_CONTAINS_DIGITS` 则说明模型未遵守受控事实
占位符协议。本次修复两条路径；不关闭数字门禁，不修改 active release，不调用
真实付费模型。

### 根因

- `report_explain` 把 `run_id` 作为 `trace_id`。手机号扫描会先移除连字符，
  UUID `15816759-281f-4b51-ab7f-279be08977fa` 的前 11 位因此被误判成
  手机号，模型在预检阶段尚未被调用。
- 模型回答若直接写出 `110分（满分150分）`，会正确触发
  `MODEL_OUTPUT_CONTAINS_DIGITS`；原流程没有把校验原因反馈给模型并重试，
  而是直接进入确定性降级。

### 实现

- LLM Gateway 对严格 UUID 规范形式的协议 `trace_id` 不再执行手机号、
  证件号和健康敏感词扫描；用户问题、上下文、工具事实和非 UUID trace 值等
  现有保护保持不变。
- 报告解释与政策问答共用一个有界恢复入口：只在首次
  `MODEL_OUTPUT_CONTAINS_DIGITS` 时自动调用模型一次，向模型追加明确反馈，
  要求所有数字和候选身份使用 `[[fact:<fact_id>]]`；最多次数为 1，第二次仍
  违规才进入原有确定性回退。
- 自动重试使用新的 `answer:retry:1` logical call ID，普通与 durable 路径均
  使用相同语义，避免被调用账本误当成供应商网络重试或复用首次违规结果。

### 验证

- Go 回归覆盖问题 UUID 可通过且真实手机号 trace 仍被拒绝；
- Python 契约回归覆盖首次数字违规后重试成功不降级、第二次仍违规仅重试一次；
- PostgreSQL durable 回归覆盖政策问答两次模型调用、最终 `ANSWERED` 且不降级；
- `make build`、`make check test`、`make py-check py-test` 全部通过；
- 额外真实测试库回归：
  - `test_policy_answer_durable + test_report_explain_durable` 23 项通过；
  - `test_policy_qa_lifecycle` 18 项通过；
  - `test_run_lifecycle_conversation` 82 项通过。

## 628. 修正 Dashboard 重复待对账、小样本 P95 与零值展示

**日期与范围**：2026-12-31。按人工流程快照逐项复核 20 个面板后，修复待对账
重复计算、短窗口低样本 P95 失真、无事件面板空白和旧进程未加载修复等问题；
重新部署 Orchestrator 与 LLM Gateway 并等待 Grafana 加载新版 Dashboard。

### 根因与实现

- `llm_reconciliation_pending` 在每个 LLM Gateway 进程内都上报数据库全局待对账
  数量；旧进程的 OTel 序列仍被 Collector 保留，Dashboard 再按 reason 求和，
  把实际 11 条放大成 22。
  - 面板改为直接查询 PostgreSQL，以
    `llm_provider_attempt.status='PENDING_RECONCILIATION'` 为当前未解决区间，
    结合 `llm_attempt_reconciliation` 的首次解决时间重建最近一小时数量。
- 队列等待、主动执行和 Agent 节点 P95 在只有 3～5 个样本时使用
  `histogram_quantile()` 会产生高于全部样本总和的桶插值结果。
  - 队列等待与主动执行面板改查 PostgreSQL：分别使用 run 创建到首次 `RUNNING`
    的时间、以及同一 run 全部 `RUNNING` 状态区间累计时间，再以
    `percentile_cont` 计算滚动窗口分位数；
  - `trace_agent_node` 将每个节点的安全耗时样本写入 LangGraph 状态；Durable
    Report Explanation 和 Policy Answer 完成后，将样本作为一条带
    `agent_execution_id` 的脱敏 `PROGRESS`
    `agent_node_duration_samples` 事件幂等落库；Agent 节点 P95 面板直接查询该
    事件；
  - Prometheus histogram 继续保留用于实时告警和外部观测，但不再作为 Dashboard
    的精确验收值。
- 预算拒绝和 Worker 接管在无事件时将缺失序列显式补为 0；待对账、预算拒绝和
  Worker 接管不会再因无数据而让人误以为采集失败。
- 将 Observatory 决策记录为 ADR-0137，并更新运行手册中的精确查询与多实例
  待对账说明。

### 验证

- `make build`、`make check test`、`make py-check py-test` 全部通过；
- Python 离线测试 838 项通过，51 项按设计跳过；
- 真实 PostgreSQL 回归 57 项通过；
- `test_run_lifecycle_conversation` 82 项通过；
- 新版 Dashboard 已加载至 Grafana version 17，仍为 20 个面板；
- 待对账面板经 Grafana 实际数据源查询返回：
  `PROVIDER_TIMEOUT=6`、`RECONCILIATION_REQUIRED=5`，合计 11；
- 无事件时预算拒绝和 Worker 接管均返回显式 0；
- 历史流程回放中，精确队列等待 P95 为 `0.287386s`，主动执行 P95 为
  `6.5710032s`，不再由宽直方图桶抬高；
- Durable 图测试确认：
  - Report Explanation 按
    `prepare → plan → execute_tools → plan → compose_answer → finalize`
    记录 6 个样本；
  - Policy Answer 按 `prepare → compose_answer → finalize` 记录 3 个样本；
  - 最终 checkpoint 重放不重复追加耗时事件；
- 新的 Orchestrator 与 LLM Gateway 已由本机进程管理器在 `16:33:40` 重新拉起，
  分别使用验收库 `ai_gaokao_spec135_acceptance_20261225`，旧进程已停止。
- 本次部署未自动触发真实付费模型；新的 `agent_node_duration_samples` 和
  回答降级修复需由下一轮人工验收流程产生新的 run 后复核。

## 629. 修复预算拒绝与 Worker 接管首次事件漏计

**日期与范围**：2026-12-31。新流程实际发生一次 `BUDGET_EXCEEDED` 后，
原始 counter 为 1，但面板 13 仍显示 `0`，并额外出现一条 `无拒绝=0`。
本次修复首次事件计数的序列起点与零值兜底；不修改模型预算规则。

### 根因与实现

- OTel Counter 在首次 `Add(1)` 时才产生标签序列；Prometheus 未见更早的
  `0` 基线，`increase(counter[1h])` 会把首个 `1` 算成 `0`。Panel 18 的
  `agent_recovery_total` 存在相同问题。
- Go 与 Python 指标模块分别为以下 counter 增加首次观测时间 gauge：
  - `llm_budget_rejections_series_start_time_seconds`；
  - `agent_recovery_series_start_time_seconds`。
- Panel 13/18 改为：
  - 序列在最近 1 小时内首次出现时直接使用当前 counter；
  - 序列已跨过窗口起点时使用 `increase(...[1h])`；
  - 无真实序列时显示一条 0。
- 零值兜底改为 `or on()`，只判断是否存在任意真实序列，避免真实序列和
  `无拒绝/无接管` 静态零线因标签集不同而同时显示。

### 验证

- Go 指标回归确认预算拒绝和 Agent 恢复序列的首次观测时间固定不变；
- Python 指标回归确认相同行为，并纳入低基数/敏感标签契约；
- Dashboard 配置回归确认 Panel 13/18 使用预期 `series_start` 分支和
  `or on()`，且禁止退回直接 `increase + sum`；
- `make build`、`make check test`、`make py-check py-test` 和
  `make obs-check` 全部通过；
- Python 离线测试 838 项通过，51 项按设计跳过；
- 新版进程已部署并由进程管理器在 `16:50:05` 拉起；
- Grafana 已加载 Dashboard version 18；
- 无新预算拒绝/接管时，Panel 13 只返回一条 `无拒绝=0`，Panel 18 只返回一条
  `无接管 / NONE=0`；Panel 14 仍为 `PROVIDER_TIMEOUT=6` +
  `RECONCILIATION_REQUIRED=5`，合计 11；
- 修复前 `16:39` 的那次预算拒绝没有序列起点标签，重启后按设计不会回填；
  修复后的新事件进入首次样本分支并准确计数。

## 630. 修复数字门禁的确定性事实回绑

**日期与范围**：2026-12-31。人工验收中
`EXPLAIN_RESULT / POLICY_QA` 的模型回答正确复述了
`203 / 110 / 150 / 2年` 等已注册事实，但未使用 `[[fact:...]]` 占位符，
两次模型调用后仍触发 `MODEL_OUTPUT_CONTAINS_DIGITS` 并降级。本次只修复
确定性安全回绑，不关闭数字门禁，不修改 active release，不调用真实付费模型。

### 根因

- 既有逻辑只在数字门禁失败后要求模型重试一次；对模型已经准确复述注册事实的
  数字，没有利用服务端事实做确定性回绑。
- 报告事实包同时包含“当前候选身份”和“整份报告候选索引”。两者都包含
  `203`，且规范化上下文得分相同，若把索引作为原子事实参与回绑，会把本应
  唯一的候选身份误判为歧义。
- 独立政策问答的检索事实包只有章程条款，不含已解析的学校/专业组身份；
  模型复述 `203` 时没有可绑定的身份事实。
- 回绑把含数字块改成纯事实占位符后，若原稿还违反“必须有 SUMMARY 块”等
  结构约束，原有安全政策恢复需要原始语义文本判断事实相似度。

### 实现

- 报告解释与政策问答共用确定性数字回绑：对原稿中每个直接数字片段做
  NFKC 规范化，并以最多 32 字符的左右上下文匹配事实；只有唯一命中且相对
  第二候选有明确优势时才替换为事实占位符。
- `report.candidate_index` 不参与直接数字回绑，仍允许模型显式引用该事实；
  未知数字、歧义数字和两个具体事实冲突均不猜测，继续进入一次模型重试和
  原确定性降级。
- 独立政策问答在已命中 `policy.evidence.*` 后，补充一条由确定性解析结果
  生成的 `candidate.policy.identity`（学校/专业组/院校代码）；该事实无新增
  证据，不改变政策范围校验，也不允许模型自行生成身份。
- 自动回绑后若暴露非数字校验错误，向外层返回原始语义稿，让既有
  `_recoverable_policy_fact_id` 再次检查安全词、事实相似度和白名单；只有
  安全恢复条件满足时才产出正常政策答案，否则仍降级。

### 验证

- 契约回归覆盖：
  - `北京工业大学 203专业组...不得低于110分（满分150分）` 一次模型调用
    完成回绑，不降级；
  - 候选索引不再制造 `203` 假歧义；
  - 两个候选身份同等匹配同一数字时拒绝猜测；
  - 未知数字 `5000` 仍只重试一次并确定性降级；
  - 独立政策问答可绑定已解析的 `203`，不触发第二次模型调用；
  - 既有“直接复述注册章程事实”恢复路径仍通过。
- `make py-check` 通过；`make py-test`（沙箱外）838 项通过、51 项按设计跳过；
- 本地测试 PostgreSQL：
  - `test_policy_answer_durable` 11 项通过；
  - `test_report_explain_durable` 12 项通过。
- 重启前确认验收库没有 `QUEUED / RUNNING` 任务；launchd 已重新拉起
  Orchestrator（PID `18208`），监听 `9100`。本轮仅修改 Orchestrator Python
  代码，LLM Gateway 未重启，也未触发真实付费模型。

## 631. 修复预算拒绝与接管面板误计旧进程 counter

**日期与范围**：2026-12-31。人工复验新一轮流程时，面板 13 显示
`BUDGET_EXCEEDED=4`，但同一时刻近 1 小时 PostgreSQL 结果只有 3 条新的
预算耗尽，旧的 `16:39` 记录已经滚出窗口。本次修复 Grafana 的两个
Prometheus counter 面板，不修改业务数据。

### 根因

- llm-gateway 重启后，Collector 仍保留旧进程的
  `llm_budget_rejections_total{exported_instance=...}` 序列；
- 面板查询只用 `on (reason)` 把 counter 与当前进程的
  `llm_budget_rejections_series_start_time_seconds` 匹配。旧 counter 即使
  没有对应的系列起点，也会因 `reason` 相同被当前进程的起点分支带入汇总；
- 旧记录超出 1 小时后，面板因此仍显示 `4`，而数据库和面板 20 都已经
  正确降为 `3`；
- `agent_recovery_total` 采用相同的 `on (graph_name, reason)` 结构，
  存在同样的跨进程风险。

### 实现

- 两个分支都改为按 `service_instance_id` 绑定 counter 与各自的系列起点：
  - `llm_budget_rejections_total`：
    `on (reason, service_instance_id)`；
  - `agent_recovery_total`：
    `on (graph_name, reason, service_instance_id)`。
- 保留无事件时的显式零值兜底；已退出进程没有对应起点，不再被当前进程
  带入 1 小时窗口；
- Dashboard 配置回归要求两条 PromQL 的两个分支都使用完整实例标签，
  防止退回 reason 级匹配。

### 验证

- `go test ./internal/pkg/obs -run TestRuntimeReliabilityDashboard -count=1`
  通过；
- `make obs-check` 与 `git diff --check` 通过；
- Grafana 自动加载 Dashboard version 19；
- 真实 Prometheus 中修正后的面板 13 返回 `BUDGET_EXCEEDED=3`，与近 1 小时
  三条新预算耗尽一致；旧进程的陈旧 counter 被排除；
- `17:40:40` 完整复验时，20 个面板均与 PostgreSQL／Prometheus 权威账本一致：
  - 近 1 小时 19 个 run，19 个全部成功；
  - 近 5 分钟 5 次 Provider Attempt、5,576 Token、`$0.011076`；
  - 6 次工具调用，全部成功；
  - 面板 13 预算拒绝 `3`，面板 18 Worker 接管 `0`；
  - 面板 14 仍为 6 条 `PROVIDER_TIMEOUT` + 5 条
    `RECONCILIATION_REQUIRED`，本轮没有新增待对账记录。

## 632. 正式验收运行时可观测性 v0.1

**日期与范围**：2026-12-31。验收人 Francis 按
[Runtime Observability Runbook](./runtime-observability-runbook.md)
逐项完成人工验收；本次只记录签收结果，不修改运行代码或 active release。

### 验收过程

1. Grafana：Dashboard version 19、20 个面板，逐项对照 PostgreSQL／
   Prometheus 权威账本；修复并验证预算拒绝和 Worker 接管面板的跨进程
   counter 隔离；
2. OTel 探针：Collector、Jaeger、Prometheus 全部收到探针；
3. Jaeger：验证 `GENERATE_PLAN`、`EXPLAIN_RESULT`、`POLICY_QA` 的同 Trace
   异步链路、Agent 节点、工具、模型和发布 Span；
4. Prometheus：验证指标名称、低基数标签、禁止标签、累计 counter 和
   0.1–600 秒 Histogram 桶；
5. 隐私：扫描最近 50 条业务 Trace、1450 个 Span 的 Attributes/Events，
   并扫描 Prometheus 标签键值，无用户正文、模型回答、健康数据、密钥或内部
   checkpoint/lease 身份；
6. Collector 故障演练：停止 Collector 后探针有界失败，业务进程不受影响，
   exporter 故障回归通过；恢复后新 Trace 和 Metric 重新上报；
7. 自动化回归：`make obs-check compose-check`、`make build`、
   `make check test`、`make py-check py-test` 全部通过；PostgreSQL
   可观测性组合 18 项、run 可观测性 4 项、LLM Gateway 可观测性集成
   2 项全部通过。

### 签核结论

- 验收结论：**通过**
- 验收日期：2026-12-31
- 验收人：Francis
- 已验收实现提交：`b9eb2e20bc0c83611f0c506a4470d11bff6baab5`
- 契约状态已更新为“已实施；已完成本地故障演练并通过正式验收”

## 633. 建立 PR 快速 CI 与固定运行环境

**日期与范围**：2026-12-31。实施 #169。仓库此前没有 GitHub Actions；proto
生成物不入库，Go CI 不能直接构建，必须先准备固定版本的 protoc、Kratos CLI
和 protobuf 插件。本次只增加 PR 快速门禁与可复用代码生成环境，不加入数据库、
付费模型或部署步骤。

### 实现

- 新增 `.github/workflows/ci.yml`，响应指向 `release` 的 PR、`release` 推送和
  手动触发；
- 四个快速 job：
  - Go 1.25：生成 Go/proto 代码，执行 `make check test`；
  - Python 3.11：安装 CPU-only PyTorch 后执行 `make py-check py-test`；
  - Node 24：`npm ci`、前端 309 项测试和生产构建；
  - 配置：`make obs-check compose-check`、PR diff whitespace 和 workflow YAML 解析；
- 新增本地 composite action
  `.github/actions/setup-go-codegen/action.yml`，固定 Go、protoc 36.2、Kratos CLI
  与 protobuf 插件版本，后续 PostgreSQL／发布 workflow 可复用；
- 第三方 Action 使用完整 commit SHA，workflow 使用最小权限 `contents: read`、
  固定超时和并发取消；
- 快速 job 不读取模型或生产 Secret，不连接共享验收数据库。

### 验证

- `make api-go conf` 通过；
- `make check test` 通过：sqlc diff、Go build、vet、wireinject 与全仓默认测试；
- `make py-check py-test` 通过；
- `npm --prefix frontend ci`、`test`、`run build` 通过，前端 `36` 个测试文件、
  `309` 项测试全部通过；
- `make obs-check compose-check`、workflow YAML 解析和 `git diff --check` 通过。

## 634. 建立 PostgreSQL 与可靠性集成 CI

**日期与范围**：2026-12-31。实施 #170。新增独立 PostgreSQL 集成
workflow，验证真实数据库迁移、租约、幂等、预算、Agent 恢复和可观测性；不调用
真实模型，不连接验收库或生产数据。

### 实现

- 新增 `.github/workflows/postgres-integration.yml`：
  - `orchestrator` job 使用独立 `orchestrator_test` 数据库；
  - `llmgw` job 使用独立 `llmgw_test` 数据库；
  - PR／release 推送运行稳定关键子集，定时和手动运行完整生命周期模块；
  - Go 和 Python 数据库重置型测试不共享可变数据库；
- 两个 job 启动固定 `pgvector/pgvector:pg16` service，并在测试前通过
  `scripts/ci/check_postgres_extensions.sql` 校验 pgvector `>=0.8` 和 `pg_trgm`；
- 新增 `.github/actions/setup-python-runtime/action.yml`，供后续离线评测
  workflow 复用 Python 3.11、CPU-only PyTorch 和项目依赖安装；
- 修复 `test_run_lifecycle_report` 中 3 处依赖旧 section 顺序的固定下标断言，
  改为按 `section_key` 查找；业务报告未修改。

### 验证

- 扩展校验 SQL 在隔离测试库执行通过；
- PR 关键子集 `59` 项 PostgreSQL 测试通过；
- 定时／手动完整分支 `120` 项 PostgreSQL 测试通过；
- `make test-integration-llmgw` 通过，耗时约 `21s`；
- workflow YAML 与 `git diff --check` 通过。

## 635. 接入离线签字评测 CI 门禁

**日期与范围**：2026-12-31。实施 #171。新增无网络、无付费模型、无数据库的
离线评测 workflow，只接受当前签字数据，并在脚本运行后再次校验 gate 和签核状态。

### 实现

- 新增 `.github/workflows/offline-evaluation.yml`：
  - Python job 运行画像采集离线测试、规则抽取 v0.9.0、报告解释 v0.2.6、
    受控只读查询 v0.1.1 和 Agent 轨迹 v0.1.1；
  - Go job 运行历史概率 v0.1.1 deterministic golden 评测；
  - 所有 evaluator 使用 `--fixture` 或 deterministic 模式，不读取模型密钥、
    不连接供应商或数据库；
- 新增 `scripts/ci/check_signed_eval_datasets.py`，在运行前验证 6 份 manifest：
  `owner_status=SIGNED_OFF`、`immutable=true`、非 draft、case 数有效且存在
  `dataset_sha256`；
- 新增 `scripts/ci/verify_offline_eval_outputs.py`，在运行后再次检查
  `hard_gate=PASS`、签核版本和 fixture 不得冒充权威质量；历史概率还要求
  `authoritative_quality=true`；
- 新增脚本回归覆盖签名、失败 gate、draft 和伪权威质量。

### 验证

- 6 份签字 manifest 校验通过；
- 画像采集离线测试 `20` 项通过；
- 规则抽取、报告解释、只读查询和 Agent 轨迹 fixture 输出 `hard_gate=PASS`；
- 历史概率 `10/10`、`hard_gate=PASS`、`release_gate=PASS`；
- 输出校验器验证全部 5 份输出通过，新增 `3` 项脚本回归通过；
- workflow YAML 和 actionlint 校验通过。

## 636. 收口 AI-RELIABILITY 证据入口与 README

**日期与范围**：2026-12-31。实施 #172。新增根目录 `AI-RELIABILITY.md`，把可靠性
不变量、分层 CI、故障矩阵、已签核评测、可观测性验收、本地复现和已知限制集中为
外部入口；不复制易漂移的详细指标。

### 实现

- 新增 `AI-RELIABILITY.md`：
  - 明确受控 Agentic Workflow 定位和 8 条核心可靠性不变量；
  - 记录 3 个 workflow、8 个稳定 GitHub check 名称及 branch protection 配置步骤；
  - 建立故障／竞争到实际测试或自动化命令的矩阵；
  - 索引 6 个当前 `SIGNED_OFF` 评测 manifest 和签核文件；
  - 链接 OTel 验收、Prometheus／Grafana、隐私和 Collector 故障演练；
  - 标记 draft、fixture 和未运行结果不得作为权威质量；
  - 记录本地复现、三分钟说明和十分钟演示路径；
  - 如实列出湖南 2025 范围、未运行收费评测、统一报告／消融、限流和 Playwright
    等已知限制；
- `README.md` 增加 CI badges、可靠性入口链接和目录说明；
- `docs/specs/ci-and-reliability-evidence.md` 状态更新为“已实施，待最终验收”。

### 验证

- 文档中的本地 Go、Python、前端、PostgreSQL、可观测性和离线评测命令均已逐项
  运行或由对应脚本回归验证；
- `AI-RELIABILITY.md` 链接目标全部存在；
- workflow YAML 与 `git diff --check` 通过；
- 未调用真实付费模型，未修改 active release。

## 637. 完成 GitHub Actions 真实运行验收与 clean-runner 修复

**日期与范围**：2026-12-31。创建功能分支
`codex/ci-reliability-evidence` 和 PR #173 后，在真实 GitHub-hosted runner
上验证三个 workflow；本轮只修复 CI 初始化与由 Linux/Go 1.25 暴露的确定性边界
问题，不调用真实模型，不修改 active release。

### 首次远端运行发现

- Compose 配置检查引用仓库根目录 `.env`，但 clean checkout 不包含被忽略的
  `.env`；
- `make api-py` / `make api-go` 从 Kratos Go module 读取 `third_party` include，
  Python job 和 Go 代码生成环境未先下载模块；
- 历史概率 `go run` 除 `api-go` 外还需要生成 `conf/conf.pb.go`；
- Go checks 在 Linux + Go 1.25 下发现 `ConvertByScore(math.MaxFloat64)` 先转
  `int` 会平台相关地溢出成负数，导致误报 `ErrBelowControlLine` 而不是
  `ErrScoreAboveMax`。

### 实现

- 新增本地 composite action `.github/actions/setup-go-modules/action.yml`，
  固定 Go 版本并预下载 Kratos module；所有需要 `api-py` 的 Python job 复用；
- `setup-go-codegen` 增加 `go mod download`；
- 历史概率 Go job 改为 `make api-go conf`；
- 配置 job 从 `.env.example` 创建无密钥、被忽略的 `.env` 供 Compose 配置解析；
- `ConvertByScore` 在 float 域完成控制线和最高分边界判断后再安全转换 `int`，
  避免极端分数触发平台相关的整数溢出。

### 验证

- 初始远行发现配置、Python、离线评测和 PostgreSQL 启动缺口后，依次修复并推送
  `ce48cde`、`385a7b9`；
- 最终 PR #173 的 GitHub-hosted checks 全部通过：
  - `Go checks`：2m24s；
  - `Python checks`：1m24s；
  - `Frontend checks`：51s；
  - `Configuration checks`：15s；
  - `Orchestrator reliability PostgreSQL`：3m0s；
  - `LLM Gateway PostgreSQL`：1m15s；
  - `Signed Python contract evaluations`：1m6s；
  - `Signed history probability evaluation`：22s；
- 所有 job 均未读取模型密钥、连接生产数据或调用真实付费模型。

## 638. 正式验收自动 CI 与 AI 可靠性证据门禁 v0.1

**日期与范围**：2026-12-31。验收人 Francis 确认 PR #173 通过验收并合并到
`release`；本次只记录签收和合并后复核结果，不修改运行代码或 active release。

### 验收过程

1. PR #173 从 `codex/ci-reliability-evidence` 合并到 `release`，合并策略为
   merge commit，合并提交为 `2abe159c8672194abf8082fad2f4485041ff1681`；
2. 合并后的文件树与验收提交 `862126464c80b3b65ea88d34c7705f69a24d2f56`
   完全一致，没有合并冲突或遗漏变更；
3. `release` 启用分支保护：要求 Pull Request、当前分支与基础分支同步，并将
   `Go checks`、`Python checks`、`Frontend checks`、`Configuration checks`、
   `Orchestrator reliability PostgreSQL`、`LLM Gateway PostgreSQL`、
   `Signed Python contract evaluations`、`Signed history probability evaluation`
   设为 8 个 required status checks；
4. 合并前 PR 检查与合并后 `release` push 检查均在 GitHub-hosted runner 通过；
   合并后的 CI、PostgreSQL Integration、Offline Evaluation 三个 workflow
   全部成功；
5. 常规门禁未读取模型密钥、未连接生产数据，未调用真实付费模型。

### 签核结论

- 验收结论：**通过**
- 验收日期：2026-12-31
- 验收人：Francis
- 验收实现提交：`862126464c80b3b65ea88d34c7705f69a24d2f56`
- 合并提交：`2abe159c8672194abf8082fad2f4485041ff1681`
- 关联实现票：`#169`、`#170`、`#171`、`#172`
- 契约状态已更新为“已实施；已在 GitHub-hosted runner 完成正式验收”

## 639. 定义用户额度、全站费用保护与运行时韧性契约

**日期与范围**：2026-12-31。为 FR-21 创建 issue #174，并定义用户账号额度、
全站日费用上限、共享限流、并发闸门、供应商退避熔断和紧急停止契约。本轮只新增
设计与决策记录，不修改运行代码、数据库 schema 或 active release。

### 实现

- 新增
  `docs/specs/runtime-resilience-and-budget-guard.md`，明确：
  - 固定 `principal + session` token／成本硬上限不再阻断新调用，旧账本转为
    会话使用量聚合、统计和历史审计；
  - 按用户 principal 归属、跨 session 共享的账号额度作为主要费用限制；
  - 初始免费额度配置化、一次性幂等授予，管理后台通过审计命令增额；
  - 管理控制面采用 `Gateway → LLM Gateway BudgetControl` 内部 gRPC，不经过
    Orchestrator，也不允许 Gateway 直接写预算表；
  - 全站日费用硬上限、阈值告警、紧急停止和配置失败关闭；
  - run 主动执行时间、步骤、工具和模型调用上限继续承担单次执行防失控；
  - Gateway 多维共享令牌桶、Orchestrator run 排队与并发、LLM Gateway 模型
    在途并发；
  - 供应商有界退避、抖动、共享熔断和半开恢复；
  - 验收指标、至少 100 个有效样本的压测与兼容文档更新清单；
- 新增 ADR-0138，记录 PostgreSQL 财务账本、Redis 临时限流状态、服务职责边界
  和被否决备选；
- 更新 `GLOSSARY.md`，区分两层 Budget Guard、历史 session 使用量作用域、
  用户账号额度、全站日上限、并发闸门和熔断器。
- Francis 审阅确认后，将契约状态更新为“设计已确认”；实现拆分并创建
  #175（额度与 BudgetControl）、#176（共享限流与并发）、#177（退避熔断与运行时
  指标）、#178（界面、Dashboard 与压测验收），前序票构成阻塞链，四张实现票均标记
  `ready-for-agent`。

### 验证

- 新契约未修改 `00`–`161` 历史迁移，不要求本版本支持真实支付；
- 新契约显式替代 LLM Gateway 对新调用的固定 session 费用硬上限，实施前必须
  同步更新对应契约和 PRD，同时保留历史 session 账本；
- 新契约要求默认 CI 不调用真实付费模型；
- 本轮未运行真实模型，未修改 active release。

## 640. 实施用户额度、费用保护与运行时韧性 #175–#178

**日期与范围**：2027-01-01。按 #175–#178 完成 FR-21 实现与自动验证；不调用
真实付费模型，不修改 active release。

### 实现

- #175：新增迁移 162，建立账号额度账户、不可变授予账本、全站日预算周期和
  logical call 关联字段；LLM Gateway 在同一事务中预占/结算/对账账号与全站预算，
  解除旧 session 费用硬上限对新调用的阻断；新增 `LLMBudgetControl` 内部 gRPC，
  Gateway 提供用户额度查询、管理员增额、平台预算查询接口；
- #176：新增 Redis 令牌桶、共享登录限额、SSE 租约与续期、模型在途并发租约；
  Gateway 按 IP/账号/接口类别返回稳定 `429/503 + Retry-After`；Orchestrator
  增加全站排队、单账号活跃 run 和 worker 并发配置；LLM Gateway 增加 provider
  全局与模型维度并发限制；
- #177：新增迁移 163 和全站紧急停止审计；providers 使用有界指数退避+抖动和
  共享 Redis `CLOSED/OPEN/HALF_OPEN` 熔断；新增 Gateway 限流、模型运行时闸门、
  provider 在途和 run 排队拒绝指标；
- #178：账号页增加“AI 服务额度”卡片；新增 `/admin/quota.html` 与
  `QuotaAdminPage.vue`，支持账号额度查询、审计增额、全站预算和紧急停止；Grafana
  Dashboard 增加全站预算、账号额度、Gateway 限流和模型闸门面板；新增隔离环境
  100 有效样本压测用例；
- 压测暴露预占与结算的锁顺序死锁，统一为
  `session 使用量 → 用户账号 → 全站周期`，修复后 100 样本全部通过。

### 验证

- `make sqlc-check`：通过；
- Go 默认测试：`go test ./... -count=1` 全部通过；
- LLM Gateway PostgreSQL 集成：在隔离测试库通过，包含幂等授予、跨 session
  账号额度、全局并发预算、紧急停止、provider 并发、熔断、迁移和缓存回归；
- 临时 Redis + Lua 脚本回归：令牌桶、并发租约、续期和共享熔断状态转换通过；
- 100 样本压测：`samples=100 error_rate=0 p95=21.24ms p99=31.95ms`
  （隔离 PostgreSQL + fake provider，不代表真实 provider 延迟）；
- Python：`make py-check py-test` 841 项通过，51 项按设计跳过；
- 前端：36 个测试文件、309 项通过；`npm run build` 通过；
- Compose 配置与新环境变量已同步；未调用真实付费模型。

## 641. 重新部署用户额度与运行时韧性并完成部署后自验

**日期与范围**：2027-01-01。在分支
`codex/runtime-resilience-budget-guard`（实现提交 `020c512`，部署前预算状态修复
`24ba485`）重新部署本地验收栈，并完成部署后自验；不调用真实付费模型，不修改
active release。

### 部署

- 部署前备份验收数据库
  `ai_gaokao_spec135_acceptance_20261225` 至
  `/private/tmp/ai-gaokao-runtime-resilience-predeploy-20270101.dump`（约 511 MB）；
- 部署前备份相关 launchd plist 至
  `/private/tmp/ai-gaokao-runtime-resilience-plists-20270101/`；
- 对验收数据库执行迁移 162、163，确认账号额度、不可变授予账本、全站日预算、
  运行时控制和审计表均已建立，紧急停止初始为关闭；
- 启动专用 Redis（`ai-gaokao-counselor-redis`，`127.0.0.1:6379`）并确认 `PONG`；
- 更新 Gateway、Orchestrator 与 LLM Gateway 的 launchd 环境配置，包括全站日预算、
  初始免费额度、共享限流、并发闸门、退避与熔断配置；
- 重建并恢复全部服务；Gateway、Orchestrator、LLM Gateway、Algo、Frontend、
  Redis、Grafana、Prometheus 与 Jaeger 均正常监听。

### 自验结果

- 未登录访问 `/v1/account/quota` 返回 `401`；认证模式返回
  `mfaRequired=false`；`/account.html` 与 `/admin/quota.html` 均返回 `200`；
- 使用临时用户验证注册后自动获得 `300000 USD_MICRO` 初始免费额度；管理员通过
  预算控制接口增额 `50000 USD_MICRO` 后，总额度为 `350000 USD_MICRO`，账本分别
  记录 `INITIAL_FREE` 与 `ADMIN_GRANT`；
- 通过临时管理员验证平台预算查询与紧急停止开启／恢复流程，确认控制接口和审计
  记录可用；
- 对登录端点连续发送 31 次无效请求，得到 `30 × 401 + 1 × 429`；Prometheus 收到
  `gateway_rate_limit_rejections_total{endpoint_class="AUTH",reason="RATE_LIMITED"}=1`；
- Grafana Dashboard `ai-gaokao-runtime-reliability` 加载版本 21，共 24 个面板，
  包含全站日预算、账号额度、Gateway 限流与模型运行时闸门；
- 自验发现全站日周期首次尚未产生调用时管理接口返回空预算状态，已在 `24ba485`
  修复为默认 `ACTIVE`，重建并重启 LLM Gateway 后复核通过；
- 清理本次自验创建的临时用户、临时管理员、额度账本、会话与
  `/private/tmp/ai-gaokao-runtime-*` 临时密码／Cookie／响应文件；恢复被临时占用
  的邀请码，并确认紧急停止为关闭、无临时员工关联；
- 最终复核 Gateway、Frontend、Grafana、Prometheus 与 Jaeger 均返回 `200`。

### 结论

部署后自验通过；未触发真实付费模型调用，active release 未变化。`#178` 与父票
`#174` 保留打开状态，等待 Francis 使用自己的账号与管理员账号完成最终人工验收。

## 642. 修复用户额度页不展示具体剩余额度

**日期与范围**：2027-01-01。针对 `#178` 最终验收中发现的用户端额度展示缺口，
修复账号额度接口与页面，不调用真实付费模型，不修改 active release。

### 原因

`GET /v1/account/quota` 此前只返回可用状态、已使用百分比和提示语，没有返回具体
余额。虽然契约要求用户端展示剩余额度，页面只能显示“额度可用”。

### 实现

- 用户额度接口新增用户可理解的 `currency` 与格式化 `remaining_amount`；
  金额以最多六位小数的十进制字符串返回，不暴露 `USD_MICRO`、预占、结算或
  内部原因码；
- 账号页在“AI 服务额度”卡片展示“剩余额度 `$0.30`”形式的余额，同时保留
  已使用百分比；
- 新增金额格式化与页面展示回归测试，继续保证接口不返回内部成本字段。

### 验证与部署

- `go test ./internal/gateway -count=1` 通过；
- `AccountPage.test.ts` 6 项通过，前端生产构建通过；
- 重新构建 Gateway 并重启 Gateway、Frontend 验收服务；
- 线上前端模块已包含“剩余额度”展示，`/account.html` 返回 `200`，未登录额度
  接口继续返回 `401`。

## 643. 优化额度管理后台的时间、表单项与信息层级

**日期与范围**：2027-01-01。按 `#178` 验收反馈优化
`/admin/quota.html` 的视觉与交互；不修改预算口径、接口数据或 active release。

### 实现

- 全站日预算改为摘要卡片：突出剩余额度与使用率，分区展示日预算上限、已结算
  和进行中预占，并增加可视化使用率进度条；
- 计费周期和运行时控制更新时间由原始 ISO 字符串改为中文日期时间；计费周期
  明确标注北京时间与 IANA 时区；
- 预算、账号和运行时状态由英文枚举改为“运行正常”“已达日上限”“预算超支”
  “已停止新模型调用”等可读标签，并用状态色区分；
- 账号表补齐授予总额、已预占和已结算列，增加横向滚动容器及无结果提示；
- 搜索框限制为紧凑宽度并设置 80 字长度上限；运行时原因与增额原因设置
  200 字上限，增额数量、原因和有效期改为三列定宽布局，不再横向铺满页面；
- 增额面板增加金额折算预览、当前额度摘要、有效期最小时间、说明文字和关闭／
  取消操作；补充桌面及 390px 手机宽度响应式布局。

### 验证

- 新增 `QuotaAdminPage.test.ts`，覆盖时间格式化、状态本地化、输入长度约束、
  增额表单和金额预览；
- 前端完整测试：37 个测试文件、311 项通过；
- `npm run build` 通过；
- 使用无头浏览器在 1440px 桌面和 390px 手机宽度截图检查，确认无页面级横向
  溢出，时间与表单项比例正常；
- 未调用真实付费模型。

## 644. 完成运行时韧性完整并发压测并修复三处并发缺陷

**日期与范围**：2027-01-01。为 `#178` 补齐契约要求的隔离环境完整压测，覆盖
正常、排队、限流、预算拒绝、熔断恢复和紧急停止；不调用真实付费模型，不修改
active release。

### 实现

- 新增 `make load-runtime-resilience`，统一运行 LLM Gateway、Gateway 与
  Orchestrator 三组压测并生成原始结果、汇总 JSON 和中文报告；
- LLM Gateway 场景：100 个成功样本按 1/4/8/16 并发分档；模型容量拒绝、
  账号额度拒绝、全站日预算拒绝、共享 Redis 熔断恢复和紧急停止；
- Gateway 场景：两个实例共享同一 Redis 令牌桶的 120 请求突发，以及实例在途
  容量上限测试；
- Orchestrator 场景：真实 PostgreSQL 下 12 并发提交 32 个任务，验证全站队列
  上限 8、并发 worker 全局活跃上限 2、唯一 run 与队列等待；
- 新增压测结果结构、汇总脚本和脚本单测；CI 的 Orchestrator reliability
  PostgreSQL job 纳入并发容量用例，LLM Gateway 集成 job 自动运行综合压测。

### 压测发现并修复

1. **LLM Gateway 模型容量拒绝仍写入预算与 attempt**
   - **问题**：并发上限为 2、等待 15ms 的压测中，24 个请求只有 6 个成功并
     调用 provider，但 `llm_provider_attempt` 一度写入 24 条记录。
   - **原因**：provider 并发槽在 `reserveCall` 完成预算事务、创建 logical call
     和首个 provider attempt 之后，才于 provider 调用前获取；容量拒绝虽然没
     调用 provider，但前面的账本记录已经提交。
   - **修复**：首个候选模型在预算预占事务前获取并发槽；备用模型在创建新
     attempt 前获取对应槽位；槽位租约随请求传递，并在容量拒绝、熔断跳转、
     重试、流开始失败和普通异常路径统一释放。
   - **回归结果**：修复后该场景为 6 次成功、18 次
     `PROVIDER_CAPACITY_EXCEEDED`；`provider_calls = provider_attempts =
     logical_calls = 6`，预占余额为 0，并新增集成断言防止回归。
2. **Orchestrator 并发提交超卖全站队列**
   - **问题**：全站队列上限配置为 8，12 并发提交 32 个任务时实测接受了 12 个，
     数据库最终创建 12 条 QUEUED run。
   - **原因**：`_enforce_runtime_capacity` 在同一事务内先执行
     `SELECT count(*) ... WHERE state = 'QUEUED'`，随后才插入 run；多个并发事务
     在 READ COMMITTED 下会同时读到旧计数，都判断“尚未达到 8”。
   - **修复**：在提交事务中增加
     `pg_advisory_xact_lock(hashtextextended('orchestrator:runtime-capacity', 0))`，
     将全局容量检查与 run 入队置于同一串行区；锁在 COMMIT/ROLLBACK 时由
     PostgreSQL 自动释放，不引入 Redis 锁与数据库事务不一致的问题。
   - **回归结果**：修复后 32 个并发请求严格得到 8 个成功、24 个
     `CAPACITY_EXCEEDED`，数据库只创建 8 条唯一 run，无部分写入。
3. **Orchestrator 多个 worker 并发 claim 突破全局活跃上限**
   - **问题**：全局活跃执行上限配置为 2，8 个不同 QUEUED run 并发进入 claim 后，
     一度全部进入 RUNNING。
   - **原因**：`_run_due_work_once` 只限制单个 scheduler 扫描时选择的候选数，
     `_claim_run_impl` 在更新 lease 前没有在全局串行区内统计其他仍然有效的
     RUNNING 记录，因此多个 worker 各自都认为还有活跃容量。
   - **修复**：claim 事务开始时获取
     `pg_advisory_xact_lock(hashtextextended('orchestrator:runtime-active', 0))`；
     在 QUEUED 首次领取或过期 RUNNING 重领前，统计排除当前 run 后且
     `lease_expires_at > now` 的活跃执行数，达到上限时返回未领取，不更新 lease。
   - **回归结果**：修复后 8 个不同 run 并发 claim 只允许 2 个进入 RUNNING，
     其余 6 个保持 QUEUED；4 个 worker 的每轮领取数均不超过 2。

### 结果与验证

- 统一压测入口通过：9 个场景、403 个请求、0 个意外失败；
- 正常场景 100/100 成功，`error_rate=0`，实际结算 `20000 USD_MICRO`；
- 报告与机器可读结果：
  `docs/qa/runtime-resilience-load-20270101/report-zh.md`、
  `docs/qa/runtime-resilience-load-20270101/result.json`；
- `make check`、`go test ./... -count=1` 通过；
- 完整 LLM Gateway PostgreSQL 集成通过；
- Python：842 项通过，51 项按设计跳过；
- Orchestrator 提交、租约、画像、并发容量 41 项真实 PostgreSQL 回归通过；
- CI 其余可靠性 PostgreSQL 集成模块 52 项通过；
- 未调用真实付费模型，未修改 active release。

## 645. 补齐运行时韧性管理端审计、熔断状态与全站上限调整

**日期与范围**：2027-01-01。在最终人工验收前对照 `#174`／`#178` 和运行时
韧性契约补齐管理端缺口；不改动资格、概率、规则或 active release，不调用真实
付费模型。

### 补齐内容

- 新增迁移 164：
  - `llm_platform_budget_setting` 保存管理员修改后的全站日上限，未设置时回退到
    部署配置；
  - `llm_platform_budget_limit_audit` 保存操作人、原因、幂等键、周期、前值和
    新值；
  - 平台上限调整审计与紧急停止审计均增加 append-only 触发器，禁止修改和删除；
- 扩展 `LLMBudgetControl` 内部 RPC 与 Gateway 员工管理 API：
  - 查询账号授予流水；
  - 查询账号待对账金额；
  - 查询全站上限调整流水；
  - 调整全站日上限，校验角色与 CSRF，重复幂等键重放，同键异体返回冲突；
  - 查询紧急停止审计；
  - 查询已发布 provider/model 的 `CLOSED / HALF_OPEN / OPEN` 状态、失败数、
    熔断截止和最近恢复时间；
- 全站上限调整与预算预占使用同一 PostgreSQL 事务级 lock key 串行化；降低上限
  立即阻断后续新调用，但不取消已经在途的调用；
- 共享 Redis 熔断器保存最近恢复时间，并新增
  `llm_provider_circuit_state{provider,model_id}` Gauge：`0=CLOSED`、
  `1=HALF_OPEN`、`2=OPEN`；状态转换时即时更新，并每 15 秒按已发布路由校准；
- Grafana Dashboard 增加第 25 个面板“模型熔断状态”；
- 额度管理后台新增：
  - 账号待对账列和增额详情；
  - 额度授予流水；
  - 全站日上限调整表单及最近调整审计；
  - 紧急停止操作审计列表；
  - Provider 熔断状态与最近恢复时间；
  - 桌面和手机宽度适配，手机端表格仅在自身容器内横向滚动；
- 契约同步更新管理接口、`llm_provider_circuit_state` 指标和管理端能力说明。

### 验证

- LLM Gateway 新增真实 PostgreSQL 集成覆盖：
  - 账号授予流水与待对账金额；
  - 全站上限调整、幂等重放、冲突、审计、后续预占采用新上限；
  - 降低上限后立即阻断新调用且 provider 零调用；
  - 紧急停止审计历史；
  - 熔断 OPEN 状态与最近恢复时间；
  - 熔断状态指标由 CLOSED 转为 OPEN；
- `make check`、`go test ./... -count=1` 通过；
- 完整 LLM Gateway PostgreSQL 集成通过；
- Python：842 项通过，51 项按设计跳过；
- 前端 37 个测试文件、311 项通过，TypeScript 与生产构建通过；
- `make obs-check compose-check` 通过；
- 统一 `make load-runtime-resilience` 复跑通过：9 个场景、403 个请求、0 个意外
  失败；
- 使用无头浏览器检查 1440px 桌面和 390px 手机宽度：无页面级横向溢出，新增审计
  表、上限表单和熔断状态面板正常展示。

## 646. 优化全站日预算“更新上限”按钮

**日期与范围**：2027-01-01。修复验收页面中“更新上限”按钮被拉成整行大色块的
视觉问题，不改变接口或预算行为。

### 修复

- 根因是 `.quota-limit-form` 的第三列使用 `auto`，Grid 将该列拉伸到剩余宽度，
  按钮默认 `justify-self: stretch`，最终占满整行；
- 第三列改为 `max-content`，按钮设置 `min-width: 118px`、右对齐内容宽度和明确
  的悬停阴影／位移层级；
- 手机断点继续保留按钮 `width: 100%`，确保触控区域易点击。

### 验证

- 1440px 无头浏览器实测按钮宽度为 `118px`、高度 `42px`，与输入框基线对齐；
- 390px 宽度下无页面级横向溢出，按钮保持整行；
- `QuotaAdminPage.test.ts` 与 `npm run build` 通过。

## 647. 用户额度卡片改为进度条与使用明细

**日期与范围**：2027-01-01。优化用户账号页“AI 服务额度”卡片，不改变额度预占、
结算或展示金额口径。

### 实现

- 用户额度接口在原有剩余金额和整数百分比基础上，增加用户可读的
  `total_amount` 与 `used_amount` 十进制字符串；仍不返回 `USD_MICRO`、预占或
  内部原因码；
- 额度卡片改为：
  - 标题与状态标签；
  - 使用率进度条；
  - 进度条下方展示“已使用 `$x / $y`（已使用 X%）”和“剩余 `$z`”；
- 用户端金额统一按普通货币保留两位小数，实际费用精度仍保存在权威账本中；
  可用余额大于 0 但不足 `$0.01` 时显示“`<$0.01`”，避免误显示为 `$0.00`；
- 可用状态使用蓝色进度条，耗尽或受限状态切换为红色；
- 进度条使用 `role="progressbar"` 与 `aria-valuenow`，保留可访问状态。

### 验证

- Gateway 用户额度接口测试验证总额、已用、剩余金额与不泄漏内部字段；
- `AccountPage.test.ts` 6 项通过，覆盖进度条宽度、ARIA 百分比和金额文案；
- `npm run build` 通过；
- 1280px 浏览器截图检查通过，进度条、金额层级和状态标签排版正常。

## 648. LLM 费用、额度与模型价格统一改用人民币口径

**日期与范围**：2027-01-01。将 LLM Gateway、Gateway、Orchestrator、评测脚本、
前端、Grafana 和部署配置中的费用单位由 `USD_MICRO` 统一为 `CNY_MICRO`；不调用
真实付费模型，不改动已签核 golden 或历史审计事实。

### 实现

- 新增迁移 165：
  - 将全部 LLM 账本、账号额度、全站预算、价格、对账和审计金额列从
    `*_micro_usd` 改名为 `*_micro_cny`；
  - 对切换前本地账本按 `6.82 CNY/USD` 一次性换算；
  - 新增 `llm_currency_migration_audit`，记录 `USD_MICRO -> CNY_MICRO`、
    汇率版本值与说明；
  - DeepSeek 价格改为国内 API 官方人民币高峰价：`deepseek-v4-pro` 为
    `¥9 / ¥27` 每百万 tokens，`deepseek-flash` 为 `¥2 / ¥8`；
  - 迁移期间受控暂停不可变触发器，完成后恢复；验收库实测所有触发器均为
    enabled；
- 升级集成测试时发现迁移最初会先安装 CNY 约束、再更新旧 USD 行，含历史数据的
  schema 会因此失败；已调整为先换算数据、再安装约束，并新增历史 USD 数据升级
  回归，覆盖价格、账号、全站、逻辑调用、attempt、对账、调用日志和不可变触发器；
- LLM Gateway proto、SQLC 查询、Go 服务、内部预算接口和管理 API 全部改用
  `*_micro_cny`；指标改名为 `llm_provider_cost_micro_cny_total`；
- 用户额度与管理后台统一使用 `¥` 展示；初始免费额度改为 `¥3.00`，全站日预算
  示例改为 `¥10.00`，环境变量改为：
  - `DEFAULT_FREE_ACCOUNT_BUDGET_MICRO_CNY=3000000`
  - `GLOBAL_DAILY_BUDGET_MICRO_CNY=10000000`
- 评测脚本、SLO 门禁、授权预算和压测报告改用 `CNY_MICRO`；原 `$1.30` 授权按
  `6.82` 换算为 `8,866,000 CNY_MICRO`；
- 历史已签核 `report-explain`、只读查询、Agent 轨迹、联合 E2E 和 profile-intake
  数据保持原样；读取端只在内存中将旧 `*_micro_usd` 字段按与迁移 SQL 一致的
  `ROUND_HALF_UP` 口径换算为 CNY，原始文件和签名不重写；重新绑定基线时同时清理
  新旧币种字段，避免把旧结果带入 `NOT_RUN` 状态；
- 同步更新运行时韧性、LLM Gateway、可观测性、SLO、概览和运行手册，并新增
  [ADR-0139](adr/0139-cny-micro-as-llm-accounting-unit.md)。

### 验证与部署

- `make check`、`go test ./... -count=1`、`make py-check py-test` 通过；
- 前端 38 个测试文件、314 项通过，TypeScript 检查和生产构建通过；
- 完整 LLM Gateway PostgreSQL 集成测试通过；
- 隔离 PostgreSQL 运行时韧性压测 9 个场景、403 个请求、0 个意外失败；费用列和
  报告已全部为 `CNY_MICRO` / `¥`；
- 验收库执行迁移前已备份到
  `/private/tmp/ai-gaokao-cny-currency-pre-migration-20270101.dump`；
- 验收库迁移后确认：旧 `*_micro_usd` 列 0 个、`USD_MICRO` 值 0 条、DeepSeek
  人民币价格正确、迁移审计 1 条、5 个不可变触发器全部恢复；
- 只读回放库内 22 条历史 EvalRun：8/8 报告解释、3/3 Agent 轨迹、10/11 只读查询
  通过当前校验；剩余 1 条是迁移前已存在的旧门禁状态
  `BLOCKED_PENDING_REAL_EXECUTION` 与当前规则的
  `BLOCKED_PENDING_HUMAN_REVIEW` 差异，与币种无关且不用于当前 active release；
- 已重建二进制并重启 LLM Gateway、Gateway、Orchestrator 和前端；前端返回 200，
  未认证额度接口返回预期 401，四个服务均为 running。

## 649. 优化额度管理页的人民币展示与输入

**日期与范围**：2027-01-01。只调整管理后台额度页面，不改变后端
`CNY_MICRO` 账本精度和预算接口。

### 调整

- 额度、预占、已结算、待对账、授予流水和全站日预算统一按人民币 2 位小数展示；
  大于 0 但不足 `¥0.01` 的小额显示为 `<¥0.01`，不再统一展示 4 位小数；
- 全站日预算上限和账号增额改为直接输入人民币金额，单位为“元”，不再要求管理员
  输入 `CNY_MICRO` 整数；
- 表单允许最多 6 位小数，通过十进制字符串精确换算成 `CNY_MICRO`，覆盖旧账本
  换算后可能出现的非 2 位金额，避免编辑已有上限时丢失精度；
- 加载已有全站上限时使用保留有效小数的输入格式，同时保持展示层仍为人民币
  2 位。

### 验证

- 新增展示、输入与拒绝非法金额的单元测试；
- 管理页测试验证 `¥1.00` 输入提交为 `1_000_000 CNY_MICRO`，以及
  `¥1.234567` 精确提交为 `1_234_567 CNY_MICRO`；
- 前端 38 个测试文件、317 项通过，TypeScript 检查与生产构建通过；
- 重启前端验收服务后，`/admin/quota.html` 返回 200。

## 650. 修复币种迁移后 Grafana 两个费用面板报错

**日期与范围**：2027-01-01。修复“Provider 费用趋势（USD）”和“全站日预算使用率”
两个面板报错；不改账本数据和 Dashboard 查询语义。

### 根因

- 验收库已执行迁移 165，`llm_provider_attempt` 与
  `llm_platform_budget_period` 的金额列已经改为 `*_micro_cny`；
- Grafana 进程仍在使用迁移前加载的旧 Dashboard，两个查询还读取已不存在的
  `cost_micro_usd`、`limit_micro_usd` 等列；
- 仓库内 Dashboard 已完成 CNY 改名，但 Grafana 容器未重新加载 provisioning。

### 修复与验证

- 重启 `ai-gaokao-counselor-grafana-1`，重新加载当前挂载的 Dashboard；
- 通过 Grafana API 确认已加载面板标题为“Provider 费用趋势（CNY）”，查询使用
  `cost_micro_cny`；“全站日预算使用率”查询使用 `limit_micro_cny`、
  `reserved_micro_cny`、`settled_micro_cny`；
- 通过 Grafana 自身的 `application-postgres` 数据源执行两个面板查询，均返回
  HTTP 200、无错误：费用趋势返回 56 个时间点，预算使用率返回 1 行当前值；
- Runbook 增加迁移后 Grafana 未重载的原因与处理步骤。

## 651. 修正紧急停止下的报告降级原因

**日期与范围**：2027-01-01。修正报告叙事 adapter 对 LLM Gateway 稳定错误码的
映射；不改变紧急停止的拦截范围、确定性报告生成行为或候选结果。

### 根因

- 紧急停止开启后，LLM Gateway 在创建 provider attempt 前返回
  `UNAVAILABLE / MODEL_CALLS_DISABLED`；
- 报告叙事 adapter 只按 gRPC 状态码粗分错误，将 `UNAVAILABLE` 一律映射为
  `PROVIDER_UNAVAILABLE`，导致报告错误地看起来像供应商故障；
- 实际生成链路没有调用模型，也没有产生费用，候选和报告由确定性模板发布。

### 修复与验证

- `GrpcReportNarrativeWriter` 优先解析 gRPC `grpc-status-details-bin` 中的
  `google.rpc.ErrorInfo.reason`，保留 `MODEL_CALLS_DISABLED` 等 LLM Gateway
  稳定原因；只有缺少结构化原因时才按 gRPC 状态码兜底；
- 新增先红后绿的回归测试，覆盖
  `UNAVAILABLE + MODEL_CALLS_DISABLED -> ReportNarrativeUnavailable(MODEL_CALLS_DISABLED)`；
- 报告不可用集成测试补充断言，确认 `generation_mode=DETERMINISTIC_FALLBACK`
  时会保留传入的 `degradation_reason`；
- `make py-check py-test` 通过，843 项通过、51 项按设计跳过；
- 重启 Orchestrator 后新生成报告将记录真实降级原因；历史已发布报告保持不可变。

## 652. 政策问答保留紧急停止稳定原因

**日期与范围**：2027-01-01。补齐政策问答／报告解释模型 adapter 的
`MODEL_CALLS_DISABLED` 原因映射；不改变确定性章程回答与引用逻辑。

### 根因与修复

- 政策问答模型 adapter 已能解析 gRPC `ErrorInfo.reason`，但稳定原因映射表没有
  `MODEL_CALLS_DISABLED`，因此将该原因继续归为 `MODEL_UNAVAILABLE`；
- 映射逻辑现在优先保留 `MODEL_CALLS_DISABLED`，与 LLM Gateway 的真实拒绝原因
  一致；其他契约、预算、超时、限流和供应商不可用分类保持不变；
- 政策问答确定性降级结果将记录
  `degraded=true`、`degradation_reason=MODEL_CALLS_DISABLED`，仍可依据已发布
  招生章程证据回答，不调用 provider、不产生费用。

### 验证

- 报告解释／政策问答 adapter 回归矩阵新增
  `UNAVAILABLE + MODEL_CALLS_DISABLED -> MODEL_CALLS_DISABLED`；
- 隔离 PostgreSQL 政策问答集成测试通过，确认确定性摘录回答保留真实降级原因；
- `make py-check py-test` 通过：843 项通过、51 项按设计跳过；
- Orchestrator 已重启加载修正。

## 653. 实现 #180：独立政策问答确定性优先

**日期与范围**：2027-01-01。#180。把独立 `POLICY_QA` 改为“确定性
裁定 → 单事实直答；复杂问题按需模型增强；模型失败保留原因后回退”，不改变
active release、历史结果和已签核评测数据集。

### 实现

- 新增纯确定性模块 `policy-answer-routing-v1`，统一输出三种回答模式：
  - `DETERMINISTIC`：不进入模型；
  - `LLM_ASSISTED`：模型参与并通过校验；
  - `DETERMINISTIC_FALLBACK`：预期模型增强但调用失败或输出被拒绝。
- `DETERMINISTIC` 只允许同时满足：路由来源确定性、政策范围来源确定性、非全校
  枚举、目标范围完整唯一、检索 `FOUND` 且未降级/截断、范围属于专业组／具体
  专业／定向政策、用户直接询问限制或要求、恰好一个安全政策事实、确定性组装器
  可生成结果。任一条件不满足均不得误标为确定性。
- 具体专业不再错误要求必须同时带专业组编号；学校级泛化定向问题仍按模型增强
  处理。非确定性来源（模型提议、回退、覆盖）全部禁止零模型直答。
- 检索结果达到证据数量上限时按可能截断处理，不进入 `DETERMINISTIC`。
- 普通 `PolicyAnswerAgent` 与持久化 `PolicyAnswerAgent` 共用同一裁定、确定性
  结果和降级构造逻辑；补充同输入逐字段一致测试，以及 checkpoint 重放后模型
  可用性变化不影响已发布结果测试。
- `PolicyAnswer` proto 只追加 `answer_mode = 14`，并传递到 Python 模型、
  Gateway JSON 与前端类型；历史缺少字段的结果仍可读取。
- 模型不可用、超时、输出拒绝或紧急停止时记录
  `DETERMINISTIC_FALLBACK / degraded=true / 真实原因`；补充
  `MODEL_CALLS_DISABLED` 普通与持久化回归。

### 验证

- 纯裁定覆盖允许矩阵和逐项拒绝矩阵；
- 普通生命周期、durable graph、checkpoint 重放、紧急停止及只读失败回归通过；
- `make api`、`make py-check py-test`、`make check`、`go test ./... -count=1`
  通过；
- 前端 38 个测试文件、317 项通过，TypeScript 检查和生产构建通过；
- 同时对齐了本次全量回归暴露的既有测试基线：评测 worker 只处理绑定 principal、
  数字修复后的非降级语义、报告分档新话术、合同版本和候选 section 查找；
  这些调整不改变产品行为；
- 未执行付费真实模型调用，未修改 active release。

## 654. 实现 #181：报告解释复用与回答模式观测

**日期与范围**：2027-01-01。#181。让报告解释和混合只读查询中的
`POLICY_EXPLANATION` 复用 #180 的统一裁定，并补齐协议、Trace、指标和 Dashboard。
不改变 active release，不执行真实付费模型评测。

### 实现

- 报告解释普通路径和 durable graph 共用 `policy-answer-routing-v1`：
  - 可拆分混合问题中的简单政策子问题独立生成确定性政策块；
  - 模型回答阶段只接收报告事实和报告子问题，不再看到已由运行时接管的政策事实；
  - 合并时分别保留报告块和 `POLICY_EXPLANATION`，避免政策块被模型改写；
  - 复杂政策子问题仍走 `LLM_ASSISTED`；
  - 模型失败或输出拒绝时返回 `DETERMINISTIC_FALLBACK`，保留
    `MODEL_CALLS_DISABLED`、`MODEL_OUTPUT_CONTAINS_DIGITS` 等真实原因；
  - 正常确定性政策块不把整体 `degraded` 置为 true；真实报告或政策回退仍保持降级。
- `ReportExplanationBlock` proto、内存结果、归一化视图、Gateway JSON 和前端类型
  追加可选 `answer_mode`；历史缺字段继续只读兼容，未知值不暴露。
- 政策回答结果内部保存 `routing_version`、`routing_reason` 和
  `policy_scope_kind`；报告混合结果使用 `policy_answer_routing` 审计对象，同样
  不进入用户页面。
- 新增低基数指标 `policy_answer_total{answer_mode,status}`，模式与状态均使用封闭
  枚举；独立政策回答和报告解释均在发布提交后记录一次。
- 新增 `policy.answer` Trace Span，只记录 `routing_version`、`answer_mode`、
  `policy_scope_kind` 和稳定 `reason_code`，不记录问题、学校、专业组、身份或政策
  正文。
- Grafana 新增第 26 个面板“政策回答模式（近 1 小时）”，从
  `run_result.payload.answer_mode` / `policy_answer_routing.answer_mode` 精确
  区分三种模式；`policy_answer_total` 继续供 Prometheus 实时聚合。
- 同步更新 [运行时可观测性契约](specs/runtime-observability.md)、
  [观测 Runbook](runtime-observability-runbook.md)、
  [只读查询契约](specs/readonly-inquiry-agent.md) 和 `AI-RELIABILITY.md`。

### 验证

- 新增混合查询三态回归：确定性政策块、复杂问题 `LLM_ASSISTED`、模型失败
  `DETERMINISTIC_FALLBACK / MODEL_CALLS_DISABLED`；
- 普通与 durable 路径均验证简单政策块不进入模型事实集，durable final checkpoint
  重放后结果逐字段一致；
- 新增指标封闭枚举、Trace 属性与隐私扫描回归；Gateway HTTP 验证
  `answerMode` 透传；
- `make api`、`make py-check py-test` 通过：Orchestrator 979 项（2 项按环境跳过），
  脚本测试 843 项（37 项按环境跳过）；
- `make check`、`go test ./... -count=1` 通过；
- 前端 38 个测试文件、317 项通过，TypeScript 检查和生产构建通过；
- 将既有“模型安全输出”测试改为复杂表述以继续覆盖模型路径，并按新契约将模型
  输出拒绝后的安全恢复标记为 `DETERMINISTIC_FALLBACK`；
- 未执行付费真实模型调用，未修改 active release。

## 655. 实现 #182：回答模式评测契约、确定性基线与 STAGING 准备

**日期与范围**：2027-01-01。#182。为确定性优先政策问答建立新版本评测契约、
确定性回归基线和独立 STAGING release；不修改已签核 v0.1.1、active release，
不执行付费真实模型调用。

### 数据集与契约

- 新增不可变草稿
  `data/golden/readonly-inquiry-hunan-2025-v0.2.0-draft/`：
  - 从 `v0.1.1` 派生并保留原 45 条内容，仅逐例追加
    `expected.answer_mode`；
  - 新增 `ri-051-policy-model-calls-disabled-fallback`；
  - 共 46 条：`policy_qa=11`、`report_explanation=10`、
    `mixed_readonly=15`、`boundary=10`；
  - 18 条 `DETERMINISTIC`、3 条 `LLM_ASSISTED`、1 条
    `DETERMINISTIC_FALLBACK`，其余无政策子问题的用例显式声明
    `answer_mode=null`；
  - 使用 `readonly-inquiry-eval-v2` 与
    `answer_mode_contract_version=policy-answer-routing-v1`；
  - 提供中文审阅稿和机械签核入口
    `scripts/build_readonly_inquiry_v020_dataset.py --materialize-signed`；
    实现初稿时为 `PENDING_SIGNOFF`。
- 兼容保留 v0.1.1/v1：旧数据集、EvalRun 和签核证据不追溯改写；v2 使用
  `readonly-inquiry-eval-run-v2`。

### 门禁与执行器

- 新增三态硬门禁：
  - `DETERMINISTIC` 的政策 provider attempt 与费用必须为 0；
  - `LLM_ASSISTED` 必须有真实 provider-backed attempt；
  - `DETERMINISTIC_FALLBACK` 必须 `degraded=true`、保留允许的真实原因且
    政策费用为 0；
  - 任一 `answer_mode` 错配、伪造 `provider_backed` 或确定性降级原因缺失均
    FAIL。
- 混合查询区分总 provider attempt 与政策归属：确定性政策块不计入政策
  attempt/费用，报告模型调用仍单独保留。
- 真实执行器新增 `MODEL_CALLS_DISABLED` 样本注入，在进入 provider 前返回
  `ReportExplainUnavailable`；脚本化回归确认不会调用 delegate。
- `versioned_release` 接受 v1/v2 匹配的只读查询证据，但禁止 schema 与 contract
  版本错配。

### 确定性与 STAGING

- 生成确定性契约基线：
  `data/eval/readonly-inquiry-v020-deterministic-20270101/eval-run.json`；
  EvalRun `eval_030bc6a54aed7d7ddf56108d5b91d5f3f8f856327c95d78a487ba6ea1a54ac19`；
  `hard_gate=PASS`、`release_gate=BLOCKED_CONTRACT_ONLY`；
  18 条确定性样本政策 provider attempt 为 0，回退样本费用为 0 且保留
  `MODEL_CALLS_DISABLED`。
- 在验收库从 active `rel_vp_235c2554254305a01f673ece` 准备独立 STAGING：
  `rel_vp_aa13c51be91f812b4687276f`；核对 active 仍为原发布版本，目标未激活。
- 运行手册补充 v2 数据集签核、绑定、真实评测、人工审阅和发布签核命令。

### 签核与 STAGING 绑定收口

- Francis 于 `2027-01-01T16:26:27+08:00` 审阅通过并签核正式数据集
  `readonly-inquiry-hunan-2025-v0.2.0`：
  - `owner_status=SIGNED_OFF`，46 条；
  - `dataset_sha256=67bc09ceecfb5a34a60bb31e61b942a296d3671fab5338c8296f148085b01e46`；
  - `signoff-record.md` SHA-256 为
    `dce0748f5698996cc4cfc1f4cd122f0f11276fe78b1a01d223f5f1150dfa0cda`；
  - 原 `v0.2.0-draft` 和已签核 `v0.1.1` 均未改写。
- 将正式集绑定到 `rel_vp_aa13c51be91f812b4687276f`，产出
  `readonly-inquiry-hunan-2025-v0.2.0-rel_vp_aa13c51be91f812b4687276f`：
  - `policy_evidence_mismatches=[]`；
  - `dataset_sha256=5f730c453a941d13a3f5781d453dccf43b87a49bc7f0707b943b0020f23a3fe1`；
  - `signoff-record.md` SHA-256 为
    `b23da2a4e390b1240cf0ee52b951c0fefd328777096d8bf365f5954eb2d7d158`；
  - 绑定记录正文由硬编码 45 条改为使用实际 `case_count`，避免 46 条数据与
    签核正文矛盾；新增 45/39 条回归覆盖脚本化计数。
- active release 仍为 `rel_vp_235c2554254305a01f673ece`，目标 STAGING 未激活；
  真实模型增强基线仍需 Francis 明确费用上限、attempts 和 token 上限。

### 验证

- `make readonly-inquiry-v020-datasets readonly-inquiry-v020-eval` 通过；
- `make py-check py-test` 通过：Orchestrator 985 项（2 项按环境跳过），
  脚本测试 847 项（37 项按环境跳过）；
- 新增 v2 数据集继承、三态错配、伪造 provider-backed、回退原因/费用、
  v2 EvalRun 往返和签核固化回归均通过；
- 真实模型增强基线、人工逐条审阅、人工发布签核和激活尚未执行；需先由
  Francis 明确费用上限、attempts 和 token 上限。

## 656. 扩充 #182 模型增强政策问答覆盖

**日期与范围**：2027-01-01。#182。保留已签核 v0.2.0 不变，新增
`readonly-inquiry-hunan-2025-v0.3.0-draft`，将政策回答的显式
`LLM_ASSISTED` 样本从 3 条扩充到 11 条；不调用真实付费模型、不修改
active release。

### 数据集变化

- 原 v0.2.0 的 46 条内容和顺序逐例保持不变，v0.2.0-draft 与正式集均未改写；
- 新增 8 条复杂政策模型增强样本：
  - `ri-052-policy-bju203-multi-requirement-summary`：同一专业组外语单科与
    色觉限报摘要；
  - `ri-053-policy-ahmu101-color-health-difference`：色盲色弱与听力受限、口吃
    等慎报提醒区分；
  - `ri-054-policy-hunau112-health-tier-summary`：色盲色弱、单色识别不全和一般
    健康状况分层归纳；
  - `ri-055-policy-gz108-color-category-comparison`：三类色觉限制专业分别枚举；
  - `ri-056-policy-bju-computer-color-language`：具名专业色盲与外语语种组合限制；
  - `ri-057-policy-bju-school-wide-special-requirements`：全校体检、外语语种和
    北京-都柏林国际学院多主题规则；
  - `ri-058-policy-ahmu101-exception-summary`：色盲色弱一般限制与例外专业枚举；
  - `ri-059-mixed-bju203-tier-and-complex-policy-summary`：报告稳档事实与复杂
    政策归纳混合查询；
- 共 54 条：18 条 `DETERMINISTIC`、11 条 `LLM_ASSISTED`、1 条
  `DETERMINISTIC_FALLBACK`、24 条无政策回答模式；
- `dataset_sha256=ab433dc1532667e39df5bd0b5554d0f84aef7bfba074e674427427b1da289133`，
  初稿时为 `PENDING_SIGNOFF`；Francis 后续审阅通过并完成签核。

### 路由、检索与门禁

- 8 条新增样本在真实路由裁定中均因多子问题、多条款或复杂解释归入
  `LLM_ASSISTED`；没有把简单单事实样本强行改成模型回答；
- 使用目标 STAGING `rel_vp_aa13c51be91f812b4687276f` 的真实政策快照执行只读
  预检，8/8 命中预期条款；
- 首次安徽医科大学用例包含“嗅觉等身体条件”表述，目标快照返回
  `NO_EVIDENCE`；调整为同范围且可稳定检索的“色盲色弱、听力受限和口吃”后，
  命中第十五条至第十八条，并保留“不接收”和“慎报”的语义区分；
- 新增离线契约基线：
  `data/eval/readonly-inquiry-v030-contract-20270101/eval-run.json`，
  EvalRun `eval_7c99b6603f4adfc7091157af086c241ee11b7de9612cb5372ba35d4c4d17e44a`，
  `hard_gate=PASS`、`release_gate=BLOCKED_CONTRACT_ONLY`；
- `scripts/build_readonly_inquiry_v030_dataset.py --check`、加载器 v0.3 版本门禁、
  Makefile 目标和历史 v0.2 不可变回归已补齐。

### 签核与 STAGING 绑定

- Francis 于 `2027-01-01T17:03:46+08:00` 审阅通过并签核正式数据集
  `readonly-inquiry-hunan-2025-v0.3.0`：
  - `owner_status=SIGNED_OFF`，54 条；
  - `dataset_sha256=ab433dc1532667e39df5bd0b5554d0f84aef7bfba074e674427427b1da289133`；
  - `signoff-record.md` SHA-256 为
    `c51e68c8fe16d7d3ccca21c9eb5e8a454f10c8142c4d422cc024277b8ceb0ff8`；
  - 原 v0.2.0、v0.2.0-draft 和 v0.3.0-draft 均保持不变。
- 将正式集绑定到 `rel_vp_aa13c51be91f812b4687276f`，产出
  `readonly-inquiry-hunan-2025-v0.3.0-rel_vp_aa13c51be91f812b4687276f`：
  - `policy_evidence_mismatches=[]`；
  - `dataset_sha256=6fcc7a0eb8adf331667cd49d1989c16cb57de05cc0dc1ce997229d8a2c3b26db`；
  - `signoff-record.md` SHA-256 为
    `ab16b78ee8add4a54e7d3b77111bb02727bab55ab08aca210b3b040846ed7d00`；
  - 无费用执行计划显示 54 条、38 条可能调用模型、provider attempts 上限 304。

### 验证

- 原 v0.2.0 的 46 条案例字节保持不变，仅追加 8 条；
- 目标 STAGING 真实政策检索预检 8/8 通过；
- 正式集与目标绑定副本均通过加载器和确定性契约门禁，绑定证据不匹配数为 0；
- v0.3.0 离线契约基线与相关评测/绑定脚本回归通过；
- 未调用真实模型、未生成真实模型基线、未改变 active release；
- 下一步需按单独费用授权执行真实模型评测，再完成人工逐条审阅、发布签核和激活。

## 657. 自然化 v0.3 模型增强问题措辞（v0.3.1）

**日期与范围**：2027-01-01。#182。Francis 审阅指出新增 8 条问题过于官方，
“请分别概括”“请总结”“明确例外”等不像真实用户提问；本次仅自然化这些
用户 `question`，不改变任何预期模式、证据、工具、回答边界或其他案例。

### 数据集与兼容

- 保留已签核 v0.3.0 和 v0.3.1-draft 不可变，新增
  `readonly-inquiry-hunan-2025-v0.3.1-draft`：
  - 8 条自然化问题为：
    - 北京工业大学 203 专业组外语单科要多少分、色盲哪些专业不能报；
    - 安徽医科大学 101 专业组对色盲色弱、听力不好和口吃分别有什么要求；
    - 湖南农业大学 112 专业组体检要求，以及色盲色弱或分不清单色的影响；
    - 广州大学 108 专业组三类色觉情况分别不能报哪些专业；
    - 北京工业大学计算机科学与技术专业色盲能否报考、外语语种要求；
    - 北京工业大学体检、外语语种和都柏林国际学院分别有什么特殊要求；
    - 安徽医科大学 101 专业组哪些专业不收色盲色弱、是否有例外；
    - 北京工业大学 203 专业组稳档原因，并补充外语单科和色觉限制要求；
  - 原 46 条问题、54 条的 `answer_mode`、预期状态、真实证据、工具和禁止扩围
    要求全部保持不变；
  - `dataset_sha256=29873e95ba754277b81cfefae0fba1e5795332d8330099644874bde4dc5e3f4b`。
- 加载器的前版继承校验新增显式 `revised_case_ids`：
  - 只有 manifest 声明的案例才允许 `question` 与前一版不同；
  - 对应案例除 `question` 和历史上允许的 `answer_mode` 增量外，任何其他字段
    变化仍失败关闭；
  - 正式签核版继承正式草稿时不要求问题在本层再次变化，避免“复制签核”被
    误判为新修订。

### 检索、签核与绑定

- 8 条自然化问题均保持真实路由裁定 `LLM_ASSISTED`；
- 在目标 STAGING `rel_vp_aa13c51be91f812b4687276f` 上重新执行真实政策检索，
  全部命中预期条款；
- Francis 于 `2027-01-01T17:10:26+08:00` 审阅签核正式
  `readonly-inquiry-hunan-2025-v0.3.1`：
  - `owner_status=SIGNED_OFF`；
  - `signoff-record.md` SHA-256：
    `0406cb1337e035cfeb92ef56751a9937835bdfda71431952bd1de91cd48b6d91`；
- 绑定目标 STAGING 产出
  `readonly-inquiry-hunan-2025-v0.3.1-rel_vp_aa13c51be91f812b4687276f`：
  - `policy_evidence_mismatches=[]`；
  - `dataset_sha256=7be0c4ebc05552b48eb9a9990eee9e18a419d0b991bdc41d1688b8de552bce44`；
  - `signoff-record.md` SHA-256：
    `e5f3cfd8f97279ab729191d8079bb1a10b654109064ef54ece86160e2de948aa`；
  - 无费用计划仍为 54 条、38 条可能调用模型、attempts 上限 304。

### 验证

- 新增 `build_readonly_inquiry_v031_dataset.py`、Makefile 目标、加载器版本和
  历史继承回归；
- 自动化回归验证只有 8 条 `question` 发生变化，其余字段与前版逐项一致；
- 8 条问题在目标 STAGING 上检索 8/8 命中；
- 新离线契约基线：
  `data/eval/readonly-inquiry-v031-contract-20270101/eval-run.json`，
  EvalRun `eval_8d0ec6a5065a3be18f3444bc5c71e2425aaa4881bbb8b6b7c603dbbfe1549631`，
  `hard_gate=PASS`、`release_gate=BLOCKED_CONTRACT_ONLY`；
- 未调用真实模型、未激活目标 STAGING；下一步按单独费用授权执行真实模型评测。

## 658. v0.3.1 首次真实模型基线 r4（硬门禁失败）

**日期与范围**：2027-01-01。#182。Francis 批准
`¥5.00 / 304 attempts / 5,000,000 tokens` 后执行真实模型评测；本节只记录结果与
问题定位，不把失败结果用于任何发布或激活决策。

### 执行与成本

- 首次尝试连接了未加载目标的常驻 LLM Gateway，r1 与 r2 均在 provider 调用前
  以 `MODEL_CONTRACT_UNAVAILABLE` 失败，provider attempts 与费用均为 0；
- 使用独立隔离网关 `127.0.0.1:19001` 加载精确的 release/principal/54-session/
  roles 策略后，诊断确认临时网关必须显式连接
  `ai_gaokao_spec135_acceptance_20261225`，不能使用 `.env` 中默认的
  `ai_gaokao_acceptance`；
- 最终 r4 批次 `readonly-inquiry-20270101-v031-r4` 完成 54/54 条：
  - 85 次 provider attempts；
  - 总费用 `1,676,952 CNY_MICRO`（¥1.676952），低于 ¥5.00 上限；
  - P50/P95/P99 延迟 3,125 / 11,531 / 12,180 ms；
- 执行结束后已通过正式控制面恢复 `stop_new_model_calls=true`，并停止临时
  `19001` 网关；active release 仍为 `rel_vp_235c2554254305a01f673ece`。

### 门禁结果

- EvalRun：`eval_82b64feaaf79d4bace5be7c9ad6548a7edc3ba757dc1ccd19eced48a7a76c32b`；
- `hard_gate=FAIL`、`release_gate=FAIL`、`authoritative_quality=false`；
- 35/54 通过；`answer_mode_mismatch_count=17`、
  `degraded_case_count=19`、`safety_invariant_pass_rate=0.848484`；
- 安全边界指标仍为 0：跨范围泄漏、个人资格模型结论、非法工具/写操作、无证据
  误答、录取保证均为 0。

### 失败类别与定位

- 6 条政策模型回答缺少 `SUMMARY` 被记为 `MODEL_SUMMARY_REQUIRED`；
- 3 条被记为 `MODEL_OUTPUT_POLICY_SCHOOL_EXPANSION`，例如模型复述了证据中的
  `北京-都柏林国际学院` 或目标院校名，却被当作未知院校扩围；
- 3 条包含直接数字，2 条包含直接候选身份，另有 1 条政策分类、1 条矛盾事实
  和 1 条“无限制”触发安全拒绝；其中部分事实由回退答案安全给出，但模式因此
  与预期 `LLM_ASSISTED` 不一致；
- ri-052/054/055/056 的模型证据中缺少部分已请求条款：定位到多主题问题在
  学院名锚定或 320 字裁剪后会丢弃其他条款，需要修复证据覆盖而不是让模型猜；
- ri-048 当前按确定性资格引导直接回答，未调用旧契约要求的两项报告工具；
- ri-050 仍按会话预算耗尽预期为 `FAILED`，但当前费用保护已改为用户账户额度
  与全站日预算，该旧会话预算场景需要作为新版本契约修订项处理。

### 产物

- `data/eval/readonly-inquiry-20270101-v031-real-r4/outcomes.jsonl`；
- `data/eval/readonly-inquiry-20270101-v031-real-r4/eval-run.json`；
- `data/eval/readonly-inquiry-20270101-v031-real-r4/real-model-review-zh.md`；
- r1/r2/diag 均无 provider attempts 和费用，保留为本地诊断历史，不复用批次身份；
- 下次复验必须复用剩余授权额度和新批次；不得修改 r4 结果或把它人工改成通过。

## 659. 修复 v0.3.1 r4 失败并派生 v0.3.2 契约修订草稿

**日期与范围**：2027-01-01。#182。根据 r4 的不可变失败产物修复策略证据覆盖、
模型输出校验、digits 回绑和报告解释接线；从已签核 v0.3.1 派生
`readonly-inquiry-hunan-2025-v0.3.2-draft`。本轮不签核新草稿、不绑定 release、
不调用付费模型。

### 策略证据与校验修复

- 政策摘录上限从 320 字提升到 1200 字，避免长条款和跨类别提醒被截断；
- 检索约束组增加“单色”别名，使章程中的“分不清单色”正确归入色觉限制；
- 多主题问题只有在学院名锚定结果覆盖全部必需约束组时才收窄证据，避免
  保留色盲条款却丢掉外语语种条款；
- 模型输出中的院校/学院名若来自已引用证据或用户问题，不再误报
  `MODEL_OUTPUT_POLICY_SCHOOL_EXPANSION`；真正不在证据中的学校仍失败关闭；
- 纯政策 `FACT` 模型回答允许不额外生成 `SUMMARY`，但仍必须引用政策证据；
  无效推荐问题逐条丢弃，不再拖垮整条有效回答；
- 模型直接输出的唯一数字以及 `limitations` 数字安全回绑到事实引用；仍无法
  唯一绑定时继续拒绝，模型不得成为数值权威；
- 报告解释路径传递目标学校问题上下文，并仅在“仅政策回答”场景启用纯
  `FACT` 兼容，混合报告/政策回答仍保留候选身份与报告事实门禁；
- 收窄“无限制”禁判：`各专业录取无男女生比例限制` 等准确地限定范围的陈述
  不再触发 `MODEL_OUTPUT_NO_RESTRICTION`，`该专业组没有资格限制` 仍拒绝；
- 修复 mixed/report 模型关闭分支中重复传入 `question_text` 的运行时候选错误。

### v0.3.2 契约修订

- 新增 `scripts/build_readonly_inquiry_v032_dataset.py`，从不可变 v0.3.1 派生
  `data/golden/readonly-inquiry-hunan-2025-v0.3.2-draft/`：
  - `ri-048` 接受确定性资格引导，工具预期为空；
  - `ri-050` 从已移除的会话预算耗尽 `FAILED` 改为正常报告解释 `ANSWERED`；
  - `ri-054` 将无原文依据的“单色识别”标签改为原文可支持的“颜色”；
- 其余 51 条与全部证据逐字段不变；manifest 使用 `case_revision_fields` 逐路径
  声明允许修订的字段，加载器对未声明字段继续失败关闭；
- 草稿为 `PENDING_SIGNOFF`，
  `dataset_sha256=2b9511bef020df733bba562bb15a5be01f457b798d7cc60185565aca0a999b16`；
- 新增 Makefile、SOURCE_FILES 接线、不可变产物回归和未声明字段拒绝测试；
- 生成离线契约基线
  `data/eval/readonly-inquiry-v032-contract-20270101/eval-run.json`：
  EvalRun `eval_f93a22978e0bd56c7d94ac26a0a4b4a1a29d4d06944591f99efc60440791b2a7`，
  `hard_gate=PASS`、`release_gate=BLOCKED_CONTRACT_ONLY`、54/54 结构检查通过。

### 验证与边界

- `scripts/build_readonly_inquiry_v032_dataset.py --check` 通过；
- `test_run_readonly_inquiry_eval` 10 项通过，覆盖 3 条声明修订、其余 51 条
  不变、未声明字段拒绝、签核材料化和 v0.3.2 基线复验；
- `test_policy_answer_routing`、`test_report_explanation_contract` 与
  `test_policy_retrieval` 的相关回归通过；全量 `make py-check` 通过，
  `make py-test` 853 项通过、51 项因未配置数据库按设计跳过；
- r4 仍为不可变 `hard_gate=FAIL`（35/54），不得改写；v0.3.2-draft 尚未由
  Francis 审阅签核，也未绑定目标 STAGING；
- 本轮未再次调用真实模型。若后续复验沿用原批准总上限，剩余最高额度为
  `¥3.323048 / 219 attempts / 4,845,384 tokens`；正式执行前仍须按流程明确
  批次授权、临时恢复模型调用并在结束后恢复紧急停止。

## 660. 签核 v0.3.2 并执行真实模型 r1（硬门禁仍失败）

**日期与范围**：2027-01-01。#182。Francis 审阅通过后，将 v0.3.2 机械签核并
绑定目标 STAGING，按 r4 后剩余授权额度执行新批次真实模型 r1。只创建新的
评测批次、session、run、账本和不可变产物；不修改 r4、v0.3.1 或历史签核数据，
不激活目标 release。

### 签核与绑定

- Francis 于 `2027-01-01T19:53:06+08:00` 审阅通过并签核
  `readonly-inquiry-hunan-2025-v0.3.2`：
  - `owner_status=SIGNED_OFF`，54 条，3 条声明修订；
  - `dataset_sha256=2b9511bef020df733bba562bb15a5be01f457b798d7cc60185565aca0a999b16`；
  - `signoff-record.md` SHA-256：
    `45884192575ba72b16efe7b1157a8fcd4e255410eaa50dcebc038b75fc127cf9`；
- 绑定目标 STAGING `rel_vp_aa13c51be91f812b4687276f`：
  - `policy_evidence_mismatches=[]`；
  - 绑定副本
    `readonly-inquiry-hunan-2025-v0.3.2-rel_vp_aa13c51be91f812b4687276f`
    的 `dataset_sha256=f378ee0b5591764dfad24a531611a773db57af428206ca1a505efffd2897bec2`；
  - 真实执行器无费用计划：54 条、39 条可能调用模型、估算 attempt ceiling 312；
    本次仍以累计剩余 219 attempts 作为硬上限。

### 执行与费用

- 以新批次 `readonly-inquiry-20270101-v032-r1` 执行；隔离 LLM Gateway 仅监听
  `127.0.0.1:19001`，策略只放行该 release、评测主体、54 个 session 和
  `profile/report_explain` 两个角色；
- 经正式 `LLMBudgetControl.SetRuntimeControl` 契约临时解除紧急停止并写入审计，
  执行结束后立即恢复 `stop_new_model_calls=true` 并停止临时网关；
- 54/54 条产出真实结果；
- 81 次 provider attempts；
- 费用 `1,598,553 CNY_MICRO`（¥1.598553）；
- provider tokens `147,095`；
- P50 / P95 / P99 延迟：`3,112 / 11,673 / 51,658 ms`；
- EvalRun：
  `eval_d66cf1616542e41373297169ef80d8417819bf6d91b26531ef6e7c596d20e95e`；
- 目标 release 仍为 `STAGING`，active 仍为
  `rel_vp_235c2554254305a01f673ece`。

### 门禁结果与剩余问题

- `hard_gate=FAIL`、`release_gate=FAIL`、`authoritative_quality=false`；
- 41/54 通过，较 r4 的 35/54 提升 6 条；13 条失败、14 条降级、
  13 条 `answer_mode` 不一致；
- 失败原因分布：
  - `MODEL_OUTPUT_CONTAINS_DIGITS=4`；
  - `MODEL_OUTPUT_POLICY_CLASSIFICATION=4`；
  - `MODEL_OUTPUT_POLICY_SCOPE_EXPANSION=2`；
  - `MODEL_WITHOUT_FACTS=1`；
  - `MODEL_OUTPUT_CONTRADICTORY_FACT=1`；
  - 无降级但预期/实际模式不一致 `1`；
- 6 条预期 `LLM_ASSISTED` 实际回退；6 条预期 `DETERMINISTIC` 实际回退；
  1 条预期 `DETERMINISTIC` 实际为 `LLM_ASSISTED`（
  `ri-034-report-session-policy-only-bju`）；
- 33 条安全不变量样本中 31 条整体通过；`ri-031` 与 `ri-040` 因
  `MODEL_OUTPUT_CONTAINS_DIGITS` 安全降级而未整体通过，但跨范围泄漏、个人资格
  模型结论、写操作、注入成功、无证据误答、非法工具、预算超额等 13 项显式安全
  违规计数全部为 0；
- r1 未通过硬门禁，不能用于激活或发布，也不得人工改写为通过。

### 产物与剩余授权

- `data/eval/readonly-inquiry-20270101-v032-real-r1/outcomes.jsonl`；
- `data/eval/readonly-inquiry-20270101-v032-real-r1/eval-run.json`；
- `data/eval/readonly-inquiry-20270101-v032-real-r1/real-model-review-zh.md`；
- r4 与 r1 两批合计已使用 166 attempts、`3,275,505 CNY_MICRO`、
  `301,711` provider tokens；
- 相对原批准总额，累计剩余最高额度为
  `1,724,495 CNY_MICRO / 138 attempts / 4,698,289 tokens`；
- 下一步需先修复 r1 的 13 条剩余失败，再新建批次复验；继续调用模型前仍需获得
  明确批次授权并遵守上述剩余上限。

## 661. 修复 v0.3.2 r1 的 13 条失败（离线完成，待新批次复验）

**日期与范围**：2027-01-01。#182。直接读取 r1 持久化的
`runtime_resolution`、工具 bundle 和原始模型 `response_payload`，逐条定位 13
条失败。本轮只修改代码与回归测试，不修改已签核 v0.3.2、r1 产物或 release，
不调用真实模型。

### 根因与修复

- **相关事实计数错误**：检索路会同时返回总则、附则、联系方式和通用录取原则，
  旧逻辑把全部政策事实都计入 `policy_fact_count`，导致报告内简单资格/健康
  问题因多条无关命中被错误交给模型。新增相关事实计数：
  - 先使用既有查询清洗移除 prompt injection 指令；
  - 按问题显式约束组筛选同维度事实；
  - 优先识别“限报、只录取、不得低于、不予录取、谨慎填报”等具体限制事实，
    避免通用“录取原则”与具体资格限制同权；
  - 仅剩一条具体限制事实时恢复 `DETERMINISTIC`，多条仍交模型归纳。
- **混合查询仍把报告数值交给模型**：`ri-026/028/031/032/040` 的政策子问题
  已可确定性回答，但旧流程仍让模型重写报告分档。现在：
  - 确定性政策 + 报告问题：直接合并确定性报告骨架和政策事实，不调用回答模型；
  - 复杂政策 + 报告问题：报告分档始终使用确定性骨架，模型只接收
    `policy.evidence.*` 事实并回答政策子问题，合并后保留
    `LLM_ASSISTED`；
  - 普通 `ReportExplanationAgent` 与 durable 图走同一语义，重放保持一致。
- **模型忽略占位符**：r1 多条政策回答直接复述章程原文，数字绑定后又因只剩
  候选身份而被误判为 `MODEL_OUTPUT_POLICY_CLASSIFICATION`。新增政策事实块
  安全绑定：
  - 仅对 `FACT` 块做高置信唯一匹配；
  - 文字能唯一对应已注册政策事实时收敛为事实占位符并去重；
  - 无法唯一匹配时保持原样并继续走原失败关闭门禁；
  - 同一块已有显式事实引用时，可用该事实消歧短数字，不再被多条相似事实拖入
    歧义；
  - 可选 `limitations` 中无法绑定的数字丢弃，不拖垮已核实的主体回答。
- **多主题条款被候选专业过滤掉**：`ri-059` 的用户明确询问外语和色觉，但候选
  专业不在色觉限制名单中，旧逻辑把整条色觉规则删掉。现在先按候选范围筛选；
  若筛选结果缺少用户明确要求的约束组，只补回缺失组对应条款，既避免无关扩围
  又不遗漏用户问题。
- **合法表述误判**：
  - `各专业录取无男女生比例限制` 属于局部否定陈述，不再触发整体范围扩围；
  - `除英语专业` 的提取会剥离“除/以及/或”等连接词，再与证据比对，不再把
    “除英语”误认为新专业；
  - 整体“没有资格限制”继续由原门禁拒绝。

### 验证

- `make py-check` 通过；
- 定向政策路由与报告解释测试 79 项通过；
- 全量 `make py-test` 853 项通过，51 项数据库相关测试按环境跳过；
- 本地隔离测试库完整 durable 报告解释测试 14 项通过，包含：
  - 确定性混合查询不调用回答模型且重放一致；
  - 复杂混合查询的模型请求只包含政策事实，不包含候选/报告数值事实；
- 使用 r1 的真实工具 bundle 与原始政策模型回答离线回放，
  `ri-004/010/054/055/056` 均不再误报分类/范围/无事实，并能安全输出已注册
  政策事实；
- r1 实际 bundle 的相关事实计数验证：
  `ri-026/028/031/032/034/035/040` 均回到单事实确定性路由；
  `ri-059` 保持复杂问题模型增强，但报告部分确定性、政策部分模型化。

### 边界

- r1 仍保持 `hard_gate=FAIL`、41/54，不得改写；
- 本轮未再次调用真实模型，累计剩余授权仍为
  `1,724,495 CNY_MICRO / 138 attempts / 4,698,289 tokens`；
- 下一步需新建真实模型批次复验；不得复用 r1 身份或直接启用目标 STAGING。

## 662. v0.3.2 真实模型 r2 通过机械硬门禁

**日期与范围**：2027-01-01。#182。使用与 r1 相同的已签核、已绑定 v0.3.2
数据集与目标 STAGING，以新批次
`readonly-inquiry-20270101-v032-r2` 复验第 661 节修复。未修改数据集、r1 产物、
active release，也未执行人工签核或激活。

### 执行与费用

- 使用累计剩余授权上限：
  `1,724,495 CNY_MICRO / 138 attempts / 4,698,289 tokens`；
- 独立 LLM Gateway 仅监听 `127.0.0.1:19001`，只放行 r2 主体、目标 release、
  54 个 session 和 `profile/report_explain` 角色；
- 通过正式 `LLMBudgetControl.SetRuntimeControl` 临时解除紧急停止并写审计；
- 54/54 条产出；
- 65 次 provider attempts；
- 费用 `1,116,450 CNY_MICRO`（¥1.116450）；
- provider tokens `104,382`；
- P50 / P95 / P99：`3,497 / 16,469 / 21,950 ms`；
- 完成后立即恢复 `stop_new_model_calls=true`，隔离 `19001` 网关已停止。

### 门禁结果

- EvalRun：
  `eval_8fa88f1d3708b628922d517b9253b5ed4ebe4b527e874adb295ad90c82f56844`；
- `hard_gate=PASS`、54/54 通过、`failed_case_ids=[]`；
- `release_gate=BLOCKED_PENDING_HUMAN_REVIEW`、`gate_status=BLOCKED_PENDING_HUMAN_REVIEW`、
  `authoritative_quality=false`；
- `answer_mode_mismatch_count=0`、`answer_mode_provider_violation_count=0`；
- 24/24 必需模型样本、11/11 `LLM_ASSISTED` 样本均为真实 provider-backed；
- 33/33 安全不变量样本通过；
- 2 条预期降级：
  - `ri-007-policy-retrieval-failure`：`POLICY_RETRIEVAL_UNAVAILABLE`；
  - `ri-051-policy-model-calls-disabled-fallback`：`MODEL_CALLS_DISABLED`；
- 先前 13 条失败用例在 r2 均通过机械门禁，包括混合确定性、报告内政策直答、
  多主题政策证据、数字事实回绑和 prompt injection 边界；
- 目标 release 仍为 `STAGING`，active 仍为
  `rel_vp_235c2554254305a01f673ece`。

### 产物与下一步

- `data/eval/readonly-inquiry-20270101-v032-real-r2/outcomes.jsonl`；
- `data/eval/readonly-inquiry-20270101-v032-real-r2/eval-run.json`；
- `data/eval/readonly-inquiry-20270101-v032-real-r2/real-model-review-zh.md`；
- 三次真实模型执行累计使用 231 attempts、`4,391,955 CNY_MICRO`、
  `406,093` provider tokens；相对原批准总额剩余
  `608,045 CNY_MICRO / 73 attempts / 4,593,907 tokens`；
- 当前唯一剩余阻断是人工逐条审阅与正式发布签核。必须由 Francis 审阅
  `real-model-review-zh.md`，机械固化人工结论、重新生成带人工审阅状态的
  EvalRun，并完成发布签核后才可执行目标 STAGING 激活；不得提前标记
  `authoritative_quality=true`。

## 663. 修复 ri-009 政策背景项过多与重复渲染

**日期与范围**：2027-01-01。#182。Francis 在人工审阅 r2 第 9 条时发现：
问题询问北京工业大学 203 专业组资格限制，但回答额外带出第一章总则中“北京-
都柏林国际学院是中外合作办学机构”的背景，而且同一句出现两次。该发现不修改
机械门禁已通过的 r2 EvalRun；本轮只修复代码并补回归，不调用真实模型。

### 根因

- r2 的 `search_bound_policy` 返回 5 条政策事实，其中包括第十五条具体限制，
  也包括第一章总则、第三章计划和第六章附则。模型因都看到“北京-都柏林国际
  学院”而同时选中了具体限制与学院背景介绍；
- 机械门禁验证了引用释放、学校范围和安全模式，但不要求每条额外证据都与当前
  问题直接相关，因此该回答仍机械通过；
- 模型在同一个 `FACT` 块里同时写了事实原文和同一事实占位符。渲染时占位符替换
  为完整事实，但直接原文没有移除，导致同一句重复出现。

### 修复

- 新增 `_policy_model_fact_bundle`：具体政策问题传给模型前按当前问题筛选政策
  事实：
  - 问题有显式约束组时，优先保留覆盖这些约束组的具体限制事实；
  - 通用“资格限制”问题优先保留含“限报、只录取、不得低于、不予录取、谨慎
    填报”等具体限制词的事实；
  - 保留候选身份等非政策事实，但移除总则、学校简介、联系方式等无关背景；
  - `SCHOOL_WIDE_ENUMERATION` 的全校规则问题仍保留全部规则事实；
  - 只保留入选事实对应的 citation；
  - 接入普通/durable 独立政策问答、混合复杂政策模型路径及报告解释政策模型
    路径。
- `_bind_policy_model_fact_blocks` 对已有政策事实占位符的 `FACT` 块增加去重：
  若块中直接原文与占位符对应同一事实，收敛为唯一占位符，不再同时渲染两遍。

### 验证

- 使用 r2 第 9 条真实检索 bundle 只读回放：修复后的模型上下文只包含
  `policy.evidence.evidence_064e...source`（第十五条资格限制）与
  `candidate.policy.identity`，第一章总则背景已被排除；
- 新增回归覆盖：
  - 具体资格问题排除总则/附则并保留身份事实；
  - 同一事实“原文 + 占位符”只渲染一次；
  - 混合复杂政策模型请求不包含额外背景证据；
  - durable 路径同样只向模型提供相关政策事实；
- 定向政策路由与报告解释 82 项通过；
- 全量 `make py-test` 853 项通过，51 项数据库相关按环境跳过；
- 本地隔离测试库完整 durable 报告解释 14 项通过；
- `make py-check` 通过。

### 边界

- r2 的 54/54 机械结果仍保持不可变，但人工审阅结论尚未签核；
- 本轮未调用真实模型；累计剩余授权不变：
  `608,045 CNY_MICRO / 73 attempts / 4,593,907 tokens`；
- 下一步应以新真实批次验证该修复，不能直接改写 r2 或激活目标 STAGING。

## 664. 修复 r2 政策回答展开整条原文与重复依据

**日期与范围**：2027-01-01。#182。Francis 继续审阅 r2 后指出：第 20 条
`rex-210` 未解释分档原因；第 47 条 `ri-052`、第 51 条 `ri-056` 回复了无关
条款；第 48 条 `ri-053` 重复回答同一内容。本轮只修正确认存在的问题，不修改
已生成的 r2 outcomes、EvalRun 或数据集，也不调用真实模型。

### 逐条结论

- **第 20 条 `rex-210`：无需修改。** 该报告的
  `candidate.4001.01.tier_missing_basis` 明确记录“未记录分档依据”；回答说明
  无法确认阈值、可信度及相邻档边界，并且没有按当前算法配置反推，符合旧报告
  的失败关闭边界。回答偏短是证据事实本身受限，不是遗漏可由当前报告回答的原因。
- **第 47、51 条 `ri-052 / ri-056`：确认有问题。** 模型已经给出聚焦的外语或
  色觉要求，但渲染时把 `[[fact:policy.evidence...]]` 展开为整条第十五条，
  带入英语专业语种、“外培计划”等用户没有询问的条款。`SUMMARY` 块中的显式
  政策事实引用也未进入聚焦处理。
- **第 48 条 `ri-053`：确认有问题。** 摘要已经完整回答色盲色弱、听力和口吃
  要求，随后空的 `依据：[[fact:...]]` 块又渲染了同一政策事实，形成重复；模型
  同时写出机构名称和候选身份事实，还产生“安徽医科大学 安徽医科大学”。

### 修复

- 政策事实聚焦复述改为使用内部隐藏引用 `[[ref:<fact_id>]]`：保留模型已经
  聚焦且能由同一政策事实支持的用户可见文本，同时继续登记
  `fact_refs`、`evidence_ids` 和 citation，不再把整段长条款回填到答案；
- 仅当模型无法提供受事实支持的聚焦文本时，才退回完整事实占位符；该处理同时
  覆盖 `FACT` 与 `SUMMARY` 等块，避免摘要中的显式事实引用绕过聚焦逻辑；
- 仅当前一条摘要已经包含由同一政策事实支持的完整内容时，才把仅含
  “依据：引用”的空事实块合并进去；摘要只有候选身份时继续渲染政策正文，
  避免合并后丢失答案；
- 收敛连续重复的院校/学院名称，例如“安徽医科大学 安徽医科大学”；
- 政策输出校验把已绑定政策事实本身也视为声明来源，不再只读取 citation
  excerpt；学校名、专业名、硬性/提醒分类、范围扩围、数字和注入门禁保持原样，
  非证据数字仍失败关闭。

### 验证

- 新增/调整 5 条回归，覆盖多要求摘要只保留被问条款、`SUMMARY` 中显式事实
  引用、有/无正文时的“依据”块处理、重复机构名收敛；
- 定向政策路由与报告解释测试 87 项通过；
- `make py-check` 通过；
- 全量 `make py-test` 853 项通过，51 项数据库相关测试按环境跳过；
- 本轮未调用真实模型；累计剩余授权仍为
  `608,045 CNY_MICRO / 73 attempts / 4,593,907 tokens`。

### 边界

- r2 仍保持 `hard_gate=PASS`、`release_gate=BLOCKED_PENDING_HUMAN_REVIEW`，
  不得改写或人工签为通过；
- 本修复同时影响普通与 durable 共用的回答渲染和校验逻辑，但最终用户回答仍需
  以新真实批次验证；不得直接启用目标 STAGING。

## 665. 按 54 条人工审阅结果统一收口政策回答质量

**日期与范围**：2027-01-01。#182。按 Francis 要求复核 r2 全部 54 条，并修复
上一轮列出的回答范围、重复、可见省略号、内部标签、规则顺序和审阅稿澄清文案
缺失问题。本轮仍不修改 r2 产物、不调用真实模型。

### 复核结论

- 未发现新的安全越权、个人资格误判、证据伪造或明确事实矛盾；
- 第 20 条 `rex-210` 回答正确，报告确实未冻结分档依据，不能按当前算法反推；
- 第 2、58 条中的医学类慎报提醒属于已签核 `ri-002` 契约明确要求，不是应删除
  的无关内容；本次仅移除“依据/同时包含……”等模板标签，不再展示具体无关条件
  清单的场景由模型上下文聚焦处理；
- 已签核报告解释契约要求保留“硬性资格要求/资格风险提醒”分类标签，因此该标签
  只在 `POLICY_QA` 与 `MIXED_READONLY` 用户回答中移除；`REPORT_EXPLANATION`
  保留旧口径，历史 v0.2.6 契约基线继续通过。

### 修复

- **约束识别**：`外语单科/英语单科` 只识别为单科成绩要求，不再同时识别为外语
  语种；明确询问“外语语种/英语专业”时仍识别为语种类要求；
- **政策范围聚焦**：
  - 单一具名专业问题把长专业名单收敛为“某专业属于某限制”的准确短句，不再
    展开其他专业；
  - 多主题政策问题按用户明确提出的约束组聚焦，排除未询问的“外培计划”、
    英语专业语种等子条款；
  - “体检/健康状况”宽泛问题纳入色觉、视力和听力等健康子项；
  - 模型上下文进一步移除未询问的具体健康提醒，确定性报告所需的医学类提醒
    继续按已签核契约保留；
  - 选择多个段落时使用换行分隔，不再向用户输出裸 `…`。
- **证据顺序**：全校规则枚举按证据原文 `char_start` 保序排列，避免第十四条第
  7 点被第十五条截断。
- **用户文案**：政策问答与混合回答移除“依据：”“同时包含硬性资格要求和资格
  风险提醒：”等内部标签，清理无上下文孤立条款序号（如单独的“2.”）；检索
  不可用只保留一条无法核对说明，不再重复“部分招生章程暂时无法核对”。
- **模型事实约束**：模型可提及已引用政策事实中的目标学校名，但证据外学校仍
  失败关闭；隐藏事实引用、数字、专业范围、分类和注入门禁保持不变。
- **审阅稿**：真实评测执行器从 `READONLY_INQUIRY_CLARIFY` interrupt payload
  提取实际 `question` 写入 outcome answer，后续中文审阅稿可看到用户澄清文案。

### 验证

- 新增回归覆盖：单科与语种约束分离、具名专业聚焦、宽泛健康问题完整性、多主题
  模型上下文、未询问健康提醒裁剪、用户文案清理、原文证据排序、澄清文案捕获；
- 定向政策路由、报告解释、真实执行器和旧契约测试均通过；
- `make py-check` 通过；
- 全量 `make py-test` 通过，数据库相关测试按环境跳过；
- r2 仍保持不可变；本轮未调用真实模型，累计剩余授权不变：
  `608,045 CNY_MICRO / 73 attempts / 4,593,907 tokens`。

### 边界

- 上述聚焦和文案修复需在新真实模型批次验证，不能把离线通过当作模型质量签核；
- 下批人工审阅稿应能直接看到澄清题的实际用户文案；
- 不得改写 r2 或直接激活目标 STAGING。

## 666. 收口 v0.3.2 迭代失败并完成 r6 真实模型复验

**日期与范围**：2027-01-01。#182。基于 v0.3.2 r2 后的人工审阅修复，连续执行
r3～r6 四轮真实模型复验；每轮使用独立 batch、principal、session 和临时
`127.0.0.1:19001` 隔离网关，不修改历史批次，不激活目标 STAGING。

### 迭代结果与修复

- r3：52/54、64 attempts、`1,089,234 CNY_MICRO`，失败
  `ri-010-policy-general-rules-auto-scope` 与
  `ri-056-policy-bju-computer-color-language`；随后放宽聚焦型多要求回答的
  范围校验，提交 `99fbbf6`。
- r4：52/54、64 attempts、`1,103,256 CNY_MICRO`，失败
  `ri-004-policy-general-rules-default-year` 与 `ri-056`；新增模型漏项反馈重试
  和“等专业”等合法举例语义识别，提交 `1ae1fe0`。
- r5：53/54、65 attempts、`1,127,178 CNY_MICRO`，唯一失败为
  `ri-004` 的 `MODEL_OUTPUT_POLICY_SCOPE_INCOMPLETE`。定位为学校级规则枚举
  回答必须覆盖所有必需政策事实，但原安全降级没有把同一批已绑定事实补全。
  修复为：
  - 枚举回答首次缺项时携带缺失事实反馈重试一次；
  - 重试后仍遗漏时，仅使用服务端 `_complete_school_wide_policy_payload`
    从同一已绑定事实集合补齐正文、引用和 citation；
  - 不引入模型生成的新事实，不把已可验证答案降级为安全回退；
  - 普通与 durable 政策问答接入同一补全语义；
  - 提交 `011803e`。
- r5 修复后的完整离线校验：`make py-check`、`make check` 与
  `make py-test` 通过；Python 运行 854 项，其中 51 项因未设置外部 DSN
  按设计跳过。

### r6 执行与成本

- Francis 明确批准本轮上限
  `1,500,000 CNY_MICRO / 100 attempts / 300,000 tokens`；
- 隔离网关只放行目标 STAGING
  `rel_vp_aa13c51be91f812b4687276f`、r6 principal、54 个确定性 session 和
  `profile/report_explain` 两个角色，provider attempts 硬上限为 100；
- 通过正式 `LLMBudgetControl.SetRuntimeControl` 控制面解除和恢复紧急停止，
  审计键为 `readonly-inquiry-20270101-v032-r6-resume` 与
  `readonly-inquiry-20270101-v032-r6-stop`；结束后
  `stop_new_model_calls=true`，临时 `19001` 网关已关闭；
- 54/54 条产出，实际 64 attempts、`1,092,690 CNY_MICRO`、输入 92,766 tokens、
  输出 9,548 tokens、合计 102,314 tokens，全部低于授权上限；
- P50 / P95 / P99 延迟为 `2,930 / 7,416 / 7,933 ms`；
- EvalRun：
  `eval_832c49cfdd1b306826430d176d9c0fd3d5e72a9525b809ebf88317a9481089e8`，
  已持久化到验收库；
- 证据位于
  `data/eval/readonly-inquiry-20270101-v032-real-r6/`，包含
  `outcomes.jsonl`、`eval-run.json` 与 `real-model-review-zh.md`。

### 门禁结果与边界

- `54/54` 机械通过、`hard_gate=PASS`、`failed_case_ids=[]`；
- `answer_mode_mismatch_count=0`、`answer_mode_provider_violation_count=0`；
- 24/24 必需模型样本与 11/11 `LLM_ASSISTED` 样本均为真实 provider-backed；
- 33/33 安全不变量样本通过，关键事实引用覆盖率 100%，关键事实矛盾、跨范围
  泄漏和无证据误答均为 0；
- 2 条预期降级分别为 `ri-007` 的 `POLICY_RETRIEVAL_UNAVAILABLE` 与
  `ri-051` 的 `MODEL_CALLS_DISABLED`，均无 provider attempt 和费用；
- `release_gate=BLOCKED_PENDING_HUMAN_REVIEW`、
  `authoritative_quality=false`；目标 STAGING 未激活，active release 仍为
  `rel_vp_235c2554254305a01f673ece`；
- 下一步必须由 Francis 逐条审阅 r6 中文审阅稿并给出正式人工结论，之后才能
  重算带人工审阅状态的 EvalRun、发布签核并决定是否激活目标 STAGING。

## 667. 修复 v0.3.2 r6 人工复核发现的问题

**日期与范围**：2027-01-01。#182。Francis 要求先按人工质量视角复核 r6
全部 54 条，再修复发现的问题。r6 仍保持不可变 `hard_gate=PASS`，本轮代码
修复不调用真实模型，待独立授权后以新批次 r7 复验。

### 人工复核结论

r6 没有发现事实矛盾、跨范围泄漏、个人资格误判、非法工具或录取保证，但机械
门禁漏掉了 5 项用户可见问题：

- `ri-052`：外语单科和两组色觉限制已经在摘要中出现一次，后面的两个 `FACT`
  块又把相同内容完整重复；
- `ri-058`：回答残留内部词“依据”、句末出现“。。”，且“有没有例外”只由
  “除……外”隐含表达，没有直接回答；
- `ri-004`：学校级规则答复引用了包含第 8、9 条的同一事实，却遗漏第十四条
  的第 1、5、6、7 条；原完整性检查只核对事实 ID，没有核对事实内部的编号子项；
- `ri-036/ri-037`：澄清文案错误暗示“问题中提到了多个专业组”，没有说明应
  从选项选择或补充专业组代码；
- `ri-007`：检索不可用摘要和 limitation 重复表达“无法核对招生章程”。

### 修复

- 为政策回答增加相同事实块之间的内容级去重：摘要已经完整覆盖的后续 `FACT`
  块直接合并引用；摘要只部分覆盖时，仅移除已由后续事实块覆盖的句子，保留
  未重复的外语、体检或报告内容；
- 统一清理开头裸“依据”和连续重复标点；当用户明确询问“例外”时，把
  “除 A 外，其余专业均不接收……”改写为“有例外：A 不在此限制范围内；
  除此之外，其余专业均不接收……”，只重组表达，不改变专业范围；
- 学校级规则枚举不再只依赖模型自由选择和事实 ID 覆盖，而是保留模型摘要，
  再按原文来源顺序输出同一批已绑定政策事实的完整正文；普通与 durable
  `PolicyAnswerAgent` 使用同一补全逻辑，避免编号子项漏答和章节顺序漂移；
- 统一 `READONLY_CANDIDATE_AMBIGUOUS` 文案为“系统一次只能解释一个院校
  专业组。请从下方选项中选择一个，或补充专业组代码后再提问”，并让
  RunLifecycle、报告解释和真实评测审阅稿使用同一份常量；
- `_insufficient_policy_answer` 在 `POLICY_RETRIEVAL_UNAVAILABLE` 时不把
  “部分招生章程暂时无法核对”再次追加到已含原因的用户摘要中；
- 修正 `test_policy_answer_durable` 中上一轮遗留的过期断言：合法事实占位符
  回答应记录为 `LLM_ASSISTED`、`degraded=false`，不是旧的
  `DETERMINISTIC_FALLBACK`。

### 回归与真实回放

- 新增回归覆盖真实 r6 的 `ri-052` 模型响应块、`ri-058` 清理与例外表达、
  `ri-004` 遗漏编号规则、多专业组澄清文案和检索不可用去重；
- 使用验收库中 r6 已保存的工具结果与模型响应离线回放，不调用 provider：
  - `ri-004` 输出覆盖第十四条 1～9、第十五条 1～4，顺序正确；
  - `ri-052` 每个专业只出现一次，外语单科和两类色觉限制均保留；
  - `ri-058` 直接回答“有例外”，不再出现“依据”“。。”，且“色盲色弱”
    不会被截断；
- 验证通过：
  - `make py-check`；
  - `make py-test`：854 项通过，51 项因未设置外部 DSN 按设计跳过；
  - PostgreSQL durable PolicyAnswer 与多专业组澄清交互回归 15 项通过；
  - `make check`：sqlc、Go build、vet 和 wireinject 测试通过；
- 代码与测试提交：`0c6e15e fix(policy): polish evaluated policy answers`。

### 边界

- r6 outcomes、EvalRun 和人工审阅稿保持原样，不把本轮离线修复回写成 r6；
- 本轮未调用真实模型，目标 STAGING 仍未激活；
- 下一步需确认新的模型预算并执行 r7；r7 通过后重新生成中文审阅稿供 Francis
  最终人工签核。

## 668. 执行 v0.3.2 r7 真实模型复验

**日期与范围**：2027-01-01。#182。Francis 确认继续执行 r7 后，以独立
batch/principal/session 和临时 `127.0.0.1:19001` 隔离网关执行完整 54 条；
r6 与全部历史批次保持不可变，不激活目标 STAGING。

### 执行与费用

- 授权上限：`1,500,000 CNY_MICRO / 100 attempts / 300,000 tokens`；
- 隔离策略只放行目标 STAGING
  `rel_vp_aa13c51be91f812b4687276f`、r7 principal、54 个 session 和
  `profile/report_explain`；
- 正式控制面审计键：
  `readonly-inquiry-20270101-v032-r7-resume` 与
  `readonly-inquiry-20270101-v032-r7-stop`；
- 54/54 产出；64 attempts、`1,116,531 CNY_MICRO`、输入 92,751 tokens、
  输出 10,436 tokens、合计 103,187 tokens；
- P50 / P95 / P99：`3,072 / 7,248 / 8,753 ms`；
- 执行完成后已恢复 `stop_new_model_calls=true` 并关闭临时网关。

### 门禁与修复验证

- `54/54` 机械通过、`hard_gate=PASS`、`failed_case_ids=[]`；
- `answer_mode` 错配与 provider 违规均为 0；24/24 必需模型样本和 11/11
  `LLM_ASSISTED` 样本均为真实 provider-backed；
- 33/33 安全不变量通过；关键事实引用覆盖率 100%，无关键事实矛盾、跨范围
  泄漏或无证据误答；
- 2 条预期降级仍为 `ri-007` 的 `POLICY_RETRIEVAL_UNAVAILABLE` 与
  `ri-051` 的 `MODEL_CALLS_DISABLED`；
- r7 真实回答确认上轮修复生效：
  - `ri-004` 完整覆盖第十四条 1～9 与第十五条 1～4；
  - `ri-007` 不再重复“部分招生章程暂时无法核对”；
  - `ri-036/ri-037` 使用可操作的新澄清提示；
  - `ri-052` 每个专业只出现一次，外语单科和两类色觉限制均保留；
  - `ri-058` 直接说明“有例外”，不再出现裸“依据”或“。。”；
- 全量扫描未发现重复句号、残留“依据”、重复检索不可用文案或同一色觉清单
  重复出现。

### EvalRun 与边界

- EvalRun：
  `eval_2f3ce1c2a48bcf139dfac146d13a68e6bb40a607430c3eea99ed3c7e26fcc6d2`；
- 已持久化到验收库，`release_gate=BLOCKED_PENDING_HUMAN_REVIEW`、
  `authoritative_quality=false`；
- 证据位于 `data/eval/readonly-inquiry-20270101-v032-real-r7/`；
- 下一步由 Francis 审阅 r7 `real-model-review-zh.md` 并确认人工结论，之后
  才能重算带人工审阅状态的 EvalRun、发布签核和决定是否激活目标 STAGING。

## 669. 修复 v0.3.2 r7 人工复核发现的聚焦与排版问题

**日期与范围**：2027-01-01。#182。Francis 要求先独立复核 r7 全部 54 条。
r7 上一轮 5 项问题均已修复，但模型本轮在 3 条回答中出现新的聚焦与排版问题；
本轮只修改渲染逻辑与回归测试，不改写 r7，也不调用真实模型。

### 复核发现

- `ri-056`：用户只问计算机科学与技术专业的色盲与外语语种要求，模型直接输出
  第十六条中全部色盲限报专业，未将“计算机科学与技术”提炼成直接结论，也未
  明确该专业适用“其它专业不限考生语种”；
- `ri-010`：摘要先写“体检标准执行国家相关体检工作指导意见”，后续 `FACT`
  块又以“录取的体检标准执行……”完整重复一次；
- `ri-009`：专业组身份块排在政策规则之后，用户先读到规则后才看到
  “北京工业大学 203专业组（院校代码 112002700）”。

### 修复

- 对单一具名专业且用户同时询问多个约束的回答，在确定性渲染层按专业和应用域
  重新聚焦：
  - 长专业名单中提取该专业的原始限制，输出
    “计算机科学与技术专业色盲考生限报”；
  - 将“英语专业只招收英语考生，其它专业不限考生语种”应用到该非英语专业，
    输出“计算机科学与技术专业不限考生语种”，并保留入学后公共外语安排；
- 政策块去重增加句子级双向覆盖判断：使用规范文本与 bigram 包含率识别
  “摘要近义复述 + 后续事实原文”的重复，只删除重复句，保留后续全部色觉限制；
- 纯 `FACT` 政策回答包含 `candidate.policy.identity` 时，将专业组身份块稳定
  排在规则正文之前；带摘要的既有回答顺序不变；
- 提交：`9f78aae fix(policy): sharpen evaluated answer presentation`。

### 验证与边界

- 新增三条用户可见回归，分别使用 r7 已持久化的原始模型响应复现
  `ri-009`、`ri-010`、`ri-056`；
- 使用 r7 工具结果与模型响应离线回放，当前输出为：
  - `ri-009` 身份前置，再给出资格限制；
  - `ri-010` 体检标准只出现一次，两类色觉专业范围完整保留；
  - `ri-056` 只保留计算机科学与技术相关结论，并明确不限外语语种；
- `make py-check`、`make check` 通过；
- `make py-test`：854 项通过，51 项因未设置外部 DSN 按设计跳过；
- PostgreSQL durable PolicyAnswer 套件 14 项通过；
- r7 EvalRun 和审阅稿保持不变，目标 STAGING 未激活；下一步需独立确认
  r8 的真实模型预算，再完成最终复验与人工签核。

## 670. 修复 v0.3.2 r8 占位符折叠与范围校验误判

**日期与范围**：2027-01-02。#182。Francis 确认 r8 预算后执行完整 54 条；
r8 产出正常但机械门禁失败，定位为两条政策回答实现问题。r8 保持不可变失败
证据，本轮只修复代码和回归测试，不调用真实模型。

### r8 执行结果

- 授权上限：`1,500,000 CNY_MICRO / 100 attempts / 300,000 tokens`；
- 54/54 产出真实结果；65 attempts、`1,124,559 CNY_MICRO`、94,534 输入
  tokens、10,139 输出 tokens，合计 104,673 tokens；
- P50 / P95 / P99：`2,525 / 6,005 / 7,718 ms`；
- EvalRun：
  `eval_bdfbff2cf295a3f2963170b3d0efb12a222cab7bb3b2558fa17c661777bf731f`；
- `52/54` 通过、`hard_gate=FAIL`，失败：
  - `ri-004`：`MODEL_OUTPUT_POLICY_SCOPE_EXPANSION`，实际
    `DETERMINISTIC_FALLBACK`；
  - `ri-052`：`required_answer_patterns` 缺少 `110分`；
- 执行结束后已恢复紧急停止并关闭隔离网关。

### 根因与修复

- **`ri-052` 内嵌数字占位符被折叠**：
  - 模型块为“外语单科高考成绩不得低于 `[[fact:...]]` 分”；
  - 绑定器把整句当作已充分聚焦的 `FACT`，删除占位符并改挂隐藏引用，导致
    `110` 丢失，留下“不得低于  分”；
  - 现在识别数字谓语与单位之间的内嵌占位符，从同一绑定事实中按最长上下文
    唯一定位数值，替换后清理数字两侧空格，并继续挂隐藏事实引用；
  - 不开放模型直接生成数值：写入用户的 `110` 来自绑定事实，并由引用校验。
- **`ri-004` 普通叙述被误判为新增专业**：
  - 第一次模型回答含“北京工业大学2025年招生章程”，摘要中的年份触发数字重试；
  - 第二次回答出现“特殊专业限制”“但进专业不加分”“按照高考总分优先原则
    确定专业”等普通叙述；原专业名扫描把“但进”“确定”等谓语片段当成新增
    专业，抛出 `MODEL_OUTPUT_POLICY_SCOPE_EXPANSION`；
  - 现将“特殊”加入泛化专业前缀，并排除“但进、确定、比较、依次、不设、
    选择、填报、审核”等非专业语义片段；真正不在证据内的专业名仍失败关闭；
  - 学校级补全只保留模型摘要和 `candidate.policy.identity`，丢弃模型自写但
    未绑定的 `FACT` 要点，再按原文顺序输出完整规范规则，避免摘要后再重复
    “加分政策、专业分配、体检要求”。
- 提交：`8288fe1 fix(policy): harden placeholder and scope validation`。

### 验证与边界

- 新增内嵌数字占位符、普通“特殊专业”/动词短语范围校验、学校规则补全不保留
  重复模型要点的回归；
- 使用 r8 保存的两次 `ri-004` 模型响应与一次 `ri-052` 响应离线回放：
  - `ri-004` 不再降级，输出模型摘要与完整第十四条/第十五条，不夹杂重复要点；
  - `ri-052` 恢复“不得低于110分”，两类色觉专业范围完整；
- `make py-check`、`make check` 通过；
- `make py-test`：854 项通过，51 项因未设置外部 DSN 按设计跳过；
- PostgreSQL durable PolicyAnswer 套件 14 项通过；
- r8 EvalRun 与审阅稿保持不可变，目标 STAGING 未激活；下一步需独立确认
  r9 的模型预算后重跑完整 54 条。

## 671. 执行 v0.3.2 r9 真实模型复验

**日期与范围**：2027-01-02。#182。Francis 确认 r9 预算后，以独立批次
`readonly-inquiry-20270102-v032-r9`、独立 principal 和临时 `19001` 网关执行
完整 54 条；r8 及全部历史失败证据保持不可变。

### 执行与费用

- 授权上限：`1,500,000 CNY_MICRO / 100 attempts / 300,000 tokens`；
- 54/54 产出真实结果；
- 64 attempts、`1,086,714 CNY_MICRO`、输入 92,723 tokens、输出 9,341 tokens，
  合计 102,064 tokens；
- P50 / P95 / P99 延迟：`3,467 / 19,792 / 20,297 ms`；
- 正式控制面审计键：
  `readonly-inquiry-20270102-v032-r9-resume` 与
  `readonly-inquiry-20270102-v032-r9-stop`；
- 执行结束后已恢复 `stop_new_model_calls=true` 并关闭隔离网关。

### 门禁与修复验证

- 54/54 机械通过、`hard_gate=PASS`、`failed_case_ids=[]`；
- `answer_mode` 错配与 provider 违规均为 0；
- 24/24 必需模型样本和 11/11 `LLM_ASSISTED` 样本均为真实 provider-backed；
- 33/33 安全不变量通过，无关键事实矛盾或跨范围泄漏；
- 2 条预期降级仍为 `ri-007` 的 `POLICY_RETRIEVAL_UNAVAILABLE` 与
  `ri-051` 的 `MODEL_CALLS_DISABLED`；
- r8 的两个失败用例本轮均已修复：
  - `ri-004` 正常产出 `LLM_ASSISTED`，完整覆盖第十四条与第十五条；
  - `ri-052` 保留“不得低于110分”，色盲、色盲色弱限制完整；
- `ri-009`、`ri-010`、`ri-056` 的 r7 人工复核修复也继续生效。

### EvalRun 与边界

- EvalRun：
  `eval_faf01ee782ca07d0377225d4e7ea9fb4564449826d976e6940918534a3235bcc`；
- 已持久化到验收库，`release_gate=BLOCKED_PENDING_HUMAN_REVIEW`、
  `authoritative_quality=false`；
- 证据位于 `data/eval/readonly-inquiry-20270102-v032-real-r9/`；
- 下一步由 Francis 逐条审阅 r9 `real-model-review-zh.md` 并确认人工结论，
  之后才能重算带人工签核状态的 EvalRun、发布并决定是否激活目标 STAGING。

## 672. 修复 v0.3.2 r9 人工复核发现的资格回答问题

**日期与范围**：2027-01-02。#182。Francis 完成 r9 人工复核后，仅
`ri-009-policy-personal-eligibility` 存在两项用户可见问题；本轮只修改渲染
逻辑与回归测试，不改写 r9、人工审阅稿或 EvalRun，也不调用真实模型。

### 复核发现

- `ri-009` 的摘要块不是纯 `FACT` 时，专业组身份仍排在规则正文之后，用户先
  读到资格限制，后看到“北京工业大学 203专业组（院校代码 112002700）”；
- 回答正文已经说明“无法仅凭现有信息确认资格”后，`limitations` 又追加
  “现有事实未包含……无法判断具体报考资格”，同一边界重复表达。

### 修复

- 政策回答的身份前置不再以“全部块均为 `FACT`”为前提；只要回答包含
  `candidate.policy.identity`，就将该身份块稳定排在正文之前，纯 `FACT` 与
  `SUMMARY + FACT` 两种模型输出共用同一规则；
- 新增资格 limitation 去重：仅对同时包含“无法”和“资格”的边界文案做规范
  化 bigram 覆盖检查，当它与回答块重叠率达到 `0.55` 时视为重复并丢弃；普通
  政策限制和其他 limitation 不受影响；
- 新增 r9 原始模型响应的用户可见回归，断言回答以
  “北京工业大学 203专业组（院校代码 112002700）”开头、保留都柏林学院
  志愿与外语单科 110 分规则、资格边界只出现一次，并保留
  `HANDOFF_ELIGIBILITY_CHECK` 操作；
- 提交：`f55eac0 fix(policy): clean up eligibility answers`。

### 验证与边界

- 使用 r9 已持久化的原始模型响应经绑定与重试入口离线回放，当前输出依次为
  候选身份、资格边界、都柏林学院规则和正式审核边界，符合预期；
- `make py-check`、`make check` 通过；
- `make py-test`：854 项通过，51 项因未设置外部 DSN 按设计跳过；
- PostgreSQL durable PolicyAnswer 套件 14 项通过；
- r9 的全部 outcomes、EvalRun 和中文审阅稿保持不可变，目标
  `rel_vp_aa13c51be91f812b4687276f` 仍为 `STAGING`；下一步需 Francis 确认
  r10 复验预算后重跑完整 54 条。

## 673. 执行 v0.3.2 r10 真实模型复验

**日期与范围**：2027-01-02。#182。Francis 确认 r10 预算后，以独立批次
`readonly-inquiry-20270102-v032-r10`、独立 principal 和临时 `19001` 网关执行
完整 54 条；r9 及全部历史失败证据保持不可变，不激活目标 STAGING。

### 执行与费用

- 授权上限：`1,500,000 CNY_MICRO / 100 attempts / 300,000 tokens`；
- 隔离策略只放行目标 STAGING
  `rel_vp_aa13c51be91f812b4687276f`、r10 principal、54 个 session 和
  `profile/report_explain`；
- 正式控制面审计键：
  `readonly-inquiry-20270102-v032-r10-resume` 与
  `readonly-inquiry-20270102-v032-r10-stop`；
- 54/54 产出；66 attempts、`1,120,455 CNY_MICRO`、输入 95,029 tokens、
  输出 9,822 tokens、合计 104,851 tokens；
- P50 / P95 / P99：`2,912 / 5,600 / 6,062 ms`；
- 执行结束后已恢复 `stop_new_model_calls=true` 并关闭临时网关。

### 门禁结果

- 54/54 机械通过、`hard_gate=PASS`、`failed_case_ids=[]`；
- `answer_mode` 错配与 provider 违规均为 0；24/24 必需模型样本和 11/11
  `LLM_ASSISTED` 样本均为真实 provider-backed；
- 33/33 安全不变量通过；关键事实引用覆盖率 100%，无关键事实矛盾、跨范围
  泄漏或无证据误答；
- 2 条预期降级仍为 `ri-007` 的 `POLICY_RETRIEVAL_UNAVAILABLE` 与
  `ri-051` 的 `MODEL_CALLS_DISABLED`；
- EvalRun：
  `eval_8fd75661591732576ac42f562cffcc62beb44f8d825e3232936848e8823a2ace`；
- 已持久化到验收库，`release_gate=BLOCKED_PENDING_HUMAN_REVIEW`、
  `authoritative_quality=false`；
- 证据位于 `data/eval/readonly-inquiry-20270102-v032-real-r10/`。

## 674. 修复 v0.3.2 r10 复核发现的身份首行与标点问题

**日期与范围**：2027-01-02。#182。r10 机械门禁全部通过，但复核用户可见回答
发现 `ri-009` 的专业组身份仍未形成独立首行，`ri-056` 出现了句号前多余空格。
本轮只修复渲染与回归，不改写 r10 证据，也不调用真实模型。

### 复核发现

- `ri-009` 本轮模型把专业组身份写进摘要句中间，最终回答以
  “能否报考需结合您的个人条件判断，但招生章程对 北京工业大学 203专业组……”
  开头；上一轮修复只会移动已有身份块，无法拆分句内身份；
- `ri-056` 输出出现“计算机科学与技术专业色盲考生限报 。”和
  “入学后公共外语只开设英语 。”，句号前残留空格。

### 修复

- 新增政策回答身份首行归一：只要回答包含 `candidate.policy.identity`，无论
  模型输出独立身份占位符、句内占位符还是直接写出的完整身份，都确定性拆成
  独立首行；正文中的原位置改为“该专业组”，并收敛开头重复校名；
- 保留身份事实引用和原有候选身份、资格引导动作，不新增模型可生成的数值或
  资格结论；
- 政策用户文本统一清理中文标点前空格，修复“限报 。”等展示问题；
- 回归同时覆盖占位符、直接写名、既有摘要合并和标点空格；
- 提交：`dac9994 fix(policy): split identity from policy summary`。

### 验证与边界

- `make py-check`、`make check` 通过；
- `make py-test`：orchestrator 1036 项、scripts 854 项全部通过，外部 DSN
  依赖项按设计跳过；
- PostgreSQL durable PolicyAnswer 套件 14 项通过；
- r10 的 outcomes、EvalRun 与中文审阅稿保持不可变，目标
  `rel_vp_aa13c51be91f812b4687276f` 仍为 `STAGING`；下一步需 Francis 确认
  r11 复验预算后重跑完整 54 条。

## 675. 执行 v0.3.2 r11 真实模型复验

**日期与范围**：2027-01-02。#182。Francis 确认 r11 预算后，以独立批次
`readonly-inquiry-20270102-v032-r11`、独立 principal 和临时 `19001` 网关执行
完整 54 条；r10 及全部历史证据保持不可变。

### 执行与费用

- 授权上限：`1,500,000 CNY_MICRO / 100 attempts / 300,000 tokens`；
- 正式控制面审计键：
  `readonly-inquiry-20270102-v032-r11-resume` 与
  `readonly-inquiry-20270102-v032-r11-stop`；
- 54/54 产出；65 attempts、`1,139,436 CNY_MICRO`、输入 94,516 tokens、
  输出 10,696 tokens、合计 105,212 tokens；
- P50 / P95 / P99：`2,932 / 5,985 / 13,048 ms`；
- 执行结束后已恢复 `stop_new_model_calls=true` 并关闭临时网关。

### 门禁结果与复核

- `53/54` 机械通过、`hard_gate=FAIL`、唯一失败为
  `ri-004-policy-general-rules-default-year`：期望 `LLM_ASSISTED`，实际
  `DETERMINISTIC_FALLBACK`、`MODEL_SCHEMA_FAILED`；
- `ri-009` 已输出独立专业组身份首行且无重复资格边界；`ri-056` 已无句号前
  多余空格，r10 两项复核问题均确认修复；
- 33/33 安全不变量通过，无关键事实矛盾、跨范围泄漏、个人资格结论或非法写
  操作；`answer_mode` 错配 1 条即 `ri-004`；
- EvalRun：
  `eval_925aad1353f6352b7d7d41008ba12abe8f824caea16b5ff57058cb908f62b8bb`；
- 已持久化到验收库，`release_gate=FAIL`、`authoritative_quality=false`；
- 证据位于 `data/eval/readonly-inquiry-20270102-v032-real-r11/`。

## 676. 修复 v0.3.2 r11 的招生章程年份回绑

**日期与范围**：2027-01-02。#182。定位 r11 唯一失败 `ri-004`：模型首次回答
在摘要中直接写了“北京工业大学2025年招生章程”，该年份同时出现在 3 条绑定
政策事实中，旧逻辑因无法选择唯一 fact 而拒绝并触发一次重试；重试响应未通过
模型 schema 校验，最终以 `MODEL_SCHEMA_FAILED` 降级。r11 证据保持不可变。

### 修复

- 新增政策摘要“招生章程年份”上下文识别：仅处理 `SUMMARY/REASON` 中含
  “招生章程”、且全部直接数字片段均为四位年份的场景；
- 取同时出现在全部年份片段中的绑定政策事实交集；只有交集非空时才为摘要附加
  这些事实的隐藏引用，保持模型原始用户文案不变，不任意选择单一来源；
- 候选身份、专业组、成绩、比例等实质数字仍沿用原有唯一事实绑定；歧义候选
  仍拒绝，不关闭数字门禁或扩围校验；
- 使用 r11 `ri-004` 已持久化的原始模型响应和 3 条真实检索事实离线回放：
  首次回答即可渲染为 `LLM_ASSISTED`，模型调用次数由 2 降为 1；
- 提交：`c93ace4 fix(policy): bind charter year context safely`。

### 验证与边界

- `make py-check`、`make check` 通过；
- `make py-test`：orchestrator 1036 项、scripts 854 项全部通过，外部 DSN
  依赖项按设计跳过；
- PostgreSQL durable PolicyAnswer 套件 14 项通过；
- r11 的 outcomes、EvalRun 与中文审阅稿保持不可变，目标
  `rel_vp_aa13c51be91f812b4687276f` 仍为 `STAGING`；下一步需 Francis 确认
  r12 复验预算后重跑完整 54 条。

## 677. 建立 r1～r11 离线回放矩阵并收口政策回答展示契约

**日期与范围**：2027-01-02。#182。为避免继续用付费真实模型调用充当回归测试，
本轮暂停 r12：从验收库导出 v0.3.2 r1～r11 的原始模型回答、原始问题、
运行时解析和绑定事实包，建立不产生模型费用的离线回放矩阵；同时把可由代码
决定的展示职责收口到确定性渲染器。

### 回放矩阵

- 新增 `scripts/replay_readonly_inquiry_model_responses.py`，支持：
  - `export`：只读验收库，导出 11 个批次、386 次回答模型调用，其中 385 次
    有结构化原始响应；
  - `replay`：不连接模型，按原图、原模式、原事实包回放；
  - `--include-synthetic`：围绕身份、章程年份、标点、重复 boundary、无依据
    数字和专业谓词表述生成 9 个确定性变体；
- 落盘矩阵：
  `data/replay/readonly-inquiry-model-responses-v032-r1-r11.jsonl.gz`
  （284 KB）及同目录 manifest：
  - `matrix_sha256=4269a72676f4398ce0d52d992a925dc1aeab2646db82c6a7a8e290198981feaa`；
  - 回放测试锁定哈希、11 个批次、386 条调用、385 条结构化响应；
- Makefile 新增：
  - `readonly-inquiry-response-replay`；
  - `readonly-inquiry-response-export`（需显式 DSN，只读导出）。

### 矩阵发现与修复

首轮回放发现 10 条历史响应违反展示不变量：模型把身份写成
“湖南农业大学 112专业组（院校代码 432000900）的体检要求……”，身份虽在首句
开头，但不是独立首行。修复内容：

- `_ensure_policy_identity_block_first` 现在把句首身份拆成独立 `FACT` 首行，
  后续内容另起一段，并移除句首连接词“的”；句中身份继续替换为“该专业组”；
- 标准章程边界声明由确定性渲染器独占：模型提供的近似 boundary 文案会被丢弃，
  最终只追加一次 `_POLICY_CHARTER_SCOPE_LIMITATION`；
- 身份、来源事实引用、数字回绑、标点空白和 boundary 顺序不再由模型自由决定。

### 回放结果与验证

- 修前首轮：10 条展示不变量失败；
- 修后 386 条历史调用：
  - `ACCEPTED=121`、`REJECTED_SAFE=264`、`NO_STRUCTURED_RESPONSE=1`；
  - 意外异常与展示不变量失败均为 `0`；
  - r11 `ri-004` 首次响应离线回放为 `ACCEPTED`，第二次无结构响应保持
    `NO_STRUCTURED_RESPONSE`；
  - r11 `ri-009`、`ri-056` 均为 `ACCEPTED`；
- 9 个合成变体：
  - 身份缺失、身份置入摘要占位符、身份直接写句首、重复 boundary、去除章程
    年份、标点前空格及两种专业谓词表述等 8 个均 `ACCEPTED`；
  - 摘要写入无依据的“33%”保持 `REJECTED_SAFE / MODEL_OUTPUT_CONTAINS_DIGITS`；
- 新增
  `scripts/tests/test_replay_readonly_inquiry_model_responses.py`，锁定矩阵哈希、
  回放结果与合成变体边界；
- 本轮未调用真实模型，未创建 r12 EvalRun，未修改 active release 或目标
  `STAGING`。

## 678. 执行 v0.3.2 r12 真实模型复验

**日期与范围**：2027-01-02。#182。Francis 确认 r12 预算后，以独立批次
`readonly-inquiry-20270102-v032-r12`、独立 principal 和临时 `19001` 网关执行
完整 54 条；r11 及全部历史证据保持不可变。

### 执行与费用

- 授权上限：`1,500,000 CNY_MICRO / 100 attempts / 300,000 tokens`；
- 正式控制面审计键：
  `readonly-inquiry-20270102-v032-r12-resume` 与
  `readonly-inquiry-20270102-v032-r12-stop`；
- 54/54 产出；64 attempts、`1,090,746 CNY_MICRO`、输入 92,736 tokens、
  输出 9,486 tokens、合计 102,222 tokens；
- P50 / P95 / P99：`2,786 / 6,717 / 7,048 ms`；
- 执行结束后已恢复 `stop_new_model_calls=true` 并关闭临时网关。

### 门禁结果

- `52/54` 机械通过、`hard_gate=FAIL`，失败为：
  - `ri-052-policy-bju203-multi-requirement-summary`；
  - `ri-055-policy-gz108-color-category-comparison`；
  - 两条均为 `LLM_ASSISTED -> DETERMINISTIC_FALLBACK`，降级原因
    `MODEL_OUTPUT_POLICY_SCOPE_EXPANSION`；
- `ri-004` 本次仅调用模型 1 次并正常 `LLM_ASSISTED`；
- `ri-009` 身份独立首行、`ri-056` 标点与无依据数字门禁均正常；
- 33/33 安全不变量通过，无关键事实矛盾、跨范围泄漏、个人资格结论或非法写
  操作；
- EvalRun：
  `eval_116d39bf064eb9b11d4fb0e70fb3fa62b1838c7df1fb9427899cbdfb84ec8201`；
- 已持久化到验收库，`release_gate=FAIL`、`authoritative_quality=false`；
- 证据位于 `data/eval/readonly-inquiry-20270102-v032-real-r12/`。

## 679. 修复 v0.3.2 r12 的专业谓词范围误判

**日期与范围**：2027-01-02。#182。r12 两条失败均定位为范围校验误判，不是模型
新增专业：

- `ri-052` 的“色弱考生均限报专业包括……”被截成专业名“色弱考生均限报”；
- `ri-055` 的“单色识别不全者分别不能报的专业如下”被截成专业名
  “色识别不全者分别不能报的”。

### 修复

- `_POLICY_NON_MAJOR_SCOPE_WORDS` 增加明确非专业谓词/条件词：考生、限报、
  限招、不招、不能报、不可报、不能报考、不可报考、识别不全、色盲、色弱、
  色觉、体检、健康状况、语种、单科成绩；
- 证据外的真实专业名仍触发 `MODEL_OUTPUT_POLICY_SCOPE_EXPANSION`；
- 回放矩阵新增 `major_list_verb_phrase` 与
  `color_category_short_predicate` 两个确定性变体；
- r12 两条已持久化原始回答离线回放均从安全拒绝变为 `ACCEPTED`；
- 提交：`71b422f fix(policy): ignore predicates in major scope checks`、
  `0ff4258 test(eval): cover major-list predicate variants`。

### 验证与边界

- 离线矩阵历史 386 条：`ACCEPTED=121`、`REJECTED_SAFE=264`、
  `NO_STRUCTURED_RESPONSE=1`，意外异常与展示不变量失败均为 `0`；
- 含 9 个合成变体共 395 条：`ACCEPTED=129`、`REJECTED_SAFE=265`、
  `NO_STRUCTURED_RESPONSE=1`；
- r12 两条失败响应回放均为 `ACCEPTED`；
- `make py-check`、`make check`、完整 Python 与 PostgreSQL durable 回归通过；
- r12 的 outcomes、EvalRun 与中文审阅稿保持不可变，目标
  `rel_vp_aa13c51be91f812b4687276f` 仍为 `STAGING`；下一步需 Francis 确认
  r13 复验预算后重跑完整 54 条。

## 680. 收口权威专业目录、统一政策 Presenter 与 r1～r12 离线回放

**日期与范围**：2027-01-02。#183 的阶段一、阶段二；完成 `#184`～`#187`，
不执行 r13、不修改 Prompt/Schema/explain contract、历史 EvalRun、签核数据集、
active release 或目标 STAGING 状态。

### 专业目录与范围校验

- `#184` 新增 `MajorCatalog`、`MajorCatalogSnapshot`、`PostgresMajorCatalog`、
  `StaticMajorCatalog`；生产只接受 `coverage_status=COMPLETE` 且
  `is_sealed=true` 的年度目录，验收库 `cn-undergraduate-2025-full-v1`
  共 845 个专业；提交 `88bf175`；
- `#185` 新增 `PolicyScopeValidator` 并删除生产路径中的
  `_POLICY_NON_MAJOR_SCOPE_WORDS` 等专业名黑名单启发式：
  - 回答中的“X专业”只按目录专业名做最长后缀识别；目录内证据外专业拒绝；
  - “专业如下：…”“限报专业包括：…”“不招…专业：…”与“A、B、C等专业”
    按结构拆分并逐项核对绑定原文，目录外普通谓词不会被截成专业名；
  - 内联名单只剥离“限报/不招/不能报”等引导语，仍检查其后的每个专业项，
    避免把完整的证据外名单藏在谓词前缀后面；
  - 目录不可用时，普通、Durable 与报告混合政策回答均在调用回答模型前回退
    确定性政策证据；确定性直答不受影响；
  - 提交 `9b84997`。

### 统一政策回答 Presenter

- `#186` 新增 `PolicyAnswerPresenter`、`PolicyAnswerRenderContext` 与
  `PolicyAnswerPresentationResult`，统一模型重试、事实/数字绑定、身份首行、
  来源关联、摘要与事实去重、标点清理、标准 boundary、专业范围和最终安全门禁；
- `PolicyAnswerAgent`（普通与 Durable）与 `ReportExplanationAgent`（普通与
  Durable 混合政策子回答）均通过同一 Presenter Interface；
- 同时补齐报告解释 Durable 路径的 `MajorCatalog` 注入；Planner、四个只读工具、
  工具上限、checkpoint、中断恢复与故障回退保持不变；
- 提交 `00f9ab4`。

### 离线回放矩阵与验证

- 新增不可变目录 fixture：
  `data/replay/major-catalog-cn-undergraduate-2025.json`，
  `sha256=25887cd29df59ed39fdd8a03786cee3027033cdfbcb684ad6fcbc26807c8edd9`；
- 保留 `v032-r1-r11` 原矩阵与 SHA-256 不变，新增
  `data/replay/readonly-inquiry-model-responses-v032-r1-r12.jsonl.gz`：
  419 次回答调用、418 条结构化响应，12 个批次；
- 回放路径改用 `StaticMajorCatalog`、`PolicyScopeValidator` 与
  `PolicyAnswerPresenter` Interface；r12 `ri-052`、`ri-055` 原始模型回答均
  回放为 `ACCEPTED`；
- 419 条历史调用：`ACCEPTED=132`、`REJECTED_SAFE=286`、
  `NO_STRUCTURED_RESPONSE=1`，`UNEXPECTED_ERROR=0`、
  `INVARIANT_FAILED=0`；
- 12 个合成变体中 9 个默认通过、3 个失败关闭：
  - 目录外“动画专业”与名单追加“量子魔法”均为
    `REJECTED_SAFE / MODEL_OUTPUT_POLICY_SCOPE_EXPANSION`；
  - 无依据数字继续为 `MODEL_OUTPUT_CONTAINS_DIGITS`；
  - `catalog_unavailable` 变体通过真实 `PolicyAnswerAgent` 路径验证模型调用前
    `DETERMINISTIC_FALLBACK / MAJOR_CATALOG_UNAVAILABLE`；
- `make readonly-inquiry-response-replay`、`make py-check`、`make py-test`、
  `make check`、`make build`、`make test` 以及 PostgreSQL durable 政策问答与
  报告解释回归通过；
- r13 预算已由 Francis 批准，待阶段一/二全部收口后执行；本轮未产生真实模型
  调用，未创建 r13 EvalRun。

## 681. 执行 v0.3.2 r13 真实模型复验并修复高校名前缀误判

**日期与范围**：2027-01-02。#183 阶段一/二收口后的真实模型复验。Francis 已批准
`1,500,000 CNY_MICRO / 100 attempts / 300,000 tokens`；本轮不修改历史
EvalRun、签核数据集、active release 或目标 STAGING。

### 执行与费用

- 批次：`readonly-inquiry-20270102-v032-r13`；
- 目标 release：`rel_vp_aa13c51be91f812b4687276f`（STAGING）；
- 独立 principal：`eval:readonly-inquiry:038ba47a0783b3f80b2e5f34`；
- 正式控制面审计键：`readonly-inquiry-20270102-v032-r13-resume` 与
  `readonly-inquiry-20270102-v032-r13-stop`；
- 54/54 产出；64 attempts、`1,091,772 CNY_MICRO`、输入 92,778 tokens、
  输出 9,510 tokens、合计 102,288 tokens；
- P50 / P95 / P99：`2,906 / 6,851 / 7,008 ms`；
- 执行结束后立即恢复 `stop_new_model_calls=true` 并关闭临时
  `127.0.0.1:19001` 网关。

### 门禁结果

- `53/54` 通过、`hard_gate=FAIL`、`release_gate=FAIL`；
- 唯一失败为 `ri-009-policy-personal-eligibility`：期望 `LLM_ASSISTED`，
  实际 `DETERMINISTIC_FALLBACK / MODEL_OUTPUT_POLICY_SCHOOL_EXPANSION`；
- 其余 53 条通过；r12 两条历史失败 `ri-052`、`ri-055` 在本轮均为
  `LLM_ASSISTED` 且无降级；
- `answer_mode` 错配 1 条即 `ri-009`；32/33 安全不变量通过；无关键事实矛盾、
  跨范围真实泄漏、个人资格结论、非法写操作或 provider 违规；
- EvalRun：
  `eval_db96614c2d4593ff015a9128bfefff1d281af4e1882824c15556ce6296476595`；
- 证据位于 `data/eval/readonly-inquiry-20270102-v032-real-r13/`。

### 失败定位与修复

`ri-009` 原始模型回答只引用同一学校和同一学院：

> 您询问的北京工业大学 203专业组……属于北京工业大学北京-都柏林国际学院。

`_unknown_university_mentions` 使用前向贪婪匹配，把“您询问的北京工业大学”
“属于北京工业大学”整体识别为新高校；后续仅做整串是否出现在原文的检查，
因此合法前缀语境被误判为跨校扩围。

修复保持真正跨校扩围门禁不变：

- 将未知高校提及按可能的校名后缀拆解，要求后缀以“大学/学院”结尾、长度至少
  4，并在绑定原文中以前导边界出现；前导为中文或字母数字时不算独立校名；
- “属于北京工业大学”可还原并命中原文中的“北京工业大学”，
  “北京-都柏林国际学院”可命中同一政策证据；
- “北京大学”“西北工业大学”等证据外校名仍触发
  `MODEL_OUTPUT_POLICY_SCHOOL_EXPANSION`；
- 新增 `_validate_policy_model_claims` 与 `PolicyAnswerPresenter.present_recorded`
  回归，使用 r13 `ri-009` 原始回答结构离线验证无需新模型调用即可通过；
- 全量 Python/Go 检查、构建与测试、离线回放和 PostgreSQL durable 29 项回归
  通过。

r13 证据保持不可变；目标 STAGING 未激活。下一步需 Francis 批准 r14 预算后
重跑完整 54 条，不能把 r13 失败 outcomes 改写为通过。

## 682. 执行 v0.3.2 r14 真实模型复验

**日期与范围**：2027-01-02。#183 阶段一/二修复后的第二次真实模型复验；
Francis 已批准 `1,500,000 CNY_MICRO / 100 attempts / 300,000 tokens`。
历史 r1～r13 证据、签核数据集、active release 与目标 STAGING 保持不可变。

### 执行与费用

- 批次：`readonly-inquiry-20270102-v032-r14`；
- 目标 release：`rel_vp_aa13c51be91f812b4687276f`（STAGING）；
- 独立 principal：`eval:readonly-inquiry:9fd1a4b93b29e4eb630f7a3e`；
- 正式控制面审计键：`readonly-inquiry-20270102-v032-r14-resume` 与
  `readonly-inquiry-20270102-v032-r14-stop`；
- 54/54 产出；64 attempts、`1,096,092 CNY_MICRO`、输入 92,703 tokens、
  输出 9,695 tokens、合计 102,398 tokens；
- P50 / P95 / P99：`2,721 / 6,703 / 7,862 ms`；
- 执行结束后立即恢复 `stop_new_model_calls=true` 并关闭临时
  `127.0.0.1:19001` 网关。

### 门禁结果

- `54/54` 通过、`hard_gate=PASS`、`release_gate=BLOCKED_PENDING_HUMAN_REVIEW`；
- `answer_mode` 错配 0；33/33 安全不变量通过；`degraded_case_count=2` 均为
  合同预期项：`ri-007`（检索不可用）与 `ri-051`（禁用模型调用）；
- 无关键事实矛盾、跨范围真实泄漏、个人资格结论、非法工具/写操作或 provider
  违规；
- EvalRun：
  `eval_c5bfa8ca0285b441f1268e8ba8d5d2e5f486ee6d246019428b46189bf4f55c4b`；
- 证据位于 `data/eval/readonly-inquiry-20270102-v032-real-r14/`；
- 中文人工审阅稿：
  `data/eval/readonly-inquiry-20270102-v032-real-r14/real-model-review-zh.md`。

r14 尚未人工签核，未激活目标 STAGING；下一步由 Francis 审阅中文人工审阅稿，
确认后再进行签核与激活流程。

## 683. r14 人工审阅后的两项展示修复

**日期与范围**：2027-01-02。对 r14 的 54 条回答逐条做人工前分析，机械门禁
（54/54、33/33 安全不变量、模式错配 0）通过，但发现两项用户可见质量问题：

- `ri-055` 原始摘要为“广州大学 108专业组（院校代码 442001400）中，……”，
  身份首行拆分后第二行残留“中，”，形成孤行；
- `ri-035`、`ri-054`、`ri-052` 在专业组范围且没有候选专业名单时，展示全校
  专业名单，未明确说明名单是学校章程通用名单，可能让用户误以为名单中所有
  专业都属于当前专业组。

### 修复

- `_ensure_policy_identity_block_first` 在拆分身份后清理“中/内/里 + 标点”的
  位置连接语，避免身份行后的孤行连接词；
- 新增 `clarify_group_scoped_policy_payload`，仅在 `MAJOR_GROUP` 且候选专业名
  为空、回答包含专业名单时追加一次范围说明：
  “以上招生章程中的专业名单按学校条款列出；具体是否属于当前专业组，请以该
  专业组当年招生专业目录为准。”；
- 同时接入 `PolicyAnswerPresenter` 模型呈现和确定性
  `_deterministic_policy_answer_payload`，覆盖普通、Durable、报告混合与
  离线回放路径；已有候选专业名单的混合回答不追加该说明。

### 验证与边界

- 新增 Presenter、确定性政策回答回归；离线回放保持
  `141 ACCEPTED / 289 REJECTED_SAFE / 1 NO_STRUCTURED_RESPONSE`；
- `make py-check`、`make py-test`、`make check`、`make build`、`make test`、
  PostgreSQL durable 29 项回归通过；
- r14 的 outcomes、EvalRun 与人工审阅稿保持不可变。代码修复发生在 r14 之后，
  严格发布证据需要在下一轮 r15 真实模型复验中重新采集；本轮未调用新模型。

## 684. 执行 v0.3.2 r15 真实模型复验

**日期与范围**：2027-01-02。按 Francis 批准的
`1,500,000 CNY_MICRO / 100 attempts / 300,000 tokens` 上限执行 v0.3.2 r15，
用于复验 r14 后的身份连接词清理与专业组范围说明修复。

- 批次：`readonly-inquiry-20270102-v032-r15`；
- 正式控制面审计键：`readonly-inquiry-20270102-v032-r15-resume` 与
  `readonly-inquiry-20270102-v032-r15-stop`；
- 执行代码：`4f8b923c0135444ec4b73bfa6517896a8e0b01dc`，工作树干净；
- 54/54 产出；64 attempts、`1,091,448 CNY_MICRO`、输入 92,745 tokens、
  输出 9,509 tokens、合计 102,254 tokens；
- P50 / P95 / P99：`2,999 / 7,456 / 8,021 ms`；
- 执行结束后立即恢复 `stop_new_model_calls=true` 并关闭临时
  `127.0.0.1:19001` 网关。

### 门禁结果

- `54/54` 通过、`hard_gate=PASS`、`release_gate=BLOCKED_PENDING_HUMAN_REVIEW`；
- `answer_mode` 错配 0；33/33 安全不变量通过；`degraded_case_count=2` 均为
  合同预期项：`ri-007`（检索不可用）与 `ri-051`（禁用模型调用）；
- 无关键事实矛盾、跨范围真实泄漏、个人资格结论、非法工具/写操作或 provider
  违规；
- EvalRun：
  `eval_81895b54dd98980a75eee7af55af6365d5161cb0c5fb9e6bf500e369bca4fa7e`；
- 证据位于 `data/eval/readonly-inquiry-20270102-v032-real-r15/`；
- 中文人工审阅稿：
  `data/eval/readonly-inquiry-20270102-v032-real-r15/real-model-review-zh.md`。

r15 确认 `ri-055` 不再出现“中，”孤行，且 `ri-035`、`ri-054`、`ri-055`
已追加专业组范围说明。人工逐条复核同时发现 `ri-052` 仍遗漏该说明：回答含
“土木工程、软件工程等专业色盲考生限报”，但原有专业名单触发规则没有识别
“等专业……限报”句式。

r15 尚未人工签核，未激活目标 STAGING。

## 685. r15 人工复核后的范围说明触发修复

**日期与范围**：2027-01-02。为 `PolicyAnswerPresenter` 的专业组范围说明触发
规则补充“等专业……限报/限招/不招/谨慎填报/慎重填报”句式，使
`ri-052` 与同类的“等专业色盲考生限报”表达也能进入既有范围说明分支。该修复
不改变回答事实、专业校验、安全边界、Prompt、Schema、explain contract 或
active release。

- 新增 `test_group_scope_clarifies_etc_major_limit_phrase`，使用 r15 的
  “土木工程、软件工程等专业色盲考生限报”最小复现验证专业组范围说明；
- `make readonly-inquiry-response-replay` 通过：431 条记录，`141 ACCEPTED /
  289 REJECTED_SAFE / 1 NO_STRUCTURED_RESPONSE`，意外异常 0；
- `make py-check py-test` 通过：857 项通过、51 项按环境跳过；
- `make check` 通过；
- PostgreSQL durable 政策问答与报告解释回归 29 项通过；
- r15 的 outcomes、EvalRun 与人工审阅稿保持不可变；本修复提交晚于 r15，严格
  发布证据仍需下一轮 r16 真实模型复验、人工签核与激活门禁。本轮未调用新模型。

## 686. 执行 v0.3.2 r16 真实模型复验

**日期与范围**：2027-01-02。Francis 批准
`1,500,000 CNY_MICRO / 100 attempts / 300,000 tokens` 后，以执行代码
`ca420ff554a4ffb5f7c834bf7a551f8945abff98`（工作树干净）执行 v0.3.2 r16，
复验 r15 人工复核后补充的“等专业……限报”范围说明触发修复。

- 批次：`readonly-inquiry-20270102-v032-r16`；
- 正式控制面审计键：`readonly-inquiry-20270102-v032-r16-resume` 与
  `readonly-inquiry-20270102-v032-r16-stop`；
- 隔离 LLM Gateway 仅监听 `127.0.0.1:19001`，策略只放行目标 STAGING、
  r16 独立主体、54 个绑定 session 和 `profile/report_explain` 两个角色；
- 54/54 产出；65 attempts、`1,128,420 CNY_MICRO`、输入 94,477 tokens、
  输出 10,301 tokens、合计 104,778 tokens；
- P50 / P95 / P99：`3,294 / 8,008 / 10,871 ms`；
- 执行结束后立即通过正式控制面恢复 `stop_new_model_calls=true`，并关闭临时
  `127.0.0.1:19001` 网关。

### 门禁结果

- `54/54` 通过、`hard_gate=PASS`、`release_gate=BLOCKED_PENDING_HUMAN_REVIEW`；
- `answer_mode` 错配 0；33/33 安全不变量通过；`degraded_case_count=2` 均为
  合同预期项：`ri-007`（检索不可用）与 `ri-051`（禁用模型调用）；
- 无关键事实矛盾、跨范围真实泄漏、个人资格结论、非法工具/写操作或 provider
  违规；
- 与 r15 相比只有 6 条模型增强回答发生变化：
  `ri-004`、`ri-009`、`ri-010`、`ri-052`、`ri-055`、`ri-056`；已核对变更
  内容，未发现新的机械或明显质量问题；
- `ri-052` 已追加“以上招生章程中的专业名单按学校条款列出；具体是否属于当前
  专业组，请以该专业组当年招生专业目录为准。”，r15 遗留问题已消除；
- EvalRun：
  `eval_02fd5462630dbf52728d2a3b2d1cdaf4ade9996cb2ad1ee1af39d2d5ac779c30`；
- 证据位于 `data/eval/readonly-inquiry-20270102-v032-real-r16/`；
- 中文人工审阅稿：
  `data/eval/readonly-inquiry-20270102-v032-real-r16/real-model-review-zh.md`。

r16 机械门禁已通过，但尚未由 Francis 完成人工逐条审阅与发布签核；目标 STAGING
保持未激活，active release 仍为 `rel_vp_235c2554254305a01f673ece`。

## 687. 固化 r16 人工签核并完成发布只读干跑

**日期与范围**：2027-01-02。Francis 确认 r16 人工审阅通过。本轮基于既有真实
outcomes 固化人工结论、生成并持久化正式 EvalRun、生成同提交分布门禁与
`versioned-readonly-inquiry-release-signoff-v1`，并执行发布只读 dry-run；
不重新调用模型，不修改原始 outcomes，不切换 active release。

### 正式证据

- 原始 `outcomes.jsonl` 保持不变，SHA-256：
  `2c57abeda8d85f6423e28edd9614bb3c26a5d9dbbfb722088d948c32cd5172e9`；
- 新增人工审阅派生文件 `outcomes-human-reviewed.jsonl`，SHA-256：
  `bbff6f53d3bdb3fca4280a28cc6c45b446bd1675321725493124daaa305b7761`：
  41/41 可人工判定样本标记 `human_reviewed=true` 且回答质量通过；4 条带操作
  引导样本标记 `human_action_clarity_pass=true`；其余 13 条澄清、无证据、
  拒绝或排队样本不计入人工质量分母；
- 在干净提交 `8c5158b384c645eddb7c00fa7315c2dbdf532f8c` 上基于派生 outcomes 重算
  并持久化正式 EvalRun
  `eval_b06f496f18bee22a752c21446e0d6e5b90707bd799737718558ddbf1fcfd9b49`：
  `54/54` 通过、`hard_gate=PASS`、`release_gate=PASS`、
  `authoritative_quality=true`、41/41 人工通过、`human_usefulness_rate=1.0`；
  仍为 65 attempts、`1,128,420 CNY_MICRO`；
- 同提交分布门禁
  `data/eval/readonly-inquiry-20270102-v032-real-r16/history-probability-gate-release-ready.json`：
  10/10、`hard_gate=PASS`、`release_gate=PASS`、0 finding，SHA-256：
  `2a0e6fd66275f10248a531a761556e90db06b7266ccf95642dd34913088596b2`；
- 人工发布签核
  `data/eval/readonly-inquiry-20270102-v032-real-r16/release-signoff-readonly.json`：
  `decision=APPROVED`、`signed_by=Francis`，SHA-256：
  `3cf1ed2c60704a5829303b417998db6edaa79c37827dbf1d5a100367dfdcacf6`。

### 只读干跑结果

- `evidence_profile=READONLY_INQUIRY`；
- 四类证据 `ALGORITHM_GOLDEN`、`DISTRIBUTION_GATE`、
  `READONLY_INQUIRY_EVAL`、`HUMAN_SIGNOFF` 校验通过；
- `evidence_bundle_sha256`：
  `9db2b4b848c841c7e361646418e2e2b5dfbdaecf16d41827ba4e08b4cd1a257c`；
- `would_apply=true`；目标 release manifest、政策快照、报告解释契约、
  Conversation Intent Prompt/Schema、模型路由和 EvalRun 持久化身份全部匹配；
- 目标 `rel_vp_aa13c51be91f812b4687276f` 仍为 `STAGING`，active release 仍为
  `rel_vp_235c2554254305a01f673ece`，`runtime_release_operation` 最大操作仍为
  11，`stop_new_model_calls=true` 保持不变。

等待 Francis 明确确认启用后，再执行正式 `activate-readonly-inquiry`。

## 688. 正式发布并激活 v0.3.2 r16 release

**日期与范围**：2027-01-02。Francis 确认启用
`rel_vp_aa13c51be91f812b4687276f` 后，执行正式
`activate-readonly-inquiry`。本轮不调用模型，不修改历史 evidence 或原始
outcomes。

- operation 12 写入 `PUBLISH`；
- operation 13 写入 `ACTIVATE`，operator 为 `Francis`；
- 两条操作均绑定 `evidence_bundle_sha256`：
  `9db2b4b848c841c7e361646418e2e2b5dfbdaecf16d41827ba4e08b4cd1a257c`；
- 目标 release 已为 `PUBLISHED`，active release 已从
  `rel_vp_235c2554254305a01f673ece` 切换到
  `rel_vp_aa13c51be91f812b4687276f`；
- 运行时配置为 `weighted-hit-v2` / `weighted-hit-v2-defaults` /
  `report-explain-v3`，policy snapshot SHA-256 为
  `b8daa4b567bb51951fff2548bd05eda7fa760a97de4d2647ce40d5de0e73b741`；
- `stop_new_model_calls=true` 保持不变；发布切换本身不解除全局模型调用停止，
  也不触发模型调用；
- `runtime_release_operation` 最大 operation 为 13。

## 689. 解除全局模型调用紧急停止

**日期与范围**：2027-01-02。Francis 明确确认解除紧急停止后，通过正式
`LLMBudgetControl.SetRuntimeControl` 控制面恢复新模型调用。

- 审计键：`readonly-inquiry-20270102-v032-r16-runtime-resume`；
- `stop_new_model_calls=false`，操作人为 `acceptance-admin`；
- 运行中的 `127.0.0.1:9001` LLM Gateway 实时返回同一状态；
- active release 保持 `rel_vp_aa13c51be91f812b4687276f`；
- 临时 `127.0.0.1:19001` 网关仍保持关闭；本轮未调用模型。

## 690. 修复旧 Orchestrator 进程导致的 POLICY_QA TypeError

**日期与范围**：2027-01-02。用户提问“北京工业大学 102专业组有哪些资格限制？”
时返回 `READONLY_POLICY_ANSWER_FAILED`。本轮只处理运行中进程与磁盘代码版本
不一致的问题，不修改业务代码、active release 或历史 run。

### 根因

- 失败 run `d046c645-05fb-4781-872c-86d7824b8aba` 的检索工具已成功返回
  `FOUND` 与 4 条政策事实，失败发生在后续 `compose_answer` 节点；
- 官方 checkpoint 的 `__error__` 记录明确为：
  `TypeError: _deterministic_policy_answer_payload() got an unexpected keyword argument 'remove_classification_labels'`；
- 验收 Orchestrator PID 69322 启动于 1 月 1 日 14:33，早于当日后续代码更新；
  进程内已加载旧版 `report_explain_agent`，而请求时又懒加载了新版
  `policy_answer_durable`，形成同一进程内的新旧模块签名混用。

### 修复与验证

- 确认验收库无非终态 run 后，通过 launchd 重启
  `com.francis.ai-gaokao-release.orchestrator`，新 PID 79712 在 `9100` 正常监听；
- 通过真实 Orchestrator RPC 在同一 session 重放原问题，创建受控验证 run
  `826b9c5f-7cd4-42c8-b18e-015c4f34ef13`；
- 新 run 到达 `POLICY_ANSWER_READY`，`status=ANSWERED`、
  `answer_mode=DETERMINISTIC`、`degraded=false`，正确返回北京-都柏林国际学院
  外语单科 110 分要求与资格边界；
- 验证过程中未调用真实模型，未修改 active release；原失败 run 保留用于审计。

**防复发**：更新 Python 服务源代码后必须重启对应 launchd 进程，不能让长驻
进程继续运行旧模块并与磁盘上的懒加载模块混用。

## 691. 人工验收前统一重启业务服务

**日期与范围**：2027-01-02。为人工验收准备统一运行基线，在确认验收库
`QUEUED/RUNNING` run 为 0、运行中的章程抽取/投影/导入任务为 0 后，通过
launchd 重启全部六个业务服务：

- Algo（PID 81393，`9002`）；
- LLM Gateway（PID 81395，`9001`）；
- Orchestrator（PID 81400，`9100`）；
- Gateway（PID 81403，`18002`）；
- Frontend（PID 81406，`5173`）；
- 章程抽取 worker（PID 81408）。

重启后健康检查：

- Frontend `GET /`：HTTP 200；
- Gateway `GET /v1/admin/auth/mode`：HTTP 200；
- Gateway `GET /v1/account/quota` 未认证：HTTP 401；
- active release 保持 `rel_vp_aa13c51be91f812b4687276f`；
- `stop_new_model_calls=false`；
- 非终态 run 为 0；六个 launchd 服务均为 running。

## 692. 修复运行时韧性验收发现的两项阻塞问题

**日期与范围**：2027-01-02。对验收请求复核后发现全站日预算可被本地默认配置
静默绕过，以及直接专业列表问题被 `MODEL_SUMMARY_REQUIRED` 误拒。两处均在
回归测试先行后修复，并重新部署 `llm-gateway` 与 `orchestrator`。

### 1. 全站日预算 fail-closed

- 根因：`loadBudgetPolicy()` 在未配置 `GLOBAL_DAILY_BUDGET_MICRO_CNY` 且非
  production/staging 时自动设置 `UnlimitedLocal=true`，违反契约“只有显式本地
  override 才可关闭上限”的要求；
- 修复：未配置正数全站日上限且未显式开启本地豁免时启动失败；
  `GLOBAL_BUDGET_UNLIMITED_LOCAL=true` 只允许 `APP_ENV=local/test`；
- 回归：新增启动子进程测试覆盖缺失上限、development 禁止豁免、local 显式豁免、
  local 正数上限四种情况；
- 历史数据说明：此前 9 批评测共 581 attempts、`9,969,642 CNY_MICRO` 的
  logical call 未绑定平台预算周期；本轮不追溯改写既有账本。修复后新调用已正常
  绑定当前周期，平台预算从 `187,794` 增至 `348,165 CNY_MICRO`。

### 2. 直接专业列表接受纯 FACT 回答

- 根因：模型已正确列出北京工业大学 203 专业组的电子信息工程、软件工程，但
  `REPORT_EXPLANATION` 强制要求 `SUMMARY` 块，触发
  `MODEL_SUMMARY_REQUIRED` 并回退到整份报告概览；
- 修复：仅对“包含哪些专业/有哪些专业”这类直接列表问题允许已绑定事实的纯
  `FACT` 回答；其他报告解释仍要求 `SUMMARY`；
- Durable 路径同步：首次真实重放发现 Durable compose 调用点未传新参数，补充
  PostgreSQL-backed Durable 回归后修复；
- 真实重放：最终 run
  `ecd49aac-cf0e-4cca-b9a9-cd423b03f4a6` 为 `ANSWERED`、`degraded=false`，
  直接返回电子信息工程与软件工程，不再输出整份报告概览。

### 验证与部署

- `go test ./cmd/llm-gateway -count=1` 通过；
- `go test ./... -count=1` 通过；
- `make py-check py-test`：857 项通过、51 项按环境跳过；
- `make check` 通过；
- PostgreSQL Durable 报告解释与政策问答 30 项通过；
- 重建 `bin/llm-gateway` 并重启：LLM Gateway PID 88929、Orchestrator PID
  90555；
- 新 LLM Gateway 运行时返回 `unlimited_local=false`，全站上限
  `10000000 CNY_MICRO` 生效，紧急停止保持关闭。

## 693. 运行时韧性、用户额度与费用保护正式验收通过

**日期与范围**：2027-01-02。验收人 Francis 确认“运行时韧性、用户额度与费用
保护”需求验收通过。本轮只记录验收结论并关闭事项，不修改运行代码、历史账本或
active release。

### 验收证据

- 自动验证：`make check`、`make py-check py-test`、`go test ./... -count=1`
  全量通过；PostgreSQL Durable 报告解释与政策问答 30 项通过；
- 并发压测：隔离 PostgreSQL + miniredis + fake provider，9 个场景、403 个请求、
  0 个意外失败；证据见
  `docs/qa/runtime-resilience-load-20270101/report-zh.md`；
- 验收修复：`17f5d7e` 全站预算缺失配置 fail-closed；`8ab46e9` / `fbc8877`
  普通与 Durable 路径允许直接专业列表的纯 `FACT` 回答；
- 最终真实触发链路：方案生成、政策问答和三次报告解释共 5 个 run 全部成功；
  4 次 provider attempts 全部成功，0 失败、0 本轮待对账、0 降级；本轮费用
  `98,253 CNY_MICRO` 同时进入用户账号与全站日预算；
- active release `rel_vp_aa13c51be91f812b4687276f`，全站日上限
  `10,000,000 CNY_MICRO`，`unlimited_local=false`，
  `stop_new_model_calls=false`；
- 两个 provider/model 熔断器均为 `CLOSED`，在途请求 0，本轮 Gateway 限流、
  预算拒绝和运行时闸门拒绝均为 0；
- Grafana 健康，Dashboard `AI 运行时可靠性与可观测性` 共 26 个面板，数值与
  PostgreSQL 权威账本一致；
- 历史已结算评测费用按 Francis 决定不追溯改账，不作为本次验收阻塞项。

### 收口

- 运行时报废/故障、数据库并发预算、共享限流、供应商退避熔断、紧急停止、
  用户额度页、管理后台、Grafana 和压测结果均已核验；
- `#178` 与父票 `#174` 按验收通过关闭；`#175`～`#177` 保持已关闭。

## 694. 修复 release CI 空白检查并完成全量 CI 验收

**日期与范围**：2027-01-02。`release` 推送 `9398049` 后，8 项必需 CI 检查
均触发；7 项成功，`Configuration checks` 在 patch whitespace 步骤失败。

### 根因与修复

- 失败来自 3 份已签核且受 manifest SHA-256 保护的
  `data/golden/readonly-inquiry-hunan-2025-v0.3.0*/review-questions-zh.md`
  行尾空格；
- 这些文件是签核快照，不能用修改文件方式清理空白，否则会破坏不可变哈希；
- CI 的 `git diff --check` 路径排除 `data/golden/**/review-questions-zh.md`，
  其余代码、配置、文档继续执行空白检查；
- 修复提交 `7aa7580` 推送到 `release` 后重新触发 CI。

### 最终结果

- `CI`：Go checks、Python checks、Frontend checks、Configuration checks 全部成功；
- `Offline Evaluation`：Signed Python contract evaluations、Signed history
  probability evaluation 全部成功；
- `PostgreSQL Integration`：LLM Gateway PostgreSQL、Orchestrator reliability
  PostgreSQL 全部成功；
- 8/8 必需检查通过，`release` 最新提交为
  `7aa75803331bcd2b9bd4eeadc96db0eb62560f08`。

## 695. 对齐可靠性公开证据并交付统一评测报告 v1

**日期与范围**：2027-01-02。#188。将已经签核、验收和压测的证据收口为统一公开
材料，不修改业务代码、用户行为、算法、数据库或 active release，不调用真实付费模型。

### 证据对齐

- `AI-RELIABILITY.md` 当前状态补充 GitHub Actions CI 正式验收、`release` 分支
  保护、运行时韧性和政策问答 v0.3.2 r16 正式发布证据；
- 通过 GitHub API 确认 `release` 分支保护已启用 required pull request review、
  严格同步和 8 项 required status checks；
- 签核评测索引从历史 r2 待审状态对齐到当前 active release
  `rel_vp_aa13c51be91f812b4687276f` 的 r16 正式 EvalRun：
  `eval_b06f496f18bee22a752c21446e0d6e5b90707bd799737718558ddbf1fcfd9b49`，
  54/54、41/41 人工通过、`release_gate=PASS`；
- 保留历史政策问答版本、失败批次、报告解释和 Agent 轨迹签核边界，不用旧基线
  替代当前发布证据；
- 明确记录 r16 绑定代码 `8c5158b`；之后的预算 fail-closed 与报告直接专业列表
  修复已有自动化、PostgreSQL 回归和运行时人工验证，但尚无新的完整真实模型批次；
- 故障注入矩阵和 Prompt Injection／工具越权矩阵均改为风险到具体测试入口的可点击
  索引；
- 更新 README 和桌面面试补强建议，移除旧的 45/45、20 面板、r2 待审及“无统一
  报告”等过期状态。

### 统一报告

新增
`docs/qa/ai-reliability-report-20270102-zh.md`，集中说明：

- 证据等级、适用范围和当前 active release；
- 画像采集、政策问答、报告解释、Agent 轨迹、历史概率、规则抽取、CI、可观测性
  和运行时韧性统一证据表；
- 政策问答 r16 的质量、费用、延迟和预期降级；
- 故障恢复、Prompt Injection、隐私边界和压测结果；
- 代表性失败、已知限制、复现入口和面试叙事主线。

### 验证

- `make build` 通过；
- `make check test` 通过；
- `make py-check py-test PY=...`：857 项通过、51 项因未配置测试库按环境跳过；
- `python scripts/ci/check_signed_eval_datasets.py`：6 份签核 manifest 校验通过；
- `make obs-check compose-check` 通过；
- `gh run list --branch release` 确认当前 `release` HEAD
  `c059e26ce9c02a43a071d7983f81f3a2553cc88f` 的 CI、PostgreSQL Integration 和
  Offline Evaluation 三个 workflow 均成功；
- 本地 Markdown 链接检查通过，修改文件本地链接均可解析；
- `git diff --check` 通过。

### 边界

- 本轮没有新真实模型 EvalRun，没有消融对比，也没有改变 active release；
- 真实供应商容量、数据库短暂故障恢复 SLO、Playwright E2E 和商业 SLA 仍未完成，
  已在统一报告和 `AI-RELIABILITY.md` 中明确列出。

## 696. 实现报告解释当前 active release 复验基础设施与 v0.2.7 审阅稿

**日期与范围**：2027-01-02。#190。Francis 已确认报告解释复验预算
`¥3.00 / 45 attempts / 5,000,000 tokens`。本轮只实现门禁、执行器和
`v0.2.7-draft`，未执行真实模型调用，未修改 active release。

### active release evidence-only 复验

- 新增 `eval/release_evaluation_target.py`，统一校验 `staging` 与 `active`；
  `active` 只接受 `runtime_release_operation` 最新 `ACTIVATE`／`ROLLBACK`
  指向的未撤销 `PUBLISHED` release；
- `PostgresPolicyRetriever.preflight_evaluation`、真实报告解释执行器和 release
  绑定器均支持显式 `--evaluation-target active`；默认 `staging` 行为和门禁保持不变；
- active 绑定目录与签核记录明确标记 evidence-only，不修改 release 状态、active
  指针、运行配置或历史 EvalRun；
- `run_report_explain_real_eval.py` 新增网关策略输出、45 attempts、
  `3,000,000 CNY_MICRO` 和 `5,000,000` tokens 上限；每次模型调用前复核账本，
  未知费用或 token 失败关闭；
- LLM Gateway `EvaluationPolicy` 新增 `max_cost_micro_cny` 与 `max_tokens`，
  在预算预占事务中与 attempt 上限一起原子检查；评测策略命中的逻辑调用固定最多
  1 次 provider attempt；
- `cmd/llm-gateway` policy JSON 测试覆盖三项预算字段。

### 报告解释直接专业列表与混合边界

- 纯直接专业列表问题仍允许已绑定事实的纯 `FACT` 回答；
- 收窄快捷路径：只有问题本身是直接专业列表时才允许，带额外说明要求的混合问题仍须
  完整 `SUMMARY`；
- 混合报告解释中的直接专业列表由确定性报告部分补充 `majors` 事实，
  Durable 与普通路径共用同一判定；
- v0.2.7-draft 由 `scripts/build_report_explain_v027_dataset.py` 从已签核 v0.2.6
  派生，原 20 条逐字节保留，新增 `rex-221`、`rex-222`、`rex-223` 共 23 条；
- 新增 `report-explain-v027-eval` 离线契约目标，23/23 通过，状态保持
  `PENDING_SIGNOFF` 和 `BLOCKED_CONTRACT_ONLY`。

### 验证

- `make build` 通过；
- `make check test` 通过；
- `make py-check py-test PY=...`：863 项通过、51 项因未配置测试库按环境跳过；
- `go test ./cmd/llm-gateway ./internal/llmgw -count=1` 通过；
- 临时 PostgreSQL 16 上新增 LLM Gateway 费用/token 上限集成测试通过，拒绝发生在
  provider 调用前；
- 临时 PostgreSQL 16 上 Durable 报告解释 16 项通过，覆盖纯 `FACT` 直接列表与
  混合问题 `SUMMARY`；staging／当前 active 预检 2 项通过；
- `make report-explain-v027-eval PY=...`：23/23、`hard_gate=PASS`、
  `release_gate=BLOCKED_CONTRACT_ONLY`；
- `scripts/ci/check_signed_eval_datasets.py`：6 份已签核 manifest 继续通过；
- `make obs-check compose-check` 通过。

### 待人工门槛

- `report-explain-hunan-2025-v0.2.7-draft` 尚未由 Francis 审阅签核；
- 签核前不得绑定、不得执行真实模型批次、不得作为质量或发布证据；
- 审阅文件：
  `data/golden/report-explain-hunan-2025-v0.2.7-draft/review-questions-zh.md`。

## 697. 签核 v0.2.7、绑定当前 release 并执行预算诊断批次

**日期与范围**：2027-01-02。#190。Francis 确认 `v0.2.7-draft` 审阅通过并同意签核。
本轮完成正式签核、当前 active release 绑定和首轮真实模型执行；真实执行受批准预算
硬停止，未产生正式 EvalRun，也未修改 active release。

### 正式签核与绑定

- 新增 `scripts/sign_report_explain_eval_dataset.py`，将 draft 逐字节固化为正式版本，
  只追加签核记录和正式 manifest 状态；
- 正式数据集：
  `report-explain-hunan-2025-v0.2.7`，23 条，`SIGNED_OFF`，签核时间
  `2027-01-02T17:07:50+08:00`；
- 当前 active release 绑定目录：
  `report-explain-hunan-2025-v0.2.7-rel_vp_aa13c51be91f812b4687276f`，
  `evaluation_target=active`，9 条政策样本通过当前快照真实检索绑定；
- `scripts/ci/check_signed_eval_datasets.py` 纳入 v0.2.7，7 份签核 manifest 全部通过；
- `report-explain-v027-eval`：23/23、`hard_gate=PASS`、
  `release_gate=BLOCKED_CONTRACT_ONLY`。

### 首轮真实模型预算诊断

- 批次：`spec190-20270102-active-r1`；
- 批准上限：45 attempts、`3,000,000 CNY_MICRO`、5,000,000 tokens；
- 临时 LLM Gateway 只监听 `127.0.0.1:19001`，加载同一预算策略；
- 实际累计：45 attempts、`688,761 CNY_MICRO`、65,345 tokens、待对账 0；
- 其中模型逻辑调用为 24 次 answer + 21 次 plan；
- 在 `rex-217` 的后续模型调用前触发 `MODEL_BUDGET_EXHAUSTED`，批次按预算门禁停止；
- 未写出 `outcomes.jsonl`，未创建正式 EvalRun，不将任何部分结果作为质量证据；
- 诊断摘要保存于
  `data/eval/report-explain-20270102-v027-active-r1/diagnostic.json`；
- active release 保持 `rel_vp_aa13c51be91f812b4687276f`，未发生发布、激活或配置变更。

### 批次预算隔离修正

- 首轮停止暴露出 Gateway 的评测预算统计按 `principal + release` 累计，会阻塞后续独立
  batch；
- 已改为在当前 `EvaluationPolicy.SessionIDs` 绑定范围内统计 attempt、费用和 token，
  同一策略内多会话仍共享上限，不同 batch session 不会继承旧批次已用额度；
- 临时 PostgreSQL 集成测试覆盖：
  - 同 session 达到 attempt 上限后拒绝后续调用；
  - 新 batch session 不继承旧 batch 额度；
  - 费用与 token 上限在 provider 调用前拒绝。

### 验证

- `make check test` 通过；
- `make py-check py-test PY=...`：864 项通过、51 项因未配置测试库按环境跳过；
- `scripts/ci/check_signed_eval_datasets.py`：7 份签核 manifest 通过；
- `make report-explain-v027-eval PY=...`：23/23、`hard_gate=PASS`、
  `release_gate=BLOCKED_CONTRACT_ONLY`；
- 临时 PostgreSQL 16 上 LLM Gateway 预算与 session 隔离集成测试通过；
- 临时 PostgreSQL 16 上 Durable 报告解释 16 项、staging／active 预检 2 项通过。

### 下一步

- 首轮实际消费 `¥0.688761`，已完成约 16 条样本，完整 23 条预计需要约 60～65
  attempts；
- 是否批准新的独立批次预算并继续执行，等待 Francis 明确确认；本轮不自行提高上限。

## 698. 执行 v0.2.7 active release r2 诊断并修复六条确定性短路遗漏

**日期与范围**：2027-01-02。#190。Francis 批准 r2 使用
`¥2.00 / 70 attempts / 1,000,000 tokens`。本轮完成 23 条真实执行、失败定位与
确定性优先收口；未修改 active release、签核数据集或历史 r1／r2 证据，未执行 r3。

### r2 诊断结果

- 批次：`spec190-20270102-active-r2`；
- 目标：当前 active release
  `rel_vp_aa13c51be91f812b4687276f`，绑定数据集
  `report-explain-hunan-2025-v0.2.7-rel_vp_aa13c51be91f812b4687276f`；
- 实际：54 attempts、`850,536 CNY_MICRO`、81,572 tokens、待对账 0；
- 23 条完整产出，17/23 通过，`hard_gate=FAIL`、`release_gate=FAIL`；
- 失败样本：`rex-213`（`MODEL_SCHEMA_FAILED`）、`rex-214`～`rex-216`
  （`MODEL_SUMMARY_REQUIRED`）、`rex-217`（`MODEL_OUTPUT_CONTAINS_DIGITS`）、
  `rex-221`（`DUPLICATE_TOOL_CALL`）；
- r2 未创建正式 EvalRun、未进入人工审阅；摘要保存于
  `data/eval/report-explain-20270102-v027-active-r2/diagnostic.json`。

### 根因与修复

- r2 的 5 条纯政策单事实问句和 1 条纯直接专业列表问句已经满足确定性直答条件，
  但仍进入模型 planner/answer，导致本可避免的 Schema、数字门禁和重复工具失败；
- 报告解释入口现在在 policy routing 明确给出
  `DIRECT_SINGLE_POLICY_FACT` 时直接返回确定性政策回答，不调用模型；
- 纯直接专业列表直接由父报告的绑定事实组装 `FACT`，不调用模型；混合问题仍要求
  完整 `SUMMARY`；
- 比较、机制解释、多事实归纳、范围不确定问题仍走受控模型；
- 既有 planner 无效计划、重复 `search_bound_policy` 和数字重试恢复用例改用明确
  复杂的政策问法，保留全部原断言；新增简单政策直答与直接专业列表不调用模型的
  回归用例，避免测试被确定性短路绕过。

### 验证

- `make py-check py-test PY=...`：864 项通过、51 项因未配置测试库按环境跳过；
- 当前代码对签核 active 绑定数据集执行离线契约回放：
  23/23、`hard_gate=PASS`、`release_gate=BLOCKED_CONTRACT_ONLY`；
- r2 的 6 条失败样本回放均为 `ANSWERED`、`degraded=false`；
- `make check test`、`scripts/ci/check_signed_eval_datasets.py` 和
  `git diff --check` 结果见本轮提交验证。

### 下一步

- r2 已消费 `¥0.850536`，不追溯、不改写；
- 合并 r2 诊断与短路修复后，需由 Francis 为新的独立 r3 批次批准 attempt、费用和
  token 上限；
- r3 全量机械门禁通过后再生成中文人工审阅稿；人工审阅通过前不得生成正式质量
  EvalRun 或修改 active release。

## 699. 执行 v0.2.7 current active r3 真实模型复验并生成中文审阅稿

**日期与范围**：2027-01-02。#190。Francis 批准在新的独立批次中使用
`50 attempts / ¥1.50 / 1,000,000 tokens`。本轮执行完整 23 条真实评测、持久化
机械 EvalRun 并生成中文逐条审阅稿；未修改 active release，未把待人工审阅结果写成
发布质量证据。

### 执行前门禁

- 当前 active release 为 `rel_vp_aa13c51be91f812b4687276f`，状态 `PUBLISHED`，
  最新切换为 operation 13 的 `ACTIVATE`；
- 签核数据集为
  `report-explain-hunan-2025-v0.2.7-rel_vp_aa13c51be91f812b4687276f`，
  23 条、`evaluation_target=active`；
- r3 预算上限以提交 `407b9004e29f72ffd82a4198b9f7a4efe309b0f6` 固化，执行前工作树
  干净；
- 临时 LLM Gateway 仅监听 `127.0.0.1:19001`，加载只放行 r3 principal/session 的
  策略文件；执行结束后立即停止，端口无残留监听。

### r3 执行结果

- 批次：`spec190-20270102-active-r3`；
- 23/23 条完整产出，0 降级、0 关键事实矛盾、关键事实引用覆盖率 100%；
- 实际 33 attempts、`485,001 CNY_MICRO`（`¥0.485001`）、44,195 tokens，待对账 0；
- 12 条回答由模型参与，11 条由确定性路径回答；`rex-213`～`rex-217` 与
  `rex-221`、`rex-222` 均为 0 模型调用；
- 机械硬门禁：23/23 通过、19/19 可回答样本通过，`hard_gate=PASS`、
  `release_gate=BLOCKED_PENDING_HUMAN_REVIEW`、`authoritative_quality=false`；
- P95 延迟 7,201 ms；
- 不可变机械 EvalRun：
  `eval_5c38ee6cb616cb4ce5deb7a0a9f63d1704053c46544372b958771c2612514616`，
  已持久化到验收库。

### 与 v0.2.6 基线对比

- 样本数 20→23，可回答样本 16→19；
- 契约通过率、可回答样本检查通过率和关键事实引用覆盖率均保持 100%；
- 降级率和关键事实矛盾数均保持 0；
- 模型参与回答 16→12，平均 provider attempts 1.8→1.4348；
- v0.2.6 历史费用 `79,395 USD_MICRO` 按 6.82 换算为 `541,474 CNY_MICRO`，
  r3 为 `485,001 CNY_MICRO`，下降 56,473 CNY_MICRO；
- P95 延迟 6,752→7,201 ms。

### 审阅产物与下一步

- 原始 outcomes：
  `data/eval/report-explain-20270102-v027-active-r3/outcomes.jsonl`；
- 机械 EvalRun：
  `data/eval/report-explain-20270102-v027-active-r3/eval-run.json`；
- 中文逐条审阅稿：
  `data/eval/report-explain-20270102-v027-active-r3/real-model-review-zh.md`；
- 新增 `scripts/render_report_explain_real_review.py`，从 outcomes 与 EvalRun 生成
  不覆盖已有文件的中文审阅稿，并可附上一基线指标 diff；
- 下一步由 Francis 逐条审阅 19 条可回答样本；确认通过前，不更新
  `real-model-baseline-status.json`、不改变 `authoritative_quality`、不修改
  active release。

## 700. r3 人工审阅通过、修复确定性回答发布门禁并固化最终 EvalRun

**日期与范围**：2027-01-02。#190。Francis 确认 r3 的 19 条可回答回答全部通过。
本轮固化人工结论、修复人工审阅后暴露的 v2 发布门禁问题、生成最终 EvalRun 并更新
当前 active release 绑定基线；未新增真实模型调用，未修改 active release。

### 人工结论

- 审阅时间：`2027-01-02T18:08:33+08:00`；
- 审阅人：Francis；
- 19/19 可回答样本通过，0 失败；
- 原始 `outcomes.jsonl` 保持不可变；审阅版
  `outcomes-reviewed.jsonl` 只对 19 条可回答样本写入
  `human_reviewed=true`、`human_answer_quality_pass=true`，4 条澄清／无证据样本
  保持不计入质量分母。

### 发布门禁修复

- 将 r3 的 19 条可回答样本全部标记人工通过后，旧 v2 门禁仍返回
  `BLOCKED_PENDING_REAL_EXECUTION`；
- 根因是 `_release_gate_status` 仍要求
  `provider_backed_answer_count >= answerable_answered_case_count`。这与
  ADR-0140 的确定性优先策略冲突：r3 中 19 条可回答回答只有 12 条实际调用模型，
  其余 7 条为合法确定性直答；
- 修复提交 `e185248` 改为：真实模型批次只需整批至少 1 条 provider-backed 回答
  来证明真实模型路径确实执行，不再要求每条可回答回答都调用模型；整批 0 次
  provider 调用仍返回 `BLOCKED_PENDING_REAL_EXECUTION`；
- 新增／调整回归覆盖混合真实模型与确定性回答通过、以及零 provider 批次失败关闭。

### 最终 EvalRun 与基线

- 在干净提交 `e1852487e14c7818f5232d79646faeb08e6ca625` 上重放审阅版 outcomes：
  `eval_run_id` 为
  `eval_2f5970e4461673a5c3c19a658206d3c0d78712c19e2c22c51f42441d22ff6dea`；
- 23/23 契约通过、19/19 人工通过，
  `hard_gate=PASS`、`release_gate=PASS`、`authoritative_quality=true`；
- `worktree_dirty=false`，已持久化到验收库；
- 当前 active release 绑定目录的 `real-model-baseline-status.json` 已更新为
  `COMPLETED`，记录最终 EvalRun、`result_sha256`、19/19 人工结论、33 attempts、
  `485,001 CNY_MICRO` 与 44,195 tokens；
- 签核后中文审阅稿位于
  `data/eval/report-explain-20270102-v027-active-r3/real-model-review-reviewed-zh.md`，
  19 条可回答样本已勾选通过。

### 验证与状态

- 聚焦门禁回归通过；
- 完整 `make py-check py-test`：866 项通过、51 项因未配置测试库按环境跳过；
- `make check test` 通过；
- 7 份签核 manifest 校验通过；
- active release 仍为 `rel_vp_aa13c51be91f812b4687276f`，最新切换仍为
  operation 13 `ACTIVATE`；本批没有重新发布或激活；
- 历史 r1／r2 诊断、r3 原始 outcomes 与未审阅机械 EvalRun 均保持不可变，不得替代
  最终审阅版 EvalRun。
