-- Shared official policy identity, clause index, and advisory references.

CREATE TABLE shared_policy_document (
    policy_identity_id   TEXT PRIMARY KEY
                         CHECK (btrim(policy_identity_id) <> ''),
    canonical_title      TEXT NOT NULL
                         CHECK (btrim(canonical_title) <> ''),
    document_number      TEXT NOT NULL
                         CHECK (btrim(document_number) <> ''),
    issuers              TEXT[] NOT NULL
                         CHECK (cardinality(issuers) > 0),
    jurisdiction         TEXT NOT NULL
                         CHECK (btrim(jurisdiction) <> ''),
    aliases              TEXT[] NOT NULL DEFAULT ARRAY[]::TEXT[],
    created_at           TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

ALTER TABLE policy_doc
    ADD COLUMN policy_identity_id TEXT
        REFERENCES shared_policy_document(policy_identity_id)
        ON DELETE RESTRICT,
    ADD COLUMN revision_label TEXT,
    ADD COLUMN document_number TEXT,
    ADD COLUMN issuers TEXT[],
    ADD COLUMN official_url TEXT,
    ADD COLUMN user_facing_url TEXT,
    ADD COLUMN backup_url TEXT,
    ADD COLUMN promulgated_on DATE,
    ADD COLUMN published_on DATE,
    ADD COLUMN full_text TEXT,
    ADD COLUMN review_status TEXT NOT NULL DEFAULT 'PENDING_REVIEW',
    ADD COLUMN reviewed_by TEXT,
    ADD COLUMN reviewed_at TIMESTAMPTZ,
    ADD COLUMN validity_note TEXT NOT NULL DEFAULT '';

ALTER TABLE policy_doc
    ADD CONSTRAINT policy_doc_shared_policy_shape_check
        CHECK (
            policy_identity_id IS NULL
            OR (
                document_number IS NOT NULL
                AND btrim(document_number) <> ''
                AND issuers IS NOT NULL
                AND cardinality(issuers) > 0
                AND official_url IS NOT NULL
                AND btrim(official_url) <> ''
                AND user_facing_url IS NOT NULL
                AND btrim(user_facing_url) <> ''
                AND full_text IS NOT NULL
                AND btrim(full_text) <> ''
                AND content_sha256 IS NOT NULL
                AND content_sha256 ~ '^[0-9a-f]{64}$'
            )
        ),
    ADD CONSTRAINT policy_doc_shared_policy_review_status_check
        CHECK (
            review_status IN (
                'PENDING_REVIEW',
                'ACTIVE',
                'SUPERSEDED',
                'RETIRED'
            )
        ),
    ADD CONSTRAINT policy_doc_shared_policy_review_check
        CHECK (
            review_status = 'PENDING_REVIEW'
            OR (
                reviewed_by IS NOT NULL
                AND btrim(reviewed_by) <> ''
                AND reviewed_at IS NOT NULL
            )
        );

CREATE UNIQUE INDEX idx_policy_doc_one_active_shared_revision
    ON policy_doc(policy_identity_id)
    WHERE policy_identity_id IS NOT NULL
      AND review_status = 'ACTIVE';

CREATE UNIQUE INDEX idx_policy_doc_shared_revision_label
    ON policy_doc(policy_identity_id, revision_label)
    WHERE policy_identity_id IS NOT NULL;

CREATE TABLE shared_policy_clause (
    policy_clause_id    TEXT PRIMARY KEY
                        CHECK (btrim(policy_clause_id) <> ''),
    policy_revision_id  TEXT NOT NULL
                        REFERENCES policy_doc(id)
                        ON DELETE CASCADE,
    parent_clause_id    TEXT
                        REFERENCES shared_policy_clause(policy_clause_id)
                        ON DELETE CASCADE,
    clause_path         TEXT NOT NULL
                        CHECK (btrim(clause_path) <> ''),
    ordinal             INTEGER NOT NULL CHECK (ordinal >= 0),
    heading             TEXT NOT NULL DEFAULT '',
    text                TEXT NOT NULL CHECK (btrim(text) <> ''),
    char_start          INTEGER NOT NULL CHECK (char_start >= 0),
    char_end            INTEGER NOT NULL,
    content_sha256      CHAR(64) NOT NULL
                        CHECK (content_sha256 ~ '^[0-9a-f]{64}$'),
    UNIQUE (policy_revision_id, clause_path),
    CHECK (char_end > char_start)
);

CREATE INDEX idx_shared_policy_clause_revision
    ON shared_policy_clause(policy_revision_id, ordinal);

CREATE TABLE eligibility_advisory_policy_reference (
    policy_reference_id  UUID PRIMARY KEY,
    advisory_id          UUID NOT NULL
                         REFERENCES eligibility_advisory(advisory_id)
                         ON DELETE CASCADE,
    policy_identity_id   TEXT NOT NULL
                         REFERENCES shared_policy_document(policy_identity_id)
                         ON DELETE RESTRICT,
    policy_revision_id   TEXT NOT NULL
                         REFERENCES policy_doc(id)
                         ON DELETE RESTRICT,
    policy_clause_id     TEXT NOT NULL
                         REFERENCES shared_policy_clause(policy_clause_id)
                         ON DELETE RESTRICT,
    match_method         TEXT NOT NULL
                         CHECK (match_method IN (
                             'DETERMINISTIC_ALIAS',
                             'MANUAL'
                         )),
    review_status        TEXT NOT NULL DEFAULT 'PENDING'
                         CHECK (review_status IN (
                             'PENDING',
                             'APPROVED',
                             'REJECTED'
                         )),
    reviewed_by          TEXT,
    reviewed_at          TIMESTAMPTZ,
    revision_sha256      CHAR(64) NOT NULL
                         CHECK (revision_sha256 ~ '^[0-9a-f]{64}$'),
    clause_sha256        CHAR(64) NOT NULL
                         CHECK (clause_sha256 ~ '^[0-9a-f]{64}$'),
    created_at           TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (advisory_id, policy_clause_id),
    CHECK (
        review_status = 'PENDING'
        OR (
            reviewed_by IS NOT NULL
            AND btrim(reviewed_by) <> ''
            AND reviewed_at IS NOT NULL
        )
    )
);

CREATE INDEX idx_eligibility_advisory_policy_reference_revision
    ON eligibility_advisory_policy_reference(
        policy_revision_id, policy_clause_id
    );

COMMENT ON TABLE shared_policy_document IS
    'Stable identity for official policies shared by multiple charters.';
COMMENT ON TABLE shared_policy_clause IS
    'Reviewed hierarchical clause index inside one immutable policy revision.';
COMMENT ON TABLE eligibility_advisory_policy_reference IS
    'Traceable advisory reference to a specific shared policy revision and clause.';
