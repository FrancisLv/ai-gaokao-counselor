package gateway

import (
	"context"
	"errors"
	"fmt"
	"math"
	"sort"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
)

const (
	ruleBindingSamplePolicyInitial = "rule-binding-sampling-initial-v1"
	ruleBindingSamplePolicyStable  = "rule-binding-sampling-stable-v1"
)

type RuleBindingSamplingStore interface {
	ListRuleProvinceProjectionSummaries(
		context.Context,
		string,
		string,
	) ([]RuleProvinceProjectionSummary, error)
	ListRuleBindingSamples(
		context.Context,
		string,
		string,
		string,
		int,
	) ([]RuleBindingSample, error)
	GenerateRuleBindingSamples(
		context.Context,
		string,
		RuleBindingSampleGenerationInput,
	) ([]RuleBindingSample, error)
	ReviewRuleBindingSample(
		context.Context,
		string,
		RuleBindingSampleReviewInput,
	) (RuleBindingSample, error)
}

type RuleProvinceProjectionSummary struct {
	RuleSetID          string `json:"rule_set_id"`
	Province           string `json:"province"`
	ApplicationYear    int    `json:"application_year"`
	ProjectionCount    int    `json:"projection_count"`
	NotApplicableCount int    `json:"not_applicable_count"`
	CleanCount         int    `json:"clean_count"`
	HighRiskCount      int    `json:"high_risk_count"`
	ExceptionCount     int    `json:"exception_count"`
	PendingCount       int    `json:"pending_count"`
	StaleCount         int    `json:"stale_count"`
	SamplePendingCount int    `json:"sample_pending_count"`
	SampleFailedCount  int    `json:"sample_failed_count"`
	ActivationStatus   string `json:"activation_status"`
}

type RuleBindingSample struct {
	SampleID            string     `json:"sample_id"`
	BindingID           string     `json:"binding_id"`
	RuleSetID           string     `json:"rule_set_id"`
	DataRevisionID      string     `json:"data_revision_id"`
	TemplateID          string     `json:"template_id"`
	Province            string     `json:"province"`
	ApplicationYear     int        `json:"application_year"`
	Category            string     `json:"category"`
	Batch               string     `json:"batch"`
	ProjectionSHA256    string     `json:"projection_sha256"`
	PolicyVersion       string     `json:"policy_version"`
	Status              string     `json:"status"`
	MatchedOffersJSON   string     `json:"matched_offers_json"`
	MissingMajorNames   []string   `json:"missing_major_names"`
	AmbiguousMajorNames []string   `json:"ambiguous_major_names"`
	ReviewedBy          string     `json:"reviewed_by"`
	ReviewReason        string     `json:"review_reason"`
	CreatedAt           time.Time  `json:"created_at"`
	ReviewedAt          *time.Time `json:"reviewed_at"`
}

type RuleBindingSampleGenerationInput struct {
	RuleSetID       string
	Province        string
	ApplicationYear int
	PolicyVersion   string
}

type RuleBindingSampleReviewInput struct {
	SampleID  string
	Decision  string
	Reason    string
	AccountID string
}

type sampleCandidate struct {
	BindingID        string
	RuleSetID        string
	DataRevisionID   string
	TemplateID       string
	Province         string
	ApplicationYear  int
	Category         string
	Batch            string
	ProjectionSHA256 string
}

func (p *PostgresAdmin) ListRuleProvinceProjectionSummaries(
	ctx context.Context,
	accountID string,
	ruleSetID string,
) ([]RuleProvinceProjectionSummary, error) {
	if err := p.RequireRole(ctx, accountID, "RULE_REVIEWER"); err != nil {
		return nil, err
	}
	rows, err := p.pool.Query(ctx, `
		SELECT binding.rule_set_id::text, binding.province,
		       binding.application_year,
		       COUNT(*) FILTER (
		           WHERE binding.quality_status <> 'NOT_APPLICABLE'
		       )::int,
		       COUNT(*) FILTER (
		           WHERE binding.quality_status = 'NOT_APPLICABLE'
		       )::int,
		       COUNT(*) FILTER (WHERE binding.quality_status = 'CLEAN')::int,
		       COUNT(*) FILTER (WHERE binding.quality_status = 'HIGH_RISK')::int,
		       COUNT(*) FILTER (WHERE binding.quality_status = 'EXCEPTION')::int,
		       COUNT(*) FILTER (WHERE binding.quality_status = 'PENDING')::int,
		       COUNT(*) FILTER (WHERE binding.quality_status = 'STALE')::int,
		       COUNT(*) FILTER (WHERE binding.sample_status = 'PENDING')::int,
		       COUNT(*) FILTER (WHERE binding.sample_status = 'FAILED')::int,
		       COALESCE(MAX(activation.status), 'PENDING')
		FROM rule_template_plan_binding binding
		LEFT JOIN rule_province_activation activation
		  ON activation.province = binding.province
		 AND activation.application_year = binding.application_year
		 AND $1::text = ANY(activation.rule_set_ids)
		 AND activation.status = 'ACTIVE'
		 AND activation.data_revision_set_id =
		     admission_data_province_revision_set_id(
		         activation.province,
		         activation.application_year
		     )
		WHERE binding.rule_set_id = $1::uuid
		  AND binding.data_revision_id = (
		      SELECT current.revision_id
		      FROM admission_data_current_revision current
		      WHERE current.province = binding.province
		        AND current.application_year =
		            binding.application_year
		        AND current.category = binding.category
		        AND current.batch = binding.batch
		  )
		GROUP BY binding.rule_set_id, binding.province,
		         binding.application_year
		ORDER BY binding.province, binding.application_year`,
		strings.TrimSpace(ruleSetID),
	)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	result := []RuleProvinceProjectionSummary{}
	for rows.Next() {
		var item RuleProvinceProjectionSummary
		if err := rows.Scan(
			&item.RuleSetID,
			&item.Province,
			&item.ApplicationYear,
			&item.ProjectionCount,
			&item.NotApplicableCount,
			&item.CleanCount,
			&item.HighRiskCount,
			&item.ExceptionCount,
			&item.PendingCount,
			&item.StaleCount,
			&item.SamplePendingCount,
			&item.SampleFailedCount,
			&item.ActivationStatus,
		); err != nil {
			return nil, err
		}
		result = append(result, item)
	}
	return result, rows.Err()
}

func (p *PostgresAdmin) ListRuleBindingSamples(
	ctx context.Context,
	accountID string,
	ruleSetID string,
	province string,
	applicationYear int,
) ([]RuleBindingSample, error) {
	if err := p.RequireRole(ctx, accountID, "RULE_REVIEWER"); err != nil {
		return nil, err
	}
	rows, err := p.pool.Query(ctx, `
		SELECT sample.sample_id::text, sample.binding_id::text,
		       sample.rule_set_id::text, sample.data_revision_id,
		       sample.template_id,
		       sample.province, sample.application_year,
		       sample.category, sample.batch,
		       sample.projection_sha256, sample.policy_version,
		       sample.status,
		       binding.matched_offers::text,
		       binding.missing_major_names,
		       binding.ambiguous_major_names,
		       COALESCE(sample.reviewed_by, ''),
		       sample.review_reason, sample.created_at, sample.reviewed_at
		FROM rule_binding_sample sample
		JOIN rule_template_plan_binding binding
		  ON binding.binding_id = sample.binding_id
		JOIN admission_data_current_revision current
		  ON current.revision_id = sample.data_revision_id
		 AND current.province = sample.province
		 AND current.application_year = sample.application_year
		 AND current.category = sample.category
		 AND current.batch = sample.batch
		WHERE sample.rule_set_id = $1::uuid
		  AND ($2 = '' OR sample.province = $2)
		  AND ($3 = 0 OR sample.application_year = $3)
		ORDER BY sample.province, sample.application_year,
		         sample.category, sample.batch, sample.created_at`,
		strings.TrimSpace(ruleSetID),
		strings.TrimSpace(province),
		applicationYear,
	)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	result := []RuleBindingSample{}
	for rows.Next() {
		item, err := scanRuleBindingSample(rows)
		if err != nil {
			return nil, err
		}
		result = append(result, item)
	}
	return result, rows.Err()
}

func (p *PostgresAdmin) GenerateRuleBindingSamples(
	ctx context.Context,
	accountID string,
	input RuleBindingSampleGenerationInput,
) ([]RuleBindingSample, error) {
	if err := p.RequireRole(ctx, accountID, "RULE_REVIEWER"); err != nil {
		return nil, err
	}
	input.RuleSetID = strings.TrimSpace(input.RuleSetID)
	input.Province = strings.TrimSpace(input.Province)
	input.PolicyVersion = strings.TrimSpace(input.PolicyVersion)
	rate, minimum, ok := ruleBindingSamplePolicy(input.PolicyVersion)
	if !ok || input.RuleSetID == "" || input.Province == "" ||
		input.ApplicationYear <= 0 {
		return nil, ErrAdminConflict
	}

	tx, err := p.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	rows, err := tx.Query(ctx, `
		SELECT binding_id::text, rule_set_id::text, data_revision_id,
		       template_id,
		       province, application_year, category, batch,
		       projection_sha256
		FROM rule_template_plan_binding
		WHERE rule_set_id = $1::uuid
		  AND province = $2
		  AND application_year = $3
		  AND quality_status = 'CLEAN'
		  AND projection_sha256 IS NOT NULL
		  AND data_revision_id = (
		      SELECT current.revision_id
		      FROM admission_data_current_revision current
		      WHERE current.province = rule_template_plan_binding.province
		        AND current.application_year =
		            rule_template_plan_binding.application_year
		        AND current.category =
		            rule_template_plan_binding.category
		        AND current.batch =
		            rule_template_plan_binding.batch
		  )
		ORDER BY projection_sha256, binding_id
		FOR UPDATE`,
		input.RuleSetID,
		input.Province,
		input.ApplicationYear,
	)
	if err != nil {
		return nil, err
	}
	candidates := []sampleCandidate{}
	for rows.Next() {
		var item sampleCandidate
		if err := rows.Scan(
			&item.BindingID,
			&item.RuleSetID,
			&item.DataRevisionID,
			&item.TemplateID,
			&item.Province,
			&item.ApplicationYear,
			&item.Category,
			&item.Batch,
			&item.ProjectionSHA256,
		); err != nil {
			rows.Close()
			return nil, err
		}
		candidates = append(candidates, item)
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		return nil, err
	}
	rows.Close()
	if len(candidates) == 0 {
		return nil, ErrAdminConflict
	}
	target := int(math.Ceil(float64(len(candidates)) * rate))
	if target < minimum {
		target = minimum
	}
	if target > len(candidates) {
		target = len(candidates)
	}
	for _, item := range candidates[:target] {
		if _, err := tx.Exec(ctx, `
			INSERT INTO rule_binding_sample (
				binding_id, rule_set_id, data_revision_id, template_id,
				province, application_year, category, batch,
				projection_sha256, policy_version
			) VALUES (
				$1::uuid, $2::uuid, $3, $4, $5, $6, $7, $8, $9, $10
			)
			ON CONFLICT (binding_id, projection_sha256) DO NOTHING`,
			item.BindingID,
			item.RuleSetID,
			item.DataRevisionID,
			item.TemplateID,
			item.Province,
			item.ApplicationYear,
			item.Category,
			item.Batch,
			item.ProjectionSHA256,
			input.PolicyVersion,
		); err != nil {
			return nil, err
		}
		if _, err := tx.Exec(ctx, `
			UPDATE rule_template_plan_binding
			SET sample_status = 'PENDING'
			WHERE binding_id = $1::uuid
			  AND projection_sha256 = $2
			  AND sample_status = 'NOT_REQUIRED'`,
			item.BindingID,
			item.ProjectionSHA256,
		); err != nil {
			return nil, err
		}
	}
	if err := tx.Commit(ctx); err != nil {
		return nil, err
	}
	samples, err := p.ListRuleBindingSamples(
		ctx,
		accountID,
		input.RuleSetID,
		input.Province,
		input.ApplicationYear,
	)
	if err != nil {
		return nil, err
	}
	sort.Slice(samples, func(i, j int) bool {
		return samples[i].SampleID < samples[j].SampleID
	})
	return samples, nil
}

func (p *PostgresAdmin) ReviewRuleBindingSample(
	ctx context.Context,
	accountID string,
	input RuleBindingSampleReviewInput,
) (RuleBindingSample, error) {
	if err := p.RequireRole(ctx, accountID, "RULE_REVIEWER"); err != nil {
		return RuleBindingSample{}, err
	}
	input.SampleID = strings.TrimSpace(input.SampleID)
	input.Decision = strings.ToUpper(strings.TrimSpace(input.Decision))
	input.Reason = strings.TrimSpace(input.Reason)
	if input.SampleID == "" || input.Reason == "" ||
		(input.Decision != "PASSED" && input.Decision != "FAILED") {
		return RuleBindingSample{}, ErrAdminConflict
	}
	tx, err := p.pool.Begin(ctx)
	if err != nil {
		return RuleBindingSample{}, err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	var item RuleBindingSample
	var currentProjection, currentRevision, effectiveRevision string
	err = tx.QueryRow(ctx, `
		SELECT sample.sample_id::text, sample.binding_id::text,
		       sample.rule_set_id::text, sample.data_revision_id,
		       sample.template_id,
		       sample.province, sample.application_year,
		       sample.category, sample.batch,
		       sample.projection_sha256, sample.policy_version,
		       sample.status,
		       binding.matched_offers::text,
		       binding.missing_major_names,
		       binding.ambiguous_major_names,
		       COALESCE(sample.reviewed_by, ''),
		       sample.review_reason, sample.created_at, sample.reviewed_at,
		       COALESCE(binding.projection_sha256, ''),
		       COALESCE(binding.data_revision_id, ''),
		       COALESCE(current.revision_id, '')
		FROM rule_binding_sample sample
		JOIN rule_template_plan_binding binding
		  ON binding.binding_id = sample.binding_id
		JOIN admission_data_current_revision current
		  ON current.revision_id = sample.data_revision_id
		 AND current.province = sample.province
		 AND current.application_year = sample.application_year
		 AND current.category = sample.category
		 AND current.batch = sample.batch
		WHERE sample.sample_id = $1::uuid
		FOR UPDATE OF sample, binding`,
		input.SampleID,
	).Scan(
		&item.SampleID,
		&item.BindingID,
		&item.RuleSetID,
		&item.DataRevisionID,
		&item.TemplateID,
		&item.Province,
		&item.ApplicationYear,
		&item.Category,
		&item.Batch,
		&item.ProjectionSHA256,
		&item.PolicyVersion,
		&item.Status,
		&item.MatchedOffersJSON,
		&item.MissingMajorNames,
		&item.AmbiguousMajorNames,
		&item.ReviewedBy,
		&item.ReviewReason,
		&item.CreatedAt,
		&item.ReviewedAt,
		&currentProjection,
		&currentRevision,
		&effectiveRevision,
	)
	if errors.Is(err, pgx.ErrNoRows) {
		return RuleBindingSample{}, ErrAdminNotFound
	}
	if err != nil {
		return RuleBindingSample{}, err
	}
	if item.Status != "PENDING" ||
		currentProjection != item.ProjectionSHA256 ||
		currentRevision != item.DataRevisionID ||
		effectiveRevision != item.DataRevisionID {
		return RuleBindingSample{}, ErrAdminConflict
	}
	if _, err := tx.Exec(ctx, `
		UPDATE rule_binding_sample
		SET status = $2,
		    reviewed_by = $3,
		    review_reason = $4,
		    reviewed_at = clock_timestamp()
		WHERE sample_id = $1::uuid`,
		input.SampleID,
		input.Decision,
		accountID,
		input.Reason,
	); err != nil {
		return RuleBindingSample{}, err
	}
	if _, err := tx.Exec(ctx, `
		UPDATE rule_template_plan_binding
		SET sample_status = $3
		WHERE binding_id = $1::uuid
		  AND projection_sha256 = $2`,
		item.BindingID,
		item.ProjectionSHA256,
		input.Decision,
	); err != nil {
		return RuleBindingSample{}, err
	}
	if input.Decision == "FAILED" {
		if _, err := tx.Exec(ctx, `
			UPDATE rule_province_activation
			SET status = 'SUSPENDED',
			    activated_at = NULL,
			    activated_by = NULL,
			    suspended_at = clock_timestamp(),
			    activation_reason = 'BINDING_SAMPLE_FAILED',
			    updated_at = clock_timestamp()
			WHERE $1 = ANY(rule_set_ids)
			  AND province = $2
			  AND application_year = $3
			  AND status = 'ACTIVE'`,
			item.RuleSetID,
			item.Province,
			item.ApplicationYear,
		); err != nil {
			return RuleBindingSample{}, err
		}
	}
	if err := tx.Commit(ctx); err != nil {
		return RuleBindingSample{}, err
	}
	return p.ruleBindingSampleByID(ctx, input.SampleID)
}

func (p *PostgresAdmin) ruleBindingSampleByID(
	ctx context.Context,
	sampleID string,
) (RuleBindingSample, error) {
	row := p.pool.QueryRow(ctx, `
		SELECT sample.sample_id::text, sample.binding_id::text,
		       sample.rule_set_id::text, sample.data_revision_id,
		       sample.template_id,
		       sample.province, sample.application_year,
		       sample.category, sample.batch,
		       sample.projection_sha256, sample.policy_version,
		       sample.status,
		       binding.matched_offers::text,
		       binding.missing_major_names,
		       binding.ambiguous_major_names,
		       COALESCE(sample.reviewed_by, ''),
		       sample.review_reason, sample.created_at, sample.reviewed_at
		FROM rule_binding_sample sample
		JOIN rule_template_plan_binding binding
		  ON binding.binding_id = sample.binding_id
		JOIN admission_data_current_revision current
		  ON current.revision_id = sample.data_revision_id
		 AND current.province = sample.province
		 AND current.application_year = sample.application_year
		 AND current.category = sample.category
		 AND current.batch = sample.batch
		WHERE sample.sample_id = $1::uuid`,
		sampleID,
	)
	return scanRuleBindingSample(row)
}

type ruleBindingSampleScanner interface {
	Scan(...any) error
}

func scanRuleBindingSample(
	row ruleBindingSampleScanner,
) (RuleBindingSample, error) {
	var item RuleBindingSample
	err := row.Scan(
		&item.SampleID,
		&item.BindingID,
		&item.RuleSetID,
		&item.DataRevisionID,
		&item.TemplateID,
		&item.Province,
		&item.ApplicationYear,
		&item.Category,
		&item.Batch,
		&item.ProjectionSHA256,
		&item.PolicyVersion,
		&item.Status,
		&item.MatchedOffersJSON,
		&item.MissingMajorNames,
		&item.AmbiguousMajorNames,
		&item.ReviewedBy,
		&item.ReviewReason,
		&item.CreatedAt,
		&item.ReviewedAt,
	)
	return item, err
}

func ruleBindingSamplePolicy(version string) (float64, int, bool) {
	switch version {
	case ruleBindingSamplePolicyInitial:
		return 0.10, 5, true
	case ruleBindingSamplePolicyStable:
		return 0.02, 2, true
	default:
		return 0, 0, false
	}
}

func validateRuleBindingSampleDecision(value string) error {
	if value != "PASSED" && value != "FAILED" {
		return fmt.Errorf("invalid sample decision")
	}
	return nil
}
