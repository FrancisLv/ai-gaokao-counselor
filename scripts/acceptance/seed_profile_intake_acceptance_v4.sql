-- 自然语言画像 v4 Prompt/Schema 隔离验收 release。

\set ON_ERROR_STOP on

BEGIN;

DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM release
        WHERE release_id = 'rel_profile_intake_acceptance_v4_20261206'
    ) THEN
        RAISE EXCEPTION 'v4 验收 release 已存在，不覆盖不可变验收身份';
    END IF;
END
$$;

INSERT INTO release (
    release_id, status, manifest, manifest_sha256
)
VALUES (
    'rel_profile_intake_acceptance_v4_20261206',
    'STAGING',
    '{"kind":"HISTORICAL_DEMO","historical_demo":{"placeholder":true}}'::jsonb,
    repeat('0', 64)
);

WITH inserted AS (
    INSERT INTO university (
        school_id, enrollment_code, name, short_name, province, city,
        type, nature, level, release_id
    )
    VALUES (
        'ACC401', 'ACC401', '画像验收测试大学', '验收测试',
        '湖南', '长沙', '普通本科', '公办', '本科',
        'rel_profile_intake_acceptance_v4_20261206'
    )
    RETURNING id
)
UPDATE release
SET manifest = jsonb_build_object(
        'kind', 'HISTORICAL_DEMO',
        'historical_demo', jsonb_build_object(
            'schema_version', 1,
            'province', '湖南',
            'application_year', 2025,
            'category', '物理类',
            'batch', '本科批',
            'history_years', jsonb_build_array(2022, 2023, 2024),
            'rank_population_scope', 'FULL_PROVINCE',
            'retrieval_as_of', '2025-06-30',
            'source_release_ids', jsonb_build_array('rel_legacy_v1'),
            'schools', jsonb_build_array(jsonb_build_object(
                'university_id', inserted.id,
                'name', '画像验收测试大学',
                'major_groups', jsonb_build_array('ACC41')
            ))
        )
    ),
    manifest_sha256 = encode(
        sha256(
            convert_to(
                jsonb_build_object(
                    'kind', 'HISTORICAL_DEMO',
                    'historical_demo', jsonb_build_object(
                        'schema_version', 1,
                        'province', '湖南',
                        'application_year', 2025,
                        'category', '物理类',
                        'batch', '本科批',
                        'history_years', jsonb_build_array(2022, 2023, 2024),
                        'rank_population_scope', 'FULL_PROVINCE',
                        'retrieval_as_of', '2025-06-30',
                        'source_release_ids', jsonb_build_array('rel_legacy_v1'),
                        'schools', jsonb_build_array(jsonb_build_object(
                            'university_id', inserted.id,
                            'name', '画像验收测试大学',
                            'major_groups', jsonb_build_array('ACC41')
                        ))
                    )
                )::text,
                'UTF8'
            )
        ),
        'hex'
    )
FROM inserted
WHERE release_id = 'rel_profile_intake_acceptance_v4_20261206';

INSERT INTO release_scope (
    release_id, province, application_year, category, batch
)
VALUES (
    'rel_profile_intake_acceptance_v4_20261206',
    '湖南', 2025, '物理类', '本科批'
);

INSERT INTO enrollment_plan (
    university_id, province, year, category, batch,
    university_code, university_name, major_group,
    major_code, major_name, plan_count, release_id
)
SELECT
    id, '湖南', 2025, '物理类', '本科批',
    'ACC401', '画像验收测试大学', 'ACC41',
    major_code, major_name, 10,
    'rel_profile_intake_acceptance_v4_20261206'
FROM university
CROSS JOIN (
    VALUES
        ('ACC4101', '计算机科学与技术'),
        ('ACC4102', '物理学')
) AS fixture(major_code, major_name)
WHERE release_id = 'rel_profile_intake_acceptance_v4_20261206'
  AND school_id = 'ACC401';

SELECT ensure_region_preset_catalog('rel_profile_intake_acceptance_v4_20261206');

COMMIT;
