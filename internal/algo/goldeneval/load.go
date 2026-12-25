package goldeneval

import (
	"bufio"
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"time"
)

func LoadGoldenDataset(datasetDir string) (GoldenDataset, error) {
	root := filepath.Clean(datasetDir)
	manifestBytes, err := os.ReadFile(filepath.Join(root, "manifest.json"))
	if err != nil {
		return GoldenDataset{}, fmt.Errorf("read manifest: %w", err)
	}
	var manifest DatasetManifest
	if err := json.Unmarshal(manifestBytes, &manifest); err != nil {
		return GoldenDataset{}, fmt.Errorf("decode manifest: %w", err)
	}
	if err := validateManifest(root, manifest); err != nil {
		return GoldenDataset{}, err
	}

	casesBytes, err := os.ReadFile(filepath.Join(root, manifest.CasesFile))
	if err != nil {
		return GoldenDataset{}, fmt.Errorf("read cases: %w", err)
	}
	if sha256Hex(casesBytes) != manifest.CasesSHA256 {
		return GoldenDataset{}, fmt.Errorf("cases_sha256 does not match manifest")
	}
	cohortBytes, err := os.ReadFile(filepath.Join(root, manifest.CohortFile))
	if err != nil {
		return GoldenDataset{}, fmt.Errorf("read cohort: %w", err)
	}
	if sha256Hex(cohortBytes) != manifest.CohortSHA256 {
		return GoldenDataset{}, fmt.Errorf("cohort_sha256 does not match manifest")
	}
	if combinedDatasetSHA256(casesBytes, cohortBytes) != manifest.DatasetSHA256 {
		return GoldenDataset{}, fmt.Errorf("dataset_sha256 does not match manifest")
	}

	cases, err := decodeCases(casesBytes)
	if err != nil {
		return GoldenDataset{}, err
	}
	if len(cases) != manifest.CaseCount {
		return GoldenDataset{}, fmt.Errorf(
			"case_count=%d does not match decoded cases=%d",
			manifest.CaseCount,
			len(cases),
		)
	}
	if err := validateCases(cases, manifest); err != nil {
		return GoldenDataset{}, err
	}
	var cohort Cohort
	if err := json.Unmarshal(cohortBytes, &cohort); err != nil {
		return GoldenDataset{}, fmt.Errorf("decode cohort: %w", err)
	}
	if err := validateCohort(cohort, manifest); err != nil {
		return GoldenDataset{}, err
	}
	return GoldenDataset{
		Manifest: manifest,
		Cases:    cases,
		Cohort:   cohort,
	}, nil
}

func validateManifest(root string, manifest DatasetManifest) error {
	if manifest.DatasetVersion == "" {
		return fmt.Errorf("manifest dataset_version is required")
	}
	if filepath.Base(root) != manifest.DatasetVersion {
		return fmt.Errorf(
			"dataset_version=%q does not match immutable directory %q",
			manifest.DatasetVersion,
			filepath.Base(root),
		)
	}
	if !manifest.Immutable {
		return fmt.Errorf("manifest immutable must be true")
	}
	switch manifest.OwnerStatus {
	case OwnerStatusDraft, OwnerStatusPendingSignoff, OwnerStatusSignedOff:
	default:
		return fmt.Errorf("manifest owner_status %q is unsupported", manifest.OwnerStatus)
	}
	if manifest.CasesFile != "cases.jsonl" {
		return fmt.Errorf("cases_file must be cases.jsonl")
	}
	if manifest.CohortFile != "cohort.json" {
		return fmt.Errorf("cohort_file must be cohort.json")
	}
	hashes := []struct {
		name  string
		value string
	}{
		{name: "dataset_sha256", value: manifest.DatasetSHA256},
		{name: "cases_sha256", value: manifest.CasesSHA256},
		{name: "cohort_sha256", value: manifest.CohortSHA256},
	}
	for _, item := range hashes {
		if !isSHA256(item.value) {
			return fmt.Errorf("%s is invalid", item.name)
		}
	}
	if manifest.EvaluationContractVersion != "history-probability-eval-v1" {
		return fmt.Errorf(
			"evaluation_contract_version=%q is unsupported",
			manifest.EvaluationContractVersion,
		)
	}
	if manifest.ReleaseID == "" || manifest.Owner == "" {
		return fmt.Errorf("release_id and owner are required")
	}
	if _, err := time.Parse(time.RFC3339, manifest.CreatedAt); err != nil {
		return fmt.Errorf("created_at is invalid: %w", err)
	}
	if manifest.PrimaryAlgorithmVersion != "weighted-hit-v2" {
		return fmt.Errorf(
			"primary_algorithm_version=%q must be weighted-hit-v2",
			manifest.PrimaryAlgorithmVersion,
		)
	}
	if manifest.LegacyAlgorithmVersion != "weighted-hit-v1" {
		return fmt.Errorf(
			"legacy_algorithm_version=%q must be weighted-hit-v1",
			manifest.LegacyAlgorithmVersion,
		)
	}
	if strings.TrimSpace(manifest.ProbabilityParameterVersion) == "" {
		return fmt.Errorf("probability_parameter_version is required")
	}
	if err := validateParameters(manifest.Parameters); err != nil {
		return err
	}
	if manifest.BoundaryProbe.RushThreshold <= 0 ||
		manifest.BoundaryProbe.RushThreshold >= manifest.Parameters.RushThreshold {
		return fmt.Errorf("boundary_probe.rush_threshold is invalid")
	}
	if len(manifest.BoundaryProbe.CaseIDs) == 0 {
		return fmt.Errorf("boundary_probe.case_ids must not be empty")
	}
	if probeVersion := strings.TrimSpace(
		manifest.BoundaryProbe.ParameterVersion,
	); probeVersion != "" &&
		probeVersion == manifest.ProbabilityParameterVersion {
		return fmt.Errorf(
			"boundary_probe.parameter_version must differ from the release parameter identity",
		)
	}
	if manifest.CaseCount < 1 {
		return fmt.Errorf("case_count must be positive")
	}
	if len(manifest.RequiredCoverage) == 0 {
		return fmt.Errorf("required_coverage must not be empty")
	}
	if len(manifest.RequiredCoverage) != len(manifest.CoverageCounts) {
		return fmt.Errorf("coverage_counts must match required_coverage")
	}
	total := 0
	for _, coverage := range manifest.RequiredCoverage {
		count := manifest.CoverageCounts[coverage]
		if count < 1 {
			return fmt.Errorf("coverage_counts[%q] must be positive", coverage)
		}
		total += count
	}
	if total != manifest.CaseCount {
		return fmt.Errorf("coverage_counts sum to %d, want %d", total, manifest.CaseCount)
	}
	return nil
}

func validateParameters(parameters Parameters) error {
	if parameters.WindowYears != 3 {
		return fmt.Errorf("window_years must be 3")
	}
	if parameters.DecayFactor != 0.7 {
		return fmt.Errorf("decay_factor must be 0.7")
	}
	if parameters.CriticalMargin <= 0 ||
		parameters.HitStrengthBandWidth <= parameters.CriticalMargin {
		return fmt.Errorf("critical_margin or hit_strength_band_width is invalid")
	}
	if !(0 < parameters.RushThreshold &&
		parameters.RushThreshold < parameters.StableThreshold &&
		parameters.StableThreshold < parameters.SafeThreshold &&
		parameters.SafeThreshold < 1) {
		return fmt.Errorf("strategy tier thresholds are invalid")
	}
	if parameters.MinMappingConfidence <= 0 || parameters.MinMappingConfidence > 1 {
		return fmt.Errorf("min_mapping_confidence is invalid")
	}
	if parameters.MinSafeGuardYears < 1 ||
		parameters.MinSafeGuardYears > parameters.WindowYears {
		return fmt.Errorf("min_safe_guard_years is invalid")
	}
	if parameters.HighConfidenceYears < parameters.MinSafeGuardYears ||
		parameters.HighConfidenceYears > parameters.WindowYears {
		return fmt.Errorf("high_confidence_years is invalid")
	}
	return nil
}

func decodeCases(content []byte) ([]GoldenCase, error) {
	scanner := bufio.NewScanner(bytes.NewReader(content))
	scanner.Buffer(make([]byte, 0, 64*1024), 1024*1024)
	var cases []GoldenCase
	for scanner.Scan() {
		line := strings.TrimSpace(scanner.Text())
		if line == "" {
			continue
		}
		var item GoldenCase
		if err := json.Unmarshal([]byte(line), &item); err != nil {
			return nil, fmt.Errorf("decode golden case line %d: %w", len(cases)+1, err)
		}
		cases = append(cases, item)
	}
	if err := scanner.Err(); err != nil {
		return nil, fmt.Errorf("scan cases: %w", err)
	}
	if len(cases) == 0 {
		return nil, fmt.Errorf("cases must not be empty")
	}
	return cases, nil
}

func validateCases(cases []GoldenCase, manifest DatasetManifest) error {
	seen := make(map[string]bool, len(cases))
	counts := make(map[string]int, len(manifest.CoverageCounts))
	for _, item := range cases {
		if strings.TrimSpace(item.CaseID) == "" {
			return fmt.Errorf("case_id is required")
		}
		if seen[item.CaseID] {
			return fmt.Errorf("duplicate case_id: %s", item.CaseID)
		}
		seen[item.CaseID] = true
		if _, ok := manifest.CoverageCounts[item.Coverage]; !ok {
			return fmt.Errorf("%s: unsupported coverage %q", item.CaseID, item.Coverage)
		}
		counts[item.Coverage]++
		if item.Input.ReleaseID != manifest.ReleaseID {
			return fmt.Errorf("%s: release_id does not match manifest", item.CaseID)
		}
		if item.Input.Province != "湖南" ||
			item.Input.Category != "物理类" ||
			item.Input.Batch != "本科批" ||
			item.Input.ReportYear != 2025 {
			return fmt.Errorf("%s: input scope is invalid", item.CaseID)
		}
		if item.Input.User.Rank < 1 ||
			item.Input.User.TotalCount < item.Input.User.Rank ||
			item.Input.User.Score < 1 {
			return fmt.Errorf("%s: user rank input is invalid", item.CaseID)
		}
		if item.Input.Candidate.UniversityCode == "" ||
			item.Input.Candidate.MajorGroup == "" ||
			len(item.Input.Candidate.SubjectReq) == 0 {
			return fmt.Errorf("%s: candidate input is incomplete", item.CaseID)
		}
		if len(item.Input.History) > manifest.Parameters.WindowYears {
			return fmt.Errorf("%s: history exceeds window", item.CaseID)
		}
		for index, record := range item.Input.History {
			if record.Year < item.Input.ReportYear-manifest.Parameters.WindowYears ||
				record.Year >= item.Input.ReportYear {
				return fmt.Errorf("%s: history year %d is outside window", item.CaseID, record.Year)
			}
			if index > 0 && record.Year >= item.Input.History[index-1].Year {
				return fmt.Errorf("%s: history must be ordered by year descending", item.CaseID)
			}
			if record.GroupMinRank < 1 ||
				record.GroupMinRank > record.TotalCount ||
				record.MappingConfidence < 0 ||
				record.MappingConfidence > 1 {
				return fmt.Errorf("%s: history record is invalid", item.CaseID)
			}
		}
		if item.ExpectedV2.EstimationConfidence == "" ||
			item.ExpectedV2.StrategyTier == "" ||
			len(item.ExpectedV2.HitStrengths) != len(item.Input.History) {
			return fmt.Errorf("%s: expected_v2 is incomplete", item.CaseID)
		}
		if item.ExpectedV2.HistoricalEstimationProbability < 0.01 ||
			item.ExpectedV2.HistoricalEstimationProbability > 0.99 {
			return fmt.Errorf("%s: expected_v2 probability is out of bounds", item.CaseID)
		}
	}
	for coverage, want := range manifest.CoverageCounts {
		if counts[coverage] != want {
			return fmt.Errorf(
				"coverage %q count=%d, want %d",
				coverage,
				counts[coverage],
				want,
			)
		}
	}
	for _, caseID := range manifest.BoundaryProbe.CaseIDs {
		if !seen[caseID] {
			return fmt.Errorf("boundary_probe references missing case %q", caseID)
		}
	}
	return nil
}

func validateCohort(cohort Cohort, manifest DatasetManifest) error {
	if cohort.CohortVersion == "" {
		return fmt.Errorf("cohort_version is required")
	}
	if cohort.ReleaseID != manifest.ReleaseID {
		return fmt.Errorf("cohort release_id does not match manifest")
	}
	if cohort.Province != "湖南" ||
		cohort.Category != "物理类" ||
		cohort.Batch != "本科批" ||
		cohort.ReportYear != 2025 {
		return fmt.Errorf("cohort scope is invalid")
	}
	if cohort.User.Rank < 1 ||
		cohort.User.TotalCount < cohort.User.Rank ||
		cohort.User.Score < 1 {
		return fmt.Errorf("cohort user input is invalid")
	}
	if len(cohort.Candidates) < 20 {
		return fmt.Errorf("cohort must contain at least 20 candidates")
	}
	seen := make(map[string]bool, len(cohort.Candidates))
	counts := map[string]int{"single_year": 0, "two_year": 0, "three_year": 0}
	for _, candidate := range cohort.Candidates {
		if candidate.CandidateID == "" || candidate.UniversityName == "" {
			return fmt.Errorf("cohort candidate identity is incomplete")
		}
		if seen[candidate.CandidateID] {
			return fmt.Errorf("duplicate cohort candidate_id: %s", candidate.CandidateID)
		}
		seen[candidate.CandidateID] = true
		if _, ok := counts[candidate.CohortGroup]; !ok {
			return fmt.Errorf("%s: unsupported cohort_group %q", candidate.CandidateID, candidate.CohortGroup)
		}
		counts[candidate.CohortGroup]++
		wantYears := map[string]int{"single_year": 1, "two_year": 2, "three_year": 3}[candidate.CohortGroup]
		if len(candidate.History) != wantYears {
			return fmt.Errorf("%s: history length does not match cohort_group", candidate.CandidateID)
		}
		for index, record := range candidate.History {
			if index > 0 && record.Year >= candidate.History[index-1].Year {
				return fmt.Errorf("%s: history must be ordered by year descending", candidate.CandidateID)
			}
			if record.GroupMinRank < 1 ||
				record.GroupMinRank > record.TotalCount ||
				record.MappingConfidence < 0 ||
				record.MappingConfidence > 1 {
				return fmt.Errorf("%s: history record is invalid", candidate.CandidateID)
			}
		}
	}
	if counts["single_year"] < 4 {
		return fmt.Errorf("cohort must contain at least four single_year candidates")
	}
	return nil
}

func sha256Hex(content []byte) string {
	sum := sha256.Sum256(content)
	return hex.EncodeToString(sum[:])
}

func combinedDatasetSHA256(casesBytes, cohortBytes []byte) string {
	digest := sha256.New()
	digest.Write(casesBytes)
	digest.Write([]byte{0})
	digest.Write(cohortBytes)
	digest.Write([]byte{0})
	return hex.EncodeToString(digest.Sum(nil))
}

func isSHA256(value string) bool {
	if len(value) != 64 {
		return false
	}
	_, err := hex.DecodeString(value)
	return err == nil
}
