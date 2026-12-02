-- 修复已跳过迁移 55 的部署：草稿读取接口要求 risk_summary 列。
-- 使用 IF NOT EXISTS，使已经执行过迁移 55 的环境可安全重复应用。

ALTER TABLE wishlist_draft_version
    ADD COLUMN IF NOT EXISTS risk_summary JSONB;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conrelid = 'wishlist_draft_version'::regclass
          AND conname = 'wishlist_draft_version_risk_summary_object'
    ) THEN
        ALTER TABLE wishlist_draft_version
            ADD CONSTRAINT wishlist_draft_version_risk_summary_object
            CHECK (
                risk_summary IS NULL
                OR jsonb_typeof(risk_summary) = 'object'
            );
    END IF;
END
$$;

COMMENT ON COLUMN wishlist_draft_version.risk_summary IS
    '由 svc-algo 基于当前拟填院校专业组集合计算的草稿层风险摘要；不改变正式结果';
