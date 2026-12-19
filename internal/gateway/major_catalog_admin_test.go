package gateway

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"
)

type fakeNationalMajorCatalogStore struct {
	requestedVersion string
	view             NationalMajorCatalogView
}

func (f *fakeNationalMajorCatalogStore) GetNationalMajorCatalog(
	_ context.Context,
	_ string,
	requestedVersion string,
) (NationalMajorCatalogView, error) {
	f.requestedVersion = requestedVersion
	return f.view, nil
}

func TestNationalMajorCatalogHTTPReturnsVersionsAndClasses(t *testing.T) {
	createdAt := time.Date(2026, 12, 19, 6, 1, 20, 0, time.UTC)
	store := &fakeNationalMajorCatalogStore{
		view: NationalMajorCatalogView{
			CatalogVersion: "cn-undergraduate-2025-full-v1",
			Versions: []NationalMajorCatalogVersion{{
				CatalogVersion:            "cn-undergraduate-2025-full-v1",
				EffectiveYear:             2025,
				SourceURI:                 "https://www.moe.gov.cn/catalog/2025.pdf",
				ContentSHA256:             "a111111111111111111111111111111111111111111111111111111111111111",
				CoverageStatus:            "COMPLETE",
				IsSealed:                  true,
				CreatedAt:                 createdAt,
				ClassCount:                1,
				MajorCount:                2,
				BasicMajorCount:           1,
				SpecialMajorCount:         1,
				StateControlledMajorCount: 0,
			}},
			Classes: []NationalMajorCatalogClass{{
				ClassCode:  "0809",
				ClassName:  "计算机类",
				ClassOrder: 1,
				MajorCount: 2,
				Majors: []NationalMajorCatalogMajor{
					{
						MajorCode:   "080901",
						MajorName:   "计算机科学与技术",
						MajorType:   "BASIC",
						MemberOrder: 1,
					},
					{
						MajorCode:   "080904K",
						MajorName:   "信息安全",
						MajorType:   "STATE_CONTROLLED",
						MemberOrder: 2,
					},
				},
			}},
		},
	}
	service := attachTestEmployeeIdentity(newServiceWithIdentity(
		&fakeRunClient{},
		testIdentity{},
		AuthOptions{},
		&fakeAdminStore{roles: []string{"RULE_REVIEWER"}},
	))
	service.SetNationalMajorCatalogs(store)
	service.SetCharterImports(&fakeCharterImportStore{})
	server := newGatewayKratosServer()
	registerGatewayRoutes(server, service)
	RegisterCharterAdminRoutes(server, service)
	ts := httptest.NewServer(server)
	t.Cleanup(ts.Close)

	request, err := http.NewRequest(
		http.MethodGet,
		ts.URL+"/v1/admin/major-catalogs?"+
			"catalog_version=cn-undergraduate-2025-full-v1",
		nil,
	)
	if err != nil {
		t.Fatal(err)
	}
	authenticateAdminRequest(request, "reviewer-1")
	response, err := http.DefaultClient.Do(request)
	if err != nil {
		t.Fatal(err)
	}
	defer response.Body.Close()
	if response.StatusCode != http.StatusOK {
		t.Fatalf("status = %d", response.StatusCode)
	}
	var payload NationalMajorCatalogView
	if err := json.NewDecoder(response.Body).Decode(&payload); err != nil {
		t.Fatal(err)
	}
	if store.requestedVersion !=
		"cn-undergraduate-2025-full-v1" {
		t.Fatalf(
			"requested version = %q",
			store.requestedVersion,
		)
	}
	if payload.CatalogVersion !=
		"cn-undergraduate-2025-full-v1" ||
		len(payload.Versions) != 1 ||
		payload.Versions[0].ClassCount != 1 ||
		payload.Versions[0].MajorCount != 2 ||
		len(payload.Classes) != 1 ||
		payload.Classes[0].ClassName != "计算机类" ||
		len(payload.Classes[0].Majors) != 2 ||
		payload.Classes[0].Majors[1].MajorCode != "080904K" {
		t.Fatalf("payload = %#v", payload)
	}
}
