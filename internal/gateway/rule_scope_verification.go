package gateway

import (
	"encoding/json"
	"sort"
	"strings"
	"time"

	"github.com/choucisan/ai-gaokao-counselor/internal/algo/biz"
)

const ruleScopeAutoPolicyVersion = "scope-auto-v1"

const (
	ruleScopeLayerIdentity   = "IDENTITY"
	ruleScopeLayerApplicable = "APPLICABILITY"
	ruleScopeLayerObject     = "PROFESSIONAL_OBJECT"
	ruleScopeLayerBinding    = "PLAN_BINDING"

	ruleScopeStatusPassed      = "PASSED"
	ruleScopeStatusNeedsReview = "NEEDS_REVIEW"
	ruleScopeStatusBlocked     = "BLOCKED"
)

type RuleScopeVerificationLayer struct {
	Key          string `json:"key"`
	Label        string `json:"label"`
	Status       string `json:"status"`
	SourceType   string `json:"sourceType"`
	Summary      string `json:"summary"`
	EvidenceJSON string `json:"evidenceJson"`
}

type RuleScopeVerificationSignoff struct {
	Conclusion       string
	Notes            string
	ReviewedBy       string
	ReviewedAt       *time.Time
	DependencySHA256 string
}

type RuleScopeVerification struct {
	VerificationID         string
	PlanID                 string
	GroupKey               string
	RuleTemplateID         string
	RuleBindingID          string
	SourceSHA256           string
	ScopeSHA256            string
	ProfessionalObjectType string
	MachineStatus          string
	Layers                 []RuleScopeVerificationLayer
	EvidenceJSON           string
	BindingSnapshotJSON    string
	BindingSHA256          string
	DependencySHA256       string
	AutoPolicyVersion      string
	BlockingReason         string
	CandidateIDs           []string
	Signoff                *RuleScopeVerificationSignoff
}

type scopeMappingSummary struct {
	Status              string   `json:"status"`
	SourceMajorCount    int      `json:"source_major_count"`
	MatchedMajorCodes   []string `json:"matched_major_codes"`
	MissingMajorNames   []string `json:"missing_major_names"`
	AmbiguousMajorNames []string `json:"ambiguous_major_names"`
	AdapterVersion      string   `json:"adapter_version"`
	AdapterSHA256       string   `json:"adapter_sha256"`
	ExceptionClusters   []struct {
		ClusterID       string `json:"cluster_id"`
		Kind            string `json:"kind"`
		SourceMajorName string `json:"source_major_name"`
	} `json:"exception_clusters"`
}

func buildRuleScopeVerifications(
	plan RuleReviewPlan,
) ([]RuleScopeVerification, error) {
	groups := map[string]*RuleScopeVerification{}
	seen := map[string]bool{}
	for _, task := range plan.Tasks {
		if task.Lane != ruleReviewLaneException && task.Lane != ruleReviewLaneAuto {
			continue
		}
		for _, candidate := range task.Members {
			if seen[candidate.CandidateID] {
				continue
			}
			seen[candidate.CandidateID] = true
			verification := buildRuleScopeVerification(
				plan,
				task,
				candidate,
			)
			group, ok := groups[verification.GroupKey]
			if !ok {
				verificationCopy := verification
				verificationCopy.CandidateIDs = []string{candidate.CandidateID}
				groups[verification.GroupKey] = &verificationCopy
				continue
			}
			group.CandidateIDs = append(group.CandidateIDs, candidate.CandidateID)
		}
	}
	result := make([]RuleScopeVerification, 0, len(groups))
	for _, verification := range groups {
		sort.Strings(verification.CandidateIDs)
		result = append(result, *verification)
	}
	sort.Slice(result, func(i, j int) bool {
		return result[i].VerificationID < result[j].VerificationID
	})
	return result, nil
}

func buildRuleScopeVerification(
	plan RuleReviewPlan,
	task RuleReviewTask,
	candidate AdminCandidate,
) RuleScopeVerification {
	meta, _, parseErr := parseRuleReviewRule(candidate.NormalizedRuleJSON)
	var ruleScope biz.RuleScope
	scopeErr := json.Unmarshal(meta.Scope, &ruleScope)
	if parseErr != nil {
		scopeErr = parseErr
	}
	mapping := parseScopeMappingSummary(candidate.MappingSummaryJSON)
	objectType, objectLayer := buildProfessionalObjectLayer(
		ruleScope,
		candidate.ScopeContext,
		candidate.SourceText,
	)
	identityLayer := RuleScopeVerificationLayer{
		Key:        ruleScopeLayerIdentity,
		Label:      "学校与报考年",
		SourceType: "DOCUMENT_METADATA",
		Status:     ruleScopeStatusPassed,
		Summary:    "学校名称、内部学校 ID 和报考年可投影",
		EvidenceJSON: mustJSON(map[string]any{
			"university_id":    candidate.ScopeContextUniversityID(),
			"university_name":  candidate.ScopeContextUniversityName(),
			"school_id":        candidate.ScopeContextSchoolID(),
			"application_year": candidate.ScopeContextApplicationYear(),
		}),
	}
	if candidate.ScopeContext == nil ||
		candidate.ScopeContext.UniversityID <= 0 ||
		candidate.ScopeContext.ApplicationYear <= 0 ||
		strings.TrimSpace(candidate.ScopeContext.UniversityName) == "" {
		identityLayer.Status = ruleScopeStatusBlocked
		identityLayer.Summary = "无法从院校主表投影学校名称或报考年"
	}
	applicabilityLayer := RuleScopeVerificationLayer{
		Key:        ruleScopeLayerApplicable,
		Label:      "适用域",
		SourceType: "PROVINCE_ADAPTER",
		Status:     ruleScopeStatusPassed,
		Summary:    "省份、科类、批次与当前招生计划一致",
		EvidenceJSON: mustJSON(map[string]any{
			"province":         ruleScope.Province,
			"category":         ruleScope.Category,
			"batch":            ruleScope.Batch,
			"application_year": ruleScope.ApplicationYear,
		}),
	}
	if scopeErr != nil ||
		candidate.ScopeContext == nil ||
		!ruleScopeMatchesContext(ruleScope, candidate.ScopeContext) {
		applicabilityLayer.Status = ruleScopeStatusBlocked
		applicabilityLayer.Summary = "规则适用域缺失或与招生计划上下文不一致"
	}
	bindingLayer := RuleScopeVerificationLayer{
		Key:        ruleScopeLayerBinding,
		Label:      "招生计划绑定",
		SourceType: "ADMISSION_PLAN_BINDING",
		Status:     ruleScopeStatusPassed,
		Summary:    "专业组和专业代码可在当前 release 招生计划中唯一解析",
		EvidenceJSON: mustJSON(map[string]any{
			"adapter_version":       mapping.AdapterVersion,
			"adapter_sha256":        mapping.AdapterSHA256,
			"matched_major_codes":   mapping.MatchedMajorCodes,
			"missing_major_names":   mapping.MissingMajorNames,
			"ambiguous_major_names": mapping.AmbiguousMajorNames,
			"exception_clusters":    mapping.ExceptionClusters,
		}),
	}
	if candidate.ScopeContext == nil || len(candidate.ScopeContext.Majors) == 0 {
		bindingLayer.Status = ruleScopeStatusBlocked
		bindingLayer.Summary = "当前 release 没有可用的招生计划专业行"
	} else if len(mapping.MissingMajorNames) > 0 ||
		len(mapping.AmbiguousMajorNames) > 0 ||
		len(mapping.ExceptionClusters) > 0 {
		bindingLayer.Status = ruleScopeStatusNeedsReview
		bindingLayer.Summary = "存在缺失、歧义或异常簇，需要数据治理确认"
	}
	layers := []RuleScopeVerificationLayer{
		identityLayer,
		applicabilityLayer,
		objectLayer,
		bindingLayer,
	}
	machineStatus := combineRuleScopeLayerStatus(layers)
	blockingReason := ruleScopeBlockingReason(layers)
	if machineStatus == ruleScopeStatusPassed && highRiskScopeRule(meta.RuleType) {
		machineStatus = ruleScopeStatusNeedsReview
		blockingReason = "高风险规则范围必须人工复核"
	}
	sourceSHA := strings.TrimSpace(candidate.SourceSHA256)
	if len(sourceSHA) != 64 {
		sourceSHA = ruleReviewHash(candidate.SourceText)
	}
	scopeJSON := compactJSON(meta.Scope)
	scopeSHA := ruleReviewHash(scopeJSON)
	evidenceJSON := mustJSON(map[string]any{
		"source_text":       candidate.SourceText,
		"source_section":    candidate.SourceSection,
		"source_sha256":     sourceSHA,
		"scope":             json.RawMessage(scopeJSON),
		"mapping_summary":   json.RawMessage(nonEmptyJSON(candidate.MappingSummaryJSON)),
		"rule_template_id":  candidate.RuleTemplateID,
		"rule_binding_id":   candidate.RuleBindingID,
		"scope_context":     candidate.ScopeContext,
		"professional_type": objectType,
	})
	bindingSnapshot := mustJSON(map[string]any{
		"release_id":       plan.ReleaseID,
		"province":         ruleScope.Province,
		"application_year": ruleScope.ApplicationYear,
		"category":         ruleScope.Category,
		"batch":            ruleScope.Batch,
		"major_group":      ruleScope.MajorGroup,
		"major_codes":      ruleScope.MajorCodeSet(),
		"resolved_majors":  candidate.ScopeContextMajors(),
		"adapter_version":  mapping.AdapterVersion,
		"adapter_sha256":   mapping.AdapterSHA256,
		"mapping_summary":  json.RawMessage(nonEmptyJSON(candidate.MappingSummaryJSON)),
		"rule_template_id": candidate.RuleTemplateID,
		"rule_binding_id":  candidate.RuleBindingID,
	})
	bindingSHA := ruleReviewHash(bindingSnapshot)
	dependencySHA := ruleReviewHash(strings.Join([]string{
		plan.PlanSHA256,
		sourceSHA,
		scopeSHA,
		bindingSHA,
		strings.TrimSpace(candidate.RuleTemplateID),
		strings.TrimSpace(candidate.RuleBindingID),
		ruleScopeAutoPolicyVersion,
	}, "\x00"))
	verificationID := "scope_" + dependencySHA[:16]
	groupKey := dependencySHA
	return RuleScopeVerification{
		VerificationID:         verificationID,
		PlanID:                 plan.PlanID,
		GroupKey:               groupKey,
		RuleTemplateID:         candidate.RuleTemplateID,
		RuleBindingID:          candidate.RuleBindingID,
		SourceSHA256:           sourceSHA,
		ScopeSHA256:            scopeSHA,
		ProfessionalObjectType: objectType,
		MachineStatus:          machineStatus,
		Layers:                 layers,
		EvidenceJSON:           evidenceJSON,
		BindingSnapshotJSON:    bindingSnapshot,
		BindingSHA256:          bindingSHA,
		DependencySHA256:       dependencySHA,
		AutoPolicyVersion:      ruleScopeAutoPolicyVersion,
		BlockingReason:         blockingReason,
	}
}

func buildProfessionalObjectLayer(
	scope biz.RuleScope,
	context *AdminRuleScopeContext,
	sourceText string,
) (string, RuleScopeVerificationLayer) {
	group := strings.TrimSpace(scope.MajorGroup)
	codes := scope.MajorCodeSet()
	objectType := "ALL_CURRENT_PLAN_MAJORS"
	sourceType := "SEMANTIC_DEFAULT"
	summary := "原文未限定专业，按当前 release 全部专业核验"
	if scopeUsesProfessionalPronoun(sourceText) {
		objectType = "UNRESOLVED"
		sourceType = "SOURCE_TEXT"
		summary = "原文使用“本专业/该专业”等代词，专业指向未解析"
	}
	switch {
	case group != "" && len(codes) == 0:
		objectType = "MAJOR_GROUP"
		sourceType = "SOURCE_TEXT"
		summary = "规则限定到专业组 " + group
	case len(codes) > 0:
		objectType = "SPECIFIC_MAJORS"
		sourceType = "SOURCE_TEXT"
		summary = "规则限定到指定专业：" + strings.Join(codes, "、")
	}
	status := ruleScopeStatusPassed
	if objectType == "UNRESOLVED" {
		status = ruleScopeStatusNeedsReview
	}
	if context == nil || len(context.Majors) == 0 {
		status = ruleScopeStatusBlocked
		summary = "招生计划中找不到对应专业对象"
	} else if objectType == "SPECIFIC_MAJORS" {
		available := map[string]bool{}
		for _, major := range context.Majors {
			available[major.MajorCode] = true
		}
		for _, code := range codes {
			if !available[code] {
				status = ruleScopeStatusNeedsReview
				summary = "部分指定专业无法在当年计划中唯一解析"
				break
			}
		}
	}
	return objectType, RuleScopeVerificationLayer{
		Key:        ruleScopeLayerObject,
		Label:      "专业作用对象",
		Status:     status,
		SourceType: sourceType,
		Summary:    summary,
		EvidenceJSON: mustJSON(map[string]any{
			"professional_object_type": objectType,
			"major_group":              group,
			"major_codes":              codes,
			"selected_major_name":      contextSelectedMajor(context),
		}),
	}
}

func scopeUsesProfessionalPronoun(sourceText string) bool {
	for _, token := range []string{"本专业", "该专业", "上述专业"} {
		if strings.Contains(sourceText, token) {
			return true
		}
	}
	return false
}

func combineRuleScopeLayerStatus(
	layers []RuleScopeVerificationLayer,
) string {
	status := ruleScopeStatusPassed
	for _, layer := range layers {
		if layer.Status == ruleScopeStatusBlocked {
			return ruleScopeStatusBlocked
		}
		if layer.Status == ruleScopeStatusNeedsReview {
			status = ruleScopeStatusNeedsReview
		}
	}
	return status
}

func countScopeBlocked(verifications []RuleScopeVerification) int {
	count := 0
	for _, verification := range verifications {
		if verification.MachineStatus == ruleScopeStatusBlocked {
			count++
		}
	}
	return count
}

func ruleScopeBlockingReason(layers []RuleScopeVerificationLayer) string {
	reasons := []string{}
	for _, layer := range layers {
		if layer.Status == ruleScopeStatusPassed {
			continue
		}
		reasons = append(reasons, layer.Label+"："+layer.Summary)
	}
	return strings.Join(reasons, "；")
}

func highRiskScopeRule(ruleType string) bool {
	switch strings.ToUpper(strings.TrimSpace(ruleType)) {
	case "PHYSICAL_RESTRICTION", "GENDER_RESTRICTION", "OTHER_HARD":
		return true
	default:
		return false
	}
}

func parseScopeMappingSummary(raw string) scopeMappingSummary {
	var mapping scopeMappingSummary
	if strings.TrimSpace(raw) == "" {
		return mapping
	}
	_ = json.Unmarshal([]byte(raw), &mapping)
	return mapping
}

func nonEmptyJSON(raw string) string {
	if strings.TrimSpace(raw) == "" {
		return "{}"
	}
	return raw
}

func contextSelectedMajor(context *AdminRuleScopeContext) string {
	if context == nil {
		return ""
	}
	return context.SelectedMajor
}

func (candidate AdminCandidate) ScopeContextUniversityID() int64 {
	if candidate.ScopeContext == nil {
		return 0
	}
	return candidate.ScopeContext.UniversityID
}

func (candidate AdminCandidate) ScopeContextUniversityName() string {
	if candidate.ScopeContext == nil {
		return ""
	}
	return candidate.ScopeContext.UniversityName
}

func (candidate AdminCandidate) ScopeContextSchoolID() string {
	if candidate.ScopeContext == nil {
		return ""
	}
	return candidate.ScopeContext.SchoolID
}

func (candidate AdminCandidate) ScopeContextApplicationYear() int {
	if candidate.ScopeContext == nil {
		return 0
	}
	return candidate.ScopeContext.ApplicationYear
}

func (candidate AdminCandidate) ScopeContextMajors() []AdminRuleScopeMajor {
	if candidate.ScopeContext == nil {
		return []AdminRuleScopeMajor{}
	}
	return candidate.ScopeContext.Majors
}
