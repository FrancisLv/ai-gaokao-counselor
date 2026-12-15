//go:build integration

package gateway

import (
	"context"
	"os"
	"strings"
	"testing"

	"github.com/jackc/pgx/v5/pgxpool"
)

func TestPostgresMajorClassResolutionsExposeCurrentTasks(t *testing.T) {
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
	var accountID string
	if err := pool.QueryRow(ctx, `
		SELECT employee.employee_id::text
		FROM employee_account employee
		JOIN employee_role role ON role.employee_id = employee.employee_id
		WHERE role.role = 'DATA_GOVERNANCE'
		  AND employee.status = 'ACTIVE'
		ORDER BY employee.employee_id
		LIMIT 1`,
	).Scan(&accountID); err != nil {
		t.Fatal(err)
	}
	admin, err := NewPostgresAdmin(pool)
	if err != nil {
		t.Fatal(err)
	}
	items, err := admin.ListMajorClassResolutions(
		ctx,
		accountID,
		MajorClassResolutionFilter{
			UniversityQuery: "长沙理工",
			ApplicationYear: 2025,
			Limit:           100,
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	if len(items) != 3 {
		t.Fatalf("resolutions = %#v", items)
	}
	statusByName := map[string]string{}
	for _, item := range items {
		statusByName[item.NormalizedClassName] = item.Status
		if item.ImpactRuleCount == 0 {
			t.Fatalf("resolution has no rule impact: %#v", item)
		}
	}
	if statusByName["计算机类"] != "AUTO_VERIFIED" ||
		statusByName["交通运输类"] != "AUTO_VERIFIED" ||
		statusByName["设计艺术类"] != "AUTO_VERIFIED" {
		t.Fatalf("statuses = %#v", statusByName)
	}
	var ruleSetID string
	if err := pool.QueryRow(ctx, `
		SELECT rule_set_id::text
		FROM charter_rule_set
		WHERE batch_id = 'd7d2c3dd-ac45-476c-94d6-28cf1714c861'
		ORDER BY revision DESC
		LIMIT 1`,
	).Scan(&ruleSetID); err != nil {
		t.Fatal(err)
	}
	detail, err := admin.GetCharterRuleSetProvinceView(
		ctx,
		accountID,
		ruleSetID,
		"湖南",
	)
	if err != nil {
		t.Fatal(err)
	}
	if len(detail.Rules) == 0 || len(detail.Blocked) != 0 {
		t.Fatalf(
			"rules = %d blocked = %#v",
			len(detail.Rules),
			detail.Blocked,
		)
	}
	for _, rule := range detail.Rules {
		if rule.TemplateID == "" {
			t.Fatalf("rule %s has no template_id", rule.RuleID)
		}
	}
	bindingsByRuleKey := map[string]int{}
	for _, rule := range detail.Rules {
		if rule.Category == "物理类" {
			bindingsByRuleKey[rule.RuleKey]++
		}
	}
	if bindingsByRuleKey["charter_color_blind_2360_2025"] != 2 ||
		bindingsByRuleKey["charter_color_discrimination_2360_2025"] != 3 {
		t.Fatalf("physical bindings = %#v", bindingsByRuleKey)
	}
}
