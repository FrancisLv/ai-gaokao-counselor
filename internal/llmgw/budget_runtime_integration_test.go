//go:build integration

package llmgw_test

import (
	"context"
	"net"
	"testing"
	"time"

	"github.com/google/uuid"
	"google.golang.org/grpc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/credentials/insecure"
	"google.golang.org/grpc/metadata"
	"google.golang.org/grpc/test/bufconn"

	llmgwv1 "github.com/choucisan/ai-gaokao-counselor/api/llmgw/v1"
	"github.com/choucisan/ai-gaokao-counselor/internal/llmgw"
)

func newBudgetControlClient(
	t *testing.T,
	fixture *llmTestFixture,
	options ...llmgw.Option,
) llmgwv1.LLMBudgetControlClient {
	t.Helper()
	svc := llmgw.NewService(fixture.pool, &fakeProvider{}, options...)
	lis := bufconn.Listen(1024 * 1024)
	server := grpc.NewServer()
	llmgwv1.RegisterLLMBudgetControlServer(server, svc)
	done := make(chan error, 1)
	go func() { done <- server.Serve(lis) }()
	t.Cleanup(func() {
		server.Stop()
		_ = lis.Close()
		select {
		case err := <-done:
			if err != nil && err != grpc.ErrServerStopped {
				t.Errorf("budget bufconn Serve: %v", err)
			}
		case <-time.After(5 * time.Second):
			t.Error("budget bufconn Serve 未退出")
		}
	})
	conn, err := grpc.NewClient(
		"passthrough:///budget-bufnet",
		grpc.WithTransportCredentials(insecure.NewCredentials()),
		grpc.WithContextDialer(func(ctx context.Context, _ string) (net.Conn, error) {
			return lis.DialContext(ctx)
		}),
	)
	if err != nil {
		t.Fatalf("dial budget bufconn: %v", err)
	}
	t.Cleanup(func() { _ = conn.Close() })
	return llmgwv1.NewLLMBudgetControlClient(conn)
}

func budgetMetadata(
	principalID string,
	employeeID string,
) context.Context {
	values := []string{"x-principal-id", principalID}
	if employeeID != "" {
		values = append(values, "x-employee-id", employeeID)
	}
	return metadata.AppendToOutgoingContext(context.Background(), values...)
}

func TestEnsureAndGrantPrincipalBudgetAreIdempotent(t *testing.T) {
	fixture := newLLMTestFixture(t)
	client := newBudgetControlClient(t, fixture)
	principalID := uuid.NewString()
	ctx := budgetMetadata(principalID, "")

	first, err := client.EnsurePrincipalBudget(
		ctx,
		&llmgwv1.EnsurePrincipalBudgetRequest{PrincipalId: principalID},
	)
	if err != nil {
		t.Fatalf("EnsurePrincipalBudget: %v", err)
	}
	if first.GetEligibleGrantedMicroUsd() != 300000 ||
		first.GetAvailableMicroUsd() != 300000 {
		t.Fatalf("初始免费额度 = %+v", first)
	}
	if _, err := client.EnsurePrincipalBudget(
		ctx,
		&llmgwv1.EnsurePrincipalBudgetRequest{PrincipalId: principalID},
	); err != nil {
		t.Fatalf("重复 EnsurePrincipalBudget: %v", err)
	}
	var grantCount int
	if err := fixture.pool.QueryRow(context.Background(), `
		SELECT count(*)
		FROM llm_principal_budget_grant
		WHERE principal_id = $1
	`, principalID).Scan(&grantCount); err != nil {
		t.Fatalf("统计初始授予: %v", err)
	}
	if grantCount != 1 {
		t.Fatalf("初始授予数量 = %d, want 1", grantCount)
	}

	employeeID := uuid.NewString()
	adminCtx := budgetMetadata(principalID, employeeID)
	granted, err := client.GrantPrincipalBudget(
		adminCtx,
		&llmgwv1.GrantPrincipalBudgetRequest{
			PrincipalId:     principalID,
			AmountMicroUsd:  50000,
			Reason:          "面试演示增额",
			IdempotencyKey:  "grant-1",
			ActorEmployeeId: employeeID,
		},
	)
	if err != nil {
		t.Fatalf("GrantPrincipalBudget: %v", err)
	}
	if granted.GetEligibleGrantedMicroUsd() != 350000 ||
		granted.GetReplayed() {
		t.Fatalf("管理员增额结果 = %+v", granted)
	}
	replayed, err := client.GrantPrincipalBudget(
		adminCtx,
		&llmgwv1.GrantPrincipalBudgetRequest{
			PrincipalId:     principalID,
			AmountMicroUsd:  50000,
			Reason:          "面试演示增额",
			IdempotencyKey:  "grant-1",
			ActorEmployeeId: employeeID,
		},
	)
	if err != nil || !replayed.GetReplayed() ||
		replayed.GetEligibleGrantedMicroUsd() != 350000 {
		t.Fatalf("幂等增额 = %+v, err=%v", replayed, err)
	}
	_, err = client.GrantPrincipalBudget(
		adminCtx,
		&llmgwv1.GrantPrincipalBudgetRequest{
			PrincipalId:     principalID,
			AmountMicroUsd:  60000,
			Reason:          "面试演示增额",
			IdempotencyKey:  "grant-1",
			ActorEmployeeId: employeeID,
		},
	)
	assertStableError(t, err, codes.Aborted, llmgw.ReasonIdempotencyConflict)
}

func TestAccountBudgetIsSharedAcrossSessions(t *testing.T) {
	fixture := newLLMTestFixture(t)
	fixture.seedPrincipalBudget(t, 5000)
	provider := &fakeProvider{response: llmgw.ProviderResponse{
		Content: "ok", InputTokens: 100, OutputTokens: 50,
		FinishReason: "STOP",
		UsageStatus:  llmgw.ProviderUsageTrusted,
	}}
	client := fixture.chatClient(t, provider)

	secondSessionID := uuid.NewString()
	secondRunID := uuid.NewString()
	if _, err := fixture.pool.Exec(context.Background(), `
		INSERT INTO chat_session (id, principal_id, status)
		VALUES ($1, $2, 'active')
	`, secondSessionID, fixture.principal); err != nil {
		t.Fatalf("seed second session: %v", err)
	}
	if _, err := fixture.pool.Exec(context.Background(), `
		INSERT INTO run (
			run_id, session_id, principal_id, task_kind, task_input,
			state, stage, release_id
		) VALUES ($1, $2, $3, 'GENERATE_PLAN', '{}'::jsonb, 'RUNNING', 'llm', $4)
	`, secondRunID, secondSessionID, fixture.principal, fixture.releaseID); err != nil {
		t.Fatalf("seed second run: %v", err)
	}
	second := fixture.chatRequest("logical-account-second-session")
	second.SessionId = secondSessionID
	second.RunId = secondRunID

	if _, err := client.Chat(
		trustedChatContext(fixture.principal),
		fixture.chatRequest("logical-account-first-session"),
	); err != nil {
		t.Fatalf("first session chat: %v", err)
	}
	if _, err := client.Chat(
		trustedChatContext(fixture.principal),
		second,
	); err != nil {
		t.Fatalf("second session chat: %v", err)
	}
	var settled int64
	if err := fixture.pool.QueryRow(context.Background(), `
		SELECT settled_micro_usd
		FROM llm_principal_budget_account
		WHERE principal_id = $1
	`, fixture.principal).Scan(&settled); err != nil {
		t.Fatalf("读取账号额度: %v", err)
	}
	if settled <= 0 {
		t.Fatalf("账号额度未跨 session 累计: %d", settled)
	}
	var sessionRows int
	if err := fixture.pool.QueryRow(context.Background(), `
		SELECT count(*)
		FROM llm_budget_scope
		WHERE principal_id = $1
	`, fixture.principal).Scan(&sessionRows); err != nil {
		t.Fatalf("统计旧 session 使用量: %v", err)
	}
	if sessionRows != 2 {
		t.Fatalf("旧 session 使用量行 = %d, want 2", sessionRows)
	}
}

func TestAccountBudgetRejectsBeforeProvider(t *testing.T) {
	fixture := newLLMTestFixture(t)
	fixture.seedPrincipalBudget(t, 1)
	provider := &fakeProvider{response: llmgw.ProviderResponse{
		Content: "ok", InputTokens: 100, OutputTokens: 50,
		FinishReason: "STOP",
		UsageStatus:  llmgw.ProviderUsageTrusted,
	}}
	client := fixture.chatClient(t, provider)
	_, err := client.Chat(
		trustedChatContext(fixture.principal),
		fixture.chatRequest("logical-account-reject"),
	)
	assertStableError(t, err, codes.ResourceExhausted, llmgw.ReasonAccountBudgetExceeded)
	if calls := provider.callsSnapshot(); len(calls) != 0 {
		t.Fatalf("账号额度不足仍调用 provider %d 次", len(calls))
	}
	var rowCount int
	if err := fixture.pool.QueryRow(context.Background(), `
		SELECT count(*) FROM llm_logical_call
		WHERE logical_call_id = 'logical-account-reject'
	`).Scan(&rowCount); err != nil {
		t.Fatalf("统计拒绝调用: %v", err)
	}
	if rowCount != 0 {
		t.Fatalf("账号额度不足仍创建 logical call: %d", rowCount)
	}
}

func TestPlatformBudgetRejectsBeforeProvider(t *testing.T) {
	fixture := newLLMTestFixture(t)
	provider := &fakeProvider{response: llmgw.ProviderResponse{
		Content: "ok", InputTokens: 1, OutputTokens: 1,
		FinishReason: "STOP",
		UsageStatus:  llmgw.ProviderUsageTrusted,
	}}
	client := fixture.chatClientWithOptions(
		t,
		provider,
		llmgw.WithBudgetPolicy(llmgw.BudgetPolicy{
			GlobalDailyLimitMicroUSD: 1,
			BillingTimezone:          "Asia/Shanghai",
		}),
	)
	_, err := client.Chat(
		trustedChatContext(fixture.principal),
		fixture.chatRequest("logical-platform-reject"),
	)
	assertStableError(t, err, codes.ResourceExhausted, llmgw.ReasonGlobalBudgetExceeded)
	if calls := provider.callsSnapshot(); len(calls) != 0 {
		t.Fatalf("全站额度不足仍调用 provider %d 次", len(calls))
	}
}

func TestPlatformBudgetReportsActiveBeforeFirstCall(t *testing.T) {
	fixture := newLLMTestFixture(t)
	client := newBudgetControlClient(
		t,
		fixture,
		llmgw.WithBudgetPolicy(llmgw.BudgetPolicy{
			GlobalDailyLimitMicroUSD: 1_000_000,
			BillingTimezone:          "Asia/Shanghai",
		}),
	)
	employeeID := uuid.NewString()
	reply, err := client.GetPlatformBudget(
		budgetMetadata(employeeID, employeeID),
		&llmgwv1.GetPlatformBudgetRequest{},
	)
	if err != nil {
		t.Fatalf("GetPlatformBudget: %v", err)
	}
	if reply.GetStatus() != "ACTIVE" ||
		reply.GetRemainingMicroUsd() != 1_000_000 {
		t.Fatalf("首次平台预算状态 = %+v", reply)
	}
}

func TestEmergencyStopBlocksNewCallsAndIsAudited(t *testing.T) {
	fixture := newLLMTestFixture(t)
	budgetClient := newBudgetControlClient(t, fixture)
	employeeID := uuid.NewString()
	ctx := budgetMetadata(employeeID, employeeID)
	request := &llmgwv1.SetRuntimeControlRequest{
		StopNewModelCalls: true,
		Reason:            "供应商账单异常",
		ActorEmployeeId:   employeeID,
		IdempotencyKey:    "stop-1",
	}
	reply, err := budgetClient.SetRuntimeControl(ctx, request)
	if err != nil {
		t.Fatalf("SetRuntimeControl: %v", err)
	}
	if !reply.GetStopNewModelCalls() || reply.GetReplayed() {
		t.Fatalf("紧急停止结果 = %+v", reply)
	}
	replayed, err := budgetClient.SetRuntimeControl(ctx, request)
	if err != nil || !replayed.GetReplayed() {
		t.Fatalf("紧急停止幂等重放 = %+v, err=%v", replayed, err)
	}

	provider := &fakeProvider{}
	chatClient := fixture.chatClient(t, provider)
	_, err = chatClient.Chat(
		trustedChatContext(fixture.principal),
		fixture.chatRequest("logical-emergency-stop"),
	)
	assertStableError(
		t,
		err,
		codes.Unavailable,
		llmgw.ReasonModelCallsDisabled,
	)
	if calls := provider.callsSnapshot(); len(calls) != 0 {
		t.Fatalf("紧急停止后仍调用 provider %d 次", len(calls))
	}
	var auditCount int
	if err := fixture.pool.QueryRow(context.Background(), `
		SELECT count(*)
		FROM llm_runtime_control_audit
		WHERE idempotency_key = 'stop-1'
	`).Scan(&auditCount); err != nil {
		t.Fatalf("统计紧急停止审计: %v", err)
	}
	if auditCount != 1 {
		t.Fatalf("紧急停止审计数量 = %d, want 1", auditCount)
	}
}
