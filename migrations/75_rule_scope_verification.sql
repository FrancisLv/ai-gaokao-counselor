-- ADR-0051: 规则范围四层证据链、自动预审与不可变人工签署。

ALTER TABLE rule_review_event
    DROP CONSTRAINT IF EXISTS rule_review_event_event_kind_check;
ALTER TABLE rule_review_event
    ADD CONSTRAINT rule_review_event_event_kind_check
    CHECK (event_kind IN (
        'PLAN_CREATED',
        'TASK_DECIDED',
        'QUALITY_EVALUATED',
        'COVERAGE_SIGNED',
        'PLAN_PUBLISHED',
        'PLAN_STALE',
        'SCOPE_VERIFICATION_SIGNED'
    ));

CREATE TABLE rule_scope_verification (
    verification_id          TEXT PRIMARY KEY
                             CHECK (verification_id ~ '^scope_[0-9a-f]{16}$'),
    plan_id                  TEXT NOT NULL
                             REFERENCES rule_review_plan(plan_id)
                             ON DELETE CASCADE,
    group_key                CHAR(64) NOT NULL
                             CHECK (group_key ~ '^[0-9a-f]{64}$'),
    rule_template_id         TEXT NOT NULL DEFAULT '',
    rule_binding_id          UUID,
    source_sha256            CHAR(64) NOT NULL
                             CHECK (source_sha256 ~ '^[0-9a-f]{64}$'),
    scope_sha256             CHAR(64) NOT NULL
                             CHECK (scope_sha256 ~ '^[0-9a-f]{64}$'),
    professional_object_type TEXT NOT NULL
                             CHECK (professional_object_type IN (
                                 'ALL_CURRENT_PLAN_MAJORS',
                                 'MAJOR_GROUP',
                                 'SPECIFIC_MAJORS',
                                 'UNRESOLVED'
                             )),
    machine_status           TEXT NOT NULL
                             CHECK (machine_status IN (
                                 'PASSED',
                                 'NEEDS_REVIEW',
                                 'BLOCKED'
                             )),
    layers                   JSONB NOT NULL
                             CHECK (jsonb_typeof(layers) = 'array'),
    evidence                 JSONB NOT NULL
                             CHECK (jsonb_typeof(evidence) = 'object'),
    binding_snapshot         JSONB NOT NULL
                             CHECK (jsonb_typeof(binding_snapshot) = 'object'),
    binding_sha256           CHAR(64) NOT NULL
                             CHECK (binding_sha256 ~ '^[0-9a-f]{64}$'),
    dependency_sha256        CHAR(64) NOT NULL
                             CHECK (dependency_sha256 ~ '^[0-9a-f]{64}$'),
    auto_policy_version      TEXT NOT NULL
                             CHECK (btrim(auto_policy_version) <> ''),
    blocking_reason          TEXT NOT NULL DEFAULT '',
    created_at               TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (plan_id, group_key)
);

CREATE INDEX idx_rule_scope_verification_plan
    ON rule_scope_verification(plan_id, verification_id);

CREATE TABLE rule_scope_verification_member (
    plan_id         TEXT NOT NULL
                    REFERENCES rule_review_plan(plan_id)
                    ON DELETE CASCADE,
    verification_id TEXT NOT NULL
                    REFERENCES rule_scope_verification(verification_id)
                    ON DELETE CASCADE,
    candidate_id    UUID NOT NULL
                    REFERENCES rule_extraction_candidate(candidate_id)
                    ON DELETE CASCADE,
    PRIMARY KEY (plan_id, candidate_id)
);

CREATE INDEX idx_rule_scope_verification_member_verification
    ON rule_scope_verification_member(verification_id, candidate_id);

CREATE TABLE rule_scope_verification_signoff (
    signoff_id         UUID PRIMARY KEY,
    verification_id    TEXT NOT NULL UNIQUE
                       REFERENCES rule_scope_verification(verification_id)
                       ON DELETE CASCADE,
    plan_id            TEXT NOT NULL
                       REFERENCES rule_review_plan(plan_id)
                       ON DELETE CASCADE,
    plan_sha256        CHAR(64) NOT NULL
                       CHECK (plan_sha256 ~ '^[0-9a-f]{64}$'),
    dependency_sha256  CHAR(64) NOT NULL
                       CHECK (dependency_sha256 ~ '^[0-9a-f]{64}$'),
    conclusion         TEXT NOT NULL
                       CHECK (conclusion IN ('VERIFIED', 'REJECTED')),
    notes              TEXT NOT NULL DEFAULT '',
    reviewed_by        TEXT NOT NULL CHECK (btrim(reviewed_by) <> ''),
    reviewed_at        TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_rule_scope_verification_signoff_plan
    ON rule_scope_verification_signoff(plan_id, conclusion, reviewed_at);

CREATE TABLE legacy_scope_unverified_rule (
    rule_id      TEXT NOT NULL,
    version      INTEGER NOT NULL CHECK (version > 0),
    release_id   TEXT NOT NULL,
    marked_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    reason       TEXT NOT NULL DEFAULT 'ADR-0051 scope verification not available before migration 75',
    PRIMARY KEY (rule_id, version)
);

INSERT INTO legacy_scope_unverified_rule (rule_id, version, release_id)
SELECT rule_id, version, COALESCE(release_id, '')
FROM rule_version
WHERE review_status = 'PUBLISHED'
ON CONFLICT (rule_id, version) DO NOTHING;

UPDATE rule_review_plan
SET status = 'STALE',
    updated_at = clock_timestamp()
WHERE status IN ('PREPARED', 'IN_REVIEW', 'QUALITY_BLOCKED', 'PASSED');

COMMENT ON TABLE rule_scope_verification IS
    'ADR-0051 不可变范围自动预审记录；按模板语义和省份绑定快照复用';
COMMENT ON TABLE rule_scope_verification_member IS
    '范围核验组覆盖的候选成员；每条候选仍独立保留引用';
COMMENT ON TABLE rule_scope_verification_signoff IS
    '具名审核员对四层范围核验的最终不可变签署';
COMMENT ON TABLE legacy_scope_unverified_rule IS
    '迁移 75 前已发布的规则；只读保留，必须重新核验范围后才能进入新 release';
