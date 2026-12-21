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

func TestGlobalHealthPrerequisiteLoadsSharedPolicyDetails(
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

	suffix := strings.ReplaceAll(uuid.NewString(), "-", "")[:12]
	identityID := "test_global_health_" + suffix
	revisionID := "policy_revision_" + uuid.NewString()
	clauseID := "policy_clause_" + uuid.NewString()
	policyText := "1、严重心脏病、心肌病、高血压病。"
	if _, err := tx.Exec(ctx, `
		INSERT INTO shared_policy_document (
			policy_identity_id, canonical_title, document_number,
			issuers, jurisdiction, aliases
		) VALUES (
			$1, '普通高等学校招生体检工作指导意见', '教学〔2003〕3号',
			ARRAY['教育部','卫生部','中国残疾人联合会'], '全国',
			ARRAY['指导意见','教学〔2003〕3号']
		)`,
		identityID,
	); err != nil {
		t.Fatal(err)
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO policy_doc (
			id, title, issuer, effective_year, region, source_uri,
			document_type, issuer_type, issuer_id, content_sha256,
			policy_identity_id, revision_label, document_number, issuers,
			official_url, user_facing_url, backup_url, full_text,
			review_status, reviewed_by, reviewed_at
		) VALUES (
			$1, '普通高等学校招生体检工作指导意见', '教育部', 2003, '全国',
			'http://www.moe.gov.cn/example', 'physical_exam', 'national',
			$2, $3, $2, 'test-v1', '教学〔2003〕3号',
			ARRAY['教育部','卫生部','中国残疾人联合会'],
			'http://www.moe.gov.cn/example',
			'https://yz.chsi.com.cn/example',
			'https://www.sceea.cn/example', $4, 'ACTIVE',
			'test-reviewer', NOW()
		)`,
		revisionID,
		identityID,
		strings.Repeat("a", 64),
		policyText,
	); err != nil {
		t.Fatal(err)
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO shared_policy_clause (
			policy_clause_id, policy_revision_id, clause_path,
			ordinal, heading, text, char_start, char_end,
			content_sha256
		) VALUES (
			$1, $2, 'article-1/item-1', 1, '', $3, 0, 22, $4
		)`,
		clauseID,
		revisionID,
		policyText,
		strings.Repeat("b", 64),
	); err != nil {
		t.Fatal(err)
	}

	var universityID int64
	if err := tx.QueryRow(ctx, `
		INSERT INTO university (school_id, name, province)
		VALUES ($1, $2, '湖南')
		RETURNING id`,
		"ghp-"+suffix,
		"全局健康前置测试大学-"+suffix,
	).Scan(&universityID); err != nil {
		t.Fatal(err)
	}
	charterID := uuid.NewString()
	revisionIDCharter := uuid.NewString()
	batchID := uuid.NewString()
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
			'全局健康前置测试章程', ARRAY['湖南'], ARRAY['物理类'],
			ARRAY['本科批'], NOW(), 'TEST', CURRENT_DATE,
			'test://global-health-prerequisite', $5, 1, 'text/plain',
			'SOURCE_DECLARED', 'REVIEW_READY', 'integration-test'
		)`,
		revisionIDCharter,
		charterID,
		universityID,
		"ghp-school-"+suffix,
		strings.Repeat("c", 64),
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
			$1::uuid, $2, 'REVIEW_READY', 'test', 'v4', 'test', 'v1',
			'test-model', 'integration-test', 'SOURCE_UNIT_COVERAGE_V1'
		)`,
		batchID,
		strings.Repeat("d", 64),
	); err != nil {
		t.Fatal(err)
	}
	unitID := "rsu_" + strings.ReplaceAll(uuid.NewString(), "-", "")[:24]
	secondUnitID := "rsu_" +
		strings.ReplaceAll(uuid.NewString(), "-", "")[:24]
	groupID := "rsg_" + strings.ReplaceAll(uuid.NewString(), "-", "")[:24]
	docID := "charter:" + revisionIDCharter
	sourceText := "第一条 健康要求\n" + policyText
	if _, err := tx.Exec(ctx, `
		INSERT INTO rule_source_unit (
			batch_id, doc_id, revision_id, unit_id, clause_group_id,
			ordinal, source_section, start_offset, end_offset,
			text_content, text_sha256, unit_type, unit_role,
			hard_cue, hard_cue_kinds, unitization_version,
			hard_cue_inventory_version, structure_block_id,
			parse_structure_sha256, quality_policy_version
		) VALUES (
			$1::uuid, $2, $3::uuid, $4, $5, 0, '第一条 健康要求',
			0, $6, $7, $8, 'ARTICLE', 'BODY',
			TRUE, ARRAY['PHYSICAL_EXAM'], 'source-units-v5',
			'hard-cues-v4', '', NULL, ''
		)`,
		batchID,
		docID,
		revisionIDCharter,
		unitID,
		groupID,
		len([]rune(sourceText)),
		sourceText,
		testSHA256(sourceText),
	); err != nil {
		t.Fatal(err)
	}
	secondSourceText := "第二条 结核病例外。"
	if _, err := tx.Exec(ctx, `
		INSERT INTO rule_source_unit (
			batch_id, doc_id, revision_id, unit_id, clause_group_id,
			ordinal, source_section, start_offset, end_offset,
			text_content, text_sha256, unit_type, unit_role,
			hard_cue, hard_cue_kinds, unitization_version,
			hard_cue_inventory_version, structure_block_id,
			parse_structure_sha256, quality_policy_version
		) VALUES (
			$1::uuid, $2, $3::uuid, $4, $5, 1, '第一条 健康要求',
			0, $6, $7, $8, 'ITEM', 'BODY',
			TRUE, ARRAY['PHYSICAL_EXAM'], 'source-units-v5',
			'hard-cues-v4', '', NULL, ''
		)`,
		batchID,
		docID,
		revisionIDCharter,
		secondUnitID,
		groupID,
		len([]rune(secondSourceText)),
		secondSourceText,
		testSHA256(secondSourceText),
	); err != nil {
		t.Fatal(err)
	}
	prerequisiteID := uuid.NewString()
	if _, err := tx.Exec(ctx, `
		INSERT INTO global_health_prerequisite (
			prerequisite_id, batch_id, doc_id, revision_id,
			prerequisite_key, source_text, source_text_sha256,
			policy_identity_id, policy_revision_id, policy_clause_id,
			revision_sha256, clause_sha256, match_method,
			match_error_code, match_error_message,
			scope_kind, review_status, reviewed_by, reviewed_at
		) VALUES (
			$1::uuid, $2::uuid, $3, $4::uuid,
			$5, $6, $7, $8, $9, $10,
			$11, $12, 'DETERMINISTIC_EXACT_CLAUSE_TEXT',
			'', '', 'NATIONAL_BASELINE', 'VERIFIED',
			'deterministic-policy-match', NOW()
		)`,
		prerequisiteID,
		batchID,
		docID,
		revisionIDCharter,
		"ghp_"+strings.ReplaceAll(uuid.NewString(), "-", "")[:24],
		sourceText,
		testSHA256(sourceText),
		identityID,
		revisionID,
		clauseID,
		strings.Repeat("a", 64),
		strings.Repeat("b", 64),
	); err != nil {
		t.Fatal(err)
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO global_health_prerequisite_source_unit (
			batch_id, prerequisite_id, unit_id
		) VALUES ($1::uuid, $2::uuid, $3)`,
		batchID,
		prerequisiteID,
		unitID,
	); err != nil {
		t.Fatal(err)
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO global_health_prerequisite_source_unit (
			batch_id, prerequisite_id, unit_id
		) VALUES ($1::uuid, $2::uuid, $3)`,
		batchID,
		prerequisiteID,
		secondUnitID,
	); err != nil {
		t.Fatal(err)
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO global_health_prerequisite_evidence (
			batch_id, prerequisite_id, ordinal, source_unit_id,
			quote, start_offset, end_offset, quote_sha256,
			source_unit_sha256, evidence_role
		) VALUES (
			$1::uuid, $2::uuid, 0, $3, $4, 0, $5, $6, $7, 'SOURCE_UNIT'
		)`,
		batchID,
		prerequisiteID,
		unitID,
		sourceText,
		len([]rune(sourceText)),
		testSHA256(sourceText),
		testSHA256(sourceText),
	); err != nil {
		t.Fatal(err)
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO global_health_prerequisite_evidence (
			batch_id, prerequisite_id, ordinal, source_unit_id,
			quote, start_offset, end_offset, quote_sha256,
			source_unit_sha256, evidence_role
		) VALUES (
			$1::uuid, $2::uuid, 1, $3, $4, 0, $5, $6, $6, 'SOURCE_UNIT'
		)`,
		batchID,
		prerequisiteID,
		secondUnitID,
		secondSourceText,
		len([]rune(secondSourceText)),
		testSHA256(secondSourceText),
	); err != nil {
		t.Fatal(err)
	}

	items, err := loadCharterGlobalHealthPrerequisites(
		ctx,
		tx,
		batchID,
		docID,
	)
	if err != nil {
		t.Fatal(err)
	}
	if len(items) != 1 {
		t.Fatalf("items = %#v", items)
	}
	if items[0].ScopeKind != "NATIONAL_BASELINE" {
		t.Fatalf("scope kind = %q", items[0].ScopeKind)
	}
	if items[0].DependencyStatus != "CURRENT" {
		t.Fatalf("dependency status = %q", items[0].DependencyStatus)
	}
	item := items[0]
	if item.PolicyIdentityID != identityID ||
		item.PolicyRevisionID != revisionID ||
		item.PolicyClauseID != clauseID ||
		item.ClausePath != "article-1/item-1" ||
		item.ReviewStatus != "VERIFIED" ||
		item.RevisionStatus != "ACTIVE" ||
		item.SourceUnitID != unitID ||
		len(item.SourceUnitIDs) != 2 ||
		item.SourceUnitIDs[0] != unitID ||
		item.SourceUnitIDs[1] != secondUnitID ||
		item.SourceText != sourceText ||
		len(item.Evidence) != 2 ||
		item.Evidence[0].Quote != sourceText ||
		item.Evidence[1].Quote != secondSourceText {
		t.Fatalf("item = %#v", item)
	}

	nextRevisionID := "policy_revision_" + uuid.NewString()
	if _, err := tx.Exec(ctx, `
		UPDATE policy_doc
		SET review_status = 'SUPERSEDED'
		WHERE id = $1`,
		revisionID,
	); err != nil {
		t.Fatal(err)
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO policy_doc (
			id, title, issuer, effective_year, region, source_uri,
			document_type, issuer_type, issuer_id, content_sha256,
			policy_identity_id, revision_label, document_number, issuers,
			official_url, user_facing_url, backup_url, full_text,
			review_status, reviewed_by, reviewed_at
		) VALUES (
			$1, '普通高等学校招生体检工作指导意见', '教育部', 2003, '全国',
			'http://www.moe.gov.cn/example-v2', 'physical_exam', 'national',
			$2, $3, $2, 'test-v2', '教学〔2003〕3号',
			ARRAY['教育部','卫生部','中国残疾人联合会'],
			'http://www.moe.gov.cn/example-v2',
			'https://yz.chsi.com.cn/example-v2',
			'https://www.sceea.cn/example-v2', $4, 'ACTIVE',
			'test-reviewer', NOW()
		)`,
		nextRevisionID,
		identityID,
		strings.Repeat("e", 64),
		policyText,
	); err != nil {
		t.Fatal(err)
	}

	staleItems, err := loadCharterGlobalHealthPrerequisites(
		ctx,
		tx,
		batchID,
		docID,
	)
	if err != nil {
		t.Fatal(err)
	}
	if len(staleItems) != 1 {
		t.Fatalf("stale items = %#v", staleItems)
	}
	if staleItems[0].PolicyRevisionID != revisionID ||
		staleItems[0].DependencyStatus != "STALE" ||
		staleItems[0].RevisionStatus != "SUPERSEDED" ||
		staleItems[0].ClausePath != "article-1/item-1" {
		t.Fatalf("stale item = %#v", staleItems[0])
	}
}
