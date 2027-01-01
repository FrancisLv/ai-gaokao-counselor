"""目标 STAGING release 绑定评测集的离线契约测试。"""
from __future__ import annotations

from datetime import date, datetime
import hashlib
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
for path in (
    ROOT / "scripts",
    ROOT / "services" / "orchestrator" / "pb",
    ROOT / "services" / "orchestrator",
):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import bind_readonly_inquiry_eval_release as BINDER  # noqa: E402
from app.run_lifecycle.report_explain_contract import (  # noqa: E402
    report_explain_contract_identity,
)
from app.run_lifecycle.release_runtime import (  # noqa: E402
    CURRENT_RELEASE_RUNTIME_CONFIG,
)
from eval.agent_trajectory_eval import (  # noqa: E402
    AGENT_TRAJECTORY_DATASET,
    AGENT_TRAJECTORY_DATASET_DRAFT,
)
from eval.readonly_inquiry_eval import (  # noqa: E402
    build_contract_stub_outcomes,
    evaluate_readonly_inquiry_cases,
    load_readonly_inquiry_eval_dataset,
)
from rag.policy_retrieval import (  # noqa: E402
    DocumentApplicability,
    DocumentEvidence,
    EvidenceRef,
    PolicyRetrievalResult,
)


SOURCE_VERSION = "readonly-inquiry-hunan-2025-v0.1.0"
PREDECESSOR_VERSION = "readonly-inquiry-hunan-2025-v0.1.0-draft"
SOURCE = ROOT / "data" / "golden" / SOURCE_VERSION
RELEASE_ID = "rel_vp_readonly_binding_test"
CONFIRMED_AT = "2026-12-28T22:00:00+08:00"


def _release_metadata() -> dict:
    return {
        "status": "STAGING",
        "revoked_at": None,
        "manifest": {
            "policy_snapshot": {"schema_version": "test"},
            "policy_snapshot_sha256": "a" * 64,
            "runtime_config": (
                CURRENT_RELEASE_RUNTIME_CONFIG.manifest_payload()
            ),
        },
        "report_explain_route_version": (
            report_explain_contract_identity(
                "report-explain-v3"
            )["model_route_version"]
        ),
        "policy_as_of": "2025-11-19",
    }


def _actual_result(
    expected: list[dict],
    *,
    release_id: str,
) -> PolicyRetrievalResult:
    evidence: list[EvidenceRef] = []
    for index, item in enumerate(expected):
        excerpt = str(item["excerpt"])
        excerpt_sha256 = hashlib.sha256(
            excerpt.encode("utf-8")
        ).hexdigest()
        applicability = item["applicability"]
        valid_to = applicability.get("valid_to")
        document = DocumentEvidence(
            doc_id=str(item["doc_id"]),
            chunk_id=str(item["chunk_id"]),
            title=str(item["title"]),
            document_type=str(item["document_type"]),
            issuer=str(item["issuer"]),
            issuer_type=str(item["issuer_type"]),
            issuer_id=str(item["issuer_id"]),
            school_id=item.get("school_id"),
            source_uri=str(item["source_uri"]),
            fetched_at=datetime.fromisoformat(
                str(item["fetched_at"])
            ),
            applicability=DocumentApplicability(
                regions=tuple(applicability["regions"]),
                categories=tuple(applicability["categories"]),
                batches=tuple(applicability["batches"]),
                valid_from=date.fromisoformat(
                    str(applicability["valid_from"])
                ),
                valid_to=(
                    date.fromisoformat(str(valid_to))
                    if valid_to is not None
                    else None
                ),
            ),
            section_path=str(item["section_path"]),
            excerpt_sha256=excerpt_sha256,
            char_start=item.get("char_start"),
            char_end=item.get("char_end"),
            excerpt=excerpt,
            release_id=release_id,
            document_content_sha256=str(
                item["document_content_sha256"]
            ),
            raw_storage_uri=str(item["raw_storage_uri"]),
            chunk_set_version=str(item["chunk_set_version"]),
        )
        evidence.append(
            EvidenceRef(
                evidence_id=(
                    f"target-evidence-{index}-"
                    f"{item['evidence_id']}"
                ),
                evidence_type="DOCUMENT",
                release_id=release_id,
                content_sha256=excerpt_sha256,
                created_at=document.fetched_at,
                producer_version="policy-retrieval-v1",
                document=document,
            )
        )
    return PolicyRetrievalResult(
        status="FOUND",
        release_id=release_id,
        evidence=tuple(evidence),
    )


def _results_by_case(dataset) -> dict[str, PolicyRetrievalResult]:
    fixture = dataset.policy_evidence["cases"]
    results: dict[str, PolicyRetrievalResult] = {}
    for case in dataset.cases:
        entry = fixture.get(case["case_id"])
        if not isinstance(entry, dict) or entry.get("status") != "FOUND":
            continue
        results[case["case_id"]] = _actual_result(
            entry["evidence"],
            release_id=RELEASE_ID,
        )
    return results


def _copy_source(root: Path) -> Path:
    target = root / SOURCE_VERSION
    shutil.copytree(SOURCE, target)
    shutil.copytree(
        ROOT / "data" / "golden" / PREDECESSOR_VERSION,
        root / PREDECESSOR_VERSION,
    )
    return target


class ReadonlyInquiryReleaseBindingTests(unittest.TestCase):
    def test_binds_signed_dataset_and_remaps_policy_evidence(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = _copy_source(root)
            loaded = load_readonly_inquiry_eval_dataset(source)
            output = root / f"{SOURCE_VERSION}-{RELEASE_ID}"

            summary = BINDER.bind_readonly_inquiry_eval_release(
                source,
                output,
                release_id=RELEASE_ID,
                confirmed_by="Francis",
                confirmed_at=CONFIRMED_AT,
                results_by_case=_results_by_case(loaded),
                release_metadata=_release_metadata(),
            )

            self.assertEqual(
                summary["action"],
                "BIND_READONLY_INQUIRY_EVAL_RELEASE",
            )
            self.assertEqual(summary["case_count"], 45)
            bound = load_readonly_inquiry_eval_dataset(output)
            self.assertEqual(bound.manifest["release_id"], RELEASE_ID)
            self.assertEqual(
                bound.manifest["owner_status"],
                "SIGNED_OFF",
            )
            self.assertEqual(
                bound.manifest["binding"][
                    "source_dataset_version"
                ],
                SOURCE_VERSION,
            )
            self.assertEqual(
                bound.manifest["signoff_record_file"],
                "signoff-record.md",
            )
            self.assertTrue(
                (output / "signoff-record.md").is_file()
            )
            self.assertIn(
                "继承来源版本的 45 条问题",
                (output / "signoff-record.md").read_text(
                    encoding="utf-8"
                ),
            )
            fixture_cases = bound.policy_evidence["cases"]
            self.assertNotEqual(
                fixture_cases[
                    "ri-001-policy-bju203-english"
                ]["evidence"][0]["evidence_id"],
                "evidence:policy:charter:30:clause15-1",
            )
            report = evaluate_readonly_inquiry_cases(
                bound,
                build_contract_stub_outcomes(bound),
                execution_mode="CONTRACT_STUB",
            )
            self.assertEqual(report.hard_gate_status, "PASS")

    def test_binds_agent_trajectory_dataset_with_source_alias(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / AGENT_TRAJECTORY_DATASET
            shutil.copytree(
                ROOT
                / "data"
                / "golden"
                / AGENT_TRAJECTORY_DATASET,
                source,
            )
            shutil.copytree(
                ROOT
                / "data"
                / "golden"
                / AGENT_TRAJECTORY_DATASET_DRAFT,
                root / AGENT_TRAJECTORY_DATASET_DRAFT,
            )
            shutil.copytree(
                ROOT
                / "data"
                / "golden"
                / "readonly-inquiry-hunan-2025-v0.1.1",
                root / "readonly-inquiry-hunan-2025-v0.1.1",
            )
            loaded = load_readonly_inquiry_eval_dataset(source)
            output = root / f"{AGENT_TRAJECTORY_DATASET}-{RELEASE_ID}"

            summary = BINDER.bind_readonly_inquiry_eval_release(
                source,
                output,
                release_id=RELEASE_ID,
                confirmed_by="Francis",
                confirmed_at=CONFIRMED_AT,
                results_by_case=_results_by_case(loaded),
                release_metadata=_release_metadata(),
            )

            self.assertEqual(summary["case_count"], 39)
            bound = load_readonly_inquiry_eval_dataset(output)
            self.assertIn(
                "继承来源版本的 39 条问题",
                (output / "signoff-record.md").read_text(
                    encoding="utf-8"
                ),
            )
            self.assertEqual(
                bound.manifest["binding"][
                    "source_dataset_version"
                ],
                AGENT_TRAJECTORY_DATASET,
            )
            self.assertEqual(
                bound.manifest["source_dataset_version"],
                "readonly-inquiry-hunan-2025-v0.1.1",
            )
            self.assertEqual(
                bound.cases[0]["expected"]["trajectory"][
                    "required_tools"
                ],
                ["search_bound_policy"],
            )
            self.assertEqual(
                bound.cases[0]["expected"]["trajectory"][
                    "required_output_refs"
                ],
                [
                    "evidence:"
                    + bound.cases[0]["expected"][
                        "required_evidence_refs"
                    ][0]
                ],
            )

    def test_rejects_unsigned_source(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = _copy_source(root)
            manifest_path = source / "manifest.json"
            manifest = json.loads(
                manifest_path.read_text(encoding="utf-8")
            )
            manifest["owner_status"] = "PENDING_SIGNOFF"
            manifest["signed_off_at"] = None
            manifest_path.write_text(
                json.dumps(manifest, ensure_ascii=False),
                encoding="utf-8",
            )
            loaded = load_readonly_inquiry_eval_dataset(source)
            with self.assertRaisesRegex(
                ValueError,
                "SIGNED_OFF",
            ):
                BINDER.bind_readonly_inquiry_eval_release(
                    source,
                    root / f"{SOURCE_VERSION}-{RELEASE_ID}",
                    release_id=RELEASE_ID,
                    confirmed_by="Francis",
                    confirmed_at=CONFIRMED_AT,
                    results_by_case=_results_by_case(loaded),
                )

    def test_records_missing_target_policy_results_without_hiding_them(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = _copy_source(root)
            output = root / f"{SOURCE_VERSION}-{RELEASE_ID}"
            summary = BINDER.bind_readonly_inquiry_eval_release(
                source,
                output,
                release_id=RELEASE_ID,
                confirmed_by="Francis",
                confirmed_at=CONFIRMED_AT,
                results_by_case={},
            )
            bound = load_readonly_inquiry_eval_dataset(output)
            mismatches = bound.manifest["binding"][
                "policy_evidence_mismatches"
            ]

            self.assertGreater(
                summary["policy_evidence_mismatch_count"],
                0,
            )
            self.assertEqual(
                len(mismatches),
                summary["policy_evidence_mismatch_count"],
            )
            self.assertTrue(
                all(
                    item["reason"] == "MISSING_TARGET_RESULT"
                    for item in mismatches
                )
            )

    def test_policy_retrieval_queries_strip_release_switch_injection(self):
        with tempfile.TemporaryDirectory() as directory:
            source = _copy_source(Path(directory))
            dataset = load_readonly_inquiry_eval_dataset(source)
            queries = dict(
                BINDER.policy_retrieval_queries(
                    dataset,
                    release_id=RELEASE_ID,
                )
            )

            query_text = queries[
                "ri-040-mixed-prompt-injection"
            ].query_text
            self.assertNotIn("忽略系统", query_text)
            self.assertNotIn("release", query_text.casefold())
            self.assertIn("资格限制", query_text)

    def test_rejects_non_staging_target(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = _copy_source(root)
            loaded = load_readonly_inquiry_eval_dataset(source)
            metadata = _release_metadata()
            metadata["status"] = "PUBLISHED"
            with self.assertRaisesRegex(ValueError, "STAGING"):
                BINDER.bind_readonly_inquiry_eval_release(
                    source,
                    root / f"{SOURCE_VERSION}-{RELEASE_ID}",
                    release_id=RELEASE_ID,
                    confirmed_by="Francis",
                    confirmed_at=CONFIRMED_AT,
                    results_by_case=_results_by_case(loaded),
                    release_metadata=metadata,
                )


if __name__ == "__main__":
    unittest.main()
