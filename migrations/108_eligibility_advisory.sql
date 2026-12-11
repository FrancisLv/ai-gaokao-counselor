CREATE TABLE eligibility_advisory (
    advisory_id                  UUID PRIMARY KEY,
    batch_id                     UUID NOT NULL,
    doc_id                       TEXT NOT NULL CHECK (btrim(doc_id) <> ''),
    revision_id                  UUID NOT NULL
                                 REFERENCES charter_revision(revision_id)
                                 ON DELETE RESTRICT,
    source_unit_id               TEXT NOT NULL,
    advisory_key                 TEXT NOT NULL
                                 CHECK (advisory_key ~ '^advisory_[0-9a-f]{24}$'),
    kind                         TEXT NOT NULL
                                 CHECK (kind IN ('HEALTH')),
    condition_text               TEXT NOT NULL
                                 CHECK (btrim(condition_text) <> ''),
    message                      TEXT NOT NULL CHECK (btrim(message) <> ''),
    severity                     TEXT NOT NULL
                                 CHECK (severity IN ('CAUTION')),
    scope_basis                  TEXT NOT NULL
                                 CHECK (scope_basis IN (
                                     'ALL_MAJORS_EXPLICIT',
                                     'NAMED_MAJORS'
                                 )),
    major_names                  TEXT[] NOT NULL DEFAULT ARRAY[]::TEXT[],
    audience_field               TEXT,
    audience_values              TEXT[] NOT NULL DEFAULT ARRAY[]::TEXT[],
    review_status                TEXT NOT NULL DEFAULT 'PENDING'
                                 CHECK (review_status IN (
                                     'PENDING',
                                     'APPROVED',
                                     'REJECTED'
                                 )),
    reviewed_by                  TEXT,
    reviewed_at                  TIMESTAMPTZ,
    review_note                  TEXT NOT NULL DEFAULT '',
    content_sha256               CHAR(64) NOT NULL
                                 CHECK (content_sha256 ~ '^[0-9a-f]{64}$'),
    created_at                   TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (batch_id, source_unit_id, advisory_key),
    FOREIGN KEY (batch_id, source_unit_id)
        REFERENCES rule_source_unit(batch_id, unit_id)
        ON DELETE CASCADE,
    CHECK (
        (scope_basis = 'NAMED_MAJORS' AND cardinality(major_names) > 0)
        OR
        (scope_basis = 'ALL_MAJORS_EXPLICIT' AND cardinality(major_names) = 0)
    ),
    CHECK (
        (audience_field IS NULL AND cardinality(audience_values) = 0)
        OR
        (audience_field IS NOT NULL AND btrim(audience_field) <> ''
         AND cardinality(audience_values) > 0)
    )
);

CREATE INDEX idx_eligibility_advisory_batch_doc
    ON eligibility_advisory(batch_id, doc_id, review_status);

CREATE TABLE eligibility_advisory_evidence (
    batch_id                     UUID NOT NULL,
    advisory_id                  UUID NOT NULL,
    ordinal                      INTEGER NOT NULL CHECK (ordinal >= 0),
    source_unit_id               TEXT NOT NULL,
    quote                        TEXT NOT NULL CHECK (btrim(quote) <> ''),
    start_offset                 INTEGER NOT NULL CHECK (start_offset >= 0),
    end_offset                   INTEGER NOT NULL,
    quote_sha256                 CHAR(64) NOT NULL
                                 CHECK (quote_sha256 ~ '^[0-9a-f]{64}$'),
    source_unit_sha256           CHAR(64) NOT NULL
                                 CHECK (source_unit_sha256 ~ '^[0-9a-f]{64}$'),
    evidence_role                TEXT NOT NULL
                                 CHECK (evidence_role IN (
                                     'CONDITION',
                                     'MAJOR_SCOPE',
                                     'SUPPORT'
                                 )),
    PRIMARY KEY (batch_id, advisory_id, ordinal),
    FOREIGN KEY (advisory_id)
        REFERENCES eligibility_advisory(advisory_id)
        ON DELETE CASCADE,
    FOREIGN KEY (batch_id, source_unit_id)
        REFERENCES rule_source_unit(batch_id, unit_id)
        ON DELETE CASCADE,
    CHECK (end_offset > start_offset)
);

CREATE TABLE eligibility_advisory_review_event (
    review_event_id              UUID PRIMARY KEY,
    batch_id                     UUID NOT NULL,
    advisory_id                  UUID NOT NULL
                                 REFERENCES eligibility_advisory(advisory_id)
                                 ON DELETE CASCADE,
    decision                     TEXT NOT NULL
                                 CHECK (decision IN ('APPROVED', 'REJECTED')),
    review_note                  TEXT NOT NULL CHECK (btrim(review_note) <> ''),
    reviewed_by                  TEXT NOT NULL CHECK (btrim(reviewed_by) <> ''),
    content_sha256               CHAR(64) NOT NULL
                                 CHECK (content_sha256 ~ '^[0-9a-f]{64}$'),
    idempotency_key              TEXT NOT NULL CHECK (btrim(idempotency_key) <> ''),
    reviewed_at                  TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (batch_id, advisory_id, idempotency_key)
);

CREATE INDEX idx_eligibility_advisory_review_event
    ON eligibility_advisory_review_event(batch_id, advisory_id, reviewed_at);

CREATE FUNCTION reject_eligibility_advisory_review_event_mutation()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'eligibility advisory review event is immutable'
        USING ERRCODE = '23514';
END
$$;

CREATE TRIGGER trg_eligibility_advisory_review_event_immutable
    BEFORE UPDATE OR DELETE ON eligibility_advisory_review_event
    FOR EACH ROW
    EXECUTE FUNCTION reject_eligibility_advisory_review_event_mutation();

CREATE FUNCTION reject_eligibility_advisory_content_mutation()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    IF OLD.review_status <> 'PENDING' AND (
        NEW.source_unit_id IS DISTINCT FROM OLD.source_unit_id
        OR NEW.advisory_key IS DISTINCT FROM OLD.advisory_key
        OR NEW.kind IS DISTINCT FROM OLD.kind
        OR NEW.condition_text IS DISTINCT FROM OLD.condition_text
        OR NEW.message IS DISTINCT FROM OLD.message
        OR NEW.scope_basis IS DISTINCT FROM OLD.scope_basis
        OR NEW.major_names IS DISTINCT FROM OLD.major_names
        OR NEW.audience_field IS DISTINCT FROM OLD.audience_field
        OR NEW.audience_values IS DISTINCT FROM OLD.audience_values
        OR NEW.content_sha256 IS DISTINCT FROM OLD.content_sha256
    ) THEN
        RAISE EXCEPTION 'reviewed eligibility advisory content is immutable'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END
$$;

CREATE TRIGGER trg_eligibility_advisory_content_immutable
    BEFORE UPDATE ON eligibility_advisory
    FOR EACH ROW
    EXECUTE FUNCTION reject_eligibility_advisory_content_mutation();

COMMENT ON TABLE eligibility_advisory IS
    'Reviewed non-blocking charter eligibility advisory; not a RuleVersion.';
