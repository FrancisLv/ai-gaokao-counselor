package llmgw

import (
	"encoding/json"
	"errors"
	"reflect"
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
}
