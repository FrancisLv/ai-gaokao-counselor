package gateway

import (
	"encoding/json"
	"strings"
	"testing"
)

func TestCharterRuleReviewSerializesSourceUnitCoverage(t *testing.T) {
	review := CharterRuleReview{
		SourceUnits: []CharterRuleReviewSourceUnit{{
			UnitID:         "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
			ClauseGroupID:  "rsg_bbbbbbbbbbbbbbbbbbbbbbbb",
			SourceSection:  "第一章 > 第一条",
			Start:          0,
			End:            12,
			Text:           "第一条 招生要求。",
			TextSHA256:     "a" + strings.Repeat("b", 63),
			UnitType:       "ARTICLE",
			UnitRole:       "BODY",
			HardCue:        true,
			HardCueKinds:   []string{"PROHIBITION"},
			Disposition:    "UNSUPPORTED",
			FailureCode:    "RULE_MODEL_SCHEMA_REJECTED",
			FailureMessage: "供应商输出不符合已注册 response schema",
			AttemptCount:   3,
			SplitDepth:     2,
			CandidateIDs:   []string{},
		}},
		Coverage: &CharterRuleReviewCoverage{
			TotalUnits:                   1,
			HardCueUnits:                 1,
			DisposedUnits:                0,
			UnresolvedUnits:              1,
			UnresolvedZeroCandidateUnits: 1,
		},
	}

	payload, err := json.Marshal(review)
	if err != nil {
		t.Fatal(err)
	}
	var body map[string]any
	if err := json.Unmarshal(payload, &body); err != nil {
		t.Fatal(err)
	}
	units, ok := body["source_units"].([]any)
	if !ok || len(units) != 1 {
		t.Fatalf("source_units = %#v", body["source_units"])
	}
	unit := units[0].(map[string]any)
	if unit["unit_id"] == "" || unit["disposition"] != "UNSUPPORTED" ||
		len(unit["candidate_ids"].([]any)) != 0 {
		t.Fatalf("unit = %#v", unit)
	}
	if unit["failure_code"] != "RULE_MODEL_SCHEMA_REJECTED" ||
		unit["attempt_count"] != float64(3) ||
		unit["split_depth"] != float64(2) {
		t.Fatalf("failure detail = %#v", unit)
	}
	coverage := body["coverage"].(map[string]any)
	if coverage["unresolved_units"] != float64(1) ||
		coverage["unresolved_zero_candidate_units"] != float64(1) {
		t.Fatalf("coverage = %#v", coverage)
	}
}
