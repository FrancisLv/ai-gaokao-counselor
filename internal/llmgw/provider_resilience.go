package llmgw

import (
	"context"
	"math"
	"strings"
	"time"

	"google.golang.org/grpc/codes"

	"github.com/choucisan/ai-gaokao-counselor/internal/pkg/ratelimit"
)

func (s *Service) providerCircuitAllows(
	ctx context.Context,
	model modelPrice,
) (bool, time.Duration, error) {
	if s.circuit == nil {
		return true, 0, nil
	}
	allowed, retryAfter, err := s.circuit.Allow(
		ctx,
		model.provider,
		model.modelID,
	)
	if err != nil {
		return false, 0, newStableError(
			codes.Unavailable, 503,
			ReasonProviderCircuitUnavailable,
			"供应商熔断状态不可用",
		)
	}
	return allowed, retryAfter, nil
}

func (s *Service) recordProviderCircuit(
	ctx context.Context,
	model modelPrice,
	success bool,
) {
	if s.circuit == nil {
		return
	}
	persistenceCtx := context.WithoutCancel(ctx)
	if success {
		_ = s.circuit.RecordSuccess(
			persistenceCtx,
			model.provider,
			model.modelID,
		)
	} else {
		_ = s.circuit.RecordFailure(
			persistenceCtx,
			model.provider,
			model.modelID,
		)
	}
	reader, ok := s.circuit.(ratelimit.CircuitStatusReader)
	if !ok || s.metrics == nil {
		return
	}
	snapshot, err := reader.Snapshot(
		persistenceCtx,
		model.provider,
		model.modelID,
	)
	if err == nil {
		s.metrics.LLMProviderCircuitState(
			persistenceCtx,
			model.provider,
			model.modelID,
			circuitStateMetricValue(snapshot.State),
		)
	}
}

func circuitCountsFailure(reason string) bool {
	switch strings.ToUpper(strings.TrimSpace(reason)) {
	case ReasonProviderUnavailable,
		ReasonProviderRateLimited,
		ReasonProviderTimeout,
		ReasonStreamInterrupted,
		ReasonStreamStartFailed:
		return true
	default:
		return false
	}
}

func (s *Service) retryDelay(attemptIndex int) time.Duration {
	if s.retryBaseDelay <= 0 || attemptIndex <= 0 {
		return 0
	}
	delay := float64(s.retryBaseDelay) *
		math.Pow(2, float64(attemptIndex-1))
	if maxDelay := float64(s.retryMaxDelay); maxDelay > 0 && delay > maxDelay {
		delay = maxDelay
	}
	if s.retryJitterRatio > 0 && s.random != nil {
		random := s.random()
		if random < 0 {
			random = 0
		}
		if random > 1 {
			random = 1
		}
		jitter := (random*2 - 1) * s.retryJitterRatio
		delay *= 1 + jitter
	}
	if delay < 0 {
		return 0
	}
	return time.Duration(delay)
}

func (s *Service) waitRetry(
	ctx context.Context,
	attemptIndex int,
) error {
	delay := s.retryDelay(attemptIndex)
	if delay <= 0 {
		return nil
	}
	if s.sleep != nil {
		return s.sleep(ctx, delay)
	}
	timer := time.NewTimer(delay)
	defer timer.Stop()
	select {
	case <-ctx.Done():
		return ctx.Err()
	case <-timer.C:
		return nil
	}
}
