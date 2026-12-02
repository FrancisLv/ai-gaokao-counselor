-- 将跨学校重复出现的计划映射问题聚合为稳定异常簇。

CREATE TABLE IF NOT EXISTS rule_binding_exception_cluster (
    cluster_id               TEXT PRIMARY KEY
                             CHECK (cluster_id ~ '^binding_exception_[0-9a-f]{24}$'),
    release_id               TEXT NOT NULL REFERENCES release(release_id),
    province                 TEXT NOT NULL CHECK (btrim(province) <> ''),
    application_year         INTEGER NOT NULL CHECK (application_year > 0),
    category                 TEXT NOT NULL CHECK (btrim(category) <> ''),
    batch                    TEXT NOT NULL CHECK (btrim(batch) <> ''),
    kind                     TEXT NOT NULL CHECK (kind IN (
                                 'MISSING_MAJOR',
                                 'AMBIGUOUS_MAJOR',
                                 'UNKNOWN_CATEGORY',
                                 'UNKNOWN_BATCH'
                             )),
    source_major_name        TEXT NOT NULL CHECK (btrim(source_major_name) <> ''),
    adapter_version          TEXT NOT NULL CHECK (btrim(adapter_version) <> ''),
    adapter_sha256           CHAR(64) NOT NULL
                             CHECK (adapter_sha256 ~ '^[0-9a-f]{64}$'),
    status                   TEXT NOT NULL DEFAULT 'OPEN'
                             CHECK (status IN ('OPEN', 'RESOLVED', 'DISMISSED')),
    created_at               TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at               TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_rule_binding_exception_scope
    ON rule_binding_exception_cluster(
        release_id, province, application_year, category, batch, kind, status
    );

CREATE TABLE IF NOT EXISTS rule_binding_exception_member (
    cluster_id               TEXT NOT NULL
                             REFERENCES rule_binding_exception_cluster(cluster_id)
                             ON DELETE CASCADE,
    binding_id               UUID NOT NULL
                             REFERENCES rule_template_plan_binding(binding_id)
                             ON DELETE CASCADE,
    created_at               TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (cluster_id, binding_id)
);

CREATE INDEX IF NOT EXISTS idx_rule_binding_exception_member_binding
    ON rule_binding_exception_member(binding_id);
