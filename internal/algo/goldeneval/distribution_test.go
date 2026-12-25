package goldeneval

import (
	"testing"

	"github.com/choucisan/ai-gaokao-counselor/internal/algo/biz"
)

func TestDistributionFindingsDetectSystemicSingleYearShift(t *testing.T) {
	candidates := make([]CohortCandidate, 0, 8)
	outcomes := make(map[string]CohortCandidateOutcome, 8)
	for index := 0; index < 8; index++ {
		id := "single-" + string(rune('a'+index))
		candidates = append(candidates, CohortCandidate{
			CandidateID: id,
			CohortGroup: "single_year",
		})
		outcomes[id] = CohortCandidateOutcome{
			CandidateID:  id,
			CohortGroup:  "single_year",
			Included:     true,
			StrategyTier: biz.CategorySafe,
			Probability:  0.75,
		}
	}

	findings := distributionFindings(
		candidates,
		outcomes,
		8,
		8,
		0.125,
	)

	if !hasFinding(findings, FindingSingleYearSafeConcentration) {
		t.Fatalf("findings=%+v, want %s", findings, FindingSingleYearSafeConcentration)
	}
	if !hasFinding(findings, FindingSingleYearProbabilityCollapse) {
		t.Fatalf("findings=%+v, want %s", findings, FindingSingleYearProbabilityCollapse)
	}
	if !hasFinding(findings, FindingIntraTierProbabilityCollapse) {
		t.Fatalf("findings=%+v, want %s", findings, FindingIntraTierProbabilityCollapse)
	}
}
