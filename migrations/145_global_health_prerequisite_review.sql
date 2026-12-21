-- 条款组继承后的全局健康前置复核、学校自定义范围与共享政策依赖。

ALTER TABLE global_health_prerequisite
    DROP CONSTRAINT global_health_prerequisite_match_method_check;
ALTER TABLE global_health_prerequisite
    ADD CONSTRAINT global_health_prerequisite_match_method_check
    CHECK (match_method IN (
        'DETERMINISTIC_EXACT_CLAUSE_TEXT',
        'DETERMINISTIC_GROUP_EXACT_TEXT',
        'UNRESOLVED'
    ));

ALTER TABLE global_health_prerequisite
    DROP CONSTRAINT global_health_prerequisite_review_status_check;
ALTER TABLE global_health_prerequisite
    ADD COLUMN scope_kind TEXT NOT NULL DEFAULT 'UNRESOLVED';
ALTER TABLE global_health_prerequisite
    ADD COLUMN review_rationale TEXT NOT NULL DEFAULT '';
UPDATE global_health_prerequisite
SET scope_kind = 'NATIONAL_BASELINE'
WHERE review_status = 'VERIFIED';
ALTER TABLE global_health_prerequisite
    ADD CONSTRAINT global_health_prerequisite_scope_kind_check
    CHECK (scope_kind IN (
        'NATIONAL_BASELINE',
        'SCHOOL_SPECIFIC',
        'UNRESOLVED'
    ));
ALTER TABLE global_health_prerequisite
    ADD CONSTRAINT global_health_prerequisite_review_status_check
    CHECK (review_status IN (
        'PENDING_REVIEW',
        'VERIFIED',
        'APPROVED_SCHOOL_SPECIFIC',
        'REJECTED'
    ));

ALTER TABLE global_health_prerequisite
    DROP CONSTRAINT global_health_prerequisite_check1;
ALTER TABLE global_health_prerequisite
    DROP CONSTRAINT global_health_prerequisite_check2;
ALTER TABLE global_health_prerequisite
    ADD CONSTRAINT global_health_prerequisite_verified_policy_check
    CHECK (
        review_status <> 'VERIFIED'
        OR (
            policy_identity_id IS NOT NULL
            AND match_method IN (
                'DETERMINISTIC_EXACT_CLAUSE_TEXT',
                'DETERMINISTIC_GROUP_EXACT_TEXT'
            )
            AND scope_kind = 'NATIONAL_BASELINE'
        )
    );
ALTER TABLE global_health_prerequisite
    ADD CONSTRAINT global_health_prerequisite_school_specific_scope_check
    CHECK (
        review_status <> 'APPROVED_SCHOOL_SPECIFIC'
        OR scope_kind = 'SCHOOL_SPECIFIC'
    );
ALTER TABLE global_health_prerequisite
    ADD CONSTRAINT global_health_prerequisite_review_actor_check
    CHECK (
        (
            review_status = 'PENDING_REVIEW'
            AND btrim(reviewed_by) = ''
            AND reviewed_at IS NULL
            AND btrim(review_rationale) = ''
        )
        OR
        (
            review_status IN (
                'VERIFIED',
                'APPROVED_SCHOOL_SPECIFIC',
                'REJECTED'
            )
            AND btrim(reviewed_by) <> ''
            AND reviewed_at IS NOT NULL
        )
    );

CREATE TABLE global_health_prerequisite_review_event (
    event_id              UUID PRIMARY KEY,
    batch_id              UUID NOT NULL,
    prerequisite_id       UUID NOT NULL
                          REFERENCES global_health_prerequisite(prerequisite_id)
                          ON DELETE CASCADE,
    decision              TEXT NOT NULL
                          CHECK (decision IN (
                              'VERIFIED_NATIONAL_BASELINE',
                              'APPROVED_SCHOOL_SPECIFIC',
                              'REJECTED'
                          )),
    rationale             TEXT NOT NULL CHECK (btrim(rationale) <> ''),
    reviewed_by           TEXT NOT NULL CHECK (btrim(reviewed_by) <> ''),
    reviewed_at           TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    source_text_sha256    CHAR(64) NOT NULL
                          CHECK (source_text_sha256 ~ '^[0-9a-f]{64}$'),
    policy_revision_id    TEXT,
    revision_sha256       CHAR(64)
                          CHECK (
                              revision_sha256 IS NULL
                              OR revision_sha256 ~ '^[0-9a-f]{64}$'
                          ),
    clause_sha256         CHAR(64)
                          CHECK (
                              clause_sha256 IS NULL
                              OR clause_sha256 ~ '^[0-9a-f]{64}$'
                          ),
    idempotency_key       TEXT NOT NULL CHECK (btrim(idempotency_key) <> ''),
    UNIQUE (batch_id, prerequisite_id, idempotency_key)
);

CREATE INDEX idx_global_health_prerequisite_review_event_prerequisite
    ON global_health_prerequisite_review_event(
        batch_id,
        prerequisite_id,
        reviewed_at DESC
    );

COMMENT ON COLUMN global_health_prerequisite.scope_kind IS
    '全国体检政策基线、学校级自定义范围或尚未解析。';
COMMENT ON COLUMN global_health_prerequisite.review_rationale IS
    '当前人工复核结论的审核说明；历史结论保存在复核事件表。';
COMMENT ON TABLE global_health_prerequisite_review_event IS
    '全局健康前置条款的人工复核不可变审计记录。';
