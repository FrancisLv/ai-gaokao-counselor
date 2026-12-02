-- ADR-0034：V1 招生章程导入批次、不可变修订版和 release 映射。

CREATE TABLE charter_import_batch (
    import_id             TEXT PRIMARY KEY
                          CHECK (import_id ~ '^charter_import_[0-9a-f]{16}$'),
    source_channel        TEXT NOT NULL
                          CHECK (source_channel IN (
                              'MANUAL_UPLOAD',
                              'BULK_IMPORT'
                          )),
    manifest_sha256       CHAR(64) NOT NULL
                          CHECK (manifest_sha256 ~ '^[0-9a-f]{64}$'),
    status                TEXT NOT NULL DEFAULT 'VALIDATING'
                          CHECK (status IN (
                              'VALIDATING',
                              'STAGED',
                              'PARSING',
                              'PARSED',
                              'OCR_PENDING',
                              'EXTRACTING',
                              'REVIEW_READY',
                              'PUBLISHED',
                              'PARTIAL',
                              'UNVERIFIED_SOURCE',
                              'FAILED',
                              'VOIDED'
                          )),
    created_by            TEXT NOT NULL CHECK (btrim(created_by) <> ''),
    created_at            TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at            TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_charter_import_batch_status
    ON charter_import_batch(status, created_at DESC);

CREATE TABLE charter_identity (
    charter_id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    university_id         BIGINT NOT NULL REFERENCES university(id),
    application_year      INTEGER NOT NULL CHECK (application_year > 0),
    document_type         TEXT NOT NULL DEFAULT 'charter'
                          CHECK (document_type = 'charter'),
    current_revision_id   UUID,
    created_at            TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (university_id, application_year, document_type)
);

CREATE TABLE charter_revision (
    revision_id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    charter_id            UUID NOT NULL
                          REFERENCES charter_identity(charter_id)
                          ON DELETE RESTRICT,
    revision_number       INTEGER NOT NULL CHECK (revision_number > 0),
    supersedes_revision_id UUID
                          REFERENCES charter_revision(revision_id)
                          ON DELETE RESTRICT,
    university_id         BIGINT NOT NULL REFERENCES university(id),
    school_id             TEXT NOT NULL CHECK (btrim(school_id) <> ''),
    application_year      INTEGER NOT NULL CHECK (application_year > 0),
    document_type         TEXT NOT NULL DEFAULT 'charter'
                          CHECK (document_type = 'charter'),
    title                 TEXT NOT NULL CHECK (btrim(title) <> ''),
    provinces             TEXT[] NOT NULL CHECK (cardinality(provinces) > 0),
    categories            TEXT[] NOT NULL CHECK (cardinality(categories) > 0),
    batches               TEXT[] NOT NULL CHECK (cardinality(batches) > 0),
    source_uri            TEXT,
    acquired_from_uri     TEXT,
    source_uri_type       TEXT
                          CHECK (
                              source_uri_type IS NULL
                              OR source_uri_type IN (
                                  'DOCUMENT_PAGE',
                                  'ADMISSIONS_SITE',
                                  'SCHOOL_SITE'
                              )
                          ),
    acquired_at           TIMESTAMPTZ NOT NULL,
    acquired_method       TEXT NOT NULL CHECK (btrim(acquired_method) <> ''),
    effective_from        DATE NOT NULL,
    effective_to          DATE,
    file_uri              TEXT NOT NULL CHECK (btrim(file_uri) <> ''),
    file_sha256           CHAR(64) NOT NULL
                          CHECK (file_sha256 ~ '^[0-9a-f]{64}$'),
    file_size             BIGINT NOT NULL CHECK (file_size > 0),
    media_type            TEXT NOT NULL CHECK (btrim(media_type) <> ''),
    provenance_status     TEXT NOT NULL
                          CHECK (provenance_status IN (
                              'SOURCE_DECLARED',
                              'UNVERIFIED_SOURCE'
                          )),
    status                TEXT NOT NULL DEFAULT 'STAGED'
                          CHECK (status IN (
                              'STAGED',
                              'UNVERIFIED_SOURCE',
                              'PARSING',
                              'PARSED',
                              'OCR_PENDING',
                              'EXTRACTING',
                              'REVIEW_READY',
                              'REVIEWING',
                              'PUBLISHED',
                              'VOIDED',
                              'SUPERSEDED',
                              'FAILED'
                          )),
    created_by            TEXT NOT NULL CHECK (btrim(created_by) <> ''),
    created_at            TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (charter_id, revision_number),
    UNIQUE (revision_id, charter_id),
    CHECK (
        supersedes_revision_id IS NULL
        OR supersedes_revision_id <> revision_id
    ),
    CHECK (effective_to IS NULL OR effective_to >= effective_from)
);

ALTER TABLE charter_identity
    ADD CONSTRAINT charter_identity_current_revision_fk
    FOREIGN KEY (current_revision_id)
    REFERENCES charter_revision(revision_id)
    ON DELETE RESTRICT;

CREATE INDEX idx_charter_revision_identity_status
    ON charter_revision(charter_id, status, revision_number DESC);
CREATE INDEX idx_charter_revision_university_year
    ON charter_revision(university_id, application_year, status);

CREATE TABLE charter_import_item (
    import_id             TEXT NOT NULL
                          REFERENCES charter_import_batch(import_id)
                          ON DELETE CASCADE,
    item_index            INTEGER NOT NULL CHECK (item_index >= 0),
    revision_id           UUID
                          REFERENCES charter_revision(revision_id)
                          ON DELETE RESTRICT,
    file_name             TEXT NOT NULL CHECK (btrim(file_name) <> ''),
    status                TEXT NOT NULL
                          CHECK (status IN (
                              'STAGED',
                              'UNVERIFIED_SOURCE',
                              'PARSING',
                              'PARSED',
                              'OCR_PENDING',
                              'EXTRACTING',
                              'REVIEW_READY',
                              'PUBLISHED',
                              'FAILED',
                              'VOIDED',
                              'SUPERSEDED'
                          )),
    error_code            TEXT NOT NULL DEFAULT '',
    error_message         TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (import_id, item_index),
    UNIQUE (import_id, file_name)
);

CREATE INDEX idx_charter_import_item_revision
    ON charter_import_item(revision_id);

CREATE TABLE charter_processing_artifact (
    revision_id           UUID NOT NULL
                          REFERENCES charter_revision(revision_id)
                          ON DELETE CASCADE,
    artifact_kind         TEXT NOT NULL
                          CHECK (artifact_kind IN (
                              'PARSED_TEXT',
                              'CHUNK_SET',
                              'RULE_EXTRACTION_BATCH'
                          )),
    artifact_id           TEXT NOT NULL CHECK (btrim(artifact_id) <> ''),
    content_sha256        CHAR(64) NOT NULL
                          CHECK (content_sha256 ~ '^[0-9a-f]{64}$'),
    payload               JSONB NOT NULL DEFAULT '{}'::jsonb
                          CHECK (jsonb_typeof(payload) = 'object'),
    text_content          TEXT,
    created_at            TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (revision_id, artifact_kind, artifact_id)
);

CREATE TABLE charter_import_event (
    event_id              BIGSERIAL PRIMARY KEY,
    import_id             TEXT NOT NULL
                          REFERENCES charter_import_batch(import_id)
                          ON DELETE CASCADE,
    revision_id           UUID
                          REFERENCES charter_revision(revision_id)
                          ON DELETE SET NULL,
    event_kind            TEXT NOT NULL
                          CHECK (event_kind IN (
                              'IMPORT_CREATED',
                              'FILE_STORED',
                              'VALIDATION_FAILED',
                              'PARSED',
                              'OCR_PENDING',
                              'EXTRACTION_STARTED',
                              'EXTRACTION_COMPLETED',
                              'EXTRACTION_FAILED',
                              'CORRECTED',
                              'VOIDED',
                              'SUPERSEDED',
                              'PUBLISHED'
                          )),
    actor                 TEXT NOT NULL CHECK (btrim(actor) <> ''),
    reason                TEXT NOT NULL DEFAULT '',
    payload               JSONB NOT NULL DEFAULT '{}'::jsonb
                          CHECK (jsonb_typeof(payload) = 'object'),
    occurred_at           TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

CREATE INDEX idx_charter_import_event_import
    ON charter_import_event(import_id, event_id);

CREATE TABLE release_charter_revision (
    release_id            TEXT NOT NULL
                          REFERENCES release(release_id)
                          ON DELETE CASCADE,
    revision_id           UUID NOT NULL
                          REFERENCES charter_revision(revision_id)
                          ON DELETE RESTRICT,
    created_at            TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (release_id, revision_id)
);

CREATE INDEX idx_release_charter_revision_revision
    ON release_charter_revision(revision_id);

COMMENT ON TABLE charter_import_batch IS
    '人工上传或批量导入的不可变章程处理记录；不是发布版本';
COMMENT ON TABLE charter_identity IS
    'V1 学校 + 报考年招生章程稳定身份；指向当前有效修订版';
COMMENT ON TABLE charter_revision IS
    '招生章程不可变修订版；文件、来源和适用域变化均创建新修订版';
COMMENT ON TABLE charter_import_item IS
    '导入批次内逐文件处理状态，用于部分失败和定向重试';
COMMENT ON TABLE charter_processing_artifact IS
    '解析文本、chunk 集合和规则抽取批次与章程修订版的绑定';
COMMENT ON TABLE release_charter_revision IS
    'release 绑定的章程修订版集合，供证据和在线规则追溯';
