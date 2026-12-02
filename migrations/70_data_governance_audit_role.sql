-- 数据治理角色与审计处置：数据问题由数据责任人确认处理，规则审核员不能代为关闭。

ALTER TABLE admin_account_role
    DROP CONSTRAINT IF EXISTS admin_account_role_role_check;
ALTER TABLE admin_account_role
    ADD CONSTRAINT admin_account_role_role_check
    CHECK (role IN (
        'RULE_REVIEWER',
        'RULE_PUBLISHER',
        'DATA_GOVERNANCE'
    ));

ALTER TABLE rule_audit_resolution
    DROP CONSTRAINT IF EXISTS rule_audit_resolution_disposition_check;
ALTER TABLE rule_audit_resolution
    ADD CONSTRAINT rule_audit_resolution_disposition_check
    CHECK (disposition IN (
        'NO_RULE_REQUIRED',
        'COVERED_BY_RULE',
        'RULE_CREATED',
        'DATA_HANDLED'
    ));

ALTER TABLE rule_audit_resolution
    DROP CONSTRAINT IF EXISTS rule_audit_resolution_check;
ALTER TABLE rule_audit_resolution
    ADD CONSTRAINT rule_audit_resolution_resolved_candidate_check
    CHECK (
        (disposition IN ('NO_RULE_REQUIRED', 'DATA_HANDLED')
         AND resolved_candidate_id IS NULL)
        OR
        (disposition IN ('COVERED_BY_RULE', 'RULE_CREATED')
         AND resolved_candidate_id IS NOT NULL)
    );
