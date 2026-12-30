-- #164：异步 run 的 OTel Trace 上下文。
-- 运行时排障身份与业务 run_id 分离；历史 run 保持 NULL。

ALTER TABLE run
    ADD COLUMN IF NOT EXISTS otel_trace_id CHAR(32),
    ADD COLUMN IF NOT EXISTS otel_root_span_id CHAR(16),
    ADD COLUMN IF NOT EXISTS otel_last_attempt_span_id CHAR(16),
    ADD COLUMN IF NOT EXISTS otel_trace_sampled BOOLEAN;

ALTER TABLE run
    DROP CONSTRAINT IF EXISTS run_otel_trace_id_format;
ALTER TABLE run
    ADD CONSTRAINT run_otel_trace_id_format
    CHECK (
        otel_trace_id IS NULL
        OR (
            otel_trace_id ~ '^[0-9a-f]{32}$'
            AND otel_trace_id !~ '^0{32}$'
        )
    );

ALTER TABLE run
    DROP CONSTRAINT IF EXISTS run_otel_root_span_id_format;
ALTER TABLE run
    ADD CONSTRAINT run_otel_root_span_id_format
    CHECK (
        otel_root_span_id IS NULL
        OR (
            otel_root_span_id ~ '^[0-9a-f]{16}$'
            AND otel_root_span_id !~ '^0{16}$'
        )
    );

ALTER TABLE run
    DROP CONSTRAINT IF EXISTS run_otel_last_attempt_span_id_format;
ALTER TABLE run
    ADD CONSTRAINT run_otel_last_attempt_span_id_format
    CHECK (
        otel_last_attempt_span_id IS NULL
        OR (
            otel_last_attempt_span_id ~ '^[0-9a-f]{16}$'
            AND otel_last_attempt_span_id !~ '^0{16}$'
        )
    );

ALTER TABLE run
    DROP CONSTRAINT IF EXISTS run_otel_trace_context_complete;
ALTER TABLE run
    ADD CONSTRAINT run_otel_trace_context_complete
    CHECK (
        (
            otel_trace_id IS NULL
            AND otel_root_span_id IS NULL
            AND otel_last_attempt_span_id IS NULL
            AND otel_trace_sampled IS NULL
        )
        OR (
            otel_trace_id IS NOT NULL
            AND otel_root_span_id IS NOT NULL
            AND otel_trace_sampled IS NOT NULL
        )
    );

COMMENT ON COLUMN run.otel_trace_id IS
    '一次 run 的逻辑 OpenTelemetry trace_id；与业务 run_id 分离。';
COMMENT ON COLUMN run.otel_root_span_id IS
    '创建 run 时绑定的根/提交 Span ID，用于异步 worker 恢复远端父上下文。';
COMMENT ON COLUMN run.otel_last_attempt_span_id IS
    '最近一次租约执行尝试的 Span ID，用于恢复时建立 Span Link。';
COMMENT ON COLUMN run.otel_trace_sampled IS
    '创建 run 时继承的采样标记；不作为业务结果字段。';
