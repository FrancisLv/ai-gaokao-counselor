package llmgw

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"math"
	"regexp"
	"sort"
	"strings"

	jsonschema "github.com/google/jsonschema-go/jsonschema"
	"github.com/jackc/pgx/v5"
	"google.golang.org/grpc/codes"

	llmgwdb "github.com/choucisan/ai-gaokao-counselor/internal/llmgw/dbgen"
)

type responseSchema struct {
	key      string
	version  string
	digest   string
	document []byte
	compiled *jsonschema.Resolved
}

func (s *Service) loadResponseSchema(
	ctx context.Context,
	req governedRequest,
	route routeConfig,
) (*responseSchema, error) {
	key := strings.TrimSpace(req.SchemaKey)
	version := strings.TrimSpace(req.SchemaVersion)
	rawSupplied := strings.TrimSpace(req.RawSchema) != ""
	referenceSupplied := key != "" || version != ""
	if !route.requiresResponseSchema && !referenceSupplied && !rawSupplied {
		return nil, nil
	}
	if key == "" || version == "" {
		return nil, newStableError(
			codes.InvalidArgument, 400, ReasonSchemaNotAllowed,
			"结构化调用必须引用已注册的 response schema key/version",
		)
	}

	row, err := s.queries.GetResponseSchema(ctx, llmgwdb.GetResponseSchemaParams{
		ReleaseID:             req.ReleaseID,
		ResponseSchemaKey:     key,
		ResponseSchemaVersion: version,
	})
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, responseSchemaNotAllowed()
	}
	if err != nil {
		return nil, newStableError(codes.Internal, 500, "INTERNAL", "读取 response schema 失败")
	}
	if row.Status != "ACTIVE" {
		return nil, responseSchemaNotAllowed()
	}
	schema := responseSchema{
		key:      row.ResponseSchemaKey,
		version:  row.ResponseSchemaVersion,
		digest:   row.SchemaSha256,
		document: []byte(row.SchemaDocument),
	}

	var definition jsonschema.Schema
	if err := json.Unmarshal(schema.document, &definition); err != nil {
		return nil, responseSchemaNotAllowed()
	}
	compiled, err := definition.Resolve(nil)
	if err != nil {
		return nil, responseSchemaNotAllowed()
	}
	schema.compiled = compiled
	return &schema, nil
}

func responseSchemaNotAllowed() error {
	return newStableError(
		codes.InvalidArgument, 400, ReasonSchemaNotAllowed,
		"response schema 未注册、已撤销、版本不受支持或内容不可解析",
	)
}

func validateStructuredOutput(schema *responseSchema, content string) (map[string]any, error) {
	decoder := json.NewDecoder(strings.NewReader(content))
	var output map[string]any
	if err := decoder.Decode(&output); err != nil {
		return nil, err
	}
	var trailing any
	if err := decoder.Decode(&trailing); err == nil {
		return nil, errors.New("multiple JSON values")
	} else if !errors.Is(err, io.EOF) {
		return nil, err
	}
	if err := schema.compiled.Validate(output); err != nil {
		path, keyword := locateSchemaFailure(
			schema.compiled.Schema(),
			schema.compiled.Schema(),
			output,
			"$",
			0,
		)
		return nil, &schemaValidationError{
			cause:          err,
			invalidUnitIDs: invalidSchemaUnitIDs(schema, output),
			path:           path,
			keyword:        keyword,
		}
	}
	return output, nil
}

type schemaValidationError struct {
	cause          error
	invalidUnitIDs []string
	path           string
	keyword        string
}

func (e *schemaValidationError) Error() string {
	return e.cause.Error()
}

func (e *schemaValidationError) Unwrap() error {
	return e.cause
}

func structuredOutputTruncated(
	prepared *preparedCall,
	result providerResult,
	validationErr error,
) bool {
	switch strings.ToLower(strings.TrimSpace(result.FinishReason)) {
	case "length", "max_tokens", "max_output_tokens":
		return true
	}
	maxOutputTokens := prepared.providerRequest.MaxOutputTokens
	if validationErr != nil &&
		maxOutputTokens > 0 &&
		result.OutputTokens >= int64(maxOutputTokens) {
		return true
	}
	return isIncompleteJSONError(validationErr)
}

func isIncompleteJSONError(err error) bool {
	if err == nil {
		return false
	}
	if errors.Is(err, io.EOF) || errors.Is(err, io.ErrUnexpectedEOF) {
		return true
	}
	var syntaxError *json.SyntaxError
	if errors.As(err, &syntaxError) {
		lower := strings.ToLower(syntaxError.Error())
		return strings.Contains(lower, "unexpected end") ||
			strings.Contains(lower, "unexpected eof")
	}
	return false
}

func safeParseErrorKind(err error) string {
	if err == nil {
		return ""
	}
	if isIncompleteJSONError(err) {
		return "unexpected_eof"
	}
	var syntaxError *json.SyntaxError
	if errors.As(err, &syntaxError) {
		return fmt.Sprintf("syntax_error_at_%d", syntaxError.Offset)
	}
	var validationError *schemaValidationError
	if errors.As(err, &validationError) {
		return "schema_validation"
	}
	return "invalid_json"
}

func safeSchemaErrorDetail(err error) string {
	if err == nil {
		return ""
	}
	var validationError *schemaValidationError
	if errors.As(err, &validationError) {
		path := validationError.path
		if path == "" {
			path = "$"
		}
		keyword := validationError.keyword
		if keyword == "" {
			keyword = "schema"
		}
		detail := fmt.Sprintf(
			"schema_validation: path=%s; issue=%s",
			path,
			keyword,
		)
		if len(validationError.invalidUnitIDs) > 0 {
			detail += "; invalid_unit_ids=" +
				strings.Join(validationError.invalidUnitIDs, ",")
		}
		return detail
	}
	if isIncompleteJSONError(err) {
		return "json_decode: unexpected_eof"
	}
	var syntaxError *json.SyntaxError
	if errors.As(err, &syntaxError) {
		return fmt.Sprintf(
			"json_decode: syntax_error_at_%d",
			syntaxError.Offset,
		)
	}
	return "json_decode: invalid_json"
}

func schemaFailureMessageSuffix(err error) string {
	if err == nil {
		return ""
	}
	var validationError *schemaValidationError
	if errors.As(err, &validationError) {
		path := validationError.path
		if path == "" {
			path = "$"
		}
		keyword := validationError.keyword
		if keyword == "" {
			keyword = "schema"
		}
		return fmt.Sprintf(
			"validation_path=%s; issue=%s",
			path,
			keyword,
		)
	}
	if isIncompleteJSONError(err) {
		return "issue=unexpected_eof"
	}
	var syntaxError *json.SyntaxError
	if errors.As(err, &syntaxError) {
		return fmt.Sprintf(
			"issue=json_syntax_error; offset=%d",
			syntaxError.Offset,
		)
	}
	return "issue=invalid_json"
}

func locateSchemaFailure(
	root *jsonschema.Schema,
	current *jsonschema.Schema,
	value any,
	path string,
	depth int,
) (string, string) {
	if current == nil || depth > 64 {
		return path, "schema"
	}
	current = resolveSchemaReference(root, current)
	if current == nil {
		return path, "schema"
	}
	if current.Ref != "" && !hasLocalDefinition(root, current.Ref) {
		return path, "ref"
	}
	switch typed := value.(type) {
	case map[string]any:
		for _, required := range current.Required {
			if _, exists := typed[required]; !exists {
				return path + "." + required, "required"
			}
		}
		if current.AdditionalProperties != nil {
			keys := make([]string, 0, len(typed))
			for key := range typed {
				if _, declared := current.Properties[key]; !declared {
					keys = append(keys, key)
				}
			}
			sort.Strings(keys)
			for _, key := range keys {
				if !validatesSubschema(
					root,
					current.AdditionalProperties,
					typed[key],
				) {
					return path + "." + key, "additionalProperties"
				}
			}
		}
		keys := make([]string, 0, len(current.Properties))
		for key := range current.Properties {
			if _, exists := typed[key]; exists {
				keys = append(keys, key)
			}
		}
		sort.Strings(keys)
		for _, key := range keys {
			propertySchema := current.Properties[key]
			if validatesSubschema(root, propertySchema, typed[key]) {
				continue
			}
			return locateSchemaFailure(
				root,
				propertySchema,
				typed[key],
				path+"."+key,
				depth+1,
			)
		}
		if len(current.OneOf) > 0 {
			return path, "oneOf"
		}
		if len(current.AnyOf) > 0 {
			return path, "anyOf"
		}
		if len(current.AllOf) > 0 {
			return path, "allOf"
		}
		return path, "object_constraint"
	case []any:
		if current.MinItems != nil && len(typed) < *current.MinItems {
			return path, "minItems"
		}
		if current.MaxItems != nil && len(typed) > *current.MaxItems {
			return path, "maxItems"
		}
		if current.UniqueItems && hasDuplicateJSONValues(typed) {
			return path, "uniqueItems"
		}
		if current.Items != nil {
			for index, item := range typed {
				if validatesSubschema(root, current.Items, item) {
					continue
				}
				return locateSchemaFailure(
					root,
					current.Items,
					item,
					fmt.Sprintf("%s[%d]", path, index),
					depth+1,
				)
			}
		}
		return path, "array_constraint"
	default:
		switch {
		case !matchesSchemaType(typed, current):
			return path, "type"
		case len(current.Enum) > 0:
			return path, "enum"
		case current.Const != nil:
			return path, "const"
		case current.MinLength != nil || current.MaxLength != nil:
			return path, "length"
		case current.Pattern != "":
			return path, "pattern"
		case current.Minimum != nil ||
			current.Maximum != nil ||
			current.ExclusiveMinimum != nil ||
			current.ExclusiveMaximum != nil:
			return path, "range"
		default:
			return path, "value_constraint"
		}
	}
}

func matchesSchemaType(value any, schema *jsonschema.Schema) bool {
	if schema.Type == "" && len(schema.Types) == 0 {
		return true
	}
	actual := ""
	switch value.(type) {
	case nil:
		actual = "null"
	case bool:
		actual = "boolean"
	case float64:
		actual = "number"
	case string:
		actual = "string"
	case []any:
		actual = "array"
	case map[string]any:
		actual = "object"
	}
	matches := func(wanted string) bool {
		if actual == wanted {
			return true
		}
		if actual != "number" || wanted != "integer" {
			return false
		}
		number, ok := value.(float64)
		return ok && math.Trunc(number) == number
	}
	if schema.Type != "" {
		return matches(schema.Type)
	}
	for _, wanted := range schema.Types {
		if matches(wanted) {
			return true
		}
	}
	return false
}

func resolveSchemaReference(
	root *jsonschema.Schema,
	current *jsonschema.Schema,
) *jsonschema.Schema {
	for current != nil && current.Ref != "" {
		switch {
		case strings.HasPrefix(current.Ref, "#/$defs/"):
			name := strings.TrimPrefix(current.Ref, "#/$defs/")
			current = root.Defs[name]
		case strings.HasPrefix(current.Ref, "#/definitions/"):
			name := strings.TrimPrefix(current.Ref, "#/definitions/")
			current = root.Definitions[name]
		default:
			return current
		}
	}
	return current
}

func hasLocalDefinition(root *jsonschema.Schema, ref string) bool {
	switch {
	case strings.HasPrefix(ref, "#/$defs/"):
		_, ok := root.Defs[strings.TrimPrefix(ref, "#/$defs/")]
		return ok
	case strings.HasPrefix(ref, "#/definitions/"):
		_, ok := root.Definitions[strings.TrimPrefix(ref, "#/definitions/")]
		return ok
	default:
		return false
	}
}

func validatesSubschema(
	root *jsonschema.Schema,
	schema *jsonschema.Schema,
	value any,
) bool {
	if schema == nil {
		return true
	}
	candidate := *resolveSchemaReference(root, schema)
	if candidate.Defs == nil {
		candidate.Defs = root.Defs
	}
	if candidate.Definitions == nil {
		candidate.Definitions = root.Definitions
	}
	resolved, err := candidate.Resolve(nil)
	if err != nil {
		return false
	}
	return resolved.Validate(value) == nil
}

func hasDuplicateJSONValues(values []any) bool {
	for index, value := range values {
		encoded, err := json.Marshal(value)
		if err != nil {
			continue
		}
		for _, other := range values[:index] {
			otherEncoded, otherErr := json.Marshal(other)
			if otherErr == nil && string(encoded) == string(otherEncoded) {
				return true
			}
		}
	}
	return false
}

var safeSchemaUnitIDPattern = regexp.MustCompile(
	`^rsu_[0-9a-f]{24}$`,
)

// invalidSchemaUnitIDs 只返回满足固定模式的匿名来源单元 ID，不返回任何
// 模型生成的内容。只有在至少一个单单元副本可以通过同一 Schema 时，
// 才把失败项归类为单元级错误，避免把根级校验失败误判成所有单元错误。
func invalidSchemaUnitIDs(
	schema *responseSchema,
	output map[string]any,
) []string {
	rawUnits, ok := output["units"].([]any)
	if !ok || len(rawUnits) < 2 {
		return nil
	}
	validCount := 0
	invalid := make([]string, 0, 1)
	seen := make(map[string]struct{}, 1)
	for _, rawUnit := range rawUnits {
		unit, ok := rawUnit.(map[string]any)
		if !ok {
			return nil
		}
		candidate := make(map[string]any, len(output))
		for key, value := range output {
			candidate[key] = value
		}
		candidate["units"] = []any{unit}
		if err := schema.compiled.Validate(candidate); err == nil {
			validCount++
			continue
		}
		unitID, _ := unit["unit_id"].(string)
		if !safeSchemaUnitIDPattern.MatchString(unitID) {
			return nil
		}
		if _, exists := seen[unitID]; exists {
			continue
		}
		seen[unitID] = struct{}{}
		invalid = append(invalid, unitID)
	}
	if validCount == 0 || len(invalid) == 0 {
		return nil
	}
	return invalid
}
