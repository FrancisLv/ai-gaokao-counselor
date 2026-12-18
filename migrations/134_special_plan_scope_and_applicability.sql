-- ADR-0100：规则模板保存学校级特殊计划与省份适用范围；省份投影只在
-- 当前招生数据修订版内确认“本省当前计划不投放”。

ALTER TABLE rule_template
    ADD COLUMN IF NOT EXISTS special_plan_names TEXT[] NOT NULL
        DEFAULT ARRAY[]::TEXT[];

ALTER TABLE rule_template
    DROP CONSTRAINT IF EXISTS rule_template_special_plan_names_check;
ALTER TABLE rule_template
    ADD CONSTRAINT rule_template_special_plan_names_check
    CHECK (
        array_position(special_plan_names, '') IS NULL
    );

COMMENT ON COLUMN rule_template.special_plan_names IS
    '学校级特殊计划完整规范名称，例如“外培计划”；不得写入 major_selectors';

ALTER TABLE rule_evidence
    DROP CONSTRAINT IF EXISTS rule_evidence_evidence_role_check;
ALTER TABLE rule_evidence
    ADD CONSTRAINT rule_evidence_evidence_role_check
    CHECK (evidence_role IN (
        'CONDITION',
        'MAJOR_SCOPE',
        'APPLICABILITY',
        'EXCEPTION',
        'SUPPORT'
    ));

CREATE TABLE IF NOT EXISTS rule_special_plan_not_offered_confirmation (
    confirmation_id          TEXT PRIMARY KEY
                             CHECK (
                                 confirmation_id ~ '^spn_[0-9a-f]{24}$'
                             ),
    rule_set_id              UUID NOT NULL
                             REFERENCES charter_rule_set(rule_set_id)
                             ON DELETE CASCADE,
    template_id              TEXT NOT NULL
                             REFERENCES rule_template(template_id),
    data_revision_id         TEXT NOT NULL
                             REFERENCES admission_data_revision(revision_id),
    province                 TEXT NOT NULL CHECK (btrim(province) <> ''),
    application_year         INTEGER NOT NULL CHECK (application_year > 0),
    special_plan_names       TEXT[] NOT NULL
                             CHECK (cardinality(special_plan_names) > 0),
    rationale                TEXT NOT NULL CHECK (btrim(rationale) <> ''),
    confirmed_by             TEXT NOT NULL CHECK (btrim(confirmed_by) <> ''),
    idempotency_key          TEXT NOT NULL CHECK (btrim(idempotency_key) <> ''),
    confirmed_at             TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (
        rule_set_id, template_id, data_revision_id,
        province, application_year
    )
);

CREATE INDEX IF NOT EXISTS idx_special_plan_not_offered_current
    ON rule_special_plan_not_offered_confirmation(
        rule_set_id, template_id, province, application_year,
        data_revision_id
    );
CREATE INDEX IF NOT EXISTS idx_special_plan_not_offered_idempotency
    ON rule_special_plan_not_offered_confirmation(
        rule_set_id, idempotency_key
    );

COMMENT ON TABLE rule_special_plan_not_offered_confirmation IS
    '审核员确认适用省份的当前招生计划未投放某特殊计划；仅对记录中的招生数据修订版有效';

-- 语言中立的外语单科成绩画像事实。
INSERT INTO eligibility_profile_field_template (
    field_key, value_type, allowed_values, description
) VALUES (
    'single_subject_scores.外语',
    'INT',
    ARRAY[]::TEXT[],
    '考生实际参加的高考外语科目单科成绩'
)
ON CONFLICT (field_key) DO NOTHING;

INSERT INTO eligibility_profile_field (
    release_id, field_key, value_type, allowed_values, description
)
SELECT
    release.release_id,
    template.field_key,
    template.value_type,
    template.allowed_values,
    template.description
FROM release
JOIN eligibility_profile_field_template template
  ON template.field_key = 'single_subject_scores.外语'
WHERE release.status = 'STAGING'
ON CONFLICT (release_id, field_key) DO NOTHING;
