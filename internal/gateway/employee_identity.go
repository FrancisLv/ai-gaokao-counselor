package gateway

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"strings"
	"sync"
	"time"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"
)

const (
	employeeSetupTTL           = 30 * time.Minute
	employeeSessionIdleTTL     = 2 * time.Hour
	employeeSessionAbsoluteTTL = 12 * time.Hour
	employeeDormantAfter       = 90 * 24 * time.Hour
	employeeLoginFailureLimit  = 5
	employeeLoginFailureWindow = 15 * time.Minute
	employeeLoginBlockDuration = 15 * time.Minute
	employeeRecoveryCodeCount  = 10
)

var (
	ErrEmployeeUnauthenticated = errors.New("EMPLOYEE_UNAUTHENTICATED")
	ErrEmployeeSetupInvalid    = errors.New("EMPLOYEE_SETUP_INVALID")
	ErrEmployeeRateLimited     = errors.New("EMPLOYEE_LOGIN_RATE_LIMITED")
)

type EmployeePrincipal struct {
	EmployeeID  string
	Username    string
	DisplayName string
	Roles       []string
}

type EmployeeMFAMode string

const (
	EmployeeMFATOTP EmployeeMFAMode = "totp"
	EmployeeMFAOff  EmployeeMFAMode = "off"
)

func ParseEmployeeMFAMode(value string) (EmployeeMFAMode, error) {
	switch strings.ToLower(strings.TrimSpace(value)) {
	case "", string(EmployeeMFATOTP):
		return EmployeeMFATOTP, nil
	case string(EmployeeMFAOff):
		return EmployeeMFAOff, nil
	default:
		return "", fmt.Errorf("ADMIN_MFA_MODE must be totp or off")
	}
}

type EmployeeAuthOptions struct {
	CookieSecure       bool
	SessionIdleTTL     time.Duration
	SessionAbsoluteTTL time.Duration
	SetupTTL           time.Duration
	MFAMode            EmployeeMFAMode
	Now                func() time.Time
	Random             func([]byte) error
}

func (o EmployeeAuthOptions) mfaRequired() bool {
	return o.MFAMode != EmployeeMFAOff
}

type EmployeeSetupInput struct {
	SetupToken string
	Password   string
}

type EmployeeLoginInput struct {
	Username     string
	Password     string
	TOTPCode     string
	RecoveryCode string
	ClientIP     string
}

type EmployeeSetupResult struct {
	Employee      EmployeePrincipal
	TOTPSecret    string
	TOTPURI       string
	RecoveryCodes []string
}

type EmployeeLoginResult struct {
	Employee          EmployeePrincipal
	SessionToken      string
	ExpiresAt         time.Time
	AbsoluteExpiresAt time.Time
}

type EmployeeTOTPRotationResult struct {
	Employee      EmployeePrincipal
	TOTPSecret    string
	TOTPURI       string
	RecoveryCodes []string
}

type EmployeeIdentityService interface {
	Setup(context.Context, EmployeeSetupInput) (EmployeeSetupResult, error)
	Login(context.Context, EmployeeLoginInput) (EmployeeLoginResult, error)
	ResolveSession(context.Context, string) (EmployeePrincipal, error)
	Logout(context.Context, string) error
	ChangePassword(context.Context, string, string, string, string) error
	RegenerateRecoveryCodes(context.Context, string, string, string) ([]string, error)
	RotateTOTP(context.Context, string, string, string) (EmployeeTOTPRotationResult, error)
	DisableDormant(context.Context, time.Time) ([]string, error)
}

type PostgresEmployeeIdentity struct {
	pool              *pgxpool.Pool
	key               []byte
	options           EmployeeAuthOptions
	dummyPasswordHash string
	loginMu           sync.Mutex
	loginFailures     map[string]loginFailure
}

func NewPostgresEmployeeIdentity(
	pool *pgxpool.Pool,
	key []byte,
	options EmployeeAuthOptions,
) (*PostgresEmployeeIdentity, error) {
	if pool == nil {
		return nil, fmt.Errorf("PostgresEmployeeIdentity requires a database pool")
	}
	mfaMode, err := ParseEmployeeMFAMode(string(options.MFAMode))
	if err != nil {
		return nil, err
	}
	options.MFAMode = mfaMode
	if len(key) == 0 && mfaMode == EmployeeMFAOff {
		key, err = newEmployeeTOTPEncryptionKey()
		if err != nil {
			return nil, fmt.Errorf("create demo employee TOTP encryption key: %w", err)
		}
	}
	if len(key) != 32 {
		return nil, fmt.Errorf("employee TOTP encryption key must be 32 bytes")
	}
	if options.SessionIdleTTL <= 0 {
		options.SessionIdleTTL = employeeSessionIdleTTL
	}
	if options.SessionAbsoluteTTL <= 0 {
		options.SessionAbsoluteTTL = employeeSessionAbsoluteTTL
	}
	if options.SetupTTL <= 0 {
		options.SetupTTL = employeeSetupTTL
	}
	if options.Now == nil {
		options.Now = time.Now
	}
	dummyHash, err := hashPassword("invalid-employee-password-never-used")
	if err != nil {
		return nil, err
	}
	return &PostgresEmployeeIdentity{
		pool:              pool,
		key:               append([]byte(nil), key...),
		options:           options,
		dummyPasswordHash: dummyHash,
		loginFailures:     make(map[string]loginFailure),
	}, nil
}

func (p *PostgresEmployeeIdentity) Setup(
	ctx context.Context,
	input EmployeeSetupInput,
) (EmployeeSetupResult, error) {
	setupToken := strings.TrimSpace(input.SetupToken)
	if setupToken == "" || input.Password == "" {
		return EmployeeSetupResult{}, status.Error(codes.InvalidArgument, "EMPLOYEE_SETUP_FIELDS_REQUIRED")
	}
	now := p.options.Now().UTC()
	tx, err := p.pool.BeginTx(ctx, pgx.TxOptions{})
	if err != nil {
		return EmployeeSetupResult{}, status.Error(codes.Internal, "EMPLOYEE_STORE_UNAVAILABLE")
	}
	defer func() { _ = tx.Rollback(ctx) }()

	var employeeID, username, displayName string
	err = tx.QueryRow(ctx, `
		SELECT employee_id::text, username, display_name
		FROM employee_account
		WHERE setup_token_hash = $1
		  AND status = 'PENDING_SETUP'
		  AND setup_expires_at > $2
		FOR UPDATE
	`, tokenHash(setupToken), now).Scan(&employeeID, &username, &displayName)
	if errors.Is(err, pgx.ErrNoRows) {
		return EmployeeSetupResult{}, ErrEmployeeSetupInvalid
	}
	if err != nil {
		return EmployeeSetupResult{}, status.Error(codes.Internal, "EMPLOYEE_STORE_UNAVAILABLE")
	}
	username, _, displayName, err = validateIdentityFields(username, displayName, input.Password)
	if err != nil {
		return EmployeeSetupResult{}, err
	}
	passwordHash, err := hashPassword(input.Password)
	if err != nil {
		return EmployeeSetupResult{}, status.Error(codes.Internal, "EMPLOYEE_PASSWORD_HASH_FAILED")
	}
	totpSecret, totpEncoded, err := newEmployeeTOTPSecret()
	if err != nil {
		return EmployeeSetupResult{}, status.Error(codes.Internal, "EMPLOYEE_TOTP_CREATE_FAILED")
	}
	encryptedSecret, err := encryptEmployeeTOTPSecret(p.key, totpSecret)
	if err != nil {
		return EmployeeSetupResult{}, status.Error(codes.Internal, "EMPLOYEE_TOTP_ENCRYPT_FAILED")
	}
	recoveryCodes := []string{}
	var recoveryHashes []string
	if p.options.mfaRequired() {
		recoveryCodes, recoveryHashes, err = newRecoveryCodes(employeeRecoveryCodeCount)
		if err != nil {
			return EmployeeSetupResult{}, status.Error(codes.Internal, "EMPLOYEE_RECOVERY_CODE_FAILED")
		}
	}
	tag, err := tx.Exec(ctx, `
		UPDATE employee_account
		SET password_hash = $2,
		    status = 'ACTIVE',
		    totp_secret_ciphertext = $3,
		    setup_token_hash = NULL,
		    setup_expires_at = NULL,
		    last_login_at = $4,
		    disabled_at = NULL,
		    disabled_reason = '',
		    updated_at = $4
		WHERE employee_id = $1::uuid
		  AND status = 'PENDING_SETUP'
	`, employeeID, passwordHash, encryptedSecret, now)
	if err != nil {
		return EmployeeSetupResult{}, status.Error(codes.Internal, "EMPLOYEE_STORE_UNAVAILABLE")
	}
	if tag.RowsAffected() != 1 {
		return EmployeeSetupResult{}, ErrEmployeeSetupInvalid
	}
	for _, codeHash := range recoveryHashes {
		if _, err := tx.Exec(ctx, `
			INSERT INTO employee_recovery_code (
			    employee_recovery_code_id, employee_id, code_hash
			)
			VALUES ($1, $2::uuid, $3)
		`, uuid.New(), employeeID, codeHash); err != nil {
			return EmployeeSetupResult{}, status.Error(codes.Internal, "EMPLOYEE_RECOVERY_CODE_STORE_FAILED")
		}
	}
	eventType := "EMPLOYEE_ACTIVATED"
	if !p.options.mfaRequired() {
		eventType = "EMPLOYEE_ACTIVATED_PASSWORD_ONLY"
	}
	if err := insertEmployeeSecurityEvent(
		ctx,
		tx,
		employeeID,
		eventType,
		"EMPLOYEE_SELF_SETUP",
		map[string]any{"username": username},
	); err != nil {
		return EmployeeSetupResult{}, err
	}
	roles, err := employeeRoles(ctx, tx, employeeID)
	if err != nil {
		return EmployeeSetupResult{}, err
	}
	if err := tx.Commit(ctx); err != nil {
		return EmployeeSetupResult{}, status.Error(codes.Internal, "EMPLOYEE_STORE_UNAVAILABLE")
	}
	result := EmployeeSetupResult{
		Employee: EmployeePrincipal{
			EmployeeID:  employeeID,
			Username:    username,
			DisplayName: displayName,
			Roles:       roles,
		},
		RecoveryCodes: []string{},
	}
	if p.options.mfaRequired() {
		result.TOTPSecret = totpEncoded
		result.TOTPURI = employeeTOTPURI(username, totpEncoded)
		result.RecoveryCodes = recoveryCodes
	}
	return result, nil
}

func (p *PostgresEmployeeIdentity) Login(
	ctx context.Context,
	input EmployeeLoginInput,
) (EmployeeLoginResult, error) {
	username := normalizeUsername(input.Username)
	if username == "" || input.Password == "" ||
		(p.options.mfaRequired() &&
			strings.TrimSpace(input.TOTPCode) == "" &&
			strings.TrimSpace(input.RecoveryCode) == "") {
		return EmployeeLoginResult{}, status.Error(codes.InvalidArgument, "EMPLOYEE_LOGIN_FIELDS_REQUIRED")
	}
	rateKey := username + "|" + strings.TrimSpace(input.ClientIP)
	if p.loginBlocked(rateKey) {
		return EmployeeLoginResult{}, ErrEmployeeRateLimited
	}
	now := p.options.Now().UTC()
	tx, err := p.pool.BeginTx(ctx, pgx.TxOptions{})
	if err != nil {
		return EmployeeLoginResult{}, status.Error(codes.Internal, "EMPLOYEE_STORE_UNAVAILABLE")
	}
	defer func() { _ = tx.Rollback(ctx) }()

	var employeeID, storedUsername, displayName, passwordHash string
	var statusValue string
	var encryptedSecret []byte
	var lastLoginAt *time.Time
	err = tx.QueryRow(ctx, `
		SELECT employee_id::text, username, display_name,
		       COALESCE(password_hash, ''),
		       status, totp_secret_ciphertext, last_login_at
		FROM employee_account
		WHERE username_normalized = $1
		FOR UPDATE
	`, username).Scan(
		&employeeID,
		&storedUsername,
		&displayName,
		&passwordHash,
		&statusValue,
		&encryptedSecret,
		&lastLoginAt,
	)
	if errors.Is(err, pgx.ErrNoRows) {
		_ = verifyPassword(p.dummyPasswordHash, input.Password)
		p.recordLoginFailure(rateKey)
		return EmployeeLoginResult{}, ErrEmployeeUnauthenticated
	}
	if err != nil {
		return EmployeeLoginResult{}, status.Error(codes.Internal, "EMPLOYEE_STORE_UNAVAILABLE")
	}
	if lastLoginAt != nil && lastLoginAt.Before(now.Add(-employeeDormantAfter)) {
		if err := disableEmployeeTx(
			ctx,
			tx,
			employeeID,
			"DORMANT_90_DAYS",
			now,
		); err != nil {
			return EmployeeLoginResult{}, err
		}
		if err := tx.Commit(ctx); err != nil {
			return EmployeeLoginResult{}, status.Error(codes.Internal, "EMPLOYEE_STORE_UNAVAILABLE")
		}
		p.recordLoginFailure(rateKey)
		return EmployeeLoginResult{}, ErrEmployeeUnauthenticated
	}
	if statusValue != "ACTIVE" || !verifyPassword(passwordHash, input.Password) {
		p.recordLoginFailure(rateKey)
		return EmployeeLoginResult{}, ErrEmployeeUnauthenticated
	}
	secondFactorOK := true
	recoveryUsed := false
	if p.options.mfaRequired() {
		secret, err := decryptEmployeeTOTPSecret(p.key, encryptedSecret)
		if err != nil {
			return EmployeeLoginResult{}, status.Error(codes.Internal, "EMPLOYEE_TOTP_DECRYPT_FAILED")
		}
		secondFactorOK, recoveryUsed, err = verifyEmployeeSecondFactor(
			ctx,
			tx,
			employeeID,
			secret,
			input.TOTPCode,
			input.RecoveryCode,
			now,
		)
		if err != nil {
			return EmployeeLoginResult{}, err
		}
	}
	if !secondFactorOK {
		p.recordLoginFailure(rateKey)
		return EmployeeLoginResult{}, ErrEmployeeUnauthenticated
	}
	sessionToken, sessionHash, err := newSessionToken()
	if err != nil {
		return EmployeeLoginResult{}, status.Error(codes.Internal, "EMPLOYEE_SESSION_CREATE_FAILED")
	}
	expiresAt, absoluteExpiresAt := p.sessionExpiries(now)
	if err := insertEmployeeSession(
		ctx,
		tx,
		employeeID,
		sessionHash,
		now,
		expiresAt,
		absoluteExpiresAt,
	); err != nil {
		return EmployeeLoginResult{}, err
	}
	if _, err := tx.Exec(ctx, `
		UPDATE employee_account
		SET last_login_at = $2, updated_at = $2
		WHERE employee_id = $1::uuid
	`, employeeID, now); err != nil {
		return EmployeeLoginResult{}, status.Error(codes.Internal, "EMPLOYEE_STORE_UNAVAILABLE")
	}
	eventType := "EMPLOYEE_LOGIN"
	if recoveryUsed {
		eventType = "EMPLOYEE_RECOVERY_LOGIN"
	}
	if err := insertEmployeeSecurityEvent(
		ctx,
		tx,
		employeeID,
		eventType,
		"EMPLOYEE_SELF",
		map[string]any{"client_ip": strings.TrimSpace(input.ClientIP)},
	); err != nil {
		return EmployeeLoginResult{}, err
	}
	roles, err := employeeRoles(ctx, tx, employeeID)
	if err != nil {
		return EmployeeLoginResult{}, err
	}
	if err := tx.Commit(ctx); err != nil {
		return EmployeeLoginResult{}, status.Error(codes.Internal, "EMPLOYEE_STORE_UNAVAILABLE")
	}
	p.clearLoginFailures(rateKey)
	return EmployeeLoginResult{
		Employee: EmployeePrincipal{
			EmployeeID:  employeeID,
			Username:    storedUsername,
			DisplayName: displayName,
			Roles:       roles,
		},
		SessionToken:      sessionToken,
		ExpiresAt:         expiresAt,
		AbsoluteExpiresAt: absoluteExpiresAt,
	}, nil
}

func (p *PostgresEmployeeIdentity) ResolveSession(
	ctx context.Context,
	token string,
) (EmployeePrincipal, error) {
	token = strings.TrimSpace(token)
	if token == "" {
		return EmployeePrincipal{}, ErrEmployeeUnauthenticated
	}
	now := p.options.Now().UTC()
	idleExpiresAt := now.Add(p.options.SessionIdleTTL)
	var employeeID, username, displayName string
	err := p.pool.QueryRow(ctx, `
		UPDATE employee_session AS session
		SET last_seen_at = $2,
		    idle_expires_at = LEAST($3, session.absolute_expires_at)
		FROM employee_account AS employee
		WHERE session.token_hash = $1
		  AND session.employee_id = employee.employee_id
		  AND session.revoked_at IS NULL
		  AND session.idle_expires_at > $2
		  AND session.absolute_expires_at > $2
		  AND employee.status = 'ACTIVE'
		RETURNING employee.employee_id::text,
		          employee.username,
		          employee.display_name
	`, tokenHash(token), now, idleExpiresAt).Scan(
		&employeeID,
		&username,
		&displayName,
	)
	if errors.Is(err, pgx.ErrNoRows) {
		return EmployeePrincipal{}, ErrEmployeeUnauthenticated
	}
	if err != nil {
		return EmployeePrincipal{}, status.Error(codes.Internal, "EMPLOYEE_STORE_UNAVAILABLE")
	}
	roles, err := employeeRoles(ctx, p.pool, employeeID)
	if err != nil {
		return EmployeePrincipal{}, err
	}
	return EmployeePrincipal{
		EmployeeID:  employeeID,
		Username:    username,
		DisplayName: displayName,
		Roles:       roles,
	}, nil
}

func (p *PostgresEmployeeIdentity) Logout(ctx context.Context, token string) error {
	if strings.TrimSpace(token) == "" {
		return nil
	}
	_, err := p.pool.Exec(ctx, `
		UPDATE employee_session
		SET revoked_at = COALESCE(revoked_at, NOW())
		WHERE token_hash = $1
	`, tokenHash(strings.TrimSpace(token)))
	if err != nil {
		return status.Error(codes.Internal, "EMPLOYEE_STORE_UNAVAILABLE")
	}
	return nil
}

func (p *PostgresEmployeeIdentity) ChangePassword(
	ctx context.Context,
	sessionToken string,
	currentPassword string,
	currentTOTP string,
	newPassword string,
) error {
	if currentPassword == "" || newPassword == "" {
		return status.Error(codes.InvalidArgument, "EMPLOYEE_PASSWORD_FIELDS_REQUIRED")
	}
	tx, employee, err := p.lockEmployeeForCredentialChange(ctx, sessionToken)
	if err != nil {
		return err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	if !verifyPassword(employee.passwordHash, currentPassword) {
		return ErrEmployeeUnauthenticated
	}
	if p.options.mfaRequired() {
		secret, err := decryptEmployeeTOTPSecret(p.key, employee.encryptedTOTP)
		if err != nil {
			return status.Error(codes.Internal, "EMPLOYEE_TOTP_DECRYPT_FAILED")
		}
		if !verifyEmployeeTOTP(secret, currentTOTP, p.options.Now().UTC()) {
			return ErrEmployeeUnauthenticated
		}
	}
	_, _, _, err = validateIdentityFields(
		employee.username,
		employee.displayName,
		newPassword,
	)
	if err != nil {
		return err
	}
	newHash, err := hashPassword(newPassword)
	if err != nil {
		return status.Error(codes.Internal, "EMPLOYEE_PASSWORD_HASH_FAILED")
	}
	now := p.options.Now().UTC()
	if _, err := tx.Exec(ctx, `
		UPDATE employee_account
		SET password_hash = $2, updated_at = $3
		WHERE employee_id = $1::uuid
	`, employee.employeeID, newHash, now); err != nil {
		return status.Error(codes.Internal, "EMPLOYEE_STORE_UNAVAILABLE")
	}
	if _, err := tx.Exec(ctx, `
		UPDATE employee_session
		SET revoked_at = COALESCE(revoked_at, $2)
		WHERE employee_id = $1::uuid
	`, employee.employeeID, now); err != nil {
		return status.Error(codes.Internal, "EMPLOYEE_SESSION_REVOKE_FAILED")
	}
	if err := insertEmployeeSecurityEvent(
		ctx,
		tx,
		employee.employeeID,
		"EMPLOYEE_PASSWORD_CHANGED",
		"EMPLOYEE_SELF",
		map[string]any{},
	); err != nil {
		return err
	}
	return tx.Commit(ctx)
}

func (p *PostgresEmployeeIdentity) RegenerateRecoveryCodes(
	ctx context.Context,
	sessionToken string,
	currentPassword string,
	currentTOTP string,
) ([]string, error) {
	if !p.options.mfaRequired() {
		return nil, status.Error(codes.FailedPrecondition, "EMPLOYEE_MFA_DISABLED")
	}
	tx, employee, err := p.lockEmployeeForCredentialChange(ctx, sessionToken)
	if err != nil {
		return nil, err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	if !verifyPassword(employee.passwordHash, currentPassword) {
		return nil, ErrEmployeeUnauthenticated
	}
	secret, err := decryptEmployeeTOTPSecret(p.key, employee.encryptedTOTP)
	if err != nil {
		return nil, status.Error(codes.Internal, "EMPLOYEE_TOTP_DECRYPT_FAILED")
	}
	if !verifyEmployeeTOTP(secret, currentTOTP, p.options.Now().UTC()) {
		return nil, ErrEmployeeUnauthenticated
	}
	recoveryCodes, hashes, err := newRecoveryCodes(employeeRecoveryCodeCount)
	if err != nil {
		return nil, status.Error(codes.Internal, "EMPLOYEE_RECOVERY_CODE_FAILED")
	}
	if _, err := tx.Exec(ctx, `
		DELETE FROM employee_recovery_code WHERE employee_id = $1::uuid
	`, employee.employeeID); err != nil {
		return nil, status.Error(codes.Internal, "EMPLOYEE_RECOVERY_CODE_STORE_FAILED")
	}
	for _, codeHash := range hashes {
		if _, err := tx.Exec(ctx, `
			INSERT INTO employee_recovery_code (
			    employee_recovery_code_id, employee_id, code_hash
			)
			VALUES ($1, $2::uuid, $3)
		`, uuid.New(), employee.employeeID, codeHash); err != nil {
			return nil, status.Error(codes.Internal, "EMPLOYEE_RECOVERY_CODE_STORE_FAILED")
		}
	}
	if err := insertEmployeeSecurityEvent(
		ctx,
		tx,
		employee.employeeID,
		"EMPLOYEE_RECOVERY_CODES_REGENERATED",
		"EMPLOYEE_SELF",
		map[string]any{},
	); err != nil {
		return nil, err
	}
	if err := tx.Commit(ctx); err != nil {
		return nil, status.Error(codes.Internal, "EMPLOYEE_STORE_UNAVAILABLE")
	}
	return recoveryCodes, nil
}

func (p *PostgresEmployeeIdentity) RotateTOTP(
	ctx context.Context,
	sessionToken string,
	currentPassword string,
	currentTOTP string,
) (EmployeeTOTPRotationResult, error) {
	if !p.options.mfaRequired() {
		return EmployeeTOTPRotationResult{}, status.Error(
			codes.FailedPrecondition,
			"EMPLOYEE_MFA_DISABLED",
		)
	}
	tx, employee, err := p.lockEmployeeForCredentialChange(ctx, sessionToken)
	if err != nil {
		return EmployeeTOTPRotationResult{}, err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	if !verifyPassword(employee.passwordHash, currentPassword) {
		return EmployeeTOTPRotationResult{}, ErrEmployeeUnauthenticated
	}
	oldSecret, err := decryptEmployeeTOTPSecret(p.key, employee.encryptedTOTP)
	if err != nil {
		return EmployeeTOTPRotationResult{}, status.Error(codes.Internal, "EMPLOYEE_TOTP_DECRYPT_FAILED")
	}
	if !verifyEmployeeTOTP(oldSecret, currentTOTP, p.options.Now().UTC()) {
		return EmployeeTOTPRotationResult{}, ErrEmployeeUnauthenticated
	}
	newSecret, encodedSecret, err := newEmployeeTOTPSecret()
	if err != nil {
		return EmployeeTOTPRotationResult{}, status.Error(codes.Internal, "EMPLOYEE_TOTP_CREATE_FAILED")
	}
	encryptedSecret, err := encryptEmployeeTOTPSecret(p.key, newSecret)
	if err != nil {
		return EmployeeTOTPRotationResult{}, status.Error(codes.Internal, "EMPLOYEE_TOTP_ENCRYPT_FAILED")
	}
	recoveryCodes, recoveryHashes, err := newRecoveryCodes(employeeRecoveryCodeCount)
	if err != nil {
		return EmployeeTOTPRotationResult{}, status.Error(codes.Internal, "EMPLOYEE_RECOVERY_CODE_FAILED")
	}
	now := p.options.Now().UTC()
	if _, err := tx.Exec(ctx, `
		UPDATE employee_account
		SET totp_secret_ciphertext = $2, updated_at = $3
		WHERE employee_id = $1::uuid
	`, employee.employeeID, encryptedSecret, now); err != nil {
		return EmployeeTOTPRotationResult{}, status.Error(codes.Internal, "EMPLOYEE_STORE_UNAVAILABLE")
	}
	if _, err := tx.Exec(ctx, `
		DELETE FROM employee_recovery_code WHERE employee_id = $1::uuid
	`, employee.employeeID); err != nil {
		return EmployeeTOTPRotationResult{}, status.Error(codes.Internal, "EMPLOYEE_RECOVERY_CODE_STORE_FAILED")
	}
	for _, codeHash := range recoveryHashes {
		if _, err := tx.Exec(ctx, `
			INSERT INTO employee_recovery_code (
			    employee_recovery_code_id, employee_id, code_hash
			)
			VALUES ($1, $2::uuid, $3)
		`, uuid.New(), employee.employeeID, codeHash); err != nil {
			return EmployeeTOTPRotationResult{}, status.Error(codes.Internal, "EMPLOYEE_RECOVERY_CODE_STORE_FAILED")
		}
	}
	if _, err := tx.Exec(ctx, `
		UPDATE employee_session
		SET revoked_at = COALESCE(revoked_at, $2)
		WHERE employee_id = $1::uuid
	`, employee.employeeID, now); err != nil {
		return EmployeeTOTPRotationResult{}, status.Error(codes.Internal, "EMPLOYEE_SESSION_REVOKE_FAILED")
	}
	if err := insertEmployeeSecurityEvent(
		ctx,
		tx,
		employee.employeeID,
		"EMPLOYEE_TOTP_ROTATED",
		"EMPLOYEE_SELF",
		map[string]any{},
	); err != nil {
		return EmployeeTOTPRotationResult{}, err
	}
	if err := tx.Commit(ctx); err != nil {
		return EmployeeTOTPRotationResult{}, status.Error(codes.Internal, "EMPLOYEE_STORE_UNAVAILABLE")
	}
	roles, err := employeeRoles(ctx, p.pool, employee.employeeID)
	if err != nil {
		return EmployeeTOTPRotationResult{}, err
	}
	return EmployeeTOTPRotationResult{
		Employee: EmployeePrincipal{
			EmployeeID:  employee.employeeID,
			Username:    employee.username,
			DisplayName: employee.displayName,
			Roles:       roles,
		},
		TOTPSecret:    encodedSecret,
		TOTPURI:       employeeTOTPURI(employee.username, encodedSecret),
		RecoveryCodes: recoveryCodes,
	}, nil
}

func (p *PostgresEmployeeIdentity) DisableDormant(
	ctx context.Context,
	cutoff time.Time,
) ([]string, error) {
	tx, err := p.pool.BeginTx(ctx, pgx.TxOptions{})
	if err != nil {
		return nil, status.Error(codes.Internal, "EMPLOYEE_STORE_UNAVAILABLE")
	}
	defer func() { _ = tx.Rollback(ctx) }()
	rows, err := tx.Query(ctx, `
		SELECT employee_id::text
		FROM employee_account
		WHERE status = 'ACTIVE'
		  AND COALESCE(last_login_at, created_at) <= $1
		FOR UPDATE SKIP LOCKED
	`, cutoff.UTC())
	if err != nil {
		return nil, status.Error(codes.Internal, "EMPLOYEE_STORE_UNAVAILABLE")
	}
	defer rows.Close()
	var employeeIDs []string
	for rows.Next() {
		var employeeID string
		if err := rows.Scan(&employeeID); err != nil {
			return nil, status.Error(codes.Internal, "EMPLOYEE_STORE_UNAVAILABLE")
		}
		employeeIDs = append(employeeIDs, employeeID)
	}
	if err := rows.Err(); err != nil {
		return nil, status.Error(codes.Internal, "EMPLOYEE_STORE_UNAVAILABLE")
	}
	now := p.options.Now().UTC()
	for _, employeeID := range employeeIDs {
		if err := disableEmployeeTx(
			ctx,
			tx,
			employeeID,
			"DORMANT_90_DAYS",
			now,
		); err != nil {
			return nil, err
		}
	}
	if err := tx.Commit(ctx); err != nil {
		return nil, status.Error(codes.Internal, "EMPLOYEE_STORE_UNAVAILABLE")
	}
	return employeeIDs, nil
}

func (p *PostgresEmployeeIdentity) sessionExpiries(now time.Time) (time.Time, time.Time) {
	return now.Add(p.options.SessionIdleTTL), now.Add(p.options.SessionAbsoluteTTL)
}

func (p *PostgresEmployeeIdentity) loginBlocked(key string) bool {
	p.loginMu.Lock()
	defer p.loginMu.Unlock()
	failure, exists := p.loginFailures[key]
	if !exists {
		return false
	}
	now := p.options.Now().UTC()
	if failure.BlockedUntil.After(now) {
		return true
	}
	if now.Sub(failure.WindowStart) > employeeLoginFailureWindow {
		delete(p.loginFailures, key)
	}
	return false
}

func (p *PostgresEmployeeIdentity) recordLoginFailure(key string) {
	p.loginMu.Lock()
	defer p.loginMu.Unlock()
	now := p.options.Now().UTC()
	failure := p.loginFailures[key]
	if failure.WindowStart.IsZero() ||
		now.Sub(failure.WindowStart) > employeeLoginFailureWindow {
		failure = loginFailure{WindowStart: now}
	}
	failure.Count++
	if failure.Count >= employeeLoginFailureLimit {
		failure.BlockedUntil = now.Add(employeeLoginBlockDuration)
	}
	p.loginFailures[key] = failure
}

func (p *PostgresEmployeeIdentity) clearLoginFailures(key string) {
	p.loginMu.Lock()
	defer p.loginMu.Unlock()
	delete(p.loginFailures, key)
}

type lockedEmployee struct {
	employeeID    string
	username      string
	displayName   string
	passwordHash  string
	encryptedTOTP []byte
}

func (p *PostgresEmployeeIdentity) lockEmployeeForCredentialChange(
	ctx context.Context,
	sessionToken string,
) (pgx.Tx, lockedEmployee, error) {
	now := p.options.Now().UTC()
	tx, err := p.pool.BeginTx(ctx, pgx.TxOptions{})
	if err != nil {
		return nil, lockedEmployee{}, status.Error(codes.Internal, "EMPLOYEE_STORE_UNAVAILABLE")
	}
	var employee lockedEmployee
	err = tx.QueryRow(ctx, `
		SELECT employee.employee_id::text,
		       employee.username,
		       employee.display_name,
		       employee.password_hash,
		       employee.totp_secret_ciphertext
		FROM employee_session AS session
		JOIN employee_account AS employee
		  ON employee.employee_id = session.employee_id
		WHERE session.token_hash = $1
		  AND session.revoked_at IS NULL
		  AND session.idle_expires_at > $2
		  AND session.absolute_expires_at > $2
		  AND employee.status = 'ACTIVE'
		FOR UPDATE OF session, employee
	`, tokenHash(strings.TrimSpace(sessionToken)), now).Scan(
		&employee.employeeID,
		&employee.username,
		&employee.displayName,
		&employee.passwordHash,
		&employee.encryptedTOTP,
	)
	if errors.Is(err, pgx.ErrNoRows) {
		_ = tx.Rollback(ctx)
		return nil, lockedEmployee{}, ErrEmployeeUnauthenticated
	}
	if err != nil {
		_ = tx.Rollback(ctx)
		return nil, lockedEmployee{}, status.Error(codes.Internal, "EMPLOYEE_STORE_UNAVAILABLE")
	}
	return tx, employee, nil
}

func verifyEmployeeSecondFactor(
	ctx context.Context,
	tx pgx.Tx,
	employeeID string,
	secret []byte,
	totpCode string,
	recoveryCode string,
	now time.Time,
) (bool, bool, error) {
	if strings.TrimSpace(totpCode) != "" {
		return verifyEmployeeTOTP(secret, totpCode, now), false, nil
	}
	codeHash := tokenHash(strings.ToUpper(strings.TrimSpace(recoveryCode)))
	var codeID string
	err := tx.QueryRow(ctx, `
		SELECT employee_recovery_code_id::text
		FROM employee_recovery_code
		WHERE employee_id = $1::uuid
		  AND code_hash = $2
		  AND consumed_at IS NULL
		FOR UPDATE
	`, employeeID, codeHash).Scan(&codeID)
	if errors.Is(err, pgx.ErrNoRows) {
		return false, false, nil
	}
	if err != nil {
		return false, false, status.Error(codes.Internal, "EMPLOYEE_RECOVERY_CODE_STORE_FAILED")
	}
	if _, err := tx.Exec(ctx, `
		UPDATE employee_recovery_code SET consumed_at = $2
		WHERE employee_recovery_code_id = $1::uuid
	`, codeID, now); err != nil {
		return false, false, status.Error(codes.Internal, "EMPLOYEE_RECOVERY_CODE_STORE_FAILED")
	}
	return true, true, nil
}

func insertEmployeeSession(
	ctx context.Context,
	tx pgx.Tx,
	employeeID string,
	sessionHash string,
	now time.Time,
	idleExpiresAt time.Time,
	absoluteExpiresAt time.Time,
) error {
	if _, err := tx.Exec(ctx, `
		INSERT INTO employee_session (
		    employee_session_id, employee_id, token_hash,
		    created_at, last_seen_at, idle_expires_at, absolute_expires_at
		)
		VALUES ($1, $2::uuid, $3, $4, $4, $5, $6)
	`, uuid.New(), employeeID, sessionHash, now, idleExpiresAt, absoluteExpiresAt); err != nil {
		return status.Error(codes.Internal, "EMPLOYEE_SESSION_CREATE_FAILED")
	}
	return nil
}

func disableEmployeeTx(
	ctx context.Context,
	tx pgx.Tx,
	employeeID string,
	reason string,
	now time.Time,
) error {
	if _, err := tx.Exec(ctx, `
		UPDATE employee_account
		SET status = 'DISABLED',
		    disabled_at = $2,
		    disabled_reason = $3,
		    updated_at = $2
		WHERE employee_id = $1::uuid
		  AND status = 'ACTIVE'
	`, employeeID, now, reason); err != nil {
		return status.Error(codes.Internal, "EMPLOYEE_STORE_UNAVAILABLE")
	}
	if _, err := tx.Exec(ctx, `
		UPDATE employee_session
		SET revoked_at = COALESCE(revoked_at, $2)
		WHERE employee_id = $1::uuid
	`, employeeID, now); err != nil {
		return status.Error(codes.Internal, "EMPLOYEE_SESSION_REVOKE_FAILED")
	}
	return insertEmployeeSecurityEvent(
		ctx,
		tx,
		employeeID,
		"EMPLOYEE_DISABLED",
		"SYSTEM",
		map[string]any{"reason": reason},
	)
}

func insertEmployeeSecurityEvent(
	ctx context.Context,
	tx pgx.Tx,
	employeeID string,
	eventType string,
	actorLabel string,
	details map[string]any,
) error {
	if details == nil {
		details = map[string]any{}
	}
	encodedDetails, err := json.Marshal(details)
	if err != nil {
		return status.Error(codes.Internal, "EMPLOYEE_SECURITY_EVENT_FAILED")
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO employee_security_event (
		    event_id, employee_id, event_type, actor_label, details
		)
		VALUES ($1, NULLIF($2, '')::uuid, $3, $4, $5::jsonb)
	`, uuid.New(), employeeID, eventType, actorLabel, string(encodedDetails)); err != nil {
		return status.Error(codes.Internal, "EMPLOYEE_SECURITY_EVENT_FAILED")
	}
	return nil
}

type employeeRoleQueryer interface {
	Query(context.Context, string, ...any) (pgx.Rows, error)
}

func employeeRoles(
	ctx context.Context,
	queryer employeeRoleQueryer,
	employeeID string,
) ([]string, error) {
	rows, err := queryer.Query(ctx, `
		SELECT role
		FROM employee_role
		WHERE employee_id = $1::uuid
		ORDER BY role
	`, employeeID)
	if err != nil {
		return nil, status.Error(codes.Internal, "EMPLOYEE_STORE_UNAVAILABLE")
	}
	defer rows.Close()
	roles := []string{}
	for rows.Next() {
		var role string
		if err := rows.Scan(&role); err != nil {
			return nil, status.Error(codes.Internal, "EMPLOYEE_STORE_UNAVAILABLE")
		}
		roles = append(roles, role)
	}
	if err := rows.Err(); err != nil {
		return nil, status.Error(codes.Internal, "EMPLOYEE_STORE_UNAVAILABLE")
	}
	return roles, nil
}
