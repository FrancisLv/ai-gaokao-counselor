//go:build integration

package gateway

import (
	"context"
	"encoding/json"
	"os"
	"strings"
	"testing"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5/pgxpool"
)

type prefilterEfficiencySeedOptions struct {
	PrefilterMode                   string
	BatchStatus                     string
	WithCalls                       bool
	WithPrice                       bool
	OmitMainTokens                  bool
	ReviewableMainModelUnit         bool
	OmitPrefilterObservations       bool
	NewerPriceTableMissingMainModel bool
	ContextClauseObservations       bool
}

type prefilterEfficiencySeed struct {
	ReviewerID       string
	BatchID          string
	DocID            string
	MainModel        string
	ReviewableUnitID string
}

type prefilterEfficiencyDispositionSeed struct {
	UnitID      string
	Disposition string
	Source      string
	Attempts    int
}

func prefilterEfficiencyDispositions(
	unitIDs []string,
	disabled bool,
	reviewableMainModelUnit bool,
) []prefilterEfficiencyDispositionSeed {
	dispositions := []prefilterEfficiencyDispositionSeed{
		{unitIDs[0], "RULE", "MODEL_SOURCE_UNIT_V1", 1},
		{unitIDs[1], "NOT_RELEVANT", "PREFILTER_SAFE_SKIP_V1", 0},
		{unitIDs[2], "RULE", "MODEL_SOURCE_UNIT_V1", 1},
		{unitIDs[3], "OUT_OF_V1_SCOPE", "DETERMINISTIC_OUT_OF_SCOPE", 0},
	}
	if disabled {
		dispositions[1] = prefilterEfficiencyDispositionSeed{
			unitIDs[1], "RULE", "MODEL_SOURCE_UNIT_V1", 1,
		}
	}
	if reviewableMainModelUnit {
		dispositions[2] = prefilterEfficiencyDispositionSeed{
			unitIDs[2], "UNSUPPORTED", "MODEL_SOURCE_UNIT_V1", 1,
		}
	}
	return dispositions
}

func seedPrefilterEfficiencyReview(
	t *testing.T,
	ctx context.Context,
	pool *pgxpool.Pool,
	options prefilterEfficiencySeedOptions,
) prefilterEfficiencySeed {
	t.Helper()
	var reviewerID string
	if err := pool.QueryRow(ctx, `
		SELECT employee.employee_id::text
		FROM employee_account employee
		JOIN employee_role role ON role.employee_id = employee.employee_id
		WHERE role.role = 'RULE_REVIEWER' AND employee.status = 'ACTIVE'
		ORDER BY employee.employee_id
		LIMIT 1`,
	).Scan(&reviewerID); err != nil {
		t.Fatal(err)
	}

	unique := uuid.NewString()
	text := "AAAA BBBB CCCC DDDD"
	sourceSnapshot := testSHA256("snapshot-" + unique)
	mainModel := "test-main-model-" + unique[:8]
	var universityID int64
	if err := pool.QueryRow(ctx, `
		INSERT INTO university (school_id, name, province)
		VALUES ($1, '预筛效率测试大学', '湖南')
		RETURNING id`,
		"pf-eff-"+unique[:8],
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
	if _, err := pool.Exec(ctx, `
		INSERT INTO charter_revision (
			revision_id, charter_id, revision_number, university_id,
			school_id, application_year, title, provinces, categories,
			batches, acquired_at, acquired_method, effective_from,
			file_uri, file_sha256, file_size, media_type,
			provenance_status, status, created_by
		) VALUES (
			$1::uuid, $2::uuid, 1, $3, $4, 2025,
			'预筛效率测试章程', ARRAY['湖南'], ARRAY['物理类'],
			ARRAY['本科批'], NOW(), 'TEST', CURRENT_DATE,
			'test://prefilter-efficiency', $5, 1, 'text/plain',
			'SOURCE_DECLARED', 'REVIEW_READY', 'test'
		)`,
		revisionID,
		charterID,
		universityID,
		"pf-eff-school-"+unique[:8],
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

	docID := "charter:" + revisionID
	batchStatus := options.BatchStatus
	if batchStatus == "" {
		batchStatus = "REVIEW_READY"
	}
	policyVersion := "policy-prefilter-test-" + unique[:8]
	var batchID string
	if err := pool.QueryRow(ctx, `
		INSERT INTO rule_extraction_batch (
			source_snapshot_sha256, status,
			prompt_template_key, prompt_template_version,
			response_schema_key, response_schema_version,
			model_id, created_by, extraction_contract_version,
			rollout_policy_version
		) VALUES (
			$1, $2, 'm8_rule_extract_units', 'v11',
			'm8_rule_extract_units_v8', 'v1', $3, 'test',
			'SOURCE_UNIT_COVERAGE_V1', $4
		)
		RETURNING batch_id::text`,
		sourceSnapshot, batchStatus, mainModel, policyVersion,
	).Scan(&batchID); err != nil {
		t.Fatal(err)
	}

	unitIDs := []string{
		"rsu_" + strings.Repeat("1", 24),
		"rsu_" + strings.Repeat("2", 24),
		"rsu_" + strings.Repeat("3", 24),
		"rsu_" + strings.Repeat("4", 24),
	}
	unitTexts := []string{"AAAA", "BBBB", "CCCC", "DDDD"}
	starts := []int{0, 5, 10, 15}
	for index, unitID := range unitIDs {
		hardCue := index == 0
		kinds := []string{}
		if hardCue {
			kinds = []string{"HARD_RESTRICTION"}
		}
		if _, err := pool.Exec(ctx, `
			INSERT INTO rule_source_unit (
				batch_id, doc_id, revision_id, unit_id, clause_group_id,
				ordinal, source_section, start_offset, end_offset,
				text_content, text_sha256, unit_type, unit_role,
				hard_cue, hard_cue_kinds, unitization_version,
				hard_cue_inventory_version, structure_block_id,
				parse_structure_sha256, quality_policy_version
			) VALUES (
				$1::uuid, $2, $3::uuid, $4, $5, $6, '第一章 测试条款',
				$7, $8, $9, $10, 'ARTICLE', 'BODY', $11, $12,
				'source-units-v5', 'hard-cues-v5', $13, $14, $15
			)`,
			batchID,
			docID,
			revisionID,
			unitID,
			"rsg_"+strings.Repeat(string(rune('a'+index)), 24),
			index,
			starts[index],
			starts[index]+len(unitTexts[index]),
			unitTexts[index],
			testSHA256(unitTexts[index]),
			hardCue,
			kinds,
			"pblk_"+strings.Repeat("5", 24),
			strings.Repeat("6", 64),
			CharterParseQualityPolicyVersion,
		); err != nil {
			t.Fatal(err)
		}
	}

	disabled := options.PrefilterMode == "DISABLED"
	dispositions := prefilterEfficiencyDispositions(
		unitIDs,
		disabled,
		options.ReviewableMainModelUnit,
	)
	for _, disposition := range dispositions {
		if _, err := pool.Exec(ctx, `
			INSERT INTO rule_source_unit_disposition (
				batch_id, unit_id, disposition, disposition_source,
				rationale, decided_by, extraction_version, attempt_count
			) VALUES (
				$1::uuid, $2, $3, $4, '预筛效率测试', 'test',
				'source-unit-v3', $5
			)`,
			batchID,
			disposition.UnitID,
			disposition.Disposition,
			disposition.Source,
			disposition.Attempts,
		); err != nil {
			t.Fatal(err)
		}
		if _, err := pool.Exec(ctx, `
			INSERT INTO rule_source_unit_disposition_revision (
				batch_id, unit_id, revision, disposition,
				disposition_source, rationale, decided_by, decided_at,
				extraction_version, attempt_count
			) VALUES (
				$1::uuid, $2, 1, $3, $4, '预筛效率测试', 'test',
				clock_timestamp(), 'source-unit-v3', $5
			)`,
			batchID,
			disposition.UnitID,
			disposition.Disposition,
			disposition.Source,
			disposition.Attempts,
		); err != nil {
			t.Fatal(err)
		}
	}
	ruleUnits := 0
	notRelevantUnits := 0
	outOfV1ScopeUnits := 0
	unsupportedUnits := 0
	for _, disposition := range dispositions {
		switch disposition.Disposition {
		case "RULE":
			ruleUnits++
		case "NOT_RELEVANT":
			notRelevantUnits++
		case "OUT_OF_V1_SCOPE":
			outOfV1ScopeUnits++
		case "UNSUPPORTED":
			unsupportedUnits++
		}
	}
	if _, err := pool.Exec(ctx, `
		INSERT INTO rule_extraction_coverage (
			batch_id, doc_id, revision_id, extraction_contract_version,
			unitization_version, hard_cue_inventory_version,
			source_snapshot_sha256, unit_snapshot_sha256, ledger_sha256,
			total_units, hard_cue_units, disposed_units, unresolved_units,
			unresolved_zero_candidate_units, rule_units, advisory_units,
			not_relevant_units, out_of_v1_scope_units, unsupported_units,
			no_rule_explained_units, manual_exclusion_units,
			global_health_prerequisite_units, candidate_count
		) VALUES (
			$1::uuid, $2, $3::uuid, 'SOURCE_UNIT_COVERAGE_V1',
			'source-units-v5', 'hard-cues-v5', $4, $5, $6,
			4, 1, 4, 0, 0, $7, 0, $8, $9, $10, 0, 0, 0, 0
		)`,
		batchID,
		docID,
		revisionID,
		sourceSnapshot,
		strings.Repeat("7", 64),
		strings.Repeat("8", 64),
		ruleUnits,
		notRelevantUnits,
		outOfV1ScopeUnits,
		unsupportedUnits,
	); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, `
		INSERT INTO rule_extraction_batch_plan (
			batch_id, source_revision_id, identity_sha256,
			context_sha256, total_batches, total_units
		) VALUES ($1::uuid, $2::uuid, $3, $4, 1, 4)`,
		batchID,
		revisionID,
		strings.Repeat("9", 64),
		strings.Repeat("a", 64),
	); err != nil {
		t.Fatal(err)
	}
	maxUnits := 2
	if disabled {
		maxUnits = 4
	}
	outcomeRows := make([]map[string]any, 0, len(dispositions))
	for _, disposition := range dispositions {
		outcomeRows = append(outcomeRows, map[string]any{
			"unit_id":       disposition.UnitID,
			"disposition":   disposition.Disposition,
			"attempt_count": disposition.Attempts,
		})
	}
	outcomes, err := json.Marshal(outcomeRows)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, `
		INSERT INTO rule_extraction_batch_checkpoint (
			batch_id, initial_batch_index, source_revision_id,
			extraction_version, source_snapshot_sha256,
			prompt_key, prompt_version, schema_key, schema_version,
			model_id, extraction_skill_sha256, rollout_policy_version,
			unitization_version, hard_cue_inventory_version,
			max_units_per_request, context_sha256, unit_ids,
			unit_ids_sha256, outcomes, candidates, attempt_count,
			checkpoint_sha256
		) VALUES (
			$1::uuid, 0, $2::uuid, 'source-unit-v3', $3,
			'm8_rule_extract_units', 'v11', 'm8_rule_extract_units_v8',
			'v1', $4, $5, $12,
			'source-units-v5', 'hard-cues-v5', $6, $7, $8,
			$9, $10::jsonb, '[]'::jsonb, 1, $11
		)`,
		batchID,
		revisionID,
		sourceSnapshot,
		mainModel,
		strings.Repeat("b", 64),
		maxUnits,
		strings.Repeat("a", 64),
		unitIDs,
		strings.Repeat("c", 64),
		string(outcomes),
		strings.Repeat("d", 64),
		policyVersion,
	); err != nil {
		t.Fatal(err)
	}

	if options.PrefilterMode == "ENABLED" {
		prefilterAttestationID := seedPrefilterEfficiencyAttestations(
			t,
			ctx,
			pool,
			batchID,
			sourceSnapshot,
		)
		if !options.OmitPrefilterObservations {
			observations := []struct {
				unitID           string
				contextID        string
				proposedRoute    string
				effectiveRoute   string
				confidence       float64
				reasonCode       string
				safeSkipEligible bool
				effectiveReason  string
			}{
				{unitIDs[0], "", "", "EXTRACT", 0, "", false, "HARD_CUE"},
				{unitIDs[1], "", "SAFE_SKIP", "SAFE_SKIP", 0.99, "NO_ELIGIBILITY_CONTENT", true, ""},
				{unitIDs[2], "", "EXTRACT", "EXTRACT", 0.97, "ELIGIBILITY_CONTENT", false, "MODEL_ROUTE_EXTRACT"},
			}
			if options.ContextClauseObservations {
				observations[0].contextID = "rcc_" + strings.Repeat("a", 24)
				observations[1].contextID = "rcc_" + strings.Repeat("b", 24)
				observations[2].contextID = "rcc_" + strings.Repeat("a", 24)
			}
			for _, observation := range observations {
				groupingVersion := ""
				var contextTextSHA256 any
				if observation.contextID != "" {
					groupingVersion = "complete-clause-context-v1"
					contextTextSHA256 = strings.Repeat("e", 64)
				}
				if _, err := pool.Exec(ctx, `
					INSERT INTO rule_extraction_prefilter_observation (
						batch_id, unit_id, prefilter_policy_version,
						prefilter_mode, prefilter_version,
						prefilter_attestation_id, proposed_route,
						effective_route, confidence, reason_code,
						safe_skip_eligible, effective_reason,
						clause_context_id,
						clause_context_grouping_version,
						clause_context_text_sha256
					) VALUES (
						$1::uuid, $2, $3, 'ENABLED',
						'm8_rule_prefilter_units@v3/m8_rule_prefilter_units_v2@v1/rule-prefilter-deepseek-flash-v1',
						$4, $5, $6, $7, $8, $9, $10,
						$11, $12, $13
					)`,
					batchID,
					observation.unitID,
					policyVersion,
					prefilterAttestationID,
					observation.proposedRoute,
					observation.effectiveRoute,
					observation.confidence,
					observation.reasonCode,
					observation.safeSkipEligible,
					observation.effectiveReason,
					observation.contextID,
					groupingVersion,
					contextTextSHA256,
				); err != nil {
					t.Fatal(err)
				}
			}
		}
		if err := seedPrefilterEfficiencyPolicy(
			ctx,
			pool,
			policyVersion,
			mainModel,
			options.PrefilterMode,
			prefilterAttestationID,
		); err != nil {
			t.Fatal(err)
		}
	}

	if options.WithCalls {
		seedPrefilterEfficiencyLedger(
			t,
			ctx,
			pool,
			batchID,
			mainModel,
			options.WithPrice,
			options.OmitMainTokens,
			options.NewerPriceTableMissingMainModel,
		)
	}
	reviewableUnitID := ""
	if options.ReviewableMainModelUnit {
		reviewableUnitID = unitIDs[2]
	}
	return prefilterEfficiencySeed{
		ReviewerID:       reviewerID,
		BatchID:          batchID,
		DocID:            docID,
		MainModel:        mainModel,
		ReviewableUnitID: reviewableUnitID,
	}
}

func seedPrefilterEfficiencyPolicy(
	ctx context.Context,
	pool *pgxpool.Pool,
	policyVersion string,
	mainModel string,
	prefilterMode string,
	prefilterAttestationID string,
) error {
	unique := uuid.NewString()
	_, err := pool.Exec(ctx, `
		INSERT INTO charter_rule_extraction_rollout_policy (
			policy_version, mode, extraction_version, prompt_version,
			schema_version, unitization_version,
			hard_cue_inventory_version, activated_by,
			eval_run_identity, eval_dataset_version,
			eval_dataset_sha256, shadow_review_sha256, status,
			prefilter_mode, prefilter_prompt_version,
			prefilter_schema_version, prefilter_route_version,
			prefilter_attestation_id, model_id,
			extraction_skill_sha256
		) VALUES (
			$1, 'SOURCE_UNIT', 'source-unit-v3', 'v11', 'v1',
			'source-units-v5', 'hard-cues-v5', 'test',
			'{}'::jsonb, 'prefilter-efficiency-test-v1',
			$2, $3, 'SUPERSEDED', $4, 'v3', 'v1',
			'rule-prefilter-deepseek-flash-v1', NULLIF($5, ''),
			$6, $7
		)`,
		policyVersion,
		testSHA256("policy-dataset-"+unique),
		strings.Repeat("f", 64),
		prefilterMode,
		prefilterAttestationID,
		mainModel,
		testSHA256("policy-skill-"+unique),
	)
	return err
}

func seedPrefilterEfficiencyAttestations(
	t *testing.T,
	ctx context.Context,
	pool *pgxpool.Pool,
	batchID string,
	sourceSnapshot string,
) string {
	t.Helper()
	unique := uuid.NewString()
	evalID := "chre_eval_" + unique[:24]
	shadowID := "chre_shadow_" + unique[:24]
	prefilterID := "chre_prefilter_" + unique[:24]
	if _, err := pool.Exec(ctx, `
		INSERT INTO charter_rule_extraction_eval_attestation (
			eval_attestation_id, report_sha256, dataset_version,
			dataset_sha256, owner_status, gate_status, report,
			persisted_by
		) VALUES (
			$1, $2, 'prefilter-efficiency-test-v1', $3,
			'SIGNED_OFF', 'PASS', '{}'::jsonb, 'test'
		)`,
		evalID,
		testSHA256("eval-report-"+unique),
		testSHA256("dataset-"+unique),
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
		shadowID,
		batchID,
		testSHA256("shadow-report-"+unique),
		testSHA256("shadow-diff-"+unique),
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
			$1, 'prefilter-v3', 'v3', 'v1',
			'rule-prefilter-deepseek-flash-v1',
			'charter-rule-extraction-hunan-2025-v0.6.0',
			$2, $3, $4, TRUE, TRUE, 0, 0, 0, 'PASS',
			'{}'::jsonb, 'test', $5, $6
		)`,
		prefilterID,
		testSHA256("prefilter-dataset-"+unique),
		sourceSnapshot,
		testSHA256("prefilter-report-"+unique),
		evalID,
		shadowID,
	); err != nil {
		t.Fatal(err)
	}
	return prefilterID
}

func seedPrefilterEfficiencyLedger(
	t *testing.T,
	ctx context.Context,
	pool *pgxpool.Pool,
	batchID string,
	mainModel string,
	withPrice bool,
	omitMainTokens bool,
	newerPriceTableMissingMainModel bool,
) {
	t.Helper()
	unique := uuid.NewString()
	configReleaseID := "rel-prefilter-efficiency-" + unique[:8]
	if _, err := pool.Exec(ctx, `
		INSERT INTO release (
			release_id, status, manifest, manifest_sha256
		) VALUES ($1, 'PUBLISHED', '{}'::jsonb, $2)`,
		configReleaseID,
		strings.Repeat("e", 64),
	); err != nil {
		t.Fatal(err)
	}
	sessionID := uuid.NewString()
	if _, err := pool.Exec(ctx, `
		INSERT INTO chat_session (
			id, user_id, principal_id, status, current_node,
			created_at, updated_at
		) VALUES (
			$1::uuid, 'rule-extract-service', 'rule-extract-service',
			'active', 'RULE_EXTRACTING', NOW(), NOW()
		)`,
		sessionID,
	); err != nil {
		t.Fatal(err)
	}
	runID := uuid.NewString()
	if _, err := pool.Exec(ctx, `
		INSERT INTO run (
			run_id, session_id, principal_id, task_kind, task_input,
			state, stage, release_id
		) VALUES (
			$1::uuid, $2::uuid, 'rule-extract-service', 'POLICY_QA',
			$3::jsonb, 'SUCCEEDED', 'RULE_EXTRACTING', $4
		)`,
		runID,
		sessionID,
		string(mustJSON(map[string]any{
			"kind":     "RULE_EXTRACT",
			"batch_id": batchID,
		})),
		configReleaseID,
	); err != nil {
		t.Fatal(err)
	}
	var budgetScopeID string
	if err := pool.QueryRow(ctx, `
		INSERT INTO llm_budget_scope (
			principal_id, session_id, token_limit, cost_limit_micro_usd
		) VALUES (
			'rule-extract-service', $1::uuid, 5000000, 50000000
		)
		RETURNING budget_scope_id::text`,
		sessionID,
	).Scan(&budgetScopeID); err != nil {
		t.Fatal(err)
	}
	priceTableVersion := "price-prefilter-efficiency-" + unique[:8]
	if _, err := pool.Exec(ctx, `
		INSERT INTO llm_price_table (
			price_table_version, currency_unit, effective_at,
			published_at
		) VALUES (
			$1, 'USD_MICRO', NOW() - interval '2 hours', NULL
		)`,
		priceTableVersion,
	); err != nil {
		t.Fatal(err)
	}
	if withPrice {
		if _, err := pool.Exec(ctx, `
			INSERT INTO llm_price_entry (
				price_table_version, model_id,
				input_micro_usd_per_million_tokens,
				output_micro_usd_per_million_tokens
			) VALUES ($1, $2, 4000000, 5000000)`,
			priceTableVersion,
			mainModel,
		); err != nil {
			t.Fatal(err)
		}
	}
	if _, err := pool.Exec(ctx, `
		UPDATE llm_price_table
		SET published_at = NOW() - interval '1 hour'
		WHERE price_table_version = $1`,
		priceTableVersion,
	); err != nil {
		t.Fatal(err)
	}
	if newerPriceTableMissingMainModel {
		currentPriceTableVersion := priceTableVersion + "-current"
		if _, err := pool.Exec(ctx, `
			INSERT INTO llm_price_table (
				price_table_version, currency_unit, effective_at,
				published_at
			) VALUES (
				$1, 'USD_MICRO', NOW() - interval '2 hours', NULL
			)`,
			currentPriceTableVersion,
		); err != nil {
			t.Fatal(err)
		}
		if _, err := pool.Exec(ctx, `
			INSERT INTO llm_price_entry (
				price_table_version, model_id,
				input_micro_usd_per_million_tokens,
				output_micro_usd_per_million_tokens
			) VALUES ($1, $2, 1000000, 1000000)`,
			currentPriceTableVersion,
			"other-model-"+unique[:8],
		); err != nil {
			t.Fatal(err)
		}
		if _, err := pool.Exec(ctx, `
			UPDATE llm_price_table
			SET published_at = NOW() - interval '59 minutes'
			WHERE price_table_version = $1`,
			currentPriceTableVersion,
		); err != nil {
			t.Fatal(err)
		}
	}
	insertCall := func(
		role string,
		modelID string,
		inputTokens any,
		outputTokens any,
		actualCost int64,
	) {
		t.Helper()
		if _, err := pool.Exec(ctx, `
			INSERT INTO llm_logical_call (
				logical_call_id, principal_id, session_id, run_id, role,
				release_id, route_version, price_table_version, model_id,
				request_hash, budget_scope_id, status,
				reserved_input_tokens, reserved_output_tokens,
				reserved_cost_micro_usd, actual_input_tokens,
				actual_output_tokens, actual_cost_micro_usd
			) VALUES (
				$1, 'rule-extract-service', $2::uuid, $3::uuid, $4,
				$5, 'route-test', $6, $7, $8, $9::uuid, 'SUCCEEDED',
				10000, 2000, 50000, $10, $11, $12
			)`,
			role+":"+unique,
			sessionID,
			runID,
			role,
			configReleaseID,
			priceTableVersion,
			modelID,
			testSHA256(role+"-request-"+unique),
			budgetScopeID,
			inputTokens,
			outputTokens,
			actualCost,
		); err != nil {
			t.Fatal(err)
		}
	}
	insertCall("rule_prefilter", "prefilter-model-test", 1000, 200, 3000)
	if omitMainTokens {
		insertCall("rule_extract", mainModel, nil, nil, 25000)
		return
	}
	insertCall("rule_extract", mainModel, 5000, 1000, 25000)
}

func TestPostgresCharterRuleReviewDerivesPrefilterEfficiency(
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
	fixture := seedPrefilterEfficiencyReview(
		t,
		ctx,
		pool,
		prefilterEfficiencySeedOptions{
			PrefilterMode: "ENABLED",
			WithCalls:     true,
			WithPrice:     true,
		},
	)
	admin, err := NewPostgresAdmin(pool)
	if err != nil {
		t.Fatal(err)
	}
	review, err := admin.GetCharterRuleReview(
		ctx,
		fixture.ReviewerID,
		fixture.BatchID,
		fixture.DocID,
	)
	if err != nil {
		t.Fatal(err)
	}
	efficiency := review.PrefilterEfficiency
	if efficiency == nil {
		t.Fatal("prefilter efficiency is nil")
	}
	if efficiency.PrefilterMode != "ENABLED" ||
		efficiency.SourceUnitCount != 4 ||
		efficiency.PrefilterStageCount != 3 ||
		efficiency.BlockingGateCount != 1 ||
		efficiency.SafeSkipCount != 1 ||
		efficiency.MainModelProcessedCount != 2 ||
		efficiency.MainModelBatchCount != 1 ||
		efficiency.PrefilterCallCount != 1 ||
		efficiency.MainModelCallCount != 1 ||
		efficiency.BaselineBatchCount == nil ||
		*efficiency.BaselineBatchCount != 2 {
		t.Fatalf("counts = %#v", efficiency)
	}
	if efficiency.PrefilterActualCostMicroUSD == nil ||
		*efficiency.PrefilterActualCostMicroUSD != 3000 ||
		efficiency.MainModelActualCostMicroUSD == nil ||
		*efficiency.MainModelActualCostMicroUSD != 25000 ||
		efficiency.EstimatedNoPrefilterMainCostMicroUSD == nil ||
		*efficiency.EstimatedNoPrefilterMainCostMicroUSD != 37500 ||
		efficiency.EstimatedNetSavingMicroUSD == nil ||
		*efficiency.EstimatedNetSavingMicroUSD != 9500 ||
		efficiency.EstimateStatus != "AVAILABLE" {
		t.Fatalf("cost estimate = %#v", efficiency)
	}
}

func TestPostgresCharterRuleReviewDerivesContextPrefilterEfficiency(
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
	fixture := seedPrefilterEfficiencyReview(
		t,
		ctx,
		pool,
		prefilterEfficiencySeedOptions{
			PrefilterMode:             "ENABLED",
			WithCalls:                 true,
			WithPrice:                 true,
			ContextClauseObservations: true,
		},
	)
	admin, err := NewPostgresAdmin(pool)
	if err != nil {
		t.Fatal(err)
	}
	review, err := admin.GetCharterRuleReview(
		ctx,
		fixture.ReviewerID,
		fixture.BatchID,
		fixture.DocID,
	)
	if err != nil {
		t.Fatal(err)
	}
	efficiency := review.PrefilterEfficiency
	if efficiency == nil ||
		efficiency.PrefilterStageCount != 3 ||
		efficiency.SafeSkipCount != 1 ||
		efficiency.MainModelProcessedCount != 2 ||
		efficiency.PrefilterCallCount != 1 ||
		efficiency.MainModelCallCount != 1 ||
		efficiency.PrefilterStageContextCount == nil ||
		*efficiency.PrefilterStageContextCount != 2 ||
		efficiency.BlockingGateContextCount == nil ||
		*efficiency.BlockingGateContextCount != 1 ||
		efficiency.SafeSkipContextCount == nil ||
		*efficiency.SafeSkipContextCount != 1 ||
		efficiency.MainModelProcessedContextCount == nil ||
		*efficiency.MainModelProcessedContextCount != 1 {
		t.Fatalf("context counts = %#v", efficiency)
	}
}

func TestPostgresCharterRuleReviewMarksMissingObservationBaselineUnavailable(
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
	fixture := seedPrefilterEfficiencyReview(
		t,
		ctx,
		pool,
		prefilterEfficiencySeedOptions{
			PrefilterMode:             "ENABLED",
			OmitPrefilterObservations: true,
		},
	)
	admin, err := NewPostgresAdmin(pool)
	if err != nil {
		t.Fatal(err)
	}
	review, err := admin.GetCharterRuleReview(
		ctx,
		fixture.ReviewerID,
		fixture.BatchID,
		fixture.DocID,
	)
	if err != nil {
		t.Fatal(err)
	}
	efficiency := review.PrefilterEfficiency
	if efficiency == nil ||
		efficiency.PrefilterMode != "ENABLED" ||
		efficiency.BaselineBatchCount != nil ||
		efficiency.EstimateStatus != "UNAVAILABLE" ||
		efficiency.EstimateUnavailableReason !=
			"PREFILTER_OBSERVATIONS_MISSING" {
		t.Fatalf("efficiency = %#v", efficiency)
	}
}

func TestPostgresCharterRuleReviewKeepsMainModelCountAfterManualReview(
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
	fixture := seedPrefilterEfficiencyReview(
		t,
		ctx,
		pool,
		prefilterEfficiencySeedOptions{
			PrefilterMode:           "DISABLED",
			ReviewableMainModelUnit: true,
		},
	)
	admin, err := NewPostgresAdmin(pool)
	if err != nil {
		t.Fatal(err)
	}
	before, err := admin.GetCharterRuleReview(
		ctx,
		fixture.ReviewerID,
		fixture.BatchID,
		fixture.DocID,
	)
	if err != nil {
		t.Fatal(err)
	}
	if before.PrefilterEfficiency == nil ||
		before.PrefilterEfficiency.MainModelProcessedCount != 3 {
		t.Fatalf("before manual review = %#v", before.PrefilterEfficiency)
	}
	if _, err := admin.SetCharterRuleSourceUnitDisposition(
		ctx,
		fixture.ReviewerID,
		CharterRuleSourceUnitDispositionInput{
			BatchID:        fixture.BatchID,
			DocID:          fixture.DocID,
			UnitID:         fixture.ReviewableUnitID,
			Disposition:    "OUT_OF_V1_SCOPE",
			Rationale:      "人工确认该单元不需要模型处理",
			IdempotencyKey: "manual-review-" + fixture.BatchID,
		},
	); err != nil {
		t.Fatal(err)
	}
	after, err := admin.GetCharterRuleReview(
		ctx,
		fixture.ReviewerID,
		fixture.BatchID,
		fixture.DocID,
	)
	if err != nil {
		t.Fatal(err)
	}
	if after.PrefilterEfficiency == nil ||
		after.PrefilterEfficiency.MainModelProcessedCount != 3 {
		t.Fatalf("after manual review = %#v", after.PrefilterEfficiency)
	}
}

func TestPostgresCharterRuleReviewMarksPrefilterEfficiencyUnavailable(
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
	admin, err := NewPostgresAdmin(pool)
	if err != nil {
		t.Fatal(err)
	}
	cases := []struct {
		name           string
		options        prefilterEfficiencySeedOptions
		expectedReason string
	}{
		{
			name: "missing ledger",
			options: prefilterEfficiencySeedOptions{
				PrefilterMode: "ENABLED",
			},
			expectedReason: "MAIN_MODEL_CALLS_MISSING",
		},
		{
			name: "missing price",
			options: prefilterEfficiencySeedOptions{
				PrefilterMode: "ENABLED",
				WithCalls:     true,
			},
			expectedReason: "PRICE_TABLE_MISSING",
		},
		{
			name: "missing tokens",
			options: prefilterEfficiencySeedOptions{
				PrefilterMode:  "ENABLED",
				WithCalls:      true,
				WithPrice:      true,
				OmitMainTokens: true,
			},
			expectedReason: "TOKEN_USAGE_MISSING",
		},
		{
			name: "prefilter disabled",
			options: prefilterEfficiencySeedOptions{
				PrefilterMode: "DISABLED",
				WithCalls:     true,
				WithPrice:     true,
			},
			expectedReason: "PREFILTER_DISABLED",
		},
		{
			name: "batch still extracting",
			options: prefilterEfficiencySeedOptions{
				PrefilterMode: "ENABLED",
				BatchStatus:   "EXTRACTING",
				WithCalls:     true,
				WithPrice:     true,
			},
			expectedReason: "EXTRACTION_INCOMPLETE",
		},
	}
	for _, testCase := range cases {
		t.Run(testCase.name, func(t *testing.T) {
			fixture := seedPrefilterEfficiencyReview(
				t,
				ctx,
				pool,
				testCase.options,
			)
			review, err := admin.GetCharterRuleReview(
				ctx,
				fixture.ReviewerID,
				fixture.BatchID,
				fixture.DocID,
			)
			if err != nil {
				t.Fatal(err)
			}
			efficiency := review.PrefilterEfficiency
			if efficiency == nil {
				t.Fatal("prefilter efficiency is nil")
			}
			if efficiency.EstimateStatus != "UNAVAILABLE" ||
				efficiency.EstimateUnavailableReason !=
					testCase.expectedReason ||
				efficiency.EstimatedNoPrefilterMainCostMicroUSD != nil ||
				efficiency.EstimatedNetSavingMicroUSD != nil {
				t.Fatalf("efficiency = %#v", efficiency)
			}
		})
	}
}

func TestPostgresCharterRuleReviewDoesNotStitchPricesAcrossCurrentTables(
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
	admin, err := NewPostgresAdmin(pool)
	if err != nil {
		t.Fatal(err)
	}
	fixture := seedPrefilterEfficiencyReview(
		t,
		ctx,
		pool,
		prefilterEfficiencySeedOptions{
			PrefilterMode:                   "ENABLED",
			WithCalls:                       true,
			WithPrice:                       true,
			NewerPriceTableMissingMainModel: true,
		},
	)
	review, err := admin.GetCharterRuleReview(
		ctx,
		fixture.ReviewerID,
		fixture.BatchID,
		fixture.DocID,
	)
	if err != nil {
		t.Fatal(err)
	}
	efficiency := review.PrefilterEfficiency
	if efficiency == nil ||
		efficiency.EstimateStatus != "UNAVAILABLE" ||
		efficiency.EstimateUnavailableReason != "PRICE_TABLE_MISSING" ||
		efficiency.EstimatedNoPrefilterMainCostMicroUSD != nil ||
		efficiency.EstimatedNetSavingMicroUSD != nil {
		t.Fatalf("efficiency = %#v", efficiency)
	}
}
