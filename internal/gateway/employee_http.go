package gateway

import (
	"context"
	"errors"
	"net/http"
	"time"

	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"

	khttp "github.com/go-kratos/kratos/v2/transport/http"
)

type employeeSetupHTTPRequest struct {
	SetupToken string `json:"setupToken"`
	Password   string `json:"password"`
}

type employeeLoginHTTPRequest struct {
	Username     string `json:"username"`
	Password     string `json:"password"`
	TOTPCode     string `json:"totpCode"`
	RecoveryCode string `json:"recoveryCode"`
}

type employeePasswordHTTPRequest struct {
	CurrentPassword string `json:"currentPassword"`
	TOTPCode        string `json:"totpCode"`
	NewPassword     string `json:"newPassword"`
}

type employeeFactorHTTPRequest struct {
	CurrentPassword string `json:"currentPassword"`
	TOTPCode        string `json:"totpCode"`
}

type employeeHTTPView struct {
	EmployeeID  string   `json:"employeeId"`
	Username    string   `json:"username"`
	DisplayName string   `json:"displayName"`
	Roles       []string `json:"roles"`
}

type employeeSetupHTTPReply struct {
	Employee      employeeHTTPView `json:"employee"`
	MFARequired   bool             `json:"mfaRequired"`
	TOTPSecret    string           `json:"totpSecret"`
	TOTPURI       string           `json:"totpUri"`
	RecoveryCodes []string         `json:"recoveryCodes"`
}

func RegisterEmployeeAdminAuthRoutes(
	server *khttp.Server,
	service *Service,
) {
	route := server.Route("/")
	route.GET("/v1/admin/auth/mode", func(ctx khttp.Context) error {
		setNoStore(ctx)
		if service.employeeIdentity == nil {
			return status.Error(codes.Unavailable, "EMPLOYEE_SERVICE_UNAVAILABLE")
		}
		return ctx.Result(http.StatusOK, map[string]any{
			"mfaRequired": service.employeeAuthOptions.MFAMode != EmployeeMFAOff,
		})
	})
	route.POST("/v1/admin/auth/setup", func(ctx khttp.Context) error {
		setNoStore(ctx)
		if service.employeeIdentity == nil {
			return status.Error(codes.Unavailable, "EMPLOYEE_SERVICE_UNAVAILABLE")
		}
		var request employeeSetupHTTPRequest
		if err := decodeJSONBody(ctx.Request(), &request); err != nil {
			return status.Error(codes.InvalidArgument, "INVALID_REQUEST_BODY")
		}
		result, err := service.employeeIdentity.Setup(ctx, EmployeeSetupInput{
			SetupToken: request.SetupToken,
			Password:   request.Password,
		})
		if err != nil {
			return employeeStatusError(err)
		}
		return ctx.Result(http.StatusOK, employeeSetupHTTPReply{
			Employee:      employeeHTTPViewOf(result.Employee),
			MFARequired:   service.employeeAuthOptions.MFAMode != EmployeeMFAOff,
			TOTPSecret:    result.TOTPSecret,
			TOTPURI:       result.TOTPURI,
			RecoveryCodes: result.RecoveryCodes,
		})
	})
	route.POST("/v1/admin/auth/login", func(ctx khttp.Context) error {
		setNoStore(ctx)
		if service.employeeIdentity == nil {
			return status.Error(codes.Unavailable, "EMPLOYEE_SERVICE_UNAVAILABLE")
		}
		var request employeeLoginHTTPRequest
		if err := decodeJSONBody(ctx.Request(), &request); err != nil {
			return status.Error(codes.InvalidArgument, "INVALID_REQUEST_BODY")
		}
		result, err := service.employeeIdentity.Login(ctx, EmployeeLoginInput{
			Username:     request.Username,
			Password:     request.Password,
			TOTPCode:     request.TOTPCode,
			RecoveryCode: request.RecoveryCode,
			ClientIP:     requestClientIP(ctx),
		})
		if err != nil {
			return employeeStatusError(err)
		}
		if err := setEmployeeAuthenticatedCookies(
			ctx,
			service.employeeAuthOptions,
			result.SessionToken,
			result.AbsoluteExpiresAt,
		); err != nil {
			return err
		}
		return ctx.Result(http.StatusOK, map[string]any{
			"employee":    employeeHTTPViewOf(result.Employee),
			"mfaRequired": service.employeeAuthOptions.MFAMode != EmployeeMFAOff,
		})
	})
	route.GET("/v1/admin/auth/session", func(ctx khttp.Context) error {
		setNoStore(ctx)
		employee, _, err := service.currentEmployee(ctx)
		if err != nil {
			return err
		}
		return ctx.Result(http.StatusOK, map[string]any{
			"employee":    employeeHTTPViewOf(employee),
			"mfaRequired": service.employeeAuthOptions.MFAMode != EmployeeMFAOff,
		})
	})
	route.POST("/v1/admin/auth/logout", func(ctx khttp.Context) error {
		setNoStore(ctx)
		token, err := employeeSessionTokenFromRequest(ctx)
		if err != nil {
			return err
		}
		if _, err := service.requireEmployeePrincipal(ctx); err != nil {
			return err
		}
		if err := validateCSRF(ctx); err != nil {
			return err
		}
		if err := service.employeeIdentity.Logout(ctx, token); err != nil {
			return employeeStatusError(err)
		}
		clearEmployeeAuthenticatedCookies(ctx, service.employeeAuthOptions)
		return ctx.Result(http.StatusOK, map[string]any{"loggedOut": true})
	})
	route.POST("/v1/admin/auth/password:change", func(ctx khttp.Context) error {
		setNoStore(ctx)
		_, token, err := service.currentEmployee(ctx)
		if err != nil {
			return err
		}
		if err := validateCSRF(ctx); err != nil {
			return err
		}
		var request employeePasswordHTTPRequest
		if err := decodeJSONBody(ctx.Request(), &request); err != nil {
			return status.Error(codes.InvalidArgument, "INVALID_REQUEST_BODY")
		}
		if err := service.employeeIdentity.ChangePassword(
			ctx,
			token,
			request.CurrentPassword,
			request.TOTPCode,
			request.NewPassword,
		); err != nil {
			return employeeStatusError(err)
		}
		clearEmployeeAuthenticatedCookies(ctx, service.employeeAuthOptions)
		return ctx.Result(http.StatusOK, map[string]any{"changed": true})
	})
	route.POST("/v1/admin/auth/recovery-codes:regenerate", func(ctx khttp.Context) error {
		setNoStore(ctx)
		_, token, err := service.currentEmployee(ctx)
		if err != nil {
			return err
		}
		if err := validateCSRF(ctx); err != nil {
			return err
		}
		var request employeeFactorHTTPRequest
		if err := decodeJSONBody(ctx.Request(), &request); err != nil {
			return status.Error(codes.InvalidArgument, "INVALID_REQUEST_BODY")
		}
		codes, err := service.employeeIdentity.RegenerateRecoveryCodes(
			ctx,
			token,
			request.CurrentPassword,
			request.TOTPCode,
		)
		if err != nil {
			return employeeStatusError(err)
		}
		return ctx.Result(http.StatusOK, map[string]any{
			"recoveryCodes": codes,
		})
	})
	route.POST("/v1/admin/auth/totp:rotate", func(ctx khttp.Context) error {
		setNoStore(ctx)
		_, token, err := service.currentEmployee(ctx)
		if err != nil {
			return err
		}
		if err := validateCSRF(ctx); err != nil {
			return err
		}
		var request employeeFactorHTTPRequest
		if err := decodeJSONBody(ctx.Request(), &request); err != nil {
			return status.Error(codes.InvalidArgument, "INVALID_REQUEST_BODY")
		}
		result, err := service.employeeIdentity.RotateTOTP(
			ctx,
			token,
			request.CurrentPassword,
			request.TOTPCode,
		)
		if err != nil {
			return employeeStatusError(err)
		}
		clearEmployeeAuthenticatedCookies(ctx, service.employeeAuthOptions)
		return ctx.Result(http.StatusOK, employeeSetupHTTPReply{
			Employee:      employeeHTTPViewOf(result.Employee),
			MFARequired:   service.employeeAuthOptions.MFAMode != EmployeeMFAOff,
			TOTPSecret:    result.TOTPSecret,
			TOTPURI:       result.TOTPURI,
			RecoveryCodes: result.RecoveryCodes,
		})
	})
}

func (s *Service) currentEmployee(
	ctx context.Context,
) (EmployeePrincipal, string, error) {
	if s.employeeIdentity == nil {
		return EmployeePrincipal{}, "", status.Error(
			codes.Unauthenticated,
			"EMPLOYEE_SESSION_REQUIRED",
		)
	}
	token, err := employeeSessionTokenFromRequest(ctx)
	if err != nil {
		return EmployeePrincipal{}, "", err
	}
	employee, err := s.employeeIdentity.ResolveSession(ctx, token)
	if errors.Is(err, ErrEmployeeUnauthenticated) {
		return EmployeePrincipal{}, "", status.Error(
			codes.Unauthenticated,
			"EMPLOYEE_SESSION_REQUIRED",
		)
	}
	if err != nil {
		return EmployeePrincipal{}, "", err
	}
	return employee, token, nil
}

func (s *Service) CleanupDormantEmployees(ctx context.Context) error {
	if s.employeeIdentity == nil {
		return nil
	}
	now := time.Now().UTC()
	if s.employeeAuthOptions.Now != nil {
		now = s.employeeAuthOptions.Now().UTC()
	}
	_, err := s.employeeIdentity.DisableDormant(
		ctx,
		now.Add(-employeeDormantAfter),
	)
	if err == nil {
		return nil
	}
	return employeeStatusError(err)
}

func employeeHTTPViewOf(employee EmployeePrincipal) employeeHTTPView {
	return employeeHTTPView{
		EmployeeID:  employee.EmployeeID,
		Username:    employee.Username,
		DisplayName: employee.DisplayName,
		Roles:       append([]string(nil), employee.Roles...),
	}
}

func setNoStore(ctx khttp.Context) {
	ctx.Response().Header().Set("Cache-Control", "no-store")
	ctx.Response().Header().Set("Pragma", "no-cache")
}

func employeeStatusError(err error) error {
	switch {
	case errors.Is(err, ErrEmployeeSetupInvalid):
		return status.Error(codes.InvalidArgument, "EMPLOYEE_SETUP_INVALID")
	case errors.Is(err, ErrEmployeeRateLimited):
		return status.Error(codes.ResourceExhausted, "EMPLOYEE_LOGIN_RATE_LIMITED")
	case errors.Is(err, ErrEmployeeUnauthenticated):
		return status.Error(codes.Unauthenticated, "EMPLOYEE_LOGIN_INVALID")
	case errors.Is(err, ErrAdminForbidden):
		return status.Error(codes.PermissionDenied, "ADMIN_FORBIDDEN")
	}
	if _, ok := status.FromError(err); ok {
		return err
	}
	return status.Error(codes.Internal, "EMPLOYEE_SERVICE_UNAVAILABLE")
}
