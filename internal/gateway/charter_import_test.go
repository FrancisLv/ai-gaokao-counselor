package gateway

import (
	"testing"
)

func TestBuildCharterImportPlanComputesHashAndSourceStatus(t *testing.T) {
	plan, err := buildCharterImportPlan(CharterImportRequest{
		SourceChannel: "MANUAL_UPLOAD",
		Actor:         "reviewer-1",
		Manifest: CharterImportManifest{
			SchemaVersion: 1,
			Documents: []CharterManifestDocument{
				charterManifestDocument("charter.txt", "https://example.edu.cn/charter"),
				charterManifestDocument("no-url.txt", ""),
			},
		},
		Files: map[string]CharterSourceFile{
			"charter.txt": {
				MediaType: "text/plain",
				Content:   []byte("湖南大学2025年普通本科招生章程"),
			},
			"no-url.txt": {
				MediaType: "text/plain",
				Content:   []byte("没有来源地址的测试章程"),
			},
		},
	})
	if err != nil {
		t.Fatal(err)
	}
	if len(plan.Items) != 2 {
		t.Fatalf("items = %d", len(plan.Items))
	}
	if plan.Items[0].Revision.ProvenanceStatus != "SOURCE_DECLARED" ||
		plan.Items[0].Revision.Status != "STAGED" {
		t.Fatalf("source item = %#v", plan.Items[0].Revision)
	}
	if plan.Items[1].Revision.ProvenanceStatus != "UNVERIFIED_SOURCE" ||
		plan.Items[1].Revision.Status != "UNVERIFIED_SOURCE" {
		t.Fatalf("unverified item = %#v", plan.Items[1].Revision)
	}
	if len(plan.Items[0].Revision.FileSHA256) != 64 {
		t.Fatalf("hash = %q", plan.Items[0].Revision.FileSHA256)
	}
	if plan.PlanSHA256 == "" || plan.ImportID == "" {
		t.Fatalf("import identity missing: %#v", plan)
	}
}

func TestBuildCharterImportPlanKeepsGoodFilesAndMarksBadFilesFailed(t *testing.T) {
	document := charterManifestDocument("missing.txt", "https://example.edu.cn/charter")
	plan, err := buildCharterImportPlan(CharterImportRequest{
		SourceChannel: "BULK_IMPORT",
		Actor:         "importer-1",
		Manifest: CharterImportManifest{
			SchemaVersion: 1,
			Documents: []CharterManifestDocument{
				document,
				charterManifestDocument(
					"charter.txt",
					"https://example.edu.cn/charter",
				),
			},
		},
		Files: map[string]CharterSourceFile{
			"charter.txt": {
				MediaType: "text/plain",
				Content:   []byte("有效章程正文"),
			},
		},
	})
	if err != nil {
		t.Fatal(err)
	}
	if plan.Items[0].Status != "FAILED" ||
		plan.Items[0].ErrorCode != "FILE_MISSING" ||
		plan.Items[1].Status != "STAGED" {
		t.Fatalf("items = %#v", plan.Items)
	}

	document = charterManifestDocument("charter.docx", "https://example.edu.cn/charter")
	plan, err = buildCharterImportPlan(CharterImportRequest{
		SourceChannel: "BULK_IMPORT",
		Actor:         "importer-1",
		Manifest: CharterImportManifest{
			SchemaVersion: 1,
			Documents:     []CharterManifestDocument{document},
		},
		Files: map[string]CharterSourceFile{
			"charter.docx": {
				MediaType: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
				Content:   []byte("not supported"),
			},
		},
	})
	if err != nil {
		t.Fatal(err)
	}
	if plan.Items[0].Status != "FAILED" ||
		plan.Items[0].ErrorCode != "UNSUPPORTED_FILE_TYPE" {
		t.Fatalf("unsupported item = %#v", plan.Items[0])
	}
}

func TestCharterImportBatchStatusMarksMixedParsedAndUnverifiedAsPartial(t *testing.T) {
	status := charterImportBatchStatus([]string{
		"PARSED",
		"PARSED",
		"UNVERIFIED_SOURCE",
	})
	if status != "PARTIAL" {
		t.Fatalf("status = %q, want PARTIAL", status)
	}
}

func TestCharterImportBatchStatusMarksFullySupersededAsSuperseded(t *testing.T) {
	status := charterImportBatchStatus([]string{"SUPERSEDED"})
	if status != "SUPERSEDED" {
		t.Fatalf("status = %q, want SUPERSEDED", status)
	}
}

func TestCharterImportBatchStatusTracksPublishedItems(t *testing.T) {
	tests := []struct {
		name     string
		statuses []string
		want     string
	}{
		{
			name:     "all published",
			statuses: []string{"PUBLISHED", "PUBLISHED"},
			want:     "PUBLISHED",
		},
		{
			name:     "published and waiting for review",
			statuses: []string{"PUBLISHED", "REVIEW_READY"},
			want:     "REVIEW_READY",
		},
		{
			name:     "all waiting for review",
			statuses: []string{"REVIEW_READY"},
			want:     "REVIEW_READY",
		},
		{
			name:     "published with failure",
			statuses: []string{"PUBLISHED", "FAILED"},
			want:     "PARTIAL",
		},
	}
	for _, test := range tests {
		t.Run(test.name, func(t *testing.T) {
			if got := charterImportBatchStatus(test.statuses); got != test.want {
				t.Fatalf("status = %q, want %q", got, test.want)
			}
		})
	}
}

func TestRetryableFailedCharterImportOnlyRetriesEmptyFailure(t *testing.T) {
	if !retryableFailedCharterImport(CharterImportBatch{Status: "FAILED"}) {
		t.Fatal("empty FAILED import should be retryable")
	}
	if retryableFailedCharterImport(CharterImportBatch{
		Status: "FAILED",
		Items:  []CharterImportItem{{Status: "FAILED"}},
	}) {
		t.Fatal("FAILED import with recorded item errors should be terminal")
	}
	if retryableFailedCharterImport(CharterImportBatch{Status: "PARSED"}) {
		t.Fatal("successful import must not be retried")
	}
}

func charterManifestDocument(
	fileName string,
	sourceURI string,
) CharterManifestDocument {
	return CharterManifestDocument{
		UniversityID:    1001,
		SchoolID:        "31",
		ApplicationYear: 2025,
		Title:           "测试大学2025年普通本科招生章程",
		Provinces:       []string{"湖南"},
		Categories:      []string{"物理类", "历史类"},
		Batches:         []string{"本科批"},
		SourceURI:       sourceURI,
		AcquiredAt:      "2026-11-24T10:00:00+08:00",
		AcquiredMethod:  "OFFICIAL_WEBSITE_DOWNLOAD",
		EffectiveFrom:   "2025-01-01",
		FileName:        fileName,
	}
}
