package llmgw

import (
	"context"
	"time"

	"github.com/choucisan/ai-gaokao-counselor/internal/pkg/ratelimit"
)

// RunReconciliationMetrics periodically refreshes authoritative pending
// reconciliation and provider circuit state gauges. Query failures are
// ignored: observability must never block or fail model governance.
func (s *Service) RunReconciliationMetrics(
	ctx context.Context,
	interval time.Duration,
) {
	if s == nil || s.pool == nil || s.metrics == nil {
		return
	}
	if interval <= 0 {
		interval = 15 * time.Second
	}
	s.refreshReconciliationMetrics(ctx)
	s.refreshProviderCircuitMetrics(ctx)
	ticker := time.NewTicker(interval)
	defer ticker.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
			s.refreshReconciliationMetrics(ctx)
			s.refreshProviderCircuitMetrics(ctx)
		}
	}
}

func (s *Service) refreshReconciliationMetrics(
	ctx context.Context,
) {
	if s.pool == nil || s.metrics == nil {
		return
	}
	rows, err := s.pool.Query(
		ctx,
		`
		SELECT COALESCE(
		           NULLIF(error_code, ''),
		           'RECONCILIATION_REQUIRED'
		       ) AS reason,
		       COUNT(*)::bigint
		FROM llm_provider_attempt
		WHERE status = 'PENDING_RECONCILIATION'
		GROUP BY 1
		`,
	)
	if err != nil {
		return
	}
	defer rows.Close()
	counts := make(map[string]int64)
	for rows.Next() {
		var (
			reason string
			count  int64
		)
		if err := rows.Scan(&reason, &count); err != nil {
			return
		}
		counts[reason] += count
	}
	if rows.Err() != nil {
		return
	}
	s.metrics.ReplaceLLMReconciliationPending(
		ctx,
		counts,
	)
}

func (s *Service) refreshProviderCircuitMetrics(
	ctx context.Context,
) {
	if s.pool == nil || s.metrics == nil {
		return
	}
	reader, ok := s.circuit.(ratelimit.CircuitStatusReader)
	if !ok {
		return
	}
	rows, err := s.pool.Query(ctx, `
		SELECT DISTINCT allowlist.provider, allowlist.model_id
		FROM llm_model_allowlist allowlist
		JOIN release release
		  ON release.release_id = allowlist.release_id
		WHERE allowlist.enabled = TRUE
		  AND release.status = 'PUBLISHED'
		ORDER BY allowlist.provider, allowlist.model_id
	`)
	if err != nil {
		return
	}
	defer rows.Close()
	type circuitModel struct {
		provider string
		modelID  string
	}
	models := make([]circuitModel, 0)
	for rows.Next() {
		var model circuitModel
		if err := rows.Scan(&model.provider, &model.modelID); err != nil {
			return
		}
		models = append(models, model)
	}
	if rows.Err() != nil {
		return
	}
	for _, model := range models {
		snapshot, err := reader.Snapshot(
			ctx,
			model.provider,
			model.modelID,
		)
		if err != nil {
			continue
		}
		s.metrics.LLMProviderCircuitState(
			ctx,
			model.provider,
			model.modelID,
			circuitStateMetricValue(snapshot.State),
		)
	}
}

func circuitStateMetricValue(state string) int64 {
	switch state {
	case "OPEN":
		return 2
	case "HALF_OPEN":
		return 1
	default:
		return 0
	}
}
