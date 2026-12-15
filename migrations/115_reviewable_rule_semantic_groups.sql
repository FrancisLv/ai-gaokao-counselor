-- semantic-rules-v2：待人工处理的硬规则仍按学校级来源语义归组。
-- 执行模板可能尚不存在；科类、计划代码和缺失专业由范围编译单独记录。

ALTER TABLE rule_extraction_semantic_rule
    ADD COLUMN semantic_identity_version TEXT NOT NULL
        DEFAULT 'semantic-rules-v1'
        CHECK (semantic_identity_version IN (
            'semantic-rules-v1',
            'semantic-rules-v2'
        ));

ALTER TABLE rule_extraction_semantic_rule
    DROP CONSTRAINT IF EXISTS
        rule_extraction_semantic_rul_representative_rule_template_check;

ALTER TABLE rule_extraction_semantic_rule
    ALTER COLUMN representative_rule_template_id DROP NOT NULL;

COMMENT ON COLUMN rule_extraction_semantic_rule.semantic_identity_version IS
    '语义身份契约版本；v1 使用完整编译范围，v2 使用学校级来源范围并将科类计划作为执行投影';

COMMENT ON COLUMN rule_extraction_semantic_rule.representative_rule_template_id IS
    '代表规则的执行模板；待人工处理且尚无唯一模板时为空';
