package gateway

import (
	"context"
	"errors"
	"regexp"
	"sort"
	"strings"
	"time"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5"
)

const (
	advisoryResolutionPolicyGovernance = "POLICY_GOVERNANCE"
	advisoryResolutionScopeReextract   = "ADVISORY_SCOPE_REEXTRACTION"
	advisoryResolutionPlanBinding      = "PLAN_BINDING_RESOLUTION"
)

type CharterAdvisoryResolutionCaseInput struct {
	BatchID        string
	DocID          string
	AdvisoryID     string
	CaseKind       string
	ReasonCode     string
	Rationale      string
	IdempotencyKey string
}

type CharterAdvisoryResolutionTransitionInput struct {
	CaseID                   string
	Action                   string
	Note                     string
	ExpectedDependencySHA256 string
	IdempotencyKey           string
}

type CharterPublicationSuspensionInput struct {
	BatchID                  string
	DocID                    string
	Suspended                bool
	Reason                   string
	ExpectedDependencySHA256 string
	IdempotencyKey           string
}

type CharterAdvisoryResolutionEvent struct {
	EventID          string `json:"event_id"`
	EventType        string `json:"event_type"`
	FromStatus       string `json:"from_status"`
	ToStatus         string `json:"to_status"`
	ActorID          string `json:"actor_id"`
	ActorRole        string `json:"actor_role"`
	Note             string `json:"note"`
	DependencySHA256 string `json:"dependency_sha256"`
	CreatedAt        string `json:"created_at"`
}

type CharterAdvisoryResolutionCase struct {
	CaseID           string                           `json:"case_id"`
	BatchID          string                           `json:"batch_id"`
	DocID            string                           `json:"doc_id"`
	CaseKind         string                           `json:"case_kind"`
	Status           string                           `json:"status"`
	ReasonCode       string                           `json:"reason_code"`
	Rationale        string                           `json:"rationale"`
	AdvisoryIDs      []string                         `json:"advisory_ids"`
	SourceUnitIDs    []string                         `json:"source_unit_ids"`
	DependencySHA256 string                           `json:"dependency_sha256"`
	DependencyStale  bool                             `json:"dependency_stale"`
	CreatedBy        string                           `json:"created_by"`
	CreatedAt        string                           `json:"created_at"`
	UpdatedAt        string                           `json:"updated_at"`
	Events           []CharterAdvisoryResolutionEvent `json:"events"`
}

type CharterPublicationSuspension struct {
	BatchID          string `json:"batch_id"`
	DocID            string `json:"doc_id"`
	Active           bool   `json:"active"`
	Reason           string `json:"reason"`
	DependencySHA256 string `json:"dependency_sha256"`
	ChangedBy        string `json:"changed_by"`
	ChangedAt        string `json:"changed_at"`
}

func (p *PostgresAdmin) CreateCharterAdvisoryResolutionCase(
	ctx context.Context,
	accountID string,
	input CharterAdvisoryResolutionCaseInput,
) (CharterAdvisoryResolutionCase, error) {
	if err := p.RequireRole(ctx, accountID, "RULE_REVIEWER"); err != nil {
		return CharterAdvisoryResolutionCase{}, err
	}
	input.BatchID = strings.TrimSpace(input.BatchID)
	input.DocID = strings.TrimSpace(input.DocID)
	input.AdvisoryID = strings.TrimSpace(input.AdvisoryID)
	input.CaseKind = strings.ToUpper(strings.TrimSpace(input.CaseKind))
	input.ReasonCode = strings.ToUpper(strings.TrimSpace(input.ReasonCode))
	input.Rationale = strings.TrimSpace(input.Rationale)
	input.IdempotencyKey = strings.TrimSpace(input.IdempotencyKey)
	if input.BatchID == "" || input.DocID == "" ||
		input.AdvisoryID == "" || input.Rationale == "" ||
		input.IdempotencyKey == "" ||
		(input.CaseKind != advisoryResolutionPolicyGovernance &&
			input.CaseKind != advisoryResolutionScopeReextract &&
			input.CaseKind != advisoryResolutionPlanBinding) {
		return CharterAdvisoryResolutionCase{}, ErrAdminConflict
	}
	tx, err := p.pool.Begin(ctx)
	if err != nil {
		return CharterAdvisoryResolutionCase{}, err
	}
	defer func() { _ = tx.Rollback(ctx) }()

	advisory, err := loadCharterAdvisoryForResolution(
		ctx,
		tx,
		input.BatchID,
		input.DocID,
		input.AdvisoryID,
	)
	if err != nil {
		return CharterAdvisoryResolutionCase{}, err
	}
	switch input.CaseKind {
	case advisoryResolutionPolicyGovernance:
		if advisory.PolicyReferenceError == "" {
			return CharterAdvisoryResolutionCase{}, ErrAdminConflict
		}
	case advisoryResolutionPlanBinding:
		if advisory.ScopeBasis == "POLICY_SCOPED" ||
			len(advisory.MajorNames) == 0 {
			return CharterAdvisoryResolutionCase{}, ErrAdminConflict
		}
	case advisoryResolutionScopeReextract:
		if advisory.SourceUnitID == "" {
			return CharterAdvisoryResolutionCase{}, ErrAdminConflict
		}
	}
	aggregationKey := advisoryResolutionAggregationKey(input, advisory)
	if aggregationKey == "" {
		return CharterAdvisoryResolutionCase{}, ErrAdminConflict
	}
	advisoryDependencySHA256, err := advisoryResolutionDependencySHA256(
		advisory,
	)
	if err != nil {
		return CharterAdvisoryResolutionCase{}, err
	}
	dependencySHA256, err := advisoryResolutionCaseDependencySHA256(
		[]string{advisoryDependencySHA256},
	)
	if err != nil {
		return CharterAdvisoryResolutionCase{}, err
	}

	var existingCaseID, existingStatus, linkedStatus string
	err = tx.QueryRow(ctx, `
		SELECT case_id::text, status
		FROM eligibility_advisory_resolution_case
		WHERE batch_id = $1::uuid
		  AND case_kind = $2
		  AND aggregation_key = $3
		FOR UPDATE`,
		input.BatchID,
		input.CaseKind,
		aggregationKey,
	).Scan(&existingCaseID, &existingStatus)
	if err == nil {
		linkedStatus = existingStatus
		if existingStatus == "RESOLVED" || existingStatus == "UNRESOLVABLE" {
			linkedStatus = "OPEN"
		}
		if _, err := tx.Exec(ctx, `
			INSERT INTO eligibility_advisory_resolution_case_link (
				case_id, advisory_id, source_unit_id
			) VALUES ($1::uuid, $2::uuid, $3)
			ON CONFLICT (case_id, advisory_id) DO NOTHING`,
			existingCaseID,
			input.AdvisoryID,
			advisory.SourceUnitID,
		); err != nil {
			return CharterAdvisoryResolutionCase{}, err
		}
		currentDependencySHA256, err :=
			resolutionCaseCurrentDependencySHA256(
				ctx,
				tx,
				existingCaseID,
				input.BatchID,
				input.DocID,
			)
		if err != nil {
			return CharterAdvisoryResolutionCase{}, err
		}
		if _, err := tx.Exec(ctx, `
			UPDATE eligibility_advisory_resolution_case
			SET status = $2,
			    dependency_sha256 = $3,
			    updated_at = clock_timestamp()
			WHERE case_id = $1::uuid`,
			existingCaseID,
			linkedStatus,
			currentDependencySHA256,
		); err != nil {
			return CharterAdvisoryResolutionCase{}, err
		}
		if err := insertAdvisoryResolutionEvent(
			ctx,
			tx,
			existingCaseID,
			"LINKED",
			existingStatus,
			linkedStatus,
			accountID,
			"RULE_REVIEWER",
			"关联新增受影响资格风险提醒。",
			currentDependencySHA256,
			input.IdempotencyKey,
		); err != nil && !errors.Is(err, pgx.ErrNoRows) {
			return CharterAdvisoryResolutionCase{}, err
		}
		caseValue, err := loadAdvisoryResolutionCase(ctx, tx, existingCaseID)
		if err != nil {
			return CharterAdvisoryResolutionCase{}, err
		}
		if err := tx.Commit(ctx); err != nil {
			return CharterAdvisoryResolutionCase{}, err
		}
		return caseValue, nil
	}
	if !errors.Is(err, pgx.ErrNoRows) {
		return CharterAdvisoryResolutionCase{}, err
	}

	caseID := uuid.NewString()
	if _, err := tx.Exec(ctx, `
		INSERT INTO eligibility_advisory_resolution_case (
			case_id, batch_id, doc_id, case_kind, aggregation_key,
			status, reason_code, rationale, dependency_sha256, created_by
		) VALUES (
			$1::uuid, $2::uuid, $3, $4, $5,
			'OPEN', $6, $7, $8, $9
		)`,
		caseID,
		input.BatchID,
		input.DocID,
		input.CaseKind,
		aggregationKey,
		input.ReasonCode,
		input.Rationale,
		dependencySHA256,
		accountID,
	); err != nil {
		return CharterAdvisoryResolutionCase{}, err
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO eligibility_advisory_resolution_case_link (
			case_id, advisory_id, source_unit_id
		) VALUES ($1::uuid, $2::uuid, $3)`,
		caseID,
		input.AdvisoryID,
		advisory.SourceUnitID,
	); err != nil {
		return CharterAdvisoryResolutionCase{}, err
	}
	if err := insertAdvisoryResolutionEvent(
		ctx,
		tx,
		caseID,
		"CREATED",
		"",
		"OPEN",
		accountID,
		"RULE_REVIEWER",
		input.Rationale,
		dependencySHA256,
		input.IdempotencyKey,
	); err != nil {
		return CharterAdvisoryResolutionCase{}, err
	}
	caseValue, err := loadAdvisoryResolutionCase(ctx, tx, caseID)
	if err != nil {
		return CharterAdvisoryResolutionCase{}, err
	}
	if err := tx.Commit(ctx); err != nil {
		return CharterAdvisoryResolutionCase{}, err
	}
	return caseValue, nil
}

func (p *PostgresAdmin) TransitionCharterAdvisoryResolutionCase(
	ctx context.Context,
	accountID string,
	input CharterAdvisoryResolutionTransitionInput,
) (CharterAdvisoryResolutionCase, error) {
	input.CaseID = strings.TrimSpace(input.CaseID)
	input.Action = strings.ToUpper(strings.TrimSpace(input.Action))
	input.Note = strings.TrimSpace(input.Note)
	input.ExpectedDependencySHA256 = strings.ToLower(
		strings.TrimSpace(input.ExpectedDependencySHA256),
	)
	input.IdempotencyKey = strings.TrimSpace(input.IdempotencyKey)
	requiredRole := "RULE_REVIEWER"
	if input.Action == "START" ||
		input.Action == "RESOLVE" ||
		input.Action == "UNRESOLVABLE" {
		requiredRole = "DATA_GOVERNANCE"
	}
	if err := p.RequireRole(ctx, accountID, requiredRole); err != nil {
		return CharterAdvisoryResolutionCase{}, err
	}
	if input.CaseID == "" || input.Action == "" ||
		input.IdempotencyKey == "" {
		return CharterAdvisoryResolutionCase{}, ErrAdminConflict
	}
	tx, err := p.pool.Begin(ctx)
	if err != nil {
		return CharterAdvisoryResolutionCase{}, err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	var status, batchID, docID, dependencySHA256 string
	if err := tx.QueryRow(ctx, `
		SELECT status, batch_id::text, doc_id, dependency_sha256
		FROM eligibility_advisory_resolution_case
		WHERE case_id = $1::uuid
		FOR UPDATE`,
		input.CaseID,
	).Scan(&status, &batchID, &docID, &dependencySHA256); err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return CharterAdvisoryResolutionCase{}, ErrAdminNotFound
		}
		return CharterAdvisoryResolutionCase{}, err
	}
	var existingEventType string
	err = tx.QueryRow(ctx, `
		SELECT event_type
		FROM eligibility_advisory_resolution_event
		WHERE case_id = $1::uuid AND idempotency_key = $2`,
		input.CaseID,
		input.IdempotencyKey,
	).Scan(&existingEventType)
	if err == nil {
		expectedEventType := map[string]string{
			"START":         "STARTED",
			"RESOLVE":       "RESOLVED",
			"UNRESOLVABLE":  "UNRESOLVABLE",
			"REVIEW_ACCEPT": "REVIEW_ACCEPTED",
			"REOPEN":        "REOPENED",
		}[input.Action]
		if existingEventType != expectedEventType {
			return CharterAdvisoryResolutionCase{}, ErrAdminConflict
		}
		caseValue, err := loadAdvisoryResolutionCase(ctx, tx, input.CaseID)
		if err != nil {
			return CharterAdvisoryResolutionCase{}, err
		}
		if err := tx.Commit(ctx); err != nil {
			return CharterAdvisoryResolutionCase{}, err
		}
		return caseValue, nil
	}
	if !errors.Is(err, pgx.ErrNoRows) {
		return CharterAdvisoryResolutionCase{}, err
	}
	currentDependencySHA256, err := resolutionCaseCurrentDependencySHA256(
		ctx,
		tx,
		input.CaseID,
		batchID,
		docID,
	)
	if err != nil {
		return CharterAdvisoryResolutionCase{}, err
	}
	if currentDependencySHA256 != dependencySHA256 &&
		input.Action != "REOPEN" {
		return CharterAdvisoryResolutionCase{}, ErrAdminConflict
	}
	if input.ExpectedDependencySHA256 != "" &&
		input.ExpectedDependencySHA256 != dependencySHA256 {
		return CharterAdvisoryResolutionCase{}, ErrAdminConflict
	}
	dependencySHA256 = currentDependencySHA256
	eventType, fromStatus, toStatus, err :=
		advisoryResolutionTransition(input.Action, status)
	if err != nil {
		return CharterAdvisoryResolutionCase{}, err
	}
	if (input.Action == "RESOLVE" ||
		input.Action == "UNRESOLVABLE" ||
		input.Action == "REOPEN") &&
		input.Note == "" {
		return CharterAdvisoryResolutionCase{}, ErrAdminConflict
	}
	if input.Action == "RESOLVE" {
		if err := validateAdvisoryResolutionReady(
			ctx,
			tx,
			input.CaseID,
			batchID,
			docID,
		); err != nil {
			return CharterAdvisoryResolutionCase{}, err
		}
	}
	if input.Note == "" {
		input.Note = advisoryResolutionDefaultTransitionNote(input.Action)
	}
	eventID := uuid.NewString()
	if _, err := tx.Exec(ctx, `
		INSERT INTO eligibility_advisory_resolution_event (
			event_id, case_id, event_type, from_status, to_status,
			actor_id, actor_role, note, dependency_sha256, idempotency_key
		) VALUES (
			$1::uuid, $2::uuid, $3, $4, $5,
			$6, $7, $8, $9, $10
		)`,
		eventID,
		input.CaseID,
		eventType,
		fromStatus,
		toStatus,
		accountID,
		requiredRole,
		input.Note,
		dependencySHA256,
		input.IdempotencyKey,
	); err != nil {
		return CharterAdvisoryResolutionCase{}, err
	}
	if _, err := tx.Exec(ctx, `
		UPDATE eligibility_advisory_resolution_case
		SET status = $2,
		    current_event_id = $3::uuid,
		    updated_at = clock_timestamp()
		WHERE case_id = $1::uuid`,
		input.CaseID,
		toStatus,
		eventID,
	); err != nil {
		return CharterAdvisoryResolutionCase{}, err
	}
	caseValue, err := loadAdvisoryResolutionCase(ctx, tx, input.CaseID)
	if err != nil {
		return CharterAdvisoryResolutionCase{}, err
	}
	if err := tx.Commit(ctx); err != nil {
		return CharterAdvisoryResolutionCase{}, err
	}
	return caseValue, nil
}

func (p *PostgresAdmin) SetCharterPublicationSuspension(
	ctx context.Context,
	accountID string,
	input CharterPublicationSuspensionInput,
) (CharterPublicationSuspension, error) {
	if err := p.RequireRole(ctx, accountID, "RULE_REVIEWER"); err != nil {
		return CharterPublicationSuspension{}, err
	}
	input.BatchID = strings.TrimSpace(input.BatchID)
	input.DocID = strings.TrimSpace(input.DocID)
	input.Reason = strings.TrimSpace(input.Reason)
	input.ExpectedDependencySHA256 = strings.ToLower(
		strings.TrimSpace(input.ExpectedDependencySHA256),
	)
	input.IdempotencyKey = strings.TrimSpace(input.IdempotencyKey)
	if input.BatchID == "" || input.DocID == "" ||
		input.Reason == "" || input.IdempotencyKey == "" {
		return CharterPublicationSuspension{}, ErrAdminConflict
	}
	tx, err := p.pool.Begin(ctx)
	if err != nil {
		return CharterPublicationSuspension{}, err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	dependencySHA256, err := charterPublicationDependencySHA256(
		ctx,
		tx,
		input.BatchID,
		input.DocID,
	)
	if err != nil {
		return CharterPublicationSuspension{}, err
	}
	if input.ExpectedDependencySHA256 != "" &&
		input.ExpectedDependencySHA256 != dependencySHA256 {
		return CharterPublicationSuspension{}, ErrAdminConflict
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO charter_publication_suspension (
			batch_id, doc_id, active, reason, dependency_sha256, changed_by
		) VALUES ($1::uuid, $2, $3, $4, $5, $6)
		ON CONFLICT (batch_id, doc_id) DO UPDATE SET
			active = EXCLUDED.active,
			reason = EXCLUDED.reason,
			dependency_sha256 = EXCLUDED.dependency_sha256,
			changed_by = EXCLUDED.changed_by,
			changed_at = clock_timestamp()`,
		input.BatchID,
		input.DocID,
		input.Suspended,
		input.Reason,
		dependencySHA256,
		accountID,
	); err != nil {
		return CharterPublicationSuspension{}, err
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO charter_publication_suspension_event (
			event_id, batch_id, doc_id, suspended, reason,
			actor_id, dependency_sha256, idempotency_key
		) VALUES (
			$1::uuid, $2::uuid, $3, $4, $5, $6, $7, $8
		)`,
		uuid.NewString(),
		input.BatchID,
		input.DocID,
		input.Suspended,
		input.Reason,
		accountID,
		dependencySHA256,
		input.IdempotencyKey,
	); err != nil {
		return CharterPublicationSuspension{}, err
	}
	result, err := loadCharterPublicationSuspension(
		ctx,
		tx,
		input.BatchID,
		input.DocID,
	)
	if err != nil {
		return CharterPublicationSuspension{}, err
	}
	if err := tx.Commit(ctx); err != nil {
		return CharterPublicationSuspension{}, err
	}
	return *result, nil
}

func loadCharterAdvisoryForResolution(
	ctx context.Context,
	querier charterReadinessQuerier,
	batchID, docID, advisoryID string,
) (CharterEligibilityAdvisory, error) {
	advisories, err := loadCharterEligibilityAdvisories(
		ctx,
		querier,
		batchID,
		docID,
	)
	if err != nil {
		return CharterEligibilityAdvisory{}, err
	}
	for _, advisory := range advisories {
		if advisory.AdvisoryID == advisoryID {
			return advisory, nil
		}
	}
	return CharterEligibilityAdvisory{}, ErrAdminNotFound
}

func hasOpenAdvisoryResolutionCase(
	ctx context.Context,
	querier charterReadinessQuerier,
	advisoryID string,
) (bool, error) {
	var exists bool
	err := querier.QueryRow(ctx, `
		SELECT EXISTS (
			SELECT 1
			FROM eligibility_advisory_resolution_case_link link
			JOIN eligibility_advisory_resolution_case resolution
			  ON resolution.case_id = link.case_id
			WHERE link.advisory_id = $1::uuid
			  AND resolution.status <> 'RESOLVED'
		)`,
		advisoryID,
	).Scan(&exists)
	return exists, err
}

func canIgnoreApprovedUnboundBroadAdvisory(
	ctx context.Context,
	querier charterReadinessQuerier,
	batchID, docID string,
	advisory CharterEligibilityAdvisory,
) (bool, error) {
	if advisory.ReviewStatus != "APPROVED" ||
		!eligibilityAdvisoryRequiresPlanBinding(advisory.ScopeBasis) {
		return false, nil
	}
	hasBroadName := false
	for _, name := range advisory.MajorNames {
		if isBroadMajorCategoryName(name) {
			hasBroadName = true
			break
		}
	}
	if !hasBroadName || len(advisory.MajorNames) == 0 {
		return false, nil
	}
	var exactMatches int
	if err := querier.QueryRow(ctx, `
		SELECT count(*)
		FROM rule_extraction_batch_plan batch_plan
		JOIN charter_revision revision
		  ON revision.revision_id = batch_plan.source_revision_id
		JOIN enrollment_plan plan
		  ON plan.university_id = revision.university_id
		 AND plan.year = revision.application_year
		WHERE batch_plan.batch_id = $1::uuid
		  AND 'charter:' || revision.revision_id::text = $2
		  AND plan.plan_program_type = 'NORMAL'
		  AND plan.major_name = ANY($3::text[])`,
		batchID,
		docID,
		advisory.MajorNames,
	).Scan(&exactMatches); err != nil {
		return false, err
	}
	return exactMatches == 0, nil
}

func closePlanBindingResolutionCasesAfterAdvisoryIgnored(
	ctx context.Context,
	tx pgx.Tx,
	accountID, batchID, docID, advisoryID, note, idempotencyKey string,
) error {
	rows, err := tx.Query(ctx, `
		SELECT resolution.case_id::text, resolution.status
		FROM eligibility_advisory_resolution_case resolution
		JOIN eligibility_advisory_resolution_case_link link
		  ON link.case_id = resolution.case_id
		WHERE link.advisory_id = $1::uuid
		  AND resolution.batch_id = $2::uuid
		  AND resolution.doc_id = $3
		  AND resolution.case_kind = $4
		  AND resolution.status <> 'RESOLVED'
		ORDER BY resolution.case_id
		FOR UPDATE OF resolution`,
		advisoryID,
		batchID,
		docID,
		advisoryResolutionPlanBinding,
	)
	if err != nil {
		return err
	}
	type linkedCase struct {
		caseID string
		status string
	}
	cases := []linkedCase{}
	for rows.Next() {
		var item linkedCase
		if err := rows.Scan(&item.caseID, &item.status); err != nil {
			rows.Close()
			return err
		}
		cases = append(cases, item)
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		return err
	}
	rows.Close()
	for _, item := range cases {
		var remaining int
		if err := tx.QueryRow(ctx, `
			SELECT count(*)
			FROM eligibility_advisory_resolution_case_link link
			JOIN eligibility_advisory advisory USING (advisory_id)
			WHERE link.case_id = $1::uuid
			  AND advisory.review_status IN ('PENDING', 'APPROVED')
			  AND advisory.scope_basis NOT IN (
			      'ALL_MAJORS_EXPLICIT',
			      'POLICY_SCOPED'
			  )`,
			item.caseID,
		).Scan(&remaining); err != nil {
			return err
		}
		if remaining > 0 {
			continue
		}
		dependencySHA256, err := resolutionCaseCurrentDependencySHA256(
			ctx,
			tx,
			item.caseID,
			batchID,
			docID,
		)
		if err != nil {
			return err
		}
		eventID := uuid.NewString()
		closeNote := "审核员将宽泛资格提醒改为忽略，自动关闭计划范围核对。"
		if trimmed := strings.TrimSpace(note); trimmed != "" {
			closeNote += " 审核说明：" + trimmed
		}
		if _, err := tx.Exec(ctx, `
			INSERT INTO eligibility_advisory_resolution_event (
				event_id, case_id, event_type, from_status, to_status,
				actor_id, actor_role, note, dependency_sha256,
				idempotency_key
			) VALUES (
				$1::uuid, $2::uuid, 'RESOLVED', $3, 'RESOLVED',
				$4, 'RULE_REVIEWER', $5, $6, $7
			)`,
			eventID,
			item.caseID,
			item.status,
			accountID,
			closeNote,
			dependencySHA256,
			idempotencyKey,
		); err != nil {
			return err
		}
		if _, err := tx.Exec(ctx, `
			UPDATE eligibility_advisory_resolution_case
			SET status = 'RESOLVED',
			    dependency_sha256 = $2,
			    current_event_id = $3::uuid,
			    updated_at = clock_timestamp()
			WHERE case_id = $1::uuid`,
			item.caseID,
			dependencySHA256,
			eventID,
		); err != nil {
			return err
		}
	}
	return nil
}

func advisoryResolutionAggregationKey(
	input CharterAdvisoryResolutionCaseInput,
	advisory CharterEligibilityAdvisory,
) string {
	target := advisory.AdvisoryID
	switch input.CaseKind {
	case advisoryResolutionPolicyGovernance:
		titles := regexp.MustCompile(`《[^》]+》`).
			FindAllString(advisoryConditionText(advisory), -1)
		sort.Strings(titles)
		titles = compactStrings(titles)
		if len(titles) > 0 {
			target = strings.Join(titles, "\x00")
		}
	case advisoryResolutionPlanBinding:
		names := append([]string(nil), advisory.MajorNames...)
		sort.Strings(names)
		target = strings.Join(names, "\x00")
	}
	hash, err := charterCanonicalSHA256(map[string]any{
		"case_kind":   input.CaseKind,
		"reason_code": input.ReasonCode,
		"target":      target,
	})
	if err != nil {
		return ""
	}
	return hash
}

func advisoryConditionText(advisory CharterEligibilityAdvisory) string {
	values := []string{advisory.ConditionText}
	for _, evidence := range advisory.Evidence {
		values = append(values, evidence.Quote)
	}
	return strings.Join(values, "\n")
}

func advisoryResolutionDependencySHA256(
	advisory CharterEligibilityAdvisory,
) (string, error) {
	references := make([]string, 0, len(advisory.PolicyReferences))
	for _, reference := range advisory.PolicyReferences {
		references = append(references, strings.Join([]string{
			reference.PolicyIdentityID,
			reference.RevisionID,
			reference.ClauseID,
			reference.RevisionSHA256,
			reference.ClauseSHA256,
		}, ":"))
	}
	sort.Strings(references)
	return charterCanonicalSHA256(map[string]any{
		"content_sha256": advisory.ContentSHA256,
		"scope_basis":    advisory.ScopeBasis,
		"major_names":    advisory.MajorNames,
		"policy_error":   advisory.PolicyReferenceErrorCode,
		"policy_refs":    references,
	})
}

func advisoryResolutionCaseDependencySHA256(
	advisoryDependencies []string,
) (string, error) {
	sorted := append([]string(nil), advisoryDependencies...)
	sort.Strings(sorted)
	return charterCanonicalSHA256(map[string]any{
		"advisory_dependencies": sorted,
	})
}

func resolutionCaseCurrentDependencySHA256(
	ctx context.Context,
	querier charterReadinessQuerier,
	caseID, batchID, docID string,
) (string, error) {
	rows, err := querier.Query(ctx, `
		SELECT advisory_id::text
		FROM eligibility_advisory_resolution_case_link
		WHERE case_id = $1::uuid
		ORDER BY advisory_id`,
		caseID,
	)
	if err != nil {
		return "", err
	}
	advisoryIDs := []string{}
	for rows.Next() {
		var advisoryID string
		if err := rows.Scan(&advisoryID); err != nil {
			rows.Close()
			return "", err
		}
		advisoryIDs = append(advisoryIDs, advisoryID)
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		return "", err
	}
	rows.Close()
	dependencies := make([]string, 0, len(advisoryIDs))
	for _, advisoryID := range advisoryIDs {
		advisory, err := loadCharterAdvisoryForResolution(
			ctx,
			querier,
			batchID,
			docID,
			advisoryID,
		)
		if err != nil {
			return "", err
		}
		dependency, err := advisoryResolutionDependencySHA256(advisory)
		if err != nil {
			return "", err
		}
		dependencies = append(dependencies, dependency)
	}
	return advisoryResolutionCaseDependencySHA256(dependencies)
}

func advisoryResolutionTransition(
	action, status string,
) (eventType, fromStatus, toStatus string, err error) {
	fromStatus = status
	switch action {
	case "START":
		if status != "OPEN" {
			return "", "", "", ErrAdminConflict
		}
		return "STARTED", status, "IN_PROGRESS", nil
	case "RESOLVE":
		if status != "IN_PROGRESS" {
			return "", "", "", ErrAdminConflict
		}
		return "RESOLVED", status, "PENDING_REVIEW", nil
	case "UNRESOLVABLE":
		if status != "IN_PROGRESS" {
			return "", "", "", ErrAdminConflict
		}
		return "UNRESOLVABLE", status, "UNRESOLVABLE", nil
	case "REVIEW_ACCEPT":
		if status != "PENDING_REVIEW" {
			return "", "", "", ErrAdminConflict
		}
		return "REVIEW_ACCEPTED", status, "RESOLVED", nil
	case "REOPEN":
		if status != "PENDING_REVIEW" && status != "UNRESOLVABLE" {
			return "", "", "", ErrAdminConflict
		}
		return "REOPENED", status, "OPEN", nil
	default:
		return "", "", "", ErrAdminConflict
	}
}

func advisoryResolutionDefaultTransitionNote(action string) string {
	switch action {
	case "START":
		return "已开始处理资格提醒处置事项。"
	case "REVIEW_ACCEPT":
		return "审核员已复核更新后的资格提醒及依赖快照。"
	default:
		return ""
	}
}

func insertAdvisoryResolutionEvent(
	ctx context.Context,
	tx pgx.Tx,
	caseID, eventType, fromStatus, toStatus, actorID, actorRole,
	note, dependencySHA256, idempotencyKey string,
) error {
	_, err := tx.Exec(ctx, `
		INSERT INTO eligibility_advisory_resolution_event (
			event_id, case_id, event_type, from_status, to_status,
			actor_id, actor_role, note, dependency_sha256, idempotency_key
		) VALUES (
			$1::uuid, $2::uuid, $3, $4, $5,
			$6, $7, $8, $9, $10
		)
		ON CONFLICT (case_id, idempotency_key) DO NOTHING`,
		uuid.NewString(),
		caseID,
		eventType,
		fromStatus,
		toStatus,
		actorID,
		actorRole,
		note,
		dependencySHA256,
		idempotencyKey,
	)
	return err
}

func validateAdvisoryResolutionReady(
	ctx context.Context,
	tx pgx.Tx,
	caseID, batchID, docID string,
) error {
	var caseKind string
	if err := tx.QueryRow(ctx, `
		SELECT case_kind
		FROM eligibility_advisory_resolution_case
		WHERE case_id = $1::uuid`,
		caseID,
	).Scan(&caseKind); err != nil {
		return err
	}
	if caseKind != advisoryResolutionPolicyGovernance {
		return nil
	}
	rows, err := tx.Query(ctx, `
		SELECT advisory_id::text
		FROM eligibility_advisory_resolution_case_link
		WHERE case_id = $1::uuid`,
		caseID,
	)
	if err != nil {
		return err
	}
	advisoryIDs := []string{}
	for rows.Next() {
		var advisoryID string
		if err := rows.Scan(&advisoryID); err != nil {
			rows.Close()
			return err
		}
		advisoryIDs = append(advisoryIDs, advisoryID)
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		return err
	}
	rows.Close()
	for _, advisoryID := range advisoryIDs {
		advisory, err := loadCharterAdvisoryForResolution(
			ctx,
			tx,
			batchID,
			docID,
			advisoryID,
		)
		if err != nil {
			return err
		}
		if advisory.PolicyReferenceError != "" {
			return ErrAdminConflict
		}
	}
	return nil
}

func loadCharterAdvisoryResolutionCases(
	ctx context.Context,
	querier charterReadinessQuerier,
	batchID, docID string,
) ([]CharterAdvisoryResolutionCase, error) {
	rows, err := querier.Query(ctx, `
		SELECT case_id::text
		FROM eligibility_advisory_resolution_case
		WHERE batch_id = $1::uuid AND doc_id = $2
		ORDER BY created_at, case_id`,
		batchID,
		docID,
	)
	if err != nil {
		return nil, err
	}
	caseIDs := []string{}
	for rows.Next() {
		var caseID string
		if err := rows.Scan(&caseID); err != nil {
			rows.Close()
			return nil, err
		}
		caseIDs = append(caseIDs, caseID)
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		return nil, err
	}
	rows.Close()
	cases := make([]CharterAdvisoryResolutionCase, 0, len(caseIDs))
	for _, caseID := range caseIDs {
		value, err := loadAdvisoryResolutionCase(ctx, querier, caseID)
		if err != nil {
			return nil, err
		}
		cases = append(cases, value)
	}
	return cases, nil
}

func loadAdvisoryResolutionCase(
	ctx context.Context,
	querier charterReadinessQuerier,
	caseID string,
) (CharterAdvisoryResolutionCase, error) {
	var result CharterAdvisoryResolutionCase
	var createdAt, updatedAt time.Time
	if err := querier.QueryRow(ctx, `
		SELECT case_id::text, batch_id::text, doc_id, case_kind, status,
		       reason_code, rationale, dependency_sha256, created_by,
		       created_at, updated_at
		FROM eligibility_advisory_resolution_case
		WHERE case_id = $1::uuid`,
		caseID,
	).Scan(
		&result.CaseID,
		&result.BatchID,
		&result.DocID,
		&result.CaseKind,
		&result.Status,
		&result.ReasonCode,
		&result.Rationale,
		&result.DependencySHA256,
		&result.CreatedBy,
		&createdAt,
		&updatedAt,
	); err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return CharterAdvisoryResolutionCase{}, ErrAdminNotFound
		}
		return CharterAdvisoryResolutionCase{}, err
	}
	result.CreatedAt = createdAt.Format(time.RFC3339Nano)
	result.UpdatedAt = updatedAt.Format(time.RFC3339Nano)
	rows, err := querier.Query(ctx, `
		SELECT advisory_id::text, source_unit_id
		FROM eligibility_advisory_resolution_case_link
		WHERE case_id = $1::uuid
		ORDER BY advisory_id, source_unit_id`,
		caseID,
	)
	if err != nil {
		return CharterAdvisoryResolutionCase{}, err
	}
	for rows.Next() {
		var advisoryID, sourceUnitID string
		if err := rows.Scan(&advisoryID, &sourceUnitID); err != nil {
			rows.Close()
			return CharterAdvisoryResolutionCase{}, err
		}
		result.AdvisoryIDs = append(result.AdvisoryIDs, advisoryID)
		result.SourceUnitIDs = append(result.SourceUnitIDs, sourceUnitID)
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		return CharterAdvisoryResolutionCase{}, err
	}
	rows.Close()
	eventRows, err := querier.Query(ctx, `
		SELECT event_id::text, event_type, from_status, to_status,
		       actor_id, actor_role, note, dependency_sha256, created_at
		FROM eligibility_advisory_resolution_event
		WHERE case_id = $1::uuid
		ORDER BY created_at, event_id`,
		caseID,
	)
	if err != nil {
		return CharterAdvisoryResolutionCase{}, err
	}
	for eventRows.Next() {
		var event CharterAdvisoryResolutionEvent
		var eventAt time.Time
		if err := eventRows.Scan(
			&event.EventID,
			&event.EventType,
			&event.FromStatus,
			&event.ToStatus,
			&event.ActorID,
			&event.ActorRole,
			&event.Note,
			&event.DependencySHA256,
			&eventAt,
		); err != nil {
			eventRows.Close()
			return CharterAdvisoryResolutionCase{}, err
		}
		event.CreatedAt = eventAt.Format(time.RFC3339Nano)
		result.Events = append(result.Events, event)
	}
	if err := eventRows.Err(); err != nil {
		eventRows.Close()
		return CharterAdvisoryResolutionCase{}, err
	}
	eventRows.Close()
	currentDependencySHA256, err := resolutionCaseCurrentDependencySHA256(
		ctx,
		querier,
		result.CaseID,
		result.BatchID,
		result.DocID,
	)
	if err != nil {
		return CharterAdvisoryResolutionCase{}, err
	}
	result.DependencyStale =
		currentDependencySHA256 != result.DependencySHA256
	return result, nil
}

func loadCharterPublicationSuspension(
	ctx context.Context,
	querier charterReadinessQuerier,
	batchID, docID string,
) (*CharterPublicationSuspension, error) {
	var result CharterPublicationSuspension
	var changedAt time.Time
	if err := querier.QueryRow(ctx, `
		SELECT batch_id::text, doc_id, active, reason,
		       dependency_sha256, changed_by, changed_at
		FROM charter_publication_suspension
		WHERE batch_id = $1::uuid AND doc_id = $2`,
		batchID,
		docID,
	).Scan(
		&result.BatchID,
		&result.DocID,
		&result.Active,
		&result.Reason,
		&result.DependencySHA256,
		&result.ChangedBy,
		&changedAt,
	); err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return nil, nil
		}
		return nil, err
	}
	result.ChangedAt = changedAt.Format(time.RFC3339Nano)
	return &result, nil
}

func charterPublicationDependencySHA256(
	ctx context.Context,
	querier charterReadinessQuerier,
	batchID, docID string,
) (string, error) {
	revisionID, err := charterRevisionIDFromDocID(docID)
	if err != nil {
		return "", ErrAdminConflict
	}
	var sourceSnapshot string
	if err := querier.QueryRow(ctx, `
		SELECT source_snapshot_sha256
		FROM rule_extraction_batch
		WHERE batch_id = $1::uuid`,
		batchID,
	).Scan(&sourceSnapshot); err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return "", ErrAdminNotFound
		}
		return "", err
	}
	return charterCanonicalSHA256(map[string]any{
		"batch_id":            batchID,
		"doc_id":              docID,
		"source_snapshot_sha": sourceSnapshot,
		"revision_id":         revisionID,
	})
}

func compactStrings(values []string) []string {
	if len(values) == 0 {
		return values
	}
	result := values[:1]
	for _, value := range values[1:] {
		if value != result[len(result)-1] {
			result = append(result, value)
		}
	}
	return result
}
