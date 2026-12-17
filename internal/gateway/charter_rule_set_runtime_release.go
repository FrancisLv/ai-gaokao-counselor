package gateway

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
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

func charterRuntimeReleaseID(ruleSetID string) string {
	digest := sha256.Sum256([]byte("rule-set-runtime-v1\x00" + ruleSetID))
	return "rel_rule_set_" + hex.EncodeToString(digest[:10])
}

// ensureRuleReviewDraftRelease is used only by the legacy candidate-promotion
// workflow. New charter rule extraction and rule-set approval never create a
// release here; the legacy lifecycle needs a staging identity before a draft
// rule can later be published.
func ensureRuleReviewDraftRelease(
	ctx context.Context,
	q charterSnapshotQuerier,
	batchID string,
) (string, error) {
	digest := sha256.Sum256([]byte("rule-review-draft-v1\x00" + batchID))
	releaseID := "rel_rule_review_" + hex.EncodeToString(digest[:10])
	manifestJSON, err := json.Marshal(map[string]any{
		"kind":     "RULE_REVIEW_DRAFT",
		"batch_id": batchID,
	})
	if err != nil {
		return "", err
	}
	manifestDigest := sha256.Sum256(manifestJSON)
	if _, err := q.Exec(ctx, `
		INSERT INTO release (
			release_id, status, manifest, manifest_sha256
		) VALUES ($1, 'STAGING', $2::jsonb, $3)
		ON CONFLICT (release_id) DO NOTHING`,
		releaseID,
		string(manifestJSON),
		hex.EncodeToString(manifestDigest[:]),
	); err != nil {
		return "", err
	}
	if _, err := q.Exec(ctx, `
		SELECT ensure_region_preset_catalog($1)`,
		releaseID,
	); err != nil {
		return "", err
	}
	return releaseID, nil
}

// prepareCharterRuntimeRelease creates a lightweight release for running rules
// and configuration. Admission data is deliberately not copied: current
// admission rows are read from the global current tables and identified by
// admission_data_revision.
func prepareCharterRuntimeRelease(
	ctx context.Context,
	tx pgx.Tx,
	ruleSetID string,
	projectionIdentity string,
	sourceSnapshotSHA256 string,
	selectedProvinces []string,
	applicationYear int,
	actor string,
) (string, error) {
	ruleBaseReleaseID, err := latestPublishedRuleRuntimeRelease(ctx, tx)
	if err != nil {
		return "", err
	}
	llmConfigReleaseID, err := latestPublishedLLMConfigurationRelease(
		ctx,
		tx,
	)
	if err != nil {
		return "", err
	}
	policyConfigReleaseID, err := latestPublishedPolicyConfigurationRelease(
		ctx,
		tx,
	)
	if err != nil {
		return "", err
	}

	targetReleaseID := charterRuntimeReleaseID(
		ruleSetID + "\x00" + projectionIdentity,
	)
	manifest := map[string]any{
		"kind":                     "RULE_SET_RUNTIME",
		"rule_set_id":              ruleSetID,
		"rule_base_release_id":     ruleBaseReleaseID,
		"llm_config_release_id":    llmConfigReleaseID,
		"policy_config_release_id": policyConfigReleaseID,
		"source_snapshot_sha256":   sourceSnapshotSHA256,
	}
	manifestJSON, err := json.Marshal(manifest)
	if err != nil {
		return "", err
	}
	manifestDigest := sha256.Sum256(manifestJSON)
	if _, err := tx.Exec(ctx, `
		INSERT INTO release (
			release_id, status, manifest, manifest_sha256
		) VALUES ($1, 'STAGING', $2::jsonb, $3)`,
		targetReleaseID,
		string(manifestJSON),
		hex.EncodeToString(manifestDigest[:]),
	); err != nil {
		return "", err
	}

	if err := copyCharterRuntimeConfiguration(
		ctx,
		tx,
		llmConfigReleaseID,
		policyConfigReleaseID,
		targetReleaseID,
	); err != nil {
		return "", err
	}

	if ruleBaseReleaseID != "" {
		excludeRuleIDs, err := charterRuleSetBindingRuleIDs(
			ctx,
			tx,
			ruleSetID,
			ruleBaseReleaseID,
		)
		if err != nil {
			return "", err
		}
		if err := carryPublishedCharterRules(
			ctx,
			tx,
			ruleBaseReleaseID,
			targetReleaseID,
			selectedProvinces,
			applicationYear,
			actor,
			excludeRuleIDs,
		); err != nil {
			return "", err
		}
		if _, err := tx.Exec(ctx, `
			INSERT INTO release_charter_rule_set (
				release_id, rule_set_id
			)
			SELECT $2, link.rule_set_id
			FROM release_charter_rule_set link
			JOIN charter_rule_set ruleset
			  ON ruleset.rule_set_id = link.rule_set_id
			WHERE link.release_id = $1
			  AND ruleset.status = 'PUBLISHED'
			ON CONFLICT DO NOTHING`,
			ruleBaseReleaseID,
			targetReleaseID,
		); err != nil {
			return "", err
		}
	}

	if _, err := tx.Exec(ctx, `
		INSERT INTO release_charter_rule_set (release_id, rule_set_id)
		VALUES ($1, $2::uuid)
		ON CONFLICT DO NOTHING`,
		targetReleaseID,
		ruleSetID,
	); err != nil {
		return "", err
	}

	// release_scope declares which target scopes the published runtime
	// configuration supports. It does not own or copy admission data.
	if ruleBaseReleaseID != "" {
		if _, err := tx.Exec(ctx, `
			INSERT INTO release_scope (
				release_id, province, application_year, category, batch
			)
			SELECT $2, province, application_year, category, batch
			FROM release_scope
			WHERE release_id = $1
			ON CONFLICT DO NOTHING`,
			ruleBaseReleaseID,
			targetReleaseID,
		); err != nil {
			return "", err
		}
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO release_scope (
			release_id, province, application_year, category, batch
		)
		SELECT DISTINCT
		       $1, binding.province, binding.application_year,
		       binding.category, binding.batch
		FROM rule_template_plan_binding binding
		WHERE binding.rule_set_id = $2::uuid
		  AND binding.province = ANY($3::text[])
		  AND binding.application_year = $4
		  AND binding.quality_status IN ('CLEAN', 'HIGH_RISK')
		  AND binding.data_revision_id = (
		      SELECT current.revision_id
		      FROM admission_data_current_revision current
		      WHERE current.province = binding.province
		        AND current.application_year =
		            binding.application_year
		        AND current.category = binding.category
		        AND current.batch = binding.batch
		  )
		ON CONFLICT DO NOTHING`,
		targetReleaseID,
		ruleSetID,
		normalizedRuleSetProvinces(selectedProvinces),
		applicationYear,
	); err != nil {
		return "", err
	}
	return targetReleaseID, nil
}

func latestPublishedRuleRuntimeRelease(
	ctx context.Context,
	q charterSnapshotQuerier,
) (string, error) {
	var releaseID string
	err := q.QueryRow(ctx, `
		SELECT release.release_id
		FROM release
		WHERE release.status = 'PUBLISHED'
		  AND release.revoked_at IS NULL
		  AND EXISTS (
		      SELECT 1
		      FROM release_charter_rule_set link
		      WHERE link.release_id = release.release_id
		  )
		ORDER BY release.published_at DESC NULLS LAST,
		         release.created_at DESC,
		         release.release_id DESC
		LIMIT 1`,
	).Scan(&releaseID)
	if errors.Is(err, pgx.ErrNoRows) {
		return "", nil
	}
	return releaseID, err
}

func latestPublishedLLMConfigurationRelease(
	ctx context.Context,
	q charterSnapshotQuerier,
) (string, error) {
	var releaseID string
	err := q.QueryRow(ctx, `
		SELECT release.release_id
		FROM release
		WHERE release.status = 'PUBLISHED'
		  AND release.revoked_at IS NULL
		  AND (
		      EXISTS (
		          SELECT 1
		          FROM llm_role_route route
		          WHERE route.release_id = release.release_id
		      )
		      OR EXISTS (
		          SELECT 1
		          FROM llm_model_allowlist allowlist
		          WHERE allowlist.release_id = release.release_id
		      )
		  )
		ORDER BY CASE
		             WHEN EXISTS (
		                 SELECT 1
		                 FROM llm_role_route route
		                 WHERE route.release_id = release.release_id
		             ) THEN 0
		             ELSE 1
		         END,
		         release.published_at DESC NULLS LAST,
		         release.created_at DESC,
		         release.release_id DESC
		LIMIT 1`,
	).Scan(&releaseID)
	if errors.Is(err, pgx.ErrNoRows) {
		return "", nil
	}
	return releaseID, err
}

func latestPublishedPolicyConfigurationRelease(
	ctx context.Context,
	q charterSnapshotQuerier,
) (string, error) {
	var releaseID string
	err := q.QueryRow(ctx, `
		SELECT release.release_id
		FROM release
		WHERE release.status = 'PUBLISHED'
		  AND release.revoked_at IS NULL
		  AND (
		      EXISTS (
		          SELECT 1
		          FROM release_policy_doc document
		          WHERE document.release_id = release.release_id
		      )
		      OR EXISTS (
		          SELECT 1
		          FROM release_policy_index index_config
		          WHERE index_config.release_id = release.release_id
		      )
		  )
		ORDER BY CASE
		             WHEN EXISTS (
		                 SELECT 1
		                 FROM release_policy_index index_config
		                 WHERE index_config.release_id = release.release_id
		             ) THEN 0
		             ELSE 1
		         END,
		         release.published_at DESC NULLS LAST,
		         release.created_at DESC,
		         release.release_id DESC
		LIMIT 1`,
	).Scan(&releaseID)
	if errors.Is(err, pgx.ErrNoRows) {
		return "", nil
	}
	return releaseID, err
}

func charterRuleSetBindingRuleIDs(
	ctx context.Context,
	q charterSnapshotQuerier,
	ruleSetID string,
	baseReleaseID string,
) (map[string]bool, error) {
	rows, err := q.Query(ctx, `
		SELECT binding.template_id, binding.province,
		       binding.category, binding.batch,
		       binding.matched_offers
		FROM rule_template_plan_binding binding
		WHERE binding.rule_set_id = $1::uuid
		   OR EXISTS (
		       SELECT 1
		       FROM release_charter_rule_set link
		       JOIN charter_rule_set ruleset
		         ON ruleset.rule_set_id = link.rule_set_id
		       WHERE link.release_id = $2
		         AND ruleset.rule_set_id = binding.rule_set_id
		         AND ruleset.status <> 'PUBLISHED'
		   )`,
		ruleSetID,
		baseReleaseID,
	)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	result := map[string]bool{}
	for rows.Next() {
		var binding charterExecutableBinding
		if err := rows.Scan(
			&binding.TemplateID,
			&binding.Province,
			&binding.Category,
			&binding.Batch,
			&binding.MatchedOffers,
		); err != nil {
			return nil, err
		}
		expanded, err := expandCharterExecutableBindings(
			[]charterExecutableBinding{binding},
		)
		if err != nil {
			return nil, err
		}
		for _, item := range expanded {
			result[executableRuleID(ruleSetID, item)] = true
		}
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	return result, nil
}

func copyCharterRuntimeConfiguration(
	ctx context.Context,
	tx pgx.Tx,
	llmBaseReleaseID string,
	policyBaseReleaseID string,
	targetReleaseID string,
) error {
	statements := []struct {
		sql  string
		args []any
	}{
		{
			sql: `
				INSERT INTO region_preset_catalog (
					release_id, catalog_version, provinces, presets
				)
				SELECT $2, catalog_version, provinces, presets
				FROM region_preset_catalog
				WHERE release_id = $1
				ON CONFLICT DO NOTHING`,
			args: []any{llmBaseReleaseID, targetReleaseID},
		},
		{
			sql: `
				INSERT INTO region_preset_catalog (
					release_id, catalog_version, provinces, presets
				)
				SELECT $2, catalog_version, provinces, presets
				FROM region_preset_catalog
				WHERE release_id = $1
				ON CONFLICT DO NOTHING`,
			args: []any{policyBaseReleaseID, targetReleaseID},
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
			args: []any{policyBaseReleaseID, targetReleaseID},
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
			args: []any{policyBaseReleaseID, targetReleaseID},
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
			args: []any{policyBaseReleaseID, targetReleaseID},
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
			args: []any{policyBaseReleaseID, targetReleaseID},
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
			args: []any{policyBaseReleaseID, targetReleaseID},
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
			args: []any{llmBaseReleaseID, targetReleaseID},
		},
		{
			sql: `
				INSERT INTO llm_prompt_template (
					release_id, prompt_template_key,
					prompt_template_version, system_template,
					user_template, template_sha256, status,
					published_at, revoked_at, created_at
				)
				SELECT $2, prompt_template_key,
				       prompt_template_version, system_template,
				       user_template, template_sha256, status,
				       published_at, revoked_at, created_at
				FROM llm_prompt_template
				WHERE release_id = $1
				ON CONFLICT DO NOTHING`,
			args: []any{llmBaseReleaseID, targetReleaseID},
		},
		{
			sql: `
				INSERT INTO llm_response_schema (
					release_id, response_schema_key,
					response_schema_version, schema_json,
					schema_sha256, status, published_at,
					revoked_at, created_at
				)
				SELECT $2, response_schema_key,
				       response_schema_version, schema_json,
				       schema_sha256, status, published_at,
				       revoked_at, created_at
				FROM llm_response_schema
				WHERE release_id = $1
				ON CONFLICT DO NOTHING`,
			args: []any{llmBaseReleaseID, targetReleaseID},
		},
		{
			sql: `
				INSERT INTO llm_model_allowlist (
					release_id, model_id, provider, enabled, created_at
				)
				SELECT $2, model_id, provider, enabled, created_at
				FROM llm_model_allowlist
				WHERE release_id = $1
				ON CONFLICT DO NOTHING`,
			args: []any{llmBaseReleaseID, targetReleaseID},
		},
		{
			sql: `
				INSERT INTO llm_role_route (
					release_id, role, route_version, primary_model_id,
					fallback_model_ids, max_output_tokens, timeout_ms,
					max_attempts, price_table_version, created_at,
					requires_response_schema, allowed_data_classes,
					allow_result_cache
				)
				SELECT $2, role, route_version, primary_model_id,
				       fallback_model_ids, max_output_tokens, timeout_ms,
				       max_attempts, price_table_version, created_at,
				       requires_response_schema, allowed_data_classes,
				       allow_result_cache
				FROM llm_role_route
				WHERE release_id = $1
				ON CONFLICT DO NOTHING`,
			args: []any{llmBaseReleaseID, targetReleaseID},
		},
	}
	for _, statement := range statements {
		if _, err := tx.Exec(ctx, statement.sql, statement.args...); err != nil {
			return err
		}
	}

	var catalogCount int
	if err := tx.QueryRow(ctx, `
		SELECT COUNT(*)
		FROM region_preset_catalog
		WHERE release_id = $1`,
		targetReleaseID,
	).Scan(&catalogCount); err != nil {
		return err
	}
	if catalogCount == 0 {
		if _, err := tx.Exec(ctx, `
			SELECT ensure_region_preset_catalog($1)`,
			targetReleaseID,
		); err != nil {
			return err
		}
	}
	return nil
}

func carryPublishedCharterRules(
	ctx context.Context,
	tx pgx.Tx,
	baseReleaseID string,
	targetReleaseID string,
	selectedProvinces []string,
	applicationYear int,
	actor string,
	excludeRuleIDs map[string]bool,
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
		if excludeRuleIDs[item.RuleID] {
			continue
		}
		carried = append(carried, item)
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		return err
	}
	rows.Close()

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
	return nil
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
