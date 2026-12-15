-- 规则抽取轻量预筛的版本化配置、影子观察和质量门禁证据。

ALTER TABLE charter_rule_extraction_rollout_policy
    ADD COLUMN prefilter_mode TEXT NOT NULL DEFAULT 'DISABLED'
        CHECK (prefilter_mode IN ('DISABLED', 'SHADOW', 'ENABLED')),
    ADD COLUMN prefilter_prompt_version TEXT NOT NULL DEFAULT '',
    ADD COLUMN prefilter_schema_version TEXT NOT NULL DEFAULT '',
    ADD COLUMN prefilter_route_version TEXT NOT NULL DEFAULT '';

COMMENT ON COLUMN charter_rule_extraction_rollout_policy.prefilter_mode IS
    '轻量预筛模式；历史 rollout policy 与未显式配置的 worker 按 DISABLED 解释。';

CREATE TABLE charter_rule_extraction_prefilter_attestation (
    attestation_id             TEXT PRIMARY KEY
                               CHECK (btrim(attestation_id) <> ''),
    prefilter_version          TEXT NOT NULL
                               CHECK (btrim(prefilter_version) <> ''),
    prompt_version             TEXT NOT NULL
                               CHECK (btrim(prompt_version) <> ''),
    schema_version             TEXT NOT NULL
                               CHECK (btrim(schema_version) <> ''),
    route_version              TEXT NOT NULL
                               CHECK (btrim(route_version) <> ''),
    dataset_version            TEXT NOT NULL
                               CHECK (btrim(dataset_version) <> ''),
    dataset_sha256             CHAR(64) NOT NULL
                               CHECK (dataset_sha256 ~ '^[0-9a-f]{64}$'),
    source_snapshot_sha256     CHAR(64) NOT NULL
                               CHECK (source_snapshot_sha256 ~ '^[0-9a-f]{64}$'),
    report_sha256              CHAR(64) NOT NULL UNIQUE
                               CHECK (report_sha256 ~ '^[0-9a-f]{64}$'),
    zero_miss                  BOOLEAN NOT NULL,
    shadow_consistent          BOOLEAN NOT NULL,
    false_safe_skip_count      INTEGER NOT NULL
                               CHECK (false_safe_skip_count >= 0),
    missed_rule_count          INTEGER NOT NULL
                               CHECK (missed_rule_count >= 0),
    missed_evidence_count      INTEGER NOT NULL
                               CHECK (missed_evidence_count >= 0),
    gate_status                TEXT NOT NULL
                               CHECK (gate_status IN ('PASS', 'BLOCKED')),
    report                     JSONB NOT NULL
                               CHECK (jsonb_typeof(report) = 'object'),
    verified_by                TEXT NOT NULL
                               CHECK (btrim(verified_by) <> ''),
    verified_at                TIMESTAMPTZ NOT NULL
                               DEFAULT clock_timestamp(),
    CHECK (
        gate_status <> 'PASS'
        OR (
            zero_miss
            AND shadow_consistent
            AND false_safe_skip_count = 0
            AND missed_rule_count = 0
            AND missed_evidence_count = 0
        )
    )
);

CREATE FUNCTION reject_rule_prefilter_attestation_change()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'rule prefilter attestation is immutable'
        USING ERRCODE = '23514';
END
$$;

CREATE TRIGGER trg_rule_prefilter_attestation_immutable
    BEFORE UPDATE OR DELETE
    ON charter_rule_extraction_prefilter_attestation
    FOR EACH ROW
    EXECUTE FUNCTION reject_rule_prefilter_attestation_change();

CREATE TABLE rule_extraction_prefilter_observation (
    batch_id                    UUID NOT NULL,
    unit_id                     TEXT NOT NULL,
    prefilter_policy_version    TEXT NOT NULL DEFAULT '',
    prefilter_mode              TEXT NOT NULL
                                CHECK (
                                    prefilter_mode IN (
                                        'DISABLED',
                                        'SHADOW',
                                        'ENABLED'
                                    )
                                ),
    prefilter_version           TEXT NOT NULL
                                CHECK (btrim(prefilter_version) <> ''),
    proposed_route              TEXT NOT NULL
                                CHECK (
                                    proposed_route IN (
                                        '',
                                        'EXTRACT',
                                        'SAFE_SKIP'
                                    )
                                ),
    effective_route             TEXT NOT NULL
                                CHECK (
                                    effective_route IN (
                                        'EXTRACT',
                                        'SAFE_SKIP'
                                    )
                                ),
    confidence                  DOUBLE PRECISION
                                CHECK (
                                    confidence IS NULL
                                    OR confidence BETWEEN 0 AND 1
                                ),
    reason_code                 TEXT NOT NULL DEFAULT '',
    safe_skip_eligible          BOOLEAN NOT NULL DEFAULT FALSE,
    forced_main_reason          TEXT NOT NULL DEFAULT '',
    observed_at                 TIMESTAMPTZ NOT NULL
                                DEFAULT clock_timestamp(),
    PRIMARY KEY (batch_id, unit_id),
    FOREIGN KEY (batch_id, unit_id)
        REFERENCES rule_source_unit(batch_id, unit_id)
        ON DELETE CASCADE
);

CREATE FUNCTION reject_rule_prefilter_observation_change()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'rule prefilter observation is immutable'
        USING ERRCODE = '23514';
END
$$;

CREATE TRIGGER trg_rule_prefilter_observation_immutable
    BEFORE UPDATE ON rule_extraction_prefilter_observation
    FOR EACH ROW
    EXECUTE FUNCTION reject_rule_prefilter_observation_change();

COMMENT ON TABLE charter_rule_extraction_prefilter_attestation IS
    '复用既有 golden set/影子评测产生的不可变预筛质量证明；不是规则批准。';
COMMENT ON TABLE rule_extraction_prefilter_observation IS
    '影子模式逐来源单元预筛路由记录；不等于最终覆盖账本处置。';
