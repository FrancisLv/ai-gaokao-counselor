-- ADR-0053: 条款为中心的规则抽取审核、异步重新抽取与版本化抽取 Skill。

CREATE TABLE rule_extraction_skill_version (
    skill_version_id       TEXT PRIMARY KEY
                           CHECK (skill_version_id ~ '^rule_skill_[0-9a-f]{24}$'),
    parent_skill_version_id TEXT
                           REFERENCES rule_extraction_skill_version(skill_version_id),
    status                 TEXT NOT NULL
                           CHECK (status IN ('DRAFT', 'PUBLISHED', 'SUPERSEDED')),
    content                TEXT NOT NULL CHECK (btrim(content) <> ''),
    content_sha256         CHAR(64) NOT NULL
                           CHECK (content_sha256 ~ '^[0-9a-f]{64}$'),
    created_by             TEXT NOT NULL CHECK (btrim(created_by) <> ''),
    created_at             TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    published_by           TEXT,
    published_at           TIMESTAMPTZ,
    CHECK (
        (status = 'DRAFT' AND published_by IS NULL AND published_at IS NULL)
        OR
        (status IN ('PUBLISHED', 'SUPERSEDED')
         AND published_by IS NOT NULL AND published_at IS NOT NULL)
    ),
    CHECK (parent_skill_version_id IS NULL OR parent_skill_version_id <> skill_version_id)
);

CREATE UNIQUE INDEX uq_rule_extraction_skill_published
    ON rule_extraction_skill_version ((TRUE))
    WHERE status = 'PUBLISHED';

WITH initial_skill(content) AS (
    VALUES ($skill$
# 招生资格规则抽取 Skill v1

1. 只有明确禁止、限报、不得录取或不符合者退档的条款才形成硬性资格规则。
2. 建议、慎重、不适宜等提醒不形成 FAIL 规则。
3. 专业作用对象必须来自原文语义，并绑定当前 release 的招生计划专业。
4. 资格事实必须来自受控字段目录，不能用近似字段替代。
5. 单条规则只表达一个可确定性执行的资格条件。
6. 审核员确认的误抽和漏抽经验只能形成 Skill 草稿，发布后才能影响后续抽取。
$skill$)
)
INSERT INTO rule_extraction_skill_version (
    skill_version_id, status, content, content_sha256, created_by,
    published_by, published_at
)
SELECT
    'rule_skill_000000000000000000000001',
    'PUBLISHED',
    content,
    encode(sha256(convert_to(content, 'UTF8')), 'hex'),
    'system',
    'system',
    clock_timestamp()
FROM initial_skill;

CREATE TABLE rule_extraction_feedback (
    feedback_id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    batch_id              UUID NOT NULL
                          REFERENCES rule_extraction_batch(batch_id)
                          ON DELETE CASCADE,
    doc_id                TEXT NOT NULL CHECK (btrim(doc_id) <> ''),
    candidate_id          UUID
                          REFERENCES rule_extraction_candidate(candidate_id)
                          ON DELETE SET NULL,
    feedback_kind         TEXT NOT NULL
                          CHECK (feedback_kind IN ('WRONG_RULE', 'MISSING_RULE')),
    reason_code           TEXT NOT NULL
                          CHECK (reason_code ~ '^[A-Z][A-Z0-9_]{2,63}$'),
    reason_label          TEXT NOT NULL CHECK (btrim(reason_label) <> ''),
    review_note           TEXT NOT NULL CHECK (btrim(review_note) <> ''),
    clause_id             TEXT NOT NULL CHECK (btrim(clause_id) <> ''),
    clause_section        TEXT NOT NULL,
    clause_start          INTEGER NOT NULL CHECK (clause_start >= 0),
    clause_end            INTEGER NOT NULL CHECK (clause_end > clause_start),
    clause_text           TEXT NOT NULL CHECK (btrim(clause_text) <> ''),
    clause_sha256         CHAR(64) NOT NULL
                          CHECK (clause_sha256 ~ '^[0-9a-f]{64}$'),
    source_snapshot_sha256 CHAR(64) NOT NULL
                          CHECK (source_snapshot_sha256 ~ '^[0-9a-f]{64}$'),
    reviewed_by           TEXT NOT NULL CHECK (btrim(reviewed_by) <> ''),
    idempotency_key       TEXT NOT NULL UNIQUE
                          CHECK (btrim(idempotency_key) <> ''),
    created_at            TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CHECK (
        (feedback_kind = 'WRONG_RULE' AND candidate_id IS NOT NULL)
        OR
        (feedback_kind = 'MISSING_RULE' AND candidate_id IS NULL)
    )
);

CREATE INDEX idx_rule_extraction_feedback_document
    ON rule_extraction_feedback(batch_id, doc_id, created_at);

CREATE TABLE rule_reextraction_job (
    job_id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    feedback_id            UUID NOT NULL UNIQUE
                           REFERENCES rule_extraction_feedback(feedback_id)
                           ON DELETE CASCADE,
    skill_version_id       TEXT NOT NULL
                           REFERENCES rule_extraction_skill_version(skill_version_id),
    status                 TEXT NOT NULL DEFAULT 'QUEUED'
                           CHECK (status IN ('QUEUED', 'RUNNING', 'SUCCEEDED', 'FAILED')),
    attempt_count          INTEGER NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
    session_id             UUID,
    run_id                 UUID,
    result_json            JSONB NOT NULL DEFAULT '{}'::jsonb
                           CHECK (jsonb_typeof(result_json) = 'object'),
    error_message          TEXT NOT NULL DEFAULT '',
    created_at             TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    started_at             TIMESTAMPTZ,
    completed_at           TIMESTAMPTZ,
    CHECK (
        (status IN ('QUEUED', 'RUNNING') AND completed_at IS NULL)
        OR
        (status IN ('SUCCEEDED', 'FAILED') AND completed_at IS NOT NULL)
    )
);

CREATE INDEX idx_rule_reextraction_job_status
    ON rule_reextraction_job(status, created_at);

CREATE TABLE rule_extraction_experience (
    experience_id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    feedback_id            UUID NOT NULL UNIQUE
                           REFERENCES rule_extraction_feedback(feedback_id)
                           ON DELETE CASCADE,
    skill_draft_version_id TEXT
                           REFERENCES rule_extraction_skill_version(skill_version_id),
    source_skill_version_id TEXT NOT NULL
                           REFERENCES rule_extraction_skill_version(skill_version_id),
    principle_text         TEXT NOT NULL CHECK (btrim(principle_text) <> ''),
    outcome_json           JSONB NOT NULL DEFAULT '{}'::jsonb
                           CHECK (jsonb_typeof(outcome_json) = 'object'),
    created_by             TEXT NOT NULL CHECK (btrim(created_by) <> ''),
    created_at             TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

CREATE INDEX idx_rule_extraction_experience_created
    ON rule_extraction_experience(created_at DESC);

CREATE TABLE rule_extraction_document_review (
    batch_id               UUID NOT NULL
                           REFERENCES rule_extraction_batch(batch_id)
                           ON DELETE CASCADE,
    doc_id                 TEXT NOT NULL CHECK (btrim(doc_id) <> ''),
    status                 TEXT NOT NULL DEFAULT 'IN_REVIEW'
                           CHECK (status IN ('IN_REVIEW', 'COMPLETED')),
    completed_by           TEXT,
    completed_at           TIMESTAMPTZ,
    updated_at             TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (batch_id, doc_id),
    CHECK (
        (status = 'IN_REVIEW' AND completed_by IS NULL AND completed_at IS NULL)
        OR
        (status = 'COMPLETED'
         AND completed_by IS NOT NULL AND btrim(completed_by) <> ''
         AND completed_at IS NOT NULL)
    )
);

COMMENT ON TABLE rule_extraction_skill_version IS
    '版本化规则抽取 Skill；生产任务只能绑定 PUBLISHED 版本，草稿需发布后生效';
COMMENT ON TABLE rule_extraction_feedback IS
    '审核员对误抽或漏抽的不可变反馈，绑定具体条款证据与来源快照';
COMMENT ON TABLE rule_reextraction_job IS
    '审核反馈触发的持久异步重新抽取任务，固定 Skill 版本';
COMMENT ON TABLE rule_extraction_experience IS
    '通过确定性校验后形成的抽取经验，并链接由该经验生成的 Skill 草稿';
COMMENT ON TABLE rule_extraction_document_review IS
    '单份章程的抽取覆盖审核状态，不等于规则批准、覆盖签字或发布';
