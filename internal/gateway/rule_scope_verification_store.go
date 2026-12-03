package gateway

import (
	"context"
	"encoding/json"
	"errors"
	"strings"
	"time"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5"
)

func (p *PostgresAdmin) loadRuleScopeVerifications(
	ctx context.Context,
	planID string,
	plan *RuleReviewPlan,
) error {
	rows, err := p.pool.Query(ctx, `
		SELECT verification.verification_id,
		       verification.group_key::text,
		       verification.rule_template_id,
		       COALESCE(verification.rule_binding_id::text, ''),
		       verification.source_sha256,
		       verification.scope_sha256,
		       verification.professional_object_type,
		       verification.machine_status,
		       verification.layers::text,
		       verification.evidence::text,
		       verification.binding_snapshot::text,
		       verification.binding_sha256,
		       verification.dependency_sha256,
		       verification.auto_policy_version,
		       verification.blocking_reason,
		       COALESCE(signoff.conclusion, ''),
		       COALESCE(signoff.notes, ''),
		       COALESCE(signoff.reviewed_by, ''),
		       signoff.reviewed_at,
		       COALESCE(signoff.dependency_sha256, ''),
		       array_agg(member.candidate_id::text ORDER BY member.candidate_id)
		FROM rule_scope_verification verification
		JOIN rule_scope_verification_member member
		  ON member.verification_id = verification.verification_id
		LEFT JOIN rule_scope_verification_signoff signoff
		  ON signoff.verification_id = verification.verification_id
		WHERE verification.plan_id = $1
		GROUP BY verification.verification_id, signoff.conclusion,
		         signoff.notes, signoff.reviewed_by, signoff.reviewed_at,
		         signoff.dependency_sha256
		ORDER BY verification.verification_id`,
		planID,
	)
	if err != nil {
		return err
	}
	defer rows.Close()
	verifications := []RuleScopeVerification{}
	candidateVerification := map[string]int{}
	for rows.Next() {
		var verification RuleScopeVerification
		var layersJSON string
		var conclusion, notes, reviewedBy, signoffDependency string
		var reviewedAt *time.Time
		if err := rows.Scan(
			&verification.VerificationID,
			&verification.GroupKey,
			&verification.RuleTemplateID,
			&verification.RuleBindingID,
			&verification.SourceSHA256,
			&verification.ScopeSHA256,
			&verification.ProfessionalObjectType,
			&verification.MachineStatus,
			&layersJSON,
			&verification.EvidenceJSON,
			&verification.BindingSnapshotJSON,
			&verification.BindingSHA256,
			&verification.DependencySHA256,
			&verification.AutoPolicyVersion,
			&verification.BlockingReason,
			&conclusion,
			&notes,
			&reviewedBy,
			&reviewedAt,
			&signoffDependency,
			&verification.CandidateIDs,
		); err != nil {
			return err
		}
		if err := json.Unmarshal([]byte(layersJSON), &verification.Layers); err != nil {
			return err
		}
		if conclusion != "" {
			verification.Signoff = &RuleScopeVerificationSignoff{
				Conclusion:       conclusion,
				Notes:            notes,
				ReviewedBy:       reviewedBy,
				ReviewedAt:       reviewedAt,
				DependencySHA256: signoffDependency,
			}
		}
		verifications = append(verifications, verification)
	}
	if err := rows.Err(); err != nil {
		return err
	}
	for index, verification := range verifications {
		for _, candidateID := range verification.CandidateIDs {
			candidateVerification[candidateID] = index
		}
	}
	plan.ScopeVerifications = verifications
	plan.ScopeVerificationCount = len(verifications)
	plan.ScopeVerificationPending = 0
	plan.ScopeVerificationBlocked = 0
	for index := range verifications {
		if verifications[index].Signoff == nil {
			plan.ScopeVerificationPending++
		}
		if verifications[index].MachineStatus == ruleScopeStatusBlocked {
			plan.ScopeVerificationBlocked++
		}
	}
	for taskIndex := range plan.Tasks {
		for memberIndex := range plan.Tasks[taskIndex].Members {
			candidateID := plan.Tasks[taskIndex].Members[memberIndex].CandidateID
			if index, ok := candidateVerification[candidateID]; ok {
				plan.Tasks[taskIndex].Members[memberIndex].ScopeVerification =
					&plan.ScopeVerifications[index]
			}
		}
	}
	return nil
}

func (p *PostgresAdmin) ConfirmRuleScopeVerification(
	ctx context.Context,
	accountID string,
	planID string,
	verificationID string,
	expectedPlanSHA256 string,
	expectedRevision int64,
	conclusion string,
	notes string,
	_ string,
) (RuleReviewPlan, error) {
	if err := p.RequireRole(ctx, accountID, "RULE_REVIEWER"); err != nil {
		return RuleReviewPlan{}, err
	}
	conclusion = strings.ToUpper(strings.TrimSpace(conclusion))
	notes = strings.TrimSpace(notes)
	if conclusion != "VERIFIED" && conclusion != "REJECTED" {
		return RuleReviewPlan{}, ErrAdminConflict
	}
	tx, err := p.pool.Begin(ctx)
	if err != nil {
		return RuleReviewPlan{}, err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	var revision int64
	var planSHA, status string
	if err := tx.QueryRow(ctx, `
		SELECT revision, plan_sha256, status
		FROM rule_review_plan
		WHERE plan_id = $1
		FOR UPDATE`,
		planID,
	).Scan(&revision, &planSHA, &status); errors.Is(err, pgx.ErrNoRows) {
		return RuleReviewPlan{}, ErrAdminNotFound
	} else if err != nil {
		return RuleReviewPlan{}, err
	}
	if revision != expectedRevision ||
		planSHA != strings.TrimSpace(expectedPlanSHA256) ||
		status == "STALE" ||
		status == "PUBLISHED" {
		return RuleReviewPlan{}, ErrAdminConflict
	}
	var machineStatus, dependencySHA, layersJSON string
	if err := tx.QueryRow(ctx, `
		SELECT machine_status, dependency_sha256, layers::text
		FROM rule_scope_verification
		WHERE verification_id = $1 AND plan_id = $2`,
		verificationID,
		planID,
	).Scan(&machineStatus, &dependencySHA, &layersJSON); errors.Is(err, pgx.ErrNoRows) {
		return RuleReviewPlan{}, ErrAdminNotFound
	} else if err != nil {
		return RuleReviewPlan{}, err
	}
	var existingConclusion, existingNotes, existingActor, existingDependency string
	err = tx.QueryRow(ctx, `
		SELECT conclusion, notes, reviewed_by, dependency_sha256
		FROM rule_scope_verification_signoff
		WHERE verification_id = $1`,
		verificationID,
	).Scan(
		&existingConclusion,
		&existingNotes,
		&existingActor,
		&existingDependency,
	)
	if err == nil {
		if existingConclusion == conclusion &&
			existingNotes == notes &&
			existingActor == accountID &&
			existingDependency == dependencySHA {
			if err := tx.Commit(ctx); err != nil {
				return RuleReviewPlan{}, err
			}
			return p.loadRuleReviewPlanByID(ctx, planID)
		}
		return RuleReviewPlan{}, ErrAdminConflict
	}
	if !errors.Is(err, pgx.ErrNoRows) {
		return RuleReviewPlan{}, err
	}
	if conclusion == "VERIFIED" && machineStatus == ruleScopeStatusBlocked {
		return RuleReviewPlan{}, ErrAdminConflict
	}
	if conclusion == "REJECTED" && notes == "" {
		return RuleReviewPlan{}, ErrAdminConflict
	}
	var layers []RuleScopeVerificationLayer
	if err := json.Unmarshal([]byte(layersJSON), &layers); err != nil {
		return RuleReviewPlan{}, err
	}
	if conclusion == "VERIFIED" && scopeBindingNeedsDataGovernance(layers) {
		if notes == "" {
			return RuleReviewPlan{}, ErrAdminConflict
		}
		if err := p.RequireRole(ctx, accountID, "DATA_GOVERNANCE"); err != nil {
			return RuleReviewPlan{}, err
		}
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO rule_scope_verification_signoff (
			signoff_id, verification_id, plan_id, plan_sha256,
			dependency_sha256, conclusion, notes, reviewed_by
		) VALUES (
			$1, $2, $3, $4, $5, $6, $7, $8
		)`,
		uuid.New(),
		verificationID,
		planID,
		planSHA,
		dependencySHA,
		conclusion,
		notes,
		accountID,
	); err != nil {
		return RuleReviewPlan{}, err
	}
	if _, err := tx.Exec(ctx, `
		UPDATE rule_review_plan
		SET revision = revision + 1,
		    status = 'IN_REVIEW',
		    updated_at = clock_timestamp()
		WHERE plan_id = $1`,
		planID,
	); err != nil {
		return RuleReviewPlan{}, err
	}
	payload, err := json.Marshal(map[string]any{
		"verification_id": verificationID,
		"conclusion":      conclusion,
		"notes":           notes,
	})
	if err != nil {
		return RuleReviewPlan{}, err
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO rule_review_event (
			plan_id, event_kind, actor, payload
		) VALUES (
			$1, 'SCOPE_VERIFICATION_SIGNED', $2, $3::jsonb
		)`,
		planID,
		accountID,
		string(payload),
	); err != nil {
		return RuleReviewPlan{}, err
	}
	if err := tx.Commit(ctx); err != nil {
		return RuleReviewPlan{}, err
	}
	return p.loadRuleReviewPlanByID(ctx, planID)
}

func scopeBindingNeedsDataGovernance(layers []RuleScopeVerificationLayer) bool {
	for _, layer := range layers {
		if layer.Key == ruleScopeLayerBinding &&
			layer.Status == ruleScopeStatusNeedsReview {
			return true
		}
	}
	return false
}
