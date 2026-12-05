//go:build integration

package gateway

import (
	"context"
	"os"
	"strings"
	"testing"

	"github.com/jackc/pgx/v5/pgxpool"
)

func TestRuleCoverageUpsertConflictTargetMatchesSchema(t *testing.T) {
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
	tx, err := pool.Begin(ctx)
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = tx.Rollback(ctx) }()
	if _, err := tx.Exec(
		ctx,
		"EXPLAIN "+charterRuleCoverageUpsertSQL,
		"rel_schema_probe",
		"OTHER_HARD",
		`{"university_id":1,"application_year":2025}`,
		`["rule_set_schema_probe"]`,
		"schema probe",
	); err != nil {
		t.Fatal(err)
	}
}
