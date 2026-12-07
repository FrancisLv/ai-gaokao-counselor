-- 章程规则抽取的版本化 rollout policy；只决定后续新批次，不改历史批次或 release。

ALTER TABLE rule_extraction_batch
    ADD COLUMN rollout_policy_version TEXT,
    ADD COLUMN rollout_role TEXT NOT NULL DEFAULT 'CONTROL'
        CHECK (rollout_role IN ('CONTROL', 'CANDIDATE', 'SHADOW')),
    ADD COLUMN shadow_of_batch_id UUID
        REFERENCES rule_extraction_batch(batch_id)
        ON DELETE RESTRICT;

ALTER TABLE rule_extraction_batch
    ADD CONSTRAINT rule_extraction_batch_shadow_lineage
    CHECK (
        (rollout_role = 'SHADOW' AND shadow_of_batch_id IS NOT NULL)
        OR (rollout_role <> 'SHADOW' AND shadow_of_batch_id IS NULL)
    );

CREATE TABLE charter_rule_extraction_rollout_policy (
    policy_version                  TEXT PRIMARY KEY
                                    CHECK (btrim(policy_version) <> ''),
    mode                            TEXT NOT NULL
                                    CHECK (mode IN (
                                        'LEGACY',
                                        'SHADOW',
                                        'SOURCE_UNIT'
                                    )),
    extraction_version              TEXT NOT NULL
                                    CHECK (btrim(extraction_version) <> ''),
    prompt_version                  TEXT NOT NULL,
    schema_version                  TEXT NOT NULL,
    unitization_version             TEXT NOT NULL,
    hard_cue_inventory_version      TEXT NOT NULL,
    effective_from                  TIMESTAMPTZ NOT NULL
                                    DEFAULT clock_timestamp(),
    activated_by                    TEXT NOT NULL
                                    CHECK (btrim(activated_by) <> ''),
    eval_run_identity               JSONB NOT NULL
                                    CHECK (
                                        jsonb_typeof(eval_run_identity) =
                                        'object'
                                    ),
    eval_dataset_version            TEXT NOT NULL,
    eval_dataset_sha256             CHAR(64) NOT NULL
                                    CHECK (
                                        eval_dataset_sha256
                                        ~ '^[0-9a-f]{64}$'
                                    ),
    shadow_batch_id                 UUID
                                    REFERENCES rule_extraction_batch(batch_id)
                                    ON DELETE RESTRICT,
    shadow_review_sha256            CHAR(64) NOT NULL
                                    CHECK (
                                        shadow_review_sha256
                                        ~ '^[0-9a-f]{64}$'
                                    ),
    predecessor_policy_version      TEXT
                                    REFERENCES
                                    charter_rule_extraction_rollout_policy(
                                        policy_version
                                    )
                                    ON DELETE RESTRICT,
    status                          TEXT NOT NULL
                                    CHECK (status IN (
                                        'ACTIVE',
                                        'SUPERSEDED',
                                        'REVOKED'
                                    )),
    created_at                      TIMESTAMPTZ NOT NULL
                                    DEFAULT clock_timestamp(),
    CHECK (predecessor_policy_version IS NULL
           OR predecessor_policy_version <> policy_version)
);

CREATE UNIQUE INDEX idx_charter_rule_rollout_one_active
    ON charter_rule_extraction_rollout_policy(status)
    WHERE status = 'ACTIVE';

CREATE FUNCTION guard_charter_rule_rollout_policy_change()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    IF OLD.status = 'ACTIVE'
       AND NEW.status IN ('SUPERSEDED', 'REVOKED')
       AND (to_jsonb(OLD) - 'status') = (to_jsonb(NEW) - 'status') THEN
        RETURN NEW;
    END IF;
    RAISE EXCEPTION 'charter rule extraction rollout policy is immutable'
        USING ERRCODE = '23514';
END
$$;

CREATE TRIGGER trg_charter_rule_rollout_policy_immutable
    BEFORE UPDATE ON charter_rule_extraction_rollout_policy
    FOR EACH ROW
    EXECUTE FUNCTION guard_charter_rule_rollout_policy_change();

COMMENT ON TABLE charter_rule_extraction_rollout_policy IS
    '不可变 rollout policy；切换只影响之后创建的新抽取批次，回退创建新 policy。';
