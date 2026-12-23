package gateway

import (
	"archive/zip"
	"bytes"
	"context"
	"encoding/base64"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

type fakeCharterImportStore struct {
	request           CharterImportRequest
	batch             CharterImportBatch
	metadataDocument  CharterManifestDocument
	metadataErr       error
	metadataFileName  string
	metadataMediaType string
	duplicate         CharterDuplicateInspection
}

type fakeRuleBindingSamplingStore struct {
	generated RuleBindingSampleGenerationInput
	reviewed  RuleBindingSampleReviewInput
}

type fakeCharterRuleSetStore struct {
	approved CharterRuleSetApprovalInput
}

func (f *fakeCharterRuleSetStore) ListAvailableCharterRuleProvinces(
	context.Context,
	string,
	string,
	string,
) ([]string, error) {
	return []string{"安徽", "湖南"}, nil
}

func (f *fakeCharterRuleSetStore) GetLatestCharterRuleSet(
	context.Context,
	string,
	string,
	string,
) (*CharterRuleSet, error) {
	return nil, nil
}

func (f *fakeCharterRuleSetStore) ApproveCharterRuleSet(
	_ context.Context,
	_ string,
	input CharterRuleSetApprovalInput,
) (CharterRuleSet, error) {
	f.approved = input
	return CharterRuleSet{
		RuleSetID:         "rule-set-1",
		BatchID:           input.BatchID,
		DocID:             input.DocID,
		Revision:          1,
		Status:            "PROJECTING",
		SelectedProvinces: input.SelectedProvinces,
		RuleCount:         4,
	}, nil
}

func (f *fakeCharterRuleSetStore) GetCharterRuleSetReadiness(
	context.Context,
	string,
	string,
) (CharterRuleSetReadiness, error) {
	return CharterRuleSetReadiness{
		RuleSetID:    "rule-set-1",
		Status:       "REVIEW_READY",
		PublishReady: true,
		Provinces: []CharterRuleSetProvinceReadiness{{
			Province:           "湖南",
			ApplicationYear:    2025,
			ProjectionCount:    4,
			CleanCount:         4,
			SamplePassedCount:  4,
			ReadyForPublish:    true,
			ReadyForActivation: true,
		}},
	}, nil
}

func (f *fakeCharterRuleSetStore) PublishCharterRuleSet(
	context.Context,
	string,
	string,
) (CharterRuleSetReadiness, error) {
	return f.GetCharterRuleSetReadiness(context.Background(), "", "")
}

func (f *fakeCharterRuleSetStore) ReviewCharterRuleSetHighRisk(
	context.Context,
	string,
	CharterRuleHighRiskReviewInput,
) (CharterRuleHighRiskReview, error) {
	return CharterRuleHighRiskReview{
		ReviewStatus: "PASSED",
	}, nil
}

func (f *fakeCharterRuleSetStore) ActivateCharterRuleSetProvince(
	context.Context,
	string,
	string,
	string,
	string,
) (CharterRuleSetReadiness, error) {
	return f.GetCharterRuleSetReadiness(context.Background(), "", "")
}

func (f *fakeCharterRuleSetStore) SuspendCharterRuleSetProvince(
	context.Context,
	string,
	string,
	string,
	string,
) (CharterRuleSetReadiness, error) {
	return f.GetCharterRuleSetReadiness(context.Background(), "", "")
}

func (f *fakeCharterRuleSetStore) ListCharterRuleSetViews(
	context.Context,
	string,
	CharterRuleSetViewFilter,
) (CharterRuleSetViewList, error) {
	return CharterRuleSetViewList{
		Items: []CharterRuleSetProvinceView{},
	}, nil
}

func (f *fakeCharterRuleSetStore) GetCharterRuleSetProvinceView(
	context.Context,
	string,
	string,
	string,
) (CharterRuleSetProvinceDetail, error) {
	return CharterRuleSetProvinceDetail{
		Rules: []CharterRuleSetRuleView{},
	}, nil
}

func (f *fakeCharterRuleSetStore) ConfirmCharterRuleSetView(
	context.Context,
	string,
	CharterRuleSetViewConfirmationInput,
) (CharterRuleSetViewConfirmation, error) {
	return CharterRuleSetViewConfirmation{}, nil
}

func (f *fakeCharterRuleSetStore) ConfirmCharterSpecialPlanNotOffered(
	context.Context,
	string,
	CharterSpecialPlanNotOfferedConfirmationInput,
) (CharterSpecialPlanNotOfferedConfirmationResult, error) {
	return CharterSpecialPlanNotOfferedConfirmationResult{
		Confirmations: []CharterSpecialPlanNotOfferedConfirmation{},
	}, nil
}

func (f *fakeRuleBindingSamplingStore) ListRuleProvinceProjectionSummaries(
	context.Context,
	string,
	string,
) ([]RuleProvinceProjectionSummary, error) {
	return []RuleProvinceProjectionSummary{{
		RuleSetID:        "rule-set-1",
		Province:         "湖南",
		ApplicationYear:  2025,
		ProjectionCount:  3,
		CleanCount:       2,
		ExceptionCount:   1,
		ActivationStatus: "PENDING",
	}}, nil
}

func (f *fakeRuleBindingSamplingStore) ListRuleBindingSamples(
	context.Context,
	string,
	string,
	string,
	int,
) ([]RuleBindingSample, error) {
	return []RuleBindingSample{{
		SampleID:            "sample-1",
		BindingID:           "binding-1",
		RuleSetID:           "rule-set-1",
		Province:            "湖南",
		ApplicationYear:     2025,
		Category:            "物理类",
		Batch:               "本科批",
		Status:              "PENDING",
		MissingMajorNames:   []string{},
		AmbiguousMajorNames: []string{},
	}}, nil
}

func (f *fakeRuleBindingSamplingStore) GenerateRuleBindingSamples(
	_ context.Context,
	_ string,
	input RuleBindingSampleGenerationInput,
) ([]RuleBindingSample, error) {
	f.generated = input
	return f.ListRuleBindingSamples(context.Background(), "", "", "", 0)
}

func (f *fakeRuleBindingSamplingStore) ReviewRuleBindingSample(
	_ context.Context,
	_ string,
	input RuleBindingSampleReviewInput,
) (RuleBindingSample, error) {
	f.reviewed = input
	return RuleBindingSample{
		SampleID: input.SampleID,
		Status:   input.Decision,
	}, nil
}

func (f *fakeCharterImportStore) ImportCharterBatch(
	_ context.Context,
	actor string,
	request CharterImportRequest,
) (CharterImportBatch, error) {
	f.request = request
	f.request.Actor = actor
	f.batch = CharterImportBatch{
		ImportID:      "charter_import_aaaaaaaaaaaaaaaa",
		SourceChannel: request.SourceChannel,
		Status:        "STAGED",
		CreatedBy:     actor,
	}
	return f.batch, nil
}

func (f *fakeCharterImportStore) InferCharterMetadata(
	_ context.Context,
	fileName string,
	file CharterSourceFile,
) (CharterManifestDocument, error) {
	f.metadataFileName = fileName
	f.metadataMediaType = file.MediaType
	return f.metadataDocument, f.metadataErr
}

func (f *fakeCharterImportStore) InspectCharterDuplicate(
	context.Context,
	CharterManifestDocument,
	CharterSourceFile,
) (CharterDuplicateInspection, error) {
	return f.duplicate, nil
}

func (f *fakeCharterImportStore) GetCharterImport(
	context.Context,
	string,
) (CharterImportBatch, error) {
	return f.batch, nil
}

func (f *fakeCharterImportStore) ListCharterImports(
	context.Context,
	int,
) ([]CharterImportBatchSummary, error) {
	return []CharterImportBatchSummary{}, nil
}

func (f *fakeCharterImportStore) SearchUniversities(
	context.Context,
	string,
) ([]CharterUniversity, error) {
	return []CharterUniversity{}, nil
}

func (f *fakeCharterImportStore) ParseCharterImport(
	context.Context,
	string,
	string,
) (CharterImportBatch, error) {
	return f.batch, nil
}

func (f *fakeCharterImportStore) StartCharterExtraction(
	context.Context,
	string,
	string,
) (CharterImportBatch, error) {
	return f.batch, nil
}

func (f *fakeCharterImportStore) VoidCharterRevision(
	context.Context,
	string,
	string,
	string,
) error {
	return nil
}

func TestCharterAdminHTTPImportsSingleFile(t *testing.T) {
	charters := &fakeCharterImportStore{}
	service := attachTestEmployeeIdentity(newServiceWithIdentity(
		&fakeRunClient{},
		testIdentity{},
		AuthOptions{},
		&fakeAdminStore{roles: []string{"RULE_REVIEWER"}},
	))
	service.SetCharterImports(charters)
	server := newGatewayKratosServer()
	registerGatewayRoutes(server, service)
	RegisterCharterAdminRoutes(server, service)
	ts := httptest.NewServer(server)
	t.Cleanup(ts.Close)

	manifest := CharterImportManifest{
		SchemaVersion: 1,
		Documents: []CharterManifestDocument{
			charterManifestDocument(
				"charter.txt",
				"https://example.edu.cn/charter",
			),
		},
	}
	body, err := json.Marshal(map[string]any{
		"source_channel":  "MANUAL_UPLOAD",
		"manifest":        manifest,
		"idempotency_key": "charter-import-1",
		"files": []map[string]string{
			{
				"file_name":  "charter.txt",
				"media_type": "text/plain",
				"content_base64": base64.StdEncoding.EncodeToString(
					[]byte("招生章程正文"),
				),
			},
		},
	})
	if err != nil {
		t.Fatal(err)
	}
	request, err := http.NewRequest(
		http.MethodPost,
		ts.URL+"/v1/admin/charter-imports",
		bytes.NewReader(body),
	)
	if err != nil {
		t.Fatal(err)
	}
	request.Header.Set("Content-Type", "application/json")
	authenticateAdminRequest(request, "account-1")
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
	if charters.request.Actor != "account-1" ||
		charters.request.SourceChannel != "MANUAL_UPLOAD" ||
		string(charters.request.Files["charter.txt"].Content) != "招生章程正文" {
		t.Fatalf("request = %#v", charters.request)
	}
}

func TestRuleBindingSamplingHTTPGeneratesAndReviewsSamples(t *testing.T) {
	sampling := &fakeRuleBindingSamplingStore{}
	service := attachTestEmployeeIdentity(newServiceWithIdentity(
		&fakeRunClient{},
		testIdentity{},
		AuthOptions{},
		&fakeAdminStore{roles: []string{"RULE_REVIEWER"}},
	))
	service.SetCharterImports(&fakeCharterImportStore{})
	service.SetRuleBindingSampling(sampling)
	server := newGatewayKratosServer()
	registerGatewayRoutes(server, service)
	RegisterCharterAdminRoutes(server, service)
	ts := httptest.NewServer(server)
	t.Cleanup(ts.Close)

	request, err := http.NewRequest(
		http.MethodGet,
		ts.URL+"/v1/admin/rule-province-projections?rule_set_id=rule-set-1",
		nil,
	)
	if err != nil {
		t.Fatal(err)
	}
	authenticateAdminRequest(request, "account-1")
	response, err := http.DefaultClient.Do(request)
	if err != nil {
		t.Fatal(err)
	}
	defer response.Body.Close()
	if response.StatusCode != http.StatusOK {
		t.Fatalf("projection status = %d", response.StatusCode)
	}

	body := []byte(`{
		"rule_set_id":"rule-set-1",
		"province":"湖南",
		"application_year":2025,
		"policy_version":"rule-binding-sampling-initial-v1",
		"idempotency_key":"sample-generate-1"
	}`)
	request, err = http.NewRequest(
		http.MethodPost,
		ts.URL+"/v1/admin/rule-binding-samples:generate",
		bytes.NewReader(body),
	)
	if err != nil {
		t.Fatal(err)
	}
	request.Header.Set("Content-Type", "application/json")
	authenticateAdminRequest(request, "account-1")
	response, err = http.DefaultClient.Do(request)
	if err != nil {
		t.Fatal(err)
	}
	response.Body.Close()
	if response.StatusCode != http.StatusOK {
		t.Fatalf("generate status = %d", response.StatusCode)
	}
	if sampling.generated.RuleSetID != "rule-set-1" ||
		sampling.generated.Province != "湖南" ||
		sampling.generated.PolicyVersion != "rule-binding-sampling-initial-v1" {
		t.Fatalf("generated = %#v", sampling.generated)
	}

	body = []byte(`{
		"decision":"PASSED",
		"reason":"专业映射与原文一致",
		"idempotency_key":"sample-review-1"
	}`)
	request, err = http.NewRequest(
		http.MethodPost,
		ts.URL+"/v1/admin/rule-binding-samples/sample-1:review",
		bytes.NewReader(body),
	)
	if err != nil {
		t.Fatal(err)
	}
	request.Header.Set("Content-Type", "application/json")
	authenticateAdminRequest(request, "account-1")
	response, err = http.DefaultClient.Do(request)
	if err != nil {
		t.Fatal(err)
	}
	response.Body.Close()
	if response.StatusCode != http.StatusOK {
		t.Fatalf("review status = %d", response.StatusCode)
	}
	if sampling.reviewed.SampleID != "sample-1" ||
		sampling.reviewed.Decision != "PASSED" {
		t.Fatalf("reviewed = %#v", sampling.reviewed)
	}
}

func TestCharterRuleSetHTTPApprovesWholeCharter(t *testing.T) {
	ruleSets := &fakeCharterRuleSetStore{}
	service := attachTestEmployeeIdentity(newServiceWithIdentity(
		&fakeRunClient{},
		testIdentity{},
		AuthOptions{},
		&fakeAdminStore{roles: []string{"RULE_REVIEWER"}},
	))
	service.SetCharterImports(&fakeCharterImportStore{})
	service.SetCharterRuleSets(ruleSets)
	server := newGatewayKratosServer()
	registerGatewayRoutes(server, service)
	RegisterCharterAdminRoutes(server, service)
	ts := httptest.NewServer(server)
	t.Cleanup(ts.Close)

	request, err := http.NewRequest(
		http.MethodGet,
		ts.URL+"/v1/admin/charter-rule-sets/available-provinces?batch_id=batch-1&doc_id=charter%3A00000000-0000-0000-0000-000000000001",
		nil,
	)
	if err != nil {
		t.Fatal(err)
	}
	authenticateAdminRequest(request, "account-1")
	response, err := http.DefaultClient.Do(request)
	if err != nil {
		t.Fatal(err)
	}
	response.Body.Close()
	if response.StatusCode != http.StatusOK {
		t.Fatalf("provinces status = %d", response.StatusCode)
	}

	body := []byte(`{
		"batch_id":"batch-1",
		"doc_id":"charter:00000000-0000-0000-0000-000000000001",
		"selected_provinces":["湖南"],
		"idempotency_key":"approve-charter-1"
	}`)
	request, err = http.NewRequest(
		http.MethodPost,
		ts.URL+"/v1/admin/charter-rule-sets:approve",
		bytes.NewReader(body),
	)
	if err != nil {
		t.Fatal(err)
	}
	request.Header.Set("Content-Type", "application/json")
	authenticateAdminRequest(request, "account-1")
	response, err = http.DefaultClient.Do(request)
	if err != nil {
		t.Fatal(err)
	}
	response.Body.Close()
	if response.StatusCode != http.StatusOK {
		t.Fatalf("approve status = %d", response.StatusCode)
	}
	if len(ruleSets.approved.SelectedProvinces) != 1 ||
		ruleSets.approved.SelectedProvinces[0] != "湖南" {
		t.Fatalf("approved = %#v", ruleSets.approved)
	}
}

func TestCharterAdminHTTPInfersMetadataBeforeImport(t *testing.T) {
	charters := &fakeCharterImportStore{
		metadataDocument: charterManifestDocument(
			"charter.txt",
			"https://example.edu.cn/charter",
		),
		duplicate: CharterDuplicateInspection{
			Exists:     true,
			Exact:      true,
			CharterID:  "charter-1",
			RevisionID: "revision-1",
			ImportID:   "charter_import_aaaaaaaaaaaaaaaa",
			Title:      "测试大学2025年普通本科招生章程",
			Status:     "PARSED",
		},
	}
	service := attachTestEmployeeIdentity(newServiceWithIdentity(
		&fakeRunClient{},
		testIdentity{},
		AuthOptions{},
		&fakeAdminStore{roles: []string{"RULE_REVIEWER"}},
	))
	service.SetCharterImports(charters)
	server := newGatewayKratosServer()
	registerGatewayRoutes(server, service)
	RegisterCharterAdminRoutes(server, service)
	ts := httptest.NewServer(server)
	t.Cleanup(ts.Close)

	body, err := json.Marshal(charterHTTPFile{
		FileName:      "charter.txt",
		MediaType:     "text/plain",
		ContentBase64: base64.StdEncoding.EncodeToString([]byte("招生章程正文")),
	})
	if err != nil {
		t.Fatal(err)
	}
	request, err := http.NewRequest(
		http.MethodPost,
		ts.URL+"/v1/admin/charter-imports:infer-metadata",
		bytes.NewReader(body),
	)
	if err != nil {
		t.Fatal(err)
	}
	request.Header.Set("Content-Type", "application/json")
	authenticateAdminRequest(request, "account-1")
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
	if charters.metadataFileName != "charter.txt" ||
		charters.metadataMediaType != "text/plain" {
		t.Fatalf(
			"metadata request = %q %q",
			charters.metadataFileName,
			charters.metadataMediaType,
		)
	}
	var payload struct {
		Duplicate CharterDuplicateInspection `json:"duplicate"`
	}
	if err := json.NewDecoder(response.Body).Decode(&payload); err != nil {
		t.Fatal(err)
	}
	if !payload.Duplicate.Exists || !payload.Duplicate.Exact ||
		payload.Duplicate.RevisionID != "revision-1" {
		t.Fatalf("duplicate = %#v", payload.Duplicate)
	}
}

func TestCharterAdminHTTPReturnsMissingMetadataFields(t *testing.T) {
	charters := &fakeCharterImportStore{
		metadataErr: errors.New(
			"METADATA_INCOMPLETE: 无法识别学校、报考年，请上传包含这些信息的完整章程",
		),
	}
	service := attachTestEmployeeIdentity(newServiceWithIdentity(
		&fakeRunClient{},
		testIdentity{},
		AuthOptions{},
		&fakeAdminStore{roles: []string{"RULE_REVIEWER"}},
	))
	service.SetCharterImports(charters)
	server := newGatewayKratosServer()
	registerGatewayRoutes(server, service)
	RegisterCharterAdminRoutes(server, service)
	ts := httptest.NewServer(server)
	t.Cleanup(ts.Close)

	body, err := json.Marshal(charterHTTPFile{
		FileName:      "charter.txt",
		MediaType:     "text/plain",
		ContentBase64: base64.StdEncoding.EncodeToString([]byte("招生章程正文")),
	})
	if err != nil {
		t.Fatal(err)
	}
	request, err := http.NewRequest(
		http.MethodPost,
		ts.URL+"/v1/admin/charter-imports:infer-metadata",
		bytes.NewReader(body),
	)
	if err != nil {
		t.Fatal(err)
	}
	request.Header.Set("Content-Type", "application/json")
	authenticateAdminRequest(request, "account-1")
	response, err := http.DefaultClient.Do(request)
	if err != nil {
		t.Fatal(err)
	}
	defer response.Body.Close()
	if response.StatusCode != http.StatusBadRequest {
		t.Fatalf("status = %d", response.StatusCode)
	}
	var payload map[string]any
	if err := json.NewDecoder(response.Body).Decode(&payload); err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(payload["message"].(string), "无法识别学校、报考年") {
		t.Fatalf("payload = %#v", payload)
	}
}

func TestCharterRuleSourceUnitDispositionHTTPAcceptsNamedNoRuleReason(
	t *testing.T,
) {
	admin := &fakeAdminStore{roles: []string{"RULE_REVIEWER"}}
	service := attachTestEmployeeIdentity(newServiceWithIdentity(
		&fakeRunClient{},
		testIdentity{},
		AuthOptions{},
		admin,
	))
	server := newGatewayKratosServer()
	registerGatewayRoutes(server, service)
	RegisterCharterAdminRoutes(server, service)
	ts := httptest.NewServer(server)
	t.Cleanup(ts.Close)

	body, err := json.Marshal(map[string]string{
		"doc_id":          "charter:revision-1",
		"disposition":     "NO_RULE_EXPLAINED",
		"rationale":       "该条仅说明校园地址，不构成报考资格条件。",
		"idempotency_key": "dispose-no-rule-1",
	})
	if err != nil {
		t.Fatal(err)
	}
	request, err := http.NewRequest(
		http.MethodPost,
		ts.URL+
			"/v1/admin/charter-rule-reviews/batch-1/source-units/"+
			"rsu_aaaaaaaaaaaaaaaaaaaaaaaa:dispose",
		bytes.NewReader(body),
	)
	if err != nil {
		t.Fatal(err)
	}
	request.Header.Set("Content-Type", "application/json")
	authenticateAdminRequest(request, "account-1")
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
	if admin.sourceUnitDisposition.Disposition != "NO_RULE_EXPLAINED" ||
		admin.sourceUnitDisposition.Rationale == "" ||
		admin.sourceUnitDisposition.UnitID !=
			"rsu_aaaaaaaaaaaaaaaaaaaaaaaa" {
		t.Fatalf(
			"source unit disposition = %#v",
			admin.sourceUnitDisposition,
		)
	}
}

func TestCharterRuleReviewHTTPReturnsChineseReasonsAndAcceptsFeedback(t *testing.T) {
	admin := &fakeAdminStore{
		roles: []string{"RULE_REVIEWER"},
		charterRuleReview: CharterRuleReview{
			Documents: []CharterRuleReviewDocument{{
				DocID:          "charter:00000000-0000-0000-0000-000000000001",
				Title:          "测试大学招生章程",
				UniversityName: "测试大学",
			}},
			SelectedDocument: CharterRuleReviewDocument{
				DocID:          "charter:00000000-0000-0000-0000-000000000001",
				Title:          "测试大学招生章程",
				UniversityName: "测试大学",
			},
			FeedbackReasonOptions: append(
				[]RuleFeedbackReasonOption(nil),
				ruleFeedbackReasonOptions...,
			),
			GlobalHealthPrerequisites: []CharterGlobalHealthPrerequisite{{
				PrerequisiteID: "prerequisite-1",
				PolicyTitle:    "普通高等学校招生体检工作指导意见",
				ReviewStatus:   "VERIFIED",
			}},
			ClauseContexts: []CharterClauseContext{{
				ContextID:       "rcc_aaaaaaaaaaaaaaaaaaaaaaaa",
				GroupingVersion: CharterClauseContextGroupingVersion,
				GroupingBasis:   CharterClauseContextBasisClauseGroup,
				SourceSection:   "九、录取原则、规则及要求 > 13. 航空服务艺术与管理专业报考条件",
				Start:           10,
				End:             80,
				Text:            "航空服务艺术与管理专业要求如下：",
				TextSHA256:      strings.Repeat("a", 64),
				LeadUnitID:      "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
				Members: []CharterClauseContextMember{{
					UnitID:        "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
					Start:         10,
					End:           30,
					RelativeStart: 0,
					RelativeEnd:   20,
					UnitType:      "ARTICLE",
					UnitRole:      "BODY",
					TextSHA256:    strings.Repeat("b", 64),
				}},
			}},
		},
	}
	service := attachTestEmployeeIdentity(newServiceWithIdentity(
		&fakeRunClient{},
		testIdentity{},
		AuthOptions{},
		admin,
	))
	service.SetCharterImports(&fakeCharterImportStore{})
	server := newGatewayKratosServer()
	registerGatewayRoutes(server, service)
	RegisterCharterAdminRoutes(server, service)
	ts := httptest.NewServer(server)
	t.Cleanup(ts.Close)

	request, err := http.NewRequest(
		http.MethodGet,
		ts.URL+"/v1/admin/charter-rule-reviews/batch-1",
		nil,
	)
	if err != nil {
		t.Fatal(err)
	}
	authenticateAdminRequest(request, "account-1")
	response, err := http.DefaultClient.Do(request)
	if err != nil {
		t.Fatal(err)
	}
	if response.StatusCode != http.StatusOK {
		t.Fatalf("get status = %d", response.StatusCode)
	}
	var reviewPayload map[string]any
	if err := json.NewDecoder(response.Body).Decode(&reviewPayload); err != nil {
		t.Fatal(err)
	}
	response.Body.Close()
	reasons := reviewPayload["feedback_reason_options"].([]any)
	if !strings.Contains(
		mustJSON(reasons[0]),
		"这不是报考资格规则",
	) {
		t.Fatalf("reason options = %#v", reasons)
	}
	prerequisites := reviewPayload["global_health_prerequisites"].([]any)
	if len(prerequisites) != 1 ||
		prerequisites[0].(map[string]any)["review_status"] != "VERIFIED" {
		t.Fatalf("global health prerequisites = %#v", prerequisites)
	}
	if _, exists := reviewPayload["prefilter_efficiency"]; exists {
		t.Fatalf(
			"missing prefilter efficiency should be omitted: %#v",
			reviewPayload["prefilter_efficiency"],
		)
	}
	contexts := reviewPayload["clause_contexts"].([]any)
	if len(contexts) != 1 ||
		contexts[0].(map[string]any)["context_id"] !=
			"rcc_aaaaaaaaaaaaaaaaaaaaaaaa" ||
		contexts[0].(map[string]any)["grouping_version"] !=
			CharterClauseContextGroupingVersion {
		t.Fatalf("clause contexts = %#v", reviewPayload["clause_contexts"])
	}

	body := []byte(`{
		"doc_id":"charter:00000000-0000-0000-0000-000000000001",
		"candidate_id":"candidate-1",
		"feedback_kind":"WRONG_RULE",
		"reason_code":"ADVISORY",
		"review_note":"慎重报考只是提醒，不应形成硬规则。",
		"clause_id":"clause_1",
		"clause_section":"第二章 > 第十条",
		"clause_start":10,
		"clause_end":30,
		"clause_text":"建议色弱考生慎重报考。",
		"idempotency_key":"feedback-1"
	}`)
	request, err = http.NewRequest(
		http.MethodPost,
		ts.URL+"/v1/admin/charter-rule-reviews/batch-1/feedback",
		bytes.NewReader(body),
	)
	if err != nil {
		t.Fatal(err)
	}
	request.Header.Set("Content-Type", "application/json")
	authenticateAdminRequest(request, "account-1")
	response, err = http.DefaultClient.Do(request)
	if err != nil {
		t.Fatal(err)
	}
	response.Body.Close()
	if response.StatusCode != http.StatusOK {
		t.Fatalf("feedback status = %d", response.StatusCode)
	}
	if admin.feedbackInput.ReasonCode != "ADVISORY" ||
		admin.feedbackInput.CandidateID != "candidate-1" ||
		admin.feedbackInput.DocID == "" {
		t.Fatalf("feedback input = %#v", admin.feedbackInput)
	}
}

func charterRuleReviewHTTPPayload(
	t *testing.T,
	admin *fakeAdminStore,
) map[string]any {
	t.Helper()
	service := attachTestEmployeeIdentity(newServiceWithIdentity(
		&fakeRunClient{},
		testIdentity{},
		AuthOptions{},
		admin,
	))
	service.SetCharterImports(&fakeCharterImportStore{})
	server := newGatewayKratosServer()
	registerGatewayRoutes(server, service)
	RegisterCharterAdminRoutes(server, service)
	ts := httptest.NewServer(server)
	t.Cleanup(ts.Close)

	request, err := http.NewRequest(
		http.MethodGet,
		ts.URL+"/v1/admin/charter-rule-reviews/batch-1",
		nil,
	)
	if err != nil {
		t.Fatal(err)
	}
	authenticateAdminRequest(request, "account-1")
	response, err := http.DefaultClient.Do(request)
	if err != nil {
		t.Fatal(err)
	}
	defer response.Body.Close()
	if response.StatusCode != http.StatusOK {
		t.Fatalf("get status = %d", response.StatusCode)
	}
	var payload map[string]any
	if err := json.NewDecoder(response.Body).Decode(&payload); err != nil {
		t.Fatal(err)
	}
	return payload
}

func TestCharterRuleReviewHTTPReturnsOptionalPrefilterEfficiency(t *testing.T) {
	prefilterCost := int64(12345)
	mainCost := int64(45678)
	estimatedNoPrefilterCost := int64(67890)
	estimatedNetSaving := int64(9867)
	baselineBatchCount := 3
	admin := &fakeAdminStore{
		roles: []string{"RULE_REVIEWER"},
		charterRuleReview: CharterRuleReview{
			Documents: []CharterRuleReviewDocument{{
				DocID:          "charter:00000000-0000-0000-0000-000000000001",
				Title:          "测试大学招生章程",
				UniversityName: "测试大学",
			}},
			SelectedDocument: CharterRuleReviewDocument{
				DocID:          "charter:00000000-0000-0000-0000-000000000001",
				Title:          "测试大学招生章程",
				UniversityName: "测试大学",
			},
			PrefilterEfficiency: &CharterRulePrefilterEfficiency{
				PrefilterMode:                        "ENABLED",
				SourceUnitCount:                      29,
				PrefilterStageCount:                  28,
				BlockingGateCount:                    12,
				SafeSkipCount:                        11,
				MainModelProcessedCount:              17,
				MainModelBatchCount:                  2,
				PrefilterCallCount:                    5,
				MainModelCallCount:                    7,
				BaselineBatchCount:                   &baselineBatchCount,
				PrefilterActualCostMicroUSD:          &prefilterCost,
				MainModelActualCostMicroUSD:          &mainCost,
				EstimatedNoPrefilterMainCostMicroUSD: &estimatedNoPrefilterCost,
				EstimatedNetSavingMicroUSD:           &estimatedNetSaving,
				EstimateStatus:                       "AVAILABLE",
			},
		},
	}
	payload := charterRuleReviewHTTPPayload(t, admin)
	efficiency, ok := payload["prefilter_efficiency"].(map[string]any)
	if !ok {
		t.Fatalf("prefilter_efficiency = %#v", payload["prefilter_efficiency"])
	}
	if efficiency["prefilter_mode"] != "ENABLED" ||
		efficiency["source_unit_count"] != float64(29) ||
		efficiency["prefilter_stage_count"] != float64(28) ||
		efficiency["blocking_gate_count"] != float64(12) ||
		efficiency["safe_skip_count"] != float64(11) ||
		efficiency["main_model_processed_count"] != float64(17) ||
		efficiency["main_model_batch_count"] != float64(2) ||
		efficiency["prefilter_call_count"] != float64(5) ||
		efficiency["main_model_call_count"] != float64(7) ||
		efficiency["baseline_batch_count"] != float64(3) ||
		efficiency["prefilter_actual_cost_micro_usd"] != float64(12345) ||
		efficiency["main_model_actual_cost_micro_usd"] != float64(45678) ||
		efficiency["estimated_no_prefilter_main_cost_micro_usd"] != float64(67890) ||
		efficiency["estimated_net_saving_micro_usd"] != float64(9867) ||
		efficiency["estimate_status"] != "AVAILABLE" {
		t.Fatalf("prefilter_efficiency = %#v", efficiency)
	}
}

func TestCharterRuleReviewHTTPReturnsUnavailablePrefilterEfficiency(
	t *testing.T,
) {
	prefilterCost := int64(0)
	mainCost := int64(250000)
	baselineBatchCount := 1
	admin := &fakeAdminStore{
		roles: []string{"RULE_REVIEWER"},
		charterRuleReview: CharterRuleReview{
			Documents: []CharterRuleReviewDocument{{
				DocID:          "charter:00000000-0000-0000-0000-000000000001",
				Title:          "测试大学招生章程",
				UniversityName: "测试大学",
			}},
			SelectedDocument: CharterRuleReviewDocument{
				DocID:          "charter:00000000-0000-0000-0000-000000000001",
				Title:          "测试大学招生章程",
				UniversityName: "测试大学",
			},
			PrefilterEfficiency: &CharterRulePrefilterEfficiency{
				PrefilterMode:               "DISABLED",
				SourceUnitCount:             12,
				MainModelProcessedCount:     9,
				MainModelBatchCount:         1,
				BaselineBatchCount:          &baselineBatchCount,
				PrefilterActualCostMicroUSD: &prefilterCost,
				MainModelActualCostMicroUSD: &mainCost,
				EstimateStatus:              "UNAVAILABLE",
				EstimateUnavailableReason:   "PREFILTER_DISABLED",
			},
		},
	}
	payload := charterRuleReviewHTTPPayload(t, admin)
	efficiency := payload["prefilter_efficiency"].(map[string]any)
	if efficiency["estimate_status"] != "UNAVAILABLE" ||
		efficiency["estimate_unavailable_reason"] !=
			"PREFILTER_DISABLED" ||
		efficiency["estimated_no_prefilter_main_cost_micro_usd"] != nil ||
		efficiency["estimated_net_saving_micro_usd"] != nil {
		t.Fatalf("prefilter_efficiency = %#v", efficiency)
	}
}

func TestAdminHTTPReviewsEligibilityAdvisory(t *testing.T) {
	admin := &fakeAdminStore{roles: []string{"RULE_REVIEWER"}}
	service := attachTestEmployeeIdentity(newServiceWithIdentity(
		&fakeRunClient{},
		testIdentity{},
		AuthOptions{},
		admin,
	))
	service.SetCharterImports(&fakeCharterImportStore{})
	server := newGatewayKratosServer()
	registerGatewayRoutes(server, service)
	RegisterCharterAdminRoutes(server, service)
	ts := httptest.NewServer(server)
	t.Cleanup(ts.Close)

	body := []byte(`{
		"doc_id":"charter:00000000-0000-0000-0000-000000000001",
		"decision":"APPROVED",
		"idempotency_key":"advisory-review-1"
	}`)
	request, err := http.NewRequest(
		http.MethodPost,
		ts.URL+"/v1/admin/charter-rule-reviews/batch-1/advisories/"+
			"advisory-1:review",
		bytes.NewReader(body),
	)
	if err != nil {
		t.Fatal(err)
	}
	request.Header.Set("Content-Type", "application/json")
	authenticateAdminRequest(request, "account-1")
	response, err := http.DefaultClient.Do(request)
	if err != nil {
		t.Fatal(err)
	}
	defer response.Body.Close()
	if response.StatusCode != http.StatusOK {
		t.Fatalf("review status = %d", response.StatusCode)
	}
	var result CharterEligibilityAdvisoryReviewResult
	if err := json.NewDecoder(response.Body).Decode(&result); err != nil {
		t.Fatal(err)
	}
	if result.AdvisoryID != "advisory-1" ||
		result.ReviewStatus != "APPROVED" {
		t.Fatalf("review result = %#v", result)
	}
	if admin.advisoryReview.BatchID != "batch-1" ||
		admin.advisoryReview.AdvisoryID != "advisory-1" ||
		admin.advisoryReview.Decision != "APPROVED" ||
		admin.advisoryReview.ReviewNote != eligibilityAdvisoryApprovedReviewNote ||
		admin.advisoryReview.IdempotencyKey == "" {
		t.Fatalf("advisory review input = %#v", admin.advisoryReview)
	}

	ignoredBody := []byte(`{
		"doc_id":"charter:00000000-0000-0000-0000-000000000001",
		"decision":"IGNORED",
		"review_note":"本次不发布该提醒，但保留审计记录。",
		"idempotency_key":"advisory-ignore-1"
	}`)
	ignoredRequest, err := http.NewRequest(
		http.MethodPost,
		ts.URL+"/v1/admin/charter-rule-reviews/batch-1/advisories/"+
			"advisory-1:review",
		bytes.NewReader(ignoredBody),
	)
	if err != nil {
		t.Fatal(err)
	}
	ignoredRequest.Header.Set("Content-Type", "application/json")
	authenticateAdminRequest(ignoredRequest, "account-1")
	ignoredResponse, err := http.DefaultClient.Do(ignoredRequest)
	if err != nil {
		t.Fatal(err)
	}
	defer ignoredResponse.Body.Close()
	if ignoredResponse.StatusCode != http.StatusOK {
		t.Fatalf("ignored review status = %d", ignoredResponse.StatusCode)
	}
	var ignoredResult CharterEligibilityAdvisoryReviewResult
	if err := json.NewDecoder(ignoredResponse.Body).Decode(
		&ignoredResult,
	); err != nil {
		t.Fatal(err)
	}
	if ignoredResult.ReviewStatus != "IGNORED" ||
		admin.advisoryReview.Decision != "IGNORED" ||
		admin.advisoryReview.ReviewNote == "" {
		t.Fatalf("ignored review = %#v", ignoredResult)
	}
}

func TestAdminHTTPReviewsGlobalHealthPrerequisite(t *testing.T) {
	admin := &fakeAdminStore{roles: []string{"RULE_REVIEWER"}}
	service := attachTestEmployeeIdentity(newServiceWithIdentity(
		&fakeRunClient{},
		testIdentity{},
		AuthOptions{},
		admin,
	))
	service.SetCharterImports(&fakeCharterImportStore{})
	server := newGatewayKratosServer()
	registerGatewayRoutes(server, service)
	RegisterCharterAdminRoutes(server, service)
	ts := httptest.NewServer(server)
	t.Cleanup(ts.Close)

	body := []byte(`{
		"doc_id":"charter:00000000-0000-0000-0000-000000000001",
		"decision":"approved_school_specific",
		"rationale":"学校增加了自定义严重疾病，仅作为本校健康前置条款保留。",
		"idempotency_key":"global-health-review-1"
	}`)
	request, err := http.NewRequest(
		http.MethodPost,
		ts.URL+"/v1/admin/charter-rule-reviews/batch-1/"+
			"global-health-prerequisites/prerequisite-1:review",
		bytes.NewReader(body),
	)
	if err != nil {
		t.Fatal(err)
	}
	request.Header.Set("Content-Type", "application/json")
	authenticateAdminRequest(request, "account-1")
	response, err := http.DefaultClient.Do(request)
	if err != nil {
		t.Fatal(err)
	}
	defer response.Body.Close()
	if response.StatusCode != http.StatusOK {
		t.Fatalf("review status = %d", response.StatusCode)
	}
	var result CharterGlobalHealthPrerequisiteReviewResult
	if err := json.NewDecoder(response.Body).Decode(&result); err != nil {
		t.Fatal(err)
	}
	if result.PrerequisiteID != "prerequisite-1" ||
		result.ReviewStatus != "APPROVED_SCHOOL_SPECIFIC" ||
		result.ScopeKind != "SCHOOL_SPECIFIC" {
		t.Fatalf("review result = %#v", result)
	}
	if admin.globalHealthReview.BatchID != "batch-1" ||
		admin.globalHealthReview.DocID !=
			"charter:00000000-0000-0000-0000-000000000001" ||
		admin.globalHealthReview.PrerequisiteID != "prerequisite-1" ||
		admin.globalHealthReview.Decision !=
			"APPROVED_SCHOOL_SPECIFIC" ||
		admin.globalHealthReview.Rationale == "" ||
		admin.globalHealthReview.IdempotencyKey !=
			"global-health-review-1" {
		t.Fatalf("global health review input = %#v", admin.globalHealthReview)
	}
}

func TestEligibilityAdvisoryReviewRequiresNoteOnlyWhenRejected(t *testing.T) {
	approved, err := normalizeCharterEligibilityAdvisoryReviewInput(
		CharterEligibilityAdvisoryReviewInput{
			BatchID:        "batch-1",
			DocID:          "doc-1",
			AdvisoryID:     "advisory-1",
			Decision:       "approved",
			IdempotencyKey: "key-1",
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	if approved.ReviewNote != eligibilityAdvisoryApprovedReviewNote {
		t.Fatalf("approved review note = %q", approved.ReviewNote)
	}
	_, err = normalizeCharterEligibilityAdvisoryReviewInput(
		CharterEligibilityAdvisoryReviewInput{
			BatchID:        "batch-1",
			DocID:          "doc-1",
			AdvisoryID:     "advisory-1",
			Decision:       "rejected",
			IdempotencyKey: "key-2",
		},
	)
	if !errors.Is(err, ErrAdminConflict) {
		t.Fatalf("rejected review error = %v", err)
	}
	ignored, err := normalizeCharterEligibilityAdvisoryReviewInput(
		CharterEligibilityAdvisoryReviewInput{
			BatchID:        "batch-1",
			DocID:          "doc-1",
			AdvisoryID:     "advisory-1",
			Decision:       "ignored",
			ReviewNote:     "本次不发布该提醒，保留原文和审计记录。",
			IdempotencyKey: "key-ignored",
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	if ignored.Decision != "IGNORED" || ignored.ReviewNote == "" {
		t.Fatalf("ignored review input = %#v", ignored)
	}
	_, err = normalizeCharterEligibilityAdvisoryReviewInput(
		CharterEligibilityAdvisoryReviewInput{
			BatchID:        "batch-1",
			DocID:          "doc-1",
			AdvisoryID:     "advisory-1",
			Decision:       "ignored",
			IdempotencyKey: "key-ignored-missing-note",
		},
	)
	if !errors.Is(err, ErrAdminConflict) {
		t.Fatalf("ignored review without note error = %v", err)
	}
}

func TestAdminHTTPManagesAdvisoryResolutionClosedLoop(t *testing.T) {
	admin := &fakeAdminStore{roles: []string{"RULE_REVIEWER"}}
	service := attachTestEmployeeIdentity(newServiceWithIdentity(
		&fakeRunClient{},
		testIdentity{},
		AuthOptions{},
		admin,
	))
	service.SetCharterImports(&fakeCharterImportStore{})
	server := newGatewayKratosServer()
	registerGatewayRoutes(server, service)
	RegisterCharterAdminRoutes(server, service)
	ts := httptest.NewServer(server)
	t.Cleanup(ts.Close)

	post := func(path, body string) *http.Response {
		t.Helper()
		request, err := http.NewRequest(
			http.MethodPost,
			ts.URL+path,
			bytes.NewReader([]byte(body)),
		)
		if err != nil {
			t.Fatal(err)
		}
		request.Header.Set("Content-Type", "application/json")
		authenticateAdminRequest(request, "account-1")
		response, err := http.DefaultClient.Do(request)
		if err != nil {
			t.Fatal(err)
		}
		if response.StatusCode != http.StatusOK {
			raw, _ := io.ReadAll(response.Body)
			response.Body.Close()
			t.Fatalf("%s status = %d body = %s", path, response.StatusCode, raw)
		}
		return response
	}

	response := post(
		"/v1/admin/charter-rule-reviews/batch-1/advisories/advisory-1/resolution-cases",
		`{
			"doc_id":"charter:00000000-0000-0000-0000-000000000001",
			"case_kind":"POLICY_GOVERNANCE",
			"reason_code":"POLICY_REFERENCE_MISSING_OR_AMBIGUOUS",
			"rationale":"请补充政策条款。",
			"idempotency_key":"resolution-case-1"
		}`,
	)
	response.Body.Close()
	if admin.resolutionCase.AdvisoryID != "advisory-1" ||
		admin.resolutionCase.CaseKind != "POLICY_GOVERNANCE" {
		t.Fatalf("resolution case input = %#v", admin.resolutionCase)
	}

	response = post(
		"/v1/admin/advisory-resolution-cases/case-1:transition",
		`{
			"action":"RESOLVE",
			"note":"政策条款已补充并完成匹配。",
			"expected_dependency_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
			"idempotency_key":"resolution-transition-1"
		}`,
	)
	response.Body.Close()
	if admin.resolutionTransition.CaseID != "case-1" ||
		admin.resolutionTransition.Action != "RESOLVE" {
		t.Fatalf("resolution transition = %#v", admin.resolutionTransition)
	}

	response = post(
		"/v1/admin/charter-rule-reviews/batch-1:publication-suspension",
		`{
			"doc_id":"charter:00000000-0000-0000-0000-000000000001",
			"suspended":true,
			"reason":"政策依据仍无法取得权威来源。",
			"idempotency_key":"suspension-1"
		}`,
	)
	response.Body.Close()
	if !admin.publicationSuspension.Suspended ||
		admin.publicationSuspension.BatchID != "batch-1" {
		t.Fatalf("publication suspension = %#v", admin.publicationSuspension)
	}
}

func TestAdminHTTPRevisesCandidateAsNewVersion(t *testing.T) {
	admin := &fakeAdminStore{roles: []string{"RULE_REVIEWER"}}
	charters := &fakeCharterImportStore{}
	service := attachTestEmployeeIdentity(newServiceWithIdentity(
		&fakeRunClient{},
		testIdentity{},
		AuthOptions{},
		admin,
	))
	service.SetCharterImports(charters)
	server := newGatewayKratosServer()
	registerGatewayRoutes(server, service)
	RegisterCharterAdminRoutes(server, service)
	ts := httptest.NewServer(server)
	t.Cleanup(ts.Close)

	body := []byte(`{
		"normalized_rule": {
			"rule_key": "english-min-115",
			"rule_type": "SINGLE_SUBJECT_MIN",
			"scope": {"major_group": "206", "major_code": "25"},
			"required_profile_fields": ["single_subject_scores.英语"],
			"expression": {
				"op": "LTE",
				"field": "single_subject_scores.英语",
				"value": 114
			},
			"reason_code": "ENGLISH_MIN_115"
		},
		"reason": "补充专业组与专业代码",
		"idempotency_key": "revise-candidate-1"
	}`)
	request, err := http.NewRequest(
		http.MethodPost,
		ts.URL+"/v1/admin/rule-extraction-candidates/candidate-1:revise",
		bytes.NewReader(body),
	)
	if err != nil {
		t.Fatal(err)
	}
	request.Header.Set("Content-Type", "application/json")
	authenticateAdminRequest(request, "account-1")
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
	if admin.revisedID != "candidate-1" ||
		admin.revisedReason != "补充专业组与专业代码" ||
		!strings.Contains(string(admin.revisedRule), `"major_code":"25"`) {
		t.Fatalf(
			"revision = id:%q reason:%q rule:%s",
			admin.revisedID,
			admin.revisedReason,
			admin.revisedRule,
		)
	}
}

func TestDecodeCharterPackageReadsManifestAndFiles(t *testing.T) {
	var archive bytes.Buffer
	writer := zip.NewWriter(&archive)
	manifestFile, err := writer.Create("manifest.json")
	if err != nil {
		t.Fatal(err)
	}
	manifestJSON := `{
	  "schema_version": 1,
	  "documents": [{
	    "university_id": 1001,
	    "school_id": "31",
	    "application_year": 2025,
	    "title": "测试章程",
	    "provinces": ["湖南"],
	    "categories": ["物理类"],
	    "batches": ["本科批"],
	    "source_uri": "https://example.edu.cn/charter",
	    "acquired_at": "2026-11-24T10:00:00+08:00",
	    "acquired_method": "OFFICIAL_WEBSITE_DOWNLOAD",
	    "effective_from": "2025-01-01",
	    "file_name": "charter.txt"
	  }]
	}`
	if _, err := manifestFile.Write([]byte(manifestJSON)); err != nil {
		t.Fatal(err)
	}
	charterFile, err := writer.Create("charter.txt")
	if err != nil {
		t.Fatal(err)
	}
	if _, err := charterFile.Write([]byte("招生章程正文")); err != nil {
		t.Fatal(err)
	}
	if err := writer.Close(); err != nil {
		t.Fatal(err)
	}
	manifest, files, err := decodeCharterPackage(
		base64.StdEncoding.EncodeToString(archive.Bytes()),
	)
	if err != nil {
		t.Fatal(err)
	}
	if manifest.SchemaVersion != 1 ||
		len(manifest.Documents) != 1 ||
		len(files) != 1 ||
		files[0].FileName != "charter.txt" {
		t.Fatalf("manifest = %#v files = %#v", manifest, files)
	}
}
