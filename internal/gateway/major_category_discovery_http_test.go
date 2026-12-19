package gateway

import (
	"bytes"
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"
)

type fakeMajorCategoryDiscoveryJobStore struct {
	accountID  string
	filter     MajorCategoryDiscoveryJobFilter
	items      []MajorCategoryDiscoveryJob
	retryJobID string
	retryBody  [2]string
}

func (f *fakeMajorCategoryDiscoveryJobStore) ListMajorCategoryDiscoveryJobs(
	_ context.Context,
	accountID string,
	filter MajorCategoryDiscoveryJobFilter,
) ([]MajorCategoryDiscoveryJob, error) {
	f.accountID = accountID
	f.filter = filter
	return f.items, nil
}

func (f *fakeMajorCategoryDiscoveryJobStore) RetryMajorCategoryDiscoveryJob(
	_ context.Context,
	accountID string,
	jobID string,
	reason string,
	idempotencyKey string,
) (MajorCategoryDiscoveryJob, error) {
	f.accountID = accountID
	f.retryJobID = jobID
	f.retryBody = [2]string{reason, idempotencyKey}
	if len(f.items) > 0 {
		item := f.items[0]
		item.Status = MajorCategoryDiscoveryStatusQueued
		return item, nil
	}
	return MajorCategoryDiscoveryJob{
		JobID:  jobID,
		Status: MajorCategoryDiscoveryStatusQueued,
	}, nil
}

func TestMajorCategoryDiscoveryHTTPListsAndRetries(t *testing.T) {
	store := &fakeMajorCategoryDiscoveryJobStore{
		items: []MajorCategoryDiscoveryJob{{
			JobID:             "discovery-job-1",
			UniversityID:      1676,
			UniversityName:    "北京工业大学",
			ApplicationYear:   2025,
			TriggerClassNames: []string{"材料类"},
			Status:            MajorCategoryDiscoveryStatusNeedsMaterial,
			AttemptCount:      3,
			MaxAttempts:       3,
			ProgressStage:     "NEEDS_MATERIAL",
			SourceCandidates:  []MajorCategoryDiscoverySourceCandidate{},
			AttemptHistory:    []MajorCategoryDiscoveryAttempt{},
			HTTPMetadata:      json.RawMessage(`{}`),
			ResultJSON:        json.RawMessage(`{}`),
			CreatedBy:         "worker",
			CreatedAt:         time.Now().UTC(),
			UpdatedAt:         time.Now().UTC(),
		}},
	}
	service := attachTestEmployeeIdentity(newServiceWithIdentity(
		&fakeRunClient{},
		testIdentity{},
		AuthOptions{},
		&fakeAdminStore{roles: []string{"DATA_GOVERNANCE"}},
	))
	service.SetMajorCategoryDiscoveryJobs(store)
	server := newGatewayKratosServer()
	RegisterMajorCategoryDiscoveryAdminRoutes(server, service)
	ts := httptest.NewServer(server)
	t.Cleanup(ts.Close)

	request, err := http.NewRequest(
		http.MethodGet,
		ts.URL+"/v1/admin/major-category-discovery-jobs?university_query=北京&application_year=2025&status=NEEDS_MATERIAL",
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
	if response.StatusCode != http.StatusOK ||
		store.accountID != "governor-1" ||
		store.filter.UniversityQuery != "北京" ||
		store.filter.ApplicationYear != 2025 ||
		store.filter.Status != "NEEDS_MATERIAL" {
		t.Fatalf(
			"status=%d filter=%#v account=%s",
			response.StatusCode,
			store.filter,
			store.accountID,
		)
	}

	body := []byte(`{
		"reason":"重新发现官方目录",
		"idempotency_key":"discovery-retry-1"
	}`)
	request, err = http.NewRequest(
		http.MethodPost,
		ts.URL+"/v1/admin/major-category-discovery-jobs/discovery-job-1:retry",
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
	if response.StatusCode != http.StatusOK ||
		store.retryJobID != "discovery-job-1" ||
		store.retryBody != [2]string{
			"重新发现官方目录",
			"discovery-retry-1",
		} {
		t.Fatalf(
			"status=%d retry=%s body=%#v",
			response.StatusCode,
			store.retryJobID,
			store.retryBody,
		)
	}
}
