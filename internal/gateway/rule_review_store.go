package gateway

import (
	"context"
	"encoding/json"
	"errors"
	"strings"

	"github.com/jackc/pgx/v5"

	"github.com/choucisan/ai-gaokao-counselor/internal/algo/biz"
	"github.com/choucisan/ai-gaokao-counselor/internal/algo/data"
)

const defaultRuleReviewPolicyVersion = "auto-review-disabled-v1"

func (p *PostgresAdmin) PrepareRuleReview(
	ctx context.Context,
	accountID string,
	batchID string,
	policyVersion string,
) (RuleReviewPlan, error) {
	if err := p.RequireRole(ctx, accountID, "RULE_REVIEWER"); err != nil {
		return RuleReviewPlan{}, err
	}
	policyVersion = strings.TrimSpace(policyVersion)
	if policyVersion == "" {
		policyVersion = defaultRuleReviewPolicyVersion
	}
	batch, candidates, err := p.GetBatch(ctx, batchID)
	if err != nil {
		return RuleReviewPlan{}, err
	}
	if batch.Status != "REVIEW_READY" && batch.Status != "REVIEWING" {
		return RuleReviewPlan{}, ErrAdminConflict
	}
	plan, err := buildRuleReviewPlan(RuleReviewPlanInput{
		BatchID:              batch.BatchID,
		SourceSnapshotSHA256: batch.SourceSnapshotSHA256,
		ReviewPolicyVersion:  policyVersion,
		Candidates:           candidates,
	})
	if err != nil {
		return RuleReviewPlan{}, ErrAdminConflict
	}
	verifications, err := buildRuleScopeVerifications(plan)
	if err != nil {
		return RuleReviewPlan{}, ErrAdminConflict
	}
	plan.ScopeVerifications = verifications
	summary, err := json.Marshal(map[string]int{
		"candidate_count":                 plan.CandidateCount,
		"informational_count":             plan.InformationalCount,
		"auto_count":                      plan.AutoCount,
		"auto_eligible_count":             plan.AutoEligibleCount,
		"exception_count":                 plan.ExceptionCount,
		"audit_finding_count":             plan.AuditFindingCount,
		"sample_count":                    plan.SampleCount,
		"pattern_family_count":            plan.PatternFamilyCount,
		"binding_exception_cluster_count": plan.BindingExceptionClusterCount,
		"scope_verification_count":        len(plan.ScopeVerifications),
		"scope_verification_pending":      len(plan.ScopeVerifications),
		"scope_verification_blocked": countScopeBlocked(
			plan.ScopeVerifications,
		),
		"task_count": len(plan.Tasks),
	})
	if err != nil {
		return RuleReviewPlan{}, err
	}
	tx, err := p.pool.Begin(ctx)
	if err != nil {
		return RuleReviewPlan{}, err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	tag, err := tx.Exec(ctx, `
		INSERT INTO rule_review_plan (
			plan_id, batch_id, source_snapshot_sha256,
			review_policy_version, plan_sha256, status, summary, created_by
		) VALUES (
			$1, $2::uuid, $3, $4, $5, 'PREPARED', $6::jsonb, $7
		)
		ON CONFLICT (batch_id, review_policy_version, plan_sha256)
		DO NOTHING`,
		plan.PlanID,
		plan.BatchID,
		plan.SourceSnapshotSHA256,
		plan.ReviewPolicyVersion,
		plan.PlanSHA256,
		string(summary),
		accountID,
	)
	if err != nil {
		return RuleReviewPlan{}, err
	}
	if tag.RowsAffected() == 0 {
		if err := tx.Commit(ctx); err != nil {
			return RuleReviewPlan{}, err
		}
		return p.loadRuleReviewPlanByBatch(ctx, batchID)
	}
	taskRows := make([][]any, 0, len(plan.Tasks))
	memberRows := make([][]any, 0, len(candidates))
	assigned := map[string]bool{}
	for _, task := range plan.Tasks {
		taskRows = append(taskRows, []any{
			task.TaskID,
			plan.PlanID,
			task.Sequence,
			task.Lane,
			task.RiskReason,
			task.RuleType,
			task.TaskKey,
			task.Status,
			len(task.Members),
		})
		for _, member := range task.Members {
			assigned[member.CandidateID] = true
			memberRows = append(memberRows, []any{
				plan.PlanID,
				member.CandidateID,
				task.TaskID,
				task.Lane,
				task.RiskReason,
				ruleReviewMachineDecision(task),
				len(memberRows),
			})
		}
	}
	candidateSequence := len(memberRows)
	for _, candidate := range candidates {
		if assigned[candidate.CandidateID] {
			continue
		}
		memberRows = append(memberRows, []any{
			plan.PlanID,
			candidate.CandidateID,
			nil,
			ruleReviewLaneInformational,
			"NOT_A_HARD_REQUIREMENT",
			"INFORMATIONAL",
			candidateSequence,
		})
		candidateSequence++
	}
	if len(taskRows) > 0 {
		for _, row := range taskRows {
			if _, err := tx.Exec(ctx, `
				INSERT INTO rule_review_task (
					task_id, plan_id, sequence, lane, risk_reason,
					rule_type, task_key, status, member_count
				) VALUES (
					$1, $2, $3, $4, $5, $6, $7, $8, $9
				)`,
				row...,
			); err != nil {
				return RuleReviewPlan{}, err
			}
		}
	}
	if len(memberRows) > 0 {
		if _, err := tx.CopyFrom(
			ctx,
			pgx.Identifier{"rule_review_member"},
			[]string{
				"plan_id",
				"candidate_id",
				"task_id",
				"lane",
				"risk_reason",
				"machine_decision",
				"sequence",
			},
			pgx.CopyFromRows(memberRows),
		); err != nil {
			return RuleReviewPlan{}, err
		}
	}
	for _, verification := range plan.ScopeVerifications {
		layersJSON, err := json.Marshal(verification.Layers)
		if err != nil {
			return RuleReviewPlan{}, err
		}
		var bindingID any
		if strings.TrimSpace(verification.RuleBindingID) != "" {
			bindingID = verification.RuleBindingID
		}
		if _, err := tx.Exec(ctx, `
			INSERT INTO rule_scope_verification (
				verification_id, plan_id, group_key, rule_template_id,
				rule_binding_id, source_sha256, scope_sha256,
				professional_object_type, machine_status, layers, evidence,
				binding_snapshot, binding_sha256, dependency_sha256,
				auto_policy_version, blocking_reason
			) VALUES (
				$1, $2, $3, $4, $5::uuid, $6, $7, $8, $9, $10::jsonb,
				$11::jsonb, $12::jsonb, $13, $14, $15, $16
			)
			ON CONFLICT (plan_id, group_key) DO NOTHING`,
			verification.VerificationID,
			plan.PlanID,
			verification.GroupKey,
			verification.RuleTemplateID,
			bindingID,
			verification.SourceSHA256,
			verification.ScopeSHA256,
			verification.ProfessionalObjectType,
			verification.MachineStatus,
			string(layersJSON),
			verification.EvidenceJSON,
			verification.BindingSnapshotJSON,
			verification.BindingSHA256,
			verification.DependencySHA256,
			verification.AutoPolicyVersion,
			verification.BlockingReason,
		); err != nil {
			return RuleReviewPlan{}, err
		}
		for _, candidateID := range verification.CandidateIDs {
			if _, err := tx.Exec(ctx, `
				INSERT INTO rule_scope_verification_member (
					plan_id, verification_id, candidate_id
				) VALUES ($1, $2, $3::uuid)
				ON CONFLICT (plan_id, candidate_id) DO NOTHING`,
				plan.PlanID,
				verification.VerificationID,
				candidateID,
			); err != nil {
				return RuleReviewPlan{}, err
			}
		}
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO rule_review_quality_gate (
			plan_id, status, sample_size
		) VALUES (
			$1, 'PENDING', $2
		)`,
		plan.PlanID,
		plan.SampleCount,
	); err != nil {
		return RuleReviewPlan{}, err
	}
	if _, err := tx.Exec(ctx, `
		UPDATE rule_extraction_candidate candidate
		SET review_status = 'EXCLUDED'
		WHERE candidate.batch_id = $1::uuid
		  AND candidate.clause_classification <> 'HARD_REQUIREMENT'
		  AND NOT candidate.requires_manual_review
		  AND candidate.review_status = 'PENDING'`,
		batchID,
	); err != nil {
		return RuleReviewPlan{}, err
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO rule_review_event (
			plan_id, event_kind, actor, reason, payload
		) VALUES (
			$1, 'PLAN_CREATED', $2, '', $3::jsonb
		)`,
		plan.PlanID,
		accountID,
		string(summary),
	); err != nil {
		return RuleReviewPlan{}, err
	}
	if err := tx.Commit(ctx); err != nil {
		return RuleReviewPlan{}, err
	}
	return p.loadRuleReviewPlanByID(ctx, plan.PlanID)
}

func (p *PostgresAdmin) GetRuleReviewPlan(
	ctx context.Context,
	batchID string,
) (RuleReviewPlan, error) {
	return p.loadRuleReviewPlanByBatch(ctx, batchID)
}

func (p *PostgresAdmin) SubmitRuleReview(
	ctx context.Context,
	accountID string,
	planID string,
	expectedRevision int64,
	expectedPlanSHA256 string,
	decisions []RuleReviewDecision,
	auditDispositions []RuleAuditDisposition,
	signoffs []RuleCoverageSignoff,
) (RuleReviewPlan, error) {
	if len(decisions) > 0 || len(signoffs) > 0 {
		if err := p.RequireRole(ctx, accountID, "RULE_REVIEWER"); err != nil {
			return RuleReviewPlan{}, err
		}
	}
	if len(decisions) == 0 &&
		len(auditDispositions) == 0 &&
		len(signoffs) == 0 {
		return RuleReviewPlan{}, ErrAdminConflict
	}
	if len(auditDispositions) > 0 &&
		(len(decisions) > 0 || len(signoffs) > 0) {
		return RuleReviewPlan{}, ErrAdminConflict
	}
	if len(signoffs) > 0 {
		plan, err := p.loadRuleReviewPlanByID(ctx, planID)
		if err != nil {
			return RuleReviewPlan{}, err
		}
		if err := validateRuleCoverageSignoffs(plan, signoffs); err != nil {
			return RuleReviewPlan{}, err
		}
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
		status == "QUALITY_BLOCKED" {
		return RuleReviewPlan{}, ErrAdminConflict
	}
	if len(auditDispositions) > 0 {
		payload, err := p.recordRuleAuditDispositions(
			ctx,
			tx,
			accountID,
			planID,
			planSHA,
			auditDispositions,
		)
		if err != nil {
			return RuleReviewPlan{}, err
		}
		if _, err := tx.Exec(ctx, `
			UPDATE rule_review_plan
			SET status = 'IN_REVIEW',
			    revision = revision + 1,
			    updated_at = clock_timestamp()
			WHERE plan_id = $1`,
			planID,
		); err != nil {
			return RuleReviewPlan{}, err
		}
		if _, err := tx.Exec(ctx, `
			INSERT INTO rule_review_event (
				plan_id, event_kind, actor, payload
			) VALUES (
				$1, 'AUDIT_DISPOSED', $2, $3::jsonb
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
	decisionPayload := []map[string]string{}
	for _, decision := range decisions {
		decision = RuleReviewDecision{
			TaskID:             strings.TrimSpace(decision.TaskID),
			ExpectedPlanSHA256: strings.TrimSpace(decision.ExpectedPlanSHA256),
			Decision:           strings.ToUpper(strings.TrimSpace(decision.Decision)),
			Reason:             strings.TrimSpace(decision.Reason),
		}
		if decision.TaskID == "" ||
			decision.ExpectedPlanSHA256 != planSHA ||
			(decision.Decision != "APPROVED" && decision.Decision != "REJECTED") {
			return RuleReviewPlan{}, ErrAdminConflict
		}
		var lane string
		tag, err := tx.Exec(ctx, `
			UPDATE rule_review_task
			SET status = $3,
			    decision_reason = $4,
			    reviewed_by = $5,
			    reviewed_at = clock_timestamp()
			WHERE task_id = $1
			  AND plan_id = $2
			  AND status = 'PENDING'`,
			decision.TaskID,
			planID,
			decision.Decision,
			decision.Reason,
			accountID,
		)
		if err != nil {
			return RuleReviewPlan{}, err
		}
		if tag.RowsAffected() != 1 {
			return RuleReviewPlan{}, ErrAdminConflict
		}
		if err := tx.QueryRow(ctx, `
			SELECT lane FROM rule_review_task
			WHERE task_id = $1 AND plan_id = $2`,
			decision.TaskID,
			planID,
		).Scan(&lane); err != nil {
			return RuleReviewPlan{}, err
		}
		if decision.Decision == "APPROVED" &&
			(lane == ruleReviewLaneException || lane == ruleReviewLaneAuto) {
			if err := p.confirmApprovedTaskScopes(
				ctx,
				tx,
				accountID,
				planID,
				decision.TaskID,
				planSHA,
			); err != nil {
				return RuleReviewPlan{}, err
			}
		}
		candidateStatus := decision.Decision
		if lane == ruleReviewLaneSample && decision.Decision == "APPROVED" {
			candidateStatus = "EXCLUDED"
		}
		if lane == ruleReviewLaneAuto && decision.Decision == "APPROVED" {
			candidateStatus = "AUTO_APPROVED"
		}
		if _, err := tx.Exec(ctx, `
			UPDATE rule_extraction_candidate candidate
			SET review_status = $3,
			    reviewed_by = $4,
			    reviewed_at = clock_timestamp()
			FROM rule_review_member member
			WHERE member.plan_id = $1
			  AND member.task_id = $2
			  AND candidate.candidate_id = member.candidate_id`,
			planID,
			decision.TaskID,
			candidateStatus,
			accountID,
		); err != nil {
			return RuleReviewPlan{}, err
		}
		decisionPayload = append(decisionPayload, map[string]string{
			"task_id":  decision.TaskID,
			"decision": decision.Decision,
			"reason":   decision.Reason,
		})
	}
	if err := p.refreshRuleReviewQualityGate(ctx, tx, planID); err != nil {
		return RuleReviewPlan{}, err
	}
	var pending int
	var sampleRejected int
	if err := tx.QueryRow(ctx, `
		SELECT
			COUNT(*) FILTER (
				WHERE lane <> 'AUDIT' AND status = 'PENDING'
			)::int,
			COUNT(*) FILTER (
				WHERE lane = 'SAMPLE' AND status = 'REJECTED'
			)::int
		FROM rule_review_task
		WHERE plan_id = $1`,
		planID,
	).Scan(&pending, &sampleRejected); err != nil {
		return RuleReviewPlan{}, err
	}
	nextStatus := "IN_REVIEW"
	if sampleRejected > 0 {
		nextStatus = "QUALITY_BLOCKED"
	}
	if _, err := tx.Exec(ctx, `
		UPDATE rule_review_plan
		SET revision = revision + 1,
		    status = $2,
		    updated_at = clock_timestamp()
		WHERE plan_id = $1`,
		planID,
		nextStatus,
	); err != nil {
		return RuleReviewPlan{}, err
	}
	if len(decisionPayload) > 0 {
		payload, err := json.Marshal(map[string]any{
			"decisions": decisionPayload,
		})
		if err != nil {
			return RuleReviewPlan{}, err
		}
		if _, err := tx.Exec(ctx, `
			INSERT INTO rule_review_event (
				plan_id, event_kind, actor, payload
			) VALUES (
				$1, 'TASK_DECIDED', $2, $3::jsonb
			)`,
			planID,
			accountID,
			string(payload),
		); err != nil {
			return RuleReviewPlan{}, err
		}
	}
	if err := tx.Commit(ctx); err != nil {
		return RuleReviewPlan{}, err
	}
	if err := p.promoteApprovedRuleReviewCandidates(ctx, accountID, planID); err != nil {
		return RuleReviewPlan{}, err
	}
	if len(signoffs) > 0 {
		if err := p.signRuleReviewCoverage(ctx, accountID, planID, signoffs); err != nil {
			return RuleReviewPlan{}, err
		}
	}
	return p.loadRuleReviewPlanByID(ctx, planID)
}

func (p *PostgresAdmin) confirmApprovedTaskScopes(
	ctx context.Context,
	tx pgx.Tx,
	accountID string,
	planID string,
	taskID string,
	planSHA string,
) error {
	var missing int
	if err := tx.QueryRow(ctx, `
		SELECT COUNT(*)::int
		FROM rule_review_member member
		WHERE member.plan_id = $1
		  AND member.task_id = $2
		  AND NOT EXISTS (
		      SELECT 1
		      FROM rule_scope_verification_member verification_member
		      WHERE verification_member.plan_id = member.plan_id
		        AND verification_member.candidate_id = member.candidate_id
		  )`,
		planID,
		taskID,
	).Scan(&missing); err != nil {
		return err
	}
	if missing > 0 {
		return ErrAdminConflict
	}

	rows, err := tx.Query(ctx, `
		SELECT DISTINCT
		       verification.verification_id,
		       verification.machine_status,
		       verification.dependency_sha256,
		       COALESCE(signoff.conclusion, ''),
		       COALESCE(signoff.dependency_sha256, '')
		FROM rule_review_member member
		JOIN rule_scope_verification_member verification_member
		  ON verification_member.plan_id = member.plan_id
		 AND verification_member.candidate_id = member.candidate_id
		JOIN rule_scope_verification verification
		  ON verification.verification_id =
		     verification_member.verification_id
		LEFT JOIN rule_scope_verification_signoff signoff
		  ON signoff.verification_id = verification.verification_id
		WHERE member.plan_id = $1
		  AND member.task_id = $2
		ORDER BY verification.verification_id`,
		planID,
		taskID,
	)
	if err != nil {
		return err
	}
	type pendingSignoff struct {
		verificationID   string
		dependencySHA256 string
	}
	pending := []pendingSignoff{}
	for rows.Next() {
		var verificationID, machineStatus string
		var dependencySHA256, existingConclusion string
		var existingDependencySHA256 string
		if err := rows.Scan(
			&verificationID,
			&machineStatus,
			&dependencySHA256,
			&existingConclusion,
			&existingDependencySHA256,
		); err != nil {
			rows.Close()
			return err
		}
		needed, err := scopeSignoffNeededForRuleApproval(
			machineStatus,
			existingConclusion,
			existingDependencySHA256,
			dependencySHA256,
		)
		if err != nil {
			rows.Close()
			return err
		}
		if needed {
			pending = append(pending, pendingSignoff{
				verificationID:   verificationID,
				dependencySHA256: dependencySHA256,
			})
		}
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		return err
	}
	rows.Close()

	for _, verification := range pending {
		if _, err := tx.Exec(ctx, `
			INSERT INTO rule_scope_verification_signoff (
				signoff_id, verification_id, plan_id, plan_sha256,
				dependency_sha256, conclusion, notes, reviewed_by
			) VALUES (
				gen_random_uuid(), $1, $2, $3, $4, 'VERIFIED',
				'随具名规则审核一并确认机器预审通过的范围证据',
				$5
			)`,
			verification.verificationID,
			planID,
			planSHA,
			verification.dependencySHA256,
			accountID,
		); err != nil {
			return err
		}
		payload, err := json.Marshal(map[string]any{
			"verification_id":   verification.verificationID,
			"conclusion":        "VERIFIED",
			"confirmation_from": "RULE_APPROVAL",
			"task_id":           taskID,
		})
		if err != nil {
			return err
		}
		if _, err := tx.Exec(ctx, `
			INSERT INTO rule_review_event (
				plan_id, event_kind, actor, reason, payload
			) VALUES (
				$1, 'SCOPE_VERIFICATION_SIGNED', $2,
				'规则批准时一并确认机器预审通过的范围', $3::jsonb
			)`,
			planID,
			accountID,
			string(payload),
		); err != nil {
			return err
		}
	}
	return nil
}

func (p *PostgresAdmin) recordRuleAuditDispositions(
	ctx context.Context,
	tx pgx.Tx,
	accountID string,
	planID string,
	planSHA string,
	dispositions []RuleAuditDisposition,
) ([]byte, error) {
	payload := make([]map[string]string, 0, len(dispositions))
	for _, disposition := range dispositions {
		disposition = RuleAuditDisposition{
			CandidateID: strings.TrimSpace(disposition.CandidateID),
			ExpectedPlanSHA256: strings.TrimSpace(
				disposition.ExpectedPlanSHA256,
			),
			Disposition: strings.ToUpper(strings.TrimSpace(
				disposition.Disposition,
			)),
			Reason: strings.TrimSpace(disposition.Reason),
			CoveredCandidateID: strings.TrimSpace(
				disposition.CoveredCandidateID,
			),
			IdempotencyKey: strings.TrimSpace(disposition.IdempotencyKey),
		}
		if disposition.ExpectedPlanSHA256 != planSHA ||
			validateRuleAuditDisposition(disposition) != nil {
			return nil, ErrAdminConflict
		}
		var batchID, chunkID, findingKind, sourceQuote, findingReason string
		var findingIndex int
		if err := tx.QueryRow(ctx, `
			SELECT candidate.batch_id::text, candidate.chunk_id,
			       candidate.audit_finding_index,
			       finding.value ->> 'kind',
			       finding.value ->> 'source_quote',
			       finding.value ->> 'reason'
			FROM rule_review_member member
			JOIN rule_extraction_candidate candidate
			  ON candidate.candidate_id = member.candidate_id
			JOIN rule_extraction_omission_audit audit
			  ON audit.batch_id = candidate.batch_id
			 AND audit.chunk_id = candidate.chunk_id
			CROSS JOIN LATERAL jsonb_array_elements(audit.findings)
			  WITH ORDINALITY AS finding(value, ordinality)
			WHERE member.plan_id = $1
			  AND member.candidate_id = $2::uuid
			  AND member.lane = 'AUDIT'
			  AND candidate.audit_finding_index IS NOT NULL
			  AND finding.ordinality - 1 = candidate.audit_finding_index`,
			planID,
			disposition.CandidateID,
		).Scan(
			&batchID,
			&chunkID,
			&findingIndex,
			&findingKind,
			&sourceQuote,
			&findingReason,
		); errors.Is(err, pgx.ErrNoRows) {
			return nil, ErrAdminConflict
		} else if err != nil {
			return nil, err
		}
		owner := auditFindingOwner(findingKind)
		if err := validateRuleAuditDispositionForOwner(
			owner,
			disposition.Disposition,
		); err != nil {
			return nil, err
		}
		if err := p.RequireRole(ctx, accountID, owner); err != nil {
			return nil, err
		}
		if disposition.Disposition == "COVERED_BY_RULE" {
			var covered bool
			if err := tx.QueryRow(ctx, `
				SELECT EXISTS (
					SELECT 1
					FROM rule_review_member member
					JOIN rule_extraction_candidate candidate
					  ON candidate.candidate_id = member.candidate_id
					WHERE member.plan_id = $1
					  AND member.candidate_id = $2::uuid
					  AND member.lane IN ('EXCEPTION', 'AUTO')
					  AND candidate.normalized_rule IS NOT NULL
				)`,
				planID,
				disposition.CoveredCandidateID,
			).Scan(&covered); err != nil {
				return nil, err
			}
			if !covered {
				return nil, ErrAdminConflict
			}
		}
		idempotencyKey := disposition.IdempotencyKey
		if idempotencyKey == "" {
			idempotencyKey = strings.Join([]string{
				"audit-disposition",
				planID,
				disposition.CandidateID,
				disposition.Disposition,
			}, ":")
		}
		var resolvedCandidateID any
		if disposition.CoveredCandidateID != "" {
			resolvedCandidateID = disposition.CoveredCandidateID
		}
		tag, err := tx.Exec(ctx, `
			INSERT INTO rule_audit_resolution (
				batch_id, chunk_id, finding_index, finding_kind,
				source_quote, finding_reason, disposition,
				resolution_reason, resolved_candidate_id,
				reviewed_by, idempotency_key
			) VALUES (
				$1::uuid, $2, $3, $4, $5, $6, $7, $8,
				$9::uuid, $10, $11
			)
			ON CONFLICT DO NOTHING`,
			batchID,
			chunkID,
			findingIndex,
			findingKind,
			sourceQuote,
			findingReason,
			disposition.Disposition,
			disposition.Reason,
			resolvedCandidateID,
			accountID,
			idempotencyKey,
		)
		if err != nil {
			return nil, err
		}
		if tag.RowsAffected() == 0 {
			var same bool
			if err := tx.QueryRow(ctx, `
				SELECT EXISTS (
					SELECT 1
					FROM rule_audit_resolution
					WHERE batch_id = $1::uuid
					  AND chunk_id = $2
					  AND finding_index = $3
					  AND disposition = $4
					  AND idempotency_key = $5
				)`,
				batchID,
				chunkID,
				findingIndex,
				disposition.Disposition,
				idempotencyKey,
			).Scan(&same); err != nil {
				return nil, err
			}
			if !same {
				return nil, ErrAdminConflict
			}
		}
		payload = append(payload, map[string]string{
			"candidate_id":         disposition.CandidateID,
			"disposition":          disposition.Disposition,
			"reason":               disposition.Reason,
			"covered_candidate_id": disposition.CoveredCandidateID,
		})
	}
	encoded, err := json.Marshal(map[string]any{
		"dispositions": payload,
	})
	if err != nil {
		return nil, err
	}
	return encoded, nil
}

func (p *PostgresAdmin) EvaluateRuleRelease(
	ctx context.Context,
	planID string,
) (RuleReleaseReadiness, error) {
	plan, err := p.loadRuleReviewPlanByID(ctx, planID)
	if err != nil {
		return RuleReleaseReadiness{}, err
	}
	return plan.Readiness, nil
}

func (p *PostgresAdmin) PublishRuleReview(
	ctx context.Context,
	accountID string,
	planID string,
) (RuleReviewPlan, error) {
	if err := p.RequireRole(ctx, accountID, "RULE_PUBLISHER"); err != nil {
		return RuleReviewPlan{}, err
	}
	plan, err := p.loadRuleReviewPlanByID(ctx, planID)
	if err != nil {
		return RuleReviewPlan{}, err
	}
	if plan.Status == "PUBLISHED" {
		return plan, nil
	}
	if !plan.Readiness.Ready {
		return RuleReviewPlan{}, ErrAdminConflict
	}
	rows, err := p.pool.Query(ctx, `
		SELECT candidate.promoted_rule_id, candidate.promoted_rule_version,
		       rule.review_status,
		       COALESCE(rule.source_evidence->0->>'release_id', '')
		FROM rule_review_task task
		JOIN rule_review_member member
		  ON member.plan_id = task.plan_id
		 AND member.task_id = task.task_id
		JOIN rule_extraction_candidate candidate
		  ON candidate.candidate_id = member.candidate_id
		JOIN rule_version rule
		  ON rule.rule_id = candidate.promoted_rule_id
		 AND rule.version = candidate.promoted_rule_version
		WHERE task.plan_id = $1
		  AND task.lane IN ('EXCEPTION', 'AUTO')
		  AND task.status = 'APPROVED'
		ORDER BY candidate.promoted_rule_id, candidate.promoted_rule_version`,
		planID,
	)
	if err != nil {
		return RuleReviewPlan{}, err
	}
	transitions := []data.RuleTransition{}
	publishedCount := 0
	releaseID := ""
	for rows.Next() {
		var ruleID, ruleStatus, evidenceReleaseID string
		var version int
		if err := rows.Scan(
			&ruleID,
			&version,
			&ruleStatus,
			&evidenceReleaseID,
		); err != nil {
			rows.Close()
			return RuleReviewPlan{}, err
		}
		switch ruleStatus {
		case "REVIEWED":
			if evidenceReleaseID == "" ||
				(releaseID != "" && releaseID != evidenceReleaseID) {
				rows.Close()
				return RuleReviewPlan{}, ErrAdminConflict
			}
			releaseID = evidenceReleaseID
			transitions = append(transitions, data.RuleTransition{
				RuleID:        ruleID,
				Version:       version,
				ExpectedState: "REVIEWED",
				TargetState:   "PUBLISHED",
				Actor:         accountID,
				ReleaseID:     evidenceReleaseID,
			})
		case "PUBLISHED":
			publishedCount++
		default:
			rows.Close()
			return RuleReviewPlan{}, ErrAdminConflict
		}
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		return RuleReviewPlan{}, err
	}
	rows.Close()
	if len(transitions) > 0 {
		if publishedCount > 0 {
			return RuleReviewPlan{}, ErrAdminConflict
		}
		signoffs, err := p.pool.Query(ctx, `
			SELECT rule_type, scope, notes, reviewed_by
			FROM rule_review_coverage_signoff
			WHERE plan_id = $1
			ORDER BY rule_type, scope_key`,
			planID,
		)
		if err != nil {
			return RuleReviewPlan{}, err
		}
		for signoffs.Next() {
			var ruleType, notes, reviewedBy string
			var scope []byte
			if err := signoffs.Scan(
				&ruleType,
				&scope,
				&notes,
				&reviewedBy,
			); err != nil {
				signoffs.Close()
				return RuleReviewPlan{}, err
			}
			if _, err := p.pool.Exec(ctx, `
				INSERT INTO rule_coverage_attestation (
					release_id, rule_type, scope, batch_id,
					source_snapshot_sha256, reviewed_by, notes,
					review_plan_id
				) VALUES (
					$1, $2, $3::jsonb, $4::uuid,
					$5, $6, $7, $8
				)
				ON CONFLICT (release_id, rule_type, scope_key)
				DO NOTHING`,
				releaseID,
				ruleType,
				string(scope),
				plan.BatchID,
				plan.SourceSnapshotSHA256,
				reviewedBy,
				notes,
				plan.PlanID,
			); err != nil {
				signoffs.Close()
				return RuleReviewPlan{}, err
			}
			if _, err := p.pool.Exec(ctx, `
				INSERT INTO rule_coverage (
					release_id, rule_type, scope, status,
					covered_data_sources, notes
				) VALUES (
					$1, $2, $3::jsonb, 'FULL',
					jsonb_build_array('review_plan:' || $4), $5
				)
				ON CONFLICT (release_id, rule_type, scope_key)
				DO NOTHING`,
				releaseID,
				ruleType,
				string(scope),
				plan.PlanID,
				notes,
			); err != nil {
				signoffs.Close()
				return RuleReviewPlan{}, err
			}
		}
		if err := signoffs.Err(); err != nil {
			signoffs.Close()
			return RuleReviewPlan{}, err
		}
		signoffs.Close()
		if err := p.lifecycle.TransitionMany(ctx, transitions); err != nil {
			return RuleReviewPlan{}, ErrAdminConflict
		}
	}
	if releaseID != "" {
		if _, err := p.pool.Exec(ctx, `
		UPDATE release
		SET status = 'PUBLISHED',
		    published_at = COALESCE(published_at, clock_timestamp())
		WHERE release_id = $1
		  AND status = 'STAGING'`,
			releaseID,
		); err != nil {
			return RuleReviewPlan{}, err
		}
	}
	if _, err := p.pool.Exec(ctx, `
		UPDATE rule_review_plan
		SET status = 'PUBLISHED',
		    revision = revision + 1,
		    updated_at = clock_timestamp()
		WHERE plan_id = $1 AND status = 'PASSED'`,
		planID,
	); err != nil {
		return RuleReviewPlan{}, err
	}
	if _, err := p.pool.Exec(ctx, `
		INSERT INTO rule_review_event (
			plan_id, event_kind, actor, payload
		) VALUES (
			$1, 'PLAN_PUBLISHED', $2,
			jsonb_build_object('rule_count', $3::int)
		)`,
		planID,
		accountID,
		len(transitions),
	); err != nil {
		return RuleReviewPlan{}, err
	}
	return p.loadRuleReviewPlanByID(ctx, planID)
}

func (p *PostgresAdmin) promoteApprovedRuleReviewCandidates(
	ctx context.Context,
	accountID string,
	planID string,
) error {
	rows, err := p.pool.Query(ctx, `
		SELECT candidate.candidate_id::text
		FROM rule_review_task task
		JOIN rule_review_member member
		  ON member.plan_id = task.plan_id
		 AND member.task_id = task.task_id
		JOIN rule_extraction_candidate candidate
		  ON candidate.candidate_id = member.candidate_id
		WHERE task.plan_id = $1
		  AND task.lane IN ('EXCEPTION', 'AUTO')
		  AND task.status = 'APPROVED'
		  AND candidate.review_status IN ('APPROVED', 'AUTO_APPROVED')
		ORDER BY candidate.candidate_id`,
		planID,
	)
	if err != nil {
		return err
	}
	candidateIDs := []string{}
	for rows.Next() {
		var candidateID string
		if err := rows.Scan(&candidateID); err != nil {
			rows.Close()
			return err
		}
		candidateIDs = append(candidateIDs, candidateID)
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		return err
	}
	rows.Close()
	for _, candidateID := range candidateIDs {
		ruleID, version, err := p.PromoteCandidate(ctx, accountID, candidateID)
		if err != nil {
			return err
		}
		var ruleStatus string
		if err := p.pool.QueryRow(ctx, `
			SELECT review_status
			FROM rule_version
			WHERE rule_id = $1 AND version = $2`,
			ruleID,
			version,
		).Scan(&ruleStatus); err != nil {
			return err
		}
		if ruleStatus == "DRAFT" {
			if err := p.TransitionRule(
				ctx,
				accountID,
				ruleID,
				version,
				"REVIEWED",
				"",
				"",
			); err != nil {
				return err
			}
		}
	}
	return nil
}

func (p *PostgresAdmin) refreshRuleReviewQualityGate(
	ctx context.Context,
	tx pgx.Tx,
	planID string,
) error {
	_, err := tx.Exec(ctx, `
		UPDATE rule_review_quality_gate gate
		SET sample_size = stats.sample_size,
		    approved_sample_count = stats.approved_count,
		    rejected_sample_count = stats.rejected_count,
		    status = CASE
		        WHEN stats.rejected_count > 0 THEN 'FAILED'
		        WHEN stats.pending_count = 0 THEN 'PASSED'
		        ELSE 'PENDING'
		    END,
		    evaluated_at = CASE
		        WHEN stats.pending_count = 0 OR stats.rejected_count > 0
		        THEN clock_timestamp()
		        ELSE NULL
		    END
		FROM (
			SELECT
				COUNT(*)::int AS sample_size,
				COUNT(*) FILTER (WHERE status = 'APPROVED')::int AS approved_count,
				COUNT(*) FILTER (WHERE status = 'REJECTED')::int AS rejected_count,
				COUNT(*) FILTER (WHERE status = 'PENDING')::int AS pending_count
			FROM rule_review_task
			WHERE plan_id = $1 AND lane = 'SAMPLE'
		) stats
		WHERE gate.plan_id = $1`,
		planID,
	)
	return err
}

func (p *PostgresAdmin) signRuleReviewCoverage(
	ctx context.Context,
	accountID string,
	planID string,
	signoffs []RuleCoverageSignoff,
) error {
	plan, err := p.loadRuleReviewPlanByID(ctx, planID)
	if err != nil {
		return err
	}
	if err := validateRuleCoverageSignoffs(plan, signoffs); err != nil {
		return err
	}
	for _, task := range plan.Tasks {
		if task.Lane != ruleReviewLaneAudit &&
			task.Status == ruleReviewTaskPending {
			return ErrAdminConflict
		}
		if task.Lane == ruleReviewLaneSample && task.Status == "REJECTED" {
			return ErrAdminConflict
		}
	}
	tx, err := p.pool.Begin(ctx)
	if err != nil {
		return err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	for _, signoff := range signoffs {
		ruleType := strings.TrimSpace(signoff.RuleType)
		scopeJSON := strings.TrimSpace(signoff.Scope)
		notes := strings.TrimSpace(signoff.Notes)
		if ruleType == "" || scopeJSON == "" || notes == "" {
			return ErrAdminConflict
		}
		if _, err := tx.Exec(ctx, `
			INSERT INTO rule_review_coverage_signoff (
				plan_id, rule_type, scope, notes, reviewed_by
			) VALUES (
				$1, $2, $3::jsonb, $4, $5
			)
			ON CONFLICT (plan_id, rule_type, scope_key) DO NOTHING`,
			planID,
			ruleType,
			scopeJSON,
			notes,
			accountID,
		); err != nil {
			return err
		}
	}
	var missingCoverage int
	if err := tx.QueryRow(ctx, `
		SELECT COUNT(*)::int
		FROM (
			SELECT DISTINCT rule_type
			FROM rule_review_task
			WHERE plan_id = $1
			  AND lane IN ('EXCEPTION', 'AUTO')
			  AND rule_type <> ''
			EXCEPT
			SELECT DISTINCT rule_type
			FROM rule_review_coverage_signoff
			WHERE plan_id = $1
		) missing`,
		planID,
	).Scan(&missingCoverage); err != nil {
		return err
	}
	if missingCoverage > 0 {
		return ErrAdminConflict
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO rule_review_event (
			plan_id, event_kind, actor, payload
		) VALUES (
			$1, 'COVERAGE_SIGNED', $2,
			jsonb_build_object('signoff_count', $3::int)
		)`,
		planID,
		accountID,
		len(signoffs),
	); err != nil {
		return err
	}
	if _, err := tx.Exec(ctx, `
		UPDATE rule_review_plan
		SET status = 'PASSED',
		    revision = revision + 1,
		    updated_at = clock_timestamp()
		WHERE plan_id = $1`,
		planID,
	); err != nil {
		return err
	}
	return tx.Commit(ctx)
}

type parsedRuleCoverageSignoff struct {
	RuleType string
	Scope    biz.RuleScope
}

// validateRuleCoverageSignoffs prevents a broad province-only declaration from
// standing in for a school charter that was never reviewed. Each hard-rule
// candidate must be covered by a declaration for the same school and scope.
func validateRuleCoverageSignoffs(
	plan RuleReviewPlan,
	signoffs []RuleCoverageSignoff,
) error {
	if len(signoffs) == 0 {
		return ErrAdminConflict
	}
	parsed := make([]parsedRuleCoverageSignoff, 0, len(signoffs))
	for _, signoff := range signoffs {
		ruleType := strings.TrimSpace(signoff.RuleType)
		rawScope := strings.TrimSpace(signoff.Scope)
		if ruleType == "" || rawScope == "" || strings.TrimSpace(signoff.Notes) == "" {
			return ErrAdminConflict
		}
		var scope biz.RuleScope
		if err := json.Unmarshal([]byte(rawScope), &scope); err != nil ||
			scope.UniversityID <= 0 {
			return ErrAdminConflict
		}
		parsed = append(parsed, parsedRuleCoverageSignoff{
			RuleType: ruleType,
			Scope:    scope,
		})
	}

	required := []parsedRuleCoverageSignoff{}
	for _, task := range plan.Tasks {
		if task.Lane != ruleReviewLaneException && task.Lane != ruleReviewLaneAuto {
			continue
		}
		for _, candidate := range task.Members {
			meta, _, err := parseRuleReviewRule(candidate.NormalizedRuleJSON)
			if err != nil {
				return ErrAdminConflict
			}
			var ruleScope biz.RuleScope
			if err := json.Unmarshal(meta.Scope, &ruleScope); err != nil {
				return ErrAdminConflict
			}
			target, ok := coverageTargetForCandidate(
				meta.RuleType,
				ruleScope,
				candidate.ScopeContext,
			)
			if !ok {
				return ErrAdminConflict
			}
			required = append(required, target)
		}
	}
	for _, target := range required {
		covered := false
		for _, signoff := range parsed {
			if signoff.RuleType == target.RuleType &&
				signoff.Scope.UniversityID == target.Scope.UniversityID &&
				signoff.Scope.Covers(target.Scope) {
				covered = true
				break
			}
		}
		if !covered {
			return ErrAdminConflict
		}
	}
	return nil
}

func coverageTargetForCandidate(
	ruleType string,
	ruleScope biz.RuleScope,
	scopeContext *AdminRuleScopeContext,
) (parsedRuleCoverageSignoff, bool) {
	if strings.TrimSpace(ruleType) == "" || scopeContext == nil ||
		scopeContext.UniversityID <= 0 {
		return parsedRuleCoverageSignoff{}, false
	}
	if !ruleScopeMatchesContext(ruleScope, scopeContext) {
		return parsedRuleCoverageSignoff{}, false
	}
	target := biz.RuleScope{
		Province:        scopeContext.Province,
		ApplicationYear: scopeContext.ApplicationYear,
		Category:        scopeContext.Category,
		Batch:           scopeContext.Batch,
		UniversityID:    int(scopeContext.UniversityID),
		MajorGroup:      ruleScope.MajorGroup,
		MajorCode:       ruleScope.MajorCode,
	}
	if target.Province == "" ||
		target.ApplicationYear <= 0 ||
		target.Category == "" ||
		target.Batch == "" {
		return parsedRuleCoverageSignoff{}, false
	}
	return parsedRuleCoverageSignoff{
		RuleType: ruleType,
		Scope:    target,
	}, true
}

func ruleScopeMatchesContext(
	ruleScope biz.RuleScope,
	scopeContext *AdminRuleScopeContext,
) bool {
	if ruleScope.UniversityID != 0 &&
		int64(ruleScope.UniversityID) != scopeContext.UniversityID {
		return false
	}
	return scopeMatchesString(ruleScope.Province, scopeContext.Province) &&
		scopeMatchesInt(ruleScope.ApplicationYear, scopeContext.ApplicationYear) &&
		scopeMatchesString(ruleScope.Category, scopeContext.Category) &&
		scopeMatchesString(ruleScope.Batch, scopeContext.Batch) &&
		scopeMatchesString(ruleScope.MajorGroup, scopeContext.MajorGroup) &&
		scopeMatchesString(ruleScope.MajorCode, scopeContext.MajorCode)
}

func scopeMatchesString(ruleValue, contextValue string) bool {
	return ruleValue == "" || ruleValue == contextValue
}

func scopeMatchesInt(ruleValue, contextValue int) bool {
	return ruleValue == 0 || ruleValue == contextValue
}

func (p *PostgresAdmin) loadRuleReviewPlanByBatch(
	ctx context.Context,
	batchID string,
) (RuleReviewPlan, error) {
	var planID string
	err := p.pool.QueryRow(ctx, `
		SELECT plan_id
		FROM rule_review_plan
		WHERE batch_id = $1::uuid
		ORDER BY created_at DESC, plan_id DESC
		LIMIT 1`,
		batchID,
	).Scan(&planID)
	if errors.Is(err, pgx.ErrNoRows) {
		return RuleReviewPlan{}, ErrAdminNotFound
	}
	if err != nil {
		return RuleReviewPlan{}, err
	}
	return p.loadRuleReviewPlanByID(ctx, planID)
}

func (p *PostgresAdmin) loadRuleReviewPlanByID(
	ctx context.Context,
	planID string,
) (RuleReviewPlan, error) {
	var plan RuleReviewPlan
	var summary []byte
	if err := p.pool.QueryRow(ctx, `
		SELECT plan_id, batch_id::text,
		       source_snapshot_sha256, review_policy_version,
		       plan_sha256, revision, status, summary
		FROM rule_review_plan
		WHERE plan_id = $1`,
		planID,
	).Scan(
		&plan.PlanID,
		&plan.BatchID,
		&plan.SourceSnapshotSHA256,
		&plan.ReviewPolicyVersion,
		&plan.PlanSHA256,
		&plan.Revision,
		&plan.Status,
		&summary,
	); errors.Is(err, pgx.ErrNoRows) {
		return RuleReviewPlan{}, ErrAdminNotFound
	} else if err != nil {
		return RuleReviewPlan{}, err
	}
	var counts map[string]int
	if err := json.Unmarshal(summary, &counts); err != nil {
		return RuleReviewPlan{}, err
	}
	plan.CandidateCount = counts["candidate_count"]
	plan.InformationalCount = counts["informational_count"]
	plan.AutoCount = counts["auto_count"]
	plan.AutoEligibleCount = counts["auto_eligible_count"]
	plan.ExceptionCount = counts["exception_count"]
	plan.SampleCount = counts["sample_count"]
	plan.PatternFamilyCount = counts["pattern_family_count"]
	plan.BindingExceptionClusterCount = counts["binding_exception_cluster_count"]
	plan.ScopeVerificationCount = counts["scope_verification_count"]
	plan.ScopeVerificationPending = counts["scope_verification_pending"]
	plan.ScopeVerificationBlocked = counts["scope_verification_blocked"]
	plan.AutoReviewEnabled = autoReviewPolicyEnabled(plan.ReviewPolicyVersion)
	plan.AutoReviewShadowEnabled = autoReviewShadowEnabled(
		plan.ReviewPolicyVersion,
	)
	rows, err := p.pool.Query(ctx, `
		SELECT task_id, sequence, lane, risk_reason, rule_type,
		       task_key, status, decision_reason,
		       COALESCE(reviewed_by, ''), reviewed_at, member_count
		FROM rule_review_task
		WHERE plan_id = $1
		ORDER BY sequence, task_id`,
		planID,
	)
	if err != nil {
		return RuleReviewPlan{}, err
	}
	for rows.Next() {
		var task RuleReviewTask
		var memberCount int
		if err := rows.Scan(
			&task.TaskID,
			&task.Sequence,
			&task.Lane,
			&task.RiskReason,
			&task.RuleType,
			&task.TaskKey,
			&task.Status,
			&task.DecisionReason,
			&task.ReviewedBy,
			&task.ReviewedAt,
			&memberCount,
		); err != nil {
			rows.Close()
			return RuleReviewPlan{}, err
		}
		plan.Tasks = append(plan.Tasks, task)
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		return RuleReviewPlan{}, err
	}
	rows.Close()

	taskIndex := map[string]int{}
	for index, task := range plan.Tasks {
		taskIndex[task.TaskID] = index
	}
	memberRows, err := p.pool.Query(ctx, `
		SELECT member.task_id, candidate.candidate_id::text,
		       candidate.batch_id::text, COALESCE(candidate.doc_id, ''),
		       COALESCE(candidate.chunk_id, ''), candidate.source_section,
		       candidate.source_text, candidate.source_sha256,
		       candidate.clause_classification,
		       COALESCE(candidate.normalized_rule::text, ''),
		       candidate.compile_status, candidate.compile_reason,
		       candidate.requires_manual_review,
		       COALESCE(candidate.rule_template_id, ''),
		       COALESCE(candidate.rule_binding_id::text, ''),
		       candidate.mapping_summary::text,
		       candidate.review_status, COALESCE(candidate.reviewed_by, ''),
		       candidate.reviewed_at, COALESCE(candidate.promoted_rule_id, ''),
		       COALESCE(candidate.promoted_rule_version, 0), candidate.created_at,
		       COALESCE(candidate.audit_finding_index, -1),
		       COALESCE(audit_finding.kind, ''),
		       COALESCE(audit_finding.source_quote, ''),
		       COALESCE(audit_finding.reason, ''),
		       COALESCE(resolution.disposition, ''),
		       COALESCE(resolution.resolution_reason, ''),
		       COALESCE(resolution.resolved_candidate_id::text, '')
		FROM rule_review_member member
		JOIN rule_extraction_candidate candidate
		  ON candidate.candidate_id = member.candidate_id
			LEFT JOIN LATERAL (
			    SELECT finding.value ->> 'kind' AS kind,
			           finding.value ->> 'source_quote' AS source_quote,
			           finding.value ->> 'reason' AS reason
			    FROM rule_extraction_omission_audit audit
			    CROSS JOIN LATERAL jsonb_array_elements(audit.findings)
			      WITH ORDINALITY AS finding(value, ordinality)
			    WHERE audit.batch_id = candidate.batch_id
			      AND audit.chunk_id = candidate.chunk_id
			      AND candidate.audit_finding_index IS NOT NULL
			      AND finding.ordinality - 1 = candidate.audit_finding_index
			    LIMIT 1
			) audit_finding ON TRUE
		LEFT JOIN rule_audit_resolution resolution
		  ON resolution.batch_id = candidate.batch_id
		 AND resolution.chunk_id = candidate.chunk_id
		 AND resolution.finding_index = candidate.audit_finding_index
		WHERE member.plan_id = $1
		ORDER BY member.sequence, candidate.candidate_id`,
		planID,
	)
	if err != nil {
		return RuleReviewPlan{}, err
	}
	for memberRows.Next() {
		var taskID *string
		var candidate AdminCandidate
		if err := memberRows.Scan(
			&taskID,
			&candidate.CandidateID,
			&candidate.BatchID,
			&candidate.DocID,
			&candidate.ChunkID,
			&candidate.SourceSection,
			&candidate.SourceText,
			&candidate.SourceSHA256,
			&candidate.ClauseClassification,
			&candidate.NormalizedRuleJSON,
			&candidate.CompileStatus,
			&candidate.CompileReason,
			&candidate.RequiresManualReview,
			&candidate.RuleTemplateID,
			&candidate.RuleBindingID,
			&candidate.MappingSummaryJSON,
			&candidate.ReviewStatus,
			&candidate.ReviewedBy,
			&candidate.ReviewedAt,
			&candidate.PromotedRuleID,
			&candidate.PromotedRuleVersion,
			&candidate.CreatedAt,
			&candidate.AuditFindingIndex,
			&candidate.AuditFindingKind,
			&candidate.AuditFindingQuote,
			&candidate.AuditFindingReason,
			&candidate.AuditDisposition,
			&candidate.AuditDispositionReason,
			&candidate.AuditResolvedCandidateID,
		); err != nil {
			memberRows.Close()
			return RuleReviewPlan{}, err
		}
		if taskID != nil {
			if index, ok := taskIndex[*taskID]; ok {
				plan.Tasks[index].Members = append(plan.Tasks[index].Members, candidate)
				if plan.Tasks[index].PatternFamilyID == "" {
					meta, _, parseErr := parseRuleReviewRule(
						candidate.NormalizedRuleJSON,
					)
					if parseErr == nil {
						plan.Tasks[index].PatternFamilyID =
							rulePatternFamilyID(meta)
					}
				}
			}
		}
	}
	if err := memberRows.Err(); err != nil {
		memberRows.Close()
		return RuleReviewPlan{}, err
	}
	memberRows.Close()
	members := []AdminCandidate{}
	for taskIndex := range plan.Tasks {
		members = append(members, plan.Tasks[taskIndex].Members...)
	}
	contexts, err := p.loadRuleScopeContexts(ctx, members)
	if err != nil {
		return RuleReviewPlan{}, err
	}
	for taskIndex := range plan.Tasks {
		for memberIndex := range plan.Tasks[taskIndex].Members {
			candidate := &plan.Tasks[taskIndex].Members[memberIndex]
			candidate.ScopeContext = contexts[candidate.CandidateID]
		}
	}
	if err := p.loadRuleScopeVerifications(ctx, planID, &plan); err != nil {
		return RuleReviewPlan{}, err
	}
	signoffs, err := p.loadRuleReviewSignoffs(ctx, planID)
	if err != nil {
		return RuleReviewPlan{}, err
	}
	if err := p.loadRuleOmissionAuditStatus(
		ctx,
		plan.BatchID,
		&plan,
	); err != nil {
		return RuleReviewPlan{}, err
	}
	clusters, err := p.ListBindingExceptionClusters(ctx, plan.BatchID)
	if err != nil {
		return RuleReviewPlan{}, err
	}
	plan.BindingExceptionClusters = clusters
	plan.Readiness = evaluateRuleRelease(plan, signoffs)
	return plan, nil
}

func (p *PostgresAdmin) loadRuleOmissionAuditStatus(
	ctx context.Context,
	batchID string,
	plan *RuleReviewPlan,
) error {
	var totalAudits, totalFindings, unresolvedFindings, emptyBlockingAudits int
	if err := p.pool.QueryRow(ctx, `
		SELECT
			(SELECT count(*)::int
			 FROM rule_extraction_omission_audit
			 WHERE batch_id = $1::uuid),
			(SELECT COALESCE(sum(jsonb_array_length(findings)), 0)::int
			 FROM rule_extraction_omission_audit
			 WHERE batch_id = $1::uuid),
			(SELECT count(*)::int
			 FROM rule_extraction_omission_audit audit
			 CROSS JOIN LATERAL jsonb_array_elements(audit.findings)
			   WITH ORDINALITY AS finding(value, ordinality)
			 LEFT JOIN rule_audit_resolution resolution
			   ON resolution.batch_id = audit.batch_id
			  AND resolution.chunk_id = audit.chunk_id
			  AND resolution.finding_index = finding.ordinality - 1
			 WHERE audit.batch_id = $1::uuid
			   AND resolution.batch_id IS NULL),
			(SELECT count(*)::int
			 FROM rule_extraction_omission_audit
			 WHERE batch_id = $1::uuid
			   AND status <> 'COMPLETE'
			   AND jsonb_array_length(findings) = 0)`,
		batchID,
	).Scan(
		&totalAudits,
		&totalFindings,
		&unresolvedFindings,
		&emptyBlockingAudits,
	); err != nil {
		return err
	}
	plan.OmissionAuditStatus = ruleOmissionAuditStatus(
		totalAudits,
		unresolvedFindings,
		emptyBlockingAudits,
	)
	plan.AuditFindingCount = totalFindings
	plan.AuditUnresolvedCount = unresolvedFindings
	return nil
}

func (p *PostgresAdmin) loadRuleReviewSignoffs(
	ctx context.Context,
	planID string,
) ([]RuleCoverageSignoff, error) {
	rows, err := p.pool.Query(ctx, `
		SELECT rule_type, scope::text, notes
		FROM rule_review_coverage_signoff
		WHERE plan_id = $1
		ORDER BY rule_type, scope_key`,
		planID,
	)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	signoffs := []RuleCoverageSignoff{}
	for rows.Next() {
		var signoff RuleCoverageSignoff
		if err := rows.Scan(&signoff.RuleType, &signoff.Scope, &signoff.Notes); err != nil {
			return nil, err
		}
		signoffs = append(signoffs, signoff)
	}
	return signoffs, rows.Err()
}

func ruleReviewMachineDecision(task RuleReviewTask) string {
	switch task.Lane {
	case ruleReviewLaneAuto:
		if task.Status == "APPROVED" {
			return "AUTO_ELIGIBLE"
		}
		return "EXCEPTION"
	case ruleReviewLaneException:
		if strings.HasPrefix(task.RiskReason, "COMPILE_") ||
			task.RiskReason == "NORMALIZED_RULE_INVALID" ||
			task.RiskReason == "NORMALIZED_RULE_INCOMPLETE" ||
			task.RiskReason == "NORMALIZED_RULE_MISSING" {
			return "BLOCKED"
		}
		return "EXCEPTION"
	case ruleReviewLaneSample:
		if strings.HasPrefix(task.RiskReason, "COMPILE_") {
			return "BLOCKED"
		}
		return "INFORMATIONAL"
	default:
		return "INFORMATIONAL"
	}
}
