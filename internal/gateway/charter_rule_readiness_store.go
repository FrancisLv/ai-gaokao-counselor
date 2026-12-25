package gateway

import (
	"context"
	"errors"
	"fmt"
	"strings"

	"github.com/jackc/pgx/v5"
)

type charterReadinessQuerier interface {
	Query(context.Context, string, ...any) (pgx.Rows, error)
	QueryRow(context.Context, string, ...any) pgx.Row
}

type charterRuleReadinessOptions struct {
	ApprovalRequested bool
	SelectedProvinces []string
}

func (p *PostgresAdmin) loadCharterRuleReadiness(
	ctx context.Context,
	batchID string,
	docID string,
	options charterRuleReadinessOptions,
) (charterRuleReadinessFacts, error) {
	return loadCharterRuleReadiness(
		ctx,
		p.pool,
		batchID,
		docID,
		options,
	)
}

func loadCharterRuleReadiness(
	ctx context.Context,
	querier charterReadinessQuerier,
	batchID string,
	docID string,
	options charterRuleReadinessOptions,
) (charterRuleReadinessFacts, error) {
	revisionID, err := charterRevisionIDFromDocID(docID)
	if err != nil {
		return charterRuleReadinessFacts{}, ErrAdminConflict
	}
	var facts charterRuleReadinessFacts
	facts.RevisionID = revisionID
	facts.ApprovalRequested = options.ApprovalRequested
	facts.SelectedProvinces = normalizedRuleSetProvinces(
		options.SelectedProvinces,
	)
	var batchExtractionVersion string
	if err := querier.QueryRow(ctx, `
		SELECT batch.extraction_contract_version,
		       batch.source_snapshot_sha256,
		       batch.prompt_template_key, batch.prompt_template_version,
		       batch.response_schema_key, batch.response_schema_version,
		       COALESCE(policy.extraction_version, '')
		FROM rule_extraction_batch batch
		LEFT JOIN charter_rule_extraction_rollout_policy policy
		  ON policy.policy_version = batch.rollout_policy_version
		WHERE batch.batch_id = $1::uuid`,
		batchID,
	).Scan(
		&facts.ContractVersion,
		&facts.SourceSnapshotSHA256,
		&facts.PromptKey,
		&facts.PromptVersion,
		&facts.SchemaKey,
		&facts.SchemaVersion,
		&batchExtractionVersion,
	); errors.Is(err, pgx.ErrNoRows) {
		return charterRuleReadinessFacts{}, ErrAdminNotFound
	} else if err != nil {
		return charterRuleReadinessFacts{}, err
	}

	var currentRevisionID string
	if err := querier.QueryRow(ctx, `
		SELECT COALESCE(identity.current_revision_id::text, '')
		FROM charter_revision revision
		JOIN charter_identity identity
		  ON identity.charter_id = revision.charter_id
		WHERE revision.revision_id = $1::uuid`,
		revisionID,
	).Scan(&currentRevisionID); errors.Is(err, pgx.ErrNoRows) {
		return charterRuleReadinessFacts{}, ErrAdminNotFound
	} else if err != nil {
		return charterRuleReadinessFacts{}, err
	}
	facts.CurrentRevision = currentRevisionID == revisionID
	if facts.ContractVersion == "SOURCE_UNIT_COVERAGE_V1" {
		if batchExtractionVersion != "" {
			facts.ExtractionVersion = batchExtractionVersion
		} else {
			facts.ExtractionVersion = sourceUnitExtractionVersion
		}
	} else {
		facts.ExtractionVersion = "legacy-v1"
	}

	units, coverage, err := loadCharterRuleReviewSourceUnits(
		ctx,
		querier,
		batchID,
		docID,
	)
	if err != nil {
		return charterRuleReadinessFacts{}, err
	}
	facts.Units = units
	facts.Coverage = coverage
	facts.Advisories, err = loadCharterEligibilityAdvisories(
		ctx,
		querier,
		batchID,
		docID,
	)
	if err != nil {
		return charterRuleReadinessFacts{}, err
	}
	facts.GlobalHealthPrerequisites, err =
		loadCharterGlobalHealthPrerequisites(
			ctx,
			querier,
			batchID,
			docID,
		)
	if err != nil {
		return charterRuleReadinessFacts{}, err
	}
	if err := querier.QueryRow(ctx, `
		SELECT count(*)::int
		FROM eligibility_advisory_resolution_case
		WHERE batch_id = $1::uuid
		  AND doc_id = $2
		  AND status <> 'RESOLVED'`,
		batchID,
		docID,
	).Scan(&facts.OpenResolutionCases); err != nil {
		return charterRuleReadinessFacts{}, err
	}
	if err := querier.QueryRow(ctx, `
		SELECT active
		FROM charter_publication_suspension
		WHERE batch_id = $1::uuid AND doc_id = $2`,
		batchID,
		docID,
	).Scan(&facts.PublicationSuspended); err != nil &&
		!errors.Is(err, pgx.ErrNoRows) {
		return charterRuleReadinessFacts{}, err
	}
	facts.ParseQuality, err = loadCharterParseQuality(
		ctx,
		querier,
		revisionID,
	)
	if errors.Is(err, ErrAdminNotFound) {
		facts.ParseQuality = CharterParseQuality{
			Status:      "LEGACY_UNAVAILABLE",
			Diagnostics: []CharterParseDiagnostic{},
		}
	} else if err != nil {
		return charterRuleReadinessFacts{}, err
	}

	candidates, err := loadCharterRuleReadinessCandidates(
		ctx,
		querier,
		batchID,
		docID,
	)
	if err != nil {
		return charterRuleReadinessFacts{}, err
	}
	facts.Candidates = candidates
	persistedEvidence, err := loadCharterRuleReviewEvidence(
		ctx,
		querier,
		batchID,
		docID,
	)
	if err != nil {
		return charterRuleReadinessFacts{}, err
	}
	assessment := assessCharterRuleEvidence(
		units,
		candidates,
		persistedEvidence,
	)
	facts.EvidenceBlockers = assessment.Blockers
	facts.EvidenceSetSHA256 = assessment.EvidenceSetSHA256

	err = querier.QueryRow(ctx, `
		SELECT status
		FROM rule_extraction_document_review
		WHERE batch_id = $1::uuid AND doc_id = $2`,
		batchID,
		docID,
	).Scan(&facts.ReviewStatus)
	if errors.Is(err, pgx.ErrNoRows) {
		facts.ReviewStatus = "IN_REVIEW"
	} else if err != nil {
		return charterRuleReadinessFacts{}, err
	}

	var attestation charterReviewAttestation
	err = querier.QueryRow(ctx, `
		SELECT attestation_id::text, revision_id::text,
		       source_snapshot_sha256, unit_snapshot_sha256,
		       coverage_ledger_sha256, evidence_set_sha256,
		       review_snapshot_sha256
		FROM rule_extraction_review_attestation
		WHERE batch_id = $1::uuid AND doc_id = $2
		ORDER BY attested_at DESC, attestation_id DESC
		LIMIT 1`,
		batchID,
		docID,
	).Scan(
		&attestation.AttestationID,
		&attestation.RevisionID,
		&attestation.SourceSnapshotSHA256,
		&attestation.UnitSnapshotSHA256,
		&attestation.CoverageLedgerSHA256,
		&attestation.EvidenceSetSHA256,
		&attestation.ReviewSnapshotSHA256,
	)
	if err == nil {
		facts.ReviewAttestation = &attestation
	} else if !errors.Is(err, pgx.ErrNoRows) {
		return charterRuleReadinessFacts{}, err
	}

	jobRows, err := querier.Query(ctx, `
		SELECT job.job_id::text, job.status,
		       ARRAY(
		           SELECT unit.unit_id
		           FROM rule_reextraction_job_unit unit
		           WHERE unit.job_id = job.job_id
		           ORDER BY unit.original_ordinal
		       ) AS requested_unit_ids
		FROM rule_reextraction_job job
		JOIN rule_extraction_feedback feedback
		  ON feedback.feedback_id = job.feedback_id
		WHERE feedback.batch_id = $1::uuid
		  AND feedback.doc_id = $2
		ORDER BY job.created_at, job.job_id`,
		batchID,
		docID,
	)
	if err != nil {
		return charterRuleReadinessFacts{}, err
	}
	facts.Jobs = []RuleReextractionJob{}
	for jobRows.Next() {
		var job RuleReextractionJob
		if err := jobRows.Scan(
			&job.JobID,
			&job.Status,
			&job.RequestedUnitIDs,
		); err != nil {
			jobRows.Close()
			return charterRuleReadinessFacts{}, err
		}
		facts.Jobs = append(facts.Jobs, job)
	}
	if err := jobRows.Err(); err != nil {
		jobRows.Close()
		return charterRuleReadinessFacts{}, err
	}
	jobRows.Close()

	provinceRows, err := querier.Query(ctx, `
		SELECT DISTINCT plan.province
		FROM charter_revision revision
		JOIN enrollment_plan plan
		  ON plan.university_id = revision.university_id
		 AND plan.year = revision.application_year
		WHERE revision.revision_id = $1::uuid
		ORDER BY plan.province`,
		revisionID,
	)
	if err != nil {
		return charterRuleReadinessFacts{}, err
	}
	facts.AvailableProvinces = []string{}
	for provinceRows.Next() {
		var province string
		if err := provinceRows.Scan(&province); err != nil {
			provinceRows.Close()
			return charterRuleReadinessFacts{}, err
		}
		facts.AvailableProvinces = append(
			facts.AvailableProvinces,
			province,
		)
	}
	if err := provinceRows.Err(); err != nil {
		provinceRows.Close()
		return charterRuleReadinessFacts{}, err
	}
	provinceRows.Close()

	bindingProvinces := options.SelectedProvinces
	if len(bindingProvinces) == 0 {
		bindingProvinces = facts.AvailableProvinces
	}
	if len(bindingProvinces) > 0 {
		advisoryBindingBlockers, err :=
			eligibilityAdvisoryBindingBlockers(
				ctx,
				querier,
				revisionID,
				bindingProvinces,
				facts.Advisories,
			)
		if err != nil {
			return charterRuleReadinessFacts{}, err
		}
		facts.EvidenceBlockers = append(
			facts.EvidenceBlockers,
			advisoryBindingBlockers...,
		)
	}
	return facts, nil
}

func eligibilityAdvisoryBindingBlockers(
	ctx context.Context,
	q charterReadinessQuerier,
	revisionID string,
	selectedProvinces []string,
	advisories []CharterEligibilityAdvisory,
) ([]CharterRuleReviewBlocker, error) {
	var universityID int64
	var applicationYear int
	if err := q.QueryRow(ctx, `
		SELECT university_id, application_year
		FROM charter_revision
		WHERE revision_id = $1::uuid`,
		revisionID,
	).Scan(&universityID, &applicationYear); err != nil {
		return nil, err
	}
	blockers := []CharterRuleReviewBlocker{}
	for _, advisory := range advisories {
		if advisory.ReviewStatus != "APPROVED" ||
			!eligibilityAdvisoryRequiresPlanBinding(advisory.ScopeBasis) {
			continue
		}
		var count int
		if err := q.QueryRow(ctx, `
			SELECT count(*)
			FROM enrollment_plan
			WHERE university_id = $1
			  AND year = $2
			  AND province = ANY($3::text[])
			  AND major_name = ANY($4::text[])
			  AND plan_program_type = 'NORMAL'`,
			universityID,
			applicationYear,
			selectedProvinces,
			advisory.MajorNames,
		).Scan(&count); err != nil {
			return nil, err
		}
		if count == 0 {
			broad_names := []string{}
			for _, name := range advisory.MajorNames {
				if isBroadMajorCategoryName(name) {
					broad_names = append(broad_names, name)
				}
			}
			if len(broad_names) > 0 {
				blockers = append(
					blockers,
					charterReadinessBlocker(
						"ADVISORY_BINDING_UNRESOLVED",
						fmt.Sprintf(
							"资格风险提醒“%s”是宽泛专业类别，"+
								"无法唯一绑定当前招生计划专业，"+
								"请确认适用范围或忽略该提醒。",
							strings.Join(broad_names, "、"),
						),
						charterRuleReviewStageCompletion,
						"",
						advisory.SourceUnitID,
					),
				)
			}
			// 当前省份计划中没有提醒点名的具体专业时仍视为
			// NOT_APPLICABLE；宽泛专业类别不能据此推断不存在，已在上方
			// 生成范围核对阻断。
			continue
		}
	}
	return blockers, nil
}

func isBroadMajorCategoryName(value string) bool {
	normalized := strings.TrimSpace(value)
	normalized = strings.TrimSuffix(normalized, "专业")
	return strings.HasSuffix(normalized, "类")
}

func loadCharterRuleReadinessCandidates(
	ctx context.Context,
	querier charterReadinessQuerier,
	batchID string,
	docID string,
) ([]CharterRuleReviewCandidate, error) {
	rows, err := querier.Query(ctx, `
		SELECT candidate.candidate_id::text,
		       COALESCE(candidate.doc_id, ''),
		       candidate.source_section, candidate.source_text,
		       candidate.clause_classification,
		       COALESCE(candidate.normalized_rule::text, ''),
		       COALESCE(template_semantic.semantic::text, '{}'),
		       COALESCE(scope_compilation.compilation::text, ''),
		       COALESCE(scope_confirmation.confirmation::text, ''),
		       candidate.compile_status, candidate.compile_reason,
		       candidate.requires_manual_review,
		       COALESCE(candidate.rule_template_id, ''),
		       candidate.review_status,
		       COALESCE(semantic.semantic_rule_id, ''),
		       COALESCE(semantic.semantic_identity_sha256::text, ''),
		       COALESCE(
		           semantic.semantic_identity_version,
		           'semantic-rules-v1'
		       ),
		       COALESCE(semantic.representative_candidate_id::text, ''),
		       COALESCE(semantic_members.candidate_ids, ARRAY[]::text[])
		FROM rule_extraction_candidate candidate
		LEFT JOIN LATERAL (
		    SELECT to_jsonb(template) AS semantic
		    FROM rule_template template
		    WHERE template.template_id = candidate.rule_template_id
		    LIMIT 1
		) template_semantic ON TRUE
		LEFT JOIN LATERAL (
		    SELECT to_jsonb(scope) AS compilation
		    FROM rule_major_scope_compilation scope
		    WHERE scope.batch_id = candidate.batch_id
		      AND scope.candidate_id = candidate.candidate_id
		    LIMIT 1
		) scope_compilation ON TRUE
		LEFT JOIN LATERAL (
		    SELECT to_jsonb(confirmation) AS confirmation
		    FROM rule_scope_confirmation confirmation
		    WHERE confirmation.batch_id = candidate.batch_id
		      AND confirmation.candidate_id = candidate.candidate_id
		    LIMIT 1
		) scope_confirmation ON TRUE
		LEFT JOIN LATERAL (
		    SELECT rule.semantic_rule_id,
		           rule.semantic_identity_sha256,
		           rule.semantic_identity_version,
		           rule.representative_candidate_id
		    FROM rule_extraction_semantic_member member
		    JOIN rule_extraction_semantic_rule rule
		      ON rule.batch_id = member.batch_id
		     AND rule.semantic_rule_id = member.semantic_rule_id
		    WHERE member.batch_id = candidate.batch_id
		      AND member.candidate_id = candidate.candidate_id
		      AND member.active
		      AND rule.status = 'CURRENT'
		    LIMIT 1
		) semantic ON TRUE
		LEFT JOIN LATERAL (
		    SELECT array_agg(
		               member.candidate_id::text
		               ORDER BY member.ordinal
		           ) AS candidate_ids
		    FROM rule_extraction_semantic_member member
		    WHERE member.batch_id = candidate.batch_id
		      AND member.semantic_rule_id = semantic.semantic_rule_id
		      AND member.active
		) semantic_members ON TRUE
		WHERE candidate.batch_id = $1::uuid
		  AND candidate.doc_id = $2
		  AND NOT EXISTS (
		      SELECT 1
		      FROM rule_extraction_candidate_revision revision
		      WHERE revision.supersedes_candidate_id =
		            candidate.candidate_id
		  )
		ORDER BY candidate.created_at, candidate.candidate_id`,
		batchID,
		docID,
	)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	result := []CharterRuleReviewCandidate{}
	for rows.Next() {
		var candidate CharterRuleReviewCandidate
		var representativeID string
		if err := rows.Scan(
			&candidate.CandidateID,
			&candidate.DocID,
			&candidate.SourceSection,
			&candidate.SourceText,
			&candidate.ClauseClassification,
			&candidate.NormalizedRuleJSON,
			&candidate.RuleTemplateSemantic,
			&candidate.ScopeCompilation,
			&candidate.ScopeConfirmation,
			&candidate.CompileStatus,
			&candidate.CompileReason,
			&candidate.RequiresManualReview,
			&candidate.RuleTemplateID,
			&candidate.ReviewStatus,
			&candidate.SemanticRuleID,
			&candidate.SemanticIdentitySHA256,
			&candidate.SemanticIdentityVersion,
			&representativeID,
			&candidate.MergedCandidateIDs,
		); err != nil {
			return nil, err
		}
		candidate.SemanticRepresentative = representativeID == "" ||
			representativeID == candidate.CandidateID
		result = append(result, candidate)
	}
	return result, rows.Err()
}
