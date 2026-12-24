package gateway

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"sort"
	"strings"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5"
)

const eligibilityAdvisoryApprovedReviewNote = "审核员已确认提醒条件、专业范围及政策依据与当前审核快照一致。"

func normalizeCharterEligibilityAdvisoryReviewInput(
	input CharterEligibilityAdvisoryReviewInput,
) (CharterEligibilityAdvisoryReviewInput, error) {
	input.BatchID = strings.TrimSpace(input.BatchID)
	input.DocID = strings.TrimSpace(input.DocID)
	input.AdvisoryID = strings.TrimSpace(input.AdvisoryID)
	input.Decision = strings.ToUpper(strings.TrimSpace(input.Decision))
	input.ReviewNote = strings.TrimSpace(input.ReviewNote)
	input.IdempotencyKey = strings.TrimSpace(input.IdempotencyKey)
	if input.BatchID == "" || input.DocID == "" ||
		input.AdvisoryID == "" ||
		input.IdempotencyKey == "" ||
		(input.Decision != "APPROVED" &&
			input.Decision != "REJECTED" &&
			input.Decision != "IGNORED") {
		return CharterEligibilityAdvisoryReviewInput{}, ErrAdminConflict
	}
	if input.ReviewNote == "" {
		if input.Decision != "APPROVED" {
			return CharterEligibilityAdvisoryReviewInput{}, ErrAdminConflict
		}
		input.ReviewNote = eligibilityAdvisoryApprovedReviewNote
	}
	return input, nil
}

type CharterRuleSourceUnitDispositionInput struct {
	BatchID            string
	DocID              string
	UnitID             string
	Disposition        string
	ReasonCode         string
	Rationale          string
	AffectedMajorNames []string
	IdempotencyKey     string
}

func normalizeCharterRuleSourceUnitDispositionInput(
	input CharterRuleSourceUnitDispositionInput,
) (CharterRuleSourceUnitDispositionInput, error) {
	input.BatchID = strings.TrimSpace(input.BatchID)
	input.DocID = strings.TrimSpace(input.DocID)
	input.UnitID = strings.TrimSpace(input.UnitID)
	input.Disposition = strings.TrimSpace(input.Disposition)
	input.ReasonCode = strings.TrimSpace(input.ReasonCode)
	input.Rationale = strings.TrimSpace(input.Rationale)
	input.IdempotencyKey = strings.TrimSpace(input.IdempotencyKey)
	if input.BatchID == "" ||
		input.DocID == "" ||
		input.UnitID == "" ||
		input.IdempotencyKey == "" ||
		input.Rationale == "" {
		return CharterRuleSourceUnitDispositionInput{}, ErrAdminConflict
	}
	switch input.Disposition {
	case "NO_RULE_EXPLAINED", "OUT_OF_V1_SCOPE":
		input.ReasonCode = ""
		input.AffectedMajorNames = nil
	case "MANUAL_EXCLUSION":
		switch input.ReasonCode {
		case "PROFILE_FIELD_UNSUPPORTED",
			"PLAN_MAJOR_NOT_OFFERED":
		default:
			return CharterRuleSourceUnitDispositionInput{}, ErrAdminConflict
		}
		names := make([]string, 0, len(input.AffectedMajorNames))
		seen := map[string]bool{}
		for _, name := range input.AffectedMajorNames {
			name = strings.TrimSpace(name)
			if name == "" || seen[name] {
				continue
			}
			seen[name] = true
			names = append(names, name)
		}
		if len(names) == 0 {
			return CharterRuleSourceUnitDispositionInput{}, ErrAdminConflict
		}
		input.AffectedMajorNames = names
	default:
		return CharterRuleSourceUnitDispositionInput{}, ErrAdminConflict
	}
	return input, nil
}

func validateCharterRuleSourceUnitDispositionTransition(
	current string,
	desired string,
) error {
	if current == "RULE" {
		return ErrAdminConflict
	}
	if (desired == "MANUAL_EXCLUSION" ||
		desired == "OUT_OF_V1_SCOPE") &&
		current != "UNSUPPORTED" {
		return ErrAdminConflict
	}
	return nil
}

type manualExclusionOffer struct {
	Province        string `json:"province"`
	ApplicationYear int    `json:"application_year"`
	Category        string `json:"category"`
	Batch           string `json:"batch"`
	MajorGroup      string `json:"major_group"`
	MajorCode       string `json:"major_code"`
	MajorName       string `json:"major_name"`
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
	normalized, err := normalizeCharterRuleSourceUnitDispositionInput(
		input,
	)
	if err != nil {
		return CharterRuleReview{}, err
	}
	input = normalized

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
		var promptVersion, schemaVersion, batchExtractionVersion string
		if err := tx.QueryRow(ctx, `
			SELECT batch.prompt_template_version,
			       batch.response_schema_version,
			       COALESCE(policy.extraction_version, '')
			FROM rule_extraction_batch batch
			LEFT JOIN charter_rule_extraction_rollout_policy policy
			  ON policy.policy_version = batch.rollout_policy_version
			WHERE batch.batch_id = $1::uuid`,
			input.BatchID,
		).Scan(
			&promptVersion,
			&schemaVersion,
			&batchExtractionVersion,
		); err != nil {
			return CharterRuleReview{}, err
		}
		if batchExtractionVersion != "" {
			extractionVersion = batchExtractionVersion
		} else {
			extractionVersion = sourceUnitExtractionVersion
		}
	} else if err != nil {
		return CharterRuleReview{}, err
	} else {
		if err := validateCharterRuleSourceUnitDispositionTransition(
			currentDisposition,
			input.Disposition,
		); err != nil {
			return CharterRuleReview{}, err
		}
		revision++
	}

	affectedOffers := []manualExclusionOffer{}
	if input.Disposition == "MANUAL_EXCLUSION" {
		affectedOffers, err = compileManualExclusionOffers(
			ctx,
			tx,
			input,
		)
		if err != nil {
			return CharterRuleReview{}, err
		}
		var sourceSnapshot, textSHA256 string
		if err := tx.QueryRow(ctx, `
			SELECT batch.source_snapshot_sha256, unit.text_sha256
			FROM rule_extraction_batch batch
			JOIN rule_source_unit unit
			  ON unit.batch_id = batch.batch_id
			WHERE batch.batch_id = $1::uuid
			  AND unit.unit_id = $2`,
			input.BatchID,
			input.UnitID,
		).Scan(&sourceSnapshot, &textSHA256); err != nil {
			return CharterRuleReview{}, err
		}
		offersJSON, err := json.Marshal(affectedOffers)
		if err != nil {
			return CharterRuleReview{}, err
		}
		dependencySHA256, err := charterCanonicalSHA256(map[string]any{
			"source_snapshot_sha256": sourceSnapshot,
			"unit_text_sha256":       textSHA256,
			"reason_code":            input.ReasonCode,
			"affected_major_names":   input.AffectedMajorNames,
			"affected_offers":        affectedOffers,
		})
		if err != nil {
			return CharterRuleReview{}, err
		}
		if _, err := tx.Exec(ctx, `
			INSERT INTO rule_source_unit_exception_resolution (
				resolution_id, batch_id, unit_id, revision_id, reason_code,
				review_note, affected_major_names, affected_offers,
				source_snapshot_sha256, unit_text_sha256,
				dependency_sha256, reviewed_by, idempotency_key
			) VALUES (
				gen_random_uuid(), $1::uuid, $2, $3::uuid, $4, $5,
				$6, $7::jsonb, $8, $9, $10, $11, $12
			)
			ON CONFLICT (batch_id, unit_id, idempotency_key) DO NOTHING`,
			input.BatchID,
			input.UnitID,
			strings.TrimPrefix(input.DocID, "charter:"),
			input.ReasonCode,
			input.Rationale,
			input.AffectedMajorNames,
			string(offersJSON),
			sourceSnapshot,
			textSHA256,
			dependencySHA256,
			accountID,
			input.IdempotencyKey,
		); err != nil {
			return CharterRuleReview{}, err
		}
	}

	if _, err := tx.Exec(ctx, `
		INSERT INTO rule_source_unit_disposition_revision (
			batch_id, unit_id, revision, disposition, disposition_source,
			rationale, decided_by, decided_at, extraction_version,
			failure_code, failure_message, attempt_count, split_depth
		) VALUES (
			$1::uuid, $2, $3, $4, 'MANUAL_REVIEW',
			$5, $6, clock_timestamp(), $7, '', '', 0, 0
		)`,
		input.BatchID,
		input.UnitID,
		revision,
		input.Disposition,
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
			$1::uuid, $2, $3, 'MANUAL_REVIEW',
			$4, $5, clock_timestamp(), $6, '', '', 0, 0, $7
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
		input.Disposition,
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

func (p *PostgresAdmin) ReviewCharterEligibilityAdvisory(
	ctx context.Context,
	accountID string,
	input CharterEligibilityAdvisoryReviewInput,
) (CharterEligibilityAdvisoryReviewResult, error) {
	if err := p.RequireRole(ctx, accountID, "RULE_REVIEWER"); err != nil {
		return CharterEligibilityAdvisoryReviewResult{}, err
	}
	input, err := normalizeCharterEligibilityAdvisoryReviewInput(input)
	if err != nil {
		return CharterEligibilityAdvisoryReviewResult{}, ErrAdminConflict
	}
	tx, err := p.pool.Begin(ctx)
	if err != nil {
		return CharterEligibilityAdvisoryReviewResult{}, err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	var status, contentSHA256 string
	var reviewedBy, reviewedAt, reviewNote string
	if err := tx.QueryRow(ctx, `
		SELECT review_status, content_sha256,
		       COALESCE(reviewed_by, ''),
		       COALESCE(
		           to_char(reviewed_at, 'YYYY-MM-DD"T"HH24:MI:SS.MS OF'),
		           ''
		       ),
		       review_note
		FROM eligibility_advisory
		WHERE advisory_id = $1::uuid
		  AND batch_id = $2::uuid
		  AND doc_id = $3
		FOR UPDATE`,
		input.AdvisoryID,
		input.BatchID,
		input.DocID,
	).Scan(
		&status,
		&contentSHA256,
		&reviewedBy,
		&reviewedAt,
		&reviewNote,
	); errors.Is(err, pgx.ErrNoRows) {
		return CharterEligibilityAdvisoryReviewResult{}, ErrAdminNotFound
	} else if err != nil {
		return CharterEligibilityAdvisoryReviewResult{}, err
	}
	var existingDecision, existingNote, existingSHA string
	err = tx.QueryRow(ctx, `
		SELECT decision, review_note, content_sha256
		FROM eligibility_advisory_review_event
		WHERE batch_id = $1::uuid
		  AND advisory_id = $2::uuid
		  AND idempotency_key = $3`,
		input.BatchID,
		input.AdvisoryID,
		input.IdempotencyKey,
	).Scan(&existingDecision, &existingNote, &existingSHA)
	if err == nil {
		if existingDecision != input.Decision ||
			existingNote != input.ReviewNote ||
			existingSHA != contentSHA256 {
			return CharterEligibilityAdvisoryReviewResult{}, ErrAdminConflict
		}
		if err := tx.Commit(ctx); err != nil {
			return CharterEligibilityAdvisoryReviewResult{}, err
		}
		return CharterEligibilityAdvisoryReviewResult{
			AdvisoryID:   input.AdvisoryID,
			ReviewStatus: status,
			ReviewedBy:   reviewedBy,
			ReviewedAt:   reviewedAt,
			ReviewNote:   reviewNote,
		}, nil
	}
	if !errors.Is(err, pgx.ErrNoRows) {
		return CharterEligibilityAdvisoryReviewResult{}, err
	}
	advisory, err := loadCharterAdvisoryForResolution(
		ctx,
		tx,
		input.BatchID,
		input.DocID,
		input.AdvisoryID,
	)
	if err != nil {
		return CharterEligibilityAdvisoryReviewResult{}, err
	}
	reclassifyingApproved := false
	if status != "PENDING" {
		if status != "APPROVED" || input.Decision != "IGNORED" {
			return CharterEligibilityAdvisoryReviewResult{}, ErrAdminConflict
		}
		allowed, err := canIgnoreApprovedUnboundBroadAdvisory(
			ctx,
			tx,
			input.BatchID,
			input.DocID,
			advisory,
		)
		if err != nil {
			return CharterEligibilityAdvisoryReviewResult{}, err
		}
		if !allowed {
			return CharterEligibilityAdvisoryReviewResult{}, ErrAdminConflict
		}
		reclassifyingApproved = true
	}
	hasOpenCase, err := hasOpenAdvisoryResolutionCase(
		ctx,
		tx,
		input.AdvisoryID,
	)
	if err != nil {
		return CharterEligibilityAdvisoryReviewResult{}, err
	}
	if hasOpenCase && !reclassifyingApproved {
		return CharterEligibilityAdvisoryReviewResult{}, ErrAdminConflict
	}
	if advisory.PolicyReferenceError != "" &&
		input.Decision != "IGNORED" {
		return CharterEligibilityAdvisoryReviewResult{}, ErrAdminPolicyReferenceUnresolved
	}
	policyReferences := advisory.PolicyReferences
	if _, err := tx.Exec(ctx, `
		INSERT INTO eligibility_advisory_review_event (
			review_event_id, batch_id, advisory_id, decision,
			review_note, reviewed_by, content_sha256, idempotency_key
		) VALUES (
			$1::uuid, $2::uuid, $3::uuid, $4, $5, $6, $7, $8
		)`,
		uuid.NewString(),
		input.BatchID,
		input.AdvisoryID,
		input.Decision,
		input.ReviewNote,
		accountID,
		contentSHA256,
		input.IdempotencyKey,
	); err != nil {
		return CharterEligibilityAdvisoryReviewResult{}, err
	}
	if input.Decision == "APPROVED" {
		for _, reference := range policyReferences {
			if reference.ReviewStatus == "APPROVED" {
				continue
			}
			if _, err := tx.Exec(ctx, `
				INSERT INTO eligibility_advisory_policy_reference (
					policy_reference_id, advisory_id, policy_identity_id,
					policy_revision_id, policy_clause_id, match_method,
					review_status, reviewed_by, reviewed_at,
					revision_sha256, clause_sha256
				) VALUES (
					$1::uuid, $2::uuid, $3, $4, $5, $6,
					'APPROVED', $7, clock_timestamp(), $8, $9
				)
				ON CONFLICT (advisory_id, policy_clause_id) DO UPDATE SET
					match_method = EXCLUDED.match_method,
					review_status = EXCLUDED.review_status,
					reviewed_by = EXCLUDED.reviewed_by,
					reviewed_at = EXCLUDED.reviewed_at,
					revision_sha256 = EXCLUDED.revision_sha256,
					clause_sha256 = EXCLUDED.clause_sha256`,
				uuid.NewString(),
				input.AdvisoryID,
				reference.PolicyIdentityID,
				reference.RevisionID,
				reference.ClauseID,
				reference.MatchMethod,
				accountID,
				reference.RevisionSHA256,
				reference.ClauseSHA256,
			); err != nil {
				return CharterEligibilityAdvisoryReviewResult{}, err
			}
		}
	}
	if err := tx.QueryRow(ctx, `
		UPDATE eligibility_advisory
		SET review_status = $2,
		    reviewed_by = $3,
		    reviewed_at = clock_timestamp(),
		    review_note = $4
		WHERE advisory_id = $1::uuid
		RETURNING COALESCE(
		    to_char(reviewed_at, 'YYYY-MM-DD"T"HH24:MI:SS.MS OF'),
		    ''
		)`,
		input.AdvisoryID,
		input.Decision,
		accountID,
		input.ReviewNote,
	).Scan(&reviewedAt); err != nil {
		return CharterEligibilityAdvisoryReviewResult{}, err
	}
	if reclassifyingApproved {
		if err := closePlanBindingResolutionCasesAfterAdvisoryIgnored(
			ctx,
			tx,
			accountID,
			input.BatchID,
			input.DocID,
			input.AdvisoryID,
			input.ReviewNote,
			input.IdempotencyKey,
		); err != nil {
			return CharterEligibilityAdvisoryReviewResult{}, err
		}
	}
	if err := tx.Commit(ctx); err != nil {
		return CharterEligibilityAdvisoryReviewResult{}, err
	}
	return CharterEligibilityAdvisoryReviewResult{
		AdvisoryID:   input.AdvisoryID,
		ReviewStatus: input.Decision,
		ReviewedBy:   accountID,
		ReviewedAt:   reviewedAt,
		ReviewNote:   input.ReviewNote,
	}, nil
}

func compileManualExclusionOffers(
	ctx context.Context,
	tx pgx.Tx,
	input CharterRuleSourceUnitDispositionInput,
) ([]manualExclusionOffer, error) {
	revisionID := strings.TrimPrefix(input.DocID, "charter:")
	var universityID int64
	var applicationYear int
	var provinces, categories, batches []string
	if err := tx.QueryRow(ctx, `
		SELECT university_id, application_year, provinces, categories, batches
		FROM charter_revision
		WHERE revision_id = $1::uuid`,
		revisionID,
	).Scan(
		&universityID,
		&applicationYear,
		&provinces,
		&categories,
		&batches,
	); errors.Is(err, pgx.ErrNoRows) {
		return nil, ErrAdminNotFound
	} else if err != nil {
		return nil, err
	}
	rows, err := tx.Query(ctx, `
		SELECT province, year, category, batch, major_group,
		       major_code, major_name
		FROM enrollment_plan
		WHERE university_id = $1
		  AND year = $2
		  AND province = ANY($3::text[])
		  AND category = ANY($4::text[])
		  AND batch = ANY($5::text[])`,
		universityID,
		applicationYear,
		provinces,
		categories,
		batches,
	)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	wanted := make(map[string]bool, len(input.AffectedMajorNames))
	for _, name := range input.AffectedMajorNames {
		wanted[normalizedCharterRuleSetMajorName(name)] = true
	}
	offers := []manualExclusionOffer{}
	for rows.Next() {
		var offer manualExclusionOffer
		if err := rows.Scan(
			&offer.Province,
			&offer.ApplicationYear,
			&offer.Category,
			&offer.Batch,
			&offer.MajorGroup,
			&offer.MajorCode,
			&offer.MajorName,
		); err != nil {
			return nil, err
		}
		normalizedName := normalizedCharterRuleSetMajorName(offer.MajorName)
		matched := wanted[normalizedName]
		if matched {
			offers = append(offers, offer)
		}
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	sort.Slice(offers, func(i, j int) bool {
		left, right := offers[i], offers[j]
		return left.Province+"\x00"+left.Category+"\x00"+
			left.Batch+"\x00"+left.MajorGroup+"\x00"+left.MajorCode <
			right.Province+"\x00"+right.Category+"\x00"+
				right.Batch+"\x00"+right.MajorGroup+"\x00"+right.MajorCode
	})
	return offers, nil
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
		"total_units":                     totalUnits,
		"hard_cue_units":                  hardCueUnits,
		"disposed_units":                  disposedUnits,
		"unresolved_units":                totalUnits - disposedUnits,
		"unresolved_zero_candidate_units": unresolvedZeroCandidate,
	}
	ledgerSHA256, err := charterCanonicalSHA256(map[string]any{
		"unit_snapshot_sha256":       unitSnapshotSHA256,
		"hard_cue_inventory_version": hardCueVersion,
		"summary":                    summary,
		"units":                      ledgerUnits,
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
		    out_of_v1_scope_units = $10,
		    unsupported_units = $11,
		    no_rule_explained_units = $12,
		    manual_exclusion_units = $13,
		    candidate_count = $14,
		    ledger_sha256 = $15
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
		counts["OUT_OF_V1_SCOPE"],
		counts["UNSUPPORTED"],
		counts["NO_RULE_EXPLAINED"],
		counts["MANUAL_EXCLUSION"],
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
