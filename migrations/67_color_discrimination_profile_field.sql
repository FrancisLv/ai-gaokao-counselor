-- 增加“颜色识别障碍”受控体检事实，避免把它错误映射为色盲或色弱。

INSERT INTO eligibility_profile_field_template (
    field_key, value_type, allowed_values, description
) VALUES (
    'physical_exam.color_discrimination',
    'STRING',
    ARRAY['NORMAL', 'IMPAIRED']::TEXT[],
    '是否能准确识别用于导线、按键、信号灯和显示器等的多种颜色'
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
  ON template.field_key = 'physical_exam.color_discrimination'
WHERE release.status = 'STAGING'
ON CONFLICT (release_id, field_key) DO NOTHING;
