-- Skill v3：收紧连续限制条款的前项专业继承条件。

UPDATE rule_extraction_skill_version
SET status = 'SUPERSEDED'
WHERE skill_version_id = 'rule_skill_000000000000000000000002'
  AND status = 'PUBLISHED';

WITH base AS (
    SELECT content
    FROM rule_extraction_skill_version
    WHERE skill_version_id = 'rule_skill_000000000000000000000002'
),
next_skill AS (
    SELECT
        replace(
            replace(
                content,
                '# 招生资格规则抽取 Skill v1',
                '# 招生资格规则抽取 Skill v3'
            ),
            '7. 连续编号的限制条款如果使用“除同前述”“除上述”等表述，后续规则必须继承其明确引用的前置条款专业范围；证据展示应包含前置项和当前项，但不得包含后续未引用的项目。',
            E'7. 连续编号的专业限制条款中，如果当前项明确写有“除同前项所列专业外，还包括……”“除上述几类专业外，还包括……”等纳入前项专业范围的表述，当前规则的受限专业集合必须由被明确引用的前置项专业集合与当前项新增专业集合合并。\n只继承当前项明确引用的前置项，不继承未被引用的其他前项，也不包含后续项。\n示例：第 2 项引用第 1 项时，第 2 条规则包含第 1、2 项的专业范围；第 3 项引用第 1、2 项时，第 3 条规则包含第 1、2、3 项的专业范围。\n证据展示必须包含被继承项和当前项，用来说明专业范围合并依据。'
        ) AS content
    FROM base
)
INSERT INTO rule_extraction_skill_version (
    skill_version_id, parent_skill_version_id, status,
    content, content_sha256, created_by, published_by, published_at
)
SELECT
    'rule_skill_000000000000000000000003',
    'rule_skill_000000000000000000000002',
    'PUBLISHED',
    content,
    encode(sha256(convert_to(content, 'UTF8')), 'hex'),
    'system',
    'system',
    clock_timestamp()
FROM next_skill;

COMMENT ON TABLE rule_extraction_skill_version IS
    '版本化规则抽取 Skill；仅当前项明确纳入被引用前项专业范围时继承前置专业集合';
