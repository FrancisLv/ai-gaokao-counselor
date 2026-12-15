package gateway

import (
	"context"
	"errors"
	"sort"
	"strings"
)

const defaultEnrollmentPlanPageSize = 20

var errEnrollmentPlanPageSizeInvalid = errors.New("INVALID_PAGE_SIZE")

type EnrollmentPlanQueryFilter struct {
	ApplicationYear int
	Province        string
	UniversityName  string
	Category        string
	Batch           string
	MajorGroup      string
	ProgramType     string
	MajorNames      []string
	Page            int
	PageSize        int
}

type EnrollmentPlanQueryOptions struct {
	ApplicationYears []int    `json:"application_years"`
	Categories       []string `json:"categories"`
	ProgramTypes     []string `json:"program_types"`
}

type EnrollmentPlanQueryItem struct {
	ID              int64    `json:"id"`
	ApplicationYear int      `json:"application_year"`
	Province        string   `json:"province"`
	UniversityID    int64    `json:"university_id"`
	UniversityName  string   `json:"university_name"`
	UniversityCode  string   `json:"university_code"`
	Category        string   `json:"category"`
	Batch           string   `json:"batch"`
	MajorGroup      string   `json:"major_group"`
	MajorCode       string   `json:"major_code"`
	MajorName       string   `json:"major_name"`
	PlanProgramType string   `json:"plan_program_type"`
	PlanCount       int      `json:"plan_count"`
	SubjectReq      string   `json:"subject_req"`
	Duration        string   `json:"duration"`
	Tuition         *float64 `json:"tuition"`
	MajorNote       string   `json:"major_note"`
}

type EnrollmentPlanQueryResult struct {
	Items           []EnrollmentPlanQueryItem  `json:"items"`
	Total           int                        `json:"total"`
	TotalPages      int                        `json:"total_pages"`
	MajorGroups     []string                   `json:"major_groups"`
	MajorGroupCount int                        `json:"major_group_count"`
	Page            int                        `json:"page"`
	PageSize        int                        `json:"page_size"`
	Options         EnrollmentPlanQueryOptions `json:"options"`
}

func (p *PostgresAdmin) QueryEnrollmentPlans(
	ctx context.Context,
	accountID string,
	filter EnrollmentPlanQueryFilter,
) (EnrollmentPlanQueryResult, error) {
	if err := p.RequireAdmin(ctx, accountID); err != nil {
		return EnrollmentPlanQueryResult{}, err
	}
	filter.Province = strings.TrimSpace(filter.Province)
	filter.UniversityName = strings.TrimSpace(filter.UniversityName)
	filter.Category = strings.TrimSpace(filter.Category)
	filter.Batch = strings.TrimSpace(filter.Batch)
	filter.MajorGroup = strings.TrimSpace(filter.MajorGroup)
	filter.ProgramType = strings.TrimSpace(filter.ProgramType)
	filter.MajorNames = normalizedEnrollmentPlanMajorNames(filter.MajorNames)
	if filter.Page <= 0 {
		filter.Page = 1
	}
	if filter.PageSize < 0 || filter.PageSize > 100 {
		return EnrollmentPlanQueryResult{}, errEnrollmentPlanPageSizeInvalid
	}
	if filter.PageSize == 0 {
		filter.PageSize = defaultEnrollmentPlanPageSize
	}
	options, err := p.enrollmentPlanQueryOptions(ctx)
	if err != nil {
		return EnrollmentPlanQueryResult{}, err
	}
	var total int
	var majorGroups []string
	if err := p.pool.QueryRow(ctx, `
		SELECT COUNT(*)::int,
		       COALESCE(
		           array_agg(
		               DISTINCT btrim(plan.major_group)
		               ORDER BY btrim(plan.major_group)
		           ) FILTER (
		               WHERE btrim(COALESCE(plan.major_group, '')) <> ''
		           ),
		           ARRAY[]::text[]
		       )
		FROM enrollment_plan plan
		LEFT JOIN university ON university.id = plan.university_id
		WHERE ($1 = 0 OR plan.year = $1)
		  AND ($2 = '' OR btrim(plan.province) = btrim($2))
		  AND (
		      $3 = ''
		      OR btrim(
		          COALESCE(
		              NULLIF(plan.university_name, ''),
		              university.name,
		              ''
		          )
		      ) = btrim($3)
		  )
		  AND ($4 = '' OR btrim(plan.category) = btrim($4))
			  AND ($5 = '' OR btrim(plan.batch) = btrim($5))
			  AND (
			      $6 = ''
			      OR btrim(COALESCE(plan.major_group, '')) = btrim($6)
			  )
			  AND (
			      $7 = ''
			      OR btrim(plan.plan_program_type) = btrim($7)
			  )
		  AND (
			      cardinality($8::text[]) = 0
			      OR btrim(plan.major_name) = ANY($8::text[])
		  )`,
		filter.ApplicationYear,
		filter.Province,
		filter.UniversityName,
		filter.Category,
		filter.Batch,
		filter.MajorGroup,
		filter.ProgramType,
		filter.MajorNames,
	).Scan(&total, &majorGroups); err != nil {
		return EnrollmentPlanQueryResult{}, err
	}
	if majorGroups == nil {
		majorGroups = []string{}
	}
	totalPages := 0
	if total > 0 {
		totalPages = (total + filter.PageSize - 1) / filter.PageSize
	}
	if totalPages == 0 {
		filter.Page = 1
	} else if filter.Page > totalPages {
		filter.Page = totalPages
	}
	offset := (filter.Page - 1) * filter.PageSize
	rows, err := p.pool.Query(ctx, `
		SELECT plan.id, plan.year, plan.province, plan.university_id,
		       COALESCE(
		           NULLIF(plan.university_name, ''),
		           university.name,
		           ''
		       ),
		       COALESCE(plan.university_code, ''),
		       plan.category, plan.batch,
		       COALESCE(plan.major_group, ''),
		       COALESCE(plan.major_code, ''),
		       COALESCE(plan.major_name, ''),
			       plan.plan_program_type,
		       plan.plan_count,
		       COALESCE(plan.subject_req, ''),
		       COALESCE(plan.duration, major.duration, ''),
		       COALESCE(plan.tuition, major.tuition),
		       COALESCE(major.major_note, '')
		FROM enrollment_plan plan
		LEFT JOIN university ON university.id = plan.university_id
		LEFT JOIN major ON major.id = plan.major_id
		WHERE ($1 = 0 OR plan.year = $1)
		  AND ($2 = '' OR btrim(plan.province) = btrim($2))
		  AND (
		      $3 = ''
		      OR btrim(
		          COALESCE(
		              NULLIF(plan.university_name, ''),
		              university.name,
		              ''
		          )
		      ) = btrim($3)
		  )
		  AND ($4 = '' OR btrim(plan.category) = btrim($4))
			  AND ($5 = '' OR btrim(plan.batch) = btrim($5))
			  AND (
			      $6 = ''
			      OR btrim(COALESCE(plan.major_group, '')) = btrim($6)
			  )
			  AND (
			      $7 = ''
			      OR btrim(plan.plan_program_type) = btrim($7)
			  )
		  AND (
			      cardinality($8::text[]) = 0
			      OR btrim(plan.major_name) = ANY($8::text[])
		  )
		ORDER BY plan.year DESC, plan.province, plan.university_name,
		         plan.category, plan.batch, plan.major_group,
		         plan.major_code, plan.id
			LIMIT $9 OFFSET $10`,
		filter.ApplicationYear,
		filter.Province,
		filter.UniversityName,
		filter.Category,
		filter.Batch,
		filter.MajorGroup,
		filter.ProgramType,
		filter.MajorNames,
		filter.PageSize,
		offset,
	)
	if err != nil {
		return EnrollmentPlanQueryResult{}, err
	}
	defer rows.Close()
	result := EnrollmentPlanQueryResult{
		Items:           []EnrollmentPlanQueryItem{},
		Total:           total,
		TotalPages:      totalPages,
		MajorGroups:     majorGroups,
		MajorGroupCount: len(majorGroups),
		Page:            filter.Page,
		PageSize:        filter.PageSize,
		Options:         options,
	}
	for rows.Next() {
		var item EnrollmentPlanQueryItem
		if err := rows.Scan(
			&item.ID,
			&item.ApplicationYear,
			&item.Province,
			&item.UniversityID,
			&item.UniversityName,
			&item.UniversityCode,
			&item.Category,
			&item.Batch,
			&item.MajorGroup,
			&item.MajorCode,
			&item.MajorName,
			&item.PlanProgramType,
			&item.PlanCount,
			&item.SubjectReq,
			&item.Duration,
			&item.Tuition,
			&item.MajorNote,
		); err != nil {
			return EnrollmentPlanQueryResult{}, err
		}
		result.Items = append(result.Items, item)
	}
	if err := rows.Err(); err != nil {
		return EnrollmentPlanQueryResult{}, err
	}
	return result, nil
}

func (p *PostgresAdmin) enrollmentPlanQueryOptions(
	ctx context.Context,
) (EnrollmentPlanQueryOptions, error) {
	options := EnrollmentPlanQueryOptions{
		ApplicationYears: []int{},
		Categories:       []string{},
		ProgramTypes:     []string{},
	}
	rows, err := p.pool.Query(ctx, `
		SELECT DISTINCT year
		FROM enrollment_plan
		ORDER BY year DESC`)
	if err != nil {
		return EnrollmentPlanQueryOptions{}, err
	}
	for rows.Next() {
		var year int
		if err := rows.Scan(&year); err != nil {
			rows.Close()
			return EnrollmentPlanQueryOptions{}, err
		}
		options.ApplicationYears = append(options.ApplicationYears, year)
	}
	rows.Close()
	rows, err = p.pool.Query(ctx, `
		SELECT DISTINCT category
		FROM enrollment_plan
		WHERE btrim(category) <> ''
		ORDER BY category`)
	if err != nil {
		return EnrollmentPlanQueryOptions{}, err
	}
	for rows.Next() {
		var category string
		if err := rows.Scan(&category); err != nil {
			rows.Close()
			return EnrollmentPlanQueryOptions{}, err
		}
		options.Categories = append(options.Categories, category)
	}
	rows.Close()
	rows, err = p.pool.Query(ctx, `
		SELECT DISTINCT plan_program_type
		FROM enrollment_plan
		WHERE btrim(plan_program_type) <> ''
		ORDER BY plan_program_type`)
	if err != nil {
		return EnrollmentPlanQueryOptions{}, err
	}
	for rows.Next() {
		var programType string
		if err := rows.Scan(&programType); err != nil {
			rows.Close()
			return EnrollmentPlanQueryOptions{}, err
		}
		options.ProgramTypes = append(options.ProgramTypes, programType)
	}
	rows.Close()
	return options, rows.Err()
}

func normalizedEnrollmentPlanMajorNames(values []string) []string {
	seen := map[string]bool{}
	result := []string{}
	for _, value := range values {
		normalized := strings.TrimSpace(value)
		if normalized == "" || seen[normalized] {
			continue
		}
		seen[normalized] = true
		result = append(result, normalized)
	}
	sort.Strings(result)
	return result
}

func parseEnrollmentPlanMajorNames(value string) []string {
	return normalizedEnrollmentPlanMajorNames(strings.FieldsFunc(
		value,
		func(char rune) bool {
			return char == '、' || char == '，' || char == ','
		},
	))
}
