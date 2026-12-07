from __future__ import annotations

import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


class ArchitectureDocsTests(unittest.TestCase):
    def test_adr_numbers_are_unique(self) -> None:
        numbers: dict[str, str] = {}
        duplicates: list[str] = []
        for path in sorted((ROOT / "docs" / "adr").glob("[0-9][0-9][0-9][0-9]-*.md")):
            number = path.name[:4]
            if number in numbers:
                duplicates.append(f"{numbers[number]} / {path.name}")
            numbers[number] = path.name

        self.assertEqual(duplicates, [])

    def test_reextract_adr_matches_its_filename_number(self) -> None:
        path = (
            ROOT
            / "docs"
            / "adr"
            / "0065-reextract-by-source-unit-in-same-ledger.md"
        )
        heading = path.read_text(encoding="utf-8").splitlines()[0]
        self.assertRegex(heading, re.compile(r"^# 0065 · "))


if __name__ == "__main__":
    unittest.main()
