package gateway

import (
	"context"
	"errors"
	"strings"
	"time"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5"
)

const (
	globalHealthReviewDecisionNationalBaseline = "VERIFIED_NATIONAL_BASELINE"
	globalHealthReviewDecisionSchoolSpecific   = "APPROVED_SCHOOL_SPECIFIC"
	globalHealthReviewDecisionRejected         = "REJECTED"
)

func normalizeCharterGlobalHealthPrerequisiteReviewInput(
	input CharterGlobalHealthPrerequisiteReviewInput,
) (CharterGlobalHealthPrerequisiteReviewInput, error) {
	input.BatchID = strings.TrimSpace(input.BatchID)
	input.DocID = strings.TrimSpace(input.DocID)
	input.PrerequisiteID = strings.TrimSpace(input.PrerequisiteID)
	input.Decision = strings.ToUpper(strings.TrimSpace(input.Decision))
	input.Rationale = strings.TrimSpace(input.Rationale)
	input.IdempotencyKey = strings.TrimSpace(input.IdempotencyKey)
	if input.BatchID == "" ||
		input.DocID == "" ||
		input.PrerequisiteID == "" ||
		input.Rationale == "" ||
		input.IdempotencyKey == "" {
		return CharterGlobalHealthPrerequisiteReviewInput{}, ErrAdminConflict
	}
	switch input.Decision {
	case globalHealthReviewDecisionNationalBaseline,
		globalHealthReviewDecisionSchoolSpecific,
		globalHealthReviewDecisionRejected:
	default:
		return CharterGlobalHealthPrerequisiteReviewInput{}, ErrAdminConflict
	}
	return input, nil
}

func globalHealthReviewResultForDecision(
	decision string,
) (reviewStatus string, scopeKind string) {
	switch decision {
	case globalHealthReviewDecisionNationalBaseline:
		return "VERIFIED", "NATIONAL_BASELINE"
	case globalHealthReviewDecisionSchoolSpecific:
		return "APPROVED_SCHOOL_SPECIFIC", "SCHOOL_SPECIFIC"
	default:
		return "REJECTED", ""
	}
}

func (p *PostgresAdmin) ReviewCharterGlobalHealthPrerequisite(
	ctx context.Context,
	accountID string,
	input CharterGlobalHealthPrerequisiteReviewInput,
) (CharterGlobalHealthPrerequisiteReviewResult, error) {
	if err := p.RequireRole(ctx, accountID, "RULE_REVIEWER"); err != nil {
		return CharterGlobalHealthPrerequisiteReviewResult{}, err
	}
	input, err := normalizeCharterGlobalHealthPrerequisiteReviewInput(
		input,
	)
	if err != nil {
		return CharterGlobalHealthPrerequisiteReviewResult{}, err
	}
	tx, err := p.pool.Begin(ctx)
	if err != nil {
		return CharterGlobalHealthPrerequisiteReviewResult{}, err
	}
	defer func() { _ = tx.Rollback(ctx) }()

	var reviewStatus, scopeKind, policyIdentityID, matchMethod string
	var sourceTextSHA256 string
	var policyRevisionID, revisionSHA256, clauseSHA256 *string
	var reviewedBy, reviewedAt string
	err = tx.QueryRow(ctx, `
		SELECT prerequisite.review_status,
		       prerequisite.scope_kind,
		       COALESCE(prerequisite.policy_identity_id, ''),
		       prerequisite.match_method,
		       prerequisite.source_text_sha256::text,
		       prerequisite.policy_revision_id,
		       prerequisite.revision_sha256::text,
		       prerequisite.clause_sha256::text,
		       prerequisite.reviewed_by,
		       COALESCE(
		           to_char(
		               prerequisite.reviewed_at,
		               'YYYY-MM-DD"T"HH24:MI:SS.MS OF'
		           ),
		           ''
		       )
		FROM global_health_prerequisite prerequisite
		WHERE prerequisite.prerequisite_id = $1::uuid
		  AND prerequisite.batch_id = $2::uuid
		  AND prerequisite.doc_id = $3
		FOR UPDATE`,
		input.PrerequisiteID,
		input.BatchID,
		input.DocID,
	).Scan(
		&reviewStatus,
		&scopeKind,
		&policyIdentityID,
		&matchMethod,
		&sourceTextSHA256,
		&policyRevisionID,
		&revisionSHA256,
		&clauseSHA256,
		&reviewedBy,
		&reviewedAt,
	)
	if errors.Is(err, pgx.ErrNoRows) {
		return CharterGlobalHealthPrerequisiteReviewResult{}, ErrAdminNotFound
	}
	if err != nil {
		return CharterGlobalHealthPrerequisiteReviewResult{}, err
	}

	var existingDecision, existingRationale, existingReviewedBy string
	var existingReviewedAt, existingSourceSHA256 string
	err = tx.QueryRow(ctx, `
		SELECT decision, rationale, reviewed_by,
		       to_char(
		           reviewed_at,
		           'YYYY-MM-DD"T"HH24:MI:SS.MS OF'
		       ),
		       source_text_sha256::text
		FROM global_health_prerequisite_review_event
		WHERE batch_id = $1::uuid
		  AND prerequisite_id = $2::uuid
		  AND idempotency_key = $3`,
		input.BatchID,
		input.PrerequisiteID,
		input.IdempotencyKey,
	).Scan(
		&existingDecision,
		&existingRationale,
		&existingReviewedBy,
		&existingReviewedAt,
		&existingSourceSHA256,
	)
	if err == nil {
		if existingDecision != input.Decision ||
			existingRationale != input.Rationale ||
			existingSourceSHA256 != sourceTextSHA256 {
			return CharterGlobalHealthPrerequisiteReviewResult{}, ErrAdminConflict
		}
		existingStatus, existingScope := globalHealthReviewResultForDecision(
			existingDecision,
		)
		if existingScope == "" {
			existingScope = scopeKind
		}
		if err := tx.Commit(ctx); err != nil {
			return CharterGlobalHealthPrerequisiteReviewResult{}, err
		}
		return CharterGlobalHealthPrerequisiteReviewResult{
			PrerequisiteID:  input.PrerequisiteID,
			ReviewStatus:    existingStatus,
			ScopeKind:       existingScope,
			ReviewedBy:      existingReviewedBy,
			ReviewedAt:      existingReviewedAt,
			ReviewRationale: existingRationale,
		}, nil
	}
	if !errors.Is(err, pgx.ErrNoRows) {
		return CharterGlobalHealthPrerequisiteReviewResult{}, err
	}
	if reviewStatus != "PENDING_REVIEW" &&
		reviewStatus != "APPROVED_SCHOOL_SPECIFIC" {
		return CharterGlobalHealthPrerequisiteReviewResult{}, ErrAdminConflict
	}

	nextStatus, nextScope := globalHealthReviewResultForDecision(
		input.Decision,
	)
	if input.Decision == globalHealthReviewDecisionNationalBaseline {
		if policyIdentityID == "" ||
			(matchMethod != "DETERMINISTIC_EXACT_CLAUSE_TEXT" &&
				matchMethod != "DETERMINISTIC_GROUP_EXACT_TEXT") {
			return CharterGlobalHealthPrerequisiteReviewResult{}, ErrAdminConflict
		}
	}
	if nextScope == "" {
		nextScope = scopeKind
	}
	if nextScope == "" {
		nextScope = "UNRESOLVED"
	}
	reviewedAtTime := time.Now().UTC()
	if _, err := tx.Exec(ctx, `
		INSERT INTO global_health_prerequisite_review_event (
			event_id, batch_id, prerequisite_id, decision,
			rationale, reviewed_by, source_text_sha256,
			policy_revision_id, revision_sha256, clause_sha256,
			idempotency_key, reviewed_at
		) VALUES (
			$1::uuid, $2::uuid, $3::uuid, $4,
			$5, $6, $7,
			$8, $9, $10,
			$11, $12
		)`,
		uuid.NewString(),
		input.BatchID,
		input.PrerequisiteID,
		input.Decision,
		input.Rationale,
		accountID,
		sourceTextSHA256,
		policyRevisionID,
		revisionSHA256,
		clauseSHA256,
		input.IdempotencyKey,
		reviewedAtTime,
	); err != nil {
		return CharterGlobalHealthPrerequisiteReviewResult{}, err
	}
	if err := tx.QueryRow(ctx, `
		UPDATE global_health_prerequisite
		SET review_status = $2,
		    scope_kind = $3,
		    review_rationale = $4,
		    reviewed_by = $5,
		    reviewed_at = $6
		WHERE prerequisite_id = $1::uuid
		RETURNING reviewed_by,
		          to_char(
		              reviewed_at,
		              'YYYY-MM-DD"T"HH24:MI:SS.MS OF'
		          )`,
		input.PrerequisiteID,
		nextStatus,
		nextScope,
		input.Rationale,
		accountID,
		reviewedAtTime,
	).Scan(&reviewedBy, &reviewedAt); err != nil {
		return CharterGlobalHealthPrerequisiteReviewResult{}, err
	}
	if err := tx.Commit(ctx); err != nil {
		return CharterGlobalHealthPrerequisiteReviewResult{}, err
	}
	return CharterGlobalHealthPrerequisiteReviewResult{
		PrerequisiteID:  input.PrerequisiteID,
		ReviewStatus:    nextStatus,
		ScopeKind:       nextScope,
		ReviewedBy:      reviewedBy,
		ReviewedAt:      reviewedAt,
		ReviewRationale: input.Rationale,
	}, nil
}
