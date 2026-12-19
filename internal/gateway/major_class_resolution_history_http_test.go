package gateway

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"
)

type fakeMajorClassResolutionHistoryStore struct {
	filter MajorClassResolutionHistoryFilter
	view   MajorClassResolutionHistoryView
}

func (f *fakeMajorClassResolutionHistoryStore) GetMajorClassResolutionHistory(
	_ context.Context,
	_ string,
	filter MajorClassResolutionHistoryFilter,
) (MajorClassResolutionHistoryView, error) {
	f.filter = filter
	return f.view, nil
}

func TestMajorClassResolutionHistoryHTTPReturnsVersionChains(
	t *testing.T,
) {
	store := &fakeMajorClassResolutionHistoryStore{
		view: MajorClassResolutionHistoryView{
			Changes: []MajorClassDependencyChangeEvent{{
				EventID:              "event-1",
				UniversityName:       "北京工业大学",
				ApplicationYear:      2025,
				ChangeKind:           "OFFICIAL_SNAPSHOT",
				AffectedClassNames:   []string{"材料类"},
				AffectedProvinces:    []string{"湖南"},
				RequeuedRuleSetCount: 2,
				Payload:              json.RawMessage(`{"snapshot_id":"snapshot-2"}`),
			}},
			RecomputeJobs: []MajorClassResolutionRecomputeJobView{{
				JobID:                "job-1",
				UniversityName:       "北京工业大学",
				ApplicationYear:      2025,
				Status:               "SUCCEEDED",
				Generation:           2,
				AffectedClassNames:   []string{"材料类"},
				AffectedProvinces:    []string{"湖南"},
				NewVersionCount:      1,
				RequeuedRuleSetCount: 2,
			}},
			VersionChains: []MajorClassResolutionVersionChain{{
				DefinitionKey:       "school:1676:2025:材料类",
				UniversityName:      "北京工业大学",
				ApplicationYear:     2025,
				NormalizedClassName: "材料类",
				CurrentVersion:      2,
				Versions: []MajorClassResolutionDependencySummary{
					{
						ResolutionID:    "resolution-2",
						Version:         2,
						Status:          "AUTO_VERIFIED",
						Current:         true,
						CreatedAt:       time.Now().UTC(),
						PlanRevisionIDs: []string{"adr_revision_2"},
					},
					{
						ResolutionID:    "resolution-1",
						Version:         1,
						Status:          "AUTO_VERIFIED",
						PlanRevisionIDs: []string{"adr_revision_1"},
					},
				},
			}},
		},
	}
	service := attachTestEmployeeIdentity(newServiceWithIdentity(
		&fakeRunClient{},
		testIdentity{},
		AuthOptions{},
		&fakeAdminStore{roles: []string{"DATA_GOVERNANCE"}},
	))
	service.SetMajorClassResolutionHistory(store)
	service.SetCharterImports(&fakeCharterImportStore{})
	server := newGatewayKratosServer()
	registerGatewayRoutes(server, service)
	RegisterCharterAdminRoutes(server, service)
	ts := httptest.NewServer(server)
	t.Cleanup(ts.Close)

	request, err := http.NewRequest(
		http.MethodGet,
		ts.URL+"/v1/admin/major-class-resolution-history?university_query=北京工业&application_year=2025&limit=20",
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
		t.Fatalf("status = %d", response.StatusCode)
	}
	if store.filter.UniversityQuery != "北京工业" ||
		store.filter.ApplicationYear != 2025 ||
		store.filter.Limit != 20 {
		t.Fatalf("filter = %#v", store.filter)
	}
	var view MajorClassResolutionHistoryView
	if err := json.NewDecoder(response.Body).Decode(&view); err != nil {
		t.Fatal(err)
	}
	if len(view.Changes) != 1 ||
		len(view.RecomputeJobs) != 1 ||
		view.RecomputeJobs[0].Generation != 2 ||
		len(view.VersionChains) != 1 ||
		len(view.VersionChains[0].Versions) != 2 ||
		!view.VersionChains[0].Versions[0].Current {
		t.Fatalf("view = %#v", view)
	}
}
