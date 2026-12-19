-- ADR-0102：类别定义依赖、版本链、变更事件与投影自动重算。

CREATE TABLE major_class_definition_dependency (
    dependency_id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    resolution_id               UUID NOT NULL UNIQUE
                                REFERENCES major_class_resolution(
                                    resolution_id
                                ) ON DELETE RESTRICT,
    university_id               BIGINT NOT NULL
                                REFERENCES university(id),
    application_year            INTEGER NOT NULL
                                CHECK (application_year > 0),
    definition_key              TEXT NOT NULL
                                CHECK (btrim(definition_key) <> ''),
    normalized_class_name       TEXT NOT NULL
                                CHECK (btrim(normalized_class_name) <> ''),
    definition_scope            JSONB NOT NULL DEFAULT '{}'::jsonb
                                CHECK (jsonb_typeof(definition_scope) = 'object'),
    definition_scope_sha256     CHAR(64) NOT NULL
                                CHECK (
                                    definition_scope_sha256
                                    ~ '^[0-9a-f]{64}$'
                                ),
    catalog_version             TEXT NOT NULL DEFAULT '',
    catalog_content_sha256      TEXT NOT NULL DEFAULT ''
                                CHECK (
                                    catalog_content_sha256 = ''
                                    OR catalog_content_sha256
                                       ~ '^[0-9a-f]{64}$'
                                ),
    official_snapshot_ids       TEXT[] NOT NULL DEFAULT '{}',
    official_snapshot_sha256s   TEXT[] NOT NULL DEFAULT '{}',
    official_extraction_run_ids TEXT[] NOT NULL DEFAULT '{}',
    plan_revision_ids           TEXT[] NOT NULL DEFAULT '{}',
    plan_snapshot_sha256        CHAR(64) NOT NULL
                                CHECK (
                                    plan_snapshot_sha256
                                    ~ '^[0-9a-f]{64}$'
                                ),
    member_major_names          TEXT[] NOT NULL DEFAULT '{}',
    member_set_sha256           CHAR(64) NOT NULL
                                CHECK (
                                    member_set_sha256
                                    ~ '^[0-9a-f]{64}$'
                                ),
    evidence_sha256             CHAR(64) NOT NULL
                                CHECK (
                                    evidence_sha256 ~ '^[0-9a-f]{64}$'
                                ),
    upstream_dependency_sha256  CHAR(64) NOT NULL
                                CHECK (
                                    upstream_dependency_sha256
                                    ~ '^[0-9a-f]{64}$'
                                ),
    decision_sha256             TEXT NOT NULL DEFAULT ''
                                CHECK (
                                    decision_sha256 = ''
                                    OR decision_sha256
                                       ~ '^[0-9a-f]{64}$'
                                ),
    dependency_sha256           CHAR(64) NOT NULL
                                CHECK (
                                    dependency_sha256 ~ '^[0-9a-f]{64}$'
                                ),
    dependency_payload          JSONB NOT NULL
                                CHECK (jsonb_typeof(dependency_payload) = 'object'),
    created_at                  TIMESTAMPTZ NOT NULL
                                DEFAULT clock_timestamp()
);

CREATE INDEX idx_major_class_definition_dependency_scope
    ON major_class_definition_dependency(
        university_id, application_year, normalized_class_name,
        definition_key
    );

CREATE OR REPLACE FUNCTION reject_major_class_definition_dependency_mutation()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'major class definition dependencies are immutable';
END;
$$;

CREATE TRIGGER major_class_definition_dependency_immutable
BEFORE UPDATE OR DELETE ON major_class_definition_dependency
FOR EACH ROW
EXECUTE FUNCTION reject_major_class_definition_dependency_mutation();

CREATE TABLE major_class_resolution_recompute_job (
    job_id                     UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    university_id              BIGINT NOT NULL
                               REFERENCES university(id),
    application_year           INTEGER NOT NULL
                               CHECK (application_year > 0),
    status                     TEXT NOT NULL DEFAULT 'QUEUED'
                               CHECK (status IN (
                                   'QUEUED',
                                   'RUNNING',
                                   'SUCCEEDED',
                                   'FAILED'
                               )),
    generation                 BIGINT NOT NULL DEFAULT 1
                               CHECK (generation > 0),
    affected_class_names       TEXT[] NOT NULL DEFAULT '{}',
    affected_provinces         TEXT[] NOT NULL DEFAULT '{}',
    new_version_count          INTEGER NOT NULL DEFAULT 0
                               CHECK (new_version_count >= 0),
    requeued_rule_set_count    INTEGER NOT NULL DEFAULT 0
                               CHECK (requeued_rule_set_count >= 0),
    attempt_count              INTEGER NOT NULL DEFAULT 0
                               CHECK (attempt_count >= 0),
    last_event_kind            TEXT NOT NULL DEFAULT '',
    last_source_id             TEXT NOT NULL DEFAULT '',
    last_source_sha256         TEXT NOT NULL DEFAULT ''
                               CHECK (
                                   last_source_sha256 = ''
                                   OR last_source_sha256 ~ '^[0-9a-f]{64}$'
                               ),
    error_message              TEXT NOT NULL DEFAULT '',
    created_by                 TEXT NOT NULL DEFAULT 'major-class-dependency-watcher'
                               CHECK (btrim(created_by) <> ''),
    updated_by                 TEXT NOT NULL DEFAULT '',
    created_at                 TIMESTAMPTZ NOT NULL
                               DEFAULT clock_timestamp(),
    updated_at                 TIMESTAMPTZ NOT NULL
                               DEFAULT clock_timestamp(),
    started_at                 TIMESTAMPTZ,
    completed_at               TIMESTAMPTZ,
    UNIQUE (university_id, application_year),
    CHECK (
        (status IN ('QUEUED', 'RUNNING')
         AND completed_at IS NULL)
        OR
        (status IN ('SUCCEEDED', 'FAILED')
         AND completed_at IS NOT NULL)
    )
);

CREATE INDEX idx_major_class_resolution_recompute_job_queue
    ON major_class_resolution_recompute_job(
        status, updated_at, created_at
    );

CREATE TABLE major_class_dependency_change_event (
    event_id                   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    university_id              BIGINT NOT NULL
                               REFERENCES university(id),
    application_year           INTEGER NOT NULL
                               CHECK (application_year > 0),
    recompute_job_id           UUID NOT NULL
                               REFERENCES major_class_resolution_recompute_job(
                                   job_id
                               ),
    change_kind                TEXT NOT NULL
                               CHECK (change_kind IN (
                                   'NATIONAL_CATALOG',
                                   'OFFICIAL_SNAPSHOT',
                                   'ADMISSION_PLAN',
                                   'COMPLETE_MEMBER_NOTE',
                                   'CATEGORY_DISPOSITION'
                               )),
    source_id                  TEXT NOT NULL
                               CHECK (btrim(source_id) <> ''),
    source_sha256              TEXT NOT NULL DEFAULT ''
                               CHECK (
                                   source_sha256 = ''
                                   OR source_sha256 ~ '^[0-9a-f]{64}$'
                               ),
    affected_class_names       TEXT[] NOT NULL DEFAULT '{}',
    affected_provinces         TEXT[] NOT NULL DEFAULT '{}',
    requeued_rule_set_count    INTEGER NOT NULL DEFAULT 0
                               CHECK (requeued_rule_set_count >= 0),
    payload                    JSONB NOT NULL DEFAULT '{}'::jsonb
                               CHECK (jsonb_typeof(payload) = 'object'),
    idempotency_key            TEXT NOT NULL UNIQUE
                               CHECK (btrim(idempotency_key) <> ''),
    detected_at                TIMESTAMPTZ NOT NULL
                               DEFAULT clock_timestamp()
);

CREATE INDEX idx_major_class_dependency_change_event_scope
    ON major_class_dependency_change_event(
        university_id, application_year, detected_at DESC
    );

CREATE TABLE major_class_projection_version (
    projection_version_id      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    projection_sha256          CHAR(64) NOT NULL
                               CHECK (
                                   projection_sha256 ~ '^[0-9a-f]{64}$'
                               ),
    rule_set_id                UUID NOT NULL
                               REFERENCES charter_rule_set(rule_set_id)
                               ON DELETE CASCADE,
    template_id                TEXT NOT NULL
                               CHECK (btrim(template_id) <> ''),
    data_revision_id           TEXT NOT NULL
                               CHECK (btrim(data_revision_id) <> ''),
    application_year           INTEGER NOT NULL
                               CHECK (application_year > 0),
    province                   TEXT NOT NULL CHECK (btrim(province) <> ''),
    category                   TEXT NOT NULL CHECK (btrim(category) <> ''),
    batch                      TEXT NOT NULL CHECK (btrim(batch) <> ''),
    major_class_resolution_ids UUID[] NOT NULL DEFAULT '{}',
    major_class_dependency_sha256s TEXT[] NOT NULL DEFAULT '{}',
    plan_snapshot_sha256       TEXT NOT NULL DEFAULT ''
                               CHECK (
                                   plan_snapshot_sha256 = ''
                                   OR plan_snapshot_sha256
                                      ~ '^[0-9a-f]{64}$'
                               ),
    dependency_sha256          TEXT NOT NULL DEFAULT ''
                               CHECK (
                                   dependency_sha256 = ''
                                   OR dependency_sha256
                                      ~ '^[0-9a-f]{64}$'
                               ),
    matched_offers             JSONB NOT NULL DEFAULT '[]'::jsonb
                               CHECK (jsonb_typeof(matched_offers) = 'array'),
    unresolved_major_class_names TEXT[] NOT NULL DEFAULT '{}',
    major_class_diagnostics    JSONB NOT NULL DEFAULT '[]'::jsonb
                               CHECK (
                                   jsonb_typeof(major_class_diagnostics)
                                   = 'array'
                               ),
    binding_status             TEXT NOT NULL DEFAULT '',
    quality_status             TEXT NOT NULL DEFAULT '',
    blocking_reason            TEXT NOT NULL DEFAULT '',
    created_at                 TIMESTAMPTZ NOT NULL
                               DEFAULT clock_timestamp(),
    UNIQUE (
        rule_set_id, template_id, data_revision_id, application_year,
        province, category, batch, projection_sha256
    )
);

CREATE INDEX idx_major_class_projection_version_scope
    ON major_class_projection_version(
        rule_set_id, template_id, province, category, batch,
        created_at DESC
    );

CREATE INDEX idx_major_class_projection_version_resolutions
    ON major_class_projection_version
    USING GIN (major_class_resolution_ids);

CREATE OR REPLACE FUNCTION reject_major_class_projection_version_mutation()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'major class projection versions are immutable';
END;
$$;

CREATE TRIGGER major_class_projection_version_immutable
BEFORE UPDATE OR DELETE ON major_class_projection_version
FOR EACH ROW
EXECUTE FUNCTION reject_major_class_projection_version_mutation();

ALTER TABLE rule_template_plan_binding
    ADD COLUMN major_class_projection_version_id UUID
        REFERENCES major_class_projection_version(
            projection_version_id
        );

-- 旧分辨率的安全依赖回填：保留现有输入哈希，迁移后的首次真实变化会生成新版本。
INSERT INTO major_class_definition_dependency (
    resolution_id, university_id, application_year,
    definition_key, normalized_class_name,
    definition_scope, definition_scope_sha256,
    catalog_version, catalog_content_sha256,
    official_snapshot_ids, official_snapshot_sha256s,
    official_extraction_run_ids,
    plan_revision_ids, plan_snapshot_sha256,
    member_major_names, member_set_sha256,
    evidence_sha256, upstream_dependency_sha256,
    decision_sha256, dependency_sha256,
    dependency_payload
)
SELECT
    resolution.resolution_id,
    resolution.university_id,
    resolution.application_year,
    resolution.definition_key,
    resolution.normalized_class_name,
    resolution.definition_scope,
    encode(
        sha256(convert_to(resolution.definition_scope::text, 'UTF8')),
        'hex'
    ),
    COALESCE(resolution.catalog_version, ''),
    COALESCE(catalog.content_sha256::text, ''),
    CASE
        WHEN resolution.source_snapshot_id IS NULL
            THEN ARRAY[]::TEXT[]
        ELSE ARRAY[resolution.source_snapshot_id::text]
    END,
    CASE
        WHEN snapshot.content_sha256 IS NULL
            THEN ARRAY[]::TEXT[]
        ELSE ARRAY[snapshot.content_sha256::text]
    END,
    CASE
        WHEN resolution.source_extraction_run_id IS NULL
            THEN ARRAY[]::TEXT[]
        ELSE ARRAY[resolution.source_extraction_run_id::text]
    END,
    ARRAY[]::TEXT[],
    resolution.input_sha256,
    resolution.member_major_names,
    encode(
        sha256(
            convert_to(
                to_jsonb(resolution.member_major_names)::text,
                'UTF8'
            )
        ),
        'hex'
    ),
    resolution.evidence_sha256,
    resolution.input_sha256,
    CASE
        WHEN resolution.source_type = 'MANUAL_CONFIRMATION'
            THEN encode(
                sha256(
                    convert_to(
                        COALESCE(resolution.decision_note, ''),
                        'UTF8'
                    )
                ),
                'hex'
            )
        ELSE ''
    END,
    resolution.input_sha256,
    jsonb_build_object(
        'version', 'major-class-definition-dependency-v1',
        'legacy_backfill', TRUE,
        'upstream', jsonb_build_object(
            'version', 'major-class-definition-upstream-v1',
            'university_id', resolution.university_id,
            'definition_key', resolution.definition_key,
            'normalized_class_name',
                resolution.normalized_class_name,
            'status', resolution.status,
            'source_type', resolution.source_type,
            'source_version', resolution.source_version,
            'catalog_version',
                COALESCE(resolution.catalog_version, ''),
            'catalog_content_sha256',
                COALESCE(catalog.content_sha256::text, ''),
            'official_snapshot_ids', CASE
                WHEN resolution.source_snapshot_id IS NULL
                    THEN ARRAY[]::TEXT[]
                ELSE ARRAY[resolution.source_snapshot_id::text]
            END,
            'official_snapshot_sha256s', CASE
                WHEN snapshot.content_sha256 IS NULL
                    THEN ARRAY[]::TEXT[]
                ELSE ARRAY[snapshot.content_sha256::text]
            END,
            'official_extraction_run_ids', CASE
                WHEN resolution.source_extraction_run_id IS NULL
                    THEN ARRAY[]::TEXT[]
                ELSE ARRAY[
                    resolution.source_extraction_run_id::text
                ]
            END,
            'plan_revision_ids', ARRAY[]::TEXT[],
            'plan_snapshot_sha256', resolution.input_sha256,
            'definition_scope', resolution.definition_scope,
            'definition_scope_sha256', encode(
                sha256(
                    convert_to(
                        resolution.definition_scope::text,
                        'UTF8'
                    )
                ),
                'hex'
            ),
            'member_major_names',
                to_jsonb(resolution.member_major_names),
            'member_set_sha256', encode(
                sha256(
                    convert_to(
                        to_jsonb(
                            resolution.member_major_names
                        )::text,
                        'UTF8'
                    )
                ),
                'hex'
            ),
            'evidence_sha256', resolution.evidence_sha256
        ),
        'manual', CASE
            WHEN resolution.source_type = 'MANUAL_CONFIRMATION'
                THEN jsonb_build_object(
                    'decision_note',
                        COALESCE(resolution.decision_note, ''),
                    'status', resolution.status
                )
            ELSE '{}'::jsonb
        END
    )
FROM major_class_resolution resolution
LEFT JOIN major_catalog_version catalog
  ON catalog.catalog_version = resolution.catalog_version
LEFT JOIN school_major_directory_snapshot snapshot
  ON snapshot.snapshot_id = resolution.source_snapshot_id
ON CONFLICT (resolution_id) DO NOTHING;

CREATE OR REPLACE FUNCTION enqueue_major_class_dependency_change(
    p_university_id BIGINT,
    p_application_year INTEGER,
    p_change_kind TEXT,
    p_source_id TEXT,
    p_source_sha256 TEXT,
    p_class_names TEXT[],
    p_provinces TEXT[],
    p_payload JSONB,
    p_idempotency_key TEXT
)
RETURNS TABLE (
    event_id UUID,
    recompute_job_id UUID,
    requeued_rule_set_count INTEGER
)
LANGUAGE plpgsql
AS $$
DECLARE
    v_event_id UUID;
    v_existing_event UUID;
    v_job_id UUID;
    v_existing_job UUID;
    v_existing_requeued INTEGER;
    v_requeued INTEGER := 0;
    v_class_names TEXT[];
    v_provinces TEXT[];
    v_rule_set_ids UUID[];
    v_source_sha256 TEXT := COALESCE(p_source_sha256, '');
BEGIN
    IF btrim(COALESCE(p_idempotency_key, '')) = '' THEN
        RAISE EXCEPTION 'major class dependency idempotency key is required';
    END IF;
    PERFORM pg_advisory_xact_lock(hashtext(p_idempotency_key));

    SELECT event.event_id,
           event.recompute_job_id,
           event.requeued_rule_set_count
    INTO v_existing_event, v_existing_job, v_existing_requeued
    FROM major_class_dependency_change_event event
    WHERE event.idempotency_key = p_idempotency_key;
    IF v_existing_event IS NOT NULL THEN
        RETURN QUERY SELECT
            v_existing_event,
            v_existing_job,
            COALESCE(v_existing_requeued, 0);
        RETURN;
    END IF;

    SELECT COALESCE(
        array_agg(DISTINCT btrim(value) ORDER BY btrim(value)),
        ARRAY[]::TEXT[]
    )
    INTO v_class_names
    FROM unnest(COALESCE(p_class_names, ARRAY[]::TEXT[])) value
    WHERE btrim(value) <> '';

    SELECT COALESCE(
        array_agg(DISTINCT btrim(value) ORDER BY btrim(value)),
        ARRAY[]::TEXT[]
    )
    INTO v_provinces
    FROM unnest(COALESCE(p_provinces, ARRAY[]::TEXT[])) value
    WHERE btrim(value) <> '';

    SELECT COALESCE(
        array_agg(DISTINCT rule_set.rule_set_id),
        ARRAY[]::UUID[]
    )
    INTO v_rule_set_ids
    FROM rule_template template
    JOIN rule_extraction_candidate candidate
      ON candidate.rule_template_id = template.template_id
    JOIN charter_rule_set_candidate member
      ON member.candidate_id = candidate.candidate_id
    JOIN charter_rule_set rule_set
      ON rule_set.rule_set_id = member.rule_set_id
    WHERE template.university_id = p_university_id
      AND template.application_year = p_application_year
      AND (
          cardinality(v_class_names) = 0
          OR template.source_major_names && v_class_names
          OR template.major_selectors && v_class_names
      );

    IF cardinality(v_provinces) = 0
       AND cardinality(v_rule_set_ids) > 0 THEN
        SELECT COALESCE(
            array_agg(DISTINCT province ORDER BY province),
            ARRAY[]::TEXT[]
        )
        INTO v_provinces
        FROM (
            SELECT binding.province::TEXT AS province
            FROM rule_template_plan_binding binding
            WHERE binding.rule_set_id = ANY(v_rule_set_ids)
            UNION
            SELECT unnest(rule_set.selected_provinces)
            FROM charter_rule_set rule_set
            WHERE rule_set.rule_set_id = ANY(v_rule_set_ids)
        ) scoped
        WHERE btrim(province) <> '';
    END IF;

    INSERT INTO major_class_resolution_recompute_job (
        university_id, application_year, status, generation,
        affected_class_names, affected_provinces,
        last_event_kind, last_source_id, last_source_sha256,
        created_by, updated_by, created_at, updated_at
    )
    VALUES (
        p_university_id, p_application_year, 'QUEUED', 1,
        v_class_names, v_provinces,
        p_change_kind, p_source_id, v_source_sha256,
        'major-class-dependency-watcher',
        'major-class-dependency-watcher',
        clock_timestamp(), clock_timestamp()
    )
    ON CONFLICT (university_id, application_year) DO UPDATE SET
        status = 'QUEUED',
        generation =
            major_class_resolution_recompute_job.generation + 1,
        affected_class_names = ARRAY(
            SELECT DISTINCT value
            FROM unnest(
                major_class_resolution_recompute_job
                    .affected_class_names
                || EXCLUDED.affected_class_names
            ) value
            WHERE btrim(value) <> ''
            ORDER BY value
        ),
        affected_provinces = ARRAY(
            SELECT DISTINCT value
            FROM unnest(
                major_class_resolution_recompute_job.affected_provinces
                || EXCLUDED.affected_provinces
            ) value
            WHERE btrim(value) <> ''
            ORDER BY value
        ),
        new_version_count = 0,
        requeued_rule_set_count = 0,
        attempt_count = 0,
        last_event_kind = EXCLUDED.last_event_kind,
        last_source_id = EXCLUDED.last_source_id,
        last_source_sha256 = EXCLUDED.last_source_sha256,
        error_message = '',
        started_at = NULL,
        completed_at = NULL,
        updated_at = clock_timestamp()
    RETURNING job_id
    INTO v_job_id;

    IF cardinality(v_rule_set_ids) > 0 THEN
        INSERT INTO charter_rule_projection_job (rule_set_id)
        SELECT unnest(v_rule_set_ids)
        ON CONFLICT (rule_set_id) DO UPDATE SET
            status = 'QUEUED',
            attempt_count = 0,
            result_json = '{}'::jsonb,
            error_message = '',
            started_at = NULL,
            completed_at = NULL,
            deadline_at = NULL,
            created_at = clock_timestamp(),
            lease_owner = '',
            lease_expires_at = NULL,
            heartbeat_at = NULL,
            lease_epoch =
                charter_rule_projection_job.lease_epoch + 1;

        UPDATE charter_rule_set
        SET status = 'PROJECTING',
            error_message = '',
            updated_at = clock_timestamp()
        WHERE rule_set_id = ANY(v_rule_set_ids)
          AND status IN ('PUBLISHED', 'REVIEW_READY');

        UPDATE rule_province_activation activation
        SET status = 'SUSPENDED',
            activated_at = NULL,
            activated_by = NULL,
            suspended_at = clock_timestamp(),
            activation_reason = 'MAJOR_CLASS_DEPENDENCY_CHANGED',
            updated_at = clock_timestamp()
        WHERE activation.status = 'ACTIVE'
          AND activation.application_year = p_application_year
          AND (
              cardinality(v_provinces) = 0
              OR activation.province = ANY(v_provinces)
          )
          AND EXISTS (
              SELECT 1
              FROM release_charter_rule_set release_member
              WHERE release_member.release_id =
                    activation.release_id
                AND release_member.rule_set_id = ANY(v_rule_set_ids)
          );
        v_requeued := cardinality(v_rule_set_ids);
    END IF;

    INSERT INTO major_class_dependency_change_event (
        university_id, application_year, recompute_job_id,
        change_kind, source_id, source_sha256,
        affected_class_names, affected_provinces,
        requeued_rule_set_count, payload, idempotency_key
    )
    VALUES (
        p_university_id, p_application_year, v_job_id,
        p_change_kind, p_source_id, v_source_sha256,
        v_class_names, v_provinces, v_requeued,
        COALESCE(p_payload, '{}'::jsonb), p_idempotency_key
    )
    RETURNING major_class_dependency_change_event.event_id
    INTO v_event_id;

    UPDATE major_class_resolution_recompute_job
    SET requeued_rule_set_count = GREATEST(
            major_class_resolution_recompute_job
                .requeued_rule_set_count,
            v_requeued
        ),
        updated_at = clock_timestamp()
    WHERE job_id = v_job_id;

    RETURN QUERY SELECT v_event_id, v_job_id, v_requeued;
END;
$$;

CREATE OR REPLACE FUNCTION record_major_class_admission_revision_change()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
DECLARE
    school RECORD;
    v_class_names TEXT[];
    v_content_sha256 TEXT;
    v_contains_member_notes BOOLEAN;
    v_change_kind TEXT;
BEGIN
    IF TG_OP <> 'UPDATE'
       OR OLD.revision_id IS NOT DISTINCT FROM NEW.revision_id THEN
        RETURN NEW;
    END IF;

    SELECT content_sha256::text
    INTO v_content_sha256
    FROM admission_data_revision
    WHERE revision_id = NEW.revision_id;

    FOR school IN
        SELECT DISTINCT
               template.university_id,
               template.application_year
        FROM rule_template template
        JOIN rule_extraction_candidate candidate
          ON candidate.rule_template_id = template.template_id
        JOIN charter_rule_set_candidate member
          ON member.candidate_id = candidate.candidate_id
        JOIN rule_template_plan_binding binding
          ON binding.rule_set_id = member.rule_set_id
         AND binding.template_id = template.template_id
        WHERE binding.province = NEW.province
          AND binding.application_year = NEW.application_year
          AND binding.category = NEW.category
          AND binding.batch = NEW.batch
          AND EXISTS (
              SELECT 1
              FROM unnest(
                  template.source_major_names
                  || template.major_selectors
              ) value
              WHERE btrim(value) LIKE '%类'
          )
    LOOP
        SELECT COALESCE(
            array_agg(DISTINCT normalized_name ORDER BY normalized_name),
            ARRAY[]::TEXT[]
        )
        INTO v_class_names
        FROM (
            SELECT CASE
                       WHEN right(btrim(value), 2) = '专业'
                           THEN left(
                               btrim(value),
                               char_length(btrim(value)) - 2
                           )
                       ELSE btrim(value)
                   END AS normalized_name
            FROM rule_template template
            JOIN rule_extraction_candidate candidate
              ON candidate.rule_template_id = template.template_id
            JOIN charter_rule_set_candidate member
              ON member.candidate_id = candidate.candidate_id
            JOIN rule_template_plan_binding binding
              ON binding.rule_set_id = member.rule_set_id
             AND binding.template_id = template.template_id
            CROSS JOIN LATERAL unnest(
                template.source_major_names
                || template.major_selectors
            ) value
            WHERE template.university_id = school.university_id
              AND template.application_year =
                  school.application_year
              AND binding.province = NEW.province
              AND binding.application_year = NEW.application_year
              AND binding.category = NEW.category
              AND binding.batch = NEW.batch
              AND btrim(value) <> ''
        ) names
        WHERE normalized_name LIKE '%类';

        IF cardinality(v_class_names) = 0 THEN
            CONTINUE;
        END IF;

        SELECT EXISTS (
            SELECT 1
            FROM enrollment_plan plan
            LEFT JOIN major catalog ON catalog.id = plan.major_id
            WHERE plan.university_id = school.university_id
              AND plan.province = NEW.province
              AND plan.year = NEW.application_year
              AND plan.category = NEW.category
              AND plan.batch = NEW.batch
              AND btrim(COALESCE(catalog.major_note, '')) <> ''
        )
        INTO v_contains_member_notes;
        v_change_kind := CASE
            WHEN v_contains_member_notes THEN 'COMPLETE_MEMBER_NOTE'
            ELSE 'ADMISSION_PLAN'
        END;

        PERFORM enqueue_major_class_dependency_change(
            school.university_id,
            school.application_year,
            v_change_kind,
            NEW.revision_id,
            COALESCE(v_content_sha256, ''),
            v_class_names,
            ARRAY[NEW.province],
            jsonb_build_object(
                'province', NEW.province,
                'category', NEW.category,
                'batch', NEW.batch,
                'previous_revision_id', OLD.revision_id,
                'revision_id', NEW.revision_id,
                'content_sha256', COALESCE(v_content_sha256, ''),
                'contains_member_notes', v_contains_member_notes
            ),
            'ADMISSION_PLAN:' || NEW.revision_id || ':'
                || school.university_id::text || ':'
                || school.application_year::text
        );
    END LOOP;
    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_major_class_admission_revision_change
AFTER UPDATE OF revision_id ON admission_data_current_revision
FOR EACH ROW
WHEN (OLD.revision_id IS DISTINCT FROM NEW.revision_id)
EXECUTE FUNCTION record_major_class_admission_revision_change();

COMMENT ON TABLE major_class_definition_dependency IS
    '每个不可变类别解析版本对应的完整依赖与版本链身份。';
COMMENT ON TABLE major_class_resolution_recompute_job IS
    '学校年度类别定义按需重算任务；合并变更并记录新版本与重排队数量。';
COMMENT ON TABLE major_class_dependency_change_event IS
    '国家目录、官方快照、招生计划/成员备注与类别处置触发的依赖变化事件。';
COMMENT ON TABLE major_class_projection_version IS
    '按规则集、模板、数据修订、年度、省份、科类、批次和投影哈希固定类别解析版本与成员展开结果的不可变省份投影记录。';
