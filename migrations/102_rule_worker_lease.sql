-- 投影与反馈重抽任务的租约、接管 fencing、心跳和截止时间。

ALTER TABLE charter_rule_projection_job
    ADD COLUMN IF NOT EXISTS session_id UUID,
    ADD COLUMN IF NOT EXISTS run_id UUID,
    ADD COLUMN IF NOT EXISTS lease_owner TEXT NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS lease_epoch INTEGER NOT NULL DEFAULT 0
        CHECK (lease_epoch >= 0),
    ADD COLUMN IF NOT EXISTS lease_expires_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS heartbeat_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS deadline_at TIMESTAMPTZ;

ALTER TABLE rule_reextraction_job
    ADD COLUMN IF NOT EXISTS lease_owner TEXT NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS lease_epoch INTEGER NOT NULL DEFAULT 0
        CHECK (lease_epoch >= 0),
    ADD COLUMN IF NOT EXISTS lease_expires_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS heartbeat_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS deadline_at TIMESTAMPTZ;

CREATE INDEX IF NOT EXISTS idx_charter_rule_projection_job_lease
    ON charter_rule_projection_job(
        status, lease_expires_at, created_at
    );

CREATE INDEX IF NOT EXISTS idx_rule_reextraction_job_lease
    ON rule_reextraction_job(
        status, lease_expires_at, created_at
    );

COMMENT ON COLUMN charter_rule_projection_job.lease_owner IS
    '当前持有投影任务的 worker 标识';
COMMENT ON COLUMN charter_rule_projection_job.lease_epoch IS
    '任务领取代数；迟到 worker 必须匹配 owner 和 epoch 才能提交';
COMMENT ON COLUMN rule_reextraction_job.lease_owner IS
    '当前持有重抽任务的 worker 标识';
COMMENT ON COLUMN rule_reextraction_job.lease_epoch IS
    '任务领取代数；迟到 worker 必须匹配 owner 和 epoch 才能提交';
