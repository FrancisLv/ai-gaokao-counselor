-- 规则抽取 policy 的模型/Skill 身份与预筛证据引用。

BEGIN;

ALTER TABLE charter_rule_extraction_rollout_policy
    ADD COLUMN IF NOT EXISTS model_id TEXT NOT NULL DEFAULT '';

ALTER TABLE charter_rule_extraction_rollout_policy
    ADD COLUMN IF NOT EXISTS extraction_skill_sha256 CHAR(64) NOT NULL
        DEFAULT '0000000000000000000000000000000000000000000000000000000000000000'
        CHECK (extraction_skill_sha256 ~ '^[0-9a-f]{64}$');

ALTER TABLE charter_rule_extraction_rollout_policy
    DISABLE TRIGGER trg_charter_rule_rollout_policy_immutable;

UPDATE charter_rule_extraction_rollout_policy policy
SET model_id = batch.model_id,
    extraction_skill_sha256 = COALESCE(
        (
            SELECT checkpoint.extraction_skill_sha256
            FROM rule_extraction_batch_checkpoint checkpoint
            WHERE checkpoint.batch_id = batch.batch_id
            ORDER BY checkpoint.initial_batch_index
            LIMIT 1
        ),
        policy.extraction_skill_sha256
    )
FROM rule_extraction_batch batch
WHERE batch.batch_id = policy.shadow_batch_id
  AND policy.model_id = ''
  AND policy.extraction_skill_sha256 = repeat('0', 64);

UPDATE charter_rule_extraction_rollout_policy
SET shadow_batch_id = NULL,
    shadow_review_sha256 = repeat('0', 64)
WHERE eval_run_identity->>'kind' = 'CONCURRENCY_ACCEPTANCE';

ALTER TABLE charter_rule_extraction_rollout_policy
    ENABLE TRIGGER trg_charter_rule_rollout_policy_immutable;

COMMENT ON COLUMN charter_rule_extraction_rollout_policy.model_id IS
    '该 policy 绑定的规则抽取模型身份；历史 policy 为空字符串表示未记录。';
COMMENT ON COLUMN charter_rule_extraction_rollout_policy.extraction_skill_sha256 IS
    '该 policy 绑定的抽取 Skill 内容哈希；全零表示历史 policy 未记录。';

ALTER TABLE charter_rule_extraction_prefilter_attestation
    ADD COLUMN eval_attestation_id TEXT
        REFERENCES charter_rule_extraction_eval_attestation(
            eval_attestation_id
        )
        ON DELETE RESTRICT,
    ADD COLUMN shadow_review_id TEXT
        REFERENCES charter_rule_extraction_shadow_attestation(
            shadow_review_id
        )
        ON DELETE RESTRICT;

ALTER TABLE charter_rule_extraction_prefilter_attestation
    ADD CONSTRAINT charter_rule_prefilter_pass_has_existing_evidence
    CHECK (
        gate_status <> 'PASS'
        OR (
            eval_attestation_id IS NOT NULL
            AND shadow_review_id IS NOT NULL
        )
    );

COMMENT ON COLUMN
    charter_rule_extraction_prefilter_attestation.eval_attestation_id
    IS '预筛质量证明引用的既有 golden set 评测证明。';
COMMENT ON COLUMN
    charter_rule_extraction_prefilter_attestation.shadow_review_id
    IS '预筛质量证明引用的既有真实影子批次证明。';

ALTER TABLE rule_extraction_prefilter_observation
    RENAME COLUMN forced_main_reason TO effective_reason;

COMMENT ON COLUMN rule_extraction_prefilter_observation.effective_reason IS
    '最终生效路由原因：硬提示、上下文、范围边界、歧义、低置信、影子或模型路由。';

COMMIT;
