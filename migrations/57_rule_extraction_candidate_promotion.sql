-- 记录已审核抽取候选到 RuleVersion DRAFT 的幂等映射。

ALTER TABLE rule_extraction_candidate
    ADD COLUMN IF NOT EXISTS promoted_rule_id TEXT,
    ADD COLUMN IF NOT EXISTS promoted_rule_version INTEGER;

ALTER TABLE rule_extraction_candidate
    ADD CONSTRAINT rule_extraction_candidate_promotion_consistent
    CHECK (
        (promoted_rule_id IS NULL AND promoted_rule_version IS NULL)
        OR (
            promoted_rule_id IS NOT NULL
            AND btrim(promoted_rule_id) <> ''
            AND promoted_rule_version > 0
        )
    );
