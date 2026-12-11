CREATE TABLE charter_rule_set_advisory (
    rule_set_id                 UUID NOT NULL
                                REFERENCES charter_rule_set(rule_set_id)
                                ON DELETE CASCADE,
    advisory_id                 UUID NOT NULL
                                REFERENCES eligibility_advisory(advisory_id)
                                ON DELETE RESTRICT,
    batch_id                    UUID NOT NULL
                                REFERENCES rule_extraction_batch(batch_id)
                                ON DELETE CASCADE,
    PRIMARY KEY (rule_set_id, advisory_id)
);

CREATE TABLE eligibility_advisory_binding (
    advisory_binding_id          UUID PRIMARY KEY,
    rule_set_id                  UUID NOT NULL,
    advisory_id                  UUID NOT NULL,
    release_id                   TEXT NOT NULL
                                 REFERENCES release(release_id)
                                 ON DELETE CASCADE,
    province                     TEXT NOT NULL CHECK (btrim(province) <> ''),
    application_year             INTEGER NOT NULL CHECK (application_year > 0),
    category                     TEXT NOT NULL CHECK (btrim(category) <> ''),
    batch                        TEXT NOT NULL CHECK (btrim(batch) <> ''),
    major_group                  TEXT NOT NULL CHECK (btrim(major_group) <> ''),
    major_code                   TEXT NOT NULL CHECK (btrim(major_code) <> ''),
    major_name                   TEXT NOT NULL CHECK (btrim(major_name) <> ''),
    dependency_sha256            CHAR(64) NOT NULL
                                 CHECK (dependency_sha256 ~ '^[0-9a-f]{64}$'),
    created_at                   TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (
        release_id, province, application_year, category, batch,
        major_group, major_code, advisory_id
    ),
    FOREIGN KEY (rule_set_id, advisory_id)
        REFERENCES charter_rule_set_advisory(rule_set_id, advisory_id)
        ON DELETE CASCADE
);

CREATE INDEX idx_eligibility_advisory_binding_release
    ON eligibility_advisory_binding(
        release_id, province, application_year, category, batch,
        major_group, major_code
    );

ALTER TABLE charter_rule_set
    ADD COLUMN advisory_count INTEGER NOT NULL DEFAULT 0
        CHECK (advisory_count >= 0);

ALTER TABLE charter_rule_set_approval_attestation
    ADD COLUMN advisories_sha256 CHAR(64) NOT NULL
        DEFAULT repeat('0', 64)
        CHECK (advisories_sha256 ~ '^[0-9a-f]{64}$');

CREATE FUNCTION reject_eligibility_advisory_binding_mutation()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'eligibility advisory binding is immutable'
        USING ERRCODE = '23514';
END
$$;

CREATE TRIGGER trg_eligibility_advisory_binding_immutable
    BEFORE UPDATE OR DELETE ON eligibility_advisory_binding
    FOR EACH ROW
    EXECUTE FUNCTION reject_eligibility_advisory_binding_mutation();

CREATE FUNCTION reject_charter_rule_set_advisory_mutation()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'charter rule set advisory membership is immutable'
        USING ERRCODE = '23514';
END
$$;

CREATE TRIGGER trg_charter_rule_set_advisory_immutable
    BEFORE UPDATE OR DELETE ON charter_rule_set_advisory
    FOR EACH ROW
    EXECUTE FUNCTION reject_charter_rule_set_advisory_mutation();

COMMENT ON TABLE eligibility_advisory_binding IS
    'Release-bound current-plan major bindings for non-blocking eligibility advisories.';
