package gateway

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
)

type MajorClassResolution struct {
	ResolutionID          string     `json:"resolution_id"`
	UniversityID          int64      `json:"university_id"`
	UniversityName        string     `json:"university_name"`
	ApplicationYear       int        `json:"application_year"`
	SourceRevisionID      string     `json:"source_revision_id"`
	SourceClassName       string     `json:"source_class_name"`
	NormalizedClassName   string     `json:"normalized_class_name"`
	Status                string     `json:"status"`
	StandardClassCode     string     `json:"standard_class_code"`
	StandardClassName     string     `json:"standard_class_name"`
	MemberMajorNames      []string   `json:"member_major_names"`
	EvidenceSummary       string     `json:"evidence_summary"`
	EvidenceJSON          string     `json:"evidence_json"`
	EvidenceSHA256        string     `json:"evidence_sha256"`
	ResolutionScopeKey    string     `json:"resolution_scope_key"`
	Version               int        `json:"version"`
	ImpactRuleCount       int        `json:"impact_rule_count"`
	ImpactMajorGroupCount int        `json:"impact_major_group_count"`
	DecisionNote          string     `json:"decision_note"`
	ConfirmedBy           string     `json:"confirmed_by"`
	ConfirmedAt           *time.Time `json:"confirmed_at"`
	CreatedAt             time.Time  `json:"created_at"`
}

type MajorClassResolutionFilter struct {
	UniversityQuery string
	ApplicationYear int
	Status          string
	IncludeHistory  bool
	Limit           int
}

type MajorClassResolutionDecisionInput struct {
	Action           string
	MemberMajorNames []string
	Note             string
	ScopeKey         string
	IdempotencyKey   string
}

type MajorClassResolutionStore interface {
	ListMajorClassResolutions(
		context.Context,
		string,
		MajorClassResolutionFilter,
	) ([]MajorClassResolution, error)
	DecideMajorClassResolution(
		context.Context,
		string,
		string,
		MajorClassResolutionDecisionInput,
	) (MajorClassResolution, error)
}

func (p *PostgresAdmin) ListMajorClassResolutions(
	ctx context.Context,
	accountID string,
	filter MajorClassResolutionFilter,
) ([]MajorClassResolution, error) {
	if err := p.requireAnyRole(
		ctx,
		accountID,
		"DATA_GOVERNANCE",
		"RULE_REVIEWER",
	); err != nil {
		return nil, err
	}
	if filter.Limit <= 0 || filter.Limit > 200 {
		filter.Limit = 100
	}
	rows, err := p.pool.Query(ctx, `
		WITH ranked AS (
		    SELECT resolution.*,
		           ROW_NUMBER() OVER (
		               PARTITION BY university_id, application_year,
		                            normalized_class_name
		               ORDER BY version DESC
		           ) AS current_rank
		    FROM major_class_resolution resolution
		)
		SELECT resolution.resolution_id::text,
		       resolution.university_id,
		       university.name,
		       resolution.application_year,
		       resolution.source_revision_id::text,
		       resolution.source_class_name,
		       resolution.normalized_class_name,
		       resolution.status,
		       COALESCE(resolution.standard_class_code, ''),
		       resolution.standard_class_name,
		       resolution.member_major_names,
		       resolution.evidence_summary,
		       resolution.evidence::text,
		       resolution.evidence_sha256,
		       resolution.resolution_scope_key,
		       resolution.version,
		       resolution.decision_note,
		       resolution.confirmed_by,
		       resolution.confirmed_at,
		       resolution.created_at,
		       (
		           SELECT COUNT(*)::int
		           FROM rule_template template
		           WHERE template.university_id = resolution.university_id
		             AND template.application_year =
		                 resolution.application_year
		             AND resolution.normalized_class_name =
		                 ANY(template.source_major_names)
		       ) AS impact_rule_count,
		       (
		           SELECT COUNT(DISTINCT offer->>'major_group')::int
		           FROM rule_template template
		           JOIN rule_template_plan_binding binding
		             ON binding.template_id = template.template_id
		           CROSS JOIN LATERAL jsonb_array_elements(
		               binding.matched_offers
		           ) AS offer
		           WHERE template.university_id = resolution.university_id
		             AND template.application_year =
		                 resolution.application_year
		             AND resolution.normalized_class_name =
		                 ANY(template.source_major_names)
		             AND binding.data_revision_id = (
		                 SELECT current.revision_id
		                 FROM admission_data_current_revision current
		                 WHERE current.province = binding.province
		                   AND current.application_year =
		                       binding.application_year
		                   AND current.category = binding.category
		                   AND current.batch = binding.batch
		             )
		       ) AS impact_major_group_count
		FROM ranked resolution
		JOIN university ON university.id = resolution.university_id
		WHERE ($1 = '' OR university.name ILIKE '%' || $1 || '%')
		  AND ($2 = 0 OR resolution.application_year = $2)
		  AND ($3 = '' OR resolution.status = $3)
		  AND ($4 OR resolution.current_rank = 1)
		ORDER BY
		    CASE resolution.status
		        WHEN 'UNRESOLVED' THEN 0
		        WHEN 'PROPOSED' THEN 1
		        WHEN 'DEFERRED' THEN 2
		        WHEN 'STALE' THEN 3
		        ELSE 4
		    END,
		    resolution.created_at DESC,
		    resolution.resolution_id
		LIMIT $5`,
		strings.TrimSpace(filter.UniversityQuery),
		filter.ApplicationYear,
		strings.TrimSpace(filter.Status),
		filter.IncludeHistory,
		filter.Limit,
	)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	result := []MajorClassResolution{}
	for rows.Next() {
		item, err := scanMajorClassResolution(rows)
		if err != nil {
			return nil, err
		}
		result = append(result, item)
	}
	return result, rows.Err()
}

func (p *PostgresAdmin) DecideMajorClassResolution(
	ctx context.Context,
	accountID string,
	resolutionID string,
	input MajorClassResolutionDecisionInput,
) (MajorClassResolution, error) {
	if err := p.RequireRole(ctx, accountID, "DATA_GOVERNANCE"); err != nil {
		return MajorClassResolution{}, err
	}
	status, action, ok := majorClassDecisionStatus(input.Action)
	if !ok {
		return MajorClassResolution{}, fmt.Errorf(
			"%w: INVALID_MAJOR_CLASS_ACTION",
			ErrAdminRevisionInvalid,
		)
	}
	if strings.TrimSpace(input.IdempotencyKey) == "" {
		return MajorClassResolution{}, fmt.Errorf(
			"%w: IDEMPOTENCY_KEY_REQUIRED",
			ErrAdminRevisionInvalid,
		)
	}
	if action != "CONFIRMED" &&
		strings.TrimSpace(input.Note) == "" {
		return MajorClassResolution{}, fmt.Errorf(
			"%w: MAJOR_CLASS_NOTE_REQUIRED",
			ErrAdminRevisionInvalid,
		)
	}
	tx, err := p.pool.Begin(ctx)
	if err != nil {
		return MajorClassResolution{}, err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	source, err := loadMajorClassResolutionForDecision(
		ctx,
		tx,
		resolutionID,
	)
	if errors.Is(err, pgx.ErrNoRows) {
		return MajorClassResolution{}, ErrAdminNotFound
	}
	if err != nil {
		return MajorClassResolution{}, err
	}
	var hasNewer bool
	if err := tx.QueryRow(ctx, `
		SELECT EXISTS (
		    SELECT 1
		    FROM major_class_resolution
		    WHERE university_id = $1
		      AND application_year = $2
		      AND normalized_class_name = $3
		      AND version > $4
		)`,
		source.UniversityID,
		source.ApplicationYear,
		source.NormalizedClassName,
		source.Version,
	).Scan(&hasNewer); err != nil {
		return MajorClassResolution{}, err
	}
	if hasNewer {
		return MajorClassResolution{}, ErrAdminConflict
	}
	members := append(
		[]string(nil),
		input.MemberMajorNames...,
	)
	if len(members) == 0 && status != "CONFIRMED_NOT_OFFERED" {
		members = append(members, source.MemberMajorNames...)
	}
	hashPayload, err := json.Marshal(map[string]any{
		"source_evidence_sha256": source.EvidenceSHA256,
		"member_major_names":     members,
		"decision_note":          strings.TrimSpace(input.Note),
	})
	if err != nil {
		return MajorClassResolution{}, err
	}
	hash := sha256.Sum256(hashPayload)
	var newResolutionID string
	if err := tx.QueryRow(ctx, `
		INSERT INTO major_class_resolution (
		    university_id, application_year, source_revision_id,
		    source_class_name, normalized_class_name, status,
		    catalog_version, standard_class_code, standard_class_name,
		    member_major_names, evidence, evidence_summary,
		    evidence_sha256, resolution_scope_key, version,
		    supersedes_resolution_id, created_by,
		    confirmed_by, confirmed_at, decision_note
		) VALUES (
		    $1, $2, $3::uuid, $4, $5, $6, $7, $8, $9,
		    $10, $11::jsonb, $12, $13, $14,
		    (
		        SELECT COALESCE(MAX(version), 0) + 1
		        FROM major_class_resolution
		        WHERE university_id = $1
		          AND application_year = $2
		          AND normalized_class_name = $5
		    ),
		    $15::uuid, $16, $16, clock_timestamp(), $17
		)
		RETURNING resolution_id::text`,
		source.UniversityID,
		source.ApplicationYear,
		source.SourceRevisionID,
		source.SourceClassName,
		source.NormalizedClassName,
		status,
		majorClassNullableString(source.CatalogVersion),
		majorClassNullableString(source.StandardClassCode),
		source.StandardClassName,
		members,
		source.EvidenceJSON,
		majorClassFirstNonEmpty(input.Note, source.EvidenceSummary),
		hex.EncodeToString(hash[:]),
		majorClassFirstNonEmpty(input.ScopeKey, source.ResolutionScopeKey),
		resolutionID,
		accountID,
		strings.TrimSpace(input.Note),
	).Scan(&newResolutionID); err != nil {
		return MajorClassResolution{}, err
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO major_class_resolution_event (
		    resolution_id, action, actor_id, note, idempotency_key
		) VALUES ($1::uuid, $2, $3, $4, $5)
		ON CONFLICT (resolution_id, idempotency_key) DO NOTHING`,
		newResolutionID,
		action,
		accountID,
		strings.TrimSpace(input.Note),
		strings.TrimSpace(input.IdempotencyKey),
	); err != nil {
		return MajorClassResolution{}, err
	}
	if err := requeueMajorClassProjectionJobs(
		ctx,
		tx,
		source.UniversityID,
		source.ApplicationYear,
		source.NormalizedClassName,
	); err != nil {
		return MajorClassResolution{}, err
	}
	if err := tx.Commit(ctx); err != nil {
		return MajorClassResolution{}, err
	}
	items, err := p.ListMajorClassResolutions(
		ctx,
		accountID,
		MajorClassResolutionFilter{
			ApplicationYear: source.ApplicationYear,
		},
	)
	if err != nil {
		return MajorClassResolution{}, err
	}
	for _, item := range items {
		if item.ResolutionID == newResolutionID {
			return item, nil
		}
	}
	return MajorClassResolution{}, ErrAdminNotFound
}

type majorClassDecisionSource struct {
	MajorClassResolution
	CatalogVersion string
}

func loadMajorClassResolutionForDecision(
	ctx context.Context,
	tx pgx.Tx,
	resolutionID string,
) (majorClassDecisionSource, error) {
	var item majorClassDecisionSource
	err := tx.QueryRow(ctx, `
		SELECT resolution_id::text, university_id, application_year,
		       source_revision_id::text, source_class_name,
		       normalized_class_name, status,
		       COALESCE(standard_class_code, ''),
		       standard_class_name, member_major_names,
		       evidence_summary, evidence::text, evidence_sha256,
		       resolution_scope_key, version,
		       COALESCE(catalog_version, '')
		FROM major_class_resolution
		WHERE resolution_id = $1::uuid
		FOR UPDATE`,
		resolutionID,
	).Scan(
		&item.ResolutionID,
		&item.UniversityID,
		&item.ApplicationYear,
		&item.SourceRevisionID,
		&item.SourceClassName,
		&item.NormalizedClassName,
		&item.Status,
		&item.StandardClassCode,
		&item.StandardClassName,
		&item.MemberMajorNames,
		&item.EvidenceSummary,
		&item.EvidenceJSON,
		&item.EvidenceSHA256,
		&item.ResolutionScopeKey,
		&item.Version,
		&item.CatalogVersion,
	)
	return item, err
}

func requeueMajorClassProjectionJobs(
	ctx context.Context,
	tx pgx.Tx,
	universityID int64,
	applicationYear int,
	className string,
) error {
	_, err := tx.Exec(ctx, `
		INSERT INTO charter_rule_projection_job (rule_set_id)
		SELECT DISTINCT rule_set.rule_set_id
		FROM charter_rule_set rule_set
		JOIN charter_rule_set_candidate member
		  ON member.rule_set_id = rule_set.rule_set_id
		JOIN rule_extraction_candidate candidate
		  ON candidate.candidate_id = member.candidate_id
		JOIN rule_template template
		  ON template.template_id = candidate.rule_template_id
		WHERE template.university_id = $1
		  AND template.application_year = $2
		  AND (
		      $3 = ANY(template.source_major_names)
		      OR $3 = ANY(template.major_selectors)
		  )
		ON CONFLICT (rule_set_id) DO UPDATE SET
		    status = 'QUEUED',
		    attempt_count = 0,
		    result_json = '{}'::jsonb,
		    error_message = '',
		    started_at = NULL,
		    completed_at = NULL,
		    deadline_at = NULL,
		    created_at = clock_timestamp(),
		    lease_owner = '',
		    lease_expires_at = NULL,
		    heartbeat_at = NULL,
		    lease_epoch =
		        charter_rule_projection_job.lease_epoch + 1
		WHERE charter_rule_projection_job.status IN (
		    'SUCCEEDED',
		    'FAILED'
		)`,
		universityID,
		applicationYear,
		className,
	)
	return err
}

func scanMajorClassResolution(
	row pgx.Row,
) (MajorClassResolution, error) {
	var item MajorClassResolution
	err := row.Scan(
		&item.ResolutionID,
		&item.UniversityID,
		&item.UniversityName,
		&item.ApplicationYear,
		&item.SourceRevisionID,
		&item.SourceClassName,
		&item.NormalizedClassName,
		&item.Status,
		&item.StandardClassCode,
		&item.StandardClassName,
		&item.MemberMajorNames,
		&item.EvidenceSummary,
		&item.EvidenceJSON,
		&item.EvidenceSHA256,
		&item.ResolutionScopeKey,
		&item.Version,
		&item.DecisionNote,
		&item.ConfirmedBy,
		&item.ConfirmedAt,
		&item.CreatedAt,
		&item.ImpactRuleCount,
		&item.ImpactMajorGroupCount,
	)
	return item, err
}

func majorClassDecisionStatus(
	action string,
) (status string, eventAction string, ok bool) {
	switch strings.TrimSpace(action) {
	case "CONFIRM":
		return "AUTO_VERIFIED", "CONFIRMED", true
	case "ADJUST":
		return "AUTO_VERIFIED", "ADJUSTED", true
	case "NOT_OFFERED":
		return "CONFIRMED_NOT_OFFERED", "NOT_OFFERED_CONFIRMED", true
	case "DEFER":
		return "DEFERRED", "DEFERRED", true
	default:
		return "", "", false
	}
}

func majorClassNullableString(value string) any {
	if strings.TrimSpace(value) == "" {
		return nil
	}
	return value
}

func majorClassFirstNonEmpty(values ...string) string {
	for _, value := range values {
		if strings.TrimSpace(value) != "" {
			return strings.TrimSpace(value)
		}
	}
	return ""
}
