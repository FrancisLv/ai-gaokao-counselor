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

func TestRuleBindingSamplingUsesRuleSetAndDataRevision(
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

	suffix := uuid.NewString()[:8]
	province := "抽样测试省-" + suffix
	universityID := int64(1)
	if err := pool.QueryRow(ctx, `
		INSERT INTO university (
			school_id, name, province, city
		) VALUES ($1, '规则抽样测试大学', $2, '测试市')
		RETURNING id`,
		"sampling-"+suffix,
		province,
	).Scan(&universityID); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, `
		INSERT INTO enrollment_plan (
			university_id, province, year, category, batch,
			university_code, university_name, major_group,
			major_code, major_name, plan_count
		) VALUES (
			$1, $2, 2025, '物理类', '本科批',
			$3, '规则抽样测试大学', '01',
			'16', '计算机科学与技术', 1
		)`,
		universityID,
		province,
		"SAMP"+suffix,
	); err != nil {
		t.Fatal(err)
	}
	dataRevisionID, err := ensureCurrentAdmissionDataRevision(
		ctx,
		pool,
		province,
		2025,
		"物理类",
		"本科批",
		"rule-sampling-integration",
	)
	if err != nil {
		t.Fatal(err)
	}
	batchID := uuid.NewString()
	if _, err := pool.Exec(ctx, `
		INSERT INTO rule_extraction_batch (
			batch_id, source_snapshot_sha256, status,
			prompt_template_key, prompt_template_version,
			response_schema_key, response_schema_version,
			model_id, created_by, extraction_contract_version
		) VALUES (
			$1::uuid, $2, 'REVIEW_READY',
			'test', 'v1', 'test', 'v1',
			'test', 'rule-sampling-integration',
			'SOURCE_UNIT_COVERAGE_V1'
		)`,
		batchID,
		strings.Repeat("a", 64),
	); err != nil {
		t.Fatal(err)
	}
	ruleSetID := uuid.NewString()
	if _, err := pool.Exec(ctx, `
		INSERT INTO charter_rule_set (
			rule_set_id, batch_id, doc_id, revision, status,
			selected_provinces, rule_count, rules_sha256,
			source_snapshot_sha256, approved_by
		) VALUES (
			$1::uuid, $2::uuid, 'charter:' || $3,
			1, 'REVIEW_READY', ARRAY[$4::text], 1, $5, $6,
			'rule-sampling-integration'
		)`,
		ruleSetID,
		batchID,
		uuid.NewString(),
		province,
		strings.Repeat("b", 64),
		strings.Repeat("a", 64),
	); err != nil {
		t.Fatal(err)
	}
	templateID := "rule_template_" + strings.ReplaceAll(uuid.NewString(), "-", "")[:24]
	if _, err := pool.Exec(ctx, `
		INSERT INTO rule_template (
			template_id, university_id, application_year,
			source_chunk_id, source_sha256, rule_key, rule_type,
			expression, required_profile_fields, reason_code,
			major_selectors, created_by
		) VALUES (
			$1, $2, 2025, 'chunk', $3, 'sampling-test',
			'SUBJECT_REQUIREMENT', '{}'::jsonb, '[]'::jsonb,
			'SUBJECT_REQUIRED', ARRAY['计算机科学与技术'],
			'rule-sampling-integration'
		)`,
		templateID,
		universityID,
		strings.Repeat("c", 64),
	); err != nil {
		t.Fatal(err)
	}
	bindingID := uuid.NewString()
	if _, err := pool.Exec(ctx, `
		INSERT INTO rule_template_plan_binding (
			binding_id, template_id, rule_set_id, data_revision_id,
			province, application_year, category, batch,
			status, matched_offers, quality_status, sample_status,
			projection_sha256
		) VALUES (
			$1::uuid, $2, $3::uuid, $4,
			$5, 2025, '物理类', '本科批',
			'COMPLETE',
			'[{"major_group":"01","major_code":"16","major_name":"计算机科学与技术"}]'::jsonb,
			'CLEAN', 'NOT_REQUIRED', $6
		)`,
		bindingID,
		templateID,
		ruleSetID,
		dataRevisionID,
		province,
		strings.Repeat("d", 64),
	); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		_, _ = pool.Exec(context.Background(), `
			DELETE FROM charter_rule_set WHERE rule_set_id = $1::uuid`,
			ruleSetID,
		)
		_, _ = pool.Exec(context.Background(), `
			DELETE FROM rule_extraction_batch WHERE batch_id = $1::uuid`,
			batchID,
		)
		_, _ = pool.Exec(context.Background(), `
			DELETE FROM rule_template WHERE template_id = $1`,
			templateID,
		)
		_, _ = pool.Exec(context.Background(), `
			DELETE FROM enrollment_plan WHERE university_id = $1`,
			universityID,
		)
		_, _ = pool.Exec(context.Background(), `
			DELETE FROM university WHERE id = $1`,
			universityID,
		)
		_, _ = pool.Exec(context.Background(), `
			DELETE FROM admission_data_current_revision
			WHERE province = $1`,
			province,
		)
		_, _ = pool.Exec(context.Background(), `
			DELETE FROM admission_data_revision WHERE province = $1`,
			province,
		)
	})

	reviewerID := insertIntegrationEmployee(
		t,
		pool,
		"RuleBindingSampling",
		"RULE_REVIEWER",
	)
	admin := &PostgresAdmin{pool: pool}
	summaries, err := admin.ListRuleProvinceProjectionSummaries(
		ctx,
		reviewerID,
		ruleSetID,
	)
	if err != nil {
		t.Fatal(err)
	}
	if len(summaries) != 1 ||
		summaries[0].RuleSetID != ruleSetID ||
		summaries[0].CleanCount != 1 {
		t.Fatalf("summaries = %#v", summaries)
	}
	samples, err := admin.GenerateRuleBindingSamples(
		ctx,
		reviewerID,
		RuleBindingSampleGenerationInput{
			RuleSetID:       ruleSetID,
			Province:        province,
			ApplicationYear: 2025,
			PolicyVersion:   ruleBindingSamplePolicyInitial,
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	if len(samples) != 1 ||
		samples[0].RuleSetID != ruleSetID ||
		samples[0].DataRevisionID != dataRevisionID {
		t.Fatalf("samples = %#v", samples)
	}
	reviewed, err := admin.ReviewRuleBindingSample(
		ctx,
		reviewerID,
		RuleBindingSampleReviewInput{
			SampleID: samples[0].SampleID,
			Decision: "PASSED",
			Reason:   "规则抽样测试通过",
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	if reviewed.Status != "PASSED" {
		t.Fatalf("reviewed = %#v", reviewed)
	}
}
