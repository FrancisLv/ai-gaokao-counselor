package gateway

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"net"
	"net/http"
	"strconv"
	"strings"
	"sync"
	"time"

	"github.com/go-kratos/kratos/v2/transport"
	khttp "github.com/go-kratos/kratos/v2/transport/http"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"

	orchestratorv1 "github.com/choucisan/ai-gaokao-counselor/api/orchestrator/v1"
	"github.com/choucisan/ai-gaokao-counselor/internal/pkg/obs"
	"github.com/choucisan/ai-gaokao-counselor/internal/pkg/ratelimit"
)

type rateLimitSpec struct {
	capacity int64
	window   time.Duration
}

type RateLimitPolicy struct {
	IP              map[string]rateLimitSpec
	Principal       map[string]rateLimitSpec
	MaxInflight     int
	MaxSSEGlobal    int64
	MaxSSEPrincipal int64
	SSETTL          time.Duration
}

func DefaultRateLimitPolicy() RateLimitPolicy {
	return RateLimitPolicy{
		IP: map[string]rateLimitSpec{
			"AUTH":          {capacity: 30, window: time.Minute},
			"GENERATION":    {capacity: 30, window: time.Minute},
			"STREAM":        {capacity: 60, window: time.Minute},
			"READ":          {capacity: 300, window: time.Minute},
			"WRITE":         {capacity: 120, window: time.Minute},
			"ADMIN_UPLOAD":  {capacity: 30, window: time.Minute},
			"ADMIN_CONTROL": {capacity: 30, window: time.Minute},
		},
		Principal: map[string]rateLimitSpec{
			"AUTH":          {capacity: 20, window: time.Minute},
			"GENERATION":    {capacity: 10, window: time.Minute},
			"STREAM":        {capacity: 30, window: time.Minute},
			"READ":          {capacity: 120, window: time.Minute},
			"WRITE":         {capacity: 60, window: time.Minute},
			"ADMIN_UPLOAD":  {capacity: 10, window: time.Minute},
			"ADMIN_CONTROL": {capacity: 20, window: time.Minute},
		},
		MaxInflight:     256,
		MaxSSEGlobal:    100,
		MaxSSEPrincipal: 3,
		SSETTL:          10 * time.Minute,
	}
}

type RuntimeRateLimiter struct {
	limiter  ratelimit.Limiter
	policy   RateLimitPolicy
	inflight chan struct{}
}

func NewRuntimeRateLimiter(
	limiter ratelimit.Limiter,
	policy RateLimitPolicy,
) *RuntimeRateLimiter {
	if policy.MaxInflight <= 0 {
		policy.MaxInflight = 256
	}
	return &RuntimeRateLimiter{
		limiter:  limiter,
		policy:   policy,
		inflight: make(chan struct{}, policy.MaxInflight),
	}
}

func RateLimitFilter(runtime *RuntimeRateLimiter) khttp.FilterFunc {
	return func(next http.Handler) http.Handler {
		return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			if runtime == nil || runtime.limiter == nil ||
				isHealthRoute(r.URL.Path) {
				next.ServeHTTP(w, r)
				return
			}
			select {
			case runtime.inflight <- struct{}{}:
				defer func() { <-runtime.inflight }()
			default:
				obs.DefaultMetrics().GatewayRateLimitRejection(
					context.Background(),
					endpointClass(r.Method, r.URL.Path),
					"CAPACITY_EXCEEDED",
				)
				writeHTTPRateError(w, http.StatusTooManyRequests, "CAPACITY_EXCEEDED", 1)
				return
			}
			class := endpointClass(r.Method, r.URL.Path)
			decision, err := runtime.takeIP(
				context.Background(),
				class,
				directClientIP(r),
			)
			if err != nil {
				obs.DefaultMetrics().GatewayRateLimitRejection(
					context.Background(),
					class,
					"RATE_LIMITER_UNAVAILABLE",
				)
				writeHTTPRateError(
					w,
					http.StatusServiceUnavailable,
					"RATE_LIMITER_UNAVAILABLE",
					1,
				)
				return
			}
			if !decision.Allowed {
				obs.DefaultMetrics().GatewayRateLimitRejection(
					context.Background(),
					class,
					"RATE_LIMITED",
				)
				retryAfter := int64(decision.RetryAfter.Round(time.Second).Seconds())
				writeHTTPRateError(w, http.StatusTooManyRequests, "RATE_LIMITED", retryAfter)
				return
			}
			next.ServeHTTP(w, r)
		})
	}
}

func directClientIP(r *http.Request) string {
	host, _, err := net.SplitHostPort(strings.TrimSpace(r.RemoteAddr))
	if err == nil {
		return host
	}
	return strings.TrimSpace(r.RemoteAddr)
}

func writeHTTPRateError(
	w http.ResponseWriter,
	statusCode int,
	reason string,
	retryAfter int64,
) {
	if retryAfter < 1 {
		retryAfter = 1
	}
	w.Header().Set("Content-Type", "application/json")
	w.Header().Set("Retry-After", strconv.FormatInt(retryAfter, 10))
	w.WriteHeader(statusCode)
	_ = json.NewEncoder(w).Encode(map[string]any{
		"code":    reason,
		"message": "请求过多或容量不足，请稍后重试",
	})
}

func (r *RuntimeRateLimiter) takeIP(
	ctx context.Context,
	class string,
	ip string,
) (ratelimit.Decision, error) {
	if r == nil || r.limiter == nil {
		return ratelimit.Decision{Allowed: true}, nil
	}
	spec, ok := r.policy.IP[class]
	if !ok || strings.TrimSpace(ip) == "" {
		return ratelimit.Decision{Allowed: true}, nil
	}
	return r.limiter.Take(
		ctx,
		"gateway:ip:"+class+":"+digest(ip),
		spec.capacity,
		spec.window,
	)
}

func (r *RuntimeRateLimiter) allowIP(
	ctx context.Context,
	class string,
	ip string,
) error {
	decision, err := r.takeIP(ctx, class, ip)
	if err != nil {
		obs.DefaultMetrics().GatewayRateLimitRejection(
			ctx,
			class,
			"RATE_LIMITER_UNAVAILABLE",
		)
		return rateLimiterUnavailableError(ctx)
	}
	if !decision.Allowed {
		obs.DefaultMetrics().GatewayRateLimitRejection(
			ctx,
			class,
			"RATE_LIMITED",
		)
		return rateLimitedError(ctx, decision.RetryAfter)
	}
	return nil
}

func (r *RuntimeRateLimiter) allowPrincipal(
	ctx context.Context,
	principalID string,
) error {
	if r == nil || r.limiter == nil || strings.TrimSpace(principalID) == "" {
		return nil
	}
	path := requestPath(ctx)
	class := endpointClass(requestMethod(ctx), path)
	spec, ok := r.policy.Principal[class]
	if !ok {
		return nil
	}
	decision, err := r.limiter.Take(
		ctx,
		"gateway:principal:"+class+":"+digest(principalID),
		spec.capacity,
		spec.window,
	)
	if err != nil {
		obs.DefaultMetrics().GatewayRateLimitRejection(
			ctx,
			class,
			"RATE_LIMITER_UNAVAILABLE",
		)
		return rateLimiterUnavailableError(ctx)
	}
	if !decision.Allowed {
		obs.DefaultMetrics().GatewayRateLimitRejection(
			ctx,
			class,
			"RATE_LIMITED",
		)
		return rateLimitedError(ctx, decision.RetryAfter)
	}
	return nil
}

func (r *RuntimeRateLimiter) allowLoginAttempt(
	ctx context.Context,
	username string,
	clientIP string,
) error {
	if r == nil || r.limiter == nil {
		return nil
	}
	key := "gateway:login:" + digest(
		strings.ToLower(strings.TrimSpace(username))+"|"+clientIP,
	)
	decision, err := r.limiter.Take(
		ctx,
		key,
		5,
		15*time.Minute,
	)
	if err != nil {
		obs.DefaultMetrics().GatewayRateLimitRejection(
			ctx,
			"AUTH",
			"RATE_LIMITER_UNAVAILABLE",
		)
		return rateLimiterUnavailableError(ctx)
	}
	if !decision.Allowed {
		obs.DefaultMetrics().GatewayRateLimitRejection(
			ctx,
			"AUTH",
			"RATE_LIMITED",
		)
		return rateLimitedError(ctx, decision.RetryAfter)
	}
	return nil
}

func (r *RuntimeRateLimiter) resetLoginAttempts(
	ctx context.Context,
	username string,
	clientIP string,
) {
	if r == nil || r.limiter == nil {
		return
	}
	key := "gateway:login:" + digest(
		strings.ToLower(strings.TrimSpace(username))+"|"+clientIP,
	)
	_ = r.limiter.Reset(ctx, key)
}

func (r *RuntimeRateLimiter) acquireSSE(
	ctx context.Context,
	principalID string,
) ([]ratelimit.Lease, error) {
	if r == nil || r.limiter == nil {
		return nil, nil
	}
	global, ok, err := r.limiter.Acquire(
		ctx,
		"gateway:sse:global",
		r.policy.MaxSSEGlobal,
		r.policy.SSETTL,
		0,
	)
	if err != nil {
		obs.DefaultMetrics().GatewayRateLimitRejection(
			ctx,
			"STREAM",
			"RATE_LIMITER_UNAVAILABLE",
		)
		return nil, rateLimiterUnavailableError(ctx)
	}
	if !ok {
		obs.DefaultMetrics().GatewayRateLimitRejection(
			ctx,
			"STREAM",
			"CAPACITY_EXCEEDED",
		)
		return nil, capacityError(ctx, "CAPACITY_EXCEEDED", time.Second)
	}
	principal, ok, err := r.limiter.Acquire(
		ctx,
		"gateway:sse:principal:"+digest(principalID),
		r.policy.MaxSSEPrincipal,
		r.policy.SSETTL,
		0,
	)
	if err != nil || !ok {
		_ = r.limiter.Release(ctx, global)
		if err != nil {
			return nil, rateLimiterUnavailableError(ctx)
		}
		obs.DefaultMetrics().GatewayRateLimitRejection(
			ctx,
			"STREAM",
			"CAPACITY_EXCEEDED",
		)
		return nil, capacityError(ctx, "CAPACITY_EXCEEDED", time.Second)
	}
	return []ratelimit.Lease{global, principal}, nil
}

func (r *RuntimeRateLimiter) releaseLeases(
	ctx context.Context,
	leases []ratelimit.Lease,
) {
	if r == nil || r.limiter == nil {
		return
	}
	for _, lease := range leases {
		_ = r.limiter.Release(ctx, lease)
	}
}

func (r *RuntimeRateLimiter) renewLeases(
	ctx context.Context,
	leases []ratelimit.Lease,
) {
	if r == nil || r.limiter == nil {
		return
	}
	for _, lease := range leases {
		_ = r.limiter.Renew(ctx, lease, r.policy.SSETTL)
	}
}

func endpointClass(method string, path string) string {
	path = strings.TrimSpace(path)
	switch {
	case strings.HasPrefix(path, "/v1/auth/"):
		return "AUTH"
	case strings.Contains(path, "/account-quotas"),
		strings.Contains(path, "/platform-budget"),
		strings.Contains(path, "/runtime-controls"):
		return "ADMIN_CONTROL"
	case strings.Contains(path, "/charter-imports"),
		strings.Contains(path, "/school-major-directories"):
		return "ADMIN_UPLOAD"
	case strings.HasSuffix(path, "/events"):
		return "STREAM"
	case strings.HasPrefix(path, "/v1/plans"),
		strings.HasPrefix(path, "/v1/policy-queries"),
		strings.HasPrefix(path, "/v1/run-handoffs"),
		strings.Contains(path, "/messages"),
		strings.HasSuffix(path, ":resume"):
		return "GENERATION"
	case method == http.MethodGet:
		return "READ"
	default:
		return "WRITE"
	}
}

func isHealthRoute(path string) bool {
	return path == "/healthz" || path == "/readyz"
}

func digest(value string) string {
	sum := sha256.Sum256([]byte(value))
	return hex.EncodeToString(sum[:16])
}

func requestPath(ctx context.Context) string {
	request, ok := khttp.RequestFromServerContext(ctx)
	if !ok {
		return ""
	}
	return request.URL.Path
}

func requestMethod(ctx context.Context) string {
	request, ok := khttp.RequestFromServerContext(ctx)
	if !ok {
		return ""
	}
	return request.Method
}

func rateLimitedError(ctx context.Context, retryAfter time.Duration) error {
	seconds := int64(retryAfter.Round(time.Second).Seconds())
	if seconds < 1 {
		seconds = 1
	}
	setRetryAfter(ctx, seconds)
	return status.Error(codes.ResourceExhausted, "RATE_LIMITED")
}

func capacityError(
	ctx context.Context,
	reason string,
	retryAfter time.Duration,
) error {
	seconds := int64(retryAfter.Round(time.Second).Seconds())
	if seconds < 1 {
		seconds = 1
	}
	setRetryAfter(ctx, seconds)
	return status.Error(codes.ResourceExhausted, reason)
}

func rateLimiterUnavailableError(ctx context.Context) error {
	setRetryAfter(ctx, 1)
	return status.Error(codes.Unavailable, "RATE_LIMITER_UNAVAILABLE")
}

func setRetryAfter(ctx context.Context, seconds int64) {
	tr, ok := transport.FromServerContext(ctx)
	if !ok {
		return
	}
	tr.ReplyHeader().Set("Retry-After", strconv.FormatInt(seconds, 10))
}

type leasedRunEventStream struct {
	runEventStream
	release func()
	once    sync.Once
}

func (s *leasedRunEventStream) Recv() (
	*orchestratorv1.RunEvent,
	error,
) {
	event, err := s.runEventStream.Recv()
	if err != nil {
		s.once.Do(s.release)
	}
	return event, err
}
