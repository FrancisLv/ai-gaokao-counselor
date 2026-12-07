-- #58：反馈绑定来源单元/证据，重新抽取固定请求单元和版本，并在同一账本内更新。

ALTER TABLE rule_extraction_feedback
    ALTER COLUMN clause_id DROP NOT NULL,
    ALTER COLUMN clause_section DROP NOT NULL,
    ALTER COLUMN clause_start DROP NOT NULL,
    ALTER COLUMN clause_end DROP NOT NULL,
    ALTER COLUMN clause_text DROP NOT NULL,
    ALTER COLUMN clause_sha256 DROP NOT NULL,
    ADD COLUMN semantic_rule_id TEXT,
    ADD COLUMN target_contract_version TEXT NOT NULL
        DEFAULT 'LEGACY_CLAUSE_V1'
        CHECK (target_contract_version IN (
            'LEGACY_CLAUSE_V1',
            'SOURCE_UNIT_FEEDBACK_V1'
        ));

ALTER TABLE rule_extraction_feedback
    ADD CONSTRAINT rule_extraction_feedback_batch_feedback_key
        UNIQUE (batch_id, feedback_id),
    ADD CONSTRAINT rule_extraction_feedback_semantic_rule_fkey
        FOREIGN KEY (batch_id, semantic_rule_id)
        REFERENCES rule_extraction_semantic_rule(
            batch_id, semantic_rule_id
        )
        ON DELETE RESTRICT,
    ADD CONSTRAINT rule_extraction_feedback_clause_contract_check
        CHECK (
            target_contract_version = 'SOURCE_UNIT_FEEDBACK_V1'
            OR (
                clause_id IS NOT NULL AND btrim(clause_id) <> ''
                AND clause_section IS NOT NULL
                AND clause_start IS NOT NULL AND clause_start >= 0
                AND clause_end IS NOT NULL AND clause_end > clause_start
                AND clause_text IS NOT NULL AND btrim(clause_text) <> ''
                AND clause_sha256 IS NOT NULL
                AND clause_sha256 ~ '^[0-9a-f]{64}$'
            )
        ),
    ADD CONSTRAINT rule_extraction_feedback_source_contract_check
        CHECK (
            (
                target_contract_version = 'LEGACY_CLAUSE_V1'
                AND semantic_rule_id IS NULL
            )
            OR (
                target_contract_version = 'SOURCE_UNIT_FEEDBACK_V1'
                AND (
                    feedback_kind = 'MISSING_RULE'
                    OR (
                        feedback_kind = 'WRONG_RULE'
                        AND semantic_rule_id IS NOT NULL
                        AND semantic_rule_id ~ '^rsr_[0-9a-f]{24}$'
                    )
                )
            )
        );

CREATE TABLE rule_extraction_feedback_unit (
    batch_id        UUID NOT NULL,
    feedback_id     UUID NOT NULL,
    unit_id         TEXT NOT NULL,
    ordinal         INTEGER NOT NULL CHECK (ordinal >= 0),
    PRIMARY KEY (feedback_id, unit_id),
    UNIQUE (feedback_id, ordinal),
    FOREIGN KEY (batch_id, feedback_id)
        REFERENCES rule_extraction_feedback(batch_id, feedback_id)
        ON DELETE CASCADE,
    FOREIGN KEY (batch_id, unit_id)
        REFERENCES rule_source_unit(batch_id, unit_id)
        ON DELETE RESTRICT
);

CREATE INDEX idx_rule_extraction_feedback_unit_unit
    ON rule_extraction_feedback_unit(batch_id, unit_id);

CREATE TABLE rule_extraction_feedback_evidence (
    batch_id        UUID NOT NULL,
    feedback_id     UUID NOT NULL,
    candidate_id    UUID NOT NULL,
    evidence_id     TEXT NOT NULL,
    ordinal         INTEGER NOT NULL CHECK (ordinal >= 0),
    PRIMARY KEY (feedback_id, ordinal),
    UNIQUE (feedback_id, evidence_id),
    FOREIGN KEY (batch_id, feedback_id)
        REFERENCES rule_extraction_feedback(batch_id, feedback_id)
        ON DELETE CASCADE,
    FOREIGN KEY (batch_id, candidate_id, evidence_id)
        REFERENCES rule_evidence(batch_id, candidate_id, evidence_id)
        ON DELETE RESTRICT
);

CREATE INDEX idx_rule_extraction_feedback_evidence_candidate
    ON rule_extraction_feedback_evidence(
        batch_id, candidate_id, evidence_id
    );

CREATE FUNCTION validate_rule_extraction_feedback_unit()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
DECLARE
    feedback_doc_id TEXT;
    feedback_batch_id UUID;
    unit_doc_id TEXT;
BEGIN
    SELECT doc_id, batch_id
      INTO feedback_doc_id, feedback_batch_id
    FROM rule_extraction_feedback
    WHERE feedback_id = NEW.feedback_id;
    SELECT doc_id
      INTO unit_doc_id
    FROM rule_source_unit
    WHERE batch_id = NEW.batch_id AND unit_id = NEW.unit_id;
    IF feedback_batch_id IS DISTINCT FROM NEW.batch_id
       OR unit_doc_id IS DISTINCT FROM feedback_doc_id THEN
        RAISE EXCEPTION 'feedback unit crosses batch or document'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END
$$;

CREATE TRIGGER trg_rule_extraction_feedback_unit_scope
    BEFORE INSERT ON rule_extraction_feedback_unit
    FOR EACH ROW
    EXECUTE FUNCTION validate_rule_extraction_feedback_unit();

CREATE FUNCTION validate_rule_extraction_feedback_evidence()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
DECLARE
    feedback_doc_id TEXT;
    feedback_batch_id UUID;
    feedback_kind_value TEXT;
    feedback_semantic_rule_id TEXT;
    evidence_doc_id TEXT;
    member_semantic_rule_id TEXT;
BEGIN
    SELECT doc_id, batch_id, feedback_kind, semantic_rule_id
      INTO feedback_doc_id, feedback_batch_id, feedback_kind_value,
           feedback_semantic_rule_id
    FROM rule_extraction_feedback
    WHERE feedback_id = NEW.feedback_id;
    IF feedback_kind_value <> 'WRONG_RULE' THEN
        RAISE EXCEPTION 'feedback evidence requires a wrong-rule feedback'
            USING ERRCODE = '23514';
    END IF;

    SELECT candidate.doc_id
      INTO evidence_doc_id
    FROM rule_evidence evidence
    JOIN rule_extraction_candidate candidate
      ON candidate.batch_id = evidence.batch_id
     AND candidate.candidate_id = evidence.candidate_id
    WHERE evidence.batch_id = NEW.batch_id
      AND evidence.candidate_id = NEW.candidate_id
      AND evidence.evidence_id = NEW.evidence_id;
    IF evidence_doc_id IS DISTINCT FROM feedback_doc_id THEN
        RAISE EXCEPTION 'feedback evidence crosses document'
            USING ERRCODE = '23514';
    END IF;

    SELECT member.semantic_rule_id
      INTO member_semantic_rule_id
    FROM rule_extraction_semantic_member member
    WHERE member.batch_id = NEW.batch_id
      AND member.candidate_id = NEW.candidate_id
      AND member.semantic_rule_id = feedback_semantic_rule_id;
    IF member_semantic_rule_id IS NULL THEN
        RAISE EXCEPTION 'feedback evidence is outside the semantic rule'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END
$$;

CREATE TRIGGER trg_rule_extraction_feedback_evidence_scope
    BEFORE INSERT ON rule_extraction_feedback_evidence
    FOR EACH ROW
    EXECUTE FUNCTION validate_rule_extraction_feedback_evidence();

ALTER TABLE rule_reextraction_job
    ADD COLUMN source_snapshot_sha256 CHAR(64),
    ADD COLUMN unit_snapshot_sha256 CHAR(64),
    ADD COLUMN skill_content_sha256 CHAR(64),
    ADD COLUMN extraction_version TEXT,
    ADD COLUMN prompt_key TEXT,
    ADD COLUMN prompt_version TEXT,
    ADD COLUMN schema_key TEXT,
    ADD COLUMN schema_version TEXT,
    ADD COLUMN reextraction_contract_version TEXT;

UPDATE rule_reextraction_job AS job
SET source_snapshot_sha256 = feedback.source_snapshot_sha256,
    unit_snapshot_sha256 = COALESCE((
        SELECT coverage.unit_snapshot_sha256
        FROM rule_extraction_coverage coverage
        WHERE coverage.batch_id = feedback.batch_id
          AND coverage.doc_id = feedback.doc_id
    ), feedback.source_snapshot_sha256),
    skill_content_sha256 = (
        SELECT skill.content_sha256
        FROM rule_extraction_skill_version skill
        WHERE skill.skill_version_id = job.skill_version_id
    ),
    extraction_version = CASE
        WHEN EXISTS (
            SELECT 1
            FROM rule_extraction_coverage coverage
            WHERE coverage.batch_id = feedback.batch_id
              AND coverage.doc_id = feedback.doc_id
              AND coverage.extraction_contract_version =
                  'SOURCE_UNIT_COVERAGE_V1'
        ) THEN 'source-unit-v1'
        ELSE 'legacy-v1'
    END,
    prompt_key = (
        SELECT batch.prompt_template_key
        FROM rule_extraction_batch batch
        WHERE batch.batch_id = feedback.batch_id
    ),
    prompt_version = (
        SELECT batch.prompt_template_version
        FROM rule_extraction_batch batch
        WHERE batch.batch_id = feedback.batch_id
    ),
    schema_key = (
        SELECT batch.response_schema_key
        FROM rule_extraction_batch batch
        WHERE batch.batch_id = feedback.batch_id
    ),
    schema_version = (
        SELECT batch.response_schema_version
        FROM rule_extraction_batch batch
        WHERE batch.batch_id = feedback.batch_id
    ),
    reextraction_contract_version = 'LEGACY_CLAUSE_V1'
FROM rule_extraction_feedback feedback
WHERE feedback.feedback_id = job.feedback_id;

ALTER TABLE rule_reextraction_job
    ALTER COLUMN source_snapshot_sha256 SET NOT NULL,
    ALTER COLUMN unit_snapshot_sha256 SET NOT NULL,
    ALTER COLUMN skill_content_sha256 SET NOT NULL,
    ALTER COLUMN extraction_version SET NOT NULL,
    ALTER COLUMN prompt_key SET NOT NULL,
    ALTER COLUMN prompt_version SET NOT NULL,
    ALTER COLUMN schema_key SET NOT NULL,
    ALTER COLUMN schema_version SET NOT NULL,
    ALTER COLUMN reextraction_contract_version SET NOT NULL,
    ADD CONSTRAINT rule_reextraction_job_source_snapshot_check
        CHECK (source_snapshot_sha256 ~ '^[0-9a-f]{64}$'),
    ADD CONSTRAINT rule_reextraction_job_unit_snapshot_check
        CHECK (unit_snapshot_sha256 ~ '^[0-9a-f]{64}$'),
    ADD CONSTRAINT rule_reextraction_job_skill_snapshot_check
        CHECK (skill_content_sha256 ~ '^[0-9a-f]{64}$'),
    ADD CONSTRAINT rule_reextraction_job_contract_check
        CHECK (reextraction_contract_version IN (
            'LEGACY_CLAUSE_V1',
            'SOURCE_UNIT_REEXTRACT_V1'
        ));

CREATE TABLE rule_reextraction_job_unit (
    job_id           UUID NOT NULL
                     REFERENCES rule_reextraction_job(job_id)
                     ON DELETE CASCADE,
    batch_id         UUID NOT NULL,
    unit_id          TEXT NOT NULL,
    original_ordinal INTEGER NOT NULL CHECK (original_ordinal >= 0),
    PRIMARY KEY (job_id, unit_id),
    UNIQUE (job_id, original_ordinal),
    FOREIGN KEY (batch_id, unit_id)
        REFERENCES rule_source_unit(batch_id, unit_id)
        ON DELETE RESTRICT
);

CREATE INDEX idx_rule_reextraction_job_unit_unit
    ON rule_reextraction_job_unit(batch_id, unit_id);

ALTER TABLE rule_source_unit_disposition
    ADD COLUMN revision INTEGER NOT NULL DEFAULT 1
        CHECK (revision > 0);

CREATE TABLE rule_source_unit_disposition_revision (
    batch_id           UUID NOT NULL,
    unit_id            TEXT NOT NULL,
    revision           INTEGER NOT NULL CHECK (revision > 0),
    disposition        TEXT NOT NULL
                       CHECK (disposition IN (
                           'RULE',
                           'ADVISORY',
                           'NOT_RELEVANT',
                           'UNSUPPORTED',
                           'NO_RULE_EXPLAINED'
                       )),
    disposition_source TEXT NOT NULL CHECK (btrim(disposition_source) <> ''),
    rationale          TEXT NOT NULL DEFAULT '',
    decided_by         TEXT NOT NULL CHECK (btrim(decided_by) <> ''),
    decided_at         TIMESTAMPTZ NOT NULL,
    extraction_version TEXT NOT NULL CHECK (btrim(extraction_version) <> ''),
    failure_code       TEXT NOT NULL DEFAULT '',
    failure_message    TEXT NOT NULL DEFAULT '',
    attempt_count      INTEGER NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
    split_depth        INTEGER NOT NULL DEFAULT 0 CHECK (split_depth >= 0),
    job_id             UUID REFERENCES rule_reextraction_job(job_id),
    created_at         TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (batch_id, unit_id, revision),
    FOREIGN KEY (batch_id, unit_id)
        REFERENCES rule_source_unit(batch_id, unit_id)
        ON DELETE CASCADE
);

INSERT INTO rule_source_unit_disposition_revision (
    batch_id, unit_id, revision, disposition, disposition_source,
    rationale, decided_by, decided_at, extraction_version,
    failure_code, failure_message, attempt_count, split_depth
)
SELECT batch_id, unit_id, revision, disposition, disposition_source,
       rationale, decided_by, decided_at, extraction_version,
       failure_code, failure_message, attempt_count, split_depth
FROM rule_source_unit_disposition
ON CONFLICT DO NOTHING;

CREATE FUNCTION reject_rule_source_unit_disposition_revision_change()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'rule source unit disposition revision is immutable'
        USING ERRCODE = '23514';
END
$$;

CREATE TRIGGER trg_rule_source_unit_disposition_revision_immutable
    BEFORE UPDATE ON rule_source_unit_disposition_revision
    FOR EACH ROW
    EXECUTE FUNCTION reject_rule_source_unit_disposition_revision_change();

ALTER TABLE rule_source_unit_candidate
    ADD COLUMN active BOOLEAN NOT NULL DEFAULT TRUE,
    ADD COLUMN generation INTEGER NOT NULL DEFAULT 1
        CHECK (generation > 0),
    ADD COLUMN retired_job_id UUID
        REFERENCES rule_reextraction_job(job_id),
    ADD COLUMN retired_at TIMESTAMPTZ,
    ADD COLUMN created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    ADD CONSTRAINT rule_source_unit_candidate_retirement_check
        CHECK (
            (active AND retired_job_id IS NULL AND retired_at IS NULL)
            OR
            (NOT active AND retired_job_id IS NOT NULL AND retired_at IS NOT NULL)
        );

CREATE INDEX idx_rule_source_unit_candidate_current
    ON rule_source_unit_candidate(batch_id, unit_id, candidate_id)
    WHERE active;

ALTER TABLE rule_extraction_semantic_rule
    DROP CONSTRAINT IF EXISTS rule_extraction_semantic_rule_status_check,
    ADD COLUMN retired_job_id UUID
        REFERENCES rule_reextraction_job(job_id),
    ADD COLUMN retired_at TIMESTAMPTZ,
    ADD CONSTRAINT rule_extraction_semantic_rule_status_check
        CHECK (status IN ('CURRENT', 'RETIRED')),
    ADD CONSTRAINT rule_extraction_semantic_rule_retirement_check
        CHECK (
            (status = 'CURRENT' AND retired_job_id IS NULL AND retired_at IS NULL)
            OR
            (status = 'RETIRED' AND retired_job_id IS NOT NULL AND retired_at IS NOT NULL)
        );

DROP TRIGGER IF EXISTS trg_rule_semantic_group_immutable
    ON rule_extraction_semantic_rule;

ALTER TABLE rule_extraction_semantic_member
    ADD COLUMN active BOOLEAN NOT NULL DEFAULT TRUE,
    ADD COLUMN retired_job_id UUID
        REFERENCES rule_reextraction_job(job_id),
    ADD COLUMN retired_at TIMESTAMPTZ,
    ADD CONSTRAINT rule_extraction_semantic_member_retirement_check
        CHECK (
            (active AND retired_job_id IS NULL AND retired_at IS NULL)
            OR
            (NOT active AND retired_job_id IS NOT NULL AND retired_at IS NOT NULL)
        );

CREATE INDEX idx_rule_extraction_semantic_member_current
    ON rule_extraction_semantic_member(batch_id, semantic_rule_id, candidate_id)
    WHERE active;

COMMENT ON TABLE rule_extraction_feedback_unit IS
    '新批次反馈固定的服务端来源单元集合；不采信浏览器重新切分的条款文本';
COMMENT ON TABLE rule_extraction_feedback_evidence IS
    '误抽反馈实际选择的不可变规则证据';
COMMENT ON TABLE rule_reextraction_job_unit IS
    '重新抽取任务入队时冻结的请求单元及原始序号';
COMMENT ON TABLE rule_source_unit_disposition_revision IS
    '来源单元处置的 append-only 修订历史';
COMMENT ON COLUMN rule_source_unit_candidate.active IS
    '当前候选映射；退役映射保留用于历史追溯';
