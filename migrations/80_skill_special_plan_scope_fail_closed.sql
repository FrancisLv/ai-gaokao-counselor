-- Skill v5：特殊计划专业范围无法绑定时不得退化为全校规则。

UPDATE rule_extraction_skill_version
SET status = 'SUPERSEDED'
WHERE skill_version_id = 'rule_skill_000000000000000000000004'
  AND status = 'PUBLISHED';

WITH base AS (
    SELECT content
    FROM rule_extraction_skill_version
    WHERE skill_version_id = 'rule_skill_000000000000000000000004'
),
next_skill AS (
    SELECT
        replace(
            content,
            '# 招生资格规则抽取 Skill v4',
            '# 招生资格规则抽取 Skill v5'
        ) || E'\n9. 定向就业专业、专项计划或其他特殊计划条款如果不能从当前 release 招生计划中解析出对应专业组或专业代码，不得省略专业限制后生成适用于全校专业的规则；必须输出 UNSUPPORTED 或进入人工复核，并等待省份计划绑定。' AS content
    FROM base
)
INSERT INTO rule_extraction_skill_version (
    skill_version_id, parent_skill_version_id, status,
    content, content_sha256, created_by, published_by, published_at
)
SELECT
    'rule_skill_000000000000000000000005',
    'rule_skill_000000000000000000000004',
    'PUBLISHED',
    content,
    encode(sha256(convert_to(content, 'UTF8')), 'hex'),
    'system',
    'system',
    clock_timestamp()
FROM next_skill;

COMMENT ON TABLE rule_extraction_skill_version IS
    '版本化规则抽取 Skill；特殊计划专业范围无法绑定时必须失败关闭，不得扩大为全校规则';
