# Shared Official Policy Reference V1

| 项 | 内容 |
| --- | --- |
| 状态 | 设计已确认 |
| Issue | [#80](https://github.com/FrancisLv/ai-gaokao-counselor/issues/80) |
| 上游 | [ADR-0073](../adr/0073-shared-official-policy-reference.md)、[Eligibility Advisory Contract](./eligibility-advisory-contract.md) |
| 首要场景 | 《普通高等学校招生体检工作指导意见》第一条被多份招生章程引用 |

## 1. 目标与边界

系统需要保存一份可被多份招生章程复用的官方政策正文与完整条款结构，使资格提醒能够引用“具体文件、具体修订版、具体条款”，并在用户端确定性展示原文，而不是由 LLM 临场解释。

V1 的目标是：

- 同一官方政策只维护一份规范化正文；
- 保存完整正文和完整条款索引，不局限于体检指导意见第一条；
- 章程提醒可以引用任意已审核条款；
- 已发布报告使用不可变正文和条款快照；
- 管理端不新增政策管理平台；
- 用户只看到当前提醒实际引用的条款，不浏览无关全文。

V1 不包含：

- 页面化政策导入、编辑器或条款树编辑器；
- 自动爬取和自动激活官网内容；
- 修订差异可视化；
- 链接健康巡检中心；
- 为政策维护单独新增员工角色或审批工作流；
- 将政策正文生成为 `RuleVersion` 或据此过滤、重排专业。

## 2. 领域模型

### 2.1 SharedPolicyDocument

政策的稳定身份，不承载可变化正文。

```text
policy_identity_id
canonical_title
document_number
issuers[]
jurisdiction
aliases[]
```

身份优先由“规范化文号 + 发布机关”确定；无文号时才使用“机关 + 标题 + 发布日期”并人工确认。URL、网页标题和文件名不是稳定身份。

### 2.2 SharedPolicyRevision

一个不可变的官方正文快照。现有 `policy_doc` 继续作为正文与检索身份，并关联共享政策身份。

```text
policy_revision_id
policy_identity_id
revision_label
promulgated_on
published_on
official_url
user_facing_url
backup_url
retrieved_at
full_text
content_sha256
review_status
reviewed_by
reviewed_at
validity_note
```

状态只允许：

- `PENDING_REVIEW`
- `ACTIVE`
- `SUPERSEDED`
- `RETIRED`

已激活或替代的修订版不得原地修改。

### 2.3 SharedPolicyClause

修订版内的完整层级条款索引，支持“部分 → 条 → 项”。

```text
policy_clause_id
policy_revision_id
parent_clause_id
clause_path
ordinal
heading
text
char_start
char_end
content_sha256
```

`clause_path` 示例：

```text
part-1/article-1
part-1/article-3/item-5
part-2/article-1
```

条款路径在同一政策身份下尽量保持稳定；官方重排导致无法稳定对应时保留旧路径并人工确认。

### 2.4 PolicyReference

章程规则或资格风险提醒指向政策条款的关系。V1 首先用于资格风险提醒。

```text
policy_reference_id
owner_type
owner_id
policy_identity_id
policy_revision_id
policy_clause_id
clause_path
match_method
review_status
reviewed_by
reviewed_at
revision_sha256
clause_sha256
```

`match_method`：

- `DETERMINISTIC_ALIAS`
- `MANUAL`

模型可以提出政策名称、文号或条款候选，但不能直接写入已确认的 `PolicyReference`。

## 3. 受控资产

完整政策正文和条款索引存放在仓库的受控 JSON 资产中。建议路径：

```text
data/policies/national-physical-exam-guidance-2003.json
```

资产至少包含：

```json
{
  "policy_key": "national_physical_exam_guidance_2003",
  "title": "普通高等学校招生体检工作指导意见",
  "document_number": "教学〔2003〕3号",
  "issuers": ["教育部", "卫生部", "中国残疾人联合会"],
  "jurisdiction": "全国",
  "official_url": "http://www.moe.gov.cn/...",
  "user_facing_url": "https://yz.chsi.com.cn/...",
  "backup_url": "https://www.sceea.cn/...",
  "full_text": "...",
  "clauses": []
}
```

显式 seed 脚本负责：

1. 校验 JSON schema；
2. 校验正文和每个条款的非空文本、位置和哈希；
3. 校验条款父子关系无环；
4. 幂等创建共享政策身份、不可变修订版和条款索引；
5. 不自动激活未审核修订版。

应用启动时不得抓取官网或写入政策数据。

## 4. 匹配、审核与发布

### 4.1 匹配

- 系统维护政策标题和文号别名，例如“指导意见”“普通高等学校招生体检工作指导意见”“教学〔2003〕3号”。
- 对“第一条”“第三条第5项”等引用做确定性条款路径解析。
- 模型可以输出外部政策引用候选，但服务端必须用别名、文号、条款路径和正文证据重新匹配。
- 匹配不到、匹配到多个条款或跨修订版无法对应时，不生成有效引用。

### 4.2 审核

- 规则审核页的资格提醒卡片增加只读“政策依据”区。
- 已匹配时展示政策名称、文号、条款路径和原文预览。
- 审核员确认整条提醒时，同时确认其政策条款引用。
- 明确引用外部政策但没有有效引用时，该提醒不能确认；页面提示补充政策资料，规则审核员不直接编辑政策正文。
- 政策文件维护由 `DATA_GOVERNANCE` 通过受控资产和显式脚本完成，不新增管理页面。

### 4.3 发布

- 新 release 固定当前激活修订版、正文哈希、条款路径和条款哈希。
- 章程规则集审批快照、执行快照和正式报告证据包都包含政策引用身份。
- 政策修订变化后旧 release 不变；新 release 必须重新审核引用。
- 国家政策自身适用域与产品支持域分开。全国政策不会扩大 V1 省份、年份、批次或招生类型范围。

## 5. 页面与报告交互

### 5.1 规则审核页

在现有资格风险提醒卡片中展示：

```text
政策依据
《普通高等学校招生体检工作指导意见》
教学〔2003〕3号 · 第一条
[查看政策条款]
```

展开后显示当前条款原文和例外情形。没有有效引用时：

```text
该提醒引用了外部政策，但尚未关联到已审核条款。
完成政策资料补充后才能确认这条提醒。
```

不新增“政策资料”菜单或完整政策管理页面。

### 5.2 正式报告

- 全校提醒仍在报告级“填报提醒”区域展示一次。
- 卡片先展示学校自己的提醒，例如“所有专业请谨慎填报”。
- 提供“查看六大类疾病范围”就地展开政策条款。
- 展开内容显示国家政策背景、六类疾病和例外情形。
- 提供“查看官方全文”链接，优先直接打开 `official_url` 指向的权威来源页；受控官方
  来源允许使用 HTTP，不能为了 HTTPS 自动切换到转载站。仅在 `official_url` 缺失时，
  才回退到 `user_facing_url` 的 HTTPS 页面，最后再使用 `backup_url`。
- 不将国家政策原文直接表述为系统资格结论。

推荐文案层级：

```text
学校提醒：考生患有《指导意见》第一条列出的六大类疾病，所有专业请谨慎填报。
政策背景：《普通高等学校招生体检工作指导意见》第一条
系统说明：该提醒不表示系统已判定你不符合资格，最终以体检结论和学校审核为准。
```

### 5.3 专业推荐列表

- 不为全校提醒给每个专业组或专业行重复添加标签。
- 不为全校提醒新增额外横幅。
- 用户通过报告导航或“填报提醒”区域查看。

### 5.4 志愿草稿和 PDF

- 志愿草稿顶部展示一次简短全校提醒和查看入口。
- PDF 包含一次提醒摘要及政策依据。
- 不按拟填专业数量重复。

## 6. 链接失效与异常

- 教育部主站 HTTP 链接既是权威身份，也是“查看官方全文”的首选入口；学信网 HTTPS 链接
  仅在权威主链接缺失时作为访问副本；省级考试院 HTTPS 页面作为最后备份。
- 主链接失效但备用链接可用时，用户打开可用链接，管理端元数据记录异常。
- 所有官方链接暂时不可访问时，已发布报告继续显示审核正文快照，并标注“官方链接暂时不可访问，内容基于某日审核快照”。
- 新发布遇到所有链接失效或正文无法核验时进入人工重新核验，不能自动替换为搜索结果中的其他页面。
- URL 可访问不代表内容仍然有效；正文哈希和人工核验结果优先。

## 7. 验收场景

1. 两份章程引用同一政策文件时只使用一个共享政策身份和一份激活修订版。
2. 一份章程引用第一条，另一份引用第三条第5项时，两者都能解析到同一修订版内的准确条款。
3. 政策正文或条款变化后生成新修订版，旧 release 和旧报告保持不变。
4. 明确引用外部政策但无可审核条款时，提醒审核被阻断。
5. 政策引用不会产生 `RuleVersion`、资格三态、专业过滤或推荐重排。
6. 正式报告、草稿和 PDF 各展示一次；专业推荐列表和专业行不重复提示。
7. 所有官方链接失效时，已发布报告仍能展示快照和新发布阻断提示。
8. 政策维护不出现页面化正文编辑或启动时自动抓取。
