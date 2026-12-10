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

func TestEnrollmentPlanQueryFiltersByBatchAndMajorGroup(t *testing.T) {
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

	universityCode := "query-" + uuid.NewString()[:8]
	var universityID int64
	if err := pool.QueryRow(ctx, `
		INSERT INTO university (school_id, name, province)
		VALUES ($1, '专业组查询测试大学', '湖南')
		RETURNING id`,
		universityCode,
	).Scan(&universityID); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, `
		INSERT INTO enrollment_plan (
			university_id, province, year, category, batch, university_code,
			university_name, major_group, major_code, major_name,
			plan_count, release_id
		) VALUES
			($1, '湖南', 2025, '历史类', '本科批', $2, '专业组查询测试大学',
			 '（315）', '11', '英语', 1, 'rel-query-test'),
			($1, '湖南', 2025, '历史类', '本科批', $2, '专业组查询测试大学',
			 '（315）', '8', '翻译', 1, 'rel-query-test'),
			($1, '湖南', 2025, '历史类', '本科批', $2, '专业组查询测试大学',
			 '（421）', '11', '英语', 1, 'rel-query-test')`,
		universityID,
		universityCode,
	); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		_, _ = pool.Exec(
			context.Background(),
			"DELETE FROM enrollment_plan WHERE university_code = $1",
			universityCode,
		)
		_, _ = pool.Exec(
			context.Background(),
			"DELETE FROM university WHERE id = $1",
			universityID,
		)
	})

	accountID := insertIntegrationEmployee(
		t,
		pool,
		"EnrollmentPlanQueryReviewer",
		"RULE_REVIEWER",
	)
	t.Cleanup(func() {
		_, _ = pool.Exec(
			context.Background(),
			"DELETE FROM employee_role WHERE employee_id = $1::uuid",
			accountID,
		)
		_, _ = pool.Exec(
			context.Background(),
			"DELETE FROM employee_account WHERE employee_id = $1::uuid",
			accountID,
		)
	})
	admin, err := NewPostgresAdmin(pool)
	if err != nil {
		t.Fatal(err)
	}
	result, err := admin.QueryEnrollmentPlans(
		ctx,
		accountID,
		EnrollmentPlanQueryFilter{
			ApplicationYear: 2025,
			Province:        "湖南",
			UniversityName:  "专业组查询测试大学",
			Category:        "历史类",
			Batch:           "本科批",
			MajorGroup:      "（315）",
			ProgramType:     "NORMAL",
			MajorNames:      []string{"英语", "翻译"},
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	if result.Total != 2 || len(result.Items) != 2 {
		t.Fatalf("query result = %#v", result)
	}
	for _, item := range result.Items {
		if item.MajorGroup != "（315）" || item.Batch != "本科批" {
			t.Fatalf("item = %#v", item)
		}
	}
}
