-- ADR-0102：学校官方招生专业目录快照与可追溯抽取运行。

CREATE TABLE school_major_directory_snapshot (
    snapshot_id        UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    university_id      BIGINT NOT NULL REFERENCES university(id),
    application_year   INTEGER NOT NULL CHECK (application_year > 0),
    source_url         TEXT NOT NULL CHECK (btrim(source_url) <> ''),
    source_version     TEXT NOT NULL CHECK (btrim(source_version) <> ''),
    fetched_at         TIMESTAMPTZ NOT NULL,
    media_type         TEXT NOT NULL CHECK (
        media_type IN (
            'text/html',
            'application/xhtml+xml',
            'application/pdf',
            'text/plain'
        )
    ),
    file_name          TEXT NOT NULL DEFAULT '',
    content_sha256     CHAR(64) NOT NULL CHECK (
        content_sha256 ~ '^[0-9a-f]{64}$'
    ),
    content_size       INTEGER NOT NULL CHECK (content_size > 0),
    parser_version     TEXT NOT NULL CHECK (btrim(parser_version) <> ''),
    parsed_text        TEXT NOT NULL DEFAULT '',
    raw_content        BYTEA NOT NULL,
    created_by         TEXT NOT NULL CHECK (btrim(created_by) <> ''),
    created_at         TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (
        university_id,
        application_year,
        source_url,
        source_version,
        content_sha256,
        parser_version
    ),
    CHECK (octet_length(raw_content) = content_size)
);

CREATE INDEX idx_school_major_directory_snapshot_scope
    ON school_major_directory_snapshot(
        university_id,
        application_year,
        created_at DESC
    );

CREATE TABLE school_major_directory_extraction_run (
    run_id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    snapshot_id        UUID NOT NULL
                       REFERENCES school_major_directory_snapshot(snapshot_id),
    extraction_method  TEXT NOT NULL CHECK (
        extraction_method IN (
            'DETERMINISTIC_TABLE',
            'MODEL_ASSISTED',
            'HYBRID'
        )
    ),
    parser_version     TEXT NOT NULL CHECK (btrim(parser_version) <> ''),
    status             TEXT NOT NULL CHECK (
        status IN ('PARSED', 'NEEDS_REVIEW', 'FAILED')
    ),
    candidates         JSONB NOT NULL DEFAULT '[]'::jsonb,
    issues             JSONB NOT NULL DEFAULT '[]'::jsonb,
    output_sha256      CHAR(64) NOT NULL CHECK (
        output_sha256 ~ '^[0-9a-f]{64}$'
    ),
    created_by         TEXT NOT NULL CHECK (btrim(created_by) <> ''),
    created_at         TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (snapshot_id, run_id),
    UNIQUE (snapshot_id, extraction_method, output_sha256),
    CHECK (jsonb_typeof(candidates) = 'array'),
    CHECK (jsonb_typeof(issues) = 'array')
);

CREATE INDEX idx_school_major_directory_run_snapshot
    ON school_major_directory_extraction_run(
        snapshot_id,
        created_at DESC
    );

CREATE INDEX idx_school_major_directory_run_method
    ON school_major_directory_extraction_run(
        snapshot_id,
        extraction_method,
        created_at DESC
    );

CREATE OR REPLACE FUNCTION reject_school_major_directory_mutation()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'school major directory snapshots are immutable';
END;
$$;

CREATE TRIGGER school_major_directory_snapshot_immutable
BEFORE UPDATE OR DELETE ON school_major_directory_snapshot
FOR EACH ROW EXECUTE FUNCTION reject_school_major_directory_mutation();

CREATE TRIGGER school_major_directory_run_immutable
BEFORE UPDATE OR DELETE ON school_major_directory_extraction_run
FOR EACH ROW EXECUTE FUNCTION reject_school_major_directory_mutation();

ALTER TABLE major_class_resolution
    ADD COLUMN source_snapshot_id UUID
        REFERENCES school_major_directory_snapshot(snapshot_id),
    ADD COLUMN source_extraction_run_id UUID
        REFERENCES school_major_directory_extraction_run(run_id),
    ADD CONSTRAINT major_class_resolution_source_run_fk
        FOREIGN KEY (source_snapshot_id, source_extraction_run_id)
        REFERENCES school_major_directory_extraction_run(snapshot_id, run_id),
    ADD CONSTRAINT major_class_resolution_source_pair_check
        CHECK (
            (source_snapshot_id IS NULL
             AND source_extraction_run_id IS NULL)
            OR
            (source_snapshot_id IS NOT NULL
             AND source_extraction_run_id IS NOT NULL)
        );

CREATE INDEX idx_major_class_resolution_source_snapshot
    ON major_class_resolution(source_snapshot_id)
    WHERE source_snapshot_id IS NOT NULL;

COMMENT ON TABLE school_major_directory_snapshot IS
    'ADR-0102 immutable official school major directory raw snapshots';
COMMENT ON TABLE school_major_directory_extraction_run IS
    'ADR-0102 immutable deterministic or model-assisted extraction runs';
