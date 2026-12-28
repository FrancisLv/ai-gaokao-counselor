# Charter Import Contract

| 项 | 内容 |
| --- | --- |
| 版本 | v1.3 |
| 状态 | 已确认；按 ADR-0034 实施 |
| 上游 | [ADR-0034](../adr/0034-charter-import-and-eligibility-review.md)、[PRD v1.3 FR-03/FR-10/FR-11/FR-13](../prd.md) |
| 关联 | [Eligibility Rules Contract](./eligibility-rules-contract.md)、[Rule Review Workflow Contract](./rule-review-contract.md)、[Evidence Contract](./evidence-contract.md) |

## 1. 目标与边界

本契约定义 V1 招生章程从人工上传或批量导入开始，到解析、规则抽取、审核和发布 release，
以及在线推荐如何使用发布规则进行补问和专业过滤的完整边界。

V1 只接受招生章程。底层保留 `document_type` 扩展位，但其他官方材料不在本契约范围。

在线运行期不得现场读取章程原文判断资格；资格只由绑定 release 的已发布 `RuleVersion` 和
结构化用户事实决定。

## 2. 核心不变量

1. **单一入口。** 人工上传与批量导入都进入同一个导入管线。
2. **不可变版本。** 文件、关键元数据和官方重新发布都创建新修订版，不原地覆盖。
3. **逻辑身份优先。** 重复判断先看“学校 + 报考年 + 招生章程”，再看内容哈希。
4. **显式处理。** 上传不自动调用 LLM；解析确认后才可启动规则抽取。
5. **来源可审计。** 每次导入记录来源渠道、取得时间、取得方式、操作人和文件哈希。
6. **URL 是发布条件。** 官方来源 URL 仅作声明，不访问验证；缺失时保持 `UNVERIFIED_SOURCE`。
7. **发布期裁决。** 只有审核、抽样和覆盖通过的规则进入新 release。
8. **在线确定性。** 同输入、同 release、同规则集得到相同资格结果和候选顺序。
9. **组级硬过滤。** 专业级完成硬性判定；组内任一专业 `FAIL` 时整组不可推荐，不能因其他专业可报而保留。
10. **失败关闭。** 未处理、未知、冲突或覆盖不足的候选不得进入正式推荐。

## 3. 领域对象

```text
CharterImportBatch
  import_id
  source_channel: MANUAL_UPLOAD | BULK_IMPORT
  manifest_sha256
  status
  created_by
  created_at

CharterRevision
  revision_id
  charter_id
  revision_number
  application_year
  university_id
  school_id
  province_scopes[]
  category_scopes[]
  batch_scopes[]
  title
  source_uri
  acquired_at
  acquired_method
  effective_from
  effective_to
  file_uri
  file_sha256
  file_size
  media_type
  provenance_status
  status
  supersedes_revision_id
```

`charter_id` 表示“内部学校 ID + 报考年 + V1 招生章程”的稳定逻辑身份。标题、文件和适用域
都属于修订版属性。

## 4. 导入清单

批量导入必须提供批次级 `manifest.json`。人工单文件上传不要求用户填写 manifest；服务端从文件
识别必要元数据并生成同一结构，再进入相同导入管线。

```json
{
  "schema_version": 1,
  "source_channel": "BULK_IMPORT",
  "documents": [
    {
      "charter_id": null,
      "supersedes_revision_id": null,
      "university_id": 1001,
      "school_id": "31",
      "application_year": 2025,
      "title": "某大学2025年普通本科招生章程",
      "provinces": ["湖南"],
      "categories": ["物理类", "历史类"],
      "batches": ["本科批"],
      "source_uri": "https://zs.example.edu.cn/",
      "acquired_from_uri": "https://www.gaokao.cn/school/1/news",
      "source_uri_type": "ADMISSIONS_SITE",
      "acquired_at": "2026-11-24T10:00:00+08:00",
      "acquired_method": "OFFICIAL_WEBSITE_DOWNLOAD",
      "effective_from": "2025-01-01",
      "effective_to": null,
      "file_name": "charter.pdf",
      "file_sha256": "<64 lowercase hex>"
    }
  ]
}
```

约束：

- `source_channel=MANUAL_UPLOAD` 时由服务端根据登录身份生成，不接受客户端伪造。
- 新增导入不得提供未知 `charter_id`；更正必须明确 `supersedes_revision_id`。
- `file_sha256` 可由系统计算并与 manifest 校验，不接受与文件不一致的值。
- 批量 manifest 中的标题、年份、学校、科类和批次继续显式提供并校验。
- 人工单文件上传采用确定性元数据识别：优先使用 JSON/TXT 的结构化字段，其次使用正文标题、
  学校全称、招生范围、科类和批次表述，最后才用文件名补足标题/学校候选；学校候选必须与院校
  主表精确匹配，禁止模糊匹配或让 LLM 猜测。
- 元数据识别同时返回当前章程重复检查结果。内容完全相同的普通上传不得创建导入批次；内容或
  元数据不同时必须由审核员明确选择更正，不能自动替代当前修订版。
- 标题、学校和报考年是自动导入的必有身份字段；任一字段无法可靠识别时拒绝创建导入批次，
  并返回 `METADATA_INCOMPLETE` 及缺失字段说明。
- 适用省份按系统边界归一为湖南；文件明确声明招生范围时可保留声明值，全国范围归一为湖南。“除上海外”“不含湖南”等排除表达中的省份不得计入适用省份；若全国范围明确排除湖南，则不得自动补默认湖南。
  科类和批次优先采用正文明确值；正文未限定时，按文件中的本科/专科培养层次分别归一为
  `物理类 + 历史类` 和 `本科批/专科批`。培养层次也无法识别时返回缺失字段错误。
- 人工上传的取得时间取服务端接收时间，取得方式记为 `MANUAL_FILE_UPLOAD`，生效起始按识别出的
  报考年归一为 `YYYY-01-01`。
- 官方来源 URL 缺失不阻止单文件导入，但修订版保持 `UNVERIFIED_SOURCE`，不得签署材料覆盖；
  第三方聚合站 URL 只写入 `acquired_from_uri`，不得冒充官方 `source_uri`。
- URL 只校验格式，不做网络访问。
- `source_uri` 表示官方来源，优先级为招生网址、学校官网；`acquired_from_uri` 单独保存实际下载页。

## 5. 文件与存储

- 接受 PDF、HTML、TXT、JSON。
- 原文件存对象存储；数据库保存 `file_uri`、SHA-256、大小、媒体类型和定位信息。
- 本地开发可使用文件系统适配器，但业务接口不暴露本地路径语义。
- 加密、损坏、空文件、伪造媒体类型和超限文件拒绝导入。
- 扫描 PDF 进入 `OCR_PENDING`，可补充 OCR 文本或文本文件；原 PDF 保留为证据。
- `OCR_PENDING` 不进入解析完成、规则抽取、审核或发布。

### 5.1 解析文本与结构产物

- 成功解析同时写入 `PARSED_TEXT/parsed-text-v1` 与
  `PARSED_STRUCTURE/parsed-structure-v1`；前者继续作为全部旧读取方的 canonical 正文投影，
  后者保存正文块、家具区、位置、稳定诊断和版本身份。
- 正文块限于 `HEADING/PARAGRAPH/LIST_ITEM/TABLE_ROW`，开始/结束偏移是相对 canonical
  正文的 UTF-8 字节偏移；同一正文的块偏移、文本哈希与正文哈希必须自洽。
- 页眉、页脚、目录和导航进入 `furniture`，不得进入规则来源单元。
- 结构 artifact 是不可变内容：同一修订版同一 artifact ID 的哈希冲突必须报错，不得覆盖；
  仅元数据变化且正文哈希不变时，更正修订版复制 `PARSED_TEXT` 与 `PARSED_STRUCTURE`。
- 诊断政策版本固定为 `charter-parse-quality-v1`，至少覆盖
  `ARTICLE_NUMBER_SEQUENCE_BROKEN`、`EMPTY_BODY`、`BODY_LENGTH_ABNORMAL`、
  `DUPLICATE_TOC`、`TABLE_RELATION_LOST`、PDF 页眉页脚重复、目录、阅读顺序不确定和
  HTML 内容根推断。诊断码是机器契约，中文说明只由 UI 映射。
- `EMPTY_BODY` 阻止启动规则抽取；`TABLE_RELATION_LOST` 允许保留审核可见性，但阻止审核完成与
  章程规则集批准。扫描 PDF 仍只进入 `OCR_PENDING`，不是 `EMPTY_BODY`。
- 缺失结构 artifact 的旧修订版返回 `LEGACY_UNAVAILABLE`，不得显示为 `PASS`；旧读取路径保留。
- #52 仅从 `PARSED_STRUCTURE` 的正文块生成规则来源单元，保留 `structure_block_id` 与结构快照
  哈希；关系丢失的表格行不得伪装为可靠 `TABLE_ROW`。
- 正文不存在显式 `第X条` 时，若同时出现中文序号一级项（如 `九、录取原则、规则及要求`）和
  阿拉伯数字主条款（如 `4.普通类专业录取规则`），解析器按常规编号层级写入 `section_path`
  与 `article_label`：一级项形成章节边界，不再与下一行正文合并；`section_path` 只保存
  简短章节标题，字段项取冒号前的标题，不得复制整段正文。主条款形成稳定标签；`（1）` 等
  编号子项和无编号续行继承最近主条款。带字段内容的一级项保留为 `BODY`，仅承载后续正文或
  主条款的纯章节标题为 `CONTEXT`。存在显式 `第X条` 的文档继续使用原解析分支，不受此规则
  影响。
- 常规编号中的括号中文二级标题（如 `（一）患有下列疾病者`、`（二）有关专业不予录取`）
  作为独立二级作用域：进入二级标题时写入 `section_path` 并重置阿拉伯主条款编号；后续
  `1.`、`2.` 在各自二级作用域下重新编号。括号阿拉伯子项 `（1）` 仍继承当前主条款，不提升
  为二级章节。仅当当前没有活动主条款，或标题后重新出现 `1.` 序列时，才将括号中文项判定
  为二级章节，避免误合并其他文档中的子项列表。
- 常规编号下的 `1.` 可在不同一级章节中重复，来源单元分组必须同时绑定章节路径与主条款
  标签；二级章节下的同名 `1.` 也必须因完整 `section_path` 不同而保持独立，不能仅用 `1.`
  作为全文分组键；显式 `第X条` 保持既有分组语义。
- 常规编号识别随解析器版本发布：HTML/PDF `6`、TXT/JSON `8`。旧解析产物仍需重新导入或
  重新解析后才会获得新的 `section_path` 与规则组；规则审核页对旧批次中 `section_path`
  与正文相同的来源单元做去重展示，避免同一正文同时作为标题、路径和正文重复出现。

## 6. 状态机

```text
CREATED
 → VALIDATING
 → STAGED
 → PARSING
 → PARSED
 → EXTRACTING
 → REVIEW_READY
 → REVIEWING
 → PUBLISHED

任意解析前状态 → VOIDED
已发布修订版 → SUPERSEDED
来源缺失 → UNVERIFIED_SOURCE
扫描件 → OCR_PENDING
不可恢复错误 → FAILED
批次部分失败 → PARTIAL
```

- `PARSED` 必须人工确认后才能进入 `EXTRACTING`。
- 解析本身是确定性操作且不调用 LLM，正常页面在用户点击“解析章程”后直接执行；
  解析完成后通过一次“确认解析结果并开始抽取”动作显式确认解析结果、模型调用和
  费用。该确认必须发生在 `EXTRACTING` 前，不得由上传自动触发。
- `EXTRACTING` 为一次章程导入批次生成一个共享 staging release 和一个抽取批次；全部章程修订版
  绑定到该 release，避免每份文档产生独立审核计划。
- 抽取执行器以常驻 worker 运行，短间隔轮询 `EXTRACTING` 项目；页面同时轮询当前导入批次，
  在全部文件离开 `EXTRACTING` 后自动显示 `REVIEW_READY/PARTIAL/FAILED`，不要求用户手动刷新。
- `GET /v1/admin/charter-imports/{import_id}` 对正在抽取、待审核和抽取失败的文件返回
  `extraction_progress` 摘要，包含当前 `batch_id`、文件级进度状态、已完成 / 总原始批次、
  已处理 / 总来源单元、是否可重试和简短失败码。进度必须按 `source_revision_id` 从
  `rule_extraction_batch_plan` 和检查点聚合；多份章程共用一个抽取批次时不得把共享批次总数
  当成每份文件自己的总量。
- 材料管理页为每份文件展示紧凑进度摘要和单一自适应入口，多文件导入只在详情标题区域展示
  “若干份抽取中 / 已完成”等数量汇总。完整诊断字段仍只在规则审核页展示；材料页不得展示
  未完成的规则候选，也不为每份文件额外发起抽取批次轮询。
- `REVIEW_READY` 后由规则审核计划接管；导入模块不得直接审核或发布规则。
- 批次内单个文件失败不阻塞其他文件处理，但整个批次保持 `PARTIAL/BLOCKED`。
- 单个规则来源单元的模型 Schema 拒绝必须保留原文并降级为 `UNSUPPORTED/NEEDS_REVIEW`；只有可重试
  的抽取失败文件允许“只重试失败项”，已进入 `REVIEW_READY` 的文件不得重复调用模型。

## 7. 更正与作废

### 7.1 未进入审核计划

- 作废错误章程：旧修订版转为 `VOIDED`。
- 上传更正版本：创建新修订版，旧版本转为 `SUPERSEDED`。
- 旧修订版产生的解析文本、chunk、抽取候选和抽取批次全部失效。

### 7.2 已进入审核计划

- 任意更正使整个审核计划变为 `STALE`。
- 旧计划不得继续批准、抽样或签署覆盖。
- 新修订版必须生成新的抽取批次和审核计划。

### 7.3 已发布

- 原 release 和原件不改写。
- 撤销受影响规则与章程规则覆盖。
- 新修订版重新抽取、审核和发布纠正 release。
- 使用错误规则生成的报告标记 `STALE/REVOKED`；保留内容供审计，但禁止草稿、修订和 PDF 操作。

### 7.4 展示性修订

- 所有修改都创建新修订版。
- 纯标题等展示信息修订不要求重新解析或抽取。
- 任何影响正文、适用域、证据哈希或规则表达的修改都级联作废派生规则。

## 8. 持久化建议

新增迁移只追加，不改历史迁移。建议至少包含：

- `charter_import_batch`：来源渠道、manifest 哈希、批次状态、创建人；
- `charter_import_item`：批次内文件、目标章程、逐项状态和错误；
- `charter_identity`：学校、报考年、文档类型和当前有效修订版；
- `charter_revision`：不可变文件/元数据、适用域、来源状态、修订号和前序版本；
- `charter_import_event`：校验、解析、抽取启动、更正、作废和失败事件；
- `charter_processing_artifact`：解析文本、切分结果和规则抽取批次映射；
- `release_charter_revision`：release 绑定的章程修订版与证据集合。

规则来源单元必须复用解析层的条款切分结果，保存真实章节路径、条款标签、规则组和上一篇条款
上下文。章标题和章概述只作上下文，不生成独立规则证据。
上下文只用于解析“本专业/该专业/上述专业”等跨句引用，不能单独生成规则；候选证据仍只绑定当前
条款原文及其哈希。抽取批次来源快照覆盖完整解析输入，单元快照覆盖正文、`section_path`、
规则组和指代上下文。不同条款不得因共享章节而合并为一个规则组。

`NO_RULE_EXPLAINED` 不由模型填写。审核员通过来源单元处置接口提交具名理由，服务端追加
不可变处置修订并重算覆盖账本；`NOT_RELEVANT` 只表示模型判断内容与报考资格无关。
`OUT_OF_V1_SCOPE` 由确定性抽取门禁产生，用于艺术、体育等当前产品范围之外的特殊类型招生；
它不生成候选，不进入 `UNSUPPORTED` 人工异常闭环，也不与 `NOT_RELEVANT` 混同。

新批次的抽取实现由不可变 rollout policy 决定。`SHADOW` 只让正式新批次继续使用旧版并生成隔离
候选影子结果；切换不修改历史批次、正式规则集或 release。评测、影子差异和激活门禁见
[规则抽取评测契约](charter-rule-extraction-evaluation.md)。

约束建议：

- `charter_identity` 对“学校 + 报考年 + `document_type=charter`”唯一；
- 同一身份最多一个 `CURRENT` 修订版；
- 已发布修订版不可更新；更正操作只改变身份指针和旧版本状态；
- `file_sha256`、manifest 哈希和来源渠道由服务端生成或校验；
- 原件存储 URI 和证据哈希写入后不可原地修改；
- 作废、被替代、失败和发布状态都保留事件，不物理删除修订版。

`policy_doc/policy_chunk` 仅作为解析和切分后的派生读模型；其来源必须绑定章程修订版。

## 9. 模块接口

材料导入模块对 gateway、页面和 CLI 暴露以下业务操作：

```text
ImportCharterBatch(
  manifest,
  source_channel,
  actor
) -> CharterImportBatch

InferCharterMetadata(
  file_name,
  file,
  actor
) -> CharterManifestDocument

AdvanceCharterImport(
  import_id,
  action: VALIDATE | PARSE | START_EXTRACTION,
  expected_version,
  actor
) -> CharterImportBatch

CorrectCharter(
  revision_id,
  replacement,
  actor
) -> CharterRevision

VoidCharterRevision(
  revision_id,
  reason,
  actor
) -> CharterRevision

GetCharterImportStatus(
  import_id
) -> CharterImportBatch
```

页面、CLI、对象存储和数据库仓储都是适配器。模块内部隐藏媒体类型校验、哈希、身份匹配、
重复判断、状态流转、解析、切分和映射到规则抽取批次。

建议管理路由：

```text
GET  /v1/admin/charter-imports?limit=100
POST /v1/admin/charter-imports
POST /v1/admin/charter-imports:infer-metadata
GET  /v1/admin/charter-imports/{import_id}
POST /v1/admin/charter-imports/{import_id}:parse
POST /v1/admin/charter-imports/{import_id}:start-extraction
POST /v1/admin/charter-revisions/{revision_id}:correct
POST /v1/admin/charter-revisions/{revision_id}:void
```

列表摘要中的 `materials` 给出批次内每个**章程修订版**的章程身份、学校、报考年、状态和
`is_current`。材料管理默认按 `is_current=true` 聚合为**当前招生章程材料**；同一章程身份的
非当前修订版只通过该材料的历史版本入口展示。导入批次本身仍作为不可变审计记录保留。

所有写操作要求员工会话、CSRF、权限和幂等键。文件上传可由 multipart adapter 接收，但 CLI
和页面都必须先形成同一 manifest；页面不能直接调用解析器或规则抽取器。

## 10. 覆盖与发布

- `章程材料覆盖`：学校、报考年和适用域内的章程原件已完整处理。
- `章程规则覆盖`：规则审核计划通过后，按规则类型和适用域形成的 `FULL/PARTIAL/NONE`。
- 文件已上传不等于材料覆盖完整；材料覆盖完整也不等于规则已审核或可发布。
- 没有官方 URL、OCR 未完成、解析未确认、批次部分失败或审核未通过时，不得签署 `FULL`。
- 只有绑定新 release 的已发布规则可进入在线资格判断。

## 11. 在线资格链

```text
CONFIRMED profile_version
 → EstimateProb
 → EvaluateEligibility(release_id, candidate_groups, user facts)
 → collect missing_fields
 → BACKFILL_ASK
 → user answer / unknown / decline
 → new profile_version
 → PROFILE_CONFIRM
 → EvaluateEligibility
 → eligible candidate pool
 → OptimizeWishlist
```

- 缺字段补问必须合并，按字段去重，不得按学校重复弹窗。
- 补问卡展示受影响专业组数、学校/专业摘要和非敏感原因分类。
- 用户拒绝或不知道时，相关专业得到 `UNKNOWN`/`MISSING_REQUIRED_FACT` 并被正式方案过滤。
- 硬性 `FAIL` 不允许用户强制覆盖；建议性提醒不产生 `FAIL`。
- 过滤后候选不足时明确返回候选不足，不得放宽规则或使用 `UNKNOWN` 凑数。
- 正式报告只展示过滤数量与主要非敏感原因，完整规则表达式和健康明细留在内部证据包。

## 12. 权限

- 管理接口只接受 `employee_session`；用户账号 Cookie 不是员工凭证，不能进入 `/v1/admin/*`。
- `RULE_REVIEWER`：上传、更正、作废、确认解析、启动抽取、审核规则和签署章程覆盖。
- `RULE_PUBLISHER`：发布或撤销规则集合。
- 普通用户：即使持有有效用户登录会话，访问导入批次、章程文件、抽取结果、审核任务或覆盖状态
  也会因缺少员工会话被拒绝。

## 13. 旧数据迁移

- `docs/charters/2025` 的 TXT/JSON 原料转换为 manifest 批量包。
- 旧数据通过新导入、抽取、审核和发布链路重新入库。
- `scripts/ingest_charters.py` 退出正式增量写库路径，只可用于迁移工具或只读诊断。
- 迁移期间未完成新链路的章程不得宣称可发布或覆盖 `FULL`。

## 14. 验收场景

| ID | 场景 | 期望 |
| --- | --- | --- |
| CI-01 | 人工上传一份合法章程 | 生成导入批次，计算哈希，保存原件和元数据；不自动调用 LLM |
| CI-02 | 批量包中 97 份成功、3 份失败 | 批次为 `PARTIAL`，逐文件显示错误并可重试，不能发布覆盖 |
| CI-03 | 同学校同年重复导入相同文件 | 幂等返回已有修订版，不新增版本 |
| CI-04 | 同学校同年上传更正文件 | 新修订版替代旧版，旧派生抽取和审核计划失效 |
| CI-05 | 不同学校上传相同文件 | 分别建立逻辑章程身份，不错误合并 |
| CI-06 | 扫描版 PDF | 进入 `OCR_PENDING`，不能解析完成或抽取 |
| CI-07 | 无官方 URL | `UNVERIFIED_SOURCE`，允许暂存，不能签署 `FULL` |
| CI-08 | 后补 URL，正文哈希不变 | 创建元数据修订版，复用解析/抽取结果，重建审核计划和 release |
| CI-09 | 已发布章程发现错误 | 撤销规则并发布纠正 release；旧报告变为 `STALE/REVOKED` |
| CI-10 | 候选专业缺英语单科成绩 | 合并 `BACKFILL_ASK`，回答后生成新 `profile_version` 并重新确认 |
| CI-11 | 用户拒绝提供体检信息 | 只过滤依赖该事实的专业；其他候选继续 |
| CI-12 | 用户不满足硬性要求后尝试强制加入 | 请求被拒绝，正式方案不包含该专业 |
| CI-13 | 组内一个专业受限、另一个合格 | 整组 `FAIL` 并移除，禁止进入正式报告 |
| CI-14 | 所有候选资格未知或不合格 | 返回候选不足及主要原因，不用未知候选凑数 |
| CI-15 | 普通用户访问章程导入接口 | 返回 `EMPLOYEE_SESSION_REQUIRED`，不能使用用户 Cookie 获取管理权限 |

## 15. 非目标

- V1 不导入招生通知、招生计划专业备注或省级体检规定；
- V1 不实现爬虫、定时抓取或 URL 实时校验；
- V1 不在上传时自动调用 LLM；
- V1 不允许在线请求现场读取章程文本判断资格；
- V1 不允许用户绕过硬性资格过滤；
- V1 不实现多材料类型覆盖矩阵。
