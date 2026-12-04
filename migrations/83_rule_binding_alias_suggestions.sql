-- LLM 专业映射建议只供数据治理员复核，不直接修改省份投影。

CREATE TABLE IF NOT EXISTS rule_binding_alias_suggestion (
    suggestion_id       UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    cluster_id          TEXT NOT NULL
                        REFERENCES rule_binding_exception_cluster(cluster_id)
                        ON DELETE CASCADE,
    source_major_name   TEXT NOT NULL CHECK (btrim(source_major_name) <> ''),
    target_major_name   TEXT NOT NULL DEFAULT '',
    target_major_group  TEXT NOT NULL DEFAULT '',
    target_major_code   TEXT NOT NULL DEFAULT '',
    rationale           TEXT NOT NULL CHECK (btrim(rationale) <> ''),
    model_id            TEXT NOT NULL CHECK (btrim(model_id) <> ''),
    prompt_template_key TEXT NOT NULL CHECK (btrim(prompt_template_key) <> ''),
    prompt_template_version TEXT NOT NULL CHECK (btrim(prompt_template_version) <> ''),
    response_schema_key TEXT NOT NULL CHECK (btrim(response_schema_key) <> ''),
    response_schema_version TEXT NOT NULL CHECK (btrim(response_schema_version) <> ''),
    input_sha256        CHAR(64) NOT NULL CHECK (input_sha256 ~ '^[0-9a-f]{64}$'),
    status              TEXT NOT NULL DEFAULT 'PENDING'
                        CHECK (status IN (
                            'PENDING',
                            'ACCEPTED',
                            'REJECTED',
                            'SUPERSEDED'
                        )),
    reviewed_by         TEXT,
    reviewed_at         TIMESTAMPTZ,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (cluster_id, input_sha256),
    CHECK (
        (status = 'PENDING' AND reviewed_by IS NULL AND reviewed_at IS NULL)
        OR
        (status <> 'PENDING'
         AND reviewed_by IS NOT NULL
         AND btrim(reviewed_by) <> ''
         AND reviewed_at IS NOT NULL)
    )
);

CREATE INDEX IF NOT EXISTS idx_rule_binding_alias_suggestion_cluster
    ON rule_binding_alias_suggestion(cluster_id, status, created_at DESC);

COMMENT ON TABLE rule_binding_alias_suggestion IS
    'LLM 只提出专业映射建议；接受或拒绝由数据治理员处理，不能直接改变可执行投影';
