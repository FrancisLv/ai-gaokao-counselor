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

func TestPostgresCharterRuleReviewSourceUnitReturnsPrefilterSafeSkipTrace(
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

	var universityID int64
	if err := pool.QueryRow(ctx, `
		INSERT INTO university (school_id, name, province)
		VALUES ($1, '预筛追溯测试大学', '湖南')
		RETURNING id`,
		"pf-"+uuid.NewString()[:8],
	).Scan(&universityID); err != nil {
		t.Fatal(err)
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
	revisionID := uuid.NewString()
	releaseID := "rel-prefilter-trace-" + uuid.NewString()[:8]
	attestationID := "chre_prefilter_" + uuid.NewString()[:24]
	evalAttestationID := "chre_eval_" + uuid.NewString()[:24]
	shadowReviewID := "chre_shadow_" + uuid.NewString()[:24]
	sourceSnapshot := testSHA256("source-" + uuid.NewString())
	if _, err := pool.Exec(ctx, `
		INSERT INTO charter_revision (
			revision_id, charter_id, revision_number, university_id,
			school_id, application_year, title, provinces, categories,
			batches, acquired_at, acquired_method, effective_from,
			file_uri, file_sha256, file_size, media_type,
			provenance_status, status, created_by
		) VALUES (
			$1::uuid, $2::uuid, 1, $3, $4, 2025,
			'预筛追溯测试章程', ARRAY['湖南'], ARRAY['物理类'],
			ARRAY['本科批'], NOW(), 'TEST', CURRENT_DATE,
			'test://prefilter-trace', $5, 1, 'text/plain',
			'SOURCE_DECLARED', 'REVIEW_READY', 'test'
		)`,
		revisionID,
		charterID,
		universityID,
		"pf-school-"+uuid.NewString()[:8],
		strings.Repeat("a", 64),
	); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, `
		INSERT INTO release (
			release_id, status, manifest, manifest_sha256
		) VALUES ($1, 'STAGING', '{}'::jsonb, $2)`,
		releaseID, strings.Repeat("b", 64),
	); err != nil {
		t.Fatal(err)
	}
	var batchID string
	if err := pool.QueryRow(ctx, `
		INSERT INTO rule_extraction_batch (
			release_id, source_snapshot_sha256, status,
			prompt_template_key, prompt_template_version,
			response_schema_key, response_schema_version,
			model_id, created_by, extraction_contract_version
		) VALUES (
			$1, $2, 'REVIEW_READY', 'm8_rule_extract_units', 'v5',
			'm8_rule_extract_units_v4', 'v1', 'deepseek-v4-pro',
			'test', 'SOURCE_UNIT_COVERAGE_V1'
		)
		RETURNING batch_id::text`,
		releaseID,
		sourceSnapshot,
	).Scan(&batchID); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, `
		INSERT INTO charter_rule_extraction_eval_attestation (
			eval_attestation_id, report_sha256, dataset_version,
			dataset_sha256, owner_status, gate_status,
			report, persisted_by
		) VALUES (
			$1, $2, 'golden-v1', $3, 'SIGNED_OFF', 'PASS',
			'{}'::jsonb, 'test'
		)`,
		evalAttestationID,
		testSHA256("eval-report-"+uuid.NewString()),
		testSHA256("dataset-"+uuid.NewString()),
	); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, `
		INSERT INTO charter_rule_extraction_shadow_attestation (
			shadow_review_id, batch_id, report_sha256, diff_sha256,
			source_snapshot_sha256, model_mode, real_batch,
			review_status, critical_diff_dispositions, report,
			reviewed_by
		) VALUES (
			$1, $2::uuid, $3, $4, $5, 'GOVERNED_MODEL', TRUE,
			'PASS', '[]'::jsonb, '{}'::jsonb, 'test'
		)`,
		shadowReviewID,
		batchID,
		testSHA256("shadow-report-"+uuid.NewString()),
		testSHA256("shadow-diff-"+uuid.NewString()),
		sourceSnapshot,
	); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, `
		INSERT INTO charter_rule_extraction_prefilter_attestation (
			attestation_id, prefilter_version, prompt_version,
			schema_version, route_version, dataset_version,
			dataset_sha256, source_snapshot_sha256, report_sha256,
			zero_miss, shadow_consistent, false_safe_skip_count,
			missed_rule_count, missed_evidence_count, gate_status,
			report, verified_by, eval_attestation_id,
			shadow_review_id
		) VALUES (
			$1, 'prefilter-v1', 'v1', 'v1', 'route-v1', 'golden-v1',
			$2, $3, $4, TRUE, TRUE, 0, 0, 0, 'PASS',
			'{}'::jsonb, 'test', $5, $6
		)`,
		attestationID,
		testSHA256("dataset-"+uuid.NewString()),
		sourceSnapshot,
		testSHA256("report-"+uuid.NewString()),
		evalAttestationID,
		shadowReviewID,
	); err != nil {
		t.Fatal(err)
	}
	unitID := "rsu_" + strings.Repeat("1", 24)
	groupID := "rsg_" + strings.Repeat("2", 24)
	docID := "charter:" + revisionID
	text := "第一条 学校地址\n学校地址位于长沙市。"
	if _, err := pool.Exec(ctx, `
		INSERT INTO rule_source_unit (
			batch_id, doc_id, revision_id, unit_id, clause_group_id,
			ordinal, source_section, start_offset, end_offset,
			text_content, text_sha256, unit_type, unit_role,
			hard_cue, hard_cue_kinds, unitization_version,
			hard_cue_inventory_version, structure_block_id,
			parse_structure_sha256, quality_policy_version
		) VALUES (
			$1::uuid, $2, $3::uuid, $4, $5, 0,
			'第一章 总则 > 第一条 学校地址', 0, $6, $7, $8,
			'ARTICLE', 'BODY', FALSE, ARRAY[]::text[],
			'source-units-v5', 'hard-cues-v4', $9, $10, $11
		)`,
		batchID,
		docID,
		revisionID,
		unitID,
		groupID,
		len([]rune(text)),
		text,
		strings.Repeat("f", 64),
		"pblk_"+strings.Repeat("3", 24),
		strings.Repeat("4", 64),
		CharterParseQualityPolicyVersion,
	); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, `
		INSERT INTO rule_source_unit_disposition (
			batch_id, unit_id, disposition, disposition_source,
			rationale, decided_by
		) VALUES (
			$1::uuid, $2, 'NOT_RELEVANT', 'PREFILTER_SAFE_SKIP_V1',
			'预筛安全跳过：NO_ELIGIBILITY_CONTENT',
			'rule-extraction-worker'
		)`,
		batchID, unitID,
	); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, `
		INSERT INTO rule_extraction_prefilter_observation (
			batch_id, unit_id, prefilter_policy_version,
			prefilter_mode, prefilter_version,
			prefilter_attestation_id, proposed_route,
			effective_route, confidence, reason_code,
			safe_skip_eligible, effective_reason
		) VALUES (
			$1::uuid, $2, 'policy-enabled', 'ENABLED',
			'prefilter-v1', $3, 'SAFE_SKIP', 'SAFE_SKIP',
			0.99, 'NO_ELIGIBILITY_CONTENT', TRUE, ''
		)`,
		batchID, unitID, attestationID,
	); err != nil {
		t.Fatal(err)
	}

	units, _, err := loadCharterRuleReviewSourceUnits(
		ctx,
		pool,
		batchID,
		docID,
	)
	if err != nil {
		t.Fatal(err)
	}
	if len(units) != 1 {
		t.Fatalf("source units = %#v", units)
	}
	unit := units[0]
	if unit.Disposition != "NOT_RELEVANT" ||
		unit.DispositionSource != "PREFILTER_SAFE_SKIP_V1" ||
		unit.PrefilterMode != "ENABLED" ||
		unit.PrefilterPolicyVersion != "policy-enabled" ||
		unit.PrefilterVersion != "prefilter-v1" ||
		unit.PrefilterAttestationID != attestationID ||
		unit.PrefilterEffectiveRoute != "SAFE_SKIP" ||
		!unit.PrefilterSafeSkipEligible {
		t.Fatalf("unit = %#v", unit)
	}
}
