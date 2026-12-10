package gateway

import (
	"encoding/json"
	"testing"
)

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

func TestCharterRuleSetViewExpandsOneTemplateAcrossMajorGroups(t *testing.T) {
	bindings, err := expandCharterRuleSetViewBindings(
		charterExecutableBinding{
			TemplateID:      "rule_template_aaaaaaaaaaaaaaaaaaaaaaaa",
			UniversityID:    2578,
			ApplicationYear: 2025,
			Province:        "湖南",
			Category:        "物理类",
			Batch:           "本科批",
			MatchedOffers: []byte(
				`[` +
					`{"major_group":"（105）","major_code":"11","major_name":"英语"},` +
					`{"major_group":"（315）","major_code":"11","major_name":"英语"}` +
					`]`,
			),
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	if len(bindings) != 2 {
		t.Fatalf("bindings = %#v", bindings)
	}
	for index, group := range []string{"（105）", "（315）"} {
		scope, err := executableRuleScope(bindings[index])
		if err != nil {
			t.Fatal(err)
		}
		var decoded struct {
			MajorGroup string `json:"major_group"`
		}
		if err := json.Unmarshal(scope, &decoded); err != nil {
			t.Fatal(err)
		}
		if decoded.MajorGroup != group {
			t.Fatalf("scope[%d] = %s", index, scope)
		}
	}
}
