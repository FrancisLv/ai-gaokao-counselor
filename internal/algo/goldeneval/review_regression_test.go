package goldeneval

import (
	"encoding/json"
	"path/filepath"
	"strings"
	"testing"
)

func TestEvaluateGoldenDatasetRejectsAllZeroGitIdentity(t *testing.T) {
	datasetDir := filepath.Join(
		"..", "..", "..", "data", "golden",
		"history-probability-hunan-2025-v0.1.1-draft",
	)

	_, err := EvaluateGoldenDataset(datasetDir, Options{
		GeneratedAt: "2026-12-25T12:00:00Z",
		GitSHA:      strings.Repeat("0", 40),
	})
	if err == nil {
		t.Fatal("all-zero git_sha must fail closed")
	}
	if !strings.Contains(err.Error(), "git_sha") {
		t.Fatalf("error=%q, want git_sha detail", err)
	}
}

func TestEvaluateGoldenDatasetDoesNotFabricateLegacyObservedProbability(t *testing.T) {
	datasetDir := filepath.Join(
		"..", "..", "..", "data", "golden",
		"history-probability-hunan-2025-v0.1.1-draft",
	)
	report, err := EvaluateGoldenDataset(datasetDir, Options{
		GeneratedAt: "2026-12-25T12:00:00Z",
		GitSHA:      strings.Repeat("a", 40),
	})
	if err != nil {
		t.Fatalf("EvaluateGoldenDataset: %v", err)
	}
	encoded, err := json.Marshal(report.CaseResults)
	if err != nil {
		t.Fatalf("marshal case results: %v", err)
	}
	var rows []map[string]any
	if err := json.Unmarshal(encoded, &rows); err != nil {
		t.Fatalf("unmarshal case results: %v", err)
	}
	for _, row := range rows {
		if row["case_id"] != "far-behind-1pct" {
			continue
		}
		actual, ok := row["actual_v1"].(map[string]any)
		if !ok {
			t.Fatalf("actual_v1=%#v, want object", row["actual_v1"])
		}
		if actual["included"] != false {
			t.Fatalf("actual_v1.included=%#v, want false", actual["included"])
		}
		if _, present := actual["historical_estimation_probability"]; present {
			t.Fatalf(
				"actual_v1=%#v must not fabricate a probability for an absent candidate",
				actual,
			)
		}
		return
	}
	t.Fatal("far-behind-1pct case not found")
}

func TestValidateManifestReportsHashErrorsInStableOrder(t *testing.T) {
	manifest := DatasetManifest{
		DatasetVersion:              "history-probability-test",
		DatasetSHA256:               "invalid-dataset",
		CasesFile:                   "cases.jsonl",
		CasesSHA256:                 "invalid-cases",
		CohortFile:                  "cohort.json",
		CohortSHA256:                "invalid-cohort",
		CaseCount:                   1,
		RequiredCoverage:            []string{"single_year_far_above"},
		CoverageCounts:              map[string]int{"single_year_far_above": 1},
		EvaluationContractVersion:   "history-probability-eval-v1",
		ReleaseID:                   "rel-test",
		CreatedAt:                   "2026-12-25T12:00:00+08:00",
		Owner:                       "Francis",
		OwnerStatus:                 OwnerStatusDraft,
		Immutable:                   true,
		PrimaryAlgorithmVersion:     "weighted-hit-v2",
		LegacyAlgorithmVersion:      "weighted-hit-v1",
		ProbabilityParameterVersion: "weighted-hit-v2-defaults",
		Parameters: Parameters{
			WindowYears:          3,
			DecayFactor:          0.7,
			CriticalMargin:       0.002,
			HitStrengthBandWidth: 0.02,
			RushThreshold:        0.2,
			StableThreshold:      0.5,
			SafeThreshold:        0.8,
			MinMappingConfidence: 0.6,
			MinSafeGuardYears:    2,
			HighConfidenceYears:  3,
		},
		BoundaryProbe: BoundaryProbe{
			RushThreshold: 0.01,
			CaseIDs:       []string{"probe"},
		},
	}

	for iteration := 0; iteration < 50; iteration++ {
		err := validateManifest("/tmp/history-probability-test", manifest)
		if err == nil {
			t.Fatal("invalid hashes must be rejected")
		}
		if !strings.Contains(err.Error(), "dataset_sha256") {
			t.Fatalf("error=%q, want deterministic dataset_sha256 first", err)
		}
	}
}

func TestSingleYearMonotonicityUsesStableTieBreak(t *testing.T) {
	low := CohortCandidate{
		CandidateID: "a-low",
		CohortGroup: "single_year",
		History: []HistoryInput{{
			Year:         2024,
			GroupMinRank: 5000,
			TotalCount:   20000,
		}},
	}
	high := CohortCandidate{
		CandidateID: "b-high",
		CohortGroup: "single_year",
		History: []HistoryInput{{
			Year:         2024,
			GroupMinRank: 5000,
			TotalCount:   10000,
		}},
	}
	highTwo := high
	highTwo.CandidateID = "c-high"
	highThree := high
	highThree.CandidateID = "d-high"
	outcomes := map[string]CohortCandidateOutcome{
		low.CandidateID: {
			CandidateID: low.CandidateID,
			Included:    true,
			HitStrength: 0.0,
			Probability: 0.01,
		},
		high.CandidateID: {
			CandidateID: high.CandidateID,
			Included:    true,
			HitStrength: 1.0,
			Probability: 0.99,
		},
		highTwo.CandidateID: {
			CandidateID: highTwo.CandidateID,
			Included:    true,
			HitStrength: 1.0,
			Probability: 0.99,
		},
		highThree.CandidateID: {
			CandidateID: highThree.CandidateID,
			Included:    true,
			HitStrength: 1.0,
			Probability: 0.99,
		},
	}

	if !singleYearMonotonicity(
		[]CohortCandidate{low, high, highTwo, highThree},
		outcomes,
	) {
		t.Fatal("monotonicity must not depend on equal-rank input order")
	}
	if !singleYearMonotonicity(
		[]CohortCandidate{highThree, highTwo, high, low},
		outcomes,
	) {
		t.Fatal("monotonicity must use a total tie-break order")
	}
}
