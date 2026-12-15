-- 规则抽取原始批次检查点；只用于同批次续跑与进度读取，不是跨任务缓存。

CREATE TABLE rule_extraction_batch_plan (
    batch_id               UUID NOT NULL
                           REFERENCES rule_extraction_batch(batch_id)
                           ON DELETE CASCADE,
    source_revision_id     UUID NOT NULL
                           REFERENCES charter_revision(revision_id)
                           ON DELETE RESTRICT,
    identity_sha256        CHAR(64) NOT NULL
                           CHECK (identity_sha256 ~ '^[0-9a-f]{64}$'),
    context_sha256         CHAR(64) NOT NULL
                           CHECK (context_sha256 ~ '^[0-9a-f]{64}$'),
    total_batches          INTEGER NOT NULL CHECK (total_batches >= 0),
    total_units            INTEGER NOT NULL CHECK (total_units >= 0),
    created_at             TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (batch_id, source_revision_id)
);

CREATE FUNCTION reject_rule_extraction_batch_plan_update()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'rule extraction batch plan is immutable'
        USING ERRCODE = '23514';
END
$$;

CREATE TRIGGER trg_rule_extraction_batch_plan_immutable
    BEFORE UPDATE ON rule_extraction_batch_plan
    FOR EACH ROW
    EXECUTE FUNCTION reject_rule_extraction_batch_plan_update();

CREATE TABLE rule_extraction_batch_checkpoint (
    batch_id                    UUID NOT NULL,
    initial_batch_index         INTEGER NOT NULL
                                CHECK (initial_batch_index >= 0),
    source_revision_id          UUID NOT NULL,
    extraction_version          TEXT NOT NULL
                                CHECK (btrim(extraction_version) <> ''),
    source_snapshot_sha256      CHAR(64) NOT NULL
                                CHECK (source_snapshot_sha256
                                       ~ '^[0-9a-f]{64}$'),
    prompt_key                  TEXT NOT NULL
                                CHECK (btrim(prompt_key) <> ''),
    prompt_version              TEXT NOT NULL
                                CHECK (btrim(prompt_version) <> ''),
    schema_key                  TEXT NOT NULL
                                CHECK (btrim(schema_key) <> ''),
    schema_version              TEXT NOT NULL
                                CHECK (btrim(schema_version) <> ''),
    model_id                    TEXT NOT NULL
                                CHECK (btrim(model_id) <> ''),
    extraction_skill_sha256     CHAR(64) NOT NULL
                                CHECK (extraction_skill_sha256
                                       ~ '^[0-9a-f]{64}$'),
    rollout_policy_version      TEXT NOT NULL DEFAULT '',
    unitization_version         TEXT NOT NULL
                                CHECK (btrim(unitization_version) <> ''),
    hard_cue_inventory_version  TEXT NOT NULL
                                CHECK (btrim(hard_cue_inventory_version)
                                       <> ''),
    max_units_per_request       INTEGER NOT NULL
                                CHECK (max_units_per_request > 0),
    context_sha256              CHAR(64) NOT NULL
                                CHECK (context_sha256 ~ '^[0-9a-f]{64}$'),
    unit_ids                    TEXT[] NOT NULL
                                CHECK (cardinality(unit_ids) > 0),
    unit_ids_sha256             CHAR(64) NOT NULL
                                CHECK (unit_ids_sha256 ~ '^[0-9a-f]{64}$'),
    outcomes                    JSONB NOT NULL
                                CHECK (jsonb_typeof(outcomes) = 'array'),
    candidates                  JSONB NOT NULL
                                CHECK (jsonb_typeof(candidates) = 'array'),
    attempt_count               INTEGER NOT NULL
                                CHECK (attempt_count >= 0),
    recovery_path               JSONB NOT NULL DEFAULT '[]'::jsonb
                                CHECK (jsonb_typeof(recovery_path) = 'array'),
    checkpoint_sha256           CHAR(64) NOT NULL
                                CHECK (checkpoint_sha256
                                       ~ '^[0-9a-f]{64}$'),
    completed_at                TIMESTAMPTZ NOT NULL
                                DEFAULT clock_timestamp(),
    PRIMARY KEY (batch_id, initial_batch_index),
    FOREIGN KEY (batch_id, source_revision_id)
        REFERENCES rule_extraction_batch_plan (
            batch_id, source_revision_id
        )
        ON DELETE CASCADE
);

CREATE FUNCTION reject_rule_extraction_batch_checkpoint_update()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'rule extraction batch checkpoint is immutable'
        USING ERRCODE = '23514';
END
$$;

CREATE TRIGGER trg_rule_extraction_batch_checkpoint_immutable
    BEFORE UPDATE ON rule_extraction_batch_checkpoint
    FOR EACH ROW
    EXECUTE FUNCTION reject_rule_extraction_batch_checkpoint_update();

COMMENT ON TABLE rule_extraction_batch_plan IS
    '规则抽取批次的原始计划总量；只用于同批次恢复与进度读取。';
COMMENT ON TABLE rule_extraction_batch_checkpoint IS
    '每个原始批次成功后的不可变检查点；不是缓存，不跨批次复用。';
