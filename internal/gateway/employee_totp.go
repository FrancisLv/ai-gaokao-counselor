package gateway

import (
	"crypto/aes"
	"crypto/cipher"
	"crypto/hmac"
	"crypto/rand"
	"crypto/sha1"
	"crypto/subtle"
	"encoding/base32"
	"encoding/base64"
	"encoding/binary"
	"errors"
	"fmt"
	"strings"
	"time"
)

const (
	employeeTOTPPeriod = 30 * time.Second
	employeeTOTPDigits = 6
)

func LoadTOTPEncryptionKey(encoded string) ([]byte, error) {
	encoded = strings.TrimSpace(encoded)
	if encoded == "" {
		return nil, errors.New("ADMIN_TOTP_ENCRYPTION_KEY is required")
	}
	decoders := []*base64.Encoding{
		base64.StdEncoding,
		base64.RawStdEncoding,
		base64.URLEncoding,
		base64.RawURLEncoding,
	}
	for _, decoder := range decoders {
		key, err := decoder.DecodeString(encoded)
		if err == nil && len(key) == 32 {
			return key, nil
		}
	}
	return nil, errors.New("ADMIN_TOTP_ENCRYPTION_KEY must decode to 32 bytes")
}

func newEmployeeTOTPEncryptionKey() ([]byte, error) {
	key := make([]byte, 32)
	if _, err := rand.Read(key); err != nil {
		return nil, err
	}
	return key, nil
}

func newEmployeeTOTPSecret() ([]byte, string, error) {
	secret := make([]byte, 20)
	if _, err := rand.Read(secret); err != nil {
		return nil, "", err
	}
	encoded := base32.StdEncoding.WithPadding(base32.NoPadding).EncodeToString(secret)
	return secret, encoded, nil
}

func employeeTOTPURI(username, secret string) string {
	label := "知愿管理后台:" + username
	return "otpauth://totp/" + urlPathEscape(label) +
		"?secret=" + secret +
		"&issuer=" + urlQueryEscape("知愿管理后台") +
		"&digits=6&period=30"
}

func employeeTOTPCode(secret []byte, at time.Time) string {
	counter := uint64(at.UTC().Unix() / int64(employeeTOTPPeriod/time.Second))
	return employeeHOTPCode(secret, counter)
}

func verifyEmployeeTOTP(secret []byte, value string, at time.Time) bool {
	value = strings.ReplaceAll(strings.TrimSpace(value), " ", "")
	if len(value) != employeeTOTPDigits {
		return false
	}
	counter := int64(at.UTC().Unix() / int64(employeeTOTPPeriod/time.Second))
	for offset := int64(-1); offset <= 1; offset++ {
		if counter+offset < 0 {
			continue
		}
		expected := employeeHOTPCode(secret, uint64(counter+offset))
		if subtle.ConstantTimeCompare([]byte(expected), []byte(value)) == 1 {
			return true
		}
	}
	return false
}

func employeeHOTPCode(secret []byte, counter uint64) string {
	var message [8]byte
	binary.BigEndian.PutUint64(message[:], counter)
	mac := hmac.New(sha1.New, secret)
	_, _ = mac.Write(message[:])
	sum := mac.Sum(nil)
	offset := sum[len(sum)-1] & 0x0f
	binaryCode := (uint32(sum[offset])&0x7f)<<24 |
		uint32(sum[offset+1])<<16 |
		uint32(sum[offset+2])<<8 |
		uint32(sum[offset+3])
	return fmt.Sprintf("%0*d", employeeTOTPDigits, binaryCode%1_000_000)
}

func encryptEmployeeTOTPSecret(key, secret []byte) ([]byte, error) {
	block, err := aes.NewCipher(key)
	if err != nil {
		return nil, err
	}
	gcm, err := cipher.NewGCM(block)
	if err != nil {
		return nil, err
	}
	nonce := make([]byte, gcm.NonceSize())
	if _, err := rand.Read(nonce); err != nil {
		return nil, err
	}
	return gcm.Seal(nonce, nonce, secret, nil), nil
}

func decryptEmployeeTOTPSecret(key, encrypted []byte) ([]byte, error) {
	block, err := aes.NewCipher(key)
	if err != nil {
		return nil, err
	}
	gcm, err := cipher.NewGCM(block)
	if err != nil {
		return nil, err
	}
	if len(encrypted) < gcm.NonceSize() {
		return nil, errors.New("employee TOTP ciphertext is invalid")
	}
	nonce := encrypted[:gcm.NonceSize()]
	return gcm.Open(nil, nonce, encrypted[gcm.NonceSize():], nil)
}

func urlPathEscape(value string) string {
	const hex = "0123456789ABCDEF"
	var builder strings.Builder
	for index := 0; index < len(value); index++ {
		char := value[index]
		if char >= 'a' && char <= 'z' ||
			char >= 'A' && char <= 'Z' ||
			char >= '0' && char <= '9' ||
			char == '-' || char == '_' || char == '.' || char == '~' {
			builder.WriteByte(char)
			continue
		}
		builder.WriteByte('%')
		builder.WriteByte(hex[char>>4])
		builder.WriteByte(hex[char&0x0f])
	}
	return builder.String()
}

func urlQueryEscape(value string) string {
	return strings.ReplaceAll(urlPathEscape(value), "%20", "+")
}
