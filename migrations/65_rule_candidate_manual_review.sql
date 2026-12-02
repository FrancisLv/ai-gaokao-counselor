-- 显式标记必须人工处理的规则候选，避免审计发现被普通信息项吞掉。

ALTER TABLE rule_extraction_candidate
    ADD COLUMN IF NOT EXISTS requires_manual_review BOOLEAN NOT NULL DEFAULT FALSE;

UPDATE rule_extraction_candidate
SET requires_manual_review = TRUE
WHERE compile_reason LIKE 'OMISSION_AUDIT_%'
   OR compile_reason LIKE 'HARD_REQUIREMENT_UNMAPPED:%';

CREATE INDEX IF NOT EXISTS idx_rule_extraction_candidate_manual_review
    ON rule_extraction_candidate(batch_id, requires_manual_review)
    WHERE requires_manual_review;
