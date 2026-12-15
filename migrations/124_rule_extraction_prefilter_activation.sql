-- 预筛安全跳过的质量证明绑定、检查点观察与覆盖处置追溯。

ALTER TABLE rule_extraction_batch_checkpoint
    ADD COLUMN prefilter_observations JSONB NOT NULL
        DEFAULT '[]'::jsonb
        CHECK (jsonb_typeof(prefilter_observations) = 'array');

COMMENT ON COLUMN rule_extraction_batch_checkpoint.prefilter_observations
    IS '该原始批次内来源单元的预筛路由观察；用于同批次恢复，不替代最终覆盖账本。';

ALTER TABLE charter_rule_extraction_rollout_policy
    ADD COLUMN prefilter_attestation_id TEXT
        REFERENCES charter_rule_extraction_prefilter_attestation(
            attestation_id
        )
        ON DELETE RESTRICT;

ALTER TABLE charter_rule_extraction_rollout_policy
    ADD CONSTRAINT charter_rule_prefilter_enabled_attestation
    CHECK (
        prefilter_mode <> 'ENABLED'
        OR prefilter_attestation_id IS NOT NULL
    );

COMMENT ON COLUMN
    charter_rule_extraction_rollout_policy.prefilter_attestation_id
    IS 'ENABLED 预筛所引用的不可变零漏抽与影子一致性证明；其他模式为空。';

ALTER TABLE rule_extraction_prefilter_observation
    ADD COLUMN prefilter_attestation_id TEXT
        REFERENCES charter_rule_extraction_prefilter_attestation(
            attestation_id
        )
        ON DELETE RESTRICT;

ALTER TABLE rule_extraction_prefilter_observation
    ADD CONSTRAINT rule_prefilter_safe_skip_requires_gate
    CHECK (
        effective_route <> 'SAFE_SKIP'
        OR (
            prefilter_mode = 'ENABLED'
            AND safe_skip_eligible
            AND prefilter_attestation_id IS NOT NULL
        )
    );

CREATE INDEX idx_rule_extraction_prefilter_observation_skip
    ON rule_extraction_prefilter_observation(
        batch_id,
        prefilter_attestation_id
    )
    WHERE effective_route = 'SAFE_SKIP';

COMMENT ON COLUMN
    rule_extraction_prefilter_observation.prefilter_attestation_id
    IS '产生安全跳过时使用的不可变预筛质量证明；主模型回退可以为空。';
