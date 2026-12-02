-- 跨省规则模板与 release/省份级招生计划绑定；可执行规则仍由 RuleVersion 承载。

CREATE TABLE IF NOT EXISTS rule_template (
    template_id               TEXT PRIMARY KEY
                              CHECK (template_id ~ '^rule_template_[0-9a-f]{24}$'),
    university_id             BIGINT NOT NULL REFERENCES university(id),
    application_year          INTEGER NOT NULL CHECK (application_year > 0),
    source_revision_id        UUID REFERENCES charter_revision(revision_id)
                              ON DELETE RESTRICT,
    source_chunk_id           TEXT NOT NULL CHECK (btrim(source_chunk_id) <> ''),
    source_sha256             CHAR(64) NOT NULL
                              CHECK (source_sha256 ~ '^[0-9a-f]{64}$'),
    rule_key                  TEXT NOT NULL CHECK (btrim(rule_key) <> ''),
    rule_type                 TEXT NOT NULL CHECK (btrim(rule_type) <> ''),
    expression                JSONB NOT NULL
                              CHECK (jsonb_typeof(expression) = 'object'),
    required_profile_fields   JSONB NOT NULL
                              CHECK (jsonb_typeof(required_profile_fields) = 'array'),
    reason_code               TEXT NOT NULL CHECK (btrim(reason_code) <> ''),
    major_selectors           TEXT[] NOT NULL
                              CHECK (cardinality(major_selectors) > 0),
    created_by                TEXT NOT NULL CHECK (btrim(created_by) <> ''),
    created_at                TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS rule_template_plan_binding (
    binding_id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    template_id               TEXT NOT NULL
                              REFERENCES rule_template(template_id)
                              ON DELETE CASCADE,
    release_id                TEXT NOT NULL REFERENCES release(release_id),
    province                  TEXT NOT NULL CHECK (btrim(province) <> ''),
    application_year          INTEGER NOT NULL CHECK (application_year > 0),
    category                  TEXT NOT NULL CHECK (btrim(category) <> ''),
    batch                     TEXT NOT NULL CHECK (btrim(batch) <> ''),
    status                    TEXT NOT NULL
                              CHECK (status IN (
                                  'COMPLETE',
                                  'PARTIAL',
                                  'NO_MATCH'
                              )),
    matched_offers            JSONB NOT NULL DEFAULT '[]'::JSONB
                              CHECK (jsonb_typeof(matched_offers) = 'array'),
    missing_major_names       TEXT[] NOT NULL DEFAULT ARRAY[]::TEXT[],
    ambiguous_major_names     TEXT[] NOT NULL DEFAULT ARRAY[]::TEXT[],
    notes                     JSONB NOT NULL DEFAULT '{}'::JSONB
                              CHECK (jsonb_typeof(notes) = 'object'),
    created_at                TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (
        template_id,
        release_id,
        province,
        application_year,
        category,
        batch
    )
);

CREATE INDEX IF NOT EXISTS idx_rule_template_plan_binding_release
    ON rule_template_plan_binding(release_id, province, category, batch);

ALTER TABLE rule_extraction_candidate
    ADD COLUMN IF NOT EXISTS rule_template_id TEXT
        REFERENCES rule_template(template_id),
    ADD COLUMN IF NOT EXISTS rule_binding_id UUID
        REFERENCES rule_template_plan_binding(binding_id),
    ADD COLUMN IF NOT EXISTS mapping_summary JSONB NOT NULL DEFAULT '{}'::JSONB
        CHECK (jsonb_typeof(mapping_summary) = 'object');
