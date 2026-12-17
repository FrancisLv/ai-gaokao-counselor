-- 恢复规则审核审计处置事件类型：69 引入 AUDIT_DISPOSED，75 重建约束时遗漏，
-- 导致新库无法记录审计发现的处置。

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
        'PLAN_STALE',
        'SCOPE_VERIFICATION_SIGNED'
    ));
