-- V1 招生域：将艺术、体育和定向招生从普通计划支持范围中拆分出来。

ALTER TABLE enrollment_plan
    DROP CONSTRAINT IF EXISTS enrollment_plan_program_type_check;

CREATE OR REPLACE FUNCTION classify_enrollment_plan_program_type(
    major_note TEXT,
    category_value TEXT,
    batch_value TEXT,
    major_name_value TEXT
) RETURNS TEXT
LANGUAGE plpgsql
IMMUTABLE
AS $$
DECLARE
    note TEXT := regexp_replace(
        COALESCE(major_note, ''),
        '\s+',
        '',
        'g'
    );
    category_text TEXT := regexp_replace(
        COALESCE(category_value, ''),
        '\s+',
        '',
        'g'
    );
    batch_text TEXT := regexp_replace(
        COALESCE(batch_value, ''),
        '\s+',
        '',
        'g'
    );
    major_name_text TEXT := regexp_replace(
        COALESCE(major_name_value, ''),
        '\s+',
        '',
        'g'
    );
    admission_scope TEXT := category_text || batch_text;
    national BOOLEAN := position('国家专项' IN note) > 0;
    local BOOLEAN := position('地方专项' IN note) > 0;
    university BOOLEAN := position('高校专项' IN note) > 0;
    directed_pattern TEXT := '(定向就业|定向培养|定向招生|定向类(招生|计划|专业)?|[（(]定向[）)]|公费定向|优师计划|公费师范生|教师专项计划|农村订单定向|订单定向|免费医学定向生|定向师范生|定向医学生)';
BEGIN
    IF position('体育' IN admission_scope) > 0 THEN
        RETURN 'SPORTS_SPECIAL';
    END IF;
    IF position('艺术' IN admission_scope) > 0 THEN
        RETURN 'ART_SPECIAL';
    END IF;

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

    IF note ~ directed_pattern OR major_name_text ~ directed_pattern THEN
        RETURN 'DIRECTED_SPECIAL';
    END IF;
    IF note ~ '(中外合作|预科|民族班)' THEN
        RETURN 'OTHER';
    END IF;
    RETURN 'NORMAL';
END;
$$;

CREATE OR REPLACE FUNCTION set_enrollment_plan_program_type()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
DECLARE
    note TEXT := '';
    classified TEXT := '';
BEGIN
    IF NEW.major_id IS NOT NULL THEN
        SELECT major.major_note
        INTO note
        FROM major
        WHERE major.id = NEW.major_id;
    END IF;
    classified := classify_enrollment_plan_program_type(
        COALESCE(note, ''),
        COALESCE(NEW.category, ''),
        COALESCE(NEW.batch, ''),
        COALESCE(NEW.major_name, '')
    );
    IF NEW.major_id IS NOT NULL OR classified <> 'NORMAL' THEN
        NEW.plan_program_type := classified;
    ELSIF NEW.plan_program_type IS NULL
          OR btrim(NEW.plan_program_type) = '' THEN
        NEW.plan_program_type := classify_enrollment_plan_program_type(
            '',
            COALESCE(NEW.category, ''),
            COALESCE(NEW.batch, ''),
            COALESCE(NEW.major_name, '')
        );
    END IF;
    RETURN NEW;
END;
$$;

UPDATE enrollment_plan plan
SET plan_program_type = classify_enrollment_plan_program_type(
    COALESCE(major.major_note, ''),
    COALESCE(plan.category, ''),
    COALESCE(plan.batch, ''),
    COALESCE(plan.major_name, '')
)
FROM major
WHERE major.id = plan.major_id;

UPDATE enrollment_plan plan
SET plan_program_type = classify_enrollment_plan_program_type(
    '',
    COALESCE(plan.category, ''),
    COALESCE(plan.batch, ''),
    COALESCE(plan.major_name, '')
)
WHERE plan.major_id IS NULL;

DROP TRIGGER IF EXISTS trg_set_enrollment_plan_program_type
    ON enrollment_plan;
CREATE TRIGGER trg_set_enrollment_plan_program_type
    BEFORE INSERT OR UPDATE OF major_id, plan_program_type, category, batch,
        major_name
    ON enrollment_plan
    FOR EACH ROW
    EXECUTE FUNCTION set_enrollment_plan_program_type();

ALTER TABLE enrollment_plan
    ADD CONSTRAINT enrollment_plan_program_type_check
    CHECK (
        plan_program_type IN (
            'NORMAL',
            'NATIONAL_SPECIAL',
            'LOCAL_SPECIAL',
            'UNIVERSITY_SPECIAL',
            'DIRECTED_SPECIAL',
            'ART_SPECIAL',
            'SPORTS_SPECIAL',
            'OTHER',
            'UNKNOWN'
        )
    );

COMMENT ON COLUMN enrollment_plan.plan_program_type IS
    'V1 计划类型：NORMAL / NATIONAL_SPECIAL / LOCAL_SPECIAL / UNIVERSITY_SPECIAL / DIRECTED_SPECIAL / ART_SPECIAL / SPORTS_SPECIAL / OTHER / UNKNOWN';
