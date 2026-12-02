-- 回填 2025 年招生计划中仍使用旧校名的院校主键。
-- 新校名均已在 university 主表中存在；仅当旧名行缺少 university_id 时更新。

WITH renamed_university(name, current_name) AS (
    VALUES
        ('华北科技学院', '应急管理大学'),
        ('大连理工大学城市学院', '大连工程学院'),
        ('淮阴工学院', '淮安大学'),
        ('滨州医学院', '山东医药大学'),
        ('绍兴文理学院', '绍兴大学'),
        ('重庆三峡学院', '重庆三峡科技大学')
)
UPDATE enrollment_plan AS plan
SET university_id = university.id
FROM renamed_university
JOIN university
  ON university.name = renamed_university.current_name
WHERE plan.university_id IS NULL
  AND plan.province = '湖南'
  AND plan.year = 2025
  AND plan.university_name = renamed_university.name;
