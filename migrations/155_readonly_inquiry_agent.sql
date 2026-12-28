-- FR-28：受控只读信息查询。
-- runtime_resolution 仅由服务端写入；历史 run 保留空对象，不回填。

ALTER TABLE run
    ADD COLUMN IF NOT EXISTS runtime_resolution JSONB NOT NULL DEFAULT '{}';

ALTER TABLE run
    DROP CONSTRAINT IF EXISTS run_runtime_resolution_object_check;
ALTER TABLE run
    ADD CONSTRAINT run_runtime_resolution_object_check
    CHECK (jsonb_typeof(runtime_resolution) = 'object');

ALTER TABLE run_result
    DROP CONSTRAINT IF EXISTS run_result_result_kind_check;
ALTER TABLE run_result
    ADD CONSTRAINT run_result_result_kind_check
    CHECK (
        result_kind IN (
            'ALGORITHM_PREVIEW',
            'POLICY_EVIDENCE',
            'POLICY_ANSWER',
            'V1_FORMAL',
            'EXPLAIN_RESULT'
        )
    );

ALTER TABLE run_result
    DROP CONSTRAINT IF EXISTS run_result_kind_profile_check;
ALTER TABLE run_result
    ADD CONSTRAINT run_result_kind_profile_check
    CHECK (
        (
            result_kind IN (
                'ALGORITHM_PREVIEW',
                'V1_FORMAL',
                'EXPLAIN_RESULT'
            )
            AND confirmed_profile_version IS NOT NULL
        )
        OR (
            result_kind IN ('POLICY_EVIDENCE', 'POLICY_ANSWER')
            AND confirmed_profile_version IS NULL
        )
    );

ALTER TABLE run_interrupt
    DROP CONSTRAINT IF EXISTS run_interrupt_kind_check;
ALTER TABLE run_interrupt
    ADD CONSTRAINT run_interrupt_kind_check
    CHECK (
        kind IN (
            'INTAKE_ASK',
            'PROFILE_CONFIRM',
            'BACKFILL_ASK',
            'GLOBAL_HEALTH_PREREQUISITE',
            'READONLY_INQUIRY_CLARIFY'
        )
    );

CREATE TABLE run_handoff (
    handoff_id          UUID PRIMARY KEY,
    source_run_id       UUID NOT NULL
                        REFERENCES run(run_id) ON DELETE CASCADE,
    principal_id        TEXT NOT NULL
                        CHECK (btrim(principal_id) <> ''),
    session_id          UUID NOT NULL
                        REFERENCES chat_session(id) ON DELETE CASCADE,
    handoff_kind        TEXT NOT NULL
                        CHECK (handoff_kind = 'HANDOFF_REVISE_PLAN'),
    intent_text         TEXT NOT NULL
                        CHECK (btrim(intent_text) <> ''),
    status              TEXT NOT NULL
                        CHECK (status IN (
                            'OPEN',
                            'CONSUMED',
                            'EXPIRED',
                            'STALE',
                            'CANCELLED'
                        )),
    expires_at          TIMESTAMPTZ NOT NULL,
    consumed_by_run_id  UUID REFERENCES run(run_id),
    consumed_at         TIMESTAMPTZ,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CHECK (
        (status = 'CONSUMED'
         AND consumed_by_run_id IS NOT NULL
         AND consumed_at IS NOT NULL)
        OR
        (status <> 'CONSUMED'
         AND consumed_by_run_id IS NULL
         AND consumed_at IS NULL)
    )
);

CREATE UNIQUE INDEX uq_run_handoff_one_open
    ON run_handoff(source_run_id, handoff_kind)
    WHERE status = 'OPEN';

CREATE INDEX idx_run_handoff_principal_created
    ON run_handoff(principal_id, created_at DESC);

CREATE INDEX idx_run_handoff_expires
    ON run_handoff(expires_at)
    WHERE status = 'OPEN';

COMMENT ON COLUMN run.runtime_resolution IS
    '服务端独占的只读查询裁决：模式、范围、对象与授权工具；客户端和模型不可写入。';
COMMENT ON TABLE run_handoff IS
    '只读查询产生的修订交接；用户确认前不得创建修订 run 或修改业务状态。';
