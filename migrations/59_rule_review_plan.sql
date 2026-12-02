-- ADR-0033：规则审核计划、分组任务、质量门禁与覆盖签字。

ALTER TABLE rule_extraction_candidate
    DROP CONSTRAINT IF EXISTS rule_extraction_candidate_review_status_check;
ALTER TABLE rule_extraction_candidate
    ADD CONSTRAINT rule_extraction_candidate_review_status_check
    CHECK (review_status IN (
        'PENDING',
        'AUTO_APPROVED',
        'APPROVED',
        'REJECTED',
        'EXCLUDED'
    ));
ALTER TABLE rule_extraction_candidate
    DROP CONSTRAINT IF EXISTS rule_extraction_candidate_check;
ALTER TABLE rule_extraction_candidate
    ADD CONSTRAINT rule_extraction_candidate_review_metadata_check
    CHECK (
        review_status IN ('PENDING', 'EXCLUDED')
        OR (
            reviewed_by IS NOT NULL
            AND btrim(reviewed_by) <> ''
            AND reviewed_at IS NOT NULL
        )
    );

CREATE TABLE rule_review_plan (
    plan_id                   TEXT PRIMARY KEY
                              CHECK (plan_id ~ '^review_[0-9a-f]{16}$'),
    batch_id                  UUID NOT NULL
                              REFERENCES rule_extraction_batch(batch_id)
                              ON DELETE CASCADE,
    release_id                TEXT NOT NULL REFERENCES release(release_id),
    source_snapshot_sha256    CHAR(64) NOT NULL
                              CHECK (source_snapshot_sha256 ~ '^[0-9a-f]{64}$'),
    review_policy_version     TEXT NOT NULL
                              CHECK (btrim(review_policy_version) <> ''),
    plan_sha256               CHAR(64) NOT NULL
                              CHECK (plan_sha256 ~ '^[0-9a-f]{64}$'),
    revision                  BIGINT NOT NULL DEFAULT 1
                              CHECK (revision > 0),
    status                    TEXT NOT NULL DEFAULT 'PREPARED'
                              CHECK (status IN (
                                  'PREPARED',
                                  'IN_REVIEW',
                                  'QUALITY_BLOCKED',
                                  'PASSED',
                                  'PUBLISHED',
                                  'STALE'
                              )),
    summary                   JSONB NOT NULL
                              CHECK (jsonb_typeof(summary) = 'object'),
    created_by                TEXT NOT NULL CHECK (btrim(created_by) <> ''),
    created_at                TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at                TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (batch_id, review_policy_version, plan_sha256)
);

CREATE INDEX idx_rule_review_plan_batch
    ON rule_review_plan(batch_id, created_at DESC);

CREATE TABLE rule_review_task (
    task_id                   TEXT PRIMARY KEY
                              CHECK (task_id ~ '^task_[0-9a-f]{16}$'),
    plan_id                   TEXT NOT NULL
                              REFERENCES rule_review_plan(plan_id)
                              ON DELETE CASCADE,
    sequence                  INTEGER NOT NULL CHECK (sequence >= 0),
    lane                      TEXT NOT NULL
                              CHECK (lane IN (
                                  'INFORMATIONAL',
                                  'AUTO',
                                  'EXCEPTION',
                                  'SAMPLE'
                              )),
    risk_reason               TEXT NOT NULL
                              CHECK (btrim(risk_reason) <> ''),
    rule_type                 TEXT NOT NULL DEFAULT '',
    task_key                  TEXT NOT NULL CHECK (btrim(task_key) <> ''),
    status                    TEXT NOT NULL DEFAULT 'PENDING'
                              CHECK (status IN (
                                  'PENDING',
                                  'APPROVED',
                                  'REJECTED'
                              )),
    decision_reason           TEXT NOT NULL DEFAULT '',
    reviewed_by               TEXT,
    reviewed_at               TIMESTAMPTZ,
    member_count              INTEGER NOT NULL CHECK (member_count > 0),
    UNIQUE (plan_id, task_key),
    CHECK (
        status = 'PENDING'
        OR (
            reviewed_by IS NOT NULL
            AND btrim(reviewed_by) <> ''
            AND reviewed_at IS NOT NULL
        )
    )
);

CREATE INDEX idx_rule_review_task_plan_lane
    ON rule_review_task(plan_id, lane, status, sequence);

CREATE TABLE rule_review_member (
    plan_id                   TEXT NOT NULL
                              REFERENCES rule_review_plan(plan_id)
                              ON DELETE CASCADE,
    candidate_id              UUID NOT NULL
                              REFERENCES rule_extraction_candidate(candidate_id)
                              ON DELETE CASCADE,
    task_id                   TEXT
                              REFERENCES rule_review_task(task_id)
                              ON DELETE CASCADE,
    lane                      TEXT NOT NULL
                              CHECK (lane IN (
                                  'INFORMATIONAL',
                                  'AUTO',
                                  'EXCEPTION',
                                  'SAMPLE'
                              )),
    risk_reason               TEXT NOT NULL
                              CHECK (btrim(risk_reason) <> ''),
    machine_decision          TEXT NOT NULL
                              CHECK (machine_decision IN (
                                  'INFORMATIONAL',
                                  'AUTO_ELIGIBLE',
                                  'EXCEPTION',
                                  'BLOCKED'
                              )),
    sequence                  INTEGER NOT NULL CHECK (sequence >= 0),
    PRIMARY KEY (plan_id, candidate_id)
);

CREATE INDEX idx_rule_review_member_task
    ON rule_review_member(plan_id, task_id, sequence);

CREATE TABLE rule_review_quality_gate (
    plan_id                   TEXT PRIMARY KEY
                              REFERENCES rule_review_plan(plan_id)
                              ON DELETE CASCADE,
    status                    TEXT NOT NULL DEFAULT 'PENDING'
                              CHECK (status IN (
                                  'PENDING',
                                  'PASSED',
                                  'FAILED'
                              )),
    sample_size               INTEGER NOT NULL DEFAULT 0
                              CHECK (sample_size >= 0),
    approved_sample_count     INTEGER NOT NULL DEFAULT 0
                              CHECK (approved_sample_count >= 0),
    rejected_sample_count     INTEGER NOT NULL DEFAULT 0
                              CHECK (rejected_sample_count >= 0),
    evaluated_at              TIMESTAMPTZ,
    CHECK (
        approved_sample_count + rejected_sample_count <= sample_size
    )
);

CREATE TABLE rule_review_coverage_signoff (
    plan_id                   TEXT NOT NULL
                              REFERENCES rule_review_plan(plan_id)
                              ON DELETE CASCADE,
    rule_type                 TEXT NOT NULL
                              CHECK (rule_type IN (
                                  'SUBJECT_REQUIREMENT',
                                  'SINGLE_SUBJECT_MIN',
                                  'PHYSICAL_RESTRICTION',
                                  'GENDER_RESTRICTION',
                                  'BATCH_RESTRICTION',
                                  'TUITION_LIMIT',
                                  'OTHER_HARD'
                              )),
    scope                     JSONB NOT NULL
                              CHECK (eligibility_scope_is_valid(scope)),
    scope_key                 TEXT GENERATED ALWAYS AS (
                                  eligibility_scope_key(scope)
                              ) STORED,
    notes                     TEXT NOT NULL CHECK (btrim(notes) <> ''),
    reviewed_by               TEXT NOT NULL CHECK (btrim(reviewed_by) <> ''),
    reviewed_at               TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (plan_id, rule_type, scope_key)
);

CREATE TABLE rule_review_event (
    event_id                  BIGSERIAL PRIMARY KEY,
    plan_id                   TEXT NOT NULL
                              REFERENCES rule_review_plan(plan_id)
                              ON DELETE CASCADE,
    event_kind                TEXT NOT NULL
                              CHECK (event_kind IN (
                                  'PLAN_CREATED',
                                  'TASK_DECIDED',
                                  'QUALITY_EVALUATED',
                                  'COVERAGE_SIGNED',
                                  'PLAN_PUBLISHED',
                                  'PLAN_STALE'
                              )),
    actor                     TEXT NOT NULL CHECK (btrim(actor) <> ''),
    reason                    TEXT NOT NULL DEFAULT '',
    payload                   JSONB NOT NULL DEFAULT '{}'::jsonb
                              CHECK (jsonb_typeof(payload) = 'object'),
    occurred_at               TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

CREATE INDEX idx_rule_review_event_plan
    ON rule_review_event(plan_id, event_id);

ALTER TABLE rule_coverage_attestation
    ADD COLUMN IF NOT EXISTS review_plan_id TEXT
        REFERENCES rule_review_plan(plan_id);

COMMENT ON TABLE rule_review_plan IS
    'ADR-0033 的不可变审核计划；revision 只用于并发控制，计划和输入变化必须生成新 plan_id';
COMMENT ON TABLE rule_review_task IS
    '按规则模式和风险归并的人工/自动审核单位';
COMMENT ON TABLE rule_review_member IS
    '审核计划对每个抽取候选的唯一处置映射，保证来源清单完整';
COMMENT ON TABLE rule_review_quality_gate IS
    '从自动与非硬规则通道抽取的质量样本门禁';
COMMENT ON TABLE rule_review_coverage_signoff IS
    '具名审核员对审核计划内规则类型和适用域的覆盖签字';
