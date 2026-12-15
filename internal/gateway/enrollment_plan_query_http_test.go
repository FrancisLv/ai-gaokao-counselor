package gateway

import (
	"bytes"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestEnrollmentPlanQueryHTTPUsesPostBody(t *testing.T) {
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
		"application_year":2025,
		"province":"湖南",
		"university_name":"长沙理工大学",
		"category":"物理类",
		"batch":"本科批",
		"major_group":"（105）",
		"plan_program_type":"NORMAL",
		"major_names":["交通运输","交通工程"],
		"page":1,
		"page_size":20
	}`)
	request, err := http.NewRequest(
		http.MethodPost,
		ts.URL+"/v1/admin/enrollment-plans:query",
		bytes.NewReader(body),
	)
	if err != nil {
		t.Fatal(err)
	}
	request.Header.Set("Content-Type", "application/json")
	authenticateAdminRequest(request, "reviewer-1")
	response, err := http.DefaultClient.Do(request)
	if err != nil {
		t.Fatal(err)
	}
	defer response.Body.Close()
	if response.StatusCode != http.StatusOK {
		t.Fatalf("status = %d", response.StatusCode)
	}
	filter := admin.enrollmentPlanFilter
	if filter.ApplicationYear != 2025 ||
		filter.Province != "湖南" ||
		filter.UniversityName != "长沙理工大学" ||
		filter.Category != "物理类" ||
		filter.Batch != "本科批" ||
		filter.MajorGroup != "（105）" ||
		filter.ProgramType != "NORMAL" ||
		len(filter.MajorNames) != 2 ||
		filter.MajorNames[0] != "交通运输" ||
		filter.MajorNames[1] != "交通工程" {
		t.Fatalf("filter = %#v", filter)
	}
}

func TestEnrollmentPlanQueryHTTPRejectsInvalidPageSizes(t *testing.T) {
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

	for _, body := range []string{
		`{"page_size":-1}`,
		`{"page_size":101}`,
	} {
		request, err := http.NewRequest(
			http.MethodPost,
			ts.URL+"/v1/admin/enrollment-plans:query",
			strings.NewReader(body),
		)
		if err != nil {
			t.Fatal(err)
		}
		request.Header.Set("Content-Type", "application/json")
		authenticateAdminRequest(request, "reviewer-1")
		response, err := http.DefaultClient.Do(request)
		if err != nil {
			t.Fatal(err)
		}
		payload, readErr := io.ReadAll(response.Body)
		closeErr := response.Body.Close()
		if readErr != nil || closeErr != nil {
			t.Fatal(readErr, closeErr)
		}
		if response.StatusCode != http.StatusBadRequest {
			t.Fatalf(
				"body %s: status = %d, response = %s",
				body,
				response.StatusCode,
				payload,
			)
		}
		if !strings.Contains(string(payload), "INVALID_PAGE_SIZE") {
			t.Fatalf("body %s: response = %s", body, payload)
		}
	}
}
