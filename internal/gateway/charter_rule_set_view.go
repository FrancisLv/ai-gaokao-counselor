package gateway

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"slices"
	"sort"
	"strings"
	"time"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5"
)

type CharterRuleSetViewFilter struct {
	ApplicationYear int
	Province        string
	UniversityID    int64
	UniversityQuery string
	IncludeHistory  bool
}

type CharterRuleSetViewUniversityOption struct {
	UniversityID   int64  `json:"university_id"`
	UniversityName string `json:"university_name"`
}

type CharterRuleSetViewOptions struct {
	ApplicationYears []int                                `json:"application_years"`
	Provinces        []string                             `json:"provinces"`
	Universities     []CharterRuleSetViewUniversityOption `json:"universities"`
}

type CharterRuleSetProvinceView struct {
	RuleSetID               string                          `json:"rule_set_id"`
	BatchID                 string                          `json:"batch_id"`
	DocID                   string                          `json:"doc_id"`
	Revision                int                             `json:"revision"`
	Status                  string                          `json:"status"`
	RuleCount               int                             `json:"rule_count"`
	RulesSHA256             string                          `json:"rules_sha256"`
	ApprovedBy              string                          `json:"approved_by"`
	ApprovedAt              time.Time                       `json:"approved_at"`
	UniversityID            int64                           `json:"university_id"`
	UniversityName          string                          `json:"university_name"`
	SchoolID                string                          `json:"school_id"`
	ApplicationYear         int                             `json:"application_year"`
	Province                string                          `json:"province"`
	SelectedProvinces       []string                        `json:"selected_provinces"`
	ViewConfirmed           bool                            `json:"view_confirmed"`
	ViewConfirmedBy         string                          `json:"view_confirmed_by"`
	ViewConfirmedAt         *time.Time                      `json:"view_confirmed_at"`
	ExecutionSnapshotSHA256 string                          `json:"execution_snapshot_sha256"`
	Readiness               CharterRuleSetProvinceReadiness `json:"readiness"`
}

type CharterRuleSetViewList struct {
	Items   []CharterRuleSetProvinceView `json:"items"`
	Options CharterRuleSetViewOptions    `json:"options"`
}

type CharterRuleSetViewOffer struct {
	MajorGroup   string `json:"major_group"`
	MajorCode    string `json:"major_code"`
	MajorName    string `json:"major_name"`
	RuleSelected bool   `json:"rule_selected"`
	MatchKind    string `json:"match_kind"`
}

type CharterRuleSetViewMajorGroup struct {
	MajorGroup string                    `json:"major_group"`
	Majors     []CharterRuleSetViewOffer `json:"majors"`
}

type CharterRuleSetV1ScopeExclusion struct {
	MajorNames                   []string `json:"major_names"`
	ReasonCode                   string   `json:"reason_code"`
	PolicyVersion                string   `json:"policy_version"`
	ArtSpecialMajorRosterVersion string   `json:"art_special_major_roster_version"`
}

type CharterRuleSetRuleView struct {
	RuleID                    string                           `json:"rule_id"`
	TemplateID                string                           `json:"template_id"`
	RuleKey                   string                           `json:"rule_key"`
	RuleType                  string                           `json:"rule_type"`
	Category                  string                           `json:"category"`
	Batch                     string                           `json:"batch"`
	QualityStatus             string                           `json:"quality_status"`
	SourceSection             string                           `json:"source_section"`
	SourceText                string                           `json:"source_text"`
	MajorSelectors            []string                         `json:"major_selectors"`
	AcademicUnitNames         []string                         `json:"academic_unit_names"`
	SpecialPlanNames          []string                         `json:"special_plan_names"`
	V1ScopeExclusions         []CharterRuleSetV1ScopeExclusion `json:"v1_scope_exclusions"`
	ApplicabilityMode         string                           `json:"applicability_mode"`
	ApplicableProvinces       []string                         `json:"applicable_provinces"`
	MajorCodes                []string                         `json:"major_codes"`
	MatchedOffers             []CharterRuleSetViewOffer        `json:"matched_offers"`
	MajorGroups               []CharterRuleSetViewMajorGroup   `json:"major_groups"`
	DirectOfferCount          int                              `json:"direct_offer_count"`
	ContainedOfferCount       int                              `json:"contained_offer_count"`
	MissingMajorNames         []string                         `json:"missing_major_names"`
	AmbiguousMajorNames       []string                         `json:"ambiguous_major_names"`
	UnresolvedMajorClassNames []string                         `json:"unresolved_major_class_names"`
	MajorClassDiagnostics     json.RawMessage                  `json:"major_class_diagnostics"`
	ScopeJSON                 string                           `json:"scope_json"`
	RequiredProfileFieldsJSON string                           `json:"required_profile_fields_json"`
	ExpressionJSON            string                           `json:"expression_json"`
	ReasonCode                string                           `json:"reason_code"`
	SourceChunkID             string                           `json:"source_chunk_id"`
	SourceSHA256              string                           `json:"source_sha256"`
	EvidenceID                string                           `json:"evidence_id"`
	ReviewStatus              string                           `json:"review_status"`
}

type CharterRuleSetNonExecutableView struct {
	TemplateID                  string                           `json:"template_id"`
	RuleKey                     string                           `json:"rule_key"`
	RuleType                    string                           `json:"rule_type"`
	ReasonCode                  string                           `json:"reason_code"`
	ExpressionJSON              string                           `json:"expression_json"`
	ScopeBasis                  string                           `json:"scope_basis"`
	Category                    string                           `json:"category"`
	Batch                       string                           `json:"batch"`
	QualityStatus               string                           `json:"quality_status"`
	Reason                      string                           `json:"reason"`
	MajorSelectors              []string                         `json:"major_selectors"`
	AcademicUnitNames           []string                         `json:"academic_unit_names"`
	UnresolvedAcademicUnitNames []string                         `json:"unresolved_academic_unit_names"`
	SpecialPlanNames            []string                         `json:"special_plan_names"`
	V1ScopeExclusions           []CharterRuleSetV1ScopeExclusion `json:"v1_scope_exclusions"`
	ApplicabilityMode           string                           `json:"applicability_mode"`
	ApplicableProvinces         []string                         `json:"applicable_provinces"`
	SpecialPlanMatchStatus      string                           `json:"special_plan_match_status"`
	CanConfirmNotOffered        bool                             `json:"can_confirm_special_plan_not_offered"`
	NotOfferedConfirmed         bool                             `json:"special_plan_not_offered_confirmed"`
	MissingMajorNames           []string                         `json:"missing_major_names"`
	AmbiguousMajorNames         []string                         `json:"ambiguous_major_names"`
	UnresolvedMajorClasses      []string                         `json:"unresolved_major_class_names"`
	MajorClassDiagnostics       json.RawMessage                  `json:"major_class_diagnostics"`
	SourceSection               string                           `json:"source_section"`
	SourceText                  string                           `json:"source_text"`
}

type CharterRuleSetProvinceDetail struct {
	View                    CharterRuleSetProvinceView        `json:"view"`
	Rules                   []CharterRuleSetRuleView          `json:"rules"`
	NotApplicable           []CharterRuleSetNonExecutableView `json:"not_applicable"`
	UnsupportedSpecialPlans []CharterRuleSetNonExecutableView `json:"unsupported_special_plans"`
	Blocked                 []CharterRuleSetNonExecutableView `json:"blocked"`
}

type CharterRuleSetViewConfirmation struct {
	ConfirmationID          string    `json:"confirmation_id"`
	RuleSetID               string    `json:"rule_set_id"`
	Revision                int       `json:"revision"`
	RulesSHA256             string    `json:"rules_sha256"`
	SelectedProvinces       []string  `json:"selected_provinces"`
	ExecutionSnapshotID     string    `json:"execution_snapshot_id"`
	ExecutionSnapshotSHA256 string    `json:"execution_snapshot_sha256"`
	ReviewedBy              string    `json:"reviewed_by"`
	ConfirmedAt             time.Time `json:"confirmed_at"`
}

type CharterRuleSetViewConfirmationInput struct {
	RuleSetID               string
	Revision                int
	RulesSHA256             string
	SelectedProvinces       []string
	ExecutionSnapshotSHA256 string
	IdempotencyKey          string
}

type CharterSpecialPlanNotOfferedConfirmationInput struct {
	RuleSetID       string
	TemplateID      string
	Province        string
	ApplicationYear int
	Rationale       string
	IdempotencyKey  string
}

type CharterSpecialPlanNotOfferedConfirmation struct {
	ConfirmationID   string    `json:"confirmation_id"`
	RuleSetID        string    `json:"rule_set_id"`
	TemplateID       string    `json:"template_id"`
	DataRevisionID   string    `json:"data_revision_id"`
	Province         string    `json:"province"`
	ApplicationYear  int       `json:"application_year"`
	SpecialPlanNames []string  `json:"special_plan_names"`
	ConfirmedBy      string    `json:"confirmed_by"`
	ConfirmedAt      time.Time `json:"confirmed_at"`
}

type CharterSpecialPlanNotOfferedConfirmationResult struct {
	Confirmations []CharterSpecialPlanNotOfferedConfirmation `json:"confirmations"`
}

type charterRuleSetViewRow struct {
	RuleSetID               string
	BatchID                 string
	DocID                   string
	Revision                int
	Status                  string
	RuleCount               int
	RulesSHA256             string
	ApprovedBy              string
	ApprovedAt              time.Time
	UniversityID            int64
	UniversityName          string
	SchoolID                string
	ApplicationYear         int
	Province                string
	SelectedProvinces       []string
	ViewConfirmed           bool
	ViewConfirmedBy         string
	ViewConfirmedAt         *time.Time
	ExecutionSnapshotSHA256 string
}

type charterRuleViewBindingRow struct {
	TemplateID                     string
	UniversityID                   int64
	ApplicationYear                int
	SourceRevisionID               string
	SourceChunkID                  string
	SourceSHA256                   string
	RuleKey                        string
	RuleType                       string
	ScopeBasis                     string
	MajorSelectors                 []string
	AcademicUnitNames              []string
	SpecialPlanNames               []string
	V1ScopeExclusions              []byte
	ApplicabilityMode              string
	ApplicableProvinces            []string
	Expression                     []byte
	RequiredProfileFields          []byte
	ReasonCode                     string
	Category                       string
	Batch                          string
	QualityStatus                  string
	BlockingReason                 string
	SpecialPlanNotOfferedConfirmed bool
	MatchedOffers                  []byte
	MissingMajorNames              []string
	AmbiguousMajorNames            []string
	UnresolvedMajorClasses         []string
	UnresolvedAcademicUnits        []string
	MajorClassDiagnostics          []byte
	Notes                          []byte
	SourceSection                  string
	SourceText                     string
}

func decodeCharterRuleSetV1ScopeExclusions(
	raw []byte,
) ([]CharterRuleSetV1ScopeExclusion, error) {
	result := []CharterRuleSetV1ScopeExclusion{}
	if len(raw) == 0 {
		return result, nil
	}
	if err := json.Unmarshal(raw, &result); err != nil {
		return nil, fmt.Errorf(
			"decode v1_scope_exclusions: %w",
			err,
		)
	}
	if result == nil {
		result = []CharterRuleSetV1ScopeExclusion{}
	}
	return result, nil
}

func (p *PostgresAdmin) ListCharterRuleSetViews(
	ctx context.Context,
	accountID string,
	filter CharterRuleSetViewFilter,
) (CharterRuleSetViewList, error) {
	if err := p.RequireAdmin(ctx, accountID); err != nil {
		return CharterRuleSetViewList{}, err
	}
	filter.Province = strings.TrimSpace(filter.Province)
	filter.UniversityQuery = strings.TrimSpace(filter.UniversityQuery)
	rows, err := p.pool.Query(ctx, `
		WITH ranked AS (
		    SELECT rule_set.*,
		           ROW_NUMBER() OVER (
		               PARTITION BY rule_set.doc_id
		               ORDER BY rule_set.revision DESC, rule_set.created_at DESC
		           ) AS row_number
		    FROM charter_rule_set rule_set
		)
		SELECT rule_set.rule_set_id::text, rule_set.batch_id::text,
		       rule_set.doc_id, rule_set.revision, rule_set.status,
		       rule_set.rule_count, rule_set.rules_sha256,
		       rule_set.approved_by, rule_set.approved_at,
		       revision.university_id, university.name,
		       university.school_id, revision.application_year,
		       selected.province, rule_set.selected_provinces,
		       COALESCE(confirmation.reviewed_by IS NOT NULL, FALSE),
		       COALESCE(confirmation.reviewed_by::text, ''),
		       confirmation.created_at
		FROM ranked rule_set
		JOIN rule_extraction_batch batch
		  ON batch.batch_id = rule_set.batch_id
		JOIN charter_revision revision
		  ON revision.revision_id =
		     substring(rule_set.doc_id from 9)::uuid
		JOIN university ON university.id = revision.university_id
		CROSS JOIN LATERAL unnest(rule_set.selected_provinces)
		    AS selected(province)
		LEFT JOIN LATERAL (
		    SELECT confirmation.reviewed_by, confirmation.created_at
		    FROM charter_rule_set_view_confirmation confirmation
		    WHERE confirmation.rule_set_id = rule_set.rule_set_id
		      AND confirmation.revision = rule_set.revision
		      AND confirmation.rules_sha256 = rule_set.rules_sha256
		      AND confirmation.selected_provinces =
		          rule_set.selected_provinces
		    ORDER BY confirmation.created_at DESC
		    LIMIT 1
		) confirmation ON TRUE
		WHERE ($4 OR rule_set.row_number = 1)
		  AND ($1 = 0 OR revision.application_year = $1)
		  AND ($2 = '' OR selected.province = $2)
		  AND ($3 = 0 OR revision.university_id = $3)
		  AND ($5 = '' OR university.name ILIKE '%' || $5 || '%')
		ORDER BY revision.application_year DESC, university.name,
		         selected.province, rule_set.revision DESC`,
		filter.ApplicationYear,
		filter.Province,
		filter.UniversityID,
		filter.IncludeHistory,
		filter.UniversityQuery,
	)
	if err != nil {
		return CharterRuleSetViewList{}, err
	}
	defer rows.Close()
	result := CharterRuleSetViewList{
		Items: []CharterRuleSetProvinceView{},
	}
	readinessCache := map[string]CharterRuleSetReadiness{}
	ruleSetCache := map[string]CharterRuleSet{}
	for rows.Next() {
		var row charterRuleSetViewRow
		if err := rows.Scan(
			&row.RuleSetID,
			&row.BatchID,
			&row.DocID,
			&row.Revision,
			&row.Status,
			&row.RuleCount,
			&row.RulesSHA256,
			&row.ApprovedBy,
			&row.ApprovedAt,
			&row.UniversityID,
			&row.UniversityName,
			&row.SchoolID,
			&row.ApplicationYear,
			&row.Province,
			&row.SelectedProvinces,
			&row.ViewConfirmed,
			&row.ViewConfirmedBy,
			&row.ViewConfirmedAt,
		); err != nil {
			return CharterRuleSetViewList{}, err
		}
		ruleSet, ok := ruleSetCache[row.RuleSetID]
		if !ok {
			ruleSet = CharterRuleSet{
				RuleSetID:         row.RuleSetID,
				BatchID:           row.BatchID,
				DocID:             row.DocID,
				Revision:          row.Revision,
				Status:            row.Status,
				SelectedProvinces: row.SelectedProvinces,
				RuleCount:         row.RuleCount,
				RulesSHA256:       row.RulesSHA256,
				ApprovedBy:        row.ApprovedBy,
				ApprovedAt:        row.ApprovedAt,
			}
			ruleSetCache[row.RuleSetID] = ruleSet
		}
		readiness, ok := readinessCache[row.RuleSetID]
		if !ok {
			readiness, err = p.charterRuleSetReadiness(ctx, ruleSet)
			if err != nil {
				return CharterRuleSetViewList{}, err
			}
			readinessCache[row.RuleSetID] = readiness
		}
		provinceReadiness := CharterRuleSetProvinceReadiness{
			Province: row.Province,
		}
		for _, item := range readiness.Provinces {
			if item.Province == row.Province {
				provinceReadiness = item
				break
			}
		}
		result.Items = append(result.Items, CharterRuleSetProvinceView{
			RuleSetID:               row.RuleSetID,
			BatchID:                 row.BatchID,
			DocID:                   row.DocID,
			Revision:                row.Revision,
			Status:                  row.Status,
			RuleCount:               row.RuleCount,
			RulesSHA256:             row.RulesSHA256,
			ApprovedBy:              row.ApprovedBy,
			ApprovedAt:              row.ApprovedAt,
			UniversityID:            row.UniversityID,
			UniversityName:          row.UniversityName,
			SchoolID:                row.SchoolID,
			ApplicationYear:         row.ApplicationYear,
			Province:                row.Province,
			SelectedProvinces:       row.SelectedProvinces,
			ViewConfirmed:           readiness.ViewConfirmed,
			ViewConfirmedBy:         readiness.ViewConfirmedBy,
			ViewConfirmedAt:         readiness.ViewConfirmedAt,
			ExecutionSnapshotSHA256: readiness.ExecutionSnapshotSHA256,
			Readiness:               provinceReadiness,
		})
	}
	if err := rows.Err(); err != nil {
		return CharterRuleSetViewList{}, err
	}
	options, err := p.charterRuleSetViewOptions(ctx)
	if err != nil {
		return CharterRuleSetViewList{}, err
	}
	result.Options = options
	return result, nil
}

func (p *PostgresAdmin) charterRuleSetViewOptions(
	ctx context.Context,
) (CharterRuleSetViewOptions, error) {
	options := CharterRuleSetViewOptions{
		ApplicationYears: []int{},
		Provinces:        []string{},
		Universities:     []CharterRuleSetViewUniversityOption{},
	}
	rows, err := p.pool.Query(ctx, `
		WITH current_rule_sets AS (
		    SELECT rule_set.*,
		           ROW_NUMBER() OVER (
		               PARTITION BY rule_set.doc_id
		               ORDER BY rule_set.revision DESC, rule_set.created_at DESC
		           ) AS row_number
		    FROM charter_rule_set rule_set
		)
		SELECT DISTINCT revision.application_year
		FROM current_rule_sets rule_set
		JOIN charter_revision revision
		  ON revision.revision_id =
		     substring(rule_set.doc_id from 9)::uuid
		WHERE rule_set.row_number = 1
		ORDER BY revision.application_year DESC`)
	if err != nil {
		return CharterRuleSetViewOptions{}, err
	}
	for rows.Next() {
		var year int
		if err := rows.Scan(&year); err != nil {
			rows.Close()
			return CharterRuleSetViewOptions{}, err
		}
		options.ApplicationYears = append(options.ApplicationYears, year)
	}
	rows.Close()

	rows, err = p.pool.Query(ctx, `
		WITH current_rule_sets AS (
		    SELECT rule_set.*,
		           ROW_NUMBER() OVER (
		               PARTITION BY rule_set.doc_id
		               ORDER BY rule_set.revision DESC, rule_set.created_at DESC
		           ) AS row_number
		    FROM charter_rule_set rule_set
		)
		SELECT DISTINCT selected.province
		FROM current_rule_sets rule_set
		CROSS JOIN LATERAL unnest(rule_set.selected_provinces)
		    AS selected(province)
		WHERE rule_set.row_number = 1
		ORDER BY selected.province`)
	if err != nil {
		return CharterRuleSetViewOptions{}, err
	}
	for rows.Next() {
		var province string
		if err := rows.Scan(&province); err != nil {
			rows.Close()
			return CharterRuleSetViewOptions{}, err
		}
		options.Provinces = append(options.Provinces, province)
	}
	rows.Close()

	rows, err = p.pool.Query(ctx, `
		WITH current_rule_sets AS (
		    SELECT rule_set.*,
		           ROW_NUMBER() OVER (
		               PARTITION BY rule_set.doc_id
		               ORDER BY rule_set.revision DESC, rule_set.created_at DESC
		           ) AS row_number
		    FROM charter_rule_set rule_set
		)
		SELECT DISTINCT university.id, university.name
		FROM current_rule_sets rule_set
		JOIN charter_revision revision
		  ON revision.revision_id =
		     substring(rule_set.doc_id from 9)::uuid
		JOIN university ON university.id = revision.university_id
		WHERE rule_set.row_number = 1
		ORDER BY university.name, university.id`)
	if err != nil {
		return CharterRuleSetViewOptions{}, err
	}
	for rows.Next() {
		var item CharterRuleSetViewUniversityOption
		if err := rows.Scan(&item.UniversityID, &item.UniversityName); err != nil {
			rows.Close()
			return CharterRuleSetViewOptions{}, err
		}
		options.Universities = append(options.Universities, item)
	}
	rows.Close()
	return options, rows.Err()
}

func (p *PostgresAdmin) GetCharterRuleSetProvinceView(
	ctx context.Context,
	accountID string,
	ruleSetID string,
	province string,
) (CharterRuleSetProvinceDetail, error) {
	if err := p.RequireAdmin(ctx, accountID); err != nil {
		return CharterRuleSetProvinceDetail{}, err
	}
	ruleSet, err := p.loadCharterRuleSetByID(ctx, ruleSetID)
	if errors.Is(err, pgx.ErrNoRows) {
		return CharterRuleSetProvinceDetail{}, ErrAdminNotFound
	}
	if err != nil {
		return CharterRuleSetProvinceDetail{}, err
	}
	province = strings.TrimSpace(province)
	if !slices.Contains(ruleSet.SelectedProvinces, province) {
		return CharterRuleSetProvinceDetail{}, ErrAdminNotFound
	}
	readiness, err := p.charterRuleSetReadiness(ctx, ruleSet)
	if err != nil {
		return CharterRuleSetProvinceDetail{}, err
	}
	var provinceReadiness CharterRuleSetProvinceReadiness
	for _, item := range readiness.Provinces {
		if item.Province == province {
			provinceReadiness = item
			break
		}
	}
	confirmation, err := p.latestCharterRuleSetViewConfirmation(ctx, ruleSet)
	if err != nil {
		return CharterRuleSetProvinceDetail{}, err
	}
	view := CharterRuleSetProvinceView{
		RuleSetID:               ruleSet.RuleSetID,
		BatchID:                 ruleSet.BatchID,
		DocID:                   ruleSet.DocID,
		Revision:                ruleSet.Revision,
		Status:                  ruleSet.Status,
		RuleCount:               ruleSet.RuleCount,
		RulesSHA256:             ruleSet.RulesSHA256,
		ApprovedBy:              ruleSet.ApprovedBy,
		ApprovedAt:              ruleSet.ApprovedAt,
		Province:                province,
		SelectedProvinces:       ruleSet.SelectedProvinces,
		ViewConfirmed:           confirmation != nil,
		ExecutionSnapshotSHA256: readiness.ExecutionSnapshotSHA256,
		Readiness:               provinceReadiness,
	}
	if confirmation != nil {
		view.ViewConfirmedBy = confirmation.ReviewedBy
		view.ViewConfirmedAt = &confirmation.ConfirmedAt
	}
	revisionID, err := charterRuleSetRevisionID(ruleSet.DocID)
	if err != nil {
		return CharterRuleSetProvinceDetail{}, ErrAdminNotFound
	}
	if err := p.pool.QueryRow(ctx, `
		SELECT revision.university_id, university.name,
		       university.school_id, revision.application_year
		FROM charter_revision revision
		JOIN university ON university.id = revision.university_id
		WHERE revision.revision_id = $1::uuid`,
		revisionID,
	).Scan(
		&view.UniversityID,
		&view.UniversityName,
		&view.SchoolID,
		&view.ApplicationYear,
	); err != nil {
		return CharterRuleSetProvinceDetail{}, err
	}
	releaseID := charterRuntimeReleaseID(ruleSet.RuleSetID)
	rows, err := p.pool.Query(ctx, `
		SELECT DISTINCT ON (
		           template.template_id, binding.category, binding.batch
		       )
		       template.template_id, template.university_id,
		       template.application_year,
		       COALESCE(template.source_revision_id::text, ''),
		       template.source_chunk_id, template.source_sha256,
		       template.rule_key, template.rule_type,
		       template.source_scope_basis,
		       template.major_selectors,
		       template.academic_unit_names,
		       template.special_plan_names,
		       template.v1_scope_exclusions,
		       template.applicability_mode,
		       template.applicable_provinces,
		       template.expression, template.required_profile_fields,
		       template.reason_code, binding.category, binding.batch,
		       binding.quality_status, binding.blocking_reason,
		       binding.matched_offers,
		       binding.missing_major_names, binding.ambiguous_major_names,
		       binding.unresolved_major_class_names,
		       binding.unresolved_academic_unit_names,
		       binding.major_class_diagnostics,
		       binding.notes,
		       EXISTS (
		           SELECT 1
		           FROM rule_special_plan_not_offered_confirmation
		                confirmation
		           WHERE confirmation.rule_set_id =
		                 binding.rule_set_id
		             AND confirmation.template_id =
		                 binding.template_id
		             AND confirmation.data_revision_id =
		                 binding.data_revision_id
		             AND confirmation.province = binding.province
		             AND confirmation.application_year =
		                 binding.application_year
		       ) AS special_plan_not_offered_confirmed,
		       source.source_section, source.source_text
		FROM rule_template template
		JOIN rule_template_plan_binding binding
		  ON binding.template_id = template.template_id
			 AND binding.rule_set_id = $2::uuid
			 AND binding.province = $1
		 AND binding.data_revision_id = (
		     SELECT current.revision_id
		     FROM admission_data_current_revision current
		     WHERE current.province = binding.province
		       AND current.application_year =
		           binding.application_year
		       AND current.category = binding.category
		       AND current.batch = binding.batch
		 )
		JOIN LATERAL (
		    SELECT candidate.source_section, candidate.source_text
		    FROM charter_rule_set_candidate member
		    JOIN rule_extraction_candidate candidate
		      ON candidate.candidate_id = member.candidate_id
			    WHERE member.rule_set_id = $2::uuid
		      AND candidate.rule_template_id = template.template_id
		    ORDER BY candidate.created_at, candidate.candidate_id
		    LIMIT 1
		) source ON TRUE
		WHERE EXISTS (
		    SELECT 1
		    FROM charter_rule_set_candidate member
		    JOIN rule_extraction_candidate candidate
		      ON candidate.candidate_id = member.candidate_id
			    WHERE member.rule_set_id = $2::uuid
		      AND candidate.rule_template_id = template.template_id
		)
		ORDER BY template.template_id, binding.category, binding.batch,
		         binding.status`,
		province,
		ruleSet.RuleSetID,
	)
	if err != nil {
		return CharterRuleSetProvinceDetail{}, err
	}
	defer rows.Close()
	detail := CharterRuleSetProvinceDetail{
		View:                    view,
		Rules:                   []CharterRuleSetRuleView{},
		NotApplicable:           []CharterRuleSetNonExecutableView{},
		UnsupportedSpecialPlans: []CharterRuleSetNonExecutableView{},
		Blocked:                 []CharterRuleSetNonExecutableView{},
	}
	for rows.Next() {
		var row charterRuleViewBindingRow
		if err := rows.Scan(
			&row.TemplateID,
			&row.UniversityID,
			&row.ApplicationYear,
			&row.SourceRevisionID,
			&row.SourceChunkID,
			&row.SourceSHA256,
			&row.RuleKey,
			&row.RuleType,
			&row.ScopeBasis,
			&row.MajorSelectors,
			&row.AcademicUnitNames,
			&row.SpecialPlanNames,
			&row.V1ScopeExclusions,
			&row.ApplicabilityMode,
			&row.ApplicableProvinces,
			&row.Expression,
			&row.RequiredProfileFields,
			&row.ReasonCode,
			&row.Category,
			&row.Batch,
			&row.QualityStatus,
			&row.BlockingReason,
			&row.MatchedOffers,
			&row.MissingMajorNames,
			&row.AmbiguousMajorNames,
			&row.UnresolvedMajorClasses,
			&row.UnresolvedAcademicUnits,
			&row.MajorClassDiagnostics,
			&row.Notes,
			&row.SpecialPlanNotOfferedConfirmed,
			&row.SourceSection,
			&row.SourceText,
		); err != nil {
			return CharterRuleSetProvinceDetail{}, err
		}
		v1ScopeExclusions, err :=
			decodeCharterRuleSetV1ScopeExclusions(
				row.V1ScopeExclusions,
			)
		if err != nil {
			return CharterRuleSetProvinceDetail{}, err
		}
		if row.QualityStatus != "CLEAN" &&
			row.QualityStatus != "HIGH_RISK" {
			notes := parseCharterBindingNotes(row.Notes)
			specialPlanMatchStatus :=
				notes.SpecialPlanMatchStatus
			notOfferedConfirmed :=
				row.SpecialPlanNotOfferedConfirmed ||
					notes.SpecialPlanNotOfferedConfirmed
			reason := charterRuleSetViewReason(
				row.QualityStatus,
				row.UnresolvedMajorClasses,
			)
			if len(row.UnresolvedAcademicUnits) > 0 {
				reason = fmt.Sprintf(
					"校内教学单位专业集合尚未确认：%s",
					strings.Join(
						row.UnresolvedAcademicUnits,
						"、",
					),
				)
			} else if len(row.AcademicUnitNames) > 0 &&
				row.QualityStatus == "NOT_APPLICABLE" {
				reason = fmt.Sprintf(
					"本省当前计划未投放“%s”的任何成员专业",
					strings.Join(row.AcademicUnitNames, "、"),
				)
			} else if len(row.AcademicUnitNames) > 0 &&
				row.QualityStatus == "UNSUPPORTED_SPECIAL_PLAN" {
				reason = "校内教学单位成员仅命中当前版本不支持的专项计划"
			}
			if len(row.SpecialPlanNames) > 0 {
				specialPlanLabel := strings.Join(
					row.SpecialPlanNames,
					"、",
				)
				switch {
				case notOfferedConfirmed:
					reason = fmt.Sprintf(
						"已确认本省当前招生计划未投放“%s”",
						specialPlanLabel,
					)
				case specialPlanMatchStatus == "NOT_FOUND":
					reason = fmt.Sprintf(
						"本省当前招生计划未匹配特殊计划“%s”",
						specialPlanLabel,
					)
				case specialPlanMatchStatus == "V1_UNSUPPORTED":
					reason = fmt.Sprintf(
						"“%s”仅命中当前版本不支持的专项计划",
						specialPlanLabel,
					)
				}
			}
			item := CharterRuleSetNonExecutableView{
				TemplateID:     row.TemplateID,
				RuleKey:        row.RuleKey,
				RuleType:       row.RuleType,
				ReasonCode:     row.ReasonCode,
				ExpressionJSON: string(row.Expression),
				ScopeBasis:     row.ScopeBasis,
				Category:       row.Category,
				Batch:          row.Batch,
				QualityStatus:  row.QualityStatus,
				Reason:         reason,
				MajorSelectors: append(
					[]string(nil),
					row.MajorSelectors...,
				),
				AcademicUnitNames: append(
					[]string(nil),
					row.AcademicUnitNames...,
				),
				UnresolvedAcademicUnitNames: append(
					[]string(nil),
					row.UnresolvedAcademicUnits...,
				),
				SpecialPlanNames: append(
					[]string(nil),
					row.SpecialPlanNames...,
				),
				V1ScopeExclusions: v1ScopeExclusions,
				ApplicabilityMode: row.ApplicabilityMode,
				ApplicableProvinces: append(
					[]string(nil),
					row.ApplicableProvinces...,
				),
				SpecialPlanMatchStatus: specialPlanMatchStatus,
				CanConfirmNotOffered: row.QualityStatus ==
					"UNSUPPORTED_SPECIAL_PLAN" &&
					specialPlanMatchStatus == "NOT_FOUND" &&
					len(row.SpecialPlanNames) > 0 &&
					!notOfferedConfirmed,
				NotOfferedConfirmed:    notOfferedConfirmed,
				MissingMajorNames:      row.MissingMajorNames,
				AmbiguousMajorNames:    row.AmbiguousMajorNames,
				UnresolvedMajorClasses: row.UnresolvedMajorClasses,
				MajorClassDiagnostics:  row.MajorClassDiagnostics,
				SourceSection:          row.SourceSection,
				SourceText:             row.SourceText,
			}
			if row.QualityStatus == "NOT_APPLICABLE" {
				detail.NotApplicable = append(detail.NotApplicable, item)
			} else if row.QualityStatus == "UNSUPPORTED_SPECIAL_PLAN" {
				detail.UnsupportedSpecialPlans = append(
					detail.UnsupportedSpecialPlans,
					item,
				)
			} else {
				detail.Blocked = append(detail.Blocked, item)
			}
			continue
		}
		binding := charterExecutableBinding{
			TemplateID:       row.TemplateID,
			UniversityID:     row.UniversityID,
			ApplicationYear:  row.ApplicationYear,
			SourceRevisionID: row.SourceRevisionID,
			SourceChunkID:    row.SourceChunkID,
			SourceSHA256:     row.SourceSHA256,
			RuleKey:          row.RuleKey,
			RuleType:         row.RuleType,
			Expression:       row.Expression,
			RequiredFields:   row.RequiredProfileFields,
			ReasonCode:       row.ReasonCode,
			Province:         province,
			Category:         row.Category,
			Batch:            row.Batch,
			MatchedOffers:    row.MatchedOffers,
		}
		expandedBindings, err := expandCharterRuleSetViewBindings(binding)
		if err != nil {
			return CharterRuleSetProvinceDetail{}, err
		}
		for _, expandedBinding := range expandedBindings {
			scope, err := executableRuleScope(expandedBinding)
			if err != nil {
				return CharterRuleSetProvinceDetail{}, err
			}
			var scopeValue struct {
				MajorCodes []string `json:"major_codes"`
			}
			if err := json.Unmarshal(scope, &scopeValue); err != nil {
				return CharterRuleSetProvinceDetail{}, err
			}
			offers, majorGroups, err := p.charterRuleSetViewOffers(
				ctx,
				expandedBinding,
				scopeValue.MajorCodes,
				row.MajorSelectors,
			)
			if err != nil {
				return CharterRuleSetProvinceDetail{}, err
			}
			evidenceID := "evidence_" + ruleReviewHash(
				expandedBinding.TemplateID + "\x00" + releaseID,
			)[:24]
			reviewStatus := "PREVIEW"
			if ruleSet.Status == "PUBLISHED" {
				reviewStatus = "PUBLISHED"
			}
			directOfferCount := 0
			for _, offer := range offers {
				if offer.MatchKind == "DIRECT" {
					directOfferCount++
				}
			}
			detail.Rules = append(detail.Rules, CharterRuleSetRuleView{
				RuleID: executableRuleID(
					ruleSet.RuleSetID,
					expandedBinding,
				),
				TemplateID:     row.TemplateID,
				RuleKey:        row.RuleKey,
				RuleType:       row.RuleType,
				Category:       row.Category,
				Batch:          row.Batch,
				QualityStatus:  row.QualityStatus,
				SourceSection:  row.SourceSection,
				SourceText:     row.SourceText,
				MajorSelectors: row.MajorSelectors,
				AcademicUnitNames: append(
					[]string(nil),
					row.AcademicUnitNames...,
				),
				SpecialPlanNames: append(
					[]string(nil),
					row.SpecialPlanNames...,
				),
				V1ScopeExclusions: v1ScopeExclusions,
				ApplicabilityMode: row.ApplicabilityMode,
				ApplicableProvinces: append(
					[]string(nil),
					row.ApplicableProvinces...,
				),
				MajorCodes:                scopeValue.MajorCodes,
				MatchedOffers:             offers,
				MajorGroups:               majorGroups,
				DirectOfferCount:          directOfferCount,
				ContainedOfferCount:       len(offers) - directOfferCount,
				MissingMajorNames:         row.MissingMajorNames,
				AmbiguousMajorNames:       row.AmbiguousMajorNames,
				UnresolvedMajorClassNames: row.UnresolvedMajorClasses,
				MajorClassDiagnostics:     row.MajorClassDiagnostics,
				ScopeJSON:                 string(scope),
				RequiredProfileFieldsJSON: string(row.RequiredProfileFields),
				ExpressionJSON:            string(row.Expression),
				ReasonCode:                row.ReasonCode,
				SourceChunkID:             row.SourceChunkID,
				SourceSHA256:              row.SourceSHA256,
				EvidenceID:                evidenceID,
				ReviewStatus:              reviewStatus,
			})
		}
	}
	if err := rows.Err(); err != nil {
		return CharterRuleSetProvinceDetail{}, err
	}
	rows.Close()
	notApplicableRows, err := p.pool.Query(ctx, `
		SELECT DISTINCT ON (template.template_id)
		       template.template_id, template.rule_key,
		       template.rule_type, template.source_scope_basis,
		       template.major_selectors,
		       template.academic_unit_names,
		       template.special_plan_names,
		       template.v1_scope_exclusions,
		       template.applicability_mode,
		       template.applicable_provinces,
		       template.excluded_provinces,
		       COALESCE(template.expression::text, '{}'),
		       COALESCE(template.reason_code, ''),
		       COALESCE(source.source_section, ''),
		       COALESCE(source.source_text, '')
		FROM charter_rule_set_candidate member
		JOIN rule_extraction_candidate candidate
		  ON candidate.candidate_id = member.candidate_id
		JOIN rule_template template
		  ON template.template_id = candidate.rule_template_id
		JOIN LATERAL (
		    SELECT source_candidate.source_section,
		           source_candidate.source_text
		    FROM charter_rule_set_candidate source_member
		    JOIN rule_extraction_candidate source_candidate
		      ON source_candidate.candidate_id =
		         source_member.candidate_id
		    WHERE source_member.rule_set_id = $2::uuid
		      AND source_candidate.rule_template_id =
		          template.template_id
		    ORDER BY source_candidate.created_at,
		             source_candidate.candidate_id
		    LIMIT 1
		) source ON TRUE
		WHERE member.rule_set_id = $2::uuid
		  AND NOT (
		      template.applicability_mode = 'ALL_PLAN_PROVINCES'
		      OR (
		          template.applicability_mode = 'LISTED_PROVINCES'
		          AND $1 = ANY(template.applicable_provinces)
		      )
		      OR (
		          template.applicability_mode = 'EXCLUDED_PROVINCES'
		          AND NOT ($1 = ANY(template.excluded_provinces))
		      )
		  )
		  AND NOT EXISTS (
		      SELECT 1
		      FROM rule_template_plan_binding binding
		      WHERE binding.rule_set_id = $2::uuid
		        AND binding.template_id = template.template_id
		        AND binding.province = $1
		        AND binding.data_revision_id = (
		            SELECT current.revision_id
		            FROM admission_data_current_revision current
		            WHERE current.province = binding.province
		              AND current.application_year =
		                  binding.application_year
		              AND current.category = binding.category
		              AND current.batch = binding.batch
		        )
		  )
		ORDER BY template.template_id`,
		province,
		ruleSet.RuleSetID,
	)
	if err != nil {
		return CharterRuleSetProvinceDetail{}, err
	}
	for notApplicableRows.Next() {
		var templateID, ruleKey, ruleType, scopeBasis,
			expressionJSON, reasonCode, sourceSection,
			sourceText string
		var majorSelectors, academicUnitNames, specialPlanNames []string
		var v1ScopeExclusionsRaw []byte
		var applicabilityMode string
		var applicableProvinces, excludedProvinces []string
		if err := notApplicableRows.Scan(
			&templateID,
			&ruleKey,
			&ruleType,
			&scopeBasis,
			&majorSelectors,
			&academicUnitNames,
			&specialPlanNames,
			&v1ScopeExclusionsRaw,
			&applicabilityMode,
			&applicableProvinces,
			&excludedProvinces,
			&expressionJSON,
			&reasonCode,
			&sourceSection,
			&sourceText,
		); err != nil {
			notApplicableRows.Close()
			return CharterRuleSetProvinceDetail{}, err
		}
		v1ScopeExclusions, err :=
			decodeCharterRuleSetV1ScopeExclusions(
				v1ScopeExclusionsRaw,
			)
		if err != nil {
			notApplicableRows.Close()
			return CharterRuleSetProvinceDetail{}, err
		}
		detail.NotApplicable = append(
			detail.NotApplicable,
			CharterRuleSetNonExecutableView{
				TemplateID:     templateID,
				RuleKey:        ruleKey,
				RuleType:       ruleType,
				ReasonCode:     reasonCode,
				ExpressionJSON: expressionJSON,
				ScopeBasis:     scopeBasis,
				QualityStatus:  "NOT_APPLICABLE",
				Reason: charterRuleApplicabilityReason(
					province,
					applicabilityMode,
					applicableProvinces,
					excludedProvinces,
					specialPlanNames,
				),
				MajorSelectors:      append([]string(nil), majorSelectors...),
				AcademicUnitNames:   append([]string(nil), academicUnitNames...),
				SpecialPlanNames:    append([]string(nil), specialPlanNames...),
				V1ScopeExclusions:   v1ScopeExclusions,
				ApplicabilityMode:   applicabilityMode,
				ApplicableProvinces: append([]string(nil), applicableProvinces...),
				MissingMajorNames:   []string{},
				AmbiguousMajorNames: []string{},
				SourceSection:       sourceSection,
				SourceText:          sourceText,
			},
		)
	}
	if err := notApplicableRows.Err(); err != nil {
		notApplicableRows.Close()
		return CharterRuleSetProvinceDetail{}, err
	}
	notApplicableRows.Close()
	sort.Slice(detail.Rules, func(i, j int) bool {
		if detail.Rules[i].Category != detail.Rules[j].Category {
			return detail.Rules[i].Category < detail.Rules[j].Category
		}
		if detail.Rules[i].Batch != detail.Rules[j].Batch {
			return detail.Rules[i].Batch < detail.Rules[j].Batch
		}
		return detail.Rules[i].RuleKey < detail.Rules[j].RuleKey
	})
	sort.Slice(detail.NotApplicable, func(i, j int) bool {
		if detail.NotApplicable[i].TemplateID !=
			detail.NotApplicable[j].TemplateID {
			return detail.NotApplicable[i].TemplateID <
				detail.NotApplicable[j].TemplateID
		}
		if detail.NotApplicable[i].Category !=
			detail.NotApplicable[j].Category {
			return detail.NotApplicable[i].Category <
				detail.NotApplicable[j].Category
		}
		return detail.NotApplicable[i].Batch <
			detail.NotApplicable[j].Batch
	})
	return detail, nil
}

func expandCharterRuleSetViewBindings(
	binding charterExecutableBinding,
) ([]charterExecutableBinding, error) {
	return expandCharterExecutableBindings(
		[]charterExecutableBinding{binding},
	)
}

func (p *PostgresAdmin) charterRuleSetViewOffers(
	ctx context.Context,
	binding charterExecutableBinding,
	majorCodes []string,
	majorSelectors []string,
) ([]CharterRuleSetViewOffer, []CharterRuleSetViewMajorGroup, error) {
	var offers []struct {
		MajorGroup string `json:"major_group"`
		MajorCode  string `json:"major_code"`
	}
	if err := json.Unmarshal(binding.MatchedOffers, &offers); err != nil {
		return nil, nil, err
	}
	nameRows, err := p.pool.Query(ctx, `
		SELECT plan.major_group, plan.major_code, plan.major_name
		FROM enrollment_plan plan
		WHERE plan.university_id = $1
		  AND plan.year = $2
		  AND plan.province = $3
		  AND plan.category = $4
		  AND plan.batch = $5
		  AND plan.major_code = ANY($6::text[])`,
		binding.UniversityID,
		binding.ApplicationYear,
		binding.Province,
		binding.Category,
		binding.Batch,
		majorCodes,
	)
	if err != nil {
		return nil, nil, err
	}
	defer nameRows.Close()
	names := map[string]string{}
	for nameRows.Next() {
		var group, code, name string
		if err := nameRows.Scan(&group, &code, &name); err != nil {
			return nil, nil, err
		}
		names[group+"\x00"+code] = name
		names["\x00"+code] = name
	}
	if err := nameRows.Err(); err != nil {
		return nil, nil, err
	}
	result := make([]CharterRuleSetViewOffer, 0, len(offers))
	seen := map[string]bool{}
	groupSet := map[string]bool{}
	for _, offer := range offers {
		key := offer.MajorGroup + "\x00" + offer.MajorCode
		if seen[key] {
			continue
		}
		seen[key] = true
		groupSet[offer.MajorGroup] = true
		result = append(result, CharterRuleSetViewOffer{
			MajorGroup:   offer.MajorGroup,
			MajorCode:    offer.MajorCode,
			MajorName:    names[offer.MajorGroup+"\x00"+offer.MajorCode],
			RuleSelected: true,
			MatchKind: charterRuleSetViewOfferMatchKind(
				names[offer.MajorGroup+"\x00"+offer.MajorCode],
				majorSelectors,
			),
		})
	}
	sort.Slice(result, func(i, j int) bool {
		if result[i].MajorGroup != result[j].MajorGroup {
			return result[i].MajorGroup < result[j].MajorGroup
		}
		return result[i].MajorCode < result[j].MajorCode
	})
	groups := make([]string, 0, len(groupSet))
	for group := range groupSet {
		if group != "" {
			groups = append(groups, group)
		}
	}
	sort.Strings(groups)
	groupRows, err := p.pool.Query(ctx, `
		SELECT plan.major_group, plan.major_code, plan.major_name
		FROM enrollment_plan plan
		WHERE plan.university_id = $1
		  AND plan.year = $2
		  AND plan.province = $3
		  AND plan.category = $4
		  AND plan.batch = $5
		  AND plan.major_group = ANY($6::text[])
		ORDER BY plan.major_group, plan.major_code`,
		binding.UniversityID,
		binding.ApplicationYear,
		binding.Province,
		binding.Category,
		binding.Batch,
		groups,
	)
	if err != nil {
		return nil, nil, err
	}
	defer groupRows.Close()
	byGroup := map[string][]CharterRuleSetViewOffer{}
	for groupRows.Next() {
		var group, code, name string
		if err := groupRows.Scan(&group, &code, &name); err != nil {
			return nil, nil, err
		}
		byGroup[group] = append(byGroup[group], CharterRuleSetViewOffer{
			MajorGroup:   group,
			MajorCode:    code,
			MajorName:    name,
			RuleSelected: slices.Contains(majorCodes, code),
			MatchKind:    charterRuleSetViewOfferMatchKind(name, majorSelectors),
		})
	}
	if err := groupRows.Err(); err != nil {
		return nil, nil, err
	}
	majorGroups := make([]CharterRuleSetViewMajorGroup, 0, len(groups))
	for _, group := range groups {
		majorGroups = append(majorGroups, CharterRuleSetViewMajorGroup{
			MajorGroup: group,
			Majors:     byGroup[group],
		})
	}
	return result, majorGroups, nil
}

func charterRuleSetViewOfferMatchKind(
	majorName string,
	majorSelectors []string,
) string {
	normalized := normalizedCharterRuleSetMajorName(majorName)
	for _, selector := range majorSelectors {
		if normalized == normalizedCharterRuleSetMajorName(selector) {
			return "DIRECT"
		}
	}
	return "CONTAINED"
}

func normalizedCharterRuleSetMajorName(value string) string {
	value = strings.TrimSpace(value)
	value = strings.ReplaceAll(value, " ", "")
	value = strings.ReplaceAll(value, "（", "(")
	value = strings.ReplaceAll(value, "）", ")")
	return value
}

type charterBindingNotes struct {
	SpecialPlanMatchStatus         string `json:"special_plan_match_status"`
	SpecialPlanNotOfferedConfirmed bool   `json:"special_plan_not_offered_confirmed"`
}

func parseCharterBindingNotes(raw []byte) charterBindingNotes {
	var notes charterBindingNotes
	if len(raw) > 0 {
		_ = json.Unmarshal(raw, &notes)
	}
	return notes
}

func charterRuleApplicabilityReason(
	province string,
	mode string,
	applicableProvinces []string,
	excludedProvinces []string,
	specialPlanNames []string,
) string {
	scope := "规则"
	if len(specialPlanNames) > 0 {
		scope = "“" + strings.Join(specialPlanNames, "、") + "”专业"
	}
	switch mode {
	case "LISTED_PROVINCES":
		provinces := make([]string, 0, len(applicableProvinces))
		for _, value := range applicableProvinces {
			provinces = append(
				provinces,
				charterProvinceDisplayName(value),
			)
		}
		return fmt.Sprintf(
			"%s规则仅适用于%s招生，本省不适用",
			scope,
			strings.Join(provinces, "、"),
		)
	case "EXCLUDED_PROVINCES":
		return fmt.Sprintf(
			"%s规则明确排除%s，本省不适用",
			scope,
			strings.Join(excludedProvinces, "、"),
		)
	default:
		return fmt.Sprintf("%s规则在%s不适用", scope, province)
	}
}

func charterProvinceDisplayName(province string) string {
	switch province {
	case "北京", "天津", "上海", "重庆":
		return province + "市"
	case "内蒙古", "广西", "西藏", "宁夏", "新疆":
		return province + "自治区"
	default:
		return province + "省"
	}
}

func charterRuleSetViewReason(
	quality string,
	unresolvedMajorClasses []string,
) string {
	switch quality {
	case "NOT_APPLICABLE":
		return "本省计划不招生"
	case "UNSUPPORTED_SPECIAL_PLAN":
		return "仅命中当前版本不支持的专项计划"
	case "EXCEPTION":
		return "省份投影存在异常"
	case "PENDING":
		if len(unresolvedMajorClasses) > 0 {
			return "专业类别尚未完成展开"
		}
		return "省份投影尚未完成"
	case "STALE":
		return "省份投影已失效"
	default:
		return "当前没有可执行规则"
	}
}

func (p *PostgresAdmin) ConfirmCharterRuleSetView(
	ctx context.Context,
	accountID string,
	input CharterRuleSetViewConfirmationInput,
) (CharterRuleSetViewConfirmation, error) {
	if err := p.RequireRole(ctx, accountID, "RULE_REVIEWER"); err != nil {
		return CharterRuleSetViewConfirmation{}, err
	}
	input.RuleSetID = strings.TrimSpace(input.RuleSetID)
	input.RulesSHA256 = strings.TrimSpace(input.RulesSHA256)
	input.ExecutionSnapshotSHA256 = strings.TrimSpace(
		input.ExecutionSnapshotSHA256,
	)
	input.IdempotencyKey = strings.TrimSpace(input.IdempotencyKey)
	input.SelectedProvinces = normalizedRuleSetProvinces(input.SelectedProvinces)
	if input.RuleSetID == "" || input.Revision <= 0 ||
		input.RulesSHA256 == "" ||
		input.ExecutionSnapshotSHA256 == "" ||
		input.IdempotencyKey == "" ||
		len(input.SelectedProvinces) == 0 {
		return CharterRuleSetViewConfirmation{}, ErrAdminConflict
	}
	ruleSet, err := p.loadCharterRuleSetByID(ctx, input.RuleSetID)
	if errors.Is(err, pgx.ErrNoRows) {
		return CharterRuleSetViewConfirmation{}, ErrAdminNotFound
	}
	if err != nil {
		return CharterRuleSetViewConfirmation{}, err
	}
	// Sampling and high-risk review can change the execution snapshot after
	// publishing. Allow a fresh confirmation against that final snapshot
	// until the province activation gate consumes it.
	if !charterRuleSetViewConfirmationStatusAllowed(ruleSet.Status) ||
		ruleSet.Revision != input.Revision ||
		ruleSet.RulesSHA256 != input.RulesSHA256 ||
		!slices.Equal(ruleSet.SelectedProvinces, input.SelectedProvinces) {
		return CharterRuleSetViewConfirmation{}, ErrAdminConflict
	}
	tx, err := beginRuleGovernanceTx(ctx, p)
	if err != nil {
		return CharterRuleSetViewConfirmation{}, err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	snapshot, err := loadCharterRuleSetExecutionSnapshot(
		ctx,
		tx,
		ruleSet,
	)
	if err != nil {
		return CharterRuleSetViewConfirmation{}, err
	}
	if snapshot.SnapshotSHA256 != input.ExecutionSnapshotSHA256 {
		return CharterRuleSetViewConfirmation{}, ErrAdminConflict
	}
	var snapshotID string
	if err := tx.QueryRow(ctx, `
		INSERT INTO charter_rule_execution_snapshot (
			rule_set_id, revision, rules_sha256, selected_provinces,
			snapshot_sha256, dependencies
		) VALUES (
			$1::uuid, $2, $3, $4, $5, $6::jsonb
		)
		ON CONFLICT (rule_set_id, snapshot_sha256) DO NOTHING
		RETURNING snapshot_id::text`,
		ruleSet.RuleSetID,
		ruleSet.Revision,
		ruleSet.RulesSHA256,
		ruleSet.SelectedProvinces,
		snapshot.SnapshotSHA256,
		string(snapshot.Dependencies),
	).Scan(&snapshotID); errors.Is(err, pgx.ErrNoRows) {
		err = tx.QueryRow(ctx, `
			SELECT snapshot_id::text
			FROM charter_rule_execution_snapshot
			WHERE rule_set_id = $1::uuid
			  AND snapshot_sha256 = $2`,
			ruleSet.RuleSetID,
			snapshot.SnapshotSHA256,
		).Scan(&snapshotID)
	}
	if err != nil {
		return CharterRuleSetViewConfirmation{}, err
	}
	var confirmation CharterRuleSetViewConfirmation
	err = tx.QueryRow(ctx, `
		INSERT INTO charter_rule_set_view_confirmation (
			confirmation_id, rule_set_id, revision, rules_sha256,
			selected_provinces, execution_snapshot_id,
			execution_snapshot_sha256, reviewed_by, idempotency_key
		) VALUES (
			$1::uuid, $2::uuid, $3, $4, $5, $6::uuid, $7,
			$8::uuid, $9
		)
		ON CONFLICT (idempotency_key) DO NOTHING
		RETURNING confirmation_id::text, rule_set_id::text,
		          revision, rules_sha256, selected_provinces,
		          execution_snapshot_id::text,
		          execution_snapshot_sha256,
		          reviewed_by::text, created_at`,
		uuid.NewString(),
		input.RuleSetID,
		input.Revision,
		input.RulesSHA256,
		input.SelectedProvinces,
		snapshotID,
		snapshot.SnapshotSHA256,
		accountID,
		input.IdempotencyKey,
	).Scan(
		&confirmation.ConfirmationID,
		&confirmation.RuleSetID,
		&confirmation.Revision,
		&confirmation.RulesSHA256,
		&confirmation.SelectedProvinces,
		&confirmation.ExecutionSnapshotID,
		&confirmation.ExecutionSnapshotSHA256,
		&confirmation.ReviewedBy,
		&confirmation.ConfirmedAt,
	)
	if errors.Is(err, pgx.ErrNoRows) {
		err = tx.QueryRow(ctx, `
			SELECT confirmation_id::text, rule_set_id::text,
			       revision, rules_sha256, selected_provinces,
			       execution_snapshot_id::text,
			       execution_snapshot_sha256,
			       reviewed_by::text, created_at
			FROM charter_rule_set_view_confirmation
			WHERE idempotency_key = $1`,
			input.IdempotencyKey,
		).Scan(
			&confirmation.ConfirmationID,
			&confirmation.RuleSetID,
			&confirmation.Revision,
			&confirmation.RulesSHA256,
			&confirmation.SelectedProvinces,
			&confirmation.ExecutionSnapshotID,
			&confirmation.ExecutionSnapshotSHA256,
			&confirmation.ReviewedBy,
			&confirmation.ConfirmedAt,
		)
	}
	if err != nil {
		return CharterRuleSetViewConfirmation{}, err
	}
	if confirmation.RuleSetID != input.RuleSetID ||
		confirmation.Revision != input.Revision ||
		confirmation.RulesSHA256 != input.RulesSHA256 ||
		confirmation.ExecutionSnapshotSHA256 !=
			input.ExecutionSnapshotSHA256 ||
		!slices.Equal(
			normalizedRuleSetProvinces(confirmation.SelectedProvinces),
			input.SelectedProvinces,
		) {
		return CharterRuleSetViewConfirmation{}, ErrAdminConflict
	}
	if err := tx.Commit(ctx); err != nil {
		return CharterRuleSetViewConfirmation{}, err
	}
	return confirmation, nil
}

func charterRuleSetViewConfirmationStatusAllowed(status string) bool {
	return status == "REVIEW_READY" || status == "PUBLISHED"
}

func (p *PostgresAdmin) latestCharterRuleSetViewConfirmation(
	ctx context.Context,
	ruleSet CharterRuleSet,
) (*CharterRuleSetViewConfirmation, error) {
	snapshot, err := p.charterRuleSetExecutionSnapshot(ctx, ruleSet)
	if err != nil {
		return nil, err
	}
	var confirmation CharterRuleSetViewConfirmation
	err = p.pool.QueryRow(ctx, `
		SELECT confirmation_id::text, rule_set_id::text,
		       revision, rules_sha256, selected_provinces,
		       execution_snapshot_id::text,
		       execution_snapshot_sha256,
		       reviewed_by::text, created_at
		FROM charter_rule_set_view_confirmation
		WHERE rule_set_id = $1::uuid
		  AND revision = $2
		  AND rules_sha256 = $3
		  AND selected_provinces = $4
		  AND execution_snapshot_sha256 = $5
		ORDER BY created_at DESC
		LIMIT 1`,
		ruleSet.RuleSetID,
		ruleSet.Revision,
		ruleSet.RulesSHA256,
		ruleSet.SelectedProvinces,
		snapshot.SnapshotSHA256,
	).Scan(
		&confirmation.ConfirmationID,
		&confirmation.RuleSetID,
		&confirmation.Revision,
		&confirmation.RulesSHA256,
		&confirmation.SelectedProvinces,
		&confirmation.ExecutionSnapshotID,
		&confirmation.ExecutionSnapshotSHA256,
		&confirmation.ReviewedBy,
		&confirmation.ConfirmedAt,
	)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	return &confirmation, nil
}

func (p *PostgresAdmin) ConfirmCharterSpecialPlanNotOffered(
	ctx context.Context,
	accountID string,
	input CharterSpecialPlanNotOfferedConfirmationInput,
) (CharterSpecialPlanNotOfferedConfirmationResult, error) {
	if err := p.RequireRole(ctx, accountID, "RULE_REVIEWER"); err != nil {
		return CharterSpecialPlanNotOfferedConfirmationResult{}, err
	}
	input.RuleSetID = strings.TrimSpace(input.RuleSetID)
	input.TemplateID = strings.TrimSpace(input.TemplateID)
	input.Province = strings.TrimSpace(input.Province)
	input.Rationale = strings.TrimSpace(input.Rationale)
	input.IdempotencyKey = strings.TrimSpace(input.IdempotencyKey)
	if input.RuleSetID == "" || input.TemplateID == "" ||
		input.ApplicationYear <= 0 || input.Rationale == "" ||
		input.IdempotencyKey == "" ||
		!isMainlandCharterProvince(input.Province) {
		return CharterSpecialPlanNotOfferedConfirmationResult{},
			ErrAdminConflict
	}
	tx, err := p.pool.Begin(ctx)
	if err != nil {
		return CharterSpecialPlanNotOfferedConfirmationResult{}, err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	var ruleSetStatus string
	var selectedProvinces []string
	if err := tx.QueryRow(ctx, `
		SELECT status, selected_provinces
		FROM charter_rule_set
		WHERE rule_set_id = $1::uuid
		FOR UPDATE`,
		input.RuleSetID,
	).Scan(&ruleSetStatus, &selectedProvinces); err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return CharterSpecialPlanNotOfferedConfirmationResult{},
				ErrAdminNotFound
		}
		return CharterSpecialPlanNotOfferedConfirmationResult{}, err
	}
	if (ruleSetStatus != "REVIEW_READY" &&
		ruleSetStatus != "PUBLISHED") ||
		!slices.Contains(selectedProvinces, input.Province) {
		return CharterSpecialPlanNotOfferedConfirmationResult{},
			ErrAdminConflict
	}
	existing, err := loadCharterSpecialPlanConfirmations(
		ctx,
		tx,
		input.RuleSetID,
		input.IdempotencyKey,
	)
	if err != nil {
		return CharterSpecialPlanNotOfferedConfirmationResult{}, err
	}
	if len(existing) > 0 {
		for _, item := range existing {
			if item.TemplateID != input.TemplateID ||
				item.Province != input.Province ||
				item.ApplicationYear != input.ApplicationYear {
				return CharterSpecialPlanNotOfferedConfirmationResult{},
					ErrAdminConflict
			}
		}
		if err := tx.Commit(ctx); err != nil {
			return CharterSpecialPlanNotOfferedConfirmationResult{}, err
		}
		return CharterSpecialPlanNotOfferedConfirmationResult{
			Confirmations: existing,
		}, nil
	}
	rows, err := tx.Query(ctx, `
		SELECT DISTINCT binding.data_revision_id,
		       template.special_plan_names
		FROM rule_template_plan_binding binding
		JOIN rule_template template
		  ON template.template_id = binding.template_id
		WHERE binding.rule_set_id = $1::uuid
		  AND binding.template_id = $2
		  AND binding.province = $3
		  AND binding.application_year = $4
		  AND binding.data_revision_id = (
		      SELECT current.revision_id
		      FROM admission_data_current_revision current
		      WHERE current.province = binding.province
		        AND current.application_year =
		            binding.application_year
		        AND current.category = binding.category
		        AND current.batch = binding.batch
		  )
		  AND binding.quality_status = 'UNSUPPORTED_SPECIAL_PLAN'
		  AND binding.blocking_reason = 'UNSUPPORTED_SPECIAL_PLAN'
		  AND binding.notes->>'special_plan_match_status' = 'NOT_FOUND'
		  AND cardinality(template.special_plan_names) > 0
		ORDER BY binding.data_revision_id`,
		input.RuleSetID,
		input.TemplateID,
		input.Province,
		input.ApplicationYear,
	)
	if err != nil {
		return CharterSpecialPlanNotOfferedConfirmationResult{}, err
	}
	var revisionIDs []string
	var specialPlanNames []string
	for rows.Next() {
		var revisionID string
		var names []string
		if err := rows.Scan(&revisionID, &names); err != nil {
			rows.Close()
			return CharterSpecialPlanNotOfferedConfirmationResult{}, err
		}
		if len(specialPlanNames) == 0 {
			specialPlanNames = append([]string(nil), names...)
		}
		revisionIDs = append(revisionIDs, revisionID)
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		return CharterSpecialPlanNotOfferedConfirmationResult{}, err
	}
	rows.Close()
	if len(revisionIDs) == 0 || len(specialPlanNames) == 0 {
		return CharterSpecialPlanNotOfferedConfirmationResult{},
			ErrAdminConflict
	}
	for _, revisionID := range revisionIDs {
		seed := strings.Join(
			[]string{
				input.RuleSetID,
				input.TemplateID,
				input.Province,
				fmt.Sprintf("%d", input.ApplicationYear),
				revisionID,
			},
			"\x00",
		)
		sum := sha256.Sum256([]byte(seed))
		confirmationID := "spn_" + hex.EncodeToString(sum[:])[:24]
		if _, err := tx.Exec(ctx, `
			INSERT INTO rule_special_plan_not_offered_confirmation (
				confirmation_id, rule_set_id, template_id,
				data_revision_id, province, application_year,
				special_plan_names, rationale, confirmed_by,
				idempotency_key
			) VALUES (
				$1, $2::uuid, $3, $4, $5, $6, $7, $8, $9, $10
			)
			ON CONFLICT (
				rule_set_id, template_id, data_revision_id,
				province, application_year
			) DO NOTHING`,
			confirmationID,
			input.RuleSetID,
			input.TemplateID,
			revisionID,
			input.Province,
			input.ApplicationYear,
			specialPlanNames,
			input.Rationale,
			accountID,
			input.IdempotencyKey,
		); err != nil {
			return CharterSpecialPlanNotOfferedConfirmationResult{}, err
		}
	}
	if _, err := tx.Exec(ctx, `
		UPDATE rule_template_plan_binding
		SET quality_status = 'NOT_APPLICABLE',
		    sample_status = 'NOT_REQUIRED',
		    blocking_reason = '',
		    notes = notes || jsonb_build_object(
		        'special_plan_match_status', 'NOT_FOUND',
		        'special_plan_not_offered_confirmed', TRUE,
		        'missing_reason',
		        '审核员已确认本省当前招生计划未投放该特殊计划'
		    ),
		    projected_at = clock_timestamp()
		WHERE rule_set_id = $1::uuid
		  AND template_id = $2
		  AND province = $3
		  AND application_year = $4
		  AND data_revision_id = ANY($5::text[])
		  AND quality_status = 'UNSUPPORTED_SPECIAL_PLAN'`,
		input.RuleSetID,
		input.TemplateID,
		input.Province,
		input.ApplicationYear,
		revisionIDs,
	); err != nil {
		return CharterSpecialPlanNotOfferedConfirmationResult{}, err
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO charter_rule_projection_job (rule_set_id)
		VALUES ($1::uuid)
		ON CONFLICT (rule_set_id) DO UPDATE SET
		    status = 'QUEUED',
		    attempt_count = 0,
		    result_json = '{}'::jsonb,
		    error_message = '',
		    started_at = NULL,
		    completed_at = NULL,
		    deadline_at = NULL,
		    lease_owner = '',
		    lease_expires_at = NULL,
		    heartbeat_at = NULL,
		    lease_epoch =
		        charter_rule_projection_job.lease_epoch + 1
		WHERE charter_rule_projection_job.status IN (
		    'SUCCEEDED',
		    'FAILED'
		)`,
		input.RuleSetID,
	); err != nil {
		return CharterSpecialPlanNotOfferedConfirmationResult{}, err
	}
	confirmations, err := loadCharterSpecialPlanConfirmations(
		ctx,
		tx,
		input.RuleSetID,
		input.IdempotencyKey,
	)
	if err != nil {
		return CharterSpecialPlanNotOfferedConfirmationResult{}, err
	}
	if err := tx.Commit(ctx); err != nil {
		return CharterSpecialPlanNotOfferedConfirmationResult{}, err
	}
	return CharterSpecialPlanNotOfferedConfirmationResult{
		Confirmations: confirmations,
	}, nil
}

func loadCharterSpecialPlanConfirmations(
	ctx context.Context,
	querier charterSnapshotQuerier,
	ruleSetID string,
	idempotencyKey string,
) ([]CharterSpecialPlanNotOfferedConfirmation, error) {
	rows, err := querier.Query(ctx, `
		SELECT confirmation_id, rule_set_id::text, template_id,
		       data_revision_id, province, application_year,
		       special_plan_names, confirmed_by, confirmed_at
		FROM rule_special_plan_not_offered_confirmation
		WHERE rule_set_id = $1::uuid
		  AND idempotency_key = $2
		ORDER BY confirmation_id`,
		ruleSetID,
		idempotencyKey,
	)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	result := []CharterSpecialPlanNotOfferedConfirmation{}
	for rows.Next() {
		var item CharterSpecialPlanNotOfferedConfirmation
		if err := rows.Scan(
			&item.ConfirmationID,
			&item.RuleSetID,
			&item.TemplateID,
			&item.DataRevisionID,
			&item.Province,
			&item.ApplicationYear,
			&item.SpecialPlanNames,
			&item.ConfirmedBy,
			&item.ConfirmedAt,
		); err != nil {
			return nil, err
		}
		result = append(result, item)
	}
	return result, rows.Err()
}

func isMainlandCharterProvince(province string) bool {
	for _, candidate := range charterProvinceNames {
		if candidate == "香港" {
			break
		}
		if candidate == province {
			return true
		}
	}
	return false
}
