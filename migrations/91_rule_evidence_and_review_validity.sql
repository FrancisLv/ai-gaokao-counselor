-- 规则级原文证据、审核快照及服务端可复核的失效边界。
-- 偏移相对对应 rule_source_unit.text_content，按 PostgreSQL 字符（Unicode
-- code point）计数，左闭右开；完整章程偏移由单元 start_offset 派生。

ALTER TABLE rule_extraction_candidate
    ADD CONSTRAINT rule_extraction_candidate_batch_candidate_key
    UNIQUE (batch_id, candidate_id);

CREATE TABLE rule_evidence (
    batch_id             UUID NOT NULL,
    candidate_id         UUID NOT NULL,
    evidence_id          TEXT NOT NULL
                         CHECK (evidence_id ~ '^ev_[0-9a-f]{32}$'),
    source_unit_id       TEXT NOT NULL,
    quote                TEXT NOT NULL CHECK (btrim(quote) <> ''),
    start_offset         INTEGER NOT NULL CHECK (start_offset >= 0),
    end_offset           INTEGER NOT NULL CHECK (end_offset > start_offset),
    quote_sha256         CHAR(64) NOT NULL
                         CHECK (quote_sha256 ~ '^[0-9a-f]{64}$'),
    source_unit_sha256   CHAR(64) NOT NULL
                         CHECK (source_unit_sha256 ~ '^[0-9a-f]{64}$'),
    evidence_role        TEXT NOT NULL
                         CHECK (evidence_role IN (
                             'CONDITION',
                             'MAJOR_SCOPE',
                             'EXCEPTION',
                             'SUPPORT'
                         )),
    ordinal              INTEGER NOT NULL CHECK (ordinal >= 0),
    created_at           TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (batch_id, candidate_id, ordinal),
    UNIQUE (batch_id, candidate_id, evidence_id),
    UNIQUE (
        batch_id, candidate_id, source_unit_id,
        start_offset, end_offset, evidence_role
    ),
    FOREIGN KEY (batch_id, candidate_id)
        REFERENCES rule_extraction_candidate(batch_id, candidate_id)
        ON DELETE CASCADE,
    FOREIGN KEY (batch_id, source_unit_id)
        REFERENCES rule_source_unit(batch_id, unit_id)
        ON DELETE CASCADE,
    CHECK (end_offset - start_offset = char_length(quote))
);

CREATE INDEX idx_rule_evidence_candidate
    ON rule_evidence(batch_id, candidate_id, ordinal);

CREATE INDEX idx_rule_evidence_source_unit
    ON rule_evidence(batch_id, source_unit_id, candidate_id);

CREATE FUNCTION validate_rule_evidence_location()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
DECLARE
    unit_text TEXT;
    unit_doc_id TEXT;
    unit_sha256 CHAR(64);
    candidate_doc_id TEXT;
    source_slice TEXT;
BEGIN
    SELECT text_content, doc_id, text_sha256
      INTO unit_text, unit_doc_id, unit_sha256
    FROM rule_source_unit
    WHERE batch_id = NEW.batch_id
      AND unit_id = NEW.source_unit_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'rule evidence source unit does not exist'
            USING ERRCODE = '23514';
    END IF;

    SELECT doc_id
      INTO candidate_doc_id
    FROM rule_extraction_candidate
    WHERE batch_id = NEW.batch_id
      AND candidate_id = NEW.candidate_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'rule evidence candidate does not exist in batch'
            USING ERRCODE = '23514';
    END IF;
    IF candidate_doc_id IS DISTINCT FROM unit_doc_id THEN
        RAISE EXCEPTION 'rule evidence candidate and source unit cross documents'
            USING ERRCODE = '23514';
    END IF;
    IF NOT EXISTS (
        SELECT 1
        FROM rule_source_unit_candidate
        WHERE batch_id = NEW.batch_id
          AND unit_id = NEW.source_unit_id
          AND candidate_id = NEW.candidate_id
    ) THEN
        RAISE EXCEPTION 'rule evidence source unit is not mapped to candidate'
            USING ERRCODE = '23514';
    END IF;
    IF NEW.end_offset > char_length(unit_text) THEN
        RAISE EXCEPTION 'rule evidence span exceeds source unit'
            USING ERRCODE = '23514';
    END IF;

    source_slice := substr(
        unit_text,
        NEW.start_offset + 1,
        NEW.end_offset - NEW.start_offset
    );
    IF source_slice IS DISTINCT FROM NEW.quote THEN
        RAISE EXCEPTION 'rule evidence quote does not match source unit span'
            USING ERRCODE = '23514';
    END IF;
    IF NEW.source_unit_sha256 IS DISTINCT FROM unit_sha256 THEN
        RAISE EXCEPTION 'rule evidence source unit hash mismatch'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END
$$;

CREATE TRIGGER trg_rule_evidence_location
    BEFORE INSERT ON rule_evidence
    FOR EACH ROW
    EXECUTE FUNCTION validate_rule_evidence_location();

CREATE FUNCTION reject_rule_evidence_update()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'rule evidence is immutable'
        USING ERRCODE = '23514';
END
$$;

CREATE TRIGGER trg_rule_evidence_immutable
    BEFORE UPDATE ON rule_evidence
    FOR EACH ROW
    EXECUTE FUNCTION reject_rule_evidence_update();

CREATE TABLE rule_extraction_review_attestation (
    attestation_id          UUID PRIMARY KEY,
    batch_id                UUID NOT NULL,
    doc_id                  TEXT NOT NULL CHECK (btrim(doc_id) <> ''),
    revision_id             UUID NOT NULL
                            REFERENCES charter_revision(revision_id)
                            ON DELETE RESTRICT,
    source_snapshot_sha256  CHAR(64) NOT NULL
                            CHECK (source_snapshot_sha256 ~ '^[0-9a-f]{64}$'),
    unit_snapshot_sha256    CHAR(64) NOT NULL
                            CHECK (unit_snapshot_sha256 ~ '^[0-9a-f]{64}$'),
    coverage_ledger_sha256  CHAR(64) NOT NULL
                            CHECK (coverage_ledger_sha256 ~ '^[0-9a-f]{64}$'),
    evidence_set_sha256     CHAR(64) NOT NULL
                            CHECK (evidence_set_sha256 ~ '^[0-9a-f]{64}$'),
    review_snapshot_sha256  CHAR(64) NOT NULL
                            CHECK (review_snapshot_sha256 ~ '^[0-9a-f]{64}$'),
    attested_by             TEXT NOT NULL CHECK (btrim(attested_by) <> ''),
    attested_at             TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (batch_id, doc_id, review_snapshot_sha256),
    FOREIGN KEY (batch_id, doc_id)
        REFERENCES rule_extraction_coverage(batch_id, doc_id)
        ON DELETE CASCADE
);

CREATE INDEX idx_rule_extraction_review_attestation_latest
    ON rule_extraction_review_attestation(batch_id, doc_id, attested_at DESC);

CREATE FUNCTION reject_rule_extraction_review_attestation_change()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'rule extraction review attestation is immutable'
        USING ERRCODE = '23514';
END
$$;

CREATE TRIGGER trg_rule_extraction_review_attestation_immutable
    BEFORE UPDATE ON rule_extraction_review_attestation
    FOR EACH ROW
    EXECUTE FUNCTION reject_rule_extraction_review_attestation_change();

COMMENT ON TABLE rule_evidence IS
    '规则级精确原文证据；span 相对来源单元，哈希由应用确定性生成并由服务端复核';
COMMENT ON TABLE rule_extraction_review_attestation IS
    '完成抽取审核时的不可变快照；来源、账本或证据集变化后仅用于追溯';
