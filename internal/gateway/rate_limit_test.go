package gateway

import (
	"context"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

	khttp "github.com/go-kratos/kratos/v2/transport/http"

	"github.com/choucisan/ai-gaokao-counselor/internal/pkg/ratelimit"
)

type testRateLimiter struct {
	decision ratelimit.Decision
	err      error
	acquire  func(key string) (bool, error)
	released []ratelimit.Lease
}

func (l *testRateLimiter) Take(
	context.Context,
	string,
	int64,
	time.Duration,
) (ratelimit.Decision, error) {
	return l.decision, l.err
}

func (l *testRateLimiter) Acquire(
	_ context.Context,
	key string,
	_ int64,
	_ time.Duration,
	_ time.Duration,
) (ratelimit.Lease, bool, error) {
	if l.acquire == nil {
		return ratelimit.Lease{Key: key, Token: "test"}, true, nil
	}
	ok, err := l.acquire(key)
	return ratelimit.Lease{Key: key, Token: "test"}, ok, err
}

func (l *testRateLimiter) Release(
	_ context.Context,
	lease ratelimit.Lease,
) error {
	l.released = append(l.released, lease)
	return nil
}

func (l *testRateLimiter) Renew(
	context.Context,
	ratelimit.Lease,
	time.Duration,
) error {
	return nil
}

func (l *testRateLimiter) Reset(context.Context, string) error {
	return nil
}

func TestRateLimitMiddlewareReturns429WithRetryAfter(t *testing.T) {
	limiter := &testRateLimiter{decision: ratelimit.Decision{
		Allowed:    false,
		RetryAfter: 2 * time.Second,
	}}
	runtime := NewRuntimeRateLimiter(limiter, DefaultRateLimitPolicy())
	server := khttp.NewServer(
		khttp.Filter(RateLimitFilter(runtime)),
	)
	server.Route("/").GET("/v1/account", func(ctx khttp.Context) error {
		return ctx.Result(http.StatusOK, map[string]any{"ok": true})
	})
	ts := httptest.NewServer(server)
	t.Cleanup(ts.Close)

	response, err := http.Get(ts.URL + "/v1/account")
	if err != nil {
		t.Fatal(err)
	}
	response.Body.Close()
	if response.StatusCode != http.StatusTooManyRequests {
		t.Fatalf("status = %d, want 429", response.StatusCode)
	}
	if response.Header.Get("Retry-After") != "2" {
		t.Fatalf("Retry-After = %q", response.Header.Get("Retry-After"))
	}
}

func TestRateLimitEndpointClasses(t *testing.T) {
	cases := []struct {
		method string
		path   string
		want   string
	}{
		{http.MethodPost, "/v1/auth/login", "AUTH"},
		{http.MethodPost, "/v1/plans", "GENERATION"},
		{http.MethodGet, "/v1/runs/run-1/events", "STREAM"},
		{http.MethodGet, "/v1/account", "READ"},
		{http.MethodPost, "/v1/results/v1/wishlist-draft", "WRITE"},
		{http.MethodPost, "/v1/admin/charter-imports", "ADMIN_UPLOAD"},
		{http.MethodPost, "/v1/admin/account-quotas/account-1:grant", "ADMIN_CONTROL"},
	}
	for _, tc := range cases {
		if got := endpointClass(tc.method, tc.path); got != tc.want {
			t.Fatalf("%s %s class = %q, want %q", tc.method, tc.path, got, tc.want)
		}
	}
}

func TestSSELeaseReleasesGlobalWhenPrincipalIsFull(t *testing.T) {
	calls := 0
	limiter := &testRateLimiter{
		acquire: func(string) (bool, error) {
			calls++
			return calls == 1, nil
		},
	}
	runtime := NewRuntimeRateLimiter(limiter, DefaultRateLimitPolicy())
	_, err := runtime.acquireSSE(context.Background(), "account-1")
	if err == nil {
		t.Fatal("第二层并发拒绝应返回错误")
	}
	if len(limiter.released) != 1 ||
		limiter.released[0].Key != "gateway:sse:global" {
		t.Fatalf("应释放已取得的全局 SSE 租约: %+v", limiter.released)
	}
}
