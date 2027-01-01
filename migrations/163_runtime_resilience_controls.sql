CREATE TABLE IF NOT EXISTS llm_runtime_control (
    control_id           SMALLINT PRIMARY KEY DEFAULT 1 CHECK (control_id = 1),
    stop_new_model_calls BOOLEAN NOT NULL DEFAULT FALSE,
    updated_by_employee_id UUID,
    update_reason        TEXT,
    updated_at           TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CHECK (
        stop_new_model_calls = FALSE
        OR (
            updated_by_employee_id IS NOT NULL
            AND btrim(COALESCE(update_reason, '')) <> ''
        )
    )
);

INSERT INTO llm_runtime_control (control_id, stop_new_model_calls)
VALUES (1, FALSE)
ON CONFLICT (control_id) DO NOTHING;

CREATE TABLE IF NOT EXISTS llm_runtime_control_audit (
    audit_id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    idempotency_key         TEXT NOT NULL UNIQUE CHECK (btrim(idempotency_key) <> ''),
    stop_new_model_calls    BOOLEAN NOT NULL,
    actor_employee_id       UUID NOT NULL,
    reason                  TEXT NOT NULL CHECK (btrim(reason) <> ''),
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

COMMENT ON TABLE llm_runtime_control IS
    '全站新模型调用紧急停止开关；不取消已受理 run 或在途结算';
COMMENT ON TABLE llm_runtime_control_audit IS
    '紧急停止开关的幂等变更审计';
