package llmgw

import (
	"regexp"
	"sort"
	"strconv"
	"strings"

	"google.golang.org/grpc/codes"
)

var residentIdentityPattern = regexp.MustCompile(
	`(?:^|[^0-9])[1-9][0-9]{5}(?:18|19|20)[0-9]{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12][0-9]|3[01])[0-9]{3}[0-9Xx](?:[^0-9Xx]|$)`,
)
var mobileNumberPattern = regexp.MustCompile(
	`(?:^|[^0-9])(?:\+?86[-\s]?)?1[3-9][0-9]{9}(?:[^0-9]|$)`,
)
var emailAddressPattern = regexp.MustCompile(
	`(?i)[A-Z0-9._%+\-]+@[A-Z0-9.\-]+\.[A-Z]{2,}`,
)
var secretPatterns = []*regexp.Regexp{
	regexp.MustCompile(`(?i)\b(?:sk|pk|api|token|secret)[-_][A-Z0-9_-]{8,}\b`),
	regexp.MustCompile(`(?i)\b(?:AKIA|ASIA)[A-Z0-9]{16}\b`),
	regexp.MustCompile(`(?i)\bBearer\s+[A-Z0-9._~+\-/]{16,}`),
	regexp.MustCompile(`(?i)\beyJ[A-Z0-9_-]{8,}\.[A-Z0-9_-]{8,}\.[A-Z0-9_-]{8,}`),
	regexp.MustCompile(`-----BEGIN [A-Z ]*PRIVATE KEY-----`),
}
var directIdentifierPatterns = append(
	[]*regexp.Regexp{
		residentIdentityPattern,
		mobileNumberPattern,
		emailAddressPattern,
	},
	secretPatterns...,
)
var publicDocumentPromptVariableKeys = map[string]struct{}{
	"application_year":        {},
	"candidate_plan":          {},
	"clause_contexts_json":    {},
	"context_text":            {},
	"document_type":           {},
	"extraction_skill":        {},
	"extraction_output":       {},
	"feedback_context":        {},
	"feedback_kind":           {},
	"original_candidate_json": {},
	"profile_fields":          {},
	"reason_label":            {},
	"review_note":             {},
	"school_name":             {},
	"section_path":            {},
	"source_text":             {},
	"units_json":              {},
	"validation_feedback":     {},
}
var publicDocumentBlockedPatterns = append(
	[]*regexp.Regexp{residentIdentityPattern},
	secretPatterns...,
)

var compactIdentifierSeparators = regexp.MustCompile(`[\s-]`)

var compactResidentIdentityPattern = regexp.MustCompile(
	`(?:^|[^0-9])[1-9][0-9]{5}(?:18|19|20)[0-9]{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12][0-9]|3[01])[0-9]{3}[0-9Xx](?:[^0-9Xx]|$)`,
)
var compactMobileNumberPattern = regexp.MustCompile(
	`(?:^|[^0-9])(?:86)?1[3-9][0-9]{9}(?:[^0-9]|$)`,
)

var sanitizedSensitiveConclusionPattern = regexp.MustCompile(
	`(?i)(?:色觉|辨色(?:力)?|视力|健康(?:状况|情况|限制)?|性别|户籍|学籍|体检(?:结果|结论)?)` +
		`(?:要求|条件|限制|核验|规则|结论|结果|适用性|状态){0,3}` +
		`\s*(?:为|是|[:：=])?\s*(?:结论|结果|状态)?\s*(?:为|是|[:：=])?\s*` +
		`(?:PASS|FAIL|UNKNOWN)`,
)

var rawSensitiveFactPatterns = []*regexp.Regexp{
	regexp.MustCompile(`(?i)(?:色盲|色弱|红绿色盲|红绿色弱|近视|远视|散光|失明|残疾|乙肝|心脏病|哮喘|过敏|怀孕|病史)`),
	regexp.MustCompile(`(?i)(?:裸眼|矫正)?视力\s*(?:为|是|[:：=])?\s*[0-9]+(?:\.[0-9]+)?`),
	regexp.MustCompile(`(?i)(?:色觉|辨色力)\s*(?:为|是|[:：=])?\s*(?:正常|异常)`),
	regexp.MustCompile(`(?i)(?:健康|体检)(?:状况|情况|结果|报告)?\s*(?:为|是|[:：=])\s*[^，,。；;\n]{1,40}`),
	regexp.MustCompile(`(?i)(?:性别|户籍|学籍)\s*(?:为|是|[:：=])\s*[^，,。；;\n]{1,40}`),
}

func rejectUnsafeInput(req governedRequest) error {
	values := make([]string, 0, len(req.Messages)+len(req.PromptVariables)+2)
	values = append(values, req.TraceID)
	for _, message := range req.Messages {
		values = append(values, message.Role, message.Content)
	}
	keys := make([]string, 0, len(req.PromptVariables))
	for key := range req.PromptVariables {
		keys = append(keys, key)
	}
	sort.Strings(keys)
	publicDocumentValues := []string{}
	for _, key := range keys {
		values = append(values, key)
		_, publicDocumentVariable :=
			publicDocumentPromptVariableKeys[key]
		if isPublicDocumentRole(req.Role) &&
			req.DataClassification == dataClassPublicData &&
			publicDocumentVariable {
			publicDocumentValues = append(
				publicDocumentValues,
				req.PromptVariables[key],
			)
			continue
		}
		values = append(values, req.PromptVariables[key])
	}
	unsafe := containsUnsafeStringValues(values)
	if isPublicDocumentRole(req.Role) &&
		req.DataClassification == dataClassPublicData {
		unsafe = unsafe || containsUnsafePublicDocumentStringValues(
			publicDocumentValues,
		)
	}
	if unsafe {
		return sensitiveInputNotAllowed()
	}
	return nil
}

func rejectUnsafeRenderedMessages(
	role string,
	dataClass string,
	messages []ProviderMessage,
) error {
	values := make([]string, 0, len(messages)*2)
	for _, message := range messages {
		if _, allowed := allowedRenderedMessageRoles[message.Role]; !allowed {
			return newStableError(
				codes.InvalidArgument, 400, ReasonRequestInvalid,
				"模板渲染后的消息角色不在协议白名单内",
			)
		}
		values = append(values, message.Role, message.Content)
	}
	unsafe := containsUnsafeStringValues(values)
	if isPublicDocumentRole(role) && dataClass == dataClassPublicData {
		unsafe = containsUnsafePublicDocumentStringValues(values)
	}
	if unsafe {
		return sensitiveInputNotAllowed()
	}
	return nil
}

func containsUnsafeStringValues(values []string) bool {
	for _, value := range values {
		candidates := []string{value}
		if decoded, ok := decodeJSONEscapedString(value); ok {
			candidates = append(candidates, decoded)
		}
		for _, candidate := range candidates {
			if containsDirectIdentifier(candidate) || containsRawSensitiveFact(candidate) {
				return true
			}
		}
	}
	return false
}

func containsUnsafePublicDocumentStringValues(values []string) bool {
	for _, value := range values {
		candidates := []string{value}
		if decoded, ok := decodeJSONEscapedString(value); ok {
			candidates = append(candidates, decoded)
		}
		for _, candidate := range candidates {
			for _, pattern := range publicDocumentBlockedPatterns {
				if pattern.MatchString(candidate) {
					return true
				}
			}
			compact := compactIdentifierSeparators.ReplaceAllString(
				candidate,
				"",
			)
			if compactResidentIdentityPattern.MatchString(compact) {
				return true
			}
		}
	}
	return false
}

func decodeJSONEscapedString(value string) (string, bool) {
	if !strings.Contains(value, `\u`) {
		return "", false
	}
	quoted := `"` + strings.ReplaceAll(value, `"`, `\"`) + `"`
	decoded, err := strconv.Unquote(quoted)
	if err != nil || decoded == value {
		return "", false
	}
	return decoded, true
}

func containsDirectIdentifier(value string) bool {
	for _, pattern := range directIdentifierPatterns {
		if pattern.MatchString(value) {
			return true
		}
	}
	compact := compactIdentifierSeparators.ReplaceAllString(value, "")
	if compactResidentIdentityPattern.MatchString(compact) ||
		compactMobileNumberPattern.MatchString(compact) {
		return true
	}
	return false
}

func containsRawSensitiveFact(value string) bool {
	withoutConclusions := sanitizedSensitiveConclusionPattern.ReplaceAllString(value, " ")
	for _, pattern := range rawSensitiveFactPatterns {
		if pattern.MatchString(withoutConclusions) {
			return true
		}
	}
	return false
}

func containsUnsafeProviderOutput(
	role string,
	dataClass string,
	result providerResult,
) bool {
	values := []string{
		result.Content,
		result.ProviderRequestID,
		result.FinishReason,
	}
	if isPublicDocumentRole(role) && dataClass == dataClassPublicData {
		return containsUnsafePublicDocumentStringValues(values) ||
			containsUnsafePublicDocumentStructuredValue(
				result.StructuredOutput,
			)
	}
	if containsUnsafeStringValues(values) {
		return true
	}
	return containsUnsafeStructuredValue(result.StructuredOutput)
}

func isPublicDocumentRole(role string) bool {
	return role == "rule_extract" ||
		role == "rule_prefilter" ||
		role == "rule_audit" ||
		role == "rule_binding_suggest"
}

func containsUnsafePublicDocumentStructuredValue(value any) bool {
	switch typed := value.(type) {
	case string:
		return containsUnsafePublicDocumentStringValues([]string{typed})
	case []any:
		for _, item := range typed {
			if containsUnsafePublicDocumentStructuredValue(item) {
				return true
			}
		}
	case map[string]any:
		for key, item := range typed {
			if containsUnsafePublicDocumentStringValues(
				[]string{key},
			) || containsUnsafePublicDocumentStructuredValue(item) {
				return true
			}
		}
	}
	return false
}

func containsUnsafeStructuredValue(value any) bool {
	switch typed := value.(type) {
	case string:
		return containsDirectIdentifier(typed) || containsRawSensitiveFact(typed)
	case []any:
		for _, item := range typed {
			if containsUnsafeStructuredValue(item) {
				return true
			}
		}
	case map[string]any:
		for key, item := range typed {
			if containsDirectIdentifier(key) || containsRawSensitiveFact(key) ||
				containsUnsafeStructuredValue(item) {
				return true
			}
		}
	}
	return false
}
