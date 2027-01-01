package llmgw

import (
	"context"
	"errors"

	"google.golang.org/grpc/codes"

	llmgwv1 "github.com/choucisan/ai-gaokao-counselor/api/llmgw/v1"
	"github.com/choucisan/ai-gaokao-counselor/internal/pkg/ratelimit"
)

func (s *Service) executeProviderAttempts(
	ctx context.Context,
	prepared *preparedCall,
	observer callObserver,
) (*llmgwv1.ChatResponse, error) {
	defer s.releasePendingProviderCapacity(prepared)
	candidateCount := len(prepared.route.models)
	if int64(candidateCount) > int64(effectiveAttemptLimit(prepared.route)) {
		candidateCount = int(effectiveAttemptLimit(prepared.route))
	}
	for candidateIndex := 0; candidateIndex < candidateCount; candidateIndex++ {
		allowed, _, circuitErr := s.providerCircuitAllows(
			ctx,
			prepared.selected,
		)
		if circuitErr != nil {
			if candidateIndex == 0 {
				s.releasePendingProviderCapacity(prepared)
			}
			return nil, s.releaseKnownUnchargedFailure(
				ctx,
				prepared,
				"",
				ReasonProviderCircuitUnavailable,
				circuitErr,
			)
		}
		if !allowed {
			if candidateIndex == 0 {
				s.releasePendingProviderCapacity(prepared)
			}
			if candidateIndex+1 < candidateCount {
				if err := s.finishRetryableAttempt(
					ctx,
					prepared,
					&ProviderFailure{
						Code:      ReasonProviderCircuitOpen,
						Retryable: true,
					},
				); err != nil {
					return nil, err
				}
				continue
			}
			return nil, s.releaseKnownUnchargedFailure(
				ctx,
				prepared,
				"",
				ReasonProviderCircuitOpen,
				newStableError(
					codes.Unavailable,
					503,
					ReasonProviderCircuitOpen,
					"供应商熔断已打开，请稍后重试",
				),
			)
		}

		var leases []ratelimit.Lease
		if candidateIndex == 0 {
			leases = prepared.providerCapacity
			prepared.providerCapacity = nil
		} else {
			model := prepared.route.models[candidateIndex]
			leases, circuitErr = s.acquireProviderCapacity(
				ctx,
				prepared.route,
				model,
			)
			if circuitErr != nil {
				return nil, s.releaseKnownUnchargedFailure(
					ctx,
					prepared,
					"",
					ReasonProviderCapacityExceeded,
					circuitErr,
				)
			}
			if err := s.startAttempt(
				ctx,
				prepared,
				model,
				int32(candidateIndex+1),
			); err != nil {
				s.releaseProviderCapacity(context.Background(), leases)
				return nil, err
			}
		}
		providerCtx, cancel := context.WithTimeout(ctx, prepared.providerRequest.Timeout)
		providerResponse, providerErr := s.callProviderAttempt(
			providerCtx,
			prepared,
			int32(candidateIndex+1),
			leases,
		)
		cancel()
		if providerErr != nil {
			var capacityErr *providerCapacityError
			if errors.As(providerErr, &capacityErr) {
				return nil, s.releaseKnownUnchargedFailure(
					ctx,
					prepared,
					"",
					ReasonProviderCapacityExceeded,
					capacityErr.stable,
				)
			}
			if observer != nil && ctx.Err() != nil &&
				errors.Is(providerErr, context.Canceled) {
				return nil, s.markProviderUnknownWithReason(
					ctx, prepared, providerErr, ReasonStreamInterrupted,
				)
			}
			var failure *ProviderFailure
			if errors.As(providerErr, &failure) {
				if circuitCountsFailure(failure.Code) {
					s.recordProviderCircuit(
						ctx,
						prepared.selected,
						false,
					)
				}
				if failure.Retryable && candidateIndex+1 < candidateCount {
					if err := s.waitRetry(
						ctx,
						candidateIndex+1,
					); err != nil {
						return nil, s.releaseKnownUnchargedFailure(
							ctx,
							prepared,
							failure.ProviderRequestID,
							failure.Code,
							stableProviderFailure(failure),
						)
					}
					if err := s.finishRetryableAttempt(ctx, prepared, failure); err != nil {
						return nil, err
					}
					continue
				}
				return nil, s.releaseProviderFailure(ctx, prepared, failure)
			}
			if errors.Is(providerErr, ErrProviderNotCharged) {
				return nil, s.releaseUnchargedCall(ctx, prepared)
			}
			s.recordProviderCircuit(
				ctx,
				prepared.selected,
				false,
			)
			return nil, s.markProviderUnknown(ctx, prepared, providerErr)
		}
		s.recordProviderCircuit(ctx, prepared.selected, true)
		if !trustedProviderUsage(providerResponse) {
			return nil, s.markProviderUnknown(
				ctx, prepared, errors.New("provider usage is missing or untrusted"),
			)
		}

		result := providerResult{
			Content:           providerResponse.Content,
			InputTokens:       providerResponse.InputTokens,
			OutputTokens:      providerResponse.OutputTokens,
			ProviderRequestID: providerResponse.ProviderRequestID,
			FinishReason:      providerResponse.FinishReason,
		}
		if result.FinishReason == "" {
			result.FinishReason = "STOP"
		}
		if result.InputTokens < 0 || result.OutputTokens < 0 {
			return nil, s.markProviderUnknown(ctx, prepared, errors.New("provider returned negative usage"))
		}

		actualCostMicroUSD, err := actualCost(prepared.selected, result.InputTokens, result.OutputTokens)
		if err != nil {
			return nil, s.markProviderUnknown(ctx, prepared, err)
		}
		actualTokens, err := checkedAdd(result.InputTokens, result.OutputTokens)
		if err != nil {
			return nil, s.markProviderUnknown(ctx, prepared, err)
		}
		if containsUnsafeProviderOutput(
			prepared.role,
			prepared.dataClassification,
			result,
		) {
			return nil, s.settleSensitiveOutputFailure(
				ctx, prepared, result, actualCostMicroUSD, actualTokens,
			)
		}
		if actualCostMicroUSD > prepared.reservedCost || actualTokens > prepared.reservedTokens {
			return nil, s.markBudgetOverrun(ctx, prepared, result, actualCostMicroUSD)
		}
		if prepared.schema != nil {
			structuredOutput, err := validateStructuredOutput(prepared.schema, result.Content)
			if err != nil {
				if structuredOutputTruncated(
					prepared,
					result,
					err,
				) {
					return nil, s.settleRuleModelOutputTruncated(
						ctx, prepared, result,
						actualCostMicroUSD, actualTokens, err,
					)
				}
				return nil, s.settleSchemaFailure(
					ctx, prepared, result, actualCostMicroUSD, actualTokens,
					err,
				)
			}
			if structuredOutputTruncated(
				prepared,
				result,
				nil,
			) {
				return nil, s.settleRuleModelOutputTruncated(
					ctx, prepared, result,
					actualCostMicroUSD, actualTokens, nil,
				)
			}
			result.StructuredOutput = structuredOutput
			if containsUnsafeProviderOutput(
				prepared.role,
				prepared.dataClassification,
				result,
			) {
				return nil, s.settleSensitiveOutputFailure(
					ctx, prepared, result, actualCostMicroUSD, actualTokens,
				)
			}
		}

		response, err := s.settleCall(ctx, prepared, result, actualCostMicroUSD, actualTokens)
		if err != nil {
			return nil, err
		}
		s.insertProjection(ctx, prepared, result, actualCostMicroUSD)
		return response, nil
	}
	return nil, newStableError(codes.Internal, 500, "INTERNAL", "route 未配置可用模型")
}
