package llmgw

import (
	"context"
	"fmt"
	"slices"
	"strings"

	"github.com/jackc/pgx/v5"
	"google.golang.org/grpc/codes"

	llmgwdb "github.com/choucisan/ai-gaokao-counselor/internal/llmgw/dbgen"
)

// EvaluationPolicy 只为显式授权的 STAGING 评测 release、主体、会话与角色放行。
// 正常服务不配置该策略时，STAGING release 仍会在 provider 调用前拒绝。
type EvaluationPolicy struct {
	ReleaseID           string   `json:"release_id"`
	PrincipalID         string   `json:"principal_id"`
	SessionIDs          []string `json:"session_ids"`
	Roles               []string `json:"roles"`
	MaxProviderAttempts int64    `json:"max_provider_attempts"`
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

func (s *Service) enforceEvaluationAttemptLimit(
	ctx context.Context,
	tx pgx.Tx,
	request governedRequest,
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
	used, err := s.queries.WithTx(tx).CountEvaluationProviderAttempts(
		ctx,
		llmgwdb.CountEvaluationProviderAttemptsParams{
			PrincipalID: request.PrincipalID,
			ReleaseID:   request.ReleaseID,
		},
	)
	if err != nil {
		return newStableError(
			codes.Internal, 500, "INTERNAL", "读取评测调用账本失败",
		)
	}
	if used >= s.evaluation.MaxProviderAttempts {
		return newStableError(
			codes.ResourceExhausted,
			429,
			ReasonBudgetExceeded,
			"评测 provider attempts 已达授权上限",
		)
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
