-- V1 支持范围之外的原文专业不进入执行规则，但必须保留可审计的排除记录。
-- 该字段与 excluded_major_names / excluded_major_selectors 语义分离：
-- 前者表示“规则明确排除某专业”，本字段表示“当前产品 V1 暂不支持该招生范围”。

ALTER TABLE rule_template
    ADD COLUMN IF NOT EXISTS v1_scope_exclusions JSONB NOT NULL
        DEFAULT '[]'::JSONB;

ALTER TABLE rule_template
    DROP CONSTRAINT IF EXISTS rule_template_v1_scope_exclusions_check;
ALTER TABLE rule_template
    ADD CONSTRAINT rule_template_v1_scope_exclusions_check
    CHECK (jsonb_typeof(v1_scope_exclusions) = 'array');

COMMENT ON COLUMN rule_template.v1_scope_exclusions IS
    '当前 V1 暂不支持而从规则执行范围中移除的原专业及原因；不是规则自身排除条件';
