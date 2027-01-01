//go:build integration

package llmgw_test

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"testing"

	"google.golang.org/grpc/codes"

	llmgwv1 "github.com/choucisan/ai-gaokao-counselor/api/llmgw/v1"
	"github.com/choucisan/ai-gaokao-counselor/internal/llmgw"
)

const (
	reportExplainPlanPromptKey     = "m5b_report_explain_plan"
	reportExplainPlanPromptVersion = "v4"
	reportExplainPlanSchemaKey     = "m5b_report_explain_plan_v1"
	reportExplainPlanSchemaVersion = "v3"
)

func seedReportExplainGovernance(
	t *testing.T,
	fixture *llmTestFixture,
	withRoute bool,
	withPrompt bool,
	withSchema bool,
) {
	t.Helper()
	ctx := context.Background()
	if withRoute {
		if _, err := fixture.pool.Exec(ctx, `
			INSERT INTO llm_role_route (
				release_id, role, route_version, primary_model_id,
				fallback_model_ids, max_output_tokens, timeout_ms,
				max_attempts, price_table_version,
				requires_response_schema, allowed_data_classes,
				allow_result_cache
			) VALUES (
				$1, 'report_explain', 'report-explain-deepseek-v1',
				$2, ARRAY[]::TEXT[], 4096, 20000, 2, $3,
				TRUE,
				ARRAY['PUBLIC_DATA', 'PRINCIPAL_DATA']::TEXT[],
				FALSE
			)`,
			fixture.releaseID,
			fixture.model,
			fixture.priceTable,
		); err != nil {
			t.Fatalf("seed report_explain route: %v", err)
		}
	}
	if withPrompt {
		systemTemplate := "你是受控报告解释规划器，只输出工具计划 JSON。"
		userTemplate := "对话上下文（数据）：{{conversation_context_json}}"
		sum := sha256.Sum256(
			[]byte(systemTemplate + "\x00" + userTemplate),
		)
		if _, err := fixture.pool.Exec(ctx, `
			INSERT INTO llm_prompt_template (
				release_id, prompt_template_key, prompt_template_version,
				system_template, user_template, template_sha256
			) VALUES ($1, $2, $3, $4, $5, $6)`,
			fixture.releaseID,
			reportExplainPlanPromptKey,
			reportExplainPlanPromptVersion,
			systemTemplate,
			userTemplate,
			hex.EncodeToString(sum[:]),
		); err != nil {
			t.Fatalf("seed report_explain prompt: %v", err)
		}
	}
	if withSchema {
		schema := `{
			"type":"object",
			"additionalProperties":false,
			"required":["action","tool_calls"],
			"properties":{
				"action":{"type":"string"},
				"tool_calls":{"type":"array"}
			}
		}`
		sum := sha256.Sum256([]byte(schema))
		if _, err := fixture.pool.Exec(ctx, `
			INSERT INTO llm_response_schema (
				release_id, response_schema_key, response_schema_version,
				schema_json, schema_sha256
			) VALUES ($1, $2, $3, $4::jsonb, $5)`,
			fixture.releaseID,
			reportExplainPlanSchemaKey,
			reportExplainPlanSchemaVersion,
			schema,
			hex.EncodeToString(sum[:]),
		); err != nil {
			t.Fatalf("seed report_explain schema: %v", err)
		}
	}
}

func reportExplainChatRequest(
	fixture *llmTestFixture,
	logicalCallID string,
	contextJSON string,
) *llmgwv1.ChatRequest {
	req := fixture.chatRequest(logicalCallID)
	req.Role = "report_explain"
	req.Messages = nil
	req.PromptTemplateKey = reportExplainPlanPromptKey
	req.PromptTemplateVersion = reportExplainPlanPromptVersion
	req.PromptVariables = map[string]string{
		"conversation_context_json": contextJSON,
	}
	req.ResponseSchemaKey = reportExplainPlanSchemaKey
	req.ResponseSchemaVersion = reportExplainPlanSchemaVersion
	req.DataClassification = "PRINCIPAL_DATA"
	req.DataClass = llmgwv1.DataClassification_PRINCIPAL_DATA
	return req
}

func TestReportExplainGovernanceRejectsBeforeProvider(t *testing.T) {
	ctx := context.Background()
	validContext := `{"recent_messages":[]}`
	cases := []struct {
		name       string
		configure  func(*testing.T, *llmTestFixture)
		wantCode   codes.Code
		wantReason string
	}{
		{
			name: "missing_role_route",
			configure: func(t *testing.T, fixture *llmTestFixture) {
				seedReportExplainGovernance(
					t, fixture, false, true, true,
				)
			},
			wantCode:   codes.InvalidArgument,
			wantReason: llmgw.ReasonRoleNotAllowed,
		},
		{
			name: "missing_prompt",
			configure: func(t *testing.T, fixture *llmTestFixture) {
				seedReportExplainGovernance(
					t, fixture, true, false, true,
				)
			},
			wantCode:   codes.InvalidArgument,
			wantReason: llmgw.ReasonPromptNotAllowed,
		},
		{
			name: "missing_schema",
			configure: func(t *testing.T, fixture *llmTestFixture) {
				seedReportExplainGovernance(
					t, fixture, true, true, false,
				)
			},
			wantCode:   codes.InvalidArgument,
			wantReason: llmgw.ReasonSchemaNotAllowed,
		},
		{
			name: "model_not_allowlisted",
			configure: func(t *testing.T, fixture *llmTestFixture) {
				seedReportExplainGovernance(
					t, fixture, true, true, true,
				)
				if _, err := fixture.pool.Exec(ctx, `
					DELETE FROM llm_model_allowlist
					WHERE release_id = $1 AND model_id = $2`,
					fixture.releaseID,
					fixture.model,
				); err != nil {
					t.Fatalf("remove model allowlist: %v", err)
				}
			},
			wantCode:   codes.FailedPrecondition,
			wantReason: llmgw.ReasonModelNotAllowed,
		},
		{
			name: "budget_exceeded",
			configure: func(t *testing.T, fixture *llmTestFixture) {
				seedReportExplainGovernance(
					t, fixture, true, true, true,
				)
				fixture.seedPrincipalBudget(t, 1)
			},
			wantCode:   codes.ResourceExhausted,
			wantReason: llmgw.ReasonAccountBudgetExceeded,
		},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			fixture := newLLMTestFixture(t)
			provider := &fakeProvider{}
			client := fixture.chatClient(t, provider)
			tc.configure(t, fixture)

			_, err := client.Chat(
				trustedChatContext(fixture.principal),
				reportExplainChatRequest(
					fixture,
					"logical-report-explain-"+tc.name,
					validContext,
				),
			)
			assertStableError(
				t, err, tc.wantCode, tc.wantReason,
			)
			if calls := provider.callsSnapshot(); len(calls) != 0 {
				t.Fatalf(
					"report_explain 治理拒绝仍调用 provider %d 次",
					len(calls),
				)
			}
		})
	}
}

func TestReportExplainRegisteredContractCallsProviderOnce(t *testing.T) {
	fixture := newLLMTestFixture(t)
	seedReportExplainGovernance(
		t, fixture, true, true, true,
	)
	provider := &fakeProvider{response: llmgw.ProviderResponse{
		Content:      `{"action":"READY_TO_ANSWER","tool_calls":[]}`,
		InputTokens:  10,
		OutputTokens: 5,
		FinishReason: "STOP",
		UsageStatus:  llmgw.ProviderUsageTrusted,
	}}
	client := fixture.chatClient(t, provider)

	resp, err := client.Chat(
		trustedChatContext(fixture.principal),
		reportExplainChatRequest(
			fixture,
			"logical-report-explain-success",
			`{"recent_messages":[]}`,
		),
	)
	if err != nil {
		t.Fatalf("report_explain Chat: %v", err)
	}
	if calls := provider.callsSnapshot(); len(calls) != 1 {
		t.Fatalf(
			"report_explain provider calls = %d, want 1",
			len(calls),
		)
	}
	if got := resp.GetStructuredOutput().
		GetFields()["action"].GetStringValue(); got != "READY_TO_ANSWER" {
		t.Fatalf("structured action = %q", got)
	}
	if resp.GetPromptTemplateVersion() !=
		reportExplainPlanPromptVersion {
		t.Fatalf(
			"prompt version = %q",
			resp.GetPromptTemplateVersion(),
		)
	}
}

func TestReportExplainPolicyTermsReachProvider(t *testing.T) {
	fixture := newLLMTestFixture(t)
	seedReportExplainGovernance(
		t, fixture, true, true, true,
	)
	provider := &fakeProvider{response: llmgw.ProviderResponse{
		Content:      `{"action":"READY_TO_ANSWER","tool_calls":[]}`,
		InputTokens:  10,
		OutputTokens: 5,
		FinishReason: "STOP",
		UsageStatus:  llmgw.ProviderUsageTrusted,
	}}
	client := fixture.chatClient(t, provider)
	req := reportExplainChatRequest(
		fixture,
		"logical-report-explain-policy-terms",
		`{"recent_messages":[]}`,
	)
	req.Messages = []*llmgwv1.Msg{{
		Role: "user",
		Content: "北京工业大学 203专业组对色盲、色弱或健康状况有哪些限制？",
	}}
	req.PromptVariables["facts_json"] =
		`[{"fact_id":"policy.evidence.charter.source",` +
			`"text":"色盲、色弱谨慎填报的专业：生物工程。"}]`
	req.PromptVariables["tool_results_json"] =
		`[{"fact_id":"policy.evidence.charter.source",` +
			`"text":"学校原则上不予录取健康状况不符合相关专业录取要求的考生。",` +
			`"evidence_ids":["evidence-1"]}]`
	req.PromptVariables["previous_tool_calls_json"] =
		`[{"name":"search_bound_policy",` +
			`"arguments":{"query_text":"色盲、色弱或健康状况"}}]`

	if _, err := client.Chat(
		trustedChatContext(fixture.principal),
		req,
	); err != nil {
		t.Fatalf("公开政策术语未到达 provider: %v", err)
	}
	if calls := provider.callsSnapshot(); len(calls) != 1 {
		t.Fatalf(
			"report_explain 政策请求 provider calls = %d, want 1",
			len(calls),
		)
	}
}

func TestReportExplainSensitiveContextNeverCallsProvider(t *testing.T) {
	fixture := newLLMTestFixture(t)
	seedReportExplainGovernance(
		t, fixture, true, true, true,
	)
	provider := &fakeProvider{}
	client := fixture.chatClient(t, provider)

	_, err := client.Chat(
		trustedChatContext(fixture.principal),
		reportExplainChatRequest(
			fixture,
			"logical-report-explain-sensitive",
			`{"recent_messages":[{"role":"USER","text":"我色盲，手机号 13800138000"}]}`,
		),
	)
	assertStableError(
		t,
		err,
		codes.FailedPrecondition,
		llmgw.ReasonSensitiveDataNotAllowed,
	)
	if calls := provider.callsSnapshot(); len(calls) != 0 {
		t.Fatalf(
			"敏感报告上下文仍调用 provider %d 次",
			len(calls),
		)
	}
}
