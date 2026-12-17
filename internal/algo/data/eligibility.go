package data

import (
	"context"
	"encoding/json"
	"errors"
	"slices"
	"strings"

	"github.com/jackc/pgx/v5"

	"github.com/choucisan/ai-gaokao-counselor/internal/algo/biz"
	"github.com/choucisan/ai-gaokao-counselor/internal/algo/data/dbgen"
)

type eligibilityRepo struct {
	d *Data
}

type eligibilityQuerier interface {
	Query(context.Context, string, ...any) (pgx.Rows, error)
}

func NewEligibilityRepo(d *Data) biz.EligibilityRepo {
	return &eligibilityRepo{d: d}
}

func (r *eligibilityRepo) LoadEligibilityRuleSet(
	ctx context.Context,
	releaseID string,
	scope biz.EligibilityScope,
) (biz.EligibilityRuleSet, error) {
	status, err := r.d.queries.GetEligibilityRelease(ctx, releaseID)
	if errors.Is(err, pgx.ErrNoRows) {
		return biz.EligibilityRuleSet{}, nil
	}
	if err != nil {
		return biz.EligibilityRuleSet{}, err
	}
	if status != "PUBLISHED" {
		return biz.EligibilityRuleSet{ReleaseStatus: status}, nil
	}
	scopeSupported, err := r.d.queries.EligibilityReleaseSupportsScope(
		ctx,
		dbgen.EligibilityReleaseSupportsScopeParams{
			ReleaseID:       releaseID,
			Province:        scope.Province,
			ApplicationYear: int32(scope.ApplicationYear),
			Category:        scope.Category,
			Batch:           scope.Batch,
		},
	)
	if err != nil {
		return biz.EligibilityRuleSet{}, err
	}
	var activationStatus string
	var manifestSHA256 string
	var manifestRuleSetIDs []string
	var manifestRuleVersionKeys []string
	var manifestSnapshotSHAs []string
	var dataRevisionSetID string
	err = r.d.pool.QueryRow(ctx, `
		SELECT
		    COALESCE((
		        SELECT status
		        FROM rule_province_activation
		        WHERE release_id = $1
		          AND province = $2
		          AND application_year = $3
		    ), ''),
		    COALESCE((
		        SELECT manifest_sha256::text
		        FROM rule_province_activation
		        WHERE release_id = $1
		          AND province = $2
		          AND application_year = $3
		    ), ''),
		    COALESCE((
		        SELECT rule_set_ids
		        FROM rule_province_activation
		        WHERE release_id = $1
		          AND province = $2
		          AND application_year = $3
		    ), ARRAY[]::text[]),
		    COALESCE((
		        SELECT rule_version_keys
		        FROM rule_province_activation
		        WHERE release_id = $1
		          AND province = $2
		          AND application_year = $3
		    ), ARRAY[]::text[]),
		    COALESCE((
		        SELECT execution_snapshot_sha256s
		        FROM rule_province_activation
		        WHERE release_id = $1
		          AND province = $2
		          AND application_year = $3
		    ), ARRAY[]::text[]),
		    COALESCE((
		        SELECT data_revision_set_id
		        FROM rule_province_activation
		        WHERE release_id = $1
		          AND province = $2
		          AND application_year = $3
		    ), '')`,
		releaseID,
		scope.Province,
		scope.ApplicationYear,
	).Scan(
		&activationStatus,
		&manifestSHA256,
		&manifestRuleSetIDs,
		&manifestRuleVersionKeys,
		&manifestSnapshotSHAs,
		&dataRevisionSetID,
	)
	if err != nil {
		return biz.EligibilityRuleSet{}, err
	}
	if activationStatus != "ACTIVE" ||
		manifestSHA256 == "" ||
		manifestSHA256 == strings.Repeat("0", 64) ||
		len(manifestRuleSetIDs) == 0 ||
		len(manifestSnapshotSHAs) == 0 {
		return biz.EligibilityRuleSet{
			ReleaseStatus:             status,
			ReleaseScopeSupported:     scopeSupported,
			ProvinceActivationChecked: true,
			ProvinceActivated:         false,
		}, nil
	}
	var currentDataRevisionSetID string
	if err := r.d.pool.QueryRow(ctx, `
		SELECT admission_data_province_revision_set_id($1, $2)`,
		scope.Province,
		scope.ApplicationYear,
	).Scan(&currentDataRevisionSetID); err != nil {
		return biz.EligibilityRuleSet{}, err
	}
	if dataRevisionSetID == "" ||
		dataRevisionSetID != currentDataRevisionSetID {
		return biz.EligibilityRuleSet{
			ReleaseStatus:             status,
			ReleaseScopeSupported:     scopeSupported,
			ProvinceActivationChecked: true,
			ProvinceActivated:         false,
		}, nil
	}
	currentRuleSetIDs, err := currentReleaseProvinceRuleSetIDs(
		ctx,
		r.d.pool,
		releaseID,
		scope.Province,
		scope.ApplicationYear,
	)
	if err != nil {
		return biz.EligibilityRuleSet{}, err
	}
	currentRuleVersionKeys, err := currentReleaseProvinceRuleVersionKeys(
		ctx,
		r.d.pool,
		releaseID,
		scope.Province,
		scope.ApplicationYear,
	)
	if err != nil {
		return biz.EligibilityRuleSet{}, err
	}
	slices.Sort(manifestRuleSetIDs)
	slices.Sort(manifestRuleVersionKeys)
	if !activationManifestIdentityMatches(
		manifestRuleSetIDs,
		manifestRuleVersionKeys,
		currentRuleSetIDs,
		currentRuleVersionKeys,
	) {
		return biz.EligibilityRuleSet{
			ReleaseStatus:             status,
			ReleaseScopeSupported:     scopeSupported,
			ProvinceActivationChecked: true,
			ProvinceActivated:         false,
		}, nil
	}

	ruleRows, err := r.d.queries.ListPublishedEligibilityRules(ctx, releaseID)
	if err != nil {
		return biz.EligibilityRuleSet{}, err
	}
	rules := make([]biz.RuleVersion, 0, len(ruleRows))
	for _, row := range ruleRows {
		validationReason := ""
		var scope biz.RuleScope
		if err := json.Unmarshal(row.Scope, &scope); err != nil {
			return biz.EligibilityRuleSet{}, err
		}
		var required []string
		if err := json.Unmarshal(row.RequiredProfileFields, &required); err != nil {
			validationReason = biz.ReasonRuleExpression
		}
		var expression biz.RuleExpression
		if err := json.Unmarshal(row.Expression, &expression); err != nil {
			validationReason = biz.ReasonRuleExpression
		}
		var evidence []biz.EvidenceRef
		if err := json.Unmarshal(row.SourceEvidence, &evidence); err != nil {
			return biz.EligibilityRuleSet{}, err
		}
		rules = append(rules, biz.RuleVersion{
			RuleID:                row.RuleID,
			Version:               int(row.Version),
			RuleKey:               row.RuleKey,
			RuleType:              row.RuleType,
			Scope:                 scope,
			RequiredProfileFields: required,
			When:                  expression,
			OutcomeWhenTrue:       row.OutcomeWhenTrue,
			ReasonCode:            row.ReasonCode,
			ReviewState:           row.ReviewStatus,
			ExpressionVersion:     int(row.ExpressionVersion),
			ValidationReason:      validationReason,
			SourceEvidence:        evidence,
		})
	}

	coverageRows, err := r.d.queries.ListEligibilityCoverage(ctx, releaseID)
	if err != nil {
		return biz.EligibilityRuleSet{}, err
	}
	coverage := make([]biz.RuleCoverage, 0, len(coverageRows))
	for _, row := range coverageRows {
		var scope biz.RuleScope
		if err := json.Unmarshal(row.Scope, &scope); err != nil {
			return biz.EligibilityRuleSet{}, err
		}
		var sources []string
		if err := json.Unmarshal(row.CoveredDataSources, &sources); err != nil {
			return biz.EligibilityRuleSet{}, err
		}
		coverage = append(coverage, biz.RuleCoverage{
			RuleType:           row.RuleType,
			Scope:              scope,
			Status:             row.Status,
			CoveredDataSources: sources,
			Notes:              row.Notes,
		})
	}
	fieldRows, err := r.d.queries.ListEligibilityProfileFields(ctx, releaseID)
	if err != nil {
		return biz.EligibilityRuleSet{}, err
	}
	profileFields := make([]biz.ProfileFieldDefinition, 0, len(fieldRows))
	for _, row := range fieldRows {
		profileFields = append(profileFields, biz.ProfileFieldDefinition{
			FieldKey:      row.FieldKey,
			ValueType:     row.ValueType,
			AllowedValues: append([]string(nil), row.AllowedValues...),
		})
	}
	revokedRows, err := r.d.queries.ListRevokedEligibilityRules(ctx, releaseID)
	if err != nil {
		return biz.EligibilityRuleSet{}, err
	}
	revokedRules := make([]biz.RevokedRuleVersion, 0, len(revokedRows))
	for _, row := range revokedRows {
		var scope biz.RuleScope
		if err := json.Unmarshal(row.Scope, &scope); err != nil {
			return biz.EligibilityRuleSet{}, err
		}
		if hasPublishedReplacement(row.RuleKey, scope, rules) {
			continue
		}
		revokedRules = append(revokedRules, biz.RevokedRuleVersion{
			RuleKey:  row.RuleKey,
			RuleType: row.RuleType,
			Scope:    scope,
		})
	}
	exclusionRows, err := r.d.pool.Query(ctx, `
		SELECT exclusion_id::text, university_id, province,
		       application_year, category, batch, major_group,
		       major_code, major_name, reason_code
		FROM rule_manual_exclusion
		WHERE rule_set_id::text = ANY($1::text[])
		  AND data_revision_id = (
		      SELECT current.revision_id
		      FROM admission_data_current_revision current
		      WHERE current.province = rule_manual_exclusion.province
		        AND current.application_year =
		            rule_manual_exclusion.application_year
		        AND current.category =
		            rule_manual_exclusion.category
		        AND current.batch =
		            rule_manual_exclusion.batch
		  )
		  AND province = $2
		  AND application_year = $3
		  AND category = $4
		  AND batch = $5
		ORDER BY province, category, batch, major_group, major_code`,
		manifestRuleSetIDs,
		scope.Province,
		scope.ApplicationYear,
		scope.Category,
		scope.Batch,
	)
	if err != nil {
		return biz.EligibilityRuleSet{}, err
	}
	manualExclusions := []biz.ManualExclusion{}
	for exclusionRows.Next() {
		var item biz.ManualExclusion
		if err := exclusionRows.Scan(
			&item.ExclusionID,
			&item.UniversityID,
			&item.Province,
			&item.ApplicationYear,
			&item.Category,
			&item.Batch,
			&item.MajorGroup,
			&item.MajorCode,
			&item.MajorName,
			&item.ReasonCode,
		); err != nil {
			exclusionRows.Close()
			return biz.EligibilityRuleSet{}, err
		}
		manualExclusions = append(manualExclusions, item)
	}
	if err := exclusionRows.Err(); err != nil {
		exclusionRows.Close()
		return biz.EligibilityRuleSet{}, err
	}
	exclusionRows.Close()
	return biz.EligibilityRuleSet{
		ReleaseStatus:             status,
		Rules:                     rules,
		Coverage:                  coverage,
		ManualExclusions:          manualExclusions,
		ProfileFields:             profileFields,
		RevokedRules:              revokedRules,
		ReleaseScopeSupported:     scopeSupported,
		ProvinceActivationChecked: true,
		ProvinceActivated:         true,
	}, nil
}

func activationManifestIdentityMatches(
	manifestRuleSetIDs []string,
	manifestRuleVersionKeys []string,
	currentRuleSetIDs []string,
	currentRuleVersionKeys []string,
) bool {
	return slices.Equal(currentRuleSetIDs, manifestRuleSetIDs) &&
		slices.Equal(currentRuleVersionKeys, manifestRuleVersionKeys)
}

func currentReleaseProvinceRuleSetIDs(
	ctx context.Context,
	q eligibilityQuerier,
	releaseID string,
	province string,
	applicationYear int,
) ([]string, error) {
	rows, err := q.Query(ctx, `
		SELECT DISTINCT ruleset.rule_set_id::text
		FROM release_charter_rule_set link
		JOIN charter_rule_set ruleset
		  ON ruleset.rule_set_id = link.rule_set_id
		JOIN charter_rule_set_candidate member
		  ON member.rule_set_id = ruleset.rule_set_id
		JOIN rule_extraction_candidate candidate
		  ON candidate.candidate_id = member.candidate_id
		JOIN rule_template template
		  ON template.template_id = candidate.rule_template_id
		WHERE link.release_id = $1
		  AND ruleset.status = 'PUBLISHED'
		  AND $2 = ANY(ruleset.selected_provinces)
		  AND template.application_year = $3
		ORDER BY ruleset.rule_set_id::text`,
		releaseID,
		province,
		applicationYear,
	)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	result := []string{}
	for rows.Next() {
		var value string
		if err := rows.Scan(&value); err != nil {
			return nil, err
		}
		result = append(result, value)
	}
	return result, rows.Err()
}

func currentReleaseProvinceRuleVersionKeys(
	ctx context.Context,
	q eligibilityQuerier,
	releaseID string,
	province string,
	applicationYear int,
) ([]string, error) {
	rows, err := q.Query(ctx, `
		SELECT rule_id || '@' || version::text
		FROM rule_version
		WHERE release_id = $1
		  AND review_status = 'PUBLISHED'
		  AND scope->>'province' = $2
		  AND (scope->>'application_year')::int = $3
		ORDER BY rule_id, version`,
		releaseID,
		province,
		applicationYear,
	)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	result := []string{}
	for rows.Next() {
		var value string
		if err := rows.Scan(&value); err != nil {
			return nil, err
		}
		result = append(result, value)
	}
	return result, rows.Err()
}

func hasPublishedReplacement(ruleKey string, scope biz.RuleScope, rules []biz.RuleVersion) bool {
	for _, rule := range rules {
		if rule.RuleKey == ruleKey &&
			rule.ReviewState == biz.ReviewStatePublished &&
			rule.Scope.Covers(scope) {
			return true
		}
	}
	return false
}
