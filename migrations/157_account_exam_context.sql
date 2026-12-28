-- 账号级高考信息：年份与 3+1+2 选科；未设置时不得生成个性化推荐。

ALTER TABLE user_account
    ADD COLUMN application_year INTEGER,
    ADD COLUMN subjects TEXT[];

ALTER TABLE user_account
    DROP CONSTRAINT IF EXISTS user_account_exam_context_check;

ALTER TABLE user_account
    ADD CONSTRAINT user_account_exam_context_check
    CHECK (
        (
            application_year IS NULL
            AND subjects IS NULL
        )
        OR
        (
            application_year BETWEEN 2000 AND 2100
            AND subjects IS NOT NULL
            AND cardinality(subjects) = 3
            AND subjects[1] IN ('物理', '历史')
            AND subjects[2] IN ('化学', '生物', '政治', '地理')
            AND subjects[3] IN ('化学', '生物', '政治', '地理')
            AND subjects[2] <> subjects[3]
        )
    );

COMMENT ON COLUMN user_account.application_year IS
    '账号级高考年份；用于志愿推荐与招生章程问答，不随单次会话重复询问。';
COMMENT ON COLUMN user_account.subjects IS
    '账号级 3+1+2 选科组合：首选 + 两门不重复再选科目。';
