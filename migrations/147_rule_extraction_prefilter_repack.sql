-- 规则抽取预筛后的批次重打包与独立预筛批量。

ALTER TABLE charter_rule_extraction_rollout_policy
    ADD COLUMN prefilter_max_units_per_request INTEGER NOT NULL DEFAULT 12
        CHECK (
            prefilter_max_units_per_request >= 1
            AND prefilter_max_units_per_request <= 64
        ),
    ADD COLUMN prefilter_repack_enabled BOOLEAN NOT NULL DEFAULT FALSE;

COMMENT ON COLUMN
    charter_rule_extraction_rollout_policy.prefilter_max_units_per_request
    IS '预筛模型每批最多处理的来源单元数；旧策略保持 12。';

COMMENT ON COLUMN
    charter_rule_extraction_rollout_policy.prefilter_repack_enabled
    IS '预筛安全跳过后是否在同一抽取批次内按原文顺序重新打包剩余主模型单元。';
