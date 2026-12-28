package main

import (
	"os"
	"path/filepath"
	"testing"
)

func TestLoadEvaluationPolicyFile(t *testing.T) {
	path := filepath.Join(t.TempDir(), "policy.json")
	body := []byte(`{
		"release_id": "rel_staging",
		"principal_id": "eval:readonly-inquiry:batch",
		"session_ids": [
			"00000000-0000-0000-0000-000000000001",
			"00000000-0000-0000-0000-000000000002"
		],
		"roles": ["profile", "report_explain"],
		"max_provider_attempts": 304
	}`)
	if err := os.WriteFile(path, body, 0o600); err != nil {
		t.Fatalf("write policy: %v", err)
	}

	policy, err := loadEvaluationPolicyFile(path)
	if err != nil {
		t.Fatalf("load policy: %v", err)
	}
	if policy.ReleaseID != "rel_staging" ||
		policy.PrincipalID != "eval:readonly-inquiry:batch" ||
		len(policy.SessionIDs) != 2 ||
		len(policy.Roles) != 2 ||
		policy.MaxProviderAttempts != 304 {
		t.Fatalf("unexpected policy: %+v", policy)
	}
}

func TestLoadEvaluationPolicyFileRejectsUnknownFields(t *testing.T) {
	path := filepath.Join(t.TempDir(), "policy.json")
	body := []byte(`{
		"release_id": "rel_staging",
		"principal_id": "eval:readonly-inquiry:batch",
		"session_ids": ["00000000-0000-0000-0000-000000000001"],
		"roles": ["report_explain"],
		"max_provider_attempts": 1,
		"unexpected": true
	}`)
	if err := os.WriteFile(path, body, 0o600); err != nil {
		t.Fatalf("write policy: %v", err)
	}

	if _, err := loadEvaluationPolicyFile(path); err == nil {
		t.Fatal("unknown policy field must be rejected")
	}
}
