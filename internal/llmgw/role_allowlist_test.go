package llmgw

import "testing"

func TestReportExplainRoleIsAllowed(t *testing.T) {
	if _, ok := allowedM5aRoles["report_explain"]; !ok {
		t.Fatal("report_explain 角色未纳入 LLM Gateway 白名单")
	}
}
