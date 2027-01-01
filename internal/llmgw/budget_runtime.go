package llmgw

import (
	"context"
	"errors"
	"strings"
	"time"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/metadata"
	"google.golang.org/protobuf/types/known/timestamppb"

	llmgwv1 "github.com/choucisan/ai-gaokao-counselor/api/llmgw/v1"
)

func (s *Service) EnsurePrincipalBudget(
	ctx context.Context,
	req *llmgwv1.EnsurePrincipalBudgetRequest,
) (*llmgwv1.PrincipalBudgetReply, error) {
	principalID := strings.TrimSpace(req.GetPrincipalId())
	if principalID == "" {
		return nil, invalidBudgetRequest("缺少用户账号")
	}
	if err := requireBudgetMetadata(ctx, principalID, ""); err != nil {
		return nil, err
	}
	tx, err := s.pool.BeginTx(ctx, pgx.TxOptions{})
	if err != nil {
		return nil, newStableError(codes.Internal, 500, "INTERNAL", "启动账号额度事务失败")
	}
	defer tx.Rollback(ctx)
	if _, err := tx.Exec(ctx, `
		INSERT INTO llm_principal_budget_account (principal_id)
		VALUES ($1)
		ON CONFLICT (principal_id) DO NOTHING
	`, principalID); err != nil {
		return nil, newStableError(codes.Internal, 500, "INTERNAL", "初始化账号额度失败")
	}
	if s.budget.DefaultFreeAccountMicroUSD > 0 {
		if _, err := tx.Exec(ctx, `
			INSERT INTO llm_principal_budget_grant (
				principal_id, amount_micro_usd, source, idempotency_key
			) VALUES ($1, $2, 'INITIAL_FREE', $3)
			ON CONFLICT (principal_id, idempotency_key) DO NOTHING
		`, principalID, s.budget.DefaultFreeAccountMicroUSD,
			"initial-free:"+principalID); err != nil {
			return nil, newStableError(codes.Internal, 500, "INTERNAL", "初始化免费额度失败")
		}
	}
	if err := tx.Commit(ctx); err != nil {
		return nil, newStableError(codes.Internal, 500, "INTERNAL", "提交账号额度初始化失败")
	}
	reply, err := s.loadPrincipalBudget(ctx, principalID)
	if err != nil {
		return nil, err
	}
	return reply, nil
}

func (s *Service) GetPrincipalBudget(
	ctx context.Context,
	req *llmgwv1.GetPrincipalBudgetRequest,
) (*llmgwv1.PrincipalBudgetReply, error) {
	principalID := strings.TrimSpace(req.GetPrincipalId())
	if principalID == "" {
		return nil, invalidBudgetRequest("缺少用户账号")
	}
	if err := requireBudgetMetadata(ctx, principalID, ""); err != nil {
		return nil, err
	}
	return s.loadPrincipalBudget(ctx, principalID)
}

func (s *Service) GrantPrincipalBudget(
	ctx context.Context,
	req *llmgwv1.GrantPrincipalBudgetRequest,
) (*llmgwv1.PrincipalBudgetReply, error) {
	principalID := strings.TrimSpace(req.GetPrincipalId())
	idempotencyKey := strings.TrimSpace(req.GetIdempotencyKey())
	reason := strings.TrimSpace(req.GetReason())
	actor := strings.TrimSpace(req.GetActorEmployeeId())
	if principalID == "" || idempotencyKey == "" || reason == "" ||
		req.GetAmountMicroUsd() <= 0 {
		return nil, invalidBudgetRequest("增额参数不完整")
	}
	if _, err := uuid.Parse(actor); err != nil {
		return nil, invalidBudgetRequest("增额操作人无效")
	}
	if err := requireBudgetMetadata(ctx, principalID, actor); err != nil {
		return nil, err
	}
	var expiresAt *time.Time
	if req.GetExpiresAt() != nil {
		parsed := req.GetExpiresAt().AsTime().UTC()
		expiresAt = &parsed
	}

	tx, err := s.pool.BeginTx(ctx, pgx.TxOptions{})
	if err != nil {
		return nil, newStableError(codes.Internal, 500, "INTERNAL", "启动增额事务失败")
	}
	defer tx.Rollback(ctx)
	var lockedPrincipal string
	if err := tx.QueryRow(ctx, `
		SELECT principal_id
		FROM llm_principal_budget_account
		WHERE principal_id = $1
		FOR UPDATE
	`, principalID).Scan(&lockedPrincipal); errors.Is(err, pgx.ErrNoRows) {
		return nil, newStableError(
			codes.NotFound, 404, ReasonAccountQuotaNotFound, "账号额度尚未初始化",
		)
	} else if err != nil {
		return nil, newStableError(codes.Internal, 500, "INTERNAL", "读取账号额度失败")
	}

	inserted, err := tx.Exec(ctx, `
		INSERT INTO llm_principal_budget_grant (
			principal_id, amount_micro_usd, source, idempotency_key,
			expires_at, actor_employee_id, reason
		) VALUES ($1, $2, 'ADMIN_GRANT', $3, $4, $5::uuid, $6)
		ON CONFLICT (principal_id, idempotency_key) DO NOTHING
	`, principalID, req.GetAmountMicroUsd(), idempotencyKey,
		expiresAt, actor, reason)
	if err != nil {
		return nil, newStableError(codes.Internal, 500, "INTERNAL", "写入管理员增额失败")
	}
	replayed := inserted.RowsAffected() == 0
	var (
		existingAmount int64
		existingSource string
		existingReason *string
		existingActor  *string
		existingExpiry *time.Time
	)
	if err := tx.QueryRow(ctx, `
		SELECT amount_micro_usd, source, reason,
		       actor_employee_id::text, expires_at
		FROM llm_principal_budget_grant
		WHERE principal_id = $1 AND idempotency_key = $2
	`, principalID, idempotencyKey).Scan(
		&existingAmount, &existingSource, &existingReason,
		&existingActor, &existingExpiry,
	); err != nil {
		return nil, newStableError(codes.Internal, 500, "INTERNAL", "读取增额幂等记录失败")
	}
	sameExpiry := (expiresAt == nil && existingExpiry == nil) ||
		(expiresAt != nil && existingExpiry != nil && expiresAt.Equal(*existingExpiry))
	if existingAmount != req.GetAmountMicroUsd() ||
		existingSource != "ADMIN_GRANT" ||
		valueOrEmpty(existingReason) != reason ||
		valueOrEmpty(existingActor) != actor ||
		!sameExpiry {
		return nil, newStableError(
			codes.Aborted, 409, ReasonIdempotencyConflict,
			"相同增额幂等键对应不同内容",
		)
	}
	if err := tx.Commit(ctx); err != nil {
		return nil, newStableError(codes.Internal, 500, "INTERNAL", "提交管理员增额失败")
	}
	reply, err := s.loadPrincipalBudget(ctx, principalID)
	if err != nil {
		return nil, err
	}
	reply.Replayed = replayed
	return reply, nil
}

func (s *Service) GetPlatformBudget(
	ctx context.Context,
	_ *llmgwv1.GetPlatformBudgetRequest,
) (*llmgwv1.PlatformBudgetReply, error) {
	if _, err := employeeBudgetActor(ctx); err != nil {
		return nil, err
	}
	now := s.now()
	location := s.budgetLocation()
	start, end := platformBudgetPeriod(now, location)
	reply := &llmgwv1.PlatformBudgetReply{
		CurrencyUnit: "USD_MICRO",
		Timezone:     s.budget.BillingTimezone,
		PeriodStart:  timestamppb.New(start),
		PeriodEnd:    timestamppb.New(end),
		Status:       "ACTIVE",
		UnlimitedLocal: s.budget.UnlimitedLocal ||
			s.budget.GlobalDailyLimitMicroUSD <= 0,
	}
	if reply.UnlimitedLocal {
		return reply, nil
	}
	reply.LimitMicroUsd = s.effectivePlatformLimit(ctx)
	var (
		limit, reserved, settled int64
		status                   string
	)
	err := s.pool.QueryRow(ctx, `
		SELECT limit_micro_usd, reserved_micro_usd, settled_micro_usd, status
		FROM llm_platform_budget_period
		WHERE period_start = $1
	`, start).Scan(&limit, &reserved, &settled, &status)
	if err != nil && !errors.Is(err, pgx.ErrNoRows) {
		return nil, newStableError(codes.Internal, 500, "INTERNAL", "读取全站预算失败")
	}
	if err == nil {
		reply.LimitMicroUsd = limit
		reply.ReservedMicroUsd = reserved
		reply.SettledMicroUsd = settled
		reply.Status = status
		if status == "ACTIVE" && reserved+settled >= limit {
			reply.Status = "HARD_LIMIT_REACHED"
		}
	}
	var stopNewModelCalls bool
	if err := s.pool.QueryRow(ctx, `
		SELECT stop_new_model_calls
		FROM llm_runtime_control
		WHERE control_id = 1
	`).Scan(&stopNewModelCalls); err != nil &&
		!errors.Is(err, pgx.ErrNoRows) {
		return nil, newStableError(
			codes.Internal, 500, "INTERNAL", "读取运行时控制状态失败",
		)
	}
	reply.StopNewModelCalls = stopNewModelCalls
	used := reply.ReservedMicroUsd + reply.SettledMicroUsd
	if used < reply.LimitMicroUsd {
		reply.RemainingMicroUsd = reply.LimitMicroUsd - used
	}
	return reply, nil
}

func (s *Service) GetRuntimeControl(
	ctx context.Context,
	_ *llmgwv1.GetRuntimeControlRequest,
) (*llmgwv1.RuntimeControlReply, error) {
	if _, err := employeeBudgetActor(ctx); err != nil {
		return nil, err
	}
	reply := &llmgwv1.RuntimeControlReply{}
	var actor *string
	var reason *string
	var updatedAt time.Time
	err := s.pool.QueryRow(ctx, `
		SELECT stop_new_model_calls, updated_by_employee_id::text,
		       update_reason, updated_at
		FROM llm_runtime_control
		WHERE control_id = 1
	`).Scan(
		&reply.StopNewModelCalls,
		&actor,
		&reason,
		&updatedAt,
	)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, newStableError(
			codes.FailedPrecondition, 412, "RUNTIME_CONTROL_UNAVAILABLE",
			"运行时控制未初始化",
		)
	}
	if err != nil {
		return nil, newStableError(codes.Internal, 500, "INTERNAL", "读取运行时控制失败")
	}
	if actor != nil {
		reply.UpdatedByEmployeeId = *actor
	}
	if reason != nil {
		reply.Reason = *reason
	}
	reply.UpdatedAt = timestamppb.New(updatedAt)
	return reply, nil
}

func (s *Service) SetRuntimeControl(
	ctx context.Context,
	req *llmgwv1.SetRuntimeControlRequest,
) (*llmgwv1.RuntimeControlReply, error) {
	actor := strings.TrimSpace(req.GetActorEmployeeId())
	reason := strings.TrimSpace(req.GetReason())
	idempotencyKey := strings.TrimSpace(req.GetIdempotencyKey())
	if actor == "" || reason == "" || idempotencyKey == "" {
		return nil, invalidBudgetRequest("运行时控制参数不完整")
	}
	if _, err := uuid.Parse(actor); err != nil {
		return nil, invalidBudgetRequest("运行时控制操作人无效")
	}
	if err := requireBudgetMetadata(ctx, actor, actor); err != nil {
		return nil, err
	}
	tx, err := s.pool.BeginTx(ctx, pgx.TxOptions{})
	if err != nil {
		return nil, newStableError(codes.Internal, 500, "INTERNAL", "启动运行时控制事务失败")
	}
	defer tx.Rollback(ctx)
	var (
		existingStop   bool
		existingActor  string
		existingReason string
	)
	err = tx.QueryRow(ctx, `
		SELECT stop_new_model_calls, actor_employee_id::text, reason
		FROM llm_runtime_control_audit
		WHERE idempotency_key = $1
	`, idempotencyKey).Scan(
		&existingStop,
		&existingActor,
		&existingReason,
	)
	replayed := err == nil
	if err != nil && !errors.Is(err, pgx.ErrNoRows) {
		return nil, newStableError(codes.Internal, 500, "INTERNAL", "读取运行时控制幂等记录失败")
	}
	if replayed {
		if existingStop != req.GetStopNewModelCalls() ||
			existingActor != actor ||
			existingReason != reason {
			return nil, newStableError(
				codes.Aborted, 409, ReasonIdempotencyConflict,
				"相同运行时控制幂等键对应不同内容",
			)
		}
	} else {
		updatedAt := s.now()
		if _, err := tx.Exec(ctx, `
			UPDATE llm_runtime_control
			SET stop_new_model_calls = $1,
			    updated_by_employee_id = $2::uuid,
			    update_reason = $3,
			    updated_at = $4
			WHERE control_id = 1
		`, req.GetStopNewModelCalls(), actor, reason, updatedAt); err != nil {
			return nil, newStableError(codes.Internal, 500, "INTERNAL", "更新运行时控制失败")
		}
		if _, err := tx.Exec(ctx, `
			INSERT INTO llm_runtime_control_audit (
				idempotency_key, stop_new_model_calls,
				actor_employee_id, reason, created_at
			) VALUES ($1, $2, $3::uuid, $4, $5)
		`, idempotencyKey, req.GetStopNewModelCalls(), actor, reason,
			updatedAt); err != nil {
			return nil, newStableError(codes.Internal, 500, "INTERNAL", "写入运行时控制审计失败")
		}
	}
	if err := tx.Commit(ctx); err != nil {
		return nil, newStableError(codes.Internal, 500, "INTERNAL", "提交运行时控制失败")
	}
	reply, err := s.GetRuntimeControl(ctx, &llmgwv1.GetRuntimeControlRequest{})
	if err != nil {
		return nil, err
	}
	reply.Replayed = replayed
	return reply, nil
}

func (s *Service) loadPrincipalBudget(
	ctx context.Context,
	principalID string,
) (*llmgwv1.PrincipalBudgetReply, error) {
	var reserved, settled int64
	var status string
	var overrunReason *string
	err := s.pool.QueryRow(ctx, `
		SELECT reserved_micro_usd, settled_micro_usd, status, overrun_reason
		FROM llm_principal_budget_account
		WHERE principal_id = $1
	`, principalID).Scan(&reserved, &settled, &status, &overrunReason)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, newStableError(
			codes.NotFound, 404, ReasonAccountQuotaNotFound, "账号额度尚未初始化",
		)
	}
	if err != nil {
		return nil, newStableError(codes.Internal, 500, "INTERNAL", "读取账号额度失败")
	}
	var eligible int64
	if err := s.pool.QueryRow(ctx, `
		SELECT COALESCE(SUM(amount_micro_usd), 0)
		FROM llm_principal_budget_grant
		WHERE principal_id = $1
		  AND (expires_at IS NULL OR expires_at > $2)
	`, principalID, s.now()).Scan(&eligible); err != nil {
		return nil, newStableError(codes.Internal, 500, "INTERNAL", "汇总账号授予额度失败")
	}
	var pendingReconciliation int64
	if err := s.pool.QueryRow(ctx, `
		SELECT COALESCE(SUM(logical.reserved_cost_micro_usd), 0)
		FROM llm_logical_call logical
		WHERE logical.principal_id = $1
		  AND logical.account_budget_applied = TRUE
		  AND EXISTS (
		      SELECT 1
		      FROM llm_provider_attempt attempt
		      WHERE attempt.logical_call_pk = logical.logical_call_pk
		        AND attempt.status = 'PENDING_RECONCILIATION'
		  )
	`, principalID).Scan(&pendingReconciliation); err != nil {
		return nil, newStableError(
			codes.Internal, 500, "INTERNAL", "汇总账号待对账额度失败",
		)
	}
	available := eligible - reserved - settled
	if available < 0 {
		available = 0
	}
	reply := &llmgwv1.PrincipalBudgetReply{
		PrincipalId:                   principalID,
		CurrencyUnit:                  "USD_MICRO",
		EligibleGrantedMicroUsd:       eligible,
		ReservedMicroUsd:              reserved,
		SettledMicroUsd:               settled,
		AvailableMicroUsd:             available,
		Status:                        status,
		PendingReconciliationMicroUsd: pendingReconciliation,
	}
	if overrunReason != nil {
		reply.OverrunReason = *overrunReason
	}
	return reply, nil
}

func (s *Service) effectivePlatformLimit(ctx context.Context) int64 {
	var limit int64
	err := s.pool.QueryRow(ctx, `
		SELECT limit_micro_usd
		FROM llm_platform_budget_setting
		WHERE setting_id = 1
	`).Scan(&limit)
	if err == nil && limit > 0 {
		return limit
	}
	return s.budget.GlobalDailyLimitMicroUSD
}

func (s *Service) reservePrincipalBudgetTx(
	ctx context.Context,
	tx pgx.Tx,
	principalID string,
	amount int64,
) (bool, error) {
	var (
		reserved int64
		settled  int64
		status   string
	)
	err := tx.QueryRow(ctx, `
		SELECT reserved_micro_usd, settled_micro_usd, status
		FROM llm_principal_budget_account
		WHERE principal_id = $1
		FOR UPDATE
	`, principalID).Scan(&reserved, &settled, &status)
	if errors.Is(err, pgx.ErrNoRows) {
		return false, nil
	}
	if err != nil {
		return false, newStableError(codes.Internal, 500, "INTERNAL", "锁定账号额度失败")
	}
	if status == "BUDGET_OVERRUN" {
		return true, newStableError(
			codes.ResourceExhausted, 429, ReasonBudgetOverrun,
			"账号额度已因实际费用超预留而停止后续模型调用",
		)
	}
	var eligible int64
	if err := tx.QueryRow(ctx, `
		SELECT COALESCE(SUM(amount_micro_usd), 0)
		FROM llm_principal_budget_grant
		WHERE principal_id = $1
		  AND (expires_at IS NULL OR expires_at > $2)
	`, principalID, s.now()).Scan(&eligible); err != nil {
		return true, newStableError(codes.Internal, 500, "INTERNAL", "汇总账号可用额度失败")
	}
	if eligible-reserved-settled < amount {
		return true, newStableError(
			codes.ResourceExhausted, 429, ReasonAccountBudgetExceeded,
			"用户账号额度不足",
		)
	}
	if _, err := tx.Exec(ctx, `
		UPDATE llm_principal_budget_account
		SET reserved_micro_usd = reserved_micro_usd + $2,
		    updated_at = $3
		WHERE principal_id = $1
	`, principalID, amount, s.now()); err != nil {
		return true, newStableError(codes.Internal, 500, "INTERNAL", "预占账号额度失败")
	}
	return true, nil
}

func (s *Service) reservePlatformBudgetTx(
	ctx context.Context,
	tx pgx.Tx,
	amount int64,
) (*time.Time, error) {
	if s.budget.UnlimitedLocal || s.budget.GlobalDailyLimitMicroUSD <= 0 {
		return nil, nil
	}
	if _, err := tx.Exec(ctx,
		"SELECT pg_advisory_xact_lock(hashtextextended('llm:platform-budget-limit', 0))",
	); err != nil {
		return nil, newStableError(
			codes.Internal, 500, "INTERNAL", "锁定全站日预算上限失败",
		)
	}
	now := s.now()
	location := s.budgetLocation()
	start, end := platformBudgetPeriod(now, location)
	limit := s.budget.GlobalDailyLimitMicroUSD
	var configuredLimit int64
	err := tx.QueryRow(ctx, `
		SELECT limit_micro_usd
		FROM llm_platform_budget_setting
		WHERE setting_id = 1
	`).Scan(&configuredLimit)
	if err != nil && !errors.Is(err, pgx.ErrNoRows) {
		return nil, newStableError(
			codes.Internal, 500, "INTERNAL", "读取全站日预算上限失败",
		)
	}
	if err == nil {
		limit = configuredLimit
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO llm_platform_budget_period (
			period_start, period_end, timezone, limit_micro_usd
		) VALUES ($1, $2, $3, $4)
		ON CONFLICT (period_start) DO UPDATE
		SET period_end = EXCLUDED.period_end,
		    limit_micro_usd = EXCLUDED.limit_micro_usd
	`, start, end, s.budget.BillingTimezone, limit); err != nil {
		return nil, newStableError(codes.Internal, 500, "INTERNAL", "初始化全站日预算失败")
	}
	result, err := tx.Exec(ctx, `
		UPDATE llm_platform_budget_period
		SET reserved_micro_usd = reserved_micro_usd + $2,
		    updated_at = $3
		WHERE period_start = $1
		  AND status <> 'BUDGET_OVERRUN'
		  AND reserved_micro_usd + settled_micro_usd + $2 <= limit_micro_usd
	`, start, amount, now)
	if err != nil {
		return nil, newStableError(codes.Internal, 500, "INTERNAL", "预占全站日预算失败")
	}
	if result.RowsAffected() != 1 {
		return nil, newStableError(
			codes.ResourceExhausted, 429, ReasonGlobalBudgetExceeded,
			"全站日模型费用额度不足",
		)
	}
	return &start, nil
}

func settleAccountPlatformBudgetTx(
	ctx context.Context,
	tx pgx.Tx,
	logicalCallPK string,
	reservedCost int64,
	actualCost int64,
	at time.Time,
) error {
	var principalID string
	var accountApplied bool
	var periodStart *time.Time
	if err := tx.QueryRow(ctx, `
		SELECT principal_id, account_budget_applied, platform_budget_period_start
		FROM llm_logical_call
		WHERE logical_call_pk = $1::uuid
	`, logicalCallPK).Scan(&principalID, &accountApplied, &periodStart); err != nil {
		return newStableError(codes.Internal, 500, "INTERNAL", "读取分层预算关联失败")
	}
	if accountApplied {
		result, err := tx.Exec(ctx, `
			UPDATE llm_principal_budget_account
			SET reserved_micro_usd = reserved_micro_usd - $2,
			    settled_micro_usd = settled_micro_usd + $3,
			    updated_at = $4
			WHERE principal_id = $1
			  AND reserved_micro_usd >= $2
		`, principalID, reservedCost, actualCost, at)
		if err != nil {
			return newStableError(codes.Internal, 500, "INTERNAL", "结算账号额度失败")
		}
		if result.RowsAffected() != 1 {
			return newStableError(codes.Internal, 500, "INTERNAL", "账号额度预占不一致")
		}
	}
	if periodStart != nil {
		result, err := tx.Exec(ctx, `
			UPDATE llm_platform_budget_period
			SET reserved_micro_usd = reserved_micro_usd - $2,
			    settled_micro_usd = settled_micro_usd + $3,
			    updated_at = $4
			WHERE period_start = $1
			  AND reserved_micro_usd >= $2
		`, *periodStart, reservedCost, actualCost, at)
		if err != nil {
			return newStableError(codes.Internal, 500, "INTERNAL", "结算全站日预算失败")
		}
		if result.RowsAffected() != 1 {
			return newStableError(codes.Internal, 500, "INTERNAL", "全站日预算预占不一致")
		}
	}
	return nil
}

func markAccountPlatformOverrunTx(
	ctx context.Context,
	tx pgx.Tx,
	logicalCallPK string,
	reason string,
	at time.Time,
) error {
	var principalID string
	var accountApplied bool
	var periodStart *time.Time
	if err := tx.QueryRow(ctx, `
		SELECT principal_id, account_budget_applied, platform_budget_period_start
		FROM llm_logical_call
		WHERE logical_call_pk = $1::uuid
	`, logicalCallPK).Scan(&principalID, &accountApplied, &periodStart); err != nil {
		return newStableError(codes.Internal, 500, "INTERNAL", "读取超限预算关联失败")
	}
	if accountApplied {
		if _, err := tx.Exec(ctx, `
			UPDATE llm_principal_budget_account
			SET status = 'BUDGET_OVERRUN',
			    overrun_at = COALESCE(overrun_at, $2),
			    overrun_reason = $3,
			    updated_at = $2
			WHERE principal_id = $1
		`, principalID, at, reason); err != nil {
			return newStableError(codes.Internal, 500, "INTERNAL", "标记账号预算超限失败")
		}
	}
	if periodStart != nil {
		if _, err := tx.Exec(ctx, `
			UPDATE llm_platform_budget_period
			SET status = 'BUDGET_OVERRUN', updated_at = $2
			WHERE period_start = $1
		`, *periodStart, at); err != nil {
			return newStableError(codes.Internal, 500, "INTERNAL", "标记全站预算超限失败")
		}
	}
	return nil
}

func (s *Service) assertRuntimeBudgetsAllowCacheTx(
	ctx context.Context,
	tx pgx.Tx,
	principalID string,
) error {
	var status string
	err := tx.QueryRow(ctx, `
		SELECT status
		FROM llm_principal_budget_account
		WHERE principal_id = $1
	`, principalID).Scan(&status)
	if err == nil && status == "BUDGET_OVERRUN" {
		return newStableError(
			codes.ResourceExhausted, 429, ReasonBudgetOverrun,
			"账号额度已因实际费用超预留而停止缓存回放",
		)
	}
	if err != nil && !errors.Is(err, pgx.ErrNoRows) {
		return newStableError(codes.Internal, 500, "INTERNAL", "读取账号额度状态失败")
	}
	if s.budget.UnlimitedLocal || s.budget.GlobalDailyLimitMicroUSD <= 0 {
		return nil
	}
	start, _ := platformBudgetPeriod(s.now(), s.budgetLocation())
	err = tx.QueryRow(ctx, `
		SELECT status
		FROM llm_platform_budget_period
		WHERE period_start = $1
	`, start).Scan(&status)
	if err == nil && status == "BUDGET_OVERRUN" {
		return newStableError(
			codes.ResourceExhausted, 429, ReasonBudgetOverrun,
			"全站预算已因实际费用超预留而停止缓存回放",
		)
	}
	if err != nil && !errors.Is(err, pgx.ErrNoRows) {
		return newStableError(codes.Internal, 500, "INTERNAL", "读取全站预算状态失败")
	}
	return nil
}

func (s *Service) budgetLocation() *time.Location {
	name := strings.TrimSpace(s.budget.BillingTimezone)
	if name == "" {
		name = "Asia/Shanghai"
	}
	if location, err := time.LoadLocation(name); err == nil {
		return location
	}
	if name == "Asia/Shanghai" {
		return time.FixedZone(name, 8*60*60)
	}
	return time.UTC
}

func platformBudgetPeriod(now time.Time, location *time.Location) (time.Time, time.Time) {
	local := now.In(location)
	start := time.Date(
		local.Year(), local.Month(), local.Day(), 0, 0, 0, 0, location,
	)
	return start, start.AddDate(0, 0, 1)
}

func requireBudgetMetadata(
	ctx context.Context,
	principalID string,
	employeeID string,
) error {
	actor, err := requirePrincipal(ctx)
	if err != nil {
		return err
	}
	if actor != principalID {
		return newStableError(
			codes.PermissionDenied, 403, "BUDGET_ACTOR_MISMATCH",
			"额度调用主体不一致",
		)
	}
	if employeeID != "" {
		metadataActor, err := employeeBudgetActor(ctx)
		if err != nil {
			return err
		}
		if metadataActor != employeeID {
			return newStableError(
				codes.PermissionDenied, 403, "BUDGET_ACTOR_MISMATCH",
				"员工增额主体不一致",
			)
		}
	}
	return nil
}

func employeeBudgetActor(ctx context.Context) (string, error) {
	incoming, ok := metadata.FromIncomingContext(ctx)
	if !ok {
		return "", newStableError(
			codes.Unauthenticated, 401, "EMPLOYEE_REQUIRED",
			"缺少可信员工身份",
		)
	}
	values := incoming.Get("x-employee-id")
	if len(values) != 1 || strings.TrimSpace(values[0]) == "" {
		return "", newStableError(
			codes.Unauthenticated, 401, "EMPLOYEE_REQUIRED",
			"缺少可信员工身份",
		)
	}
	return strings.TrimSpace(values[0]), nil
}

func invalidBudgetRequest(message string) error {
	return newStableError(codes.InvalidArgument, 400, ReasonRequestInvalid, message)
}
