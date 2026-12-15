//go:build integration

package gateway

import (
	"context"
	"encoding/json"
	"os"
	"strings"
	"testing"

	"github.com/jackc/pgx/v5/pgxpool"
)

func TestPostgresCharterRuleReviewLoadsSemanticIdentityVersion(t *testing.T) {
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

	var reviewerID, batchID string
	if err := pool.QueryRow(ctx, `
		SELECT employee.employee_id::text
		FROM employee_account employee
		JOIN employee_role role ON role.employee_id = employee.employee_id
		WHERE role.role = 'RULE_REVIEWER'
		  AND employee.status = 'ACTIVE'
		ORDER BY employee.employee_id
		LIMIT 1`,
	).Scan(&reviewerID); err != nil {
		t.Fatal(err)
	}
	if err := pool.QueryRow(ctx, `
		SELECT batch_id::text
		FROM rule_extraction_batch
		WHERE status IN ('REVIEW_READY', 'REVIEWING')
		ORDER BY created_at DESC
		LIMIT 1`,
	).Scan(&batchID); err != nil {
		t.Fatal(err)
	}
	admin, err := NewPostgresAdmin(pool)
	if err != nil {
		t.Fatal(err)
	}
	review, err := admin.GetCharterRuleReview(ctx, reviewerID, batchID, "")
	if err != nil {
		t.Fatalf("GetCharterRuleReview(%s): %v", batchID, err)
	}
	if len(review.Candidates) == 0 {
		t.Fatalf("GetCharterRuleReview(%s) returned no candidates", batchID)
	}
	for _, candidate := range review.Candidates {
		if candidate.SemanticRuleID != "" &&
			candidate.SemanticIdentityVersion == "" {
			t.Fatalf(
				"semantic candidate %s has no identity version",
				candidate.CandidateID,
			)
		}
	}
	impaired := 0
	for _, candidate := range review.Candidates {
		var rule struct {
			Expression map[string]any `json:"expression"`
			Scope      map[string]any `json:"scope"`
			MajorNames []string       `json:"major_names"`
		}
		if err := json.Unmarshal(
			[]byte(candidate.NormalizedRuleJSON),
			&rule,
		); err != nil {
			t.Fatal(err)
		}
		if len(candidate.RuleTemplateSemantic) > 0 &&
			string(candidate.RuleTemplateSemantic) != "{}" {
			var template struct {
				SourceMajorNames []string `json:"source_major_names"`
			}
			if err := json.Unmarshal(
				candidate.RuleTemplateSemantic,
				&template,
			); err != nil {
				t.Fatal(err)
			}
			if len(template.SourceMajorNames) != len(rule.MajorNames) {
				t.Fatalf(
					"template majors = %#v, rule majors = %#v",
					template.SourceMajorNames,
					rule.MajorNames,
				)
			}
			for index := range rule.MajorNames {
				if template.SourceMajorNames[index] != rule.MajorNames[index] {
					t.Fatalf(
						"major order changed: template=%#v rule=%#v",
						template.SourceMajorNames,
						rule.MajorNames,
					)
				}
			}
		}
		if rule.Expression["value"] != "IMPAIRED" {
			continue
		}
		impaired++
		if len(rule.Scope) != 2 ||
			rule.Scope["university_id"] == nil ||
			rule.Scope["application_year"] == nil ||
			rule.Scope["category"] != nil {
			t.Fatalf("rule scope still contains execution binding: %#v", rule.Scope)
		}
	}
	if impaired != 1 {
		t.Fatalf("IMPAIRED review representatives = %d", impaired)
	}
	t.Logf(
		"batch=%s candidates=%d semantic_version=%s",
		batchID,
		len(review.Candidates),
		review.Candidates[0].SemanticIdentityVersion,
	)
}
