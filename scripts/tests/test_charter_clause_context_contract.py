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


if __name__ == "__main__":
    unittest.main()
