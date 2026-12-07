-- #57：按规范化语义、完整专业范围、学校/年份和证据组合并规则来源。

CREATE TABLE rule_extraction_semantic_rule (
    batch_id                    UUID NOT NULL
                                REFERENCES rule_extraction_batch(batch_id)
                                ON DELETE CASCADE,
    semantic_rule_id            TEXT NOT NULL
                                CHECK (
                                    semantic_rule_id
                                    ~ '^rsr_[0-9a-f]{24}$'
                                ),
    doc_id                      TEXT NOT NULL
                                CHECK (btrim(doc_id) <> ''),
    semantic_identity_sha256    CHAR(64) NOT NULL
                                CHECK (
                                    semantic_identity_sha256
                                    ~ '^[0-9a-f]{64}$'
                                ),
    canonical_expression        JSONB NOT NULL
                                CHECK (
                                    jsonb_typeof(canonical_expression)
                                    = 'object'
                                ),
    canonical_major_scope       JSONB NOT NULL
                                CHECK (
                                    jsonb_typeof(canonical_major_scope)
                                    = 'object'
                                ),
    evidence_group              TEXT[] NOT NULL
                                CHECK (cardinality(evidence_group) > 0),
    evidence_group_sha256       CHAR(64) NOT NULL
                                CHECK (
                                    evidence_group_sha256
                                    ~ '^[0-9a-f]{64}$'
                                ),
    university_id               BIGINT NOT NULL,
    application_year            INTEGER NOT NULL
                                CHECK (application_year > 0),
    rule_type                   TEXT NOT NULL
                                CHECK (btrim(rule_type) <> ''),
    representative_candidate_id UUID NOT NULL,
    representative_rule_template_id TEXT NOT NULL
                                CHECK (
                                    btrim(representative_rule_template_id)
                                    <> ''
                                ),
    source_priority             INTEGER NOT NULL
                                CHECK (source_priority BETWEEN 0 AND 2),
    merged_candidate_count      INTEGER NOT NULL
                                CHECK (merged_candidate_count > 0),
    merged_evidence_count       INTEGER NOT NULL
                                CHECK (merged_evidence_count > 0),
    status                      TEXT NOT NULL DEFAULT 'CURRENT'
                                CHECK (status = 'CURRENT'),
    created_at                  TIMESTAMPTZ NOT NULL
                                DEFAULT clock_timestamp(),
    PRIMARY KEY (batch_id, semantic_rule_id),
    UNIQUE (batch_id, doc_id, semantic_identity_sha256),
    UNIQUE (batch_id, doc_id, representative_candidate_id),
    FOREIGN KEY (representative_candidate_id)
        REFERENCES rule_extraction_candidate(candidate_id)
        ON DELETE CASCADE
);

CREATE INDEX idx_rule_extraction_semantic_rule_representative
    ON rule_extraction_semantic_rule(
        batch_id, doc_id, representative_candidate_id
    );

CREATE TABLE rule_extraction_semantic_member (
    batch_id            UUID NOT NULL,
    semantic_rule_id    TEXT NOT NULL,
    candidate_id        UUID NOT NULL,
    source_priority     INTEGER NOT NULL
                        CHECK (source_priority BETWEEN 0 AND 2),
    ordinal             INTEGER NOT NULL CHECK (ordinal >= 0),
    created_at          TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (batch_id, semantic_rule_id, candidate_id),
    UNIQUE (batch_id, candidate_id),
    FOREIGN KEY (batch_id, semantic_rule_id)
        REFERENCES rule_extraction_semantic_rule(
            batch_id, semantic_rule_id
        )
        ON DELETE CASCADE,
    FOREIGN KEY (candidate_id)
        REFERENCES rule_extraction_candidate(candidate_id)
        ON DELETE CASCADE
);

CREATE INDEX idx_rule_extraction_semantic_member_candidate
    ON rule_extraction_semantic_member(batch_id, candidate_id);

CREATE FUNCTION reject_rule_semantic_group_change()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'rule semantic group is immutable'
        USING ERRCODE = '23514';
END
$$;

CREATE TRIGGER trg_rule_semantic_group_immutable
BEFORE UPDATE ON rule_extraction_semantic_rule
FOR EACH ROW EXECUTE FUNCTION reject_rule_semantic_group_change();

COMMENT ON TABLE rule_extraction_semantic_rule IS
    '同校同年、规范表达式、完整专业范围和规则证据组一致的当前审核代表';
COMMENT ON TABLE rule_extraction_semantic_member IS
    '语义规则组成员；成员候选及其精确证据保持不可变并可追溯';
