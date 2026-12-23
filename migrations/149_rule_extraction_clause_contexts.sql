ALTER TABLE rule_extraction_batch_checkpoint
    ADD COLUMN clause_contexts JSONB NOT NULL DEFAULT '[]'::jsonb
    CHECK (jsonb_typeof(clause_contexts) = 'array');

COMMENT ON COLUMN rule_extraction_batch_checkpoint.clause_contexts IS
    '完整条款上下文身份、分组版本、成员关系与开放/锁定状态';
