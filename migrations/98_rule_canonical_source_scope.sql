-- 学校级规范源范围与省份计划展开分离；计划变化只能缩小执行范围。

ALTER TABLE rule_template
    ADD COLUMN IF NOT EXISTS source_scope_basis TEXT NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS source_major_names TEXT[] NOT NULL
        DEFAULT ARRAY[]::TEXT[],
    ADD COLUMN IF NOT EXISTS excluded_major_selectors TEXT[] NOT NULL
        DEFAULT ARRAY[]::TEXT[],
    ADD COLUMN IF NOT EXISTS all_majors_explicit BOOLEAN NOT NULL
        DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS source_scope_evidence JSONB NOT NULL
        DEFAULT '[]'::JSONB;

ALTER TABLE rule_template
    DROP CONSTRAINT IF EXISTS rule_template_source_scope_basis_check;
ALTER TABLE rule_template
    ADD CONSTRAINT rule_template_source_scope_basis_check
    CHECK (
        source_scope_basis IN (
            '',
            'ALL_MAJORS_EXPLICIT',
            'NAMED_MAJORS',
            'MAJOR_GROUP',
            'SPECIAL_PLAN',
            'UNKNOWN'
        )
    );

ALTER TABLE rule_template
    DROP CONSTRAINT IF EXISTS rule_template_source_scope_array_check;
ALTER TABLE rule_template
    ADD CONSTRAINT rule_template_source_scope_array_check
    CHECK (
        array_position(source_major_names, '') IS NULL
        AND array_position(excluded_major_selectors, '') IS NULL
        AND (
            all_majors_explicit = FALSE
            OR source_scope_basis = 'ALL_MAJORS_EXPLICIT'
        )
    );

ALTER TABLE rule_template
    DROP CONSTRAINT IF EXISTS rule_template_source_scope_evidence_check;
ALTER TABLE rule_template
    ADD CONSTRAINT rule_template_source_scope_evidence_check
    CHECK (jsonb_typeof(source_scope_evidence) = 'array');

COMMENT ON COLUMN rule_template.source_scope_basis IS
    '模板对应的学校级规范源范围依据；不随省份计划改变';
COMMENT ON COLUMN rule_template.source_major_names IS
    '原文明确点名的专业语义集合，不保存某省专业代码';
COMMENT ON COLUMN rule_template.excluded_major_selectors IS
    '原文明确排除的专业/标记选择器；EXCEPTION_MARKER 或 EXCEPTION_MAJOR 前缀';
COMMENT ON COLUMN rule_template.all_majors_explicit IS
    '是否存在明确全部专业证据，而非用空选择器猜测全部专业';
COMMENT ON COLUMN rule_template.source_scope_evidence IS
    '支撑专业范围与例外的原文证据角色和 quote';
