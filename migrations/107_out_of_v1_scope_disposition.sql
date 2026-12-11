ALTER TABLE rule_source_unit_disposition
    DROP CONSTRAINT rule_source_unit_disposition_disposition_check;
ALTER TABLE rule_source_unit_disposition
    ADD CONSTRAINT rule_source_unit_disposition_disposition_check
    CHECK (disposition IN (
        'RULE',
        'ADVISORY',
        'NOT_RELEVANT',
        'OUT_OF_V1_SCOPE',
        'UNSUPPORTED',
        'NO_RULE_EXPLAINED',
        'MANUAL_EXCLUSION'
    ));

ALTER TABLE rule_source_unit_disposition_revision
    DROP CONSTRAINT rule_source_unit_disposition_revision_disposition_check;
ALTER TABLE rule_source_unit_disposition_revision
    ADD CONSTRAINT rule_source_unit_disposition_revision_disposition_check
    CHECK (disposition IN (
        'RULE',
        'ADVISORY',
        'NOT_RELEVANT',
        'OUT_OF_V1_SCOPE',
        'UNSUPPORTED',
        'NO_RULE_EXPLAINED',
        'MANUAL_EXCLUSION'
    ));

ALTER TABLE rule_extraction_coverage
    ADD COLUMN out_of_v1_scope_units INTEGER NOT NULL DEFAULT 0
        CHECK (out_of_v1_scope_units >= 0);
ALTER TABLE rule_extraction_coverage
    DROP CONSTRAINT rule_extraction_coverage_check3;
ALTER TABLE rule_extraction_coverage
    ADD CONSTRAINT rule_extraction_coverage_check3
    CHECK (
        rule_units + advisory_units + not_relevant_units +
        out_of_v1_scope_units + unsupported_units +
        no_rule_explained_units + manual_exclusion_units =
        disposed_units
    );
