-- ADR-0102：仅由 UNRESOLVED 类别触发的学校官方招生目录发现任务。

ALTER TABLE school_major_directory_snapshot
    ADD COLUMN source_kind TEXT NOT NULL DEFAULT 'MANUAL_UPLOAD'
        CHECK (source_kind IN ('MANUAL_UPLOAD', 'AUTO_DISCOVERY')),
    ADD COLUMN http_metadata JSONB NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(http_metadata) = 'object');

COMMENT ON COLUMN school_major_directory_snapshot.source_kind IS
    '人工上传或受控自动发现';
COMMENT ON COLUMN school_major_directory_snapshot.http_metadata IS
    '自动抓取的请求/跳转/状态/响应头等 HTTP 元数据；人工上传为空对象';

CREATE TABLE major_category_discovery_job (
    job_id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    university_id          BIGINT NOT NULL REFERENCES university(id),
    application_year       INTEGER NOT NULL CHECK (application_year > 0),
    source_revision_id     UUID REFERENCES charter_revision(revision_id),
    trigger_class_names    TEXT[] NOT NULL DEFAULT ARRAY[]::TEXT[]
                           CHECK (cardinality(trigger_class_names) > 0),
    status                 TEXT NOT NULL DEFAULT 'QUEUED'
                           CHECK (status IN (
                               'QUEUED',
                               'RUNNING',
                               'RETRY_WAIT',
                               'SUCCEEDED',
                               'NEEDS_MATERIAL'
                           )),
    attempt_count          INTEGER NOT NULL DEFAULT 0
                           CHECK (attempt_count >= 0),
    max_attempts           INTEGER NOT NULL DEFAULT 3
                           CHECK (max_attempts BETWEEN 1 AND 10),
    progress_stage         TEXT NOT NULL DEFAULT 'QUEUED'
                           CHECK (btrim(progress_stage) <> ''),
    progress_detail        TEXT NOT NULL DEFAULT '',
    source_candidates      JSONB NOT NULL DEFAULT '[]'::jsonb
                           CHECK (jsonb_typeof(source_candidates) = 'array'),
    attempt_history        JSONB NOT NULL DEFAULT '[]'::jsonb
                           CHECK (jsonb_typeof(attempt_history) = 'array'),
    last_error_kind        TEXT NOT NULL DEFAULT '',
    last_error_code        TEXT NOT NULL DEFAULT '',
    error_message          TEXT NOT NULL DEFAULT '',
    last_http_status       INTEGER
                           CHECK (
                               last_http_status IS NULL
                               OR last_http_status BETWEEN 100 AND 599
                           ),
    http_metadata          JSONB NOT NULL DEFAULT '{}'::jsonb
                           CHECK (jsonb_typeof(http_metadata) = 'object'),
    result_json            JSONB NOT NULL DEFAULT '{}'::jsonb
                           CHECK (jsonb_typeof(result_json) = 'object'),
    next_attempt_at        TIMESTAMPTZ,
    lease_owner            TEXT NOT NULL DEFAULT '',
    lease_epoch            INTEGER NOT NULL DEFAULT 0
                           CHECK (lease_epoch >= 0),
    lease_expires_at       TIMESTAMPTZ,
    heartbeat_at           TIMESTAMPTZ,
    deadline_at            TIMESTAMPTZ,
    snapshot_id            UUID
                           REFERENCES school_major_directory_snapshot(
                               snapshot_id
                           ),
    extraction_run_id      UUID
                           REFERENCES school_major_directory_extraction_run(
                               run_id
                           ),
    resolution_mode        TEXT NOT NULL DEFAULT ''
                           CHECK (resolution_mode IN (
                               '',
                               'AUTO_DISCOVERY',
                               'MANUAL_UPLOAD'
                           )),
    requeued_rule_set_count INTEGER NOT NULL DEFAULT 0
                           CHECK (requeued_rule_set_count >= 0),
    force_refresh          BOOLEAN NOT NULL DEFAULT FALSE,
    created_by             TEXT NOT NULL CHECK (btrim(created_by) <> ''),
    updated_by             TEXT NOT NULL DEFAULT '',
    created_at             TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    updated_at             TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    started_at             TIMESTAMPTZ,
    completed_at           TIMESTAMPTZ,
    UNIQUE (university_id, application_year),
    CHECK (
        (status IN ('QUEUED', 'RUNNING', 'RETRY_WAIT')
         AND completed_at IS NULL)
        OR
        (status IN ('SUCCEEDED', 'NEEDS_MATERIAL')
         AND completed_at IS NOT NULL)
    ),
    CHECK (
        (snapshot_id IS NULL AND extraction_run_id IS NULL)
        OR
        (snapshot_id IS NOT NULL AND extraction_run_id IS NOT NULL)
    )
);

CREATE INDEX idx_major_category_discovery_job_claim
    ON major_category_discovery_job(
        status, next_attempt_at, lease_expires_at, created_at
    );

CREATE INDEX idx_major_category_discovery_job_scope
    ON major_category_discovery_job(
        university_id, application_year, status
    );

CREATE TABLE major_category_discovery_job_event (
    event_id          BIGSERIAL PRIMARY KEY,
    job_id            UUID NOT NULL
                      REFERENCES major_category_discovery_job(job_id)
                      ON DELETE CASCADE,
    action            TEXT NOT NULL CHECK (action IN (
                              'TRIGGERED',
                              'RETRIED',
                              'AUTO_SUCCEEDED',
                              'AUTO_RETRY_WAIT',
                              'AUTO_NEEDS_MATERIAL',
                              'MANUAL_SUCCEEDED',
                              'MANUAL_NEEDS_REVIEW'
                          )),
    actor_id          TEXT NOT NULL CHECK (btrim(actor_id) <> ''),
    note              TEXT NOT NULL DEFAULT '',
    idempotency_key   TEXT NOT NULL CHECK (btrim(idempotency_key) <> ''),
    created_at        TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (job_id, idempotency_key)
);

COMMENT ON TABLE major_category_discovery_job IS
    '同一学校年度唯一的按需官方招生目录发现任务；失败按租约重试，耗尽后转人工补充材料。';
COMMENT ON TABLE major_category_discovery_job_event IS
    '人工重试、上传回退和自动处理结果的可追溯幂等事件。';
