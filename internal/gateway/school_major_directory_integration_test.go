//go:build integration

package gateway

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"os"
	"strconv"
	"strings"
	"testing"
	"time"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5/pgxpool"
)

func TestPostgresSchoolMajorDirectorySnapshotsStayImmutableAndReusable(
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

	universityCode := "directory-" + uuid.NewString()[:8]
	var universityID int64
	if err := pool.QueryRow(ctx, `
		INSERT INTO university (school_id, name, province, website)
		VALUES (
		    $1, '官方目录测试大学', '北京',
		    'https://www.directory-test.edu.cn/'
		)
		RETURNING id`,
		universityCode,
	).Scan(&universityID); err != nil {
		t.Fatal(err)
	}
	accountID := insertIntegrationEmployee(
		t,
		pool,
		"SchoolMajorDirectoryGovernor",
		"DATA_GOVERNANCE",
	)
	admin, err := NewPostgresAdmin(pool)
	if err != nil {
		t.Fatal(err)
	}
	content := []byte(`<!doctype html><html><body><table>
		<thead><tr><th>专业类</th><th>包含专业</th></tr></thead>
		<tbody><tr><td>材料类</td><td>材料科学与工程、材料物理</td></tr></tbody>
	</table></body></html>`)
	input := SchoolMajorDirectoryImportInput{
		UniversityID:    universityID,
		ApplicationYear: 2025,
		FileName:        "directory.html",
		MediaType:       "text/html",
		Content:         content,
		SourceURL:       "https://admissions.directory-test.edu.cn/2025/directory.html",
		SourceVersion:   "2025-v1",
		FetchedAt:       time.Date(2026, 12, 19, 8, 0, 0, 0, time.UTC),
	}
	first, err := admin.ImportSchoolMajorDirectorySnapshot(
		ctx,
		accountID,
		input,
	)
	if err != nil {
		t.Fatal(err)
	}
	sum := sha256.Sum256(content)
	if first.ContentSHA256 != hex.EncodeToString(sum[:]) ||
		first.MediaType != "text/html" ||
		first.SourceURL != input.SourceURL ||
		first.SourceVersion != "2025-v1" ||
		first.ParserVersion != schoolMajorDirectoryParserVersion ||
		first.LatestStatus != SchoolMajorDirectoryStatusParsed ||
		len(first.Runs) != 1 ||
		len(first.Runs[0].Candidates) != 1 ||
		!first.Runs[0].Candidates[0].Complete {
		t.Fatalf("first import = %#v", first)
	}

	second, err := admin.ImportSchoolMajorDirectorySnapshot(
		ctx,
		accountID,
		input,
	)
	if err != nil {
		t.Fatal(err)
	}
	if second.SnapshotID != first.SnapshotID ||
		len(second.Runs) != len(first.Runs) {
		t.Fatalf("duplicate import created rows: %#v", second)
	}

	raw, err := admin.GetSchoolMajorDirectoryRawContent(
		ctx,
		accountID,
		first.SnapshotID,
	)
	if err != nil {
		t.Fatal(err)
	}
	if !bytes.Equal(raw.Content, content) ||
		raw.SHA256 != first.ContentSHA256 {
		t.Fatalf("raw snapshot mismatch: %#v", raw)
	}

	if _, err := pool.Exec(ctx, `
		UPDATE school_major_directory_snapshot
		SET source_version = 'changed'
		WHERE snapshot_id = $1::uuid`,
		first.SnapshotID,
	); err == nil || !strings.Contains(
		err.Error(),
		"immutable",
	) {
		t.Fatalf("immutable trigger error = %v", err)
	}

	modelDetail, err := admin.RecordSchoolMajorDirectoryModelCandidates(
		ctx,
		accountID,
		first.SnapshotID,
		SchoolMajorDirectoryModelInput{
			Candidates: []SchoolMajorDirectoryModelCandidate{{
				ClassName:        "材料类",
				MemberMajorNames: []string{"材料化学"},
				Complete:         false,
				Evidence: []SchoolMajorDirectoryModelEvidence{{
					Quote: "材料类 | 材料科学与工程、材料物理",
				}},
			}},
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	if len(modelDetail.Runs) != 2 ||
		!directoryRunsContainIssue(
			modelDetail.Runs,
			SchoolMajorDirectoryMethodModelAssisted,
			"MODEL_MEMBER_NOT_IN_SOURCE",
		) {
		t.Fatalf("model detail = %#v", modelDetail)
	}

	var charterID string
	if err := pool.QueryRow(ctx, `
		INSERT INTO charter_identity (
		    university_id, application_year, document_type
		) VALUES ($1, 2025, 'charter')
		RETURNING charter_id::text`,
		universityID,
	).Scan(&charterID); err != nil {
		t.Fatal(err)
	}
	var revisionID string
	if err := pool.QueryRow(ctx, `
		INSERT INTO charter_revision (
		    charter_id, revision_number, university_id, school_id,
		    application_year, title, provinces, categories,
		    batches, acquired_at, acquired_method, effective_from,
		    file_uri, file_sha256, file_size, media_type,
		    provenance_status, status, created_by
		) VALUES (
		    $1::uuid, 1, $2, $3, 2025, '官方目录测试章程',
		    ARRAY['北京'], ARRAY['物理类'], ARRAY['本科批'],
		    clock_timestamp(), 'TEST', CURRENT_DATE,
		    'test://directory', $4, 1, 'text/plain',
		    'SOURCE_DECLARED', 'REVIEW_READY', 'integration-test'
		)
		RETURNING revision_id::text`,
		charterID,
		universityID,
		universityCode,
		strings.Repeat("f", 64),
	).Scan(&revisionID); err != nil {
		t.Fatal(err)
	}
	deterministicRunID := first.Runs[0].RunID
	var resolutionID string
	if err := pool.QueryRow(ctx, `
		INSERT INTO major_class_resolution (
		    university_id, application_year, source_revision_id,
		    source_class_name, normalized_class_name, status,
		    standard_class_name, member_major_names,
		    evidence, evidence_summary, evidence_sha256,
		    resolution_scope_key, version, created_by,
		    definition_key, definition_scope, member_majors,
		    source_type, source_version, input_sha256,
		    source_snapshot_id, source_extraction_run_id
		) VALUES (
		    $1, 2025, $2::uuid, '材料类', '材料类', 'AUTO_VERIFIED',
		    '材料类', ARRAY['材料科学与工程', '材料物理'],
		    '[]'::jsonb, '官方目录', $3,
		    '', 1, $4,
		    $5, '{}'::jsonb,
		    '[{"national_major_code":"","national_major_name":"材料科学与工程","school_major_name":"材料科学与工程","base_major_name":"材料科学与工程"}]'::jsonb,
		    'SCHOOL_DIRECTORY', '2025-v1', $6,
		    $7::uuid, $8::uuid
		)
		RETURNING resolution_id::text`,
		universityID,
		revisionID,
		strings.Repeat("1", 64),
		accountID,
		"school:"+strconv.FormatInt(universityID, 10)+
			":2025:材料类:go-directory-test",
		strings.Repeat("2", 64),
		first.SnapshotID,
		deterministicRunID,
	).Scan(&resolutionID); err != nil {
		t.Fatal(err)
	}
	confirmed, err := admin.DecideMajorClassResolution(
		ctx,
		accountID,
		resolutionID,
		MajorClassResolutionDecisionInput{
			Action:           "CONFIRM",
			MemberMajorNames: []string{"材料科学与工程", "材料物理"},
			Note:             "按学校官方目录确认",
			IdempotencyKey:   "directory-confirm-" + universityCode,
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	if confirmed.SourceSnapshotID != first.SnapshotID ||
		confirmed.SourceExtractionRunID != deterministicRunID ||
		confirmed.Version != 2 {
		t.Fatalf("confirmed = %#v", confirmed)
	}
	var dependencyInputSHA, dependencySHA, decisionSHA,
		upstreamSHA, manualAction string
	if err := pool.QueryRow(ctx, `
		SELECT resolution.input_sha256::text,
		       dependency.dependency_sha256::text,
		       dependency.decision_sha256,
		       dependency.upstream_dependency_sha256::text,
		       dependency.dependency_payload
		           ->'manual'->>'action'
		FROM major_class_resolution resolution
		JOIN major_class_definition_dependency dependency
		  ON dependency.resolution_id = resolution.resolution_id
		WHERE resolution.resolution_id = $1::uuid`,
		confirmed.ResolutionID,
	).Scan(
		&dependencyInputSHA,
		&dependencySHA,
		&decisionSHA,
		&upstreamSHA,
		&manualAction,
	); err != nil {
		t.Fatal(err)
	}
	if dependencyInputSHA != dependencySHA ||
		len(decisionSHA) != 64 ||
		len(upstreamSHA) != 64 ||
		manualAction != "CONFIRM" {
		t.Fatalf(
			"decision dependency input=%s dependency=%s decision=%s upstream=%s action=%s",
			dependencyInputSHA,
			dependencySHA,
			decisionSHA,
			upstreamSHA,
			manualAction,
		)
	}

	if _, err := admin.ImportSchoolMajorDirectorySnapshot(
		ctx,
		accountID,
		SchoolMajorDirectoryImportInput{
			UniversityID:    universityID,
			ApplicationYear: 2025,
			FileName:        "directory.html",
			MediaType:       "text/html",
			Content:         content,
			SourceURL:       "https://www.gaokao.com/directory.html",
			FetchedAt:       input.FetchedAt,
		},
	); !errors.Is(err, ErrAdminRevisionInvalid) ||
		!strings.Contains(err.Error(), "DIRECTORY_SOURCE_NOT_OFFICIAL") {
		t.Fatalf("third-party error = %v", err)
	}
}

func directoryRunsContainIssue(
	runs []SchoolMajorDirectoryExtractionRun,
	method string,
	code string,
) bool {
	for _, run := range runs {
		if run.ExtractionMethod != method {
			continue
		}
		if hasDirectoryIssue(run.Issues, code) {
			return true
		}
	}
	return false
}
