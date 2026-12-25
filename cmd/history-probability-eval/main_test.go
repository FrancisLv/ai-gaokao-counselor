package main

import (
	"bytes"
	"os"
	"path/filepath"
	"testing"
)

func TestRunWritesImmutableDistributionReport(t *testing.T) {
	root, err := filepath.Abs(filepath.Join("..", ".."))
	if err != nil {
		t.Fatal(err)
	}
	dataset := filepath.Join(
		root,
		"data",
		"golden",
		"history-probability-hunan-2025-v0.1.1-draft",
	)
	output := filepath.Join(t.TempDir(), "history-probability-eval.json")
	args := []string{
		"--dataset", dataset,
		"--output", output,
		"--generated-at", "2026-12-25T12:00:00Z",
	}
	var stdout bytes.Buffer
	var stderr bytes.Buffer
	if code := run(args, &stdout, &stderr); code != 0 {
		t.Fatalf("run code=%d stderr=%s", code, stderr.String())
	}
	if _, err := os.Stat(output); err != nil {
		t.Fatalf("output stat: %v", err)
	}
	stdout.Reset()
	stderr.Reset()
	if code := run(args, &stdout, &stderr); code != 0 {
		t.Fatalf("replay code=%d stderr=%s", code, stderr.String())
	}
	if err := os.WriteFile(output, []byte("tampered\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	stdout.Reset()
	stderr.Reset()
	if code := run(args, &stdout, &stderr); code == 0 {
		t.Fatal("tampered immutable report must be rejected")
	}
	if !bytes.Contains(stderr.Bytes(), []byte("immutable")) {
		t.Fatalf("stderr=%q, want immutable rejection", stderr.String())
	}
}
