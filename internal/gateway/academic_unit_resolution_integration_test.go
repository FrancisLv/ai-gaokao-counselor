//go:build integration

package gateway

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"strings"
	"testing"

	"github.com/jackc/pgx/v5/pgxpool"
)

func TestPostgresAcademicUnitResolutionQueryExecutes(t *testing.T) {
	dsn := strings.TrimSpace(os.Getenv("GATEWAY_TEST_DSN"))
	if dsn == "" {
		t.Skip("GATEWAY_TEST_DSN 未设置")
	}
	ctx := context.Background()
	pool, err := pgxpool.New(ctx, dsn)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(pool.Close)
	var accountID string
	if err := pool.QueryRow(ctx, `
		SELECT employee.employee_id::text
		FROM employee_account employee
		JOIN employee_role role ON role.employee_id = employee.employee_id
		WHERE role.role = 'DATA_GOVERNANCE'
		  AND employee.status = 'ACTIVE'
		ORDER BY employee.employee_id
		LIMIT 1`,
	).Scan(&accountID); err != nil {
		t.Fatal(err)
	}
	admin, err := NewPostgresAdmin(pool)
	if err != nil {
		t.Fatal(err)
	}
	items, err := admin.ListAcademicUnitResolutions(
		ctx,
		accountID,
		AcademicUnitResolutionFilter{
			UniversityQuery: "__academic_unit_query_contract__",
			ApplicationYear: 2025,
			Limit:           100,
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	if len(items) != 0 {
		t.Fatalf("unexpected test resolutions = %#v", items)
	}
}

func TestPostgresAcademicUnitResolutionQueryScansCurrentData(t *testing.T) {
	dsn := strings.TrimSpace(os.Getenv("GATEWAY_TEST_DSN"))
	if dsn == "" {
		t.Skip("GATEWAY_TEST_DSN 未设置")
	}
	ctx := context.Background()
	pool, err := pgxpool.New(ctx, dsn)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(pool.Close)
	var accountID, universityName string
	var applicationYear int
	if err := pool.QueryRow(ctx, `
		SELECT employee.employee_id::text
		FROM employee_account employee
		JOIN employee_role role ON role.employee_id = employee.employee_id
		WHERE role.role = 'DATA_GOVERNANCE'
		  AND employee.status = 'ACTIVE'
		ORDER BY employee.employee_id
		LIMIT 1`,
	).Scan(&accountID); err != nil {
		t.Fatal(err)
	}
	if err := pool.QueryRow(ctx, `
		SELECT university.name, resolution.application_year
		FROM academic_unit_resolution resolution
		JOIN university ON university.id = resolution.university_id
		ORDER BY resolution.created_at DESC
		LIMIT 1`,
	).Scan(&universityName, &applicationYear); err != nil {
		t.Skipf("当前没有校内教学单位解析记录：%v", err)
	}
	admin, err := NewPostgresAdmin(pool)
	if err != nil {
		t.Fatal(err)
	}
	items, err := admin.ListAcademicUnitResolutions(
		ctx,
		accountID,
		AcademicUnitResolutionFilter{
			UniversityQuery: universityName,
			ApplicationYear: applicationYear,
			Limit:           200,
		},
	)
	if err != nil {
		t.Fatalf("查询当前校内教学单位记录失败：%v", err)
	}
	if len(items) == 0 {
		t.Fatalf("未返回 %s %d 年的校内教学单位记录", universityName, applicationYear)
	}
}

func TestPostgresAcademicUnitResolutionHTTPListsCurrentData(t *testing.T) {
	dsn := strings.TrimSpace(os.Getenv("GATEWAY_TEST_DSN"))
	if dsn == "" {
		t.Skip("GATEWAY_TEST_DSN 未设置")
	}
	ctx := context.Background()
	pool, err := pgxpool.New(ctx, dsn)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(pool.Close)

	var accountID, universityName string
	var applicationYear int
	if err := pool.QueryRow(ctx, `
		SELECT employee.employee_id::text
		FROM employee_account employee
		JOIN employee_role role ON role.employee_id = employee.employee_id
		WHERE role.role IN ('DATA_GOVERNANCE', 'RULE_REVIEWER')
		  AND employee.status = 'ACTIVE'
		ORDER BY employee.employee_id
		LIMIT 1`,
	).Scan(&accountID); err != nil {
		t.Fatal(err)
	}
	if err := pool.QueryRow(ctx, `
		SELECT university.name, resolution.application_year
		FROM academic_unit_resolution resolution
		JOIN university ON university.id = resolution.university_id
		ORDER BY resolution.created_at DESC
		LIMIT 1`,
	).Scan(&universityName, &applicationYear); err != nil {
		t.Skipf("当前没有校内教学单位解析记录：%v", err)
	}
	admin, err := NewPostgresAdmin(pool)
	if err != nil {
		t.Fatal(err)
	}
	service := attachTestEmployeeIdentity(newServiceWithIdentity(
		&fakeRunClient{},
		testIdentity{},
		AuthOptions{},
		&fakeAdminStore{roles: []string{"DATA_GOVERNANCE"}},
	))
	service.SetAcademicUnitResolutions(admin)
	service.SetCharterImports(&fakeCharterImportStore{})
	server := newGatewayKratosServer()
	registerGatewayRoutes(server, service)
	RegisterCharterAdminRoutes(server, service)
	ts := httptest.NewServer(server)
	t.Cleanup(ts.Close)

	query := url.Values{}
	query.Set("university_query", universityName)
	query.Set("application_year", fmt.Sprintf("%d", applicationYear))
	request, err := http.NewRequest(
		http.MethodGet,
		ts.URL+"/v1/admin/academic-unit-resolutions?"+query.Encode(),
		nil,
	)
	if err != nil {
		t.Fatal(err)
	}
	authenticateAdminRequest(request, accountID)
	response, err := http.DefaultClient.Do(request)
	if err != nil {
		t.Fatal(err)
	}
	defer response.Body.Close()
	if response.StatusCode != http.StatusOK {
		t.Fatalf("列表接口状态码 = %d，期望 200", response.StatusCode)
	}
	var payload struct {
		Items []AcademicUnitResolution `json:"items"`
	}
	if err := json.NewDecoder(response.Body).Decode(&payload); err != nil {
		t.Fatal(err)
	}
	if len(payload.Items) == 0 {
		t.Fatalf("列表接口未返回 %s %d 年的记录", universityName, applicationYear)
	}
}
