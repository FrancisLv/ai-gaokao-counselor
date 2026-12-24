package gateway

import (
	"context"
	"fmt"
	"strings"
	"testing"

	"github.com/jackc/pgx/v5"
)

type advisoryBindingTestRow struct {
	values []any
}

func (r advisoryBindingTestRow) Scan(dest ...any) error {
	for index := range dest {
		switch target := dest[index].(type) {
		case *int64:
			*target = r.values[index].(int64)
		case *int:
			*target = r.values[index].(int)
		default:
			return fmt.Errorf("unsupported scan destination %T", dest[index])
		}
	}
	return nil
}

type advisoryBindingTestQuerier struct {
	rows []pgx.Row
	next int
}

func (q *advisoryBindingTestQuerier) Query(
	context.Context,
	string,
	...any,
) (pgx.Rows, error) {
	return nil, fmt.Errorf("unexpected Query")
}

func (q *advisoryBindingTestQuerier) QueryRow(
	context.Context,
	string,
	...any,
) pgx.Row {
	row := q.rows[q.next]
	q.next++
	return row
}

func TestCharterRuleReadinessBlocksUnresolvedSourceUnits(t *testing.T) {
	readiness := evaluateCharterRuleReadiness(charterRuleReadinessFacts{
		ContractVersion: "SOURCE_UNIT_COVERAGE_V1",
		RevisionID:      "00000000-0000-0000-0000-000000000001",
		CurrentRevision: true,
		Units: []CharterRuleReviewSourceUnit{
			{
				UnitID:      "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
				Disposition: "NOT_RELEVANT",
				DecidedBy:   "reviewer",
			},
			{
				UnitID: "rsu_bbbbbbbbbbbbbbbbbbbbbbbb",
			},
		},
		Coverage: &CharterRuleReviewCoverage{
			ExtractionContractVersion: "SOURCE_UNIT_COVERAGE_V1",
			TotalUnits:                2,
			DisposedUnits:             1,
			UnresolvedUnits:           1,
			NotRelevantUnits:          1,
		},
	})

	if readiness.CanCompleteReview || readiness.CanApproveRuleSet {
		t.Fatalf("readiness = %#v", readiness)
	}
	if !hasCharterReviewBlocker(
		readiness.Blockers,
		"COVERAGE_UNRESOLVED_UNITS",
	) {
		t.Fatalf("blockers = %#v", readiness.Blockers)
	}
}

func TestCharterRuleReadinessBlocksOpenResolutionAndPublicationSuspension(
	t *testing.T,
) {
	readiness := evaluateCharterRuleReadiness(charterRuleReadinessFacts{
		ContractVersion:      "SOURCE_UNIT_COVERAGE_V1",
		RevisionID:           "00000000-0000-0000-0000-000000000001",
		CurrentRevision:      true,
		OpenResolutionCases:  1,
		PublicationSuspended: true,
	})
	if !hasCharterReviewBlocker(
		readiness.Blockers,
		"ADVISORY_RESOLUTION_INCOMPLETE",
	) {
		t.Fatalf("blockers = %#v", readiness.Blockers)
	}
	if !hasCharterReviewBlocker(
		readiness.Blockers,
		"CHARTER_PUBLICATION_SUSPENDED",
	) {
		t.Fatalf("blockers = %#v", readiness.Blockers)
	}
}

func TestEligibilityAdvisoryPlanBindingRequirementByScope(t *testing.T) {
	if eligibilityAdvisoryRequiresPlanBinding("ALL_MAJORS_EXPLICIT") {
		t.Fatal("all-major advisory must not require a plan-major binding")
	}
	if eligibilityAdvisoryRequiresPlanBinding("POLICY_SCOPED") {
		t.Fatal("policy-scoped advisory must not require a plan-major binding")
	}
	if !eligibilityAdvisoryRequiresPlanBinding("NAMED_MAJORS") {
		t.Fatal("named-major advisory must require a plan-major binding")
	}
}

func TestEligibilityAdvisoryMissingPlanMajorDoesNotBlockApproval(
	t *testing.T,
) {
	querier := &advisoryBindingTestQuerier{
		rows: []pgx.Row{
			advisoryBindingTestRow{
				values: []any{int64(1), 2025},
			},
			advisoryBindingTestRow{
				values: []any{0},
			},
		},
	}

	blockers, err := eligibilityAdvisoryBindingBlockers(
		context.Background(),
		querier,
		"00000000-0000-0000-0000-000000000001",
		[]string{"湖南"},
		[]CharterEligibilityAdvisory{{
			AdvisoryID:   "advisory-1",
			SourceUnitID: "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
			ScopeBasis:   "NAMED_MAJORS",
			MajorNames:   []string{"地理科学"},
			ReviewStatus: "APPROVED",
		}},
	)
	if err != nil {
		t.Fatal(err)
	}
	if len(blockers) != 0 {
		t.Fatalf("blockers = %#v", blockers)
	}
}

func TestEligibilityAdvisoryBroadMajorCategoryRequiresResolution(
	t *testing.T,
) {
	querier := &advisoryBindingTestQuerier{
		rows: []pgx.Row{
			advisoryBindingTestRow{
				values: []any{int64(1), 2025},
			},
			advisoryBindingTestRow{
				values: []any{0},
			},
		},
	}

	blockers, err := eligibilityAdvisoryBindingBlockers(
		context.Background(),
		querier,
		"00000000-0000-0000-0000-000000000001",
		[]string{"湖南"},
		[]CharterEligibilityAdvisory{{
			AdvisoryID:   "advisory-broad",
			SourceUnitID: "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
			ScopeBasis:   "NAMED_MAJORS",
			MajorNames:   []string{"医学类专业"},
			ReviewStatus: "APPROVED",
		}},
	)
	if err != nil {
		t.Fatal(err)
	}
	if len(blockers) != 1 {
		t.Fatalf("blockers = %#v", blockers)
	}
	if blockers[0].Code != "ADVISORY_BINDING_UNRESOLVED" ||
		blockers[0].Stage != charterRuleReviewStageCompletion ||
		blockers[0].SourceUnitID != "rsu_aaaaaaaaaaaaaaaaaaaaaaaa" {
		t.Fatalf("blocker = %#v", blockers[0])
	}
	if !strings.Contains(blockers[0].Message, "医学类专业") {
		t.Fatalf("message = %q", blockers[0].Message)
	}
}

func TestBroadMajorCategoryName(t *testing.T) {
	if !isBroadMajorCategoryName("医学类专业") {
		t.Fatal("医学类专业 must be a broad category")
	}
	if !isBroadMajorCategoryName("工商管理类") {
		t.Fatal("工商管理类 must be a broad category")
	}
	if isBroadMajorCategoryName("临床医学") {
		t.Fatal("临床医学 is an exact major")
	}
}

func TestCharterRuleReadinessRecomputesCoverageAccounting(t *testing.T) {
	readiness := evaluateCharterRuleReadiness(charterRuleReadinessFacts{
		ContractVersion: "SOURCE_UNIT_COVERAGE_V1",
		RevisionID:      "00000000-0000-0000-0000-000000000001",
		CurrentRevision: true,
		Units: []CharterRuleReviewSourceUnit{{
			UnitID:      "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
			Disposition: "NOT_RELEVANT",
			DecidedBy:   "reviewer",
		}},
		Coverage: &CharterRuleReviewCoverage{
			ExtractionContractVersion: "SOURCE_UNIT_COVERAGE_V1",
			TotalUnits:                2,
			DisposedUnits:             2,
			NotRelevantUnits:          2,
		},
	})

	if readiness.CanCompleteReview || readiness.CanApproveRuleSet {
		t.Fatalf("readiness = %#v", readiness)
	}
	if !hasCharterReviewBlocker(
		readiness.Blockers,
		"COVERAGE_ACCOUNTING_MISMATCH",
	) {
		t.Fatalf("blockers = %#v", readiness.Blockers)
	}
}

func TestCharterRuleReadinessRejectsUnsupportedHardCueUnits(t *testing.T) {
	readiness := evaluateCharterRuleReadiness(charterRuleReadinessFacts{
		ContractVersion: "SOURCE_UNIT_COVERAGE_V1",
		RevisionID:      "00000000-0000-0000-0000-000000000001",
		CurrentRevision: true,
		Units: []CharterRuleReviewSourceUnit{{
			UnitID:      "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
			HardCue:     true,
			Disposition: "UNSUPPORTED",
			DecidedBy:   "rule-extraction-worker",
		}},
		Coverage: &CharterRuleReviewCoverage{
			ExtractionContractVersion: "SOURCE_UNIT_COVERAGE_V1",
			TotalUnits:                1,
			HardCueUnits:              1,
			DisposedUnits:             1,
			UnsupportedUnits:          1,
		},
	})

	if readiness.CanCompleteReview || readiness.CanApproveRuleSet {
		t.Fatalf("readiness = %#v", readiness)
	}
	if !hasCharterReviewBlocker(
		readiness.Blockers,
		"COVERAGE_UNSUPPORTED_UNITS",
	) {
		t.Fatalf("blockers = %#v", readiness.Blockers)
	}
}

func TestCharterRuleReadinessAllowsExactGlobalHealthPrerequisite(
	t *testing.T,
) {
	unitID := "rsu_aaaaaaaaaaaaaaaaaaaaaaaa"
	readiness := evaluateCharterRuleReadiness(charterRuleReadinessFacts{
		ContractVersion: "SOURCE_UNIT_COVERAGE_V1",
		RevisionID:      "00000000-0000-0000-0000-000000000001",
		CurrentRevision: true,
		Units: []CharterRuleReviewSourceUnit{{
			UnitID:      unitID,
			HardCue:     true,
			Disposition: "GLOBAL_HEALTH_PREREQUISITE",
			DecidedBy:   "rule-extraction-worker",
		}},
		GlobalHealthPrerequisites: []CharterGlobalHealthPrerequisite{{
			PrerequisiteID: "00000000-0000-0000-0000-000000000099",
			SourceUnitID:   unitID,
			SourceUnitIDs:  []string{unitID},
			ReviewStatus:   "VERIFIED",
			RevisionStatus: "ACTIVE",
		}},
		Coverage: &CharterRuleReviewCoverage{
			ExtractionContractVersion:     "SOURCE_UNIT_COVERAGE_V1",
			TotalUnits:                    1,
			HardCueUnits:                  1,
			DisposedUnits:                 1,
			GlobalHealthPrerequisiteUnits: 1,
		},
	})

	if !readiness.CanCompleteReview {
		t.Fatalf("readiness = %#v", readiness)
	}
	if hasCharterReviewBlockerAtStage(
		readiness.Blockers,
		charterRuleReviewStageCompletion,
	) {
		t.Fatalf("completion blockers = %#v", readiness.Blockers)
	}
	if hasCharterReviewBlocker(
		readiness.Blockers,
		"COVERAGE_UNSUPPORTED_UNITS",
	) {
		t.Fatalf("exact global health prerequisite must not be unsupported: %#v", readiness.Blockers)
	}
}

func TestExactGlobalHealthPrerequisiteDoesNotBlockRuleSetApproval(
	t *testing.T,
) {
	globalUnitID := "rsu_aaaaaaaaaaaaaaaaaaaaaaaa"
	ruleUnitID := "rsu_bbbbbbbbbbbbbbbbbbbbbbbb"
	revisionID := "00000000-0000-0000-0000-000000000001"
	coverage := &CharterRuleReviewCoverage{
		ExtractionContractVersion:     "SOURCE_UNIT_COVERAGE_V1",
		SourceSnapshotSHA256:          strings.Repeat("a", 64),
		UnitSnapshotSHA256:            strings.Repeat("b", 64),
		LedgerSHA256:                  strings.Repeat("c", 64),
		TotalUnits:                    2,
		HardCueUnits:                  2,
		DisposedUnits:                 2,
		RuleUnits:                     1,
		GlobalHealthPrerequisiteUnits: 1,
	}
	facts := charterRuleReadinessFacts{
		ContractVersion:      "SOURCE_UNIT_COVERAGE_V1",
		RevisionID:           revisionID,
		CurrentRevision:      true,
		SourceSnapshotSHA256: strings.Repeat("a", 64),
		Units: []CharterRuleReviewSourceUnit{
			{
				UnitID:      globalUnitID,
				HardCue:     true,
				Disposition: "GLOBAL_HEALTH_PREREQUISITE",
				DecidedBy:   "rule-extraction-worker",
			},
			{
				UnitID:      ruleUnitID,
				HardCue:     true,
				Disposition: "RULE",
				DecidedBy:   "rule-extraction-worker",
			},
		},
		GlobalHealthPrerequisites: []CharterGlobalHealthPrerequisite{{
			PrerequisiteID: "00000000-0000-0000-0000-000000000099",
			SourceUnitID:   globalUnitID,
			SourceUnitIDs:  []string{globalUnitID},
			ReviewStatus:   "VERIFIED",
			RevisionStatus: "ACTIVE",
		}},
		Coverage: coverage,
		Candidates: []CharterRuleReviewCandidate{{
			CandidateID:            "candidate-1",
			ClauseClassification:   "HARD_REQUIREMENT",
			CompileStatus:          "VALID",
			RuleTemplateID:         "rule_template_aaaaaaaaaaaaaaaaaaaaaaaa",
			ReviewStatus:           "PENDING",
			SemanticRepresentative: true,
		}},
		ReviewStatus: "COMPLETED",
	}
	first := evaluateCharterRuleReadiness(facts)
	facts.ReviewAttestation = &charterReviewAttestation{
		RevisionID:           revisionID,
		SourceSnapshotSHA256: coverage.SourceSnapshotSHA256,
		UnitSnapshotSHA256:   coverage.UnitSnapshotSHA256,
		CoverageLedgerSHA256: coverage.LedgerSHA256,
		EvidenceSetSHA256:    facts.EvidenceSetSHA256,
		ReviewSnapshotSHA256: first.ReviewSnapshot,
	}

	readiness := evaluateCharterRuleReadiness(facts)
	if !readiness.CanApproveRuleSet {
		t.Fatalf("readiness = %#v", readiness)
	}
	if hasCharterReviewBlocker(
		readiness.Blockers,
		"COVERAGE_UNSUPPORTED_UNITS",
	) || hasCharterReviewBlocker(
		readiness.Blockers,
		"GLOBAL_HEALTH_PREREQUISITE_REVIEW_REQUIRED",
	) {
		t.Fatalf("blockers = %#v", readiness.Blockers)
	}
}

func TestApprovedSchoolSpecificGlobalHealthDoesNotBlockRuleSetApproval(
	t *testing.T,
) {
	globalUnitID := "rsu_ffffffffffffffffffffffff"
	ruleUnitID := "rsu_abababababababababababab"
	revisionID := "00000000-0000-0000-0000-000000000001"
	coverage := &CharterRuleReviewCoverage{
		ExtractionContractVersion:     "SOURCE_UNIT_COVERAGE_V1",
		SourceSnapshotSHA256:          strings.Repeat("a", 64),
		UnitSnapshotSHA256:            strings.Repeat("b", 64),
		LedgerSHA256:                  strings.Repeat("c", 64),
		TotalUnits:                    2,
		HardCueUnits:                  2,
		DisposedUnits:                 2,
		RuleUnits:                     1,
		GlobalHealthPrerequisiteUnits: 1,
	}
	facts := charterRuleReadinessFacts{
		ContractVersion:      "SOURCE_UNIT_COVERAGE_V1",
		RevisionID:           revisionID,
		CurrentRevision:      true,
		SourceSnapshotSHA256: strings.Repeat("a", 64),
		Units: []CharterRuleReviewSourceUnit{
			{
				UnitID:      globalUnitID,
				HardCue:     true,
				Disposition: "GLOBAL_HEALTH_PREREQUISITE",
				DecidedBy:   "rule-extraction-worker",
			},
			{
				UnitID:      ruleUnitID,
				HardCue:     true,
				Disposition: "RULE",
				DecidedBy:   "rule-extraction-worker",
			},
		},
		GlobalHealthPrerequisites: []CharterGlobalHealthPrerequisite{{
			PrerequisiteID:   "00000000-0000-0000-0000-000000000094",
			SourceUnitID:     globalUnitID,
			SourceUnitIDs:    []string{globalUnitID},
			ScopeKind:        "SCHOOL_SPECIFIC",
			ReviewStatus:     "APPROVED_SCHOOL_SPECIFIC",
			ReviewedBy:       "reviewer-1",
			RevisionStatus:   "ACTIVE",
			DependencyStatus: "CURRENT",
		}},
		Coverage: coverage,
		Candidates: []CharterRuleReviewCandidate{{
			CandidateID:            "candidate-1",
			ClauseClassification:   "HARD_REQUIREMENT",
			CompileStatus:          "VALID",
			RuleTemplateID:         "rule_template_abababababababababababab",
			ReviewStatus:           "PENDING",
			SemanticRepresentative: true,
		}},
		ReviewStatus: "COMPLETED",
	}
	first := evaluateCharterRuleReadiness(facts)
	facts.ReviewAttestation = &charterReviewAttestation{
		RevisionID:           revisionID,
		SourceSnapshotSHA256: coverage.SourceSnapshotSHA256,
		UnitSnapshotSHA256:   coverage.UnitSnapshotSHA256,
		CoverageLedgerSHA256: coverage.LedgerSHA256,
		EvidenceSetSHA256:    facts.EvidenceSetSHA256,
		ReviewSnapshotSHA256: first.ReviewSnapshot,
	}

	readiness := evaluateCharterRuleReadiness(facts)
	if !readiness.CanApproveRuleSet {
		t.Fatalf("readiness = %#v", readiness)
	}
	if hasCharterReviewBlocker(
		readiness.Blockers,
		"GLOBAL_HEALTH_PREREQUISITE_REVIEW_REQUIRED",
	) {
		t.Fatalf("blockers = %#v", readiness.Blockers)
	}
}

func TestCharterRuleReadinessBlocksUnresolvedGlobalHealthPrerequisite(
	t *testing.T,
) {
	unitID := "rsu_bbbbbbbbbbbbbbbbbbbbbbbb"
	readiness := evaluateCharterRuleReadiness(charterRuleReadinessFacts{
		ContractVersion: "SOURCE_UNIT_COVERAGE_V1",
		RevisionID:      "00000000-0000-0000-0000-000000000001",
		CurrentRevision: true,
		Units: []CharterRuleReviewSourceUnit{{
			UnitID:      unitID,
			HardCue:     true,
			Disposition: "GLOBAL_HEALTH_PREREQUISITE",
			DecidedBy:   "rule-extraction-worker",
		}},
		GlobalHealthPrerequisites: []CharterGlobalHealthPrerequisite{{
			PrerequisiteID: "00000000-0000-0000-0000-000000000098",
			SourceUnitID:   unitID,
			SourceUnitIDs:  []string{unitID},
			ReviewStatus:   "PENDING_REVIEW",
		}},
		Coverage: &CharterRuleReviewCoverage{
			ExtractionContractVersion:     "SOURCE_UNIT_COVERAGE_V1",
			TotalUnits:                    1,
			HardCueUnits:                  1,
			DisposedUnits:                 1,
			GlobalHealthPrerequisiteUnits: 1,
		},
	})

	if readiness.CanCompleteReview {
		t.Fatalf("readiness = %#v", readiness)
	}
	if !hasCharterReviewBlocker(
		readiness.Blockers,
		"GLOBAL_HEALTH_PREREQUISITE_REVIEW_REQUIRED",
	) {
		t.Fatalf("blockers = %#v", readiness.Blockers)
	}
}

func TestCharterRuleReadinessBlocksStaleGlobalHealthPolicy(
	t *testing.T,
) {
	unitID := "rsu_cccccccccccccccccccccccc"
	readiness := evaluateCharterRuleReadiness(charterRuleReadinessFacts{
		ContractVersion: "SOURCE_UNIT_COVERAGE_V1",
		RevisionID:      "00000000-0000-0000-0000-000000000001",
		CurrentRevision: true,
		Units: []CharterRuleReviewSourceUnit{{
			UnitID:      unitID,
			HardCue:     true,
			Disposition: "GLOBAL_HEALTH_PREREQUISITE",
			DecidedBy:   "rule-extraction-worker",
		}},
		GlobalHealthPrerequisites: []CharterGlobalHealthPrerequisite{{
			PrerequisiteID: "00000000-0000-0000-0000-000000000097",
			SourceUnitID:   unitID,
			SourceUnitIDs:  []string{unitID},
			ReviewStatus:   "VERIFIED",
			RevisionStatus: "SUPERSEDED",
		}},
		Coverage: &CharterRuleReviewCoverage{
			ExtractionContractVersion:     "SOURCE_UNIT_COVERAGE_V1",
			TotalUnits:                    1,
			HardCueUnits:                  1,
			DisposedUnits:                 1,
			GlobalHealthPrerequisiteUnits: 1,
		},
	})

	if !hasCharterReviewBlocker(
		readiness.Blockers,
		"GLOBAL_HEALTH_PREREQUISITE_POLICY_STALE",
	) {
		t.Fatalf("blockers = %#v", readiness.Blockers)
	}
}

func TestCharterRuleReadinessAllowsApprovedSchoolSpecificHealthPrerequisite(
	t *testing.T,
) {
	unitID := "rsu_dddddddddddddddddddddddd"
	readiness := evaluateCharterRuleReadiness(charterRuleReadinessFacts{
		ContractVersion: "SOURCE_UNIT_COVERAGE_V1",
		RevisionID:      "00000000-0000-0000-0000-000000000001",
		CurrentRevision: true,
		Units: []CharterRuleReviewSourceUnit{{
			UnitID:      unitID,
			HardCue:     true,
			Disposition: "GLOBAL_HEALTH_PREREQUISITE",
			DecidedBy:   "rule-extraction-worker",
		}},
		GlobalHealthPrerequisites: []CharterGlobalHealthPrerequisite{{
			PrerequisiteID: "00000000-0000-0000-0000-000000000096",
			SourceUnitID:   unitID,
			SourceUnitIDs:  []string{unitID},
			ScopeKind:      "SCHOOL_SPECIFIC",
			ReviewStatus:   "APPROVED_SCHOOL_SPECIFIC",
			ReviewedBy:     "reviewer-1",
			RevisionStatus: "ACTIVE",
		}},
		Coverage: &CharterRuleReviewCoverage{
			ExtractionContractVersion:     "SOURCE_UNIT_COVERAGE_V1",
			TotalUnits:                    1,
			HardCueUnits:                  1,
			DisposedUnits:                 1,
			GlobalHealthPrerequisiteUnits: 1,
		},
	})

	if !readiness.CanCompleteReview {
		t.Fatalf("readiness = %#v", readiness)
	}
	if hasCharterReviewBlocker(
		readiness.Blockers,
		"GLOBAL_HEALTH_PREREQUISITE_REVIEW_REQUIRED",
	) {
		t.Fatalf("blockers = %#v", readiness.Blockers)
	}
}

func TestCharterRuleReadinessBlocksStaleApprovedSchoolSpecificPrerequisite(
	t *testing.T,
) {
	unitID := "rsu_eeeeeeeeeeeeeeeeeeeeeeee"
	readiness := evaluateCharterRuleReadiness(charterRuleReadinessFacts{
		ContractVersion: "SOURCE_UNIT_COVERAGE_V1",
		RevisionID:      "00000000-0000-0000-0000-000000000001",
		CurrentRevision: true,
		Units: []CharterRuleReviewSourceUnit{{
			UnitID:      unitID,
			HardCue:     true,
			Disposition: "GLOBAL_HEALTH_PREREQUISITE",
			DecidedBy:   "rule-extraction-worker",
		}},
		GlobalHealthPrerequisites: []CharterGlobalHealthPrerequisite{{
			PrerequisiteID: "00000000-0000-0000-0000-000000000095",
			SourceUnitID:   unitID,
			SourceUnitIDs:  []string{unitID},
			ScopeKind:      "SCHOOL_SPECIFIC",
			ReviewStatus:   "APPROVED_SCHOOL_SPECIFIC",
			ReviewedBy:     "reviewer-1",
			RevisionStatus: "SUPERSEDED",
		}},
		Coverage: &CharterRuleReviewCoverage{
			ExtractionContractVersion:     "SOURCE_UNIT_COVERAGE_V1",
			TotalUnits:                    1,
			HardCueUnits:                  1,
			DisposedUnits:                 1,
			GlobalHealthPrerequisiteUnits: 1,
		},
	})

	if !hasCharterReviewBlocker(
		readiness.Blockers,
		"GLOBAL_HEALTH_PREREQUISITE_POLICY_STALE",
	) {
		t.Fatalf("blockers = %#v", readiness.Blockers)
	}
}

func TestCharterRuleReadinessTreatsOutOfV1ScopeAsDisposed(t *testing.T) {
	readiness := evaluateCharterRuleReadiness(charterRuleReadinessFacts{
		ContractVersion: "SOURCE_UNIT_COVERAGE_V1",
		RevisionID:      "00000000-0000-0000-0000-000000000001",
		CurrentRevision: true,
		Units: []CharterRuleReviewSourceUnit{{
			UnitID:               "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
			HardCue:              true,
			Disposition:          "OUT_OF_V1_SCOPE",
			DispositionRationale: "艺术类特殊类型招生不在 V1 普通本科招生范围内。",
			DecidedBy:            "rule-extraction-worker",
		}},
		Coverage: &CharterRuleReviewCoverage{
			ExtractionContractVersion: "SOURCE_UNIT_COVERAGE_V1",
			TotalUnits:                1,
			HardCueUnits:              1,
			DisposedUnits:             1,
			OutOfV1ScopeUnits:         1,
		},
	})

	if !readiness.CanCompleteReview {
		t.Fatalf("readiness = %#v", readiness)
	}
	if hasCharterReviewBlockerAtStage(
		readiness.Blockers,
		charterRuleReviewStageCompletion,
	) {
		t.Fatalf("completion blockers = %#v", readiness.Blockers)
	}
	if hasCharterReviewBlocker(
		readiness.Blockers,
		"COVERAGE_UNSUPPORTED_UNITS",
	) || hasCharterReviewBlocker(
		readiness.Blockers,
		"COVERAGE_ACCOUNTING_MISMATCH",
	) {
		t.Fatalf("blockers = %#v", readiness.Blockers)
	}
}

func TestCharterRuleReadinessBlocksPendingAdvisoryReview(t *testing.T) {
	readiness := evaluateCharterRuleReadiness(charterRuleReadinessFacts{
		ContractVersion: "SOURCE_UNIT_COVERAGE_V1",
		RevisionID:      "00000000-0000-0000-0000-000000000001",
		CurrentRevision: true,
		Units: []CharterRuleReviewSourceUnit{{
			UnitID:      "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
			HardCue:     true,
			Disposition: "ADVISORY",
		}},
		Advisories: []CharterEligibilityAdvisory{{
			AdvisoryID:   "advisory-1",
			SourceUnitID: "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
			ReviewStatus: "PENDING",
		}},
		Coverage: &CharterRuleReviewCoverage{
			ExtractionContractVersion: "SOURCE_UNIT_COVERAGE_V1",
			TotalUnits:                1,
			HardCueUnits:              1,
			DisposedUnits:             1,
			AdvisoryUnits:             1,
		},
	})

	if readiness.CanCompleteReview {
		t.Fatalf("readiness = %#v", readiness)
	}
	if !hasCharterReviewBlocker(
		readiness.Blockers,
		"ADVISORY_REVIEW_PENDING",
	) {
		t.Fatalf("blockers = %#v", readiness.Blockers)
	}
}

func TestCharterRuleReadinessRequiresAdvisoryForAdvisoryUnit(t *testing.T) {
	readiness := evaluateCharterRuleReadiness(charterRuleReadinessFacts{
		ContractVersion: "SOURCE_UNIT_COVERAGE_V1",
		RevisionID:      "00000000-0000-0000-0000-000000000001",
		CurrentRevision: true,
		Units: []CharterRuleReviewSourceUnit{{
			UnitID:      "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
			Disposition: "ADVISORY",
		}},
		Coverage: &CharterRuleReviewCoverage{
			ExtractionContractVersion: "SOURCE_UNIT_COVERAGE_V1",
			TotalUnits:                1,
			DisposedUnits:             1,
			AdvisoryUnits:             1,
		},
	})

	if readiness.CanCompleteReview {
		t.Fatalf("readiness = %#v", readiness)
	}
	if !hasCharterReviewBlocker(
		readiness.Blockers,
		"ADVISORY_EXTRACTION_MISSING",
	) {
		t.Fatalf("blockers = %#v", readiness.Blockers)
	}
}

func TestCharterRuleReadinessBlocksUnresolvedPolicyReference(t *testing.T) {
	readiness := evaluateCharterRuleReadiness(charterRuleReadinessFacts{
		ContractVersion: "SOURCE_UNIT_COVERAGE_V1",
		RevisionID:      "00000000-0000-0000-0000-000000000001",
		CurrentRevision: true,
		Units: []CharterRuleReviewSourceUnit{{
			UnitID:      "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
			Disposition: "ADVISORY",
		}},
		Advisories: []CharterEligibilityAdvisory{{
			AdvisoryID:               "advisory-1",
			SourceUnitID:             "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
			ReviewStatus:             "PENDING",
			PolicyReferenceErrorCode: sharedPolicyClauseMissingCode,
			PolicyReferenceError:     "该提醒引用的政策条款尚未收录。",
		}},
		Coverage: &CharterRuleReviewCoverage{
			ExtractionContractVersion: "SOURCE_UNIT_COVERAGE_V1",
			TotalUnits:                1,
			DisposedUnits:             1,
			AdvisoryUnits:             1,
		},
	})

	if readiness.CanCompleteReview {
		t.Fatalf("readiness = %#v", readiness)
	}
	if !hasCharterReviewBlocker(
		readiness.Blockers,
		"ADVISORY_POLICY_REFERENCE_UNRESOLVED",
	) {
		t.Fatalf("blockers = %#v", readiness.Blockers)
	}
}

func TestCharterRuleReadinessBlocksStalePolicyRevision(t *testing.T) {
	readiness := evaluateCharterRuleReadiness(charterRuleReadinessFacts{
		ContractVersion: "SOURCE_UNIT_COVERAGE_V1",
		RevisionID:      "00000000-0000-0000-0000-000000000001",
		CurrentRevision: true,
		Units: []CharterRuleReviewSourceUnit{{
			UnitID:      "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
			Disposition: "ADVISORY",
		}},
		Advisories: []CharterEligibilityAdvisory{{
			AdvisoryID:               "advisory-1",
			SourceUnitID:             "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
			ReviewStatus:             "APPROVED",
			PolicyReferenceErrorCode: sharedPolicyRevisionStaleCode,
			PolicyReferenceError:     "共享政策文件已更新。",
		}},
		Coverage: &CharterRuleReviewCoverage{
			ExtractionContractVersion: "SOURCE_UNIT_COVERAGE_V1",
			TotalUnits:                1,
			DisposedUnits:             1,
			AdvisoryUnits:             1,
		},
	})

	if readiness.CanApproveRuleSet {
		t.Fatalf("readiness = %#v", readiness)
	}
	if !hasCharterReviewBlocker(
		readiness.Blockers,
		"ADVISORY_POLICY_REFERENCE_STALE",
	) {
		t.Fatalf("blockers = %#v", readiness.Blockers)
	}
}

func TestCharterRuleReadinessAllowsIgnoredStalePolicyAdvisory(t *testing.T) {
	readiness := evaluateCharterRuleReadiness(charterRuleReadinessFacts{
		ContractVersion: "SOURCE_UNIT_COVERAGE_V1",
		RevisionID:      "00000000-0000-0000-0000-000000000001",
		CurrentRevision: true,
		Units: []CharterRuleReviewSourceUnit{{
			UnitID:      "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
			Disposition: "ADVISORY",
		}},
		Advisories: []CharterEligibilityAdvisory{{
			AdvisoryID:               "advisory-1",
			SourceUnitID:             "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
			ReviewStatus:             "IGNORED",
			PolicyReferenceErrorCode: sharedPolicyRevisionStaleCode,
			PolicyReferenceError:     "共享政策文件已更新。",
		}},
		Coverage: &CharterRuleReviewCoverage{
			ExtractionContractVersion: "SOURCE_UNIT_COVERAGE_V1",
			TotalUnits:                1,
			DisposedUnits:             1,
			AdvisoryUnits:             1,
		},
	})

	if hasCharterReviewBlocker(
		readiness.Blockers,
		"ADVISORY_POLICY_REFERENCE_STALE",
	) || hasCharterReviewBlocker(
		readiness.Blockers,
		"ADVISORY_REVIEW_PENDING",
	) {
		t.Fatalf("blockers = %#v", readiness.Blockers)
	}
}

func TestCharterRuleReadinessAllowsNamedManualExclusion(t *testing.T) {
	readiness := evaluateCharterRuleReadiness(charterRuleReadinessFacts{
		ContractVersion: "SOURCE_UNIT_COVERAGE_V1",
		RevisionID:      "00000000-0000-0000-0000-000000000001",
		CurrentRevision: true,
		Units: []CharterRuleReviewSourceUnit{{
			UnitID:               "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
			HardCue:              true,
			Disposition:          "MANUAL_EXCLUSION",
			DispositionRationale: "画像字段不足，排除音乐表演专业",
			DecidedBy:            "reviewer",
			ExceptionReasonCode:  "PROFILE_FIELD_UNSUPPORTED",
			AffectedMajorNames:   []string{"音乐表演（器乐）", "音乐表演（声乐）"},
		}},
		Coverage: &CharterRuleReviewCoverage{
			ExtractionContractVersion: "SOURCE_UNIT_COVERAGE_V1",
			TotalUnits:                1,
			HardCueUnits:              1,
			DisposedUnits:             1,
			ManualExclusionUnits:      1,
		},
	})

	if !readiness.CanCompleteReview {
		t.Fatalf("readiness = %#v", readiness)
	}
	if hasCharterReviewBlockerAtStage(
		readiness.Blockers,
		charterRuleReviewStageCompletion,
	) {
		t.Fatalf("completion blockers = %#v", readiness.Blockers)
	}
}

func TestCharterRuleReadinessMakesLegacyBatchesReadOnly(t *testing.T) {
	readiness := evaluateCharterRuleReadiness(charterRuleReadinessFacts{
		ContractVersion: "LEGACY_CHUNK_V1",
		RevisionID:      "00000000-0000-0000-0000-000000000001",
		CurrentRevision: true,
	})

	if !readiness.Legacy ||
		readiness.CanCompleteReview ||
		readiness.CanApproveRuleSet {
		t.Fatalf("readiness = %#v", readiness)
	}
	if !hasCharterReviewBlocker(
		readiness.Blockers,
		"EXTRACTION_LEGACY_READ_ONLY",
	) {
		t.Fatalf("blockers = %#v", readiness.Blockers)
	}
}

func TestCharterRuleReadinessBlocksUnfinishedReextractionJobs(t *testing.T) {
	readiness := evaluateCharterRuleReadiness(charterRuleReadinessFacts{
		ContractVersion: "SOURCE_UNIT_COVERAGE_V1",
		RevisionID:      "00000000-0000-0000-0000-000000000001",
		CurrentRevision: true,
		Units: []CharterRuleReviewSourceUnit{{
			UnitID:      "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
			Disposition: "NOT_RELEVANT",
			DecidedBy:   "reviewer",
		}},
		Coverage: &CharterRuleReviewCoverage{
			ExtractionContractVersion: "SOURCE_UNIT_COVERAGE_V1",
			TotalUnits:                1,
			DisposedUnits:             1,
			NotRelevantUnits:          1,
		},
		Jobs: []RuleReextractionJob{{
			JobID:  "job-failed",
			Status: "FAILED",
		}},
	})

	if readiness.CanCompleteReview || readiness.CanApproveRuleSet {
		t.Fatalf("readiness = %#v", readiness)
	}
	if !hasCharterReviewBlocker(
		readiness.Blockers,
		"REEXTRACTION_JOB_INCOMPLETE",
	) {
		t.Fatalf("blockers = %#v", readiness.Blockers)
	}
}

func TestCharterRuleReadinessIgnoresFailedJobSupersededForSameUnit(
	t *testing.T,
) {
	readiness := evaluateCharterRuleReadiness(charterRuleReadinessFacts{
		ContractVersion: "SOURCE_UNIT_COVERAGE_V1",
		RevisionID:      "00000000-0000-0000-0000-000000000001",
		CurrentRevision: true,
		Units: []CharterRuleReviewSourceUnit{{
			UnitID:      "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
			Disposition: "RULE",
			DecidedBy:   "rule-extraction-worker",
		}},
		Coverage: &CharterRuleReviewCoverage{
			ExtractionContractVersion: "SOURCE_UNIT_COVERAGE_V1",
			TotalUnits:                1,
			DisposedUnits:             1,
			RuleUnits:                 1,
		},
		Jobs: []RuleReextractionJob{
			{
				JobID:  "job-advisory-failed",
				Status: "FAILED",
				RequestedUnitIDs: []string{
					"rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
				},
			},
			{
				JobID:  "job-rule-succeeded",
				Status: "SUCCEEDED",
				RequestedUnitIDs: []string{
					"rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
				},
			},
		},
	})

	if !readiness.CanCompleteReview {
		t.Fatalf("superseded failure should not block: %#v", readiness)
	}
	if hasCharterReviewBlocker(
		readiness.Blockers,
		"REEXTRACTION_JOB_INCOMPLETE",
	) {
		t.Fatalf("blockers = %#v", readiness.Blockers)
	}
}

func TestCharterRuleReadinessStillBlocksLatestFailedUnit(
	t *testing.T,
) {
	readiness := evaluateCharterRuleReadiness(charterRuleReadinessFacts{
		ContractVersion: "SOURCE_UNIT_COVERAGE_V1",
		RevisionID:      "00000000-0000-0000-0000-000000000001",
		CurrentRevision: true,
		Units: []CharterRuleReviewSourceUnit{
			{
				UnitID:      "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
				Disposition: "NOT_RELEVANT",
				DecidedBy:   "reviewer",
			},
			{
				UnitID:      "rsu_bbbbbbbbbbbbbbbbbbbbbbbb",
				Disposition: "NOT_RELEVANT",
				DecidedBy:   "reviewer",
			},
		},
		Coverage: &CharterRuleReviewCoverage{
			ExtractionContractVersion: "SOURCE_UNIT_COVERAGE_V1",
			TotalUnits:                2,
			DisposedUnits:             2,
			NotRelevantUnits:          2,
		},
		Jobs: []RuleReextractionJob{
			{
				JobID:  "job-a-failed",
				Status: "FAILED",
				RequestedUnitIDs: []string{
					"rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
				},
			},
			{
				JobID:  "job-b-succeeded",
				Status: "SUCCEEDED",
				RequestedUnitIDs: []string{
					"rsu_bbbbbbbbbbbbbbbbbbbbbbbb",
				},
			},
		},
	})

	if readiness.CanCompleteReview {
		t.Fatalf("unresolved unit should still block: %#v", readiness)
	}
	if !hasCharterReviewBlocker(
		readiness.Blockers,
		"REEXTRACTION_JOB_INCOMPLETE",
	) {
		t.Fatalf("blockers = %#v", readiness.Blockers)
	}
}

func TestCharterRuleReadinessBlocksParseQualityCompletionGates(t *testing.T) {
	readiness := evaluateCharterRuleReadiness(charterRuleReadinessFacts{
		ContractVersion: "SOURCE_UNIT_COVERAGE_V1",
		RevisionID:      "00000000-0000-0000-0000-000000000001",
		CurrentRevision: true,
		Units: []CharterRuleReviewSourceUnit{{
			UnitID:      "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
			Disposition: "NOT_RELEVANT",
			DecidedBy:   "reviewer",
		}},
		Coverage: &CharterRuleReviewCoverage{
			ExtractionContractVersion: "SOURCE_UNIT_COVERAGE_V1",
			TotalUnits:                1,
			DisposedUnits:             1,
			NotRelevantUnits:          1,
		},
		ParseQuality: CharterParseQuality{
			Status:                CharterParseQualityWarning,
			BlockingForCompletion: true,
			Diagnostics: []CharterParseDiagnostic{{
				Code:     CharterDiagnosticTableRelationLost,
				Severity: "WARNING",
			}},
		},
	})

	if readiness.CanCompleteReview || readiness.CanApproveRuleSet {
		t.Fatalf("readiness = %#v", readiness)
	}
	if !hasCharterReviewBlocker(
		readiness.Blockers,
		"PARSE_QUALITY_BLOCKING",
	) {
		t.Fatalf("blockers = %#v", readiness.Blockers)
	}
}

func TestCharterRuleReadinessCarriesEvidenceBlockersIntoCompletionGate(
	t *testing.T,
) {
	readiness := evaluateCharterRuleReadiness(charterRuleReadinessFacts{
		ContractVersion: "SOURCE_UNIT_COVERAGE_V1",
		RevisionID:      "00000000-0000-0000-0000-000000000001",
		CurrentRevision: true,
		Units: []CharterRuleReviewSourceUnit{{
			UnitID:      "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
			Disposition: "NOT_RELEVANT",
			DecidedBy:   "reviewer",
		}},
		Coverage: &CharterRuleReviewCoverage{
			ExtractionContractVersion: "SOURCE_UNIT_COVERAGE_V1",
			TotalUnits:                1,
			DisposedUnits:             1,
			NotRelevantUnits:          1,
		},
		EvidenceBlockers: []CharterRuleReviewBlocker{
			charterRuleReviewBlocker(
				"EVIDENCE_MISSING",
				"有效硬规则没有可定位的原文证据。",
				"candidate-1",
				"",
			),
		},
	})

	if readiness.CanCompleteReview || readiness.CanApproveRuleSet {
		t.Fatalf("readiness = %#v", readiness)
	}
	if !hasCharterReviewBlocker(readiness.Blockers, "EVIDENCE_MISSING") {
		t.Fatalf("blockers = %#v", readiness.Blockers)
	}
}

func TestCharterRuleReadinessSeparatesCompletionFromApproval(t *testing.T) {
	readiness := evaluateCharterRuleReadiness(charterRuleReadinessFacts{
		ContractVersion: "SOURCE_UNIT_COVERAGE_V1",
		RevisionID:      "00000000-0000-0000-0000-000000000001",
		CurrentRevision: true,
		ReviewStatus:    "IN_REVIEW",
		Units: []CharterRuleReviewSourceUnit{{
			UnitID:      "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
			Disposition: "NOT_RELEVANT",
			DecidedBy:   "reviewer",
		}},
		Coverage: &CharterRuleReviewCoverage{
			ExtractionContractVersion: "SOURCE_UNIT_COVERAGE_V1",
			TotalUnits:                1,
			DisposedUnits:             1,
			NotRelevantUnits:          1,
		},
	})

	if !readiness.CanCompleteReview {
		t.Fatalf("completion should be available: %#v", readiness)
	}
	if readiness.CanApproveRuleSet {
		t.Fatalf("approval should require completed review: %#v", readiness)
	}
	if !hasCharterReviewBlocker(
		readiness.Blockers,
		"EXTRACTION_REVIEW_NOT_COMPLETED",
	) {
		t.Fatalf("blockers = %#v", readiness.Blockers)
	}
}

func TestCharterRuleReadinessRequiresCurrentReviewAttestationForApproval(
	t *testing.T,
) {
	readiness := evaluateCharterRuleReadiness(charterRuleReadinessFacts{
		ContractVersion: "SOURCE_UNIT_COVERAGE_V1",
		RevisionID:      "00000000-0000-0000-0000-000000000001",
		CurrentRevision: true,
		ReviewStatus:    "COMPLETED",
		Units: []CharterRuleReviewSourceUnit{{
			UnitID:      "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
			Disposition: "NOT_RELEVANT",
			DecidedBy:   "reviewer",
		}},
		Coverage: &CharterRuleReviewCoverage{
			ExtractionContractVersion: "SOURCE_UNIT_COVERAGE_V1",
			TotalUnits:                1,
			DisposedUnits:             1,
			NotRelevantUnits:          1,
		},
	})

	if !readiness.CanCompleteReview {
		t.Fatalf("completion should be available: %#v", readiness)
	}
	if readiness.CanApproveRuleSet {
		t.Fatalf("approval should require attestation: %#v", readiness)
	}
	if !hasCharterReviewBlocker(
		readiness.Blockers,
		"EVIDENCE_REVIEW_NOT_ATTESTED",
	) {
		t.Fatalf("blockers = %#v", readiness.Blockers)
	}
}

func TestCharterRuleReadinessDoesNotBlockRuleApprovalForPlanScopeAmbiguity(
	t *testing.T,
) {
	readiness := evaluateCharterRuleReadiness(charterRuleReadinessFacts{
		ContractVersion:      "SOURCE_UNIT_COVERAGE_V1",
		RevisionID:           "00000000-0000-0000-0000-000000000001",
		CurrentRevision:      true,
		ReviewStatus:         "COMPLETED",
		SourceSnapshotSHA256: strings.Repeat("a", 64),
		EvidenceSetSHA256:    strings.Repeat("d", 64),
		SelectedProvinces:    []string{"湖南"},
		AvailableProvinces:   []string{"湖南"},
		ApprovalRequested:    true,
		ReviewAttestation: &charterReviewAttestation{
			AttestationID:        "review-attestation-1",
			RevisionID:           "00000000-0000-0000-0000-000000000001",
			SourceSnapshotSHA256: strings.Repeat("a", 64),
			UnitSnapshotSHA256:   strings.Repeat("b", 64),
			CoverageLedgerSHA256: strings.Repeat("c", 64),
			EvidenceSetSHA256:    strings.Repeat("d", 64),
			ReviewSnapshotSHA256: "9bd09a049b6442be852c59cc5ef572c4d64b25fc08d1682af67a24ba811fce1f",
		},
		Units: []CharterRuleReviewSourceUnit{{
			UnitID:      "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
			Disposition: "RULE",
			DecidedBy:   "rule-extraction-worker",
		}},
		Coverage: &CharterRuleReviewCoverage{
			ExtractionContractVersion: "SOURCE_UNIT_COVERAGE_V1",
			SourceSnapshotSHA256:      strings.Repeat("a", 64),
			UnitSnapshotSHA256:        strings.Repeat("b", 64),
			LedgerSHA256:              strings.Repeat("c", 64),
			TotalUnits:                1,
			DisposedUnits:             1,
			RuleUnits:                 1,
		},
		Candidates: []CharterRuleReviewCandidate{{
			CandidateID:            "candidate-1",
			ClauseClassification:   "HARD_REQUIREMENT",
			CompileStatus:          "VALID",
			RuleTemplateID:         "rule_template_aaaaaaaaaaaaaaaaaaaaaaaa",
			ScopeCompilation:       []byte(`{"scope_basis":"MAJOR_GROUP","compiled_scope_status":"AMBIGUOUS","dependency_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","plan_snapshot_sha256":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"}`),
			SemanticRepresentative: true,
		}},
	})

	if !readiness.CanCompleteReview {
		t.Fatalf("scope should not block completion: %#v", readiness)
	}
	if !readiness.CanApproveRuleSet {
		t.Fatalf("approval should be plan-independent: %#v", readiness)
	}
	if hasCharterReviewBlocker(
		readiness.Blockers,
		"MAJOR_SCOPE_AMBIGUOUS",
	) {
		t.Fatalf("plan mapping blocked rule approval: %#v", readiness.Blockers)
	}
}

func TestCharterRuleReadinessAllowsSchoolRuleApprovalWithoutPlanCompilation(
	t *testing.T,
) {
	readiness := evaluateCharterRuleReadiness(charterRuleReadinessFacts{
		ContractVersion:      "SOURCE_UNIT_COVERAGE_V1",
		RevisionID:           "00000000-0000-0000-0000-000000000001",
		CurrentRevision:      true,
		ReviewStatus:         "COMPLETED",
		SourceSnapshotSHA256: strings.Repeat("a", 64),
		EvidenceSetSHA256:    strings.Repeat("d", 64),
		SelectedProvinces:    []string{"湖南"},
		AvailableProvinces:   []string{"湖南"},
		ApprovalRequested:    true,
		ReviewAttestation: &charterReviewAttestation{
			AttestationID:        "review-attestation-1",
			RevisionID:           "00000000-0000-0000-0000-000000000001",
			SourceSnapshotSHA256: strings.Repeat("a", 64),
			UnitSnapshotSHA256:   strings.Repeat("b", 64),
			CoverageLedgerSHA256: strings.Repeat("c", 64),
			EvidenceSetSHA256:    strings.Repeat("d", 64),
			ReviewSnapshotSHA256: "9bd09a049b6442be852c59cc5ef572c4d64b25fc08d1682af67a24ba811fce1f",
		},
		Units: []CharterRuleReviewSourceUnit{{
			UnitID:      "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
			Disposition: "RULE",
			DecidedBy:   "rule-extraction-worker",
		}},
		Coverage: &CharterRuleReviewCoverage{
			ExtractionContractVersion: "SOURCE_UNIT_COVERAGE_V1",
			SourceSnapshotSHA256:      strings.Repeat("a", 64),
			UnitSnapshotSHA256:        strings.Repeat("b", 64),
			LedgerSHA256:              strings.Repeat("c", 64),
			TotalUnits:                1,
			DisposedUnits:             1,
			RuleUnits:                 1,
		},
		Candidates: []CharterRuleReviewCandidate{{
			CandidateID:            "candidate-1",
			ClauseClassification:   "HARD_REQUIREMENT",
			CompileStatus:          "VALID",
			RuleTemplateID:         "rule_template_aaaaaaaaaaaaaaaaaaaaaaaa",
			SemanticRepresentative: true,
		}},
	})

	if !readiness.CanApproveRuleSet {
		t.Fatalf("approval should be plan-independent: %#v", readiness)
	}
	if hasCharterReviewBlocker(
		readiness.Blockers,
		"MAJOR_SCOPE_COMPILATION_MISSING",
	) {
		t.Fatalf("missing plan compilation blocked approval: %#v", readiness.Blockers)
	}
}

func TestCharterRuleReadinessRequiresApprovedRuleCompilation(t *testing.T) {
	readiness := evaluateCharterRuleReadiness(charterRuleReadinessFacts{
		ContractVersion: "SOURCE_UNIT_COVERAGE_V1",
		RevisionID:      "00000000-0000-0000-0000-000000000001",
		CurrentRevision: true,
		ReviewStatus:    "COMPLETED",
		ReviewAttestation: &charterReviewAttestation{
			AttestationID: "review-attestation-1",
		},
		Units: []CharterRuleReviewSourceUnit{{
			UnitID:      "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
			Disposition: "RULE",
			DecidedBy:   "rule-extraction-worker",
		}},
		Coverage: &CharterRuleReviewCoverage{
			ExtractionContractVersion: "SOURCE_UNIT_COVERAGE_V1",
			TotalUnits:                1,
			DisposedUnits:             1,
			RuleUnits:                 1,
		},
		Candidates: []CharterRuleReviewCandidate{{
			CandidateID:            "candidate-1",
			ClauseClassification:   "HARD_REQUIREMENT",
			CompileStatus:          "INVALID",
			ScopeCompilation:       []byte(`{"scope_basis":"NAMED_MAJORS","compiled_scope_status":"COMPILED","dependency_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","plan_snapshot_sha256":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"}`),
			SemanticRepresentative: true,
		}},
	})

	if readiness.CanApproveRuleSet {
		t.Fatalf("approval should be blocked: %#v", readiness)
	}
	if !hasCharterReviewBlocker(
		readiness.Blockers,
		"RULE_NOT_COMPILABLE",
	) {
		t.Fatalf("blockers = %#v", readiness.Blockers)
	}
}

func TestCharterRuleReadinessRequiresCoverageLedger(t *testing.T) {
	readiness := evaluateCharterRuleReadiness(charterRuleReadinessFacts{
		ContractVersion: "SOURCE_UNIT_COVERAGE_V1",
		RevisionID:      "00000000-0000-0000-0000-000000000001",
		CurrentRevision: true,
		ReviewStatus:    "IN_REVIEW",
		Units: []CharterRuleReviewSourceUnit{{
			UnitID:      "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
			Disposition: "NOT_RELEVANT",
			DecidedBy:   "reviewer",
		}},
	})

	if readiness.CanCompleteReview || readiness.CanApproveRuleSet {
		t.Fatalf("readiness = %#v", readiness)
	}
	if !hasCharterReviewBlocker(
		readiness.Blockers,
		"COVERAGE_LEDGER_MISSING",
	) {
		t.Fatalf("blockers = %#v", readiness.Blockers)
	}
}

func TestCharterRuleReadinessRejectsSupersededRevision(t *testing.T) {
	readiness := evaluateCharterRuleReadiness(charterRuleReadinessFacts{
		ContractVersion: "SOURCE_UNIT_COVERAGE_V1",
		RevisionID:      "00000000-0000-0000-0000-000000000001",
		CurrentRevision: false,
		ReviewStatus:    "IN_REVIEW",
		Units: []CharterRuleReviewSourceUnit{{
			UnitID:      "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
			Disposition: "NOT_RELEVANT",
			DecidedBy:   "reviewer",
		}},
		Coverage: &CharterRuleReviewCoverage{
			ExtractionContractVersion: "SOURCE_UNIT_COVERAGE_V1",
			TotalUnits:                1,
			DisposedUnits:             1,
			NotRelevantUnits:          1,
		},
	})

	if readiness.CanCompleteReview || readiness.CanApproveRuleSet {
		t.Fatalf("readiness = %#v", readiness)
	}
	if !hasCharterReviewBlocker(
		readiness.Blockers,
		"EVIDENCE_REVIEW_STALE",
	) {
		t.Fatalf("blockers = %#v", readiness.Blockers)
	}
}

func TestCharterRuleReadinessRejectsCoverageSourceSnapshotMismatch(
	t *testing.T,
) {
	readiness := evaluateCharterRuleReadiness(charterRuleReadinessFacts{
		ContractVersion:      "SOURCE_UNIT_COVERAGE_V1",
		RevisionID:           "00000000-0000-0000-0000-000000000001",
		CurrentRevision:      true,
		ReviewStatus:         "IN_REVIEW",
		SourceSnapshotSHA256: strings.Repeat("a", 64),
		Units: []CharterRuleReviewSourceUnit{{
			UnitID:      "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
			Disposition: "NOT_RELEVANT",
			DecidedBy:   "reviewer",
		}},
		Coverage: &CharterRuleReviewCoverage{
			ExtractionContractVersion: "SOURCE_UNIT_COVERAGE_V1",
			SourceSnapshotSHA256:      strings.Repeat("b", 64),
			TotalUnits:                1,
			DisposedUnits:             1,
			NotRelevantUnits:          1,
		},
	})

	if readiness.CanCompleteReview || readiness.CanApproveRuleSet {
		t.Fatalf("readiness = %#v", readiness)
	}
	if !hasCharterReviewBlocker(
		readiness.Blockers,
		"RULE_SET_SOURCE_SNAPSHOT_MISMATCH",
	) {
		t.Fatalf("blockers = %#v", readiness.Blockers)
	}
}

func TestCharterRuleReadinessAllowsCompleteApprovedCoverage(t *testing.T) {
	readiness := evaluateCharterRuleReadiness(charterRuleReadinessFacts{
		ContractVersion:      "SOURCE_UNIT_COVERAGE_V1",
		RevisionID:           "00000000-0000-0000-0000-000000000001",
		CurrentRevision:      true,
		ReviewStatus:         "COMPLETED",
		SourceSnapshotSHA256: strings.Repeat("a", 64),
		EvidenceSetSHA256:    strings.Repeat("d", 64),
		SelectedProvinces:    []string{"湖南"},
		AvailableProvinces:   []string{"湖南"},
		ApprovalRequested:    true,
		ReviewAttestation: &charterReviewAttestation{
			AttestationID:        "review-attestation-1",
			RevisionID:           "00000000-0000-0000-0000-000000000001",
			SourceSnapshotSHA256: strings.Repeat("a", 64),
			UnitSnapshotSHA256:   strings.Repeat("b", 64),
			CoverageLedgerSHA256: strings.Repeat("c", 64),
			EvidenceSetSHA256:    strings.Repeat("d", 64),
			ReviewSnapshotSHA256: "9bd09a049b6442be852c59cc5ef572c4d64b25fc08d1682af67a24ba811fce1f",
		},
		Units: []CharterRuleReviewSourceUnit{{
			UnitID:      "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
			HardCue:     true,
			Disposition: "RULE",
			DecidedBy:   "rule-extraction-worker",
		}},
		Coverage: &CharterRuleReviewCoverage{
			ExtractionContractVersion: "SOURCE_UNIT_COVERAGE_V1",
			SourceSnapshotSHA256:      strings.Repeat("a", 64),
			UnitSnapshotSHA256:        strings.Repeat("b", 64),
			LedgerSHA256:              strings.Repeat("c", 64),
			TotalUnits:                1,
			HardCueUnits:              1,
			DisposedUnits:             1,
			RuleUnits:                 1,
		},
		Candidates: []CharterRuleReviewCandidate{{
			CandidateID:          "candidate-1",
			ClauseClassification: "HARD_REQUIREMENT",
			CompileStatus:        "VALID",
			RuleTemplateID:       "rule_template_aaaaaaaaaaaaaaaaaaaaaaaa",
			ScopeCompilation: []byte(
				`{"scope_basis":"NAMED_MAJORS","compiled_scope_status":"COMPILED","dependency_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","plan_snapshot_sha256":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"}`,
			),
			SemanticRepresentative: true,
		}},
	})

	if !readiness.CanCompleteReview || !readiness.CanApproveRuleSet {
		t.Fatalf("readiness = %#v", readiness)
	}
	if len(readiness.Blockers) != 0 {
		t.Fatalf("blockers = %#v", readiness.Blockers)
	}
}
