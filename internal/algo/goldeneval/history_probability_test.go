package goldeneval

import (
	"path/filepath"
	"strings"
	"testing"
)

func TestEvaluateGoldenDatasetCoversProbabilityAndTierGates(t *testing.T) {
	datasetDir := filepath.Join(
		"..", "..", "..", "data", "golden",
		"history-probability-hunan-2025-v0.1.1-draft",
	)

	report, err := EvaluateGoldenDataset(datasetDir, Options{
		GeneratedAt: "2026-12-25T12:00:00Z",
	})
	if err != nil {
		t.Fatalf("EvaluateGoldenDataset: %v", err)
	}

	if report.DatasetVersion != "history-probability-hunan-2025-v0.1.1-draft" {
		t.Fatalf("DatasetVersion = %q", report.DatasetVersion)
	}
	if report.HardGateStatus != "PASS" {
		t.Fatalf("HardGateStatus = %q, metrics=%+v", report.HardGateStatus, report.Metrics)
	}
	if report.ReleaseGateStatus != "BLOCKED_PENDING_SIGNOFF" {
		t.Fatalf("ReleaseGateStatus = %q, want BLOCKED_PENDING_SIGNOFF", report.ReleaseGateStatus)
	}
	if report.AuthoritativeQuality {
		t.Fatal("未签核草稿不得成为权威质量证明")
	}
	if report.Metrics.CaseCount != 10 || report.Metrics.PassedCaseCount != 10 {
		t.Fatalf("case metrics = %+v, want 10/10", report.Metrics)
	}
	if !report.Checks.Monotonicity ||
		!report.Checks.ProbabilityBounds ||
		!report.Checks.ConfidenceMapping ||
		!report.Checks.SingleYearSafeGate ||
		!report.Checks.LegacyV1Compatibility {
		t.Fatalf("algorithm checks = %+v, want all true", report.Checks)
	}
	if len(report.Distribution.GateFindings) != 0 {
		t.Fatalf(
			"v2 分布门禁不应触发系统性偏移: %+v",
			report.Distribution.GateFindings,
		)
	}
	if len(report.Distribution.V1BaselineFindings) == 0 {
		t.Fatal("v1 对照应暴露单年概率被集中抹平的问题")
	}
	if report.Distribution.TierChangeCount == 0 {
		t.Fatal("v1→v2 报告应至少识别一条真实档位变化")
	}
}

func TestEvaluateSignedGoldenDatasetPassesReleaseGate(t *testing.T) {
	datasetDir := filepath.Join(
		"..", "..", "..", "data", "golden",
		"history-probability-hunan-2025-v0.1.1",
	)

	report, err := EvaluateGoldenDataset(datasetDir, Options{
		GeneratedAt:   "2026-12-25T12:00:00Z",
		GitSHA:        strings.Repeat("a", 40),
		WorktreeDirty: false,
	})
	if err != nil {
		t.Fatalf("EvaluateGoldenDataset: %v", err)
	}
	if report.DatasetVersion != "history-probability-hunan-2025-v0.1.1" {
		t.Fatalf("DatasetVersion = %q", report.DatasetVersion)
	}
	if report.HardGateStatus != "PASS" {
		t.Fatalf("HardGateStatus = %q", report.HardGateStatus)
	}
	if report.ReleaseGateStatus != "PASS" {
		t.Fatalf(
			"ReleaseGateStatus = %q, want PASS",
			report.ReleaseGateStatus,
		)
	}
	if !report.AuthoritativeQuality {
		t.Fatal("已签核 golden 应标记为权威质量证据")
	}
	if report.Metrics.CaseCount != 10 ||
		report.Metrics.PassedCaseCount != 10 {
		t.Fatalf("case metrics = %+v, want 10/10", report.Metrics)
	}
	if len(report.Distribution.GateFindings) != 0 {
		t.Fatalf(
			"v2 分布门禁不应触发系统性偏移: %+v",
			report.Distribution.GateFindings,
		)
	}
}
