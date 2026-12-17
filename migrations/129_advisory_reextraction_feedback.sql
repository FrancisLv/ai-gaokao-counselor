-- 资格风险提醒重抽使用独立反馈类型，避免被误判为"漏抽硬规则"。

ALTER TABLE rule_extraction_feedback
    DROP CONSTRAINT rule_extraction_feedback_feedback_kind_check,
    ADD CONSTRAINT rule_extraction_feedback_feedback_kind_check
        CHECK (feedback_kind IN (
            'WRONG_RULE',
            'MISSING_RULE',
            'MISSING_ADVISORY'
        ));

ALTER TABLE rule_extraction_feedback
    DROP CONSTRAINT rule_extraction_feedback_check1,
    ADD CONSTRAINT rule_extraction_feedback_check1
        CHECK (
            (feedback_kind = 'WRONG_RULE' AND candidate_id IS NOT NULL)
            OR (
                feedback_kind IN ('MISSING_RULE', 'MISSING_ADVISORY')
                AND candidate_id IS NULL
            )
        );

ALTER TABLE rule_extraction_feedback
    DROP CONSTRAINT rule_extraction_feedback_source_contract_check,
    ADD CONSTRAINT rule_extraction_feedback_source_contract_check
        CHECK (
            (
                target_contract_version = 'LEGACY_CLAUSE_V1'
                AND semantic_rule_id IS NULL
            )
            OR (
                target_contract_version = 'SOURCE_UNIT_FEEDBACK_V1'
                AND (
                    feedback_kind IN (
                        'MISSING_RULE',
                        'MISSING_ADVISORY'
                    )
                    OR (
                        feedback_kind = 'WRONG_RULE'
                        AND semantic_rule_id IS NOT NULL
                        AND semantic_rule_id ~ '^rsr_[0-9a-f]{24}$'
                    )
                )
            )
        );

-- 旧批次中由兜底体检门禁强制关闭的来源单元，补记确定性来源。
-- 该来源单元只能由审核员处理异常，不应提供重新抽取入口。
UPDATE rule_source_unit_disposition disposition
SET disposition_source =
        'DETERMINISTIC_UNSCOPED_HEALTH_ENFORCEMENT'
FROM rule_source_unit unit
WHERE disposition.batch_id = unit.batch_id
  AND disposition.unit_id = unit.unit_id
  AND disposition.disposition = 'UNSUPPORTED'
  AND disposition.disposition_source = 'MODEL_SOURCE_UNIT_V1'
  AND disposition.failure_code = 'RULE_MODEL_UNSUPPORTED'
  AND unit.text_content ~
      '原则上不予录取.{0,40}健康状况不符合.{0,40}专业(录取)?要求';

COMMENT ON CONSTRAINT rule_extraction_feedback_feedback_kind_check
    ON rule_extraction_feedback IS
    '误抽、漏抽硬规则与漏抽资格风险提醒必须使用独立反馈类型';
