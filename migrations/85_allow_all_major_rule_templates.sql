-- 空 major_selectors 表示规则适用于目标范围内全部招生专业。

ALTER TABLE rule_template
    DROP CONSTRAINT IF EXISTS rule_template_major_selectors_check;
ALTER TABLE rule_template
    ADD CONSTRAINT rule_template_major_selectors_check
    CHECK (
        array_position(major_selectors, '') IS NULL
        AND array_position(major_selectors, NULL) IS NULL
    );

COMMENT ON COLUMN rule_template.major_selectors IS
    '专业名称语义选择器；空数组表示目标省份范围内全部招生专业';
