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

func TestEnsureCharterRuntimeReleaseSnapshotCopiesPlanAndPublishedRules(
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

	tx, err := pool.Begin(ctx)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = tx.Rollback(context.Background()) })

	releaseID := "rel_runtime_release_test_" + uuid.NewString()[:8]
	if _, err := tx.Exec(ctx, `
		INSERT INTO release (
			release_id, status, manifest, manifest_sha256
		) VALUES ($1, 'STAGING', '{}'::jsonb, $2)`,
		releaseID,
		strings.Repeat("a", 64),
	); err != nil {
		t.Fatal(err)
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO release_scope (
			release_id, province, application_year, category, batch
		) VALUES (
			'rel_charter_import_2751fb088e464dce561c',
			'测试省', 2025, '物理类', '本科批'
		)
		ON CONFLICT DO NOTHING`); err != nil {
		t.Fatal(err)
	}

	if err := ensureCharterRuntimeReleaseSnapshot(
		ctx,
		tx,
		releaseID,
		[]string{"湖南"},
		2025,
		"test-reviewer",
	); err != nil {
		t.Fatal(err)
	}

	var plans, scoreRows, lineageRows, rules int
	var selectedScopes, unrelatedScopes int
	if err := tx.QueryRow(ctx, `
		SELECT COUNT(*)
		FROM enrollment_plan
		WHERE release_id = $1
		  AND province = '湖南'
		  AND year = 2025`,
		releaseID,
	).Scan(&plans); err != nil {
		t.Fatal(err)
	}
	if err := tx.QueryRow(ctx, `
		SELECT COUNT(*)
		FROM score_rank_map
		WHERE release_id = $1
		  AND province = '湖南'
		  AND year = 2025`,
		releaseID,
	).Scan(&scoreRows); err != nil {
		t.Fatal(err)
	}
	if err := tx.QueryRow(ctx, `
		SELECT COUNT(*)
		FROM admission_group_lineage
		WHERE release_id = $1
		  AND target_year = 2025`,
		releaseID,
	).Scan(&lineageRows); err != nil {
		t.Fatal(err)
	}
	if err := tx.QueryRow(ctx, `
		SELECT COUNT(*)
		FROM rule_version
		WHERE release_id = $1
		  AND review_status = 'PUBLISHED'`,
		releaseID,
	).Scan(&rules); err != nil {
		t.Fatal(err)
	}
	if err := tx.QueryRow(ctx, `
		SELECT COUNT(*)
		FROM release_scope
		WHERE release_id = $1
		  AND province = '湖南'
		  AND application_year = 2025`,
		releaseID,
	).Scan(&selectedScopes); err != nil {
		t.Fatal(err)
	}
	if err := tx.QueryRow(ctx, `
		SELECT COUNT(*)
		FROM release_scope
		WHERE release_id = $1
		  AND province = '测试省'`,
		releaseID,
	).Scan(&unrelatedScopes); err != nil {
		t.Fatal(err)
	}
	if plans == 0 ||
		scoreRows == 0 ||
		lineageRows == 0 ||
		rules == 0 ||
		selectedScopes == 0 ||
		unrelatedScopes != 0 {
		t.Fatalf(
			"runtime release scope mismatch: plans=%d scores=%d lineage=%d rules=%d selected_scopes=%d unrelated_scopes=%d",
			plans,
			scoreRows,
			lineageRows,
			rules,
			selectedScopes,
			unrelatedScopes,
		)
	}
}

func TestCreateEligibilityAdvisoryPublicationsUsesSinglePlanSnapshot(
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

	tx, err := pool.Begin(ctx)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = tx.Rollback(context.Background()) })

	var batchID, batchReleaseID, docID, advisoryID, advisoryHash string
	var sourceReleaseID, sourceSnapshot string
	var universityID int64
	var applicationYear int
	var majorNames []string
	if err := tx.QueryRow(ctx, `
		SELECT batch.batch_id::text, batch.release_id,
		       batch.source_snapshot_sha256,
		       advisory.doc_id, advisory.advisory_id::text,
		       advisory.content_sha256::text,
		       advisory.major_names,
		       revision.university_id, revision.application_year,
		       plan.release_id
		FROM eligibility_advisory advisory
		JOIN rule_extraction_batch batch
		  ON batch.batch_id = advisory.batch_id
		JOIN charter_revision revision
		  ON revision.revision_id = advisory.revision_id
		JOIN LATERAL (
		    SELECT candidate.release_id
		    FROM enrollment_plan candidate
		    JOIN release candidate_release
		      ON candidate_release.release_id = candidate.release_id
		    WHERE candidate.university_id = revision.university_id
		      AND candidate.year = revision.application_year
		      AND candidate.province = '湖南'
		      AND candidate.major_name = ANY(advisory.major_names)
		      AND candidate.plan_program_type = 'NORMAL'
		      AND candidate_release.status = 'PUBLISHED'
		      AND candidate_release.revoked_at IS NULL
		      AND EXISTS (
		          SELECT 1
		          FROM score_rank_map score
		          WHERE score.release_id = candidate.release_id
		            AND score.province = '湖南'
		            AND score.year = revision.application_year
		      )
		    ORDER BY candidate_release.published_at DESC NULLS LAST,
		             candidate.release_id DESC
		    LIMIT 1
		) plan ON TRUE
		WHERE advisory.review_status = 'APPROVED'
		  AND advisory.scope_basis = 'NAMED_MAJORS'
		  AND NOT EXISTS (
		      SELECT 1
		      FROM eligibility_advisory_binding existing_binding
		      WHERE existing_binding.advisory_id =
		            advisory.advisory_id
		  )
		ORDER BY advisory.created_at, advisory.advisory_id
		LIMIT 1`,
	).Scan(
		&batchID,
		&batchReleaseID,
		&sourceSnapshot,
		&docID,
		&advisoryID,
		&advisoryHash,
		&majorNames,
		&universityID,
		&applicationYear,
		&sourceReleaseID,
	); err != nil {
		t.Fatal(err)
	}

	duplicateReleaseID := "rel_advisory_plan_" + uuid.NewString()[:8]
	if _, err := tx.Exec(ctx, `
		INSERT INTO release (
			release_id, status, manifest, manifest_sha256,
			published_at
		) VALUES (
			$1, 'PUBLISHED', '{}'::jsonb, $2,
			clock_timestamp() + interval '1 day'
		)`,
		duplicateReleaseID,
		strings.Repeat("c", 64),
	); err != nil {
		t.Fatal(err)
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO enrollment_plan (
			university_id, major_id, province, year, category, batch,
			university_code, university_name, major_group, major_code,
			major_name, plan_count, subject_req, duration, tuition,
			created_at, release_id, plan_program_type
		)
		SELECT university_id, major_id, province, year, category, batch,
		       university_code, university_name, major_group, major_code,
		       major_name, plan_count, subject_req, duration, tuition,
		       created_at, $5, plan_program_type
		FROM enrollment_plan
		WHERE release_id = $1
		  AND university_id = $2
		  AND year = $3
		  AND province = '湖南'
		  AND major_name = ANY($4::text[])
		  AND plan_program_type = 'NORMAL'`,
		sourceReleaseID,
		universityID,
		applicationYear,
		majorNames,
		duplicateReleaseID,
	); err != nil {
		t.Fatal(err)
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO score_rank_map (
			province, year, category, batch, control_score, score,
			score_range, segment_count, cumulative_count, rank_range,
			release_id
		)
		SELECT province, year, category, batch, control_score, score,
		       score_range, segment_count, cumulative_count, rank_range,
		       $3
		FROM score_rank_map
		WHERE release_id = $1
		  AND province = '湖南'
		  AND year = $2
		LIMIT 1`,
		sourceReleaseID,
		applicationYear,
		duplicateReleaseID,
	); err != nil {
		t.Fatal(err)
	}

	ruleSetID := uuid.NewString()
	if _, err := tx.Exec(ctx, `
		INSERT INTO charter_rule_set (
			rule_set_id, batch_id, doc_id, revision, status,
			selected_provinces, rule_count, rules_sha256,
			source_snapshot_sha256, approved_by
		) VALUES (
			$1::uuid, $2::uuid, $3,
			COALESCE((
			    SELECT MAX(revision)
			    FROM charter_rule_set
			    WHERE batch_id = $2::uuid AND doc_id = $3
			), 0) + 1,
			'PROJECTING', ARRAY['湖南'], 1, $4, $5, 'test-reviewer'
		)`,
		ruleSetID,
		batchID,
		docID,
		strings.Repeat("a", 64),
		sourceSnapshot,
	); err != nil {
		t.Fatal(err)
	}

	err = createEligibilityAdvisoryPublications(
		ctx,
		tx,
		ruleSetID,
		batchID,
		docID,
		[]string{"湖南"},
		[]CharterEligibilityAdvisory{{
			AdvisoryID:    advisoryID,
			ReviewStatus:  "APPROVED",
			ScopeBasis:    "NAMED_MAJORS",
			MajorNames:    majorNames,
			ContentSHA256: advisoryHash,
		}},
	)
	if err != nil {
		t.Fatalf("create advisory publications: %v", err)
	}

	var bindings int
	var bindingReleaseIDs []string
	if err := tx.QueryRow(ctx, `
		SELECT COUNT(*)::int,
		       COALESCE(
		           array_agg(DISTINCT release_id ORDER BY release_id),
		           ARRAY[]::text[]
		       )
		FROM eligibility_advisory_binding
		WHERE rule_set_id = $1::uuid`,
		ruleSetID,
	).Scan(&bindings, &bindingReleaseIDs); err != nil {
		t.Fatal(err)
	}
	if bindings == 0 ||
		len(bindingReleaseIDs) != 1 ||
		bindingReleaseIDs[0] != batchReleaseID {
		t.Fatalf(
			"advisory bindings = %d releases=%v target=%s",
			bindings,
			bindingReleaseIDs,
			batchReleaseID,
		)
	}
}
