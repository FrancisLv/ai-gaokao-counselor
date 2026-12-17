//go:build integration

package gateway

import (
	"context"
	"encoding/json"
	"errors"
	"os"
	"strings"
	"testing"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5/pgxpool"
)

func TestPostgresRuleReviewEndToEnd(t *testing.T) {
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

	var batchID string
	err = pool.QueryRow(ctx, `
		SELECT batch_id::text
		FROM rule_extraction_batch
		WHERE created_by = 'acceptance-seed'
		ORDER BY created_at DESC
		LIMIT 1`,
	).Scan(&batchID)
	if err != nil {
		t.Fatal("run scripts/prepare_admin_acceptance.py first:", err)
	}
	reviewerEmployeeID := insertIntegrationEmployee(
		t,
		pool,
		"RuleReviewIntegration",
		"RULE_REVIEWER",
		"RULE_PUBLISHER",
	)
	governanceEmployeeID := insertIntegrationEmployee(
		t,
		pool,
		"DataGovernanceIntegration",
		"DATA_GOVERNANCE",
	)
	admin, err := NewPostgresAdmin(pool)
	if err != nil {
		t.Fatal(err)
	}
	plan, err := admin.PrepareRuleReview(
		ctx,
		reviewerEmployeeID,
		batchID,
		"auto-review-disabled-v1",
	)
	if err != nil {
		t.Fatal(err)
	}
	if plan.ExceptionCount != 2 ||
		plan.AuditFindingCount != 3 ||
		plan.SampleCount != 1 {
		t.Fatalf(
			"plan counts = exceptions %d audit %d sample %d tasks %#v",
			plan.ExceptionCount,
			plan.AuditFindingCount,
			plan.SampleCount,
			plan.Tasks,
		)
	}
	for {
		pending := (*RuleScopeVerification)(nil)
		for index := range plan.ScopeVerifications {
			if plan.ScopeVerifications[index].Signoff == nil &&
				plan.ScopeVerifications[index].MachineStatus ==
					ruleScopeStatusNeedsReview {
				pending = &plan.ScopeVerifications[index]
				break
			}
		}
		if pending == nil {
			break
		}
		notes := ""
		if pending.MachineStatus == ruleScopeStatusNeedsReview {
			notes = "integration data governance range confirmation"
		}
		plan, err = admin.ConfirmRuleScopeVerification(
			ctx,
			reviewerEmployeeID,
			plan.PlanID,
			pending.VerificationID,
			plan.PlanSHA256,
			plan.Revision,
			"VERIFIED",
			notes,
			"scope-confirm-"+pending.VerificationID,
		)
		if err != nil {
			t.Fatal(err)
		}
	}
	decisions := make([]RuleReviewDecision, 0, len(plan.Tasks))
	for _, task := range plan.Tasks {
		if task.Lane == "AUDIT" {
			continue
		}
		decisions = append(decisions, RuleReviewDecision{
			TaskID:             task.TaskID,
			ExpectedPlanSHA256: plan.PlanSHA256,
			Decision:           "APPROVED",
			Reason:             "integration review",
		})
	}
	auditCandidateIDs := map[int]string{}
	for _, task := range plan.Tasks {
		if task.Lane != "AUDIT" {
			continue
		}
		for _, candidate := range task.Members {
			auditCandidateIDs[candidate.AuditFindingIndex] = candidate.CandidateID
		}
	}
	if len(auditCandidateIDs) != 3 {
		t.Fatalf("audit candidate IDs = %#v", auditCandidateIDs)
	}
	planSHA := plan.PlanSHA256
	plan, err = admin.SubmitRuleReview(
		ctx,
		reviewerEmployeeID,
		plan.PlanID,
		plan.Revision,
		plan.PlanSHA256,
		nil,
		[]RuleAuditDisposition{{
			CandidateID:        auditCandidateIDs[0],
			ExpectedPlanSHA256: plan.PlanSHA256,
			Disposition:        "NO_RULE_REQUIRED",
			Reason:             "验收夹具确认该专项计划在当前湖南本科批没有对应计划",
			IdempotencyKey:     "integration-audit-disposition",
		}},
		nil,
	)
	if err != nil {
		t.Fatal(err)
	}
	if plan.Status != "IN_REVIEW" || plan.PlanSHA256 != planSHA {
		t.Fatalf("audit disposition must keep the current plan: %#v", plan)
	}
	if _, err := admin.SubmitRuleReview(
		ctx,
		reviewerEmployeeID,
		plan.PlanID,
		plan.Revision,
		plan.PlanSHA256,
		nil,
		[]RuleAuditDisposition{{
			CandidateID:        auditCandidateIDs[2],
			ExpectedPlanSHA256: plan.PlanSHA256,
			Disposition:        "DATA_HANDLED",
			Reason:             "镜片度数字段已加入受控目录",
			IdempotencyKey:     "integration-data-handled-wrong-role",
		}},
		nil,
	); !errors.Is(err, ErrAdminForbidden) {
		t.Fatalf("reviewer data disposition error = %v", err)
	}
	plan, err = admin.SubmitRuleReview(
		ctx,
		governanceEmployeeID,
		plan.PlanID,
		plan.Revision,
		plan.PlanSHA256,
		nil,
		[]RuleAuditDisposition{{
			CandidateID:        auditCandidateIDs[2],
			ExpectedPlanSHA256: plan.PlanSHA256,
			Disposition:        "DATA_HANDLED",
			Reason:             "镜片度数字段已加入受控目录",
			IdempotencyKey:     "integration-data-handled",
		}},
		nil,
	)
	if err != nil {
		t.Fatal(err)
	}
	plan, err = admin.PrepareRuleReview(
		ctx,
		reviewerEmployeeID,
		batchID,
		"auto-review-disabled-v1",
	)
	if err != nil {
		t.Fatal(err)
	}
	if plan.OmissionAuditStatus != "INCOMPLETE" ||
		plan.AuditUnresolvedCount != 1 {
		t.Fatalf(
			"partially resolved audit status = %q unresolved=%d",
			plan.OmissionAuditStatus,
			plan.AuditUnresolvedCount,
		)
	}
	ruleJSON := json.RawMessage(`{
		"rule_key":"acceptance-audit-english-language",
		"rule_type":"OTHER_HARD",
		"scope":{
			"province":"湖南",
			"application_year":2025,
			"category":"历史类",
			"batch":"本科批",
			"university_id":1001,
			"major_code":"050201"
		},
		"required_profile_fields":["foreign_language"],
		"expression":{
			"op":"EQ",
			"field":"foreign_language",
			"value":"ENGLISH"
		},
		"reason_code":"ENGLISH_LANGUAGE_ONLY"
	}`)
	revision, err := admin.ReviseCandidate(
		ctx,
		reviewerEmployeeID,
		auditCandidateIDs[1],
		ruleJSON,
		"从遗漏审计发现补充英语专业语种规则",
		"integration-audit-rule-created",
	)
	if err != nil {
		t.Fatal(err)
	}
	if revision.CompileStatus != "VALID" {
		t.Fatalf("audit rule revision = %#v", revision)
	}
	plan, err = admin.PrepareRuleReview(
		ctx,
		reviewerEmployeeID,
		batchID,
		"auto-review-disabled-v1",
	)
	if err != nil {
		t.Fatal(err)
	}
	if plan.OmissionAuditStatus != "COMPLETE" ||
		plan.AuditUnresolvedCount != 0 {
		t.Fatalf(
			"resolved audit status = %q unresolved=%d",
			plan.OmissionAuditStatus,
			plan.AuditUnresolvedCount,
		)
	}
	if plan.ExceptionCount != 3 {
		t.Fatalf("exception count after audit rule = %d", plan.ExceptionCount)
	}
	for {
		pending := (*RuleScopeVerification)(nil)
		for index := range plan.ScopeVerifications {
			if plan.ScopeVerifications[index].Signoff == nil &&
				plan.ScopeVerifications[index].MachineStatus ==
					ruleScopeStatusNeedsReview {
				pending = &plan.ScopeVerifications[index]
				break
			}
		}
		if pending == nil {
			break
		}
		plan, err = admin.ConfirmRuleScopeVerification(
			ctx,
			reviewerEmployeeID,
			plan.PlanID,
			pending.VerificationID,
			plan.PlanSHA256,
			plan.Revision,
			"VERIFIED",
			"integration data governance range confirmation after revision",
			"scope-confirm-after-revision-"+
				pending.VerificationID,
		)
		if err != nil {
			t.Fatal(err)
		}
	}
	decisions = make([]RuleReviewDecision, 0, len(plan.Tasks))
	for _, task := range plan.Tasks {
		if task.Lane == "AUDIT" {
			continue
		}
		decisions = append(decisions, RuleReviewDecision{
			TaskID:             task.TaskID,
			ExpectedPlanSHA256: plan.PlanSHA256,
			Decision:           "APPROVED",
			Reason:             "integration review",
		})
	}
	scope := `{
		"province":"湖南",
		"application_year":2025,
		"batch":"本科批",
		"university_id":1001
	}`
	plan, err = admin.SubmitRuleReview(
		ctx,
		reviewerEmployeeID,
		plan.PlanID,
		plan.Revision,
		plan.PlanSHA256,
		decisions,
		nil,
		[]RuleCoverageSignoff{
			{
				RuleType: "PHYSICAL_RESTRICTION",
				Scope:    scope,
				Notes:    "体检官方材料清单完整处理",
			},
			{
				RuleType: "SINGLE_SUBJECT_MIN",
				Scope:    scope,
				Notes:    "单科要求官方材料清单完整处理",
			},
			{
				RuleType: "OTHER_HARD",
				Scope:    scope,
				Notes:    "其他硬性要求官方材料清单完整处理",
			},
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	for _, verification := range plan.ScopeVerifications {
		if verification.MachineStatus != ruleScopeStatusPassed {
			continue
		}
		if verification.Signoff == nil ||
			verification.Signoff.Conclusion != "VERIFIED" {
			t.Fatalf(
				"passed scope was not signed with rule approval: %#v",
				verification,
			)
		}
	}
	if !plan.Readiness.Ready {
		t.Fatalf(
			"readiness = %#v, plan = %#v",
			plan.Readiness,
			plan,
		)
	}
	if plan.Status != "PASSED" {
		t.Fatalf("plan status = %q", plan.Status)
	}
	plan, err = admin.PublishRuleReview(
		ctx,
		reviewerEmployeeID,
		plan.PlanID,
	)
	if err != nil {
		t.Fatal(err)
	}
	if plan.Status != "PUBLISHED" {
		t.Fatalf("published plan status = %q", plan.Status)
	}
	var publishedRules int
	if err := pool.QueryRow(ctx, `
		SELECT COUNT(*)::int
		FROM rule_extraction_candidate candidate
		JOIN rule_review_member member
		  ON member.candidate_id = candidate.candidate_id
		JOIN rule_version rule
		  ON rule.rule_id = candidate.promoted_rule_id
		 AND rule.version = candidate.promoted_rule_version
		WHERE member.plan_id = $1
		  AND rule.review_status = 'PUBLISHED'`,
		plan.PlanID,
	).Scan(&publishedRules); err != nil {
		t.Fatal(err)
	}
	if publishedRules != 3 {
		t.Fatalf("published rules = %d", publishedRules)
	}
}

func insertIntegrationEmployee(
	t *testing.T,
	pool *pgxpool.Pool,
	username string,
	roles ...string,
) string {
	t.Helper()
	employeeID := uuid.NewString()
	loginName := username + "-" + strings.ReplaceAll(employeeID, "-", "")[:8]
	if _, err := pool.Exec(context.Background(), `
		INSERT INTO employee_account (
		    employee_id, username, username_normalized, display_name,
		    password_hash, status, totp_secret_ciphertext, last_login_at
		)
		VALUES (
		    $1::uuid, $2, $3, $4, 'integration-only',
		    'ACTIVE', decode('00', 'hex'), NOW()
		)
	`, employeeID, loginName, strings.ToLower(loginName), username); err != nil {
		t.Fatal(err)
	}
	for _, role := range roles {
		if _, err := pool.Exec(context.Background(), `
			INSERT INTO employee_role (employee_id, role, granted_by)
			VALUES ($1::uuid, $2, 'integration-test')
		`, employeeID, role); err != nil {
			t.Fatal(err)
		}
	}
	return employeeID
}
