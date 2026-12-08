package data

import "testing"

func TestActivationManifestInvalidatesWhenRuleSetOrVersionChanges(t *testing.T) {
	ruleSetIDs := []string{"rule-set-a", "rule-set-b"}
	versionKeys := []string{"rule-a@1", "rule-b@1"}
	if !activationManifestIdentityMatches(
		ruleSetIDs,
		versionKeys,
		[]string{"rule-set-a", "rule-set-b"},
		[]string{"rule-a@1", "rule-b@1"},
	) {
		t.Fatal("unchanged release identity should remain active")
	}
	if activationManifestIdentityMatches(
		ruleSetIDs,
		versionKeys,
		[]string{"rule-set-a", "rule-set-b", "rule-set-c"},
		[]string{"rule-a@1", "rule-b@1"},
	) {
		t.Fatal("new rule set must invalidate activation")
	}
	if activationManifestIdentityMatches(
		ruleSetIDs,
		versionKeys,
		[]string{"rule-set-a", "rule-set-b"},
		[]string{"rule-a@1", "rule-b@2"},
	) {
		t.Fatal("new rule version must invalidate activation")
	}
}
