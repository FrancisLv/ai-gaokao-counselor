package gateway

import (
	"encoding/json"
	"os"
	"testing"
)

func TestCharterClauseContextContractMatchesSharedFixture(
	t *testing.T,
) {
	payload, err := os.ReadFile(
		"../../configs/charter-clause-context-contract.json",
	)
	if err != nil {
		t.Fatal(err)
	}
	var fixture struct {
		ExtractionVersion    string `json:"extraction_version"`
		GroupingVersion      string `json:"grouping_version"`
		PromptVersion        string `json:"prompt_version"`
		SchemaKey            string `json:"schema_key"`
		SchemaVersion        string `json:"schema_version"`
		ReextractPromptKey   string `json:"reextract_prompt_key"`
		ReextractPromptVer   string `json:"reextract_prompt_version"`
		MaxInputCharsDefault int    `json:"max_input_chars_default"`
	}
	if err := json.Unmarshal(payload, &fixture); err != nil {
		t.Fatal(err)
	}
	if fixture.ExtractionVersion !=
		charterClauseContextExtractionVersion ||
		fixture.GroupingVersion != CharterClauseContextGroupingVersion ||
		fixture.PromptVersion != charterClauseContextPromptVersion ||
		fixture.SchemaKey != charterClauseContextSchemaKey ||
		fixture.SchemaVersion != charterClauseContextSchemaVersion ||
		fixture.ReextractPromptKey !=
			charterClauseContextReextractPromptKey ||
		fixture.ReextractPromptVer !=
			charterClauseContextReextractPromptVer ||
		fixture.MaxInputCharsDefault !=
			charterClauseContextMaxInputCharsDefault {
		t.Fatalf("charter clause context contract mismatch: %#v", fixture)
	}
}

func TestSourceUnitReextractionVersionsSupportV6(t *testing.T) {
	promptKey, promptVersion, schemaKey, schemaVersion :=
		sourceUnitReextractionVersions("source-unit-v6")

	if promptKey != charterClauseContextReextractPromptKey ||
		promptVersion != charterClauseContextReextractPromptVersionV15 ||
		schemaKey != charterClauseContextSchemaKey ||
		schemaVersion != charterClauseContextSchemaVersion {
		t.Fatalf(
			"unexpected v6 reextraction contract: %s %s %s %s",
			promptKey,
			promptVersion,
			schemaKey,
			schemaVersion,
		)
	}
}

func TestCharterClauseContextV3ContractMatchesSharedFixture(
	t *testing.T,
) {
	payload, err := os.ReadFile(
		"../../configs/charter-clause-context-contract-v3.json",
	)
	if err != nil {
		t.Fatal(err)
	}
	var fixture struct {
		ExtractionVersion    string `json:"extraction_version"`
		GroupingVersion      string `json:"grouping_version"`
		PromptVersion        string `json:"prompt_version"`
		SchemaKey            string `json:"schema_key"`
		SchemaVersion        string `json:"schema_version"`
		ReextractPromptKey   string `json:"reextract_prompt_key"`
		ReextractPromptVer   string `json:"reextract_prompt_version"`
		MaxInputCharsDefault int    `json:"max_input_chars_default"`
	}
	if err := json.Unmarshal(payload, &fixture); err != nil {
		t.Fatal(err)
	}
	if fixture.ExtractionVersion !=
		charterClauseContextExtractionVersionV6 ||
		fixture.GroupingVersion != CharterClauseContextGroupingVersionV3 ||
		fixture.PromptVersion != charterClauseContextPromptVersionV15 ||
		fixture.SchemaKey != charterClauseContextSchemaKey ||
		fixture.SchemaVersion != charterClauseContextSchemaVersion ||
		fixture.ReextractPromptKey !=
			charterClauseContextReextractPromptKey ||
		fixture.ReextractPromptVer !=
			charterClauseContextReextractPromptVersionV15 ||
		fixture.MaxInputCharsDefault !=
			charterClauseContextMaxInputCharsDefault {
		t.Fatalf("charter clause context v3 contract mismatch: %#v", fixture)
	}
}
