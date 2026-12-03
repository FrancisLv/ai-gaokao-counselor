package main

import (
	"strings"
	"testing"
)

func TestAdminRoleValidIncludesDataGovernance(t *testing.T) {
	for _, role := range []string{
		"RULE_REVIEWER",
		"RULE_PUBLISHER",
		"DATA_GOVERNANCE",
	} {
		if !adminRoleValid(role) {
			t.Fatalf("role %q rejected", role)
		}
	}
	if adminRoleValid("ADMIN") {
		t.Fatal("unknown role accepted")
	}
}

func TestParseEmployeeRolesIsTrimmedDeduplicatedAndOrdered(t *testing.T) {
	roles := parseEmployeeRoles(
		" rule_reviewer, RULE_PUBLISHER,rule_reviewer , DATA_GOVERNANCE ",
	)
	if strings.Join(roles, ",") !=
		"RULE_REVIEWER,RULE_PUBLISHER,DATA_GOVERNANCE" {
		t.Fatalf("roles = %#v", roles)
	}
}

func TestHashAdminPasswordMatchesGatewayEncoding(t *testing.T) {
	encoded, err := hashAdminPassword("Acceptance-2026-Local")
	if err != nil {
		t.Fatal(err)
	}
	if !strings.HasPrefix(encoded, "$argon2id$v=19$m=65536,t=3,p=2$") {
		t.Fatalf("encoded = %q", encoded)
	}
}

func TestBindingResolutionValidation(t *testing.T) {
	if !bindingResolutionKindValid("ALIAS_TO_MAJOR", "生物科学") {
		t.Fatal("valid alias resolution rejected")
	}
	if bindingResolutionKindValid("ALIAS_TO_MAJOR", "") {
		t.Fatal("alias without target accepted")
	}
	if bindingResolutionKindValid("NO_PLAN_MATCH_CONFIRMED", "农学") {
		t.Fatal("no-match resolution with target accepted")
	}
	if !bindingResolutionCompatible("MISSING_MAJOR", "ALIAS_TO_MAJOR") {
		t.Fatal("missing major alias rejected")
	}
	if bindingResolutionCompatible("UNKNOWN_BATCH", "ALIAS_TO_MAJOR") {
		t.Fatal("unknown batch alias accepted")
	}
}

func TestRuleProvinceActivationRequiresCleanProjections(t *testing.T) {
	rows := []ruleProvinceProjectionQuality{
		{
			QualityStatus:      "CLEAN",
			SampleStatus:       "PENDING",
			AdapterVersion:     "hunan-2025-v1",
			AdapterSHA256:      strings.Repeat("a", 64),
			PlanSnapshotSHA256: strings.Repeat("b", 64),
		},
		{
			QualityStatus:      "CLEAN",
			SampleStatus:       "PASSED",
			AdapterVersion:     "hunan-2025-v1",
			AdapterSHA256:      strings.Repeat("a", 64),
			PlanSnapshotSHA256: strings.Repeat("c", 64),
		},
	}

	evidence, blockers := evaluateRuleProvinceActivation(rows)

	if len(blockers) != 0 {
		t.Fatalf("blockers = %v", blockers)
	}
	if evidence.AdapterVersion != "hunan-2025-v1" ||
		len(evidence.PlanSnapshotSHA256) != 64 {
		t.Fatalf("evidence = %#v", evidence)
	}
}

func TestRuleProvinceActivationBlocksExceptionsAndAdapterConflicts(t *testing.T) {
	rows := []ruleProvinceProjectionQuality{
		{
			QualityStatus:      "EXCEPTION",
			SampleStatus:       "NOT_REQUIRED",
			AdapterVersion:     "hunan-2025-v1",
			AdapterSHA256:      strings.Repeat("a", 64),
			PlanSnapshotSHA256: strings.Repeat("b", 64),
		},
		{
			QualityStatus:      "CLEAN",
			SampleStatus:       "FAILED",
			AdapterVersion:     "hunan-2025-v2",
			AdapterSHA256:      strings.Repeat("c", 64),
			PlanSnapshotSHA256: strings.Repeat("d", 64),
		},
	}

	_, blockers := evaluateRuleProvinceActivation(rows)
	got := strings.Join(blockers, ",")
	for _, expected := range []string{
		"PROJECTION_EXCEPTION",
		"SAMPLE_FAILED",
		"ADAPTER_IDENTITY_CONFLICT",
	} {
		if !strings.Contains(got, expected) {
			t.Fatalf("blockers = %v, missing %s", blockers, expected)
		}
	}
}
