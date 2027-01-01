package gateway

import (
	"bytes"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	khttp "github.com/go-kratos/kratos/v2/transport/http"
	"google.golang.org/protobuf/types/known/timestamppb"

	gatewayv1 "github.com/choucisan/ai-gaokao-counselor/api/gateway/v1"
	orchestratorv1 "github.com/choucisan/ai-gaokao-counselor/api/orchestrator/v1"
)

type fakeRunEventStream struct {
	events []*orchestratorv1.RunEvent
	delay  time.Duration
	index  int
}

func (f *fakeRunEventStream) Recv() (*orchestratorv1.RunEvent, error) {
	if f.index >= len(f.events) {
		if f.delay > 0 {
			time.Sleep(f.delay)
		}
		return nil, io.EOF
	}
	event := f.events[f.index]
	f.index++
	return event, nil
}

func newGatewayHTTPServerWithOptions(
	t *testing.T,
	client runClient,
	options EventStreamOptions,
) *httptest.Server {
	t.Helper()
	server := khttp.NewServer()
	service := newServiceWithIdentity(client, testIdentity{}, AuthOptions{
		CookieSecure: false,
	})
	gatewayv1.RegisterGatewayHTTPServer(server, service)
	RegisterRunEventStream(server, service, options)
	ts := httptest.NewServer(server)
	t.Cleanup(ts.Close)
	return ts
}

func authenticateRequest(req *http.Request, principal string) {
	req.AddCookie(&http.Cookie{
		Name:  sessionCookieName,
		Value: "test:" + principal,
	})
	req.AddCookie(&http.Cookie{
		Name:  csrfCookieName,
		Value: "test-csrf",
	})
	req.Header.Set("X-CSRF-Token", "test-csrf")
}

func authenticateAdminRequest(req *http.Request, employeeID string) {
	req.AddCookie(&http.Cookie{
		Name:  employeeSessionCookieName,
		Value: "test:" + employeeID,
	})
	req.AddCookie(&http.Cookie{
		Name:  employeeCSRFCookieName,
		Value: "test-admin-csrf",
	})
	req.Header.Set("X-CSRF-Token", "test-admin-csrf")
}

func newGatewayHTTPServer(t *testing.T, client runClient) *httptest.Server {
	return newGatewayHTTPServerWithOptions(t, client, EventStreamOptions{
		HeartbeatInterval: time.Hour,
	})
}

func TestNaturalLanguageCreateAndResumeThroughHTTP(t *testing.T) {
	client := &fakeRunClient{}
	ts := newGatewayHTTPServer(t, client)
	for _, test := range []struct{ path, body string }{
		{"/v1/plans", `{"naturalLanguageInput":{"text":"湖南物理类 580 分，物化生"},"idempotencyKey":"intake-http"}`},
		{"/v1/runs/run-intake:resume", `{"interruptId":"interrupt-1","expectedStateVersion":"3","profileVersion":"profile-1","idempotencyKey":"answer-http","naturalLanguageAnswer":{"text":"改为 590 分"}}`},
	} {
		req, err := http.NewRequest(http.MethodPost, ts.URL+test.path, strings.NewReader(test.body))
		if err != nil {
			t.Fatal(err)
		}
		req.Header.Set("Content-Type", "application/json")
		authenticateRequest(req, "principal-intake")
		resp, err := http.DefaultClient.Do(req)
		if err != nil {
			t.Fatal(err)
		}
		body, _ := io.ReadAll(resp.Body)
		resp.Body.Close()
		if resp.StatusCode != http.StatusOK {
			t.Fatalf("status=%d body=%s", resp.StatusCode, body)
		}
	}
	if client.submitReq.GetNaturalLanguageInput().GetText() != "湖南物理类 580 分，物化生" || client.submitReq.GetProfileInput() != nil {
		t.Fatalf("类型化创建未正确转发: %v", client.submitReq)
	}
	if client.resumeReq.GetNaturalLanguageAnswer().GetText() != "改为 590 分" || client.resumeReq.GetRunId() != "run-intake" {
		t.Fatalf("类型化恢复未正确转发: %v", client.resumeReq)
	}
}

func TestCreatePlanReturnsRunIDThroughHTTP(t *testing.T) {
	client := &fakeRunClient{}
	ts := newGatewayHTTPServer(t, client)
	body := []byte(`{
		"user_text":"{\"task_kind\":\"GENERATE_PLAN\",\"profile_input\":{\"province\":\"湖南\",\"application_year\":2025,\"category\":\"物理类\",\"batch\":\"本科批\",\"score\":600,\"subjects\":[\"物理\",\"化学\",\"生物\"]},\"idempotency_key\":\"gateway-http-submit\"}"
	}`)
	req, err := http.NewRequest(http.MethodPost, ts.URL+"/v1/plans", bytes.NewReader(body))
	if err != nil {
		t.Fatal(err)
	}
	req.Header.Set("Content-Type", "application/json")
	authenticateRequest(req, "principal-a")

	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		t.Fatalf("status = %d", resp.StatusCode)
	}
	var got map[string]any
	if err := json.NewDecoder(resp.Body).Decode(&got); err != nil {
		t.Fatal(err)
	}
	if got["runId"] != "00000000-0000-0000-0000-000000000001" {
		t.Fatalf("runId = %#v", got["runId"])
	}
}

func TestGlobalHealthPrerequisiteAPIThroughHTTP(t *testing.T) {
	client := &fakeRunClient{}
	ts := newGatewayHTTPServer(t, client)

	request, err := http.NewRequest(
		http.MethodGet,
		ts.URL+"/v1/account/global-health-prerequisite",
		nil,
	)
	if err != nil {
		t.Fatal(err)
	}
	authenticateRequest(request, "principal-health-http")
	response, err := http.DefaultClient.Do(request)
	if err != nil {
		t.Fatal(err)
	}
	body, _ := io.ReadAll(response.Body)
	response.Body.Close()
	if response.StatusCode != http.StatusOK ||
		!strings.Contains(string(body), `"state":"UNCONFIRMED"`) {
		t.Fatalf("status=%d body=%s", response.StatusCode, body)
	}

	request, err = http.NewRequest(
		http.MethodPost,
		ts.URL+"/v1/account/global-health-prerequisite:answer",
		strings.NewReader(
			`{"answer":"UNSURE","idempotencyKey":"health-http-1"}`,
		),
	)
	if err != nil {
		t.Fatal(err)
	}
	request.Header.Set("Content-Type", "application/json")
	authenticateRequest(request, "principal-health-http")
	response, err = http.DefaultClient.Do(request)
	if err != nil {
		t.Fatal(err)
	}
	body, _ = io.ReadAll(response.Body)
	response.Body.Close()
	if response.StatusCode != http.StatusOK ||
		!strings.Contains(string(body), `"state":"STOPPED"`) {
		t.Fatalf("status=%d body=%s", response.StatusCode, body)
	}
	if client.submitGlobalHealthReq.GetAnswer() != "UNSURE" ||
		client.submitGlobalHealthReq.GetIdempotencyKey() !=
			"health-http-1" {
		t.Fatalf(
			"submit request = %#v",
			client.submitGlobalHealthReq,
		)
	}

	request, err = http.NewRequest(
		http.MethodPost,
		ts.URL+"/v1/account/global-health-prerequisite:answer",
		strings.NewReader(
			`{"answer":"CLEAR","idempotencyKey":"health-http-clear"}`,
		),
	)
	if err != nil {
		t.Fatal(err)
	}
	request.Header.Set("Content-Type", "application/json")
	authenticateRequest(request, "principal-health-http")
	response, err = http.DefaultClient.Do(request)
	if err != nil {
		t.Fatal(err)
	}
	body, _ = io.ReadAll(response.Body)
	response.Body.Close()
	if response.StatusCode != http.StatusOK ||
		!strings.Contains(string(body), `"state":"UNCONFIRMED"`) {
		t.Fatalf("clear status=%d body=%s", response.StatusCode, body)
	}
	if client.submitGlobalHealthReq.GetAnswer() != "CLEAR" {
		t.Fatalf(
			"clear request = %#v",
			client.submitGlobalHealthReq,
		)
	}
}

func TestGlobalHealthPrerequisiteResumeThroughHTTP(t *testing.T) {
	client := &fakeRunClient{}
	ts := newGatewayHTTPServer(t, client)

	request, err := http.NewRequest(
		http.MethodPost,
		ts.URL+"/v1/runs/run-health:resume",
		strings.NewReader(`{
			"interrupt_id":"health-interrupt-1",
			"expected_state_version":"4",
			"profile_version":"profile-1",
			"idempotency_key":"health-resume-http",
			"global_health_prerequisite_answer":{"answer":"UNSURE"}
		}`),
	)
	if err != nil {
		t.Fatal(err)
	}
	request.Header.Set("Content-Type", "application/json")
	authenticateRequest(request, "principal-health-resume")
	response, err := http.DefaultClient.Do(request)
	if err != nil {
		t.Fatal(err)
	}
	response.Body.Close()
	if response.StatusCode != http.StatusOK {
		t.Fatalf("status=%d", response.StatusCode)
	}
	if client.resumeReq.GetGlobalHealthPrerequisiteAnswer().GetAnswer() !=
		"UNSURE" {
		t.Fatalf("resume request = %#v", client.resumeReq)
	}
}

func TestGetRunReturnsPersonalizedContentBlockMarkerThroughHTTP(
	t *testing.T,
) {
	client := &fakeRunClient{
		getReply: &orchestratorv1.RunViewReply{
			RunId:                          "run-history",
			SessionId:                      "session-history",
			State:                          orchestratorv1.RunState_SUCCEEDED,
			Stage:                          "FORMAL_READY",
			PersonalizedContentBlocked:     true,
			PersonalizedContentBlockReason: "GLOBAL_HEALTH_PREREQUISITE_STOPPED",
		},
	}
	ts := newGatewayHTTPServer(t, client)

	request, err := http.NewRequest(
		http.MethodGet,
		ts.URL+"/v1/runs/run-history",
		nil,
	)
	if err != nil {
		t.Fatal(err)
	}
	authenticateRequest(request, "principal-health-history")
	response, err := http.DefaultClient.Do(request)
	if err != nil {
		t.Fatal(err)
	}
	body, _ := io.ReadAll(response.Body)
	response.Body.Close()
	if response.StatusCode != http.StatusOK {
		t.Fatalf("status=%d body=%s", response.StatusCode, body)
	}
	if !strings.Contains(
		string(body),
		`"personalizedContentBlocked":true`,
	) || !strings.Contains(
		string(body),
		`"personalizedContentBlockReason":"GLOBAL_HEALTH_PREREQUISITE_STOPPED"`,
	) {
		t.Fatalf("body=%s", body)
	}
	var payload map[string]any
	if err := json.Unmarshal(body, &payload); err != nil {
		t.Fatal(err)
	}
	if payload["formalResult"] != nil {
		t.Fatalf("blocked run leaked formalResult: %s", body)
	}
}

func TestWishlistReadsReturnPersonalizedContentBlockMarkersThroughHTTP(
	t *testing.T,
) {
	reason := "GLOBAL_HEALTH_PREREQUISITE_STOPPED"
	client := &fakeRunClient{
		getWishlistDraftReply: &orchestratorv1.WishlistDraftReply{
			PersonalizedContentBlocked:     true,
			PersonalizedContentBlockReason: reason,
		},
		listWishlistsReply: &orchestratorv1.ListWishlistsReply{
			PersonalizedContentBlocked:     true,
			PersonalizedContentBlockReason: reason,
		},
		historyReply: &orchestratorv1.WishlistHistoryReply{
			PersonalizedContentBlocked:     true,
			PersonalizedContentBlockReason: reason,
		},
	}
	ts := newGatewayHTTPServer(t, client)

	for _, path := range []string{
		"/v1/wishlists?limit=20",
		"/v1/results/result-1/wishlist-draft",
		"/v1/results/result-1/wishlist-history",
	} {
		request, err := http.NewRequest(
			http.MethodGet,
			ts.URL+path,
			nil,
		)
		if err != nil {
			t.Fatal(err)
		}
		authenticateRequest(request, "principal-health-wishlist")
		response, err := http.DefaultClient.Do(request)
		if err != nil {
			t.Fatal(err)
		}
		body, _ := io.ReadAll(response.Body)
		response.Body.Close()
		if response.StatusCode != http.StatusOK {
			t.Fatalf("path=%s status=%d body=%s", path, response.StatusCode, body)
		}
		var payload map[string]any
		if err := json.Unmarshal(body, &payload); err != nil {
			t.Fatal(err)
		}
		if payload["personalizedContentBlocked"] != true ||
			payload["personalizedContentBlockReason"] != reason {
			t.Fatalf("path=%s payload=%s", path, body)
		}
		if payload["draft"] != nil {
			t.Fatalf("path=%s leaked draft=%s", path, body)
		}
		for _, key := range []string{"wishlists", "drafts"} {
			if values, ok := payload[key].([]any); ok && len(values) > 0 {
				t.Fatalf("path=%s leaked %s=%s", path, key, body)
			}
		}
	}
}

func TestCreatePolicyQueryReturnsRunIDThroughHTTP(t *testing.T) {
	client := &fakeRunClient{}
	ts := newGatewayHTTPServer(t, client)
	body := []byte(`{
		"query_text":"转专业政策是什么？",
		"province":"湖南",
		"application_year":2025,
		"category":"物理类",
		"batch":"本科批",
		"school_ids":["1001"],
		"document_types":["charter"],
		"mode":"keyword",
		"idempotency_key":"gateway-policy-query"
	}`)
	req, err := http.NewRequest(
		http.MethodPost,
		ts.URL+"/v1/policy-queries",
		bytes.NewReader(body),
	)
	if err != nil {
		t.Fatal(err)
	}
	req.Header.Set("Content-Type", "application/json")
	authenticateRequest(req, "principal-policy")

	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		t.Fatalf("status = %d", resp.StatusCode)
	}
	if client.submitReq.GetTaskKind() != orchestratorv1.TaskKind_POLICY_QA {
		t.Fatalf("task_kind = %v", client.submitReq.GetTaskKind())
	}
}

func TestConfirmRunHandoffReturnsRevisionRunThroughHTTP(t *testing.T) {
	client := &fakeRunClient{}
	ts := newGatewayHTTPServer(t, client)
	body := []byte(`{
		"idempotency_key":"handoff-http-confirm"
	}`)
	req, err := http.NewRequest(
		http.MethodPost,
		ts.URL+"/v1/run-handoffs/00000000-0000-0000-0000-000000000010:confirm",
		bytes.NewReader(body),
	)
	if err != nil {
		t.Fatal(err)
	}
	req.Header.Set("Content-Type", "application/json")
	authenticateRequest(req, "principal-handoff")

	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		raw, _ := io.ReadAll(resp.Body)
		t.Fatalf("status = %d body=%s", resp.StatusCode, raw)
	}
	if client.handoffReq.GetHandoffId() != "00000000-0000-0000-0000-000000000010" ||
		client.handoffReq.GetIdempotencyKey() != "handoff-http-confirm" {
		t.Fatalf("handoff request = %v", client.handoffReq)
	}
}

func TestGetRunReturnsResumeContextThroughHTTP(t *testing.T) {
	client := &fakeRunClient{}
	ts := newGatewayHTTPServer(t, client)
	req, err := http.NewRequest(
		http.MethodGet,
		ts.URL+"/v1/runs/00000000-0000-0000-0000-000000000001",
		nil,
	)
	if err != nil {
		t.Fatal(err)
	}
	authenticateRequest(req, "principal-a")

	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		t.Fatalf("status = %d", resp.StatusCode)
	}
	var got map[string]any
	if err := json.NewDecoder(resp.Body).Decode(&got); err != nil {
		t.Fatal(err)
	}
	if got["state"] != "WAITING_HITL" {
		t.Fatalf("state = %#v", got["state"])
	}
	if got["currentInterrupt"] == nil {
		t.Fatal("缺少 currentInterrupt")
	}
	if got["resultPreview"] == nil {
		t.Fatal("缺少 resultPreview")
	}
	if got["expiresAt"] == nil {
		t.Fatal("缺少 expiresAt")
	}
}

func TestGetRunReturnsPolicyEvidenceThroughHTTP(t *testing.T) {
	client := &fakeRunClient{
		getReply: &orchestratorv1.RunViewReply{
			RunId:        "00000000-0000-0000-0000-000000000001",
			SessionId:    "00000000-0000-0000-0000-000000000002",
			TaskKind:     orchestratorv1.TaskKind_POLICY_QA,
			State:        orchestratorv1.RunState_SUCCEEDED,
			Stage:        "EVIDENCE_READY",
			StateVersion: 3,
			ReleaseId:    "rel-policy",
			Result: &orchestratorv1.ResultReference{
				ResultVersion: "00000000-0000-0000-0000-000000000003",
				ResultKind:    "POLICY_EVIDENCE",
			},
			PolicyEvidence: &orchestratorv1.PolicyEvidenceResult{
				ResultVersion:               "00000000-0000-0000-0000-000000000003",
				ResultKind:                  "POLICY_EVIDENCE",
				RunId:                       "00000000-0000-0000-0000-000000000001",
				ReleaseId:                   "rel-policy",
				RetrievalStatus:             "FOUND",
				VectorCandidates:            1,
				KeywordCandidates:           1,
				RelevanceFilteredCandidates: 3,
				RelevancePolicyVersion:      "m4a-relevance-v1",
				Evidence: []*orchestratorv1.PolicyEvidenceItem{
					{
						EvidenceId: "evidence-policy",
						DocId:      "doc-policy",
						ChunkId:    "chunk-policy",
						Title:      "测试政策",
						Excerpt:    "学生可以申请转专业。",
						ReleaseId:  "rel-policy",
					},
				},
			},
		},
	}
	ts := newGatewayHTTPServer(t, client)
	req, err := http.NewRequest(
		http.MethodGet,
		ts.URL+"/v1/runs/00000000-0000-0000-0000-000000000001",
		nil,
	)
	if err != nil {
		t.Fatal(err)
	}
	authenticateRequest(req, "principal-policy")

	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		t.Fatalf("status = %d", resp.StatusCode)
	}
	var got map[string]any
	if err := json.NewDecoder(resp.Body).Decode(&got); err != nil {
		t.Fatal(err)
	}
	policyEvidence, ok := got["policyEvidence"].(map[string]any)
	if !ok {
		t.Fatalf("policyEvidence = %#v", got["policyEvidence"])
	}
	if policyEvidence["retrievalStatus"] != "FOUND" {
		t.Fatalf("retrievalStatus = %#v", policyEvidence["retrievalStatus"])
	}
	if policyEvidence["relevanceFilteredCandidates"] != float64(3) {
		t.Fatalf(
			"relevanceFilteredCandidates = %#v",
			policyEvidence["relevanceFilteredCandidates"],
		)
	}
	if policyEvidence["relevancePolicyVersion"] != "m4a-relevance-v1" {
		t.Fatalf(
			"relevancePolicyVersion = %#v",
			policyEvidence["relevancePolicyVersion"],
		)
	}
}

func TestGetRunReturnsPolicyAnswerThroughHTTP(t *testing.T) {
	client := &fakeRunClient{
		getReply: &orchestratorv1.RunViewReply{
			RunId:        "00000000-0000-0000-0000-000000000001",
			SessionId:    "00000000-0000-0000-0000-000000000002",
			TaskKind:     orchestratorv1.TaskKind_POLICY_QA,
			State:        orchestratorv1.RunState_SUCCEEDED,
			Stage:        "POLICY_ANSWER_READY",
			StateVersion: 3,
			ReleaseId:    "rel-policy",
			Result: &orchestratorv1.ResultReference{
				ResultVersion: "00000000-0000-0000-0000-000000000003",
				ResultKind:    "POLICY_ANSWER",
			},
			PolicyAnswer: &orchestratorv1.PolicyAnswer{
				ResultVersion: "00000000-0000-0000-0000-000000000003",
				RunId:         "00000000-0000-0000-0000-000000000001",
				EffectiveMode: "POLICY_QA",
				SchemaVersion: "readonly-inquiry-answer-v1",
				Status:        "ANSWERED",
				Blocks: []*orchestratorv1.ReportExplanationBlock{
					{
						Kind: "POLICY_EXPLANATION",
						Text: "色弱考生不得报考医学类专业。",
					},
					{
						Kind: "BOUNDARY_NOTICE",
						Text: "以上仅说明招生章程要求，不代表判断个人是否符合报考条件。",
					},
				},
				Limitations: []string{
					"以上仅说明招生章程要求，不代表判断个人是否符合报考条件。",
				},
				Answer:     "色弱考生不得报考医学类专业。",
				AnswerMode: "DETERMINISTIC",
			},
		},
	}
	ts := newGatewayHTTPServer(t, client)
	req, err := http.NewRequest(
		http.MethodGet,
		ts.URL+"/v1/runs/00000000-0000-0000-0000-000000000001",
		nil,
	)
	if err != nil {
		t.Fatal(err)
	}
	authenticateRequest(req, "principal-policy")

	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		t.Fatalf("status = %d", resp.StatusCode)
	}
	var got map[string]any
	if err := json.NewDecoder(resp.Body).Decode(&got); err != nil {
		t.Fatal(err)
	}
	answer, ok := got["policyAnswer"].(map[string]any)
	if !ok {
		t.Fatalf("policyAnswer = %#v", got["policyAnswer"])
	}
	if answer["status"] != "ANSWERED" ||
		answer["effectiveMode"] != "POLICY_QA" ||
		answer["answerMode"] != "DETERMINISTIC" {
		t.Fatalf("policyAnswer = %#v", answer)
	}
	blocks, _ := answer["blocks"].([]any)
	if len(blocks) != 2 {
		t.Fatalf("blocks = %#v", answer["blocks"])
	}
	for _, raw := range blocks {
		block, _ := raw.(map[string]any)
		if refs, _ := block["factRefs"].([]any); len(refs) > 0 {
			t.Fatalf("leaked factRefs: %#v", block)
		}
		if ids, _ := block["evidenceIds"].([]any); len(ids) > 0 {
			t.Fatalf("leaked evidenceIds: %#v", block)
		}
	}
}

func TestGetRunReturnsEligibilityResultThroughHTTP(t *testing.T) {
	client := &fakeRunClient{
		getReply: &orchestratorv1.RunViewReply{
			RunId:        "00000000-0000-0000-0000-000000000001",
			SessionId:    "00000000-0000-0000-0000-000000000002",
			TaskKind:     orchestratorv1.TaskKind_GENERATE_PLAN,
			State:        orchestratorv1.RunState_SUCCEEDED,
			Stage:        "ELIGIBILITY_READY",
			StateVersion: 5,
			ReleaseId:    "rel-policy",
			Result: &orchestratorv1.ResultReference{
				ResultVersion: "00000000-0000-0000-0000-000000000003",
				ResultKind:    "ELIGIBILITY_RESULT",
			},
			EligibilityResult: &orchestratorv1.EligibilityResult{
				ResultVersion: "00000000-0000-0000-0000-000000000003",
				RunId:         "00000000-0000-0000-0000-000000000001",
				Status:        "NO_FORMAL_REPORT",
				Answer:        "仅核验点名专业组，不代表正式报告候选结论。",
				QualificationResults: []*orchestratorv1.FormalQualificationResult{
					{
						CandidateRef:   "candidate:1001|203",
						UniversityCode: "1001",
						UniversityName: "北京工业大学",
						MajorGroup:     "203",
						Status:         "FAIL",
						ReasonDetails: []string{
							"按当前填写信息，不满足该专业组的硬性资格要求",
						},
						PendingTarget: true,
					},
				},
				SuggestedActions: []*orchestratorv1.ReportExplanationAction{
					{
						Kind:                 "HANDOFF_ELIGIBILITY_CHECK",
						Label:                "查看资格要求",
						ActionTarget:         "VIEW_ELIGIBILITY_REQUIREMENTS",
						TargetUniversityCode: "1001",
						TargetUniversityName: "北京工业大学",
						TargetMajorGroup:     "203",
					},
				},
			},
		},
	}
	ts := newGatewayHTTPServer(t, client)
	req, err := http.NewRequest(
		http.MethodGet,
		ts.URL+"/v1/runs/00000000-0000-0000-0000-000000000001",
		nil,
	)
	if err != nil {
		t.Fatal(err)
	}
	authenticateRequest(req, "principal-eligibility")

	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		t.Fatalf("status = %d", resp.StatusCode)
	}
	var got map[string]any
	if err := json.NewDecoder(resp.Body).Decode(&got); err != nil {
		t.Fatal(err)
	}
	eligibility, ok := got["eligibilityResult"].(map[string]any)
	if !ok {
		t.Fatalf("eligibilityResult = %#v", got["eligibilityResult"])
	}
	if eligibility["status"] != "NO_FORMAL_REPORT" {
		t.Fatalf("status = %#v", eligibility["status"])
	}
	results, _ := eligibility["qualificationResults"].([]any)
	if len(results) != 1 {
		t.Fatalf("qualificationResults = %#v", eligibility["qualificationResults"])
	}
	result, _ := results[0].(map[string]any)
	if result["pendingTarget"] != true ||
		result["status"] != "FAIL" ||
		result["majorGroup"] != "203" {
		t.Fatalf("qualification result = %#v", result)
	}
	actions, _ := eligibility["suggestedActions"].([]any)
	if len(actions) != 1 {
		t.Fatalf("suggestedActions = %#v", eligibility["suggestedActions"])
	}
	action, _ := actions[0].(map[string]any)
	if action["actionTarget"] != "VIEW_ELIGIBILITY_REQUIREMENTS" ||
		action["targetUniversityName"] != "北京工业大学" ||
		action["targetMajorGroup"] != "203" {
		t.Fatalf("action = %#v", action)
	}
}

func TestGetRunReturnsMixedReportExplanationThroughHTTP(t *testing.T) {
	client := &fakeRunClient{
		getReply: &orchestratorv1.RunViewReply{
			RunId:        "00000000-0000-0000-0000-000000000001",
			SessionId:    "00000000-0000-0000-0000-000000000002",
			TaskKind:     orchestratorv1.TaskKind_EXPLAIN_RESULT,
			State:        orchestratorv1.RunState_SUCCEEDED,
			Stage:        "EXPLAIN_READY",
			StateVersion: 4,
			ReleaseId:    "rel-policy",
			ReportExplanation: &orchestratorv1.ReportExplanation{
				ResultVersion: "00000000-0000-0000-0000-000000000004",
				Status:        "PARTIAL_ANSWERED",
				EffectiveMode: "MIXED_READONLY",
				SchemaVersion: "readonly-inquiry-answer-v1",
				Blocks: []*orchestratorv1.ReportExplanationBlock{
					{
						Kind: "REPORT_EXPLANATION",
						Text: "当前报告显示该专业组属于冲档。",
					},
					{
						Kind:       "POLICY_EXPLANATION",
						Text:       "招生章程暂未找到直接相关条款。",
						AnswerMode: "DETERMINISTIC",
					},
				},
				Answer: "当前报告显示该专业组属于冲档。",
			},
		},
	}
	ts := newGatewayHTTPServer(t, client)
	req, err := http.NewRequest(
		http.MethodGet,
		ts.URL+"/v1/runs/00000000-0000-0000-0000-000000000001",
		nil,
	)
	if err != nil {
		t.Fatal(err)
	}
	authenticateRequest(req, "principal-report")

	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		t.Fatalf("status = %d", resp.StatusCode)
	}
	var got map[string]any
	if err := json.NewDecoder(resp.Body).Decode(&got); err != nil {
		t.Fatal(err)
	}
	explanation, ok := got["reportExplanation"].(map[string]any)
	if !ok {
		t.Fatalf("reportExplanation = %#v", got["reportExplanation"])
	}
	if explanation["effectiveMode"] != "MIXED_READONLY" ||
		explanation["schemaVersion"] != "readonly-inquiry-answer-v1" ||
		explanation["status"] != "PARTIAL_ANSWERED" {
		t.Fatalf("reportExplanation = %#v", explanation)
	}
	blocks, _ := explanation["blocks"].([]any)
	if len(blocks) != 2 {
		t.Fatalf("blocks = %#v", explanation["blocks"])
	}
	first, _ := blocks[0].(map[string]any)
	second, _ := blocks[1].(map[string]any)
	if first["kind"] != "REPORT_EXPLANATION" ||
		second["kind"] != "POLICY_EXPLANATION" ||
		second["answerMode"] != "DETERMINISTIC" {
		t.Fatalf("blocks = %#v", blocks)
	}
}

func TestCancelRunReturnsReceiptThroughHTTP(t *testing.T) {
	client := &fakeRunClient{}
	ts := newGatewayHTTPServer(t, client)
	body := bytes.NewBufferString(`{"idempotency_key":"gateway-cancel"}`)
	req, err := http.NewRequest(
		http.MethodPost,
		ts.URL+"/v1/runs/00000000-0000-0000-0000-000000000001:cancel",
		body,
	)
	if err != nil {
		t.Fatal(err)
	}
	req.Header.Set("Content-Type", "application/json")
	authenticateRequest(req, "principal-a")

	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		t.Fatalf("status = %d", resp.StatusCode)
	}
	var got map[string]any
	if err := json.NewDecoder(resp.Body).Decode(&got); err != nil {
		t.Fatal(err)
	}
	if got["accepted"] != true {
		t.Fatalf("accepted = %#v", got["accepted"])
	}
	if got["runId"] != "00000000-0000-0000-0000-000000000001" {
		t.Fatalf("runId = %#v", got["runId"])
	}
}

func TestCancelTerminalRunPassesStableReasonThroughHTTP(t *testing.T) {
	client := &fakeRunClient{
		cancelReply: &orchestratorv1.RunReceiptReply{
			Accepted: false,
			Reason:   "RUN_ALREADY_TERMINAL",
			RunId:    "00000000-0000-0000-0000-000000000001",
			State:    orchestratorv1.RunState_SUCCEEDED,
			Stage:    "PREVIEW_READY",
		},
	}
	ts := newGatewayHTTPServer(t, client)
	req, err := http.NewRequest(
		http.MethodPost,
		ts.URL+"/v1/runs/00000000-0000-0000-0000-000000000001:cancel",
		bytes.NewBufferString(`{"idempotency_key":"gateway-cancel-terminal"}`),
	)
	if err != nil {
		t.Fatal(err)
	}
	req.Header.Set("Content-Type", "application/json")
	authenticateRequest(req, "principal-a")
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	var got map[string]any
	if err := json.NewDecoder(resp.Body).Decode(&got); err != nil {
		t.Fatal(err)
	}
	if got["reason"] != "RUN_ALREADY_TERMINAL" {
		t.Fatalf("reason = %#v", got["reason"])
	}
}

func TestWatchRunResumesAfterLastEventIDThroughSSE(t *testing.T) {
	client := &fakeRunClient{
		watchEvents: []*orchestratorv1.RunEvent{
			{
				RunId:          "00000000-0000-0000-0000-000000000001",
				EventSeq:       2,
				Type:           orchestratorv1.RunEventType_INTERRUPT,
				Stage:          "PROFILE_CONFIRM",
				StateVersion:   2,
				OccurredAt:     timestamppb.Now(),
				PayloadVersion: 1,
				Payload: &orchestratorv1.RunEvent_Interrupt{
					Interrupt: &orchestratorv1.InterruptView{
						InterruptId: "00000000-0000-0000-0000-000000000003",
						Kind:        "PROFILE_CONFIRM",
						State:       "OPEN",
					},
				},
			},
			{
				RunId:          "00000000-0000-0000-0000-000000000001",
				EventSeq:       3,
				Type:           orchestratorv1.RunEventType_RESULT,
				Stage:          "PREVIEW_READY",
				StateVersion:   3,
				OccurredAt:     timestamppb.Now(),
				PayloadVersion: 2,
				Payload: &orchestratorv1.RunEvent_Result{
					Result: &orchestratorv1.AlgorithmPreview{
						ResultVersion: "00000000-0000-0000-0000-000000000005",
						ResultKind:    "ALGORITHM_PREVIEW",
					},
				},
			},
		},
	}
	ts := newGatewayHTTPServer(t, client)
	req, err := http.NewRequest(
		http.MethodGet,
		ts.URL+"/v1/runs/00000000-0000-0000-0000-000000000001/events",
		nil,
	)
	if err != nil {
		t.Fatal(err)
	}
	authenticateRequest(req, "principal-a")
	req.Header.Set("Last-Event-ID", "1")

	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		t.Fatalf("status = %d", resp.StatusCode)
	}
	if contentType := resp.Header.Get("Content-Type"); !strings.HasPrefix(contentType, "text/event-stream") {
		t.Fatalf("content-type = %q", contentType)
	}
	raw, err := io.ReadAll(resp.Body)
	if err != nil {
		t.Fatal(err)
	}
	body := string(raw)
	if !strings.Contains(body, "id: 2") || !strings.Contains(body, "id: 3") {
		t.Fatalf("SSE 未按游标补发: %q", body)
	}
	if strings.Contains(body, "id: 1") {
		t.Fatalf("SSE 重发了 Last-Event-ID 事件: %q", body)
	}
	if client.watchReq.GetAfterEventSeq() != 1 {
		t.Fatalf("after_event_seq = %d", client.watchReq.GetAfterEventSeq())
	}
}

func TestWatchRunUsesQueryCursorInsteadOfHeaderThroughSSE(t *testing.T) {
	client := &fakeRunClient{
		watchEvents: []*orchestratorv1.RunEvent{
			{
				RunId:      "00000000-0000-0000-0000-000000000001",
				EventSeq:   6,
				Type:       orchestratorv1.RunEventType_PROGRESS,
				Stage:      "PREVIEW_READY",
				OccurredAt: timestamppb.Now(),
				Payload: &orchestratorv1.RunEvent_Progress{
					Progress: &orchestratorv1.ProgressPayload{
						Stage: "PREVIEW_READY",
					},
				},
			},
		},
	}
	ts := newGatewayHTTPServer(t, client)
	req, err := http.NewRequest(
		http.MethodGet,
		ts.URL+"/v1/runs/00000000-0000-0000-0000-000000000001/events?after_event_seq=5",
		nil,
	)
	if err != nil {
		t.Fatal(err)
	}
	authenticateRequest(req, "principal-a")
	req.Header.Set("Last-Event-ID", "1")
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	if _, err := io.ReadAll(resp.Body); err != nil {
		t.Fatal(err)
	}
	if client.watchReq.GetAfterEventSeq() != 5 {
		t.Fatalf("after_event_seq = %d", client.watchReq.GetAfterEventSeq())
	}
}

func TestSSEHeartbeatDoesNotConsumeEventID(t *testing.T) {
	client := &fakeRunClient{watchDelay: 20 * time.Millisecond}
	ts := newGatewayHTTPServerWithOptions(t, client, EventStreamOptions{
		HeartbeatInterval: time.Millisecond,
	})
	req, err := http.NewRequest(
		http.MethodGet,
		ts.URL+"/v1/runs/00000000-0000-0000-0000-000000000001/events",
		nil,
	)
	if err != nil {
		t.Fatal(err)
	}
	authenticateRequest(req, "principal-a")
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	raw, err := io.ReadAll(resp.Body)
	if err != nil {
		t.Fatal(err)
	}
	body := string(raw)
	if !strings.Contains(body, ": heartbeat") {
		t.Fatalf("缺少 heartbeat: %q", body)
	}
	if strings.Contains(body, "id:") {
		t.Fatalf("heartbeat 占用了业务 event id: %q", body)
	}
}

func TestGetRunRequiresTrustedPrincipal(t *testing.T) {
	ts := newGatewayHTTPServer(t, &fakeRunClient{})
	resp, err := http.Get(
		ts.URL + "/v1/runs/00000000-0000-0000-0000-000000000001",
	)
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusUnauthorized {
		t.Fatalf("status = %d", resp.StatusCode)
	}
}

func TestListSessionsReturnsPersistedConversationSummaries(t *testing.T) {
	client := &fakeRunClient{}
	ts := newGatewayHTTPServer(t, client)
	req, err := http.NewRequest(
		http.MethodGet,
		ts.URL+"/v1/sessions?limit=10",
		nil,
	)
	if err != nil {
		t.Fatal(err)
	}
	authenticateRequest(req, "principal-a")

	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		t.Fatalf("status = %d", resp.StatusCode)
	}
	var got map[string]any
	if err := json.NewDecoder(resp.Body).Decode(&got); err != nil {
		t.Fatal(err)
	}
	if client.listReq.GetLimit() != 10 {
		t.Fatalf("limit = %d", client.listReq.GetLimit())
	}
	if client.sessionMeta.Get("x-principal-id")[0] != "principal-a" {
		t.Fatalf("principal metadata = %v", client.sessionMeta)
	}
	if len(got["sessions"].([]any)) != 1 {
		t.Fatalf("sessions = %#v", got["sessions"])
	}
}

func TestGetSessionReturnsMessagesAndRuns(t *testing.T) {
	client := &fakeRunClient{}
	ts := newGatewayHTTPServer(t, client)
	req, err := http.NewRequest(
		http.MethodGet,
		ts.URL+"/v1/sessions/00000000-0000-0000-0000-000000000002",
		nil,
	)
	if err != nil {
		t.Fatal(err)
	}
	authenticateRequest(req, "principal-a")

	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		t.Fatalf("status = %d", resp.StatusCode)
	}
	var got map[string]any
	if err := json.NewDecoder(resp.Body).Decode(&got); err != nil {
		t.Fatal(err)
	}
	if client.sessionReq.GetSessionId() != "00000000-0000-0000-0000-000000000002" {
		t.Fatalf("session id = %q", client.sessionReq.GetSessionId())
	}
	if len(got["messages"].([]any)) != 1 {
		t.Fatalf("messages = %#v", got["messages"])
	}
}

func TestSaveWishlistDraftRoutesThroughHTTP(t *testing.T) {
	client := &fakeRunClient{}
	ts := newGatewayHTTPServer(t, client)
	body := []byte(`{
		"result_version":"00000000-0000-0000-0000-000000000010",
		"expected_version":0,
		"idempotency_key":"draft-http-save",
		"groups":[{
			"university_code":"1001",
			"major_group":"03",
			"major_codes":["080901","080902"]
		}]
	}`)
	req, err := http.NewRequest(
		http.MethodPost,
		ts.URL+"/v1/results/00000000-0000-0000-0000-000000000010/wishlist-draft",
		bytes.NewReader(body),
	)
	if err != nil {
		t.Fatal(err)
	}
	req.Header.Set("Content-Type", "application/json")
	authenticateRequest(req, "principal-draft")

	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		payload, _ := io.ReadAll(resp.Body)
		t.Fatalf("status = %d body=%s", resp.StatusCode, payload)
	}
	if client.draftReq.GetIdempotencyKey() != "draft-http-save" {
		t.Fatalf("idempotency_key = %q", client.draftReq.GetIdempotencyKey())
	}
	if got := client.draftReq.Groups[0].GetMajorCodes(); len(got) != 2 {
		t.Fatalf("major_codes = %v", got)
	}
	if got := client.sessionMeta.Get("x-principal-id"); len(got) != 1 || got[0] != "principal-draft" {
		t.Fatalf("principal metadata = %v", got)
	}
}

func TestPreviewWishlistDraftRiskRoutesThroughHTTP(t *testing.T) {
	client := &fakeRunClient{}
	ts := newGatewayHTTPServer(t, client)
	body := []byte(`{
		"result_version":"00000000-0000-0000-0000-000000000010",
		"groups":[{
			"university_code":"1001",
			"major_group":"03",
			"major_codes":["080901","080902"]
		}]
	}`)
	req, err := http.NewRequest(
		http.MethodPost,
		ts.URL+"/v1/results/00000000-0000-0000-0000-000000000010/wishlist-draft:preview-risk",
		bytes.NewReader(body),
	)
	if err != nil {
		t.Fatal(err)
	}
	req.Header.Set("Content-Type", "application/json")
	authenticateRequest(req, "principal-preview")

	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		payload, _ := io.ReadAll(resp.Body)
		t.Fatalf("status = %d body=%s", resp.StatusCode, payload)
	}
	if got := client.previewDraftReq.Groups[0].GetMajorCodes(); len(got) != 2 {
		t.Fatalf("major_codes = %v", got)
	}
}

func TestSubmitConversationMessageRoutesToRevision(t *testing.T) {
	client := &fakeRunClient{}
	ts := newGatewayHTTPServer(t, client)
	body := []byte(`{
		"session_id":"00000000-0000-0000-0000-000000000002",
		"profile_input":{
			"province":"湖南",
			"application_year":2025,
			"category":"物理类",
			"batch":"本科批",
			"score":612,
			"subjects":["物理","化学","生物"]
		},
		"parent_result_version":"00000000-0000-0000-0000-000000000006",
		"message_text":"不要武汉，只看计算机",
		"idempotency_key":"conversation-1"
	}`)
	req, err := http.NewRequest(
		http.MethodPost,
		ts.URL+"/v1/sessions/00000000-0000-0000-0000-000000000002/messages",
		bytes.NewReader(body),
	)
	if err != nil {
		t.Fatal(err)
	}
	req.Header.Set("Content-Type", "application/json")
	authenticateRequest(req, "principal-a")

	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		t.Fatalf("status = %d", resp.StatusCode)
	}
	if client.messageReq.GetMessageText() != "不要武汉，只看计算机" {
		t.Fatalf("message = %q", client.messageReq.GetMessageText())
	}
	if client.messageReq.GetParentResultVersion() != "00000000-0000-0000-0000-000000000006" {
		t.Fatalf(
			"parent result = %q",
			client.messageReq.GetParentResultVersion(),
		)
	}
}

func TestConfirmProfileReturnsRunIDThroughHTTP(t *testing.T) {
	client := &fakeRunClient{}
	ts := newGatewayHTTPServer(t, client)
	body := bytes.NewBufferString(`{
		"profile_json":"{\"run_id\":\"00000000-0000-0000-0000-000000000001\",\"interrupt_id\":\"00000000-0000-0000-0000-000000000003\",\"expected_state_version\":4,\"profile_version\":\"00000000-0000-0000-0000-000000000004\",\"idempotency_key\":\"gateway-confirm\",\"answer\":{\"type\":\"CONFIRM_PROFILE\"}}"
	}`)
	req, err := http.NewRequest(
		http.MethodPost,
		ts.URL+"/v1/plans/00000000-0000-0000-0000-000000000002/profile:confirm",
		body,
	)
	if err != nil {
		t.Fatal(err)
	}
	req.Header.Set("Content-Type", "application/json")
	authenticateRequest(req, "principal-a")
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		t.Fatalf("status = %d", resp.StatusCode)
	}
	var got map[string]any
	if err := json.NewDecoder(resp.Body).Decode(&got); err != nil {
		t.Fatal(err)
	}
	if got["runId"] != "00000000-0000-0000-0000-000000000001" {
		t.Fatalf("runId = %#v", got["runId"])
	}
}

func TestBackfillProfileReturnsRunIDThroughHTTP(t *testing.T) {
	client := &fakeRunClient{}
	ts := newGatewayHTTPServer(t, client)
	body := bytes.NewBufferString(`{
		"backfill_json":"{\"run_id\":\"00000000-0000-0000-0000-000000000001\",\"interrupt_id\":\"00000000-0000-0000-0000-000000000003\",\"expected_state_version\":4,\"idempotency_key\":\"gateway-backfill\",\"answer\":{\"type\":\"ANSWER_FIELDS\",\"fields\":{\"foreign_language\":{\"state\":\"PROVIDED\",\"source\":\"USER_FORM\",\"value\":\"英语\"}}}}"
	}`)
	req, err := http.NewRequest(
		http.MethodPost,
		ts.URL+"/v1/plans/00000000-0000-0000-0000-000000000002/profile:backfill",
		body,
	)
	if err != nil {
		t.Fatal(err)
	}
	req.Header.Set("Content-Type", "application/json")
	authenticateRequest(req, "principal-a")
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	var got map[string]any
	if err := json.NewDecoder(resp.Body).Decode(&got); err != nil {
		t.Fatal(err)
	}
	if got["runId"] != "00000000-0000-0000-0000-000000000001" {
		t.Fatalf("runId = %#v", got["runId"])
	}
}

func TestDoubleConfirmUsesOneIdempotencyKeyThroughHTTP(t *testing.T) {
	client := &fakeRunClient{}
	ts := newGatewayHTTPServer(t, client)
	requestJSON := `{
		"profile_json":"{\"run_id\":\"00000000-0000-0000-0000-000000000001\",\"interrupt_id\":\"00000000-0000-0000-0000-000000000003\",\"expected_state_version\":4,\"profile_version\":\"00000000-0000-0000-0000-000000000004\",\"idempotency_key\":\"gateway-double-confirm\",\"answer\":{\"type\":\"CONFIRM_PROFILE\"}}"
	}`
	for i := 0; i < 2; i++ {
		req, err := http.NewRequest(
			http.MethodPost,
			ts.URL+"/v1/plans/00000000-0000-0000-0000-000000000002/profile:confirm",
			bytes.NewBufferString(requestJSON),
		)
		if err != nil {
			t.Fatal(err)
		}
		req.Header.Set("Content-Type", "application/json")
		authenticateRequest(req, "principal-a")
		resp, err := http.DefaultClient.Do(req)
		if err != nil {
			t.Fatal(err)
		}
		_ = resp.Body.Close()
		if resp.StatusCode != http.StatusOK {
			t.Fatalf("request %d status = %d", i+1, resp.StatusCode)
		}
	}
	if len(client.resumeKeys) != 2 {
		t.Fatalf("resume calls = %d", len(client.resumeKeys))
	}
	if client.resumeKeys[0] != "gateway-double-confirm" ||
		client.resumeKeys[1] != client.resumeKeys[0] {
		t.Fatalf("idempotency keys = %#v", client.resumeKeys)
	}
}
