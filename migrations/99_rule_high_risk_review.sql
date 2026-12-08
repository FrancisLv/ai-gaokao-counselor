-- 高风险规则按模板和最终执行快照进行具名全量复核。

CREATE TABLE IF NOT EXISTS charter_rule_high_risk_review (
    review_id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    review_group_id          UUID NOT NULL,
    rule_set_id              UUID NOT NULL
                             REFERENCES charter_rule_set(rule_set_id)
                             ON DELETE CASCADE,
    execution_snapshot_sha256 CHAR(64) NOT NULL
                             CHECK (
                                 execution_snapshot_sha256
                                 ~ '^[0-9a-f]{64}$'
                             ),
    high_risk_sha256         CHAR(64) NOT NULL
                             CHECK (high_risk_sha256 ~ '^[0-9a-f]{64}$'),
    template_id              TEXT NOT NULL
                             REFERENCES rule_template(template_id)
                             ON DELETE RESTRICT,
    review_status            TEXT NOT NULL
                             CHECK (review_status IN (
                                 'PASSED',
                                 'FAILED'
                             )),
    rationale                TEXT NOT NULL CHECK (btrim(rationale) <> ''),
    reviewed_by              UUID NOT NULL
                             REFERENCES employee_account(employee_id),
    idempotency_key          TEXT NOT NULL
                             CHECK (btrim(idempotency_key) <> ''),
    created_at               TIMESTAMPTZ NOT NULL
                             DEFAULT clock_timestamp(),
    UNIQUE (review_group_id, template_id),
    UNIQUE (idempotency_key, template_id)
);

CREATE INDEX IF NOT EXISTS idx_charter_rule_high_risk_review_snapshot
    ON charter_rule_high_risk_review(
        rule_set_id, execution_snapshot_sha256, review_status,
        template_id
    );

CREATE FUNCTION reject_charter_rule_high_risk_review_change()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'charter rule high-risk review is immutable'
        USING ERRCODE = '23514';
END
$$;

CREATE TRIGGER trg_charter_rule_high_risk_review_immutable
    BEFORE UPDATE OR DELETE ON charter_rule_high_risk_review
    FOR EACH ROW
    EXECUTE FUNCTION reject_charter_rule_high_risk_review_change();

COMMENT ON TABLE charter_rule_high_risk_review IS
    '规则审核员对高风险模板及当前最终执行快照的具名全量复核；不修改规则固有风险';
