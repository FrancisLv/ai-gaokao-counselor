package gateway

import (
	"context"
	"errors"
	"strings"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5"
)

func (p *PostgresAdmin) ListBindingExceptionClusters(
	ctx context.Context,
	batchID string,
) ([]BindingExceptionCluster, error) {
	rows, err := p.pool.Query(ctx, `
		SELECT cluster.cluster_id, cluster.data_revision_id,
		       cluster.province, cluster.application_year,
		       cluster.category, cluster.batch, cluster.kind,
		       cluster.source_major_name, cluster.adapter_version,
		       cluster.adapter_sha256, cluster.status,
		       count(DISTINCT member.binding_id)::int,
		       COALESCE(resolution.resolution_kind, ''),
		       COALESCE(resolution.target_major_name, ''),
		       COALESCE(resolution.resolution_reason, ''),
		       COALESCE(resolution.reviewed_by::text, ''),
		       resolution.created_at,
		       COALESCE((
		           SELECT suggestion.target_major_name
		           FROM rule_binding_alias_suggestion suggestion
		           WHERE suggestion.cluster_id = cluster.cluster_id
		           ORDER BY suggestion.created_at DESC,
		                    suggestion.suggestion_id DESC
		           LIMIT 1
		       ), ''),
		       COALESCE((
		           SELECT suggestion.target_major_group
		           FROM rule_binding_alias_suggestion suggestion
		           WHERE suggestion.cluster_id = cluster.cluster_id
		           ORDER BY suggestion.created_at DESC,
		                    suggestion.suggestion_id DESC
		           LIMIT 1
		       ), ''),
		       COALESCE((
		           SELECT suggestion.target_major_code
		           FROM rule_binding_alias_suggestion suggestion
		           WHERE suggestion.cluster_id = cluster.cluster_id
		           ORDER BY suggestion.created_at DESC,
		                    suggestion.suggestion_id DESC
		           LIMIT 1
		       ), ''),
		       COALESCE((
		           SELECT suggestion.rationale
		           FROM rule_binding_alias_suggestion suggestion
		           WHERE suggestion.cluster_id = cluster.cluster_id
		           ORDER BY suggestion.created_at DESC,
		                    suggestion.suggestion_id DESC
		           LIMIT 1
		       ), ''),
		       COALESCE((
		           SELECT suggestion.status
		           FROM rule_binding_alias_suggestion suggestion
		           WHERE suggestion.cluster_id = cluster.cluster_id
		           ORDER BY suggestion.created_at DESC,
		                    suggestion.suggestion_id DESC
		           LIMIT 1
		       ), ''),
		       COALESCE((
		           SELECT suggestion.model_id
		           FROM rule_binding_alias_suggestion suggestion
		           WHERE suggestion.cluster_id = cluster.cluster_id
		           ORDER BY suggestion.created_at DESC,
		                    suggestion.suggestion_id DESC
		           LIMIT 1
		       ), '')
		FROM rule_binding_exception_cluster cluster
		JOIN rule_binding_exception_member member
		  ON member.cluster_id = cluster.cluster_id
		JOIN rule_template_plan_binding binding
		  ON binding.binding_id = member.binding_id
		JOIN admission_data_current_revision current
		  ON current.revision_id = cluster.data_revision_id
		 AND current.province = cluster.province
		 AND current.application_year = cluster.application_year
		 AND current.category = cluster.category
		 AND current.batch = cluster.batch
		LEFT JOIN rule_binding_exception_resolution resolution
		  ON resolution.cluster_id = cluster.cluster_id
		WHERE EXISTS (
		    SELECT 1
		    FROM rule_extraction_candidate candidate
		    WHERE candidate.batch_id = $1::uuid
		      AND candidate.rule_template_id = binding.template_id
		)
		  AND cluster.kind <> 'MISSING_MAJOR'
		GROUP BY cluster.cluster_id, resolution.resolution_kind,
		         resolution.target_major_name, resolution.resolution_reason,
		         resolution.reviewed_by, resolution.created_at
		ORDER BY CASE cluster.status
		             WHEN 'OPEN' THEN 0
		             WHEN 'RESOLVED' THEN 1
		             ELSE 2
		         END,
		         cluster.kind, cluster.source_major_name, cluster.cluster_id`,
		batchID,
	)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	result := []BindingExceptionCluster{}
	for rows.Next() {
		cluster, err := scanBindingExceptionCluster(rows)
		if err != nil {
			return nil, err
		}
		result = append(result, cluster)
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	return result, nil
}

func (p *PostgresAdmin) ResolveBindingExceptionCluster(
	ctx context.Context,
	accountID string,
	input BindingExceptionResolutionInput,
) (BindingExceptionCluster, error) {
	if err := p.RequireRole(ctx, accountID, "DATA_GOVERNANCE"); err != nil {
		return BindingExceptionCluster{}, err
	}
	input.ClusterID = strings.TrimSpace(input.ClusterID)
	input.ResolutionKind = strings.ToUpper(strings.TrimSpace(input.ResolutionKind))
	input.TargetMajorName = strings.TrimSpace(input.TargetMajorName)
	input.Reason = strings.TrimSpace(input.Reason)
	input.IdempotencyKey = strings.TrimSpace(input.IdempotencyKey)
	if input.ClusterID == "" || input.Reason == "" || input.IdempotencyKey == "" ||
		!bindingExceptionResolutionValid(input.ResolutionKind, input.TargetMajorName) {
		return BindingExceptionCluster{}, ErrAdminConflict
	}

	tx, err := p.pool.Begin(ctx)
	if err != nil {
		return BindingExceptionCluster{}, err
	}
	defer func() { _ = tx.Rollback(ctx) }()

	var clusterKind, status string
	if err := tx.QueryRow(ctx, `
		SELECT kind, status
		FROM rule_binding_exception_cluster
		WHERE cluster_id = $1
		FOR UPDATE`,
		input.ClusterID,
	).Scan(&clusterKind, &status); errors.Is(err, pgx.ErrNoRows) {
		return BindingExceptionCluster{}, ErrAdminNotFound
	} else if err != nil {
		return BindingExceptionCluster{}, err
	}
	if status != "OPEN" ||
		!bindingExceptionResolutionCompatible(clusterKind, input.ResolutionKind) {
		return BindingExceptionCluster{}, ErrAdminConflict
	}
	var target any
	if input.ResolutionKind == "ALIAS_TO_MAJOR" {
		target = input.TargetMajorName
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO rule_binding_exception_resolution (
			resolution_id, cluster_id, resolution_kind,
			target_major_name, resolution_reason,
			reviewed_by, idempotency_key
		) VALUES (
			$1::uuid, $2, $3, $4, $5, $6::uuid, $7
		)`,
		uuid.NewString(),
		input.ClusterID,
		input.ResolutionKind,
		target,
		input.Reason,
		accountID,
		input.IdempotencyKey,
	); err != nil {
		return BindingExceptionCluster{}, ErrAdminConflict
	}
	if input.ResolutionKind == "ALIAS_TO_MAJOR" {
		if _, err := tx.Exec(ctx, `
			UPDATE rule_binding_alias_suggestion
			SET status = 'ACCEPTED',
			    reviewed_by = $2::uuid,
			    reviewed_at = clock_timestamp()
			WHERE cluster_id = $1
			  AND status = 'PENDING'
			  AND target_major_name = $3`,
			input.ClusterID,
			accountID,
			input.TargetMajorName,
		); err != nil {
			return BindingExceptionCluster{}, err
		}
	}
	if _, err := tx.Exec(ctx, `
		UPDATE rule_binding_alias_suggestion
		SET status = 'REJECTED',
		    reviewed_by = $2::uuid,
		    reviewed_at = clock_timestamp()
		WHERE cluster_id = $1
		  AND status = 'PENDING'`,
		input.ClusterID,
		accountID,
	); err != nil {
		return BindingExceptionCluster{}, err
	}
	nextStatus := "RESOLVED"
	if input.ResolutionKind == "MANUAL_REVIEW_REQUIRED" {
		nextStatus = "DISMISSED"
	}
	if _, err := tx.Exec(ctx, `
		UPDATE rule_binding_exception_cluster
		SET status = $2,
		    updated_at = clock_timestamp()
		WHERE cluster_id = $1`,
		input.ClusterID,
		nextStatus,
	); err != nil {
		return BindingExceptionCluster{}, err
	}
	if _, err := tx.Exec(ctx, `
		WITH affected AS (
		    SELECT DISTINCT ruleset_member.rule_set_id
		    FROM rule_binding_exception_member member
		    JOIN rule_template_plan_binding binding
		      ON binding.binding_id = member.binding_id
		    JOIN rule_extraction_candidate candidate
		      ON candidate.rule_template_id = binding.template_id
		    JOIN charter_rule_set_candidate ruleset_member
		      ON ruleset_member.candidate_id = candidate.candidate_id
		    WHERE member.cluster_id = $1
		),
		queued AS (
		    INSERT INTO charter_rule_projection_job (
		        rule_set_id, status, attempt_count,
		        result_json, error_message,
		        started_at, completed_at
		    )
		    SELECT rule_set_id, 'QUEUED', 0,
		           '{}'::jsonb, '', NULL, NULL
		    FROM affected
		    ON CONFLICT (rule_set_id) DO UPDATE SET
		        status = 'QUEUED',
		        attempt_count = 0,
		        result_json = '{}'::jsonb,
		        error_message = '',
		        started_at = NULL,
		        completed_at = NULL
		    RETURNING rule_set_id
		)
		UPDATE charter_rule_set
		SET status = 'PROJECTING',
		    error_message = '',
		    updated_at = clock_timestamp()
		WHERE rule_set_id IN (SELECT rule_set_id FROM queued)`,
		input.ClusterID,
	); err != nil {
		return BindingExceptionCluster{}, err
	}
	if err := tx.Commit(ctx); err != nil {
		return BindingExceptionCluster{}, err
	}
	return p.bindingExceptionClusterByID(ctx, input.ClusterID)
}

func (p *PostgresAdmin) bindingExceptionClusterByID(
	ctx context.Context,
	clusterID string,
) (BindingExceptionCluster, error) {
	row := p.pool.QueryRow(ctx, `
		SELECT cluster.cluster_id, cluster.data_revision_id,
		       cluster.province, cluster.application_year,
		       cluster.category, cluster.batch, cluster.kind,
		       cluster.source_major_name, cluster.adapter_version,
		       cluster.adapter_sha256, cluster.status,
		       count(DISTINCT member.binding_id)::int,
		       COALESCE(resolution.resolution_kind, ''),
		       COALESCE(resolution.target_major_name, ''),
		       COALESCE(resolution.resolution_reason, ''),
		       COALESCE(resolution.reviewed_by::text, ''),
		       resolution.created_at,
		       COALESCE((
		           SELECT suggestion.target_major_name
		           FROM rule_binding_alias_suggestion suggestion
		           WHERE suggestion.cluster_id = cluster.cluster_id
		           ORDER BY suggestion.created_at DESC,
		                    suggestion.suggestion_id DESC
		           LIMIT 1
		       ), ''),
		       COALESCE((
		           SELECT suggestion.target_major_group
		           FROM rule_binding_alias_suggestion suggestion
		           WHERE suggestion.cluster_id = cluster.cluster_id
		           ORDER BY suggestion.created_at DESC,
		                    suggestion.suggestion_id DESC
		           LIMIT 1
		       ), ''),
		       COALESCE((
		           SELECT suggestion.target_major_code
		           FROM rule_binding_alias_suggestion suggestion
		           WHERE suggestion.cluster_id = cluster.cluster_id
		           ORDER BY suggestion.created_at DESC,
		                    suggestion.suggestion_id DESC
		           LIMIT 1
		       ), ''),
		       COALESCE((
		           SELECT suggestion.rationale
		           FROM rule_binding_alias_suggestion suggestion
		           WHERE suggestion.cluster_id = cluster.cluster_id
		           ORDER BY suggestion.created_at DESC,
		                    suggestion.suggestion_id DESC
		           LIMIT 1
		       ), ''),
		       COALESCE((
		           SELECT suggestion.status
		           FROM rule_binding_alias_suggestion suggestion
		           WHERE suggestion.cluster_id = cluster.cluster_id
		           ORDER BY suggestion.created_at DESC,
		                    suggestion.suggestion_id DESC
		           LIMIT 1
		       ), ''),
		       COALESCE((
		           SELECT suggestion.model_id
		           FROM rule_binding_alias_suggestion suggestion
		           WHERE suggestion.cluster_id = cluster.cluster_id
		           ORDER BY suggestion.created_at DESC,
		                    suggestion.suggestion_id DESC
		           LIMIT 1
		       ), '')
		FROM rule_binding_exception_cluster cluster
		LEFT JOIN rule_binding_exception_member member
		  ON member.cluster_id = cluster.cluster_id
		LEFT JOIN rule_binding_exception_resolution resolution
		  ON resolution.cluster_id = cluster.cluster_id
		WHERE cluster.cluster_id = $1
		GROUP BY cluster.cluster_id, resolution.resolution_kind,
		         resolution.target_major_name, resolution.resolution_reason,
		         resolution.reviewed_by, resolution.created_at`,
		clusterID,
	)
	return scanBindingExceptionCluster(row)
}

type bindingExceptionClusterScanner interface {
	Scan(...any) error
}

func scanBindingExceptionCluster(
	row bindingExceptionClusterScanner,
) (BindingExceptionCluster, error) {
	var cluster BindingExceptionCluster
	err := row.Scan(
		&cluster.ClusterID,
		&cluster.DataRevisionID,
		&cluster.Province,
		&cluster.ApplicationYear,
		&cluster.Category,
		&cluster.Batch,
		&cluster.Kind,
		&cluster.SourceMajorName,
		&cluster.AdapterVersion,
		&cluster.AdapterSHA256,
		&cluster.Status,
		&cluster.MemberCount,
		&cluster.ResolutionKind,
		&cluster.TargetMajorName,
		&cluster.ResolutionReason,
		&cluster.ReviewedBy,
		&cluster.ResolutionAt,
		&cluster.SuggestedTargetMajorName,
		&cluster.SuggestedTargetMajorGroup,
		&cluster.SuggestedTargetMajorCode,
		&cluster.SuggestionRationale,
		&cluster.SuggestionStatus,
		&cluster.SuggestionModelID,
	)
	return cluster, err
}

func bindingExceptionResolutionValid(kind, targetMajorName string) bool {
	switch kind {
	case "ALIAS_TO_MAJOR":
		return strings.TrimSpace(targetMajorName) != ""
	case "NO_PLAN_MATCH_CONFIRMED", "MANUAL_REVIEW_REQUIRED":
		return strings.TrimSpace(targetMajorName) == ""
	default:
		return false
	}
}

func bindingExceptionResolutionCompatible(clusterKind, resolutionKind string) bool {
	switch resolutionKind {
	case "ALIAS_TO_MAJOR":
		return clusterKind == "MISSING_MAJOR" ||
			clusterKind == "AMBIGUOUS_MAJOR"
	default:
		return true
	}
}
