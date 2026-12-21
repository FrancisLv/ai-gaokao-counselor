# 全局健康前置门禁上线前步骤

本步骤覆盖 Ticket #102 的独立全局健康前置条款、Ticket #103 的个性化推荐前确认门禁、
Ticket #104 的条款组政策引用继承、学校自定义范围复核和共享政策依赖失效，以及
Ticket #105 的主体状态纠正与历史个性化内容隐藏/恢复。

## 1. 执行数据库迁移

按顺序执行尚未应用的结构迁移：

```text
migrations/143_global_health_prerequisite.sql
migrations/144_global_health_prerequisite_gate.sql
migrations/145_global_health_prerequisite_review.sql
migrations/146_global_health_prerequisite_state_correction.sql
```

`143` 新增全局健康前置条款、来源关联和证据表；`144` 新增主体级粗粒度健康状态表、
`BLOCKED` 运行终态和 `GLOBAL_HEALTH_PREREQUISITE` interrupt 类型；`145` 增加条款组
匹配方式、全国基线/学校自定义作用域、人工复核说明和不可变复核事件表，并把既有
`VERIFIED` 记录回填为 `NATIONAL_BASELINE`；`146` 增加不含具体答案的主体健康状态
纠正/清除幂等记录表。

不要修改已执行的历史迁移，也不要跳过 `143`、`144`、`145` 直接执行 `146`。

## 2. 导入并激活国家体检政策基线

门禁只读取已审核且当前 `ACTIVE` 的共享政策，不允许在政策缺失时跳过门禁。

```bash
PYTHONPATH=scripts python3 scripts/seed_shared_policy_asset.py \
  --dsn "<database-dsn-redacted>" \
  --asset data/policies/national-physical-exam-guidance-2003.json \
  --activate \
  --reviewed-by "<reviewed-by>"
```

命令应输出：

```text
policy_identity_id = national_physical_exam_guidance_2003
activated = true
```

## 3. 核验政策数据

```sql
SELECT policy_identity_id, id, revision_label, review_status,
       reviewed_by, content_sha256
FROM policy_doc
WHERE policy_identity_id = 'national_physical_exam_guidance_2003'
  AND review_status = 'ACTIVE';

SELECT clause_path, content_sha256
FROM shared_policy_clause
WHERE policy_revision_id = (
    SELECT id
    FROM policy_doc
    WHERE policy_identity_id = 'national_physical_exam_guidance_2003'
      AND review_status = 'ACTIVE'
)
  AND (clause_path = 'article-1' OR clause_path LIKE 'article-1/%')
ORDER BY ordinal;
```

必须恰好有一条 `ACTIVE` 修订版；第一条及其严重疾病和结核例外条款必须完整，且条款
正文与 `content_sha256` 一致。条件不满足时，个性化推荐会以
`GLOBAL_HEALTH_POLICY_UNAVAILABLE` 失败关闭，这是预期保护行为。

## 4. 部署服务

部署顺序：

1. 执行迁移和共享政策导入；
2. 部署 `svc-orchestrator` 与 `svc-gateway`；
3. 部署前端静态资源。

`POLICY_QA`、招生计划查询、学校信息和章程查看不读取健康前置状态；不需要为了这些
非个性化功能修改数据库或发布新规则集。

## 5. 上线后验收

1. 使用一个尚未确认健康前置的普通考生账号进入个性化推荐，确认在基础画像确认后、
   算法调用前出现独立的“健康前置确认”步骤。
2. 确认页面包含边界说明、“没有 / 有 / 不确定”、官方政策标题、文号、条款范围、
   例外说明和教育部原文链接，且不要求填写病名、诊断、病历或治疗信息。
3. 选择“没有”后继续生成方案；同一账号再次生成时不重复询问。
4. 选择“有”“不确定”或关闭问题后，run 进入 `BLOCKED`，原因为
   `GLOBAL_HEALTH_PREREQUISITE_STOPPED`，结果中没有学校、专业、概率、排序或报告。
5. 停止状态下再次发起个性化推荐，直接失败关闭且不出现新的健康问题。
6. 停止状态下发起 `POLICY_QA`、查看招生计划和学校信息仍可正常执行。
7. 将国家政策修订版置为非 `ACTIVE` 后，新个性化推荐应失败并返回
   `GLOBAL_HEALTH_POLICY_UNAVAILABLE`。
8. 在规则审核页打开包含“参照《普通高等学校招生体检工作指导意见》执行”前置句和后续
   严重疾病清单的章程，确认清单合并为一个全局健康前置条款，并展示全部来源单元证据。
9. 确认学校改写、例外不一致或增加基线外疾病时显示为学校级待复核；审核员填写说明后
   可“按学校范围通过”或“标记错误”，结论写入不可变复核事件。
10. 切换共享政策 `ACTIVE` 修订版后，旧规则批次的相关全局健康前置条款显示依赖失效，
    新规则集发布被阻断，而既有已发布报告内容保持不变。
11. 在账户设置中确认当前健康前置状态和官方依据；选择“纠正为没有”后，后续个性化
    推荐不再被门禁阻断，同一次纠正请求重试保持幂等。
12. 从“没有”改为“有 / 不确定”后，再次发起个性化推荐应进入
    `GLOBAL_HEALTH_PREREQUISITE_STOPPED`；已有报告 URL、会话解释和“我的志愿表”
    只显示受控阻断页，不返回学校、专业、概率、排序或其他个性化内容。
13. 上述阻断期间，数据库中的 `run_result`、正式报告、志愿表草稿和审计记录必须保持
    不变；纠正回“没有”后无需重算即可恢复原内容。
14. “清除确认状态”应使账户恢复为“尚未确认”；下一次个性化推荐重新显示健康前置
    问题，且数据库中不保存“有”或“不确定”的具体选择。
