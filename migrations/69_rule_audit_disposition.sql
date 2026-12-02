-- 遗漏审计发现的人工处置；发现的证据快照保持在 audit 表中不可变。

ALTER TABLE rule_extraction_candidate
    ADD COLUMN IF NOT EXISTS audit_finding_index INTEGER
        CHECK (audit_finding_index IS NULL OR audit_finding_index >= 0);

CREATE TABLE IF NOT EXISTS rule_audit_resolution (
    batch_id                 UUID NOT NULL,
    chunk_id                 TEXT NOT NULL,
    finding_index            INTEGER NOT NULL CHECK (finding_index >= 0),
    finding_kind             TEXT NOT NULL CHECK (finding_kind IN (
                                 'MISSING_REQUIREMENT',
                                 'WRONG_SCOPE',
                                 'WRONG_FIELD',
                                 'AMBIGUOUS_MAPPING',
                                 'UNSUPPORTED_FACT'
                             )),
    source_quote             TEXT NOT NULL CHECK (btrim(source_quote) <> ''),
    finding_reason           TEXT NOT NULL CHECK (btrim(finding_reason) <> ''),
    disposition              TEXT NOT NULL CHECK (disposition IN (
                                 'NO_RULE_REQUIRED',
                                 'COVERED_BY_RULE',
                                 'RULE_CREATED'
                             )),
    resolution_reason        TEXT NOT NULL CHECK (btrim(resolution_reason) <> ''),
    resolved_candidate_id    UUID
                             REFERENCES rule_extraction_candidate(candidate_id)
                             ON DELETE RESTRICT,
    reviewed_by              TEXT NOT NULL CHECK (btrim(reviewed_by) <> ''),
    reviewed_at              TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    idempotency_key          TEXT NOT NULL UNIQUE
                             CHECK (btrim(idempotency_key) <> ''),
    PRIMARY KEY (batch_id, chunk_id, finding_index),
    FOREIGN KEY (batch_id, chunk_id)
        REFERENCES rule_extraction_omission_audit(batch_id, chunk_id)
        ON DELETE CASCADE,
    CHECK (
        (disposition = 'NO_RULE_REQUIRED' AND resolved_candidate_id IS NULL)
        OR
        (disposition IN ('COVERED_BY_RULE', 'RULE_CREATED')
         AND resolved_candidate_id IS NOT NULL)
    )
);

CREATE INDEX IF NOT EXISTS idx_rule_audit_resolution_batch
    ON rule_audit_resolution(batch_id, chunk_id, finding_index);

ALTER TABLE rule_review_event
    DROP CONSTRAINT IF EXISTS rule_review_event_event_kind_check;
ALTER TABLE rule_review_event
    ADD CONSTRAINT rule_review_event_event_kind_check
    CHECK (event_kind IN (
        'PLAN_CREATED',
        'TASK_DECIDED',
        'AUDIT_DISPOSED',
        'QUALITY_EVALUATED',
        'COVERAGE_SIGNED',
        'PLAN_PUBLISHED',
        'PLAN_STALE'
    ));

-- 将历史合成候选按作业员当时写入的不可变 compile_reason 精确关联到 finding 下标。
WITH findings AS (
    SELECT audit.batch_id,
           audit.chunk_id,
           finding.ordinality - 1 AS finding_index,
           item.value ->> 'kind' AS finding_kind,
           item.value ->> 'source_quote' AS source_quote,
           item.value ->> 'reason' AS finding_reason
    FROM rule_extraction_omission_audit audit
    CROSS JOIN LATERAL jsonb_array_elements(audit.findings)
        WITH ORDINALITY AS finding(value, ordinality)
    CROSS JOIN LATERAL (SELECT finding.value) AS item
)
UPDATE rule_extraction_candidate candidate
SET audit_finding_index = findings.finding_index
FROM findings
WHERE candidate.batch_id = findings.batch_id
  AND candidate.chunk_id = findings.chunk_id
  AND candidate.audit_finding_index IS NULL
  AND candidate.compile_reason = LEFT(
      'OMISSION_AUDIT_' || findings.finding_kind || ': '
      || findings.finding_reason || ' | 原文：' || findings.source_quote,
      2000
  );

COMMENT ON TABLE rule_audit_resolution IS
    '审核员对单条遗漏审计发现的不可变处置，用于关闭发布门禁并保留证据';
