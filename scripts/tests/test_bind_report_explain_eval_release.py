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
    / "report-explain-hunan-2025-v0.2.6-draft"
)
RELEASE_ID = "rel_vp_policy_binding_test"
CONFIRMED_AT = "2026-12-27T12:00:00+08:00"
_REAL_SECTION_PATHS = {
    "rex-213": "第四章 录取 > 第十五条",
    "rex-214": "第四章 录取规则 > 第十五条~第十八条",
    "rex-215": "第四章 招生专业（类）及录取要求 > 第十二条~第十六条",
    "rex-216": "第六章 录取体检标准 > 第三十条~第三十一条",
    "rex-217": "第四章 录取 > 第十五条",
}
_REAL_EXCERPT_PREFIXES = {
    "rex-213": "专业录取的特殊要求和限制条件\n",
    "rex-217": "专业录取的特殊要求和限制条件\n",
}


def _signed_dataset(root: Path) -> Path:
    target = root / "report-explain-hunan-2025-v0.2.6"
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


def _set_fixture_section_path(
    dataset_dir: Path,
    *,
    case_id: str,
    section_path: str,
) -> None:
    fixture_path = dataset_dir / "fixtures" / "policy-evidence.json"
    fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
    fixture["cases"][case_id]["evidence"][0]["section_path"] = section_path
    fixture_bytes = (
        json.dumps(
            fixture,
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
        + "\n"
    ).encode("utf-8")
    fixture_path.write_bytes(fixture_bytes)
    manifest_path = dataset_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["fixtures"]["policy_evidence_sha256"] = (
        hashlib.sha256(fixture_bytes).hexdigest()
    )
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
            excerpt = (
                _REAL_EXCERPT_PREFIXES.get(case_id, "")
                + base.document.excerpt
            )
            char_start = base.document.char_start
            char_end = (
                char_start + len(excerpt)
                if char_start is not None
                else None
            )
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
                section_path=_REAL_SECTION_PATHS.get(
                    case_id,
                    base.document.section_path,
                ),
                excerpt=excerpt,
                char_end=char_end,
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
    def test_binding_resets_legacy_and_current_cost_status_fields(self):
        with tempfile.TemporaryDirectory() as directory:
            signed = _signed_dataset(Path(directory))
            status_path = signed / "real-model-baseline-status.json"
            status_path.write_text(
                json.dumps({
                    "total_provider_cost_micro_usd": 123,
                    "total_provider_cost_micro_cny": 839,
                }),
                encoding="utf-8",
            )
            manifest = json.loads(
                (signed / "manifest.json").read_text(
                    encoding="utf-8"
                )
            )

            payload = BINDER._baseline_status_payload(
                signed,
                manifest=manifest,
            )

        self.assertNotIn("total_provider_cost_micro_usd", payload)
        self.assertNotIn("total_provider_cost_micro_cny", payload)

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
                "report-explain-hunan-2025-v0.2.6-"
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

    def test_active_target_binding_is_explicitly_evidence_only(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            signed = _signed_dataset(root)
            dataset = load_report_explain_eval_dataset(signed)
            results = _actual_results(dataset)
            output = root / (
                "report-explain-hunan-2025-v0.2.6-"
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
                target_mode="active",
            )

            manifest = json.loads(
                (output / "manifest.json").read_text(
                    encoding="utf-8"
                )
            )
            signoff = (
                output / "signoff-record.md"
            ).read_text(encoding="utf-8")
            baseline = json.loads(
                (
                    output / "real-model-baseline-status.json"
                ).read_text(encoding="utf-8")
            )

            self.assertEqual(summary["evaluation_target"], "active")
            self.assertEqual(
                manifest["evaluation_target"],
                "active",
            )
            self.assertIn("当前 active release", signoff)
            self.assertIn("evidence-only", signoff)
            self.assertNotIn("目标 STAGING release", signoff)
            self.assertEqual(
                baseline["evaluation_target"],
                "active",
            )
            self.assertIn(
                "当前 active release",
                baseline["reason"],
            )

    def test_binding_rejects_unknown_target_mode(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            signed = _signed_dataset(root)
            output = root / "bound"
            with self.assertRaisesRegex(
                ValueError,
                "staging 或 active",
            ):
                BINDER.bind_report_explain_eval_release(
                    signed,
                    output,
                    release_id=RELEASE_ID,
                    policy_as_of=date(2025, 11, 19),
                    results_by_case={},
                    confirmed_by="Francis",
                    confirmed_at=CONFIRMED_AT,
                    target_mode="published",
                )

    def test_binding_accepts_semantically_matching_real_section_ranges(
        self,
    ):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            signed = _signed_dataset(root)
            _set_fixture_section_path(
                signed,
                case_id="rex-213",
                section_path=(
                    "第四章 录取 > 第十五条 "
                    "专业录取的特殊要求和限制条件"
                ),
            )
            _set_fixture_section_path(
                signed,
                case_id="rex-214",
                section_path="第四章 录取规则 > 第十六条",
            )
            _set_fixture_section_path(
                signed,
                case_id="rex-215",
                section_path=(
                    "第四章 招生专业（类）及录取要求 > 第十六条"
                ),
            )
            _set_fixture_section_path(
                signed,
                case_id="rex-216",
                section_path="第六章 录取体检标准 > 第三十条",
            )
            _set_fixture_section_path(
                signed,
                case_id="rex-217",
                section_path=(
                    "第四章 录取 > 第十五条 "
                    "专业录取的特殊要求和限制条件"
                ),
            )
            dataset = load_report_explain_eval_dataset(signed)
            results = _actual_results(dataset)
            output = root / "bound-semantic-paths"

            BINDER.bind_report_explain_eval_release(
                signed,
                output,
                release_id=RELEASE_ID,
                policy_as_of=date(2025, 11, 19),
                results_by_case=results,
                confirmed_by="Francis",
                confirmed_at=CONFIRMED_AT,
            )

            bound = load_report_explain_eval_dataset(output)
            self.assertEqual(
                bound.policy_evidence.case(
                    "rex-214"
                ).evidence[0].section_path,
                "第四章 录取规则 > 第十五条~第十八条",
            )
            self.assertEqual(
                bound.policy_evidence.case(
                    "rex-216"
                ).evidence[0].section_path,
                "第六章 录取体检标准 > 第三十条~第三十一条",
            )

    def test_binding_rejects_wrong_chapter_article_range_or_subtitle(
        self,
    ):
        def mutate_document(
            dataset_dir: Path,
            *,
            case_id: str,
            section_path: str,
        ):
            dataset = load_report_explain_eval_dataset(dataset_dir)
            results = _actual_results(dataset)
            current = results[case_id]
            first = current.evidence[0]
            results[case_id] = replace(
                current,
                evidence=(
                    replace(
                        first,
                        document=replace(
                            first.document,
                            section_path=section_path,
                        ),
                    ),
                ),
            )
            return results

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            signed = _signed_dataset(root / "chapter")
            results = mutate_document(
                signed,
                case_id="rex-213",
                section_path="第五章 其他 > 第十五条",
            )
            with self.assertRaisesRegex(
                ValueError,
                "未检索到已审阅章程条款",
            ):
                BINDER.bind_report_explain_eval_release(
                    signed,
                    root / "chapter-bound",
                    release_id=RELEASE_ID,
                    policy_as_of=date(2025, 11, 19),
                    results_by_case=results,
                    confirmed_by="Francis",
                    confirmed_at=CONFIRMED_AT,
                )

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            signed = _signed_dataset(root / "article")
            results = mutate_document(
                signed,
                case_id="rex-214",
                section_path="第四章 录取规则 > 第十九条~第二十条",
            )
            with self.assertRaisesRegex(
                ValueError,
                "未检索到已审阅章程条款",
            ):
                BINDER.bind_report_explain_eval_release(
                    signed,
                    root / "article-bound",
                    release_id=RELEASE_ID,
                    policy_as_of=date(2025, 11, 19),
                    results_by_case=results,
                    confirmed_by="Francis",
                    confirmed_at=CONFIRMED_AT,
                )

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            signed = _signed_dataset(root / "subtitle")
            _set_fixture_section_path(
                signed,
                case_id="rex-213",
                section_path=(
                    "第四章 录取 > 第十五条 不存在的副标题"
                ),
            )
            dataset = load_report_explain_eval_dataset(signed)
            with self.assertRaisesRegex(
                ValueError,
                "未检索到已审阅章程条款",
            ):
                BINDER.bind_report_explain_eval_release(
                    signed,
                    root / "subtitle-bound",
                    release_id=RELEASE_ID,
                    policy_as_of=date(2025, 11, 19),
                    results_by_case=_actual_results(dataset),
                    confirmed_by="Francis",
                    confirmed_at=CONFIRMED_AT,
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
