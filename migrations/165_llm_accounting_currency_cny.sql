-- FR-20/FR-21：LLM 费用与预算记账统一从 USD_MICRO 切换为 CNY_MICRO。
--
-- 这是一次受控的币种切换迁移：
--   1. 所有金额列由 *_micro_usd 重命名为 *_micro_cny；
--   2. 账本 currency_unit 统一为 CNY_MICRO；
--   3. 历史本地账本按一次性 6.82 CNY/USD 比例换算并保留审计记录；
--   4. DeepSeek 价格表改为官方人民币高峰期价格：
--      deepseek-flash  : 输入 2 元/百万 tokens，输出 8 元/百万 tokens
--      deepseek-v4-pro : 输入 9 元/百万 tokens，输出 27 元/百万 tokens
--   5. 迁移完成后立即恢复不可变触发器；后续仍禁止改写账本和审计。

ALTER TABLE llm_price_table DISABLE TRIGGER USER;
ALTER TABLE llm_price_entry DISABLE TRIGGER USER;
ALTER TABLE llm_attempt_reconciliation DISABLE TRIGGER USER;
ALTER TABLE llm_principal_budget_grant DISABLE TRIGGER USER;
ALTER TABLE llm_platform_budget_limit_audit DISABLE TRIGGER USER;

ALTER TABLE llm_price_table
    DROP CONSTRAINT IF EXISTS llm_price_table_currency_unit_check;
ALTER TABLE llm_budget_scope
    DROP CONSTRAINT IF EXISTS llm_budget_scope_currency_unit_check;
ALTER TABLE llm_principal_budget_account
    DROP CONSTRAINT IF EXISTS llm_principal_budget_account_currency_unit_check;

ALTER TABLE llm_price_entry
    RENAME COLUMN input_micro_usd_per_million_tokens
    TO input_micro_cny_per_million_tokens;
ALTER TABLE llm_price_entry
    RENAME COLUMN output_micro_usd_per_million_tokens
    TO output_micro_cny_per_million_tokens;

ALTER TABLE llm_budget_scope
    RENAME COLUMN cost_limit_micro_usd TO cost_limit_micro_cny;
ALTER TABLE llm_budget_scope
    RENAME COLUMN cost_settled_micro_usd TO cost_settled_micro_cny;
ALTER TABLE llm_budget_scope
    RENAME COLUMN cost_reserved_micro_usd TO cost_reserved_micro_cny;

ALTER TABLE llm_logical_call
    RENAME COLUMN reserved_cost_micro_usd TO reserved_cost_micro_cny;
ALTER TABLE llm_logical_call
    RENAME COLUMN actual_cost_micro_usd TO actual_cost_micro_cny;

ALTER TABLE llm_provider_attempt
    RENAME COLUMN reserved_cost_micro_usd TO reserved_cost_micro_cny;
ALTER TABLE llm_provider_attempt
    RENAME COLUMN cost_micro_usd TO cost_micro_cny;

ALTER TABLE llm_call_log
    RENAME COLUMN cost_micro_usd TO cost_micro_cny;

ALTER TABLE llm_attempt_reconciliation
    RENAME COLUMN previous_reserved_cost_micro_usd
    TO previous_reserved_cost_micro_cny;
ALTER TABLE llm_attempt_reconciliation
    RENAME COLUMN cost_micro_usd TO cost_micro_cny;

ALTER TABLE llm_principal_budget_account
    RENAME COLUMN reserved_micro_usd TO reserved_micro_cny;
ALTER TABLE llm_principal_budget_account
    RENAME COLUMN settled_micro_usd TO settled_micro_cny;

ALTER TABLE llm_principal_budget_grant
    RENAME COLUMN amount_micro_usd TO amount_micro_cny;

ALTER TABLE llm_platform_budget_period
    RENAME COLUMN limit_micro_usd TO limit_micro_cny;
ALTER TABLE llm_platform_budget_period
    RENAME COLUMN reserved_micro_usd TO reserved_micro_cny;
ALTER TABLE llm_platform_budget_period
    RENAME COLUMN settled_micro_usd TO settled_micro_cny;

ALTER TABLE llm_platform_budget_setting
    RENAME COLUMN limit_micro_usd TO limit_micro_cny;

ALTER TABLE llm_platform_budget_limit_audit
    RENAME COLUMN previous_limit_micro_usd TO previous_limit_micro_cny;
ALTER TABLE llm_platform_budget_limit_audit
    RENAME COLUMN new_limit_micro_usd TO new_limit_micro_cny;

ALTER TABLE llm_price_entry
    RENAME CONSTRAINT llm_price_entry_input_micro_usd_per_million_tokens_check
    TO llm_price_entry_input_micro_cny_per_million_tokens_check;
ALTER TABLE llm_price_entry
    RENAME CONSTRAINT llm_price_entry_output_micro_usd_per_million_tokens_check
    TO llm_price_entry_output_micro_cny_per_million_tokens_check;

ALTER TABLE llm_budget_scope
    RENAME CONSTRAINT llm_budget_scope_cost_limit_micro_usd_check
    TO llm_budget_scope_cost_limit_micro_cny_check;
ALTER TABLE llm_budget_scope
    RENAME CONSTRAINT llm_budget_scope_cost_reserved_micro_usd_check
    TO llm_budget_scope_cost_reserved_micro_cny_check;

ALTER TABLE llm_logical_call
    RENAME CONSTRAINT llm_logical_call_reserved_cost_micro_usd_check
    TO llm_logical_call_reserved_cost_micro_cny_check;
ALTER TABLE llm_logical_call
    RENAME CONSTRAINT llm_logical_call_actual_cost_micro_usd_check
    TO llm_logical_call_actual_cost_micro_cny_check;

ALTER TABLE llm_provider_attempt
    RENAME CONSTRAINT llm_provider_attempt_reserved_cost_micro_usd_check
    TO llm_provider_attempt_reserved_cost_micro_cny_check;
ALTER TABLE llm_provider_attempt
    RENAME CONSTRAINT llm_provider_attempt_cost_micro_usd_check
    TO llm_provider_attempt_cost_micro_cny_check;

ALTER TABLE llm_attempt_reconciliation
    RENAME CONSTRAINT llm_attempt_reconciliation_cost_micro_usd_check
    TO llm_attempt_reconciliation_cost_micro_cny_check;
ALTER TABLE llm_attempt_reconciliation
    RENAME CONSTRAINT llm_attempt_reconciliation_previous_reserved_cost_micro_u_check
    TO llm_attempt_reconcile_prev_reserved_micro_cny_check;

ALTER TABLE llm_principal_budget_account
    RENAME CONSTRAINT llm_principal_budget_account_reserved_micro_usd_check
    TO llm_principal_budget_account_reserved_micro_cny_check;
ALTER TABLE llm_principal_budget_account
    RENAME CONSTRAINT llm_principal_budget_account_settled_micro_usd_check
    TO llm_principal_budget_account_settled_micro_cny_check;

ALTER TABLE llm_principal_budget_grant
    RENAME CONSTRAINT llm_principal_budget_grant_amount_micro_usd_check
    TO llm_principal_budget_grant_amount_micro_cny_check;

ALTER TABLE llm_platform_budget_period
    RENAME CONSTRAINT llm_platform_budget_period_limit_micro_usd_check
    TO llm_platform_budget_period_limit_micro_cny_check;
ALTER TABLE llm_platform_budget_period
    RENAME CONSTRAINT llm_platform_budget_period_reserved_micro_usd_check
    TO llm_platform_budget_period_reserved_micro_cny_check;
ALTER TABLE llm_platform_budget_period
    RENAME CONSTRAINT llm_platform_budget_period_settled_micro_usd_check
    TO llm_platform_budget_period_settled_micro_cny_check;

ALTER TABLE llm_platform_budget_setting
    RENAME CONSTRAINT llm_platform_budget_setting_limit_micro_usd_check
    TO llm_platform_budget_setting_limit_micro_cny_check;
ALTER TABLE llm_platform_budget_limit_audit
    RENAME CONSTRAINT llm_platform_budget_limit_audit_previous_limit_micro_usd_check
    TO llm_platform_budget_limit_audit_previous_limit_micro_cny_check;
ALTER TABLE llm_platform_budget_limit_audit
    RENAME CONSTRAINT llm_platform_budget_limit_audit_new_limit_micro_usd_check
    TO llm_platform_budget_limit_audit_new_limit_micro_cny_check;

ALTER TABLE llm_platform_budget_period
    ADD COLUMN IF NOT EXISTS currency_unit TEXT NOT NULL DEFAULT 'CNY_MICRO'
        CHECK (currency_unit = 'CNY_MICRO');
ALTER TABLE llm_platform_budget_setting
    ADD COLUMN IF NOT EXISTS currency_unit TEXT NOT NULL DEFAULT 'CNY_MICRO'
        CHECK (currency_unit = 'CNY_MICRO');
ALTER TABLE llm_platform_budget_limit_audit
    ADD COLUMN IF NOT EXISTS currency_unit TEXT NOT NULL DEFAULT 'CNY_MICRO'
        CHECK (currency_unit = 'CNY_MICRO');

UPDATE llm_price_table
SET currency_unit = 'CNY_MICRO',
    exchange_rate_version = NULL;

UPDATE llm_budget_scope
SET currency_unit = 'CNY_MICRO',
    cost_limit_micro_cny = ROUND(cost_limit_micro_cny::numeric * 6.82)::bigint,
    cost_settled_micro_cny = ROUND(cost_settled_micro_cny::numeric * 6.82)::bigint,
    cost_reserved_micro_cny = ROUND(cost_reserved_micro_cny::numeric * 6.82)::bigint;

UPDATE llm_logical_call
SET reserved_cost_micro_cny =
        ROUND(reserved_cost_micro_cny::numeric * 6.82)::bigint,
    actual_cost_micro_cny =
        CASE WHEN actual_cost_micro_cny IS NULL THEN NULL
             ELSE ROUND(actual_cost_micro_cny::numeric * 6.82)::bigint END;

UPDATE llm_provider_attempt
SET reserved_cost_micro_cny =
        ROUND(reserved_cost_micro_cny::numeric * 6.82)::bigint,
    cost_micro_cny =
        CASE WHEN cost_micro_cny IS NULL THEN NULL
             ELSE ROUND(cost_micro_cny::numeric * 6.82)::bigint END;

UPDATE llm_call_log
SET cost_micro_cny =
        CASE WHEN cost_micro_cny IS NULL THEN NULL
             ELSE ROUND(cost_micro_cny::numeric * 6.82)::bigint END;

UPDATE llm_attempt_reconciliation
SET previous_reserved_cost_micro_cny =
        ROUND(previous_reserved_cost_micro_cny::numeric * 6.82)::bigint,
    cost_micro_cny =
        CASE WHEN cost_micro_cny IS NULL THEN NULL
             ELSE ROUND(cost_micro_cny::numeric * 6.82)::bigint END;

UPDATE llm_principal_budget_account
SET currency_unit = 'CNY_MICRO',
    reserved_micro_cny = ROUND(reserved_micro_cny::numeric * 6.82)::bigint,
    settled_micro_cny = ROUND(settled_micro_cny::numeric * 6.82)::bigint;

UPDATE llm_principal_budget_grant
SET amount_micro_cny = ROUND(amount_micro_cny::numeric * 6.82)::bigint;

UPDATE llm_platform_budget_period
SET currency_unit = 'CNY_MICRO',
    limit_micro_cny = ROUND(limit_micro_cny::numeric * 6.82)::bigint,
    reserved_micro_cny = ROUND(reserved_micro_cny::numeric * 6.82)::bigint,
    settled_micro_cny = ROUND(settled_micro_cny::numeric * 6.82)::bigint;

UPDATE llm_platform_budget_setting
SET currency_unit = 'CNY_MICRO',
    limit_micro_cny = ROUND(limit_micro_cny::numeric * 6.82)::bigint;

UPDATE llm_platform_budget_limit_audit
SET currency_unit = 'CNY_MICRO',
    previous_limit_micro_cny =
        ROUND(previous_limit_micro_cny::numeric * 6.82)::bigint,
    new_limit_micro_cny =
        ROUND(new_limit_micro_cny::numeric * 6.82)::bigint;

UPDATE llm_price_entry
SET input_micro_cny_per_million_tokens =
        CASE model_id
            WHEN 'deepseek-flash' THEN 2000000
            WHEN 'deepseek-v4-pro' THEN 9000000
            ELSE ROUND(input_micro_cny_per_million_tokens::numeric * 6.82)::bigint
        END,
    output_micro_cny_per_million_tokens =
        CASE model_id
            WHEN 'deepseek-flash' THEN 8000000
            WHEN 'deepseek-v4-pro' THEN 27000000
            ELSE ROUND(output_micro_cny_per_million_tokens::numeric * 6.82)::bigint
        END;

ALTER TABLE llm_price_table
    ALTER COLUMN currency_unit SET DEFAULT 'CNY_MICRO',
    ADD CONSTRAINT llm_price_table_currency_unit_check
        CHECK (currency_unit = 'CNY_MICRO');

ALTER TABLE llm_budget_scope
    ALTER COLUMN currency_unit SET DEFAULT 'CNY_MICRO',
    ALTER COLUMN cost_limit_micro_cny SET DEFAULT 1023000,
    ADD CONSTRAINT llm_budget_scope_currency_unit_check
        CHECK (currency_unit = 'CNY_MICRO');

ALTER TABLE llm_principal_budget_account
    ALTER COLUMN currency_unit SET DEFAULT 'CNY_MICRO',
    ADD CONSTRAINT llm_principal_budget_account_currency_unit_check
        CHECK (currency_unit = 'CNY_MICRO');

CREATE TABLE IF NOT EXISTS llm_currency_migration_audit (
    migration_key       TEXT PRIMARY KEY CHECK (btrim(migration_key) <> ''),
    previous_currency   TEXT NOT NULL CHECK (btrim(previous_currency) <> ''),
    new_currency        TEXT NOT NULL CHECK (btrim(new_currency) <> ''),
    conversion_rate     NUMERIC(10, 4) NOT NULL CHECK (conversion_rate > 0),
    applied_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    note                TEXT NOT NULL CHECK (btrim(note) <> '')
);

INSERT INTO llm_currency_migration_audit (
    migration_key, previous_currency, new_currency,
    conversion_rate, note
) VALUES (
    '165-llm-accounting-currency-cny',
    'USD_MICRO',
    'CNY_MICRO',
    6.82,
    '现有本地预算与调用账本按 6.82 一次性换算；新价格使用 DeepSeek 官方人民币高峰期价格。'
);

ALTER TABLE llm_platform_budget_limit_audit ENABLE TRIGGER USER;
ALTER TABLE llm_principal_budget_grant ENABLE TRIGGER USER;
ALTER TABLE llm_attempt_reconciliation ENABLE TRIGGER USER;
ALTER TABLE llm_price_entry ENABLE TRIGGER USER;
ALTER TABLE llm_price_table ENABLE TRIGGER USER;

COMMENT ON TABLE llm_currency_migration_audit IS
    'LLM 账本一次性币种切换审计；记录换算比例与生效范围';
