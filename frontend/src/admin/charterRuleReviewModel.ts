import type {
  CharterClauseContext,
  CharterMajorScopeCompilation,
  CharterRuleReviewBlocker,
  CharterRuleReviewCandidate,
  CharterRuleReviewFeedback,
  CharterRuleReviewSourceUnit,
  CharterV1ScopeExclusion,
} from "../api/types";

export interface CharterClause {
  clauseId: string;
  index: number;
  label: string;
  sectionPath: string;
  start: number;
  end: number;
  text: string;
  candidateIDs: string[];
  sourceUnitIDs?: string[];
  sourceUnit?: CharterRuleReviewSourceUnit;
  sourceUnits?: CharterRuleReviewSourceUnit[];
  context?: CharterClauseContext;
}

export interface FeedbackThread {
  latest: CharterRuleReviewFeedback;
  all: CharterRuleReviewFeedback[];
}

export function summarizeFeedbackThread(
  feedbacks: CharterRuleReviewFeedback[],
): FeedbackThread | null {
  if (!feedbacks.length) return null;
  const timestamp = (value: string): number => {
    const parsed = Date.parse(value);
    return Number.isFinite(parsed) ? parsed : 0;
  };
  const sorted = [...feedbacks].sort(
    (left, right) =>
      timestamp(right.created_at) - timestamp(left.created_at) ||
      right.feedback_id.localeCompare(left.feedback_id),
  );
  return {
    latest: sorted[0],
    all: sorted,
  };
}

export const DETERMINISTIC_UNSCOPED_HEALTH_ENFORCEMENT_DISPOSITION_SOURCE =
  "DETERMINISTIC_UNSCOPED_HEALTH_ENFORCEMENT";

export function reextractableSourceUnits(
  units: CharterRuleReviewSourceUnit[],
): CharterRuleReviewSourceUnit[] {
  return units.filter(
    (unit) =>
      unit.disposition === "UNSUPPORTED" &&
      unit.disposition_source !==
        DETERMINISTIC_UNSCOPED_HEALTH_ENFORCEMENT_DISPOSITION_SOURCE,
  );
}

export interface RuleTextSegment {
  text: string;
  highlighted: boolean;
}

export interface MajorScopeSummary {
  headline: string;
  categoryBreakdown: string;
  matchSummary: string;
}

export interface ParseQualityAttentionInput {
  status?: string;
  blocking_for_extraction?: boolean;
  blocking_for_completion?: boolean;
  counts?: {
    blocker?: number;
    warning?: number;
    info?: number;
  } | null;
  diagnostics?: unknown[] | null;
}

export function parseQualityNeedsAttention(
  quality: ParseQualityAttentionInput | null | undefined,
): boolean {
  if (!quality) return false;
  return (
    quality.status === "LEGACY_UNAVAILABLE" ||
    Boolean(quality.blocking_for_extraction) ||
    Boolean(quality.blocking_for_completion) ||
    (quality.counts?.blocker ?? 0) > 0 ||
    (quality.counts?.warning ?? 0) > 0 ||
    (quality.diagnostics?.length ?? 0) > 0
  );
}

export function summarizeMajorScope(
  compilation: CharterMajorScopeCompilation,
): MajorScopeSummary {
  const sourceCount = compilation.source_major_names?.length ?? 0;
  const offers = compilation.compiled_offers ?? [];
  const categoryCounts = new Map<string, number>();
  for (const offer of offers) {
    const category = offer.category || "未标注科类";
    categoryCounts.set(category, (categoryCounts.get(category) ?? 0) + 1);
  }
  const categoryBreakdown = categoryCounts.size
    ? [...categoryCounts.entries()]
        .sort(([left], [right]) => left.localeCompare(right, "zh-CN"))
        .map(([category, count]) => `${category} ${count}`)
        .join(" · ")
    : "无执行计划";
  if (compilation.compiled_scope_status === "NOT_APPLICABLE") {
    return {
      headline: `原文点名 ${sourceCount} 个专业，本省当前计划未招生`,
      categoryBreakdown,
      matchSummary: "规则不扩大为其他专业",
    };
  }
  const sourceLabel =
    compilation.scope_basis === "ALL_MAJORS_EXPLICIT"
      ? "全部招生专业"
      : `${sourceCount} 个原文专业`;
  const missing = compilation.missing_major_names?.length ?? 0;
  const ambiguous = compilation.ambiguous_major_names?.length ?? 0;
  return {
    headline: `${sourceLabel} → ${offers.length} 条执行计划`,
    categoryBreakdown,
    matchSummary:
      missing || ambiguous
        ? `缺失 ${missing} · 歧义 ${ambiguous}`
        : "全部原文专业已完成确定性映射",
  };
}

export type RuleSourceUnitFilter =
  | "all"
  | "unresolved"
  | "exceptions"
  | "out_of_v1_scope"
  | "evidence_invalid"
  | "hard_cue"
  | "zero_candidate";

export type MajorScopeFilter =
  | "all"
  | "scope_exception"
  | "all_majors_unconfirmed";

export function filterCandidatesByMajorScope(
  candidates: CharterRuleReviewCandidate[],
  filter: MajorScopeFilter,
): CharterRuleReviewCandidate[] {
  if (filter === "all") return candidates;
  return candidates.filter((candidate) => {
    const compilation = candidate.scope_compilation;
    if (!compilation) return false;
    if (filter === "all_majors_unconfirmed") {
      return (
        compilation.scope_basis === "ALL_MAJORS_EXPLICIT" &&
        compilation.compiled_scope_status === "NEEDS_REVIEW" &&
        !candidate.scope_confirmation
      );
    }
    return ["AMBIGUOUS", "NEEDS_REVIEW", "INVALID"].includes(
      compilation.compiled_scope_status,
    );
  });
}

export function majorScopeStatusLabel(status: string): string {
  return (
    {
      COMPILED: "专业范围已唯一编译",
      PARTIAL: "部分专业在当前计划存在",
      ALL_MAJORS: "已确认全部专业",
      NOT_APPLICABLE: "当前计划无对应专业",
      AMBIGUOUS: "专业身份冲突，禁止发布",
      NEEDS_REVIEW: "专业范围需人工处理",
      INVALID: "专业范围编译无效",
    }[status] ?? "专业范围状态未知"
  );
}

export function majorScopeBasisLabel(basis: string): string {
  return (
    {
      ALL_MAJORS_EXPLICIT: "原文明确全部专业",
      NAMED_MAJORS: "原文点名专业",
      MAJOR_GROUP: "原文专业组",
      NAMED_ACADEMIC_UNITS: "原文指定校内教学单位",
      SPECIAL_PLAN: "特殊计划",
      UNKNOWN: "范围未知",
    }[basis] ?? "范围依据未知"
  );
}

export function majorScopeHybridStatusLabel(status: string): string {
  return (
    {
      EXACT_MATCH: "模型与确定性范围一致",
      HYBRID_ADDED_LLM: "已补入模型发现且有原文依据的范围条目",
      HYBRID_ADDED_DETERMINISTIC: "已补入确定性代码发现的专业",
      NEEDS_REVIEW: "专业范围证据存在冲突，需要人工复核",
      DETERMINISTIC_ONLY: "仅使用确定性范围，模型未提供可比结果",
    }[status] ?? "专业范围核验状态未知"
  );
}

export function filterRuleSourceUnits(
  units: CharterRuleReviewSourceUnit[],
  filter: RuleSourceUnitFilter,
  blockers: CharterRuleReviewBlocker[] = [],
): CharterRuleReviewSourceUnit[] {
  return units.filter((unit) => {
    if (filter === "unresolved") return unit.disposition === "";
    if (filter === "exceptions") return unit.disposition === "UNSUPPORTED";
    if (filter === "out_of_v1_scope") {
      return unit.disposition === "OUT_OF_V1_SCOPE";
    }
    if (filter === "evidence_invalid") {
      return blockers.some(
        (blocker) =>
          blocker.source_unit_id === unit.unit_id ||
          unit.candidate_ids.includes(blocker.candidate_id),
      );
    }
    if (filter === "hard_cue") return unit.hard_cue;
    if (filter === "zero_candidate") {
      return unit.disposition === "" && unit.candidate_ids.length === 0;
    }
    return true;
  });
}

export function ruleSetStatusLabel(status: string): string {
  if (status === "REVIEW_READY") {
    return "待发布";
  }
  return (
    {
      PROJECTING: "正在生成省份投影",
      PUBLISHED: "已发布",
      FAILED: "生成失败",
      STALE: "已失效",
    }[status] ?? "状态未知"
  );
}

export function advisoryScopeLabel(
  scopeBasis: string,
  majorNames: string[],
): string {
  if (scopeBasis === "POLICY_SCOPED") {
    return "适用范围：按相关政策条款核对拟报专业";
  }
  if (scopeBasis === "ALL_MAJORS_EXPLICIT") {
    return "适用范围：全部专业";
  }
  return `适用范围：${majorNames.join("、")}`;
}

export function v1ScopeExclusionReasonLabel(
  reasonCode: string,
): string {
  if (reasonCode === "ART_SPECIAL_ADMISSION_OUT_OF_V1") {
    return "艺术类特殊招生，V1 暂不支持，不生成执行规则";
  }
  if (reasonCode === "SPORTS_SPECIAL_ADMISSION_OUT_OF_V1") {
    return "体育类特殊招生，V1 暂不支持，不生成执行规则";
  }
  if (reasonCode === "DIRECTED_ADMISSION_OUT_OF_V1") {
    return "定向类招生，V1 暂不支持，不生成执行规则";
  }
  return "超出 V1 普通本科支持范围，不生成执行规则";
}

export function v1ScopeExcludedMajorNames(
  exclusions:
    | readonly CharterV1ScopeExclusion[]
    | null
    | undefined,
): string[] {
  const names: string[] = [];
  for (const exclusion of exclusions ?? []) {
    for (const name of exclusion.major_names ?? []) {
      if (name && !names.includes(name)) names.push(name);
    }
  }
  return names;
}

export function activationStatusLabel(status: string): string {
  return (
    {
      PENDING: "未启用",
      ACTIVE: "已启用",
      SUSPENDED: "已暂停",
    }[status] ?? "状态未知"
  );
}

function chinesePolicyNumber(value: number): string {
  const digits = ["零", "一", "二", "三", "四", "五", "六", "七", "八", "九"];
  if (value < 10) return digits[value] ?? String(value);
  if (value === 10) return "十";
  if (value < 20) return `十${digits[value - 10]}`;
  if (value < 100) {
    const tens = Math.floor(value / 10);
    const ones = value % 10;
    return `${digits[tens]}十${ones ? digits[ones] : ""}`;
  }
  return String(value);
}

export function policyClausePathLabel(path: string): string {
  const match = path.trim().match(/^article-(\d+)(?:\/item-(\d+))?$/);
  if (!match) return "政策条款";
  const article = chinesePolicyNumber(Number(match[1]));
  return match[2]
    ? `第${article}条第${match[2]}项`
    : `第${article}条`;
}

export function sampleStatusLabel(status: string): string {
  return (
    {
      PENDING: "待复核",
      PASSED: "已通过",
      FAILED: "未通过",
      NOT_REQUIRED: "未抽检",
    }[status] ?? "状态未知"
  );
}

export function bindingQualityLabel(status: string): string {
  return (
    {
      CLEAN: "已完整匹配",
      HIGH_RISK: "需人工复核",
      EXCEPTION: "存在映射异常",
      PENDING: "待处理",
      NOT_APPLICABLE: "本省计划不招生",
      UNSUPPORTED_SPECIAL_PLAN: "仅命中当前版本不支持的专项计划",
      STALE: "已失效",
    }[status] ?? "状态未知"
  );
}

export function readinessBlockingLabel(reason: string): string {
  return (
    {
      EXTRACTION_LEGACY_READ_ONLY: "历史抽取批次只能查看",
      EXTRACTION_REVIEW_NOT_COMPLETED: "请先完成抽取审核",
      EVIDENCE_REVIEW_NOT_ATTESTED: "请先完成当前证据快照的审核签署",
      EVIDENCE_REVIEW_STALE: "审核证据已变化，需要重新审核",
      COVERAGE_UNIT_SET_EMPTY: "没有可用于完整性核对的条款",
      COVERAGE_LEDGER_MISSING: "缺少条款覆盖账本",
      COVERAGE_UNRESOLVED_UNITS: "仍有条款尚未处置",
      COVERAGE_HARD_CUE_UNRESOLVED: "仍有硬性要求条款尚未处置",
      COVERAGE_UNSUPPORTED_UNITS: "仍有条款无法转成规则",
      ADVISORY_REVIEW_PENDING: "资格风险提醒尚未审核",
      ADVISORY_EXTRACTION_MISSING: "提醒条款尚未形成结构化提醒",
      ADVISORY_BINDING_UNRESOLVED: "提醒专业范围无法绑定当前招生计划",
      ADVISORY_RESOLUTION_INCOMPLETE: "仍有资格提醒处置事项未完成",
      CHARTER_PUBLICATION_SUSPENDED: "章程发布已暂停",
      ADVISORY_POLICY_REFERENCE_UNRESOLVED:
        "提醒引用的政策条款尚未完成绑定",
      ADVISORY_POLICY_REFERENCE_STALE:
        "共享政策文件已更新，提醒依据需要重新审核",
      COVERAGE_NO_RULE_RATIONALE_MISSING: "无需规则的理由尚未填写",
      COVERAGE_ACCOUNTING_MISMATCH: "覆盖统计与条款明细不一致",
      RULE_SET_SOURCE_SNAPSHOT_MISMATCH: "规则集与原文快照不一致",
      REEXTRACTION_JOB_INCOMPLETE: "仍有重新抽取任务未完成",
      PARSE_QUALITY_BLOCKING: "章程解析存在阻断问题",
      RULE_SET_PROVINCES_REQUIRED: "请选择适用省份",
      RULE_SET_PROVINCE_UNAVAILABLE: "所选省份不在当前招生计划中",
      MAJOR_SCOPE_COMPILATION_MISSING: "规则尚未完成专业范围绑定",
      RULE_NOT_COMPILABLE: "规则尚未通过结构校验",
      RULE_MANUAL_REVIEW_REQUIRED: "规则仍需人工处理",
      HYBRID_MAJOR_SCOPE_NEEDS_REVIEW: "专业范围证据存在冲突，需要人工复核",
      HYBRID_MAJOR_SCOPE_CONFLICT: "模型与确定性专业范围存在冲突",
      UNVERIFIED_LLM_SCOPE: "模型提出的专业缺少原文依据",
      SCOPE_RELATION_CONFLICT: "专业范围关系互相冲突",
      INHERITANCE_UNRESOLVED: "继承的专业范围无法唯一确认",
      MAJOR_SCOPE_PLAN_MISSING: "部分原文专业未绑定到当前招生计划",
      NO_APPROVABLE_HARD_RULES: "当前章程没有可批准的硬规则",
      NO_PROJECTION: "尚未生成省份投影",
      PROJECTION_EXCEPTION: "存在专业映射异常",
      PROJECTION_PENDING: "省份投影尚未完成",
      PROJECTION_STALE: "省份投影已失效",
      SAMPLE_FAILED: "质量抽检未通过",
      HIGH_RISK_REVIEW_REQUIRED: "高风险规则需要人工复核",
      SAMPLE_NOT_PASSED: "抽样尚未全部通过",
      PROVINCE_PROJECTION_NOT_READY: "省份投影尚未全部就绪",
    }[reason] ?? "存在未完成的审核条件"
  );
}

export interface GroupedReviewBlocker {
  code: string;
  label: string;
  message: string;
  count: number;
  sourceUnitIDs: string[];
}

export function groupReviewBlockers(
  blockers: CharterRuleReviewBlocker[],
): GroupedReviewBlocker[] {
  const groups = new Map<string, GroupedReviewBlocker>();
  for (const blocker of blockers) {
    const current = groups.get(blocker.code);
    if (current) {
      current.count += 1;
      if (
        blocker.source_unit_id &&
        !current.sourceUnitIDs.includes(blocker.source_unit_id)
      ) {
        current.sourceUnitIDs.push(blocker.source_unit_id);
      }
      continue;
    }
    groups.set(blocker.code, {
      code: blocker.code,
      label: readinessBlockingLabel(blocker.code),
      message: blocker.message,
      count: 1,
      sourceUnitIDs: blocker.source_unit_id ? [blocker.source_unit_id] : [],
    });
  }
  return [...groups.values()];
}

export function humanizeReviewMessage(message: string): string {
  let result = message
    .split("ADMIN_STORE_UNAVAILABLE")
    .join("后台存储暂时不可用，请稍后重试")
    .split("ACADEMIC_UNIT_STILL_OFFERED_IN_PROVINCE")
    .join("当前省份招生计划仍包含该学院成员专业，不能确认未投放")
    .split("ADMIN_CONFLICT")
    .join("当前规则集状态已变化，请刷新后重试");
  for (const code of [
    "EXTRACTION_LEGACY_READ_ONLY",
    "EXTRACTION_REVIEW_NOT_COMPLETED",
    "EVIDENCE_REVIEW_NOT_ATTESTED",
    "EVIDENCE_REVIEW_STALE",
    "COVERAGE_UNIT_SET_EMPTY",
    "COVERAGE_LEDGER_MISSING",
    "COVERAGE_UNRESOLVED_UNITS",
    "COVERAGE_HARD_CUE_UNRESOLVED",
    "COVERAGE_UNSUPPORTED_UNITS",
    "ADVISORY_REVIEW_PENDING",
    "ADVISORY_EXTRACTION_MISSING",
    "ADVISORY_BINDING_UNRESOLVED",
    "ADVISORY_RESOLUTION_INCOMPLETE",
    "CHARTER_PUBLICATION_SUSPENDED",
    "ADVISORY_POLICY_REFERENCE_UNRESOLVED",
    "ADVISORY_POLICY_REFERENCE_STALE",
    "COVERAGE_NO_RULE_RATIONALE_MISSING",
    "COVERAGE_ACCOUNTING_MISMATCH",
    "RULE_SET_SOURCE_SNAPSHOT_MISMATCH",
    "REEXTRACTION_JOB_INCOMPLETE",
    "PARSE_QUALITY_BLOCKING",
    "RULE_SET_PROVINCES_REQUIRED",
    "RULE_SET_PROVINCE_UNAVAILABLE",
    "MAJOR_SCOPE_COMPILATION_MISSING",
    "RULE_NOT_COMPILABLE",
    "RULE_MANUAL_REVIEW_REQUIRED",
    "NO_APPROVABLE_HARD_RULES",
    "HYBRID_MAJOR_SCOPE_NEEDS_REVIEW",
    "HYBRID_MAJOR_SCOPE_CONFLICT",
    "UNVERIFIED_LLM_SCOPE",
    "SCOPE_RELATION_CONFLICT",
    "INHERITANCE_UNRESOLVED",
    "MAJOR_SCOPE_PLAN_MISSING",
  ]) {
    result = result.split(code).join(readinessBlockingLabel(code));
  }
  return result;
}

export function parseDiagnosticLabel(code: string): string {
  return (
    {
      EMPTY_BODY: "章程正文为空",
      BODY_LENGTH_ABNORMAL: "正文长度异常",
      ARTICLE_NUMBER_SEQUENCE_BROKEN: "条款编号不连续",
      DUPLICATE_DIRECTORY: "疑似重复目录",
      TABLE_RELATION_LOST: "表格结构可能丢失",
      PDF_HEADER_FOOTER_DETECTED: "检测到页眉页脚",
      PDF_READING_ORDER_UNCERTAIN: "PDF 阅读顺序可能不确定",
    }[code] ?? "其他解析问题"
  );
}

export function scopeDiagnosticLabel(code: string): string {
  return (
    {
      DETERMINISTIC_PHYSICAL_SCOPE_COMPILED: "确定性体检范围已匹配",
      DETERMINISTIC_PHYSICAL_SCOPE_INCOMPLETE: "确定性体检范围未完整匹配",
      ALL_MAJORS_EVIDENCE_REQUIRED: "全部专业适用需要明确依据",
      ALL_MAJORS_EXCEPTIONS_APPLIED: "已扣除全专业规则的例外范围",
      NAMED_MAJOR_EXCEPTIONS_APPLIED: "已扣除点名专业范围中的例外",
      AMBIGUOUS_GROUP_CONTEXT: "专业组上下文不唯一",
      MAJOR_GROUP_CONTEXT_COMPILED: "专业组范围已唯一匹配",
      ACADEMIC_UNIT_DEFERRED_TO_PROJECTION:
        "校内教学单位作用范围将在省份投影中确认",
      ACADEMIC_UNIT_NAME_REQUIRED: "缺少校内教学单位规范名称",
      MAJOR_SCOPE_MATCHED: "专业范围已匹配",
      MAJOR_SCOPE_UNKNOWN: "专业范围无法确定",
      NO_PLAN_MATCH: "当前招生计划没有对应专业",
    }[code] ?? "专业范围需要人工核对"
  );
}

const articlePattern =
  /第[一二三四五六七八九十百千零〇两0-9]+条(?:\s|$|[、：:])/g;
const chapterPattern = /^\s*(第[一二三四五六七八九十百千零〇两0-9]+章.*)$/;

function stableClauseID(index: number, text: string): string {
  let hash = 2166136261;
  for (let offset = 0; offset < text.length; offset += 1) {
    hash ^= text.charCodeAt(offset);
    hash = Math.imul(hash, 16777619);
  }
  return `clause_${index}_${(hash >>> 0).toString(16).padStart(8, "0")}`;
}

function chapterAt(fullText: string, offset: number): string {
  let chapter = "";
  for (const line of fullText.slice(0, offset).split(/\r?\n/)) {
    const match = chapterPattern.exec(line);
    if (match) chapter = match[1].trim();
  }
  return chapter;
}

export function splitCharterClauses(fullText: string): CharterClause[] {
  const matches = Array.from(fullText.matchAll(articlePattern));
  if (!matches.length) {
    const text = fullText.trim();
    if (!text) return [];
    return [
      {
        clauseId: stableClauseID(0, text),
        index: 0,
        label: "完整章程",
        sectionPath: "招生章程",
        start: fullText.indexOf(text),
        end: fullText.indexOf(text) + text.length,
        text,
        candidateIDs: [],
      },
    ];
  }
  const clauses: CharterClause[] = [];
  const prefaceEnd = matches[0].index ?? 0;
  const preface = fullText.slice(0, prefaceEnd).trim();
  if (preface) {
    clauses.push({
      clauseId: stableClauseID(0, preface),
      index: 0,
      label: "章程前言",
      sectionPath: chapterAt(fullText, prefaceEnd) || "章程前言",
      start: fullText.indexOf(preface),
      end: fullText.indexOf(preface) + preface.length,
      text: preface,
      candidateIDs: [],
    });
  }
  for (let index = 0; index < matches.length; index += 1) {
    const start = matches[index].index ?? 0;
    const end =
      index + 1 < matches.length
        ? (matches[index + 1].index ?? fullText.length)
        : fullText.length;
    const text = fullText.slice(start, end).trim();
    const label = matches[index][0].replace(/[\s、：:]$/, "").trim();
    const chapter = chapterAt(fullText, start);
    clauses.push({
      clauseId: stableClauseID(clauses.length, text),
      index: clauses.length,
      label,
      sectionPath: chapter ? `${chapter} > ${label}` : label,
      start,
      end: start + text.length,
      text,
      candidateIDs: [],
    });
  }
  return clauses;
}

export function mapCandidatesToClauses(
  clauses: CharterClause[],
  candidates: CharterRuleReviewCandidate[],
): CharterClause[] {
  return clauses.map((clause) => ({
    ...clause,
    candidateIDs: candidates
      .filter((candidate) => {
        const section = candidate.source_section.trim();
        if (!section) return clause.label === "章程前言";
        return (
          section.includes(clause.label) &&
          selectRuleClauseExcerpt(
            clause.text,
            candidate.normalized_rule_json,
          ) !== ""
        );
      })
      .map((candidate) => candidate.candidate_id),
  }));
}

export function visibleRuleCandidates(
  candidates: CharterRuleReviewCandidate[],
): CharterRuleReviewCandidate[] {
  const filtered = candidates
    .filter(
      (candidate) =>
        candidate.normalized_rule_json.trim() !== "" &&
        candidate.review_status !== "EXCLUDED" &&
        candidate.review_status !== "REJECTED" &&
        candidate.semantic_representative !== false &&
        !unresolvedLimitedProfessionalScope(candidate),
    )
    .slice()
    .sort((left, right) => {
      const created = left.created_at.localeCompare(right.created_at);
      return created || left.candidate_id.localeCompare(right.candidate_id);
    });
  return filtered;
}

export function selectRuleClauseExcerpt(
  clauseText: string,
  normalizedRuleJson: string,
): string {
  const tokens = ruleEvidenceTokens(normalizedRuleJson);
  if (!tokens.length) return "";
  const items = numberedRuleItems(clauseText);
  if (!items.length) {
    return tokens.some((token) => clauseText.includes(token))
      ? clauseText.trim()
      : "";
  }
  const selected = selectedRuleItemIndexes(items, tokens);
  return selected.length
    ? selected.map((index) => items[index].text.trim()).join("\n")
    : "";
}

export function clauseRuleTextSegments(
  clauseText: string,
  normalizedRuleJson: string,
): RuleTextSegment[] {
  const tokens = ruleEvidenceTokens(normalizedRuleJson);
  const items = numberedRuleItems(clauseText);
  if (!items.length) {
    return [
      {
        text: clauseText.trim(),
        highlighted: Boolean(tokens.length),
      },
    ];
  }
  const selected = new Set(selectedRuleItemIndexes(items, tokens));
  return items.map((item, index) => ({
    text: item.text.trim(),
    highlighted: selected.has(index),
  }));
}

function selectedRuleItemIndexes(
  items: RuleTextSegment[],
  tokens: string[],
): number[] {
  const selected = new Set<number>();
  items.forEach((item, index) => {
    const conditionBoundary = item.text.search(
      /不能录取|不予录取|不得录取|限报|不得报考/,
    );
    const condition =
      conditionBoundary >= 0
        ? item.text.slice(0, conditionBoundary)
        : item.text;
    if (!tokens.some((token) => condition.includes(token))) return;
    const inheritsPriorItems =
      /除同|除上述|前述|前款|前项/.test(item.text);
    const start = inheritsPriorItems ? 0 : index;
    for (let selectedIndex = start; selectedIndex <= index; selectedIndex += 1) {
      selected.add(selectedIndex);
    }
  });
  return [...selected].sort((left, right) => left - right);
}

function numberedRuleItems(clauseText: string): RuleTextSegment[] {
  const normalized = clauseText.replace(/\r\n?/g, "\n");
  const indexes = Array.from(
    normalized.matchAll(/^[ \t]*\d+[.、][ \t]*/gm),
  ).map((match) => match.index ?? -1);
  if (indexes.length < 2) return [];
  const items: RuleTextSegment[] = [];
  for (let index = 0; index < indexes.length; index += 1) {
    const start = indexes[index];
    const end =
      index + 1 < indexes.length ? indexes[index + 1] : normalized.length;
    items.push({
      text: normalized.slice(start, end).trim(),
      highlighted: false,
    });
  }
  return items;
}

function ruleEvidenceTokens(normalizedRuleJson: string): string[] {
  if (!normalizedRuleJson) return [];
  let rule: unknown;
  try {
    rule = JSON.parse(normalizedRuleJson) as unknown;
  } catch {
    return [];
  }
  if (!rule || typeof rule !== "object" || Array.isArray(rule)) return [];
  const record = rule as Record<string, unknown>;
  const tokens = new Set<string>();
  const field = String(record.field ?? "");
  const ruleType = String(record.rule_type ?? "");
  const expression = record.expression;
  if (ruleType === "SUBJECT_REQUIREMENT") {
    for (const token of ["选科", "首选科目", "再选科目", "科目要求"]) {
      tokens.add(token);
    }
  }
  if (expression && typeof expression === "object" && !Array.isArray(expression)) {
    const node = expression as Record<string, unknown>;
    const nodeField = String(node.field ?? "");
    if (nodeField === "physical_exam.color_vision") {
      if (String(node.value ?? "").toUpperCase() === "COLOR_WEAK") {
        tokens.add("色弱");
        tokens.add("轻度色觉异常");
      } else if (String(node.value ?? "").toUpperCase() === "COLOR_BLIND") {
        tokens.add("色盲");
        tokens.add("色觉异常II度");
        tokens.add("色觉异常Ⅱ度");
      }
    } else if (nodeField === "physical_exam.color_discrimination") {
      tokens.add("不能准确识别");
      tokens.add("颜色");
    } else if (nodeField === "foreign_language") {
      const language = String(node.value ?? "");
      if (language.toUpperCase() === "ENGLISH" || language === "英语") {
        tokens.add("英语");
        tokens.add("外语语种");
      } else if (language.trim()) {
        tokens.add(language.trim());
        tokens.add("外语语种");
      }
    } else if (nodeField === "graduate_status") {
      tokens.add("应届");
      tokens.add("往届");
      tokens.add("毕业");
    } else if (nodeField === "gender") {
      tokens.add("性别");
      tokens.add("男生");
      tokens.add("女生");
      tokens.add("男性");
      tokens.add("女性");
    } else if (nodeField === "household_province") {
      tokens.add("户籍");
      tokens.add("生源地");
    } else if (
      nodeField.startsWith("single_subject_scores.") ||
      nodeField === "foreign_language" ||
      nodeField === "subjects"
    ) {
      const subject = String(nodeField.split(".").pop() ?? "");
      if (subject) tokens.add(subject);
    }
    if (typeof node.value === "number") {
      tokens.add(String(node.value));
    }
  }
  return [...tokens].filter(Boolean);
}

function unresolvedLimitedProfessionalScope(
  candidate: CharterRuleReviewCandidate,
): boolean {
  if (candidate.compile_status !== "NEEDS_REVIEW") return false;
  let rule: Record<string, unknown>;
  try {
    const parsed = JSON.parse(candidate.normalized_rule_json) as unknown;
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
      return false;
    }
    rule = parsed as Record<string, unknown>;
  } catch {
    return false;
  }
  const scope =
    rule.scope && typeof rule.scope === "object" && !Array.isArray(rule.scope)
      ? (rule.scope as Record<string, unknown>)
      : {};
  if (
    String(scope.major_group ?? "").trim() !== "" ||
    String(scope.major_code ?? "").trim() !== "" ||
    (Array.isArray(scope.major_codes) && scope.major_codes.length > 0)
  ) {
    return false;
  }
  const source = candidate.source_text;
  if (/全校所有专业|所有专业/.test(source)) return false;
  return /定向就业专业|专项计划|只录取[^。；]{0,80}专业|仅限[^。；]{0,80}专业/.test(
    source,
  );
}

