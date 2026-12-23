package gateway

import (
	"context"
	"errors"
	"math/big"
	"sort"
	"strings"

	"github.com/jackc/pgx/v5"
)

const (
	prefilterEfficiencyEstimateAvailable   = "AVAILABLE"
	prefilterEfficiencyEstimateUnavailable = "UNAVAILABLE"

	prefilterEfficiencyReasonDisabled             = "PREFILTER_DISABLED"
	prefilterEfficiencyReasonObservationsMissing  = "PREFILTER_OBSERVATIONS_MISSING"
	prefilterEfficiencyReasonExtractionIncomplete = "EXTRACTION_INCOMPLETE"
	prefilterEfficiencyReasonNoMainUnits          = "NO_MAIN_MODEL_PROCESSED_UNITS"
	prefilterEfficiencyReasonMainCallsMissing     = "MAIN_MODEL_CALLS_MISSING"
	prefilterEfficiencyReasonTokenUsageMissing    = "TOKEN_USAGE_MISSING"
	prefilterEfficiencyReasonCallCostMissing      = "CALL_COST_MISSING"
	prefilterEfficiencyReasonPriceTableMissing    = "PRICE_TABLE_MISSING"
	prefilterEfficiencyReasonBaselineBatches      = "BASELINE_BATCHES_UNAVAILABLE"
)

type CharterRulePrefilterEfficiency struct {
	PrefilterMode                        string `json:"prefilter_mode"`
	SourceUnitCount                      int    `json:"source_unit_count"`
	PrefilterStageCount                  int    `json:"prefilter_stage_count"`
	BlockingGateCount                    int    `json:"blocking_gate_count"`
	SafeSkipCount                        int    `json:"safe_skip_count"`
	MainModelProcessedCount              int    `json:"main_model_processed_count"`
	PrefilterStageContextCount           *int   `json:"prefilter_stage_context_count,omitempty"`
	BlockingGateContextCount             *int   `json:"blocking_gate_context_count,omitempty"`
	SafeSkipContextCount                 *int   `json:"safe_skip_context_count,omitempty"`
	MainModelProcessedContextCount       *int   `json:"main_model_processed_context_count,omitempty"`
	MainModelBatchCount                  int    `json:"main_model_batch_count"`
	PrefilterCallCount                   int64  `json:"prefilter_call_count"`
	MainModelCallCount                   int64  `json:"main_model_call_count"`
	BaselineBatchCount                   *int   `json:"baseline_batch_count"`
	PrefilterActualCostMicroUSD          *int64 `json:"prefilter_actual_cost_micro_usd"`
	MainModelActualCostMicroUSD          *int64 `json:"main_model_actual_cost_micro_usd"`
	EstimatedNoPrefilterMainCostMicroUSD *int64 `json:"estimated_no_prefilter_main_cost_micro_usd"`
	EstimatedNetSavingMicroUSD           *int64 `json:"estimated_net_saving_micro_usd"`
	EstimateStatus                       string `json:"estimate_status"`
	EstimateUnavailableReason            string `json:"estimate_unavailable_reason,omitempty"`
}

type charterPrefilterLedgerGroup struct {
	Role               string
	ModelID            string
	CallCount          int64
	InputTokens        int64
	OutputTokens       int64
	MissingTokenCount  int64
	ActualCostMicroUSD int64
	MissingCostCount   int64
}

type charterPrefilterModelPrice struct {
	InputMicroUSDPerMillionTokens  int64
	OutputMicroUSDPerMillionTokens int64
}

func (p *PostgresAdmin) loadCharterRulePrefilterEfficiency(
	ctx context.Context,
	batchID string,
) (*CharterRulePrefilterEfficiency, error) {
	batchID = strings.TrimSpace(batchID)
	var sourceUnitCount int
	if err := p.pool.QueryRow(ctx, `
		SELECT COUNT(*)::int
		FROM rule_source_unit
		WHERE batch_id = $1::uuid`,
		batchID,
	).Scan(&sourceUnitCount); err != nil {
		return nil, err
	}
	if sourceUnitCount == 0 {
		return nil, nil
	}

	efficiency := &CharterRulePrefilterEfficiency{
		PrefilterMode:             "UNKNOWN",
		SourceUnitCount:           sourceUnitCount,
		EstimateStatus:            prefilterEfficiencyEstimateUnavailable,
		EstimateUnavailableReason: prefilterEfficiencyReasonObservationsMissing,
	}
	var observationCount, safeSkipCount, blockingGateCount, proposedRouteCount int
	var contextObservationCount, stageContextCount, blockingContextCount int
	var safeSkipContextCount, mainProcessedContextCount int
	if err := p.pool.QueryRow(ctx, `
		SELECT COUNT(*)::int,
		       COUNT(*) FILTER (
		           WHERE effective_route = 'SAFE_SKIP'
		       )::int,
		       COUNT(*) FILTER (
		           WHERE effective_route = 'EXTRACT'
		             AND effective_reason IN (
		                 'HARD_CUE',
		                 'CONTEXT_DEPENDENCY',
		                 'V1_SCOPE_BOUNDARY',
		                 'AMBIGUITY',
		                 'LOCKED_RULE_OR_ADVISORY',
		                 'CONTEXT_SIZE_FALLBACK'
		             )
		       )::int,
		       COUNT(*) FILTER (
		           WHERE proposed_route <> ''
		       )::int,
		       COUNT(*) FILTER (
		           WHERE clause_context_id <> ''
		       )::int,
		       COUNT(DISTINCT clause_context_id) FILTER (
		           WHERE clause_context_id <> ''
		       )::int,
		       COUNT(DISTINCT clause_context_id) FILTER (
		           WHERE clause_context_id <> ''
		             AND effective_route = 'EXTRACT'
		             AND effective_reason IN (
		                 'HARD_CUE',
		                 'CONTEXT_DEPENDENCY',
		                 'V1_SCOPE_BOUNDARY',
		                 'AMBIGUITY',
		                 'LOCKED_RULE_OR_ADVISORY',
		                 'CONTEXT_SIZE_FALLBACK'
		             )
		       )::int,
		       COUNT(DISTINCT clause_context_id) FILTER (
		           WHERE clause_context_id <> ''
		             AND effective_route = 'SAFE_SKIP'
		       )::int,
		       COUNT(DISTINCT clause_context_id) FILTER (
		           WHERE clause_context_id <> ''
		             AND effective_route = 'EXTRACT'
		       )::int
		FROM rule_extraction_prefilter_observation
		WHERE batch_id = $1::uuid`,
		batchID,
	).Scan(
		&observationCount,
		&safeSkipCount,
		&blockingGateCount,
		&proposedRouteCount,
		&contextObservationCount,
		&stageContextCount,
		&blockingContextCount,
		&safeSkipContextCount,
		&mainProcessedContextCount,
	); err != nil {
		return nil, err
	}
	var batchStatus, policyPrefilterMode string
	if err := p.pool.QueryRow(ctx, `
		SELECT batch.status, COALESCE(policy.prefilter_mode, '')
		FROM rule_extraction_batch batch
		LEFT JOIN charter_rule_extraction_rollout_policy policy
		  ON policy.policy_version = batch.rollout_policy_version
		WHERE batch.batch_id = $1::uuid`,
		batchID,
	).Scan(
		&batchStatus,
		&policyPrefilterMode,
	); err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return nil, ErrAdminNotFound
		}
		return nil, err
	}

	efficiency.PrefilterStageCount = observationCount
	efficiency.SafeSkipCount = safeSkipCount
	efficiency.BlockingGateCount = blockingGateCount
	if contextObservationCount > 0 {
		efficiency.PrefilterStageContextCount = intPointer(
			stageContextCount,
		)
		efficiency.BlockingGateContextCount = intPointer(
			blockingContextCount,
		)
		efficiency.SafeSkipContextCount = intPointer(
			safeSkipContextCount,
		)
		efficiency.MainModelProcessedContextCount = intPointer(
			mainProcessedContextCount,
		)
	}
	if observationCount > 0 {
		efficiency.MainModelProcessedCount = observationCount - safeSkipCount
		if err := p.pool.QueryRow(ctx, `
			SELECT prefilter_mode
			FROM rule_extraction_prefilter_observation
			WHERE batch_id = $1::uuid
			ORDER BY observed_at, unit_id
			LIMIT 1`,
			batchID,
		).Scan(&efficiency.PrefilterMode); err != nil {
			return nil, err
		}
	} else {
		if err := p.pool.QueryRow(ctx, `
			SELECT COUNT(DISTINCT unit_id)::int
			FROM rule_source_unit_disposition_revision
			WHERE batch_id = $1::uuid
			  AND attempt_count > 0`,
			batchID,
		).Scan(&efficiency.MainModelProcessedCount); err != nil {
			return nil, err
		}
		efficiency.PrefilterMode = strings.TrimSpace(policyPrefilterMode)
		if efficiency.PrefilterMode == "" {
			efficiency.PrefilterMode = "DISABLED"
		}
	}

	var checkpointCount, attemptedMainBatches, plannedBatches int
	if err := p.pool.QueryRow(ctx, `
		SELECT
		    (SELECT COUNT(*)::int
		     FROM rule_extraction_batch_checkpoint
		     WHERE batch_id = $1::uuid),
		    (SELECT COUNT(*)::int
		     FROM rule_extraction_batch_checkpoint
		     WHERE batch_id = $1::uuid AND attempt_count > 0),
		    (SELECT COALESCE(SUM(total_batches), 0)::int
		     FROM rule_extraction_batch_plan
		     WHERE batch_id = $1::uuid)`,
		batchID,
	).Scan(
		&checkpointCount,
		&attemptedMainBatches,
		&plannedBatches,
	); err != nil {
		return nil, err
	}
	if checkpointCount > 0 {
		efficiency.MainModelBatchCount = attemptedMainBatches
	} else {
		efficiency.MainModelBatchCount = plannedBatches
	}

	baselineIncomplete := 0
	if observationCount == 0 {
		if efficiency.PrefilterMode == "DISABLED" &&
			efficiency.MainModelBatchCount > 0 {
			efficiency.BaselineBatchCount = intPointer(
				efficiency.MainModelBatchCount,
			)
		}
	} else {
		var baselineBatches int64
		if err := p.pool.QueryRow(ctx, `
			WITH stage_units AS (
			    SELECT unit.revision_id, COUNT(*)::bigint AS unit_count
			    FROM rule_source_unit unit
			    JOIN rule_extraction_prefilter_observation observation
			      ON observation.batch_id = unit.batch_id
			     AND observation.unit_id = unit.unit_id
			    WHERE unit.batch_id = $1::uuid
			    GROUP BY unit.revision_id
			),
			checkpoint_width AS (
			    SELECT source_revision_id,
			           MAX(max_units_per_request)::bigint AS max_units
			    FROM rule_extraction_batch_checkpoint
			    WHERE batch_id = $1::uuid
			    GROUP BY source_revision_id
			)
			SELECT COALESCE(SUM(
			           CASE
			               WHEN checkpoint_width.max_units IS NULL
			                 OR checkpoint_width.max_units <= 0
			               THEN 0
			               ELSE (
			                   stage_units.unit_count
			                   + checkpoint_width.max_units - 1
			               ) / checkpoint_width.max_units
			           END
			       ), 0)::bigint,
			       COUNT(*) FILTER (
			           WHERE checkpoint_width.max_units IS NULL
			              OR checkpoint_width.max_units <= 0
			       )::int
			FROM stage_units
			LEFT JOIN checkpoint_width
			  ON checkpoint_width.source_revision_id =
			     stage_units.revision_id`,
			batchID,
		).Scan(&baselineBatches, &baselineIncomplete); err != nil {
			return nil, err
		}
		if baselineIncomplete == 0 && baselineBatches > 0 {
			efficiency.BaselineBatchCount = intPointer(
				int(baselineBatches),
			)
		}
	}

	ledgerRows, err := p.loadCharterPrefilterLedgerRows(ctx, batchID)
	if err != nil {
		return nil, err
	}
	var prefilterCalls, prefilterCost int64
	var prefilterMissingCost int64
	var mainCalls, mainInputTokens, mainOutputTokens int64
	var mainTokenMissing, mainCost, mainMissingCost int64
	for _, row := range ledgerRows {
		switch row.Role {
		case "rule_prefilter":
			prefilterCalls += row.CallCount
			prefilterCost += row.ActualCostMicroUSD
			prefilterMissingCost += row.MissingCostCount
		case "rule_extract":
			mainCalls += row.CallCount
			mainInputTokens += row.InputTokens
			mainOutputTokens += row.OutputTokens
			mainTokenMissing += row.MissingTokenCount
			mainCost += row.ActualCostMicroUSD
			mainMissingCost += row.MissingCostCount
		}
	}
	efficiency.PrefilterCallCount = prefilterCalls
	efficiency.MainModelCallCount = mainCalls

	if prefilterCalls > 0 {
		if prefilterMissingCost == 0 {
			efficiency.PrefilterActualCostMicroUSD = int64Pointer(prefilterCost)
		}
	} else if efficiency.PrefilterMode == "DISABLED" ||
		(observationCount > 0 && proposedRouteCount == 0) {
		efficiency.PrefilterActualCostMicroUSD = int64Pointer(0)
	}
	if mainCalls > 0 {
		if mainMissingCost == 0 {
			efficiency.MainModelActualCostMicroUSD = int64Pointer(mainCost)
		}
	} else if efficiency.MainModelProcessedCount == 0 {
		efficiency.MainModelActualCostMicroUSD = int64Pointer(0)
	}

	reason := ""
	switch {
	case efficiency.PrefilterMode == "DISABLED":
		reason = prefilterEfficiencyReasonDisabled
	case efficiency.PrefilterMode == "UNKNOWN" || observationCount == 0:
		reason = prefilterEfficiencyReasonObservationsMissing
	case batchStatus == "EXTRACTING" || batchStatus == "FAILED":
		reason = prefilterEfficiencyReasonExtractionIncomplete
	case efficiency.MainModelProcessedCount == 0:
		reason = prefilterEfficiencyReasonNoMainUnits
	case mainCalls == 0:
		reason = prefilterEfficiencyReasonMainCallsMissing
	case mainTokenMissing > 0 || mainInputTokens+mainOutputTokens == 0:
		reason = prefilterEfficiencyReasonTokenUsageMissing
	case mainMissingCost > 0 || prefilterMissingCost > 0 ||
		efficiency.MainModelActualCostMicroUSD == nil ||
		efficiency.PrefilterActualCostMicroUSD == nil:
		reason = prefilterEfficiencyReasonCallCostMissing
	case baselineIncomplete > 0 || efficiency.BaselineBatchCount == nil:
		reason = prefilterEfficiencyReasonBaselineBatches
	default:
		modelIDs := make([]string, 0)
		seenModels := map[string]bool{}
		for _, row := range ledgerRows {
			if row.Role != "rule_extract" || seenModels[row.ModelID] {
				continue
			}
			seenModels[row.ModelID] = true
			modelIDs = append(modelIDs, row.ModelID)
		}
		sort.Strings(modelIDs)
		prices, err := p.loadCurrentPrefilterModelPrices(ctx, modelIDs)
		if err != nil {
			return nil, err
		}
		for _, modelID := range modelIDs {
			if _, ok := prices[modelID]; !ok {
				reason = prefilterEfficiencyReasonPriceTableMissing
				break
			}
		}
		if reason == "" {
			estimatedMainCost, ok := estimatePrefilterMainCostMicroUSD(
				ledgerRows,
				prices,
				int64(efficiency.MainModelProcessedCount),
				int64(efficiency.PrefilterStageCount),
			)
			if ok {
				netSaving := estimatedMainCost -
					*efficiency.MainModelActualCostMicroUSD -
					*efficiency.PrefilterActualCostMicroUSD
				efficiency.EstimatedNoPrefilterMainCostMicroUSD =
					int64Pointer(estimatedMainCost)
				efficiency.EstimatedNetSavingMicroUSD =
					int64Pointer(netSaving)
				efficiency.EstimateStatus =
					prefilterEfficiencyEstimateAvailable
				efficiency.EstimateUnavailableReason = ""
				return efficiency, nil
			}
			reason = prefilterEfficiencyReasonTokenUsageMissing
		}
	}
	efficiency.EstimateStatus = prefilterEfficiencyEstimateUnavailable
	efficiency.EstimateUnavailableReason = reason
	return efficiency, nil
}

func (p *PostgresAdmin) loadCharterPrefilterLedgerRows(
	ctx context.Context,
	batchID string,
) ([]charterPrefilterLedgerGroup, error) {
	rows, err := p.pool.Query(ctx, `
		SELECT call.role, call.model_id,
		       COUNT(*)::bigint,
		       COALESCE(SUM(call.actual_input_tokens), 0)::bigint,
		       COALESCE(SUM(call.actual_output_tokens), 0)::bigint,
		       COUNT(*) FILTER (
		           WHERE call.actual_input_tokens IS NULL
		              OR call.actual_output_tokens IS NULL
		       )::bigint,
		       COALESCE(SUM(call.actual_cost_micro_usd), 0)::bigint,
		       COUNT(*) FILTER (
		           WHERE call.actual_cost_micro_usd IS NULL
		       )::bigint
		FROM llm_logical_call call
		JOIN run ON run.run_id = call.run_id
		WHERE run.task_input->>'kind' = 'RULE_EXTRACT'
		  AND run.task_input->>'batch_id' = $1
		  AND call.role IN ('rule_prefilter', 'rule_extract')
		GROUP BY call.role, call.model_id
		ORDER BY call.role, call.model_id`,
		batchID,
	)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	result := []charterPrefilterLedgerGroup{}
	for rows.Next() {
		var row charterPrefilterLedgerGroup
		if err := rows.Scan(
			&row.Role,
			&row.ModelID,
			&row.CallCount,
			&row.InputTokens,
			&row.OutputTokens,
			&row.MissingTokenCount,
			&row.ActualCostMicroUSD,
			&row.MissingCostCount,
		); err != nil {
			return nil, err
		}
		result = append(result, row)
	}
	return result, rows.Err()
}

func (p *PostgresAdmin) loadCurrentPrefilterModelPrices(
	ctx context.Context,
	modelIDs []string,
) (map[string]charterPrefilterModelPrice, error) {
	result := map[string]charterPrefilterModelPrice{}
	if len(modelIDs) == 0 {
		return result, nil
	}
	var currentPriceTableVersion string
	err := p.pool.QueryRow(ctx, `
		SELECT price.price_table_version
		FROM llm_price_table price
		WHERE price.published_at IS NOT NULL
		  AND price.published_at <= NOW()
		  AND price.effective_at <= NOW()
		ORDER BY price.effective_at DESC,
		         price.published_at DESC,
		         price.created_at DESC,
		         price.price_table_version DESC
		LIMIT 1`,
	).Scan(&currentPriceTableVersion)
	if errors.Is(err, pgx.ErrNoRows) {
		return result, nil
	}
	if err != nil {
		return nil, err
	}
	rows, err := p.pool.Query(ctx, `
		SELECT entry.model_id,
		       entry.input_micro_usd_per_million_tokens,
		       entry.output_micro_usd_per_million_tokens
		FROM llm_price_entry entry
		WHERE entry.price_table_version = $1
		  AND entry.model_id = ANY($2::text[])
		ORDER BY entry.model_id`,
		currentPriceTableVersion,
		modelIDs,
	)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	for rows.Next() {
		var modelID string
		var price charterPrefilterModelPrice
		if err := rows.Scan(
			&modelID,
			&price.InputMicroUSDPerMillionTokens,
			&price.OutputMicroUSDPerMillionTokens,
		); err != nil {
			return nil, err
		}
		result[modelID] = price
	}
	return result, rows.Err()
}

func estimatePrefilterMainCostMicroUSD(
	ledgerRows []charterPrefilterLedgerGroup,
	prices map[string]charterPrefilterModelPrice,
	mainModelProcessedUnitCount int64,
	prefilterStageUnitCount int64,
) (int64, bool) {
	if mainModelProcessedUnitCount <= 0 || prefilterStageUnitCount <= 0 {
		return 0, false
	}
	numerator := new(big.Int)
	hasMainUsage := false
	for _, row := range ledgerRows {
		if row.Role != "rule_extract" {
			continue
		}
		price, ok := prices[row.ModelID]
		if !ok || row.MissingTokenCount > 0 {
			return 0, false
		}
		if row.InputTokens+row.OutputTokens > 0 {
			hasMainUsage = true
		}
		line := new(big.Int).Mul(
			big.NewInt(row.InputTokens),
			big.NewInt(price.InputMicroUSDPerMillionTokens),
		)
		outputLine := new(big.Int).Mul(
			big.NewInt(row.OutputTokens),
			big.NewInt(price.OutputMicroUSDPerMillionTokens),
		)
		line.Add(line, outputLine)
		numerator.Add(numerator, line)
	}
	if !hasMainUsage {
		return 0, false
	}
	numerator.Mul(numerator, big.NewInt(prefilterStageUnitCount))
	denominator := new(big.Int).Mul(
		big.NewInt(mainModelProcessedUnitCount),
		big.NewInt(1_000_000),
	)
	numerator.Add(numerator, new(big.Int).Sub(
		new(big.Int).Set(denominator),
		big.NewInt(1),
	))
	numerator.Quo(numerator, denominator)
	if !numerator.IsInt64() {
		return 0, false
	}
	return numerator.Int64(), true
}

func int64Pointer(value int64) *int64 {
	return &value
}

func intPointer(value int) *int {
	return &value
}
