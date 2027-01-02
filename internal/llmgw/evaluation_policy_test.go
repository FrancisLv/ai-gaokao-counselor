package llmgw

import "testing"

func TestEvaluationPolicyMatchesExactRequestIdentity(t *testing.T) {
	policy := EvaluationPolicy{
		ReleaseID:           "rel_staging",
		PrincipalID:         "eval:report-explain",
		SessionIDs:          []string{"00000000-0000-0000-0000-000000000001"},
		Roles:               []string{"report_explain"},
		MaxProviderAttempts: 36,
	}
	request := governedRequest{
		ReleaseID:   policy.ReleaseID,
		PrincipalID: policy.PrincipalID,
		SessionID:   policy.SessionIDs[0],
		Role:        policy.Roles[0],
	}
	if !policy.allows(request) {
		t.Fatal("exact evaluation identity should be allowed")
	}

	request.Role = "profile"
	if policy.allows(request) {
		t.Fatal("different role must not be allowed")
	}
	request.Role = policy.Roles[0]
	request.SessionID = "00000000-0000-0000-0000-000000000002"
	if policy.allows(request) {
		t.Fatal("different session must not be allowed")
	}
}

func TestEvaluationPolicyMatchesBoundBatchSessionsAndRoles(t *testing.T) {
	policy := EvaluationPolicy{
		ReleaseID:   "rel_staging",
		PrincipalID: "eval:readonly-inquiry:batch",
		SessionIDs: []string{
			"00000000-0000-0000-0000-000000000001",
			"00000000-0000-0000-0000-000000000002",
		},
		Roles:               []string{"profile", "report_explain"},
		MaxProviderAttempts: 304,
	}
	for _, sessionID := range policy.SessionIDs {
		for _, role := range policy.Roles {
			request := governedRequest{
				ReleaseID:   policy.ReleaseID,
				PrincipalID: policy.PrincipalID,
				SessionID:   sessionID,
				Role:        role,
			}
			if !policy.allows(request) {
				t.Fatalf(
					"batch identity %s/%s should be allowed",
					sessionID,
					role,
				)
			}
		}
	}

	request := governedRequest{
		ReleaseID:   policy.ReleaseID,
		PrincipalID: policy.PrincipalID,
		SessionID:   "00000000-0000-0000-0000-000000000003",
		Role:        "profile",
	}
	if policy.allows(request) {
		t.Fatal("unbound batch session must not be allowed")
	}
}

func TestInvalidEvaluationPolicyRemainsDisabled(t *testing.T) {
	service := NewService(
		nil,
		nil,
		WithEvaluationPolicy(EvaluationPolicy{
			ReleaseID:   "rel_staging",
			PrincipalID: "eval:report-explain",
			SessionIDs:  []string{"session"},
			Roles:       []string{"report_explain"},
		}),
	)
	request := governedRequest{
		ReleaseID:   "rel_staging",
		PrincipalID: "eval:report-explain",
		SessionID:   "session",
		Role:        "report_explain",
	}
	if service.evaluation.enabled() ||
		service.evaluation.allows(request) {
		t.Fatal("policy without a positive attempt cap must stay disabled")
	}
}

func TestEvaluationPolicyPreservesOptionalBudgetCaps(t *testing.T) {
	policy, err := NormalizeEvaluationPolicy(EvaluationPolicy{
		ReleaseID:           "rel-active",
		PrincipalID:         "eval:report-explain",
		SessionIDs:          []string{"session-1"},
		Roles:               []string{"report_explain"},
		MaxProviderAttempts: 45,
		MaxCostMicroCny:     3_000_000,
		MaxTokens:           5_000_000,
	})
	if err != nil {
		t.Fatalf("NormalizeEvaluationPolicy: %v", err)
	}
	if policy.MaxCostMicroCny != 3_000_000 ||
		policy.MaxTokens != 5_000_000 {
		t.Fatalf(
			"budget caps = cost %d tokens %d",
			policy.MaxCostMicroCny,
			policy.MaxTokens,
		)
	}

	for _, invalid := range []EvaluationPolicy{
		{
			ReleaseID:           "rel-active",
			PrincipalID:         "eval:report-explain",
			SessionIDs:          []string{"session-1"},
			Roles:               []string{"report_explain"},
			MaxProviderAttempts: 45,
			MaxCostMicroCny:     -1,
		},
		{
			ReleaseID:           "rel-active",
			PrincipalID:         "eval:report-explain",
			SessionIDs:          []string{"session-1"},
			Roles:               []string{"report_explain"},
			MaxProviderAttempts: 45,
			MaxTokens:           -1,
		},
	} {
		if _, err := NormalizeEvaluationPolicy(invalid); err == nil {
			t.Fatal("negative evaluation budget cap must fail")
		}
	}
}
