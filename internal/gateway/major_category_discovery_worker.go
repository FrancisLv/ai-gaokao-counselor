package gateway

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net/url"
	"os"
	"path"
	"strings"
	"sync"
	"time"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
)

const (
	defaultDiscoveryLeaseDuration   = 60 * time.Second
	defaultDiscoveryMaxRuntime      = 30 * time.Minute
	defaultDiscoveryRetryDelay      = 30 * time.Second
	defaultDiscoveryHeartbeatPeriod = 20 * time.Second
	defaultDiscoveryMaxFetches      = 12
	defaultDiscoveryMaxDepth        = 2
)

var errDiscoveryLeaseLost = errors.New("DISCOVERY_LEASE_LOST")

type MajorCategoryDiscoveryWorkerOptions struct {
	WorkerID          string
	LeaseDuration     time.Duration
	MaxRuntime        time.Duration
	RetryDelay        time.Duration
	HeartbeatInterval time.Duration
	Fetcher           OfficialDirectoryFetcher
}

type MajorCategoryDiscoveryWorker struct {
	pool       *pgxpool.Pool
	workerID   string
	lease      time.Duration
	maxRuntime time.Duration
	retryDelay time.Duration
	heartbeat  time.Duration
	fetcher    OfficialDirectoryFetcher
}

type MajorCategoryDiscoveryProcessResult struct {
	JobID                string   `json:"job_id"`
	Status               string   `json:"status"`
	SnapshotID           string   `json:"snapshot_id"`
	ExtractionRunID      string   `json:"extraction_run_id"`
	ResolutionMode       string   `json:"resolution_mode"`
	AttemptCount         int      `json:"attempt_count"`
	ResolvedClassNames   []string `json:"resolved_class_names"`
	RequeuedRuleSetCount int      `json:"requeued_rule_set_count"`
	ReusedSnapshot       bool     `json:"reused_snapshot"`
	ErrorMessage         string   `json:"error_message"`
}

type MajorCategoryDiscoveryProcessSummary struct {
	Processed      int                                   `json:"processed"`
	Succeeded      int                                   `json:"succeeded"`
	RetryScheduled int                                   `json:"retry_scheduled"`
	NeedsMaterial  int                                   `json:"needs_material"`
	LeaseLost      int                                   `json:"lease_lost"`
	Results        []MajorCategoryDiscoveryProcessResult `json:"results"`
}

type discoveryWorkSource struct {
	candidate MajorCategoryDiscoverySourceCandidate
	depth     int
}

type discoveryOutcome struct {
	success        *discoverySuccessOutcome
	attempts       []MajorCategoryDiscoveryAttempt
	lastErrorKind  string
	lastErrorCode  string
	errorMessage   string
	lastHTTPStatus int
	httpMetadata   json.RawMessage
}

type discoverySuccessOutcome struct {
	response        OfficialDirectoryFetchResponse
	parsed          SchoolMajorDirectoryParseResult
	resolvedClasses []string
	httpMetadata    json.RawMessage
}

func NewMajorCategoryDiscoveryWorker(
	pool *pgxpool.Pool,
	options MajorCategoryDiscoveryWorkerOptions,
) (*MajorCategoryDiscoveryWorker, error) {
	if pool == nil {
		return nil, fmt.Errorf("major category discovery requires a database pool")
	}
	workerID := strings.TrimSpace(options.WorkerID)
	if workerID == "" {
		workerID = fmt.Sprintf(
			"discovery-worker-%d-%s",
			os.Getpid(),
			uuid.NewString()[:8],
		)
	}
	if options.LeaseDuration <= 0 {
		options.LeaseDuration = defaultDiscoveryLeaseDuration
	}
	if options.MaxRuntime <= 0 {
		options.MaxRuntime = defaultDiscoveryMaxRuntime
	}
	if options.RetryDelay < 0 {
		options.RetryDelay = 0
	}
	if options.RetryDelay == 0 {
		options.RetryDelay = defaultDiscoveryRetryDelay
	}
	if options.HeartbeatInterval <= 0 {
		options.HeartbeatInterval = options.LeaseDuration / 3
		if options.HeartbeatInterval <= 0 {
			options.HeartbeatInterval = defaultDiscoveryHeartbeatPeriod
		}
	}
	if options.Fetcher == nil {
		options.Fetcher = NewOfficialDirectoryHTTPFetcher(nil)
	}
	return &MajorCategoryDiscoveryWorker{
		pool:       pool,
		workerID:   workerID,
		lease:      options.LeaseDuration,
		maxRuntime: options.MaxRuntime,
		retryDelay: options.RetryDelay,
		heartbeat:  options.HeartbeatInterval,
		fetcher:    options.Fetcher,
	}, nil
}

func (w *MajorCategoryDiscoveryWorker) ProcessOnce(
	ctx context.Context,
	limit int,
) (MajorCategoryDiscoveryProcessSummary, error) {
	if limit <= 0 {
		limit = 1
	}
	summary := MajorCategoryDiscoveryProcessSummary{
		Results: []MajorCategoryDiscoveryProcessResult{},
	}
	for index := 0; index < limit; index++ {
		job, ok, err := w.claimJob(ctx)
		if err != nil {
			return summary, err
		}
		if !ok {
			break
		}
		summary.Processed++
		result, err := w.processClaimedJob(ctx, job)
		if err != nil {
			if errors.Is(err, errDiscoveryLeaseLost) {
				summary.LeaseLost++
				result = MajorCategoryDiscoveryProcessResult{
					JobID:        job.JobID,
					Status:       job.Status,
					ErrorMessage: "lease lost before commit",
				}
				summary.Results = append(summary.Results, result)
				continue
			}
			return summary, err
		}
		summary.Results = append(summary.Results, result)
		switch result.Status {
		case MajorCategoryDiscoveryStatusSucceeded:
			summary.Succeeded++
		case MajorCategoryDiscoveryStatusRetryWait:
			summary.RetryScheduled++
		case MajorCategoryDiscoveryStatusNeedsMaterial:
			summary.NeedsMaterial++
		}
	}
	return summary, nil
}

func (w *MajorCategoryDiscoveryWorker) claimJob(
	ctx context.Context,
) (MajorCategoryDiscoveryJob, bool, error) {
	tx, err := w.pool.Begin(ctx)
	if err != nil {
		return MajorCategoryDiscoveryJob{}, false, err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	if _, err := tx.Exec(ctx, `
		UPDATE major_category_discovery_job
		SET status = 'NEEDS_MATERIAL',
		    progress_stage = 'NEEDS_MATERIAL',
		    progress_detail = CASE
		        WHEN deadline_at IS NOT NULL
		         AND deadline_at <= clock_timestamp()
		            THEN '发现任务运行超时'
		        ELSE '发现任务租约重试次数耗尽'
		    END,
		    last_error_kind = 'LEASE',
		    last_error_code = CASE
		        WHEN deadline_at IS NOT NULL
		         AND deadline_at <= clock_timestamp()
		            THEN 'LEASE_DEADLINE_EXCEEDED'
		        ELSE 'LEASE_ATTEMPTS_EXHAUSTED'
		    END,
		    error_message = CASE
		        WHEN deadline_at IS NOT NULL
		         AND deadline_at <= clock_timestamp()
		            THEN '发现任务运行超时，需要人工补充官方目录'
		        ELSE '发现任务多次中断，需要人工补充官方目录'
		    END,
		    completed_at = clock_timestamp(),
		    lease_owner = '',
		    lease_expires_at = NULL,
		    heartbeat_at = NULL,
		    updated_at = clock_timestamp()
		WHERE (
		    status = 'RUNNING'
		    AND lease_expires_at IS NOT NULL
		    AND lease_expires_at < clock_timestamp()
		    AND attempt_count >= max_attempts
		)
		  OR (
		      status IN ('RUNNING', 'RETRY_WAIT')
		      AND deadline_at IS NOT NULL
		      AND deadline_at <= clock_timestamp()
		  )`); err != nil {
		return MajorCategoryDiscoveryJob{}, false, err
	}
	var jobID string
	err = tx.QueryRow(ctx, `
		SELECT job_id::text
		FROM major_category_discovery_job
		WHERE (
		    status = 'QUEUED'
		    OR (
		        status = 'RETRY_WAIT'
		        AND (
		            next_attempt_at IS NULL
		            OR next_attempt_at <= clock_timestamp()
		        )
		    )
		    OR (
		        status = 'RUNNING'
		        AND lease_expires_at IS NOT NULL
		        AND lease_expires_at < clock_timestamp()
		    )
		)
		  AND attempt_count < max_attempts
		  AND (
		      deadline_at IS NULL
		      OR deadline_at > clock_timestamp()
		  )
		ORDER BY
		    CASE WHEN status = 'QUEUED' THEN 0
		         WHEN status = 'RETRY_WAIT' THEN 1
		         ELSE 2 END,
		    created_at
		LIMIT 1
		FOR UPDATE SKIP LOCKED`).Scan(&jobID)
	if errors.Is(err, pgx.ErrNoRows) {
		if err := tx.Commit(ctx); err != nil {
			return MajorCategoryDiscoveryJob{}, false, err
		}
		return MajorCategoryDiscoveryJob{}, false, nil
	}
	if err != nil {
		return MajorCategoryDiscoveryJob{}, false, err
	}
	if _, err := tx.Exec(ctx, `
		UPDATE major_category_discovery_job
		SET status = 'RUNNING',
		    attempt_count = attempt_count + 1,
		    started_at = COALESCE(started_at, clock_timestamp()),
		    progress_stage = CASE
		        WHEN attempt_count = 0 THEN 'CLAIMED'
		        ELSE 'RETRYING'
		    END,
		    progress_detail = '',
		    lease_owner = $2,
		    lease_epoch = lease_epoch + 1,
		    lease_expires_at =
		        clock_timestamp() + ($3 * INTERVAL '1 millisecond'),
		    heartbeat_at = clock_timestamp(),
		    deadline_at = COALESCE(
		        deadline_at,
		        clock_timestamp()
		        + ($4 * INTERVAL '1 millisecond')
		    ),
		    updated_by = $2,
		    updated_at = clock_timestamp()
		WHERE job_id = $1::uuid`,
		jobID,
		w.workerID,
		w.lease.Milliseconds(),
		w.maxRuntime.Milliseconds(),
	); err != nil {
		return MajorCategoryDiscoveryJob{}, false, err
	}
	job, err := w.getJob(ctx, tx, jobID)
	if err != nil {
		return MajorCategoryDiscoveryJob{}, false, err
	}
	if err := tx.Commit(ctx); err != nil {
		return MajorCategoryDiscoveryJob{}, false, err
	}
	return job, true, nil
}

func (w *MajorCategoryDiscoveryWorker) getJob(
	ctx context.Context,
	q interface {
		QueryRow(context.Context, string, ...any) pgx.Row
	},
	jobID string,
) (MajorCategoryDiscoveryJob, error) {
	return queryMajorCategoryDiscoveryJob(ctx, q, jobID)
}

func (w *MajorCategoryDiscoveryWorker) processClaimedJob(
	ctx context.Context,
	job MajorCategoryDiscoveryJob,
) (MajorCategoryDiscoveryProcessResult, error) {
	leaseCtx, cancel := context.WithCancel(ctx)
	defer cancel()
	heartbeatDone := make(chan error, 1)
	var heartbeatOnce sync.Once
	stopHeartbeat := func() {
		heartbeatOnce.Do(func() {
			cancel()
		})
	}
	go func() {
		ticker := time.NewTicker(w.heartbeat)
		defer ticker.Stop()
		for {
			select {
			case <-leaseCtx.Done():
				heartbeatDone <- nil
				return
			case <-ticker.C:
				if err := w.renewLease(leaseCtx, job); err != nil {
					cancel()
					heartbeatDone <- errDiscoveryLeaseLost
					return
				}
			}
		}
	}()

	if !job.ForceRefresh {
		snapshotID, runID, sourceKind, candidates, found, err :=
			w.findSuccessfulSnapshot(leaseCtx, job)
		if err != nil {
			stopHeartbeat()
			<-heartbeatDone
			return MajorCategoryDiscoveryProcessResult{}, err
		}
		if found {
			resolved := schoolMajorDirectoryResolvedClasses(
				SchoolMajorDirectoryParseResult{
					Candidates: candidates,
				},
				job.TriggerClassNames,
			)
			var result MajorCategoryDiscoveryProcessResult
			if len(resolved) > 0 {
				result, err = w.finishReusedSnapshot(
					ctx,
					job,
					snapshotID,
					runID,
					resolved,
				)
			} else {
				result, err = w.finishExistingSnapshotMissingTarget(
					ctx,
					job,
					snapshotID,
					runID,
					sourceKind,
				)
			}
			stopHeartbeat()
			<-heartbeatDone
			return result, err
		}
	}

	outcome, err := w.discover(leaseCtx, job)
	stopHeartbeat()
	heartbeatErr := <-heartbeatDone
	if heartbeatErr != nil {
		return MajorCategoryDiscoveryProcessResult{}, errDiscoveryLeaseLost
	}
	if err != nil {
		if errors.Is(err, context.Canceled) ||
			errors.Is(err, errDiscoveryLeaseLost) {
			return MajorCategoryDiscoveryProcessResult{}, errDiscoveryLeaseLost
		}
		return MajorCategoryDiscoveryProcessResult{}, err
	}
	if outcome.success != nil {
		return w.finishSuccess(ctx, job, outcome)
	}
	return w.finishFailure(ctx, job, outcome)
}

func (w *MajorCategoryDiscoveryWorker) renewLease(
	ctx context.Context,
	job MajorCategoryDiscoveryJob,
) error {
	tag, err := w.pool.Exec(ctx, `
		UPDATE major_category_discovery_job
		SET lease_expires_at =
		        clock_timestamp() + ($4 * INTERVAL '1 millisecond'),
		    heartbeat_at = clock_timestamp(),
		    updated_at = clock_timestamp()
		WHERE job_id = $1::uuid
		  AND status = 'RUNNING'
		  AND lease_owner = $2
		  AND lease_epoch = $3
		  AND (
		      deadline_at IS NULL
		      OR deadline_at > clock_timestamp()
		  )`,
		job.JobID,
		w.workerID,
		job.LeaseEpoch,
		w.lease.Milliseconds(),
	)
	if err != nil {
		return err
	}
	if tag.RowsAffected() != 1 {
		return errDiscoveryLeaseLost
	}
	return nil
}

func (w *MajorCategoryDiscoveryWorker) pushProgress(
	ctx context.Context,
	job MajorCategoryDiscoveryJob,
	stage string,
	detail string,
) error {
	tag, err := w.pool.Exec(ctx, `
		UPDATE major_category_discovery_job
		SET progress_stage = $5,
		    progress_detail = $6,
		    lease_expires_at =
		        clock_timestamp() + ($4 * INTERVAL '1 millisecond'),
		    heartbeat_at = clock_timestamp(),
		    updated_at = clock_timestamp()
		WHERE job_id = $1::uuid
		  AND status = 'RUNNING'
		  AND lease_owner = $2
		  AND lease_epoch = $3`,
		job.JobID,
		w.workerID,
		job.LeaseEpoch,
		w.lease.Milliseconds(),
		stage,
		detail,
	)
	if err != nil {
		return err
	}
	if tag.RowsAffected() != 1 {
		return errDiscoveryLeaseLost
	}
	return nil
}

func (w *MajorCategoryDiscoveryWorker) findSuccessfulSnapshot(
	ctx context.Context,
	job MajorCategoryDiscoveryJob,
) (string, string, string, []SchoolMajorDirectoryCandidate, bool, error) {
	var snapshotID, runID, sourceKind, candidatesRaw string
	err := w.pool.QueryRow(ctx, `
		SELECT snapshot.snapshot_id::text,
		       run.run_id::text,
		       snapshot.source_kind,
		       run.candidates::text
		FROM school_major_directory_snapshot snapshot
		JOIN school_major_directory_extraction_run run
		  ON run.snapshot_id = snapshot.snapshot_id
		WHERE snapshot.university_id = $1
		  AND snapshot.application_year = $2
		  AND run.status IN ('PARSED', 'NEEDS_REVIEW')
		  AND jsonb_array_length(run.candidates) > 0
		ORDER BY snapshot.fetched_at DESC,
		         snapshot.created_at DESC,
		         run.created_at DESC,
		         run.run_id DESC
		LIMIT 1`,
		job.UniversityID,
		job.ApplicationYear,
	).Scan(&snapshotID, &runID, &sourceKind, &candidatesRaw)
	if errors.Is(err, pgx.ErrNoRows) {
		return "", "", "", nil, false, nil
	}
	if err != nil {
		return "", "", "", nil, false, err
	}
	candidates := []SchoolMajorDirectoryCandidate{}
	if err := json.Unmarshal(
		[]byte(candidatesRaw),
		&candidates,
	); err != nil {
		return "", "", "", nil, false, err
	}
	return snapshotID, runID, sourceKind, candidates, true, nil
}

func (w *MajorCategoryDiscoveryWorker) discover(
	ctx context.Context,
	job MajorCategoryDiscoveryJob,
) (discoveryOutcome, error) {
	outcome := discoveryOutcome{
		attempts: append(
			[]MajorCategoryDiscoveryAttempt(nil),
			job.AttemptHistory...,
		),
	}
	queue := make([]discoveryWorkSource, 0, len(job.SourceCandidates))
	seen := map[string]bool{}
	for _, candidate := range job.SourceCandidates {
		normalized := normalizeDiscoveryURL(candidate.URL)
		if normalized == "" || seen[normalized] {
			continue
		}
		seen[normalized] = true
		candidate.URL = normalized
		queue = append(queue, discoveryWorkSource{
			candidate: candidate,
			depth:     0,
		})
	}
	if len(queue) == 0 {
		outcome.lastErrorKind = discoveryErrorSourceInvalid
		outcome.lastErrorCode = "NO_DISCOVERY_SOURCE"
		outcome.errorMessage = "未找到可核验的官方招生目录来源"
		return outcome, nil
	}
	fetches := 0
	for len(queue) > 0 && fetches < defaultDiscoveryMaxFetches {
		current := queue[0]
		queue = queue[1:]
		if err := ctx.Err(); err != nil {
			return outcome, err
		}
		if err := validateSchoolMajorDirectorySource(
			current.candidate.URL,
			job.UniversityWebsite,
		); err != nil {
			outcome.attempts = append(
				outcome.attempts,
				newDiscoveryAttempt(
					job.AttemptCount,
					current.candidate,
					"REJECTED",
					discoveryErrorSourceInvalid,
					strings.TrimSpace(err.Error()),
					"来源不在官方域名白名单内",
					0,
					"",
					"",
					nil,
					time.Time{},
					time.Time{},
				),
			)
			outcome.lastErrorKind = discoveryErrorSourceInvalid
			outcome.lastErrorCode = strings.TrimSpace(err.Error())
			outcome.errorMessage = "来源不在官方域名白名单内"
			continue
		}
		if err := w.pushProgress(
			ctx,
			job,
			"FETCHING",
			"正在抓取 "+current.candidate.URL,
		); err != nil {
			return outcome, err
		}
		startedAt := time.Now().UTC()
		response, fetchErr := w.fetcher.Fetch(
			ctx,
			OfficialDirectoryFetchRequest{
				URL:               current.candidate.URL,
				UniversityWebsite: job.UniversityWebsite,
				UniversityName:    job.UniversityName,
			},
		)
		fetches++
		if fetchErr != nil {
			fetchError := classifyDiscoveryFetchError(fetchErr)
			outcome.attempts = append(
				outcome.attempts,
				newDiscoveryAttempt(
					job.AttemptCount,
					current.candidate,
					"FETCHED",
					fetchError.Kind,
					fetchError.Code,
					fetchError.Message,
					fetchError.HTTPStatus,
					"",
					"",
					nil,
					startedAt,
					time.Now().UTC(),
				),
			)
			outcome.lastErrorKind = fetchError.Kind
			outcome.lastErrorCode = fetchError.Code
			outcome.errorMessage = fetchError.Message
			outcome.lastHTTPStatus = fetchError.HTTPStatus
			continue
		}
		fileName := schoolMajorDirectoryFileName(response.FinalURL)
		if err := w.pushProgress(
			ctx,
			job,
			"PARSING",
			"正在解析 "+response.FinalURL,
		); err != nil {
			return outcome, err
		}
		parsed, parseErr := parseSchoolMajorDirectorySnapshot(
			response.Content,
			fileName,
			response.MediaType,
		)
		if parseErr != nil {
			code := strings.TrimSpace(parseErr.Error())
			outcome.attempts = append(
				outcome.attempts,
				newDiscoveryAttempt(
					job.AttemptCount,
					current.candidate,
					"PARSED",
					discoveryErrorParse,
					code,
					"官方目录内容解析失败",
					response.StatusCode,
					response.MediaType,
					response.ContentSHA256,
					response.RedirectChain,
					startedAt,
					time.Now().UTC(),
				),
			)
			outcome.lastErrorKind = discoveryErrorParse
			outcome.lastErrorCode = code
			outcome.errorMessage = "官方目录内容解析失败"
			outcome.lastHTTPStatus = response.StatusCode
			continue
		}
		resolved := schoolMajorDirectoryResolvedClasses(
			parsed,
			job.TriggerClassNames,
		)
		metadata := buildDiscoveryHTTPMetadata(
			job,
			current.candidate,
			response,
			resolved,
		)
		metadataJSON, _ := json.Marshal(metadata)
		if len(resolved) > 0 {
			outcome.success = &discoverySuccessOutcome{
				response:        response,
				parsed:          parsed,
				resolvedClasses: resolved,
				httpMetadata:    metadataJSON,
			}
			outcome.httpMetadata = metadataJSON
			successAttempt := newDiscoveryAttempt(
				job.AttemptCount,
				current.candidate,
				"PARSED",
				"",
				"",
				"",
				response.StatusCode,
				response.MediaType,
				response.ContentSHA256,
				response.RedirectChain,
				startedAt,
				time.Now().UTC(),
			)
			successAttempt.MatchedClasses = append(
				[]string(nil),
				resolved...,
			)
			outcome.attempts = append(outcome.attempts, successAttempt)
			return outcome, nil
		}
		errorCode := "DIRECTORY_NO_TARGET_CLASS"
		errorMessage := "官方页面未包含目标类别的完整成员"
		if parsed.Status == SchoolMajorDirectoryStatusFailed {
			errorCode = "DIRECTORY_PARSE_FAILED"
			errorMessage = "官方目录解析失败"
		} else if len(parsed.Candidates) == 0 {
			errorCode = "DIRECTORY_NO_MEMBERS"
			errorMessage = "官方页面未识别出类别成员"
		}
		outcome.attempts = append(
			outcome.attempts,
			newDiscoveryAttempt(
				job.AttemptCount,
				current.candidate,
				"PARSED",
				discoveryErrorParse,
				errorCode,
				errorMessage,
				response.StatusCode,
				response.MediaType,
				response.ContentSHA256,
				response.RedirectChain,
				startedAt,
				time.Now().UTC(),
			),
		)
		outcome.lastErrorKind = discoveryErrorParse
		outcome.lastErrorCode = errorCode
		outcome.errorMessage = errorMessage
		outcome.lastHTTPStatus = response.StatusCode
		outcome.httpMetadata = metadataJSON
		if response.MediaType == "text/html" ||
			response.MediaType == "application/xhtml+xml" {
			if current.depth < defaultDiscoveryMaxDepth {
				links := extractOfficialDirectoryLinks(
					response.FinalURL,
					job.UniversityWebsite,
					response.Content,
				)
				for _, link := range links {
					normalized := normalizeDiscoveryURL(link.URL)
					if normalized == "" || seen[normalized] {
						continue
					}
					if len(queue) >= 16 {
						break
					}
					seen[normalized] = true
					link.URL = normalized
					queue = append(queue, discoveryWorkSource{
						candidate: link,
						depth:     current.depth + 1,
					})
				}
			}
		}
	}
	if outcome.lastErrorCode == "" {
		outcome.lastErrorKind = discoveryErrorParse
		outcome.lastErrorCode = "DIRECTORY_NO_TARGET_CLASS"
		outcome.errorMessage = "所有官方候选来源均未提供目标类别完整成员"
	}
	return outcome, nil
}

func classifyDiscoveryFetchError(err error) *OfficialDirectoryFetchError {
	var fetchErr *OfficialDirectoryFetchError
	if errors.As(err, &fetchErr) {
		return fetchErr
	}
	return &OfficialDirectoryFetchError{
		Kind:      discoveryErrorNetwork,
		Code:      "DIRECTORY_FETCH_NETWORK_FAILED",
		Message:   err.Error(),
		Retryable: true,
	}
}

func newDiscoveryAttempt(
	attempt int,
	candidate MajorCategoryDiscoverySourceCandidate,
	stage string,
	errorKind string,
	errorCode string,
	errorMessage string,
	httpStatus int,
	mediaType string,
	contentSHA256 string,
	redirectChain []string,
	times ...time.Time,
) MajorCategoryDiscoveryAttempt {
	startedAt := ""
	finishedAt := ""
	if len(times) > 0 && !times[0].IsZero() {
		startedAt = times[0].Format(time.RFC3339Nano)
	}
	if len(times) > 1 && !times[1].IsZero() {
		finishedAt = times[1].Format(time.RFC3339Nano)
	}
	if redirectChain == nil {
		redirectChain = []string{}
	}
	return MajorCategoryDiscoveryAttempt{
		Attempt:        attempt,
		URL:            candidate.URL,
		Origin:         candidate.Origin,
		Stage:          stage,
		ErrorKind:      errorKind,
		ErrorCode:      errorCode,
		ErrorMessage:   errorMessage,
		HTTPStatus:     httpStatus,
		MediaType:      mediaType,
		ContentSHA256:  contentSHA256,
		RedirectChain:  append([]string(nil), redirectChain...),
		StartedAt:      startedAt,
		FinishedAt:     finishedAt,
		MatchedClasses: []string{},
	}
}

func buildDiscoveryHTTPMetadata(
	job MajorCategoryDiscoveryJob,
	candidate MajorCategoryDiscoverySourceCandidate,
	response OfficialDirectoryFetchResponse,
	resolvedClasses []string,
) map[string]any {
	return map[string]any{
		"job_id":               job.JobID,
		"university_id":        job.UniversityID,
		"application_year":     job.ApplicationYear,
		"source_origin":        candidate.Origin,
		"requested_url":        response.RequestedURL,
		"final_url":            response.FinalURL,
		"status_code":          response.StatusCode,
		"headers":              response.Headers,
		"redirect_chain":       response.RedirectChain,
		"fetched_at":           response.FetchedAt.Format(time.RFC3339Nano),
		"content_sha256":       response.ContentSHA256,
		"content_size":         len(response.Content),
		"media_type":           response.MediaType,
		"trigger_class_names":  job.TriggerClassNames,
		"resolved_class_names": resolvedClasses,
	}
}

func (w *MajorCategoryDiscoveryWorker) finishReusedSnapshot(
	ctx context.Context,
	job MajorCategoryDiscoveryJob,
	snapshotID string,
	runID string,
	resolvedClasses []string,
) (MajorCategoryDiscoveryProcessResult, error) {
	tx, err := w.pool.Begin(ctx)
	if err != nil {
		return MajorCategoryDiscoveryProcessResult{}, err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	if err := w.verifyLease(ctx, tx, job); err != nil {
		return MajorCategoryDiscoveryProcessResult{}, err
	}
	requeuedCount, err := requeueMajorClassProjectionJobsForClasses(
		ctx,
		tx,
		job.UniversityID,
		job.ApplicationYear,
		job.TriggerClassNames,
	)
	if err != nil {
		return MajorCategoryDiscoveryProcessResult{}, err
	}
	resultPayload, _ := json.Marshal(map[string]any{
		"resolution_mode":          "AUTO_DISCOVERY",
		"snapshot_id":              snapshotID,
		"extraction_run_id":        runID,
		"reused_existing_snapshot": true,
		"resolved_class_names":     resolvedClasses,
		"requeued_rule_set_count":  requeuedCount,
	})
	if _, err := tx.Exec(ctx, `
		UPDATE major_category_discovery_job
		SET status = 'SUCCEEDED',
		    progress_stage = 'COMPLETED',
		    progress_detail = '复用已有成功的官方招生目录快照',
		    last_error_kind = '',
		    last_error_code = '',
		    error_message = '',
		    snapshot_id = $5::uuid,
		    extraction_run_id = $6::uuid,
		    resolution_mode = 'AUTO_DISCOVERY',
		    requeued_rule_set_count = $7,
		    result_json = $8::jsonb,
		    next_attempt_at = NULL,
		    lease_owner = '',
		    lease_expires_at = NULL,
		    heartbeat_at = NULL,
		    deadline_at = NULL,
		    completed_at = clock_timestamp(),
		    updated_by = $4,
		    updated_at = clock_timestamp()
		WHERE job_id = $1::uuid
		  AND status = 'RUNNING'
		  AND lease_owner = $2
		  AND lease_epoch = $3`,
		job.JobID,
		w.workerID,
		job.LeaseEpoch,
		w.workerID,
		snapshotID,
		runID,
		requeuedCount,
		string(resultPayload),
	); err != nil {
		return MajorCategoryDiscoveryProcessResult{}, err
	}
	if err := insertDiscoveryJobEvent(
		ctx,
		tx,
		job.JobID,
		"AUTO_SUCCEEDED",
		w.workerID,
		"复用已有成功的官方招生目录快照",
		fmt.Sprintf("auto-success:%s:%d", job.JobID, job.LeaseEpoch),
	); err != nil {
		return MajorCategoryDiscoveryProcessResult{}, err
	}
	if err := tx.Commit(ctx); err != nil {
		return MajorCategoryDiscoveryProcessResult{}, err
	}
	return MajorCategoryDiscoveryProcessResult{
		JobID:                job.JobID,
		Status:               MajorCategoryDiscoveryStatusSucceeded,
		SnapshotID:           snapshotID,
		ExtractionRunID:      runID,
		ResolutionMode:       "AUTO_DISCOVERY",
		AttemptCount:         job.AttemptCount,
		ResolvedClassNames:   resolvedClasses,
		RequeuedRuleSetCount: requeuedCount,
		ReusedSnapshot:       true,
	}, nil
}

func (w *MajorCategoryDiscoveryWorker) finishExistingSnapshotMissingTarget(
	ctx context.Context,
	job MajorCategoryDiscoveryJob,
	snapshotID string,
	runID string,
	sourceKind string,
) (MajorCategoryDiscoveryProcessResult, error) {
	tx, err := w.pool.Begin(ctx)
	if err != nil {
		return MajorCategoryDiscoveryProcessResult{}, err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	if err := w.verifyLease(ctx, tx, job); err != nil {
		return MajorCategoryDiscoveryProcessResult{}, err
	}
	resolutionMode := "AUTO_DISCOVERY"
	if sourceKind == "MANUAL_UPLOAD" {
		resolutionMode = "MANUAL_UPLOAD"
	}
	detail := "已有成功官方目录快照未覆盖目标类别，需人工补充官方材料"
	resultPayload, _ := json.Marshal(map[string]any{
		"resolution_mode":          resolutionMode,
		"snapshot_id":              snapshotID,
		"extraction_run_id":        runID,
		"reused_existing_snapshot": true,
		"missing_target_classes":   job.TriggerClassNames,
		"reason":                   "EXISTING_SNAPSHOT_MISSING_TARGET_CLASSES",
	})
	if _, err := tx.Exec(ctx, `
		UPDATE major_category_discovery_job
		SET status = 'NEEDS_MATERIAL',
		    progress_stage = 'NEEDS_MATERIAL',
		    progress_detail = $5,
		    last_error_kind = 'PARSE',
		    last_error_code = 'EXISTING_SNAPSHOT_MISSING_TARGET_CLASSES',
		    error_message = $5,
		    snapshot_id = $6::uuid,
		    extraction_run_id = $7::uuid,
		    resolution_mode = $8,
		    result_json = $9::jsonb,
		    next_attempt_at = NULL,
		    lease_owner = '',
		    lease_expires_at = NULL,
		    heartbeat_at = NULL,
		    deadline_at = NULL,
		    completed_at = clock_timestamp(),
		    updated_by = $4,
		    updated_at = clock_timestamp()
		WHERE job_id = $1::uuid
		  AND status = 'RUNNING'
		  AND lease_owner = $2
		  AND lease_epoch = $3`,
		job.JobID,
		w.workerID,
		job.LeaseEpoch,
		w.workerID,
		detail,
		snapshotID,
		runID,
		resolutionMode,
		string(resultPayload),
	); err != nil {
		return MajorCategoryDiscoveryProcessResult{}, err
	}
	if err := insertDiscoveryJobEvent(
		ctx,
		tx,
		job.JobID,
		"AUTO_NEEDS_MATERIAL",
		w.workerID,
		detail,
		fmt.Sprintf(
			"existing-snapshot-missing:%s:%d",
			job.JobID,
			job.LeaseEpoch,
		),
	); err != nil {
		return MajorCategoryDiscoveryProcessResult{}, err
	}
	if err := tx.Commit(ctx); err != nil {
		return MajorCategoryDiscoveryProcessResult{}, err
	}
	return MajorCategoryDiscoveryProcessResult{
		JobID:           job.JobID,
		Status:          MajorCategoryDiscoveryStatusNeedsMaterial,
		SnapshotID:      snapshotID,
		ExtractionRunID: runID,
		ResolutionMode:  resolutionMode,
		AttemptCount:    job.AttemptCount,
		ReusedSnapshot:  true,
		ErrorMessage:    detail,
	}, nil
}

func (w *MajorCategoryDiscoveryWorker) finishSuccess(
	ctx context.Context,
	job MajorCategoryDiscoveryJob,
	outcome discoveryOutcome,
) (MajorCategoryDiscoveryProcessResult, error) {
	success := outcome.success
	tx, err := w.pool.Begin(ctx)
	if err != nil {
		return MajorCategoryDiscoveryProcessResult{}, err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	if err := w.verifyLease(ctx, tx, job); err != nil {
		return MajorCategoryDiscoveryProcessResult{}, err
	}
	fileName := schoolMajorDirectoryFileName(success.response.FinalURL)
	stored, err := persistSchoolMajorDirectorySnapshot(
		ctx,
		tx,
		schoolMajorDirectoryPersistInput{
			UniversityID:     job.UniversityID,
			ApplicationYear:  job.ApplicationYear,
			FileName:         fileName,
			MediaType:        success.response.MediaType,
			Content:          success.response.Content,
			SourceURL:        success.response.FinalURL,
			SourceVersion:    "auto-" + success.response.ContentSHA256[:16],
			FetchedAt:        success.response.FetchedAt,
			Parsed:           success.parsed,
			SourceKind:       "AUTO_DISCOVERY",
			HTTPMetadata:     success.httpMetadata,
			CreatedBy:        w.workerID,
			ChangeClassNames: job.TriggerClassNames,
		},
	)
	if err != nil {
		return MajorCategoryDiscoveryProcessResult{}, err
	}
	requeuedCount := stored.RequeuedRuleSetCount
	if requeuedCount == 0 {
		requeuedCount, err = requeueMajorClassProjectionJobsForClasses(
			ctx,
			tx,
			job.UniversityID,
			job.ApplicationYear,
			job.TriggerClassNames,
		)
		if err != nil {
			return MajorCategoryDiscoveryProcessResult{}, err
		}
	}
	resultPayload, _ := json.Marshal(map[string]any{
		"resolution_mode":         "AUTO_DISCOVERY",
		"snapshot_id":             stored.SnapshotID,
		"extraction_run_id":       stored.RunID,
		"snapshot_reused":         stored.SnapshotReused,
		"run_reused":              stored.RunReused,
		"resolved_class_names":    success.resolvedClasses,
		"requeued_rule_set_count": requeuedCount,
		"source_url":              success.response.FinalURL,
		"http_status":             success.response.StatusCode,
	})
	attemptHistoryJSON, _ := json.Marshal(outcome.attempts)
	if _, err := tx.Exec(ctx, `
		UPDATE major_category_discovery_job
		SET status = 'SUCCEEDED',
		    progress_stage = 'COMPLETED',
		    progress_detail = '官方招生目录已保存并解析，已重新排队受影响投影',
		    attempt_history = $5::jsonb,
		    last_error_kind = '',
		    last_error_code = '',
		    error_message = '',
		    last_http_status = $6,
		    http_metadata = $7::jsonb,
		    result_json = $8::jsonb,
		    snapshot_id = $9::uuid,
		    extraction_run_id = $10::uuid,
		    resolution_mode = 'AUTO_DISCOVERY',
		    requeued_rule_set_count = $11,
		    next_attempt_at = NULL,
		    lease_owner = '',
		    lease_expires_at = NULL,
		    heartbeat_at = NULL,
		    deadline_at = NULL,
		    completed_at = clock_timestamp(),
		    force_refresh = FALSE,
		    updated_by = $4,
		    updated_at = clock_timestamp()
		WHERE job_id = $1::uuid
		  AND status = 'RUNNING'
		  AND lease_owner = $2
		  AND lease_epoch = $3`,
		job.JobID,
		w.workerID,
		job.LeaseEpoch,
		w.workerID,
		string(attemptHistoryJSON),
		success.response.StatusCode,
		string(success.httpMetadata),
		string(resultPayload),
		stored.SnapshotID,
		stored.RunID,
		requeuedCount,
	); err != nil {
		return MajorCategoryDiscoveryProcessResult{}, err
	}
	if err := insertDiscoveryJobEvent(
		ctx,
		tx,
		job.JobID,
		"AUTO_SUCCEEDED",
		w.workerID,
		"自动发现并保存官方招生目录快照",
		fmt.Sprintf("auto-success:%s:%d", job.JobID, job.LeaseEpoch),
	); err != nil {
		return MajorCategoryDiscoveryProcessResult{}, err
	}
	if err := tx.Commit(ctx); err != nil {
		return MajorCategoryDiscoveryProcessResult{}, err
	}
	return MajorCategoryDiscoveryProcessResult{
		JobID:                job.JobID,
		Status:               MajorCategoryDiscoveryStatusSucceeded,
		SnapshotID:           stored.SnapshotID,
		ExtractionRunID:      stored.RunID,
		ResolutionMode:       "AUTO_DISCOVERY",
		AttemptCount:         job.AttemptCount,
		ResolvedClassNames:   success.resolvedClasses,
		RequeuedRuleSetCount: requeuedCount,
		ReusedSnapshot:       stored.SnapshotReused,
	}, nil
}

func (w *MajorCategoryDiscoveryWorker) finishFailure(
	ctx context.Context,
	job MajorCategoryDiscoveryJob,
	outcome discoveryOutcome,
) (MajorCategoryDiscoveryProcessResult, error) {
	tx, err := w.pool.Begin(ctx)
	if err != nil {
		return MajorCategoryDiscoveryProcessResult{}, err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	if err := w.verifyLease(ctx, tx, job); err != nil {
		return MajorCategoryDiscoveryProcessResult{}, err
	}
	historyJSON, _ := json.Marshal(outcome.attempts)
	httpMetadata := outcome.httpMetadata
	if len(httpMetadata) == 0 {
		httpMetadata = json.RawMessage(`{}`)
	}
	needsMaterial := job.AttemptCount >= job.MaxAttempts
	nextStatus := MajorCategoryDiscoveryStatusRetryWait
	stage := "WAITING_RETRY"
	detail := "官方目录发现失败，已安排重试"
	action := "AUTO_RETRY_WAIT"
	if needsMaterial {
		nextStatus = MajorCategoryDiscoveryStatusNeedsMaterial
		stage = "NEEDS_MATERIAL"
		detail = "自动发现连续失败，需要人工上传官方目录"
		action = "AUTO_NEEDS_MATERIAL"
	}
	if _, err := tx.Exec(ctx, `
		UPDATE major_category_discovery_job
		SET status = $2,
		    progress_stage = $3,
		    progress_detail = $4,
		    attempt_history = $5::jsonb,
		    last_error_kind = $6,
		    last_error_code = $7,
		    error_message = $8,
		    last_http_status = NULLIF($9, 0),
		    http_metadata = $10::jsonb,
		    next_attempt_at = CASE
		        WHEN $2 = 'RETRY_WAIT'
		            THEN clock_timestamp()
		                 + ($11 * INTERVAL '1 millisecond')
		        ELSE NULL
		    END,
		    lease_owner = '',
		    lease_expires_at = NULL,
		    heartbeat_at = NULL,
		    completed_at = CASE
		        WHEN $2 = 'NEEDS_MATERIAL'
		            THEN clock_timestamp()
		        ELSE NULL
		    END,
		    updated_by = $12,
		    updated_at = clock_timestamp()
		WHERE job_id = $1::uuid
		  AND status = 'RUNNING'
		  AND lease_owner = $13
		  AND lease_epoch = $14`,
		job.JobID,
		nextStatus,
		stage,
		detail,
		string(historyJSON),
		outcome.lastErrorKind,
		outcome.lastErrorCode,
		outcome.errorMessage,
		outcome.lastHTTPStatus,
		string(httpMetadata),
		w.retryDelay.Milliseconds(),
		w.workerID,
		w.workerID,
		job.LeaseEpoch,
	); err != nil {
		return MajorCategoryDiscoveryProcessResult{}, err
	}
	if err := insertDiscoveryJobEvent(
		ctx,
		tx,
		job.JobID,
		action,
		w.workerID,
		detail,
		fmt.Sprintf(
			"auto-%s:%s:%d",
			strings.ToLower(nextStatus),
			job.JobID,
			job.LeaseEpoch,
		),
	); err != nil {
		return MajorCategoryDiscoveryProcessResult{}, err
	}
	if err := tx.Commit(ctx); err != nil {
		return MajorCategoryDiscoveryProcessResult{}, err
	}
	return MajorCategoryDiscoveryProcessResult{
		JobID:        job.JobID,
		Status:       nextStatus,
		AttemptCount: job.AttemptCount,
		ErrorMessage: outcome.errorMessage,
	}, nil
}

func (w *MajorCategoryDiscoveryWorker) verifyLease(
	ctx context.Context,
	tx pgx.Tx,
	job MajorCategoryDiscoveryJob,
) error {
	var jobID string
	err := tx.QueryRow(ctx, `
		SELECT job_id::text
		FROM major_category_discovery_job
		WHERE job_id = $1::uuid
		  AND status = 'RUNNING'
		  AND lease_owner = $2
		  AND lease_epoch = $3
		  AND (
		      deadline_at IS NULL
		      OR deadline_at > clock_timestamp()
		  )
		FOR UPDATE`,
		job.JobID,
		w.workerID,
		job.LeaseEpoch,
	).Scan(&jobID)
	if errors.Is(err, pgx.ErrNoRows) {
		return errDiscoveryLeaseLost
	}
	if err != nil {
		return err
	}
	return nil
}

func insertDiscoveryJobEvent(
	ctx context.Context,
	tx pgx.Tx,
	jobID string,
	action string,
	actorID string,
	note string,
	idempotencyKey string,
) error {
	_, err := tx.Exec(ctx, `
		INSERT INTO major_category_discovery_job_event (
		    job_id, action, actor_id, note, idempotency_key
		) VALUES (
		    $1::uuid, $2, $3, $4, $5
		)
		ON CONFLICT (job_id, idempotency_key) DO NOTHING`,
		jobID,
		action,
		actorID,
		note,
		idempotencyKey,
	)
	return err
}

func normalizeDiscoveryURL(raw string) string {
	parsed, err := url.Parse(strings.TrimSpace(raw))
	if err != nil || parsed.Hostname() == "" {
		return ""
	}
	parsed.Fragment = ""
	return parsed.String()
}

func schoolMajorDirectoryFileName(rawURL string) string {
	parsed, err := url.Parse(rawURL)
	if err == nil {
		name := strings.TrimSpace(path.Base(parsed.Path))
		if name != "" && name != "." && name != "/" {
			return name
		}
	}
	return "discovered-major-directory"
}
