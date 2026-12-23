ALTER TABLE charter_rule_extraction_rollout_policy
    ADD COLUMN clause_context_max_input_chars INTEGER NOT NULL
        DEFAULT 12000
        CHECK (clause_context_max_input_chars > 0);

COMMENT ON COLUMN
    charter_rule_extraction_rollout_policy.clause_context_max_input_chars IS
    '完整条款上下文单次模型请求的版本化字符硬上限；超过时仅按来源单元确定性降级拆分。';
