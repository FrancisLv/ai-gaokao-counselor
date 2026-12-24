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

func TestCharterRuleProvinceApplicabilityReason(t *testing.T) {
	reason := charterRuleApplicabilityReason(
		"湖南",
		"LISTED_PROVINCES",
		[]string{"北京"},
		nil,
		[]string{"外培计划"},
	)
	want := "“外培计划”专业规则仅适用于北京市招生，本省不适用"
	if reason != want {
		t.Fatalf("reason = %q, want %q", reason, want)
	}
	if !isMainlandCharterProvince("湖南") {
		t.Fatal("湖南 must be a supported mainland province")
	}
	if isMainlandCharterProvince("香港") {
		t.Fatal("香港 is outside the mainland province whitelist")
	}
}

func TestDecodeCharterRuleSetV1ScopeExclusions(t *testing.T) {
	got, err := decodeCharterRuleSetV1ScopeExclusions([]byte(
		`[{"major_names":["美术学","绘画"],` +
			`"reason_code":"ART_SPECIAL_ADMISSION_OUT_OF_V1",` +
			`"policy_version":"v1-admission-scope-v2",` +
			`"art_special_major_roster_version":"art-special-majors-2025-12-v2"}]`,
	))
	if err != nil {
		t.Fatal(err)
	}
	if len(got) != 1 ||
		len(got[0].MajorNames) != 2 ||
		got[0].MajorNames[0] != "美术学" ||
		got[0].MajorNames[1] != "绘画" ||
		got[0].ReasonCode != "ART_SPECIAL_ADMISSION_OUT_OF_V1" {
		t.Fatalf("v1 scope exclusions = %#v", got)
	}

	empty, err := decodeCharterRuleSetV1ScopeExclusions(nil)
	if err != nil {
		t.Fatal(err)
	}
	if empty == nil || len(empty) != 0 {
		t.Fatalf("empty v1 scope exclusions = %#v", empty)
	}

	if _, err := decodeCharterRuleSetV1ScopeExclusions([]byte("{")); err == nil {
		t.Fatal("invalid v1_scope_exclusions JSON must fail")
	}
}
