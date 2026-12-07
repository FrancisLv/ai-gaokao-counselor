package gateway

import (
	"encoding/json"
	"errors"
	"testing"
)

func TestNormalizedRuleSetProvincesDeduplicatesAndSorts(t *testing.T) {
	got := normalizedRuleSetProvinces(
		[]string{" 湖南 ", "安徽", "湖南", ""},
	)
	if len(got) != 2 || got[0] != "安徽" || got[1] != "湖南" {
		t.Fatalf("provinces = %#v", got)
	}
}

func TestExecutableRuleScopeUsesDeduplicatedSortedCodes(t *testing.T) {
	scope, err := executableRuleScope(charterExecutableBinding{
		UniversityID:    2578,
		ApplicationYear: 2025,
		Province:        "湖南",
		Category:        "物理类",
		Batch:           "本科批",
		MatchedOffers: []byte(
			`[{"major_code":"18"},{"major_code":"16"},{"major_code":"18"}]`,
		),
	})
	if err != nil {
		t.Fatal(err)
	}
	var decoded struct {
		MajorCodes []string `json:"major_codes"`
	}
	if err := json.Unmarshal(scope, &decoded); err != nil {
		t.Fatal(err)
	}
	if len(decoded.MajorCodes) != 2 ||
		decoded.MajorCodes[0] != "16" ||
		decoded.MajorCodes[1] != "18" {
		t.Fatalf("scope = %s", scope)
	}
}

func TestExecutableBindingsPreserveMajorGroup(t *testing.T) {
	bindings, err := expandCharterExecutableBindings(
		[]charterExecutableBinding{
			{
				TemplateID:      "rule_template_aaaaaaaaaaaaaaaaaaaaaaaa",
				UniversityID:    2578,
				ApplicationYear: 2025,
				Province:        "湖南",
				Category:        "物理类",
				Batch:           "本科批",
				MatchedOffers: []byte(
					`[` +
						`{"major_group":"（01）","major_code":"16","major_name":"农学"},` +
						`{"major_group":"（02）","major_code":"16","major_name":"智慧农业"}` +
						`]`,
				),
			},
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	if len(bindings) != 2 {
		t.Fatalf("bindings = %#v", bindings)
	}
	if deduped := dedupeCharterExecutableBindings(bindings); len(deduped) != 2 {
		t.Fatalf("deduped bindings = %#v", deduped)
	}
	for index, group := range []string{"（01）", "（02）"} {
		if bindings[index].MajorGroup != group {
			t.Fatalf("binding[%d] = %#v", index, bindings[index])
		}
		scope, err := executableRuleScope(bindings[index])
		if err != nil {
			t.Fatal(err)
		}
		var decoded struct {
			MajorGroup string   `json:"major_group"`
			MajorCodes []string `json:"major_codes"`
		}
		if err := json.Unmarshal(scope, &decoded); err != nil {
			t.Fatal(err)
		}
		if decoded.MajorGroup != group ||
			len(decoded.MajorCodes) != 1 ||
			decoded.MajorCodes[0] != "16" {
			t.Fatalf("scope = %s", scope)
		}
	}
}

func TestNotApplicableProjectionDoesNotBlockPublish(t *testing.T) {
	item := CharterRuleSetProvinceReadiness{
		Province:           "湖南",
		ProjectionCount:    1,
		NotApplicableCount: 11,
		CleanCount:         1,
		SamplePassedCount:  1,
	}

	applyCharterProvinceReadiness(&item)

	if !item.ReadyForPublish || !item.ReadyForActivation {
		t.Fatalf("readiness = %#v", item)
	}
	for _, reason := range item.BlockingReasons {
		if reason == "NO_PROJECTION" ||
			reason == "PROJECTION_EXCEPTION" ||
			reason == "HIGH_RISK_REVIEW_REQUIRED" {
			t.Fatalf("unexpected blocking reason %q in %#v", reason, item)
		}
	}
}

func TestAllNotApplicableProjectionCanPublishButNotActivate(t *testing.T) {
	item := CharterRuleSetProvinceReadiness{
		Province:           "湖南",
		NotApplicableCount: 12,
	}

	applyCharterProvinceReadiness(&item)

	if !item.ReadyForPublish {
		t.Fatalf("publish readiness = %#v", item)
	}
	if item.ReadyForActivation {
		t.Fatalf("activation should require executable bindings: %#v", item)
	}
}

func TestDedupeCharterExecutableBindings(t *testing.T) {
	bindings := []charterExecutableBinding{
		{
			TemplateID: "rule_template_aaaaaaaaaaaaaaaaaaaaaaaa",
			Province:   "湖南",
			Category:   "物理类",
			Batch:      "本科批",
		},
		{
			TemplateID: "rule_template_aaaaaaaaaaaaaaaaaaaaaaaa",
			Province:   "湖南",
			Category:   "物理类",
			Batch:      "本科批",
		},
		{
			TemplateID: "rule_template_aaaaaaaaaaaaaaaaaaaaaaaa",
			Province:   "湖南",
			Category:   "历史类",
			Batch:      "本科批",
		},
	}

	got := dedupeCharterExecutableBindings(bindings)

	if len(got) != 2 {
		t.Fatalf("bindings = %#v", got)
	}
	if got[0].Category != "物理类" || got[1].Category != "历史类" {
		t.Fatalf("binding order = %#v", got)
	}
}

func TestPublishRequiresASeparateViewConfirmation(t *testing.T) {
	readiness := CharterRuleSetReadiness{
		PublishReady:  true,
		ViewConfirmed: false,
	}
	if err := validateCharterRuleSetPublication(readiness); !errors.Is(
		err,
		ErrCharterRuleSetViewConfirmationRequired,
	) {
		t.Fatalf("error = %v", err)
	}
	readiness.ViewConfirmed = true
	if err := validateCharterRuleSetPublication(readiness); err != nil {
		t.Fatal(err)
	}
}
