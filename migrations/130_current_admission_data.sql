-- ADR-0097：招生数据只保留当前有效行，并按数据范围记录轻量修订元数据。

CREATE TABLE admission_data_revision (
    revision_id           TEXT PRIMARY KEY
                          CHECK (revision_id ~ '^adr_[0-9a-f]{24}$'),
    province              TEXT NOT NULL CHECK (btrim(province) <> ''),
    application_year      INTEGER NOT NULL CHECK (application_year > 0),
    category              TEXT NOT NULL CHECK (btrim(category) <> ''),
    batch                 TEXT NOT NULL CHECK (btrim(batch) <> ''),
    content_sha256        CHAR(64) NOT NULL
                          CHECK (content_sha256 ~ '^[0-9a-f]{64}$'),
    source_import_id      TEXT NOT NULL DEFAULT '',
    created_at            TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (
        province, application_year, category, batch, content_sha256
    )
);

CREATE TABLE admission_data_current_revision (
    province              TEXT NOT NULL CHECK (btrim(province) <> ''),
    application_year      INTEGER NOT NULL CHECK (application_year > 0),
    category              TEXT NOT NULL CHECK (btrim(category) <> ''),
    batch                 TEXT NOT NULL CHECK (btrim(batch) <> ''),
    revision_id           TEXT NOT NULL
                          REFERENCES admission_data_revision(revision_id),
    updated_at            TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (province, application_year, category, batch)
);

-- 迁移时以最近一份完整的已发布招生数据作为当前数据；之后不再保留快照。
CREATE TEMP TABLE migration_current_admission_release AS
SELECT candidate.release_id
FROM release candidate
WHERE candidate.status = 'PUBLISHED'
  AND candidate.revoked_at IS NULL
  AND EXISTS (
      SELECT 1
      FROM enrollment_plan plan
      WHERE plan.release_id = candidate.release_id
  )
  AND EXISTS (
      SELECT 1
      FROM score_rank_map score
      WHERE score.release_id = candidate.release_id
  )
ORDER BY (
             SELECT COUNT(*)
             FROM enrollment_plan plan_count
             WHERE plan_count.release_id = candidate.release_id
         ) DESC,
         candidate.published_at DESC NULLS LAST,
         candidate.created_at DESC,
         candidate.release_id DESC
LIMIT 1;

DELETE FROM enrollment_plan
WHERE EXISTS (SELECT 1 FROM migration_current_admission_release)
  AND release_id IS DISTINCT FROM (
      SELECT release_id FROM migration_current_admission_release
  );
DELETE FROM major_admission
WHERE EXISTS (SELECT 1 FROM migration_current_admission_release)
  AND release_id IS DISTINCT FROM (
      SELECT release_id FROM migration_current_admission_release
  );
DELETE FROM school_admission
WHERE EXISTS (SELECT 1 FROM migration_current_admission_release)
  AND release_id IS DISTINCT FROM (
      SELECT release_id FROM migration_current_admission_release
  );
DELETE FROM score_rank_map
WHERE EXISTS (SELECT 1 FROM migration_current_admission_release)
  AND release_id IS DISTINCT FROM (
      SELECT release_id FROM migration_current_admission_release
  );
DELETE FROM admission_group_lineage
WHERE EXISTS (SELECT 1 FROM migration_current_admission_release)
  AND release_id IS DISTINCT FROM (
      SELECT release_id FROM migration_current_admission_release
  );

ALTER TABLE admission_group_lineage
    DROP CONSTRAINT admission_group_lineage_pkey,
    DROP CONSTRAINT admission_group_lineage_release_id_fkey;
ALTER TABLE university
    DROP CONSTRAINT university_release_school_key;
ALTER TABLE major
    DROP CONSTRAINT major_release_identity_key;
ALTER TABLE enrollment_plan
    DROP CONSTRAINT enrollment_plan_release_identity_key;
ALTER TABLE major_admission
    DROP CONSTRAINT major_admission_release_identity_key;
ALTER TABLE school_admission
    DROP CONSTRAINT school_admission_release_identity_key;
ALTER TABLE score_rank_map
    DROP CONSTRAINT score_rank_map_release_identity_key;

DROP INDEX IF EXISTS idx_enrollment_plan_program_type_scope;
DROP INDEX IF EXISTS idx_enrollment_plan_release_scope;
DROP INDEX IF EXISTS idx_major_admission_release_scope;
DROP INDEX IF EXISTS idx_school_admission_release_scope;
DROP INDEX IF EXISTS idx_score_rank_map_release_scope;
DROP INDEX IF EXISTS idx_admission_group_lineage_method;
DROP INDEX IF EXISTS idx_admission_group_lineage_target;

ALTER TABLE university DROP COLUMN release_id;
ALTER TABLE major DROP COLUMN release_id;
ALTER TABLE enrollment_plan DROP COLUMN release_id;
ALTER TABLE major_admission DROP COLUMN release_id;
ALTER TABLE school_admission DROP COLUMN release_id;
ALTER TABLE score_rank_map DROP COLUMN release_id;
ALTER TABLE admission_group_lineage DROP COLUMN release_id;

ALTER TABLE university
    ADD CONSTRAINT university_school_id_key UNIQUE (school_id);
ALTER TABLE major
    ADD CONSTRAINT major_identity_key
        UNIQUE (university_id, major_group, major_code, major_name);
ALTER TABLE enrollment_plan
    ADD CONSTRAINT enrollment_plan_identity_key
        UNIQUE (
            province, university_code, major_group, major_code,
            category, batch, year
        );
ALTER TABLE major_admission
    ADD CONSTRAINT major_admission_identity_key
        UNIQUE (
            province, university_code, major_group, major_code,
            category, batch, year
        );
ALTER TABLE school_admission
    ADD CONSTRAINT school_admission_identity_key
        UNIQUE (
            province, university_code, major_group, category, batch, year
        );
ALTER TABLE score_rank_map
    ADD CONSTRAINT score_rank_map_identity_key
        UNIQUE (province, year, category, batch, score);
ALTER TABLE admission_group_lineage
    ADD PRIMARY KEY (
        target_year, target_category, target_batch,
        target_university_code, target_major_group, history_year
    );

CREATE INDEX idx_enrollment_plan_program_type_scope
    ON enrollment_plan(
        province, year, category, batch, plan_program_type
    );
CREATE INDEX idx_major_admission_scope
    ON major_admission(province, year, category, batch);
CREATE INDEX idx_school_admission_scope
    ON school_admission(province, year, category, batch);
CREATE INDEX idx_score_rank_map_scope
    ON score_rank_map(province, year, category, batch);
CREATE INDEX idx_admission_group_lineage_method
    ON admission_group_lineage(mapping_method, confidence DESC);
CREATE INDEX idx_admission_group_lineage_target
    ON admission_group_lineage(
        target_year, target_category, target_batch,
        target_university_code, target_major_group
    );

CREATE OR REPLACE FUNCTION admission_data_scope_content_sha256(
    p_province TEXT,
    p_application_year INTEGER,
    p_category TEXT,
    p_batch TEXT
) RETURNS CHAR(64)
LANGUAGE sql
STABLE
AS $$
WITH sections AS (
    SELECT
        'enrollment_plan'::TEXT AS section,
        COALESCE((
            SELECT jsonb_agg(
                jsonb_build_array(
                    plan.university_id, plan.university_code,
                    plan.university_name, plan.major_id,
                    plan.major_group, plan.major_code,
                    plan.major_name, plan.plan_count,
                    plan.subject_req, plan.duration, plan.tuition,
                    COALESCE(catalog.major_note, ''),
                    plan.plan_program_type
                )
                ORDER BY plan.university_id, plan.university_code,
                         plan.major_group NULLS FIRST,
                         plan.major_code NULLS FIRST,
                         plan.major_name, plan.plan_program_type
            )
            FROM enrollment_plan plan
            LEFT JOIN major catalog ON catalog.id = plan.major_id
            WHERE plan.province = p_province
              AND plan.year = p_application_year
              AND plan.category = p_category
              AND plan.batch = p_batch
        ), '[]'::jsonb) AS payload
    UNION ALL
    SELECT
        'major_admission'::TEXT,
        COALESCE((
            SELECT jsonb_agg(
                jsonb_build_array(
                    university_id, university_code, university_name,
                    major_id, major_group, major_code, major_name,
                    min_score, max_score, avg_score, min_rank,
                    admit_count, subject_req, major_note,
                    school_province, school_nature, is_985, is_211
                )
                ORDER BY university_id, university_code,
                         major_group, major_code, major_name,
                         min_score NULLS FIRST, min_rank NULLS FIRST
            )
            FROM major_admission
            WHERE province = p_province
              AND year = p_application_year
              AND category = p_category
              AND batch = p_batch
        ), '[]'::jsonb)
    UNION ALL
    SELECT
        'school_admission'::TEXT,
        COALESCE((
            SELECT jsonb_agg(
                jsonb_build_array(
                    university_id, university_code, university_name,
                    major_group, min_score, min_rank, control_score,
                    score_diff, subject_req, school_province,
                    school_nature, is_985, is_211
                )
                ORDER BY university_id, university_code,
                         major_group, min_score NULLS FIRST,
                         min_rank NULLS FIRST
            )
            FROM school_admission
            WHERE province = p_province
              AND year = p_application_year
              AND category = p_category
              AND batch = p_batch
        ), '[]'::jsonb)
    UNION ALL
    SELECT
        'score_rank_map'::TEXT,
        COALESCE((
            SELECT jsonb_agg(
                jsonb_build_array(
                    control_score, score, score_range, segment_count,
                    cumulative_count, rank_range
                )
                ORDER BY score DESC
            )
            FROM score_rank_map
            WHERE province = p_province
              AND year = p_application_year
              AND category = p_category
              AND batch = p_batch
        ), '[]'::jsonb)
    UNION ALL
    SELECT
        'admission_group_lineage'::TEXT,
        COALESCE((
            SELECT jsonb_agg(
                jsonb_build_array(
                    target_university_code, target_major_group,
                    history_year, history_university_code,
                    history_major_group, mapping_method, confidence,
                    target_primary_subject, history_primary_subject,
                    target_major_names, history_major_names,
                    matched_major_names, target_major_count,
                    history_major_count, matched_major_count,
                    mapping_version
                )
                ORDER BY target_university_code,
                         target_major_group, history_year
            )
            FROM admission_group_lineage
            WHERE target_year = p_application_year
              AND target_category = p_category
              AND target_batch = p_batch
        ), '[]'::jsonb)
)
SELECT encode(
    sha256(convert_to(
        jsonb_build_object(
            'schema', 'admission-data-revision-v1',
            'scope', jsonb_build_array(
                p_province, p_application_year, p_category, p_batch
            ),
            'sections', jsonb_object_agg(section, payload)
        )::text,
        'UTF8'
    )),
    'hex'
)
FROM sections;
$$;

CREATE OR REPLACE FUNCTION admission_data_revision_id(
    p_province TEXT,
    p_application_year INTEGER,
    p_category TEXT,
    p_batch TEXT,
    p_content_sha256 TEXT
) RETURNS TEXT
LANGUAGE sql
IMMUTABLE
AS $$
SELECT 'adr_' || substr(
    encode(
        sha256(convert_to(
            concat_ws(
                '|',
                p_province,
                p_application_year,
                p_category,
                p_batch,
                p_content_sha256
            ),
            'UTF8'
        )),
        'hex'
    ),
    1,
    24
);
$$;

CREATE OR REPLACE FUNCTION ensure_admission_data_revision(
    p_province TEXT,
    p_application_year INTEGER,
    p_category TEXT,
    p_batch TEXT,
    p_source_import_id TEXT DEFAULT ''
) RETURNS TEXT
LANGUAGE plpgsql
AS $$
DECLARE
    v_content_sha256 CHAR(64);
    v_revision_id TEXT;
BEGIN
    v_content_sha256 := admission_data_scope_content_sha256(
        p_province,
        p_application_year,
        p_category,
        p_batch
    );
    v_revision_id := admission_data_revision_id(
        p_province,
        p_application_year,
        p_category,
        p_batch,
        v_content_sha256
    );
    INSERT INTO admission_data_revision (
        revision_id, province, application_year, category, batch,
        content_sha256, source_import_id
    ) VALUES (
        v_revision_id, p_province, p_application_year,
        p_category, p_batch, v_content_sha256,
        COALESCE(p_source_import_id, '')
    )
    ON CONFLICT (
        province, application_year, category, batch, content_sha256
    ) DO NOTHING;

    SELECT revision_id
    INTO v_revision_id
    FROM admission_data_revision
    WHERE province = p_province
      AND application_year = p_application_year
      AND category = p_category
      AND batch = p_batch
      AND content_sha256 = v_content_sha256;

    INSERT INTO admission_data_current_revision (
        province, application_year, category, batch, revision_id
    ) VALUES (
        p_province, p_application_year, p_category, p_batch,
        v_revision_id
    )
    ON CONFLICT (province, application_year, category, batch)
    DO UPDATE SET
        revision_id = EXCLUDED.revision_id,
        updated_at = clock_timestamp()
    WHERE admission_data_current_revision.revision_id
          IS DISTINCT FROM EXCLUDED.revision_id;

    RETURN v_revision_id;
END;
$$;

CREATE OR REPLACE FUNCTION admission_data_revision_set_id(
    p_province TEXT,
    p_application_year INTEGER,
    p_category TEXT,
    p_batch TEXT
) RETURNS TEXT
LANGUAGE sql
STABLE
AS $$
WITH revisions AS (
    SELECT jsonb_agg(
        jsonb_build_array(application_year, revision_id)
        ORDER BY application_year
    ) AS revisions
    FROM admission_data_current_revision
    WHERE province = p_province
      AND category = p_category
      AND batch = p_batch
      AND application_year <= p_application_year
)
SELECT CASE
    WHEN revisions IS NULL THEN ''
    ELSE 'drs_' || substr(
        encode(
            sha256(convert_to(revisions::text, 'UTF8')),
            'hex'
        ),
        1,
        24
    )
END
FROM revisions;
$$;

DO $$
DECLARE
    scope RECORD;
BEGIN
    FOR scope IN
        SELECT DISTINCT province, year, category, batch
        FROM (
            SELECT province, year, category, batch
            FROM enrollment_plan
            UNION
            SELECT province, year, category, batch
            FROM major_admission
            UNION
            SELECT province, year, category, batch
            FROM school_admission
            UNION
            SELECT province, year, category, batch
            FROM score_rank_map
        ) scopes
        ORDER BY province, year, category, batch
    LOOP
        PERFORM ensure_admission_data_revision(
            scope.province,
            scope.year,
            scope.category,
            scope.batch,
            'MIGRATION-130'
        );
    END LOOP;
END;
$$;

DROP TABLE migration_current_admission_release;
