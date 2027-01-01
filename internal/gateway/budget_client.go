package gateway

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"time"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5/pgxpool"
	"google.golang.org/grpc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/metadata"
	"google.golang.org/grpc/status"
	"google.golang.org/protobuf/types/known/timestamppb"

	llmgwv1 "github.com/choucisan/ai-gaokao-counselor/api/llmgw/v1"
)

type budgetControlClient interface {
	EnsurePrincipalBudget(
		context.Context,
		*llmgwv1.EnsurePrincipalBudgetRequest,
		...grpc.CallOption,
	) (*llmgwv1.PrincipalBudgetReply, error)
	GetPrincipalBudget(
		context.Context,
		*llmgwv1.GetPrincipalBudgetRequest,
		...grpc.CallOption,
	) (*llmgwv1.PrincipalBudgetReply, error)
	GrantPrincipalBudget(
		context.Context,
		*llmgwv1.GrantPrincipalBudgetRequest,
		...grpc.CallOption,
	) (*llmgwv1.PrincipalBudgetReply, error)
	ListPrincipalBudgetGrants(
		context.Context,
		*llmgwv1.ListPrincipalBudgetGrantsRequest,
		...grpc.CallOption,
	) (*llmgwv1.ListPrincipalBudgetGrantsReply, error)
	GetPlatformBudget(
		context.Context,
		*llmgwv1.GetPlatformBudgetRequest,
		...grpc.CallOption,
	) (*llmgwv1.PlatformBudgetReply, error)
	UpdatePlatformBudgetLimit(
		context.Context,
		*llmgwv1.UpdatePlatformBudgetLimitRequest,
		...grpc.CallOption,
	) (*llmgwv1.PlatformBudgetReply, error)
	ListPlatformBudgetLimitAudits(
		context.Context,
		*llmgwv1.ListPlatformBudgetLimitAuditsRequest,
		...grpc.CallOption,
	) (*llmgwv1.ListPlatformBudgetLimitAuditsReply, error)
	GetRuntimeControl(
		context.Context,
		*llmgwv1.GetRuntimeControlRequest,
		...grpc.CallOption,
	) (*llmgwv1.RuntimeControlReply, error)
	SetRuntimeControl(
		context.Context,
		*llmgwv1.SetRuntimeControlRequest,
		...grpc.CallOption,
	) (*llmgwv1.RuntimeControlReply, error)
	ListRuntimeControlAudits(
		context.Context,
		*llmgwv1.ListRuntimeControlAuditsRequest,
		...grpc.CallOption,
	) (*llmgwv1.ListRuntimeControlAuditsReply, error)
	GetProviderCircuitStatus(
		context.Context,
		*llmgwv1.GetProviderCircuitStatusRequest,
		...grpc.CallOption,
	) (*llmgwv1.GetProviderCircuitStatusReply, error)
}

type quotaAccount struct {
	AccountID string `json:"account_id"`
	Username  string `json:"username"`
	Nickname  string `json:"nickname"`
}

type accountDirectory interface {
	SearchActiveAccounts(
		context.Context,
		string,
		int,
	) ([]quotaAccount, error)
	AccountExists(context.Context, string) (bool, error)
}

type postgresAccountDirectory struct {
	pool *pgxpool.Pool
}

func NewPostgresAccountDirectory(
	pool *pgxpool.Pool,
) (accountDirectory, error) {
	if pool == nil {
		return nil, fmt.Errorf("PostgresAccountDirectory requires a database pool")
	}
	return &postgresAccountDirectory{pool: pool}, nil
}

func (p *postgresAccountDirectory) SearchActiveAccounts(
	ctx context.Context,
	query string,
	limit int,
) ([]quotaAccount, error) {
	if limit <= 0 || limit > 100 {
		limit = 50
	}
	query = strings.TrimSpace(query)
	rows, err := p.pool.Query(ctx, `
		SELECT account_id::text, username, nickname
		FROM user_account
		WHERE status = 'ACTIVE'
		  AND (
		      $1 = ''
		      OR username ILIKE '%' || $1 || '%'
		      OR nickname ILIKE '%' || $1 || '%'
		  )
		ORDER BY last_login_at DESC NULLS LAST, created_at DESC, account_id
		LIMIT $2
	`, query, limit)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	accounts := []quotaAccount{}
	for rows.Next() {
		var account quotaAccount
		if err := rows.Scan(
			&account.AccountID,
			&account.Username,
			&account.Nickname,
		); err != nil {
			return nil, err
		}
		accounts = append(accounts, account)
	}
	return accounts, rows.Err()
}

func (p *postgresAccountDirectory) AccountExists(
	ctx context.Context,
	accountID string,
) (bool, error) {
	if _, err := uuid.Parse(accountID); err != nil {
		return false, nil
	}
	var exists bool
	err := p.pool.QueryRow(ctx, `
		SELECT EXISTS (
			SELECT 1
			FROM user_account
			WHERE account_id = $1::uuid
			  AND status = 'ACTIVE'
		)
	`, accountID).Scan(&exists)
	return exists, err
}

func (s *Service) SetBudgetControl(client budgetControlClient) {
	s.budget = client
}

func (s *Service) SetAccountDirectory(directory accountDirectory) {
	s.accountDirectory = directory
}

func (s *Service) ensurePrincipalBudget(
	ctx context.Context,
	principalID string,
) (*llmgwv1.PrincipalBudgetReply, error) {
	if s.budget == nil {
		return nil, status.Error(codes.Unavailable, "BUDGET_CONTROL_UNAVAILABLE")
	}
	reply, err := s.budget.EnsurePrincipalBudget(
		outgoingBudgetContext(ctx, principalID, ""),
		&llmgwv1.EnsurePrincipalBudgetRequest{PrincipalId: principalID},
	)
	if err != nil {
		return nil, budgetStatusError(err)
	}
	return reply, nil
}

func (s *Service) ensurePrincipalBudgetBestEffort(
	ctx context.Context,
	principalID string,
) {
	if s.budget == nil || strings.TrimSpace(principalID) == "" {
		return
	}
	_, _ = s.budget.EnsurePrincipalBudget(
		outgoingBudgetContext(ctx, principalID, ""),
		&llmgwv1.EnsurePrincipalBudgetRequest{PrincipalId: principalID},
	)
}

func (s *Service) requireBudgetReady(
	ctx context.Context,
	principalID string,
) error {
	if s.budget == nil {
		return nil
	}
	_, err := s.ensurePrincipalBudget(ctx, principalID)
	return err
}

func outgoingBudgetContext(
	ctx context.Context,
	principalID string,
	employeeID string,
) context.Context {
	result := metadata.AppendToOutgoingContext(
		ctx,
		"x-principal-id",
		principalID,
	)
	if strings.TrimSpace(employeeID) != "" {
		result = metadata.AppendToOutgoingContext(
			result,
			"x-employee-id",
			employeeID,
		)
	}
	return result
}

func budgetStatusError(err error) error {
	if err == nil {
		return nil
	}
	if status.Code(err) != codes.Unknown {
		return err
	}
	return status.Error(codes.Unavailable, "BUDGET_CONTROL_UNAVAILABLE")
}

func (s *Service) grantPrincipalBudget(
	ctx context.Context,
	principalID string,
	amountMicroUSD int64,
	reason string,
	idempotencyKey string,
	expiresAt *time.Time,
	employeeID string,
) (*llmgwv1.PrincipalBudgetReply, error) {
	if s.budget == nil {
		return nil, status.Error(codes.Unavailable, "BUDGET_CONTROL_UNAVAILABLE")
	}
	if _, err := s.ensurePrincipalBudget(ctx, principalID); err != nil {
		return nil, err
	}
	request := &llmgwv1.GrantPrincipalBudgetRequest{
		PrincipalId:     principalID,
		AmountMicroUsd:  amountMicroUSD,
		Reason:          reason,
		IdempotencyKey:  idempotencyKey,
		ActorEmployeeId: employeeID,
	}
	if expiresAt != nil {
		request.ExpiresAt = timestamppb.New(expiresAt.UTC())
	}
	reply, err := s.budget.GrantPrincipalBudget(
		outgoingBudgetContext(ctx, principalID, employeeID),
		request,
	)
	if err != nil {
		return nil, budgetStatusError(err)
	}
	return reply, nil
}

func (s *Service) listPrincipalBudgetGrants(
	ctx context.Context,
	principalID string,
	employeeID string,
	limit int32,
) (*llmgwv1.ListPrincipalBudgetGrantsReply, error) {
	if s.budget == nil {
		return nil, status.Error(codes.Unavailable, "BUDGET_CONTROL_UNAVAILABLE")
	}
	reply, err := s.budget.ListPrincipalBudgetGrants(
		outgoingBudgetContext(ctx, principalID, employeeID),
		&llmgwv1.ListPrincipalBudgetGrantsRequest{
			PrincipalId: principalID,
			Limit:       limit,
		},
	)
	if err != nil {
		return nil, budgetStatusError(err)
	}
	return reply, nil
}

func (s *Service) getPlatformBudget(
	ctx context.Context,
	employeeID string,
) (*llmgwv1.PlatformBudgetReply, error) {
	if s.budget == nil {
		return nil, status.Error(codes.Unavailable, "BUDGET_CONTROL_UNAVAILABLE")
	}
	reply, err := s.budget.GetPlatformBudget(
		outgoingBudgetContext(ctx, employeeID, employeeID),
		&llmgwv1.GetPlatformBudgetRequest{},
	)
	if err != nil {
		return nil, budgetStatusError(err)
	}
	return reply, nil
}

func (s *Service) updatePlatformBudgetLimit(
	ctx context.Context,
	employeeID string,
	limitMicroUSD int64,
	reason string,
	idempotencyKey string,
) (*llmgwv1.PlatformBudgetReply, error) {
	if s.budget == nil {
		return nil, status.Error(codes.Unavailable, "BUDGET_CONTROL_UNAVAILABLE")
	}
	reply, err := s.budget.UpdatePlatformBudgetLimit(
		outgoingBudgetContext(ctx, employeeID, employeeID),
		&llmgwv1.UpdatePlatformBudgetLimitRequest{
			LimitMicroUsd:   limitMicroUSD,
			Reason:          reason,
			ActorEmployeeId: employeeID,
			IdempotencyKey:  idempotencyKey,
		},
	)
	if err != nil {
		return nil, budgetStatusError(err)
	}
	return reply, nil
}

func (s *Service) listPlatformBudgetLimitAudits(
	ctx context.Context,
	employeeID string,
	limit int32,
) (*llmgwv1.ListPlatformBudgetLimitAuditsReply, error) {
	if s.budget == nil {
		return nil, status.Error(codes.Unavailable, "BUDGET_CONTROL_UNAVAILABLE")
	}
	reply, err := s.budget.ListPlatformBudgetLimitAudits(
		outgoingBudgetContext(ctx, employeeID, employeeID),
		&llmgwv1.ListPlatformBudgetLimitAuditsRequest{Limit: limit},
	)
	if err != nil {
		return nil, budgetStatusError(err)
	}
	return reply, nil
}

func (s *Service) getRuntimeControl(
	ctx context.Context,
	employeeID string,
) (*llmgwv1.RuntimeControlReply, error) {
	if s.budget == nil {
		return nil, status.Error(codes.Unavailable, "BUDGET_CONTROL_UNAVAILABLE")
	}
	reply, err := s.budget.GetRuntimeControl(
		outgoingBudgetContext(ctx, employeeID, employeeID),
		&llmgwv1.GetRuntimeControlRequest{},
	)
	if err != nil {
		return nil, budgetStatusError(err)
	}
	return reply, nil
}

func (s *Service) setRuntimeControl(
	ctx context.Context,
	employeeID string,
	stopNewModelCalls bool,
	reason string,
	idempotencyKey string,
) (*llmgwv1.RuntimeControlReply, error) {
	if s.budget == nil {
		return nil, status.Error(codes.Unavailable, "BUDGET_CONTROL_UNAVAILABLE")
	}
	reply, err := s.budget.SetRuntimeControl(
		outgoingBudgetContext(ctx, employeeID, employeeID),
		&llmgwv1.SetRuntimeControlRequest{
			StopNewModelCalls: stopNewModelCalls,
			Reason:            reason,
			ActorEmployeeId:   employeeID,
			IdempotencyKey:    idempotencyKey,
		},
	)
	if err != nil {
		return nil, budgetStatusError(err)
	}
	return reply, nil
}

func (s *Service) listRuntimeControlAudits(
	ctx context.Context,
	employeeID string,
	limit int32,
) (*llmgwv1.ListRuntimeControlAuditsReply, error) {
	if s.budget == nil {
		return nil, status.Error(codes.Unavailable, "BUDGET_CONTROL_UNAVAILABLE")
	}
	reply, err := s.budget.ListRuntimeControlAudits(
		outgoingBudgetContext(ctx, employeeID, employeeID),
		&llmgwv1.ListRuntimeControlAuditsRequest{Limit: limit},
	)
	if err != nil {
		return nil, budgetStatusError(err)
	}
	return reply, nil
}

func (s *Service) getProviderCircuitStatus(
	ctx context.Context,
	employeeID string,
) (*llmgwv1.GetProviderCircuitStatusReply, error) {
	if s.budget == nil {
		return nil, status.Error(codes.Unavailable, "BUDGET_CONTROL_UNAVAILABLE")
	}
	reply, err := s.budget.GetProviderCircuitStatus(
		outgoingBudgetContext(ctx, employeeID, employeeID),
		&llmgwv1.GetProviderCircuitStatusRequest{},
	)
	if err != nil {
		return nil, budgetStatusError(err)
	}
	return reply, nil
}

var errAccountNotFound = errors.New("ACCOUNT_NOT_FOUND")

func (s *Service) requireActiveQuotaAccount(
	ctx context.Context,
	accountID string,
) error {
	if s.accountDirectory == nil {
		return status.Error(codes.Unavailable, "ACCOUNT_DIRECTORY_UNAVAILABLE")
	}
	exists, err := s.accountDirectory.AccountExists(ctx, accountID)
	if err != nil {
		return status.Error(codes.Internal, "ACCOUNT_DIRECTORY_UNAVAILABLE")
	}
	if !exists {
		return status.Error(codes.NotFound, errAccountNotFound.Error())
	}
	return nil
}
