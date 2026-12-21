-- 全局健康前置条款：独立于 RuleVersion、资格风险提醒和人工排除。

ALTER TABLE rule_source_unit_disposition
    DROP CONSTRAINT rule_source_unit_disposition_disposition_check;
ALTER TABLE rule_source_unit_disposition
    ADD CONSTRAINT rule_source_unit_disposition_disposition_check
    CHECK (disposition IN (
        'RULE',
        'ADVISORY',
        'NOT_RELEVANT',
        'OUT_OF_V1_SCOPE',
        'UNSUPPORTED',
        'NO_RULE_EXPLAINED',
        'MANUAL_EXCLUSION',
        'GLOBAL_HEALTH_PREREQUISITE'
    ));

ALTER TABLE rule_source_unit_disposition_revision
    DROP CONSTRAINT rule_source_unit_disposition_revision_disposition_check;
ALTER TABLE rule_source_unit_disposition_revision
    ADD CONSTRAINT rule_source_unit_disposition_revision_disposition_check
    CHECK (disposition IN (
        'RULE',
        'ADVISORY',
        'NOT_RELEVANT',
        'OUT_OF_V1_SCOPE',
        'UNSUPPORTED',
        'NO_RULE_EXPLAINED',
        'MANUAL_EXCLUSION',
        'GLOBAL_HEALTH_PREREQUISITE'
    ));

ALTER TABLE rule_extraction_coverage
    ADD COLUMN global_health_prerequisite_units INTEGER NOT NULL DEFAULT 0
        CHECK (global_health_prerequisite_units >= 0);
ALTER TABLE rule_extraction_coverage
    DROP CONSTRAINT rule_extraction_coverage_check3;
ALTER TABLE rule_extraction_coverage
    ADD CONSTRAINT rule_extraction_coverage_check3
    CHECK (
        rule_units + advisory_units + not_relevant_units +
        out_of_v1_scope_units + unsupported_units +
        no_rule_explained_units + manual_exclusion_units +
        global_health_prerequisite_units = disposed_units
    );

CREATE TABLE global_health_prerequisite (
    prerequisite_id        UUID PRIMARY KEY,
    batch_id               UUID NOT NULL
                           REFERENCES rule_extraction_batch(batch_id)
                           ON DELETE CASCADE,
    doc_id                 TEXT NOT NULL CHECK (btrim(doc_id) <> ''),
    revision_id            UUID NOT NULL
                           REFERENCES charter_revision(revision_id)
                           ON DELETE RESTRICT,
    prerequisite_key       TEXT NOT NULL
                           CHECK (prerequisite_key ~ '^ghp_[0-9a-f]{24}$'),
    source_text            TEXT NOT NULL CHECK (btrim(source_text) <> ''),
    source_text_sha256     CHAR(64) NOT NULL
                           CHECK (source_text_sha256 ~ '^[0-9a-f]{64}$'),
    policy_identity_id     TEXT
                           REFERENCES shared_policy_document(policy_identity_id)
                           ON DELETE RESTRICT,
    policy_revision_id     TEXT
                           REFERENCES policy_doc(id)
                           ON DELETE RESTRICT,
    policy_clause_id       TEXT
                           REFERENCES shared_policy_clause(policy_clause_id)
                           ON DELETE RESTRICT,
    revision_sha256        CHAR(64)
                           CHECK (
                               revision_sha256 IS NULL
                               OR revision_sha256 ~ '^[0-9a-f]{64}$'
                           ),
    clause_sha256          CHAR(64)
                           CHECK (
                               clause_sha256 IS NULL
                               OR clause_sha256 ~ '^[0-9a-f]{64}$'
                           ),
    match_method           TEXT NOT NULL
                           CHECK (match_method IN (
                               'DETERMINISTIC_EXACT_CLAUSE_TEXT',
                               'UNRESOLVED'
                           )),
    match_error_code       TEXT NOT NULL DEFAULT '',
    match_error_message    TEXT NOT NULL DEFAULT '',
    review_status          TEXT NOT NULL
                           CHECK (review_status IN (
                               'PENDING_REVIEW',
                               'VERIFIED',
                               'REJECTED'
                           )),
    reviewed_by            TEXT NOT NULL DEFAULT '',
    reviewed_at            TIMESTAMPTZ,
    created_at             TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (batch_id, prerequisite_key),
    CHECK (
        (
            policy_identity_id IS NULL
            AND policy_revision_id IS NULL
            AND policy_clause_id IS NULL
            AND revision_sha256 IS NULL
            AND clause_sha256 IS NULL
        )
        OR
        (
            policy_identity_id IS NOT NULL
            AND policy_revision_id IS NOT NULL
            AND policy_clause_id IS NOT NULL
            AND revision_sha256 IS NOT NULL
            AND clause_sha256 IS NOT NULL
        )
    ),
    CHECK (
        review_status <> 'VERIFIED'
        OR (
            policy_identity_id IS NOT NULL
            AND match_method = 'DETERMINISTIC_EXACT_CLAUSE_TEXT'
        )
    ),
    CHECK (
        (
            review_status = 'PENDING_REVIEW'
            AND btrim(reviewed_by) = ''
            AND reviewed_at IS NULL
        )
        OR
        (
            review_status IN ('VERIFIED', 'REJECTED')
            AND btrim(reviewed_by) <> ''
            AND reviewed_at IS NOT NULL
        )
    )
);

CREATE INDEX idx_global_health_prerequisite_batch_doc
    ON global_health_prerequisite(batch_id, doc_id, review_status);

CREATE TABLE global_health_prerequisite_source_unit (
    batch_id          UUID NOT NULL,
    prerequisite_id   UUID NOT NULL
                      REFERENCES global_health_prerequisite(prerequisite_id)
                      ON DELETE CASCADE,
    unit_id           TEXT NOT NULL,
    PRIMARY KEY (batch_id, prerequisite_id, unit_id),
    FOREIGN KEY (batch_id, unit_id)
        REFERENCES rule_source_unit(batch_id, unit_id)
        ON DELETE CASCADE
);

CREATE INDEX idx_global_health_prerequisite_source_unit_unit
    ON global_health_prerequisite_source_unit(batch_id, unit_id);

CREATE TABLE global_health_prerequisite_evidence (
    batch_id               UUID NOT NULL,
    prerequisite_id        UUID NOT NULL
                           REFERENCES global_health_prerequisite(prerequisite_id)
                           ON DELETE CASCADE,
    ordinal                INTEGER NOT NULL CHECK (ordinal >= 0),
    source_unit_id         TEXT NOT NULL,
    quote                  TEXT NOT NULL CHECK (btrim(quote) <> ''),
    start_offset           INTEGER NOT NULL CHECK (start_offset >= 0),
    end_offset             INTEGER NOT NULL,
    quote_sha256           CHAR(64) NOT NULL
                           CHECK (quote_sha256 ~ '^[0-9a-f]{64}$'),
    source_unit_sha256     CHAR(64) NOT NULL
                           CHECK (source_unit_sha256 ~ '^[0-9a-f]{64}$'),
    evidence_role          TEXT NOT NULL
                           CHECK (evidence_role IN ('SOURCE_UNIT')),
    PRIMARY KEY (batch_id, prerequisite_id, ordinal),
    FOREIGN KEY (prerequisite_id)
        REFERENCES global_health_prerequisite(prerequisite_id)
        ON DELETE CASCADE,
    FOREIGN KEY (batch_id, source_unit_id)
        REFERENCES rule_source_unit(batch_id, unit_id)
        ON DELETE CASCADE,
    CHECK (end_offset > start_offset)
);

COMMENT ON TABLE global_health_prerequisite IS
    '独立全局健康前置条款：保留学校原文和共享政策引用，不是 RuleVersion。';
COMMENT ON TABLE global_health_prerequisite_source_unit IS
    '全局健康前置条款与来源单元的关联；为后续同组引用继承保留多对多结构。';
COMMENT ON TABLE global_health_prerequisite_evidence IS
    '全局健康前置条款的学校原文证据。';
