package gateway

import (
	"context"
	"fmt"
)

func loadCharterGlobalHealthPrerequisites(
	ctx context.Context,
	querier charterReadinessQuerier,
	batchID string,
	docID string,
) ([]CharterGlobalHealthPrerequisite, error) {
	rows, err := querier.Query(ctx, `
		SELECT prerequisite.prerequisite_id::text,
		       prerequisite.prerequisite_key,
		       prerequisite.doc_id,
		       COALESCE(units.source_unit_ids, ARRAY[]::text[]),
		       prerequisite.source_text,
		       prerequisite.source_text_sha256::text,
		       COALESCE(prerequisite.policy_identity_id, ''),
		       COALESCE(document.canonical_title, ''),
		       COALESCE(document.document_number, ''),
		       COALESCE(document.issuers, ARRAY[]::text[]),
		       COALESCE(prerequisite.policy_revision_id, ''),
		       COALESCE(revision.revision_label, ''),
		       COALESCE(revision.review_status, ''),
		       COALESCE(prerequisite.policy_clause_id, ''),
		       COALESCE(clause.clause_path, ''),
		       COALESCE(clause.heading, ''),
		       COALESCE(clause.text, ''),
		       COALESCE(revision.official_url, ''),
		       COALESCE(revision.user_facing_url, ''),
		       COALESCE(revision.backup_url, ''),
		       COALESCE(prerequisite.revision_sha256::text, ''),
		       COALESCE(prerequisite.clause_sha256::text, ''),
		       prerequisite.match_method,
		       prerequisite.match_error_code,
		       prerequisite.match_error_message,
		       prerequisite.scope_kind,
		       prerequisite.review_status,
		       prerequisite.review_rationale,
		       prerequisite.reviewed_by,
		       COALESCE(
		           to_char(
		               prerequisite.reviewed_at,
		               'YYYY-MM-DD"T"HH24:MI:SS.MS OF'
		           ),
		           ''
		       ),
		       CASE
		           WHEN prerequisite.policy_identity_id IS NULL
		               THEN 'UNLINKED'
		           WHEN active_policy.revision_count = 1
		                AND active_policy.id =
		                    prerequisite.policy_revision_id
		               THEN 'CURRENT'
		           ELSE 'STALE'
		       END
		FROM global_health_prerequisite prerequisite
		LEFT JOIN LATERAL (
		    SELECT array_agg(
		               link.unit_id
		               ORDER BY (
		                   SELECT MIN(evidence.ordinal)
		                   FROM global_health_prerequisite_evidence evidence
		                   WHERE evidence.batch_id = link.batch_id
		                     AND evidence.prerequisite_id =
		                         link.prerequisite_id
		                     AND evidence.source_unit_id = link.unit_id
		               ),
		               link.unit_id
		           )
		           AS source_unit_ids
		    FROM global_health_prerequisite_source_unit link
		    WHERE link.batch_id = prerequisite.batch_id
		      AND link.prerequisite_id = prerequisite.prerequisite_id
		) units ON TRUE
		LEFT JOIN shared_policy_document document
		  ON document.policy_identity_id =
		     prerequisite.policy_identity_id
		LEFT JOIN policy_doc revision
		  ON revision.id = prerequisite.policy_revision_id
		LEFT JOIN shared_policy_clause clause
		  ON clause.policy_clause_id = prerequisite.policy_clause_id
		LEFT JOIN LATERAL (
		    SELECT MIN(active.id) AS id,
		           COUNT(*)::int AS revision_count
		    FROM policy_doc active
		    WHERE active.policy_identity_id =
		          prerequisite.policy_identity_id
		      AND active.review_status = 'ACTIVE'
		) active_policy ON TRUE
		WHERE prerequisite.batch_id = $1::uuid
		  AND prerequisite.doc_id = $2
		ORDER BY prerequisite.created_at, prerequisite.prerequisite_id`,
		batchID,
		docID,
	)
	if err != nil {
		return nil, err
	}
	items := []CharterGlobalHealthPrerequisite{}
	byID := map[string]int{}
	for rows.Next() {
		var item CharterGlobalHealthPrerequisite
		if err := rows.Scan(
			&item.PrerequisiteID,
			&item.PrerequisiteKey,
			&item.DocID,
			&item.SourceUnitIDs,
			&item.SourceText,
			&item.SourceTextSHA256,
			&item.PolicyIdentityID,
			&item.PolicyTitle,
			&item.DocumentNumber,
			&item.Issuers,
			&item.PolicyRevisionID,
			&item.RevisionLabel,
			&item.RevisionStatus,
			&item.PolicyClauseID,
			&item.ClausePath,
			&item.ClauseHeading,
			&item.ClauseText,
			&item.OfficialURL,
			&item.UserFacingURL,
			&item.BackupURL,
			&item.RevisionSHA256,
			&item.ClauseSHA256,
			&item.MatchMethod,
			&item.MatchErrorCode,
			&item.MatchErrorMessage,
			&item.ScopeKind,
			&item.ReviewStatus,
			&item.ReviewRationale,
			&item.ReviewedBy,
			&item.ReviewedAt,
			&item.DependencyStatus,
		); err != nil {
			rows.Close()
			return nil, err
		}
		if len(item.SourceUnitIDs) > 0 {
			item.SourceUnitID = item.SourceUnitIDs[0]
		}
		item.Evidence = []CharterRuleReviewEvidence{}
		byID[item.PrerequisiteID] = len(items)
		items = append(items, item)
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		return nil, err
	}
	rows.Close()

	evidenceRows, err := querier.Query(ctx, `
		SELECT evidence.prerequisite_id::text,
		       evidence.source_unit_id,
		       evidence.quote,
		       evidence.start_offset,
		       evidence.end_offset,
		       evidence.quote_sha256::text,
		       evidence.source_unit_sha256::text,
		       evidence.evidence_role,
		       evidence.ordinal
		FROM global_health_prerequisite_evidence evidence
		JOIN global_health_prerequisite prerequisite
		  ON prerequisite.batch_id = evidence.batch_id
		 AND prerequisite.prerequisite_id = evidence.prerequisite_id
		WHERE prerequisite.batch_id = $1::uuid
		  AND prerequisite.doc_id = $2
		ORDER BY evidence.prerequisite_id, evidence.ordinal`,
		batchID,
		docID,
	)
	if err != nil {
		return nil, err
	}
	for evidenceRows.Next() {
		var prerequisiteID string
		var evidence CharterRuleReviewEvidence
		var ordinal int
		if err := evidenceRows.Scan(
			&prerequisiteID,
			&evidence.SourceUnitID,
			&evidence.Quote,
			&evidence.Start,
			&evidence.End,
			&evidence.QuoteSHA256,
			&evidence.SourceUnitSHA256,
			&evidence.Role,
			&ordinal,
		); err != nil {
			evidenceRows.Close()
			return nil, err
		}
		index, ok := byID[prerequisiteID]
		if !ok {
			continue
		}
		evidence.EvidenceID = fmt.Sprintf(
			"global-health-evidence:%s:%d",
			prerequisiteID,
			ordinal,
		)
		items[index].Evidence = append(
			items[index].Evidence,
			evidence,
		)
	}
	if err := evidenceRows.Err(); err != nil {
		evidenceRows.Close()
		return nil, err
	}
	evidenceRows.Close()
	return items, nil
}
