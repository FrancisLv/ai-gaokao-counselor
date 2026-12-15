-- ADR-0084：专业类别按证据展开，未解析类别阻断省份投影。

CREATE TABLE major_catalog_version (
    catalog_version   TEXT PRIMARY KEY CHECK (btrim(catalog_version) <> ''),
    effective_year    INTEGER NOT NULL CHECK (effective_year > 0),
    source_uri        TEXT NOT NULL CHECK (btrim(source_uri) <> ''),
    content_sha256    CHAR(64) NOT NULL CHECK (
        content_sha256 ~ '^[0-9a-f]{64}$'
    ),
    coverage_status   TEXT NOT NULL CHECK (
        coverage_status IN ('PARTIAL', 'COMPLETE')
    ),
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE major_catalog_class (
    catalog_version   TEXT NOT NULL
                      REFERENCES major_catalog_version(catalog_version),
    class_code        CHAR(4) NOT NULL CHECK (
        class_code ~ '^[0-9]{4}$'
    ),
    class_name        TEXT NOT NULL CHECK (btrim(class_name) <> ''),
    PRIMARY KEY (catalog_version, class_code)
);

INSERT INTO major_catalog_version (
    catalog_version,
    effective_year,
    source_uri,
    content_sha256,
    coverage_status
) VALUES (
    'cn-undergraduate-2025-partial-v1',
    2025,
    'https://www.moe.gov.cn/',
    '790046393ef00e909f21d46f44596e2146766346ab2507994fe039ead2665979',
    'PARTIAL'
);

INSERT INTO major_catalog_class (
    catalog_version,
    class_code,
    class_name
) VALUES
    ('cn-undergraduate-2025-partial-v1', '0809', '计算机类'),
    ('cn-undergraduate-2025-partial-v1', '0818', '交通运输类'),
    ('cn-undergraduate-2025-partial-v1', '1305', '设计学类');

CREATE TABLE major_class_resolution (
    resolution_id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    university_id              BIGINT NOT NULL REFERENCES university(id),
    application_year           INTEGER NOT NULL CHECK (application_year > 0),
    source_revision_id         UUID NOT NULL
                               REFERENCES charter_revision(revision_id),
    source_class_name          TEXT NOT NULL CHECK (
        btrim(source_class_name) <> ''
    ),
    normalized_class_name      TEXT NOT NULL CHECK (
        btrim(normalized_class_name) <> ''
    ),
    status                     TEXT NOT NULL CHECK (
        status IN (
            'AUTO_VERIFIED',
            'PROPOSED',
            'UNRESOLVED',
            'CONFIRMED_NOT_OFFERED',
            'DEFERRED',
            'STALE'
        )
    ),
    catalog_version            TEXT
                               REFERENCES major_catalog_version(
                                   catalog_version
                               ),
    standard_class_code        CHAR(4),
    standard_class_name        TEXT NOT NULL DEFAULT '',
    member_major_names         TEXT[] NOT NULL DEFAULT ARRAY[]::TEXT[],
    evidence                   JSONB NOT NULL DEFAULT '[]'::jsonb,
    evidence_summary           TEXT NOT NULL DEFAULT '',
    evidence_sha256            CHAR(64) NOT NULL CHECK (
        evidence_sha256 ~ '^[0-9a-f]{64}$'
    ),
    resolution_scope_key       TEXT NOT NULL DEFAULT '',
    version                    INTEGER NOT NULL CHECK (version > 0),
    supersedes_resolution_id   UUID
                               REFERENCES major_class_resolution(
                                   resolution_id
                               ),
    created_by                 TEXT NOT NULL CHECK (btrim(created_by) <> ''),
    created_at                 TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    confirmed_by               TEXT NOT NULL DEFAULT '',
    confirmed_at               TIMESTAMPTZ,
    decision_note              TEXT NOT NULL DEFAULT '',
    UNIQUE (
        university_id,
        application_year,
        normalized_class_name,
        version
    ),
    CHECK (catalog_version IS NULL OR standard_class_code IS NOT NULL),
    CHECK (jsonb_typeof(evidence) = 'array'),
    CHECK (
        confirmed_at IS NULL
        OR btrim(confirmed_by) <> ''
    )
);

CREATE INDEX idx_major_class_resolution_current
    ON major_class_resolution(
        university_id,
        application_year,
        normalized_class_name,
        version DESC
    );

CREATE INDEX idx_major_class_resolution_revision
    ON major_class_resolution(source_revision_id, created_at DESC);

CREATE TABLE major_class_resolution_event (
    event_id          BIGSERIAL PRIMARY KEY,
    resolution_id     UUID NOT NULL
                      REFERENCES major_class_resolution(resolution_id),
    action            TEXT NOT NULL CHECK (
        action IN (
            'GENERATED',
            'CONFIRMED',
            'ADJUSTED',
            'NOT_OFFERED_CONFIRMED',
            'DEFERRED',
            'STALE',
            'REOPENED'
        )
    ),
    actor_id          TEXT NOT NULL CHECK (btrim(actor_id) <> ''),
    note              TEXT NOT NULL DEFAULT '',
    idempotency_key   TEXT NOT NULL CHECK (btrim(idempotency_key) <> ''),
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (resolution_id, idempotency_key)
);

CREATE OR REPLACE FUNCTION reject_major_class_resolution_mutation()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'major class resolutions are immutable';
END;
$$;

CREATE TRIGGER major_class_resolution_immutable
BEFORE UPDATE OR DELETE ON major_class_resolution
FOR EACH ROW EXECUTE FUNCTION reject_major_class_resolution_mutation();

ALTER TABLE rule_template_plan_binding
    ADD COLUMN IF NOT EXISTS major_class_resolution_ids UUID[]
        NOT NULL DEFAULT ARRAY[]::UUID[],
    ADD COLUMN IF NOT EXISTS unresolved_major_class_names TEXT[]
        NOT NULL DEFAULT ARRAY[]::TEXT[],
    ADD COLUMN IF NOT EXISTS major_class_diagnostics JSONB
        NOT NULL DEFAULT '[]'::jsonb;

ALTER TABLE rule_template_plan_binding
    ADD CONSTRAINT rule_template_plan_binding_major_class_diagnostics_check
    CHECK (jsonb_typeof(major_class_diagnostics) = 'array');

COMMENT ON TABLE major_class_resolution IS
    'ADR-0084 immutable versions of evidence-backed major class resolutions';
COMMENT ON COLUMN rule_template_plan_binding.unresolved_major_class_names IS
    'Source major classes that prevent this binding from becoming complete';
