-- 仅用于隔离验收库发布 v4 合成 release。

\set ON_ERROR_STOP on

BEGIN;

UPDATE release
SET status = 'PUBLISHED',
    published_at = NOW()
WHERE release_id = 'rel_profile_intake_acceptance_v4_20261206'
  AND status = 'STAGING';

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM release
        WHERE release_id = 'rel_profile_intake_acceptance_v4_20261206'
          AND status = 'PUBLISHED'
    ) THEN
        RAISE EXCEPTION 'v4 验收 release 未发布';
    END IF;
END
$$;

COMMIT;
