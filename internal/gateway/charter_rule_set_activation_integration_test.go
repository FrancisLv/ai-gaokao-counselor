//go:build integration

package gateway

import (
	"context"
	"os"
	"strings"
	"testing"

	"github.com/jackc/pgx/v5/pgxpool"
)

func TestPublishedBeijingTechRuleSetCanBuildActivationPlan(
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
		  AND rule_set.status = 'PUBLISHED'
		ORDER BY rule_set.updated_at DESC
		LIMIT 1`,
	).Scan(&ruleSetID); err != nil {
		t.Skipf("当前没有北京工业大学湖南已发布规则集：%v", err)
	}
	admin, err := NewPostgresAdmin(pool)
	if err != nil {
		t.Fatal(err)
	}
	ruleSet, err := admin.loadCharterRuleSetByID(ctx, ruleSetID)
	if err != nil {
		t.Fatal(err)
	}
	readiness, err := admin.charterRuleSetReadiness(ctx, ruleSet)
	if err != nil {
		t.Fatal(err)
	}
	ready := false
	for _, province := range readiness.Provinces {
		if province.Province == "湖南" &&
			province.ReadyForActivation {
			ready = true
			break
		}
	}
	if !ready {
		t.Fatalf(
			"北京工业大学湖南规则集未达到可启用状态：%#v",
			readiness,
		)
	}
	plan, err := admin.buildCharterProvinceActivationPlan(
		ctx,
		ruleSetID,
		"湖南",
	)
	if err != nil {
		t.Fatalf(
			"启用计划生成失败，规则集=%s 状态=%s：%v",
			ruleSetID,
			readiness.Status,
			err,
		)
	}
	if len(plan.RuleSetIDs) == 0 {
		t.Fatalf("启用计划没有规则集：%#v", plan)
	}
}
