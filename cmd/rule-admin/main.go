package main

import (
	"context"
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"flag"
	"fmt"
	"os"
	"sort"
	"strings"
	"time"
	"unicode"
	"unicode/utf8"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
	"golang.org/x/crypto/argon2"
	"golang.org/x/text/unicode/norm"

	"github.com/choucisan/ai-gaokao-counselor/internal/algo/biz"
	"github.com/choucisan/ai-gaokao-counselor/internal/algo/data"
)

func main() {
	if len(os.Args) < 2 {
		usage()
	}
	command := os.Args[1]
	flags := flag.NewFlagSet(command, flag.ExitOnError)
	dsn := flags.String("dsn", os.Getenv("ALGO_DATA_DSN"), "PostgreSQL DSN")
	switch command {
	case "review":
		runRuleTransition(flags, dsn, "REVIEWED")
	case "publish":
		runRuleTransition(flags, dsn, "PUBLISHED")
	case "revoke":
		runRuleTransition(flags, dsn, "REVOKED")
	case "attest-coverage":
		runCoverageAttestation(flags, dsn)
	case "approve-candidate":
		runApproveCandidate(flags, dsn)
	case "promote-candidate":
		runPromoteCandidate(flags, dsn)
	case "provision-employee":
		runProvisionEmployee(flags, dsn, false)
	case "provision-acceptance-employee":
		runProvisionEmployee(flags, dsn, true)
	case "grant-employee-role":
		runGrantEmployeeRole(flags, dsn)
	case "revoke-employee-role":
		runRevokeEmployeeRole(flags, dsn)
	case "disable-employee":
		runDisableEmployee(flags, dsn)
	case "enable-employee":
		runEnableEmployee(flags, dsn)
	case "reissue-employee-setup":
		runReissueEmployeeSetup(flags, dsn)
	case "list-employees":
		runListEmployees(flags, dsn)
	case "resolve-binding-exception":
		runResolveBindingException(flags, dsn)
	case "reset-charter-rules":
		runResetCharterRules(flags, dsn)
	case "reset-charter-materials":
		runResetCharterMaterials(flags, dsn)
	case "activate-rule-province":
		runActivateRuleProvince(flags, dsn)
	case "suspend-rule-province":
		runSuspendRuleProvince(flags, dsn)
	default:
		usage()
	}
}

func runProvisionEmployee(flags *flag.FlagSet, dsn *string, acceptanceOnly bool) {
	username := flags.String("username", "", "employee username")
	displayName := flags.String("display-name", "内部员工", "employee display name")
	rolesValue := flags.String("roles", "", "comma-separated employee roles")
	actor := flags.String("actor", "", "operator")
	setupMinutes := flags.Int("setup-minutes", 30, "setup credential lifetime in minutes")
	_ = flags.Parse(os.Args[2:])
	require(*dsn != "", "--dsn or ALGO_DATA_DSN is required")
	require(strings.TrimSpace(*username) != "", "--username is required")
	require(strings.TrimSpace(*actor) != "", "--actor is required")
	require(*setupMinutes >= 5 && *setupMinutes <= 120, "--setup-minutes must be 5..120")
	roles := parseEmployeeRoles(*rolesValue)
	require(len(roles) > 0, "--roles must contain at least one employee role")
	normalizedUsername := normalizeAdminUsername(*username)
	require(validEmployeeUsername(normalizedUsername), "invalid employee username")
	displayNameValue := norm.NFC.String(strings.TrimSpace(*displayName))
	require(displayNameValue != "", "--display-name is required")
	require(utf8.RuneCountInString(displayNameValue) <= 40, "--display-name is too long")

	ctx := context.Background()
	pool := connect(*dsn)
	defer pool.Close()
	if acceptanceOnly {
		requireAcceptanceDatabase(ctx, pool)
	}
	setupToken, err := randomAdminToken()
	if err != nil {
		fail(err)
	}
	now := time.Now().UTC()
	expiresAt := now.Add(time.Duration(*setupMinutes) * time.Minute)
	employeeID := uuid.NewString()
	tx, err := pool.Begin(ctx)
	if err != nil {
		fail(err)
	}
	defer func() { _ = tx.Rollback(ctx) }()
	if _, err := tx.Exec(ctx, `
		INSERT INTO employee_account (
		    employee_id, username, username_normalized, display_name,
		    status, setup_token_hash, setup_expires_at
		)
		VALUES ($1::uuid, $2, $3, $4, 'PENDING_SETUP', $5, $6)
	`, employeeID, strings.TrimSpace(*username), normalizedUsername,
		displayNameValue, hashAdminToken(setupToken), expiresAt); err != nil {
		fail(err)
	}
	for _, role := range roles {
		if _, err := tx.Exec(ctx, `
			INSERT INTO employee_role (employee_id, role, granted_by)
			VALUES ($1::uuid, $2, $3)
		`, employeeID, role, strings.TrimSpace(*actor)); err != nil {
			fail(err)
		}
	}
	if err := insertAdminSecurityEvent(
		ctx,
		tx,
		employeeID,
		"EMPLOYEE_PROVISIONED",
		*actor,
		map[string]any{"roles": roles},
	); err != nil {
		fail(err)
	}
	if err := tx.Commit(ctx); err != nil {
		fail(err)
	}
	writeJSON(map[string]any{
		"employee_id":      employeeID,
		"username":         strings.TrimSpace(*username),
		"display_name":     displayNameValue,
		"roles":            roles,
		"setup_token":      setupToken,
		"setup_expires_at": expiresAt,
	})
}

func runGrantEmployeeRole(flags *flag.FlagSet, dsn *string) {
	employeeID := flags.String("employee-id", "", "employee UUID")
	role := flags.String(
		"role",
		"",
		"RULE_REVIEWER, RULE_PUBLISHER, or DATA_GOVERNANCE",
	)
	actor := flags.String("actor", "", "operator")
	_ = flags.Parse(os.Args[2:])
	require(*dsn != "", "--dsn or ALGO_DATA_DSN is required")
	require(*employeeID != "", "--employee-id is required")
	require(
		adminRoleValid(*role),
		"--role must be RULE_REVIEWER, RULE_PUBLISHER, or DATA_GOVERNANCE",
	)
	require(strings.TrimSpace(*actor) != "", "--actor is required")
	pool := connect(*dsn)
	defer pool.Close()
	ctx := context.Background()
	tx, err := pool.Begin(ctx)
	if err != nil {
		fail(err)
	}
	defer func() { _ = tx.Rollback(ctx) }()
	tag, err := tx.Exec(
		ctx,
		`INSERT INTO employee_role (
		     employee_id, role, granted_by
		 )
		 SELECT employee_id, $2, $3
		 FROM employee_account
		 WHERE employee_id = $1::uuid
		   AND status IN ('PENDING_SETUP', 'ACTIVE')
		 ON CONFLICT (employee_id, role) DO UPDATE
		 SET granted_by = EXCLUDED.granted_by,
		     granted_at = clock_timestamp()`,
		*employeeID,
		*role,
		*actor,
	)
	if err != nil {
		fail(err)
	}
	if tag.RowsAffected() != 1 {
		fail(fmt.Errorf("usable employee was not found"))
	}
	if err := insertAdminSecurityEvent(
		ctx,
		tx,
		*employeeID,
		"EMPLOYEE_ROLE_GRANTED",
		*actor,
		map[string]any{"role": *role},
	); err != nil {
		fail(err)
	}
	if err := tx.Commit(ctx); err != nil {
		fail(err)
	}
	writeJSON(map[string]any{
		"employee_id": *employeeID,
		"role":        *role,
		"granted_by":  *actor,
	})
}

func runRevokeEmployeeRole(flags *flag.FlagSet, dsn *string) {
	employeeID := flags.String("employee-id", "", "employee UUID")
	role := flags.String(
		"role",
		"",
		"RULE_REVIEWER, RULE_PUBLISHER, or DATA_GOVERNANCE",
	)
	actor := flags.String("actor", "", "operator")
	_ = flags.Parse(os.Args[2:])
	require(*dsn != "", "--dsn or ALGO_DATA_DSN is required")
	require(*employeeID != "", "--employee-id is required")
	require(strings.TrimSpace(*actor) != "", "--actor is required")
	require(
		adminRoleValid(*role),
		"--role must be RULE_REVIEWER, RULE_PUBLISHER, or DATA_GOVERNANCE",
	)
	pool := connect(*dsn)
	defer pool.Close()
	ctx := context.Background()
	tx, err := pool.Begin(ctx)
	if err != nil {
		fail(err)
	}
	defer func() { _ = tx.Rollback(ctx) }()
	tag, err := tx.Exec(
		ctx,
		`DELETE FROM employee_role
		 WHERE employee_id = $1::uuid AND role = $2`,
		*employeeID,
		*role,
	)
	if err != nil {
		fail(err)
	}
	if err := insertAdminSecurityEvent(
		ctx,
		tx,
		*employeeID,
		"EMPLOYEE_ROLE_REVOKED",
		*actor,
		map[string]any{"role": *role, "removed": tag.RowsAffected()},
	); err != nil {
		fail(err)
	}
	if err := tx.Commit(ctx); err != nil {
		fail(err)
	}
	writeJSON(map[string]any{
		"employee_id": *employeeID,
		"role":        *role,
		"removed":     tag.RowsAffected(),
	})
}

func adminRoleValid(role string) bool {
	switch role {
	case "RULE_REVIEWER", "RULE_PUBLISHER", "DATA_GOVERNANCE":
		return true
	default:
		return false
	}
}

func runResolveBindingException(flags *flag.FlagSet, dsn *string) {
	clusterID := flags.String("cluster-id", "", "binding exception cluster id")
	employeeID := flags.String("employee-id", "", "data governance employee UUID")
	kindFlag := flags.String(
		"kind",
		"",
		"ALIAS_TO_MAJOR, NO_PLAN_MATCH_CONFIRMED, or MANUAL_REVIEW_REQUIRED",
	)
	targetMajorNameFlag := flags.String(
		"target-major-name",
		"",
		"canonical target major name for ALIAS_TO_MAJOR",
	)
	reasonFlag := flags.String("reason", "", "resolution reason")
	idempotencyKeyFlag := flags.String(
		"idempotency-key",
		"",
		"idempotency key",
	)
	_ = flags.Parse(os.Args[2:])
	kind := strings.ToUpper(strings.TrimSpace(*kindFlag))
	targetMajorName := strings.TrimSpace(*targetMajorNameFlag)
	reason := strings.TrimSpace(*reasonFlag)
	idempotencyKey := strings.TrimSpace(*idempotencyKeyFlag)
	require(*dsn != "", "--dsn or ALGO_DATA_DSN is required")
	require(strings.TrimSpace(*clusterID) != "", "--cluster-id is required")
	require(strings.TrimSpace(*employeeID) != "", "--employee-id is required")
	require(reason != "", "--reason is required")
	require(idempotencyKey != "", "--idempotency-key is required")
	require(
		bindingResolutionKindValid(kind, targetMajorName),
		"invalid resolution kind or target major name",
	)

	ctx := context.Background()
	pool := connect(*dsn)
	defer pool.Close()
	tx, err := pool.Begin(ctx)
	if err != nil {
		fail(err)
	}
	defer func() { _ = tx.Rollback(ctx) }()

	var clusterKind, clusterStatus string
	err = tx.QueryRow(ctx, `
		SELECT kind, status
		FROM rule_binding_exception_cluster
		WHERE cluster_id = $1
		FOR UPDATE`,
		*clusterID,
	).Scan(&clusterKind, &clusterStatus)
	if err != nil {
		fail(err)
	}
	if clusterStatus != "OPEN" {
		fail(fmt.Errorf("cluster is not open: %s", clusterStatus))
	}
	require(
		bindingResolutionCompatible(clusterKind, kind),
		"resolution kind is incompatible with cluster kind",
	)
	var roleExists bool
	if err := tx.QueryRow(ctx, `
		SELECT EXISTS (
			SELECT 1
			FROM employee_role role
			JOIN employee_account employee
			  ON employee.employee_id = role.employee_id
			WHERE role.employee_id = $1::uuid
			  AND role.role = 'DATA_GOVERNANCE'
			  AND employee.status = 'ACTIVE'
		)`,
		*employeeID,
	).Scan(&roleExists); err != nil {
		fail(err)
	}
	if !roleExists {
		fail(fmt.Errorf("active DATA_GOVERNANCE role is required"))
	}
	resolutionID := uuid.NewString()
	var target any
	if kind == "ALIAS_TO_MAJOR" {
		target = targetMajorName
	}
	tag, err := tx.Exec(ctx, `
		INSERT INTO rule_binding_exception_resolution (
			resolution_id, cluster_id, resolution_kind,
			target_major_name, resolution_reason,
			reviewed_by, idempotency_key
		) VALUES (
			$1::uuid, $2, $3, $4, $5, $6::uuid, $7
		)
		ON CONFLICT (cluster_id) DO NOTHING`,
		resolutionID,
		*clusterID,
		kind,
		target,
		reason,
		*employeeID,
		idempotencyKey,
	)
	if err != nil {
		fail(err)
	}
	if tag.RowsAffected() == 0 {
		fail(fmt.Errorf("cluster already has a resolution"))
	}
	nextStatus := "RESOLVED"
	if kind == "MANUAL_REVIEW_REQUIRED" {
		nextStatus = "DISMISSED"
	}
	if _, err := tx.Exec(ctx, `
		UPDATE rule_binding_exception_cluster
		SET status = $2,
		    updated_at = clock_timestamp()
		WHERE cluster_id = $1`,
		*clusterID,
		nextStatus,
	); err != nil {
		fail(err)
	}
	if err := tx.Commit(ctx); err != nil {
		fail(err)
	}
	writeJSON(map[string]any{
		"cluster_id":        *clusterID,
		"resolution_id":     resolutionID,
		"resolution_kind":   kind,
		"target_major_name": targetMajorName,
		"cluster_status":    nextStatus,
		"reviewed_by":       *employeeID,
	})
}

func bindingResolutionKindValid(kind, targetMajorName string) bool {
	switch kind {
	case "ALIAS_TO_MAJOR":
		return strings.TrimSpace(targetMajorName) != ""
	case "NO_PLAN_MATCH_CONFIRMED", "MANUAL_REVIEW_REQUIRED":
		return strings.TrimSpace(targetMajorName) == ""
	default:
		return false
	}
}

func bindingResolutionCompatible(clusterKind, resolutionKind string) bool {
	switch resolutionKind {
	case "ALIAS_TO_MAJOR":
		return clusterKind == "MISSING_MAJOR" ||
			clusterKind == "AMBIGUOUS_MAJOR"
	default:
		return true
	}
}

func runResetCharterRules(flags *flag.FlagSet, dsn *string) {
	confirmFlag := flags.String(
		"confirm",
		"",
		"must equal RESET_CHARTER_RULES",
	)
	_ = flags.Parse(os.Args[2:])
	confirm := strings.TrimSpace(*confirmFlag)
	require(*dsn != "", "--dsn or ALGO_DATA_DSN is required")
	require(
		confirm == "RESET_CHARTER_RULES",
		"--confirm must equal RESET_CHARTER_RULES",
	)
	ctx := context.Background()
	pool := connect(*dsn)
	defer pool.Close()
	var database string
	if err := pool.QueryRow(ctx, "SELECT current_database()").Scan(&database); err != nil {
		fail(err)
	}
	lowerDatabase := strings.ToLower(database)
	if !strings.Contains(lowerDatabase, "acceptance") &&
		!strings.Contains(lowerDatabase, "test") &&
		!strings.Contains(lowerDatabase, "migration") {
		fail(fmt.Errorf("refusing non-acceptance database: %s", database))
	}
	tx, err := pool.Begin(ctx)
	if err != nil {
		fail(err)
	}
	defer func() { _ = tx.Rollback(ctx) }()
	// This command is an explicit, confirmed reset of an acceptance/test/
	// migration database. Immutable audit triggers must not block the
	// controlled cleanup; SET LOCAL reverts automatically on commit/rollback.
	if _, err := tx.Exec(ctx, "SET LOCAL session_replication_role = replica"); err != nil {
		fail(err)
	}
	statements := []string{
		"DELETE FROM rule_manual_exclusion",
		"DELETE FROM rule_source_unit_exception_resolution",
		"DELETE FROM rule_extraction_feedback_evidence",
		"DELETE FROM rule_reextraction_job_unit",
		"DELETE FROM rule_reextraction_job",
		"DELETE FROM rule_extraction_feedback_unit",
		"DELETE FROM rule_extraction_feedback",
		"DELETE FROM rule_extraction_experience",
		"DELETE FROM rule_extraction_document_review",
		"DELETE FROM rule_extraction_review_attestation",
		"DELETE FROM rule_extraction_omission_audit",
		"DELETE FROM rule_source_unit_candidate",
		"DELETE FROM rule_source_unit_disposition_revision",
		"DELETE FROM rule_source_unit_disposition",
		"DELETE FROM rule_evidence",
		"DELETE FROM rule_major_scope_compilation",
		"DELETE FROM rule_extraction_semantic_member",
		"DELETE FROM rule_extraction_semantic_rule",
		"DELETE FROM rule_extraction_candidate_revision",
		"DELETE FROM rule_extraction_candidate",
		"DELETE FROM rule_extraction_coverage",
		"DELETE FROM rule_source_unit",
		"DELETE FROM rule_scope_verification_signoff",
		"DELETE FROM rule_scope_verification_member",
		"DELETE FROM rule_scope_verification",
		"DELETE FROM rule_review_coverage_signoff",
		"DELETE FROM rule_review_quality_gate",
		"DELETE FROM rule_review_member",
		"DELETE FROM rule_review_event",
		"DELETE FROM rule_review_task",
		"DELETE FROM rule_scope_confirmation",
		"DELETE FROM rule_lifecycle_event",
		"DELETE FROM charter_rule_execution_snapshot",
		"DELETE FROM charter_rule_high_risk_review",
		"DELETE FROM charter_rule_extraction_eval_attestation",
		"DELETE FROM charter_rule_extraction_shadow_attestation",
		"DELETE FROM charter_rule_set_approval_attestation",
		"DELETE FROM charter_rule_set_view_confirmation",
		"DELETE FROM charter_rule_projection_job",
		"DELETE FROM eligibility_advisory_binding",
		"DELETE FROM charter_rule_set_advisory",
		"DELETE FROM charter_rule_set_candidate",
		"DELETE FROM charter_rule_set",
		"DELETE FROM eligibility_advisory_review_event",
		"DELETE FROM eligibility_advisory_evidence",
		"DELETE FROM eligibility_advisory_policy_reference",
		"DELETE FROM eligibility_advisory",
		"DELETE FROM rule_audit_resolution",
		"DELETE FROM rule_binding_alias_suggestion",
		"DELETE FROM rule_binding_exception_resolution",
		"DELETE FROM rule_binding_exception_member",
		"DELETE FROM rule_binding_exception_cluster",
		"DELETE FROM rule_binding_sample",
		"DELETE FROM rule_province_activation",
		"DELETE FROM rule_coverage",
		"DELETE FROM rule_coverage_attestation",
		"DELETE FROM rule_review_plan",
		"DELETE FROM rule_extraction_batch",
		"DELETE FROM rule_template_plan_binding",
		"DELETE FROM major_class_resolution_event",
		"DELETE FROM major_class_resolution",
		"DELETE FROM rule_template",
		"DELETE FROM rule_version",
	}
	deleted := map[string]int64{}
	for _, statement := range statements {
		tag, err := tx.Exec(ctx, statement)
		if err != nil {
			fail(err)
		}
		deleted[strings.TrimPrefix(statement, "DELETE FROM ")] =
			tag.RowsAffected()
	}
	if err := tx.Commit(ctx); err != nil {
		fail(err)
	}
	writeJSON(map[string]any{
		"database": database,
		"deleted":  deleted,
	})
}

type ruleProvinceProjectionQuality struct {
	QualityStatus      string
	SampleStatus       string
	AdapterVersion     string
	AdapterSHA256      string
	PlanSnapshotSHA256 string
}

type ruleProvinceActivationEvidence struct {
	AdapterVersion     string
	AdapterSHA256      string
	PlanSnapshotSHA256 string
}

func evaluateRuleProvinceActivation(
	rows []ruleProvinceProjectionQuality,
) (ruleProvinceActivationEvidence, []string) {
	if len(rows) == 0 {
		return ruleProvinceActivationEvidence{}, []string{"NO_PROJECTIONS"}
	}
	blockers := []string{}
	adapterVersions := map[string]bool{}
	adapterSHAs := map[string]bool{}
	planSHAs := map[string]bool{}
	for _, row := range rows {
		if row.QualityStatus != "CLEAN" {
			blockers = append(
				blockers,
				"PROJECTION_"+strings.ToUpper(row.QualityStatus),
			)
		}
		if row.SampleStatus == "FAILED" {
			blockers = append(blockers, "SAMPLE_FAILED")
		}
		if strings.TrimSpace(row.AdapterVersion) == "" ||
			strings.TrimSpace(row.AdapterSHA256) == "" {
			blockers = append(blockers, "ADAPTER_IDENTITY_MISSING")
		} else {
			adapterVersions[row.AdapterVersion] = true
			adapterSHAs[row.AdapterSHA256] = true
		}
		if strings.TrimSpace(row.PlanSnapshotSHA256) == "" {
			blockers = append(blockers, "PLAN_SNAPSHOT_MISSING")
		} else {
			planSHAs[row.PlanSnapshotSHA256] = true
		}
	}
	if len(adapterVersions) > 1 || len(adapterSHAs) > 1 {
		blockers = append(blockers, "ADAPTER_IDENTITY_CONFLICT")
	}
	blockers = uniqueSortedStrings(blockers)
	if len(blockers) > 0 {
		return ruleProvinceActivationEvidence{}, blockers
	}
	plans := make([]string, 0, len(planSHAs))
	for value := range planSHAs {
		plans = append(plans, value)
	}
	sort.Strings(plans)
	evidenceHash := sha256.Sum256(
		[]byte(strings.Join(plans, "\x00")),
	)
	return ruleProvinceActivationEvidence{
		AdapterVersion:     firstMapKey(adapterVersions),
		AdapterSHA256:      firstMapKey(adapterSHAs),
		PlanSnapshotSHA256: hex.EncodeToString(evidenceHash[:]),
	}, nil
}

func uniqueSortedStrings(values []string) []string {
	seen := map[string]bool{}
	result := make([]string, 0, len(values))
	for _, value := range values {
		if seen[value] {
			continue
		}
		seen[value] = true
		result = append(result, value)
	}
	sort.Strings(result)
	return result
}

func firstMapKey(values map[string]bool) string {
	keys := make([]string, 0, len(values))
	for key := range values {
		keys = append(keys, key)
	}
	sort.Strings(keys)
	if len(keys) == 0 {
		return ""
	}
	return keys[0]
}

func runActivateRuleProvince(flags *flag.FlagSet, dsn *string) {
	releaseID := flags.String("release-id", "", "release ID")
	province := flags.String("province", "", "province")
	applicationYear := flags.Int("application-year", 0, "application year")
	actor := flags.String("actor", "", "operator")
	reason := flags.String("reason", "", "activation reason")
	_ = flags.Parse(os.Args[2:])
	require(*dsn != "", "--dsn or ALGO_DATA_DSN is required")
	require(strings.TrimSpace(*releaseID) != "", "--release-id is required")
	require(strings.TrimSpace(*province) != "", "--province is required")
	require(*applicationYear > 0, "--application-year is required")
	require(strings.TrimSpace(*actor) != "", "--actor is required")
	require(strings.TrimSpace(*reason) != "", "--reason is required")

	ctx := context.Background()
	pool := connect(*dsn)
	defer pool.Close()
	tx, err := pool.Begin(ctx)
	if err != nil {
		fail(err)
	}
	defer func() { _ = tx.Rollback(ctx) }()
	rows, err := tx.Query(ctx, `
		SELECT quality_status, sample_status,
		       COALESCE(adapter_version, ''),
		       COALESCE(adapter_sha256, ''),
		       COALESCE(plan_snapshot_sha256, '')
		FROM rule_template_plan_binding
		WHERE release_id = $1
		  AND province = $2
		  AND application_year = $3
		FOR SHARE`,
		strings.TrimSpace(*releaseID),
		strings.TrimSpace(*province),
		*applicationYear,
	)
	if err != nil {
		fail(err)
	}
	qualities := []ruleProvinceProjectionQuality{}
	for rows.Next() {
		var value ruleProvinceProjectionQuality
		if err := rows.Scan(
			&value.QualityStatus,
			&value.SampleStatus,
			&value.AdapterVersion,
			&value.AdapterSHA256,
			&value.PlanSnapshotSHA256,
		); err != nil {
			rows.Close()
			fail(err)
		}
		qualities = append(qualities, value)
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		fail(err)
	}
	rows.Close()
	evidence, blockers := evaluateRuleProvinceActivation(qualities)
	if len(blockers) > 0 {
		fail(fmt.Errorf(
			"PROVINCE_ACTIVATION_BLOCKED:%s",
			strings.Join(blockers, ","),
		))
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO rule_province_activation (
			release_id, province, application_year,
			status, adapter_version, adapter_sha256,
			plan_snapshot_sha256, activated_by,
			activation_reason, activated_at, updated_at
		) VALUES (
			$1, $2, $3, 'ACTIVE', $4, $5,
			$6, $7, $8, clock_timestamp(), clock_timestamp()
		)
		ON CONFLICT (release_id, province, application_year) DO UPDATE SET
			status = 'ACTIVE',
			adapter_version = EXCLUDED.adapter_version,
			adapter_sha256 = EXCLUDED.adapter_sha256,
			plan_snapshot_sha256 = EXCLUDED.plan_snapshot_sha256,
			activated_by = EXCLUDED.activated_by,
			activation_reason = EXCLUDED.activation_reason,
			activated_at = clock_timestamp(),
			suspended_at = NULL,
			updated_at = clock_timestamp()
	`, strings.TrimSpace(*releaseID), strings.TrimSpace(*province),
		*applicationYear, evidence.AdapterVersion, evidence.AdapterSHA256,
		evidence.PlanSnapshotSHA256, strings.TrimSpace(*actor),
		strings.TrimSpace(*reason)); err != nil {
		fail(err)
	}
	if err := tx.Commit(ctx); err != nil {
		fail(err)
	}
	writeJSON(map[string]any{
		"release_id":           strings.TrimSpace(*releaseID),
		"province":             strings.TrimSpace(*province),
		"application_year":     *applicationYear,
		"status":               "ACTIVE",
		"projection_count":     len(qualities),
		"adapter_version":      evidence.AdapterVersion,
		"adapter_sha256":       evidence.AdapterSHA256,
		"plan_snapshot_sha256": evidence.PlanSnapshotSHA256,
	})
}

func runSuspendRuleProvince(flags *flag.FlagSet, dsn *string) {
	releaseID := flags.String("release-id", "", "release ID")
	province := flags.String("province", "", "province")
	applicationYear := flags.Int("application-year", 0, "application year")
	actor := flags.String("actor", "", "operator")
	reason := flags.String("reason", "", "suspension reason")
	_ = flags.Parse(os.Args[2:])
	require(*dsn != "", "--dsn or ALGO_DATA_DSN is required")
	require(strings.TrimSpace(*releaseID) != "", "--release-id is required")
	require(strings.TrimSpace(*province) != "", "--province is required")
	require(*applicationYear > 0, "--application-year is required")
	require(strings.TrimSpace(*actor) != "", "--actor is required")
	require(strings.TrimSpace(*reason) != "", "--reason is required")
	ctx := context.Background()
	pool := connect(*dsn)
	defer pool.Close()
	tag, err := pool.Exec(ctx, `
		UPDATE rule_province_activation
		SET status = 'SUSPENDED',
		    activation_reason = $4,
		    suspended_at = clock_timestamp(),
		    activated_at = NULL,
		    activated_by = NULL,
		    updated_at = clock_timestamp()
		WHERE release_id = $1
		  AND province = $2
		  AND application_year = $3
		  AND status = 'ACTIVE'`,
		strings.TrimSpace(*releaseID),
		strings.TrimSpace(*province),
		*applicationYear,
		strings.TrimSpace(*reason),
	)
	if err != nil {
		fail(err)
	}
	if tag.RowsAffected() != 1 {
		fail(fmt.Errorf("active province release not found"))
	}
	writeJSON(map[string]any{
		"release_id":       strings.TrimSpace(*releaseID),
		"province":         strings.TrimSpace(*province),
		"application_year": *applicationYear,
		"status":           "SUSPENDED",
		"actor":            strings.TrimSpace(*actor),
		"reason":           strings.TrimSpace(*reason),
	})
}

func runResetCharterMaterials(flags *flag.FlagSet, dsn *string) {
	confirmFlag := flags.String(
		"confirm",
		"",
		"must equal RESET_CHARTER_MATERIALS",
	)
	_ = flags.Parse(os.Args[2:])
	confirm := strings.TrimSpace(*confirmFlag)
	require(*dsn != "", "--dsn or ALGO_DATA_DSN is required")
	require(
		confirm == "RESET_CHARTER_MATERIALS",
		"--confirm must equal RESET_CHARTER_MATERIALS",
	)
	ctx := context.Background()
	pool := connect(*dsn)
	defer pool.Close()
	var database string
	if err := pool.QueryRow(ctx, "SELECT current_database()").Scan(&database); err != nil {
		fail(err)
	}
	lowerDatabase := strings.ToLower(database)
	if !strings.Contains(lowerDatabase, "acceptance") &&
		!strings.Contains(lowerDatabase, "test") &&
		!strings.Contains(lowerDatabase, "migration") {
		fail(fmt.Errorf("refusing non-acceptance database: %s", database))
	}
	tx, err := pool.Begin(ctx)
	if err != nil {
		fail(err)
	}
	defer func() { _ = tx.Rollback(ctx) }()
	// This command is an explicit, confirmed reset of an acceptance/test/
	// migration database. Immutable audit triggers must not block the
	// controlled cleanup; SET LOCAL reverts automatically on commit/rollback.
	if _, err := tx.Exec(ctx, "SET LOCAL session_replication_role = replica"); err != nil {
		fail(err)
	}
	statements := []string{
		"DELETE FROM rule_manual_exclusion",
		"DELETE FROM rule_source_unit_exception_resolution",
		"DELETE FROM rule_extraction_feedback_evidence",
		"DELETE FROM rule_reextraction_job_unit",
		"DELETE FROM rule_reextraction_job",
		"DELETE FROM rule_extraction_feedback_unit",
		"DELETE FROM rule_extraction_feedback",
		"DELETE FROM rule_extraction_experience",
		"DELETE FROM rule_extraction_document_review",
		"DELETE FROM rule_extraction_review_attestation",
		"DELETE FROM rule_extraction_omission_audit",
		"DELETE FROM rule_source_unit_candidate",
		"DELETE FROM rule_source_unit_disposition_revision",
		"DELETE FROM rule_source_unit_disposition",
		"DELETE FROM rule_evidence",
		"DELETE FROM rule_major_scope_compilation",
		"DELETE FROM rule_extraction_semantic_member",
		"DELETE FROM rule_extraction_semantic_rule",
		"DELETE FROM rule_extraction_candidate_revision",
		"DELETE FROM rule_extraction_candidate",
		"DELETE FROM rule_extraction_coverage",
		"DELETE FROM rule_source_unit",
		"DELETE FROM rule_scope_verification_signoff",
		"DELETE FROM rule_scope_verification_member",
		"DELETE FROM rule_scope_verification",
		"DELETE FROM rule_review_coverage_signoff",
		"DELETE FROM rule_review_quality_gate",
		"DELETE FROM rule_review_member",
		"DELETE FROM rule_review_event",
		"DELETE FROM rule_review_task",
		"DELETE FROM rule_scope_confirmation",
		"DELETE FROM rule_lifecycle_event",
		"DELETE FROM charter_rule_execution_snapshot",
		"DELETE FROM charter_rule_high_risk_review",
		"DELETE FROM charter_rule_extraction_eval_attestation",
		"DELETE FROM charter_rule_extraction_shadow_attestation",
		"DELETE FROM charter_rule_set_approval_attestation",
		"DELETE FROM charter_rule_set_view_confirmation",
		"DELETE FROM charter_rule_projection_job",
		"DELETE FROM eligibility_advisory_binding",
		"DELETE FROM charter_rule_set_advisory",
		"DELETE FROM charter_rule_set_candidate",
		"DELETE FROM charter_rule_set",
		"DELETE FROM eligibility_advisory_review_event",
		"DELETE FROM eligibility_advisory_evidence",
		"DELETE FROM eligibility_advisory_policy_reference",
		"DELETE FROM eligibility_advisory",
		"DELETE FROM rule_audit_resolution",
		"DELETE FROM rule_binding_alias_suggestion",
		"DELETE FROM rule_binding_exception_resolution",
		"DELETE FROM rule_binding_exception_member",
		"DELETE FROM rule_binding_exception_cluster",
		"DELETE FROM rule_binding_sample",
		"DELETE FROM rule_province_activation",
		"DELETE FROM rule_coverage",
		"DELETE FROM rule_coverage_attestation",
		"DELETE FROM rule_review_plan",
		"DELETE FROM rule_extraction_batch",
		"DELETE FROM rule_template_plan_binding",
		"DELETE FROM major_class_resolution_event",
		"DELETE FROM major_class_resolution",
		"DELETE FROM rule_template",
		"DELETE FROM rule_version",
		"DELETE FROM release_charter_revision",
		"UPDATE charter_identity SET current_revision_id = NULL",
		"UPDATE charter_revision SET supersedes_revision_id = NULL",
		"DELETE FROM charter_import_event",
		"DELETE FROM charter_import_item",
		"DELETE FROM charter_import_batch",
		"DELETE FROM charter_processing_artifact",
		"DELETE FROM charter_revision",
		"DELETE FROM charter_identity",
		"DELETE FROM policy_chunk",
		"DELETE FROM policy_chunk_set",
		"DELETE FROM policy_applicability",
		"DELETE FROM policy_doc",
		"DELETE FROM charter_chunk",
		"DELETE FROM charter_doc",
	}
	deleted := map[string]int64{}
	for _, statement := range statements {
		tag, err := tx.Exec(ctx, statement)
		if err != nil {
			fail(err)
		}
		key := strings.TrimPrefix(statement, "DELETE FROM ")
		key = strings.TrimPrefix(key, "UPDATE ")
		deleted[key] = tag.RowsAffected()
	}
	if err := tx.Commit(ctx); err != nil {
		fail(err)
	}
	writeJSON(map[string]any{
		"database": database,
		"deleted":  deleted,
	})
}

func runDisableEmployee(flags *flag.FlagSet, dsn *string) {
	employeeID := flags.String("employee-id", "", "employee UUID")
	reason := flags.String("reason", "", "disable reason")
	actor := flags.String("actor", "", "operator")
	_ = flags.Parse(os.Args[2:])
	require(*dsn != "", "--dsn or ALGO_DATA_DSN is required")
	require(strings.TrimSpace(*employeeID) != "", "--employee-id is required")
	require(strings.TrimSpace(*reason) != "", "--reason is required")
	require(strings.TrimSpace(*actor) != "", "--actor is required")
	ctx := context.Background()
	pool := connect(*dsn)
	defer pool.Close()
	tx, err := pool.Begin(ctx)
	if err != nil {
		fail(err)
	}
	defer func() { _ = tx.Rollback(ctx) }()
	now := time.Now().UTC()
	tag, err := tx.Exec(ctx, `
		UPDATE employee_account
		SET status = 'DISABLED',
		    disabled_at = $2,
		    disabled_reason = $3,
		    updated_at = $2
		WHERE employee_id = $1::uuid
		  AND status = 'ACTIVE'
	`, *employeeID, now, strings.TrimSpace(*reason))
	if err != nil {
		fail(err)
	}
	require(tag.RowsAffected() == 1, "employee was not found or already disabled")
	if _, err := tx.Exec(ctx, `
		UPDATE employee_session
		SET revoked_at = COALESCE(revoked_at, $2)
		WHERE employee_id = $1::uuid
	`, *employeeID, now); err != nil {
		fail(err)
	}
	if err := insertAdminSecurityEvent(
		ctx,
		tx,
		*employeeID,
		"EMPLOYEE_DISABLED",
		*actor,
		map[string]any{"reason": strings.TrimSpace(*reason)},
	); err != nil {
		fail(err)
	}
	if err := tx.Commit(ctx); err != nil {
		fail(err)
	}
	writeJSON(map[string]any{"employee_id": *employeeID, "disabled": true})
}

func runEnableEmployee(flags *flag.FlagSet, dsn *string) {
	employeeID := flags.String("employee-id", "", "employee UUID")
	rolesValue := flags.String("roles", "", "confirmed comma-separated employee roles")
	actor := flags.String("actor", "", "operator")
	_ = flags.Parse(os.Args[2:])
	require(*dsn != "", "--dsn or ALGO_DATA_DSN is required")
	require(strings.TrimSpace(*employeeID) != "", "--employee-id is required")
	require(strings.TrimSpace(*actor) != "", "--actor is required")
	roles := parseEmployeeRoles(*rolesValue)
	require(len(roles) > 0, "--roles must contain at least one employee role")
	ctx := context.Background()
	pool := connect(*dsn)
	defer pool.Close()
	tx, err := pool.Begin(ctx)
	if err != nil {
		fail(err)
	}
	defer func() { _ = tx.Rollback(ctx) }()
	now := time.Now().UTC()
	tag, err := tx.Exec(ctx, `
		UPDATE employee_account
		SET status = 'ACTIVE',
		    disabled_at = NULL,
		    disabled_reason = '',
		    updated_at = $2,
		    last_login_at = $2
		WHERE employee_id = $1::uuid
		  AND status = 'DISABLED'
	`, *employeeID, now)
	if err != nil {
		fail(err)
	}
	require(tag.RowsAffected() == 1, "disabled employee was not found")
	if _, err := tx.Exec(ctx, `
		DELETE FROM employee_role WHERE employee_id = $1::uuid
	`, *employeeID); err != nil {
		fail(err)
	}
	for _, role := range roles {
		if _, err := tx.Exec(ctx, `
			INSERT INTO employee_role (employee_id, role, granted_by)
			VALUES ($1::uuid, $2, $3)
		`, *employeeID, role, *actor); err != nil {
			fail(err)
		}
	}
	if err := insertAdminSecurityEvent(
		ctx,
		tx,
		*employeeID,
		"EMPLOYEE_ENABLED",
		*actor,
		map[string]any{"roles": roles},
	); err != nil {
		fail(err)
	}
	if err := tx.Commit(ctx); err != nil {
		fail(err)
	}
	writeJSON(map[string]any{
		"employee_id": *employeeID,
		"enabled":     true,
		"roles":       roles,
	})
}

func runListEmployees(flags *flag.FlagSet, dsn *string) {
	_ = flags.Parse(os.Args[2:])
	require(*dsn != "", "--dsn or ALGO_DATA_DSN is required")
	ctx := context.Background()
	pool := connect(*dsn)
	defer pool.Close()
	rows, err := pool.Query(ctx, `
		SELECT employee.employee_id::text,
		       employee.username,
		       employee.display_name,
		       employee.status,
		       employee.last_login_at,
		       COALESCE(array_agg(role.role ORDER BY role.role)
		                FILTER (WHERE role.role IS NOT NULL), '{}')
		FROM employee_account AS employee
		LEFT JOIN employee_role AS role
		  ON role.employee_id = employee.employee_id
		GROUP BY employee.employee_id
		ORDER BY employee.created_at DESC, employee.employee_id
	`)
	if err != nil {
		fail(err)
	}
	defer rows.Close()
	employees := make([]map[string]any, 0)
	for rows.Next() {
		var employeeID, username, displayName, status string
		var lastLoginAt *time.Time
		var roles []string
		if err := rows.Scan(
			&employeeID,
			&username,
			&displayName,
			&status,
			&lastLoginAt,
			&roles,
		); err != nil {
			fail(err)
		}
		employees = append(employees, map[string]any{
			"employee_id":   employeeID,
			"username":      username,
			"display_name":  displayName,
			"status":        status,
			"last_login_at": lastLoginAt,
			"roles":         roles,
		})
	}
	if err := rows.Err(); err != nil {
		fail(err)
	}
	writeJSON(map[string]any{"employees": employees})
}

func runReissueEmployeeSetup(flags *flag.FlagSet, dsn *string) {
	employeeID := flags.String("employee-id", "", "employee UUID")
	actor := flags.String("actor", "", "operator")
	reason := flags.String("reason", "", "credential reset reason")
	setupMinutes := flags.Int("setup-minutes", 30, "setup credential lifetime in minutes")
	_ = flags.Parse(os.Args[2:])
	require(*dsn != "", "--dsn or ALGO_DATA_DSN is required")
	require(strings.TrimSpace(*employeeID) != "", "--employee-id is required")
	require(strings.TrimSpace(*actor) != "", "--actor is required")
	require(strings.TrimSpace(*reason) != "", "--reason is required")
	require(*setupMinutes >= 5 && *setupMinutes <= 120, "--setup-minutes must be 5..120")
	setupToken, err := randomAdminToken()
	if err != nil {
		fail(err)
	}
	now := time.Now().UTC()
	expiresAt := now.Add(time.Duration(*setupMinutes) * time.Minute)
	ctx := context.Background()
	pool := connect(*dsn)
	defer pool.Close()
	tx, err := pool.Begin(ctx)
	if err != nil {
		fail(err)
	}
	defer func() { _ = tx.Rollback(ctx) }()
	tag, err := tx.Exec(ctx, `
		UPDATE employee_account
		SET password_hash = NULL,
		    status = 'PENDING_SETUP',
		    totp_secret_ciphertext = NULL,
		    setup_token_hash = $2,
		    setup_expires_at = $3,
		    disabled_at = NULL,
		    disabled_reason = '',
		    updated_at = $4
		WHERE employee_id = $1::uuid
		  AND status IN ('PENDING_SETUP', 'ACTIVE')
	`, *employeeID, hashAdminToken(setupToken), expiresAt, now)
	if err != nil {
		fail(err)
	}
	require(tag.RowsAffected() == 1, "employee was not found")
	if _, err := tx.Exec(ctx, `
		DELETE FROM employee_recovery_code WHERE employee_id = $1::uuid
	`, *employeeID); err != nil {
		fail(err)
	}
	if _, err := tx.Exec(ctx, `
		UPDATE employee_session
		SET revoked_at = COALESCE(revoked_at, $2)
		WHERE employee_id = $1::uuid
	`, *employeeID, now); err != nil {
		fail(err)
	}
	if err := insertAdminSecurityEvent(
		ctx,
		tx,
		*employeeID,
		"EMPLOYEE_SETUP_REISSUED",
		*actor,
		map[string]any{"reason": strings.TrimSpace(*reason)},
	); err != nil {
		fail(err)
	}
	if err := tx.Commit(ctx); err != nil {
		fail(err)
	}
	writeJSON(map[string]any{
		"employee_id":      *employeeID,
		"setup_token":      setupToken,
		"setup_expires_at": expiresAt,
	})
}

func parseEmployeeRoles(value string) []string {
	seen := make(map[string]bool)
	roles := make([]string, 0)
	for _, item := range strings.Split(value, ",") {
		role := strings.ToUpper(strings.TrimSpace(item))
		if role == "" {
			continue
		}
		require(adminRoleValid(role), "invalid employee role: "+role)
		if !seen[role] {
			seen[role] = true
			roles = append(roles, role)
		}
	}
	return roles
}

func validEmployeeUsername(value string) bool {
	normalized := norm.NFC.String(strings.TrimSpace(value))
	count := utf8.RuneCountInString(normalized)
	if count < 4 || count > 32 {
		return false
	}
	for _, char := range normalized {
		if !unicode.IsLetter(char) && !unicode.IsNumber(char) &&
			char != '_' && char != '-' {
			return false
		}
	}
	return true
}

func randomAdminToken() (string, error) {
	raw := make([]byte, 32)
	if _, err := rand.Read(raw); err != nil {
		return "", err
	}
	return base64.RawURLEncoding.EncodeToString(raw), nil
}

func hashAdminToken(token string) string {
	sum := sha256.Sum256([]byte(token))
	return hex.EncodeToString(sum[:])
}

func insertAdminSecurityEvent(
	ctx context.Context,
	tx pgx.Tx,
	employeeID string,
	eventType string,
	actor string,
	details map[string]any,
) error {
	encoded, err := json.Marshal(details)
	if err != nil {
		return err
	}
	_, err = tx.Exec(ctx, `
		INSERT INTO employee_security_event (
		    event_id, employee_id, event_type, actor_label, details
		)
		VALUES ($1::uuid, $2::uuid, $3, $4, $5::jsonb)
	`, uuid.NewString(), employeeID, eventType, strings.TrimSpace(actor),
		string(encoded))
	return err
}

func requireAcceptanceDatabase(ctx context.Context, pool *pgxpool.Pool) {
	var database string
	if err := pool.QueryRow(ctx, "SELECT current_database()").Scan(&database); err != nil {
		fail(err)
	}
	lowerDatabase := strings.ToLower(database)
	if !strings.Contains(lowerDatabase, "acceptance") &&
		!strings.Contains(lowerDatabase, "test") &&
		!strings.Contains(lowerDatabase, "migration") {
		fail(fmt.Errorf("refusing non-acceptance database: %s", database))
	}
}

func normalizeAdminUsername(username string) string {
	normalized := norm.NFC.String(strings.TrimSpace(username))
	var builder strings.Builder
	for _, char := range normalized {
		if char <= unicode.MaxASCII {
			builder.WriteRune(unicode.ToLower(char))
		} else {
			builder.WriteRune(char)
		}
	}
	return builder.String()
}

func hashAdminPassword(password string) (string, error) {
	salt := make([]byte, 16)
	if _, err := rand.Read(salt); err != nil {
		return "", err
	}
	key := argon2.IDKey([]byte(password), salt, 3, 64*1024, 2, 32)
	return fmt.Sprintf(
		"$argon2id$v=19$m=%d,t=%d,p=%d$%s$%s",
		64*1024,
		3,
		2,
		base64.RawStdEncoding.EncodeToString(salt),
		base64.RawStdEncoding.EncodeToString(key),
	), nil
}

func runApproveCandidate(flags *flag.FlagSet, dsn *string) {
	candidateID := flags.String("candidate-id", "", "rule extraction candidate id")
	actor := flags.String("actor", "", "reviewer")
	_ = flags.Parse(os.Args[2:])
	require(*dsn != "", "--dsn or ALGO_DATA_DSN is required")
	require(*candidateID != "", "--candidate-id is required")
	require(strings.TrimSpace(*actor) != "", "--actor is required")
	pool := connect(*dsn)
	defer pool.Close()
	tag, err := pool.Exec(
		context.Background(),
		`UPDATE rule_extraction_candidate
		 SET review_status = 'APPROVED',
		     reviewed_by = $2,
		     reviewed_at = COALESCE(reviewed_at, clock_timestamp())
		 WHERE candidate_id = $1
		   AND review_status IN ('PENDING', 'APPROVED')`,
		*candidateID,
		*actor,
	)
	if err != nil {
		fail(err)
	}
	if tag.RowsAffected() != 1 {
		fail(fmt.Errorf("candidate was not found or was rejected"))
	}
	writeJSON(map[string]any{
		"candidate_id":  *candidateID,
		"review_status": "APPROVED",
		"reviewed_by":   *actor,
	})
}

func runPromoteCandidate(flags *flag.FlagSet, dsn *string) {
	candidateID := flags.String("candidate-id", "", "rule extraction candidate id")
	actor := flags.String("actor", "", "compiler actor")
	_ = flags.Parse(os.Args[2:])
	require(*dsn != "", "--dsn or ALGO_DATA_DSN is required")
	require(*candidateID != "", "--candidate-id is required")
	require(strings.TrimSpace(*actor) != "", "--actor is required")
	pool := connect(*dsn)
	defer pool.Close()

	var releaseID, chunkID, sourceSHA, reviewStatus string
	var normalized []byte
	var promotedID *string
	var promotedVersion *int
	err := pool.QueryRow(
		context.Background(),
		`SELECT b.release_id, COALESCE(c.chunk_id, ''), c.source_sha256,
		        c.review_status, COALESCE(c.normalized_rule::text, 'null'),
		        c.promoted_rule_id, c.promoted_rule_version
		 FROM rule_extraction_candidate c
		 JOIN rule_extraction_batch b ON b.batch_id = c.batch_id
		 WHERE c.candidate_id = $1`,
		*candidateID,
	).Scan(
		&releaseID,
		&chunkID,
		&sourceSHA,
		&reviewStatus,
		&normalized,
		&promotedID,
		&promotedVersion,
	)
	if err != nil {
		fail(err)
	}
	if promotedID != nil && promotedVersion != nil {
		writeJSON(map[string]any{
			"candidate_id": *candidateID,
			"rule_id":      *promotedID,
			"rule_version": *promotedVersion,
			"status":       "ALREADY_PROMOTED",
		})
		return
	}
	if reviewStatus != "APPROVED" {
		fail(fmt.Errorf("candidate must be APPROVED before promotion"))
	}
	var payload struct {
		RuleKey               string             `json:"rule_key"`
		RuleType              string             `json:"rule_type"`
		Scope                 biz.RuleScope      `json:"scope"`
		RequiredProfileFields []string           `json:"required_profile_fields"`
		Expression            biz.RuleExpression `json:"expression"`
		ReasonCode            string             `json:"reason_code"`
	}
	if err := json.Unmarshal(normalized, &payload); err != nil {
		fail(fmt.Errorf("decode normalized rule: %w", err))
	}
	if strings.TrimSpace(payload.RuleKey) == "" ||
		strings.TrimSpace(payload.RuleType) == "" ||
		strings.TrimSpace(payload.ReasonCode) == "" {
		fail(fmt.Errorf("normalized rule is incomplete"))
	}
	ruleID := "extracted-" + *candidateID
	repo := data.NewRuleLifecycleRepo(data.NewDataFromPool(pool))
	err = repo.CreateDraft(context.Background(), data.RuleDraft{
		RuleID:                ruleID,
		Version:               1,
		RuleKey:               payload.RuleKey,
		RuleType:              payload.RuleType,
		Scope:                 payload.Scope,
		RequiredProfileFields: payload.RequiredProfileFields,
		Expression:            payload.Expression,
		OutcomeWhenTrue:       biz.OutcomeFail,
		ReasonCode:            payload.ReasonCode,
		SourceEvidence: []biz.EvidenceRef{{
			EvidenceID:   "chunk:" + chunkID,
			EvidenceType: "DOCUMENT",
			ReleaseID:    releaseID,
			ContentSHA:   sourceSHA,
		}},
		CreatedBy: *actor,
	})
	if err != nil {
		var exists bool
		if checkErr := pool.QueryRow(
			context.Background(),
			`SELECT EXISTS (
				SELECT 1 FROM rule_version
				WHERE rule_id = $1 AND version = 1
			 )`,
			ruleID,
		).Scan(&exists); checkErr != nil || !exists {
			fail(err)
		}
	}
	tag, err := pool.Exec(
		context.Background(),
		`UPDATE rule_extraction_candidate
		 SET promoted_rule_id = $2, promoted_rule_version = 1
		 WHERE candidate_id = $1
		   AND promoted_rule_id IS NULL`,
		*candidateID,
		ruleID,
	)
	if err != nil {
		fail(err)
	}
	if tag.RowsAffected() != 1 {
		fail(fmt.Errorf("candidate promotion raced with another import"))
	}
	writeJSON(map[string]any{
		"candidate_id": *candidateID,
		"rule_id":      ruleID,
		"rule_version": 1,
		"status":       "DRAFT",
	})
}

func runRuleTransition(flags *flag.FlagSet, dsn *string, target string) {
	ruleID := flags.String("rule-id", "", "rule id")
	version := flags.Int("version", 0, "rule version")
	actor := flags.String("actor", "", "reviewer or publisher")
	expected := flags.String("expected", "", "expected current state")
	releaseID := flags.String("release-id", "", "target release")
	reason := flags.String("reason", "", "revoke reason")
	_ = flags.Parse(os.Args[2:])
	require(*dsn != "", "--dsn or ALGO_DATA_DSN is required")
	require(strings.TrimSpace(*ruleID) != "", "--rule-id is required")
	require(*version > 0, "--version must be positive")
	require(strings.TrimSpace(*actor) != "", "--actor is required")
	if *expected == "" {
		switch target {
		case "REVIEWED":
			*expected = "DRAFT"
		case "PUBLISHED":
			*expected = "REVIEWED"
		case "REVOKED":
			*expected = "PUBLISHED"
		}
	}
	pool := connect(*dsn)
	defer pool.Close()
	repo := data.NewRuleLifecycleRepo(data.NewDataFromPool(pool))
	err := repo.Transition(context.Background(), data.RuleTransition{
		RuleID:        *ruleID,
		Version:       *version,
		ExpectedState: *expected,
		TargetState:   target,
		Actor:         *actor,
		ReleaseID:     *releaseID,
		Reason:        *reason,
	})
	if err != nil {
		fail(err)
	}
	writeJSON(map[string]any{
		"rule_id":      *ruleID,
		"version":      *version,
		"target_state": target,
		"release_id":   *releaseID,
		"actor":        *actor,
		"expected":     *expected,
	})
}

func runCoverageAttestation(flags *flag.FlagSet, dsn *string) {
	releaseID := flags.String("release-id", "", "target release")
	batchID := flags.String("batch-id", "", "rule extraction batch id")
	ruleType := flags.String("rule-type", "", "published rule type")
	scopeJSON := flags.String("scope-json", "{}", "JSON eligibility scope")
	actor := flags.String("actor", "", "reviewer")
	notes := flags.String("notes", "", "coverage proof notes")
	_ = flags.Parse(os.Args[2:])
	require(*dsn != "", "--dsn or ALGO_DATA_DSN is required")
	require(*releaseID != "", "--release-id is required")
	require(*batchID != "", "--batch-id is required")
	require(*ruleType != "", "--rule-type is required")
	require(strings.TrimSpace(*actor) != "", "--actor is required")
	require(strings.TrimSpace(*notes) != "", "--notes is required")
	var scope map[string]any
	if err := json.Unmarshal([]byte(*scopeJSON), &scope); err != nil {
		fail(fmt.Errorf("invalid --scope-json: %w", err))
	}
	encodedScope, err := json.Marshal(scope)
	if err != nil {
		fail(err)
	}
	pool := connect(*dsn)
	defer pool.Close()
	tag, err := pool.Exec(
		context.Background(),
		`INSERT INTO rule_coverage_attestation (
		     release_id, rule_type, scope, batch_id,
		     source_snapshot_sha256, reviewed_by, notes
		 )
		 SELECT $1, $2, $3::jsonb, batch_id, source_snapshot_sha256, $4, $5
		 FROM rule_extraction_batch
		 WHERE batch_id = $6 AND release_id = $1`,
		*releaseID,
		*ruleType,
		string(encodedScope),
		*actor,
		*notes,
		*batchID,
	)
	if err != nil {
		fail(err)
	}
	if tag.RowsAffected() != 1 {
		fail(fmt.Errorf("extraction batch was not found for the release"))
	}
	writeJSON(map[string]any{
		"release_id":  *releaseID,
		"batch_id":    *batchID,
		"rule_type":   *ruleType,
		"scope":       scope,
		"reviewed_by": *actor,
	})
}

func connect(dsn string) *pgxpool.Pool {
	pool, err := pgxpool.New(context.Background(), dsn)
	if err != nil {
		fail(err)
	}
	if err := pool.Ping(context.Background()); err != nil {
		pool.Close()
		fail(err)
	}
	return pool
}

func writeJSON(value any) {
	encoder := json.NewEncoder(os.Stdout)
	encoder.SetEscapeHTML(false)
	if err := encoder.Encode(value); err != nil {
		fail(err)
	}
}

func require(condition bool, message string) {
	if !condition {
		fail(fmt.Errorf("%s", message))
	}
}

func fail(err error) {
	fmt.Fprintln(os.Stderr, err)
	os.Exit(1)
}

func usage() {
	fmt.Fprintln(
		os.Stderr,
		"usage: rule-admin <provision-employee|grant-employee-role|revoke-employee-role|disable-employee|enable-employee|reissue-employee-setup|list-employees|approve-candidate|promote-candidate|review|publish|revoke|attest-coverage|activate-rule-province|suspend-rule-province> [flags]",
	)
	os.Exit(2)
}
