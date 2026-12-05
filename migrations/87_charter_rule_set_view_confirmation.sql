-- 审核员在发布前查看最终规则集内容并留下可审计确认。

CREATE TABLE IF NOT EXISTS charter_rule_set_view_confirmation (
    confirmation_id     UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    rule_set_id         UUID NOT NULL
                        REFERENCES charter_rule_set(rule_set_id)
                        ON DELETE CASCADE,
    revision            INTEGER NOT NULL CHECK (revision > 0),
    rules_sha256        CHAR(64) NOT NULL
                        CHECK (rules_sha256 ~ '^[0-9a-f]{64}$'),
    selected_provinces  TEXT[] NOT NULL
                        CHECK (cardinality(selected_provinces) > 0),
    reviewed_by         UUID NOT NULL
                        REFERENCES employee_account(employee_id),
    idempotency_key     TEXT NOT NULL UNIQUE
                        CHECK (btrim(idempotency_key) <> ''),
    created_at          TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

CREATE INDEX IF NOT EXISTS idx_charter_rule_set_view_confirmation_match
    ON charter_rule_set_view_confirmation(
        rule_set_id, revision, rules_sha256, created_at DESC
    );

COMMENT ON TABLE charter_rule_set_view_confirmation IS
    '规则审核员对当前章程规则集版本、内容和完整省份集合的发布前查看确认。';
