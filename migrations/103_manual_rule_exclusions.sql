ALTER TABLE rule_source_unit_disposition
    DROP CONSTRAINT rule_source_unit_disposition_disposition_check;
ALTER TABLE rule_source_unit_disposition
    ADD CONSTRAINT rule_source_unit_disposition_disposition_check
    CHECK (disposition IN (
        'RULE',
        'ADVISORY',
        'NOT_RELEVANT',
        'UNSUPPORTED',
        'NO_RULE_EXPLAINED',
        'MANUAL_EXCLUSION'
    ));

ALTER TABLE rule_source_unit_disposition_revision
    DROP CONSTRAINT rule_source_unit_disposition_revision_disposition_check;
ALTER TABLE rule_source_unit_disposition_revision
    ADD CONSTRAINT rule_source_unit_disposition_revision_disposition_check
    CHECK (disposition IN (
        'RULE',
        'ADVISORY',
        'NOT_RELEVANT',
        'UNSUPPORTED',
        'NO_RULE_EXPLAINED',
        'MANUAL_EXCLUSION'
    ));

ALTER TABLE rule_extraction_coverage
    ADD COLUMN manual_exclusion_units INTEGER NOT NULL DEFAULT 0
        CHECK (manual_exclusion_units >= 0);
ALTER TABLE rule_extraction_coverage
    DROP CONSTRAINT rule_extraction_coverage_check3;
ALTER TABLE rule_extraction_coverage
    ADD CONSTRAINT rule_extraction_coverage_check3
    CHECK (
        rule_units + advisory_units + not_relevant_units +
        unsupported_units + no_rule_explained_units +
        manual_exclusion_units = disposed_units
    );

CREATE TABLE rule_source_unit_exception_resolution (
    resolution_id               UUID PRIMARY KEY,
    batch_id                    UUID NOT NULL,
    unit_id                     TEXT NOT NULL,
    revision_id                 UUID NOT NULL
                                REFERENCES charter_revision(revision_id)
                                ON DELETE CASCADE,
    reason_code                 TEXT NOT NULL
                                CHECK (reason_code IN (
                                    'PROFILE_FIELD_UNSUPPORTED',
                                    'PLAN_MAJOR_NOT_OFFERED',
                                    'OUT_OF_V1_SCOPE'
                                )),
    review_note                 TEXT NOT NULL
                                CHECK (btrim(review_note) <> ''),
    affected_major_names        TEXT[] NOT NULL
                                CHECK (cardinality(affected_major_names) > 0),
    affected_offers             JSONB NOT NULL DEFAULT '[]'::jsonb
                                CHECK (jsonb_typeof(affected_offers) = 'array'),
    source_snapshot_sha256      TEXT NOT NULL
                                CHECK (source_snapshot_sha256 ~ '^[0-9a-f]{64}$'),
    unit_text_sha256            TEXT NOT NULL
                                CHECK (unit_text_sha256 ~ '^[0-9a-f]{64}$'),
    dependency_sha256           TEXT NOT NULL
                                CHECK (dependency_sha256 ~ '^[0-9a-f]{64}$'),
    reviewed_by                 TEXT NOT NULL CHECK (btrim(reviewed_by) <> ''),
    reviewed_at                 TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    idempotency_key             TEXT NOT NULL CHECK (btrim(idempotency_key) <> ''),
    UNIQUE (batch_id, unit_id, idempotency_key),
    FOREIGN KEY (batch_id, unit_id)
        REFERENCES rule_source_unit(batch_id, unit_id)
        ON DELETE CASCADE
);

CREATE INDEX idx_rule_source_unit_exception_resolution_unit
    ON rule_source_unit_exception_resolution(batch_id, unit_id, reviewed_at DESC);

CREATE FUNCTION reject_rule_source_unit_exception_resolution_change()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'rule source unit exception resolution is immutable'
        USING ERRCODE = '23514';
END
$$;

CREATE TRIGGER trg_rule_source_unit_exception_resolution_immutable
    BEFORE UPDATE OR DELETE ON rule_source_unit_exception_resolution
    FOR EACH ROW
    EXECUTE FUNCTION reject_rule_source_unit_exception_resolution_change();

CREATE TABLE rule_manual_exclusion (
    exclusion_id                UUID PRIMARY KEY,
    release_id                  TEXT NOT NULL
                                REFERENCES release(release_id)
                                ON DELETE CASCADE,
    source_resolution_id        UUID NOT NULL
                                REFERENCES rule_source_unit_exception_resolution(resolution_id)
                                ON DELETE RESTRICT,
    university_id               BIGINT NOT NULL,
    province                    TEXT NOT NULL CHECK (btrim(province) <> ''),
    application_year            INTEGER NOT NULL CHECK (application_year > 0),
    category                    TEXT NOT NULL CHECK (btrim(category) <> ''),
    batch                       TEXT NOT NULL CHECK (btrim(batch) <> ''),
    major_group                 TEXT NOT NULL DEFAULT '',
    major_code                  TEXT NOT NULL CHECK (btrim(major_code) <> ''),
    major_name                  TEXT NOT NULL CHECK (btrim(major_name) <> ''),
    reason_code                 TEXT NOT NULL,
    notes                       TEXT NOT NULL DEFAULT '',
    reviewed_by                 TEXT NOT NULL,
    created_at                  TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (
        release_id, province, application_year, category, batch,
        major_group, major_code
    )
);

CREATE INDEX idx_rule_manual_exclusion_release_scope
    ON rule_manual_exclusion(
        release_id, university_id, province, application_year, category, batch
    );

COMMENT ON TABLE rule_source_unit_exception_resolution IS
    'Immutable named reviewer resolution for a source unit whose eligibility fact cannot be executed in V1.';
COMMENT ON TABLE rule_manual_exclusion IS
    'Release-bound offers excluded from recommendation because their eligibility requirement cannot be verified.';
