package gateway

import (
	"context"
	"fmt"
	"net/http"
	"strings"
	"time"

	khttp "github.com/go-kratos/kratos/v2/transport/http"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"
	"google.golang.org/protobuf/types/known/timestamppb"

	llmgwv1 "github.com/choucisan/ai-gaokao-counselor/api/llmgw/v1"
)

type accountQuotaHTTPView struct {
	AccountID                     string `json:"account_id"`
	Username                      string `json:"username"`
	Nickname                      string `json:"nickname"`
	CurrencyUnit                  string `json:"currency_unit"`
	EligibleGrantedMicroCNY       int64  `json:"eligible_granted_micro_cny"`
	ReservedMicroCNY              int64  `json:"reserved_micro_cny"`
	SettledMicroCNY               int64  `json:"settled_micro_cny"`
	PendingReconciliationMicroCNY int64  `json:"pending_reconciliation_micro_cny"`
	AvailableMicroCNY             int64  `json:"available_micro_cny"`
	Status                        string `json:"status"`
	OverrunReason                 string `json:"overrun_reason,omitempty"`
}

type userQuotaHTTPView struct {
	Available       bool   `json:"available"`
	State           string `json:"state"`
	Currency        string `json:"currency"`
	TotalAmount     string `json:"total_amount"`
	UsedAmount      string `json:"used_amount"`
	RemainingAmount string `json:"remaining_amount"`
	UsedPercent     int    `json:"used_percent"`
	Message         string `json:"message"`
}

type accountQuotaGrantHTTPRequest struct {
	AmountMicroCNY int64  `json:"amount_micro_cny"`
	Reason         string `json:"reason"`
	IdempotencyKey string `json:"idempotency_key"`
	ExpiresAt      string `json:"expires_at,omitempty"`
}

type runtimeControlHTTPRequest struct {
	StopNewModelCalls *bool  `json:"stop_new_model_calls"`
	Reason            string `json:"reason"`
	IdempotencyKey    string `json:"idempotency_key"`
}

type platformBudgetLimitHTTPRequest struct {
	LimitMicroCNY  int64  `json:"limit_micro_cny"`
	Reason         string `json:"reason"`
	IdempotencyKey string `json:"idempotency_key"`
}

func RegisterQuotaRoutes(server *khttp.Server, service *Service) {
	route := server.Route("/")
	route.GET("/v1/account/quota", func(ctx khttp.Context) error {
		setNoStore(ctx)
		principal, err := service.requirePrincipal(ctx)
		if err != nil {
			return err
		}
		reply, err := service.ensurePrincipalBudget(ctx, principal)
		if err != nil {
			return err
		}
		return ctx.Result(http.StatusOK, userQuotaView(reply))
	})
	route.GET("/v1/admin/account-quotas", func(ctx khttp.Context) error {
		setNoStore(ctx)
		if _, err := service.requireQuotaAdmin(ctx); err != nil {
			return err
		}
		if service.accountDirectory == nil || service.budget == nil {
			return status.Error(codes.Unavailable, "BUDGET_CONTROL_UNAVAILABLE")
		}
		query := strings.TrimSpace(
			ctx.Request().URL.Query().Get("query"),
		)
		accounts, err := service.accountDirectory.SearchActiveAccounts(
			ctx,
			query,
			50,
		)
		if err != nil {
			return status.Error(codes.Internal, "ACCOUNT_DIRECTORY_UNAVAILABLE")
		}
		items := make([]accountQuotaHTTPView, 0, len(accounts))
		for _, account := range accounts {
			reply, err := service.ensurePrincipalBudget(ctx, account.AccountID)
			if err != nil {
				return err
			}
			items = append(items, accountQuotaView(account, reply))
		}
		return ctx.Result(http.StatusOK, map[string]any{"items": items})
	})
	route.GET("/v1/admin/account-quotas/{account_id}/grants", func(ctx khttp.Context) error {
		setNoStore(ctx)
		employeeID, err := service.requireQuotaAdmin(ctx)
		if err != nil {
			return err
		}
		accountID := strings.TrimSpace(ctx.Vars().Get("account_id"))
		if err := service.requireActiveQuotaAccount(ctx, accountID); err != nil {
			return err
		}
		reply, err := service.listPrincipalBudgetGrants(
			ctx,
			accountID,
			employeeID,
			50,
		)
		if err != nil {
			return err
		}
		items := make([]map[string]any, 0, len(reply.GetGrants()))
		for _, grant := range reply.GetGrants() {
			items = append(items, map[string]any{
				"grant_id":          grant.GetGrantId(),
				"principal_id":      grant.GetPrincipalId(),
				"amount_micro_cny":  grant.GetAmountMicroCny(),
				"source":            grant.GetSource(),
				"idempotency_key":   grant.GetIdempotencyKey(),
				"expires_at":        timestampString(grant.GetExpiresAt()),
				"actor_employee_id": grant.GetActorEmployeeId(),
				"reason":            grant.GetReason(),
				"created_at":        timestampString(grant.GetCreatedAt()),
			})
		}
		return ctx.Result(http.StatusOK, map[string]any{"items": items})
	})
	route.GET("/v1/admin/account-quotas/{account_id}", func(ctx khttp.Context) error {
		setNoStore(ctx)
		if _, err := service.requireQuotaAdmin(ctx); err != nil {
			return err
		}
		accountID := strings.TrimSpace(ctx.Vars().Get("account_id"))
		if err := service.requireActiveQuotaAccount(ctx, accountID); err != nil {
			return err
		}
		reply, err := service.ensurePrincipalBudget(ctx, accountID)
		if err != nil {
			return err
		}
		return ctx.Result(http.StatusOK, accountQuotaView(
			quotaAccount{AccountID: accountID},
			reply,
		))
	})
	route.POST("/v1/admin/account-quotas/{account_id}:grant", func(ctx khttp.Context) error {
		setNoStore(ctx)
		employeeID, err := service.requireQuotaAdmin(ctx)
		if err != nil {
			return err
		}
		if err := validateCSRF(ctx); err != nil {
			return err
		}
		accountID := strings.TrimSpace(ctx.Vars().Get("account_id"))
		if err := service.requireActiveQuotaAccount(ctx, accountID); err != nil {
			return err
		}
		var request accountQuotaGrantHTTPRequest
		if err := decodeJSONBody(ctx.Request(), &request); err != nil {
			return status.Error(codes.InvalidArgument, "INVALID_REQUEST_BODY")
		}
		if request.AmountMicroCNY <= 0 ||
			strings.TrimSpace(request.Reason) == "" ||
			strings.TrimSpace(request.IdempotencyKey) == "" {
			return status.Error(codes.InvalidArgument, "QUOTA_GRANT_FIELDS_REQUIRED")
		}
		var expiresAt *time.Time
		if raw := strings.TrimSpace(request.ExpiresAt); raw != "" {
			parsed, err := time.Parse(time.RFC3339, raw)
			if err != nil {
				return status.Error(codes.InvalidArgument, "QUOTA_GRANT_EXPIRY_INVALID")
			}
			expiresAt = &parsed
		}
		reply, err := service.grantPrincipalBudget(
			ctx,
			accountID,
			request.AmountMicroCNY,
			strings.TrimSpace(request.Reason),
			strings.TrimSpace(request.IdempotencyKey),
			expiresAt,
			employeeID,
		)
		if err != nil {
			return err
		}
		return ctx.Result(http.StatusOK, accountQuotaView(
			quotaAccount{AccountID: accountID},
			reply,
		))
	})
	route.GET("/v1/admin/platform-budget", func(ctx khttp.Context) error {
		setNoStore(ctx)
		employeeID, err := service.requireQuotaAdmin(ctx)
		if err != nil {
			return err
		}
		reply, err := service.getPlatformBudget(ctx, employeeID)
		if err != nil {
			return err
		}
		return ctx.Result(http.StatusOK, platformBudgetView(reply))
	})
	route.POST("/v1/admin/platform-budget:update", func(ctx khttp.Context) error {
		setNoStore(ctx)
		employeeID, err := service.requireQuotaAdmin(ctx)
		if err != nil {
			return err
		}
		if err := validateCSRF(ctx); err != nil {
			return err
		}
		var request platformBudgetLimitHTTPRequest
		if err := decodeJSONBody(ctx.Request(), &request); err != nil {
			return status.Error(codes.InvalidArgument, "INVALID_REQUEST_BODY")
		}
		if request.LimitMicroCNY <= 0 ||
			strings.TrimSpace(request.Reason) == "" ||
			strings.TrimSpace(request.IdempotencyKey) == "" {
			return status.Error(
				codes.InvalidArgument,
				"PLATFORM_BUDGET_FIELDS_REQUIRED",
			)
		}
		reply, err := service.updatePlatformBudgetLimit(
			ctx,
			employeeID,
			request.LimitMicroCNY,
			strings.TrimSpace(request.Reason),
			strings.TrimSpace(request.IdempotencyKey),
		)
		if err != nil {
			return err
		}
		return ctx.Result(http.StatusOK, platformBudgetView(reply))
	})
	route.GET("/v1/admin/platform-budget/audits", func(ctx khttp.Context) error {
		setNoStore(ctx)
		employeeID, err := service.requireQuotaAdmin(ctx)
		if err != nil {
			return err
		}
		reply, err := service.listPlatformBudgetLimitAudits(
			ctx,
			employeeID,
			50,
		)
		if err != nil {
			return err
		}
		items := make([]map[string]any, 0, len(reply.GetAudits()))
		for _, audit := range reply.GetAudits() {
			items = append(items, map[string]any{
				"audit_id":                 audit.GetAuditId(),
				"idempotency_key":          audit.GetIdempotencyKey(),
				"period_start":             timestampString(audit.GetPeriodStart()),
				"previous_limit_micro_cny": audit.GetPreviousLimitMicroCny(),
				"new_limit_micro_cny":      audit.GetNewLimitMicroCny(),
				"actor_employee_id":        audit.GetActorEmployeeId(),
				"reason":                   audit.GetReason(),
				"created_at":               timestampString(audit.GetCreatedAt()),
			})
		}
		return ctx.Result(http.StatusOK, map[string]any{"items": items})
	})
	route.GET("/v1/admin/runtime-controls", func(ctx khttp.Context) error {
		setNoStore(ctx)
		employeeID, err := service.requireQuotaAdmin(ctx)
		if err != nil {
			return err
		}
		reply, err := service.getRuntimeControl(ctx, employeeID)
		if err != nil {
			return err
		}
		return ctx.Result(http.StatusOK, runtimeControlView(reply))
	})
	route.GET("/v1/admin/runtime-controls/audits", func(ctx khttp.Context) error {
		setNoStore(ctx)
		employeeID, err := service.requireQuotaAdmin(ctx)
		if err != nil {
			return err
		}
		reply, err := service.listRuntimeControlAudits(
			ctx,
			employeeID,
			50,
		)
		if err != nil {
			return err
		}
		items := make([]map[string]any, 0, len(reply.GetAudits()))
		for _, audit := range reply.GetAudits() {
			items = append(items, map[string]any{
				"audit_id":             audit.GetAuditId(),
				"idempotency_key":      audit.GetIdempotencyKey(),
				"stop_new_model_calls": audit.GetStopNewModelCalls(),
				"actor_employee_id":    audit.GetActorEmployeeId(),
				"reason":               audit.GetReason(),
				"created_at":           timestampString(audit.GetCreatedAt()),
			})
		}
		return ctx.Result(http.StatusOK, map[string]any{"items": items})
	})
	route.POST("/v1/admin/runtime-controls:update", func(ctx khttp.Context) error {
		setNoStore(ctx)
		employeeID, err := service.requireQuotaAdmin(ctx)
		if err != nil {
			return err
		}
		if err := validateCSRF(ctx); err != nil {
			return err
		}
		var request runtimeControlHTTPRequest
		if err := decodeJSONBody(ctx.Request(), &request); err != nil {
			return status.Error(codes.InvalidArgument, "INVALID_REQUEST_BODY")
		}
		if request.StopNewModelCalls == nil ||
			strings.TrimSpace(request.Reason) == "" ||
			strings.TrimSpace(request.IdempotencyKey) == "" {
			return status.Error(codes.InvalidArgument, "RUNTIME_CONTROL_FIELDS_REQUIRED")
		}
		reply, err := service.setRuntimeControl(
			ctx,
			employeeID,
			*request.StopNewModelCalls,
			strings.TrimSpace(request.Reason),
			strings.TrimSpace(request.IdempotencyKey),
		)
		if err != nil {
			return err
		}
		return ctx.Result(http.StatusOK, runtimeControlView(reply))
	})
	route.GET("/v1/admin/provider-circuits", func(ctx khttp.Context) error {
		setNoStore(ctx)
		employeeID, err := service.requireQuotaAdmin(ctx)
		if err != nil {
			return err
		}
		reply, err := service.getProviderCircuitStatus(ctx, employeeID)
		if err != nil {
			return err
		}
		items := make([]map[string]any, 0, len(reply.GetCircuits()))
		for _, circuit := range reply.GetCircuits() {
			items = append(items, map[string]any{
				"provider":          circuit.GetProvider(),
				"model_id":          circuit.GetModelId(),
				"state":             circuit.GetState(),
				"failure_count":     circuit.GetFailureCount(),
				"open_until":        timestampString(circuit.GetOpenUntil()),
				"last_recovered_at": timestampString(circuit.GetLastRecoveredAt()),
			})
		}
		return ctx.Result(http.StatusOK, map[string]any{"items": items})
	})
}

func (s *Service) requireQuotaAdmin(ctx context.Context) (string, error) {
	employeeID, err := s.requireEmployeePrincipal(ctx)
	if err != nil {
		return "", err
	}
	if s.admin == nil {
		return "", status.Error(codes.Unavailable, "ADMIN_SERVICE_UNAVAILABLE")
	}
	if err := s.admin.RequireRole(
		ctx,
		employeeID,
		"DATA_GOVERNANCE",
	); err != nil {
		return "", status.Error(codes.PermissionDenied, "ADMIN_FORBIDDEN")
	}
	return employeeID, nil
}

func userQuotaView(reply *llmgwv1.PrincipalBudgetReply) userQuotaHTTPView {
	availableMicroCNY := reply.GetAvailableMicroCny()
	if availableMicroCNY < 0 {
		availableMicroCNY = 0
	}
	totalMicroCNY := reply.GetEligibleGrantedMicroCny()
	if totalMicroCNY < 0 {
		totalMicroCNY = 0
	}
	usedMicroCNY := totalMicroCNY - availableMicroCNY
	if usedMicroCNY < 0 {
		usedMicroCNY = 0
	}
	if usedMicroCNY > totalMicroCNY {
		usedMicroCNY = totalMicroCNY
	}
	view := userQuotaHTTPView{
		Available: availableMicroCNY > 0 &&
			reply.GetStatus() != "BUDGET_OVERRUN",
		State:           "AVAILABLE",
		Currency:        "CNY",
		TotalAmount:     formatCNYMicroAmount(totalMicroCNY),
		UsedAmount:      formatCNYMicroAmount(usedMicroCNY),
		RemainingAmount: formatCNYMicroAmount(availableMicroCNY),
		Message:         "AI 服务额度可用",
	}
	if reply.GetStatus() == "BUDGET_OVERRUN" {
		view.State = "BLOCKED"
		view.Message = "AI 服务额度暂时不可用，请联系管理员处理。"
	} else if reply.GetAvailableMicroCny() <= 0 {
		view.State = "EXHAUSTED"
		view.Message = "AI 服务额度已用完。当前不能发起新的智能问答，请联系管理员增加额度后继续使用；历史报告仍可查看。"
	}
	if totalMicroCNY > 0 {
		view.UsedPercent = int(usedMicroCNY * 100 / totalMicroCNY)
	}
	return view
}

func formatCNYMicroAmount(microCNY int64) string {
	whole := microCNY / 1_000_000
	fraction := microCNY % 1_000_000
	fractional := strings.TrimRight(fmt.Sprintf("%06d", fraction), "0")
	if len(fractional) < 2 {
		fractional += strings.Repeat("0", 2-len(fractional))
	}
	return fmt.Sprintf("%d.%s", whole, fractional)
}

func accountQuotaView(
	account quotaAccount,
	reply *llmgwv1.PrincipalBudgetReply,
) accountQuotaHTTPView {
	return accountQuotaHTTPView{
		AccountID:                     account.AccountID,
		Username:                      account.Username,
		Nickname:                      account.Nickname,
		CurrencyUnit:                  reply.GetCurrencyUnit(),
		EligibleGrantedMicroCNY:       reply.GetEligibleGrantedMicroCny(),
		ReservedMicroCNY:              reply.GetReservedMicroCny(),
		SettledMicroCNY:               reply.GetSettledMicroCny(),
		PendingReconciliationMicroCNY: reply.GetPendingReconciliationMicroCny(),
		AvailableMicroCNY:             reply.GetAvailableMicroCny(),
		Status:                        reply.GetStatus(),
		OverrunReason:                 reply.GetOverrunReason(),
	}
}

func platformBudgetView(reply *llmgwv1.PlatformBudgetReply) map[string]any {
	return map[string]any{
		"currency_unit":        reply.GetCurrencyUnit(),
		"timezone":             reply.GetTimezone(),
		"period_start":         timestampString(reply.GetPeriodStart()),
		"period_end":           timestampString(reply.GetPeriodEnd()),
		"limit_micro_cny":      reply.GetLimitMicroCny(),
		"reserved_micro_cny":   reply.GetReservedMicroCny(),
		"settled_micro_cny":    reply.GetSettledMicroCny(),
		"remaining_micro_cny":  reply.GetRemainingMicroCny(),
		"status":               reply.GetStatus(),
		"unlimited_local":      reply.GetUnlimitedLocal(),
		"stop_new_model_calls": reply.GetStopNewModelCalls(),
		"replayed":             reply.GetReplayed(),
	}
}

func runtimeControlView(reply *llmgwv1.RuntimeControlReply) map[string]any {
	return map[string]any{
		"stop_new_model_calls":   reply.GetStopNewModelCalls(),
		"updated_by_employee_id": reply.GetUpdatedByEmployeeId(),
		"reason":                 reply.GetReason(),
		"updated_at":             timestampString(reply.GetUpdatedAt()),
		"replayed":               reply.GetReplayed(),
	}
}

func timestampString(value *timestamppb.Timestamp) string {
	if value == nil {
		return ""
	}
	return value.AsTime().UTC().Format(time.RFC3339)
}
