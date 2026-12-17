package gateway

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"strings"
	"unicode"

	"github.com/jackc/pgx/v5"
)

type CharterRulePlanCheckInput struct {
	RuleSetID  string
	TemplateID string
	Province   string
	Category   string
	Batch      string
}

type CharterRulePlanCheckContext struct {
	RuleSetID  string   `json:"rule_set_id"`
	TemplateID string   `json:"template_id"`
	MajorNames []string `json:"major_names"`
}

type CharterRulePlanCheckStore interface {
	ResolveCharterRulePlanCheckContext(
		context.Context,
		string,
		CharterRulePlanCheckInput,
	) (CharterRulePlanCheckContext, error)
}

type persistedMajorClassDiagnostic struct {
	SourceClassName  string   `json:"source_class_name"`
	MemberMajorNames []string `json:"member_major_names"`
}

func (p *PostgresAdmin) ResolveCharterRulePlanCheckContext(
	ctx context.Context,
	accountID string,
	input CharterRulePlanCheckInput,
) (CharterRulePlanCheckContext, error) {
	if err := p.RequireAdmin(ctx, accountID); err != nil {
		return CharterRulePlanCheckContext{}, err
	}
	input.RuleSetID = strings.TrimSpace(input.RuleSetID)
	input.TemplateID = strings.TrimSpace(input.TemplateID)
	input.Province = strings.TrimSpace(input.Province)
	input.Category = strings.TrimSpace(input.Category)
	input.Batch = strings.TrimSpace(input.Batch)
	if input.RuleSetID == "" ||
		input.TemplateID == "" ||
		input.Province == "" ||
		input.Category == "" ||
		input.Batch == "" {
		return CharterRulePlanCheckContext{}, fmt.Errorf(
			"%w: PLAN_CHECK_CONTEXT_REQUIRED",
			ErrAdminRevisionInvalid,
		)
	}
	var selectors []string
	var rawDiagnostics []byte
	err := p.pool.QueryRow(ctx, `
		SELECT template.major_selectors,
		       COALESCE(
		           binding.major_class_diagnostics,
		           '[]'::jsonb
		       )
		FROM charter_rule_set rule_set
		JOIN charter_rule_set_candidate member
		  ON member.rule_set_id = rule_set.rule_set_id
		JOIN rule_extraction_candidate candidate
		  ON candidate.candidate_id = member.candidate_id
		JOIN rule_template template
		  ON template.template_id = candidate.rule_template_id
		JOIN rule_template_plan_binding binding
		  ON binding.template_id = template.template_id
		 AND binding.rule_set_id = rule_set.rule_set_id
		 AND binding.province = $3
		 AND binding.category = $4
		 AND binding.batch = $5
		 AND binding.data_revision_id = (
		     SELECT current.revision_id
		     FROM admission_data_current_revision current
		     WHERE current.province = binding.province
		       AND current.application_year =
		           binding.application_year
		       AND current.category = binding.category
		       AND current.batch = binding.batch
		 )
		WHERE rule_set.rule_set_id = $1::uuid
		  AND template.template_id = $2
		  AND $3 = ANY(rule_set.selected_provinces)
		LIMIT 1`,
		input.RuleSetID,
		input.TemplateID,
		input.Province,
		input.Category,
		input.Batch,
	).Scan(&selectors, &rawDiagnostics)
	if errors.Is(err, pgx.ErrNoRows) {
		return CharterRulePlanCheckContext{}, ErrAdminNotFound
	}
	if err != nil {
		return CharterRulePlanCheckContext{}, err
	}
	var diagnostics []persistedMajorClassDiagnostic
	if len(rawDiagnostics) > 0 {
		if err := json.Unmarshal(rawDiagnostics, &diagnostics); err != nil {
			return CharterRulePlanCheckContext{}, err
		}
	}
	membersByClass := map[string][]string{}
	for _, diagnostic := range diagnostics {
		key := canonicalPlanCheckMajorName(diagnostic.SourceClassName)
		if key == "" {
			continue
		}
		members := make([]string, 0, len(diagnostic.MemberMajorNames))
		for _, member := range diagnostic.MemberMajorNames {
			name := strings.TrimSpace(member)
			if name != "" {
				members = append(members, name)
			}
		}
		membersByClass[key] = members
	}
	expanded := make([]string, 0, len(selectors))
	seen := map[string]bool{}
	for _, selector := range selectors {
		normalized := canonicalPlanCheckMajorName(selector)
		if normalized == "" {
			continue
		}
		candidates, resolved := membersByClass[normalized]
		if !resolved {
			candidates = []string{strings.TrimSpace(selector)}
		}
		for _, candidate := range candidates {
			name := strings.TrimSpace(candidate)
			if name == "" || seen[name] {
				continue
			}
			seen[name] = true
			expanded = append(expanded, name)
		}
	}
	return CharterRulePlanCheckContext{
		RuleSetID:  input.RuleSetID,
		TemplateID: input.TemplateID,
		MajorNames: expanded,
	}, nil
}

func canonicalPlanCheckMajorName(value string) string {
	var builder strings.Builder
	for _, item := range value {
		if unicode.IsSpace(item) {
			continue
		}
		switch item {
		case '（':
			builder.WriteRune('(')
		case '）':
			builder.WriteRune(')')
		default:
			builder.WriteRune(item)
		}
	}
	normalized := strings.Trim(
		builder.String(),
		"。；;，,：: ",
	)
	for strings.HasSuffix(normalized, "专业") {
		normalized = strings.TrimSuffix(normalized, "专业")
	}
	return normalized
}
