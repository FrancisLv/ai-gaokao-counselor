package gateway

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"slices"
	"sort"
	"strings"
	"time"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
)

type CharterRuleSetStore interface {
	ListAvailableCharterRuleProvinces(
		context.Context,
		string,
		string,
		string,
	) ([]string, error)
	GetLatestCharterRuleSet(
		context.Context,
		string,
		string,
		string,
	) (*CharterRuleSet, error)
	ApproveCharterRuleSet(
		context.Context,
		string,
		CharterRuleSetApprovalInput,
	) (CharterRuleSet, error)
	GetCharterRuleSetReadiness(
		context.Context,
		string,
		string,
	) (CharterRuleSetReadiness, error)
	PublishCharterRuleSet(
		context.Context,
		string,
		string,
	) (CharterRuleSetReadiness, error)
	ReviewCharterRuleSetHighRisk(
		context.Context,
		string,
		CharterRuleHighRiskReviewInput,
	) (CharterRuleHighRiskReview, error)
	ActivateCharterRuleSetProvince(
		context.Context,
		string,
		string,
		string,
		string,
	) (CharterRuleSetReadiness, error)
	SuspendCharterRuleSetProvince(
		context.Context,
		string,
		string,
		string,
		string,
	) (CharterRuleSetReadiness, error)
	ListCharterRuleSetViews(
		context.Context,
		string,
		CharterRuleSetViewFilter,
	) (CharterRuleSetViewList, error)
	GetCharterRuleSetProvinceView(
		context.Context,
		string,
		string,
		string,
	) (CharterRuleSetProvinceDetail, error)
	ConfirmCharterRuleSetView(
		context.Context,
		string,
		CharterRuleSetViewConfirmationInput,
	) (CharterRuleSetViewConfirmation, error)
	ConfirmCharterSpecialPlanNotOffered(
		context.Context,
		string,
		CharterSpecialPlanNotOfferedConfirmationInput,
	) (CharterSpecialPlanNotOfferedConfirmationResult, error)
}

type CharterRuleSet struct {
	RuleSetID         string    `json:"rule_set_id"`
	BatchID           string    `json:"batch_id"`
	DocID             string    `json:"doc_id"`
	Revision          int       `json:"revision"`
	Status            string    `json:"status"`
	SelectedProvinces []string  `json:"selected_provinces"`
	RuleCount         int       `json:"rule_count"`
	AdvisoryCount     int       `json:"advisory_count"`
	RulesSHA256       string    `json:"rules_sha256"`
	ApprovedBy        string    `json:"approved_by"`
	ApprovedAt        time.Time `json:"approved_at"`
	ErrorMessage      string    `json:"error_message"`
}

type CharterRuleSetApprovalInput struct {
	BatchID           string
	DocID             string
	SelectedProvinces []string
}

type CharterRuleSetProvinceReadiness struct {
	Province                    string   `json:"province"`
	ApplicationYear             int      `json:"application_year"`
	ProjectionCount             int      `json:"projection_count"`
	NotApplicableCount          int      `json:"not_applicable_count"`
	UnsupportedSpecialPlanCount int      `json:"unsupported_special_plan_count"`
	SpecialPlanNotMatchedCount  int      `json:"special_plan_not_matched_count"`
	CleanCount                  int      `json:"clean_count"`
	HighRiskCount               int      `json:"high_risk_count"`
	HighRiskPassedCount         int      `json:"high_risk_passed_count"`
	ExceptionCount              int      `json:"exception_count"`
	PendingCount                int      `json:"pending_count"`
	StaleCount                  int      `json:"stale_count"`
	SamplePassedCount           int      `json:"sample_passed_count"`
	SamplePendingCount          int      `json:"sample_pending_count"`
	SampleFailedCount           int      `json:"sample_failed_count"`
	ActivationStatus            string   `json:"activation_status"`
	AdapterVersion              string   `json:"adapter_version"`
	AdapterSHA256               string   `json:"adapter_sha256"`
	PlanSnapshotSHA256          string   `json:"plan_snapshot_sha256"`
	ReadyForPublish             bool     `json:"ready_for_publish"`
	ReadyForActivation          bool     `json:"ready_for_activation"`
	BlockingReasons             []string `json:"blocking_reasons"`
}

type CharterRuleHighRiskReviewInput struct {
	RuleSetID               string
	ExecutionSnapshotSHA256 string
	Rationale               string
	IdempotencyKey          string
}

type CharterRuleHighRiskReview struct {
	ReviewGroupID           string    `json:"review_group_id"`
	RuleSetID               string    `json:"rule_set_id"`
	ExecutionSnapshotSHA256 string    `json:"execution_snapshot_sha256"`
	HighRiskSHA256          string    `json:"high_risk_sha256"`
	TemplateIDs             []string  `json:"template_ids"`
	ReviewStatus            string    `json:"review_status"`
	Rationale               string    `json:"rationale"`
	ReviewedBy              string    `json:"reviewed_by"`
	ReviewedAt              time.Time `json:"reviewed_at"`
}

func beginRuleGovernanceTx(
	ctx context.Context,
	p *PostgresAdmin,
) (pgx.Tx, error) {
	return p.pool.BeginTx(
		ctx,
		pgx.TxOptions{
			IsoLevel:   pgx.RepeatableRead,
			AccessMode: pgx.ReadWrite,
		},
	)
}

type CharterRuleSetReadiness struct {
	RuleSetID               string                            `json:"rule_set_id"`
	Status                  string                            `json:"status"`
	Legacy                  bool                              `json:"legacy"`
	PublishReady            bool                              `json:"publish_ready"`
	ApprovalValid           bool                              `json:"approval_valid"`
	ApprovalSnapshotSHA256  string                            `json:"approval_snapshot_sha256"`
	BlockingReasons         []string                          `json:"blocking_reasons"`
	Provinces               []CharterRuleSetProvinceReadiness `json:"provinces"`
	ViewConfirmed           bool                              `json:"view_confirmed"`
	ViewConfirmedBy         string                            `json:"view_confirmed_by"`
	ViewConfirmedAt         *time.Time                        `json:"view_confirmed_at"`
	ExecutionSnapshotSHA256 string                            `json:"execution_snapshot_sha256"`
}

var ErrCharterRuleSetViewConfirmationRequired = errors.New(
	"RULE_SET_VIEW_CONFIRMATION_REQUIRED",
)

type charterRuleCandidate struct {
	CandidateID             string
	CompileStatus           string
	RequiresManual          bool
	RuleTemplateID          string
	NormalizedRule          string
	SemanticRuleID          string
	SemanticIdentitySHA256  string
	SemanticIdentityVersion string
}

func (p *PostgresAdmin) ListAvailableCharterRuleProvinces(
	ctx context.Context,
	accountID string,
	batchID string,
	docID string,
) ([]string, error) {
	if err := p.RequireRole(ctx, accountID, "RULE_REVIEWER"); err != nil {
		return nil, err
	}
	revisionID, err := charterRuleSetRevisionID(docID)
	if err != nil {
		return nil, ErrAdminConflict
	}
	_ = batchID
	rows, err := p.pool.Query(ctx, `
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
		return nil, err
	}
	defer rows.Close()
	result := []string{}
	for rows.Next() {
		var province string
		if err := rows.Scan(&province); err != nil {
			return nil, err
		}
		result = append(result, province)
	}
	return result, rows.Err()
}

func (p *PostgresAdmin) GetLatestCharterRuleSet(
	ctx context.Context,
	accountID string,
	batchID string,
	docID string,
) (*CharterRuleSet, error) {
	if err := p.RequireRole(ctx, accountID, "RULE_REVIEWER"); err != nil {
		return nil, err
	}
	ruleSet, err := p.loadLatestCharterRuleSet(ctx, batchID, docID)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	return &ruleSet, nil
}

func (p *PostgresAdmin) ApproveCharterRuleSet(
	ctx context.Context,
	accountID string,
	input CharterRuleSetApprovalInput,
) (CharterRuleSet, error) {
	if err := p.RequireRole(ctx, accountID, "RULE_REVIEWER"); err != nil {
		return CharterRuleSet{}, err
	}
	input.BatchID = strings.TrimSpace(input.BatchID)
	input.DocID = strings.TrimSpace(input.DocID)
	input.SelectedProvinces = normalizedRuleSetProvinces(input.SelectedProvinces)
	if input.BatchID == "" || input.DocID == "" ||
		len(input.SelectedProvinces) == 0 {
		return CharterRuleSet{}, ErrAdminConflict
	}
	tx, err := beginRuleGovernanceTx(ctx, p)
	if err != nil {
		return CharterRuleSet{}, err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	var lockedBatchID string
	if err := tx.QueryRow(ctx, `
		SELECT batch_id::text
		FROM rule_extraction_batch
		WHERE batch_id = $1::uuid
		FOR UPDATE`,
		input.BatchID,
	).Scan(&lockedBatchID); errors.Is(err, pgx.ErrNoRows) {
		return CharterRuleSet{}, ErrAdminNotFound
	} else if err != nil {
		return CharterRuleSet{}, err
	}
	readinessFacts, err := loadCharterRuleReadiness(
		ctx,
		tx,
		input.BatchID,
		input.DocID,
		charterRuleReadinessOptions{
			ApprovalRequested: true,
			SelectedProvinces: input.SelectedProvinces,
		},
	)
	if err != nil {
		return CharterRuleSet{}, err
	}
	readiness := evaluateCharterRuleReadiness(readinessFacts)
	if !readiness.CanApproveRuleSet || readinessFacts.Coverage == nil {
		return CharterRuleSet{}, ErrAdminConflict
	}

	rows, err := tx.Query(ctx, `
		SELECT candidate.candidate_id::text,
		       candidate.compile_status,
		       candidate.requires_manual_review,
		       COALESCE(candidate.rule_template_id, ''),
		       COALESCE(candidate.normalized_rule::text, ''),
		       COALESCE(semantic.semantic_rule_id, ''),
		       COALESCE(semantic.semantic_identity_sha256::text, ''),
		       COALESCE(
		           semantic.semantic_identity_version,
		           'semantic-rules-v1'
		       )
		FROM rule_extraction_candidate candidate
		LEFT JOIN rule_extraction_semantic_member semantic_member
		  ON semantic_member.batch_id = candidate.batch_id
		 AND semantic_member.candidate_id = candidate.candidate_id
		 AND semantic_member.active
		LEFT JOIN rule_extraction_semantic_rule semantic
		  ON semantic.batch_id = semantic_member.batch_id
		 AND semantic.semantic_rule_id = semantic_member.semantic_rule_id
		 AND semantic.status = 'CURRENT'
		WHERE candidate.batch_id = $1::uuid
		  AND candidate.doc_id = $2
		  AND candidate.clause_classification = 'HARD_REQUIREMENT'
		  AND candidate.review_status <> 'REJECTED'
		  AND NOT EXISTS (
		      SELECT 1
		      FROM rule_extraction_candidate_revision candidate_revision
		      WHERE candidate_revision.supersedes_candidate_id =
		            candidate.candidate_id
		  )
		  AND (
		      semantic.representative_candidate_id IS NULL
		      OR semantic.representative_candidate_id =
		         candidate.candidate_id
		  )
		ORDER BY candidate.candidate_id
		FOR UPDATE OF candidate`,
		input.BatchID,
		input.DocID,
	)
	if err != nil {
		return CharterRuleSet{}, err
	}
	candidates := []charterRuleCandidate{}
	for rows.Next() {
		var candidate charterRuleCandidate
		if err := rows.Scan(
			&candidate.CandidateID,
			&candidate.CompileStatus,
			&candidate.RequiresManual,
			&candidate.RuleTemplateID,
			&candidate.NormalizedRule,
			&candidate.SemanticRuleID,
			&candidate.SemanticIdentitySHA256,
			&candidate.SemanticIdentityVersion,
		); err != nil {
			rows.Close()
			return CharterRuleSet{}, err
		}
		if candidate.CompileStatus != "PENDING" &&
			candidate.CompileStatus != "VALID" {
			rows.Close()
			return CharterRuleSet{}, ErrAdminConflict
		}
		if candidate.RequiresManual ||
			strings.TrimSpace(candidate.RuleTemplateID) == "" {
			rows.Close()
			return CharterRuleSet{}, ErrAdminConflict
		}
		candidates = append(candidates, candidate)
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		return CharterRuleSet{}, err
	}
	rows.Close()
	if len(candidates) == 0 {
		return CharterRuleSet{}, ErrAdminConflict
	}

	var currentRevision int
	if err := tx.QueryRow(ctx, `
		SELECT COALESCE(MAX(revision), 0)
		FROM charter_rule_set
		WHERE batch_id = $1::uuid AND doc_id = $2`,
		input.BatchID,
		input.DocID,
	).Scan(&currentRevision); err != nil {
		return CharterRuleSet{}, err
	}
	ruleSetID := uuid.NewString()
	rulesHash := charterRuleSetHash(candidates, input.SelectedProvinces)
	advisoriesHash := charterEligibilityAdvisoriesHash(
		readinessFacts.Advisories,
		input.SelectedProvinces,
	)
	scopeDependencies := []string{}
	for _, candidate := range readinessFacts.Candidates {
		if candidate.ClauseClassification != "HARD_REQUIREMENT" ||
			candidate.ReviewStatus == "REJECTED" ||
			!candidate.SemanticRepresentative {
			continue
		}
		if dependency := charterScopeDependencySHA256(
			candidate.ScopeCompilation,
		); dependency != "" {
			scopeDependencies = append(scopeDependencies, dependency)
		}
	}
	sort.Strings(scopeDependencies)
	approvalSnapshot := charterApprovalSnapshotHash(
		readinessFacts,
		scopeDependencies,
		rulesHash,
		advisoriesHash,
		input.SelectedProvinces,
	)
	if _, err := tx.Exec(ctx, `
		UPDATE charter_rule_set
		SET status = 'STALE',
		    updated_at = clock_timestamp()
		WHERE batch_id = $1::uuid
		  AND doc_id = $2
		  AND status <> 'STALE'`,
		input.BatchID,
		input.DocID,
	); err != nil {
		return CharterRuleSet{}, err
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO charter_rule_set (
			rule_set_id, batch_id, doc_id, revision, status,
			selected_provinces, rule_count, advisory_count, rules_sha256,
			source_snapshot_sha256, approved_by
		) VALUES (
			$1::uuid, $2::uuid, $3, $4, 'PROJECTING',
			$5, $6, $7, $8, $9, $10
		)`,
		ruleSetID,
		input.BatchID,
		input.DocID,
		currentRevision+1,
		input.SelectedProvinces,
		len(candidates),
		approvedCharterEligibilityAdvisoryCount(readinessFacts.Advisories),
		rulesHash,
		readinessFacts.Coverage.SourceSnapshotSHA256,
		accountID,
	); err != nil {
		return CharterRuleSet{}, err
	}
	for _, candidate := range candidates {
		if _, err := tx.Exec(ctx, `
			INSERT INTO charter_rule_set_candidate (
				rule_set_id, candidate_id
			) VALUES ($1::uuid, $2::uuid)`,
			ruleSetID,
			candidate.CandidateID,
		); err != nil {
			return CharterRuleSet{}, err
		}
	}
	if err := createEligibilityAdvisoryPublications(
		ctx,
		tx,
		ruleSetID,
		input.BatchID,
		input.DocID,
		input.SelectedProvinces,
		readinessFacts.Advisories,
	); err != nil {
		return CharterRuleSet{}, err
	}
	coverageStats, err := json.Marshal(readinessFacts.Coverage)
	if err != nil {
		return CharterRuleSet{}, err
	}
	scopeDependencyJSON, err := json.Marshal(scopeDependencies)
	if err != nil {
		return CharterRuleSet{}, err
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO charter_rule_set_approval_attestation (
			rule_set_id, batch_id, doc_id, revision_id,
			review_attestation_id, extraction_contract_version,
			extraction_version, prompt_key, prompt_version,
			schema_key, schema_version, unitization_version,
			hard_cue_inventory_version, source_snapshot_sha256,
			unit_snapshot_sha256, coverage_ledger_sha256,
			evidence_set_sha256, parse_quality_snapshot_sha256,
			coverage_stats, scope_dependency_sha256,
			rules_sha256, advisories_sha256,
			approval_snapshot_sha256,
			selected_provinces, approved_by
		) VALUES (
			$1::uuid, $2::uuid, $3, $4::uuid, $5::uuid, $6,
			$7, $8, $9, $10, $11, $12, $13, $14, $15, $16,
			$17, $18, $19::jsonb, $20::jsonb, $21, $22, $23, $24,
			$25
		)`,
		ruleSetID,
		input.BatchID,
		input.DocID,
		readinessFacts.RevisionID,
		readinessFacts.ReviewAttestation.AttestationID,
		readinessFacts.ContractVersion,
		readinessFacts.ExtractionVersion,
		readinessFacts.PromptKey,
		readinessFacts.PromptVersion,
		readinessFacts.SchemaKey,
		readinessFacts.SchemaVersion,
		readinessFacts.Coverage.UnitizationVersion,
		readinessFacts.Coverage.HardCueInventoryVersion,
		readinessFacts.Coverage.SourceSnapshotSHA256,
		readinessFacts.Coverage.UnitSnapshotSHA256,
		readinessFacts.Coverage.LedgerSHA256,
		readinessFacts.EvidenceSetSHA256,
		charterParseQualitySnapshotHash(readinessFacts.ParseQuality),
		string(coverageStats),
		string(scopeDependencyJSON),
		rulesHash,
		advisoriesHash,
		approvalSnapshot,
		input.SelectedProvinces,
		accountID,
	); err != nil {
		return CharterRuleSet{}, err
	}
	if _, err := tx.Exec(ctx, `
		UPDATE rule_extraction_candidate
		SET review_status = 'APPROVED',
		    reviewed_by = $3,
		    reviewed_at = clock_timestamp()
		WHERE batch_id = $1::uuid
		  AND doc_id = $2
		  AND candidate_id IN (
		      SELECT candidate_id
		      FROM charter_rule_set_candidate
		      WHERE rule_set_id = $4::uuid
		  )`,
		input.BatchID,
		input.DocID,
		accountID,
		ruleSetID,
	); err != nil {
		return CharterRuleSet{}, err
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO charter_rule_projection_job (rule_set_id)
		VALUES ($1::uuid)`,
		ruleSetID,
	); err != nil {
		return CharterRuleSet{}, err
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO rule_extraction_document_review (
			batch_id, doc_id, status, completed_by, completed_at
		) VALUES (
			$1::uuid, $2, 'COMPLETED', $3, clock_timestamp()
		)
		ON CONFLICT (batch_id, doc_id) DO UPDATE SET
			status = 'COMPLETED',
			completed_by = EXCLUDED.completed_by,
			completed_at = clock_timestamp(),
			updated_at = clock_timestamp()`,
		input.BatchID,
		input.DocID,
		accountID,
	); err != nil {
		return CharterRuleSet{}, err
	}
	if err := tx.Commit(ctx); err != nil {
		return CharterRuleSet{}, err
	}
	ruleSet, err := p.loadLatestCharterRuleSet(ctx, input.BatchID, input.DocID)
	if err != nil {
		return CharterRuleSet{}, err
	}
	return ruleSet, nil
}

func (p *PostgresAdmin) loadLatestCharterRuleSet(
	ctx context.Context,
	batchID string,
	docID string,
) (CharterRuleSet, error) {
	var item CharterRuleSet
	err := p.pool.QueryRow(ctx, `
		SELECT rule_set_id::text, batch_id::text, doc_id, revision,
		       status, selected_provinces, rule_count, advisory_count,
		       rules_sha256,
		       approved_by, approved_at, error_message
		FROM charter_rule_set
		WHERE batch_id = $1::uuid AND doc_id = $2
		ORDER BY revision DESC
		LIMIT 1`,
		batchID,
		docID,
	).Scan(
		&item.RuleSetID,
		&item.BatchID,
		&item.DocID,
		&item.Revision,
		&item.Status,
		&item.SelectedProvinces,
		&item.RuleCount,
		&item.AdvisoryCount,
		&item.RulesSHA256,
		&item.ApprovedBy,
		&item.ApprovedAt,
		&item.ErrorMessage,
	)
	return item, err
}

func (p *PostgresAdmin) loadCharterRuleSetByID(
	ctx context.Context,
	ruleSetID string,
) (CharterRuleSet, error) {
	return loadCharterRuleSetByIDWithQuerier(ctx, p.pool, ruleSetID)
}

func loadCharterRuleSetByIDWithQuerier(
	ctx context.Context,
	q charterSnapshotQuerier,
	ruleSetID string,
) (CharterRuleSet, error) {
	var item CharterRuleSet
	err := q.QueryRow(ctx, `
		SELECT rule_set_id::text, batch_id::text, doc_id, revision,
		       status, selected_provinces, rule_count, advisory_count,
		       rules_sha256,
		       approved_by, approved_at, error_message
		FROM charter_rule_set
		WHERE rule_set_id = $1::uuid`,
		ruleSetID,
	).Scan(
		&item.RuleSetID,
		&item.BatchID,
		&item.DocID,
		&item.Revision,
		&item.Status,
		&item.SelectedProvinces,
		&item.RuleCount,
		&item.AdvisoryCount,
		&item.RulesSHA256,
		&item.ApprovedBy,
		&item.ApprovedAt,
		&item.ErrorMessage,
	)
	return item, err
}

func (p *PostgresAdmin) GetCharterRuleSetReadiness(
	ctx context.Context,
	accountID string,
	ruleSetID string,
) (CharterRuleSetReadiness, error) {
	if err := p.RequireAdmin(ctx, accountID); err != nil {
		return CharterRuleSetReadiness{}, err
	}
	ruleSet, err := p.loadCharterRuleSetByID(ctx, ruleSetID)
	if errors.Is(err, pgx.ErrNoRows) {
		return CharterRuleSetReadiness{}, ErrAdminNotFound
	}
	if err != nil {
		return CharterRuleSetReadiness{}, err
	}
	return p.charterRuleSetReadiness(ctx, ruleSet)
}

func (p *PostgresAdmin) charterRuleSetReadiness(
	ctx context.Context,
	ruleSet CharterRuleSet,
) (CharterRuleSetReadiness, error) {
	rows, err := p.pool.Query(ctx, `
		SELECT selected.province,
		       COALESCE(MIN(binding.application_year), 0)::int,
		       COUNT(binding.binding_id) FILTER (
		           WHERE binding.quality_status NOT IN (
		               'NOT_APPLICABLE',
		               'UNSUPPORTED_SPECIAL_PLAN'
		           )
		       )::int,
		       COUNT(binding.binding_id) FILTER (
		           WHERE binding.quality_status = 'NOT_APPLICABLE'
		       )::int,
		       COUNT(binding.binding_id) FILTER (
		           WHERE binding.quality_status =
		                 'UNSUPPORTED_SPECIAL_PLAN'
		       )::int,
		       COUNT(binding.binding_id) FILTER (
		           WHERE binding.quality_status =
		                 'UNSUPPORTED_SPECIAL_PLAN'
		             AND binding.notes->>'special_plan_match_status' =
		                 'NOT_FOUND'
		       )::int,
		       COUNT(*) FILTER (
		           WHERE binding.quality_status = 'CLEAN'
		       )::int,
		       COUNT(*) FILTER (
		           WHERE binding.quality_status = 'HIGH_RISK'
		       )::int,
		       COUNT(*) FILTER (
		           WHERE binding.quality_status = 'EXCEPTION'
		       )::int,
		       COUNT(*) FILTER (
		           WHERE binding.quality_status = 'PENDING'
		       )::int,
		       COUNT(*) FILTER (
		           WHERE binding.quality_status = 'STALE'
		       )::int,
		       COUNT(*) FILTER (
		           WHERE binding.sample_status = 'PASSED'
		       )::int,
		       COUNT(*) FILTER (
		           WHERE binding.sample_status = 'PENDING'
		       )::int,
		       COUNT(*) FILTER (
		           WHERE binding.sample_status = 'FAILED'
		       )::int,
		       CASE WHEN EXISTS (
		           SELECT 1
		           FROM rule_province_activation activation
		           WHERE activation.province = selected.province
		             AND $2::text = ANY(activation.rule_set_ids)
		             AND activation.status = 'ACTIVE'
		             AND activation.data_revision_set_id =
		                 admission_data_province_revision_set_id(
		                     activation.province,
		                     activation.application_year
		                 )
		       ) THEN 'ACTIVE' ELSE 'PENDING' END,
		       COALESCE(MAX(binding.adapter_version), ''),
		       COALESCE(MAX(binding.adapter_sha256), ''),
		       COALESCE(MAX(binding.plan_snapshot_sha256), '')
		FROM (
		    SELECT unnest($1::text[]) AS province
		) selected
		LEFT JOIN rule_template_plan_binding binding
		  ON binding.rule_set_id = $2::uuid
		 AND binding.province = selected.province
		 AND binding.data_revision_id = (
		     SELECT current.revision_id
		     FROM admission_data_current_revision current
		     WHERE current.province = binding.province
		       AND current.application_year =
		           binding.application_year
		       AND current.category = binding.category
		       AND current.batch = binding.batch
		 )
		GROUP BY selected.province
		ORDER BY selected.province`,
		ruleSet.SelectedProvinces,
		ruleSet.RuleSetID,
	)
	if err != nil {
		return CharterRuleSetReadiness{}, err
	}
	defer rows.Close()
	readiness := CharterRuleSetReadiness{
		RuleSetID: ruleSet.RuleSetID,
		Status:    ruleSet.Status,
		Provinces: []CharterRuleSetProvinceReadiness{},
	}
	publishReady := true
	for rows.Next() {
		var item CharterRuleSetProvinceReadiness
		if err := rows.Scan(
			&item.Province,
			&item.ApplicationYear,
			&item.ProjectionCount,
			&item.NotApplicableCount,
			&item.UnsupportedSpecialPlanCount,
			&item.SpecialPlanNotMatchedCount,
			&item.CleanCount,
			&item.HighRiskCount,
			&item.ExceptionCount,
			&item.PendingCount,
			&item.StaleCount,
			&item.SamplePassedCount,
			&item.SamplePendingCount,
			&item.SampleFailedCount,
			&item.ActivationStatus,
			&item.AdapterVersion,
			&item.AdapterSHA256,
			&item.PlanSnapshotSHA256,
		); err != nil {
			return CharterRuleSetReadiness{}, err
		}
		applyCharterProvinceReadiness(&item)
		if !item.ReadyForPublish {
			publishReady = false
		}
		readiness.Provinces = append(readiness.Provinces, item)
	}
	if err := rows.Err(); err != nil {
		return CharterRuleSetReadiness{}, err
	}
	if ruleSet.Status == "PUBLISHED" {
		publishReady = true
	}
	readiness.PublishReady = publishReady
	readiness.BlockingReasons = []string{}
	if !publishReady {
		readiness.BlockingReasons = append(
			readiness.BlockingReasons,
			"PROVINCE_PROJECTION_NOT_READY",
		)
	}
	legacy, approvalValid, approvalSnapshot, err :=
		p.charterRuleSetApprovalState(ctx, ruleSet)
	if err != nil {
		return CharterRuleSetReadiness{}, err
	}
	readiness.Legacy = legacy
	readiness.ApprovalValid = approvalValid
	readiness.ApprovalSnapshotSHA256 = approvalSnapshot
	// Published rule sets are immutable and carried into later runtime
	// releases. Their original approval snapshot may no longer reproduce
	// after unrelated admission or runtime dependencies move, but matching
	// PASSED high-risk reviews still bind the carried execution snapshot to
	// the exact reviewed bindings. Do not turn that snapshot drift into a
	// false HIGH_RISK_REVIEW_REQUIRED block for an already-published set.
	if !legacy && (approvalValid || ruleSet.Status == "PUBLISHED") {
		snapshot, snapshotErr :=
			p.charterRuleSetExecutionSnapshot(ctx, ruleSet)
		if snapshotErr != nil {
			return CharterRuleSetReadiness{}, snapshotErr
		}
		readiness.ExecutionSnapshotSHA256 = snapshot.SnapshotSHA256
		passed, passedErr := p.charterHighRiskPassedCounts(
			ctx,
			ruleSet,
		)
		if passedErr != nil {
			return CharterRuleSetReadiness{}, passedErr
		}
		for index := range readiness.Provinces {
			readiness.Provinces[index].HighRiskPassedCount =
				passed[readiness.Provinces[index].Province]
			applyCharterProvinceReadiness(&readiness.Provinces[index])
		}
	} else {
		for index := range readiness.Provinces {
			readiness.Provinces[index].HighRiskPassedCount = 0
			applyCharterProvinceReadiness(&readiness.Provinces[index])
		}
	}
	if ruleSet.Status != "PUBLISHED" && !approvalValid {
		readiness.PublishReady = false
		if legacy {
			readiness.BlockingReasons = append(
				readiness.BlockingReasons,
				"EXTRACTION_LEGACY_READ_ONLY",
			)
		} else {
			readiness.BlockingReasons = append(
				readiness.BlockingReasons,
				"RULE_SET_APPROVAL_SNAPSHOT_STALE",
			)
		}
	}
	var confirmation *CharterRuleSetViewConfirmation
	if readiness.ExecutionSnapshotSHA256 != "" {
		confirmation, err =
			p.latestCharterRuleSetViewConfirmation(ctx, ruleSet)
		if err != nil {
			return CharterRuleSetReadiness{}, err
		}
	}
	if confirmation != nil {
		readiness.ViewConfirmed = true
		readiness.ViewConfirmedBy = confirmation.ReviewedBy
		readiness.ViewConfirmedAt = &confirmation.ConfirmedAt
		readiness.ExecutionSnapshotSHA256 =
			confirmation.ExecutionSnapshotSHA256
	}
	return readiness, nil
}

func (p *PostgresAdmin) charterHighRiskPassedCounts(
	ctx context.Context,
	ruleSet CharterRuleSet,
) (map[string]int, error) {
	bindings, err := loadCharterHighRiskBindings(ctx, p.pool, ruleSet)
	if err != nil {
		return nil, err
	}
	if len(bindings) == 0 {
		return map[string]int{}, nil
	}
	reviewHashes, _, err := charterHighRiskReviewHashes(bindings)
	if err != nil {
		return nil, err
	}
	rows, err := p.pool.Query(ctx, `
		SELECT DISTINCT template_id
		FROM charter_rule_high_risk_review
		WHERE rule_set_id = $1::uuid
		  AND review_status = 'PASSED'
		  AND high_risk_sha256 = ANY($2::text[])`,
		ruleSet.RuleSetID,
		reviewHashes,
	)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	reviewed := map[string]bool{}
	for rows.Next() {
		var templateID string
		if err := rows.Scan(&templateID); err != nil {
			return nil, err
		}
		reviewed[templateID] = true
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	result := map[string]int{}
	for _, binding := range bindings {
		if reviewed[binding.TemplateID] {
			result[binding.Province]++
		}
	}
	return result, nil
}

func (p *PostgresAdmin) charterRuleSetApprovalState(
	ctx context.Context,
	ruleSet CharterRuleSet,
) (bool, bool, string, error) {
	var contractVersion string
	if err := p.pool.QueryRow(ctx, `
		SELECT extraction_contract_version
		FROM rule_extraction_batch
		WHERE batch_id = $1::uuid`,
		ruleSet.BatchID,
	).Scan(&contractVersion); err != nil {
		return false, false, "", err
	}
	if contractVersion != "SOURCE_UNIT_COVERAGE_V1" {
		return true, false, "", nil
	}
	facts, err := p.loadCharterRuleReadiness(
		ctx,
		ruleSet.BatchID,
		ruleSet.DocID,
		charterRuleReadinessOptions{
			ApprovalRequested: true,
			SelectedProvinces: ruleSet.SelectedProvinces,
		},
	)
	if err != nil {
		return false, false, "", err
	}
	readiness := evaluateCharterRuleReadiness(facts)
	expectedAdvisoriesHash := charterEligibilityAdvisoriesHash(
		facts.Advisories,
		ruleSet.SelectedProvinces,
	)
	expectedSnapshot := charterApprovalSnapshotHash(
		facts,
		charterScopeDependencies(facts),
		ruleSet.RulesSHA256,
		expectedAdvisoriesHash,
		ruleSet.SelectedProvinces,
	)
	var snapshot, rulesHash, advisoriesHash string
	var provinces []string
	err = p.pool.QueryRow(ctx, `
		SELECT approval_snapshot_sha256, rules_sha256, advisories_sha256,
		       selected_provinces
		FROM charter_rule_set_approval_attestation
		WHERE rule_set_id = $1::uuid`,
		ruleSet.RuleSetID,
	).Scan(&snapshot, &rulesHash, &advisoriesHash, &provinces)
	if errors.Is(err, pgx.ErrNoRows) {
		return false, false, "", nil
	}
	if err != nil {
		return false, false, "", err
	}
	valid := readiness.CanApproveRuleSet &&
		snapshot == expectedSnapshot &&
		rulesHash == ruleSet.RulesSHA256 &&
		advisoriesHash == expectedAdvisoriesHash &&
		strings.Join(
			normalizedRuleSetProvinces(provinces),
			"\x00",
		) == strings.Join(
			normalizedRuleSetProvinces(ruleSet.SelectedProvinces),
			"\x00",
		)
	return false, valid, snapshot, nil
}

func applyCharterProvinceReadiness(item *CharterRuleSetProvinceReadiness) {
	item.BlockingReasons = []string{}
	if item.ProjectionCount == 0 && item.NotApplicableCount == 0 {
		item.BlockingReasons = append(item.BlockingReasons, "NO_PROJECTION")
	}
	if item.ExceptionCount > 0 {
		item.BlockingReasons = append(item.BlockingReasons, "PROJECTION_EXCEPTION")
	}
	if item.PendingCount > 0 {
		item.BlockingReasons = append(item.BlockingReasons, "PROJECTION_PENDING")
	}
	if item.SpecialPlanNotMatchedCount > 0 {
		item.BlockingReasons = append(
			item.BlockingReasons,
			"SPECIAL_PLAN_NOT_FOUND",
		)
	}
	if item.StaleCount > 0 {
		item.BlockingReasons = append(item.BlockingReasons, "PROJECTION_STALE")
	}
	if item.SampleFailedCount > 0 {
		item.BlockingReasons = append(item.BlockingReasons, "SAMPLE_FAILED")
	}
	if item.HighRiskPassedCount != item.HighRiskCount {
		item.BlockingReasons = append(
			item.BlockingReasons,
			"HIGH_RISK_REVIEW_REQUIRED",
		)
	}
	item.ReadyForPublish = item.ProjectionCount+item.NotApplicableCount > 0 &&
		item.SpecialPlanNotMatchedCount == 0 &&
		item.ExceptionCount == 0 &&
		item.PendingCount == 0 &&
		item.StaleCount == 0
	item.ReadyForActivation = item.ProjectionCount > 0 &&
		item.ReadyForPublish &&
		item.HighRiskPassedCount == item.HighRiskCount &&
		item.SampleFailedCount == 0
}

type charterExecutableBinding struct {
	TemplateID       string
	UniversityID     int64
	ApplicationYear  int
	SourceRevisionID string
	SourceChunkID    string
	SourceSHA256     string
	RuleKey          string
	RuleType         string
	Expression       []byte
	RequiredFields   []byte
	ReasonCode       string
	Province         string
	Category         string
	Batch            string
	MajorGroup       string
	MatchedOffers    []byte
}

type charterExecutionSnapshot struct {
	SnapshotSHA256 string
	Dependencies   []byte
}

type charterSnapshotQuerier interface {
	Query(context.Context, string, ...any) (pgx.Rows, error)
	QueryRow(context.Context, string, ...any) pgx.Row
	Exec(context.Context, string, ...any) (pgconn.CommandTag, error)
}

type charterExecutionCandidateIdentity struct {
	CompileStatus          string `json:"compile_status"`
	RequiresManualReview   bool   `json:"requires_manual_review"`
	SemanticIdentitySHA256 string `json:"semantic_identity_sha256"`
	TemplateID             string `json:"template_id"`
}

type charterExecutionTemplateIdentity struct {
	TemplateID             string          `json:"template_id"`
	RuleType               string          `json:"rule_type"`
	SourceChunkID          string          `json:"source_chunk_id"`
	SourceSHA256           string          `json:"source_sha256"`
	Expression             json.RawMessage `json:"expression"`
	RequiredProfileFields  json.RawMessage `json:"required_profile_fields"`
	SourceScopeBasis       string          `json:"source_scope_basis"`
	SourceMajorNames       []string        `json:"source_major_names"`
	AcademicUnitNames      []string        `json:"academic_unit_names"`
	ExcludedMajorSelectors []string        `json:"excluded_major_selectors"`
	AllMajorsExplicit      bool            `json:"all_majors_explicit"`
	SourceScopeEvidence    json.RawMessage `json:"source_scope_evidence"`
}

type charterExecutionBindingIdentity struct {
	TemplateID                    string          `json:"template_id"`
	DataRevisionID                string          `json:"data_revision_id"`
	Province                      string          `json:"province"`
	Category                      string          `json:"category"`
	Batch                         string          `json:"batch"`
	PlanSnapshotSHA256            string          `json:"plan_snapshot_sha256"`
	AdapterVersion                string          `json:"adapter_version"`
	AdapterSHA256                 string          `json:"adapter_sha256"`
	DependencySHA256              string          `json:"dependency_sha256"`
	ProjectionSHA256              string          `json:"projection_sha256"`
	MajorClassResolutionIDs       []string        `json:"major_class_resolution_ids,omitempty"`
	MajorClassProjectionVersionID string          `json:"major_class_projection_version_id,omitempty"`
	QualityStatus                 string          `json:"quality_status"`
	SampleStatus                  string          `json:"sample_status"`
	MatchedOffers                 json.RawMessage `json:"matched_offers"`
}

func charterExecutionSampleStatus(qualityStatus string) string {
	// Keep the pre-ADR-0098 execution identity stable. Quality sampling is an
	// optional audit and must not invalidate confirmations or high-risk reviews.
	if strings.EqualFold(strings.TrimSpace(qualityStatus), "CLEAN") {
		return "PENDING"
	}
	return "NOT_REQUIRED"
}

type charterExecutionAdvisoryIdentity struct {
	charterEligibilityAdvisoryIdentity
	Bindings []string `json:"bindings"`
}

type eligibilityAdvisoryPlanBinding struct {
	Province         string
	Year             int
	Category         string
	Batch            string
	MajorGroup       string
	MajorCode        string
	MajorName        string
	DataRevisionID   string
	DependencySHA256 string
}

type eligibilityAdvisoryPlanBindingKey struct {
	Province   string
	Year       int
	Category   string
	Batch      string
	MajorGroup string
	MajorCode  string
}

func charterExecutionSnapshotIdentity(
	ruleSet CharterRuleSet,
	approvalSnapshot string,
	scopeDependencies json.RawMessage,
	candidates []charterExecutionCandidateIdentity,
	templates []charterExecutionTemplateIdentity,
	bindings []charterExecutionBindingIdentity,
	advisories []charterExecutionAdvisoryIdentity,
) (charterExecutionSnapshot, error) {
	normalizedBindings := make(
		[]charterExecutionBindingIdentity,
		len(bindings),
	)
	copy(normalizedBindings, bindings)
	for index := range normalizedBindings {
		normalizedBindings[index].SampleStatus =
			charterExecutionSampleStatus(
				normalizedBindings[index].QualityStatus,
			)
	}
	dependencies := map[string]any{
		"version":                     "rule-execution-snapshot-v1",
		"rule_set_id":                 ruleSet.RuleSetID,
		"batch_id":                    ruleSet.BatchID,
		"doc_id":                      ruleSet.DocID,
		"revision":                    ruleSet.Revision,
		"rules_sha256":                ruleSet.RulesSHA256,
		"selected_provinces":          normalizedRuleSetProvinces(ruleSet.SelectedProvinces),
		"approval_snapshot_sha256":    approvalSnapshot,
		"scope_dependency_sha256":     scopeDependencies,
		"candidate_identities":        candidates,
		"template_identities":         templates,
		"province_binding_identities": normalizedBindings,
		"eligibility_advisories":      advisories,
	}
	encoded, err := json.Marshal(dependencies)
	if err != nil {
		return charterExecutionSnapshot{}, err
	}
	digest := sha256.Sum256(encoded)
	return charterExecutionSnapshot{
		SnapshotSHA256: hex.EncodeToString(digest[:]),
		Dependencies:   encoded,
	}, nil
}

func (p *PostgresAdmin) charterRuleSetExecutionSnapshot(
	ctx context.Context,
	ruleSet CharterRuleSet,
) (charterExecutionSnapshot, error) {
	return loadCharterRuleSetExecutionSnapshot(ctx, p.pool, ruleSet)
}

func loadCharterRuleSetExecutionSnapshot(
	ctx context.Context,
	q charterSnapshotQuerier,
	ruleSet CharterRuleSet,
) (charterExecutionSnapshot, error) {
	var approvalSnapshot string
	var scopeDependencies []byte
	if err := q.QueryRow(ctx, `
		SELECT approval.approval_snapshot_sha256,
		       approval.scope_dependency_sha256
		FROM charter_rule_set_approval_attestation approval
		WHERE approval.batch_id = $1::uuid
		  AND approval.rule_set_id = $2::uuid`,
		ruleSet.BatchID,
		ruleSet.RuleSetID,
	).Scan(
		&approvalSnapshot,
		&scopeDependencies,
	); err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return charterExecutionSnapshot{}, ErrAdminConflict
		}
		return charterExecutionSnapshot{}, err
	}

	rows, err := q.Query(ctx, `
		SELECT DISTINCT candidate.compile_status,
		       candidate.requires_manual_review,
		       COALESCE(semantic.semantic_identity_sha256, ''),
		       COALESCE(candidate.rule_template_id, '')
		FROM charter_rule_set_candidate member
		JOIN rule_extraction_candidate candidate
		  ON candidate.candidate_id = member.candidate_id
		LEFT JOIN rule_extraction_semantic_member semantic_member
		  ON semantic_member.batch_id = candidate.batch_id
		 AND semantic_member.candidate_id = candidate.candidate_id
		 AND semantic_member.active
		LEFT JOIN rule_extraction_semantic_rule semantic
		  ON semantic.batch_id = semantic_member.batch_id
		 AND semantic.semantic_rule_id = semantic_member.semantic_rule_id
		 AND semantic.status = 'CURRENT'
		WHERE member.rule_set_id = $1::uuid
		ORDER BY COALESCE(semantic.semantic_identity_sha256, ''),
		         COALESCE(candidate.rule_template_id, ''),
		         candidate.compile_status`,
		ruleSet.RuleSetID,
	)
	if err != nil {
		return charterExecutionSnapshot{}, err
	}
	candidates := []charterExecutionCandidateIdentity{}
	for rows.Next() {
		var item charterExecutionCandidateIdentity
		if err := rows.Scan(
			&item.CompileStatus,
			&item.RequiresManualReview,
			&item.SemanticIdentitySHA256,
			&item.TemplateID,
		); err != nil {
			rows.Close()
			return charterExecutionSnapshot{}, err
		}
		candidates = append(candidates, item)
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		return charterExecutionSnapshot{}, err
	}
	rows.Close()

	rows, err = q.Query(ctx, `
		SELECT DISTINCT template.template_id, template.rule_type,
		       template.source_chunk_id, template.source_sha256,
		       template.expression, template.required_profile_fields,
		       template.source_scope_basis, template.source_major_names,
		       template.academic_unit_names,
		       template.excluded_major_selectors,
		       template.all_majors_explicit,
		       template.source_scope_evidence
		FROM charter_rule_set_candidate member
		JOIN rule_extraction_candidate candidate
		  ON candidate.candidate_id = member.candidate_id
		JOIN rule_template template
		  ON template.template_id = candidate.rule_template_id
		WHERE member.rule_set_id = $1::uuid
		ORDER BY template.template_id`,
		ruleSet.RuleSetID,
	)
	if err != nil {
		return charterExecutionSnapshot{}, err
	}
	templates := []charterExecutionTemplateIdentity{}
	for rows.Next() {
		var item charterExecutionTemplateIdentity
		if err := rows.Scan(
			&item.TemplateID,
			&item.RuleType,
			&item.SourceChunkID,
			&item.SourceSHA256,
			&item.Expression,
			&item.RequiredProfileFields,
			&item.SourceScopeBasis,
			&item.SourceMajorNames,
			&item.AcademicUnitNames,
			&item.ExcludedMajorSelectors,
			&item.AllMajorsExplicit,
			&item.SourceScopeEvidence,
		); err != nil {
			rows.Close()
			return charterExecutionSnapshot{}, err
		}
		templates = append(templates, item)
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		return charterExecutionSnapshot{}, err
	}
	rows.Close()

	rows, err = q.Query(ctx, `
		SELECT DISTINCT binding.template_id, binding.data_revision_id,
		       binding.province,
		       binding.category, binding.batch,
		       COALESCE(binding.plan_snapshot_sha256::text, ''),
		       COALESCE(binding.adapter_version, ''),
		       COALESCE(binding.adapter_sha256::text, ''),
		       COALESCE(binding.dependency_sha256::text, ''),
		       COALESCE(binding.projection_sha256::text, ''),
		       ARRAY(
		           SELECT resolution_id::text
		           FROM unnest(binding.major_class_resolution_ids)
		                AS resolution_id
		           ORDER BY resolution_id::text
		       ),
		       COALESCE(
		           binding.major_class_projection_version_id::text,
		           ''
		       ),
		       binding.quality_status, binding.sample_status,
		       binding.matched_offers
		FROM rule_template_plan_binding binding
		WHERE binding.rule_set_id = $1::uuid
		  AND binding.province = ANY($2::text[])
		  AND binding.data_revision_id = (
		      SELECT current.revision_id
		      FROM admission_data_current_revision current
		      WHERE current.province = binding.province
		        AND current.application_year =
		            binding.application_year
		        AND current.category = binding.category
		        AND current.batch = binding.batch
		  )
		  AND binding.quality_status IN ('CLEAN', 'HIGH_RISK')
		ORDER BY binding.template_id, binding.province,
		         binding.category, binding.batch`,
		ruleSet.RuleSetID,
		ruleSet.SelectedProvinces,
	)
	if err != nil {
		return charterExecutionSnapshot{}, err
	}
	bindings := []charterExecutionBindingIdentity{}
	for rows.Next() {
		var item charterExecutionBindingIdentity
		if err := rows.Scan(
			&item.TemplateID,
			&item.DataRevisionID,
			&item.Province,
			&item.Category,
			&item.Batch,
			&item.PlanSnapshotSHA256,
			&item.AdapterVersion,
			&item.AdapterSHA256,
			&item.DependencySHA256,
			&item.ProjectionSHA256,
			&item.MajorClassResolutionIDs,
			&item.MajorClassProjectionVersionID,
			&item.QualityStatus,
			&item.SampleStatus,
			&item.MatchedOffers,
		); err != nil {
			rows.Close()
			return charterExecutionSnapshot{}, err
		}
		bindings = append(bindings, item)
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		return charterExecutionSnapshot{}, err
	}
	rows.Close()
	advisoryRows, err := q.Query(ctx, `
		SELECT advisory.advisory_id::text, advisory.advisory_key,
		       advisory.condition_text, advisory.message,
		       advisory.scope_basis, advisory.major_names,
		       COALESCE(advisory.audience_field, ''),
		       advisory.audience_values, advisory.content_sha256
		FROM charter_rule_set_advisory member
		JOIN eligibility_advisory advisory
		  ON advisory.advisory_id = member.advisory_id
		WHERE member.rule_set_id = $1::uuid
		  AND advisory.review_status = 'APPROVED'
		ORDER BY advisory.advisory_id`,
		ruleSet.RuleSetID,
	)
	if err != nil {
		return charterExecutionSnapshot{}, err
	}
	advisories := []charterExecutionAdvisoryIdentity{}
	advisoryIndex := map[string]int{}
	for advisoryRows.Next() {
		var advisory charterExecutionAdvisoryIdentity
		if err := advisoryRows.Scan(
			&advisory.AdvisoryID,
			&advisory.AdvisoryKey,
			&advisory.ConditionText,
			&advisory.Message,
			&advisory.ScopeBasis,
			&advisory.MajorNames,
			&advisory.AudienceField,
			&advisory.AudienceValues,
			&advisory.ContentSHA256,
		); err != nil {
			advisoryRows.Close()
			return charterExecutionSnapshot{}, err
		}
		advisory.Bindings = []string{}
		advisory.PolicyReferences = []charterEligibilityPolicyReferenceIdentity{}
		advisoryIndex[advisory.AdvisoryID] = len(advisories)
		advisories = append(advisories, advisory)
	}
	if err := advisoryRows.Err(); err != nil {
		advisoryRows.Close()
		return charterExecutionSnapshot{}, err
	}
	advisoryRows.Close()
	bindingRows, err := q.Query(ctx, `
		SELECT binding.advisory_id::text, binding.province,
		       binding.application_year, binding.category,
		       binding.batch, binding.major_group,
		       binding.major_code, binding.major_name,
		       binding.dependency_sha256::text
		FROM eligibility_advisory_binding binding
		JOIN admission_data_current_revision current
		  ON current.revision_id = binding.data_revision_id
		 AND current.province = binding.province
		 AND current.application_year = binding.application_year
		 AND current.category = binding.category
		 AND current.batch = binding.batch
		WHERE binding.rule_set_id = $1::uuid
		ORDER BY binding.advisory_id, binding.province,
		         binding.category, binding.batch,
		         binding.major_group, binding.major_code`,
		ruleSet.RuleSetID,
	)
	if err != nil {
		return charterExecutionSnapshot{}, err
	}
	for bindingRows.Next() {
		var advisoryID, province, category, batch string
		var majorGroup, majorCode, majorName, dependency string
		var year int
		if err := bindingRows.Scan(
			&advisoryID,
			&province,
			&year,
			&category,
			&batch,
			&majorGroup,
			&majorCode,
			&majorName,
			&dependency,
		); err != nil {
			bindingRows.Close()
			return charterExecutionSnapshot{}, err
		}
		index, ok := advisoryIndex[advisoryID]
		if !ok {
			continue
		}
		identity, _ := json.Marshal(map[string]any{
			"province":         province,
			"application_year": year,
			"category":         category,
			"batch":            batch,
			"major_group":      majorGroup,
			"major_code":       majorCode,
			"major_name":       majorName,
			"dependency":       dependency,
		})
		advisories[index].Bindings = append(
			advisories[index].Bindings,
			string(identity),
		)
	}
	if err := bindingRows.Err(); err != nil {
		bindingRows.Close()
		return charterExecutionSnapshot{}, err
	}
	bindingRows.Close()
	policyRows, err := q.Query(ctx, `
		SELECT reference.advisory_id::text,
		       reference.policy_identity_id,
		       reference.policy_revision_id,
		       reference.policy_clause_id,
		       clause.clause_path,
		       reference.revision_sha256::text,
		       reference.clause_sha256::text
		FROM charter_rule_set_advisory member
		JOIN eligibility_advisory_policy_reference reference
		  ON reference.advisory_id = member.advisory_id
		JOIN shared_policy_clause clause
		  ON clause.policy_clause_id = reference.policy_clause_id
		WHERE member.rule_set_id = $1::uuid
		  AND reference.review_status = 'APPROVED'
		ORDER BY reference.advisory_id, reference.policy_identity_id,
		         reference.policy_revision_id, clause.clause_path`,
		ruleSet.RuleSetID,
	)
	if err != nil {
		return charterExecutionSnapshot{}, err
	}
	for policyRows.Next() {
		var advisoryID string
		var reference charterEligibilityPolicyReferenceIdentity
		if err := policyRows.Scan(
			&advisoryID,
			&reference.PolicyIdentityID,
			&reference.RevisionID,
			&reference.ClauseID,
			&reference.ClausePath,
			&reference.RevisionSHA256,
			&reference.ClauseSHA256,
		); err != nil {
			policyRows.Close()
			return charterExecutionSnapshot{}, err
		}
		index, ok := advisoryIndex[advisoryID]
		if !ok {
			continue
		}
		advisories[index].PolicyReferences = append(
			advisories[index].PolicyReferences,
			reference,
		)
	}
	if err := policyRows.Err(); err != nil {
		policyRows.Close()
		return charterExecutionSnapshot{}, err
	}
	policyRows.Close()
	return charterExecutionSnapshotIdentity(
		ruleSet,
		approvalSnapshot,
		json.RawMessage(scopeDependencies),
		candidates,
		templates,
		bindings,
		advisories,
	)
}

const charterRuleCoverageUpsertSQL = `
	INSERT INTO rule_coverage (
		release_id, rule_type, scope, status,
		covered_data_sources, notes
	) VALUES (
		$1, $2, $3::jsonb, 'FULL', $4::jsonb, $5
	)
	ON CONFLICT (release_id, rule_type, scope_key) DO UPDATE SET
		status = 'FULL',
		covered_data_sources = EXCLUDED.covered_data_sources,
		notes = EXCLUDED.notes`

func (p *PostgresAdmin) PublishCharterRuleSet(
	ctx context.Context,
	accountID string,
	ruleSetID string,
) (CharterRuleSetReadiness, error) {
	if err := p.RequireRole(ctx, accountID, "RULE_PUBLISHER"); err != nil {
		return CharterRuleSetReadiness{}, err
	}
	ruleSet, err := p.loadCharterRuleSetByID(ctx, ruleSetID)
	if err != nil {
		return CharterRuleSetReadiness{}, err
	}
	if ruleSet.Status == "PUBLISHED" {
		return p.charterRuleSetReadiness(ctx, ruleSet)
	}
	readiness, err := p.charterRuleSetReadiness(ctx, ruleSet)
	if err != nil {
		return CharterRuleSetReadiness{}, err
	}
	if err := validateCharterRuleSetPublication(readiness); err != nil {
		return CharterRuleSetReadiness{}, err
	}
	rows, err := p.pool.Query(ctx, `
		SELECT template.template_id, template.university_id,
		       template.application_year,
		       COALESCE(template.source_revision_id::text, ''),
		       template.source_chunk_id, template.source_sha256,
		       template.rule_key, template.rule_type,
		       template.expression, template.required_profile_fields,
		       template.reason_code,
		       binding.province, binding.category, binding.batch,
		       binding.matched_offers
		FROM rule_template template
		JOIN rule_template_plan_binding binding
		  ON binding.template_id = template.template_id
		 AND binding.rule_set_id = $1::uuid
		 AND binding.province = ANY($2::text[])
		 AND binding.quality_status IN ('CLEAN', 'HIGH_RISK')
		 AND binding.data_revision_id = (
		     SELECT current.revision_id
		     FROM admission_data_current_revision current
		     WHERE current.province = binding.province
		       AND current.application_year =
		           binding.application_year
		       AND current.category = binding.category
		       AND current.batch = binding.batch
		 )
		WHERE EXISTS (
		    SELECT 1
		    FROM charter_rule_set_candidate member
		    JOIN rule_extraction_candidate candidate
		      ON candidate.candidate_id = member.candidate_id
		    WHERE member.rule_set_id = $1::uuid
		      AND candidate.rule_template_id = template.template_id
		)
		ORDER BY template.template_id, binding.province,
		         binding.category, binding.batch`,
		ruleSetID,
		ruleSet.SelectedProvinces,
	)
	if err != nil {
		return CharterRuleSetReadiness{}, err
	}
	bindings := []charterExecutableBinding{}
	for rows.Next() {
		var item charterExecutableBinding
		if err := rows.Scan(
			&item.TemplateID,
			&item.UniversityID,
			&item.ApplicationYear,
			&item.SourceRevisionID,
			&item.SourceChunkID,
			&item.SourceSHA256,
			&item.RuleKey,
			&item.RuleType,
			&item.Expression,
			&item.RequiredFields,
			&item.ReasonCode,
			&item.Province,
			&item.Category,
			&item.Batch,
			&item.MatchedOffers,
		); err != nil {
			rows.Close()
			return CharterRuleSetReadiness{}, err
		}
		bindings = append(bindings, item)
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		return CharterRuleSetReadiness{}, err
	}
	rows.Close()
	bindings, err = expandCharterExecutableBindings(bindings)
	if err != nil {
		return CharterRuleSetReadiness{}, err
	}
	bindings = dedupeCharterExecutableBindings(bindings)
	if len(bindings) == 0 {
		return CharterRuleSetReadiness{}, ErrAdminConflict
	}
	tx, err := beginRuleGovernanceTx(ctx, p)
	if err != nil {
		return CharterRuleSetReadiness{}, err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	var sourceSnapshot string
	if err := tx.QueryRow(ctx, `
		SELECT source_snapshot_sha256
		FROM rule_extraction_batch
		WHERE batch_id = $1::uuid`,
		ruleSet.BatchID,
	).Scan(&sourceSnapshot); err != nil {
		return CharterRuleSetReadiness{}, err
	}
	currentSnapshot, err := loadCharterRuleSetExecutionSnapshot(
		ctx,
		tx,
		ruleSet,
	)
	if err != nil {
		return CharterRuleSetReadiness{}, err
	}
	if currentSnapshot.SnapshotSHA256 !=
		readiness.ExecutionSnapshotSHA256 {
		return CharterRuleSetReadiness{}, ErrAdminConflict
	}
	releaseID, err := prepareCharterRuntimeRelease(
		ctx,
		tx,
		ruleSet.RuleSetID,
		currentSnapshot.SnapshotSHA256,
		sourceSnapshot,
		ruleSet.SelectedProvinces,
		bindingApplicationYear(bindings),
		accountID,
	)
	if err != nil {
		return CharterRuleSetReadiness{}, err
	}
	ruleTypes := map[string]bool{
		// 选科/外语语种来自 SUBJECT_REQUIREMENT。整份章程通过人工完整性
		// 确认后，即使没有抽到此类型，也必须明确声明该类型已完整核对；
		// 否则资格算法会因缺少覆盖而把全部候选保持为 UNKNOWN。
		"SUBJECT_REQUIREMENT": true,
	}
	for _, binding := range bindings {
		ruleTypes[binding.RuleType] = true
	}
	coverageScope, _ := json.Marshal(map[string]any{
		"university_id":    bindingUniversityID(bindings),
		"application_year": bindingApplicationYear(bindings),
	})
	for ruleType := range ruleTypes {
		if _, err := tx.Exec(
			ctx,
			charterRuleCoverageUpsertSQL,
			releaseID,
			ruleType,
			string(coverageScope),
			`["`+ruleSetID+`"]`,
			"章程规则集人工完整性确认",
		); err != nil {
			return CharterRuleSetReadiness{}, err
		}
		if _, err := tx.Exec(ctx, `
			INSERT INTO rule_coverage_attestation (
				release_id, rule_type, scope, batch_id,
				source_snapshot_sha256, reviewed_by, notes
			) VALUES (
				$1, $2, $3::jsonb, $4::uuid, $5, $6, $7
			)
			ON CONFLICT (release_id, rule_type, scope_key) DO NOTHING`,
			releaseID,
			ruleType,
			string(coverageScope),
			ruleSet.BatchID,
			sourceSnapshot,
			accountID,
			"章程规则集人工完整性确认",
		); err != nil {
			return CharterRuleSetReadiness{}, err
		}
	}
	if err := insertManualExclusionsForRuleSet(
		ctx,
		tx,
		ruleSet.BatchID,
		ruleSet.RuleSetID,
		ruleSet.SelectedProvinces,
	); err != nil {
		return CharterRuleSetReadiness{}, err
	}
	for _, binding := range bindings {
		scope, err := executableRuleScope(binding)
		if err != nil {
			return CharterRuleSetReadiness{}, err
		}
		ruleID := executableRuleID(ruleSetID, binding)
		evidenceID := "evidence_" + ruleReviewHash(
			binding.TemplateID + "\x00" + releaseID,
		)[:24]
		evidence, _ := json.Marshal([]map[string]any{{
			"evidence_id":    evidenceID,
			"evidence_type":  "POLICY_CHUNK",
			"release_id":     releaseID,
			"content_sha256": binding.SourceSHA256,
		}})
		var ruleVersion int
		if err := tx.QueryRow(ctx, `
			SELECT COALESCE(MAX(version), 0) + 1
			FROM rule_version
			WHERE rule_id = $1`,
			ruleID,
		).Scan(&ruleVersion); err != nil {
			return CharterRuleSetReadiness{}, err
		}
		if _, err := tx.Exec(ctx, `
			INSERT INTO rule_version (
				rule_id, version, rule_key, rule_type, scope,
				required_profile_fields, expression, outcome_when_true,
				reason_code, review_status, release_id,
				source_evidence, created_by
			) VALUES (
				$1, $2, $3, $4, $5::jsonb, $6::jsonb, $7::jsonb,
				'FAIL', $8, 'DRAFT', $9, $10::jsonb, $11
			)`,
			ruleID,
			ruleVersion,
			binding.RuleKey,
			binding.RuleType,
			string(scope),
			string(binding.RequiredFields),
			string(binding.Expression),
			binding.ReasonCode,
			releaseID,
			string(evidence),
			accountID,
		); err != nil {
			return CharterRuleSetReadiness{}, err
		}
		if _, err := tx.Exec(ctx, `
			UPDATE rule_version
			SET review_status = 'REVIEWED',
			    reviewed_by = $1,
			    reviewed_at = clock_timestamp()
			WHERE rule_id = $2 AND version = $3`,
			accountID,
			ruleID,
			ruleVersion,
		); err != nil {
			return CharterRuleSetReadiness{}, err
		}
		if _, err := tx.Exec(ctx, `
			UPDATE rule_version
			SET review_status = 'PUBLISHED',
			    published_by = $1,
			    published_at = clock_timestamp()
			WHERE rule_id = $2 AND version = $3`,
			accountID,
			ruleID,
			ruleVersion,
		); err != nil {
			return CharterRuleSetReadiness{}, err
		}
	}
	if _, err := tx.Exec(ctx, `
		UPDATE charter_rule_set
		SET status = 'PUBLISHED',
		    error_message = '',
		    updated_at = clock_timestamp()
		WHERE rule_set_id = $1::uuid`,
		ruleSetID,
	); err != nil {
		return CharterRuleSetReadiness{}, err
	}
	if _, err := tx.Exec(ctx, `
		UPDATE release
		SET status = 'PUBLISHED',
		    published_at = COALESCE(published_at, clock_timestamp())
		WHERE release_id = $1 AND status = 'STAGING'`,
		releaseID,
	); err != nil {
		return CharterRuleSetReadiness{}, err
	}
	if err := markCharterRevisionPublished(
		ctx,
		tx,
		ruleSet.DocID,
	); err != nil {
		return CharterRuleSetReadiness{}, err
	}
	if err := tx.Commit(ctx); err != nil {
		return CharterRuleSetReadiness{}, err
	}
	ruleSet.Status = "PUBLISHED"
	return p.charterRuleSetReadiness(ctx, ruleSet)
}

func markCharterRevisionPublished(
	ctx context.Context,
	tx pgx.Tx,
	docID string,
) error {
	revisionID, err := charterRuleSetRevisionID(docID)
	if err != nil {
		return err
	}
	var revisionStatus string
	err = tx.QueryRow(ctx, `
		SELECT status
		FROM charter_revision
		WHERE revision_id = $1::uuid
		FOR UPDATE`,
		revisionID,
	).Scan(&revisionStatus)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil
	}
	if err != nil {
		return err
	}
	switch revisionStatus {
	case "REVIEW_READY", "REVIEWING", "PUBLISHED":
	default:
		return ErrAdminConflict
	}
	if _, err := tx.Exec(ctx, `
		UPDATE charter_revision
		SET status = 'PUBLISHED'
		WHERE revision_id = $1::uuid`,
		revisionID,
	); err != nil {
		return err
	}

	rows, err := tx.Query(ctx, `
		UPDATE charter_import_item
		SET status = 'PUBLISHED',
		    error_code = '',
		    error_message = ''
		WHERE revision_id = $1::uuid
		  AND status NOT IN ('VOIDED', 'SUPERSEDED')
		RETURNING import_id`,
		revisionID,
	)
	if err != nil {
		return err
	}
	importIDs := []string{}
	for rows.Next() {
		var importID string
		if err := rows.Scan(&importID); err != nil {
			rows.Close()
			return err
		}
		if !slices.Contains(importIDs, importID) {
			importIDs = append(importIDs, importID)
		}
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		return err
	}
	rows.Close()

	for _, importID := range importIDs {
		if err := refreshCharterImportBatchStatusWithQuerier(
			ctx,
			tx,
			importID,
		); err != nil {
			return err
		}
	}
	return nil
}

func insertManualExclusionsForRuleSet(
	ctx context.Context,
	tx pgx.Tx,
	batchID string,
	ruleSetID string,
	selectedProvinces []string,
) error {
	_, err := tx.Exec(ctx, `
		INSERT INTO rule_manual_exclusion (
			exclusion_id, rule_set_id, data_revision_id,
			source_resolution_id,
			university_id, province, application_year, category,
			batch, major_group, major_code, major_name,
			reason_code, notes, reviewed_by
		)
		SELECT gen_random_uuid(), $2::uuid,
		       revision.revision_id, resolution.resolution_id,
		       revision.university_id,
		       offer.value->>'province',
		       (offer.value->>'application_year')::integer,
		       offer.value->>'category',
		       offer.value->>'batch',
		       COALESCE(offer.value->>'major_group', ''),
		       offer.value->>'major_code',
		       offer.value->>'major_name',
		       resolution.reason_code,
		       resolution.review_note,
		       resolution.reviewed_by
		FROM rule_source_unit_exception_resolution resolution
		JOIN charter_revision revision
		  ON revision.revision_id = resolution.revision_id
		CROSS JOIN LATERAL jsonb_array_elements(
			resolution.affected_offers
		) offer(value)
		JOIN admission_data_current_revision current
		  ON current.province = offer.value->>'province'
		 AND current.application_year =
		     (offer.value->>'application_year')::integer
		 AND current.category = offer.value->>'category'
		 AND current.batch = offer.value->>'batch'
		WHERE resolution.batch_id = $1::uuid
		  AND offer.value->>'province' = ANY($3::text[])
		ON CONFLICT (
			rule_set_id, data_revision_id, province,
			application_year, category, batch,
			major_group, major_code
		) DO NOTHING`,
		batchID,
		ruleSetID,
		selectedProvinces,
	)
	return err
}

type charterHighRiskBindingIdentity struct {
	TemplateID                    string          `json:"template_id"`
	DataRevisionID                string          `json:"data_revision_id"`
	Province                      string          `json:"province"`
	Category                      string          `json:"category"`
	Batch                         string          `json:"batch"`
	PlanSnapshotSHA256            string          `json:"plan_snapshot_sha256"`
	ProjectionSHA256              string          `json:"projection_sha256"`
	MajorClassResolutionIDs       []string        `json:"major_class_resolution_ids,omitempty"`
	MajorClassProjectionVersionID string          `json:"major_class_projection_version_id,omitempty"`
	MatchedOffers                 json.RawMessage `json:"matched_offers"`
}

type charterLegacyHighRiskBindingIdentity struct {
	TemplateID         string          `json:"template_id"`
	Province           string          `json:"province"`
	Category           string          `json:"category"`
	Batch              string          `json:"batch"`
	PlanSnapshotSHA256 string          `json:"plan_snapshot_sha256"`
	ProjectionSHA256   string          `json:"projection_sha256"`
	MatchedOffers      json.RawMessage `json:"matched_offers"`
}

type charterPreviousHighRiskBindingIdentity struct {
	TemplateID         string          `json:"template_id"`
	DataRevisionID     string          `json:"data_revision_id"`
	Province           string          `json:"province"`
	Category           string          `json:"category"`
	Batch              string          `json:"batch"`
	PlanSnapshotSHA256 string          `json:"plan_snapshot_sha256"`
	ProjectionSHA256   string          `json:"projection_sha256"`
	MatchedOffers      json.RawMessage `json:"matched_offers"`
}

func loadCharterHighRiskBindings(
	ctx context.Context,
	q charterSnapshotQuerier,
	ruleSet CharterRuleSet,
) ([]charterHighRiskBindingIdentity, error) {
	rows, err := q.Query(ctx, `
		SELECT DISTINCT binding.template_id, binding.data_revision_id,
		       binding.province, binding.category, binding.batch,
		       COALESCE(binding.plan_snapshot_sha256::text, ''),
		       COALESCE(binding.projection_sha256::text, ''),
		       ARRAY(
		           SELECT resolution_id::text
		           FROM unnest(binding.major_class_resolution_ids)
		                AS resolution_id
		           ORDER BY resolution_id::text
		       ),
		       COALESCE(
		           binding.major_class_projection_version_id::text,
		           ''
		       ),
		       binding.matched_offers
		FROM rule_template_plan_binding binding
		WHERE binding.rule_set_id = $1::uuid
		  AND binding.province = ANY($2::text[])
		  AND binding.quality_status = 'HIGH_RISK'
		  AND binding.data_revision_id = (
		      SELECT current.revision_id
		      FROM admission_data_current_revision current
		      WHERE current.province = binding.province
		        AND current.application_year =
		            binding.application_year
		        AND current.category = binding.category
		        AND current.batch = binding.batch
		  )
		ORDER BY binding.template_id, binding.province,
		         binding.category, binding.batch`,
		ruleSet.RuleSetID,
		ruleSet.SelectedProvinces,
	)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	bindings := []charterHighRiskBindingIdentity{}
	for rows.Next() {
		var item charterHighRiskBindingIdentity
		if err := rows.Scan(
			&item.TemplateID,
			&item.DataRevisionID,
			&item.Province,
			&item.Category,
			&item.Batch,
			&item.PlanSnapshotSHA256,
			&item.ProjectionSHA256,
			&item.MajorClassResolutionIDs,
			&item.MajorClassProjectionVersionID,
			&item.MatchedOffers,
		); err != nil {
			return nil, err
		}
		bindings = append(bindings, item)
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	return bindings, nil
}

func charterHighRiskReviewIdentity(
	bindings []charterHighRiskBindingIdentity,
) (string, []string, error) {
	if len(bindings) == 0 {
		return "", nil, ErrAdminConflict
	}
	templates := map[string]bool{}
	for _, binding := range bindings {
		if binding.TemplateID == "" ||
			binding.PlanSnapshotSHA256 == "" ||
			binding.ProjectionSHA256 == "" {
			return "", nil, ErrAdminConflict
		}
		templates[binding.TemplateID] = true
	}
	encoded, err := json.Marshal(map[string]any{
		"version":  "high-risk-review-v1",
		"bindings": bindings,
	})
	if err != nil {
		return "", nil, err
	}
	digest := sha256.Sum256(encoded)
	templateIDs := make([]string, 0, len(templates))
	for templateID := range templates {
		templateIDs = append(templateIDs, templateID)
	}
	sort.Strings(templateIDs)
	return hex.EncodeToString(digest[:]), templateIDs, nil
}

func charterLegacyHighRiskReviewIdentity(
	bindings []charterHighRiskBindingIdentity,
) (string, error) {
	if len(bindings) == 0 {
		return "", ErrAdminConflict
	}
	legacyBindings := make(
		[]charterLegacyHighRiskBindingIdentity,
		len(bindings),
	)
	for index, binding := range bindings {
		legacyBindings[index] = charterLegacyHighRiskBindingIdentity{
			TemplateID:         binding.TemplateID,
			Province:           binding.Province,
			Category:           binding.Category,
			Batch:              binding.Batch,
			PlanSnapshotSHA256: binding.PlanSnapshotSHA256,
			ProjectionSHA256:   binding.ProjectionSHA256,
			MatchedOffers:      binding.MatchedOffers,
		}
	}
	encoded, err := json.Marshal(map[string]any{
		"version":  "high-risk-review-v1",
		"bindings": legacyBindings,
	})
	if err != nil {
		return "", err
	}
	digest := sha256.Sum256(encoded)
	return hex.EncodeToString(digest[:]), nil
}

func charterPreviousHighRiskReviewIdentity(
	bindings []charterHighRiskBindingIdentity,
) (string, error) {
	if len(bindings) == 0 {
		return "", ErrAdminConflict
	}
	previousBindings := make(
		[]charterPreviousHighRiskBindingIdentity,
		len(bindings),
	)
	for index, binding := range bindings {
		previousBindings[index] = charterPreviousHighRiskBindingIdentity{
			TemplateID:         binding.TemplateID,
			DataRevisionID:     binding.DataRevisionID,
			Province:           binding.Province,
			Category:           binding.Category,
			Batch:              binding.Batch,
			PlanSnapshotSHA256: binding.PlanSnapshotSHA256,
			ProjectionSHA256:   binding.ProjectionSHA256,
			MatchedOffers:      binding.MatchedOffers,
		}
	}
	encoded, err := json.Marshal(map[string]any{
		"version":  "high-risk-review-v1",
		"bindings": previousBindings,
	})
	if err != nil {
		return "", err
	}
	digest := sha256.Sum256(encoded)
	return hex.EncodeToString(digest[:]), nil
}

func charterHighRiskReviewHashes(
	bindings []charterHighRiskBindingIdentity,
) ([]string, []string, error) {
	currentHash, templateIDs, err :=
		charterHighRiskReviewIdentity(bindings)
	if err != nil {
		return nil, nil, err
	}
	legacyHash, err := charterLegacyHighRiskReviewIdentity(bindings)
	if err != nil {
		return nil, nil, err
	}
	previousHash, err := charterPreviousHighRiskReviewIdentity(bindings)
	if err != nil {
		return nil, nil, err
	}
	hashes := []string{currentHash}
	if legacyHash != currentHash {
		hashes = append(hashes, legacyHash)
	}
	if previousHash != currentHash && previousHash != legacyHash {
		hashes = append(hashes, previousHash)
	}
	return hashes, templateIDs, nil
}

func (p *PostgresAdmin) ReviewCharterRuleSetHighRisk(
	ctx context.Context,
	accountID string,
	input CharterRuleHighRiskReviewInput,
) (CharterRuleHighRiskReview, error) {
	if err := p.RequireRole(ctx, accountID, "RULE_REVIEWER"); err != nil {
		return CharterRuleHighRiskReview{}, err
	}
	input.RuleSetID = strings.TrimSpace(input.RuleSetID)
	input.ExecutionSnapshotSHA256 = strings.TrimSpace(
		input.ExecutionSnapshotSHA256,
	)
	input.Rationale = strings.TrimSpace(input.Rationale)
	input.IdempotencyKey = strings.TrimSpace(input.IdempotencyKey)
	if input.RuleSetID == "" ||
		input.ExecutionSnapshotSHA256 == "" ||
		input.Rationale == "" ||
		input.IdempotencyKey == "" {
		return CharterRuleHighRiskReview{}, ErrAdminConflict
	}
	ruleSet, err := p.loadCharterRuleSetByID(ctx, input.RuleSetID)
	if errors.Is(err, pgx.ErrNoRows) {
		return CharterRuleHighRiskReview{}, ErrAdminNotFound
	}
	if err != nil {
		return CharterRuleHighRiskReview{}, err
	}
	if ruleSet.Status != "REVIEW_READY" &&
		ruleSet.Status != "PUBLISHED" {
		return CharterRuleHighRiskReview{}, ErrAdminConflict
	}
	tx, err := beginRuleGovernanceTx(ctx, p)
	if err != nil {
		return CharterRuleHighRiskReview{}, err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	snapshot, err := loadCharterRuleSetExecutionSnapshot(ctx, tx, ruleSet)
	if err != nil {
		return CharterRuleHighRiskReview{}, err
	}
	if snapshot.SnapshotSHA256 != input.ExecutionSnapshotSHA256 {
		return CharterRuleHighRiskReview{}, ErrAdminConflict
	}
	bindings, err := loadCharterHighRiskBindings(ctx, tx, ruleSet)
	if err != nil {
		return CharterRuleHighRiskReview{}, err
	}
	highRiskSHA256, templateIDs, err :=
		charterHighRiskReviewIdentity(bindings)
	if err != nil {
		return CharterRuleHighRiskReview{}, err
	}
	existing, err := p.loadExistingHighRiskReview(
		ctx,
		tx,
		input.IdempotencyKey,
	)
	if err != nil {
		return CharterRuleHighRiskReview{}, err
	}
	if existing != nil {
		if existing.RuleSetID != ruleSet.RuleSetID ||
			existing.ExecutionSnapshotSHA256 !=
				input.ExecutionSnapshotSHA256 ||
			existing.HighRiskSHA256 != highRiskSHA256 ||
			existing.ReviewStatus != "PASSED" ||
			existing.Rationale != input.Rationale ||
			existing.ReviewedBy != accountID ||
			!slices.Equal(existing.TemplateIDs, templateIDs) {
			return CharterRuleHighRiskReview{}, ErrAdminConflict
		}
		return *existing, nil
	}
	reviewGroupID := uuid.NewString()
	for _, templateID := range templateIDs {
		if _, err := tx.Exec(ctx, `
			INSERT INTO charter_rule_high_risk_review (
				review_group_id, rule_set_id,
				execution_snapshot_sha256, high_risk_sha256,
				template_id, review_status, rationale,
				reviewed_by, idempotency_key
			) VALUES (
				$1::uuid, $2::uuid, $3, $4, $5, 'PASSED',
				$6, $7::uuid, $8
			)`,
			reviewGroupID,
			ruleSet.RuleSetID,
			input.ExecutionSnapshotSHA256,
			highRiskSHA256,
			templateID,
			input.Rationale,
			accountID,
			input.IdempotencyKey,
		); err != nil {
			return CharterRuleHighRiskReview{}, err
		}
	}
	if err := tx.Commit(ctx); err != nil {
		return CharterRuleHighRiskReview{}, err
	}
	review, err := p.loadExistingHighRiskReview(
		ctx,
		p.pool,
		input.IdempotencyKey,
	)
	if err != nil {
		return CharterRuleHighRiskReview{}, err
	}
	if review == nil {
		return CharterRuleHighRiskReview{}, ErrAdminConflict
	}
	return *review, nil
}

func (p *PostgresAdmin) loadExistingHighRiskReview(
	ctx context.Context,
	q charterSnapshotQuerier,
	idempotencyKey string,
) (*CharterRuleHighRiskReview, error) {
	rows, err := q.Query(ctx, `
		SELECT review_group_id::text, rule_set_id::text,
		       execution_snapshot_sha256, high_risk_sha256,
		       template_id, review_status, rationale,
		       reviewed_by::text, created_at
		FROM charter_rule_high_risk_review
		WHERE idempotency_key = $1
		ORDER BY template_id`,
		idempotencyKey,
	)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var result *CharterRuleHighRiskReview
	for rows.Next() {
		var item CharterRuleHighRiskReview
		var templateID string
		if err := rows.Scan(
			&item.ReviewGroupID,
			&item.RuleSetID,
			&item.ExecutionSnapshotSHA256,
			&item.HighRiskSHA256,
			&templateID,
			&item.ReviewStatus,
			&item.Rationale,
			&item.ReviewedBy,
			&item.ReviewedAt,
		); err != nil {
			return nil, err
		}
		if result == nil {
			result = &item
		}
		result.TemplateIDs = append(result.TemplateIDs, templateID)
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	return result, nil
}

func validateCharterRuleSetPublication(
	readiness CharterRuleSetReadiness,
) error {
	if readiness.Legacy ||
		!readiness.ApprovalValid ||
		!readiness.PublishReady {
		return ErrAdminConflict
	}
	if !readiness.ViewConfirmed {
		return ErrCharterRuleSetViewConfirmationRequired
	}
	if readiness.ExecutionSnapshotSHA256 == "" {
		return ErrAdminConflict
	}
	return nil
}

func bindingUniversityID(bindings []charterExecutableBinding) int64 {
	if len(bindings) == 0 {
		return 0
	}
	return bindings[0].UniversityID
}

func bindingApplicationYear(bindings []charterExecutableBinding) int {
	if len(bindings) == 0 {
		return 0
	}
	return bindings[0].ApplicationYear
}

func executableRuleScope(
	binding charterExecutableBinding,
) ([]byte, error) {
	var offers []struct {
		MajorGroup string `json:"major_group"`
		MajorCode  string `json:"major_code"`
	}
	if err := json.Unmarshal(binding.MatchedOffers, &offers); err != nil {
		return nil, err
	}
	codes := []string{}
	seen := map[string]bool{}
	groups := map[string]bool{}
	for _, offer := range offers {
		code := strings.TrimSpace(offer.MajorCode)
		if code == "" || seen[code] {
			continue
		}
		seen[code] = true
		codes = append(codes, code)
		if group := strings.TrimSpace(offer.MajorGroup); group != "" {
			groups[group] = true
		}
	}
	sort.Strings(codes)
	if len(codes) == 0 || len(groups) > 1 {
		return nil, ErrAdminConflict
	}
	scope := map[string]any{
		"province":         binding.Province,
		"application_year": binding.ApplicationYear,
		"category":         binding.Category,
		"batch":            binding.Batch,
		"university_id":    binding.UniversityID,
		"major_codes":      codes,
	}
	group := strings.TrimSpace(binding.MajorGroup)
	if group == "" && len(groups) == 1 {
		for value := range groups {
			group = value
		}
	}
	if group != "" {
		scope["major_group"] = group
	}
	return json.Marshal(scope)
}

func executableRuleID(
	ruleSetID string,
	binding charterExecutableBinding,
) string {
	raw := strings.Join([]string{
		ruleSetID,
		binding.TemplateID,
		binding.Province,
		binding.Category,
		binding.Batch,
		binding.MajorGroup,
	}, "\x00")
	return "charter_rule_" + ruleReviewHash(raw)[:24]
}

func dedupeCharterExecutableBindings(
	bindings []charterExecutableBinding,
) []charterExecutableBinding {
	seen := map[string]bool{}
	result := make([]charterExecutableBinding, 0, len(bindings))
	for _, binding := range bindings {
		key := strings.Join([]string{
			binding.TemplateID,
			binding.Province,
			binding.Category,
			binding.Batch,
			binding.MajorGroup,
		}, "\x00")
		if seen[key] {
			continue
		}
		seen[key] = true
		result = append(result, binding)
	}
	return result
}

func expandCharterExecutableBindings(
	bindings []charterExecutableBinding,
) ([]charterExecutableBinding, error) {
	expanded := []charterExecutableBinding{}
	for _, binding := range bindings {
		var offers []struct {
			MajorGroup string `json:"major_group"`
			MajorCode  string `json:"major_code"`
			MajorName  string `json:"major_name"`
		}
		if err := json.Unmarshal(binding.MatchedOffers, &offers); err != nil {
			return nil, err
		}
		byGroup := map[string][]map[string]string{}
		for _, offer := range offers {
			group := strings.TrimSpace(offer.MajorGroup)
			if strings.TrimSpace(offer.MajorCode) == "" {
				continue
			}
			byGroup[group] = append(byGroup[group], map[string]string{
				"major_group": group,
				"major_code":  strings.TrimSpace(offer.MajorCode),
				"major_name":  strings.TrimSpace(offer.MajorName),
			})
		}
		groups := make([]string, 0, len(byGroup))
		for group := range byGroup {
			groups = append(groups, group)
		}
		sort.Strings(groups)
		for _, group := range groups {
			matchedOffers, err := json.Marshal(byGroup[group])
			if err != nil {
				return nil, err
			}
			item := binding
			item.MajorGroup = group
			item.MatchedOffers = matchedOffers
			expanded = append(expanded, item)
		}
	}
	return expanded, nil
}

func (p *PostgresAdmin) ActivateCharterRuleSetProvince(
	ctx context.Context,
	accountID string,
	ruleSetID string,
	province string,
	reason string,
) (CharterRuleSetReadiness, error) {
	if err := p.RequireRole(ctx, accountID, "RULE_PUBLISHER"); err != nil {
		return CharterRuleSetReadiness{}, err
	}
	reason = strings.TrimSpace(reason)
	if reason == "" {
		return CharterRuleSetReadiness{}, ErrAdminConflict
	}
	ruleSet, err := p.loadCharterRuleSetByID(ctx, ruleSetID)
	if err != nil {
		return CharterRuleSetReadiness{}, err
	}
	if ruleSet.Status != "PUBLISHED" {
		return CharterRuleSetReadiness{}, ErrAdminConflict
	}
	readiness, err := p.charterRuleSetReadiness(ctx, ruleSet)
	if err != nil {
		return CharterRuleSetReadiness{}, err
	}
	var target *CharterRuleSetProvinceReadiness
	for index := range readiness.Provinces {
		if readiness.Provinces[index].Province == strings.TrimSpace(province) {
			target = &readiness.Provinces[index]
			break
		}
	}
	if target == nil || !target.ReadyForActivation {
		return CharterRuleSetReadiness{}, ErrAdminConflict
	}
	plan, err := p.buildCharterProvinceActivationPlan(
		ctx,
		ruleSet.RuleSetID,
		target.Province,
	)
	if err != nil {
		return CharterRuleSetReadiness{}, err
	}
	tx, err := beginRuleGovernanceTx(ctx, p)
	if err != nil {
		return CharterRuleSetReadiness{}, err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	if _, err := tx.Exec(ctx, `
		SELECT pg_advisory_xact_lock(
			hashtextextended($1, 0)
		)`,
		"rule-province-activation:"+
			plan.ReleaseID+":"+plan.Province,
	); err != nil {
		return CharterRuleSetReadiness{}, err
	}
	if err := validateCharterProvinceActivationPlan(
		ctx,
		tx,
		plan,
	); err != nil {
		return CharterRuleSetReadiness{}, err
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO rule_province_activation (
			release_id, province, application_year, status,
			adapter_version, adapter_sha256, plan_snapshot_sha256,
			manifest_sha256, manifest, rule_set_ids,
			rule_version_keys, execution_snapshot_sha256s,
			data_revision_set_id,
			activated_by, activation_reason, activated_at, updated_at
		) VALUES (
			$1, $2, $3, 'ACTIVE', $4, $5, $6, $7, $8::jsonb,
			$9, $10, $11, $12, $13, $14,
			clock_timestamp(), clock_timestamp()
		)
		ON CONFLICT (release_id, province, application_year) DO UPDATE SET
			status = 'ACTIVE',
			adapter_version = EXCLUDED.adapter_version,
			adapter_sha256 = EXCLUDED.adapter_sha256,
			plan_snapshot_sha256 = EXCLUDED.plan_snapshot_sha256,
			manifest_sha256 = EXCLUDED.manifest_sha256,
			manifest = EXCLUDED.manifest,
			rule_set_ids = EXCLUDED.rule_set_ids,
			rule_version_keys = EXCLUDED.rule_version_keys,
			execution_snapshot_sha256s =
				EXCLUDED.execution_snapshot_sha256s,
			data_revision_set_id = EXCLUDED.data_revision_set_id,
			activated_by = EXCLUDED.activated_by,
			activation_reason = EXCLUDED.activation_reason,
			activated_at = clock_timestamp(),
			suspended_at = NULL,
			updated_at = clock_timestamp()`,
		plan.ReleaseID,
		plan.Province,
		plan.ApplicationYear,
		target.AdapterVersion,
		target.AdapterSHA256,
		target.PlanSnapshotSHA256,
		plan.ManifestSHA256,
		string(plan.Manifest),
		plan.RuleSetIDs,
		plan.RuleVersionKeys,
		plan.ExecutionSnapshotSHA256s,
		plan.DataRevisionSetID,
		accountID,
		reason,
	); err != nil {
		return CharterRuleSetReadiness{}, err
	}
	if err := tx.Commit(ctx); err != nil {
		return CharterRuleSetReadiness{}, err
	}
	return p.charterRuleSetReadiness(ctx, ruleSet)
}

type charterProvinceActivationPlan struct {
	ReleaseID                string
	Province                 string
	ApplicationYear          int
	RuleSetIDs               []string
	RuleVersionKeys          []string
	ExecutionSnapshotSHA256s []string
	DataRevisionSetID        string
	Manifest                 []byte
	ManifestSHA256           string
}

func (p *PostgresAdmin) buildCharterProvinceActivationPlan(
	ctx context.Context,
	requestedRuleSetID string,
	province string,
) (charterProvinceActivationPlan, error) {
	province = strings.TrimSpace(province)
	var releaseID string
	var applicationYear int
	if err := p.pool.QueryRow(ctx, `
		SELECT runtime.release_id,
		       MIN(template.application_year)
		FROM release_charter_rule_set link
		JOIN release runtime
		  ON runtime.release_id = link.release_id
		 AND runtime.status = 'PUBLISHED'
		 AND runtime.revoked_at IS NULL
		JOIN charter_rule_set ruleset
		  ON ruleset.rule_set_id = link.rule_set_id
		JOIN charter_rule_set_candidate member
		  ON member.rule_set_id = ruleset.rule_set_id
		JOIN rule_extraction_candidate candidate
		  ON candidate.candidate_id = member.candidate_id
		JOIN rule_template template
		  ON template.template_id = candidate.rule_template_id
		WHERE ruleset.rule_set_id = $1::uuid
		  AND ruleset.status = 'PUBLISHED'
		GROUP BY runtime.release_id, runtime.published_at,
		         runtime.created_at
		ORDER BY runtime.published_at DESC NULLS LAST,
		         runtime.created_at DESC,
		         runtime.release_id DESC
		LIMIT 1`,
		requestedRuleSetID,
	).Scan(&releaseID, &applicationYear); err != nil {
		return charterProvinceActivationPlan{}, err
	}
	dataRevisionSetID, err := currentAdmissionProvinceRevisionSetID(
		ctx,
		p.pool,
		province,
		applicationYear,
	)
	if err != nil {
		return charterProvinceActivationPlan{}, err
	}
	ruleSetIDs, err := charterReleaseProvinceRuleSetIDs(
		ctx,
		p.pool,
		releaseID,
		province,
		applicationYear,
	)
	if err != nil {
		return charterProvinceActivationPlan{}, err
	}
	if !slices.Contains(ruleSetIDs, requestedRuleSetID) {
		return charterProvinceActivationPlan{}, ErrAdminConflict
	}
	snapshotHashes := make([]string, 0, len(ruleSetIDs))
	for _, ruleSetID := range ruleSetIDs {
		ruleSet, err := p.loadCharterRuleSetByID(ctx, ruleSetID)
		if err != nil {
			return charterProvinceActivationPlan{}, err
		}
		if ruleSet.Status != "PUBLISHED" {
			return charterProvinceActivationPlan{}, ErrAdminConflict
		}
		readiness, err := p.charterRuleSetReadiness(ctx, ruleSet)
		if err != nil {
			return charterProvinceActivationPlan{}, err
		}
		ready := false
		for _, item := range readiness.Provinces {
			if item.Province == province && item.ReadyForActivation {
				ready = true
				break
			}
		}
		if !ready || readiness.ExecutionSnapshotSHA256 == "" {
			return charterProvinceActivationPlan{}, ErrAdminConflict
		}
		snapshot, err := p.charterRuleSetExecutionSnapshot(ctx, ruleSet)
		if err != nil {
			return charterProvinceActivationPlan{}, err
		}
		if snapshot.SnapshotSHA256 != readiness.ExecutionSnapshotSHA256 {
			return charterProvinceActivationPlan{}, ErrAdminConflict
		}
		snapshotHashes = append(
			snapshotHashes,
			ruleSetID+"="+snapshot.SnapshotSHA256,
		)
	}
	ruleVersionKeys, err := charterReleaseProvinceRuleVersionKeys(
		ctx,
		p.pool,
		releaseID,
		province,
		applicationYear,
	)
	if err != nil {
		return charterProvinceActivationPlan{}, err
	}
	manifestValue := map[string]any{
		"version":                    "release-province-activation-v1",
		"release_id":                 releaseID,
		"data_revision_set_id":       dataRevisionSetID,
		"province":                   province,
		"application_year":           applicationYear,
		"rule_set_ids":               ruleSetIDs,
		"rule_version_keys":          ruleVersionKeys,
		"execution_snapshot_sha256s": snapshotHashes,
	}
	manifest, err := json.Marshal(manifestValue)
	if err != nil {
		return charterProvinceActivationPlan{}, err
	}
	digest := sha256.Sum256(manifest)
	return charterProvinceActivationPlan{
		ReleaseID:                releaseID,
		Province:                 province,
		ApplicationYear:          applicationYear,
		RuleSetIDs:               ruleSetIDs,
		RuleVersionKeys:          ruleVersionKeys,
		ExecutionSnapshotSHA256s: snapshotHashes,
		DataRevisionSetID:        dataRevisionSetID,
		Manifest:                 manifest,
		ManifestSHA256:           hex.EncodeToString(digest[:]),
	}, nil
}

func charterReleaseProvinceRuleSetIDs(
	ctx context.Context,
	q charterSnapshotQuerier,
	releaseID string,
	province string,
	applicationYear int,
) ([]string, error) {
	rows, err := q.Query(ctx, `
		SELECT DISTINCT ruleset.rule_set_id::text
		FROM release_charter_rule_set link
		JOIN charter_rule_set ruleset
		  ON ruleset.rule_set_id = link.rule_set_id
		JOIN charter_rule_set_candidate member
		  ON member.rule_set_id = ruleset.rule_set_id
		JOIN rule_extraction_candidate candidate
		  ON candidate.candidate_id = member.candidate_id
		JOIN rule_template template
		  ON template.template_id = candidate.rule_template_id
		WHERE link.release_id = $1
		  AND ruleset.status = 'PUBLISHED'
		  AND $2 = ANY(ruleset.selected_provinces)
		  AND template.application_year = $3
		ORDER BY ruleset.rule_set_id::text`,
		releaseID,
		province,
		applicationYear,
	)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	result := []string{}
	for rows.Next() {
		var value string
		if err := rows.Scan(&value); err != nil {
			return nil, err
		}
		result = append(result, value)
	}
	return result, rows.Err()
}

func charterReleaseProvinceRuleVersionKeys(
	ctx context.Context,
	q charterSnapshotQuerier,
	releaseID string,
	province string,
	applicationYear int,
) ([]string, error) {
	rows, err := q.Query(ctx, `
		SELECT rule_id || '@' || version::text
		FROM rule_version
		WHERE release_id = $1
		  AND review_status = 'PUBLISHED'
		  AND scope->>'province' = $2
		  AND (scope->>'application_year')::int = $3
		ORDER BY rule_id, version`,
		releaseID,
		province,
		applicationYear,
	)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	result := []string{}
	for rows.Next() {
		var value string
		if err := rows.Scan(&value); err != nil {
			return nil, err
		}
		result = append(result, value)
	}
	return result, rows.Err()
}

func validateCharterProvinceActivationPlan(
	ctx context.Context,
	q charterSnapshotQuerier,
	plan charterProvinceActivationPlan,
) error {
	ruleSetIDs, err := charterReleaseProvinceRuleSetIDs(
		ctx,
		q,
		plan.ReleaseID,
		plan.Province,
		plan.ApplicationYear,
	)
	if err != nil {
		return err
	}
	if !slices.Equal(ruleSetIDs, plan.RuleSetIDs) {
		return ErrAdminConflict
	}
	ruleVersionKeys, err := charterReleaseProvinceRuleVersionKeys(
		ctx,
		q,
		plan.ReleaseID,
		plan.Province,
		plan.ApplicationYear,
	)
	if err != nil {
		return err
	}
	if !slices.Equal(ruleVersionKeys, plan.RuleVersionKeys) {
		return ErrAdminConflict
	}
	dataRevisionSetID, err := currentAdmissionProvinceRevisionSetID(
		ctx,
		q,
		plan.Province,
		plan.ApplicationYear,
	)
	if err != nil || dataRevisionSetID != plan.DataRevisionSetID {
		return ErrAdminConflict
	}
	for index, ruleSetID := range plan.RuleSetIDs {
		ruleSet, err := loadCharterRuleSetByIDWithQuerier(
			ctx,
			q,
			ruleSetID,
		)
		if err != nil {
			return err
		}
		if ruleSet.Status != "PUBLISHED" {
			return ErrAdminConflict
		}
		snapshot, err := loadCharterRuleSetExecutionSnapshot(
			ctx,
			q,
			ruleSet,
		)
		if err != nil {
			return err
		}
		if plan.ExecutionSnapshotSHA256s[index] !=
			ruleSetID+"="+snapshot.SnapshotSHA256 {
			return ErrAdminConflict
		}
	}
	return nil
}

func ruleSetApplicationYear(
	ctx context.Context,
	p *PostgresAdmin,
	ruleSet CharterRuleSet,
) int {
	var year int
	_ = p.pool.QueryRow(ctx, `
		SELECT MIN(template.application_year)
		FROM charter_rule_set_candidate member
		JOIN rule_extraction_candidate candidate
		  ON candidate.candidate_id = member.candidate_id
		JOIN rule_template template
		  ON template.template_id = candidate.rule_template_id
		WHERE member.rule_set_id = $1::uuid`,
		ruleSet.RuleSetID,
	).Scan(&year)
	return year
}

func (p *PostgresAdmin) SuspendCharterRuleSetProvince(
	ctx context.Context,
	accountID string,
	ruleSetID string,
	province string,
	reason string,
) (CharterRuleSetReadiness, error) {
	if err := p.RequireRole(ctx, accountID, "RULE_PUBLISHER"); err != nil {
		return CharterRuleSetReadiness{}, err
	}
	reason = strings.TrimSpace(reason)
	if reason == "" {
		return CharterRuleSetReadiness{}, ErrAdminConflict
	}
	ruleSet, err := p.loadCharterRuleSetByID(ctx, ruleSetID)
	if err != nil {
		return CharterRuleSetReadiness{}, err
	}
	if _, err := p.pool.Exec(ctx, `
		UPDATE rule_province_activation
		SET status = 'SUSPENDED',
		    activated_at = NULL,
		    activated_by = NULL,
		    suspended_at = clock_timestamp(),
		    activation_reason = $3,
		    updated_at = clock_timestamp()
		WHERE province = $2
		  AND $1 = ANY(rule_set_ids)
		  AND status = 'ACTIVE'`,
		ruleSet.RuleSetID,
		strings.TrimSpace(province),
		reason,
	); err != nil {
		return CharterRuleSetReadiness{}, err
	}
	return p.charterRuleSetReadiness(ctx, ruleSet)
}

func normalizedRuleSetProvinces(values []string) []string {
	seen := map[string]bool{}
	result := []string{}
	for _, value := range values {
		value = strings.TrimSpace(value)
		if value == "" || seen[value] {
			continue
		}
		seen[value] = true
		result = append(result, value)
	}
	sort.Strings(result)
	return result
}

func charterRuleSetHash(
	candidates []charterRuleCandidate,
	provinces []string,
) string {
	identities := []string{}
	for _, candidate := range candidates {
		if candidate.SemanticIdentitySHA256 != "" {
			version := candidate.SemanticIdentityVersion
			if version == "" {
				version = "semantic-rules-v1"
			}
			identities = append(
				identities,
				version+"\x00"+candidate.SemanticIdentitySHA256,
			)
		}
	}
	if len(identities) > 0 {
		sort.Strings(identities)
		digest := sha256.Sum256([]byte(
			"semantic-rules-v2\x00" +
				strings.Join(normalizedRuleSetProvinces(provinces), "\x00") +
				"\x00" + strings.Join(identities, "\x00"),
		))
		return hex.EncodeToString(digest[:])
	}
	parts := []string{strings.Join(provinces, "\x00")}
	for _, candidate := range candidates {
		parts = append(
			parts,
			candidate.CandidateID+"\x00"+candidate.NormalizedRule,
		)
	}
	digest := sha256.Sum256([]byte(strings.Join(parts, "\x00")))
	return hex.EncodeToString(digest[:])
}

type charterEligibilityAdvisoryIdentity struct {
	AdvisoryID       string                                      `json:"advisory_id"`
	AdvisoryKey      string                                      `json:"advisory_key"`
	ConditionText    string                                      `json:"condition_text"`
	Message          string                                      `json:"message"`
	ScopeBasis       string                                      `json:"scope_basis"`
	MajorNames       []string                                    `json:"major_names"`
	AudienceField    string                                      `json:"audience_field"`
	AudienceValues   []string                                    `json:"audience_values"`
	ContentSHA256    string                                      `json:"content_sha256"`
	PolicyReferences []charterEligibilityPolicyReferenceIdentity `json:"policy_references,omitempty"`
}

type charterEligibilityPolicyReferenceIdentity struct {
	PolicyIdentityID string `json:"policy_identity_id"`
	RevisionID       string `json:"revision_id"`
	ClauseID         string `json:"clause_id"`
	ClausePath       string `json:"clause_path"`
	RevisionSHA256   string `json:"revision_sha256"`
	ClauseSHA256     string `json:"clause_sha256"`
}

func charterEligibilityAdvisoriesHash(
	advisories []CharterEligibilityAdvisory,
	selectedProvinces []string,
) string {
	items := []charterEligibilityAdvisoryIdentity{}
	for _, advisory := range advisories {
		if advisory.ReviewStatus != "APPROVED" {
			continue
		}
		items = append(items, charterEligibilityAdvisoryIdentity{
			AdvisoryID:     advisory.AdvisoryID,
			AdvisoryKey:    advisory.AdvisoryKey,
			ConditionText:  advisory.ConditionText,
			Message:        advisory.Message,
			ScopeBasis:     advisory.ScopeBasis,
			MajorNames:     append([]string(nil), advisory.MajorNames...),
			AudienceField:  advisory.AudienceField,
			AudienceValues: append([]string(nil), advisory.AudienceValues...),
			ContentSHA256:  advisory.ContentSHA256,
			PolicyReferences: approvedCharterPolicyReferenceIdentities(
				advisory.PolicyReferences,
			),
		})
	}
	sort.Slice(items, func(i, j int) bool {
		return items[i].AdvisoryID < items[j].AdvisoryID
	})
	encoded, _ := json.Marshal(map[string]any{
		"version":            "eligibility-advisory-v1",
		"selected_provinces": normalizedRuleSetProvinces(selectedProvinces),
		"advisories":         items,
	})
	sum := sha256.Sum256(encoded)
	return hex.EncodeToString(sum[:])
}

func approvedCharterPolicyReferenceIdentities(
	references []CharterEligibilityPolicyReference,
) []charterEligibilityPolicyReferenceIdentity {
	items := []charterEligibilityPolicyReferenceIdentity{}
	for _, reference := range references {
		if reference.ReviewStatus != "APPROVED" {
			continue
		}
		items = append(items, charterEligibilityPolicyReferenceIdentity{
			PolicyIdentityID: reference.PolicyIdentityID,
			RevisionID:       reference.RevisionID,
			ClauseID:         reference.ClauseID,
			ClausePath:       reference.ClausePath,
			RevisionSHA256:   reference.RevisionSHA256,
			ClauseSHA256:     reference.ClauseSHA256,
		})
	}
	sort.Slice(items, func(i, j int) bool {
		if items[i].PolicyIdentityID != items[j].PolicyIdentityID {
			return items[i].PolicyIdentityID < items[j].PolicyIdentityID
		}
		if items[i].RevisionID != items[j].RevisionID {
			return items[i].RevisionID < items[j].RevisionID
		}
		return items[i].ClausePath < items[j].ClausePath
	})
	return items
}

func approvedCharterEligibilityAdvisoryCount(
	advisories []CharterEligibilityAdvisory,
) int {
	count := 0
	for _, advisory := range advisories {
		if advisory.ReviewStatus == "APPROVED" {
			count++
		}
	}
	return count
}

func createEligibilityAdvisoryPublications(
	ctx context.Context,
	tx pgx.Tx,
	ruleSetID string,
	batchID string,
	docID string,
	selectedProvinces []string,
	advisories []CharterEligibilityAdvisory,
) error {
	var universityID int64
	var applicationYear int
	if err := tx.QueryRow(ctx, `
		SELECT revision.university_id, revision.application_year
		FROM rule_extraction_batch batch
		JOIN charter_revision revision
		  ON revision.revision_id = $3::uuid
		WHERE batch.batch_id = $1::uuid
		  AND $2 = 'charter:' || revision.revision_id::text`,
		batchID,
		docID,
		strings.TrimPrefix(docID, "charter:"),
	).Scan(
		&universityID,
		&applicationYear,
	); err != nil {
		return ErrAdminConflict
	}
	for _, advisory := range advisories {
		if advisory.ReviewStatus != "APPROVED" {
			continue
		}
		if _, err := tx.Exec(ctx, `
			INSERT INTO charter_rule_set_advisory (
				rule_set_id, advisory_id, batch_id
			) VALUES ($1::uuid, $2::uuid, $3::uuid)
			ON CONFLICT DO NOTHING`,
			ruleSetID,
			advisory.AdvisoryID,
			batchID,
		); err != nil {
			return err
		}
		if !eligibilityAdvisoryRequiresPlanBinding(advisory.ScopeBasis) {
			continue
		}
		rows, err := tx.Query(ctx, `
			SELECT plan.province, plan.year, plan.category,
			       plan.batch, plan.major_group, plan.major_code,
			       plan.major_name, current.revision_id
			FROM enrollment_plan plan
			JOIN admission_data_current_revision current
			  ON current.province = plan.province
			 AND current.application_year = plan.year
			 AND current.category = plan.category
			 AND current.batch = plan.batch
			WHERE plan.university_id = $1
			  AND plan.year = $2
			  AND plan.province = ANY($3::text[])
			  AND plan.major_name = ANY($4::text[])
			  AND plan.plan_program_type = 'NORMAL'
			ORDER BY plan.province, plan.category, plan.batch,
			         plan.major_group, plan.major_code`,
			universityID,
			applicationYear,
			selectedProvinces,
			advisory.MajorNames,
		)
		if err != nil {
			return err
		}
		planBindings := []eligibilityAdvisoryPlanBinding{}
		seenBindings := map[eligibilityAdvisoryPlanBindingKey]struct{}{}
		for rows.Next() {
			var province, category, batch string
			var majorGroup, majorCode, majorName, dataRevisionID string
			var year int
			if err := rows.Scan(
				&province,
				&year,
				&category,
				&batch,
				&majorGroup,
				&majorCode,
				&majorName,
				&dataRevisionID,
			); err != nil {
				rows.Close()
				return err
			}
			key := eligibilityAdvisoryPlanBindingKey{
				Province:   province,
				Year:       year,
				Category:   category,
				Batch:      batch,
				MajorGroup: majorGroup,
				MajorCode:  majorCode,
			}
			if _, exists := seenBindings[key]; exists {
				continue
			}
			seenBindings[key] = struct{}{}
			dependency, err := json.Marshal(map[string]any{
				"version":          "eligibility-advisory-binding-v1",
				"advisory_sha256":  advisory.ContentSHA256,
				"province":         province,
				"application_year": year,
				"category":         category,
				"batch":            batch,
				"major_group":      majorGroup,
				"major_code":       majorCode,
				"major_name":       majorName,
			})
			if err != nil {
				rows.Close()
				return err
			}
			digest := sha256.Sum256(dependency)
			planBindings = append(
				planBindings,
				eligibilityAdvisoryPlanBinding{
					Province:         province,
					Year:             year,
					Category:         category,
					Batch:            batch,
					MajorGroup:       majorGroup,
					MajorCode:        majorCode,
					MajorName:        majorName,
					DataRevisionID:   dataRevisionID,
					DependencySHA256: hex.EncodeToString(digest[:]),
				},
			)
		}
		if err := rows.Err(); err != nil {
			rows.Close()
			return err
		}
		rows.Close()
		if len(planBindings) == 0 {
			// 该提醒在所选的这些省份没有对应招生计划专业，省份投影
			// 将标记为 NOT_APPLICABLE，而不是阻断整份章程批准。
			continue
		}
		for _, binding := range planBindings {
			if _, err := tx.Exec(ctx, `
				INSERT INTO eligibility_advisory_binding (
					advisory_binding_id, rule_set_id, advisory_id,
					data_revision_id, province, application_year,
					category, batch, major_group, major_code, major_name,
					dependency_sha256
				) VALUES (
					$1::uuid, $2::uuid, $3::uuid, $4, $5, $6, $7,
					$8, $9, $10, $11, $12
				)`,
				uuid.NewString(),
				ruleSetID,
				advisory.AdvisoryID,
				binding.DataRevisionID,
				binding.Province,
				binding.Year,
				binding.Category,
				binding.Batch,
				binding.MajorGroup,
				binding.MajorCode,
				binding.MajorName,
				binding.DependencySHA256,
			); err != nil {
				return err
			}
		}
	}
	return nil
}

func charterRuleSetRevisionID(docID string) (string, error) {
	const prefix = "charter:"
	docID = strings.TrimSpace(docID)
	if !strings.HasPrefix(docID, prefix) {
		return "", ErrAdminConflict
	}
	value := strings.TrimPrefix(docID, prefix)
	if _, err := uuid.Parse(value); err != nil {
		return "", ErrAdminConflict
	}
	return value, nil
}
