package gateway

import (
	"context"
	"encoding/json"
	"sort"
	"strings"

	"github.com/jackc/pgx/v5"
)

type CharterRuleScopeConfirmationInput struct {
	BatchID            string
	CandidateID        string
	DependencySHA256   string
	PlanSnapshotSHA256 string
	Rationale          string
	IdempotencyKey     string
}

func majorScopeBlockersForDoc(
	candidates []AdminCandidate,
	docID string,
	requireCompilation bool,
) []string {
	blockers := []string{}
	seen := map[string]bool{}
	for _, candidate := range candidates {
		if candidate.DocID != docID {
			continue
		}
		if requireCompilation &&
			strings.TrimSpace(candidate.ScopeCompilationJSON) == "" {
			blocker := "MAJOR_SCOPE_COMPILATION_MISSING:" +
				candidate.CandidateID
			if !seen[blocker] {
				seen[blocker] = true
				blockers = append(blockers, blocker)
			}
			continue
		}
		for _, blocker := range candidateMajorScopeBlockers(candidate) {
			if !seen[blocker] {
				seen[blocker] = true
				blockers = append(blockers, blocker)
			}
		}
	}
	sort.Strings(blockers)
	return blockers
}

func candidateMajorScopeBlockers(candidate AdminCandidate) []string {
	if strings.TrimSpace(candidate.ScopeCompilationJSON) == "" {
		return nil
	}
	var compilation struct {
		ScopeBasis         string `json:"scope_basis"`
		Status             string `json:"compiled_scope_status"`
		DependencySHA256   string `json:"dependency_sha256"`
		PlanSnapshotSHA256 string `json:"plan_snapshot_sha256"`
	}
	if json.Unmarshal(
		[]byte(candidate.ScopeCompilationJSON),
		&compilation,
	) != nil {
		return []string{
			"MAJOR_SCOPE_INVALID:" + candidate.CandidateID,
		}
	}
	confirmed := false
	if strings.TrimSpace(candidate.ScopeConfirmationJSON) != "" {
		var confirmation struct {
			DependencySHA256   string `json:"dependency_sha256"`
			PlanSnapshotSHA256 string `json:"plan_snapshot_sha256"`
			ConfirmedBy        string `json:"confirmed_by"`
		}
		if json.Unmarshal(
			[]byte(candidate.ScopeConfirmationJSON),
			&confirmation,
		) == nil {
			confirmed = strings.TrimSpace(confirmation.ConfirmedBy) != "" &&
				confirmation.DependencySHA256 ==
					compilation.DependencySHA256 &&
				confirmation.PlanSnapshotSHA256 ==
					compilation.PlanSnapshotSHA256
		}
	}
	switch compilation.Status {
	case "COMPILED", "PARTIAL", "ALL_MAJORS", "NOT_APPLICABLE":
		return nil
	case "NEEDS_REVIEW":
		if compilation.ScopeBasis == "ALL_MAJORS_EXPLICIT" && confirmed {
			return nil
		}
		if compilation.ScopeBasis == "ALL_MAJORS_EXPLICIT" {
			return []string{
				"ALL_MAJORS_CONFIRMATION_REQUIRED:" +
					candidate.CandidateID,
			}
		}
		return []string{
			"MAJOR_SCOPE_NEEDS_REVIEW:" + candidate.CandidateID,
		}
	case "AMBIGUOUS":
		return []string{
			"MAJOR_SCOPE_AMBIGUOUS:" + candidate.CandidateID,
		}
	default:
		return []string{
			"MAJOR_SCOPE_INVALID:" + candidate.CandidateID,
		}
	}
}

func (p *PostgresAdmin) ConfirmCharterRuleAllMajors(
	ctx context.Context,
	accountID string,
	input CharterRuleScopeConfirmationInput,
) (CharterRuleReview, error) {
	if err := p.RequireRole(ctx, accountID, "RULE_REVIEWER"); err != nil {
		return CharterRuleReview{}, err
	}
	input.BatchID = strings.TrimSpace(input.BatchID)
	input.CandidateID = strings.TrimSpace(input.CandidateID)
	input.DependencySHA256 = strings.TrimSpace(input.DependencySHA256)
	input.PlanSnapshotSHA256 = strings.TrimSpace(input.PlanSnapshotSHA256)
	input.Rationale = strings.TrimSpace(input.Rationale)
	input.IdempotencyKey = strings.TrimSpace(input.IdempotencyKey)
	if input.BatchID == "" || input.CandidateID == "" ||
		input.DependencySHA256 == "" ||
		input.PlanSnapshotSHA256 == "" ||
		input.Rationale == "" || input.IdempotencyKey == "" {
		return CharterRuleReview{}, ErrAdminConflict
	}
	tx, err := p.pool.Begin(ctx)
	if err != nil {
		return CharterRuleReview{}, err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	var docID, basis, status, dependency, planSnapshot, templateID string
	if err := tx.QueryRow(ctx, `
		SELECT COALESCE(candidate.doc_id, ''),
		       scope.scope_basis, scope.compiled_scope_status,
		       scope.dependency_sha256, scope.plan_snapshot_sha256,
		       COALESCE(candidate.rule_template_id, '')
		FROM rule_major_scope_compilation scope
		JOIN rule_extraction_candidate candidate
		  ON candidate.candidate_id = scope.candidate_id
		 AND candidate.batch_id = scope.batch_id
		WHERE scope.batch_id = $1::uuid
		  AND scope.candidate_id = $2::uuid
		FOR UPDATE OF scope`,
		input.BatchID,
		input.CandidateID,
	).Scan(
		&docID,
		&basis,
		&status,
		&dependency,
		&planSnapshot,
		&templateID,
	); err != nil {
		if err == pgx.ErrNoRows {
			return CharterRuleReview{}, ErrAdminConflict
		}
		return CharterRuleReview{}, err
	}
	if docID == "" ||
		basis != "ALL_MAJORS_EXPLICIT" ||
		status != "NEEDS_REVIEW" ||
		dependency != input.DependencySHA256 ||
		planSnapshot != input.PlanSnapshotSHA256 ||
		strings.TrimSpace(templateID) == "" {
		return CharterRuleReview{}, ErrAdminConflict
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO rule_scope_confirmation (
			batch_id, candidate_id, dependency_sha256,
			plan_snapshot_sha256, rationale, confirmed_by,
			idempotency_key
		) VALUES (
			$1::uuid, $2::uuid, $3, $4, $5, $6, $7
		)
		ON CONFLICT (candidate_id) DO NOTHING`,
		input.BatchID,
		input.CandidateID,
		input.DependencySHA256,
		input.PlanSnapshotSHA256,
		input.Rationale,
		accountID,
		input.IdempotencyKey,
	); err != nil {
		return CharterRuleReview{}, err
	}
	if _, err := tx.Exec(ctx, `
		UPDATE rule_extraction_candidate
		SET compile_status = 'VALID',
		    compile_reason = '',
		    requires_manual_review = FALSE
		WHERE batch_id = $1::uuid
		  AND candidate_id = $2::uuid`,
		input.BatchID,
		input.CandidateID,
	); err != nil {
		return CharterRuleReview{}, err
	}
	if err := tx.Commit(ctx); err != nil {
		return CharterRuleReview{}, err
	}
	return p.GetCharterRuleReview(
		ctx,
		accountID,
		input.BatchID,
		docID,
	)
}
