-- FR-21：账号额度、全站日预算与运行时费用保护。
-- 历史 llm_budget_scope 继续记录 session 使用量，但不再对新调用执行 token/费用硬上限。

DO $$
DECLARE
    constraint_row RECORD;
BEGIN
    FOR constraint_row IN
        SELECT conname
        FROM pg_constraint
        WHERE conrelid = 'llm_budget_scope'::regclass
          AND contype = 'c'
          AND (
              pg_get_constraintdef(oid) LIKE '%provider_tokens_settled%'
              OR pg_get_constraintdef(oid) LIKE '%cost_settled_micro_usd%'
          )
    LOOP
        EXECUTE format(
            'ALTER TABLE llm_budget_scope DROP CONSTRAINT %I',
            constraint_row.conname
        );
    END LOOP;
END $$;

ALTER TABLE llm_logical_call
    ADD COLUMN IF NOT EXISTS account_budget_applied BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS platform_budget_period_start TIMESTAMPTZ;

CREATE TABLE IF NOT EXISTS llm_principal_budget_account (
    principal_id          TEXT PRIMARY KEY CHECK (btrim(principal_id) <> ''),
    currency_unit         TEXT NOT NULL DEFAULT 'USD_MICRO'
                          CHECK (currency_unit = 'USD_MICRO'),
    reserved_micro_usd    BIGINT NOT NULL DEFAULT 0 CHECK (reserved_micro_usd >= 0),
    settled_micro_usd     BIGINT NOT NULL DEFAULT 0 CHECK (settled_micro_usd >= 0),
    status                TEXT NOT NULL DEFAULT 'ACTIVE'
                          CHECK (status IN ('ACTIVE', 'BUDGET_OVERRUN')),
    overrun_at            TIMESTAMPTZ,
    overrun_reason        TEXT,
    created_at            TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at            TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CHECK (
        (status = 'ACTIVE' AND overrun_at IS NULL AND overrun_reason IS NULL)
        OR (
            status = 'BUDGET_OVERRUN'
            AND overrun_at IS NOT NULL
            AND btrim(COALESCE(overrun_reason, '')) <> ''
        )
    )
);

CREATE TABLE IF NOT EXISTS llm_principal_budget_grant (
    grant_id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    principal_id            TEXT NOT NULL
                            REFERENCES llm_principal_budget_account(principal_id),
    amount_micro_usd        BIGINT NOT NULL CHECK (amount_micro_usd > 0),
    source                  TEXT NOT NULL
                            CHECK (source IN ('INITIAL_FREE', 'ADMIN_GRANT')),
    idempotency_key         TEXT NOT NULL CHECK (btrim(idempotency_key) <> ''),
    expires_at              TIMESTAMPTZ,
    actor_employee_id       UUID,
    reason                  TEXT,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (principal_id, idempotency_key),
    CHECK (
        (source = 'INITIAL_FREE'
         AND actor_employee_id IS NULL
         AND reason IS NULL)
        OR
        (source = 'ADMIN_GRANT'
         AND actor_employee_id IS NOT NULL
         AND btrim(COALESCE(reason, '')) <> '')
    )
);

CREATE INDEX IF NOT EXISTS idx_llm_principal_budget_grant_eligible
    ON llm_principal_budget_grant(principal_id, expires_at NULLS LAST, created_at);

CREATE TABLE IF NOT EXISTS llm_platform_budget_period (
    period_start            TIMESTAMPTZ PRIMARY KEY,
    period_end              TIMESTAMPTZ NOT NULL,
    timezone                TEXT NOT NULL CHECK (btrim(timezone) <> ''),
    limit_micro_usd         BIGINT NOT NULL CHECK (limit_micro_usd > 0),
    reserved_micro_usd      BIGINT NOT NULL DEFAULT 0 CHECK (reserved_micro_usd >= 0),
    settled_micro_usd       BIGINT NOT NULL DEFAULT 0 CHECK (settled_micro_usd >= 0),
    status                  TEXT NOT NULL DEFAULT 'ACTIVE'
                            CHECK (status IN (
                                'ACTIVE',
                                'HARD_LIMIT_REACHED',
                                'BUDGET_OVERRUN'
                            )),
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CHECK (period_end > period_start)
);

CREATE OR REPLACE FUNCTION reject_llm_budget_grant_mutation()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'llm_principal_budget_grant is append-only'
        USING ERRCODE = '23514';
END;
$$;

DROP TRIGGER IF EXISTS llm_principal_budget_grant_immutable
    ON llm_principal_budget_grant;
CREATE TRIGGER llm_principal_budget_grant_immutable
BEFORE UPDATE OR DELETE ON llm_principal_budget_grant
FOR EACH ROW EXECUTE FUNCTION reject_llm_budget_grant_mutation();

COMMENT ON TABLE llm_principal_budget_account IS
    '用户账号级模型费用余额；跨全部 session/run 累计，非 session 预算';
COMMENT ON TABLE llm_principal_budget_grant IS
    '账号额度不可变授予账本；新用户一次性授予与管理员审计增额';
COMMENT ON TABLE llm_platform_budget_period IS
    '全站按自然日计费的供应商模型费用硬上限';
