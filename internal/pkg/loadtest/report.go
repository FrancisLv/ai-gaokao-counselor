package loadtest

import (
	"encoding/json"
	"math"
	"os"
	"path/filepath"
	"sort"
	"time"
)

type LatencyStats struct {
	Samples int     `json:"samples"`
	P50MS   float64 `json:"p50_ms"`
	P95MS   float64 `json:"p95_ms"`
	P99MS   float64 `json:"p99_ms"`
	MaxMS   float64 `json:"max_ms"`
}

type Scenario struct {
	Name             string           `json:"name"`
	Description      string           `json:"description"`
	Requests         int              `json:"requests"`
	ValidSamples     int              `json:"valid_samples"`
	Successful       int              `json:"successful"`
	ExpectedRejected int              `json:"expected_rejected"`
	UnexpectedErrors int              `json:"unexpected_errors"`
	ErrorRate        float64          `json:"error_rate"`
	LatencyMS        LatencyStats     `json:"latency_ms"`
	QueuePeak        int              `json:"queue_peak,omitempty"`
	QueueWaitMS      *LatencyStats    `json:"queue_wait_ms,omitempty"`
	ProviderCalls    int              `json:"provider_calls"`
	Metrics          map[string]int64 `json:"metrics,omitempty"`
	Notes            []string         `json:"notes,omitempty"`
	Passed           bool             `json:"passed"`
}

type ComponentReport struct {
	Component string     `json:"component"`
	Scenarios []Scenario `json:"scenarios"`
}

func SummarizeLatencies(values []time.Duration) LatencyStats {
	if len(values) == 0 {
		return LatencyStats{}
	}
	sorted := append([]time.Duration(nil), values...)
	sort.Slice(sorted, func(i, j int) bool {
		return sorted[i] < sorted[j]
	})
	return LatencyStats{
		Samples: len(sorted),
		P50MS:   milliseconds(percentile(sorted, 0.50)),
		P95MS:   milliseconds(percentile(sorted, 0.95)),
		P99MS:   milliseconds(percentile(sorted, 0.99)),
		MaxMS:   milliseconds(sorted[len(sorted)-1]),
	}
}

func WriteJSON(path string, value any) error {
	if path == "" {
		return nil
	}
	body, err := json.MarshalIndent(value, "", "  ")
	if err != nil {
		return err
	}
	body = append(body, '\n')
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		return err
	}
	return os.WriteFile(path, body, 0o644)
}

func percentile(sorted []time.Duration, fraction float64) time.Duration {
	rank := int(math.Ceil(fraction * float64(len(sorted))))
	if rank < 1 {
		rank = 1
	}
	if rank > len(sorted) {
		rank = len(sorted)
	}
	return sorted[rank-1]
}

func milliseconds(value time.Duration) float64 {
	return math.Round(float64(value.Microseconds())) / 1000
}
