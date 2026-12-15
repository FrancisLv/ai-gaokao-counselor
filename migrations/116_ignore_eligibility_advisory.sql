-- 审核员可以选择不发布某条资格风险提醒；选择本身保留不可变审计。

ALTER TABLE eligibility_advisory
    DROP CONSTRAINT eligibility_advisory_review_status_check,
    ADD CONSTRAINT eligibility_advisory_review_status_check
        CHECK (review_status IN (
            'PENDING',
            'APPROVED',
            'REJECTED',
            'IGNORED'
        ));

ALTER TABLE eligibility_advisory_review_event
    DROP CONSTRAINT eligibility_advisory_review_event_decision_check,
    ADD CONSTRAINT eligibility_advisory_review_event_decision_check
        CHECK (decision IN (
            'APPROVED',
            'REJECTED',
            'IGNORED'
        ));

COMMENT ON COLUMN eligibility_advisory.review_status IS
    'APPROVED 发布提醒；REJECTED 表示提醒不成立；IGNORED 表示提醒可能存在但审核员选择不发布';
