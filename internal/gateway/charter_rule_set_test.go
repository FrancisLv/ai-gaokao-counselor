package gateway

import (
	"encoding/json"
	"errors"
	"slices"
	"strings"
	"testing"
)

func TestNormalizedRuleSetProvincesDeduplicatesAndSorts(t *testing.T) {
	got := normalizedRuleSetProvinces(
		[]string{" 湖南 ", "安徽", "湖南", ""},
	)
	if len(got) != 2 || got[0] != "安徽" || got[1] != "湖南" {
		t.Fatalf("provinces = %#v", got)
	}
}

func TestPublishedRuleSetCanBeReconfirmedForActivation(t *testing.T) {
	if !charterRuleSetViewConfirmationStatusAllowed("REVIEW_READY") ||
		!charterRuleSetViewConfirmationStatusAllowed("PUBLISHED") {
		t.Fatal("expected review-ready and published rule sets to allow confirmation")
	}
	for _, status := range []string{"PROJECTING", "FAILED", "STALE", ""} {
		if charterRuleSetViewConfirmationStatusAllowed(status) {
			t.Fatalf("unexpected confirmation allowance for %q", status)
		}
	}
}

func TestEligibilityAdvisoryApprovalHashIsContentSensitive(t *testing.T) {
	advisory := CharterEligibilityAdvisory{
		AdvisoryID:    "advisory-1",
		AdvisoryKey:   "advisory_aaaaaaaaaaaaaaaaaaaaaaaa",
		ConditionText: "色盲、色弱",
		Message:       "色盲、色弱考生请谨慎填报。",
		ScopeBasis:    "NAMED_MAJORS",
		MajorNames:    []string{"农学", "园艺"},
		ContentSHA256: strings.Repeat("a", 64),
		ReviewStatus:  "APPROVED",
	}
	first := charterEligibilityAdvisoriesHash(
		[]CharterEligibilityAdvisory{advisory},
		[]string{"湖南"},
	)
	advisory.MajorNames = []string{"农学"}
	second := charterEligibilityAdvisoriesHash(
		[]CharterEligibilityAdvisory{advisory},
		[]string{"湖南"},
	)
	if first == "" || first == second {
		t.Fatalf("hashes = %q, %q", first, second)
	}
}

func TestEligibilityAdvisoryCountExcludesRejectedRows(t *testing.T) {
	got := approvedCharterEligibilityAdvisoryCount(
		[]CharterEligibilityAdvisory{
			{ReviewStatus: "APPROVED"},
			{ReviewStatus: "REJECTED"},
			{ReviewStatus: "PENDING"},
		},
	)
	if got != 1 {
		t.Fatalf("approved advisory count = %d", got)
	}
}

func TestEligibilityAdvisoryApprovalHashIncludesPolicyReference(t *testing.T) {
	advisory := CharterEligibilityAdvisory{
		AdvisoryID:    "advisory-1",
		AdvisoryKey:   "advisory_aaaaaaaaaaaaaaaaaaaaaaaa",
		ReviewStatus:  "APPROVED",
		ContentSHA256: strings.Repeat("a", 64),
		PolicyReferences: []CharterEligibilityPolicyReference{{
			PolicyReferenceID: "reference-1",
			PolicyIdentityID:  "physical-exam",
			RevisionID:        "revision-1",
			ClauseID:          "clause-1",
			ClausePath:        "article-1",
			ReviewStatus:      "APPROVED",
			RevisionSHA256:    strings.Repeat("b", 64),
			ClauseSHA256:      strings.Repeat("c", 64),
		}},
	}
	first := charterEligibilityAdvisoriesHash(
		[]CharterEligibilityAdvisory{advisory},
		[]string{"湖南"},
	)
	advisory.PolicyReferences[0].ClauseSHA256 = strings.Repeat("d", 64)
	second := charterEligibilityAdvisoriesHash(
		[]CharterEligibilityAdvisory{advisory},
		[]string{"湖南"},
	)
	if first == second {
		t.Fatal("policy reference clause hash did not change advisory hash")
	}
}

func TestExecutionSnapshotIncludesEligibilityPolicyReference(t *testing.T) {
	ruleSet := CharterRuleSet{
		RuleSetID:         "rule-set-1",
		BatchID:           "batch-1",
		DocID:             "charter:revision-1",
		Revision:          1,
		RulesSHA256:       strings.Repeat("a", 64),
		SelectedProvinces: []string{"湖南"},
	}
	advisories := []charterExecutionAdvisoryIdentity{{
		charterEligibilityAdvisoryIdentity: charterEligibilityAdvisoryIdentity{
			AdvisoryID:    "advisory-1",
			AdvisoryKey:   "advisory_aaaaaaaaaaaaaaaaaaaaaaaa",
			ContentSHA256: strings.Repeat("b", 64),
			PolicyReferences: []charterEligibilityPolicyReferenceIdentity{{
				PolicyIdentityID: "physical-exam",
				RevisionID:       "revision-1",
				ClauseID:         "clause-1",
				ClausePath:       "article-1",
				RevisionSHA256:   strings.Repeat("c", 64),
				ClauseSHA256:     strings.Repeat("d", 64),
			}},
		},
	}}
	first, err := charterExecutionSnapshotIdentity(
		ruleSet,
		strings.Repeat("e", 64),
		json.RawMessage(`[]`),
		nil,
		nil,
		nil,
		advisories,
	)
	if err != nil {
		t.Fatal(err)
	}
	advisories[0].PolicyReferences[0].ClauseSHA256 =
		strings.Repeat("f", 64)
	second, err := charterExecutionSnapshotIdentity(
		ruleSet,
		strings.Repeat("e", 64),
		json.RawMessage(`[]`),
		nil,
		nil,
		nil,
		advisories,
	)
	if err != nil {
		t.Fatal(err)
	}
	if first.SnapshotSHA256 == second.SnapshotSHA256 {
		t.Fatal("execution snapshot ignored policy reference identity")
	}
}

func TestExecutionSnapshotReusesOnePolicyRevisionForDifferentClauses(
	t *testing.T,
) {
	ruleSet := CharterRuleSet{
		RuleSetID:         "rule-set-policy-reuse",
		BatchID:           "batch-policy-reuse",
		DocID:             "charter:revision-policy-reuse",
		Revision:          1,
		RulesSHA256:       strings.Repeat("a", 64),
		SelectedProvinces: []string{"湖南"},
	}
	policyReferences := []charterEligibilityPolicyReferenceIdentity{
		{
			PolicyIdentityID: "physical-exam",
			RevisionID:       "revision-2026-12-12",
			ClauseID:         "clause-article-1",
			ClausePath:       "article-1",
			RevisionSHA256:   strings.Repeat("b", 64),
			ClauseSHA256:     strings.Repeat("c", 64),
		},
		{
			PolicyIdentityID: "physical-exam",
			RevisionID:       "revision-2026-12-12",
			ClauseID:         "clause-article-3-item-5",
			ClausePath:       "article-3/item-5",
			RevisionSHA256:   strings.Repeat("b", 64),
			ClauseSHA256:     strings.Repeat("d", 64),
		},
	}
	advisories := []charterExecutionAdvisoryIdentity{
		{
			charterEligibilityAdvisoryIdentity: charterEligibilityAdvisoryIdentity{
				AdvisoryID:       "advisory-1",
				AdvisoryKey:      "advisory_aaaaaaaaaaaaaaaaaaaaaaaa",
				ContentSHA256:    strings.Repeat("e", 64),
				PolicyReferences: policyReferences[:1],
			},
		},
		{
			charterEligibilityAdvisoryIdentity: charterEligibilityAdvisoryIdentity{
				AdvisoryID:       "advisory-2",
				AdvisoryKey:      "advisory_bbbbbbbbbbbbbbbbbbbbbbbb",
				ContentSHA256:    strings.Repeat("f", 64),
				PolicyReferences: policyReferences[1:],
			},
		},
	}
	snapshot, err := charterExecutionSnapshotIdentity(
		ruleSet,
		strings.Repeat("1", 64),
		json.RawMessage(`[]`),
		nil,
		nil,
		nil,
		advisories,
	)
	if err != nil {
		t.Fatal(err)
	}
	var dependencies map[string]any
	if err := json.Unmarshal(snapshot.Dependencies, &dependencies); err != nil {
		t.Fatal(err)
	}
	items := dependencies["eligibility_advisories"].([]any)
	first := items[0].(map[string]any)["policy_references"].([]any)[0].(map[string]any)
	second := items[1].(map[string]any)["policy_references"].([]any)[0].(map[string]any)
	if first["revision_id"] != second["revision_id"] {
		t.Fatalf("policy revision was not reused: %#v / %#v", first, second)
	}
	if first["clause_path"] == second["clause_path"] {
		t.Fatalf("distinct clauses collapsed: %#v / %#v", first, second)
	}
}

func TestCharterRuleSetHashUsesSemanticIdentityNotCandidateUUID(t *testing.T) {
	first := charterRuleCandidate{
		CandidateID:            "candidate-random-a",
		SemanticRuleID:         "rsr_aaaaaaaaaaaaaaaaaaaaaaaa",
		SemanticIdentitySHA256: strings.Repeat("a", 64),
		NormalizedRule:         `{"rule_key":"first"}`,
	}
	second := charterRuleCandidate{
		CandidateID:            "candidate-random-b",
		SemanticRuleID:         "rsr_bbbbbbbbbbbbbbbbbbbbbbbb",
		SemanticIdentitySHA256: strings.Repeat("b", 64),
		NormalizedRule:         `{"rule_key":"second"}`,
	}

	firstHash := charterRuleSetHash(
		[]charterRuleCandidate{first, second},
		[]string{"湖南", "安徽"},
	)
	secondHash := charterRuleSetHash(
		[]charterRuleCandidate{
			{
				CandidateID:            "candidate-random-c",
				SemanticRuleID:         second.SemanticRuleID,
				SemanticIdentitySHA256: second.SemanticIdentitySHA256,
				NormalizedRule:         second.NormalizedRule,
			},
			{
				CandidateID:            "candidate-random-d",
				SemanticRuleID:         first.SemanticRuleID,
				SemanticIdentitySHA256: first.SemanticIdentitySHA256,
				NormalizedRule:         first.NormalizedRule,
			},
		},
		[]string{"安徽", "湖南"},
	)

	if firstHash != secondHash {
		t.Fatalf(
			"semantic rules hash changed with UUID/order: %s != %s",
			firstHash,
			secondHash,
		)
	}
}

func TestCharterRuleSetHashVersionsSemanticIdentityContract(t *testing.T) {
	base := charterRuleCandidate{
		CandidateID:            "candidate-a",
		SemanticRuleID:         "rsr_aaaaaaaaaaaaaaaaaaaaaaaa",
		SemanticIdentitySHA256: strings.Repeat("a", 64),
		NormalizedRule:         `{"rule_key":"same"}`,
	}
	versionOne := base
	versionOne.SemanticIdentityVersion = "semantic-rules-v1"
	versionTwo := base
	versionTwo.SemanticIdentityVersion = "semantic-rules-v2"

	firstHash := charterRuleSetHash(
		[]charterRuleCandidate{versionOne},
		[]string{"湖南"},
	)
	secondHash := charterRuleSetHash(
		[]charterRuleCandidate{versionTwo},
		[]string{"湖南"},
	)

	if firstHash == secondHash {
		t.Fatal(
			"semantic identity contract version did not affect rule set hash",
		)
	}
}

func TestExecutableRuleScopeUsesDeduplicatedSortedCodes(t *testing.T) {
	scope, err := executableRuleScope(charterExecutableBinding{
		UniversityID:    2578,
		ApplicationYear: 2025,
		Province:        "湖南",
		Category:        "物理类",
		Batch:           "本科批",
		MatchedOffers: []byte(
			`[{"major_code":"18"},{"major_code":"16"},{"major_code":"18"}]`,
		),
	})
	if err != nil {
		t.Fatal(err)
	}
	var decoded struct {
		MajorCodes []string `json:"major_codes"`
	}
	if err := json.Unmarshal(scope, &decoded); err != nil {
		t.Fatal(err)
	}
	if len(decoded.MajorCodes) != 2 ||
		decoded.MajorCodes[0] != "16" ||
		decoded.MajorCodes[1] != "18" {
		t.Fatalf("scope = %s", scope)
	}
}

func TestExecutableBindingsPreserveMajorGroup(t *testing.T) {
	bindings, err := expandCharterExecutableBindings(
		[]charterExecutableBinding{
			{
				TemplateID:      "rule_template_aaaaaaaaaaaaaaaaaaaaaaaa",
				UniversityID:    2578,
				ApplicationYear: 2025,
				Province:        "湖南",
				Category:        "物理类",
				Batch:           "本科批",
				MatchedOffers: []byte(
					`[` +
						`{"major_group":"（01）","major_code":"16","major_name":"农学"},` +
						`{"major_group":"（02）","major_code":"16","major_name":"智慧农业"}` +
						`]`,
				),
			},
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	if len(bindings) != 2 {
		t.Fatalf("bindings = %#v", bindings)
	}
	if deduped := dedupeCharterExecutableBindings(bindings); len(deduped) != 2 {
		t.Fatalf("deduped bindings = %#v", deduped)
	}
	for index, group := range []string{"（01）", "（02）"} {
		if bindings[index].MajorGroup != group {
			t.Fatalf("binding[%d] = %#v", index, bindings[index])
		}
		scope, err := executableRuleScope(bindings[index])
		if err != nil {
			t.Fatal(err)
		}
		var decoded struct {
			MajorGroup string   `json:"major_group"`
			MajorCodes []string `json:"major_codes"`
		}
		if err := json.Unmarshal(scope, &decoded); err != nil {
			t.Fatal(err)
		}
		if decoded.MajorGroup != group ||
			len(decoded.MajorCodes) != 1 ||
			decoded.MajorCodes[0] != "16" {
			t.Fatalf("scope = %s", scope)
		}
	}
}

func TestNotApplicableProjectionDoesNotBlockPublish(t *testing.T) {
	item := CharterRuleSetProvinceReadiness{
		Province:           "湖南",
		ProjectionCount:    1,
		NotApplicableCount: 11,
		CleanCount:         1,
	}

	applyCharterProvinceReadiness(&item)

	if !item.ReadyForPublish || !item.ReadyForActivation {
		t.Fatalf("readiness = %#v", item)
	}
	for _, reason := range item.BlockingReasons {
		if reason == "NO_PROJECTION" ||
			reason == "PROJECTION_EXCEPTION" ||
			reason == "HIGH_RISK_REVIEW_REQUIRED" {
			t.Fatalf("unexpected blocking reason %q in %#v", reason, item)
		}
	}
}

func TestAllNotApplicableProjectionCanPublishButNotActivate(t *testing.T) {
	item := CharterRuleSetProvinceReadiness{
		Province:           "湖南",
		NotApplicableCount: 12,
	}

	applyCharterProvinceReadiness(&item)

	if !item.ReadyForPublish {
		t.Fatalf("publish readiness = %#v", item)
	}
	if item.ReadyForActivation {
		t.Fatalf("activation should require executable bindings: %#v", item)
	}
}

func TestUnmatchedSpecialPlanBlocksPublishUntilDisposed(t *testing.T) {
	item := CharterRuleSetProvinceReadiness{
		Province:                    "湖南",
		ProjectionCount:             1,
		UnsupportedSpecialPlanCount: 1,
		SpecialPlanNotMatchedCount:  1,
		CleanCount:                  1,
	}

	applyCharterProvinceReadiness(&item)

	if item.ReadyForPublish {
		t.Fatalf("unmatched special plan must block: %#v", item)
	}
	if !slices.Contains(item.BlockingReasons, "SPECIAL_PLAN_NOT_FOUND") {
		t.Fatalf("blocking reasons = %#v", item.BlockingReasons)
	}
	item.NotApplicableCount = 1
	item.UnsupportedSpecialPlanCount = 0
	item.SpecialPlanNotMatchedCount = 0
	applyCharterProvinceReadiness(&item)
	if !item.ReadyForPublish {
		t.Fatalf("confirmed not-offered must unblock publish: %#v", item)
	}
}

func TestHighRiskReviewUnlocksActivationWithoutChangingRisk(t *testing.T) {
	item := CharterRuleSetProvinceReadiness{
		Province:            "湖南",
		ProjectionCount:     2,
		CleanCount:          1,
		HighRiskCount:       1,
		HighRiskPassedCount: 0,
	}

	applyCharterProvinceReadiness(&item)

	if item.ReadyForActivation {
		t.Fatalf("activation should require high-risk review: %#v", item)
	}
	if !slices.Contains(
		item.BlockingReasons,
		"HIGH_RISK_REVIEW_REQUIRED",
	) {
		t.Fatalf("blocking reasons = %#v", item.BlockingReasons)
	}
	item.HighRiskPassedCount = 1
	applyCharterProvinceReadiness(&item)
	if !item.ReadyForActivation || item.HighRiskCount != 1 {
		t.Fatalf("reviewed readiness = %#v", item)
	}
}

func TestHighRiskReviewHashesIncludeLegacyBindingIdentity(t *testing.T) {
	bindings := []charterHighRiskBindingIdentity{{
		TemplateID:         "rule_template_1",
		DataRevisionID:     "adr_revision_1",
		Province:           "湖南",
		Category:           "物理类",
		Batch:              "本科批",
		PlanSnapshotSHA256: strings.Repeat("b", 64),
		ProjectionSHA256:   strings.Repeat("c", 64),
		MatchedOffers:      json.RawMessage(`[{"major_code":"001"}]`),
	}}

	legacyHash, err := charterLegacyHighRiskReviewIdentity(bindings)
	if err != nil {
		t.Fatal(err)
	}
	const wantLegacyHash = "216a48f99d38d03ca914b7e0522d5cbf6ffb2c299767e2a6cacdc1bbf43e1929"
	if legacyHash != wantLegacyHash {
		t.Fatalf("legacy high-risk hash = %q, want %q", legacyHash, wantLegacyHash)
	}

	currentBefore, templateIDs, err :=
		charterHighRiskReviewIdentity(bindings)
	if err != nil {
		t.Fatal(err)
	}
	if !slices.Equal(templateIDs, []string{"rule_template_1"}) {
		t.Fatalf("template IDs = %#v", templateIDs)
	}
	bindings[0].DataRevisionID = "adr_revision_2"
	currentAfter, _, err := charterHighRiskReviewIdentity(bindings)
	if err != nil {
		t.Fatal(err)
	}
	legacyAfter, err := charterLegacyHighRiskReviewIdentity(bindings)
	if err != nil {
		t.Fatal(err)
	}
	if currentBefore == currentAfter {
		t.Fatal("current high-risk hash ignored the data revision")
	}
	if legacyHash != legacyAfter {
		t.Fatal("legacy high-risk hash unexpectedly included the data revision")
	}

	reviewHashes, _, err := charterHighRiskReviewHashes(bindings)
	if err != nil {
		t.Fatal(err)
	}
	if !slices.Contains(reviewHashes, currentAfter) ||
		!slices.Contains(reviewHashes, legacyAfter) {
		t.Fatalf("review hashes = %#v", reviewHashes)
	}
}

func TestHighRiskReviewHashesBindMajorClassVersions(t *testing.T) {
	base := charterHighRiskBindingIdentity{
		TemplateID:         "rule_template_1",
		DataRevisionID:     "adr_revision_1",
		Province:           "湖南",
		Category:           "物理类",
		Batch:              "本科批",
		PlanSnapshotSHA256: strings.Repeat("b", 64),
		ProjectionSHA256:   strings.Repeat("c", 64),
		MatchedOffers:      json.RawMessage(`[{"major_code":"001"}]`),
	}
	previousHash, err := charterPreviousHighRiskReviewIdentity(
		[]charterHighRiskBindingIdentity{base},
	)
	if err != nil {
		t.Fatal(err)
	}
	withVersion := base
	withVersion.MajorClassResolutionIDs = []string{"resolution-1"}
	withVersion.MajorClassProjectionVersionID = "projection-version-1"
	current, _, err := charterHighRiskReviewIdentity(
		[]charterHighRiskBindingIdentity{withVersion},
	)
	if err != nil {
		t.Fatal(err)
	}
	if current == previousHash {
		t.Fatal("high-risk review ignored major class versions")
	}
	hashes, _, err := charterHighRiskReviewHashes(
		[]charterHighRiskBindingIdentity{withVersion},
	)
	if err != nil {
		t.Fatal(err)
	}
	if !slices.Contains(hashes, previousHash) {
		t.Fatalf("previous high-risk hash missing: %#v", hashes)
	}
	changedResolution := withVersion
	changedResolution.MajorClassResolutionIDs =
		[]string{"resolution-2"}
	changedResolutionHash, _, err := charterHighRiskReviewIdentity(
		[]charterHighRiskBindingIdentity{changedResolution},
	)
	if err != nil {
		t.Fatal(err)
	}
	if changedResolutionHash == current {
		t.Fatal("high-risk review ignored the resolution version")
	}
	changedProjection := withVersion
	changedProjection.MajorClassProjectionVersionID =
		"projection-version-2"
	changedProjectionHash, _, err := charterHighRiskReviewIdentity(
		[]charterHighRiskBindingIdentity{changedProjection},
	)
	if err != nil {
		t.Fatal(err)
	}
	if changedProjectionHash == current {
		t.Fatal("high-risk review ignored the projection version")
	}
}

func TestOptionalQualitySamplingDoesNotBlockActivationUnlessFailed(
	t *testing.T,
) {
	item := CharterRuleSetProvinceReadiness{
		Province:           "湖南",
		ProjectionCount:    2,
		CleanCount:         2,
		SamplePendingCount: 2,
	}

	applyCharterProvinceReadiness(&item)

	if !item.ReadyForActivation {
		t.Fatalf("pending optional samples blocked activation: %#v", item)
	}
	if slices.Contains(item.BlockingReasons, "SAMPLE_NOT_PASSED") {
		t.Fatalf("blocking reasons = %#v", item.BlockingReasons)
	}

	item.SampleFailedCount = 1
	applyCharterProvinceReadiness(&item)
	if item.ReadyForActivation {
		t.Fatalf("failed quality sample did not block activation: %#v", item)
	}
	if !slices.Contains(item.BlockingReasons, "SAMPLE_FAILED") {
		t.Fatalf("blocking reasons = %#v", item.BlockingReasons)
	}
}

func TestDedupeCharterExecutableBindings(t *testing.T) {
	bindings := []charterExecutableBinding{
		{
			TemplateID: "rule_template_aaaaaaaaaaaaaaaaaaaaaaaa",
			Province:   "湖南",
			Category:   "物理类",
			Batch:      "本科批",
		},
		{
			TemplateID: "rule_template_aaaaaaaaaaaaaaaaaaaaaaaa",
			Province:   "湖南",
			Category:   "物理类",
			Batch:      "本科批",
		},
		{
			TemplateID: "rule_template_aaaaaaaaaaaaaaaaaaaaaaaa",
			Province:   "湖南",
			Category:   "历史类",
			Batch:      "本科批",
		},
	}

	got := dedupeCharterExecutableBindings(bindings)

	if len(got) != 2 {
		t.Fatalf("bindings = %#v", got)
	}
	if got[0].Category != "物理类" || got[1].Category != "历史类" {
		t.Fatalf("binding order = %#v", got)
	}
}

func TestPublishRequiresASeparateViewConfirmation(t *testing.T) {
	readiness := CharterRuleSetReadiness{
		PublishReady:  true,
		ApprovalValid: true,
		ViewConfirmed: false,
	}
	if err := validateCharterRuleSetPublication(readiness); !errors.Is(
		err,
		ErrCharterRuleSetViewConfirmationRequired,
	) {
		t.Fatalf("error = %v", err)
	}
	readiness.ViewConfirmed = true
	readiness.ExecutionSnapshotSHA256 = strings.Repeat("a", 64)
	if err := validateCharterRuleSetPublication(readiness); err != nil {
		t.Fatal(err)
	}
}

func TestCharterExecutionSnapshotBindsProjectionDependencies(t *testing.T) {
	ruleSet := CharterRuleSet{
		RuleSetID:         "rule-set-1",
		BatchID:           "batch-1",
		DocID:             "charter:revision-1",
		Revision:          1,
		RulesSHA256:       strings.Repeat("a", 64),
		SelectedProvinces: []string{"湖南"},
	}
	candidates := []charterExecutionCandidateIdentity{{
		CompileStatus:          "VALID",
		SemanticIdentitySHA256: strings.Repeat("b", 64),
		TemplateID:             "rule_template_1",
	}}
	templates := []charterExecutionTemplateIdentity{{
		TemplateID:       "rule_template_1",
		RuleType:         "PHYSICAL_RESTRICTION",
		SourceChunkID:    "chunk-1",
		SourceSHA256:     strings.Repeat("c", 64),
		Expression:       json.RawMessage(`{"op":"EQ"}`),
		SourceScopeBasis: "NAMED_MAJORS",
		SourceMajorNames: []string{"农学"},
	}}
	binding := charterExecutionBindingIdentity{
		TemplateID:         "rule_template_1",
		Province:           "湖南",
		Category:           "物理类",
		Batch:              "本科批",
		PlanSnapshotSHA256: strings.Repeat("d", 64),
		AdapterVersion:     "hunan-2025-v1",
		AdapterSHA256:      strings.Repeat("e", 64),
		DependencySHA256:   strings.Repeat("f", 64),
		ProjectionSHA256:   strings.Repeat("1", 64),
		QualityStatus:      "CLEAN",
		SampleStatus:       "PASSED",
		MatchedOffers:      json.RawMessage(`[{"major_code":"16"}]`),
	}
	first, err := charterExecutionSnapshotIdentity(
		ruleSet,
		strings.Repeat("2", 64),
		json.RawMessage(`[]`),
		candidates,
		templates,
		[]charterExecutionBindingIdentity{binding},
		[]charterExecutionAdvisoryIdentity{},
	)
	if err != nil {
		t.Fatal(err)
	}
	binding.ProjectionSHA256 = strings.Repeat("3", 64)
	second, err := charterExecutionSnapshotIdentity(
		ruleSet,
		strings.Repeat("2", 64),
		json.RawMessage(`[]`),
		candidates,
		templates,
		[]charterExecutionBindingIdentity{binding},
		[]charterExecutionAdvisoryIdentity{},
	)
	if err != nil {
		t.Fatal(err)
	}
	if first.SnapshotSHA256 == second.SnapshotSHA256 {
		t.Fatal("projection change must change execution snapshot")
	}
}

func TestCharterExecutionSnapshotBindsMajorClassVersions(t *testing.T) {
	ruleSet := CharterRuleSet{
		RuleSetID:         "rule-set-1",
		BatchID:           "batch-1",
		DocID:             "charter:revision-1",
		Revision:          1,
		RulesSHA256:       strings.Repeat("a", 64),
		SelectedProvinces: []string{"湖南"},
	}
	binding := charterExecutionBindingIdentity{
		TemplateID:                    "rule_template_1",
		DataRevisionID:                "adr_revision_1",
		Province:                      "湖南",
		Category:                      "物理类",
		Batch:                         "本科批",
		PlanSnapshotSHA256:            strings.Repeat("d", 64),
		ProjectionSHA256:              strings.Repeat("1", 64),
		MajorClassResolutionIDs:       []string{"resolution-1"},
		MajorClassProjectionVersionID: "projection-version-1",
		QualityStatus:                 "CLEAN",
		MatchedOffers:                 json.RawMessage(`[]`),
	}
	baseline, err := charterExecutionSnapshotIdentity(
		ruleSet,
		strings.Repeat("2", 64),
		json.RawMessage(`[]`),
		nil,
		nil,
		[]charterExecutionBindingIdentity{binding},
		nil,
	)
	if err != nil {
		t.Fatal(err)
	}
	changedResolution := binding
	changedResolution.MajorClassResolutionIDs = []string{"resolution-2"}
	resolutionSnapshot, err := charterExecutionSnapshotIdentity(
		ruleSet,
		strings.Repeat("2", 64),
		json.RawMessage(`[]`),
		nil,
		nil,
		[]charterExecutionBindingIdentity{changedResolution},
		nil,
	)
	if err != nil {
		t.Fatal(err)
	}
	if resolutionSnapshot.SnapshotSHA256 == baseline.SnapshotSHA256 {
		t.Fatal("execution snapshot ignored major class resolutions")
	}
	changedProjection := binding
	changedProjection.MajorClassProjectionVersionID =
		"projection-version-2"
	projectionSnapshot, err := charterExecutionSnapshotIdentity(
		ruleSet,
		strings.Repeat("2", 64),
		json.RawMessage(`[]`),
		nil,
		nil,
		[]charterExecutionBindingIdentity{changedProjection},
		nil,
	)
	if err != nil {
		t.Fatal(err)
	}
	if projectionSnapshot.SnapshotSHA256 == baseline.SnapshotSHA256 {
		t.Fatal("execution snapshot ignored the projection version")
	}
}

func TestExecutionSnapshotIgnoresOptionalSampleStatus(t *testing.T) {
	ruleSet := CharterRuleSet{
		RuleSetID:         "rule-set-1",
		BatchID:           "batch-1",
		DocID:             "charter:revision-1",
		Revision:          1,
		RulesSHA256:       strings.Repeat("a", 64),
		SelectedProvinces: []string{"湖南"},
	}
	binding := charterExecutionBindingIdentity{
		TemplateID:         "rule_template_1",
		DataRevisionID:     "adr_revision_1",
		Province:           "湖南",
		Category:           "物理类",
		Batch:              "本科批",
		PlanSnapshotSHA256: strings.Repeat("d", 64),
		AdapterVersion:     "hunan-2025-v1",
		AdapterSHA256:      strings.Repeat("e", 64),
		DependencySHA256:   strings.Repeat("f", 64),
		ProjectionSHA256:   strings.Repeat("1", 64),
		QualityStatus:      "CLEAN",
		SampleStatus:       "PENDING",
		MatchedOffers:      json.RawMessage(`[{"major_code":"16"}]`),
	}

	var baseline charterExecutionSnapshot
	for index, sampleStatus := range []string{
		"PENDING",
		"NOT_REQUIRED",
		"PASSED",
		"FAILED",
	} {
		binding.SampleStatus = sampleStatus
		snapshot, err := charterExecutionSnapshotIdentity(
			ruleSet,
			strings.Repeat("2", 64),
			json.RawMessage(`[]`),
			nil,
			nil,
			[]charterExecutionBindingIdentity{binding},
			[]charterExecutionAdvisoryIdentity{},
		)
		if err != nil {
			t.Fatal(err)
		}
		if index == 0 {
			baseline = snapshot
			continue
		}
		if snapshot.SnapshotSHA256 != baseline.SnapshotSHA256 {
			t.Fatalf(
				"sample status %q changed the execution snapshot",
				sampleStatus,
			)
		}
	}

	var dependencies struct {
		Bindings []charterExecutionBindingIdentity `json:"province_binding_identities"`
	}
	if err := json.Unmarshal(baseline.Dependencies, &dependencies); err != nil {
		t.Fatal(err)
	}
	if len(dependencies.Bindings) != 1 ||
		dependencies.Bindings[0].SampleStatus != "PENDING" {
		t.Fatalf("canonical bindings = %#v", dependencies.Bindings)
	}
}
