-- ADR-0033 补充：人工审核修订必须形成新候选版本，不原地覆盖模型候选。

CREATE TABLE rule_extraction_candidate_revision (
    candidate_id            UUID PRIMARY KEY
                            REFERENCES rule_extraction_candidate(candidate_id)
                            ON DELETE CASCADE,
    supersedes_candidate_id UUID NOT NULL UNIQUE
                            REFERENCES rule_extraction_candidate(candidate_id)
                            ON DELETE CASCADE,
    revision_reason         TEXT NOT NULL
                            CHECK (btrim(revision_reason) <> ''),
    revised_by              TEXT NOT NULL
                            CHECK (btrim(revised_by) <> ''),
    idempotency_key         TEXT NOT NULL UNIQUE
                            CHECK (btrim(idempotency_key) <> ''),
    created_at              TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CHECK (candidate_id <> supersedes_candidate_id)
);

CREATE INDEX idx_rule_candidate_revision_supersedes
    ON rule_extraction_candidate_revision(supersedes_candidate_id, created_at DESC);

COMMENT ON TABLE rule_extraction_candidate_revision IS
    '审核员创建的候选修订版本；旧候选保留并标记拒绝，新候选进入下一轮审核计划';
