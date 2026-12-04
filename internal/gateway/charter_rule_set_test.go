package gateway

import (
	"encoding/json"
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
