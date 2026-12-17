package gateway

import (
	"context"
	"encoding/json"
	"errors"
	"time"

	"github.com/jackc/pgx/v5"
)

type charterCarriedRule struct {
	RuleID            string
	RuleKey           string
	RuleType          string
	Scope             []byte
	RequiredFields    []byte
	Expression        []byte
	OutcomeWhenTrue   string
	ReasonCode        string
	ValidFrom         time.Time
	ValidTo           *time.Time
	SourceEvidence    []byte
	CreatedBy         string
	ExpressionVersion int
	ReviewedBy        string
	ReviewedAt        time.Time
	PublishedBy       string
	PublishedAt       time.Time
	NewVersion        int
}

// ensureCharterRuntimeReleaseSnapshot ensures that publishing a rule set never
// promotes a charter-only release over the active enrollment-plan snapshot.
// The staged release is still mutable, so missing runtime data and previously
// published rules are copied into it before the same transaction publishes it.
func ensureCharterRuntimeReleaseSnapshot(
	ctx context.Context,
	tx pgx.Tx,
	targetReleaseID string,
	selectedProvinces []string,
	applicationYear int,
	actor string,
) error {
	baseReleaseID, needsCopy, err := resolveCharterPlanSnapshotRelease(
		ctx,
		tx,
		targetReleaseID,
		selectedProvinces,
		applicationYear,
	)
	if err != nil {
		return err
	}
	if !needsCopy {
		return ensureCharterRuntimeReleaseScopesFromPlans(
			ctx,
			tx,
			targetReleaseID,
			normalizedRuleSetProvinces(selectedProvinces),
			applicationYear,
		)
	}
	selectedProvinces = normalizedRuleSetProvinces(selectedProvinces)

	if err := copyCharterRuntimeData(
		ctx,
		tx,
		baseReleaseID,
		targetReleaseID,
		selectedProvinces,
		applicationYear,
	); err != nil {
		return err
	}
	if err := copyCharterRuntimeReleaseScopes(
		ctx,
		tx,
		baseReleaseID,
		targetReleaseID,
		selectedProvinces,
		applicationYear,
	); err != nil {
		return err
	}
	if err := carryPublishedCharterRules(
		ctx,
		tx,
		baseReleaseID,
		targetReleaseID,
		selectedProvinces,
		applicationYear,
		actor,
	); err != nil {
		return err
	}

	var copiedPlans int
	if err := tx.QueryRow(ctx, `
		SELECT COUNT(DISTINCT province)
		FROM enrollment_plan
		WHERE release_id = $1
		  AND year = $2
		  AND province = ANY($3::text[])`,
		targetReleaseID,
		applicationYear,
		selectedProvinces,
	).Scan(&copiedPlans); err != nil {
		return err
	}
	if copiedPlans != len(selectedProvinces) {
		return ErrAdminConflict
	}
	var scoped int
	if err := tx.QueryRow(ctx, `
		SELECT COUNT(*)
		FROM release_scope
		WHERE release_id = $1
		  AND province = ANY($2::text[])
		  AND application_year = $3
		  AND category IN ('物理类', '历史类')
		  AND batch = '本科批'`,
		targetReleaseID,
		selectedProvinces,
		applicationYear,
	).Scan(&scoped); err != nil {
		return err
	}
	if scoped == 0 {
		return ErrAdminConflict
	}
	return nil
}

func resolveCharterPlanSnapshotRelease(
	ctx context.Context,
	q charterReadinessQuerier,
	targetReleaseID string,
	selectedProvinces []string,
	applicationYear int,
) (string, bool, error) {
	selectedProvinces = normalizedRuleSetProvinces(selectedProvinces)
	if targetReleaseID == "" ||
		len(selectedProvinces) == 0 ||
		applicationYear <= 0 {
		return "", false, ErrAdminConflict
	}
	var plannedProvinces int
	if err := q.QueryRow(ctx, `
		SELECT COUNT(DISTINCT province)
		FROM enrollment_plan
		WHERE release_id = $1
		  AND year = $2
		  AND province = ANY($3::text[])`,
		targetReleaseID,
		applicationYear,
		selectedProvinces,
	).Scan(&plannedProvinces); err != nil {
		return "", false, err
	}
	if plannedProvinces == len(selectedProvinces) {
		return targetReleaseID, false, nil
	}
	if plannedProvinces != 0 {
		return "", false, ErrAdminConflict
	}

	var baseReleaseID string
	if err := q.QueryRow(ctx, `
		SELECT candidate.release_id
		FROM release candidate
		WHERE candidate.release_id <> $1
		  AND candidate.status = 'PUBLISHED'
		  AND candidate.revoked_at IS NULL
		  AND (
		      SELECT COUNT(DISTINCT plan.province)
		      FROM enrollment_plan plan
		      WHERE plan.release_id = candidate.release_id
		        AND plan.year = $2
		        AND plan.province = ANY($3::text[])
		  ) = $4
		  AND EXISTS (
		      SELECT 1
		      FROM score_rank_map score
		      WHERE score.release_id = candidate.release_id
		        AND score.year = $2
		        AND score.province = ANY($3::text[])
		  )
		ORDER BY candidate.published_at DESC NULLS LAST,
		         candidate.created_at DESC,
		         candidate.release_id DESC
		LIMIT 1`,
		targetReleaseID,
		applicationYear,
		selectedProvinces,
		len(selectedProvinces),
	).Scan(&baseReleaseID); err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return "", false, ErrAdminConflict
		}
		return "", false, err
	}
	return baseReleaseID, true, nil
}

func copyCharterRuntimeData(
	ctx context.Context,
	tx pgx.Tx,
	baseReleaseID string,
	targetReleaseID string,
	selectedProvinces []string,
	applicationYear int,
) error {
	statements := []struct {
		sql  string
		args []any
	}{
		{
			sql: `
				INSERT INTO enrollment_plan (
					university_id, major_id, province, year, category, batch,
					university_code, university_name, major_group, major_code,
					major_name, plan_count, subject_req, duration, tuition,
					created_at, release_id, plan_program_type
				)
				SELECT university_id, major_id, province, year, category, batch,
				       university_code, university_name, major_group, major_code,
				       major_name, plan_count, subject_req, duration, tuition,
				       created_at, $2, plan_program_type
				FROM enrollment_plan
				WHERE release_id = $1
				  AND province = ANY($3::text[])
				  AND year <= $4
				ON CONFLICT DO NOTHING`,
			args: []any{
				baseReleaseID,
				targetReleaseID,
				selectedProvinces,
				applicationYear,
			},
		},
		{
			sql: `
				INSERT INTO major_admission (
					university_id, major_id, province, year, category, batch,
					university_code, university_name, major_group, major_code,
					major_name, min_score, max_score, avg_score, min_rank,
					admit_count, subject_req, major_note, school_province,
					school_nature, is_985, is_211, created_at, release_id
				)
				SELECT university_id, major_id, province, year, category, batch,
				       university_code, university_name, major_group, major_code,
				       major_name, min_score, max_score, avg_score, min_rank,
				       admit_count, subject_req, major_note, school_province,
				       school_nature, is_985, is_211, created_at, $2
				FROM major_admission
				WHERE release_id = $1
				  AND province = ANY($3::text[])
				  AND year <= $4
				ON CONFLICT DO NOTHING`,
			args: []any{
				baseReleaseID,
				targetReleaseID,
				selectedProvinces,
				applicationYear,
			},
		},
		{
			sql: `
				INSERT INTO school_admission (
					university_id, province, year, category, batch,
					university_code, university_name, major_group, min_score,
					min_rank, control_score, score_diff, subject_req,
					school_province, school_nature, is_985, is_211,
					created_at, release_id
				)
				SELECT university_id, province, year, category, batch,
				       university_code, university_name, major_group, min_score,
				       min_rank, control_score, score_diff, subject_req,
				       school_province, school_nature, is_985, is_211,
				       created_at, $2
				FROM school_admission
				WHERE release_id = $1
				  AND province = ANY($3::text[])
				  AND year <= $4
				ON CONFLICT DO NOTHING`,
			args: []any{
				baseReleaseID,
				targetReleaseID,
				selectedProvinces,
				applicationYear,
			},
		},
		{
			sql: `
				INSERT INTO score_rank_map (
					province, year, category, batch, control_score, score,
					score_range, segment_count, cumulative_count, rank_range,
					release_id
				)
				SELECT province, year, category, batch, control_score, score,
				       score_range, segment_count, cumulative_count, rank_range,
				       $2
				FROM score_rank_map
				WHERE release_id = $1
				  AND province = ANY($3::text[])
				  AND year <= $4
				ON CONFLICT DO NOTHING`,
			args: []any{
				baseReleaseID,
				targetReleaseID,
				selectedProvinces,
				applicationYear,
			},
		},
		{
			sql: `
				INSERT INTO admission_group_lineage (
					release_id, target_year, target_category, target_batch,
					target_university_code, target_major_group, history_year,
					history_university_code, history_major_group,
					mapping_method, confidence, target_primary_subject,
					history_primary_subject, target_major_names,
					history_major_names, matched_major_names,
					target_major_count, history_major_count,
					matched_major_count, mapping_version, created_at
				)
				SELECT $2, target_year, target_category, target_batch,
				       target_university_code, target_major_group, history_year,
				       history_university_code, history_major_group,
				       mapping_method, confidence, target_primary_subject,
				       history_primary_subject, target_major_names,
				       history_major_names, matched_major_names,
				       target_major_count, history_major_count,
				       matched_major_count, mapping_version, created_at
				FROM admission_group_lineage
				WHERE release_id = $1
				  AND target_year = $3
				ON CONFLICT DO NOTHING`,
			args: []any{
				baseReleaseID,
				targetReleaseID,
				applicationYear,
			},
		},
		{
			sql: `
				INSERT INTO release_policy_doc (
					release_id, doc_id, chunk_set_version
				)
				SELECT $2, doc_id, chunk_set_version
				FROM release_policy_doc
				WHERE release_id = $1
				ON CONFLICT DO NOTHING`,
			args: []any{baseReleaseID, targetReleaseID},
		},
		{
			sql: `
				INSERT INTO release_policy_index (
					release_id, embedding_model, embedding_dim, index_version
				)
				SELECT $2, embedding_model, embedding_dim, index_version
				FROM release_policy_index
				WHERE release_id = $1
				ON CONFLICT DO NOTHING`,
			args: []any{baseReleaseID, targetReleaseID},
		},
		{
			sql: `
				INSERT INTO release_policy_relevance (
					release_id, policy_version, min_vector_similarity,
					min_keyword_similarity
				)
				SELECT $2, policy_version, min_vector_similarity,
				       min_keyword_similarity
				FROM release_policy_relevance
				WHERE release_id = $1
				ON CONFLICT DO NOTHING`,
			args: []any{baseReleaseID, targetReleaseID},
		},
		{
			sql: `
				INSERT INTO release_policy_rerank (
					release_id, enabled, model_name, config_version, timeout_ms
				)
				SELECT $2, enabled, model_name, config_version, timeout_ms
				FROM release_policy_rerank
				WHERE release_id = $1
				ON CONFLICT DO NOTHING`,
			args: []any{baseReleaseID, targetReleaseID},
		},
		{
			sql: `
				INSERT INTO release_component (
					release_id, component_type, dataset_key,
					component_version, content_sha256
				)
				SELECT $2, component_type, dataset_key,
				       component_version, content_sha256
				FROM release_component
				WHERE release_id = $1
				ON CONFLICT DO NOTHING`,
			args: []any{baseReleaseID, targetReleaseID},
		},
	}
	for _, statement := range statements {
		if _, err := tx.Exec(ctx, statement.sql, statement.args...); err != nil {
			return err
		}
	}
	return nil
}

func copyCharterRuntimeReleaseScopes(
	ctx context.Context,
	tx pgx.Tx,
	baseReleaseID string,
	releaseID string,
	selectedProvinces []string,
	applicationYear int,
) error {
	if _, err := tx.Exec(ctx, `
		DELETE FROM release_scope
		WHERE release_id = $1`,
		releaseID,
	); err != nil {
		return err
	}
	_, err := tx.Exec(ctx, `
		INSERT INTO release_scope (
			release_id, province, application_year, category, batch
		)
		SELECT $2, province, application_year, category, batch
		FROM release_scope
		WHERE release_id = $1
		  AND province = ANY($3::text[])
		  AND application_year = $4
		ON CONFLICT DO NOTHING`,
		baseReleaseID,
		releaseID,
		selectedProvinces,
		applicationYear,
	)
	return err
}

func ensureCharterRuntimeReleaseScopesFromPlans(
	ctx context.Context,
	tx pgx.Tx,
	releaseID string,
	selectedProvinces []string,
	applicationYear int,
) error {
	var selected int
	if err := tx.QueryRow(ctx, `
		SELECT COUNT(*)
		FROM release_scope
		WHERE release_id = $1
		  AND province = ANY($2::text[])
		  AND application_year = $3`,
		releaseID,
		selectedProvinces,
		applicationYear,
	).Scan(&selected); err != nil {
		return err
	}
	if selected > 0 {
		return nil
	}
	var total int
	if err := tx.QueryRow(ctx, `
		SELECT COUNT(*)
		FROM release_scope
		WHERE release_id = $1`,
		releaseID,
	).Scan(&total); err != nil {
		return err
	}
	if total > 0 {
		return ErrAdminConflict
	}
	_, err := tx.Exec(ctx, `
		INSERT INTO release_scope (
			release_id, province, application_year, category, batch
		)
		SELECT DISTINCT $1, province, year, category, batch
		FROM enrollment_plan
		WHERE release_id = $1
		  AND province = ANY($2::text[])
		  AND year = $3
		  AND category IN ('物理类', '历史类')
		  AND batch = '本科批'
		ON CONFLICT DO NOTHING`,
		releaseID,
		selectedProvinces,
		applicationYear,
	)
	return err
}

func carryPublishedCharterRules(
	ctx context.Context,
	tx pgx.Tx,
	baseReleaseID string,
	targetReleaseID string,
	selectedProvinces []string,
	applicationYear int,
	actor string,
) error {
	if _, err := tx.Exec(ctx, `
		INSERT INTO rule_coverage (
			release_id, rule_type, scope, status,
			covered_data_sources, notes, created_at
		)
		SELECT $2, rule_type, scope, status,
		       covered_data_sources, notes, created_at
		FROM rule_coverage
		WHERE release_id = $1
		ON CONFLICT DO NOTHING`,
		baseReleaseID,
		targetReleaseID,
	); err != nil {
		return err
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO rule_coverage_attestation (
			release_id, rule_type, scope, batch_id,
			source_snapshot_sha256, reviewed_by, reviewed_at,
			notes, review_plan_id
		)
		SELECT $2, rule_type, scope, batch_id,
		       source_snapshot_sha256, reviewed_by, reviewed_at,
		       notes, review_plan_id
		FROM rule_coverage_attestation
		WHERE release_id = $1
		ON CONFLICT DO NOTHING`,
		baseReleaseID,
		targetReleaseID,
	); err != nil {
		return err
	}

	rows, err := tx.Query(ctx, `
		SELECT DISTINCT ON (rule_id)
		       rule_id, rule_key, rule_type, scope,
		       required_profile_fields, expression, outcome_when_true,
		       reason_code, valid_from, valid_to, source_evidence,
		       COALESCE(created_by, ''),
		       expression_version,
		       COALESCE(reviewed_by, ''),
		       COALESCE(reviewed_at, NOW()),
		       COALESCE(published_by, ''),
		       COALESCE(published_at, NOW())
		FROM rule_version
		WHERE release_id = $1
		  AND review_status = 'PUBLISHED'
		  AND (valid_to IS NULL OR valid_to > NOW())
		  AND scope->>'province' = ANY($2::text[])
		  AND (scope->>'application_year')::int = $3
		ORDER BY rule_id, version DESC`,
		baseReleaseID,
		selectedProvinces,
		applicationYear,
	)
	if err != nil {
		return err
	}
	carried := []charterCarriedRule{}
	for rows.Next() {
		var item charterCarriedRule
		if err := rows.Scan(
			&item.RuleID,
			&item.RuleKey,
			&item.RuleType,
			&item.Scope,
			&item.RequiredFields,
			&item.Expression,
			&item.OutcomeWhenTrue,
			&item.ReasonCode,
			&item.ValidFrom,
			&item.ValidTo,
			&item.SourceEvidence,
			&item.CreatedBy,
			&item.ExpressionVersion,
			&item.ReviewedBy,
			&item.ReviewedAt,
			&item.PublishedBy,
			&item.PublishedAt,
		); err != nil {
			rows.Close()
			return err
		}
		carried = append(carried, item)
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		return err
	}
	rows.Close()
	if len(carried) == 0 {
		return nil
	}

	for index := range carried {
		item := &carried[index]
		if err := tx.QueryRow(ctx, `
			SELECT COALESCE(MAX(version), 0) + 1
			FROM rule_version
			WHERE rule_id = $1`,
			item.RuleID,
		).Scan(&item.NewVersion); err != nil {
			return err
		}
		evidence, err := charterEvidenceForRelease(
			item.SourceEvidence,
			targetReleaseID,
		)
		if err != nil {
			return err
		}
		if item.CreatedBy == "" {
			item.CreatedBy = actor
		}
		if item.ReviewedBy == "" {
			item.ReviewedBy = actor
		}
		if item.ReviewedAt.IsZero() {
			item.ReviewedAt = time.Now().UTC()
		}
		if item.PublishedBy == "" {
			item.PublishedBy = actor
		}
		if _, err := tx.Exec(ctx, `
			INSERT INTO rule_version (
				rule_id, version, rule_key, rule_type, scope,
				required_profile_fields, expression, outcome_when_true,
				reason_code, review_status, valid_from, valid_to,
				release_id, source_evidence, created_by,
				expression_version
			) VALUES (
				$1, $2, $3, $4, $5::jsonb,
				$6::jsonb, $7::jsonb, $8,
				$9, 'DRAFT', $10, $11,
				$12, $13::jsonb, $14,
				$15
			)`,
			item.RuleID,
			item.NewVersion,
			item.RuleKey,
			item.RuleType,
			string(item.Scope),
			string(item.RequiredFields),
			string(item.Expression),
			item.OutcomeWhenTrue,
			item.ReasonCode,
			item.ValidFrom,
			item.ValidTo,
			targetReleaseID,
			string(evidence),
			item.CreatedBy,
			item.ExpressionVersion,
		); err != nil {
			return err
		}
	}

	for _, item := range carried {
		if _, err := tx.Exec(ctx, `
			UPDATE rule_version
			SET review_status = 'REVIEWED',
			    reviewed_by = $1,
			    reviewed_at = $2
			WHERE rule_id = $3
			  AND version = $4
			  AND release_id = $5`,
			item.ReviewedBy,
			item.ReviewedAt,
			item.RuleID,
			item.NewVersion,
			targetReleaseID,
		); err != nil {
			return err
		}
		if _, err := tx.Exec(ctx, `
			UPDATE rule_version
			SET review_status = 'PUBLISHED',
			    published_by = $1,
			    published_at = clock_timestamp()
			WHERE rule_id = $2
			  AND version = $3
			  AND release_id = $4`,
			item.PublishedBy,
			item.RuleID,
			item.NewVersion,
			targetReleaseID,
		); err != nil {
			return err
		}
	}

	if _, err := tx.Exec(ctx, `
		INSERT INTO rule_manual_exclusion (
			exclusion_id, release_id, source_resolution_id,
			university_id, province, application_year, category,
			batch, major_group, major_code, major_name,
			reason_code, notes, reviewed_by, created_at
		)
		SELECT gen_random_uuid(), $2, source_resolution_id,
		       university_id, province, application_year, category,
		       batch, major_group, major_code, major_name,
		       reason_code, notes, reviewed_by, created_at
		FROM rule_manual_exclusion
		WHERE release_id = $1
		ON CONFLICT DO NOTHING`,
		baseReleaseID,
		targetReleaseID,
	); err != nil {
		return err
	}
	_, err = tx.Exec(ctx, `
		INSERT INTO eligibility_advisory_binding (
			advisory_binding_id, rule_set_id, advisory_id, release_id,
			province, application_year, category, batch,
			major_group, major_code, major_name, dependency_sha256,
			created_at
		)
		SELECT gen_random_uuid(), rule_set_id, advisory_id, $2,
		       province, application_year, category, batch,
		       major_group, major_code, major_name, dependency_sha256,
		       created_at
		FROM eligibility_advisory_binding
		WHERE release_id = $1
		ON CONFLICT DO NOTHING`,
		baseReleaseID,
		targetReleaseID,
	)
	return err
}

func charterEvidenceForRelease(raw []byte, releaseID string) ([]byte, error) {
	var evidence []map[string]any
	if err := json.Unmarshal(raw, &evidence); err != nil {
		return nil, err
	}
	for index := range evidence {
		evidence[index]["release_id"] = releaseID
	}
	return json.Marshal(evidence)
}
