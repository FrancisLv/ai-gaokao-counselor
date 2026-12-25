package goldeneval

import (
	"context"
	"fmt"
	"sort"

	algov1 "github.com/choucisan/ai-gaokao-counselor/api/algo/v1"
	"github.com/choucisan/ai-gaokao-counselor/internal/algo/biz"
)

const (
	singleYearDistinctRatioFloor = 0.5
	intraTierDistinctRatioFloor  = 0.5
	minTierConcentrationCount    = 4
)

func evaluateDistribution(dataset GoldenDataset) (DistributionReport, error) {
	v1Outcomes, err := runCohort(dataset, dataset.Manifest.LegacyAlgorithmVersion)
	if err != nil {
		return DistributionReport{}, fmt.Errorf("evaluate v1 cohort: %w", err)
	}
	v2Outcomes, err := runCohort(dataset, dataset.Manifest.PrimaryAlgorithmVersion)
	if err != nil {
		return DistributionReport{}, fmt.Errorf("evaluate v2 cohort: %w", err)
	}
	v1ByID := indexCohortOutcomes(v1Outcomes)
	v2ByID := indexCohortOutcomes(v2Outcomes)

	tierChanges := make([]TierChange, 0)
	for _, candidate := range dataset.Cohort.Candidates {
		v1 := v1ByID[candidate.CandidateID]
		v2 := v2ByID[candidate.CandidateID]
		fromTier := outcomeTier(v1)
		toTier := outcomeTier(v2)
		if fromTier != toTier {
			tierChanges = append(tierChanges, TierChange{
				CandidateID:   candidate.CandidateID,
				CohortGroup:   candidate.CohortGroup,
				FromV1:        fromTier,
				ToV2:          toTier,
				V1Probability: v1.Probability,
				V2Probability: v2.Probability,
			})
		}
	}
	sort.Slice(tierChanges, func(i, j int) bool {
		return tierChanges[i].CandidateID < tierChanges[j].CandidateID
	})

	singleYearCount := 0
	for _, candidate := range dataset.Cohort.Candidates {
		if candidate.CohortGroup != "single_year" {
			continue
		}
		singleYearCount++
	}
	singleYearIncluded, singleYearSafe, singleYearDistinct := singleYearStats(
		dataset.Cohort.Candidates,
		v2ByID,
	)
	singleYearRatio := ratio(singleYearDistinct, singleYearIncluded)
	gateFindings := distributionFindings(
		dataset.Cohort.Candidates,
		v2ByID,
		singleYearIncluded,
		singleYearSafe,
		singleYearRatio,
	)
	v1BaselineFindings := baselineFindings(dataset.Cohort.Candidates, v1ByID)
	monotonic := singleYearMonotonicity(dataset.Cohort.Candidates, v2ByID)

	return DistributionReport{
		V1:                                 summarizeTierDistribution(dataset.Cohort.Candidates, v1ByID),
		V2:                                 summarizeTierDistribution(dataset.Cohort.Candidates, v2ByID),
		TierChanges:                        tierChanges,
		TierChangeCount:                    len(tierChanges),
		SingleYearCandidateCount:           singleYearCount,
		SingleYearIncludedCount:            singleYearIncluded,
		SingleYearSafeCount:                singleYearSafe,
		SingleYearDistinctProbabilityCount: singleYearDistinct,
		SingleYearDistinctProbabilityRatio: singleYearRatio,
		GateFindings:                       gateFindings,
		V1BaselineFindings:                 v1BaselineFindings,
		MonotonicityPassed:                 monotonic,
	}, nil
}

func runCohort(
	dataset GoldenDataset,
	algorithmVersion string,
) ([]CohortCandidateOutcome, error) {
	cohort := dataset.Cohort
	candidates := make([]biz.Candidate, 0, len(cohort.Candidates))
	history := make(map[biz.GroupKey][]biz.AdmissionRecord, len(cohort.Candidates))
	for _, item := range cohort.Candidates {
		candidates = append(candidates, biz.Candidate{
			UniversityCode:  item.CandidateID,
			UniversityName:  item.UniversityName,
			MajorGroup:      "(101)",
			PlanProgramType: "NORMAL",
			SubjectReq:      []string{"首选物理，再选不限"},
		})
		records := make([]biz.AdmissionRecord, 0, len(item.History))
		for _, record := range item.History {
			records = append(records, biz.AdmissionRecord{
				Year:              record.Year,
				GroupMinRank:      record.GroupMinRank,
				TotalCount:        record.TotalCount,
				MappingMethod:     record.MappingMethod,
				MappingConfidence: record.MappingConfidence,
			})
		}
		history[biz.GroupKey{
			UniversityCode: item.CandidateID,
			MajorGroup:     "(101)",
		}] = records
	}
	admission := &admissionFixture{
		candidates: candidates,
		history:    history,
	}
	svc := buildService(
		admission,
		&rankFixture{user: cohort.User},
		dataset.Manifest,
		dataset.Manifest.Parameters,
		serviceParameterVersion(
			dataset.Manifest,
			algorithmVersion,
		),
	)
	reply, err := svc.EstimateProb(context.Background(), &algov1.EstimateProbRequest{
		ReleaseId:                   cohort.ReleaseID,
		Province:                    cohort.Province,
		Year:                        fmt.Sprintf("%d", cohort.ReportYear),
		Category:                    cohort.Category,
		Batch:                       cohort.Batch,
		Score:                       cohort.User.Score,
		Subjects:                    append([]string(nil), cohort.Subjects...),
		ProbabilityAlgorithmVersion: algorithmVersion,
	})
	if err != nil {
		return nil, err
	}
	byID := make(map[string]*algov1.CandidateWithProb, len(cohort.Candidates))
	for _, item := range append(
		append(
			append([]*algov1.CandidateWithProb(nil), reply.GetRushCandidates()...),
			reply.GetStableCandidates()...,
		),
		reply.GetSafeCandidates()...,
	) {
		byID[item.GetCandidate().GetUniversityCode()] = item
	}
	outcomes := make([]CohortCandidateOutcome, 0, len(cohort.Candidates))
	for _, candidate := range cohort.Candidates {
		outcome := CohortCandidateOutcome{
			CandidateID: candidate.CandidateID,
			CohortGroup: candidate.CohortGroup,
		}
		item := byID[candidate.CandidateID]
		if item == nil {
			outcomes = append(outcomes, outcome)
			continue
		}
		prob := item.GetProb()
		outcome.Included = true
		outcome.StrategyTier = prob.GetCategory()
		outcome.Probability = prob.GetProbability()
		outcome.Confidence = prob.GetEstimationConfidence()
		outcome.SafeTierEligible = prob.GetStrategyTierGate().GetSafeTierEligible()
		basisYears := prob.GetProbabilityBasis().GetYears()
		if len(basisYears) > 0 {
			outcome.HitStrength = basisYears[0].GetHitStrength()
		}
		outcomes = append(outcomes, outcome)
	}
	return outcomes, nil
}

func serviceParameterVersion(
	manifest DatasetManifest,
	algorithmVersion string,
) string {
	if algorithmVersion == manifest.PrimaryAlgorithmVersion {
		return manifest.ProbabilityParameterVersion
	}
	return ""
}

func summarizeTierDistribution(
	candidates []CohortCandidate,
	outcomes map[string]CohortCandidateOutcome,
) TierDistribution {
	distribution := TierDistribution{
		CandidateCount: len(candidates),
		Tiers: map[string]int{
			biz.CategoryRush:   0,
			biz.CategoryStable: 0,
			biz.CategorySafe:   0,
		},
		ProbabilityBins: defaultProbabilityBins(),
	}
	for _, candidate := range candidates {
		outcome := outcomes[candidate.CandidateID]
		if !outcome.Included {
			distribution.FilteredCount++
			continue
		}
		distribution.IncludedCount++
		distribution.Tiers[outcome.StrategyTier]++
		incrementProbabilityBin(distribution.ProbabilityBins, outcome.Probability)
	}
	return distribution
}

func distributionFindings(
	candidates []CohortCandidate,
	outcomes map[string]CohortCandidateOutcome,
	singleYearIncluded int,
	singleYearSafe int,
	singleYearDistinctRatio float64,
) []DistributionFinding {
	findings := make([]DistributionFinding, 0)
	if singleYearSafe > 0 {
		findings = append(findings, DistributionFinding{
			Code:    FindingSingleYearSafeConcentration,
			Group:   "single_year",
			Message: fmt.Sprintf("%d 个单年低可信度候选被归入保档", singleYearSafe),
			Value:   float64(singleYearSafe),
			Limit:   0,
		})
	}
	if singleYearIncluded >= minTierConcentrationCount &&
		singleYearDistinctRatio < singleYearDistinctRatioFloor {
		findings = append(findings, DistributionFinding{
			Code:    FindingSingleYearProbabilityCollapse,
			Group:   "single_year",
			Message: "大量单年候选的概率值被集中成相同数字，档内差异被抹平",
			Value:   singleYearDistinctRatio,
			Limit:   singleYearDistinctRatioFloor,
		})
	}
	findings = append(findings, tierCollapseFindings(
		tierCollapseStats(outcomes),
	)...)
	return findings
}

type tierCollapseStat struct {
	tier     string
	count    int
	distinct int
	ratio    float64
}

func singleYearStats(
	candidates []CohortCandidate,
	outcomes map[string]CohortCandidateOutcome,
) (included int, safe int, distinct int) {
	distinctValues := make(map[float64]struct{})
	for _, candidate := range candidates {
		if candidate.CohortGroup != "single_year" {
			continue
		}
		outcome := outcomes[candidate.CandidateID]
		if !outcome.Included {
			continue
		}
		included++
		if outcome.StrategyTier == biz.CategorySafe {
			safe++
		}
		distinctValues[roundedProbability(outcome.Probability)] = struct{}{}
	}
	return included, safe, len(distinctValues)
}

func tierCollapseStats(
	outcomes map[string]CohortCandidateOutcome,
) []tierCollapseStat {
	stats := make([]tierCollapseStat, 0, 3)
	for _, tier := range []string{biz.CategoryRush, biz.CategoryStable, biz.CategorySafe} {
		count := 0
		distinct := make(map[float64]struct{})
		for _, candidateID := range sortedOutcomeIDs(outcomes) {
			outcome := outcomes[candidateID]
			if !outcome.Included || outcome.StrategyTier != tier {
				continue
			}
			count++
			distinct[roundedProbability(outcome.Probability)] = struct{}{}
		}
		stats = append(stats, tierCollapseStat{
			tier:     tier,
			count:    count,
			distinct: len(distinct),
			ratio:    ratio(len(distinct), count),
		})
	}
	return stats
}

func sortedOutcomeIDs(
	outcomes map[string]CohortCandidateOutcome,
) []string {
	ids := make([]string, 0, len(outcomes))
	for id := range outcomes {
		ids = append(ids, id)
	}
	sort.Strings(ids)
	return ids
}

func tierCollapseFindings(
	stats []tierCollapseStat,
) []DistributionFinding {
	findings := make([]DistributionFinding, 0, len(stats))
	for _, stat := range stats {
		if stat.count >= minTierConcentrationCount &&
			stat.ratio < intraTierDistinctRatioFloor {
			findings = append(findings, DistributionFinding{
				Code: FindingIntraTierProbabilityCollapse,
				Tier: stat.tier,
				Message: fmt.Sprintf(
					"%s档内 %d 个候选仅有 %d 个不同概率值",
					stat.tier,
					stat.count,
					stat.distinct,
				),
				Value: stat.ratio,
				Limit: intraTierDistinctRatioFloor,
			})
		}
	}
	return findings
}

func baselineFindings(
	candidates []CohortCandidate,
	outcomes map[string]CohortCandidateOutcome,
) []DistributionFinding {
	included, safe, distinct := singleYearStats(candidates, outcomes)
	distinctRatio := ratio(distinct, included)
	findings := make([]DistributionFinding, 0)
	if safe > 0 {
		findings = append(findings, DistributionFinding{
			Code:    FindingSingleYearSafeConcentration,
			Group:   "single_year",
			Message: fmt.Sprintf("%d 个单年候选被集中成保档", safe),
			Value:   float64(safe),
			Limit:   0,
		})
	}
	if included >= minTierConcentrationCount &&
		distinctRatio < singleYearDistinctRatioFloor {
		findings = append(findings, DistributionFinding{
			Code:    FindingSingleYearProbabilityCollapse,
			Group:   "single_year",
			Message: "单年候选概率被样本年数封顶集中到同一数值，档内差异被抹平",
			Value:   distinctRatio,
			Limit:   singleYearDistinctRatioFloor,
		})
	}
	findings = append(findings, tierCollapseFindings(
		tierCollapseStats(outcomes),
	)...)
	return findings
}

func singleYearMonotonicity(
	candidates []CohortCandidate,
	outcomes map[string]CohortCandidateOutcome,
) bool {
	ordered := make([]CohortCandidate, 0)
	for _, candidate := range candidates {
		if candidate.CohortGroup == "single_year" {
			ordered = append(ordered, candidate)
		}
	}
	sort.Slice(ordered, func(i, j int) bool {
		return singleYearCandidateLess(ordered[i], ordered[j])
	})
	previousStrength := -1.0
	previousProbability := -1.0
	seen := 0
	for _, candidate := range ordered {
		outcome := outcomes[candidate.CandidateID]
		if !outcome.Included {
			continue
		}
		seen++
		if outcome.HitStrength+floatTolerance < previousStrength ||
			outcome.Probability+floatTolerance < previousProbability {
			return false
		}
		previousStrength = outcome.HitStrength
		previousProbability = outcome.Probability
	}
	return seen >= minTierConcentrationCount
}

func singleYearCandidateLess(
	left CohortCandidate,
	right CohortCandidate,
) bool {
	if len(left.History) == 0 || len(right.History) == 0 {
		if len(left.History) != len(right.History) {
			return len(left.History) > len(right.History)
		}
		return left.CandidateID < right.CandidateID
	}
	leftHistory := left.History[0]
	rightHistory := right.History[0]
	if leftHistory.GroupMinRank != rightHistory.GroupMinRank {
		return leftHistory.GroupMinRank < rightHistory.GroupMinRank
	}
	if leftHistory.TotalCount != rightHistory.TotalCount {
		// Same rank with a larger population has a lower historical
		// percentile, therefore lower hit strength and sorts first.
		return leftHistory.TotalCount > rightHistory.TotalCount
	}
	return left.CandidateID < right.CandidateID
}

func defaultProbabilityBins() []ProbabilityBin {
	return []ProbabilityBin{
		{Label: "[0.01,0.20)"},
		{Label: "[0.20,0.50)"},
		{Label: "[0.50,0.80)"},
		{Label: "[0.80,0.99]"},
	}
}

func incrementProbabilityBin(bins []ProbabilityBin, probability float64) {
	index := 3
	switch {
	case probability < 0.20:
		index = 0
	case probability < 0.50:
		index = 1
	case probability < 0.80:
		index = 2
	}
	bins[index].Count++
}

func indexCohortOutcomes(
	outcomes []CohortCandidateOutcome,
) map[string]CohortCandidateOutcome {
	result := make(map[string]CohortCandidateOutcome, len(outcomes))
	for _, outcome := range outcomes {
		result[outcome.CandidateID] = outcome
	}
	return result
}

func outcomeTier(outcome CohortCandidateOutcome) string {
	if !outcome.Included {
		return "FILTERED"
	}
	return outcome.StrategyTier
}

func roundedProbability(value float64) float64 {
	return float64(int(value*1_000_000+0.5)) / 1_000_000
}
