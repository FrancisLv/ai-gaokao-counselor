"""报告解释评测用政策证据 fixture 的校验、解析与回放。"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
import hashlib
from typing import Any, Mapping


POLICY_EVIDENCE_FIXTURE_SCHEMA_VERSION = (
    "report-explain-policy-evidence-fixture-v1"
)
_SCHEMA_VERSION = POLICY_EVIDENCE_FIXTURE_SCHEMA_VERSION
_DOCUMENT_TYPES = frozenset({
    "charter",
    "policy",
    "physical_exam",
    "university_notice",
})
_ISSUER_TYPES = frozenset({
    "national",
    "provincial",
    "university",
})
_REQUIRED_EVIDENCE_TEXT_FIELDS = (
    "evidence_id",
    "doc_id",
    "chunk_id",
    "title",
    "document_type",
    "issuer",
    "issuer_type",
    "issuer_id",
    "source_uri",
    "raw_storage_uri",
    "section_path",
    "excerpt",
    "chunk_set_version",
)


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _text(value: Any, label: str) -> str:
    _require(
        isinstance(value, str) and bool(value.strip()),
        f"{label} is invalid",
    )
    return value


def _sha256(value: Any, label: str) -> str:
    _require(
        isinstance(value, str)
        and len(value) == 64
        and all(
            character in "0123456789abcdef"
            for character in value
        ),
        f"{label} is invalid",
    )
    return value


@dataclass(frozen=True, slots=True)
class PolicyEvidenceApplicabilityFixture:
    regions: tuple[str, ...]
    categories: tuple[str, ...]
    batches: tuple[str, ...]
    valid_from: date
    valid_to: date | None


@dataclass(frozen=True, slots=True)
class PolicyEvidenceItemFixture:
    evidence_id: str
    doc_id: str
    chunk_id: str
    title: str
    document_type: str
    issuer: str
    issuer_type: str
    issuer_id: str
    school_id: str | None
    source_uri: str
    raw_storage_uri: str
    section_path: str
    excerpt: str
    chunk_set_version: str
    document_content_sha256: str
    fetched_at: datetime
    char_start: int | None
    char_end: int | None
    applicability: PolicyEvidenceApplicabilityFixture

    def to_evidence_ref(self, *, release_id: str) -> Any:
        from rag.policy_retrieval import (
            DocumentApplicability,
            DocumentEvidence,
            EvidenceRef,
        )

        excerpt_sha256 = hashlib.sha256(
            self.excerpt.encode("utf-8")
        ).hexdigest()
        document = DocumentEvidence(
            doc_id=self.doc_id,
            chunk_id=self.chunk_id,
            title=self.title,
            document_type=self.document_type,
            issuer=self.issuer,
            issuer_type=self.issuer_type,
            issuer_id=self.issuer_id,
            school_id=self.school_id,
            source_uri=self.source_uri,
            fetched_at=self.fetched_at,
            applicability=DocumentApplicability(
                regions=self.applicability.regions,
                categories=self.applicability.categories,
                batches=self.applicability.batches,
                valid_from=self.applicability.valid_from,
                valid_to=self.applicability.valid_to,
            ),
            section_path=self.section_path,
            excerpt_sha256=excerpt_sha256,
            char_start=self.char_start,
            char_end=self.char_end,
            excerpt=self.excerpt,
            release_id=release_id,
            document_content_sha256=self.document_content_sha256,
            raw_storage_uri=self.raw_storage_uri,
            chunk_set_version=self.chunk_set_version,
        )
        return EvidenceRef(
            evidence_id=self.evidence_id,
            evidence_type="DOCUMENT",
            release_id=release_id,
            content_sha256=excerpt_sha256,
            created_at=self.fetched_at,
            producer_version="policy-retrieval-v1",
            document=document,
        )


def serialize_policy_evidence(result: Any) -> dict[str, Any]:
    """把已检索的 EvidenceRef 序列化为本 fixture 的稳定 JSON 形状。"""
    document = result.document
    applicability = document.applicability
    return {
        "evidence_id": result.evidence_id,
        "doc_id": document.doc_id,
        "chunk_id": document.chunk_id,
        "title": document.title,
        "document_type": document.document_type,
        "issuer": document.issuer,
        "issuer_type": document.issuer_type,
        "issuer_id": document.issuer_id,
        "school_id": document.school_id,
        "source_uri": document.source_uri,
        "raw_storage_uri": document.raw_storage_uri,
        "section_path": document.section_path,
        "excerpt": document.excerpt,
        "chunk_set_version": document.chunk_set_version,
        "document_content_sha256": (
            document.document_content_sha256
        ),
        "fetched_at": document.fetched_at.isoformat(),
        "char_start": document.char_start,
        "char_end": document.char_end,
        "applicability": {
            "regions": list(applicability.regions),
            "categories": list(applicability.categories),
            "batches": list(applicability.batches),
            "valid_from": applicability.valid_from.isoformat(),
            "valid_to": (
                applicability.valid_to.isoformat()
                if applicability.valid_to is not None
                else None
            ),
        },
    }


@dataclass(frozen=True, slots=True)
class PolicyEvidenceCaseFixture:
    status: str
    evidence: tuple[PolicyEvidenceItemFixture, ...]


@dataclass(frozen=True, slots=True)
class PolicyEvidenceFixture:
    schema_version: str
    release_id: str
    source_dataset: str
    policy_as_of: date
    cases: tuple[tuple[str, PolicyEvidenceCaseFixture], ...]

    @property
    def case_ids(self) -> frozenset[str]:
        return frozenset(case_id for case_id, _entry in self.cases)

    def case(self, case_id: str) -> PolicyEvidenceCaseFixture | None:
        for current_case_id, entry in self.cases:
            if current_case_id == case_id:
                return entry
        return None


def _parse_applicability(
    raw: Any,
    *,
    label: str,
) -> PolicyEvidenceApplicabilityFixture:
    _require(
        isinstance(raw, Mapping),
        f"{label}.applicability is invalid",
    )
    values: dict[str, tuple[str, ...]] = {}
    for field in ("regions", "categories", "batches"):
        raw_values = raw.get(field)
        _require(
            isinstance(raw_values, list)
            and bool(raw_values)
            and all(
                isinstance(value, str) and bool(value.strip())
                for value in raw_values
            ),
            f"{label}.applicability.{field} is invalid",
        )
        values[field] = tuple(
            value.strip() for value in raw_values
        )
    try:
        valid_from = date.fromisoformat(
            str(raw.get("valid_from") or "")
        )
        raw_valid_to = raw.get("valid_to")
        valid_to = (
            date.fromisoformat(str(raw_valid_to))
            if raw_valid_to is not None
            else None
        )
    except ValueError as exc:
        raise ValueError(
            f"{label}.applicability validity is invalid"
        ) from exc
    _require(
        valid_to is None or valid_to >= valid_from,
        f"{label}.applicability valid_to precedes valid_from",
    )
    return PolicyEvidenceApplicabilityFixture(
        regions=values["regions"],
        categories=values["categories"],
        batches=values["batches"],
        valid_from=valid_from,
        valid_to=valid_to,
    )


def _parse_evidence_item(
    raw: Any,
    *,
    label: str,
) -> PolicyEvidenceItemFixture:
    _require(
        isinstance(raw, Mapping),
        f"{label} must be an object",
    )
    text_values = {
        field: _text(raw.get(field), f"{label}.{field}")
        for field in _REQUIRED_EVIDENCE_TEXT_FIELDS
    }
    _require(
        raw["document_type"] in _DOCUMENT_TYPES,
        f"{label}.document_type is unsupported",
    )
    _require(
        raw["issuer_type"] in _ISSUER_TYPES,
        f"{label}.issuer_type is unsupported",
    )
    excerpt = text_values["excerpt"]
    _require(
        len(excerpt) <= 600,
        f"{label}.excerpt exceeds retrieval limit",
    )
    document_content_sha256 = _sha256(
        raw.get("document_content_sha256"),
        f"{label}.document_content_sha256",
    )
    try:
        fetched_at = datetime.fromisoformat(
            str(raw.get("fetched_at") or "")
        )
    except ValueError as exc:
        raise ValueError(
            f"{label}.fetched_at is invalid"
        ) from exc
    _require(
        fetched_at.tzinfo is not None,
        f"{label}.fetched_at requires timezone",
    )
    school_id = raw.get("school_id")
    if school_id is not None:
        school_id = _text(school_id, f"{label}.school_id")
    char_start = raw.get("char_start")
    char_end = raw.get("char_end")
    _require(
        (char_start is None) == (char_end is None),
        f"{label} character locator is incomplete",
    )
    if char_start is not None:
        _require(
            not isinstance(char_start, bool)
            and not isinstance(char_end, bool)
            and isinstance(char_start, int)
            and isinstance(char_end, int)
            and char_start >= 0
            and char_end - char_start == len(excerpt),
            f"{label} character locator is invalid",
        )
    applicability = _parse_applicability(
        raw.get("applicability"),
        label=label,
    )
    return PolicyEvidenceItemFixture(
        evidence_id=text_values["evidence_id"],
        doc_id=text_values["doc_id"],
        chunk_id=text_values["chunk_id"],
        title=text_values["title"],
        document_type=text_values["document_type"],
        issuer=text_values["issuer"],
        issuer_type=text_values["issuer_type"],
        issuer_id=text_values["issuer_id"],
        school_id=school_id,
        source_uri=text_values["source_uri"],
        raw_storage_uri=text_values["raw_storage_uri"],
        section_path=text_values["section_path"],
        excerpt=excerpt,
        chunk_set_version=text_values["chunk_set_version"],
        document_content_sha256=document_content_sha256,
        fetched_at=fetched_at,
        char_start=char_start,
        char_end=char_end,
        applicability=applicability,
    )


def parse_policy_evidence_fixture(
    payload: Mapping[str, Any],
    *,
    expected_release_id: str | None = None,
    expected_case_ids: set[str] | None = None,
) -> PolicyEvidenceFixture:
    """一次校验并解析 fixture，后续回放不再依赖原始字符串键。"""
    _require(
        isinstance(payload, Mapping),
        "policy evidence fixture must be an object",
    )
    _require(
        payload.get("schema_version") == _SCHEMA_VERSION,
        "policy evidence fixture schema_version is unsupported",
    )
    release_id = _text(
        payload.get("release_id"),
        "policy evidence fixture release_id",
    )
    _require(
        expected_release_id is None
        or release_id == expected_release_id,
        "policy evidence fixture release_id does not match manifest",
    )
    source_dataset = _text(
        payload.get("source_dataset"),
        "policy evidence fixture source_dataset",
    )
    try:
        policy_as_of = date.fromisoformat(
            str(payload.get("policy_as_of") or "")
        )
    except ValueError as exc:
        raise ValueError(
            "policy evidence fixture policy_as_of is invalid"
        ) from exc
    raw_cases = payload.get("cases")
    _require(
        isinstance(raw_cases, Mapping) and bool(raw_cases),
        "policy evidence fixture cases are invalid",
    )
    _require(
        expected_case_ids is None
        or set(raw_cases) == expected_case_ids,
        "policy evidence fixture cases do not match dataset cases",
    )
    cases: list[tuple[str, PolicyEvidenceCaseFixture]] = []
    for raw_case_id, raw_entry in raw_cases.items():
        case_id = _text(
            raw_case_id,
            "policy evidence fixture case_id",
        )
        _require(
            isinstance(raw_entry, Mapping),
            f"{case_id}: policy evidence entry is invalid",
        )
        status = raw_entry.get("status")
        raw_evidence = raw_entry.get("evidence")
        _require(
            status in {"FOUND", "NO_EVIDENCE"},
            f"{case_id}: policy evidence status is unsupported",
        )
        _require(
            isinstance(raw_evidence, list),
            f"{case_id}: policy evidence must be a list",
        )
        _require(
            status != "FOUND" or bool(raw_evidence),
            f"{case_id}: FOUND policy evidence cannot be empty",
        )
        _require(
            status != "NO_EVIDENCE" or not raw_evidence,
            f"{case_id}: NO_EVIDENCE policy fixture must be empty",
        )
        evidence = tuple(
            _parse_evidence_item(
                raw_item,
                label=f"{case_id}.evidence[{index}]",
            )
            for index, raw_item in enumerate(raw_evidence)
        )
        cases.append((
            case_id,
            PolicyEvidenceCaseFixture(
                status=str(status),
                evidence=evidence,
            ),
        ))
    return PolicyEvidenceFixture(
        schema_version=_SCHEMA_VERSION,
        release_id=release_id,
        source_dataset=source_dataset,
        policy_as_of=policy_as_of,
        cases=tuple(cases),
    )


class PolicyEvidenceFixtureRetriever:
    """按 fixture 回放政策检索结果，仍通过报告解释公共入口消费。"""

    def __init__(
        self,
        *,
        case: PolicyEvidenceCaseFixture,
        release_id: str,
    ) -> None:
        self._case = case
        self._release_id = release_id

    async def retrieve(self, query: Any) -> Any:
        from rag.policy_retrieval import PolicyRetrievalResult

        if (
            str(getattr(query, "release_id", ""))
            != self._release_id
        ):
            return PolicyRetrievalResult(
                status="RELEASE_UNAVAILABLE",
                release_id=self._release_id,
            )
        if self._case.status != "FOUND":
            return PolicyRetrievalResult(
                status="NO_EVIDENCE",
                release_id=self._release_id,
            )
        return PolicyRetrievalResult(
            status="FOUND",
            release_id=self._release_id,
            evidence=tuple(
                item.to_evidence_ref(release_id=self._release_id)
                for item in self._case.evidence
            ),
        )


def policy_evidence_fixture_retriever(
    fixture: PolicyEvidenceFixture | None,
    *,
    case_id: str,
    release_id: str,
) -> PolicyEvidenceFixtureRetriever | None:
    if fixture is None:
        return None
    case = fixture.case(case_id)
    if case is None:
        return None
    return PolicyEvidenceFixtureRetriever(
        case=case,
        release_id=release_id,
    )
