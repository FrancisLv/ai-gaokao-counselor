package gateway

import (
	"bytes"
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"

	gatewayv1 "github.com/choucisan/ai-gaokao-counselor/api/gateway/v1"
)

type fakeAdminStore struct {
	roles                 []string
	strictRoles           bool
	forbidden             bool
	reviewDecision        string
	reviewedID            string
	preparedBatch         string
	preparedPolicy        string
	submittedPlan         string
	decisions             []RuleReviewDecision
	auditDispositions     []RuleAuditDisposition
	signoffs              []RuleCoverageSignoff
	revisedID             string
	revisedRule           json.RawMessage
	revisedReason         string
	bindingResolution     BindingExceptionResolutionInput
	charterRuleReview     CharterRuleReview
	feedbackInput         RuleExtractionFeedbackInput
	scopeConfirmation     CharterRuleScopeConfirmationInput
	sourceUnitDisposition CharterRuleSourceUnitDispositionInput
	advisoryReview        CharterEligibilityAdvisoryReviewInput
	globalHealthReview    CharterGlobalHealthPrerequisiteReviewInput
	resolutionCase        CharterAdvisoryResolutionCaseInput
	resolutionTransition  CharterAdvisoryResolutionTransitionInput
	publicationSuspension CharterPublicationSuspensionInput
	enrollmentPlanFilter  EnrollmentPlanQueryFilter
}

func (f *fakeAdminStore) Roles(context.Context, string) ([]string, error) {
	return f.roles, nil
}

func (f *fakeAdminStore) RequireAdmin(context.Context, string) error {
	if f.forbidden {
		return ErrAdminForbidden
	}
	return nil
}

func (f *fakeAdminStore) RequireRole(_ context.Context, _ string, role string) error {
	if f.strictRoles {
		for _, existing := range f.roles {
			if existing == role {
				return nil
			}
		}
		return ErrAdminForbidden
	}
	return nil
}

func (f *fakeAdminStore) ListBatches(context.Context, string, int, int) ([]AdminBatch, error) {
	return []AdminBatch{{
		BatchID:        "batch-1",
		ReleaseID:      "release-1",
		Status:         "REVIEW_READY",
		CandidateCount: 2,
		PendingCount:   2,
	}}, nil
}

func (f *fakeAdminStore) GetBatch(context.Context, string) (AdminBatch, []AdminCandidate, error) {
	batch, _ := f.ListBatches(context.Background(), "", 0, 0)
	return batch[0], []AdminCandidate{{
		CandidateID:          "candidate-1",
		SourceText:           "英语专业只招英语语种考生。",
		ClauseClassification: "HARD_REQUIREMENT",
		ReviewStatus:         "PENDING",
	}}, nil
}

func (f *fakeAdminStore) ReviewCandidate(_ context.Context, _ string, candidateID string, decision string) error {
	f.reviewedID = candidateID
	f.reviewDecision = decision
	return nil
}

func (f *fakeAdminStore) ReviseCandidate(
	_ context.Context,
	_ string,
	candidateID string,
	normalizedRule json.RawMessage,
	reason string,
	_ string,
) (RuleCandidateRevision, error) {
	f.revisedID = candidateID
	f.revisedRule = normalizedRule
	f.revisedReason = reason
	return RuleCandidateRevision{
		CandidateID:     "candidate-2",
		CompileStatus:   "VALID",
		SupersedesID:    candidateID,
		ReviewPlanStale: true,
	}, nil
}

func (f *fakeAdminStore) GetCharterRuleReview(
	context.Context,
	string,
	string,
	string,
) (CharterRuleReview, error) {
	return f.charterRuleReview, nil
}

func (f *fakeAdminStore) SubmitRuleExtractionFeedback(
	_ context.Context,
	_ string,
	input RuleExtractionFeedbackInput,
) (CharterRuleReview, error) {
	f.feedbackInput = input
	return f.charterRuleReview, nil
}

func (f *fakeAdminStore) CompleteCharterRuleExtractionReview(
	context.Context,
	string,
	string,
	string,
) (CharterRuleReview, error) {
	return CharterRuleReview{}, nil
}

func (f *fakeAdminStore) ConfirmCharterRuleAllMajors(
	_ context.Context,
	_ string,
	input CharterRuleScopeConfirmationInput,
) (CharterRuleReview, error) {
	f.scopeConfirmation = input
	return f.charterRuleReview, nil
}

func (f *fakeAdminStore) SetCharterRuleSourceUnitDisposition(
	_ context.Context,
	_ string,
	input CharterRuleSourceUnitDispositionInput,
) (CharterRuleReview, error) {
	f.sourceUnitDisposition = input
	return f.charterRuleReview, nil
}

func (f *fakeAdminStore) ReviewCharterEligibilityAdvisory(
	_ context.Context,
	_ string,
	input CharterEligibilityAdvisoryReviewInput,
) (CharterEligibilityAdvisoryReviewResult, error) {
	f.advisoryReview = input
	return CharterEligibilityAdvisoryReviewResult{
		AdvisoryID:   input.AdvisoryID,
		ReviewStatus: input.Decision,
		ReviewedBy:   "account-1",
		ReviewNote:   input.ReviewNote,
	}, nil
}

func (f *fakeAdminStore) ReviewCharterGlobalHealthPrerequisite(
	_ context.Context,
	_ string,
	input CharterGlobalHealthPrerequisiteReviewInput,
) (CharterGlobalHealthPrerequisiteReviewResult, error) {
	f.globalHealthReview = input
	reviewStatus, scopeKind := globalHealthReviewResultForDecision(
		input.Decision,
	)
	return CharterGlobalHealthPrerequisiteReviewResult{
		PrerequisiteID:  input.PrerequisiteID,
		ReviewStatus:    reviewStatus,
		ScopeKind:       scopeKind,
		ReviewedBy:      "account-1",
		ReviewedAt:      "2026-12-21T12:00:00.000 +08",
		ReviewRationale: input.Rationale,
	}, nil
}

func (f *fakeAdminStore) CreateCharterAdvisoryResolutionCase(
	_ context.Context,
	_ string,
	input CharterAdvisoryResolutionCaseInput,
) (CharterAdvisoryResolutionCase, error) {
	f.resolutionCase = input
	return CharterAdvisoryResolutionCase{
		CaseID:     "case-1",
		BatchID:    input.BatchID,
		DocID:      input.DocID,
		CaseKind:   input.CaseKind,
		Status:     "OPEN",
		ReasonCode: input.ReasonCode,
		Rationale:  input.Rationale,
	}, nil
}

func (f *fakeAdminStore) TransitionCharterAdvisoryResolutionCase(
	_ context.Context,
	_ string,
	input CharterAdvisoryResolutionTransitionInput,
) (CharterAdvisoryResolutionCase, error) {
	f.resolutionTransition = input
	return CharterAdvisoryResolutionCase{
		CaseID:     input.CaseID,
		Status:     "PENDING_REVIEW",
		ReasonCode: input.Action,
		Rationale:  input.Note,
	}, nil
}

func (f *fakeAdminStore) SetCharterPublicationSuspension(
	_ context.Context,
	_ string,
	input CharterPublicationSuspensionInput,
) (CharterPublicationSuspension, error) {
	f.publicationSuspension = input
	return CharterPublicationSuspension{
		BatchID:   input.BatchID,
		DocID:     input.DocID,
		Active:    input.Suspended,
		Reason:    input.Reason,
		ChangedBy: "account-1",
	}, nil
}

func (f *fakeAdminStore) RetryRuleReextractionJob(
	context.Context,
	string,
	string,
) (CharterRuleReview, error) {
	return f.charterRuleReview, nil
}

func (f *fakeAdminStore) PublishRuleExtractionSkill(
	context.Context,
	string,
	string,
) (RuleExtractionSkill, error) {
	return RuleExtractionSkill{}, nil
}

func (f *fakeAdminStore) PromoteCandidate(context.Context, string, string) (string, int, error) {
	return "rule-1", 1, nil
}

func (f *fakeAdminStore) AttestCoverage(context.Context, string, string, string, map[string]any, string) error {
	return nil
}

func (f *fakeAdminStore) PrepareRuleReview(_ context.Context, _ string, batchID string, policy string) (RuleReviewPlan, error) {
	f.preparedBatch = batchID
	f.preparedPolicy = policy
	return RuleReviewPlan{
		PlanID:               "review_aaaaaaaaaaaaaaaa",
		BatchID:              "batch-1",
		ReleaseID:            "release-1",
		SourceSnapshotSHA256: strings.Repeat("a", 64),
		ReviewPolicyVersion:  "auto-review-disabled-v1",
		PlanSHA256:           strings.Repeat("c", 64),
		Revision:             1,
		Status:               "PREPARED",
	}, nil
}

func (f *fakeAdminStore) GetRuleReviewPlan(context.Context, string) (RuleReviewPlan, error) {
	return f.PrepareRuleReview(context.Background(), "", "batch-1", "auto-review-disabled-v1")
}

func (f *fakeAdminStore) ListBindingExceptionClusters(context.Context, string) ([]BindingExceptionCluster, error) {
	return []BindingExceptionCluster{{
		ClusterID:       "binding_exception_aaaaaaaaaaaaaaaaaaaaaaaa",
		ReleaseID:       "release-1",
		Province:        "湖南",
		ApplicationYear: 2025,
		Category:        "物理类",
		Batch:           "本科批",
		Kind:            "MISSING_MAJOR",
		SourceMajorName: "园林",
		Status:          "OPEN",
		MemberCount:     3,
	}}, nil
}

func (f *fakeAdminStore) QueryEnrollmentPlans(
	_ context.Context,
	_ string,
	filter EnrollmentPlanQueryFilter,
) (EnrollmentPlanQueryResult, error) {
	f.enrollmentPlanFilter = filter
	return EnrollmentPlanQueryResult{
		Items: []EnrollmentPlanQueryItem{},
		Page:  1,
	}, nil
}

func (f *fakeAdminStore) ResolveBindingExceptionCluster(_ context.Context, _ string, input BindingExceptionResolutionInput) (BindingExceptionCluster, error) {
	f.bindingResolution = input
	return BindingExceptionCluster{
		ClusterID:        input.ClusterID,
		ReleaseID:        "release-1",
		Province:         "湖南",
		ApplicationYear:  2025,
		Category:         "物理类",
		Batch:            "本科批",
		Kind:             "MISSING_MAJOR",
		SourceMajorName:  "园林",
		Status:           "RESOLVED",
		MemberCount:      3,
		ResolutionKind:   input.ResolutionKind,
		TargetMajorName:  input.TargetMajorName,
		ResolutionReason: input.Reason,
		ReviewedBy:       "account-1",
	}, nil
}

func (f *fakeAdminStore) SubmitRuleReview(_ context.Context, _ string, planID string, _ int64, _ string, decisions []RuleReviewDecision, auditDispositions []RuleAuditDisposition, signoffs []RuleCoverageSignoff) (RuleReviewPlan, error) {
	f.submittedPlan = planID
	f.decisions = decisions
	f.auditDispositions = auditDispositions
	f.signoffs = signoffs
	return f.PrepareRuleReview(context.Background(), "", "batch-1", "auto-review-disabled-v1")
}

func (f *fakeAdminStore) ConfirmRuleScopeVerification(
	_ context.Context,
	_ string,
	_ string,
	_ string,
	_ string,
	_ int64,
	_ string,
	_ string,
	_ string,
) (RuleReviewPlan, error) {
	return f.PrepareRuleReview(
		context.Background(),
		"",
		"batch-1",
		"auto-review-disabled-v1",
	)
}

func TestAdminMapsAuditDispositionIntoRuleReviewRequest(t *testing.T) {
	admin := &fakeAdminStore{roles: []string{"RULE_REVIEWER"}}
	service := newServiceWithIdentity(
		&fakeRunClient{},
		testIdentity{},
		AuthOptions{},
		admin,
	)
	planSHA := strings.Repeat("c", 64)
	_, err := service.SubmitRuleReview(
		trustedContext("account-1"),
		&gatewayv1.SubmitRuleReviewRequest{
			PlanId:             "review_aaaaaaaaaaaaaaaa",
			ExpectedRevision:   1,
			ExpectedPlanSha256: planSHA,
			IdempotencyKey:     "audit-submit-1",
			AuditDispositions: []*gatewayv1.RuleAuditDispositionInput{
				{
					CandidateId:        "candidate-audit",
					ExpectedPlanSha256: planSHA,
					Disposition:        "NO_RULE_REQUIRED",
					Reason:             "当前招生计划没有对应专业",
				},
			},
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	if len(admin.auditDispositions) != 1 {
		t.Fatalf("audit dispositions = %#v", admin.auditDispositions)
	}
	disposition := admin.auditDispositions[0]
	if disposition.CandidateID != "candidate-audit" ||
		disposition.Disposition != "NO_RULE_REQUIRED" ||
		disposition.IdempotencyKey != "audit-submit-1:audit:0" {
		t.Fatalf("mapped disposition = %#v", disposition)
	}
}

func TestAdminMapsBindingExceptionResolutionRequest(t *testing.T) {
	admin := &fakeAdminStore{roles: []string{"DATA_GOVERNANCE"}}
	service := newServiceWithIdentity(
		&fakeRunClient{},
		testIdentity{},
		AuthOptions{},
		admin,
	)
	reply, err := service.ResolveBindingExceptionCluster(
		trustedContext("account-1"),
		&gatewayv1.ResolveBindingExceptionClusterRequest{
			ClusterId:       "binding_exception_aaaaaaaaaaaaaaaaaaaaaaaa",
			ResolutionKind:  "ALIAS_TO_MAJOR",
			TargetMajorName: "园林",
			Reason:          "招生计划使用园林作为规范名称",
			IdempotencyKey:  "resolve-cluster-1",
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	if admin.bindingResolution.ClusterID !=
		"binding_exception_aaaaaaaaaaaaaaaaaaaaaaaa" ||
		admin.bindingResolution.TargetMajorName != "园林" {
		t.Fatalf("binding resolution = %#v", admin.bindingResolution)
	}
	if reply.GetCluster().GetStatus() != "RESOLVED" ||
		reply.GetCluster().GetResolutionKind() != "ALIAS_TO_MAJOR" {
		t.Fatalf("reply = %#v", reply)
	}
}

func (f *fakeAdminStore) EvaluateRuleRelease(context.Context, string) (RuleReleaseReadiness, error) {
	return RuleReleaseReadiness{
		Ready:           false,
		Status:          "BLOCKED",
		BlockingReasons: []string{"REVIEW_TASKS_PENDING"},
	}, nil
}

func (f *fakeAdminStore) PublishRuleReview(context.Context, string, string) (RuleReviewPlan, error) {
	plan, _ := f.PrepareRuleReview(context.Background(), "", "batch-1", "auto-review-disabled-v1")
	plan.Status = "PUBLISHED"
	return plan, nil
}

func (f *fakeAdminStore) ListRules(context.Context, string, int, int) ([]AdminRule, error) {
	return []AdminRule{{
		RuleID:       "rule-1",
		Version:      1,
		RuleKey:      "foreign-language",
		RuleType:     "OTHER_HARD",
		ReviewStatus: "DRAFT",
	}}, nil
}

func (f *fakeAdminStore) TransitionRule(context.Context, string, string, int, string, string, string) error {
	return nil
}

func TestAdminSessionRequiresRole(t *testing.T) {
	service := newServiceWithIdentity(
		&fakeRunClient{},
		testIdentity{},
		AuthOptions{},
		&fakeAdminStore{
			roles:     []string{"RULE_REVIEWER"},
			forbidden: true,
		},
	)
	_, err := service.GetAdminSession(
		trustedContext("account-1"),
		&gatewayv1.GetAdminSessionRequest{},
	)
	if status.Code(err) != codes.PermissionDenied {
		t.Fatalf("status = %v, want PermissionDenied", status.Code(err))
	}
}

func TestAdminCandidateViewIncludesRuleScopeContext(t *testing.T) {
	view := adminCandidateView(AdminCandidate{
		CandidateID: "candidate-1",
		ScopeContext: &AdminRuleScopeContext{
			UniversityID:    2683,
			UniversityName:  "安徽大学",
			SchoolID:        "67",
			Province:        "湖南",
			ApplicationYear: 2025,
			Category:        "物理类",
			Batch:           "本科批",
			MajorGroup:      "（206）",
			MajorCode:       "25",
			SelectedMajor:   "应用物理学",
			Majors: []AdminRuleScopeMajor{
				{MajorCode: "25", MajorName: "应用物理学"},
				{MajorCode: "38", MajorName: "应用统计学"},
			},
		},
	})
	if view.GetScopeContext().GetUniversityName() != "安徽大学" ||
		view.GetScopeContext().GetSelectedMajorName() != "应用物理学" ||
		len(view.GetScopeContext().GetMajors()) != 2 {
		t.Fatalf("scope context = %#v", view.GetScopeContext())
	}
}

func TestAdminBatchViewIncludesSemanticScope(t *testing.T) {
	view := adminBatchView(AdminBatch{
		BatchID:          "batch-1",
		SchoolNames:      []string{"安徽大学", "合肥工业大学"},
		ApplicationYears: []int32{2024, 2025},
		ReviewPlanStatus: "PUBLISHED",
	})
	if len(view.GetSchoolNames()) != 2 ||
		view.GetSchoolNames()[0] != "安徽大学" ||
		len(view.GetApplicationYears()) != 2 ||
		view.GetApplicationYears()[1] != 2025 {
		t.Fatalf("batch scope = %#v", view)
	}
	if view.GetReviewPlanStatus() != "PUBLISHED" {
		t.Fatalf("review plan status = %q", view.GetReviewPlanStatus())
	}
}

func TestAdminBatchViewIncludesCheckpointProgress(t *testing.T) {
	view := adminBatchView(AdminBatch{
		BatchID:             "batch-progress",
		Status:              "EXTRACTING",
		CompletedBatchCount: 3,
		TotalBatchCount:     64,
		ProcessedUnitCount:  36,
		TotalUnitCount:      764,
		ElapsedSeconds:      42,
		ProgressState:       "RECOVERING",
		RecoveryCount:       2,
		Retryable:           true,
		LastFailureCode:     "RULE_MODEL_TIMEOUT",
		ContentFailureCount: 1,
		ActiveCallCount:     3,
	})
	if view.GetCompletedBatchCount() != 3 ||
		view.GetTotalBatchCount() != 64 ||
		view.GetProcessedUnitCount() != 36 ||
		view.GetTotalUnitCount() != 764 ||
		view.GetElapsedSeconds() != 42 ||
		view.GetProgressState() != "RECOVERING" ||
		view.GetRecoveryCount() != 2 ||
		!view.GetRetryable() ||
		view.GetLastFailureCode() != "RULE_MODEL_TIMEOUT" ||
		view.GetContentFailureCount() != 1 ||
		view.GetActiveCallCount() != 3 {
		t.Fatalf("checkpoint progress = %#v", view)
	}
}

func TestAdminListsBatchesAndReviewsCandidate(t *testing.T) {
	admin := &fakeAdminStore{roles: []string{"RULE_REVIEWER"}}
	service := newServiceWithIdentity(
		&fakeRunClient{},
		testIdentity{},
		AuthOptions{},
		admin,
	)
	ctx := trustedContext("account-1")
	session, err := service.GetAdminSession(
		ctx,
		&gatewayv1.GetAdminSessionRequest{},
	)
	if err != nil || len(session.Roles) != 1 {
		t.Fatalf("session = %#v, err = %v", session, err)
	}
	batches, err := service.ListRuleExtractionBatches(
		ctx,
		&gatewayv1.ListRuleExtractionBatchesRequest{Limit: 10},
	)
	if err != nil || len(batches.Batches) != 1 {
		t.Fatalf("batches = %#v, err = %v", batches, err)
	}
	if batches.Batches[0].PendingCount != 2 {
		t.Fatalf("pending = %d", batches.Batches[0].PendingCount)
	}
	_, err = service.ReviewRuleExtractionCandidate(
		ctx,
		&gatewayv1.ReviewRuleExtractionCandidateRequest{
			CandidateId:    "candidate-1",
			Decision:       "approved",
			IdempotencyKey: "review-1",
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	if admin.reviewedID != "candidate-1" || admin.reviewDecision != "APPROVED" {
		t.Fatalf(
			"review = %q/%q",
			admin.reviewedID,
			admin.reviewDecision,
		)
	}
}

func TestAdminPreparesAndSubmitsRuleReviewPlan(t *testing.T) {
	admin := &fakeAdminStore{roles: []string{"RULE_REVIEWER"}}
	service := newServiceWithIdentity(
		&fakeRunClient{},
		testIdentity{},
		AuthOptions{},
		admin,
	)
	ctx := trustedContext("account-1")
	prepared, err := service.PrepareRuleReview(
		ctx,
		&gatewayv1.PrepareRuleReviewRequest{
			BatchId:             "batch-1",
			ReviewPolicyVersion: "auto-review-disabled-v1",
			IdempotencyKey:      "prepare-1",
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	if prepared.GetPlan().GetPlanId() != "review_aaaaaaaaaaaaaaaa" ||
		admin.preparedBatch != "batch-1" ||
		admin.preparedPolicy != "auto-review-disabled-v1" {
		t.Fatalf("prepared = %#v admin=%#v", prepared.GetPlan(), admin)
	}
	submitted, err := service.SubmitRuleReview(
		ctx,
		&gatewayv1.SubmitRuleReviewRequest{
			PlanId:             "review_aaaaaaaaaaaaaaaa",
			ExpectedRevision:   1,
			ExpectedPlanSha256: strings.Repeat("c", 64),
			IdempotencyKey:     "submit-1",
			Decisions: []*gatewayv1.RuleReviewDecision{
				{
					TaskId:             "task_1",
					ExpectedPlanSha256: strings.Repeat("c", 64),
					Decision:           "APPROVED",
					Reason:             "原文一致",
				},
			},
			Signoffs: []*gatewayv1.RuleCoverageSignoff{
				{
					RuleType:  "PHYSICAL_RESTRICTION",
					ScopeJson: `{"province":"湖南","application_year":2025}`,
					Notes:     "全部体检材料已处理",
				},
			},
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	if submitted.GetPlan().GetPlanId() != "review_aaaaaaaaaaaaaaaa" ||
		admin.submittedPlan != "review_aaaaaaaaaaaaaaaa" ||
		len(admin.decisions) != 1 ||
		len(admin.signoffs) != 1 {
		t.Fatalf("submitted = %#v admin=%#v", submitted.GetPlan(), admin)
	}
}

func TestAdminHTTPReviewUsesAuthenticatedAccount(t *testing.T) {
	admin := &fakeAdminStore{roles: []string{"RULE_REVIEWER"}}
	server := newGatewayKratosServer()
	service := attachTestEmployeeIdentity(newServiceWithIdentity(
		&fakeRunClient{},
		testIdentity{},
		AuthOptions{CookieSecure: false},
		admin,
	))
	registerGatewayRoutes(server, service)
	ts := httptest.NewServer(server)
	t.Cleanup(ts.Close)

	body := bytes.NewBufferString(`{
		"candidate_id":"candidate-1",
		"decision":"APPROVED",
		"idempotency_key":"review-http-1"
	}`)
	req, err := http.NewRequest(
		http.MethodPost,
		ts.URL+"/v1/admin/rule-extraction-candidates/candidate-1:review",
		body,
	)
	if err != nil {
		t.Fatal(err)
	}
	req.Header.Set("Content-Type", "application/json")
	authenticateAdminRequest(req, "account-http")
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		var payload map[string]any
		_ = json.NewDecoder(resp.Body).Decode(&payload)
		t.Fatalf("status = %d payload = %#v", resp.StatusCode, payload)
	}
	if admin.reviewedID != "candidate-1" ||
		admin.reviewDecision != "APPROVED" {
		t.Fatalf(
			"review = %q/%q",
			admin.reviewedID,
			admin.reviewDecision,
		)
	}
}

func TestAdminHTTPConfirmsAllMajorsWithNamedAuditInputs(t *testing.T) {
	admin := &fakeAdminStore{roles: []string{"RULE_REVIEWER"}}
	server := newGatewayKratosServer()
	service := attachTestEmployeeIdentity(newServiceWithIdentity(
		&fakeRunClient{},
		testIdentity{},
		AuthOptions{CookieSecure: false},
		admin,
	))
	RegisterCharterAdminRoutes(server, service)
	ts := httptest.NewServer(server)
	t.Cleanup(ts.Close)

	body := bytes.NewBufferString(`{
		"dependency_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
		"plan_snapshot_sha256":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
		"rationale":"已核对本章程全部专业适用说明",
		"idempotency_key":"confirm-all-majors-http-1"
	}`)
	request, err := http.NewRequest(
		http.MethodPost,
		ts.URL+"/v1/admin/charter-rule-reviews/batch-1/candidates/candidate-1:confirm-all-majors",
		body,
	)
	if err != nil {
		t.Fatal(err)
	}
	request.Header.Set("Content-Type", "application/json")
	authenticateAdminRequest(request, "account-http")
	response, err := http.DefaultClient.Do(request)
	if err != nil {
		t.Fatal(err)
	}
	defer response.Body.Close()
	if response.StatusCode != http.StatusOK {
		var payload map[string]any
		_ = json.NewDecoder(response.Body).Decode(&payload)
		t.Fatalf("status = %d payload = %#v", response.StatusCode, payload)
	}
	if admin.scopeConfirmation.BatchID != "batch-1" ||
		admin.scopeConfirmation.CandidateID != "candidate-1" ||
		admin.scopeConfirmation.DependencySHA256 != strings.Repeat("a", 64) ||
		admin.scopeConfirmation.PlanSnapshotSHA256 != strings.Repeat("b", 64) ||
		admin.scopeConfirmation.Rationale != "已核对本章程全部专业适用说明" {
		t.Fatalf("confirmation = %#v", admin.scopeConfirmation)
	}
}

func TestAdminHTTPRejectsUserSessionAndAcceptsEmployeeSession(t *testing.T) {
	admin := &fakeAdminStore{roles: []string{"RULE_REVIEWER"}}
	server := newGatewayKratosServer()
	service := attachTestEmployeeIdentity(newServiceWithIdentity(
		&fakeRunClient{},
		testIdentity{},
		AuthOptions{CookieSecure: false},
		admin,
	))
	registerGatewayRoutes(server, service)
	ts := httptest.NewServer(server)
	t.Cleanup(ts.Close)

	userRequest, err := http.NewRequest(http.MethodGet, ts.URL+"/v1/admin", nil)
	if err != nil {
		t.Fatal(err)
	}
	authenticateRequest(userRequest, "user-account")
	userResponse, err := http.DefaultClient.Do(userRequest)
	if err != nil {
		t.Fatal(err)
	}
	defer userResponse.Body.Close()
	if userResponse.StatusCode != http.StatusUnauthorized {
		t.Fatalf("user cookie status = %d", userResponse.StatusCode)
	}

	employeeRequest, err := http.NewRequest(http.MethodGet, ts.URL+"/v1/admin", nil)
	if err != nil {
		t.Fatal(err)
	}
	authenticateAdminRequest(employeeRequest, "employee-1")
	employeeResponse, err := http.DefaultClient.Do(employeeRequest)
	if err != nil {
		t.Fatal(err)
	}
	defer employeeResponse.Body.Close()
	if employeeResponse.StatusCode != http.StatusOK {
		t.Fatalf("employee cookie status = %d", employeeResponse.StatusCode)
	}
}

func TestAdminSessionHTTPReturnsCurrentEmployee(t *testing.T) {
	server := newGatewayKratosServer()
	service := attachTestEmployeeIdentity(newServiceWithIdentity(
		&fakeRunClient{},
		testIdentity{},
		AuthOptions{CookieSecure: false},
		&fakeAdminStore{roles: []string{"RULE_REVIEWER"}},
	))
	RegisterEmployeeAdminAuthRoutes(server, service)
	ts := httptest.NewServer(server)
	t.Cleanup(ts.Close)

	req, err := http.NewRequest(
		http.MethodGet,
		ts.URL+"/v1/admin/auth/session",
		nil,
	)
	if err != nil {
		t.Fatal(err)
	}
	authenticateAdminRequest(req, "employee-session")
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		t.Fatalf("status = %d", resp.StatusCode)
	}
	var payload struct {
		Employee employeeHTTPView `json:"employee"`
	}
	if err := json.NewDecoder(resp.Body).Decode(&payload); err != nil {
		t.Fatal(err)
	}
	if payload.Employee.EmployeeID != "employee-session" ||
		payload.Employee.DisplayName != "测试员工" {
		t.Fatalf("employee = %#v", payload.Employee)
	}
}
