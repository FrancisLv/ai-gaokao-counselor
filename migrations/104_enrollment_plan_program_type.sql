-- V1：专项计划专业组不进入候选、规则投影或在线推荐。

ALTER TABLE enrollment_plan
    ADD COLUMN IF NOT EXISTS plan_program_type TEXT NOT NULL
        DEFAULT 'NORMAL';

CREATE OR REPLACE FUNCTION classify_enrollment_plan_program_type(
    major_note TEXT
) RETURNS TEXT
LANGUAGE plpgsql
IMMUTABLE
AS $$
DECLARE
    normalized TEXT := regexp_replace(
        COALESCE(major_note, ''),
        '\s+',
        '',
        'g'
    );
    national BOOLEAN := position('国家专项' IN normalized) > 0;
    local BOOLEAN := position('地方专项' IN normalized) > 0;
    university BOOLEAN := position('高校专项' IN normalized) > 0;
BEGIN
    IF (national::int + local::int + university::int) > 1 THEN
        RETURN 'UNKNOWN';
    END IF;
    IF national THEN
        RETURN 'NATIONAL_SPECIAL';
    END IF;
    IF local THEN
        RETURN 'LOCAL_SPECIAL';
    END IF;
    IF university THEN
        RETURN 'UNIVERSITY_SPECIAL';
    END IF;
    IF normalized ~ '(定向就业|中外合作|预科|民族班)' THEN
        RETURN 'OTHER';
    END IF;
    RETURN 'NORMAL';
END;
$$;

ALTER TABLE enrollment_plan
    DROP CONSTRAINT IF EXISTS enrollment_plan_program_type_check;

UPDATE enrollment_plan plan
SET plan_program_type = classify_enrollment_plan_program_type(
    COALESCE(major.major_note, '')
)
FROM major
WHERE major.id = plan.major_id;

ALTER TABLE enrollment_plan
    DROP CONSTRAINT IF EXISTS enrollment_plan_program_type_check;
ALTER TABLE enrollment_plan
    ADD CONSTRAINT enrollment_plan_program_type_check
    CHECK (
        plan_program_type IN (
            'NORMAL',
            'NATIONAL_SPECIAL',
            'LOCAL_SPECIAL',
            'UNIVERSITY_SPECIAL',
            'OTHER',
            'UNKNOWN'
        )
    );

CREATE OR REPLACE FUNCTION set_enrollment_plan_program_type()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
DECLARE
    note TEXT;
BEGIN
    IF NEW.major_id IS NOT NULL THEN
        SELECT major.major_note
        INTO note
        FROM major
        WHERE major.id = NEW.major_id;
        NEW.plan_program_type := classify_enrollment_plan_program_type(note);
    ELSIF NEW.plan_program_type IS NULL
          OR btrim(NEW.plan_program_type) = '' THEN
        NEW.plan_program_type := 'NORMAL';
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_set_enrollment_plan_program_type
    ON enrollment_plan;
CREATE TRIGGER trg_set_enrollment_plan_program_type
    BEFORE INSERT OR UPDATE OF major_id, plan_program_type
    ON enrollment_plan
    FOR EACH ROW
    EXECUTE FUNCTION set_enrollment_plan_program_type();

CREATE INDEX IF NOT EXISTS idx_enrollment_plan_program_type_scope
    ON enrollment_plan(
        release_id, province, year, category, batch, plan_program_type
    );

COMMENT ON COLUMN enrollment_plan.plan_program_type IS
    'V1 计划类型：NORMAL / NATIONAL_SPECIAL / LOCAL_SPECIAL / UNIVERSITY_SPECIAL / OTHER / UNKNOWN';
