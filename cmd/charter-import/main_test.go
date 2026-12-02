package main

import (
	"os"
	"path/filepath"
	"testing"
)

func TestBuildImportRequestLoadsManifestFiles(t *testing.T) {
	directory := t.TempDir()
	manifest := `{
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
	if err := os.WriteFile(
		filepath.Join(directory, "manifest.json"),
		[]byte(manifest),
		0o600,
	); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(
		filepath.Join(directory, "charter.txt"),
		[]byte("招生章程正文"),
		0o600,
	); err != nil {
		t.Fatal(err)
	}
	request, err := buildImportRequest(directory, "BULK_IMPORT")
	if err != nil {
		t.Fatal(err)
	}
	if request.SourceChannel != "BULK_IMPORT" ||
		len(request.Files) != 1 ||
		request.Files[0].FileName != "charter.txt" ||
		request.IdempotencyKey == "" {
		t.Fatalf("request = %#v", request)
	}
}
