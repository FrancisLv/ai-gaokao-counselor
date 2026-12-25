package llmgw

import "testing"

func TestProfileIntakeRejectsSensitiveTextAndPromptVariables(t *testing.T) {
	for _, text := range []string{"我色弱，580 分", "体检结果：异常", "身份证 11010519491231002X", "sk-intake-test-key-only"} {
		t.Run(text, func(t *testing.T) {
			req := governedRequest{Role: "profile", DataClassification: dataClassPrincipalData,
				Messages: []ProviderMessage{{Role: "user", Content: text}}}
			if rejectUnsafeInput(req) == nil {
				t.Fatal("敏感采集文本未拦截")
			}
			req.Messages = nil
			req.PromptVariables = map[string]string{"pending_questions": text}
			if rejectUnsafeInput(req) == nil {
				t.Fatal("补问上下文中的敏感信息未拦截")
			}
		})
	}
	if err := rejectUnsafeInput(governedRequest{Role: "profile", DataClassification: dataClassPrincipalData,
		Messages: []ProviderMessage{{Role: "user", Content: "湖南物理类 580 分，物化生，喜欢计算机"}}}); err != nil {
		t.Fatalf("普通采集文本被误拦截: %v", err)
	}
}

func TestRuleExtractAllowsPublicPolicyFactsButRejectsIdentifiers(t *testing.T) {
	sourceText := "色觉异常考生不得报考临床医学。招生咨询电话：" +
		"010-12345678，邮箱：admissions@example.edu.cn。"
	allowed := governedRequest{
		Role:               "rule_extract",
		DataClassification: dataClassPublicData,
		Messages: []ProviderMessage{{
			Role:    "user",
			Content: "抽取这段官方招生材料中的资格要求。",
		}},
		PromptVariables: map[string]string{
			"source_text": sourceText,
		},
		TraceID: "trace-rule-extract",
	}
	if err := rejectUnsafeInput(allowed); err != nil {
		t.Fatalf("公开章程中的政策限制和招生联系方式被拒绝: %v", err)
	}
	audit := allowed
	audit.Role = "rule_audit"
	audit.TraceID = "trace-rule-audit"
	audit.PromptVariables = map[string]string{
		"source_text": sourceText,
		"extraction_output": `{"expression":{"field":"physical_exam.color_vision",` +
			`"value":"COLOR_WEAK"}}`,
	}
	if err := rejectUnsafeInput(audit); err != nil {
		t.Fatalf("公开章程遗漏审计被拒绝: %v", err)
	}

	residentID := allowed
	residentID.PromptVariables = map[string]string{
		"source_text": "身份证 11010519491231002X",
	}
	if err := rejectUnsafeInput(residentID); err == nil {
		t.Fatal("rule_extract 仍应拒绝居民身份证号")
	}

	personalFact := allowed
	personalFact.PromptVariables = map[string]string{
		"source_text":    "普通招生章程",
		"candidate_name": "考生色弱",
	}
	if err := rejectUnsafeInput(personalFact); err == nil {
		t.Fatal("非公开来源字段中的敏感个人事实仍应拒绝")
	}
}

func TestRuleRolesAllowPolicyFactsInPublicDocumentPromptVariables(t *testing.T) {
	request := governedRequest{
		Role:               "rule_extract",
		DataClassification: dataClassPublicData,
		Messages: []ProviderMessage{{
			Role:    "user",
			Content: "抽取这段官方招生材料中的资格要求。",
		}},
		PromptVariables: map[string]string{
			"source_text":    "本条规定新生入学后的复查程序。",
			"context_text":   "色觉异常考生不得报考相关专业。",
			"candidate_plan": "物理类|本科批|01|080901|计算机科学与技术|色盲色弱限报",
			"units_json":     `[{"unit_id":"rsu_1","text":"色盲考生不得报考计算机科学与技术。"}]`,
			"clause_contexts_json": `[{"context_id":"rcc_1","text":` +
				`"十三、联系方式：咨询电话 0731-88872222，邮箱 admissions@example.edu.cn。"}]`,
			"feedback_context":    "审核员反馈：漏掉了色弱限制。",
			"validation_feedback": "字段提示：色觉异常必须在 inherits_from 中包含“同”等原文承接词。",
		},
		TraceID: "trace-rule-extract-context",
	}
	if err := rejectUnsafeInput(request); err != nil {
		t.Fatalf("公开章程的上下文和计划备注被拒绝: %v", err)
	}

	request.Role = "rule_audit"
	if err := rejectUnsafeInput(request); err != nil {
		t.Fatalf("公开章程遗漏审计的上下文被拒绝: %v", err)
	}

	request.PromptVariables["context_text"] = "身份证 11010519491231002X"
	if err := rejectUnsafeInput(request); err == nil {
		t.Fatal("公开材料上下文仍应拒绝居民身份证号")
	}

	request.PromptVariables["context_text"] = "普通招生章程"
	request.PromptVariables["units_json"] = `[{"unit_id":"rsu_1","text":"身份证 11010519491231002X"}]`
	if err := rejectUnsafeInput(request); err == nil {
		t.Fatal("公开材料规则单元仍应拒绝居民身份证号")
	}

	request.PromptVariables["units_json"] = `[]`
	request.PromptVariables["clause_contexts_json"] = `[{"context_id":"rcc_1",` +
		`"text":"十三、联系方式：咨询邮箱 admissions@example.edu.cn。"}]`
	if err := rejectUnsafeInput(request); err != nil {
		t.Fatalf("公开章程完整条款上下文中的招生联系方式被拒绝: %v", err)
	}
	request.PromptVariables["clause_contexts_json"] = `[{"context_id":"rcc_1",` +
		`"text":"身份证 11010519491231002X"}]`
	if err := rejectUnsafeInput(request); err == nil {
		t.Fatal("公开章程完整条款上下文仍应拒绝居民身份证号")
	}
}

func TestRulePrefilterAllowsPublicCharterFactsButRejectsIdentifiers(
	t *testing.T,
) {
	request := governedRequest{
		Role:               "rule_prefilter",
		DataClassification: dataClassPublicData,
		Messages: []ProviderMessage{{
			Role:    "user",
			Content: "判断来源单元是否需要主模型抽取资格规则。",
		}},
		PromptVariables: map[string]string{
			"school_name":      "东北大学",
			"application_year": "2025",
			"units_json": `[{"unit_id":"rsu_1",` +
				`"text":"色盲、色弱考生不得报考相关专业。"}]`,
			"clause_contexts_json": `[{"context_id":"rcc_1",` +
				`"text":"十三、联系方式：咨询电话 0731-88872222。"}]`,
		},
		TraceID: "trace-rule-prefilter",
	}
	if err := rejectUnsafeInput(request); err != nil {
		t.Fatalf("预筛公开章程政策事实被拒绝: %v", err)
	}

	request.PromptVariables["units_json"] = `[{"unit_id":"rsu_1",` +
		`"text":"身份证 11010519491231002X"}]`
	if err := rejectUnsafeInput(request); err == nil {
		t.Fatal("rule_prefilter 仍应拒绝居民身份证号")
	}
	request.PromptVariables["units_json"] = `[]`
	request.PromptVariables["clause_contexts_json"] = `[{"context_id":"rcc_1",` +
		`"text":"十三、联系方式：咨询邮箱 admissions@example.edu.cn。"}]`
	if err := rejectUnsafeInput(request); err != nil {
		t.Fatalf("rule_prefilter 完整条款上下文中的招生联系方式被拒绝: %v", err)
	}
	request.PromptVariables["clause_contexts_json"] = `[{"context_id":"rcc_1",` +
		`"text":"身份证 11010519491231002X"}]`
	if err := rejectUnsafeInput(request); err == nil {
		t.Fatal("rule_prefilter 完整条款上下文仍应拒绝居民身份证号")
	}
}

func TestRuleExtractRenderedMessagesUsePublicDocumentPolicy(t *testing.T) {
	messages := []ProviderMessage{
		{
			Role: "system",
			Content: "你是招生资格规则抽取器。" +
				"色盲、色弱和视力要求只按原文提取。",
		},
		{
			Role: "user",
			Content: "招生办电话 010-12345678，" +
				"咨询邮箱 admissions@example.edu.cn。",
		},
	}
	if err := rejectUnsafeRenderedMessages(
		"rule_extract",
		dataClassPublicData,
		messages,
	); err != nil {
		t.Fatalf("公开章程渲染消息被拒绝: %v", err)
	}
	if err := rejectUnsafeRenderedMessages(
		"rule_audit",
		dataClassPublicData,
		messages,
	); err != nil {
		t.Fatalf("公开章程遗漏审计渲染消息被拒绝: %v", err)
	}
	if err := rejectUnsafeRenderedMessages(
		"rule_binding_suggest",
		dataClassPublicData,
		messages,
	); err != nil {
		t.Fatalf("公开专业映射建议渲染消息被拒绝: %v", err)
	}
	if err := rejectUnsafeRenderedMessages(
		"report",
		dataClassPublicData,
		messages,
	); err == nil {
		t.Fatal("非规则材料角色不应获得公开材料的敏感词例外")
	}
}

func TestRuleExtractAllowsPolicyTermsInStructuredOutput(t *testing.T) {
	result := providerResult{
		Content: `{"clause_classification":"HARD_REQUIREMENT"}`,
		StructuredOutput: map[string]any{
			"reason_code": "COLOR_VISION_RESTRICTION",
			"review_note": "原文提到色盲、色弱和视力要求",
		},
		FinishReason: "STOP",
	}
	if containsUnsafeProviderOutput(
		"rule_extract",
		dataClassPublicData,
		result,
	) {
		t.Fatal("公开规则抽取输出不应因政策敏感词被拒绝")
	}
	if containsUnsafeProviderOutput(
		"rule_audit",
		dataClassPublicData,
		result,
	) {
		t.Fatal("公开规则审计输出不应因政策敏感词被拒绝")
	}
	if !containsUnsafeProviderOutput(
		"report",
		dataClassPublicData,
		result,
	) {
		t.Fatal("其他角色仍应拒绝原始敏感事实")
	}

	result.Content = "身份证 11010519491231002X"
	if !containsUnsafeProviderOutput(
		"rule_extract",
		dataClassPublicData,
		result,
	) {
		t.Fatal("rule_extract 输出仍应拒绝居民身份证号")
	}
}
