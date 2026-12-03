-- 规则模板适用范围、确定性省份投影质量与省份激活状态。

ALTER TABLE rule_template
    ADD COLUMN IF NOT EXISTS applicability_mode TEXT NOT NULL
        DEFAULT 'ALL_PLAN_PROVINCES',
    ADD COLUMN IF NOT EXISTS applicable_provinces TEXT[] NOT NULL
        DEFAULT ARRAY[]::TEXT[],
    ADD COLUMN IF NOT EXISTS excluded_provinces TEXT[] NOT NULL
        DEFAULT ARRAY[]::TEXT[];

ALTER TABLE rule_template
    DROP CONSTRAINT IF EXISTS rule_template_applicability_check;
ALTER TABLE rule_template
    ADD CONSTRAINT rule_template_applicability_check
    CHECK (
        (
            applicability_mode = 'ALL_PLAN_PROVINCES'
            AND cardinality(applicable_provinces) = 0
            AND cardinality(excluded_provinces) = 0
        )
        OR
        (
            applicability_mode = 'LISTED_PROVINCES'
            AND cardinality(applicable_provinces) > 0
            AND cardinality(excluded_provinces) = 0
        )
        OR
        (
            applicability_mode = 'EXCLUDED_PROVINCES'
            AND cardinality(applicable_provinces) = 0
            AND cardinality(excluded_provinces) > 0
        )
    );

ALTER TABLE rule_template
    DROP CONSTRAINT IF EXISTS rule_template_applicability_array_check;
ALTER TABLE rule_template
    ADD CONSTRAINT rule_template_applicability_array_check
    CHECK (
        array_position(applicable_provinces, '') IS NULL
        AND array_position(excluded_provinces, '') IS NULL
    );

ALTER TABLE rule_template_plan_binding
    ADD COLUMN IF NOT EXISTS plan_snapshot_sha256 CHAR(64),
    ADD COLUMN IF NOT EXISTS dependency_sha256 CHAR(64),
    ADD COLUMN IF NOT EXISTS projection_sha256 CHAR(64),
    ADD COLUMN IF NOT EXISTS quality_status TEXT NOT NULL DEFAULT 'PENDING',
    ADD COLUMN IF NOT EXISTS sample_status TEXT NOT NULL DEFAULT 'NOT_REQUIRED',
    ADD COLUMN IF NOT EXISTS blocking_reason TEXT NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS projected_at TIMESTAMPTZ;

ALTER TABLE rule_template_plan_binding
    DROP CONSTRAINT IF EXISTS rule_template_binding_hash_check;
ALTER TABLE rule_template_plan_binding
    ADD CONSTRAINT rule_template_binding_hash_check
    CHECK (
        (plan_snapshot_sha256 IS NULL OR plan_snapshot_sha256 ~ '^[0-9a-f]{64}$')
        AND (dependency_sha256 IS NULL OR dependency_sha256 ~ '^[0-9a-f]{64}$')
        AND (projection_sha256 IS NULL OR projection_sha256 ~ '^[0-9a-f]{64}$')
    );

ALTER TABLE rule_template_plan_binding
    DROP CONSTRAINT IF EXISTS rule_template_binding_quality_check;
ALTER TABLE rule_template_plan_binding
    ADD CONSTRAINT rule_template_binding_quality_check
    CHECK (
        quality_status IN (
            'PENDING',
            'CLEAN',
            'HIGH_RISK',
            'EXCEPTION',
            'STALE'
        )
    );

ALTER TABLE rule_template_plan_binding
    DROP CONSTRAINT IF EXISTS rule_template_binding_sample_check;
ALTER TABLE rule_template_plan_binding
    ADD CONSTRAINT rule_template_binding_sample_check
    CHECK (
        sample_status IN (
            'NOT_REQUIRED',
            'PENDING',
            'PASSED',
            'FAILED'
        )
    );

CREATE INDEX IF NOT EXISTS idx_rule_template_binding_quality
    ON rule_template_plan_binding(
        release_id, province, application_year, quality_status
    );

CREATE TABLE IF NOT EXISTS rule_province_activation (
    release_id               TEXT NOT NULL REFERENCES release(release_id),
    province                 TEXT NOT NULL CHECK (btrim(province) <> ''),
    application_year         INTEGER NOT NULL CHECK (application_year > 0),
    status                   TEXT NOT NULL DEFAULT 'PENDING'
                             CHECK (status IN (
                                 'PENDING',
                                 'ACTIVE',
                                 'SUSPENDED'
                             )),
    adapter_version          TEXT,
    adapter_sha256           CHAR(64)
                             CHECK (
                                 adapter_sha256 IS NULL
                                 OR adapter_sha256 ~ '^[0-9a-f]{64}$'
                             ),
    plan_snapshot_sha256     CHAR(64)
                             CHECK (
                                 plan_snapshot_sha256 IS NULL
                                 OR plan_snapshot_sha256 ~ '^[0-9a-f]{64}$'
                             ),
    activated_by             TEXT,
    activation_reason        TEXT NOT NULL DEFAULT '',
    activated_at             TIMESTAMPTZ,
    suspended_at             TIMESTAMPTZ,
    updated_at               TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (release_id, province, application_year),
    CHECK (
        (adapter_version IS NULL AND adapter_sha256 IS NULL)
        OR
        (
            adapter_version IS NOT NULL
            AND btrim(adapter_version) <> ''
            AND adapter_sha256 IS NOT NULL
        )
    ),
    CHECK (
        (status = 'ACTIVE'
         AND activated_by IS NOT NULL
         AND btrim(activated_by) <> ''
         AND activated_at IS NOT NULL)
        OR
        (status <> 'ACTIVE' AND activated_at IS NULL)
    )
);

COMMENT ON COLUMN rule_template.applicability_mode IS
    'ALL_PLAN_PROVINCES / LISTED_PROVINCES / EXCLUDED_PROVINCES';
COMMENT ON COLUMN rule_template_plan_binding.quality_status IS
    '确定性投影质量：PENDING / CLEAN / HIGH_RISK / EXCEPTION / STALE';
COMMENT ON COLUMN rule_template_plan_binding.sample_status IS
    '普通 CLEAN 投影的抽样状态；异常和高风险不走抽样旁路';
COMMENT ON TABLE rule_province_activation IS
    '统一 release 内各计划省份的独立规则激活状态，不替代规则模板语义审核';
