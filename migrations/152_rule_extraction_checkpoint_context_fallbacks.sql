ALTER TABLE rule_extraction_batch_checkpoint
    ADD COLUMN clause_context_fallbacks JSONB NOT NULL
        DEFAULT '[]'::jsonb
        CHECK (jsonb_typeof(clause_context_fallbacks) = 'array');

COMMENT ON COLUMN
    rule_extraction_batch_checkpoint.clause_context_fallbacks IS
    '完整条款上下文超长降级记录：父级/片段/成员映射、完整度元数据与失败原因';
