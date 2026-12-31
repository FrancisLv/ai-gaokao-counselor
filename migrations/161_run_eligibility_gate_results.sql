BEGIN;

CREATE TABLE IF NOT EXISTS run_eligibility_gate_result (
    result_id BIGSERIAL PRIMARY KEY,
    run_id UUID NOT NULL REFERENCES run(run_id) ON DELETE CASCADE,
    task_kind VARCHAR(64) NOT NULL,
    status VARCHAR(16) NOT NULL
        CHECK (
            status IN (
                'COMPLETE',
                'PARTIAL',
                'BLOCKED',
                'ERROR',
                'UNKNOWN'
            )
        ),
    evaluated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_run_eligibility_gate_result_evaluated_at
    ON run_eligibility_gate_result (evaluated_at DESC);

CREATE INDEX IF NOT EXISTS idx_run_eligibility_gate_result_run_id
    ON run_eligibility_gate_result (run_id, evaluated_at);

COMMIT;
