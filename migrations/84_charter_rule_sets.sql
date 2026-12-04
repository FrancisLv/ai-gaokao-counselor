-- 章程级规则集批准与批准后的省份投影任务。

CREATE TABLE IF NOT EXISTS charter_rule_set (
    rule_set_id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    batch_id                UUID NOT NULL
                            REFERENCES rule_extraction_batch(batch_id)
                            ON DELETE CASCADE,
    doc_id                  TEXT NOT NULL CHECK (btrim(doc_id) <> ''),
    revision                INTEGER NOT NULL CHECK (revision > 0),
    status                  TEXT NOT NULL DEFAULT 'PROJECTING'
                            CHECK (status IN (
                                'PROJECTING',
                                'REVIEW_READY',
                                'PUBLISHED',
                                'FAILED',
                                'STALE'
                            )),
    selected_provinces      TEXT[] NOT NULL
                            CHECK (cardinality(selected_provinces) > 0),
    rule_count              INTEGER NOT NULL CHECK (rule_count > 0),
    rules_sha256            CHAR(64) NOT NULL
                            CHECK (rules_sha256 ~ '^[0-9a-f]{64}$'),
    source_snapshot_sha256  CHAR(64) NOT NULL
                            CHECK (source_snapshot_sha256 ~ '^[0-9a-f]{64}$'),
    approved_by             TEXT NOT NULL CHECK (btrim(approved_by) <> ''),
    approved_at             TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    error_message           TEXT NOT NULL DEFAULT '',
    created_at              TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (batch_id, doc_id, revision),
    UNIQUE (rule_set_id, batch_id, doc_id)
);

CREATE INDEX IF NOT EXISTS idx_charter_rule_set_latest
    ON charter_rule_set(batch_id, doc_id, revision DESC);

CREATE TABLE IF NOT EXISTS charter_rule_set_candidate (
    rule_set_id             UUID NOT NULL
                            REFERENCES charter_rule_set(rule_set_id)
                            ON DELETE CASCADE,
    candidate_id            UUID NOT NULL
                            REFERENCES rule_extraction_candidate(candidate_id)
                            ON DELETE CASCADE,
    PRIMARY KEY (rule_set_id, candidate_id)
);

CREATE TABLE IF NOT EXISTS charter_rule_projection_job (
    job_id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    rule_set_id             UUID NOT NULL UNIQUE
                            REFERENCES charter_rule_set(rule_set_id)
                            ON DELETE CASCADE,
    status                  TEXT NOT NULL DEFAULT 'QUEUED'
                            CHECK (status IN (
                                'QUEUED',
                                'RUNNING',
                                'SUCCEEDED',
                                'FAILED'
                            )),
    attempt_count           INTEGER NOT NULL DEFAULT 0
                            CHECK (attempt_count >= 0),
    result_json             JSONB NOT NULL DEFAULT '{}'::JSONB
                            CHECK (jsonb_typeof(result_json) = 'object'),
    error_message           TEXT NOT NULL DEFAULT '',
    started_at              TIMESTAMPTZ,
    completed_at            TIMESTAMPTZ,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

CREATE INDEX IF NOT EXISTS idx_charter_rule_projection_job_status
    ON charter_rule_projection_job(status, created_at);

COMMENT ON TABLE charter_rule_set IS
    '同一份章程经人工完整确认后一次批准的规则集合，省份集合由审核员显式选择。';
COMMENT ON TABLE charter_rule_projection_job IS
    '章程级批准后异步生成所选省份投影的任务。';
