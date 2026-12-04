-- 正常 CLEAN 省份投影的风险抽样；异常和高风险投影不进入抽样旁路。

CREATE TABLE IF NOT EXISTS rule_binding_sample (
    sample_id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    binding_id          UUID NOT NULL
                        REFERENCES rule_template_plan_binding(binding_id)
                        ON DELETE CASCADE,
    release_id          TEXT NOT NULL REFERENCES release(release_id),
    template_id         TEXT NOT NULL,
    province            TEXT NOT NULL CHECK (btrim(province) <> ''),
    application_year    INTEGER NOT NULL CHECK (application_year > 0),
    category            TEXT NOT NULL CHECK (btrim(category) <> ''),
    batch               TEXT NOT NULL CHECK (btrim(batch) <> ''),
    projection_sha256   CHAR(64) NOT NULL
                        CHECK (projection_sha256 ~ '^[0-9a-f]{64}$'),
    policy_version      TEXT NOT NULL CHECK (btrim(policy_version) <> ''),
    status              TEXT NOT NULL DEFAULT 'PENDING'
                        CHECK (status IN ('PENDING', 'PASSED', 'FAILED')),
    reviewed_by         TEXT,
    review_reason       TEXT NOT NULL DEFAULT '',
    created_at          TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    reviewed_at         TIMESTAMPTZ,
    UNIQUE (binding_id, projection_sha256),
    CHECK (
        (status = 'PENDING'
         AND reviewed_by IS NULL
         AND reviewed_at IS NULL
         AND review_reason = '')
        OR
        (status IN ('PASSED', 'FAILED')
         AND reviewed_by IS NOT NULL
         AND btrim(reviewed_by) <> ''
         AND reviewed_at IS NOT NULL)
    )
);

CREATE INDEX IF NOT EXISTS idx_rule_binding_sample_release
    ON rule_binding_sample(
        release_id, province, application_year, status, created_at
    );

COMMENT ON TABLE rule_binding_sample IS
    '普通 CLEAN 省份投影的分层风险抽样；异常和高风险投影必须直接人工处理';
