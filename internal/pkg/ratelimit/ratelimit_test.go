package ratelimit

import (
	"context"
	"testing"
	"time"

	"github.com/alicebob/miniredis/v2"
)

func TestRedisLimiterTokenBucketAndReset(t *testing.T) {
	server := miniredis.RunT(t)
	limiter := NewRedisLimiter(server.Addr())
	ctx := context.Background()
	for i := 0; i < 2; i++ {
		decision, err := limiter.Take(ctx, "login", 2, time.Minute)
		if err != nil || !decision.Allowed {
			t.Fatalf("token %d: decision=%+v err=%v", i, decision, err)
		}
	}
	decision, err := limiter.Take(ctx, "login", 2, time.Minute)
	if err != nil || decision.Allowed || decision.RetryAfter <= 0 {
		t.Fatalf("third token: decision=%+v err=%v", decision, err)
	}
	if err := limiter.Reset(ctx, "login"); err != nil {
		t.Fatal(err)
	}
	decision, err = limiter.Take(ctx, "login", 2, time.Minute)
	if err != nil || !decision.Allowed {
		t.Fatalf("after reset: decision=%+v err=%v", decision, err)
	}
}

func TestRedisLimiterConcurrencyLease(t *testing.T) {
	server := miniredis.RunT(t)
	limiter := NewRedisLimiter(server.Addr())
	ctx := context.Background()
	lease, ok, err := limiter.Acquire(
		ctx,
		"stream:global",
		1,
		time.Minute,
		0,
	)
	if err != nil || !ok {
		t.Fatalf("acquire: ok=%v err=%v", ok, err)
	}
	if _, ok, err := limiter.Acquire(
		ctx,
		"stream:global",
		1,
		time.Minute,
		0,
	); err != nil || ok {
		t.Fatalf("second acquire: ok=%v err=%v", ok, err)
	}
	if err := limiter.Renew(ctx, lease, time.Minute); err != nil {
		t.Fatalf("renew: %v", err)
	}
	if err := limiter.Release(ctx, lease); err != nil {
		t.Fatal(err)
	}
	if _, ok, err := limiter.Acquire(
		ctx,
		"stream:global",
		1,
		time.Minute,
		0,
	); err != nil || !ok {
		t.Fatalf("reacquire: ok=%v err=%v", ok, err)
	}
}

func TestRedisCircuitBreakerOpensAndHalfOpenProbe(t *testing.T) {
	server := miniredis.RunT(t)
	breaker := NewRedisCircuitBreaker(
		server.Addr(),
		2,
		5*time.Millisecond,
	)
	ctx := context.Background()
	if allowed, _, err := breaker.Allow(ctx, "fake", "model"); err != nil || !allowed {
		t.Fatalf("initial allow: allowed=%v err=%v", allowed, err)
	}
	if err := breaker.RecordFailure(ctx, "fake", "model"); err != nil {
		t.Fatal(err)
	}
	if err := breaker.RecordFailure(ctx, "fake", "model"); err != nil {
		t.Fatal(err)
	}
	if allowed, _, err := breaker.Allow(ctx, "fake", "model"); err != nil || allowed {
		t.Fatalf("open circuit: allowed=%v err=%v", allowed, err)
	}
	opened, err := breaker.Snapshot(ctx, "fake", "model")
	if err != nil || opened.State != "OPEN" ||
		opened.FailureCount != 2 || opened.OpenUntil.IsZero() {
		t.Fatalf("open snapshot: %+v err=%v", opened, err)
	}
	time.Sleep(10 * time.Millisecond)
	first, _, err := breaker.Allow(ctx, "fake", "model")
	if err != nil || !first {
		t.Fatalf("half-open probe: allowed=%v err=%v", first, err)
	}
	second, _, err := breaker.Allow(ctx, "fake", "model")
	if err != nil || second {
		t.Fatalf("concurrent half-open probe: allowed=%v err=%v", second, err)
	}
	if err := breaker.RecordSuccess(ctx, "fake", "model"); err != nil {
		t.Fatal(err)
	}
	if allowed, _, err := breaker.Allow(ctx, "fake", "model"); err != nil || !allowed {
		t.Fatalf("closed after recovery: allowed=%v err=%v", allowed, err)
	}
	recovered, err := breaker.Snapshot(ctx, "fake", "model")
	if err != nil || recovered.State != "CLOSED" ||
		recovered.LastRecoveredAt.IsZero() {
		t.Fatalf("recovered snapshot: %+v err=%v", recovered, err)
	}
}
