-- 省份激活保存 release 全量规则集和最终执行快照清单。

UPDATE rule_province_activation
SET status = 'SUSPENDED',
    activated_at = NULL,
    activated_by = NULL,
    suspended_at = COALESCE(suspended_at, clock_timestamp()),
    activation_reason = 'ACTIVATION_MANIFEST_REQUIRED',
    updated_at = clock_timestamp()
WHERE status = 'ACTIVE';

ALTER TABLE rule_province_activation
    ADD COLUMN IF NOT EXISTS manifest_sha256 CHAR(64) NOT NULL
        DEFAULT repeat('0', 64),
    ADD COLUMN IF NOT EXISTS manifest JSONB NOT NULL
        DEFAULT '{}'::JSONB,
    ADD COLUMN IF NOT EXISTS rule_set_ids TEXT[] NOT NULL
        DEFAULT ARRAY[]::TEXT[],
    ADD COLUMN IF NOT EXISTS rule_version_keys TEXT[] NOT NULL
        DEFAULT ARRAY[]::TEXT[],
    ADD COLUMN IF NOT EXISTS execution_snapshot_sha256s TEXT[] NOT NULL
        DEFAULT ARRAY[]::TEXT[];

ALTER TABLE rule_province_activation
    DROP CONSTRAINT IF EXISTS rule_province_activation_manifest_hash_check;
ALTER TABLE rule_province_activation
    ADD CONSTRAINT rule_province_activation_manifest_hash_check
    CHECK (manifest_sha256 ~ '^[0-9a-f]{64}$');

ALTER TABLE rule_province_activation
    DROP CONSTRAINT IF EXISTS rule_province_activation_manifest_shape_check;
ALTER TABLE rule_province_activation
    ADD CONSTRAINT rule_province_activation_manifest_shape_check
    CHECK (jsonb_typeof(manifest) = 'object');

ALTER TABLE rule_province_activation
    DROP CONSTRAINT IF EXISTS rule_province_activation_active_manifest_check;
ALTER TABLE rule_province_activation
    ADD CONSTRAINT rule_province_activation_active_manifest_check
    CHECK (
        status <> 'ACTIVE'
        OR (
            manifest_sha256 <> repeat('0', 64)
            AND cardinality(rule_set_ids) > 0
            AND cardinality(execution_snapshot_sha256s) > 0
        )
    );

COMMENT ON COLUMN rule_province_activation.manifest IS
    '激活时固定的规则集、执行快照、规则版本、计划、适配器、别名、复核和抽样证明';
