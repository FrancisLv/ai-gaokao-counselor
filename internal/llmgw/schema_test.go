package llmgw

import (
	"encoding/json"
	"errors"
	"io"
	"reflect"
	"strings"
	"testing"

	jsonschema "github.com/google/jsonschema-go/jsonschema"
)

func TestValidateStructuredOutputIdentifiesInvalidUnitID(t *testing.T) {
	document := []byte(`{
		"type": "object",
		"additionalProperties": false,
		"required": ["units"],
		"properties": {
			"units": {
				"type": "array",
				"minItems": 1,
				"items": {
					"type": "object",
					"additionalProperties": false,
					"required": ["unit_id", "required_profile_fields"],
					"properties": {
						"unit_id": {"type": "string"},
						"required_profile_fields": {
							"type": "array",
							"minItems": 1,
							"items": {"type": "string"}
						}
					}
				}
			}
		}
	}`)
	var definition jsonschema.Schema
	if err := json.Unmarshal(document, &definition); err != nil {
		t.Fatal(err)
	}
	compiled, err := definition.Resolve(nil)
	if err != nil {
		t.Fatal(err)
	}
	schema := &responseSchema{
		key:      "unit-test",
		version:  "v1",
		document: document,
		compiled: compiled,
	}
	badID := "rsu_111111111111111111111111"
	goodID := "rsu_222222222222222222222222"

	_, err = validateStructuredOutput(
		schema,
		`{"units":[
			{"unit_id":"`+goodID+`","required_profile_fields":["profile"]},
			{"unit_id":"`+badID+`","required_profile_fields":[]}
		]}`,
	)
	if err == nil {
		t.Fatal("expected schema validation failure")
	}
	var validation *schemaValidationError
	if !errors.As(err, &validation) {
		t.Fatalf("error = %T %v", err, err)
	}
	if !reflect.DeepEqual(validation.invalidUnitIDs, []string{badID}) {
		t.Fatalf(
			"invalid unit IDs = %#v, want [%s]",
			validation.invalidUnitIDs,
			badID,
		)
	}
	if validation.path != "$.units[1].required_profile_fields" ||
		validation.keyword != "minItems" {
		t.Fatalf(
			"schema failure = %q/%q",
			validation.path,
			validation.keyword,
		)
	}
	detail := safeSchemaErrorDetail(err)
	if !strings.Contains(
		detail,
		"path=$.units[1].required_profile_fields",
	) || !strings.Contains(detail, "issue=minItems") {
		t.Fatalf("safe schema detail = %q", detail)
	}
}

func TestSafeSchemaErrorDetailDoesNotPersistModelValue(t *testing.T) {
	document := []byte(`{
		"type": "object",
		"required": ["summary"],
		"properties": {
			"summary": {"type": "string", "enum": ["ALLOWED"]}
		},
		"additionalProperties": false
	}`)
	var definition jsonschema.Schema
	if err := json.Unmarshal(document, &definition); err != nil {
		t.Fatal(err)
	}
	compiled, err := definition.Resolve(nil)
	if err != nil {
		t.Fatal(err)
	}
	schema := &responseSchema{compiled: compiled}
	const secret = "SECRET_MODEL_OUTPUT_VALUE"
	_, err = validateStructuredOutput(
		schema,
		`{"summary":"`+secret+`"}`,
	)
	if err == nil {
		t.Fatal("expected schema validation failure")
	}
	detail := safeSchemaErrorDetail(err)
	if !strings.Contains(detail, "path=$.summary") ||
		!strings.Contains(detail, "issue=enum") {
		t.Fatalf("safe schema detail = %q", detail)
	}
	if strings.Contains(detail, secret) {
		t.Fatalf("safe schema detail persisted model content: %q", detail)
	}
	suffix := schemaFailureMessageSuffix(err)
	if suffix != "validation_path=$.summary; issue=enum" {
		t.Fatalf("schema failure message suffix = %q", suffix)
	}
}

func TestStructuredOutputTruncationSignals(t *testing.T) {
	prepared := &preparedCall{
		providerRequest: ProviderRequest{MaxOutputTokens: 8192},
	}
	validationErr := &schemaValidationError{
		cause: errors.New("invalid field"),
	}
	tests := []struct {
		name     string
		result   providerResult
		parseErr error
		want     bool
	}{
		{
			name:   "finish reason length",
			result: providerResult{FinishReason: "length", OutputTokens: 100},
			want:   true,
		},
		{
			name:     "output reaches cap with schema failure",
			result:   providerResult{FinishReason: "STOP", OutputTokens: 8192},
			parseErr: validationErr,
			want:     true,
		},
		{
			name:     "json unexpected eof",
			result:   providerResult{FinishReason: "STOP", OutputTokens: 100},
			parseErr: io.ErrUnexpectedEOF,
			want:     true,
		},
		{
			name:     "ordinary schema failure stays malformed",
			result:   providerResult{FinishReason: "STOP", OutputTokens: 100},
			parseErr: validationErr,
			want:     false,
		},
		{
			name:   "complete output below cap",
			result: providerResult{FinishReason: "STOP", OutputTokens: 100},
			want:   false,
		},
	}
	for _, test := range tests {
		t.Run(test.name, func(t *testing.T) {
			got := structuredOutputTruncated(
				prepared,
				test.result,
				test.parseErr,
			)
			if got != test.want {
				t.Fatalf("structuredOutputTruncated = %v, want %v", got, test.want)
			}
		})
	}
}
