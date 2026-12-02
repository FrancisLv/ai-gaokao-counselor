-- 规则模板的省份绑定记录版本化省份适配器身份。

ALTER TABLE rule_template_plan_binding
    ADD COLUMN IF NOT EXISTS adapter_version TEXT,
    ADD COLUMN IF NOT EXISTS adapter_sha256 CHAR(64)
        CHECK (adapter_sha256 IS NULL OR adapter_sha256 ~ '^[0-9a-f]{64}$');

ALTER TABLE rule_template_plan_binding
    DROP CONSTRAINT IF EXISTS rule_template_plan_binding_adapter_provenance_check;
ALTER TABLE rule_template_plan_binding
    ADD CONSTRAINT rule_template_plan_binding_adapter_provenance_check
    CHECK (
        (adapter_version IS NULL AND adapter_sha256 IS NULL)
        OR
        (
            adapter_version IS NOT NULL
            AND btrim(adapter_version) <> ''
            AND adapter_sha256 IS NOT NULL
        )
    );

CREATE INDEX IF NOT EXISTS idx_rule_template_binding_adapter
    ON rule_template_plan_binding(adapter_version, adapter_sha256)
    WHERE adapter_version IS NOT NULL;
