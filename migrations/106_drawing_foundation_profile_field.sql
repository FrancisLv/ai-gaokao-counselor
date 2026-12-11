-- 受控的“绘画基础”资格事实；仅表示考生自述，不冒充学校认证。

INSERT INTO eligibility_profile_field_template (
    field_key, value_type, allowed_values, description
) VALUES (
    'aptitude.drawing_foundation',
    'STRING',
    ARRAY['CONFIRMED', 'NOT_CONFIRMED']::TEXT[],
    '是否具备章程要求的基础绘画能力（考生自述）'
)
ON CONFLICT (field_key) DO NOTHING;

INSERT INTO eligibility_profile_field (
    release_id, field_key, value_type, allowed_values, description
)
SELECT
    release.release_id,
    template.field_key,
    template.value_type,
    template.allowed_values,
    template.description
FROM release
JOIN eligibility_profile_field_template template
  ON template.field_key = 'aptitude.drawing_foundation'
WHERE release.status = 'STAGING'
ON CONFLICT (release_id, field_key) DO NOTHING;
