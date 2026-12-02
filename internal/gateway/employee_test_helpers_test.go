package gateway

import (
	"context"
	"strings"
	"time"
)

type testEmployeeIdentity struct{}

func (testEmployeeIdentity) Setup(
	context.Context,
	EmployeeSetupInput,
) (EmployeeSetupResult, error) {
	return EmployeeSetupResult{}, ErrEmployeeSetupInvalid
}

func (testEmployeeIdentity) Login(
	context.Context,
	EmployeeLoginInput,
) (EmployeeLoginResult, error) {
	return EmployeeLoginResult{}, ErrEmployeeUnauthenticated
}

func (testEmployeeIdentity) ResolveSession(
	_ context.Context,
	token string,
) (EmployeePrincipal, error) {
	employeeID, ok := strings.CutPrefix(token, "test:")
	if !ok || strings.TrimSpace(employeeID) == "" {
		return EmployeePrincipal{}, ErrEmployeeUnauthenticated
	}
	return EmployeePrincipal{
		EmployeeID:  employeeID,
		Username:    "test-" + employeeID,
		DisplayName: "测试员工",
		Roles:       []string{"RULE_REVIEWER"},
	}, nil
}

func (testEmployeeIdentity) Logout(context.Context, string) error {
	return nil
}

func (testEmployeeIdentity) ChangePassword(
	context.Context,
	string,
	string,
	string,
	string,
) error {
	return nil
}

func (testEmployeeIdentity) RegenerateRecoveryCodes(
	context.Context,
	string,
	string,
	string,
) ([]string, error) {
	return []string{"AAAAA-BBBBB"}, nil
}

func (testEmployeeIdentity) RotateTOTP(
	context.Context,
	string,
	string,
	string,
) (EmployeeTOTPRotationResult, error) {
	return EmployeeTOTPRotationResult{
		Employee: EmployeePrincipal{
			EmployeeID:  "employee-test",
			Username:    "employee-test",
			DisplayName: "测试员工",
		},
		TOTPSecret:    "JBSWY3DPEHPK3PXP",
		RecoveryCodes: []string{"AAAAA-BBBBB"},
	}, nil
}

func (testEmployeeIdentity) DisableDormant(
	context.Context,
	time.Time,
) ([]string, error) {
	return nil, nil
}

func attachTestEmployeeIdentity(service *Service) *Service {
	service.SetEmployeeIdentity(
		testEmployeeIdentity{},
		EmployeeAuthOptions{CookieSecure: false},
	)
	return service
}
