-- #105：健康前置状态可纠正、可清除，并保留不含病名和具体答案的幂等记录。

CREATE TABLE principal_global_health_prerequisite_transition (
    principal_id          TEXT NOT NULL
                          CHECK (btrim(principal_id) <> ''),
    idempotency_key       TEXT NOT NULL
                          CHECK (btrim(idempotency_key) <> ''),
    target_state          TEXT NOT NULL
                          CHECK (target_state IN (
                              'CONFIRMED_NONE',
                              'STOPPED',
                              'UNCONFIRMED'
                          )),
    question_version      TEXT NOT NULL
                          CHECK (btrim(question_version) <> ''),
    policy_identity_id    TEXT
                          REFERENCES shared_policy_document(policy_identity_id)
                          ON DELETE RESTRICT,
    policy_revision_id    TEXT
                          REFERENCES policy_doc(id)
                          ON DELETE RESTRICT,
    revision_sha256       CHAR(64)
                          CHECK (
                              revision_sha256 IS NULL
                              OR revision_sha256 ~ '^[0-9a-f]{64}$'
                          ),
    created_at            TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (principal_id, idempotency_key),
    CHECK (
        (
            target_state = 'UNCONFIRMED'
            AND policy_identity_id IS NULL
            AND policy_revision_id IS NULL
            AND revision_sha256 IS NULL
        )
        OR
        (
            target_state IN ('CONFIRMED_NONE', 'STOPPED')
            AND policy_identity_id IS NOT NULL
            AND policy_revision_id IS NOT NULL
            AND revision_sha256 IS NOT NULL
        )
    )
);

CREATE INDEX idx_global_health_prerequisite_transition_principal
    ON principal_global_health_prerequisite_transition(
        principal_id,
        created_at DESC
    );

COMMENT ON TABLE principal_global_health_prerequisite_transition IS
    '健康前置状态纠正与清除的幂等记录；只保存粗粒度目标状态，不保存具体触发答案、病名或诊断。';
