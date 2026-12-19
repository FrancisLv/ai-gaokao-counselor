//go:build integration

package gateway

import (
	"context"
	"os"
	"strconv"
	"strings"
	"testing"
	"time"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5/pgxpool"
)

func TestPostgresOfficialSnapshotRequeuesAndExposesHistory(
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

	universityID, website := insertDiscoveryTestUniversity(t, pool)
	ruleSetID := insertDiscoveryTestRuleSet(
		t,
		pool,
		universityID,
		"材料类",
	)
	sourceURL := strings.Replace(
		website,
		"https://www.",
		"https://admissions.",
		1,
	) + "2025/dependency-directory.html"
	accountID := insertIntegrationEmployee(
		t,
		pool,
		"MajorClassDependencyGovernor",
		"DATA_GOVERNANCE",
	)
	admin, err := NewPostgresAdmin(pool)
	if err != nil {
		t.Fatal(err)
	}
	firstInput := SchoolMajorDirectoryImportInput{
		UniversityID:    universityID,
		ApplicationYear: 2025,
		FileName:        "directory-v1.html",
		MediaType:       "text/html",
		Content: []byte(`<!doctype html><html><body><table>
			<thead><tr><th>专业类</th><th>包含专业</th></tr></thead>
			<tbody><tr><td>材料类</td><td>材料科学与工程、材料物理</td></tr></tbody>
		</table></body></html>`),
		SourceURL:     sourceURL,
		SourceVersion: "2025-v1",
		FetchedAt:     time.Date(2026, 12, 19, 8, 0, 0, 0, time.UTC),
	}
	first, err := admin.ImportSchoolMajorDirectorySnapshot(
		ctx,
		accountID,
		firstInput,
	)
	if err != nil {
		t.Fatal(err)
	}
	assertMajorClassChangeCount(t, pool, universityID, 1)
	var firstJobGeneration int64
	var firstJobStatus string
	var firstAffectedClasses []string
	if err := pool.QueryRow(ctx, `
		SELECT generation, status, affected_class_names
		FROM major_class_resolution_recompute_job
		WHERE university_id = $1
		  AND application_year = 2025`,
		universityID,
	).Scan(
		&firstJobGeneration,
		&firstJobStatus,
		&firstAffectedClasses,
	); err != nil {
		t.Fatal(err)
	}
	if firstJobGeneration != 1 ||
		firstJobStatus != "QUEUED" ||
		len(firstAffectedClasses) != 1 ||
		firstAffectedClasses[0] != "材料类" {
		t.Fatalf(
			"first job generation=%d status=%s classes=%#v",
			firstJobGeneration,
			firstJobStatus,
			firstAffectedClasses,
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

	if _, err := admin.ImportSchoolMajorDirectorySnapshot(
		ctx,
		accountID,
		firstInput,
	); err != nil {
		t.Fatal(err)
	}
	assertMajorClassChangeCount(t, pool, universityID, 1)

	secondInput := firstInput
	secondInput.FileName = "directory-v2.html"
	secondInput.SourceVersion = "2025-v2"
	secondInput.FetchedAt = time.Date(
		2026,
		12,
		19,
		9,
		0,
		0,
		0,
		time.UTC,
	)
	secondInput.Content = []byte(`<!doctype html><html><body><table>
		<thead><tr><th>专业类</th><th>包含专业</th></tr></thead>
		<tbody><tr><td>材料类</td><td>材料科学与工程、材料化学</td></tr></tbody>
	</table></body></html>`)
	second, err := admin.ImportSchoolMajorDirectorySnapshot(
		ctx,
		accountID,
		secondInput,
	)
	if err != nil {
		t.Fatal(err)
	}
	if second.SnapshotID == first.SnapshotID {
		t.Fatal("changed official directory reused the old snapshot")
	}
	assertMajorClassChangeCount(t, pool, universityID, 2)
	var secondJobGeneration int64
	var secondJobStatus string
	if err := pool.QueryRow(ctx, `
		SELECT generation, status
		FROM major_class_resolution_recompute_job
		WHERE university_id = $1
		  AND application_year = 2025`,
		universityID,
	).Scan(&secondJobGeneration, &secondJobStatus); err != nil {
		t.Fatal(err)
	}
	if secondJobGeneration != 2 || secondJobStatus != "QUEUED" {
		t.Fatalf(
			"second job generation=%d status=%s",
			secondJobGeneration,
			secondJobStatus,
		)
	}
	var retainedSnapshots int
	if err := pool.QueryRow(ctx, `
		SELECT COUNT(*)::int
		FROM school_major_directory_snapshot
		WHERE university_id = $1
		  AND application_year = 2025
		  AND snapshot_id = ANY($2::uuid[])`,
		universityID,
		[]string{first.SnapshotID, second.SnapshotID},
	).Scan(&retainedSnapshots); err != nil {
		t.Fatal(err)
	}
	if retainedSnapshots != 2 {
		t.Fatalf("retained snapshots = %d", retainedSnapshots)
	}

	var charterID, charterRevisionID, schoolCode, universityName string
	if err := pool.QueryRow(ctx, `
		SELECT school_id, name
		FROM university
		WHERE id = $1`,
		universityID,
	).Scan(&schoolCode, &universityName); err != nil {
		t.Fatal(err)
	}
	if err := pool.QueryRow(ctx, `
		INSERT INTO charter_identity (
			university_id, application_year, document_type
		) VALUES ($1, 2025, 'charter')
		RETURNING charter_id::text`,
		universityID,
	).Scan(&charterID); err != nil {
		t.Fatal(err)
	}
	if err := pool.QueryRow(ctx, `
		INSERT INTO charter_revision (
			charter_id, revision_number, university_id, school_id,
			application_year, title, provinces, categories,
			batches, acquired_at, acquired_method, effective_from,
			file_uri, file_sha256, file_size, media_type,
			provenance_status, status, created_by
		) VALUES (
			$1::uuid, 1, $2, $3, 2025, $4,
			ARRAY['湖南'], ARRAY['物理类'], ARRAY['本科批'],
			clock_timestamp(), 'TEST', CURRENT_DATE,
			'test://major-class-dependency', $5, 1, 'text/plain',
			'SOURCE_DECLARED', 'REVIEW_READY', 'integration-test'
		)
		RETURNING revision_id::text`,
		charterID,
		universityID,
		schoolCode,
		universityName+"章程",
		strings.Repeat("f", 64),
	).Scan(&charterRevisionID); err != nil {
		t.Fatal(err)
	}
	definitionKey := "school:" + strconv.FormatInt(universityID, 10) +
		":2025:材料类"
	firstResolutionID := uuid.NewString()
	secondResolutionID := uuid.NewString()
	insertMajorClassResolutionDependencyRow(
		t,
		pool,
		universityID,
		charterRevisionID,
		definitionKey,
		firstResolutionID,
		first.SnapshotID,
		first.Runs[0].RunID,
		1,
		"",
		"1",
	)
	insertMajorClassResolutionDependencyRow(
		t,
		pool,
		universityID,
		charterRevisionID,
		definitionKey,
		secondResolutionID,
		second.SnapshotID,
		second.Runs[0].RunID,
		2,
		firstResolutionID,
		"2",
	)
	var templateID string
	if err := pool.QueryRow(ctx, `
		SELECT template_id
		FROM rule_template
		WHERE university_id = $1
		  AND application_year = 2025
		ORDER BY template_id
		LIMIT 1`,
		universityID,
	).Scan(&templateID); err != nil {
		t.Fatal(err)
	}
	dataRevisionID, err := ensureCurrentAdmissionDataRevision(
		ctx,
		pool,
		"湖南",
		2025,
		"物理类",
		"本科批",
		"major-class-dependency-test",
	)
	if err != nil {
		t.Fatal(err)
	}
	var projectionVersionID string
	if err := pool.QueryRow(ctx, `
		INSERT INTO major_class_projection_version (
			projection_sha256, rule_set_id, template_id,
			data_revision_id, application_year, province,
			category, batch, major_class_resolution_ids,
			major_class_dependency_sha256s,
			plan_snapshot_sha256, dependency_sha256,
			matched_offers, major_class_diagnostics,
			binding_status, quality_status
		) VALUES (
			$1, $2::uuid, $3, $4, 2025, '湖南',
			'物理类', '本科批', ARRAY[$5::uuid],
			ARRAY[$6],
			$6, $6, '[]'::jsonb, '[]'::jsonb,
			'COMPLETE', 'HIGH_RISK'
		)
		RETURNING projection_version_id::text`,
		strings.Repeat("3", 64),
		ruleSetID,
		templateID,
		dataRevisionID,
		secondResolutionID,
		strings.Repeat("2", 64),
	).Scan(&projectionVersionID); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, `
		INSERT INTO rule_template_plan_binding (
			template_id, rule_set_id, data_revision_id,
			province, application_year, category, batch,
			status, matched_offers, adapter_version,
			adapter_sha256, plan_snapshot_sha256,
			dependency_sha256, projection_sha256,
			quality_status, sample_status,
			major_class_resolution_ids,
			major_class_projection_version_id
		) VALUES (
			$1, $2::uuid, $3, '湖南', 2025, '物理类', '本科批',
			'COMPLETE', '[]'::jsonb, 'integration-test',
			$4, $5, $6, $7, 'HIGH_RISK', 'NOT_REQUIRED',
			ARRAY[$8::uuid], $9::uuid
		)`,
		templateID,
		ruleSetID,
		dataRevisionID,
		strings.Repeat("4", 64),
		strings.Repeat("2", 64),
		strings.Repeat("2", 64),
		strings.Repeat("3", 64),
		secondResolutionID,
		projectionVersionID,
	); err != nil {
		t.Fatal(err)
	}
	highRiskBindings, err := loadCharterHighRiskBindings(
		ctx,
		pool,
		CharterRuleSet{
			RuleSetID:         ruleSetID,
			SelectedProvinces: []string{"湖南"},
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	if len(highRiskBindings) != 1 ||
		len(highRiskBindings[0].MajorClassResolutionIDs) != 1 ||
		highRiskBindings[0].MajorClassResolutionIDs[0] !=
			secondResolutionID ||
		highRiskBindings[0].MajorClassProjectionVersionID !=
			projectionVersionID {
		t.Fatalf("high-risk bindings = %#v", highRiskBindings)
	}
	resolutionItems, err := admin.ListMajorClassResolutions(
		ctx,
		accountID,
		MajorClassResolutionFilter{
			UniversityQuery: universityName,
			ApplicationYear: 2025,
			Limit:           20,
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	if len(resolutionItems) != 1 ||
		resolutionItems[0].ResolutionID != secondResolutionID ||
		resolutionItems[0].Version != 2 ||
		resolutionItems[0].SourceSnapshotID != second.SnapshotID {
		t.Fatalf("resolution items = %#v", resolutionItems)
	}

	history, err := admin.GetMajorClassResolutionHistory(
		ctx,
		accountID,
		MajorClassResolutionHistoryFilter{
			UniversityQuery: universityName,
			ApplicationYear: 2025,
			Limit:           20,
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	if len(history.Changes) != 2 ||
		len(history.RecomputeJobs) != 1 ||
		history.RecomputeJobs[0].Generation != 2 ||
		len(history.RecomputeJobs[0].AffectedProvinces) != 1 ||
		history.RecomputeJobs[0].AffectedProvinces[0] != "湖南" {
		t.Fatalf("history changes/jobs = %#v", history)
	}
	if len(history.VersionChains) != 1 ||
		len(history.VersionChains[0].Versions) != 2 {
		t.Fatalf("version chains = %#v", history.VersionChains)
	}
	chain := history.VersionChains[0]
	if chain.CurrentVersion != 2 ||
		!chain.Versions[0].Current ||
		chain.Versions[1].Current ||
		chain.Versions[0].Version != 2 ||
		chain.Versions[1].Version != 1 ||
		chain.Versions[0].SourceSnapshotID != second.SnapshotID ||
		chain.Versions[1].SourceSnapshotID != first.SnapshotID {
		t.Fatalf("version chain = %#v", chain)
	}
}

func assertMajorClassChangeCount(
	t *testing.T,
	pool *pgxpool.Pool,
	universityID int64,
	want int,
) {
	t.Helper()
	var count int
	if err := pool.QueryRow(context.Background(), `
		SELECT COUNT(*)::int
		FROM major_class_dependency_change_event
		WHERE university_id = $1
		  AND change_kind = 'OFFICIAL_SNAPSHOT'`,
		universityID,
	).Scan(&count); err != nil {
		t.Fatal(err)
	}
	if count != want {
		t.Fatalf("official snapshot changes = %d, want %d", count, want)
	}
}

func insertMajorClassResolutionDependencyRow(
	t *testing.T,
	pool *pgxpool.Pool,
	universityID int64,
	charterRevisionID string,
	definitionKey string,
	resolutionID string,
	snapshotID string,
	runID string,
	version int,
	supersedesID string,
	hashCharacter string,
) {
	t.Helper()
	ctx := context.Background()
	if _, err := pool.Exec(ctx, `
		INSERT INTO major_class_resolution (
			resolution_id, university_id, application_year,
			source_revision_id, source_class_name,
			normalized_class_name, status,
			standard_class_code, standard_class_name,
			member_major_names, evidence_summary,
			evidence_sha256, version, supersedes_resolution_id,
			created_by, definition_key, definition_scope,
			member_majors, source_type, source_version,
			input_sha256, source_snapshot_id,
			source_extraction_run_id
		) VALUES (
			$1::uuid, $2, 2025, $3::uuid, '材料类',
			'材料类', 'AUTO_VERIFIED',
			'0804', '材料类',
			ARRAY['材料科学与工程', '材料物理'],
			'学校官方招生目录',
			$4, $5, NULLIF($6, '')::uuid,
			'integration-test', $7, '{}'::jsonb,
			'[]'::jsonb, 'SCHOOL_DIRECTORY', $8,
			$9, $10::uuid, $11::uuid
		)`,
		resolutionID,
		universityID,
		charterRevisionID,
		strings.Repeat(hashCharacter, 64),
		version,
		supersedesID,
		definitionKey,
		"2025-v"+strconv.Itoa(version),
		strings.Repeat(hashCharacter, 64),
		snapshotID,
		runID,
	); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, `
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
			$1::uuid, $2, 2025, $3, '材料类',
			'{}'::jsonb, $4,
			'', '',
			ARRAY[$5], ARRAY[$6],
			ARRAY[$7],
			ARRAY[]::text[], $4,
			ARRAY['材料科学与工程', '材料物理'], $4,
			$4, $4,
			'', $4,
			'{}'::jsonb
		)`,
		resolutionID,
		universityID,
		definitionKey,
		strings.Repeat(hashCharacter, 64),
		snapshotID,
		strings.Repeat(hashCharacter, 64),
		runID,
	); err != nil {
		t.Fatal(err)
	}
}
