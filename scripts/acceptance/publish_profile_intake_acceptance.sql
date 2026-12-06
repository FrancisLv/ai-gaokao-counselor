-- 仅用于隔离验收库发布最小合成 release。

\set ON_ERROR_STOP on

BEGIN;

UPDATE release
SET status = 'PUBLISHED',
    published_at = NOW()
WHERE release_id = 'rel_profile_intake_acceptance_20261206'
  AND status = 'STAGING';

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM release
        WHERE release_id = 'rel_profile_intake_acceptance_20261206'
          AND status = 'PUBLISHED'
    ) THEN
        RAISE EXCEPTION '验收 release 未发布';
    END IF;
END
$$;

COMMIT;
