package main

import (
	"bytes"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"net/http"
	"net/http/cookiejar"
	"os"
	"path/filepath"
	"strings"

	gatewaypkg "github.com/choucisan/ai-gaokao-counselor/internal/gateway"
)

type importRequest struct {
	SourceChannel  string                           `json:"source_channel"`
	Manifest       gatewaypkg.CharterImportManifest `json:"manifest"`
	Files          []importFile                     `json:"files"`
	IdempotencyKey string                           `json:"idempotency_key"`
}

type importFile struct {
	FileName      string `json:"file_name"`
	MediaType     string `json:"media_type"`
	ContentBase64 string `json:"content_base64"`
}

func main() {
	gatewayURL := flag.String("gateway", "http://127.0.0.1:8000", "gateway base URL")
	username := flag.String("username", "", "RULE_REVIEWER username")
	password := flag.String("password", "", "account password; prefer CHARTER_IMPORT_PASSWORD")
	totpCode := flag.String("totp-code", "", "current employee TOTP code")
	recoveryCode := flag.String("recovery-code", "", "one-time employee recovery code")
	inputDir := flag.String("input-dir", "", "directory containing manifest.json and files")
	sourceChannel := flag.String("source-channel", "BULK_IMPORT", "MANUAL_UPLOAD or BULK_IMPORT")
	flag.Parse()
	if strings.TrimSpace(*password) == "" {
		*password = os.Getenv("CHARTER_IMPORT_PASSWORD")
	}
	if strings.TrimSpace(*totpCode) == "" {
		*totpCode = os.Getenv("CHARTER_IMPORT_TOTP_CODE")
	}
	if strings.TrimSpace(*recoveryCode) == "" {
		*recoveryCode = os.Getenv("CHARTER_IMPORT_RECOVERY_CODE")
	}
	if strings.TrimSpace(*inputDir) == "" ||
		strings.TrimSpace(*username) == "" ||
		strings.TrimSpace(*password) == "" {
		fmt.Fprintln(
			os.Stderr,
			"--input-dir, --username and password are required",
		)
		os.Exit(2)
	}
	if *sourceChannel != "BULK_IMPORT" && *sourceChannel != "MANUAL_UPLOAD" {
		fmt.Fprintln(os.Stderr, "invalid --source-channel")
		os.Exit(2)
	}
	request, err := buildImportRequest(*inputDir, *sourceChannel)
	if err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
	jar, err := cookiejar.New(nil)
	if err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
	client := &http.Client{Jar: jar}
	if err := login(
		client,
		*gatewayURL,
		*username,
		*password,
		*totpCode,
		*recoveryCode,
	); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
	response, err := postJSON(
		client,
		strings.TrimRight(*gatewayURL, "/")+"/v1/admin/charter-imports",
		request,
		csrfToken(jar, *gatewayURL),
	)
	if err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
	defer response.Body.Close()
	payload, _ := io.ReadAll(response.Body)
	if response.StatusCode != http.StatusOK {
		fmt.Fprintf(
			os.Stderr,
			"charter import failed: status=%d body=%s\n",
			response.StatusCode,
			string(payload),
		)
		os.Exit(1)
	}
	var batch gatewaypkg.CharterImportBatch
	if err := json.Unmarshal(payload, &batch); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
	output, _ := json.MarshalIndent(batch, "", "  ")
	fmt.Println(string(output))
}

func buildImportRequest(
	inputDir string,
	sourceChannel string,
) (importRequest, error) {
	manifestBytes, err := os.ReadFile(filepath.Join(inputDir, "manifest.json"))
	if err != nil {
		return importRequest{}, fmt.Errorf("read manifest: %w", err)
	}
	var manifest gatewaypkg.CharterImportManifest
	if err := json.Unmarshal(manifestBytes, &manifest); err != nil {
		return importRequest{}, fmt.Errorf("parse manifest: %w", err)
	}
	files := make([]importFile, 0, len(manifest.Documents))
	for _, document := range manifest.Documents {
		if filepath.Base(document.FileName) != document.FileName {
			return importRequest{}, fmt.Errorf(
				"invalid file name: %s",
				document.FileName,
			)
		}
		content, err := os.ReadFile(filepath.Join(inputDir, document.FileName))
		if err != nil {
			return importRequest{}, fmt.Errorf(
				"read %s: %w",
				document.FileName,
				err,
			)
		}
		files = append(files, importFile{
			FileName:      document.FileName,
			MediaType:     mediaType(document.FileName),
			ContentBase64: base64.StdEncoding.EncodeToString(content),
		})
	}
	return importRequest{
		SourceChannel:  sourceChannel,
		Manifest:       manifest,
		Files:          files,
		IdempotencyKey: "charter-import-" + manifestHash(manifestBytes),
	}, nil
}

func login(
	client *http.Client,
	gatewayURL string,
	username string,
	password string,
	totpCode string,
	recoveryCode string,
) error {
	modeResponse, err := client.Get(
		strings.TrimRight(gatewayURL, "/") + "/v1/admin/auth/mode",
	)
	if err != nil {
		return err
	}
	defer modeResponse.Body.Close()
	if modeResponse.StatusCode != http.StatusOK {
		body, _ := io.ReadAll(modeResponse.Body)
		return fmt.Errorf("auth mode failed: status=%d body=%s", modeResponse.StatusCode, body)
	}
	var authMode struct {
		MFARequired bool `json:"mfaRequired"`
	}
	if err := json.NewDecoder(modeResponse.Body).Decode(&authMode); err != nil {
		return fmt.Errorf("parse auth mode: %w", err)
	}
	if authMode.MFARequired &&
		strings.TrimSpace(totpCode) == "" &&
		strings.TrimSpace(recoveryCode) == "" {
		return fmt.Errorf("current TOTP or recovery code is required")
	}
	response, err := postJSON(
		client,
		strings.TrimRight(gatewayURL, "/")+"/v1/admin/auth/login",
		map[string]string{
			"username":     username,
			"password":     password,
			"totpCode":     totpCode,
			"recoveryCode": recoveryCode,
		},
		"",
	)
	if err != nil {
		return err
	}
	defer response.Body.Close()
	if response.StatusCode != http.StatusOK {
		body, _ := io.ReadAll(response.Body)
		return fmt.Errorf("login failed: status=%d body=%s", response.StatusCode, body)
	}
	return nil
}

func postJSON(
	client *http.Client,
	endpoint string,
	payload any,
	csrf string,
) (*http.Response, error) {
	body, err := json.Marshal(payload)
	if err != nil {
		return nil, err
	}
	request, err := http.NewRequest(
		http.MethodPost,
		endpoint,
		bytes.NewReader(body),
	)
	if err != nil {
		return nil, err
	}
	request.Header.Set("Content-Type", "application/json")
	if csrf != "" {
		request.Header.Set("X-CSRF-Token", csrf)
	}
	return client.Do(request)
}

func csrfToken(jar http.CookieJar, gatewayURL string) string {
	request, err := http.NewRequest(http.MethodGet, gatewayURL, nil)
	if err != nil {
		return ""
	}
	for _, cookie := range jar.Cookies(request.URL) {
		if cookie.Name == "counselor_admin_csrf" {
			return cookie.Value
		}
	}
	return ""
}

func mediaType(fileName string) string {
	switch strings.ToLower(filepath.Ext(fileName)) {
	case ".pdf":
		return "application/pdf"
	case ".html", ".htm":
		return "text/html"
	case ".json":
		return "application/json"
	default:
		return "text/plain"
	}
}

func manifestHash(content []byte) string {
	sum := sha256.Sum256(content)
	return fmt.Sprintf("%x", sum[:8])
}
