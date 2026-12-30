package llmgw

import (
	"context"
	"time"
)

// RunReconciliationMetrics periodically replaces the pending-reconciliation
// gauge with an authoritative database snapshot. Query failures are ignored:
// observability must never block or fail model governance.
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
	ticker := time.NewTicker(interval)
	defer ticker.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
			s.refreshReconciliationMetrics(ctx)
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
