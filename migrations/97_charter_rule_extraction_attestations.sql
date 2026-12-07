-- 规则抽取 rollout 的评测与真实影子人工证据；激活只读取这里持久化的记录。

CREATE TABLE charter_rule_extraction_eval_attestation (
    eval_attestation_id       TEXT PRIMARY KEY,
    report_sha256             CHAR(64) NOT NULL UNIQUE
                              CHECK (report_sha256 ~ '^[0-9a-f]{64}$'),
    dataset_version           TEXT NOT NULL,
    dataset_sha256            CHAR(64) NOT NULL
                              CHECK (dataset_sha256 ~ '^[0-9a-f]{64}$'),
    owner_status              TEXT NOT NULL,
    gate_status               TEXT NOT NULL
                              CHECK (gate_status IN (
                                  'PASS',
                                  'FAILED_QUALITY',
                                  'BLOCKED_PENDING_SIGNOFF'
                              )),
    report                    JSONB NOT NULL
                              CHECK (jsonb_typeof(report) = 'object'),
    persisted_by              TEXT NOT NULL CHECK (btrim(persisted_by) <> ''),
    created_at                TIMESTAMPTZ NOT NULL
                              DEFAULT clock_timestamp()
);

CREATE FUNCTION reject_charter_rule_extraction_eval_attestation_change()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'charter rule extraction eval attestation is immutable'
        USING ERRCODE = '23514';
END
$$;

CREATE TRIGGER trg_charter_rule_extraction_eval_attestation_immutable
    BEFORE UPDATE OR DELETE ON charter_rule_extraction_eval_attestation
    FOR EACH ROW
    EXECUTE FUNCTION reject_charter_rule_extraction_eval_attestation_change();

CREATE TABLE charter_rule_extraction_shadow_attestation (
    shadow_review_id          TEXT PRIMARY KEY,
    batch_id                  UUID NOT NULL
                              REFERENCES rule_extraction_batch(batch_id)
                              ON DELETE RESTRICT,
    report_sha256             CHAR(64) NOT NULL UNIQUE
                              CHECK (report_sha256 ~ '^[0-9a-f]{64}$'),
    diff_sha256               CHAR(64) NOT NULL
                              CHECK (diff_sha256 ~ '^[0-9a-f]{64}$'),
    source_snapshot_sha256    CHAR(64) NOT NULL
                              CHECK (source_snapshot_sha256 ~ '^[0-9a-f]{64}$'),
    model_mode                TEXT NOT NULL,
    real_batch                BOOLEAN NOT NULL,
    review_status             TEXT NOT NULL
                              CHECK (review_status IN ('PASS', 'FAIL')),
    critical_diff_dispositions JSONB NOT NULL
                              CHECK (
                                  jsonb_typeof(critical_diff_dispositions) =
                                  'array'
                              ),
    report                    JSONB NOT NULL
                              CHECK (jsonb_typeof(report) = 'object'),
    reviewed_by               TEXT NOT NULL
                              CHECK (btrim(reviewed_by) <> ''),
    reviewed_at               TIMESTAMPTZ NOT NULL
                              DEFAULT clock_timestamp(),
    CHECK (review_status <> 'PASS' OR real_batch)
);

CREATE FUNCTION reject_charter_rule_extraction_shadow_attestation_change()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'charter rule extraction shadow attestation is immutable'
        USING ERRCODE = '23514';
END
$$;

CREATE TRIGGER trg_charter_rule_extraction_shadow_attestation_immutable
    BEFORE UPDATE OR DELETE ON charter_rule_extraction_shadow_attestation
    FOR EACH ROW
    EXECUTE FUNCTION reject_charter_rule_extraction_shadow_attestation_change();

COMMENT ON TABLE charter_rule_extraction_eval_attestation IS
    '不可变 golden 评测报告；SOURCE_UNIT 激活必须按哈希读取并通过签字与质量门禁。';
COMMENT ON TABLE charter_rule_extraction_shadow_attestation IS
    '真实隔离影子批次的人工核对结果；脚本化 fixture 不能作为 PASS 证据。';
