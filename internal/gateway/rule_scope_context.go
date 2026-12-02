package gateway

import (
	"context"
	"encoding/json"
	"strconv"
	"strings"

	"github.com/jackc/pgx/v5"

	"github.com/choucisan/ai-gaokao-counselor/internal/algo/biz"
)

func (p *PostgresAdmin) loadRuleScopeContexts(
	ctx context.Context,
	candidates []AdminCandidate,
) (map[string]*AdminRuleScopeContext, error) {
	result := map[string]*AdminRuleScopeContext{}
	cache := map[string]*AdminRuleScopeContext{}
	for _, candidate := range candidates {
		if strings.TrimSpace(candidate.NormalizedRuleJSON) == "" {
			continue
		}
		var rule ruleCandidateRulePayload
		if err := json.Unmarshal(
			[]byte(candidate.NormalizedRuleJSON),
			&rule,
		); err != nil {
			continue
		}
		scope := rule.Scope
		if scope.UniversityID <= 0 ||
			scope.ApplicationYear <= 0 ||
			strings.TrimSpace(scope.Province) == "" ||
			strings.TrimSpace(scope.Category) == "" ||
			strings.TrimSpace(scope.Batch) == "" {
			continue
		}
		key := strings.Join([]string{
			strconv.Itoa(scope.UniversityID),
			strconv.Itoa(scope.ApplicationYear),
			scope.Province,
			scope.Category,
			scope.Batch,
			normalizeRulePlanGroup(scope.MajorGroup),
			scope.MajorCode,
			strings.Join(scope.MajorCodeSet(), "\x00"),
		}, "\x00")
		contextValue, ok := cache[key]
		if !ok {
			loaded, err := p.loadRuleScopeContext(ctx, scope)
			if err != nil {
				return nil, err
			}
			contextValue = loaded
			cache[key] = contextValue
		}
		result[candidate.CandidateID] = contextValue
	}
	return result, nil
}

func (p *PostgresAdmin) loadRuleScopeContext(
	ctx context.Context,
	scope biz.RuleScope,
) (*AdminRuleScopeContext, error) {
	contextValue := &AdminRuleScopeContext{
		UniversityID:    int64(scope.UniversityID),
		Province:        scope.Province,
		ApplicationYear: scope.ApplicationYear,
		Category:        scope.Category,
		Batch:           scope.Batch,
		MajorGroup:      scope.MajorGroup,
		MajorCode:       scope.MajorCode,
		Majors:          []AdminRuleScopeMajor{},
	}
	err := p.pool.QueryRow(ctx, `
		SELECT name, COALESCE(school_id, '')
		FROM university
		WHERE id = $1`,
		scope.UniversityID,
	).Scan(&contextValue.UniversityName, &contextValue.SchoolID)
	if errorsIsNoRows(err) {
		return contextValue, nil
	}
	if err != nil {
		return nil, err
	}
	if strings.TrimSpace(scope.MajorGroup) == "" &&
		len(scope.MajorCodeSet()) == 0 {
		return contextValue, nil
	}
	majorCodes := scope.MajorCodeSet()
	rows, err := p.pool.Query(ctx, `
		SELECT DISTINCT major_code, major_name
		FROM enrollment_plan
		WHERE university_id = $1
		  AND year = $2
		  AND province = $3
		  AND category = $4
		  AND batch = $5
		  AND (
		      ($6 <> '' AND btrim(major_group, '（）()') = btrim($6, '（）()'))
		      OR
		      ($6 = '' AND cardinality($7::text[]) > 0 AND major_code = ANY($7))
		  )
		ORDER BY major_code, major_name`,
		scope.UniversityID,
		scope.ApplicationYear,
		scope.Province,
		scope.Category,
		scope.Batch,
		strings.TrimSpace(scope.MajorGroup),
		majorCodes,
	)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	for rows.Next() {
		var major AdminRuleScopeMajor
		if err := rows.Scan(&major.MajorCode, &major.MajorName); err != nil {
			return nil, err
		}
		contextValue.Majors = append(contextValue.Majors, major)
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	contextValue.Majors = deduplicateRuleScopeMajors(contextValue.Majors)
	selectedNames := []string{}
	for _, major := range contextValue.Majors {
		if containsStringValue(majorCodes, major.MajorCode) {
			selectedNames = append(selectedNames, major.MajorName)
		}
	}
	contextValue.SelectedMajor = strings.Join(selectedNames, "、")
	return contextValue, nil
}

func deduplicateRuleScopeMajors(
	majors []AdminRuleScopeMajor,
) []AdminRuleScopeMajor {
	result := make([]AdminRuleScopeMajor, 0, len(majors))
	seen := map[string]bool{}
	for _, major := range majors {
		key := major.MajorCode + "\x00" + major.MajorName
		if seen[key] {
			continue
		}
		seen[key] = true
		result = append(result, major)
	}
	return result
}

func errorsIsNoRows(err error) bool {
	return err == pgx.ErrNoRows
}

func containsStringValue(values []string, wanted string) bool {
	for _, value := range values {
		if value == wanted {
			return true
		}
	}
	return false
}
