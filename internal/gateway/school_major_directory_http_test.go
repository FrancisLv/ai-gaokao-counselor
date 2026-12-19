package gateway

import (
	"bytes"
	"context"
	"encoding/base64"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"reflect"
	"strings"
	"testing"
	"time"
)

type fakeSchoolMajorDirectoryStore struct {
	accountID       string
	filter          SchoolMajorDirectorySnapshotFilter
	imported        SchoolMajorDirectoryImportInput
	snapshotID      string
	modelInput      SchoolMajorDirectoryModelInput
	detail          SchoolMajorDirectorySnapshotDetail
	raw             SchoolMajorDirectoryRawContent
	listResult      []SchoolMajorDirectorySnapshot
	snapshotIDInput string
}

func (f *fakeSchoolMajorDirectoryStore) ListSchoolMajorDirectorySnapshots(
	_ context.Context,
	accountID string,
	filter SchoolMajorDirectorySnapshotFilter,
) ([]SchoolMajorDirectorySnapshot, error) {
	f.accountID = accountID
	f.filter = filter
	return f.listResult, nil
}

func (f *fakeSchoolMajorDirectoryStore) GetSchoolMajorDirectorySnapshot(
	_ context.Context,
	accountID string,
	snapshotID string,
) (SchoolMajorDirectorySnapshotDetail, error) {
	f.accountID = accountID
	f.snapshotIDInput = snapshotID
	return f.detail, nil
}

func (f *fakeSchoolMajorDirectoryStore) ImportSchoolMajorDirectorySnapshot(
	_ context.Context,
	accountID string,
	input SchoolMajorDirectoryImportInput,
) (SchoolMajorDirectorySnapshotDetail, error) {
	f.accountID = accountID
	f.imported = input
	return f.detail, nil
}

func (f *fakeSchoolMajorDirectoryStore) RecordSchoolMajorDirectoryModelCandidates(
	_ context.Context,
	accountID string,
	snapshotID string,
	input SchoolMajorDirectoryModelInput,
) (SchoolMajorDirectorySnapshotDetail, error) {
	f.accountID = accountID
	f.snapshotID = snapshotID
	f.modelInput = input
	return f.detail, nil
}

func (f *fakeSchoolMajorDirectoryStore) GetSchoolMajorDirectoryRawContent(
	_ context.Context,
	accountID string,
	snapshotID string,
) (SchoolMajorDirectoryRawContent, error) {
	f.accountID = accountID
	f.snapshotIDInput = snapshotID
	return f.raw, nil
}

func schoolMajorDirectoryTestDetail() SchoolMajorDirectorySnapshotDetail {
	now := time.Date(2026, 12, 19, 8, 0, 0, 0, time.UTC)
	return SchoolMajorDirectorySnapshotDetail{
		SchoolMajorDirectorySnapshot: SchoolMajorDirectorySnapshot{
			SnapshotID:             "snapshot-1",
			UniversityID:           1676,
			UniversityName:         "北京工业大学",
			ApplicationYear:        2025,
			SourceURL:              "https://admissions.bjut.edu.cn/directory.html",
			SourceVersion:          "2025-v1",
			FetchedAt:              now,
			MediaType:              "text/html",
			FileName:               "directory.html",
			ContentSHA256:          strings.Repeat("a", 64),
			ContentSize:            128,
			ParserVersion:          schoolMajorDirectoryParserVersion,
			LatestRunID:            "run-1",
			LatestExtractionMethod: SchoolMajorDirectoryMethodDeterministic,
			LatestStatus:           SchoolMajorDirectoryStatusParsed,
			CandidateCount:         1,
			RawContentURL:          "/v1/admin/school-major-directories/snapshot-1/raw",
			CreatedBy:              "governor-1",
			CreatedAt:              now,
		},
		Runs: []SchoolMajorDirectoryExtractionRun{{
			RunID:            "run-1",
			SnapshotID:       "snapshot-1",
			ExtractionMethod: SchoolMajorDirectoryMethodDeterministic,
			ParserVersion:    schoolMajorDirectoryParserVersion,
			Status:           SchoolMajorDirectoryStatusParsed,
			Candidates: []SchoolMajorDirectoryCandidate{{
				ClassName:           "材料类",
				NormalizedClassName: "材料类",
				Complete:            true,
				Members: []SchoolMajorDirectoryMember{{
					SchoolMajorName: "材料科学与工程",
					BaseMajorName:   "材料科学与工程",
				}},
				Evidence: []SchoolMajorDirectoryEvidence{{
					Quote: "材料类 | 材料科学与工程",
				}},
				ExtractionMethod: SchoolMajorDirectoryMethodDeterministic,
			}},
			Issues:       []SchoolMajorDirectoryIssue{},
			OutputSHA256: strings.Repeat("b", 64),
			CreatedBy:    "governor-1",
			CreatedAt:    now,
		}},
	}
}

func newSchoolMajorDirectoryHTTPServer(
	t *testing.T,
	store SchoolMajorDirectoryStore,
) (*httptest.Server, *Service) {
	t.Helper()
	service := attachTestEmployeeIdentity(newServiceWithIdentity(
		&fakeRunClient{},
		testIdentity{},
		AuthOptions{},
		&fakeAdminStore{roles: []string{"DATA_GOVERNANCE"}},
	))
	service.SetSchoolMajorDirectories(store)
	server := newGatewayKratosServer()
	RegisterSchoolMajorDirectoryAdminRoutes(server, service)
	ts := httptest.NewServer(server)
	t.Cleanup(ts.Close)
	return ts, service
}

func TestSchoolMajorDirectoryHTTPImportsSnapshot(t *testing.T) {
	store := &fakeSchoolMajorDirectoryStore{
		detail: schoolMajorDirectoryTestDetail(),
	}
	ts, _ := newSchoolMajorDirectoryHTTPServer(t, store)
	raw := []byte("材料类：包含专业：材料科学与工程")
	body, err := json.Marshal(map[string]any{
		"university_id":    1676,
		"application_year": 2025,
		"file_name":        "directory.txt",
		"media_type":       "text/plain",
		"content_base64":   base64.StdEncoding.EncodeToString(raw),
		"source_url":       "https://admissions.bjut.edu.cn/directory.txt",
		"source_version":   "2025-v1",
		"fetched_at":       "2026-12-19T08:00:00Z",
		"discovery_job_id": "discovery-job-1",
	})
	if err != nil {
		t.Fatal(err)
	}
	request, err := http.NewRequest(
		http.MethodPost,
		ts.URL+"/v1/admin/school-major-directories:import",
		bytes.NewReader(body),
	)
	if err != nil {
		t.Fatal(err)
	}
	request.Header.Set("Content-Type", "application/json")
	authenticateAdminRequest(request, "governor-1")
	response, err := http.DefaultClient.Do(request)
	if err != nil {
		t.Fatal(err)
	}
	defer response.Body.Close()
	if response.StatusCode != http.StatusOK {
		t.Fatalf("status = %d", response.StatusCode)
	}
	if store.accountID != "governor-1" ||
		store.imported.UniversityID != 1676 ||
		store.imported.ApplicationYear != 2025 ||
		!reflect.DeepEqual(store.imported.Content, raw) ||
		store.imported.SourceVersion != "2025-v1" ||
		store.imported.DiscoveryJobID != "discovery-job-1" ||
		store.imported.SourceURL !=
			"https://admissions.bjut.edu.cn/directory.txt" {
		t.Fatalf("imported = %#v", store.imported)
	}
}

func TestSchoolMajorDirectoryHTTPRecordsModelCandidates(t *testing.T) {
	store := &fakeSchoolMajorDirectoryStore{
		detail: schoolMajorDirectoryTestDetail(),
	}
	ts, _ := newSchoolMajorDirectoryHTTPServer(t, store)
	body := []byte(`{
		"candidates":[{
			"class_name":"材料类",
			"member_major_names":["材料科学与工程"],
			"complete":true,
			"evidence":[{"quote":"材料类：包含专业：材料科学与工程"}]
		}]
	}`)
	request, err := http.NewRequest(
		http.MethodPost,
		ts.URL+"/v1/admin/school-major-directories/snapshot-1:model-candidates",
		bytes.NewReader(body),
	)
	if err != nil {
		t.Fatal(err)
	}
	request.Header.Set("Content-Type", "application/json")
	authenticateAdminRequest(request, "governor-1")
	response, err := http.DefaultClient.Do(request)
	if err != nil {
		t.Fatal(err)
	}
	defer response.Body.Close()
	if response.StatusCode != http.StatusOK {
		t.Fatalf("status = %d", response.StatusCode)
	}
	if store.snapshotID != "snapshot-1" ||
		len(store.modelInput.Candidates) != 1 ||
		store.modelInput.Candidates[0].ClassName != "材料类" {
		t.Fatalf("model input = %#v snapshot = %s", store.modelInput, store.snapshotID)
	}
}

func TestSchoolMajorDirectoryHTTPReturnsOriginalSnapshotSafely(t *testing.T) {
	store := &fakeSchoolMajorDirectoryStore{
		raw: SchoolMajorDirectoryRawContent{
			FileName:    "directory.html",
			MediaType:   "text/html",
			Content:     []byte("<html><script>alert(1)</script></html>"),
			SHA256:      strings.Repeat("c", 64),
			ContentSize: 39,
		},
	}
	ts, _ := newSchoolMajorDirectoryHTTPServer(t, store)
	request, err := http.NewRequest(
		http.MethodGet,
		ts.URL+"/v1/admin/school-major-directories/snapshot-1/raw",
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
		response.Header.Get("Content-Type") != "text/html" ||
		!strings.Contains(
			response.Header.Get("Content-Disposition"),
			"directory.html",
		) ||
		response.Header.Get("Content-Security-Policy") != "sandbox" ||
		response.Header.Get("X-Content-SHA256") != strings.Repeat("c", 64) {
		t.Fatalf(
			"status=%d headers=%#v",
			response.StatusCode,
			response.Header,
		)
	}
}

func TestSchoolMajorDirectoryHTTPListsWithPrincipal(t *testing.T) {
	store := &fakeSchoolMajorDirectoryStore{
		listResult: []SchoolMajorDirectorySnapshot{
			schoolMajorDirectoryTestDetail().
				SchoolMajorDirectorySnapshot,
		},
	}
	ts, _ := newSchoolMajorDirectoryHTTPServer(t, store)
	request, err := http.NewRequest(
		http.MethodGet,
		ts.URL+"/v1/admin/school-major-directories?university_query=北京&application_year=2025",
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
		store.filter.ApplicationYear != 2025 {
		t.Fatalf(
			"status=%d account=%s filter=%#v",
			response.StatusCode,
			store.accountID,
			store.filter,
		)
	}
}
