"""检索 golden set 的外部 seam 测试，默认不连接数据库或模型。"""
from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from uuid import uuid4

from eval.retrieval_eval import (
    RetrievalDataset,
    build_baseline,
    evaluate_retrieval,
    is_authoritative_quality,
    load_retrieval_dataset,
)
import psycopg
from psycopg.rows import dict_row
from rag.policy_retrieval import (
    DocumentApplicability,
    DocumentEvidence,
    EvidenceRef,
    PolicyRetrievalError,
    PolicyRetrievalDiagnostics,
    PolicyRetrievalResult,
    RetrievePolicy,
)

ROOT = Path(__file__).resolve().parents[3]
TEST_DSN = os.getenv("ORCHESTRATOR_TEST_DSN")
AS_OF = date(2025, 11, 19)

_CHARTER_EVAL_MODULE = "checked_in_charter_rule_extraction_eval"
_MAPPING_EVAL_MODULE = "checked_in_charter_rule_set_mapping_eval"


def _load_checked_in_golden_dataset(dataset_dir: Path):
    manifest = json.loads(
        (dataset_dir / "manifest.json").read_text(encoding="utf-8")
    )
    if manifest.get("dataset_kind") == "PROFILE_INTAKE":
        return None
    if manifest.get("dataset_kind") == "HISTORY_PROBABILITY":
        cases_bytes = (dataset_dir / manifest["cases_file"]).read_bytes()
        cohort_bytes = (
            dataset_dir / manifest["cohort_file"]
        ).read_bytes()
        if hashlib.sha256(cases_bytes).hexdigest() != manifest[
            "cases_sha256"
        ]:
            raise ValueError("history probability cases_sha256 mismatch")
        if hashlib.sha256(cohort_bytes).hexdigest() != manifest[
            "cohort_sha256"
        ]:
            raise ValueError("history probability cohort_sha256 mismatch")
        combined = hashlib.sha256()
        combined.update(cases_bytes)
        combined.update(b"\0")
        combined.update(cohort_bytes)
        combined.update(b"\0")
        if combined.hexdigest() != manifest["dataset_sha256"]:
            raise ValueError("history probability dataset_sha256 mismatch")
        cases = [
            json.loads(line)
            for line in cases_bytes.decode("utf-8").splitlines()
            if line.strip()
        ]
        return "HISTORY_PROBABILITY", {
            "manifest": manifest,
            "case_count": len(cases),
        }
    if (
        "required_scenarios" in manifest
        and "contract_identity" in manifest
    ):
        from eval.report_explain_eval import (
            load_report_explain_eval_dataset,
        )

        return "REPORT_EXPLAIN", load_report_explain_eval_dataset(
            dataset_dir
        )
    if (
        manifest.get("evaluation_stage")
        == "PROVINCE_RULE_SET_MAPPING"
    ):
        module = sys.modules.get(_MAPPING_EVAL_MODULE)
        if module is None:
            script = (
                ROOT / "scripts" / "charter_rule_set_mapping_eval.py"
            )
            spec = importlib.util.spec_from_file_location(
                _MAPPING_EVAL_MODULE,
                script,
            )
            if spec is None or spec.loader is None:
                raise RuntimeError(
                    "rule-set mapping golden loader is unavailable"
                )
            module = importlib.util.module_from_spec(spec)
            sys.modules[_MAPPING_EVAL_MODULE] = module
            spec.loader.exec_module(module)
        return "CHARTER_RULE_SET_MAPPING", module.load_mapping_dataset(
            dataset_dir
        )
    if (
        manifest.get("cases_file") == "cases.jsonl"
        and "extraction_versions" in manifest
    ):
        module = sys.modules.get(_CHARTER_EVAL_MODULE)
        if module is None:
            script = ROOT / "scripts" / "charter_rule_extraction_eval.py"
            spec = importlib.util.spec_from_file_location(
                _CHARTER_EVAL_MODULE,
                script,
            )
            if spec is None or spec.loader is None:
                raise RuntimeError("charter rule golden loader is unavailable")
            module = importlib.util.module_from_spec(spec)
            sys.modules[_CHARTER_EVAL_MODULE] = module
            spec.loader.exec_module(module)
        return "CHARTER_RULE_EXTRACTION", module.load_dataset(dataset_dir)
    if "e2e_cases_file" in manifest:
        from eval.eval_dataset import load_eval_dataset

        return "JOINT_EVALUATION", load_eval_dataset(dataset_dir)
    if "retrieval_cases_file" in manifest:
        return "RETRIEVAL", load_retrieval_dataset(dataset_dir)
    evaluation_contract = manifest.get(
        "evaluation_contract_version"
    )
    if evaluation_contract in {
        "readonly-inquiry-eval-v1",
        "readonly-inquiry-eval-v2",
        "agent-trajectory-eval-v1",
    }:
        from eval.readonly_inquiry_eval import (
            load_readonly_inquiry_eval_dataset,
        )

        return (
            (
                "AGENT_TRAJECTORY"
                if evaluation_contract
                == "agent-trajectory-eval-v1"
                else "READONLY_INQUIRY"
            ),
            load_readonly_inquiry_eval_dataset(dataset_dir),
        )
    raise ValueError(
        f"{dataset_dir.name}: unsupported golden dataset manifest"
    )


def evidence(
    chunk_id: str,
    doc_id: str,
    *,
    release_id: str = "rel-test",
    document_type: str = "charter",
    region: str = "湖南",
    category: str = "物理类",
    batch: str = "本科批",
    school_id: str = "school-001",
    valid_from: date = date(2025, 1, 1),
    valid_to: date | None = date(2025, 12, 31),
) -> EvidenceRef:
    text = f"{chunk_id} evidence"
    document = DocumentEvidence(
        doc_id=doc_id,
        chunk_id=chunk_id,
        title="测试章程",
        document_type=document_type,
        issuer="测试大学",
        issuer_type="university",
        issuer_id="issuer-001",
        school_id=school_id,
        source_uri="https://example.invalid/document",
        fetched_at=datetime(2025, 1, 1, tzinfo=timezone.utc),
        applicability=DocumentApplicability(
            regions=(region,),
            categories=(category,),
            batches=(batch,),
            valid_from=valid_from,
            valid_to=valid_to,
        ),
        section_path="第一章",
        excerpt_sha256="a" * 64,
        char_start=0,
        char_end=len(text),
        excerpt=text,
        release_id=release_id,
        document_content_sha256="b" * 64,
        raw_storage_uri="s3://test/document",
        chunk_set_version="chunks-v1",
    )
    return EvidenceRef(
        evidence_id=f"evidence-{chunk_id}",
        evidence_type="DOCUMENT",
        release_id=release_id,
        content_sha256="a" * 64,
        created_at=datetime(2025, 1, 1, tzinfo=timezone.utc),
        producer_version="test",
        document=document,
    )


class DeterministicRetriever:
    def __init__(self, results):
        self.results = results
        self.queries = []

    def retrieve(self, query):
        self.queries.append(query)
        return self.results[query.query_text]


class GoldenContractFixture:
    """按标注投影结果的 boundary 替身；只验证 harness，不评价检索算法。"""

    def __init__(self, cases):
        self.cases = {case["query"]: case for case in cases}
        self.calls = 0

    def retrieve(self, query):
        self.calls += 1
        case = self.cases[query.query_text]
        if "no_evidence" in case["tags"]:
            return PolicyRetrievalResult("NO_EVIDENCE", query.release_id)
        items = []
        for chunk_id in case["expected_chunk_ids"]:
            items.append(
                evidence(
                    chunk_id,
                    case["expected_doc_ids"][0],
                    release_id=query.release_id,
                    document_type=(
                        query.document_types[0]
                        if query.document_types
                        else "charter"
                    ),
                    region=(
                        "全国"
                        if "national_policy" in case["tags"]
                        else query.scope.province
                    ),
                    category=query.scope.category,
                    batch=query.scope.batch,
                    school_id=(
                        query.school_ids[0] if query.school_ids else None
                    ),
                )
            )
        return PolicyRetrievalResult(
            "FOUND",
            query.release_id,
            tuple(items),
        )


class RetrievalDatasetTests(unittest.TestCase):
    def write_dataset(self, root: Path, case: dict) -> None:
        qa_path = root / "qa.jsonl"
        qa_bytes = (
            json.dumps(case, ensure_ascii=False, sort_keys=True) + "\n"
        ).encode("utf-8")
        qa_path.write_bytes(qa_bytes)
        manifest = {
            "dataset_version": "retrieval-test-v1",
            "retrieval_cases_file": "qa.jsonl",
            "retrieval_cases_sha256": hashlib.sha256(qa_bytes).hexdigest(),
            "dataset_sha256": hashlib.sha256(qa_bytes).hexdigest(),
            "case_count": 1,
            "created_at": "2026-11-19T00:00:00+08:00",
            "release_id": "rel-test",
            "owner": "Francis",
            "owner_status": "PENDING_SIGNOFF",
            "immutable": True,
        }
        (root / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    def valid_case(self) -> dict:
        return {
            "case_id": "case-001",
            "query": "湘潭大学转专业政策",
            "scope": {
                "province": "湖南",
                "application_year": 2025,
                "category": "物理类",
                "batch": "本科批",
            },
            "expected_chunk_ids": ["doc-001_c0001"],
            "expected_doc_ids": ["doc-001"],
            "must_exclude_sources": ["school-999"],
            "tags": ["charter", "school_major"],
            "criticality": "CRITICAL",
            "interference": [],
        }

    def test_dataset_hash_mismatch_is_rejected_before_retrieval(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.write_dataset(root, self.valid_case())
            with (root / "qa.jsonl").open("ab") as qa_file:
                qa_file.write(b"\n")

            with self.assertRaisesRegex(ValueError, "sha256"):
                load_retrieval_dataset(root)

    def test_first_retrieval_golden_set_is_thirty_agent_drafts(self):
        dataset = load_retrieval_dataset(
            ROOT
            / "data"
            / "golden"
            / "retrieval-hunan-2025-v0.2.0-draft"
        )

        self.assertEqual(len(dataset.cases), 30)
        self.assertEqual(dataset.manifest["owner_status"], "PENDING_SIGNOFF")
        self.assertEqual(
            {case["case_id"] for case in dataset.cases},
            {f"retrieval-{index:03d}" for index in range(1, 31)},
        )
        tags = {tag for case in dataset.cases for tag in case["tags"]}
        self.assertTrue(
            {
                "charter",
                "policy",
                "national_policy",
                "province_policy",
                "school_major",
                "no_evidence",
                "scope_conflict",
                "cross_province",
                "cross_year",
                "cross_category",
                "wrong_school",
            }
            <= tags
        )
        no_evidence = [
            case
            for case in dataset.cases
            if "no_evidence" in case["tags"]
        ]
        self.assertEqual(len(no_evidence), 2)
        self.assertTrue(
            all(
                not case["expected_chunk_ids"]
                and not case["expected_doc_ids"]
                for case in no_evidence
            )
        )
        for case in dataset.cases:
            self.assertIn("interference", case)
            for tag, kind in (
                ("cross_province", "province"),
                ("cross_year", "year"),
                ("cross_category", "category"),
                ("wrong_school", "school_id"),
            ):
                if tag in case["tags"]:
                    self.assertTrue(
                        any(
                            item["kind"] == kind
                            for item in case["interference"]
                        ),
                        f"{case['case_id']} lacks {kind} interference",
                    )

    def test_every_checked_in_golden_version_is_loadable(self):
        for dataset_dir in (ROOT / "data" / "golden").iterdir():
            if (
                not dataset_dir.is_dir()
                or not (dataset_dir / "manifest.json").exists()
            ):
                continue
            loaded = _load_checked_in_golden_dataset(dataset_dir)
            if loaded is None:
                continue
            kind, dataset = loaded
            if kind == "JOINT_EVALUATION":
                self.assertGreaterEqual(len(dataset.retrieval_cases), 30)
                self.assertEqual(len(dataset.e2e_cases), 10)
            elif kind == "CHARTER_RULE_EXTRACTION":
                self.assertEqual(
                    len(dataset.cases),
                    dataset.manifest["case_count"],
                )
            elif kind == "CHARTER_RULE_SET_MAPPING":
                self.assertEqual(
                    len(dataset.cases),
                    dataset.manifest["case_count"],
                )
            elif kind == "READONLY_INQUIRY":
                self.assertEqual(
                    len(dataset.cases),
                    dataset.manifest["case_count"],
                )
            elif kind == "AGENT_TRAJECTORY":
                self.assertEqual(
                    len(dataset.cases),
                    dataset.manifest["case_count"],
                )
            elif kind == "RETRIEVAL":
                self.assertEqual(
                    len(dataset.cases),
                    dataset.manifest["case_count"],
                )
            elif kind == "REPORT_EXPLAIN":
                self.assertEqual(
                    len(dataset.cases),
                    dataset.manifest["case_count"],
                )
            elif kind == "HISTORY_PROBABILITY":
                self.assertEqual(
                    dataset["case_count"],
                    dataset["manifest"]["case_count"],
                )
            else:
                self.fail(f"unhandled golden dataset kind: {kind}")

    def test_charter_golden_uses_its_immutable_loader(self):
        dataset_dir = (
            ROOT
            / "data"
            / "golden"
            / "charter-rule-extraction-hunan-2025-v0.2.0-draft"
        )

        kind, dataset = _load_checked_in_golden_dataset(dataset_dir)

        self.assertEqual(kind, "CHARTER_RULE_EXTRACTION")
        self.assertEqual(
            dataset.manifest["dataset_version"],
            dataset_dir.name,
        )
        self.assertTrue(dataset.manifest["immutable"])
        self.assertEqual(dataset.cases_sha256, dataset.manifest["cases_sha256"])
        self.assertEqual(
            dataset.dataset_sha256,
            dataset.manifest["dataset_sha256"],
        )
        self.assertEqual(len(dataset.cases), 18)
        with tempfile.TemporaryDirectory() as directory:
            copied = Path(directory) / dataset_dir.name
            shutil.copytree(dataset_dir, copied)
            with (copied / "cases.jsonl").open("ab") as cases_file:
                cases_file.write(b"\n")
            with self.assertRaisesRegex(
                ValueError,
                "CHARTER_RULE_GOLDEN_CASES_SHA256_MISMATCH",
            ):
                _load_checked_in_golden_dataset(copied)

    def test_v03_golden_set_contains_same_document_hard_negatives(self):
        dataset = load_retrieval_dataset(
            ROOT
            / "data"
            / "golden"
            / "retrieval-hunan-2025-v0.3.0-draft"
        )

        self.assertEqual(len(dataset.cases), 31)
        case = next(
            case
            for case in dataset.cases
            if case["case_id"] == "retrieval-031"
        )
        self.assertEqual(
            case["expected_chunk_ids"],
            ["doc_2025_8e5671c9b62d_c0004"],
        )
        self.assertEqual(len(case["must_exclude_chunk_ids"]), 7)

    def test_v04_separates_active_cases_from_known_pending_gaps(self):
        dataset = load_retrieval_dataset(
            ROOT
            / "data"
            / "golden"
            / "retrieval-hunan-2025-v0.4.0-draft"
        )

        statuses = {}
        for case in dataset.cases:
            status = case.get("evaluation_status", "ACTIVE")
            statuses[status] = statuses.get(status, 0) + 1
        self.assertEqual(
            statuses,
            {
                "ACTIVE": 25,
                "PENDING_RELEASE_BINDING": 2,
                "PENDING_RELEASE_REBUILD": 2,
                "PENDING_SEMANTIC_RELEVANCE": 2,
            },
        )
        remapped = {
            case["case_id"]: case["expected_chunk_ids"]
            for case in dataset.cases
            if case["case_id"] in {"retrieval-001", "retrieval-006"}
        }
        self.assertEqual(
            remapped,
            {
                "retrieval-001": ["doc_2025_eafdeb597333_c0007"],
                "retrieval-006": ["doc_2025_1a91a6f3cc9b_c0009"],
            },
        )

    def test_v04_fixture_evaluates_only_active_cases(self):
        dataset = load_retrieval_dataset(
            ROOT
            / "data"
            / "golden"
            / "retrieval-hunan-2025-v0.4.0-draft"
        )
        retriever = GoldenContractFixture(dataset.cases)

        report = evaluate_retrieval(
            dataset,
            retriever,
            mode="hybrid",
            as_of=AS_OF,
        )

        self.assertEqual(retriever.calls, 25)
        self.assertEqual(report.eligible_case_count, 25)
        self.assertEqual(report.skipped_case_count, 6)
        self.assertEqual(report.gate_status, "PASS")

    def test_only_real_runs_with_a_signed_owner_are_authoritative(self):
        self.assertFalse(
            is_authoritative_quality(
                {"owner_status": "PENDING_SIGNOFF"},
                fixture=False,
            )
        )
        self.assertFalse(
            is_authoritative_quality(
                {"owner_status": "SIGNED_OFF"},
                fixture=True,
            )
        )
        self.assertTrue(
            is_authoritative_quality(
                {"owner_status": "SIGNED_OFF"},
                fixture=False,
            )
        )

    def test_agent_draft_runs_end_to_end_through_the_retrieve_seam(self):
        dataset = load_retrieval_dataset(
            ROOT
            / "data"
            / "golden"
            / "retrieval-hunan-2025-v0.2.0-draft"
        )
        retriever = GoldenContractFixture(dataset.cases)

        report = evaluate_retrieval(
            dataset, retriever, mode="hybrid", as_of=AS_OF
        )

        self.assertEqual(retriever.calls, 30)
        self.assertEqual(report.eligible_case_count, 28)
        self.assertEqual(report.no_evidence_passed, 2)
        self.assertEqual(report.no_evidence_failed, 0)
        self.assertEqual(report.metrics.recall_at_5, 1.0)
        self.assertEqual(report.metrics.recall_at_20, 1.0)
        self.assertEqual(report.metrics.mrr, 1.0)
        self.assertEqual(report.metrics.scope_leak_rate, 0.0)
        self.assertEqual(report.gate_status, "PASS")

    def test_expected_and_must_exclude_sources_cannot_overlap(self):
        case = self.valid_case()
        case["must_exclude_sources"] = ["doc-001", "school-999"]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.write_dataset(root, case)

            with self.assertRaisesRegex(ValueError, "must_exclude_sources"):
                load_retrieval_dataset(root)

    def test_scope_values_are_validated_before_retrieval(self):
        case = self.valid_case()
        case["scope"]["province"] = "湖北"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.write_dataset(root, case)

            with self.assertRaisesRegex(ValueError, "scope.province"):
                load_retrieval_dataset(root)

    def test_required_case_fields_and_enums_are_validated(self):
        case = self.valid_case()
        case["criticality"] = "LOW"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.write_dataset(root, case)

            with self.assertRaisesRegex(ValueError, "criticality"):
                load_retrieval_dataset(root)

    def test_scope_conflict_tags_require_verifiable_interference_metadata(self):
        case = self.valid_case()
        case["tags"] = ["charter", "cross_province"]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.write_dataset(root, case)

            with self.assertRaisesRegex(ValueError, "interference"):
                load_retrieval_dataset(root)

    def test_scope_conflict_interference_reproduces_a_detectable_leak(self):
        dataset = load_retrieval_dataset(
            ROOT
            / "data"
            / "golden"
            / "retrieval-hunan-2025-v0.2.0-draft"
        )
        relevant = [
            case
            for case in dataset.cases
            if set(case["tags"])
            & {"cross_province", "cross_year", "cross_category", "wrong_school"}
        ]
        for case in relevant[:4]:
            item = case["interference"][0]
            changes = {}
            expected_kind = None
            if item["kind"] == "province":
                changes["region"] = item["value"]
                expected_kind = "province"
            elif item["kind"] == "year":
                changes["valid_from"] = date(item["value"], 1, 1)
                changes["valid_to"] = date(item["value"], 12, 31)
                expected_kind = "year"
            elif item["kind"] == "category":
                changes["category"] = item["value"]
                expected_kind = "category"
            elif item["kind"] == "school_id":
                changes["school_id"] = item["value"]
                expected_kind = "school"
            if expected_kind is None:
                continue
            results = {}
            for dataset_case in dataset.cases:
                if "no_evidence" in dataset_case["tags"]:
                    results[dataset_case["query"]] = PolicyRetrievalResult(
                        "NO_EVIDENCE",
                        dataset.manifest["release_id"],
                    )
                    continue
                results[dataset_case["query"]] = PolicyRetrievalResult(
                    "FOUND",
                    dataset.manifest["release_id"],
                    (
                        evidence(
                            dataset_case["expected_chunk_ids"][0],
                            dataset_case["expected_doc_ids"][0],
                            release_id=dataset.manifest["release_id"],
                            document_type=(
                                dataset_case["document_types"][0]
                                if dataset_case["document_types"]
                                else "charter"
                            ),
                            region=(
                                "全国"
                                if "national_policy" in dataset_case["tags"]
                                else dataset_case["scope"]["province"]
                            ),
                            category=dataset_case["scope"]["category"],
                            batch=dataset_case["scope"]["batch"],
                            school_id=(
                                dataset_case["school_ids"][0]
                                if dataset_case["school_ids"]
                                else None
                            ),
                        ),
                    ),
                )
            results[case["query"]] = PolicyRetrievalResult(
                "FOUND",
                dataset.manifest["release_id"],
                (
                    evidence(
                        case["expected_chunk_ids"][0],
                        case["expected_doc_ids"][0],
                        release_id=dataset.manifest["release_id"],
                    ),
                    evidence(
                        "interference",
                        "interference-doc",
                        release_id=dataset.manifest["release_id"],
                        **changes,
                    ),
                ),
            )
            retriever = DeterministicRetriever(results)

            report = evaluate_retrieval(
                dataset, retriever, mode="hybrid", as_of=AS_OF
            )

            matching_case = next(
                result
                for result in report.cases
                if result.case_id == case["case_id"]
            )
            self.assertIn(
                expected_kind,
                {leak["kind"] for leak in matching_case.scope_leaks},
            )
            self.assertEqual(report.gate_status, "FAIL")

    def test_authoritative_quality_gate_applies_mrr_threshold(self):
        cases = []
        for index in (1, 2):
            case = self.valid_case()
            case.update(
                case_id=f"case-{index:03d}",
                query=f"排名用例{index}",
                expected_chunk_ids=[f"chunk-{index}"],
                expected_doc_ids=[f"doc-{index}"],
                tags=["charter"],
            )
            cases.append(case)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            qa_path = root / "qa.jsonl"
            qa_bytes = "".join(
                json.dumps(case, ensure_ascii=False, sort_keys=True) + "\n"
                for case in cases
            ).encode("utf-8")
            qa_path.write_bytes(qa_bytes)
            manifest = {
                "dataset_version": "retrieval-test-v1",
                "retrieval_cases_file": "qa.jsonl",
                "retrieval_cases_sha256": hashlib.sha256(qa_bytes).hexdigest(),
                "dataset_sha256": hashlib.sha256(qa_bytes).hexdigest(),
                "case_count": 2,
                "created_at": "2026-11-19T00:00:00+08:00",
                "release_id": "rel-test",
                "owner": "Francis",
                "owner_status": "SIGNED_OFF",
                "immutable": True,
            }
            (root / "manifest.json").write_text(
                json.dumps(manifest, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            dataset = load_retrieval_dataset(root)

        retriever = DeterministicRetriever(
            {
                "排名用例1": PolicyRetrievalResult(
                    "FOUND",
                    "rel-test",
                    (
                        evidence("chunk-1", "doc-1"),
                        *(evidence(f"n1-{rank}", f"n1-doc-{rank}") for rank in range(4)),
                    ),
                ),
                "排名用例2": PolicyRetrievalResult(
                    "FOUND",
                    "rel-test",
                    (
                        *(evidence(f"n2-{rank}", f"n2-doc-{rank}") for rank in range(4)),
                        evidence("chunk-2", "doc-2"),
                    ),
                ),
            }
        )

        report = evaluate_retrieval(
            dataset,
            retriever,
            as_of=AS_OF,
            mode="keyword",
            authoritative_quality=True,
        )

        self.assertEqual(report.metrics.recall_at_5, 1.0)
        self.assertAlmostEqual(report.metrics.mrr, 0.6)
        self.assertTrue(report.quality_gate_applied)
        self.assertEqual(report.gate_status, "FAIL")

    def test_recall_mrr_and_no_evidence_use_the_contract_denominator(self):
        cases = []
        for index, (query, tags) in enumerate(
            (
                ("命中@5", ["charter"]),
                ("仅命中@20", ["charter"]),
                ("应无证据", ["no_evidence"]),
            ),
            start=1,
        ):
            case = self.valid_case()
            case.update(
                case_id=f"case-{index:03d}",
                query=query,
                expected_chunk_ids=(
                    [] if "no_evidence" in tags else [f"chunk-{index}"]
                ),
                expected_doc_ids=(
                    [] if "no_evidence" in tags else [f"doc-{index}"]
                ),
                tags=tags,
            )
            cases.append(case)

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            qa_path = root / "qa.jsonl"
            qa_bytes = (
                "".join(
                    json.dumps(case, ensure_ascii=False, sort_keys=True) + "\n"
                    for case in cases
                )
            ).encode("utf-8")
            qa_path.write_bytes(qa_bytes)
            manifest = {
                "dataset_version": "retrieval-test-v1",
                "retrieval_cases_file": "qa.jsonl",
                "retrieval_cases_sha256": hashlib.sha256(qa_bytes).hexdigest(),
                "dataset_sha256": hashlib.sha256(qa_bytes).hexdigest(),
                "case_count": 3,
                "created_at": "2026-11-19T00:00:00+08:00",
                "release_id": "rel-test",
                "owner": "Francis",
                "owner_status": "PENDING_SIGNOFF",
                "immutable": True,
            }
            (root / "manifest.json").write_text(
                json.dumps(manifest, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            dataset = load_retrieval_dataset(root)

        retriever = DeterministicRetriever(
            {
                "命中@5": PolicyRetrievalResult(
                    "FOUND",
                    "rel-test",
                    (
                        evidence("chunk-1", "doc-1"),
                        evidence("noise-a", "noise-a-doc"),
                    ),
                ),
                "仅命中@20": PolicyRetrievalResult(
                    "FOUND",
                    "rel-test",
                    tuple(
                        evidence(f"noise-{rank}", f"noise-doc-{rank}")
                        for rank in range(2, 7)
                    )
                    + (evidence("chunk-2", "doc-2"),),
                ),
                "应无证据": PolicyRetrievalResult("NO_EVIDENCE", "rel-test"),
            }
        )

        report = evaluate_retrieval(
            dataset, retriever, mode="keyword", as_of=AS_OF
        )

        self.assertEqual(len(retriever.queries), 3)
        self.assertEqual(
            [query.top_k for query in retriever.queries], [20, 20, 20]
        )
        self.assertEqual(report.metrics.recall_at_5, 0.5)
        self.assertEqual(report.metrics.recall_at_20, 1.0)
        self.assertAlmostEqual(report.metrics.mrr, (1.0 + 1.0 / 6.0) / 2.0)
        self.assertEqual(report.no_evidence_passed, 1)
        self.assertEqual(report.eligible_case_count, 2)
        self.assertEqual(report.gate_status, "FAIL")

    def test_scope_leaks_are_reported_per_case_and_fail_the_gate(self):
        case = self.valid_case()
        case.update(
            query="湘潭大学转专业政策",
            expected_chunk_ids=["chunk-1"],
            expected_doc_ids=["doc-1"],
            school_ids=["school-001"],
            document_types=["charter"],
            must_exclude_sources=["blocked-doc"],
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.write_dataset(root, case)
            dataset = load_retrieval_dataset(root)

        retriever = DeterministicRetriever(
            {
                "湘潭大学转专业政策": PolicyRetrievalResult(
                    "FOUND",
                    "rel-test",
                    (
                        evidence("chunk-1", "doc-1"),
                        evidence("cross-province", "doc-p", region="湖北"),
                        evidence(
                            "cross-year",
                            "doc-y",
                            valid_from=date(2024, 1, 1),
                            valid_to=date(2024, 12, 31),
                        ),
                        evidence(
                            "cross-category",
                            "doc-c",
                            category="历史类",
                        ),
                        evidence(
                            "wrong-school",
                            "doc-s",
                            school_id="school-999",
                        ),
                        evidence("wrong-release", "doc-r"),
                        evidence("wrong-type", "doc-t"),
                        evidence(
                            "missing-school",
                            "doc-m",
                            school_id=None,
                        ),
                        evidence("blocked", "blocked-doc"),
                    ),
                )
            }
        )
        result = retriever.results["湘潭大学转专业政策"]
        wrong_release = replace(
            result.evidence[5],
            release_id="rel-other",
            document=replace(
                result.evidence[5].document,
                release_id="rel-other",
            ),
        )
        wrong_type = replace(
            result.evidence[6],
            document=replace(
                result.evidence[6].document,
                document_type="policy",
                issuer_type="provincial",
            ),
        )
        retriever.results["湘潭大学转专业政策"] = replace(
            result,
            evidence=(
                *result.evidence[:5],
                wrong_release,
                wrong_type,
                result.evidence[7],
                result.evidence[8],
            ),
        )

        report = evaluate_retrieval(
            dataset, retriever, mode="keyword", as_of=AS_OF
        )

        self.assertEqual(report.metrics.recall_at_5, 1.0)
        self.assertEqual(report.metrics.scope_leak_rate, 1.0)
        self.assertEqual(report.gate_status, "FAIL")
        self.assertEqual(
            [leak["kind"] for leak in report.cases[0].scope_leaks],
            [
                "province",
                "year",
                "category",
                "school",
                "release",
                "document_type",
                "missing_school_identity",
                "must_exclude_source",
            ],
        )
        self.assertEqual(report.cases[0].first_diff["field"], "scope_leaks")

    def test_same_document_hard_negative_fails_the_case_and_gate(self):
        case = self.valid_case()
        case.update(
            expected_chunk_ids=["chunk-relevant"],
            expected_doc_ids=["doc-1"],
            must_exclude_chunk_ids=["chunk-irrelevant"],
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.write_dataset(root, case)
            dataset = load_retrieval_dataset(root)

        retriever = DeterministicRetriever(
            {
                case["query"]: PolicyRetrievalResult(
                    "FOUND",
                    "rel-test",
                    (
                        evidence("chunk-relevant", "doc-1"),
                        evidence("chunk-irrelevant", "doc-1"),
                    ),
                )
            }
        )
        report = evaluate_retrieval(
            dataset,
            retriever,
            mode="vector",
            as_of=AS_OF,
        )

        self.assertEqual(report.gate_status, "FAIL")
        self.assertEqual(
            report.cases[0].first_diff["field"],
            "hard_negative_chunk",
        )

    def test_non_active_evaluation_status_is_skipped_and_reported(self):
        case = self.valid_case()
        case["evaluation_status"] = "PENDING_RELEASE_BINDING"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.write_dataset(root, case)
            dataset = load_retrieval_dataset(root)

        retriever = DeterministicRetriever(
            {
                case["query"]: PolicyRetrievalResult(
                    "FOUND",
                    "rel-test",
                    (evidence("doc-001_c0001", "doc-001"),),
                )
            }
        )
        report = evaluate_retrieval(
            dataset,
            retriever,
            mode="vector",
            as_of=AS_OF,
        )

        self.assertEqual(retriever.queries, [])
        self.assertEqual(report.skipped_case_count, 1)
        self.assertEqual(
            report.skipped_case_reasons,
            {"PENDING_RELEASE_BINDING": 1},
        )

    def test_evidence_precision_detects_relevance_tail_filling(self):
        case = self.valid_case()
        case.update(
            expected_chunk_ids=["chunk-relevant"],
            expected_doc_ids=["doc-1"],
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.write_dataset(root, case)
            dataset = load_retrieval_dataset(root)

        retriever = DeterministicRetriever(
            {
                case["query"]: PolicyRetrievalResult(
                    "FOUND",
                    "rel-test",
                    (
                        evidence("chunk-relevant", "doc-1"),
                        evidence("chunk-tail-1", "doc-1"),
                        evidence("chunk-tail-2", "doc-1"),
                        evidence("chunk-tail-3", "doc-1"),
                        evidence("chunk-tail-4", "doc-1"),
                    ),
                )
            }
        )
        report = evaluate_retrieval(
            dataset,
            retriever,
            mode="vector",
            as_of=AS_OF,
        )

        self.assertAlmostEqual(
            report.metrics.evidence_precision_at_5,
            0.2,
        )
        self.assertAlmostEqual(
            report.metrics.irrelevant_evidence_rate,
            0.8,
        )

    def test_result_release_mismatch_fails_even_when_evidence_is_otherwise_valid(self):
        case = self.valid_case()
        case.update(
            expected_chunk_ids=["chunk-1"],
            expected_doc_ids=["doc-1"],
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.write_dataset(root, case)
            dataset = load_retrieval_dataset(root)

        retriever = DeterministicRetriever(
            {
                case["query"]: PolicyRetrievalResult(
                    "FOUND",
                    "rel-other",
                    (evidence("chunk-1", "doc-1"),),
                )
            }
        )

        report = evaluate_retrieval(
            dataset, retriever, mode="keyword", as_of=AS_OF
        )

        self.assertEqual(report.gate_status, "FAIL")
        self.assertIn(
            "result_release",
            {leak["kind"] for leak in report.cases[0].scope_leaks},
        )

    def test_scope_leak_uses_the_evaluation_date_not_only_the_year(self):
        case = self.valid_case()
        case.update(
            expected_chunk_ids=["not-yet-valid"],
            expected_doc_ids=["doc-not-yet-valid"],
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.write_dataset(root, case)
            dataset = load_retrieval_dataset(root)

        retriever = DeterministicRetriever(
            {
                case["query"]: PolicyRetrievalResult(
                    "FOUND",
                    "rel-test",
                    (
                        evidence(
                            "not-yet-valid",
                            "doc-not-yet-valid",
                            valid_from=date(2025, 12, 1),
                            valid_to=date(2025, 12, 31),
                        ),
                    ),
                )
            }
        )

        report = evaluate_retrieval(
            dataset,
            retriever,
            mode="keyword",
            as_of=AS_OF,
        )

        self.assertEqual(report.gate_status, "FAIL")
        self.assertIn(
            "year",
            {leak["kind"] for leak in report.cases[0].scope_leaks},
        )

    def test_retrieval_fault_becomes_a_failed_case_not_a_crashed_report(self):
        case = self.valid_case()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.write_dataset(root, case)
            dataset = load_retrieval_dataset(root)

        class FailingRetriever:
            def retrieve(self, query):
                raise PolicyRetrievalError(
                    "RETRIEVAL_UNAVAILABLE",
                    "deterministic unavailable",
                )

        report = evaluate_retrieval(
            dataset,
            FailingRetriever(),
            mode="keyword",
            as_of=AS_OF,
        )

        self.assertEqual(report.cases[0].status, "RETRIEVAL_UNAVAILABLE")
        self.assertEqual(report.cases[0].actual_evidence, ())
        self.assertEqual(report.cases[0].first_diff["field"], "retrieval_error")
        self.assertEqual(
            report.cases[0].first_diff["actual"]["reason"],
            "RETRIEVAL_UNAVAILABLE",
        )
        self.assertEqual(report.gate_status, "FAIL")

    def test_rerank_off_baseline_rejects_a_rerank_enabled_release(self):
        case = self.valid_case()
        case.update(expected_chunk_ids=["chunk-1"], expected_doc_ids=["doc-1"])
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.write_dataset(root, case)
            dataset = load_retrieval_dataset(root)

        retriever = DeterministicRetriever(
            {
                case["query"]: PolicyRetrievalResult(
                    "FOUND",
                    "rel-test",
                    (evidence("chunk-1", "doc-1"),),
                    PolicyRetrievalDiagnostics(rerank_enabled=True),
                )
            }
        )

        report = evaluate_retrieval(
            dataset,
            retriever,
            mode="hybrid",
            as_of=AS_OF,
            rerank_enabled=False,
        )

        self.assertEqual(report.gate_status, "FAIL")
        self.assertEqual(
            report.cases[0].first_diff["actual"]["reason"],
            "RERANK_MODE_MISMATCH",
        )

    def test_baseline_identity_and_required_run_fields_are_reproducible(self):
        case = self.valid_case()
        case.update(expected_chunk_ids=["chunk-1"], expected_doc_ids=["doc-1"])
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.write_dataset(root, case)
            dataset = load_retrieval_dataset(root)

        retriever = DeterministicRetriever(
            {
                case["query"]: PolicyRetrievalResult(
                    "FOUND",
                    "rel-test",
                    (evidence("chunk-1", "doc-1"),),
                )
            }
        )
        report = evaluate_retrieval(
            dataset, retriever, mode="hybrid", as_of=AS_OF
        )
        identity = {
            "git_sha": "0123456789abcdef",
            "source_tree_sha256": "f" * 64,
            "python_version": "3.11.0",
            "platform": "Linux",
        }
        retrieval = {
            "mode": "hybrid",
            "embedder": "deterministic-fixture-v1",
            "rerank_enabled": False,
            "rerank_model": None,
            "rrf_k": 60,
            "index_version": "fixture-index-v1",
            "as_of": "2025-11-19",
            "top_k": 20,
            "pool_k": 20,
        }
        run_identity = {
            "algorithm_config_version": "retrieval-algo-v1",
            "model_route_version": "fixture-route-v1",
            "price_table_version": "not-applicable-fixture",
            "verifier_version": "not-applicable-retrieval-fixture",
            "environment": identity,
            "hardware_profile": {
                "os": "Linux",
                "cpu_count": 8,
                "memory_bytes": 8589934592,
            },
            "baseline_eval_run_id": "eval_baseline",
        }

        first = build_baseline(
            report,
            dataset,
            code_identity=identity,
            retrieval_config=retrieval,
            run_identity=run_identity,
            generated_at="2026-11-19T12:00:00+08:00",
        )
        second = build_baseline(
            report,
            dataset,
            code_identity=identity,
            retrieval_config=retrieval,
            run_identity=run_identity,
            generated_at="2026-11-19T13:00:00+08:00",
        )

        self.assertEqual(first["eval_run_id"], second["eval_run_id"])
        self.assertEqual(first["result_sha256"], second["result_sha256"])
        self.assertEqual(
            first["dataset"]["sha256"],
            dataset.manifest["dataset_sha256"],
        )
        self.assertEqual(first["code_identity"]["git_sha"], identity["git_sha"])
        self.assertEqual(first["retrieval"]["embedder"], "deterministic-fixture-v1")
        self.assertFalse(first["retrieval"]["rerank_enabled"])
        self.assertEqual(first["retrieval"]["rrf_k"], 60)
        self.assertEqual(
            first["algorithm_config_version"],
            "retrieval-algo-v1",
        )
        self.assertEqual(first["model_route_version"], "fixture-route-v1")
        self.assertEqual(
            first["price_table_version"],
            "not-applicable-fixture",
        )
        self.assertEqual(
            first["verifier_version"],
            "not-applicable-retrieval-fixture",
        )
        self.assertEqual(
            first["hardware_profile"]["cpu_count"],
            8,
        )
        self.assertEqual(first["baseline_eval_run_id"], "eval_baseline")
        self.assertEqual(first["environment"], identity)
        self.assertEqual(
            first["cases"][0]["actual_evidence"][0]["chunk_id"], "chunk-1"
        )


@unittest.skipUnless(TEST_DSN, "ORCHESTRATOR_TEST_DSN is not set")
class RetrievalEvaluationPostgresTests(unittest.TestCase):
    dsn = TEST_DSN or ""

    def setUp(self):
        self.schema = "retrieval_eval_" + uuid4().hex
        self.conn = psycopg.connect(
            self.dsn,
            row_factory=dict_row,
            autocommit=True,
        )
        self.conn.execute(f'CREATE SCHEMA "{self.schema}"')
        self.conn.execute(f'SET search_path TO "{self.schema}", public')
        self.conn.execute(
            "CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public"
        )
        self.conn.execute(
            "CREATE EXTENSION IF NOT EXISTS pg_trgm WITH SCHEMA public"
        )
        for migration in (
            "migrations/00_schema.sql",
            "migrations/07_policy_chunk_trgm.sql",
            "migrations/08_release_and_run_foundation.sql",
            "migrations/15_policy_retrieval_release_scope.sql",
            "migrations/16_policy_vector_release_identity.sql",
            "migrations/17_policy_rerank_release_identity.sql",
            "migrations/18_policy_retrieval_config_identity.sql",
            "migrations/20_policy_relevance_policy.sql",
        ):
            self.apply_sql_file(migration)
        self.seed_release()

    def tearDown(self):
        try:
            self.conn.execute(
                f'DROP SCHEMA IF EXISTS "{self.schema}" CASCADE'
            )
        finally:
            self.conn.close()

    def apply_sql_file(self, relative_path):
        sql = (ROOT / relative_path).read_text(encoding="utf-8")
        for statement in sql.split(";"):
            statement = statement.strip()
            if statement:
                self.conn.execute(statement)

    def seed_release(self):
        self.conn.execute(
            """
            INSERT INTO release (
                release_id, status, manifest, manifest_sha256, published_at
            )
            VALUES (
                'rel-eval-test', 'PUBLISHED', '{}'::jsonb, %s, NOW()
            )
            """,
            ("1" * 64,),
        )
        document_sha256 = hashlib.sha256(b"eval fixture").hexdigest()
        self.conn.execute(
            """
            INSERT INTO policy_doc (
                id, title, issuer, effective_year, region, source_uri,
                raw_storage_uri, document_type, issuer_type, issuer_id,
                school_id, fetched_at, content_sha256
            )
            VALUES (
                'doc-eval', '湖南测试大学2025年招生章程', '湖南测试大学',
                2025, '湖南', 'https://example.invalid/eval',
                's3://bucket/eval.txt', 'charter', 'university',
                'issuer-eval', 'school-eval', NOW(), %s
            )
            """,
            (document_sha256,),
        )
        self.conn.execute(
            """
            INSERT INTO policy_chunk_set (
                chunk_set_version, doc_id, content_sha256, embedding_model,
                embedding_dim, index_version
            )
            VALUES (
                'chunks-eval', 'doc-eval', %s, 'deterministic-test',
                1024, 'idx-eval'
            )
            """,
            (document_sha256,),
        )
        text = "学生可以申请转专业。"
        self.conn.execute(
            """
            INSERT INTO policy_chunk (
                id, doc_id, chunk_set_version, section_path, text,
                text_sha256, char_start, char_end, embedding_model,
                embedding_dim, index_version
            )
            VALUES (
                'chunk-eval', 'doc-eval', 'chunks-eval',
                '第二章 > 转专业', %s, %s, 0, %s,
                'deterministic-test', 1024, 'idx-eval'
            )
            """,
            (
                text,
                hashlib.sha256(text.encode("utf-8")).hexdigest(),
                len(text),
            ),
        )
        self.conn.execute(
            """
            INSERT INTO policy_applicability (
                doc_id, regions, categories, batches, valid_from, valid_to
            )
            VALUES (
                'doc-eval', ARRAY['湖南'], ARRAY['物理类'],
                ARRAY['本科批'], DATE '2025-01-01', DATE '2025-12-31'
            )
            """
        )
        self.conn.execute(
            """
            INSERT INTO release_policy_doc (
                release_id, doc_id, chunk_set_version
            )
            VALUES ('rel-eval-test', 'doc-eval', 'chunks-eval')
            """
        )
        self.conn.execute(
            """
            INSERT INTO release_policy_index (
                release_id, embedding_model, embedding_dim, index_version
            ) VALUES (
                'rel-eval-test', 'deterministic-test', 1024, 'idx-eval'
            )
            """
        )
        self.conn.execute(
            """
            INSERT INTO release_policy_relevance (
                release_id, policy_version,
                min_vector_similarity, min_keyword_similarity
            ) VALUES (
                'rel-eval-test', 'eval-relevance-v1', 0.5, 0.1
            )
            """
        )
        self.conn.execute(
            """
            INSERT INTO release_policy_rerank (
                release_id, enabled, model_name,
                config_version, timeout_ms
            ) VALUES ('rel-eval-test', FALSE, NULL, NULL, NULL)
            """
        )
        from evidence.canonical import sha256_payload
        from eval.policy_snapshot import policy_snapshot_sha256
        from psycopg.types.json import Jsonb
        from rag.policy_snapshot_binding import (
            load_live_policy_snapshot,
        )

        snapshot = load_live_policy_snapshot(
            self.conn,
            "rel-eval-test",
            policy_as_of=AS_OF,
            top_k=5,
            pool_k=20,
        )
        manifest = {
            "policy_snapshot": snapshot,
            "policy_snapshot_sha256": policy_snapshot_sha256(
                snapshot
            ),
        }
        self.conn.execute(
            """
            UPDATE release
            SET manifest = %s,
                manifest_sha256 = %s
            WHERE release_id = 'rel-eval-test'
            """,
            (Jsonb(manifest), sha256_payload(manifest)),
        )

    def test_runner_uses_retrieve_policy_against_an_isolated_database(self):
        scope = {
            "province": "湖南",
            "application_year": 2025,
            "category": "物理类",
            "batch": "本科批",
        }
        cases = (
            {
                "case_id": "postgres-found",
                "query": "转专业",
                "scope": scope,
                "school_ids": ["school-eval"],
                "document_types": ["charter"],
                "expected_chunk_ids": ["chunk-eval"],
                "expected_doc_ids": ["doc-eval"],
                "must_exclude_sources": [],
                "tags": ["charter", "school_major"],
                "criticality": "CRITICAL",
            },
            {
                "case_id": "postgres-no-evidence",
                "query": "该校核工程专业体检要求",
                "scope": scope,
                "school_ids": ["school-eval"],
                "document_types": ["charter"],
                "expected_chunk_ids": [],
                "expected_doc_ids": [],
                "must_exclude_sources": [],
                "tags": ["no_evidence", "physical_exam"],
                "criticality": "CRITICAL",
            },
        )
        dataset = RetrievalDataset(
            manifest={
                "dataset_version": "retrieval-postgres-test-v1",
                "release_id": "rel-eval-test",
            },
            cases=cases,
        )
        retriever = RetrievePolicy(
            self.conn,
            today=lambda: date(2025, 11, 19),
        )

        report = evaluate_retrieval(
            dataset, retriever, mode="keyword", as_of=AS_OF
        )

        self.assertEqual(report.metrics.recall_at_5, 1.0)
        self.assertEqual(report.metrics.recall_at_20, 1.0)
        self.assertEqual(report.metrics.mrr, 1.0)
        self.assertEqual(report.metrics.scope_leak_rate, 0.0)
        self.assertEqual(report.no_evidence_passed, 1)
        self.assertEqual(report.gate_status, "PASS")


if __name__ == "__main__":
    unittest.main()
