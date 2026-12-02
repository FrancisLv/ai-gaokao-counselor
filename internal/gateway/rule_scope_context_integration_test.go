//go:build integration

package gateway

import (
	"context"
	"os"
	"strings"
	"testing"

	"github.com/jackc/pgx/v5/pgxpool"
)

func TestPostgresRuleScopeContextResolvesSchoolAndMajors(t *testing.T) {
	dsn := strings.TrimSpace(os.Getenv("GATEWAY_TEST_DSN"))
	if dsn == "" {
		t.Skip("GATEWAY_TEST_DSN 未设置")
	}
	ctx := context.Background()
	pool, err := pgxpool.New(ctx, dsn)
	if err != nil {
		t.Fatal(err)
	}
	defer pool.Close()
	admin, err := NewPostgresAdmin(pool)
	if err != nil {
		t.Fatal(err)
	}
	contexts, err := admin.loadRuleScopeContexts(ctx, []AdminCandidate{{
		CandidateID: "candidate-1",
		NormalizedRuleJSON: `{
			"scope": {
				"university_id": 2683,
				"application_year": 2025,
				"province": "湖南",
				"category": "物理类",
				"batch": "本科批",
				"major_group": "（206）",
				"major_code": "25"
			}
		}`,
	}})
	if err != nil {
		t.Fatal(err)
	}
	scopeContext := contexts["candidate-1"]
	if scopeContext == nil {
		t.Fatal("scope context missing")
	}
	if scopeContext.UniversityName == "" {
		t.Skip("当前测试库没有安徽大学 2025 计划夹具")
	}
	if scopeContext.UniversityName != "安徽大学" ||
		scopeContext.SelectedMajor != "应用物理学" ||
		len(scopeContext.Majors) != 3 {
		t.Fatalf("scope context = %#v", scopeContext)
	}
}

func TestPostgresAdminListBatchesIncludesScopeFields(t *testing.T) {
	dsn := strings.TrimSpace(os.Getenv("GATEWAY_TEST_DSN"))
	if dsn == "" {
		t.Skip("GATEWAY_TEST_DSN 未设置")
	}
	ctx := context.Background()
	pool, err := pgxpool.New(ctx, dsn)
	if err != nil {
		t.Fatal(err)
	}
	defer pool.Close()
	admin, err := NewPostgresAdmin(pool)
	if err != nil {
		t.Fatal(err)
	}
	batches, err := admin.ListBatches(ctx, "", 10, 0)
	if err != nil {
		t.Fatal(err)
	}
	if len(batches) == 0 {
		t.Skip("当前测试库没有抽取批次")
	}
	for _, batch := range batches {
		if batch.SchoolNames == nil || batch.ApplicationYears == nil {
			t.Fatalf("batch scope slices must be empty, not nil: %#v", batch)
		}
	}
}
