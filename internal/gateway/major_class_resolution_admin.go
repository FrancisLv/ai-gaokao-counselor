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

type MajorCatalogMember struct {
	NationalMajorCode string `json:"national_major_code"`
	NationalMajorName string `json:"national_major_name"`
	SchoolMajorName   string `json:"school_major_name"`
	BaseMajorName     string `json:"base_major_name"`
}

type MajorClassResolution struct {
	ResolutionID          string               `json:"resolution_id"`
	UniversityID          int64                `json:"university_id"`
	UniversityName        string               `json:"university_name"`
	ApplicationYear       int                  `json:"application_year"`
	SourceRevisionID      string               `json:"source_revision_id"`
	SourceClassName       string               `json:"source_class_name"`
	NormalizedClassName   string               `json:"normalized_class_name"`
	Status                string               `json:"status"`
	StandardClassCode     string               `json:"standard_class_code"`
	StandardClassName     string               `json:"standard_class_name"`
	MemberMajorNames      []string             `json:"member_major_names"`
	EvidenceSummary       string               `json:"evidence_summary"`
	EvidenceJSON          string               `json:"evidence_json"`
	EvidenceSHA256        string               `json:"evidence_sha256"`
	CatalogVersion        string               `json:"catalog_version"`
	CatalogSourceURI      string               `json:"catalog_source_uri"`
	CatalogContentSHA256  string               `json:"catalog_content_sha256"`
	CatalogCoverageStatus string               `json:"catalog_coverage_status"`
	MemberMajors          []MajorCatalogMember `json:"member_majors"`
	DefinitionKey         string               `json:"definition_key"`
	DefinitionScopeJSON   string               `json:"definition_scope_json"`
	SourceType            string               `json:"source_type"`
	SourceVersion         string               `json:"source_version"`
	InputSHA256           string               `json:"input_sha256"`
	SourceSnapshotID      string               `json:"source_snapshot_id"`
	SourceExtractionRunID string               `json:"source_extraction_run_id"`
	ResolutionScopeKey    string               `json:"resolution_scope_key"`
	Version               int                  `json:"version"`
	ImpactRuleCount       int                  `json:"impact_rule_count"`
	ImpactMajorGroupCount int                  `json:"impact_major_group_count"`
	DecisionNote          string               `json:"decision_note"`
	ConfirmedBy           string               `json:"confirmed_by"`
	ConfirmedAt           *time.Time           `json:"confirmed_at"`
	CreatedAt             time.Time            `json:"created_at"`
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
		               PARTITION BY university_id,
		                            application_year,
		                            definition_key
		               ORDER BY version DESC, created_at DESC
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
		       ) AS impact_major_group_count,
		       COALESCE(resolution.catalog_version, ''),
		       COALESCE(catalog.source_uri, ''),
		       COALESCE(catalog.content_sha256, ''),
		       COALESCE(catalog.coverage_status, ''),
		       resolution.member_majors::text,
		       resolution.definition_key,
		       resolution.definition_scope::text,
		       resolution.source_type,
		       resolution.source_version,
		       resolution.input_sha256,
		       COALESCE(resolution.source_snapshot_id::text, ''),
		       COALESCE(
		           resolution.source_extraction_run_id::text,
		           ''
		       )
		FROM ranked resolution
		JOIN university ON university.id = resolution.university_id
		LEFT JOIN major_catalog_version catalog
		  ON catalog.catalog_version = resolution.catalog_version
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
	definitionKey := strings.TrimSpace(source.DefinitionKey)
	if definitionKey == "" {
		definitionKey = fmt.Sprintf(
			"school:%d:%d:%s",
			source.UniversityID,
			source.ApplicationYear,
			source.NormalizedClassName,
		)
	}
	var hasNewer bool
	if err := tx.QueryRow(ctx, `
		SELECT EXISTS (
		    SELECT 1
		    FROM major_class_resolution
		    WHERE definition_key = $1
		      AND version > $2
		)`,
		definitionKey,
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
	scopeKey := majorClassFirstNonEmpty(
		input.ScopeKey,
		source.ResolutionScopeKey,
	)
	memberMajorsJSON, err := majorClassMemberMajorsJSON(
		source.MemberMajorsJSON,
		members,
	)
	if err != nil {
		return MajorClassResolution{}, err
	}
	definitionScopeJSON := strings.TrimSpace(
		source.DefinitionScopeJSON,
	)
	if definitionScopeJSON == "" {
		definitionScopeJSON = "{}"
	}
	dependency, hasDependency, err :=
		loadMajorClassDecisionDependency(ctx, tx, resolutionID)
	if err != nil {
		return MajorClassResolution{}, err
	}
	hashPayload, err := json.Marshal(map[string]any{
		"source_evidence_sha256":   source.EvidenceSHA256,
		"member_major_names":       members,
		"decision_note":            strings.TrimSpace(input.Note),
		"source_snapshot_id":       source.SourceSnapshotID,
		"source_extraction_run_id": source.SourceExtractionRunID,
	})
	if err != nil {
		return MajorClassResolution{}, err
	}
	hash := sha256.Sum256(hashPayload)
	inputPayload, err := json.Marshal(map[string]any{
		"version":             "major-class-decision-input-v1",
		"source_input_sha256": source.InputSHA256,
		"status":              status,
		"member_major_names":  members,
		"scope_key":           scopeKey,
		"note":                strings.TrimSpace(input.Note),
	})
	if err != nil {
		return MajorClassResolution{}, err
	}
	inputHash := sha256.Sum256(inputPayload)
	scopeHash, err := majorClassJSONSHA256(definitionScopeJSON)
	if err != nil {
		return MajorClassResolution{}, err
	}
	upstreamPayload := ""
	upstreamHash := ""
	definitionScopeSHA256 := scopeHash
	catalogContentSHA256 := ""
	officialSnapshotIDs := []string{}
	officialSnapshotSHA256s := []string{}
	officialExtractionRunIDs := []string{}
	planRevisionIDs := []string{}
	planSnapshotSHA256 := ""
	legacyBackfill := false
	if hasDependency {
		upstreamPayload = dependency.UpstreamPayload
		upstreamHash = dependency.UpstreamDependencySHA256
		definitionScopeSHA256 = dependency.DefinitionScopeSHA256
		catalogContentSHA256 = dependency.CatalogContentSHA256
		officialSnapshotIDs = dependency.OfficialSnapshotIDs
		officialSnapshotSHA256s =
			dependency.OfficialSnapshotSHA256s
		officialExtractionRunIDs =
			dependency.OfficialExtractionRunIDs
		planRevisionIDs = dependency.PlanRevisionIDs
		planSnapshotSHA256 = dependency.PlanSnapshotSHA256
		legacyBackfill = dependency.LegacyBackfill
	} else {
		var scopeValue any = map[string]any{}
		if err := json.Unmarshal(
			[]byte(definitionScopeJSON),
			&scopeValue,
		); err != nil {
			return MajorClassResolution{}, err
		}
		definitionScopeSHA256, err = majorClassValueSHA256(scopeValue)
		if err != nil {
			return MajorClassResolution{}, err
		}
		if strings.TrimSpace(source.SourceSnapshotID) != "" {
			officialSnapshotIDs = []string{source.SourceSnapshotID}
		}
		if strings.TrimSpace(source.SourceExtractionRunID) != "" {
			officialExtractionRunIDs =
				[]string{source.SourceExtractionRunID}
		}
		planSnapshotSHA256 = source.InputSHA256
		if !majorClassSHA256Valid(planSnapshotSHA256) {
			planSnapshotSHA256, err = majorClassValueSHA256([]any{})
			if err != nil {
				return MajorClassResolution{}, err
			}
		}
		upstream := map[string]any{
			"version":                     "major-class-definition-upstream-v1",
			"university_id":               source.UniversityID,
			"definition_key":              definitionKey,
			"normalized_class_name":       source.NormalizedClassName,
			"status":                      source.Status,
			"source_type":                 source.SourceType,
			"source_version":              source.SourceVersion,
			"catalog_version":             source.CatalogVersion,
			"catalog_content_sha256":      catalogContentSHA256,
			"official_snapshot_ids":       officialSnapshotIDs,
			"official_snapshot_sha256s":   officialSnapshotSHA256s,
			"official_extraction_run_ids": officialExtractionRunIDs,
			"plan_revision_ids":           planRevisionIDs,
			"plan_snapshot_sha256":        planSnapshotSHA256,
			"definition_scope":            scopeValue,
			"definition_scope_sha256":     definitionScopeSHA256,
			"member_major_names":          source.MemberMajorNames,
			"member_set_sha256":           source.InputSHA256,
			"evidence_sha256":             source.EvidenceSHA256,
		}
		upstreamHash, err = majorClassValueSHA256(upstream)
		if err != nil {
			return MajorClassResolution{}, err
		}
		upstreamBytes, err := json.Marshal(upstream)
		if err != nil {
			return MajorClassResolution{}, err
		}
		upstreamPayload = string(upstreamBytes)
	}
	sortedMembers := uniqueSortedStringValues(members)
	memberSetSHA256, err := majorClassValueSHA256(sortedMembers)
	if err != nil {
		return MajorClassResolution{}, err
	}
	manualPayload := map[string]any{
		"action":                   input.Action,
		"decision_note":            strings.TrimSpace(input.Note),
		"supersedes_resolution_id": resolutionID,
		"decision_input_sha256":    hex.EncodeToString(inputHash[:]),
		"status":                   status,
		"member_major_names":       members,
		"member_set_sha256":        memberSetSHA256,
		"evidence_sha256":          source.EvidenceSHA256,
		"definition_scope_sha256":  definitionScopeSHA256,
	}
	decisionSHA256, err := majorClassValueSHA256(manualPayload)
	if err != nil {
		return MajorClassResolution{}, err
	}
	dependencySHA256, err := majorClassValueSHA256(map[string]any{
		"upstream_sha256": upstreamHash,
		"decision_sha256": decisionSHA256,
	})
	if err != nil {
		return MajorClassResolution{}, err
	}
	var newVersion int
	if err := tx.QueryRow(ctx, `
		SELECT COALESCE(MAX(version), 0) + 1
		FROM major_class_resolution
		WHERE definition_key = $1`,
		definitionKey,
	).Scan(&newVersion); err != nil {
		return MajorClassResolution{}, err
	}
	var newResolutionID string
	if err := tx.QueryRow(ctx, `
		INSERT INTO major_class_resolution (
		    university_id, application_year, source_revision_id,
		    source_class_name, normalized_class_name, status,
		    catalog_version, standard_class_code, standard_class_name,
		    member_major_names, evidence, evidence_summary,
		    evidence_sha256, resolution_scope_key, version,
		    supersedes_resolution_id, created_by,
		    confirmed_by, confirmed_at, decision_note,
		    definition_key, definition_scope, member_majors,
		    source_type, source_version, input_sha256,
		    source_snapshot_id, source_extraction_run_id
		) VALUES (
		    $1, $2, $3::uuid, $4, $5, $6, $7, $8, $9,
		    $10, $11::jsonb, $12, $13, $14, $15,
		    $16::uuid, $17, $18, clock_timestamp(), $19,
		    $20, $21::jsonb, $22::jsonb, $23, $24, $25,
		    $26::uuid, $27::uuid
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
		scopeKey,
		newVersion,
		resolutionID,
		accountID,
		accountID,
		strings.TrimSpace(input.Note),
		definitionKey,
		definitionScopeJSON,
		memberMajorsJSON,
		"MANUAL_CONFIRMATION",
		majorClassFirstNonEmpty(
			source.SourceVersion,
			source.CatalogVersion,
		),
		dependencySHA256,
		majorClassNullableString(source.SourceSnapshotID),
		majorClassNullableString(source.SourceExtractionRunID),
	).Scan(&newResolutionID); err != nil {
		return MajorClassResolution{}, err
	}
	dependencyPayload := map[string]any{
		"version":  "major-class-definition-dependency-v1",
		"upstream": json.RawMessage(upstreamPayload),
		"manual":   manualPayload,
	}
	if legacyBackfill {
		dependencyPayload["legacy_backfill"] = true
	}
	dependencyPayloadJSON, err := json.Marshal(dependencyPayload)
	if err != nil {
		return MajorClassResolution{}, err
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO major_class_definition_dependency (
		    resolution_id, university_id, application_year,
		    definition_key, normalized_class_name,
		    definition_scope, definition_scope_sha256,
		    catalog_version, catalog_content_sha256,
		    official_snapshot_ids, official_snapshot_sha256s,
		    official_extraction_run_ids,
		    plan_revision_ids, plan_snapshot_sha256,
		    member_major_names, member_set_sha256,
		    evidence_sha256, upstream_dependency_sha256,
		    decision_sha256, dependency_sha256,
		    dependency_payload
		) VALUES (
		    $1::uuid, $2, $3, $4, $5,
		    $6::jsonb, $7, $8, $9,
		    $10::text[], $11::text[], $12::text[],
		    $13::text[], $14,
		    $15::text[], $16, $17, $18,
		    $19, $20, $21::jsonb
		)`,
		newResolutionID,
		source.UniversityID,
		source.ApplicationYear,
		definitionKey,
		source.NormalizedClassName,
		definitionScopeJSON,
		definitionScopeSHA256,
		source.CatalogVersion,
		catalogContentSHA256,
		officialSnapshotIDs,
		officialSnapshotSHA256s,
		officialExtractionRunIDs,
		planRevisionIDs,
		planSnapshotSHA256,
		members,
		memberSetSHA256,
		source.EvidenceSHA256,
		upstreamHash,
		decisionSHA256,
		dependencySHA256,
		string(dependencyPayloadJSON),
	); err != nil {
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
	if _, err := enqueueMajorClassDependencyChange(
		ctx,
		tx,
		MajorClassDependencyChangeInput{
			UniversityID:    source.UniversityID,
			ApplicationYear: source.ApplicationYear,
			ChangeKind:      "CATEGORY_DISPOSITION",
			SourceID:        newResolutionID,
			SourceSHA256:    dependencySHA256,
			ClassNames: []string{
				source.NormalizedClassName,
			},
			Payload: map[string]any{
				"action":                   action,
				"decision_note":            strings.TrimSpace(input.Note),
				"supersedes_resolution_id": resolutionID,
				"member_major_names":       members,
			},
			IdempotencyKey: "CATEGORY_DISPOSITION:" +
				newResolutionID,
		},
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
	MemberMajorsJSON string
}

type majorClassDecisionDependency struct {
	DefinitionScopeSHA256    string
	CatalogContentSHA256     string
	OfficialSnapshotIDs      []string
	OfficialSnapshotSHA256s  []string
	OfficialExtractionRunIDs []string
	PlanRevisionIDs          []string
	PlanSnapshotSHA256       string
	UpstreamDependencySHA256 string
	UpstreamPayload          string
	LegacyBackfill           bool
}

func loadMajorClassDecisionDependency(
	ctx context.Context,
	tx pgx.Tx,
	resolutionID string,
) (majorClassDecisionDependency, bool, error) {
	var item majorClassDecisionDependency
	err := tx.QueryRow(ctx, `
		SELECT definition_scope_sha256::text,
		       catalog_content_sha256,
		       official_snapshot_ids,
		       official_snapshot_sha256s,
		       official_extraction_run_ids,
		       plan_revision_ids,
		       plan_snapshot_sha256::text,
		       upstream_dependency_sha256::text,
		       COALESCE(
		           dependency_payload->'upstream',
		           '{}'::jsonb
		       )::text,
		       COALESCE(
		           (dependency_payload->>'legacy_backfill')::boolean,
		           FALSE
		       )
		FROM major_class_definition_dependency
		WHERE resolution_id = $1::uuid`,
		resolutionID,
	).Scan(
		&item.DefinitionScopeSHA256,
		&item.CatalogContentSHA256,
		&item.OfficialSnapshotIDs,
		&item.OfficialSnapshotSHA256s,
		&item.OfficialExtractionRunIDs,
		&item.PlanRevisionIDs,
		&item.PlanSnapshotSHA256,
		&item.UpstreamDependencySHA256,
		&item.UpstreamPayload,
		&item.LegacyBackfill,
	)
	if errors.Is(err, pgx.ErrNoRows) {
		return majorClassDecisionDependency{}, false, nil
	}
	if err != nil {
		return majorClassDecisionDependency{}, false, err
	}
	return item, true, nil
}

func majorClassValueSHA256(value any) (string, error) {
	encoded, err := json.Marshal(value)
	if err != nil {
		return "", err
	}
	digest := sha256.Sum256(encoded)
	return hex.EncodeToString(digest[:]), nil
}

func majorClassJSONSHA256(raw string) (string, error) {
	var value any = map[string]any{}
	if strings.TrimSpace(raw) != "" {
		if err := json.Unmarshal([]byte(raw), &value); err != nil {
			return "", err
		}
	}
	return majorClassValueSHA256(value)
}

func majorClassSHA256Valid(value string) bool {
	if len(value) != 64 {
		return false
	}
	_, err := hex.DecodeString(value)
	return err == nil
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
		       COALESCE(catalog_version, ''),
		       member_majors::text,
		       definition_key,
		       definition_scope::text,
		       source_type, source_version, input_sha256,
		       COALESCE(source_snapshot_id::text, ''),
		       COALESCE(source_extraction_run_id::text, '')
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
		&item.MemberMajorsJSON,
		&item.DefinitionKey,
		&item.DefinitionScopeJSON,
		&item.SourceType,
		&item.SourceVersion,
		&item.InputSHA256,
		&item.SourceSnapshotID,
		&item.SourceExtractionRunID,
	)
	return item, err
}

func majorClassMemberMajorsJSON(
	sourceJSON string,
	names []string,
) (string, error) {
	var sourceMembers []MajorCatalogMember
	if strings.TrimSpace(sourceJSON) != "" {
		if err := json.Unmarshal(
			[]byte(sourceJSON),
			&sourceMembers,
		); err != nil {
			return "", err
		}
	}
	byName := map[string]MajorCatalogMember{}
	for _, member := range sourceMembers {
		name := strings.TrimSpace(member.SchoolMajorName)
		if name == "" {
			name = strings.TrimSpace(member.NationalMajorName)
		}
		if name != "" {
			byName[name] = member
		}
	}
	result := make([]MajorCatalogMember, 0, len(names))
	for _, rawName := range names {
		name := strings.TrimSpace(rawName)
		if name == "" {
			continue
		}
		if existing, ok := byName[name]; ok {
			existing.SchoolMajorName = name
			result = append(result, existing)
			continue
		}
		result = append(result, MajorCatalogMember{
			NationalMajorName: name,
			SchoolMajorName:   name,
			BaseMajorName:     name,
		})
	}
	encoded, err := json.Marshal(result)
	if err != nil {
		return "", err
	}
	return string(encoded), nil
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
	var memberMajorsJSON string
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
		&item.CatalogVersion,
		&item.CatalogSourceURI,
		&item.CatalogContentSHA256,
		&item.CatalogCoverageStatus,
		&memberMajorsJSON,
		&item.DefinitionKey,
		&item.DefinitionScopeJSON,
		&item.SourceType,
		&item.SourceVersion,
		&item.InputSHA256,
		&item.SourceSnapshotID,
		&item.SourceExtractionRunID,
	)
	if err != nil {
		return MajorClassResolution{}, err
	}
	if strings.TrimSpace(memberMajorsJSON) != "" {
		if err := json.Unmarshal(
			[]byte(memberMajorsJSON),
			&item.MemberMajors,
		); err != nil {
			return MajorClassResolution{}, err
		}
	}
	if item.MemberMajors == nil {
		item.MemberMajors = []MajorCatalogMember{}
	}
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
