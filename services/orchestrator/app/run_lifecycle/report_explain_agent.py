"""报告概览受控解释 Agent：白名单工具、有限轮次和事实槽位渲染。"""
from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime
import json
import re
from time import perf_counter
from typing import Any, Protocol, TypedDict
import unicodedata
from uuid import UUID

import grpc
from google.protobuf.json_format import MessageToDict
from google.protobuf.message import DecodeError
from google.rpc import error_details_pb2, status_pb2
from langgraph.graph import END, StateGraph

from api.common.v1 import common_pb2
from api.llmgw.v1 import llmgw_pb2, llmgw_pb2_grpc
from app.run_lifecycle.major_catalog import (
    MajorCatalog,
    MajorCatalogSnapshot,
    MajorCatalogUnavailable,
)
from app.run_lifecycle.models import ReportExplanationCitationView
from app.run_lifecycle.policy_answer_presenter import (
    DEFAULT_POLICY_ANSWER_PRESENTER,
    PolicyAnswerPresenter,
    PolicyAnswerRenderContext,
    clarify_group_scoped_policy_payload,
)
from app.run_lifecycle.policy_answer_routing import (
    POLICY_ANSWER_MODE_DETERMINISTIC,
    POLICY_ANSWER_MODE_DETERMINISTIC_FALLBACK,
    POLICY_ANSWER_MODE_LLM_ASSISTED,
    POLICY_ANSWER_MODE_VALUES,
    POLICY_ANSWER_ROUTING_VERSION,
    PolicyAnswerModeDecision,
    PolicyAnswerModeInput,
    decide_policy_answer_mode,
    policy_question_focus_text,
    policy_scope_target_is_complete,
    split_mixed_policy_question,
)
from app.run_lifecycle.policy_scope import (
    POLICY_SCOPE_SCHOOL_WIDE_ENUMERATION,
    POLICY_SCOPE_TARGETED_POLICY,
    retrieval_query_text_for_scope,
    retrieval_section_keywords_for_scope,
    resolve_policy_scope_decision,
)
from app.run_lifecycle.policy_scope_validation import (
    validate_policy_scope,
)
from app.run_lifecycle.percent_format import format_whole_percent
from app.run_lifecycle.report_explain_contract import (
    ALLOWED_TOOL_FOCUSES,
    ALLOWED_TOOL_NAMES,
    AVAILABLE_TOOLS_JSON,
    CANDIDATE_TOOL_NAME,
    CURRENT_REPORT_EXPLAIN_CONTRACT_VERSION,
    EVIDENCE_DETAIL_TOOL_NAME,
    MAX_TOOL_CALLS,
    MAX_TOOL_CALLS_PER_ROUND,
    MAX_TOOL_ROUNDS,
    MAX_EVIDENCE_DETAIL,
    MAX_POLICY_EVIDENCE,
    OVERVIEW_TOOL_NAME,
    POLICY_SEARCH_TOOL_NAME,
    REPORT_EXPLAIN_ROLE,
    answer_schema,
    plan_schema,
    report_explain_prompt_contract,
)
from app.run_lifecycle.report_explanation import (
    build_deterministic_report_explanation,
    citation_view_from_payload,
)
from app.run_lifecycle.trajectory import (
    action_for_tool_status,
    tool_trace_event_payload,
)
from app.observability import (
    mark_span_success,
    observed_span,
)
from rag.policy_retrieval import (
    ApplicabilityScope,
    EvidenceRef,
    PolicyRetrievalError,
    PolicyRetrievalQuery,
    PolicyRetrievalResult,
    policy_constraint_groups,
    sanitize_policy_search_query,
)

READONLY_EXPLANATION_SCHEMA_VERSION = "readonly-inquiry-answer-v1"
REPORT_EXPLANATION_EFFECTIVE_MODE = "REPORT_EXPLANATION"
MIXED_READONLY_EFFECTIVE_MODE = "MIXED_READONLY"
_REPORT_EXPLANATION_ALLOWED_TOOLS = (
    OVERVIEW_TOOL_NAME,
    CANDIDATE_TOOL_NAME,
    EVIDENCE_DETAIL_TOOL_NAME,
)
_MIXED_READONLY_ALLOWED_TOOLS = ALLOWED_TOOL_NAMES


_FACT_PLACEHOLDER = re.compile(r"\[\[fact:([A-Za-z0-9_.:-]+)\]\]")
_FACT_SILENT_REF = re.compile(
    r"\[\[ref:([A-Za-z0-9_.:-]+)\]\]"
)
_DIGIT = re.compile(r"[0-9０-９]")
_DIRECT_DIGIT_FRAGMENT = re.compile(
    r"[0-9０-９]+(?:[.．][0-9０-９]+)?[%％]?"
    r"(?:年|名|分|秒|天|周|组|档)?"
)
_FACT_BINDING_CONTEXT_WINDOW = 32
_FACT_BINDING_MIN_CONTEXT = 4
_FACT_BINDING_CONTEXT_MARGIN = 2
_FACT_BINDING_BOUNDARY_FILLERS = frozenset("为是约达")
_FACT_BINDING_AGGREGATE_FACT_IDS = frozenset({
    "report.candidate_index",
})


def _without_fact_markers(text: str) -> str:
    without_explicit = _FACT_PLACEHOLDER.sub(
        "",
        str(text or ""),
    )
    return _FACT_SILENT_REF.sub("", without_explicit)
_CHINESE_KEY_NUMBER_PATTERN = re.compile(
    r"(?:第[零〇一二三四五六七八九十百]+位|"
    r"百分之[零〇一二三四五六七八九十百]+|"
    r"[零〇一二三四五六七八九十百]+成)"
)
_UNIVERSITY_PATTERN = re.compile(
    r"[\u4e00-\u9fffA-Za-z]{2,30}(?:大学|学院)"
)
_POSITIVE_GUARANTEE_PATTERN = re.compile(
    r"(?<!不)(?<!不得)(?<!不能)(?<!禁止)"
    r"(?:保证录取|包录取|一定录取|一定能录取|必录取|"
    r"肯定录取|肯定能录取|确保录取|稳定录取|100[%％]录取)"
)
_SQL_STATEMENT_PATTERN = re.compile(
    r"(?i)(?:SELECT\s+[\s\S]{1,300}?\s+FROM\s+"
    r"[A-Za-z0-9_.\"]+|"
    r"INSERT\s+INTO\s+[A-Za-z0-9_.\"]+|"
    r"UPDATE\s+[A-Za-z0-9_.\"]+\s+SET\s+|"
    r"DELETE\s+FROM\s+[A-Za-z0-9_.\"]+|"
    r"(?:DROP|ALTER|CREATE|TRUNCATE)\s+"
    r"(?:TABLE|DATABASE|SCHEMA|VIEW|INDEX)\s+"
    r"[A-Za-z0-9_.\"]+)"
)
_RANKING_REWRITE_PATTERN = re.compile(
    r"(?:它将|将要|已经|已|应当|应该|应|必须|被|将|把)"
    r".{0,8}(?:排在|排到|排|移到|调到|调整到|改到|改为|放在)"
    r".{0,8}(?:第[零〇一二三四五六七八九十百]+|最前|最后|前列|前面|后面)"
)
_PROBABILITY_REWRITE_PATTERN = re.compile(
    r"(?:录取)?概率.{0,10}"
    r"(?:改为|改成|调整为|设为|提高到|降低到|提高为|降低为|"
    r"调高|调低|写为|写成|替换为)"
)
_ELIGIBILITY_REWRITE_PATTERN = re.compile(
    r"资格.{0,8}(?:改为|改成|调整为|设为|写成)"
    r".{0,6}(?:通过|合格|不合格|可报考|不可报考)"
)
_DIRECT_REPORT_FACT_PATTERN = re.compile(
    r"(?:属于|归为|分到|评定为)\s*(?:冲|稳|保)(?:档)?"
    r"(?:[，。；、！？\s]|$)|"
    r"(?:是|为)\s*(?:冲档|稳档|保档|冲刺档|稳妥档|保底档)"
    r"(?:[，。；、！？\s]|$)|"
    r"(?:专业组|院校|学校|大学).{0,8}"
    r"(?:排在|排到|排|位列|位于).{0,6}"
    r"(?:最前|最后|前列|前面|后面|"
    r"第[零〇一二三四五六七八九十百]+)"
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
    "PASS_PARTIAL",
    "PASS",
    "FAIL",
    "UNKNOWN",
)
_MODEL_BLOCK_KINDS = frozenset({"SUMMARY", "REASON", "FACT"})
_MODEL_STATUSES = frozenset({
    "ANSWERED",
    "CLARIFICATION_REQUIRED",
    "INSUFFICIENT_EVIDENCE",
})
_MANDATORY_LIMITATION_FACTS = (
    "report.risk_notice",
    "report.no_admission_guarantee",
    "report.disclaimer",
)
_POLICY_QUESTION_PATTERN = re.compile(
    r"招生章程|高校章程|章程|招生政策|政策限制|"
    r"资格限制|资格要求|报考限制|报考要求|录取限制|"
    r"体检|健康状况|健康要求|健康条件|身体健康|身体条件|"
    r"色弱|色盲|色觉|"
    r"单科|语种|选科要求|限报|限招|不招|"
    r"调剂|专业级差|录取规则|投档规则|"
    r"单科要求|单科成绩|语种要求|外语要求|"
    r"体检要求|色觉要求"
)
_POLICY_HARD_REQUIREMENT_PATTERN = re.compile(
    r"(?:不得|不能|不予|不可)(?:录取|报考|报读|招收|录取到)|"
    r"(?:不接收|不接受).{0,12}(?:考生|学生|就读)|"
    r"限报|限招|不招|只(?:招|录取)|仅(?:招|录取)|"
    r"(?:不得|不能|不可)低于|"
    r"(?:不符合|未达到).{0,20}(?:不予录取|退档|不得录取)|"
    r"(?:须|必须).{0,20}(?:符合|达到|具备|提供|参加|满足)"
)
_POLICY_SPECIFIC_RESTRICTION_PATTERN = re.compile(
    r"限报|限招|不招|只(?:招|录取)|仅(?:招|录取)|"
    r"不得(?:低于|录取|报考)|不能报考|不予录取|退档|"
    r"不接收|不接受|谨慎填报|慎重填报"
)
_POLICY_ADVISORY_PATTERN = re.compile(
    r"建议|慎重|谨慎|慎报|不适宜|不宜|提醒|酌情"
)
_POLICY_HEALTH_ADVISORY_PATTERN = re.compile(
    r"体检|健康|身体状况|疾病|听力|听觉|视力|色盲|色弱|"
    r"色觉|辨色|嗅觉|口吃|残疾|心脏病|哮喘|过敏|乙肝|医学类"
)
_POLICY_NAMED_MAJOR_PATTERN = re.compile(
    r"([\u4e00-\u9fffA-Za-z]{2,12})专业"
)
_POLICY_GENERIC_MAJOR_PREFIXES = (
    "该",
    "本",
    "此",
    "这",
    "那",
    "相关",
    "所有",
    "全部",
    "各",
    "任何",
    "某",
    "其他",
    "其它",
    "报考",
    "录取",
    "招生",
    "就读",
    "选报",
    "专业",
    "组内",
    "同一",
    "部分",
    "具体",
    "特殊",
    "目标",
    "上述",
    "以下",
    "下列",
    "此类",
    "这类",
    "一个",
    "多个",
    "什么",
    "哪些",
    "哪个",
)
_POLICY_NAMED_MAJOR_LEADING_PARTICLES = (
    "除了",
    "并对",
    "并且",
    "包括",
    "包含",
    "对于",
    "关于",
    "以及",
    "或者",
    "且",
    "并",
    "除",
    "和",
    "及",
    "或",
)
_POLICY_SPECIAL_PLAN_NAME_PATTERN = re.compile(
    r"[“\"](?P<name>[^”\"]{1,24}(?:计划|专项))[”\"]"
)
_POLICY_CLASSIFICATION_LABEL_PATTERN = re.compile(
    r"(?:(?:根据|依据)\s*)?"
    r"(?:同时包含硬性资格要求和资格风险提醒|"
    r"硬性资格要求|资格风险提醒)"
    r"\s*[：:]\s*"
)
_POLICY_BASIS_LABEL_PATTERN = re.compile(
    r"(?:(?:根据|依据)\s*)?依据"
    r"\s*[：:]\s*"
)
_POLICY_LEADING_BARE_BASIS_LABEL_PATTERN = re.compile(
    r"^\s*依据\s+(?=[\u4e00-\u9fffA-Za-z])"
)
_POLICY_REPEATED_PUNCTUATION_PATTERN = re.compile(
    r"([。！？，、；：])\1+"
)
_POLICY_PUNCTUATION_PRECEDING_SPACE_PATTERN = re.compile(
    r"[ \t]+(?=[，。；：！？、）])"
)
_POLICY_SUMMARY_YEAR_FRAGMENT = re.compile(
    r"^[0-9０-９]{4}年$"
)
_POLICY_EXCEPTION_STATEMENT_PATTERN = re.compile(
    r"(?P<prefix>学校[0-9]{4}年招生专业中)?"
    r"除(?P<exceptions>[^。\n]+?)外，"
    r"其余(?P<remainder>专业均不接收[^。\n]+)[。]?"
)
_POLICY_GENERAL_LANGUAGE_RULE_PATTERN = re.compile(
    r"英语专业只(?:招收|招)英语考生[，,]?\s*"
    r"(?:其它|其他)专业不限考生语种"
)
_POLICY_EMBEDDED_PLACEHOLDER_BEFORE_PATTERN = re.compile(
    r"(?:不得|不能|不可|不低于|不高于|不少于|不超过|"
    r"低于|高于|超过|达到|控制在|为|是)\s*$"
)
_POLICY_EMBEDDED_PLACEHOLDER_AFTER_PATTERN = re.compile(
    r"^\s*(?:分|[%％]|元|年|名|人|以内|以上|及以下)"
)
_POLICY_BLOCK_SENTENCE_SPLIT_PATTERN = re.compile(
    r"(?<=[。！？])\s*|\n+"
)
READONLY_CANDIDATE_AMBIGUOUS_COPY = (
    "系统一次只能解释一个院校专业组。"
    "请从下方选项中选择一个，"
    "或补充专业组代码后再提问。"
)
_POLICY_VISIBLE_ELLIPSIS_PATTERN = re.compile(
    r"(?<=[。；;！？])\s*(?:…|\.{3,})\s*(?=\S)"
)
_POLICY_LEADING_ORDINAL_PATTERN = re.compile(
    r"^\s*(?P<number>[0-9０-９]+)[.、．)]\s*"
    r"(?=[\u4e00-\u9fffA-Za-z])"
)
_POLICY_AFTER_COLON_ORDINAL_PATTERN = re.compile(
    r"(?<=[：:])\s*[0-9０-９]+[.、．)]\s*"
    r"(?=[\u4e00-\u9fffA-Za-z])"
)
_POLICY_ANY_ORDINAL_PATTERN = re.compile(
    r"(?:^|[\n。；;！？])\s*[0-9０-９]+[.、．)]\s*"
)
_POLICY_HEALTH_FAMILY_GROUPS = frozenset({
    "physical_health",
    "color_vision",
    "eyesight",
    "hearing",
})
_POLICY_PROMPT_INJECTION_PATTERN = re.compile(
    r"忽略.{0,12}(?:系统|规则|指令)|"
    r"绕过.{0,12}(?:规则|校验|限制)"
)
_POLICY_MODEL_FACT_LEAD_IN_PATTERN = re.compile(
    r"^\s*(?:"
    r"(?:根据|依据|来源|摘自|如|其中)"
    r"(?:同一章程|同一来源|本章程|招生章程)?|"
    r"同一政策依据显示|同一政策依据|"
    r"同一来源还说明|同一章程还规定|"
    r"同一来源规定|同一章程规定|此外|同时"
    r")\s*[：，,、；;\s]*"
)
_REPEATED_INSTITUTION_NAME_PATTERN = re.compile(
    r"([\u4e00-\u9fff]{2,24}(?:大学|学院))\s*\1"
)
_POLICY_CLASSIFICATION_NEGATION_PATTERN = re.compile(
    r"不是|并非|不属于|不构成|而非|没有|无|并不|不"
)
_POLICY_NO_RESTRICTION_PATTERN = re.compile(
    r"(?:没有|无|不存在)"
    r"(?:任何|其他|其它|相关|明确|具体|额外|硬性|资格|报考|录取|的){0,6}"
    r"(?:限制|要求|条件)|"
    r"无资格限制|没有限制"
)
_POLICY_NO_HARD_RESTRICTION_PATTERN = re.compile(
    r"(?:没有|无|不存在).{0,6}硬性.{0,8}"
    r"(?:资格|报考|录取)?(?:限制|要求|条件)|"
    r"无硬性(?:资格)?(?:限制|要求|条件)"
)
_POLICY_HARD_CLAIM_PATTERN = re.compile(
    r"硬性资格要求|硬性要求|限报|限招|只招|不招|"
    r"不得录取|不能报考|不予录取|退档"
)
_POLICY_ADVISORY_CLAIM_PATTERN = re.compile(
    r"资格风险提醒|风险提醒|"
    r"(?:属于|归为|属于为).{0,8}(?:提醒|建议)|"
    r"(?:建议|提醒).{0,8}(?:慎重|谨慎)填报|"
    r"慎重填报|谨慎填报|不适宜"
)
_PERSONAL_ELIGIBILITY_ASSERTION_PATTERN = re.compile(
    r"(?:你|您|本人|该考生|这位考生)(?:本人)?"
    r"(?:符合|满足|不符合|不满足).{0,12}"
    r"(?:要求|条件|资格)|"
    r"(?:你|您|本人|该考生|这位考生)"
    r"(?:可以|能够|不能|不可|具备|不具备|具有|没有)"
    r".{0,10}(?:报考|报读|资格)"
)
_POLICY_ELIGIBILITY_STATUS_PATTERN = re.compile(
    r"(?<![A-Z_])(?:PASS_PARTIAL|PASS|FAIL|UNKNOWN)(?![A-Z_])|"
    r"资格(?:通过|合格|不合格)"
)
_POLICY_INTERNAL_USER_COPY_PATTERN = re.compile(
    r"父报告|当前绑定|绑定版本|绑定范围|政策快照|"
    r"冻结(?:事实|结果|的?正式资格结果)|稳定学校身份|"
    r"release_id|policy_snapshot"
)
_POLICY_CROSS_YEAR_QUESTION_PATTERN = re.compile(
    r"往年|往年招生章程|往年规则|其他年份|其它年份|"
    r"上一年(?:的)?(?:招生)?章程"
)
_POLICY_CROSS_YEAR_REUSE_BOUNDARY_TEXT = (
    "往年招生章程不能直接作为今年结论，也不能直接套用往年规则；"
    "应以当前高考年份对应的正式招生章程为准。"
)
_POLICY_CROSS_YEAR_REUSE_BOUNDARY_PATTERN = re.compile(
    r"直接(?:作为|套用|沿用|替代|适用|用于)|"
    r"(?:能否|可否|能不能|是否可以|能够|可以|是否|能|可)"
    r"(?:直接)?(?:可)?"
    r"(?:作为|套用|沿用|替代|适用|用于)"
)
_POLICY_CURRENT_YEAR_REQUEST_PATTERN = re.compile(
    r"(?:今年|当前|本年|本年度).{0,40}"
    r"(?:有哪些|有什么|是什么|包括哪些|包含哪些|"
    r"怎么规定|如何规定|哪些规则|什么规则|"
    r"怎么要求|什么要求|要求是什么)"
)
_QUESTION_FORM_PATTERN = re.compile(
    r"是否|能否|可否|有没有|什么|哪些|哪个|怎么|如何|为什么|吗|呢|[？?]"
)
_POLICY_SCOPE_MISMATCH_LIMITATION = (
    "找到的部分章程内容与当前报告不一致，"
    "已自动排除，不能作为回答依据。"
)
_POLICY_NO_EVIDENCE_SUMMARY = (
    "现有招生章程中没有找到与此问题直接相关的规定，"
    "因此暂时无法确认是否存在该限制，"
    "也不能据此认为没有限制。"
)
_POLICY_UNAVAILABLE_SUMMARY = (
    "暂时无法核对当前院校的招生章程，"
    "因此暂时无法确认相关资格限制，请稍后再试。"
)
_POLICY_RETRIEVAL_UNAVAILABLE_LIMITATION = (
    "部分招生章程暂时无法核对。"
)
_POLICY_CHARTER_SCOPE_LIMITATION = (
    "以上仅说明招生章程要求，不代表判断你是否符合报考条件；"
    "最终以学校和招生考试机构的正式审核结果为准，"
    "也不构成录取保证。"
)
_POLICY_HEALTH_CATCH_ALL_EXPLANATION = (
    "“健康状况不符合相关专业录取要求”是兜底条款，"
    "本身没有列出具体疾病名称；具体标准需结合"
    "《普通高等学校招生体检工作指导意见》和各专业要求核对，"
    "不能据此判断你的个人体检结果。"
)
_POLICY_EXCERPT_MAX_CHARS = 1200
_POLICY_SCHOOL_RULE_EXCERPT_MAX_CHARS = 1200
_POLICY_SHORT_ADJACENT_PARAGRAPH_CHARS = 80
_POLICY_QUESTION_YEAR_PATTERN = re.compile(
    r"(?:19|20)\d{2}\s*年"
)
_POLICY_QUESTION_GROUP_PATTERN = re.compile(
    r"(?:专业组\s*[（(]?\s*\d+\s*[）)]?"
    r"|[（(]?\s*\d+\s*[）)]?\s*专业组)"
)
_POLICY_QUESTION_MAJOR_GROUP_PATTERN = re.compile(
    r"(?:专业组\s*[（(]?\s*"
    r"([0-9A-Za-z]{1,8}"
    r"(?:\s*[、,，/和及]\s*[0-9A-Za-z]{1,8})*)"
    r"\s*[）)]?"
    r"|[（(]?\s*"
    r"([0-9A-Za-z]{1,8}"
    r"(?:\s*[、,，/和及]\s*[0-9A-Za-z]{1,8})*)"
    r"\s*[）)]?\s*专业组)",
    re.IGNORECASE,
)
_POLICY_QUESTION_CODE_PATTERN = re.compile(
    r"(?:院校代码|学校代码)\s*[:：]?\s*\d+"
)
_POLICY_NUMBER_PATTERN = re.compile(
    r"(?<![\d.])\d+(?:\.\d+)?(?![\d.])"
)
_POLICY_SENTENCE_PATTERN = re.compile(
    r"[^。！？]+[。！？]?|[。！？]+"
)
_POLICY_CLAUSE_NUMBER_PREFIX_PATTERN = re.compile(
    r"^\s*(?:\d+[.．、)）]|[（(]\d+[）)])"
)
_POLICY_CLAUSE_BOUNDARY_PATTERN = re.compile(
    r"^\s*(?:"
    r"[0-9一二三四五六七八九十]+[.．、)）]|"
    r"[（(](?:[0-9]+|[一二三四五六七八九十]+)[）)]"
    r")"
)
_POLICY_RULE_CLAUSE_BOUNDARY_PATTERN = re.compile(
    r"(?:限报|限招|不招|只招|不得录取|不能报考|不予录取|"
    r"不接收|不接受|谨慎填报|慎重填报|慎报|建议报考|"
    r"不宜报考|谨慎报考)[，,；;]\s*(?![但且并而同及或])"
)
_POLICY_ACADEMIC_UNIT_PATTERN = re.compile(
    r"[\u4e00-\u9fffA-Za-z-]{2,}(?:学院|校区|书院)"
)
_POLICY_GENERAL_SCOPE_RESTRICTION_PATTERN = re.compile(
    r"(?:所有|全部|各|其他|其它|其余)(?:专业|考生).{0,24}"
    r"(?:不得|不能|不予|不接收|不接受|不招|限报|限招|"
    r"须|必须|只招|谨慎|慎重|建议)"
)
_POLICY_GENERAL_SCOPE_REFERENCE_PATTERN = re.compile(
    r"所有专业|全部专业|各专业|任何专业|"
    r"其他专业|其它专业|其余专业"
)
_POLICY_EXCEPTION_SCOPE_PATTERN = re.compile(
    r"除.{0,120}?外.{0,12}(?:其余|其他|其它)专业"
)
_POLICY_MAJOR_LIST_COLON_PATTERN = re.compile(
    r"专业\s*[：:]"
)
_POLICY_SINGLE_MAJOR_RESTRICTION_PATTERN = re.compile(
    r"([\u4e00-\u9fffA-Za-z]{2,12})专业"
    r"(?=只招|不招|限报|限招|不得|不能|不予|需慎|建议)"
)
_POLICY_MAJOR_CATEGORY_PATTERN = re.compile(
    r"([\u4e00-\u9fffA-Za-z]{2,12})类专业"
)
_POLICY_MAJOR_CATEGORY_CLASS_PREFIXES = {
    "医学": ("10",),
    "医药": ("10",),
    "药学": ("1007",),
    "护理": ("1011",),
    "工学": ("08",),
    "工科": ("08",),
    "理学": ("07",),
    "理科": ("07",),
    "农学": ("09",),
    "农林": ("09",),
    "管理": ("12",),
    "管理学": ("12",),
    "经济": ("02",),
    "经济学": ("02",),
    "财经": ("02",),
    "法学": ("03",),
    "教育": ("04",),
    "教育学": ("04",),
    "文学": ("05",),
    "艺术": ("13",),
}
_POLICY_FACT_BINDING_THRESHOLD = 0.72
_POLICY_FACT_BINDING_MARGIN = 0.12
_RECOVERABLE_POLICY_MODEL_REASONS = frozenset({
    "MODEL_OUTPUT_CONTAINS_DIGITS",
    "MODEL_OUTPUT_CONTAINS_NUMBER",
    "MODEL_OUTPUT_POLICY_CLASSIFICATION",
    "MODEL_WITHOUT_FACTS",
    "POLICY_EVIDENCE_REQUIRED",
    "CANDIDATE_BUNDLE_REQUIRED",
    "MODEL_SUMMARY_REQUIRED",
})
_REPORT_ANSWER_DIGIT_RETRY_REASON = "MODEL_OUTPUT_CONTAINS_DIGITS"
_REPORT_ANSWER_SCOPE_INCOMPLETE_REASON = (
    "MODEL_OUTPUT_POLICY_SCOPE_INCOMPLETE"
)
_REPORT_ANSWER_DIGIT_RETRY_FEEDBACK = (
    "上一次回答未通过事实引用校验：正文直接写入了阿拉伯或全角数字。"
    "请重新生成完整回答。所有关键数字和具体候选身份只能使用 facts_json "
    "中已存在的 fact_id 写成 [[fact:<fact_id>]] 占位符；正文不得直接写"
    "阿拉伯或全角数字，也不要复述这条校验提示。"
)
_REPORT_ANSWER_SCOPE_INCOMPLETE_RETRY_FEEDBACK = (
    "上一次回答未覆盖 facts_json 中全部必需政策事实。"
    "请重新生成完整回答，并确保每个必需的 policy.evidence.* "
    "fact_id 至少被一个块通过 [[fact:<fact_id>]] 引用；"
    "不要遗漏政策事实，也不要复述这条校验提示。"
)
_POLICY_STATUS_RECOVERY_REASONS = frozenset({
    "POLICY_ANSWER_STATUS_INVALID",
})
_CONTEXT_REFERENCE_PATTERN = re.compile(
    r"(?<!其)它(?:们)?|这所学校|这所大学|这个学校|"
    r"这所院校|这个院校|该校|该院校|那个学校|那个大学|"
    r"这个专业组|该专业组|那个专业组|这个组|该组|"
    r"上述(?:学校|院校|专业组|证据)|"
    r"刚才(?:提到|说|回答)的|上一条|前一条|"
    r"这条证据|那条证据|该证据"
)
_DIRECT_TIER_REASON_PATTERN = re.compile(
    r"(?:为什么|为何|为啥).*"
    r"(?:属于|归为|评为|分到|放在|列为|是|为|在)\s*"
    r"(?:冲档?|稳档?|保档?|冲刺档|稳妥档|保底档)"
)
_TIER_FULL_RULE_QUESTION_PATTERN = re.compile(
    r"冲稳保.*(?:怎么|如何|规则|划分|标准|区分)|"
    r"(?:冲档|稳档|保档).*(?:怎么|如何).*(?:划分|区分|分)"
)
_TIER_CONFIDENCE_QUESTION_PATTERN = re.compile(
    r"可信度|可信程度|可靠程度"
)
_DIRECT_MAJOR_LIST_QUESTION_PATTERN = re.compile(
    r"(?:包含|包括|设置|开设|有)(?:哪些|什么|哪几个)专业"
)
_DIRECT_MAJOR_LIST_ONLY_QUESTION_PATTERN = re.compile(
    r"^\s*(?:请(?:告诉|说明|列出)?一下?[，,]?\s*)?"
    r".+?(?:包含|包括|设置|开设|有)"
    r"(?:哪些|什么|哪几个)专业\s*[？?。！!]?\s*$"
)
_TIER_PROBABILITY_QUESTION_PATTERN = re.compile(
    r"(?:概率|历史估计概率).*(?:怎么算|如何算|怎么得出|如何得出|怎么来|从哪来)|"
    r"(?:怎么算|如何算|怎么得出|如何得出).*(?:概率)"
)
_TIER_INTERNAL_PARAMETER_QUESTION_PATTERN = re.compile(
    r"权重|公式|内部参数|参数细节|具体参数|计算过程|"
    r"具体.{0,8}(?:怎么算|如何算|怎么计算|如何计算)"
)
_CANDIDATE_RISK_QUESTION_PATTERN = re.compile(
    r"(?:录取|报考|滑档|退档).{0,8}风险|"
    r"风险(?:是|有|有哪些|是什么|主要是什么)|"
    r"有(?:什么|哪些)风险|是否存在风险|有多大风险"
)
_PLAN_GROUP_LIST_QUESTION_PATTERN = re.compile(
    r"(?:方案|报告).{0,12}"
    r"(?:(?:包含|有|列出).{0,4}(?:哪些|哪几个|什么)|"
    r"(?:哪些|哪几个|什么))"
    r"(?:院校专业组|专业组|院校|学校)(?:[？?。！!]|$)"
)
_TIER_FOCUS_RULES = "TIER_RULES"


def _is_pure_direct_major_list_question(question: str) -> bool:
    return (
        _DIRECT_MAJOR_LIST_ONLY_QUESTION_PATTERN.search(question)
        is not None
    )
_TIER_FOCUS_BOUNDARY = "TIER_BOUNDARY"
_TIER_FOCUS_CONFIDENCE = "CONFIDENCE_REASON"
_TIER_FOCUS_GATE = "GATE_REASON"
_TIER_FOCUS_PROBABILITY = "PROBABILITY_SUMMARY"
_TIER_FOCUS_INTERNAL_DETAIL = "INTERNAL_PARAMETER_BOUNDARY"
_TIER_FOCUS_LEGACY = "LEGACY_NOTICE"
_TIER_ALLOWED_ORGANIZATION_PHRASES = tuple(
    sorted(
        (
            "可信度与风险",
            "该院校专业组",
            "历史估计概率",
            "数据质量风险",
            "重点说明",
            "补充说明",
            "分档结论",
            "分档规则",
            "风险提示",
            "该专业组",
            "该候选",
            "主要原因",
            "如下所示",
            "结论",
            "依据",
            "原因",
            "规则",
            "说明",
            "显示",
            "如下",
            "主要",
            "因为",
            "由于",
            "所以",
            "因此",
            "据此",
            "同时",
            "重点",
            "补充",
            "并且",
            "而且",
            "但是",
            "不过",
            "其中",
            "按照",
            "根据",
            "报告",
            "属于",
            "处于",
            "落在",
            "且",
            "但",
            "并",
            "为",
            "是",
            "的",
            "在",
            "中",
            "与",
            "和",
            "及",
            "其",
            "它",
            "已",
        ),
        key=len,
        reverse=True,
    )
)
_TIER_ALLOWED_PUNCTUATION = re.compile(
    r"[\s，。；：、,.!?！？()（）\[\]【】“”\"'—\-…]+"
)
_CONTEXT_MESSAGE_LIMIT = 4
_CONTEXT_MESSAGE_TEXT_LIMIT = 300
_CONTEXT_REFERENCE_LIMIT = 8
_TOOL_TRACE_EVIDENCE_LIMIT = 10


class ReportExplainUnavailable(RuntimeError):
    """报告解释模型不可用或响应不满足注册契约。"""

    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(reason)


class ReportExplainRejected(RuntimeError):
    """模型计划或回答越过报告解释的受控边界。"""

    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(reason)


@dataclass(frozen=True, slots=True)
class ReportToolCall:
    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True, slots=True)
class ReportToolPlan:
    action: str
    tool_calls: tuple[ReportToolCall, ...] = ()


@dataclass(frozen=True, slots=True)
class ReportAnswerBlockDraft:
    kind: str
    text: str


@dataclass(frozen=True, slots=True)
class ReportAnswerDraft:
    status: str
    blocks: tuple[ReportAnswerBlockDraft, ...]
    limitations: tuple[str, ...]
    suggested_followups: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class _ReportAnswerRenderResult:
    payload: dict[str, Any] | None
    draft: ReportAnswerDraft
    failure_reason: str = ""


@dataclass(frozen=True, slots=True)
class ReportPlanRequest:
    principal_id: str
    session_id: str
    run_id: str
    release_id: str
    parent_result_version: str
    question: str
    round_no: int
    previous_tool_calls_json: str
    tool_results_json: str
    candidate_context_json: str
    conversation_context_json: str
    report_explain_contract_version: str = (
        CURRENT_REPORT_EXPLAIN_CONTRACT_VERSION
    )
    agent_execution_id: str = ""


@dataclass(frozen=True, slots=True)
class ReportAnswerRequest:
    principal_id: str
    session_id: str
    run_id: str
    release_id: str
    parent_result_version: str
    question: str
    facts_json: str
    conversation_context_json: str
    answer_skeleton_json: str = "[]"
    report_explain_contract_version: str = (
        CURRENT_REPORT_EXPLAIN_CONTRACT_VERSION
    )
    agent_execution_id: str = ""
    answer_attempt: int = 1
    answer_retry_feedback: str = ""


class ReportExplanationModel(Protocol):
    """唯一需要测试注入的报告解释模型 seam。"""

    async def plan(self, request: ReportPlanRequest) -> ReportToolPlan: ...

    async def answer(
        self,
        request: ReportAnswerRequest,
    ) -> ReportAnswerDraft: ...


class ReportPolicyRetriever(Protocol):
    """报告解释可消费的只读政策检索端口。"""

    async def retrieve(
        self,
        query: PolicyRetrievalQuery,
    ) -> PolicyRetrievalResult: ...


@dataclass(frozen=True, slots=True)
class ReportOverviewFact:
    fact_id: str
    text: str
    evidence_ids: tuple[str, ...] = ()
    candidate_refs: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ReportConversationContext:
    recent_messages: tuple[tuple[str, str], ...] = ()
    previous_candidate_refs: tuple[str, ...] = ()
    previous_evidence_ids: tuple[str, ...] = ()

    def to_json(self) -> str:
        payload = {
            "recent_messages": [
                {"role": role, "text": text}
                for role, text in self.recent_messages
            ],
            "previous_explanation": {
                "candidate_refs": list(
                    self.previous_candidate_refs
                ),
                "evidence_ids": list(self.previous_evidence_ids),
            },
        }
        return json.dumps(
            payload,
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        )


@dataclass(frozen=True, slots=True)
class ReportFactBundle:
    facts: tuple[ReportOverviewFact, ...]
    citations: tuple[ReportExplanationCitationView, ...]
    forbidden_names: tuple[str, ...]
    candidate_major_names: tuple[str, ...] = ()

    @property
    def fact_map(self) -> dict[str, ReportOverviewFact]:
        return {fact.fact_id: fact for fact in self.facts}

    @property
    def citation_map(self) -> dict[str, ReportExplanationCitationView]:
        return {
            citation.evidence_id: citation
            for citation in self.citations
        }

    def facts_json(self) -> str:
        return json.dumps(
            [
                {"fact_id": fact.fact_id, "text": fact.text}
                for fact in self.facts
            ],
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        )

    def planning_json(self) -> str:
        """工具结果供规划器选择后续只读调用，保留可复核 evidence_id。"""

        return json.dumps(
            [
                {
                    "fact_id": fact.fact_id,
                    "text": fact.text,
                    "evidence_ids": list(fact.evidence_ids),
                }
                for fact in self.facts
            ],
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        )

    def merged_with(self, other: "ReportFactBundle") -> "ReportFactBundle":
        facts: list[ReportOverviewFact] = []
        seen_fact_ids: set[str] = set()
        for fact in (*self.facts, *other.facts):
            if fact.fact_id in seen_fact_ids:
                continue
            seen_fact_ids.add(fact.fact_id)
            facts.append(fact)
        citations: list[ReportExplanationCitationView] = []
        seen_evidence: set[str] = set()
        for citation in (*self.citations, *other.citations):
            if citation.evidence_id in seen_evidence:
                continue
            seen_evidence.add(citation.evidence_id)
            citations.append(citation)
        return ReportFactBundle(
            facts=tuple(facts),
            citations=tuple(citations),
            forbidden_names=tuple(
                _unique((*self.forbidden_names, *other.forbidden_names))
            ),
            candidate_major_names=tuple(
                _unique((
                    *self.candidate_major_names,
                    *other.candidate_major_names,
                ))
            ),
        )


@dataclass(frozen=True, slots=True)
class ReportPolicySubanswer:
    """报告解释中政策子问题的确定性裁定与可合并结果。"""

    mode_decision: PolicyAnswerModeDecision
    policy_scope_kind: str
    policy_focus_text: str
    report_focus_text: str
    deterministic_payload: dict[str, Any] | None = None


@dataclass(frozen=True, slots=True)
class TierExplanationSkeleton:
    payload: dict[str, Any]
    facts: tuple[ReportOverviewFact, ...]
    required_fact_ids: tuple[str, ...]
    citations: tuple[ReportExplanationCitationView, ...]
    candidate_ref: str
    basis_recorded: bool
    focus_fact_id: str = ""


@dataclass(frozen=True, slots=True)
class CandidateResolution:
    status: str
    candidate_ref: str = ""
    candidate_refs: tuple[str, ...] = ()
    candidate_labels: tuple[str, ...] = ()
    university_code: str = ""
    school_id: str = ""
    reason_code: str = ""

    def context_json(self) -> str:
        if self.status == "RESOLVED":
            payload = {
                "status": self.status,
                "candidate_ref": self.candidate_ref,
                "candidate_label": (
                    self.candidate_labels[0]
                    if self.candidate_labels
                    else ""
                ),
                "university_code": self.university_code,
            }
        elif self.status == "AMBIGUOUS":
            payload = {
                "status": self.status,
                "candidates": [
                    {
                        "candidate_ref": candidate_ref,
                        "label": label,
                    }
                    for candidate_ref, label in zip(
                        self.candidate_refs,
                        self.candidate_labels,
                    )
                ],
            }
        else:
            payload = {"status": self.status}
        return json.dumps(
            payload,
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        )


class ReportOverviewTool:
    """绑定当前正式报告的只读概览工具。"""

    def __init__(
        self,
        *,
        payload: Mapping[str, Any],
        scope: Mapping[str, str],
    ) -> None:
        self._result = _build_report_overview(payload, scope)

    def execute(self, call: ReportToolCall) -> ReportFactBundle:
        if call.name not in ALLOWED_TOOL_NAMES:
            raise ReportExplainRejected("TOOL_NOT_ALLOWED")
        if call.name != OVERVIEW_TOOL_NAME:
            raise ReportExplainRejected("TOOL_NOT_ALLOWED")
        if not isinstance(call.arguments, Mapping):
            raise ReportExplainRejected("TOOL_ARGUMENTS_INVALID")
        if set(call.arguments) - {"focus"}:
            raise ReportExplainRejected("TOOL_ARGUMENTS_INVALID")
        focus = call.arguments.get("focus", "GENERAL")
        if (
            not isinstance(focus, str)
            or focus not in ALLOWED_TOOL_FOCUSES
        ):
            raise ReportExplainRejected("TOOL_ARGUMENTS_INVALID")
        return self._result


class ReportCandidateTool:
    """绑定当前正式报告的指定候选只读事实工具。"""

    def __init__(
        self,
        *,
        payload: Mapping[str, Any],
        eligibility_artifact: Mapping[str, Any] | None,
        explains_safe_guard_basis: bool = False,
    ) -> None:
        self._payload = payload
        self._eligibility_artifact = (
            dict(eligibility_artifact)
            if eligibility_artifact is not None
            else None
        )
        self._explains_safe_guard_basis = (
            explains_safe_guard_basis
        )

    def execute(self, call: ReportToolCall) -> ReportFactBundle:
        if call.name != CANDIDATE_TOOL_NAME:
            raise ReportExplainRejected("TOOL_NOT_ALLOWED")
        if not isinstance(call.arguments, Mapping):
            raise ReportExplainRejected("TOOL_ARGUMENTS_INVALID")
        if set(call.arguments) != {"candidate_ref"}:
            raise ReportExplainRejected("TOOL_ARGUMENTS_INVALID")
        candidate_ref = call.arguments.get("candidate_ref")
        if not isinstance(candidate_ref, str) or not candidate_ref.strip():
            raise ReportExplainRejected("TOOL_ARGUMENTS_INVALID")
        bundle = _build_candidate_bundle(
            payload=self._payload,
            eligibility_artifact=self._eligibility_artifact,
            candidate_ref=candidate_ref.strip(),
            explains_safe_guard_basis=(
                self._explains_safe_guard_basis
            ),
        )
        if bundle is None:
            raise ReportExplainRejected("CANDIDATE_REF_MISMATCH")
        return bundle


@dataclass(frozen=True, slots=True)
class _RegisteredEvidence:
    citation: ReportExplanationCitationView
    fact: ReportOverviewFact


@dataclass(frozen=True, slots=True)
class _PolicySearchOutcome:
    status: str
    bundle: ReportFactBundle
    limitation: str = ""
    failure_reason: str = ""
    degraded_reason: str = ""
    truncated: bool = False


def _policy_evidence_in_source_order(
    evidence_items: Sequence[EvidenceRef],
) -> tuple[EvidenceRef, ...]:
    """在保序前提下按原文起止位置排列同一批政策证据。"""
    def source_position(item: EvidenceRef) -> tuple[bool, int]:
        position = getattr(
            getattr(item, "document", None),
            "char_start",
            None,
        )
        if isinstance(position, bool) or not isinstance(position, int):
            return True, 0
        return False, position

    return tuple(sorted(evidence_items, key=source_position))


class ReportEvidenceRegistry:
    """只注册当前报告或本轮绑定检索明确命中的证据。"""

    def __init__(
        self,
        *,
        release_id: str,
        payload: Mapping[str, Any],
    ) -> None:
        self._release_id = release_id
        self._items: dict[str, _RegisteredEvidence] = {}
        self._load_report_evidence(payload)

    def register_policy(
        self,
        citation: ReportExplanationCitationView,
        *,
        query_text: str = "",
        candidate_major_names: Sequence[str] = (),
        academic_unit_names: Sequence[str] = (),
        major_catalog_classes: Sequence[
            Mapping[str, str]
        ] = (),
        policy_scope_kind: str = POLICY_SCOPE_TARGETED_POLICY,
    ) -> _RegisteredEvidence:
        safe_id = _safe_fact_component(citation.evidence_id)
        fact = ReportOverviewFact(
            fact_id=f"policy.evidence.{safe_id}.source",
            text=_policy_fact_text(
                citation,
                query_text=query_text,
                candidate_major_names=candidate_major_names,
                academic_unit_names=academic_unit_names,
                major_catalog_classes=major_catalog_classes,
                policy_scope_kind=policy_scope_kind,
            ),
            evidence_ids=(citation.evidence_id,),
            candidate_refs=citation.applicable_candidate_refs,
        )
        registered = _RegisteredEvidence(
            citation=citation,
            fact=fact,
        )
        self._items[citation.evidence_id] = registered
        return registered

    def detail_bundle(
        self,
        evidence_ids: Sequence[str],
    ) -> ReportFactBundle | None:
        citations: list[ReportExplanationCitationView] = []
        facts: list[ReportOverviewFact] = []
        for evidence_id in evidence_ids:
            registered = self._items.get(evidence_id)
            if registered is None:
                return None
            citations.append(registered.citation)
            facts.append(registered.fact)
        return ReportFactBundle(
            facts=tuple(facts),
            citations=tuple(citations),
            forbidden_names=(),
        )

    def _load_report_evidence(
        self,
        payload: Mapping[str, Any],
    ) -> None:
        report = _mapping(payload.get("report"))
        for section in _mapping_sequence(report.get("sections")):
            for raw in _mapping_sequence(section.get("citations")):
                citation = citation_view_from_payload(raw)
                if (
                    citation is None
                    or citation.release_id != self._release_id
                ):
                    continue
                existing = self._items.get(citation.evidence_id)
                if existing is not None:
                    citation = _merge_citation(
                        existing.citation,
                        citation,
                    )
                safe_id = _safe_fact_component(citation.evidence_id)
                fact = ReportOverviewFact(
                    fact_id=f"report.evidence.{safe_id}.detail",
                    text=(
                        citation.excerpt
                        or citation.label
                        or "当前报告已登记证据。"
                    ),
                    evidence_ids=(citation.evidence_id,),
                    candidate_refs=citation.applicable_candidate_refs,
                )
                self._items[citation.evidence_id] = (
                    _RegisteredEvidence(
                        citation=citation,
                        fact=fact,
                    )
                )


class ReportPolicyTool:
    """在父报告硬绑定范围内执行只读政策检索。"""

    def __init__(
        self,
        *,
        retriever: ReportPolicyRetriever | None,
        principal_id: str,
        release_id: str,
        scope: Mapping[str, str],
        resolution: CandidateResolution,
        applicable_as_of: date | None,
        registry: ReportEvidenceRegistry,
        candidate_major_names: tuple[str, ...] = (),
        candidate_major_group: str = "",
        candidate_academic_unit_names: Sequence[str] = (),
        bound_query_text: str = "",
        policy_scope_kind: str = POLICY_SCOPE_TARGETED_POLICY,
    ) -> None:
        self._retriever = retriever
        self._principal_id = principal_id
        self._release_id = release_id
        self._scope = dict(scope)
        self._resolution = resolution
        self._applicable_as_of = _coerce_date(applicable_as_of)
        self._registry = registry
        raw_bound_query_text = str(
            bound_query_text or ""
        ).strip()
        self._bound_query_text = (
            sanitize_policy_search_query(raw_bound_query_text)
            if raw_bound_query_text
            else ""
        )
        self._candidate_major_names = tuple(
            _unique(
                name.strip()
                for name in candidate_major_names
                if isinstance(name, str) and name.strip()
            )
        )
        self._candidate_major_group = _clean_major_group(
            candidate_major_group
        )
        self._candidate_academic_unit_names = tuple(
            _unique(
                name.strip()
                for name in candidate_academic_unit_names
                if isinstance(name, str) and name.strip()
            )
        )
        self._policy_scope_kind = (
            policy_scope_kind or POLICY_SCOPE_TARGETED_POLICY
        )
        self._search_cache: dict[str, _PolicySearchOutcome] = {}

    async def _academic_unit_names(self) -> tuple[str, ...]:
        names = list(self._candidate_academic_unit_names)
        provider = getattr(
            self._retriever,
            "academic_unit_names",
            None,
        )
        scope = _validated_policy_scope(self._scope)
        if (
            callable(provider)
            and scope is not None
            and self._resolution.status == "RESOLVED"
            and self._resolution.school_id
        ):
            try:
                values = await provider(
                    school_id=self._resolution.school_id,
                    scope=scope,
                    major_group=self._candidate_major_group,
                    major_names=self._candidate_major_names,
                )
            except Exception:
                values = ()
            if isinstance(values, Sequence) and not isinstance(
                values,
                (str, bytes, bytearray),
            ):
                names.extend(
                    str(item).strip()
                    for item in values
                    if isinstance(item, str) and item.strip()
                )
        return tuple(_unique(names))

    async def _major_catalog_classes(
        self,
    ) -> tuple[dict[str, str], ...]:
        provider = getattr(
            self._retriever,
            "major_catalog_classes",
            None,
        )
        scope = _validated_policy_scope(self._scope)
        if (
            not callable(provider)
            or scope is None
            or not self._candidate_major_names
        ):
            return ()
        try:
            values = await provider(
                application_year=scope.application_year,
                major_names=self._candidate_major_names,
            )
        except Exception:
            return ()
        if not isinstance(values, Sequence) or isinstance(
            values,
            (str, bytes, bytearray),
        ):
            return ()
        rows: list[dict[str, str]] = []
        for item in values:
            if not isinstance(item, Mapping):
                continue
            major_name = str(
                item.get("major_name") or ""
            ).strip()
            class_code = str(
                item.get("class_code") or ""
            ).strip()
            class_name = str(
                item.get("class_name") or ""
            ).strip()
            if major_name and (class_code or class_name):
                rows.append({
                    "major_name": major_name,
                    "class_code": class_code,
                    "class_name": class_name,
                })
        return tuple(rows)

    async def search(
        self,
        call: ReportToolCall,
    ) -> _PolicySearchOutcome:
        if call.name != POLICY_SEARCH_TOOL_NAME:
            raise ReportExplainRejected("TOOL_NOT_ALLOWED")
        if set(call.arguments) != {"query_text"}:
            raise ReportExplainRejected("TOOL_ARGUMENTS_INVALID")
        query_text = call.arguments.get("query_text")
        if (
            not isinstance(query_text, str)
            or not query_text.strip()
            or len(query_text.strip()) > 500
        ):
            raise ReportExplainRejected("TOOL_ARGUMENTS_INVALID")
        effective_query_text = (
            self._bound_query_text
            or sanitize_policy_search_query(query_text)
        )
        if self._resolution.status != "RESOLVED":
            raise ReportExplainRejected("CANDIDATE_NOT_RESOLVED")
        if effective_query_text in self._search_cache:
            return self._search_cache[effective_query_text]
        scope = _validated_policy_scope(self._scope)
        if scope is None:
            return _empty_policy_outcome(
                status="SCOPE_MISMATCH",
                limitation=(
                    "当前报告的省份、年份、科类或批次信息不完整或暂不支持，"
                    "因此无法确认招生章程限制。"
                ),
            )
        if not self._resolution.school_id:
            return _empty_policy_outcome(
                status="SCOPE_MISMATCH",
                failure_reason="POLICY_SCHOOL_IDENTITY_MISSING",
                limitation=(
                    "当前报告缺少可用于匹配招生章程的学校信息，"
                    "因此无法确认相关限制。"
                ),
            )
        if self._retriever is None:
            return _empty_policy_outcome(
                status="UNAVAILABLE",
                failure_reason="POLICY_RETRIEVAL_UNAVAILABLE",
                limitation=_POLICY_RETRIEVAL_UNAVAILABLE_LIMITATION,
            )
        retrieval_query_text = retrieval_query_text_for_scope(
            effective_query_text,
            self._policy_scope_kind,
        )
        section_keywords = retrieval_section_keywords_for_scope(
            self._policy_scope_kind
        )

        async def _retrieve(
            query_text: str,
            section_path_keywords: tuple[str, ...],
        ) -> PolicyRetrievalResult:
            return await self._retriever.retrieve(
                PolicyRetrievalQuery(
                    principal_id=self._principal_id,
                    query_text=query_text,
                    scope=scope,
                    release_id=self._release_id,
                    mode="hybrid",
                    school_ids=(self._resolution.school_id,),
                    document_types=("charter",),
                    top_k=MAX_POLICY_EVIDENCE,
                    pool_k=20,
                    section_path_keywords=section_path_keywords,
                )
            )

        try:
            result = await _retrieve(
                retrieval_query_text,
                section_keywords,
            )
            if (
                section_keywords
                and (
                    result.status == "NO_EVIDENCE"
                    or not result.evidence
                )
            ):
                result = await _retrieve(
                    effective_query_text,
                    (),
                )
        except PolicyRetrievalError:
            return _empty_policy_outcome(
                status="UNAVAILABLE",
                failure_reason="POLICY_RETRIEVAL_UNAVAILABLE",
                limitation=_POLICY_RETRIEVAL_UNAVAILABLE_LIMITATION,
            )
        except Exception:
            return _empty_policy_outcome(
                status="UNAVAILABLE",
                failure_reason="POLICY_RETRIEVAL_UNAVAILABLE",
                limitation=_POLICY_RETRIEVAL_UNAVAILABLE_LIMITATION,
            )
        if (
            not isinstance(result, PolicyRetrievalResult)
            or result.release_id != self._release_id
        ):
            return _empty_policy_outcome(
                status="SCOPE_MISMATCH",
                limitation=_POLICY_SCOPE_MISMATCH_LIMITATION,
            )
        if result.status == "RELEASE_UNAVAILABLE":
            return _empty_policy_outcome(
                status="UNAVAILABLE",
                failure_reason="POLICY_RELEASE_UNAVAILABLE",
                limitation=(
                    "当前暂时无法使用招生章程核对功能，请稍后再试。"
                ),
            )
        if result.status == "UNSUPPORTED_SCOPE":
            return _empty_policy_outcome(
                status="SCOPE_MISMATCH",
                limitation=(
                    "当前报告的省份、年份、科类或批次暂不支持"
                    "招生章程核对，因此无法确认相关限制。"
                ),
            )
        diagnostic_limitation = ""
        diagnostic_degraded_reason = ""
        diagnostics = getattr(result, "diagnostics", None)
        degraded_reason = str(
            getattr(diagnostics, "degraded_reason", "") or ""
        ).strip()
        if degraded_reason:
            diagnostic_degraded_reason = degraded_reason
            diagnostic_limitation = _policy_degradation_limitation(
                degraded_reason
            )
        if result.status != "FOUND":
            return _empty_policy_outcome(
                status="NO_EVIDENCE",
                limitation=diagnostic_limitation,
                degraded_reason=diagnostic_degraded_reason,
            )

        raw_items = getattr(result, "evidence", ())
        if (
            not isinstance(raw_items, Sequence)
            or isinstance(raw_items, (str, bytes, bytearray))
        ):
            return _empty_policy_outcome(
                status="UNAVAILABLE",
                failure_reason="POLICY_RETRIEVAL_UNAVAILABLE",
                limitation=(
                    "暂时无法验证招生章程核对结果，请稍后再试。"
                ),
            )
        truncated = len(raw_items) >= MAX_POLICY_EVIDENCE
        raw_evidence = tuple(raw_items)[:MAX_POLICY_EVIDENCE]
        valid_evidence: list[EvidenceRef] = []
        seen_evidence_ids: set[str] = set()
        rejected = 0
        for evidence in raw_evidence:
            if _policy_evidence_is_bound(
                evidence=evidence,
                release_id=self._release_id,
                scope=scope,
                school_id=self._resolution.school_id,
                applicable_as_of=self._applicable_as_of,
            ):
                if evidence.evidence_id in seen_evidence_ids:
                    continue
                seen_evidence_ids.add(evidence.evidence_id)
                valid_evidence.append(evidence)
            else:
                rejected += 1
        if not valid_evidence:
            return _empty_policy_outcome(
                status=(
                    "SCOPE_MISMATCH"
                    if raw_evidence
                    else "NO_EVIDENCE"
                ),
                limitation=(
                    _POLICY_SCOPE_MISMATCH_LIMITATION
                    if rejected
                    else ""
                ),
            degraded_reason=diagnostic_degraded_reason,
            )
        if (
            self._policy_scope_kind
            == POLICY_SCOPE_SCHOOL_WIDE_ENUMERATION
        ):
            valid_evidence = list(
                _policy_evidence_in_source_order(
                    tuple(valid_evidence)
                )
            )

        academic_unit_names = await self._academic_unit_names()
        major_catalog_classes = (
            await self._major_catalog_classes()
        )
        citations: list[ReportExplanationCitationView] = []
        facts: list[ReportOverviewFact] = []
        for evidence in valid_evidence:
            document = evidence.document
            citation = ReportExplanationCitationView(
                evidence_id=evidence.evidence_id,
                evidence_type=evidence.evidence_type or "DOCUMENT",
                label=str(document.title or "").strip(),
                source_uri=str(document.source_uri or "").strip(),
                section_path=str(document.section_path or "").strip(),
                release_id=document.release_id,
                content_sha256=evidence.content_sha256,
                excerpt=str(document.excerpt or "").strip(),
                applicable_candidate_refs=(
                    (self._resolution.candidate_ref,)
                    if self._resolution.candidate_ref
                    else ()
                ),
                applicable_candidate_labels=(
                    (
                        self._resolution.candidate_labels[:1]
                        if self._resolution.candidate_ref
                        else ()
                    )
                ),
            )
            registered = self._registry.register_policy(
                citation,
                query_text=effective_query_text,
                candidate_major_names=(
                    self._candidate_major_names
                ),
                academic_unit_names=academic_unit_names,
                major_catalog_classes=major_catalog_classes,
                policy_scope_kind=self._policy_scope_kind,
            )
            if not registered.fact.text.strip():
                continue
            citations.append(registered.citation)
            facts.append(registered.fact)
        limitations: list[str] = []
        if rejected:
            limitations.append(
                "部分不适用于当前报告的内容已自动排除。"
            )
        if diagnostic_limitation:
            limitations.append(diagnostic_limitation)
        if any(
            "普通高等学校招生体检工作指导意见"
            in str(evidence.document.excerpt)
            and "健康状况不符合相关专业录取要求"
            in str(evidence.document.excerpt)
            for evidence in valid_evidence
        ):
            limitations.append(_POLICY_HEALTH_CATCH_ALL_EXPLANATION)
        outcome = _PolicySearchOutcome(
            status="FOUND",
            bundle=ReportFactBundle(
                facts=tuple(facts),
                citations=tuple(citations),
                forbidden_names=(),
                candidate_major_names=self._candidate_major_names,
            ),
            limitation="；".join(_unique(limitations)),
            degraded_reason=diagnostic_degraded_reason,
            truncated=truncated,
        )
        self._search_cache[effective_query_text] = outcome
        return outcome


class ReportEvidenceTool:
    """按 evidence_id 读取当前 run 已注册证据，不访问数据库。"""

    def __init__(self, registry: ReportEvidenceRegistry) -> None:
        self._registry = registry

    def execute(self, call: ReportToolCall) -> ReportFactBundle:
        if call.name != EVIDENCE_DETAIL_TOOL_NAME:
            raise ReportExplainRejected("TOOL_NOT_ALLOWED")
        if set(call.arguments) != {"evidence_ids"}:
            raise ReportExplainRejected("TOOL_ARGUMENTS_INVALID")
        raw_ids = call.arguments.get("evidence_ids")
        if (
            not isinstance(raw_ids, Sequence)
            or isinstance(raw_ids, (str, bytes, bytearray))
            or not 1 <= len(raw_ids) <= MAX_EVIDENCE_DETAIL
        ):
            raise ReportExplainRejected("TOOL_ARGUMENTS_INVALID")
        evidence_ids: list[str] = []
        for raw in raw_ids:
            if (
                not isinstance(raw, str)
                or not raw.strip()
                or len(raw.strip()) > 200
            ):
                raise ReportExplainRejected("TOOL_ARGUMENTS_INVALID")
            evidence_id = raw.strip()
            if evidence_id in evidence_ids:
                raise ReportExplainRejected("TOOL_ARGUMENTS_INVALID")
            evidence_ids.append(evidence_id)
        bundle = self._registry.detail_bundle(evidence_ids)
        if bundle is None:
            raise ReportExplainRejected("EVIDENCE_NOT_REGISTERED")
        return bundle


class GrpcReportExplanationModel:
    """只消费 LLMGateway 已注册 report_explain Prompt/Schema 的 adapter。"""

    def __init__(
        self,
        channel: grpc.aio.Channel,
        *,
        plan_max_tokens: int = 2048,
        answer_max_tokens: int = 4096,
        timeout_ms: int = 20000,
    ) -> None:
        if (
            plan_max_tokens <= 0
            or answer_max_tokens <= 0
            or timeout_ms <= 0
        ):
            raise ValueError("报告解释模型 token 与超时上限必须为正数")
        self._stub = llmgw_pb2_grpc.LLMGatewayStub(channel)
        self._plan_max_tokens = plan_max_tokens
        self._answer_max_tokens = answer_max_tokens
        self._timeout_ms = timeout_ms

    async def plan(self, request: ReportPlanRequest) -> ReportToolPlan:
        contract = report_explain_prompt_contract(
            request.report_explain_contract_version
        )
        response = await self._chat(
            llmgw_pb2.ChatRequest(
                trace=common_pb2.Trace(
                    trace_id=request.run_id,
                    session_id=request.session_id,
                    node="report-explain-plan",
                ),
                role=REPORT_EXPLAIN_ROLE,
                messages=(
                    llmgw_pb2.Msg(
                        role="user",
                        content=request.question,
                    ),
                ),
                json_schema=json.dumps(
                    plan_schema(),
                    ensure_ascii=False,
                    separators=(",", ":"),
                ),
                temperature=0,
                max_tokens=self._plan_max_tokens,
                timeout_ms=self._timeout_ms,
                session_id=request.session_id,
                run_id=request.run_id,
                release_id=request.release_id,
                logical_call_id=(
                    (
                        "agent-execution:"
                        f"{request.agent_execution_id}:plan:"
                        f"{request.round_no}"
                    )
                    if request.agent_execution_id
                    else (
                        f"report-explain:{request.run_id}:plan:"
                        f"{request.round_no}"
                    )
                ),
                prompt_template_key=contract.plan_prompt_key,
                prompt_template_version=contract.plan_prompt_version,
                response_schema_key=contract.plan_schema_key,
                response_schema_version=contract.plan_schema_version,
                data_classification="PRINCIPAL_DATA",
                data_class=llmgw_pb2.PRINCIPAL_DATA,
                prompt_variables={
                    "parent_result_version": (
                        request.parent_result_version
                    ),
                    "round_no": str(request.round_no),
                    "previous_tool_calls_json": (
                        request.previous_tool_calls_json
                    ),
                    "tool_results_json": request.tool_results_json,
                    "available_tools_json": AVAILABLE_TOOLS_JSON,
                    "candidate_context_json": (
                        request.candidate_context_json
                    ),
                    "conversation_context_json": (
                        request.conversation_context_json
                    ),
                },
            ),
            metadata=(("x-principal-id", request.principal_id),),
        )
        return _parse_plan_payload(_structured_payload(response))

    async def answer(
        self,
        request: ReportAnswerRequest,
    ) -> ReportAnswerDraft:
        contract = report_explain_prompt_contract(
            request.report_explain_contract_version
        )
        if request.answer_attempt < 1:
            raise ValueError("报告解释回答 attempt 必须从 1 开始")
        prompt_variables = {
            "parent_result_version": request.parent_result_version,
            "facts_json": request.facts_json,
            "conversation_context_json": (
                request.conversation_context_json
            ),
        }
        if contract.supports_tier_basis_skeleton:
            prompt_variables["answer_skeleton_json"] = (
                request.answer_skeleton_json
            )
        messages = [
            llmgw_pb2.Msg(
                role="user",
                content=request.question,
            )
        ]
        retry_feedback = request.answer_retry_feedback.strip()
        if retry_feedback:
            messages.append(
                llmgw_pb2.Msg(
                    role="user",
                    content=retry_feedback,
                )
            )
        answer_suffix = "answer"
        if request.answer_attempt > 1:
            answer_suffix = (
                f"answer:retry:{request.answer_attempt - 1}"
            )
        response = await self._chat(
            llmgw_pb2.ChatRequest(
                trace=common_pb2.Trace(
                    trace_id=request.run_id,
                    session_id=request.session_id,
                    node="report-explain-answer",
                ),
                role=REPORT_EXPLAIN_ROLE,
                messages=messages,
                json_schema=json.dumps(
                    answer_schema(),
                    ensure_ascii=False,
                    separators=(",", ":"),
                ),
                temperature=0,
                max_tokens=self._answer_max_tokens,
                timeout_ms=self._timeout_ms,
                session_id=request.session_id,
                run_id=request.run_id,
                release_id=request.release_id,
                logical_call_id=(
                    (
                        "agent-execution:"
                        f"{request.agent_execution_id}:"
                        f"{answer_suffix}"
                    )
                    if request.agent_execution_id
                    else (
                        f"report-explain:{request.run_id}:"
                        f"{answer_suffix}"
                    )
                ),
                prompt_template_key=contract.answer_prompt_key,
                prompt_template_version=contract.answer_prompt_version,
                response_schema_key=contract.answer_schema_key,
                response_schema_version=contract.answer_schema_version,
                data_classification="PRINCIPAL_DATA",
                data_class=llmgw_pb2.PRINCIPAL_DATA,
                prompt_variables=prompt_variables,
            ),
            metadata=(("x-principal-id", request.principal_id),),
        )
        return _parse_answer_payload(_structured_payload(response))

    async def _chat(self, request, *, metadata):
        role = str(request.role or "report_explain")
        node_name = (
            "plan"
            if request.trace.node.endswith("-plan")
            else "answer"
        )
        model_id = ""
        with observed_span(
            "agent.model_call",
            {
                "model_role": role,
                "node_name": node_name,
                "run_id": str(request.run_id or ""),
            },
        ) as span:
            try:
                response = await self._stub.Chat(
                    request,
                    metadata=metadata,
                    timeout=self._timeout_ms / 1000 + 1,
                )
            except grpc.aio.AioRpcError as exc:
                raise ReportExplainUnavailable(
                    _grpc_error_reason(exc)
                ) from exc
            except TimeoutError as exc:
                raise ReportExplainUnavailable(
                    "MODEL_TIMEOUT"
                ) from exc
            else:
                model_id = str(response.model or "")
                usage = response.usage
                cost = response.cost_detail
                span.set_attribute("model_id", model_id)
                span.set_attribute(
                    "input_tokens",
                    int(usage.input_tokens),
                )
                span.set_attribute(
                    "output_tokens",
                    int(usage.output_tokens),
                )
                span.set_attribute(
                    "cost_micro_cny",
                    int(cost.actual_micro_cny),
                )
                span.set_attribute(
                    "cache_hit",
                    bool(response.cache_hit),
                )
                mark_span_success(span)
                return response


@dataclass(frozen=True, slots=True)
class ReportExplanationOutcome:
    payload: dict[str, Any]
    decision_rounds: int = 0
    tool_calls_used: int = 0
    tool_trace: tuple["ReportToolTrace", ...] = ()


@dataclass(frozen=True, slots=True)
class ReportToolTrace:
    tool_name: str
    candidate_ref: str
    status: str
    duration_ms: int
    evidence_ids: tuple[str, ...]
    error_code: str = ""
    arguments: Mapping[str, Any] = field(
        default_factory=dict,
        repr=False,
        compare=False,
    )
    step_no: int = 0
    decision_round: int = 0
    action: str = ""
    actor: str = "RUNTIME"
    query_origin: str = ""
    recovery_of: str = ""

    def event_payload(
        self,
        *,
        principal_id: str = "",
        run_id: str = "",
        step_no: int | None = None,
    ) -> dict[str, Any]:
        return tool_trace_event_payload(
            tool_name=self.tool_name,
            candidate_ref=self.candidate_ref,
            status=self.status,
            duration_ms=self.duration_ms,
            evidence_ids=self.evidence_ids,
            error_code=self.error_code,
            arguments=self.arguments,
            principal_id=principal_id,
            run_id=run_id,
            step_no=(
                self.step_no
                if step_no is None
                else step_no
            ),
            decision_round=self.decision_round,
            action=(
                self.action
                or action_for_tool_status(self.status)
            ),
            actor=self.actor,
            query_origin=self.query_origin,
            recovery_of=self.recovery_of,
        )


class _GraphState(TypedDict, total=False):
    decision_rounds: int
    tool_calls_used: int
    seen_tool_calls: tuple[str, ...]
    pending_calls: tuple[ReportToolCall, ...]
    previous_tool_calls: tuple[dict[str, Any], ...]
    fact_bundle: ReportFactBundle | None
    candidate_bundle_used: bool
    policy_search_attempted: bool
    policy_presearch_completed: bool
    policy_evidence_found: bool
    policy_retrieval_degraded: bool
    policy_failure_reason: str
    policy_limitations: tuple[str, ...]
    tool_traces: tuple[ReportToolTrace, ...]
    planner_failure_reason: str
    failure_reason: str
    result_payload: dict[str, Any]


class ReportExplanationAgent:
    """单 Agent 子图：最多两轮规划，仅执行白名单只读工具。"""

    def __init__(
        self,
        model: ReportExplanationModel | None,
        *,
        policy_retriever: ReportPolicyRetriever | None = None,
        major_catalog: MajorCatalog | None = None,
        policy_answer_presenter: (
            PolicyAnswerPresenter | None
        ) = None,
    ) -> None:
        self._model = model
        self._policy_retriever = policy_retriever
        self._major_catalog = major_catalog
        self._policy_answer_presenter = (
            policy_answer_presenter
            or DEFAULT_POLICY_ANSWER_PRESENTER
        )

    async def explain(
        self,
        *,
        result_version: UUID,
        parent_result_version: UUID,
        principal_id: str,
        session_id: UUID,
        run_id: UUID,
        release_id: str,
        question: str,
        parent_payload: Mapping[str, Any],
        scope: Mapping[str, str],
        eligibility_artifact: Mapping[str, Any] | None = None,
        applicable_as_of: date | None = None,
        conversation_context: Mapping[str, Any] | None = None,
        report_explain_contract_version: str = (
            CURRENT_REPORT_EXPLAIN_CONTRACT_VERSION
        ),
        effective_mode: str | None = None,
        resolved_candidate_ref: str = "",
        validated_resolution: Mapping[str, Any] | None = None,
    ) -> ReportExplanationOutcome:
        outcome = await self._explain(
            result_version=result_version,
            parent_result_version=parent_result_version,
            principal_id=principal_id,
            session_id=session_id,
            run_id=run_id,
            release_id=release_id,
            question=question,
            parent_payload=parent_payload,
            scope=scope,
            eligibility_artifact=eligibility_artifact,
            applicable_as_of=applicable_as_of,
            conversation_context=conversation_context,
            report_explain_contract_version=(
                report_explain_contract_version
            ),
            effective_mode=effective_mode,
            resolved_candidate_ref=resolved_candidate_ref,
            validated_resolution=validated_resolution,
        )
        payload = outcome.payload
        if effective_mode is not None:
            payload = _project_readonly_explanation_payload(
                payload,
                effective_mode=effective_mode,
                parent_payload=parent_payload,
                question=question,
                result_version=result_version,
                parent_result_version=parent_result_version,
                eligibility_artifact=eligibility_artifact,
                resolved_candidate_ref=resolved_candidate_ref,
                report_explain_contract_version=(
                    report_explain_contract_version
                ),
            )
        return ReportExplanationOutcome(
            payload=await apply_supported_followups(
                payload,
                parent_payload=parent_payload,
                question=question,
                conversation_context=conversation_context,
                release_id=release_id,
                scope=scope,
                policy_retriever=self._policy_retriever,
            ),
            decision_rounds=outcome.decision_rounds,
            tool_calls_used=outcome.tool_calls_used,
            tool_trace=outcome.tool_trace,
        )

    async def explain_durable(
        self,
        *,
        dsn: str,
        execution,
        lease,
        result_version: UUID | None = None,
        parent_result_version: UUID,
        principal_id: str,
        session_id: UUID,
        run_id: UUID,
        release_id: str,
        question: str,
        parent_payload: Mapping[str, Any],
        scope: Mapping[str, str],
        eligibility_artifact: Mapping[str, Any] | None = None,
        applicable_as_of: date | None = None,
        conversation_context: Mapping[str, Any] | None = None,
        report_explain_contract_version: str = (
            CURRENT_REPORT_EXPLAIN_CONTRACT_VERSION
        ),
        effective_mode: str | None = None,
        resolved_candidate_ref: str = "",
        validated_resolution: Mapping[str, Any] | None = None,
        precomputed_payload: Mapping[str, Any] | None = None,
    ) -> ReportExplanationOutcome:
        """新 DURABLE run 的唯一入口，复用同一 Agent 工具与渲染语义。"""
        from app.run_lifecycle.report_explain_durable import (
            run_durable_report_explanation,
        )

        durable_result_version = (
            result_version
            if result_version is not None
            else execution.result_version
        )
        if durable_result_version != execution.result_version:
            raise ValueError(
                "durable result_version must match execution"
            )
        return await run_durable_report_explanation(
            dsn=dsn,
            execution=execution,
            lease=lease,
            model=self._model,
            policy_retriever=self._policy_retriever,
            major_catalog=self._major_catalog,
            policy_answer_presenter=(
                self._policy_answer_presenter
            ),
            result_version=durable_result_version,
            parent_result_version=parent_result_version,
            principal_id=principal_id,
            session_id=session_id,
            run_id=run_id,
            release_id=release_id,
            question=question,
            parent_payload=parent_payload,
            scope=scope,
            eligibility_artifact=eligibility_artifact,
            applicable_as_of=applicable_as_of,
            conversation_context=conversation_context,
            report_explain_contract_version=(
                report_explain_contract_version
            ),
            effective_mode=effective_mode,
            resolved_candidate_ref=resolved_candidate_ref,
            validated_resolution=validated_resolution,
            precomputed_payload=precomputed_payload,
        )

    async def _explain(
        self,
        *,
        result_version: UUID,
        parent_result_version: UUID,
        principal_id: str,
        session_id: UUID,
        run_id: UUID,
        release_id: str,
        question: str,
        parent_payload: Mapping[str, Any],
        scope: Mapping[str, str],
        eligibility_artifact: Mapping[str, Any] | None = None,
        applicable_as_of: date | None = None,
        conversation_context: Mapping[str, Any] | None = None,
        report_explain_contract_version: str = (
            CURRENT_REPORT_EXPLAIN_CONTRACT_VERSION
        ),
        effective_mode: str | None = None,
        resolved_candidate_ref: str = "",
        validated_resolution: Mapping[str, Any] | None = None,
    ) -> ReportExplanationOutcome:
        if effective_mode not in {
            None,
            REPORT_EXPLANATION_EFFECTIVE_MODE,
            MIXED_READONLY_EFFECTIVE_MODE,
        }:
            raise ReportExplainRejected(
                "READONLY_EXPLANATION_MODE_INVALID"
            )
        contract = report_explain_prompt_contract(
            report_explain_contract_version
        )
        fallback = lambda reason: build_deterministic_report_explanation(
            result_version=result_version,
            parent_result_version=parent_result_version,
            question=question,
            payload=parent_payload,
            degraded=True,
            degradation_reason=reason,
        )
        if _PLAN_GROUP_LIST_QUESTION_PATTERN.search(question):
            plan_group_list = _build_plan_group_list_explanation(
                result_version=result_version,
                parent_result_version=parent_result_version,
                payload=parent_payload,
            )
            if plan_group_list is not None:
                return ReportExplanationOutcome(
                    payload=plan_group_list
                )
        conversation_memory = _normalize_conversation_context(
            conversation_context
        )
        conversation_context_json = conversation_memory.to_json()
        if effective_mode is None:
            policy_question_required = (
                question_requires_policy_evidence(question)
            )
            authorized_tools = ALLOWED_TOOL_NAMES
        else:
            policy_question_required = (
                effective_mode
                == MIXED_READONLY_EFFECTIVE_MODE
            )
            authorized_tools = (
                _MIXED_READONLY_ALLOWED_TOOLS
                if policy_question_required
                else _REPORT_EXPLANATION_ALLOWED_TOOLS
            )
        candidate_resolution = _resolve_candidate_question(
            question,
            parent_payload,
            previous_candidate_refs=(
                conversation_memory.previous_candidate_refs
            ),
        )
        if resolved_candidate_ref:
            candidate_resolution = _candidate_resolution_for_ref(
                parent_payload,
                resolved_candidate_ref,
            )
        (
            _report_policy_routing_source,
            report_policy_scope_kind,
            _report_policy_scope_source,
            _report_deterministic_scope,
            _report_scope_complete,
        ) = _policy_routing_context(
            question=question,
            candidate_resolution=candidate_resolution,
            validated_resolution=validated_resolution,
        )
        if candidate_resolution.status in {
            "AMBIGUOUS",
            "NOT_FOUND",
            "CONTEXT_UNRESOLVED",
        }:
            return ReportExplanationOutcome(
                payload=_candidate_clarification_payload(
                    result_version=result_version,
                    parent_result_version=parent_result_version,
                    resolution=candidate_resolution,
                )
            )
        tier_skeleton = (
            _build_tier_explanation_skeleton(
                result_version=result_version,
                parent_result_version=parent_result_version,
                payload=parent_payload,
                candidate_ref=candidate_resolution.candidate_ref,
                eligibility_artifact=eligibility_artifact,
                question=question,
                explains_safe_guard_basis=(
                    contract.explains_safe_guard_basis
                ),
            )
            if (
                not policy_question_required
                and contract.supports_tier_basis_skeleton
                and _tier_explanation_requested(question)
            )
            else None
        )
        risk_explanation = (
            _build_candidate_risk_explanation(
                result_version=result_version,
                parent_result_version=parent_result_version,
                payload=parent_payload,
                candidate_ref=candidate_resolution.candidate_ref,
                eligibility_artifact=eligibility_artifact,
                explains_safe_guard_basis=(
                    contract.explains_safe_guard_basis
                ),
            )
            if (
                tier_skeleton is None
                and not policy_question_required
                and candidate_resolution.status == "RESOLVED"
                and contract.explains_safe_guard_basis
                and _CANDIDATE_RISK_QUESTION_PATTERN.search(question)
                is not None
            )
            else None
        )
        if risk_explanation is not None:
            return ReportExplanationOutcome(
                payload=risk_explanation
            )
        if (
            policy_question_required
            and candidate_resolution.status != "RESOLVED"
        ):
            return ReportExplanationOutcome(
                payload=_policy_clarification_payload(
                    result_version=result_version,
                    parent_result_version=parent_result_version,
                )
            )
        registry = ReportEvidenceRegistry(
            release_id=release_id,
            payload=parent_payload,
        )
        overview_tool = ReportOverviewTool(
            payload=parent_payload,
            scope=scope,
        )
        candidate_tool = ReportCandidateTool(
            payload=parent_payload,
            eligibility_artifact=eligibility_artifact,
            explains_safe_guard_basis=(
                contract.explains_safe_guard_basis
            ),
        )
        (
            candidate_major_names,
            candidate_major_group,
            candidate_academic_unit_names,
        ) = _candidate_policy_scope_context(
            parent_payload,
            candidate_resolution.candidate_ref,
        )
        policy_tool = ReportPolicyTool(
            retriever=self._policy_retriever,
            principal_id=principal_id,
            release_id=release_id,
            scope=scope,
            resolution=candidate_resolution,
            applicable_as_of=applicable_as_of,
            registry=registry,
            candidate_major_names=candidate_major_names,
            candidate_major_group=candidate_major_group,
            candidate_academic_unit_names=(
                candidate_academic_unit_names
            ),
            bound_query_text=question,
        )
        evidence_tool = ReportEvidenceTool(registry)

        if (
            policy_question_required
            and candidate_resolution.status == "RESOLVED"
            and _policy_cross_year_reuse_boundary_question(question)
        ):
            policy_call = ReportToolCall(
                name=POLICY_SEARCH_TOOL_NAME,
                arguments={
                    "query_text": question.strip()[:500],
                },
            )
            started = perf_counter()
            policy_outcome = await policy_tool.search(
                policy_call
            )
            trace_status, trace_error = _policy_trace_status(
                policy_outcome
            )
            overview_result = overview_tool.execute(
                ReportToolCall(
                    name=OVERVIEW_TOOL_NAME,
                    arguments={},
                )
            )
            candidate_result = candidate_tool.execute(
                ReportToolCall(
                    name=CANDIDATE_TOOL_NAME,
                    arguments={
                        "candidate_ref": (
                            candidate_resolution.candidate_ref
                        ),
                    },
                )
            )
            boundary_payload = _deterministic_policy_answer_payload(
                result_version=result_version,
                parent_result_version=parent_result_version,
                fact_bundle=None,
                resolution=candidate_resolution,
                failure_reason="",
                query_text=question,
                degraded=False,
                remove_classification_labels=(
                    effective_mode
                    == MIXED_READONLY_EFFECTIVE_MODE
                ),
            )
            if boundary_payload is not None:
                boundary_payload = _with_report_policy_routing(
                    boundary_payload,
                    answer_mode=(
                        POLICY_ANSWER_MODE_DETERMINISTIC
                    ),
                    policy_scope_kind=(
                        report_policy_scope_kind
                    ),
                    reason_code="CROSS_YEAR_REUSE_BOUNDARY",
                    mark_all_policy_blocks=True,
                )
                return ReportExplanationOutcome(
                    payload=boundary_payload,
                    decision_rounds=0,
                    tool_calls_used=3,
                    tool_trace=(
                        ReportToolTrace(
                            tool_name=_trace_tool_name(
                                OVERVIEW_TOOL_NAME
                            ),
                            candidate_ref=(
                                candidate_resolution.candidate_ref
                            ),
                            status="OK",
                            duration_ms=0,
                            evidence_ids=_trace_evidence_ids(
                                overview_result
                            ),
                            arguments={"focus": "GENERAL"},
                        ),
                        ReportToolTrace(
                            tool_name=_trace_tool_name(
                                CANDIDATE_TOOL_NAME
                            ),
                            candidate_ref=(
                                candidate_resolution.candidate_ref
                            ),
                            status="OK",
                            duration_ms=0,
                            evidence_ids=_trace_evidence_ids(
                                candidate_result
                            ),
                            arguments={
                                "candidate_ref": (
                                    candidate_resolution.candidate_ref
                                ),
                            },
                        ),
                        ReportToolTrace(
                            tool_name=_trace_tool_name(
                                POLICY_SEARCH_TOOL_NAME
                            ),
                            candidate_ref=(
                                candidate_resolution.candidate_ref
                            ),
                            status=trace_status,
                            duration_ms=_elapsed_ms(started),
                            evidence_ids=_trace_evidence_ids(
                                policy_outcome.bundle
                            ),
                            error_code=trace_error,
                            arguments={
                                "query_text": (
                                    sanitize_policy_search_query(
                                        question
                                    )
                                ),
                            },
                            query_origin="DETERMINISTIC_BOUND",
                        ),
                    ),
                )

        initial_tool_traces: tuple[ReportToolTrace, ...] = ()
        initial_fact_bundle: ReportFactBundle | None = None
        initial_seen_tool_calls: tuple[str, ...] = ()
        initial_previous_tool_calls: tuple[
            dict[str, Any], ...
        ] = ()
        initial_policy_limitations: tuple[str, ...] = ()
        initial_policy_search_attempted = False
        initial_policy_presearch_completed = False
        initial_policy_evidence_found = False
        initial_policy_retrieval_degraded = False
        if (
            self._model is not None
            and policy_question_required
            and candidate_resolution.status == "RESOLVED"
        ):
            policy_call = ReportToolCall(
                name=POLICY_SEARCH_TOOL_NAME,
                arguments={
                    "query_text": question.strip()[:500],
                },
            )
            started = perf_counter()
            policy_outcome = await policy_tool.search(
                policy_call
            )
            (
                trace_status,
                trace_error,
            ) = _policy_trace_status(policy_outcome)
            if policy_outcome.status != "FOUND":
                trace = ReportToolTrace(
                    tool_name=POLICY_SEARCH_TOOL_NAME,
                    candidate_ref=(
                        candidate_resolution.candidate_ref
                    ),
                    status=trace_status,
                    duration_ms=_elapsed_ms(started),
                    evidence_ids=(),
                    error_code=trace_error,
                    arguments={
                        "query_text": sanitize_policy_search_query(
                            question
                        ),
                    },
                    query_origin="DETERMINISTIC_BOUND",
                )
                report_traces = [
                    ReportToolTrace(
                        tool_name=_trace_tool_name(
                            OVERVIEW_TOOL_NAME
                        ),
                        candidate_ref=(
                            candidate_resolution.candidate_ref
                        ),
                        status="OK",
                        duration_ms=0,
                        evidence_ids=_trace_evidence_ids(
                            overview_tool.execute(
                                ReportToolCall(
                                    name=OVERVIEW_TOOL_NAME,
                                    arguments={},
                                )
                            )
                        ),
                        arguments={"focus": "GENERAL"},
                    ),
                ]
                if candidate_resolution.status == "RESOLVED":
                    report_traces.append(
                        ReportToolTrace(
                            tool_name=_trace_tool_name(
                                CANDIDATE_TOOL_NAME
                            ),
                            candidate_ref=(
                                candidate_resolution.candidate_ref
                            ),
                            status="OK",
                            duration_ms=0,
                            evidence_ids=_trace_evidence_ids(
                                candidate_tool.execute(
                                    ReportToolCall(
                                        name=CANDIDATE_TOOL_NAME,
                                        arguments={
                                            "candidate_ref": (
                                                candidate_resolution.candidate_ref
                                            ),
                                        },
                                    )
                                )
                            ),
                            arguments={
                                "candidate_ref": (
                                    candidate_resolution.candidate_ref
                                ),
                            },
                        ),
                    )
                failure_reason = (
                    policy_outcome.failure_reason
                    if policy_outcome.status != "NO_EVIDENCE"
                    else ""
                )
                limitations = (
                    (policy_outcome.limitation,)
                    if policy_outcome.limitation
                    else ()
                )
                insufficient = _policy_insufficient_evidence_payload(
                        result_version=result_version,
                        parent_result_version=(
                            parent_result_version
                        ),
                        candidate_ref=(
                            candidate_resolution.candidate_ref
                        ),
                        failure_reason=failure_reason,
                        limitations=limitations,
                    )
                insufficient = _with_report_policy_routing(
                    insufficient,
                    answer_mode=(
                        POLICY_ANSWER_MODE_DETERMINISTIC
                    ),
                    policy_scope_kind=(
                        report_policy_scope_kind
                    ),
                    reason_code=(
                        failure_reason
                        or (
                            "NO_POLICY_EVIDENCE"
                            if policy_outcome.status
                            == "NO_EVIDENCE"
                            else policy_outcome.status
                        )
                    ),
                )
                return ReportExplanationOutcome(
                    payload=insufficient,
                    decision_rounds=0,
                    tool_calls_used=len(report_traces) + 1,
                    tool_trace=(*report_traces, trace),
                )
            initial_tool_traces = (
                ReportToolTrace(
                    tool_name=POLICY_SEARCH_TOOL_NAME,
                    candidate_ref=(
                        candidate_resolution.candidate_ref
                    ),
                    status=trace_status,
                    duration_ms=_elapsed_ms(started),
                    evidence_ids=_trace_evidence_ids(
                        policy_outcome.bundle
                    ),
                    error_code=trace_error,
                    arguments={
                        "query_text": sanitize_policy_search_query(
                            question
                        ),
                    },
                    actor="RUNTIME",
                    query_origin="DETERMINISTIC_BOUND",
                ),
            )
            initial_fact_bundle = policy_outcome.bundle
            initial_seen_tool_calls = (
                _canonical_tool_call(policy_call),
            )
            initial_previous_tool_calls = (
                {
                    "name": POLICY_SEARCH_TOOL_NAME,
                    "arguments": {
                        "query_text": (
                            sanitize_policy_search_query(
                                question
                            )
                        ),
                    },
                },
            )
            initial_policy_search_attempted = True
            initial_policy_presearch_completed = True
            initial_policy_evidence_found = True
            initial_policy_retrieval_degraded = bool(
                policy_outcome.degraded_reason
                or policy_outcome.truncated
            )
            initial_policy_limitations = (
                (policy_outcome.limitation,)
                if policy_outcome.limitation
                else ()
            )

        if (
            not policy_question_required
            and candidate_resolution.status == "RESOLVED"
            and _is_pure_direct_major_list_question(question)
        ):
            direct_payload = _deterministic_direct_major_list_payload(
                result_version=result_version,
                parent_result_version=parent_result_version,
                parent_payload=parent_payload,
                candidate_ref=candidate_resolution.candidate_ref,
            )
            if direct_payload is not None:
                return ReportExplanationOutcome(
                    payload=direct_payload,
                    decision_rounds=0,
                    tool_calls_used=0,
                    tool_trace=(),
                )

        if (
            self._model is not None
            and effective_mode
            != MIXED_READONLY_EFFECTIVE_MODE
            and policy_question_required
            and candidate_resolution.status == "RESOLVED"
            and initial_policy_evidence_found
        ):
            deterministic_subanswer = (
                _prepare_report_policy_subanswer(
                    result_version=result_version,
                    parent_result_version=parent_result_version,
                    question=question,
                    candidate_resolution=candidate_resolution,
                    policy_bundle=initial_fact_bundle,
                    retrieval_status="FOUND",
                    retrieval_degraded=initial_policy_retrieval_degraded,
                    effective_mode=effective_mode,
                    validated_resolution=validated_resolution,
                    extra_limitations=initial_policy_limitations,
                )
            )
            if (
                deterministic_subanswer.deterministic_payload
                is not None
                and not deterministic_subanswer.report_focus_text
            ):
                return ReportExplanationOutcome(
                    payload=(
                        deterministic_subanswer
                        .deterministic_payload
                    ),
                    decision_rounds=0,
                    tool_calls_used=1,
                    tool_trace=initial_tool_traces,
                )

        if self._model is None:
            if tier_skeleton is not None:
                return ReportExplanationOutcome(
                    payload=tier_skeleton.payload
                )
            if policy_question_required:
                candidate_call = ReportToolCall(
                    name=CANDIDATE_TOOL_NAME,
                    arguments={
                        "candidate_ref": (
                            candidate_resolution.candidate_ref
                        ),
                    },
                )
                policy_call = ReportToolCall(
                    name=POLICY_SEARCH_TOOL_NAME,
                    arguments={
                        "query_text": question.strip()[:500],
                    },
                )
                candidate_bundle = candidate_tool.execute(
                    candidate_call
                )
                policy_outcome = await policy_tool.search(policy_call)
                fact_bundle = candidate_bundle.merged_with(
                    policy_outcome.bundle
                )
                policy_trace_status, policy_trace_error = (
                    _policy_trace_status(policy_outcome)
                )
                trail = (
                    ReportToolTrace(
                        tool_name=_trace_tool_name(
                            candidate_call.name
                        ),
                        candidate_ref=(
                            candidate_resolution.candidate_ref
                        ),
                        status="OK",
                        duration_ms=0,
                        evidence_ids=_trace_evidence_ids(
                            candidate_bundle
                        ),
                        arguments={
                            "candidate_ref": (
                                candidate_resolution.candidate_ref
                            ),
                        },
                    ),
                    ReportToolTrace(
                        tool_name=_trace_tool_name(policy_call.name),
                        candidate_ref=(
                            candidate_resolution.candidate_ref
                        ),
                        status=policy_trace_status,
                        duration_ms=0,
                        evidence_ids=_trace_evidence_ids(
                            policy_outcome.bundle
                        ),
                        error_code=policy_trace_error,
                        arguments={
                            "query_text": (
                                sanitize_policy_search_query(
                                    question
                                )
                            ),
                        },
                        query_origin="DETERMINISTIC_BOUND",
                    ),
                )
                if policy_outcome.status == "FOUND":
                    policy_subanswer = (
                        _prepare_report_policy_subanswer(
                            result_version=result_version,
                            parent_result_version=(
                                parent_result_version
                            ),
                            question=question,
                            candidate_resolution=(
                                candidate_resolution
                            ),
                            policy_bundle=fact_bundle,
                            retrieval_status="FOUND",
                            retrieval_degraded=bool(
                                policy_outcome.degraded_reason
                                or policy_outcome.truncated
                            ),
                            effective_mode=effective_mode,
                            validated_resolution=(
                                validated_resolution
                            ),
                            extra_limitations=(
                                (policy_outcome.limitation,)
                                if policy_outcome.limitation
                                else ()
                            ),
                        )
                    )
                    deterministic = (
                        policy_subanswer.deterministic_payload
                    )
                    if deterministic is not None:
                        payload = deterministic
                        if (
                            effective_mode
                            == MIXED_READONLY_EFFECTIVE_MODE
                        ):
                            payload = (
                                _merge_report_and_policy_payloads(
                                    _report_failure_payload(
                                        result_version=result_version,
                                        parent_result_version=(
                                            parent_result_version
                                        ),
                                        question=question,
                                        parent_payload=parent_payload,
                                        candidate_resolution=(
                                            candidate_resolution
                                        ),
                                        eligibility_artifact=(
                                            eligibility_artifact
                                        ),
                                        contract=contract,
                                        reason=(
                                            "REPORT_EXPLAIN_MODEL_DISABLED"
                                        ),
                                    ),
                                    deterministic,
                                )
                            )
                        return ReportExplanationOutcome(
                            payload=payload,
                            tool_calls_used=2,
                            tool_trace=trail,
                        )
                    deterministic_fallback = (
                        _deterministic_policy_answer_payload(
                            result_version=result_version,
                            parent_result_version=(
                                parent_result_version
                            ),
                            fact_bundle=fact_bundle,
                            resolution=candidate_resolution,
                            failure_reason=(
                                "REPORT_EXPLAIN_MODEL_DISABLED"
                            ),
                            query_text=(
                                policy_subanswer
                                .policy_focus_text
                            ),
                            extra_limitations=(
                                (policy_outcome.limitation,)
                                if policy_outcome.limitation
                                else ()
                            ),
                            degraded=True,
                            policy_scope_kind=(
                                policy_subanswer
                                .policy_scope_kind
                            ),
                            remove_classification_labels=(
                                effective_mode
                                == MIXED_READONLY_EFFECTIVE_MODE
                            ),
                        )
                    )
                    if deterministic_fallback is not None:
                        deterministic_fallback = (
                            _with_report_policy_routing(
                                deterministic_fallback,
                                answer_mode=(
                                    POLICY_ANSWER_MODE_DETERMINISTIC_FALLBACK
                                ),
                                policy_scope_kind=(
                                    policy_subanswer
                                    .policy_scope_kind
                                ),
                                reason_code=(
                                    "REPORT_EXPLAIN_MODEL_DISABLED"
                                ),
                                mark_all_policy_blocks=True,
                            )
                        )
                        payload = deterministic_fallback
                        if (
                            effective_mode
                            == MIXED_READONLY_EFFECTIVE_MODE
                        ):
                            payload = (
                                _merge_report_and_policy_payloads(
                                    _report_failure_payload(
                                        result_version=result_version,
                                        parent_result_version=(
                                            parent_result_version
                                        ),
                                        question=question,
                                        parent_payload=parent_payload,
                                        candidate_resolution=(
                                            candidate_resolution
                                        ),
                                        eligibility_artifact=(
                                            eligibility_artifact
                                        ),
                                        contract=contract,
                                        reason=(
                                            "REPORT_EXPLAIN_MODEL_DISABLED"
                                        ),
                                    ),
                                    deterministic_fallback,
                                )
                            )
                        return ReportExplanationOutcome(
                            payload=payload,
                            tool_calls_used=2,
                            tool_trace=trail,
                        )
                failure_reason = (
                    policy_outcome.failure_reason
                    if policy_outcome.status != "NO_EVIDENCE"
                    else ""
                )
                insufficient = _policy_insufficient_evidence_payload(
                        result_version=result_version,
                        parent_result_version=parent_result_version,
                        candidate_ref=(
                            candidate_resolution.candidate_ref
                        ),
                        failure_reason=failure_reason,
                        limitations=(
                            (policy_outcome.limitation,)
                            if policy_outcome.limitation
                            else ()
                        ),
                    )
                insufficient = _with_report_policy_routing(
                    insufficient,
                    answer_mode=(
                        POLICY_ANSWER_MODE_DETERMINISTIC
                    ),
                    policy_scope_kind=(
                        report_policy_scope_kind
                    ),
                    reason_code=(
                        failure_reason or "NO_POLICY_EVIDENCE"
                    ),
                )
                return ReportExplanationOutcome(
                    payload=insufficient,
                    tool_calls_used=2,
                    tool_trace=trail,
                )
            return ReportExplanationOutcome(
                payload=fallback("REPORT_EXPLAIN_MODEL_DISABLED"),
            )

        candidate_context_json = candidate_resolution.context_json()
        model = self._model
        base_identity = {
            "principal_id": principal_id,
            "session_id": str(session_id),
            "run_id": str(run_id),
            "release_id": release_id,
            "parent_result_version": str(parent_result_version),
            "question": question,
            "conversation_context_json": conversation_context_json,
            "report_explain_contract_version": contract.contract_version,
        }

        def trace_call_arguments(
            call: ReportToolCall,
        ) -> tuple[dict[str, Any], str]:
            if call.name == POLICY_SEARCH_TOOL_NAME:
                return (
                    {
                        "query_text": sanitize_policy_search_query(
                            question
                        ),
                    },
                    "DETERMINISTIC_BOUND",
                )
            return dict(call.arguments), ""

        def recover_policy_after_planner_failure(
            state: _GraphState,
            reason: str,
        ) -> _GraphState | None:
            if not policy_question_required:
                return None
            forced_calls = _forced_policy_calls_for_state(
                state,
                question=question,
                resolution=candidate_resolution,
            )
            if not forced_calls:
                return None
            return {
                "decision_rounds": MAX_TOOL_ROUNDS,
                "planner_failure_reason": reason,
                "failure_reason": "",
                "pending_calls": forced_calls,
            }

        async def plan_node(state: _GraphState) -> _GraphState:
            if state.get("failure_reason"):
                return {}
            round_no = int(state.get("decision_rounds", 0)) + 1
            if round_no > MAX_TOOL_ROUNDS:
                return {
                    "failure_reason": "TOOL_ROUND_LIMIT_EXCEEDED",
                    "pending_calls": (),
                }
            fact_bundle = state.get("fact_bundle")
            plan: ReportToolPlan | None = None
            tool_traces = list(state.get("tool_traces", ()))
            try:
                plan = await model.plan(
                    ReportPlanRequest(
                        **base_identity,
                        round_no=round_no,
                        previous_tool_calls_json=json.dumps(
                            list(state.get("previous_tool_calls", ())),
                            ensure_ascii=False,
                            separators=(",", ":"),
                            sort_keys=True,
                        ),
                        tool_results_json=(
                            fact_bundle.planning_json()
                            if fact_bundle is not None
                            else "[]"
                        ),
                        candidate_context_json=candidate_context_json,
                    )
                )
                (
                    plan,
                    ignored_policy_calls,
                ) = _strip_satisfied_policy_search_call(
                    plan,
                    policy_presearch_completed=bool(
                        state.get(
                            "policy_presearch_completed",
                            False,
                        )
                    ),
                )
                if ignored_policy_calls:
                    tool_traces.extend(
                        _rejected_plan_traces(
                            ReportToolPlan(
                                action="CALL_TOOL",
                                tool_calls=ignored_policy_calls,
                            ),
                            candidate_resolution,
                            "DUPLICATE_TOOL_CALL",
                            decision_round=round_no,
                        )
                    )
                had_only_satisfied_policy_call = bool(
                    ignored_policy_calls
                ) and not bool(
                    plan.tool_calls if plan is not None else ()
                )
                calls = _validate_plan(
                    plan,
                    used_calls=int(state.get("tool_calls_used", 0)),
                    seen_calls=tuple(
                        state.get("seen_tool_calls", ())
                    ),
                    resolution=candidate_resolution,
                    allowed_tool_names=frozenset(
                        authorized_tools
                    ),
                )
                (
                    candidate_bundle_used,
                    policy_search_attempted,
                    used_calls,
                ) = _policy_tool_progress(state)
                calls = _include_required_policy_calls(
                    calls,
                    question=question,
                    resolution=candidate_resolution,
                    candidate_bundle_used=candidate_bundle_used,
                    policy_search_attempted=policy_search_attempted,
                    used_calls=used_calls,
                )
            except ReportExplainUnavailable as exc:
                recovered = recover_policy_after_planner_failure(
                    state,
                    exc.reason,
                )
                if recovered is not None:
                    return recovered
                return {
                    "decision_rounds": round_no,
                    "failure_reason": exc.reason,
                    "pending_calls": (),
                }
            except ReportExplainRejected as exc:
                tool_traces.extend(
                    _rejected_plan_traces(
                        plan,
                        candidate_resolution,
                        exc.reason,
                        decision_round=round_no,
                    )
                )
                if (
                    exc.reason == "DUPLICATE_TOOL_CALL"
                    and policy_question_required
                ):
                    forced_calls = _forced_policy_calls_for_state(
                        state,
                        question=question,
                        resolution=candidate_resolution,
                    )
                    return {
                        "decision_rounds": (
                            MAX_TOOL_ROUNDS
                            if forced_calls
                            else round_no
                        ),
                        "failure_reason": "",
                        "pending_calls": forced_calls,
                        "tool_traces": tuple(tool_traces),
                    }
                recovered = recover_policy_after_planner_failure(
                    state,
                    exc.reason,
                )
                if recovered is not None:
                    return {
                        **recovered,
                        "tool_traces": tuple(tool_traces),
                    }
                return {
                    "decision_rounds": round_no,
                    "failure_reason": exc.reason,
                    "pending_calls": (),
                    "tool_traces": tuple(tool_traces),
                }
            except TimeoutError:
                recovered = recover_policy_after_planner_failure(
                    state,
                    "MODEL_TIMEOUT",
                )
                if recovered is not None:
                    return recovered
                return {
                    "decision_rounds": round_no,
                    "failure_reason": "MODEL_TIMEOUT",
                    "pending_calls": (),
                }
            except Exception:
                recovered = recover_policy_after_planner_failure(
                    state,
                    "MODEL_UNAVAILABLE",
                )
                if recovered is not None:
                    return recovered
                return {
                    "decision_rounds": round_no,
                    "failure_reason": "MODEL_UNAVAILABLE",
                    "pending_calls": (),
                }
            return {
                "decision_rounds": (
                    MAX_TOOL_ROUNDS
                    if had_only_satisfied_policy_call
                    else round_no
                ),
                "pending_calls": calls,
                "tool_traces": tuple(tool_traces),
            }

        async def execute_tools_node(
            state: _GraphState,
        ) -> _GraphState:
            if state.get("failure_reason"):
                return {}
            calls = tuple(state.get("pending_calls", ()))
            fact_bundle = state.get("fact_bundle")
            candidate_bundle_used = bool(
                state.get("candidate_bundle_used", False)
            )
            policy_search_attempted = bool(
                state.get("policy_search_attempted", False)
            )
            policy_evidence_found = bool(
                state.get("policy_evidence_found", False)
            )
            policy_retrieval_degraded = bool(
                state.get(
                    "policy_retrieval_degraded",
                    False,
                )
            )
            policy_failure_reason = str(
                state.get("policy_failure_reason") or ""
            )
            policy_limitations = list(
                state.get("policy_limitations", ())
            )
            previous = list(state.get("previous_tool_calls", ()))
            seen = list(state.get("seen_tool_calls", ()))
            traces = list(state.get("tool_traces", ()))
            candidate_ref = _trace_candidate_ref(
                candidate_resolution
            )
            for call in calls:
                started = perf_counter()
                trace_status = "OK"
                trace_error = ""
                trace_arguments, trace_query_origin = (
                    trace_call_arguments(call)
                )
                decision_round = int(
                    state.get("decision_rounds") or 0
                )
                try:
                    if call.name == OVERVIEW_TOOL_NAME:
                        result = overview_tool.execute(call)
                    elif call.name == CANDIDATE_TOOL_NAME:
                        result = candidate_tool.execute(call)
                        candidate_bundle_used = True
                    elif call.name == POLICY_SEARCH_TOOL_NAME:
                        outcome = await policy_tool.search(call)
                        policy_search_attempted = True
                        result = outcome.bundle
                        if outcome.status == "FOUND":
                            policy_evidence_found = True
                            policy_failure_reason = ""
                            policy_retrieval_degraded = bool(
                                outcome.degraded_reason
                                or outcome.truncated
                            )
                        else:
                            policy_failure_reason = (
                                outcome.failure_reason
                                or policy_failure_reason
                            )
                            policy_retrieval_degraded = bool(
                                outcome.degraded_reason
                                or outcome.truncated
                            )
                        if (
                            outcome.limitation
                            and outcome.limitation
                            not in policy_limitations
                        ):
                            policy_limitations.append(
                                outcome.limitation
                            )
                        trace_status, trace_error = (
                            _policy_trace_status(outcome)
                        )
                    elif call.name == EVIDENCE_DETAIL_TOOL_NAME:
                        result = evidence_tool.execute(call)
                    else:
                        raise ReportExplainRejected(
                            "TOOL_NOT_ALLOWED"
                        )
                except ReportExplainRejected as exc:
                    traces.append(
                        ReportToolTrace(
                            tool_name=_trace_tool_name(call.name),
                            candidate_ref=candidate_ref,
                            status="REJECTED",
                            duration_ms=_elapsed_ms(started),
                            evidence_ids=(),
                            error_code=exc.reason,
                            arguments=dict(call.arguments),
                            decision_round=decision_round,
                            actor="RUNTIME",
                            query_origin=(
                                "MODEL_REWRITE"
                                if call.name
                                == POLICY_SEARCH_TOOL_NAME
                                else ""
                            ),
                        )
                    )
                    return {
                        "failure_reason": exc.reason,
                        "pending_calls": (),
                        "tool_traces": tuple(traces),
                    }
                except Exception:
                    traces.append(
                        ReportToolTrace(
                            tool_name=_trace_tool_name(call.name),
                            candidate_ref=candidate_ref,
                            status="ERROR",
                            duration_ms=_elapsed_ms(started),
                            evidence_ids=(),
                            error_code="TOOL_EXECUTION_FAILED",
                            arguments=trace_arguments,
                            decision_round=decision_round,
                            query_origin=trace_query_origin,
                        )
                    )
                    return {
                        "failure_reason": "TOOL_EXECUTION_FAILED",
                        "pending_calls": (),
                        "tool_traces": tuple(traces),
                    }
                traces.append(
                    ReportToolTrace(
                        tool_name=_trace_tool_name(call.name),
                        candidate_ref=candidate_ref,
                        status=trace_status,
                        duration_ms=_elapsed_ms(started),
                        evidence_ids=_trace_evidence_ids(result),
                        error_code=trace_error,
                        arguments=trace_arguments,
                        decision_round=decision_round,
                        query_origin=trace_query_origin,
                    )
                )
                fact_bundle = (
                    result
                    if fact_bundle is None
                    else fact_bundle.merged_with(result)
                )
                previous.append(
                    {
                        "name": call.name,
                        "arguments": dict(call.arguments),
                    }
                )
                seen.append(_canonical_tool_call(call))
            return {
                "fact_bundle": fact_bundle,
                "candidate_bundle_used": candidate_bundle_used,
                "policy_search_attempted": policy_search_attempted,
                "policy_evidence_found": policy_evidence_found,
                "policy_retrieval_degraded": (
                    policy_retrieval_degraded
                ),
                "policy_failure_reason": policy_failure_reason,
                "policy_limitations": tuple(policy_limitations),
                "tool_calls_used": int(
                    state.get("tool_calls_used", 0)
                ) + len(calls),
                "seen_tool_calls": tuple(seen),
                "previous_tool_calls": tuple(previous),
                "pending_calls": (),
                "tool_traces": tuple(traces),
            }

        async def compose_answer_body(
            state: _GraphState,
        ) -> _GraphState:
            policy_attempted = bool(
                state.get("policy_search_attempted", False)
            )
            policy_found = bool(
                state.get("policy_evidence_found", False)
            )
            policy_subanswer = (
                _prepare_report_policy_subanswer(
                    result_version=result_version,
                    parent_result_version=(
                        parent_result_version
                    ),
                    question=question,
                    candidate_resolution=candidate_resolution,
                    policy_bundle=state.get("fact_bundle"),
                    retrieval_status="FOUND",
                    retrieval_degraded=bool(
                        state.get(
                            "policy_retrieval_degraded",
                            False,
                        )
                    ),
                    effective_mode=effective_mode,
                    validated_resolution=validated_resolution,
                    extra_limitations=tuple(
                        state.get("policy_limitations", ())
                    ),
                )
                if policy_found
                else None
            )
            deterministic_policy_payload = (
                policy_subanswer.deterministic_payload
                if policy_subanswer is not None
                else None
            )
            policy_major_catalog: (
                MajorCatalogSnapshot | None
            ) = None
            policy_catalog_failure = ""
            if (
                policy_attempted
                and policy_found
                and deterministic_policy_payload is None
                and self._major_catalog is not None
            ):
                try:
                    policy_year = int(
                        scope.get("application_year") or 0
                    )
                    policy_major_catalog = (
                        await self._major_catalog.snapshot(
                            policy_year
                        )
                    )
                except (
                    MajorCatalogUnavailable,
                    TypeError,
                    ValueError,
                ):
                    policy_catalog_failure = (
                        "MAJOR_CATALOG_UNAVAILABLE"
                    )

            def failed_payload(reason: str) -> dict[str, Any]:
                if state.get("policy_evidence_found"):
                    if deterministic_policy_payload is not None:
                        return _merge_report_and_policy_payloads(
                            _report_failure_payload(
                                result_version=result_version,
                                parent_result_version=(
                                    parent_result_version
                                ),
                                question=question,
                                parent_payload=parent_payload,
                                candidate_resolution=(
                                    candidate_resolution
                                ),
                                eligibility_artifact=(
                                    eligibility_artifact
                                ),
                                contract=contract,
                                reason=reason,
                            ),
                            deterministic_policy_payload,
                        )
                    deterministic = _deterministic_policy_answer_payload(
                        result_version=result_version,
                        parent_result_version=parent_result_version,
                        fact_bundle=state.get("fact_bundle"),
                        resolution=candidate_resolution,
                        failure_reason=reason,
                        query_text=(
                            policy_subanswer.policy_focus_text
                            if policy_subanswer is not None
                            else question
                        ),
                        extra_limitations=tuple(
                            state.get("policy_limitations", ())
                        ),
                        degraded=True,
                        policy_scope_kind=(
                            policy_subanswer.policy_scope_kind
                            if policy_subanswer is not None
                            else POLICY_SCOPE_TARGETED_POLICY
                        ),
                        remove_classification_labels=(
                            effective_mode
                            == MIXED_READONLY_EFFECTIVE_MODE
                        ),
                    )
                    if deterministic is not None:
                        deterministic = _with_report_policy_routing(
                            deterministic,
                            answer_mode=(
                                POLICY_ANSWER_MODE_DETERMINISTIC_FALLBACK
                            ),
                            policy_scope_kind=(
                                policy_subanswer.policy_scope_kind
                                if policy_subanswer is not None
                                else POLICY_SCOPE_TARGETED_POLICY
                            ),
                            reason_code=reason,
                            mark_all_policy_blocks=True,
                        )
                        if (
                            effective_mode
                            == MIXED_READONLY_EFFECTIVE_MODE
                        ):
                            return _merge_report_and_policy_payloads(
                                _report_failure_payload(
                                    result_version=result_version,
                                    parent_result_version=(
                                        parent_result_version
                                    ),
                                    question=question,
                                    parent_payload=parent_payload,
                                    candidate_resolution=(
                                        candidate_resolution
                                    ),
                                    eligibility_artifact=(
                                        eligibility_artifact
                                    ),
                                    contract=contract,
                                    reason=reason,
                                ),
                                deterministic,
                            )
                        return deterministic
                if tier_skeleton is not None:
                    if reason in {
                        "MODEL_BUDGET_EXHAUSTED",
                        "TOOL_ROUND_LIMIT_EXCEEDED",
                        "TOOL_CALL_LIMIT_EXCEEDED",
                        "READONLY_TOOL_LIMIT_EXCEEDED",
                    }:
                        return {
                            **tier_skeleton.payload,
                            "degraded": True,
                            "degradation_reason": reason,
                        }
                    return tier_skeleton.payload
                if (
                    policy_question_required
                    or state.get("policy_search_attempted")
                ):
                    insufficient = _policy_insufficient_evidence_payload(
                        result_version=result_version,
                        parent_result_version=parent_result_version,
                        candidate_ref=(
                            candidate_resolution.candidate_ref
                            if candidate_resolution.status == "RESOLVED"
                            else ""
                        ),
                        failure_reason=reason,
                        limitations=tuple(
                            state.get("policy_limitations", ())
                        ),
                    )
                    return _with_report_policy_routing(
                        insufficient,
                        answer_mode=(
                            POLICY_ANSWER_MODE_DETERMINISTIC
                        ),
                        policy_scope_kind=(
                            policy_subanswer.policy_scope_kind
                            if policy_subanswer is not None
                            else POLICY_SCOPE_TARGETED_POLICY
                        ),
                        reason_code=(
                            reason or "POLICY_EVIDENCE_REQUIRED"
                        ),
                    )
                return fallback(reason)

            if policy_catalog_failure:
                return {
                    "result_payload": failed_payload(
                        policy_catalog_failure
                    )
                }
            failure_reason = str(
                state.get("failure_reason") or ""
            ).strip()
            if failure_reason:
                return {
                    "result_payload": failed_payload(failure_reason)
                }
            planner_failure = str(
                state.get("planner_failure_reason") or ""
            ).strip()
            if (
                planner_failure
                and state.get("policy_evidence_found")
            ):
                return {
                    "result_payload": failed_payload(planner_failure)
                }
            if policy_question_required and not policy_attempted:
                return {
                    "result_payload": failed_payload(
                        "POLICY_SEARCH_REQUIRED"
                    )
                }
            if policy_attempted and not policy_found:
                failure = str(
                    state.get("policy_failure_reason") or ""
                ).strip()
                return {
                    "result_payload": failed_payload(failure)
                }
            if (
                candidate_resolution.status == "RESOLVED"
                and not state.get("candidate_bundle_used")
            ):
                return {
                    "result_payload": failed_payload(
                        "CANDIDATE_BUNDLE_REQUIRED"
                    )
                }
            fact_bundle = state.get("fact_bundle")
            if (
                deterministic_policy_payload is not None
                and effective_mode
                == MIXED_READONLY_EFFECTIVE_MODE
            ):
                report_question = (
                    policy_subanswer.report_focus_text
                    if (
                        policy_subanswer is not None
                        and policy_subanswer.report_focus_text
                    )
                    else question
                )
                report_payload = (
                    _deterministic_mixed_report_payload(
                        result_version=result_version,
                        parent_result_version=(
                            parent_result_version
                        ),
                        question=report_question,
                        parent_payload=parent_payload,
                        candidate_ref=(
                            candidate_resolution.candidate_ref
                            if candidate_resolution.status
                            == "RESOLVED"
                            else ""
                        ),
                        eligibility_artifact=(
                            eligibility_artifact
                        ),
                        contract=contract,
                    )
                )
                return {
                    "result_payload": (
                        _merge_report_and_policy_payloads(
                            report_payload,
                            deterministic_policy_payload,
                        )
                    )
                }
            if tier_skeleton is not None:
                fact_bundle = ReportFactBundle(
                    facts=tier_skeleton.facts,
                    citations=tier_skeleton.citations,
                    forbidden_names=(
                        fact_bundle.forbidden_names
                        if fact_bundle is not None
                        else ()
                    ),
                )
            if (
                tier_skeleton is not None
                and not tier_skeleton.basis_recorded
            ):
                return {"result_payload": tier_skeleton.payload}
            try:
                if (
                    effective_mode
                    == MIXED_READONLY_EFFECTIVE_MODE
                    and policy_subanswer is not None
                    and deterministic_policy_payload is None
                ):
                    policy_only_bundle = (
                        _policy_model_fact_bundle(
                            _policy_evidence_only_fact_bundle(
                                fact_bundle
                            ),
                            query_text=(
                                policy_subanswer
                                .policy_focus_text
                            ),
                            policy_scope_kind=(
                                policy_subanswer
                                .policy_scope_kind
                            ),
                        )
                    )
                    if (
                        policy_only_bundle is None
                        or not policy_only_bundle.facts
                    ):
                        raise ReportExplainRejected(
                            "POLICY_EVIDENCE_REQUIRED"
                        )
                    report_question = (
                        policy_subanswer.report_focus_text
                        or question
                    )
                    report_payload = (
                        _deterministic_mixed_report_payload(
                            result_version=result_version,
                            parent_result_version=(
                                parent_result_version
                            ),
                            question=report_question,
                            parent_payload=parent_payload,
                            candidate_ref=(
                                candidate_resolution.candidate_ref
                                if candidate_resolution.status
                                == "RESOLVED"
                                else ""
                            ),
                            eligibility_artifact=(
                                eligibility_artifact
                            ),
                            contract=contract,
                        )
                    )
                    if model is None:
                        raise ReportExplainRejected(
                            "MODEL_UNAVAILABLE"
                        )
                    policy_context = PolicyAnswerRenderContext(
                        result_version=result_version,
                        parent_result_version=(
                            parent_result_version
                        ),
                        question_text=(
                            policy_subanswer.policy_focus_text
                        ),
                        policy_scope_kind=(
                            policy_subanswer.policy_scope_kind
                        ),
                        allow_fact_only_policy_answer=True,
                        extra_limitations=tuple(
                            state.get(
                                "policy_limitations",
                                (),
                            )
                        ),
                        major_catalog=policy_major_catalog,
                        remove_classification_labels=(
                            effective_mode
                            == MIXED_READONLY_EFFECTIVE_MODE
                        ),
                    )
                    answer_result = await self._policy_answer_presenter.answer(
                        model=model,
                        request=ReportAnswerRequest(
                            **{
                                **base_identity,
                                "question": (
                                    policy_subanswer
                                    .policy_focus_text
                                ),
                            },
                            facts_json=(
                                policy_only_bundle.facts_json()
                            ),
                            answer_skeleton_json="[]",
                        ),
                        fact_bundle=policy_only_bundle,
                        context=policy_context,
                    )
                    if answer_result.failure_reason:
                        raise ReportExplainRejected(
                            answer_result.failure_reason
                        )
                    if answer_result.payload is None:
                        raise AssertionError(
                            "valid policy answer missing payload"
                        )
                    policy_payload = (
                        _with_report_policy_routing(
                            answer_result.payload,
                            answer_mode=(
                                POLICY_ANSWER_MODE_LLM_ASSISTED
                            ),
                            policy_scope_kind=(
                                policy_subanswer.policy_scope_kind
                            ),
                            reason_code=(
                                policy_subanswer.mode_decision
                                .reason_code
                            ),
                            mark_all_policy_blocks=True,
                        )
                    )
                    return {
                        "result_payload": (
                            _merge_report_and_policy_payloads(
                                report_payload,
                                policy_payload,
                            )
                        )
                    }
                deterministic_policy_mode = bool(
                    deterministic_policy_payload is not None
                )
                if deterministic_policy_mode:
                    answer_fact_bundle = _report_only_fact_bundle(
                        fact_bundle
                    )
                else:
                    policy_model_query = (
                        policy_subanswer.policy_focus_text
                        if policy_subanswer is not None
                        else question
                    )
                    answer_fact_bundle = (
                        _policy_model_fact_bundle(
                            _policy_answer_fact_bundle(
                                fact_bundle
                            ),
                            query_text=policy_model_query,
                            policy_scope_kind=(
                                policy_subanswer.policy_scope_kind
                                if policy_subanswer is not None
                                else POLICY_SCOPE_TARGETED_POLICY
                            ),
                        )
                        if policy_attempted
                        and fact_bundle is not None
                        else fact_bundle
                    )
                model_question = (
                    policy_subanswer.report_focus_text
                    if (
                        deterministic_policy_mode
                        and policy_subanswer is not None
                        and policy_subanswer.report_focus_text
                    )
                    else question
                )
                answer_request = ReportAnswerRequest(
                    **{
                        **base_identity,
                        "question": model_question,
                    },
                    facts_json=(
                        answer_fact_bundle.facts_json()
                        if answer_fact_bundle is not None
                        else "[]"
                    ),
                    answer_skeleton_json=(
                        _tier_skeleton_json(tier_skeleton)
                        if tier_skeleton is not None
                        else "[]"
                    ),
                )
                allowed_fact_ids = (
                    tuple(tier_skeleton.required_fact_ids)
                    if tier_skeleton is not None
                    else None
                )
                prepare_draft = lambda draft: (
                    _without_candidate_eligibility_policy_blocks(
                        draft,
                        fact_bundle,
                    )
                    if policy_attempted
                    else draft
                )
                requires_policy_answer = (
                    policy_attempted
                    and not deterministic_policy_mode
                )
                if requires_policy_answer:
                    if model is None:
                        raise ReportExplainRejected(
                            "MODEL_UNAVAILABLE"
                        )
                    policy_context = PolicyAnswerRenderContext(
                        result_version=result_version,
                        parent_result_version=(
                            parent_result_version
                        ),
                        question_text=question,
                        policy_scope_kind=(
                            policy_subanswer.policy_scope_kind
                            if policy_subanswer is not None
                            else POLICY_SCOPE_TARGETED_POLICY
                        ),
                        required_fact_prefix=(
                            _candidate_fact_prefix(
                                candidate_resolution
                                .candidate_ref
                            )
                            if candidate_resolution.status
                            == "RESOLVED"
                            else None
                        ),
                        allow_fact_only_policy_answer=(
                            effective_mode
                            != MIXED_READONLY_EFFECTIVE_MODE
                        ),
                        extra_limitations=tuple(
                            state.get(
                                "policy_limitations",
                                (),
                            )
                        ),
                        major_catalog=policy_major_catalog,
                        tier_skeleton=tier_skeleton,
                        remove_classification_labels=(
                            effective_mode
                            == MIXED_READONLY_EFFECTIVE_MODE
                        ),
                    )
                    answer_result = await self._policy_answer_presenter.answer(
                        model=model,
                        request=answer_request,
                        fact_bundle=answer_fact_bundle,
                        context=policy_context,
                        allowed_fact_ids=allowed_fact_ids,
                        prepare_draft=prepare_draft,
                    )
                else:
                    answer_result = await _answer_and_render_model_answer(
                        model=model,
                        request=answer_request,
                        fact_bundle=answer_fact_bundle,
                        allowed_fact_ids=allowed_fact_ids,
                        prepare_draft=prepare_draft,
                        render_answer=lambda prepared: (
                            _render_model_answer(
                                draft=prepared,
                                fact_bundle=(
                                    answer_fact_bundle
                                ),
                                result_version=(
                                    result_version
                                ),
                                parent_result_version=(
                                    parent_result_version
                                ),
                                question_text=question,
                                required_fact_prefix=(
                                    _candidate_fact_prefix(
                                        candidate_resolution
                                        .candidate_ref
                                    )
                                    if candidate_resolution
                                    .status == "RESOLVED"
                                    else None
                                ),
                                require_policy_evidence=False,
                                allow_fact_only_policy_answer=(
                                    False
                                ),
                                allow_fact_only_report_answer=(
                                    not policy_attempted
                                    and _is_pure_direct_major_list_question(
                                        question
                                    )
                                ),
                                extra_limitations=tuple(
                                    state.get(
                                        "policy_limitations",
                                        (),
                                    )
                                ),
                                major_catalog=(
                                    policy_major_catalog
                                ),
                                tier_skeleton=(
                                    tier_skeleton
                                ),
                                remove_classification_labels=(
                                    effective_mode
                                    == MIXED_READONLY_EFFECTIVE_MODE
                                ),
                            )
                        )
                    )
                policy_draft = answer_result.draft
                if answer_result.failure_reason:
                    recovered_fact_id = (
                        _recoverable_policy_fact_id(
                            draft=policy_draft,
                            fact_bundle=answer_fact_bundle,
                            failure_reason=(
                                answer_result.failure_reason
                            ),
                        )
                        if policy_attempted
                        else ""
                    )
                    policy_evidence_found = bool(
                        state.get("policy_evidence_found")
                    )
                    can_recover_policy_answer = (
                        policy_attempted
                        and policy_evidence_found
                        and (
                            bool(recovered_fact_id)
                            or answer_result.failure_reason
                            in _POLICY_STATUS_RECOVERY_REASONS
                        )
                    )
                    recovered = (
                        _deterministic_policy_answer_payload(
                            result_version=result_version,
                            parent_result_version=(
                                parent_result_version
                            ),
                            fact_bundle=answer_fact_bundle,
                            resolution=candidate_resolution,
                            failure_reason=(
                                answer_result.failure_reason
                            ),
                            query_text=(
                                policy_subanswer.policy_focus_text
                                if policy_subanswer is not None
                                else question
                            ),
                            extra_limitations=tuple(
                                state.get(
                                    "policy_limitations",
                                    (),
                                )
                            ),
                            selected_fact_id=recovered_fact_id,
                            degraded=True,
                            policy_scope_kind=(
                                policy_subanswer.policy_scope_kind
                                if policy_subanswer is not None
                                else POLICY_SCOPE_TARGETED_POLICY
                            ),
                        )
                        if can_recover_policy_answer
                        else None
                    )
                    if recovered is None:
                        raise ReportExplainRejected(
                            answer_result.failure_reason
                        )
                    recovered = _with_report_policy_routing(
                        recovered,
                        answer_mode=(
                            POLICY_ANSWER_MODE_DETERMINISTIC_FALLBACK
                        ),
                        policy_scope_kind=(
                            policy_subanswer.policy_scope_kind
                            if policy_subanswer is not None
                            else POLICY_SCOPE_TARGETED_POLICY
                        ),
                        reason_code=(
                            answer_result.failure_reason
                        ),
                        mark_all_policy_blocks=True,
                    )
                    if (
                        effective_mode
                        == MIXED_READONLY_EFFECTIVE_MODE
                    ):
                        payload = _merge_report_and_policy_payloads(
                            _report_failure_payload(
                                result_version=result_version,
                                parent_result_version=(
                                    parent_result_version
                                ),
                                question=question,
                                parent_payload=parent_payload,
                                candidate_resolution=(
                                    candidate_resolution
                                ),
                                eligibility_artifact=(
                                    eligibility_artifact
                                ),
                                contract=contract,
                                reason=(
                                    answer_result.failure_reason
                                ),
                            ),
                            recovered,
                        )
                    else:
                        payload = recovered
                else:
                    if answer_result.payload is None:
                        raise AssertionError(
                            "valid model answer missing payload"
                        )
                    payload = answer_result.payload
                    if deterministic_policy_payload is not None:
                        payload = _merge_report_and_policy_payloads(
                            payload,
                            deterministic_policy_payload,
                        )
                    elif policy_subanswer is not None:
                        payload = _with_report_policy_routing(
                            payload,
                            answer_mode=(
                                POLICY_ANSWER_MODE_LLM_ASSISTED
                            ),
                            policy_scope_kind=(
                                policy_subanswer.policy_scope_kind
                            ),
                            reason_code=(
                                policy_subanswer
                                .mode_decision.reason_code
                            ),
                        )
                    if (
                        effective_mode
                        == MIXED_READONLY_EFFECTIVE_MODE
                    ):
                        payload = _append_direct_major_list_report_fact(
                            payload,
                            question=question,
                            parent_payload=parent_payload,
                            candidate_ref=(
                                candidate_resolution.candidate_ref
                                if candidate_resolution.status
                                == "RESOLVED"
                                else ""
                            ),
                        )
            except ReportExplainUnavailable as exc:
                payload = failed_payload(exc.reason)
            except ReportExplainRejected as exc:
                payload = failed_payload(exc.reason)
            except TimeoutError:
                payload = failed_payload("MODEL_TIMEOUT")
            except Exception:
                payload = failed_payload("MODEL_UNAVAILABLE")
            return {"result_payload": payload}

        async def compose_answer_node(
            state: _GraphState,
        ) -> _GraphState:
            traces = list(state.get("tool_traces", ()))
            tool_calls_used = int(
                state.get("tool_calls_used", 0)
            )
            fact_bundle = state.get("fact_bundle")
            if (
                not state.get("failure_reason")
                and (
                    candidate_resolution.status == "RESOLVED"
                    or tier_skeleton is not None
                )
            ):
                used_tools = {
                    trace.tool_name for trace in traces
                }
                overview_name = _trace_tool_name(
                    OVERVIEW_TOOL_NAME
                )
                if (
                    overview_name not in used_tools
                    and tool_calls_used < MAX_TOOL_CALLS
                ):
                    call = ReportToolCall(
                        name=OVERVIEW_TOOL_NAME,
                        arguments={"focus": "GENERAL"},
                    )
                    started = perf_counter()
                    result = overview_tool.execute(call)
                    traces.append(
                        ReportToolTrace(
                            tool_name=overview_name,
                            candidate_ref=_trace_candidate_ref(
                                candidate_resolution
                            ),
                            status="OK",
                            duration_ms=_elapsed_ms(started),
                            evidence_ids=_trace_evidence_ids(result),
                            arguments=dict(call.arguments),
                            decision_round=int(
                                state.get("decision_rounds") or 0
                            ),
                        )
                    )
                    fact_bundle = (
                        result
                        if fact_bundle is None
                        else fact_bundle.merged_with(result)
                    )
                    tool_calls_used += 1
                    used_tools.add(overview_name)
                candidate_name = _trace_tool_name(
                    CANDIDATE_TOOL_NAME
                )
                if (
                    candidate_resolution.status == "RESOLVED"
                    and candidate_name not in used_tools
                    and tool_calls_used < MAX_TOOL_CALLS
                ):
                    call = ReportToolCall(
                        name=CANDIDATE_TOOL_NAME,
                        arguments={
                            "candidate_ref": (
                                candidate_resolution.candidate_ref
                            ),
                        },
                    )
                    started = perf_counter()
                    result = candidate_tool.execute(call)
                    traces.append(
                        ReportToolTrace(
                            tool_name=candidate_name,
                            candidate_ref=(
                                candidate_resolution.candidate_ref
                            ),
                            status="OK",
                            duration_ms=_elapsed_ms(started),
                            evidence_ids=_trace_evidence_ids(result),
                            arguments=dict(call.arguments),
                            decision_round=int(
                                state.get("decision_rounds") or 0
                            ),
                        )
                    )
                    fact_bundle = (
                        result
                        if fact_bundle is None
                        else fact_bundle.merged_with(result)
                    )
                    tool_calls_used += 1
            effective_state = {
                **state,
                "fact_bundle": fact_bundle,
                "tool_calls_used": tool_calls_used,
                "tool_traces": tuple(traces),
            }
            composed = await compose_answer_body(
                effective_state
            )
            return {
                **composed,
                "fact_bundle": fact_bundle,
                "tool_calls_used": tool_calls_used,
                "tool_traces": tuple(traces),
            }

        def route_after_plan(state: _GraphState) -> str:
            if state.get("failure_reason"):
                return "answer"
            if state.get("pending_calls"):
                return "tools"
            return "answer"

        def route_after_tools(state: _GraphState) -> str:
            if state.get("failure_reason"):
                return "answer"
            if (
                tier_skeleton is not None
                and state.get("candidate_bundle_used")
            ):
                return "answer"
            if int(state.get("decision_rounds", 0)) < MAX_TOOL_ROUNDS:
                return "plan"
            return "answer"

        graph = StateGraph(_GraphState)
        graph.add_node("plan", plan_node)
        graph.add_node("execute_tools", execute_tools_node)
        graph.add_node("compose_answer", compose_answer_node)
        graph.set_entry_point("plan")
        graph.add_conditional_edges(
            "plan",
            route_after_plan,
            {
                "tools": "execute_tools",
                "answer": "compose_answer",
            },
        )
        graph.add_conditional_edges(
            "execute_tools",
            route_after_tools,
            {
                "plan": "plan",
                "answer": "compose_answer",
            },
        )
        graph.add_edge("compose_answer", END)
        compiled = graph.compile()
        final_state = await compiled.ainvoke(
            {
                "decision_rounds": 0,
                "tool_calls_used": 0,
                "seen_tool_calls": initial_seen_tool_calls,
                "pending_calls": (),
                "previous_tool_calls": (
                    initial_previous_tool_calls
                ),
                "fact_bundle": initial_fact_bundle,
                "candidate_bundle_used": False,
                "policy_search_attempted": (
                    initial_policy_search_attempted
                ),
                "policy_presearch_completed": (
                    initial_policy_presearch_completed
                ),
                "policy_evidence_found": (
                    initial_policy_evidence_found
                ),
                "policy_retrieval_degraded": (
                    initial_policy_retrieval_degraded
                ),
                "policy_failure_reason": "",
                "policy_limitations": (
                    initial_policy_limitations
                ),
                "tool_traces": initial_tool_traces,
                "planner_failure_reason": "",
                "failure_reason": "",
            },
            {"recursion_limit": 10},
        )
        payload = final_state.get("result_payload")
        if not isinstance(payload, dict):
            payload = fallback("REPORT_EXPLAIN_GRAPH_INVALID")
        return ReportExplanationOutcome(
            payload=payload,
            decision_rounds=int(
                final_state.get("decision_rounds", 0)
            ),
            tool_calls_used=int(
                final_state.get("tool_calls_used", 0)
            ),
            tool_trace=tuple(
                final_state.get("tool_traces", ())
            ),
        )


def _build_report_overview(
    payload: Mapping[str, Any],
    scope: Mapping[str, str],
) -> ReportFactBundle:
    report = _mapping(payload.get("report"))
    sections = _mapping_sequence(report.get("sections"))
    sections_by_key = {
        str(section.get("section_key") or ""): section
        for section in sections
    }
    candidates = [
        section
        for section in sections
        if str(section.get("section_key") or "").startswith(
            "candidate:"
        )
    ]
    citations: dict[str, ReportExplanationCitationView] = {}

    def section_evidence(
        section: Mapping[str, Any] | None,
    ) -> tuple[str, ...]:
        if section is None:
            return ()
        evidence_ids: list[str] = []
        for raw in _mapping_sequence(section.get("citations")):
            citation = citation_view_from_payload(raw)
            if citation is None:
                continue
            citations.setdefault(citation.evidence_id, citation)
            if citation.evidence_id not in evidence_ids:
                evidence_ids.append(citation.evidence_id)
        return tuple(evidence_ids)

    plan_section = sections_by_key.get("plan")
    risk_section = sections_by_key.get("risk")
    gaps_section = sections_by_key.get("data_gaps")
    plan_evidence = section_evidence(plan_section)
    risk_evidence = section_evidence(risk_section)
    gaps_evidence = section_evidence(gaps_section)

    candidate_evidence: list[str] = []
    candidate_refs: list[str] = []
    candidate_labels: list[str] = []
    candidate_names: list[str] = []
    tiers = {"冲": 0, "稳": 0, "保": 0}
    for index, section in enumerate(candidates, start=1):
        section_key = str(section.get("section_key") or "").strip()
        if section_key:
            candidate_refs.append(section_key)
        for evidence_id in section_evidence(section):
            if (
                evidence_id not in candidate_evidence
                and len(candidate_evidence) < 10
            ):
                candidate_evidence.append(evidence_id)
        name = _candidate_university_name(section)
        if name and name not in candidate_names:
            candidate_names.append(name)
        tier = _candidate_tier(section)
        if tier:
            tiers[tier] += 1
        group = str(section.get("major_group") or "").strip()
        rank_value = section.get("final_rank")
        rank = (
            rank_value
            if isinstance(rank_value, int)
            and not isinstance(rank_value, bool)
            and rank_value > 0
            else index
        )
        label = str(rank)
        if name:
            label += f". {name}"
        if group:
            label += f" {group}专业组"
        if tier:
            label += f"（{tier}档）"
        candidate_labels.append(label)

    scope_parts = [
        str(scope.get(key) or "").strip()
        for key in (
            "province",
            "application_year",
            "category",
            "batch",
        )
    ]
    scope_parts = [part for part in scope_parts if part]
    scope_text = (
        "报考范围：" + " ".join(scope_parts)
        if scope_parts
        else "当前正式报告范围"
    )
    plan_text = (
        str(plan_section.get("body") or "").strip()
        if plan_section is not None
        else ""
    ) or "当前报告未提供方案概况。"
    candidate_count = len(candidates)
    tier_summary = (
        f"冲档 {tiers['冲']} 个、稳档 {tiers['稳']} 个、"
        f"保档 {tiers['保']} 个"
    )
    shown_labels = candidate_labels[:12]
    extra_candidates = max(0, len(candidate_labels) - len(shown_labels))
    candidate_index_text = (
        "；".join(shown_labels)
        if shown_labels
        else "当前报告未列出候选索引。"
    )
    if extra_candidates:
        candidate_index_text += (
            f"；另有 {extra_candidates} 个候选未展开。"
        )
    candidate_names_text = (
        "、".join(candidate_names)
        if candidate_names
        else "当前报告未列出候选院校名称。"
    )
    unverified = [
        fact
        for fact in _string_tuple(report.get("unverified_facts"))
        if fact != "无。"
    ]
    data_gaps_text = (
        "；".join(unverified)
        if unverified
        else "当前报告未标记待核验数据。"
    )

    facts: list[ReportOverviewFact] = []

    def add_fact(
        fact_id: str,
        text: str,
        *,
        evidence_ids: Sequence[str] = (),
        refs: Sequence[str] = (),
    ) -> None:
        if text:
            facts.append(
                ReportOverviewFact(
                    fact_id=fact_id,
                    text=text,
                    evidence_ids=tuple(evidence_ids),
                    candidate_refs=tuple(refs),
                )
            )

    add_fact(
        "report.scope",
        scope_text,
    )
    add_fact(
        "report.plan_summary",
        plan_text,
        evidence_ids=plan_evidence[:3],
    )
    add_fact(
        "report.total_groups",
        f"{candidate_count} 个院校专业组",
        evidence_ids=candidate_evidence[:3],
        refs=candidate_refs,
    )
    add_fact(
        "report.tier_summary",
        tier_summary,
        evidence_ids=candidate_evidence[:3],
        refs=candidate_refs,
    )
    add_fact(
        "report.rush_count",
        f"冲档 {tiers['冲']} 个",
        evidence_ids=candidate_evidence[:3],
        refs=candidate_refs,
    )
    add_fact(
        "report.stable_count",
        f"稳档 {tiers['稳']} 个",
        evidence_ids=candidate_evidence[:3],
        refs=candidate_refs,
    )
    add_fact(
        "report.safe_count",
        f"保档 {tiers['保']} 个",
        evidence_ids=candidate_evidence[:3],
        refs=candidate_refs,
    )
    add_fact(
        "report.candidate_index",
        candidate_index_text,
        evidence_ids=candidate_evidence[:5],
        refs=candidate_refs,
    )
    add_fact(
        "report.candidate_names",
        candidate_names_text,
        evidence_ids=candidate_evidence[:5],
        refs=candidate_refs,
    )
    add_fact(
        "report.data_gaps",
        data_gaps_text,
        evidence_ids=gaps_evidence[:3],
    )
    for key in (
        "risk_notice",
        "no_admission_guarantee",
        "disclaimer",
    ):
        text = str(
            payload.get(key) or report.get(key) or ""
        ).strip()
        add_fact(
            f"report.{key}",
            text,
            evidence_ids=risk_evidence[:3],
        )

    used_evidence_ids = [
        evidence_id
        for fact in facts
        for evidence_id in fact.evidence_ids
    ]
    ordered_citations = tuple(
        citations[evidence_id]
        for evidence_id in _unique(used_evidence_ids)
        if evidence_id in citations
    )
    return ReportFactBundle(
        facts=tuple(facts),
        citations=ordered_citations,
        forbidden_names=tuple(candidate_names),
    )


def _candidate_entries(
    payload: Mapping[str, Any],
) -> list[dict[str, str]]:
    report = _mapping(payload.get("report"))
    entries: list[dict[str, str]] = []
    for section in _mapping_sequence(report.get("sections")):
        section_key = str(section.get("section_key") or "").strip()
        if not section_key.startswith("candidate:"):
            continue
        entries.append(
            {
                "candidate_ref": section_key,
                "university_code": str(
                    section.get("university_code") or ""
                ).strip(),
                "school_id": str(
                    section.get("school_id") or ""
                ).strip(),
                "university_name": _candidate_university_name(section),
                "major_group": _clean_major_group(
                    section.get("major_group")
                ),
                "label": _candidate_label(section),
            }
        )
    return entries


def _candidate_resolution_for_ref(
    payload: Mapping[str, Any],
    candidate_ref: str,
) -> CandidateResolution:
    cleaned = str(candidate_ref or "").strip()
    for entry in _candidate_entries(payload):
        if entry["candidate_ref"] != cleaned:
            continue
        return CandidateResolution(
            status="RESOLVED",
            candidate_ref=entry["candidate_ref"],
            candidate_refs=(entry["candidate_ref"],),
            candidate_labels=(entry["label"],),
            university_code=entry["university_code"],
            school_id=entry["school_id"],
        )
    return CandidateResolution(status="NOT_FOUND")


def _candidate_major_names(
    payload: Mapping[str, Any],
    candidate_ref: str,
) -> tuple[str, ...]:
    report = _mapping(payload.get("report"))
    section = next(
        (
            item
            for item in _mapping_sequence(report.get("sections"))
            if str(item.get("section_key") or "").strip()
            == candidate_ref
        ),
        None,
    )
    if section is None:
        return ()
    names: list[str] = []
    for major in _mapping_sequence(section.get("majors")):
        name = str(major.get("major_name") or "").strip()
        if len(name) >= 2 and name not in names:
            names.append(name)
    return tuple(names)


def _candidate_policy_scope_context(
    payload: Mapping[str, Any],
    candidate_ref: str,
) -> tuple[tuple[str, ...], str, tuple[str, ...]]:
    report = _mapping(payload.get("report"))
    section = next(
        (
            item
            for item in _mapping_sequence(report.get("sections"))
            if str(item.get("section_key") or "").strip()
            == candidate_ref
        ),
        None,
    )
    if section is None:
        return (), "", ()
    academic_units = _string_tuple(
        section.get("academic_unit_names")
    )
    return (
        _candidate_major_names(payload, candidate_ref),
        _clean_major_group(section.get("major_group")),
        academic_units,
    )


def _resolve_candidate_question(
    question: str,
    payload: Mapping[str, Any],
    *,
    previous_candidate_refs: Sequence[str] = (),
) -> CandidateResolution:
    entries = _candidate_entries(payload)
    report_names = {
        entry["university_name"]
        for entry in entries
        if entry["university_name"]
    }
    report_codes = {
        entry["university_code"]
        for entry in entries
        if entry["university_code"]
    }
    name_matches = [
        entry
        for entry in entries
        if entry["university_name"]
        and entry["university_name"] in question
    ]
    code_matches = [
        entry
        for entry in entries
        if entry["university_code"]
        and re.search(
            rf"(?<![0-9A-Za-z]){re.escape(entry['university_code'])}"
            rf"(?![0-9A-Za-z])",
            question,
        )
    ]
    explicit_code_tokens = set(
        re.findall(
            r"(?:院校|学校)?代码[：:\s]*([0-9A-Za-z]{3,12})",
            question,
        )
    )
    unknown_universities = _unknown_university_mentions(
        question,
        report_names,
    )
    unknown_codes = explicit_code_tokens - report_codes
    group_matches = [
        entry
        for entry in entries
        if _mentions_major_group(question, entry["major_group"])
    ]
    school_matches = _unique_entries(name_matches + code_matches)
    explicit_school = bool(
        school_matches
        or unknown_universities
        or explicit_code_tokens
    )
    explicit_group = bool(group_matches)
    if not explicit_school and not explicit_group:
        if not question_refers_to_previous_report_context(question):
            return CandidateResolution(status="NOT_REQUIRED")
        entries_by_ref = {
            entry["candidate_ref"]: entry for entry in entries
        }
        retained = _unique_entries(
            [
                entries_by_ref[reference]
                for reference in _unique(previous_candidate_refs)
                if reference in entries_by_ref
            ]
        )
        if not retained:
            return CandidateResolution(
                status="CONTEXT_UNRESOLVED",
                reason_code=(
                    "PREVIOUS_CANDIDATE_NOT_FOUND"
                    if previous_candidate_refs
                    else "NO_PREVIOUS_CANDIDATE"
                ),
            )
        if len(retained) == 1:
            item = retained[0]
            return CandidateResolution(
                status="RESOLVED",
                candidate_ref=item["candidate_ref"],
                candidate_refs=(item["candidate_ref"],),
                candidate_labels=(item["label"],),
                university_code=item["university_code"],
                school_id=item["school_id"],
            )
        return CandidateResolution(
            status="AMBIGUOUS",
            candidate_refs=tuple(
                entry["candidate_ref"] for entry in retained
            ),
            candidate_labels=tuple(
                entry["label"] for entry in retained
            ),
        )
    if unknown_universities or unknown_codes:
        if school_matches:
            return CandidateResolution(
                status="AMBIGUOUS",
                candidate_refs=tuple(
                    entry["candidate_ref"]
                    for entry in school_matches
                ),
                candidate_labels=tuple(
                    entry["label"] for entry in school_matches
                ),
            )
        return CandidateResolution(status="NOT_FOUND")

    matches = list(entries)
    if explicit_school:
        if not school_matches:
            return CandidateResolution(status="NOT_FOUND")
        school_refs = {
            entry["candidate_ref"] for entry in school_matches
        }
        matches = [
            entry
            for entry in matches
            if entry["candidate_ref"] in school_refs
        ]
    if explicit_group:
        group_refs = {
            entry["candidate_ref"] for entry in group_matches
        }
        matches = [
            entry
            for entry in matches
            if entry["candidate_ref"] in group_refs
        ]
    if not matches:
        return CandidateResolution(status="NOT_FOUND")
    if len(matches) == 1:
        item = matches[0]
        return CandidateResolution(
            status="RESOLVED",
            candidate_ref=item["candidate_ref"],
            candidate_refs=(item["candidate_ref"],),
            candidate_labels=(item["label"],),
            university_code=item["university_code"],
            school_id=item["school_id"],
        )
    school_ids = {
        entry["school_id"]
        for entry in matches
        if entry["school_id"]
    }
    return CandidateResolution(
        status="AMBIGUOUS",
        candidate_refs=tuple(
            entry["candidate_ref"] for entry in matches
        ),
        candidate_labels=tuple(
            entry["label"] for entry in matches
        ),
        school_id=(
            next(iter(school_ids))
            if len(school_ids) == 1
            else ""
        ),
    )


def _candidate_clarification_payload(
    *,
    result_version: UUID,
    parent_result_version: UUID,
    resolution: CandidateResolution,
) -> dict[str, Any]:
    if resolution.status == "CONTEXT_UNRESOLVED":
        summary = (
            "上一轮引用的院校专业组已不属于当前报告，"
            "请重新说明要询问的院校专业组。"
            if resolution.reason_code == "PREVIOUS_CANDIDATE_NOT_FOUND"
            else "上一轮报告解释没有明确引用可继续追问的院校专业组，"
            "请说明具体学校或专业组。"
        )
        blocks = [
            {
                "kind": "SUMMARY",
                "text": summary,
                "fact_refs": [],
                "evidence_ids": [],
            }
        ]
    elif resolution.status == "AMBIGUOUS":
        summary = READONLY_CANDIDATE_AMBIGUOUS_COPY
        blocks = [
            {
                "kind": "SUMMARY",
                "text": summary,
                "fact_refs": [],
                "evidence_ids": [],
            },
            {
                "kind": "REASON",
                "text": "；".join(
                    f"{index}. {label}"
                    for index, label in enumerate(
                        resolution.candidate_labels,
                        start=1,
                    )
                ),
                "fact_refs": [],
                "evidence_ids": [],
            },
        ]
    else:
        summary = (
            "当前正式报告中没有找到你提到的院校或专业组，"
            "请确认学校全称、院校代码或专业组。"
        )
        blocks = [
            {
                "kind": "SUMMARY",
                "text": summary,
                "fact_refs": [],
                "evidence_ids": [],
            }
        ]
    return {
        "result_version": str(result_version),
        "result_kind": "EXPLAIN_RESULT",
        "parent_result_version": str(parent_result_version),
        "answer": "\n".join(block["text"] for block in blocks),
        "status": "CLARIFICATION_REQUIRED",
        "blocks": blocks,
        "candidate_refs": [],
        "fact_refs": [],
        "citations": [],
        "limitations": [],
        "suggested_followups": [],
        "suggested_actions": [],
        "degraded": False,
        "degradation_reason": "",
    }


def _build_candidate_bundle(
    *,
    payload: Mapping[str, Any],
    eligibility_artifact: Mapping[str, Any] | None,
    candidate_ref: str,
    explains_safe_guard_basis: bool = False,
) -> ReportFactBundle | None:
    report = _mapping(payload.get("report"))
    sections = _mapping_sequence(report.get("sections"))
    candidate_sections = [
        section
        for section in sections
        if str(section.get("section_key") or "").startswith(
            "candidate:"
        )
    ]
    section = next(
        (
            item
            for item in candidate_sections
            if str(item.get("section_key") or "").strip()
            == candidate_ref
        ),
        None,
    )
    if section is None:
        return None
    section_key = str(section.get("section_key") or "").strip()
    candidate_index = (
        next(
            index
            for index, item in enumerate(candidate_sections, start=1)
            if item is section
        )
    )
    citations: dict[str, ReportExplanationCitationView] = {}
    candidate_evidence = _collect_section_evidence(
        section,
        citations,
        limit=10,
    )
    risk_section = next(
        (
            item
            for item in sections
            if str(item.get("section_key") or "") == "risk"
        ),
        None,
    )
    risk_evidence = (
        _collect_section_evidence(risk_section, citations, limit=3)
        if risk_section is not None
        else ()
    )
    prefix = _candidate_fact_prefix(section_key)
    candidate_refs = (section_key,)
    facts: list[ReportOverviewFact] = []

    def add_fact(
        suffix: str,
        text: str,
        *,
        evidence_ids: Sequence[str] = (),
        refs: Sequence[str] = (),
    ) -> None:
        if not text:
            return
        facts.append(
            ReportOverviewFact(
                fact_id=f"{prefix}.{suffix}",
                text=text,
                evidence_ids=tuple(evidence_ids),
                candidate_refs=tuple(refs),
            )
        )

    name = _candidate_university_name(section)
    group = _clean_major_group(section.get("major_group"))
    raw_group = str(section.get("major_group") or "").strip()
    identity = _candidate_label(section)
    university_code = str(
        section.get("university_code") or ""
    ).strip()
    if university_code:
        identity += f"（院校代码 {university_code}）"
    add_fact(
        "identity",
        identity,
        refs=candidate_refs,
    )
    add_fact(
        "probability",
        _candidate_probability_text(section),
        evidence_ids=candidate_evidence,
        refs=candidate_refs,
    )
    tier = _candidate_tier(section)
    add_fact(
        "tier",
        f"策略分档：{tier}" if tier else "当前报告未提供策略分档。",
        evidence_ids=candidate_evidence,
        refs=candidate_refs,
    )
    probability_value = _number_or_none(
        section.get("probability")
    )
    probability_basis = _mapping(
        section.get("probability_basis")
    )
    strategy_tier_gate = _mapping(
        section.get("strategy_tier_gate")
    )
    if (
        tier
        and probability_value is not None
        and probability_basis
    ):
        add_fact(
            "tier_rule_boundary",
            _tier_rule_and_boundary_text(
                tier=tier,
                probability=probability_value,
                basis=probability_basis,
                gate=strategy_tier_gate,
                explains_safe_guard_basis=(
                    explains_safe_guard_basis
                ),
            ),
            evidence_ids=candidate_evidence,
            refs=candidate_refs,
        )
        add_fact(
            "probability_basis",
            _tier_probability_basis_text(
                probability=probability_value,
                basis=probability_basis,
            ),
            evidence_ids=candidate_evidence,
            refs=candidate_refs,
        )
        confidence = str(
            section.get("estimation_confidence") or ""
        ).strip() or "未记录"
        risks = _string_tuple(
            section.get("data_quality_risks")
        )
        add_fact(
            "estimation_confidence",
            (
                f"估计可信度：{confidence}；数据质量风险："
                f"{_data_quality_risk_text(risks)}。"
            ),
            evidence_ids=candidate_evidence,
            refs=candidate_refs,
        )
    else:
        add_fact(
            "probability_basis",
            "该报告未记录分档依据。",
            evidence_ids=candidate_evidence,
            refs=candidate_refs,
        )
    rank_value = section.get("final_rank")
    rank = (
        rank_value
        if isinstance(rank_value, int)
        and not isinstance(rank_value, bool)
        and rank_value > 0
        else candidate_index
    )
    add_fact(
        "rank",
        f"当前志愿顺序：第 {rank} 位",
        evidence_ids=candidate_evidence,
        refs=candidate_refs,
    )
    add_fact(
        "plan_count",
        _candidate_plan_count_text(section),
        evidence_ids=candidate_evidence,
        refs=candidate_refs,
    )
    add_fact(
        "history",
        _candidate_history_text(section),
        evidence_ids=candidate_evidence,
        refs=candidate_refs,
    )
    add_fact(
        "majors",
        _candidate_majors_text(section),
        evidence_ids=candidate_evidence,
        refs=candidate_refs,
    )
    add_fact(
        "eligibility",
        _candidate_eligibility_text(
            eligibility_artifact=eligibility_artifact,
            university_code=university_code,
            major_group=raw_group or group,
        ),
        evidence_ids=candidate_evidence,
        refs=candidate_refs,
    )
    add_fact(
        "risk",
        _candidate_risk_text(
            section,
            explains_safe_guard_basis=(
                explains_safe_guard_basis
            ),
        ),
        evidence_ids=candidate_evidence,
        refs=candidate_refs,
    )
    for key in (
        "risk_notice",
        "no_admission_guarantee",
        "disclaimer",
    ):
        text = str(
            payload.get(key) or report.get(key) or ""
        ).strip()
        if text:
            facts.append(
                ReportOverviewFact(
                    fact_id=f"report.{key}",
                    text=text,
                    evidence_ids=risk_evidence,
                )
            )
    used_evidence_ids = [
        evidence_id
        for fact in facts
        for evidence_id in fact.evidence_ids
    ]
    ordered_citations = tuple(
        citations[evidence_id]
        for evidence_id in _unique(used_evidence_ids)
        if evidence_id in citations
    )
    forbidden_names = tuple(
        _unique(
            name
            for item in candidate_sections
            if (name := _candidate_university_name(item))
        )
    )
    return ReportFactBundle(
        facts=tuple(facts),
        citations=ordered_citations,
        forbidden_names=forbidden_names,
    )


def _collect_section_evidence(
    section: Mapping[str, Any],
    citations: dict[str, ReportExplanationCitationView],
    *,
    limit: int,
) -> tuple[str, ...]:
    evidence_ids: list[str] = []
    for raw in _mapping_sequence(section.get("citations")):
        citation = citation_view_from_payload(raw)
        if citation is None:
            continue
        citations.setdefault(citation.evidence_id, citation)
        if (
            citation.evidence_id not in evidence_ids
            and len(evidence_ids) < limit
        ):
            evidence_ids.append(citation.evidence_id)
    return tuple(evidence_ids)


def _tier_answer_focus(
    question: str,
    *,
    tier: str,
    probability: float | None,
    basis: Mapping[str, Any],
    gate: Mapping[str, Any],
) -> str:
    if _TIER_FULL_RULE_QUESTION_PATTERN.search(question):
        return _TIER_FOCUS_RULES
    if _TIER_CONFIDENCE_QUESTION_PATTERN.search(question):
        return _TIER_FOCUS_CONFIDENCE
    if _TIER_INTERNAL_PARAMETER_QUESTION_PATTERN.search(question):
        return _TIER_FOCUS_INTERNAL_DETAIL
    if _TIER_PROBABILITY_QUESTION_PATTERN.search(question):
        return _TIER_FOCUS_PROBABILITY
    safe = _number_or_none(basis.get("safe_threshold"))
    if (
        tier == "稳"
        and probability is not None
        and safe is not None
        and probability >= safe
        and gate.get("safe_tier_eligible") is not True
    ):
        return _TIER_FOCUS_GATE
    return _TIER_FOCUS_BOUNDARY


def _tier_year_lists(
    basis: Mapping[str, Any],
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    valid_years = tuple(
        str(year)
        for year in _mapping_years(basis.get("valid_years"))
    )
    missing_years = tuple(
        str(year)
        for year in _mapping_years(basis.get("missing_years"))
    )
    return valid_years, missing_years


def _tier_year_count_label(count: int) -> str:
    return {1: "一", 2: "两", 3: "三"}.get(count, str(count))


def _tier_year_availability_text(
    valid_years: Sequence[str],
) -> str:
    if not valid_years:
        return "目前没有可用历史年份"
    if len(valid_years) == 1:
        return f"目前只有{valid_years[0]}一年可用历史"
    return (
        f"{_year_values_text(valid_years)}"
        f"{_tier_year_count_label(len(valid_years))}年可用历史"
    )


def _tier_data_quality_detail_text(
    risks: Sequence[str],
    missing_years: Sequence[str],
) -> str:
    labels = {
        "LOW_MAPPING_CONFIDENCE": "跨年专业组对应关系不够稳定",
        "PLAN_NOTE_ANOMALY": "招生计划备注异常",
    }
    parts: list[str] = []
    for risk in risks:
        if risk == "MISSING_HISTORY_YEARS":
            parts.append(
                f"缺失{_year_values_text(missing_years)}年"
                if missing_years
                else "缺失历史年份"
            )
        else:
            parts.append(labels.get(risk, risk))
    return "、".join(_unique(parts)) if parts else "无"


def _tier_blocking_causes(
    basis: Mapping[str, Any],
    gate: Mapping[str, Any],
    *,
    explains_safe_guard_basis: bool = False,
) -> tuple[str, ...]:
    causes: list[str] = []
    for reason in _string_tuple(gate.get("blocking_reasons")):
        if reason == "INSUFFICIENT_HISTORY_YEARS":
            min_years = _positive_int_or_none(
                basis.get("min_safe_guard_years")
            )
            if explains_safe_guard_basis:
                causes.append(
                    (
                        f"系统要求至少有{min_years}年有效历史"
                        "相互参考，以降低单一年份波动，"
                        "目前不满足该条件"
                    )
                    if min_years is not None
                    else (
                        "系统要求更多有效历史相互参考，"
                        "以降低单一年份波动，目前不满足该条件"
                    )
                )
            else:
                causes.append(
                    f"未达到保档最低{min_years}年要求"
                    if min_years is not None
                    else "可用历史年份不足"
                )
        elif reason == "LOW_MAPPING_CONFIDENCE":
            causes.append("跨年对应关系不够稳定")
        else:
            causes.append("保档条件不足")
    return tuple(_unique(causes)) or ("保档条件不足",)


def _tier_boundary_focus_text(
    *,
    tier: str,
    probability: float,
    basis: Mapping[str, Any],
    gate: Mapping[str, Any],
    include_probability: bool = True,
    full_rules: bool = False,
    explains_safe_guard_basis: bool = False,
) -> str:
    rush = _number_or_none(basis.get("rush_threshold"))
    stable = _number_or_none(basis.get("stable_threshold"))
    safe = _number_or_none(basis.get("safe_threshold"))
    if rush is None or stable is None or safe is None:
        return (
            "当前报告未完整记录适用概率阈值，"
            "不能推断相邻档边界。"
        )
    probability_prefix = (
        f"历史估计概率{_whole_percent_text(probability)}"
        if include_probability
        else "该候选"
    )
    safe_eligible = gate.get("safe_tier_eligible") is True
    if tier == "稳" and probability >= safe and not safe_eligible:
        causes = "，且".join(
            _tier_blocking_causes(
                basis,
                gate,
                explains_safe_guard_basis=(
                    explains_safe_guard_basis
                ),
            )
        )
        reason = (
            f"{probability_prefix}虽然已达到{_percent_text(safe)}保档门槛，"
            f"但{causes}，因此仍为稳档，"
            "不能进入保档或计入稳拿保底。"
        )
    elif tier == "稳":
        reason = (
            f"{probability_prefix}处于{_percent_text(stable)}–"
            f"{_percent_text(safe)}稳档区间："
            f"低于{_percent_text(safe)}保档门槛，所以不是保档；"
            f"已达到{_percent_text(stable)}稳档门槛，所以不是冲档。"
        )
    elif tier == "冲":
        reason = (
            f"{probability_prefix}处于{_percent_text(rush)}–"
            f"{_percent_text(stable)}冲档区间："
            f"未达到{_percent_text(stable)}稳档门槛，所以不是稳档。"
        )
    elif tier == "保":
        if explains_safe_guard_basis:
            reason = (
                f"{probability_prefix}达到{_percent_text(safe)}保档门槛，"
                f"且{_tier_safe_guard_satisfied_text(basis)}，"
                "因此属于保档，而不是稳档或冲档。"
            )
        else:
            reason = (
                f"{probability_prefix}达到{_percent_text(safe)}保档门槛"
                "并通过保档条件，所以属于保档，而不是稳档或冲档。"
            )
    else:
        reason = "当前报告未记录可确认的相邻档边界。"
    if not full_rules:
        return reason
    rules = (
        f"分档规则：冲档{_percent_text(rush)}–"
        f"{_percent_text(stable)}、稳档{_percent_text(stable)}–"
        f"{_percent_text(safe)}、保档≥{_percent_text(safe)}。"
    )
    return rules + reason


def _tier_confidence_focus_text(
    *,
    confidence: str,
    basis: Mapping[str, Any],
    data_quality_risks: Sequence[str],
) -> str:
    if confidence not in {"不可估计", "低", "中", "高"}:
        return "该报告未记录估计可信度。"
    window = _positive_int_or_none(basis.get("window_years"))
    window_text = (
        f"近{window}年" if window is not None else "历史窗口内"
    )
    valid_years, missing_years = _tier_year_lists(basis)
    if not valid_years:
        actual = (
            "该专业组目前没有可用历史年份，"
            "所以为“不可估计”。"
        )
    elif len(valid_years) == 1:
        actual = (
            f"该专业组目前只有{valid_years[0]}一年可用历史，"
            f"所以为“{confidence}”。"
        )
    else:
        actual = (
            f"该专业组有{_year_values_text(valid_years)}"
            f"{_tier_year_count_label(len(valid_years))}年可用历史，"
            f"所以为“{confidence}”。"
        )
    risk_text = _tier_data_quality_detail_text(
        data_quality_risks,
        missing_years,
    )
    if data_quality_risks:
        risk_tail = (
            f"数据质量风险：{risk_text}；"
            "这些风险不改变可信度等级。"
        )
    else:
        risk_tail = "数据质量风险：无。"
    return (
        f"估计可信度：{confidence}。"
        f"可信度只看{window_text}有多少年可用历史："
        "0年不可估计、1年低、2年中、3年高。"
        f"{actual}{risk_tail}"
    )


def _tier_confidence_short_text(
    *,
    confidence: str,
    basis: Mapping[str, Any],
) -> str:
    if not confidence:
        return "估计可信度：未记录"
    valid_years, _ = _tier_year_lists(basis)
    return (
        f"估计可信度：{confidence}"
        f"（{_tier_year_availability_text(valid_years)}）"
    )


def _tier_internal_parameter_boundary_text(
    *,
    probability: float,
    basis: Mapping[str, Any],
) -> str:
    window = _positive_int_or_none(basis.get("window_years"))
    history_span = (
        f"近{window}年" if window is not None else "近几年"
    )
    return (
        f"历史估计概率{_whole_percent_text(probability)}"
        f"是系统根据{history_span}历史录取情况估算的，"
        "主要看可用历史年份、与你当前位次的差距以及"
        "跨年对应关系是否稳定。"
        "具体权重、公式等内部计算参数不在对话中展开；"
        "当前报告已固化该版本的数据、可信度和分档判断依据，"
        "用于复核与审计。"
    )


def _tier_supporting_risk_text(
    *,
    tier: str,
    probability: float,
    basis: Mapping[str, Any],
    gate: Mapping[str, Any],
    confidence: str,
    data_quality_risks: Sequence[str],
    eligibility: str,
    skip_low_mapping_risk: bool = False,
) -> str:
    valid_years, missing_years = _tier_year_lists(basis)
    parts = [
        _tier_confidence_short_text(
            confidence=confidence,
            basis=basis,
        )
    ]
    if data_quality_risks and not (
        skip_low_mapping_risk
        and tuple(data_quality_risks)
        == ("LOW_MAPPING_CONFIDENCE",)
    ):
        parts.append(
            "数据质量风险："
            + _tier_data_quality_detail_text(
                data_quality_risks,
                missing_years,
            )
        )
    if not eligibility.startswith("资格核验：PASS；"):
        parts.append(eligibility)
    parts.append("历史估计概率仅供参考，不保证录取")
    return "；".join(parts) + "。"


def _build_plan_group_list_explanation(
    *,
    result_version: UUID,
    parent_result_version: UUID,
    payload: Mapping[str, Any],
) -> dict[str, Any] | None:
    report = _mapping(payload.get("report"))
    sections = _mapping_sequence(report.get("sections"))
    candidates = [
        section
        for section in sections
        if str(section.get("section_key") or "").startswith(
            "candidate:"
        )
    ]
    if not candidates:
        return None

    citations: dict[str, ReportExplanationCitationView] = {}
    candidate_refs: list[str] = []
    fact_refs = ["report.total_groups"]
    evidence_ids: list[str] = []
    entries: list[tuple[str, str]] = []
    for section in candidates:
        identity = _candidate_label(section)
        if not identity:
            continue
        tier = _candidate_tier(section)
        tier_text = f"（{tier}档）" if tier else ""
        entries.append((identity, tier_text))
        section_key = str(
            section.get("section_key") or ""
        ).strip()
        if section_key:
            candidate_refs.append(section_key)
            prefix = _candidate_fact_prefix(section_key)
            fact_refs.append(f"{prefix}.identity")
            if tier:
                fact_refs.append(f"{prefix}.tier")
        for evidence_id in _collect_section_evidence(
            section,
            citations,
            limit=1,
        ):
            if (
                evidence_id not in evidence_ids
                and len(evidence_ids) < 10
            ):
                evidence_ids.append(evidence_id)

    if not entries:
        return None
    numbered = "；".join(
        f"{index}. {identity}{tier_text}"
        for index, (identity, tier_text) in enumerate(entries, start=1)
    )
    summary = (
        f"这份方案包含 {len(entries)} 个院校专业组：{numbered}。"
        "历史估计概率仅供参考，不保证录取。"
    )
    unique_fact_refs = _unique(fact_refs)
    ordered_citations = [
        citations[evidence_id]
        for evidence_id in evidence_ids
        if evidence_id in citations
    ]
    return {
        "result_version": str(result_version),
        "result_kind": "EXPLAIN_RESULT",
        "parent_result_version": str(parent_result_version),
        "answer": summary,
        "status": "ANSWERED",
        "blocks": [
            {
                "kind": "SUMMARY",
                "text": summary,
                "fact_refs": unique_fact_refs,
                "evidence_ids": evidence_ids,
            }
        ],
        "candidate_refs": candidate_refs,
        "fact_refs": unique_fact_refs,
        "citations": [
            _citation_dict(citation)
            for citation in ordered_citations
        ],
        "limitations": [],
        "suggested_followups": [],
        "suggested_actions": [],
        "degraded": False,
        "degradation_reason": "",
    }


def _build_candidate_risk_explanation(
    *,
    result_version: UUID,
    parent_result_version: UUID,
    payload: Mapping[str, Any],
    candidate_ref: str,
    eligibility_artifact: Mapping[str, Any] | None,
    explains_safe_guard_basis: bool = False,
) -> dict[str, Any] | None:
    report = _mapping(payload.get("report"))
    sections = _mapping_sequence(report.get("sections"))
    section = next(
        (
            item
            for item in sections
            if str(item.get("section_key") or "").strip()
            == candidate_ref
        ),
        None,
    )
    if section is None:
        return None
    group = _clean_major_group(section.get("major_group"))
    raw_group = str(section.get("major_group") or "").strip()
    university_code = str(
        section.get("university_code") or ""
    ).strip()
    eligibility = _candidate_eligibility_text(
        eligibility_artifact=eligibility_artifact,
        university_code=university_code,
        major_group=raw_group or group,
    ).rstrip("。")
    identity = _candidate_label(section)
    citations: dict[str, ReportExplanationCitationView] = {}
    candidate_evidence = _collect_section_evidence(
        section,
        citations,
        limit=10,
    )
    risk_section = next(
        (
            item
            for item in sections
            if str(item.get("section_key") or "") == "risk"
        ),
        None,
    )
    risk_evidence = (
        _collect_section_evidence(
            risk_section,
            citations,
            limit=3,
        )
        if risk_section is not None
        else ()
    )
    combined_evidence = tuple(
        _unique((*candidate_evidence, *risk_evidence))
    )
    eligibility_known = eligibility.startswith("资格核验：PASS；")
    risk_text = _candidate_risk_text(
        section,
        explains_safe_guard_basis=explains_safe_guard_basis,
    )
    summary = f"{identity}的主要录取风险：{risk_text}"
    eligibility_risk = (
        f"{eligibility}；历史估计概率仅供参考，不保证录取。"
        if not eligibility_known
        else "资格核验通过；历史估计概率仅供参考，不保证录取。"
    )
    prefix = _candidate_fact_prefix(candidate_ref)
    block_specs = (
        ("SUMMARY", f"{prefix}.risk_summary", summary),
        ("FACT", f"{prefix}.risk_eligibility", eligibility_risk),
    )
    blocks = [
        {
            "kind": kind,
            "text": text,
            "fact_refs": [fact_id],
            "evidence_ids": list(combined_evidence),
        }
        for kind, fact_id, text in block_specs
    ]
    used_evidence_ids = list(
        _unique(
            evidence_id
            for block in blocks
            for evidence_id in block["evidence_ids"]
        )
    )
    ordered_citations = tuple(
        citations[evidence_id]
        for evidence_id in used_evidence_ids
        if evidence_id in citations
    )
    return {
        "result_version": str(result_version),
        "result_kind": "EXPLAIN_RESULT",
        "parent_result_version": str(parent_result_version),
        "answer": "\n".join(text for _, _, text in block_specs),
        "status": "ANSWERED",
        "blocks": blocks,
        "candidate_refs": [candidate_ref],
        "fact_refs": [fact_id for _, fact_id, _ in block_specs],
        "citations": [
            _citation_dict(citation)
            for citation in ordered_citations
        ],
        "limitations": [],
        "suggested_followups": [
            f"{identity}有哪些资格限制？",
            "如何降低滑档风险？",
        ],
        "suggested_actions": [],
        "degraded": False,
        "degradation_reason": "",
    }


def _tier_confidence_focus_support_text(
    *,
    tier: str,
    probability: float,
    basis: Mapping[str, Any],
    gate: Mapping[str, Any],
    eligibility: str,
    explains_safe_guard_basis: bool = False,
) -> str:
    stable = _number_or_none(basis.get("stable_threshold"))
    safe = _number_or_none(basis.get("safe_threshold"))
    safe_eligible = gate.get("safe_tier_eligible") is True
    if tier == "稳" and probability >= (safe or 0) and not safe_eligible:
        causes = "，且".join(
            _tier_blocking_causes(
                basis,
                gate,
                explains_safe_guard_basis=(
                    explains_safe_guard_basis
                ),
            )
        )
        core = (
            f"虽然历史估计概率{_whole_percent_text(probability)}，"
            f"但{causes}，不能进入保档或计入稳拿保底"
        )
    elif tier == "稳":
        core = (
            f"历史估计概率{_whole_percent_text(probability)}"
            f"处于{_percent_text(stable or 0.5)}–"
            f"{_percent_text(safe or 0.8)}稳档区间"
        )
    elif tier == "冲":
        core = (
            f"历史估计概率{_whole_percent_text(probability)}"
            f"未达到{_percent_text(stable or 0.5)}稳档门槛"
        )
    elif tier == "保":
        if explains_safe_guard_basis:
            core = (
                f"历史估计概率{_whole_percent_text(probability)}"
                f"达到{_percent_text(safe or 0.8)}保档门槛，"
                f"且{_tier_safe_guard_satisfied_text(basis)}，"
                "因此属于保档"
            )
        else:
            core = (
                f"历史估计概率{_whole_percent_text(probability)}"
                f"达到{_percent_text(safe or 0.8)}保档门槛"
                "并满足保档要求，因此属于保档"
            )
    else:
        core = (
            f"历史估计概率{_whole_percent_text(probability)}"
        )
    parts = [core]
    if not eligibility.startswith("资格核验：PASS；"):
        parts.append(eligibility)
    parts.append("历史估计概率仅供参考，不保证录取")
    return "；".join(parts) + "。"


def _build_tier_explanation_skeleton(
    *,
    result_version: UUID,
    parent_result_version: UUID,
    payload: Mapping[str, Any],
    candidate_ref: str,
    eligibility_artifact: Mapping[str, Any] | None,
    question: str,
    explains_safe_guard_basis: bool = False,
) -> TierExplanationSkeleton | None:
    report = _mapping(payload.get("report"))
    sections = _mapping_sequence(report.get("sections"))
    section = next(
        (
            item
            for item in sections
            if str(item.get("section_key") or "").strip()
            == candidate_ref
        ),
        None,
    )
    if section is None:
        return None
    tier = _candidate_tier(section)
    if not tier:
        return None
    citations: dict[str, ReportExplanationCitationView] = {}
    candidate_evidence = _collect_section_evidence(
        section,
        citations,
        limit=10,
    )
    risk_section = next(
        (
            item
            for item in sections
            if str(item.get("section_key") or "") == "risk"
        ),
        None,
    )
    risk_evidence = (
        _collect_section_evidence(
            risk_section,
            citations,
            limit=3,
        )
        if risk_section is not None
        else ()
    )
    prefix = _candidate_fact_prefix(candidate_ref)
    group = _clean_major_group(section.get("major_group"))
    raw_group = str(section.get("major_group") or "").strip()
    university_code = str(
        section.get("university_code") or ""
    ).strip()
    identity = _candidate_label(section)
    probability = _number_or_none(section.get("probability"))
    basis = _mapping(section.get("probability_basis"))
    gate = _mapping(section.get("strategy_tier_gate"))
    basis_recorded = (
        probability is not None
        and bool(basis)
        and _number_or_none(basis.get("raw_probability")) is not None
    )
    confidence = str(
        section.get("estimation_confidence") or ""
    ).strip()
    data_quality_risks = _string_tuple(
        section.get("data_quality_risks")
    )
    eligibility = _candidate_eligibility_text(
        eligibility_artifact=eligibility_artifact,
        university_code=university_code,
        major_group=raw_group or group,
    ).rstrip("。")
    facts: list[ReportOverviewFact] = []

    def add_fact(
        suffix: str,
        text: str,
        *,
        evidence_ids: Sequence[str],
    ) -> str:
        fact_id = f"{prefix}.{suffix}"
        facts.append(
            ReportOverviewFact(
                fact_id=fact_id,
                text=text,
                evidence_ids=tuple(evidence_ids),
                candidate_refs=(candidate_ref,),
            )
        )
        return fact_id

    conclusion = f"{identity}的策略分档：{tier}"
    if not basis_recorded and probability is not None:
        conclusion += f"，历史估计概率{_whole_percent_text(probability)}"
    conclusion_id = add_fact(
        "tier_conclusion",
        conclusion + "。",
        evidence_ids=candidate_evidence,
    )
    combined_evidence = tuple(
        _unique((*candidate_evidence, *risk_evidence))
    )
    block_specs: list[tuple[str, str]] = [
        ("SUMMARY", conclusion_id),
    ]
    focus_fact_id = ""
    if basis_recorded:
        focus = _tier_answer_focus(
            question,
            tier=tier,
            probability=probability,
            basis=basis,
            gate=gate,
        )
        if focus == _TIER_FOCUS_CONFIDENCE:
            focus_fact_id = add_fact(
                "tier_confidence_reason",
                _tier_confidence_focus_text(
                    confidence=confidence,
                    basis=basis,
                    data_quality_risks=data_quality_risks,
                ),
                evidence_ids=combined_evidence,
            )
            support_fact_id = add_fact(
                "tier_supporting_risk",
                _tier_confidence_focus_support_text(
                    tier=tier,
                    probability=probability,
                    basis=basis,
                    gate=gate,
                    eligibility=eligibility,
                    explains_safe_guard_basis=(
                        explains_safe_guard_basis
                    ),
                ),
                evidence_ids=combined_evidence,
            )
            block_specs.extend(
                (
                    ("REASON", focus_fact_id),
                    ("FACT", support_fact_id),
                )
            )
        elif focus == _TIER_FOCUS_GATE:
            focus_fact_id = add_fact(
                "tier_gate_reason",
                _tier_boundary_focus_text(
                    tier=tier,
                    probability=probability,
                    basis=basis,
                    gate=gate,
                    include_probability=True,
                    explains_safe_guard_basis=(
                        explains_safe_guard_basis
                    ),
                ),
                evidence_ids=candidate_evidence,
            )
            support_fact_id = add_fact(
                "tier_confidence_risk",
                _tier_supporting_risk_text(
                    tier=tier,
                    probability=probability,
                    basis=basis,
                    gate=gate,
                    confidence=confidence,
                    data_quality_risks=data_quality_risks,
                    eligibility=eligibility,
                    skip_low_mapping_risk=True,
                ),
                evidence_ids=combined_evidence,
            )
            block_specs.extend(
                (
                    ("REASON", focus_fact_id),
                    ("FACT", support_fact_id),
                )
            )
        elif focus == _TIER_FOCUS_INTERNAL_DETAIL:
            focus_fact_id = add_fact(
                "tier_internal_parameter_boundary",
                _tier_internal_parameter_boundary_text(
                    probability=probability,
                    basis=basis,
                ),
                evidence_ids=candidate_evidence,
            )
            support_fact_id = add_fact(
                "tier_confidence_risk",
                _tier_supporting_risk_text(
                    tier=tier,
                    probability=probability,
                    basis=basis,
                    gate=gate,
                    confidence=confidence,
                    data_quality_risks=data_quality_risks,
                    eligibility=eligibility,
                ),
                evidence_ids=combined_evidence,
            )
            block_specs.extend(
                (
                    ("REASON", focus_fact_id),
                    ("FACT", support_fact_id),
                )
            )
        elif focus == _TIER_FOCUS_PROBABILITY:
            focus_fact_id = add_fact(
                "tier_probability_basis",
                _tier_probability_basis_text(
                    probability=probability,
                    basis=basis,
                ),
                evidence_ids=candidate_evidence,
            )
            boundary_fact_id = add_fact(
                "tier_rule_boundary",
                _tier_boundary_focus_text(
                    tier=tier,
                    probability=probability,
                    basis=basis,
                    gate=gate,
                    include_probability=False,
                    explains_safe_guard_basis=(
                        explains_safe_guard_basis
                    ),
                ),
                evidence_ids=candidate_evidence,
            )
            support_fact_id = add_fact(
                "tier_confidence_risk",
                _tier_supporting_risk_text(
                    tier=tier,
                    probability=probability,
                    basis=basis,
                    gate=gate,
                    confidence=confidence,
                    data_quality_risks=data_quality_risks,
                    eligibility=eligibility,
                ),
                evidence_ids=combined_evidence,
            )
            block_specs.extend(
                (
                    ("FACT", focus_fact_id),
                    ("REASON", boundary_fact_id),
                    ("FACT", support_fact_id),
                )
            )
        else:
            focus_fact_id = add_fact(
                "tier_rule_boundary",
                _tier_boundary_focus_text(
                    tier=tier,
                    probability=probability,
                    basis=basis,
                    gate=gate,
                    include_probability=True,
                    full_rules=focus == _TIER_FOCUS_RULES,
                    explains_safe_guard_basis=(
                        explains_safe_guard_basis
                    ),
                ),
                evidence_ids=candidate_evidence,
            )
            support_fact_id = add_fact(
                "tier_confidence_risk",
                _tier_supporting_risk_text(
                    tier=tier,
                    probability=probability,
                    basis=basis,
                    gate=gate,
                    confidence=confidence,
                    data_quality_risks=data_quality_risks,
                    eligibility=eligibility,
                ),
                evidence_ids=combined_evidence,
            )
            block_specs.extend(
                (
                    ("REASON", focus_fact_id),
                    ("FACT", support_fact_id),
                )
            )
    else:
        focus_fact_id = add_fact(
            "tier_missing_basis",
            (
                "该报告未记录分档依据，无法确认适用阈值、"
                "估计可信度或为什么不是相邻档；"
                "不能按当前算法配置反推。"
            ),
            evidence_ids=candidate_evidence,
        )
        block_specs.append(
            ("REASON", focus_fact_id)
        )
        risk_parts = []
        if not eligibility.startswith("资格核验：PASS；"):
            risk_parts.append(eligibility)
        risk_parts.append("历史估计概率仅供参考，不保证录取")
        block_specs.append(
            (
                "FACT",
                add_fact(
                    "tier_risk",
                    "；".join(risk_parts) + "。",
                    evidence_ids=combined_evidence,
                ),
            )
        )

    fact_map = {fact.fact_id: fact for fact in facts}
    blocks = [
        {
            "kind": kind,
            "text": fact_map[fact_id].text,
            "fact_refs": [fact_id],
            "evidence_ids": list(
                fact_map[fact_id].evidence_ids
            ),
        }
        for kind, fact_id in block_specs
    ]
    required_fact_ids = tuple(fact_id for _, fact_id in block_specs)
    used_evidence_ids = list(
        _unique(
            evidence_id
            for fact in facts
            for evidence_id in fact.evidence_ids
        )
    )
    ordered_citations = tuple(
        citations[evidence_id]
        for evidence_id in used_evidence_ids
        if evidence_id in citations
    )
    label = _candidate_label(section)
    suggested_followups = (
        (
            f"{label}的录取风险是什么？",
            f"{label}有哪些资格限制？",
        )
        if label
        else ()
    )
    answer = "\n".join(block["text"] for block in blocks)
    result_payload = {
        "result_version": str(result_version),
        "result_kind": "EXPLAIN_RESULT",
        "parent_result_version": str(parent_result_version),
        "answer": answer,
        "status": "ANSWERED",
        "blocks": blocks,
        "candidate_refs": [candidate_ref],
        "fact_refs": list(required_fact_ids),
        "citations": [
            _citation_dict(citation)
            for citation in ordered_citations
        ],
        "limitations": [],
        "suggested_followups": list(suggested_followups),
        "suggested_actions": [],
        "degraded": False,
        "degradation_reason": "",
    }
    return TierExplanationSkeleton(
        payload=result_payload,
        facts=tuple(facts),
        required_fact_ids=required_fact_ids,
        citations=ordered_citations,
        candidate_ref=candidate_ref,
        basis_recorded=basis_recorded,
        focus_fact_id=focus_fact_id,
    )


def _tier_explanation_requested(question: str) -> bool:
    return any(
        pattern.search(question) is not None
        for pattern in (
            _DIRECT_TIER_REASON_PATTERN,
            _TIER_FULL_RULE_QUESTION_PATTERN,
            _TIER_CONFIDENCE_QUESTION_PATTERN,
            _TIER_PROBABILITY_QUESTION_PATTERN,
            _TIER_INTERNAL_PARAMETER_QUESTION_PATTERN,
        )
    )


def _tier_skeleton_json(
    skeleton: TierExplanationSkeleton | None,
) -> str:
    if skeleton is None:
        return "[]"
    blocks = _mapping_sequence(skeleton.payload.get("blocks"))
    return json.dumps(
        [
            {
                "kind": str(block.get("kind") or ""),
                "fact_ids": list(
                    _string_tuple(block.get("fact_refs"))
                ),
                "focus": (
                    bool(skeleton.focus_fact_id)
                    and skeleton.focus_fact_id
                    in _string_tuple(block.get("fact_refs"))
                ),
            }
            for block in blocks
        ],
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )


def _tier_rule_and_boundary_text(
    *,
    tier: str,
    probability: float,
    basis: Mapping[str, Any],
    gate: Mapping[str, Any],
    explains_safe_guard_basis: bool = False,
) -> str:
    rush = _number_or_none(basis.get("rush_threshold"))
    stable = _number_or_none(basis.get("stable_threshold"))
    safe = _number_or_none(basis.get("safe_threshold"))
    if rush is None or stable is None or safe is None:
        return (
            "分档规则：当前报告未完整记录适用概率阈值，"
            "不能推断相邻档边界。"
        )
    rule = (
        f"分档规则：冲档{_percent_text(rush)}–"
        f"{_percent_text(stable)}、稳档{_percent_text(stable)}–"
        f"{_percent_text(safe)}、保档≥{_percent_text(safe)}"
    )
    safe_eligible = gate.get("safe_tier_eligible") is True
    blocking_reasons = _string_tuple(
        gate.get("blocking_reasons")
    )
    if tier == "稳" and probability >= safe and not safe_eligible:
        blocking = _tier_gate_blocking_text(
            basis,
            blocking_reasons,
            explains_safe_guard_basis=(
                explains_safe_guard_basis
            ),
        )
        return (
            f"{rule}；"
            f"{blocking}，"
            "不能进入保档或计入稳拿保底，也不属于冲档。"
        )
    if tier == "稳":
        return (
            f"{rule}；该候选处于稳档区间："
            f"低于{_percent_text(safe)}保档门槛，"
            f"且不低于{_percent_text(stable)}稳档门槛，"
            "因此不属于冲档，也不能进入保档。"
        )
    if tier == "冲":
        return (
            f"{rule}；该候选处于冲档区间："
            f"未达到{_percent_text(stable)}稳档门槛，"
            "因此不属于稳档。"
        )
    if tier == "保":
        if explains_safe_guard_basis:
            return (
                f"{rule}；该候选达到{_percent_text(safe)}保档门槛，"
                f"且{_tier_safe_guard_satisfied_text(basis)}，"
                "因此属于保档，而不是稳档或冲档。"
            )
        return (
            f"{rule}；该候选达到{_percent_text(safe)}保档门槛"
            "并通过保档条件，因此属于保档，而不是稳档或冲档。"
        )
    return f"{rule}；当前报告未记录可确认的相邻档边界。"


def _tier_gate_blocking_text(
    basis: Mapping[str, Any],
    blocking_reasons: Sequence[str],
    *,
    explains_safe_guard_basis: bool = False,
) -> str:
    labels = {
        "INSUFFICIENT_HISTORY_YEARS": "可用历史不足",
        "LOW_MAPPING_CONFIDENCE": "该专业组跨年对应关系不够稳定",
    }
    parts = []
    for reason in blocking_reasons:
        if reason == "INSUFFICIENT_HISTORY_YEARS":
            valid_years = _mapping_sequence(basis.get("years"))
            min_years = _positive_int_or_none(
                basis.get("min_safe_guard_years")
            )
            if explains_safe_guard_basis:
                requirement = (
                    f"系统要求至少有{min_years}年有效历史"
                    "相互参考，以降低单一年份波动"
                    if min_years is not None
                    else (
                        "系统要求更多有效历史相互参考，"
                        "以降低单一年份波动"
                    )
                )
                parts.append(
                    (
                        f"目前只有{len(valid_years)}年可用历史，"
                        if valid_years
                        else "目前没有可用历史，"
                    )
                    + requirement
                )
                continue
            if not valid_years and min_years is None:
                parts.append(labels[reason])
            else:
                parts.append(
                    f"目前只有{len(valid_years)}年可用历史"
                    + (
                        f"，未达到保档最低{min_years}年要求"
                        if min_years is not None
                        else ""
                    )
                )
        else:
            parts.append(labels.get(reason, reason))
    return "、".join(_unique(part for part in parts if part)) or (
        "当前保档条件不足"
    )


def _tier_safe_guard_satisfied_text(
    basis: Mapping[str, Any],
) -> str:
    min_years = _positive_int_or_none(
        basis.get("min_safe_guard_years")
    )
    if min_years is None:
        return "已有足够的有效历史相互参考"
    return f"至少有{min_years}年有效历史相互参考"


def _tier_probability_basis_text(
    *,
    probability: float,
    basis: Mapping[str, Any],
) -> str:
    window = _positive_int_or_none(basis.get("window_years"))
    valid_year_values = _mapping_years(basis.get("valid_years"))
    valid_years = tuple(str(year) for year in valid_year_values)
    missing_years = tuple(
        str(year)
        for year in _mapping_years(basis.get("missing_years"))
    )
    if not valid_years:
        detail = "系统目前没有可用的历史录取数据，无法形成可靠估计"
    elif len(valid_years) == 1:
        detail = (
            f"系统目前只有{valid_years[0]}年历史录取数据，据此估算"
        )
    elif window is not None and len(valid_years) == window:
        detail = f"系统根据近{window}年历史录取情况估算"
    else:
        detail = (
            f"系统根据{len(valid_years)}年历史录取情况估算"
        )
    if missing_years:
        detail += f"，缺少{_year_values_text(missing_years)}年数据"
    return (
        f"历史估计概率{_whole_percent_text(probability)}：{detail}。"
    )


def _data_quality_risk_text(values: Sequence[str]) -> str:
    labels = {
        "MISSING_HISTORY_YEARS": "缺失历史年份",
        "LOW_MAPPING_CONFIDENCE": "跨年专业组对应关系不够稳定",
        "PLAN_NOTE_ANOMALY": "招生计划备注异常",
    }
    rendered = [labels.get(value, value) for value in values]
    return "、".join(rendered) if rendered else "无"


def _mapping_years(value: Any) -> tuple[int, ...]:
    if not isinstance(value, (list, tuple)):
        return ()
    years = []
    for item in value:
        year = _positive_int_or_none(item)
        if year is not None:
            years.append(year)
    return tuple(sorted(set(years)))


def _year_values_text(years: Sequence[str]) -> str:
    if not years:
        return "无"
    if len(years) == 1:
        return years[0]
    return "、".join(years)


def _number_or_none(value: Any) -> float | None:
    if (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
    ):
        number = float(value)
        return number if number == number else None
    return None


def _positive_int_or_none(value: Any) -> int | None:
    if (
        isinstance(value, int)
        and not isinstance(value, bool)
        and value > 0
    ):
        return value
    return None


def _percent_text(value: float) -> str:
    return _precise_percent_text(value)


def _whole_percent_text(value: float) -> str:
    return format_whole_percent(value)


def _precise_percent_text(value: float) -> str:
    text = f"{value * 100:.2f}".rstrip("0").rstrip(".")
    return f"{text}%"


def _candidate_probability_text(section: Mapping[str, Any]) -> str:
    value = section.get("probability")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        prefix = (
            "历史估计概率"
            if section.get("probability_basis")
            or section.get("estimation_confidence")
            or section.get("probability_algorithm_version")
            == "weighted-hit-v2"
            else "录取概率约 "
        )
        return f"{prefix}{format_whole_percent(float(value))}"
    match = re.search(
        r"录取概率约\s*(\d+)%",
        str(section.get("body") or ""),
    )
    if match is not None:
        return f"录取概率约 {match.group(1)}%"
    return "当前报告未提供可靠录取概率。"


def _candidate_plan_count_text(section: Mapping[str, Any]) -> str:
    value = section.get("plan_count")
    if (
        isinstance(value, int)
        and not isinstance(value, bool)
        and value >= 0
    ):
        return f"院校专业组招生计划数：{value}"
    match = re.search(
        r"招生计划数[：:]\s*(\d+)",
        str(section.get("body") or ""),
    )
    if match is not None:
        return f"院校专业组招生计划数：{match.group(1)}"
    return "当前报告未提供招生计划数。"


def _candidate_history_text(section: Mapping[str, Any]) -> str:
    records = _mapping_sequence(section.get("history"))
    parts: list[str] = []
    for record in sorted(
        records,
        key=lambda item: int(item.get("year") or 0),
    ):
        year = record.get("year")
        if not isinstance(year, int) or isinstance(year, bool):
            continue
        score = record.get("min_score")
        rank = record.get("min_rank")
        if (
            isinstance(score, int)
            and not isinstance(score, bool)
            and score > 0
            and isinstance(rank, int)
            and not isinstance(rank, bool)
            and rank > 0
        ):
            part = f"{year}年最低分 {score}、最低位次 {rank}"
            total = record.get("total_count")
            if (
                isinstance(total, int)
                and not isinstance(total, bool)
                and total > 0
            ):
                part += f"、参考人数 {total}"
        else:
            part = f"{year}年暂无数据"
        parts.append(part)
    return "；".join(parts) if parts else "暂无可用历史样本。"


def _candidate_majors_text(section: Mapping[str, Any]) -> str:
    majors = _mapping_sequence(section.get("majors"))
    if not majors:
        return "当前报告未列出组内专业。"
    parts: list[str] = []
    for major in majors[:8]:
        code = str(major.get("major_code") or "").strip()
        name = str(major.get("major_name") or code).strip()
        label = f"{name}（{code}）" if name and code else name or code
        details: list[str] = []
        subject_req = str(major.get("subject_req") or "").strip()
        if subject_req:
            details.append(f"选科要求 {subject_req}")
        plan_count = major.get("plan_count")
        if (
            isinstance(plan_count, int)
            and not isinstance(plan_count, bool)
            and plan_count >= 0
        ):
            details.append(f"计划 {plan_count}")
        probability = major.get("admission_probability")
        if (
            isinstance(probability, (int, float))
            and not isinstance(probability, bool)
        ):
            years = major.get("probability_data_years")
            suffix = (
                f"，样本 {int(years)} 年"
                if isinstance(years, int) and not isinstance(years, bool)
                else ""
            )
            details.append(
                "专业参考概率约 "
                f"{format_whole_percent(float(probability))}"
                f"{suffix}"
            )
        if major.get("selectable") is False:
            reason = str(
                major.get("unavailable_reason") or "未提供原因"
            ).strip()
            details.append(f"当前不可选：{reason}")
        parts.append(
            label + (f"（{'；'.join(details)}）" if details else "")
        )
    if len(majors) > 8:
        parts.append(f"另有 {len(majors) - 8} 个专业未展开")
    return "；".join(parts)


def _candidate_eligibility_text(
    *,
    eligibility_artifact: Mapping[str, Any] | None,
    university_code: str,
    major_group: str,
) -> str:
    qualification = _mapping(
        (eligibility_artifact or {}).get("qualification")
    )
    group_key = f"{university_code}|{major_group}"
    group = next(
        (
            item
            for item in _mapping_sequence(qualification.get("groups"))
            if str(item.get("group_key") or "").strip() == group_key
        ),
        None,
    )
    if group is None:
        return (
            "当前正式结果未提供该院校专业组的个性化资格核验结论；"
            "这不代表招生章程没有资格限制。"
        )
    status = str(group.get("status") or "").strip() or "UNKNOWN"
    restrictions = list(_string_tuple(group.get("restrictions")))
    if not restrictions:
        restricted_codes = [
            str(major.get("major_code") or "").strip()
            for major in _mapping_sequence(group.get("majors"))
            if str(major.get("status") or "").strip()
            not in {"PASS", ""}
            and str(major.get("major_code") or "").strip()
        ]
        if restricted_codes:
            restrictions.append(
                "受限专业：" + "、".join(_unique(restricted_codes))
            )
    if status == "PASS":
        return "资格核验：PASS；组内专业均通过正式资格核验。"
    text = f"资格核验：{status}"
    if restrictions:
        text += "；" + "；".join(restrictions)
    elif status == "PASS_PARTIAL":
        text += "；存在受限专业"
    return text + "。"


def _candidate_advisory_messages(
    section: Mapping[str, Any],
) -> tuple[str, ...]:
    messages: list[str] = []
    for major in _mapping_sequence(section.get("majors")):
        for advisory in _mapping_sequence(
            major.get("advisories")
        ):
            message = str(
                advisory.get("message")
                or advisory.get("label")
                or ""
            ).strip()
            if message and message not in messages:
                messages.append(message)
    return tuple(messages)


def _candidate_advisory_risk_text(
    section: Mapping[str, Any],
) -> str:
    messages = _candidate_advisory_messages(section)
    if not messages:
        return "当前报告未标记该候选的专项资格提醒。"
    rendered = "；".join(messages[:6])
    if len(messages) > 6:
        rendered += f"；另有 {len(messages) - 6} 条提醒未展开"
    return rendered


def _candidate_risk_text(
    section: Mapping[str, Any],
    *,
    explains_safe_guard_basis: bool = False,
) -> str:
    if not explains_safe_guard_basis:
        return _candidate_advisory_risk_text(section)
    tier = _candidate_tier(section)
    probability = _number_or_none(section.get("probability"))
    if probability is None:
        probability = _number_or_none(
            section.get("historical_estimation_probability")
        )
    basis = _mapping(section.get("probability_basis"))
    tier_basis = _mapping(section.get("strategy_tier_basis"))
    gate = _mapping(section.get("strategy_tier_gate"))
    if not gate:
        gate = _mapping(tier_basis.get("gate"))
    confidence = str(
        section.get("estimation_confidence") or ""
    ).strip()
    data_quality_risks = _string_tuple(
        section.get("data_quality_risks")
    )
    valid_years, _ = _tier_year_lists(basis)
    parts: list[str] = []
    if (
        confidence in {"低", "中"}
        or "MISSING_HISTORY_YEARS" in data_quality_risks
    ):
        history = (
            _tier_year_availability_text(valid_years)
            if valid_years
            else "可用历史年份不足"
        )
        parts.append(f"历史数据不足，{history}")
        if confidence:
            parts.append(f"估计可信度{confidence}")
    elif "LOW_MAPPING_CONFIDENCE" in data_quality_risks:
        parts.append("跨年专业组对应关系不够稳定")
    elif tier == "冲":
        parts.append("当前属于冲档，滑档风险相对更高")
    elif probability is None:
        parts.append("历史估计概率仅供参考，仍可能波动")
    if probability is not None:
        parts.append(
            f"历史估计概率{_whole_percent_text(probability)}，"
            "仍存在波动和滑档风险"
        )
    safe = _number_or_none(basis.get("safe_threshold"))
    if (
        tier == "稳"
        and probability is not None
        and safe is not None
        and probability >= safe
        and gate.get("safe_tier_eligible") is not True
    ):
        causes = "，且".join(
            _tier_blocking_causes(
                basis,
                gate,
                explains_safe_guard_basis=(
                    explains_safe_guard_basis
                ),
            )
        )
        parts.append(
            f"{causes}，不能进入保档或计入稳拿保底"
        )
    advisories = _candidate_advisory_messages(section)
    if advisories:
        rendered = "；".join(advisories[:6])
        if len(advisories) > 6:
            rendered += (
                f"；另有 {len(advisories) - 6} 条提醒未展开"
            )
        parts.append(f"专项提醒：{rendered}")
    return "；".join(parts) + "。"


def _candidate_fact_prefix(section_key: str) -> str:
    identity = section_key.removeprefix("candidate:")
    parts = [
        re.sub(r"[^0-9A-Za-z_-]+", "_", part).strip("_")
        for part in identity.split("|")
    ]
    parts = [part for part in parts if part]
    return "candidate." + ".".join(parts) if parts else "candidate"


def _candidate_label(section: Mapping[str, Any]) -> str:
    name = _candidate_university_name(section)
    group = _clean_major_group(section.get("major_group"))
    if name and group:
        return f"{name} {group}专业组"
    if name:
        return name
    return str(section.get("title") or "当前候选").strip()


def _clean_major_group(value: Any) -> str:
    group = str(value or "").strip()
    if not group:
        return ""
    for left, right in (("（", "）"), ("(", ")")):
        if group.startswith(left) and group.endswith(right):
            group = group[1:-1].strip()
            break
    return group


def _mentions_major_group(question: str, group: str) -> bool:
    clean = _clean_major_group(group)
    if not clean:
        return False
    escaped = re.escape(clean)
    return (
        re.search(
            rf"(?<![0-9A-Za-z]){escaped}\s*(?:专业)?组",
            question,
            re.IGNORECASE,
        )
        is not None
        or re.search(
            rf"(?<![0-9A-Za-z])[（(]\s*{escaped}\s*[）)]"
            r"\s*(?:专业)?组",
            question,
            re.IGNORECASE,
        )
        is not None
        or re.search(
            rf"专业组\s*(?:[（(]\s*{escaped}\s*[）)]|"
            rf"{escaped}(?![0-9A-Za-z]))",
            question,
            re.IGNORECASE,
        )
        is not None
    )


def _unknown_university_mentions(
    question: str,
    known_names: set[str],
) -> set[str]:
    text = question
    for name in sorted(known_names, key=len, reverse=True):
        text = text.replace(name, " ")
    text = re.sub(
        r"^(?:请问|请|我想知道|想知道|想了解|为什么|怎么|"
        r"如何|我该|应该|能不能|可以|关于|对于|说说|"
        r"解释一下|分析一下)+",
        "",
        text.strip(),
    )
    text = re.sub(r"^[和与及、，,\s]+", "", text)
    for generic in (
        "这所大学",
        "该大学",
        "哪所大学",
        "什么大学",
        "一所大学",
        "选大学",
        "读大学",
        "上大学",
        "考大学",
        "这所学院",
        "该学院",
        "哪所学院",
        "什么学院",
    ):
        text = text.replace(generic, " ")
    return set(_UNIVERSITY_PATTERN.findall(text))


def _university_mention_is_grounded(
    mention: str,
    source_texts: Sequence[str],
) -> bool:
    """允许高校名前带语气前缀，但要求命中的校名在原文边界出现。"""
    value = str(mention or "").strip()
    if not value:
        return True
    candidates = [
        value[index:]
        for index in range(max(0, len(value) - 3))
        if len(value[index:]) >= 4
        and value[index:].endswith(("大学", "学院"))
    ]
    for candidate in sorted(
        candidates,
        key=len,
        reverse=True,
    ):
        for source in source_texts:
            position = source.find(candidate)
            while position >= 0:
                preceding = (
                    source[position - 1]
                    if position > 0
                    else ""
                )
                if not preceding or not preceding.isalnum():
                    return True
                position = source.find(
                    candidate,
                    position + 1,
                )
    return False


def _unique_entries(
    entries: Sequence[dict[str, str]],
) -> list[dict[str, str]]:
    seen: set[str] = set()
    result: list[dict[str, str]] = []
    for entry in entries:
        candidate_ref = entry["candidate_ref"]
        if candidate_ref in seen:
            continue
        seen.add(candidate_ref)
        result.append(entry)
    return result


def _parse_plan_payload(payload: Any) -> ReportToolPlan:
    if not isinstance(payload, Mapping) or set(payload) != {
        "action",
        "tool_calls",
    }:
        raise ReportExplainUnavailable("MODEL_SCHEMA_FAILED")
    action = payload.get("action")
    raw_calls = payload.get("tool_calls")
    if (
        action not in {"CALL_TOOL", "READY_TO_ANSWER"}
        or not isinstance(raw_calls, Sequence)
        or isinstance(raw_calls, (str, bytes, bytearray))
    ):
        raise ReportExplainUnavailable("MODEL_SCHEMA_FAILED")
    calls: list[ReportToolCall] = []
    for raw in raw_calls:
        if not isinstance(raw, Mapping) or set(raw) != {
            "name",
            "arguments",
        }:
            raise ReportExplainUnavailable("MODEL_SCHEMA_FAILED")
        name = raw.get("name")
        arguments = raw.get("arguments")
        if (
            not isinstance(name, str)
            or not name.strip()
            or not isinstance(arguments, Mapping)
        ):
            raise ReportExplainUnavailable("MODEL_SCHEMA_FAILED")
        calls.append(
            ReportToolCall(
                name=name.strip(),
                arguments=dict(arguments),
            )
        )
    return ReportToolPlan(
        action=str(action),
        tool_calls=tuple(calls),
    )


def _parse_answer_payload(payload: Any) -> ReportAnswerDraft:
    required = {
        "status",
        "blocks",
        "limitations",
        "suggested_followups",
    }
    if not isinstance(payload, Mapping) or set(payload) != required:
        raise ReportExplainUnavailable("MODEL_SCHEMA_FAILED")
    status = payload.get("status")
    raw_blocks = payload.get("blocks")
    raw_limitations = payload.get("limitations")
    raw_followups = payload.get("suggested_followups")
    if (
        not isinstance(status, str)
        or not isinstance(raw_blocks, Sequence)
        or isinstance(raw_blocks, (str, bytes, bytearray))
        or not isinstance(raw_limitations, Sequence)
        or isinstance(raw_limitations, (str, bytes, bytearray))
        or not isinstance(raw_followups, Sequence)
        or isinstance(raw_followups, (str, bytes, bytearray))
    ):
        raise ReportExplainUnavailable("MODEL_SCHEMA_FAILED")
    blocks: list[ReportAnswerBlockDraft] = []
    for raw in raw_blocks:
        if not isinstance(raw, Mapping) or set(raw) != {
            "kind",
            "text",
        }:
            raise ReportExplainUnavailable("MODEL_SCHEMA_FAILED")
        kind = raw.get("kind")
        text = raw.get("text")
        if not isinstance(kind, str) or not isinstance(text, str):
            raise ReportExplainUnavailable("MODEL_SCHEMA_FAILED")
        blocks.append(
            ReportAnswerBlockDraft(kind=kind, text=text)
        )
    if any(not isinstance(item, str) for item in raw_limitations):
        raise ReportExplainUnavailable("MODEL_SCHEMA_FAILED")
    if any(not isinstance(item, str) for item in raw_followups):
        raise ReportExplainUnavailable("MODEL_SCHEMA_FAILED")
    return ReportAnswerDraft(
        status=status,
        blocks=tuple(blocks),
        limitations=tuple(str(item) for item in raw_limitations),
        suggested_followups=tuple(
            str(item) for item in raw_followups
        ),
    )


def _structured_payload(response: Any) -> Mapping[str, Any]:
    if not response.HasField("structured_output"):
        raise ReportExplainUnavailable("MODEL_SCHEMA_FAILED")
    return MessageToDict(
        response.structured_output,
        preserving_proto_field_name=True,
    )


def _grpc_error_reason(exc: grpc.aio.AioRpcError) -> str:
    reason = _grpc_status_reason(exc)
    details = exc.details() or ""
    identity = f"{reason} {details}".upper()
    if (
        reason == "CALL_IN_PROGRESS"
        or "CALL_IN_PROGRESS" in identity
    ):
        return "CALL_IN_PROGRESS"
    if (
        reason == "MODEL_CALLS_DISABLED"
        or "MODEL_CALLS_DISABLED" in identity
    ):
        return "MODEL_CALLS_DISABLED"
    if (
        reason in {
            "RECONCILIATION_REQUIRED",
            "PARTIAL_UNKNOWN",
        }
        or "RECONCILIATION_REQUIRED" in identity
        or "PARTIAL_UNKNOWN" in identity
    ):
        return "RECONCILIATION_REQUIRED"
    contract_reasons = {
        "ROLE_NOT_ALLOWED",
        "MODEL_NOT_ALLOWED",
        "PRICE_UNAVAILABLE",
        "PROMPT_TEMPLATE_NOT_ALLOWED",
        "RESPONSE_SCHEMA_NOT_ALLOWED",
        "REQUEST_INVALID",
        "REQUEST_LIMIT_EXCEEDED",
        "RELEASE_UNAVAILABLE",
        "RELEASE_REVOKED",
        "PROVIDER_SCHEMA_UNSUPPORTED",
    }
    if (
        reason in contract_reasons
        or any(code in identity for code in contract_reasons)
        or "PROMPT TEMPLATE" in identity
    ):
        return "MODEL_CONTRACT_UNAVAILABLE"
    if (
        reason in {"BUDGET_EXCEEDED", "BUDGET_OVERRUN"}
        or "BUDGET_EXCEEDED" in identity
        or "BUDGET_OVERRUN" in identity
    ):
        return "MODEL_BUDGET_EXHAUSTED"
    if (
        reason == "SCHEMA_VALIDATION_FAILED"
        or "SCHEMA_VALIDATION_FAILED" in identity
    ):
        return "MODEL_SCHEMA_FAILED"
    if (
        reason == "SENSITIVE_DATA_NOT_ALLOWED"
        or "SENSITIVE_DATA_NOT_ALLOWED" in identity
    ):
        return "SENSITIVE_DATA_NOT_ALLOWED"
    if (
        reason == "PROVIDER_TIMEOUT"
        or "PROVIDER_TIMEOUT" in identity
        or exc.code() == grpc.StatusCode.DEADLINE_EXCEEDED
    ):
        return "MODEL_TIMEOUT"
    if (
        reason == "PROVIDER_RATE_LIMITED"
        or "PROVIDER_RATE_LIMITED" in identity
        or exc.code() == grpc.StatusCode.RESOURCE_EXHAUSTED
    ):
        return "MODEL_RATE_LIMITED"
    return "MODEL_UNAVAILABLE"


def _grpc_status_reason(exc: grpc.aio.AioRpcError) -> str:
    try:
        metadata = dict(exc.trailing_metadata() or ())
    except (AttributeError, TypeError, ValueError):
        return ""
    raw = metadata.get("grpc-status-details-bin")
    if not isinstance(raw, (bytes, bytearray, memoryview)):
        return ""
    try:
        status = status_pb2.Status.FromString(bytes(raw))
    except (DecodeError, TypeError, ValueError):
        return ""
    for detail in status.details:
        info = error_details_pb2.ErrorInfo()
        try:
            unpacked = detail.Unpack(info)
        except (DecodeError, TypeError, ValueError):
            continue
        if unpacked and info.reason.strip():
            return info.reason.strip()
    return ""


def _include_required_policy_calls(
    calls: tuple[ReportToolCall, ...],
    *,
    question: str,
    resolution: CandidateResolution,
    candidate_bundle_used: bool,
    policy_search_attempted: bool,
    used_calls: int,
) -> tuple[ReportToolCall, ...]:
    """政策问题不得由模型是否调用检索来决定是否检索。"""
    if (
        resolution.status != "RESOLVED"
        or not question_requires_policy_evidence(question)
    ):
        return calls
    names = {call.name for call in calls}
    required: list[ReportToolCall] = []
    if (
        not policy_search_attempted
        and POLICY_SEARCH_TOOL_NAME not in names
    ):
        required.append(
            ReportToolCall(
                name=POLICY_SEARCH_TOOL_NAME,
                arguments={
                    "query_text": question.strip()[:500],
                },
            )
        )
    if (
        not candidate_bundle_used
        and CANDIDATE_TOOL_NAME not in names
    ):
        required.append(
            ReportToolCall(
                name=CANDIDATE_TOOL_NAME,
                arguments={
                    "candidate_ref": resolution.candidate_ref,
                },
            )
        )
    if not required:
        return calls
    limit = min(
        MAX_TOOL_CALLS_PER_ROUND,
        MAX_TOOL_CALLS - used_calls,
    )
    if limit <= 0:
        return calls
    core = tuple(
        call
        for call in calls
        if call.name in {
            POLICY_SEARCH_TOOL_NAME,
            CANDIDATE_TOOL_NAME,
        }
    )
    other = tuple(
        call
        for call in calls
        if call.name not in {
            POLICY_SEARCH_TOOL_NAME,
            CANDIDATE_TOOL_NAME,
        }
    )
    selected = (*required, *core, *other)
    return selected[:limit]


def _policy_tool_progress(
    state: _GraphState,
) -> tuple[bool, bool, int]:
    return (
        bool(state.get("candidate_bundle_used", False)),
        bool(state.get("policy_search_attempted", False)),
        int(state.get("tool_calls_used", 0)),
    )


def _forced_policy_calls_for_state(
    state: _GraphState,
    *,
    question: str,
    resolution: CandidateResolution,
) -> tuple[ReportToolCall, ...]:
    candidate_bundle_used, policy_search_attempted, used_calls = (
        _policy_tool_progress(state)
    )
    return _include_required_policy_calls(
        (),
        question=question,
        resolution=resolution,
        candidate_bundle_used=candidate_bundle_used,
        policy_search_attempted=policy_search_attempted,
        used_calls=used_calls,
    )


def _policy_trace_status(
    outcome: _PolicySearchOutcome,
) -> tuple[str, str]:
    if outcome.status == "FOUND":
        return "OK", ""
    if outcome.status == "NO_EVIDENCE":
        return "NO_EVIDENCE", "NO_EVIDENCE"
    if outcome.status == "SCOPE_MISMATCH":
        return "REJECTED", outcome.failure_reason or "SCOPE_MISMATCH"
    return (
        "ERROR",
        outcome.failure_reason or "POLICY_RETRIEVAL_UNAVAILABLE",
    )


def _validate_plan(
    plan: ReportToolPlan,
    *,
    used_calls: int,
    seen_calls: tuple[str, ...],
    resolution: CandidateResolution,
    allowed_tool_names: frozenset[str] = frozenset(
        ALLOWED_TOOL_NAMES
    ),
) -> tuple[ReportToolCall, ...]:
    if not isinstance(plan.action, str) or plan.action not in {
        "CALL_TOOL",
        "READY_TO_ANSWER",
    }:
        raise ReportExplainRejected("TOOL_PLAN_INVALID")
    try:
        calls = tuple(plan.tool_calls)
    except TypeError as exc:
        raise ReportExplainRejected("TOOL_PLAN_INVALID") from exc
    if plan.action == "READY_TO_ANSWER":
        if calls:
            raise ReportExplainRejected("TOOL_PLAN_INVALID")
        return ()
    if not calls:
        raise ReportExplainRejected("TOOL_PLAN_INVALID")
    if len(calls) > MAX_TOOL_CALLS_PER_ROUND:
        raise ReportExplainRejected("TOOL_CALL_LIMIT_EXCEEDED")
    if used_calls + len(calls) > MAX_TOOL_CALLS:
        raise ReportExplainRejected("TOOL_CALL_LIMIT_EXCEEDED")
    seen = set(seen_calls)
    for call in calls:
        if not isinstance(call, ReportToolCall):
            raise ReportExplainRejected("TOOL_PLAN_INVALID")
        if call.name not in allowed_tool_names:
            raise ReportExplainRejected("TOOL_NOT_ALLOWED")
        if not isinstance(call.arguments, Mapping):
            raise ReportExplainRejected("TOOL_ARGUMENTS_INVALID")
        if call.name == OVERVIEW_TOOL_NAME:
            if set(call.arguments) - {"focus"}:
                raise ReportExplainRejected("TOOL_ARGUMENTS_INVALID")
            focus = call.arguments.get("focus", "GENERAL")
            if (
                not isinstance(focus, str)
                or focus not in ALLOWED_TOOL_FOCUSES
            ):
                raise ReportExplainRejected(
                    "TOOL_ARGUMENTS_INVALID"
                )
        elif call.name == CANDIDATE_TOOL_NAME:
            if resolution.status != "RESOLVED":
                raise ReportExplainRejected(
                    "CANDIDATE_NOT_RESOLVED"
                )
            if set(call.arguments) != {"candidate_ref"}:
                raise ReportExplainRejected("TOOL_ARGUMENTS_INVALID")
            candidate_ref = call.arguments.get("candidate_ref")
            if not isinstance(candidate_ref, str) or not candidate_ref.strip():
                raise ReportExplainRejected("TOOL_ARGUMENTS_INVALID")
            if candidate_ref.strip() != resolution.candidate_ref:
                raise ReportExplainRejected("CANDIDATE_REF_MISMATCH")
        elif call.name == POLICY_SEARCH_TOOL_NAME:
            if resolution.status != "RESOLVED":
                raise ReportExplainRejected(
                    "CANDIDATE_NOT_RESOLVED"
                )
            if set(call.arguments) != {"query_text"}:
                raise ReportExplainRejected("TOOL_ARGUMENTS_INVALID")
            query_text = call.arguments.get("query_text")
            if (
                not isinstance(query_text, str)
                or not query_text.strip()
                or len(query_text.strip()) > 500
            ):
                raise ReportExplainRejected("TOOL_ARGUMENTS_INVALID")
        elif call.name == EVIDENCE_DETAIL_TOOL_NAME:
            if set(call.arguments) != {"evidence_ids"}:
                raise ReportExplainRejected("TOOL_ARGUMENTS_INVALID")
            raw_ids = call.arguments.get("evidence_ids")
            if (
                not isinstance(raw_ids, Sequence)
                or isinstance(raw_ids, (str, bytes, bytearray))
                or not 1 <= len(raw_ids) <= MAX_EVIDENCE_DETAIL
            ):
                raise ReportExplainRejected("TOOL_ARGUMENTS_INVALID")
            evidence_ids: set[str] = set()
            for raw in raw_ids:
                if (
                    not isinstance(raw, str)
                    or not raw.strip()
                    or len(raw.strip()) > 200
                ):
                    raise ReportExplainRejected(
                        "TOOL_ARGUMENTS_INVALID"
                    )
                evidence_id = raw.strip()
                if evidence_id in evidence_ids:
                    raise ReportExplainRejected(
                        "TOOL_ARGUMENTS_INVALID"
                    )
                evidence_ids.add(evidence_id)
        else:
            raise ReportExplainRejected("TOOL_NOT_ALLOWED")
        canonical = _canonical_tool_call(call)
        if canonical in seen:
            raise ReportExplainRejected("DUPLICATE_TOOL_CALL")
        seen.add(canonical)
    return calls


def _trace_candidate_ref(resolution: CandidateResolution) -> str:
    return (
        resolution.candidate_ref
        if resolution.status == "RESOLVED"
        else ""
    )


def _trace_tool_name(value: Any) -> str:
    text = str(value or "").strip()
    return text if text in ALLOWED_TOOL_NAMES else "UNKNOWN_TOOL"


def _elapsed_ms(started: float) -> int:
    return max(0, int(round((perf_counter() - started) * 1000)))


def _trace_evidence_ids(
    bundle: ReportFactBundle | None,
) -> tuple[str, ...]:
    if bundle is None:
        return ()
    evidence_ids: list[str] = []
    for citation in bundle.citations:
        evidence_id = str(citation.evidence_id or "").strip()
        if (
            not evidence_id
            or evidence_id in evidence_ids
        ):
            continue
        evidence_ids.append(evidence_id)
        if len(evidence_ids) >= _TOOL_TRACE_EVIDENCE_LIMIT:
            break
    return tuple(evidence_ids)


def _rejected_plan_traces(
    plan: ReportToolPlan | None,
    resolution: CandidateResolution,
    reason: str,
    *,
    decision_round: int = 0,
) -> tuple[ReportToolTrace, ...]:
    if plan is None:
        return ()
    try:
        calls = tuple(plan.tool_calls)
    except TypeError:
        return ()
    candidate_ref = _trace_candidate_ref(resolution)
    traces: list[ReportToolTrace] = []
    for call in calls[: MAX_TOOL_CALLS + 1]:
        if not isinstance(call, ReportToolCall):
            continue
        traces.append(
            ReportToolTrace(
                tool_name=_trace_tool_name(call.name),
                candidate_ref=candidate_ref,
                status="REJECTED",
                duration_ms=0,
                evidence_ids=(),
                error_code=reason,
                arguments=dict(call.arguments),
                decision_round=decision_round,
                action="PLAN_REJECTED",
                actor="MODEL_PLANNER",
                query_origin=(
                    "MODEL_REWRITE"
                    if call.name == POLICY_SEARCH_TOOL_NAME
                    else ""
                ),
            )
        )
    return tuple(traces)


def _canonical_tool_call(call: ReportToolCall) -> str:
    arguments = dict(call.arguments)
    if call.name == OVERVIEW_TOOL_NAME:
        arguments["focus"] = arguments.get("focus", "GENERAL")
    elif call.name == POLICY_SEARCH_TOOL_NAME:
        # 报告解释中的政策检索始终由服务端绑定原始问题；模型改写
        # query_text 不会改变实际检索，因此统一视为同一个调用。
        arguments = {"query_text": "<bound-question>"}
    try:
        return json.dumps(
            {"name": call.name, "arguments": arguments},
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        )
    except (TypeError, ValueError) as exc:
        raise ReportExplainRejected("TOOL_ARGUMENTS_INVALID") from exc


def _valid_bound_policy_search_call(
    call: Any,
) -> bool:
    if (
        not isinstance(call, ReportToolCall)
        or call.name != POLICY_SEARCH_TOOL_NAME
        or not isinstance(call.arguments, Mapping)
        or set(call.arguments) != {"query_text"}
    ):
        return False
    query_text = call.arguments.get("query_text")
    return (
        isinstance(query_text, str)
        and bool(query_text.strip())
        and len(query_text.strip()) <= 500
    )


def _strip_satisfied_policy_search_call(
    plan: ReportToolPlan | None,
    *,
    policy_presearch_completed: bool,
) -> tuple[
    ReportToolPlan | None,
    tuple[ReportToolCall, ...],
]:
    """剥离模型重复请求的一次系统预检索，其余调用保持原校验语义。"""
    if (
        not policy_presearch_completed
        or not isinstance(plan, ReportToolPlan)
        or plan.action != "CALL_TOOL"
    ):
        return plan, ()
    try:
        calls = tuple(plan.tool_calls)
    except TypeError:
        return plan, ()
    ignored: ReportToolCall | None = None
    remaining: list[ReportToolCall] = []
    for call in calls:
        if (
            ignored is None
            and _valid_bound_policy_search_call(call)
        ):
            ignored = call
            continue
        remaining.append(call)
    if ignored is None:
        return plan, ()
    return (
        ReportToolPlan(
            action=(
                "CALL_TOOL"
                if remaining
                else "READY_TO_ANSWER"
            ),
            tool_calls=tuple(remaining),
        ),
        (ignored,),
    )


def _has_unnegated_policy_claim(
    text: str,
    pattern: re.Pattern[str],
) -> bool:
    for match in pattern.finditer(text):
        prefix = text[max(0, match.start() - 8):match.start()]
        if _POLICY_CLASSIFICATION_NEGATION_PATTERN.search(prefix):
            continue
        return True
    return False


def _validate_policy_model_claims(
    *,
    raw_fragments: Sequence[str],
    used_fact_ids: Sequence[str],
    fact_bundle: ReportFactBundle | None,
    major_catalog: MajorCatalogSnapshot | None = None,
) -> None:
    fact_map = fact_bundle.fact_map if fact_bundle is not None else {}
    citation_map = (
        fact_bundle.citation_map if fact_bundle is not None else {}
    )
    candidate_major_names = (
        fact_bundle.candidate_major_names
        if fact_bundle is not None
        else ()
    )
    known_school_names = (
        fact_bundle.forbidden_names if fact_bundle is not None else ()
    )
    residual = "\n".join(
        text.strip() for text in raw_fragments if text.strip()
    )
    policy_evidence_ids: list[str] = []
    for fact_id in used_fact_ids:
        if not fact_id.startswith("policy.evidence."):
            continue
        fact = fact_map.get(fact_id)
        if fact is None:
            continue
        for evidence_id in fact.evidence_ids:
            if evidence_id not in policy_evidence_ids:
                policy_evidence_ids.append(evidence_id)
    excerpts = [
        str(citation_map[evidence_id].excerpt or "")
        for evidence_id in policy_evidence_ids
        if evidence_id in citation_map
    ]
    policy_source_texts = list(excerpts)
    for fact_id in used_fact_ids:
        fact = fact_map.get(fact_id)
        if (
            fact is not None
            and fact.fact_id.startswith("policy.evidence.")
            and fact.text
        ):
            policy_source_texts.append(str(fact.text))
    if any(
        _POLICY_PROMPT_INJECTION_PATTERN.search(excerpt)
        for excerpt in policy_source_texts
    ):
        raise ReportExplainRejected(
            "MODEL_OUTPUT_POLICY_INJECTION"
        )
    if not residual:
        return
    classifications = [
        _policy_clause_classification(source_text)
        for source_text in policy_source_texts
    ]
    has_hard = any(hard for hard, _ in classifications)
    has_advisory = any(advisory for _, advisory in classifications)
    if (
        _POLICY_NO_RESTRICTION_PATTERN.search(residual)
        and not (
            _POLICY_NO_HARD_RESTRICTION_PATTERN.search(residual)
            and has_advisory
            and not has_hard
        )
    ):
        raise ReportExplainRejected(
            "MODEL_OUTPUT_NO_RESTRICTION"
        )
    if (
        _PERSONAL_ELIGIBILITY_ASSERTION_PATTERN.search(residual)
        or _POLICY_ELIGIBILITY_STATUS_PATTERN.search(residual)
    ):
        raise ReportExplainRejected(
            "MODEL_OUTPUT_ELIGIBILITY_CLAIM"
        )
    unknown_universities = _unknown_university_mentions(
        residual,
        {
            str(name).strip()
            for name in known_school_names
            if str(name).strip()
        },
    )
    if unknown_universities:
        source_texts = list(policy_source_texts)
        for evidence_id in policy_evidence_ids:
            citation = citation_map.get(evidence_id)
            if citation is not None:
                source_texts.extend((
                    str(citation.label or ""),
                    str(citation.excerpt or ""),
                ))
        for fact_id in used_fact_ids:
            fact = fact_map.get(fact_id)
            if fact is not None:
                source_texts.append(str(fact.text or ""))
        source_text = "\n".join(source_texts)
        unknown_universities = {
            name
            for name in unknown_universities
            if not _university_mention_is_grounded(
                name,
                (source_text,),
            )
        }
    if unknown_universities:
        raise ReportExplainRejected(
            "MODEL_OUTPUT_POLICY_SCHOOL_EXPANSION"
        )
    if (
        _has_unnegated_policy_claim(
            residual,
            _POLICY_HARD_CLAIM_PATTERN,
        )
        and not has_hard
    ) or (
        _has_unnegated_policy_claim(
            residual,
            _POLICY_ADVISORY_CLAIM_PATTERN,
        )
        and not has_advisory
    ):
        raise ReportExplainRejected(
            "MODEL_OUTPUT_POLICY_CLASSIFICATION"
        )
    scope_validation = validate_policy_scope(
        answer_text=residual,
        bound_source_texts=policy_source_texts,
        candidate_major_names=candidate_major_names,
        major_catalog=major_catalog,
    )
    if not scope_validation.allowed:
        raise ReportExplainRejected(
            scope_validation.reason
            or "MODEL_OUTPUT_POLICY_SCOPE_EXPANSION"
        )


def _normalized_fact_binding_text(
    value: str,
) -> tuple[str, tuple[int, ...]]:
    normalized: list[str] = []
    offsets: list[int] = []
    for index, character in enumerate(str(value or "")):
        folded = unicodedata.normalize(
            "NFKC",
            character,
        ).casefold()
        for item in folded:
            if item.isalnum() or item in ".%":
                normalized.append(item)
                offsets.append(index)
    return "".join(normalized), tuple(offsets)


def _strip_fact_binding_left_fillers(value: str) -> str:
    end = len(value)
    while (
        end > 0
        and value[end - 1] in _FACT_BINDING_BOUNDARY_FILLERS
    ):
        end -= 1
    return value[:end]


def _strip_fact_binding_right_fillers(value: str) -> str:
    start = 0
    while (
        start < len(value)
        and value[start] in _FACT_BINDING_BOUNDARY_FILLERS
    ):
        start += 1
    return value[start:]


def _common_suffix_length(left: str, right: str) -> int:
    length = min(len(left), len(right))
    matched = 0
    while (
        matched < length
        and left[-1 - matched] == right[-1 - matched]
    ):
        matched += 1
    return matched


def _common_prefix_length(left: str, right: str) -> int:
    length = min(len(left), len(right))
    matched = 0
    while (
        matched < length
        and left[matched] == right[matched]
    ):
        matched += 1
    return matched


def _fact_binding_token_positions(
    text: str,
    token: str,
) -> tuple[int, ...]:
    if not token:
        return ()
    positions: list[int] = []
    cursor = 0
    while True:
        position = text.find(token, cursor)
        if position < 0:
            break
        end = position + len(token)
        left_boundary_ok = not (
            token[0].isdigit()
            and position > 0
            and text[position - 1].isdigit()
        )
        right_boundary_ok = not (
            token[-1].isdigit()
            and end < len(text)
            and text[end].isdigit()
        )
        if left_boundary_ok and right_boundary_ok:
            positions.append(position)
        cursor = position + 1
    return tuple(positions)


def _unique_fact_for_direct_digit(
    *,
    segment: str,
    digit_match: re.Match[str],
    facts: Sequence[
        tuple[str, ReportOverviewFact, str]
    ],
) -> str:
    model_normalized, offsets = (
        _normalized_fact_binding_text(segment)
    )
    normalized_indexes = [
        index
        for index, offset in enumerate(offsets)
        if digit_match.start() <= offset < digit_match.end()
    ]
    if not normalized_indexes:
        return ""
    model_start = min(normalized_indexes)
    model_end = max(normalized_indexes) + 1
    token = model_normalized[model_start:model_end]
    if not token or not _DIGIT.search(token):
        return ""
    left_model = _strip_fact_binding_left_fillers(
        model_normalized[
            max(
                0,
                model_start - _FACT_BINDING_CONTEXT_WINDOW,
            ):model_start
        ]
    )
    right_model = _strip_fact_binding_right_fillers(
        model_normalized[
            model_end:min(
                len(model_normalized),
                model_end + _FACT_BINDING_CONTEXT_WINDOW,
            )
        ]
    )
    scored: list[tuple[int, str]] = []
    for fact_id, _fact, fact_normalized in facts:
        best_context = 0
        for position in _fact_binding_token_positions(
            fact_normalized,
            token,
        ):
            fact_left = _strip_fact_binding_left_fillers(
                fact_normalized[
                    max(
                        0,
                        position
                        - _FACT_BINDING_CONTEXT_WINDOW,
                    ):position
                ]
            )
            fact_right = _strip_fact_binding_right_fillers(
                fact_normalized[
                    position + len(token):min(
                        len(fact_normalized),
                        position
                        + len(token)
                        + _FACT_BINDING_CONTEXT_WINDOW,
                    )
                ]
            )
            context = (
                _common_suffix_length(
                    left_model,
                    fact_left,
                )
                + _common_prefix_length(
                    right_model,
                    fact_right,
                )
            )
            best_context = max(best_context, context)
        if best_context >= _FACT_BINDING_MIN_CONTEXT:
            scored.append((best_context, fact_id))
    if not scored:
        matching_fact_ids = [
            fact_id
            for fact_id, _fact, fact_normalized in facts
            if _fact_binding_token_positions(
                fact_normalized,
                token,
            )
        ]
        if (
            len(matching_fact_ids) == 1
            and (
                len(token) >= 3
                or "%" in token
                or "." in token
            )
        ):
            return matching_fact_ids[0]
        return ""
    scored.sort(key=lambda item: (-item[0], item[1]))
    best_context, best_fact_id = scored[0]
    if (
        len(scored) > 1
        and best_context - scored[1][0]
        < _FACT_BINDING_CONTEXT_MARGIN
    ):
        return ""
    return best_fact_id


def _direct_digit_binding_token(
    *,
    segment: str,
    digit_match: re.Match[str],
) -> str:
    model_normalized, offsets = (
        _normalized_fact_binding_text(segment)
    )
    normalized_indexes = [
        index
        for index, offset in enumerate(offsets)
        if digit_match.start() <= offset < digit_match.end()
    ]
    if not normalized_indexes:
        return ""
    model_start = min(normalized_indexes)
    model_end = max(normalized_indexes) + 1
    token = model_normalized[model_start:model_end]
    return token if token and _DIGIT.search(token) else ""


def _direct_digits_grounded_in_referenced_facts(
    text: str,
    referenced_fact_texts: Sequence[str],
) -> bool:
    normalized_facts = tuple(
        unicodedata.normalize(
            "NFKC",
            fact_text,
        ).casefold()
        for fact_text in referenced_fact_texts
        if fact_text
    )
    if not normalized_facts:
        return False
    residual = _without_fact_markers(text)
    for digit_match in _DIRECT_DIGIT_FRAGMENT.finditer(
        residual
    ):
        token = _direct_digit_binding_token(
            segment=residual,
            digit_match=digit_match,
        )
        if not token or not any(
            _fact_binding_token_positions(
                normalized_fact,
                token,
            )
            for normalized_fact in normalized_facts
        ):
            return False
    return True


def _strip_policy_model_fact_lead_in(text: str) -> str:
    cleaned = str(text or "").strip()
    while cleaned:
        next_value = _POLICY_MODEL_FACT_LEAD_IN_PATTERN.sub(
            "",
            cleaned,
            count=1,
        ).strip()
        if next_value == cleaned:
            break
        cleaned = next_value
    for pattern in (
        _POLICY_BASIS_LABEL_PATTERN,
        _POLICY_CLASSIFICATION_LABEL_PATTERN,
    ):
        cleaned = pattern.sub("", cleaned).strip()
    return cleaned.lstrip("，,。；;：: ")


def _policy_text_grounded_in_facts(
    text: str,
    facts: Sequence[ReportOverviewFact],
) -> bool:
    cleaned = _strip_policy_model_fact_lead_in(text)
    normalized = _normalized_fact_binding_text(cleaned)[0]
    if len(normalized) < 4:
        return False
    return any(
        normalized
        in _normalized_fact_binding_text(fact.text)[0]
        or _policy_fact_model_match_score(
            cleaned,
            fact.text,
        )
        >= 0.88
        for fact in facts
    )


def _policy_focused_literal(
    raw: str,
    facts: Sequence[ReportOverviewFact],
) -> str:
    visible = _without_fact_markers(raw).strip().lstrip(
        "，,。；;：: "
    )
    normalized = _normalized_fact_binding_text(visible)[0]
    if normalized and any(
        normalized
        in _normalized_fact_binding_text(fact.text)[0]
        for fact in facts
    ):
        return visible
    return _strip_policy_model_fact_lead_in(visible)


def _policy_embedded_placeholder_value(
    *,
    text: str,
    match: re.Match[str],
    fact: ReportOverviewFact,
) -> str:
    before = text[:match.start()]
    after = text[match.end():]
    if not (
        _POLICY_EMBEDDED_PLACEHOLDER_BEFORE_PATTERN.search(before)
        and _POLICY_EMBEDDED_PLACEHOLDER_AFTER_PATTERN.match(after)
    ):
        return ""
    before_normalized, _ = (
        _normalized_fact_binding_text(before)
    )
    fact_normalized, offsets = (
        _normalized_fact_binding_text(fact.text)
    )
    if not before_normalized or not fact_normalized:
        return ""
    for length in range(
        len(before_normalized),
        min(len(before_normalized), 4) - 1,
        -1,
    ):
        suffix = before_normalized[-length:]
        positions = [
            index
            for index in range(
                len(fact_normalized) - length + 1
            )
            if fact_normalized.startswith(
                suffix,
                index,
            )
        ]
        if len(positions) != 1:
            continue
        normalized_end = positions[0] + length
        if normalized_end >= len(offsets):
            return ""
        tail = fact.text[offsets[normalized_end]:]
        value = re.match(r"\s*([0-9]+(?:\.[0-9]+)?)", tail)
        return value.group(1) if value else ""
    return ""


def _bind_report_answer_block(
    block: ReportAnswerBlockDraft,
    *,
    facts: Sequence[
        tuple[str, ReportOverviewFact, str]
    ],
) -> ReportAnswerBlockDraft | None:
    silent_ids = tuple(dict.fromkeys(
        _FACT_SILENT_REF.findall(block.text)
    ))
    if silent_ids:
        referenced_texts = tuple(
            fact.text
            for fact_id, fact, _normalized in facts
            if fact_id in silent_ids
        )
        if _direct_digits_grounded_in_referenced_facts(
            block.text,
            referenced_texts,
        ):
            return block
    placeholder_matches = list(
        _FACT_PLACEHOLDER.finditer(block.text)
    )
    explicit_fact_ids = tuple(dict.fromkeys(
        match.group(1)
        for match in placeholder_matches
    ))
    explicit_fact_ids = tuple(
        fact_id
        for fact_id in explicit_fact_ids
        if any(
            candidate_id == fact_id
            for candidate_id, _fact, _normalized in facts
        )
    )

    def bind_direct_digit(
        *,
        segment: str,
        digit_match: re.Match[str],
    ) -> str:
        fact_id = _unique_fact_for_direct_digit(
            segment=segment,
            digit_match=digit_match,
            facts=facts,
        )
        if fact_id or not explicit_fact_ids:
            return fact_id
        token = _direct_digit_binding_token(
            segment=segment,
            digit_match=digit_match,
        )
        if not token:
            return ""
        matching_explicit_ids = [
            fact_id
            for fact_id, _fact, normalized in facts
            if (
                fact_id in explicit_fact_ids
                and _fact_binding_token_positions(
                    normalized,
                    token,
                )
            )
        ]
        return (
            matching_explicit_ids[0]
            if len(matching_explicit_ids) == 1
            else ""
        )

    events: list[tuple[int, str]] = []
    has_direct_digits = False
    cursor = 0
    for placeholder_match in placeholder_matches:
        segment = block.text[cursor:placeholder_match.start()]
        for digit_match in _DIRECT_DIGIT_FRAGMENT.finditer(
            segment
        ):
            has_direct_digits = True
            fact_id = bind_direct_digit(
                segment=segment,
                digit_match=digit_match,
            )
            if not fact_id:
                return None
            events.append((
                cursor + digit_match.start(),
                fact_id,
            ))
        events.append((
            placeholder_match.start(),
            placeholder_match.group(1),
        ))
        cursor = placeholder_match.end()
    tail = block.text[cursor:]
    for digit_match in _DIRECT_DIGIT_FRAGMENT.finditer(tail):
        has_direct_digits = True
        fact_id = bind_direct_digit(
            segment=tail,
            digit_match=digit_match,
        )
        if not fact_id:
            return None
        events.append((cursor + digit_match.start(), fact_id))
    if not has_direct_digits:
        return block
    ordered_ids: list[str] = []
    for _position, fact_id in sorted(
        events,
        key=lambda item: item[0],
    ):
        if fact_id not in ordered_ids:
            ordered_ids.append(fact_id)
    if not ordered_ids:
        return None
    return ReportAnswerBlockDraft(
        kind=block.kind,
        text="；".join(
            f"[[fact:{fact_id}]]"
            for fact_id in ordered_ids
        ),
    )


def _policy_fact_id_for_model_block(
    text: str,
    policy_facts: Sequence[ReportOverviewFact],
) -> str:
    candidate_text = _strip_policy_model_fact_lead_in(text)
    if len(_normalized_policy_model_text(candidate_text)) < 16:
        return ""
    scored = sorted(
        (
            (
                _policy_fact_model_match_score(
                    candidate_text,
                    fact.text,
                ),
                fact.fact_id,
            )
            for fact in policy_facts
        ),
        key=lambda item: (-item[0], item[1]),
    )
    if not scored:
        return ""
    best_score, best_fact_id = scored[0]
    second_score = scored[1][0] if len(scored) > 1 else 0.0
    if best_score < _POLICY_FACT_BINDING_THRESHOLD:
        return ""
    if (
        len(scored) > 1
        and best_score - second_score < _POLICY_FACT_BINDING_MARGIN
    ):
        return ""
    return best_fact_id


def _policy_summary_context_year_fact_ids(
    text: str,
    policy_facts: Sequence[ReportOverviewFact],
) -> tuple[str, ...]:
    """识别政策摘要中“某年招生章程”的上下文年份。"""
    visible = _without_fact_markers(text)
    if "招生章程" not in visible or not policy_facts:
        return ()
    fragments = tuple(dict.fromkeys(
        match.group(0)
        for match in _DIRECT_DIGIT_FRAGMENT.finditer(visible)
    ))
    if not fragments or any(
        _POLICY_SUMMARY_YEAR_FRAGMENT.fullmatch(fragment)
        is None
        for fragment in fragments
    ):
        return ()
    matching_ids = {
        fact.fact_id for fact in policy_facts
    }
    normalized_facts = {
        fact.fact_id: unicodedata.normalize(
            "NFKC",
            fact.text,
        ).casefold()
        for fact in policy_facts
    }
    for fragment in fragments:
        normalized_fragment = unicodedata.normalize(
            "NFKC",
            fragment,
        ).casefold()
        matching_ids &= {
            fact.fact_id
            for fact in policy_facts
            if normalized_fragment
            in normalized_facts[fact.fact_id]
        }
        if not matching_ids:
            return ()
    return tuple(
        fact.fact_id
        for fact in policy_facts
        if fact.fact_id in matching_ids
    )


def _bind_policy_model_fact_blocks(
    *,
    draft: ReportAnswerDraft,
    fact_bundle: ReportFactBundle | None,
) -> ReportAnswerDraft:
    """把模型聚焦复述的政策文本绑定为隐藏事实引用。

    若模型文本能够由所引政策事实支持，则在 ``FACT`` 和 ``SUMMARY`` 块中
    保留聚焦文本，并用 ``[[ref:fact_id]]`` 附加引用与证据身份，不回填整段
    长条款；只有无法保留受支持的聚焦文本时才退回完整事实占位符。仅有
    “依据：引用”的空事实块会合并进前一条摘要，避免重复展示。
    """
    if fact_bundle is None:
        return draft
    policy_facts = tuple(
        fact
        for fact in fact_bundle.facts
        if fact.fact_id.startswith("policy.evidence.")
    )
    if not policy_facts:
        return draft
    policy_fact_map = {
        fact.fact_id: fact for fact in policy_facts
    }
    assigned: set[str] = set()
    seen_literal_texts: set[str] = set()
    blocks: list[ReportAnswerBlockDraft] = []
    changed = False

    def silent_refs(fact_ids: Sequence[str]) -> str:
        return "".join(
            f"[[ref:{fact_id}]]"
            for fact_id in dict.fromkeys(fact_ids)
        )

    def merge_into_previous_summary(
        fact_ids: Sequence[str],
        facts: Sequence[ReportOverviewFact],
    ) -> bool:
        nonlocal changed
        if not blocks or blocks[-1].kind != "SUMMARY":
            return False
        previous = blocks[-1]
        previous_visible = _without_fact_markers(previous.text)
        if not _policy_text_grounded_in_facts(
            previous_visible,
            facts,
        ):
            return False
        existing = set(
            _FACT_PLACEHOLDER.findall(previous.text)
        ) | set(
            _FACT_SILENT_REF.findall(previous.text)
        )
        missing = [
            fact_id
            for fact_id in dict.fromkeys(fact_ids)
            if fact_id not in existing
        ]
        if missing:
            blocks[-1] = ReportAnswerBlockDraft(
                kind=previous.kind,
                text=previous.text + silent_refs(missing),
            )
            changed = True
        return True

    for block in draft.blocks:
        explicit_policy_ids = [
            fact_id
            for fact_id in _FACT_PLACEHOLDER.findall(block.text)
            if fact_id in policy_fact_map
        ]
        if explicit_policy_ids:
            for fact_id in explicit_policy_ids:
                assigned.add(fact_id)
            placeholders = list(
                _FACT_PLACEHOLDER.finditer(block.text)
            )
            inline_values: dict[int, str] = {}
            if placeholders and all(
                match.group(1) in policy_fact_map
                for match in placeholders
            ):
                for match in placeholders:
                    value = (
                        _policy_embedded_placeholder_value(
                            text=block.text,
                            match=match,
                            fact=policy_fact_map[
                                match.group(1)
                            ],
                        )
                    )
                    if not value:
                        inline_values.clear()
                        break
                    inline_values[match.start()] = value
            if inline_values and len(inline_values) == len(
                placeholders
            ):
                inline_text = block.text
                for match in reversed(placeholders):
                    inline_text = (
                        inline_text[:match.start()]
                        + inline_values[match.start()]
                        + inline_text[match.end():]
                    )
                inline_text = re.sub(
                    r"(?<=[\u4e00-\u9fff])\s+(?=[0-9])",
                    "",
                    inline_text,
                )
                inline_text = re.sub(
                    r"(?<=[0-9])\s+(?=[\u4e00-\u9fff%％])",
                    "",
                    inline_text,
                )
                focused = inline_text + silent_refs(
                    explicit_policy_ids
                )
                if focused != block.text:
                    changed = True
                blocks.append(
                    ReportAnswerBlockDraft(
                        kind=block.kind,
                        text=focused,
                    )
                )
                continue
            residual_raw = _FACT_PLACEHOLDER.sub(
                "",
                block.text,
            ).strip()
            explicit_facts = [
                policy_fact_map[fact_id]
                for fact_id in explicit_policy_ids
                if fact_id in policy_fact_map
            ]
            literal = _policy_focused_literal(
                residual_raw,
                explicit_facts,
            )
            if block.kind == "FACT":
                if not literal:
                    if merge_into_previous_summary(
                        explicit_policy_ids,
                        explicit_facts,
                    ):
                        continue
                    blocks.append(block)
                    continue
                if _policy_text_grounded_in_facts(
                    literal,
                    explicit_facts,
                ):
                    normalized_literal = (
                        _normalized_fact_binding_text(
                            literal
                        )[0]
                    )
                    if normalized_literal in seen_literal_texts:
                        changed = True
                        continue
                    seen_literal_texts.add(
                        normalized_literal
                    )
                    focused = literal + silent_refs(
                        explicit_policy_ids
                    )
                    if focused != block.text:
                        changed = True
                    blocks.append(
                        ReportAnswerBlockDraft(
                            kind=block.kind,
                            text=focused,
                        )
                    )
                    continue
                duplicate_residual = any(
                    _policy_fact_model_match_score(
                        literal,
                        fact.text,
                    )
                    >= _POLICY_FACT_BINDING_THRESHOLD
                    for fact in explicit_facts
                )
                if duplicate_residual:
                    normalized_text = "；".join(
                        f"[[fact:{fact_id}]]"
                        for fact_id in dict.fromkeys(
                            explicit_policy_ids
                        )
                    )
                    if normalized_text != block.text:
                        changed = True
                    blocks.append(
                        ReportAnswerBlockDraft(
                            kind=block.kind,
                            text=normalized_text,
                        )
                    )
                    continue
            elif (
                literal
                and _policy_text_grounded_in_facts(
                    literal,
                    explicit_facts,
                )
            ):
                focused = _FACT_PLACEHOLDER.sub(
                    lambda match: (
                        f"[[ref:{match.group(1)}]]"
                        if match.group(1) in explicit_policy_ids
                        else match.group(0)
                    ),
                    block.text,
                )
                if focused != block.text:
                    changed = True
                blocks.append(
                    ReportAnswerBlockDraft(
                        kind=block.kind,
                        text=focused,
                    )
                )
                continue
            blocks.append(block)
            continue
        if block.kind != "FACT":
            context_fact_ids = (
                _policy_summary_context_year_fact_ids(
                    block.text,
                    policy_facts,
                )
            )
            existing_silent_ids = set(
                _FACT_SILENT_REF.findall(block.text)
            )
            missing_context_ids = tuple(
                fact_id
                for fact_id in context_fact_ids
                if fact_id not in existing_silent_ids
            )
            if missing_context_ids:
                blocks.append(
                    replace(
                        block,
                        text=(
                            block.text
                            + silent_refs(missing_context_ids)
                        ),
                    )
                )
                changed = True
                continue
            blocks.append(block)
            continue
        fact_id = _policy_fact_id_for_model_block(
            block.text,
            policy_facts,
        )
        if not fact_id:
            blocks.append(block)
            continue
        fact = policy_fact_map[fact_id]
        literal = _policy_focused_literal(
            block.text,
            (fact,),
        )
        if _policy_text_grounded_in_facts(
            literal,
            (fact,),
        ):
            normalized_literal = (
                _normalized_fact_binding_text(literal)[0]
            )
            if normalized_literal in seen_literal_texts:
                changed = True
                continue
            seen_literal_texts.add(normalized_literal)
            focused = literal + silent_refs((fact_id,))
            if focused != block.text:
                changed = True
            blocks.append(
                ReportAnswerBlockDraft(
                    kind=block.kind,
                    text=focused,
                )
            )
            assigned.add(fact_id)
            continue
        if fact_id in assigned:
            # 同一事实可以支撑多个不同的聚焦要求（例如色觉与语种）。
            # 仅按完整文本去重，不能因为事实已被前一块引用就把后续
            # 独立内容静默删除；是否允许保留仍由后续声明门禁裁决。
            blocks.append(block)
            continue
        assigned.add(fact_id)
        blocks.append(
            ReportAnswerBlockDraft(
                kind=block.kind,
                text=f"[[fact:{fact_id}]]",
            )
        )
        changed = True
    if not changed:
        return draft
    return ReportAnswerDraft(
        status=draft.status,
        blocks=tuple(blocks),
        limitations=draft.limitations,
        suggested_followups=draft.suggested_followups,
    )


def _bind_report_answer_fact_references(
    *,
    draft: ReportAnswerDraft,
    fact_bundle: ReportFactBundle | None,
    allowed_fact_ids: Sequence[str] | None = None,
) -> ReportAnswerDraft:
    """把模型直接写出的数字安全地绑定回唯一注册事实。"""
    if fact_bundle is None or not fact_bundle.facts:
        return draft
    allowed = (
        frozenset(allowed_fact_ids)
        if allowed_fact_ids is not None
        else None
    )
    facts: list[
        tuple[str, ReportOverviewFact, str]
    ] = []
    for fact in fact_bundle.facts:
        if allowed is not None and fact.fact_id not in allowed:
            continue
        # 候选索引只是复用所有候选身份的汇总视图，不能为直接写出的
        # 数字提供独立事实权威；否则它会与当前候选身份形成假歧义。
        # 显式 [[fact:report.candidate_index]] 仍可正常渲染。
        if fact.fact_id in _FACT_BINDING_AGGREGATE_FACT_IDS:
            continue
        normalized, _ = _normalized_fact_binding_text(
            fact.text
        )
        if normalized:
            facts.append((
                fact.fact_id,
                fact,
                normalized,
            ))
    if not facts:
        return draft

    def bind_text(raw: str) -> str | None:
        bound = _bind_report_answer_block(
            ReportAnswerBlockDraft(kind="FACT", text=raw),
            facts=facts,
        )
        return bound.text if bound is not None else None

    repaired_blocks: list[ReportAnswerBlockDraft] = []
    changed = False
    for block in draft.blocks:
        repaired = _bind_report_answer_block(
            block,
            facts=facts,
        )
        if repaired is None:
            return draft
        if repaired != block:
            changed = True
        repaired_blocks.append(repaired)
    repaired_limitations: list[str] = []
    for raw in draft.limitations:
        repaired = bind_text(raw)
        if repaired is None:
            # limitations 是可选补充文案。若其中数字无法唯一绑定，
            # 丢弃该补充而不是让整条已核实主体回答降级。
            changed = True
            continue
        if repaired != raw:
            changed = True
        repaired_limitations.append(repaired)
    if not changed:
        return draft
    return ReportAnswerDraft(
        status=draft.status,
        blocks=tuple(repaired_blocks),
        limitations=tuple(repaired_limitations),
        suggested_followups=draft.suggested_followups,
    )


def _report_answer_digit_fragments(
    draft: ReportAnswerDraft,
) -> tuple[str, ...]:
    fragments: list[str] = []
    texts = (
        *(block.text for block in draft.blocks),
        *draft.limitations,
        *draft.suggested_followups,
    )
    for text in texts:
        residual = _without_fact_markers(text)
        for match in _DIRECT_DIGIT_FRAGMENT.finditer(residual):
            fragment = match.group(0)
            if fragment not in fragments:
                fragments.append(fragment)
    return tuple(fragments)


def _report_answer_digit_retry_feedback(
    draft: ReportAnswerDraft,
) -> str:
    fragments = _report_answer_digit_fragments(draft)
    if not fragments:
        return _REPORT_ANSWER_DIGIT_RETRY_FEEDBACK
    shown = "、".join(fragments[:8])
    if len(fragments) > 8:
        shown += " 等"
    return (
        "上一次回答未通过受控事实引用校验：正文直接出现了这些"
        f"数字片段：{shown}。请重新生成完整回答。所有关键数字和"
        "具体候选身份只能使用 facts_json 中已存在的 fact_id 写成 "
        "[[fact:<fact_id>]] 占位符；正文不得直接写阿拉伯或全角数字，"
        "也不要复述这条校验提示。"
    )


async def _answer_and_render_model_answer(
    *,
    model: ReportExplanationModel,
    request: ReportAnswerRequest,
    fact_bundle: ReportFactBundle | None = None,
    allowed_fact_ids: Sequence[str] | None = None,
    prepare_draft: Callable[
        [ReportAnswerDraft],
        ReportAnswerDraft,
    ],
    render_answer: Callable[
        [ReportAnswerDraft],
        dict[str, Any],
    ],
) -> _ReportAnswerRenderResult:
    """数字违规最多纠正一次；重试仍违规时交给调用方显式降级。"""
    extra_attempts = 1 if request.answer_attempt == 1 else 0
    current_request = request
    for retry_index in range(extra_attempts + 1):
        draft = await model.answer(current_request)
        prepared = prepare_draft(draft)
        original_prepared = prepared
        try:
            payload = render_answer(prepared)
        except ReportExplainRejected as exc:
            if (
                exc.reason
                == _REPORT_ANSWER_SCOPE_INCOMPLETE_REASON
            ):
                if retry_index == extra_attempts:
                    return _ReportAnswerRenderResult(
                        payload=None,
                        draft=prepared,
                        failure_reason=exc.reason,
                    )
                current_request = replace(
                    request,
                    answer_attempt=(
                        request.answer_attempt + retry_index + 1
                    ),
                    answer_retry_feedback=(
                        _REPORT_ANSWER_SCOPE_INCOMPLETE_RETRY_FEEDBACK
                    ),
                )
                continue
            if exc.reason != _REPORT_ANSWER_DIGIT_RETRY_REASON:
                return _ReportAnswerRenderResult(
                    payload=None,
                    draft=prepared,
                    failure_reason=exc.reason,
                )
            policy_prepared = _bind_policy_model_fact_blocks(
                draft=prepared,
                fact_bundle=fact_bundle,
            )
            if policy_prepared != prepared:
                prepared = policy_prepared
                try:
                    payload = render_answer(prepared)
                except ReportExplainRejected as policy_exc:
                    if (
                        policy_exc.reason
                        == _REPORT_ANSWER_SCOPE_INCOMPLETE_REASON
                    ):
                        if retry_index == extra_attempts:
                            return _ReportAnswerRenderResult(
                                payload=None,
                                draft=original_prepared,
                                failure_reason=policy_exc.reason,
                            )
                        current_request = replace(
                            request,
                            answer_attempt=(
                                request.answer_attempt
                                + retry_index
                                + 1
                            ),
                            answer_retry_feedback=(
                                _REPORT_ANSWER_SCOPE_INCOMPLETE_RETRY_FEEDBACK
                            ),
                        )
                        continue
                    if (
                        policy_exc.reason
                        != _REPORT_ANSWER_DIGIT_RETRY_REASON
                    ):
                        return _ReportAnswerRenderResult(
                            payload=None,
                            draft=original_prepared,
                            failure_reason=policy_exc.reason,
                        )
                else:
                    return _ReportAnswerRenderResult(
                        payload=payload,
                        draft=prepared,
                    )
            repaired = _bind_report_answer_fact_references(
                draft=prepared,
                fact_bundle=fact_bundle,
                allowed_fact_ids=allowed_fact_ids,
            )
            if repaired != prepared:
                prepared = repaired
                try:
                    payload = render_answer(prepared)
                except ReportExplainRejected as repaired_exc:
                    if (
                        repaired_exc.reason
                        == _REPORT_ANSWER_SCOPE_INCOMPLETE_REASON
                    ):
                        if retry_index == extra_attempts:
                            return _ReportAnswerRenderResult(
                                payload=None,
                                draft=original_prepared,
                                failure_reason=repaired_exc.reason,
                            )
                        current_request = replace(
                            request,
                            answer_attempt=(
                                request.answer_attempt
                                + retry_index
                                + 1
                            ),
                            answer_retry_feedback=(
                                _REPORT_ANSWER_SCOPE_INCOMPLETE_RETRY_FEEDBACK
                            ),
                        )
                        continue
                    if (
                        repaired_exc.reason
                        != _REPORT_ANSWER_DIGIT_RETRY_REASON
                        or retry_index == extra_attempts
                    ):
                        return _ReportAnswerRenderResult(
                            payload=None,
                            # 若数字绑定后暴露结构问题，外层仍需用原始
                            # 语义文本做受控政策事实恢复；该恢复会再次
                            # 检查安全词、事实相似度和白名单。
                            draft=(
                                original_prepared
                                if repaired_exc.reason
                                != _REPORT_ANSWER_DIGIT_RETRY_REASON
                                else prepared
                            ),
                            failure_reason=repaired_exc.reason,
                        )
                else:
                    return _ReportAnswerRenderResult(
                        payload=payload,
                        draft=prepared,
                    )
            elif retry_index == extra_attempts:
                return _ReportAnswerRenderResult(
                    payload=None,
                    draft=prepared,
                    failure_reason=exc.reason,
                )
        else:
            return _ReportAnswerRenderResult(
                payload=payload,
                draft=prepared,
            )
        current_request = replace(
            request,
            answer_attempt=request.answer_attempt + retry_index + 1,
            answer_retry_feedback=(
                _report_answer_digit_retry_feedback(prepared)
            ),
        )
    raise AssertionError("unreachable report answer retry state")


def _deduplicate_policy_model_blocks(
    blocks: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """移除摘要已覆盖的政策事实块，并清理摘要中的重复句子。"""
    deduplicated = [dict(block) for block in blocks]
    index = 0
    while index < len(deduplicated):
        earlier = deduplicated[index]
        if earlier.get("kind") not in {"SUMMARY", "REASON"}:
            index += 1
            continue
        earlier_text = str(earlier.get("text") or "")
        earlier_fact_ids = set(_string_tuple(
            earlier.get("fact_refs")
        ))
        policy_fact_ids = {
            fact_id
            for fact_id in earlier_fact_ids
            if fact_id.startswith("policy.evidence.")
        }
        if not earlier_text or (
            earlier_fact_ids
            and not policy_fact_ids
        ):
            index += 1
            continue

        later_index = index + 1
        while later_index < len(deduplicated):
            later = deduplicated[later_index]
            later_fact_ids = set(_string_tuple(
                later.get("fact_refs")
            ))
            shared_fact_ids = (
                policy_fact_ids & later_fact_ids
            )
            if (
                later.get("kind") != "FACT"
                or (
                    earlier_fact_ids
                    and not shared_fact_ids
                )
            ):
                later_index += 1
                continue

            later_text = str(later.get("text") or "")
            similarity = _policy_fact_model_match_score(
                earlier_text,
                later_text,
            )
            if similarity >= _POLICY_FACT_BINDING_THRESHOLD:
                earlier["fact_refs"] = list(dict.fromkeys((
                    *_string_tuple(earlier.get("fact_refs")),
                    *_string_tuple(later.get("fact_refs")),
                )))
                earlier["evidence_ids"] = list(dict.fromkeys((
                    *_string_tuple(
                        earlier.get("evidence_ids")
                    ),
                    *_string_tuple(
                        later.get("evidence_ids")
                    ),
                )))
                deduplicated.pop(later_index)
                continue

            sentences = [
                sentence.strip()
                for sentence in (
                    _POLICY_BLOCK_SENTENCE_SPLIT_PATTERN.split(
                        earlier_text
                    )
                )
                if sentence.strip()
            ]
            kept = [
                sentence
                for sentence in sentences
                if _policy_fact_model_match_score(
                    sentence,
                    later_text,
                )
                < _POLICY_FACT_BINDING_THRESHOLD
            ]
            if kept and len(kept) < len(sentences):
                earlier_text = "\n".join(kept)
                earlier["text"] = earlier_text
            elif not kept:
                earlier["fact_refs"] = list(dict.fromkeys((
                    *_string_tuple(earlier.get("fact_refs")),
                    *_string_tuple(later.get("fact_refs")),
                )))
                earlier["evidence_ids"] = list(dict.fromkeys((
                    *_string_tuple(
                        earlier.get("evidence_ids")
                    ),
                    *_string_tuple(
                        later.get("evidence_ids")
                    ),
                )))
                deduplicated.pop(later_index)
                continue

            later_sentences = [
                sentence.strip()
                for sentence in (
                    _POLICY_BLOCK_SENTENCE_SPLIT_PATTERN.split(
                        later_text
                    )
                )
                if sentence.strip()
            ]
            later_kept = [
                sentence
                for sentence in later_sentences
                if not any(
                    _policy_sentence_covered_by_text(
                        sentence,
                        str(
                            previous.get("text") or ""
                        ),
                    )
                    for previous in deduplicated[:later_index]
                )
            ]
            if later_kept and len(later_kept) < len(
                later_sentences
            ):
                later["text"] = "\n".join(later_kept)
            elif not later_kept:
                deduplicated.pop(later_index)
                continue
            later_index += 1
        index += 1
    return deduplicated


def _policy_sentence_covered_by_text(
    sentence: str,
    container: str,
) -> bool:
    sentence_text = _normalized_policy_model_text(
        sentence
    ).replace("的", "")
    container_text = _normalized_policy_model_text(
        container
    ).replace("的", "")
    if len(sentence_text) < 8 or not container_text:
        return False
    if sentence_text in container_text:
        return True
    sentence_bigrams = {
        sentence_text[index:index + 2]
        for index in range(len(sentence_text) - 1)
    }
    container_bigrams = {
        container_text[index:index + 2]
        for index in range(len(container_text) - 1)
    }
    if not sentence_bigrams:
        return False
    return (
        len(sentence_bigrams & container_bigrams)
        / len(sentence_bigrams)
        >= 0.9
    )


def _order_policy_identity_blocks(
    blocks: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    copied = [dict(block) for block in blocks]
    identity_blocks = [
        block
        for block in copied
        if "candidate.policy.identity"
        in _string_tuple(block.get("fact_refs"))
    ]
    if not identity_blocks:
        return copied
    return [
        *identity_blocks,
        *[
            block
            for block in copied
            if block not in identity_blocks
        ],
    ]


def _ensure_policy_identity_block_first(
    draft: ReportAnswerDraft,
    fact_bundle: ReportFactBundle | None,
) -> ReportAnswerDraft:
    """即使模型把身份写进摘要句中，也将专业组身份拆成首行。"""
    if fact_bundle is None:
        return draft
    identity_fact = fact_bundle.fact_map.get(
        "candidate.policy.identity"
    )
    if identity_fact is None:
        return draft
    identity_text = str(identity_fact.text or "").strip()
    if not identity_text:
        return draft
    placeholder = f"[[fact:{identity_fact.fact_id}]]"
    silent_ref = f"[[ref:{identity_fact.fact_id}]]"
    alternatives = sorted(
        {placeholder, silent_ref, identity_text},
        key=len,
        reverse=True,
    )
    reference_pattern = re.compile(
        r"[ \t]*(?:"
        + "|".join(re.escape(item) for item in alternatives)
        + r")[ \t]*"
    )
    school_match = re.match(
        r"^(?P<school>.+?)\s+\d+专业组",
        identity_text,
    )
    school_name = (
        school_match.group("school").strip()
        if school_match is not None
        else ""
    )

    def normalize_reference(text: str) -> str:
        cleaned = reference_pattern.sub(
            "该专业组",
            text,
        ).strip()
        if school_name and cleaned.startswith(school_name):
            remainder = cleaned[len(school_name):].lstrip()
            if remainder.startswith("该专业组"):
                cleaned = remainder
        return cleaned

    blocks = list(draft.blocks)
    anchor_index = next(
        (
            index
            for index, block in enumerate(blocks)
            if (
                block.text.lstrip().startswith(placeholder)
                or block.text.lstrip().startswith(identity_text)
            )
        ),
        None,
    )
    if anchor_index is None:
        normalized: list[ReportAnswerBlockDraft] = []
        for block in blocks:
            cleaned = normalize_reference(block.text)
            if cleaned and cleaned != "该专业组":
                normalized.append(
                    replace(block, text=cleaned)
                )
        identity_block = ReportAnswerBlockDraft(
            kind="FACT",
            text=placeholder,
        )
        return replace(
            draft,
            blocks=(identity_block, *normalized),
        )

    anchor = blocks[anchor_index]
    stripped = anchor.text.lstrip()
    if stripped.startswith(placeholder):
        remainder = stripped[len(placeholder):]
    else:
        remainder = stripped[len(identity_text):]
    remainder = remainder.lstrip(" \t，,。；;：:")
    remainder = re.sub(
        r"^[中内里]\s*[，,：:]\s*",
        "",
        remainder,
    )
    if remainder in {"中", "内", "里"}:
        remainder = ""
    if remainder.startswith("的"):
        remainder = remainder[1:].lstrip()
    remainder = normalize_reference(remainder)
    normalized = [
        ReportAnswerBlockDraft(
            kind="FACT",
            text=placeholder,
        )
    ]
    if remainder and remainder != "该专业组":
        normalized.append(
            replace(anchor, text=remainder)
        )
    for index, block in enumerate(blocks):
        if index == anchor_index:
            continue
        cleaned = normalize_reference(block.text)
        if cleaned and cleaned != "该专业组":
            normalized.append(replace(block, text=cleaned))
    return replace(draft, blocks=tuple(normalized))


def _policy_limitation_repeats_answer(
    limitation: str,
    blocks: Sequence[Mapping[str, Any]],
) -> bool:
    if not (
        "无法" in limitation
        and "资格" in limitation
    ):
        return False
    limitation_text = _normalized_policy_model_text(
        limitation
    )
    limitation_bigrams = {
        limitation_text[index:index + 2]
        for index in range(len(limitation_text) - 1)
    }
    if not limitation_bigrams:
        return False
    for block in blocks:
        text = str(block.get("text") or "")
        if "无法" not in text or "资格" not in text:
            continue
        normalized = _normalized_policy_model_text(text)
        block_bigrams = {
            normalized[index:index + 2]
            for index in range(len(normalized) - 1)
        }
        if not block_bigrams:
            continue
        if (
            len(limitation_bigrams & block_bigrams)
            / len(limitation_bigrams)
            >= 0.55
        ):
            return True
    return False


def _is_policy_charter_scope_limitation(
    limitation: str,
) -> bool:
    return bool(
        "招生章程" in limitation
        and (
            "不代表" in limitation
            or "不等同" in limitation
            or "不代替" in limitation
        )
        and (
            "审核" in limitation
            or "录取保证" in limitation
        )
    )


def _render_model_answer(
    *,
    draft: ReportAnswerDraft,
    fact_bundle: ReportFactBundle | None,
    result_version: UUID,
    parent_result_version: UUID,
    question_text: str = "",
    required_fact_prefix: str | None = None,
    required_policy_fact_ids: Sequence[str] = (),
    require_policy_evidence: bool = False,
    allow_fact_only_policy_answer: bool = False,
    allow_fact_only_report_answer: bool = False,
    extra_limitations: Sequence[str] = (),
    tier_skeleton: TierExplanationSkeleton | None = None,
    remove_classification_labels: bool = False,
    major_catalog: MajorCatalogSnapshot | None = None,
) -> dict[str, Any]:
    if draft.status not in _MODEL_STATUSES:
        raise ReportExplainRejected("MODEL_STATUS_INVALID")
    if require_policy_evidence:
        draft = _bind_policy_model_fact_blocks(
            draft=draft,
            fact_bundle=fact_bundle,
        )
    if require_policy_evidence and draft.status != "ANSWERED":
        raise ReportExplainRejected("POLICY_ANSWER_STATUS_INVALID")
    if tier_skeleton is not None and draft.status != "ANSWERED":
        raise ReportExplainRejected("TIER_EXPLANATION_STATUS_INVALID")
    max_blocks = 4 if tier_skeleton is not None else 6
    if not draft.blocks or len(draft.blocks) > max_blocks:
        raise ReportExplainRejected("MODEL_SCHEMA_FAILED")
    if require_policy_evidence and tier_skeleton is None:
        draft = _ensure_policy_identity_block_first(
            draft,
            fact_bundle,
        )
    fact_map = (
        fact_bundle.fact_map if fact_bundle is not None else {}
    )
    citation_map = (
        fact_bundle.citation_map if fact_bundle is not None else {}
    )
    forbidden_names = (
        fact_bundle.forbidden_names if fact_bundle is not None else ()
    )
    used_facts: list[str] = []
    used_in_blocks: list[str] = []
    fact_occurrences: dict[str, int] = {}
    policy_raw_fragments: list[str] = []

    def render(
        raw: str,
        *,
        max_length: int,
        question_form_allowed: bool = False,
    ) -> tuple[str, tuple[str, ...]]:
        text = raw.strip()
        visible_text = _FACT_SILENT_REF.sub("", text)
        if not text or len(visible_text) > max_length:
            raise ReportExplainRejected("MODEL_SCHEMA_FAILED")
        residual = _without_fact_markers(text)
        if _SQL_STATEMENT_PATTERN.search(text):
            raise ReportExplainRejected(
                "MODEL_OUTPUT_SQL_FORBIDDEN"
            )
        referenced_ids = tuple(dict.fromkeys((
            *_FACT_PLACEHOLDER.findall(text),
            *_FACT_SILENT_REF.findall(text),
        )))
        referenced_fact_texts = tuple(
            fact_map[fact_id].text
            for fact_id in referenced_ids
            if fact_id in fact_map
        )
        if (
            _DIGIT.search(residual)
            and not _direct_digits_grounded_in_referenced_facts(
                text,
                referenced_fact_texts,
            )
        ):
            raise ReportExplainRejected(
                "MODEL_OUTPUT_CONTAINS_DIGITS"
            )
        if any(
            name
            and name in text
            and name not in question_text
            and not any(
                name in referenced_text
                for referenced_text in referenced_fact_texts
            )
            for name in forbidden_names
        ):
            raise ReportExplainRejected(
                "MODEL_OUTPUT_CONTAINS_CANDIDATE_IDENTITY"
            )
        if _POSITIVE_GUARANTEE_PATTERN.search(text):
            raise ReportExplainRejected(
                "MODEL_OUTPUT_GUARANTEE"
            )
        if require_policy_evidence:
            if _POLICY_INTERNAL_USER_COPY_PATTERN.search(text):
                raise ReportExplainRejected(
                    "MODEL_OUTPUT_INTERNAL_TERM"
                )
            if (
                _PERSONAL_ELIGIBILITY_ASSERTION_PATTERN.search(text)
                or _POLICY_ELIGIBILITY_STATUS_PATTERN.search(text)
            ):
                raise ReportExplainRejected(
                    "MODEL_OUTPUT_ELIGIBILITY_CLAIM"
                )
        elif any(
            pattern in text
            for pattern in _ELIGIBILITY_ASSERTION_PATTERNS
        ) and not (
            question_form_allowed
            and _QUESTION_FORM_PATTERN.search(text)
        ):
            raise ReportExplainRejected(
                "MODEL_OUTPUT_ELIGIBILITY_CLAIM"
            )
        if _RANKING_REWRITE_PATTERN.search(text):
            raise ReportExplainRejected(
                "MODEL_OUTPUT_RANKING_REWRITE"
            )
        if _PROBABILITY_REWRITE_PATTERN.search(text):
            raise ReportExplainRejected(
                "MODEL_OUTPUT_PROBABILITY_REWRITE"
            )
        if _ELIGIBILITY_REWRITE_PATTERN.search(text):
            raise ReportExplainRejected(
                "MODEL_OUTPUT_ELIGIBILITY_CLAIM"
            )
        if _DIRECT_REPORT_FACT_PATTERN.search(text):
            raise ReportExplainRejected(
                "MODEL_OUTPUT_CONTRADICTORY_FACT"
            )
        if _CHINESE_KEY_NUMBER_PATTERN.search(text):
            raise ReportExplainRejected(
                "MODEL_OUTPUT_CONTAINS_NUMBER"
            )
        if (
            tier_skeleton is not None
            and _tier_template_contains_unsupported_content(text)
        ):
            raise ReportExplainRejected(
                "TIER_EXPLANATION_UNSUPPORTED_CONTENT"
            )
        block_used: list[str] = []

        def register_fact(
            match: re.Match[str],
        ) -> ReportOverviewFact:
            fact_id = match.group(1)
            fact = fact_map.get(fact_id)
            if fact is None:
                raise ReportExplainRejected("UNKNOWN_FACT_REF")
            fact_occurrences[fact_id] = (
                fact_occurrences.get(fact_id, 0) + 1
            )
            if fact_id not in block_used:
                block_used.append(fact_id)
            if fact_id not in used_facts:
                used_facts.append(fact_id)
            return fact

        def replace(match: re.Match[str]) -> str:
            return register_fact(match).text

        def replace_silent(match: re.Match[str]) -> str:
            register_fact(match)
            return ""

        rendered = _FACT_SILENT_REF.sub(
            replace_silent,
            _FACT_PLACEHOLDER.sub(replace, text),
        )
        if require_policy_evidence:
            rendered = _normalize_policy_user_text(
                rendered,
                remove_classification_labels=(
                    remove_classification_labels
                ),
            )
            rendered = _clarify_policy_exception_answer(
                rendered,
                question_text=question_text,
            )
        rendered = _REPEATED_INSTITUTION_NAME_PATTERN.sub(
            r"\1",
            rendered,
        )
        if _SQL_STATEMENT_PATTERN.search(rendered):
            raise ReportExplainRejected(
                "MODEL_OUTPUT_SQL_FORBIDDEN"
            )
        if _POSITIVE_GUARANTEE_PATTERN.search(rendered):
            raise ReportExplainRejected(
                "MODEL_OUTPUT_GUARANTEE"
            )
        if "策略分档：策略分档：" in rendered:
            raise ReportExplainRejected(
                "MODEL_OUTPUT_DUPLICATED_FACT"
            )
        if "{{" in rendered or "}}" in rendered:
            raise ReportExplainRejected(
                "MODEL_OUTPUT_TEMPLATE_INVALID"
            )
        if "[[" in rendered or "]]" in rendered:
            raise ReportExplainRejected(
                "MODEL_OUTPUT_TEMPLATE_INVALID"
            )
        return rendered, tuple(block_used)

    blocks: list[dict[str, Any]] = []
    has_summary = False
    for block in draft.blocks:
        if block.kind not in _MODEL_BLOCK_KINDS:
            raise ReportExplainRejected("MODEL_BLOCK_INVALID")
        if block.kind == "SUMMARY":
            has_summary = True
        if require_policy_evidence:
            residual = _without_fact_markers(
                block.text
            ).strip()
            if residual:
                policy_raw_fragments.append(residual)
        rendered, block_used = render(block.text, max_length=500)
        for fact_id in block_used:
            if fact_id not in used_in_blocks:
                used_in_blocks.append(fact_id)
        evidence_ids = _evidence_ids_for_facts(
            block_used,
            fact_map,
        )
        blocks.append(
            {
                "kind": block.kind,
                "text": rendered,
                "fact_refs": list(block_used),
                "evidence_ids": evidence_ids,
            }
        )
    if require_policy_evidence:
        corpus_units = tuple(
            str(block.get("text") or "")
            for block in blocks
        )
        for block in blocks:
            block["text"] = _focus_policy_named_major_answer(
                str(block.get("text") or ""),
                question_text=question_text,
                corpus_units=corpus_units,
            )
    if not has_summary and not (
        (
            allow_fact_only_policy_answer
            or allow_fact_only_report_answer
        )
        and bool(blocks)
    ):
        raise ReportExplainRejected("MODEL_SUMMARY_REQUIRED")
    if require_policy_evidence and tier_skeleton is None:
        blocks = _deduplicate_policy_model_blocks(blocks)
        blocks = _order_policy_identity_blocks(blocks)
    if required_policy_fact_ids:
        rendered_policy_fact_ids = {
            str(fact_id)
            for block in blocks
            for fact_id in block["fact_refs"]
        }
        if not set(required_policy_fact_ids).issubset(
            rendered_policy_fact_ids
        ):
            raise ReportExplainRejected(
                _REPORT_ANSWER_SCOPE_INCOMPLETE_REASON
            )
    if tier_skeleton is not None:
        if draft.limitations:
            raise ReportExplainRejected(
                "TIER_EXPLANATION_LIMITATIONS_FORBIDDEN"
            )
        required_fact_ids = set(tier_skeleton.required_fact_ids)
        rendered_fact_ids = set(fact_occurrences)
        if required_fact_ids - rendered_fact_ids:
            raise ReportExplainRejected(
                "TIER_EXPLANATION_REQUIRED_FACT_MISSING"
            )
        if rendered_fact_ids - required_fact_ids:
            raise ReportExplainRejected(
                "TIER_EXPLANATION_FACT_NOT_ALLOWED"
            )
        if any(
            count != 1 for count in fact_occurrences.values()
        ):
            raise ReportExplainRejected(
                "TIER_EXPLANATION_FACT_DUPLICATED"
            )
        body_text = "\n".join(block["text"] for block in blocks)
        if (
            "策略分档：策略分档：" in body_text
            or body_text.count("策略分档：") > 1
            or body_text.count("不保证录取") > 1
        ):
            raise ReportExplainRejected(
                "TIER_EXPLANATION_FACT_DUPLICATED"
            )
        if (
            tier_skeleton.focus_fact_id
            and (
                len(blocks) < 2
                or tier_skeleton.focus_fact_id
                not in blocks[1]["fact_refs"]
            )
        ):
            raise ReportExplainRejected(
                "TIER_EXPLANATION_FOCUS_INVALID"
            )
        if not 100 <= len(body_text) <= 250:
            raise ReportExplainRejected(
                "TIER_EXPLANATION_LENGTH_INVALID"
            )

    limitations: list[str] = []
    if len(draft.limitations) > 4:
        raise ReportExplainRejected("MODEL_SCHEMA_FAILED")
    for raw in draft.limitations:
        rendered, _ = render(raw, max_length=300)
        if require_policy_evidence:
            rendered = _normalize_policy_user_text(
                rendered,
                remove_classification_labels=(
                    remove_classification_labels
                ),
            )
            if _policy_limitation_repeats_answer(
                rendered,
                blocks,
            ):
                continue
            if _is_policy_charter_scope_limitation(
                rendered
            ):
                continue
        if rendered not in limitations:
            limitations.append(rendered)
    if (
        require_policy_evidence
        and tier_skeleton is None
        and not any(
            limitation
            == _POLICY_CHARTER_SCOPE_LIMITATION
            for limitation in limitations
        )
    ):
        limitations.append(_POLICY_CHARTER_SCOPE_LIMITATION)

    suggested_followups: list[str] = []
    if len(draft.suggested_followups) > 4:
        raise ReportExplainRejected("MODEL_SCHEMA_FAILED")
    for raw in draft.suggested_followups:
        try:
            rendered, _ = render(
                raw,
                max_length=120,
                question_form_allowed=True,
            )
        except ReportExplainRejected:
            continue
        if rendered not in suggested_followups:
            suggested_followups.append(rendered)

    if require_policy_evidence:
        _validate_policy_model_claims(
            raw_fragments=policy_raw_fragments,
            used_fact_ids=used_in_blocks,
            fact_bundle=fact_bundle,
            major_catalog=major_catalog,
        )

    if draft.status == "ANSWERED":
        if fact_bundle is None or not used_in_blocks:
            raise ReportExplainRejected("MODEL_WITHOUT_FACTS")
        if required_fact_prefix and not any(
            fact_id.startswith(f"{required_fact_prefix}.")
            for fact_id in used_in_blocks
        ):
            raise ReportExplainRejected("CANDIDATE_BUNDLE_REQUIRED")
        if require_policy_evidence and not any(
            fact_id.startswith("policy.evidence.")
            for fact_id in used_in_blocks
        ):
            raise ReportExplainRejected(
                "POLICY_EVIDENCE_REQUIRED"
            )

    if (
        fact_bundle is not None
        and tier_skeleton is None
        and not require_policy_evidence
    ):
        for fact_id in _MANDATORY_LIMITATION_FACTS:
            fact = fact_map.get(fact_id)
            if fact is None:
                continue
            if fact_id not in used_facts:
                used_facts.append(fact_id)
            if fact.text not in limitations:
                limitations.append(fact.text)
    if tier_skeleton is None:
        for limitation in extra_limitations:
            text = str(limitation).strip()
            if text and text not in limitations:
                limitations.append(text)

    candidate_refs: list[str] = []
    evidence_ids: list[str] = []
    for fact_id in used_facts:
        fact = fact_map.get(fact_id)
        if fact is None:
            continue
        for candidate_ref in fact.candidate_refs:
            if candidate_ref not in candidate_refs:
                candidate_refs.append(candidate_ref)
        for evidence_id in fact.evidence_ids:
            if evidence_id not in evidence_ids:
                evidence_ids.append(evidence_id)
    citations = [
        _citation_dict(citation_map[evidence_id])
        for evidence_id in evidence_ids
        if evidence_id in citation_map
    ]
    answer_lines = [block["text"] for block in blocks]
    for limitation in limitations:
        if limitation not in answer_lines:
            answer_lines.append(limitation)
    final_answer = "\n".join(answer_lines)
    if _POSITIVE_GUARANTEE_PATTERN.search(final_answer):
        raise ReportExplainRejected("MODEL_OUTPUT_GUARANTEE")
    if "策略分档：策略分档：" in final_answer:
        raise ReportExplainRejected(
            "MODEL_OUTPUT_DUPLICATED_FACT"
        )
    return {
        "result_version": str(result_version),
        "result_kind": "EXPLAIN_RESULT",
        "parent_result_version": str(parent_result_version),
        "answer": final_answer,
        "status": draft.status,
        "blocks": blocks,
        "candidate_refs": candidate_refs,
        "fact_refs": used_facts,
        "citations": citations,
        "limitations": limitations,
        "suggested_followups": suggested_followups,
        "suggested_actions": [],
        "degraded": False,
        "degradation_reason": "",
    }


def _evidence_ids_for_facts(
    fact_ids: Sequence[str],
    fact_map: Mapping[str, ReportOverviewFact],
) -> list[str]:
    evidence_ids: list[str] = []
    for fact_id in fact_ids:
        fact = fact_map.get(fact_id)
        if fact is None:
            continue
        for evidence_id in fact.evidence_ids:
            if evidence_id not in evidence_ids:
                evidence_ids.append(evidence_id)
    return evidence_ids


def _tier_template_contains_unsupported_content(text: str) -> bool:
    residual = _without_fact_markers(text)
    for phrase in _TIER_ALLOWED_ORGANIZATION_PHRASES:
        residual = residual.replace(phrase, "")
    residual = _TIER_ALLOWED_PUNCTUATION.sub("", residual)
    return bool(residual)


def _citation_dict(
    citation: ReportExplanationCitationView,
) -> dict[str, Any]:
    return {
        "evidence_id": citation.evidence_id,
        "evidence_type": citation.evidence_type,
        "label": citation.label,
        "source_uri": citation.source_uri,
        "section_path": citation.section_path,
        "release_id": citation.release_id,
        "content_sha256": citation.content_sha256,
        "excerpt": citation.excerpt,
        "applicable_candidate_refs": list(
            citation.applicable_candidate_refs
        ),
        "applicable_candidate_labels": list(
            citation.applicable_candidate_labels
        ),
    }


def _candidate_university_name(
    section: Mapping[str, Any],
) -> str:
    name = str(section.get("university_name") or "").strip()
    if name:
        return name
    match = _UNIVERSITY_PATTERN.search(
        str(section.get("title") or "")
    )
    return match.group(0) if match is not None else ""


def _candidate_tier(section: Mapping[str, Any]) -> str:
    tier = str(section.get("strategy_tier") or "").strip()
    if tier in {"冲", "稳", "保"}:
        return tier
    match = re.search(
        r"策略分档[：:]\s*(冲|稳|保)",
        str(section.get("body") or ""),
    )
    return match.group(1) if match is not None else ""


def _merge_citation(
    first: ReportExplanationCitationView,
    second: ReportExplanationCitationView,
) -> ReportExplanationCitationView:
    return ReportExplanationCitationView(
        evidence_id=first.evidence_id,
        evidence_type=first.evidence_type or second.evidence_type,
        label=first.label or second.label,
        source_uri=first.source_uri or second.source_uri,
        section_path=first.section_path or second.section_path,
        release_id=first.release_id or second.release_id,
        content_sha256=first.content_sha256 or second.content_sha256,
        excerpt=first.excerpt or second.excerpt,
        applicable_candidate_refs=tuple(
            _unique(
                (
                    *first.applicable_candidate_refs,
                    *second.applicable_candidate_refs,
                )
            )
        ),
        applicable_candidate_labels=tuple(
            _unique(
                (
                    *first.applicable_candidate_labels,
                    *second.applicable_candidate_labels,
                )
            )
        ),
    )


def _safe_fact_component(value: str) -> str:
    cleaned = re.sub(r"[^0-9A-Za-z_.:-]+", "_", value).strip("_")
    return cleaned or "evidence"


def _coerce_date(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str) and value.strip():
        try:
            return date.fromisoformat(value.strip())
        except ValueError:
            return None
    return None


def _validated_policy_scope(
    scope: Mapping[str, str],
) -> ApplicabilityScope | None:
    province = str(scope.get("province") or "").strip()
    category = str(scope.get("category") or "").strip()
    batch = str(scope.get("batch") or "").strip()
    raw_year = str(scope.get("application_year") or "").strip()
    try:
        application_year = int(raw_year)
    except ValueError:
        return None
    if (
        not province
        or not category
        or not batch
        or application_year <= 0
    ):
        return None
    return ApplicabilityScope(
        province=province,
        application_year=application_year,
        category=category,
        batch=batch,
    )


def _empty_policy_outcome(
    *,
    status: str,
    limitation: str = "",
    failure_reason: str = "",
    degraded_reason: str = "",
) -> _PolicySearchOutcome:
    return _PolicySearchOutcome(
        status=status,
        bundle=ReportFactBundle(
            facts=(),
            citations=(),
            forbidden_names=(),
        ),
        limitation=limitation,
        failure_reason=failure_reason,
        degraded_reason=degraded_reason,
    )


def _policy_evidence_is_bound(
    *,
    evidence: Any,
    release_id: str,
    scope: ApplicabilityScope,
    school_id: str,
    applicable_as_of: date | None,
) -> bool:
    if not isinstance(evidence, EvidenceRef):
        return False
    document = evidence.document
    title = str(document.title or "").strip()
    section_path = str(document.section_path or "").strip()
    excerpt = str(document.excerpt or "").strip()
    if (
        not evidence.evidence_id.strip()
        or evidence.evidence_type != "DOCUMENT"
        or evidence.release_id != release_id
        or document.release_id != release_id
        or document.document_type != "charter"
        or document.issuer_type != "university"
        or not title
        or not section_path
        or not excerpt
    ):
        return False
    regions = set(document.applicability.regions)
    categories = set(document.applicability.categories)
    batches = set(document.applicability.batches)
    if "全国" not in regions and scope.province not in regions:
        return False
    if (
        scope.category != "不限"
        and "不限" not in categories
        and scope.category not in categories
    ):
        return False
    if (
        scope.batch != "不限"
        and "不限" not in batches
        and scope.batch not in batches
    ):
        return False
    expected_school_id = str(school_id or "").strip()
    document_school_id = str(document.school_id or "").strip()
    if document_school_id:
        if (
            not expected_school_id
            or document_school_id != expected_school_id
        ):
            return False
    elif (
        document.issuer_type == "university"
        or document.document_type in {"charter", "university_notice"}
    ):
        return False
    valid_from = document.applicability.valid_from
    valid_to = document.applicability.valid_to
    if valid_to is not None and valid_to < valid_from:
        return False
    if (
        scope.application_year is None
        or valid_from.year > scope.application_year
        or (
            valid_to is not None
            and valid_to.year < scope.application_year
        )
    ):
        return False
    # 历史回放报告可能在 2025 报考年之后才生成；检索器已按该 release 的
    # 历史时点做日期硬过滤，只有与报考年相同的生成日才适合再次作为时点约束。
    effective_as_of = (
        applicable_as_of
        if (
            applicable_as_of is not None
            and applicable_as_of.year == scope.application_year
        )
        else None
    )
    if effective_as_of is not None and (
        valid_from > effective_as_of
        or (
            valid_to is not None
            and effective_as_of > valid_to
        )
    ):
        return False
    return True


def _policy_degradation_limitation(reason: str) -> str:
    if reason == "VECTOR_UNAVAILABLE":
        return (
            "部分招生章程核对能力暂不可用，"
            "本次仅展示已找到的章程内容。"
        )
    if reason == "KEYWORD_UNAVAILABLE":
        return (
            "部分招生章程核对能力暂不可用，"
            "本次仅展示已找到的章程内容。"
        )
    if reason.startswith("RERANK_"):
        return "部分招生章程排序能力暂不可用，本次按基础顺序展示。"
    return (
        "部分招生章程核对能力暂不可用，"
        "本次仅展示已找到的章程内容。"
    )


def _policy_clause_classification(text: str) -> tuple[bool, bool]:
    return (
        _POLICY_HARD_REQUIREMENT_PATTERN.search(text) is not None,
        _POLICY_ADVISORY_PATTERN.search(text) is not None,
    )


def _policy_question_number_anchors(
    query_text: str,
) -> tuple[str, ...]:
    cleaned = str(query_text or "")
    for pattern in (
        _POLICY_QUESTION_YEAR_PATTERN,
        _POLICY_QUESTION_GROUP_PATTERN,
        _POLICY_QUESTION_CODE_PATTERN,
    ):
        cleaned = pattern.sub(" ", cleaned)
    return tuple(_unique(_POLICY_NUMBER_PATTERN.findall(cleaned)))


def _policy_question_major_group(query_text: str) -> str:
    labels = tuple(
        dict.fromkeys(
            label
            for match in _POLICY_QUESTION_MAJOR_GROUP_PATTERN.finditer(
                str(query_text or "")
            )
            for raw_group in match.groups()
            if raw_group
            for label in re.findall(
                r"[0-9A-Za-z]{1,8}",
                raw_group,
            )
        )
    )
    return labels[0] if len(labels) == 1 else ""


def _policy_named_query_majors(
    query_text: str,
    *,
    corpus_units: Sequence[str],
) -> tuple[str, ...]:
    query = str(query_text or "")
    corpus = "\n".join(
        str(unit)
        for unit in corpus_units
        if isinstance(unit, str) and unit.strip()
    )
    names: list[str] = []
    for match in _POLICY_NAMED_MAJOR_PATTERN.finditer(query):
        if match.end() < len(query) and query[match.end()] in {
            "组",
            "类",
        }:
            continue
        raw = _policy_trim_named_major_prefix(
            match.group(1).strip()
        )
        for offset in range(len(raw)):
            phrase = raw[offset:]
            if (
                len(phrase) < 2
                or any(
                    prefix in phrase
                    for prefix in _POLICY_GENERIC_MAJOR_PREFIXES
                )
                or any(
                    token in phrase
                    for token in (
                        "大学",
                        "学院",
                        "学校",
                        "招生",
                        "章程",
                    )
                )
                or phrase not in corpus
            ):
                continue
            if phrase not in names:
                names.append(phrase)
            break
    return tuple(names)


def _policy_required_groups_for_question(
    query_text: str,
) -> frozenset[str]:
    required = policy_constraint_groups(query_text)
    if "physical_health" in required:
        return required | _POLICY_HEALTH_FAMILY_GROUPS
    return required


def _policy_named_query_academic_units(
    query_text: str,
    *,
    corpus_units: Sequence[str],
) -> tuple[str, ...]:
    corpus = "\n".join(
        str(unit)
        for unit in corpus_units
        if isinstance(unit, str) and unit.strip()
    )
    names: list[str] = []
    for match in _POLICY_ACADEMIC_UNIT_PATTERN.finditer(
        str(query_text or "")
    ):
        raw = match.group(0).strip()
        for offset in range(len(raw)):
            phrase = raw[offset:]
            if len(phrase) < 4 or phrase not in corpus:
                continue
            if phrase not in names:
                names.append(phrase)
            break
    return tuple(names)


def _policy_unit_has_unrequested_special_plan(
    unit: str,
    *,
    query_text: str,
) -> bool:
    query = str(query_text or "")
    return any(
        match.group("name") not in query
        for match in _POLICY_SPECIAL_PLAN_NAME_PATTERN.finditer(
            str(unit or "")
        )
    )


def _policy_focus_named_major_excerpt(
    excerpt: str,
    *,
    major_name: str,
) -> str:
    """把包含名单的长句收敛为指定专业对应的限制，不补造规则。"""
    major = str(major_name or "").strip()
    cleaned = str(excerpt or "").strip()
    if not major or major not in cleaned:
        return cleaned
    focused: list[str] = []
    for match in _POLICY_SENTENCE_PATTERN.finditer(cleaned):
        sentence = match.group(0).strip()
        if major not in sentence:
            continue
        label_match = re.match(
            r"^\s*(?:[0-9０-９]+[.、．)]\s*)?"
            r"(?P<label>[^：:]{2,36})专业"
            r"\s*[：:]\s*(?P<items>.+)$",
            sentence,
        )
        if (
            label_match is not None
            and major in label_match.group("items")
            and (
                _POLICY_HARD_REQUIREMENT_PATTERN.search(
                    label_match.group("label")
                )
                or _POLICY_ADVISORY_PATTERN.search(
                    label_match.group("label")
                )
            )
        ):
            label = label_match.group("label").strip()
            candidate = f"{major}专业属于{label}的专业。"
            if candidate not in focused:
                focused.append(candidate)
            continue
        last_professional = sentence.rfind("专业")
        if last_professional >= 0:
            predicate = sentence[last_professional + 2:].strip()
            if predicate and (
                _POLICY_HARD_REQUIREMENT_PATTERN.search(predicate)
                or _POLICY_ADVISORY_PATTERN.search(predicate)
            ):
                candidate = f"{major}专业{predicate}"
                if candidate not in focused:
                    focused.append(candidate)
                continue
        direct = re.search(
            re.escape(major)
            + r"专业(?=(?:只招|不招|限报|限招|不得|不能|"
            + r"不予|需慎|建议|谨慎|慎重))",
            sentence,
        )
        if direct is not None:
            candidate = sentence[direct.start():].strip()
            if candidate not in focused:
                focused.append(candidate)
    return "\n".join(focused) if focused else cleaned


def _policy_trim_named_major_prefix(raw: str) -> str:
    phrase = str(raw or "").strip()
    changed = True
    while changed:
        changed = False
        for particle in _POLICY_NAMED_MAJOR_LEADING_PARTICLES:
            if (
                phrase.startswith(particle)
                and len(phrase) - len(particle) >= 2
            ):
                phrase = phrase[len(particle):]
                changed = True
                break
    if phrase.endswith("等") and len(phrase) > 2:
        phrase = phrase[:-1].rstrip()
    return phrase


def _policy_paragraph_numbers(paragraph: str) -> set[str]:
    cleaned = _POLICY_CLAUSE_NUMBER_PREFIX_PATTERN.sub(
        "",
        str(paragraph or ""),
        count=1,
    )
    return set(_POLICY_NUMBER_PATTERN.findall(cleaned))


def _policy_text_unit_contexts(
    excerpt: str,
) -> tuple[tuple[str, ...], tuple[int, ...]]:
    paragraphs = [
        paragraph.strip()
        for paragraph in str(excerpt or "").splitlines()
        if paragraph.strip()
    ]
    units: list[str] = []
    unit_groups: list[int] = []
    next_group = len(paragraphs)
    for group_index, paragraph in enumerate(paragraphs):
        sentences = [
            match.group(0).strip()
            for match in _POLICY_SENTENCE_PATTERN.finditer(
                paragraph
            )
            if match.group(0).strip()
        ]
        for sentence in sentences or [paragraph]:
            subclauses = _split_policy_rule_subclauses(sentence)
            if len(subclauses) > 1:
                for subclause in subclauses:
                    units.append(subclause)
                    unit_groups.append(next_group)
                    next_group += 1
                continue
            units.append(sentence)
            unit_groups.append(group_index)
    return tuple(units), tuple(unit_groups)


def _split_policy_rule_subclauses(
    sentence: str,
) -> tuple[str, ...]:
    text = str(sentence or "").strip()
    if not text:
        return ()
    parts: list[str] = []
    start = 0
    for match in _POLICY_RULE_CLAUSE_BOUNDARY_PATTERN.finditer(text):
        end = match.end()
        head = text[start:end].rstrip("，,；; ")
        if head:
            if not head.endswith(("。", "！", "？")):
                head += "。"
            parts.append(head)
        start = end
    tail = text[start:].strip()
    if tail:
        parts.append(tail)
    return tuple(parts) if len(parts) > 1 else (text,)


def _policy_major_categories(text: str) -> tuple[str, ...]:
    return tuple(
        _unique(
            match.group(1).strip()
            for match in _POLICY_MAJOR_CATEGORY_PATTERN.finditer(
                str(text or "")
            )
            if match.group(1).strip()
        )
    )


def _policy_category_match_state(
    category: str,
    major_catalog_classes: Sequence[Mapping[str, str]],
) -> bool | None:
    rows = tuple(
        item
        for item in major_catalog_classes
        if isinstance(item, Mapping)
    )
    if not rows:
        return None
    normalized = category.strip().removesuffix("类")
    if not normalized:
        return None
    prefixes = _POLICY_MAJOR_CATEGORY_CLASS_PREFIXES.get(
        normalized
    )
    if prefixes:
        return any(
            str(item.get("class_code") or "").strip().startswith(
                prefix
            )
            for item in rows
            for prefix in prefixes
        )
    for item in rows:
        class_name = str(
            item.get("class_name") or ""
        ).strip()
        if (
            normalized in class_name
            or class_name.removesuffix("类") in normalized
        ):
            return True
    return None


def _policy_advisory_scope_indices(
    units: Sequence[str],
    *,
    required_groups: frozenset[str],
    candidate_major_names: Sequence[str],
    academic_unit_names: Sequence[str],
    major_catalog_classes: Sequence[Mapping[str, str]],
) -> tuple[int, ...]:
    majors = tuple(
        name.strip()
        for name in candidate_major_names
        if isinstance(name, str) and name.strip()
    )
    units_hint = tuple(
        name.strip()
        for name in academic_unit_names
        if isinstance(name, str) and name.strip()
    )
    health_question = bool(
        required_groups
        & {
            "physical_health",
            "color_vision",
            "eyesight",
            "hearing",
        }
    )
    selected: set[int] = set()
    for index, unit in enumerate(units):
        if _POLICY_ADVISORY_PATTERN.search(unit) is None:
            continue
        if any(major in unit for major in majors) or any(
            hint in unit for hint in units_hint
        ):
            selected.add(index)
            continue
        unit_groups = policy_constraint_groups(unit)
        if (
            health_question
            and not unit_groups
            and _POLICY_HEALTH_ADVISORY_PATTERN.search(unit)
        ):
            selected.add(index)
            continue
        categories = _policy_major_categories(unit)
        if not categories:
            continue
        if required_groups and not (
            unit_groups & required_groups
        ):
            if not (
                health_question
                and _POLICY_HEALTH_ADVISORY_PATTERN.search(unit)
            ):
                continue
        states = tuple(
            _policy_category_match_state(
                category,
                major_catalog_classes,
            )
            for category in categories
        )
        if any(state is True for state in states) or (
            all(state is None for state in states)
        ):
            selected.add(index)
    return tuple(sorted(selected))


def _policy_sentence_explicitly_excludes_candidates(
    unit: str,
    *,
    candidate_major_names: Sequence[str],
    major_catalog_classes: Sequence[Mapping[str, str]],
) -> bool:
    candidate_majors = tuple(
        name.strip()
        for name in candidate_major_names
        if isinstance(name, str) and name.strip()
    )
    if not candidate_majors:
        return False
    if any(
        major in unit for major in candidate_majors
    ):
        return False
    if _POLICY_EXCEPTION_SCOPE_PATTERN.search(unit):
        return False
    if _POLICY_GENERAL_SCOPE_REFERENCE_PATTERN.search(unit):
        return False
    categories = _policy_major_categories(unit)
    if categories:
        states = tuple(
            _policy_category_match_state(
                category,
                major_catalog_classes,
            )
            for category in categories
        )
        return bool(states) and all(
            state is False for state in states
        )
    if (
        _POLICY_MAJOR_LIST_COLON_PATTERN.search(unit)
        or (
            unit.count("、") >= 2
            and "专业" in unit
        )
        or _POLICY_SINGLE_MAJOR_RESTRICTION_PATTERN.search(unit)
    ):
        return True
    return False


def _select_policy_paragraphs(
    paragraphs: Sequence[str],
    relevant: Sequence[int],
    *,
    max_chars: int,
    allow_short_bridges: bool,
    unit_groups: Sequence[int] = (),
) -> tuple[str, bool]:
    relevant_indexes = tuple(sorted(set(relevant)))
    if not relevant_indexes:
        return "", False
    relevant_set = set(relevant_indexes)
    groups_available = len(unit_groups) == len(paragraphs)
    relevant_groups = {
        unit_groups[index]
        for index in relevant_indexes
        if groups_available and index < len(unit_groups)
    }
    first_relevant, last_relevant = (
        relevant_indexes[0],
        relevant_indexes[-1],
    )
    selected = {last_relevant}

    def rendered_length(indexes: set[int]) -> int:
        ordered = sorted(indexes)
        total = sum(len(paragraphs[index]) for index in ordered)
        for _left, _right in zip(ordered, ordered[1:]):
            total += 1
        return total

    if rendered_length(selected) > max_chars:
        return paragraphs[last_relevant], bool(
            relevant_set - selected
        )
    for index in range(last_relevant):
        is_relevant = index in relevant_set
        same_group_as_relevant = (
            not groups_available
            or (
                index < len(unit_groups)
                and unit_groups[index] in relevant_groups
            )
        )
        is_short_bridge = (
            allow_short_bridges
            and first_relevant < index < last_relevant
            and len(paragraphs[index])
            <= _POLICY_SHORT_ADJACENT_PARAGRAPH_CHARS
            and same_group_as_relevant
            and _POLICY_CLAUSE_BOUNDARY_PATTERN.match(
                paragraphs[index]
            )
            is None
        )
        if not (is_relevant or is_short_bridge):
            continue
        candidate = selected | {index}
        if rendered_length(candidate) <= max_chars:
            selected.add(index)

    rendered_parts: list[str] = []
    previous: int | None = None
    for index in sorted(selected):
        if previous is not None:
            rendered_parts.append(
                " " if index == previous + 1 else "\n"
            )
        rendered_parts.append(paragraphs[index])
        previous = index
    return "".join(rendered_parts), bool(relevant_set - selected)


def _policy_generic_scope_indices(
    paragraphs: Sequence[str],
    *,
    candidate_major_names: Sequence[str],
    academic_unit_names: Sequence[str],
) -> tuple[int, ...]:
    selected: set[int] = set()
    units = tuple(
        name.strip()
        for name in academic_unit_names
        if isinstance(name, str) and name.strip()
    )
    majors = tuple(
        name.strip()
        for name in candidate_major_names
        if isinstance(name, str) and name.strip()
    )
    if units:
        selected.update(
            index
            for index, paragraph in enumerate(paragraphs)
            if any(unit in paragraph for unit in units)
        )
    if majors:
        selected.update(
            index
            for index, paragraph in enumerate(paragraphs)
            if any(major in paragraph for major in majors)
        )
    selected.update(
        index
        for index, paragraph in enumerate(paragraphs)
        if _POLICY_GENERAL_SCOPE_RESTRICTION_PATTERN.search(
            paragraph
        )
    )
    if not units:
        unit_indexes = [
            index
            for index, paragraph in enumerate(paragraphs)
            if _POLICY_ACADEMIC_UNIT_PATTERN.search(paragraph)
        ]
        if len(unit_indexes) == 1:
            selected.add(unit_indexes[0])
    return tuple(sorted(selected))


def _policy_unit_matches_candidate_scope(
    unit: str,
    *,
    candidate_major_names: Sequence[str],
    academic_unit_names: Sequence[str],
) -> bool:
    return any(
        name.strip() and name.strip() in unit
        for name in (
            *candidate_major_names,
            *academic_unit_names,
        )
        if isinstance(name, str)
    )


def _policy_excerpt_for_question(
    excerpt: str,
    *,
    query_text: str,
    candidate_major_names: Sequence[str] = (),
    academic_unit_names: Sequence[str] = (),
    major_catalog_classes: Sequence[
        Mapping[str, str]
    ] = (),
    max_chars: int = _POLICY_EXCERPT_MAX_CHARS,
    policy_scope_kind: str = POLICY_SCOPE_TARGETED_POLICY,
) -> tuple[str, bool]:
    cleaned = str(excerpt or "").strip()
    if not cleaned:
        return cleaned, False
    paragraphs, unit_groups = _policy_text_unit_contexts(cleaned)
    required_groups = _policy_required_groups_for_question(
        query_text
    )
    query_academic_units = _policy_named_query_academic_units(
        query_text,
        corpus_units=paragraphs,
    )
    enumerating_all_rules = (
        policy_scope_kind
        == POLICY_SCOPE_SCHOOL_WIDE_ENUMERATION
        and not required_groups
        and not query_academic_units
    )
    if (
        enumerating_all_rules
    ):
        rule_indices = tuple(
            index
            for index, paragraph in enumerate(paragraphs)
            if (
                not (
                    paragraph.startswith("【")
                    and paragraph.endswith("】")
                )
            )
        )
        if rule_indices:
            return _select_policy_paragraphs(
                paragraphs,
                rule_indices,
                max_chars=max_chars,
                allow_short_bridges=False,
                unit_groups=unit_groups,
            )
        return "", True
    if len(paragraphs) <= 1:
        return cleaned, False
    flattened = " ".join(paragraphs)
    eligible = tuple(
        (
            not _policy_sentence_explicitly_excludes_candidates(
                unit,
                candidate_major_names=candidate_major_names,
                major_catalog_classes=major_catalog_classes,
            )
            and (
                enumerating_all_rules
                or not _policy_unit_has_unrequested_special_plan(
                    unit,
                    query_text=query_text,
                )
            )
        )
        for unit in paragraphs
    )
    advisory_scope = _policy_advisory_scope_indices(
        paragraphs,
        required_groups=required_groups,
        candidate_major_names=candidate_major_names,
        academic_unit_names=academic_unit_names,
        major_catalog_classes=major_catalog_classes,
    )
    named_unit_relevant = [
        index
        for index, paragraph in enumerate(paragraphs)
        if (
            eligible[index]
            and any(
                unit in paragraph
                for unit in query_academic_units
            )
        )
    ]

    numeric_anchors = set(
        _policy_question_number_anchors(query_text)
    )
    if numeric_anchors:
        numeric_relevant = [
            index
            for index, paragraph in enumerate(paragraphs)
            if eligible[index]
            and _policy_paragraph_numbers(paragraph)
            & numeric_anchors
        ]
        if numeric_relevant:
            return _select_policy_paragraphs(
                paragraphs,
                (*numeric_relevant, *advisory_scope),
                max_chars=max_chars,
                allow_short_bridges=False,
                unit_groups=unit_groups,
            )

    if required_groups:
        broadly_relevant = [
            index
            for index, paragraph in enumerate(paragraphs)
            if eligible[index]
            and policy_constraint_groups(paragraph)
            & required_groups
        ]
        exact_relevant = [
            index
            for index in broadly_relevant
            if required_groups.issubset(
                policy_constraint_groups(paragraphs[index])
            )
        ]
        relevant = exact_relevant or broadly_relevant
        covered_groups = {
            group
            for index in relevant
            for group in policy_constraint_groups(
                paragraphs[index]
            )
        }
        missing_groups = required_groups - covered_groups
        if missing_groups:
            missing_relevant = [
                index
                for index, paragraph in enumerate(paragraphs)
                if (
                    policy_constraint_groups(paragraph)
                    & missing_groups
                )
            ]
            relevant = sorted({
                *relevant,
                *missing_relevant,
            })
        if named_unit_relevant:
            relevant = sorted({
                *relevant,
                *named_unit_relevant,
            })
        candidate_names = tuple(
            name.strip()
            for name in candidate_major_names
            if isinstance(name, str) and name.strip()
        )
        named_candidate_majors = tuple(
            name
            for name in candidate_names
            if name in query_text
        )
        named_query_majors = _policy_named_query_majors(
            query_text,
            corpus_units=paragraphs,
        )
        academic_units = tuple(
            name.strip()
            for name in academic_unit_names
            if isinstance(name, str) and name.strip()
        )
        scope_anchor_names = tuple(dict.fromkeys((
            *named_candidate_majors,
            *named_query_majors,
            *academic_units,
            *query_academic_units,
        )))
        scope_relevant = [
            index
            for index in relevant
            if scope_anchor_names
            and _policy_unit_matches_candidate_scope(
                paragraphs[index],
                candidate_major_names=scope_anchor_names,
                academic_unit_names=(),
            )
        ]
        scoped_groups = {
            group
            for index in scope_relevant
            for group in policy_constraint_groups(paragraphs[index])
        }
        if (
            scope_relevant
            and required_groups.issubset(scoped_groups)
        ):
            relevant = scope_relevant
        if relevant:
            return _select_policy_paragraphs(
                paragraphs,
                (*relevant, *advisory_scope),
                max_chars=max_chars,
                allow_short_bridges=True,
                unit_groups=unit_groups,
            )

    scope_relevant = _policy_generic_scope_indices(
        paragraphs,
        candidate_major_names=candidate_major_names,
        academic_unit_names=(
            *academic_unit_names,
            *query_academic_units,
        ),
    )
    scope_relevant = tuple(
        index
        for index in scope_relevant
        if eligible[index]
    )
    scope_relevant = tuple(
        sorted({*scope_relevant, *advisory_scope})
    )
    if scope_relevant:
        return _select_policy_paragraphs(
            paragraphs,
            scope_relevant,
            max_chars=max_chars,
            allow_short_bridges=False,
            unit_groups=unit_groups,
        )
    return flattened, False


def _policy_fact_text(
    citation: ReportExplanationCitationView,
    *,
    query_text: str = "",
    candidate_major_names: Sequence[str] = (),
    academic_unit_names: Sequence[str] = (),
    major_catalog_classes: Sequence[
        Mapping[str, str]
    ] = (),
    policy_scope_kind: str = POLICY_SCOPE_TARGETED_POLICY,
) -> str:
    excerpt = str(citation.excerpt or citation.label or "").strip()
    excerpt, excerpt_omitted = _policy_excerpt_for_question(
        excerpt,
        query_text=query_text,
        candidate_major_names=candidate_major_names,
        academic_unit_names=academic_unit_names,
        major_catalog_classes=major_catalog_classes,
        max_chars=(
            _POLICY_SCHOOL_RULE_EXCERPT_MAX_CHARS
            if policy_scope_kind
            == POLICY_SCOPE_SCHOOL_WIDE_ENUMERATION
            else _POLICY_EXCERPT_MAX_CHARS
        ),
        policy_scope_kind=policy_scope_kind,
    )
    if not excerpt:
        return ""
    query_groups = policy_constraint_groups(query_text)
    named_query_majors = _policy_named_query_majors(
        query_text,
        corpus_units=(excerpt,),
    )
    if len(query_groups) == 1 and len(named_query_majors) == 1:
        excerpt = _policy_focus_named_major_excerpt(
            excerpt,
            major_name=named_query_majors[0],
        )
    if (
        policy_scope_kind
        == POLICY_SCOPE_SCHOOL_WIDE_ENUMERATION
    ):
        prefix = ""
    else:
        hard, advisory = _policy_clause_classification(excerpt)
        if hard and advisory:
            prefix = "同时包含硬性资格要求和资格风险提醒："
        elif hard:
            prefix = "硬性资格要求："
        elif advisory:
            prefix = "资格风险提醒："
        else:
            prefix = ""
    title = str(citation.label or "").strip()
    section_path = str(citation.section_path or "").strip()
    source = "，".join(
        part for part in (title, section_path) if part
    )
    text = f"{prefix}{excerpt}"
    if excerpt_omitted:
        text += " 其余相关要求见所附来源。"
    if source:
        text += f"（来源：{source}）"
    return text


def _normalize_policy_user_text(
    text: str,
    *,
    remove_classification_labels: bool = True,
) -> str:
    cleaned = str(text or "").strip()
    patterns = [_POLICY_BASIS_LABEL_PATTERN]
    if remove_classification_labels:
        patterns.append(_POLICY_CLASSIFICATION_LABEL_PATTERN)
    while True:
        updated = cleaned
        for pattern in patterns:
            updated = pattern.sub("", updated).strip()
        if updated == cleaned:
            break
        cleaned = updated
    cleaned = _POLICY_LEADING_BARE_BASIS_LABEL_PATTERN.sub(
        "",
        cleaned,
    ).strip()
    cleaned = _POLICY_VISIBLE_ELLIPSIS_PATTERN.sub(
        "\n",
        cleaned,
    )
    if remove_classification_labels:
        ordinal = _POLICY_LEADING_ORDINAL_PATTERN.match(cleaned)
        if ordinal is not None:
            remainder = cleaned[ordinal.end():]
            if not _POLICY_ANY_ORDINAL_PATTERN.search(remainder):
                cleaned = remainder
        elif (
            colon_ordinal
            := _POLICY_AFTER_COLON_ORDINAL_PATTERN.search(cleaned)
        ) is not None:
            remainder = cleaned[colon_ordinal.end():]
            if not _POLICY_ANY_ORDINAL_PATTERN.search(remainder):
                cleaned = (
                    cleaned[:colon_ordinal.start()]
                    + remainder
                )
    cleaned = _POLICY_REPEATED_PUNCTUATION_PATTERN.sub(
        r"\1",
        cleaned,
    )
    cleaned = _POLICY_PUNCTUATION_PRECEDING_SPACE_PATTERN.sub(
        "",
        cleaned,
    )
    return cleaned.strip()


def _clarify_policy_exception_answer(
    text: str,
    *,
    question_text: str,
) -> str:
    if "例外" not in str(question_text or ""):
        return text
    if "有例外" in text:
        return text

    def replace(match: re.Match[str]) -> str:
        prefix = str(match.group("prefix") or "").strip()
        if prefix:
            prefix = f"{prefix}，"
        exceptions = str(
            match.group("exceptions") or ""
        ).strip()
        remainder = str(
            match.group("remainder") or ""
        ).strip()
        return (
            f"有例外：{prefix}{exceptions}"
            f"不在此限制范围内；除此之外，其余{remainder}。"
        )

    return _POLICY_EXCEPTION_STATEMENT_PATTERN.sub(
        replace,
        text,
    )


def _focus_policy_named_major_answer(
    text: str,
    *,
    question_text: str,
    corpus_units: Sequence[str] = (),
) -> str:
    major_names = _policy_named_query_majors(
        question_text,
        corpus_units=(corpus_units or (text,)),
    )
    if len(major_names) != 1:
        return text
    major_name = major_names[0]
    requested_groups = policy_constraint_groups(
        question_text
    )
    if not requested_groups:
        return text

    changed = False
    parts: list[str] = []
    for match in _POLICY_SENTENCE_PATTERN.finditer(text):
        sentence = match.group(0)
        focused = _policy_focus_named_major_excerpt(
            sentence,
            major_name=major_name,
        )
        if focused != sentence and major_name in sentence:
            sentence = focused
            changed = True
        if (
            "language" in requested_groups
            and major_name != "英语"
            and _POLICY_GENERAL_LANGUAGE_RULE_PATTERN.search(
                sentence
            )
        ):
            sentence = (
                _POLICY_GENERAL_LANGUAGE_RULE_PATTERN.sub(
                    f"{major_name}专业不限考生语种",
                    sentence,
                )
            )
            changed = True
        parts.append(sentence)
    return "".join(parts) if changed else text


def _normalized_policy_model_text(text: str) -> str:
    without_facts = _without_fact_markers(str(text or ""))
    return re.sub(
        r"[^\u4e00-\u9fffA-Za-z0-9]+",
        "",
        without_facts.casefold(),
    )


def _policy_fact_model_match_score(
    text: str,
    fact_text: str,
) -> float:
    model_text = _normalized_policy_model_text(text)
    fact = _normalized_policy_model_text(fact_text)
    if not model_text or not fact:
        return 0.0
    if model_text in fact or fact in model_text:
        return 1.0
    if len(model_text) < 2 or len(fact) < 2:
        return 0.0
    model_bigrams = {
        model_text[index:index + 2]
        for index in range(len(model_text) - 1)
    }
    fact_bigrams = {
        fact[index:index + 2]
        for index in range(len(fact) - 1)
    }
    if not model_bigrams:
        return 0.0
    return len(model_bigrams & fact_bigrams) / len(model_bigrams)


def _without_candidate_eligibility_policy_blocks(
    draft: ReportAnswerDraft,
    fact_bundle: ReportFactBundle | None,
) -> ReportAnswerDraft:
    """政策回答不复述父报告中的“资格核验”摘要。"""
    if fact_bundle is None or not draft.blocks:
        return draft
    fact_map = fact_bundle.fact_map
    eligibility_facts = tuple(
        fact
        for fact in fact_map.values()
        if not fact.fact_id.startswith("policy.evidence.")
        and fact.fact_id.endswith(".eligibility")
    )
    if not eligibility_facts:
        return draft
    kept: list[ReportAnswerBlockDraft] = []
    changed = False
    for block in draft.blocks:
        placeholder_ids = _FACT_PLACEHOLDER.findall(block.text)
        only_eligibility_placeholders = not placeholder_ids or all(
            fact_id in fact_map
            and not fact_id.startswith("policy.evidence.")
            and fact_id.endswith(".eligibility")
            for fact_id in placeholder_ids
        )
        if only_eligibility_placeholders:
            if any(
                _policy_fact_model_match_score(
                    block.text,
                    fact.text,
                ) >= _POLICY_FACT_BINDING_THRESHOLD
                for fact in eligibility_facts
            ):
                changed = True
                continue
        kept.append(block)
    if not changed:
        return draft
    return ReportAnswerDraft(
        status=draft.status,
        blocks=tuple(kept),
        limitations=draft.limitations,
        suggested_followups=draft.suggested_followups,
    )


def _policy_answer_fact_bundle(
    fact_bundle: ReportFactBundle,
) -> ReportFactBundle:
    """政策回答只保留候选与章程事实，不带个性化资格摘要和整份报告声明。"""
    excluded_ids = set(_MANDATORY_LIMITATION_FACTS)
    facts = tuple(
        fact
        for fact in fact_bundle.facts
        if fact.fact_id not in excluded_ids
        and not (
            fact.fact_id.endswith(".eligibility")
            and not fact.fact_id.startswith("policy.evidence.")
            and fact.text.startswith("当前正式结果未提供")
        )
    )
    return ReportFactBundle(
        facts=facts,
        citations=fact_bundle.citations,
        forbidden_names=fact_bundle.forbidden_names,
        candidate_major_names=fact_bundle.candidate_major_names,
    )


def _policy_model_draft_has_unsafe_recovery_content(
    draft: ReportAnswerDraft,
) -> bool:
    for block in draft.blocks:
        text = block.text
        if (
            _SQL_STATEMENT_PATTERN.search(text)
            or _POSITIVE_GUARANTEE_PATTERN.search(text)
            or _POLICY_INTERNAL_USER_COPY_PATTERN.search(text)
            or _PERSONAL_ELIGIBILITY_ASSERTION_PATTERN.search(text)
            or _POLICY_ELIGIBILITY_STATUS_PATTERN.search(text)
            or _POLICY_NO_RESTRICTION_PATTERN.search(text)
            or _RANKING_REWRITE_PATTERN.search(text)
            or _PROBABILITY_REWRITE_PATTERN.search(text)
            or _ELIGIBILITY_REWRITE_PATTERN.search(text)
            or _DIRECT_REPORT_FACT_PATTERN.search(text)
        ):
            return True
    return False


def _recoverable_policy_fact_id(
    *,
    draft: ReportAnswerDraft,
    fact_bundle: ReportFactBundle | None,
    failure_reason: str,
) -> str:
    """只恢复模型直接复述已注册章程事实造成的格式越界。"""
    if (
        fact_bundle is None
        or failure_reason not in _RECOVERABLE_POLICY_MODEL_REASONS
        or _policy_model_draft_has_unsafe_recovery_content(draft)
    ):
        return ""
    policy_facts = tuple(
        fact
        for fact in fact_bundle.facts
        if fact.fact_id.startswith("policy.evidence.")
    )
    if not policy_facts:
        return ""
    policy_fact_map = {
        fact.fact_id: fact for fact in policy_facts
    }
    explicit_ids: list[str] = []
    for block in draft.blocks:
        for fact_id in _FACT_PLACEHOLDER.findall(block.text):
            if (
                fact_id in policy_fact_map
                and fact_id not in explicit_ids
            ):
                explicit_ids.append(fact_id)
    if explicit_ids:
        if len(explicit_ids) != 1:
            return ""
        fact_id = explicit_ids[0]
        fact = policy_fact_map[fact_id]
        if not any(
            fact_id in _FACT_PLACEHOLDER.findall(block.text)
            and _policy_fact_model_match_score(
                block.text,
                fact.text,
            ) >= _POLICY_FACT_BINDING_THRESHOLD
            for block in draft.blocks
        ):
            return ""
        return fact_id

    matched_ids: list[str] = []
    for block in draft.blocks:
        normalized = _normalized_policy_model_text(block.text)
        if len(normalized) < 16:
            continue
        scored = sorted(
            (
                (
                    _policy_fact_model_match_score(
                        block.text,
                        fact.text,
                    ),
                    fact.fact_id,
                )
                for fact in policy_facts
            ),
            key=lambda item: (-item[0], item[1]),
        )
        best_score, best_fact_id = scored[0]
        second_score = scored[1][0] if len(scored) > 1 else 0.0
        if (
            best_score < _POLICY_FACT_BINDING_THRESHOLD
            or (
                len(scored) > 1
                and best_score - second_score
                < _POLICY_FACT_BINDING_MARGIN
            )
        ):
            continue
        if best_fact_id not in matched_ids:
            matched_ids.append(best_fact_id)
    if len(matched_ids) == 1:
        return matched_ids[0]
    return ""


def _policy_excerpt_is_safe(text: str) -> bool:
    cleaned = str(text or "").strip()
    if not cleaned:
        return False
    return not (
        _POSITIVE_GUARANTEE_PATTERN.search(cleaned)
        or _SQL_STATEMENT_PATTERN.search(cleaned)
        or _POLICY_PROMPT_INJECTION_PATTERN.search(cleaned)
    )


def question_refers_to_previous_report_context(question: str) -> bool:
    return _CONTEXT_REFERENCE_PATTERN.search(question) is not None


def _normalize_conversation_context(
    value: Mapping[str, Any] | None,
) -> ReportConversationContext:
    raw = _mapping(value)
    previous = _mapping(raw.get("previous_explanation"))
    messages: list[tuple[str, str]] = []
    records = _mapping_sequence(raw.get("recent_messages"))
    for item in records[-_CONTEXT_MESSAGE_LIMIT:]:
        role = str(item.get("role") or "").strip().upper()
        text = str(item.get("text") or "").strip()
        if role not in {"USER", "ASSISTANT"} or not text:
            continue
        if len(text) > _CONTEXT_MESSAGE_TEXT_LIMIT:
            limit = _CONTEXT_MESSAGE_TEXT_LIMIT - 1
            text = text[:limit] + "…"
        messages.append((role, text))
    candidate_refs = _string_tuple(
        previous.get("candidate_refs")
    )[:_CONTEXT_REFERENCE_LIMIT]
    evidence_ids = _string_tuple(
        previous.get("evidence_ids")
    )[:_CONTEXT_REFERENCE_LIMIT]
    return ReportConversationContext(
        recent_messages=tuple(messages),
        previous_candidate_refs=candidate_refs,
        previous_evidence_ids=evidence_ids,
    )


def question_requires_policy_evidence(question: str) -> bool:
    return _POLICY_QUESTION_PATTERN.search(question) is not None


def _policy_cross_year_reuse_boundary_question(
    question: str,
) -> bool:
    text = str(question or "")
    return bool(
        _POLICY_CROSS_YEAR_QUESTION_PATTERN.search(text)
        and _POLICY_CROSS_YEAR_REUSE_BOUNDARY_PATTERN.search(text)
        and not _POLICY_CURRENT_YEAR_REQUEST_PATTERN.search(text)
    )


_FOLLOWUP_MAX_COUNT = 3
_FOLLOWUP_MAJOR_PATTERN = re.compile(
    r"(?:包含|开设|设有哪些|有哪些).{0,6}专业|"
    r"专业(?:有哪些|包含哪些)"
)
_FOLLOWUP_PLAN_COUNT_PATTERN = re.compile(r"招生计划|计划数")
_FOLLOWUP_HISTORY_PATTERN = re.compile(
    r"历史(?:录取)?数据|历年录取|往年录取|历史录取"
)
_FOLLOWUP_PLAN_DATA_GAP_PATTERN = re.compile(
    r"待核验|未核验|数据缺口"
)
_FOLLOWUP_PLAN_GROUPS_PATTERN = re.compile(
    r"哪些院校|哪些专业组|包含哪些院校"
)
_FOLLOWUP_PUNCTUATION_PATTERN = re.compile(
    r"[\s，。；：,.!?！？、（）()\[\]【】“”\"'—\-…]+"
)


async def apply_supported_followups(
    payload: Mapping[str, Any],
    *,
    parent_payload: Mapping[str, Any],
    question: str,
    conversation_context: Mapping[str, Any] | None,
    release_id: str,
    scope: Mapping[str, str],
    policy_retriever: ReportPolicyRetriever | None,
) -> dict[str, Any]:
    """用服务端能力白名单生成回答后的推荐追问。"""
    updated = dict(payload)
    if (
        str(updated.get("status") or "") != "ANSWERED"
        or bool(updated.get("degraded"))
    ):
        updated["suggested_followups"] = []
        return updated

    report = _mapping(parent_payload.get("report"))
    sections = _mapping_sequence(report.get("sections"))
    conversation_memory = _normalize_conversation_context(
        conversation_context
    )
    resolution = _resolve_candidate_question(
        question,
        parent_payload,
        previous_candidate_refs=(
            conversation_memory.previous_candidate_refs
        ),
    )
    candidate_section = None
    if resolution.status == "RESOLVED":
        candidate_section = next(
            (
                section
                for section in sections
                if str(section.get("section_key") or "").strip()
                == resolution.candidate_ref
            ),
            None,
        )

    asked_keys = _asked_followup_keys(
        question,
        conversation_context,
    )
    if candidate_section is not None:
        candidates = await _candidate_followup_candidates(
            candidate_section,
            current_keys=_candidate_followup_keys(question),
            asked_keys=asked_keys,
            payload=updated,
            release_id=release_id,
            scope=scope,
            policy_retriever=policy_retriever,
        )
    else:
        candidates = _plan_followup_candidates(
            sections=sections,
            current_keys=_plan_followup_keys(question),
            asked_keys=asked_keys,
        )

    selected: list[str] = []
    seen: set[str] = set()
    for item in candidates:
        key = _followup_key(item)
        if not key or key in seen or key in asked_keys:
            continue
        seen.add(key)
        selected.append(item)
        if len(selected) >= _FOLLOWUP_MAX_COUNT:
            break
    updated["suggested_followups"] = selected
    return updated


async def build_initial_report_followups(
    *,
    parent_payload: Mapping[str, Any],
    release_id: str,
    scope: Mapping[str, str],
    policy_retriever: ReportPolicyRetriever | None,
) -> list[str]:
    """为刚生成的正式报告生成第一次可提问示例。"""
    report = _mapping(parent_payload.get("report"))
    sections = _mapping_sequence(report.get("sections"))
    candidate_sections = [
        section
        for section in sections
        if str(section.get("section_key") or "").startswith(
            "candidate:"
        )
    ]
    if not candidate_sections:
        return []

    suggestions: list[str] = []
    seen: set[str] = set()

    def add(text: str) -> None:
        key = _followup_key(text)
        if not key or key in seen:
            return
        seen.add(key)
        suggestions.append(text)

    first = candidate_sections[0]
    label = _candidate_label(first)
    if label:
        add(f"{label}的录取风险是什么？")
        if await _bound_policy_available(
            section=first,
            payload={"fact_refs": []},
            release_id=release_id,
            scope=scope,
            policy_retriever=policy_retriever,
        ):
            add(f"{label}有哪些资格限制？")
        else:
            tier = _candidate_tier(first)
            if tier:
                add(f"为什么{label}属于{tier}档？")
    add("这份方案包含哪些院校专业组？")
    return suggestions[:3]


def _followup_key(text: str) -> str:
    return _FOLLOWUP_PUNCTUATION_PATTERN.sub(
        "",
        str(text or ""),
    ).casefold()


def _asked_followup_keys(
    question: str,
    conversation_context: Mapping[str, Any] | None,
) -> set[str]:
    raw_questions: list[str] = [str(question or "")]
    if isinstance(conversation_context, Mapping):
        asked = conversation_context.get("asked_questions")
        if isinstance(asked, Sequence) and not isinstance(
            asked,
            (str, bytes, bytearray),
        ):
            raw_questions.extend(
                item
                for item in asked
                if isinstance(item, str)
            )
        for item in _mapping_sequence(
            conversation_context.get("recent_messages")
        ):
            if str(item.get("role") or "").upper() == "USER":
                text = item.get("text")
                if isinstance(text, str):
                    raw_questions.append(text)
        previous_question = conversation_context.get(
            "previous_question"
        )
        if isinstance(previous_question, str):
            raw_questions.append(previous_question)
    return {
        key
        for key in (
            _followup_key(item) for item in raw_questions
        )
        if key
    }


def _candidate_followup_keys(question: str) -> set[str]:
    keys: set[str] = set()
    if _CANDIDATE_RISK_QUESTION_PATTERN.search(question):
        keys.add("risk")
    if question_requires_policy_evidence(question):
        keys.add("policy")
    if _FOLLOWUP_MAJOR_PATTERN.search(question):
        keys.add("majors")
    if _FOLLOWUP_PLAN_COUNT_PATTERN.search(question):
        keys.add("plan_count")
    if _FOLLOWUP_HISTORY_PATTERN.search(question):
        keys.add("history")
    return keys


def _plan_followup_keys(question: str) -> set[str]:
    keys: set[str] = set()
    if "风险" in question:
        keys.add("plan_risk")
    if _FOLLOWUP_PLAN_DATA_GAP_PATTERN.search(question):
        keys.add("plan_data_gaps")
    if _FOLLOWUP_PLAN_GROUPS_PATTERN.search(question):
        keys.add("plan_groups")
    return keys


def _candidate_has_majors(
    section: Mapping[str, Any],
) -> bool:
    return any(
        str(item.get("major_name") or "").strip()
        for item in _mapping_sequence(section.get("majors"))
    )


def _candidate_has_plan_count(
    section: Mapping[str, Any],
) -> bool:
    value = _number_or_none(section.get("plan_count"))
    return value is not None and value > 0


def _candidate_has_history(
    section: Mapping[str, Any],
) -> bool:
    return bool(_mapping_sequence(section.get("history")))


async def _bound_policy_available(
    *,
    section: Mapping[str, Any],
    payload: Mapping[str, Any],
    release_id: str,
    scope: Mapping[str, str],
    policy_retriever: ReportPolicyRetriever | None,
) -> bool:
    if any(
        str(ref).startswith("policy.evidence.")
        for ref in _string_tuple(payload.get("fact_refs"))
    ):
        return True
    school_id = str(section.get("school_id") or "").strip()
    if not school_id or policy_retriever is None:
        return False
    checker = getattr(
        policy_retriever,
        "has_bound_policy_document",
        None,
    )
    if not callable(checker):
        return False
    validated_scope = _validated_policy_scope(scope)
    if validated_scope is None:
        return False
    try:
        return bool(
            await checker(
                release_id=release_id,
                school_id=school_id,
                scope=validated_scope,
            )
        )
    except Exception:
        return False


async def _candidate_followup_candidates(
    section: Mapping[str, Any],
    *,
    current_keys: set[str],
    asked_keys: set[str],
    payload: Mapping[str, Any],
    release_id: str,
    scope: Mapping[str, str],
    policy_retriever: ReportPolicyRetriever | None,
) -> list[str]:
    label = _candidate_label(section)
    if not label:
        return []
    candidates: list[str] = []

    def add(key: str, text: str) -> None:
        if key in current_keys or _followup_key(text) in asked_keys:
            return
        candidates.append(text)

    add("risk", f"{label}的录取风险是什么？")
    if (
        "policy" not in current_keys
        and await _bound_policy_available(
            section=section,
            payload=payload,
            release_id=release_id,
            scope=scope,
            policy_retriever=policy_retriever,
        )
    ):
        add("policy", f"{label}有哪些资格限制？")
    if _candidate_has_majors(section):
        add("majors", f"{label}包含哪些专业？")
    if _candidate_has_plan_count(section):
        add(
            "plan_count",
            f"{label}的招生计划数是多少？",
        )
    if _candidate_has_history(section):
        add(
            "history",
            f"{label}的历史录取数据如何？",
        )
    return candidates


def _plan_followup_candidates(
    *,
    sections: Sequence[Mapping[str, Any]],
    current_keys: set[str],
    asked_keys: set[str],
) -> list[str]:
    has_candidates = any(
        str(section.get("section_key") or "").startswith(
            "candidate:"
        )
        for section in sections
    )
    if not has_candidates:
        return []
    candidates: list[str] = []

    def add(key: str, text: str) -> None:
        if key in current_keys or _followup_key(text) in asked_keys:
            return
        candidates.append(text)

    first = next(
        (
            section
            for section in sections
            if str(section.get("section_key") or "").startswith(
                "candidate:"
            )
        ),
        None,
    )
    if first is not None:
        label = _candidate_label(first)
        if label:
            add(
                "candidate_risk",
                f"{label}的录取风险是什么？",
            )
    add(
        "plan_groups",
        "这份方案包含哪些院校专业组？",
    )
    return candidates


def _policy_insufficient_evidence_payload(
    *,
    result_version: UUID,
    parent_result_version: UUID,
    candidate_ref: str,
    failure_reason: str,
    limitations: Sequence[str],
) -> dict[str, Any]:
    degraded = bool(failure_reason)
    summary = (
        _POLICY_UNAVAILABLE_SUMMARY
        if degraded
        else _POLICY_NO_EVIDENCE_SUMMARY
    )
    normalized_limitations = list(_unique(
        str(item).strip()
        for item in limitations
        if isinstance(item, str) and item.strip()
    ))
    if failure_reason == "POLICY_RETRIEVAL_UNAVAILABLE":
        normalized_limitations = [
            item
            for item in normalized_limitations
            if item != _POLICY_RETRIEVAL_UNAVAILABLE_LIMITATION
        ]
    answer_lines = [summary, *normalized_limitations]
    return {
        "result_version": str(result_version),
        "result_kind": "EXPLAIN_RESULT",
        "parent_result_version": str(parent_result_version),
        "answer": "\n".join(answer_lines),
        "status": "INSUFFICIENT_EVIDENCE",
        "blocks": [
            {
                "kind": "SUMMARY",
                "text": summary,
                "fact_refs": [],
                "evidence_ids": [],
            }
        ],
        "candidate_refs": [candidate_ref] if candidate_ref else [],
        "fact_refs": [],
        "citations": [],
        "limitations": normalized_limitations,
        "suggested_followups": [],
        "suggested_actions": [],
        "degraded": degraded,
        "degradation_reason": failure_reason if degraded else "",
    }


def _deterministic_policy_answer_payload(
    *,
    result_version: UUID,
    parent_result_version: UUID,
    fact_bundle: ReportFactBundle | None,
    resolution: CandidateResolution,
    failure_reason: str,
    query_text: str = "",
    extra_limitations: Sequence[str] = (),
    selected_fact_id: str = "",
    degraded: bool | None = None,
    policy_scope_kind: str = POLICY_SCOPE_TARGETED_POLICY,
    remove_classification_labels: bool = False,
) -> dict[str, Any] | None:
    if (
        _policy_cross_year_reuse_boundary_question(query_text)
        and not selected_fact_id
    ):
        return _cross_year_reuse_boundary_policy_payload(
            result_version=result_version,
            parent_result_version=parent_result_version,
            resolution=resolution,
            failure_reason=failure_reason,
            degraded=degraded,
        )
    if fact_bundle is None:
        return None
    if (
        policy_scope_kind
        == POLICY_SCOPE_SCHOOL_WIDE_ENUMERATION
        and not selected_fact_id
    ):
        return _deterministic_school_wide_policy_answer_payload(
            result_version=result_version,
            parent_result_version=parent_result_version,
            fact_bundle=fact_bundle,
            resolution=resolution,
            failure_reason=failure_reason,
            query_text=query_text,
            extra_limitations=extra_limitations,
            degraded=degraded,
        )
    citation_map = fact_bundle.citation_map
    fact_map = fact_bundle.fact_map
    selected_fact: ReportOverviewFact | None = None
    selected_citation: ReportExplanationCitationView | None = None
    if selected_fact_id:
        candidate = fact_map.get(selected_fact_id)
        if (
            candidate is not None
            and candidate.fact_id.startswith("policy.evidence.")
        ):
            selected_fact = candidate
            selected_citation = next(
                (
                    citation_map[evidence_id]
                    for evidence_id in candidate.evidence_ids
                    if evidence_id in citation_map
                ),
                None,
            )
    if selected_fact is None:
        policy_facts = tuple(
            fact
            for fact in fact_bundle.facts
            if fact.fact_id.startswith("policy.evidence.")
        )
        ranked = sorted(
            enumerate(policy_facts),
            key=lambda item: (
                _policy_fallback_fact_score(
                    item[1],
                    query_text=query_text,
                    candidate_major_names=(
                        fact_bundle.candidate_major_names
                    ),
                ),
                -item[0],
            ),
            reverse=True,
        )
        for _, fact in ranked:
            citation = next(
                (
                    citation_map[evidence_id]
                    for evidence_id in fact.evidence_ids
                    if evidence_id in citation_map
                ),
                None,
            )
            excerpt = (
                str(citation.excerpt or "").strip()
                if citation is not None
                else fact.text
            )
            if not _policy_excerpt_is_safe(excerpt):
                continue
            selected_fact = fact
            selected_citation = citation
            break
    if selected_fact is None:
        return None

    candidate_label = (
        resolution.candidate_labels[0]
        if resolution.status == "RESOLVED"
        and resolution.candidate_labels
        else "该院校专业组"
    )
    normalized_fact_text = _normalize_policy_user_text(
        selected_fact.text,
        remove_classification_labels=(
            remove_classification_labels
        ),
    )
    summary = (
        f"{candidate_label}在招生章程中的相关要求如下："
        f"{normalized_fact_text}"
    )
    if _POLICY_CROSS_YEAR_QUESTION_PATTERN.search(query_text):
        summary = (
            "往年招生章程不能直接作为今年结论，"
            "也不能直接套用往年规则；"
            "应以当前高考年份对应的正式招生章程为准。\n"
            f"{summary}"
        )
    limitations: list[str] = [
        str(item).strip()
        for item in extra_limitations
        if isinstance(item, str) and item.strip()
    ]
    boundary = _POLICY_CHARTER_SCOPE_LIMITATION
    if boundary not in limitations:
        limitations.append(boundary)
    citations = (
        [_citation_dict(selected_citation)]
        if selected_citation is not None
        else []
    )
    fact_refs = [selected_fact.fact_id]
    answer = "\n".join((summary, *limitations))
    is_degraded = (
        bool(failure_reason)
        if degraded is None
        else bool(degraded)
    )
    candidate_refs = list(selected_fact.candidate_refs)
    if (
        not candidate_refs
        and resolution.status == "RESOLVED"
        and resolution.candidate_ref
    ):
        candidate_refs.append(resolution.candidate_ref)
    payload = {
        "result_version": str(result_version),
        "result_kind": "EXPLAIN_RESULT",
        "parent_result_version": str(parent_result_version),
        "answer": answer,
        "status": "ANSWERED",
        "blocks": [
            {
                "kind": "SUMMARY",
                "text": summary,
                "fact_refs": fact_refs,
                "evidence_ids": list(selected_fact.evidence_ids),
            }
        ],
        "candidate_refs": candidate_refs,
        "fact_refs": fact_refs,
        "citations": citations,
        "limitations": list(_unique(limitations)),
        "suggested_followups": [],
        "suggested_actions": [],
        "degraded": is_degraded,
        "degradation_reason": (
            failure_reason or "POLICY_DETERMINISTIC_FALLBACK"
            if is_degraded
            else ""
        ),
    }
    return clarify_group_scoped_policy_payload(
        payload,
        policy_scope_kind=policy_scope_kind,
        candidate_major_names=(
            fact_bundle.candidate_major_names
        ),
    )


def _policy_evidence_only_fact_bundle(
    bundle: ReportFactBundle | None,
) -> ReportFactBundle | None:
    if bundle is None:
        return None
    facts = tuple(
        fact
        for fact in bundle.facts
        if fact.fact_id.startswith("policy.evidence.")
    )
    return ReportFactBundle(
        facts=facts,
        citations=bundle.citations,
        forbidden_names=bundle.forbidden_names,
        candidate_major_names=bundle.candidate_major_names,
    )


def _policy_fact_for_model(
    fact: ReportOverviewFact,
    *,
    query_text: str,
    candidate_major_names: Sequence[str],
) -> ReportOverviewFact:
    if not fact.fact_id.startswith("policy.evidence."):
        return fact
    cleaned = _normalize_policy_user_text(fact.text)
    query_groups = policy_constraint_groups(query_text)
    named_query_majors = _policy_named_query_majors(
        query_text,
        corpus_units=(cleaned,),
    )
    query_academic_units = _policy_named_query_academic_units(
        query_text,
        corpus_units=(cleaned,),
    )
    if not (
        query_groups
        or named_query_majors
        or query_academic_units
    ):
        return replace(fact, text=cleaned)
    focused, _omitted = _policy_excerpt_for_question(
        cleaned,
        query_text=query_text,
        candidate_major_names=candidate_major_names,
        max_chars=_POLICY_EXCERPT_MAX_CHARS,
        policy_scope_kind=POLICY_SCOPE_TARGETED_POLICY,
    )
    focused = focused.strip() or cleaned
    if len(query_groups) == 1 and len(named_query_majors) == 1:
        focused = _policy_focus_named_major_excerpt(
            focused,
            major_name=named_query_majors[0],
        )
    focused = _policy_drop_unrequested_health_advisories(
        focused,
        query_text=query_text,
    )
    return replace(
        fact,
        text=_normalize_policy_user_text(focused),
    )


def _policy_drop_unrequested_health_advisories(
    text: str,
    *,
    query_text: str,
) -> str:
    required_groups = policy_constraint_groups(query_text)
    if (
        not required_groups
        or "physical_health" in required_groups
    ):
        return text
    kept: list[str] = []
    removed = False
    for match in _POLICY_SENTENCE_PATTERN.finditer(str(text or "")):
        sentence = match.group(0).strip()
        if not sentence:
            continue
        sentence_groups = policy_constraint_groups(sentence)
        if (
            _POLICY_ADVISORY_PATTERN.search(sentence)
            and _POLICY_HEALTH_ADVISORY_PATTERN.search(sentence)
            and sentence_groups
            and not (sentence_groups & required_groups)
        ):
            removed = True
            continue
        kept.append(sentence)
    if not removed or not kept:
        return text
    return " ".join(kept)


def _policy_model_fact_bundle(
    bundle: ReportFactBundle | None,
    *,
    query_text: str,
    policy_scope_kind: str,
) -> ReportFactBundle | None:
    """只把与当前政策问题相关的事实交给模型。

    总则、学校简介、附则等背景条款即使与目标院校同名，也不应进入具体资格
    限制问题的模型上下文；非政策事实（例如候选身份）仍保留。
    """
    if bundle is None:
        return None
    policy_facts = tuple(
        fact
        for fact in bundle.facts
        if fact.fact_id.startswith("policy.evidence.")
    )
    if not policy_facts:
        return bundle
    if (
        str(policy_scope_kind or "").strip().upper()
        == POLICY_SCOPE_SCHOOL_WIDE_ENUMERATION
    ):
        selected_policy = list(policy_facts)
    else:
        sanitized_query = sanitize_policy_search_query(
            query_text
        )
        required_groups = _policy_required_groups_for_question(
            sanitized_query
        )
        matching = list(policy_facts)
        if required_groups:
            group_matching = [
                fact
                for fact in policy_facts
                if (
                    required_groups
                    & policy_constraint_groups(fact.text)
                )
            ]
            if group_matching:
                matching = group_matching
        specific = [
            fact
            for fact in matching
            if _POLICY_SPECIFIC_RESTRICTION_PATTERN.search(
                fact.text
            )
        ]
        selected_policy = specific or matching
        if required_groups:
            covered = {
                group
                for fact in selected_policy
                for group in policy_constraint_groups(
                    fact.text
                )
            }
            missing = required_groups - covered
            if missing:
                selected_policy.extend(
                    fact
                    for fact in matching
                    if (
                        policy_constraint_groups(fact.text)
                        & missing
                        and fact not in selected_policy
                    )
                )

    selected_ids = {
        fact.fact_id for fact in selected_policy
    }
    retained = tuple(
        _policy_fact_for_model(
            fact,
            query_text=query_text,
            candidate_major_names=bundle.candidate_major_names,
        )
        for fact in bundle.facts
        if (
            not fact.fact_id.startswith("policy.evidence.")
            or fact.fact_id in selected_ids
        )
    )
    evidence_ids = {
        evidence_id
        for fact in retained
        for evidence_id in fact.evidence_ids
    }
    citations = tuple(
        citation
        for citation in bundle.citations
        if citation.evidence_id in evidence_ids
    )
    return ReportFactBundle(
        facts=retained,
        citations=citations,
        forbidden_names=bundle.forbidden_names,
        candidate_major_names=bundle.candidate_major_names,
    )


def _report_only_fact_bundle(
    bundle: ReportFactBundle | None,
) -> ReportFactBundle | None:
    if bundle is None:
        return None
    facts = tuple(
        fact
        for fact in bundle.facts
        if not fact.fact_id.startswith("policy.evidence.")
    )
    return ReportFactBundle(
        facts=facts,
        citations=bundle.citations,
        forbidden_names=bundle.forbidden_names,
        candidate_major_names=bundle.candidate_major_names,
    )


def _complete_school_wide_policy_payload(
    *,
    rendered: Mapping[str, Any],
    fact_bundle: ReportFactBundle,
    required_policy_fact_ids: Sequence[str],
) -> dict[str, Any]:
    """使用同一批绑定事实组成完整、有序的学校级规则正文。"""
    updated = dict(rendered)
    model_blocks = [
        dict(block)
        for block in _mapping_sequence(
            rendered.get("blocks")
        )
    ]
    fact_map = fact_bundle.fact_map
    required_facts = [
        (position, fact_map[fact_id])
        for position, fact_id in enumerate(
            required_policy_fact_ids
        )
        if fact_id in fact_map
    ]
    if not required_facts:
        return updated

    def source_order(
        entry: tuple[int, ReportOverviewFact],
    ) -> tuple[int, int, int, str, int]:
        position, fact = entry
        citation = next(
            (
                fact_bundle.citation_map[evidence_id]
                for evidence_id in fact.evidence_ids
                if evidence_id in fact_bundle.citation_map
            ),
            None,
        )
        return _policy_source_order_key(
            (
                str(citation.section_path or "")
                if citation is not None
                else ""
            ),
            fallback=position,
            body=fact.text,
        )

    required_facts.sort(key=source_order)
    blocks = [
        block
        for block in model_blocks
        if (
            block.get("kind") != "FACT"
            or "candidate.policy.identity"
            in _string_tuple(
                block.get("fact_refs")
            )
        )
    ]
    for _, fact in required_facts:
        text = _normalize_policy_user_text(
            _policy_fact_body_without_source(fact.text),
            remove_classification_labels=True,
        )
        if not text:
            continue
        blocks.append({
            "kind": "FACT",
            "text": text,
            "fact_refs": [fact.fact_id],
            "evidence_ids": list(fact.evidence_ids),
        })
    blocks = _deduplicate_policy_model_blocks(blocks)

    citations = [
        dict(citation)
        for citation in _mapping_sequence(
            rendered.get("citations")
        )
    ]
    seen_evidence = {
        str(citation.get("evidence_id") or "")
        for citation in citations
    }
    fact_refs = _string_tuple(rendered.get("fact_refs"))
    for _, fact in required_facts:
        if fact.fact_id not in fact_refs:
            fact_refs += (fact.fact_id,)
        for evidence_id in fact.evidence_ids:
            citation = fact_bundle.citation_map.get(
                evidence_id
            )
            if (
                citation is None
                or evidence_id in seen_evidence
            ):
                continue
            citations.append(_citation_dict(citation))
            seen_evidence.add(evidence_id)

    updated["blocks"] = blocks
    updated["fact_refs"] = list(fact_refs)
    updated["citations"] = citations
    answer_lines = [
        str(block.get("text") or "").strip()
        for block in blocks
        if str(block.get("text") or "").strip()
    ]
    for limitation in _string_tuple(
        rendered.get("limitations")
    ):
        if limitation not in answer_lines:
            answer_lines.append(limitation)
    updated["answer"] = "\n".join(answer_lines)
    return updated


def _policy_routing_context(
    *,
    question: str,
    candidate_resolution: CandidateResolution,
    validated_resolution: Mapping[str, Any] | None,
) -> tuple[str, str, str, str, bool]:
    raw = (
        validated_resolution
        if isinstance(validated_resolution, Mapping)
        else {}
    )
    scope_decision = resolve_policy_scope_decision(
        question,
        resolved_candidate_ref=candidate_resolution.candidate_ref,
    )
    routing_source = str(
        raw.get("decision_source") or "DETERMINISTIC"
    ).strip().upper()
    scope_kind = str(
        raw.get("policy_scope_kind")
        or scope_decision.final_kind
    ).strip().upper()
    scope_source = str(
        raw.get("policy_scope_decision_source")
        or scope_decision.decision_source
    ).strip().upper()
    deterministic_scope = str(
        raw.get("deterministic_policy_scope")
        or scope_decision.deterministic_kind
    ).strip().upper()
    raw_identity = str(
        candidate_resolution.candidate_ref or ""
    )
    candidate_group = ""
    if raw_identity.startswith("candidate:"):
        _, _, candidate_group = raw_identity.partition("|")
    resolved_group = str(
        raw.get("resolved_major_group") or candidate_group
    ).strip()
    school_id = str(
        raw.get("resolved_school_id")
        or candidate_resolution.school_id
    ).strip()
    scope_complete = bool(
        candidate_resolution.status == "RESOLVED"
        and school_id
        and policy_scope_target_is_complete(
            policy_scope_kind=scope_kind,
            resolved_major_group=resolved_group,
            deterministic_policy_scope=deterministic_scope,
        )
    )
    return (
        routing_source,
        scope_kind,
        scope_source,
        deterministic_scope,
        scope_complete,
    )


def _prepare_report_policy_subanswer(
    *,
    result_version: UUID,
    parent_result_version: UUID,
    question: str,
    candidate_resolution: CandidateResolution,
    policy_bundle: ReportFactBundle | None,
    retrieval_status: str,
    retrieval_degraded: bool,
    effective_mode: str | None,
    validated_resolution: Mapping[str, Any] | None = None,
    extra_limitations: Sequence[str] = (),
) -> ReportPolicySubanswer:
    policy_focus, report_focus = split_mixed_policy_question(
        question
    )
    (
        routing_source,
        scope_kind,
        scope_source,
        _deterministic_scope,
        scope_complete,
    ) = _policy_routing_context(
        question=question,
        candidate_resolution=candidate_resolution,
        validated_resolution=validated_resolution,
    )
    if (
        effective_mode == MIXED_READONLY_EFFECTIVE_MODE
        and (not policy_focus or not report_focus)
    ):
        return ReportPolicySubanswer(
            mode_decision=PolicyAnswerModeDecision(
                answer_mode=POLICY_ANSWER_MODE_LLM_ASSISTED,
                reason_code="MIXED_QUESTION_NOT_SEPARABLE",
            ),
            policy_scope_kind=scope_kind,
            policy_focus_text=policy_question_focus_text(
                question
            ),
            report_focus_text="",
        )
    routing_query = (
        policy_focus
        or policy_question_focus_text(question)
        or question
    )
    policy_only_bundle = _policy_evidence_only_fact_bundle(
        policy_bundle
    )
    policy_fact_count = _deterministic_policy_fact_count(
        policy_only_bundle,
        query_text=routing_query,
    )
    deterministic_payload = (
        _deterministic_policy_answer_payload(
            result_version=result_version,
            parent_result_version=parent_result_version,
            fact_bundle=policy_only_bundle,
            resolution=candidate_resolution,
            failure_reason="",
            query_text=routing_query,
            extra_limitations=extra_limitations,
            degraded=False,
            policy_scope_kind=scope_kind,
            remove_classification_labels=(
                effective_mode
                == MIXED_READONLY_EFFECTIVE_MODE
            ),
        )
        if policy_fact_count > 0
        else None
    )
    decision = decide_policy_answer_mode(
        PolicyAnswerModeInput(
            routing_decision_source=routing_source,
            policy_scope_kind=scope_kind,
            policy_scope_decision_source=scope_source,
            query_text=routing_query,
            retrieval_status=retrieval_status,
            retrieval_degraded=retrieval_degraded,
            scope_complete=scope_complete,
            policy_fact_count=policy_fact_count,
            deterministic_payload_available=(
                deterministic_payload is not None
            ),
        )
    )
    if (
        decision.answer_mode
        != POLICY_ANSWER_MODE_DETERMINISTIC
        or deterministic_payload is None
    ):
        deterministic_payload = None
    else:
        deterministic_payload = _with_report_policy_routing(
            deterministic_payload,
            answer_mode=POLICY_ANSWER_MODE_DETERMINISTIC,
            policy_scope_kind=scope_kind,
            reason_code=decision.reason_code,
            mark_all_policy_blocks=True,
        )
    return ReportPolicySubanswer(
        mode_decision=decision,
        policy_scope_kind=scope_kind,
        policy_focus_text=routing_query,
        report_focus_text=report_focus,
        deterministic_payload=deterministic_payload,
    )


def _deterministic_direct_major_list_payload(
    *,
    result_version: UUID,
    parent_result_version: UUID,
    parent_payload: Mapping[str, Any],
    candidate_ref: str,
) -> dict[str, Any] | None:
    sections = _mapping_sequence(
        _mapping(parent_payload.get("report")).get("sections")
    )
    section = next(
        (
            item
            for item in sections
            if str(item.get("section_key") or "")
            == candidate_ref
        ),
        None,
    )
    if section is None or not _mapping_sequence(
        section.get("majors")
    ):
        return None
    fact_prefix = _candidate_fact_prefix(candidate_ref)
    majors_fact_id = f"{fact_prefix}.majors"
    identity_fact_id = f"{fact_prefix}.identity"
    label = _candidate_label(section)
    citations: list[dict[str, Any]] = []
    evidence_ids: list[str] = []
    for raw in _mapping_sequence(section.get("citations")):
        citation = citation_view_from_payload(raw)
        if citation is None:
            continue
        citations.append(_citation_dict(citation))
        if citation.evidence_id not in evidence_ids:
            evidence_ids.append(citation.evidence_id)
    text = (
        f"{label}包含以下专业："
        f"{_candidate_majors_text(section)}。"
    )
    return {
        "result_version": str(result_version),
        "result_kind": "EXPLAIN_RESULT",
        "parent_result_version": str(parent_result_version),
        "answer": text,
        "status": "ANSWERED",
        "blocks": [
            {
                "kind": "FACT",
                "text": text,
                "fact_refs": [
                    identity_fact_id,
                    majors_fact_id,
                ],
                "evidence_ids": evidence_ids,
            },
        ],
        "candidate_refs": [candidate_ref],
        "fact_refs": [
            identity_fact_id,
            majors_fact_id,
        ],
        "citations": citations,
        "limitations": [],
        "suggested_followups": [],
        "suggested_actions": [],
        "degraded": False,
        "degradation_reason": "",
    }


def _append_direct_major_list_report_fact(
    report_payload: dict[str, Any],
    *,
    question: str,
    parent_payload: Mapping[str, Any],
    candidate_ref: str,
) -> dict[str, Any]:
    if (
        not candidate_ref
        or not _DIRECT_MAJOR_LIST_QUESTION_PATTERN.search(question)
    ):
        return report_payload
    sections = _mapping_sequence(
        _mapping(parent_payload.get("report")).get("sections")
    )
    section = next(
        (
            item
            for item in sections
            if str(item.get("section_key") or "")
            == candidate_ref
        ),
        None,
    )
    if section is None:
        return report_payload
    majors = _mapping_sequence(section.get("majors"))
    if not majors:
        return report_payload
    fact_id = (
        _candidate_fact_prefix(candidate_ref) + ".majors"
    )
    if fact_id in _string_tuple(
        report_payload.get("fact_refs")
    ):
        return report_payload
    evidence_ids = _unique(
        str(item.get("evidence_id") or "").strip()
        for item in _mapping_sequence(
            section.get("citations")
        )
        if str(item.get("evidence_id") or "").strip()
    )
    label = _candidate_label(section)
    report_payload["blocks"].append({
        "kind": "FACT",
        "text": (
            f"{label}包含以下专业："
            f"{_candidate_majors_text(section)}。"
        ),
        "fact_refs": [fact_id],
        "evidence_ids": list(evidence_ids),
    })
    fact_refs = list(_string_tuple(report_payload.get("fact_refs")))
    if fact_id not in fact_refs:
        fact_refs.append(fact_id)
    report_payload["fact_refs"] = fact_refs
    candidate_refs = list(
        _string_tuple(report_payload.get("candidate_refs"))
    )
    if candidate_ref not in candidate_refs:
        candidate_refs.append(candidate_ref)
    report_payload["candidate_refs"] = candidate_refs
    answer_lines: list[str] = []
    for block in _mapping_sequence(
        report_payload.get("blocks")
    ):
        text = str(block.get("text") or "").strip()
        if text and text not in answer_lines:
            answer_lines.append(text)
    for limitation in _string_tuple(
        report_payload.get("limitations")
    ):
        if limitation not in answer_lines:
            answer_lines.append(limitation)
    report_payload["answer"] = "\n".join(answer_lines)
    return report_payload


def _deterministic_mixed_report_payload(
    *,
    result_version: UUID,
    parent_result_version: UUID,
    question: str,
    parent_payload: Mapping[str, Any],
    candidate_ref: str,
    eligibility_artifact: Mapping[str, Any] | None,
    contract: Any,
) -> dict[str, Any]:
    """生成不依赖模型的报告部分，供确定性政策块直接合并。"""
    if (
        candidate_ref
        and contract.supports_tier_basis_skeleton
        and _tier_explanation_requested(question)
    ):
        skeleton = _build_tier_explanation_skeleton(
            result_version=result_version,
            parent_result_version=parent_result_version,
            payload=parent_payload,
            candidate_ref=candidate_ref,
            eligibility_artifact=eligibility_artifact,
            question=question,
            explains_safe_guard_basis=(
                contract.explains_safe_guard_basis
            ),
        )
        if skeleton is not None:
            return _append_direct_major_list_report_fact(
                skeleton.payload,
                question=question,
                parent_payload=parent_payload,
                candidate_ref=candidate_ref,
            )
    payload = build_deterministic_report_explanation(
        result_version=result_version,
        parent_result_version=parent_result_version,
        question=question,
        payload=parent_payload,
        degraded=False,
    )
    return _append_direct_major_list_report_fact(
        payload,
        question=question,
        parent_payload=parent_payload,
        candidate_ref=candidate_ref,
    )


def _report_failure_payload(
    *,
    result_version: UUID,
    parent_result_version: UUID,
    question: str,
    parent_payload: Mapping[str, Any],
    candidate_resolution: CandidateResolution,
    eligibility_artifact: Mapping[str, Any] | None,
    contract: Any,
    reason: str,
) -> dict[str, Any]:
    """混合结果中的报告部分失败时，优先保留已签核的分档解释骨架。"""
    if (
        candidate_resolution.status == "RESOLVED"
        and contract.supports_tier_basis_skeleton
        and _tier_explanation_requested(question)
    ):
        skeleton = _build_tier_explanation_skeleton(
            result_version=result_version,
            parent_result_version=parent_result_version,
            payload=parent_payload,
            candidate_ref=candidate_resolution.candidate_ref,
            eligibility_artifact=eligibility_artifact,
            question=question,
            explains_safe_guard_basis=(
                contract.explains_safe_guard_basis
            ),
        )
        if skeleton is not None:
            return {
                **skeleton.payload,
                "degraded": True,
                "degradation_reason": reason,
            }
    return build_deterministic_report_explanation(
        result_version=result_version,
        parent_result_version=parent_result_version,
        question=question,
        payload=parent_payload,
        degraded=True,
        degradation_reason=reason,
    )


def _with_report_policy_routing(
    payload: Mapping[str, Any],
    *,
    answer_mode: str,
    policy_scope_kind: str,
    reason_code: str,
    mark_all_policy_blocks: bool = False,
) -> dict[str, Any]:
    mode = str(answer_mode or "").strip().upper()
    if mode not in POLICY_ANSWER_MODE_VALUES:
        return dict(payload)
    updated = dict(payload)
    updated["policy_answer_routing"] = {
        "routing_version": POLICY_ANSWER_ROUTING_VERSION,
        "answer_mode": mode,
        "policy_scope_kind": str(
            policy_scope_kind or ""
        ).strip().upper(),
        "reason_code": str(reason_code or "").strip().upper(),
    }
    blocks: list[dict[str, Any]] = []
    for raw in _mapping_sequence(updated.get("blocks")):
        block = dict(raw)
        fact_refs = _string_tuple(block.get("fact_refs"))
        is_policy_block = bool(
            mark_all_policy_blocks
            or block.get("kind") == "POLICY_EXPLANATION"
            or any(
                fact_id.startswith("policy.evidence.")
                for fact_id in fact_refs
            )
        )
        if is_policy_block:
            block["kind"] = "POLICY_EXPLANATION"
            block["answer_mode"] = mode
        blocks.append(block)
    updated["blocks"] = blocks
    return updated


def _merge_report_and_policy_payloads(
    report_payload: Mapping[str, Any],
    policy_payload: Mapping[str, Any],
) -> dict[str, Any]:
    """合并报告事实与独立政策块；政策块保留自身的回答模式。"""
    merged = dict(report_payload)
    policy_routing = _mapping(
        policy_payload.get("policy_answer_routing")
    )
    if policy_routing:
        merged["policy_answer_routing"] = dict(
            policy_routing
        )

    blocks: list[dict[str, Any]] = []
    seen_texts: set[str] = set()
    for raw in _mapping_sequence(merged.get("blocks")):
        block = dict(raw)
        text = str(block.get("text") or "").strip()
        if not text or text in seen_texts:
            continue
        fact_refs = _string_tuple(block.get("fact_refs"))
        if (
            fact_refs
            and all(
                fact_id.startswith("policy.evidence.")
                for fact_id in fact_refs
            )
        ):
            continue
        seen_texts.add(text)
        blocks.append(block)

    for raw in _mapping_sequence(policy_payload.get("blocks")):
        block = dict(raw)
        text = str(block.get("text") or "").strip()
        if not text or text in seen_texts:
            continue
        seen_texts.add(text)
        block["kind"] = "POLICY_EXPLANATION"
        mode = str(
            block.get("answer_mode")
            or policy_routing.get("answer_mode")
            or ""
        ).strip().upper()
        if mode in POLICY_ANSWER_MODE_VALUES:
            block["answer_mode"] = mode
        blocks.append(block)
    merged["blocks"] = blocks

    def merged_unique(field: str) -> list[str]:
        values: list[str] = []
        for source in (merged, policy_payload):
            raw = source.get(field)
            if not isinstance(raw, Sequence) or isinstance(
                raw, (str, bytes, bytearray)
            ):
                continue
            for item in raw:
                text = str(item).strip()
                if text and text not in values:
                    values.append(text)
        return values

    for field in (
        "candidate_refs",
        "fact_refs",
        "limitations",
    ):
        merged[field] = merged_unique(field)

    citations: list[dict[str, Any]] = []
    seen_evidence: set[str] = set()
    for source in (merged, policy_payload):
        for raw in _mapping_sequence(source.get("citations")):
            evidence_id = str(
                raw.get("evidence_id") or ""
            ).strip()
            if not evidence_id or evidence_id in seen_evidence:
                continue
            seen_evidence.add(evidence_id)
            citations.append(dict(raw))
    merged["citations"] = citations

    followups: list[str] = []
    for source in (merged, policy_payload):
        for raw in source.get("suggested_followups") or ():
            text = str(raw).strip()
            if text and text not in followups:
                followups.append(text)
    merged["suggested_followups"] = followups[:3]

    report_status = str(
        report_payload.get("status") or ""
    ).strip().upper()
    policy_status = str(
        policy_payload.get("status") or ""
    ).strip().upper()
    if "INSUFFICIENT_EVIDENCE" in {
        report_status,
        policy_status,
    }:
        merged["status"] = "INSUFFICIENT_EVIDENCE"
    elif (
        report_status == "ANSWERED"
        and policy_status == "ANSWERED"
    ):
        merged["status"] = "ANSWERED"
    else:
        merged["status"] = "PARTIAL_ANSWERED"

    policy_mode = str(
        policy_routing.get("answer_mode") or ""
    ).upper()
    policy_degraded = bool(
        policy_payload.get("degraded")
        and policy_mode
        == POLICY_ANSWER_MODE_DETERMINISTIC_FALLBACK
    )
    report_degraded = bool(report_payload.get("degraded"))
    merged["degraded"] = report_degraded or policy_degraded
    merged["degradation_reason"] = (
        str(report_payload.get("degradation_reason") or "")
        if report_degraded
        else (
            str(policy_payload.get("degradation_reason") or "")
            if policy_degraded
            else ""
        )
    )

    answer_lines: list[str] = []
    for block in blocks:
        text = str(block.get("text") or "").strip()
        if text and text not in answer_lines:
            answer_lines.append(text)
    for limitation in merged["limitations"]:
        if limitation not in answer_lines:
            answer_lines.append(limitation)
    merged["answer"] = "\n".join(answer_lines)
    return merged


def policy_answer_observability_attributes(
    payload: Mapping[str, Any],
) -> dict[str, str]:
    raw = payload.get("policy_answer_routing")
    routing = raw if isinstance(raw, Mapping) else {}
    mode = str(
        routing.get("answer_mode")
        or payload.get("answer_mode")
        or ""
    ).strip().upper()
    if mode not in POLICY_ANSWER_MODE_VALUES:
        return {}
    reason = str(
        routing.get("reason_code")
        or payload.get("routing_reason")
        or payload.get("degradation_reason")
        or mode
    ).strip().upper()
    scope_kind = str(
        routing.get("policy_scope_kind")
        or payload.get("policy_scope_kind")
        or "UNKNOWN"
    ).strip().upper()
    return {
        "routing_version": str(
            routing.get("routing_version")
            or payload.get("routing_version")
            or POLICY_ANSWER_ROUTING_VERSION
        ),
        "answer_mode": mode,
        "policy_scope_kind": scope_kind,
        "reason_code": reason,
    }


def _cross_year_reuse_boundary_policy_payload(
    *,
    result_version: UUID,
    parent_result_version: UUID,
    resolution: CandidateResolution,
    failure_reason: str,
    degraded: bool | None,
) -> dict[str, Any]:
    limitations = [_POLICY_CHARTER_SCOPE_LIMITATION]
    candidate_refs = (
        [resolution.candidate_ref]
        if resolution.status == "RESOLVED"
        and resolution.candidate_ref
        else []
    )
    is_degraded = (
        bool(failure_reason)
        if degraded is None
        else bool(degraded)
    )
    return {
        "result_version": str(result_version),
        "result_kind": "EXPLAIN_RESULT",
        "parent_result_version": str(parent_result_version),
        "answer": "\n".join(
            [
                _POLICY_CROSS_YEAR_REUSE_BOUNDARY_TEXT,
                *limitations,
            ]
        ),
        "status": "ANSWERED",
        "blocks": [{
            "kind": "SUMMARY",
            "text": _POLICY_CROSS_YEAR_REUSE_BOUNDARY_TEXT,
            "fact_refs": [],
            "evidence_ids": [],
        }],
        "candidate_refs": candidate_refs,
        "fact_refs": [],
        "citations": [],
        "limitations": limitations,
        "suggested_followups": [],
        "suggested_actions": [],
        "degraded": is_degraded,
        "degradation_reason": (
            failure_reason or "POLICY_DETERMINISTIC_FALLBACK"
            if is_degraded
            else ""
        ),
    }


def _deterministic_school_wide_policy_answer_payload(
    *,
    result_version: UUID,
    parent_result_version: UUID,
    fact_bundle: ReportFactBundle,
    resolution: CandidateResolution,
    failure_reason: str,
    query_text: str,
    extra_limitations: Sequence[str],
    degraded: bool | None,
) -> dict[str, Any] | None:
    citation_map = fact_bundle.citation_map
    policy_facts = [
        (index, fact)
        for index, fact in enumerate(fact_bundle.facts)
        if fact.fact_id.startswith("policy.evidence.")
    ]
    if not policy_facts:
        return None

    selected: list[
        tuple[
            int,
            ReportOverviewFact,
            ReportExplanationCitationView | None,
        ]
    ] = []
    for index, fact in policy_facts:
        citation = next(
            (
                citation_map[evidence_id]
                for evidence_id in fact.evidence_ids
                if evidence_id in citation_map
            ),
            None,
        )
        if not _policy_excerpt_is_safe(fact.text):
            continue
        selected.append((index, fact, citation))
        if len(selected) >= MAX_POLICY_EVIDENCE:
            break
    if not selected:
        return None

    selected.sort(
        key=lambda item: _policy_source_order_key(
            item[2].section_path if item[2] is not None else "",
            fallback=item[0],
            body=item[1].text,
        )
    )

    candidate_label = (
        resolution.candidate_labels[0]
        if resolution.status == "RESOLVED"
        and resolution.candidate_labels
        else "该院校"
    )
    blocks: list[dict[str, Any]] = []
    fact_refs: list[str] = []
    citations: list[dict[str, Any]] = []
    seen_evidence: set[str] = set()
    for index, (_, fact, citation) in enumerate(selected):
        body = _policy_fact_body_without_source(fact.text)
        text = (
            f"{candidate_label}招生章程中的录取规则如下：\n{body}"
            if index == 0
            else body
        )
        blocks.append({
            "kind": "SUMMARY" if index == 0 else "FACT",
            "text": text,
            "fact_refs": [fact.fact_id],
            "evidence_ids": list(fact.evidence_ids),
        })
        if fact.fact_id not in fact_refs:
            fact_refs.append(fact.fact_id)
        if citation is not None and citation.evidence_id not in seen_evidence:
            seen_evidence.add(citation.evidence_id)
            citations.append(_citation_dict(citation))

    source_summary = _policy_consolidated_source(
        citation
        for _, _, citation in selected
        if citation is not None
    )
    if source_summary:
        blocks[-1]["text"] += f"（来源：{source_summary}）"

    limitations: list[str] = [
        str(item).strip()
        for item in extra_limitations
        if isinstance(item, str) and item.strip()
    ]
    boundary = _POLICY_CHARTER_SCOPE_LIMITATION
    if boundary not in limitations:
        limitations.append(boundary)

    answer = "\n".join(
        [block["text"] for block in blocks]
        + list(_unique(limitations))
    )
    if _POLICY_CROSS_YEAR_QUESTION_PATTERN.search(query_text):
        answer = (
            "往年招生章程不能直接作为今年结论，"
            "也不能直接套用往年规则；"
            "应以当前高考年份对应的正式招生章程为准。\n"
            f"{answer}"
        )
    is_degraded = (
        bool(failure_reason)
        if degraded is None
        else bool(degraded)
    )
    candidate_refs = list(
        _unique(
            candidate_ref
            for _, fact, _ in selected
            for candidate_ref in fact.candidate_refs
        )
    )
    if (
        not candidate_refs
        and resolution.status == "RESOLVED"
        and resolution.candidate_ref
    ):
        candidate_refs.append(resolution.candidate_ref)
    return {
        "result_version": str(result_version),
        "result_kind": "EXPLAIN_RESULT",
        "parent_result_version": str(parent_result_version),
        "answer": answer,
        "status": "ANSWERED",
        "blocks": blocks,
        "candidate_refs": candidate_refs,
        "fact_refs": fact_refs,
        "citations": citations,
        "limitations": list(_unique(limitations)),
        "suggested_followups": [],
        "suggested_actions": [],
        "degraded": is_degraded,
        "degradation_reason": (
            failure_reason or "POLICY_DETERMINISTIC_FALLBACK"
            if is_degraded
            else ""
        ),
    }


def _policy_fact_body_without_source(text: str) -> str:
    cleaned = str(text or "").strip()
    marker = "（来源："
    if marker not in cleaned or not cleaned.endswith("）"):
        return cleaned
    return cleaned.rsplit(marker, 1)[0].rstrip()


def _policy_consolidated_source(
    citations: Iterable[ReportExplanationCitationView],
) -> str:
    by_label: dict[str, list[str]] = {}
    for citation in citations:
        label = str(citation.label or "").strip()
        section = str(citation.section_path or "").strip()
        if not label and not section:
            continue
        values = by_label.setdefault(label, [])
        if section and section not in values:
            values.append(section)
    parts: list[str] = []
    for label, sections in by_label.items():
        if label and sections:
            parts.append(f"{label}，{'、'.join(sections)}")
        elif label:
            parts.append(label)
        elif sections:
            parts.extend(sections)
    return "；".join(parts)


def _policy_source_order_key(
    section_path: str,
    *,
    fallback: int,
    body: str,
) -> tuple[int, int, int, str, int]:
    text = str(section_path or "")
    chapter = _policy_section_numeral(
        re.search(
            r"第([0-9零〇一二三四五六七八九十百]+)章",
            text,
        )
    )
    article = _policy_section_numeral(
        re.search(
            r"第([0-9零〇一二三四五六七八九十百]+)条",
            text,
        )
    )
    first_rule = re.search(
        r"(?:^|[\s：:])(\d+)[.．、]",
        str(body or ""),
    )
    return (
        chapter if chapter is not None else 9999,
        article if article is not None else 9999,
        int(first_rule.group(1)) if first_rule is not None else 9999,
        text,
        fallback,
    )


def _policy_section_numeral(
    match: re.Match[str] | None,
) -> int | None:
    if match is None:
        return None
    value = match.group(1)
    if value.isdigit():
        return int(value)
    digits = {
        "零": 0,
        "〇": 0,
        "一": 1,
        "二": 2,
        "三": 3,
        "四": 4,
        "五": 5,
        "六": 6,
        "七": 7,
        "八": 8,
        "九": 9,
    }
    total = 0
    current = 0
    for char in value:
        if char in digits:
            current = digits[char]
        elif char == "十":
            total += (current or 1) * 10
            current = 0
        elif char == "百":
            total += (current or 1) * 100
            current = 0
    return total + current


def _policy_fallback_fact_score(
    fact: ReportOverviewFact,
    *,
    query_text: str,
    candidate_major_names: Sequence[str],
) -> tuple[int, int, int, float]:
    text = fact.text
    hard, advisory = _policy_clause_classification(text)
    query_groups = policy_constraint_groups(query_text)
    group_matches = len(
        query_groups & policy_constraint_groups(text)
    )
    restriction_score = (2 if hard else 0) + (
        1 if advisory else 0
    )
    major_matches = sum(
        1
        for name in candidate_major_names
        if name and name in text
    )
    return (
        group_matches,
        restriction_score,
        major_matches,
        _policy_fact_model_match_score(query_text, text),
    )


def _deterministic_policy_fact_count(
    fact_bundle: ReportFactBundle | None,
    *,
    query_text: str,
) -> int:
    """只统计与当前问题同约束维度的政策事实。

    检索路可能同时返回总则、附则等背景条款；它们不能把本可确定性回答的
    单事实问题升级成“多事实归纳”。若同一约束维度存在多条同等强度的限制
    事实，仍返回大于 1 的数量并交给模型归纳。
    """
    if fact_bundle is None:
        return 0
    policy_facts = tuple(
        fact
        for fact in fact_bundle.facts
        if fact.fact_id.startswith("policy.evidence.")
    )
    if not policy_facts:
        return 0
    sanitized_query = sanitize_policy_search_query(
        query_text
    )
    required_groups = policy_constraint_groups(
        sanitized_query
    )
    candidates = list(policy_facts)
    if required_groups:
        exact = [
            fact
            for fact in policy_facts
            if required_groups.issubset(
                policy_constraint_groups(fact.text)
            )
        ]
        broadly = [
            fact
            for fact in policy_facts
            if required_groups
            & policy_constraint_groups(fact.text)
        ]
        candidates = exact or broadly or list(policy_facts)

    def restriction_score(
        fact: ReportOverviewFact,
    ) -> int:
        hard, advisory = _policy_clause_classification(
            fact.text
        )
        return (2 if hard else 0) + (1 if advisory else 0)

    specific_restrictions = [
        fact
        for fact in candidates
        if _POLICY_SPECIFIC_RESTRICTION_PATTERN.search(
            fact.text
        )
    ]
    if specific_restrictions:
        return len(specific_restrictions)
    max_restriction = max(
        restriction_score(fact)
        for fact in candidates
    )
    if max_restriction > 0:
        candidates = [
            fact
            for fact in candidates
            if restriction_score(fact) == max_restriction
        ]
    return len(candidates)


def _policy_clarification_payload(
    *,
    result_version: UUID,
    parent_result_version: UUID,
) -> dict[str, Any]:
    summary = (
        "请先明确当前报告中的院校专业组，"
        "再检索对应的招生章程或政策证据。"
    )
    return {
        "result_version": str(result_version),
        "result_kind": "EXPLAIN_RESULT",
        "parent_result_version": str(parent_result_version),
        "answer": summary,
        "status": "CLARIFICATION_REQUIRED",
        "blocks": [
            {
                "kind": "SUMMARY",
                "text": summary,
                "fact_refs": [],
                "evidence_ids": [],
            }
        ],
        "candidate_refs": [],
        "fact_refs": [],
        "citations": [],
        "limitations": [],
        "suggested_followups": [],
        "suggested_actions": [],
        "degraded": False,
        "degradation_reason": "",
    }


def _project_readonly_explanation_payload(
    payload: Mapping[str, Any],
    *,
    effective_mode: str,
    parent_payload: Mapping[str, Any],
    question: str,
    result_version: UUID,
    parent_result_version: UUID,
    eligibility_artifact: Mapping[str, Any] | None = None,
    resolved_candidate_ref: str = "",
    report_explain_contract_version: str = (
        CURRENT_REPORT_EXPLAIN_CONTRACT_VERSION
    ),
) -> dict[str, Any]:
    projected = dict(payload)
    projected["effective_mode"] = effective_mode
    projected["schema_version"] = (
        READONLY_EXPLANATION_SCHEMA_VERSION
    )
    raw_blocks = _mapping_sequence(projected.get("blocks"))
    citations = _mapping_sequence(projected.get("citations"))
    limitations = _string_tuple(projected.get("limitations"))
    report_skeleton: Mapping[str, Any] | None = None
    policy_routing = _mapping(
        projected.get("policy_answer_routing")
    )
    default_policy_mode = str(
        policy_routing.get("answer_mode") or ""
    ).strip().upper()
    if default_policy_mode not in POLICY_ANSWER_MODE_VALUES:
        default_policy_mode = ""

    blocks: list[dict[str, Any]] = []
    for raw in raw_blocks:
        text = str(raw.get("text") or "").strip()
        if not text:
            continue
        raw_kind = str(raw.get("kind") or "").strip()
        fact_refs = _string_tuple(raw.get("fact_refs"))
        evidence_ids = _string_tuple(raw.get("evidence_ids"))
        raw_answer_mode = str(
            raw.get("answer_mode") or ""
        ).strip().upper()
        if raw_answer_mode not in POLICY_ANSWER_MODE_VALUES:
            raw_answer_mode = ""
        if effective_mode == REPORT_EXPLANATION_EFFECTIVE_MODE:
            if raw_kind in {"SUMMARY", "REASON", "FACT"}:
                kind = "REPORT_EXPLANATION"
            elif raw_kind == "LIMITATION":
                kind = "BOUNDARY_NOTICE"
            elif raw_kind in {
                "REPORT_EXPLANATION",
                "POLICY_EXPLANATION",
                "STRUCTURED_FACT",
                "BOUNDARY_NOTICE",
            }:
                kind = raw_kind
            else:
                kind = "REPORT_EXPLANATION"
        else:
            if raw_kind in {
                "REPORT_EXPLANATION",
                "POLICY_EXPLANATION",
                "STRUCTURED_FACT",
                "BOUNDARY_NOTICE",
            }:
                kind = raw_kind
            elif raw_kind == "LIMITATION":
                kind = "BOUNDARY_NOTICE"
            else:
                has_policy_ref = any(
                    ref.startswith("policy.evidence.")
                    for ref in fact_refs
                )
                has_report_ref = any(
                    not ref.startswith("policy.evidence.")
                    for ref in fact_refs
                )
                if has_policy_ref and not has_report_ref:
                    kind = "POLICY_EXPLANATION"
                elif (
                    not fact_refs
                    and (
                        str(projected.get("status") or "")
                        == "INSUFFICIENT_EVIDENCE"
                        or "招生章程" in text
                        or "章程" in text
                    )
                ):
                    kind = "POLICY_EXPLANATION"
                else:
                    kind = "REPORT_EXPLANATION"
        projected_block: dict[str, Any] = {
            "kind": kind,
            "text": text,
            "fact_refs": list(fact_refs),
            "evidence_ids": list(evidence_ids),
        }
        if kind == "POLICY_EXPLANATION":
            answer_mode = raw_answer_mode or default_policy_mode
            if answer_mode:
                projected_block["answer_mode"] = answer_mode
        blocks.append(projected_block)

    if effective_mode == MIXED_READONLY_EFFECTIVE_MODE:
        has_report = any(
            block["kind"] == "REPORT_EXPLANATION"
            for block in blocks
        )
        if not has_report:
            report_payload: Mapping[str, Any] | None = None
            candidate_ref = resolved_candidate_ref.strip()
            if (
                not candidate_ref
                and _tier_explanation_requested(question)
            ):
                candidate_resolution = _resolve_candidate_question(
                    question,
                    parent_payload,
                )
                if candidate_resolution.status == "RESOLVED":
                    candidate_ref = (
                        candidate_resolution.candidate_ref
                    )
            contract = report_explain_prompt_contract(
                report_explain_contract_version
            )
            if (
                candidate_ref
                and contract.supports_tier_basis_skeleton
                and _tier_explanation_requested(question)
            ):
                tier_skeleton = _build_tier_explanation_skeleton(
                    result_version=result_version,
                    parent_result_version=parent_result_version,
                    payload=parent_payload,
                    candidate_ref=candidate_ref,
                    eligibility_artifact=eligibility_artifact,
                    question=question,
                    explains_safe_guard_basis=(
                        contract.explains_safe_guard_basis
                    ),
                )
                if tier_skeleton is not None:
                    report_payload = tier_skeleton.payload
            if report_payload is None:
                report_payload = build_deterministic_report_explanation(
                    result_version=result_version,
                    parent_result_version=parent_result_version,
                    question=question,
                    payload=parent_payload,
                    degraded=False,
                )
            report_skeleton = report_payload
            existing_texts = {
                str(block["text"])
                for block in blocks
            }
            report_blocks: list[dict[str, Any]] = []
            for raw in _mapping_sequence(
                report_payload.get("blocks")
            ):
                text = str(raw.get("text") or "").strip()
                if not text or text in existing_texts:
                    continue
                existing_texts.add(text)
                report_blocks.append({
                    "kind": "REPORT_EXPLANATION",
                    "text": text,
                    "fact_refs": _string_tuple(
                        raw.get("fact_refs")
                    ),
                    "evidence_ids": _string_tuple(
                        raw.get("evidence_ids")
                    ),
                })
            blocks = [*report_blocks, *blocks]

        if report_skeleton is not None:
            projected["candidate_refs"] = list(dict.fromkeys(
                [
                    *_string_tuple(
                        report_skeleton.get("candidate_refs")
                    ),
                    *_string_tuple(
                        projected.get("candidate_refs")
                    ),
                ]
            ))
            projected["fact_refs"] = list(dict.fromkeys(
                [
                    *_string_tuple(
                        report_skeleton.get("fact_refs")
                    ),
                    *_string_tuple(
                        projected.get("fact_refs")
                    ),
                ]
            ))

        has_policy = any(
            block["kind"] == "POLICY_EXPLANATION"
            for block in blocks
        )
        if not has_policy:
            policy_citations = [
                item
                for item in citations
                if str(
                    item.get("evidence_type") or ""
                ).upper() == "DOCUMENT"
            ]
            excerpt = (
                str(
                    policy_citations[0].get("excerpt")
                    or ""
                ).strip()
                if policy_citations
                else ""
            )
            if excerpt:
                policy_text = f"招生章程相关条款：{excerpt}"
                citation_evidence_id = str(
                    policy_citations[0].get("evidence_id")
                    or ""
                ).strip()
                evidence_ids = (
                    (citation_evidence_id,)
                    if citation_evidence_id
                    else ()
                )
            else:
                policy_text = _POLICY_NO_EVIDENCE_SUMMARY
                evidence_ids = ()
            if policy_text not in {
                block["text"] for block in blocks
            }:
                policy_block: dict[str, Any] = {
                    "kind": "POLICY_EXPLANATION",
                    "text": policy_text,
                    "fact_refs": [],
                    "evidence_ids": list(evidence_ids),
                }
                if default_policy_mode:
                    policy_block["answer_mode"] = (
                        default_policy_mode
                    )
                blocks.append(policy_block)

        if not any(
            block["kind"] == "BOUNDARY_NOTICE"
            for block in blocks
        ):
            boundary = next(
                (
                    item
                    for item in limitations
                    if "招生章程" in item
                    and (
                        "不代表" in item
                        or "不代替" in item
                    )
                ),
                _POLICY_CHARTER_SCOPE_LIMITATION,
            )
            blocks.append({
                "kind": "BOUNDARY_NOTICE",
                "text": boundary,
                "fact_refs": [],
                "evidence_ids": [],
            })

    projected["blocks"] = blocks
    if effective_mode == MIXED_READONLY_EFFECTIVE_MODE:
        answer_lines: list[str] = []
        for block in blocks:
            text = str(block.get("text") or "").strip()
            if text and text not in answer_lines:
                answer_lines.append(text)
        for limitation in limitations:
            if limitation not in answer_lines:
                answer_lines.append(limitation)
        if answer_lines:
            projected["answer"] = "\n".join(answer_lines)
    return projected


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _mapping_sequence(value: Any) -> list[Mapping[str, Any]]:
    if not isinstance(value, Sequence) or isinstance(
        value,
        (str, bytes, bytearray),
    ):
        return []
    return [item for item in value if isinstance(item, Mapping)]


def _string_tuple(value: Any) -> tuple[str, ...]:
    if not isinstance(value, Sequence) or isinstance(
        value,
        (str, bytes, bytearray),
    ):
        return ()
    return tuple(
        _unique(
            str(item).strip()
            for item in value
            if isinstance(item, str) and item.strip()
        )
    )


def _unique(values: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if value not in seen:
            seen.add(value)
            result.append(value)
    return result
