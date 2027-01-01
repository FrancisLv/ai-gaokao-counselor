package llmgw

import (
	"context"
	"errors"
	"strings"
	"time"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5"
	"google.golang.org/grpc/codes"
	"google.golang.org/protobuf/types/known/timestamppb"

	llmgwv1 "github.com/choucisan/ai-gaokao-counselor/api/llmgw/v1"
	"github.com/choucisan/ai-gaokao-counselor/internal/pkg/ratelimit"
)

func (s *Service) ListPrincipalBudgetGrants(
	ctx context.Context,
	req *llmgwv1.ListPrincipalBudgetGrantsRequest,
) (*llmgwv1.ListPrincipalBudgetGrantsReply, error) {
	principalID := strings.TrimSpace(req.GetPrincipalId())
	if principalID == "" {
		return nil, invalidBudgetRequest("缺少用户账号")
	}
	actor, err := employeeBudgetActor(ctx)
	if err != nil {
		return nil, err
	}
	if err := requireBudgetMetadata(ctx, principalID, actor); err != nil {
		return nil, err
	}
	limit := normalizedAuditLimit(req.GetLimit())
	rows, err := s.pool.Query(ctx, `
		SELECT grant_id::text, principal_id, amount_micro_cny, source,
		       idempotency_key, expires_at, actor_employee_id::text,
		       reason, created_at
		FROM llm_principal_budget_grant
		WHERE principal_id = $1
		ORDER BY created_at DESC, grant_id DESC
		LIMIT $2
	`, principalID, limit)
	if err != nil {
		return nil, newStableError(
			codes.Internal, 500, "INTERNAL", "读取用户额度流水失败",
		)
	}
	defer rows.Close()
	reply := &llmgwv1.ListPrincipalBudgetGrantsReply{}
	for rows.Next() {
		var (
			grantID, source, idempotencyKey string
			amount                          int64
			expiresAt                       *time.Time
			actorID, reason                 *string
			createdAt                       time.Time
		)
		if err := rows.Scan(
			&grantID,
			&principalID,
			&amount,
			&source,
			&idempotencyKey,
			&expiresAt,
			&actorID,
			&reason,
			&createdAt,
		); err != nil {
			return nil, newStableError(
				codes.Internal, 500, "INTERNAL", "解析用户额度流水失败",
			)
		}
		record := &llmgwv1.PrincipalBudgetGrantRecord{
			GrantId:        grantID,
			PrincipalId:    principalID,
			AmountMicroCny: amount,
			Source:         source,
			IdempotencyKey: idempotencyKey,
			CreatedAt:      timestamppb.New(createdAt),
		}
		if expiresAt != nil {
			record.ExpiresAt = timestamppb.New(*expiresAt)
		}
		if actorID != nil {
			record.ActorEmployeeId = *actorID
		}
		if reason != nil {
			record.Reason = *reason
		}
		reply.Grants = append(reply.Grants, record)
	}
	if rows.Err() != nil {
		return nil, newStableError(
			codes.Internal, 500, "INTERNAL", "读取用户额度流水失败",
		)
	}
	return reply, nil
}

func (s *Service) UpdatePlatformBudgetLimit(
	ctx context.Context,
	req *llmgwv1.UpdatePlatformBudgetLimitRequest,
) (*llmgwv1.PlatformBudgetReply, error) {
	actor := strings.TrimSpace(req.GetActorEmployeeId())
	reason := strings.TrimSpace(req.GetReason())
	idempotencyKey := strings.TrimSpace(req.GetIdempotencyKey())
	if actor == "" || reason == "" || idempotencyKey == "" ||
		req.GetLimitMicroCny() <= 0 {
		return nil, invalidBudgetRequest("全站预算上限参数不完整")
	}
	if _, err := uuid.Parse(actor); err != nil {
		return nil, invalidBudgetRequest("全站预算操作人无效")
	}
	if err := requireBudgetMetadata(ctx, actor, actor); err != nil {
		return nil, err
	}
	if s.budget.UnlimitedLocal {
		return nil, newStableError(
			codes.FailedPrecondition, 412, "PLATFORM_BUDGET_UNLIMITED",
			"当前本地环境未启用全站日预算上限",
		)
	}
	tx, err := s.pool.BeginTx(ctx, pgx.TxOptions{})
	if err != nil {
		return nil, newStableError(
			codes.Internal, 500, "INTERNAL", "启动全站预算上限事务失败",
		)
	}
	defer tx.Rollback(ctx)
	if _, err := tx.Exec(ctx,
		"SELECT pg_advisory_xact_lock(hashtextextended('llm:platform-budget-limit', 0))",
	); err != nil {
		return nil, newStableError(
			codes.Internal, 500, "INTERNAL", "锁定全站预算上限失败",
		)
	}
	var (
		existingPrevious int64
		existingNew      int64
		existingActor    string
		existingReason   string
	)
	err = tx.QueryRow(ctx, `
		SELECT previous_limit_micro_cny, new_limit_micro_cny,
		       actor_employee_id::text, reason
		FROM llm_platform_budget_limit_audit
		WHERE idempotency_key = $1
	`, idempotencyKey).Scan(
		&existingPrevious,
		&existingNew,
		&existingActor,
		&existingReason,
	)
	replayed := err == nil
	if err != nil && !errors.Is(err, pgx.ErrNoRows) {
		return nil, newStableError(
			codes.Internal, 500, "INTERNAL", "读取全站预算上限幂等记录失败",
		)
	}
	if replayed {
		if existingNew != req.GetLimitMicroCny() ||
			existingActor != actor ||
			existingReason != reason {
			return nil, newStableError(
				codes.Aborted, 409, ReasonIdempotencyConflict,
				"相同全站预算幂等键对应不同内容",
			)
		}
	} else {
		previousLimit := s.budget.GlobalDailyLimitMicroCNY
		var storedLimit int64
		err := tx.QueryRow(ctx, `
			SELECT limit_micro_cny
			FROM llm_platform_budget_setting
			WHERE setting_id = 1
		`).Scan(&storedLimit)
		if err != nil && !errors.Is(err, pgx.ErrNoRows) {
			return nil, newStableError(
				codes.Internal, 500, "INTERNAL", "读取全站预算上限失败",
			)
		}
		if err == nil {
			previousLimit = storedLimit
		}
		if _, err := tx.Exec(ctx, `
			INSERT INTO llm_platform_budget_setting (
				setting_id, limit_micro_cny,
				updated_by_employee_id, update_reason, updated_at
			) VALUES (1, $1, $2::uuid, $3, $4)
			ON CONFLICT (setting_id) DO UPDATE
			SET limit_micro_cny = EXCLUDED.limit_micro_cny,
			    updated_by_employee_id = EXCLUDED.updated_by_employee_id,
			    update_reason = EXCLUDED.update_reason,
			    updated_at = EXCLUDED.updated_at
		`, req.GetLimitMicroCny(), actor, reason, s.now()); err != nil {
			return nil, newStableError(
				codes.Internal, 500, "INTERNAL", "保存全站预算上限失败",
			)
		}
		now := s.now()
		start, _ := platformBudgetPeriod(now, s.budgetLocation())
		if _, err := tx.Exec(ctx, `
			UPDATE llm_platform_budget_period
			SET limit_micro_cny = $2,
			    updated_at = $3
			WHERE period_start = $1
		`, start, req.GetLimitMicroCny(), now); err != nil {
			return nil, newStableError(
				codes.Internal, 500, "INTERNAL", "更新当前全站预算周期失败",
			)
		}
		if _, err := tx.Exec(ctx, `
			INSERT INTO llm_platform_budget_limit_audit (
				idempotency_key, period_start,
				previous_limit_micro_cny, new_limit_micro_cny,
				actor_employee_id, reason, created_at
			) VALUES ($1, $2, $3, $4, $5::uuid, $6, $7)
		`, idempotencyKey, start, previousLimit,
			req.GetLimitMicroCny(), actor, reason, now); err != nil {
			return nil, newStableError(
				codes.Internal, 500, "INTERNAL", "写入全站预算上限审计失败",
			)
		}
	}
	if err := tx.Commit(ctx); err != nil {
		return nil, newStableError(
			codes.Internal, 500, "INTERNAL", "提交全站预算上限失败",
		)
	}
	reply, err := s.GetPlatformBudget(
		ctx,
		&llmgwv1.GetPlatformBudgetRequest{},
	)
	if err != nil {
		return nil, err
	}
	reply.Replayed = replayed
	return reply, nil
}

func (s *Service) ListPlatformBudgetLimitAudits(
	ctx context.Context,
	req *llmgwv1.ListPlatformBudgetLimitAuditsRequest,
) (*llmgwv1.ListPlatformBudgetLimitAuditsReply, error) {
	if _, err := employeeBudgetActor(ctx); err != nil {
		return nil, err
	}
	rows, err := s.pool.Query(ctx, `
		SELECT audit_id::text, idempotency_key, period_start,
		       previous_limit_micro_cny, new_limit_micro_cny,
		       actor_employee_id::text, reason, created_at
		FROM llm_platform_budget_limit_audit
		ORDER BY created_at DESC, audit_id DESC
		LIMIT $1
	`, normalizedAuditLimit(req.GetLimit()))
	if err != nil {
		return nil, newStableError(
			codes.Internal, 500, "INTERNAL", "读取全站预算上限审计失败",
		)
	}
	defer rows.Close()
	reply := &llmgwv1.ListPlatformBudgetLimitAuditsReply{}
	for rows.Next() {
		var (
			auditID, idempotencyKey, actorID, reason string
			periodStart, createdAt                   time.Time
			previousLimit, newLimit                  int64
		)
		if err := rows.Scan(
			&auditID,
			&idempotencyKey,
			&periodStart,
			&previousLimit,
			&newLimit,
			&actorID,
			&reason,
			&createdAt,
		); err != nil {
			return nil, newStableError(
				codes.Internal, 500, "INTERNAL", "解析全站预算上限审计失败",
			)
		}
		reply.Audits = append(reply.Audits, &llmgwv1.PlatformBudgetLimitAuditRecord{
			AuditId:               auditID,
			IdempotencyKey:        idempotencyKey,
			PeriodStart:           timestamppb.New(periodStart),
			PreviousLimitMicroCny: previousLimit,
			NewLimitMicroCny:      newLimit,
			ActorEmployeeId:       actorID,
			Reason:                reason,
			CreatedAt:             timestamppb.New(createdAt),
		})
	}
	if rows.Err() != nil {
		return nil, newStableError(
			codes.Internal, 500, "INTERNAL", "读取全站预算上限审计失败",
		)
	}
	return reply, nil
}

func (s *Service) ListRuntimeControlAudits(
	ctx context.Context,
	req *llmgwv1.ListRuntimeControlAuditsRequest,
) (*llmgwv1.ListRuntimeControlAuditsReply, error) {
	if _, err := employeeBudgetActor(ctx); err != nil {
		return nil, err
	}
	rows, err := s.pool.Query(ctx, `
		SELECT audit_id::text, idempotency_key, stop_new_model_calls,
		       actor_employee_id::text, reason, created_at
		FROM llm_runtime_control_audit
		ORDER BY created_at DESC, audit_id DESC
		LIMIT $1
	`, normalizedAuditLimit(req.GetLimit()))
	if err != nil {
		return nil, newStableError(
			codes.Internal, 500, "INTERNAL", "读取紧急停止审计失败",
		)
	}
	defer rows.Close()
	reply := &llmgwv1.ListRuntimeControlAuditsReply{}
	for rows.Next() {
		var (
			auditID, idempotencyKey, actorID, reason string
			stop                                     bool
			createdAt                                time.Time
		)
		if err := rows.Scan(
			&auditID,
			&idempotencyKey,
			&stop,
			&actorID,
			&reason,
			&createdAt,
		); err != nil {
			return nil, newStableError(
				codes.Internal, 500, "INTERNAL", "解析紧急停止审计失败",
			)
		}
		reply.Audits = append(reply.Audits, &llmgwv1.RuntimeControlAuditRecord{
			AuditId:           auditID,
			IdempotencyKey:    idempotencyKey,
			StopNewModelCalls: stop,
			ActorEmployeeId:   actorID,
			Reason:            reason,
			CreatedAt:         timestamppb.New(createdAt),
		})
	}
	if rows.Err() != nil {
		return nil, newStableError(
			codes.Internal, 500, "INTERNAL", "读取紧急停止审计失败",
		)
	}
	return reply, nil
}

func (s *Service) GetProviderCircuitStatus(
	ctx context.Context,
	_ *llmgwv1.GetProviderCircuitStatusRequest,
) (*llmgwv1.GetProviderCircuitStatusReply, error) {
	if _, err := employeeBudgetActor(ctx); err != nil {
		return nil, err
	}
	rows, err := s.pool.Query(ctx, `
		SELECT DISTINCT allowlist.provider, allowlist.model_id
		FROM llm_model_allowlist allowlist
		JOIN release release
		  ON release.release_id = allowlist.release_id
		WHERE allowlist.enabled = TRUE
		  AND release.status = 'PUBLISHED'
		ORDER BY allowlist.provider, allowlist.model_id
	`)
	if err != nil {
		return nil, newStableError(
			codes.Internal, 500, "INTERNAL", "读取模型熔断目标失败",
		)
	}
	defer rows.Close()
	reply := &llmgwv1.GetProviderCircuitStatusReply{}
	reader, hasReader := s.circuit.(ratelimit.CircuitStatusReader)
	for rows.Next() {
		var provider, modelID string
		if err := rows.Scan(&provider, &modelID); err != nil {
			return nil, newStableError(
				codes.Internal, 500, "INTERNAL", "解析模型熔断目标失败",
			)
		}
		status := &llmgwv1.ProviderCircuitStatus{
			Provider: provider,
			ModelId:  modelID,
			State:    "DISABLED",
		}
		if hasReader {
			snapshot, err := reader.Snapshot(ctx, provider, modelID)
			if err != nil {
				status.State = "UNAVAILABLE"
			} else {
				status.State = snapshot.State
				status.FailureCount = snapshot.FailureCount
				if !snapshot.OpenUntil.IsZero() {
					status.OpenUntil = timestamppb.New(snapshot.OpenUntil)
				}
				if !snapshot.LastRecoveredAt.IsZero() {
					status.LastRecoveredAt = timestamppb.New(
						snapshot.LastRecoveredAt,
					)
				}
			}
		}
		reply.Circuits = append(reply.Circuits, status)
	}
	if rows.Err() != nil {
		return nil, newStableError(
			codes.Internal, 500, "INTERNAL", "读取模型熔断目标失败",
		)
	}
	return reply, nil
}

func normalizedAuditLimit(limit int32) int32 {
	if limit <= 0 || limit > 100 {
		return 50
	}
	return limit
}
