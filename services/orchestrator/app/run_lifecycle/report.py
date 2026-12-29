"""确定性正式报告：把已验证的算法产物转换为最终 Claims 与证据包。"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import date, datetime
import math
import re
from typing import Any, Protocol

from evidence import (
    Claim,
    DerivedEvidence,
    EvidencePackage,
    EvidenceRef,
    FormalGateContext,
    NormalizedFact,
    PolicyReferenceEvidence,
    QualificationCoverage,
    QualificationGroup,
    QualificationMajor,
    QualificationSummary,
    RenderedBinding,
    RequiredNotice,
    StructuredBusinessKey,
    StructuredEvidence,
    VerificationScope,
)
from evidence.canonical import normalize_sample_years
from evidence.normalization import (
    render_derived_value,
    sha256_text,
    text_exceeds_admission_boundary,
)
from app.run_lifecycle.formal import payload_sha256
from app.run_lifecycle.candidate_disposition import (
    formal_qualification_results,
)
from app.run_lifecycle.percent_format import format_whole_percent
from app.run_lifecycle.release_runtime import (
    PROBABILITY_ALGORITHM_V1,
    PROBABILITY_ALGORITHM_V2,
)


REPORT_VERSION = "m5b-report-v1"
REPORT_PRODUCER_VERSION = "report-renderer-v1"
REPORT_NARRATIVE_NOTE_CLAIM_ID = "claim:report-narrative-note"
REQUIRED_NOTICE_TEXTS = {
    "DISCLAIMER": (
        "本方案仅供志愿参考，不构成录取保证。"
        "若专业适用绘画基础要求，判断依据为考生自述，"
        "最终录取仍以学校审核为准。"
    ),
    "RISK_NOTICE": (
        "录取概率为历史估计，存在滑档风险；"
        "含硬性资格不合格专业的院校专业组已整组排除，不进入本方案；"
        "当前版本不支持艺术类、体育类和定向类招生，也不支持"
        "国家专项、地方专项和高校专项计划，"
        "这些招生类型和专项计划专业组不会进入本方案。该限制表示系统暂未覆盖，"
        "不代表考生不具备专项资格。"
    ),
    "NO_ADMISSION_GUARANTEE": "不保证录取。",
}


@dataclass(frozen=True, slots=True)
class ReportMajor:
    major_code: str
    major_name: str
    subject_req: str
    duration: str
    min_score: int | None
    min_rank: int | None
    reference_year: int | None
    admission_probability: float | None
    probability_data_years: int
    probability_sample_years: tuple[int, ...]
    plan_count: int | None
    tuition: float | None
    recommended: bool
    recommendation_rank: int
    selectable: bool
    unavailable_reason: str


@dataclass(frozen=True, slots=True)
class ReportHistoryRecord:
    year: int
    min_score: int | None
    min_rank: int | None
    total_count: int | None
    mapping_method: str
    mapping_confidence: float


@dataclass(frozen=True, slots=True)
class ReportProbabilityYearBasis:
    year: int
    history_percentile: float
    difference: float
    hit_strength: float
    time_weight: float
    critical: bool
    mapping_method: str
    mapping_confidence: float


@dataclass(frozen=True, slots=True)
class ReportProbabilityBasis:
    raw_probability: float
    years: tuple[ReportProbabilityYearBasis, ...]
    valid_years: tuple[int, ...]
    missing_years: tuple[int, ...]
    window_years: int
    decay_factor: float
    critical_margin: float
    hit_strength_band_width: float
    rush_threshold: float
    stable_threshold: float
    safe_threshold: float
    min_safe_guard_years: int
    min_mapping_confidence: float
    high_confidence_years: int
    report_year: int


@dataclass(frozen=True, slots=True)
class ReportStrategyTierGate:
    safe_tier_eligible: bool
    safe_guard_eligible: bool
    blocking_reasons: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ReportPolicyReference:
    policy_reference_id: str
    policy_identity_id: str
    policy_title: str
    document_number: str
    issuers: tuple[str, ...]
    revision_id: str
    revision_label: str
    clause_id: str
    clause_path: str
    clause_heading: str
    clause_text: str
    official_url: str
    official_view_url: str
    backup_url: str
    link_state: str
    revision_sha256: str
    clause_sha256: str


@dataclass(frozen=True, slots=True)
class ReportEligibilityAdvisory:
    advisory_id: str
    advisory_key: str
    kind: str
    label: str
    condition_text: str
    message: str
    severity: str
    source_unit_id: str
    evidence_quote: str
    scope_basis: str
    major_group: str
    major_code: str
    major_name: str
    display_state: str
    content_sha256: str
    policy_references: tuple[ReportPolicyReference, ...] = ()
    university_code: str = ""
    university_id: int = 0


@dataclass(frozen=True, slots=True)
class ReportCandidate:
    identity: str
    university_id: int
    university_code: str
    university_name: str
    major_group: str
    final_rank: int
    probability: float
    strategy_tier: str
    utility_score: float | None
    majors: tuple[ReportMajor, ...]
    history: tuple[ReportHistoryRecord, ...]
    plan_count: int | None
    previous_plan_count: int | None
    plan_adjust_factor: float | None
    probability_algorithm_version: str = ""
    probability_parameter_version: str = ""
    probability_basis: ReportProbabilityBasis | None = None
    estimation_confidence: str = ""
    data_quality_risks: tuple[str, ...] = ()
    strategy_tier_gate: ReportStrategyTierGate | None = None
    school_id: str = ""

    @property
    def subject(self) -> str:
        return f"{self.university_name} {self.major_group}专业组".strip()


@dataclass(frozen=True, slots=True)
class ReportNarrativeRequest:
    principal_id: str
    session_id: str
    run_id: str
    release_id: str
    profile_version: str
    result_version: str
    candidate_count: int
    scope_label: str
    forbidden_fragments: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ReportNarrative:
    overview: str
    candidate_reasons: tuple[str, ...]
    note: str | None = None


class ReportNarrativeWriter(Protocol):
    async def compose(
        self,
        request: ReportNarrativeRequest,
    ) -> ReportNarrative: ...


class ReportNarrativeViolation(ValueError):
    """模型返回了可能改变确定性事实或协议边界的叙事。"""


class ReportNarrativeUnavailable(RuntimeError):
    """报告模型暂时不可用，可以退回确定性叙事。"""

    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(reason)


class ReportNarrativeRewriteRequired(RuntimeError):
    """叙事内容格式不合格，但未越过事实边界，可在上限内重写。"""

    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(reason)


_DIGIT = re.compile(r"[0-9０-９]")
_TEMPLATE_TOKENS = ("{{", "}}", "${")
_GUARANTEE_PATTERNS = (
    "保证录取",
    "包录取",
    "一定录取",
    "必录取",
    "100%录取",
    "100％录取",
)
_ELIGIBILITY_ASSERTION_PATTERNS = (
    "可以报考",
    "可报考",
    "能够报考",
    "符合报考条件",
    "不能报考",
    "不可报考",
    "不予报考",
    "不符合报考条件",
    "资格通过",
    "资格合格",
    "资格不合格",
    "资格状态为PASS",
    "资格状态为FAIL",
    "资格状态为UNKNOWN",
)


def apply_report_narrative(
    *,
    package: EvidencePackage,
    report: dict[str, Any],
    request: ReportNarrativeRequest,
    narrative: ReportNarrative,
) -> tuple[EvidencePackage, dict[str, Any]]:
    validate_report_narrative(
        package=package,
        report=report,
        request=request,
        narrative=narrative,
    )
    candidate_sections = [
        section
        for section in report["sections"]
        if section["section_key"].startswith("candidate:")
    ]
    reason_by_key = {
        section["section_key"]: reason
        for section, reason in zip(
            candidate_sections,
            narrative.candidate_reasons,
            strict=True,
        )
    }
    if narrative.note is not None:
        package = replace(
            package,
            claims=tuple(
                sorted(
                    (
                        *package.claims,
                        Claim(
                            claim_id=REPORT_NARRATIVE_NOTE_CLAIM_ID,
                            claim_type="DOCUMENT_FACT",
                            criticality="NORMAL",
                            normalized=NormalizedFact(
                                subject="报告叙事",
                                predicate="supplementary_note",
                                object=narrative.note,
                                unit=None,
                            ),
                            rendered_text=narrative.note,
                            evidence_refs=(),
                            rendered_bindings=(),
                        ),
                    ),
                    key=lambda claim: claim.claim_id,
                )
            ),
        )
    sections = []
    for section in report["sections"]:
        current = dict(section)
        if current["section_key"] == "plan":
            sections.append(
                {
                    "section_key": "narrative",
                    "title": "方案说明",
                    "body": narrative.overview,
                }
            )
        if current["section_key"].startswith("candidate:"):
            current["body"] = (
                f"{current['body']}"
                f"{reason_by_key[current['section_key']]}"
            )
        sections.append(current)
    return package, {
        **report,
        "generation_mode": "LLM_ASSISTED",
        "sections": sections,
    }


def filter_stripped_report_claims(
    report: dict[str, Any],
    stripped_claim_ids: tuple[str, ...],
) -> dict[str, Any]:
    stripped = set(stripped_claim_ids)
    return {
        **report,
        "claim_ids": [
            claim_id
            for claim_id in report.get("claim_ids", ())
            if claim_id not in stripped
        ],
    }


def validate_report_narrative(
    *,
    package: EvidencePackage,
    report: dict[str, Any],
    request: ReportNarrativeRequest,
    narrative: ReportNarrative,
) -> None:
    if type(narrative) is not ReportNarrative:
        raise ReportNarrativeViolation("报告模型返回了未注册的响应结构")
    if (
        not isinstance(narrative.overview, str)
        or not isinstance(narrative.candidate_reasons, tuple)
        or not all(isinstance(reason, str) for reason in narrative.candidate_reasons)
        or (
            narrative.note is not None
            and not isinstance(narrative.note, str)
        )
    ):
        raise ReportNarrativeViolation("报告模型响应字段类型无效")
    candidate_sections = [
        section
        for section in report["sections"]
        if section["section_key"].startswith("candidate:")
    ]
    if len(candidate_sections) != request.candidate_count:
        raise ReportNarrativeViolation("报告叙事候选数量不一致")
    if len(narrative.candidate_reasons) != request.candidate_count:
        raise ReportNarrativeViolation("报告叙事候选数量不一致")
    evidence_ids = {
        ref.evidence_id
        for claim in package.claims
        for ref in claim.evidence_refs
    }
    forbidden_fragments = tuple(
        sorted(
            {
                *(
                    fragment.strip()
                    for fragment in request.forbidden_fragments
                    if fragment and fragment.strip()
                ),
                *evidence_ids,
            },
            key=lambda item: (-len(item), item),
        )
    )
    texts = (narrative.overview, *narrative.candidate_reasons)
    if narrative.note is not None:
        texts = (*texts, narrative.note)
    for text in texts:
        normalized = text.strip()
        if not normalized or len(normalized) > 500:
            raise ReportNarrativeViolation("报告叙事长度无效")
        if any(character in normalized for character in ("\x00", "\r", "\n")):
            raise ReportNarrativeViolation("报告叙事包含控制字符")
        if any(token in normalized for token in _TEMPLATE_TOKENS):
            raise ReportNarrativeViolation("报告叙事包含模板控制符")
        if _DIGIT.search(normalized):
            raise ReportNarrativeViolation("报告叙事不得包含数值")
        if (
            any(pattern in normalized for pattern in _GUARANTEE_PATTERNS)
            or text_exceeds_admission_boundary(normalized)
        ):
            raise ReportNarrativeViolation("报告叙事不得承诺录取")
        if any(
            pattern in normalized
            for pattern in _ELIGIBILITY_ASSERTION_PATTERNS
        ):
            raise ReportNarrativeViolation("报告叙事不得决定资格状态")
        if any(fragment in normalized for fragment in forbidden_fragments):
            raise ReportNarrativeViolation("报告叙事不得改写候选或证据身份")


def apply_report_fallback(
    report: dict[str, Any],
    *,
    reason: str,
) -> dict[str, Any]:
    sections = []
    for section in report["sections"]:
        current = dict(section)
        if current["section_key"] == "risk":
            current["body"] = (
                "生成质量降级：报告模型暂不可用，以下事实均由确定性模板生成。"
                f"{current['body']}"
            )
        sections.append(current)
    return {
        **report,
        "generation_mode": "DETERMINISTIC_FALLBACK",
        "degradation_reason": reason,
        "sections": sections,
    }


def build_formal_report(
    *,
    preview: dict[str, Any],
    artifact: dict[str, Any],
    scope: VerificationScope,
    applicable_as_of: date,
    created_at: datetime,
    eligibility_advisories: tuple[ReportEligibilityAdvisory, ...] = (),
) -> tuple[EvidencePackage, dict[str, Any]]:
    """从不可变算法结果生成报告、Claims、必需说明和证据注册表。"""
    qualification = _qualification_from_artifact(artifact)
    candidate_dispositions = preview.get(
        "candidate_dispositions"
    )
    if not isinstance(candidate_dispositions, list):
        # 兼容尚未迁移的旧调用：资格处置只作为展示输入，
        # 不进入正式门禁证据包。
        candidate_dispositions = artifact.get(
            "candidate_dispositions"
        )
    notices = _required_notices(
        artifact=artifact,
        scope=scope,
        created_at=created_at,
    )
    claims, derived_refs = _algorithm_claims(
        preview=preview,
        artifact=artifact,
        scope=scope,
        created_at=created_at,
    )
    applicable_advisories = _applicable_report_advisories(
        eligibility_advisories,
        _normalize_report_candidates(preview),
    )
    policy_references = _policy_reference_evidence(
        applicable_advisories,
    )
    registry = tuple(
        sorted(
            (
                *derived_refs,
                *(
                    ref
                    for notice in notices
                    for ref in notice.evidence_refs
                ),
            ),
            key=lambda ref: ref.evidence_id,
        )
    )
    gate_context = FormalGateContext(
        context_version="formal-gate-v1",
        release_id=artifact["release_id"],
        profile_version=artifact["profile_version"],
        result_version=preview["result_version"],
        algorithm_config_version=artifact["algorithm_config_version"],
        algorithm_config_sha256=artifact["algorithm_config_sha256"],
        verifier_version=artifact["verifier_version"],
        applicable_as_of=applicable_as_of,
        qualification=qualification,
        required_notices=notices,
    )
    package = EvidencePackage(
        release_id=artifact["release_id"],
        profile_version=artifact["profile_version"],
        result_version=preview["result_version"],
        verifier_version=artifact["verifier_version"],
        scope=scope,
        claims=claims,
        evidence_registry=registry,
        applicable_as_of=gate_context.applicable_as_of,
        gate_context=gate_context,
        policy_references=policy_references,
    )
    return package, _report_payload(
        preview=preview,
        scope=scope,
        qualification=qualification,
        notices=notices,
        claims=claims,
        eligibility_advisories=applicable_advisories,
        candidate_dispositions=candidate_dispositions,
    )


def _algorithm_claims(
    *,
    preview: dict[str, Any],
    artifact: dict[str, Any],
    scope: VerificationScope,
    created_at: datetime,
) -> tuple[tuple[Claim, ...], tuple[EvidenceRef, ...]]:
    basis = preview["audit_basis"]
    sample_years = normalize_sample_years(
        tuple(int(year) for year in basis.get("sample_years", ()))
    )
    if not sample_years:
        raise ValueError("正式报告缺少算法样本年份")
    input_snapshot_sha256 = payload_sha256(
        {
            "release_id": artifact["release_id"],
            "profile_version": artifact["profile_version"],
            "audit_basis": basis,
            "wishlist": preview["wishlist"],
            "eligibility": preview["eligibility"],
        }
    )
    profile_version = artifact["profile_version"]
    release_id = artifact["release_id"]
    config_sha256 = artifact["algorithm_config_sha256"]

    claims: list[Claim] = []
    refs: list[EvidenceRef] = []
    candidates = _normalize_report_candidates(preview)

    def add_derived(
        *,
        operation_id: str,
        subject: str,
        predicate: str,
        value,
        unit: str,
        precision: int,
        rendered_text: str,
        algorithm_name: str = "weighted_hit",
        evidence_years: tuple[int, ...] | None = None,
    ) -> None:
        claim_sample_years = evidence_years or sample_years
        artifact_hash = payload_sha256(
            {
                "operation_id": operation_id,
                "algorithm": algorithm_name,
                "algorithm_version": artifact["algorithm_config_version"],
                "config_sha256": config_sha256,
                "input_snapshot_sha256": input_snapshot_sha256,
                "profile_version": profile_version,
                "release_id": release_id,
                "sample_years": claim_sample_years,
                "output_field": predicate,
                "output_value": value,
                "unit": unit,
                "precision": precision,
            }
        )
        derived = DerivedEvidence(
            operation_id=operation_id,
            algorithm=algorithm_name,
            algorithm_version=artifact["algorithm_config_version"],
            config_sha256=config_sha256,
            input_snapshot_sha256=input_snapshot_sha256,
            profile_version=profile_version,
            release_id=release_id,
            sample_years=claim_sample_years,
            output_field=predicate,
            output_value=value,
            unit=unit,
            precision=precision,
            artifact_sha256=artifact_hash,
            assumptions=("使用同 release 的算法输入快照确定性生成",),
            warnings=("录取概率为历史估计，不构成录取保证。",),
        )
        evidence_id = f"derived:{operation_id}"
        ref = EvidenceRef(
            evidence_id=evidence_id,
            evidence_type="DERIVED",
            release_id=release_id,
            content_sha256=artifact_hash,
            created_at=created_at,
            producer_version=REPORT_PRODUCER_VERSION,
            derived=derived,
        )
        rendered_object = render_derived_value(value, precision)
        rendered_years = "、".join(str(year) for year in claim_sample_years)
        claim = Claim(
            claim_id=f"claim:{operation_id}",
            claim_type="DERIVED_FACT",
            criticality="CRITICAL",
            normalized=NormalizedFact(
                subject=subject,
                predicate=predicate,
                object=value,
                unit=unit,
                sample_years=claim_sample_years,
                precision=precision,
            ),
            rendered_text=rendered_text,
            evidence_refs=(ref,),
            rendered_bindings=(
                RenderedBinding(
                    fact_path="normalized.object",
                    rendered_text=rendered_object,
                    evidence_id=evidence_id,
                ),
                RenderedBinding(
                    fact_path="normalized.unit",
                    rendered_text=unit,
                    evidence_id=evidence_id,
                ),
                RenderedBinding(
                    fact_path="normalized.sample_years",
                    rendered_text=rendered_years,
                    evidence_id=evidence_id,
                ),
            ),
        )
        claims.append(claim)
        refs.append(ref)

    rank = int(preview["rank"])
    add_derived(
        operation_id="rank",
        subject=f"{scope.province}{scope.category}考生",
        predicate="rank",
        value=rank,
        unit="名",
        precision=0,
        rendered_text=(
            f"{scope.province}{scope.category}考生位次为 {rank} 名，"
            f"样本年份为 {'、'.join(str(year) for year in sample_years)}。"
        ),
        algorithm_name="rank_conversion",
    )

    for candidate in candidates:
        identity = candidate.identity
        subject = candidate.subject
        probability = candidate.probability
        years_text = "、".join(str(year) for year in sample_years)
        add_derived(
            operation_id=f"candidate:{identity}:probability",
            subject=subject,
            predicate="probability",
            value=probability,
            unit="比例",
            precision=2,
            rendered_text=(
                f"{subject}录取概率为 {render_derived_value(probability, 2)} 比例，"
                f"样本年份为 {years_text}。"
            ),
        )
        add_derived(
            operation_id=f"candidate:{identity}:final_rank",
            subject=subject,
            predicate="final_rank",
            value=candidate.final_rank,
            unit="位",
            precision=0,
            rendered_text=(
                f"{subject}最终排名为 {candidate.final_rank} 位，"
                f"样本年份为 {years_text}。"
            ),
            algorithm_name="wishlist_optimization",
        )
        add_derived(
            operation_id=f"candidate:{identity}:identity",
            subject=subject,
            predicate="candidate_identity",
            value=identity,
            unit="院校专业组",
            precision=0,
            rendered_text=(
                f"{subject}的院校专业组为 {identity} 院校专业组，"
                f"样本年份为 {years_text}。"
            ),
            algorithm_name="weighted_hit",
        )
        tier_ordinal = {"冲": 1, "稳": 2, "保": 3}.get(
            candidate.strategy_tier
        )
        if tier_ordinal is not None:
            add_derived(
                operation_id=f"candidate:{identity}:strategy_tier",
                subject=subject,
                predicate="strategy_tier",
                value=tier_ordinal,
                unit="档序",
                precision=0,
                rendered_text=(
                    f"{subject}策略分档档序为 {tier_ordinal} 档序"
                    f"（{candidate.strategy_tier}），"
                    f"样本年份为 {years_text}。"
                ),
                algorithm_name="weighted_hit",
            )
        if candidate.plan_count is None:
            raise ValueError("正式报告缺少招生计划数")
        for history in candidate.history:
            if history.min_score is None or history.min_rank is None:
                continue
            add_derived(
                operation_id=(
                    f"candidate:{identity}:history:{history.year}:score"
                ),
                subject=subject,
                predicate=f"history_{history.year}_group_min_score",
                value=history.min_score,
                unit="分",
                precision=0,
                rendered_text=(
                    f"{subject}{history.year}年专业组最低录取分为 "
                    f"{history.min_score} 分，"
                    f"样本年份为 {years_text}。"
                ),
                algorithm_name="historical_admission_reference",
            )
            add_derived(
                operation_id=(
                    f"candidate:{identity}:history:{history.year}:rank"
                ),
                subject=subject,
                predicate=f"history_{history.year}_group_min_rank",
                value=history.min_rank,
                unit="名",
                precision=0,
                rendered_text=(
                    f"{subject}{history.year}年最低录取位次为 "
                    f"{history.min_rank} 名，"
                    f"样本年份为 {years_text}。"
                ),
                algorithm_name="historical_admission_reference",
            )
        add_derived(
            operation_id=f"candidate:{identity}:plan_count",
            subject=subject,
            predicate="plan_count",
            value=candidate.plan_count,
            unit="人",
            precision=0,
            rendered_text=(
                f"{subject}招生计划数为 {candidate.plan_count} 人，"
                f"样本年份为 {years_text}。"
            ),
            algorithm_name="weighted_hit",
        )
        for major in candidate.majors:
            major_code = major.major_code
            if not major_code:
                raise ValueError("正式报告缺少专业代码")
            major_name = major.major_name or major_code
            add_derived(
                operation_id=(
                    f"candidate:{identity}:major:{major_code}:major_code"
                ),
                subject=f"{subject} {major_name}",
                predicate="major_code",
                value=major_code,
                unit="专业代码",
                precision=0,
                rendered_text=(
                    f"{subject}的{major_name}专业代码为 {major_code}，"
                    f"样本年份为 {years_text}。"
                ),
                algorithm_name="weighted_hit",
            )
            for field_name, field_value, field_unit, algorithm_name in (
                (
                    "major_name",
                    major_name,
                    "专业名称",
                    "enrollment_plan",
                ),
                (
                    "subject_req",
                    major.subject_req,
                    "选科要求",
                    "enrollment_plan",
                ),
                (
                    "duration",
                    major.duration,
                    "学制",
                    "enrollment_plan",
                ),
            ):
                if not field_value:
                    continue
                add_derived(
                    operation_id=(
                        f"candidate:{identity}:major:{major_code}:"
                        f"{field_name}"
                    ),
                    subject=f"{subject} {major_name}",
                    predicate=field_name,
                    value=field_value,
                    unit=field_unit,
                    precision=0,
                    rendered_text=(
                        f"{subject}的{major_name}{field_unit}为 "
                        f"{field_value}，样本年份为 {years_text}。"
                    ),
                    algorithm_name=algorithm_name,
                )
            if major.plan_count is not None:
                add_derived(
                    operation_id=(
                        f"candidate:{identity}:major:{major_code}:plan_count"
                    ),
                    subject=f"{subject} {major_name}",
                    predicate="major_plan_count",
                    value=major.plan_count,
                    unit="人",
                    precision=0,
                    rendered_text=(
                        f"{subject}的{major_name}招生计划数为 "
                        f"{major.plan_count} 人，样本年份为 {years_text}。"
                    ),
                    algorithm_name="enrollment_plan",
                )
            if major.min_score is not None:
                major_reference_years = (
                    (major.reference_year,)
                    if major.reference_year is not None
                    else ())
                add_derived(
                    operation_id=(
                        f"candidate:{identity}:major:{major_code}:"
                        "min_score"
                    ),
                    subject=f"{subject} {major_name}",
                    predicate="major_min_score",
                    value=major.min_score,
                    unit="分",
                    precision=0,
                    rendered_text=(
                        f"{subject}的{major_name}专业最低录取分为 "
                        f"{major.min_score} 分，参考年份为 "
                        f"{major.reference_year or 'UNKNOWN'}。"
                    ),
                    algorithm_name="historical_admission_reference",
                    evidence_years=major_reference_years,
                )
            if major.min_rank is not None:
                major_reference_years = (
                    (major.reference_year,)
                    if major.reference_year is not None
                    else ())
                add_derived(
                    operation_id=(
                        f"candidate:{identity}:major:{major_code}:"
                        "min_rank"
                    ),
                    subject=f"{subject} {major_name}",
                    predicate="major_min_rank",
                    value=major.min_rank,
                    unit="名",
                    precision=0,
                    rendered_text=(
                        f"{subject}的{major_name}专业最低录取位次为 "
                        f"{major.min_rank} 名，参考年份为 "
                        f"{major.reference_year or 'UNKNOWN'}。"
                    ),
                    algorithm_name="historical_admission_reference",
                    evidence_years=major_reference_years,
                )
            if major.admission_probability is not None:
                major_years_text = "、".join(
                    str(year)
                    for year in major.probability_sample_years
                )
                add_derived(
                    operation_id=(
                        f"candidate:{identity}:major:{major_code}:"
                        "admission_probability"
                    ),
                    subject=f"{subject} {major_name}",
                    predicate="major_admission_probability",
                    value=major.admission_probability,
                    unit="比例",
                    precision=2,
                    rendered_text=(
                        f"{subject}的{major_name}专业录取概率为 "
                        f"{render_derived_value(major.admission_probability, 2)} "
                        f"比例，样本年份为 {major_years_text}。"
                    ),
                    algorithm_name="major_weighted_hit",
                    evidence_years=major.probability_sample_years,
                )
            if major.tuition is not None:
                add_derived(
                    operation_id=(
                        f"candidate:{identity}:major:{major_code}:tuition"
                    ),
                    subject=f"{subject} {major_name}",
                    predicate="tuition",
                    value=major.tuition,
                    unit="元/年",
                    precision=2,
                    rendered_text=(
                        f"{subject}的{major_name}学费为 "
                        f"{render_derived_value(major.tuition, 2)} 元/年，"
                        f"样本年份为 {years_text}。"
                    ),
                    algorithm_name="weighted_hit",
                )

    for group in artifact["qualification"]["groups"]:
        subject = str(group["group_key"])
        add_derived(
            operation_id=f"qualification:{subject}",
            subject=subject,
            predicate="group_status",
            value=str(group["status"]),
            unit="状态",
            precision=0,
            rendered_text=(
                f"院校专业组 {subject} 的资格状态为 {group['status']} 状态，"
                f"样本年份为 {'、'.join(str(year) for year in sample_years)}。"
            ),
            algorithm_name="eligibility",
        )

    return tuple(sorted(claims, key=lambda claim: claim.claim_id)), tuple(
        sorted(refs, key=lambda ref: ref.evidence_id)
    )


def _required_notices(
    *,
    artifact: dict[str, Any],
    scope: VerificationScope,
    created_at: datetime,
) -> tuple[RequiredNotice, ...]:
    notices: list[RequiredNotice] = []
    for notice_type in (
        "DISCLAIMER",
        "RISK_NOTICE",
        "NO_ADMISSION_GUARANTEE",
    ):
        text = REQUIRED_NOTICE_TEXTS[notice_type]
        evidence = StructuredEvidence(
            dataset="formal_notice",
            table="release_required_notice",
            primary_key=notice_type,
            business_key=StructuredBusinessKey(
                province=scope.province,
                year=int(scope.application_year),
                category=scope.category,
                batch=scope.batch,
            ),
            field_path=f"notice.{notice_type.lower()}",
            value=text,
            unit=None,
            source_year=None,
            precision=None,
            row_or_snapshot_sha256=payload_sha256(
                {
                    "release_id": artifact["release_id"],
                    "notice_type": notice_type,
                    "normalized_text": text,
                }
            ),
            release_id=artifact["release_id"],
        )
        ref = EvidenceRef(
            evidence_id=f"notice:{notice_type.lower()}",
            evidence_type="STRUCTURED",
            release_id=artifact["release_id"],
            content_sha256=evidence.row_or_snapshot_sha256,
            created_at=created_at,
            producer_version=REPORT_PRODUCER_VERSION,
            structured=evidence,
        )
        notices.append(
            RequiredNotice(
                notice_type=notice_type,
                normalized_text=text,
                content_sha256=sha256_text(text),
                evidence_refs=(ref,),
            )
        )
    return tuple(notices)


def _qualification_from_artifact(
    artifact: dict[str, Any],
) -> QualificationSummary:
    value = artifact["qualification"]
    return QualificationSummary(
        status=value["status"],
        coverage=tuple(
            QualificationCoverage(
                rule_type=item["rule_type"],
                status=item["status"],
            )
            for item in value["coverage"]
        ),
        groups=tuple(
            QualificationGroup(
                group_key=item["group_key"],
                status=item["status"],
                majors=tuple(
                    QualificationMajor(
                        major_code=major["major_code"],
                        status=major["status"],
                    )
                    for major in item["majors"]
                ),
                restrictions=tuple(item.get("restrictions", ())),
            )
            for item in value["groups"]
        ),
        conflict_count=int(value["conflict_count"]),
        unknown_count=int(value["unknown_count"]),
    )


def _report_payload(
    *,
    preview: dict[str, Any],
    scope: VerificationScope,
    qualification: QualificationSummary,
    notices: tuple[RequiredNotice, ...],
    claims: tuple[Claim, ...],
    eligibility_advisories: tuple[ReportEligibilityAdvisory, ...] = (),
    candidate_dispositions: Any = None,
) -> dict[str, Any]:
    sample_years = "、".join(
        str(int(year))
        for year in preview["audit_basis"].get("sample_years", ())
    )
    candidates = _normalize_report_candidates(preview)
    eligibility_advisories = _applicable_report_advisories(
        eligibility_advisories,
        candidates,
    )
    candidate_sections = []
    unverified_facts = []
    for candidate in candidates:
        identity = candidate.identity
        candidate_advisories = [
            advisory
            for advisory in eligibility_advisories
            if advisory.display_state != "SUPPRESSED"
            and advisory.scope_basis == "NAMED_MAJORS"
            and advisory.major_group == candidate.major_group
        ]
        advisory_by_major = {}
        for advisory in candidate_advisories:
            advisory_by_major.setdefault(
                advisory.major_code,
                [],
            ).append(advisory)
        affected_major_count = len(advisory_by_major)
        probability = candidate.probability
        majors = "、".join(
            (
                f"{major.major_name}（{major.major_code}）"
                if major.major_name and major.major_code
                else major.major_name
                or major.major_code
                or ""
            )
            for major in candidate.majors
        )
        if candidate.plan_count is None:
            raise ValueError("正式报告缺少招生计划数")
        history_records = [
            {
                "year": history.year,
                "min_score": history.min_score,
                "min_rank": history.min_rank,
                "total_count": history.total_count,
                "mapping_method": history.mapping_method,
                "mapping_confidence": history.mapping_confidence,
            }
            for history in candidate.history
        ]
        available_years = sum(
            history.min_score is not None and history.min_rank is not None
            for history in candidate.history
        )
        history_text = "；".join(
            (
                f"{history.year}年：最低录取分 {history.min_score} 分，"
                f"最低位次 {history.min_rank} 名"
                if history.min_score is not None
                and history.min_rank is not None
                else f"{history.year}年：暂无数据"
            )
            for history in candidate.history
        )
        candidate_sections.append(
            {
                "section_key": f"candidate:{identity}",
                "title": (
                    f"{candidate.final_rank}. "
                    f"{candidate.university_name} "
                    f"{candidate.major_group}专业组"
                ),
                "body": (
                    f"院校：{candidate.university_name} "
                    f"{candidate.major_group}专业组，"
                    f"院校代码 {candidate.university_code}。"
                    f"专业：{majors or '见院校专业组'}。"
                    f"录取概率约 {format_whole_percent(probability)}，"
                    f"策略分档：{candidate.strategy_tier}，"
                    f"招生计划数：{candidate.plan_count}，"
                    f"专业组历史录取参考：{history_text}；"
                    f"有效历史年份 {available_years}/{len(candidate.history)}。"
                    f"样本年份为 {sample_years}。"
                    "概率为历史估计，不构成录取保证。"
                ),
                "history": history_records,
                "majors": [
                    {
                        "major_code": major.major_code,
                        "major_name": major.major_name,
                        "subject_req": major.subject_req,
                        "min_score": major.min_score,
                        "min_rank": major.min_rank,
                        "reference_year": major.reference_year,
                        "admission_probability": (
                            major.admission_probability
                        ),
                        "probability_data_years": (
                            major.probability_data_years
                        ),
                        "probability_sample_years": list(
                            major.probability_sample_years
                        ),
                        "plan_count": major.plan_count,
                        "tuition": major.tuition,
                        "duration": major.duration,
                        "recommended": major.recommended,
                        "recommendation_rank": major.recommendation_rank,
                        "selectable": major.selectable,
                        "unavailable_reason": major.unavailable_reason,
                        "advisories": [
                            _advisory_payload(advisory)
                            for advisory in advisory_by_major.get(
                                major.major_code,
                                (),
                            )
                        ],
                    }
                    for major in candidate.majors
                ],
                "advisory_summary": {
                    "affected_major_count": affected_major_count,
                    "advisory_count": len(candidate_advisories),
                },
                "plan_count": candidate.plan_count,
                "previous_plan_count": candidate.previous_plan_count,
                "plan_adjust_factor": candidate.plan_adjust_factor,
                "probability": probability,
                "historical_estimation_probability": probability,
                "strategy_tier": candidate.strategy_tier,
                "estimation_confidence": candidate.estimation_confidence,
                "data_quality_risks": list(
                    candidate.data_quality_risks
                ),
                "probability_algorithm_version": (
                    candidate.probability_algorithm_version
                ),
                "probability_parameter_version": (
                    candidate.probability_parameter_version
                ),
                "probability_basis": (
                    _probability_basis_payload(candidate.probability_basis)
                ),
                "strategy_tier_gate": (
                    _strategy_tier_gate_payload(
                        candidate.strategy_tier_gate
                    )
                ),
                "strategy_tier_basis": (
                    _strategy_tier_basis_payload(candidate)
                ),
                "utility_score": candidate.utility_score,
                "final_rank": candidate.final_rank,
                "university_id": candidate.university_id,
                "university_code": candidate.university_code,
                "school_id": candidate.school_id,
                "university_name": candidate.university_name,
                "major_group": candidate.major_group,
                "citations": _section_citations(
                    claims,
                    prefix=f"claim:candidate:{identity}:",
                ),
            }
        )
    notice_by_type = {
        notice.notice_type: notice.normalized_text
        for notice in notices
    }
    allocation_warning = str(
        preview.get("allocation_warning") or ""
    ).strip()
    qualification_results = formal_qualification_results(
        candidate_dispositions
        if isinstance(candidate_dispositions, list)
        else ()
    )
    school_advisories = [
        advisory
        for advisory in eligibility_advisories
        if advisory.display_state != "SUPPRESSED"
        and advisory.scope_basis in {
            "ALL_MAJORS_EXPLICIT",
            "POLICY_SCOPED",
        }
    ]
    probability_algorithm_versions = sorted(
        {
            candidate.probability_algorithm_version
            for candidate in candidates
            if candidate.probability_algorithm_version
        }
    )
    probability_parameter_versions = sorted(
        {
            candidate.probability_parameter_version
            for candidate in candidates
            if candidate.probability_parameter_version
        }
    )
    qualification_section = {
        "section_key": "qualification",
        "title": "资格核验",
        "body": (
            "以下为最终推荐候选及你明确要求核验的专业组；"
            "仅按当前填写信息核验，最终以学校和招生考试机构审核为准。"
            if qualification_results
            else "当前未记录可用于展示的结构化资格核验结果。"
        ),
        "citations": _section_citations(
            claims,
            prefix="claim:qualification:",
        ),
        "qualification_results": qualification_results,
    }
    return {
        "report_version": REPORT_VERSION,
        "generation_mode": "DETERMINISTIC",
        "probability_algorithm_versions": probability_algorithm_versions,
        "probability_parameter_versions": probability_parameter_versions,
        "data_revision_set_id": str(
            preview.get("data_revision_set_id") or ""
        ),
        "sections": [
            {
                "section_key": "plan",
                "title": "方案概况",
                "body": (
                    f"{scope.province}{scope.category}考生位次 "
                    f"{preview['rank']} 名，百分位 "
                    f"{preview['percentile']:.4f}，"
                    f"共 {len(preview['wishlist']['candidates'])} 个院校专业组。"
                ),
                "citations": _section_citations(
                    claims,
                    claim_ids=("claim:rank",),
                ),
            },
            qualification_section,
            *candidate_sections,
            {
                "section_key": "advisories",
                "title": "填报提醒",
                "body": (
                    "；".join(
                        (
                            f"{advisory.label}："
                            f"{advisory.condition_text}。"
                            f"{advisory.message}"
                            if advisory.condition_text
                            else f"{advisory.label}：{advisory.message}"
                        )
                        for advisory in school_advisories
                    )
                    if school_advisories
                    else "无学校级填报提醒。"
                ),
                "advisories": [
                    _advisory_payload(
                        advisory,
                        include_policy_references=True,
                    )
                    for advisory in school_advisories
                ],
                "citations": [],
            },
            {
                "section_key": "risk",
                "title": "风险提示",
                "body": (
                    f"{allocation_warning}"
                    f"{notice_by_type['RISK_NOTICE']}"
                    f"{notice_by_type['DISCLAIMER']}"
                    f"{notice_by_type['NO_ADMISSION_GUARANTEE']}"
                ),
                "citations": _notice_citations(notices),
            },
            {
                "section_key": "data_gaps",
                "title": "待核验数据",
                "body": (
                    "；".join(unverified_facts)
                    if unverified_facts
                    else "无。"
                ),
                "citations": [],
            },
        ],
        "claim_ids": [claim.claim_id for claim in claims],
        "unverified_facts": unverified_facts,
    }


def _advisory_payload(
    advisory: ReportEligibilityAdvisory,
    *,
    include_policy_references: bool = False,
) -> dict[str, Any]:
    payload = {
        "advisory_id": advisory.advisory_id,
        "advisory_key": advisory.advisory_key,
        "kind": advisory.kind,
        "label": advisory.label,
        "condition_text": advisory.condition_text,
        "message": advisory.message,
        "severity": advisory.severity,
        "source_unit_id": advisory.source_unit_id,
        "evidence_quote": advisory.evidence_quote,
        "scope_basis": advisory.scope_basis,
        "display_state": advisory.display_state,
        "content_sha256": advisory.content_sha256,
    }
    if include_policy_references:
        payload["policy_references"] = [
            {
                "policy_reference_id": reference.policy_reference_id,
                "policy_identity_id": reference.policy_identity_id,
                "policy_title": reference.policy_title,
                "document_number": reference.document_number,
                "issuers": list(reference.issuers),
                "revision_id": reference.revision_id,
                "revision_label": reference.revision_label,
                "clause_id": reference.clause_id,
                "clause_path": reference.clause_path,
                "clause_heading": reference.clause_heading,
                "clause_text": reference.clause_text,
                "official_url": reference.official_url,
                "official_view_url": reference.official_view_url,
                "backup_url": reference.backup_url,
                "link_state": reference.link_state,
                "revision_sha256": reference.revision_sha256,
                "clause_sha256": reference.clause_sha256,
            }
            for reference in advisory.policy_references
        ]
    return payload


def _policy_reference_evidence(
    advisories: tuple[ReportEligibilityAdvisory, ...],
) -> tuple[PolicyReferenceEvidence, ...]:
    references = {}
    for advisory in advisories:
        for reference in advisory.policy_references:
            references[reference.policy_reference_id] = (
                PolicyReferenceEvidence(
                    advisory_id=advisory.advisory_id,
                    policy_reference_id=reference.policy_reference_id,
                    policy_identity_id=reference.policy_identity_id,
                    revision_id=reference.revision_id,
                    clause_id=reference.clause_id,
                    clause_path=reference.clause_path,
                    revision_sha256=reference.revision_sha256,
                    clause_sha256=reference.clause_sha256,
                )
            )
    return tuple(
        sorted(
            references.values(),
            key=lambda reference: (
                reference.advisory_id,
                reference.policy_reference_id,
            ),
        )
    )


def _applicable_report_advisories(
    advisories: tuple[ReportEligibilityAdvisory, ...],
    candidates: tuple[ReportCandidate, ...],
) -> tuple[ReportEligibilityAdvisory, ...]:
    applicable = []
    for advisory in advisories:
        if advisory.display_state == "SUPPRESSED":
            continue
        for candidate in candidates:
            if not _same_report_university(advisory, candidate):
                continue
            if advisory.scope_basis in {
                "ALL_MAJORS_EXPLICIT",
                "POLICY_SCOPED",
            }:
                applicable.append(advisory)
                break
            if (
                advisory.scope_basis == "NAMED_MAJORS"
                and advisory.major_group == candidate.major_group
                and any(
                    major.major_code == advisory.major_code
                    for major in candidate.majors
                )
            ):
                applicable.append(advisory)
                break
    return tuple(applicable)


def _same_report_university(
    advisory: ReportEligibilityAdvisory,
    candidate: ReportCandidate,
) -> bool:
    if advisory.university_id > 0 and candidate.university_id > 0:
        return advisory.university_id == candidate.university_id
    return (
        bool(advisory.university_code)
        and advisory.university_code == candidate.university_code
    )


def _normalize_report_candidates(
    preview: dict[str, Any],
) -> tuple[ReportCandidate, ...]:
    raw_candidates = preview.get("wishlist", {}).get("candidates")
    if not isinstance(raw_candidates, list) or not raw_candidates:
        raise ValueError("正式报告缺少候选")
    sample_years = normalize_sample_years(
        tuple(
            int(year)
            for year in preview["audit_basis"].get("sample_years", ())
        )
    )
    candidates = []
    for item in raw_candidates:
        cwp = item.get("cwp")
        if not isinstance(cwp, dict):
            raise ValueError("正式报告候选结构不完整")
        candidate = cwp.get("candidate")
        probability = cwp.get("prob")
        if not isinstance(candidate, dict) or not isinstance(probability, dict):
            raise ValueError("正式报告候选身份或概率缺失")
        identity = (
            f"{candidate.get('university_code', '')}|"
            f"{candidate.get('major_group', '')}"
        )
        majors = []
        for major in candidate.get("majors", ()):
            major_code = str(major.get("major_code") or "").strip()
            if not major_code:
                raise ValueError("正式报告缺少专业代码")
            tuition = major.get("tuition")
            has_tuition = major.get("has_tuition")
            if not isinstance(has_tuition, bool):
                has_tuition = (
                    isinstance(tuition, (int, float))
                    and not isinstance(tuition, bool)
                    and tuition > 0
                )
            admission_probability = _probability_or_none(
                major.get("admission_probability")
            )
            probability_sample_years = _sample_years_or_empty(
                major.get("probability_sample_years", ())
            )
            probability_data_years = _non_negative_int(
                major.get("probability_data_years", 0)
            )
            if (
                admission_probability is None
                and probability_sample_years
            ) or (
                admission_probability is not None
                and (
                    not probability_sample_years
                    or probability_data_years
                    != len(probability_sample_years)
                )
            ):
                raise ValueError("正式报告专业概率样本年份不一致")
            majors.append(
                ReportMajor(
                    major_code=major_code,
                    major_name=str(
                        major.get("major_name") or major_code
                    ).strip(),
                    subject_req=str(major.get("subject_req") or "").strip(),
                    duration=str(major.get("duration") or "").strip(),
                    min_score=_positive_int_or_none(
                        major.get("min_score")
                    ),
                    min_rank=_positive_int_or_none(
                        major.get("min_rank")
                    ),
                    reference_year=_positive_int_or_none(
                        major.get("reference_year")
                    ),
                    admission_probability=admission_probability,
                    probability_data_years=probability_data_years,
                    probability_sample_years=probability_sample_years,
                    plan_count=_non_negative_int_or_none(
                        major.get("plan_count")
                    ),
                    tuition=(
                        float(tuition)
                        if has_tuition
                        else None
                    ),
                    recommended=bool(major.get("recommended", False)),
                    recommendation_rank=_non_negative_int(
                        major.get("recommendation_rank", 0)
                    ),
                    selectable=bool(major.get("selectable", True)),
                    unavailable_reason=str(
                        major.get("unavailable_reason") or ""
                    ).strip(),
                )
            )
        history_by_year: dict[int, ReportHistoryRecord] = {}
        for history in candidate.get("history_data", ()):
            if not isinstance(history, dict):
                raise ValueError("正式报告历史记录结构不完整")
            year = history.get("year")
            if (
                not isinstance(year, int)
                or isinstance(year, bool)
                or year not in sample_years
                or year in history_by_year
            ):
                raise ValueError("正式报告历史年份非法或重复")
            min_score = history.get("group_min_score")
            min_rank = history.get("group_min_rank")
            total_count = history.get("total_count")
            mapping_method = str(history.get("mapping_method") or "")
            mapping_confidence = history.get("mapping_confidence")
            if (
                not isinstance(min_score, int)
                or isinstance(min_score, bool)
                or min_score <= 0
                or not isinstance(min_rank, int)
                or isinstance(min_rank, bool)
                or min_rank <= 0
                or not isinstance(total_count, int)
                or isinstance(total_count, bool)
                or total_count <= 0
                or mapping_method not in {
                    "EXACT_CODE",
                    "MAJOR_NAME_JACCARD",
                }
                or not isinstance(mapping_confidence, (int, float))
                or isinstance(mapping_confidence, bool)
                or not 0 <= float(mapping_confidence) <= 1
            ):
                raise ValueError("正式报告历史分数、位次或人数非法")
            history_by_year[year] = ReportHistoryRecord(
                year=year,
                min_score=min_score,
                min_rank=min_rank,
                total_count=total_count,
                mapping_method=mapping_method,
                mapping_confidence=float(mapping_confidence),
            )
        history = tuple(
            history_by_year.get(
                year,
                ReportHistoryRecord(
                    year=year,
                    min_score=None,
                    min_rank=None,
                    total_count=None,
                    mapping_method="",
                    mapping_confidence=0.0,
                ),
            )
            for year in sorted(sample_years)
        )
        plan_count = item.get("plan_count", candidate.get("plan_count"))
        previous_plan_count = candidate.get("previous_plan_count")
        plan_adjust_factor = candidate.get("plan_adjust_factor")
        if plan_adjust_factor is not None and (
            not isinstance(plan_adjust_factor, (int, float))
            or isinstance(plan_adjust_factor, bool)
            or not 0.5 <= float(plan_adjust_factor) <= 1.5
        ):
            raise ValueError("正式报告计划修正因子非法")
        probability_value = _bounded_float(
            probability.get("probability"),
            field="正式报告候选概率",
            minimum=0.01,
            maximum=0.99,
        )
        algorithm_version = _optional_string(
            probability.get("probability_algorithm_version"),
            field="概率算法版本",
        )
        parameter_version = _optional_string(
            probability.get("probability_parameter_version"),
            field="概率参数版本",
        )
        estimation_confidence = _optional_string(
            probability.get("estimation_confidence"),
            field="估计可信度",
        )
        if algorithm_version not in {
            "",
            PROBABILITY_ALGORITHM_V1,
            PROBABILITY_ALGORITHM_V2,
        }:
            raise ValueError("正式报告概率算法版本非法")
        is_v2_algorithm = (
            algorithm_version == PROBABILITY_ALGORITHM_V2
        )
        if is_v2_algorithm:
            if not parameter_version:
                raise ValueError("正式报告缺少概率参数版本")
            if estimation_confidence not in {"不可估计", "低", "中", "高"}:
                raise ValueError("正式报告估计可信度非法")
        else:
            if parameter_version:
                raise ValueError("旧算法不应携带概率参数版本")
            if estimation_confidence:
                raise ValueError("旧算法不应携带估计可信度")
        raw_probability_basis = probability.get("probability_basis")
        probability_basis = None
        if raw_probability_basis is not None:
            probability_basis = _normalize_probability_basis(
                raw_probability_basis
            )
            if not is_v2_algorithm:
                raise ValueError("旧算法不应携带概率依据")
        elif is_v2_algorithm:
            raise ValueError("正式报告缺少概率依据")
        raw_strategy_tier_gate = probability.get("strategy_tier_gate")
        strategy_tier_gate = None
        if raw_strategy_tier_gate is not None:
            strategy_tier_gate = _normalize_strategy_tier_gate(
                raw_strategy_tier_gate
            )
            if not is_v2_algorithm:
                raise ValueError("旧算法不应携带策略分档门禁")
        elif is_v2_algorithm:
            raise ValueError("正式报告缺少策略分档门禁")
        data_quality_risks = _string_list(
            probability.get("data_quality_risks", ()),
            field="数据质量风险",
        )
        if not is_v2_algorithm and data_quality_risks:
            raise ValueError("旧算法不应携带数据质量风险")
        strategy_tier = str(
            probability.get("category") or "UNKNOWN"
        )
        school_id = _optional_string(
            candidate.get("school_id"),
            field="稳定学校身份",
        )
        if len(school_id) > 64:
            raise ValueError("稳定学校身份过长")
        if is_v2_algorithm:
            _validate_probability_coherence(
                probability=probability_value,
                strategy_tier=strategy_tier,
                estimation_confidence=estimation_confidence,
                probability_basis=probability_basis,
                strategy_tier_gate=strategy_tier_gate,
            )
        candidates.append(
            ReportCandidate(
                identity=identity,
                university_id=_non_negative_int(
                    candidate.get("university_id", 0)
                ),
                university_code=str(candidate.get("university_code") or ""),
                university_name=str(candidate.get("university_name") or ""),
                major_group=str(candidate.get("major_group") or ""),
                final_rank=int(item["final_rank"]),
                probability=probability_value,
                strategy_tier=strategy_tier,
                utility_score=_utility_score_or_none(item.get("utility")),
                majors=tuple(majors),
                history=history,
                plan_count=(
                    int(plan_count)
                    if isinstance(plan_count, int)
                    and not isinstance(plan_count, bool)
                    and plan_count >= 0
                    else None
                ),
                previous_plan_count=(
                    int(previous_plan_count)
                    if isinstance(previous_plan_count, int)
                    and not isinstance(previous_plan_count, bool)
                    and previous_plan_count >= 0
                    else None
                ),
                plan_adjust_factor=(
                    float(plan_adjust_factor)
                    if plan_adjust_factor is not None
                    else None
                ),
                probability_algorithm_version=algorithm_version,
                probability_parameter_version=parameter_version,
                probability_basis=probability_basis,
                estimation_confidence=estimation_confidence,
                data_quality_risks=data_quality_risks,
                strategy_tier_gate=strategy_tier_gate,
                school_id=school_id,
            )
        )
    return tuple(
        sorted(
            candidates,
            key=lambda candidate: (candidate.final_rank, candidate.identity),
        )
    )


def _positive_int_or_none(value: Any) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        return value
    return None


def _non_negative_int(value: Any) -> int:
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    raise ValueError("正式报告整数字段非法")


def _non_negative_int_or_none(value: Any) -> int | None:
    if value is None:
        return None
    return _non_negative_int(value)


def _probability_or_none(value: Any) -> float | None:
    if value is None:
        return None
    if (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and 0.01 <= float(value) <= 0.99
    ):
        return float(value)
    raise ValueError("正式报告专业概率非法")


def _normalize_probability_basis(value: Any) -> ReportProbabilityBasis:
    raw = _required_mapping(value, field="概率依据")
    years = tuple(
        _normalize_probability_year(raw_year)
        for raw_year in _mapping_items(
            raw.get("years", ()),
            field="逐年概率依据",
        )
    )
    valid_years = _positive_year_tuple(
        raw.get("valid_years", ()),
        field="有效历史年份",
    )
    missing_years = _positive_year_tuple(
        raw.get("missing_years", ()),
        field="缺失历史年份",
    )
    basis = ReportProbabilityBasis(
        raw_probability=_bounded_float(
            raw.get("raw_probability"),
            field="原始概率",
            minimum=0,
            maximum=1,
        ),
        years=years,
        valid_years=valid_years,
        missing_years=missing_years,
        window_years=_positive_int(
            raw.get("window_years"),
            field="概率窗口年数",
        ),
        decay_factor=_bounded_float(
            raw.get("decay_factor"),
            field="时效衰减系数",
            minimum=0,
            maximum=1,
            strictly_positive=True,
        ),
        critical_margin=_bounded_float(
            raw.get("critical_margin"),
            field="临界命中半径",
            minimum=0,
            maximum=1,
        ),
        hit_strength_band_width=_bounded_float(
            raw.get("hit_strength_band_width"),
            field="命中强度带宽",
            minimum=0,
            maximum=1,
            strictly_positive=True,
        ),
        rush_threshold=_bounded_float(
            raw.get("rush_threshold"),
            field="冲档阈值",
            minimum=0.01,
            maximum=0.99,
        ),
        stable_threshold=_bounded_float(
            raw.get("stable_threshold"),
            field="稳档阈值",
            minimum=0.01,
            maximum=0.99,
        ),
        safe_threshold=_bounded_float(
            raw.get("safe_threshold"),
            field="保档阈值",
            minimum=0.01,
            maximum=0.99,
        ),
        min_safe_guard_years=_positive_int(
            raw.get("min_safe_guard_years"),
            field="保档最低历史年数",
        ),
        min_mapping_confidence=_bounded_float(
            raw.get("min_mapping_confidence"),
            field="最低映射置信度",
            minimum=0,
            maximum=1,
        ),
        high_confidence_years=_positive_int(
            raw.get("high_confidence_years"),
            field="高可信度历史年数",
        ),
        report_year=_positive_int(
            raw.get("report_year"),
            field="报考年",
        ),
    )
    if set(basis.valid_years) != {
        year.year for year in basis.years
    }:
        raise ValueError("概率依据有效年份与逐年证据不一致")
    if set(basis.valid_years) & set(basis.missing_years):
        raise ValueError("概率依据有效与缺失年份重叠")
    if not (
        basis.rush_threshold
        < basis.stable_threshold
        < basis.safe_threshold
    ):
        raise ValueError("概率分档阈值顺序非法")
    if basis.critical_margin >= basis.hit_strength_band_width:
        raise ValueError("临界命中半径不得大于等于命中强度带宽")
    if not (
        basis.min_safe_guard_years
        <= basis.high_confidence_years
        <= basis.window_years
    ):
        raise ValueError("概率可信度年数配置非法")
    return basis


def _normalize_probability_year(value: Any) -> ReportProbabilityYearBasis:
    raw = _required_mapping(value, field="逐年概率依据")
    return ReportProbabilityYearBasis(
        year=_positive_int(raw.get("year"), field="概率依据年份"),
        history_percentile=_bounded_float(
            raw.get("history_percentile"),
            field="历史百分位",
            minimum=0,
            maximum=1,
        ),
        difference=_bounded_float(
            raw.get("difference"),
            field="百分位差",
            minimum=-1,
            maximum=1,
        ),
        hit_strength=_bounded_float(
            raw.get("hit_strength"),
            field="命中强度",
            minimum=0,
            maximum=1,
        ),
        time_weight=_bounded_float(
            raw.get("time_weight"),
            field="时效权重",
            minimum=0,
            maximum=1,
            strictly_positive=True,
        ),
        critical=_boolean_field(
            raw.get("critical", False),
            field="临界命中标记",
        ),
        mapping_method=_optional_string(
            raw.get("mapping_method"),
            field="跨年映射方式",
        ),
        mapping_confidence=_bounded_float(
            raw.get("mapping_confidence"),
            field="跨年映射置信度",
            minimum=0,
            maximum=1,
        ),
    )


def _normalize_strategy_tier_gate(
    value: Any,
) -> ReportStrategyTierGate:
    raw = _required_mapping(value, field="策略分档门禁")
    return ReportStrategyTierGate(
        safe_tier_eligible=_boolean_field(
            raw.get("safe_tier_eligible", False),
            field="保档资格门禁",
        ),
        safe_guard_eligible=_boolean_field(
            raw.get("safe_guard_eligible", False),
            field="稳拿保底门禁",
        ),
        blocking_reasons=_string_list(
            raw.get("blocking_reasons", ()),
            field="分档门禁阻断原因",
        ),
    )


def _validate_probability_coherence(
    *,
    probability: float,
    strategy_tier: str,
    estimation_confidence: str,
    probability_basis: ReportProbabilityBasis | None,
    strategy_tier_gate: ReportStrategyTierGate | None,
) -> None:
    if probability_basis is None or strategy_tier_gate is None:
        raise ValueError("正式报告概率依据或分档门禁缺失")
    valid_year_count = len(probability_basis.years)
    if valid_year_count == 0:
        expected_confidence = "不可估计"
    elif valid_year_count == 1:
        expected_confidence = "低"
    elif valid_year_count < probability_basis.high_confidence_years:
        expected_confidence = "中"
    else:
        expected_confidence = "高"
    if estimation_confidence != expected_confidence:
        raise ValueError("估计可信度与有效历史年数不一致")
    expected_probability = max(
        0.01,
        min(0.99, probability_basis.raw_probability),
    )
    if abs(expected_probability - probability) > 1e-6:
        raise ValueError("历史估计概率与概率依据不一致")
    if probability < probability_basis.rush_threshold:
        raise ValueError("候选概率低于冲档门槛")
    if probability < probability_basis.stable_threshold:
        expected_tier = "冲"
    elif (
        probability < probability_basis.safe_threshold
        or not strategy_tier_gate.safe_tier_eligible
    ):
        expected_tier = "稳"
    else:
        expected_tier = "保"
    if strategy_tier != expected_tier:
        raise ValueError("策略分档与冻结概率依据不一致")


def _probability_basis_payload(
    basis: ReportProbabilityBasis | None,
) -> dict[str, Any] | None:
    if basis is None:
        return None
    return {
        "raw_probability": basis.raw_probability,
        "years": [
            {
                "year": year.year,
                "history_percentile": year.history_percentile,
                "difference": year.difference,
                "hit_strength": year.hit_strength,
                "time_weight": year.time_weight,
                "critical": year.critical,
                "mapping_method": year.mapping_method,
                "mapping_confidence": year.mapping_confidence,
            }
            for year in basis.years
        ],
        "valid_years": list(basis.valid_years),
        "missing_years": list(basis.missing_years),
        "window_years": basis.window_years,
        "decay_factor": basis.decay_factor,
        "critical_margin": basis.critical_margin,
        "hit_strength_band_width": basis.hit_strength_band_width,
        "rush_threshold": basis.rush_threshold,
        "stable_threshold": basis.stable_threshold,
        "safe_threshold": basis.safe_threshold,
        "min_safe_guard_years": basis.min_safe_guard_years,
        "min_mapping_confidence": basis.min_mapping_confidence,
        "high_confidence_years": basis.high_confidence_years,
        "report_year": basis.report_year,
    }


def _strategy_tier_gate_payload(
    gate: ReportStrategyTierGate | None,
) -> dict[str, Any] | None:
    if gate is None:
        return None
    return {
        "safe_tier_eligible": gate.safe_tier_eligible,
        "safe_guard_eligible": gate.safe_guard_eligible,
        "blocking_reasons": list(gate.blocking_reasons),
    }


def _strategy_tier_basis_payload(
    candidate: ReportCandidate,
) -> dict[str, Any] | None:
    if (
        candidate.probability_basis is None
        or candidate.strategy_tier_gate is None
    ):
        return None
    basis = candidate.probability_basis
    return {
        "strategy_tier": candidate.strategy_tier,
        "historical_estimation_probability": candidate.probability,
        "estimation_confidence": candidate.estimation_confidence,
        "probability_algorithm_version": (
            candidate.probability_algorithm_version
        ),
        "probability_parameter_version": (
            candidate.probability_parameter_version
        ),
        "thresholds": {
            "rush_min": basis.rush_threshold,
            "stable_min": basis.stable_threshold,
            "safe_min": basis.safe_threshold,
        },
        "gate": _strategy_tier_gate_payload(
            candidate.strategy_tier_gate
        ),
    }


def _utility_score_or_none(value: Any) -> float | None:
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ValueError("正式报告效用分结构非法")
    score = value.get("score")
    if score is None:
        return None
    if (
        isinstance(score, (int, float))
        and not isinstance(score, bool)
        and 0 <= float(score) <= 1
    ):
        return float(score)
    raise ValueError("正式报告效用分非法")


def _required_mapping(
    value: Any,
    *,
    field: str,
) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise ValueError(f"{field}结构非法")
    return value


def _mapping_items(
    value: Any,
    *,
    field: str,
) -> tuple[Mapping[str, Any], ...]:
    if not isinstance(value, (list, tuple)):
        raise ValueError(f"{field}结构非法")
    result = []
    for item in value:
        if not isinstance(item, Mapping):
            raise ValueError(f"{field}结构非法")
        result.append(item)
    return tuple(result)


def _bounded_float(
    value: Any,
    *,
    field: str,
    minimum: float,
    maximum: float,
    strictly_positive: bool = False,
) -> float:
    if (
        not isinstance(value, (int, float))
        or isinstance(value, bool)
        or not math.isfinite(float(value))
    ):
        raise ValueError(f"{field}非法")
    number = float(value)
    if (
        number < minimum
        or number > maximum
        or (strictly_positive and number <= 0)
    ):
        raise ValueError(f"{field}非法")
    return number


def _positive_int(value: Any, *, field: str) -> int:
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        return value
    raise ValueError(f"{field}非法")


def _positive_year_tuple(
    value: Any,
    *,
    field: str,
) -> tuple[int, ...]:
    if not isinstance(value, (list, tuple)):
        raise ValueError(f"{field}非法")
    years = []
    for item in value:
        year = _positive_int(item, field=field)
        if year in years:
            raise ValueError(f"{field}重复")
        years.append(year)
    return tuple(years)


def _optional_string(value: Any, *, field: str) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError(f"{field}非法")
    return value.strip()


def _string_list(value: Any, *, field: str) -> tuple[str, ...]:
    if not isinstance(value, (list, tuple)):
        raise ValueError(f"{field}非法")
    result = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise ValueError(f"{field}非法")
        text = item.strip()
        if text not in result:
            result.append(text)
    return tuple(result)


def _boolean_field(value: Any, *, field: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"{field}非法")
    return value


def _sample_years_or_empty(value: Any) -> tuple[int, ...]:
    if value in (None, ()):
        return ()
    if not isinstance(value, (list, tuple)):
        raise ValueError("正式报告专业概率样本年份非法")
    years = []
    for year in value:
        if (
            not isinstance(year, int)
            or isinstance(year, bool)
            or year <= 0
        ):
            raise ValueError("正式报告专业概率样本年份非法")
        years.append(year)
    return normalize_sample_years(tuple(years))


def _section_citations(
    claims: tuple[Claim, ...],
    *,
    prefix: str = "",
    claim_ids: tuple[str, ...] = (),
) -> list[dict[str, str]]:
    selected = [
        claim
        for claim in claims
        if claim.claim_id in claim_ids
        or (prefix and claim.claim_id.startswith(prefix))
    ]
    citations = {}
    for claim in selected:
        for ref in claim.evidence_refs:
            citations[(ref.evidence_id, claim.rendered_text)] = (
                _citation_payload(ref, claim.rendered_text)
            )
    return [
        citations[key]
        for key in sorted(citations)
    ]


def _notice_citations(
    notices: tuple[RequiredNotice, ...],
) -> list[dict[str, str]]:
    citations = {}
    for notice in notices:
        for ref in notice.evidence_refs:
            citations[(ref.evidence_id, notice.normalized_text)] = (
                _citation_payload(ref, notice.normalized_text)
            )
    return [citations[key] for key in sorted(citations)]


def _citation_payload(
    ref: EvidenceRef,
    label: str,
) -> dict[str, str]:
    source_uri = ""
    section_path = ""
    if ref.document is not None:
        source_uri = ref.document.source_uri
        section_path = ref.document.section_path
    elif ref.derived is not None:
        section_path = ref.derived.operation_id
    elif ref.structured is not None:
        section_path = ref.structured.field_path
    return {
        "evidence_id": ref.evidence_id,
        "evidence_type": ref.evidence_type,
        "content_sha256": ref.content_sha256,
        "label": label,
        "source_uri": source_uri,
        "section_path": section_path,
        "release_id": ref.release_id,
    }
