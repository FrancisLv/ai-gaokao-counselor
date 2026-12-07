package gateway

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"strings"

	"github.com/jackc/pgx/v5"
)

type CharterRuleSourceUnitDispositionInput struct {
	BatchID       string
	DocID         string
	UnitID        string
	Disposition   string
	Rationale     string
	IdempotencyKey string
}

type charterCoverageLedgerUnit struct {
	UnitID       string
	Disposition  string
	CandidateIDs []string
	HardCue      bool
}

func (p *PostgresAdmin) SetCharterRuleSourceUnitDisposition(
	ctx context.Context,
	accountID string,
	input CharterRuleSourceUnitDispositionInput,
) (CharterRuleReview, error) {
	if err := p.RequireRole(ctx, accountID, "RULE_REVIEWER"); err != nil {
		return CharterRuleReview{}, err
	}
	input.BatchID = strings.TrimSpace(input.BatchID)
	input.DocID = strings.TrimSpace(input.DocID)
	input.UnitID = strings.TrimSpace(input.UnitID)
	input.Disposition = strings.TrimSpace(input.Disposition)
	input.Rationale = strings.TrimSpace(input.Rationale)
	input.IdempotencyKey = strings.TrimSpace(input.IdempotencyKey)
	if input.BatchID == "" ||
		input.DocID == "" ||
		input.UnitID == "" ||
		input.IdempotencyKey == "" {
		return CharterRuleReview{}, ErrAdminConflict
	}
	if input.Disposition != "NO_RULE_EXPLAINED" {
		return CharterRuleReview{}, ErrAdminConflict
	}
	if input.Rationale == "" {
		return CharterRuleReview{}, ErrAdminConflict
	}

	tx, err := p.pool.Begin(ctx)
	if err != nil {
		return CharterRuleReview{}, err
	}
	defer func() { _ = tx.Rollback(ctx) }()

	var unitExists int
	if err := tx.QueryRow(ctx, `
		SELECT 1
		FROM rule_source_unit
		WHERE batch_id = $1::uuid AND doc_id = $2 AND unit_id = $3
		FOR UPDATE`,
		input.BatchID, input.DocID, input.UnitID,
	).Scan(&unitExists); errors.Is(err, pgx.ErrNoRows) {
		return CharterRuleReview{}, ErrAdminNotFound
	} else if err != nil {
		return CharterRuleReview{}, err
	}

	var revision int
	var extractionVersion string
	var currentDisposition string
	err = tx.QueryRow(ctx, `
		SELECT revision, extraction_version, disposition
		FROM rule_source_unit_disposition
		WHERE batch_id = $1::uuid AND unit_id = $2
		FOR UPDATE`,
		input.BatchID, input.UnitID,
	).Scan(&revision, &extractionVersion, &currentDisposition)
	if errors.Is(err, pgx.ErrNoRows) {
		revision = 1
		var promptVersion, schemaVersion string
		if err := tx.QueryRow(ctx, `
			SELECT prompt_template_version, response_schema_version
			FROM rule_extraction_batch
			WHERE batch_id = $1::uuid`,
			input.BatchID,
		).Scan(&promptVersion, &schemaVersion); err != nil {
			return CharterRuleReview{}, err
		}
		extractionVersion = "source-unit-v1"
	} else if err != nil {
		return CharterRuleReview{}, err
	} else {
		if currentDisposition == "RULE" {
			return CharterRuleReview{}, ErrAdminConflict
		}
		revision++
	}

	if _, err := tx.Exec(ctx, `
		INSERT INTO rule_source_unit_disposition_revision (
			batch_id, unit_id, revision, disposition, disposition_source,
			rationale, decided_by, decided_at, extraction_version,
			failure_code, failure_message, attempt_count, split_depth
		) VALUES (
			$1::uuid, $2, $3, 'NO_RULE_EXPLAINED', 'MANUAL_REVIEW',
			$4, $5, clock_timestamp(), $6, '', '', 0, 0
		)`,
		input.BatchID,
		input.UnitID,
		revision,
		input.Rationale,
		accountID,
		extractionVersion,
	); err != nil {
		return CharterRuleReview{}, err
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO rule_source_unit_disposition (
			batch_id, unit_id, disposition, disposition_source,
			rationale, decided_by, decided_at, extraction_version,
			failure_code, failure_message, attempt_count, split_depth,
			revision
		) VALUES (
			$1::uuid, $2, 'NO_RULE_EXPLAINED', 'MANUAL_REVIEW',
			$3, $4, clock_timestamp(), $5, '', '', 0, 0, $6
		)
		ON CONFLICT (batch_id, unit_id) DO UPDATE SET
			disposition = EXCLUDED.disposition,
			disposition_source = EXCLUDED.disposition_source,
			rationale = EXCLUDED.rationale,
			decided_by = EXCLUDED.decided_by,
			decided_at = clock_timestamp(),
			extraction_version = EXCLUDED.extraction_version,
			failure_code = '',
			failure_message = '',
			attempt_count = 0,
			split_depth = 0,
			revision = EXCLUDED.revision`,
		input.BatchID,
		input.UnitID,
		input.Rationale,
		accountID,
		extractionVersion,
		revision,
	); err != nil {
		return CharterRuleReview{}, err
	}
	if err := recomputeCharterCoverageAfterManualDisposition(
		ctx,
		tx,
		input.BatchID,
		input.DocID,
	); err != nil {
		return CharterRuleReview{}, err
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO rule_extraction_document_review (batch_id, doc_id, status)
		VALUES ($1::uuid, $2, 'IN_REVIEW')
		ON CONFLICT (batch_id, doc_id) DO UPDATE SET
			status = 'IN_REVIEW',
			completed_by = NULL,
			completed_at = NULL,
			updated_at = clock_timestamp()`,
		input.BatchID,
		input.DocID,
	); err != nil {
		return CharterRuleReview{}, err
	}
	if err := tx.Commit(ctx); err != nil {
		return CharterRuleReview{}, err
	}
	return p.GetCharterRuleReview(
		ctx,
		accountID,
		input.BatchID,
		input.DocID,
	)
}

func recomputeCharterCoverageAfterManualDisposition(
	ctx context.Context,
	tx pgx.Tx,
	batchID string,
	docID string,
) error {
	var unitSnapshotSHA256, hardCueVersion string
	if err := tx.QueryRow(ctx, `
		SELECT unit_snapshot_sha256, hard_cue_inventory_version
		FROM rule_extraction_coverage
		WHERE batch_id = $1::uuid AND doc_id = $2
		FOR UPDATE`,
		batchID,
		docID,
	).Scan(&unitSnapshotSHA256, &hardCueVersion); errors.Is(err, pgx.ErrNoRows) {
		return ErrAdminConflict
	} else if err != nil {
		return err
	}

	rows, err := tx.Query(ctx, `
		SELECT unit.unit_id, unit.hard_cue,
		       COALESCE(disposition.disposition, ''),
		       COALESCE(mapped.candidate_ids, ARRAY[]::text[])
		FROM rule_source_unit unit
		LEFT JOIN rule_source_unit_disposition disposition
		  ON disposition.batch_id = unit.batch_id
		 AND disposition.unit_id = unit.unit_id
		LEFT JOIN LATERAL (
			SELECT array_agg(candidate_id::text ORDER BY candidate_id::text)
			       AS candidate_ids
			FROM rule_source_unit_candidate candidate
			WHERE candidate.batch_id = unit.batch_id
			  AND candidate.unit_id = unit.unit_id
			  AND candidate.active
		) mapped ON TRUE
		WHERE unit.batch_id = $1::uuid AND unit.doc_id = $2
		ORDER BY unit.ordinal`,
		batchID,
		docID,
	)
	if err != nil {
		return err
	}
	units := []charterCoverageLedgerUnit{}
	for rows.Next() {
		var unit charterCoverageLedgerUnit
		if err := rows.Scan(
			&unit.UnitID,
			&unit.HardCue,
			&unit.Disposition,
			&unit.CandidateIDs,
		); err != nil {
			rows.Close()
			return err
		}
		units = append(units, unit)
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		return err
	}
	rows.Close()
	if len(units) == 0 {
		return ErrAdminConflict
	}
	counts := map[string]int{}
	hardCueUnits := 0
	disposedUnits := 0
	unresolvedZeroCandidate := 0
	candidateSet := map[string]struct{}{}
	for _, unit := range units {
		if unit.HardCue {
			hardCueUnits++
		}
		if unit.Disposition != "" {
			disposedUnits++
			counts[unit.Disposition]++
		} else if len(unit.CandidateIDs) == 0 {
			unresolvedZeroCandidate++
		}
		for _, candidateID := range unit.CandidateIDs {
			candidateSet[candidateID] = struct{}{}
		}
	}
	totalUnits := len(units)
	ledgerUnits := make([]map[string]any, 0, len(units))
	for _, unit := range units {
		ledgerUnits = append(ledgerUnits, map[string]any{
			"unit_id":       unit.UnitID,
			"disposition":   unit.Disposition,
			"candidate_ids": unit.CandidateIDs,
		})
	}
	summary := map[string]any{
		"total_units":                   totalUnits,
		"hard_cue_units":                hardCueUnits,
		"disposed_units":                disposedUnits,
		"unresolved_units":              totalUnits - disposedUnits,
		"unresolved_zero_candidate_units": unresolvedZeroCandidate,
	}
	ledgerSHA256, err := charterCanonicalSHA256(map[string]any{
		"unit_snapshot_sha256":         unitSnapshotSHA256,
		"hard_cue_inventory_version":   hardCueVersion,
		"summary":                      summary,
		"units":                        ledgerUnits,
	})
	if err != nil {
		return err
	}
	_, err = tx.Exec(ctx, `
		UPDATE rule_extraction_coverage
		SET hard_cue_units = $3,
		    disposed_units = $4,
		    unresolved_units = $5,
		    unresolved_zero_candidate_units = $6,
		    rule_units = $7,
		    advisory_units = $8,
		    not_relevant_units = $9,
		    unsupported_units = $10,
		    no_rule_explained_units = $11,
		    candidate_count = $12,
		    ledger_sha256 = $13
		WHERE batch_id = $1::uuid AND doc_id = $2`,
		batchID,
		docID,
		hardCueUnits,
		disposedUnits,
		totalUnits-disposedUnits,
		unresolvedZeroCandidate,
		counts["RULE"],
		counts["ADVISORY"],
		counts["NOT_RELEVANT"],
		counts["UNSUPPORTED"],
		counts["NO_RULE_EXPLAINED"],
		len(candidateSet),
		ledgerSHA256,
	)
	return err
}

func charterCanonicalSHA256(value any) (string, error) {
	var buffer bytes.Buffer
	encoder := json.NewEncoder(&buffer)
	encoder.SetEscapeHTML(false)
	if err := encoder.Encode(value); err != nil {
		return "", err
	}
	payload := bytes.TrimSuffix(buffer.Bytes(), []byte{'\n'})
	sum := sha256.Sum256(payload)
	return hex.EncodeToString(sum[:]), nil
}
