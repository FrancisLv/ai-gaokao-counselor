-- 规则来源单元覆盖账本：以条款/编号子项/段落/表格行为完整性单位。
-- 本迁移只建立结构事实；逐单元模型抽取和批准门禁由后续票接入。

ALTER TABLE rule_extraction_batch
    ADD COLUMN extraction_contract_version TEXT NOT NULL
        DEFAULT 'LEGACY_CHUNK_V1'
        CHECK (extraction_contract_version IN (
            'LEGACY_CHUNK_V1',
            'SOURCE_UNIT_COVERAGE_V1'
        ));

CREATE TABLE rule_source_unit (
    batch_id                    UUID NOT NULL
                                REFERENCES rule_extraction_batch(batch_id)
                                ON DELETE CASCADE,
    doc_id                      TEXT NOT NULL CHECK (btrim(doc_id) <> ''),
    revision_id                 UUID NOT NULL
                                REFERENCES charter_revision(revision_id)
                                ON DELETE RESTRICT,
    unit_id                     TEXT NOT NULL
                                CHECK (unit_id ~ '^rsu_[0-9a-f]{24}$'),
    clause_group_id             TEXT NOT NULL
                                CHECK (clause_group_id ~ '^rsg_[0-9a-f]{24}$'),
    ordinal                     INTEGER NOT NULL CHECK (ordinal >= 0),
    source_section              TEXT NOT NULL DEFAULT '',
    start_offset                INTEGER NOT NULL CHECK (start_offset >= 0),
    end_offset                  INTEGER NOT NULL
                                CHECK (end_offset > start_offset),
    text_content                TEXT NOT NULL CHECK (btrim(text_content) <> ''),
    text_sha256                 CHAR(64) NOT NULL
                                CHECK (text_sha256 ~ '^[0-9a-f]{64}$'),
    unit_type                   TEXT NOT NULL
                                CHECK (unit_type IN (
                                    'ARTICLE',
                                    'ITEM',
                                    'PARAGRAPH',
                                    'TABLE_ROW'
                                )),
    unit_role                   TEXT NOT NULL DEFAULT 'BODY'
                                CHECK (unit_role IN (
                                    'BODY',
                                    'INTRODUCTION',
                                    'CONDITION',
                                    'MAJOR_LIST',
                                    'EXCEPTION',
                                    'EXPLANATION'
                                )),
    hard_cue                    BOOLEAN NOT NULL DEFAULT FALSE,
    hard_cue_kinds              TEXT[] NOT NULL DEFAULT ARRAY[]::TEXT[],
    unitization_version         TEXT NOT NULL
                                CHECK (btrim(unitization_version) <> ''),
    hard_cue_inventory_version  TEXT NOT NULL
                                CHECK (btrim(hard_cue_inventory_version) <> ''),
    created_at                  TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (batch_id, unit_id),
    UNIQUE (batch_id, doc_id, ordinal),
    UNIQUE (batch_id, doc_id, start_offset, end_offset, unit_type),
    CHECK (char_length(text_content) = end_offset - start_offset),
    CHECK (hard_cue = (cardinality(hard_cue_kinds) > 0))
);

CREATE INDEX idx_rule_source_unit_document
    ON rule_source_unit(batch_id, doc_id, ordinal);

CREATE INDEX idx_rule_source_unit_group
    ON rule_source_unit(batch_id, doc_id, clause_group_id, ordinal);

CREATE INDEX idx_rule_source_unit_hard_cue
    ON rule_source_unit(batch_id, doc_id)
    WHERE hard_cue;

CREATE FUNCTION reject_rule_source_unit_identity_update()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'rule source unit identity is immutable'
        USING ERRCODE = '23514';
END
$$;

CREATE TRIGGER trg_rule_source_unit_identity_immutable
    BEFORE UPDATE ON rule_source_unit
    FOR EACH ROW
    EXECUTE FUNCTION reject_rule_source_unit_identity_update();

CREATE TABLE rule_source_unit_disposition (
    batch_id                    UUID NOT NULL,
    unit_id                     TEXT NOT NULL,
    disposition                 TEXT NOT NULL
                                CHECK (disposition IN (
                                    'RULE',
                                    'ADVISORY',
                                    'NOT_RELEVANT',
                                    'UNSUPPORTED',
                                    'NO_RULE_EXPLAINED'
                                )),
    disposition_source          TEXT NOT NULL
                                CHECK (btrim(disposition_source) <> ''),
    rationale                   TEXT NOT NULL DEFAULT '',
    decided_by                  TEXT NOT NULL
                                CHECK (btrim(decided_by) <> ''),
    decided_at                  TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (batch_id, unit_id),
    FOREIGN KEY (batch_id, unit_id)
        REFERENCES rule_source_unit(batch_id, unit_id)
        ON DELETE CASCADE
);

CREATE TABLE rule_source_unit_candidate (
    batch_id                    UUID NOT NULL,
    unit_id                     TEXT NOT NULL,
    candidate_id                UUID NOT NULL
                                REFERENCES rule_extraction_candidate(candidate_id)
                                ON DELETE CASCADE,
    PRIMARY KEY (batch_id, unit_id, candidate_id),
    FOREIGN KEY (batch_id, unit_id)
        REFERENCES rule_source_unit(batch_id, unit_id)
        ON DELETE CASCADE
);

CREATE INDEX idx_rule_source_unit_candidate_candidate
    ON rule_source_unit_candidate(candidate_id);

CREATE FUNCTION validate_rule_source_unit_candidate_batch()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
DECLARE
    candidate_batch_id UUID;
BEGIN
    SELECT batch_id INTO candidate_batch_id
    FROM rule_extraction_candidate
    WHERE candidate_id = NEW.candidate_id;
    IF candidate_batch_id IS DISTINCT FROM NEW.batch_id THEN
        RAISE EXCEPTION 'rule source unit candidate belongs to another batch'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END
$$;

CREATE TRIGGER trg_rule_source_unit_candidate_batch
    BEFORE INSERT ON rule_source_unit_candidate
    FOR EACH ROW
    EXECUTE FUNCTION validate_rule_source_unit_candidate_batch();

CREATE TABLE rule_extraction_coverage (
    batch_id                    UUID NOT NULL,
    doc_id                      TEXT NOT NULL CHECK (btrim(doc_id) <> ''),
    revision_id                 UUID NOT NULL
                                REFERENCES charter_revision(revision_id)
                                ON DELETE RESTRICT,
    extraction_contract_version TEXT NOT NULL
                                CHECK (extraction_contract_version =
                                    'SOURCE_UNIT_COVERAGE_V1'),
    unitization_version         TEXT NOT NULL,
    hard_cue_inventory_version  TEXT NOT NULL,
    source_snapshot_sha256      CHAR(64) NOT NULL
                                CHECK (source_snapshot_sha256 ~ '^[0-9a-f]{64}$'),
    unit_snapshot_sha256        CHAR(64) NOT NULL
                                CHECK (unit_snapshot_sha256 ~ '^[0-9a-f]{64}$'),
    ledger_sha256               CHAR(64) NOT NULL
                                CHECK (ledger_sha256 ~ '^[0-9a-f]{64}$'),
    total_units                 INTEGER NOT NULL CHECK (total_units > 0),
    hard_cue_units              INTEGER NOT NULL CHECK (hard_cue_units >= 0),
    disposed_units              INTEGER NOT NULL CHECK (disposed_units >= 0),
    unresolved_units            INTEGER NOT NULL CHECK (unresolved_units >= 0),
    unresolved_zero_candidate_units INTEGER NOT NULL
                                CHECK (unresolved_zero_candidate_units >= 0),
    rule_units                  INTEGER NOT NULL CHECK (rule_units >= 0),
    advisory_units              INTEGER NOT NULL CHECK (advisory_units >= 0),
    not_relevant_units          INTEGER NOT NULL CHECK (not_relevant_units >= 0),
    unsupported_units           INTEGER NOT NULL CHECK (unsupported_units >= 0),
    no_rule_explained_units     INTEGER NOT NULL
                                CHECK (no_rule_explained_units >= 0),
    candidate_count             INTEGER NOT NULL CHECK (candidate_count >= 0),
    created_at                  TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (batch_id, doc_id),
    FOREIGN KEY (batch_id)
        REFERENCES rule_extraction_batch(batch_id)
        ON DELETE CASCADE,
    CHECK (hard_cue_units <= total_units),
    CHECK (unresolved_zero_candidate_units <= unresolved_units),
    CHECK (disposed_units + unresolved_units = total_units),
    CHECK (rule_units + advisory_units + not_relevant_units +
           unsupported_units + no_rule_explained_units = disposed_units)
);

COMMENT ON COLUMN rule_extraction_batch.extraction_contract_version IS
    '历史批次为 LEGACY_CHUNK_V1；存在来源单元账本的新批次为 SOURCE_UNIT_COVERAGE_V1';
COMMENT ON TABLE rule_source_unit IS
    '确定性枚举的不可变规则来源单元；字符偏移相对完整 PARSED_TEXT';
COMMENT ON TABLE rule_source_unit_disposition IS
    '规则来源单元的唯一处置结果；缺失行表示尚未处置';
COMMENT ON TABLE rule_source_unit_candidate IS
    '现有 chunk 级候选与规则来源单元的证据级映射；仅精确对应时建立';
COMMENT ON TABLE rule_extraction_coverage IS
    '单份章程的持久覆盖汇总，供审核读取与后续批准门禁共享';
