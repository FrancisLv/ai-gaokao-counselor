-- 规则抽取并发配置的验收证据与批次实际并发度。

ALTER TABLE rule_extraction_batch
    ADD COLUMN batch_concurrency INTEGER NOT NULL DEFAULT 1
        CHECK (batch_concurrency BETWEEN 1 AND 8);

COMMENT ON COLUMN rule_extraction_batch.batch_concurrency IS
    '该抽取批次实际使用的来源单元批次并发度；历史批次按 1 解释。';

CREATE TABLE charter_rule_extraction_concurrency_acceptance (
    acceptance_id                     TEXT PRIMARY KEY
                                      CHECK (btrim(acceptance_id) <> ''),
    serial_batch_id                   UUID NOT NULL
                                      REFERENCES rule_extraction_batch(batch_id)
                                      ON DELETE RESTRICT,
    concurrent_batch_id               UUID NOT NULL
                                      REFERENCES rule_extraction_batch(batch_id)
                                      ON DELETE RESTRICT,
    source_snapshot_sha256            CHAR(64) NOT NULL
                                      CHECK (
                                          source_snapshot_sha256
                                          ~ '^[0-9a-f]{64}$'
                                      ),
    serial_concurrency                INTEGER NOT NULL
                                      CHECK (serial_concurrency = 1),
    concurrent_concurrency            INTEGER NOT NULL
                                      CHECK (
                                          concurrent_concurrency BETWEEN 2 AND 8
                                      ),
    performance_target_ms             BIGINT NOT NULL
                                      CHECK (performance_target_ms > 0),
    serial_elapsed_ms                 BIGINT NOT NULL
                                      CHECK (serial_elapsed_ms >= 0),
    concurrent_elapsed_ms             BIGINT NOT NULL
                                      CHECK (concurrent_elapsed_ms >= 0),
    serial_call_count                 INTEGER NOT NULL
                                      CHECK (serial_call_count >= 0),
    concurrent_call_count             INTEGER NOT NULL
                                      CHECK (concurrent_call_count >= 0),
    concurrent_recovery_count         INTEGER NOT NULL
                                      CHECK (concurrent_recovery_count >= 0),
    serial_permanent_failure_count    INTEGER NOT NULL
                                      CHECK (serial_permanent_failure_count >= 0),
    concurrent_permanent_failure_count INTEGER NOT NULL
                                      CHECK (
                                          concurrent_permanent_failure_count >= 0
                                      ),
    semantic_equal                    BOOLEAN NOT NULL,
    semantic_report_sha256            CHAR(64) NOT NULL UNIQUE
                                      CHECK (
                                          semantic_report_sha256
                                          ~ '^[0-9a-f]{64}$'
                                      ),
    acceptance_status                 TEXT NOT NULL
                                      CHECK (
                                          acceptance_status IN ('PASS', 'FAIL')
                                      ),
    report                            JSONB NOT NULL
                                      CHECK (jsonb_typeof(report) = 'object'),
    verified_by                       TEXT NOT NULL
                                      CHECK (btrim(verified_by) <> ''),
    verified_at                       TIMESTAMPTZ NOT NULL
                                      DEFAULT clock_timestamp(),
    CHECK (serial_batch_id <> concurrent_batch_id),
    CHECK (
        acceptance_status <> 'PASS'
        OR (
            semantic_equal
            AND concurrent_permanent_failure_count
                <= serial_permanent_failure_count
            AND concurrent_elapsed_ms <= performance_target_ms
        )
    )
);

CREATE UNIQUE INDEX uq_concurrency_acceptance_batch_pair
    ON charter_rule_extraction_concurrency_acceptance(
        serial_batch_id,
        concurrent_batch_id
    );

CREATE FUNCTION reject_charter_rule_concurrency_acceptance_change()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'charter rule concurrency acceptance is immutable'
        USING ERRCODE = '23514';
END
$$;

CREATE TRIGGER trg_charter_rule_concurrency_acceptance_immutable
    BEFORE UPDATE OR DELETE
    ON charter_rule_extraction_concurrency_acceptance
    FOR EACH ROW
    EXECUTE FUNCTION reject_charter_rule_concurrency_acceptance_change();

COMMENT ON TABLE charter_rule_extraction_concurrency_acceptance IS
    '串行与并发真实批次的不可变语义和性能验收证据；不是抽取版本 golden 评测。';
