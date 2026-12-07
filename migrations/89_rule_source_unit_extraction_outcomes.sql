-- 逐来源单元抽取的稳定异常与处置身份。
-- 历史覆盖账本行的 extraction_version 保持 legacy-v1；新批次显式写入 source-unit-v1。

ALTER TABLE rule_source_unit_disposition
    ADD COLUMN extraction_version TEXT NOT NULL DEFAULT 'legacy-v1'
        CHECK (btrim(extraction_version) <> ''),
    ADD COLUMN failure_code TEXT NOT NULL DEFAULT ''
        CHECK (
            failure_code = ''
            OR failure_code ~ '^[A-Z][A-Z0-9_]{2,63}$'
        ),
    ADD COLUMN failure_message TEXT NOT NULL DEFAULT '',
    ADD COLUMN attempt_count INTEGER NOT NULL DEFAULT 0
        CHECK (attempt_count >= 0),
    ADD COLUMN split_depth INTEGER NOT NULL DEFAULT 0
        CHECK (split_depth >= 0);

CREATE INDEX idx_rule_source_unit_disposition_failure
    ON rule_source_unit_disposition(batch_id, unit_id, failure_code)
    WHERE failure_code <> '';

COMMENT ON COLUMN rule_source_unit_disposition.extraction_version IS
    '生成该单元处置的抽取契约版本';
COMMENT ON COLUMN rule_source_unit_disposition.failure_code IS
    '无法恢复时的稳定异常码；空字符串表示正常语义处置';
COMMENT ON COLUMN rule_source_unit_disposition.failure_message IS
    '绑定具体来源单元和批次尝试的失败原因';
