package llmgw

import (
	"context"
	"strings"

	"github.com/jackc/pgx/v5"
	"google.golang.org/grpc/codes"

	llmgwdb "github.com/choucisan/ai-gaokao-counselor/internal/llmgw/dbgen"
)

// EvaluationPolicy 只为一个显式授权的 STAGING 报告解释评测会话放行。
// 正常服务不配置该策略时，STAGING release 仍会在 provider 调用前拒绝。
type EvaluationPolicy struct {
	ReleaseID           string
	PrincipalID         string
	SessionID           string
	Role                string
	MaxProviderAttempts int64
}

func WithEvaluationPolicy(policy EvaluationPolicy) Option {
	return func(service *Service) {
		policy.ReleaseID = strings.TrimSpace(policy.ReleaseID)
		policy.PrincipalID = strings.TrimSpace(policy.PrincipalID)
		policy.SessionID = strings.TrimSpace(policy.SessionID)
		policy.Role = strings.ToLower(strings.TrimSpace(policy.Role))
		if policy.ReleaseID == "" || policy.PrincipalID == "" ||
			policy.SessionID == "" || policy.Role == "" ||
			policy.MaxProviderAttempts < 1 {
			return
		}
		service.evaluation = policy
	}
}

func (p EvaluationPolicy) enabled() bool {
	return p.ReleaseID != "" && p.PrincipalID != "" &&
		p.SessionID != "" && p.Role != "" &&
		p.MaxProviderAttempts > 0
}

func (p EvaluationPolicy) allows(request governedRequest) bool {
	return p.enabled() &&
		request.ReleaseID == p.ReleaseID &&
		request.PrincipalID == p.PrincipalID &&
		request.SessionID == p.SessionID &&
		request.Role == p.Role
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
		s.evaluation.SessionID,
		s.evaluation.Role,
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
			Column2:     databaseUUID(request.SessionID),
			ReleaseID:   request.ReleaseID,
			Role:        request.Role,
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
