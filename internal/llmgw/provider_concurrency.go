package llmgw

import (
	"context"
	"time"

	"google.golang.org/grpc/codes"

	"github.com/choucisan/ai-gaokao-counselor/internal/pkg/ratelimit"
)

type providerCapacityError struct {
	stable error
}

func (e *providerCapacityError) Error() string { return e.stable.Error() }
func (e *providerCapacityError) Unwrap() error { return e.stable }

func (s *Service) acquireProviderCapacity(
	ctx context.Context,
	route routeConfig,
	selected modelPrice,
) ([]ratelimit.Lease, error) {
	if s.providerLimiter == nil ||
		(s.providerMaxTotal <= 0 && s.providerMaxPerModel <= 0) {
		return nil, nil
	}
	ttl := time.Duration(route.timeoutMS)*time.Millisecond +
		5*time.Second
	if ttl < 5*time.Second {
		ttl = 5 * time.Second
	}
	wait := s.providerAcquireWait
	if wait <= 0 {
		wait = time.Second
	}
	leases := make([]ratelimit.Lease, 0, 2)
	acquire := func(key string, limit int64) error {
		if limit <= 0 {
			return nil
		}
		lease, ok, err := s.providerLimiter.Acquire(
			ctx,
			key,
			limit,
			ttl,
			wait,
		)
		if err != nil {
			return &providerCapacityError{
				stable: newStableError(
					codes.Unavailable, 503,
					ReasonProviderCapacityExceeded,
					"模型并发闸门不可用",
				),
			}
		}
		if !ok {
			return &providerCapacityError{
				stable: newStableError(
					codes.Unavailable, 503,
					ReasonProviderCapacityExceeded,
					"模型并发容量暂时不足，请稍后重试",
				),
			}
		}
		leases = append(leases, lease)
		return nil
	}
	if err := acquire(
		"llm:inflight:global",
		s.providerMaxTotal,
	); err != nil {
		return nil, err
	}
	if err := acquire(
		"llm:inflight:"+selected.provider+":"+selected.modelID,
		s.providerMaxPerModel,
	); err != nil {
		s.releaseProviderCapacity(context.Background(), leases)
		return nil, err
	}
	return leases, nil
}

func (s *Service) releasePendingProviderCapacity(prepared *preparedCall) {
	if prepared == nil || len(prepared.providerCapacity) == 0 {
		return
	}
	leases := prepared.providerCapacity
	prepared.providerCapacity = nil
	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Second)
	defer cancel()
	s.releaseProviderCapacity(ctx, leases)
}

func (s *Service) releaseProviderCapacity(
	ctx context.Context,
	leases []ratelimit.Lease,
) {
	if s.providerLimiter == nil {
		return
	}
	for _, lease := range leases {
		_ = s.providerLimiter.Release(ctx, lease)
	}
}
