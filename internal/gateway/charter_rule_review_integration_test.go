//go:build integration

package gateway

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"os"
	"regexp"
	"strings"
	"testing"

	"github.com/jackc/pgx/v5/pgxpool"
)

func TestPostgresCharterRuleReviewCreatesAsyncFeedbackJob(t *testing.T) {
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

	var reviewerID, batchID string
	if err := pool.QueryRow(ctx, `
		SELECT employee.employee_id::text
		FROM employee_account employee
		JOIN employee_role role ON role.employee_id = employee.employee_id
		WHERE role.role = 'RULE_REVIEWER' AND employee.status = 'ACTIVE'
		ORDER BY employee.employee_id
		LIMIT 1`,
	).Scan(&reviewerID); err != nil {
		t.Fatal(err)
	}
	if err := pool.QueryRow(ctx, `
		SELECT batch_id::text
		FROM rule_extraction_batch
		WHERE status IN ('REVIEW_READY', 'REVIEWING')
		ORDER BY created_at DESC
		LIMIT 1`,
	).Scan(&batchID); err != nil {
		t.Fatal(err)
	}
	admin, err := NewPostgresAdmin(pool)
	if err != nil {
		t.Fatal(err)
	}
	review, err := admin.GetCharterRuleReview(ctx, reviewerID, batchID, "")
	if err != nil {
		t.Fatal(err)
	}
	if review.FullText == "" || len(review.Candidates) == 0 ||
		review.PublishedSkill == nil {
		t.Fatalf("review = %#v", review)
	}
	clause := firstRuleReviewClause(review.FullText)
	if clause == "" {
		t.Fatal("could not find clause")
	}
	created, err := admin.SubmitRuleExtractionFeedback(
		ctx,
		reviewerID,
		RuleExtractionFeedbackInput{
			BatchID:        batchID,
			DocID:          review.SelectedDocument.DocID,
			FeedbackKind:   ruleFeedbackMissingRule,
			ReasonCode:     "MISSING_HARD_REQUIREMENT",
			ReviewNote:     "集成测试确认该条款存在硬性资格要求。",
			ClauseID:       "integration-clause",
			ClauseSection:  "集成测试 > 条款",
			ClauseText:     clause,
			ClauseSHA256:   testSHA256(clause),
			IdempotencyKey: "integration-rule-review-" + batchID,
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	if len(created.Feedbacks) == 0 || len(created.Jobs) == 0 {
		t.Fatalf("created = %#v", created)
	}
	if created.Jobs[0].Status != "QUEUED" ||
		created.Jobs[0].SkillVersionID == "" {
		t.Fatalf("job = %#v", created.Jobs[0])
	}
	if _, err := pool.Exec(ctx, `
		DELETE FROM rule_extraction_feedback
		WHERE feedback_id = $1::uuid`,
		created.Feedbacks[0].FeedbackID,
	); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, `
		DELETE FROM rule_extraction_document_review
		WHERE batch_id = $1::uuid AND doc_id = $2`,
		batchID,
		review.SelectedDocument.DocID,
	); err != nil {
		t.Fatal(err)
	}
}

func firstRuleReviewClause(fullText string) string {
	pattern := regexp.MustCompile(
		`(?m)^第[一二三四五六七八九十百千零〇两0-9]+条`,
	)
	indexes := pattern.FindAllStringIndex(fullText, 2)
	if len(indexes) == 0 {
		return ""
	}
	end := len(fullText)
	if len(indexes) > 1 {
		end = indexes[1][0]
	}
	return strings.TrimSpace(fullText[indexes[0][0]:end])
}

func TestPostgresMissingAdvisoryFeedbackCreatesSingleUnitJob(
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

	var reviewerID string
	if err := pool.QueryRow(ctx, `
		SELECT employee.employee_id::text
		FROM employee_account employee
		JOIN employee_role role ON role.employee_id = employee.employee_id
		WHERE role.role = 'RULE_REVIEWER' AND employee.status = 'ACTIVE'
		ORDER BY employee.employee_id
		LIMIT 1`,
	).Scan(&reviewerID); err != nil {
		t.Fatal(err)
	}
	var batchID, unitID, docID string
	if err := pool.QueryRow(ctx, `
		SELECT disposition.batch_id::text, disposition.unit_id,
		       unit.doc_id
		FROM rule_source_unit_disposition disposition
		JOIN rule_source_unit unit
		  ON unit.batch_id = disposition.batch_id
		 AND unit.unit_id = disposition.unit_id
		JOIN rule_extraction_batch batch
		  ON batch.batch_id = disposition.batch_id
		WHERE disposition.disposition = 'UNSUPPORTED'
		  AND disposition.disposition_source <>
		      'DETERMINISTIC_UNSCOPED_HEALTH_ENFORCEMENT'
		  AND batch.status IN ('REVIEW_READY', 'REVIEWING')
		ORDER BY disposition.batch_id, disposition.unit_id
		LIMIT 1`,
	).Scan(
		&batchID,
		&unitID,
		&docID,
	); err != nil {
		t.Fatal(err)
	}
	admin, err := NewPostgresAdmin(pool)
	if err != nil {
		t.Fatal(err)
	}
	idempotencyKey := "integration-advisory-feedback-" + unitID
	t.Cleanup(func() {
		_, _ = pool.Exec(ctx, `
			DELETE FROM rule_extraction_feedback
			WHERE idempotency_key = $1`,
			idempotencyKey,
		)
	})
	created, err := admin.SubmitRuleExtractionFeedback(
		ctx,
		reviewerID,
		RuleExtractionFeedbackInput{
			BatchID:        batchID,
			DocID:          docID,
			FeedbackKind:   ruleFeedbackMissingAdvisory,
			ReasonCode:     "ADVISORY_NOT_EXTRACTED",
			ReviewNote:     "集成测试确认该来源单元应恢复为资格风险提醒。",
			SourceUnitIDs:  []string{unitID},
			IdempotencyKey: idempotencyKey,
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	if len(created.Feedbacks) == 0 ||
		created.Feedbacks[0].FeedbackKind != ruleFeedbackMissingAdvisory ||
		len(created.Jobs) == 0 ||
		len(created.Jobs[0].RequestedUnitIDs) != 1 ||
		created.Jobs[0].RequestedUnitIDs[0] != unitID {
		t.Fatalf("created = %#v", created)
	}
	if created.Jobs[0].PromptVersion != "v10" ||
		created.Jobs[0].ReextractionContractVersion !=
			ruleReextractionSourceUnit {
		t.Fatalf("job = %#v", created.Jobs[0])
	}
	if _, err := pool.Exec(ctx, `
		DELETE FROM rule_extraction_feedback
		WHERE idempotency_key = $1`,
		idempotencyKey,
	); err != nil {
		t.Fatal(err)
	}

	var deterministicBatchID, deterministicUnitID, deterministicDocID string
	if err := pool.QueryRow(ctx, `
		SELECT disposition.batch_id::text, disposition.unit_id,
		       unit.doc_id
		FROM rule_source_unit_disposition disposition
		JOIN rule_source_unit unit
		  ON unit.batch_id = disposition.batch_id
		 AND unit.unit_id = disposition.unit_id
		JOIN rule_extraction_batch batch
		  ON batch.batch_id = disposition.batch_id
		WHERE disposition.disposition = 'UNSUPPORTED'
		  AND disposition.disposition_source =
		      'DETERMINISTIC_UNSCOPED_HEALTH_ENFORCEMENT'
		  AND batch.status IN ('REVIEW_READY', 'REVIEWING')
		ORDER BY disposition.batch_id, disposition.unit_id
		LIMIT 1`,
	).Scan(
		&deterministicBatchID,
		&deterministicUnitID,
		&deterministicDocID,
	); err == nil {
		deterministicKey := idempotencyKey + "-deterministic"
		t.Cleanup(func() {
			_, _ = pool.Exec(ctx, `
				DELETE FROM rule_extraction_feedback
				WHERE idempotency_key = $1`,
				deterministicKey,
			)
		})
		_, err = admin.SubmitRuleExtractionFeedback(
			ctx,
			reviewerID,
			RuleExtractionFeedbackInput{
				BatchID:        deterministicBatchID,
				DocID:          deterministicDocID,
				FeedbackKind:   ruleFeedbackMissingAdvisory,
				ReasonCode:     "ADVISORY_NOT_EXTRACTED",
				ReviewNote:     "确定性兜底条款不能重新抽取。",
				SourceUnitIDs:  []string{deterministicUnitID},
				IdempotencyKey: deterministicKey,
			},
		)
		if !errors.Is(err, ErrAdminConflict) {
			t.Fatalf("deterministic unit error = %v", err)
		}
	}
}

func TestPostgresLoadMissingAdvisoryFeedbackValidatesSingleSourceUnit(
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

	var ordinaryBatchID, ordinaryUnitID, ordinaryDocID string
	if err := pool.QueryRow(ctx, `
		SELECT disposition.batch_id::text, disposition.unit_id,
		       unit.doc_id
		FROM rule_source_unit_disposition disposition
		JOIN rule_source_unit unit
		  ON unit.batch_id = disposition.batch_id
		 AND unit.unit_id = disposition.unit_id
		JOIN rule_extraction_coverage coverage
		  ON coverage.batch_id = disposition.batch_id
		 AND coverage.doc_id = unit.doc_id
		WHERE disposition.disposition = 'UNSUPPORTED'
		  AND disposition.disposition_source <>
		      'DETERMINISTIC_UNSCOPED_HEALTH_ENFORCEMENT'
		ORDER BY disposition.batch_id, disposition.unit_id
		LIMIT 1`,
	).Scan(
		&ordinaryBatchID,
		&ordinaryUnitID,
		&ordinaryDocID,
	); err != nil {
		t.Fatal(err)
	}
	tx, err := pool.Begin(ctx)
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = tx.Rollback(ctx) }()
	loaded, err := loadSourceUnitFeedback(
		ctx,
		tx,
		"reviewer",
		RuleExtractionFeedbackInput{
			BatchID:               ordinaryBatchID,
			DocID:                 ordinaryDocID,
			FeedbackKind:          ruleFeedbackMissingAdvisory,
			SourceUnitIDs:         []string{ordinaryUnitID},
			TargetContractVersion: ruleFeedbackTargetSourceUnit,
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	if len(loaded.UnitIDs) != 1 || loaded.UnitIDs[0] != ordinaryUnitID {
		t.Fatalf("loaded = %#v", loaded)
	}

	var deterministicBatchID, deterministicUnitID, deterministicDocID string
	if err := pool.QueryRow(ctx, `
		SELECT disposition.batch_id::text, disposition.unit_id,
		       unit.doc_id
		FROM rule_source_unit_disposition disposition
		JOIN rule_source_unit unit
		  ON unit.batch_id = disposition.batch_id
		 AND unit.unit_id = disposition.unit_id
		JOIN rule_extraction_coverage coverage
		  ON coverage.batch_id = disposition.batch_id
		 AND coverage.doc_id = unit.doc_id
		WHERE disposition.disposition = 'UNSUPPORTED'
		  AND disposition.disposition_source =
		      'DETERMINISTIC_UNSCOPED_HEALTH_ENFORCEMENT'
		ORDER BY disposition.batch_id, disposition.unit_id
		LIMIT 1`,
	).Scan(
		&deterministicBatchID,
		&deterministicUnitID,
		&deterministicDocID,
	); err == nil {
		_, err = loadSourceUnitFeedback(
			ctx,
			tx,
			"reviewer",
			RuleExtractionFeedbackInput{
				BatchID:               deterministicBatchID,
				DocID:                 deterministicDocID,
				FeedbackKind:          ruleFeedbackMissingAdvisory,
				SourceUnitIDs:         []string{deterministicUnitID},
				TargetContractVersion: ruleFeedbackTargetSourceUnit,
			},
		)
		if !errors.Is(err, ErrAdminConflict) {
			t.Fatalf("deterministic unit error = %v", err)
		}
	}
}

func testSHA256(value string) string {
	sum := sha256.Sum256([]byte(value))
	return hex.EncodeToString(sum[:])
}
