-- #103：主体级健康前置状态、独立业务阻断终态和健康确认 interrupt。

ALTER TABLE run
    DROP CONSTRAINT run_state_check;
ALTER TABLE run
    ADD CONSTRAINT run_state_check
    CHECK (state IN (
        'QUEUED',
        'RUNNING',
        'WAITING_HITL',
        'EXPIRED',
        'STALE',
        'BLOCKED',
        'SUCCEEDED',
        'FAILED',
        'CANCELLED'
    ));

ALTER TABLE run_interrupt
    DROP CONSTRAINT run_interrupt_kind_check;
ALTER TABLE run_interrupt
    ADD CONSTRAINT run_interrupt_kind_check
    CHECK (kind IN (
        'INTAKE_ASK',
        'PROFILE_CONFIRM',
        'BACKFILL_ASK',
        'GLOBAL_HEALTH_PREREQUISITE'
    ));

CREATE TABLE principal_global_health_prerequisite_state (
    principal_id         TEXT PRIMARY KEY
                         CHECK (btrim(principal_id) <> ''),
    state                TEXT NOT NULL
                         CHECK (state IN (
                             'CONFIRMED_NONE',
                             'STOPPED'
                         )),
    question_version     TEXT NOT NULL
                         CHECK (btrim(question_version) <> ''),
    policy_identity_id   TEXT NOT NULL
                         REFERENCES shared_policy_document(policy_identity_id)
                         ON DELETE RESTRICT,
    policy_revision_id   TEXT NOT NULL
                         REFERENCES policy_doc(id)
                         ON DELETE RESTRICT,
    revision_sha256      CHAR(64) NOT NULL
                         CHECK (revision_sha256 ~ '^[0-9a-f]{64}$'),
    updated_at           TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

COMMENT ON TABLE principal_global_health_prerequisite_state IS
    '主体级粗粒度健康前置状态；只保存没有/停止推荐，不保存具体触发答案或病名。';
