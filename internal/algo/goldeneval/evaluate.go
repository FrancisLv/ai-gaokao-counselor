package goldeneval

import (
	"context"
	"fmt"
	"math"
	"os/exec"
	"slices"
	"strings"

	algov1 "github.com/choucisan/ai-gaokao-counselor/api/algo/v1"
	"github.com/choucisan/ai-gaokao-counselor/conf"
	"github.com/choucisan/ai-gaokao-counselor/internal/algo/biz"
	"github.com/choucisan/ai-gaokao-counselor/internal/algo/service"
)

const floatTolerance = 1e-9

func EvaluateGoldenDataset(datasetDir string, options Options) (Report, error) {
	dataset, err := LoadGoldenDataset(datasetDir)
	if err != nil {
		return Report{}, err
	}
	options = normalizeOptions(options)
	if options.GitSHA == "" {
		detected, detectErr := detectGitSHA()
		if detectErr != nil {
			return Report{}, detectErr
		}
		options.GitSHA = detected
	}
	if !validGitSHA(options.GitSHA) {
		return Report{}, fmt.Errorf(
			"git_sha must be a non-zero 40-character lowercase commit SHA",
		)
	}

	caseResults := make([]CaseResult, 0, len(dataset.Cases))
	failures := make([]FailureDetail, 0)
	for _, item := range dataset.Cases {
		result := evaluateCase(item, dataset.Manifest)
		caseResults = append(caseResults, result)
		if result.FirstDifference != "" {
			failures = append(failures, FailureDetail{
				CaseID:   item.CaseID,
				Coverage: item.Coverage,
				Field:    "v2",
				Expected: item.ExpectedV2,
				Actual:   result.ActualV2,
			})
		}
	}
	distribution, distributionErr := evaluateDistribution(dataset)
	if distributionErr != nil {
		return Report{}, distributionErr
	}

	passed := 0
	legacyPassedCount := 0
	probabilityBounds := true
	for _, result := range caseResults {
		if result.Passed {
			passed++
		}
		if result.LegacyV1Passed {
			legacyPassedCount++
		}
		if result.ActualV2 == nil ||
			result.ActualV2.HistoricalEstimationProbability < 0.01 ||
			result.ActualV2.HistoricalEstimationProbability > 0.99 {
			probabilityBounds = false
		}
	}
	caseByCoverage := make(map[string]bool)
	for _, result := range caseResults {
		caseByCoverage[result.Coverage] = result.Passed
	}
	confidenceMapping := true
	for _, coverage := range []string{
		"zero_year_confidence",
		"single_year_far_above",
		"two_year",
		"three_year",
	} {
		if !caseByCoverage[coverage] {
			confidenceMapping = false
		}
	}
	singleYearSafeGate := caseByCoverage["single_year_far_above"] &&
		caseByCoverage["single_year_just_above"] &&
		distribution.SingleYearSafeCount == 0 &&
		!hasFinding(distribution.GateFindings, FindingSingleYearSafeConcentration)
	legacyCompatibility := legacyPassedCount == len(caseResults)
	checks := AlgorithmChecks{
		Monotonicity:          distribution.MonotonicityPassed,
		ProbabilityBounds:     probabilityBounds,
		ConfidenceMapping:     confidenceMapping,
		SingleYearSafeGate:    singleYearSafeGate,
		LegacyV1Compatibility: legacyCompatibility,
	}

	metrics := MetricSummary{
		CaseCount:                    len(caseResults),
		PassedCaseCount:              passed,
		FailedCaseCount:              len(caseResults) - passed,
		CasePassRate:                 ratio(passed, len(caseResults)),
		LegacyV1PassedCaseCount:      legacyPassedCount,
		LegacyV1CasePassRate:         ratio(legacyPassedCount, len(caseResults)),
		ProbabilityBoundsPassed:      checks.ProbabilityBounds,
		MonotonicityPassed:           checks.Monotonicity,
		ConfidenceMappingPassed:      checks.ConfidenceMapping,
		SingleYearSafeGatePassed:     checks.SingleYearSafeGate,
		LegacyV1CompatibilityPassed:  checks.LegacyV1Compatibility,
		DistributionGateFindingCount: len(distribution.GateFindings),
	}
	hardGate := HardGatePass
	if metrics.FailedCaseCount > 0 ||
		!checks.Monotonicity ||
		!checks.ProbabilityBounds ||
		!checks.ConfidenceMapping ||
		!checks.SingleYearSafeGate ||
		!checks.LegacyV1Compatibility ||
		len(distribution.GateFindings) > 0 {
		hardGate = HardGateFail
	}
	releaseGate := ReleaseGateFail
	authoritative := false
	if hardGate == HardGatePass {
		if dataset.Manifest.OwnerStatus == OwnerStatusSignedOff {
			releaseGate = ReleaseGatePass
			authoritative = true
		} else {
			releaseGate = ReleaseGateBlockedPendingSignoff
		}
	}

	return Report{
		SchemaVersion:          SchemaVersion,
		GeneratedAt:            options.GeneratedAt,
		DatasetVersion:         dataset.Manifest.DatasetVersion,
		DatasetSHA256:          dataset.Manifest.DatasetSHA256,
		CasesSHA256:            dataset.Manifest.CasesSHA256,
		CohortSHA256:           dataset.Manifest.CohortSHA256,
		OwnerStatus:            dataset.Manifest.OwnerStatus,
		ExecutionMode:          "OFFLINE_DETERMINISTIC",
		AlgorithmVersion:       dataset.Manifest.PrimaryAlgorithmVersion,
		ParameterVersion:       dataset.Manifest.ProbabilityParameterVersion,
		LegacyAlgorithmVersion: dataset.Manifest.LegacyAlgorithmVersion,
		Thresholds:             dataset.Manifest.Parameters,
		GitSHA:                 options.GitSHA,
		WorktreeDirty:          options.WorktreeDirty,
		HardGateStatus:         hardGate,
		ReleaseGateStatus:      releaseGate,
		AuthoritativeQuality:   authoritative,
		Metrics:                metrics,
		Checks:                 checks,
		Distribution:           distribution,
		CaseResults:            caseResults,
		FailureDetails:         failures,
		Limitations: []string{
			"本产物只验证确定性概率算法、版本化 golden set 与分布门禁。",
			"未签核草稿通过硬门禁不等于获准切换生产默认算法。",
			"本评测不调用真实模型供应商，也不构成任何录取保证。",
		},
	}, nil
}

func evaluateCase(item GoldenCase, manifest DatasetManifest) CaseResult {
	defaultObserved, err := runCase(
		item.Input,
		manifest,
		manifest.Parameters,
		manifest.PrimaryAlgorithmVersion,
		manifest.ProbabilityParameterVersion,
	)
	if err != nil {
		return CaseResult{
			CaseID:          item.CaseID,
			Coverage:        item.Coverage,
			Passed:          false,
			FirstDifference: "EstimateProb failed: " + err.Error(),
			ExpectedV2:      item.ExpectedV2,
		}
	}
	included := defaultObserved != nil
	diff := ""
	if included != item.ExpectedV2.IncludedUnderDefaultThreshold {
		diff = fmt.Sprintf(
			"included_under_default_threshold=%v, want %v",
			included,
			item.ExpectedV2.IncludedUnderDefaultThreshold,
		)
	}
	actual := observedCaseOrAbsent(defaultObserved)
	expectedParameterVersion := manifest.ProbabilityParameterVersion
	if diff == "" && item.ExpectedV2.RequiresBoundaryProbe {
		probe := manifest.Parameters
		probe.RushThreshold = manifest.BoundaryProbe.RushThreshold
		expectedParameterVersion = boundaryProbeParameterVersion(manifest)
		probeObserved, probeErr := runCase(
			item.Input,
			manifest,
			probe,
			manifest.PrimaryAlgorithmVersion,
			expectedParameterVersion,
		)
		if probeErr != nil {
			diff = "boundary probe failed: " + probeErr.Error()
		} else if probeObserved == nil {
			diff = "boundary probe candidate was filtered"
		} else {
			actual = observedCaseOrAbsent(probeObserved)
			diff = compareObservedV2(item.ExpectedV2, probeObserved)
		}
	} else if diff == "" && included {
		diff = compareObservedV2(item.ExpectedV2, defaultObserved)
	}
	if diff == "" && actual != nil && actual.Included {
		switch {
		case actual.ProbabilityAlgorithmVersion != manifest.PrimaryAlgorithmVersion:
			diff = fmt.Sprintf(
				"probability_algorithm_version=%q, want %q",
				actual.ProbabilityAlgorithmVersion,
				manifest.PrimaryAlgorithmVersion,
			)
		case actual.ProbabilityParameterVersion != expectedParameterVersion:
			diff = fmt.Sprintf(
				"probability_parameter_version=%q, want %q",
				actual.ProbabilityParameterVersion,
				expectedParameterVersion,
			)
		}
	}

	legacy, legacyErr := runCase(
		item.Input,
		manifest,
		manifest.Parameters,
		manifest.LegacyAlgorithmVersion,
		"",
	)
	legacyDiff := ""
	legacyPassed := false
	var actualLegacy *ObservedV1
	if legacyErr != nil {
		legacyDiff = "v1 EstimateProb failed: " + legacyErr.Error()
	} else {
		legacyIncluded := legacy != nil
		actualLegacy = &ObservedV1{Included: legacyIncluded}
		if legacyIncluded {
			legacyProbability := legacy.HistoricalEstimationProbability
			actualLegacy.HistoricalEstimationProbability = &legacyProbability
			actualLegacy.StrategyTier = legacy.StrategyTier
			actualLegacy.ProbabilityAlgorithmVersion = legacy.ProbabilityAlgorithmVersion
		}
		switch {
		case legacyIncluded != item.ExpectedV1.Included:
			legacyDiff = fmt.Sprintf(
				"included=%v, want %v",
				legacyIncluded,
				item.ExpectedV1.Included,
			)
		case legacyIncluded &&
			!closeTo(legacy.HistoricalEstimationProbability, item.ExpectedV1.HistoricalEstimationProbability):
			legacyDiff = fmt.Sprintf(
				"probability=%v, want %v",
				legacy.HistoricalEstimationProbability,
				item.ExpectedV1.HistoricalEstimationProbability,
			)
		case legacyIncluded && legacy.StrategyTier != item.ExpectedV1.StrategyTier:
			legacyDiff = fmt.Sprintf(
				"strategy_tier=%q, want %q",
				legacy.StrategyTier,
				item.ExpectedV1.StrategyTier,
			)
		case legacyIncluded && legacy.ProbabilityAlgorithmVersion != "":
			legacyDiff = fmt.Sprintf(
				"legacy probability_algorithm_version=%q, want empty",
				legacy.ProbabilityAlgorithmVersion,
			)
		default:
			legacyPassed = true
		}
	}
	return CaseResult{
		CaseID:             item.CaseID,
		Coverage:           item.Coverage,
		Passed:             diff == "",
		FirstDifference:    diff,
		ExpectedV2:         item.ExpectedV2,
		ActualV2:           actual,
		LegacyV1Passed:     legacyPassed,
		LegacyV1Difference: legacyDiff,
		ActualV1:           actualLegacy,
	}
}

func runCase(
	input CaseInput,
	manifest DatasetManifest,
	parameters Parameters,
	algorithmVersion string,
	parameterVersion string,
) (*ObservedCase, error) {
	rank := &rankFixture{user: input.User}
	historyKey := biz.GroupKey{
		UniversityCode: input.Candidate.UniversityCode,
		MajorGroup:     input.Candidate.MajorGroup,
	}
	records := make([]biz.AdmissionRecord, 0, len(input.History))
	for _, record := range input.History {
		records = append(records, biz.AdmissionRecord{
			Year:              record.Year,
			GroupMinRank:      record.GroupMinRank,
			TotalCount:        record.TotalCount,
			MappingMethod:     record.MappingMethod,
			MappingConfidence: record.MappingConfidence,
		})
	}
	admission := &admissionFixture{
		candidates: []biz.Candidate{{
			UniversityCode:  input.Candidate.UniversityCode,
			UniversityName:  input.Candidate.UniversityName,
			MajorGroup:      input.Candidate.MajorGroup,
			PlanProgramType: "NORMAL",
			SubjectReq:      append([]string(nil), input.Candidate.SubjectReq...),
			Majors:          majorInputsToDetails(input.Candidate.Majors),
		}},
		history: map[biz.GroupKey][]biz.AdmissionRecord{
			historyKey: records,
		},
	}
	svc := buildService(
		admission,
		rank,
		manifest,
		parameters,
		parameterVersion,
	)
	reply, err := svc.EstimateProb(context.Background(), &algov1.EstimateProbRequest{
		ReleaseId:                   input.ReleaseID,
		Province:                    input.Province,
		Year:                        fmt.Sprintf("%d", input.ReportYear),
		Category:                    input.Category,
		Batch:                       input.Batch,
		Score:                       input.User.Score,
		Subjects:                    append([]string(nil), input.Subjects...),
		ProbabilityAlgorithmVersion: algorithmVersion,
		ProbabilityParameterVersion: parameterVersion,
	})
	if err != nil {
		return nil, err
	}
	candidate := findReplyCandidate(reply, input.Candidate)
	if candidate == nil {
		return nil, nil
	}
	return observedFromPB(candidate), nil
}

func majorInputsToDetails(inputs []MajorInput) []biz.MajorDetail {
	if len(inputs) == 0 {
		return nil
	}
	details := make([]biz.MajorDetail, 0, len(inputs))
	for _, item := range inputs {
		details = append(details, biz.MajorDetail{
			MajorCode:  item.MajorCode,
			MajorName:  item.MajorName,
			SubjectReq: item.SubjectReq,
			MajorNote:  item.MajorNote,
		})
	}
	return details
}

func buildService(
	admission *admissionFixture,
	rank *rankFixture,
	manifest DatasetManifest,
	parameters Parameters,
	parameterVersion string,
) *service.Service {
	algoConfig := &conf.Algo{
		WindowYears:                 int32(parameters.WindowYears),
		DecayFactor:                 parameters.DecayFactor,
		PlanAdjust:                  0.5,
		RushThreshold:               parameters.RushThreshold,
		StableThreshold:             parameters.StableThreshold,
		SafeThreshold:               parameters.SafeThreshold,
		CriticalMargin:              parameters.CriticalMargin,
		HitStrengthBandWidth:        parameters.HitStrengthBandWidth,
		MinMappingConfidence:        parameters.MinMappingConfidence,
		MinSafeGuardYears:           int32(parameters.MinSafeGuardYears),
		HighConfidenceYears:         int32(parameters.HighConfidenceYears),
		ProbabilityAlgorithmVersion: manifest.PrimaryAlgorithmVersion,
		ProbabilityParameterVersion: parameterVersion,
	}
	bootstrap := &conf.Bootstrap{Algo: algoConfig}
	rankUsecase := biz.NewRankUsecase(rank)
	recommendUsecase := biz.NewRecommendUsecase(admission, rankUsecase, bootstrap)
	return service.NewAlgo(rankUsecase, recommendUsecase, nil, nil)
}

func boundaryProbeParameterVersion(manifest DatasetManifest) string {
	if value := strings.TrimSpace(
		manifest.BoundaryProbe.ParameterVersion,
	); value != "" {
		return value
	}
	return manifest.ProbabilityParameterVersion + "-boundary-probe"
}

func findReplyCandidate(
	reply *algov1.EstimateProbReply,
	input CandidateInput,
) *algov1.CandidateWithProb {
	for _, item := range append(
		append(
			append([]*algov1.CandidateWithProb(nil), reply.GetRushCandidates()...),
			reply.GetStableCandidates()...,
		),
		reply.GetSafeCandidates()...,
	) {
		candidate := item.GetCandidate()
		if candidate.GetUniversityCode() == input.UniversityCode &&
			candidate.GetMajorGroup() == input.MajorGroup {
			return item
		}
	}
	return nil
}

func observedFromPB(candidate *algov1.CandidateWithProb) *ObservedCase {
	prob := candidate.GetProb()
	basis := prob.GetProbabilityBasis()
	gate := prob.GetStrategyTierGate()
	observed := &ObservedCase{
		Included:                        true,
		RawProbability:                  basis.GetRawProbability(),
		HistoricalEstimationProbability: prob.GetProbability(),
		EstimationConfidence:            prob.GetEstimationConfidence(),
		StrategyTier:                    prob.GetCategory(),
		SafeTierEligible:                gate.GetSafeTierEligible(),
		SafeGuardEligible:               gate.GetSafeGuardEligible(),
		BlockingReasons:                 append([]string(nil), gate.GetBlockingReasons()...),
		DataQualityRisks:                append([]string(nil), prob.GetDataQualityRisks()...),
		MissingYears:                    int32SliceToInt(basis.GetMissingYears()),
		ProbabilityAlgorithmVersion:     prob.GetProbabilityAlgorithmVersion(),
		ProbabilityParameterVersion:     prob.GetProbabilityParameterVersion(),
	}
	for _, year := range basis.GetYears() {
		observed.HitStrengths = append(observed.HitStrengths, year.GetHitStrength())
	}
	return observed
}

func observedCaseOrAbsent(observed *ObservedCase) *ObservedCase {
	if observed != nil {
		return observed
	}
	return &ObservedCase{Included: false}
}

func compareObservedV2(expected ExpectedV2, actual *ObservedCase) string {
	switch {
	case math.Abs(actual.RawProbability-expected.RawProbability) > floatTolerance:
		return fmt.Sprintf("raw_probability=%v, want %v", actual.RawProbability, expected.RawProbability)
	case math.Abs(
		actual.HistoricalEstimationProbability-
			expected.HistoricalEstimationProbability,
	) > floatTolerance:
		return fmt.Sprintf(
			"historical_estimation_probability=%v, want %v",
			actual.HistoricalEstimationProbability,
			expected.HistoricalEstimationProbability,
		)
	case !floatSliceEqual(actual.HitStrengths, expected.HitStrengths):
		return fmt.Sprintf("hit_strengths=%v, want %v", actual.HitStrengths, expected.HitStrengths)
	case actual.EstimationConfidence != expected.EstimationConfidence:
		return fmt.Sprintf(
			"estimation_confidence=%q, want %q",
			actual.EstimationConfidence,
			expected.EstimationConfidence,
		)
	case actual.StrategyTier != expected.StrategyTier:
		return fmt.Sprintf(
			"strategy_tier=%q, want %q",
			actual.StrategyTier,
			expected.StrategyTier,
		)
	case actual.SafeTierEligible != expected.SafeTierEligible:
		return fmt.Sprintf("safe_tier_eligible=%v, want %v", actual.SafeTierEligible, expected.SafeTierEligible)
	case actual.SafeGuardEligible != expected.SafeGuardEligible:
		return fmt.Sprintf("safe_guard_eligible=%v, want %v", actual.SafeGuardEligible, expected.SafeGuardEligible)
	case !slices.Equal(actual.BlockingReasons, expected.BlockingReasons):
		return fmt.Sprintf("blocking_reasons=%v, want %v", actual.BlockingReasons, expected.BlockingReasons)
	case !slices.Equal(actual.DataQualityRisks, expected.DataQualityRisks):
		return fmt.Sprintf("data_quality_risks=%v, want %v", actual.DataQualityRisks, expected.DataQualityRisks)
	case !slices.Equal(actual.MissingYears, expected.MissingYears):
		return fmt.Sprintf("missing_years=%v, want %v", actual.MissingYears, expected.MissingYears)
	}
	return ""
}

func floatSliceEqual(left, right []float64) bool {
	if len(left) != len(right) {
		return false
	}
	for index := range left {
		if math.Abs(left[index]-right[index]) > floatTolerance {
			return false
		}
	}
	return true
}

func int32SliceToInt(values []int32) []int {
	result := make([]int, 0, len(values))
	for _, value := range values {
		result = append(result, int(value))
	}
	return result
}

func closeTo(left, right float64) bool {
	return math.Abs(left-right) <= floatTolerance
}

func ratio(numerator, denominator int) float64 {
	if denominator <= 0 {
		return 0
	}
	return float64(numerator) / float64(denominator)
}

func hasFinding(findings []DistributionFinding, code string) bool {
	for _, finding := range findings {
		if finding.Code == code {
			return true
		}
	}
	return false
}

func detectGitSHA() (string, error) {
	output, err := exec.Command("git", "rev-parse", "HEAD").Output()
	if err != nil {
		return "", fmt.Errorf("determine git_sha: %w", err)
	}
	value := strings.TrimSpace(string(output))
	if !validGitSHA(value) {
		return "", fmt.Errorf(
			"git_sha %q must be a non-zero 40-character lowercase commit SHA",
			value,
		)
	}
	return value, nil
}

func validGitSHA(value string) bool {
	if len(value) != 40 || strings.Trim(value, "0") == "" {
		return false
	}
	for _, character := range value {
		if (character < '0' || character > '9') &&
			(character < 'a' || character > 'f') {
			return false
		}
	}
	return true
}

func (r *rankFixture) LoadScoreRankMap(
	context.Context,
	string,
	string,
	string,
	int,
) ([]biz.ScoreRankEntry, int, error) {
	score := int(r.user.Score)
	return []biz.ScoreRankEntry{
		{
			Score:           score,
			ScoreRangeLow:   score,
			ScoreRangeHigh:  score,
			CumulativeCount: r.user.Rank,
			RankRangeLow:    r.user.Rank,
			RankRangeHigh:   r.user.Rank,
		},
		{
			Score:           400,
			ScoreRangeLow:   400,
			ScoreRangeHigh:  400,
			CumulativeCount: r.user.TotalCount,
			RankRangeLow:    r.user.TotalCount,
			RankRangeHigh:   r.user.TotalCount,
		},
	}, 400, nil
}

func (a *admissionFixture) LoadCandidates(
	context.Context,
	string,
	string,
	string,
	string,
	int,
) ([]biz.Candidate, error) {
	return append([]biz.Candidate(nil), a.candidates...), nil
}

func (a *admissionFixture) BatchGroupHistory(
	context.Context,
	string,
	string,
	string,
	string,
	int,
	int,
) (map[biz.GroupKey][]biz.AdmissionRecord, error) {
	return a.history, nil
}

func (a *admissionFixture) BatchMajorHistory(
	context.Context,
	string,
	string,
	string,
	string,
	int,
	int,
) (map[biz.MajorKey][]biz.MajorAdmissionRecord, error) {
	return map[biz.MajorKey][]biz.MajorAdmissionRecord{}, nil
}

func (a *admissionFixture) BatchGroupPlan(
	context.Context,
	string,
	string,
	string,
	int,
	int,
) (map[biz.GroupKey]biz.PlanChange, error) {
	return nil, nil
}
