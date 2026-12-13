ALTER TABLE llm_provider_attempt
    ADD COLUMN error_detail TEXT NOT NULL DEFAULT '';

COMMENT ON COLUMN llm_provider_attempt.error_detail IS
    'Sanitized underlying provider transport error for operational diagnosis.';
