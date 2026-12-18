//go:build integration

package gateway

import (
	"context"
	"os"
	"strings"
	"testing"

	"github.com/jackc/pgx/v5/pgxpool"
)

func TestPostgresAcademicUnitResolutionQueryExecutes(t *testing.T) {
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
	items, err := admin.ListAcademicUnitResolutions(
		ctx,
		accountID,
		AcademicUnitResolutionFilter{
			UniversityQuery: "__academic_unit_query_contract__",
			ApplicationYear: 2025,
			Limit:           100,
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	if len(items) != 0 {
		t.Fatalf("unexpected test resolutions = %#v", items)
	}
}
