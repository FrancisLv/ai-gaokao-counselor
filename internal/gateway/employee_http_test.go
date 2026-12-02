package gateway

import (
	"bytes"
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"
)

type fakeEmployeeAuth struct{}

func (fakeEmployeeAuth) Setup(
	context.Context,
	EmployeeSetupInput,
) (EmployeeSetupResult, error) {
	return EmployeeSetupResult{
		Employee: EmployeePrincipal{
			EmployeeID:  "employee-setup",
			Username:    "reviewer",
			DisplayName: "审核员",
			Roles:       []string{"RULE_REVIEWER"},
		},
		TOTPSecret:    "JBSWY3DPEHPK3PXP",
		TOTPURI:       "otpauth://totp/test",
		RecoveryCodes: []string{"AAAAA-BBBBB"},
	}, nil
}

func (fakeEmployeeAuth) Login(
	context.Context,
	EmployeeLoginInput,
) (EmployeeLoginResult, error) {
	return EmployeeLoginResult{
		Employee: EmployeePrincipal{
			EmployeeID:  "employee-login",
			Username:    "reviewer",
			DisplayName: "审核员",
			Roles:       []string{"RULE_REVIEWER"},
		},
		SessionToken:      "employee-login-token",
		ExpiresAt:         time.Now().Add(time.Hour),
		AbsoluteExpiresAt: time.Now().Add(12 * time.Hour),
	}, nil
}

func (fakeEmployeeAuth) ResolveSession(
	_ context.Context,
	token string,
) (EmployeePrincipal, error) {
	if token != "employee-login-token" {
		return EmployeePrincipal{}, ErrEmployeeUnauthenticated
	}
	return EmployeePrincipal{
		EmployeeID:  "employee-login",
		Username:    "reviewer",
		DisplayName: "审核员",
		Roles:       []string{"RULE_REVIEWER"},
	}, nil
}

func (fakeEmployeeAuth) Logout(context.Context, string) error {
	return nil
}

func (fakeEmployeeAuth) ChangePassword(
	context.Context,
	string,
	string,
	string,
	string,
) error {
	return nil
}

func (fakeEmployeeAuth) RegenerateRecoveryCodes(
	context.Context,
	string,
	string,
	string,
) ([]string, error) {
	return []string{"CCCCC-DDDDD"}, nil
}

func (fakeEmployeeAuth) RotateTOTP(
	context.Context,
	string,
	string,
	string,
) (EmployeeTOTPRotationResult, error) {
	return EmployeeTOTPRotationResult{
		Employee: EmployeePrincipal{
			EmployeeID:  "employee-login",
			Username:    "reviewer",
			DisplayName: "审核员",
			Roles:       []string{"RULE_REVIEWER"},
		},
		TOTPSecret:    "MFRGGZDFMZTWQ2LK",
		RecoveryCodes: []string{"EEEEE-FFFFF"},
	}, nil
}

func (fakeEmployeeAuth) DisableDormant(
	context.Context,
	time.Time,
) ([]string, error) {
	return nil, nil
}

func TestEmployeeSetupHTTPReturnsSecretsWithoutSigningIn(t *testing.T) {
	server := newGatewayKratosServer()
	service := newServiceWithIdentity(
		&fakeRunClient{},
		testIdentity{},
		AuthOptions{},
	)
	service.SetEmployeeIdentity(fakeEmployeeAuth{}, EmployeeAuthOptions{
		CookieSecure: false,
	})
	RegisterEmployeeAdminAuthRoutes(server, service)
	ts := httptest.NewServer(server)
	t.Cleanup(ts.Close)

	body := bytes.NewBufferString(`{
		"setupToken":"setup-token",
		"password":"correct horse battery staple"
	}`)
	req, err := http.NewRequest(
		http.MethodPost,
		ts.URL+"/v1/admin/auth/setup",
		body,
	)
	if err != nil {
		t.Fatal(err)
	}
	req.Header.Set("Content-Type", "application/json")
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		t.Fatalf("status = %d", resp.StatusCode)
	}
	if len(resp.Cookies()) != 0 {
		t.Fatalf("setup unexpectedly issued cookies: %#v", resp.Cookies())
	}
	var payload employeeSetupHTTPReply
	if err := json.NewDecoder(resp.Body).Decode(&payload); err != nil {
		t.Fatal(err)
	}
	if payload.Employee.EmployeeID != "employee-setup" ||
		len(payload.RecoveryCodes) != 1 {
		t.Fatalf("payload = %#v", payload)
	}
}

func TestEmployeeLoginAndSessionHTTP(t *testing.T) {
	server := newGatewayKratosServer()
	service := newServiceWithIdentity(
		&fakeRunClient{},
		testIdentity{},
		AuthOptions{},
	)
	service.SetEmployeeIdentity(fakeEmployeeAuth{}, EmployeeAuthOptions{
		CookieSecure: false,
	})
	RegisterEmployeeAdminAuthRoutes(server, service)
	ts := httptest.NewServer(server)
	t.Cleanup(ts.Close)

	loginBody := bytes.NewBufferString(`{
		"username":"reviewer",
		"password":"correct horse battery staple",
		"totpCode":"123456"
	}`)
	login, err := http.NewRequest(
		http.MethodPost,
		ts.URL+"/v1/admin/auth/login",
		loginBody,
	)
	if err != nil {
		t.Fatal(err)
	}
	login.Header.Set("Content-Type", "application/json")
	loginResp, err := http.DefaultClient.Do(login)
	if err != nil {
		t.Fatal(err)
	}
	defer loginResp.Body.Close()
	if loginResp.StatusCode != http.StatusOK {
		t.Fatalf("login status = %d", loginResp.StatusCode)
	}

	session, err := http.NewRequest(
		http.MethodGet,
		ts.URL+"/v1/admin/auth/session",
		nil,
	)
	if err != nil {
		t.Fatal(err)
	}
	session.AddCookie(&http.Cookie{
		Name:  employeeSessionCookieName,
		Value: "employee-login-token",
	})
	sessionResp, err := http.DefaultClient.Do(session)
	if err != nil {
		t.Fatal(err)
	}
	defer sessionResp.Body.Close()
	if sessionResp.StatusCode != http.StatusOK {
		t.Fatalf("session status = %d", sessionResp.StatusCode)
	}
}

func TestEmployeeAuthModeHTTPReportsDemoMode(t *testing.T) {
	server := newGatewayKratosServer()
	service := newServiceWithIdentity(
		&fakeRunClient{},
		testIdentity{},
		AuthOptions{},
	)
	service.SetEmployeeIdentity(fakeEmployeeAuth{}, EmployeeAuthOptions{
		CookieSecure: false,
		MFAMode:      EmployeeMFAOff,
	})
	RegisterEmployeeAdminAuthRoutes(server, service)
	ts := httptest.NewServer(server)
	t.Cleanup(ts.Close)

	resp, err := http.Get(ts.URL + "/v1/admin/auth/mode")
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		t.Fatalf("status = %d", resp.StatusCode)
	}
	var payload struct {
		MFARequired bool `json:"mfaRequired"`
	}
	if err := json.NewDecoder(resp.Body).Decode(&payload); err != nil {
		t.Fatal(err)
	}
	if payload.MFARequired {
		t.Fatal("demo mode reported MFA required")
	}
}
