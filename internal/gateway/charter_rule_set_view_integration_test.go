//go:build integration

package gateway

import (
	"context"
	"os"
	"strings"
	"testing"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5/pgxpool"
)

func TestCharterRuleSetViewOffersUsesCurrentAdmissionData(t *testing.T) {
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

	suffix := uuid.NewString()[:8]
	var universityID int64
	if err := pool.QueryRow(ctx, `
		INSERT INTO university (
			school_id, name, province, city
		) VALUES ($1, '规则集查看测试大学', '湖南', '长沙')
		RETURNING id`,
		"vr-"+suffix,
	).Scan(&universityID); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		_, _ = pool.Exec(context.Background(),
			"DELETE FROM enrollment_plan WHERE university_id = $1",
			universityID,
		)
		_, _ = pool.Exec(context.Background(),
			"DELETE FROM university WHERE id = $1",
			universityID,
		)
	})

	for _, major := range []struct {
		code string
		name string
	}{
		{"18", "建筑学"},
		{"19", "网络空间安全"},
		{"20", "数学与应用数学"},
	} {
		if _, err := pool.Exec(ctx, `
			INSERT INTO enrollment_plan (
				university_id, province, year, category, batch,
				university_code, university_name, major_group,
				major_code, major_name, plan_count
			) VALUES (
				$1, '湖南', 2025, '物理类', '本科批',
				$2, '规则集查看测试大学', '（109）',
				$3, $4, 1
			)`,
			universityID,
			"VIEW"+suffix,
			major.code,
			major.name,
		); err != nil {
			t.Fatal(err)
		}
	}

	admin := &PostgresAdmin{pool: pool}
	_, groups, err := admin.charterRuleSetViewOffers(
		ctx,
		charterExecutableBinding{
			UniversityID:    universityID,
			ApplicationYear: 2025,
			Province:        "湖南",
			Category:        "物理类",
			Batch:           "本科批",
			MatchedOffers: []byte(
				`[{"major_group":"（109）","major_code":"18","major_name":"建筑学"}]`,
			),
		},
		[]string{"18", "19", "20"},
		nil,
	)
	if err != nil {
		t.Fatal(err)
	}
	if len(groups) != 1 || groups[0].MajorGroup != "（109）" {
		t.Fatalf("major groups = %#v", groups)
	}
	if len(groups[0].Majors) != 3 {
		t.Fatalf(
			"majors in group = %d, want 3: %#v",
			len(groups[0].Majors),
			groups[0].Majors,
		)
	}
}

func TestCharterRuleSetViewReturnsSourceForAllRuleStates(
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
	var accountID string
	if err := pool.QueryRow(ctx, `
		SELECT employee.employee_id::text
		FROM employee_account employee
		JOIN employee_role role ON role.employee_id = employee.employee_id
		WHERE employee.status = 'ACTIVE'
		ORDER BY employee.employee_id
		LIMIT 1`,
	).Scan(&accountID); err != nil {
		t.Fatal(err)
	}
	var ruleSetID string
	if err := pool.QueryRow(ctx, `
		SELECT rule_set.rule_set_id::text
		FROM charter_rule_set rule_set
		JOIN rule_extraction_batch_plan batch_plan
		  ON batch_plan.batch_id = rule_set.batch_id
		JOIN charter_revision revision
		  ON revision.revision_id = batch_plan.source_revision_id
		JOIN university university
		  ON university.id = revision.university_id
		WHERE university.name = '北京工业大学'
		  AND '湖南' = ANY(rule_set.selected_provinces)
		  AND rule_set.status IN ('REVIEW_READY', 'PUBLISHED')
		ORDER BY rule_set.created_at DESC
		LIMIT 1`,
	).Scan(&ruleSetID); err != nil {
		t.Skipf("当前没有北京工业大学湖南规则集：%v", err)
	}
	admin := &PostgresAdmin{pool: pool}
	detail, err := admin.GetCharterRuleSetProvinceView(
		ctx,
		accountID,
		ruleSetID,
		"湖南",
	)
	if err != nil {
		t.Fatal(err)
	}
	nonExecutable := append(
		append(
			[]CharterRuleSetNonExecutableView{},
			detail.NotApplicable...,
		),
		detail.UnsupportedSpecialPlans...,
	)
	nonExecutable = append(nonExecutable, detail.Blocked...)
	if len(nonExecutable) == 0 {
		t.Fatalf("规则集 %s 没有不可执行规则可校验", ruleSetID)
	}
	for _, item := range nonExecutable {
		if strings.TrimSpace(item.SourceText) == "" ||
			strings.TrimSpace(item.ExpressionJSON) == "" {
			t.Fatalf(
				"非执行规则 %s/%s 缺少原文或表达式：%#v",
				item.TemplateID,
				item.RuleKey,
				item,
			)
		}
	}
}
