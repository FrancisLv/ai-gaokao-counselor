package gateway

import (
	"errors"
	"testing"
)

func TestNormalizeCharterRuleSourceUnitDisposition(t *testing.T) {
	tests := []struct {
		name       string
		input      CharterRuleSourceUnitDispositionInput
		wantCode   string
		wantMajors int
		wantErr    bool
	}{
		{
			name: "no rule explained requires only rationale",
			input: CharterRuleSourceUnitDispositionInput{
				BatchID:            " batch ",
				DocID:              " charter:doc ",
				UnitID:             " unit ",
				Disposition:        " NO_RULE_EXPLAINED ",
				ReasonCode:         "ignored",
				Rationale:          " 不构成报考资格条件 ",
				AffectedMajorNames: []string{"不存在的专业"},
				IdempotencyKey:     " key ",
			},
			wantCode:   "",
			wantMajors: 0,
		},
		{
			name: "out of v1 scope corrects without affected majors",
			input: CharterRuleSourceUnitDispositionInput{
				BatchID:            "batch",
				DocID:              "charter:doc",
				UnitID:             "unit",
				Disposition:        "OUT_OF_V1_SCOPE",
				ReasonCode:         "OUT_OF_V1_SCOPE",
				Rationale:          "艺术类招生不属于 V1 普通本科范围",
				AffectedMajorNames: []string{"音乐表演"},
				IdempotencyKey:     "key",
			},
			wantCode:   "",
			wantMajors: 0,
		},
		{
			name: "manual exclusion retains reason and majors",
			input: CharterRuleSourceUnitDispositionInput{
				BatchID:     "batch",
				DocID:       "charter:doc",
				UnitID:      "unit",
				Disposition: "MANUAL_EXCLUSION",
				ReasonCode:  "PROFILE_FIELD_UNSUPPORTED",
				Rationale:   "当前受控画像缺少乐器种类和唱法类型",
				AffectedMajorNames: []string{
					"音乐表演（器乐）",
					"音乐表演（声乐）",
					"音乐表演（器乐）",
				},
				IdempotencyKey: "key",
			},
			wantCode:   "PROFILE_FIELD_UNSUPPORTED",
			wantMajors: 2,
		},
		{
			name: "manual exclusion rejects out of v1 scope reason",
			input: CharterRuleSourceUnitDispositionInput{
				BatchID:            "batch",
				DocID:              "charter:doc",
				UnitID:             "unit",
				Disposition:        "MANUAL_EXCLUSION",
				ReasonCode:         "OUT_OF_V1_SCOPE",
				Rationale:          "艺术类范围",
				AffectedMajorNames: []string{"音乐表演"},
				IdempotencyKey:     "key",
			},
			wantErr: true,
		},
		{
			name: "manual exclusion requires affected majors",
			input: CharterRuleSourceUnitDispositionInput{
				BatchID:        "batch",
				DocID:          "charter:doc",
				UnitID:         "unit",
				Disposition:    "MANUAL_EXCLUSION",
				ReasonCode:     "PROFILE_FIELD_UNSUPPORTED",
				Rationale:      "无法判断",
				IdempotencyKey: "key",
			},
			wantErr: true,
		},
		{
			name: "rationale is required",
			input: CharterRuleSourceUnitDispositionInput{
				BatchID:        "batch",
				DocID:          "charter:doc",
				UnitID:         "unit",
				Disposition:    "NO_RULE_EXPLAINED",
				Rationale:      "",
				IdempotencyKey: "key",
			},
			wantErr: true,
		},
	}

	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			got, err := normalizeCharterRuleSourceUnitDispositionInput(
				tt.input,
			)
			if tt.wantErr {
				if !errors.Is(err, ErrAdminConflict) {
					t.Fatalf("error = %v, want ErrAdminConflict", err)
				}
				return
			}
			if err != nil {
				t.Fatalf("unexpected error: %v", err)
			}
			if got.ReasonCode != tt.wantCode {
				t.Fatalf(
					"reason code = %q, want %q",
					got.ReasonCode,
					tt.wantCode,
				)
			}
			if len(got.AffectedMajorNames) != tt.wantMajors {
				t.Fatalf(
					"affected majors = %#v, want %d",
					got.AffectedMajorNames,
					tt.wantMajors,
				)
			}
			if got.BatchID != "batch" ||
				got.DocID != "charter:doc" ||
				got.UnitID != "unit" ||
				got.IdempotencyKey != "key" {
				t.Fatalf("normalized identity = %#v", got)
			}
		})
	}
}

func TestValidateCharterRuleSourceUnitDispositionTransition(t *testing.T) {
	tests := []struct {
		name    string
		current string
		desired string
		wantErr bool
	}{
		{
			name:    "unsupported can become no rule explained",
			current: "UNSUPPORTED",
			desired: "NO_RULE_EXPLAINED",
		},
		{
			name:    "unsupported can be corrected out of v1 scope",
			current: "UNSUPPORTED",
			desired: "OUT_OF_V1_SCOPE",
		},
		{
			name:    "unsupported can become manual exclusion",
			current: "UNSUPPORTED",
			desired: "MANUAL_EXCLUSION",
		},
		{
			name:    "not relevant cannot become out of v1 scope",
			current: "NOT_RELEVANT",
			desired: "OUT_OF_V1_SCOPE",
			wantErr: true,
		},
		{
			name:    "not relevant cannot become manual exclusion",
			current: "NOT_RELEVANT",
			desired: "MANUAL_EXCLUSION",
			wantErr: true,
		},
		{
			name:    "rule cannot be replaced by manual disposition",
			current: "RULE",
			desired: "NO_RULE_EXPLAINED",
			wantErr: true,
		},
	}

	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			err := validateCharterRuleSourceUnitDispositionTransition(
				tt.current,
				tt.desired,
			)
			if tt.wantErr {
				if !errors.Is(err, ErrAdminConflict) {
					t.Fatalf("error = %v, want ErrAdminConflict", err)
				}
				return
			}
			if err != nil {
				t.Fatalf("unexpected error: %v", err)
			}
		})
	}
}
