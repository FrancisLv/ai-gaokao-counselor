//go:build integration

package gateway

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"testing"

	"github.com/jackc/pgx/v5/pgxpool"
)

func TestPostgresNationalMajorCatalogReturnsVersionsAndOrderedMembers(
	t *testing.T,
) {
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
		WHERE role.role IN ('DATA_GOVERNANCE', 'RULE_REVIEWER')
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
	catalog, err := admin.GetNationalMajorCatalog(ctx, accountID, "")
	if err != nil {
		t.Fatal(err)
	}
	if len(catalog.Versions) == 0 {
		t.Skip("当前数据库没有国家专业目录版本")
	}
	if catalog.CatalogVersion != catalog.Versions[0].CatalogVersion {
		t.Fatalf(
			"default version = %q, want %q",
			catalog.CatalogVersion,
			catalog.Versions[0].CatalogVersion,
		)
	}
	for _, version := range catalog.Versions {
		view, err := admin.GetNationalMajorCatalog(
			ctx,
			accountID,
			version.CatalogVersion,
		)
		if err != nil {
			t.Fatal(err)
		}
		if len(view.Classes) != version.ClassCount {
			t.Fatalf(
				"%s classes = %d, want %d",
				version.CatalogVersion,
				len(view.Classes),
				version.ClassCount,
			)
		}
		majorCount := 0
		for _, classItem := range view.Classes {
			majorCount += classItem.MajorCount
		}
		if majorCount != version.MajorCount {
			t.Fatalf(
				"%s majors = %d, want %d",
				version.CatalogVersion,
				majorCount,
				version.MajorCount,
			)
		}
		if version.CatalogVersion ==
			"cn-undergraduate-2025-full-v1" {
			if version.ClassCount != 93 ||
				version.MajorCount != 845 ||
				version.BasicMajorCount != 319 ||
				version.SpecialMajorCount != 372 ||
				version.StateControlledMajorCount != 154 {
				t.Fatalf("full catalog counts = %#v", version)
			}
		}
	}
}

func TestPostgresNationalMajorCatalogHTTPReturnsCurrentData(
	t *testing.T,
) {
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
		WHERE role.role IN ('DATA_GOVERNANCE', 'RULE_REVIEWER')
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
	expected, err := admin.GetNationalMajorCatalog(ctx, accountID, "")
	if err != nil {
		t.Fatal(err)
	}
	if len(expected.Versions) == 0 {
		t.Skip("当前数据库没有国家专业目录版本")
	}
	service := attachTestEmployeeIdentity(newServiceWithIdentity(
		&fakeRunClient{},
		testIdentity{},
		AuthOptions{},
		&fakeAdminStore{roles: []string{"RULE_REVIEWER"}},
	))
	service.SetNationalMajorCatalogs(admin)
	service.SetCharterImports(&fakeCharterImportStore{})
	server := newGatewayKratosServer()
	registerGatewayRoutes(server, service)
	RegisterCharterAdminRoutes(server, service)
	ts := httptest.NewServer(server)
	t.Cleanup(ts.Close)

	request, err := http.NewRequest(
		http.MethodGet,
		ts.URL+"/v1/admin/major-catalogs",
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
	var payload NationalMajorCatalogView
	if err := json.NewDecoder(response.Body).Decode(&payload); err != nil {
		t.Fatal(err)
	}
	if payload.CatalogVersion != expected.CatalogVersion ||
		len(payload.Classes) != len(expected.Classes) {
		t.Fatalf(
			"HTTP catalog version=%q classes=%d, want version=%q classes=%d",
			payload.CatalogVersion,
			len(payload.Classes),
			expected.CatalogVersion,
			len(expected.Classes),
		)
	}
}
