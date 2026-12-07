-- 章程解析结构产物与旧 parsed-text-v1 并行保存；89 已由来源单元抽取占用。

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
