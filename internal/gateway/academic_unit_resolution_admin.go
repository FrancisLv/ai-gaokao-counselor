package gateway

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"strings"
	"time"
	"unicode"

	"github.com/jackc/pgx/v5"
)

var errAcademicUnitStillOffered = errors.New(
	"ACADEMIC_UNIT_STILL_OFFERED",
)

type AcademicUnitPlanOffering struct {
	MajorName       string   `json:"major_name"`
	PlanProgramType string   `json:"plan_program_type"`
	Tuition         int64    `json:"tuition,omitempty"`
	MajorGroups     []string `json:"major_groups,omitempty"`
}

type AcademicUnitResolution struct {
	ResolutionID          string                     `json:"resolution_id"`
	UniversityID          int64                      `json:"university_id"`
	UniversityName        string                     `json:"university_name"`
	ApplicationYear       int                        `json:"application_year"`
	SourceRevisionID      string                     `json:"source_revision_id"`
	SourceUnitName        string                     `json:"source_unit_name"`
	NormalizedUnitName    string                     `json:"normalized_unit_name"`
	Status                string                     `json:"status"`
	MemberOfferings       []AcademicUnitPlanOffering `json:"member_offerings"`
	AvailableOfferings    []AcademicUnitPlanOffering `json:"available_offerings"`
	AvailableProvinces    []string                   `json:"available_provinces"`
	NotOfferedProvinces   []string                   `json:"not_offered_provinces"`
	EvidenceSummary       string                     `json:"evidence_summary"`
	EvidenceJSON          string                     `json:"evidence_json"`
	EvidenceSHA256        string                     `json:"evidence_sha256"`
	PlanSnapshotSHA256    string                     `json:"plan_snapshot_sha256"`
	Version               int                        `json:"version"`
	ImpactRuleCount       int                        `json:"impact_rule_count"`
	ImpactMajorGroupCount int                        `json:"impact_major_group_count"`
	DecisionNote          string                     `json:"decision_note"`
	ConfirmedBy           string                     `json:"confirmed_by"`
	ConfirmedAt           *time.Time                 `json:"confirmed_at"`
	CreatedAt             time.Time                  `json:"created_at"`
}

type AcademicUnitResolutionFilter struct {
	ResolutionID    string
	UniversityQuery string
	ApplicationYear int
	Status          string
	IncludeHistory  bool
	Limit           int
}

type AcademicUnitResolutionDecisionInput struct {
	Action          string
	MemberOfferings []AcademicUnitPlanOffering
	Province        string
	Note            string
	IdempotencyKey  string
}

type AcademicUnitResolutionStore interface {
	ListAcademicUnitResolutions(
		context.Context,
		string,
		AcademicUnitResolutionFilter,
	) ([]AcademicUnitResolution, error)
	DecideAcademicUnitResolution(
		context.Context,
		string,
		string,
		AcademicUnitResolutionDecisionInput,
	) (AcademicUnitResolution, error)
}

func (p *PostgresAdmin) ListAcademicUnitResolutions(
	ctx context.Context,
	accountID string,
	filter AcademicUnitResolutionFilter,
) ([]AcademicUnitResolution, error) {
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
		                            normalized_unit_name
		               ORDER BY version DESC
		           ) AS current_rank
		    FROM academic_unit_resolution resolution
		)
		SELECT resolution.resolution_id::text,
		       resolution.university_id,
		       university.name,
		       resolution.application_year,
		       resolution.source_revision_id::text,
		       resolution.source_unit_name,
		       resolution.normalized_unit_name,
		       resolution.status,
		       resolution.member_offerings::text,
		       resolution.evidence_summary,
		       resolution.evidence::text,
		       resolution.evidence_sha256::text,
		       resolution.plan_snapshot_sha256::text,
		       resolution.version,
		       resolution.decision_note,
		       resolution.confirmed_by,
		       resolution.confirmed_at,
		       resolution.created_at,
		       COALESCE((
		           SELECT jsonb_agg(
		               DISTINCT plan.province
		               ORDER BY plan.province
		           )
		           FROM enrollment_plan plan
		           WHERE plan.university_id =
		                 resolution.university_id
		             AND plan.year = resolution.application_year
		       ), '[]'::jsonb)::text AS available_provinces,
		       COALESCE((
		           SELECT jsonb_agg(
		               jsonb_build_object(
		                   'major_name', offering.major_name,
		                   'plan_program_type',
		                       offering.plan_program_type,
		                   'tuition', offering.tuition,
		                   'major_groups', offering.major_groups
		               )
		               ORDER BY offering.major_name,
		                        offering.plan_program_type
		           )
		           FROM (
		               SELECT plan.major_name,
		                      plan.plan_program_type,
		                      COALESCE(MAX(plan.tuition), 0)::bigint
		                          AS tuition,
		                      COALESCE(
		                          jsonb_agg(
		                              DISTINCT plan.major_group
		                          ) FILTER (
		                              WHERE COALESCE(
		                                  plan.major_group, ''
		                              ) <> ''
		                          ),
		                          '[]'::jsonb
		                      ) AS major_groups
		               FROM enrollment_plan plan
		               WHERE plan.university_id =
		                     resolution.university_id
		                 AND plan.year = resolution.application_year
		               GROUP BY plan.major_name,
		                        plan.plan_program_type
		           ) offering
		       ), '[]'::jsonb)::text AS available_offerings,
		       COALESCE((
		           SELECT jsonb_agg(
		               DISTINCT confirmation.province
		               ORDER BY confirmation.province
		           )
		           FROM academic_unit_not_offered_confirmation
		                confirmation
		           JOIN admission_data_current_revision current
		             ON current.revision_id =
		                confirmation.data_revision_id
		            AND current.province = confirmation.province
		            AND current.application_year =
		                confirmation.application_year
		           WHERE confirmation.university_id =
		                 resolution.university_id
		             AND confirmation.application_year =
		                 resolution.application_year
		             AND confirmation.normalized_unit_name =
		                 resolution.normalized_unit_name
		       ), '[]'::jsonb)::text AS not_offered_provinces,
		       (
		           SELECT COUNT(*)::int
		           FROM rule_template template
		           WHERE template.university_id =
		                 resolution.university_id
		             AND template.application_year =
		                 resolution.application_year
		             AND resolution.normalized_unit_name =
		                 ANY(template.academic_unit_names)
		       ) AS impact_rule_count,
		       (
		           SELECT COUNT(DISTINCT offer->>'major_group')::int
		           FROM rule_template template
		           JOIN rule_template_plan_binding binding
		             ON binding.template_id = template.template_id
		           CROSS JOIN LATERAL jsonb_array_elements(
		               binding.matched_offers
		           ) AS offer
		           WHERE template.university_id =
		                 resolution.university_id
		             AND template.application_year =
		                 resolution.application_year
		             AND resolution.normalized_unit_name =
		                 ANY(template.academic_unit_names)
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
		WHERE ($1 = '' OR resolution.resolution_id::text = $1)
		  AND ($2 = '' OR university.name ILIKE '%' || $2 || '%')
		  AND ($3 = 0 OR resolution.application_year = $3)
		  AND ($4 = '' OR resolution.status = $4)
		  AND ($5 OR resolution.current_rank = 1)
		ORDER BY
		    CASE resolution.status
		        WHEN 'UNRESOLVED' THEN 0
		        WHEN 'PROPOSED' THEN 1
		        WHEN 'STALE' THEN 2
		        ELSE 3
		    END,
		    resolution.created_at DESC,
		    resolution.resolution_id
		LIMIT $6`,
		strings.TrimSpace(filter.ResolutionID),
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
	result := []AcademicUnitResolution{}
	for rows.Next() {
		item, err := scanAcademicUnitResolution(rows)
		if err != nil {
			return nil, err
		}
		result = append(result, item)
	}
	return result, rows.Err()
}

func scanAcademicUnitResolution(row pgx.Row) (AcademicUnitResolution, error) {
	var item AcademicUnitResolution
	var membersRaw, availableOfferingsRaw, availableProvincesRaw,
		notOfferedRaw, evidenceRaw string
	if err := row.Scan(
		&item.ResolutionID,
		&item.UniversityID,
		&item.UniversityName,
		&item.ApplicationYear,
		&item.SourceRevisionID,
		&item.SourceUnitName,
		&item.NormalizedUnitName,
		&item.Status,
		&membersRaw,
		&item.EvidenceSummary,
		&evidenceRaw,
		&item.EvidenceSHA256,
		&item.PlanSnapshotSHA256,
		&item.Version,
		&item.DecisionNote,
		&item.ConfirmedBy,
		&item.ConfirmedAt,
		&item.CreatedAt,
		&availableProvincesRaw,
		&availableOfferingsRaw,
		&notOfferedRaw,
		&item.ImpactRuleCount,
		&item.ImpactMajorGroupCount,
	); err != nil {
		return AcademicUnitResolution{}, err
	}
	item.MemberOfferings = []AcademicUnitPlanOffering{}
	item.AvailableOfferings = []AcademicUnitPlanOffering{}
	item.AvailableProvinces = []string{}
	item.NotOfferedProvinces = []string{}
	if membersRaw != "" {
		if err := json.Unmarshal(
			[]byte(membersRaw),
			&item.MemberOfferings,
		); err != nil {
			return AcademicUnitResolution{}, err
		}
	}
	if availableOfferingsRaw != "" {
		if err := json.Unmarshal(
			[]byte(availableOfferingsRaw),
			&item.AvailableOfferings,
		); err != nil {
			return AcademicUnitResolution{}, err
		}
	}
	if availableProvincesRaw != "" {
		if err := json.Unmarshal(
			[]byte(availableProvincesRaw),
			&item.AvailableProvinces,
		); err != nil {
			return AcademicUnitResolution{}, err
		}
	}
	if notOfferedRaw != "" {
		if err := json.Unmarshal(
			[]byte(notOfferedRaw),
			&item.NotOfferedProvinces,
		); err != nil {
			return AcademicUnitResolution{}, err
		}
	}
	item.EvidenceJSON = evidenceRaw
	return item, nil
}

type academicUnitDecisionSource struct {
	AcademicUnitResolution
}

func loadAcademicUnitResolutionForDecision(
	ctx context.Context,
	tx pgx.Tx,
	resolutionID string,
) (academicUnitDecisionSource, error) {
	var source academicUnitDecisionSource
	var membersRaw, evidenceRaw string
	err := tx.QueryRow(ctx, `
		SELECT resolution_id::text, university_id, application_year,
		       source_revision_id::text, source_unit_name,
		       normalized_unit_name, status,
		       member_offerings::text, evidence_summary,
		       evidence::text, evidence_sha256::text,
		       plan_snapshot_sha256::text, version,
		       decision_note, confirmed_by, confirmed_at, created_at
		FROM academic_unit_resolution
		WHERE resolution_id = $1::uuid
		FOR UPDATE`,
		resolutionID,
	).Scan(
		&source.ResolutionID,
		&source.UniversityID,
		&source.ApplicationYear,
		&source.SourceRevisionID,
		&source.SourceUnitName,
		&source.NormalizedUnitName,
		&source.Status,
		&membersRaw,
		&source.EvidenceSummary,
		&evidenceRaw,
		&source.EvidenceSHA256,
		&source.PlanSnapshotSHA256,
		&source.Version,
		&source.DecisionNote,
		&source.ConfirmedBy,
		&source.ConfirmedAt,
		&source.CreatedAt,
	)
	if err != nil {
		return source, err
	}
	source.MemberOfferings = []AcademicUnitPlanOffering{}
	if membersRaw != "" {
		if err := json.Unmarshal(
			[]byte(membersRaw),
			&source.MemberOfferings,
		); err != nil {
			return source, err
		}
	}
	source.EvidenceJSON = evidenceRaw
	return source, nil
}

func (p *PostgresAdmin) DecideAcademicUnitResolution(
	ctx context.Context,
	accountID string,
	resolutionID string,
	input AcademicUnitResolutionDecisionInput,
) (AcademicUnitResolution, error) {
	if err := p.RequireRole(ctx, accountID, "DATA_GOVERNANCE"); err != nil {
		return AcademicUnitResolution{}, err
	}
	action := strings.ToUpper(strings.TrimSpace(input.Action))
	note := strings.TrimSpace(input.Note)
	idempotencyKey := strings.TrimSpace(input.IdempotencyKey)
	if action != "CONFIRM" &&
		action != "ADJUST" &&
		action != "NOT_OFFERED" {
		return AcademicUnitResolution{}, ErrAdminConflict
	}
	if idempotencyKey == "" {
		return AcademicUnitResolution{}, ErrAdminConflict
	}
	if action != "CONFIRM" && note == "" {
		return AcademicUnitResolution{}, ErrAdminConflict
	}
	if action == "CONFIRM" && note == "" {
		note = "确认学院专业集合推荐映射"
	}
	tx, err := p.pool.Begin(ctx)
	if err != nil {
		return AcademicUnitResolution{}, err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	source, err := loadAcademicUnitResolutionForDecision(
		ctx,
		tx,
		resolutionID,
	)
	if errors.Is(err, pgx.ErrNoRows) {
		return AcademicUnitResolution{}, ErrAdminNotFound
	}
	if err != nil {
		return AcademicUnitResolution{}, err
	}
	var hasNewer bool
	if err := tx.QueryRow(ctx, `
		SELECT EXISTS (
		    SELECT 1
		    FROM academic_unit_resolution
		    WHERE university_id = $1
		      AND application_year = $2
		      AND normalized_unit_name = $3
		      AND version > $4
		)`,
		source.UniversityID,
		source.ApplicationYear,
		source.NormalizedUnitName,
		source.Version,
	).Scan(&hasNewer); err != nil {
		return AcademicUnitResolution{}, err
	}
	if hasNewer {
		return AcademicUnitResolution{}, ErrAdminConflict
	}
	if action == "NOT_OFFERED" {
		province := strings.TrimSpace(input.Province)
		if !isMainlandCharterProvince(province) {
			return AcademicUnitResolution{}, ErrAdminConflict
		}
		offered, err := academicUnitOfferedInProvince(
			ctx,
			tx,
			source.UniversityID,
			source.ApplicationYear,
			province,
			source.MemberOfferings,
		)
		if err != nil {
			return AcademicUnitResolution{}, err
		}
		if offered {
			return AcademicUnitResolution{}, errAcademicUnitStillOffered
		}
		revisions, err := tx.Query(ctx, `
			SELECT DISTINCT current.revision_id
			FROM admission_data_current_revision current
			JOIN enrollment_plan plan
			  ON plan.province = current.province
			 AND plan.year = current.application_year
			 AND plan.category = current.category
			 AND plan.batch = current.batch
			 AND plan.university_id = $1
			WHERE current.province = $2
			  AND current.application_year = $3`,
			source.UniversityID,
			province,
			source.ApplicationYear,
		)
		if err != nil {
			return AcademicUnitResolution{}, err
		}
		revisionIDs := []string{}
		for revisions.Next() {
			var revisionID string
			if err := revisions.Scan(&revisionID); err != nil {
				revisions.Close()
				return AcademicUnitResolution{}, err
			}
			revisionIDs = append(revisionIDs, revisionID)
		}
		if err := revisions.Err(); err != nil {
			revisions.Close()
			return AcademicUnitResolution{}, err
		}
		revisions.Close()
		if len(revisionIDs) == 0 {
			return AcademicUnitResolution{}, ErrAdminConflict
		}
		for _, revisionID := range revisionIDs {
			if _, err := tx.Exec(ctx, `
				INSERT INTO academic_unit_not_offered_confirmation (
					university_id, application_year,
					normalized_unit_name, province,
					data_revision_id, rationale,
					confirmed_by, idempotency_key
				) VALUES (
					$1, $2, $3, $4, $5, $6, $7, $8
				)
				ON CONFLICT (
					university_id, application_year,
					normalized_unit_name, province,
					data_revision_id
				) DO NOTHING`,
				source.UniversityID,
				source.ApplicationYear,
				source.NormalizedUnitName,
				province,
				revisionID,
				note,
				accountID,
				idempotencyKey,
			); err != nil {
				return AcademicUnitResolution{}, err
			}
		}
		if _, err := tx.Exec(ctx, `
			INSERT INTO academic_unit_resolution_event (
				resolution_id, action, actor_id, note,
				idempotency_key
			) VALUES (
				$1::uuid, 'NOT_OFFERED_CONFIRMED', $2, $3, $4
			)
			ON CONFLICT (resolution_id, idempotency_key)
			DO NOTHING`,
			source.ResolutionID,
			accountID,
			province+": "+note,
			idempotencyKey,
		); err != nil {
			return AcademicUnitResolution{}, err
		}
		if err := requeueAcademicUnitProjectionJobs(
			ctx,
			tx,
			source.UniversityID,
			source.ApplicationYear,
			source.NormalizedUnitName,
		); err != nil {
			return AcademicUnitResolution{}, err
		}
		if err := tx.Commit(ctx); err != nil {
			return AcademicUnitResolution{}, err
		}
		return p.loadAcademicUnitResolutionResult(
			ctx,
			accountID,
			source.ResolutionID,
		)
	}
	if source.Status == "CONFIRMED" ||
		source.Status == "AUTO_VERIFIED" {
		return AcademicUnitResolution{}, ErrAdminConflict
	}
	members := input.MemberOfferings
	if action == "CONFIRM" {
		members = source.MemberOfferings
	}
	if len(members) == 0 {
		return AcademicUnitResolution{}, ErrAdminConflict
	}
	validMembers, err := validateAcademicUnitMemberOfferings(
		ctx,
		tx,
		source.UniversityID,
		source.ApplicationYear,
		members,
	)
	if err != nil {
		return AcademicUnitResolution{}, err
	}
	if len(validMembers) == 0 {
		return AcademicUnitResolution{}, ErrAdminConflict
	}
	hashPayload, err := json.Marshal(map[string]any{
		"source_evidence_sha256": source.EvidenceSHA256,
		"member_offerings":       validMembers,
		"action":                 action,
		"decision_note":          note,
	})
	if err != nil {
		return AcademicUnitResolution{}, err
	}
	hash := sha256.Sum256(hashPayload)
	membersJSON, err := json.Marshal(validMembers)
	if err != nil {
		return AcademicUnitResolution{}, err
	}
	var newResolutionID string
	if err := tx.QueryRow(ctx, `
		INSERT INTO academic_unit_resolution (
			university_id, application_year, source_revision_id,
			source_unit_name, normalized_unit_name, status,
			member_offerings, evidence, evidence_summary,
			evidence_sha256, plan_snapshot_sha256, version,
			supersedes_resolution_id, created_by,
			confirmed_by, confirmed_at, decision_note
		) VALUES (
			$1, $2, $3::uuid, $4, $5, 'CONFIRMED',
			$6::jsonb, $7::jsonb, $8, $9, $10,
			(
			    SELECT COALESCE(MAX(version), 0) + 1
			    FROM academic_unit_resolution
			    WHERE university_id = $1
			      AND application_year = $2
			      AND normalized_unit_name = $5
			),
			$11::uuid, $12, $12, clock_timestamp(), $13
		)
		RETURNING resolution_id::text`,
		source.UniversityID,
		source.ApplicationYear,
		source.SourceRevisionID,
		source.SourceUnitName,
		source.NormalizedUnitName,
		string(membersJSON),
		source.EvidenceJSON,
		source.EvidenceSummary,
		hex.EncodeToString(hash[:]),
		source.PlanSnapshotSHA256,
		source.ResolutionID,
		accountID,
		note,
	).Scan(&newResolutionID); err != nil {
		return AcademicUnitResolution{}, err
	}
	eventAction := "CONFIRMED"
	if action == "ADJUST" {
		eventAction = "ADJUSTED"
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO academic_unit_resolution_event (
			resolution_id, action, actor_id, note, idempotency_key
		) VALUES ($1::uuid, $2, $3, $4, $5)
		ON CONFLICT (resolution_id, idempotency_key) DO NOTHING`,
		newResolutionID,
		eventAction,
		accountID,
		note,
		idempotencyKey,
	); err != nil {
		return AcademicUnitResolution{}, err
	}
	if err := requeueAcademicUnitProjectionJobs(
		ctx,
		tx,
		source.UniversityID,
		source.ApplicationYear,
		source.NormalizedUnitName,
	); err != nil {
		return AcademicUnitResolution{}, err
	}
	if err := tx.Commit(ctx); err != nil {
		return AcademicUnitResolution{}, err
	}
	return p.loadAcademicUnitResolutionResult(
		ctx,
		accountID,
		newResolutionID,
	)
}

func validateAcademicUnitMemberOfferings(
	ctx context.Context,
	tx pgx.Tx,
	universityID int64,
	applicationYear int,
	offerings []AcademicUnitPlanOffering,
) ([]AcademicUnitPlanOffering, error) {
	rows, err := tx.Query(ctx, `
		SELECT DISTINCT major_name, plan_program_type
		FROM enrollment_plan
		WHERE university_id = $1
		  AND year = $2`,
		universityID,
		applicationYear,
	)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	valid := map[string]AcademicUnitPlanOffering{}
	for rows.Next() {
		var majorName, programType string
		if err := rows.Scan(&majorName, &programType); err != nil {
			return nil, err
		}
		item := AcademicUnitPlanOffering{
			MajorName:       strings.TrimSpace(majorName),
			PlanProgramType: strings.TrimSpace(programType),
		}
		valid[item.MajorName+"\x00"+item.PlanProgramType] = item
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	seen := map[string]bool{}
	result := []AcademicUnitPlanOffering{}
	for _, offering := range offerings {
		key := strings.TrimSpace(offering.MajorName) + "\x00" +
			strings.TrimSpace(offering.PlanProgramType)
		item, ok := valid[key]
		if !ok {
			return nil, ErrAdminConflict
		}
		if seen[key] {
			continue
		}
		seen[key] = true
		result = append(result, item)
	}
	return result, nil
}

func academicUnitOfferedInProvince(
	ctx context.Context,
	tx pgx.Tx,
	universityID int64,
	applicationYear int,
	province string,
	offerings []AcademicUnitPlanOffering,
) (bool, error) {
	if len(offerings) == 0 {
		return false, nil
	}
	wanted := make(map[string]bool, len(offerings))
	for _, offering := range offerings {
		wanted[academicUnitOfferingKey(
			offering.MajorName,
			offering.PlanProgramType,
		)] = true
	}
	rows, err := tx.Query(ctx, `
		SELECT major_name, plan_program_type
		FROM enrollment_plan
		WHERE university_id = $1
		  AND year = $2
		  AND province = $3`,
		universityID,
		applicationYear,
		province,
	)
	if err != nil {
		return false, err
	}
	defer rows.Close()
	for rows.Next() {
		var majorName, programType string
		if err := rows.Scan(&majorName, &programType); err != nil {
			return false, err
		}
		if wanted[academicUnitOfferingKey(
			majorName,
			programType,
		)] {
			return true, nil
		}
	}
	return false, rows.Err()
}

func academicUnitOfferingKey(
	majorName string,
	programType string,
) string {
	return normalizeAcademicUnitMajorName(majorName) + "\x00" +
		strings.TrimSpace(programType)
}

func normalizeAcademicUnitMajorName(value string) string {
	normalized := strings.Map(func(r rune) rune {
		if unicode.IsSpace(r) {
			return -1
		}
		switch r {
		case '（':
			return '('
		case '）':
			return ')'
		default:
			return r
		}
	}, value)
	normalized = strings.Trim(normalized, "。；;，,：: ")
	for strings.HasSuffix(normalized, "专业") {
		normalized = strings.TrimSuffix(normalized, "专业")
	}
	return normalized
}

func requeueAcademicUnitProjectionJobs(
	ctx context.Context,
	tx pgx.Tx,
	universityID int64,
	applicationYear int,
	normalizedUnitName string,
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
		  AND $3 = ANY(template.academic_unit_names)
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
		normalizedUnitName,
	)
	return err
}

func (p *PostgresAdmin) loadAcademicUnitResolutionResult(
	ctx context.Context,
	accountID string,
	resolutionID string,
) (AcademicUnitResolution, error) {
	items, err := p.ListAcademicUnitResolutions(
		ctx,
		accountID,
		AcademicUnitResolutionFilter{
			ResolutionID: resolutionID,
			Limit:        1,
		},
	)
	if err != nil {
		return AcademicUnitResolution{}, err
	}
	if len(items) == 0 {
		return AcademicUnitResolution{}, ErrAdminNotFound
	}
	return items[0], nil
}
