package gateway

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"

	"github.com/choucisan/ai-gaokao-counselor/internal/algo/biz"
	"github.com/choucisan/ai-gaokao-counselor/internal/algo/data"
)

var (
	ErrAdminForbidden                 = errors.New("ADMIN_FORBIDDEN")
	ErrAdminNotFound                  = errors.New("ADMIN_NOT_FOUND")
	ErrAdminConflict                  = errors.New("ADMIN_CONFLICT")
	ErrAdminPolicyReferenceUnresolved = errors.New(
		"ADVISORY_POLICY_REFERENCE_UNRESOLVED",
	)
	ErrAdminDeprecated      = errors.New("ADMIN_WORKFLOW_DEPRECATED")
	ErrAdminRevisionInvalid = errors.New("ADMIN_REVISION_INVALID")
)

type AdminBatch struct {
	BatchID                   string
	ReleaseID                 string
	Status                    string
	ExtractionContractVersion string
	SourceSnapshotSHA256      string
	PromptTemplateKey         string
	PromptTemplateVersion     string
	ResponseSchemaKey         string
	ResponseSchemaVersion     string
	ModelID                   string
	CreatedBy                 string
	CreatedAt                 time.Time
	CompletedAt               *time.Time
	ErrorMessage              string
	CandidateCount            int
	PendingCount              int
	ApprovedCount             int
	RejectedCount             int
	SchoolNames               []string
	ApplicationYears          []int32
	ReviewPlanStatus          string
	CompletedBatchCount       int
	TotalBatchCount           int
	ProcessedUnitCount        int
	TotalUnitCount            int
	ElapsedSeconds            int32
	ProgressState             string
	RecoveryCount             int
	Retryable                 bool
	LastFailureCode           string
	ContentFailureCount       int
	ActiveCallCount           int
}

type AdminCandidate struct {
	CandidateID              string
	BatchID                  string
	DocID                    string
	ChunkID                  string
	SourceSection            string
	SourceText               string
	SourceSHA256             string
	ClauseClassification     string
	NormalizedRuleJSON       string
	ScopeCompilationJSON     string
	ScopeConfirmationJSON    string
	CompileStatus            string
	CompileReason            string
	RequiresManualReview     bool
	RuleTemplateID           string
	RuleBindingID            string
	MappingSummaryJSON       string
	ReviewStatus             string
	ReviewedBy               string
	ReviewedAt               *time.Time
	PromotedRuleID           string
	PromotedRuleVersion      int
	CreatedAt                time.Time
	AuditFindingIndex        int
	AuditFindingKind         string
	AuditFindingQuote        string
	AuditFindingReason       string
	AuditDisposition         string
	AuditDispositionReason   string
	AuditResolvedCandidateID string
	SemanticRuleID           string
	SemanticIdentitySHA256   string
	SemanticIdentityVersion  string
	SemanticRepresentativeID string
	SemanticMemberIDs        []string
	MergedCandidateCount     int
	MergedEvidenceCount      int
	SourcePriority           int
	ScopeContext             *AdminRuleScopeContext
	ScopeVerification        *RuleScopeVerification
}

type AdminRuleScopeMajor struct {
	MajorCode string
	MajorName string
}

type AdminRuleScopeContext struct {
	UniversityID    int64
	UniversityName  string
	SchoolID        string
	Province        string
	ApplicationYear int
	Category        string
	Batch           string
	MajorGroup      string
	MajorCode       string
	SelectedMajor   string
	Majors          []AdminRuleScopeMajor
}

type AdminRule struct {
	RuleID                  string
	Version                 int
	RuleKey                 string
	RuleType                string
	ScopeJSON               string
	RequiredFieldsJSON      string
	ExpressionJSON          string
	ReasonCode              string
	ReviewStatus            string
	ReleaseID               string
	ReviewedBy              string
	PublishedBy             string
	FailureReason           string
	ScopeVerificationStatus string
}

type RuleCandidateRevision struct {
	CandidateID     string `json:"candidate_id"`
	CompileStatus   string `json:"compile_status"`
	CompileReason   string `json:"compile_reason"`
	SupersedesID    string `json:"supersedes_candidate_id"`
	ReviewPlanStale bool   `json:"review_plan_stale"`
}

type BindingExceptionCluster struct {
	ClusterID                 string
	DataRevisionID            string
	ReleaseID                 string
	Province                  string
	ApplicationYear           int
	Category                  string
	Batch                     string
	Kind                      string
	SourceMajorName           string
	AdapterVersion            string
	AdapterSHA256             string
	Status                    string
	MemberCount               int
	ResolutionKind            string
	TargetMajorName           string
	ResolutionReason          string
	ReviewedBy                string
	ResolutionAt              *time.Time
	SuggestedTargetMajorName  string
	SuggestedTargetMajorGroup string
	SuggestedTargetMajorCode  string
	SuggestionRationale       string
	SuggestionStatus          string
	SuggestionModelID         string
}

type BindingExceptionResolutionInput struct {
	ClusterID       string
	ResolutionKind  string
	TargetMajorName string
	Reason          string
	IdempotencyKey  string
}

type AdminStore interface {
	Roles(context.Context, string) ([]string, error)
	RequireAdmin(context.Context, string) error
	RequireRole(context.Context, string, string) error
	ListBatches(context.Context, string, int, int) ([]AdminBatch, error)
	GetBatch(context.Context, string) (AdminBatch, []AdminCandidate, error)
	ReviewCandidate(context.Context, string, string, string) error
	ReviseCandidate(context.Context, string, string, json.RawMessage, string, string) (RuleCandidateRevision, error)
	GetCharterRuleReview(context.Context, string, string, string) (CharterRuleReview, error)
	SubmitRuleExtractionFeedback(context.Context, string, RuleExtractionFeedbackInput) (CharterRuleReview, error)
	RetryRuleReextractionJob(context.Context, string, string) (CharterRuleReview, error)
	CompleteCharterRuleExtractionReview(context.Context, string, string, string) (CharterRuleReview, error)
	ConfirmCharterRuleAllMajors(context.Context, string, CharterRuleScopeConfirmationInput) (CharterRuleReview, error)
	SetCharterRuleSourceUnitDisposition(context.Context, string, CharterRuleSourceUnitDispositionInput) (CharterRuleReview, error)
	ReviewCharterEligibilityAdvisory(context.Context, string, CharterEligibilityAdvisoryReviewInput) (CharterEligibilityAdvisoryReviewResult, error)
	ReviewCharterGlobalHealthPrerequisite(context.Context, string, CharterGlobalHealthPrerequisiteReviewInput) (CharterGlobalHealthPrerequisiteReviewResult, error)
	CreateCharterAdvisoryResolutionCase(context.Context, string, CharterAdvisoryResolutionCaseInput) (CharterAdvisoryResolutionCase, error)
	TransitionCharterAdvisoryResolutionCase(context.Context, string, CharterAdvisoryResolutionTransitionInput) (CharterAdvisoryResolutionCase, error)
	SetCharterPublicationSuspension(context.Context, string, CharterPublicationSuspensionInput) (CharterPublicationSuspension, error)
	PublishRuleExtractionSkill(context.Context, string, string) (RuleExtractionSkill, error)
	PromoteCandidate(context.Context, string, string) (string, int, error)
	AttestCoverage(context.Context, string, string, string, map[string]any, string) error
	PrepareRuleReview(context.Context, string, string, string) (RuleReviewPlan, error)
	GetRuleReviewPlan(context.Context, string) (RuleReviewPlan, error)
	ListBindingExceptionClusters(context.Context, string) ([]BindingExceptionCluster, error)
	ResolveBindingExceptionCluster(context.Context, string, BindingExceptionResolutionInput) (BindingExceptionCluster, error)
	SubmitRuleReview(context.Context, string, string, int64, string, []RuleReviewDecision, []RuleAuditDisposition, []RuleCoverageSignoff) (RuleReviewPlan, error)
	ConfirmRuleScopeVerification(context.Context, string, string, string, string, int64, string, string, string) (RuleReviewPlan, error)
	EvaluateRuleRelease(context.Context, string) (RuleReleaseReadiness, error)
	PublishRuleReview(context.Context, string, string) (RuleReviewPlan, error)
	ListRules(context.Context, string, int, int) ([]AdminRule, error)
	TransitionRule(context.Context, string, string, int, string, string, string) error
	QueryEnrollmentPlans(context.Context, string, EnrollmentPlanQueryFilter) (EnrollmentPlanQueryResult, error)
}

type CharterEligibilityAdvisoryReviewResult struct {
	AdvisoryID   string `json:"advisory_id"`
	ReviewStatus string `json:"review_status"`
	ReviewedBy   string `json:"reviewed_by"`
	ReviewedAt   string `json:"reviewed_at"`
	ReviewNote   string `json:"review_note"`
}

type PostgresAdmin struct {
	pool      *pgxpool.Pool
	lifecycle *data.RuleLifecycleRepo
}

func NewPostgresAdmin(pool *pgxpool.Pool) (*PostgresAdmin, error) {
	if pool == nil {
		return nil, fmt.Errorf("PostgresAdmin requires a database pool")
	}
	return &PostgresAdmin{
		pool:      pool,
		lifecycle: data.NewRuleLifecycleRepo(data.NewDataFromPool(pool)),
	}, nil
}

func (p *PostgresAdmin) Roles(ctx context.Context, accountID string) ([]string, error) {
	rows, err := p.pool.Query(
		ctx,
		`SELECT role FROM employee_role
		 WHERE employee_id = $1::uuid
		 ORDER BY role`,
		accountID,
	)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	roles := []string{}
	for rows.Next() {
		var role string
		if err := rows.Scan(&role); err != nil {
			return nil, err
		}
		roles = append(roles, role)
	}
	return roles, rows.Err()
}

func (p *PostgresAdmin) RequireRole(ctx context.Context, accountID, role string) error {
	var exists bool
	err := p.pool.QueryRow(
		ctx,
		`SELECT EXISTS (
			SELECT 1
			FROM employee_role AS role
			JOIN employee_account AS employee
			  ON employee.employee_id = role.employee_id
			WHERE role.employee_id = $1::uuid
			  AND role.role = $2
			  AND employee.status = 'ACTIVE'
		 )`,
		accountID,
		role,
	).Scan(&exists)
	if err != nil {
		return err
	}
	if !exists {
		return ErrAdminForbidden
	}
	return nil
}

func (p *PostgresAdmin) requireAnyRole(
	ctx context.Context,
	accountID string,
	allowed ...string,
) error {
	roles, err := p.Roles(ctx, accountID)
	if err != nil {
		return err
	}
	wanted := make(map[string]bool, len(allowed))
	for _, role := range allowed {
		wanted[role] = true
	}
	for _, role := range roles {
		if wanted[role] {
			return nil
		}
	}
	return ErrAdminForbidden
}

func (p *PostgresAdmin) RequireAdmin(ctx context.Context, accountID string) error {
	var exists bool
	err := p.pool.QueryRow(
		ctx,
		`SELECT EXISTS (
			SELECT 1
			FROM employee_role AS role
			JOIN employee_account AS employee
			  ON employee.employee_id = role.employee_id
			WHERE role.employee_id = $1::uuid
			  AND employee.status = 'ACTIVE'
		 )`,
		accountID,
	).Scan(&exists)
	if err != nil {
		return err
	}
	if !exists {
		return ErrAdminForbidden
	}
	return nil
}

func (p *PostgresAdmin) ListBatches(
	ctx context.Context,
	status string,
	limit int,
	offset int,
) ([]AdminBatch, error) {
	if limit <= 0 || limit > 100 {
		limit = 50
	}
	if offset < 0 {
		offset = 0
	}
	rows, err := p.pool.Query(
		ctx,
		`WITH candidate_stats AS (
		     SELECT candidate.batch_id,
		            COUNT(*)::int AS candidate_count,
		            COUNT(*) FILTER (
		                WHERE candidate.review_status = 'PENDING'
		            )::int AS pending_count,
		            COUNT(*) FILTER (
		                WHERE candidate.review_status = 'APPROVED'
		            )::int AS approved_count,
		            COUNT(*) FILTER (
		                WHERE candidate.review_status = 'REJECTED'
		            )::int AS rejected_count
		     FROM rule_extraction_candidate candidate
		     WHERE NOT EXISTS (
		         SELECT 1
		         FROM rule_extraction_candidate_revision revision
		         WHERE revision.supersedes_candidate_id = candidate.candidate_id
		     )
		     GROUP BY candidate.batch_id
		 ),
		 batch_scopes AS (
		     SELECT plan.batch_id,
		            array_agg(DISTINCT university.name ORDER BY university.name)
		              AS school_names,
		            array_agg(
		                DISTINCT revision.application_year
		                ORDER BY revision.application_year
		            ) AS application_years
		     FROM rule_extraction_batch_plan plan
		     JOIN charter_revision revision
		       ON revision.revision_id = plan.source_revision_id
		     JOIN university
		       ON university.id = revision.university_id
		     GROUP BY plan.batch_id
		 ),
		 latest_plan AS (
		     SELECT DISTINCT ON (batch_id) batch_id, status
		     FROM rule_review_plan
		     ORDER BY batch_id, created_at DESC, plan_id DESC
		 ),
		 batch_progress_plan AS (
		     SELECT batch_id,
		            COALESCE(SUM(total_batches), 0)::int
		              AS total_batch_count,
		            COALESCE(SUM(total_units), 0)::int
		              AS total_unit_count
		     FROM rule_extraction_batch_plan
		     GROUP BY batch_id
		 ),
		 batch_progress_checkpoint AS (
		     SELECT checkpoint.batch_id,
		            COUNT(*)::int AS completed_batch_count,
		            COALESCE(
		                SUM(cardinality(checkpoint.unit_ids)),
		                0
		            )::int AS processed_unit_count,
		            COALESCE(
		                SUM(GREATEST(checkpoint.attempt_count - 1, 0)),
		                0
		            )::int AS recovery_count
		     FROM rule_extraction_batch_checkpoint checkpoint
		     GROUP BY checkpoint.batch_id
		 ),
		 batch_progress_content_failure AS (
		     SELECT disposition.batch_id,
		            COUNT(*)::int AS content_failure_count,
		            COALESCE(
		                (array_agg(
		                    disposition.failure_code
		                    ORDER BY disposition.unit_id
		                ))[1],
		                ''
		            ) AS content_failure_code
		     FROM rule_source_unit_disposition disposition
		     WHERE disposition.disposition = 'UNSUPPORTED'
		       AND COALESCE(disposition.failure_code, '') <> ''
		     GROUP BY disposition.batch_id
		 ),
		 batch_progress_runtime AS (
		     SELECT batch_id, state, recovery_count,
		            last_failure_code, retryable, active_call_count
		     FROM rule_extraction_batch_progress
		 )
		 SELECT batch.batch_id::text, batch.status,
		        batch.extraction_contract_version,
		        batch.source_snapshot_sha256,
		        batch.prompt_template_key, batch.prompt_template_version,
		        batch.response_schema_key, batch.response_schema_version,
		        batch.model_id, batch.created_by, batch.created_at,
		        batch.completed_at, COALESCE(batch.error_message, ''),
		        COALESCE(stats.candidate_count, 0),
		        COALESCE(stats.pending_count, 0),
		        COALESCE(stats.approved_count, 0),
		        COALESCE(stats.rejected_count, 0),
		        COALESCE(scopes.school_names, ARRAY[]::text[]),
		        COALESCE(scopes.application_years, ARRAY[]::integer[]),
		        COALESCE(plan.status, ''),
		        CASE
		            WHEN batch.status IN ('REVIEW_READY', 'IMPORTED') THEN
		                COALESCE(progress_plan.total_batch_count, 0)
		            ELSE COALESCE(checkpoint.completed_batch_count, 0)
		        END,
		        COALESCE(progress_plan.total_batch_count, 0),
		        CASE
		            WHEN batch.status IN ('REVIEW_READY', 'IMPORTED') THEN
		                COALESCE(progress_plan.total_unit_count, 0)
		            ELSE COALESCE(checkpoint.processed_unit_count, 0)
		        END,
		        COALESCE(progress_plan.total_unit_count, 0),
		        CASE
		            WHEN batch.completed_at IS NOT NULL THEN
		                GREATEST(
		                    0,
		                    EXTRACT(
		                        EPOCH FROM (
		                            batch.completed_at - batch.created_at
		                        )
		                    )
		                )::int
		            ELSE
		                GREATEST(
		                    0,
		                    EXTRACT(
		                        EPOCH FROM (NOW() - batch.created_at)
		                    )
		                )::int
		        END,
		        CASE
		            WHEN batch.status NOT IN ('EXTRACTING', 'FAILED')
		             AND COALESCE(
		                 content_failure.content_failure_count,
		                 0
		             ) > 0 THEN 'CONTENT_FAILURE'
		            WHEN batch.status NOT IN ('EXTRACTING', 'FAILED')
		                THEN 'COMPLETED'
		            WHEN batch.status = 'EXTRACTING'
		             AND COALESCE(runtime.state, '') =
		                 'INFRASTRUCTURE_FAILURE'
		                THEN 'INFRASTRUCTURE_FAILURE'
		            WHEN batch.status = 'EXTRACTING'
		             AND COALESCE(runtime.state, '') = 'RECOVERING'
		                THEN 'RECOVERING'
		            WHEN batch.status = 'EXTRACTING' THEN 'RUNNING'
		            ELSE batch.status
		        END,
		        GREATEST(
		            COALESCE(runtime.recovery_count, 0),
		            COALESCE(checkpoint.recovery_count, 0)
		        ),
		        COALESCE(runtime.retryable, FALSE)
		          AND batch.status = 'EXTRACTING',
		        COALESCE(
		            NULLIF(runtime.last_failure_code, ''),
		            content_failure.content_failure_code,
		            ''
		        ),
		        COALESCE(content_failure.content_failure_count, 0),
		        CASE
		            WHEN batch.status = 'EXTRACTING' THEN
		                COALESCE(runtime.active_call_count, 0)
		            ELSE 0
		        END
		 FROM rule_extraction_batch batch
		 LEFT JOIN candidate_stats stats
		   ON stats.batch_id = batch.batch_id
		 LEFT JOIN batch_scopes scopes
		   ON scopes.batch_id = batch.batch_id
		 LEFT JOIN latest_plan plan
		   ON plan.batch_id = batch.batch_id
		 LEFT JOIN batch_progress_plan progress_plan
		   ON progress_plan.batch_id = batch.batch_id
		 LEFT JOIN batch_progress_checkpoint checkpoint
		   ON checkpoint.batch_id = batch.batch_id
		 LEFT JOIN batch_progress_content_failure content_failure
		   ON content_failure.batch_id = batch.batch_id
		 LEFT JOIN batch_progress_runtime runtime
		   ON runtime.batch_id = batch.batch_id
		 WHERE ($1 = '' OR batch.status = $1)
		 ORDER BY batch.created_at DESC, batch.batch_id
		 LIMIT $2 OFFSET $3`,
		status,
		limit,
		offset,
	)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	batches := []AdminBatch{}
	for rows.Next() {
		var batch AdminBatch
		if err := rows.Scan(
			&batch.BatchID,
			&batch.Status,
			&batch.ExtractionContractVersion,
			&batch.SourceSnapshotSHA256,
			&batch.PromptTemplateKey,
			&batch.PromptTemplateVersion,
			&batch.ResponseSchemaKey,
			&batch.ResponseSchemaVersion,
			&batch.ModelID,
			&batch.CreatedBy,
			&batch.CreatedAt,
			&batch.CompletedAt,
			&batch.ErrorMessage,
			&batch.CandidateCount,
			&batch.PendingCount,
			&batch.ApprovedCount,
			&batch.RejectedCount,
			&batch.SchoolNames,
			&batch.ApplicationYears,
			&batch.ReviewPlanStatus,
			&batch.CompletedBatchCount,
			&batch.TotalBatchCount,
			&batch.ProcessedUnitCount,
			&batch.TotalUnitCount,
			&batch.ElapsedSeconds,
			&batch.ProgressState,
			&batch.RecoveryCount,
			&batch.Retryable,
			&batch.LastFailureCode,
			&batch.ContentFailureCount,
			&batch.ActiveCallCount,
		); err != nil {
			return nil, err
		}
		batches = append(batches, batch)
	}
	return batches, rows.Err()
}

func (p *PostgresAdmin) GetBatch(
	ctx context.Context,
	batchID string,
) (AdminBatch, []AdminCandidate, error) {
	var batch AdminBatch
	err := p.pool.QueryRow(
		ctx,
		`WITH candidate_stats AS (
		     SELECT candidate.batch_id,
		            COUNT(*)::int AS candidate_count,
		            COUNT(*) FILTER (
		                WHERE candidate.review_status = 'PENDING'
		            )::int AS pending_count,
		            COUNT(*) FILTER (
		                WHERE candidate.review_status = 'APPROVED'
		            )::int AS approved_count,
		            COUNT(*) FILTER (
		                WHERE candidate.review_status = 'REJECTED'
		            )::int AS rejected_count
		     FROM rule_extraction_candidate candidate
		     WHERE NOT EXISTS (
		         SELECT 1
		         FROM rule_extraction_candidate_revision revision
		         WHERE revision.supersedes_candidate_id = candidate.candidate_id
		     )
		     GROUP BY candidate.batch_id
		 ),
		 batch_scopes AS (
		     SELECT plan.batch_id,
		            array_agg(DISTINCT university.name ORDER BY university.name)
		              AS school_names,
		            array_agg(
		                DISTINCT revision.application_year
		                ORDER BY revision.application_year
		            ) AS application_years
		     FROM rule_extraction_batch_plan plan
		     JOIN charter_revision revision
		       ON revision.revision_id = plan.source_revision_id
		     JOIN university
		       ON university.id = revision.university_id
		     GROUP BY plan.batch_id
		 ),
		 latest_plan AS (
		     SELECT DISTINCT ON (batch_id) batch_id, status
		     FROM rule_review_plan
		     ORDER BY batch_id, created_at DESC, plan_id DESC
		 ),
		 batch_progress_plan AS (
		     SELECT batch_id,
		            COALESCE(SUM(total_batches), 0)::int
		              AS total_batch_count,
		            COALESCE(SUM(total_units), 0)::int
		              AS total_unit_count
		     FROM rule_extraction_batch_plan
		     GROUP BY batch_id
		 ),
		 batch_progress_checkpoint AS (
		     SELECT checkpoint.batch_id,
		            COUNT(*)::int AS completed_batch_count,
		            COALESCE(
		                SUM(cardinality(checkpoint.unit_ids)),
		                0
		            )::int AS processed_unit_count,
		            COALESCE(
		                SUM(GREATEST(checkpoint.attempt_count - 1, 0)),
		                0
		            )::int AS recovery_count
		     FROM rule_extraction_batch_checkpoint checkpoint
		     GROUP BY checkpoint.batch_id
		 ),
		 batch_progress_content_failure AS (
		     SELECT disposition.batch_id,
		            COUNT(*)::int AS content_failure_count,
		            COALESCE(
		                (array_agg(
		                    disposition.failure_code
		                    ORDER BY disposition.unit_id
		                ))[1],
		                ''
		            ) AS content_failure_code
		     FROM rule_source_unit_disposition disposition
		     WHERE disposition.disposition = 'UNSUPPORTED'
		       AND COALESCE(disposition.failure_code, '') <> ''
		     GROUP BY disposition.batch_id
		 ),
		 batch_progress_runtime AS (
		     SELECT batch_id, state, recovery_count,
		            last_failure_code, retryable, active_call_count
		     FROM rule_extraction_batch_progress
		 )
		 SELECT batch.batch_id::text, batch.status,
		        batch.extraction_contract_version,
		        batch.source_snapshot_sha256,
		        batch.prompt_template_key, batch.prompt_template_version,
		        batch.response_schema_key, batch.response_schema_version,
		        batch.model_id, batch.created_by, batch.created_at,
		        batch.completed_at, COALESCE(batch.error_message, ''),
		        COALESCE(stats.candidate_count, 0),
		        COALESCE(stats.pending_count, 0),
		        COALESCE(stats.approved_count, 0),
		        COALESCE(stats.rejected_count, 0),
		        COALESCE(scopes.school_names, ARRAY[]::text[]),
		        COALESCE(scopes.application_years, ARRAY[]::integer[]),
		        COALESCE(plan.status, ''),
		        CASE
		            WHEN batch.status IN ('REVIEW_READY', 'IMPORTED') THEN
		                COALESCE(progress_plan.total_batch_count, 0)
		            ELSE COALESCE(checkpoint.completed_batch_count, 0)
		        END,
		        COALESCE(progress_plan.total_batch_count, 0),
		        CASE
		            WHEN batch.status IN ('REVIEW_READY', 'IMPORTED') THEN
		                COALESCE(progress_plan.total_unit_count, 0)
		            ELSE COALESCE(checkpoint.processed_unit_count, 0)
		        END,
		        COALESCE(progress_plan.total_unit_count, 0),
		        CASE
		            WHEN batch.completed_at IS NOT NULL THEN
		                GREATEST(
		                    0,
		                    EXTRACT(
		                        EPOCH FROM (
		                            batch.completed_at - batch.created_at
		                        )
		                    )
		                )::int
		            ELSE
		                GREATEST(
		                    0,
		                    EXTRACT(
		                        EPOCH FROM (NOW() - batch.created_at)
		                    )
		                )::int
		        END,
		        CASE
		            WHEN batch.status NOT IN ('EXTRACTING', 'FAILED')
		             AND COALESCE(
		                 content_failure.content_failure_count,
		                 0
		             ) > 0 THEN 'CONTENT_FAILURE'
		            WHEN batch.status NOT IN ('EXTRACTING', 'FAILED')
		                THEN 'COMPLETED'
		            WHEN batch.status = 'EXTRACTING'
		             AND COALESCE(runtime.state, '') =
		                 'INFRASTRUCTURE_FAILURE'
		                THEN 'INFRASTRUCTURE_FAILURE'
		            WHEN batch.status = 'EXTRACTING'
		             AND COALESCE(runtime.state, '') = 'RECOVERING'
		                THEN 'RECOVERING'
		            WHEN batch.status = 'EXTRACTING' THEN 'RUNNING'
		            ELSE batch.status
		        END,
		        GREATEST(
		            COALESCE(runtime.recovery_count, 0),
		            COALESCE(checkpoint.recovery_count, 0)
		        ),
		        COALESCE(runtime.retryable, FALSE)
		          AND batch.status = 'EXTRACTING',
		        COALESCE(
		            NULLIF(runtime.last_failure_code, ''),
		            content_failure.content_failure_code,
		            ''
		        ),
		        COALESCE(content_failure.content_failure_count, 0),
		        CASE
		            WHEN batch.status = 'EXTRACTING' THEN
		                COALESCE(runtime.active_call_count, 0)
		            ELSE 0
		        END
		 FROM rule_extraction_batch batch
		 LEFT JOIN candidate_stats stats
		   ON stats.batch_id = batch.batch_id
		 LEFT JOIN batch_scopes scopes
		   ON scopes.batch_id = batch.batch_id
		 LEFT JOIN latest_plan plan
		   ON plan.batch_id = batch.batch_id
		 LEFT JOIN batch_progress_plan progress_plan
		   ON progress_plan.batch_id = batch.batch_id
		 LEFT JOIN batch_progress_checkpoint checkpoint
		   ON checkpoint.batch_id = batch.batch_id
		 LEFT JOIN batch_progress_content_failure content_failure
		   ON content_failure.batch_id = batch.batch_id
		 LEFT JOIN batch_progress_runtime runtime
		   ON runtime.batch_id = batch.batch_id
		 WHERE batch.batch_id = $1::uuid
		 LIMIT 1`,
		batchID,
	).Scan(
		&batch.BatchID,
		&batch.Status,
		&batch.ExtractionContractVersion,
		&batch.SourceSnapshotSHA256,
		&batch.PromptTemplateKey,
		&batch.PromptTemplateVersion,
		&batch.ResponseSchemaKey,
		&batch.ResponseSchemaVersion,
		&batch.ModelID,
		&batch.CreatedBy,
		&batch.CreatedAt,
		&batch.CompletedAt,
		&batch.ErrorMessage,
		&batch.CandidateCount,
		&batch.PendingCount,
		&batch.ApprovedCount,
		&batch.RejectedCount,
		&batch.SchoolNames,
		&batch.ApplicationYears,
		&batch.ReviewPlanStatus,
		&batch.CompletedBatchCount,
		&batch.TotalBatchCount,
		&batch.ProcessedUnitCount,
		&batch.TotalUnitCount,
		&batch.ElapsedSeconds,
		&batch.ProgressState,
		&batch.RecoveryCount,
		&batch.Retryable,
		&batch.LastFailureCode,
		&batch.ContentFailureCount,
		&batch.ActiveCallCount,
	)
	if errors.Is(err, pgx.ErrNoRows) {
		return AdminBatch{}, nil, ErrAdminNotFound
	}
	if err != nil {
		return AdminBatch{}, nil, err
	}
	rows, err := p.pool.Query(
		ctx,
		`SELECT candidate.candidate_id::text, candidate.batch_id::text,
		        COALESCE(candidate.doc_id, ''),
		        COALESCE(candidate.chunk_id, ''), candidate.source_section,
		        candidate.source_text, candidate.source_sha256,
		        candidate.clause_classification,
		        COALESCE(candidate.normalized_rule::text, ''),
		        COALESCE(scope_compilation.compilation::text, ''),
		        COALESCE(scope_confirmation.confirmation::text, ''),
		        candidate.compile_status, candidate.compile_reason,
		        candidate.requires_manual_review,
		        COALESCE(candidate.rule_template_id, ''),
		        COALESCE(candidate.rule_binding_id::text, ''),
		        candidate.mapping_summary::text,
		        candidate.review_status,
		        COALESCE(candidate.reviewed_by, ''), candidate.reviewed_at,
		        COALESCE(candidate.promoted_rule_id, ''),
		        COALESCE(candidate.promoted_rule_version, 0),
		        candidate.created_at,
		        COALESCE(candidate.audit_finding_index, -1),
		        COALESCE(audit_finding.kind, ''),
		        COALESCE(audit_finding.source_quote, ''),
		        COALESCE(audit_finding.reason, ''),
		        COALESCE(resolution.disposition, ''),
		        COALESCE(resolution.resolution_reason, ''),
		        COALESCE(resolution.resolved_candidate_id::text, ''),
		        COALESCE(semantic.semantic_rule_id, ''),
		        COALESCE(semantic.semantic_identity_sha256::text, ''),
		        COALESCE(semantic.semantic_identity_version, 'semantic-rules-v1'),
		        COALESCE(semantic.representative_candidate_id::text, ''),
		        COALESCE(semantic_members.candidate_ids, ARRAY[]::text[]),
		        COALESCE(semantic.merged_candidate_count, 0),
		        COALESCE(semantic.merged_evidence_count, 0),
		        COALESCE(semantic.source_priority, -1)
		 FROM rule_extraction_candidate candidate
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
		 LEFT JOIN LATERAL (
		     SELECT rule.semantic_rule_id,
		            rule.semantic_identity_sha256,
		            rule.semantic_identity_version,
		            rule.representative_candidate_id,
		            rule.merged_candidate_count,
		            rule.merged_evidence_count,
		            member.source_priority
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
		   AND NOT EXISTS (
		       SELECT 1
		       FROM rule_extraction_candidate_revision revision
		       WHERE revision.supersedes_candidate_id = candidate.candidate_id
		   )
		 ORDER BY candidate.created_at, candidate.candidate_id`,
		batchID,
	)
	if err != nil {
		return AdminBatch{}, nil, err
	}
	defer rows.Close()
	candidates := []AdminCandidate{}
	for rows.Next() {
		var candidate AdminCandidate
		if err := rows.Scan(
			&candidate.CandidateID,
			&candidate.BatchID,
			&candidate.DocID,
			&candidate.ChunkID,
			&candidate.SourceSection,
			&candidate.SourceText,
			&candidate.SourceSHA256,
			&candidate.ClauseClassification,
			&candidate.NormalizedRuleJSON,
			&candidate.ScopeCompilationJSON,
			&candidate.ScopeConfirmationJSON,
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
			&candidate.SemanticRuleID,
			&candidate.SemanticIdentitySHA256,
			&candidate.SemanticIdentityVersion,
			&candidate.SemanticRepresentativeID,
			&candidate.SemanticMemberIDs,
			&candidate.MergedCandidateCount,
			&candidate.MergedEvidenceCount,
			&candidate.SourcePriority,
		); err != nil {
			return AdminBatch{}, nil, err
		}
		candidates = append(candidates, candidate)
	}
	if err := rows.Err(); err != nil {
		return AdminBatch{}, nil, err
	}
	rows.Close()
	contexts, err := p.loadRuleScopeContexts(ctx, candidates)
	if err != nil {
		return AdminBatch{}, nil, err
	}
	for index := range candidates {
		candidates[index].ScopeContext = contexts[candidates[index].CandidateID]
	}
	return batch, candidates, nil
}

func (p *PostgresAdmin) ReviewCandidate(
	ctx context.Context,
	accountID string,
	candidateID string,
	decision string,
) error {
	if err := p.RequireRole(ctx, accountID, "RULE_REVIEWER"); err != nil {
		return err
	}
	return ErrAdminDeprecated
}

func (p *PostgresAdmin) PromoteCandidate(
	ctx context.Context,
	accountID string,
	candidateID string,
) (string, int, error) {
	if err := p.RequireRole(ctx, accountID, "RULE_REVIEWER"); err != nil {
		return "", 0, err
	}
	var batchID, chunkID, sourceSHA, reviewStatus string
	var normalized []byte
	var promotedID *string
	var promotedVersion *int
	err := p.pool.QueryRow(
		ctx,
		`SELECT candidate.batch_id::text,
		        COALESCE(candidate.chunk_id, ''),
		        candidate.source_sha256, candidate.review_status,
		        COALESCE(candidate.normalized_rule::text, 'null'),
		        candidate.promoted_rule_id, candidate.promoted_rule_version
		 FROM rule_extraction_candidate candidate
		 WHERE candidate.candidate_id = $1::uuid`,
		candidateID,
	).Scan(
		&batchID,
		&chunkID,
		&sourceSHA,
		&reviewStatus,
		&normalized,
		&promotedID,
		&promotedVersion,
	)
	if errors.Is(err, pgx.ErrNoRows) {
		return "", 0, ErrAdminNotFound
	}
	if err != nil {
		return "", 0, err
	}
	if promotedID != nil && promotedVersion != nil {
		return *promotedID, *promotedVersion, nil
	}
	if reviewStatus != "APPROVED" {
		return "", 0, ErrAdminConflict
	}
	releaseID, err := ensureRuleReviewDraftRelease(ctx, p.pool, batchID)
	if err != nil {
		return "", 0, err
	}
	var payload struct {
		RuleKey               string             `json:"rule_key"`
		RuleType              string             `json:"rule_type"`
		Scope                 biz.RuleScope      `json:"scope"`
		RequiredProfileFields []string           `json:"required_profile_fields"`
		Expression            biz.RuleExpression `json:"expression"`
		ReasonCode            string             `json:"reason_code"`
	}
	if err := json.Unmarshal(normalized, &payload); err != nil {
		return "", 0, ErrAdminConflict
	}
	if strings.TrimSpace(payload.RuleKey) == "" ||
		strings.TrimSpace(payload.RuleType) == "" ||
		strings.TrimSpace(payload.ReasonCode) == "" {
		return "", 0, ErrAdminConflict
	}
	ruleID := "extracted-" + candidateID
	err = p.lifecycle.CreateDraft(ctx, data.RuleDraft{
		RuleID:                ruleID,
		Version:               1,
		RuleKey:               payload.RuleKey,
		RuleType:              payload.RuleType,
		Scope:                 payload.Scope,
		RequiredProfileFields: payload.RequiredProfileFields,
		Expression:            payload.Expression,
		OutcomeWhenTrue:       biz.OutcomeFail,
		ReasonCode:            payload.ReasonCode,
		SourceEvidence: []biz.EvidenceRef{{
			EvidenceID:   "chunk:" + chunkID,
			EvidenceType: "DOCUMENT",
			ReleaseID:    releaseID,
			ContentSHA:   sourceSHA,
		}},
		CreatedBy: accountID,
	})
	if err != nil {
		var exists bool
		if checkErr := p.pool.QueryRow(
			ctx,
			`SELECT EXISTS (
				SELECT 1 FROM rule_version
				WHERE rule_id = $1 AND version = 1
			 )`,
			ruleID,
		).Scan(&exists); checkErr != nil || !exists {
			return "", 0, err
		}
	}
	tag, err := p.pool.Exec(
		ctx,
		`UPDATE rule_extraction_candidate
		 SET promoted_rule_id = $2, promoted_rule_version = 1
		 WHERE candidate_id = $1::uuid AND promoted_rule_id IS NULL`,
		candidateID,
		ruleID,
	)
	if err != nil {
		return "", 0, err
	}
	if tag.RowsAffected() != 1 {
		return "", 0, ErrAdminConflict
	}
	return ruleID, 1, nil
}

func (p *PostgresAdmin) AttestCoverage(
	ctx context.Context,
	accountID string,
	batchID string,
	ruleType string,
	scope map[string]any,
	notes string,
) error {
	if err := p.RequireRole(ctx, accountID, "RULE_REVIEWER"); err != nil {
		return err
	}
	return ErrAdminDeprecated
}

func (p *PostgresAdmin) ListRules(
	ctx context.Context,
	releaseID string,
	limit int,
	offset int,
) ([]AdminRule, error) {
	if limit <= 0 || limit > 200 {
		limit = 100
	}
	if offset < 0 {
		offset = 0
	}
	rows, err := p.pool.Query(
		ctx,
		`SELECT rule.rule_id, rule.version, rule.rule_key, rule.rule_type,
		        rule.scope::text, rule.required_profile_fields::text,
		        rule.expression::text, rule.reason_code,
		        rule.review_status, COALESCE(rule.release_id, ''),
		        COALESCE(rule.reviewed_by, ''),
		        COALESCE(rule.published_by, ''),
		        COALESCE(rule.revoke_reason, ''),
		        CASE
		            WHEN EXISTS (
		                SELECT 1 FROM legacy_scope_unverified_rule legacy
		                WHERE legacy.rule_id = rule.rule_id
		                  AND legacy.version = rule.version
		            ) THEN 'LEGACY_SCOPE_UNVERIFIED'
		            WHEN EXISTS (
		                SELECT 1
		                FROM rule_extraction_candidate candidate
		                JOIN rule_scope_verification_member member
		                  ON member.candidate_id = candidate.candidate_id
		                JOIN rule_scope_verification verification
		                  ON verification.verification_id =
		                     member.verification_id
		                JOIN rule_scope_verification_signoff signoff
		                  ON signoff.verification_id =
		                     verification.verification_id
		                WHERE candidate.promoted_rule_id = rule.rule_id
		                  AND candidate.promoted_rule_version = rule.version
		                  AND signoff.conclusion = 'VERIFIED'
		                  AND signoff.dependency_sha256 =
		                      verification.dependency_sha256
		            ) THEN 'VERIFIED'
		            ELSE 'UNVERIFIED'
		        END
		 FROM rule_version rule
		 WHERE ($1 = '' OR rule.release_id = $1)
		 ORDER BY rule.created_at DESC, rule.rule_id, rule.version
		 LIMIT $2 OFFSET $3`,
		releaseID,
		limit,
		offset,
	)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	rules := []AdminRule{}
	for rows.Next() {
		var rule AdminRule
		if err := rows.Scan(
			&rule.RuleID,
			&rule.Version,
			&rule.RuleKey,
			&rule.RuleType,
			&rule.ScopeJSON,
			&rule.RequiredFieldsJSON,
			&rule.ExpressionJSON,
			&rule.ReasonCode,
			&rule.ReviewStatus,
			&rule.ReleaseID,
			&rule.ReviewedBy,
			&rule.PublishedBy,
			&rule.FailureReason,
			&rule.ScopeVerificationStatus,
		); err != nil {
			return nil, err
		}
		rules = append(rules, rule)
	}
	return rules, rows.Err()
}

func (p *PostgresAdmin) TransitionRule(
	ctx context.Context,
	accountID string,
	ruleID string,
	version int,
	target string,
	releaseID string,
	reason string,
) error {
	requiredRole := "RULE_REVIEWER"
	expected := "DRAFT"
	switch target {
	case "REVIEWED":
		requiredRole = "RULE_REVIEWER"
		expected = "DRAFT"
	case "PUBLISHED":
		requiredRole = "RULE_PUBLISHER"
		expected = "REVIEWED"
	case "REVOKED":
		requiredRole = "RULE_PUBLISHER"
		expected = "PUBLISHED"
	default:
		return ErrAdminConflict
	}
	if err := p.RequireRole(ctx, accountID, requiredRole); err != nil {
		return err
	}
	if target == "PUBLISHED" && strings.TrimSpace(releaseID) == "" {
		if err := p.pool.QueryRow(ctx, `
			SELECT COALESCE(source_evidence->0->>'release_id', '')
			FROM rule_version
			WHERE rule_id = $1 AND version = $2`,
			ruleID,
			version,
		).Scan(&releaseID); err != nil {
			return ErrAdminConflict
		}
	}
	err := p.lifecycle.Transition(ctx, data.RuleTransition{
		RuleID:        ruleID,
		Version:       version,
		ExpectedState: expected,
		TargetState:   target,
		Actor:         accountID,
		ReleaseID:     releaseID,
		Reason:        reason,
	})
	if err != nil {
		return ErrAdminConflict
	}
	return nil
}
