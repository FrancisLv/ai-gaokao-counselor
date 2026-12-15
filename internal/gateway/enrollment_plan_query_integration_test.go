//go:build integration

package gateway

import (
	"context"
	"errors"
	"os"
	"reflect"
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
	if _, err := pool.Exec(ctx, `
		INSERT INTO enrollment_plan (
			university_id, province, year, category, batch, university_code,
			university_name, major_group, major_code, major_name,
			plan_count, release_id
		) VALUES (
			$1, '湖南', 2025, '历史类', '本科批', $2, '专业组查询测试大学',
			'', '12', '英语', 1, 'rel-query-test'
		)`,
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
			Page:            1,
			PageSize:        1,
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	if result.Total != 2 ||
		result.TotalPages != 2 ||
		result.Page != 1 ||
		result.PageSize != 1 ||
		len(result.Items) != 1 {
		t.Fatalf("query result = %#v", result)
	}
	if result.MajorGroupCount != 1 ||
		!reflect.DeepEqual(result.MajorGroups, []string{"（315）"}) {
		t.Fatalf(
			"major groups = %#v, count = %d",
			result.MajorGroups,
			result.MajorGroupCount,
		)
	}
	for _, item := range result.Items {
		if item.MajorGroup != "（315）" || item.Batch != "本科批" {
			t.Fatalf("item = %#v", item)
		}
	}
	clamped, err := admin.QueryEnrollmentPlans(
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
			Page:            99,
			PageSize:        1,
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	if clamped.Page != 2 || clamped.TotalPages != 2 || len(clamped.Items) != 1 {
		t.Fatalf("clamped query result = %#v", clamped)
	}
	crossGroup, err := admin.QueryEnrollmentPlans(
		ctx,
		accountID,
		EnrollmentPlanQueryFilter{
			ApplicationYear: 2025,
			Province:        "湖南",
			UniversityName:  "专业组查询测试大学",
			Category:        "历史类",
			Batch:           "本科批",
			ProgramType:     "NORMAL",
			MajorNames:      []string{"英语", "翻译"},
			Page:            99,
			PageSize:        2,
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	if crossGroup.Total != 4 ||
		crossGroup.TotalPages != 2 ||
		crossGroup.Page != 2 ||
		crossGroup.MajorGroupCount != 2 ||
		len(crossGroup.Items) != 2 ||
		!reflect.DeepEqual(
			crossGroup.MajorGroups,
			[]string{"（315）", "（421）"},
		) {
		t.Fatalf("cross-group query result = %#v", crossGroup)
	}
	empty, err := admin.QueryEnrollmentPlans(
		ctx,
		accountID,
		EnrollmentPlanQueryFilter{
			ApplicationYear: 2025,
			Province:        "湖南",
			UniversityName:  "专业组查询测试大学",
			Category:        "历史类",
			Batch:           "本科批",
			MajorGroup:      "（999）",
			ProgramType:     "NORMAL",
			Page:            7,
			PageSize:        10,
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	if empty.Total != 0 ||
		empty.TotalPages != 0 ||
		empty.Page != 1 ||
		empty.MajorGroupCount != 0 ||
		len(empty.Items) != 0 ||
		len(empty.MajorGroups) != 0 {
		t.Fatalf("empty query result = %#v", empty)
	}
	defaulted, err := admin.QueryEnrollmentPlans(
		ctx,
		accountID,
		EnrollmentPlanQueryFilter{
			ApplicationYear: 2025,
			Province:        "湖南",
			UniversityName:  "专业组查询测试大学",
			Category:        "历史类",
			Batch:           "本科批",
			ProgramType:     "NORMAL",
			MajorNames:      []string{"英语", "翻译"},
			Page:            99,
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	if defaulted.PageSize != 20 ||
		defaulted.TotalPages != 1 ||
		defaulted.Page != 1 ||
		len(defaulted.Items) != 4 {
		t.Fatalf("default page size result = %#v", defaulted)
	}
	for _, pageSize := range []int{-1, 101} {
		_, err := admin.QueryEnrollmentPlans(
			ctx,
			accountID,
			EnrollmentPlanQueryFilter{
				ApplicationYear: 2025,
				Province:        "湖南",
				UniversityName:  "专业组查询测试大学",
				PageSize:        pageSize,
			},
		)
		if !errors.Is(err, errEnrollmentPlanPageSizeInvalid) {
			t.Fatalf("page size %d error = %v", pageSize, err)
		}
	}
}
