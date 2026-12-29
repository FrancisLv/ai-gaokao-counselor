package gateway

import (
	"context"
	"strings"
	"testing"
	"time"

	"google.golang.org/grpc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/metadata"
	"google.golang.org/grpc/status"
	"google.golang.org/protobuf/types/known/timestamppb"

	gatewayv1 "github.com/choucisan/ai-gaokao-counselor/api/gateway/v1"
	orchestratorv1 "github.com/choucisan/ai-gaokao-counselor/api/orchestrator/v1"
)

type fakeRunClient struct {
	submitReq             *orchestratorv1.SubmitRunRequest
	submitReply           *orchestratorv1.RunReceiptReply
	resumeReq             *orchestratorv1.ResumeRunRequest
	handoffReq            *orchestratorv1.ConfirmRunHandoffRequest
	handoffReply          *orchestratorv1.ConfirmRunHandoffReply
	handoffMeta           metadata.MD
	resumeKeys            []string
	getReq                *orchestratorv1.GetRunRequest
	cancelReq             *orchestratorv1.CancelRunRequest
	listReq               *orchestratorv1.ListSessionsRequest
	sessionReq            *orchestratorv1.GetSessionRequest
	messageReq            *orchestratorv1.SubmitConversationMessageRequest
	messageErrors         []error
	messageCalls          int
	draftReq              *orchestratorv1.SaveWishlistDraftRequest
	previewDraftReq       *orchestratorv1.PreviewWishlistDraftRiskRequest
	listWishlistsReq      *orchestratorv1.ListWishlistsRequest
	historyReq            *orchestratorv1.GetWishlistDraftRequest
	restoreReq            *orchestratorv1.RestoreWishlistDraftVersionRequest
	deleteWishlistReq     *orchestratorv1.DeleteWishlistRequest
	deletePrincipalReq    *orchestratorv1.DeletePrincipalDataRequest
	deletePrincipalReply  *orchestratorv1.DeletePrincipalDataReply
	revokeConsentReq      *orchestratorv1.RevokeSensitiveConsentRequest
	getGlobalHealthReq    *orchestratorv1.GetGlobalHealthPrerequisiteStateRequest
	submitGlobalHealthReq *orchestratorv1.SubmitGlobalHealthPrerequisiteAnswerRequest
	watchReq              *orchestratorv1.WatchRunRequest
	watchEvents           []*orchestratorv1.RunEvent
	watchDelay            time.Duration
	cancelReply           *orchestratorv1.RunReceiptReply
	getReply              *orchestratorv1.RunViewReply
	getWishlistDraftReply *orchestratorv1.WishlistDraftReply
	listWishlistsReply    *orchestratorv1.ListWishlistsReply
	historyReply          *orchestratorv1.WishlistHistoryReply
	submitMeta            metadata.MD
	resumeMeta            metadata.MD
	getMeta               metadata.MD
	cancelMeta            metadata.MD
	watchMeta             metadata.MD
	sessionMeta           metadata.MD
}

func (f *fakeRunClient) SubmitRun(
	ctx context.Context,
	req *orchestratorv1.SubmitRunRequest,
	_ ...grpc.CallOption,
) (*orchestratorv1.RunReceiptReply, error) {
	f.submitReq = req
	f.submitMeta, _ = metadata.FromOutgoingContext(ctx)
	if f.submitReply != nil {
		return f.submitReply, nil
	}
	return &orchestratorv1.RunReceiptReply{
		Accepted:  true,
		RunId:     "00000000-0000-0000-0000-000000000001",
		SessionId: "00000000-0000-0000-0000-000000000002",
		State:     orchestratorv1.RunState_QUEUED,
		Stage:     "INTAKE",
	}, nil
}

func (f *fakeRunClient) ResumeRun(
	ctx context.Context,
	req *orchestratorv1.ResumeRunRequest,
	_ ...grpc.CallOption,
) (*orchestratorv1.RunReceiptReply, error) {
	f.resumeReq = req
	f.resumeKeys = append(f.resumeKeys, req.GetIdempotencyKey())
	f.resumeMeta, _ = metadata.FromOutgoingContext(ctx)
	return &orchestratorv1.RunReceiptReply{
		Accepted:  true,
		RunId:     req.RunId,
		SessionId: "00000000-0000-0000-0000-000000000002",
		State:     orchestratorv1.RunState_QUEUED,
		Stage:     "PROFILE_CONFIRMED",
	}, nil
}

func (f *fakeRunClient) ConfirmRunHandoff(
	ctx context.Context,
	req *orchestratorv1.ConfirmRunHandoffRequest,
	_ ...grpc.CallOption,
) (*orchestratorv1.ConfirmRunHandoffReply, error) {
	f.handoffReq = req
	f.handoffMeta, _ = metadata.FromOutgoingContext(ctx)
	if f.handoffReply != nil {
		return f.handoffReply, nil
	}
	return &orchestratorv1.ConfirmRunHandoffReply{
		HandoffId: req.GetHandoffId(),
		SessionId: "00000000-0000-0000-0000-000000000002",
		RunId:     "00000000-0000-0000-0000-000000000005",
		TaskKind:  "REVISE_PLAN",
		Status:    "QUEUED",
	}, nil
}

func (f *fakeRunClient) GetRun(
	ctx context.Context,
	req *orchestratorv1.GetRunRequest,
	_ ...grpc.CallOption,
) (*orchestratorv1.RunViewReply, error) {
	f.getReq = req
	f.getMeta, _ = metadata.FromOutgoingContext(ctx)
	if f.getReply != nil {
		return f.getReply, nil
	}
	return &orchestratorv1.RunViewReply{
		RunId:        req.GetRunId(),
		SessionId:    "00000000-0000-0000-0000-000000000002",
		State:        orchestratorv1.RunState_WAITING_HITL,
		Stage:        "PROFILE_CONFIRM",
		StateVersion: 3,
		ReleaseId:    "rel_legacy_v1",
		CurrentInterrupt: &orchestratorv1.InterruptView{
			InterruptId:    "00000000-0000-0000-0000-000000000003",
			Kind:           "PROFILE_CONFIRM",
			State:          "OPEN",
			ProfileVersion: "00000000-0000-0000-0000-000000000004",
		},
		ResultPreview: &orchestratorv1.AlgorithmPreview{
			ResultKind: "ALGORITHM_PREVIEW",
		},
		ExpiresAt: timestamppb.Now(),
	}, nil
}

func (f *fakeRunClient) CancelRun(
	ctx context.Context,
	req *orchestratorv1.CancelRunRequest,
	_ ...grpc.CallOption,
) (*orchestratorv1.RunReceiptReply, error) {
	f.cancelReq = req
	f.cancelMeta, _ = metadata.FromOutgoingContext(ctx)
	if f.cancelReply != nil {
		return f.cancelReply, nil
	}
	return &orchestratorv1.RunReceiptReply{
		Accepted:  true,
		RunId:     req.GetRunId(),
		SessionId: "00000000-0000-0000-0000-000000000002",
		State:     orchestratorv1.RunState_CANCELLED,
		Stage:     "CANCELLED",
	}, nil
}

func (f *fakeRunClient) WatchRun(
	ctx context.Context,
	req *orchestratorv1.WatchRunRequest,
	_ ...grpc.CallOption,
) (runEventStream, error) {
	f.watchReq = req
	f.watchMeta, _ = metadata.FromOutgoingContext(ctx)
	return &fakeRunEventStream{
		events: f.watchEvents,
		delay:  f.watchDelay,
	}, nil
}

func (f *fakeRunClient) ListSessions(
	ctx context.Context,
	req *orchestratorv1.ListSessionsRequest,
	_ ...grpc.CallOption,
) (*orchestratorv1.ListSessionsReply, error) {
	f.listReq = req
	f.sessionMeta, _ = metadata.FromOutgoingContext(ctx)
	return &orchestratorv1.ListSessionsReply{
		Sessions: []*orchestratorv1.ChatSessionSummary{
			{
				SessionId: "00000000-0000-0000-0000-000000000002",
				Title:     "物理类 612 分志愿方案",
			},
		},
	}, nil
}

func (f *fakeRunClient) GetSession(
	ctx context.Context,
	req *orchestratorv1.GetSessionRequest,
	_ ...grpc.CallOption,
) (*orchestratorv1.ChatSessionReply, error) {
	f.sessionReq = req
	f.sessionMeta, _ = metadata.FromOutgoingContext(ctx)
	return &orchestratorv1.ChatSessionReply{
		Summary: &orchestratorv1.ChatSessionSummary{
			SessionId: req.GetSessionId(),
			Title:     "物理类 612 分志愿方案",
		},
		Messages: []*orchestratorv1.ChatMessageView{
			{
				MessageId: "00000000-0000-0000-0000-000000000004",
				Role:      "USER",
				Kind:      "TEXT",
				Content:   "不要武汉",
			},
		},
	}, nil
}

func (f *fakeRunClient) SubmitConversationMessage(
	ctx context.Context,
	req *orchestratorv1.SubmitConversationMessageRequest,
	_ ...grpc.CallOption,
) (*orchestratorv1.SubmitConversationMessageReply, error) {
	f.messageCalls++
	f.messageReq = req
	f.sessionMeta, _ = metadata.FromOutgoingContext(ctx)
	if len(f.messageErrors) > 0 {
		err := f.messageErrors[0]
		f.messageErrors = f.messageErrors[1:]
		return nil, err
	}
	return &orchestratorv1.SubmitConversationMessageReply{
		SessionId:        req.GetSessionId(),
		RunId:            "00000000-0000-0000-0000-000000000005",
		TaskKind:         "REVISE_PLAN",
		Status:           "accepted",
		AssistantMessage: "已收到筛选条件",
	}, nil
}

func (f *fakeRunClient) GetWishlistDraft(
	ctx context.Context,
	req *orchestratorv1.GetWishlistDraftRequest,
	_ ...grpc.CallOption,
) (*orchestratorv1.WishlistDraftReply, error) {
	f.sessionMeta, _ = metadata.FromOutgoingContext(ctx)
	if f.getWishlistDraftReply != nil {
		return f.getWishlistDraftReply, nil
	}
	return &orchestratorv1.WishlistDraftReply{
		Draft: &orchestratorv1.WishlistDraft{
			ResultVersion: req.GetResultVersion(),
			DraftVersion:  1,
		},
	}, nil
}

func (f *fakeRunClient) SaveWishlistDraft(
	ctx context.Context,
	req *orchestratorv1.SaveWishlistDraftRequest,
	_ ...grpc.CallOption,
) (*orchestratorv1.WishlistDraftReply, error) {
	f.draftReq = req
	f.sessionMeta, _ = metadata.FromOutgoingContext(ctx)
	return &orchestratorv1.WishlistDraftReply{
		Draft: &orchestratorv1.WishlistDraft{
			ResultVersion: req.GetResultVersion(),
			DraftVersion:  req.GetExpectedVersion() + 1,
			Groups:        req.GetGroups(),
		},
	}, nil
}

func (f *fakeRunClient) PreviewWishlistDraftRisk(
	ctx context.Context,
	req *orchestratorv1.PreviewWishlistDraftRiskRequest,
	_ ...grpc.CallOption,
) (*orchestratorv1.WishlistDraftRiskPreviewReply, error) {
	f.previewDraftReq = req
	f.sessionMeta, _ = metadata.FromOutgoingContext(ctx)
	return &orchestratorv1.WishlistDraftRiskPreviewReply{
		Risk: &orchestratorv1.WishlistDraftRisk{
			GroupCount:      1,
			SafeGuardCount:  0,
			SafeGuardTarget: 9,
			SlipRate:        0.25,
		},
		RequiresConfirmation: true,
		WarningCodes:         []string{"SAFE_GUARD_SHORTFALL"},
	}, nil
}

func (f *fakeRunClient) ListWishlists(
	ctx context.Context,
	req *orchestratorv1.ListWishlistsRequest,
	_ ...grpc.CallOption,
) (*orchestratorv1.ListWishlistsReply, error) {
	f.listWishlistsReq = req
	f.sessionMeta, _ = metadata.FromOutgoingContext(ctx)
	if f.listWishlistsReply != nil {
		return f.listWishlistsReply, nil
	}
	return &orchestratorv1.ListWishlistsReply{
		Wishlists: []*orchestratorv1.WishlistSummary{
			{
				ResultVersion: "00000000-0000-0000-0000-000000000010",
				DraftVersion:  2,
				Status:        "CURRENT",
			},
		},
	}, nil
}

func (f *fakeRunClient) ListWishlistHistory(
	ctx context.Context,
	req *orchestratorv1.GetWishlistDraftRequest,
	_ ...grpc.CallOption,
) (*orchestratorv1.WishlistHistoryReply, error) {
	f.historyReq = req
	f.sessionMeta, _ = metadata.FromOutgoingContext(ctx)
	if f.historyReply != nil {
		return f.historyReply, nil
	}
	return &orchestratorv1.WishlistHistoryReply{
		Drafts: []*orchestratorv1.WishlistDraft{
			{
				ResultVersion: req.GetResultVersion(),
				DraftVersion:  2,
			},
			{
				ResultVersion: req.GetResultVersion(),
				DraftVersion:  1,
			},
		},
	}, nil
}

func (f *fakeRunClient) RestoreWishlistDraftVersion(
	ctx context.Context,
	req *orchestratorv1.RestoreWishlistDraftVersionRequest,
	_ ...grpc.CallOption,
) (*orchestratorv1.WishlistDraftReply, error) {
	f.restoreReq = req
	f.sessionMeta, _ = metadata.FromOutgoingContext(ctx)
	return &orchestratorv1.WishlistDraftReply{
		Draft: &orchestratorv1.WishlistDraft{
			ResultVersion: req.GetResultVersion(),
			DraftVersion:  3,
		},
	}, nil
}

func (f *fakeRunClient) DeleteWishlist(
	ctx context.Context,
	req *orchestratorv1.DeleteWishlistRequest,
	_ ...grpc.CallOption,
) (*orchestratorv1.DeleteWishlistReply, error) {
	f.deleteWishlistReq = req
	f.sessionMeta, _ = metadata.FromOutgoingContext(ctx)
	return &orchestratorv1.DeleteWishlistReply{
		Deleted:   true,
		RequestId: req.GetRequestId(),
	}, nil
}

func (f *fakeRunClient) DeletePrincipalData(
	ctx context.Context,
	req *orchestratorv1.DeletePrincipalDataRequest,
	_ ...grpc.CallOption,
) (*orchestratorv1.DeletePrincipalDataReply, error) {
	f.deletePrincipalReq = req
	f.sessionMeta, _ = metadata.FromOutgoingContext(ctx)
	if f.deletePrincipalReply != nil {
		return f.deletePrincipalReply, nil
	}
	return &orchestratorv1.DeletePrincipalDataReply{
		Accepted: true,
		Status:   "DELETION_COMPLETED",
	}, nil
}

func (f *fakeRunClient) RevokeSensitiveConsent(
	ctx context.Context,
	req *orchestratorv1.RevokeSensitiveConsentRequest,
	_ ...grpc.CallOption,
) (*orchestratorv1.RevokeSensitiveConsentReply, error) {
	f.revokeConsentReq = req
	f.sessionMeta, _ = metadata.FromOutgoingContext(ctx)
	return &orchestratorv1.RevokeSensitiveConsentReply{
		RevokedCount: 1,
	}, nil
}

func (f *fakeRunClient) GrantSensitiveConsent(
	context.Context,
	*orchestratorv1.GrantSensitiveConsentRequest,
	...grpc.CallOption,
) (*orchestratorv1.GrantSensitiveConsentReply, error) {
	return &orchestratorv1.GrantSensitiveConsentReply{
		PolicyVersion: "m5b-consent-v1",
	}, nil
}

func (f *fakeRunClient) GetGlobalHealthPrerequisiteState(
	ctx context.Context,
	req *orchestratorv1.GetGlobalHealthPrerequisiteStateRequest,
	_ ...grpc.CallOption,
) (*orchestratorv1.GlobalHealthPrerequisiteView, error) {
	f.getGlobalHealthReq = req
	f.sessionMeta, _ = metadata.FromOutgoingContext(ctx)
	return &orchestratorv1.GlobalHealthPrerequisiteView{
		State:           "UNCONFIRMED",
		QuestionVersion: "global-health-v1",
		PolicyAvailable: true,
		Question: &orchestratorv1.GlobalHealthPrerequisiteQuestionView{
			QuestionVersion: "global-health-v1",
			Options:         []string{"没有", "有", "不确定"},
		},
	}, nil
}

func (f *fakeRunClient) SubmitGlobalHealthPrerequisiteAnswer(
	ctx context.Context,
	req *orchestratorv1.SubmitGlobalHealthPrerequisiteAnswerRequest,
	_ ...grpc.CallOption,
) (*orchestratorv1.GlobalHealthPrerequisiteView, error) {
	f.submitGlobalHealthReq = req
	f.sessionMeta, _ = metadata.FromOutgoingContext(ctx)
	state := "STOPPED"
	if req.GetAnswer() == "NONE" {
		state = "CONFIRMED_NONE"
	} else if req.GetAnswer() == "CLEAR" {
		state = "UNCONFIRMED"
	}
	return &orchestratorv1.GlobalHealthPrerequisiteView{
		State:           state,
		QuestionVersion: "global-health-v1",
		PolicyAvailable: true,
	}, nil
}

func trustedContext(principal string) context.Context {
	return metadata.NewIncomingContext(
		context.Background(),
		metadata.Pairs("x-principal-id", principal),
	)
}

func TestCreatePlanUsesRunLifecycleSubmit(t *testing.T) {
	client := &fakeRunClient{}
	svc := newServiceWithIdentity(client, testIdentity{}, AuthOptions{})
	ctx := trustedContext("principal-a")

	reply, err := svc.CreatePlan(ctx, &gatewayv1.CreatePlanRequest{
		UserText: `{
			"task_kind":"GENERATE_PLAN",
			"session_id":"session-1",
			"profile_input":{
				"province":"湖南",
				"application_year":2025,
				"category":"物理类",
				"batch":"本科批",
				"score":600,
				"subjects":["物理","化学","生物"],
				"interests":["物理学"],
				"required_major_names":["物理学"]
			},
			"pending_eligibility_target":{
				"university_code":"1001",
				"university_name":"北京工业大学",
				"major_group":"203",
				"school_id":"school-1001"
			},
			"idempotency_key":"gateway-submit"
		}`,
	})
	if err != nil {
		t.Fatal(err)
	}
	if client.submitReq == nil {
		t.Fatal("CreatePlan 未调用提交命令")
	}
	if client.submitReq.GetProfileInput().GetCategory() != "物理类" {
		t.Fatalf("category = %q", client.submitReq.GetProfileInput().GetCategory())
	}
	if client.submitReq.GetAccountExamContext().GetApplicationYear() != 2025 ||
		strings.Join(
			client.submitReq.GetAccountExamContext().GetSubjects(),
			"、",
		) != "物理、化学、生物" {
		t.Fatalf("account exam context = %v", client.submitReq.GetAccountExamContext())
	}
	if got := client.submitReq.GetProfileInput().GetRequiredMajorNames(); len(got) != 1 || got[0] != "物理学" {
		t.Fatalf("required_major_names = %v", got)
	}
	if got := client.submitReq.GetPendingEligibilityTarget(); got == nil ||
		got.GetUniversityCode() != "1001" ||
		got.GetUniversityName() != "北京工业大学" ||
		got.GetMajorGroup() != "203" ||
		got.GetSchoolId() != "school-1001" {
		t.Fatalf("pending_eligibility_target = %v", got)
	}
	if client.submitReq.GetSessionId() != "session-1" {
		t.Fatalf(
			"session_id = %q, want session-1",
			client.submitReq.GetSessionId(),
		)
	}
	if got := client.submitMeta.Get("x-principal-id"); len(got) != 1 || got[0] != "principal-a" {
		t.Fatalf("principal metadata = %v", got)
	}
	if reply.GetSessionId() != client.submitReq.GetTrace().GetSessionId() &&
		reply.GetSessionId() != "00000000-0000-0000-0000-000000000002" {
		t.Fatalf("session_id = %q", reply.GetSessionId())
	}
	if reply.GetStatus() == "" {
		t.Fatal("CreatePlan 未返回状态")
	}
}

func TestSubmitConversationMessageRetriesTransientEOF(t *testing.T) {
	client := &fakeRunClient{
		messageErrors: []error{
			status.Error(
				codes.Unavailable,
				"error reading from server: EOF",
			),
		},
	}
	svc := newServiceWithIdentity(
		client,
		testIdentity{},
		AuthOptions{},
	)

	reply, err := svc.SubmitConversationMessage(
		trustedContext("principal-conversation-retry"),
		&gatewayv1.SubmitConversationMessageRequest{
			SessionId:           "00000000-0000-0000-0000-000000000002",
			ParentResultVersion: "00000000-0000-0000-0000-000000000006",
			MessageText:         "为什么没有北京工业大学？",
			IdempotencyKey:      "conversation-eof-retry",
		},
	)

	if err != nil {
		t.Fatalf("SubmitConversationMessage returned error: %v", err)
	}
	if client.messageCalls != 2 {
		t.Fatalf(
			"message calls = %d, want 2",
			client.messageCalls,
		)
	}
	if reply.GetRunId() == "" {
		t.Fatalf("missing run id reply: %v", reply)
	}
	if client.messageReq.GetIdempotencyKey() != "conversation-eof-retry" ||
		client.messageReq.GetMessageText() != "为什么没有北京工业大学？" {
		t.Fatalf("retry changed request: %v", client.messageReq)
	}
}

func TestSaveWishlistDraftPreservesPrincipalAndGroups(t *testing.T) {
	client := &fakeRunClient{}
	svc := NewService(client)
	ctx := trustedContext("principal-draft")

	reply, err := svc.SaveWishlistDraft(
		ctx,
		&gatewayv1.SaveWishlistDraftRequest{
			ResultVersion:   "00000000-0000-0000-0000-000000000010",
			ExpectedVersion: 2,
			IdempotencyKey:  "draft-save-1",
			Groups: []*orchestratorv1.WishlistDraftGroup{
				{
					UniversityCode: "1001",
					MajorGroup:     "03",
					MajorCodes:     []string{"080901", "080902"},
				},
			},
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	if client.draftReq.GetResultVersion() != "00000000-0000-0000-0000-000000000010" {
		t.Fatalf("result_version = %q", client.draftReq.GetResultVersion())
	}
	if client.draftReq.GetExpectedVersion() != 2 {
		t.Fatalf("expected_version = %d", client.draftReq.GetExpectedVersion())
	}
	if got := client.draftReq.Groups[0].GetMajorCodes(); len(got) != 2 || got[0] != "080901" {
		t.Fatalf("major_codes = %v", got)
	}
	if got := client.sessionMeta.Get("x-principal-id"); len(got) != 1 || got[0] != "principal-draft" {
		t.Fatalf("principal metadata = %v", got)
	}
	if reply.GetDraft().GetDraftVersion() != 3 {
		t.Fatalf("draft_version = %d", reply.GetDraft().GetDraftVersion())
	}
}

func TestPreviewWishlistDraftRiskPreservesPrincipalAndGroups(t *testing.T) {
	client := &fakeRunClient{}
	svc := NewService(client)
	ctx := trustedContext("principal-preview")

	reply, err := svc.PreviewWishlistDraftRisk(
		ctx,
		&gatewayv1.PreviewWishlistDraftRiskRequest{
			ResultVersion: "00000000-0000-0000-0000-000000000010",
			Groups: []*orchestratorv1.WishlistDraftGroup{
				{
					UniversityCode: "1001",
					MajorGroup:     "03",
					MajorCodes:     []string{"080901", "080902"},
				},
			},
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	if client.previewDraftReq.GetResultVersion() != "00000000-0000-0000-0000-000000000010" {
		t.Fatalf(
			"result_version = %q",
			client.previewDraftReq.GetResultVersion(),
		)
	}
	if got := client.previewDraftReq.Groups[0].GetMajorCodes(); len(got) != 2 ||
		got[0] != "080901" {
		t.Fatalf("major_codes = %v", got)
	}
	if got := client.sessionMeta.Get("x-principal-id"); len(got) != 1 ||
		got[0] != "principal-preview" {
		t.Fatalf("principal metadata = %v", got)
	}
	if !reply.GetRequiresConfirmation() ||
		len(reply.GetWarningCodes()) != 1 {
		t.Fatalf("preview reply = %#v", reply)
	}
}

func TestCreatePolicyQueryUsesTypedPolicyInput(t *testing.T) {
	client := &fakeRunClient{}
	svc := newServiceWithIdentity(client, testIdentity{}, AuthOptions{})
	ctx := trustedContext("principal-policy")

	reply, err := svc.CreatePolicyQuery(
		ctx,
		&gatewayv1.CreatePolicyQueryRequest{
			QueryText:       "转专业政策是什么？",
			Province:        "湖南",
			ApplicationYear: 2025,
			Category:        "物理类",
			Batch:           "本科批",
			SchoolIds:       []string{"1001"},
			DocumentTypes:   []string{"charter"},
			Mode:            "keyword",
			IdempotencyKey:  "policy-query-submit",
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	if client.submitReq.GetTaskKind() != orchestratorv1.TaskKind_POLICY_QA {
		t.Fatalf("task_kind = %v", client.submitReq.GetTaskKind())
	}
	if client.submitReq.GetPolicyInput().GetQueryText() != "转专业政策是什么？" {
		t.Fatalf("query_text = %q", client.submitReq.GetPolicyInput().GetQueryText())
	}
	if client.submitReq.GetPolicyInput().GetApplicationYear() != 2025 ||
		client.submitReq.GetPolicyInput().GetCategory() != "物理类" {
		t.Fatalf("policy exam scope = %v", client.submitReq.GetPolicyInput())
	}
	if got := client.submitMeta.Get("x-principal-id"); len(got) != 1 || got[0] != "principal-policy" {
		t.Fatalf("principal metadata = %v", got)
	}
	if reply.GetRunId() == "" {
		t.Fatal("CreatePolicyQuery 未返回 run_id")
	}
}

func TestCreatePlanRequiresAccountExamContext(t *testing.T) {
	client := &fakeRunClient{}
	accountID := "00000000-0000-0000-0000-000000000101"
	identity := &fakeIdentity{
		resolved: AuthenticatedAccount{AccountID: accountID},
		account: AuthenticatedAccount{
			AccountID: accountID,
			Username:  "candidate",
			Nickname:  "考生",
		},
	}
	svc := newServiceWithIdentity(client, identity, AuthOptions{})
	_, err := svc.CreatePlan(
		trustedContext(accountID),
		&gatewayv1.CreatePlanRequest{
			UserText: `{
				"task_kind":"GENERATE_PLAN",
				"profile_input":{"province":"湖南","score":600},
				"idempotency_key":"missing-exam-context"
			}`,
		},
	)
	if status.Code(err) != codes.FailedPrecondition ||
		status.Convert(err).Message() != "ACCOUNT_EXAM_CONTEXT_REQUIRED" {
		t.Fatalf("error = %v", err)
	}
	if client.submitReq != nil {
		t.Fatal("missing exam context reached orchestrator")
	}
	_, err = svc.CreatePolicyQuery(
		trustedContext(accountID),
		&gatewayv1.CreatePolicyQueryRequest{
			QueryText:      "北京工业大学招生章程有哪些要求？",
			IdempotencyKey: "missing-exam-policy-context",
		},
	)
	if status.Code(err) != codes.FailedPrecondition ||
		status.Convert(err).Message() != "ACCOUNT_EXAM_CONTEXT_REQUIRED" {
		t.Fatalf("policy error = %v", err)
	}
}

func TestCreatePolicyQueryReturnsInterruptedForClarification(t *testing.T) {
	client := &fakeRunClient{
		submitReply: &orchestratorv1.RunReceiptReply{
			Accepted:     true,
			RunId:        "00000000-0000-0000-0000-000000000011",
			SessionId:    "00000000-0000-0000-0000-000000000012",
			State:        orchestratorv1.RunState_WAITING_HITL,
			Stage:        "READONLY_INQUIRY_CLARIFY",
			StateVersion: 2,
		},
	}
	svc := newServiceWithIdentity(client, testIdentity{}, AuthOptions{})
	ctx := trustedContext("principal-policy")

	reply, err := svc.CreatePolicyQuery(
		ctx,
		&gatewayv1.CreatePolicyQueryRequest{
			QueryText:      "北京工业大学招生章程有哪些要求？",
			SchoolIds:      []string{"30"},
			IdempotencyKey: "policy-clarify-submit",
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	if reply.GetStatus() != "interrupted" {
		t.Fatalf("status = %q", reply.GetStatus())
	}
}

func TestConfirmRunHandoffForwardsPrincipalAndIdempotency(t *testing.T) {
	client := &fakeRunClient{}
	svc := NewService(client)
	ctx := trustedContext("principal-handoff")

	reply, err := svc.ConfirmRunHandoff(
		ctx,
		&gatewayv1.ConfirmRunHandoffRequest{
			HandoffId:      "00000000-0000-0000-0000-000000000010",
			IdempotencyKey: "handoff-confirm-1",
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	if client.handoffReq.GetHandoffId() != "00000000-0000-0000-0000-000000000010" ||
		client.handoffReq.GetIdempotencyKey() != "handoff-confirm-1" {
		t.Fatalf("handoff request = %v", client.handoffReq)
	}
	if got := client.handoffMeta.Get("x-principal-id"); len(got) != 1 ||
		got[0] != "principal-handoff" {
		t.Fatalf("principal metadata = %v", got)
	}
	if reply.GetRunId() != "00000000-0000-0000-0000-000000000005" ||
		reply.GetTaskKind() != "REVISE_PLAN" {
		t.Fatalf("handoff reply = %v", reply)
	}
}

func TestConfirmProfileUsesRunLifecycleResume(t *testing.T) {
	client := &fakeRunClient{}
	svc := NewService(client)
	ctx := trustedContext("principal-a")

	_, err := svc.ConfirmProfile(ctx, &gatewayv1.ConfirmProfileRequest{
		SessionId: "00000000-0000-0000-0000-000000000002",
		ProfileJson: `{
			"run_id":"00000000-0000-0000-0000-000000000001",
			"interrupt_id":"00000000-0000-0000-0000-000000000003",
			"expected_state_version":4,
			"profile_version":"00000000-0000-0000-0000-000000000004",
			"idempotency_key":"gateway-confirm",
			"answer":{"type":"CONFIRM_PROFILE"}
		}`,
	})
	if err != nil {
		t.Fatal(err)
	}
	if client.resumeReq == nil {
		t.Fatal("ConfirmProfile 未调用 ResumeRun")
	}
	if client.resumeReq.GetProfileVersion() != "00000000-0000-0000-0000-000000000004" {
		t.Fatalf("profile_version = %q", client.resumeReq.GetProfileVersion())
	}
	if client.resumeReq.GetConfirmProfile() == nil {
		t.Fatal("ConfirmProfile 未传递强类型确认回答")
	}
	if got := client.resumeMeta.Get("x-principal-id"); len(got) != 1 || got[0] != "principal-a" {
		t.Fatalf("principal metadata = %v", got)
	}
}

func TestGlobalHealthPrerequisiteAPIsForwardPrincipal(
	t *testing.T,
) {
	client := &fakeRunClient{}
	svc := NewService(client)
	ctx := trustedContext("principal-health")

	state, err := svc.GetGlobalHealthPrerequisiteState(
		ctx,
		&orchestratorv1.GetGlobalHealthPrerequisiteStateRequest{},
	)
	if err != nil {
		t.Fatal(err)
	}
	if state.GetState() != "UNCONFIRMED" ||
		len(state.GetQuestion().GetOptions()) != 3 {
		t.Fatalf("state = %#v", state)
	}
	if got := client.sessionMeta.Get("x-principal-id"); len(got) != 1 ||
		got[0] != "principal-health" {
		t.Fatalf("principal metadata = %v", got)
	}

	updated, err := svc.SubmitGlobalHealthPrerequisiteAnswer(
		ctx,
		&orchestratorv1.SubmitGlobalHealthPrerequisiteAnswerRequest{
			Answer:         "UNSURE",
			IdempotencyKey: "health-answer-1",
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	if updated.GetState() != "STOPPED" {
		t.Fatalf("updated = %#v", updated)
	}
	if client.submitGlobalHealthReq.GetAnswer() != "UNSURE" ||
		client.submitGlobalHealthReq.GetIdempotencyKey() != "health-answer-1" {
		t.Fatalf("request = %#v", client.submitGlobalHealthReq)
	}

	cleared, err := svc.SubmitGlobalHealthPrerequisiteAnswer(
		ctx,
		&orchestratorv1.SubmitGlobalHealthPrerequisiteAnswerRequest{
			Answer:         "CLEAR",
			IdempotencyKey: "health-clear-1",
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	if cleared.GetState() != "UNCONFIRMED" ||
		client.submitGlobalHealthReq.GetAnswer() != "CLEAR" {
		t.Fatalf(
			"cleared = %#v, request = %#v",
			cleared,
			client.submitGlobalHealthReq,
		)
	}
}

func TestConfirmProfilePassesStructuredRegionAnswer(t *testing.T) {
	client := &fakeRunClient{}
	svc := NewService(client)
	ctx := trustedContext("principal-a")

	_, err := svc.ConfirmProfile(ctx, &gatewayv1.ConfirmProfileRequest{
		SessionId: "00000000-0000-0000-0000-000000000002",
		ProfileJson: `{
			"run_id":"00000000-0000-0000-0000-000000000001",
			"interrupt_id":"00000000-0000-0000-0000-000000000003",
			"expected_state_version":4,
			"profile_version":"00000000-0000-0000-0000-000000000004",
			"idempotency_key":"gateway-region-confirm",
			"answer":{
				"type":"SELECT_PROVINCES",
				"clarification_id":"region-clarification-1",
				"provinces":["北京","天津"],
				"selected_preset_ids":["north_china"],
				"region_catalog_version":"region-seven-v1",
				"cancel_region_restriction":false
			}
		}`,
	})
	if err != nil {
		t.Fatal(err)
	}
	answer := client.resumeReq.GetRegionAnswer()
	if answer == nil {
		t.Fatal("RegionAnswer 未透传")
	}
	if answer.GetClarificationId() != "region-clarification-1" {
		t.Fatalf("clarification_id = %q", answer.GetClarificationId())
	}
	if answer.GetCatalogVersion() != "region-seven-v1" {
		t.Fatalf("catalog_version = %q", answer.GetCatalogVersion())
	}
	if got := answer.GetPresetIds(); len(got) != 1 || got[0] != "north_china" {
		t.Fatalf("preset_ids = %v", got)
	}
}
