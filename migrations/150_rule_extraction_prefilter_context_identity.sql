ALTER TABLE rule_extraction_prefilter_observation
    ADD COLUMN clause_context_id TEXT NOT NULL DEFAULT '',
    ADD COLUMN clause_context_grouping_version TEXT NOT NULL DEFAULT '',
    ADD COLUMN clause_context_text_sha256 CHAR(64)
        CHECK (
            clause_context_text_sha256 IS NULL
            OR clause_context_text_sha256 ~ '^[0-9a-f]{64}$'
        );

CREATE INDEX idx_rule_extraction_prefilter_observation_context
    ON rule_extraction_prefilter_observation(
        batch_id,
        clause_context_id
    )
    WHERE clause_context_id <> '';

COMMENT ON COLUMN
    rule_extraction_prefilter_observation.clause_context_id IS
    '完整条款上下文身份；逐来源单元预筛（source-unit-v4）为空。';

COMMENT ON COLUMN
    rule_extraction_prefilter_observation.clause_context_grouping_version IS
    '完整条款上下文分组版本；逐来源单元预筛为空。';

COMMENT ON COLUMN
    rule_extraction_prefilter_observation.clause_context_text_sha256 IS
    '完整条款上下文原文哈希；用于核验观察依据，逐来源单元预筛为空。';
