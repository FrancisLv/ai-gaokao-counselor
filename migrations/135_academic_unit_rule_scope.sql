-- ADR-0101：校内教学单位作用范围与学院专业集合解析。

ALTER TABLE rule_template
    ADD COLUMN IF NOT EXISTS academic_unit_names TEXT[] NOT NULL
        DEFAULT ARRAY[]::TEXT[];

ALTER TABLE rule_template
    DROP CONSTRAINT IF EXISTS rule_template_source_scope_basis_check;
ALTER TABLE rule_template
    ADD CONSTRAINT rule_template_source_scope_basis_check
    CHECK (
        source_scope_basis IN (
            '',
            'ALL_MAJORS_EXPLICIT',
            'NAMED_MAJORS',
            'MAJOR_GROUP',
            'NAMED_ACADEMIC_UNITS',
            'SPECIAL_PLAN',
            'UNKNOWN'
        )
    );

ALTER TABLE rule_template
    DROP CONSTRAINT IF EXISTS rule_template_academic_unit_names_check;
ALTER TABLE rule_template
    ADD CONSTRAINT rule_template_academic_unit_names_check
    CHECK (array_position(academic_unit_names, '') IS NULL);

ALTER TABLE rule_major_scope_compilation
    DROP CONSTRAINT IF EXISTS
        rule_major_scope_compilation_scope_basis_check;
ALTER TABLE rule_major_scope_compilation
    ADD CONSTRAINT rule_major_scope_compilation_scope_basis_check
    CHECK (
        scope_basis IN (
            'ALL_MAJORS_EXPLICIT',
            'NAMED_MAJORS',
            'MAJOR_GROUP',
            'NAMED_ACADEMIC_UNITS',
            'SPECIAL_PLAN',
            'UNKNOWN'
        )
    );

ALTER TABLE rule_template_plan_binding
    ADD COLUMN IF NOT EXISTS academic_unit_resolution_ids UUID[]
        NOT NULL DEFAULT ARRAY[]::UUID[],
    ADD COLUMN IF NOT EXISTS unresolved_academic_unit_names TEXT[]
        NOT NULL DEFAULT ARRAY[]::TEXT[],
    ADD COLUMN IF NOT EXISTS academic_unit_diagnostics JSONB
        NOT NULL DEFAULT '[]'::JSONB;

ALTER TABLE rule_template_plan_binding
    DROP CONSTRAINT IF EXISTS
        rule_template_plan_binding_academic_unit_diagnostics_check;
ALTER TABLE rule_template_plan_binding
    ADD CONSTRAINT
        rule_template_plan_binding_academic_unit_diagnostics_check
    CHECK (jsonb_typeof(academic_unit_diagnostics) = 'array');

CREATE TABLE IF NOT EXISTS academic_unit_resolution (
    resolution_id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    university_id            BIGINT NOT NULL REFERENCES university(id),
    application_year         INTEGER NOT NULL CHECK (application_year > 0),
    source_revision_id       UUID NOT NULL
                             REFERENCES charter_revision(revision_id),
    source_unit_name         TEXT NOT NULL CHECK (btrim(source_unit_name) <> ''),
    normalized_unit_name     TEXT NOT NULL
                             CHECK (btrim(normalized_unit_name) <> ''),
    status                   TEXT NOT NULL CHECK (
                                 status IN (
                                     'AUTO_VERIFIED',
                                     'PROPOSED',
                                     'CONFIRMED',
                                     'UNRESOLVED',
                                     'STALE'
                                 )
                             ),
    member_offerings         JSONB NOT NULL DEFAULT '[]'::JSONB
                             CHECK (
                                 jsonb_typeof(member_offerings) = 'array'
                             ),
    evidence                 JSONB NOT NULL DEFAULT '[]'::JSONB
                             CHECK (jsonb_typeof(evidence) = 'array'),
    evidence_summary         TEXT NOT NULL DEFAULT '',
    evidence_sha256          CHAR(64) NOT NULL
                             CHECK (evidence_sha256 ~ '^[0-9a-f]{64}$'),
    plan_snapshot_sha256     CHAR(64) NOT NULL
                             CHECK (plan_snapshot_sha256 ~ '^[0-9a-f]{64}$'),
    version                  INTEGER NOT NULL CHECK (version > 0),
    supersedes_resolution_id UUID
                             REFERENCES academic_unit_resolution(
                                 resolution_id
                             ),
    created_by               TEXT NOT NULL CHECK (btrim(created_by) <> ''),
    created_at               TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    confirmed_by             TEXT NOT NULL DEFAULT '',
    confirmed_at             TIMESTAMPTZ,
    decision_note            TEXT NOT NULL DEFAULT '',
    UNIQUE (
        university_id,
        application_year,
        normalized_unit_name,
        version
    ),
    CHECK (
        confirmed_at IS NULL
        OR btrim(confirmed_by) <> ''
    )
);

CREATE INDEX IF NOT EXISTS idx_academic_unit_resolution_current
    ON academic_unit_resolution(
        university_id, application_year, normalized_unit_name, version DESC
    );
CREATE INDEX IF NOT EXISTS idx_academic_unit_resolution_revision
    ON academic_unit_resolution(source_revision_id, created_at DESC);

CREATE TABLE IF NOT EXISTS academic_unit_resolution_event (
    event_id        BIGSERIAL PRIMARY KEY,
    resolution_id   UUID NOT NULL
                    REFERENCES academic_unit_resolution(resolution_id),
    action          TEXT NOT NULL CHECK (
                        action IN (
                            'GENERATED',
                            'CONFIRMED',
                            'ADJUSTED',
                            'NOT_OFFERED_CONFIRMED',
                            'STALE',
                            'REOPENED'
                        )
                    ),
    actor_id        TEXT NOT NULL CHECK (btrim(actor_id) <> ''),
    note            TEXT NOT NULL DEFAULT '',
    idempotency_key TEXT NOT NULL CHECK (btrim(idempotency_key) <> ''),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (resolution_id, idempotency_key)
);

CREATE OR REPLACE FUNCTION reject_academic_unit_resolution_mutation()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'academic unit resolutions are immutable';
END;
$$;

DROP TRIGGER IF EXISTS academic_unit_resolution_immutable
    ON academic_unit_resolution;
CREATE TRIGGER academic_unit_resolution_immutable
BEFORE UPDATE OR DELETE ON academic_unit_resolution
FOR EACH ROW EXECUTE FUNCTION reject_academic_unit_resolution_mutation();

CREATE TABLE IF NOT EXISTS academic_unit_not_offered_confirmation (
    confirmation_id      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    university_id        BIGINT NOT NULL REFERENCES university(id),
    application_year     INTEGER NOT NULL CHECK (application_year > 0),
    normalized_unit_name TEXT NOT NULL
                         CHECK (btrim(normalized_unit_name) <> ''),
    province             TEXT NOT NULL CHECK (btrim(province) <> ''),
    data_revision_id     TEXT NOT NULL
                         REFERENCES admission_data_revision(revision_id),
    rationale            TEXT NOT NULL CHECK (btrim(rationale) <> ''),
    confirmed_by         TEXT NOT NULL CHECK (btrim(confirmed_by) <> ''),
    idempotency_key      TEXT NOT NULL CHECK (btrim(idempotency_key) <> ''),
    confirmed_at         TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (
        university_id, application_year, normalized_unit_name,
        province, data_revision_id
    )
);

CREATE INDEX IF NOT EXISTS idx_academic_unit_not_offered_current
    ON academic_unit_not_offered_confirmation(
        data_revision_id, normalized_unit_name, province
    );

COMMENT ON TABLE academic_unit_resolution IS
    'ADR-0101 按学校、报考年、规范学院名维护不可变学院专业集合解析版本';
COMMENT ON COLUMN academic_unit_resolution.member_offerings IS
    '成员招生专业身份数组，每项至少包含 major_name 与 plan_program_type';
COMMENT ON TABLE academic_unit_not_offered_confirmation IS
    '数据治理对当前招生数据修订版确认某省未投放指定校内教学单位';
