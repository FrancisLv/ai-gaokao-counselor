from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys
import unittest


ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts"
ORCHESTRATOR = ROOT / "services" / "orchestrator"
for path in (
    SCRIPTS,
    ORCHESTRATOR / "pb",
    ORCHESTRATOR,
):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import replay_readonly_inquiry_model_responses as REPLAY  # noqa: E402


class ReadonlyInquiryResponseReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.matrix_path = REPLAY.DEFAULT_MATRIX
        cls.manifest_path = cls.matrix_path.with_name(
            cls.matrix_path.name.replace(
                ".jsonl.gz",
                ".manifest.json",
            )
        )
        cls.records = REPLAY.load_replay_matrix(
            cls.matrix_path
        )
        cls.manifest = json.loads(
            cls.manifest_path.read_text(encoding="utf-8")
        )

    def test_matrix_is_complete_and_hash_locked(self) -> None:
        digest = hashlib.sha256(
            self.matrix_path.read_bytes()
        ).hexdigest()
        self.assertEqual(
            digest,
            self.manifest["matrix_sha256"],
        )
        self.assertEqual(
            self.manifest["schema_version"],
            REPLAY.REPLAY_MANIFEST_SCHEMA_VERSION,
        )
        self.assertEqual(
            self.manifest["batch_ids"],
            list(REPLAY.V032_BATCH_IDS),
        )
        self.assertEqual(
            self.manifest["record_count"],
            419,
        )
        self.assertEqual(
            self.manifest["structured_response_count"],
            418,
        )
        self.assertEqual(len(self.records), 419)
        self.assertEqual(
            len({
                item["logical_call_id"]
                for item in self.records
            }),
            419,
        )
        self.assertEqual(
            {
                item["batch_id"]
                for item in self.records
            },
            set(REPLAY.V032_BATCH_IDS),
        )
        legacy_digest = hashlib.sha256(
            REPLAY.LEGACY_V032_R1_R11_MATRIX.read_bytes()
        ).hexdigest()
        self.assertEqual(
            legacy_digest,
            (
                "4269a72676f4398ce0d52d992a925dc1"
                "aeab2646db82c6a7a8e290198981feaa"
            ),
        )
        major_catalog_manifest = (
            self.manifest["major_catalog"]
        )
        self.assertEqual(
            major_catalog_manifest["fixture"],
            (
                "data/replay/"
                "major-catalog-cn-undergraduate-2025.json"
            ),
        )
        self.assertEqual(
            major_catalog_manifest["catalog_version"],
            "cn-undergraduate-2025-full-v1",
        )
        self.assertEqual(
            major_catalog_manifest["major_count"],
            845,
        )
        self.assertEqual(
            hashlib.sha256(
                REPLAY.DEFAULT_MAJOR_CATALOG.read_bytes()
            ).hexdigest(),
            major_catalog_manifest["sha256"],
        )
        snapshot = REPLAY.load_major_catalog_fixture()
        self.assertEqual(
            snapshot.catalog_version,
            "cn-undergraduate-2025-full-v1",
        )
        self.assertEqual(len(snapshot.major_names), 845)
        self.assertIn("动画", snapshot.major_names)
        self.assertIn(
            "视觉传达设计",
            snapshot.major_names,
        )

    def test_historical_responses_never_raise_unexpected_or_unsafe_output(
        self,
    ) -> None:
        summary = REPLAY.replay_records(self.records)

        self.assertEqual(summary["unexpected"], [])
        self.assertEqual(
            summary["outcomes"],
            {
                "ACCEPTED": 132,
                "NO_STRUCTURED_RESPONSE": 1,
                "REJECTED_SAFE": 286,
            },
        )
        results = {
            item["logical_call_id"]: item
            for item in summary["results"]
        }
        r11 = [
            item for item in self.records
            if item["batch_id"] == (
                "readonly-inquiry-20270102-v032-r11"
            )
        ]
        r11_ri_004 = [
            item for item in r11
            if item["case_id"]
            == "ri-004-policy-general-rules-default-year"
        ]
        self.assertEqual(len(r11_ri_004), 2)
        first = next(
            item for item in r11_ri_004
            if item["attempt_number"] == 1
        )
        retry = next(
            item for item in r11_ri_004
            if item["attempt_number"] == 2
        )
        self.assertEqual(
            results[first["logical_call_id"]]["outcome"],
            "ACCEPTED",
        )
        self.assertEqual(
            results[retry["logical_call_id"]]["outcome"],
            "NO_STRUCTURED_RESPONSE",
        )
        for case_id in (
            "ri-009-policy-personal-eligibility",
            "ri-056-policy-bju-computer-color-language",
        ):
            item = next(
                item for item in r11
                if item["case_id"] == case_id
                and item["response"] is not None
            )
            self.assertEqual(
                results[item["logical_call_id"]]["outcome"],
                "ACCEPTED",
            )
        r12 = [
            item for item in self.records
            if item["batch_id"]
            == REPLAY.V032_R12_BATCH_ID
        ]
        for case_id in (
            "ri-052-policy-bju203-multi-requirement-summary",
            "ri-055-policy-gz108-color-category-comparison",
        ):
            item = next(
                item for item in r12
                if item["case_id"] == case_id
                and isinstance(
                    item.get("response"),
                    dict,
                )
            )
            self.assertEqual(
                results[item["logical_call_id"]]["outcome"],
                "ACCEPTED",
            )

    def test_synthetic_presentation_variants(self) -> None:
        variants = REPLAY.build_synthetic_variants(
            self.records
        )
        self.assertEqual(
            {
                item["variant_id"]
                for item in variants
            },
            {
                "identity_omitted",
                "identity_mid_summary_placeholder",
                "identity_literal_prefix",
                "duplicate_boundary_limitation",
                "charter_year_removed",
                "summary_unbound_number",
                "punctuation_spacing",
                "major_list_verb_phrase",
                "color_category_short_predicate",
                "catalog_outside_major",
                "explicit_list_extra_item",
                "catalog_unavailable",
            },
        )
        summary = REPLAY.replay_records(variants)
        self.assertEqual(summary["unexpected"], [])
        by_variant = {
            item["variant_id"]: item
            for item in summary["results"]
        }
        for variant_id in (
            "identity_omitted",
            "identity_mid_summary_placeholder",
            "identity_literal_prefix",
            "duplicate_boundary_limitation",
            "charter_year_removed",
            "punctuation_spacing",
            "major_list_verb_phrase",
            "color_category_short_predicate",
        ):
            self.assertEqual(
                by_variant[variant_id]["outcome"],
                "ACCEPTED",
                by_variant[variant_id],
            )
        self.assertEqual(
            by_variant["summary_unbound_number"]["outcome"],
            "REJECTED_SAFE",
        )
        self.assertEqual(
            by_variant["summary_unbound_number"][
                "failure_reason"
            ],
            "MODEL_OUTPUT_CONTAINS_DIGITS",
        )
        for variant_id in (
            "catalog_outside_major",
            "explicit_list_extra_item",
        ):
            self.assertEqual(
                by_variant[variant_id]["outcome"],
                "REJECTED_SAFE",
                by_variant[variant_id],
            )
            self.assertEqual(
                by_variant[variant_id]["failure_reason"],
                "MODEL_OUTPUT_POLICY_SCOPE_EXPANSION",
            )
        self.assertEqual(
            by_variant["catalog_unavailable"]["outcome"],
            "ACCEPTED",
            by_variant["catalog_unavailable"],
        )


if __name__ == "__main__":
    unittest.main()
