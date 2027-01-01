package gateway

import (
	"context"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"sync"
	"testing"
	"time"

	"github.com/alicebob/miniredis/v2"
	khttp "github.com/go-kratos/kratos/v2/transport/http"

	"github.com/choucisan/ai-gaokao-counselor/internal/pkg/loadtest"
	"github.com/choucisan/ai-gaokao-counselor/internal/pkg/ratelimit"
)

type gatewayLoadResult struct {
	latency    time.Duration
	statusCode int
	code       string
	retryAfter string
	err        error
}

func TestRuntimeResilienceGatewayRateLimitLoad(t *testing.T) {
	scenarios := []loadtest.Scenario{
		runSharedRateLimitLoad(t),
		runGatewayInflightCapacityLoad(t),
	}
	for _, scenario := range scenarios {
		if !scenario.Passed {
			t.Fatalf("Gateway 压测场景未通过: %+v", scenario)
		}
	}
	if err := loadtest.WriteJSON(
		os.Getenv("RUNTIME_LOAD_GATEWAY_REPORT"),
		loadtest.ComponentReport{
			Component: "gateway",
			Scenarios: scenarios,
		},
	); err != nil {
		t.Fatalf("写入 Gateway 压测结果: %v", err)
	}
}

func runSharedRateLimitLoad(t *testing.T) loadtest.Scenario {
	t.Helper()
	redisServer := miniredis.RunT(t)
	policy := DefaultRateLimitPolicy()
	policy.IP["READ"] = rateLimitSpec{
		capacity: 30,
		window:   time.Minute,
	}
	policy.MaxInflight = 128
	first := newRateLimitLoadServer(
		t,
		NewRuntimeRateLimiter(
			ratelimit.NewRedisLimiter(redisServer.Addr()),
			policy,
		),
		0,
	)
	second := newRateLimitLoadServer(
		t,
		NewRuntimeRateLimiter(
			ratelimit.NewRedisLimiter(redisServer.Addr()),
			policy,
		),
		0,
	)

	const requests = 120
	results := executeGatewayLoad(requests, 12, func(index int) string {
		if index%2 == 0 {
			return first + "/v1/account"
		}
		return second + "/v1/account"
	})
	classified := classifyGatewayLoad(
		results,
		http.StatusTooManyRequests,
		"RATE_LIMITED",
	)
	passed := classified.unexpected == 0 &&
		classified.successes == 30 &&
		classified.expectedRejected == 90 &&
		classified.missingRetryAfter == 0
	return loadtest.Scenario{
		Name:             "shared_rate_limit",
		Description:      "两个 Gateway 实例共享同一 Redis 令牌桶，READ 容量 30/分钟，12 并发发送 120 个请求。",
		Requests:         requests,
		ValidSamples:     requests,
		Successful:       classified.successes,
		ExpectedRejected: classified.expectedRejected,
		UnexpectedErrors: classified.unexpected,
		ErrorRate:        float64(classified.unexpected) / float64(requests),
		LatencyMS:        loadtest.SummarizeLatencies(classified.latencies),
		Notes: []string{
			"两个独立 RuntimeRateLimiter 指向同一 Redis",
			"允许：HTTP 200",
			"拒绝：HTTP 429 + RATE_LIMITED + Retry-After",
		},
		Passed: passed,
	}
}

func runGatewayInflightCapacityLoad(t *testing.T) loadtest.Scenario {
	t.Helper()
	redisServer := miniredis.RunT(t)
	policy := DefaultRateLimitPolicy()
	policy.IP["READ"] = rateLimitSpec{
		capacity: 1_000,
		window:   time.Minute,
	}
	policy.MaxInflight = 4
	server := newRateLimitLoadServer(
		t,
		NewRuntimeRateLimiter(
			ratelimit.NewRedisLimiter(redisServer.Addr()),
			policy,
		),
		60*time.Millisecond,
	)

	const requests = 24
	results := executeGatewayLoad(
		requests,
		requests,
		func(int) string { return server + "/v1/account" },
	)
	classified := classifyGatewayLoad(
		results,
		http.StatusTooManyRequests,
		"CAPACITY_EXCEEDED",
	)
	passed := classified.unexpected == 0 &&
		classified.successes == 4 &&
		classified.expectedRejected == 20 &&
		classified.missingRetryAfter == 0
	return loadtest.Scenario{
		Name:             "gateway_inflight_capacity",
		Description:      "Gateway 实例在途请求上限为 4，24 个并发请求同时进入时返回稳定容量拒绝。",
		Requests:         requests,
		ValidSamples:     requests,
		Successful:       classified.successes,
		ExpectedRejected: classified.expectedRejected,
		UnexpectedErrors: classified.unexpected,
		ErrorRate:        float64(classified.unexpected) / float64(requests),
		LatencyMS:        loadtest.SummarizeLatencies(classified.latencies),
		Notes: []string{
			"允许：HTTP 200",
			"拒绝：HTTP 429 + CAPACITY_EXCEEDED + Retry-After",
			"handler 固定执行 60ms",
		},
		Passed: passed,
	}
}

func newRateLimitLoadServer(
	t *testing.T,
	runtime *RuntimeRateLimiter,
	handlerDelay time.Duration,
) string {
	t.Helper()
	server := khttp.NewServer(khttp.Filter(RateLimitFilter(runtime)))
	server.Route("/").GET("/v1/account", func(ctx khttp.Context) error {
		if handlerDelay > 0 {
			time.Sleep(handlerDelay)
		}
		return ctx.Result(http.StatusOK, map[string]any{"ok": true})
	})
	ts := httptest.NewServer(server)
	t.Cleanup(ts.Close)
	return ts.URL
}

type gatewayLoadClassification struct {
	latencies         []time.Duration
	successes         int
	expectedRejected  int
	unexpected        int
	missingRetryAfter int
}

func classifyGatewayLoad(
	results []gatewayLoadResult,
	expectedStatus int,
	expectedCode string,
) gatewayLoadClassification {
	classified := gatewayLoadClassification{
		latencies: make([]time.Duration, 0, len(results)),
	}
	for _, result := range results {
		classified.latencies = append(
			classified.latencies,
			result.latency,
		)
		switch {
		case result.err != nil:
			classified.unexpected++
		case result.statusCode == http.StatusOK:
			classified.successes++
		case result.statusCode == expectedStatus &&
			result.code == expectedCode:
			classified.expectedRejected++
			if result.retryAfter == "" {
				classified.missingRetryAfter++
			}
		default:
			classified.unexpected++
		}
	}
	return classified
}

func executeGatewayLoad(
	requests int,
	concurrency int,
	urlAt func(index int) string,
) []gatewayLoadResult {
	results := make([]gatewayLoadResult, requests)
	jobs := make(chan int)
	client := &http.Client{Timeout: 5 * time.Second}
	var wait sync.WaitGroup
	for worker := 0; worker < concurrency; worker++ {
		wait.Add(1)
		go func() {
			defer wait.Done()
			for index := range jobs {
				started := time.Now()
				request, err := http.NewRequestWithContext(
					context.Background(),
					http.MethodGet,
					urlAt(index),
					nil,
				)
				if err != nil {
					results[index] = gatewayLoadResult{
						latency: time.Since(started),
						err:     err,
					}
					continue
				}
				response, err := client.Do(request)
				if err != nil {
					results[index] = gatewayLoadResult{
						latency: time.Since(started),
						err:     err,
					}
					continue
				}
				body, readErr := io.ReadAll(response.Body)
				response.Body.Close()
				code := ""
				if len(body) > 0 {
					var payload struct {
						Code string `json:"code"`
					}
					_ = json.Unmarshal(body, &payload)
					code = payload.Code
				}
				results[index] = gatewayLoadResult{
					latency:    time.Since(started),
					statusCode: response.StatusCode,
					code:       code,
					retryAfter: response.Header.Get("Retry-After"),
					err:        readErr,
				}
			}
		}()
	}
	for index := 0; index < requests; index++ {
		jobs <- index
	}
	close(jobs)
	wait.Wait()
	return results
}
