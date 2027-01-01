//go:build integration

package llmgw_test

import (
	"context"
	"fmt"
	"math"
	"sort"
	"sync"
	"testing"
	"time"

	"github.com/choucisan/ai-gaokao-counselor/internal/llmgw"
)

func TestRuntimeResilienceLoad100ValidSamples(t *testing.T) {
	fixture := newLLMTestFixture(t)
	fixture.seedPrincipalBudget(t, 100_000_000)
	provider := &fakeProvider{
		response: llmgw.ProviderResponse{
			Content:      "ok",
			InputTokens:  100,
			OutputTokens: 50,
			FinishReason: "STOP",
			UsageStatus:  llmgw.ProviderUsageTrusted,
		},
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
	const concurrency = 8
	latencies := make([]time.Duration, samples)
	errs := make(chan error, samples)
	jobs := make(chan int)
	var wg sync.WaitGroup
	for worker := 0; worker < concurrency; worker++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			for index := range jobs {
				started := time.Now()
				_, err := client.Chat(
					trustedChatContext(fixture.principal),
					fixture.chatRequest(
						fmt.Sprintf("logical-runtime-load-%03d", index),
					),
				)
				latencies[index] = time.Since(started)
				if err != nil {
					errs <- err
				}
			}
		}()
	}
	for i := 0; i < samples; i++ {
		jobs <- i
	}
	close(jobs)
	wg.Wait()
	close(errs)
	for err := range errs {
		t.Fatalf("load sample failed: %v", err)
	}
	if calls := provider.callsSnapshot(); len(calls) != samples {
		t.Fatalf("provider calls = %d, want %d", len(calls), samples)
	}
	sort.Slice(latencies, func(i, j int) bool {
		return latencies[i] < latencies[j]
	})
	p95 := latencies[int(math.Floor(float64(samples-1)*0.95))]
	p99 := latencies[int(math.Floor(float64(samples-1)*0.99))]
	t.Logf(
		"runtime resilience load: samples=%d error_rate=0 p95=%s p99=%s",
		samples,
		p95,
		p99,
	)
}
