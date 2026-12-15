-- 规则抽取有界并发策略与运行中的在途调用计数。

ALTER TABLE charter_rule_extraction_rollout_policy
    ADD COLUMN batch_concurrency INTEGER NOT NULL DEFAULT 1
        CHECK (batch_concurrency BETWEEN 1 AND 8);

COMMENT ON COLUMN charter_rule_extraction_rollout_policy.batch_concurrency IS
    '单个规则抽取批次内允许同时执行的模型调用数；历史策略按 1 解释。';

ALTER TABLE rule_extraction_batch_progress
    ADD COLUMN active_call_count INTEGER NOT NULL DEFAULT 0
        CHECK (active_call_count >= 0);

COMMENT ON COLUMN rule_extraction_batch_progress.active_call_count IS
    '当前正在执行的模型调用数；只属于运行态，不写入覆盖账本。';
