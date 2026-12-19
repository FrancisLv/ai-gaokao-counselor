package gateway

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"strings"
	"time"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5"
)

const (
	MajorCategoryDiscoveryStatusQueued        = "QUEUED"
	MajorCategoryDiscoveryStatusRunning       = "RUNNING"
	MajorCategoryDiscoveryStatusRetryWait     = "RETRY_WAIT"
	MajorCategoryDiscoveryStatusSucceeded     = "SUCCEEDED"
	MajorCategoryDiscoveryStatusNeedsMaterial = "NEEDS_MATERIAL"
)

type MajorCategoryDiscoverySourceCandidate struct {
	URL      string `json:"url"`
	Origin   string `json:"origin"`
	Explicit bool   `json:"explicit"`
}

type MajorCategoryDiscoveryAttempt struct {
	Attempt        int      `json:"attempt"`
	URL            string   `json:"url"`
	Origin         string   `json:"origin"`
	Stage          string   `json:"stage"`
	ErrorKind      string   `json:"error_kind"`
	ErrorCode      string   `json:"error_code"`
	ErrorMessage   string   `json:"error_message"`
	HTTPStatus     int      `json:"http_status"`
	MediaType      string   `json:"media_type"`
	ContentSHA256  string   `json:"content_sha256"`
	RedirectChain  []string `json:"redirect_chain"`
	StartedAt      string   `json:"started_at"`
	FinishedAt     string   `json:"finished_at"`
	MatchedClasses []string `json:"matched_classes"`
}

type MajorCategoryDiscoveryJob struct {
	JobID                string                                  `json:"job_id"`
	UniversityID         int64                                   `json:"university_id"`
	UniversityName       string                                  `json:"university_name"`
	UniversityWebsite    string                                  `json:"university_website"`
	ApplicationYear      int                                     `json:"application_year"`
	SourceRevisionID     string                                  `json:"source_revision_id"`
	TriggerClassNames    []string                                `json:"trigger_class_names"`
	Status               string                                  `json:"status"`
	AttemptCount         int                                     `json:"attempt_count"`
	MaxAttempts          int                                     `json:"max_attempts"`
	ProgressStage        string                                  `json:"progress_stage"`
	ProgressDetail       string                                  `json:"progress_detail"`
	SourceCandidates     []MajorCategoryDiscoverySourceCandidate `json:"source_candidates"`
	AttemptHistory       []MajorCategoryDiscoveryAttempt         `json:"attempt_history"`
	LastErrorKind        string                                  `json:"last_error_kind"`
	LastErrorCode        string                                  `json:"last_error_code"`
	ErrorMessage         string                                  `json:"error_message"`
	LastHTTPStatus       int                                     `json:"last_http_status"`
	HTTPMetadata         json.RawMessage                         `json:"http_metadata"`
	ResultJSON           json.RawMessage                         `json:"result_json"`
	NextAttemptAt        *time.Time                              `json:"next_attempt_at"`
	LeaseOwner           string                                  `json:"lease_owner"`
	LeaseEpoch           int                                     `json:"lease_epoch"`
	LeaseExpiresAt       *time.Time                              `json:"lease_expires_at"`
	HeartbeatAt          *time.Time                              `json:"heartbeat_at"`
	DeadlineAt           *time.Time                              `json:"deadline_at"`
	SnapshotID           string                                  `json:"snapshot_id"`
	ExtractionRunID      string                                  `json:"extraction_run_id"`
	ResolutionMode       string                                  `json:"resolution_mode"`
	RequeuedRuleSetCount int                                     `json:"requeued_rule_set_count"`
	ForceRefresh         bool                                    `json:"force_refresh"`
	CreatedBy            string                                  `json:"created_by"`
	UpdatedBy            string                                  `json:"updated_by"`
	CreatedAt            time.Time                               `json:"created_at"`
	UpdatedAt            time.Time                               `json:"updated_at"`
	StartedAt            *time.Time                              `json:"started_at"`
	CompletedAt          *time.Time                              `json:"completed_at"`
}

type MajorCategoryDiscoveryJobFilter struct {
	UniversityQuery string
	ApplicationYear int
	Status          string
	Limit           int
}

type MajorCategoryDiscoveryJobStore interface {
	ListMajorCategoryDiscoveryJobs(
		context.Context,
		string,
		MajorCategoryDiscoveryJobFilter,
	) ([]MajorCategoryDiscoveryJob, error)
	RetryMajorCategoryDiscoveryJob(
		context.Context,
		string,
		string,
		string,
		string,
	) (MajorCategoryDiscoveryJob, error)
}

func (p *PostgresAdmin) ListMajorCategoryDiscoveryJobs(
	ctx context.Context,
	accountID string,
	filter MajorCategoryDiscoveryJobFilter,
) ([]MajorCategoryDiscoveryJob, error) {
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
		SELECT job.job_id::text,
		       job.university_id,
		       university.name,
		       COALESCE(university.website, ''),
		       job.application_year,
		       COALESCE(job.source_revision_id::text, ''),
		       job.trigger_class_names,
		       job.status,
		       job.attempt_count,
		       job.max_attempts,
		       job.progress_stage,
		       job.progress_detail,
		       job.source_candidates::text,
		       job.attempt_history::text,
		       job.last_error_kind,
		       job.last_error_code,
		       job.error_message,
		       COALESCE(job.last_http_status, 0),
		       job.http_metadata::text,
		       job.result_json::text,
		       job.next_attempt_at,
		       job.lease_owner,
		       job.lease_epoch,
		       job.lease_expires_at,
		       job.heartbeat_at,
		       job.deadline_at,
		       COALESCE(job.snapshot_id::text, ''),
		       COALESCE(job.extraction_run_id::text, ''),
		       job.resolution_mode,
		       job.requeued_rule_set_count,
		       job.force_refresh,
		       job.created_by,
		       job.updated_by,
		       job.created_at,
		       job.updated_at,
		       job.started_at,
		       job.completed_at
		FROM major_category_discovery_job job
		JOIN university ON university.id = job.university_id
		WHERE ($1 = '' OR university.name ILIKE '%' || $1 || '%')
		  AND ($2 = 0 OR job.application_year = $2)
		  AND ($3 = '' OR job.status = $3)
		ORDER BY
		    CASE job.status
		        WHEN 'RUNNING' THEN 0
		        WHEN 'QUEUED' THEN 1
		        WHEN 'RETRY_WAIT' THEN 2
		        WHEN 'NEEDS_MATERIAL' THEN 3
		        ELSE 4
		    END,
		    job.updated_at DESC,
		    job.job_id
		LIMIT $4`,
		strings.TrimSpace(filter.UniversityQuery),
		filter.ApplicationYear,
		strings.TrimSpace(filter.Status),
		filter.Limit,
	)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	result := []MajorCategoryDiscoveryJob{}
	for rows.Next() {
		item, err := scanMajorCategoryDiscoveryJob(rows)
		if err != nil {
			return nil, err
		}
		result = append(result, item)
	}
	return result, rows.Err()
}

func scanMajorCategoryDiscoveryJob(
	row pgx.Row,
) (MajorCategoryDiscoveryJob, error) {
	var item MajorCategoryDiscoveryJob
	var sourceRaw, attemptRaw, httpRaw, resultRaw string
	if err := row.Scan(
		&item.JobID,
		&item.UniversityID,
		&item.UniversityName,
		&item.UniversityWebsite,
		&item.ApplicationYear,
		&item.SourceRevisionID,
		&item.TriggerClassNames,
		&item.Status,
		&item.AttemptCount,
		&item.MaxAttempts,
		&item.ProgressStage,
		&item.ProgressDetail,
		&sourceRaw,
		&attemptRaw,
		&item.LastErrorKind,
		&item.LastErrorCode,
		&item.ErrorMessage,
		&item.LastHTTPStatus,
		&httpRaw,
		&resultRaw,
		&item.NextAttemptAt,
		&item.LeaseOwner,
		&item.LeaseEpoch,
		&item.LeaseExpiresAt,
		&item.HeartbeatAt,
		&item.DeadlineAt,
		&item.SnapshotID,
		&item.ExtractionRunID,
		&item.ResolutionMode,
		&item.RequeuedRuleSetCount,
		&item.ForceRefresh,
		&item.CreatedBy,
		&item.UpdatedBy,
		&item.CreatedAt,
		&item.UpdatedAt,
		&item.StartedAt,
		&item.CompletedAt,
	); err != nil {
		return MajorCategoryDiscoveryJob{}, err
	}
	item.SourceCandidates = []MajorCategoryDiscoverySourceCandidate{}
	item.AttemptHistory = []MajorCategoryDiscoveryAttempt{}
	if err := json.Unmarshal(
		[]byte(sourceRaw),
		&item.SourceCandidates,
	); err != nil {
		return MajorCategoryDiscoveryJob{}, err
	}
	if err := json.Unmarshal(
		[]byte(attemptRaw),
		&item.AttemptHistory,
	); err != nil {
		return MajorCategoryDiscoveryJob{}, err
	}
	if !json.Valid([]byte(httpRaw)) {
		httpRaw = "{}"
	}
	if !json.Valid([]byte(resultRaw)) {
		resultRaw = "{}"
	}
	item.HTTPMetadata = json.RawMessage(httpRaw)
	item.ResultJSON = json.RawMessage(resultRaw)
	return item, nil
}

func (p *PostgresAdmin) getMajorCategoryDiscoveryJob(
	ctx context.Context,
	q interface {
		QueryRow(context.Context, string, ...any) pgx.Row
	},
	jobID string,
) (MajorCategoryDiscoveryJob, error) {
	return queryMajorCategoryDiscoveryJob(ctx, q, jobID)
}

func queryMajorCategoryDiscoveryJob(
	ctx context.Context,
	q interface {
		QueryRow(context.Context, string, ...any) pgx.Row
	},
	jobID string,
) (MajorCategoryDiscoveryJob, error) {
	row := q.QueryRow(ctx, `
		SELECT job.job_id::text,
		       job.university_id,
		       university.name,
		       COALESCE(university.website, ''),
		       job.application_year,
		       COALESCE(job.source_revision_id::text, ''),
		       job.trigger_class_names,
		       job.status,
		       job.attempt_count,
		       job.max_attempts,
		       job.progress_stage,
		       job.progress_detail,
		       job.source_candidates::text,
		       job.attempt_history::text,
		       job.last_error_kind,
		       job.last_error_code,
		       job.error_message,
		       COALESCE(job.last_http_status, 0),
		       job.http_metadata::text,
		       job.result_json::text,
		       job.next_attempt_at,
		       job.lease_owner,
		       job.lease_epoch,
		       job.lease_expires_at,
		       job.heartbeat_at,
		       job.deadline_at,
		       COALESCE(job.snapshot_id::text, ''),
		       COALESCE(job.extraction_run_id::text, ''),
		       job.resolution_mode,
		       job.requeued_rule_set_count,
		       job.force_refresh,
		       job.created_by,
		       job.updated_by,
		       job.created_at,
		       job.updated_at,
		       job.started_at,
		       job.completed_at
		FROM major_category_discovery_job job
		JOIN university ON university.id = job.university_id
		WHERE job.job_id = $1::uuid`,
		jobID,
	)
	item, err := scanMajorCategoryDiscoveryJob(row)
	if errors.Is(err, pgx.ErrNoRows) {
		return MajorCategoryDiscoveryJob{}, ErrAdminNotFound
	}
	return item, err
}

func (p *PostgresAdmin) RetryMajorCategoryDiscoveryJob(
	ctx context.Context,
	accountID string,
	jobID string,
	reason string,
	idempotencyKey string,
) (MajorCategoryDiscoveryJob, error) {
	if err := p.RequireRole(ctx, accountID, "DATA_GOVERNANCE"); err != nil {
		return MajorCategoryDiscoveryJob{}, err
	}
	if _, err := uuid.Parse(strings.TrimSpace(jobID)); err != nil {
		return MajorCategoryDiscoveryJob{}, fmt.Errorf(
			"%w: DISCOVERY_JOB_ID_INVALID",
			ErrAdminRevisionInvalid,
		)
	}
	idempotencyKey = strings.TrimSpace(idempotencyKey)
	reason = strings.TrimSpace(reason)
	if idempotencyKey == "" || reason == "" {
		return MajorCategoryDiscoveryJob{}, fmt.Errorf(
			"%w: DISCOVERY_RETRY_FIELDS_REQUIRED",
			ErrAdminRevisionInvalid,
		)
	}
	tx, err := p.pool.Begin(ctx)
	if err != nil {
		return MajorCategoryDiscoveryJob{}, err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	var status string
	err = tx.QueryRow(ctx, `
		SELECT status
		FROM major_category_discovery_job
		WHERE job_id = $1::uuid
		FOR UPDATE`,
		jobID,
	).Scan(&status)
	if errors.Is(err, pgx.ErrNoRows) {
		return MajorCategoryDiscoveryJob{}, ErrAdminNotFound
	}
	if err != nil {
		return MajorCategoryDiscoveryJob{}, err
	}
	var previouslyHandled bool
	if err := tx.QueryRow(ctx, `
		SELECT EXISTS (
		    SELECT 1
		    FROM major_category_discovery_job_event
		    WHERE job_id = $1::uuid
		      AND idempotency_key = $2
		)`,
		jobID,
		idempotencyKey,
	).Scan(&previouslyHandled); err != nil {
		return MajorCategoryDiscoveryJob{}, err
	}
	if previouslyHandled {
		item, err := p.getMajorCategoryDiscoveryJob(ctx, tx, jobID)
		if err != nil {
			return MajorCategoryDiscoveryJob{}, err
		}
		return item, nil
	}
	if status == MajorCategoryDiscoveryStatusRunning {
		return MajorCategoryDiscoveryJob{}, ErrAdminConflict
	}
	if _, err := tx.Exec(ctx, `
		UPDATE major_category_discovery_job
		SET status = 'QUEUED',
		    attempt_count = 0,
		    progress_stage = 'QUEUED',
		    progress_detail = $2,
		    last_error_kind = '',
		    last_error_code = '',
		    error_message = '',
		    last_http_status = NULL,
		    http_metadata = '{}'::jsonb,
		    next_attempt_at = NULL,
		    lease_owner = '',
		    lease_epoch = lease_epoch + 1,
		    lease_expires_at = NULL,
		    heartbeat_at = NULL,
		    deadline_at = NULL,
		    completed_at = NULL,
		    force_refresh = TRUE,
		    updated_by = $3,
		    updated_at = clock_timestamp()
		WHERE job_id = $1::uuid`,
		jobID,
		reason,
		accountID,
	); err != nil {
		return MajorCategoryDiscoveryJob{}, err
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO major_category_discovery_job_event (
		    job_id, action, actor_id, note, idempotency_key
		) VALUES (
		    $1::uuid, 'RETRIED', $2, $3, $4
		)`,
		jobID,
		accountID,
		reason,
		idempotencyKey,
	); err != nil {
		return MajorCategoryDiscoveryJob{}, err
	}
	item, err := p.getMajorCategoryDiscoveryJob(ctx, tx, jobID)
	if err != nil {
		return MajorCategoryDiscoveryJob{}, err
	}
	if err := tx.Commit(ctx); err != nil {
		return MajorCategoryDiscoveryJob{}, err
	}
	return item, nil
}

func completeDiscoveryJobFromManualUpload(
	ctx context.Context,
	tx pgx.Tx,
	jobID string,
	accountID string,
	universityID int64,
	applicationYear int,
	snapshotID string,
	runID string,
	parsed SchoolMajorDirectoryParseResult,
	preRequeuedCount int,
	runReused bool,
) error {
	parsedJobID, err := uuid.Parse(strings.TrimSpace(jobID))
	if err != nil {
		return fmt.Errorf(
			"%w: DISCOVERY_JOB_ID_INVALID",
			ErrAdminRevisionInvalid,
		)
	}
	var jobUniversityID int64
	var jobYear int
	var targetClasses []string
	var status, existingSnapshot, existingRun string
	err = tx.QueryRow(ctx, `
		SELECT university_id, application_year, trigger_class_names,
		       status, COALESCE(snapshot_id::text, ''),
		       COALESCE(extraction_run_id::text, '')
		FROM major_category_discovery_job
		WHERE job_id = $1::uuid
		FOR UPDATE`,
		parsedJobID,
	).Scan(
		&jobUniversityID,
		&jobYear,
		&targetClasses,
		&status,
		&existingSnapshot,
		&existingRun,
	)
	if errors.Is(err, pgx.ErrNoRows) {
		return ErrAdminNotFound
	}
	if err != nil {
		return err
	}
	if jobUniversityID != universityID || jobYear != applicationYear {
		return fmt.Errorf(
			"%w: DISCOVERY_JOB_SCOPE_MISMATCH",
			ErrAdminRevisionInvalid,
		)
	}
	if status == MajorCategoryDiscoveryStatusSucceeded &&
		existingSnapshot == snapshotID &&
		existingRun == runID {
		return nil
	}
	resolvedClasses := schoolMajorDirectoryResolvedClasses(
		parsed,
		targetClasses,
	)
	nextStatus := MajorCategoryDiscoveryStatusNeedsMaterial
	action := "MANUAL_NEEDS_REVIEW"
	progressStage := "NEEDS_MATERIAL"
	progressDetail := "人工上传的官方目录未覆盖目标类别完整成员"
	errorKind := "PARSE"
	errorCode := "MANUAL_UPLOAD_NOT_RESOLVED"
	errorMessage := progressDetail
	requeuedCount := 0
	if len(resolvedClasses) > 0 {
		nextStatus = MajorCategoryDiscoveryStatusSucceeded
		action = "MANUAL_SUCCEEDED"
		progressStage = "COMPLETED"
		progressDetail = "人工上传的官方目录已解析并完成核验"
		errorKind = ""
		errorCode = ""
		errorMessage = ""
		if !runReused && preRequeuedCount > 0 {
			requeuedCount = preRequeuedCount
		} else {
			requeuedCount, err = requeueMajorClassProjectionJobsForClasses(
				ctx,
				tx,
				universityID,
				applicationYear,
				append([]string(nil), targetClasses...),
			)
			if err != nil {
				return err
			}
		}
	}
	resultPayload, err := json.Marshal(map[string]any{
		"resolution_mode":         "MANUAL_UPLOAD",
		"snapshot_id":             snapshotID,
		"extraction_run_id":       runID,
		"resolved_class_names":    resolvedClasses,
		"requeued_rule_set_count": requeuedCount,
	})
	if err != nil {
		return err
	}
	if _, err := tx.Exec(ctx, `
		UPDATE major_category_discovery_job
		SET status = $2,
		    progress_stage = $3,
		    progress_detail = $4,
		    last_error_kind = $5,
		    last_error_code = $6,
		    error_message = $7,
		    snapshot_id = $8::uuid,
		    extraction_run_id = $9::uuid,
		    resolution_mode = 'MANUAL_UPLOAD',
		    requeued_rule_set_count = $10,
		    result_json = $11::jsonb,
		    next_attempt_at = NULL,
		    lease_owner = '',
		    lease_epoch = lease_epoch + 1,
		    lease_expires_at = NULL,
		    heartbeat_at = NULL,
		    deadline_at = NULL,
		    completed_at = clock_timestamp(),
		    force_refresh = FALSE,
		    updated_by = $12,
		    updated_at = clock_timestamp()
		WHERE job_id = $1::uuid`,
		parsedJobID,
		nextStatus,
		progressStage,
		progressDetail,
		errorKind,
		errorCode,
		errorMessage,
		snapshotID,
		runID,
		requeuedCount,
		string(resultPayload),
		accountID,
	); err != nil {
		return err
	}
	_, err = tx.Exec(ctx, `
		INSERT INTO major_category_discovery_job_event (
		    job_id, action, actor_id, note, idempotency_key
		) VALUES (
		    $1::uuid, $2, $3, $4, $5
		)
		ON CONFLICT (job_id, idempotency_key) DO NOTHING`,
		parsedJobID,
		action,
		accountID,
		progressDetail,
		"manual-upload:"+snapshotID+":"+runID,
	)
	return err
}

func schoolMajorDirectoryResolvedClasses(
	parsed SchoolMajorDirectoryParseResult,
	targetClasses []string,
) []string {
	targets := map[string]bool{}
	for _, name := range targetClasses {
		if normalized := canonicalPlanCheckMajorName(name); normalized != "" {
			targets[normalized] = true
		}
	}
	resolved := []string{}
	seen := map[string]bool{}
	for _, candidate := range parsed.Candidates {
		if !candidate.Complete || !targets[candidate.NormalizedClassName] {
			continue
		}
		if seen[candidate.NormalizedClassName] {
			continue
		}
		seen[candidate.NormalizedClassName] = true
		resolved = append(resolved, candidate.NormalizedClassName)
	}
	return resolved
}

func requeueMajorClassProjectionJobsForClasses(
	ctx context.Context,
	tx pgx.Tx,
	universityID int64,
	applicationYear int,
	classNames []string,
) (int, error) {
	normalized := []string{}
	seen := map[string]bool{}
	for _, raw := range classNames {
		name := canonicalPlanCheckMajorName(raw)
		if name == "" || seen[name] {
			continue
		}
		seen[name] = true
		normalized = append(normalized, name)
	}
	if len(normalized) == 0 {
		return 0, nil
	}
	rows, err := tx.Query(ctx, `
		SELECT DISTINCT rule_set.rule_set_id::text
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
		      template.source_major_names && $3::text[]
		      OR template.major_selectors && $3::text[]
		  )
		ORDER BY 1`,
		universityID,
		applicationYear,
		normalized,
	)
	if err != nil {
		return 0, err
	}
	ruleSetIDs := []string{}
	for rows.Next() {
		var id string
		if err := rows.Scan(&id); err != nil {
			rows.Close()
			return 0, err
		}
		ruleSetIDs = append(ruleSetIDs, id)
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		return 0, err
	}
	rows.Close()
	for _, ruleSetID := range ruleSetIDs {
		if _, err := tx.Exec(ctx, `
			INSERT INTO charter_rule_projection_job (rule_set_id)
			VALUES ($1::uuid)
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
			ruleSetID,
		); err != nil {
			return 0, err
		}
	}
	return len(ruleSetIDs), nil
}
