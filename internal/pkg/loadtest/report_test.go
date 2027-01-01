package loadtest

import (
	"testing"
	"time"
)

func TestSummarizeLatenciesUsesNearestRank(t *testing.T) {
	values := []time.Duration{
		10 * time.Millisecond,
		20 * time.Millisecond,
		30 * time.Millisecond,
		40 * time.Millisecond,
		50 * time.Millisecond,
	}
	stats := SummarizeLatencies(values)
	if stats.Samples != 5 ||
		stats.P50MS != 30 ||
		stats.P95MS != 50 ||
		stats.P99MS != 50 ||
		stats.MaxMS != 50 {
		t.Fatalf("latency stats = %+v", stats)
	}
}
