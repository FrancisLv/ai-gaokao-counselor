-- Policy-scoped health advisories derive their major scope from reviewed policy clauses.

ALTER TABLE eligibility_advisory
    DROP CONSTRAINT eligibility_advisory_scope_basis_check,
    DROP CONSTRAINT eligibility_advisory_check,
    ADD CONSTRAINT eligibility_advisory_scope_basis_check
        CHECK (scope_basis IN (
            'ALL_MAJORS_EXPLICIT',
            'NAMED_MAJORS',
            'POLICY_SCOPED'
        )),
    ADD CONSTRAINT eligibility_advisory_scope_major_names_check
        CHECK (
            (scope_basis = 'NAMED_MAJORS' AND cardinality(major_names) > 0)
            OR
            (
                scope_basis IN (
                    'ALL_MAJORS_EXPLICIT',
                    'POLICY_SCOPED'
                )
                AND cardinality(major_names) = 0
            )
        );

COMMENT ON COLUMN eligibility_advisory.scope_basis IS
    'POLICY_SCOPED advisories require approved shared-policy clause references and do not bind plan majors.';
