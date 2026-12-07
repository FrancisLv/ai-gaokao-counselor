-- #59：批准完整性快照、解析质量失效链和 legacy 只读兜底。

ALTER TABLE rule_extraction_review_attestation
    ADD COLUMN parse_artifact_id TEXT NOT NULL DEFAULT '',
    ADD COLUMN parse_artifact_sha256 CHAR(64) NOT NULL
        DEFAULT repeat('0', 64)
        CHECK (parse_artifact_sha256 ~ '^[0-9a-f]{64}$'),
    ADD COLUMN parse_quality_policy_version TEXT NOT NULL DEFAULT '',
    ADD COLUMN parse_quality_status TEXT NOT NULL DEFAULT '',
    ADD COLUMN parse_quality_diagnostics_sha256 CHAR(64) NOT NULL
        DEFAULT repeat('0', 64)
        CHECK (parse_quality_diagnostics_sha256 ~ '^[0-9a-f]{64}$');

CREATE TABLE charter_rule_set_approval_attestation (
    rule_set_id                 UUID PRIMARY KEY
                                REFERENCES charter_rule_set(rule_set_id)
                                ON DELETE CASCADE,
    batch_id                    UUID NOT NULL
                                REFERENCES rule_extraction_batch(batch_id)
                                ON DELETE CASCADE,
    doc_id                      TEXT NOT NULL CHECK (btrim(doc_id) <> ''),
    revision_id                 UUID NOT NULL
                                REFERENCES charter_revision(revision_id)
                                ON DELETE RESTRICT,
    review_attestation_id       UUID NOT NULL
                                REFERENCES rule_extraction_review_attestation(
                                    attestation_id
                                )
                                ON DELETE RESTRICT,
    extraction_contract_version TEXT NOT NULL
                                CHECK (
                                    extraction_contract_version =
                                    'SOURCE_UNIT_COVERAGE_V1'
                                ),
    extraction_version          TEXT NOT NULL
                                CHECK (btrim(extraction_version) <> ''),
    prompt_key                  TEXT NOT NULL,
    prompt_version              TEXT NOT NULL,
    schema_key                  TEXT NOT NULL,
    schema_version              TEXT NOT NULL,
    unitization_version         TEXT NOT NULL,
    hard_cue_inventory_version  TEXT NOT NULL,
    source_snapshot_sha256      CHAR(64) NOT NULL
                                CHECK (
                                    source_snapshot_sha256
                                    ~ '^[0-9a-f]{64}$'
                                ),
    unit_snapshot_sha256        CHAR(64) NOT NULL
                                CHECK (
                                    unit_snapshot_sha256
                                    ~ '^[0-9a-f]{64}$'
                                ),
    coverage_ledger_sha256      CHAR(64) NOT NULL
                                CHECK (
                                    coverage_ledger_sha256
                                    ~ '^[0-9a-f]{64}$'
                                ),
    evidence_set_sha256         CHAR(64) NOT NULL
                                CHECK (
                                    evidence_set_sha256
                                    ~ '^[0-9a-f]{64}$'
                                ),
    parse_quality_snapshot_sha256 CHAR(64) NOT NULL
                                CHECK (
                                    parse_quality_snapshot_sha256
                                    ~ '^[0-9a-f]{64}$'
                                ),
    coverage_stats              JSONB NOT NULL
                                CHECK (jsonb_typeof(coverage_stats) = 'object'),
    scope_dependency_sha256     JSONB NOT NULL
                                CHECK (
                                    jsonb_typeof(scope_dependency_sha256) =
                                    'array'
                                ),
    rules_sha256                CHAR(64) NOT NULL
                                CHECK (rules_sha256 ~ '^[0-9a-f]{64}$'),
    approval_snapshot_sha256    CHAR(64) NOT NULL
                                CHECK (
                                    approval_snapshot_sha256
                                    ~ '^[0-9a-f]{64}$'
                                ),
    selected_provinces          TEXT[] NOT NULL
                                CHECK (cardinality(selected_provinces) > 0),
    approved_by                 TEXT NOT NULL
                                CHECK (btrim(approved_by) <> ''),
    approved_at                 TIMESTAMPTZ NOT NULL
                                DEFAULT clock_timestamp()
);

CREATE INDEX idx_charter_rule_set_approval_batch_document
    ON charter_rule_set_approval_attestation(
        batch_id, doc_id, approved_at DESC
    );

CREATE FUNCTION reject_charter_rule_set_approval_change()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'charter rule set approval attestation is immutable'
        USING ERRCODE = '23514';
END
$$;

CREATE TRIGGER trg_charter_rule_set_approval_immutable
    BEFORE UPDATE ON charter_rule_set_approval_attestation
    FOR EACH ROW
    EXECUTE FUNCTION reject_charter_rule_set_approval_change();

CREATE FUNCTION guard_charter_rule_set_source_unit_contract()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
DECLARE
    contract_version TEXT;
BEGIN
    IF TG_OP = 'INSERT' THEN
        SELECT extraction_contract_version INTO contract_version
        FROM rule_extraction_batch
        WHERE batch_id = NEW.batch_id;
        IF contract_version IS DISTINCT FROM
           'SOURCE_UNIT_COVERAGE_V1' THEN
            RAISE EXCEPTION 'legacy charter batch is read only'
                USING ERRCODE = '23514';
        END IF;
        RETURN NEW;
    END IF;

    IF NEW.status = 'PUBLISHED' AND OLD.status <> 'PUBLISHED' THEN
        IF NOT EXISTS (
            SELECT 1
            FROM charter_rule_set_approval_attestation
            WHERE rule_set_id = NEW.rule_set_id
              AND batch_id = NEW.batch_id
              AND doc_id = NEW.doc_id
        ) THEN
            RAISE EXCEPTION 'rule set approval attestation required'
                USING ERRCODE = '23514';
        END IF;
    END IF;
    RETURN NEW;
END
$$;

CREATE TRIGGER trg_charter_rule_set_source_unit_contract
    BEFORE INSERT OR UPDATE ON charter_rule_set
    FOR EACH ROW
    EXECUTE FUNCTION guard_charter_rule_set_source_unit_contract();

COMMENT ON TABLE charter_rule_set_approval_attestation IS
    '章程规则集批准的不可变完整性快照；规则哈希与批准证据身份分离保存。';
