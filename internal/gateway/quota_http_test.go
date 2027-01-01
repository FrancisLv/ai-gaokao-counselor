package gateway

import (
	"context"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"google.golang.org/grpc"
	"google.golang.org/protobuf/types/known/timestamppb"

	llmgwv1 "github.com/choucisan/ai-gaokao-counselor/api/llmgw/v1"
)

type fakeBudgetControl struct {
	selectedPrincipal string
	grantAmount       int64
	grantEmployee     string
	stopNewCalls      bool
	controlReason     string
	platformLimit     int64
	platformReason    string
}

func (f *fakeBudgetControl) EnsurePrincipalBudget(
	_ context.Context,
	req *llmgwv1.EnsurePrincipalBudgetRequest,
	_ ...grpc.CallOption,
) (*llmgwv1.PrincipalBudgetReply, error) {
	f.selectedPrincipal = req.GetPrincipalId()
	return &llmgwv1.PrincipalBudgetReply{
		PrincipalId:             req.GetPrincipalId(),
		CurrencyUnit:            "USD_MICRO",
		EligibleGrantedMicroUsd: 300000,
		AvailableMicroUsd:       299000,
		SettledMicroUsd:         1000,
		Status:                  "ACTIVE",
		ReservedMicroUsd:        0,
	}, nil
}

func (f *fakeBudgetControl) ListPrincipalBudgetGrants(
	_ context.Context,
	req *llmgwv1.ListPrincipalBudgetGrantsRequest,
	_ ...grpc.CallOption,
) (*llmgwv1.ListPrincipalBudgetGrantsReply, error) {
	return &llmgwv1.ListPrincipalBudgetGrantsReply{
		Grants: []*llmgwv1.PrincipalBudgetGrantRecord{
			{
				GrantId:         "grant-1",
				PrincipalId:     req.GetPrincipalId(),
				AmountMicroUsd:  300000,
				Source:          "ADMIN_GRANT",
				IdempotencyKey:  "grant-key",
				ActorEmployeeId: "employee-1",
				Reason:          "验收增额",
				CreatedAt:       timestamppb.New(time.Date(2027, 1, 1, 1, 0, 0, 0, time.UTC)),
			},
		},
	}, nil
}

func (f *fakeBudgetControl) GetPrincipalBudget(
	ctx context.Context,
	req *llmgwv1.GetPrincipalBudgetRequest,
	options ...grpc.CallOption,
) (*llmgwv1.PrincipalBudgetReply, error) {
	return f.EnsurePrincipalBudget(ctx, &llmgwv1.EnsurePrincipalBudgetRequest{
		PrincipalId: req.GetPrincipalId(),
	}, options...)
}

func (f *fakeBudgetControl) GrantPrincipalBudget(
	_ context.Context,
	req *llmgwv1.GrantPrincipalBudgetRequest,
	_ ...grpc.CallOption,
) (*llmgwv1.PrincipalBudgetReply, error) {
	f.selectedPrincipal = req.GetPrincipalId()
	f.grantAmount = req.GetAmountMicroUsd()
	f.grantEmployee = req.GetActorEmployeeId()
	return &llmgwv1.PrincipalBudgetReply{
		PrincipalId:             req.GetPrincipalId(),
		CurrencyUnit:            "USD_MICRO",
		EligibleGrantedMicroUsd: 350000,
		AvailableMicroUsd:       349000,
		SettledMicroUsd:         1000,
		Status:                  "ACTIVE",
		Replayed:                false,
	}, nil
}

func (f *fakeBudgetControl) GetPlatformBudget(
	_ context.Context,
	_ *llmgwv1.GetPlatformBudgetRequest,
	_ ...grpc.CallOption,
) (*llmgwv1.PlatformBudgetReply, error) {
	return &llmgwv1.PlatformBudgetReply{
		CurrencyUnit:      "USD_MICRO",
		Timezone:          "Asia/Shanghai",
		PeriodStart:       timestamppb.New(time.Date(2026, 12, 31, 16, 0, 0, 0, time.UTC)),
		PeriodEnd:         timestamppb.New(time.Date(2027, 1, 1, 16, 0, 0, 0, time.UTC)),
		LimitMicroUsd:     1000000,
		RemainingMicroUsd: 900000,
		Status:            "ACTIVE",
	}, nil
}

func (f *fakeBudgetControl) UpdatePlatformBudgetLimit(
	_ context.Context,
	req *llmgwv1.UpdatePlatformBudgetLimitRequest,
	_ ...grpc.CallOption,
) (*llmgwv1.PlatformBudgetReply, error) {
	f.platformLimit = req.GetLimitMicroUsd()
	f.platformReason = req.GetReason()
	return &llmgwv1.PlatformBudgetReply{
		CurrencyUnit:      "USD_MICRO",
		Timezone:          "Asia/Shanghai",
		PeriodStart:       timestamppb.New(time.Date(2026, 12, 31, 16, 0, 0, 0, time.UTC)),
		PeriodEnd:         timestamppb.New(time.Date(2027, 1, 1, 16, 0, 0, 0, time.UTC)),
		LimitMicroUsd:     req.GetLimitMicroUsd(),
		RemainingMicroUsd: req.GetLimitMicroUsd(),
		Status:            "ACTIVE",
	}, nil
}

func (f *fakeBudgetControl) ListPlatformBudgetLimitAudits(
	_ context.Context,
	_ *llmgwv1.ListPlatformBudgetLimitAuditsRequest,
	_ ...grpc.CallOption,
) (*llmgwv1.ListPlatformBudgetLimitAuditsReply, error) {
	return &llmgwv1.ListPlatformBudgetLimitAuditsReply{
		Audits: []*llmgwv1.PlatformBudgetLimitAuditRecord{
			{
				AuditId:               "platform-audit-1",
				IdempotencyKey:        "platform-key",
				PeriodStart:           timestamppb.New(time.Date(2026, 12, 31, 16, 0, 0, 0, time.UTC)),
				PreviousLimitMicroUsd: 900000,
				NewLimitMicroUsd:      1000000,
				ActorEmployeeId:       "employee-1",
				Reason:                "活动容量调整",
				CreatedAt:             timestamppb.New(time.Date(2027, 1, 1, 2, 0, 0, 0, time.UTC)),
			},
		},
	}, nil
}

func (f *fakeBudgetControl) GetRuntimeControl(
	_ context.Context,
	_ *llmgwv1.GetRuntimeControlRequest,
	_ ...grpc.CallOption,
) (*llmgwv1.RuntimeControlReply, error) {
	return &llmgwv1.RuntimeControlReply{
		StopNewModelCalls: false,
		UpdatedAt:         timestamppb.New(time.Date(2027, 1, 1, 0, 0, 0, 0, time.UTC)),
	}, nil
}

func (f *fakeBudgetControl) SetRuntimeControl(
	_ context.Context,
	req *llmgwv1.SetRuntimeControlRequest,
	_ ...grpc.CallOption,
) (*llmgwv1.RuntimeControlReply, error) {
	f.stopNewCalls = req.GetStopNewModelCalls()
	f.controlReason = req.GetReason()
	return &llmgwv1.RuntimeControlReply{
		StopNewModelCalls:   req.GetStopNewModelCalls(),
		UpdatedByEmployeeId: req.GetActorEmployeeId(),
		Reason:              req.GetReason(),
		UpdatedAt:           timestamppb.New(time.Date(2027, 1, 1, 0, 0, 0, 0, time.UTC)),
	}, nil
}

func (f *fakeBudgetControl) ListRuntimeControlAudits(
	_ context.Context,
	_ *llmgwv1.ListRuntimeControlAuditsRequest,
	_ ...grpc.CallOption,
) (*llmgwv1.ListRuntimeControlAuditsReply, error) {
	return &llmgwv1.ListRuntimeControlAuditsReply{
		Audits: []*llmgwv1.RuntimeControlAuditRecord{
			{
				AuditId:           "runtime-audit-1",
				IdempotencyKey:    "runtime-key",
				StopNewModelCalls: true,
				ActorEmployeeId:   "employee-1",
				Reason:            "供应商账单异常",
				CreatedAt:         timestamppb.New(time.Date(2027, 1, 1, 2, 10, 0, 0, time.UTC)),
			},
		},
	}, nil
}

func (f *fakeBudgetControl) GetProviderCircuitStatus(
	_ context.Context,
	_ *llmgwv1.GetProviderCircuitStatusRequest,
	_ ...grpc.CallOption,
) (*llmgwv1.GetProviderCircuitStatusReply, error) {
	return &llmgwv1.GetProviderCircuitStatusReply{
		Circuits: []*llmgwv1.ProviderCircuitStatus{
			{
				Provider:        "deepseek",
				ModelId:         "deepseek-v4-pro",
				State:           "OPEN",
				FailureCount:    3,
				OpenUntil:       timestamppb.New(time.Date(2027, 1, 1, 2, 15, 0, 0, time.UTC)),
				LastRecoveredAt: timestamppb.New(time.Date(2027, 1, 1, 1, 50, 0, 0, time.UTC)),
			},
		},
	}, nil
}

type fakeAccountDirectory struct {
	accounts []quotaAccount
}

func (f *fakeAccountDirectory) SearchActiveAccounts(
	_ context.Context,
	_ string,
	_ int,
) ([]quotaAccount, error) {
	return f.accounts, nil
}

func (f *fakeAccountDirectory) AccountExists(
	_ context.Context,
	accountID string,
) (bool, error) {
	for _, account := range f.accounts {
		if account.AccountID == accountID {
			return true, nil
		}
	}
	return false, nil
}

func newQuotaHTTPServer(
	t *testing.T,
	adminRoles []string,
	budget *fakeBudgetControl,
) *httptest.Server {
	t.Helper()
	admin := &fakeAdminStore{roles: adminRoles, strictRoles: true}
	service := attachTestEmployeeIdentity(newServiceWithIdentity(
		&fakeRunClient{},
		testIdentity{},
		AuthOptions{},
		admin,
	))
	service.SetBudgetControl(budget)
	service.SetAccountDirectory(&fakeAccountDirectory{accounts: []quotaAccount{
		{AccountID: "account-1", Username: "demo", Nickname: "演示账号"},
	}})
	server := newGatewayKratosServer()
	RegisterQuotaRoutes(server, service)
	ts := httptest.NewServer(server)
	t.Cleanup(ts.Close)
	return ts
}

func TestUserQuotaHTTPUsesAuthenticatedAccountAndHidesInternalCost(t *testing.T) {
	budget := &fakeBudgetControl{}
	ts := newQuotaHTTPServer(t, []string{"DATA_GOVERNANCE"}, budget)
	request, err := http.NewRequest(
		http.MethodGet,
		ts.URL+"/v1/account/quota",
		nil,
	)
	if err != nil {
		t.Fatal(err)
	}
	authenticateRequest(request, "account-1")
	response, err := http.DefaultClient.Do(request)
	if err != nil {
		t.Fatal(err)
	}
	defer response.Body.Close()
	payload, _ := io.ReadAll(response.Body)
	if response.StatusCode != http.StatusOK {
		t.Fatalf("status = %d body=%s", response.StatusCode, payload)
	}
	if budget.selectedPrincipal != "account-1" {
		t.Fatalf("budget principal = %q", budget.selectedPrincipal)
	}
	if strings.Contains(string(payload), "micro_usd") ||
		strings.Contains(string(payload), "300000") {
		t.Fatalf("用户额度接口泄漏内部成本: %s", payload)
	}
	var view map[string]any
	if err := json.Unmarshal(payload, &view); err != nil {
		t.Fatal(err)
	}
	if view["currency"] != "USD" ||
		view["total_amount"] != "0.30" ||
		view["used_amount"] != "0.001" ||
		view["remaining_amount"] != "0.299" {
		t.Fatalf("用户额度展示字段 = %v", view)
	}
}

func TestFormatUSDMicroAmount(t *testing.T) {
	cases := map[int64]string{
		0:       "0.00",
		1:       "0.000001",
		10000:   "0.01",
		300000:  "0.30",
		1000000: "1.00",
		1234567: "1.234567",
	}
	for microUSD, expected := range cases {
		if actual := formatUSDMicroAmount(microUSD); actual != expected {
			t.Fatalf("formatUSDMicroAmount(%d) = %q, want %q", microUSD, actual, expected)
		}
	}
}

func TestAdminQuotaGrantRequiresRoleAndCSRF(t *testing.T) {
	budget := &fakeBudgetControl{}
	ts := newQuotaHTTPServer(t, []string{"RULE_REVIEWER"}, budget)
	request, err := http.NewRequest(
		http.MethodPost,
		ts.URL+"/v1/admin/account-quotas/account-1:grant",
		strings.NewReader(`{"amount_micro_usd":50000,"reason":"演示","idempotency_key":"grant-1"}`),
	)
	if err != nil {
		t.Fatal(err)
	}
	authenticateAdminRequest(request, "employee-1")
	response, err := http.DefaultClient.Do(request)
	if err != nil {
		t.Fatal(err)
	}
	response.Body.Close()
	if response.StatusCode != http.StatusForbidden {
		t.Fatalf("无额度角色 status = %d", response.StatusCode)
	}

	ts = newQuotaHTTPServer(t, []string{"DATA_GOVERNANCE"}, budget)
	request, err = http.NewRequest(
		http.MethodPost,
		ts.URL+"/v1/admin/account-quotas/account-1:grant",
		strings.NewReader(`{"amount_micro_usd":50000,"reason":"演示","idempotency_key":"grant-1"}`),
	)
	if err != nil {
		t.Fatal(err)
	}
	authenticateAdminRequest(request, "employee-1")
	response, err = http.DefaultClient.Do(request)
	if err != nil {
		t.Fatal(err)
	}
	payload, _ := io.ReadAll(response.Body)
	response.Body.Close()
	if response.StatusCode != http.StatusOK {
		t.Fatalf("增额 status = %d body=%s", response.StatusCode, payload)
	}
	if budget.grantAmount != 50000 ||
		budget.selectedPrincipal != "account-1" ||
		budget.grantEmployee != "employee-1" {
		t.Fatalf("增额调用 = %+v", budget)
	}
	var view map[string]any
	if err := json.Unmarshal(payload, &view); err != nil {
		t.Fatal(err)
	}
	if view["available_micro_usd"].(float64) != 349000 {
		t.Fatalf("管理端返回值 = %v", view)
	}
}

func TestAdminRuntimeControlUpdateCallsBudgetControl(t *testing.T) {
	budget := &fakeBudgetControl{}
	ts := newQuotaHTTPServer(t, []string{"DATA_GOVERNANCE"}, budget)
	request, err := http.NewRequest(
		http.MethodPost,
		ts.URL+"/v1/admin/runtime-controls:update",
		strings.NewReader(`{
			"stop_new_model_calls": true,
			"reason": "供应商账单异常",
			"idempotency_key": "stop-runtime-1"
		}`),
	)
	if err != nil {
		t.Fatal(err)
	}
	authenticateAdminRequest(request, "employee-1")
	response, err := http.DefaultClient.Do(request)
	if err != nil {
		t.Fatal(err)
	}
	defer response.Body.Close()
	if response.StatusCode != http.StatusOK {
		payload, _ := io.ReadAll(response.Body)
		t.Fatalf("status = %d body=%s", response.StatusCode, payload)
	}
	if !budget.stopNewCalls || budget.controlReason != "供应商账单异常" {
		t.Fatalf("运行时控制调用 = %+v", budget)
	}
}

func TestAdminQuotaAuditAndCircuitEndpoints(t *testing.T) {
	budget := &fakeBudgetControl{}
	ts := newQuotaHTTPServer(t, []string{"DATA_GOVERNANCE"}, budget)
	for _, endpoint := range []struct {
		path     string
		contains string
	}{
		{
			path:     "/v1/admin/account-quotas/account-1/grants",
			contains: "ADMIN_GRANT",
		},
		{
			path:     "/v1/admin/platform-budget/audits",
			contains: "活动容量调整",
		},
		{
			path:     "/v1/admin/runtime-controls/audits",
			contains: "供应商账单异常",
		},
		{
			path:     "/v1/admin/provider-circuits",
			contains: "OPEN",
		},
	} {
		request, err := http.NewRequest(
			http.MethodGet,
			ts.URL+endpoint.path,
			nil,
		)
		if err != nil {
			t.Fatal(err)
		}
		authenticateAdminRequest(request, "employee-1")
		response, err := http.DefaultClient.Do(request)
		if err != nil {
			t.Fatal(err)
		}
		payload, _ := io.ReadAll(response.Body)
		response.Body.Close()
		if response.StatusCode != http.StatusOK {
			t.Fatalf("%s status = %d body=%s", endpoint.path, response.StatusCode, payload)
		}
		if !strings.Contains(string(payload), endpoint.contains) {
			t.Fatalf("%s body = %s", endpoint.path, payload)
		}
	}

	request, err := http.NewRequest(
		http.MethodPost,
		ts.URL+"/v1/admin/platform-budget:update",
		strings.NewReader(`{
			"limit_micro_usd": 1200000,
			"reason": "活动容量调整",
			"idempotency_key": "platform-limit-1"
		}`),
	)
	if err != nil {
		t.Fatal(err)
	}
	authenticateAdminRequest(request, "employee-1")
	response, err := http.DefaultClient.Do(request)
	if err != nil {
		t.Fatal(err)
	}
	payload, _ := io.ReadAll(response.Body)
	response.Body.Close()
	if response.StatusCode != http.StatusOK {
		t.Fatalf("更新平台预算 status = %d body=%s", response.StatusCode, payload)
	}
	if budget.platformLimit != 1200000 ||
		budget.platformReason != "活动容量调整" {
		t.Fatalf("平台预算更新调用 = %+v", budget)
	}
}
