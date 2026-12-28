package gateway

import (
	"bytes"
	"encoding/base64"
	"testing"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"
)

func TestEmployeeTOTPMatchesRFC6238Vector(t *testing.T) {
	secret := []byte("12345678901234567890")
	code := employeeTOTPCode(secret, time.Unix(30, 0))
	if code != "287082" {
		t.Fatalf("code = %q", code)
	}
	if !verifyEmployeeTOTP(secret, code, time.Unix(30, 0)) {
		t.Fatal("current code was rejected")
	}
	if !verifyEmployeeTOTP(secret, code, time.Unix(60, 0)) {
		t.Fatal("adjacent time-step code was rejected")
	}
	if verifyEmployeeTOTP(secret, code, time.Unix(150, 0)) {
		t.Fatal("stale code was accepted")
	}
}

func TestEmployeeTOTPSecretEncryptionRoundTrip(t *testing.T) {
	key := bytes.Repeat([]byte{7}, 32)
	secret, _, err := newEmployeeTOTPSecret()
	if err != nil {
		t.Fatal(err)
	}
	encrypted, err := encryptEmployeeTOTPSecret(key, secret)
	if err != nil {
		t.Fatal(err)
	}
	if bytes.Contains(encrypted, secret) {
		t.Fatal("ciphertext contains plaintext secret")
	}
	decrypted, err := decryptEmployeeTOTPSecret(key, encrypted)
	if err != nil {
		t.Fatal(err)
	}
	if !bytes.Equal(decrypted, secret) {
		t.Fatal("decrypted secret does not match")
	}
}

func TestLoadTOTPEncryptionKeyRequires32Bytes(t *testing.T) {
	key := bytes.Repeat([]byte{9}, 32)
	loaded, err := LoadTOTPEncryptionKey(base64.StdEncoding.EncodeToString(key))
	if err != nil {
		t.Fatal(err)
	}
	if !bytes.Equal(loaded, key) {
		t.Fatal("loaded key does not match")
	}
	if _, err := LoadTOTPEncryptionKey("not-a-key"); err == nil {
		t.Fatal("invalid key was accepted")
	}
}

func TestParseEmployeeMFAModeDefaultsToTOTPAndAcceptsDemoOff(t *testing.T) {
	for _, value := range []string{"", "totp", "TOTP"} {
		mode, err := ParseEmployeeMFAMode(value)
		if err != nil || mode != EmployeeMFATOTP {
			t.Fatalf("mode %q = %q, err = %v", value, mode, err)
		}
	}
	mode, err := ParseEmployeeMFAMode("off")
	if err != nil || mode != EmployeeMFAOff {
		t.Fatalf("off mode = %q, err = %v", mode, err)
	}
	if _, err := ParseEmployeeMFAMode("disabled"); err == nil {
		t.Fatal("invalid MFA mode was accepted")
	}
}

func TestEmployeeIdentityMFAOffDoesNotRequireEncryptionKey(t *testing.T) {
	pool := &pgxpool.Pool{}
	if _, err := NewPostgresEmployeeIdentity(
		pool,
		nil,
		EmployeeAuthOptions{MFAMode: EmployeeMFAOff},
	); err != nil {
		t.Fatalf("MFA off identity requires a TOTP key: %v", err)
	}
	if _, err := NewPostgresEmployeeIdentity(
		pool,
		nil,
		EmployeeAuthOptions{MFAMode: EmployeeMFATOTP},
	); err == nil {
		t.Fatal("MFA totp identity accepted a missing TOTP key")
	}
}
