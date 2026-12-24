from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import charter_clause_context_contract as contract


class ClauseContextContractFixtureTests(unittest.TestCase):
    def test_python_contract_matches_shared_fixture(self) -> None:
        fixture = json.loads(
            (
                REPO_ROOT
                / "configs"
                / "charter-clause-context-contract.json"
            ).read_text(encoding="utf-8")
        )

        self.assertEqual(
            fixture["extraction_version"],
            contract.SOURCE_UNIT_EXTRACTION_VERSION_V5,
        )
        self.assertEqual(
            fixture["grouping_version"],
            contract.CLAUSE_CONTEXT_GROUPING_VERSION,
        )
        self.assertEqual(
            fixture["prompt_version"],
            contract.CLAUSE_CONTEXT_PROMPT_VERSION,
        )
        self.assertEqual(
            fixture["schema_key"],
            contract.CLAUSE_CONTEXT_SCHEMA_KEY,
        )
        self.assertEqual(
            fixture["schema_version"],
            contract.CLAUSE_CONTEXT_SCHEMA_VERSION,
        )
        self.assertEqual(
            fixture["reextract_prompt_key"],
            contract.CLAUSE_CONTEXT_REEXTRACT_PROMPT_KEY,
        )
        self.assertEqual(
            fixture["reextract_prompt_version"],
            contract.CLAUSE_CONTEXT_REEXTRACT_PROMPT_VERSION,
        )
        self.assertEqual(
            fixture["max_input_chars_default"],
            contract.CLAUSE_CONTEXT_MAX_INPUT_CHARS_DEFAULT,
        )
        self.assertTrue(
            contract.requires_complete_clause_contexts(
                fixture["extraction_version"]
            )
        )
        self.assertEqual(
            contract.clause_context_grouping_version_for(
                fixture["extraction_version"]
            ),
            fixture["grouping_version"],
        )
        self.assertEqual(
            contract.clause_context_prompt_version_for(
                fixture["extraction_version"]
            ),
            fixture["prompt_version"],
        )
        self.assertEqual(
            contract.clause_context_reextract_prompt_version_for(
                fixture["extraction_version"]
            ),
            fixture["reextract_prompt_version"],
        )
        self.assertTrue(
            contract.clause_context_contract_matches(
                prompt_version=fixture["prompt_version"],
                schema_key=fixture["schema_key"],
                extraction_version=fixture["extraction_version"],
            )
        )

    def test_migration_default_matches_contract(self) -> None:
        migration = (
            REPO_ROOT
            / "migrations"
            / "151_clause_context_input_limit.sql"
        ).read_text(encoding="utf-8")
        match = re.search(
            r"clause_context_max_input_chars[\s\S]*?DEFAULT\s+(\d+)",
            migration,
        )
        self.assertIsNotNone(match)
        self.assertEqual(
            int(match.group(1)),
            contract.CLAUSE_CONTEXT_MAX_INPUT_CHARS_DEFAULT,
        )

    def test_python_contract_matches_v3_shared_fixture(self) -> None:
        fixture = json.loads(
            (
                REPO_ROOT
                / "configs"
                / "charter-clause-context-contract-v3.json"
            ).read_text(encoding="utf-8")
        )

        self.assertEqual(
            fixture["extraction_version"],
            contract.SOURCE_UNIT_EXTRACTION_VERSION_V6,
        )
        self.assertEqual(
            fixture["grouping_version"],
            contract.CLAUSE_CONTEXT_GROUPING_VERSION_V3,
        )
        self.assertEqual(
            fixture["prompt_version"],
            contract.CLAUSE_CONTEXT_PROMPT_VERSION_V15,
        )
        self.assertEqual(
            fixture["schema_key"],
            contract.CLAUSE_CONTEXT_SCHEMA_KEY,
        )
        self.assertEqual(
            fixture["schema_version"],
            contract.CLAUSE_CONTEXT_SCHEMA_VERSION,
        )
        self.assertEqual(
            fixture["reextract_prompt_key"],
            contract.CLAUSE_CONTEXT_REEXTRACT_PROMPT_KEY,
        )
        self.assertEqual(
            fixture["reextract_prompt_version"],
            contract.CLAUSE_CONTEXT_REEXTRACT_PROMPT_VERSION_V15,
        )
        self.assertEqual(
            fixture["max_input_chars_default"],
            contract.CLAUSE_CONTEXT_MAX_INPUT_CHARS_DEFAULT,
        )
        self.assertTrue(
            contract.requires_complete_clause_contexts(
                fixture["extraction_version"]
            )
        )
        self.assertEqual(
            contract.clause_context_grouping_version_for(
                fixture["extraction_version"]
            ),
            fixture["grouping_version"],
        )
        self.assertEqual(
            contract.clause_context_prompt_version_for(
                fixture["extraction_version"]
            ),
            fixture["prompt_version"],
        )
        self.assertEqual(
            contract.clause_context_reextract_prompt_version_for(
                fixture["extraction_version"]
            ),
            fixture["reextract_prompt_version"],
        )
        self.assertTrue(
            contract.clause_context_contract_matches(
                prompt_version=fixture["prompt_version"],
                schema_key=fixture["schema_key"],
                extraction_version=fixture["extraction_version"],
            )
        )


if __name__ == "__main__":
    unittest.main()
