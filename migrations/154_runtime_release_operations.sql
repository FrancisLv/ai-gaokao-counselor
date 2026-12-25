-- #140：概率算法与报告解释契约的显式发布、切换与回滚审计。
-- 操作账本只追加；切换或回退不改写历史 release、历史 run 或历史报告。

CREATE TABLE runtime_release_operation (
    operation_id                       BIGINT GENERATED ALWAYS AS IDENTITY
                                       PRIMARY KEY,
    scope                              TEXT NOT NULL DEFAULT 'default'
                                       CHECK (btrim(scope) <> ''),
    operation_type                     TEXT NOT NULL
                                       CHECK (operation_type IN (
                                           'PUBLISH',
                                           'ACTIVATE',
                                           'ROLLBACK'
                                       )),
    release_id                         TEXT NOT NULL
                                       REFERENCES release(release_id)
                                       ON DELETE RESTRICT,
    previous_release_id                TEXT
                                       REFERENCES release(release_id)
                                       ON DELETE RESTRICT,
    operator_id                        TEXT NOT NULL
                                       CHECK (btrim(operator_id) <> ''),
    probability_algorithm_version      TEXT NOT NULL
                                       CHECK (btrim(
                                           probability_algorithm_version
                                       ) <> ''),
    probability_parameter_version      TEXT NOT NULL,
    report_explain_contract_version    TEXT NOT NULL
                                       CHECK (btrim(
                                           report_explain_contract_version
                                       ) <> ''),
    evidence_refs                      JSONB NOT NULL
                                       CHECK (
                                           jsonb_typeof(evidence_refs) = 'array'
                                       ),
    evidence_bundle_sha256             CHAR(64) NOT NULL
                                       CHECK (
                                           evidence_bundle_sha256
                                           ~ '^[0-9a-f]{64}$'
                                       ),
    created_at                         TIMESTAMPTZ NOT NULL
                                       DEFAULT clock_timestamp(),
    UNIQUE (
        scope,
        operation_type,
        release_id,
        evidence_bundle_sha256
    ),
    CHECK (
        operation_type <> 'ROLLBACK'
        OR (
            previous_release_id IS NOT NULL
            AND previous_release_id <> release_id
        )
    )
);

CREATE INDEX idx_runtime_release_operation_active
    ON runtime_release_operation (scope, operation_id DESC)
    WHERE operation_type IN ('ACTIVATE', 'ROLLBACK');

CREATE INDEX idx_runtime_release_operation_release
    ON runtime_release_operation (release_id, operation_id DESC);

CREATE FUNCTION reject_runtime_release_operation_change()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'runtime_release_operation is immutable'
        USING ERRCODE = 'integrity_constraint_violation';
END;
$$;

CREATE TRIGGER trg_runtime_release_operation_immutable
    BEFORE UPDATE OR DELETE ON runtime_release_operation
    FOR EACH ROW
    EXECUTE FUNCTION reject_runtime_release_operation_change();

COMMENT ON TABLE runtime_release_operation IS
    '概率算法与报告解释契约的不可变发布/切换/回滚审计；最新 ACTIVATE 或 ROLLBACK 决定后续新 run 的 active release。';
