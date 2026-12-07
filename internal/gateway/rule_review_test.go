package gateway

import (
	"strings"
	"testing"
)

func TestBuildRuleReviewPlanGroupsHardRulesAndSamplesInformationalClauses(t *testing.T) {
	plan, err := buildRuleReviewPlan(RuleReviewPlanInput{
		BatchID:              "batch-1",
		ReleaseID:            "release-1",
		SourceSnapshotSHA256: "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
		ReviewPolicyVersion:  "auto-review-v1",
		Candidates: []AdminCandidate{
			ruleReviewCandidate(
				"candidate-1",
				"HARD_REQUIREMENT",
				`{"rule_key":"color-blind","rule_type":"PHYSICAL_RESTRICTION","scope":{"province":"湖南","application_year":2025},"required_profile_fields":["physical_exam.color_vision"],"expression":{"any":true},"reason_code":"COLOR_BLIND"}`,
			),
			ruleReviewCandidate(
				"candidate-2",
				"HARD_REQUIREMENT",
				`{"rule_key":"color-blind","rule_type":"PHYSICAL_RESTRICTION","scope":{"province":"湖南","application_year":2025},"required_profile_fields":["physical_exam.color_vision"],"expression":{"any":true},"reason_code":"COLOR_BLIND"}`,
			),
			ruleReviewCandidate(
				"candidate-3",
				"ADVISORY",
				"",
			),
		},
	})
	if err != nil {
		t.Fatal(err)
	}
	if plan.InformationalCount != 1 {
		t.Fatalf("informational = %d, want 1", plan.InformationalCount)
	}
	if len(plan.Tasks) != 2 {
		t.Fatalf("tasks = %d, want exception group + informational sample", len(plan.Tasks))
	}
	exception := plan.Tasks[0]
	if exception.Lane != "EXCEPTION" {
		t.Fatalf("exception lane = %q", exception.Lane)
	}
	if len(exception.Members) != 2 {
		t.Fatalf("exception members = %d, want 2", len(exception.Members))
	}
	sample := plan.Tasks[1]
	if sample.Lane != "SAMPLE" || len(sample.Members) != 1 {
		t.Fatalf("sample task = %#v", sample)
	}
	if plan.PlanSHA256 == "" || plan.PlanID == "" {
		t.Fatalf("plan identity missing: %#v", plan)
	}
}

func TestBuildRuleReviewPlanUsesStableSemanticRepresentativeIdentity(t *testing.T) {
	representative := ruleReviewCandidate(
		"candidate-random-a",
		"HARD_REQUIREMENT",
		`{"rule_key":"english-only","rule_type":"OTHER_HARD","scope":{"province":"湖南","application_year":2025,"category":"历史类","batch":"本科批","university_id":1001,"major_code":"11"},"required_profile_fields":["foreign_language"],"expression":{"op":"NEQ","field":"foreign_language","value":"英语"},"reason_code":"ENGLISH_ONLY"}`,
	)
	representative.SemanticRuleID = "rsr_aaaaaaaaaaaaaaaaaaaaaaaa"
	representative.SemanticIdentitySHA256 = strings.Repeat("d", 64)
	representative.SemanticRepresentativeID = representative.CandidateID
	representative.SemanticMemberIDs = []string{
		representative.CandidateID,
		"candidate-random-b",
	}
	representative.MergedCandidateCount = 2
	representative.MergedEvidenceCount = 3
	representative.SourcePriority = 1
	nonRepresentative := representative
	nonRepresentative.CandidateID = "candidate-random-b"
	nonRepresentative.SemanticRepresentativeID = representative.CandidateID

	input := RuleReviewPlanInput{
		BatchID:              "batch-1",
		ReleaseID:            "release-1",
		SourceSnapshotSHA256: strings.Repeat("a", 64),
		ReviewPolicyVersion:  "auto-review-disabled-v1",
	}
	input.Candidates = []AdminCandidate{representative, nonRepresentative}
	first, err := buildRuleReviewPlan(input)
	if err != nil {
		t.Fatal(err)
	}
	input.Candidates = []AdminCandidate{nonRepresentative, representative}
	second, err := buildRuleReviewPlan(input)
	if err != nil {
		t.Fatal(err)
	}

	if first.PlanSHA256 != second.PlanSHA256 {
		t.Fatalf(
			"semantic plan identity changed with member order: %s != %s",
			first.PlanSHA256,
			second.PlanSHA256,
		)
	}
	if first.CandidateCount != 1 {
		t.Fatalf("candidate count = %d, want 1", first.CandidateCount)
	}
}

func TestBuildRuleReviewPlanGroupsSameRulePatternAcrossSchoolScopes(t *testing.T) {
	first := ruleReviewCandidate(
		"candidate-1",
		"HARD_REQUIREMENT",
		`{"rule_key":"english-only","rule_type":"OTHER_HARD","scope":{"province":"湖南","application_year":2025,"category":"历史类","batch":"本科批","university_id":1001,"major_code":"050201"},"required_profile_fields":["foreign_language"],"expression":{"op":"NEQ","field":"foreign_language","value":"ENGLISH"},"reason_code":"ENGLISH_ONLY"}`,
	)
	second := ruleReviewCandidate(
		"candidate-2",
		"HARD_REQUIREMENT",
		`{"rule_key":"english-only","rule_type":"OTHER_HARD","scope":{"province":"湖南","application_year":2025,"category":"历史类","batch":"本科批","university_id":1002,"major_code":"050201"},"required_profile_fields":["foreign_language"],"expression":{"op":"NEQ","field":"foreign_language","value":"ENGLISH"},"reason_code":"ENGLISH_ONLY"}`,
	)
	plan, err := buildRuleReviewPlan(RuleReviewPlanInput{
		BatchID:              "batch-1",
		ReleaseID:            "release-1",
		SourceSnapshotSHA256: "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
		ReviewPolicyVersion:  "auto-review-disabled-v1",
		Candidates:           []AdminCandidate{first, second},
	})
	if err != nil {
		t.Fatal(err)
	}
	if len(plan.Tasks) != 1 {
		t.Fatalf("tasks = %#v", plan.Tasks)
	}
	if plan.Tasks[0].Lane != ruleReviewLaneException ||
		len(plan.Tasks[0].Members) != 2 {
		t.Fatalf("task = %#v", plan.Tasks[0])
	}
}

func TestBuildRuleReviewPlanUsesTemplateAsReviewUnit(t *testing.T) {
	first := ruleReviewCandidate(
		"candidate-1",
		"HARD_REQUIREMENT",
		`{"rule_key":"color-weak","rule_type":"PHYSICAL_RESTRICTION","scope":{"province":"湖南","application_year":2025,"category":"物理类","batch":"本科批","university_id":1001,"major_codes":["16","18"]},"required_profile_fields":["physical_exam.color_vision"],"expression":{"op":"EQ","field":"physical_exam.color_vision","value":"COLOR_WEAK"},"reason_code":"COLOR_WEAK_RESTRICTED_MAJOR"}`,
	)
	first.RuleTemplateID = "rule_template_aaaaaaaaaaaaaaaaaaaaaaaa"
	second := first
	second.CandidateID = "candidate-2"
	second.NormalizedRuleJSON = strings.Replace(
		first.NormalizedRuleJSON,
		`"category":"物理类"`,
		`"category":"历史类"`,
		1,
	)
	otherTemplate := first
	otherTemplate.CandidateID = "candidate-3"
	otherTemplate.RuleTemplateID = "rule_template_bbbbbbbbbbbbbbbbbbbbbbbb"

	plan, err := buildRuleReviewPlan(RuleReviewPlanInput{
		BatchID:              "batch-1",
		ReleaseID:            "release-1",
		SourceSnapshotSHA256: "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
		ReviewPolicyVersion:  "auto-review-disabled-v1",
		Candidates:           []AdminCandidate{first, second, otherTemplate},
	})
	if err != nil {
		t.Fatal(err)
	}
	if len(plan.Tasks) != 2 {
		t.Fatalf("tasks = %#v", plan.Tasks)
	}
	membersByTemplate := map[string]int{}
	for _, task := range plan.Tasks {
		if len(task.Members) == 0 {
			continue
		}
		membersByTemplate[task.Members[0].RuleTemplateID] = len(task.Members)
	}
	if membersByTemplate["rule_template_aaaaaaaaaaaaaaaaaaaaaaaa"] != 2 ||
		membersByTemplate["rule_template_bbbbbbbbbbbbbbbbbbbbbbbb"] != 1 {
		t.Fatalf("template groups = %#v", membersByTemplate)
	}
}

func TestBuildRuleReviewPlanCountsLowRiskCandidatesInShadowMode(t *testing.T) {
	eligible := ruleReviewCandidate(
		"candidate-eligible",
		"HARD_REQUIREMENT",
		`{"rule_key":"subject-physics","rule_type":"SUBJECT_REQUIREMENT","scope":{"province":"湖南","application_year":2025,"category":"物理类","batch":"本科批","university_id":1001,"major_group":"01"},"required_profile_fields":["subjects"],"expression":{"op":"SUBJECT_MATCH","subject_req":{"required":["物理"]}},"reason_code":"SUBJECT_REQUIRED"}`,
	)
	highRisk := ruleReviewCandidate(
		"candidate-high-risk",
		"HARD_REQUIREMENT",
		`{"rule_key":"color-blind","rule_type":"PHYSICAL_RESTRICTION","scope":{"province":"湖南","application_year":2025,"category":"物理类","batch":"本科批","university_id":1001,"major_group":"01"},"required_profile_fields":["physical_exam.color_vision"],"expression":{"op":"EQ","field":"physical_exam.color_vision","value":"COLOR_BLIND"},"reason_code":"COLOR_BLIND"}`,
	)
	manual := eligible
	manual.CandidateID = "candidate-manual"
	manual.RequiresManualReview = true

	plan, err := buildRuleReviewPlan(RuleReviewPlanInput{
		BatchID:              "batch-1",
		ReleaseID:            "release-1",
		SourceSnapshotSHA256: "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
		ReviewPolicyVersion:  "auto-review-shadow-v1",
		Candidates:           []AdminCandidate{eligible, highRisk, manual},
	})
	if err != nil {
		t.Fatal(err)
	}
	if !plan.AutoReviewShadowEnabled ||
		plan.AutoEligibleCount != 1 ||
		plan.AutoCount != 0 {
		t.Fatalf(
			"shadow = enabled %v eligible %d auto %d",
			plan.AutoReviewShadowEnabled,
			plan.AutoEligibleCount,
			plan.AutoCount,
		)
	}
}

func TestBuildRuleReviewPlanGroupsLowRiskSubjectRulesByPatternFamily(t *testing.T) {
	first := ruleReviewCandidate(
		"candidate-1",
		"HARD_REQUIREMENT",
		`{"rule_key":"subject-requirement-a","rule_type":"SUBJECT_REQUIREMENT","scope":{"province":"湖南","application_year":2025,"category":"物理类","batch":"本科批","university_id":1001,"major_group":"01"},"required_profile_fields":["subjects"],"expression":{"op":"SUBJECT_MATCH","subject_req":{"required":["物理"]}},"reason_code":"SUBJECT_REQUIRED"}`,
	)
	second := ruleReviewCandidate(
		"candidate-2",
		"HARD_REQUIREMENT",
		`{"rule_key":"subject-requirement-b","rule_type":"SUBJECT_REQUIREMENT","scope":{"province":"湖南","application_year":2025,"category":"物理类","batch":"本科批","university_id":1002,"major_group":"01"},"required_profile_fields":["subjects"],"expression":{"op":"SUBJECT_MATCH","subject_req":{"required":["物理"]}},"reason_code":"SUBJECT_REQUIRED"}`,
	)
	physicalA := ruleReviewCandidate(
		"candidate-3",
		"HARD_REQUIREMENT",
		`{"rule_key":"physical-a","rule_type":"PHYSICAL_RESTRICTION","scope":{"province":"湖南","application_year":2025,"category":"物理类","batch":"本科批","university_id":1003,"major_group":"01"},"required_profile_fields":["physical_exam.color_vision"],"expression":{"op":"EQ","field":"physical_exam.color_vision","value":"COLOR_BLIND"},"reason_code":"COLOR_BLIND"}`,
	)
	physicalA.RuleTemplateID = "rule_template_cccccccccccccccccccccccc"
	physicalB := physicalA
	physicalB.CandidateID = "candidate-4"
	physicalB.NormalizedRuleJSON = strings.Replace(
		physicalA.NormalizedRuleJSON,
		"physical-a",
		"physical-b",
		1,
	)
	physicalB.RuleTemplateID = "rule_template_dddddddddddddddddddddddd"

	plan, err := buildRuleReviewPlan(RuleReviewPlanInput{
		BatchID:              "batch-1",
		ReleaseID:            "release-1",
		SourceSnapshotSHA256: "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
		ReviewPolicyVersion:  "auto-review-disabled-v1",
		Candidates:           []AdminCandidate{first, second, physicalA, physicalB},
	})
	if err != nil {
		t.Fatal(err)
	}
	if len(plan.Tasks) != 3 || plan.PatternFamilyCount != 2 {
		t.Fatalf(
			"tasks = %#v family_count=%d",
			plan.Tasks,
			plan.PatternFamilyCount,
		)
	}
	var familyTask *RuleReviewTask
	for index := range plan.Tasks {
		if len(plan.Tasks[index].Members) == 2 {
			familyTask = &plan.Tasks[index]
			break
		}
	}
	if familyTask == nil ||
		!strings.HasPrefix(familyTask.PatternFamilyID, "pattern_") {
		t.Fatalf("subject family task = %#v", plan.Tasks)
	}
}

func TestBuildRuleReviewPlanPrefersTemplateOverPatternFamilyForSubjectRules(t *testing.T) {
	first := ruleReviewCandidate(
		"candidate-1",
		"HARD_REQUIREMENT",
		`{"rule_key":"subject-requirement-a","rule_type":"SUBJECT_REQUIREMENT","scope":{"province":"湖南","application_year":2025,"category":"物理类","batch":"本科批","university_id":1001,"major_group":"01"},"required_profile_fields":["subjects"],"expression":{"op":"SUBJECT_MATCH","subject_req":{"required":["物理"]}},"reason_code":"SUBJECT_REQUIRED"}`,
	)
	first.RuleTemplateID = "rule_template_aaaaaaaaaaaaaaaaaaaaaaaa"
	second := ruleReviewCandidate(
		"candidate-2",
		"HARD_REQUIREMENT",
		`{"rule_key":"subject-requirement-b","rule_type":"SUBJECT_REQUIREMENT","scope":{"province":"湖北","application_year":2025,"category":"物理类","batch":"本科批","university_id":1002,"major_group":"01"},"required_profile_fields":["subjects"],"expression":{"op":"SUBJECT_MATCH","subject_req":{"required":["物理"]}},"reason_code":"SUBJECT_REQUIRED"}`,
	)
	second.RuleTemplateID = "rule_template_bbbbbbbbbbbbbbbbbbbbbbbb"

	plan, err := buildRuleReviewPlan(RuleReviewPlanInput{
		BatchID:              "batch-1",
		ReleaseID:            "release-1",
		SourceSnapshotSHA256: "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
		ReviewPolicyVersion:  "auto-review-disabled-v1",
		Candidates:           []AdminCandidate{first, second},
	})
	if err != nil {
		t.Fatal(err)
	}
	if len(plan.Tasks) != 2 {
		t.Fatalf("tasks = %#v, want one task per template", plan.Tasks)
	}
	if plan.Tasks[0].TaskKey == plan.Tasks[1].TaskKey {
		t.Fatalf("subject templates were merged by pattern family: %#v", plan.Tasks)
	}
}

func TestBuildRuleReviewPlanCountsDistinctBindingExceptionClusters(t *testing.T) {
	first := ruleReviewCandidate(
		"candidate-1",
		"HARD_REQUIREMENT",
		`{"rule_key":"color-a","rule_type":"PHYSICAL_RESTRICTION","scope":{"province":"湖南","application_year":2025,"category":"物理类","batch":"本科批","university_id":1001},"required_profile_fields":["physical_exam.color_vision"],"expression":{"op":"EQ","field":"physical_exam.color_vision","value":"COLOR_BLIND"},"reason_code":"COLOR_BLIND"}`,
	)
	first.MappingSummaryJSON = `{"exception_clusters":[{"cluster_id":"binding_exception_aaaaaaaaaaaaaaaaaaaaaaaa"}]}`
	second := first
	second.CandidateID = "candidate-2"
	third := first
	third.CandidateID = "candidate-3"
	third.MappingSummaryJSON = `{"exception_clusters":[{"cluster_id":"binding_exception_bbbbbbbbbbbbbbbbbbbbbbbb"}]}`

	plan, err := buildRuleReviewPlan(RuleReviewPlanInput{
		BatchID:              "batch-1",
		ReleaseID:            "release-1",
		SourceSnapshotSHA256: "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
		ReviewPolicyVersion:  "auto-review-disabled-v1",
		Candidates:           []AdminCandidate{first, second, third},
	})
	if err != nil {
		t.Fatal(err)
	}
	if plan.BindingExceptionClusterCount != 2 {
		t.Fatalf(
			"binding exception cluster count = %d",
			plan.BindingExceptionClusterCount,
		)
	}
}

func TestBuildRuleReviewPlanCreatesAuditTaskWithoutCountingAsRuleException(t *testing.T) {
	auditCandidate := ruleReviewCandidate("candidate-audit", "UNSUPPORTED", "")
	auditCandidate.RequiresManualReview = true
	auditCandidate.CompileStatus = "NEEDS_REVIEW"
	auditCandidate.CompileReason = "OMISSION_AUDIT_WRONG_FIELD: 颜色识别不能映射为色盲"
	auditCandidate.ChunkID = "chunk-1"
	plan, err := buildRuleReviewPlan(RuleReviewPlanInput{
		BatchID:              "batch-1",
		ReleaseID:            "release-1",
		SourceSnapshotSHA256: "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
		ReviewPolicyVersion:  "auto-review-disabled-v1",
		Candidates: []AdminCandidate{
			auditCandidate,
			ruleReviewCandidate("candidate-info", "NOT_RELEVANT", ""),
		},
	})
	if err != nil {
		t.Fatal(err)
	}
	if plan.ExceptionCount != 0 ||
		plan.AuditFindingCount != 1 ||
		plan.InformationalCount != 1 {
		t.Fatalf(
			"counts = exception %d audit %d informational %d",
			plan.ExceptionCount,
			plan.AuditFindingCount,
			plan.InformationalCount,
		)
	}
	if len(plan.Tasks) != 2 {
		t.Fatalf("tasks = %#v", plan.Tasks)
	}
	auditTask := plan.Tasks[0]
	if auditTask.Lane != ruleReviewLaneAudit ||
		auditTask.RiskReason != auditRiskRuleReview ||
		len(auditTask.Members) != 1 ||
		auditTask.Members[0].CandidateID != "candidate-audit" {
		t.Fatalf("audit task = %#v", auditTask)
	}
}

func TestBuildRuleReviewPlanGroupsAuditEvidenceAndRoutesOwners(t *testing.T) {
	first := ruleReviewCandidate("candidate-audit-1", "UNSUPPORTED", "")
	first.RequiresManualReview = true
	first.ChunkID = "chunk-1"
	first.AuditFindingKind = "MISSING_REQUIREMENT"
	first.AuditFindingQuote = "定向西藏就业考生须提交书面申请。"

	second := first
	second.CandidateID = "candidate-audit-2"
	second.AuditFindingIndex = 1

	dataIssue := ruleReviewCandidate("candidate-audit-3", "UNSUPPORTED", "")
	dataIssue.RequiresManualReview = true
	dataIssue.ChunkID = "chunk-1"
	dataIssue.AuditFindingIndex = 2
	dataIssue.AuditFindingKind = "UNSUPPORTED_FACT"
	dataIssue.AuditFindingQuote = "考生须如实报告镜片度数。"

	plan, err := buildRuleReviewPlan(RuleReviewPlanInput{
		BatchID:              "batch-1",
		ReleaseID:            "release-1",
		SourceSnapshotSHA256: "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
		ReviewPolicyVersion:  "auto-review-disabled-v1",
		Candidates:           []AdminCandidate{first, second, dataIssue},
	})
	if err != nil {
		t.Fatal(err)
	}
	if plan.AuditFindingCount != 3 || len(plan.Tasks) != 2 {
		t.Fatalf("plan counts = findings %d tasks %#v", plan.AuditFindingCount, plan.Tasks)
	}
	tasksByReason := map[string]RuleReviewTask{}
	for _, task := range plan.Tasks {
		tasksByReason[task.RiskReason] = task
	}
	if tasksByReason[auditRiskRuleReview].RiskReason == "" ||
		len(tasksByReason[auditRiskRuleReview].Members) != 2 {
		t.Fatalf("reviewer audit task = %#v", tasksByReason[auditRiskRuleReview])
	}
	if tasksByReason[auditRiskDataGovernance].RiskReason == "" ||
		len(tasksByReason[auditRiskDataGovernance].Members) != 1 {
		t.Fatalf("data governance task = %#v", tasksByReason[auditRiskDataGovernance])
	}
}

func TestRuleReviewPlanFingerprintIncludesManualReviewDisposition(t *testing.T) {
	input := RuleReviewPlanInput{
		BatchID:              "batch-1",
		ReleaseID:            "release-1",
		SourceSnapshotSHA256: "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
		ReviewPolicyVersion:  "auto-review-disabled-v1",
		Candidates: []AdminCandidate{
			ruleReviewCandidate("candidate-audit", "UNSUPPORTED", ""),
		},
	}
	before, err := buildRuleReviewPlan(input)
	if err != nil {
		t.Fatal(err)
	}
	input.Candidates[0].RequiresManualReview = true
	after, err := buildRuleReviewPlan(input)
	if err != nil {
		t.Fatal(err)
	}
	if before.PlanSHA256 == after.PlanSHA256 {
		t.Fatal("manual review disposition must change the immutable plan identity")
	}
}

func TestRuleReviewPlanFingerprintExcludesAuditDisposition(t *testing.T) {
	auditCandidate := ruleReviewCandidate("candidate-audit", "UNSUPPORTED", "")
	auditCandidate.RequiresManualReview = true
	auditCandidate.AuditFindingIndex = 3
	input := RuleReviewPlanInput{
		BatchID:              "batch-1",
		ReleaseID:            "release-1",
		SourceSnapshotSHA256: "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
		ReviewPolicyVersion:  "auto-review-disabled-v1",
		Candidates:           []AdminCandidate{auditCandidate},
	}
	before, err := buildRuleReviewPlan(input)
	if err != nil {
		t.Fatal(err)
	}
	input.Candidates[0].AuditDisposition = "NO_RULE_REQUIRED"
	input.Candidates[0].AuditDispositionReason = "当前招生计划没有对应特殊类型"
	after, err := buildRuleReviewPlan(input)
	if err != nil {
		t.Fatal(err)
	}
	if before.PlanSHA256 != after.PlanSHA256 {
		t.Fatal("audit disposition is a review result, not a plan input")
	}
}

func TestEvaluateRuleReleaseRequiresCoverageSignoffAfterReview(t *testing.T) {
	readiness := evaluateRuleRelease(RuleReviewPlan{
		Status: "IN_REVIEW",
		Tasks: []RuleReviewTask{
			{
				Lane:     ruleReviewLaneException,
				RuleType: "PHYSICAL_RESTRICTION",
				Status:   "APPROVED",
			},
			{
				Lane:   ruleReviewLaneSample,
				Status: "APPROVED",
			},
		},
	}, nil)
	if readiness.Ready {
		t.Fatal("ready = true, want false without coverage signoff")
	}
	if len(readiness.BlockingReasons) != 1 ||
		readiness.BlockingReasons[0] != "COVERAGE_NOT_ATTESTED" {
		t.Fatalf("blocking reasons = %#v", readiness.BlockingReasons)
	}
}

func TestEvaluateRuleReleaseBlocksIncompleteOmissionAudit(t *testing.T) {
	readiness := evaluateRuleRelease(RuleReviewPlan{
		Status:              "IN_REVIEW",
		OmissionAuditStatus: "INCOMPLETE",
	}, nil)
	if readiness.Ready {
		t.Fatal("ready = true, want false with incomplete omission audit")
	}
	if !containsString(readiness.BlockingReasons, "OMISSION_AUDIT_INCOMPLETE") {
		t.Fatalf("blocking reasons = %#v", readiness.BlockingReasons)
	}
}

func TestRuleOmissionAuditStatusTreatsResolvedFindingsAsComplete(t *testing.T) {
	tests := []struct {
		name                string
		totalAudits         int
		unresolvedFindings  int
		unknownWithoutFinds int
		want                string
	}{
		{name: "missing", want: "MISSING"},
		{
			name:               "unresolved",
			totalAudits:        1,
			unresolvedFindings: 2,
			want:               "INCOMPLETE",
		},
		{
			name:                "unknown without findings",
			totalAudits:         1,
			unknownWithoutFinds: 1,
			want:                "UNKNOWN",
		},
		{
			name:        "all findings resolved",
			totalAudits: 1,
			want:        "COMPLETE",
		},
	}
	for _, test := range tests {
		t.Run(test.name, func(t *testing.T) {
			got := ruleOmissionAuditStatus(
				test.totalAudits,
				test.unresolvedFindings,
				test.unknownWithoutFinds,
			)
			if got != test.want {
				t.Fatalf("status = %q, want %q", got, test.want)
			}
		})
	}
}

func TestRuleAuditDispositionRequiresEvidenceForEachOutcome(t *testing.T) {
	tests := []struct {
		name        string
		disposition RuleAuditDisposition
		wantError   bool
	}{
		{
			name: "no rule required",
			disposition: RuleAuditDisposition{
				CandidateID: "candidate-audit",
				Disposition: "NO_RULE_REQUIRED",
				Reason:      "当前招生计划没有该特殊类型",
			},
		},
		{
			name: "covered by rule",
			disposition: RuleAuditDisposition{
				CandidateID:        "candidate-audit",
				Disposition:        "COVERED_BY_RULE",
				Reason:             "已有语种规则覆盖",
				CoveredCandidateID: "candidate-rule",
			},
		},
		{
			name: "covered without rule",
			disposition: RuleAuditDisposition{
				CandidateID: "candidate-audit",
				Disposition: "COVERED_BY_RULE",
				Reason:      "理由",
			},
			wantError: true,
		},
		{
			name: "unknown outcome",
			disposition: RuleAuditDisposition{
				CandidateID: "candidate-audit",
				Disposition: "IGNORED",
				Reason:      "理由",
			},
			wantError: true,
		},
	}
	for _, test := range tests {
		t.Run(test.name, func(t *testing.T) {
			err := validateRuleAuditDisposition(test.disposition)
			if (err != nil) != test.wantError {
				t.Fatalf("error = %v, wantError %v", err, test.wantError)
			}
		})
	}
}

func TestRuleAuditDispositionIsRestrictedToFindingOwner(t *testing.T) {
	tests := []struct {
		name        string
		owner       string
		disposition string
		wantError   bool
	}{
		{
			name:        "reviewer closes missing requirement",
			owner:       auditFindingOwnerRuleReviewer,
			disposition: "NO_RULE_REQUIRED",
		},
		{
			name:        "reviewer cannot close data issue",
			owner:       auditFindingOwnerDataGovernance,
			disposition: "NO_RULE_REQUIRED",
			wantError:   true,
		},
		{
			name:        "data owner confirms remediation",
			owner:       auditFindingOwnerDataGovernance,
			disposition: "DATA_HANDLED",
		},
		{
			name:        "data owner cannot create reviewer conclusion",
			owner:       auditFindingOwnerRuleReviewer,
			disposition: "DATA_HANDLED",
			wantError:   true,
		},
	}
	for _, test := range tests {
		t.Run(test.name, func(t *testing.T) {
			err := validateRuleAuditDispositionForOwner(
				test.owner,
				test.disposition,
			)
			if (err != nil) != test.wantError {
				t.Fatalf("error = %v, wantError %v", err, test.wantError)
			}
		})
	}
}

func TestScopeSignoffNeededForRuleApproval(t *testing.T) {
	const dependency = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
	tests := []struct {
		name               string
		machineStatus      string
		existingConclusion string
		existingDependency string
		wantNeeded         bool
		wantError          bool
	}{
		{
			name:          "passed scope is signed with rule approval",
			machineStatus: ruleScopeStatusPassed,
			wantNeeded:    true,
		},
		{
			name:               "existing verified scope is not duplicated",
			machineStatus:      ruleScopeStatusPassed,
			existingConclusion: "VERIFIED",
			existingDependency: dependency,
		},
		{
			name:               "stale verified scope is rejected",
			machineStatus:      ruleScopeStatusPassed,
			existingConclusion: "VERIFIED",
			existingDependency: strings.Repeat("b", 64),
			wantError:          true,
		},
		{
			name:          "needs review scope remains independent",
			machineStatus: ruleScopeStatusNeedsReview,
			wantError:     true,
		},
		{
			name:               "rejected scope remains blocked",
			machineStatus:      ruleScopeStatusPassed,
			existingConclusion: "REJECTED",
			existingDependency: dependency,
			wantError:          true,
		},
	}
	for _, test := range tests {
		t.Run(test.name, func(t *testing.T) {
			needed, err := scopeSignoffNeededForRuleApproval(
				test.machineStatus,
				test.existingConclusion,
				test.existingDependency,
				dependency,
			)
			if (err != nil) != test.wantError {
				t.Fatalf("error = %v, wantError %v", err, test.wantError)
			}
			if needed != test.wantNeeded {
				t.Fatalf("needed = %v, want %v", needed, test.wantNeeded)
			}
		})
	}
}

func TestValidateRuleCoverageSignoffsRequiresExplicitSchoolScope(t *testing.T) {
	plan := ruleCoverageValidationPlan()
	err := validateRuleCoverageSignoffs(plan, []RuleCoverageSignoff{{
		RuleType: "SUBJECT_REQUIREMENT",
		Scope:    `{"province":"湖南","application_year":2025,"batch":"本科批"}`,
		Notes:    "省级材料已核对",
	}})
	if err != ErrAdminConflict {
		t.Fatalf("error = %v, want ADMIN_CONFLICT", err)
	}
}

func TestValidateRuleCoverageSignoffsCoversEveryReviewedSchool(t *testing.T) {
	plan := ruleCoverageValidationPlan()
	signoff := RuleCoverageSignoff{
		RuleType: "SUBJECT_REQUIREMENT",
		Scope: `{
			"province":"湖南",
			"application_year":2025,
			"category":"物理类",
			"batch":"本科批",
			"university_id":2683
		}`,
		Notes: "安徽大学 2025 招生章程完整核对",
	}
	if err := validateRuleCoverageSignoffs(
		plan,
		[]RuleCoverageSignoff{signoff},
	); err != nil {
		t.Fatalf("valid school coverage rejected: %v", err)
	}

	otherSchool := plan.Tasks[0].Members[0]
	otherSchool.CandidateID = "candidate-2"
	otherSchool.ScopeContext = &AdminRuleScopeContext{
		UniversityID:    2684,
		UniversityName:  "另一所大学",
		Province:        "湖南",
		ApplicationYear: 2025,
		Category:        "物理类",
		Batch:           "本科批",
	}
	plan.Tasks[0].Members = append(plan.Tasks[0].Members, otherSchool)
	if err := validateRuleCoverageSignoffs(
		plan,
		[]RuleCoverageSignoff{signoff},
	); err != ErrAdminConflict {
		t.Fatalf("one school coverage leaked to another school: %v", err)
	}
}

func TestBuildRuleReviewPlanGroupsParseablePendingRules(t *testing.T) {
	candidate := ruleReviewCandidate(
		"candidate-1",
		"HARD_REQUIREMENT",
		`{"rule_key":"english-only","rule_type":"OTHER_HARD","scope":{"province":"湖南","application_year":2025},"required_profile_fields":["foreign_language"],"expression":{"any":true},"reason_code":"ENGLISH_ONLY"}`,
	)
	candidate.CompileStatus = "PENDING"
	second := candidate
	second.CandidateID = "candidate-2"
	second.SourceSHA256 = "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"
	plan, err := buildRuleReviewPlan(RuleReviewPlanInput{
		BatchID:              "batch-1",
		ReleaseID:            "release-1",
		SourceSnapshotSHA256: "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
		ReviewPolicyVersion:  "auto-review-disabled-v1",
		Candidates:           []AdminCandidate{candidate, second},
	})
	if err != nil {
		t.Fatal(err)
	}
	if len(plan.Tasks) != 1 {
		t.Fatalf("tasks = %#v", plan.Tasks)
	}
	if plan.Tasks[0].Lane != ruleReviewLaneException ||
		len(plan.Tasks[0].Members) != 2 ||
		plan.Tasks[0].RiskReason != "COMPILE_PENDING" {
		t.Fatalf("task = %#v", plan.Tasks[0])
	}
}

func ruleCoverageValidationPlan() RuleReviewPlan {
	candidate := ruleReviewCandidate(
		"candidate-1",
		"HARD_REQUIREMENT",
		`{
			"rule_key":"anhui-subject",
			"rule_type":"SUBJECT_REQUIREMENT",
			"scope":{
				"province":"湖南",
				"application_year":2025,
				"category":"物理类",
				"batch":"本科批",
				"university_id":2683,
				"major_group":"（206）"
			},
			"expression":{"any":true}
		}`,
	)
	candidate.ScopeContext = &AdminRuleScopeContext{
		UniversityID:    2683,
		UniversityName:  "安徽大学",
		Province:        "湖南",
		ApplicationYear: 2025,
		Category:        "物理类",
		Batch:           "本科批",
		MajorGroup:      "（206）",
	}
	return RuleReviewPlan{
		Tasks: []RuleReviewTask{{
			Lane:     ruleReviewLaneException,
			RuleType: "SUBJECT_REQUIREMENT",
			Status:   "APPROVED",
			Members:  []AdminCandidate{candidate},
		}},
	}
}

func ruleReviewCandidate(
	candidateID string,
	classification string,
	normalizedRule string,
) AdminCandidate {
	return AdminCandidate{
		CandidateID:          candidateID,
		ClauseClassification: classification,
		NormalizedRuleJSON:   normalizedRule,
		CompileStatus:        "VALID",
		ReviewStatus:         "PENDING",
		SourceSHA256:         "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
		AuditFindingIndex:    -1,
	}
}

func TestAutoReviewPolicyEnabled(t *testing.T) {
	if autoReviewPolicyEnabled("auto-review-disabled-v1") {
		t.Fatal("disabled review policy must report disabled")
	}
	if autoReviewPolicyEnabled("") {
		t.Fatal("empty review policy must report disabled")
	}
	if !autoReviewPolicyEnabled("auto-review-v2") {
		t.Fatal("enabled review policy must report enabled")
	}
}
