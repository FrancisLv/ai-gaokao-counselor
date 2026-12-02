package gateway

import (
	"strings"
	"testing"

	"github.com/choucisan/ai-gaokao-counselor/internal/algo/biz"
)

func TestValidateRevisedRuleAcceptsMatchingPlanScope(t *testing.T) {
	payload := []byte(`{
		"rule_key": "anhui-english-min-115",
		"rule_type": "SINGLE_SUBJECT_MIN",
		"scope": {
			"province": "湖南",
			"application_year": 2025,
			"category": "物理类",
			"batch": "本科批",
			"university_id": 2683,
			"major_group": "（206）",
			"major_code": "25"
		},
		"required_profile_fields": ["single_subject_scores.英语"],
		"expression": {
			"op": "LTE",
			"field": "single_subject_scores.英语",
			"value": 114
		},
		"reason_code": "SINGLE_SUBJECT_ENGLISH_MIN_115"
	}`)
	reason, err := validateRevisedRule(
		payload,
		testRuleDefinitions(),
		[]rulePlanScopeRow{{
			Province:        "湖南",
			ApplicationYear: 2025,
			Category:        "物理类",
			Batch:           "本科批",
			MajorGroup:      "（206）",
			MajorCode:       "25",
		}},
		"高考外语单科分数不得低于115分（满分150分）",
	)
	if err != nil || reason != "" {
		t.Fatalf("reason = %q err = %v", reason, err)
	}
}

func TestValidateRevisedRuleRejectsCodeOutsidePlan(t *testing.T) {
	payload := []byte(`{
		"rule_key": "anhui-english-min-115",
		"rule_type": "SINGLE_SUBJECT_MIN",
		"scope": {
			"province": "湖南",
			"application_year": 2025,
			"category": "物理类",
			"batch": "本科批",
			"university_id": 2683,
			"major_group": "（206）",
			"major_code": "99"
		},
		"required_profile_fields": ["single_subject_scores.英语"],
		"expression": {
			"op": "LTE",
			"field": "single_subject_scores.英语",
			"value": 114
		},
		"reason_code": "SINGLE_SUBJECT_ENGLISH_MIN_115"
	}`)
	reason, err := validateRevisedRule(
		payload,
		testRuleDefinitions(),
		[]rulePlanScopeRow{{
			Province:        "湖南",
			ApplicationYear: 2025,
			Category:        "物理类",
			Batch:           "本科批",
			MajorGroup:      "（206）",
			MajorCode:       "25",
		}},
		"高考外语单科分数不得低于115分（满分150分）",
	)
	if err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(reason, "major_group/major_code") {
		t.Fatalf("reason = %q", reason)
	}
}

func TestValidateRevisedRuleRejectsUnsupportedSourceField(t *testing.T) {
	payload := []byte(`{
		"rule_key": "anhui-math-min-115",
		"rule_type": "SINGLE_SUBJECT_MIN",
		"scope": {
			"province": "湖南",
			"application_year": 2025,
			"category": "物理类",
			"batch": "本科批",
			"university_id": 2683,
			"major_group": "（206）",
			"major_code": "25"
		},
		"required_profile_fields": ["single_subject_scores.数学"],
		"expression": {
			"op": "LTE",
			"field": "single_subject_scores.数学",
			"value": 114
		},
		"reason_code": "SINGLE_SUBJECT_MATH_MIN_115"
	}`)
	reason, err := validateRevisedRule(
		payload,
		testRuleDefinitions(),
		[]rulePlanScopeRow{{
			Province:        "湖南",
			ApplicationYear: 2025,
			Category:        "物理类",
			Batch:           "本科批",
			MajorGroup:      "（206）",
			MajorCode:       "25",
		}},
		"高考外语单科分数不得低于115分（满分150分）",
	)
	if err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(reason, "source text") {
		t.Fatalf("reason = %q", reason)
	}
}

func TestScopeMatchesPlanRequiresEveryConfiguredMajorCode(t *testing.T) {
	rows := []rulePlanScopeRow{
		{
			Province:        "湖南",
			ApplicationYear: 2025,
			Category:        "物理类",
			Batch:           "本科批",
			MajorGroup:      "（103）",
			MajorCode:       "16",
		},
		{
			Province:        "湖南",
			ApplicationYear: 2025,
			Category:        "物理类",
			Batch:           "本科批",
			MajorGroup:      "（103）",
			MajorCode:       "18",
		},
	}
	if !scopeMatchesPlan(biz.RuleScope{
		Province:        "湖南",
		ApplicationYear: 2025,
		Category:        "物理类",
		Batch:           "本科批",
		MajorGroup:      "103",
		MajorCodes:      []string{"16", "18"},
	}, rows) {
		t.Fatal("matching multi-major scope should be accepted")
	}
	if scopeMatchesPlan(biz.RuleScope{
		Province:        "湖南",
		ApplicationYear: 2025,
		Category:        "物理类",
		Batch:           "本科批",
		MajorGroup:      "103",
		MajorCodes:      []string{"16", "99"},
	}, rows) {
		t.Fatal("scope with one unknown major code must be rejected")
	}
}

func testRuleDefinitions() map[string]biz.ProfileFieldDefinition {
	return map[string]biz.ProfileFieldDefinition{
		"single_subject_scores.英语": {
			FieldKey:  "single_subject_scores.英语",
			ValueType: biz.ProfileFieldTypeInt,
		},
		"single_subject_scores.数学": {
			FieldKey:  "single_subject_scores.数学",
			ValueType: biz.ProfileFieldTypeInt,
		},
		"gender": {
			FieldKey:  "gender",
			ValueType: biz.ProfileFieldTypeString,
		},
	}
}
