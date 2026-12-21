-- 规则集发布后，来源章程修订、导入项和导入批次应同步显示为已发布。
-- 旧版本只更新 charter_rule_set 与 release，导致材料页长期停留在 REVIEW_READY。

WITH published_revisions AS (
    SELECT DISTINCT revision.revision_id
    FROM charter_rule_set ruleset
    JOIN charter_revision revision
      ON ruleset.doc_id = 'charter:' || revision.revision_id::text
    WHERE ruleset.status = 'PUBLISHED'
      AND revision.status IN ('REVIEW_READY', 'REVIEWING')
)
UPDATE charter_revision revision
SET status = 'PUBLISHED'
FROM published_revisions published
WHERE revision.revision_id = published.revision_id;

WITH published_revisions AS (
    SELECT DISTINCT revision.revision_id
    FROM charter_rule_set ruleset
    JOIN charter_revision revision
      ON ruleset.doc_id = 'charter:' || revision.revision_id::text
    WHERE ruleset.status = 'PUBLISHED'
      AND revision.status = 'PUBLISHED'
)
UPDATE charter_import_item item
SET status = 'PUBLISHED',
    error_code = '',
    error_message = ''
FROM published_revisions published
WHERE item.revision_id = published.revision_id
  AND item.status = 'REVIEW_READY';

WITH published_imports AS (
    SELECT DISTINCT item.import_id
    FROM charter_rule_set ruleset
    JOIN charter_revision revision
      ON ruleset.doc_id = 'charter:' || revision.revision_id::text
    JOIN charter_import_item item
      ON item.revision_id = revision.revision_id
    WHERE ruleset.status = 'PUBLISHED'
      AND revision.status = 'PUBLISHED'
)
UPDATE charter_import_batch batch
SET status = CASE
        WHEN NOT EXISTS (
            SELECT 1
            FROM charter_import_item item
            WHERE item.import_id = batch.import_id
              AND item.status <> 'PUBLISHED'
        ) THEN 'PUBLISHED'
        WHEN NOT EXISTS (
            SELECT 1
            FROM charter_import_item item
            WHERE item.import_id = batch.import_id
              AND item.status NOT IN ('PUBLISHED', 'REVIEW_READY')
        ) THEN 'REVIEW_READY'
        ELSE batch.status
    END,
    updated_at = clock_timestamp()
FROM published_imports published
WHERE batch.import_id = published.import_id
  AND batch.status <> 'VOIDED';
