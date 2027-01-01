-- FR-21：全站日预算上限调整与预算控制审计。
-- 配置值仅作为首次默认；管理员修改后的权威值保存在 setting 表。

CREATE TABLE IF NOT EXISTS llm_platform_budget_setting (
    setting_id               SMALLINT PRIMARY KEY DEFAULT 1
                             CHECK (setting_id = 1),
    limit_micro_usd          BIGINT NOT NULL CHECK (limit_micro_usd > 0),
    updated_by_employee_id   UUID,
    update_reason            TEXT,
    updated_at               TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CHECK (
        updated_by_employee_id IS NULL
        OR btrim(COALESCE(update_reason, '')) <> ''
    )
);

CREATE TABLE IF NOT EXISTS llm_platform_budget_limit_audit (
    audit_id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    idempotency_key           TEXT NOT NULL UNIQUE
                              CHECK (btrim(idempotency_key) <> ''),
    period_start              TIMESTAMPTZ NOT NULL,
    previous_limit_micro_usd  BIGINT NOT NULL
                              CHECK (previous_limit_micro_usd > 0),
    new_limit_micro_usd       BIGINT NOT NULL
                              CHECK (new_limit_micro_usd > 0),
    actor_employee_id         UUID NOT NULL,
    reason                    TEXT NOT NULL
                              CHECK (btrim(reason) <> ''),
    created_at                TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_llm_platform_budget_limit_audit_created
    ON llm_platform_budget_limit_audit(created_at DESC, audit_id DESC);

CREATE OR REPLACE FUNCTION reject_llm_budget_control_audit_mutation()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION '% is append-only', TG_TABLE_NAME
        USING ERRCODE = '23514';
END;
$$;

DROP TRIGGER IF EXISTS llm_platform_budget_limit_audit_immutable
    ON llm_platform_budget_limit_audit;
CREATE TRIGGER llm_platform_budget_limit_audit_immutable
BEFORE UPDATE OR DELETE ON llm_platform_budget_limit_audit
FOR EACH ROW EXECUTE FUNCTION reject_llm_budget_control_audit_mutation();

DROP TRIGGER IF EXISTS llm_runtime_control_audit_immutable
    ON llm_runtime_control_audit;
CREATE TRIGGER llm_runtime_control_audit_immutable
BEFORE UPDATE OR DELETE ON llm_runtime_control_audit
FOR EACH ROW EXECUTE FUNCTION reject_llm_budget_control_audit_mutation();

COMMENT ON TABLE llm_platform_budget_setting IS
    '管理员修改后的全站日预算上限；未写入时回退到部署配置';
COMMENT ON TABLE llm_platform_budget_limit_audit IS
    '全站日预算上限调整的不可变审计流水';
