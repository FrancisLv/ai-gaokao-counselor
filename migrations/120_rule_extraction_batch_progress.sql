-- 规则抽取运行进度；只记录恢复与基础设施状态，不承载最终覆盖或规则候选。

CREATE TABLE rule_extraction_batch_progress (
    batch_id              UUID PRIMARY KEY
                          REFERENCES rule_extraction_batch(batch_id)
                          ON DELETE CASCADE,
    state                 TEXT NOT NULL
                          CHECK (state IN (
                              'RUNNING',
                              'RECOVERING',
                              'INFRASTRUCTURE_FAILURE'
                          )),
    recovery_count        INTEGER NOT NULL DEFAULT 0
                          CHECK (recovery_count >= 0),
    last_failure_code     TEXT NOT NULL DEFAULT '',
    last_failure_message  TEXT NOT NULL DEFAULT '',
    retryable             BOOLEAN NOT NULL DEFAULT FALSE,
    updated_at            TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CHECK (
        (state = 'INFRASTRUCTURE_FAILURE' AND retryable)
        OR (state <> 'INFRASTRUCTURE_FAILURE' AND NOT retryable)
    )
);

COMMENT ON TABLE rule_extraction_batch_progress IS
    '规则抽取运行态：恢复中、恢复次数和可重试的基础设施失败；不是最终覆盖账本。';
