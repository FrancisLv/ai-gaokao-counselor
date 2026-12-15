-- Skill v6 草稿：精确区分色弱、色盲和颜色识别能力，避免范围继承污染条件字段。

WITH base AS (
    SELECT content
    FROM rule_extraction_skill_version
    WHERE skill_version_id = 'rule_skill_000000000000000000000005'
      AND status = 'PUBLISHED'
),
next_skill AS (
    SELECT
        replace(
            content,
            '# 招生资格规则抽取 Skill v5',
            '# 招生资格规则抽取 Skill v6'
        ) || E'\n10. 体检视觉条件必须按当前项原文的 CONDITION 证据精确区分：色弱或轻度色觉异常对应 physical_exam.color_vision = COLOR_WEAK；色盲或色觉异常II度对应 physical_exam.color_vision = COLOR_BLIND；不能准确识别红、黄、绿、蓝、紫等颜色的导线、按键、信号灯、几何图形，或不能在显示器上识别数码、字母，对应 physical_exam.color_discrimination = IMPAIRED。范围句中的“除轻度色觉异常、色觉异常II度两类列出专业外”“除上述几项外”等只用于 MAJOR_SCOPE 继承，不得反推或改写当前项的 CONDITION；requirement 的字段和值必须由当前项 CONDITION 证据直接证明。' AS content
    FROM base
)
INSERT INTO rule_extraction_skill_version (
    skill_version_id, parent_skill_version_id, status,
    content, content_sha256, created_by
)
SELECT
    'rule_skill_000000000000000000000006',
    'rule_skill_000000000000000000000005',
    'DRAFT',
    content,
    encode(sha256(convert_to(content, 'UTF8')), 'hex'),
    'system'
FROM next_skill
ON CONFLICT (skill_version_id) DO NOTHING;

COMMENT ON TABLE rule_extraction_skill_version IS
    '版本化规则抽取 Skill；v6 草稿精确区分色弱、色盲和颜色识别能力，发布前不得覆盖 v5。';
