//go:build integration

package gateway

import (
	"context"
	"os"
	"strings"
	"testing"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5/pgxpool"
)

func TestPostgresAdminReportsCheckpointBackedExtractionProgress(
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

	releaseID := "rel_checkpoint_progress_" + uuid.NewString()[:8]
	revisionID := uuid.NewString()
	batchID := uuid.NewString()
	contentFailureUnitID := "rsu_" +
		strings.Repeat("0", 20) + "0001"
	contentFailureClauseGroupID := "rsg_" +
		strings.Repeat("0", 20) + "0001"
	var universityID int64
	var charterID string
	if err := pool.QueryRow(ctx, `
		INSERT INTO university (school_id, name, province)
		VALUES ($1, '检查点进度测试大学', '湖南')
		RETURNING id`,
		"cp-"+uuid.NewString()[:8],
	).Scan(&universityID); err != nil {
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
	if _, err := pool.Exec(ctx, `
		INSERT INTO charter_revision (
			revision_id, charter_id, revision_number,
			university_id, school_id, application_year,
			title, provinces, categories, batches,
			acquired_at, acquired_method, effective_from,
			file_uri, file_sha256, file_size, media_type,
			provenance_status, status, created_by
		) VALUES (
			$1::uuid, $2::uuid, 1, $3, $4, 2025,
			'检查点进度测试章程', ARRAY['湖南'], ARRAY['物理类'],
			ARRAY['本科批'], NOW(), 'TEST', CURRENT_DATE,
			'test://checkpoint-progress', $5, 1, 'text/plain',
			'SOURCE_DECLARED', 'EXTRACTING', 'test'
		)`,
		revisionID,
		charterID,
		universityID,
		"school-"+uuid.NewString()[:8],
		strings.Repeat("a", 64),
	); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, `
		INSERT INTO release (
			release_id, status, manifest, manifest_sha256
		) VALUES ($1, 'STAGING', '{}'::jsonb, $2)`,
		releaseID,
		strings.Repeat("b", 64),
	); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, `
		INSERT INTO rule_extraction_batch (
			batch_id, source_snapshot_sha256,
			status, prompt_template_key, prompt_template_version,
			response_schema_key, response_schema_version,
			model_id, created_by, created_at
		) VALUES (
			$1::uuid, $2,
			'EXTRACTING', 'm8_rule_extract_units', 'v5',
			'm8_rule_extract_units_v4', 'v1',
			'deepseek-v4-pro', 'test', NOW() - INTERVAL '65 seconds'
		)`,
		batchID,
		strings.Repeat("c", 64),
	); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, `
		INSERT INTO rule_extraction_batch_plan (
			batch_id, source_revision_id, identity_sha256,
			context_sha256, total_batches, total_units
		) VALUES (
			$1::uuid, $2::uuid, $3, $4, 2, 24
		)`,
		batchID,
		revisionID,
		strings.Repeat("d", 64),
		strings.Repeat("e", 64),
	); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, `
		INSERT INTO rule_extraction_batch_checkpoint (
			batch_id, initial_batch_index, source_revision_id,
			extraction_version, source_snapshot_sha256,
			prompt_key, prompt_version, schema_key, schema_version,
			model_id, extraction_skill_sha256,
			rollout_policy_version, unitization_version,
			hard_cue_inventory_version, max_units_per_request,
			context_sha256, unit_ids, unit_ids_sha256,
			outcomes, candidates, attempt_count,
			recovery_path, checkpoint_sha256
		) VALUES (
			$1::uuid, 0, $2::uuid,
			'source-unit-v3', $3,
			'm8_rule_extract_units', 'v5',
			'm8_rule_extract_units_v4', 'v1',
			'deepseek-v4-pro', $4,
			'policy-v1', 'source-units-v5',
			'hard-cues-v4', 12,
			$5, $6, $7,
			jsonb_build_array(
				jsonb_build_object(
					'unit_id', $9::text,
					'disposition', 'UNSUPPORTED',
					'failure_code', 'RULE_MODEL_SCHEMA_REJECTED'
				)
			),
			'[]'::jsonb, 3,
			'[]'::jsonb, $8
		)`,
		batchID,
		revisionID,
		strings.Repeat("c", 64),
		strings.Repeat("f", 64),
		strings.Repeat("e", 64),
		[]string{
			contentFailureUnitID, "u02", "u03", "u04", "u05", "u06",
			"u07", "u08", "u09", "u10", "u11", "u12",
		},
		strings.Repeat("1", 64),
		strings.Repeat("2", 64),
		contentFailureUnitID,
	); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, `
		INSERT INTO rule_source_unit (
			batch_id, doc_id, revision_id, unit_id, clause_group_id,
			ordinal, source_section, start_offset, end_offset,
			text_content, text_sha256, unit_type, unit_role,
			hard_cue, hard_cue_kinds, unitization_version,
			hard_cue_inventory_version
		) VALUES (
			$1::uuid, 'doc-checkpoint-progress', $2::uuid, $3,
			$4, 0, '测试条款', 0, 4,
			'test', $5, 'ARTICLE', 'BODY',
			FALSE, ARRAY[]::text[], 'source-units-v5',
			'hard-cues-v4'
		)`,
		batchID,
		revisionID,
		contentFailureUnitID,
		contentFailureClauseGroupID,
		strings.Repeat("9", 64),
	); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, `
		INSERT INTO rule_source_unit_disposition (
			batch_id, unit_id, disposition, disposition_source,
			rationale, decided_by, failure_code, failure_message,
			attempt_count, split_depth
		) VALUES (
			$1::uuid, $2, 'UNSUPPORTED', 'MODEL_SOURCE_UNIT_V1',
			'模型结构校验失败', 'rule-extraction-worker',
			'RULE_MODEL_SCHEMA_REJECTED', 'schema rejected', 1, 1
		)`,
		batchID,
		contentFailureUnitID,
	); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, `
		INSERT INTO rule_extraction_batch_progress (
			batch_id, state, recovery_count,
			last_failure_code, last_failure_message, retryable,
			active_call_count
		) VALUES (
			$1::uuid, 'RECOVERING', 2,
			'RULE_MODEL_SCHEMA_REJECTED', 'schema rejected', FALSE,
			2
		)`,
		batchID,
	); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		_, _ = pool.Exec(context.Background(), `
			DELETE FROM rule_extraction_batch WHERE batch_id = $1::uuid`,
			batchID,
		)
		_, _ = pool.Exec(context.Background(), `
			DELETE FROM release WHERE release_id = $1`, releaseID)
		_, _ = pool.Exec(context.Background(), `
			DELETE FROM charter_revision WHERE revision_id = $1::uuid`,
			revisionID)
		_, _ = pool.Exec(context.Background(), `
			DELETE FROM charter_identity WHERE charter_id = $1::uuid`,
			charterID)
		_, _ = pool.Exec(context.Background(), `
			DELETE FROM university WHERE id = $1`, universityID)
	})

	admin := &PostgresAdmin{pool: pool}
	batches, err := admin.ListBatches(
		ctx,
		"EXTRACTING",
		100,
		0,
	)
	if err != nil {
		t.Fatal(err)
	}
	var initialListed *AdminBatch
	for index := range batches {
		if batches[index].BatchID == batchID {
			initialListed = &batches[index]
			break
		}
	}
	if initialListed == nil {
		t.Fatalf("batch %s not found in %#v", batchID, batches)
	}
	batch := *initialListed
	if batch.CompletedBatchCount != 1 ||
		batch.TotalBatchCount != 2 ||
		batch.ProcessedUnitCount != 12 ||
		batch.TotalUnitCount != 24 ||
		batch.ElapsedSeconds < 65 ||
		batch.ProgressState != "RECOVERING" ||
		batch.RecoveryCount != 2 ||
		batch.Retryable ||
		batch.LastFailureCode != "RULE_MODEL_SCHEMA_REJECTED" ||
		batch.ContentFailureCount != 1 ||
		batch.ActiveCallCount != 2 {
		t.Fatalf("progress = %#v", batch)
	}

	loaded, _, err := admin.GetBatch(ctx, batchID)
	if err != nil {
		t.Fatal(err)
	}
	if loaded.CompletedBatchCount != 1 ||
		loaded.TotalBatchCount != 2 ||
		loaded.ProcessedUnitCount != 12 ||
		loaded.TotalUnitCount != 24 ||
		loaded.ElapsedSeconds < 65 ||
		loaded.ProgressState != "RECOVERING" ||
		loaded.RecoveryCount != 2 ||
		loaded.Retryable ||
		loaded.ContentFailureCount != 1 ||
		loaded.ActiveCallCount != 2 {
		t.Fatalf("loaded progress = %#v", loaded)
	}

	if _, err := pool.Exec(ctx, `
		UPDATE rule_extraction_batch_progress
		SET state = 'INFRASTRUCTURE_FAILURE',
		    last_failure_code = 'RULE_MODEL_UNAVAILABLE',
		    last_failure_message = 'provider unavailable',
		    retryable = TRUE,
		    updated_at = clock_timestamp()
		WHERE batch_id = $1::uuid`,
		batchID,
	); err != nil {
		t.Fatal(err)
	}
	infrastructure, _, err := admin.GetBatch(ctx, batchID)
	if err != nil {
		t.Fatal(err)
	}
	if infrastructure.ProgressState != "INFRASTRUCTURE_FAILURE" ||
		!infrastructure.Retryable ||
		infrastructure.LastFailureCode != "RULE_MODEL_UNAVAILABLE" {
		t.Fatalf("infrastructure progress = %#v", infrastructure)
	}

	if _, err := pool.Exec(ctx, `
		UPDATE rule_extraction_batch
		SET status = 'REVIEW_READY', completed_at = NOW()
		WHERE batch_id = $1::uuid`,
		batchID,
	); err != nil {
		t.Fatal(err)
	}
	contentFailureBatches, err := admin.ListBatches(
		ctx,
		"REVIEW_READY",
		100,
		0,
	)
	if err != nil {
		t.Fatal(err)
	}
	var contentFailureListed *AdminBatch
	for index := range contentFailureBatches {
		if contentFailureBatches[index].BatchID == batchID {
			contentFailureListed = &contentFailureBatches[index]
			break
		}
	}
	if contentFailureListed == nil ||
		contentFailureListed.ProgressState != "CONTENT_FAILURE" ||
		contentFailureListed.ProcessedUnitCount != 24 ||
		contentFailureListed.TotalUnitCount != 24 {
		t.Fatalf(
			"content failure listed progress = %#v",
			contentFailureListed,
		)
	}
	contentFailure, _, err := admin.GetBatch(ctx, batchID)
	if err != nil {
		t.Fatal(err)
	}
	if contentFailure.ProgressState != "CONTENT_FAILURE" ||
		contentFailure.Retryable ||
		contentFailure.ContentFailureCount != 1 ||
		contentFailure.ProcessedUnitCount != 24 ||
		contentFailure.TotalUnitCount != 24 {
		t.Fatalf("content failure progress = %#v", contentFailure)
	}

	if _, err := pool.Exec(ctx, `
		UPDATE rule_source_unit_disposition
		SET disposition = 'RULE',
		    rationale = '确定性体检规则已恢复',
		    failure_code = '',
		    failure_message = ''
		WHERE batch_id = $1::uuid AND unit_id = $2`,
		batchID,
		contentFailureUnitID,
	); err != nil {
		t.Fatal(err)
	}
	recovered, _, err := admin.GetBatch(ctx, batchID)
	if err != nil {
		t.Fatal(err)
	}
	if recovered.ProgressState != "COMPLETED" ||
		recovered.ContentFailureCount != 0 ||
		recovered.ProcessedUnitCount != 24 ||
		recovered.TotalUnitCount != 24 {
		t.Fatalf("recovered batch progress = %#v", recovered)
	}
	recoveredBatches, err := admin.ListBatches(
		ctx,
		"REVIEW_READY",
		100,
		0,
	)
	if err != nil {
		t.Fatal(err)
	}
	var recoveredListed *AdminBatch
	for index := range recoveredBatches {
		if recoveredBatches[index].BatchID == batchID {
			recoveredListed = &recoveredBatches[index]
			break
		}
	}
	if recoveredListed == nil ||
		recoveredListed.ProgressState != "COMPLETED" ||
		recoveredListed.ContentFailureCount != 0 {
		t.Fatalf("recovered listed progress = %#v", recoveredListed)
	}
}
