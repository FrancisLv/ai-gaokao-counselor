-- 资格补充问所需体检事实，以及招生材料规则抽取的发布期审计对象。
-- 历史 release 的资格字段快照保持冻结；新字段只通过模板进入后续 release。

INSERT INTO eligibility_profile_field_template (
    field_key, value_type, allowed_values, description
) VALUES
    (
        'physical_exam.height_cm',
        'INT',
        ARRAY[]::TEXT[],
        '身高（厘米）'
    ),
    (
        'physical_exam.uncorrected_vision_left_tenths',
        'INT',
        ARRAY[]::TEXT[],
        '左眼裸眼视力十分位值，例如 4.8 存为 48'
    ),
    (
        'physical_exam.uncorrected_vision_right_tenths',
        'INT',
        ARRAY[]::TEXT[],
        '右眼裸眼视力十分位值，例如 4.8 存为 48'
    ),
    (
        'physical_exam.corrected_vision_left_tenths',
        'INT',
        ARRAY[]::TEXT[],
        '左眼矫正视力十分位值，例如 4.8 存为 48'
    ),
    (
        'physical_exam.corrected_vision_right_tenths',
        'INT',
        ARRAY[]::TEXT[],
        '右眼矫正视力十分位值，例如 4.8 存为 48'
    ),
    (
        'physical_exam.hearing',
        'STRING',
        ARRAY['NORMAL', 'IMPAIRED']::TEXT[],
        '两耳听力是否正常'
    ),
    (
        'physical_exam.speech',
        'STRING',
        ARRAY['NORMAL', 'STUTTER']::TEXT[],
        '是否存在口吃'
    )
ON CONFLICT (field_key) DO NOTHING;

CREATE TABLE rule_extraction_batch (
    batch_id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    release_id               TEXT NOT NULL REFERENCES release(release_id),
    source_snapshot_sha256   CHAR(64) NOT NULL
                             CHECK (source_snapshot_sha256 ~ '^[0-9a-f]{64}$'),
    status                   TEXT NOT NULL DEFAULT 'EXTRACTING'
                             CHECK (status IN (
                                 'EXTRACTING',
                                 'REVIEW_READY',
                                 'IMPORTED',
                                 'FAILED'
                             )),
    extractor_role           TEXT NOT NULL DEFAULT 'rule_extract'
                             CHECK (extractor_role = 'rule_extract'),
    prompt_template_key      TEXT NOT NULL,
    prompt_template_version  TEXT NOT NULL,
    response_schema_key      TEXT NOT NULL,
    response_schema_version  TEXT NOT NULL,
    model_id                 TEXT NOT NULL,
    created_by               TEXT NOT NULL CHECK (btrim(created_by) <> ''),
    created_at               TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at             TIMESTAMPTZ,
    error_message            TEXT
);

CREATE INDEX idx_rule_extraction_batch_release
    ON rule_extraction_batch(release_id, created_at DESC);

CREATE TABLE rule_extraction_candidate (
    candidate_id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    batch_id                 UUID NOT NULL
                             REFERENCES rule_extraction_batch(batch_id)
                             ON DELETE CASCADE,
    doc_id                   TEXT,
    chunk_id                 TEXT,
    source_section           TEXT NOT NULL DEFAULT '',
    source_text              TEXT NOT NULL CHECK (btrim(source_text) <> ''),
    source_sha256            CHAR(64) NOT NULL
                             CHECK (source_sha256 ~ '^[0-9a-f]{64}$'),
    clause_classification    TEXT NOT NULL
                             CHECK (clause_classification IN (
                                 'HARD_REQUIREMENT',
                                 'ADVISORY',
                                 'UNSUPPORTED',
                                 'NOT_RELEVANT'
                             )),
    normalized_rule          JSONB,
    compile_status           TEXT NOT NULL DEFAULT 'PENDING'
                             CHECK (compile_status IN (
                                 'PENDING',
                                 'VALID',
                                 'INVALID',
                                 'NEEDS_REVIEW'
                             )),
    compile_reason           TEXT NOT NULL DEFAULT '',
    review_status            TEXT NOT NULL DEFAULT 'PENDING'
                             CHECK (review_status IN (
                                 'PENDING',
                                 'APPROVED',
                                 'REJECTED'
                             )),
    reviewed_by              TEXT,
    reviewed_at              TIMESTAMPTZ,
    created_at               TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CHECK (
        review_status = 'PENDING'
        OR (
            reviewed_by IS NOT NULL
            AND btrim(reviewed_by) <> ''
            AND reviewed_at IS NOT NULL
        )
    )
);

CREATE INDEX idx_rule_extraction_candidate_batch
    ON rule_extraction_candidate(batch_id, created_at);

CREATE TABLE rule_coverage_attestation (
    release_id               TEXT NOT NULL REFERENCES release(release_id),
    rule_type                TEXT NOT NULL CHECK (rule_type IN (
        'SUBJECT_REQUIREMENT',
        'SINGLE_SUBJECT_MIN',
        'PHYSICAL_RESTRICTION',
        'GENDER_RESTRICTION',
        'BATCH_RESTRICTION',
        'TUITION_LIMIT',
        'OTHER_HARD'
    )),
    scope                    JSONB NOT NULL
                             CHECK (eligibility_scope_is_valid(scope)),
    scope_key                TEXT GENERATED ALWAYS AS (
                                 eligibility_scope_key(scope)
                             ) STORED,
    batch_id                 UUID NOT NULL
                             REFERENCES rule_extraction_batch(batch_id),
    source_snapshot_sha256   CHAR(64) NOT NULL
                             CHECK (source_snapshot_sha256 ~ '^[0-9a-f]{64}$'),
    reviewed_by              TEXT NOT NULL CHECK (btrim(reviewed_by) <> ''),
    reviewed_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    notes                    TEXT NOT NULL CHECK (btrim(notes) <> ''),
    PRIMARY KEY (release_id, rule_type, scope_key)
);

CREATE INDEX idx_rule_coverage_attestation_batch
    ON rule_coverage_attestation(batch_id);

COMMENT ON TABLE rule_extraction_batch IS
    '发布期 rule_extract 批处理身份；不能用于用户资格裁决';
COMMENT ON TABLE rule_extraction_candidate IS
    'LLM 抽取候选与人工审核记录；批准后仍须编译为 RuleVersion';
COMMENT ON TABLE rule_coverage_attestation IS
    'RuleCoverage FULL 的具名审核证明，绑定同一 release 与抽取批次';

CREATE FUNCTION require_rule_coverage_attestation()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    IF OLD.review_status = 'REVIEWED'
       AND NEW.review_status = 'PUBLISHED'
       AND NOT EXISTS (
           SELECT 1
           FROM rule_coverage_attestation attestation
           WHERE attestation.release_id = NEW.release_id
             AND attestation.rule_type = NEW.rule_type
             AND eligibility_scope_covers(attestation.scope, NEW.scope)
       ) THEN
        RAISE EXCEPTION 'published rule requires a named coverage attestation'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END
$$;

CREATE TRIGGER trg_rule_version_requires_coverage_attestation
    BEFORE UPDATE ON rule_version
    FOR EACH ROW
    EXECUTE FUNCTION require_rule_coverage_attestation();
