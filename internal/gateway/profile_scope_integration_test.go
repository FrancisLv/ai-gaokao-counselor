//go:build integration

package gateway

import (
	"context"
	"os"
	"strings"
	"testing"

	"github.com/jackc/pgx/v5/pgxpool"
)

func TestProfileScopeResolverChecksConfiguredYearAndAvailableProvince(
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
	resolver := NewPostgresProfileScopeResolver(pool, 2025)
	principal := "profile-scope-integration-" + t.Name()
	t.Cleanup(func() {
		_, _ = pool.Exec(context.Background(),
			"DELETE FROM chat_session WHERE principal_id = $1",
			principal,
		)
	})

	outside := "我是北京考生"
	resolved, err := resolver.ResolveProfileScope(
		ctx,
		principal,
		ProfileScopeResolveInput{Text: outside},
	)
	if err != nil {
		t.Fatal(err)
	}
	if resolved.Status != profileScopeProvinceNotFound ||
		!strings.Contains(resolved.Message, "北京") ||
		!strings.Contains(resolved.Message, "2025") {
		t.Fatalf("Beijing resolution = %#v", resolved)
	}

	wrongYear, err := resolver.ResolveProfileScope(
		ctx,
		principal,
		ProfileScopeResolveInput{
			Text:      "我是 2024 年北京考生",
			SessionID: resolved.SessionID,
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	if wrongYear.Status != profileScopeUnsupportedYear ||
		wrongYear.Message != "当前系统仅支持 2025 年。" {
		t.Fatalf("wrong-year resolution = %#v", wrongYear)
	}
}
