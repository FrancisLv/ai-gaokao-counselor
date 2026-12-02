-- 支持一条资格规则绑定多个具体招生计划专业，并记录独立遗漏审计结果。

CREATE OR REPLACE FUNCTION eligibility_scope_major_codes(scope JSONB)
RETURNS TEXT[]
LANGUAGE SQL
IMMUTABLE
PARALLEL SAFE
AS $$
    SELECT COALESCE(
        array_agg(DISTINCT code ORDER BY code),
        ARRAY[]::TEXT[]
    )
    FROM (
        SELECT btrim(scope ->> 'major_code') AS code
        WHERE COALESCE(btrim(scope ->> 'major_code'), '') <> ''
        UNION ALL
        SELECT btrim(value)
        FROM jsonb_array_elements_text(
            CASE
                WHEN jsonb_typeof(scope -> 'major_codes') = 'array'
                    THEN scope -> 'major_codes'
                ELSE '[]'::JSONB
            END
        ) AS value
        WHERE btrim(value) <> ''
    ) codes;
$$;

CREATE OR REPLACE FUNCTION eligibility_scope_is_valid(scope JSONB)
RETURNS BOOLEAN
LANGUAGE SQL
IMMUTABLE
PARALLEL SAFE
AS $$
    SELECT
        jsonb_typeof(scope) = 'object'
        AND (scope - ARRAY[
            'province',
            'application_year',
            'category',
            'batch',
            'university_id',
            'major_group',
            'major_code',
            'major_codes'
        ]) = '{}'::jsonb
        AND (
            NOT scope ? 'province'
            OR (
                jsonb_typeof(scope -> 'province') = 'string'
                AND btrim(scope ->> 'province') <> ''
            )
        )
        AND (
            NOT scope ? 'application_year'
            OR (
                jsonb_typeof(scope -> 'application_year') = 'number'
                AND (scope ->> 'application_year') ~ '^[1-9][0-9]*$'
            )
        )
        AND (
            NOT scope ? 'category'
            OR (
                jsonb_typeof(scope -> 'category') = 'string'
                AND btrim(scope ->> 'category') <> ''
            )
        )
        AND (
            NOT scope ? 'batch'
            OR (
                jsonb_typeof(scope -> 'batch') = 'string'
                AND btrim(scope ->> 'batch') <> ''
            )
        )
        AND (
            NOT scope ? 'university_id'
            OR (
                jsonb_typeof(scope -> 'university_id') = 'number'
                AND (scope ->> 'university_id') ~ '^[1-9][0-9]*$'
            )
        )
        AND (
            NOT scope ? 'major_group'
            OR (
                jsonb_typeof(scope -> 'major_group') = 'string'
                AND btrim(scope ->> 'major_group') <> ''
            )
        )
        AND (
            NOT scope ? 'major_code'
            OR (
                jsonb_typeof(scope -> 'major_code') = 'string'
                AND btrim(scope ->> 'major_code') <> ''
            )
        )
        AND (
            NOT scope ? 'major_codes'
            OR (
                jsonb_typeof(scope -> 'major_codes') = 'array'
                AND jsonb_array_length(scope -> 'major_codes') BETWEEN 1 AND 64
                AND NOT EXISTS (
                    SELECT 1
                    FROM jsonb_array_elements(scope -> 'major_codes') AS code
                    WHERE jsonb_typeof(code) <> 'string'
                       OR btrim(code #>> '{}') = ''
                )
                AND jsonb_array_length(scope -> 'major_codes')
                    = (
                        SELECT count(DISTINCT btrim(code #>> '{}'))
                        FROM jsonb_array_elements(scope -> 'major_codes') AS code
                    )
            )
        )
        AND NOT (scope ? 'major_code' AND scope ? 'major_codes');
$$;

CREATE OR REPLACE FUNCTION eligibility_scope_key(scope JSONB)
RETURNS TEXT
LANGUAGE SQL
IMMUTABLE
PARALLEL SAFE
AS $$
    SELECT jsonb_build_array(
        COALESCE(scope ->> 'province', ''),
        COALESCE(scope ->> 'application_year', ''),
        COALESCE(scope ->> 'category', ''),
        COALESCE(scope ->> 'batch', ''),
        COALESCE(scope ->> 'university_id', ''),
        COALESCE(scope ->> 'major_group', ''),
        COALESCE(scope ->> 'major_code', ''),
        eligibility_scope_major_codes(scope)::text
    )::text;
$$;

CREATE OR REPLACE FUNCTION eligibility_scope_overlaps(left_scope JSONB, right_scope JSONB)
RETURNS BOOLEAN
LANGUAGE SQL
IMMUTABLE
PARALLEL SAFE
AS $$
    SELECT NOT (
        (
            COALESCE(left_scope ->> 'province', '') <> ''
            AND COALESCE(right_scope ->> 'province', '') <> ''
            AND left_scope ->> 'province' <> right_scope ->> 'province'
        )
        OR (
            COALESCE(left_scope ->> 'application_year', '') <> ''
            AND COALESCE(right_scope ->> 'application_year', '') <> ''
            AND left_scope ->> 'application_year' <> right_scope ->> 'application_year'
        )
        OR (
            COALESCE(left_scope ->> 'category', '') <> ''
            AND COALESCE(right_scope ->> 'category', '') <> ''
            AND left_scope ->> 'category' <> right_scope ->> 'category'
        )
        OR (
            COALESCE(left_scope ->> 'batch', '') <> ''
            AND COALESCE(right_scope ->> 'batch', '') <> ''
            AND left_scope ->> 'batch' <> right_scope ->> 'batch'
        )
        OR (
            COALESCE(left_scope ->> 'university_id', '') <> ''
            AND COALESCE(right_scope ->> 'university_id', '') <> ''
            AND left_scope ->> 'university_id' <> right_scope ->> 'university_id'
        )
        OR (
            COALESCE(left_scope ->> 'major_group', '') <> ''
            AND COALESCE(right_scope ->> 'major_group', '') <> ''
            AND left_scope ->> 'major_group' <> right_scope ->> 'major_group'
        )
        OR (
            cardinality(eligibility_scope_major_codes(left_scope)) > 0
            AND cardinality(eligibility_scope_major_codes(right_scope)) > 0
            AND NOT (
                eligibility_scope_major_codes(left_scope)
                && eligibility_scope_major_codes(right_scope)
            )
        )
    );
$$;

CREATE OR REPLACE FUNCTION eligibility_scope_covers(container_scope JSONB, target_scope JSONB)
RETURNS BOOLEAN
LANGUAGE SQL
IMMUTABLE
PARALLEL SAFE
AS $$
    SELECT
        (COALESCE(container_scope ->> 'province', '') = '' OR container_scope ->> 'province' = target_scope ->> 'province')
        AND (COALESCE(container_scope ->> 'application_year', '') = '' OR container_scope ->> 'application_year' = target_scope ->> 'application_year')
        AND (COALESCE(container_scope ->> 'category', '') = '' OR container_scope ->> 'category' = target_scope ->> 'category')
        AND (COALESCE(container_scope ->> 'batch', '') = '' OR container_scope ->> 'batch' = target_scope ->> 'batch')
        AND (COALESCE(container_scope ->> 'university_id', '') = '' OR container_scope ->> 'university_id' = target_scope ->> 'university_id')
        AND (COALESCE(container_scope ->> 'major_group', '') = '' OR container_scope ->> 'major_group' = target_scope ->> 'major_group')
        AND (
            cardinality(eligibility_scope_major_codes(container_scope)) = 0
            OR (
                cardinality(eligibility_scope_major_codes(target_scope)) > 0
                AND eligibility_scope_major_codes(target_scope)
                    <@ eligibility_scope_major_codes(container_scope)
            )
        );
$$;

CREATE TABLE IF NOT EXISTS rule_extraction_omission_audit (
    audit_id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    batch_id                 UUID NOT NULL
                             REFERENCES rule_extraction_batch(batch_id)
                             ON DELETE CASCADE,
    chunk_id                 TEXT NOT NULL CHECK (btrim(chunk_id) <> ''),
    source_sha256            CHAR(64) NOT NULL
                             CHECK (source_sha256 ~ '^[0-9a-f]{64}$'),
    status                   TEXT NOT NULL
                             CHECK (status IN (
                                 'COMPLETE',
                                 'INCOMPLETE',
                                 'UNKNOWN'
                             )),
    findings                 JSONB NOT NULL DEFAULT '[]'::JSONB
                             CHECK (jsonb_typeof(findings) = 'array'),
    model_id                 TEXT NOT NULL CHECK (btrim(model_id) <> ''),
    prompt_template_key      TEXT NOT NULL CHECK (btrim(prompt_template_key) <> ''),
    prompt_template_version  TEXT NOT NULL CHECK (btrim(prompt_template_version) <> ''),
    response_schema_key      TEXT NOT NULL CHECK (btrim(response_schema_key) <> ''),
    response_schema_version  TEXT NOT NULL CHECK (btrim(response_schema_version) <> ''),
    review_note              TEXT NOT NULL DEFAULT '',
    created_at               TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (batch_id, chunk_id)
);

CREATE INDEX IF NOT EXISTS idx_rule_extraction_omission_audit_batch_status
    ON rule_extraction_omission_audit(batch_id, status);
