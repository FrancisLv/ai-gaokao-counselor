//go:build integration

package gateway

import (
	"context"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5/pgxpool"
)

func TestPublishedCharterRevisionUpdatesMaterialListStatus(t *testing.T) {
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

	suffix := strings.ReplaceAll(uuid.NewString(), "-", "")[:16]
	importID := "charter_import_" + suffix
	charterID := uuid.NewString()
	revisionID := uuid.NewString()
	var universityID int64
	if err := pool.QueryRow(ctx, `
		INSERT INTO university (school_id, name, province)
		VALUES ($1, $2, '湖南')
		RETURNING id`,
		"ps-"+suffix,
		"发布状态测试大学-"+suffix,
	).Scan(&universityID); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, `
		INSERT INTO charter_identity (
			charter_id, university_id, application_year, document_type
		) VALUES ($1::uuid, $2, 2025, 'charter')`,
		charterID,
		universityID,
	); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, `
		INSERT INTO charter_revision (
			revision_id, charter_id, revision_number, university_id,
			school_id, application_year, title, provinces, categories,
			batches, acquired_at, acquired_method, effective_from,
			file_uri, file_sha256, file_size, media_type,
			provenance_status, status, created_by
		) VALUES (
			$1::uuid, $2::uuid, 1, $3, $4, 2025,
			$5, ARRAY['湖南'], ARRAY['物理类'], ARRAY['本科批'],
			NOW(), 'TEST', CURRENT_DATE,
			'test://publish-material-status', $6, 1, 'text/plain',
			'SOURCE_DECLARED', 'REVIEW_READY', 'integration-test'
		)`,
		revisionID,
		charterID,
		universityID,
		"publish-school-"+suffix,
		"发布状态测试章程",
		strings.Repeat("a", 64),
	); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, `
		UPDATE charter_identity
		SET current_revision_id = $1::uuid
		WHERE charter_id = $2::uuid`,
		revisionID,
		charterID,
	); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, `
		INSERT INTO charter_import_batch (
			import_id, source_channel, manifest_sha256,
			status, created_by
		) VALUES ($1, 'MANUAL_UPLOAD', $2, 'REVIEW_READY', 'integration-test')`,
		importID,
		strings.Repeat("b", 64),
	); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, `
		INSERT INTO charter_import_item (
			import_id, item_index, revision_id, file_name, status
		) VALUES ($1, 0, $2::uuid, 'charter.txt', 'REVIEW_READY')`,
		importID,
		revisionID,
	); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		_, _ = pool.Exec(context.Background(), `
			UPDATE charter_identity
			SET current_revision_id = NULL
			WHERE charter_id = $1::uuid`,
			charterID,
		)
		_, _ = pool.Exec(context.Background(), `
			DELETE FROM charter_import_batch
			WHERE import_id = $1`,
			importID,
		)
		_, _ = pool.Exec(context.Background(), `
			DELETE FROM charter_revision
			WHERE revision_id = $1::uuid`,
			revisionID,
		)
		_, _ = pool.Exec(context.Background(), `
			DELETE FROM charter_identity
			WHERE charter_id = $1::uuid`,
			charterID,
		)
		_, _ = pool.Exec(context.Background(), `
			DELETE FROM university
			WHERE id = $1`,
			universityID,
		)
	})

	tx, err := pool.Begin(ctx)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = tx.Rollback(context.Background()) })
	if err := markCharterRevisionPublished(
		ctx,
		tx,
		"charter:"+revisionID,
	); err != nil {
		t.Fatal(err)
	}
	if err := tx.Commit(ctx); err != nil {
		t.Fatal(err)
	}

	var revisionStatus string
	if err := pool.QueryRow(ctx, `
		SELECT status
		FROM charter_revision
		WHERE revision_id = $1::uuid`,
		revisionID,
	).Scan(&revisionStatus); err != nil {
		t.Fatal(err)
	}
	if revisionStatus != "PUBLISHED" {
		t.Fatalf("revision status = %q, want PUBLISHED", revisionStatus)
	}

	store := &PostgresCharterImports{pool: pool}
	batches, err := store.ListCharterImports(ctx, 200)
	if err != nil {
		t.Fatal(err)
	}
	var matched *CharterImportBatchSummary
	for index := range batches {
		if batches[index].ImportID == importID {
			matched = &batches[index]
			break
		}
	}
	if matched == nil {
		t.Fatalf("material batch %s was not listed", importID)
	}
	if matched.Status != "PUBLISHED" {
		t.Fatalf("batch status = %q, want PUBLISHED", matched.Status)
	}
	if len(matched.Materials) != 1 ||
		matched.Materials[0].Status != "PUBLISHED" {
		t.Fatalf("materials = %#v, want PUBLISHED", matched.Materials)
	}
}

func TestPublishedCharterMaterialStatusMigrationBackfillsExistingRows(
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

	tx, err := pool.Begin(ctx)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = tx.Rollback(context.Background()) })

	suffix := strings.ReplaceAll(uuid.NewString(), "-", "")[:16]
	importID := "charter_import_" + suffix
	charterID := uuid.NewString()
	revisionID := uuid.NewString()
	batchID := uuid.NewString()
	var universityID int64
	if err := tx.QueryRow(ctx, `
		INSERT INTO university (school_id, name, province)
		VALUES ($1, $2, '湖南')
		RETURNING id`,
		"ms-"+suffix,
		"迁移回填测试大学-"+suffix,
	).Scan(&universityID); err != nil {
		t.Fatal(err)
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO charter_identity (
			charter_id, university_id, application_year, document_type
		) VALUES ($1::uuid, $2, 2025, 'charter')`,
		charterID,
		universityID,
	); err != nil {
		t.Fatal(err)
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO charter_revision (
			revision_id, charter_id, revision_number, university_id,
			school_id, application_year, title, provinces, categories,
			batches, acquired_at, acquired_method, effective_from,
			file_uri, file_sha256, file_size, media_type,
			provenance_status, status, created_by
		) VALUES (
			$1::uuid, $2::uuid, 1, $3, $4, 2025,
			'迁移回填测试章程', ARRAY['湖南'], ARRAY['物理类'], ARRAY['本科批'],
			NOW(), 'TEST', CURRENT_DATE,
			'test://migration-backfill', $5, 1, 'text/plain',
			'SOURCE_DECLARED', 'REVIEW_READY', 'integration-test'
		)`,
		revisionID,
		charterID,
		universityID,
		"ms-school-"+suffix,
		strings.Repeat("c", 64),
	); err != nil {
		t.Fatal(err)
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO charter_import_batch (
			import_id, source_channel, manifest_sha256,
			status, created_by
		) VALUES ($1, 'MANUAL_UPLOAD', $2, 'REVIEW_READY', 'integration-test')`,
		importID,
		strings.Repeat("d", 64),
	); err != nil {
		t.Fatal(err)
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO charter_import_item (
			import_id, item_index, revision_id, file_name, status
		) VALUES ($1, 0, $2::uuid, 'charter.txt', 'REVIEW_READY')`,
		importID,
		revisionID,
	); err != nil {
		t.Fatal(err)
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO rule_extraction_batch (
			batch_id, source_snapshot_sha256, status,
			prompt_template_key, prompt_template_version,
			response_schema_key, response_schema_version,
			model_id, created_by, extraction_contract_version
		) VALUES (
			$1::uuid, $2, 'REVIEW_READY',
			'test', 'v1', 'test', 'v1',
			'test-model', 'integration-test', 'SOURCE_UNIT_COVERAGE_V1'
		)`,
		batchID,
		strings.Repeat("e", 64),
	); err != nil {
		t.Fatal(err)
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO charter_rule_set (
			rule_set_id, batch_id, doc_id, revision, status,
			selected_provinces, rule_count, rules_sha256,
			source_snapshot_sha256, approved_by
		) VALUES (
			$1::uuid, $2::uuid, $3, 1, 'PUBLISHED',
			ARRAY['湖南'], 1, $4, $5, 'integration-test'
		)`,
		uuid.NewString(),
		batchID,
		"charter:"+revisionID,
		strings.Repeat("f", 64),
		strings.Repeat("e", 64),
	); err != nil {
		t.Fatal(err)
	}

	migration, err := os.ReadFile(filepath.Join(
		"..",
		"..",
		"migrations",
		"142_publish_charter_material_status.sql",
	))
	if err != nil {
		t.Fatal(err)
	}
	if _, err := tx.Exec(ctx, string(migration)); err != nil {
		t.Fatal(err)
	}

	var revisionStatus, itemStatus, importStatus string
	if err := tx.QueryRow(ctx, `
		SELECT revision.status, item.status, batch.status
		FROM charter_revision revision
		JOIN charter_import_item item
		  ON item.revision_id = revision.revision_id
		JOIN charter_import_batch batch
		  ON batch.import_id = item.import_id
		WHERE revision.revision_id = $1::uuid`,
		revisionID,
	).Scan(&revisionStatus, &itemStatus, &importStatus); err != nil {
		t.Fatal(err)
	}
	if revisionStatus != "PUBLISHED" ||
		itemStatus != "PUBLISHED" ||
		importStatus != "PUBLISHED" {
		t.Fatalf(
			"backfilled statuses = revision:%q item:%q import:%q",
			revisionStatus,
			itemStatus,
			importStatus,
		)
	}
}
