package llmgw

import "testing"

func TestEvaluationPolicyMatchesExactRequestIdentity(t *testing.T) {
	policy := EvaluationPolicy{
		ReleaseID:           "rel_staging",
		PrincipalID:         "eval:report-explain",
		SessionID:           "00000000-0000-0000-0000-000000000001",
		Role:                "report_explain",
		MaxProviderAttempts: 36,
	}
	request := governedRequest{
		ReleaseID:   policy.ReleaseID,
		PrincipalID: policy.PrincipalID,
		SessionID:   policy.SessionID,
		Role:        policy.Role,
	}
	if !policy.allows(request) {
		t.Fatal("exact evaluation identity should be allowed")
	}

	request.Role = "profile"
	if policy.allows(request) {
		t.Fatal("different role must not be allowed")
	}
	request.Role = policy.Role
	request.SessionID = "00000000-0000-0000-0000-000000000002"
	if policy.allows(request) {
		t.Fatal("different session must not be allowed")
	}
}

func TestInvalidEvaluationPolicyRemainsDisabled(t *testing.T) {
	service := NewService(
		nil,
		nil,
		WithEvaluationPolicy(EvaluationPolicy{
			ReleaseID:   "rel_staging",
			PrincipalID: "eval:report-explain",
			SessionID:   "session",
			Role:        "report_explain",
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
