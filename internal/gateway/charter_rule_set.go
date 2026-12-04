package gateway

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"sort"
	"strings"
	"time"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5"
)

type CharterRuleSetStore interface {
	ListAvailableCharterRuleProvinces(
		context.Context,
		string,
		string,
		string,
	) ([]string, error)
	GetLatestCharterRuleSet(
		context.Context,
		string,
		string,
		string,
	) (*CharterRuleSet, error)
	ApproveCharterRuleSet(
		context.Context,
		string,
		CharterRuleSetApprovalInput,
	) (CharterRuleSet, error)
}

type CharterRuleSet struct {
	RuleSetID         string    `json:"rule_set_id"`
	BatchID           string    `json:"batch_id"`
	DocID             string    `json:"doc_id"`
	Revision          int       `json:"revision"`
	Status            string    `json:"status"`
	SelectedProvinces []string  `json:"selected_provinces"`
	RuleCount         int       `json:"rule_count"`
	RulesSHA256       string    `json:"rules_sha256"`
	ApprovedBy        string    `json:"approved_by"`
	ApprovedAt        time.Time `json:"approved_at"`
	ErrorMessage      string    `json:"error_message"`
}

type CharterRuleSetApprovalInput struct {
	BatchID           string
	DocID             string
	SelectedProvinces []string
}

type charterRuleCandidate struct {
	CandidateID    string
	CompileStatus  string
	RequiresManual bool
	RuleTemplateID string
	NormalizedRule string
}

func (p *PostgresAdmin) ListAvailableCharterRuleProvinces(
	ctx context.Context,
	accountID string,
	batchID string,
	docID string,
) ([]string, error) {
	if err := p.RequireRole(ctx, accountID, "RULE_REVIEWER"); err != nil {
		return nil, err
	}
	revisionID, err := charterRuleSetRevisionID(docID)
	if err != nil {
		return nil, ErrAdminConflict
	}
	_ = batchID
	rows, err := p.pool.Query(ctx, `
		SELECT DISTINCT plan.province
		FROM charter_revision revision
		JOIN enrollment_plan plan
		  ON plan.university_id = revision.university_id
		 AND plan.year = revision.application_year
		WHERE revision.revision_id = $1::uuid
		ORDER BY plan.province`,
		revisionID,
	)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	result := []string{}
	for rows.Next() {
		var province string
		if err := rows.Scan(&province); err != nil {
			return nil, err
		}
		result = append(result, province)
	}
	return result, rows.Err()
}

func (p *PostgresAdmin) GetLatestCharterRuleSet(
	ctx context.Context,
	accountID string,
	batchID string,
	docID string,
) (*CharterRuleSet, error) {
	if err := p.RequireRole(ctx, accountID, "RULE_REVIEWER"); err != nil {
		return nil, err
	}
	ruleSet, err := p.loadLatestCharterRuleSet(ctx, batchID, docID)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	return &ruleSet, nil
}

func (p *PostgresAdmin) ApproveCharterRuleSet(
	ctx context.Context,
	accountID string,
	input CharterRuleSetApprovalInput,
) (CharterRuleSet, error) {
	if err := p.RequireRole(ctx, accountID, "RULE_REVIEWER"); err != nil {
		return CharterRuleSet{}, err
	}
	input.BatchID = strings.TrimSpace(input.BatchID)
	input.DocID = strings.TrimSpace(input.DocID)
	input.SelectedProvinces = normalizedRuleSetProvinces(input.SelectedProvinces)
	if input.BatchID == "" || input.DocID == "" ||
		len(input.SelectedProvinces) == 0 {
		return CharterRuleSet{}, ErrAdminConflict
	}
	revisionID, err := charterRuleSetRevisionID(input.DocID)
	if err != nil {
		return CharterRuleSet{}, ErrAdminConflict
	}

	tx, err := p.pool.Begin(ctx)
	if err != nil {
		return CharterRuleSet{}, err
	}
	defer func() { _ = tx.Rollback(ctx) }()

	var activeJobs int
	if err := tx.QueryRow(ctx, `
		SELECT COUNT(*)::int
		FROM rule_reextraction_job job
		JOIN rule_extraction_feedback feedback
		  ON feedback.feedback_id = job.feedback_id
		WHERE feedback.batch_id = $1::uuid
		  AND feedback.doc_id = $2
		  AND job.status <> 'SUCCEEDED'`,
		input.BatchID,
		input.DocID,
	).Scan(&activeJobs); err != nil {
		return CharterRuleSet{}, err
	}
	if activeJobs > 0 {
		return CharterRuleSet{}, ErrAdminConflict
	}

	var sourceSnapshot string
	if err := tx.QueryRow(ctx, `
		SELECT batch.source_snapshot_sha256
		FROM charter_revision revision
		JOIN rule_extraction_batch batch ON batch.batch_id = $2::uuid
		WHERE revision.revision_id = $1::uuid`,
		revisionID,
		input.BatchID,
	).Scan(&sourceSnapshot); errors.Is(err, pgx.ErrNoRows) {
		return CharterRuleSet{}, ErrAdminNotFound
	} else if err != nil {
		return CharterRuleSet{}, err
	}

	available, err := p.ListAvailableCharterRuleProvinces(
		ctx,
		accountID,
		input.BatchID,
		input.DocID,
	)
	if err != nil {
		return CharterRuleSet{}, err
	}
	availableSet := map[string]bool{}
	for _, province := range available {
		availableSet[province] = true
	}
	for _, province := range input.SelectedProvinces {
		if !availableSet[province] {
			return CharterRuleSet{}, ErrAdminConflict
		}
	}

	rows, err := tx.Query(ctx, `
		SELECT candidate.candidate_id::text,
		       candidate.compile_status,
		       candidate.requires_manual_review,
		       COALESCE(candidate.rule_template_id, ''),
		       COALESCE(candidate.normalized_rule::text, '')
		FROM rule_extraction_candidate candidate
		WHERE candidate.batch_id = $1::uuid
		  AND candidate.doc_id = $2
		  AND candidate.clause_classification = 'HARD_REQUIREMENT'
		  AND candidate.review_status <> 'REJECTED'
		  AND NOT EXISTS (
		      SELECT 1
		      FROM rule_extraction_candidate_revision candidate_revision
		      WHERE candidate_revision.supersedes_candidate_id =
		            candidate.candidate_id
		  )
		ORDER BY candidate.candidate_id
		FOR UPDATE`,
		input.BatchID,
		input.DocID,
	)
	if err != nil {
		return CharterRuleSet{}, err
	}
	candidates := []charterRuleCandidate{}
	for rows.Next() {
		var candidate charterRuleCandidate
		if err := rows.Scan(
			&candidate.CandidateID,
			&candidate.CompileStatus,
			&candidate.RequiresManual,
			&candidate.RuleTemplateID,
			&candidate.NormalizedRule,
		); err != nil {
			rows.Close()
			return CharterRuleSet{}, err
		}
		if candidate.CompileStatus != "PENDING" &&
			candidate.CompileStatus != "VALID" {
			rows.Close()
			return CharterRuleSet{}, ErrAdminConflict
		}
		if candidate.RequiresManual ||
			strings.TrimSpace(candidate.RuleTemplateID) == "" {
			rows.Close()
			return CharterRuleSet{}, ErrAdminConflict
		}
		candidates = append(candidates, candidate)
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		return CharterRuleSet{}, err
	}
	rows.Close()
	if len(candidates) == 0 {
		return CharterRuleSet{}, ErrAdminConflict
	}

	var currentRevision int
	if err := tx.QueryRow(ctx, `
		SELECT COALESCE(MAX(revision), 0)
		FROM charter_rule_set
		WHERE batch_id = $1::uuid AND doc_id = $2`,
		input.BatchID,
		input.DocID,
	).Scan(&currentRevision); err != nil {
		return CharterRuleSet{}, err
	}
	ruleSetID := uuid.NewString()
	rulesHash := charterRuleSetHash(candidates, input.SelectedProvinces)
	if _, err := tx.Exec(ctx, `
		UPDATE charter_rule_set
		SET status = 'STALE',
		    updated_at = clock_timestamp()
		WHERE batch_id = $1::uuid
		  AND doc_id = $2
		  AND status <> 'STALE'`,
		input.BatchID,
		input.DocID,
	); err != nil {
		return CharterRuleSet{}, err
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO charter_rule_set (
			rule_set_id, batch_id, doc_id, revision, status,
			selected_provinces, rule_count, rules_sha256,
			source_snapshot_sha256, approved_by
		) VALUES (
			$1::uuid, $2::uuid, $3, $4, 'PROJECTING',
			$5, $6, $7, $8, $9
		)`,
		ruleSetID,
		input.BatchID,
		input.DocID,
		currentRevision+1,
		input.SelectedProvinces,
		len(candidates),
		rulesHash,
		sourceSnapshot,
		accountID,
	); err != nil {
		return CharterRuleSet{}, err
	}
	for _, candidate := range candidates {
		if _, err := tx.Exec(ctx, `
			INSERT INTO charter_rule_set_candidate (
				rule_set_id, candidate_id
			) VALUES ($1::uuid, $2::uuid)`,
			ruleSetID,
			candidate.CandidateID,
		); err != nil {
			return CharterRuleSet{}, err
		}
	}
	if _, err := tx.Exec(ctx, `
		UPDATE rule_extraction_candidate
		SET review_status = 'APPROVED',
		    reviewed_by = $3,
		    reviewed_at = clock_timestamp()
		WHERE batch_id = $1::uuid
		  AND doc_id = $2
		  AND candidate_id IN (
		      SELECT candidate_id
		      FROM charter_rule_set_candidate
		      WHERE rule_set_id = $4::uuid
		  )`,
		input.BatchID,
		input.DocID,
		accountID,
		ruleSetID,
	); err != nil {
		return CharterRuleSet{}, err
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO charter_rule_projection_job (rule_set_id)
		VALUES ($1::uuid)`,
		ruleSetID,
	); err != nil {
		return CharterRuleSet{}, err
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO rule_extraction_document_review (
			batch_id, doc_id, status, completed_by, completed_at
		) VALUES (
			$1::uuid, $2, 'COMPLETED', $3, clock_timestamp()
		)
		ON CONFLICT (batch_id, doc_id) DO UPDATE SET
			status = 'COMPLETED',
			completed_by = EXCLUDED.completed_by,
			completed_at = clock_timestamp(),
			updated_at = clock_timestamp()`,
		input.BatchID,
		input.DocID,
		accountID,
	); err != nil {
		return CharterRuleSet{}, err
	}
	if err := tx.Commit(ctx); err != nil {
		return CharterRuleSet{}, err
	}
	ruleSet, err := p.loadLatestCharterRuleSet(ctx, input.BatchID, input.DocID)
	if err != nil {
		return CharterRuleSet{}, err
	}
	return ruleSet, nil
}

func (p *PostgresAdmin) loadLatestCharterRuleSet(
	ctx context.Context,
	batchID string,
	docID string,
) (CharterRuleSet, error) {
	var item CharterRuleSet
	err := p.pool.QueryRow(ctx, `
		SELECT rule_set_id::text, batch_id::text, doc_id, revision,
		       status, selected_provinces, rule_count, rules_sha256,
		       approved_by, approved_at, error_message
		FROM charter_rule_set
		WHERE batch_id = $1::uuid AND doc_id = $2
		ORDER BY revision DESC
		LIMIT 1`,
		batchID,
		docID,
	).Scan(
		&item.RuleSetID,
		&item.BatchID,
		&item.DocID,
		&item.Revision,
		&item.Status,
		&item.SelectedProvinces,
		&item.RuleCount,
		&item.RulesSHA256,
		&item.ApprovedBy,
		&item.ApprovedAt,
		&item.ErrorMessage,
	)
	return item, err
}

func normalizedRuleSetProvinces(values []string) []string {
	seen := map[string]bool{}
	result := []string{}
	for _, value := range values {
		value = strings.TrimSpace(value)
		if value == "" || seen[value] {
			continue
		}
		seen[value] = true
		result = append(result, value)
	}
	sort.Strings(result)
	return result
}

func charterRuleSetHash(
	candidates []charterRuleCandidate,
	provinces []string,
) string {
	parts := []string{strings.Join(provinces, "\x00")}
	for _, candidate := range candidates {
		parts = append(
			parts,
			candidate.CandidateID+"\x00"+candidate.NormalizedRule,
		)
	}
	digest := sha256.Sum256([]byte(strings.Join(parts, "\x00")))
	return hex.EncodeToString(digest[:])
}

func charterRuleSetRevisionID(docID string) (string, error) {
	const prefix = "charter:"
	docID = strings.TrimSpace(docID)
	if !strings.HasPrefix(docID, prefix) {
		return "", ErrAdminConflict
	}
	value := strings.TrimPrefix(docID, prefix)
	if _, err := uuid.Parse(value); err != nil {
		return "", ErrAdminConflict
	}
	return value, nil
}
