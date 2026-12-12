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

func TestActiveSharedPolicyCatalogLoadsNestedClause(t *testing.T) {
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
	if _, err := tx.Exec(ctx, `
		UPDATE policy_doc
		SET review_status = 'PENDING_REVIEW'
		WHERE review_status = 'ACTIVE'
		  AND policy_identity_id IS NOT NULL`); err != nil {
		t.Fatal(err)
	}

	identityID := "test_physical_exam_" + uuid.NewString()[:8]
	revisionID := "policy_revision_" + uuid.NewString()
	if _, err := tx.Exec(ctx, `
		INSERT INTO shared_policy_document (
			policy_identity_id, canonical_title, document_number,
			issuers, jurisdiction, aliases
		) VALUES (
			$1, '普通高等学校招生体检工作指导意见', '教学〔2003〕3号',
			ARRAY['教育部','卫生部','中国残疾人联合会'], '全国',
			ARRAY['指导意见','教学〔2003〕3号']
		)`,
		identityID,
	); err != nil {
		t.Fatal(err)
	}
	fullText := "第三条\n5、任何一眼矫正到4.8镜片度数大于800度的。"
	if _, err := tx.Exec(ctx, `
		INSERT INTO policy_doc (
			id, title, issuer, effective_year, region, source_uri,
			document_type, issuer_type, issuer_id, content_sha256,
			policy_identity_id, revision_label, document_number, issuers,
			official_url, user_facing_url, full_text, review_status,
			reviewed_by, reviewed_at
		) VALUES (
			$1, '普通高等学校招生体检工作指导意见', '教育部', 2003, '全国',
			'http://www.moe.gov.cn/example', 'physical_exam', 'national',
			$2, $3, $2, 'test-v1', '教学〔2003〕3号',
			ARRAY['教育部','卫生部','中国残疾人联合会'],
			'http://www.moe.gov.cn/example',
			'https://yz.chsi.com.cn/example', $4, 'ACTIVE',
			'test-reviewer', NOW()
		)`,
		revisionID,
		identityID,
		strings.Repeat("a", 64),
		fullText,
	); err != nil {
		t.Fatal(err)
	}
	clauseID := "policy_clause_" + uuid.NewString()
	if _, err := tx.Exec(ctx, `
		INSERT INTO shared_policy_clause (
			policy_clause_id, policy_revision_id, clause_path,
			ordinal, heading, text, char_start, char_end,
			content_sha256
		) VALUES (
			$1, $2, 'article-3/item-5', 1, '',
			'5、任何一眼矫正到4.8镜片度数大于800度的。', 4, 30, $3
		)`,
		clauseID,
		revisionID,
		strings.Repeat("b", 64),
	); err != nil {
		t.Fatal(err)
	}

	catalog, err := loadActiveSharedPolicyCatalog(ctx, tx)
	if err != nil {
		t.Fatal(err)
	}
	match := matchSharedPolicyReference(
		"按教学〔2003〕3号第三条第5项执行。",
		catalog,
	)
	if match.ErrorCode != "" || match.Reference == nil {
		t.Fatalf("match = %#v", match)
	}
	if match.Reference.ClausePath != "article-3/item-5" ||
		match.Reference.PolicyIdentityID != identityID ||
		match.Reference.ClauseSHA256 != strings.Repeat("b", 64) {
		t.Fatalf("reference = %#v", match.Reference)
	}
}
