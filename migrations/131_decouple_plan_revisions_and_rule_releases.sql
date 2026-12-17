-- ADR-0097：规则投影按规则集版本和数据修订构建，不再绑定招生数据 release。

CREATE OR REPLACE FUNCTION admission_data_province_revision_set_id(
    p_province TEXT,
    p_application_year INTEGER
) RETURNS TEXT
LANGUAGE sql
STABLE
AS $$
WITH revisions AS (
    SELECT jsonb_agg(
        jsonb_build_array(application_year, category, batch, revision_id)
        ORDER BY application_year, category, batch
    ) AS value
    FROM admission_data_current_revision
    WHERE province = p_province
      AND application_year <= p_application_year
)
SELECT CASE
    WHEN value IS NULL THEN ''
    ELSE 'drs_' || substr(
        encode(
            sha256(convert_to(value::text, 'UTF8')),
            'hex'
        ),
        1,
        24
    )
END
FROM revisions;
$$;

-- release 只保存规则集版本的引用，不再拥有招生数据。
CREATE TABLE release_charter_rule_set (
    release_id   TEXT NOT NULL
                 REFERENCES release(release_id) ON DELETE CASCADE,
    rule_set_id  UUID NOT NULL
                 REFERENCES charter_rule_set(rule_set_id) ON DELETE RESTRICT,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (release_id, rule_set_id)
);

INSERT INTO release_charter_rule_set (release_id, rule_set_id)
SELECT DISTINCT batch.release_id, rule_set.rule_set_id
FROM charter_rule_set rule_set
JOIN rule_extraction_batch batch
  ON batch.batch_id = rule_set.batch_id
WHERE rule_set.status = 'PUBLISHED'
  AND btrim(batch.release_id) <> ''
ON CONFLICT DO NOTHING;

-- 抽取批次和抽取审核计划不再由 charter-import release 拥有。
ALTER TABLE rule_extraction_batch
    DROP CONSTRAINT IF EXISTS rule_extraction_batch_release_id_fkey;
ALTER TABLE rule_extraction_batch
    DROP COLUMN release_id;

ALTER TABLE rule_review_plan
    DROP CONSTRAINT IF EXISTS rule_review_plan_release_id_fkey;
ALTER TABLE rule_review_plan
    DROP COLUMN release_id;

-- 模板计划绑定归属于明确的规则集版本和招生数据修订。
ALTER TABLE rule_template_plan_binding
    ADD COLUMN rule_set_id UUID,
    ADD COLUMN data_revision_id TEXT;

UPDATE rule_template_plan_binding binding
SET rule_set_id = (
    SELECT rule_set.rule_set_id
    FROM charter_rule_set rule_set
    JOIN rule_extraction_candidate candidate
      ON candidate.batch_id = rule_set.batch_id
    WHERE candidate.rule_template_id = binding.template_id
    ORDER BY rule_set.approved_at DESC, rule_set.rule_set_id DESC
    LIMIT 1
);

UPDATE rule_template_plan_binding binding
SET data_revision_id = revision.revision_id
FROM admission_data_current_revision revision
WHERE revision.province = binding.province
  AND revision.application_year = binding.application_year
  AND revision.category = binding.category
  AND revision.batch = binding.batch;

DELETE FROM rule_template_plan_binding
WHERE rule_set_id IS NULL OR data_revision_id IS NULL;

ALTER TABLE rule_template_plan_binding
    ALTER COLUMN rule_set_id SET NOT NULL,
    ALTER COLUMN data_revision_id SET NOT NULL,
    ADD CONSTRAINT rule_template_plan_binding_rule_set_fkey
        FOREIGN KEY (rule_set_id)
        REFERENCES charter_rule_set(rule_set_id)
        ON DELETE CASCADE,
    ADD CONSTRAINT rule_template_plan_binding_data_revision_fkey
        FOREIGN KEY (data_revision_id)
        REFERENCES admission_data_revision(revision_id),
    DROP CONSTRAINT rule_template_plan_binding_release_id_fkey,
    DROP CONSTRAINT rule_template_plan_binding_template_id_release_id_province__key;

DROP INDEX IF EXISTS idx_rule_template_binding_quality;
DROP INDEX IF EXISTS idx_rule_template_plan_binding_release;

ALTER TABLE rule_template_plan_binding
    DROP COLUMN release_id,
    ADD CONSTRAINT rule_template_plan_binding_identity_key
        UNIQUE (
            template_id, rule_set_id, data_revision_id,
            province, application_year, category, batch
        );

CREATE INDEX idx_rule_template_binding_quality
    ON rule_template_plan_binding(
        rule_set_id, data_revision_id, province,
        application_year, quality_status
    );
CREATE INDEX idx_rule_template_plan_binding_scope
    ON rule_template_plan_binding(
        data_revision_id, province, category, batch
    );

-- 映射异常是招生数据范围的产物，不归属于单个 release。
ALTER TABLE rule_binding_exception_cluster
    ADD COLUMN data_revision_id TEXT;

UPDATE rule_binding_exception_cluster cluster
SET data_revision_id = revision.revision_id
FROM admission_data_current_revision revision
WHERE revision.province = cluster.province
  AND revision.application_year = cluster.application_year
  AND revision.category = cluster.category
  AND revision.batch = cluster.batch;

DELETE FROM rule_binding_exception_cluster
WHERE data_revision_id IS NULL;

ALTER TABLE rule_binding_exception_cluster
    ALTER COLUMN data_revision_id SET NOT NULL,
    ADD CONSTRAINT rule_binding_exception_cluster_revision_fkey
        FOREIGN KEY (data_revision_id)
        REFERENCES admission_data_revision(revision_id),
    DROP CONSTRAINT rule_binding_exception_cluster_release_id_fkey;

DROP INDEX IF EXISTS idx_rule_binding_exception_scope;

ALTER TABLE rule_binding_exception_cluster
    DROP COLUMN release_id;

CREATE INDEX idx_rule_binding_exception_scope
    ON rule_binding_exception_cluster(
        data_revision_id, province, application_year,
        category, batch, kind, status
    );

-- 抽样记录通过 binding 直接关联到规则集版本和数据修订。
ALTER TABLE rule_binding_sample
    ADD COLUMN rule_set_id UUID,
    ADD COLUMN data_revision_id TEXT;

UPDATE rule_binding_sample sample
SET rule_set_id = binding.rule_set_id,
    data_revision_id = binding.data_revision_id
FROM rule_template_plan_binding binding
WHERE binding.binding_id = sample.binding_id;

DELETE FROM rule_binding_sample
WHERE rule_set_id IS NULL OR data_revision_id IS NULL;

ALTER TABLE rule_binding_sample
    ALTER COLUMN rule_set_id SET NOT NULL,
    ALTER COLUMN data_revision_id SET NOT NULL,
    ADD CONSTRAINT rule_binding_sample_rule_set_fkey
        FOREIGN KEY (rule_set_id)
        REFERENCES charter_rule_set(rule_set_id)
        ON DELETE CASCADE,
    ADD CONSTRAINT rule_binding_sample_data_revision_fkey
        FOREIGN KEY (data_revision_id)
        REFERENCES admission_data_revision(revision_id),
    DROP CONSTRAINT rule_binding_sample_release_id_fkey;

DROP INDEX IF EXISTS idx_rule_binding_sample_release;

ALTER TABLE rule_binding_sample
    DROP COLUMN release_id;

CREATE INDEX idx_rule_binding_sample_scope
    ON rule_binding_sample(
        rule_set_id, data_revision_id, province,
        application_year, status, created_at
    );

-- 人工排除在发布时绑定具体规则集版本和招生数据修订。
ALTER TABLE rule_manual_exclusion
    ADD COLUMN rule_set_id UUID,
    ADD COLUMN data_revision_id TEXT;

UPDATE rule_manual_exclusion exclusion
SET rule_set_id = (
        SELECT rule_set.rule_set_id
        FROM rule_source_unit_exception_resolution resolution
        JOIN rule_extraction_candidate candidate
          ON candidate.batch_id = resolution.batch_id
        JOIN charter_rule_set_candidate member
          ON member.candidate_id = candidate.candidate_id
        JOIN charter_rule_set rule_set
          ON rule_set.rule_set_id = member.rule_set_id
        WHERE resolution.resolution_id =
              exclusion.source_resolution_id
        ORDER BY rule_set.approved_at DESC, rule_set.rule_set_id DESC
        LIMIT 1
    ),
    data_revision_id = revision.revision_id
FROM admission_data_current_revision revision
WHERE revision.province = exclusion.province
  AND revision.application_year = exclusion.application_year
  AND revision.category = exclusion.category
  AND revision.batch = exclusion.batch;

DELETE FROM rule_manual_exclusion
WHERE rule_set_id IS NULL OR data_revision_id IS NULL;

ALTER TABLE rule_manual_exclusion
    ALTER COLUMN rule_set_id SET NOT NULL,
    ALTER COLUMN data_revision_id SET NOT NULL,
    ADD CONSTRAINT rule_manual_exclusion_rule_set_fkey
        FOREIGN KEY (rule_set_id)
        REFERENCES charter_rule_set(rule_set_id)
        ON DELETE CASCADE,
    ADD CONSTRAINT rule_manual_exclusion_data_revision_fkey
        FOREIGN KEY (data_revision_id)
        REFERENCES admission_data_revision(revision_id),
    DROP CONSTRAINT rule_manual_exclusion_release_id_fkey,
    DROP CONSTRAINT rule_manual_exclusion_release_id_province_application_year__key;

DROP INDEX IF EXISTS idx_rule_manual_exclusion_release_scope;

ALTER TABLE rule_manual_exclusion
    DROP COLUMN release_id,
    ADD CONSTRAINT rule_manual_exclusion_identity_key
        UNIQUE (
            rule_set_id, data_revision_id, province,
            application_year, category, batch,
            major_group, major_code
        );

CREATE INDEX idx_rule_manual_exclusion_scope
    ON rule_manual_exclusion(
        rule_set_id, data_revision_id, university_id,
        province, application_year, category, batch
    );

-- 资格风险提醒绑定按规则集版本和招生数据修订确定。
ALTER TABLE eligibility_advisory_binding
    DISABLE TRIGGER trg_eligibility_advisory_binding_immutable;

ALTER TABLE eligibility_advisory_binding
    ADD COLUMN data_revision_id TEXT;

UPDATE eligibility_advisory_binding binding
SET data_revision_id = revision.revision_id
FROM admission_data_current_revision revision
WHERE revision.province = binding.province
  AND revision.application_year = binding.application_year
  AND revision.category = binding.category
  AND revision.batch = binding.batch;

DELETE FROM eligibility_advisory_binding
WHERE data_revision_id IS NULL;

ALTER TABLE eligibility_advisory_binding
    ALTER COLUMN data_revision_id SET NOT NULL,
    ADD CONSTRAINT eligibility_advisory_binding_revision_fkey
        FOREIGN KEY (data_revision_id)
        REFERENCES admission_data_revision(revision_id),
    DROP CONSTRAINT eligibility_advisory_binding_release_id_fkey,
    DROP CONSTRAINT eligibility_advisory_binding_release_id_province_applicatio_key;

DROP INDEX IF EXISTS idx_eligibility_advisory_binding_release;

ALTER TABLE eligibility_advisory_binding
    DROP COLUMN release_id,
    ADD CONSTRAINT eligibility_advisory_binding_identity_key
        UNIQUE (
            rule_set_id, data_revision_id, province,
            application_year, category, batch,
            major_group, major_code, advisory_id
        );

CREATE INDEX idx_eligibility_advisory_binding_scope
    ON eligibility_advisory_binding(
        rule_set_id, data_revision_id, province,
        application_year, category, batch,
        major_group, major_code
    );

ALTER TABLE eligibility_advisory_binding
    ENABLE TRIGGER trg_eligibility_advisory_binding_immutable;

-- 省份激活仍属于运行规则 release，但必须同时记录所依赖的数据修订集合。
ALTER TABLE rule_province_activation
    ADD COLUMN data_revision_set_id TEXT NOT NULL DEFAULT '';

UPDATE rule_province_activation
SET data_revision_set_id =
        admission_data_province_revision_set_id(
            province,
            application_year
        );

-- run 与冻结结果显式保存实际读取的数据修订集合。
ALTER TABLE run
    ADD COLUMN data_revision_set_id TEXT NOT NULL DEFAULT '';
ALTER TABLE run_result
    ADD COLUMN data_revision_set_id TEXT NOT NULL DEFAULT '';
ALTER TABLE run_evidence_package
    ADD COLUMN data_revision_set_id TEXT NOT NULL DEFAULT '';

ALTER TABLE run
    DROP CONSTRAINT IF EXISTS run_state_check;
ALTER TABLE run
    ADD CONSTRAINT run_state_check
    CHECK (state IN (
        'QUEUED',
        'RUNNING',
        'WAITING_HITL',
        'EXPIRED',
        'STALE',
        'SUCCEEDED',
        'FAILED',
        'CANCELLED'
    ));

-- 数据修订变化后的行为：旧投影失效，激活暂停，并排队重新投影。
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
    v_previous_revision_id TEXT;
    v_content_sha256 CHAR(64);
    v_revision_id TEXT;
BEGIN
    SELECT revision_id
    INTO v_previous_revision_id
    FROM admission_data_current_revision
    WHERE province = p_province
      AND application_year = p_application_year
      AND category = p_category
      AND batch = p_batch;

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

    IF v_previous_revision_id IS NOT NULL
       AND v_previous_revision_id <> v_revision_id THEN
        UPDATE rule_template_plan_binding
        SET quality_status = 'STALE',
            blocking_reason = 'ADMISSION_DATA_REVISION_CHANGED'
        WHERE province = p_province
          AND application_year = p_application_year
          AND category = p_category
          AND batch = p_batch
          AND quality_status <> 'STALE';

        INSERT INTO charter_rule_projection_job (rule_set_id)
        SELECT DISTINCT rule_set_id
        FROM rule_template_plan_binding
        WHERE province = p_province
          AND application_year = p_application_year
          AND category = p_category
          AND batch = p_batch
        ON CONFLICT (rule_set_id) DO UPDATE SET
            status = 'QUEUED',
            attempt_count = 0,
            result_json = '{}'::jsonb,
            error_message = '',
            started_at = NULL,
            completed_at = NULL,
            lease_owner = '',
            lease_epoch = charter_rule_projection_job.lease_epoch + 1,
            lease_expires_at = NULL,
            heartbeat_at = NULL;

        UPDATE charter_rule_set
        SET status = 'PROJECTING',
            error_message = '',
            updated_at = clock_timestamp()
        WHERE rule_set_id IN (
            SELECT DISTINCT binding.rule_set_id
            FROM rule_template_plan_binding binding
            WHERE binding.province = p_province
              AND binding.application_year = p_application_year
              AND binding.category = p_category
              AND binding.batch = p_batch
              AND binding.quality_status = 'STALE'
        )
          AND status = 'PUBLISHED';

        UPDATE rule_province_activation activation
        SET status = 'SUSPENDED',
            activated_at = NULL,
            suspended_at = clock_timestamp(),
            activation_reason = 'ADMISSION_DATA_REVISION_CHANGED',
            updated_at = clock_timestamp()
        WHERE activation.province = p_province
          AND activation.application_year >= p_application_year
          AND activation.status = 'ACTIVE'
          AND activation.data_revision_set_id IS DISTINCT FROM
              admission_data_province_revision_set_id(
                  activation.province,
                  activation.application_year
              );

        WITH affected AS (
            UPDATE run r
            SET state = 'STALE',
                stage = 'DATA_REVISION_STALE',
                terminal_reason = 'ADMISSION_DATA_REVISION_CHANGED',
                state_version = r.state_version + 1,
                lease_owner = NULL,
                lease_expires_at = NULL,
                active_execution_started_at = NULL,
                updated_at = clock_timestamp()
            WHERE r.state IN ('QUEUED', 'RUNNING', 'WAITING_HITL')
              AND EXISTS (
                  SELECT 1
                  FROM profile_revision profile
                  WHERE profile.profile_version = COALESCE(
                            r.confirmed_profile_version,
                            r.working_profile_version
                        )
                    AND profile.fields->'province'->>'value' =
                        p_province
                    AND (profile.fields->'application_year'->>'value')::int =
                        p_application_year
              )
              AND r.data_revision_set_id IS DISTINCT FROM
                  admission_data_province_revision_set_id(
                      p_province,
                      p_application_year
                  )
            RETURNING r.run_id, r.state_version
        )
        INSERT INTO run_event (
            run_id, event_seq, event_type, stage, state_version,
            payload_version, payload
        )
        SELECT affected.run_id,
               COALESCE((
                   SELECT MAX(event.event_seq)
                   FROM run_event event
                   WHERE event.run_id = affected.run_id
               ), 0) + 1,
               'STATE_CHANGED',
               'DATA_REVISION_STALE',
               affected.state_version,
               1,
               jsonb_build_object(
                   'to_state', 'STALE',
                   'reason', 'ADMISSION_DATA_REVISION_CHANGED'
               )
        FROM affected;

        INSERT INTO run_result_state_event (
            result_version, status, reason
        )
        SELECT result.result_version, 'STALE',
               'ADMISSION_DATA_REVISION_CHANGED'
        FROM run_result result
        JOIN run r ON r.run_id = result.run_id
        WHERE r.state = 'STALE'
          AND r.terminal_reason = 'ADMISSION_DATA_REVISION_CHANGED'
          AND COALESCE((
              SELECT latest.status
              FROM run_result_state_event latest
              WHERE latest.result_version = result.result_version
              ORDER BY latest.event_id DESC
              LIMIT 1
          ), 'ACTIVE') <> 'STALE';
    END IF;

    RETURN v_revision_id;
END;
$$;
