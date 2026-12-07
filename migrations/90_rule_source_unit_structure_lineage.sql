-- 章程解析结构产物与 #52 来源单元血缘；89 已由来源单元抽取占用。

ALTER TABLE charter_processing_artifact
    DROP CONSTRAINT IF EXISTS charter_processing_artifact_artifact_kind_check;

ALTER TABLE charter_processing_artifact
    ADD CONSTRAINT charter_processing_artifact_artifact_kind_check
    CHECK (artifact_kind IN (
        'PARSED_TEXT',
        'PARSED_STRUCTURE',
        'CHUNK_SET',
        'RULE_EXTRACTION_BATCH'
    ));

DO $$
BEGIN
    IF to_regclass('public.rule_source_unit') IS NOT NULL THEN
        ALTER TABLE rule_source_unit
            ADD COLUMN structure_block_id TEXT NOT NULL DEFAULT '',
            ADD COLUMN parse_structure_sha256 CHAR(64)
                CHECK (
                    parse_structure_sha256 IS NULL
                    OR parse_structure_sha256 ~ '^[0-9a-f]{64}$'
                ),
            ADD COLUMN quality_policy_version TEXT NOT NULL DEFAULT '';

        CREATE INDEX idx_rule_source_unit_structure_block
            ON rule_source_unit(batch_id, doc_id, structure_block_id)
            WHERE structure_block_id <> '';
    END IF;
END
$$;
