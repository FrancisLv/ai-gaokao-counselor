-- release_id 是结构化快照的版本维度；同一招生计划/录取记录必须允许
-- 存在于多个不可变 release 中，不能再被不带 release_id 的旧唯一键阻止复制。

ALTER TABLE enrollment_plan
    DROP CONSTRAINT IF EXISTS enrollment_plan_university_code_major_group_major_code_cate_key;

ALTER TABLE major_admission
    DROP CONSTRAINT IF EXISTS major_admission_university_code_major_group_major_code_cate_key;

ALTER TABLE school_admission
    DROP CONSTRAINT IF EXISTS school_admission_university_code_major_group_category_batch_key;

COMMENT ON CONSTRAINT enrollment_plan_release_identity_key
    ON enrollment_plan IS
    '招生计划身份按 release 隔离；同一计划允许出现在多个不可变 release 中';

COMMENT ON CONSTRAINT major_admission_release_identity_key
    ON major_admission IS
    '专业录取身份按 release 隔离；同一历史记录允许出现在多个 release 中';

COMMENT ON CONSTRAINT school_admission_release_identity_key
    ON school_admission IS
    '院校专业组录取身份按 release 隔离；同一历史记录允许出现在多个 release 中';
