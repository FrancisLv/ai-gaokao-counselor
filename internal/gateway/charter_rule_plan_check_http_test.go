package gateway

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"
)

type fakeCharterRulePlanCheckStore struct {
	input CharterRulePlanCheckInput
}

func (f *fakeCharterRulePlanCheckStore) ResolveCharterRulePlanCheckContext(
	_ context.Context,
	_ string,
	input CharterRulePlanCheckInput,
) (CharterRulePlanCheckContext, error) {
	f.input = input
	return CharterRulePlanCheckContext{
		RuleSetID:  input.RuleSetID,
		TemplateID: input.TemplateID,
		MajorNames: []string{"交通运输", "交通工程"},
	}, nil
}

func TestCharterRulePlanCheckHTTPResolvesSourceMajors(t *testing.T) {
	store := &fakeCharterRulePlanCheckStore{}
	service := attachTestEmployeeIdentity(newServiceWithIdentity(
		&fakeRunClient{},
		testIdentity{},
		AuthOptions{},
		&fakeAdminStore{roles: []string{"RULE_REVIEWER"}},
	))
	service.SetCharterImports(&fakeCharterImportStore{})
	service.SetCharterRulePlanCheck(store)
	server := newGatewayKratosServer()
	registerGatewayRoutes(server, service)
	RegisterCharterAdminRoutes(server, service)
	ts := httptest.NewServer(server)
	t.Cleanup(ts.Close)

	request, err := http.NewRequest(
		http.MethodGet,
		ts.URL+"/v1/admin/charter-rule-plan-check-context?rule_set_id=rule-set-1&template_id=template-1&province=%E6%B9%96%E5%8D%97&category=%E7%89%A9%E7%90%86%E7%B1%BB&batch=%E6%9C%AC%E7%A7%91%E6%89%B9",
		nil,
	)
	if err != nil {
		t.Fatal(err)
	}
	authenticateAdminRequest(request, "reviewer-1")
	response, err := http.DefaultClient.Do(request)
	if err != nil {
		t.Fatal(err)
	}
	defer response.Body.Close()
	if response.StatusCode != http.StatusOK {
		t.Fatalf("status = %d", response.StatusCode)
	}
	var payload CharterRulePlanCheckContext
	if err := json.NewDecoder(response.Body).Decode(&payload); err != nil {
		t.Fatal(err)
	}
	if len(payload.MajorNames) != 2 ||
		payload.MajorNames[0] != "交通运输" ||
		payload.MajorNames[1] != "交通工程" {
		t.Fatalf("payload = %#v", payload)
	}
	if store.input.RuleSetID != "rule-set-1" ||
		store.input.TemplateID != "template-1" ||
		store.input.Province != "湖南" ||
		store.input.Category != "物理类" ||
		store.input.Batch != "本科批" {
		t.Fatalf("input = %#v", store.input)
	}
}
