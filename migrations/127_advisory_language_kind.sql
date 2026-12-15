-- 允许规则抽取识别外语授课与外语语种提醒。

ALTER TABLE eligibility_advisory
    DROP CONSTRAINT IF EXISTS eligibility_advisory_kind_check;

ALTER TABLE eligibility_advisory
    ADD CONSTRAINT eligibility_advisory_kind_check
    CHECK (kind IN ('HEALTH', 'LANGUAGE'));

COMMENT ON COLUMN eligibility_advisory.kind IS
    '提醒类别：HEALTH 为体检健康提醒，LANGUAGE 为外语语种或授课语言提醒。';
