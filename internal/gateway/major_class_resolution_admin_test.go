package gateway

import (
	"bytes"
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"
)

type fakeMajorClassResolutionStore struct {
	filter  MajorClassResolutionFilter
	decided MajorClassResolutionDecisionInput
}

func (f *fakeMajorClassResolutionStore) ListMajorClassResolutions(
	context.Context,
	string,
	MajorClassResolutionFilter,
) ([]MajorClassResolution, error) {
	first := MajorClassResolution{
		ResolutionID:          "resolution-1",
		UniversityID:          2360,
		UniversityName:        "长沙理工大学",
		ApplicationYear:       2025,
		SourceRevisionID:      "revision-1",
		SourceClassName:       "设计艺术类",
		NormalizedClassName:   "设计艺术类",
		Status:                "PROPOSED",
		StandardClassCode:     "1305",
		StandardClassName:     "设计学类",
		CatalogVersion:        "cn-undergraduate-2025-full-v1",
		CatalogSourceURI:      "https://www.moe.gov.cn/catalog/2025",
		CatalogCoverageStatus: "COMPLETE",
		MemberMajorNames:      []string{"视觉传达设计", "环境设计"},
		MemberMajors: []MajorCatalogMember{
			{
				NationalMajorCode: "130502",
				NationalMajorName: "视觉传达设计",
				SchoolMajorName:   "视觉传达设计",
				BaseMajorName:     "视觉传达设计",
			},
			{
				NationalMajorCode: "130503",
				NationalMajorName: "环境设计",
				SchoolMajorName:   "环境设计",
				BaseMajorName:     "环境设计",
			},
		},
		EvidenceSummary:       "国家专业代码族 1305；所属学院：设计艺术学院",
		EvidenceJSON:          "[]",
		DefinitionKey:         "school:2360:2025:设计艺术类:scope:105",
		DefinitionScopeJSON:   `{"province":"湖南","major_group":"（105）"}`,
		ResolutionScopeKey:    "",
		Version:               1,
		ImpactRuleCount:       3,
		ImpactMajorGroupCount: 2,
	}
	second := first
	second.ResolutionID = "resolution-2"
	second.DefinitionKey = "school:2360:2025:设计艺术类:scope:106"
	second.DefinitionScopeJSON = `{"province":"湖南","major_group":"（106）"}`
	second.MemberMajorNames = []string{"工艺美术", "数字媒体艺术"}
	return []MajorClassResolution{first, second}, nil
}

func (f *fakeMajorClassResolutionStore) DecideMajorClassResolution(
	_ context.Context,
	accountID string,
	resolutionID string,
	input MajorClassResolutionDecisionInput,
) (MajorClassResolution, error) {
	f.decided = input
	return MajorClassResolution{
		ResolutionID:        "resolution-2",
		UniversityID:        2360,
		UniversityName:      "长沙理工大学",
		ApplicationYear:     2025,
		SourceRevisionID:    "revision-1",
		SourceClassName:     "设计艺术类",
		NormalizedClassName: "设计艺术类",
		Status:              "AUTO_VERIFIED",
		StandardClassCode:   "1305",
		StandardClassName:   "设计学类",
		MemberMajorNames:    input.MemberMajorNames,
		EvidenceSummary:     input.Note,
		DecisionNote:        input.Note,
		ConfirmedBy:         accountID,
		Version:             2,
	}, nil
}

func TestMajorClassResolutionHTTPListsAndDecides(t *testing.T) {
	store := &fakeMajorClassResolutionStore{}
	service := attachTestEmployeeIdentity(newServiceWithIdentity(
		&fakeRunClient{},
		testIdentity{},
		AuthOptions{},
		&fakeAdminStore{roles: []string{"DATA_GOVERNANCE"}},
	))
	service.SetMajorClassResolutions(store)
	service.SetCharterImports(&fakeCharterImportStore{})
	server := newGatewayKratosServer()
	registerGatewayRoutes(server, service)
	RegisterCharterAdminRoutes(server, service)
	ts := httptest.NewServer(server)
	t.Cleanup(ts.Close)

	request, err := http.NewRequest(
		http.MethodGet,
		ts.URL+"/v1/admin/major-class-resolutions?university_query=长沙&application_year=2025&status=PROPOSED",
		nil,
	)
	if err != nil {
		t.Fatal(err)
	}
	authenticateAdminRequest(request, "governor-1")
	response, err := http.DefaultClient.Do(request)
	if err != nil {
		t.Fatal(err)
	}
	defer response.Body.Close()
	if response.StatusCode != http.StatusOK {
		var payload any
		_ = json.NewDecoder(response.Body).Decode(&payload)
		t.Fatalf("list status = %d payload = %#v", response.StatusCode, payload)
	}
	var listed struct {
		Items []MajorClassResolution `json:"items"`
	}
	if err := json.NewDecoder(response.Body).Decode(&listed); err != nil {
		t.Fatal(err)
	}
	if len(listed.Items) != 2 ||
		listed.Items[0].NormalizedClassName != "设计艺术类" ||
		listed.Items[1].NormalizedClassName != "设计艺术类" ||
		listed.Items[0].DefinitionKey == listed.Items[1].DefinitionKey ||
		listed.Items[0].DefinitionScopeJSON == "" ||
		listed.Items[1].DefinitionScopeJSON == "" {
		t.Fatalf("items = %#v", listed.Items)
	}
	if listed.Items[0].CatalogVersion != "cn-undergraduate-2025-full-v1" ||
		listed.Items[0].CatalogSourceURI !=
			"https://www.moe.gov.cn/catalog/2025" ||
		listed.Items[0].CatalogCoverageStatus != "COMPLETE" ||
		len(listed.Items[0].MemberMajors) != 2 ||
		listed.Items[0].MemberMajors[0].NationalMajorCode != "130502" {
		t.Fatalf("catalog metadata = %#v", listed.Items[0])
	}

	body := []byte(`{
		"action":"CONFIRM",
		"member_major_names":["视觉传达设计","环境设计","工艺美术","数字媒体艺术"],
		"note":"学校专业目录与国家代码族一致",
		"scope_key":"",
		"idempotency_key":"major-class-confirm-1"
	}`)
	request, err = http.NewRequest(
		http.MethodPost,
		ts.URL+"/v1/admin/major-class-resolutions/resolution-1:decide",
		bytes.NewReader(body),
	)
	if err != nil {
		t.Fatal(err)
	}
	request.Header.Set("Content-Type", "application/json")
	authenticateAdminRequest(request, "governor-1")
	response, err = http.DefaultClient.Do(request)
	if err != nil {
		t.Fatal(err)
	}
	defer response.Body.Close()
	if response.StatusCode != http.StatusOK {
		t.Fatalf("decide status = %d", response.StatusCode)
	}
	if store.decided.Action != "CONFIRM" ||
		store.decided.IdempotencyKey != "major-class-confirm-1" ||
		len(store.decided.MemberMajorNames) != 4 {
		t.Fatalf("decided = %#v", store.decided)
	}
}
