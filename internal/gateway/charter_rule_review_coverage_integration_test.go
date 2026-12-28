//go:build integration

package gateway

import (
	"context"
	"encoding/json"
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
	firstByteStart := strings.Index(text, firstUnit)
	firstStart := utf8.RuneCountInString(text[:firstByteStart])
	secondByteStart := strings.Index(text, secondUnit)
	secondStart := utf8.RuneCountInString(text[:secondByteStart])
	firstUnitEnd := firstStart + utf8.RuneCountInString(firstUnit)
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
	structure := &CharterParsedStructure{
		SchemaVersion:        ParsedStructureSchemaVersion,
		Format:               "HTML",
		Parser:               CharterParserIdentity{Name: "charter-html", Version: "2"},
		QualityPolicyVersion: CharterParseQualityPolicyVersion,
		CanonicalText:        text,
		CanonicalTextSHA256:  testSHA256(text),
		Blocks: []CharterStructureBlock{{
			BlockID:    "pblk_" + strings.Repeat("a", 24),
			Ordinal:    0,
			Kind:       CharterBlockTableRow,
			Role:       "BODY",
			Text:       firstUnit,
			StartUTF8:  0,
			EndUTF8:    len([]byte(firstUnit)),
			TextSHA256: testSHA256(firstUnit),
		}},
		Furniture: []CharterStructureFurniture{},
		Diagnostics: []CharterParseDiagnostic{{
			DiagnosticID:  "diag_" + strings.Repeat("b", 24),
			Code:          CharterDiagnosticTableRelationLost,
			Severity:      "WARNING",
			PolicyVersion: CharterParseQualityPolicyVersion,
			Details: map[string]any{
				"reason":   "ROW_INCOMPLETE",
				"table_id": "table_1",
			},
			Locators:  []CharterBlockLocator{{Page: 1, X: 72, Y: 700}},
			Quote:     firstUnit,
			StartUTF8: 0,
			EndUTF8:   len([]byte(firstUnit)),
		}},
		QualityStatus: CharterParseQualityWarning,
	}
	structurePayload, structureSHA256, err := charterStructureArtifact(structure)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, `
		INSERT INTO charter_processing_artifact (
			revision_id, artifact_kind, artifact_id,
			content_sha256, payload, text_content
		) VALUES (
			$1::uuid, 'PARSED_STRUCTURE', 'parsed-structure-v1',
			$2, $3::jsonb, $4
		)`,
		revisionID, structureSHA256, string(structurePayload), text,
	); err != nil {
		t.Fatal(err)
	}
	uncandidateRevisionID := uuid.NewString()
	uncandidateText := "第一章 总则\n第一条 本页仅用于验证无候选文档仍然可见。"
	if _, err := pool.Exec(ctx, `
		INSERT INTO charter_revision (
			revision_id, charter_id, revision_number, university_id,
			school_id, application_year, title, provinces, categories,
			batches, acquired_at, acquired_method, effective_from,
			file_uri, file_sha256, file_size, media_type,
			provenance_status, status, created_by
		) VALUES (
			$1::uuid, $2::uuid, 2, $3, $4, 2025,
			'无候选解析诊断章程', ARRAY['湖南'], ARRAY['物理类'],
			ARRAY['本科批'], NOW(), 'TEST', CURRENT_DATE,
			'test://review-uncandidate', $5, 1, 'text/plain',
			'SOURCE_DECLARED', 'REVIEW_READY', 'test'
		)`,
		uncandidateRevisionID,
		charterID,
		universityID,
		"t52-school-uncandidate-"+uuid.NewString()[:8],
		testSHA256(uncandidateText),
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
		uncandidateRevisionID, testSHA256(uncandidateText), uncandidateText,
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
	if _, err := pool.Exec(ctx, `
		INSERT INTO release_charter_revision (release_id, revision_id)
		VALUES ($1, $2::uuid), ($1, $3::uuid)`,
		releaseID, revisionID, uncandidateRevisionID,
	); err != nil {
		t.Fatal(err)
	}
	if err := pool.QueryRow(ctx, `
		INSERT INTO rule_extraction_batch (
			source_snapshot_sha256, status,
			prompt_template_key, prompt_template_version,
			response_schema_key, response_schema_version,
			model_id, created_by, extraction_contract_version
		) VALUES (
			$1, 'REVIEW_READY', 'test', 'v1', 'test', 'v1',
			'test-model', 'test', 'SOURCE_UNIT_COVERAGE_V1'
		)
		RETURNING batch_id::text`,
		strings.Repeat("b", 64),
	).Scan(&batchID); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, `
		INSERT INTO rule_extraction_batch_plan (
			batch_id, source_revision_id, identity_sha256,
			context_sha256, total_batches, total_units
		) VALUES
			($1::uuid, $2::uuid, $3, $4, 1, 2),
			($1::uuid, $5::uuid, $6, $4, 1, 0)`,
		batchID,
		revisionID,
		strings.Repeat("e", 64),
		strings.Repeat("f", 64),
		uncandidateRevisionID,
		strings.Repeat("7", 64),
	); err != nil {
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
			hard_cue_inventory_version, structure_block_id,
			parse_structure_sha256, quality_policy_version
		) VALUES
			(
				$1::uuid, $2, $3::uuid, $4, $5, 0,
				'第一章 录取规则 > 第一条 外语要求', $18, $6,
				$7, $8, 'ARTICLE', 'BODY', TRUE,
				ARRAY['LIMITED_ENROLLMENT'], 'source-units-v1',
				'hard-cues-v1', $14, $15, $16
			),
			(
				$1::uuid, $2, $3::uuid, $9, $5, 1,
				'第一章 录取规则 > 第二条 学校地址', $10, $11,
				$12, $13, 'ARTICLE', 'BODY', FALSE,
				ARRAY[]::text[], 'source-units-v1', 'hard-cues-v1',
				$17, $15, $16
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
		"pblk_"+strings.Repeat("a", 24),
		structureSHA256,
		CharterParseQualityPolicyVersion,
		"pblk_"+strings.Repeat("c", 24),
		firstStart,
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
			"DELETE FROM enrollment_plan WHERE university_id = $1 AND year = 2025",
			universityID,
		)
		_, _ = pool.Exec(context.Background(),
			"DELETE FROM rule_template WHERE university_id = $1 AND application_year = 2025",
			universityID,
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
			"DELETE FROM charter_revision WHERE revision_id = $1::uuid",
			uncandidateRevisionID,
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
	if _, err := admin.CompleteCharterRuleExtractionReview(
		ctx,
		reviewerID,
		batchID,
		docID,
	); !errors.Is(err, ErrAdminConflict) {
		t.Fatalf("parse blocking completion error = %v", err)
	}
	review, err := admin.GetCharterRuleReview(ctx, reviewerID, batchID, docID)
	if err != nil {
		t.Fatal(err)
	}
	if len(review.Documents) != 2 ||
		review.SelectedDocument.DocID != docID ||
		len(review.SourceUnits) != 2 ||
		len(review.ClauseContexts) != 2 ||
		review.Coverage == nil {
		t.Fatalf("review = %#v", review)
	}
	if review.ClauseContexts[0].LeadUnitID != unitOneID ||
		len(review.ClauseContexts[0].Members) != 1 ||
		review.ClauseContexts[1].LeadUnitID != unitTwoID ||
		len(review.ClauseContexts[1].Members) != 1 {
		t.Fatalf("clause contexts = %#v", review.ClauseContexts)
	}
	if review.ParseQuality.Status != CharterParseQualityWarning ||
		review.ParseQuality.ArtifactID != "parsed-structure-v1" ||
		review.ParseQuality.BlockingForCompletion != true ||
		review.ParseQuality.Counts.Warning != 1 ||
		len(review.ParseQuality.Diagnostics) != 1 ||
		review.ParseQuality.Diagnostics[0].Code !=
			CharterDiagnosticTableRelationLost {
		t.Fatalf("parse quality = %#v", review.ParseQuality)
	}
	uncandidateFound := false
	for _, document := range review.Documents {
		if document.DocID == "charter:"+uncandidateRevisionID {
			uncandidateFound = true
			if document.ParseQualityStatus != "LEGACY_UNAVAILABLE" {
				t.Fatalf("uncandidate document = %#v", document)
			}
		}
	}
	if !uncandidateFound {
		t.Fatalf("documents = %#v", review.Documents)
	}
	if _, err := admin.CompleteCharterRuleExtractionReview(
		ctx,
		reviewerID,
		batchID,
		docID,
	); !errors.Is(err, ErrAdminConflict) {
		t.Fatalf("completion error = %v", err)
	}
	if _, err := admin.ApproveCharterRuleSet(
		ctx,
		reviewerID,
		CharterRuleSetApprovalInput{
			BatchID:           batchID,
			DocID:             docID,
			SelectedProvinces: []string{"湖南"},
		},
	); !errors.Is(err, ErrAdminConflict) {
		t.Fatalf("approval error = %v", err)
	}
	if _, err := pool.Exec(ctx, `
		UPDATE charter_processing_artifact
		SET payload = jsonb_set(
			jsonb_set(payload, '{diagnostics}', '[]'::jsonb),
			'{quality_status}',
			'"PASS"'::jsonb
		)
		WHERE revision_id = $1::uuid
		  AND artifact_kind = 'PARSED_STRUCTURE'`,
		revisionID,
	); err != nil {
		t.Fatal(err)
	}
	if _, err := admin.CompleteCharterRuleExtractionReview(
		ctx,
		reviewerID,
		batchID,
		docID,
	); !errors.Is(err, ErrAdminConflict) {
		t.Fatalf("unresolved unit completion error = %v", err)
	}
	manualReview, err := admin.SetCharterRuleSourceUnitDisposition(
		ctx,
		reviewerID,
		CharterRuleSourceUnitDispositionInput{
			BatchID:        batchID,
			DocID:          docID,
			UnitID:         unitTwoID,
			Disposition:    "NO_RULE_EXPLAINED",
			Rationale:      "学校地址不是报考资格规则",
			IdempotencyKey: "manual-no-rule-1",
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	if manualReview.Coverage == nil ||
		manualReview.Coverage.UnresolvedUnits != 0 ||
		manualReview.Coverage.NoRuleExplainedUnits != 1 {
		t.Fatalf("manual disposition coverage = %#v", manualReview.Coverage)
	}
	advisoryID := uuid.NewString()
	if _, err := pool.Exec(ctx, `
		INSERT INTO eligibility_advisory (
			advisory_id, batch_id, doc_id, revision_id, source_unit_id,
			advisory_key, kind, condition_text, message, severity,
			scope_basis, major_names, audience_field, audience_values,
			review_status, reviewed_by, reviewed_at, review_note,
			content_sha256
		) VALUES (
			$1::uuid, $2::uuid, $3, $4::uuid, $5,
			$6, 'HEALTH', '镜片度数大于800度', '请谨慎填报。',
			'CAUTION', 'NAMED_MAJORS', ARRAY['地理科学'], NULL,
			ARRAY[]::text[], 'APPROVED', $7, clock_timestamp(),
			'测试提醒', $8
		)`,
		advisoryID,
		batchID,
		docID,
		revisionID,
		unitOneID,
		"advisory_"+strings.Repeat("3", 24),
		reviewerID,
		testSHA256("镜片度数大于800度"),
	); err != nil {
		t.Fatal(err)
	}
	reviewBeforeCompletion, err := admin.GetCharterRuleReview(
		ctx,
		reviewerID,
		batchID,
		docID,
	)
	if err != nil {
		t.Fatal(err)
	}
	if reviewBeforeCompletion.DocumentReviewStatus != "IN_REVIEW" ||
		len(reviewBeforeCompletion.Candidates) != 1 ||
		len(reviewBeforeCompletion.Candidates[0].Evidence) != 1 {
		t.Fatalf(
			"review before completion = %#v",
			reviewBeforeCompletion,
		)
	}
	ruleTemplateID := "rule_template_" + strings.Repeat("a", 24)
	if _, err := pool.Exec(ctx, `
		INSERT INTO rule_template (
			template_id, university_id, application_year,
			source_revision_id, source_chunk_id, source_sha256,
			rule_key, rule_type, expression, required_profile_fields,
			reason_code, major_selectors, source_major_names,
			source_scope_basis, created_by
		) VALUES (
			$1, $2, 2025, $3::uuid, 'chunk-1', $4,
			'english-only', 'OTHER_HARD', '{"any":true}'::jsonb,
			'[]'::jsonb, 'ENGLISH_ONLY', ARRAY[]::text[],
			ARRAY['英语','翻译'], 'NAMED_MAJORS', 'test'
		)`,
		ruleTemplateID,
		universityID,
		revisionID,
		testSHA256(firstUnit),
	); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, `
		UPDATE rule_extraction_candidate
		SET rule_template_id = $2,
		    normalized_rule = NULL
		WHERE batch_id = $1::uuid AND candidate_id = $3::uuid`,
		batchID,
		ruleTemplateID,
		candidateID,
	); err != nil {
		t.Fatal(err)
	}
	templateReview, err := admin.GetCharterRuleReview(
		ctx,
		reviewerID,
		batchID,
		docID,
	)
	if err != nil {
		t.Fatal(err)
	}
	var templateCandidate *CharterRuleReviewCandidate
	for index := range templateReview.Candidates {
		if templateReview.Candidates[index].CandidateID == candidateID {
			templateCandidate = &templateReview.Candidates[index]
			break
		}
	}
	if templateCandidate == nil {
		t.Fatal("template candidate not found")
	}
	var templateSemantic struct {
		SourceMajorNames []string `json:"source_major_names"`
	}
	if err := json.Unmarshal(
		templateCandidate.RuleTemplateSemantic,
		&templateSemantic,
	); err != nil {
		t.Fatal(err)
	}
	if strings.Join(templateSemantic.SourceMajorNames, ",") != "英语,翻译" {
		t.Fatalf(
			"rule template semantic = %#v",
			templateCandidate.RuleTemplateSemantic,
		)
	}
	if _, err := pool.Exec(ctx, `
		INSERT INTO rule_major_scope_compilation (
			batch_id, candidate_id, scope_basis, source_major_names,
			compiled_scope_status, compiled_offers, matches,
			missing_major_names, ambiguous_major_names, diagnostics,
			adapter_version, adapter_sha256, plan_snapshot_sha256,
			dependency_sha256
		) VALUES (
			$1::uuid, $2::uuid, 'NAMED_MAJORS', ARRAY['英语'],
			'COMPILED', '[]'::jsonb, '[]'::jsonb,
			ARRAY[]::text[], ARRAY[]::text[], '[]'::jsonb,
			'hunan-2025-v1', $3, $4, $5
		)`,
		batchID,
		candidateID,
		strings.Repeat("f", 64),
		strings.Repeat("1", 64),
		strings.Repeat("2", 64),
	); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, `
		INSERT INTO enrollment_plan (
			university_id, province, year, category, batch,
			university_code, university_name, major_group,
			major_code, major_name, plan_count
		) VALUES (
			$1, '湖南', 2025, '物理类', '本科批',
			't59', '覆盖读接口测试大学', '01', '01', '英语', 1
		)`,
		universityID,
	); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, `
		CREATE FUNCTION t59_fail_projection() RETURNS trigger
		LANGUAGE plpgsql AS $$
		BEGIN
			RAISE EXCEPTION 'forced projection failure';
		END
		$$;
		CREATE TRIGGER t59_fail_projection_trigger
			BEFORE INSERT ON charter_rule_projection_job
			FOR EACH ROW EXECUTE FUNCTION t59_fail_projection()`,
	); err != nil {
		t.Fatal(err)
	}
	if _, err := admin.ApproveCharterRuleSet(
		ctx,
		reviewerID,
		CharterRuleSetApprovalInput{
			BatchID:           batchID,
			DocID:             docID,
			SelectedProvinces: []string{"湖南"},
		},
	); err == nil {
		t.Fatal("approval unexpectedly succeeded when projection insert failed")
	}
	var partialApprovals int
	if err := pool.QueryRow(ctx, `
		SELECT (
			SELECT COUNT(*) FROM charter_rule_set
			WHERE batch_id = $1::uuid AND doc_id = $2
		) + (
			SELECT COUNT(*)
			FROM charter_rule_set_approval_attestation
			WHERE batch_id = $1::uuid AND doc_id = $2
		) + (
			SELECT COUNT(*)
			FROM rule_extraction_review_attestation
			WHERE batch_id = $1::uuid AND doc_id = $2
		)`,
		batchID,
		docID,
	).Scan(&partialApprovals); err != nil {
		t.Fatal(err)
	}
	if partialApprovals != 0 {
		t.Fatalf("partial approvals = %d", partialApprovals)
	}
	if _, err := pool.Exec(ctx, `
		DROP TRIGGER t59_fail_projection_trigger
		ON charter_rule_projection_job;
		DROP FUNCTION t59_fail_projection()`,
	); err != nil {
		t.Fatal(err)
	}
	approved, err := admin.ApproveCharterRuleSet(
		ctx,
		reviewerID,
		CharterRuleSetApprovalInput{
			BatchID:           batchID,
			DocID:             docID,
			SelectedProvinces: []string{"湖南"},
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	reviewAfterApproval, err := admin.GetCharterRuleReview(
		ctx,
		reviewerID,
		batchID,
		docID,
	)
	if err != nil {
		t.Fatal(err)
	}
	if reviewAfterApproval.DocumentReviewStatus != "COMPLETED" ||
		reviewAfterApproval.ReviewValidity != "VALID" {
		t.Fatalf(
			"review after composite approval = %#v",
			reviewAfterApproval,
		)
	}
	completedAgain, err := admin.CompleteCharterRuleExtractionReview(
		ctx,
		reviewerID,
		batchID,
		docID,
	)
	if err != nil {
		t.Fatal(err)
	}
	if completedAgain.ReviewValidity != "VALID" {
		t.Fatalf(
			"idempotent completion = %#v",
			completedAgain,
		)
	}
	var advisoryBindings int
	if err := pool.QueryRow(ctx, `
		SELECT COUNT(*)::int
		FROM eligibility_advisory_binding
		WHERE rule_set_id = $1::uuid`,
		approved.RuleSetID,
	).Scan(&advisoryBindings); err != nil {
		t.Fatal(err)
	}
	if advisoryBindings != 0 {
		t.Fatalf("advisory bindings = %d, want 0", advisoryBindings)
	}
	var approvalSnapshots int
	if err := pool.QueryRow(ctx, `
		SELECT COUNT(*)::int
		FROM charter_rule_set_approval_attestation
		WHERE rule_set_id = $1::uuid
		  AND source_snapshot_sha256 = $2
		  AND approval_snapshot_sha256 <> ''
		  AND coverage_stats ? 'total_units'`,
		approved.RuleSetID,
		strings.Repeat("b", 64),
	).Scan(&approvalSnapshots); err != nil {
		t.Fatal(err)
	}
	if approvalSnapshots != 1 {
		t.Fatalf("approval snapshots = %d", approvalSnapshots)
	}
	ruleSetReadiness, err := admin.GetCharterRuleSetReadiness(
		ctx,
		reviewerID,
		approved.RuleSetID,
	)
	if err != nil {
		t.Fatal(err)
	}
	if !ruleSetReadiness.ApprovalValid ||
		ruleSetReadiness.ApprovalSnapshotSHA256 == "" {
		t.Fatalf("rule set readiness = %#v", ruleSetReadiness)
	}
	provinceView, err := admin.GetCharterRuleSetProvinceView(
		ctx,
		reviewerID,
		approved.RuleSetID,
		"湖南",
	)
	if err != nil {
		t.Fatalf("rule set province view: %v", err)
	}
	if provinceView.View.RuleSetID != approved.RuleSetID ||
		provinceView.View.Province != "湖南" {
		t.Fatalf("rule set province view = %#v", provinceView.View)
	}
	var legacyBatchID string
	if err := pool.QueryRow(ctx, `
		INSERT INTO rule_extraction_batch (
			source_snapshot_sha256, status,
			prompt_template_key, prompt_template_version,
			response_schema_key, response_schema_version,
			model_id, created_by, extraction_contract_version
		) VALUES (
			$1, 'REVIEW_READY', 'legacy', 'v1', 'legacy', 'v1',
			'legacy-model', 'test', 'LEGACY_CHUNK_V1'
		)
		RETURNING batch_id::text`,
		strings.Repeat("c", 64),
	).Scan(&legacyBatchID); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		_, _ = pool.Exec(context.Background(),
			"DELETE FROM rule_extraction_batch WHERE batch_id = $1::uuid",
			legacyBatchID,
		)
	})
	if _, err := admin.CompleteCharterRuleExtractionReview(
		ctx,
		reviewerID,
		legacyBatchID,
		docID,
	); !errors.Is(err, ErrAdminConflict) {
		t.Fatalf("legacy completion error = %v", err)
	}
	if _, err := admin.ApproveCharterRuleSet(
		ctx,
		reviewerID,
		CharterRuleSetApprovalInput{
			BatchID:           legacyBatchID,
			DocID:             docID,
			SelectedProvinces: []string{"湖南"},
		},
	); !errors.Is(err, ErrAdminConflict) {
		t.Fatalf("legacy approval error = %v", err)
	}
	if review.SourceUnits[0].Disposition != "RULE" ||
		len(review.SourceUnits[0].CandidateIDs) != 1 ||
		review.SourceUnits[0].StructureBlockID !=
			"pblk_"+strings.Repeat("a", 24) ||
		review.SourceUnits[0].ParseStructureSHA256 != structureSHA256 ||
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
