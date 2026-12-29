-- 正式报告无法生成但已核验点名专业组时保存确定性资格结果。

ALTER TABLE run_result
    DROP CONSTRAINT IF EXISTS run_result_result_kind_check;
ALTER TABLE run_result
    ADD CONSTRAINT run_result_result_kind_check
    CHECK (
        result_kind IN (
            'ALGORITHM_PREVIEW',
            'POLICY_EVIDENCE',
            'POLICY_ANSWER',
            'V1_FORMAL',
            'EXPLAIN_RESULT',
            'ELIGIBILITY_RESULT'
        )
    );

ALTER TABLE run_result
    DROP CONSTRAINT IF EXISTS run_result_kind_profile_check;
ALTER TABLE run_result
    ADD CONSTRAINT run_result_kind_profile_check
    CHECK (
        (
            result_kind IN (
                'ALGORITHM_PREVIEW',
                'V1_FORMAL',
                'EXPLAIN_RESULT',
                'ELIGIBILITY_RESULT'
            )
            AND confirmed_profile_version IS NOT NULL
        )
        OR (
            result_kind IN ('POLICY_EVIDENCE', 'POLICY_ANSWER')
            AND confirmed_profile_version IS NULL
        )
    );

COMMENT ON COLUMN run_result.result_kind IS
    '结果类型；ELIGIBILITY_RESULT 仅用于正式报告无法生成时展示已完成的点名专业组核验。';
