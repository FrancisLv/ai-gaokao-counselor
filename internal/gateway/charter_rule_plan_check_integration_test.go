//go:build integration

package gateway

import (
	"context"
	"os"
	"reflect"
	"strings"
	"testing"

	"github.com/jackc/pgx/v5/pgxpool"
)

func TestPostgresCharterRulePlanCheckResolvesIndependentSourceMajors(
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
	var accountID, templateID string
	if err := pool.QueryRow(ctx, `
		SELECT employee.employee_id::text
		FROM employee_account employee
		JOIN employee_role role ON role.employee_id = employee.employee_id
		WHERE role.role = 'RULE_REVIEWER' AND employee.status = 'ACTIVE'
		ORDER BY employee.employee_id LIMIT 1`,
	).Scan(&accountID); err != nil {
		t.Fatal(err)
	}
	const ruleSetID = "f091d7c7-7934-4028-9f11-5043a7d2f50a"
	if err := pool.QueryRow(ctx, `
		SELECT template.template_id::text
		FROM charter_rule_set_candidate member
		JOIN rule_extraction_candidate candidate
		  ON candidate.candidate_id = member.candidate_id
		JOIN rule_template template
		  ON template.template_id = candidate.rule_template_id
		WHERE member.rule_set_id = $1::uuid
		  AND template.rule_key = 'charter_color_blind_2360_2025'
		LIMIT 1`,
		ruleSetID,
	).Scan(&templateID); err != nil {
		t.Fatal(err)
	}
	admin, err := NewPostgresAdmin(pool)
	if err != nil {
		t.Fatal(err)
	}
	result, err := admin.ResolveCharterRulePlanCheckContext(
		ctx,
		accountID,
		CharterRulePlanCheckInput{
			RuleSetID:  ruleSetID,
			TemplateID: templateID,
			Province:   "湖南",
			Category:   "物理类",
			Batch:      "本科批",
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	want := []string{
		"应用化学",
		"化学生物学",
		"化学工程与工艺",
		"生物工程",
		"食品科学与工程",
		"轻化工程",
		"环境工程",
		"视觉传达设计",
		"环境设计",
		"工艺美术",
		"数字媒体艺术",
		"无机非金属材料工程",
		"交通运输",
		"交通工程",
	}
	if !reflect.DeepEqual(result.MajorNames, want) {
		t.Fatalf("major names = %#v", result.MajorNames)
	}
}
