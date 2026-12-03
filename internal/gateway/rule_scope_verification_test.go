package gateway

import (
	"strings"
	"testing"
)

func TestBuildRuleScopeVerificationDefaultsToAllCurrentPlanMajors(t *testing.T) {
	candidate := scopeVerificationCandidate(
		`{"rule_key":"physical-check","rule_type":"SUBJECT_REQUIREMENT","scope":{"university_id":1,"application_year":2025,"province":"湖南","category":"物理类","batch":"本科批"},"required_profile_fields":[],"expression":{"op":"EXISTS","field":"openid"}}`,
	)
	candidate.ScopeContext.Majors = []AdminRuleScopeMajor{
		{MajorCode: "01", MajorName: "计算机科学与技术"},
		{MajorCode: "02", MajorName: "软件工程"},
	}
	plan := RuleReviewPlan{
		PlanID:     "review_aaaaaaaaaaaaaaaa",
		PlanSHA256: strings.Repeat("a", 64),
		ReleaseID:  "release-1",
		Tasks: []RuleReviewTask{{
			Lane:       ruleReviewLaneException,
			RiskReason: "MANUAL_REVIEW_REQUIRED",
			Members:    []AdminCandidate{candidate},
		}},
	}
	verifications, err := buildRuleScopeVerifications(plan)
	if err != nil {
		t.Fatal(err)
	}
	if len(verifications) != 1 {
		t.Fatalf("verifications = %d", len(verifications))
	}
	verification := verifications[0]
	if verification.ProfessionalObjectType != "ALL_CURRENT_PLAN_MAJORS" ||
		verification.MachineStatus != ruleScopeStatusPassed {
		t.Fatalf("verification = %#v", verification)
	}
	objectLayer := verification.Layers[2]
	if objectLayer.SourceType != "SEMANTIC_DEFAULT" ||
		objectLayer.Status != ruleScopeStatusPassed {
		t.Fatalf("object layer = %#v", objectLayer)
	}
}

func TestBuildRuleScopeVerificationMarksMissingSpecificMajorForReview(t *testing.T) {
	candidate := scopeVerificationCandidate(
		`{"rule_key":"english-min","rule_type":"SINGLE_SUBJECT_MIN","scope":{"university_id":1,"application_year":2025,"province":"湖南","category":"物理类","batch":"本科批","major_codes":["99"]},"required_profile_fields":["single_subject_scores.英语"],"expression":{"op":"GTE","field":"single_subject_scores.英语","value":120}}`,
	)
	candidate.ScopeContext.Majors = []AdminRuleScopeMajor{
		{MajorCode: "01", MajorName: "计算机科学与技术"},
	}
	plan := RuleReviewPlan{
		PlanID:     "review_bbbbbbbbbbbbbbbb",
		PlanSHA256: strings.Repeat("b", 64),
		ReleaseID:  "release-1",
		Tasks: []RuleReviewTask{{
			Lane:       ruleReviewLaneException,
			RiskReason: "MANUAL_REVIEW_REQUIRED",
			Members:    []AdminCandidate{candidate},
		}},
	}
	verifications, err := buildRuleScopeVerifications(plan)
	if err != nil {
		t.Fatal(err)
	}
	verification := verifications[0]
	if verification.ProfessionalObjectType != "SPECIFIC_MAJORS" ||
		verification.Layers[2].Status != ruleScopeStatusNeedsReview ||
		verification.MachineStatus != ruleScopeStatusNeedsReview {
		t.Fatalf("verification = %#v", verification)
	}
}

func TestBuildRuleScopeVerificationKeepsHighRiskRuleForHumanReview(t *testing.T) {
	candidate := scopeVerificationCandidate(
		`{"rule_key":"color-check","rule_type":"PHYSICAL_RESTRICTION","scope":{"university_id":1,"application_year":2025,"province":"湖南","category":"物理类","batch":"本科批","major_codes":["01"]},"required_profile_fields":["physical_exam.color_discrimination"],"expression":{"op":"EQ","field":"physical_exam.color_discrimination","value":"IMPAIRED"}}`,
	)
	candidate.ScopeContext.Majors = []AdminRuleScopeMajor{
		{MajorCode: "01", MajorName: "化学"},
	}
	plan := RuleReviewPlan{
		PlanID:     "review_cccccccccccccccc",
		PlanSHA256: strings.Repeat("c", 64),
		ReleaseID:  "release-1",
		Tasks: []RuleReviewTask{{
			Lane:       ruleReviewLaneException,
			RiskReason: "MANUAL_REVIEW_REQUIRED",
			Members:    []AdminCandidate{candidate},
		}},
	}
	verifications, err := buildRuleScopeVerifications(plan)
	if err != nil {
		t.Fatal(err)
	}
	verification := verifications[0]
	if verification.MachineStatus != ruleScopeStatusNeedsReview ||
		verification.BlockingReason != "高风险规则范围必须人工复核" {
		t.Fatalf("verification = %#v", verification)
	}
}

func TestBuildRuleScopeVerificationDoesNotBroadenProfessionalPronoun(t *testing.T) {
	candidate := scopeVerificationCandidate(
		`{"rule_key":"color-check","rule_type":"PHYSICAL_RESTRICTION","scope":{"university_id":1,"application_year":2025,"province":"湖南","category":"物理类","batch":"本科批"},"required_profile_fields":["physical_exam.color_discrimination"],"expression":{"op":"EQ","field":"physical_exam.color_discrimination","value":"IMPAIRED"}}`,
	)
	candidate.SourceText = "本专业不招收色盲考生。"
	candidate.ScopeContext.Majors = []AdminRuleScopeMajor{
		{MajorCode: "01", MajorName: "临床医学"},
	}
	plan := RuleReviewPlan{
		PlanID:     "review_dddddddddddddddd",
		PlanSHA256: strings.Repeat("d", 64),
		ReleaseID:  "release-1",
		Tasks: []RuleReviewTask{{
			Lane:       ruleReviewLaneException,
			RiskReason: "MANUAL_REVIEW_REQUIRED",
			Members:    []AdminCandidate{candidate},
		}},
	}
	verifications, err := buildRuleScopeVerifications(plan)
	if err != nil {
		t.Fatal(err)
	}
	verification := verifications[0]
	if verification.ProfessionalObjectType != "UNRESOLVED" ||
		verification.Layers[2].Status != ruleScopeStatusNeedsReview {
		t.Fatalf("verification = %#v", verification)
	}
}

func TestRuleReadinessRequiresScopeSignoff(t *testing.T) {
	verification := RuleScopeVerification{
		VerificationID: "scope_aaaaaaaaaaaaaaaa",
		MachineStatus:  ruleScopeStatusPassed,
	}
	plan := RuleReviewPlan{
		Tasks:              []RuleReviewTask{},
		ScopeVerifications: []RuleScopeVerification{verification},
	}
	readiness := evaluateRuleRelease(plan, []RuleCoverageSignoff{})
	if readiness.Ready ||
		!containsString(readiness.BlockingReasons, "SCOPE_VERIFICATION_PENDING") {
		t.Fatalf("readiness = %#v", readiness)
	}
	plan.ScopeVerifications[0].Signoff = &RuleScopeVerificationSignoff{
		Conclusion: "REJECTED",
	}
	readiness = evaluateRuleRelease(plan, []RuleCoverageSignoff{})
	if readiness.Ready ||
		!containsString(readiness.BlockingReasons, "SCOPE_VERIFICATION_REJECTED") {
		t.Fatalf("readiness = %#v", readiness)
	}
}

func scopeVerificationCandidate(ruleJSON string) AdminCandidate {
	return AdminCandidate{
		CandidateID:          "candidate-1",
		SourceText:           "考生须符合学校招生章程中的相应要求。",
		SourceSection:        "录取规则",
		SourceSHA256:         strings.Repeat("d", 64),
		NormalizedRuleJSON:   ruleJSON,
		ClauseClassification: "HARD_REQUIREMENT",
		CompileStatus:        "VALID",
		ScopeContext: &AdminRuleScopeContext{
			UniversityID:    1,
			UniversityName:  "测试大学",
			SchoolID:        "1001",
			Province:        "湖南",
			ApplicationYear: 2025,
			Category:        "物理类",
			Batch:           "本科批",
		},
	}
}
