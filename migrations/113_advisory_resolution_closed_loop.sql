CREATE TABLE eligibility_advisory_resolution_case (
    case_id              UUID PRIMARY KEY,
    batch_id             UUID NOT NULL,
    doc_id               TEXT NOT NULL CHECK (btrim(doc_id) <> ''),
    case_kind            TEXT NOT NULL
                         CHECK (case_kind IN (
                             'POLICY_GOVERNANCE',
                             'ADVISORY_SCOPE_REEXTRACTION',
                             'PLAN_BINDING_RESOLUTION'
                         )),
    aggregation_key      TEXT NOT NULL CHECK (btrim(aggregation_key) <> ''),
    status               TEXT NOT NULL
                         CHECK (status IN (
                             'OPEN',
                             'IN_PROGRESS',
                             'PENDING_REVIEW',
                             'RESOLVED',
                             'UNRESOLVABLE'
                         )),
    reason_code          TEXT NOT NULL CHECK (btrim(reason_code) <> ''),
    rationale            TEXT NOT NULL CHECK (btrim(rationale) <> ''),
    dependency_sha256    CHAR(64) NOT NULL
                         CHECK (dependency_sha256 ~ '^[0-9a-f]{64}$'),
    created_by           TEXT NOT NULL CHECK (btrim(created_by) <> ''),
    created_at           TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    updated_at           TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    current_event_id     UUID,
    UNIQUE (batch_id, case_kind, aggregation_key)
);

CREATE INDEX idx_eligibility_advisory_resolution_case_status
    ON eligibility_advisory_resolution_case(batch_id, status, updated_at);

CREATE TABLE eligibility_advisory_resolution_case_link (
    case_id              UUID NOT NULL
                         REFERENCES eligibility_advisory_resolution_case(case_id)
                         ON DELETE CASCADE,
    advisory_id          UUID NOT NULL
                         REFERENCES eligibility_advisory(advisory_id)
                         ON DELETE CASCADE,
    source_unit_id       TEXT NOT NULL,
    PRIMARY KEY (case_id, advisory_id)
);

CREATE INDEX idx_eligibility_advisory_resolution_case_link_advisory
    ON eligibility_advisory_resolution_case_link(advisory_id);

CREATE TABLE eligibility_advisory_resolution_event (
    event_id             UUID PRIMARY KEY,
    case_id              UUID NOT NULL
                         REFERENCES eligibility_advisory_resolution_case(case_id)
                         ON DELETE CASCADE,
    event_type           TEXT NOT NULL
                         CHECK (event_type IN (
                             'CREATED',
                             'LINKED',
                             'STARTED',
                             'RESOLVED',
                             'UNRESOLVABLE',
                             'REVIEW_ACCEPTED',
                             'REOPENED'
                         )),
    from_status          TEXT NOT NULL,
    to_status            TEXT NOT NULL,
    actor_id             TEXT NOT NULL CHECK (btrim(actor_id) <> ''),
    actor_role           TEXT NOT NULL CHECK (btrim(actor_role) <> ''),
    note                 TEXT NOT NULL CHECK (btrim(note) <> ''),
    dependency_sha256    CHAR(64) NOT NULL
                         CHECK (dependency_sha256 ~ '^[0-9a-f]{64}$'),
    idempotency_key      TEXT NOT NULL CHECK (btrim(idempotency_key) <> ''),
    created_at           TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (case_id, idempotency_key)
);

CREATE INDEX idx_eligibility_advisory_resolution_event_case
    ON eligibility_advisory_resolution_event(case_id, created_at);

CREATE FUNCTION reject_eligibility_advisory_resolution_event_mutation()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'eligibility advisory resolution event is immutable'
        USING ERRCODE = '23514';
END
$$;

CREATE TRIGGER trg_eligibility_advisory_resolution_event_immutable
    BEFORE UPDATE OR DELETE ON eligibility_advisory_resolution_event
    FOR EACH ROW
    EXECUTE FUNCTION reject_eligibility_advisory_resolution_event_mutation();

CREATE TABLE charter_publication_suspension (
    batch_id             UUID NOT NULL,
    doc_id               TEXT NOT NULL CHECK (btrim(doc_id) <> ''),
    active               BOOLEAN NOT NULL DEFAULT TRUE,
    reason               TEXT NOT NULL CHECK (btrim(reason) <> ''),
    dependency_sha256    CHAR(64) NOT NULL
                         CHECK (dependency_sha256 ~ '^[0-9a-f]{64}$'),
    changed_by           TEXT NOT NULL CHECK (btrim(changed_by) <> ''),
    changed_at           TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (batch_id, doc_id)
);

CREATE TABLE charter_publication_suspension_event (
    event_id             UUID PRIMARY KEY,
    batch_id             UUID NOT NULL,
    doc_id               TEXT NOT NULL,
    suspended            BOOLEAN NOT NULL,
    reason               TEXT NOT NULL CHECK (btrim(reason) <> ''),
    actor_id             TEXT NOT NULL CHECK (btrim(actor_id) <> ''),
    dependency_sha256    CHAR(64) NOT NULL
                         CHECK (dependency_sha256 ~ '^[0-9a-f]{64}$'),
    idempotency_key      TEXT NOT NULL CHECK (btrim(idempotency_key) <> ''),
    created_at           TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (batch_id, doc_id, idempotency_key)
);

CREATE FUNCTION reject_charter_publication_suspension_event_mutation()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'charter publication suspension event is immutable'
        USING ERRCODE = '23514';
END
$$;

CREATE TRIGGER trg_charter_publication_suspension_event_immutable
    BEFORE UPDATE OR DELETE ON charter_publication_suspension_event
    FOR EACH ROW
    EXECUTE FUNCTION reject_charter_publication_suspension_event_mutation();

COMMENT ON TABLE eligibility_advisory_resolution_case IS
    'Traceable policy, re-extraction, or plan-binding work blocking advisory confirmation.';
COMMENT ON TABLE eligibility_advisory_resolution_event IS
    'Immutable audit events for advisory resolution cases.';
COMMENT ON TABLE charter_publication_suspension IS
    'Current named suspension state preventing a charter from publication.';
COMMENT ON TABLE charter_publication_suspension_event IS
    'Immutable audit events for charter publication suspension changes.';
