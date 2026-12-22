//go:build integration

package gateway

import (
	"context"
	"fmt"
	"os"
	"strings"
	"testing"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5/pgxpool"
)

func TestPostgresCharterImportReportsPerFileExtractionProgress(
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

	importID := "charter_import_" + strings.ReplaceAll(
		uuid.NewString(),
		"-",
		"",
	)[:16]
	releaseID := "rel_charter_progress_" + uuid.NewString()[:8]
	ruleBatchID := uuid.NewString()
	retiredBatchID := uuid.NewString()
	contentFailureUnitID := "rsu_" +
		strings.Repeat("0", 20) + "0003"
	contentFailureClauseGroupID := "rsg_" +
		strings.Repeat("0", 20) + "0003"
	universityIDs := make([]int64, 4)
	charterIDs := make([]string, 4)
	revisionIDs := make([]string, 4)
	revisionStatuses := []string{
		"EXTRACTING",
		"REVIEW_READY",
		"REVIEW_READY",
		"EXTRACTING",
	}
	for index := range revisionIDs {
		if err := pool.QueryRow(ctx, `
			INSERT INTO university (school_id, name, province)
			VALUES ($1, $2, '湖南')
			RETURNING id`,
			fmt.Sprintf("progress-%d-%s", index, uuid.NewString()[:8]),
			fmt.Sprintf("进度测试大学%d", index+1),
		).Scan(&universityIDs[index]); err != nil {
			t.Fatal(err)
		}
		if err := pool.QueryRow(ctx, `
			INSERT INTO charter_identity (
				university_id, application_year, document_type
			) VALUES ($1, 2025, 'charter')
			RETURNING charter_id::text`,
			universityIDs[index],
		).Scan(&charterIDs[index]); err != nil {
			t.Fatal(err)
		}
		revisionIDs[index] = uuid.NewString()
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
				$5, ARRAY['湖南'], ARRAY['物理类'], ARRAY['本科批'],
				NOW(), 'TEST', CURRENT_DATE,
				$6, $7, 1, 'text/plain',
				'SOURCE_DECLARED', $8, 'test'
			)`,
			revisionIDs[index],
			charterIDs[index],
			universityIDs[index],
			fmt.Sprintf("school-%d", index),
			fmt.Sprintf("进度测试章程%d", index+1),
			fmt.Sprintf("test://progress/%d", index),
			strings.Repeat(
				fmt.Sprintf("%x", index+1),
				64,
			),
			revisionStatuses[index],
		); err != nil {
			t.Fatal(err)
		}
	}
	if _, err := pool.Exec(ctx, `
		INSERT INTO charter_import_batch (
			import_id, source_channel, manifest_sha256,
			status, created_by
		) VALUES ($1, 'BULK_IMPORT', $2, 'EXTRACTING', 'test')`,
		importID,
		strings.Repeat("a", 64),
	); err != nil {
		t.Fatal(err)
	}
	for index, revisionID := range revisionIDs {
		status := "EXTRACTING"
		if revisionStatuses[index] == "REVIEW_READY" {
			status = "REVIEW_READY"
		}
		if _, err := pool.Exec(ctx, `
			INSERT INTO charter_import_item (
				import_id, item_index, revision_id, file_name, status
			) VALUES ($1, $2, $3::uuid, $4, $5)`,
			importID,
			index,
			revisionID,
			fmt.Sprintf("charter-%d.txt", index+1),
			status,
		); err != nil {
			t.Fatal(err)
		}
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
			model_id, created_by
		) VALUES (
			$1::uuid, $2,
			'EXTRACTING', 'm8_rule_extract_units', 'v5',
			'm8_rule_extract_units_v4', 'v1',
			'deepseek-v4-pro', 'test'
		)`,
		ruleBatchID,
		strings.Repeat("c", 64),
	); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, `
		INSERT INTO rule_extraction_batch (
			batch_id, source_snapshot_sha256,
			status, prompt_template_key, prompt_template_version,
			response_schema_key, response_schema_version,
			model_id, created_by, completed_at
		) VALUES (
			$1::uuid, $2,
			'REVIEW_READY', 'm8_rule_extract_units', 'v5',
			'm8_rule_extract_units_v4', 'v1',
			'deepseek-v4-pro', 'test', NOW()
		)`,
		retiredBatchID,
		strings.Repeat("c", 64),
	); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, `
		INSERT INTO rule_extraction_batch_plan (
			batch_id, source_revision_id, identity_sha256,
			context_sha256, total_batches, total_units
		) VALUES (
			$1::uuid, $2::uuid, $3, $4, 1, 1
		)`,
		retiredBatchID,
		revisionIDs[3],
		strings.Repeat("d", 64),
		strings.Repeat("e", 64),
	); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		_, _ = pool.Exec(context.Background(), `
			DELETE FROM charter_import_batch WHERE import_id = $1`,
			importID,
		)
		_, _ = pool.Exec(context.Background(), `
			DELETE FROM rule_extraction_batch WHERE batch_id = $1::uuid`,
			ruleBatchID,
		)
		_, _ = pool.Exec(context.Background(), `
			DELETE FROM rule_extraction_batch WHERE batch_id = $1::uuid`,
			retiredBatchID,
		)
		_, _ = pool.Exec(context.Background(), `
			DELETE FROM release WHERE release_id = $1`,
			releaseID,
		)
		for _, revisionID := range revisionIDs {
			_, _ = pool.Exec(context.Background(), `
				DELETE FROM charter_revision WHERE revision_id = $1::uuid`,
				revisionID,
			)
		}
		for _, charterID := range charterIDs {
			_, _ = pool.Exec(context.Background(), `
				DELETE FROM charter_identity WHERE charter_id = $1::uuid`,
				charterID,
			)
		}
		for _, universityID := range universityIDs {
			_, _ = pool.Exec(context.Background(), `
				DELETE FROM university WHERE id = $1`,
				universityID,
			)
		}
	})

	type planFixture struct {
		revisionIndex int
		totalBatches  int
		totalUnits    int
		completed     int
		unitsPerBatch int
		contentError  string
	}
	plans := []planFixture{
		{
			revisionIndex: 0,
			totalBatches:  2,
			totalUnits:    20,
			completed:     1,
			unitsPerBatch: 10,
		},
		{
			revisionIndex: 1,
			totalBatches:  3,
			totalUnits:    30,
			completed:     3,
			unitsPerBatch: 10,
		},
		{
			revisionIndex: 2,
			totalBatches:  2,
			totalUnits:    16,
			completed:     2,
			unitsPerBatch: 8,
			contentError:  "RULE_MODEL_SCHEMA_REJECTED",
		},
	}
	nextCheckpointIndex := 0
	for _, plan := range plans {
		revisionID := revisionIDs[plan.revisionIndex]
		if _, err := pool.Exec(ctx, `
			INSERT INTO rule_extraction_batch_plan (
				batch_id, source_revision_id, identity_sha256,
				context_sha256, total_batches, total_units
			) VALUES (
				$1::uuid, $2::uuid, $3, $4, $5, $6
			)`,
			ruleBatchID,
			revisionID,
			strings.Repeat("d", 64),
			strings.Repeat("e", 64),
			plan.totalBatches,
			plan.totalUnits,
		); err != nil {
			t.Fatal(err)
		}
		for checkpointIndex := 0; checkpointIndex < plan.completed; checkpointIndex++ {
			globalCheckpointIndex := nextCheckpointIndex
			nextCheckpointIndex++
			unitIDs := make([]string, plan.unitsPerBatch)
			for unitIndex := range unitIDs {
				unitIDs[unitIndex] = fmt.Sprintf(
					"r%d-c%d-u%02d",
					plan.revisionIndex,
					checkpointIndex,
					unitIndex+1,
				)
			}
			if plan.contentError != "" && checkpointIndex == 0 {
				unitIDs[0] = contentFailureUnitID
			}
			outcomes := `[]`
			if plan.contentError != "" && checkpointIndex == 0 {
				outcomes = `[{"unit_id":"` +
					unitIDs[0] +
					`","disposition":"UNSUPPORTED","failure_code":"` +
					plan.contentError +
					`"}]`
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
					$1::uuid, $2, $3::uuid,
					'source-unit-v3', $4,
					'm8_rule_extract_units', 'v5',
					'm8_rule_extract_units_v4', 'v1',
					'deepseek-v4-pro', $5,
					'policy-v1', 'source-units-v5',
					'hard-cues-v4', 12,
					$6, $7, $8,
					$9::jsonb, '[]'::jsonb, 1,
					'[]'::jsonb, $10
				)`,
				ruleBatchID,
				globalCheckpointIndex,
				revisionID,
				strings.Repeat("c", 64),
				strings.Repeat("f", 64),
				strings.Repeat("e", 64),
				unitIDs,
				strings.Repeat(
					fmt.Sprintf("%x", globalCheckpointIndex+1),
					64,
				),
				outcomes,
				strings.Repeat(
					fmt.Sprintf("%x", globalCheckpointIndex+1),
					64,
				),
			); err != nil {
				t.Fatal(err)
			}
			if plan.contentError != "" && checkpointIndex == 0 {
				if _, err := pool.Exec(ctx, `
					INSERT INTO rule_source_unit (
						batch_id, doc_id, revision_id, unit_id,
						clause_group_id, ordinal, source_section,
						start_offset, end_offset, text_content,
						text_sha256, unit_type, unit_role, hard_cue,
						hard_cue_kinds, unitization_version,
						hard_cue_inventory_version
					) VALUES (
						$1::uuid, 'doc-progress-content-failure',
						$2::uuid, $3, $4, 0, '测试条款', 0, 4,
						'test', $5, 'ARTICLE', 'BODY',
						FALSE, ARRAY[]::text[], 'source-units-v5',
						'hard-cues-v4'
					)`,
					ruleBatchID,
					revisionID,
					contentFailureUnitID,
					contentFailureClauseGroupID,
					strings.Repeat("9", 64),
				); err != nil {
					t.Fatal(err)
				}
				if _, err := pool.Exec(ctx, `
					INSERT INTO rule_source_unit_disposition (
						batch_id, unit_id, disposition,
						disposition_source, rationale, decided_by,
						failure_code, failure_message,
						attempt_count, split_depth
					) VALUES (
						$1::uuid, $2, 'UNSUPPORTED',
						'MODEL_SOURCE_UNIT_V1', '模型结构校验失败',
						'rule-extraction-worker', $3,
						'schema rejected', 1, 1
					)`,
					ruleBatchID,
					contentFailureUnitID,
					plan.contentError,
				); err != nil {
					t.Fatal(err)
				}
			}
		}
	}
	for _, revisionIndex := range []int{1, 2} {
		if _, err := pool.Exec(ctx, `
			INSERT INTO charter_processing_artifact (
				revision_id, artifact_kind, artifact_id,
				content_sha256, payload
			) VALUES (
				$1::uuid, 'RULE_EXTRACTION_BATCH', $2, $3, '{}'::jsonb
			)`,
			revisionIDs[revisionIndex],
			ruleBatchID,
			strings.Repeat("a", 64),
		); err != nil {
			t.Fatal(err)
		}
	}
	if _, err := pool.Exec(ctx, `
		INSERT INTO rule_extraction_batch_progress (
			batch_id, state, recovery_count,
			last_failure_code, last_failure_message,
			retryable, active_call_count
		) VALUES (
			$1::uuid, 'RECOVERING', 1, '', '', FALSE, 1
		)`,
		ruleBatchID,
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
	progressFor := func(items []CharterImportItem, index int) *CharterExtractionProgress {
		t.Helper()
		if items[index].ExtractionProgress == nil {
			t.Fatalf("item %d has no extraction progress: %#v", index, items[index])
		}
		return items[index].ExtractionProgress
	}

	batch, err := store.GetCharterImport(ctx, importID)
	if err != nil {
		t.Fatal(err)
	}
	if len(batch.Items) != 4 {
		t.Fatalf("items = %#v", batch.Items)
	}
	running := progressFor(batch.Items, 0)
	if running.BatchID != ruleBatchID ||
		running.ProgressState != "RECOVERING" ||
		running.CompletedBatchCount != 1 ||
		running.TotalBatchCount != 2 ||
		running.ProcessedUnitCount != 10 ||
		running.TotalUnitCount != 20 ||
		running.Retryable {
		t.Fatalf("running progress = %#v", running)
	}
	completed := progressFor(batch.Items, 1)
	if completed.BatchID != ruleBatchID ||
		completed.ProgressState != "COMPLETED" ||
		completed.CompletedBatchCount != 3 ||
		completed.TotalBatchCount != 3 ||
		completed.ProcessedUnitCount != 30 ||
		completed.TotalUnitCount != 30 ||
		completed.FailureCode != "" {
		t.Fatalf("completed progress = %#v", completed)
	}
	contentFailure := progressFor(batch.Items, 2)
	if contentFailure.ProgressState != "CONTENT_FAILURE" ||
		contentFailure.FailureCode != "RULE_MODEL_SCHEMA_REJECTED" ||
		contentFailure.CompletedBatchCount != 2 ||
		contentFailure.ProcessedUnitCount != 16 {
		t.Fatalf("content failure progress = %#v", contentFailure)
	}
	waiting := progressFor(batch.Items, 3)
	if waiting.BatchID != "" ||
		waiting.ProgressState != "WAITING" ||
		waiting.CompletedBatchCount != 0 ||
		waiting.TotalBatchCount != 0 {
		t.Fatalf("waiting progress = %#v", waiting)
	}

	if _, err := pool.Exec(ctx, `
		UPDATE rule_extraction_batch_progress
		SET state = 'INFRASTRUCTURE_FAILURE',
		    retryable = TRUE,
		    last_failure_code = 'RULE_MODEL_UNAVAILABLE',
		    last_failure_message = 'model unavailable'
		WHERE batch_id = $1::uuid`,
		ruleBatchID,
	); err != nil {
		t.Fatal(err)
	}
	batch, err = store.GetCharterImport(ctx, importID)
	if err != nil {
		t.Fatal(err)
	}
	interrupted := progressFor(batch.Items, 0)
	if interrupted.ProgressState != "INFRASTRUCTURE_FAILURE" ||
		!interrupted.Retryable ||
		interrupted.FailureCode != "RULE_MODEL_UNAVAILABLE" {
		t.Fatalf("interrupted progress = %#v", interrupted)
	}
	if progressFor(batch.Items, 1).ProgressState != "COMPLETED" {
		t.Fatalf(
			"completed file changed during another file interruption: %#v",
			progressFor(batch.Items, 1),
		)
	}
	if progressFor(batch.Items, 2).ProgressState != "CONTENT_FAILURE" {
		t.Fatalf(
			"content failure changed during another file interruption: %#v",
			progressFor(batch.Items, 2),
		)
	}
	if progressFor(batch.Items, 3).ProgressState != "WAITING" {
		t.Fatalf(
			"waiting file changed during another file interruption: %#v",
			progressFor(batch.Items, 3),
		)
	}

	if _, err := pool.Exec(ctx, `
		UPDATE rule_source_unit_disposition
		SET disposition = 'RULE',
		    rationale = '确定性体检规则已恢复',
		    failure_code = '',
		    failure_message = ''
		WHERE batch_id = $1::uuid AND unit_id = $2`,
		ruleBatchID,
		contentFailureUnitID,
	); err != nil {
		t.Fatal(err)
	}
	batch, err = store.GetCharterImport(ctx, importID)
	if err != nil {
		t.Fatal(err)
	}
	recovered := progressFor(batch.Items, 2)
	if recovered.ProgressState != "COMPLETED" ||
		recovered.FailureCode != "" {
		t.Fatalf("recovered content failure progress = %#v", recovered)
	}
}
