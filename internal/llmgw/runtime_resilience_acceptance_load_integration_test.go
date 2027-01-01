//go:build integration

package llmgw_test

import (
	"context"
	"fmt"
	"os"
	"sync"
	"testing"
	"time"

	"github.com/alicebob/miniredis/v2"
	kerrors "github.com/go-kratos/kratos/v2/errors"
	"github.com/google/uuid"

	"github.com/choucisan/ai-gaokao-counselor/internal/llmgw"
	"github.com/choucisan/ai-gaokao-counselor/internal/pkg/loadtest"
	"github.com/choucisan/ai-gaokao-counselor/internal/pkg/ratelimit"
)

type loadCallResult struct {
	latency time.Duration
	err     error
}

type classifiedLoadResults struct {
	latencies      []time.Duration
	successes      int
	expectedByCode map[string]int
	unexpected     []string
}

func runConcurrentLoad(
	ctx context.Context,
	requests int,
	concurrency int,
	call func(index int) error,
) []loadCallResult {
	if concurrency < 1 {
		concurrency = 1
	}
	results := make([]loadCallResult, requests)
	jobs := make(chan int)
	var wait sync.WaitGroup
	for worker := 0; worker < concurrency; worker++ {
		wait.Add(1)
		go func() {
			defer wait.Done()
			for index := range jobs {
				started := time.Now()
				err := call(index)
				results[index] = loadCallResult{
					latency: time.Since(started),
					err:     err,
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

func classifyLoadResults(
	results []loadCallResult,
	expectedReasons ...string,
) classifiedLoadResults {
	expected := make(map[string]struct{}, len(expectedReasons))
	for _, reason := range expectedReasons {
		expected[reason] = struct{}{}
	}
	classified := classifiedLoadResults{
		latencies:      make([]time.Duration, 0, len(results)),
		expectedByCode: map[string]int{},
	}
	for _, result := range results {
		classified.latencies = append(
			classified.latencies,
			result.latency,
		)
		if result.err == nil {
			classified.successes++
			continue
		}
		reason := kerrors.Reason(result.err)
		if _, ok := expected[reason]; ok {
			classified.expectedByCode[reason]++
			continue
		}
		classified.unexpected = append(
			classified.unexpected,
			fmt.Sprintf("%s: %v", reason, result.err),
		)
	}
	return classified
}

func successfulProviderResponse(content string) llmgw.ProviderResponse {
	return llmgw.ProviderResponse{
		Content:      content,
		InputTokens:  100,
		OutputTokens: 50,
		FinishReason: "STOP",
		UsageStatus:  llmgw.ProviderUsageTrusted,
	}
}

func TestRuntimeResilienceAcceptanceLoad(t *testing.T) {
	scenarios := make([]loadtest.Scenario, 0, 6)
	scenarios = append(scenarios, collectLoadScenario(
		t,
		"normal",
		runRuntimeLoadNormal,
	))
	scenarios = append(scenarios, collectLoadScenario(
		t,
		"provider_capacity",
		runRuntimeLoadProviderCapacity,
	))
	scenarios = append(scenarios, collectLoadScenario(
		t,
		"account_budget_reject",
		runRuntimeLoadAccountBudgetReject,
	))
	scenarios = append(scenarios, collectLoadScenario(
		t,
		"global_budget_reject",
		runRuntimeLoadGlobalBudgetReject,
	))
	scenarios = append(scenarios, collectLoadScenario(
		t,
		"circuit_recovery",
		runRuntimeLoadCircuitRecovery,
	))
	scenarios = append(scenarios, collectLoadScenario(
		t,
		"emergency_stop",
		runRuntimeLoadEmergencyStop,
	))

	report := loadtest.ComponentReport{
		Component: "llm_gateway",
		Scenarios: scenarios,
	}
	if err := loadtest.WriteJSON(
		os.Getenv("RUNTIME_LOAD_LLMGW_REPORT"),
		report,
	); err != nil {
		t.Fatalf("写入 LLM Gateway 压测结果: %v", err)
	}
}

func collectLoadScenario(
	t *testing.T,
	name string,
	run func(*testing.T) loadtest.Scenario,
) loadtest.Scenario {
	t.Helper()
	var scenario loadtest.Scenario
	t.Run(name, func(subtest *testing.T) {
		scenario = run(subtest)
		if !scenario.Passed {
			subtest.Fatalf("场景未通过: %+v", scenario)
		}
	})
	return scenario
}

func runRuntimeLoadNormal(t *testing.T) loadtest.Scenario {
	fixture := newLLMTestFixture(t)
	fixture.seedPrincipalBudget(t, 100_000_000)
	provider := &fakeProvider{
		response: successfulProviderResponse("normal-ok"),
		onCall: func(context.Context) {
			time.Sleep(5 * time.Millisecond)
		},
	}
	client := fixture.chatClientWithOptions(
		t,
		provider,
		llmgw.WithRetryPolicy(0, 0, 0, nil),
	)

	const samples = 100
	concurrencyLevels := []int{1, 4, 8, 16}
	var (
		latencies  []time.Duration
		successes  int
		unexpected []string
	)
	for _, concurrency := range concurrencyLevels {
		phaseSamples := samples / len(concurrencyLevels)
		results := runConcurrentLoad(
			context.Background(),
			phaseSamples,
			concurrency,
			func(index int) error {
				_, err := client.Chat(
					trustedChatContext(fixture.principal),
					fixture.chatRequest(fmt.Sprintf(
						"logical-runtime-normal-c%02d-%03d",
						concurrency,
						index,
					)),
				)
				return err
			},
		)
		classified := classifyLoadResults(results)
		latencies = append(latencies, classified.latencies...)
		successes += classified.successes
		unexpected = append(unexpected, classified.unexpected...)
	}

	reserved, settled, attempts := readPrincipalBudgetState(
		t,
		fixture,
	)
	providerCalls := len(provider.callsSnapshot())
	passed := len(unexpected) == 0 &&
		successes == samples &&
		providerCalls == samples &&
		attempts == samples &&
		reserved == 0 &&
		settled > 0
	return loadtest.Scenario{
		Name:             "normal",
		Description:      "100 个成功样本，按 1/4/8/16 并发分档执行真实 PostgreSQL 预算预占与结算。",
		Requests:         samples,
		ValidSamples:     samples,
		Successful:       successes,
		ExpectedRejected: 0,
		UnexpectedErrors: len(unexpected),
		ErrorRate:        float64(len(unexpected)) / float64(samples),
		LatencyMS:        loadtest.SummarizeLatencies(latencies),
		ProviderCalls:    providerCalls,
		Metrics: map[string]int64{
			"provider_attempts":  int64(attempts),
			"reserved_micro_usd": reserved,
			"settled_micro_usd":  settled,
		},
		Notes: []string{
			"并发分档：1、4、8、16",
			"fake provider 每次固定延迟 5ms",
		},
		Passed: passed,
	}
}

func runRuntimeLoadProviderCapacity(
	t *testing.T,
) loadtest.Scenario {
	fixture := newLLMTestFixture(t)
	fixture.seedPrincipalBudget(t, 100_000_000)
	provider := &fakeProvider{
		response: successfulProviderResponse("capacity-ok"),
		onCall: func(context.Context) {
			time.Sleep(60 * time.Millisecond)
		},
	}
	redisServer := miniredis.RunT(t)
	limiter := ratelimit.NewRedisLimiter(redisServer.Addr())
	client := fixture.chatClientWithOptions(
		t,
		provider,
		llmgw.WithProviderConcurrency(
			limiter,
			2,
			2,
			15*time.Millisecond,
		),
		llmgw.WithRetryPolicy(0, 0, 0, nil),
	)
	const requests = 24
	results := runConcurrentLoad(
		context.Background(),
		requests,
		12,
		func(index int) error {
			_, err := client.Chat(
				trustedChatContext(fixture.principal),
				fixture.chatRequest(fmt.Sprintf(
					"logical-runtime-provider-capacity-%03d",
					index,
				)),
			)
			return err
		},
	)
	classified := classifyLoadResults(
		results,
		llmgw.ReasonProviderCapacityExceeded,
	)
	providerCalls := len(provider.callsSnapshot())
	reserved, settled, attempts := readPrincipalBudgetState(
		t,
		fixture,
	)
	var logicalCalls int
	if err := fixture.pool.QueryRow(context.Background(),
		`SELECT count(*) FROM llm_logical_call`,
	).Scan(&logicalCalls); err != nil {
		t.Fatalf("统计 logical call: %v", err)
	}
	passed := len(classified.unexpected) == 0 &&
		classified.successes > 0 &&
		classified.expectedByCode[llmgw.ReasonProviderCapacityExceeded] > 0 &&
		providerCalls == classified.successes &&
		attempts == classified.successes &&
		logicalCalls == classified.successes &&
		reserved == 0
	return loadtest.Scenario{
		Name:             "provider_capacity",
		Description:      "模型全局/单模型并发上限为 2、等待 15ms，观察成功执行和有界容量拒绝。",
		Requests:         requests,
		ValidSamples:     classified.successes + classified.expectedByCode[llmgw.ReasonProviderCapacityExceeded],
		Successful:       classified.successes,
		ExpectedRejected: classified.expectedByCode[llmgw.ReasonProviderCapacityExceeded],
		UnexpectedErrors: len(classified.unexpected),
		ErrorRate:        float64(len(classified.unexpected)) / float64(requests),
		LatencyMS:        loadtest.SummarizeLatencies(classified.latencies),
		ProviderCalls:    providerCalls,
		Metrics: map[string]int64{
			"provider_attempts":  int64(attempts),
			"logical_calls":      int64(logicalCalls),
			"reserved_micro_usd": reserved,
			"settled_micro_usd":  settled,
		},
		Notes: []string{
			"provider 并发上限：全局 2、单模型 2",
			"有界等待：15ms",
			"fake provider 每次固定延迟 60ms",
		},
		Passed: passed,
	}
}

func runRuntimeLoadAccountBudgetReject(
	t *testing.T,
) loadtest.Scenario {
	fixture := newLLMTestFixture(t)
	fixture.seedPrincipalBudget(t, 5_000)
	provider := &fakeProvider{
		response: successfulProviderResponse("account-budget-ok"),
		onCall: func(context.Context) {
			time.Sleep(20 * time.Millisecond)
		},
	}
	client := fixture.chatClientWithOptions(
		t,
		provider,
		llmgw.WithRetryPolicy(0, 0, 0, nil),
	)
	const requests = 48
	results := runConcurrentLoad(
		context.Background(),
		requests,
		12,
		func(index int) error {
			_, err := client.Chat(
				trustedChatContext(fixture.principal),
				fixture.chatRequest(fmt.Sprintf(
					"logical-runtime-account-budget-%03d",
					index,
				)),
			)
			return err
		},
	)
	classified := classifyLoadResults(
		results,
		llmgw.ReasonAccountBudgetExceeded,
	)
	providerCalls := len(provider.callsSnapshot())
	reserved, settled, attempts := readPrincipalBudgetState(
		t,
		fixture,
	)
	passed := len(classified.unexpected) == 0 &&
		classified.successes > 0 &&
		classified.expectedByCode[llmgw.ReasonAccountBudgetExceeded] > 0 &&
		providerCalls == classified.successes &&
		attempts == classified.successes &&
		reserved == 0 &&
		reserved+settled <= 5_000
	return loadtest.Scenario{
		Name:             "account_budget_reject",
		Description:      "账号可用额度为 5000 USD_MICRO，12 并发提交 48 个请求，验证原子预占与拒绝。",
		Requests:         requests,
		ValidSamples:     classified.successes + classified.expectedByCode[llmgw.ReasonAccountBudgetExceeded],
		Successful:       classified.successes,
		ExpectedRejected: classified.expectedByCode[llmgw.ReasonAccountBudgetExceeded],
		UnexpectedErrors: len(classified.unexpected),
		ErrorRate:        float64(len(classified.unexpected)) / float64(requests),
		LatencyMS:        loadtest.SummarizeLatencies(classified.latencies),
		ProviderCalls:    providerCalls,
		Metrics: map[string]int64{
			"limit_micro_usd":    5_000,
			"reserved_micro_usd": reserved,
			"settled_micro_usd":  settled,
			"provider_attempts":  int64(attempts),
		},
		Notes: []string{
			"并发度：12",
			"拒绝码：ACCOUNT_BUDGET_EXCEEDED",
		},
		Passed: passed,
	}
}

func runRuntimeLoadGlobalBudgetReject(
	t *testing.T,
) loadtest.Scenario {
	fixture := newLLMTestFixture(t)
	fixture.seedPrincipalBudget(t, 100_000_000)
	provider := &fakeProvider{
		response: successfulProviderResponse("global-budget-ok"),
		onCall: func(context.Context) {
			time.Sleep(20 * time.Millisecond)
		},
	}
	client := fixture.chatClientWithOptions(
		t,
		provider,
		llmgw.WithBudgetPolicy(llmgw.BudgetPolicy{
			GlobalDailyLimitMicroUSD: 5_000,
			BillingTimezone:          "Asia/Shanghai",
		}),
		llmgw.WithRetryPolicy(0, 0, 0, nil),
	)
	const requests = 48
	results := runConcurrentLoad(
		context.Background(),
		requests,
		12,
		func(index int) error {
			_, err := client.Chat(
				trustedChatContext(fixture.principal),
				fixture.chatRequest(fmt.Sprintf(
					"logical-runtime-global-budget-%03d",
					index,
				)),
			)
			return err
		},
	)
	classified := classifyLoadResults(
		results,
		llmgw.ReasonGlobalBudgetExceeded,
	)
	providerCalls := len(provider.callsSnapshot())
	var reserved, settled int64
	var attempts int
	if err := fixture.pool.QueryRow(context.Background(), `
		SELECT COALESCE(SUM(reserved_micro_usd), 0),
		       COALESCE(SUM(settled_micro_usd), 0)
		FROM llm_platform_budget_period
	`).Scan(&reserved, &settled); err != nil {
		t.Fatalf("读取全站预算: %v", err)
	}
	if err := fixture.pool.QueryRow(context.Background(),
		`SELECT count(*) FROM llm_provider_attempt`,
	).Scan(&attempts); err != nil {
		t.Fatalf("统计 provider attempt: %v", err)
	}
	passed := len(classified.unexpected) == 0 &&
		classified.successes > 0 &&
		classified.expectedByCode[llmgw.ReasonGlobalBudgetExceeded] > 0 &&
		providerCalls == classified.successes &&
		attempts == classified.successes &&
		reserved == 0 &&
		reserved+settled <= 5_000
	return loadtest.Scenario{
		Name:             "global_budget_reject",
		Description:      "全站日预算为 5000 USD_MICRO，12 并发提交 48 个请求，验证共享费用保险丝。",
		Requests:         requests,
		ValidSamples:     classified.successes + classified.expectedByCode[llmgw.ReasonGlobalBudgetExceeded],
		Successful:       classified.successes,
		ExpectedRejected: classified.expectedByCode[llmgw.ReasonGlobalBudgetExceeded],
		UnexpectedErrors: len(classified.unexpected),
		ErrorRate:        float64(len(classified.unexpected)) / float64(requests),
		LatencyMS:        loadtest.SummarizeLatencies(classified.latencies),
		ProviderCalls:    providerCalls,
		Metrics: map[string]int64{
			"limit_micro_usd":    5_000,
			"reserved_micro_usd": reserved,
			"settled_micro_usd":  settled,
			"provider_attempts":  int64(attempts),
		},
		Notes: []string{
			"并发度：12",
			"拒绝码：GLOBAL_BUDGET_EXCEEDED",
		},
		Passed: passed,
	}
}

func runRuntimeLoadCircuitRecovery(
	t *testing.T,
) loadtest.Scenario {
	fixture := newLLMTestFixture(t)
	fixture.seedPrincipalBudget(t, 100_000_000)
	provider := &fakeProvider{}
	redisServer := miniredis.RunT(t)
	breaker := ratelimit.NewRedisCircuitBreaker(
		redisServer.Addr(),
		2,
		80*time.Millisecond,
	)
	client := fixture.chatClientWithOptions(
		t,
		provider,
		llmgw.WithProviderCircuit(breaker),
		llmgw.WithRetryPolicy(0, 0, 0, nil),
	)
	failure := &llmgw.ProviderFailure{
		Code:      llmgw.ReasonProviderUnavailable,
		Retryable: false,
	}

	var latencies []time.Duration
	counts := map[string]int{}
	unexpected := 0
	for index := 0; index < 2; index++ {
		provider.setBehavior(llmgw.ProviderResponse{}, failure)
		started := time.Now()
		_, err := client.Chat(
			trustedChatContext(fixture.principal),
			fixture.chatRequest(fmt.Sprintf(
				"logical-runtime-circuit-fail-%02d",
				index,
			)),
		)
		latencies = append(latencies, time.Since(started))
		reason := kerrors.Reason(err)
		if reason != llmgw.ReasonProviderUnavailable {
			unexpected++
		} else {
			counts[reason]++
		}
	}

	provider.setBehavior(
		successfulProviderResponse("circuit-must-reject"),
		nil,
	)
	started := time.Now()
	_, err := client.Chat(
		trustedChatContext(fixture.principal),
		fixture.chatRequest("logical-runtime-circuit-open"),
	)
	latencies = append(latencies, time.Since(started))
	if kerrors.Reason(err) != llmgw.ReasonProviderCircuitOpen {
		unexpected++
	} else {
		counts[llmgw.ReasonProviderCircuitOpen]++
	}
	openCalls := len(provider.callsSnapshot())

	time.Sleep(100 * time.Millisecond)
	provider.setBehavior(
		successfulProviderResponse("circuit-recovered"),
		nil,
	)
	successes := 0
	for index := 0; index < 2; index++ {
		started := time.Now()
		_, err := client.Chat(
			trustedChatContext(fixture.principal),
			fixture.chatRequest(fmt.Sprintf(
				"logical-runtime-circuit-recover-%02d",
				index,
			)),
		)
		latencies = append(latencies, time.Since(started))
		if err == nil {
			successes++
		} else {
			unexpected++
		}
	}
	providerCalls := len(provider.callsSnapshot())
	passed := unexpected == 0 &&
		counts[llmgw.ReasonProviderUnavailable] == 2 &&
		counts[llmgw.ReasonProviderCircuitOpen] == 1 &&
		openCalls == 2 &&
		successes == 2 &&
		providerCalls == 4
	return loadtest.Scenario{
		Name:         "circuit_recovery",
		Description:  "共享 Redis 熔断阈值 2、打开 80ms，注入供应商失败后验证 OPEN 快速拒绝与 HALF_OPEN 恢复。",
		Requests:     5,
		ValidSamples: 5,
		Successful:   successes,
		ExpectedRejected: counts[llmgw.ReasonProviderUnavailable] +
			counts[llmgw.ReasonProviderCircuitOpen],
		UnexpectedErrors: unexpected,
		ErrorRate:        float64(unexpected) / 5,
		LatencyMS:        loadtest.SummarizeLatencies(latencies),
		ProviderCalls:    providerCalls,
		Metrics: map[string]int64{
			"open_rejections": int64(counts[llmgw.ReasonProviderCircuitOpen]),
			"recovery_calls":  int64(successes),
		},
		Notes: []string{
			"故障注入：2 次 PROVIDER_UNAVAILABLE",
			"OPEN 期间 provider 调用保持为 2",
			"冷却后半开探测成功并恢复 CLOSED",
		},
		Passed: passed,
	}
}

func runRuntimeLoadEmergencyStop(
	t *testing.T,
) loadtest.Scenario {
	fixture := newLLMTestFixture(t)
	fixture.seedPrincipalBudget(t, 100_000_000)
	provider := &fakeProvider{
		response: successfulProviderResponse("emergency-resumed"),
	}
	client := fixture.chatClientWithOptions(
		t,
		provider,
		llmgw.WithRetryPolicy(0, 0, 0, nil),
	)
	actorID := uuid.NewString()
	if _, err := fixture.pool.Exec(context.Background(), `
		UPDATE llm_runtime_control
		SET stop_new_model_calls = TRUE,
		    updated_by_employee_id = $1,
		    update_reason = 'runtime load acceptance',
		    updated_at = NOW()
		WHERE control_id = 1
	`, actorID); err != nil {
		t.Fatalf("开启紧急停止: %v", err)
	}
	started := time.Now()
	_, stoppedErr := client.Chat(
		trustedChatContext(fixture.principal),
		fixture.chatRequest("logical-runtime-emergency-stop"),
	)
	latencies := []time.Duration{time.Since(started)}
	if _, err := fixture.pool.Exec(context.Background(), `
		UPDATE llm_runtime_control
		SET stop_new_model_calls = FALSE,
		    updated_by_employee_id = NULL,
		    update_reason = NULL,
		    updated_at = NOW()
		WHERE control_id = 1
	`); err != nil {
		t.Fatalf("恢复模型调用: %v", err)
	}
	started = time.Now()
	_, resumeErr := client.Chat(
		trustedChatContext(fixture.principal),
		fixture.chatRequest("logical-runtime-emergency-resume"),
	)
	latencies = append(latencies, time.Since(started))

	unexpected := 0
	expectedStopped := 0
	if kerrors.Reason(stoppedErr) != llmgw.ReasonModelCallsDisabled {
		unexpected++
	} else {
		expectedStopped++
	}
	successes := 0
	if resumeErr == nil {
		successes++
	} else {
		unexpected++
	}
	providerCalls := len(provider.callsSnapshot())
	passed := unexpected == 0 &&
		expectedStopped == 1 &&
		successes == 1 &&
		providerCalls == 1
	return loadtest.Scenario{
		Name:             "emergency_stop",
		Description:      "开启全站紧急停止后新模型调用失败关闭，恢复后只允许新的成功调用进入 provider。",
		Requests:         2,
		ValidSamples:     2,
		Successful:       successes,
		ExpectedRejected: expectedStopped,
		UnexpectedErrors: unexpected,
		ErrorRate:        float64(unexpected) / 2,
		LatencyMS:        loadtest.SummarizeLatencies(latencies),
		ProviderCalls:    providerCalls,
		Notes: []string{
			"开启时拒绝码：MODEL_CALLS_DISABLED",
			"关闭后新调用恢复成功",
		},
		Passed: passed,
	}
}

func readPrincipalBudgetState(
	t *testing.T,
	fixture *llmTestFixture,
) (reserved int64, settled int64, attempts int) {
	t.Helper()
	if err := fixture.pool.QueryRow(context.Background(), `
		SELECT reserved_micro_usd, settled_micro_usd
		FROM llm_principal_budget_account
		WHERE principal_id = $1
	`, fixture.principal).Scan(&reserved, &settled); err != nil {
		t.Fatalf("读取账号预算: %v", err)
	}
	if err := fixture.pool.QueryRow(context.Background(),
		`SELECT count(*) FROM llm_provider_attempt`,
	).Scan(&attempts); err != nil {
		t.Fatalf("统计 provider attempt: %v", err)
	}
	return reserved, settled, attempts
}
