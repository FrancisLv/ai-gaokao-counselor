//go:build integration

package gateway

import (
	"bytes"
	"context"
	"encoding/base32"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5/pgxpool"
)

func TestPostgresEmployeeIdentitySetupAndLogin(t *testing.T) {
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

	if _, err := pool.Exec(ctx, `
		DROP TABLE IF EXISTS employee_security_event, employee_recovery_code,
			employee_session, employee_role, employee_account CASCADE
	`); err != nil {
		t.Fatal(err)
	}
	migration, err := os.ReadFile(filepath.Join(
		"..", "..", "migrations", "74_employee_identity_realm.sql",
	))
	if err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, string(migration)); err != nil {
		t.Fatal(err)
	}

	now := time.Date(2026, 12, 1, 9, 0, 0, 0, time.UTC)
	currentTime := now
	setupToken := "employee-setup-token"
	employeeID := uuid.NewString()
	if _, err := pool.Exec(ctx, `
		INSERT INTO employee_account (
		    employee_id, username, username_normalized, display_name,
		    status, setup_token_hash, setup_expires_at
		)
		VALUES (
		    $1::uuid, 'RuleReviewer', 'rulereviewer', '规则审核员',
		    'PENDING_SETUP', $2, $3
		)
	`, employeeID, tokenHash(setupToken), now.Add(30*time.Minute)); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, `
		INSERT INTO employee_role (employee_id, role, granted_by)
		VALUES ($1::uuid, 'RULE_REVIEWER', 'integration-test')
	`, employeeID); err != nil {
		t.Fatal(err)
	}

	identity, err := NewPostgresEmployeeIdentity(
		pool,
		bytes.Repeat([]byte{5}, 32),
		EmployeeAuthOptions{
			SessionIdleTTL:     2 * time.Hour,
			SessionAbsoluteTTL: 12 * time.Hour,
			Now:                func() time.Time { return currentTime },
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	setup, err := identity.Setup(ctx, EmployeeSetupInput{
		SetupToken: setupToken,
		Password:   "correct horse battery staple",
	})
	if err != nil {
		t.Fatal(err)
	}
	if setup.Employee.EmployeeID != employeeID ||
		len(setup.Employee.Roles) != 1 ||
		setup.Employee.Roles[0] != "RULE_REVIEWER" ||
		setup.TOTPSecret == "" ||
		len(setup.RecoveryCodes) != employeeRecoveryCodeCount {
		t.Fatalf("setup = %#v", setup)
	}
	secret, err := base32DecodeEmployeeSecret(setup.TOTPSecret)
	if err != nil {
		t.Fatal(err)
	}
	login, err := identity.Login(ctx, EmployeeLoginInput{
		Username: "rulereviewer",
		Password: "correct horse battery staple",
		TOTPCode: employeeTOTPCode(secret, now),
		ClientIP: "127.0.0.1",
	})
	if err != nil {
		t.Fatal(err)
	}
	if login.Employee.EmployeeID != employeeID {
		t.Fatalf("login = %#v", login)
	}
	recoveryLogin, err := identity.Login(ctx, EmployeeLoginInput{
		Username:     "rulereviewer",
		Password:     "correct horse battery staple",
		RecoveryCode: setup.RecoveryCodes[0],
		ClientIP:     "127.0.0.1",
	})
	if err != nil {
		t.Fatal(err)
	}
	if recoveryLogin.Employee.EmployeeID != employeeID {
		t.Fatalf("recovery login = %#v", recoveryLogin)
	}
	var recoveryLoginEvents int
	if err := pool.QueryRow(ctx, `
		SELECT COUNT(*)::int
		FROM employee_security_event
		WHERE employee_id = $1::uuid
		  AND event_type = 'EMPLOYEE_RECOVERY_LOGIN'
	`, employeeID).Scan(&recoveryLoginEvents); err != nil {
		t.Fatal(err)
	}
	if recoveryLoginEvents != 1 {
		t.Fatalf("recovery login events = %d", recoveryLoginEvents)
	}
	currentTime = now.Add(91 * 24 * time.Hour)
	disabled, err := identity.DisableDormant(
		ctx,
		currentTime.Add(-employeeDormantAfter),
	)
	if err != nil {
		t.Fatal(err)
	}
	if len(disabled) != 1 || disabled[0] != employeeID {
		t.Fatalf("disabled employees = %#v", disabled)
	}
	var status string
	if err := pool.QueryRow(ctx, `
		SELECT status FROM employee_account WHERE employee_id = $1::uuid
	`, employeeID).Scan(&status); err != nil {
		t.Fatal(err)
	}
	if status != "DISABLED" {
		t.Fatalf("employee status = %q", status)
	}
}

func base32DecodeEmployeeSecret(value string) ([]byte, error) {
	return base32.StdEncoding.WithPadding(base32.NoPadding).DecodeString(value)
}
