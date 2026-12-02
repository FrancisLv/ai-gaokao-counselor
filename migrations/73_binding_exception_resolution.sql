-- 数据治理员对绑定异常簇的不可变处置；别名结论可传播到后续省份绑定。

CREATE TABLE IF NOT EXISTS rule_binding_exception_resolution (
    resolution_id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    cluster_id                TEXT NOT NULL UNIQUE
                              REFERENCES rule_binding_exception_cluster(cluster_id)
                              ON DELETE CASCADE,
    resolution_kind           TEXT NOT NULL CHECK (resolution_kind IN (
                                  'ALIAS_TO_MAJOR',
                                  'NO_PLAN_MATCH_CONFIRMED',
                                  'MANUAL_REVIEW_REQUIRED'
                              )),
    target_major_name         TEXT,
    resolution_reason         TEXT NOT NULL CHECK (btrim(resolution_reason) <> ''),
    reviewed_by               UUID NOT NULL REFERENCES user_account(account_id),
    idempotency_key           TEXT NOT NULL UNIQUE
                              CHECK (btrim(idempotency_key) <> ''),
    created_at                TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CHECK (
        (
            resolution_kind = 'ALIAS_TO_MAJOR'
            AND target_major_name IS NOT NULL
            AND btrim(target_major_name) <> ''
        )
        OR
        (
            resolution_kind <> 'ALIAS_TO_MAJOR'
            AND target_major_name IS NULL
        )
    )
);

CREATE INDEX IF NOT EXISTS idx_rule_binding_exception_resolution_kind
    ON rule_binding_exception_resolution(resolution_kind, created_at);
