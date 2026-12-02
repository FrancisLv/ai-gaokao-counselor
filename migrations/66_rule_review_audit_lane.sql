-- 将无规则审计发现与规则 EXCEPTION 分流，避免把非规则项伪装成人工规则。

ALTER TABLE rule_review_task
    DROP CONSTRAINT IF EXISTS rule_review_task_lane_check;
ALTER TABLE rule_review_task
    ADD CONSTRAINT rule_review_task_lane_check
    CHECK (lane IN (
        'INFORMATIONAL',
        'AUDIT',
        'AUTO',
        'EXCEPTION',
        'SAMPLE'
    ));

ALTER TABLE rule_review_member
    DROP CONSTRAINT IF EXISTS rule_review_member_lane_check;
ALTER TABLE rule_review_member
    ADD CONSTRAINT rule_review_member_lane_check
    CHECK (lane IN (
        'INFORMATIONAL',
        'AUDIT',
        'AUTO',
        'EXCEPTION',
        'SAMPLE'
    ));
