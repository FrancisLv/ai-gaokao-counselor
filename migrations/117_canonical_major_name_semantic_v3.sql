-- semantic-rules-v3 使用专业名称规范形式合并 LLM 与确定性名称变体。

ALTER TABLE rule_extraction_semantic_rule
    DROP CONSTRAINT rule_extraction_semantic_rule_semantic_identity_version_check,
    ADD CONSTRAINT rule_extraction_semantic_rule_semantic_identity_version_check
        CHECK (semantic_identity_version IN (
            'semantic-rules-v1',
            'semantic-rules-v2',
            'semantic-rules-v3'
        ));

COMMENT ON COLUMN rule_extraction_semantic_rule.semantic_identity_version IS
    '语义身份契约版本；v3 使用专业名称规范形式合并来源名称变体';
