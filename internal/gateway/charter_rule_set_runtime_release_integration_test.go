//go:build integration

package gateway

import (
	"context"
	"errors"
	"os"
	"strings"
	"testing"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
)

func TestPrepareCharterRuntimeReleaseDoesNotCopyAdmissionData(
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

	suffix := uuid.NewString()[:8]
	var universityID int64
	if err := tx.QueryRow(ctx, `
		INSERT INTO university (
			school_id, name, province, city
		) VALUES ($1, '规则集运行发布测试大学', '湖南', '长沙')
		RETURNING id`,
		"runtime-"+suffix,
	).Scan(&universityID); err != nil {
		t.Fatal(err)
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO enrollment_plan (
			university_id, province, year, category, batch,
			university_code, university_name, major_group,
			major_code, major_name, plan_count
		) VALUES (
			$1, '湖南', 2025, '物理类', '本科批',
			$2, '规则集运行发布测试大学', '（109）',
			'16', '计算机科学与技术', 1
		)`,
		universityID,
		"RUNTIME"+suffix,
	); err != nil {
		t.Fatal(err)
	}
	dataRevisionID, err := ensureCurrentAdmissionDataRevision(
		ctx,
		tx,
		"湖南",
		2025,
		"物理类",
		"本科批",
		"runtime-release-integration",
	)
	if err != nil {
		t.Fatal(err)
	}

	batchID := uuid.NewString()
	if _, err := tx.Exec(ctx, `
		INSERT INTO rule_extraction_batch (
			batch_id, source_snapshot_sha256, status,
			prompt_template_key, prompt_template_version,
			response_schema_key, response_schema_version,
			model_id, created_by, extraction_contract_version
		) VALUES (
			$1::uuid, $2, 'REVIEW_READY',
			'test', 'v1', 'test', 'v1',
			'test', 'runtime-release-integration',
			'SOURCE_UNIT_COVERAGE_V1'
		)`,
		batchID,
		strings.Repeat("a", 64),
	); err != nil {
		t.Fatal(err)
	}
	ruleSetID := uuid.NewString()
	if _, err := tx.Exec(ctx, `
		INSERT INTO charter_rule_set (
			rule_set_id, batch_id, doc_id, revision, status,
			selected_provinces, rule_count, rules_sha256,
			source_snapshot_sha256, approved_by
		) VALUES (
			$1::uuid, $2::uuid, 'charter:' || $3,
			1, 'PUBLISHED', ARRAY['湖南'], 1, $4, $5,
			'runtime-release-integration'
		)`,
		ruleSetID,
		batchID,
		uuid.NewString(),
		strings.Repeat("b", 64),
		strings.Repeat("a", 64),
	); err != nil {
		t.Fatal(err)
	}
	templateID := "rule_template_" + strings.ReplaceAll(uuid.NewString(), "-", "")[:24]
	if _, err := tx.Exec(ctx, `
		INSERT INTO rule_template (
			template_id, university_id, application_year,
			source_chunk_id, source_sha256, rule_key, rule_type,
			expression, required_profile_fields, reason_code,
			major_selectors, created_by
		) VALUES (
			$1, $2, 2025, 'chunk', $3, 'runtime-test',
			'OTHER_HARD', '{}'::jsonb, '[]'::jsonb, 'TEST',
			ARRAY['计算机科学与技术'],
			'runtime-release-integration'
		)`,
		templateID,
		universityID,
		strings.Repeat("c", 64),
	); err != nil {
		t.Fatal(err)
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO rule_template_plan_binding (
			template_id, rule_set_id, data_revision_id,
			province, application_year, category, batch,
			status, matched_offers, quality_status
		) VALUES (
			$1, $2::uuid, $3, '湖南', 2025, '物理类', '本科批',
			'COMPLETE',
			'[{"major_group":"（109）","major_code":"16","major_name":"计算机科学与技术"}]'::jsonb,
			'CLEAN'
		)`,
		templateID,
		ruleSetID,
		dataRevisionID,
	); err != nil {
		t.Fatal(err)
	}

	priceTableVersion := "runtime-price-" + suffix
	if _, err := tx.Exec(ctx, `
		INSERT INTO llm_price_table (
			price_table_version, currency_unit, effective_at,
			exchange_rate_version, published_at
		) VALUES (
			$1, 'USD_MICRO', clock_timestamp(), $1, clock_timestamp()
		)`,
		priceTableVersion,
	); err != nil {
		t.Fatal(err)
	}
	configReleaseID := "rel_runtime_config_" + suffix
	if _, err := tx.Exec(ctx, `
		INSERT INTO release (
			release_id, status, manifest, manifest_sha256,
			published_at
		) VALUES (
			$1, 'PUBLISHED',
			'{"kind":"LLM_CONFIG"}'::jsonb,
			repeat('f', 64),
			clock_timestamp() + INTERVAL '1 day'
		)`,
		configReleaseID,
	); err != nil {
		t.Fatal(err)
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO llm_model_allowlist (
			release_id, model_id, provider, enabled
		) VALUES ($1, 'runtime-test-model', 'test', TRUE)`,
		configReleaseID,
	); err != nil {
		t.Fatal(err)
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO llm_prompt_template (
			release_id, prompt_template_key, prompt_template_version,
			system_template, template_sha256
		) VALUES (
			$1, 'runtime-test-prompt', 'v1',
			'runtime test prompt', repeat('e', 64)
		)`,
		configReleaseID,
	); err != nil {
		t.Fatal(err)
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO llm_role_route (
			release_id, role, route_version, primary_model_id,
			fallback_model_ids, max_output_tokens, timeout_ms,
			max_attempts, price_table_version,
			requires_response_schema, allowed_data_classes,
			allow_result_cache
		) VALUES (
			$1, 'runtime-test-role', 'v1', 'runtime-test-model',
			ARRAY[]::text[], 512, 1000, 2, $2,
			FALSE, ARRAY['PUBLIC_DATA']::text[], FALSE
		)`,
		configReleaseID,
		priceTableVersion,
	); err != nil {
		t.Fatal(err)
	}

	releaseID, err := prepareCharterRuntimeRelease(
		ctx,
		tx,
		ruleSetID,
		strings.Repeat("d", 64),
		strings.Repeat("a", 64),
		[]string{"湖南"},
		2025,
		"test-publisher",
	)
	if err != nil {
		t.Fatal(err)
	}
	var manifestKind, mappedRuleSet string
	var selectedScopes int
	if err := tx.QueryRow(ctx, `
		SELECT manifest->>'kind'
		FROM release
		WHERE release_id = $1`,
		releaseID,
	).Scan(&manifestKind); err != nil {
		t.Fatal(err)
	}
	if err := tx.QueryRow(ctx, `
		SELECT rule_set_id::text
		FROM release_charter_rule_set
		WHERE release_id = $1 AND rule_set_id = $2::uuid`,
		releaseID,
		ruleSetID,
	).Scan(&mappedRuleSet); err != nil {
		t.Fatal(err)
	}
	if err := tx.QueryRow(ctx, `
		SELECT COUNT(*)::int
		FROM release_scope
		WHERE release_id = $1
		  AND province = '湖南'
		  AND application_year = 2025`,
		releaseID,
	).Scan(&selectedScopes); err != nil {
		t.Fatal(err)
	}
	var admissionReleaseColumns int
	if err := tx.QueryRow(ctx, `
		SELECT COUNT(*)::int
		FROM information_schema.columns
		WHERE table_schema = 'public'
		  AND table_name = 'enrollment_plan'
		  AND column_name = 'release_id'`,
	).Scan(&admissionReleaseColumns); err != nil {
		t.Fatal(err)
	}
	if manifestKind != "RULE_SET_RUNTIME" ||
		mappedRuleSet != ruleSetID ||
		selectedScopes != 1 ||
		admissionReleaseColumns != 0 {
		t.Fatalf(
			"runtime release mismatch: kind=%q rule_set=%q scopes=%d admission_release_columns=%d",
			manifestKind,
			mappedRuleSet,
			selectedScopes,
			admissionReleaseColumns,
		)
	}
	var copiedAllowlists, copiedRoutes, copiedPrompts int
	if err := tx.QueryRow(ctx, `
		SELECT
			(SELECT COUNT(*) FROM llm_model_allowlist
			 WHERE release_id = $1
			   AND model_id = 'runtime-test-model'),
			(SELECT COUNT(*) FROM llm_role_route
			 WHERE release_id = $1
			   AND role = 'runtime-test-role'),
			(SELECT COUNT(*) FROM llm_prompt_template
			 WHERE release_id = $1
			   AND prompt_template_key = 'runtime-test-prompt')`,
		releaseID,
	).Scan(
		&copiedAllowlists,
		&copiedRoutes,
		&copiedPrompts,
	); err != nil {
		t.Fatal(err)
	}
	if copiedAllowlists != 1 || copiedRoutes != 1 || copiedPrompts != 1 {
		t.Fatalf(
			"runtime configuration was not inherited: allowlists=%d routes=%d prompts=%d",
			copiedAllowlists,
			copiedRoutes,
			copiedPrompts,
		)
	}
	if _, err := tx.Exec(ctx, `
		UPDATE release
		SET status = 'PUBLISHED',
		    published_at = clock_timestamp()
		WHERE release_id = $1`,
		releaseID,
	); err != nil {
		t.Fatal(err)
	}
	if _, err := tx.Exec(ctx, `
		UPDATE charter_rule_set
		SET status = 'REVIEW_READY'
		WHERE rule_set_id = $1::uuid`,
		ruleSetID,
	); err != nil {
		t.Fatal(err)
	}
	republishedReleaseID, err := prepareCharterRuntimeRelease(
		ctx,
		tx,
		ruleSetID,
		strings.Repeat("e", 64),
		strings.Repeat("a", 64),
		[]string{"湖南"},
		2025,
		"test-publisher",
	)
	if err != nil {
		t.Fatal(err)
	}
	if republishedReleaseID == releaseID {
		t.Fatal("a new projection must publish a distinct runtime release")
	}
}

func TestEligibilityAdvisoryPublicationsUseCurrentDataRevision(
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

	var batchID, docID, advisoryID, advisoryHash string
	var sourceSnapshot string
	var majorNames []string
	err = tx.QueryRow(ctx, `
		SELECT batch.batch_id::text, batch.source_snapshot_sha256,
		       advisory.doc_id, advisory.advisory_id::text,
		       advisory.content_sha256::text,
		       advisory.major_names
		FROM eligibility_advisory advisory
		JOIN rule_extraction_batch batch
		  ON batch.batch_id = advisory.batch_id
		JOIN charter_revision revision
		  ON revision.revision_id = advisory.revision_id
		WHERE advisory.review_status = 'APPROVED'
		  AND advisory.scope_basis = 'NAMED_MAJORS'
		  AND EXISTS (
		      SELECT 1
		      FROM enrollment_plan plan
		      JOIN admission_data_current_revision current
		        ON current.province = plan.province
		       AND current.application_year = plan.year
		       AND current.category = plan.category
		       AND current.batch = plan.batch
		      WHERE plan.university_id = revision.university_id
		        AND plan.year = revision.application_year
		        AND plan.province = '湖南'
		        AND plan.major_name = ANY(advisory.major_names)
		        AND plan.plan_program_type = 'NORMAL'
		  )
		  AND NOT EXISTS (
		      SELECT 1
		      FROM eligibility_advisory_binding existing_binding
		      JOIN admission_data_current_revision current
		        ON current.revision_id =
		           existing_binding.data_revision_id
		       AND current.province = existing_binding.province
		       AND current.application_year =
		           existing_binding.application_year
		       AND current.category = existing_binding.category
		       AND current.batch = existing_binding.batch
		      WHERE existing_binding.advisory_id =
		            advisory.advisory_id
		  )
		ORDER BY advisory.created_at, advisory.advisory_id
		LIMIT 1`,
	).Scan(
		&batchID,
		&sourceSnapshot,
		&docID,
		&advisoryID,
		&advisoryHash,
		&majorNames,
	)
	if errors.Is(err, pgx.ErrNoRows) {
		t.Skip("没有可用于验证的已批准资格提醒")
	}
	if err != nil {
		t.Fatal(err)
	}

	ruleSetID := uuid.NewString()
	if _, err := tx.Exec(ctx, `
		INSERT INTO charter_rule_set (
			rule_set_id, batch_id, doc_id, revision, status,
			selected_provinces, rule_count, rules_sha256,
			source_snapshot_sha256, approved_by
		) VALUES (
			$1::uuid, $2::uuid, $3, 1, 'PROJECTING',
			ARRAY['湖南'], 1, $4, $5, 'test-reviewer'
		)`,
		ruleSetID,
		batchID,
		docID,
		strings.Repeat("d", 64),
		sourceSnapshot,
	); err != nil {
		t.Fatal(err)
	}

	err = createEligibilityAdvisoryPublications(
		ctx,
		tx,
		ruleSetID,
		batchID,
		docID,
		[]string{"湖南"},
		[]CharterEligibilityAdvisory{{
			AdvisoryID:    advisoryID,
			ReviewStatus:  "APPROVED",
			ScopeBasis:    "NAMED_MAJORS",
			MajorNames:    majorNames,
			ContentSHA256: advisoryHash,
		}},
	)
	if err != nil {
		t.Fatalf("create advisory publications: %v", err)
	}

	var bindings, currentBindings int
	if err := tx.QueryRow(ctx, `
		SELECT COUNT(*)::int,
		       COUNT(*) FILTER (
		           WHERE binding.data_revision_id =
		                 current.revision_id
		       )::int
		FROM eligibility_advisory_binding binding
		JOIN admission_data_current_revision current
		  ON current.province = binding.province
		 AND current.application_year = binding.application_year
		 AND current.category = binding.category
		 AND current.batch = binding.batch
		WHERE binding.rule_set_id = $1::uuid`,
		ruleSetID,
	).Scan(&bindings, &currentBindings); err != nil {
		t.Fatal(err)
	}
	if bindings == 0 || bindings != currentBindings {
		t.Fatalf(
			"advisory bindings = %d current = %d",
			bindings,
			currentBindings,
		)
	}
}
