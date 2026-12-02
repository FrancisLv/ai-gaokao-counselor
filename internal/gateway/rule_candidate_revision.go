package gateway

import (
	"bytes"
	"encoding/json"
	"fmt"
	"regexp"
	"strings"

	"github.com/choucisan/ai-gaokao-counselor/internal/algo/biz"
)

var (
	ruleCandidateKeyPattern = regexp.MustCompile(
		`^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$`,
	)
	ruleCandidateReasonPattern = regexp.MustCompile(
		`^[A-Z][A-Z0-9_]{2,127}$`,
	)
)

type ruleCandidateRulePayload struct {
	RuleKey               string             `json:"rule_key"`
	RuleType              string             `json:"rule_type"`
	Scope                 biz.RuleScope      `json:"scope"`
	RequiredProfileFields []string           `json:"required_profile_fields"`
	Expression            biz.RuleExpression `json:"expression"`
	ReasonCode            string             `json:"reason_code"`
}

type rulePlanScopeRow struct {
	Province        string
	ApplicationYear int
	Category        string
	Batch           string
	MajorGroup      string
	MajorCode       string
}

func validateRevisedRule(
	raw json.RawMessage,
	definitions map[string]biz.ProfileFieldDefinition,
	planRows []rulePlanScopeRow,
	sourceText string,
) (string, error) {
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.DisallowUnknownFields()
	var payload ruleCandidateRulePayload
	if err := decoder.Decode(&payload); err != nil {
		return "", fmt.Errorf("NORMALIZED_RULE_INVALID: %w", err)
	}
	errors := []string{}
	if !ruleCandidateKeyPattern.MatchString(payload.RuleKey) {
		errors = append(errors, "rule_key must be a stable ASCII key")
	}
	if !ruleCandidateReasonPattern.MatchString(payload.ReasonCode) {
		errors = append(errors, "reason_code must be an uppercase stable code")
	}
	if !scopeHasRequiredApplicability(payload.Scope) {
		errors = append(
			errors,
			"scope must include province/application_year/category/batch/university_id",
		)
	}
	reason := biz.ValidateRuleVersionForLifecycle(
		biz.RuleVersion{
			RuleKey:               payload.RuleKey,
			RuleType:              payload.RuleType,
			Scope:                 payload.Scope,
			RequiredProfileFields: payload.RequiredProfileFields,
			When:                  payload.Expression,
			OutcomeWhenTrue:       biz.OutcomeFail,
			ReasonCode:            payload.ReasonCode,
			ReviewState:           biz.ReviewStateDraft,
			ExpressionVersion:     biz.ExpressionVersionV1,
			SourceEvidence: []biz.EvidenceRef{{
				EvidenceID:   "manual-candidate-revision",
				EvidenceType: "DOCUMENT",
				ReleaseID:    "candidate-revision",
				ContentSHA:   "0000000000000000000000000000000000000000000000000000000000000000",
			}},
		},
		definitions,
	)
	if reason != "" {
		errors = append(errors, reason)
	}
	if !scopeMatchesPlan(payload.Scope, planRows) {
		errors = append(
			errors,
			"scope major_group/major_code does not match the plan",
		)
	}
	fields := []string{}
	collectRuleExpressionFields(&payload.Expression, &fields)
	for _, field := range fields {
		if !sourceSupportsRuleField(sourceText, field) {
			errors = append(
				errors,
				field+": source text does not contain this fact type",
			)
		}
	}
	if payload.RuleType == "SINGLE_SUBJECT_MIN" {
		for _, field := range fields {
			if !strings.HasPrefix(field, biz.FieldSingleSubjectScoresPrefix) {
				errors = append(
					errors,
					"SINGLE_SUBJECT_MIN requires a single_subject_scores field",
				)
				break
			}
		}
	}
	return strings.Join(errors, "; "), nil
}

func scopeHasRequiredApplicability(scope biz.RuleScope) bool {
	return strings.TrimSpace(scope.Province) != "" &&
		scope.ApplicationYear > 0 &&
		strings.TrimSpace(scope.Category) != "" &&
		strings.TrimSpace(scope.Batch) != "" &&
		scope.UniversityID > 0
}

func scopeMatchesPlan(scope biz.RuleScope, rows []rulePlanScopeRow) bool {
	if len(scope.MajorCodes) > 0 {
		for _, majorCode := range scope.MajorCodes {
			if !scopeMatchesPlanRow(scope, rows, majorCode) {
				return false
			}
		}
		return true
	}
	return scopeMatchesPlanRow(scope, rows, scope.MajorCode)
}

func scopeMatchesPlanRow(
	scope biz.RuleScope,
	rows []rulePlanScopeRow,
	majorCode string,
) bool {
	for _, row := range rows {
		if row.Province != scope.Province ||
			row.ApplicationYear != scope.ApplicationYear ||
			row.Category != scope.Category ||
			row.Batch != scope.Batch {
			continue
		}
		if scope.MajorGroup != "" &&
			normalizeRulePlanGroup(row.MajorGroup) !=
				normalizeRulePlanGroup(scope.MajorGroup) {
			continue
		}
		if majorCode != "" && row.MajorCode != majorCode {
			continue
		}
		return true
	}
	return false
}

func normalizeRulePlanGroup(value string) string {
	return strings.TrimSpace(strings.Trim(value, "（）()"))
}

func collectRuleExpressionFields(
	expression *biz.RuleExpression,
	fields *[]string,
) {
	if expression == nil {
		return
	}
	if expression.Field != "" {
		*fields = append(*fields, expression.Field)
	}
	collectRuleExpressionFields(expression.Child, fields)
	collectRuleExpressionFields(expression.Left, fields)
	collectRuleExpressionFields(expression.Right, fields)
}

func sourceSupportsRuleField(sourceText string, field string) bool {
	if strings.HasPrefix(field, biz.FieldSingleSubjectScoresPrefix) {
		subject := strings.TrimPrefix(field, biz.FieldSingleSubjectScoresPrefix)
		if subject == "英语" {
			return strings.Contains(sourceText, "英语") ||
				strings.Contains(sourceText, "外语") ||
				strings.Contains(sourceText, "英文")
		}
		return strings.Contains(sourceText, subject)
	}
	switch {
	case field == biz.FieldGender:
		return strings.Contains(sourceText, "男") ||
			strings.Contains(sourceText, "女") ||
			strings.Contains(sourceText, "性别")
	case strings.HasPrefix(field, "physical_exam."):
		return strings.Contains(sourceText, "体检") ||
			strings.Contains(sourceText, "色") ||
			strings.Contains(sourceText, "视力") ||
			strings.Contains(sourceText, "身高") ||
			strings.Contains(sourceText, "听力") ||
			strings.Contains(sourceText, "口吃")
	case field == biz.FieldSubjects:
		return strings.Contains(sourceText, "选科") ||
			strings.Contains(sourceText, "科目") ||
			strings.Contains(sourceText, "首选") ||
			strings.Contains(sourceText, "再选")
	case field == "foreign_language":
		return strings.Contains(sourceText, "外语") ||
			strings.Contains(sourceText, "语种") ||
			strings.Contains(sourceText, "英语")
	}
	return true
}
