package gateway

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"reflect"
	"testing"
	"time"
)

type fakeAcademicUnitResolutionStore struct {
	filter  AcademicUnitResolutionFilter
	decided AcademicUnitResolutionDecisionInput
}

func (f *fakeAcademicUnitResolutionStore) ListAcademicUnitResolutions(
	_ context.Context,
	_ string,
	filter AcademicUnitResolutionFilter,
) ([]AcademicUnitResolution, error) {
	f.filter = filter
	return []AcademicUnitResolution{{
		ResolutionID:       "resolution-1",
		UniversityID:       1676,
		UniversityName:     "北京工业大学",
		ApplicationYear:    2025,
		SourceRevisionID:   "revision-1",
		SourceUnitName:     "北京工业大学北京-都柏林国际学院",
		NormalizedUnitName: "北京工业大学北京-都柏林国际学院",
		Status:             "PROPOSED",
		MemberOfferings: []AcademicUnitPlanOffering{{
			MajorName:       "电子信息工程",
			PlanProgramType: "OTHER",
		}},
		AvailableProvinces:  []string{"湖南"},
		NotOfferedProvinces: []string{},
		Version:             1,
	}}, nil
}

func (f *fakeAcademicUnitResolutionStore) DecideAcademicUnitResolution(
	_ context.Context,
	accountID string,
	_ string,
	input AcademicUnitResolutionDecisionInput,
) (AcademicUnitResolution, error) {
	f.decided = input
	return AcademicUnitResolution{
		ResolutionID:       "resolution-2",
		UniversityID:       1676,
		UniversityName:     "北京工业大学",
		ApplicationYear:    2025,
		SourceRevisionID:   "revision-1",
		SourceUnitName:     "北京工业大学北京-都柏林国际学院",
		NormalizedUnitName: "北京工业大学北京-都柏林国际学院",
		Status:             "CONFIRMED",
		MemberOfferings:    input.MemberOfferings,
		DecisionNote:       input.Note,
		ConfirmedBy:        accountID,
		Version:            2,
	}, nil
}

func TestAcademicUnitResolutionHTTPListsAndDecides(t *testing.T) {
	store := &fakeAcademicUnitResolutionStore{}
	service := attachTestEmployeeIdentity(newServiceWithIdentity(
		&fakeRunClient{},
		testIdentity{},
		AuthOptions{},
		&fakeAdminStore{roles: []string{"DATA_GOVERNANCE"}},
	))
	service.SetAcademicUnitResolutions(store)
	service.SetCharterImports(&fakeCharterImportStore{})
	server := newGatewayKratosServer()
	registerGatewayRoutes(server, service)
	RegisterCharterAdminRoutes(server, service)
	ts := httptest.NewServer(server)
	t.Cleanup(ts.Close)

	request, err := http.NewRequest(
		http.MethodGet,
		ts.URL+"/v1/admin/academic-unit-resolutions?"+
			"university_query=北京工业大学"+
			"&application_year=2025&status=PROPOSED"+
			"&include_history=true&limit=50",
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
		t.Fatalf(
			"list status = %d payload = %#v",
			response.StatusCode,
			payload,
		)
	}
	var listed struct {
		Items []AcademicUnitResolution `json:"items"`
	}
	if err := json.NewDecoder(response.Body).Decode(&listed); err != nil {
		t.Fatal(err)
	}
	if len(listed.Items) != 1 ||
		listed.Items[0].NormalizedUnitName !=
			"北京工业大学北京-都柏林国际学院" {
		t.Fatalf("items = %#v", listed.Items)
	}
	if store.filter.UniversityQuery != "北京工业大学" ||
		store.filter.ApplicationYear != 2025 ||
		store.filter.Status != "PROPOSED" ||
		!store.filter.IncludeHistory ||
		store.filter.Limit != 50 {
		t.Fatalf("filter = %#v", store.filter)
	}

	for _, action := range []string{"CONFIRM", "ADJUST", "NOT_OFFERED"} {
		body, err := json.Marshal(map[string]any{
			"action": action,
			"member_offerings": []map[string]string{{
				"major_name":        "电子信息工程",
				"plan_program_type": "OTHER",
			}},
			"province":        "湖南",
			"note":            "核对 2025 年招生计划",
			"idempotency_key": "academic-unit-" + action,
		})
		if err != nil {
			t.Fatal(err)
		}
		request, err = http.NewRequest(
			http.MethodPost,
			ts.URL+"/v1/admin/academic-unit-resolutions/"+
				"resolution-1:decide",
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
		if response.StatusCode != http.StatusOK {
			var payload any
			_ = json.NewDecoder(response.Body).Decode(&payload)
			response.Body.Close()
			t.Fatalf(
				"decide %s status = %d payload = %#v",
				action,
				response.StatusCode,
				payload,
			)
		}
		response.Body.Close()
		if store.decided.Action != action ||
			store.decided.Province != "湖南" ||
			store.decided.IdempotencyKey !=
				"academic-unit-"+action ||
			len(store.decided.MemberOfferings) != 1 {
			t.Fatalf("decided %s = %#v", action, store.decided)
		}
	}
}

func TestAcademicUnitOfferingKeyMatchesCanonicalPlanIdentity(t *testing.T) {
	expected := academicUnitOfferingKey("电子信息工程", "OTHER")
	for _, majorName := range []string{
		"电子信息工程",
		" 电子 信息工程 ",
		"电子信息工程专业",
		"电子信息工程（专业）",
	} {
		got := academicUnitOfferingKey(majorName, " OTHER ")
		if majorName == "电子信息工程（专业）" {
			if got == expected {
				t.Fatalf(
					"parenthetical qualifier must remain distinct: %q",
					got,
				)
			}
			continue
		}
		if got != expected {
			t.Fatalf("key %q = %q, want %q", majorName, got, expected)
		}
	}
}

type fakeAcademicUnitResolutionRow struct {
	values []any
}

func (r fakeAcademicUnitResolutionRow) Scan(dest ...any) error {
	if len(dest) != len(r.values) {
		return fmt.Errorf(
			"scan destination count = %d, want %d",
			len(dest),
			len(r.values),
		)
	}
	for index, value := range r.values {
		target := reflect.ValueOf(dest[index])
		if target.Kind() != reflect.Pointer || target.IsNil() {
			return fmt.Errorf("scan destination %d is not a pointer", index)
		}
		if value == nil {
			target.Elem().SetZero()
			continue
		}
		source := reflect.ValueOf(value)
		if !source.Type().AssignableTo(target.Elem().Type()) {
			return fmt.Errorf(
				"scan destination %d type = %s, value type = %s",
				index,
				target.Elem().Type(),
				source.Type(),
			)
		}
		target.Elem().Set(source)
	}
	return nil
}

func TestScanAcademicUnitResolutionMapsProvincesAndOfferings(t *testing.T) {
	createdAt := time.Date(2026, 12, 19, 10, 0, 0, 0, time.UTC)
	row := fakeAcademicUnitResolutionRow{values: []any{
		"resolution-1",
		int64(1676),
		"北京工业大学",
		2025,
		"revision-1",
		"北京工业大学北京-都柏林国际学院",
		"北京工业大学北京-都柏林国际学院",
		"PROPOSED",
		`[{"major_name":"电子信息工程","plan_program_type":"OTHER"}]`,
		"学院事实与招生计划形成唯一候选",
		`[{"kind":"CHARTER_FACT"}]`,
		"evidence-sha-256",
		"plan-snapshot-sha-256",
		1,
		"",
		"",
		(*time.Time)(nil),
		createdAt,
		`["湖南"]`,
		`[{"major_name":"电子信息工程","plan_program_type":"OTHER","tuition":95000,"major_groups":["（203）"]}]`,
		`[]`,
		1,
		1,
	}}

	item, err := scanAcademicUnitResolution(row)
	if err != nil {
		t.Fatalf("scanAcademicUnitResolution() error = %v", err)
	}
	if len(item.AvailableProvinces) != 1 ||
		item.AvailableProvinces[0] != "湖南" {
		t.Fatalf(
			"available provinces = %#v",
			item.AvailableProvinces,
		)
	}
	if len(item.AvailableOfferings) != 1 ||
		item.AvailableOfferings[0].MajorName != "电子信息工程" ||
		item.AvailableOfferings[0].Tuition != 95000 {
		t.Fatalf(
			"available offerings = %#v",
			item.AvailableOfferings,
		)
	}
}
