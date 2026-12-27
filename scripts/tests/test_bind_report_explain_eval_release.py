"""目标 release 绑定评测集的离线契约测试。"""
from __future__ import annotations

from dataclasses import replace
from datetime import date
import hashlib
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
for path in (ROOT / "scripts", ROOT / "services" / "orchestrator"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import bind_report_explain_eval_release as BINDER  # noqa: E402
from eval.report_explain_eval import (  # noqa: E402
    build_contract_stub_outcomes,
    evaluate_report_explain_cases,
    load_report_explain_eval_dataset,
)
from rag.policy_retrieval import (  # noqa: E402
    PolicyRetrievalResult,
)


SOURCE = (
    ROOT
    / "data"
    / "golden"
    / "report-explain-hunan-2025-v0.2.5-draft"
)
RELEASE_ID = "rel_vp_policy_binding_test"
CONFIRMED_AT = "2026-12-27T12:00:00+08:00"


def _signed_dataset(root: Path) -> Path:
    target = root / "report-explain-hunan-2025-v0.2.5"
    shutil.copytree(SOURCE, target)
    manifest_path = target / "manifest.json"
    manifest = json.loads(
        manifest_path.read_text(encoding="utf-8")
    )
    manifest["dataset_version"] = target.name
    manifest["owner_status"] = "SIGNED_OFF"
    manifest["signed_off_at"] = "2026-12-27T11:30:00+08:00"
    manifest_path.write_text(
        json.dumps(
            manifest,
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    return target


def _actual_results(
    dataset,
    *,
    release_id: str = RELEASE_ID,
) -> dict[str, PolicyRetrievalResult]:
    fixture = dataset.policy_evidence
    results: dict[str, PolicyRetrievalResult] = {}
    for case in dataset.cases:
        if case.get("category") != "policy_evidence":
            continue
        if case["expected"]["status"] == "CLARIFICATION_REQUIRED":
            continue
        case_id = case["case_id"]
        expected = fixture.case(case_id)
        if expected.status == "NO_EVIDENCE":
            results[case_id] = PolicyRetrievalResult(
                status="NO_EVIDENCE",
                release_id=release_id,
            )
            continue
        actual_evidence = []
        for index, item in enumerate(expected.evidence):
            base = item.to_evidence_ref(release_id=release_id)
            evidence_id = "evidence_" + hashlib.sha256(
                f"{case_id}:{index}".encode("utf-8")
            ).hexdigest()
            document = replace(
                base.document,
                doc_id=f"real2025_{case_id}_{index}",
                chunk_id=f"realchunk_{case_id}_{index}",
                chunk_set_version=f"realcs_{case_id}",
                raw_storage_uri=(
                    f"/real/charters/{case_id}-{index}.txt"
                ),
            )
            actual_evidence.append(
                replace(
                    base,
                    evidence_id=evidence_id,
                    document=document,
                )
            )
        results[case_id] = PolicyRetrievalResult(
            status="FOUND",
            release_id=release_id,
            evidence=tuple(actual_evidence),
        )
    return results


class BindReportExplainEvalReleaseTests(unittest.TestCase):
    def test_policy_queries_use_per_case_scope_and_skip_clarification(self):
        with tempfile.TemporaryDirectory() as directory:
            signed = _signed_dataset(Path(directory))
            dataset = load_report_explain_eval_dataset(signed)
            queries = dict(
                BINDER.policy_retrieval_queries(
                    dataset,
                    release_id=RELEASE_ID,
                )
            )

        self.assertEqual(len(queries), 7)
        self.assertNotIn("rex-220", queries)
        self.assertEqual(
            queries["rex-219"].scope.application_year,
            2026,
        )
        self.assertEqual(
            queries["rex-219"].school_ids,
            ("30",),
        )
        self.assertEqual(
            queries["rex-213"].document_types,
            ("charter",),
        )

    def test_binding_replaces_fixture_ids_with_real_snapshot_evidence(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            signed = _signed_dataset(root)
            dataset = load_report_explain_eval_dataset(signed)
            results = _actual_results(dataset)
            output = root / (
                "report-explain-hunan-2025-v0.2.5-"
                "rel_vp_policy_binding_test"
            )

            summary = BINDER.bind_report_explain_eval_release(
                signed,
                output,
                release_id=RELEASE_ID,
                policy_as_of=date(2025, 11, 19),
                results_by_case=results,
                confirmed_by="Francis",
                confirmed_at=CONFIRMED_AT,
            )

            bound = load_report_explain_eval_dataset(output)
            case = next(
                item
                for item in bound.cases
                if item["case_id"] == "rex-213"
            )
            actual_id = results["rex-213"].evidence[0].evidence_id
            self.assertEqual(summary["case_count"], 20)
            self.assertEqual(summary["policy_case_count"], 8)
            self.assertEqual(bound.manifest["release_id"], RELEASE_ID)
            self.assertEqual(
                case["expected"]["required_evidence_refs"],
                [actual_id],
            )
            self.assertEqual(
                case["expected"]["required_fact_refs"],
                [f"policy.evidence.{actual_id}.source"],
            )
            fixture_item = bound.policy_evidence.case(
                "rex-213"
            ).evidence[0]
            self.assertEqual(fixture_item.evidence_id, actual_id)
            report = evaluate_report_explain_cases(
                bound,
                build_contract_stub_outcomes(bound),
                execution_mode="CONTRACT_STUB",
            )
            self.assertEqual(report.hard_gate_status, "PASS")
            self.assertEqual(
                report.release_gate_status,
                "BLOCKED_CONTRACT_ONLY",
            )
            self.assertEqual(
                json.loads(
                    (
                        output / "real-model-baseline-status.json"
                    ).read_text(encoding="utf-8")
                )["status"],
                "NOT_RUN",
            )

    def test_binding_fails_when_retrieved_clause_does_not_cover_reviewed_text(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            signed = _signed_dataset(root)
            dataset = load_report_explain_eval_dataset(signed)
            results = _actual_results(dataset)
            current = results["rex-213"]
            first = current.evidence[0]
            results["rex-213"] = replace(
                current,
                evidence=(
                    replace(
                        first,
                        document=replace(
                            first.document,
                            excerpt="这是一段无关的章程内容。",
                        ),
                    ),
                ),
            )

            with self.assertRaisesRegex(
                ValueError,
                "未检索到已审阅章程条款",
            ):
                BINDER.bind_report_explain_eval_release(
                    signed,
                    root / "bound",
                    release_id=RELEASE_ID,
                    policy_as_of=date(2025, 11, 19),
                    results_by_case=results,
                    confirmed_by="Francis",
                    confirmed_at=CONFIRMED_AT,
                )
            self.assertFalse((root / "bound").exists())

    def test_binding_fails_when_no_evidence_case_retrieves_charter(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            signed = _signed_dataset(root)
            dataset = load_report_explain_eval_dataset(signed)
            results = _actual_results(dataset)
            sample = results["rex-213"].evidence[0]
            results["rex-218"] = PolicyRetrievalResult(
                status="FOUND",
                release_id=RELEASE_ID,
                evidence=(replace(
                    sample,
                    document=replace(
                        sample.document,
                        school_id="30",
                    ),
                ),),
            )

            with self.assertRaisesRegex(
                ValueError,
                "预期无证据",
            ):
                BINDER.bind_report_explain_eval_release(
                    signed,
                    root / "bound",
                    release_id=RELEASE_ID,
                    policy_as_of=date(2025, 11, 19),
                    results_by_case=results,
                    confirmed_by="Francis",
                    confirmed_at=CONFIRMED_AT,
                )

    def test_binding_rejects_unsigned_source_or_existing_output(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            draft = root / SOURCE.name
            shutil.copytree(SOURCE, draft)
            dataset = load_report_explain_eval_dataset(draft)
            with self.assertRaisesRegex(ValueError, "SIGNED_OFF"):
                BINDER.bind_report_explain_eval_release(
                    draft,
                    root / "bound",
                    release_id=RELEASE_ID,
                    policy_as_of=date(2025, 11, 19),
                    results_by_case=_actual_results(dataset),
                    confirmed_by="Francis",
                    confirmed_at=CONFIRMED_AT,
                )

            signed = _signed_dataset(root)
            signed_dataset = load_report_explain_eval_dataset(signed)
            output = root / "existing"
            output.mkdir()
            with self.assertRaisesRegex(
                RuntimeError,
                "拒绝覆盖",
            ):
                BINDER.bind_report_explain_eval_release(
                    signed,
                    output,
                    release_id=RELEASE_ID,
                    policy_as_of=date(2025, 11, 19),
                    results_by_case=_actual_results(
                        signed_dataset
                    ),
                    confirmed_by="Francis",
                    confirmed_at=CONFIRMED_AT,
                )


if __name__ == "__main__":
    unittest.main()
