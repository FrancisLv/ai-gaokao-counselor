package llmgw

import (
	"context"
	"fmt"
	"slices"
	"strings"

	"github.com/jackc/pgx/v5"
	"google.golang.org/grpc/codes"
)

// EvaluationPolicy 为显式授权的评测主体、会话、角色和 release 执行
// attempt／费用／token 硬上限；STAGING release 仍必须显式放行。
type EvaluationPolicy struct {
	ReleaseID           string   `json:"release_id"`
	PrincipalID         string   `json:"principal_id"`
	SessionIDs          []string `json:"session_ids"`
	Roles               []string `json:"roles"`
	MaxProviderAttempts int64    `json:"max_provider_attempts"`
	MaxCostMicroCny     int64    `json:"max_cost_micro_cny"`
	MaxTokens           int64    `json:"max_tokens"`
}

// NormalizeEvaluationPolicy 去空白、去重并固定身份集合顺序。
func NormalizeEvaluationPolicy(
	policy EvaluationPolicy,
) (EvaluationPolicy, error) {
	policy.ReleaseID = strings.TrimSpace(policy.ReleaseID)
	policy.PrincipalID = strings.TrimSpace(policy.PrincipalID)
	if policy.ReleaseID == "" {
		return EvaluationPolicy{}, fmt.Errorf("evaluation release_id is required")
	}
	if policy.PrincipalID == "" {
		return EvaluationPolicy{}, fmt.Errorf("evaluation principal_id is required")
	}
	policy.SessionIDs = normalizedPolicyValues(
		policy.SessionIDs,
		false,
	)
	if len(policy.SessionIDs) == 0 {
		return EvaluationPolicy{}, fmt.Errorf("evaluation session_ids are required")
	}
	policy.Roles = normalizedPolicyValues(policy.Roles, true)
	if len(policy.Roles) == 0 {
		return EvaluationPolicy{}, fmt.Errorf("evaluation roles are required")
	}
	if policy.MaxProviderAttempts < 1 {
		return EvaluationPolicy{}, fmt.Errorf(
			"evaluation max_provider_attempts must be positive",
		)
	}
	if policy.MaxCostMicroCny < 0 {
		return EvaluationPolicy{}, fmt.Errorf(
			"evaluation max_cost_micro_cny must not be negative",
		)
	}
	if policy.MaxTokens < 0 {
		return EvaluationPolicy{}, fmt.Errorf(
			"evaluation max_tokens must not be negative",
		)
	}
	return policy, nil
}

func WithEvaluationPolicy(policy EvaluationPolicy) Option {
	return func(service *Service) {
		normalized, err := NormalizeEvaluationPolicy(policy)
		if err != nil {
			return
		}
		service.evaluation = normalized
	}
}

func (p EvaluationPolicy) enabled() bool {
	return strings.TrimSpace(p.ReleaseID) != "" &&
		strings.TrimSpace(p.PrincipalID) != "" &&
		len(p.SessionIDs) > 0 &&
		len(p.Roles) > 0 &&
		p.MaxProviderAttempts > 0
}

func (p EvaluationPolicy) allows(request governedRequest) bool {
	return p.enabled() &&
		request.ReleaseID == p.ReleaseID &&
		request.PrincipalID == p.PrincipalID &&
		slices.Contains(p.SessionIDs, request.SessionID) &&
		slices.Contains(p.Roles, request.Role)
}

func (s *Service) enforceEvaluationBudgetLimits(
	ctx context.Context,
	tx pgx.Tx,
	request governedRequest,
	reservedCostMicroCny int64,
	reservedTokens int64,
) error {
	if !s.evaluation.allows(request) {
		return nil
	}
	lockKey := strings.Join([]string{
		"llmgw-evaluation-attempts",
		s.evaluation.ReleaseID,
		s.evaluation.PrincipalID,
	}, "|")
	if _, err := tx.Exec(
		ctx,
		"SELECT pg_advisory_xact_lock(hashtextextended($1, 0))",
		lockKey,
	); err != nil {
		return newStableError(
			codes.Internal, 500, "INTERNAL", "评测调用上限锁失败",
		)
	}
	var (
		usedAttempts int64
		usedCost     int64
		usedTokens   int64
	)
	if err := tx.QueryRow(
		ctx,
		`
		SELECT
		    COUNT(attempt.attempt_id)::bigint,
		    COALESCE(
		        SUM(
		            CASE attempt.status
		                WHEN 'PENDING_RECONCILIATION'
		                    THEN attempt.reserved_cost_micro_cny
		                WHEN 'FAILED_NO_CHARGE'
		                    THEN 0
		                ELSE COALESCE(
		                    attempt.cost_micro_cny,
		                    attempt.reserved_cost_micro_cny
		                )
		            END
		        ),
		        0
		    )::bigint,
		    COALESCE(
		        SUM(
		            CASE attempt.status
		                WHEN 'PENDING_RECONCILIATION'
		                    THEN attempt.reserved_tokens
		                WHEN 'FAILED_NO_CHARGE'
		                    THEN 0
		                ELSE COALESCE(
		                    attempt.input_tokens + attempt.output_tokens,
		                    attempt.reserved_tokens
		                )
		            END
		        ),
		        0
		    )::bigint
		FROM llm_provider_attempt attempt
		JOIN llm_logical_call logical
		  ON logical.logical_call_pk = attempt.logical_call_pk
		WHERE logical.principal_id = $1
		  AND logical.release_id = $2
		  AND logical.session_id::text = ANY($3::text[])
		`,
		request.PrincipalID,
		request.ReleaseID,
		s.evaluation.SessionIDs,
	).Scan(&usedAttempts, &usedCost, &usedTokens); err != nil {
		return newStableError(
			codes.Internal, 500, "INTERNAL", "读取评测调用账本失败",
		)
	}
	if usedAttempts >= s.evaluation.MaxProviderAttempts {
		return newStableError(
			codes.ResourceExhausted,
			429,
			ReasonBudgetExceeded,
			"评测 provider attempts 已达授权上限",
		)
	}
	if s.evaluation.MaxCostMicroCny > 0 {
		if usedCost > s.evaluation.MaxCostMicroCny ||
			reservedCostMicroCny >
				s.evaluation.MaxCostMicroCny-usedCost {
			return newStableError(
				codes.ResourceExhausted,
				429,
				ReasonBudgetExceeded,
				"评测费用预留将超过授权上限",
			)
		}
	}
	if s.evaluation.MaxTokens > 0 {
		if usedTokens > s.evaluation.MaxTokens ||
			reservedTokens > s.evaluation.MaxTokens-usedTokens {
			return newStableError(
				codes.ResourceExhausted,
				429,
				ReasonBudgetExceeded,
				"评测 token 预留将超过授权上限",
			)
		}
	}
	return nil
}

func normalizedPolicyValues(values []string, lower bool) []string {
	normalized := make([]string, 0, len(values))
	seen := make(map[string]struct{}, len(values))
	for _, raw := range values {
		value := strings.TrimSpace(raw)
		if lower {
			value = strings.ToLower(value)
		}
		if value == "" {
			continue
		}
		if _, exists := seen[value]; exists {
			continue
		}
		seen[value] = struct{}{}
		normalized = append(normalized, value)
	}
	slices.Sort(normalized)
	return normalized
}
