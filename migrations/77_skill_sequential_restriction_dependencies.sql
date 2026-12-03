-- Skill v2：连续限制条款中的显式前项专业范围继承。

UPDATE rule_extraction_skill_version
SET status = 'SUPERSEDED'
WHERE skill_version_id = 'rule_skill_000000000000000000000001'
  AND status = 'PUBLISHED';

WITH base AS (
    SELECT content
    FROM rule_extraction_skill_version
    WHERE skill_version_id = 'rule_skill_000000000000000000000001'
),
next_skill AS (
    SELECT
        content || E'\n7. 连续编号的限制条款如果使用“除同前述”“除上述”等表述，后续规则必须继承其明确引用的前置条款专业范围；证据展示应包含前置项和当前项，但不得包含后续未引用的项目。' AS content
    FROM base
)
INSERT INTO rule_extraction_skill_version (
    skill_version_id, parent_skill_version_id, status,
    content, content_sha256, created_by, published_by, published_at
)
SELECT
    'rule_skill_000000000000000000000002',
    'rule_skill_000000000000000000000001',
    'PUBLISHED',
    content,
    encode(sha256(convert_to(content, 'UTF8')), 'hex'),
    'system',
    'system',
    clock_timestamp()
FROM next_skill;

COMMENT ON TABLE rule_extraction_skill_version IS
    '版本化规则抽取 Skill；生产任务只能绑定 PUBLISHED 版本，连续限制条款按显式前项继承专业范围';
