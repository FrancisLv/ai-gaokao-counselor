-- #56：模型提出原文专业名，确定性编译结果和具名全部专业确认分别留痕。

CREATE TABLE rule_major_scope_compilation (
    batch_id                 UUID NOT NULL
                             REFERENCES rule_extraction_batch(batch_id)
                             ON DELETE CASCADE,
    candidate_id             UUID PRIMARY KEY
                             REFERENCES rule_extraction_candidate(candidate_id)
                             ON DELETE CASCADE,
    scope_basis              TEXT NOT NULL
                             CHECK (scope_basis IN (
                                 'ALL_MAJORS_EXPLICIT',
                                 'NAMED_MAJORS',
                                 'MAJOR_GROUP',
                                 'SPECIAL_PLAN',
                                 'UNKNOWN'
                             )),
    source_major_names       TEXT[] NOT NULL DEFAULT ARRAY[]::TEXT[],
    compiled_scope_status    TEXT NOT NULL
                             CHECK (compiled_scope_status IN (
                                 'COMPILED',
                                 'PARTIAL',
                                 'ALL_MAJORS',
                                 'NOT_APPLICABLE',
                                 'AMBIGUOUS',
                                 'NEEDS_REVIEW',
                                 'INVALID'
                             )),
    compiled_offers          JSONB NOT NULL DEFAULT '[]'::jsonb
                             CHECK (
                                 jsonb_typeof(compiled_offers) = 'array'
                             ),
    matches                  JSONB NOT NULL DEFAULT '[]'::jsonb
                             CHECK (jsonb_typeof(matches) = 'array'),
    missing_major_names      TEXT[] NOT NULL DEFAULT ARRAY[]::TEXT[],
    ambiguous_major_names    TEXT[] NOT NULL DEFAULT ARRAY[]::TEXT[],
    diagnostics              JSONB NOT NULL DEFAULT '[]'::jsonb
                             CHECK (jsonb_typeof(diagnostics) = 'array'),
    adapter_version          TEXT NOT NULL DEFAULT '',
    adapter_sha256           CHAR(64) NOT NULL DEFAULT ''
                             CHECK (
                                 adapter_sha256 = ''
                                 OR adapter_sha256 ~ '^[0-9a-f]{64}$'
                             ),
    plan_snapshot_sha256     CHAR(64) NOT NULL DEFAULT ''
                             CHECK (
                                 plan_snapshot_sha256 = ''
                                 OR plan_snapshot_sha256 ~ '^[0-9a-f]{64}$'
                             ),
    dependency_sha256        CHAR(64) NOT NULL DEFAULT ''
                             CHECK (
                                 dependency_sha256 = ''
                                 OR dependency_sha256 ~ '^[0-9a-f]{64}$'
                             ),
    created_at               TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (batch_id, candidate_id)
);

CREATE INDEX idx_rule_major_scope_compilation_status
    ON rule_major_scope_compilation(
        batch_id, compiled_scope_status, candidate_id
    );

CREATE INDEX idx_rule_major_scope_compilation_plan
    ON rule_major_scope_compilation(batch_id, plan_snapshot_sha256);

CREATE TABLE rule_scope_confirmation (
    confirmation_id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    batch_id                 UUID NOT NULL,
    candidate_id             UUID NOT NULL,
    dependency_sha256        CHAR(64) NOT NULL
                             CHECK (dependency_sha256 ~ '^[0-9a-f]{64}$'),
    plan_snapshot_sha256     CHAR(64) NOT NULL
                             CHECK (plan_snapshot_sha256 ~ '^[0-9a-f]{64}$'),
    rationale                TEXT NOT NULL CHECK (btrim(rationale) <> ''),
    confirmed_by             TEXT NOT NULL CHECK (btrim(confirmed_by) <> ''),
    idempotency_key          TEXT NOT NULL CHECK (btrim(idempotency_key) <> ''),
    confirmed_at             TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (candidate_id),
    UNIQUE (idempotency_key),
    FOREIGN KEY (batch_id, candidate_id)
        REFERENCES rule_major_scope_compilation(batch_id, candidate_id)
        ON DELETE CASCADE
);

CREATE INDEX idx_rule_scope_confirmation_dependency
    ON rule_scope_confirmation(
        batch_id, candidate_id, dependency_sha256, plan_snapshot_sha256
    );

CREATE FUNCTION reject_rule_major_scope_compilation_update()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'rule major scope compilation is immutable'
        USING ERRCODE = '23514';
END;
$$;

CREATE TRIGGER rule_major_scope_compilation_immutable
BEFORE UPDATE ON rule_major_scope_compilation
FOR EACH ROW EXECUTE FUNCTION reject_rule_major_scope_compilation_update();

CREATE FUNCTION reject_rule_scope_confirmation_update()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'rule scope confirmation is immutable'
        USING ERRCODE = '23514';
END;
$$;

CREATE TRIGGER rule_scope_confirmation_immutable
BEFORE UPDATE ON rule_scope_confirmation
FOR EACH ROW EXECUTE FUNCTION reject_rule_scope_confirmation_update();

COMMENT ON TABLE rule_major_scope_compilation IS
    '模型专业名和范围依据到完整招生计划身份的不可变确定性编译记录';
COMMENT ON TABLE rule_scope_confirmation IS
    '审核员对全部专业范围的具名确认，绑定编译依赖和计划快照';
