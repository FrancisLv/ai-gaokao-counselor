-- #158：持久化 Agent 执行身份与工具操作账本。
-- Agent checkpoint 继续使用 langgraph-checkpoint-postgres 官方表，本迁移不复制其结构。

ALTER TABLE run
    ADD COLUMN IF NOT EXISTS agent_execution_mode TEXT;

ALTER TABLE run
    DROP CONSTRAINT IF EXISTS run_agent_execution_mode_check;
ALTER TABLE run
    ADD CONSTRAINT run_agent_execution_mode_check
    CHECK (
        agent_execution_mode IS NULL
        OR agent_execution_mode = 'DURABLE'
    );

CREATE TABLE run_agent_execution (
    agent_execution_id       UUID PRIMARY KEY,
    run_id                   UUID NOT NULL
                             REFERENCES run(run_id)
                             ON DELETE CASCADE,
    graph_name               TEXT NOT NULL
                             CHECK (btrim(graph_name) <> ''),
    graph_version            TEXT NOT NULL
                             CHECK (btrim(graph_version) <> ''),
    state_schema_version     TEXT NOT NULL
                             CHECK (btrim(state_schema_version) <> ''),
    input_sha256             CHAR(64) NOT NULL
                             CHECK (
                                 input_sha256 ~ '^[0-9a-f]{64}$'
                             ),
    result_version           UUID NOT NULL UNIQUE,
    checkpoint_thread_id     TEXT NOT NULL UNIQUE
                             CHECK (
                                 checkpoint_thread_id
                                 = 'agent:' || agent_execution_id::text
                             ),
    status                   TEXT NOT NULL
                             CHECK (status IN (
                                 'ACTIVE',
                                 'COMPLETED',
                                 'FAILED',
                                 'CANCELLED'
                             )),
    result_sha256            CHAR(64) NULL
                             CHECK (
                                 result_sha256 IS NULL
                                 OR result_sha256 ~ '^[0-9a-f]{64}$'
                             ),
    terminal_reason          TEXT NULL,
    resume_count             INTEGER NOT NULL DEFAULT 0
                             CHECK (resume_count >= 0),
    last_resumed_at          TIMESTAMPTZ NULL,
    created_at               TIMESTAMPTZ NOT NULL
                             DEFAULT clock_timestamp(),
    completed_at             TIMESTAMPTZ NULL,
    updated_at               TIMESTAMPTZ NOT NULL
                             DEFAULT clock_timestamp(),
    CHECK (
        (
            status = 'ACTIVE'
            AND completed_at IS NULL
            AND result_sha256 IS NULL
            AND terminal_reason IS NULL
        )
        OR (
            status = 'COMPLETED'
            AND completed_at IS NOT NULL
            AND result_sha256 IS NOT NULL
            AND terminal_reason IS NULL
        )
        OR (
            status IN ('FAILED', 'CANCELLED')
            AND completed_at IS NOT NULL
            AND terminal_reason IS NOT NULL
            AND btrim(terminal_reason) <> ''
        )
    ),
    CHECK (
        completed_at IS NULL
        OR completed_at >= created_at
    )
);

CREATE UNIQUE INDEX uq_run_agent_execution_one_active
    ON run_agent_execution(run_id, graph_name)
    WHERE status = 'ACTIVE';

CREATE INDEX idx_run_agent_execution_run_created
    ON run_agent_execution(run_id, created_at DESC, agent_execution_id DESC);

CREATE INDEX idx_run_agent_execution_status_updated
    ON run_agent_execution(status, updated_at);

CREATE TABLE run_tool_operation (
    agent_execution_id       UUID NOT NULL
                             REFERENCES run_agent_execution(
                                 agent_execution_id
                             )
                             ON DELETE CASCADE,
    operation_id             CHAR(64) NOT NULL
                             CHECK (
                                 operation_id ~ '^[0-9a-f]{64}$'
                             ),
    node_name                TEXT NOT NULL
                             CHECK (btrim(node_name) <> ''),
    decision_round           INTEGER NOT NULL
                             CHECK (decision_round >= 0),
    call_ordinal             INTEGER NOT NULL
                             CHECK (call_ordinal >= 0),
    tool_name                TEXT NOT NULL
                             CHECK (btrim(tool_name) <> ''),
    tool_version             TEXT NOT NULL
                             CHECK (btrim(tool_version) <> ''),
    effect_class             TEXT NOT NULL
                             CHECK (effect_class IN (
                                 'READ_ONLY',
                                 'IDEMPOTENT_WRITE',
                                 'NON_IDEMPOTENT_WRITE'
                             )),
    request_hash             CHAR(64) NOT NULL
                             CHECK (
                                 request_hash ~ '^[0-9a-f]{64}$'
                             ),
    result_schema_version    TEXT NOT NULL
                             CHECK (
                                 btrim(result_schema_version) <> ''
                             ),
    result_payload           JSONB NULL
                             CHECK (
                                 result_payload IS NULL
                                 OR jsonb_typeof(result_payload) = 'object'
                             ),
    result_sha256            CHAR(64) NULL
                             CHECK (
                                 result_sha256 IS NULL
                                 OR result_sha256 ~ '^[0-9a-f]{64}$'
                             ),
    status                   TEXT NOT NULL
                             CHECK (status IN (
                                 'IN_PROGRESS',
                                 'SUCCEEDED',
                                 'REJECTED',
                                 'FAILED'
                             )),
    attempt_count            INTEGER NOT NULL DEFAULT 1
                             CHECK (attempt_count > 0),
    last_lease_epoch         BIGINT NOT NULL
                             CHECK (last_lease_epoch >= 0),
    error_code               TEXT NULL,
    started_at               TIMESTAMPTZ NOT NULL
                             DEFAULT clock_timestamp(),
    completed_at             TIMESTAMPTZ NULL,
    PRIMARY KEY (agent_execution_id, operation_id),
    UNIQUE (
        agent_execution_id,
        node_name,
        decision_round,
        call_ordinal
    ),
    CHECK (
        (
            status = 'IN_PROGRESS'
            AND completed_at IS NULL
            AND result_payload IS NULL
            AND result_sha256 IS NULL
            AND (
                error_code IS NULL
                OR btrim(error_code) = ''
            )
        )
        OR (
            status = 'SUCCEEDED'
            AND completed_at IS NOT NULL
            AND result_payload IS NOT NULL
            AND result_sha256 IS NOT NULL
            AND (
                error_code IS NULL
                OR btrim(error_code) = ''
            )
        )
        OR (
            status IN ('REJECTED', 'FAILED')
            AND completed_at IS NOT NULL
            AND error_code IS NOT NULL
            AND btrim(error_code) <> ''
        )
    ),
    CHECK (
        completed_at IS NULL
        OR completed_at >= started_at
    )
);

CREATE INDEX idx_run_tool_operation_execution_status
    ON run_tool_operation(agent_execution_id, status, started_at);

CREATE INDEX idx_run_tool_operation_status_started
    ON run_tool_operation(status, started_at);

COMMENT ON COLUMN run.agent_execution_mode IS
    '仅新创建的受控 Agent run 显式写入 DURABLE；历史 run 保持 NULL 并使用旧临时执行路径。';
COMMENT ON TABLE run_agent_execution IS
    '一次 run 内受控 Agent 图的持久化执行实例；与官方 LangGraph checkpoint thread 一一对应。';
COMMENT ON TABLE run_tool_operation IS
    'Agent 执行内逻辑工具调用的幂等账本；终态结果可跨 worker 恢复复用。';
