-- 最终规则执行快照：查看确认、发布和省份激活共同绑定的不可变依赖身份。

CREATE TABLE IF NOT EXISTS charter_rule_execution_snapshot (
    snapshot_id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    rule_set_id          UUID NOT NULL
                         REFERENCES charter_rule_set(rule_set_id)
                         ON DELETE CASCADE,
    revision             INTEGER NOT NULL CHECK (revision > 0),
    rules_sha256         CHAR(64) NOT NULL
                         CHECK (rules_sha256 ~ '^[0-9a-f]{64}$'),
    selected_provinces   TEXT[] NOT NULL
                         CHECK (cardinality(selected_provinces) > 0),
    snapshot_sha256      CHAR(64) NOT NULL
                         CHECK (snapshot_sha256 ~ '^[0-9a-f]{64}$'),
    dependencies         JSONB NOT NULL
                         CHECK (jsonb_typeof(dependencies) = 'object'),
    created_at           TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (rule_set_id, snapshot_sha256)
);

CREATE INDEX IF NOT EXISTS idx_charter_rule_execution_snapshot_latest
    ON charter_rule_execution_snapshot(
        rule_set_id, created_at DESC
    );

ALTER TABLE charter_rule_set_view_confirmation
    ADD COLUMN IF NOT EXISTS execution_snapshot_id UUID
        REFERENCES charter_rule_execution_snapshot(snapshot_id)
        ON DELETE RESTRICT,
    ADD COLUMN IF NOT EXISTS execution_snapshot_sha256 CHAR(64);

UPDATE charter_rule_set_view_confirmation
SET execution_snapshot_sha256 = repeat('0', 64)
WHERE execution_snapshot_sha256 IS NULL;

ALTER TABLE charter_rule_set_view_confirmation
    ALTER COLUMN execution_snapshot_sha256 SET NOT NULL,
    ADD CONSTRAINT charter_rule_set_view_confirmation_snapshot_check
        CHECK (execution_snapshot_sha256 ~ '^[0-9a-f]{64}$');

CREATE INDEX IF NOT EXISTS idx_charter_rule_set_view_confirmation_snapshot
    ON charter_rule_set_view_confirmation(
        rule_set_id, rules_sha256, execution_snapshot_sha256, created_at DESC
    );

CREATE FUNCTION reject_charter_rule_execution_snapshot_change()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'charter rule execution snapshot is immutable'
        USING ERRCODE = '23514';
END
$$;

DROP TRIGGER IF EXISTS trg_charter_rule_execution_snapshot_immutable
    ON charter_rule_execution_snapshot;
CREATE TRIGGER trg_charter_rule_execution_snapshot_immutable
    BEFORE UPDATE OR DELETE ON charter_rule_execution_snapshot
    FOR EACH ROW
    EXECUTE FUNCTION reject_charter_rule_execution_snapshot_change();

COMMENT ON TABLE charter_rule_execution_snapshot IS
    '规则版本、模板、规范范围、省份投影、计划、适配器、别名和质量证明的不可变身份';
