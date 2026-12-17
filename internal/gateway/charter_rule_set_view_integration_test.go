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
