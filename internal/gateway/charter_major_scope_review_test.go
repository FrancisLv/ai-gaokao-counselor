package gateway

import "testing"

func TestCandidateMajorScopeBlockersRequireNamedAllMajorsConfirmation(
	t *testing.T,
) {
	candidate := AdminCandidate{
		CandidateID: "candidate-1",
		ScopeCompilationJSON: `{
			"scope_basis":"ALL_MAJORS_EXPLICIT",
			"compiled_scope_status":"NEEDS_REVIEW",
			"dependency_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
			"plan_snapshot_sha256":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
		}`,
	}
	blockers := candidateMajorScopeBlockers(candidate)
	if len(blockers) != 1 ||
		blockers[0].Code != "ALL_MAJORS_CONFIRMATION_REQUIRED" ||
		blockers[0].CandidateID != "candidate-1" {
		t.Fatalf("blockers = %#v", blockers)
	}

	candidate.ScopeConfirmationJSON = `{
		"dependency_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
		"plan_snapshot_sha256":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
		"confirmed_by":"reviewer-1"
	}`
	if blockers := candidateMajorScopeBlockers(candidate); len(blockers) != 0 {
		t.Fatalf("confirmed blockers = %#v", blockers)
	}
}

func TestAmbiguousMajorScopeCannotBeOverriddenAsAllMajors(t *testing.T) {
	candidate := AdminCandidate{
		CandidateID: "candidate-2",
		ScopeCompilationJSON: `{
			"scope_basis":"MAJOR_GROUP",
			"compiled_scope_status":"AMBIGUOUS",
			"dependency_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
			"plan_snapshot_sha256":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
		}`,
		ScopeConfirmationJSON: `{
			"dependency_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
			"plan_snapshot_sha256":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
			"confirmed_by":"reviewer-1"
		}`,
	}
	blockers := candidateMajorScopeBlockers(candidate)
	if len(blockers) != 1 ||
		blockers[0].Code != "MAJOR_SCOPE_AMBIGUOUS" ||
		blockers[0].CandidateID != "candidate-2" {
		t.Fatalf("blockers = %#v", blockers)
	}
}
