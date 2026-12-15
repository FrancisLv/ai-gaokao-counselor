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
