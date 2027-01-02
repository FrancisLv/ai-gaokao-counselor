package main

import (
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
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
		"max_provider_attempts": 304,
		"max_cost_micro_cny": 3000000,
		"max_tokens": 5000000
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
		policy.MaxProviderAttempts != 304 ||
		policy.MaxCostMicroCny != 3_000_000 ||
		policy.MaxTokens != 5_000_000 {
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

func TestBudgetPolicyStartupBehavior(t *testing.T) {
	if os.Getenv("AI_GAOKAO_BUDGET_POLICY_HELPER") == "1" {
		policy := loadBudgetPolicy()
		fmt.Printf("unlimited=%t\n", policy.UnlimitedLocal)
		return
	}

	baseEnv := make([]string, 0, len(os.Environ())+4)
	for _, entry := range os.Environ() {
		if strings.HasPrefix(entry, "APP_ENV=") ||
			strings.HasPrefix(entry, "GLOBAL_DAILY_BUDGET_MICRO_CNY=") ||
			strings.HasPrefix(entry, "GLOBAL_BUDGET_UNLIMITED_LOCAL=") {
			continue
		}
		baseEnv = append(baseEnv, entry)
	}
	baseEnv = append(
		baseEnv,
		"AI_GAOKAO_BUDGET_POLICY_HELPER=1",
	)

	tests := []struct {
		name           string
		env            []string
		wantsFailure   bool
		wantsUnlimited bool
	}{
		{
			name:         "local environment without limit or explicit override fails closed",
			env:          []string{"APP_ENV=local"},
			wantsFailure: true,
		},
		{
			name: "development environment cannot explicitly disable the limit",
			env: []string{
				"APP_ENV=development",
				"GLOBAL_BUDGET_UNLIMITED_LOCAL=true",
			},
			wantsFailure: true,
		},
		{
			name: "local test environment may explicitly disable the limit",
			env: []string{
				"APP_ENV=local",
				"GLOBAL_BUDGET_UNLIMITED_LOCAL=true",
			},
			wantsUnlimited: true,
		},
		{
			name: "positive global limit stays enforced in local",
			env: []string{
				"APP_ENV=local",
				"GLOBAL_DAILY_BUDGET_MICRO_CNY=10000000",
			},
		},
	}

	for _, test := range tests {
		t.Run(test.name, func(t *testing.T) {
			command := exec.Command(
				os.Args[0],
				"-test.run=^TestBudgetPolicyStartupBehavior$",
			)
			command.Env = append(append([]string{}, baseEnv...), test.env...)
			output, err := command.CombinedOutput()
			if test.wantsFailure {
				if err == nil {
					t.Fatalf(
						"expected startup failure, output=%s",
						output,
					)
				}
				return
			}
			if err != nil {
				t.Fatalf(
					"unexpected startup failure: %v, output=%s",
					err,
					output,
				)
			}
			expected := fmt.Sprintf(
				"unlimited=%t",
				test.wantsUnlimited,
			)
			if !strings.Contains(string(output), expected) {
				t.Fatalf(
					"expected %q, output=%s",
					expected,
					output,
				)
			}
		})
	}
}
