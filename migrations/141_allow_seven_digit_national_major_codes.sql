-- 教育部《普通高等学校本科专业目录（2025年）》包含 5 个 7 位标准专业代码。

BEGIN;

ALTER TABLE major_catalog_major
    DROP CONSTRAINT IF EXISTS major_catalog_major_major_code_check;
ALTER TABLE major_catalog_major
    ADD CONSTRAINT major_catalog_major_major_code_check
    CHECK (major_code ~ '^[0-9]{6,7}[A-Z]{0,2}$');

COMMIT;
