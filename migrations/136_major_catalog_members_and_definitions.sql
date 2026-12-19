-- ADR-0102：完整国家专业目录成员与版本化学校年度类别定义。

ALTER TABLE major_catalog_version
    ADD COLUMN is_sealed BOOLEAN NOT NULL DEFAULT TRUE;

UPDATE major_catalog_version
SET is_sealed = TRUE;

ALTER TABLE major_catalog_version
    ALTER COLUMN is_sealed SET DEFAULT FALSE;

ALTER TABLE major_catalog_class
    ADD COLUMN class_order INTEGER;

WITH ordered AS (
    SELECT catalog_version,
           class_code,
           ROW_NUMBER() OVER (
               PARTITION BY catalog_version
               ORDER BY class_code
           ) AS class_order
    FROM major_catalog_class
)
UPDATE major_catalog_class class_row
SET class_order = ordered.class_order
FROM ordered
WHERE class_row.catalog_version = ordered.catalog_version
  AND class_row.class_code = ordered.class_code;

ALTER TABLE major_catalog_class
    ALTER COLUMN class_order SET NOT NULL,
    ADD CONSTRAINT major_catalog_class_order_check
        CHECK (class_order > 0),
    ADD CONSTRAINT major_catalog_class_identity_key
        UNIQUE (catalog_version, class_order);

CREATE TABLE major_catalog_major (
    catalog_version   TEXT NOT NULL
                      REFERENCES major_catalog_version(catalog_version),
    class_code        CHAR(4) NOT NULL,
    major_code        VARCHAR(12) NOT NULL CHECK (
        major_code ~ '^[0-9]{6}[A-Z]{0,2}$'
    ),
    major_name        TEXT NOT NULL CHECK (btrim(major_name) <> ''),
    major_type        TEXT NOT NULL CHECK (
        major_type IN ('BASIC', 'SPECIAL', 'STATE_CONTROLLED')
    ),
    member_order      INTEGER NOT NULL CHECK (member_order > 0),
    PRIMARY KEY (catalog_version, major_code),
    UNIQUE (catalog_version, class_code, member_order),
    FOREIGN KEY (catalog_version, class_code)
        REFERENCES major_catalog_class(catalog_version, class_code),
    CHECK (left(major_code, 4) = class_code)
);

CREATE INDEX idx_major_catalog_major_class
    ON major_catalog_major(catalog_version, class_code, member_order);

CREATE OR REPLACE FUNCTION reject_sealed_major_catalog_child_mutation()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
DECLARE
    sealed BOOLEAN;
BEGIN
    IF TG_OP = 'INSERT' THEN
        SELECT version.is_sealed
        INTO sealed
        FROM major_catalog_version version
        WHERE version.catalog_version = NEW.catalog_version;
        IF COALESCE(sealed, FALSE) THEN
            RAISE EXCEPTION 'sealed major catalog versions are immutable';
        END IF;
        RETURN NEW;
    END IF;
    RAISE EXCEPTION 'major catalog rows are immutable';
END;
$$;

CREATE TRIGGER major_catalog_class_immutable
BEFORE INSERT OR UPDATE OR DELETE ON major_catalog_class
FOR EACH ROW EXECUTE FUNCTION reject_sealed_major_catalog_child_mutation();

CREATE TRIGGER major_catalog_major_immutable
BEFORE INSERT OR UPDATE OR DELETE ON major_catalog_major
FOR EACH ROW EXECUTE FUNCTION reject_sealed_major_catalog_child_mutation();

CREATE OR REPLACE FUNCTION reject_sealed_major_catalog_version_mutation()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'major catalog versions are immutable';
    END IF;
    IF OLD.is_sealed THEN
        RAISE EXCEPTION 'sealed major catalog versions are immutable';
    END IF;
    IF NEW.is_sealed IS NOT TRUE
       OR NEW.catalog_version IS DISTINCT FROM OLD.catalog_version
       OR NEW.effective_year IS DISTINCT FROM OLD.effective_year
       OR NEW.source_uri IS DISTINCT FROM OLD.source_uri
       OR NEW.content_sha256 IS DISTINCT FROM OLD.content_sha256
       OR NEW.coverage_status IS DISTINCT FROM OLD.coverage_status
       OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
        RAISE EXCEPTION 'major catalog versions may only be sealed';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER major_catalog_version_immutable
BEFORE UPDATE OR DELETE ON major_catalog_version
FOR EACH ROW EXECUTE FUNCTION reject_sealed_major_catalog_version_mutation();

ALTER TABLE major_class_resolution
    ADD COLUMN definition_key TEXT,
    ADD COLUMN definition_scope JSONB NOT NULL DEFAULT '{}'::jsonb,
    ADD COLUMN member_majors JSONB NOT NULL DEFAULT '[]'::jsonb,
    ADD COLUMN source_type TEXT NOT NULL DEFAULT 'LEGACY',
    ADD COLUMN source_version TEXT NOT NULL DEFAULT '',
    ADD COLUMN input_sha256 CHAR(64);

UPDATE major_class_resolution
SET definition_key = 'school:'
        || university_id::TEXT || ':'
        || application_year::TEXT || ':'
        || normalized_class_name,
    member_majors = COALESCE(
        (
            SELECT jsonb_agg(
                jsonb_build_object(
                    'national_major_code', '',
                    'national_major_name', member_name,
                    'school_major_name', member_name,
                    'base_major_name', member_name
                )
                ORDER BY member_order
            )
            FROM unnest(member_major_names)
                 WITH ORDINALITY AS member(member_name, member_order)
        ),
        '[]'::jsonb
    ),
    input_sha256 = evidence_sha256;

ALTER TABLE major_class_resolution
    ALTER COLUMN definition_key SET NOT NULL,
    ALTER COLUMN input_sha256 SET NOT NULL,
    DROP CONSTRAINT major_class_resolution_university_id_application_year_norma_key,
    ADD CONSTRAINT major_class_resolution_definition_version_key
        UNIQUE (definition_key, version),
    ADD CONSTRAINT major_class_resolution_definition_scope_check
        CHECK (jsonb_typeof(definition_scope) = 'object'),
    ADD CONSTRAINT major_class_resolution_member_majors_check
        CHECK (jsonb_typeof(member_majors) = 'array'),
    ADD CONSTRAINT major_class_resolution_input_sha256_check
        CHECK (input_sha256 ~ '^[0-9a-f]{64}$');

CREATE INDEX idx_major_class_resolution_definition
    ON major_class_resolution(
        university_id,
        application_year,
        normalized_class_name,
        definition_key,
        version DESC
    );

COMMENT ON TABLE major_catalog_major IS
    'ADR-0102 immutable national catalog member majors grouped by class code';
COMMENT ON COLUMN major_class_resolution.definition_key IS
    'Stable school-year definition identity; scoped definitions add a scope hash';
COMMENT ON COLUMN major_class_resolution.member_majors IS
    'Structured member identities; member_major_names remains compatibility projection';
