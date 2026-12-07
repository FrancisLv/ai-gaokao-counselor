//go:build integration

package gateway

import (
	"context"
	"errors"
	"os"
	"strings"
	"testing"
	"unicode/utf8"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5/pgxpool"
)

func TestPostgresCharterRuleReviewReturnsPersistedCoverage(t *testing.T) {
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
		VALUES ($1, '覆盖读接口测试大学', '湖南')
		RETURNING id`,
		"t52-review-"+uuid.NewString()[:8],
	).Scan(&universityID); err != nil {
		t.Fatal(err)
	}
	var charterID, revisionID, batchID, candidateID string
	if err := pool.QueryRow(ctx, `
		INSERT INTO charter_identity (
			university_id, application_year, document_type
		) VALUES ($1, 2025, 'charter')
		RETURNING charter_id::text`,
		universityID,
	).Scan(&charterID); err != nil {
		t.Fatal(err)
	}
	revisionID = uuid.NewString()
	text := "第一章 录取规则\n" +
		"第一条 外语要求\n英语专业限招英语语种考生。\n" +
		"第二条 学校地址\n学校地址为湖南省长沙市。\n"
	firstUnit := "第一条 外语要求\n英语专业限招英语语种考生。"
	secondUnit := "第二条 学校地址\n学校地址为湖南省长沙市。"
	secondByteStart := strings.Index(text, secondUnit)
	secondStart := utf8.RuneCountInString(text[:secondByteStart])
	firstUnitEnd := utf8.RuneCountInString(firstUnit)
	secondEnd := secondStart + utf8.RuneCountInString(secondUnit)
	if _, err := pool.Exec(ctx, `
		INSERT INTO charter_revision (
			revision_id, charter_id, revision_number, university_id,
			school_id, application_year, title, provinces, categories,
			batches, acquired_at, acquired_method, effective_from,
			file_uri, file_sha256, file_size, media_type,
			provenance_status, status, created_by
		) VALUES (
			$1::uuid, $2::uuid, 1, $3, $4, 2025,
			'覆盖读接口测试章程', ARRAY['湖南'], ARRAY['物理类'],
			ARRAY['本科批'], NOW(), 'TEST', CURRENT_DATE,
			'test://review-coverage', $5, 1, 'text/plain',
			'SOURCE_DECLARED', 'REVIEW_READY', 'test'
		)`,
		revisionID,
		charterID,
		universityID,
		"t52-school-"+uuid.NewString()[:8],
		testSHA256(text),
	); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, `
		UPDATE charter_identity SET current_revision_id = $1::uuid
		WHERE charter_id = $2::uuid`,
		revisionID, charterID,
	); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, `
		INSERT INTO charter_processing_artifact (
			revision_id, artifact_kind, artifact_id,
			content_sha256, payload, text_content
		) VALUES (
			$1::uuid, 'PARSED_TEXT', 'parsed-text-v1',
			$2, '{}'::jsonb, $3
		)`,
		revisionID, testSHA256(text), text,
	); err != nil {
		t.Fatal(err)
	}
	releaseID := "rel-t52-review-" + uuid.NewString()[:8]
	if _, err := pool.Exec(ctx, `
		INSERT INTO release (
			release_id, status, manifest, manifest_sha256
		) VALUES ($1, 'STAGING', '{}'::jsonb, $2)`,
		releaseID, strings.Repeat("a", 64),
	); err != nil {
		t.Fatal(err)
	}
	if err := pool.QueryRow(ctx, `
		INSERT INTO rule_extraction_batch (
			release_id, source_snapshot_sha256, status,
			prompt_template_key, prompt_template_version,
			response_schema_key, response_schema_version,
			model_id, created_by, extraction_contract_version
		) VALUES (
			$1, $2, 'REVIEW_READY', 'test', 'v1', 'test', 'v1',
			'test-model', 'test', 'SOURCE_UNIT_COVERAGE_V1'
		)
		RETURNING batch_id::text`,
		releaseID, strings.Repeat("b", 64),
	).Scan(&batchID); err != nil {
		t.Fatal(err)
	}
	docID := "charter:" + revisionID
	if err := pool.QueryRow(ctx, `
		INSERT INTO rule_extraction_candidate (
			batch_id, doc_id, chunk_id, source_section,
			source_text, source_sha256, clause_classification,
			compile_status
		) VALUES (
			$1::uuid, $2, 'chunk-1', '第一章 录取规则 > 第一条 外语要求',
			$3, $4, 'HARD_REQUIREMENT', 'VALID'
		)
		RETURNING candidate_id::text`,
		batchID, docID, firstUnit, testSHA256(firstUnit),
	).Scan(&candidateID); err != nil {
		t.Fatal(err)
	}
	unitOneID := "rsu_" + strings.Repeat("1", 24)
	unitTwoID := "rsu_" + strings.Repeat("2", 24)
	groupID := "rsg_" + strings.Repeat("3", 24)
	if _, err := pool.Exec(ctx, `
		INSERT INTO rule_source_unit (
			batch_id, doc_id, revision_id, unit_id, clause_group_id,
			ordinal, source_section, start_offset, end_offset,
			text_content, text_sha256, unit_type, unit_role,
			hard_cue, hard_cue_kinds, unitization_version,
			hard_cue_inventory_version
		) VALUES
			(
				$1::uuid, $2, $3::uuid, $4, $5, 0,
				'第一章 录取规则 > 第一条 外语要求', 0, $6,
				$7, $8, 'ARTICLE', 'BODY', TRUE,
				ARRAY['LIMITED_ENROLLMENT'], 'source-units-v1',
				'hard-cues-v1'
			),
			(
				$1::uuid, $2, $3::uuid, $9, $5, 1,
				'第一章 录取规则 > 第二条 学校地址', $10, $11,
				$12, $13, 'ARTICLE', 'BODY', FALSE,
				ARRAY[]::text[], 'source-units-v1', 'hard-cues-v1'
			)`,
		batchID,
		docID,
		revisionID,
		unitOneID,
		groupID,
		firstUnitEnd,
		firstUnit,
		testSHA256(firstUnit),
		unitTwoID,
		secondStart,
		secondEnd,
		secondUnit,
		testSHA256(secondUnit),
	); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, `
		INSERT INTO rule_source_unit_disposition (
			batch_id, unit_id, disposition, disposition_source,
			rationale, decided_by
		) VALUES (
			$1::uuid, $2, 'RULE', 'LEGACY_CHUNK_CANDIDATE_EXACT_MATCH',
			'', 'rule-extraction-worker'
		)`,
		batchID, unitOneID,
	); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, `
		INSERT INTO rule_source_unit_candidate (
			batch_id, unit_id, candidate_id
		) VALUES ($1::uuid, $2, $3::uuid)`,
		batchID, unitOneID, candidateID,
	); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, `
		INSERT INTO rule_extraction_coverage (
			batch_id, doc_id, revision_id, extraction_contract_version,
			unitization_version, hard_cue_inventory_version,
			source_snapshot_sha256, unit_snapshot_sha256, ledger_sha256,
			total_units, hard_cue_units, disposed_units,
			unresolved_units, unresolved_zero_candidate_units,
			rule_units, advisory_units, not_relevant_units,
			unsupported_units, no_rule_explained_units, candidate_count
		) VALUES (
			$1::uuid, $2, $3::uuid, 'SOURCE_UNIT_COVERAGE_V1',
			'source-units-v1', 'hard-cues-v1', $4, $5, $6,
			2, 1, 1, 1, 1, 1, 0, 0, 0, 0, 1
		)`,
		batchID,
		docID,
		revisionID,
		strings.Repeat("b", 64),
		strings.Repeat("c", 64),
		strings.Repeat("d", 64),
	); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		_, _ = pool.Exec(context.Background(),
			"DELETE FROM rule_extraction_batch WHERE batch_id = $1::uuid",
			batchID,
		)
		_, _ = pool.Exec(context.Background(),
			"DELETE FROM release WHERE release_id = $1",
			releaseID,
		)
		_, _ = pool.Exec(context.Background(),
			"UPDATE charter_identity SET current_revision_id = NULL WHERE charter_id = $1::uuid",
			charterID,
		)
		_, _ = pool.Exec(context.Background(),
			"DELETE FROM charter_revision WHERE revision_id = $1::uuid",
			revisionID,
		)
		_, _ = pool.Exec(context.Background(),
			"DELETE FROM charter_identity WHERE charter_id = $1::uuid",
			charterID,
		)
		_, _ = pool.Exec(context.Background(),
			"DELETE FROM university WHERE id = $1",
			universityID,
		)
	})

	reviewerID := insertIntegrationEmployee(
		t,
		pool,
		"CoverageReviewer",
		"RULE_REVIEWER",
	)
	t.Cleanup(func() {
		_, _ = pool.Exec(context.Background(),
			"DELETE FROM employee_role WHERE employee_id = $1::uuid",
			reviewerID,
		)
		_, _ = pool.Exec(context.Background(),
			"DELETE FROM employee_account WHERE employee_id = $1::uuid",
			reviewerID,
		)
	})
	admin, err := NewPostgresAdmin(pool)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := admin.CompleteCharterRuleExtractionReview(
		ctx,
		reviewerID,
		batchID,
		docID,
	); !errors.Is(err, ErrAdminConflict) {
		t.Fatalf("complete without evidence err = %v, want conflict", err)
	}
	quote := "英语专业限招英语语种考生。"
	quoteStart := utf8.RuneCountInString(firstUnit) -
		utf8.RuneCountInString(quote)
	if _, err := pool.Exec(ctx, `
		INSERT INTO rule_evidence (
			batch_id, candidate_id, evidence_id, source_unit_id,
			quote, start_offset, end_offset, quote_sha256,
			source_unit_sha256, evidence_role, ordinal
		) VALUES (
			$1::uuid, $2::uuid, $3, $4, $5, $6, $7, $8, $9,
			'CONDITION', 0
		)`,
		batchID,
		candidateID,
		"ev_"+strings.Repeat("1", 32),
		unitOneID,
		quote,
		quoteStart,
		quoteStart+utf8.RuneCountInString(quote),
		testSHA256(quote),
		testSHA256(firstUnit),
	); err != nil {
		t.Fatal(err)
	}
	completed, err := admin.CompleteCharterRuleExtractionReview(
		ctx,
		reviewerID,
		batchID,
		docID,
	)
	if err != nil {
		t.Fatal(err)
	}
	if completed.ReviewValidity != "VALID" ||
		len(completed.Candidates) != 1 ||
		len(completed.Candidates[0].Evidence) != 1 {
		t.Fatalf("completed review = %#v", completed)
	}
	review, err := admin.GetCharterRuleReview(ctx, reviewerID, batchID, docID)
	if err != nil {
		t.Fatal(err)
	}
	if len(review.Documents) != 1 ||
		review.SelectedDocument.DocID != docID ||
		len(review.SourceUnits) != 2 ||
		review.Coverage == nil {
		t.Fatalf("review = %#v", review)
	}
	if review.SourceUnits[0].Disposition != "RULE" ||
		len(review.SourceUnits[0].CandidateIDs) != 1 ||
		review.SourceUnits[1].Disposition != "" ||
		len(review.SourceUnits[1].CandidateIDs) != 0 {
		t.Fatalf("source units = %#v", review.SourceUnits)
	}
	if review.Coverage.TotalUnits != 2 ||
		review.Coverage.UnresolvedUnits != 1 ||
		review.Coverage.UnresolvedZeroCandidateUnits != 1 {
		t.Fatalf("coverage = %#v", review.Coverage)
	}
	if _, err := pool.Exec(ctx, `
		INSERT INTO rule_evidence (
			batch_id, candidate_id, evidence_id, source_unit_id,
			quote, start_offset, end_offset, quote_sha256,
			source_unit_sha256, evidence_role, ordinal
		) VALUES (
			$1::uuid, $2::uuid, $3, $4, $5, $6, $7, $8, $9,
			'MAJOR_SCOPE', 1
		)`,
		batchID,
		candidateID,
		"ev_"+strings.Repeat("2", 32),
		unitOneID,
		quote,
		quoteStart,
		quoteStart+utf8.RuneCountInString(quote),
		testSHA256(quote),
		testSHA256(firstUnit),
	); err != nil {
		t.Fatal(err)
	}
	stale, err := admin.GetCharterRuleReview(ctx, reviewerID, batchID, docID)
	if err != nil {
		t.Fatal(err)
	}
	if stale.ReviewValidity != "STALE" ||
		!reviewHasCode(stale.ReviewBlockers, "EVIDENCE_REVIEW_STALE") {
		t.Fatalf("stale review = %#v", stale)
	}
}

func reviewHasCode(blockers []CharterRuleReviewBlocker, code string) bool {
	for _, blocker := range blockers {
		if blocker.Code == code {
			return true
		}
	}
	return false
}
