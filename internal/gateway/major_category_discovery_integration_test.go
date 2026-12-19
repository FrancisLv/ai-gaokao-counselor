//go:build integration

package gateway

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"os"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5/pgxpool"
)

type scriptedDirectoryFetcher struct {
	mu      sync.Mutex
	calls   []string
	handler func(
		context.Context,
		OfficialDirectoryFetchRequest,
	) (OfficialDirectoryFetchResponse, error)
}

func (f *scriptedDirectoryFetcher) Fetch(
	ctx context.Context,
	request OfficialDirectoryFetchRequest,
) (OfficialDirectoryFetchResponse, error) {
	f.mu.Lock()
	f.calls = append(f.calls, request.URL)
	f.mu.Unlock()
	return f.handler(ctx, request)
}

func (f *scriptedDirectoryFetcher) callCount() int {
	f.mu.Lock()
	defer f.mu.Unlock()
	return len(f.calls)
}

func clearDiscoveryTestJobs(t *testing.T, pool *pgxpool.Pool) {
	t.Helper()
	if _, err := pool.Exec(
		context.Background(),
		"DELETE FROM major_category_discovery_job",
	); err != nil {
		t.Fatal(err)
	}
}

func discoveryTestFetchResponse(
	request OfficialDirectoryFetchRequest,
	body string,
) OfficialDirectoryFetchResponse {
	content := []byte(body)
	sum := sha256.Sum256(content)
	return OfficialDirectoryFetchResponse{
		RequestedURL:  request.URL,
		FinalURL:      request.URL,
		StatusCode:    200,
		Headers:       map[string]string{"content-type": "text/html"},
		MediaType:     "text/html",
		Content:       content,
		ContentSHA256: hex.EncodeToString(sum[:]),
		FetchedAt:     time.Now().UTC(),
		RedirectChain: []string{request.URL},
	}
}

func discoveryTestDirectoryHTML() string {
	return `<!doctype html><html><body><main><table>
		<thead><tr><th>专业类</th><th>包含专业</th></tr></thead>
		<tbody>
			<tr><td>材料类</td><td>材料科学与工程、材料物理</td></tr>
		</tbody>
	</table></main></body></html>`
}

func insertDiscoveryTestUniversity(
	t *testing.T,
	pool *pgxpool.Pool,
) (int64, string) {
	t.Helper()
	code := "discovery-" + uuid.NewString()[:8]
	website := "https://www." + code + ".edu.cn/"
	var id int64
	if err := pool.QueryRow(context.Background(), `
		INSERT INTO university (school_id, name, province, website)
		VALUES ($1, $2, '北京', $3)
		RETURNING id`,
		code,
		"目录发现测试大学-"+code,
		website,
	).Scan(&id); err != nil {
		t.Fatal(err)
	}
	return id, website
}

func insertDiscoveryTestRuleSet(
	t *testing.T,
	pool *pgxpool.Pool,
	universityID int64,
	className string,
) string {
	t.Helper()
	ctx := context.Background()
	batchID := uuid.NewString()
	if _, err := pool.Exec(ctx, `
		INSERT INTO rule_extraction_batch (
			batch_id, source_snapshot_sha256, status,
			prompt_template_key, prompt_template_version,
			response_schema_key, response_schema_version,
			model_id, created_by, extraction_contract_version
		) VALUES (
			$1::uuid, $2, 'REVIEW_READY',
			'discovery-test', 'v1', 'discovery-test', 'v1',
			'discovery-test', 'discovery-test',
			'SOURCE_UNIT_COVERAGE_V1'
		)`,
		batchID,
		strings.Repeat("a", 64),
	); err != nil {
		t.Fatal(err)
	}
	templateID := "rule_template_" +
		strings.ReplaceAll(uuid.NewString(), "-", "")[:24]
	if _, err := pool.Exec(ctx, `
		INSERT INTO rule_template (
			template_id, university_id, application_year,
			source_chunk_id, source_sha256, rule_key, rule_type,
			expression, required_profile_fields, reason_code,
			major_selectors, source_major_names, created_by
		) VALUES (
			$1, $2, 2025, 'chunk', $3, 'discovery-test',
			'OTHER_HARD', '{}'::jsonb, '[]'::jsonb, 'TEST',
			ARRAY[$4], ARRAY[$4], 'discovery-test'
		)`,
		templateID,
		universityID,
		strings.Repeat("b", 64),
		className,
	); err != nil {
		t.Fatal(err)
	}
	var candidateID string
	if err := pool.QueryRow(ctx, `
		INSERT INTO rule_extraction_candidate (
			batch_id, doc_id, chunk_id, source_text,
			source_sha256, clause_classification,
			rule_template_id
		) VALUES (
			$1::uuid, 'doc-1', 'chunk-1', '招生专业目录',
			$2, 'HARD_REQUIREMENT', $3
		)
		RETURNING candidate_id::text`,
		batchID,
		strings.Repeat("c", 64),
		templateID,
	).Scan(&candidateID); err != nil {
		t.Fatal(err)
	}
	ruleSetID := uuid.NewString()
	if _, err := pool.Exec(ctx, `
		INSERT INTO charter_rule_set (
			rule_set_id, batch_id, doc_id, revision, status,
			selected_provinces, rule_count, rules_sha256,
			source_snapshot_sha256, approved_by
		) VALUES (
			$1::uuid, $2::uuid, 'doc-1', 1, 'REVIEW_READY',
			ARRAY['湖南'], 1, $3, $4, 'discovery-test'
		)`,
		ruleSetID,
		batchID,
		strings.Repeat("d", 64),
		strings.Repeat("a", 64),
	); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, `
		INSERT INTO charter_rule_set_candidate (
			rule_set_id, candidate_id
		) VALUES ($1::uuid, $2::uuid)`,
		ruleSetID,
		candidateID,
	); err != nil {
		t.Fatal(err)
	}
	return ruleSetID
}

func insertDiscoveryTestJob(
	t *testing.T,
	pool *pgxpool.Pool,
	universityID int64,
	classNames []string,
	sourceCandidates string,
	maxAttempts int,
) string {
	t.Helper()
	var jobID string
	if err := pool.QueryRow(context.Background(), `
		INSERT INTO major_category_discovery_job (
			university_id, application_year, trigger_class_names,
			source_candidates, max_attempts, created_by, updated_by
		) VALUES (
			$1, 2025, $2, $3::jsonb, $4, 'test-discovery', 'test'
		)
		RETURNING job_id::text`,
		universityID,
		classNames,
		sourceCandidates,
		maxAttempts,
	).Scan(&jobID); err != nil {
		t.Fatal(err)
	}
	return jobID
}

func TestMajorCategoryDiscoveryWorkerSavesSnapshotAndRequeuesProjection(
	t *testing.T,
) {
	dsn := strings.TrimSpace(os.Getenv("GATEWAY_TEST_DSN"))
	if dsn == "" {
		t.Skip("GATEWAY_TEST_DSN 未设置")
	}
	ctx := context.Background()
	pool, err := pgxpool.New(ctx, dsn)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(pool.Close)
	clearDiscoveryTestJobs(t, pool)
	universityID, website := insertDiscoveryTestUniversity(t, pool)
	ruleSetID := insertDiscoveryTestRuleSet(t, pool, universityID, "材料类")
	sourceURL := strings.Replace(
		website,
		"https://www.",
		"https://admissions.",
		1,
	) + "2025/major-directory.html"
	jobID := insertDiscoveryTestJob(
		t,
		pool,
		universityID,
		[]string{"材料类"},
		`[
			{"url":"https://www.gaokao.com/fake-directory","origin":"CHARTER_LINK","explicit":true},
			{"url":"`+sourceURL+`","origin":"CHARTER_LINK","explicit":true}
		]`,
		3,
	)
	fetcher := &scriptedDirectoryFetcher{
		handler: func(
			_ context.Context,
			request OfficialDirectoryFetchRequest,
		) (OfficialDirectoryFetchResponse, error) {
			return discoveryTestFetchResponse(
				request,
				discoveryTestDirectoryHTML(),
			), nil
		},
	}
	worker, err := NewMajorCategoryDiscoveryWorker(
		pool,
		MajorCategoryDiscoveryWorkerOptions{
			WorkerID:          "discovery-test-worker",
			LeaseDuration:     2 * time.Second,
			HeartbeatInterval: 20 * time.Millisecond,
			RetryDelay:        10 * time.Millisecond,
			Fetcher:           fetcher,
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	summary, err := worker.ProcessOnce(ctx, 1)
	if err != nil {
		t.Fatal(err)
	}
	if summary.Processed != 1 || summary.Succeeded != 1 ||
		fetcher.callCount() != 1 {
		t.Fatalf("summary = %#v fetcher calls = %d", summary, fetcher.callCount())
	}
	job, err := worker.getJob(ctx, pool, jobID)
	if err != nil {
		t.Fatal(err)
	}
	if job.Status != MajorCategoryDiscoveryStatusSucceeded ||
		job.AttemptCount != 1 ||
		job.SnapshotID == "" ||
		job.ExtractionRunID == "" ||
		job.ResolutionMode != "AUTO_DISCOVERY" ||
		job.RequeuedRuleSetCount != 1 ||
		job.ErrorMessage != "" {
		t.Fatalf("job = %#v", job)
	}
	var sourceKind, sourceURLSaved, httpMetadata string
	var parsedText string
	if err := pool.QueryRow(ctx, `
		SELECT source_kind, source_url, http_metadata::text, parsed_text
		FROM school_major_directory_snapshot
		WHERE snapshot_id = $1::uuid`,
		job.SnapshotID,
	).Scan(
		&sourceKind,
		&sourceURLSaved,
		&httpMetadata,
		&parsedText,
	); err != nil {
		t.Fatal(err)
	}
	if sourceKind != "AUTO_DISCOVERY" ||
		sourceURLSaved != sourceURL ||
		!strings.Contains(httpMetadata, `"status_code": 200`) ||
		!strings.Contains(parsedText, "材料类") {
		t.Fatalf(
			"snapshot kind=%s url=%s metadata=%s parsed=%s",
			sourceKind,
			sourceURLSaved,
			httpMetadata,
			parsedText,
		)
	}
	var projectionStatus string
	if err := pool.QueryRow(ctx, `
		SELECT status
		FROM charter_rule_projection_job
		WHERE rule_set_id = $1::uuid`,
		ruleSetID,
	).Scan(&projectionStatus); err != nil {
		t.Fatal(err)
	}
	if projectionStatus != "QUEUED" {
		t.Fatalf("projection status = %s", projectionStatus)
	}
	if len(job.AttemptHistory) < 2 ||
		job.AttemptHistory[0].ErrorCode != "DIRECTORY_SOURCE_NOT_OFFICIAL" {
		t.Fatalf("attempt history = %#v", job.AttemptHistory)
	}
	reused, err := worker.ProcessOnce(ctx, 1)
	if err != nil {
		t.Fatal(err)
	}
	if reused.Processed != 0 || fetcher.callCount() != 1 {
		t.Fatalf("job was fetched again: %#v", reused)
	}
}

func TestMajorCategoryDiscoveryRetriesThenManualUploadCompletes(
	t *testing.T,
) {
	dsn := strings.TrimSpace(os.Getenv("GATEWAY_TEST_DSN"))
	if dsn == "" {
		t.Skip("GATEWAY_TEST_DSN 未设置")
	}
	ctx := context.Background()
	pool, err := pgxpool.New(ctx, dsn)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(pool.Close)
	clearDiscoveryTestJobs(t, pool)
	universityID, website := insertDiscoveryTestUniversity(t, pool)
	ruleSetID := insertDiscoveryTestRuleSet(t, pool, universityID, "材料类")
	sourceURL := strings.Replace(
		website,
		"https://www.",
		"https://admissions.",
		1,
	) + "directory.html"
	jobID := insertDiscoveryTestJob(
		t,
		pool,
		universityID,
		[]string{"材料类"},
		`[{"url":"`+sourceURL+
			`","origin":"CHARTER_LINK","explicit":true}]`,
		2,
	)
	fetchAttempt := 0
	fetcher := &scriptedDirectoryFetcher{
		handler: func(
			_ context.Context,
			request OfficialDirectoryFetchRequest,
		) (OfficialDirectoryFetchResponse, error) {
			fetchAttempt++
			if fetchAttempt == 1 {
				return discoveryTestFetchResponse(
					request,
					"<html><body>页面没有招生专业目录成员</body></html>",
				), nil
			}
			return OfficialDirectoryFetchResponse{},
				&OfficialDirectoryFetchError{
					Kind:      discoveryErrorNetwork,
					Code:      "DIRECTORY_FETCH_NETWORK_FAILED",
					Message:   "simulated timeout",
					Retryable: true,
				}
		},
	}
	worker, err := NewMajorCategoryDiscoveryWorker(
		pool,
		MajorCategoryDiscoveryWorkerOptions{
			WorkerID:      "discovery-retry-worker",
			LeaseDuration: 2 * time.Second,
			RetryDelay:    10 * time.Millisecond,
			Fetcher:       fetcher,
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	first, err := worker.ProcessOnce(ctx, 1)
	if err != nil {
		t.Fatal(err)
	}
	if first.RetryScheduled != 1 {
		t.Fatalf("first = %#v", first)
	}
	firstJob, err := worker.getJob(ctx, pool, jobID)
	if err != nil {
		t.Fatal(err)
	}
	if firstJob.LastErrorKind != discoveryErrorParse ||
		len(firstJob.AttemptHistory) != 1 ||
		firstJob.AttemptHistory[0].ErrorKind != discoveryErrorParse {
		t.Fatalf("first job = %#v", firstJob)
	}
	if _, err := pool.Exec(ctx, `
		UPDATE major_category_discovery_job
		SET next_attempt_at = clock_timestamp() - interval '1 second'
		WHERE job_id = $1::uuid`,
		jobID,
	); err != nil {
		t.Fatal(err)
	}
	second, err := worker.ProcessOnce(ctx, 1)
	if err != nil {
		t.Fatal(err)
	}
	if second.NeedsMaterial != 1 {
		t.Fatalf("second = %#v", second)
	}
	job, err := worker.getJob(ctx, pool, jobID)
	if err != nil {
		t.Fatal(err)
	}
	if job.Status != MajorCategoryDiscoveryStatusNeedsMaterial ||
		job.AttemptCount != 2 ||
		job.ErrorMessage == "" ||
		job.CompletedAt == nil ||
		len(job.AttemptHistory) != 2 ||
		job.AttemptHistory[0].ErrorKind != discoveryErrorParse ||
		job.AttemptHistory[1].ErrorKind != discoveryErrorNetwork ||
		job.LastErrorKind != discoveryErrorNetwork {
		t.Fatalf("job = %#v", job)
	}

	accountID := insertIntegrationEmployee(
		t,
		pool,
		"DiscoveryGovernor",
		"DATA_GOVERNANCE",
	)
	admin, err := NewPostgresAdmin(pool)
	if err != nil {
		t.Fatal(err)
	}
	retried, err := admin.RetryMajorCategoryDiscoveryJob(
		ctx,
		accountID,
		jobID,
		"重新发现",
		"discovery-retry-1",
	)
	if err != nil {
		t.Fatal(err)
	}
	if retried.Status != MajorCategoryDiscoveryStatusQueued ||
		retried.AttemptCount != 0 ||
		!retried.ForceRefresh ||
		retried.ErrorMessage != "" {
		t.Fatalf("retried = %#v", retried)
	}
	repeated, err := admin.RetryMajorCategoryDiscoveryJob(
		ctx,
		accountID,
		jobID,
		"重新发现",
		"discovery-retry-1",
	)
	if err != nil {
		t.Fatal(err)
	}
	if repeated.Status != MajorCategoryDiscoveryStatusQueued {
		t.Fatalf("repeated retry = %#v", repeated)
	}

	content := []byte(discoveryTestDirectoryHTML())
	detail, err := admin.ImportSchoolMajorDirectorySnapshot(
		ctx,
		accountID,
		SchoolMajorDirectoryImportInput{
			UniversityID:    universityID,
			ApplicationYear: 2025,
			FileName:        "directory.html",
			MediaType:       "text/html",
			Content:         content,
			SourceURL:       sourceURL,
			SourceVersion:   "manual-v1",
			FetchedAt:       time.Now().UTC(),
			DiscoveryJobID:  jobID,
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	manualJob, err := worker.getJob(ctx, pool, jobID)
	if err != nil {
		t.Fatal(err)
	}
	if manualJob.Status != MajorCategoryDiscoveryStatusSucceeded ||
		manualJob.ResolutionMode != "MANUAL_UPLOAD" ||
		manualJob.SnapshotID != detail.SnapshotID ||
		manualJob.RequeuedRuleSetCount != 1 {
		t.Fatalf("manual job = %#v", manualJob)
	}
	var projectionStatus string
	if err := pool.QueryRow(ctx, `
		SELECT status
		FROM charter_rule_projection_job
		WHERE rule_set_id = $1::uuid`,
		ruleSetID,
	).Scan(&projectionStatus); err != nil {
		t.Fatal(err)
	}
	if projectionStatus != "QUEUED" {
		t.Fatalf("projection status = %s", projectionStatus)
	}
}

func TestMajorCategoryDiscoveryReusesExistingSuccessfulSnapshot(
	t *testing.T,
) {
	dsn := strings.TrimSpace(os.Getenv("GATEWAY_TEST_DSN"))
	if dsn == "" {
		t.Skip("GATEWAY_TEST_DSN 未设置")
	}
	ctx := context.Background()
	pool, err := pgxpool.New(ctx, dsn)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(pool.Close)
	clearDiscoveryTestJobs(t, pool)
	universityID, website := insertDiscoveryTestUniversity(t, pool)
	ruleSetID := insertDiscoveryTestRuleSet(t, pool, universityID, "材料类")
	accountID := insertIntegrationEmployee(
		t,
		pool,
		"DiscoveryReuseGovernor",
		"DATA_GOVERNANCE",
	)
	admin, err := NewPostgresAdmin(pool)
	if err != nil {
		t.Fatal(err)
	}
	sourceURL := strings.Replace(
		website,
		"https://www.",
		"https://admissions.",
		1,
	) + "directory.html"
	existing, err := admin.ImportSchoolMajorDirectorySnapshot(
		ctx,
		accountID,
		SchoolMajorDirectoryImportInput{
			UniversityID:    universityID,
			ApplicationYear: 2025,
			FileName:        "directory.html",
			MediaType:       "text/html",
			Content:         []byte(discoveryTestDirectoryHTML()),
			SourceURL:       sourceURL,
			SourceVersion:   "existing-v1",
			FetchedAt:       time.Now().UTC(),
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	jobID := insertDiscoveryTestJob(
		t,
		pool,
		universityID,
		[]string{"材料类"},
		`[{"url":"`+sourceURL+
			`","origin":"CHARTER_LINK","explicit":true}]`,
		3,
	)
	fetcher := &scriptedDirectoryFetcher{
		handler: func(
			_ context.Context,
			_ OfficialDirectoryFetchRequest,
		) (OfficialDirectoryFetchResponse, error) {
			return OfficialDirectoryFetchResponse{},
				errors.New("must not fetch when snapshot exists")
		},
	}
	worker, err := NewMajorCategoryDiscoveryWorker(
		pool,
		MajorCategoryDiscoveryWorkerOptions{
			WorkerID:      "discovery-reuse-worker",
			LeaseDuration: 2 * time.Second,
			Fetcher:       fetcher,
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	summary, err := worker.ProcessOnce(ctx, 1)
	if err != nil {
		t.Fatal(err)
	}
	if summary.Processed != 1 || summary.Succeeded != 1 ||
		fetcher.callCount() != 0 {
		t.Fatalf("summary = %#v calls = %d", summary, fetcher.callCount())
	}
	job, err := worker.getJob(ctx, pool, jobID)
	if err != nil {
		t.Fatal(err)
	}
	if job.Status != MajorCategoryDiscoveryStatusSucceeded ||
		job.SnapshotID != existing.SnapshotID ||
		job.RequeuedRuleSetCount != 1 {
		t.Fatalf("job = %#v existing = %#v", job, existing)
	}
	var projectionStatus string
	if err := pool.QueryRow(ctx, `
		SELECT status
		FROM charter_rule_projection_job
		WHERE rule_set_id = $1::uuid`,
		ruleSetID,
	).Scan(&projectionStatus); err != nil {
		t.Fatal(err)
	}
	if projectionStatus != "QUEUED" {
		t.Fatalf("projection status = %s", projectionStatus)
	}
}

func TestMajorCategoryDiscoveryHeartbeatAndLeaseFencing(t *testing.T) {
	dsn := strings.TrimSpace(os.Getenv("GATEWAY_TEST_DSN"))
	if dsn == "" {
		t.Skip("GATEWAY_TEST_DSN 未设置")
	}
	ctx := context.Background()
	pool, err := pgxpool.New(ctx, dsn)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(pool.Close)
	clearDiscoveryTestJobs(t, pool)
	universityID, website := insertDiscoveryTestUniversity(t, pool)
	sourceURL := strings.Replace(
		website,
		"https://www.",
		"https://admissions.",
		1,
	) + "directory.html"
	jobID := insertDiscoveryTestJob(
		t,
		pool,
		universityID,
		[]string{"材料类"},
		`[{"url":"`+sourceURL+
			`","origin":"CHARTER_LINK","explicit":true}]`,
		3,
	)
	started := make(chan struct{})
	release := make(chan struct{})
	fetcher := &scriptedDirectoryFetcher{
		handler: func(
			_ context.Context,
			request OfficialDirectoryFetchRequest,
		) (OfficialDirectoryFetchResponse, error) {
			close(started)
			<-release
			return discoveryTestFetchResponse(
				request,
				discoveryTestDirectoryHTML(),
			), nil
		},
	}
	worker, err := NewMajorCategoryDiscoveryWorker(
		pool,
		MajorCategoryDiscoveryWorkerOptions{
			WorkerID:          "discovery-fencing-worker",
			LeaseDuration:     500 * time.Millisecond,
			HeartbeatInterval: 30 * time.Millisecond,
			RetryDelay:        10 * time.Millisecond,
			Fetcher:           fetcher,
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	resultCh := make(chan MajorCategoryDiscoveryProcessSummary, 1)
	errCh := make(chan error, 1)
	go func() {
		summary, processErr := worker.ProcessOnce(ctx, 1)
		if processErr != nil {
			errCh <- processErr
			return
		}
		resultCh <- summary
	}()
	<-started
	var firstHeartbeat time.Time
	if err := pool.QueryRow(ctx, `
		SELECT heartbeat_at
		FROM major_category_discovery_job
		WHERE job_id = $1::uuid`,
		jobID,
	).Scan(&firstHeartbeat); err != nil {
		t.Fatal(err)
	}
	time.Sleep(110 * time.Millisecond)
	var nextHeartbeat time.Time
	if err := pool.QueryRow(ctx, `
		SELECT heartbeat_at
		FROM major_category_discovery_job
		WHERE job_id = $1::uuid`,
		jobID,
	).Scan(&nextHeartbeat); err != nil {
		t.Fatal(err)
	}
	if !nextHeartbeat.After(firstHeartbeat) {
		t.Fatalf(
			"heartbeat did not advance: %s -> %s",
			firstHeartbeat,
			nextHeartbeat,
		)
	}
	if _, err := pool.Exec(ctx, `
		UPDATE major_category_discovery_job
		SET lease_owner = 'takeover-worker',
		    lease_epoch = lease_epoch + 1,
		    lease_expires_at = clock_timestamp() + interval '1 minute'
		WHERE job_id = $1::uuid`,
		jobID,
	); err != nil {
		t.Fatal(err)
	}
	close(release)
	select {
	case err := <-errCh:
		t.Fatal(err)
	case summary := <-resultCh:
		if summary.LeaseLost != 1 {
			t.Fatalf("summary = %#v", summary)
		}
	case <-time.After(3 * time.Second):
		t.Fatal("worker did not finish")
	}
	var snapshotCount int
	if err := pool.QueryRow(ctx, `
		SELECT COUNT(*)::int
		FROM school_major_directory_snapshot
		WHERE university_id = $1
		  AND application_year = 2025`,
		universityID,
	).Scan(&snapshotCount); err != nil {
		t.Fatal(err)
	}
	if snapshotCount != 0 {
		t.Fatalf("stale worker persisted %d snapshots", snapshotCount)
	}
}

func TestMajorCategoryDiscoveryExistingSnapshotMissingTargetNeedsMaterial(
	t *testing.T,
) {
	dsn := strings.TrimSpace(os.Getenv("GATEWAY_TEST_DSN"))
	if dsn == "" {
		t.Skip("GATEWAY_TEST_DSN 未设置")
	}
	ctx := context.Background()
	pool, err := pgxpool.New(ctx, dsn)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(pool.Close)
	clearDiscoveryTestJobs(t, pool)
	universityID, website := insertDiscoveryTestUniversity(t, pool)
	accountID := insertIntegrationEmployee(
		t,
		pool,
		"DiscoveryMissingGovernor",
		"DATA_GOVERNANCE",
	)
	admin, err := NewPostgresAdmin(pool)
	if err != nil {
		t.Fatal(err)
	}
	sourceURL := strings.Replace(
		website,
		"https://www.",
		"https://admissions.",
		1,
	) + "directory.html"
	otherDirectory := `<!doctype html><html><body><table>
		<thead><tr><th>专业类</th><th>包含专业</th></tr></thead>
		<tbody><tr><td>其他类</td><td>其他专业</td></tr></tbody>
	</table></body></html>`
	existing, err := admin.ImportSchoolMajorDirectorySnapshot(
		ctx,
		accountID,
		SchoolMajorDirectoryImportInput{
			UniversityID:    universityID,
			ApplicationYear: 2025,
			FileName:        "directory.html",
			MediaType:       "text/html",
			Content:         []byte(otherDirectory),
			SourceURL:       sourceURL,
			SourceVersion:   "existing-v1",
			FetchedAt:       time.Now().UTC(),
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	jobID := insertDiscoveryTestJob(
		t,
		pool,
		universityID,
		[]string{"材料类"},
		`[{"url":"`+sourceURL+
			`","origin":"CHARTER_LINK","explicit":true}]`,
		3,
	)
	fetcher := &scriptedDirectoryFetcher{
		handler: func(
			_ context.Context,
			_ OfficialDirectoryFetchRequest,
		) (OfficialDirectoryFetchResponse, error) {
			return OfficialDirectoryFetchResponse{},
				errors.New("must not fetch when snapshot exists")
		},
	}
	worker, err := NewMajorCategoryDiscoveryWorker(
		pool,
		MajorCategoryDiscoveryWorkerOptions{
			WorkerID:      "discovery-missing-worker",
			LeaseDuration: 2 * time.Second,
			Fetcher:       fetcher,
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	summary, err := worker.ProcessOnce(ctx, 1)
	if err != nil {
		t.Fatal(err)
	}
	if summary.NeedsMaterial != 1 || fetcher.callCount() != 0 {
		t.Fatalf("summary=%#v calls=%d", summary, fetcher.callCount())
	}
	job, err := worker.getJob(ctx, pool, jobID)
	if err != nil {
		t.Fatal(err)
	}
	if job.Status != MajorCategoryDiscoveryStatusNeedsMaterial ||
		job.SnapshotID != existing.SnapshotID ||
		job.LastErrorCode !=
			"EXISTING_SNAPSHOT_MISSING_TARGET_CLASSES" {
		t.Fatalf("job = %#v", job)
	}
}
