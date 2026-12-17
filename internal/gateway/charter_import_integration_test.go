//go:build integration

package gateway

import (
	"context"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/jackc/pgx/v5/pgxpool"
)

func TestPostgresCharterImportRevisionAndParsing(t *testing.T) {
	dsn := strings.TrimSpace(os.Getenv("GATEWAY_CHARTER_TEST_DSN"))
	if dsn == "" {
		t.Skip("GATEWAY_CHARTER_TEST_DSN 未设置")
	}
	ctx := context.Background()
	pool, err := pgxpool.New(ctx, dsn)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(pool.Close)
	if _, err := pool.Exec(ctx, "DROP SCHEMA public CASCADE"); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, "CREATE SCHEMA public"); err != nil {
		t.Fatal(err)
	}
	for _, migration := range []string{
		"00_schema.sql",
		"08_release_and_run_foundation.sql",
		"60_charter_import.sql",
		"61_enrollment_plan_renamed_university_backfill.sql",
		"90_rule_source_unit_structure_lineage.sql",
	} {
		content, err := os.ReadFile(filepath.Join(
			"..", "..", "migrations", migration,
		))
		if err != nil {
			t.Fatal(err)
		}
		if _, err := pool.Exec(ctx, string(content)); err != nil {
			t.Fatalf("%s: %v", migration, err)
		}
	}
	// 该用例只验证导入与解析；材料详情会读取抽取进度，补齐最小只读表结构。
	if _, err := pool.Exec(ctx, `
		CREATE TABLE rule_extraction_batch (
			batch_id UUID PRIMARY KEY,
			status TEXT NOT NULL,
			created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
		);
		CREATE TABLE rule_extraction_batch_plan (
			batch_id UUID NOT NULL,
			source_revision_id UUID NOT NULL,
			total_batches INTEGER NOT NULL,
			total_units INTEGER NOT NULL,
			PRIMARY KEY (batch_id, source_revision_id)
		);
		CREATE TABLE rule_extraction_batch_checkpoint (
			batch_id UUID NOT NULL,
			initial_batch_index INTEGER NOT NULL,
			source_revision_id UUID NOT NULL,
			unit_ids TEXT[] NOT NULL,
			outcomes JSONB NOT NULL,
			PRIMARY KEY (batch_id, initial_batch_index)
		);
		CREATE TABLE rule_extraction_batch_progress (
			batch_id UUID PRIMARY KEY,
			state TEXT NOT NULL,
			last_failure_code TEXT NOT NULL DEFAULT '',
			retryable BOOLEAN NOT NULL DEFAULT FALSE
		)`); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, `
		INSERT INTO university (
			id, school_id, name, province
		) VALUES
			(1001, '31', '测试大学', '湖南'),
			(1002, '32', '第二测试大学', '湖南'),
			(1003, '33', '第三测试大学', '湖南')`,
	); err != nil {
		t.Fatal(err)
	}
	objects, err := NewLocalCharterObjectStore(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	store, err := NewPostgresCharterImports(pool, objects)
	if err != nil {
		t.Fatal(err)
	}
	inferred, err := store.InferCharterMetadata(
		ctx,
		"测试大学2025年招生章程.txt",
		CharterSourceFile{
			MediaType: "text/plain",
			Content: []byte(`测试大学2025年普通本科招生章程
学校2025年面向湖南招生，招生科类为物理类、历史类，录取批次为本科批。
`),
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	if inferred.UniversityID != 1001 ||
		inferred.ApplicationYear != 2025 ||
		len(inferred.Provinces) != 1 ||
		inferred.Provinces[0] != "湖南" {
		t.Fatalf("inferred metadata = %#v", inferred)
	}
	universities, err := store.SearchUniversities(ctx, "测试")
	if err != nil || len(universities) != 3 ||
		universities[0].UniversityID != 1001 ||
		universities[1].UniversityID != 1002 ||
		universities[2].UniversityID != 1003 {
		t.Fatalf("universities = %#v, err = %v", universities, err)
	}
	request := CharterImportRequest{
		SourceChannel: "MANUAL_UPLOAD",
		Actor:         "reviewer-1",
		Manifest: CharterImportManifest{
			SchemaVersion: 1,
			Documents: []CharterManifestDocument{
				charterManifestDocument(
					"charter.txt",
					"https://example.edu.cn/charter",
				),
			},
		},
		Files: map[string]CharterSourceFile{
			"charter.txt": {
				MediaType: "text/plain",
				Content:   []byte("第一章 总则\n英语单科成绩不得低于120分。"),
			},
		},
	}
	batch, err := store.ImportCharterBatch(ctx, "reviewer-1", request)
	if err != nil {
		t.Fatal(err)
	}
	if batch.Status != "PARSED" || len(batch.Items) != 1 ||
		batch.Items[0].Status != "PARSED" {
		t.Fatalf("batch = %#v", batch)
	}
	initialSummaries, err := store.ListCharterImports(ctx, 10)
	if err != nil {
		t.Fatal(err)
	}
	var currentMaterialFound bool
	for _, summary := range initialSummaries {
		if summary.ImportID != batch.ImportID {
			continue
		}
		if len(summary.Materials) != 1 {
			t.Fatalf("batch materials = %#v", summary.Materials)
		}
		material := summary.Materials[0]
		currentMaterialFound = material.IsCurrent &&
			material.CharterID == batch.Items[0].CharterID &&
			material.RevisionID == batch.Items[0].RevisionID &&
			material.UniversityName == "测试大学" &&
			material.ApplicationYear == 2025
	}
	if !currentMaterialFound {
		t.Fatalf("current material not found: %#v", initialSummaries)
	}
	duplicate, err := store.InspectCharterDuplicate(
		ctx,
		request.Manifest.Documents[0],
		request.Files["charter.txt"],
	)
	if err != nil {
		t.Fatal(err)
	}
	if !duplicate.Exists || !duplicate.Exact ||
		duplicate.RevisionID != batch.Items[0].RevisionID ||
		duplicate.ImportID != batch.ImportID {
		t.Fatalf("exact duplicate = %#v", duplicate)
	}
	changedDuplicate, err := store.InspectCharterDuplicate(
		ctx,
		request.Manifest.Documents[0],
		CharterSourceFile{
			MediaType: "text/plain",
			Content:   []byte("第一章 总则\n数学单科成绩不得低于120分。"),
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	if !changedDuplicate.Exists || changedDuplicate.Exact ||
		changedDuplicate.RevisionID != batch.Items[0].RevisionID {
		t.Fatalf("changed duplicate = %#v", changedDuplicate)
	}
	if _, err := pool.Exec(ctx, `
		INSERT INTO charter_processing_artifact (
			revision_id, artifact_kind, artifact_id, content_sha256, payload
		) VALUES ($1::uuid, 'RULE_EXTRACTION_BATCH', 'batch-target-1', $2, '{}')
	`, batch.Items[0].RevisionID, strings.Repeat("a", 64)); err != nil {
		t.Fatal(err)
	}
	targeted, err := store.GetCharterImport(ctx, batch.ImportID)
	if err != nil {
		t.Fatal(err)
	}
	if targeted.Items[0].RuleExtractionBatchID != "batch-target-1" {
		t.Fatalf(
			"rule extraction batch id = %q",
			targeted.Items[0].RuleExtractionBatchID,
		)
	}
	artifacts, err := store.GetCharterParsedArtifacts(
		ctx,
		batch.Items[0].RevisionID,
	)
	if err != nil {
		t.Fatal(err)
	}
	if artifacts.TextSHA256 == "" || artifacts.Structure == nil ||
		artifacts.StructureSHA256 == "" ||
		artifacts.Structure.SchemaVersion != ParsedStructureSchemaVersion ||
		artifacts.Structure.CanonicalTextSHA256 != artifacts.TextSHA256 {
		t.Fatalf("artifacts = %#v", artifacts)
	}
	repeated, err := store.ImportCharterBatch(ctx, "reviewer-1", request)
	if err != nil {
		t.Fatal(err)
	}
	if repeated.ImportID != batch.ImportID {
		t.Fatalf("idempotency failed: %#v %#v", batch, repeated)
	}
	correction := request
	correction.Manifest.Documents[0].SupersedesRevisionID = batch.Items[0].RevisionID
	correction.Files = map[string]CharterSourceFile{
		"charter.txt": {
			MediaType: "text/plain",
			Content:   []byte("第一章 总则\n外语语种限英语。"),
		},
	}
	corrected, err := store.ImportCharterBatch(ctx, "reviewer-1", correction)
	if err != nil {
		t.Fatal(err)
	}
	if corrected.Items[0].RevisionID == batch.Items[0].RevisionID {
		t.Fatal("correction reused the old revision")
	}
	correctedArtifacts, err := store.GetCharterParsedArtifacts(
		ctx,
		corrected.Items[0].RevisionID,
	)
	if err != nil {
		t.Fatal(err)
	}
	if correctedArtifacts.Structure == nil {
		t.Fatal("corrected revision has no parsed structure")
	}
	var currentRevisionID string
	if err := pool.QueryRow(ctx, `
		SELECT identity.current_revision_id::text
		FROM charter_identity identity
		JOIN charter_revision revision
		  ON revision.charter_id = identity.charter_id
		WHERE revision.revision_id = $1::uuid`,
		corrected.Items[0].RevisionID,
	).Scan(&currentRevisionID); err != nil {
		t.Fatal(err)
	}
	if currentRevisionID != corrected.Items[0].RevisionID {
		t.Fatalf("current revision = %q", currentRevisionID)
	}
	unchangedCorrection := correction
	unchangedCorrection.Manifest.Documents[0].SupersedesRevisionID =
		corrected.Items[0].RevisionID
	unchanged, err := store.ImportCharterBatch(
		ctx,
		"reviewer-1",
		unchangedCorrection,
	)
	if err != nil {
		t.Fatal(err)
	}
	if unchanged.ImportID != corrected.ImportID {
		t.Fatalf(
			"unchanged correction created import %q instead of reusing %q",
			unchanged.ImportID,
			corrected.ImportID,
		)
	}
	if unchanged.Items[0].RevisionID != corrected.Items[0].RevisionID {
		t.Fatalf("unchanged correction changed revision: %#v", unchanged)
	}
	superseded, err := store.GetCharterImport(ctx, batch.ImportID)
	if err != nil {
		t.Fatal(err)
	}
	if superseded.Status != "SUPERSEDED" ||
		superseded.Items[0].Status != "SUPERSEDED" {
		t.Fatalf("superseded batch = %#v", superseded)
	}
	summaries, err := store.ListCharterImports(ctx, 10)
	if err != nil {
		t.Fatal(err)
	}
	foundSuperseded := false
	foundCorrected := false
	var correctedCurrent, previousHistorical bool
	for _, summary := range summaries {
		if summary.ImportID == batch.ImportID {
			foundSuperseded = summary.Status == "SUPERSEDED"
		}
		if summary.ImportID == corrected.ImportID {
			foundCorrected = summary.Status == "PARSED"
		}
		for _, material := range summary.Materials {
			if material.CharterID != corrected.Items[0].CharterID {
				continue
			}
			if material.RevisionID == corrected.Items[0].RevisionID &&
				material.IsCurrent {
				correctedCurrent = true
			}
			if material.RevisionID == batch.Items[0].RevisionID &&
				!material.IsCurrent {
				previousHistorical = true
			}
		}
	}
	if !foundSuperseded || !foundCorrected {
		t.Fatalf("summaries = %#v", summaries)
	}
	if !correctedCurrent || !previousHistorical {
		t.Fatalf("material history = %#v", summaries)
	}
	metadataCorrection := correction
	metadataCorrection.Manifest.Documents[0].SupersedesRevisionID =
		corrected.Items[0].RevisionID
	metadataCorrection.Manifest.Documents[0].SourceURI =
		"https://example.edu.cn/charter-corrected"
	metadataOnly, err := store.ImportCharterBatch(
		ctx,
		"reviewer-1",
		metadataCorrection,
	)
	if err != nil {
		t.Fatal(err)
	}
	if metadataOnly.Status != "PARSED" ||
		metadataOnly.Items[0].Status != "PARSED" {
		t.Fatalf("metadata-only correction = %#v", metadataOnly)
	}
	copiedArtifacts, err := store.GetCharterParsedArtifacts(
		ctx,
		metadataOnly.Items[0].RevisionID,
	)
	if err != nil {
		t.Fatal(err)
	}
	if copiedArtifacts.Structure == nil ||
		copiedArtifacts.StructureSHA256 !=
			correctedArtifacts.StructureSHA256 {
		t.Fatalf("copied artifacts = %#v", copiedArtifacts)
	}

	partialDocument := charterManifestDocument(
		"partial-good.txt",
		"https://example.edu.cn/partial",
	)
	partialDocument.UniversityID = 1002
	partialDocument.SchoolID = "32"
	missingDocument := charterManifestDocument(
		"partial-missing.txt",
		"https://example.edu.cn/missing",
	)
	missingDocument.UniversityID = 1002
	missingDocument.SchoolID = "32"
	partial, err := store.ImportCharterBatch(ctx, "reviewer-1", CharterImportRequest{
		SourceChannel: "BULK_IMPORT",
		Actor:         "reviewer-1",
		Manifest: CharterImportManifest{
			SchemaVersion: 1,
			Documents:     []CharterManifestDocument{missingDocument, partialDocument},
		},
		Files: map[string]CharterSourceFile{
			"partial-good.txt": {
				MediaType: "text/plain",
				Content:   []byte("有效章程"),
			},
		},
	})
	if err != nil {
		t.Fatal(err)
	}
	if partial.Status != "PARTIAL" ||
		partial.Items[0].Status != "FAILED" ||
		partial.Items[0].ErrorCode != "FILE_MISSING" ||
		partial.Items[1].Status != "PARSED" {
		t.Fatalf("partial batch = %#v", partial)
	}
	if _, err := store.StartCharterExtraction(
		ctx,
		"reviewer-1",
		partial.ImportID,
	); err == nil {
		t.Fatal("解析失败项不应被当作可重试的模型抽取失败")
	}
	emptyDocument := charterManifestDocument(
		"empty-body.html",
		"https://example.edu.cn/empty-body",
	)
	emptyDocument.UniversityID = 1003
	emptyDocument.SchoolID = "33"
	emptyBatch, err := store.ImportCharterBatch(
		ctx,
		"reviewer-1",
		CharterImportRequest{
			SourceChannel: "MANUAL_UPLOAD",
			Actor:         "reviewer-1",
			Manifest: CharterImportManifest{
				SchemaVersion: 1,
				Documents:     []CharterManifestDocument{emptyDocument},
			},
			Files: map[string]CharterSourceFile{
				"empty-body.html": {
					MediaType: "text/html",
					Content: []byte(
						"<html><body><header>测试大学</header></body></html>",
					),
				},
			},
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	if emptyBatch.Items[0].Status != "PARSED" {
		t.Fatalf("empty body batch = %#v", emptyBatch)
	}
	if _, err := store.StartCharterExtraction(
		ctx,
		"reviewer-1",
		emptyBatch.ImportID,
	); err == nil {
		t.Fatal("EMPTY_BODY must block starting extraction")
	}

	if _, err := pool.Exec(ctx, `
		UPDATE charter_import_batch
		SET status = 'PARTIAL'
		WHERE import_id = $1`,
		partial.ImportID,
	); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, `
		UPDATE charter_import_item
		SET status = 'REVIEW_READY', error_code = '', error_message = ''
		WHERE import_id = $1 AND item_index = 1`,
		partial.ImportID,
	); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, `
		UPDATE charter_revision
		SET status = 'REVIEW_READY'
		WHERE revision_id = $1::uuid`,
		partial.Items[1].RevisionID,
	); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, `
		UPDATE charter_import_item
		SET revision_id = $2::uuid, status = 'FAILED',
		    error_code = 'EXTRACTION_FAILED',
		    error_message = 'temporary provider error'
		WHERE import_id = $1 AND item_index = 0`,
		partial.ImportID,
		batch.Items[0].RevisionID,
	); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, `
		UPDATE charter_revision
		SET status = 'FAILED'
		WHERE revision_id = $1::uuid`,
		batch.Items[0].RevisionID,
	); err != nil {
		t.Fatal(err)
	}
	retried, err := store.StartCharterExtraction(
		ctx,
		"reviewer-1",
		partial.ImportID,
	)
	if err != nil {
		t.Fatal(err)
	}
	if retried.Status != "EXTRACTING" ||
		retried.Items[0].Status != "EXTRACTING" ||
		retried.Items[0].ErrorMessage != "" ||
		retried.Items[1].Status != "REVIEW_READY" {
		t.Fatalf("retried batch = %#v", retried)
	}

	singleRetryDocument := partialDocument
	singleRetryDocument.ApplicationYear = 2026
	singleRetryDocument.SourceURI = "https://example.edu.cn/retry-all-failed"
	singleRetryDocument.FileName = "retry-all-failed.txt"
	allFailed, err := store.ImportCharterBatch(
		ctx,
		"reviewer-1",
		CharterImportRequest{
			SourceChannel: "MANUAL_UPLOAD",
			Actor:         "reviewer-1",
			Manifest: CharterImportManifest{
				SchemaVersion: 1,
				Documents: []CharterManifestDocument{
					singleRetryDocument,
				},
			},
			Files: map[string]CharterSourceFile{
				"retry-all-failed.txt": {
					MediaType: "text/plain",
					Content:   []byte("有效期章程重试"),
				},
			},
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	if allFailed.Status != "PARSED" ||
		allFailed.Items[0].Status != "PARSED" {
		t.Fatalf("all-failed retry fixture = %#v", allFailed)
	}
	if _, err := pool.Exec(ctx, `
		UPDATE charter_import_batch
		SET status = 'FAILED'
		WHERE import_id = $1`,
		allFailed.ImportID,
	); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, `
		UPDATE charter_import_item
		SET status = 'FAILED',
		    error_code = 'EXTRACTION_FAILED',
		    error_message = 'temporary provider error'
		WHERE import_id = $1`,
		allFailed.ImportID,
	); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, `
		UPDATE charter_revision
		SET status = 'FAILED'
		WHERE revision_id = $1::uuid`,
		allFailed.Items[0].RevisionID,
	); err != nil {
		t.Fatal(err)
	}
	retriedAllFailed, err := store.StartCharterExtraction(
		ctx,
		"reviewer-1",
		allFailed.ImportID,
	)
	if err != nil {
		t.Fatalf("retry all-failed extraction: %v", err)
	}
	if retriedAllFailed.Status != "EXTRACTING" ||
		retriedAllFailed.Items[0].Status != "EXTRACTING" ||
		retriedAllFailed.Items[0].ErrorMessage != "" {
		t.Fatalf("retried all-failed batch = %#v", retriedAllFailed)
	}

	legacyDuplicateImportID := "charter_import_ffffffffffffffff"
	if _, err := pool.Exec(ctx, `
		INSERT INTO charter_import_batch (
			import_id, source_channel, manifest_sha256,
			status, created_by, created_at
		) VALUES (
			$1, 'MANUAL_UPLOAD', $2, 'PARSED', 'reviewer-1',
			NOW() + INTERVAL '1 day'
		)`,
		legacyDuplicateImportID,
		strings.Repeat("f", 64),
	); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, `
		INSERT INTO charter_import_item (
			import_id, item_index, revision_id, file_name, status
		) VALUES ($1, 0, $2::uuid, 'charter.txt', 'PARSED')`,
		legacyDuplicateImportID,
		corrected.Items[0].RevisionID,
	); err != nil {
		t.Fatal(err)
	}
	summaries, err = store.ListCharterImports(ctx, 20)
	if err != nil {
		t.Fatal(err)
	}
	var correctedVisible, legacyVisible bool
	for _, summary := range summaries {
		correctedVisible = correctedVisible ||
			summary.ImportID == corrected.ImportID
		legacyVisible = legacyVisible ||
			summary.ImportID == legacyDuplicateImportID
	}
	if correctedVisible || !legacyVisible {
		t.Fatalf(
			"duplicate revision should show only latest import: %#v",
			summaries,
		)
	}
}
