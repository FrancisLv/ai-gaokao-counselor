-- FR-28：允许受控只读查询评测记录明确的非 PASS 阻断状态。

ALTER TABLE eval_run_record
    DROP CONSTRAINT IF EXISTS eval_run_record_gate_status_check;

ALTER TABLE eval_run_record
    ADD CONSTRAINT eval_run_record_gate_status_check
    CHECK (
        gate_status IN (
            'PASS',
            'FAIL',
            'BLOCKED_PENDING_SIGNOFF',
            'BLOCKED_CONTRACT_ONLY',
            'BLOCKED_PENDING_REAL_EXECUTION',
            'BLOCKED_PENDING_HUMAN_REVIEW',
            'BLOCKED_PENDING_COST_CONFIRMATION'
        )
    );
