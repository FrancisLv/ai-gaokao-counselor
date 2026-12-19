package gateway

import (
	"context"
	"encoding/json"
	"strings"
	"time"
)

type MajorClassResolutionDependencySummary struct {
	ResolutionID             string    `json:"resolution_id"`
	Version                  int       `json:"version"`
	Status                   string    `json:"status"`
	SourceType               string    `json:"source_type"`
	SourceVersion            string    `json:"source_version"`
	CatalogVersion           string    `json:"catalog_version"`
	SourceSnapshotID         string    `json:"source_snapshot_id"`
	SourceExtractionRunID    string    `json:"source_extraction_run_id"`
	MemberMajorNames         []string  `json:"member_major_names"`
	EvidenceSHA256           string    `json:"evidence_sha256"`
	InputSHA256              string    `json:"input_sha256"`
	DependencySHA256         string    `json:"dependency_sha256"`
	UpstreamDependencySHA256 string    `json:"upstream_dependency_sha256"`
	PlanRevisionIDs          []string  `json:"plan_revision_ids"`
	OfficialSnapshotSHA256s  []string  `json:"official_snapshot_sha256s"`
	PlanSnapshotSHA256       string    `json:"plan_snapshot_sha256"`
	DecisionSHA256           string    `json:"decision_sha256"`
	CreatedBy                string    `json:"created_by"`
	CreatedAt                time.Time `json:"created_at"`
	Current                  bool      `json:"current"`
}

type MajorClassResolutionVersionChain struct {
	DefinitionKey       string                                  `json:"definition_key"`
	UniversityID        int64                                   `json:"university_id"`
	UniversityName      string                                  `json:"university_name"`
	ApplicationYear     int                                     `json:"application_year"`
	NormalizedClassName string                                  `json:"normalized_class_name"`
	DefinitionScopeJSON string                                  `json:"definition_scope_json"`
	CurrentVersion      int                                     `json:"current_version"`
	Versions            []MajorClassResolutionDependencySummary `json:"versions"`
}

type MajorClassDependencyChangeEvent struct {
	EventID              string          `json:"event_id"`
	RecomputeJobID       string          `json:"recompute_job_id"`
	UniversityID         int64           `json:"university_id"`
	UniversityName       string          `json:"university_name"`
	ApplicationYear      int             `json:"application_year"`
	ChangeKind           string          `json:"change_kind"`
	SourceID             string          `json:"source_id"`
	SourceSHA256         string          `json:"source_sha256"`
	AffectedClassNames   []string        `json:"affected_class_names"`
	AffectedProvinces    []string        `json:"affected_provinces"`
	RequeuedRuleSetCount int             `json:"requeued_rule_set_count"`
	Payload              json.RawMessage `json:"payload"`
	DetectedAt           time.Time       `json:"detected_at"`
}

type MajorClassResolutionRecomputeJobView struct {
	JobID                string     `json:"job_id"`
	UniversityID         int64      `json:"university_id"`
	UniversityName       string     `json:"university_name"`
	ApplicationYear      int        `json:"application_year"`
	Status               string     `json:"status"`
	Generation           int64      `json:"generation"`
	AffectedClassNames   []string   `json:"affected_class_names"`
	AffectedProvinces    []string   `json:"affected_provinces"`
	NewVersionCount      int        `json:"new_version_count"`
	RequeuedRuleSetCount int        `json:"requeued_rule_set_count"`
	AttemptCount         int        `json:"attempt_count"`
	LastEventKind        string     `json:"last_event_kind"`
	LastSourceID         string     `json:"last_source_id"`
	LastSourceSHA256     string     `json:"last_source_sha256"`
	ErrorMessage         string     `json:"error_message"`
	CreatedAt            time.Time  `json:"created_at"`
	UpdatedAt            time.Time  `json:"updated_at"`
	StartedAt            *time.Time `json:"started_at"`
	CompletedAt          *time.Time `json:"completed_at"`
}

type MajorClassResolutionHistoryView struct {
	Changes       []MajorClassDependencyChangeEvent      `json:"changes"`
	RecomputeJobs []MajorClassResolutionRecomputeJobView `json:"recompute_jobs"`
	VersionChains []MajorClassResolutionVersionChain     `json:"version_chains"`
}

type MajorClassResolutionHistoryFilter struct {
	UniversityQuery string
	ApplicationYear int
	Limit           int
}

type MajorClassResolutionHistoryStore interface {
	GetMajorClassResolutionHistory(
		context.Context,
		string,
		MajorClassResolutionHistoryFilter,
	) (MajorClassResolutionHistoryView, error)
}

func (p *PostgresAdmin) GetMajorClassResolutionHistory(
	ctx context.Context,
	accountID string,
	filter MajorClassResolutionHistoryFilter,
) (MajorClassResolutionHistoryView, error) {
	if err := p.requireAnyRole(
		ctx,
		accountID,
		"DATA_GOVERNANCE",
		"RULE_REVIEWER",
	); err != nil {
		return MajorClassResolutionHistoryView{}, err
	}
	if filter.Limit <= 0 || filter.Limit > 200 {
		filter.Limit = 100
	}
	universityQuery := strings.TrimSpace(filter.UniversityQuery)
	result := MajorClassResolutionHistoryView{
		Changes:       []MajorClassDependencyChangeEvent{},
		RecomputeJobs: []MajorClassResolutionRecomputeJobView{},
		VersionChains: []MajorClassResolutionVersionChain{},
	}
	changeRows, err := p.pool.Query(ctx, `
		SELECT event.event_id::text,
		       event.recompute_job_id::text,
		       event.university_id,
		       university.name,
		       event.application_year,
		       event.change_kind,
		       event.source_id,
		       event.source_sha256,
		       event.affected_class_names,
		       event.affected_provinces,
		       event.requeued_rule_set_count,
		       event.payload::text,
		       event.detected_at
		FROM major_class_dependency_change_event event
		JOIN university ON university.id = event.university_id
		WHERE ($1 = '' OR university.name ILIKE '%' || $1 || '%')
		  AND ($2 = 0 OR event.application_year = $2)
		ORDER BY event.detected_at DESC, event.event_id DESC
		LIMIT $3`,
		universityQuery,
		filter.ApplicationYear,
		filter.Limit,
	)
	if err != nil {
		return MajorClassResolutionHistoryView{}, err
	}
	for changeRows.Next() {
		var item MajorClassDependencyChangeEvent
		var payloadRaw string
		if err := changeRows.Scan(
			&item.EventID,
			&item.RecomputeJobID,
			&item.UniversityID,
			&item.UniversityName,
			&item.ApplicationYear,
			&item.ChangeKind,
			&item.SourceID,
			&item.SourceSHA256,
			&item.AffectedClassNames,
			&item.AffectedProvinces,
			&item.RequeuedRuleSetCount,
			&payloadRaw,
			&item.DetectedAt,
		); err != nil {
			changeRows.Close()
			return MajorClassResolutionHistoryView{}, err
		}
		if !json.Valid([]byte(payloadRaw)) {
			payloadRaw = "{}"
		}
		item.Payload = json.RawMessage(payloadRaw)
		result.Changes = append(result.Changes, item)
	}
	if err := changeRows.Err(); err != nil {
		changeRows.Close()
		return MajorClassResolutionHistoryView{}, err
	}
	changeRows.Close()

	jobRows, err := p.pool.Query(ctx, `
		SELECT job.job_id::text,
		       job.university_id,
		       university.name,
		       job.application_year,
		       job.status,
		       job.generation,
		       job.affected_class_names,
		       job.affected_provinces,
		       job.new_version_count,
		       job.requeued_rule_set_count,
		       job.attempt_count,
		       job.last_event_kind,
		       job.last_source_id,
		       job.last_source_sha256,
		       job.error_message,
		       job.created_at,
		       job.updated_at,
		       job.started_at,
		       job.completed_at
		FROM major_class_resolution_recompute_job job
		JOIN university ON university.id = job.university_id
		WHERE ($1 = '' OR university.name ILIKE '%' || $1 || '%')
		  AND ($2 = 0 OR job.application_year = $2)
		ORDER BY job.updated_at DESC, job.job_id DESC
		LIMIT $3`,
		universityQuery,
		filter.ApplicationYear,
		filter.Limit,
	)
	if err != nil {
		return MajorClassResolutionHistoryView{}, err
	}
	for jobRows.Next() {
		var item MajorClassResolutionRecomputeJobView
		if err := jobRows.Scan(
			&item.JobID,
			&item.UniversityID,
			&item.UniversityName,
			&item.ApplicationYear,
			&item.Status,
			&item.Generation,
			&item.AffectedClassNames,
			&item.AffectedProvinces,
			&item.NewVersionCount,
			&item.RequeuedRuleSetCount,
			&item.AttemptCount,
			&item.LastEventKind,
			&item.LastSourceID,
			&item.LastSourceSHA256,
			&item.ErrorMessage,
			&item.CreatedAt,
			&item.UpdatedAt,
			&item.StartedAt,
			&item.CompletedAt,
		); err != nil {
			jobRows.Close()
			return MajorClassResolutionHistoryView{}, err
		}
		result.RecomputeJobs = append(result.RecomputeJobs, item)
	}
	if err := jobRows.Err(); err != nil {
		jobRows.Close()
		return MajorClassResolutionHistoryView{}, err
	}
	jobRows.Close()

	versionRows, err := p.pool.Query(ctx, `
		WITH filtered AS (
		    SELECT resolution.*,
		           university.name AS university_name,
		           COALESCE(dependency.dependency_sha256::text, '')
		               AS dependency_sha256,
		           COALESCE(
		               dependency.upstream_dependency_sha256::text,
		               ''
		           ) AS upstream_dependency_sha256,
		           COALESCE(
		               dependency.plan_revision_ids,
		               ARRAY[]::TEXT[]
		           ) AS plan_revision_ids,
		           COALESCE(
		               dependency.official_snapshot_sha256s,
		               ARRAY[]::TEXT[]
		           ) AS official_snapshot_sha256s,
		           COALESCE(dependency.plan_snapshot_sha256::text, '')
		               AS plan_snapshot_sha256,
		           COALESCE(dependency.decision_sha256, '')
		               AS decision_sha256,
		           MAX(resolution.version) OVER (
		               PARTITION BY resolution.definition_key
		           ) AS latest_version
		    FROM major_class_resolution resolution
		    JOIN university ON university.id = resolution.university_id
		    LEFT JOIN major_class_definition_dependency dependency
		      ON dependency.resolution_id = resolution.resolution_id
		    WHERE ($1 = '' OR university.name ILIKE '%' || $1 || '%')
		      AND ($2 = 0 OR resolution.application_year = $2)
		),
		selected_chains AS (
		    SELECT definition_key
		    FROM filtered
		    GROUP BY definition_key
		    ORDER BY MIN(normalized_class_name), definition_key
		    LIMIT $3
		)
		SELECT definition_key,
		       university_id,
		       university_name,
		       application_year,
		       normalized_class_name,
		       definition_scope::text,
		       latest_version,
		       resolution_id::text,
		       version,
		       status,
		       source_type,
		       source_version,
		       COALESCE(catalog_version, ''),
		       COALESCE(source_snapshot_id::text, ''),
		       COALESCE(source_extraction_run_id::text, ''),
		       member_major_names,
		       evidence_sha256::text,
		       input_sha256::text,
		       dependency_sha256,
		       upstream_dependency_sha256,
		       plan_revision_ids,
		       official_snapshot_sha256s,
		       plan_snapshot_sha256,
		       decision_sha256,
		       created_by,
		       created_at
		FROM filtered
		WHERE definition_key IN (
		    SELECT definition_key FROM selected_chains
		)
		ORDER BY normalized_class_name,
		         definition_key,
		         version DESC`,
		universityQuery,
		filter.ApplicationYear,
		filter.Limit,
	)
	if err != nil {
		return MajorClassResolutionHistoryView{}, err
	}
	chainIndex := map[string]int{}
	for versionRows.Next() {
		var definitionKey, universityName, normalizedClass,
			scopeJSON, resolutionID, status, sourceType,
			sourceVersion, catalogVersion, sourceSnapshotID,
			sourceExtractionRunID, evidenceSHA, inputSHA,
			dependencySHA, upstreamSHA, planSnapshotSHA,
			decisionSHA, createdBy string
		var universityID int64
		var applicationYear, latestVersion, version int
		var memberNames, planRevisionIDs,
			officialSnapshotSHA256s []string
		var createdAt time.Time
		if err := versionRows.Scan(
			&definitionKey,
			&universityID,
			&universityName,
			&applicationYear,
			&normalizedClass,
			&scopeJSON,
			&latestVersion,
			&resolutionID,
			&version,
			&status,
			&sourceType,
			&sourceVersion,
			&catalogVersion,
			&sourceSnapshotID,
			&sourceExtractionRunID,
			&memberNames,
			&evidenceSHA,
			&inputSHA,
			&dependencySHA,
			&upstreamSHA,
			&planRevisionIDs,
			&officialSnapshotSHA256s,
			&planSnapshotSHA,
			&decisionSHA,
			&createdBy,
			&createdAt,
		); err != nil {
			versionRows.Close()
			return MajorClassResolutionHistoryView{}, err
		}
		index, exists := chainIndex[definitionKey]
		if !exists {
			index = len(result.VersionChains)
			chainIndex[definitionKey] = index
			result.VersionChains = append(
				result.VersionChains,
				MajorClassResolutionVersionChain{
					DefinitionKey:       definitionKey,
					UniversityID:        universityID,
					UniversityName:      universityName,
					ApplicationYear:     applicationYear,
					NormalizedClassName: normalizedClass,
					DefinitionScopeJSON: scopeJSON,
					CurrentVersion:      latestVersion,
					Versions:            []MajorClassResolutionDependencySummary{},
				},
			)
		}
		result.VersionChains[index].Versions = append(
			result.VersionChains[index].Versions,
			MajorClassResolutionDependencySummary{
				ResolutionID:             resolutionID,
				Version:                  version,
				Status:                   status,
				SourceType:               sourceType,
				SourceVersion:            sourceVersion,
				CatalogVersion:           catalogVersion,
				SourceSnapshotID:         sourceSnapshotID,
				SourceExtractionRunID:    sourceExtractionRunID,
				MemberMajorNames:         memberNames,
				EvidenceSHA256:           evidenceSHA,
				InputSHA256:              inputSHA,
				DependencySHA256:         dependencySHA,
				UpstreamDependencySHA256: upstreamSHA,
				PlanRevisionIDs:          planRevisionIDs,
				OfficialSnapshotSHA256s:  officialSnapshotSHA256s,
				PlanSnapshotSHA256:       planSnapshotSHA,
				DecisionSHA256:           decisionSHA,
				CreatedBy:                createdBy,
				CreatedAt:                createdAt,
				Current:                  version == latestVersion,
			},
		)
	}
	if err := versionRows.Err(); err != nil {
		versionRows.Close()
		return MajorClassResolutionHistoryView{}, err
	}
	versionRows.Close()
	return result, nil
}
