//go:build integration

package llmgw_test

import (
	"context"
	"errors"
	"net"
	"testing"
	"time"

	"github.com/alicebob/miniredis/v2"
	"github.com/google/uuid"
	"google.golang.org/grpc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/credentials/insecure"
	"google.golang.org/grpc/metadata"
	"google.golang.org/grpc/test/bufconn"

	llmgwv1 "github.com/choucisan/ai-gaokao-counselor/api/llmgw/v1"
	"github.com/choucisan/ai-gaokao-counselor/internal/llmgw"
	"github.com/choucisan/ai-gaokao-counselor/internal/pkg/ratelimit"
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
	if first.GetEligibleGrantedMicroCny() != 3_000_000 ||
		first.GetAvailableMicroCny() != 3_000_000 {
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
			AmountMicroCny:  50000,
			Reason:          "面试演示增额",
			IdempotencyKey:  "grant-1",
			ActorEmployeeId: employeeID,
		},
	)
	if err != nil {
		t.Fatalf("GrantPrincipalBudget: %v", err)
	}
	if granted.GetEligibleGrantedMicroCny() != 3050000 ||
		granted.GetReplayed() {
		t.Fatalf("管理员增额结果 = %+v", granted)
	}
	replayed, err := client.GrantPrincipalBudget(
		adminCtx,
		&llmgwv1.GrantPrincipalBudgetRequest{
			PrincipalId:     principalID,
			AmountMicroCny:  50000,
			Reason:          "面试演示增额",
			IdempotencyKey:  "grant-1",
			ActorEmployeeId: employeeID,
		},
	)
	if err != nil || !replayed.GetReplayed() ||
		replayed.GetEligibleGrantedMicroCny() != 3050000 {
		t.Fatalf("幂等增额 = %+v, err=%v", replayed, err)
	}
	_, err = client.GrantPrincipalBudget(
		adminCtx,
		&llmgwv1.GrantPrincipalBudgetRequest{
			PrincipalId:     principalID,
			AmountMicroCny:  60000,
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
		SELECT settled_micro_cny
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
			GlobalDailyLimitMicroCNY: 1,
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
			GlobalDailyLimitMicroCNY: 1_000_000,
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
		reply.GetRemainingMicroCny() != 1_000_000 {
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

func TestPrincipalBudgetGrantsAndPendingReconciliationAreReadable(
	t *testing.T,
) {
	fixture := newLLMTestFixture(t)
	fixture.seedPrincipalBudget(t, 100000)
	provider := &fakeProvider{
		err: errors.New("provider usage unavailable"),
	}
	chatClient := fixture.chatClient(t, provider)
	_, err := chatClient.Chat(
		trustedChatContext(fixture.principal),
		fixture.chatRequest("logical-pending-reconciliation-load"),
	)
	if err == nil {
		t.Fatal("未知 usage 应进入待对账")
	}

	budgetClient := newBudgetControlClient(t, fixture)
	employeeID := uuid.NewString()
	if _, err := budgetClient.GrantPrincipalBudget(
		budgetMetadata(fixture.principal, employeeID),
		&llmgwv1.GrantPrincipalBudgetRequest{
			PrincipalId:     fixture.principal,
			AmountMicroCny:  50000,
			Reason:          "验收增额",
			IdempotencyKey:  "grant-list-1",
			ActorEmployeeId: employeeID,
		},
	); err != nil {
		t.Fatalf("GrantPrincipalBudget: %v", err)
	}

	reply, err := budgetClient.GetPrincipalBudget(
		budgetMetadata(fixture.principal, ""),
		&llmgwv1.GetPrincipalBudgetRequest{
			PrincipalId: fixture.principal,
		},
	)
	if err != nil {
		t.Fatalf("GetPrincipalBudget: %v", err)
	}
	if reply.GetPendingReconciliationMicroCny() <= 0 ||
		reply.GetPendingReconciliationMicroCny() > reply.GetReservedMicroCny() {
		t.Fatalf("待对账余额 = %+v", reply)
	}

	grants, err := budgetClient.ListPrincipalBudgetGrants(
		budgetMetadata(fixture.principal, employeeID),
		&llmgwv1.ListPrincipalBudgetGrantsRequest{
			PrincipalId: fixture.principal,
			Limit:       10,
		},
	)
	if err != nil {
		t.Fatalf("ListPrincipalBudgetGrants: %v", err)
	}
	if len(grants.GetGrants()) != 2 {
		t.Fatalf("额度流水数量 = %d, want 2", len(grants.GetGrants()))
	}
	sources := map[string]bool{}
	for _, grant := range grants.GetGrants() {
		sources[grant.GetSource()] = true
	}
	if !sources["INITIAL_FREE"] || !sources["ADMIN_GRANT"] {
		t.Fatalf("额度流水来源 = %v", sources)
	}
}

func TestPlatformBudgetLimitUpdateIsAuditedAndUsedByReservations(
	t *testing.T,
) {
	fixture := newLLMTestFixture(t)
	budgetClient := newBudgetControlClient(
		t,
		fixture,
		llmgw.WithBudgetPolicy(llmgw.BudgetPolicy{
			GlobalDailyLimitMicroCNY: 1_000_000,
			BillingTimezone:          "Asia/Shanghai",
		}),
	)
	employeeID := uuid.NewString()
	ctx := budgetMetadata(employeeID, employeeID)
	request := &llmgwv1.UpdatePlatformBudgetLimitRequest{
		LimitMicroCny:   1_500_000,
		Reason:          "活动容量调整",
		ActorEmployeeId: employeeID,
		IdempotencyKey:  "platform-limit-1",
	}
	updated, err := budgetClient.UpdatePlatformBudgetLimit(ctx, request)
	if err != nil {
		t.Fatalf("UpdatePlatformBudgetLimit: %v", err)
	}
	if updated.GetLimitMicroCny() != 1_500_000 ||
		updated.GetReplayed() {
		t.Fatalf("更新结果 = %+v", updated)
	}
	replayed, err := budgetClient.UpdatePlatformBudgetLimit(ctx, request)
	if err != nil || !replayed.GetReplayed() {
		t.Fatalf("更新幂等重放 = %+v, err=%v", replayed, err)
	}
	_, err = budgetClient.UpdatePlatformBudgetLimit(
		ctx,
		&llmgwv1.UpdatePlatformBudgetLimitRequest{
			LimitMicroCny:   1_700_000,
			Reason:          "活动容量调整",
			ActorEmployeeId: employeeID,
			IdempotencyKey:  "platform-limit-1",
		},
	)
	assertStableError(
		t,
		err,
		codes.Aborted,
		llmgw.ReasonIdempotencyConflict,
	)

	audits, err := budgetClient.ListPlatformBudgetLimitAudits(
		ctx,
		&llmgwv1.ListPlatformBudgetLimitAuditsRequest{Limit: 10},
	)
	if err != nil {
		t.Fatalf("ListPlatformBudgetLimitAudits: %v", err)
	}
	if len(audits.GetAudits()) != 1 ||
		audits.GetAudits()[0].GetPreviousLimitMicroCny() != 1_000_000 ||
		audits.GetAudits()[0].GetNewLimitMicroCny() != 1_500_000 {
		t.Fatalf("平台预算审计 = %+v", audits.GetAudits())
	}

	fixture.seedPrincipalBudget(t, 100_000_000)
	provider := &fakeProvider{
		response: successfulProviderResponse("platform-setting-ok"),
	}
	chatClient := fixture.chatClientWithOptions(
		t,
		provider,
		llmgw.WithBudgetPolicy(llmgw.BudgetPolicy{
			GlobalDailyLimitMicroCNY: 1_000_000,
			BillingTimezone:          "Asia/Shanghai",
		}),
	)
	if _, err := chatClient.Chat(
		trustedChatContext(fixture.principal),
		fixture.chatRequest("logical-platform-limit-setting"),
	); err != nil {
		t.Fatalf("使用管理员上限调用 Chat: %v", err)
	}
	var periodLimit int64
	if err := fixture.pool.QueryRow(context.Background(), `
		SELECT limit_micro_cny
		FROM llm_platform_budget_period
		ORDER BY period_start DESC
		LIMIT 1
	`).Scan(&periodLimit); err != nil {
		t.Fatalf("读取当前周期上限: %v", err)
	}
	if periodLimit != 1_500_000 {
		t.Fatalf("当前周期上限 = %d, want 1500000", periodLimit)
	}
	lowered, err := budgetClient.UpdatePlatformBudgetLimit(
		ctx,
		&llmgwv1.UpdatePlatformBudgetLimitRequest{
			LimitMicroCny:   100,
			Reason:          "降低今日费用上限",
			ActorEmployeeId: employeeID,
			IdempotencyKey:  "platform-limit-lower",
		},
	)
	if err != nil {
		t.Fatalf("降低全站日上限: %v", err)
	}
	if lowered.GetStatus() != "HARD_LIMIT_REACHED" ||
		lowered.GetRemainingMicroCny() != 0 {
		t.Fatalf("降低后的全站预算 = %+v", lowered)
	}
	_, err = chatClient.Chat(
		trustedChatContext(fixture.principal),
		fixture.chatRequest("logical-platform-limit-blocked"),
	)
	assertStableError(
		t,
		err,
		codes.ResourceExhausted,
		llmgw.ReasonGlobalBudgetExceeded,
	)
	if calls := len(provider.callsSnapshot()); calls != 1 {
		t.Fatalf("降低上限后 provider calls = %d, want 1", calls)
	}
}

func TestRuntimeControlAuditsAreReadable(t *testing.T) {
	fixture := newLLMTestFixture(t)
	budgetClient := newBudgetControlClient(t, fixture)
	employeeID := uuid.NewString()
	ctx := budgetMetadata(employeeID, employeeID)
	for index, stop := range []bool{true, false} {
		if _, err := budgetClient.SetRuntimeControl(
			ctx,
			&llmgwv1.SetRuntimeControlRequest{
				StopNewModelCalls: stop,
				Reason:            "审计测试",
				ActorEmployeeId:   employeeID,
				IdempotencyKey:    "runtime-audit-" + string(rune('1'+index)),
			},
		); err != nil {
			t.Fatalf("SetRuntimeControl %d: %v", index, err)
		}
	}
	audits, err := budgetClient.ListRuntimeControlAudits(
		ctx,
		&llmgwv1.ListRuntimeControlAuditsRequest{Limit: 10},
	)
	if err != nil {
		t.Fatalf("ListRuntimeControlAudits: %v", err)
	}
	if len(audits.GetAudits()) != 2 ||
		audits.GetAudits()[0].GetStopNewModelCalls() ||
		!audits.GetAudits()[1].GetStopNewModelCalls() {
		t.Fatalf("运行时控制审计 = %+v", audits.GetAudits())
	}
}

func TestProviderCircuitStatusReportsOpenAndRecovery(t *testing.T) {
	fixture := newLLMTestFixture(t)
	redisServer := miniredis.RunT(t)
	breaker := ratelimit.NewRedisCircuitBreaker(
		redisServer.Addr(),
		2,
		time.Minute,
	)
	if err := breaker.RecordFailure(
		context.Background(),
		"fake",
		fixture.model,
	); err != nil {
		t.Fatal(err)
	}
	if err := breaker.RecordFailure(
		context.Background(),
		"fake",
		fixture.model,
	); err != nil {
		t.Fatal(err)
	}
	budgetClient := newBudgetControlClient(
		t,
		fixture,
		llmgw.WithProviderCircuit(breaker),
	)
	employeeID := uuid.NewString()
	ctx := budgetMetadata(employeeID, employeeID)
	reply, err := budgetClient.GetProviderCircuitStatus(
		ctx,
		&llmgwv1.GetProviderCircuitStatusRequest{},
	)
	if err != nil {
		t.Fatalf("GetProviderCircuitStatus: %v", err)
	}
	if len(reply.GetCircuits()) != 1 ||
		reply.GetCircuits()[0].GetState() != "OPEN" ||
		reply.GetCircuits()[0].GetFailureCount() != 2 ||
		reply.GetCircuits()[0].GetOpenUntil() == nil {
		t.Fatalf("熔断状态 = %+v", reply.GetCircuits())
	}
	if err := breaker.RecordSuccess(
		context.Background(),
		"fake",
		fixture.model,
	); err != nil {
		t.Fatal(err)
	}
	recovered, err := budgetClient.GetProviderCircuitStatus(
		ctx,
		&llmgwv1.GetProviderCircuitStatusRequest{},
	)
	if err != nil {
		t.Fatalf("恢复后 GetProviderCircuitStatus: %v", err)
	}
	if recovered.GetCircuits()[0].GetState() != "CLOSED" ||
		recovered.GetCircuits()[0].GetLastRecoveredAt() == nil {
		t.Fatalf("恢复状态 = %+v", recovered.GetCircuits())
	}
}
