-- ADR-0102 / #100：旧类别解析记录的兼容回填、审计与自动重算。

BEGIN;

CREATE OR REPLACE FUNCTION major_class_legacy_definition_scope(
    p_scope_key TEXT
) RETURNS JSONB
LANGUAGE plpgsql
IMMUTABLE
AS $$
DECLARE
    v_key TEXT := btrim(COALESCE(p_scope_key, ''));
    v_parts TEXT[];
BEGIN
    IF v_key = '' THEN
        RETURN '{}'::jsonb;
    END IF;
    v_parts := string_to_array(v_key, ':');
    IF cardinality(v_parts) <> 5
       OR btrim(COALESCE(v_parts[1], '')) = ''
       OR COALESCE(v_parts[2], '') !~ '^[0-9]{4}$'
       OR btrim(COALESCE(v_parts[3], '')) = ''
       OR btrim(COALESCE(v_parts[4], '')) = ''
       OR COALESCE(v_parts[5], '') !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'MAJOR_CLASS_LEGACY_SCOPE_UNRECOGNIZED: %', v_key;
    END IF;
    RETURN jsonb_build_object(
        'province', btrim(v_parts[1]),
        'application_year', v_parts[2]::INTEGER,
        'category', btrim(v_parts[3]),
        'batch', btrim(v_parts[4]),
        'plan_snapshot_sha256', v_parts[5]
    );
END;
$$;

CREATE OR REPLACE FUNCTION major_class_legacy_definition_scope_sha256(
    p_scope_key TEXT
) RETURNS CHAR(64)
LANGUAGE plpgsql
IMMUTABLE
AS $$
DECLARE
    v_scope JSONB :=
        major_class_legacy_definition_scope(p_scope_key);
    v_canonical TEXT;
BEGIN
    IF v_scope = '{}'::jsonb THEN
        v_canonical := '{}';
    ELSE
        v_canonical :=
            '{"application_year":'
            || (v_scope ->> 'application_year')::INTEGER::TEXT
            || ',"batch":' || to_json(v_scope ->> 'batch')::TEXT
            || ',"category":' || to_json(v_scope ->> 'category')::TEXT
            || ',"plan_snapshot_sha256":'
            || to_json(v_scope ->> 'plan_snapshot_sha256')::TEXT
            || ',"province":' || to_json(v_scope ->> 'province')::TEXT
            || '}';
    END IF;
    RETURN encode(
        sha256(convert_to(v_canonical, 'UTF8')),
        'hex'
    );
END;
$$;

CREATE OR REPLACE FUNCTION major_class_legacy_definition_key(
    p_university_id BIGINT,
    p_application_year INTEGER,
    p_normalized_class_name TEXT,
    p_scope_key TEXT
) RETURNS TEXT
LANGUAGE plpgsql
IMMUTABLE
AS $$
DECLARE
    v_base TEXT;
BEGIN
    v_base := 'school:'
        || p_university_id::TEXT || ':'
        || p_application_year::TEXT || ':'
        || p_normalized_class_name;
    IF btrim(COALESCE(p_scope_key, '')) = '' THEN
        RETURN v_base;
    END IF;
    RETURN v_base
        || ':scope:'
        || left(
            major_class_legacy_definition_scope_sha256(p_scope_key),
            16
        );
END;
$$;

CREATE OR REPLACE FUNCTION major_class_legacy_member_majors(
    p_member_names TEXT[]
) RETURNS JSONB
LANGUAGE sql
IMMUTABLE
AS $$
SELECT COALESCE(
    jsonb_agg(
        jsonb_build_object(
            'national_major_code', '',
            'national_major_name', btrim(member.member_name),
            'school_major_name', btrim(member.member_name),
            'base_major_name', btrim(member.member_name)
        )
        ORDER BY member.member_order
    ),
    '[]'::jsonb
)
FROM unnest(COALESCE(p_member_names, ARRAY[]::TEXT[]))
     WITH ORDINALITY AS member(member_name, member_order)
WHERE btrim(member.member_name) <> '';
$$;

CREATE OR REPLACE FUNCTION major_class_legacy_member_set_sha256(
    p_member_names TEXT[]
) RETURNS CHAR(64)
LANGUAGE sql
IMMUTABLE
AS $$
WITH distinct_names AS (
    SELECT DISTINCT btrim(member_name) AS member_name
    FROM unnest(COALESCE(p_member_names, ARRAY[]::TEXT[])) AS member_name
    WHERE btrim(member_name) <> ''
)
SELECT encode(
    sha256(
        convert_to(
            COALESCE(
                to_json(
                    array_agg(
                        member_name COLLATE "C"
                        ORDER BY member_name COLLATE "C"
                    )
                ),
                '[]'::json
            )::text,
            'UTF8'
        )
    ),
    'hex'
)
FROM distinct_names;
$$;

CREATE TABLE IF NOT EXISTS major_class_resolution_migration_audit (
    resolution_id              UUID PRIMARY KEY
                               REFERENCES major_class_resolution(
                                   resolution_id
                               ) ON DELETE RESTRICT,
    migration_version          TEXT NOT NULL
                               CHECK (btrim(migration_version) <> ''),
    pre_definition_key         TEXT NOT NULL,
    pre_definition_scope       JSONB NOT NULL
                               CHECK (
                                   jsonb_typeof(pre_definition_scope)
                                   = 'object'
                               ),
    pre_source_type            TEXT NOT NULL,
    pre_source_version         TEXT NOT NULL,
    pre_member_major_names     TEXT[] NOT NULL DEFAULT '{}',
    pre_member_majors          JSONB NOT NULL
                               CHECK (
                                   jsonb_typeof(pre_member_majors)
                                   = 'array'
                               ),
    post_definition_key        TEXT NOT NULL,
    post_definition_scope      JSONB NOT NULL
                               CHECK (
                                   jsonb_typeof(post_definition_scope)
                                   = 'object'
                               ),
    post_source_type           TEXT NOT NULL,
    post_source_version        TEXT NOT NULL,
    post_member_major_names    TEXT[] NOT NULL DEFAULT '{}',
    post_member_majors         JSONB NOT NULL
                               CHECK (
                                   jsonb_typeof(post_member_majors)
                                   = 'array'
                               ),
    recorded_at                TIMESTAMPTZ NOT NULL
                               DEFAULT clock_timestamp()
);

CREATE OR REPLACE FUNCTION
reject_major_class_resolution_migration_audit_mutation()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'major class migration audit is immutable';
END;
$$;

DROP TRIGGER IF EXISTS
    major_class_resolution_migration_audit_immutable
ON major_class_resolution_migration_audit;
CREATE TRIGGER major_class_resolution_migration_audit_immutable
BEFORE UPDATE OR DELETE ON major_class_resolution_migration_audit
FOR EACH ROW
EXECUTE FUNCTION
    reject_major_class_resolution_migration_audit_mutation();

CREATE TEMP TABLE _major_class_legacy_targets ON COMMIT DROP AS
SELECT resolution.resolution_id,
       resolution.definition_key AS pre_definition_key,
       resolution.definition_scope AS pre_definition_scope,
       resolution.source_type AS pre_source_type,
       resolution.source_version AS pre_source_version,
       resolution.member_major_names AS pre_member_major_names,
       resolution.member_majors AS pre_member_majors
FROM major_class_resolution resolution
WHERE resolution.source_type = 'LEGACY'
   OR (
       btrim(resolution.resolution_scope_key) <> ''
       AND resolution.definition_scope = '{}'::jsonb
   )
   OR (
       jsonb_array_length(resolution.member_majors) = 0
       AND cardinality(resolution.member_major_names) > 0
   );

DO $$
DECLARE
    target RECORD;
BEGIN
    FOR target IN
        SELECT resolution.resolution_scope_key
        FROM _major_class_legacy_targets legacy
        JOIN major_class_resolution resolution
          ON resolution.resolution_id = legacy.resolution_id
    LOOP
        PERFORM major_class_legacy_definition_scope(
            target.resolution_scope_key
        );
    END LOOP;
END;
$$;

ALTER TABLE major_class_resolution
    DISABLE TRIGGER major_class_resolution_immutable;
ALTER TABLE major_class_definition_dependency
    DISABLE TRIGGER major_class_definition_dependency_immutable;

UPDATE major_class_resolution resolution
SET definition_key = CASE
        WHEN resolution.source_type = 'LEGACY'
             OR (
                 btrim(resolution.resolution_scope_key) <> ''
                 AND resolution.definition_scope = '{}'::jsonb
             ) THEN
            major_class_legacy_definition_key(
                resolution.university_id,
                resolution.application_year,
                resolution.normalized_class_name,
                resolution.resolution_scope_key
            )
        ELSE resolution.definition_key
    END,
    definition_scope = CASE
        WHEN resolution.source_type = 'LEGACY'
             OR (
                 btrim(resolution.resolution_scope_key) <> ''
                 AND resolution.definition_scope = '{}'::jsonb
             ) THEN
            major_class_legacy_definition_scope(
                resolution.resolution_scope_key
            )
        ELSE resolution.definition_scope
    END,
    member_majors = CASE
        WHEN jsonb_array_length(resolution.member_majors) = 0
             AND cardinality(resolution.member_major_names) > 0 THEN
            major_class_legacy_member_majors(
                resolution.member_major_names
            )
        ELSE resolution.member_majors
    END,
    source_type = CASE
        WHEN resolution.source_type <> 'LEGACY' THEN
            resolution.source_type
        WHEN btrim(resolution.confirmed_by) <> '' THEN
            'MANUAL_CONFIRMATION'
        WHEN resolution.catalog_version IS NOT NULL
             AND resolution.standard_class_code IS NOT NULL THEN
            'NATIONAL_CATALOG'
        ELSE 'LEGACY'
    END,
    source_version = CASE
        WHEN btrim(resolution.source_version) <> '' THEN
            resolution.source_version
        WHEN btrim(resolution.confirmed_by) <> '' THEN
            'legacy-confirmation:' || resolution.evidence_sha256
        WHEN resolution.catalog_version IS NOT NULL
             AND resolution.standard_class_code IS NOT NULL THEN
            resolution.catalog_version
        ELSE 'legacy:' || resolution.evidence_sha256
    END
FROM _major_class_legacy_targets legacy
WHERE resolution.resolution_id = legacy.resolution_id;

UPDATE major_class_definition_dependency dependency
SET definition_key = resolution.definition_key,
    definition_scope = resolution.definition_scope,
    definition_scope_sha256 =
        major_class_legacy_definition_scope_sha256(
            resolution.resolution_scope_key
        ),
    member_major_names = resolution.member_major_names,
    member_set_sha256 =
        major_class_legacy_member_set_sha256(
            resolution.member_major_names
        ),
    dependency_payload = jsonb_set(
        dependency.dependency_payload,
        '{upstream}',
        COALESCE(
            dependency.dependency_payload -> 'upstream',
            '{}'::jsonb
        ) || jsonb_build_object(
            'definition_key', resolution.definition_key,
            'definition_scope', resolution.definition_scope,
            'definition_scope_sha256',
                major_class_legacy_definition_scope_sha256(
                    resolution.resolution_scope_key
                ),
            'member_major_names',
                to_jsonb(resolution.member_major_names),
            'member_set_sha256',
                major_class_legacy_member_set_sha256(
                    resolution.member_major_names
                ),
            'status', resolution.status,
            'source_type', resolution.source_type,
            'source_version', resolution.source_version
        ),
        TRUE
    )
FROM _major_class_legacy_targets legacy
JOIN major_class_resolution resolution
  ON resolution.resolution_id = legacy.resolution_id
WHERE dependency.resolution_id = legacy.resolution_id
  AND COALESCE(
      (dependency.dependency_payload ->> 'legacy_backfill')::BOOLEAN,
      FALSE
  )
  AND (
      legacy.pre_source_type = 'LEGACY'
      OR (
          btrim(resolution.resolution_scope_key) <> ''
          AND legacy.pre_definition_scope = '{}'::jsonb
      )
  );

ALTER TABLE major_class_resolution
    ENABLE TRIGGER major_class_resolution_immutable;
ALTER TABLE major_class_definition_dependency
    ENABLE TRIGGER major_class_definition_dependency_immutable;

INSERT INTO major_class_resolution_migration_audit (
    resolution_id, migration_version,
    pre_definition_key, pre_definition_scope,
    pre_source_type, pre_source_version,
    pre_member_major_names, pre_member_majors,
    post_definition_key, post_definition_scope,
    post_source_type, post_source_version,
    post_member_major_names, post_member_majors
)
SELECT legacy.resolution_id,
       'major-class-definition-backfill-v1',
       legacy.pre_definition_key,
       legacy.pre_definition_scope,
       legacy.pre_source_type,
       legacy.pre_source_version,
       legacy.pre_member_major_names,
       legacy.pre_member_majors,
       resolution.definition_key,
       resolution.definition_scope,
       resolution.source_type,
       resolution.source_version,
       resolution.member_major_names,
       resolution.member_majors
FROM _major_class_legacy_targets legacy
JOIN major_class_resolution resolution
  ON resolution.resolution_id = legacy.resolution_id
ON CONFLICT (resolution_id) DO NOTHING;

ALTER TABLE major_class_dependency_change_event
    DROP CONSTRAINT IF EXISTS
        major_class_dependency_change_event_change_kind_check;
ALTER TABLE major_class_dependency_change_event
    ADD CONSTRAINT
        major_class_dependency_change_event_change_kind_check
    CHECK (change_kind IN (
        'NATIONAL_CATALOG',
        'OFFICIAL_SNAPSHOT',
        'ADMISSION_PLAN',
        'COMPLETE_MEMBER_NOTE',
        'CATEGORY_DISPOSITION',
        'LEGACY_MIGRATION'
    ));

DO $$
DECLARE
    school RECORD;
    v_source_sha256 CHAR(64) := encode(
        sha256(
            convert_to(
                'major-class-definition-backfill-v1',
                'UTF8'
            )
        ),
        'hex'
    );
BEGIN
    FOR school IN
        SELECT resolution.university_id,
               resolution.application_year,
               ARRAY(
                   SELECT DISTINCT target_resolution.normalized_class_name
                   FROM _major_class_legacy_targets legacy
                   JOIN major_class_resolution target_resolution
                     ON target_resolution.resolution_id =
                        legacy.resolution_id
                   WHERE target_resolution.university_id =
                         resolution.university_id
                     AND target_resolution.application_year =
                         resolution.application_year
                   ORDER BY target_resolution.normalized_class_name
               ) AS class_names,
               ARRAY(
                   SELECT legacy.resolution_id::TEXT
                   FROM _major_class_legacy_targets legacy
                   JOIN major_class_resolution target_resolution
                     ON target_resolution.resolution_id =
                        legacy.resolution_id
                   WHERE target_resolution.university_id =
                         resolution.university_id
                     AND target_resolution.application_year =
                         resolution.application_year
                   ORDER BY legacy.resolution_id::TEXT
               ) AS resolution_ids
        FROM _major_class_legacy_targets legacy
        JOIN major_class_resolution resolution
          ON resolution.resolution_id = legacy.resolution_id
        GROUP BY resolution.university_id, resolution.application_year
        ORDER BY resolution.university_id, resolution.application_year
    LOOP
        PERFORM enqueue_major_class_dependency_change(
            school.university_id,
            school.application_year,
            'LEGACY_MIGRATION',
            'major-class-definition-backfill-v1',
            v_source_sha256,
            school.class_names,
            ARRAY[]::TEXT[],
            jsonb_build_object(
                'migration_version',
                    'major-class-definition-backfill-v1',
                'legacy_resolution_ids',
                    to_jsonb(school.resolution_ids)
            ),
            'LEGACY_MIGRATION:' || school.university_id::TEXT
                || ':' || school.application_year::TEXT
                || ':' || v_source_sha256
        );
    END LOOP;
END;
$$;

CREATE OR REPLACE FUNCTION
major_class_resolution_migration_verification_v1()
RETURNS TABLE (
    resolution_id UUID,
    issue TEXT
)
LANGUAGE sql
STABLE
AS $$
WITH tracked_resolutions AS (
    SELECT resolution.resolution_id
    FROM major_class_resolution resolution
    WHERE resolution.source_type = 'LEGACY'
       OR (
           btrim(resolution.resolution_scope_key) <> ''
           AND resolution.definition_scope = '{}'::jsonb
       )
       OR (
           jsonb_array_length(resolution.member_majors) = 0
           AND cardinality(resolution.member_major_names) > 0
       )
    UNION
    SELECT audit.resolution_id
    FROM major_class_resolution_migration_audit audit
),
checked AS (
    SELECT tracked.resolution_id,
           CASE
               WHEN audit.resolution_id IS NULL THEN
                   'LEGACY_RESOLUTION_NOT_AUDITED'
               WHEN resolution.resolution_id IS NULL THEN
                   'AUDITED_RESOLUTION_MISSING'
               WHEN resolution.definition_key
                        IS DISTINCT FROM audit.post_definition_key THEN
                   'DEFINITION_KEY_MISMATCH'
               WHEN resolution.definition_scope
                        IS DISTINCT FROM audit.post_definition_scope THEN
                   'DEFINITION_SCOPE_MISMATCH'
               WHEN resolution.source_type
                        IS DISTINCT FROM audit.post_source_type THEN
                   'SOURCE_TYPE_MISMATCH'
               WHEN resolution.source_version
                        IS DISTINCT FROM audit.post_source_version THEN
                   'SOURCE_VERSION_MISMATCH'
               WHEN resolution.member_major_names
                        IS DISTINCT FROM audit.post_member_major_names THEN
                   'MEMBER_NAMES_MISMATCH'
               WHEN resolution.member_majors
                        IS DISTINCT FROM audit.post_member_majors THEN
                   'MEMBER_MAJORS_MISMATCH'
               ELSE NULL
           END AS issue
    FROM tracked_resolutions tracked
    LEFT JOIN major_class_resolution resolution
      ON resolution.resolution_id = tracked.resolution_id
    LEFT JOIN major_class_resolution_migration_audit audit
      ON audit.resolution_id = tracked.resolution_id
)
SELECT checked.resolution_id, checked.issue
FROM checked
WHERE checked.issue IS NOT NULL
ORDER BY 1, 2;
$$;

DO $$
BEGIN
    IF EXISTS (
        SELECT 1
        FROM major_class_resolution_migration_verification_v1()
    ) THEN
        RAISE EXCEPTION
            'MAJOR_CLASS_LEGACY_MIGRATION_VERIFICATION_FAILED';
    END IF;
END;
$$;

COMMIT;
