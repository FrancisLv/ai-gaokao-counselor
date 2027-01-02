//go:build integration

package llmgw_test

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"testing"

	"github.com/google/uuid"
	"google.golang.org/grpc/codes"
	"google.golang.org/protobuf/reflect/protoreflect"

	llmgwv1 "github.com/choucisan/ai-gaokao-counselor/api/llmgw/v1"
	"github.com/choucisan/ai-gaokao-counselor/internal/llmgw"
)

func TestChatCommitsBudgetAndLedgerThroughGeneratedClient(t *testing.T) {
	fixture := newLLMTestFixture(t)
	var (
		preCallLogicalStatus string
		preCallAttemptStatus string
		preCallTokens        int64
		preCallCost          int64
	)
	provider := &fakeProvider{response: llmgw.ProviderResponse{
		Content:           "画像解释",
		InputTokens:       1000,
		OutputTokens:      500,
		ProviderRequestID: "provider-request-1",
		FinishReason:      "STOP",
		UsageStatus:       llmgw.ProviderUsageTrusted,
	}, onCall: func(ctx context.Context) {
		if err := fixture.pool.QueryRow(ctx, `
			SELECT logical.status, attempt.status,
			       budget.provider_tokens_reserved,
			       budget.cost_reserved_micro_cny
			FROM llm_logical_call logical
			JOIN llm_provider_attempt attempt
			  ON attempt.logical_call_pk = logical.logical_call_pk
			JOIN llm_budget_scope budget
			  ON budget.budget_scope_id = logical.budget_scope_id
			WHERE logical.logical_call_id = 'logical-chat-success'`,
		).Scan(
			&preCallLogicalStatus, &preCallAttemptStatus,
			&preCallTokens, &preCallCost,
		); err != nil {
			t.Errorf("provider 调用前读取预占: %v", err)
		}
	}}
	client := fixture.chatClient(t, provider)

	resp, err := client.Chat(
		trustedChatContext(fixture.principal),
		fixture.chatRequest("logical-chat-success"),
	)
	if err != nil {
		t.Fatalf("Chat: %v", err)
	}

	calls := provider.callsSnapshot()
	if len(calls) != 1 {
		t.Fatalf("provider calls = %d, want 1", len(calls))
	}
	if preCallLogicalStatus != "IN_PROGRESS" || preCallAttemptStatus != "IN_PROGRESS" ||
		preCallTokens <= 0 || preCallCost <= 0 {
		t.Fatalf(
			"provider 前预占状态 = logical %q attempt %q tokens %d cost %d",
			preCallLogicalStatus, preCallAttemptStatus, preCallTokens, preCallCost,
		)
	}
	if calls[0].model != fixture.model {
		t.Fatalf("route model = %q, want %q", calls[0].model, fixture.model)
	}
	if got := resp.GetUsage().GetInputTokens(); got != 1000 {
		t.Fatalf("typed input tokens = %d, want 1000", got)
	}
	if got := resp.GetUsage().GetOutputTokens(); got != 500 {
		t.Fatalf("typed output tokens = %d, want 500", got)
	}
	if got := resp.GetCostDetail().GetActualMicroCny(); got != 2000 {
		t.Fatalf("actual cost = %d CNY_MICRO, want 2000", got)
	}
	if got := resp.GetCostDetail().GetSettlementStatus(); got != "SETTLED" {
		t.Fatalf("settlement status = %q, want SETTLED", got)
	}
	if resp.GetRouteVersion() != fixture.route || resp.GetPriceTableVersion() != fixture.priceTable {
		t.Fatalf("governance identity = %q/%q", resp.GetRouteVersion(), resp.GetPriceTableVersion())
	}
	if resp.GetModel() != fixture.model || resp.GetLogicalCallId() != "logical-chat-success" {
		t.Fatalf("response identity = model %q logical %q", resp.GetModel(), resp.GetLogicalCallId())
	}
	if len(resp.GetAttempts()) != 1 {
		t.Fatalf("attempt summaries = %d, want 1", len(resp.GetAttempts()))
	}
	attempt := resp.GetAttempts()[0]
	if attempt.GetAttemptId() == "" || attempt.GetStatus() != "SUCCEEDED" || attempt.GetCostMicroCny() != 2000 {
		t.Fatalf("attempt = %+v", attempt)
	}

	var (
		scopeID        string
		logicalID      string
		publicAttempt  string
		settledTokens  int64
		reservedTokens int64
		settledCost    int64
		reservedCost   int64
		ledgerID       string
		callStatus     string
	)
	if err := fixture.pool.QueryRow(context.Background(), `
		SELECT
			budget.budget_scope_id::text,
			call.logical_call_id,
			attempt.attempt_id::text,
			budget.provider_tokens_settled,
			budget.provider_tokens_reserved,
			budget.cost_settled_micro_cny,
			budget.cost_reserved_micro_cny,
			call.ledger_entry_id::text,
			call.status
		FROM llm_budget_scope budget
		JOIN llm_logical_call call
		  ON call.budget_scope_id = budget.budget_scope_id
		JOIN llm_provider_attempt attempt
		  ON attempt.logical_call_id = call.logical_call_id
		WHERE call.principal_id = $1
		  AND call.logical_call_id = 'logical-chat-success'`,
		fixture.principal,
	).Scan(
		&scopeID, &logicalID, &publicAttempt,
		&settledTokens, &reservedTokens,
		&settledCost, &reservedCost,
		&ledgerID, &callStatus,
	); err != nil {
		t.Fatalf("查询权威账本: %v", err)
	}
	if scopeID == "" || logicalID != "logical-chat-success" || publicAttempt != attempt.GetAttemptId() {
		t.Fatalf("ledger identity = scope %q logical %q attempt %q", scopeID, logicalID, publicAttempt)
	}
	if ledgerID != resp.GetLedgerEntryId() || callStatus != "SUCCEEDED" {
		t.Fatalf("ledger response mismatch = ledger %q status %q", ledgerID, callStatus)
	}
	if settledTokens != 1500 || reservedTokens != 0 || settledCost != 2000 || reservedCost != 0 {
		t.Fatalf(
			"budget settlement = tokens %d/%d cost %d/%d",
			settledTokens, reservedTokens, settledCost, reservedCost,
		)
	}
}

func TestProtocolKeepsLegacyChatFieldNumbers(t *testing.T) {
	t.Helper()
	cases := []struct {
		name string
		want map[int32]string
	}{
		{
			name: "ChatRequest",
			want: map[int32]string{
				1: "trace", 2: "role", 3: "messages", 4: "json_schema",
				5: "temperature", 6: "max_tokens", 7: "timeout_ms",
			},
		},
		{
			name: "ChatResponse",
			want: map[int32]string{
				1: "content", 2: "model", 3: "in_tokens", 4: "out_tokens", 5: "cost",
			},
		},
		{
			name: "ChatDelta",
			want: map[int32]string{
				1: "content", 2: "done", 3: "event",
			},
		},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			actual := map[int32]string{}
			switch tc.name {
			case "ChatRequest":
				requestFields := (&llmgwv1.ChatRequest{}).ProtoReflect().Descriptor().Fields()
				for i := 0; i < requestFields.Len(); i++ {
					field := requestFields.Get(i)
					actual[int32(field.Number())] = string(field.Name())
				}
			case "ChatResponse":
				responseFields := (&llmgwv1.ChatResponse{}).ProtoReflect().Descriptor().Fields()
				for i := 0; i < responseFields.Len(); i++ {
					field := responseFields.Get(i)
					actual[int32(field.Number())] = string(field.Name())
				}
			case "ChatDelta":
				deltaFields := (&llmgwv1.ChatDelta{}).ProtoReflect().Descriptor().Fields()
				for i := 0; i < deltaFields.Len(); i++ {
					field := deltaFields.Get(i)
					actual[int32(field.Number())] = string(field.Name())
				}
			}
			for number, name := range tc.want {
				if actual[number] != name {
					t.Errorf("%s field %d = %q, want %q", tc.name, number, actual[number], name)
				}
			}
		})
	}

	eventFields := (&llmgwv1.ChatStreamEvent{}).ProtoReflect().Descriptor().Fields()
	wantEventFields := map[int32]string{
		1: "sequence", 2: "type", 3: "logical_call_id", 4: "attempt_id",
		5: "model_id", 6: "delta_text", 7: "finish_reason", 8: "usage",
		9: "cost", 10: "ledger_entry_id", 11: "error_code",
		12: "schema_validated", 13: "structured_output", 14: "content",
		15: "attempts", 16: "route_version", 17: "price_table_version",
		18: "release_id", 19: "response_schema_key",
		20: "response_schema_version", 21: "cache_hit",
		22: "error_message", 23: "error_metadata",
	}
	for number, name := range wantEventFields {
		field := eventFields.ByNumber(protoreflect.FieldNumber(number))
		if field == nil || string(field.Name()) != name {
			t.Errorf("ChatStreamEvent field %d = %v, want %q", number, field, name)
		}
	}
	if eventFields.ByName("event_seq") != nil {
		t.Error("ChatStreamEvent 不应复用 run event_seq")
	}

	requestFields := (&llmgwv1.ChatRequest{}).ProtoReflect().Descriptor().Fields()
	for _, forbidden := range []string{"principal_id", "model", "provider", "base_url", "retry_count", "max_attempts"} {
		if requestFields.ByName(protoreflect.Name(forbidden)) != nil {
			t.Errorf("ChatRequest 暴露了不允许调用方覆盖的字段 %q", forbidden)
		}
	}
}

func TestChatUsesTrustedMetadataInsteadOfTraceOrBody(t *testing.T) {
	fixture := newLLMTestFixture(t)
	provider := &fakeProvider{response: llmgw.ProviderResponse{
		Content: "ok", InputTokens: 1, OutputTokens: 1, FinishReason: "STOP",
	}}
	client := fixture.chatClient(t, provider)
	req := fixture.chatRequest("logical-identity")
	req.Trace.SessionId = "forged-session"

	_, err := client.Chat(trustedChatContext("principal-other"), req)
	assertStableError(t, err, codes.PermissionDenied, llmgw.ReasonRunNotAllowed)
	if calls := provider.callsSnapshot(); len(calls) != 0 {
		t.Fatalf("身份拒绝仍调用 provider %d 次", len(calls))
	}

	_, err = client.Chat(context.Background(), fixture.chatRequest("logical-no-principal"))
	assertStableError(t, err, codes.Unauthenticated, llmgw.ReasonPrincipalRequired)
}

func TestChatRejectsDisabledModelBeforeProvider(t *testing.T) {
	fixture := newLLMTestFixture(t)
	if _, err := fixture.pool.Exec(context.Background(), `
		UPDATE llm_model_allowlist
		SET enabled = FALSE
		WHERE release_id = $1 AND model_id = $2`,
		fixture.releaseID, fixture.model,
	); err != nil {
		t.Fatalf("禁用模型: %v", err)
	}
	provider := &fakeProvider{response: llmgw.ProviderResponse{
		Content: "unexpected", InputTokens: 1, OutputTokens: 1, FinishReason: "STOP",
	}}
	client := fixture.chatClient(t, provider)

	_, err := client.Chat(
		trustedChatContext(fixture.principal),
		fixture.chatRequest("logical-model-disabled"),
	)
	assertStableError(t, err, codes.FailedPrecondition, llmgw.ReasonModelNotAllowed)
	if calls := provider.callsSnapshot(); len(calls) != 0 {
		t.Fatalf("模型拒绝仍调用 provider %d 次", len(calls))
	}
}

func TestChatRejectsRevokedReleaseBeforeProvider(t *testing.T) {
	fixture := newLLMTestFixture(t)
	if _, err := fixture.pool.Exec(context.Background(), `
		UPDATE release
		SET status = 'REVOKED', revoked_at = NOW()
		WHERE release_id = $1`,
		fixture.releaseID,
	); err != nil {
		t.Fatalf("撤销 release: %v", err)
	}
	provider := &fakeProvider{response: llmgw.ProviderResponse{
		Content: "unexpected", InputTokens: 1, OutputTokens: 1, FinishReason: "STOP",
	}}
	client := fixture.chatClient(t, provider)

	_, err := client.Chat(
		trustedChatContext(fixture.principal),
		fixture.chatRequest("logical-release-revoked"),
	)
	assertStableError(t, err, codes.FailedPrecondition, llmgw.ReasonReleaseRevoked)
	if calls := provider.callsSnapshot(); len(calls) != 0 {
		t.Fatalf("撤销 release 仍调用 provider %d 次", len(calls))
	}
}

func TestChatRejectsUnpublishedReleaseBeforeProvider(t *testing.T) {
	fixture := newLLMTestFixture(t)
	if _, err := fixture.pool.Exec(context.Background(), `
		UPDATE release
		SET status = 'STAGING', published_at = NULL, revoked_at = NULL
		WHERE release_id = $1`,
		fixture.releaseID,
	); err != nil {
		t.Fatalf("改为未发布 release: %v", err)
	}
	provider := &fakeProvider{response: llmgw.ProviderResponse{
		Content: "unexpected", InputTokens: 1, OutputTokens: 1, FinishReason: "STOP",
	}}
	client := fixture.chatClient(t, provider)

	_, err := client.Chat(
		trustedChatContext(fixture.principal),
		fixture.chatRequest("logical-release-staging"),
	)
	assertStableError(t, err, codes.FailedPrecondition, llmgw.ReasonReleaseUnavailable)
	if calls := provider.callsSnapshot(); len(calls) != 0 {
		t.Fatalf("未发布 release 仍调用 provider %d 次", len(calls))
	}
}

func TestChatAllowsOnlyExplicitStagingEvaluationWithinAttemptCap(t *testing.T) {
	fixture := newLLMTestFixture(t)
	if _, err := fixture.pool.Exec(context.Background(), `
		UPDATE release
		SET status = 'STAGING', published_at = NULL, revoked_at = NULL
		WHERE release_id = $1`,
		fixture.releaseID,
	); err != nil {
		t.Fatalf("改为 STAGING release: %v", err)
	}
	provider := &fakeProvider{response: llmgw.ProviderResponse{
		Content: `{"ok":true}`, InputTokens: 10, OutputTokens: 10,
		FinishReason: "STOP", UsageStatus: llmgw.ProviderUsageTrusted,
	}}
	client := fixture.chatClientWithOptions(
		t,
		provider,
		llmgw.WithEvaluationPolicy(llmgw.EvaluationPolicy{
			ReleaseID:           fixture.releaseID,
			PrincipalID:         fixture.principal,
			SessionIDs:          []string{fixture.sessionID},
			Roles:               []string{"profile"},
			MaxProviderAttempts: 1,
		}),
	)

	if _, err := client.Chat(
		trustedChatContext(fixture.principal),
		fixture.chatRequest("logical-staging-eval-1"),
	); err != nil {
		t.Fatalf("授权 STAGING 评测首次调用失败: %v", err)
	}
	_, err := client.Chat(
		trustedChatContext(fixture.principal),
		fixture.chatRequest("logical-staging-eval-2"),
	)
	assertStableError(
		t,
		err,
		codes.ResourceExhausted,
		llmgw.ReasonBudgetExceeded,
	)
	if calls := provider.callsSnapshot(); len(calls) != 1 {
		t.Fatalf("超过评测 attempt 上限后仍调用 provider %d 次", len(calls))
	}
}

func TestPublishedReleaseEvaluationRejectsBeforeProviderWhenBudgetCapsExceeded(
	t *testing.T,
) {
	for _, testCase := range []struct {
		name   string
		policy llmgw.EvaluationPolicy
	}{
		{
			name: "cost",
			policy: llmgw.EvaluationPolicy{
				MaxProviderAttempts: 45,
				MaxCostMicroCny:     1,
				MaxTokens:           5_000_000,
			},
		},
		{
			name: "tokens",
			policy: llmgw.EvaluationPolicy{
				MaxProviderAttempts: 45,
				MaxCostMicroCny:     3_000_000,
				MaxTokens:           1,
			},
		},
	} {
		t.Run(testCase.name, func(t *testing.T) {
			fixture := newLLMTestFixture(t)
			testCase.policy.ReleaseID = fixture.releaseID
			testCase.policy.PrincipalID = fixture.principal
			testCase.policy.SessionIDs = []string{fixture.sessionID}
			testCase.policy.Roles = []string{"profile"}
			provider := &fakeProvider{response: llmgw.ProviderResponse{
				Content: `{"ok":true}`, InputTokens: 10, OutputTokens: 10,
				FinishReason: "STOP", UsageStatus: llmgw.ProviderUsageTrusted,
			}}
			client := fixture.chatClientWithOptions(
				t,
				provider,
				llmgw.WithEvaluationPolicy(testCase.policy),
			)

			_, err := client.Chat(
				trustedChatContext(fixture.principal),
				fixture.chatRequest(
					"logical-active-eval-cap-"+testCase.name,
				),
			)
			assertStableError(
				t,
				err,
				codes.ResourceExhausted,
				llmgw.ReasonBudgetExceeded,
			)
			if calls := provider.callsSnapshot(); len(calls) != 0 {
				t.Fatalf(
					"预算上限拒绝后仍调用 provider %d 次",
					len(calls),
				)
			}
		})
	}
}

func TestEvaluationBudgetCapsAreScopedToBoundBatchSessions(
	t *testing.T,
) {
	fixture := newLLMTestFixture(t)
	provider := &fakeProvider{response: llmgw.ProviderResponse{
		Content: `{"ok":true}`, InputTokens: 10, OutputTokens: 10,
		FinishReason: "STOP", UsageStatus: llmgw.ProviderUsageTrusted,
	}}
	firstClient := fixture.chatClientWithOptions(
		t,
		provider,
		llmgw.WithEvaluationPolicy(llmgw.EvaluationPolicy{
			ReleaseID:           fixture.releaseID,
			PrincipalID:         fixture.principal,
			SessionIDs:          []string{fixture.sessionID},
			Roles:               []string{"profile"},
			MaxProviderAttempts: 1,
			MaxCostMicroCny:     3_000_000,
			MaxTokens:           5_000_000,
		}),
	)
	if _, err := firstClient.Chat(
		trustedChatContext(fixture.principal),
		fixture.chatRequest("logical-eval-first-session"),
	); err != nil {
		t.Fatalf("首批 session 首次调用失败: %v", err)
	}
	_, err := firstClient.Chat(
		trustedChatContext(fixture.principal),
		fixture.chatRequest("logical-eval-first-session-exhausted"),
	)
	assertStableError(
		t,
		err,
		codes.ResourceExhausted,
		llmgw.ReasonBudgetExceeded,
	)

	secondSessionID := uuid.NewString()
	secondRunID := uuid.NewString()
	if _, err := fixture.pool.Exec(
		context.Background(),
		`INSERT INTO chat_session (id, principal_id, status)
		 VALUES ($1, $2, 'active')`,
		secondSessionID,
		fixture.principal,
	); err != nil {
		t.Fatalf("seed second eval session: %v", err)
	}
	if _, err := fixture.pool.Exec(
		context.Background(),
		`INSERT INTO run (
		     run_id, session_id, principal_id, task_kind, task_input,
		     state, stage, release_id
		 ) VALUES ($1, $2, $3, 'GENERATE_PLAN', '{}'::jsonb,
		           'RUNNING', 'llm', $4)`,
		secondRunID,
		secondSessionID,
		fixture.principal,
		fixture.releaseID,
	); err != nil {
		t.Fatalf("seed second eval run: %v", err)
	}
	secondClient := fixture.chatClientWithOptions(
		t,
		provider,
		llmgw.WithEvaluationPolicy(llmgw.EvaluationPolicy{
			ReleaseID:           fixture.releaseID,
			PrincipalID:         fixture.principal,
			SessionIDs:          []string{secondSessionID},
			Roles:               []string{"profile"},
			MaxProviderAttempts: 1,
			MaxCostMicroCny:     3_000_000,
			MaxTokens:           5_000_000,
		}),
	)
	secondRequest := fixture.chatRequest(
		"logical-eval-second-session",
	)
	secondRequest.SessionId = secondSessionID
	secondRequest.RunId = secondRunID
	if _, err := secondClient.Chat(
		trustedChatContext(fixture.principal),
		secondRequest,
	); err != nil {
		t.Fatalf("新 batch session 不应继承旧批次额度: %v", err)
	}
}

func TestStagingEvaluationPolicyCoversBoundBatchSessionsAndRoles(t *testing.T) {
	fixture := newLLMTestFixture(t)
	if _, err := fixture.pool.Exec(context.Background(), `
		UPDATE release
		SET status = 'STAGING', published_at = NULL, revoked_at = NULL
		WHERE release_id = $1`,
		fixture.releaseID,
	); err != nil {
		t.Fatalf("改为 STAGING release: %v", err)
	}
	secondSessionID := uuid.NewString()
	secondRunID := uuid.NewString()
	if _, err := fixture.pool.Exec(context.Background(), `
		INSERT INTO chat_session (id, principal_id, status)
		VALUES ($1, $2, 'active')`,
		secondSessionID,
		fixture.principal,
	); err != nil {
		t.Fatalf("seed 第二评测会话: %v", err)
	}
	if _, err := fixture.pool.Exec(context.Background(), `
		INSERT INTO run (
			run_id, session_id, principal_id, task_kind, task_input,
			state, stage, release_id
		) VALUES ($1, $2, $3, 'EXPLAIN_RESULT', '{}'::jsonb, 'RUNNING', 'llm', $4)`,
		secondRunID,
		secondSessionID,
		fixture.principal,
		fixture.releaseID,
	); err != nil {
		t.Fatalf("seed 第二评测 run: %v", err)
	}
	if _, err := fixture.pool.Exec(context.Background(), `
		INSERT INTO llm_role_route (
			release_id, role, route_version, primary_model_id,
			fallback_model_ids, max_output_tokens, timeout_ms,
			max_attempts, price_table_version, requires_response_schema,
			allowed_data_classes, allow_result_cache
		)
		SELECT release_id, 'report_explain', route_version,
		       primary_model_id, fallback_model_ids, max_output_tokens,
		       timeout_ms, max_attempts, price_table_version,
		       requires_response_schema, allowed_data_classes,
		       allow_result_cache
		FROM llm_role_route
		WHERE release_id = $1
		  AND role = 'profile'`,
		fixture.releaseID,
	); err != nil {
		t.Fatalf("seed 第二评测角色路由: %v", err)
	}
	provider := &fakeProvider{response: llmgw.ProviderResponse{
		Content: `{"ok":true}`, InputTokens: 10, OutputTokens: 10,
		FinishReason: "STOP", UsageStatus: llmgw.ProviderUsageTrusted,
	}}
	client := fixture.chatClientWithOptions(
		t,
		provider,
		llmgw.WithEvaluationPolicy(llmgw.EvaluationPolicy{
			ReleaseID:   fixture.releaseID,
			PrincipalID: fixture.principal,
			SessionIDs: []string{
				fixture.sessionID,
				secondSessionID,
			},
			Roles: []string{
				"profile",
				"report_explain",
			},
			MaxProviderAttempts: 2,
		}),
	)

	if _, err := client.Chat(
		trustedChatContext(fixture.principal),
		fixture.chatRequest("logical-staging-batch-1"),
	); err != nil {
		t.Fatalf("批次首个 profile 调用失败: %v", err)
	}
	secondRequest := fixture.chatRequest(
		"logical-staging-batch-2",
	)
	secondRequest.SessionId = secondSessionID
	secondRequest.RunId = secondRunID
	secondRequest.Role = "report_explain"
	if _, err := client.Chat(
		trustedChatContext(fixture.principal),
		secondRequest,
	); err != nil {
		t.Fatalf("批次第二个 report_explain 调用失败: %v", err)
	}
	thirdRequest := fixture.chatRequest(
		"logical-staging-batch-3",
	)
	thirdRequest.SessionId = secondSessionID
	thirdRequest.RunId = secondRunID
	thirdRequest.Role = "report_explain"
	_, err := client.Chat(
		trustedChatContext(fixture.principal),
		thirdRequest,
	)
	assertStableError(
		t,
		err,
		codes.ResourceExhausted,
		llmgw.ReasonBudgetExceeded,
	)
	if calls := provider.callsSnapshot(); len(calls) != 2 {
		t.Fatalf(
			"跨会话/角色全局 attempt 上限失效，provider calls=%d",
			len(calls),
		)
	}
}

func TestStagingEvaluationDoesNotRetryOrFallbackPerCall(t *testing.T) {
	fixture := newLLMTestFixture(t)
	fixture.enableFallback(t)
	if _, err := fixture.pool.Exec(context.Background(), `
		UPDATE release
		SET status = 'STAGING', published_at = NULL, revoked_at = NULL
		WHERE release_id = $1`,
		fixture.releaseID,
	); err != nil {
		t.Fatalf("改为 STAGING release: %v", err)
	}
	provider := &fakeProvider{behaviors: []fakeBehavior{
		{err: &llmgw.ProviderFailure{
			Code:      llmgw.ReasonProviderRateLimited,
			Retryable: true,
		}},
		{response: llmgw.ProviderResponse{
			Content: `{"ok":true}`, InputTokens: 10, OutputTokens: 10,
			FinishReason: "STOP", UsageStatus: llmgw.ProviderUsageTrusted,
		}},
	}}
	client := fixture.chatClientWithOptions(
		t,
		provider,
		llmgw.WithEvaluationPolicy(llmgw.EvaluationPolicy{
			ReleaseID:           fixture.releaseID,
			PrincipalID:         fixture.principal,
			SessionIDs:          []string{fixture.sessionID},
			Roles:               []string{"profile"},
			MaxProviderAttempts: 2,
		}),
	)

	_, err := client.Chat(
		trustedChatContext(fixture.principal),
		fixture.chatRequest("logical-staging-eval-no-fallback"),
	)
	assertStableError(
		t,
		err,
		codes.ResourceExhausted,
		llmgw.ReasonProviderRateLimited,
	)
	if calls := provider.callsSnapshot(); len(calls) != 1 {
		t.Fatalf("评测模式不应在单次逻辑调用内重试，实际 provider calls=%d", len(calls))
	}
}

func TestChatRejectsMissingRunBindingBeforeProvider(t *testing.T) {
	fixture := newLLMTestFixture(t)
	provider := &fakeProvider{response: llmgw.ProviderResponse{
		Content: "unexpected", InputTokens: 1, OutputTokens: 1, FinishReason: "STOP",
	}}
	client := fixture.chatClient(t, provider)
	req := fixture.chatRequest("logical-invalid-run")
	req.RunId = uuid.NewString()

	_, err := client.Chat(trustedChatContext(fixture.principal), req)
	assertStableError(t, err, codes.PermissionDenied, llmgw.ReasonRunNotAllowed)
	if calls := provider.callsSnapshot(); len(calls) != 0 {
		t.Fatalf("非法 run 仍调用 provider %d 次", len(calls))
	}
}

func TestChatRejectsUnknownRoleBeforeProvider(t *testing.T) {
	fixture := newLLMTestFixture(t)
	provider := &fakeProvider{response: llmgw.ProviderResponse{
		Content: "unexpected", InputTokens: 1, OutputTokens: 1, FinishReason: "STOP",
	}}
	client := fixture.chatClient(t, provider)
	req := fixture.chatRequest("logical-role")
	req.Role = "strategy"

	_, err := client.Chat(trustedChatContext(fixture.principal), req)
	assertStableError(t, err, codes.InvalidArgument, llmgw.ReasonRoleNotAllowed)
	if calls := provider.callsSnapshot(); len(calls) != 0 {
		t.Fatalf("角色拒绝仍调用 provider %d 次", len(calls))
	}
}

func TestChatAcceptsRulePrefilterRoleWithRegisteredContract(
	t *testing.T,
) {
	fixture := newLLMTestFixture(t)
	ctx := context.Background()
	if _, err := fixture.pool.Exec(ctx, `
		INSERT INTO llm_role_route (
			release_id, role, route_version, primary_model_id,
			fallback_model_ids, max_output_tokens, timeout_ms,
			max_attempts, price_table_version,
			requires_response_schema, allowed_data_classes,
			allow_result_cache
		) VALUES (
			$1, 'rule_prefilter', 'rule-prefilter-test',
			$2, ARRAY[]::TEXT[], 2048, 30000, 2, $3,
			TRUE, ARRAY['PUBLIC_DATA']::TEXT[], FALSE
		)`,
		fixture.releaseID,
		fixture.model,
		fixture.priceTable,
	); err != nil {
		t.Fatalf("seed prefilter route: %v", err)
	}
	systemTemplate := "判断{{school_name}} {{application_year}} 的来源单元。"
	userTemplate := "只处理以下数据：{{units_json}}"
	templateDigest := sha256.Sum256(
		[]byte(systemTemplate + "\x00" + userTemplate),
	)
	if _, err := fixture.pool.Exec(ctx, `
		INSERT INTO llm_prompt_template (
			release_id, prompt_template_key, prompt_template_version,
			system_template, user_template, template_sha256
		) VALUES (
			$1, 'm8_rule_prefilter_units', 'v1',
			$2, $3, $4
		)`,
		fixture.releaseID,
		systemTemplate,
		userTemplate,
		hex.EncodeToString(templateDigest[:]),
	); err != nil {
		t.Fatalf("seed prefilter prompt: %v", err)
	}
	schema := `{
		"type":"object",
		"additionalProperties":false,
		"required":["units"],
		"properties":{
			"units":{
				"type":"array",
				"items":{
					"type":"object",
					"additionalProperties":false,
					"required":["unit_id","route","confidence","reason_code"],
					"properties":{
						"unit_id":{"type":"string"},
						"route":{"type":"string","enum":["EXTRACT","SAFE_SKIP"]},
						"confidence":{"type":"number"},
						"reason_code":{"type":"string"}
					}
				}
			}
		}
	}`
	schemaDigest := sha256.Sum256([]byte(schema))
	if _, err := fixture.pool.Exec(ctx, `
		INSERT INTO llm_response_schema (
			release_id, response_schema_key, response_schema_version,
			schema_json, schema_sha256
		) VALUES (
			$1, 'm8_rule_prefilter_units_v1', 'v1',
			$2::jsonb, $3
		)`,
		fixture.releaseID,
		schema,
		hex.EncodeToString(schemaDigest[:]),
	); err != nil {
		t.Fatalf("seed prefilter schema: %v", err)
	}
	provider := &fakeProvider{response: llmgw.ProviderResponse{
		Content: `{"units":[{"unit_id":"rsu_000000000000000000000001",` +
			`"route":"EXTRACT","confidence":0.98,` +
			`"reason_code":"ELIGIBILITY_CONTENT"}]}`,
		InputTokens:  20,
		OutputTokens: 10,
		FinishReason: "STOP",
		UsageStatus:  llmgw.ProviderUsageTrusted,
	}}
	client := fixture.chatClient(t, provider)
	req := fixture.chatRequest("logical-rule-prefilter")
	req.Role = "rule_prefilter"
	req.PromptTemplateKey = "m8_rule_prefilter_units"
	req.PromptTemplateVersion = "v1"
	req.ResponseSchemaKey = "m8_rule_prefilter_units_v1"
	req.ResponseSchemaVersion = "v1"
	req.PromptVariables = map[string]string{
		"school_name":      "测试大学",
		"application_year": "2025",
		"units_json":       "[]",
	}

	resp, err := client.Chat(
		trustedChatContext(fixture.principal),
		req,
	)
	if err != nil {
		t.Fatalf("rule_prefilter Chat: %v", err)
	}
	if calls := provider.callsSnapshot(); len(calls) != 1 {
		t.Fatalf("rule_prefilter provider calls = %d, want 1", len(calls))
	}
	if resp.GetModel() != fixture.model {
		t.Fatalf("rule_prefilter model = %q", resp.GetModel())
	}
}

func TestChatRejectsMissingPriceBeforeProvider(t *testing.T) {
	fixture := newLLMTestFixture(t)
	emptyPriceTable := "price_m5a_32_empty"
	if _, err := fixture.pool.Exec(context.Background(), `
		INSERT INTO llm_price_table (
			price_table_version, currency_unit, effective_at, published_at
		) VALUES ($1, 'CNY_MICRO', NOW() - INTERVAL '1 minute', NOW())`,
		emptyPriceTable,
	); err != nil {
		t.Fatalf("创建空价格版本: %v", err)
	}
	if _, err := fixture.pool.Exec(context.Background(), `
		UPDATE llm_role_route
		SET price_table_version = $1
		WHERE release_id = $2 AND role = 'profile'`,
		emptyPriceTable, fixture.releaseID,
	); err != nil {
		t.Fatalf("绑定空价格版本: %v", err)
	}
	provider := &fakeProvider{response: llmgw.ProviderResponse{
		Content: "unexpected", InputTokens: 1, OutputTokens: 1, FinishReason: "STOP",
	}}
	client := fixture.chatClient(t, provider)

	_, err := client.Chat(
		trustedChatContext(fixture.principal),
		fixture.chatRequest("logical-price"),
	)
	assertStableError(t, err, codes.FailedPrecondition, llmgw.ReasonPriceUnavailable)
	if calls := provider.callsSnapshot(); len(calls) != 0 {
		t.Fatalf("价格拒绝仍调用 provider %d 次", len(calls))
	}
}

func TestChatBudgetRejectCreatesNoProviderAttempt(t *testing.T) {
	fixture := newLLMTestFixture(t)
	fixture.seedPrincipalBudget(t, 1)
	provider := &fakeProvider{response: llmgw.ProviderResponse{
		Content: "unexpected", InputTokens: 1, OutputTokens: 1, FinishReason: "STOP",
	}}
	client := fixture.chatClient(t, provider)

	_, err := client.Chat(
		trustedChatContext(fixture.principal),
		fixture.chatRequest("logical-budget"),
	)
	assertStableError(t, err, codes.ResourceExhausted, llmgw.ReasonAccountBudgetExceeded)
	if calls := provider.callsSnapshot(); len(calls) != 0 {
		t.Fatalf("预算拒绝仍调用 provider %d 次", len(calls))
	}
	var attempts int
	if err := fixture.pool.QueryRow(context.Background(),
		`SELECT count(*) FROM llm_provider_attempt WHERE logical_call_id = 'logical-budget'`,
	).Scan(&attempts); err != nil {
		t.Fatalf("统计 attempt: %v", err)
	}
	if attempts != 0 {
		t.Fatalf("预算拒绝创建了 %d 个 attempt", attempts)
	}
}

func TestBudgetOverrunBlocksSubsequentChatBeforeProvider(t *testing.T) {
	fixture := newLLMTestFixture(t)
	fixture.seedPrincipalBudget(t, 10_000_000)
	provider := &fakeProvider{response: llmgw.ProviderResponse{
		Content: "用量异常", InputTokens: 1_000_000, OutputTokens: 1,
		FinishReason: "STOP",
		UsageStatus:  llmgw.ProviderUsageTrusted,
	}}
	client := fixture.chatClient(t, provider)

	_, err := client.Chat(
		trustedChatContext(fixture.principal),
		fixture.chatRequest("logical-overrun-first"),
	)
	assertStableError(t, err, codes.ResourceExhausted, llmgw.ReasonBudgetOverrun)
	if calls := provider.callsSnapshot(); len(calls) != 1 {
		t.Fatalf("首次超预留调用 provider %d 次, want 1", len(calls))
	}

	var budgetStatus, callStatus string
	if err := fixture.pool.QueryRow(context.Background(), `
		SELECT budget.status, call.status
		FROM llm_principal_budget_account budget
		JOIN llm_logical_call call
		  ON call.principal_id = budget.principal_id
		WHERE call.logical_call_id = 'logical-overrun-first'`,
	).Scan(&budgetStatus, &callStatus); err != nil {
		t.Fatalf("读取超限状态: %v", err)
	}
	if budgetStatus != "BUDGET_OVERRUN" || callStatus != "BUDGET_OVERRUN" {
		t.Fatalf("超限状态 = budget %q call %q", budgetStatus, callStatus)
	}

	_, err = client.Chat(
		trustedChatContext(fixture.principal),
		fixture.chatRequest("logical-overrun-next"),
	)
	assertStableError(t, err, codes.ResourceExhausted, llmgw.ReasonBudgetOverrun)
	if calls := provider.callsSnapshot(); len(calls) != 1 {
		t.Fatalf("超限作用域后续调用 provider %d 次, want 1", len(calls))
	}
}
