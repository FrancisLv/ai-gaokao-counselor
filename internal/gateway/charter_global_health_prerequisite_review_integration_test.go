//go:build integration

package gateway

import (
	"context"
	"errors"
	"os"
	"strings"
	"testing"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5/pgxpool"
)

func TestPostgresReviewGlobalHealthPrerequisiteIsAuditable(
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

	suffix := strings.ReplaceAll(uuid.NewString(), "-", "")[:12]
	reviewerID := uuid.NewString()
	if _, err := pool.Exec(ctx, `
		INSERT INTO employee_account (
			employee_id, username, username_normalized, display_name,
			password_hash, status, totp_secret_ciphertext, last_login_at
		) VALUES (
			$1::uuid, $2, $3, '全局健康集成审核员',
			'integration-only', 'ACTIVE', decode('00', 'hex'), NOW()
		)`,
		reviewerID,
		"ghpreview"+suffix,
		"ghpreview"+suffix,
	); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, `
		INSERT INTO employee_role (employee_id, role, granted_by)
		VALUES ($1::uuid, 'RULE_REVIEWER', 'integration-test')`,
		reviewerID,
	); err != nil {
		t.Fatal(err)
	}
	var universityID int64
	if err := pool.QueryRow(ctx, `
		INSERT INTO university (school_id, name, province)
		VALUES ($1, $2, '湖南')
		RETURNING id`,
		"ghp"+suffix[:8],
		"全局健康审核测试大学-"+suffix,
	).Scan(&universityID); err != nil {
		t.Fatal(err)
	}
	charterID := uuid.NewString()
	revisionID := uuid.NewString()
	batchID := uuid.NewString()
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
			'全局健康审核测试章程', ARRAY['湖南'], ARRAY['物理类'],
			ARRAY['本科批'], NOW(), 'TEST', CURRENT_DATE,
			'test://global-health-review', $5, 1, 'text/plain',
			'SOURCE_DECLARED', 'REVIEW_READY', 'integration-test'
		)`,
		revisionID,
		charterID,
		universityID,
		"ghp"+suffix[:8],
		strings.Repeat("a", 64),
	); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, `
		INSERT INTO rule_extraction_batch (
			batch_id, source_snapshot_sha256, status,
			prompt_template_key, prompt_template_version,
			response_schema_key, response_schema_version,
			model_id, created_by, extraction_contract_version
		) VALUES (
			$1::uuid, $2, 'REVIEW_READY', 'test', 'v4', 'test', 'v1',
			'test-model', 'integration-test', 'SOURCE_UNIT_COVERAGE_V1'
		)`,
		batchID,
		strings.Repeat("b", 64),
	); err != nil {
		t.Fatal(err)
	}
	unitID := "rsu_" + strings.ReplaceAll(uuid.NewString(), "-", "")[:24]
	groupID := "rsg_" + strings.ReplaceAll(uuid.NewString(), "-", "")[:24]
	docID := "charter:" + revisionID
	unitText := "第十一条 身体健康状况\n学校自行认定的严重疾病条款。"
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
			'第十一条 身体健康状况', 0, $6, $7, $8, 'ARTICLE', 'BODY',
			TRUE, ARRAY['PHYSICAL_EXAM'], 'source-units-v5',
			'hard-cues-v4', '', NULL, ''
		)`,
		batchID,
		docID,
		revisionID,
		unitID,
		groupID,
		len([]rune(unitText)),
		unitText,
		testSHA256(unitText),
	); err != nil {
		t.Fatal(err)
	}
	prerequisiteID := uuid.NewString()
	prerequisiteKey := "ghp_" +
		strings.ReplaceAll(uuid.NewString(), "-", "")[:24]
	sourceText := "本校自行认定的其他严重疾病，学校可以不予录取。"
	if _, err := pool.Exec(ctx, `
		INSERT INTO global_health_prerequisite (
			prerequisite_id, batch_id, doc_id, revision_id,
			prerequisite_key, source_text, source_text_sha256,
			match_method, match_error_code, match_error_message,
			scope_kind, review_status
		) VALUES (
			$1::uuid, $2::uuid, $3, $4::uuid,
			$5, $6, $7,
			'UNRESOLVED', 'GLOBAL_HEALTH_POLICY_SCHOOL_SPECIFIC',
			'学校自定义疾病需要人工复核。',
			'SCHOOL_SPECIFIC', 'PENDING_REVIEW'
		)`,
		prerequisiteID,
		batchID,
		docID,
		revisionID,
		prerequisiteKey,
		sourceText,
		testSHA256(sourceText),
	); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, `
		INSERT INTO global_health_prerequisite_source_unit (
			batch_id, prerequisite_id, unit_id
		) VALUES ($1::uuid, $2::uuid, $3)`,
		batchID,
		prerequisiteID,
		unitID,
	); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, `
		INSERT INTO global_health_prerequisite_evidence (
			batch_id, prerequisite_id, ordinal, source_unit_id,
			quote, start_offset, end_offset, quote_sha256,
			source_unit_sha256, evidence_role
		) VALUES (
			$1::uuid, $2::uuid, 0, $3,
			$4, 0, $5, $6, $6, 'SOURCE_UNIT'
		)`,
		batchID,
		prerequisiteID,
		unitID,
		sourceText,
		len([]rune(sourceText)),
		testSHA256(sourceText),
	); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		cleanupCtx := context.Background()
		_, _ = pool.Exec(cleanupCtx, `
			DELETE FROM rule_extraction_batch WHERE batch_id = $1::uuid`,
			batchID,
		)
		_, _ = pool.Exec(cleanupCtx, `
			DELETE FROM charter_revision WHERE revision_id = $1::uuid`,
			revisionID,
		)
		_, _ = pool.Exec(cleanupCtx, `
			DELETE FROM charter_identity WHERE charter_id = $1::uuid`,
			charterID,
		)
		_, _ = pool.Exec(cleanupCtx, `
			DELETE FROM university WHERE id = $1`,
			universityID,
		)
		_, _ = pool.Exec(cleanupCtx, `
			DELETE FROM employee_role WHERE employee_id = $1::uuid`,
			reviewerID,
		)
		_, _ = pool.Exec(cleanupCtx, `
			DELETE FROM employee_account WHERE employee_id = $1::uuid`,
			reviewerID,
		)
	})

	admin, err := NewPostgresAdmin(pool)
	if err != nil {
		t.Fatal(err)
	}
	input := CharterGlobalHealthPrerequisiteReviewInput{
		BatchID:        batchID,
		DocID:          docID,
		PrerequisiteID: prerequisiteID,
		Decision:       "approved_school_specific",
		Rationale:      "学校自定义疾病仅保留为学校级健康前置条款，不加入全国统一基线。",
		IdempotencyKey: "global-health-review-" + prerequisiteID,
	}
	result, err := admin.ReviewCharterGlobalHealthPrerequisite(
		ctx,
		reviewerID,
		input,
	)
	if err != nil {
		t.Fatal(err)
	}
	if result.ReviewStatus != "APPROVED_SCHOOL_SPECIFIC" ||
		result.ScopeKind != "SCHOOL_SPECIFIC" ||
		result.ReviewedBy != reviewerID ||
		result.ReviewRationale != input.Rationale {
		t.Fatalf("review result = %#v", result)
	}
	replayed, err := admin.ReviewCharterGlobalHealthPrerequisite(
		ctx,
		reviewerID,
		input,
	)
	if err != nil {
		t.Fatal(err)
	}
	if replayed.ReviewStatus != result.ReviewStatus ||
		replayed.ReviewedAt != result.ReviewedAt ||
		replayed.ReviewRationale != result.ReviewRationale {
		t.Fatalf("replayed result = %#v", replayed)
	}
	conflicting := input
	conflicting.Rationale = "与首次审核不同的说明。"
	if _, err := admin.ReviewCharterGlobalHealthPrerequisite(
		ctx,
		reviewerID,
		conflicting,
	); !errors.Is(err, ErrAdminConflict) {
		t.Fatalf("conflicting idempotency err = %v", err)
	}
	var status, scopeKind, rationale, reviewedBy string
	var eventCount int
	if err := pool.QueryRow(ctx, `
		SELECT review_status, scope_kind, review_rationale, reviewed_by
		FROM global_health_prerequisite
		WHERE prerequisite_id = $1::uuid`,
		prerequisiteID,
	).Scan(
		&status,
		&scopeKind,
		&rationale,
		&reviewedBy,
	); err != nil {
		t.Fatal(err)
	}
	if err := pool.QueryRow(ctx, `
		SELECT count(*)::int
		FROM global_health_prerequisite_review_event
		WHERE prerequisite_id = $1::uuid`,
		prerequisiteID,
	).Scan(&eventCount); err != nil {
		t.Fatal(err)
	}
	if status != "APPROVED_SCHOOL_SPECIFIC" ||
		scopeKind != "SCHOOL_SPECIFIC" ||
		rationale != input.Rationale ||
		reviewedBy != reviewerID ||
		eventCount != 1 {
		t.Fatalf(
			"persisted review = status %q, scope %q, rationale %q, reviewer %q, events %d",
			status,
			scopeKind,
			rationale,
			reviewedBy,
			eventCount,
		)
	}
}
