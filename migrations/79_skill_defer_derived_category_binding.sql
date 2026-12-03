-- Skill v4：派生科类差异延后到省份计划绑定，原文显式科类仍属于规则语义。

UPDATE rule_extraction_skill_version
SET status = 'SUPERSEDED'
WHERE skill_version_id = 'rule_skill_000000000000000000000003'
  AND status = 'PUBLISHED';

WITH base AS (
    SELECT content
    FROM rule_extraction_skill_version
    WHERE skill_version_id = 'rule_skill_000000000000000000000003'
),
next_skill AS (
    SELECT
        replace(
            content,
            '# 招生资格规则抽取 Skill v3',
            '# 招生资格规则抽取 Skill v4'
        ) || E'\n8. 抽取阶段不得仅因招生计划分别出现在物理类、历史类或不同专业组中，就把同一学校级规则拆成多份；专业代码、专业组和绑定科类属于省份招生计划绑定阶段。只有原文明确限定物理类、历史类、选考科目或其他适用条件时，才把该科类条件作为规则语义保留。' AS content
    FROM base
)
INSERT INTO rule_extraction_skill_version (
    skill_version_id, parent_skill_version_id, status,
    content, content_sha256, created_by, published_by, published_at
)
SELECT
    'rule_skill_000000000000000000000004',
    'rule_skill_000000000000000000000003',
    'PUBLISHED',
    content,
    encode(sha256(convert_to(content, 'UTF8')), 'hex'),
    'system',
    'system',
    clock_timestamp()
FROM next_skill;

COMMENT ON TABLE rule_extraction_skill_version IS
    '版本化规则抽取 Skill；学校级规则先抽取语义，派生科类和专业代码在省份绑定阶段生成';
