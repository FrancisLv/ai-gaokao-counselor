//go:build integration

package gateway

import (
	"context"
	"crypto/sha256"
	"fmt"
	"os"
	"strings"
	"testing"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5/pgxpool"
)

func TestPostgresCanIgnoreEligibilityAdvisoryWithoutPolicyReference(
	t *testing.T,
) {
	dsn := strings.TrimSpace(os.Getenv("GATEWAY_TEST_DSN"))
	if dsn == "" {
		t.Skip("GATEWAY_TEST_DSN 未设置")
	}
	ctx := context.Background()
	pool, err := pgxpool.New(ctx, dsn)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(pool.Close)

	var reviewerID, batchID, docID, revisionID, sourceUnitID string
	if err := pool.QueryRow(ctx, `
		SELECT employee.employee_id::text
		FROM employee_account employee
		JOIN employee_role role ON role.employee_id = employee.employee_id
		WHERE role.role = 'RULE_REVIEWER'
		  AND employee.status = 'ACTIVE'
		ORDER BY employee.employee_id
		LIMIT 1`,
	).Scan(&reviewerID); err != nil {
		t.Fatal(err)
	}
	if err := pool.QueryRow(ctx, `
		SELECT unit.batch_id::text, unit.doc_id, unit.revision_id::text,
		       unit.unit_id
		FROM rule_source_unit unit
		JOIN rule_extraction_batch batch USING (batch_id)
		WHERE batch.status IN ('REVIEW_READY', 'REVIEWING')
		ORDER BY batch.created_at DESC, unit.ordinal
		LIMIT 1`,
	).Scan(&batchID, &docID, &revisionID, &sourceUnitID); err != nil {
		t.Fatal(err)
	}
	advisoryID := uuid.NewString()
	keyDigest := sha256.Sum256([]byte(advisoryID))
	advisoryKey := fmt.Sprintf("advisory_%x", keyDigest[:12])
	t.Cleanup(func() {
		cleanupCtx := context.Background()
		conn, err := pool.Acquire(cleanupCtx)
		if err != nil {
			return
		}
		defer conn.Release()
		_, _ = conn.Exec(
			cleanupCtx,
			"SET session_replication_role = replica",
		)
		_, _ = conn.Exec(
			cleanupCtx,
			"DELETE FROM eligibility_advisory_review_event WHERE advisory_id=$1::uuid",
			advisoryID,
		)
		_, _ = conn.Exec(
			cleanupCtx,
			"DELETE FROM eligibility_advisory WHERE advisory_id=$1::uuid",
			advisoryID,
		)
	})
	if _, err := pool.Exec(ctx, `
		INSERT INTO eligibility_advisory (
			advisory_id, batch_id, doc_id, revision_id,
			source_unit_id, advisory_key, kind,
			condition_text, message, severity, scope_basis,
			major_names, audience_field, audience_values,
			review_status, content_sha256
		) VALUES (
			$1::uuid, $2::uuid, $3, $4::uuid, $5, $6, 'HEALTH',
			'中外合作办学专业部分核心课程为英语授课，非英语考生慎重报考。',
			'请结合英语授课要求审慎判断。',
			'CAUTION', 'POLICY_SCOPED', ARRAY[]::text[], NULL,
			ARRAY[]::text[], 'PENDING', $7
		)`,
		advisoryID,
		batchID,
		docID,
		revisionID,
		sourceUnitID,
		advisoryKey,
		strings.Repeat("a", 64),
	); err != nil {
		t.Fatal(err)
	}

	admin, err := NewPostgresAdmin(pool)
	if err != nil {
		t.Fatal(err)
	}
	result, err := admin.ReviewCharterEligibilityAdvisory(
		ctx,
		reviewerID,
		CharterEligibilityAdvisoryReviewInput{
			BatchID:        batchID,
			DocID:          docID,
			AdvisoryID:     advisoryID,
			Decision:       "IGNORED",
			ReviewNote:     "本次验收选择不发布该提醒，保留原文证据和审计记录。",
			IdempotencyKey: "ignore-advisory-" + advisoryID,
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	if result.ReviewStatus != "IGNORED" ||
		result.ReviewNote == "" ||
		result.ReviewedBy != reviewerID {
		t.Fatalf("review result = %#v", result)
	}
}

func TestPostgresCanIgnoreApprovedBroadAdvisoryAndClosePlanBindingCase(
	t *testing.T,
) {
	dsn := strings.TrimSpace(os.Getenv("GATEWAY_TEST_DSN"))
	if dsn == "" {
		t.Skip("GATEWAY_TEST_DSN 未设置")
	}
	ctx := context.Background()
	pool, err := pgxpool.New(ctx, dsn)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(pool.Close)

	var reviewerID, batchID, docID, revisionID, sourceUnitID string
	if err := pool.QueryRow(ctx, `
		SELECT employee.employee_id::text
		FROM employee_account employee
		JOIN employee_role role ON role.employee_id = employee.employee_id
		WHERE role.role = 'RULE_REVIEWER'
		  AND employee.status = 'ACTIVE'
		ORDER BY employee.employee_id
		LIMIT 1`,
	).Scan(&reviewerID); err != nil {
		t.Fatal(err)
	}
	if err := pool.QueryRow(ctx, `
		SELECT unit.batch_id::text, unit.doc_id, unit.revision_id::text,
		       unit.unit_id
		FROM rule_source_unit unit
		JOIN rule_extraction_batch batch USING (batch_id)
		WHERE batch.status IN ('REVIEW_READY', 'REVIEWING')
		ORDER BY batch.created_at DESC, unit.ordinal
		LIMIT 1`,
	).Scan(&batchID, &docID, &revisionID, &sourceUnitID); err != nil {
		t.Fatal(err)
	}
	advisoryID := uuid.NewString()
	keyDigest := sha256.Sum256([]byte(advisoryID))
	advisoryKey := fmt.Sprintf("advisory_%x", keyDigest[:12])
	resolutionCaseID := ""
	t.Cleanup(func() {
		cleanupCtx := context.Background()
		conn, err := pool.Acquire(cleanupCtx)
		if err != nil {
			return
		}
		defer conn.Release()
		_, _ = conn.Exec(
			cleanupCtx,
			"SET session_replication_role = replica",
		)
		if resolutionCaseID != "" {
			_, _ = conn.Exec(
				cleanupCtx,
				"DELETE FROM eligibility_advisory_resolution_event WHERE case_id=$1::uuid",
				resolutionCaseID,
			)
			_, _ = conn.Exec(
				cleanupCtx,
				"DELETE FROM eligibility_advisory_resolution_case_link WHERE case_id=$1::uuid",
				resolutionCaseID,
			)
			_, _ = conn.Exec(
				cleanupCtx,
				"DELETE FROM eligibility_advisory_resolution_case WHERE case_id=$1::uuid",
				resolutionCaseID,
			)
		}
		_, _ = conn.Exec(
			cleanupCtx,
			"DELETE FROM eligibility_advisory_review_event WHERE advisory_id=$1::uuid",
			advisoryID,
		)
		_, _ = conn.Exec(
			cleanupCtx,
			"DELETE FROM eligibility_advisory WHERE advisory_id=$1::uuid",
			advisoryID,
		)
	})
	if _, err := pool.Exec(ctx, `
		INSERT INTO eligibility_advisory (
			advisory_id, batch_id, doc_id, revision_id,
			source_unit_id, advisory_key, kind,
			condition_text, message, severity, scope_basis,
			major_names, audience_field, audience_values,
			review_status, content_sha256
		) VALUES (
			$1::uuid, $2::uuid, $3, $4::uuid, $5, $6, 'HEALTH',
			'部分考生需慎报验收宽泛类专业。',
			'验收宽泛类专业考生请谨慎填报。',
			'CAUTION', 'NAMED_MAJORS', ARRAY['验收宽泛类专业'],
			NULL, ARRAY[]::text[], 'PENDING', $7
		)`,
		advisoryID,
		batchID,
		docID,
		revisionID,
		sourceUnitID,
		advisoryKey,
		strings.Repeat("b", 64),
	); err != nil {
		t.Fatal(err)
	}

	admin, err := NewPostgresAdmin(pool)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := admin.ReviewCharterEligibilityAdvisory(
		ctx,
		reviewerID,
		CharterEligibilityAdvisoryReviewInput{
			BatchID:        batchID,
			DocID:          docID,
			AdvisoryID:     advisoryID,
			Decision:       "APPROVED",
			IdempotencyKey: "approve-advisory-" + advisoryID,
		},
	); err != nil {
		t.Fatal(err)
	}
	createdCase, err := admin.CreateCharterAdvisoryResolutionCase(
		ctx,
		reviewerID,
		CharterAdvisoryResolutionCaseInput{
			BatchID:        batchID,
			DocID:          docID,
			AdvisoryID:     advisoryID,
			CaseKind:       advisoryResolutionPlanBinding,
			ReasonCode:     "PLAN_BINDING_UNRESOLVED",
			Rationale:      "宽泛专业类别无法映射到当前招生计划。",
			IdempotencyKey: "create-resolution-case-" + advisoryID,
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	resolutionCaseID = createdCase.CaseID

	result, err := admin.ReviewCharterEligibilityAdvisory(
		ctx,
		reviewerID,
		CharterEligibilityAdvisoryReviewInput{
			BatchID:        batchID,
			DocID:          docID,
			AdvisoryID:     advisoryID,
			Decision:       "IGNORED",
			ReviewNote:     "宽泛类别无法精确映射当前计划，按非阻断提醒忽略。",
			IdempotencyKey: "ignore-approved-advisory-" + advisoryID,
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	if result.ReviewStatus != "IGNORED" {
		t.Fatalf("review status = %q", result.ReviewStatus)
	}

	var caseStatus string
	if err := pool.QueryRow(ctx, `
		SELECT status
		FROM eligibility_advisory_resolution_case
		WHERE case_id = $1::uuid`,
		resolutionCaseID,
	).Scan(&caseStatus); err != nil {
		t.Fatal(err)
	}
	if caseStatus != "RESOLVED" {
		t.Fatalf("resolution case status = %q", caseStatus)
	}
	var eventType, actorRole, note string
	if err := pool.QueryRow(ctx, `
		SELECT event_type, actor_role, note
		FROM eligibility_advisory_resolution_event
		WHERE case_id = $1::uuid
		ORDER BY created_at DESC
		LIMIT 1`,
		resolutionCaseID,
	).Scan(&eventType, &actorRole, &note); err != nil {
		t.Fatal(err)
	}
	if eventType != "RESOLVED" ||
		actorRole != "RULE_REVIEWER" ||
		!strings.Contains(note, "按非阻断提醒忽略") {
		t.Fatalf(
			"resolution event = type %q role %q note %q",
			eventType,
			actorRole,
			note,
		)
	}
	open, err := hasOpenAdvisoryResolutionCase(ctx, pool, advisoryID)
	if err != nil {
		t.Fatal(err)
	}
	if open {
		t.Fatal("resolution case still counted as open")
	}
}
