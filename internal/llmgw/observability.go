package llmgw

import (
	"context"
	"errors"
	"strings"
	"time"

	kerrors "github.com/go-kratos/kratos/v2/errors"
	"go.opentelemetry.io/otel"
	"go.opentelemetry.io/otel/attribute"
	"go.opentelemetry.io/otel/codes"
	"go.opentelemetry.io/otel/trace"

	llmgwv1 "github.com/choucisan/ai-gaokao-counselor/api/llmgw/v1"
)

const llmTracerName = "svc-llm-gateway"

func (s *Service) startLogicalCallSpan(
	ctx context.Context,
	role string,
) (context.Context, trace.Span) {
	return otel.Tracer(llmTracerName).Start(
		ctx,
		"llm.logical_call",
		trace.WithSpanKind(trace.SpanKindInternal),
		trace.WithAttributes(
			attribute.String(
				"model_role",
				safeModelRole(role),
			),
		),
	)
}

func (s *Service) finishLogicalCallSpan(
	ctx context.Context,
	span trace.Span,
	role string,
	response *llmgwv1.ChatResponse,
	err error,
) {
	if span == nil {
		return
	}
	span.SetAttributes(
		attribute.String("model_role", safeModelRole(role)),
	)
	modelID := ""
	status := "SUCCEEDED"
	if response != nil {
		modelID = safeSpanIdentifier(response.GetModel())
		span.SetAttributes(
			attribute.String("model_id", modelID),
			attribute.Bool(
				"cache_hit",
				response.GetCacheHit(),
			),
		)
		if usage := response.GetUsage(); usage != nil {
			span.SetAttributes(
				attribute.Int64(
					"input_tokens",
					int64(usage.GetInputTokens()),
				),
				attribute.Int64(
					"output_tokens",
					int64(usage.GetOutputTokens()),
				),
			)
		}
		if cost := response.GetCostDetail(); cost != nil {
			span.SetAttributes(
				attribute.Int64(
					"cost_micro_usd",
					cost.GetActualMicroUsd(),
				),
			)
		}
		if response.GetCacheHit() {
			status = "CACHE_HIT"
		}
	}
	if err != nil {
		reason := stableErrorReason(err)
		status = "FAILED"
		span.SetAttributes(
			attribute.String(
				"stable_error_code",
				reason,
			),
		)
		span.SetStatus(codes.Error, reason)
		if isBudgetRejection(reason) && s.metrics != nil {
			s.metrics.LLMBudgetRejection(ctx, reason)
		}
		if s.metrics != nil {
			switch reason {
			case ReasonModelCallsDisabled:
				s.metrics.LLMRuntimeGateRejection(
					ctx,
					"EMERGENCY_STOP",
					reason,
				)
			case ReasonProviderCapacityExceeded:
				s.metrics.LLMRuntimeGateRejection(
					ctx,
					"PROVIDER_CAPACITY",
					reason,
				)
			case ReasonProviderCircuitOpen,
				ReasonProviderCircuitUnavailable:
				s.metrics.LLMRuntimeGateRejection(
					ctx,
					"PROVIDER_CIRCUIT",
					reason,
				)
			}
		}
	} else {
		span.SetStatus(codes.Ok, "")
	}
	if response != nil ||
		(err != nil && isModelCallFailure(stableErrorReason(err))) {
		if s.metrics != nil {
			s.metrics.AgentModelCall(
				ctx,
				role,
				modelID,
				status,
			)
		}
	}
	span.End()
}

func (s *Service) callProviderAttempt(
	ctx context.Context,
	prepared *preparedCall,
	attemptNo int32,
) (ProviderResponse, error) {
	ctx, span := otel.Tracer(llmTracerName).Start(
		ctx,
		"llm.provider_attempt",
		trace.WithSpanKind(trace.SpanKindInternal),
		trace.WithAttributes(
			attribute.String(
				"model_role",
				safeModelRole(prepared.role),
			),
			attribute.String(
				"model_id",
				safeSpanIdentifier(prepared.selected.modelID),
			),
			attribute.String(
				"provider",
				safeSpanIdentifier(prepared.selected.provider),
			),
			attribute.Int(
				"attempt_no",
				int(attemptNo),
			),
		),
	)
	leases, capacityErr := s.acquireProviderCapacity(ctx, prepared)
	if capacityErr != nil {
		span.SetAttributes(
			attribute.String(
				"stable_error_code",
				ReasonProviderCapacityExceeded,
			),
		)
		span.SetStatus(codes.Error, ReasonProviderCapacityExceeded)
		span.End()
		return ProviderResponse{}, capacityErr
	}
	defer func() {
		if len(leases) == 0 {
			return
		}
		releaseCtx, cancel := context.WithTimeout(
			context.Background(),
			2*time.Second,
		)
		defer cancel()
		s.releaseProviderCapacity(releaseCtx, leases)
	}()
	requestCtx, requestSpan := startProviderRequestSpan(
		ctx,
		prepared.providerRequest,
	)
	s.recordProviderInFlight(prepared, 1)
	response, err := s.provider.Chat(
		requestCtx,
		prepared.providerRequest,
	)
	s.recordProviderInFlight(prepared, -1)
	finishProviderRequestSpan(
		requestSpan,
		response,
		err,
	)
	attemptStatus := providerAttemptStatus(err)
	if err != nil {
		reason := providerAttemptReason(err)
		span.SetAttributes(
			attribute.String(
				"stable_error_code",
				reason,
			),
		)
		span.SetStatus(codes.Error, reason)
	} else {
		span.SetAttributes(
			attribute.Int64(
				"input_tokens",
				response.InputTokens,
			),
			attribute.Int64(
				"output_tokens",
				response.OutputTokens,
			),
		)
		span.SetStatus(codes.Ok, "")
	}
	span.SetAttributes(
		attribute.String("provider_status", attemptStatus),
	)
	if s.metrics != nil {
		s.metrics.LLMProviderAttempt(
			ctx,
			prepared.role,
			prepared.selected.modelID,
			prepared.selected.provider,
			attemptStatus,
		)
	}
	span.End()
	return response, err
}

func (s *Service) recordProviderInFlight(
	prepared *preparedCall,
	delta int64,
) {
	if s.metrics == nil || prepared == nil {
		return
	}
	s.metrics.LLMProviderInFlight(
		context.Background(),
		prepared.role,
		prepared.selected.provider,
		prepared.selected.modelID,
		delta,
	)
}

func (s *Service) recordProviderCost(
	ctx context.Context,
	role string,
	modelID string,
	provider string,
	costMicroUSD int64,
) {
	if s.metrics == nil || costMicroUSD <= 0 {
		return
	}
	s.metrics.LLMProviderCost(
		ctx,
		role,
		modelID,
		provider,
		costMicroUSD,
	)
}

func (s *Service) recordProviderTokens(
	ctx context.Context,
	role string,
	modelID string,
	provider string,
	inputTokens int64,
	outputTokens int64,
) {
	if s.metrics == nil {
		return
	}
	s.metrics.LLMProviderTokenUsage(
		ctx,
		role,
		modelID,
		provider,
		inputTokens,
		outputTokens,
	)
}

func (s *Service) adjustReconciliationPending(
	ctx context.Context,
	reason string,
	delta int64,
) {
	if s.metrics == nil {
		return
	}
	s.metrics.AdjustLLMReconciliationPending(
		ctx,
		reason,
		delta,
	)
}

func startProviderRequestSpan(
	ctx context.Context,
	request ProviderRequest,
) (context.Context, trace.Span) {
	return otel.Tracer(llmTracerName).Start(
		ctx,
		"llm.provider.request",
		trace.WithSpanKind(trace.SpanKindClient),
		trace.WithAttributes(
			attribute.String(
				"model_role",
				safeModelRole(request.ModelRole),
			),
			attribute.String(
				"model_id",
				safeSpanIdentifier(request.Model),
			),
			attribute.String(
				"provider",
				safeSpanIdentifier(request.Provider),
			),
			attribute.Int(
				"attempt_no",
				int(request.AttemptNo),
			),
		),
	)
}

func finishProviderRequestSpan(
	span trace.Span,
	response ProviderResponse,
	err error,
) {
	if span == nil {
		return
	}
	if err != nil {
		reason := providerAttemptReason(err)
		span.SetAttributes(
			attribute.String(
				"stable_error_code",
				reason,
			),
		)
		span.SetStatus(codes.Error, reason)
	} else {
		span.SetAttributes(
			attribute.Int64(
				"input_tokens",
				response.InputTokens,
			),
			attribute.Int64(
				"output_tokens",
				response.OutputTokens,
			),
		)
		span.SetStatus(codes.Ok, "")
	}
	span.End()
}

func stableErrorReason(err error) string {
	if err == nil {
		return ""
	}
	reason := strings.TrimSpace(
		kerrors.FromError(err).GetReason(),
	)
	if reason == "" || reason == "UNKNOWN" {
		if errors.Is(err, context.DeadlineExceeded) {
			return ReasonProviderTimeout
		}
		if errors.Is(err, context.Canceled) {
			return "CANCELED"
		}
		return "INTERNAL"
	}
	return safeSpanIdentifier(reason)
}

func providerAttemptStatus(err error) string {
	if err == nil {
		return "SUCCEEDED"
	}
	var failure *ProviderFailure
	if errors.As(err, &failure) {
		if failure.Retryable {
			return "RETRYABLE_FAILURE"
		}
		return "FAILED"
	}
	if errors.Is(err, ErrProviderNotCharged) {
		return "NO_CHARGE"
	}
	return "PENDING_RECONCILIATION"
}

func providerAttemptReason(err error) string {
	if err == nil {
		return ""
	}
	var failure *ProviderFailure
	if errors.As(err, &failure) {
		return safeSpanIdentifier(failure.Code)
	}
	if errors.Is(err, ErrProviderNotCharged) {
		return "PROVIDER_NOT_CHARGED"
	}
	if errors.Is(err, context.DeadlineExceeded) {
		return ReasonProviderTimeout
	}
	return ReasonReconciliation
}

func isBudgetRejection(reason string) bool {
	switch strings.ToUpper(strings.TrimSpace(reason)) {
	case ReasonBudgetExceeded, ReasonAccountBudgetExceeded,
		ReasonGlobalBudgetExceeded, ReasonBudgetOverrun,
		"BUDGET_EXHAUSTED":
		return true
	default:
		return false
	}
}

func isModelCallFailure(reason string) bool {
	switch strings.ToUpper(strings.TrimSpace(reason)) {
	case ReasonProviderUnavailable,
		ReasonProviderRateLimited,
		ReasonProviderBadRequest,
		ReasonProviderAuthFailed,
		ReasonSchemaUnsupported,
		ReasonProviderTimeout,
		ReasonStreamInterrupted,
		ReasonStreamStartFailed,
		ReasonReconciliation,
		ReasonSchemaValidationFailed,
		ReasonRuleModelOutputTruncated,
		ReasonSensitiveDataNotAllowed:
		return true
	default:
		return false
	}
}

func safeModelRole(value string) string {
	switch strings.ToLower(strings.TrimSpace(value)) {
	case "profile", "report", "report_explain", "verify",
		"policy_qa", "rule_extract", "rule_prefilter",
		"rule_audit", "rule_binding_suggest":
		return strings.ToLower(strings.TrimSpace(value))
	default:
		return "other"
	}
}

func safeSpanIdentifier(value string) string {
	normalized := strings.TrimSpace(value)
	if normalized == "" || len(normalized) > 64 {
		return "other"
	}
	for _, character := range normalized {
		if character >= 'a' && character <= 'z' ||
			character >= 'A' && character <= 'Z' ||
			character >= '0' && character <= '9' ||
			character == '_' || character == '-' ||
			character == '.' {
			continue
		}
		return "other"
	}
	return normalized
}
