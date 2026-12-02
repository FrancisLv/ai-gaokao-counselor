package gateway

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"strings"

	"github.com/jackc/pgx/v5"

	"github.com/choucisan/ai-gaokao-counselor/internal/algo/biz"
)

func (p *PostgresAdmin) ReviseCandidate(
	ctx context.Context,
	accountID string,
	candidateID string,
	normalizedRule json.RawMessage,
	reason string,
	idempotencyKey string,
) (RuleCandidateRevision, error) {
	if err := p.RequireRole(ctx, accountID, "RULE_REVIEWER"); err != nil {
		return RuleCandidateRevision{}, err
	}
	candidateID = strings.TrimSpace(candidateID)
	reason = strings.TrimSpace(reason)
	idempotencyKey = strings.TrimSpace(idempotencyKey)
	if candidateID == "" || reason == "" || idempotencyKey == "" {
		return RuleCandidateRevision{}, ErrAdminRevisionInvalid
	}
	tx, err := p.pool.Begin(ctx)
	if err != nil {
		return RuleCandidateRevision{}, err
	}
	defer func() { _ = tx.Rollback(ctx) }()

	var existingCandidateID, existingStatus, existingSupersedesID, existingBatchID string
	err = tx.QueryRow(ctx, `
		SELECT revision.candidate_id::text, candidate.compile_status,
		       revision.supersedes_candidate_id::text,
		       candidate.batch_id::text
		FROM rule_extraction_candidate_revision revision
		JOIN rule_extraction_candidate candidate
		  ON candidate.candidate_id = revision.candidate_id
		WHERE revision.idempotency_key = $1`,
		idempotencyKey,
	).Scan(
		&existingCandidateID,
		&existingStatus,
		&existingSupersedesID,
		&existingBatchID,
	)
	if err == nil {
		if existingSupersedesID != candidateID {
			return RuleCandidateRevision{}, ErrAdminConflict
		}
		var stale bool
		if err := tx.QueryRow(ctx, `
			SELECT EXISTS (
				SELECT 1 FROM rule_review_plan
				WHERE batch_id = $1::uuid AND status = 'STALE'
			)`,
			existingBatchID,
		).Scan(&stale); err != nil {
			return RuleCandidateRevision{}, err
		}
		if err := tx.Commit(ctx); err != nil {
			return RuleCandidateRevision{}, err
		}
		return RuleCandidateRevision{
			CandidateID:     existingCandidateID,
			CompileStatus:   existingStatus,
			SupersedesID:    existingSupersedesID,
			ReviewPlanStale: stale,
		}, nil
	}
	if !errors.Is(err, pgx.ErrNoRows) {
		return RuleCandidateRevision{}, err
	}

	var batchID, releaseID, docID, chunkID, sourceSection, sourceText string
	var sourceSHA, classification, reviewStatus string
	var promotedID *string
	var auditFindingIndex *int
	err = tx.QueryRow(ctx, `
		SELECT candidate.batch_id::text, batch.release_id,
		       COALESCE(candidate.doc_id, ''),
		       COALESCE(candidate.chunk_id, ''),
		       candidate.source_section, candidate.source_text,
		       candidate.source_sha256, candidate.clause_classification,
		       candidate.review_status, candidate.promoted_rule_id,
		       candidate.audit_finding_index
		FROM rule_extraction_candidate candidate
		JOIN rule_extraction_batch batch
		  ON batch.batch_id = candidate.batch_id
		WHERE candidate.candidate_id = $1::uuid
		  AND NOT EXISTS (
		      SELECT 1
		      FROM rule_extraction_candidate_revision revision
		      WHERE revision.supersedes_candidate_id = candidate.candidate_id
		  )
		FOR UPDATE OF candidate`,
		candidateID,
	).Scan(
		&batchID,
		&releaseID,
		&docID,
		&chunkID,
		&sourceSection,
		&sourceText,
		&sourceSHA,
		&classification,
		&reviewStatus,
		&promotedID,
		&auditFindingIndex,
	)
	if errors.Is(err, pgx.ErrNoRows) {
		return RuleCandidateRevision{}, ErrAdminConflict
	}
	if err != nil {
		return RuleCandidateRevision{}, err
	}
	isAuditFinding := auditFindingIndex != nil
	if (classification != "HARD_REQUIREMENT" && !isAuditFinding) ||
		reviewStatus == "APPROVED" ||
		reviewStatus == "AUTO_APPROVED" ||
		(promotedID != nil && strings.TrimSpace(*promotedID) != "") {
		return RuleCandidateRevision{}, ErrAdminConflict
	}
	var auditFindingKind, auditSourceQuote, auditFindingReason string
	if isAuditFinding {
		err = tx.QueryRow(ctx, `
			SELECT finding.value ->> 'kind',
			       finding.value ->> 'source_quote',
			       finding.value ->> 'reason'
			FROM rule_extraction_omission_audit audit
			CROSS JOIN LATERAL jsonb_array_elements(audit.findings)
			  WITH ORDINALITY AS finding(value, ordinality)
			WHERE audit.batch_id = $1::uuid
			  AND audit.chunk_id = $2
			  AND finding.ordinality - 1 = $3`,
			batchID,
			chunkID,
			*auditFindingIndex,
		).Scan(
			&auditFindingKind,
			&auditSourceQuote,
			&auditFindingReason,
		)
		if errors.Is(err, pgx.ErrNoRows) {
			return RuleCandidateRevision{}, ErrAdminConflict
		}
		if err != nil {
			return RuleCandidateRevision{}, err
		}
		var resolved bool
		if err := tx.QueryRow(ctx, `
			SELECT EXISTS (
				SELECT 1
				FROM rule_audit_resolution
				WHERE batch_id = $1::uuid
				  AND chunk_id = $2
				  AND finding_index = $3
			)`,
			batchID,
			chunkID,
			*auditFindingIndex,
		).Scan(&resolved); err != nil {
			return RuleCandidateRevision{}, err
		}
		if resolved {
			return RuleCandidateRevision{}, ErrAdminConflict
		}
	}
	var published bool
	if err := tx.QueryRow(ctx, `
		SELECT EXISTS (
			SELECT 1 FROM rule_review_plan
			WHERE batch_id = $1::uuid AND status = 'PUBLISHED'
		)`,
		batchID,
	).Scan(&published); err != nil {
		return RuleCandidateRevision{}, err
	}
	if published {
		return RuleCandidateRevision{}, ErrAdminConflict
	}

	var payload ruleCandidateRulePayload
	if err := json.Unmarshal(normalizedRule, &payload); err != nil {
		return RuleCandidateRevision{}, fmt.Errorf(
			"%w: NORMALIZED_RULE_INVALID",
			ErrAdminRevisionInvalid,
		)
	}
	definitions, err := p.loadRuleRevisionDefinitions(ctx, tx, releaseID)
	if err != nil {
		return RuleCandidateRevision{}, err
	}
	planRows, err := p.loadRuleRevisionPlanRows(ctx, tx, payload.Scope)
	if err != nil {
		return RuleCandidateRevision{}, err
	}
	validationReason, err := validateRevisedRule(
		normalizedRule,
		definitions,
		planRows,
		sourceText,
	)
	if err != nil {
		return RuleCandidateRevision{}, fmt.Errorf(
			"%w: %v",
			ErrAdminRevisionInvalid,
			err,
		)
	}
	if validationReason != "" {
		return RuleCandidateRevision{}, fmt.Errorf(
			"%w: %s",
			ErrAdminRevisionInvalid,
			validationReason,
		)
	}

	var newCandidateID string
	if err := tx.QueryRow(ctx, `
		INSERT INTO rule_extraction_candidate (
			batch_id, doc_id, chunk_id, source_section, source_text,
			source_sha256, clause_classification, normalized_rule,
			compile_status, compile_reason, review_status,
			audit_finding_index
		) VALUES (
			$1::uuid, $2, $3, $4, $5,
			$6, 'HARD_REQUIREMENT', $7::jsonb,
			'VALID', '', 'PENDING', $8
		)
		RETURNING candidate_id::text`,
		batchID,
		nullableString(docID),
		nullableString(chunkID),
		sourceSection,
		sourceText,
		sourceSHA,
		string(normalizedRule),
		auditFindingIndex,
	).Scan(&newCandidateID); err != nil {
		return RuleCandidateRevision{}, err
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO rule_extraction_candidate_revision (
			candidate_id, supersedes_candidate_id, revision_reason,
			revised_by, idempotency_key
		) VALUES ($1::uuid, $2::uuid, $3, $4, $5)`,
		newCandidateID,
		candidateID,
		reason,
		accountID,
		idempotencyKey,
	); err != nil {
		return RuleCandidateRevision{}, err
	}
	if _, err := tx.Exec(ctx, `
		UPDATE rule_extraction_candidate
		SET review_status = 'REJECTED',
		    reviewed_by = $2,
		    reviewed_at = clock_timestamp()
		WHERE candidate_id = $1::uuid`,
		candidateID,
		accountID,
	); err != nil {
		return RuleCandidateRevision{}, err
	}
	if isAuditFinding {
		if _, err := tx.Exec(ctx, `
			INSERT INTO rule_audit_resolution (
				batch_id, chunk_id, finding_index, finding_kind,
				source_quote, finding_reason, disposition,
				resolution_reason, resolved_candidate_id,
				reviewed_by, idempotency_key
			) VALUES (
				$1::uuid, $2, $3, $4, $5, $6,
				'RULE_CREATED', $7, $8::uuid, $9, $10
			)`,
			batchID,
			chunkID,
			*auditFindingIndex,
			auditFindingKind,
			auditSourceQuote,
			auditFindingReason,
			reason,
			newCandidateID,
			accountID,
			idempotencyKey,
		); err != nil {
			return RuleCandidateRevision{}, err
		}
	}
	staleTag, err := tx.Exec(ctx, `
		WITH stale AS (
			UPDATE rule_review_plan
			SET status = 'STALE',
			    revision = revision + 1,
			    updated_at = clock_timestamp()
			WHERE batch_id = $1::uuid
			  AND status <> 'STALE'
			RETURNING plan_id
		)
		INSERT INTO rule_review_event (
			plan_id, event_kind, actor, reason, payload
		)
		SELECT plan_id, 'PLAN_STALE', $2, $3,
		       jsonb_build_object(
		           'superseded_candidate_id', $4::text,
		           'replacement_candidate_id', $5::text
		       )
		FROM stale`,
		batchID,
		accountID,
		reason,
		candidateID,
		newCandidateID,
	)
	if err != nil {
		return RuleCandidateRevision{}, err
	}
	if err := tx.Commit(ctx); err != nil {
		return RuleCandidateRevision{}, err
	}
	return RuleCandidateRevision{
		CandidateID:     newCandidateID,
		CompileStatus:   "VALID",
		SupersedesID:    candidateID,
		ReviewPlanStale: staleTag.RowsAffected() > 0,
	}, nil
}

func (p *PostgresAdmin) loadRuleRevisionDefinitions(
	ctx context.Context,
	tx pgx.Tx,
	releaseID string,
) (map[string]biz.ProfileFieldDefinition, error) {
	rows, err := tx.Query(ctx, `
		SELECT field_key, value_type, allowed_values
		FROM eligibility_profile_field
		WHERE release_id = $1
		ORDER BY field_key`,
		releaseID,
	)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	definitions := map[string]biz.ProfileFieldDefinition{}
	for rows.Next() {
		var definition biz.ProfileFieldDefinition
		if err := rows.Scan(
			&definition.FieldKey,
			&definition.ValueType,
			&definition.AllowedValues,
		); err != nil {
			return nil, err
		}
		definitions[definition.FieldKey] = definition
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	if len(definitions) == 0 {
		return nil, fmt.Errorf(
			"%w: PROFILE_FIELD_CATALOG_EMPTY",
			ErrAdminRevisionInvalid,
		)
	}
	return definitions, nil
}

func (p *PostgresAdmin) loadRuleRevisionPlanRows(
	ctx context.Context,
	tx pgx.Tx,
	scope biz.RuleScope,
) ([]rulePlanScopeRow, error) {
	rows, err := tx.Query(ctx, `
		SELECT province, year, category, batch,
		       COALESCE(major_group, ''), COALESCE(major_code, '')
		FROM enrollment_plan
		WHERE university_id = $1
		  AND province = $2
		  AND year = $3
		  AND category = $4
		  AND batch = $5
		ORDER BY major_group, major_code`,
		scope.UniversityID,
		scope.Province,
		scope.ApplicationYear,
		scope.Category,
		scope.Batch,
	)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	result := []rulePlanScopeRow{}
	for rows.Next() {
		var row rulePlanScopeRow
		if err := rows.Scan(
			&row.Province,
			&row.ApplicationYear,
			&row.Category,
			&row.Batch,
			&row.MajorGroup,
			&row.MajorCode,
		); err != nil {
			return nil, err
		}
		result = append(result, row)
	}
	return result, rows.Err()
}
