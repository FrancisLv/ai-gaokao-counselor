package gateway

import "testing"

func TestCharterRuleSetViewOfferMatchKind(t *testing.T) {
	selectors := []string{"生物科学（师范）", "农学"}
	if got := charterRuleSetViewOfferMatchKind(
		"生物科学(师范)",
		selectors,
	); got != "DIRECT" {
		t.Fatalf("direct match kind = %q", got)
	}
	if got := charterRuleSetViewOfferMatchKind(
		"理科试验班类",
		selectors,
	); got != "CONTAINED" {
		t.Fatalf("contained match kind = %q", got)
	}
}
