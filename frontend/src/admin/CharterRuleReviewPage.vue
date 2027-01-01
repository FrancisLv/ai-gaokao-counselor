<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref } from "vue";

import {
  activateCharterRuleSetProvince,
  approveCharterRuleSet,
  confirmAdminCharterRuleAllMajors,
  createAdminCharterAdvisoryResolutionCase,
  GatewayError,
  getAdminBatch,
  getCharterRuleSetReadiness,
  getAdminCharterRuleReview,
  getAdminSession,
  getLatestCharterRuleSet,
  listAvailableCharterRuleProvinces,
  listAdminBatches,
  publishCharterRuleSet,
  publishAdminRuleExtractionSkill,
  retryAdminRuleReextractionJob,
  reviewAdminCharterEligibilityAdvisory,
  reviewAdminCharterGlobalHealthPrerequisite,
  setAdminCharterPublicationSuspension,
  setAdminCharterRuleSourceUnitDisposition,
  submitAdminRuleExtractionFeedback,
  suspendCharterRuleSetProvince,
  transitionAdminCharterAdvisoryResolutionCase,
} from "../api/gateway";
import type {
  AdminExtractionBatch,
  AdminCharterRuleSet,
  AdminCharterRuleSetProvinceReadiness,
  AdminCharterRuleSetReadiness,
  AdminSession,
  CharterClauseContext,
  CharterParseDiagnostic,
  CharterAdvisoryResolutionCase,
  CharterEligibilityAdvisory,
  CharterGlobalHealthPrerequisite,
  CharterRuleReview,
  CharterRuleReviewBlocker,
  CharterRuleReviewCandidate,
  CharterRuleReviewEvidence,
  CharterRuleReviewFeedback,
  CharterRuleReviewSourceUnit,
  CharterV1ScopeExclusion,
} from "../api/types";
import OperationErrorDialog from "../components/OperationErrorDialog.vue";
import {
  loginHrefFor,
  useOperationErrorDialog,
} from "../components/operationError";
import AdminHeader from "./AdminHeader.vue";
import ClauseEvidenceDisclosure from "./ClauseEvidenceDisclosure.vue";
import {
  extractionFailureLabel,
  extractionFailureSummary,
  extractionFailureTechnical,
} from "./extractionFailure";
import RuleBindingSamplingPanel from "./RuleBindingSamplingPanel.vue";
import {
  advisoryScopeLabel,
  mapCandidatesToClauses,
  activationStatusLabel,
  groupReviewBlockers,
  humanizeReviewMessage,
  parseDiagnosticLabel,
  parseQualityNeedsAttention,
  policyClausePathLabel,
  readinessBlockingLabel,
  reextractableSourceUnits,
  ruleSetStatusLabel,
  splitCharterClauses,
  summarizeFeedbackThread,
  v1ScopeExclusionReasonLabel,
  visibleRuleCandidates,
  clauseRuleTextSegments,
  filterRuleSourceUnits,
  majorScopeHybridStatusLabel,
  type CharterClause,
  type FeedbackThread,
  type RuleSourceUnitFilter,
} from "./charterRuleReviewModel";
import { explainRule } from "./ruleExplanation";
import {
  evidenceTextSegments,
  highlightRuleEvidence,
  type RuleEvidenceSegment,
} from "./ruleEvidence";

const session = ref<AdminSession>({ roles: [] });
const batches = ref<AdminExtractionBatch[]>([]);
const selectedBatch = ref<AdminExtractionBatch | null>(null);
const review = ref<CharterRuleReview | null>(null);
const latestRuleSet = ref<AdminCharterRuleSet | null>(null);
const ruleSetReadiness = ref<AdminCharterRuleSetReadiness | null>(null);
const provinceReasons = ref<Record<string, string>>({});
const availableProvinces = ref<string[]>([]);
const selectedProvinces = ref<string[]>([]);
const selectedDocumentID = ref("");
const selectedCandidateID = ref("");
const selectedClauseID = ref("");
const selectedAdvisoryClauseIDs = ref<string[]>([]);
const charterPanel = ref<HTMLElement | null>(null);
const rulesPanel = ref<HTMLElement | null>(null);
const unitFilter = ref<RuleSourceUnitFilter>("all");
const parseDiagnosticFilter = ref<"ALL" | "BLOCKER" | "WARNING" | "INFO">(
  "ALL",
);
const skillOpen = ref(false);
const samplingOpen = ref(false);
const prefilterEfficiencyExpanded = ref(false);
const busy = ref(false);
const backgroundError = ref("");
const provinceValidationError = ref("");
const ruleSetContextFailed = ref(false);
const notice = ref("");
const authRequired = ref(false);
const {
  operationError,
  showOperationError,
  clearOperationError,
} = useOperationErrorDialog({
  loginHref: loginHrefFor("admin"),
  humanize: (cause, message) =>
    humanizeReviewMessage(cause instanceof Error ? cause.message : message),
});
const feedbackKind = ref<
  "WRONG_RULE" | "MISSING_RULE" | "MISSING_ADVISORY" | ""
>("");
const feedbackCandidate = ref<CharterRuleReviewCandidate | null>(null);
const feedbackClause = ref<CharterClause | null>(null);
const feedbackSourceUnitID = ref("");
const feedbackReasonCode = ref("");
const feedbackNote = ref("");
const feedbackEvidenceIDs = ref<string[]>([]);
const feedbackSubmitting = ref(false);
const feedbackValidationError = ref("");
const feedbackResult = ref<{
  status: "success" | "failure";
  title: string;
  message: string;
  detail: string;
} | null>(null);
const exceptionUnit = ref<CharterRuleReviewSourceUnit | null>(null);
type ExceptionDisposition =
  | "NO_RULE_EXPLAINED"
  | "OUT_OF_V1_SCOPE"
  | "MANUAL_EXCLUSION";
const exceptionDisposition = ref<ExceptionDisposition | "">("");
const exceptionReasonCode = ref<
  "PROFILE_FIELD_UNSUPPORTED" | "PLAN_MAJOR_NOT_OFFERED"
>("PROFILE_FIELD_UNSUPPORTED");
const exceptionMajorNames = ref("");
const exceptionNote = ref("");
const exceptionSubmitting = ref(false);
const exceptionError = ref("");
const exceptionResult = ref<{
  success: boolean;
  title: string;
  message: string;
} | null>(null);
let pollTimer: ReturnType<typeof setInterval> | null = null;
let pollInFlight = false;
let advisoryReviewRefreshTimer: number | null = null;
let reviewInteractionVersion = 0;
let reviewLoadVersion = 0;
const trackedBatchStatuses = [
  "EXTRACTING",
  "REVIEW_READY",
  "REVIEWING",
] as const;
const sourceUnitFilters: Array<{
  value: RuleSourceUnitFilter;
  label: string;
}> = [
  { value: "all", label: "全部条款" },
  { value: "unresolved", label: "未完成核对" },
  { value: "exceptions", label: "自动抽取失败" },
  { value: "out_of_v1_scope", label: "超出 V1 范围" },
  { value: "evidence_invalid", label: "证据待核对" },
  { value: "hard_cue", label: "重点条款" },
  { value: "zero_candidate", label: "无规则且未说明" },
];
const parseDiagnosticFilters = ["ALL", "BLOCKER", "WARNING", "INFO"] as const;

const canReview = computed(() =>
  session.value.roles.includes("RULE_REVIEWER"),
);
const canPublish = computed(() =>
  session.value.roles.includes("RULE_PUBLISHER"),
);
const canGovernData = computed(() =>
  session.value.roles.includes("DATA_GOVERNANCE"),
);
const candidates = computed(() =>
  visibleRuleCandidates(
    review.value?.candidates ?? [],
  ),
);
const advisories = computed(() => review.value?.advisories ?? []);
const globalHealthPrerequisites = computed(
  () => review.value?.global_health_prerequisites ?? [],
);
const pendingAdvisoryCount = computed(
  () =>
    advisories.value.filter(
      (advisory) => advisory.review_status === "PENDING",
    ).length,
);
const pendingGlobalHealthCount = computed(
  () =>
    globalHealthPrerequisites.value.filter(
      (prerequisite) =>
        prerequisite.review_status === "PENDING_REVIEW" ||
        prerequisite.dependency_status === "STALE",
    ).length,
);
const resolutionCases = computed(
  () => review.value?.resolution_cases ?? [],
);
const activeResolutionCases = computed(() =>
  resolutionCases.value.filter((item) => item.status !== "RESOLVED"),
);
const publicationSuspension = computed(
  () => review.value?.publication_suspension ?? null,
);
const advisoryUnderReview = ref<CharterEligibilityAdvisory | null>(null);
const advisoryDecision = ref<"APPROVED" | "REJECTED" | "IGNORED">(
  "APPROVED",
);
const advisoryReviewNote = ref("");
const advisorySubmitting = ref(false);
const advisoryError = ref("");
const advisoryReviewKey = ref("");
const advisoryResult = ref<{
  title: string;
  message: string;
} | null>(null);
type GlobalHealthReviewDecision =
  | "VERIFIED_NATIONAL_BASELINE"
  | "APPROVED_SCHOOL_SPECIFIC"
  | "REJECTED";
const globalHealthUnderReview = ref<CharterGlobalHealthPrerequisite | null>(
  null,
);
const globalHealthDecision = ref<GlobalHealthReviewDecision>(
  "APPROVED_SCHOOL_SPECIFIC",
);
const globalHealthReviewNote = ref("");
const globalHealthSubmitting = ref(false);
const globalHealthError = ref("");
const globalHealthReviewKey = ref("");
const refreshAfterAdvisoryResult = ref(false);
const resolutionDialog = ref<{
  mode: "CREATE" | "TRANSITION" | "SUSPENSION";
  title: string;
  description: string;
  advisory?: CharterEligibilityAdvisory;
  caseKind?: "POLICY_GOVERNANCE" | "PLAN_BINDING_RESOLUTION";
  caseItem?: CharterAdvisoryResolutionCase;
  action?:
    | "START"
    | "RESOLVE"
    | "UNRESOLVABLE"
    | "REVIEW_ACCEPT"
    | "REOPEN";
  suspended?: boolean;
  note: string;
  submitting: boolean;
  error: string;
} | null>(null);
const charterApprovalBlockers = computed(() => {
  if (!review.value?.readiness) return [];
  const compositeSignatureBlockerCodes = new Set([
    "EXTRACTION_REVIEW_NOT_COMPLETED",
    "EVIDENCE_REVIEW_NOT_ATTESTED",
    "EVIDENCE_REVIEW_STALE",
  ]);
  return groupReviewBlockers(
    review.value.readiness.blockers.filter(
      (blocker) =>
        blocker.stage === "RULE_SET_APPROVAL" &&
        blocker.severity === "BLOCKER" &&
        !compositeSignatureBlockerCodes.has(blocker.code),
    ),
  );
});
const clauses = computed<CharterClause[]>(() => {
  const current = review.value;
  if (!current) return [];
  if (!current.source_units.length) {
    return mapCandidatesToClauses(
      splitCharterClauses(current.full_text),
      candidates.value,
    );
  }
  if (unitFilter.value === "all") {
    return mergeSourceUnitsWithFullCharter(
      current.full_text,
      current.source_units,
      candidates.value,
      current.clause_contexts ?? [],
    );
  }
  return groupRuleSourceUnits(
    filterRuleSourceUnits(
      current.source_units,
      unitFilter.value,
      current.review_blockers,
    ),
    current.clause_contexts ?? [],
  ).map((group, index) =>
    sourceUnitClause(
      group,
      index,
      current.clause_contexts ?? [],
    ),
  );
});

function displayedContextUnitKeys(
  contexts: CharterClauseContext[],
): Map<string, string> {
  const keys = new Map<string, string>();
  for (const context of contexts) {
    if (
      context.members.length <= 1 ||
      (context.grouping_basis !== "SECTION_GROUP" &&
        context.grouping_version !==
          "complete-clause-context-v3")
    ) {
      continue;
    }
    const key = `clause-context:${context.context_id}`;
    for (const member of context.members) {
      keys.set(member.unit_id, key);
    }
  }
  return keys;
}

function groupRuleSourceUnits(
  units: CharterRuleReviewSourceUnit[],
  contexts: CharterClauseContext[] = [],
): CharterRuleReviewSourceUnit[][] {
  const contextKeys = displayedContextUnitKeys(contexts);
  return Array.from(
    units.reduce<Map<string, CharterRuleReviewSourceUnit[]>>(
    (items, unit) => {
      const key =
        contextKeys.get(unit.unit_id) ||
        unit.clause_group_id ||
        unit.unit_id;
      items.set(key, [...(items.get(key) ?? []), unit]);
      return items;
    },
    new Map(),
    ).values(),
  );
}

function mergeSourceUnitsWithFullCharter(
  fullText: string,
  units: CharterRuleReviewSourceUnit[],
  ruleCandidates: CharterRuleReviewCandidate[],
  contexts: CharterClauseContext[] = [],
): CharterClause[] {
  const clauses = mapCandidatesToClauses(
    splitCharterClauses(fullText),
    ruleCandidates,
  );
  if (
    clauses.length === 1 &&
    clauses[0].label === "完整章程" &&
    units.length > 0
  ) {
    return groupRuleSourceUnits(units, contexts)
      .map((group, index) =>
        sourceUnitClause(group, index, contexts),
      )
      .sort(
        (left, right) =>
          left.start - right.start || left.end - right.end,
      )
      .map((clause, index) => ({ ...clause, index }));
  }
  const unmatched: CharterClause[] = [];
  for (const [index, group] of groupRuleSourceUnits(
    units,
    contexts,
  ).entries()) {
    const sourceClause = sourceUnitClause(group, index, contexts);
    const article = articleLabelFromSection(sourceClause.sectionPath);
    const target = article
      ? clauses.find((clause) => clause.label === article)
      : undefined;
    if (!target) {
      unmatched.push(sourceClause);
      continue;
    }
    const mergedSourceUnits = Array.from(
      new Map(
        [
          ...(target.sourceUnits ?? []),
          ...(sourceClause.sourceUnits ?? []),
        ].map((unit) => [unit.unit_id, unit]),
      ).values(),
    );
    target.sourceUnits = mergedSourceUnits;
    target.sourceUnit = sourceUnitClause(
      mergedSourceUnits,
      target.index,
    ).sourceUnit;
    target.sourceUnitIDs = mergedSourceUnits.map(
      (unit) => unit.unit_id,
    );
    target.candidateIDs = [
      ...new Set([
        ...target.candidateIDs,
        ...sourceClause.candidateIDs,
      ]),
    ];
    if (sourceClause.context) {
      target.context = sourceClause.context;
    }
  }
  const attachmentClauses = unmatched.filter((clause) =>
    Boolean(attachmentLabelAt(fullText, clause.start)),
  );
  const otherClauses = unmatched.filter(
    (clause) => !attachmentLabelAt(fullText, clause.start),
  );
  if (attachmentClauses.length) {
    const attachmentStart = Math.min(
      ...attachmentClauses.map((clause) => clause.start),
    );
    const containing = clauses.find(
      (clause) =>
        clause.start < attachmentStart && clause.end > attachmentStart,
    );
    if (containing) {
      const text = fullText.slice(containing.start, attachmentStart).trim();
      containing.text = text;
      containing.end = containing.start + text.length;
    }
  }
  return [
    ...clauses,
    ...otherClauses,
    ...mergeAttachmentClauses(fullText, attachmentClauses),
  ]
    .sort((left, right) => left.start - right.start)
    .map((clause, index) => ({ ...clause, index }));
}

function mergeAttachmentClauses(
  fullText: string,
  unmatched: CharterClause[],
): CharterClause[] {
  const grouped = new Map<string, CharterClause[]>();
  for (const clause of unmatched) {
    const label = attachmentLabelAt(fullText, clause.start);
    grouped.set(label, [...(grouped.get(label) ?? []), clause]);
  }
  return Array.from(grouped.entries()).map(([label, group]) => {
    const start = Math.min(...group.map((clause) => clause.start));
    const end = Math.max(...group.map((clause) => clause.end));
    const text = fullText.slice(start, end).trim();
    const sourceUnits = group
      .flatMap((clause) => clause.sourceUnits ?? [])
      .filter(
        (unit, index, items) =>
          items.findIndex((item) => item.unit_id === unit.unit_id) ===
          index,
      );
    const first = sourceUnits[0];
    const candidateIDs = [
      ...new Set(group.flatMap((clause) => clause.candidateIDs)),
    ];
    const sourceUnitIDs = [
      ...new Set(group.flatMap((clause) => clause.sourceUnitIDs ?? [])),
    ];
    const dispositions = new Set(
      sourceUnits.map((unit) => unit.disposition),
    );
    const failure = sourceUnits.find((unit) => unit.failure_code);
    const sourceUnit: CharterRuleReviewSourceUnit | undefined = first
      ? {
          ...first,
          text,
          candidate_ids: candidateIDs,
          hard_cue: sourceUnits.some((unit) => unit.hard_cue),
          hard_cue_kinds: [
            ...new Set(
              sourceUnits.flatMap((unit) => unit.hard_cue_kinds),
            ),
          ],
          disposition:
            dispositions.size === 1 ? first.disposition : "",
          failure_code: failure?.failure_code,
          failure_message: failure?.failure_message,
          attempt_count: Math.max(
            0,
            ...sourceUnits.map((unit) => unit.attempt_count ?? 0),
          ),
          split_depth: Math.max(
            0,
            ...sourceUnits.map((unit) => unit.split_depth ?? 0),
          ),
        }
      : undefined;
    return {
      clauseId: `attachment_${label}_${start}`,
      index: 0,
      label,
      sectionPath: label,
      start,
      end,
      text,
      candidateIDs,
      sourceUnitIDs,
      sourceUnit,
      sourceUnits,
    };
  });
}

function attachmentLabelAt(fullText: string, start: number): string {
  const pattern = /附件\s*([一二三四五六七八九十百千万0-9]+)?\s*[：:]/g;
  let label = "";
  for (const match of fullText
    .slice(0, Math.min(fullText.length, start + 32))
    .matchAll(pattern)) {
    label = `附件${match[1] ?? ""}`;
  }
  return label;
}

function articleLabelFromSection(sectionPath: string): string {
  return (
    sectionPath.match(/第[一二三四五六七八九十百千零〇两0-9]+条/)?.[0] ??
    ""
  );
}

const coverage = computed(() => review.value?.coverage ?? null);
const clauseContexts = computed<CharterClauseContext[]>(
  () => review.value?.clause_contexts ?? [],
);
const clauseContextGroupingVersion = computed(
  () => clauseContexts.value[0]?.grouping_version ?? "",
);
const prefilterEfficiency = computed(
  () => review.value?.prefilter_efficiency ?? null,
);
const parseQuality = computed(() => review.value?.parse_quality ?? null);
const parseQualityNeedsAttentionValue = computed(() =>
  parseQualityNeedsAttention(parseQuality.value),
);
const coverageNeedsAttention = computed(() => {
  const current = coverage.value;
  if (!current) return false;
  return (
    current.unresolved_units > 0 ||
    current.unresolved_zero_candidate_units > 0 ||
    current.unsupported_units > 0
  );
});
const charterApprovalNeedsAttention = computed(
  () =>
    Boolean(review.value) &&
    (
      review.value!.document_review_status === "COMPLETED" ||
      review.value!.readiness.can_complete_review
    ),
);
const filteredParseDiagnostics = computed(() => {
  const diagnostics = review.value?.parse_quality.diagnostics ?? [];
  if (parseDiagnosticFilter.value === "ALL") return diagnostics;
  return diagnostics.filter(
    (diagnostic) => diagnostic.severity === parseDiagnosticFilter.value,
  );
});
const candidateByID = computed(
  () =>
    new Map(
      candidates.value.map((candidate) => [
        candidate.candidate_id,
        candidate,
      ]),
    ),
);
const ruleReferenceByKey = computed(() => {
  const exact = new Map<string, CandidateRuleScopeReference>();
  const normalized = new Map<
    string,
    CandidateRuleScopeReference | null
  >();
  candidates.value.forEach((candidate, index) => {
    const rule = parsedNormalizedReviewRule(candidate);
    const key = String(rule.rule_key ?? "").trim();
    if (!key) return;
    const reference: CandidateRuleScopeReference = {
      candidateID: candidate.candidate_id,
      label: `R${index + 1}`,
      title: candidateRuleShortTitle(rule),
    };
    exact.set(key, reference);
    const aliasKey = normalizedRuleReferenceKey(key);
    if (!aliasKey) return;
    if (!normalized.has(aliasKey)) {
      normalized.set(aliasKey, reference);
      return;
    }
    const existing = normalized.get(aliasKey);
    if (existing && existing.candidateID !== reference.candidateID) {
      normalized.set(aliasKey, null);
    }
  });
  return { exact, normalized };
});
const selectedCandidate = computed(
  () => candidateByID.value.get(selectedCandidateID.value) ?? null,
);
const activeJobs = computed(
  () =>
    review.value?.jobs.filter(
      (job) => job.status === "QUEUED" || job.status === "RUNNING",
    ) ?? [],
);
const reviewBlockers = computed(() => review.value?.review_blockers ?? []);
const reviewBlockerGroups = computed(() =>
  groupReviewBlockers(reviewBlockers.value),
);
const blockingJobs = computed(
  () =>
    review.value?.jobs.filter((job) => job.status !== "SUCCEEDED") ?? [],
);
const reasonOptions = computed(() =>
  (review.value?.feedback_reason_options ?? []).filter(
    (option) => option.kind === feedbackKind.value,
  ),
);
const selectedReasonDescription = computed(
  () =>
    reasonOptions.value.find(
      (option) => option.code === feedbackReasonCode.value,
    )?.description ?? "",
);
const feedbackSourceUnits = computed(() => {
  if (feedbackKind.value !== "MISSING_ADVISORY") return [];
  const clause = feedbackClause.value;
  if (!clause) return [];
  return advisoryReextractionUnits(clause);
});
const feedbackTargetText = computed(() => {
  const clause = feedbackClause.value;
  if (!clause) return "";
  const targetUnit = clauseSourceUnits(clause).find(
    (unit) => unit.unit_id === feedbackSourceUnitID.value,
  );
  if (targetUnit) {
    return targetUnit.text;
  }
  if (feedbackKind.value === "MISSING_ADVISORY") {
    return feedbackSourceUnits.value[0]?.text ?? clause.text;
  }
  return clause.text;
});
const feedbackTitle = computed(() => {
  if (feedbackKind.value === "MISSING_ADVISORY") {
    return "重新抽取资格风险提醒";
  }
  if (
    feedbackKind.value === "MISSING_RULE" &&
    feedbackSourceUnitID.value
  ) {
    return "重新抽取该子项规则";
  }
  if (feedbackReasonCode.value === "MISSING_SCOPE") {
    return "重新抽取提醒范围";
  }
  if (feedbackKind.value === "WRONG_RULE") {
    return "反馈这条规则抽取错误";
  }
  return "反馈这里漏掉了规则";
});
const ruleSetInProgress = computed(
  () =>
    latestRuleSet.value !== null &&
    ["PROJECTING", "REVIEW_READY", "PUBLISHED"].includes(
      latestRuleSet.value.status,
    ),
);
const canApproveCharter = computed(
  () =>
    Boolean(review.value) &&
    canReview.value &&
    !busy.value &&
    review.value!.readiness.can_complete_review &&
    charterApprovalBlockers.value.length === 0 &&
    selectedProvinces.value.length > 0 &&
    !ruleSetInProgress.value,
);
const completionBlockerGroups = computed(() => {
  if (!review.value?.readiness) return [];
  return groupReviewBlockers(
    review.value.readiness.blockers.filter(
      (blocker) =>
        blocker.stage === "REVIEW_COMPLETION" &&
        blocker.severity === "BLOCKER",
    ),
  );
});
const canPublishRuleSet = computed(
  () =>
    canPublish.value &&
    latestRuleSet.value?.status === "REVIEW_READY" &&
    ruleSetReadiness.value?.publish_ready === true &&
    ruleSetReadiness.value?.view_confirmed === true,
);
const ruleSetViewURL = computed(() => {
  if (!latestRuleSet.value || !selectedBatch.value) return "";
  const query = new URLSearchParams({
    rule_set_id: latestRuleSet.value.rule_set_id,
  });
  return `/admin/rule-set-view.html?${query}`;
});
type CharterNextStep = {
  kind: "review" | "confirm" | "publish" | "activate" | "done";
  title: string;
  description: string;
  actionLabel: string;
  action: "focus-review" | "focus-approval" | "approve" | "done";
  href?: string;
};
const charterNextStep = computed<CharterNextStep | null>(() => {
  const current = review.value;
  if (!current || current.readiness.legacy) return null;
  if (activeJobs.value.length) {
    return {
      kind: "review",
      title: `正在重新抽取 ${activeJobs.value.length} 项`,
      description:
        "后台任务完成后本页会自动刷新，并更新下一步要处理的位置。",
      actionLabel: "查看抽取进度",
      action: "focus-review",
    };
  }
  if (!current.readiness.can_complete_review) {
    const count = completionBlockerGroups.value.length;
    return {
      kind: "review",
      title: "处理剩余审核问题",
      description: count
        ? `还有 ${count} 类问题需要处理，定位后将直接打开对应规则或条款。`
        : "当前仍有问题阻断审核，请查看下方阻断说明。",
      actionLabel: "定位下一个问题",
      action: "focus-review",
    };
  }
  if (charterApprovalBlockers.value.length) {
    return {
      kind: "review",
      title: "处理章程批准前的阻断项",
      description:
        `还有 ${charterApprovalBlockers.value.length} 类问题阻止批准整份章程。`,
      actionLabel: "查看批准阻断项",
      action: "focus-approval",
    };
  }
  if (!selectedProvinces.value.length) {
    return {
      kind: "confirm",
      title: "选择适用省份并确认审核",
      description:
        "选择适用省份后，可在一次操作中签署抽取审核并批准整份章程。",
      actionLabel: "前往选择省份",
      action: "focus-approval",
    };
  }
  if (canApproveCharter.value) {
    return {
      kind: "confirm",
      title: "确认审核并批准整份章程",
      description:
        `将同时签署当前审核证据快照，并批准 ${selectedProvinces.value.length} 个适用省份。`,
      actionLabel: "确认审核并批准",
      action: "approve",
    };
  }
  if (latestRuleSet.value?.status === "PROJECTING") {
    return {
      kind: "publish",
      title: "正在生成省份规则投影",
      description: "投影完成后进入只读规则集查看页，完成发布前确认。",
      actionLabel: "查看规则集",
      action: "done",
      href: ruleSetViewURL.value,
    };
  }
  if (latestRuleSet.value?.status === "REVIEW_READY") {
    return {
      kind: "publish",
      title: "查看并确认规则集",
      description: "核对最终省份执行范围，完成后由规则发布员发布规则集。",
      actionLabel: "查看并确认规则集",
      action: "done",
      href: ruleSetViewURL.value,
    };
  }
  if (latestRuleSet.value?.status === "PUBLISHED") {
    const pendingProvince =
      ruleSetReadiness.value?.provinces.find(
        (province) => province.activation_status !== "ACTIVE",
      ) ?? null;
    if (pendingProvince) {
      return {
        kind: "activate",
        title: pendingProvince.ready_for_activation
          ? `启用${pendingProvince.province}`
          : "处理省份启用阻断",
        description: pendingProvince.ready_for_activation
          ? "规则集已发布，下一步填写说明并启用省份。"
          : "先处理该省份未满足的启用条件，再重新启用。",
        actionLabel: "前往省份启用",
        action: "focus-approval",
      };
    }
    if (ruleSetReadiness.value?.provinces.length) {
      return {
        kind: "done",
        title: "本份章程流程已完成",
        description: "抽取审核、章程批准、规则集发布和省份启用均已完成。",
        actionLabel: "已完成",
        action: "done",
      };
    }
  }
  return {
    kind: "review",
    title: "继续处理章程发布流程",
    description: "按当前状态完成剩余的审核、批准或发布步骤。",
    actionLabel: "查看待处理项",
    action: "focus-review",
  };
});

onMounted(loadInitial);
onUnmounted(() => {
  stopPolling();
  clearAdvisoryReviewRefresh();
});

function newKey(prefix: string): string {
  return `${prefix}:${crypto.randomUUID()}`;
}

function openSampling(): void {
  samplingOpen.value = true;
}

async function closeSampling(): Promise<void> {
  samplingOpen.value = false;
  if (selectedBatch.value) {
    await run(loadRuleSetContext, "读取规则集状态失败");
  }
}

function sourceUnitClause(
  units: CharterRuleReviewSourceUnit[],
  index: number,
  contexts: CharterClauseContext[] = [],
): CharterClause {
  const context = clauseContextForUnits(units, contexts);
  const unit = units[0];
  const candidateIDs = [
    ...new Set(units.flatMap((item) => item.candidate_ids)),
  ];
  const hardCueKinds = [
    ...new Set(units.flatMap((item) => item.hard_cue_kinds)),
  ];
  const dispositions = new Set(
    units.map((item) => item.disposition),
  );
  const failure = units.find((item) => item.failure_code);
  const sourceUnit: CharterRuleReviewSourceUnit = {
    ...unit,
    candidate_ids: candidateIDs,
    text: units.map((item) => item.text).join("\n"),
    hard_cue: units.some((item) => item.hard_cue),
    hard_cue_kinds: hardCueKinds,
    disposition: dispositions.size === 1 ? unit.disposition : "",
    failure_code: units.length === 1 ? failure?.failure_code : "",
    failure_message: units.length === 1 ? failure?.failure_message : "",
    attempt_count: Math.max(
      0,
      ...units.map((item) => item.attempt_count ?? 0),
    ),
    split_depth: Math.max(
      0,
      ...units.map((item) => item.split_depth ?? 0),
    ),
  };
  const sectionPath =
    context?.source_section.trim() ||
    unit.source_section.trim() ||
    "招生章程";
  const section = sectionPath.split(" > ").at(-1)?.trim() ?? "";
  const article = section.match(
    /第[一二三四五六七八九十百千零〇两0-9]+条/,
  )?.[0];
  const sourceText = sourceUnit.text.trim();
  const sectionRepeatsBody =
    Boolean(section) &&
    (section === sourceText || sectionPath === sourceText);
  const semanticSection =
    !sectionRepeatsBody && section && section !== "招生章程"
      ? section
      : "";
  const firstLine = sourceUnit.text.split(/\r?\n/, 1)[0]?.trim() ?? "";
  const compactHeading =
    firstLine.match(
      /^([一二三四五六七八九十百千零〇两0-9]+[、.．]\s*[^：:，。；\n]{1,24})[：:]/,
    )?.[1]
      ?.trim() ?? "";
  const flatOrdinal =
    firstLine.match(
      /^([一二三四五六七八九十百千零〇两0-9]+[、.．])/,
    )?.[1]
      ?.trim() ?? "";
  const textLabel =
    compactHeading ||
    (sectionRepeatsBody && flatOrdinal
      ? flatOrdinal
      : firstLine.length > 32
        ? `${firstLine.slice(0, 32)}…`
        : firstLine);
  return {
    clauseId: context
      ? `context-${context.context_id}`
      : units.length > 1
        ? unit.clause_group_id
        : unit.unit_id,
    index,
    label: article || semanticSection || textLabel || `条款 ${index + 1}`,
    sectionPath,
    start:
      context?.start ??
      Math.min(...units.map((item) => item.start)),
    end:
      context?.end ??
      Math.max(...units.map((item) => item.end)),
    text: context?.text ?? sourceUnit.text,
    candidateIDs,
    sourceUnitIDs: units.map((item) => item.unit_id),
    sourceUnit,
    sourceUnits: units,
    context,
  };
}

function clauseContextForUnits(
  units: CharterRuleReviewSourceUnit[],
  contexts: CharterClauseContext[],
): CharterClauseContext | undefined {
  const unitIDs = new Set(units.map((unit) => unit.unit_id));
  return contexts.find(
    (context) =>
      context.members.length > 1 &&
      context.members.length === units.length &&
      context.members.every((member) =>
        unitIDs.has(member.unit_id),
      ),
  );
}

function isParentChildContext(clause: CharterClause): boolean {
  return (
    clause.context?.grouping_version ===
      "complete-clause-context-v3" &&
    clause.context.grouping_basis === "PARENT_CHILD_ITEMS" &&
    (clause.sourceUnits?.length ?? 0) > 1
  );
}

function compactClauseHeading(value: string): string {
  return value
    .normalize("NFKC")
    .replace(/[\s、，,。；;：:.．()（）\[\]{}【】《》]/g, "");
}

function isOrdinalOnlyClauseLabel(value: string): boolean {
  const normalized = value
    .trim()
    .normalize("NFKC")
    .replace(/\s+/g, "");
  return (
    /^(?:\d+|[一二三四五六七八九十百千零〇两]+)[、.．]$/.test(
      normalized,
    ) ||
    /^[（(](?:\d+|[一二三四五六七八九十百千零〇两]+)[）)]$/.test(
      normalized,
    )
  );
}

function isChineseOrdinalClauseLabel(value: string): boolean {
  return /^[一二三四五六七八九十百千零〇两]+[、.．]/.test(
    value.trim(),
  );
}

function clauseDisplayLabel(clause: CharterClause): string {
  const label = clause.label.trim();
  const sectionPath = clause.sectionPath.trim();
  if (
    isOrdinalOnlyClauseLabel(label) &&
    sectionPath.includes(">") &&
    sectionPath !== label &&
    sectionPath !== clause.text.trim()
  ) {
    return sectionPath;
  }
  return label;
}

function clauseSectionPathVisible(clause: CharterClause): boolean {
  const sectionPath = clause.sectionPath.trim();
  return Boolean(
    sectionPath &&
      sectionPath !== clauseDisplayLabel(clause).trim() &&
      sectionPath !== clause.text.trim(),
  );
}

function clauseHeadingVisible(clause: CharterClause): boolean {
  const rawLabel = clause.label.trim();
  const label = clauseDisplayLabel(clause).trim();
  if (!label) return false;
  if (
    isOrdinalOnlyClauseLabel(rawLabel) &&
    label === rawLabel
  ) {
    return false;
  }
  if (!isChineseOrdinalClauseLabel(label)) return true;
  const normalizedLabel = compactClauseHeading(label);
  if (!normalizedLabel) return false;
  return !compactClauseHeading(clause.text).startsWith(
    normalizedLabel,
  );
}

async function run(
  action: () => Promise<void>,
  title = "操作失败",
): Promise<void> {
  busy.value = true;
  try {
    await action();
  } catch (cause) {
    if (cause instanceof GatewayError && cause.status === 401) {
      authRequired.value = true;
    }
    showOperationError(cause, title);
  } finally {
    busy.value = false;
  }
}

function openAdvisoryReview(
  advisory: CharterEligibilityAdvisory,
  decision: "APPROVED" | "REJECTED" | "IGNORED",
): void {
  reviewInteractionVersion += 1;
  clearAdvisoryReviewRefresh();
  advisoryUnderReview.value = advisory;
  advisoryDecision.value = decision;
  advisoryReviewNote.value = "";
  advisoryError.value = "";
  advisoryReviewKey.value = newKey("eligibility-advisory-review");
}

function closeAdvisoryReview(): void {
  if (advisorySubmitting.value) return;
  advisoryUnderReview.value = null;
  advisoryReviewNote.value = "";
  advisoryError.value = "";
  advisoryReviewKey.value = "";
}

function closeAdvisoryResult(): void {
  const shouldRefresh = refreshAfterAdvisoryResult.value;
  advisoryResult.value = null;
  refreshAfterAdvisoryResult.value = false;
  if (shouldRefresh) {
    scheduleAdvisoryReviewRefresh();
  }
}

function openGlobalHealthReview(
  prerequisite: CharterGlobalHealthPrerequisite,
  decision: GlobalHealthReviewDecision,
): void {
  reviewInteractionVersion += 1;
  clearAdvisoryReviewRefresh();
  globalHealthUnderReview.value = prerequisite;
  globalHealthDecision.value = decision;
  globalHealthReviewNote.value = "";
  globalHealthError.value = "";
  globalHealthReviewKey.value = newKey(
    "global-health-prerequisite-review",
  );
}

function closeGlobalHealthReview(): void {
  if (globalHealthSubmitting.value) return;
  globalHealthUnderReview.value = null;
  globalHealthReviewNote.value = "";
  globalHealthError.value = "";
  globalHealthReviewKey.value = "";
}

async function submitGlobalHealthReview(): Promise<void> {
  const prerequisite = globalHealthUnderReview.value;
  const current = review.value;
  if (!prerequisite || !current) return;
  const rationale = globalHealthReviewNote.value.trim();
  if (!rationale) {
    globalHealthError.value = "请填写审核说明。";
    return;
  }
  globalHealthSubmitting.value = true;
  globalHealthError.value = "";
  try {
    const saved =
      await reviewAdminCharterGlobalHealthPrerequisite({
        batchId: current.batch.batch_id,
        docId: current.selected_document.doc_id,
        prerequisiteId: prerequisite.prerequisite_id,
        decision: globalHealthDecision.value,
        rationale,
        idempotencyKey: globalHealthReviewKey.value,
      });
    const index =
      review.value?.global_health_prerequisites?.findIndex(
        (item) =>
          item.prerequisite_id === saved.prerequisite_id,
      ) ?? -1;
    if (
      index >= 0 &&
      review.value?.global_health_prerequisites
    ) {
      review.value.global_health_prerequisites[index] = {
        ...review.value.global_health_prerequisites[index],
        review_status: saved.review_status,
        scope_kind: saved.scope_kind,
        review_rationale: saved.review_rationale,
        reviewed_by: saved.reviewed_by,
        reviewed_at: saved.reviewed_at,
      };
    }
    globalHealthSubmitting.value = false;
    closeGlobalHealthReview();
    void reconcileAdvisoryReviewReadiness(
      current.batch.batch_id,
      current.selected_document.doc_id,
    );
  } catch (cause) {
    globalHealthError.value = humanizeReviewMessage(
      cause instanceof Error ? cause.message : "提交审核结论失败。",
    );
  } finally {
    globalHealthSubmitting.value = false;
  }
}

function clearAdvisoryReviewRefresh(): void {
  if (advisoryReviewRefreshTimer !== null) {
    window.clearTimeout(advisoryReviewRefreshTimer);
    advisoryReviewRefreshTimer = null;
  }
}

function hasOpenReviewOverlay(): boolean {
  return Boolean(
    advisoryUnderReview.value ||
      globalHealthUnderReview.value ||
      advisoryResult.value ||
      resolutionDialog.value ||
      feedbackKind.value ||
      feedbackResult.value ||
      exceptionUnit.value ||
      skillOpen.value ||
      samplingOpen.value,
  );
}

function scheduleAdvisoryReviewRefresh(): void {
  clearAdvisoryReviewRefresh();
  const interactionVersion = reviewInteractionVersion;
  advisoryReviewRefreshTimer = window.setTimeout(async () => {
    advisoryReviewRefreshTimer = null;
    if (
      hasOpenReviewOverlay() ||
      interactionVersion !== reviewInteractionVersion ||
      !selectedBatch.value
    ) {
      return;
    }
    const batchID = selectedBatch.value.batchId;
    const documentID = selectedDocumentID.value;
    try {
      const refreshed = await getAdminCharterRuleReview(
        batchID,
        documentID,
      );
      if (
        hasOpenReviewOverlay() ||
        interactionVersion !== reviewInteractionVersion ||
        selectedBatch.value?.batchId !== batchID ||
        selectedDocumentID.value !== documentID
      ) {
        return;
      }
      review.value = refreshed;
      selectedDocumentID.value = refreshed.selected_document.doc_id;
      await loadRuleSetContext();
      syncPolling();
    } catch {
      // The committed review is already reflected locally.
    }
  }, 350);
}

function advisoryTitle(advisory: CharterEligibilityAdvisory): string {
  let title = advisory.condition_text.split(/[：:]/, 1)[0].trim();
  title = title.replace(/[，,]?所有专业请谨慎填报[。.]?$/, "");
  title = title.replace(/谨慎填报的?专业$/, "").replace(/者$/, "");
  return title.trim() || "体检提醒";
}

function globalHealthPrerequisiteStatusLabel(
  prerequisite: CharterGlobalHealthPrerequisite,
): string {
  return {
    VERIFIED: "已精确核验",
    APPROVED_SCHOOL_SPECIFIC: "已批准为学校级条款",
    PENDING_REVIEW: "待复核",
    REJECTED: "已拒绝",
  }[prerequisite.review_status];
}

function globalHealthPrerequisiteTitle(
  prerequisite: CharterGlobalHealthPrerequisite,
): string {
  if (prerequisite.clause_heading) {
    return prerequisite.clause_heading;
  }
  return prerequisite.clause_path
    ? policyClausePathLabel(prerequisite.clause_path)
    : "严重疾病硬性条款";
}

function globalHealthSourceCount(
  prerequisite: CharterGlobalHealthPrerequisite,
): number {
  return Math.max(
    prerequisite.source_unit_ids?.length ?? 0,
    prerequisite.evidence?.length ?? 0,
    prerequisite.source_unit_id ? 1 : 0,
  );
}

function globalHealthScopeLabel(
  prerequisite: CharterGlobalHealthPrerequisite,
): string {
  return {
    NATIONAL_BASELINE: "全国统一体检基线",
    SCHOOL_SPECIFIC: "学校级健康前置范围",
    UNRESOLVED: "范围待人工确认",
  }[prerequisite.scope_kind || "UNRESOLVED"];
}

function resolutionCaseKindLabel(
  kind: CharterAdvisoryResolutionCase["case_kind"],
): string {
  return {
    POLICY_GOVERNANCE: "政策依据治理",
    ADVISORY_SCOPE_REEXTRACTION: "提醒范围重抽",
    PLAN_BINDING_RESOLUTION: "计划范围核对",
  }[kind];
}

function resolutionCaseStatusLabel(
  status: CharterAdvisoryResolutionCase["status"],
): string {
  return {
    OPEN: "待处理",
    IN_PROGRESS:
      "数据治理处理中",
    PENDING_REVIEW: "待审核员复核",
    RESOLVED: "已恢复",
    UNRESOLVABLE: "无法处理",
  }[status];
}

function activeResolutionCaseForAdvisory(
  advisoryID: string,
): CharterAdvisoryResolutionCase | null {
  return (
    activeResolutionCases.value.find((item) =>
      item.advisory_ids.includes(advisoryID),
    ) ?? null
  );
}

function isBroadMajorCategoryName(value: string): boolean {
  return value.trim().replace(/专业$/u, "").endsWith("类");
}

function canReclassifyApprovedAdvisoryAsIgnored(
  advisory: CharterEligibilityAdvisory,
): boolean {
  return (
    advisory.review_status === "APPROVED" &&
    advisory.scope_basis !== "ALL_MAJORS_EXPLICIT" &&
    advisory.scope_basis !== "POLICY_SCOPED" &&
    advisory.major_names.some(isBroadMajorCategoryName)
  );
}

function advisoryForBlocker(
  blocker: CharterRuleReviewBlocker,
): CharterEligibilityAdvisory | null {
  if (!blocker.source_unit_id) return null;
  return (
    advisories.value.find(
      (item) => item.source_unit_id === blocker.source_unit_id,
    ) ?? null
  );
}

function openCreateResolutionCase(
  advisory: CharterEligibilityAdvisory,
  caseKind: "POLICY_GOVERNANCE" | "PLAN_BINDING_RESOLUTION",
): void {
  resolutionDialog.value = {
    mode: "CREATE",
    title:
      caseKind === "POLICY_GOVERNANCE"
        ? "提交政策依据治理"
        : "提交计划范围核对",
    description:
      caseKind === "POLICY_GOVERNANCE"
        ? "数据治理将核对并补充官方政策文件、修订版和具体条款。"
        : "数据治理将核对提醒专业范围与当前招生计划的绑定关系。",
    advisory,
    caseKind,
    note: "",
    submitting: false,
    error: "",
  };
}

function openTransitionResolutionCase(
  caseItem: CharterAdvisoryResolutionCase,
  action:
    | "START"
    | "RESOLVE"
    | "UNRESOLVABLE"
    | "REVIEW_ACCEPT"
    | "REOPEN",
): void {
  const actionTitle = {
    START: "开始处理",
    RESOLVE: "提交处理结果",
    UNRESOLVABLE: "标记无法处理",
    REVIEW_ACCEPT: "复核通过",
    REOPEN: "重新打开事项",
  }[action];
  resolutionDialog.value = {
    mode: "TRANSITION",
    title: actionTitle,
    description: resolutionCaseKindLabel(caseItem.case_kind),
    caseItem,
    action,
    note: "",
    submitting: false,
    error: "",
  };
}

function openPublicationSuspension(suspended: boolean): void {
  resolutionDialog.value = {
    mode: "SUSPENSION",
    title: suspended ? "暂停章程发布" : "恢复章程发布",
    description: suspended
      ? "暂停后该章程不能批准或发布；问题解决后可以重新打开。"
      : "恢复前请确认相关政策和专业范围已经完成复核。",
    suspended,
    note: "",
    submitting: false,
    error: "",
  };
}

function closeResolutionDialog(): void {
  if (resolutionDialog.value?.submitting) return;
  resolutionDialog.value = null;
}

async function submitResolutionDialog(): Promise<void> {
  const dialog = resolutionDialog.value;
  const current = review.value;
  if (!dialog || !current) return;
  const note = dialog.note.trim();
  if (dialog.mode !== "TRANSITION" || dialog.action !== "START") {
    if (!note) {
      dialog.error = "请填写处理说明。";
      return;
    }
  }
  dialog.submitting = true;
  dialog.error = "";
  try {
    if (dialog.mode === "CREATE" && dialog.advisory && dialog.caseKind) {
      await createAdminCharterAdvisoryResolutionCase({
        batchId: current.batch.batch_id,
        docId: current.selected_document.doc_id,
        advisoryId: dialog.advisory.advisory_id,
        caseKind: dialog.caseKind,
        reasonCode:
          dialog.caseKind === "POLICY_GOVERNANCE"
            ? "POLICY_REFERENCE_MISSING_OR_AMBIGUOUS"
            : "PLAN_BINDING_UNRESOLVED",
        rationale: note,
        idempotencyKey: newKey("advisory-resolution-case"),
      });
    } else if (
      dialog.mode === "TRANSITION" &&
      dialog.caseItem &&
      dialog.action
    ) {
      await transitionAdminCharterAdvisoryResolutionCase({
        caseId: dialog.caseItem.case_id,
        action: dialog.action,
        note,
        expectedDependencySha256: dialog.caseItem.dependency_sha256,
        idempotencyKey: newKey("advisory-resolution-transition"),
      });
    } else if (dialog.mode === "SUSPENSION") {
      await setAdminCharterPublicationSuspension({
        batchId: current.batch.batch_id,
        docId: current.selected_document.doc_id,
        suspended: Boolean(dialog.suspended),
        reason: note,
        expectedDependencySha256:
          publicationSuspension.value?.dependency_sha256 ?? "",
        idempotencyKey: newKey("charter-publication-suspension"),
      });
    }
    resolutionDialog.value = null;
    await loadReview();
  } catch (cause) {
    dialog.error = humanizeReviewMessage(
      cause instanceof Error ? cause.message : String(cause),
    );
    dialog.submitting = false;
  }
}

function completeAdvisoryReviewSuccess(
  decision: "APPROVED" | "REJECTED" | "IGNORED",
): void {
  notice.value = "";
  refreshAfterAdvisoryResult.value = true;
  advisoryResult.value = {
    title:
      decision === "APPROVED"
        ? "资格风险提醒已确认"
        : decision === "IGNORED"
          ? "资格风险提醒已忽略"
          : "资格风险提醒已标记为错误",
    message: "审核结果已保存，可以继续处理其他规则或资格风险提醒。",
  };
  advisoryUnderReview.value = null;
  advisoryReviewNote.value = "";
  advisoryReviewKey.value = "";
}

async function reviewWithReconciliationTimeout<T>(
  request: Promise<T>,
): Promise<T> {
  let timeout: number | undefined;
  try {
    return await Promise.race([
      request,
      new Promise<never>((_resolve, reject) => {
        timeout = window.setTimeout(() => {
          reject(new Error("ADVISORY_RECONCILIATION_TIMEOUT"));
        }, 5_000);
      }),
    ]);
  } finally {
    if (timeout !== undefined) {
      window.clearTimeout(timeout);
    }
  }
}

async function reconcileAdvisoryReviewReadiness(
  batchID: string,
  documentID: string,
): Promise<boolean> {
  const interactionVersion = reviewInteractionVersion;
  try {
    const refreshed = await getAdminCharterRuleReview(
      batchID,
      documentID,
    );
    if (
      interactionVersion !== reviewInteractionVersion ||
      selectedBatch.value?.batchId !== batchID ||
      selectedDocumentID.value !== documentID
    ) {
      return false;
    }
    review.value = refreshed;
    selectedDocumentID.value = refreshed.selected_document.doc_id;
    refreshAfterAdvisoryResult.value = false;
    clearAdvisoryReviewRefresh();
    return true;
  } catch {
    // Keep the local advisory status and retry on the scheduled refresh.
    return false;
  }
}

async function submitAdvisoryReview(): Promise<void> {
  const advisory = advisoryUnderReview.value;
  const current = review.value;
  if (!advisory || !current) return;
  const decision = advisoryDecision.value;
  const note = advisoryReviewNote.value.trim();
  if ((decision === "REJECTED" || decision === "IGNORED") && !note) {
    advisoryError.value = "请填写审核说明。";
    return;
  }
  advisorySubmitting.value = true;
  advisoryError.value = "";
  try {
    const saved = await reviewAdminCharterEligibilityAdvisory({
      batchId: current.batch.batch_id,
      docId: current.selected_document.doc_id,
      advisoryId: advisory.advisory_id,
      decision,
      reviewNote: note,
      idempotencyKey: advisoryReviewKey.value,
    });
    const index = review.value?.advisories?.findIndex(
      (item) => item.advisory_id === saved.advisory_id,
    ) ?? -1;
    if (index >= 0 && review.value?.advisories) {
      review.value.advisories[index] = {
        ...review.value.advisories[index],
        review_status: saved.review_status,
        reviewed_by: saved.reviewed_by,
        reviewed_at: saved.reviewed_at,
        review_note: saved.review_note,
      };
    }
    completeAdvisoryReviewSuccess(decision);
    void reconcileAdvisoryReviewReadiness(
      current.batch.batch_id,
      current.selected_document.doc_id,
    );
  } catch (cause) {
    if (cause instanceof GatewayError && cause.status === 408) {
      try {
        const refreshed = await reviewWithReconciliationTimeout(
          getAdminCharterRuleReview(
            current.batch.batch_id,
            current.selected_document.doc_id,
          ),
        );
        const saved = refreshed.advisories?.find(
          (item) => item.advisory_id === advisory.advisory_id,
        );
        if (saved?.review_status === decision) {
          review.value = refreshed;
          completeAdvisoryReviewSuccess(decision);
          return;
        }
      } catch {
        // Keep the original timeout error when reconciliation is unavailable.
      }
    }
    advisoryError.value = humanizeReviewMessage(
      cause instanceof Error ? cause.message : String(cause),
    );
  } finally {
    advisorySubmitting.value = false;
  }
}

async function loadInitial(): Promise<void> {
  await run(async () => {
    session.value = await getAdminSession();
    const query = new URLSearchParams(window.location.search);
    const requestedBatchID = query.get("batch_id")?.trim() ?? "";
    const requestedDocumentID = query.get("doc_id")?.trim() ?? "";
    const batchGroups = await Promise.all(
      trackedBatchStatuses.map((status) => listAdminBatches(status)),
    );
    let sortedBatches = batchGroups
      .flat()
      .sort((left, right) => right.createdAt.localeCompare(left.createdAt));
    if (requestedBatchID) {
      const requestedBatch = sortedBatches.find(
        (batch) => batch.batchId === requestedBatchID,
      );
      if (requestedBatch) {
        sortedBatches = [
          requestedBatch,
          ...sortedBatches.filter(
            (batch) => batch.batchId !== requestedBatchID,
          ),
        ];
      }
    }
    const seenSources = new Set<string>();
    batches.value = sortedBatches.filter((batch) => {
      const key = batch.sourceSnapshotSha256
        ? `${batch.releaseId}:${batch.sourceSnapshotSha256}`
        : `${batch.releaseId}:${batch.batchId}`;
      if (seenSources.has(key)) return false;
      seenSources.add(key);
      return true;
    });
    if (requestedBatchID) {
      const requestedBatch = batches.value.find(
        (batch) => batch.batchId === requestedBatchID,
      );
      if (!requestedBatch) {
        throw new Error(
          "未找到这份章程对应的待审核抽取批次，可能已完成审核或批次状态已变化。请返回材料管理刷新后重试。",
        );
      }
      await selectBatch(requestedBatch, requestedDocumentID);
      return;
    }
    if (batches.value[0]) await selectBatch(batches.value[0]);
  }, "加载规则审核页面失败");
}

async function selectBatch(
  batch: AdminExtractionBatch,
  preferredDocumentID = "",
): Promise<void> {
  prefilterEfficiencyExpanded.value = false;
  selectedBatch.value = batch;
  selectedDocumentID.value = preferredDocumentID;
  selectedCandidateID.value = "";
  selectedClauseID.value = "";
  selectedAdvisoryClauseIDs.value = [];
  if (batch.status === "EXTRACTING") {
    review.value = null;
    latestRuleSet.value = null;
    ruleSetReadiness.value = null;
    availableProvinces.value = [];
    stopPolling();
    syncPolling();
    return;
  }
  await loadReview();
  if (
    preferredDocumentID &&
    review.value?.selected_document.doc_id !== preferredDocumentID
  ) {
    throw new Error(
      "未找到这份章程对应的审核文档，可能已更换版本或状态已变化。请返回材料管理刷新后重试。",
    );
  }
}

async function selectBatchFromEvent(event: Event): Promise<void> {
  const batchID = (event.target as HTMLSelectElement).value;
  const batch = batches.value.find((item) => item.batchId === batchID);
  if (batch) await selectBatch(batch);
}

async function loadReview(): Promise<void> {
  if (!selectedBatch.value) return;
  const requestVersion = ++reviewLoadVersion;
  const batchID = selectedBatch.value.batchId;
  const documentID = selectedDocumentID.value;
  let refreshed;
  try {
    refreshed = await getAdminCharterRuleReview(
      batchID,
      documentID,
    );
  } catch (cause) {
    if (
      requestVersion !== reviewLoadVersion ||
      selectedBatch.value?.batchId !== batchID ||
      selectedDocumentID.value !== documentID
    ) {
      return;
    }
    throw cause;
  }
  if (
    requestVersion !== reviewLoadVersion ||
    selectedBatch.value?.batchId !== batchID ||
    selectedDocumentID.value !== documentID
  ) {
    return;
  }
  review.value = refreshed;
  selectedDocumentID.value = review.value.selected_document.doc_id;
  try {
    await loadRuleSetContext(requestVersion);
  } finally {
    syncPolling();
  }
}

async function loadRuleSetContext(
  expectedLoadVersion?: number,
): Promise<void> {
  if (!selectedBatch.value || !selectedDocumentID.value) return;
  const batchID = selectedBatch.value.batchId;
  const documentID = selectedDocumentID.value;
  try {
    const [provinces, ruleSet] = await Promise.all([
      listAvailableCharterRuleProvinces(
        batchID,
        documentID,
      ),
      getLatestCharterRuleSet(
        batchID,
        documentID,
      ),
    ]);
    if (
      (expectedLoadVersion !== undefined &&
        expectedLoadVersion !== reviewLoadVersion) ||
      selectedBatch.value?.batchId !== batchID ||
      selectedDocumentID.value !== documentID
    ) {
      return;
    }
    availableProvinces.value = provinces;
    latestRuleSet.value = ruleSet;
    ruleSetReadiness.value = ruleSet
      ? await getCharterRuleSetReadiness(ruleSet.rule_set_id)
      : null;
    selectedProvinces.value = ruleSet?.selected_provinces ?? [];
    if (ruleSetContextFailed.value) backgroundError.value = "";
    ruleSetContextFailed.value = false;
  } catch (cause) {
    ruleSetContextFailed.value = true;
    throw cause;
  }
}

function toggleProvince(province: string): void {
  if (ruleSetInProgress.value) return;
  selectedProvinces.value = selectedProvinces.value.includes(province)
    ? selectedProvinces.value.filter((item) => item !== province)
    : [...selectedProvinces.value, province].sort();
}

async function approveCharter(): Promise<void> {
  if (!selectedBatch.value || !selectedDocumentID.value) return;
  await run(
    async () => {
      const ruleSet = await approveCharterRuleSet({
        batchId: selectedBatch.value!.batchId,
        docId: selectedDocumentID.value,
        selectedProvinces: selectedProvinces.value,
        idempotencyKey: newKey("approve-charter-rules"),
      });
      latestRuleSet.value = ruleSet;
      notice.value =
        "已确认审核并批准整份章程，正在生成所选省份的规则投影。";
      await loadReview();
      await nextTick();
      document
        .querySelector(".charter-next-step")
        ?.scrollIntoView?.({ behavior: "smooth", block: "start" });
    },
    "批准整份章程失败",
  );
}

async function confirmAllMajors(
  candidate: CharterRuleReviewCandidate,
): Promise<void> {
  const compilation = candidate.scope_compilation;
  if (!selectedBatch.value || !compilation) return;
  const rationale = window.prompt(
    "请填写确认“全部招生专业”适用的具名审核依据：",
  )?.trim();
  if (!rationale) return;
  await run(
    async () => {
      review.value = await confirmAdminCharterRuleAllMajors({
        batchId: selectedBatch.value!.batchId,
        candidateId: candidate.candidate_id,
        dependencySha256: compilation.dependency_sha256,
        planSnapshotSha256: compilation.plan_snapshot_sha256,
        rationale,
        idempotencyKey: newKey("confirm-all-majors"),
      });
      notice.value = "已记录具名“全部专业”确认。";
    },
    "确认全部专业范围失败",
  );
}

function openCharterDetails(panelID: string): HTMLElement | null {
  const panel = document.getElementById(panelID);
  if (panel?.tagName === "DETAILS") {
    (panel as HTMLDetailsElement).open = true;
  }
  panel?.scrollIntoView?.({ behavior: "smooth", block: "start" });
  return panel;
}

function focusCharterApproval(): void {
  openCharterDetails("charter-approval");
}

function focusNextReviewIssue(): void {
  const blocker = review.value?.readiness.blockers.find(
    (item) =>
      item.stage === "REVIEW_COMPLETION" &&
      item.severity === "BLOCKER",
  );
  if (!blocker) {
    focusCharterApproval();
    return;
  }
  if (blocker.code === "PARSE_QUALITY_BLOCKING") {
    openCharterDetails("charter-parse-quality");
    return;
  }
  if (blocker.source_unit_id) {
    const advisory = advisories.value.find(
      (item) => item.source_unit_id === blocker.source_unit_id,
    );
    if (advisory) {
      openCharterDetails("charter-advisories");
      focusAdvisory(advisory);
      return;
    }
    const prerequisite = globalHealthPrerequisites.value.find(
      (item) =>
        item.source_unit_id === blocker.source_unit_id ||
        (item.source_unit_ids ?? []).includes(blocker.source_unit_id),
    );
    if (prerequisite) {
      openCharterDetails("charter-global-health-prerequisites");
      focusGlobalHealthPrerequisite(prerequisite);
      return;
    }
    const clause = clauses.value.find((item) =>
      (item.sourceUnitIDs ?? [item.clauseId]).includes(
        blocker.source_unit_id,
      ),
    );
    if (clause) {
      focusClause(clause);
      charterPanel.value?.scrollIntoView?.({
        behavior: "smooth",
        block: "start",
      });
      return;
    }
  }
  if (blocker.candidate_id) {
    focusRuleCard(blocker.candidate_id);
    rulesPanel.value?.scrollIntoView?.({
      behavior: "smooth",
      block: "start",
    });
    return;
  }
  openCharterDetails("charter-coverage");
}

async function runCharterNextStep(): Promise<void> {
  const step = charterNextStep.value;
  if (!step || step.action === "done") return;
  if (step.action === "approve") {
    await approveCharter();
    return;
  }
  if (step.action === "focus-approval") {
    focusCharterApproval();
    return;
  }
  focusNextReviewIssue();
}

async function publishRuleSet(): Promise<void> {
  if (!latestRuleSet.value) return;
  await run(
    async () => {
      ruleSetReadiness.value = await publishCharterRuleSet({
        ruleSetId: latestRuleSet.value!.rule_set_id,
        idempotencyKey: newKey("publish-charter-rule-set"),
      });
      latestRuleSet.value = await getLatestCharterRuleSet(
        selectedBatch.value!.batchId,
        selectedDocumentID.value,
      );
      notice.value = "章程规则集已发布，可以按省份启用。";
    },
    "发布规则集失败",
  );
}

async function updateProvinceActivation(
  province: AdminCharterRuleSetProvinceReadiness,
  activate: boolean,
): Promise<void> {
  if (!latestRuleSet.value) return;
  provinceValidationError.value = "";
  const reason = (provinceReasons.value[province.province] ?? "").trim();
  if (!reason) {
    provinceValidationError.value = "请填写启用或暂停说明。";
    return;
  }
  await run(
    async () => {
      const input = {
        ruleSetId: latestRuleSet.value!.rule_set_id,
        province: province.province,
        reason,
        idempotencyKey: newKey(
          activate ? "activate-rule-province" : "suspend-rule-province",
        ),
      };
      ruleSetReadiness.value = activate
        ? await activateCharterRuleSetProvince(input)
        : await suspendCharterRuleSetProvince(input);
      provinceReasons.value[province.province] = "";
      notice.value = activate ? "省份规则已启用。" : "省份规则已暂停。";
    },
    activate ? "启用省份失败" : "暂停省份失败",
  );
}

async function selectDocument(event: Event): Promise<void> {
  const value = (event.target as HTMLSelectElement).value;
  if (!selectedBatch.value || value === selectedDocumentID.value) return;
  selectedDocumentID.value = value;
  selectedCandidateID.value = "";
  selectedClauseID.value = "";
  selectedAdvisoryClauseIDs.value = [];
  await run(loadReview, "读取章程审核内容失败");
}

function syncPolling(): void {
  const shouldPoll =
    selectedBatch.value?.status === "EXTRACTING" ||
    activeJobs.value.length > 0 ||
    latestRuleSet.value?.status === "PROJECTING";
  if (shouldPoll && !pollTimer) {
    pollTimer = setInterval(pollReview, 2000);
  } else if (!shouldPoll) {
    stopPolling();
  }
}

function stopPolling(): void {
  if (pollTimer) clearInterval(pollTimer);
  pollTimer = null;
}

async function pollReview(): Promise<void> {
  if (!selectedBatch.value || pollInFlight) return;
  if (selectedBatch.value.status === "EXTRACTING") {
    pollInFlight = true;
    const batchID = selectedBatch.value.batchId;
    try {
      const { batch } = await getAdminBatch(batchID);
      if (selectedBatch.value?.batchId !== batchID) return;
      selectedBatch.value = batch;
      const index = batches.value.findIndex(
        (item) => item.batchId === batchID,
      );
      if (index >= 0) batches.value[index] = batch;
      if (
        batch.status === "REVIEW_READY" ||
        batch.status === "REVIEWING"
      ) {
        await loadReview();
      } else {
        review.value = null;
      }
    } catch (cause) {
      if (selectedBatch.value?.batchId !== batchID) return;
      if (cause instanceof GatewayError && cause.status === 401) {
        const shouldNotify = !authRequired.value;
        authRequired.value = true;
        if (shouldNotify) showOperationError(cause, "登录状态校验失败");
      } else {
        backgroundError.value = humanizeReviewMessage(
          cause instanceof Error ? cause.message : String(cause),
        );
      }
    } finally {
      syncPolling();
      pollInFlight = false;
    }
    return;
  }
  pollInFlight = true;
  const requestVersion = reviewLoadVersion;
  const batchID = selectedBatch.value.batchId;
  const documentID = selectedDocumentID.value;
  try {
    const refreshed = await getAdminCharterRuleReview(
      batchID,
      documentID,
    );
    if (
      requestVersion !== reviewLoadVersion ||
      selectedBatch.value?.batchId !== batchID ||
      selectedDocumentID.value !== documentID
    ) {
      return;
    }
    review.value = refreshed;
    await loadRuleSetContext(requestVersion);
  } catch (cause) {
    if (
      requestVersion !== reviewLoadVersion ||
      selectedBatch.value?.batchId !== batchID ||
      selectedDocumentID.value !== documentID
    ) {
      return;
    }
    if (cause instanceof GatewayError && cause.status === 401) {
      const shouldNotify = !authRequired.value;
      authRequired.value = true;
      if (shouldNotify) showOperationError(cause, "登录状态校验失败");
    } else {
      backgroundError.value = humanizeReviewMessage(
        cause instanceof Error ? cause.message : String(cause),
      );
    }
  } finally {
    syncPolling();
    pollInFlight = false;
  }
}

function candidateNumber(candidateID: string): number {
  return candidates.value.findIndex(
    (candidate) => candidate.candidate_id === candidateID,
  ) + 1;
}

function formatBatchCreatedAt(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  return new Intl.DateTimeFormat("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(date);
}

function batchPickerLabel(batch: AdminExtractionBatch): string {
  const school = batch.schoolNames.join("、") || "未命名学校";
  const years = batch.applicationYears.join("、");
  const prefix = `${school}${years ? ` · ${years}` : ""}`;
  if (batch.status === "EXTRACTING") {
    return `${prefix} · 抽取中 ${batch.completedBatchCount ?? 0}/${
      batch.totalBatchCount ?? 0
    } 批`;
  }
  return `${prefix} · ${formatBatchCreatedAt(batch.createdAt)} · ${
    batch.candidateCount
  } 条候选`;
}

function extractionProgressPercent(
  batch: AdminExtractionBatch,
): number {
  const total = batch.totalUnitCount || batch.totalBatchCount || 0;
  const processed = batch.totalUnitCount
    ? batch.processedUnitCount
    : batch.completedBatchCount;
  if (total <= 0) return 0;
  return Math.min(100, Math.max(0, Math.round((processed / total) * 100)));
}

function extractionProgressState(
  batch: AdminExtractionBatch,
): string {
  if (batch.progressState) return batch.progressState;
  if (batch.status === "EXTRACTING") {
    return (batch.recoveryCount ?? 0) > 0 ? "RECOVERING" : "RUNNING";
  }
  if ((batch.contentFailureCount ?? 0) > 0) return "CONTENT_FAILURE";
  return batch.status === "FAILED" ? "FAILED" : "COMPLETED";
}

function showsExtractionProgress(
  batch: AdminExtractionBatch,
): boolean {
  const state = extractionProgressState(batch);
  return (
    batch.status === "EXTRACTING" ||
    state === "INFRASTRUCTURE_FAILURE" ||
    state === "CONTENT_FAILURE" ||
    (batch.contentFailureCount ?? 0) > 0
  );
}

type ExtractionProgressMeta = {
  heading: string;
  label: string;
  tone: "success" | "warning" | "info";
};

const EXTRACTION_PROGRESS_META: Record<string, ExtractionProgressMeta> = {
  INFRASTRUCTURE_FAILURE: {
    heading: "抽取暂时中断，可继续重试",
    label: "基础设施失败",
    tone: "warning",
  },
  RECOVERING: {
    heading: "正在恢复抽取",
    label: "恢复中",
    tone: "info",
  },
  CONTENT_FAILURE: {
    heading: "抽取完成，但有内容级失败",
    label: "内容级失败",
    tone: "warning",
  },
  COMPLETED: {
    heading: "规则抽取已完成",
    label: "已完成",
    tone: "success",
  },
  FAILED: {
    heading: "正在抽取",
    label: "抽取失败",
    tone: "info",
  },
};

const DEFAULT_EXTRACTION_PROGRESS_META: ExtractionProgressMeta = {
  heading: "正在抽取",
  label: "执行中",
  tone: "info",
};

function extractionProgressMeta(
  batch: AdminExtractionBatch,
): ExtractionProgressMeta {
  return (
    EXTRACTION_PROGRESS_META[extractionProgressState(batch)] ??
    DEFAULT_EXTRACTION_PROGRESS_META
  );
}

function extractionProgressHeading(
  batch: AdminExtractionBatch,
): string {
  return extractionProgressMeta(batch).heading;
}

function extractionProgressStateLabel(
  batch: AdminExtractionBatch,
): string {
  return extractionProgressMeta(batch).label;
}

function extractionProgressTone(
  batch: AdminExtractionBatch,
): "success" | "warning" | "info" {
  return extractionProgressMeta(batch).tone;
}

function formatExtractionElapsed(seconds: number): string {
  const normalized = Math.max(0, Math.floor(seconds || 0));
  const minutes = Math.floor(normalized / 60);
  const remaining = normalized % 60;
  return minutes > 0 ? `${minutes} 分 ${remaining} 秒` : `${remaining} 秒`;
}

function formatMicroCNY(value: number | null | undefined): string {
  if (value === null || value === undefined) return "不可用";
  const sign = value < 0 ? "-" : "";
  return `${sign}¥${(Math.abs(value) / 1_000_000).toFixed(4)}`;
}

function prefilterModeLabel(mode: string): string {
  switch (mode) {
    case "ENABLED":
      return "预筛已启用";
    case "SHADOW":
      return "影子观察";
    case "DISABLED":
      return "预筛未启用";
    case "UNKNOWN":
      return "预筛状态未知";
    default:
      return mode || "预筛状态未知";
  }
}

function prefilterMetricCount(
  contextCount: number | null | undefined,
  sourceUnitCount: number,
): string {
  if (contextCount === null || contextCount === undefined) {
    return String(sourceUnitCount);
  }
  return `${contextCount} 条上下文 / ${sourceUnitCount} 个来源单元`;
}

function prefilterEstimateStatusLabel(status: string): string {
  return status === "AVAILABLE" ? "估算可用" : "估算不可用";
}

function prefilterEstimateUnavailableLabel(
  reason: string | undefined,
): string {
  switch (reason) {
    case "PREFILTER_DISABLED":
      return "该批次未启用预筛，不计算相对节省。";
    case "PREFILTER_OBSERVATIONS_MISSING":
      return "历史批次缺少预筛观察记录，无法计算无预筛基线批次与成本估算。";
    case "EXTRACTION_INCOMPLETE":
      return "抽取尚未完成或批次失败，当前调用数据不完整，暂不估算无预筛成本。";
    case "NO_MAIN_MODEL_PROCESSED_UNITS":
      return "该批次没有可供估算的主模型处理单元。";
    case "MAIN_MODEL_CALLS_MISSING":
      return "缺少主模型调用账本，无法估算无预筛成本。";
    case "TOKEN_USAGE_MISSING":
      return "调用账本缺少完整的输入或输出 token 用量，无法估算。";
    case "CALL_COST_MISSING":
      return "调用账本中的实际费用不完整，无法计算净节省。";
    case "PRICE_TABLE_MISSING":
      return "当前价格表缺少该批次主模型的计价项，无法估算。";
    case "BASELINE_BATCHES_UNAVAILABLE":
      return "缺少批次计划宽度，无法估算无预筛批次数。";
    default:
      return "当前批次的数据不足以估算无预筛成本。";
  }
}

function candidateClause(candidateID: string): CharterClause | null {
  return (
    clauses.value.find((clause) =>
      clause.candidateIDs.includes(candidateID),
    ) ?? null
  );
}

function scrollPanelToElement(
  panel: HTMLElement | null,
  elementID: string,
): void {
  const target = document.getElementById(elementID);
  if (!panel || !target) return;
  const header = panel.querySelector<HTMLElement>(
    ":scope > .charter-panel-header",
  );
  const headerHeight = header?.offsetHeight ?? 0;
  const panelTop = panel.getBoundingClientRect().top;
  const targetTop = target.getBoundingClientRect().top;
  const top = panel.scrollTop + targetTop - panelTop - headerHeight - 12;
  const nextTop = Math.max(0, top);
  if (typeof panel.scrollTo === "function") {
    panel.scrollTo({
      top: nextTop,
      behavior: "smooth",
    });
  } else {
    panel.scrollTop = nextTop;
  }
}

function focusCandidate(candidate: CharterRuleReviewCandidate): void {
  selectedCandidateID.value = candidate.candidate_id;
  selectedAdvisoryClauseIDs.value = [];
  const clause = candidateClause(candidate.candidate_id);
  selectedClauseID.value = clause?.clauseId ?? "";
  if (clause) {
    scrollPanelToElement(charterPanel.value, `clause-${clause.clauseId}`);
  }
}

function focusRuleCard(candidateID: string): void {
  selectedCandidateID.value = candidateID;
  selectedAdvisoryClauseIDs.value = [];
  const clause = candidateClause(candidateID);
  selectedClauseID.value = clause?.clauseId ?? "";
  scrollPanelToElement(rulesPanel.value, `rule-${candidateID}`);
}

function focusClause(clause: CharterClause): void {
  selectedClauseID.value = clause.clauseId;
  selectedCandidateID.value = clause.candidateIDs[0] ?? "";
  selectedAdvisoryClauseIDs.value = [];
  if (clause.candidateIDs[0]) {
    scrollPanelToElement(
      rulesPanel.value,
      `rule-${clause.candidateIDs[0]}`,
    );
  }
}

function focusAdvisory(advisory: CharterEligibilityAdvisory): void {
  const sourceUnitIDs = new Set(
    [
      advisory.source_unit_id,
      ...advisory.evidence.map((evidence) => evidence.source_unit_id),
    ].filter(Boolean),
  );
  const targets = clauses.value.filter((clause) =>
    (clause.sourceUnitIDs ?? [clause.clauseId]).some((unitID) =>
      sourceUnitIDs.has(unitID),
    ),
  );
  if (!targets.length) {
    notice.value = "这条提醒没有匹配到左侧章程条款，请检查原文证据。";
    return;
  }
  selectedCandidateID.value = "";
  selectedClauseID.value = "";
  selectedAdvisoryClauseIDs.value = targets.map(
    (clause) => clause.clauseId,
  );
  scrollPanelToElement(
    charterPanel.value,
    `clause-${targets[0].clauseId}`,
  );
}

function focusGlobalHealthPrerequisite(
  prerequisite: CharterGlobalHealthPrerequisite,
): void {
  const sourceUnitIDs = new Set(
    [
      prerequisite.source_unit_id,
      ...(prerequisite.source_unit_ids ?? []),
      ...(prerequisite.evidence ?? []).map(
        (evidence) => evidence.source_unit_id,
      ),
    ].filter(Boolean),
  );
  const targets = clauses.value.filter((clause) =>
    (clause.sourceUnitIDs ?? [clause.clauseId]).some((unitID) =>
      sourceUnitIDs.has(unitID),
    ),
  );
  if (!targets.length) {
    notice.value =
      "这条全局健康前置条款没有匹配到左侧章程条款，请检查原文证据。";
    return;
  }
  selectedCandidateID.value = "";
  selectedClauseID.value = "";
  selectedAdvisoryClauseIDs.value = [];
  selectedClauseID.value = targets[0].clauseId;
  scrollPanelToElement(
    charterPanel.value,
    `clause-${targets[0].clauseId}`,
  );
}

function openWrongFeedback(candidate: CharterRuleReviewCandidate): void {
  const clause = candidateClause(candidate.candidate_id);
  if (!clause) {
    notice.value = "当前规则没有匹配到明确条款，请先在右侧检查规则来源。";
    return;
  }
  feedbackKind.value = "WRONG_RULE";
  feedbackCandidate.value = candidate;
  feedbackClause.value = clause;
  feedbackReasonCode.value = "";
  feedbackNote.value = "";
  feedbackValidationError.value = "";
  feedbackResult.value = null;
  feedbackEvidenceIDs.value =
    candidate.evidence?.map((evidence) => evidence.evidence_id) ?? [];
}

function openMissingFeedback(clause: CharterClause): void {
  feedbackKind.value = "MISSING_RULE";
  feedbackCandidate.value = null;
  feedbackClause.value = clause;
  feedbackSourceUnitID.value = "";
  feedbackReasonCode.value = "";
  feedbackNote.value = "";
  feedbackValidationError.value = "";
  feedbackResult.value = null;
  feedbackEvidenceIDs.value = [];
}

function clauseSourceUnits(
  clause: CharterClause,
): CharterRuleReviewSourceUnit[] {
  return (
    clause.sourceUnits ??
    (clause.sourceUnit ? [clause.sourceUnit] : [])
  );
}

function clauseHasUnresolvedSourceUnits(
  clause: CharterClause,
): boolean {
  return clauseSourceUnits(clause).some(
    (unit) => !unit.disposition,
  );
}

function contextMemberUnits(
  clause: CharterClause,
): CharterRuleReviewSourceUnit[] {
  const units = clauseSourceUnits(clause);
  const order = new Map(
    (clause.context?.members ?? []).map((member, index) => [
      member.unit_id,
      index,
    ]),
  );
  return units
    .map((unit, index) => ({ unit, index }))
    .sort((left, right) => {
      const leftOrder =
        order.get(left.unit.unit_id) ?? units.length + left.index;
      const rightOrder =
        order.get(right.unit.unit_id) ?? units.length + right.index;
      return leftOrder - rightOrder;
    })
    .map((item) => item.unit);
}

function contextMemberTitle(
  unit: CharterRuleReviewSourceUnit,
): string {
  const firstLine =
    unit.text.trim().split(/\r?\n/, 1)[0]?.trim() ?? "";
  return firstLine.length > 72
    ? `${firstLine.slice(0, 72)}…`
    : firstLine || `来源单元 ${unit.unit_id}`;
}

function contextMemberCandidateIDs(
  clause: CharterClause,
  unit: CharterRuleReviewSourceUnit,
): string[] {
  const clauseCandidateIDs = new Set(clause.candidateIDs);
  const candidatesByEvidence = clause.candidateIDs.filter(
    (candidateID) => {
      const candidate = candidateByID.value.get(candidateID);
      if (!candidate) return false;
      return [
        ...(candidate.evidence ?? []),
        ...(candidate.primary_evidence ?? []),
      ].some(
        (evidence) => evidence.source_unit_id === unit.unit_id,
      );
    },
  );
  return [
    ...new Set([
      ...candidatesByEvidence,
      ...(unit.candidate_ids ?? []).filter((candidateID) =>
        clauseCandidateIDs.has(candidateID),
      ),
    ]),
  ].filter((candidateID) => candidateByID.value.has(candidateID));
}

function contextMemberDispositionLabel(
  unit: CharterRuleReviewSourceUnit,
): string {
  return (
    {
      RULE: "已形成规则",
      ADVISORY: "资格风险提醒",
      NOT_RELEVANT: "无需规则",
      NO_RULE_EXPLAINED: "无需规则（已说明）",
      OUT_OF_V1_SCOPE: "超出当前支持范围",
      UNSUPPORTED: "自动抽取失败",
      GLOBAL_HEALTH_PREREQUISITE: "全局健康前置",
      MANUAL_EXCLUSION: "已人工排除",
    }[unit.disposition] ?? "待处理"
  );
}

function contextMemberDispositionTone(
  unit: CharterRuleReviewSourceUnit,
): "success" | "info" | "warning" | "danger" {
  if (unit.disposition === "UNSUPPORTED") return "danger";
  if (!unit.disposition) return "warning";
  if (
    unit.disposition === "RULE" ||
    unit.disposition === "GLOBAL_HEALTH_PREREQUISITE"
  ) {
    return "success";
  }
  return "info";
}

function contextMemberEvidenceSegments(
  clause: CharterClause,
  unit: CharterRuleReviewSourceUnit,
) {
  const memberClause: CharterClause = {
    ...clause,
    clauseId: `${clause.clauseId}-${unit.unit_id}`,
    label: contextMemberTitle(unit),
    sectionPath: unit.source_section,
    start: unit.start,
    end: unit.end,
    text: unit.text,
    candidateIDs: contextMemberCandidateIDs(clause, unit),
    sourceUnitIDs: [unit.unit_id],
    sourceUnit: unit,
    sourceUnits: [unit],
    context: undefined,
  };
  return clauseEvidenceSegments(memberClause);
}

function looksLikeAdvisoryUnit(
  unit: CharterRuleReviewSourceUnit,
): boolean {
  return /慎重|谨慎|提醒|建议|不宜|注意/.test(unit.text);
}

function advisoryReextractionUnits(
  clause: CharterClause,
): CharterRuleReviewSourceUnit[] {
  return reextractableSourceUnits(
    clauseSourceUnits(clause),
  ).filter(looksLikeAdvisoryUnit);
}

function ruleReextractionUnits(
  clause: CharterClause,
): CharterRuleReviewSourceUnit[] {
  return reextractableSourceUnits(
    clauseSourceUnits(clause),
  ).filter((unit) => !looksLikeAdvisoryUnit(unit));
}

function exceptionResolutionUnit(
  clause: CharterClause,
): CharterRuleReviewSourceUnit | null {
  const unsupported = (
    clause.sourceUnits ??
    (clause.sourceUnit ? [clause.sourceUnit] : [])
  ).filter((unit) => unit.disposition === "UNSUPPORTED");
  return (
    unsupported.find(
      (unit) => reextractableSourceUnits([unit]).length === 0,
    ) ??
    unsupported[0] ??
    null
  );
}

function failedSourceUnits(
  clause: CharterClause,
): CharterRuleReviewSourceUnit[] {
  return (
    clause.sourceUnits ??
    (clause.sourceUnit ? [clause.sourceUnit] : [])
  ).filter((unit) => Boolean(unit.failure_code));
}

function sourceUnitItemLabel(
  unit: CharterRuleReviewSourceUnit,
  index: number,
): string {
  const match = unit.text.trim().match(/^(\d+)\s*[.、．]/);
  return match ? `第 ${match[1]} 点` : `第 ${index + 1} 项`;
}

function exceptionResolutionActionLabel(clause: CharterClause): string {
  const unit = exceptionResolutionUnit(clause);
  if (!unit) return "处理异常";
  const units = clauseSourceUnits(clause);
  if (units.length <= 1) return "处理异常";
  const index = units.findIndex((item) => item.unit_id === unit.unit_id);
  return `处理${sourceUnitItemLabel(unit, Math.max(index, 0))}异常`;
}

function ruleReextractionActionLabel(
  clause: CharterClause,
  unit: CharterRuleReviewSourceUnit,
): string {
  const units = clauseSourceUnits(clause);
  if (units.length <= 1) return "重新抽取规则";
  const index = units.findIndex((item) => item.unit_id === unit.unit_id);
  return `重新抽取${sourceUnitItemLabel(unit, Math.max(index, 0))}规则`;
}

function openRuleReextract(
  clause: CharterClause,
  unit: CharterRuleReviewSourceUnit,
): void {
  openMissingFeedback(clause);
  feedbackSourceUnitID.value = unit.unit_id;
  feedbackReasonCode.value =
    review.value?.feedback_reason_options.find(
      (option) => option.kind === "MISSING_RULE",
    )?.code ?? "";
}

function openAdvisoryReextract(clause: CharterClause): void {
  const units = advisoryReextractionUnits(clause);
  if (!units.length) {
    notice.value = "这条内容需要人工处理异常，不能重新抽取。";
    return;
  }
  openMissingFeedback(clause);
  feedbackKind.value = "MISSING_ADVISORY";
  feedbackSourceUnitID.value = units[0].unit_id;
  feedbackReasonCode.value = "ADVISORY_NOT_EXTRACTED";
}

function openClauseExceptionResolution(clause: CharterClause): void {
  const unit = exceptionResolutionUnit(clause);
  if (unit) openExceptionResolution(unit);
}

function inferredAffectedMajorNames(text: string): string {
  const names = new Set<string>();
  for (const pattern of [
    /([\p{Script=Han}A-Za-z0-9（）()·\-]{2,50})专业/gu,
    /([\p{Script=Han}A-Za-z0-9（）()·\-]{2,50})限招/gu,
  ]) {
    for (const match of text.matchAll(pattern)) {
      const name = String(match[1] ?? "")
        .replace(/^(?:其中|以及|并且)/, "")
        .trim();
      if (name && !name.includes("招生专业")) names.add(name);
    }
  }
  return [...names].join("、");
}

function openExceptionResolution(unit: CharterRuleReviewSourceUnit): void {
  exceptionUnit.value = unit;
  exceptionDisposition.value = "";
  exceptionReasonCode.value = "PROFILE_FIELD_UNSUPPORTED";
  exceptionMajorNames.value = "";
  exceptionNote.value = "";
  exceptionError.value = "";
  exceptionResult.value = null;
}

function closeExceptionResolution(): void {
  if (exceptionSubmitting.value) return;
  exceptionUnit.value = null;
  exceptionDisposition.value = "";
  exceptionReasonCode.value = "PROFILE_FIELD_UNSUPPORTED";
  exceptionMajorNames.value = "";
  exceptionNote.value = "";
  exceptionError.value = "";
  exceptionResult.value = null;
}

function onExceptionDispositionChange(): void {
  exceptionError.value = "";
  if (
    exceptionDisposition.value === "MANUAL_EXCLUSION" &&
    !exceptionMajorNames.value &&
    exceptionUnit.value
  ) {
    exceptionMajorNames.value = inferredAffectedMajorNames(
      exceptionUnit.value.text,
    );
    return;
  }
  if (exceptionDisposition.value !== "MANUAL_EXCLUSION") {
    exceptionMajorNames.value = "";
  }
}

function exceptionSubmitLabel(): string {
  switch (exceptionDisposition.value) {
    case "NO_RULE_EXPLAINED":
      return "确认无需规则";
    case "OUT_OF_V1_SCOPE":
      return "确认 V1 范围外";
    case "MANUAL_EXCLUSION":
      return "确认人工排除";
    default:
      return "确认处理";
  }
}

async function submitExceptionResolution(): Promise<void> {
  const unit = exceptionUnit.value;
  if (!review.value || !unit) return;
  const disposition = exceptionDisposition.value;
  if (!disposition) {
    exceptionError.value = "请先选择处置类型。";
    return;
  }
  const rationale = exceptionNote.value.trim();
  if (!rationale) {
    exceptionError.value =
      disposition === "MANUAL_EXCLUSION"
        ? "请确认受影响专业，并填写处理说明。"
        : "请填写处理说明。";
    return;
  }
  let names: string[] = [];
  if (disposition === "MANUAL_EXCLUSION") {
    names = [
      ...new Set(
        exceptionMajorNames.value
          .split(/[、,，\n]/)
          .map((name) => name.trim())
          .filter(Boolean),
      ),
    ];
    if (!names.length) {
      exceptionError.value = "请确认受影响专业，并填写处理说明。";
      return;
    }
  }
  exceptionSubmitting.value = true;
  exceptionError.value = "";
  try {
    review.value = await setAdminCharterRuleSourceUnitDisposition({
      batchId: review.value.batch.batch_id,
      docId: review.value.selected_document.doc_id,
      unitId: unit.unit_id,
      disposition,
      reasonCode:
        disposition === "MANUAL_EXCLUSION"
          ? exceptionReasonCode.value
          : undefined,
      rationale,
      affectedMajorNames:
        disposition === "MANUAL_EXCLUSION" ? names : undefined,
      idempotencyKey: newKey("source-unit-exception"),
    });
    if (disposition === "NO_RULE_EXPLAINED") {
      exceptionResult.value = {
        success: true,
        title: "无需规则已记录",
        message: "已记录为无需规则，不会排除任何专业或专业组。",
      };
    } else if (disposition === "OUT_OF_V1_SCOPE") {
      exceptionResult.value = {
        success: true,
        title: "已标记为超出 V1 范围",
        message: "该条款不会生成规则，也不会排除任何专业或专业组。",
      };
    } else {
      exceptionResult.value = {
        success: true,
        title: "人工排除已记录",
        message: `已确认人工排除：${names.join("、")}。相关专业不会进入推荐。`,
      };
    }
  } catch (cause) {
    exceptionResult.value = {
      success: false,
      title: "未能处理异常",
      message:
        cause instanceof Error ? cause.message : String(cause),
    };
  } finally {
    exceptionSubmitting.value = false;
  }
}

function closeFeedback(): void {
  if (busy.value || feedbackSubmitting.value) return;
  feedbackKind.value = "";
  feedbackCandidate.value = null;
  feedbackClause.value = null;
  feedbackSourceUnitID.value = "";
  feedbackReasonCode.value = "";
  feedbackNote.value = "";
  feedbackValidationError.value = "";
  feedbackResult.value = null;
  feedbackEvidenceIDs.value = [];
}

function returnToFeedbackEdit(): void {
  feedbackValidationError.value = "";
  feedbackResult.value = null;
}

async function submitFeedback(): Promise<void> {
  const kind = feedbackKind.value;
  const clause = feedbackClause.value;
  const currentReview = review.value;
  feedbackValidationError.value = "";
  if (
    !currentReview ||
    !clause ||
    (kind !== "WRONG_RULE" &&
      kind !== "MISSING_RULE" &&
      kind !== "MISSING_ADVISORY") ||
    (kind === "MISSING_ADVISORY" &&
      (!feedbackSourceUnitID.value ||
        !feedbackSourceUnits.value.some(
          (unit) => unit.unit_id === feedbackSourceUnitID.value,
        ))) ||
    (kind === "WRONG_RULE" &&
      currentReview.batch.extraction_contract_version ===
        "SOURCE_UNIT_COVERAGE_V1" &&
      feedbackEvidenceIDs.value.length === 0) ||
    !feedbackReasonCode.value ||
    !feedbackNote.value.trim()
  ) {
    feedbackValidationError.value =
      "请选择审核原因，并填写至少一句审核说明。";
    return;
  }
  feedbackSubmitting.value = true;
  try {
    const sourceUnitContract =
      currentReview.batch.extraction_contract_version ===
      "SOURCE_UNIT_COVERAGE_V1";
    const evidenceSourceUnitIDs = (feedbackCandidate.value?.evidence ?? [])
      .filter((evidence) =>
        feedbackEvidenceIDs.value.includes(evidence.evidence_id),
      )
      .map((evidence) => evidence.source_unit_id);
    const requestedSourceUnitIDs =
      kind === "MISSING_ADVISORY"
        ? [feedbackSourceUnitID.value]
        : kind === "MISSING_RULE" && feedbackSourceUnitID.value
          ? [feedbackSourceUnitID.value]
          : (clause.sourceUnitIDs ??
            (clause.sourceUnit?.unit_id
              ? [clause.sourceUnit.unit_id]
              : [clause.clauseId]));
    review.value = await submitAdminRuleExtractionFeedback(
      currentReview.batch.batch_id,
      {
        doc_id: currentReview.selected_document.doc_id,
        candidate_id: feedbackCandidate.value?.candidate_id,
        feedback_kind: kind,
        reason_code: feedbackReasonCode.value,
        review_note: feedbackNote.value.trim(),
        ...(sourceUnitContract
          ? {
              semantic_rule_id:
                kind === "WRONG_RULE"
                  ? feedbackCandidate.value?.semantic_rule_id
                  : undefined,
              source_unit_ids:
                kind === "WRONG_RULE"
                  ? evidenceSourceUnitIDs
                  : requestedSourceUnitIDs,
              evidence_ids:
                kind === "WRONG_RULE"
                  ? feedbackEvidenceIDs.value
                  : undefined,
              target_contract_version: "SOURCE_UNIT_FEEDBACK_V1",
            }
          : {
              clause_id: clause.clauseId,
              clause_section: clause.sectionPath,
              clause_start: clause.start,
              clause_end: clause.end,
              clause_text: clause.text,
              target_contract_version: "LEGACY_CLAUSE_V1",
            }),
        idempotency_key: newKey("rule-feedback"),
      },
    );
    feedbackResult.value = {
      status: "success",
      title: "提交成功",
      message: "审核反馈已提交，已进入重新抽取队列。",
      detail:
        "后台完成重新抽取后，规则和条款状态会自动刷新，你可以关闭此窗口继续查看。",
    };
    feedbackKind.value = "";
    feedbackCandidate.value = null;
    feedbackClause.value = null;
    feedbackSourceUnitID.value = "";
    feedbackEvidenceIDs.value = [];
    notice.value =
      "审核反馈已提交，后台正在重新抽取；处理完成后会自动刷新。";
    syncPolling();
  } catch (cause) {
    if (cause instanceof GatewayError && cause.status === 401) {
      authRequired.value = true;
    }
    feedbackResult.value = {
      status: "failure",
      title: "提交失败",
      message: humanizeReviewMessage(
        cause instanceof Error ? cause.message : String(cause),
      ),
      detail:
        "已填写的原因和审核说明仍保留。你可以返回修改，或稍后重新提交。",
    };
  } finally {
    feedbackSubmitting.value = false;
  }
}

async function retryJob(jobID: string): Promise<void> {
  await run(async () => {
    review.value = await retryAdminRuleReextractionJob({
      jobId: jobID,
      idempotencyKey: newKey("retry-rule-reextract"),
    });
    notice.value = "失败任务已重新进入后台抽取队列。";
    syncPolling();
  }, "重试失败抽取失败");
}

async function publishSkill(): Promise<void> {
  if (!review.value?.latest_draft_skill) return;
  await run(async () => {
    await publishAdminRuleExtractionSkill({
      skillVersionId: review.value!.latest_draft_skill!.skill_version_id,
      idempotencyKey: newKey("publish-rule-skill"),
    });
    await loadReview();
    notice.value = "新的规则抽取 Skill 已发布，将从后续重新抽取任务开始生效。";
  }, "发布抽取 Skill 失败");
}

function feedbackForCandidate(
  candidateID: string,
): CharterRuleReviewFeedback[] {
  return (review.value?.feedbacks ?? []).filter(
    (feedback) => feedback.candidate_id === candidateID,
  );
}

function feedbackForClause(clause: CharterClause): CharterRuleReviewFeedback[] {
  return (review.value?.feedbacks ?? []).filter(
    (feedback) =>
      feedback.clause_id === clause.clauseId ||
      feedback.clause_group_id === clause.sourceUnit?.clause_group_id ||
      (feedback.source_unit_ids ?? []).some((unitID) =>
        (clause.sourceUnitIDs ?? [clause.clauseId]).includes(unitID),
      ),
  );
}

function feedbackThreadsForClause(
  clause: CharterClause,
): FeedbackThread[] {
  const thread = summarizeFeedbackThread(
    feedbackForClause(clause),
  );
  return thread ? [thread] : [];
}

function feedbackThreadsForCandidate(
  candidateID: string,
): FeedbackThread[] {
  const thread = summarizeFeedbackThread(
    feedbackForCandidate(candidateID),
  );
  return thread ? [thread] : [];
}

function canRetryLatestFeedback(
  feedback: CharterRuleReviewFeedback,
  clause?: CharterClause,
): boolean {
  if (feedback.reextraction_status !== "FAILED") return false;
  if (clause) {
    const units = clauseSourceUnits(clause);
    const selected = units.filter((unit) =>
      (feedback.source_unit_ids ?? []).includes(unit.unit_id),
    );
    const targetUnits = selected.length ? selected : units;
    if (
      targetUnits.length > 0 &&
      feedback.feedback_kind === "MISSING_RULE" &&
      targetUnits.every(looksLikeAdvisoryUnit)
    ) {
      return false;
    }
    if (
      targetUnits.length > 0 &&
      feedback.feedback_kind === "MISSING_ADVISORY" &&
      targetUnits.every((unit) => !looksLikeAdvisoryUnit(unit))
    ) {
      return false;
    }
  }
  return true;
}

function reextractionFailureDetail(
  feedback: CharterRuleReviewFeedback,
): string {
  if (feedback.reextraction_status !== "FAILED") return "";
  const job = review.value?.jobs.find(
    (item) => item.job_id === feedback.reextraction_job_id,
  );
  const raw = job?.error_message?.trim() ?? "";
  if (raw === "REEXTRACTION_FEEDBACK_UNRESOLVED") {
    if (feedback.feedback_kind === "MISSING_ADVISORY") {
      return "本次按“资格风险提醒”重抽，但未生成提醒；该条款可能属于硬规则，请使用“重新抽取规则”。";
    }
    if (feedback.feedback_kind === "MISSING_RULE") {
      return "本次重抽未生成有效硬规则，请核对后重新提交。";
    }
    return "本次重抽结果未解决所选反馈，请调整反馈类型后重试。";
  }
  return raw ? humanizeReviewMessage(raw) : "";
}

function candidateRulePresentation(
  candidate: CharterRuleReviewCandidate,
): { scope: string; logic: string } {
  const explanation = explainRule(candidate.normalized_rule_json);
  const names = candidateMajorNames(candidate);
  const academicUnitNames = candidateAcademicUnitNames(candidate);
  const specialPlanNames = candidateSpecialPlanNames(candidate);
  const applicableProvinces = candidateApplicableProvinces(candidate);
  const excludedNames = candidateStructuredScope(candidate).excluded;
  const scopeBasis =
    candidate.rule_template_semantic?.source_scope_basis ?? "";
  let scope = "当前规则未限定具体专业";
  const provinceScope = applicableProvinces.length
    ? `${provinceDisplayNames(applicableProvinces).join("、")}招生的`
    : "";
  if (names.length) {
    scope = `仅限${provinceScope}${names.join("、")}${names.at(-1)?.endsWith("专业") ? "" : "专业"}`;
  } else if (academicUnitNames.length) {
    scope = `仅限${provinceScope}${academicUnitNames.join("、")}专业`;
  } else if (specialPlanNames.length) {
    scope = `仅限${provinceScope}${specialPlanNames.join("、")}专业`;
  } else if (scopeBasis === "ALL_MAJORS_EXPLICIT") {
    scope = excludedNames.length
      ? "除以下专业外的全部招生专业"
      : "全部招生专业";
  } else if (scopeBasis === "SPECIAL_PLAN") {
    scope = "特殊计划专业（计划名称待核对）";
  }
  return {
    scope,
    logic:
      explanation?.summary ||
      "规则结构尚未生成可读判断逻辑，请人工复核原文证据和资格条件。",
  };
}

function candidateAcademicUnitNames(
  candidate: CharterRuleReviewCandidate,
): string[] {
  const templateNames =
    candidate.rule_template_semantic?.academic_unit_names ?? [];
  if (templateNames.length) {
    return [
      ...new Set(
        templateNames.map((name) => name.trim()).filter(Boolean),
      ),
    ];
  }
  try {
    const rule = JSON.parse(candidate.normalized_rule_json) as {
      academic_unit_names?: unknown;
    };
    if (Array.isArray(rule.academic_unit_names)) {
      return [
        ...new Set(
          rule.academic_unit_names
            .map((name) => String(name).trim())
            .filter(Boolean),
        ),
      ];
    }
  } catch {
    // 历史规则或损坏 JSON 由其他校验阻断。
  }
  return [];
}

function provinceDisplayNames(provinces: string[]): string[] {
  return provinces.map((province) => {
    if (["北京", "天津", "上海", "重庆"].includes(province)) {
      return `${province}市`;
    }
    if (
      ["内蒙古", "广西", "西藏", "宁夏", "新疆"].includes(province)
    ) {
      return `${province}自治区`;
    }
    return `${province}省`;
  });
}

function candidateSpecialPlanNames(
  candidate: CharterRuleReviewCandidate,
): string[] {
  const templateNames =
    candidate.rule_template_semantic?.special_plan_names ?? [];
  if (templateNames.length) {
    return [...new Set(templateNames.map((name) => name.trim()).filter(Boolean))];
  }
  try {
    const rule = JSON.parse(candidate.normalized_rule_json) as {
      special_plan_names?: unknown;
    };
    if (Array.isArray(rule.special_plan_names)) {
      return [
        ...new Set(
          rule.special_plan_names
            .map((name) => String(name).trim())
            .filter(Boolean),
        ),
      ];
    }
  } catch {
    // 历史规则或损坏 JSON 由其他校验阻断。
  }
  return [];
}

function candidateApplicableProvinces(
  candidate: CharterRuleReviewCandidate,
): string[] {
  const templateProvinces =
    candidate.rule_template_semantic?.applicable_provinces ?? [];
  if (templateProvinces.length) {
    return [
      ...new Set(
        templateProvinces.map((province) => province.trim()).filter(Boolean),
      ),
    ];
  }
  try {
    const rule = JSON.parse(candidate.normalized_rule_json) as {
      applicable_provinces?: unknown;
    };
    if (Array.isArray(rule.applicable_provinces)) {
      return [
        ...new Set(
          rule.applicable_provinces
            .map((province) => String(province).trim())
            .filter(Boolean),
        ),
      ];
    }
  } catch {
    // 同上。
  }
  return [];
}

function candidateEvidence(
  candidate: CharterRuleReviewCandidate,
): CharterRuleReviewEvidence[] {
  if (candidate.primary_evidence !== undefined) {
    return candidate.primary_evidence ?? [];
  }
  return candidate.evidence ?? [];
}

function candidateMajorNames(
  candidate: CharterRuleReviewCandidate,
): string[] {
  const templateMajorNames =
    candidate.rule_template_semantic?.source_major_names ?? [];
  if (templateMajorNames.length) {
    return [
      ...new Set(
        templateMajorNames
          .map((name) => name.trim())
          .filter(Boolean),
      ),
    ];
  }
  let ruleMajorNames: string[] = [];
  try {
    const rule = JSON.parse(candidate.normalized_rule_json) as {
      major_names?: unknown;
    };
    if (Array.isArray(rule.major_names)) {
      ruleMajorNames = rule.major_names
        .map((name) => String(name).trim())
        .filter(Boolean);
    }
  } catch {
    // Legacy or malformed rules fall back to compiled scope names.
  }
  return [
    ...new Set(
      [
        ...ruleMajorNames,
      ]
        .map((name) => name.trim())
        .filter(Boolean),
    ),
  ];
}

function candidateV1ScopeExclusions(
  candidate: CharterRuleReviewCandidate,
): CharterV1ScopeExclusion[] {
  const templateExclusions =
    candidate.rule_template_semantic?.v1_scope_exclusions;
  if (Array.isArray(templateExclusions)) {
    return templateExclusions;
  }
  try {
    const rule = JSON.parse(candidate.normalized_rule_json) as {
      v1_scope_exclusions?: unknown;
    };
    return Array.isArray(rule.v1_scope_exclusions)
      ? (rule.v1_scope_exclusions as CharterV1ScopeExclusion[])
      : [];
  } catch {
    return [];
  }
}

function candidateMajorScopeStatus(
  candidate: CharterRuleReviewCandidate,
): string {
  try {
    const rule = JSON.parse(candidate.normalized_rule_json) as {
      major_scope_status?: unknown;
    };
    return typeof rule.major_scope_status === "string"
      ? rule.major_scope_status
      : "";
  } catch {
    return "";
  }
}

interface CandidateEvidenceExcerpt {
  key: string;
  sourceLabel: string;
  segments: RuleEvidenceSegment[];
}

function evidenceSpan(
  evidence: CharterRuleReviewEvidence,
  text: string,
): { start: number; end: number } | null {
  const characters = Array.from(text);
  if (
    Number.isInteger(evidence.start) &&
    Number.isInteger(evidence.end) &&
    evidence.start >= 0 &&
    evidence.end > evidence.start &&
    characters.slice(evidence.start, evidence.end).join("") === evidence.quote
  ) {
    return { start: evidence.start, end: evidence.end };
  }
  const characterIndex = text.indexOf(evidence.quote);
  if (characterIndex < 0) return null;
  const start = Array.from(text.slice(0, characterIndex)).length;
  return { start, end: start + Array.from(evidence.quote).length };
}

function evidenceExcerptsFromItems(
  evidenceItems: CharterRuleReviewEvidence[],
): CandidateEvidenceExcerpt[] {
  const evidenceByUnit = new Map<
    string,
    CharterRuleReviewEvidence[]
  >();
  for (const evidence of evidenceItems) {
    evidenceByUnit.set(evidence.source_unit_id, [
      ...(evidenceByUnit.get(evidence.source_unit_id) ?? []),
      evidence,
    ]);
  }
  if (!evidenceByUnit.size) return [];
  return [...evidenceByUnit.entries()]
    .map(([sourceUnitID, evidence]) => {
      const unit = review.value?.source_units.find(
        (item) => item.unit_id === sourceUnitID,
      );
      const text =
        unit?.text.trim() ||
        evidence.map((item) => item.quote).join("\n");
      const spans = evidence
        .map((item) => evidenceSpan(item, text))
        .filter(
          (span): span is { start: number; end: number } =>
            span !== null,
        );
      const section = unit?.source_section ?? "";
      return {
        key: sourceUnitID,
        sourceLabel:
          articleLabelFromSection(section) ||
          section ||
          "招生章程原文",
        order: unit?.start ?? Number.MAX_SAFE_INTEGER,
        segments: evidenceTextSegments(text, spans),
      };
    })
    .sort((left, right) => left.order - right.order)
    .map(({ order: _order, ...excerpt }) => excerpt);
}

function candidateEvidenceExcerpts(
  candidate: CharterRuleReviewCandidate,
): CandidateEvidenceExcerpt[] {
  const excerpts = evidenceExcerptsFromItems(candidateEvidence(candidate));
  if (excerpts.length) return excerpts;
  const sourceText =
    clauses.value.find((clause) =>
      clause.candidateIDs.includes(candidate.candidate_id),
    )?.text.trim() ||
    candidate.source_text.trim() ||
    "";
  if (!sourceText) return [];
  return [
    {
      key: `candidate-${candidate.candidate_id}`,
      sourceLabel:
        articleLabelFromSection(candidate.source_section) ||
        candidate.source_section ||
        "招生章程原文",
      segments: highlightRuleEvidence(
        sourceText,
        candidate.normalized_rule_json,
      ),
    },
  ];
}

interface ParsedNormalizedReviewRule {
  rule_key?: unknown;
  reason_code?: unknown;
  major_scope_items?: unknown;
}

interface CandidateRuleScopeReference {
  candidateID: string;
  label: string;
  title: string;
}

interface CandidateInheritedScopeGroup {
  key: string;
  reference: CandidateRuleScopeReference | null;
  majorNames: string[];
}

interface CandidateStructuredScope {
  direct: string[];
  inherited: CandidateInheritedScopeGroup[];
  excluded: string[];
  inheritsFrom: string[];
}

function normalizedRuleReferenceKey(value: string): string {
  return value.trim().replace(/_[0-9a-f]{8}$/i, "");
}

function parsedNormalizedReviewRule(
  candidate: CharterRuleReviewCandidate,
): ParsedNormalizedReviewRule {
  try {
    const value = JSON.parse(candidate.normalized_rule_json);
    return typeof value === "object" && value !== null
      ? (value as ParsedNormalizedReviewRule)
      : {};
  } catch {
    return {};
  }
}

function candidateRuleShortTitle(rule: ParsedNormalizedReviewRule): string {
  const reasonCode = String(rule.reason_code ?? "").toUpperCase();
  if (reasonCode.includes("COLOR_WEAK")) return "色弱规则";
  if (reasonCode.includes("COLOR_BLIND")) return "色盲规则";
  if (reasonCode.includes("COLOR_DISCRIMINATION")) {
    return "颜色识别障碍规则";
  }
  if (reasonCode.includes("FOREIGN_LANGUAGE")) return "外语语种规则";
  return "";
}

function appendUniqueName(target: string[], name: string): void {
  const normalized = name.trim();
  if (normalized && !target.includes(normalized)) {
    target.push(normalized);
  }
}

function candidateStructuredScope(
  candidate: CharterRuleReviewCandidate,
): CandidateStructuredScope {
  const rule = parsedNormalizedReviewRule(candidate);
  const rawItems = Array.isArray(rule.major_scope_items)
    ? rule.major_scope_items
    : [];
  const direct: string[] = [];
  const excluded: string[] = [];
  const inheritsFrom: string[] = [];
  const inheritedByKey = new Map<
    string,
    CandidateInheritedScopeGroup
  >();
  for (const rawItem of rawItems) {
    if (typeof rawItem !== "object" || rawItem === null) continue;
    const item = rawItem as Record<string, unknown>;
    const relation = String(item.relation ?? "");
    const sourceName = String(item.source_name ?? "").trim();
    if (relation === "DIRECT") {
      appendUniqueName(direct, sourceName);
      continue;
    }
    if (relation === "ALL_MAJORS") {
      appendUniqueName(direct, "全部招生专业");
      continue;
    }
    if (relation === "EXCLUDED") {
      appendUniqueName(excluded, sourceName);
      continue;
    }
    if (relation !== "INHERITED") continue;
    const inheritsFromText = String(item.inherits_from ?? "").trim();
    appendUniqueName(inheritsFrom, inheritsFromText);
    const resolvedKeys = Array.isArray(item.resolved_rule_keys)
      ? item.resolved_rule_keys.map((key) => String(key))
      : [];
    let reference: CandidateRuleScopeReference | null = null;
    let groupKey = "";
    for (const key of resolvedKeys) {
      const resolved =
        ruleReferenceByKey.value.exact.get(key) ??
        ruleReferenceByKey.value.normalized.get(
          normalizedRuleReferenceKey(key),
        ) ??
        null;
      if (!resolved) continue;
      reference = resolved;
      groupKey = `rule:${key}`;
      break;
    }
    if (!reference) {
      groupKey = `unresolved:${inheritsFromText || "INHERITED"}`;
    }
    let group = inheritedByKey.get(groupKey);
    if (!group) {
      group = { key: groupKey, reference, majorNames: [] };
      inheritedByKey.set(groupKey, group);
    }
    appendUniqueName(group.majorNames, sourceName);
  }
  return {
    direct,
    inherited: [...inheritedByKey.values()],
    excluded,
    inheritsFrom,
  };
}

function candidateHasInheritedScope(
  candidate: CharterRuleReviewCandidate,
): boolean {
  return candidateStructuredScope(candidate).inherited.length > 0;
}

function focusInheritedRule(group: CandidateInheritedScopeGroup): void {
  if (group.reference) {
    focusRuleCard(group.reference.candidateID);
  }
}

function inheritedRuleReferenceLabel(
  group: CandidateInheritedScopeGroup,
): string {
  if (!group.reference) return "继承自未解析规则";
  const title = group.reference.title
    ? `（${group.reference.title}）`
    : "";
  return `继承自 ${group.reference.label}${title}`;
}

function clauseEvidenceSegments(clause: CharterClause) {
  if (review.value?.review_validity !== "LEGACY") {
    const spans: Array<{ start: number; end: number }> = [];
    const sourceUnitIDs = new Set(
      clause.sourceUnitIDs ?? [clause.clauseId],
    );
    for (const candidateID of clause.candidateIDs) {
      const candidate = candidateByID.value.get(candidateID);
      if (!candidate || candidate.review_status === "REJECTED") continue;
      for (const evidence of candidateEvidence(candidate)) {
        if (!sourceUnitIDs.has(evidence.source_unit_id)) continue;
        const start = clause.text.indexOf(evidence.quote);
        if (start < 0) continue;
        spans.push({ start, end: start + evidence.quote.length });
      }
    }
    return evidenceTextSegments(clause.text, spans);
  }
  const highlighted = new Set<string>();
  for (const candidateID of clause.candidateIDs) {
    const candidate = candidateByID.value.get(candidateID);
    if (!candidate || candidate.review_status === "REJECTED") continue;
    for (const segment of clauseRuleTextSegments(
      clause.text,
      candidate.normalized_rule_json,
    )) {
      if (segment.highlighted) highlighted.add(segment.text);
    }
  }
  const fallback = clauseRuleTextSegments(clause.text, "");
  return fallback.map((segment) => ({
    text: segment.text,
    highlighted: highlighted.has(segment.text.trim()),
  }));
}

function evidenceRoleLabel(role: CharterRuleReviewEvidence["role"]): string {
  return (
    {
      CONDITION: "限制条件",
      MAJOR_SCOPE: "作用范围",
      APPLICABILITY: "适用省份",
      EXCEPTION: "例外",
      SUPPORT: "补充依据",
    }[role] ?? role
  );
}

function evidenceSourceSection(evidence: CharterRuleReviewEvidence): string {
  const section =
    review.value?.source_units.find(
      (unit) => unit.unit_id === evidence.source_unit_id,
    )?.source_section ?? "";
  return articleLabelFromSection(section) || section || "未定位条款";
}

function sourceUnitSectionName(unitID: string): string {
  return (
    review.value?.source_units.find((unit) => unit.unit_id === unitID)
      ?.source_section ?? "未定位条款"
  );
}

function reviewValidityLabel(validity: string): string {
  return (
    {
      VALID: "证据审核有效",
      STALE: "证据审核已失效",
      LEGACY: "历史批次只读追溯",
    }[validity] ?? "证据状态未知"
  );
}

function candidateStatusLabel(status: string): string {
  return (
    {
      PENDING: "待核对",
      APPROVED: "已批准",
      AUTO_APPROVED: "自动批准",
      REJECTED: "已判定误抽",
      EXCLUDED: "无需审核",
    }[status] ?? "状态未知"
  );
}

function jobStatusLabel(status: string): string {
  return (
    {
      QUEUED: "等待重新抽取",
      RUNNING: "正在重新抽取",
      SUCCEEDED: "重新抽取完成",
      FAILED: "重新抽取失败",
    }[status] ?? "状态未知"
  );
}

function parseQualityStatusLabel(status: string): string {
  return (
    {
      PASS: "解析质量正常",
      WARNING: "解析需处理",
      BLOCKED: "解析已阻断",
      LEGACY_UNAVAILABLE: "旧版解析无法核验",
    }[status] ?? "解析质量未知"
  );
}

function parseQualityTone(status: string): string {
  return (
    {
      PASS: "success",
      WARNING: "warning",
      BLOCKED: "error",
      LEGACY_UNAVAILABLE: "neutral",
    }[status] ?? "neutral"
  );
}

function parseDiagnosticSeverityLabel(severity: string): string {
  return (
    {
      BLOCKER: "阻断",
      WARNING: "警告",
      INFO: "提示",
    }[severity] ?? severity
  );
}

function clauseContextBasisLabel(basis: string): string {
  return (
    {
      CLAUSE_GROUP: "显式条款结构",
      LEAD_IN_ITEMS: "引导语与编号子项",
      SECTION_GROUP: "同章节无编号段落",
      SINGLETON: "单一段落",
      TABLE_ROW: "表格行",
    }[basis] ?? "上下文结构"
  );
}

function clauseContextUnitTypeLabel(unitType: string): string {
  return (
    {
      ARTICLE: "条款",
      ITEM: "编号子项",
      PARAGRAPH: "段落",
      TABLE_ROW: "表格行",
    }[unitType] ?? "来源单元"
  );
}

function clauseContextUnitRoleLabel(role: string): string {
  return (
    {
      BODY: "正文",
      INTRODUCTION: "引导语",
      CONTEXT: "上下文",
    }[role] ?? "正文"
  );
}

function parseDiagnosticLocation(
  diagnostic: CharterParseDiagnostic,
): string {
  const pages = [
    ...new Set(
      diagnostic.locators
        .map((locator) => locator.page)
        .filter((page): page is number => Boolean(page)),
    ),
  ];
  if (pages.length) return pages.map((page) => `第 ${page} 页`).join("、");
  if (diagnostic.start_utf8 >= 0 && diagnostic.end_utf8 >= 0) {
    return `正文 UTF-8 ${diagnostic.start_utf8}-${diagnostic.end_utf8}`;
  }
  return "未提供位置";
}
</script>

<template>
  <main class="admin-shell charter-rule-review-shell">
    <AdminHeader :session="session" active="ruleExtraction" />

    <section class="admin-page-heading">
      <div>
        <span class="admin-page-kicker">招生章程审核</span>
        <h1>招生章程规则逐条核验</h1>
        <p>左侧查看完整章程，右侧核对规则；误抽和漏抽会触发后台重新抽取。</p>
      </div>
      <details class="admin-page-more-actions">
        <summary>更多操作</summary>
        <div class="admin-page-more-menu">
          <button type="button" class="secondary" :disabled="busy" @click="skillOpen = true">
            抽取经验与 Skill
            <span v-if="review?.latest_draft_skill" class="action-count">有草稿</span>
          </button>
          <button
            type="button"
            class="secondary"
            :disabled="busy || !latestRuleSet"
            @click="openSampling()"
          >
            投影与质量抽检
          </button>
        </div>
      </details>
    </section>

    <p v-if="authRequired" class="admin-alert error">
      需要员工登录。请前往 <a href="/admin/login.html">员工登录</a>。
    </p>
    <p
      v-if="backgroundError"
      class="admin-alert warning background-error-notice"
    >
      {{ backgroundError }}
    </p>
    <p v-if="notice" class="admin-alert success">{{ notice }}</p>

    <section
      v-if="charterNextStep"
      class="rule-set-next-step charter-next-step"
      :data-kind="charterNextStep.kind"
    >
      <div>
        <span class="panel-kicker">下一步</span>
        <h3>{{ charterNextStep.title }}</h3>
        <p>{{ charterNextStep.description }}</p>
        <small
          v-if="
            charterNextStep.action === 'approve' &&
            !canReview
          "
        >
          当前账号没有规则审核员权限，审核签署和章程批准需由审核员完成。
        </small>
      </div>
      <a
        v-if="charterNextStep.href"
        class="admin-primary-button rule-set-next-step-action"
        :href="charterNextStep.href"
      >
        {{ charterNextStep.actionLabel }}
      </a>
      <span
        v-else-if="charterNextStep.action === 'done'"
        class="admin-status"
        data-tone="success"
      >
        {{ charterNextStep.actionLabel }}
      </span>
      <button
        v-else
        type="button"
        class="admin-primary-button rule-set-next-step-action"
        :disabled="
          busy ||
          (charterNextStep.action === 'approve' && !canReview)
        "
        @click="runCharterNextStep"
      >
        {{ charterNextStep.actionLabel }}
      </button>
    </section>

    <section
      v-if="
        review &&
        (
          resolutionCases.length ||
          publicationSuspension?.active ||
          canReview
        )
      "
      class="admin-panel advisory-resolution-summary"
    >
      <header class="charter-panel-header">
        <div>
          <span class="panel-kicker">阻断处置</span>
          <h2>
            {{
              publicationSuspension?.active
                ? "章程发布已暂停"
                : "资格提醒处置事项"
            }}
          </h2>
          <p>
            {{
              activeResolutionCases.length
                ? `还有 ${activeResolutionCases.length} 项待处理或待复核。`
                : "没有未完成的资格提醒处置事项。"
            }}
          </p>
        </div>
        <div class="admin-page-actions">
          <button
            v-if="canReview && !publicationSuspension?.active"
            type="button"
            class="secondary compact-button"
            :disabled="busy"
            @click="openPublicationSuspension(true)"
          >
            暂停发布
          </button>
          <button
            v-if="canReview && publicationSuspension?.active"
            type="button"
            :disabled="busy"
            @click="openPublicationSuspension(false)"
          >
            恢复发布
          </button>
        </div>
      </header>
      <p
        v-if="publicationSuspension?.active"
        class="admin-alert warning"
      >
        {{ publicationSuspension.reason }} ·
        {{ publicationSuspension.changed_by }}
      </p>
      <div v-if="resolutionCases.length" class="advisory-resolution-list">
        <article
          v-for="item in resolutionCases"
          :key="item.case_id"
          class="advisory-resolution-card"
          :data-status="item.status.toLowerCase()"
        >
          <div>
            <span class="admin-chip">
              {{ resolutionCaseKindLabel(item.case_kind) }}
            </span>
            <strong>{{ resolutionCaseStatusLabel(item.status) }}</strong>
            <p>{{ item.rationale }}</p>
            <small>
              影响 {{ item.advisory_ids.length }} 条提醒 ·
              {{ item.created_by }}
            </small>
            <small v-if="item.dependency_stale" class="error">
              依赖内容已变化，请重新打开事项后再次处理。
            </small>
          </div>
          <div class="advisory-resolution-actions">
            <button
              v-if="canGovernData && item.status === 'OPEN'"
              type="button"
              class="secondary compact-button"
              :disabled="busy || item.dependency_stale"
              @click="openTransitionResolutionCase(item, 'START')"
            >
              开始处理
            </button>
            <button
              v-if="canGovernData && item.status === 'IN_PROGRESS'"
              type="button"
              class="compact-button"
              :disabled="busy || item.dependency_stale"
              @click="openTransitionResolutionCase(item, 'RESOLVE')"
            >
              提交处理结果
            </button>
            <button
              v-if="canGovernData && item.status === 'IN_PROGRESS'"
              type="button"
              class="secondary compact-button"
              :disabled="busy || item.dependency_stale"
              @click="openTransitionResolutionCase(item, 'UNRESOLVABLE')"
            >
              无法处理
            </button>
            <button
              v-if="canReview && item.status === 'PENDING_REVIEW'"
              type="button"
              class="compact-button"
              :disabled="busy || item.dependency_stale"
              @click="openTransitionResolutionCase(item, 'REVIEW_ACCEPT')"
            >
              复核通过
            </button>
            <button
              v-if="
                canReview &&
                (item.status === 'PENDING_REVIEW' ||
                  item.status === 'UNRESOLVABLE')
              "
              type="button"
              class="secondary compact-button"
              :disabled="busy"
              @click="openTransitionResolutionCase(item, 'REOPEN')"
            >
              重新打开
            </button>
          </div>
        </article>
      </div>
    </section>

    <section v-if="!authRequired" class="admin-panel charter-review-picker">
      <label>
        抽取批次
        <select
          :value="selectedBatch?.batchId ?? ''"
          @change="selectBatchFromEvent"
        >
          <option value="" disabled>选择待审核批次</option>
          <option v-for="batch in batches" :key="batch.batchId" :value="batch.batchId">
            {{ batchPickerLabel(batch) }}
          </option>
        </select>
      </label>
      <p v-if="!batches.length" class="admin-empty-state">
        当前没有抽取中或待审核的抽取批次。请先在材料管理启动规则抽取。
      </p>
      <label v-if="review && review.documents.length > 1">
        审核文档
        <select :value="selectedDocumentID" @change="selectDocument">
          <option
            v-for="document in review.documents"
            :key="document.doc_id"
            :value="document.doc_id"
          >
            {{ document.university_name }} · {{ document.title }}
          </option>
        </select>
      </label>
      <div v-if="review" class="charter-review-status">
        <strong>
          {{
            review.document_review_status === "COMPLETED"
              ? "抽取审核已完成"
              : activeJobs.length
                ? `后台重新抽取中 ${activeJobs.length} 项`
                : blockingJobs.length
                  ? `有 ${blockingJobs.length} 个任务失败，需重试`
                : "抽取审核进行中"
          }}
        </strong>
        <span
          class="admin-chip"
          :data-tone="review.review_validity === 'VALID' ? 'success' : 'warning'"
        >
          {{ reviewValidityLabel(review.review_validity) }}
        </span>
        <small>{{ review.selected_document.university_name }}</small>
        <small v-if="selectedBatch">
          当前批次：{{ formatBatchCreatedAt(selectedBatch.createdAt) }}
        </small>
        <span
          class="admin-chip charter-parse-quality-badge"
          :data-tone="parseQualityTone(review.parse_quality.status)"
        >
          {{ parseQualityStatusLabel(review.parse_quality.status) }}
        </span>
      </div>
    </section>

    <section
      v-if="
        selectedBatch &&
        (showsExtractionProgress(selectedBatch) || prefilterEfficiency)
      "
      class="admin-panel charter-extraction-progress"
      :data-progress-state="extractionProgressState(selectedBatch)"
      aria-live="polite"
    >
      <div class="panel-heading">
        <div>
          <span class="panel-kicker">规则抽取进度</span>
          <h2>
            {{ extractionProgressHeading(selectedBatch) }}
            {{ selectedBatch.schoolNames.join("、") || "招生章程" }}
          </h2>
          <p v-if="selectedBatch.status === 'EXTRACTING'">
            全部原始批次完成后，结果才会一次性进入规则审核；当前不会展示半成品规则。
          </p>
          <p v-else>
            规则抽取已完成；内容级失败已经进入覆盖账本，不会伪装成成功规则。
          </p>
        </div>
        <div class="panel-heading-actions">
          <span
            class="admin-chip"
            :data-tone="extractionProgressTone(selectedBatch)"
          >
            {{ extractionProgressStateLabel(selectedBatch) }}
          </span>
          <span class="admin-chip" data-tone="info">
            已完成 {{ selectedBatch.completedBatchCount }} /
            {{ selectedBatch.totalBatchCount }} 批
          </span>
        </div>
      </div>
      <div
        class="charter-extraction-progress-track"
        role="progressbar"
        :aria-valuenow="extractionProgressPercent(selectedBatch)"
        aria-valuemin="0"
        aria-valuemax="100"
      >
        <span
          :style="{
            width: `${extractionProgressPercent(selectedBatch)}%`,
          }"
        ></span>
      </div>
      <dl class="charter-extraction-progress-meta">
        <div>
          <dt>已处理来源单元</dt>
          <dd>
            {{ selectedBatch.processedUnitCount }} /
            {{ selectedBatch.totalUnitCount }}
          </dd>
        </div>
        <div>
          <dt>已耗时</dt>
          <dd>{{ formatExtractionElapsed(selectedBatch.elapsedSeconds) }}</dd>
        </div>
        <div>
          <dt>恢复次数</dt>
          <dd>{{ selectedBatch.recoveryCount ?? 0 }}</dd>
        </div>
        <div>
          <dt>在途调用</dt>
          <dd>{{ selectedBatch.activeCallCount ?? 0 }}</dd>
        </div>
        <div>
          <dt>当前模型</dt>
          <dd>{{ selectedBatch.modelId || "—" }}</dd>
        </div>
        <div v-if="selectedBatch.lastFailureCode">
          <dt>最近失败</dt>
          <dd>
            {{ extractionFailureLabel(selectedBatch.lastFailureCode) }}
          </dd>
        </div>
      </dl>
      <p
        v-if="
          extractionProgressState(selectedBatch) ===
          'INFRASTRUCTURE_FAILURE'
        "
        class="admin-alert warning"
      >
        基础设施暂时不可用，批次仍保持抽取中；系统可继续重试，不需要新建批次。
      </p>
      <p
        v-else-if="
          extractionProgressState(selectedBatch) === 'RECOVERING'
        "
        class="admin-alert info"
      >
        系统正在通过批次二分或运输重试恢复，已完成检查点会被保留。
      </p>
      <p
        v-else-if="
          extractionProgressState(selectedBatch) === 'CONTENT_FAILURE'
        "
        class="admin-alert warning"
      >
        已有 {{ selectedBatch.contentFailureCount ?? 0 }} 个来源单元形成内容级失败并进入覆盖账本，可逐项重新抽取。
      </p>
      <p v-else class="admin-alert info">
        进度来自服务端批次检查点，刷新页面不会回退已完成的批次。
      </p>
      <div
        v-if="prefilterEfficiency"
        class="charter-prefilter-efficiency"
        data-testid="prefilter-efficiency"
      >
        <header class="charter-prefilter-efficiency-heading">
          <div class="charter-prefilter-efficiency-title">
            <strong>抽取运行统计</strong>
            <small>
              {{ prefilterModeLabel(prefilterEfficiency.prefilter_mode) }}
            </small>
          </div>
          <div class="charter-prefilter-efficiency-actions">
            <span
              class="admin-chip"
              :data-tone="
                prefilterEfficiency.estimate_status === 'AVAILABLE'
                  ? 'success'
                  : 'info'
              "
            >
              {{
                prefilterEstimateStatusLabel(
                  prefilterEfficiency.estimate_status,
                )
              }}
            </span>
            <button
              type="button"
              class="charter-prefilter-efficiency-toggle"
              data-testid="prefilter-efficiency-toggle"
              :aria-expanded="prefilterEfficiencyExpanded"
              aria-controls="prefilter-efficiency-details"
              :aria-label="
                prefilterEfficiencyExpanded
                  ? '收起抽取运行统计'
                  : '展开抽取运行统计'
              "
              @click="
                prefilterEfficiencyExpanded =
                  !prefilterEfficiencyExpanded
              "
            >
              {{ prefilterEfficiencyExpanded ? "收起" : "展开" }}
            </button>
          </div>
        </header>
        <div
          v-if="prefilterEfficiencyExpanded"
          id="prefilter-efficiency-details"
          class="charter-prefilter-efficiency-body"
          data-testid="prefilter-efficiency-details"
        >
          <p class="charter-prefilter-efficiency-note">
            用于排查抽取调用与费用，不影响规则审核判断。
          </p>
          <dl class="charter-prefilter-efficiency-metrics">
            <div>
              <dt>来源单元总数</dt>
              <dd>{{ prefilterEfficiency.source_unit_count }}</dd>
            </div>
            <div>
              <dt>进入预筛阶段</dt>
              <dd>
                {{
                  prefilterMetricCount(
                    prefilterEfficiency.prefilter_stage_context_count,
                    prefilterEfficiency.prefilter_stage_count,
                  )
                }}
              </dd>
            </div>
            <div>
              <dt>必须进主模型</dt>
              <dd>
                {{
                  prefilterMetricCount(
                    prefilterEfficiency.blocking_gate_context_count,
                    prefilterEfficiency.blocking_gate_count,
                  )
                }}
              </dd>
            </div>
            <div>
              <dt>可安全跳过</dt>
              <dd>
                {{
                  prefilterMetricCount(
                    prefilterEfficiency.safe_skip_context_count,
                    prefilterEfficiency.safe_skip_count,
                  )
                }}
              </dd>
            </div>
            <div>
              <dt>主模型处理</dt>
              <dd>
                {{
                  prefilterMetricCount(
                    prefilterEfficiency.main_model_processed_context_count,
                    prefilterEfficiency.main_model_processed_count,
                  )
                }}
              </dd>
            </div>
            <div>
              <dt>预筛调用次数</dt>
              <dd>{{ prefilterEfficiency.prefilter_call_count ?? 0 }}</dd>
            </div>
            <div>
              <dt>主模型调用次数</dt>
              <dd>
                {{ prefilterEfficiency.main_model_call_count ?? 0 }}
              </dd>
            </div>
            <div>
              <dt>主模型调用批次</dt>
              <dd>{{ prefilterEfficiency.main_model_batch_count }}</dd>
            </div>
            <div>
              <dt>不启用预筛时批次</dt>
              <dd>
                {{ prefilterEfficiency.baseline_batch_count ?? "不可用" }}
              </dd>
            </div>
          </dl>
          <dl class="charter-prefilter-efficiency-costs">
            <div>
              <dt>预筛实际费用</dt>
              <dd>
                {{
                  formatMicroCNY(
                    prefilterEfficiency.prefilter_actual_cost_micro_cny,
                  )
                }}
              </dd>
            </div>
            <div>
              <dt>主模型实际费用</dt>
              <dd>
                {{
                  formatMicroCNY(
                    prefilterEfficiency.main_model_actual_cost_micro_cny,
                  )
                }}
              </dd>
            </div>
            <div>
              <dt>不启用预筛时预计费用</dt>
              <dd>
                {{
                  formatMicroCNY(
                    prefilterEfficiency.estimated_no_prefilter_main_cost_micro_cny,
                  )
                }}
              </dd>
            </div>
            <div>
              <dt>预计节省</dt>
              <dd>
                {{
                  formatMicroCNY(
                    prefilterEfficiency.estimated_net_saving_micro_cny,
                  )
                }}
              </dd>
            </div>
          </dl>
          <p
            v-if="prefilterEfficiency.prefilter_mode === 'SHADOW'"
            class="admin-alert info"
          >
            影子模式只记录预筛判断，不实际跳过主模型调用。
          </p>
          <p
            v-if="prefilterEfficiency.estimate_status !== 'AVAILABLE'"
            class="admin-alert info"
          >
            {{
              prefilterEstimateUnavailableLabel(
                prefilterEfficiency.estimate_unavailable_reason,
              )
            }}
          </p>
        </div>
      </div>
    </section>

    <details
      v-if="review && parseQuality"
      id="charter-parse-quality"
      class="admin-panel charter-parse-quality-panel"
      :open="parseQualityNeedsAttentionValue"
    >
      <summary class="charter-panel-header charter-details-summary">
        <div>
          <span class="panel-kicker">解析质量</span>
          <h2>结构解析与诊断</h2>
          <p>
            {{
              parseQualityNeedsAttentionValue
                ? "存在需要核对的解析诊断。"
                : "解析质量正常，需要时再展开查看。"
            }}
          </p>
        </div>
        <span
          class="admin-chip charter-parse-quality-badge"
          :data-tone="parseQualityTone(parseQuality.status)"
        >
          {{ parseQualityStatusLabel(parseQuality.status) }}
        </span>
      </summary>
      <div class="charter-coverage-metrics">
        <span>阻断 <strong>{{ parseQuality.counts.blocker }}</strong></span>
        <span>警告 <strong>{{ parseQuality.counts.warning }}</strong></span>
        <span>提示 <strong>{{ parseQuality.counts.info }}</strong></span>
      </div>
      <p
        v-if="parseQuality.blocking_for_extraction"
        class="admin-alert error"
      >
        解析质量问题阻止启动规则抽取，请先处理阻断诊断或重新解析。
      </p>
      <p
        v-else-if="parseQuality.blocking_for_completion"
        class="admin-alert warning"
      >
        解析质量问题阻止完成审核；服务端不会允许仅靠前端按钮绕过。
      </p>
      <p
        v-if="parseQuality.status === 'LEGACY_UNAVAILABLE'"
        class="admin-alert warning"
      >
        旧版解析产物没有结构质量账本；可以审计查看，但不能把“不知道”当作解析干净。
      </p>
      <div class="charter-unit-filters" aria-label="解析诊断筛选">
        <button
          v-for="severity in parseDiagnosticFilters"
          :key="severity"
          type="button"
          class="secondary compact-button"
          :class="{ active: parseDiagnosticFilter === severity }"
          :data-parse-diagnostic-filter="severity.toLowerCase()"
          @click="parseDiagnosticFilter = severity"
        >
          {{
            severity === "ALL"
              ? "全部诊断"
              : parseDiagnosticSeverityLabel(severity)
          }}
        </button>
      </div>
      <div class="charter-parse-diagnostics">
        <article
          v-for="diagnostic in filteredParseDiagnostics"
          :key="diagnostic.diagnostic_id"
          :data-severity="diagnostic.severity.toLowerCase()"
        >
          <header>
            <strong>{{ parseDiagnosticLabel(diagnostic.code) }}</strong>
            <span class="admin-chip">
              {{ parseDiagnosticSeverityLabel(diagnostic.severity) }}
            </span>
            <span>{{ parseDiagnosticLocation(diagnostic) }}</span>
          </header>
          <blockquote v-if="diagnostic.quote">
            {{ diagnostic.quote }}
          </blockquote>
          <details class="technical-details compact-details">
            <summary>查看技术信息</summary>
            <p>诊断代码：{{ diagnostic.code }}</p>
            <p>解析产物：{{ parseQuality.artifact_id }}</p>
            <p>
              质量策略：{{ parseQuality.quality_policy_version || "未知" }}
            </p>
            <pre>{{ JSON.stringify(diagnostic.details, null, 2) }}</pre>
          </details>
        </article>
        <p
          v-if="!filteredParseDiagnostics.length"
          class="admin-empty-state compact"
        >
          {{
            parseQuality.status === "LEGACY_UNAVAILABLE"
              ? "旧版解析产物没有可展示的结构诊断。"
              : "当前筛选没有解析诊断。"
          }}
        </p>
      </div>
    </details>

    <details
      v-if="review && clauseContexts.length"
      class="admin-panel charter-clause-context-panel"
      data-testid="charter-clause-context-panel"
    >
      <summary class="charter-panel-header charter-details-summary">
        <div>
          <span class="panel-kicker">抽取上下文诊断</span>
          <h2>完整条款上下文</h2>
          <p>
            只读核对模型将合并的条款范围；不改变来源单元覆盖与审核结论。
          </p>
        </div>
        <span class="admin-chip" data-tone="info">
          {{ clauseContexts.length }} 个上下文
        </span>
      </summary>
      <div class="charter-clause-context-meta">
        <span>
          分组版本
          <code>{{ clauseContextGroupingVersion || "未知" }}</code>
        </span>
        <span>上下文用于理解完整条款，覆盖账本仍按来源单元计算。</span>
      </div>
      <div class="charter-clause-context-list">
        <article
          v-for="context in clauseContexts"
          :key="context.context_id"
          class="charter-clause-context-item"
          data-testid="charter-clause-context-item"
        >
          <header>
            <div>
              <strong>{{ context.source_section || "招生章程" }}</strong>
              <small>{{ context.context_id }}</small>
            </div>
            <div class="charter-clause-context-markers">
              <span class="admin-chip">
                {{ clauseContextBasisLabel(context.grouping_basis) }}
              </span>
              <span>{{ context.members.length }} 个来源单元</span>
            </div>
          </header>
          <pre class="charter-clause-context-text">{{ context.text }}</pre>
          <small class="charter-clause-context-range">
            原文位置（Unicode 字符） {{ context.start }}–{{ context.end }}
          </small>
          <details class="technical-details compact-details">
            <summary>
              查看 {{ context.members.length }} 个成员来源单元
            </summary>
            <ol class="charter-clause-context-members">
              <li
                v-for="(member, memberIndex) in context.members"
                :key="member.unit_id"
                data-testid="charter-clause-context-member"
              >
                <span>{{ memberIndex + 1 }}.</span>
                <code>{{ member.unit_id }}</code>
                <span>
                  {{ clauseContextUnitTypeLabel(member.unit_type) }} ·
                  {{ clauseContextUnitRoleLabel(member.unit_role) }}
                </span>
                <span>
                  原文位置（Unicode 字符） {{ member.start }}–{{ member.end }}
                </span>
                <span>
                  上下文内 {{ member.relative_start }}–{{
                    member.relative_end
                  }}
                </span>
              </li>
            </ol>
          </details>
        </article>
      </div>
    </details>

    <details
      v-if="review"
      id="charter-approval"
      class="admin-panel charter-rule-set-panel"
      :open="charterApprovalNeedsAttention"
    >
      <summary class="charter-panel-header charter-details-summary">
        <div>
          <span class="panel-kicker">审核完成后的下一步</span>
          <h2>章程审批与发布</h2>
          <p>
            处理完需要人工判断的问题后，在这里选择适用省份；确认时会同时签署本次抽取审核并批准整份章程。
          </p>
        </div>
        <span
          v-if="latestRuleSet"
          class="admin-chip"
        >
          第 {{ latestRuleSet.revision }} 版，{{ ruleSetStatusLabel(latestRuleSet.status) }}
        </span>
      </summary>
      <div class="charter-province-options">
        <label
          v-for="province in availableProvinces"
          :key="province"
          class="charter-province-option"
        >
          <input
            type="checkbox"
            :checked="selectedProvinces.includes(province)"
            :disabled="ruleSetInProgress"
            @change="toggleProvince(province)"
          />
          <span>{{ province }}</span>
        </label>
        <p v-if="!availableProvinces.length">
          当前学校没有可选择的当年招生计划省份。
        </p>
      </div>
      <div class="charter-rule-set-actions">
        <div class="charter-rule-set-summary">
          <span>
            <small>已选省份</small>
            <strong>{{ selectedProvinces.length }} 个</strong>
          </span>
          <span>
            <small>当前有效规则</small>
            <strong>{{ candidates.length }} 条</strong>
          </span>
          <a
            v-if="globalHealthPrerequisites.length"
            href="#charter-global-health-prerequisites"
            class="charter-rule-set-jump"
          >
            <small>全局健康前置</small>
            <strong>{{ globalHealthPrerequisites.length }} 条</strong>
          </a>
          <a
            v-if="advisories.length"
            href="#charter-advisories"
            class="charter-rule-set-jump"
          >
            <small>资格风险提醒</small>
            <strong>{{ advisories.length }} 条</strong>
          </a>
          <span v-else>
            <small>资格风险提醒</small>
            <strong>0 条</strong>
          </span>
        </div>
        <button
          type="button"
          :disabled="!canApproveCharter"
          @click="approveCharter"
        >
          {{
            latestRuleSet
              ? "重新批准并更新省份范围"
              : "确认审核并批准整份章程"
          }}
        </button>
      </div>
      <div
        v-if="charterApprovalBlockers.length"
        class="admin-alert warning"
      >
        <strong>暂不能批准整份章程</strong>
        <ul>
          <li
            v-for="blocker in charterApprovalBlockers"
            :key="blocker.code"
          >
            <strong>{{ blocker.label }}</strong>
            <span v-if="blocker.count > 1">（{{ blocker.count }} 处）</span>
            <p>{{ blocker.message }}</p>
            <details
              v-if="blocker.sourceUnitIDs.length"
              class="technical-details compact-details"
            >
              <summary>查看涉及条款</summary>
              <p
                v-for="unitID in blocker.sourceUnitIDs"
                :key="`${blocker.code}-${unitID}`"
              >
                {{ sourceUnitSectionName(unitID) }}
              </p>
            </details>
          </li>
        </ul>
      </div>
      <div
        v-if="availableProvinces.length && !selectedProvinces.length"
        class="admin-alert warning"
      >
        <strong>请先选择适用省份</strong>
        <p>
          批准整份章程前，至少勾选一个当前学校当年有招生计划的省份。
        </p>
      </div>
      <p v-if="latestRuleSet?.error_message" class="admin-alert error">
        {{ latestRuleSet.error_message }}
      </p>
      <div
        v-if="latestRuleSet && ruleSetReadiness"
        class="charter-rule-set-release"
      >
        <header class="charter-release-summary">
          <div>
            <small>发布准备情况</small>
            <strong
              class="charter-readiness-badge"
              :data-ready="ruleSetReadiness.publish_ready"
            >
              {{
                ruleSetReadiness.publish_ready
                  ? "可以发布"
                  : "暂不可发布"
              }}
            </strong>
          </div>
          <div>
            <small>规则集状态</small>
            <strong>{{ ruleSetStatusLabel(latestRuleSet.status) }}</strong>
          </div>
          <button
            type="button"
            :disabled="busy || !canPublishRuleSet"
            @click="publishRuleSet"
          >
            {{
              ruleSetReadiness.view_confirmed
                ? "发布规则集"
                : "请先查看并确认"
            }}
          </button>
          <a class="secondary button-link" :href="ruleSetViewURL">
            查看规则集内容
          </a>
        </header>
        <p
          v-if="provinceValidationError"
          class="admin-field-error"
          role="alert"
        >
          {{ provinceValidationError }}
        </p>
        <article
          v-for="province in ruleSetReadiness.provinces"
          :key="province.province"
          class="charter-province-readiness"
        >
          <header>
            <div class="charter-province-title">
              <strong>{{ province.province }}</strong>
              <span class="admin-status" :data-tone="province.activation_status === 'ACTIVE' ? 'success' : 'warning'">
                {{ activationStatusLabel(province.activation_status) }}
              </span>
            </div>
            <div class="charter-province-metrics">
              <span><small>完整匹配</small><strong>{{ province.clean_count }}</strong></span>
              <span><small>本省不招生</small><strong>{{ province.not_applicable_count }}</strong></span>
              <span><small>高风险</small><strong>{{ province.high_risk_count }}</strong></span>
              <span><small>映射异常</small><strong>{{ province.exception_count }}</strong></span>
              <span><small>抽检通过</small><strong>{{ province.sample_passed_count }}</strong></span>
            </div>
          </header>
          <p v-if="province.blocking_reasons.length">
            {{ province.blocking_reasons.map(readinessBlockingLabel).join("、") }}
          </p>
          <div class="charter-province-activation">
            <input
              v-model="provinceReasons[province.province]"
              placeholder="填写启用或暂停说明"
            />
            <button
              v-if="province.activation_status !== 'ACTIVE'"
              type="button"
              :disabled="
                busy ||
                !canPublish ||
                latestRuleSet.status !== 'PUBLISHED' ||
                !province.ready_for_activation
              "
              @click="updateProvinceActivation(province, true)"
            >
              启用省份
            </button>
            <button
              v-else
              type="button"
              class="danger"
              :disabled="busy || !canPublish"
              @click="updateProvinceActivation(province, false)"
            >
              暂停省份
            </button>
          </div>
        </article>
      </div>
    </details>

    <details
      v-if="review && coverage"
      id="charter-coverage"
      class="admin-panel charter-coverage-summary"
      :open="coverageNeedsAttention"
    >
      <summary class="charter-panel-header charter-details-summary">
        <div>
          <span class="panel-kicker">完整性检查</span>
          <h2>条款完整性核对</h2>
          <p>
            {{
              coverageNeedsAttention
                ? "仍有条款未完成处置，请查看异常明细。"
                : "所有条款均已完成处置。"
            }}
          </p>
        </div>
        <span
          class="admin-chip"
          :data-tone="coverageNeedsAttention ? 'warning' : 'success'"
        >
          {{
            coverageNeedsAttention
              ? "有异常待处理"
              : "核对完成"
          }}
        </span>
      </summary>
      <div class="charter-coverage-metrics">
        <span>条款总数 <strong>{{ coverage.total_units }}</strong></span>
        <span>重点条款 <strong>{{ coverage.hard_cue_units }}</strong></span>
        <span>已完成 <strong>{{ coverage.disposed_units }}</strong></span>
        <span>未完成 <strong>{{ coverage.unresolved_units }}</strong></span>
        <span>无规则且未说明 <strong>{{ coverage.unresolved_zero_candidate_units }}</strong></span>
        <span>超出 V1 范围 <strong>{{ coverage.out_of_v1_scope_units ?? 0 }}</strong></span>
        <span>全局健康前置 <strong>{{ coverage.global_health_prerequisite_units ?? 0 }}</strong></span>
        <span>自动抽取失败 <strong>{{ coverage.unsupported_units }}</strong></span>
        <span>人工排除 <strong>{{ coverage.manual_exclusion_units ?? 0 }}</strong></span>
      </div>
      <div class="charter-unit-filters" aria-label="条款筛选">
        <button
          v-for="filter in sourceUnitFilters"
          :key="filter.value"
          type="button"
          class="secondary compact-button"
          :class="{ active: unitFilter === filter.value }"
          :data-unit-filter="filter.value"
          @click="unitFilter = filter.value"
        >
          {{ filter.label }}
        </button>
      </div>
    </details>

    <section v-if="review" class="charter-review-columns">
      <article
        ref="charterPanel"
        class="admin-panel charter-source-panel"
        role="region"
        aria-label="招生章程条款，独立滚动区域"
        tabindex="0"
      >
        <header class="charter-panel-header">
          <div>
            <span class="panel-kicker">完整招生章程</span>
            <h2>{{ review.selected_document.title }}</h2>
            <p>
              本栏可独立滚动；点击条款会同步定位右侧规则，编号徽标也可直接定位。
            </p>
          </div>
        </header>
        <div class="charter-clause-list">
          <article
            v-for="clause in clauses"
            :id="`clause-${clause.clauseId}`"
            :key="clause.clauseId"
            class="charter-clause"
            :class="{
              active: selectedClauseID === clause.clauseId,
              'has-rules': clause.candidateIDs.length,
              'source-unit': Boolean(clause.sourceUnit),
              'parent-child-context': isParentChildContext(clause),
              'advisory-target': selectedAdvisoryClauseIDs.includes(
                clause.clauseId,
              ),
              unresolved: clauseHasUnresolvedSourceUnits(clause),
              'hard-cue': clause.sourceUnit?.hard_cue,
            }"
            @click="focusClause(clause)"
          >
            <header>
              <div
                v-if="
                  clauseHeadingVisible(clause) ||
                  clauseSectionPathVisible(clause)
                "
              >
                <span
                  v-if="clauseHeadingVisible(clause)"
                  class="clause-label"
                >
                  {{ clauseDisplayLabel(clause) }}
                </span>
                <small v-if="clauseSectionPathVisible(clause)">
                  {{ clause.sectionPath }}
                </small>
              </div>
              <div
                v-if="!isParentChildContext(clause)"
                class="clause-markers"
              >
                <button
                  v-for="candidateID in clause.candidateIDs.filter(
                    (candidateID) => candidateByID.has(candidateID),
                  )"
                  :key="candidateID"
                  type="button"
                  class="rule-marker"
                  :class="{
                    rejected:
                      candidateByID.get(candidateID)?.review_status ===
                      'REJECTED',
                  }"
                  @click.stop="focusRuleCard(candidateID)"
                >
                  R{{ candidateNumber(candidateID) }}
                </button>
              </div>
            </header>
            <details
              v-if="isParentChildContext(clause)"
              class="charter-context-members"
              open
              @click.stop
            >
              <summary>
                完整条款成员（{{ contextMemberUnits(clause).length }} 个来源单元）
              </summary>
              <div class="charter-context-member-list">
                <article
                  v-for="unit in contextMemberUnits(clause)"
                  :key="unit.unit_id"
                  class="charter-context-member"
                  :data-unit-id="unit.unit_id"
                >
                  <header>
                    <div>
                      <span class="clause-label">
                        {{ contextMemberTitle(unit) }}
                      </span>
                      <small class="charter-context-member-path">
                        {{ unit.source_section }}
                      </small>
                    </div>
                    <div
                      v-if="
                        contextMemberCandidateIDs(clause, unit).length
                      "
                      class="clause-markers"
                    >
                      <button
                        v-for="candidateID in contextMemberCandidateIDs(
                          clause,
                          unit,
                        )"
                        :key="candidateID"
                        type="button"
                        class="rule-marker"
                        :class="{
                          rejected:
                            candidateByID.get(candidateID)
                              ?.review_status === 'REJECTED',
                        }"
                        @click.stop="focusRuleCard(candidateID)"
                      >
                        R{{ candidateNumber(candidateID) }}
                      </button>
                    </div>
                  </header>
                  <div class="charter-context-member-meta">
                    <span
                      class="admin-status charter-context-member-disposition"
                      :data-tone="
                        contextMemberDispositionTone(unit)
                      "
                    >
                      {{ contextMemberDispositionLabel(unit) }}
                    </span>
                    <button
                      v-if="reextractableSourceUnits([unit]).length"
                      type="button"
                      class="secondary compact-button"
                      :disabled="busy"
                      @click.stop="openRuleReextract(clause, unit)"
                    >
                      {{ ruleReextractionActionLabel(clause, unit) }}
                    </button>
                    <button
                      v-else-if="unit.disposition === 'UNSUPPORTED'"
                      type="button"
                      class="secondary compact-button"
                      :disabled="busy"
                      @click.stop="openExceptionResolution(unit)"
                    >
                      处理本项异常
                    </button>
                  </div>
                  <p
                    v-if="unit.failure_code"
                    class="charter-context-member-failure"
                  >
                    {{ extractionFailureSummary(unit) }}
                  </p>
                  <details class="charter-context-member-evidence">
                    <summary>查看原文证据</summary>
                    <p class="charter-clause-text">
                      <template
                        v-for="(segment, segmentIndex) in contextMemberEvidenceSegments(
                          clause,
                          unit,
                        )"
                        :key="`${unit.unit_id}-evidence-${segmentIndex}`"
                      >
                        <mark v-if="segment.highlighted">
                          {{ segment.text }}
                        </mark>
                        <template v-else>
                          {{ segment.text }}
                        </template>
                      </template>
                    </p>
                  </details>
                  <details
                    v-if="extractionFailureTechnical(unit)"
                    class="technical-details compact-details"
                  >
                    <summary>查看技术原因</summary>
                    <p>{{ extractionFailureTechnical(unit) }}</p>
                  </details>
                </article>
              </div>
            </details>
            <p v-else class="charter-clause-text">
              <template
                v-for="(segment, index) in clauseEvidenceSegments(clause)"
                :key="`${clause.clauseId}-${index}`"
              >
                <mark v-if="segment.highlighted">{{ segment.text }}</mark>
                <template v-else>{{ segment.text }}</template>
              </template>
            </p>
            <div
              v-if="
                !isParentChildContext(clause) &&
                failedSourceUnits(clause).length
              "
              class="charter-source-unit-failure"
            >
              <template
                v-if="(clause.sourceUnits?.length ?? 0) > 1"
              >
                <strong class="charter-source-unit-failure-heading">
                  本条共 {{ clause.sourceUnits?.length }} 项，其中
                  {{ failedSourceUnits(clause).length }} 项抽取失败，请仅处理
                  对应编号子项。
                </strong>
                <div
                  v-for="(unit, unitIndex) in failedSourceUnits(clause)"
                  :key="unit.unit_id"
                  class="charter-source-unit-failure-item"
                >
                  <span class="clause-label">
                    {{ sourceUnitItemLabel(unit, unitIndex) }}
                  </span>
                  <span>
                    {{
                      unit.disposition === "UNSUPPORTED"
                        ? "自动抽取已执行，但该子项无法结构化。"
                        : "该子项尚未完成自动抽取。"
                    }}
                  </span>
                  <p class="charter-source-unit-failure-summary">
                    {{ extractionFailureSummary(unit) }}
                  </p>
                  <details
                    v-if="extractionFailureTechnical(unit)"
                    class="technical-details compact-details"
                  >
                    <summary>查看技术原因</summary>
                    <p>{{ extractionFailureTechnical(unit) }}</p>
                  </details>
                </div>
              </template>
              <template v-else>
                <template
                  v-if="clause.sourceUnit?.disposition === 'UNSUPPORTED'"
                >
                  自动抽取已执行，但这条内容无法结构化，请处理异常或重试任务。
                </template>
                <template v-else>
                  这条内容尚未完成自动抽取，请提交漏抽反馈或重试任务。
                </template>
                <p class="charter-source-unit-failure-summary">
                  {{
                    extractionFailureSummary(clause.sourceUnit ?? {})
                  }}
                </p>
                <details
                  v-if="
                    clause.sourceUnit &&
                    extractionFailureTechnical(clause.sourceUnit)
                  "
                  class="technical-details compact-details"
                >
                  <summary>查看技术原因</summary>
                  <p>
                    {{
                      clause.sourceUnit
                        ? extractionFailureTechnical(clause.sourceUnit)
                        : ""
                    }}
                  </p>
                </details>
              </template>
            </div>
            <div class="charter-clause-actions">
              <button
                v-if="
                  !isParentChildContext(clause) &&
                  exceptionResolutionUnit(clause)
                "
                type="button"
                class="secondary compact-button"
                :disabled="busy"
                @click.stop="openClauseExceptionResolution(clause)"
              >
                {{ exceptionResolutionActionLabel(clause) }}
              </button>
              <template v-if="!isParentChildContext(clause)">
                <button
                  v-for="unit in ruleReextractionUnits(clause)"
                  :key="`rule-reextract-${unit.unit_id}`"
                  type="button"
                  class="secondary compact-button"
                  :disabled="busy"
                  @click.stop="openRuleReextract(clause, unit)"
                >
                  {{ ruleReextractionActionLabel(clause, unit) }}
                </button>
              </template>
              <button
                v-if="
                  !isParentChildContext(clause) &&
                  advisoryReextractionUnits(clause).length
                "
                type="button"
                class="secondary compact-button"
                :disabled="busy"
                @click.stop="openAdvisoryReextract(clause)"
              >
                重新抽取提醒
              </button>
              <span
                v-if="clause.sourceUnit?.disposition === 'OUT_OF_V1_SCOPE'"
                class="admin-status"
                data-tone="info"
                :title="
                  clause.sourceUnit.disposition_rationale || undefined
                "
              >
                超出当前支持范围
              </span>
              <span
                v-if="
                  clause.sourceUnit?.disposition === 'NO_RULE_EXPLAINED'
                "
                class="feedback-status"
                data-tone="SUCCEEDED"
                :title="
                  clause.sourceUnit.disposition_rationale || undefined
                "
              >
                无需规则
              </span>
              <span
                v-if="
                  clause.sourceUnit?.disposition ===
                  'GLOBAL_HEALTH_PREREQUISITE'
                "
                class="admin-status"
                data-tone="info"
                :title="
                  clause.sourceUnit.disposition_rationale || undefined
                "
              >
                全局健康前置
              </span>
              <span
                v-if="clause.sourceUnit?.disposition === 'MANUAL_EXCLUSION'"
                class="feedback-status"
                data-tone="SUCCEEDED"
              >
                已人工排除：
                {{ (clause.sourceUnit.affected_major_names ?? []).join("、") }}
              </span>
              <span
                v-if="
                  clause.sourceUnit?.disposition === 'NOT_RELEVANT' &&
                  clause.sourceUnit?.disposition_source ===
                    'PREFILTER_SAFE_SKIP_V1'
                "
                class="admin-status"
                data-tone="info"
                :title="`预筛版本：${clause.sourceUnit.prefilter_version || '未知'}；质量证明：${clause.sourceUnit.prefilter_attestation_id || '缺失'}`"
              >
                预筛安全跳过
              </span>
              <template
                v-for="thread in feedbackThreadsForClause(clause)"
                :key="thread.latest.feedback_id"
              >
                <span
                  class="feedback-status"
                  :data-tone="thread.latest.reextraction_status"
                  :title="`最近原因：${thread.latest.reason_label}`"
                >
                  最近重抽 ·
                  {{ jobStatusLabel(thread.latest.reextraction_status) }}
                </span>
                <button
                  v-if="canRetryLatestFeedback(thread.latest, clause)"
                  type="button"
                  class="secondary compact-button"
                  :disabled="busy"
                  @click.stop="retryJob(thread.latest.reextraction_job_id)"
                >
                  重试最近任务
                </button>
                <small
                  v-if="reextractionFailureDetail(thread.latest)"
                  class="feedback-job-error"
                >
                  {{ reextractionFailureDetail(thread.latest) }}
                </small>
                <details
                  v-if="thread.all.length > 1"
                  class="technical-details compact-details feedback-history-details"
                >
                  <summary>
                    查看历史记录（{{ thread.all.length }}）
                  </summary>
                  <ul class="feedback-history-list">
                    <li
                      v-for="feedback in thread.all"
                      :key="feedback.feedback_id"
                    >
                      <strong>{{ feedback.reason_label }}</strong>
                      <span>
                        {{ jobStatusLabel(feedback.reextraction_status) }}
                      </span>
                    </li>
                  </ul>
                </details>
              </template>
              <button
                v-if="
                  clause.sourceUnit?.disposition !== 'OUT_OF_V1_SCOPE'
                "
                type="button"
                class="secondary compact-button charter-missing-rule-button"
                :disabled="busy"
                @click.stop="openMissingFeedback(clause)"
              >
                反馈漏抽
              </button>
            </div>
          </article>
        </div>
      </article>

      <article
        ref="rulesPanel"
        class="admin-panel charter-rules-panel"
        role="region"
        aria-label="抽取出的规则，独立滚动区域"
        tabindex="0"
      >
        <header class="charter-panel-header">
          <div>
            <span class="panel-kicker">抽取出的规则</span>
            <h2>{{ candidates.length }} 条待核对规则</h2>
            <p>
              本栏可独立滚动；点击规则只定位左侧条款，不会带走当前规则内容。
            </p>
          </div>
        </header>
        <div
          v-if="reviewBlockerGroups.length"
          class="charter-rule-evidence-missing"
        >
          <strong>还有 {{ reviewBlockerGroups.length }} 类问题需要处理：</strong>
          <ul>
            <li
              v-for="blocker in reviewBlockerGroups"
              :key="blocker.code"
            >
              {{ blocker.label }}
              <span v-if="blocker.count > 1">（{{ blocker.count }} 处）</span>
              <small>{{ blocker.message }}</small>
            </li>
          </ul>
          <div
            v-for="blocker in reviewBlockers.filter(
              (item) => item.code === 'ADVISORY_BINDING_UNRESOLVED',
            )"
            :key="`${blocker.code}-${blocker.source_unit_id}`"
            class="advisory-resolution-inline-action"
          >
            <span>{{ blocker.message }}</span>
            <button
              v-if="advisoryForBlocker(blocker)"
              type="button"
              class="secondary compact-button"
              :disabled="
                busy ||
                Boolean(
                  activeResolutionCaseForAdvisory(
                    advisoryForBlocker(blocker)?.advisory_id ?? '',
                  ),
                )
              "
              @click="
                openCreateResolutionCase(
                  advisoryForBlocker(blocker)!,
                  'PLAN_BINDING_RESOLUTION',
                )
              "
            >
              {{
                activeResolutionCaseForAdvisory(
                  advisoryForBlocker(blocker)?.advisory_id ?? '',
                )
                  ? resolutionCaseStatusLabel(
                      activeResolutionCaseForAdvisory(
                        advisoryForBlocker(blocker)?.advisory_id ?? '',
                      )!.status,
                    )
                  : "提交计划范围核对"
              }}
            </button>
          </div>
        </div>
        <div class="charter-rule-list">
          <article
            v-for="candidate in candidates"
            :id="`rule-${candidate.candidate_id}`"
            :key="candidate.candidate_id"
            class="charter-rule-card"
            :class="{
              active: selectedCandidateID === candidate.candidate_id,
              rejected: candidate.review_status === 'REJECTED',
            }"
            @click="focusCandidate(candidate)"
          >
            <header>
              <span class="rule-marker">R{{ candidateNumber(candidate.candidate_id) }}</span>
              <span
                v-if="candidate.review_status === 'REJECTED'"
                class="admin-chip"
                data-tone="error"
              >
                {{ candidateStatusLabel(candidate.review_status) }}
              </span>
            </header>
            <ClauseEvidenceDisclosure
              v-for="excerpt in candidateEvidenceExcerpts(candidate)"
              :key="excerpt.key"
              class="charter-rule-evidence-disclosure"
              :segments="excerpt.segments"
              :source-label="excerpt.sourceLabel"
              title="规则条件原文"
            />
            <p
              v-if="!candidateEvidenceExcerpts(candidate).length"
              class="charter-rule-evidence-missing"
            >
              未能自动定位到可靠原文证据，请根据条款位置人工核对。
            </p>
            <section
              class="charter-rule-statement"
              aria-label="规则内容"
              @click.stop
            >
              <div class="charter-rule-field" data-kind="scope">
                <span>适用范围</span>
                <div
                  v-if="candidateHasInheritedScope(candidate)"
                  class="charter-rule-scope-groups"
                >
                  <div
                    v-if="candidateStructuredScope(candidate).direct.length"
                    class="charter-rule-scope-group"
                  >
                    <span>直接列出</span>
                    <p>
                      {{
                        candidateStructuredScope(candidate).direct.join(
                          "、",
                        )
                      }}
                    </p>
                  </div>
                  <div
                    v-for="group in candidateStructuredScope(candidate)
                      .inherited"
                    :key="group.key"
                    class="charter-rule-scope-group inherited"
                  >
                    <button
                      v-if="group.reference"
                      type="button"
                      class="charter-rule-scope-reference"
                      @click.stop="focusInheritedRule(group)"
                    >
                      {{ inheritedRuleReferenceLabel(group) }}
                    </button>
                    <span v-else>
                      {{ inheritedRuleReferenceLabel(group) }}
                    </span>
                    <p>{{ group.majorNames.join("、") }}</p>
                  </div>
                  <div
                    v-if="candidateStructuredScope(candidate).excluded.length"
                    class="charter-rule-scope-group"
                  >
                    <span>排除专业</span>
                    <p>
                      {{
                        candidateStructuredScope(candidate).excluded.join(
                          "、",
                        )
                      }}
                    </p>
                  </div>
                  <small
                    v-if="
                      candidateStructuredScope(candidate).inheritsFrom
                        .length
                    "
                    class="charter-rule-scope-source"
                  >
                    原文引用：{{
                      candidateStructuredScope(
                        candidate,
                      ).inheritsFrom.join("；")
                    }}
                  </small>
                </div>
                <div
                  v-else-if="
                    candidateStructuredScope(candidate).excluded.length
                  "
                  class="charter-rule-scope-groups"
                >
                  <p>
                    {{ candidateRulePresentation(candidate).scope }}
                  </p>
                  <div class="charter-rule-scope-group">
                    <span>排除专业</span>
                    <p>
                      {{
                        candidateStructuredScope(candidate).excluded.join(
                          "、",
                        )
                      }}
                    </p>
                  </div>
                </div>
                <p v-else>
                  {{ candidateRulePresentation(candidate).scope }}
                </p>
                <div
                  v-if="candidateV1ScopeExclusions(candidate).length"
                  class="charter-rule-v1-exclusions"
                >
                  <div
                    v-for="(exclusion, exclusionIndex) in candidateV1ScopeExclusions(
                      candidate,
                    )"
                    :key="`${candidate.candidate_id}-v1-${exclusionIndex}`"
                    class="charter-rule-scope-group v1-unsupported"
                  >
                    <span>V1 暂不支持</span>
                    <p>{{ exclusion.major_names.join("、") }}</p>
                    <small>
                      {{
                        v1ScopeExclusionReasonLabel(
                          exclusion.reason_code,
                        )
                      }}
                    </small>
                  </div>
                </div>
                <small
                  v-if="
                    candidateMajorScopeStatus(candidate) ===
                    'NEEDS_REVIEW'
                  "
                >
                  {{ majorScopeHybridStatusLabel("NEEDS_REVIEW") }}
                </small>
              </div>
              <div class="charter-rule-field" data-kind="logic">
                <span>判断逻辑</span>
                <p>{{ candidateRulePresentation(candidate).logic }}</p>
              </div>
            </section>
            <div
              v-if="
                candidate.scope_compilation?.scope_basis ===
                  'ALL_MAJORS_EXPLICIT' &&
                candidate.scope_compilation.compiled_scope_status ===
                  'NEEDS_REVIEW' &&
                !candidate.scope_confirmation
              "
              class="charter-rule-evidence-missing"
            >
              模型未提供明确“全部专业”证据，必须由审核员具名确认。
              <button
                type="button"
                class="secondary compact-button"
                :disabled="busy"
                @click.stop="confirmAllMajors(candidate)"
              >
                确认全部专业
              </button>
            </div>
            <p
              v-else-if="candidate.scope_confirmation"
              class="charter-rule-template-applicability"
            >
              全部专业范围已由
              {{ candidate.scope_confirmation.confirmed_by }}
              确认：{{ candidate.scope_confirmation.rationale }}
            </p>
            <div class="charter-rule-actions">
              <button
                type="button"
                class="secondary compact-button charter-rule-reject-button"
                :disabled="candidate.review_status === 'REJECTED'"
                @click.stop="openWrongFeedback(candidate)"
              >
                这条不应当抽取
              </button>
              <template
                v-for="thread in feedbackThreadsForCandidate(
                  candidate.candidate_id,
                )"
                :key="thread.latest.feedback_id"
              >
                <span
                  class="feedback-status"
                  :data-tone="thread.latest.reextraction_status"
                  :title="`最近原因：${thread.latest.reason_label}`"
                >
                  最近重抽 ·
                  {{ jobStatusLabel(thread.latest.reextraction_status) }}
                </span>
                <button
                  v-if="canRetryLatestFeedback(thread.latest)"
                  type="button"
                  class="secondary compact-button"
                  :disabled="busy"
                  @click.stop="retryJob(thread.latest.reextraction_job_id)"
                >
                  重试最近任务
                </button>
                <small
                  v-if="reextractionFailureDetail(thread.latest)"
                  class="feedback-job-error"
                >
                  {{ reextractionFailureDetail(thread.latest) }}
                </small>
                <details
                  v-if="thread.all.length > 1"
                  class="technical-details compact-details feedback-history-details"
                >
                  <summary>
                    查看历史记录（{{ thread.all.length }}）
                  </summary>
                  <ul class="feedback-history-list">
                    <li
                      v-for="feedback in thread.all"
                      :key="feedback.feedback_id"
                    >
                      <strong>{{ feedback.reason_label }}</strong>
                      <span>
                        {{ jobStatusLabel(feedback.reextraction_status) }}
                      </span>
                    </li>
                  </ul>
                </details>
              </template>
            </div>
          </article>
          <div v-if="!candidates.length" class="admin-empty-state compact">
            <strong>无候选不等于无规则</strong>
            <p>
              请先核对解析质量和章程条款；确认遗漏后可在左侧提交漏抽反馈。
            </p>
          </div>
        </div>
        <section
          v-if="globalHealthPrerequisites.length"
          id="charter-global-health-prerequisites"
          class="charter-advisory-panel charter-health-prerequisite-panel"
        >
          <header class="charter-advisory-header">
            <div>
              <span class="panel-kicker">全局健康前置条款</span>
              <h3>
                {{ globalHealthPrerequisites.length }} 条全局健康前置条款
              </h3>
              <p>
                用于用户级健康前置核验；学校自定义范围单独复核，
                不加入全国统一基线，也不生成普通规则。
              </p>
            </div>
            <span
              class="admin-status"
              :data-tone="
                pendingGlobalHealthCount ? 'warning' : 'success'
              "
            >
              {{
                pendingGlobalHealthCount
                  ? `${pendingGlobalHealthCount} 条待复核`
                  : "全部已处理"
              }}
            </span>
          </header>
          <div class="charter-advisory-list">
            <details
              v-for="prerequisite in globalHealthPrerequisites"
              :key="prerequisite.prerequisite_id"
              class="charter-advisory-card charter-health-prerequisite-card"
              :data-status="prerequisite.review_status.toLowerCase()"
              :open="
                prerequisite.review_status === 'PENDING_REVIEW' ||
                prerequisite.dependency_status === 'STALE'
              "
            >
              <summary>
                <span class="rule-marker">健康</span>
                <span class="charter-advisory-title">
                  <strong>
                    {{ globalHealthPrerequisiteTitle(prerequisite) }}
                  </strong>
                  <small>
                    {{
                      prerequisite.policy_title ||
                      "尚未匹配到共享政策条款"
                    }}
                    <template v-if="prerequisite.document_number">
                      · {{ prerequisite.document_number }}
                    </template>
                  </small>
                </span>
                <span
                  class="admin-status"
                  :data-tone="
                    prerequisite.review_status === 'VERIFIED' ||
                    prerequisite.review_status ===
                      'APPROVED_SCHOOL_SPECIFIC'
                      ? 'success'
                      : prerequisite.review_status === 'REJECTED'
                        ? 'danger'
                        : 'warning'
                  "
                >
                  {{
                    globalHealthPrerequisiteStatusLabel(prerequisite)
                  }}
                </span>
              </summary>
              <div class="charter-advisory-body">
                <div class="charter-advisory-locate-row">
                  <button
                    type="button"
                    class="advisory-locate-button"
                    @click.stop="
                      focusGlobalHealthPrerequisite(prerequisite)
                    "
                  >
                    定位原文
                  </button>
                </div>
                <div class="charter-rule-field" data-kind="scope">
                  <span>来源单元合并关系</span>
                  <p>
                    合并
                    {{ globalHealthSourceCount(prerequisite) }}
                    个来源单元 ·
                    {{ globalHealthScopeLabel(prerequisite) }}
                  </p>
                  <details
                    v-if="
                      globalHealthSourceCount(prerequisite) > 1
                    "
                    class="technical-details"
                  >
                    <summary>
                      查看全部
                      {{
                        globalHealthSourceCount(prerequisite)
                      }}
                      个来源单元
                    </summary>
                    <ol class="global-health-source-list">
                      <li
                        v-for="evidence in prerequisite.evidence"
                        :key="evidence.evidence_id"
                      >
                        <code>{{ evidence.source_unit_id }}</code>
                        <p>{{ evidence.quote }}</p>
                      </li>
                    </ol>
                  </details>
                </div>
                <div
                  v-if="prerequisite.dependency_status === 'STALE'"
                  class="admin-alert warning charter-advisory-policy-error"
                >
                  共享政策修订版已变化，这条健康前置条款的依赖已经失效，
                  新发布前必须重新核验。
                </div>
                <div class="charter-rule-field" data-kind="source">
                  <span>学校原文证据</span>
                  <p>
                    {{
                      prerequisite.evidence?.[0]?.quote ||
                      prerequisite.source_text
                    }}
                  </p>
                </div>
                <section
                  v-if="prerequisite.policy_clause_id"
                  class="charter-advisory-policy-basis"
                  aria-label="共享政策依据"
                >
                  <span class="charter-advisory-policy-label">共享政策依据</span>
                  <article>
                    <header>
                      <strong>{{ prerequisite.policy_title }}</strong>
                      <span class="admin-chip">
                        {{ prerequisite.document_number }} ·
                        {{
                          prerequisite.clause_heading ||
                          policyClausePathLabel(
                            prerequisite.clause_path,
                          )
                        }}
                      </span>
                    </header>
                    <p>
                      {{ prerequisite.issuers.join("、") }} ·
                      {{
                        prerequisite.revision_label ||
                        "未标注修订版"
                      }}
                    </p>
                    <details class="technical-details" open>
                      <summary>查看政策条款</summary>
                      <p
                        v-if="prerequisite.clause_heading"
                        class="charter-advisory-policy-heading"
                      >
                        {{ prerequisite.clause_heading }}
                      </p>
                      <p class="charter-advisory-policy-text">
                        {{ prerequisite.clause_text }}
                      </p>
                      <div class="charter-advisory-policy-links">
                        <a
                          v-if="prerequisite.user_facing_url"
                          :href="prerequisite.user_facing_url"
                          target="_blank"
                          rel="noopener noreferrer"
                        >
                          查看官方全文
                        </a>
                        <a
                          v-if="prerequisite.official_url"
                          :href="prerequisite.official_url"
                          target="_blank"
                          rel="noopener noreferrer"
                        >
                          教育部政府门户网站
                        </a>
                      </div>
                    </details>
                    <p class="charter-advisory-note">
                      原修订版哈希：{{ prerequisite.revision_sha256 }}
                      <br />
                      条款哈希：{{ prerequisite.clause_sha256 }}
                    </p>
                  </article>
                </section>
                <div
                  v-else
                  class="admin-alert warning charter-advisory-policy-error"
                >
                  {{
                    prerequisite.match_error_message ||
                    "该严重疾病硬性条款尚未唯一匹配已审核共享政策，暂不能视为已验证。"
                  }}
                </div>
                <div
                  v-if="prerequisite.review_rationale"
                  class="charter-rule-field"
                  data-kind="review"
                >
                  <span>审核结论</span>
                  <p>{{ prerequisite.review_rationale }}</p>
                  <small>
                    {{ prerequisite.reviewed_by || "审核员" }}
                    <template v-if="prerequisite.reviewed_at">
                      · {{ prerequisite.reviewed_at }}
                    </template>
                  </small>
                </div>
                <div
                  v-if="
                    canReview &&
                    prerequisite.review_status === 'PENDING_REVIEW'
                  "
                  class="charter-rule-actions advisory-review-actions"
                >
                  <span class="advisory-action-label">处理方式</span>
                  <button
                    type="button"
                    class="advisory-action-button advisory-confirm-button"
                    :disabled="
                      busy ||
                      !prerequisite.policy_clause_id ||
                      prerequisite.dependency_status === 'STALE'
                    "
                    @click="
                      openGlobalHealthReview(
                        prerequisite,
                        'VERIFIED_NATIONAL_BASELINE',
                      )
                    "
                  >
                    按全国基线核验
                  </button>
                  <button
                    type="button"
                    class="advisory-action-button advisory-ignore-button"
                    :disabled="busy"
                    @click="
                      openGlobalHealthReview(
                        prerequisite,
                        'APPROVED_SCHOOL_SPECIFIC',
                      )
                    "
                  >
                    按学校范围通过
                  </button>
                  <button
                    type="button"
                    class="advisory-action-button advisory-reject-button"
                    :disabled="busy"
                    @click="
                      openGlobalHealthReview(prerequisite, 'REJECTED')
                    "
                  >
                    标记错误
                  </button>
                </div>
              </div>
            </details>
          </div>
        </section>
        <section
          v-if="advisories.length"
          id="charter-advisories"
          class="charter-advisory-panel"
        >
          <header class="charter-advisory-header">
            <div>
              <span class="panel-kicker">资格风险提醒</span>
              <h3>{{ advisories.length }} 条资格风险提醒</h3>
              <p>不参与资格判定，不会过滤专业或改变推荐顺序。</p>
            </div>
            <span
              class="admin-status"
              :data-tone="
                pendingAdvisoryCount ? 'warning' : 'success'
              "
            >
              {{
                pendingAdvisoryCount
                  ? `${pendingAdvisoryCount} 条待审核`
                  : "全部已处理"
              }}
            </span>
          </header>
          <div class="charter-advisory-list">
            <details
              v-for="advisory in advisories"
              :key="advisory.advisory_id"
              class="charter-advisory-card"
              :data-status="advisory.review_status.toLowerCase()"
              :open="advisory.review_status === 'PENDING'"
            >
              <summary>
                <span class="rule-marker">提醒</span>
                <span class="charter-advisory-title">
                  <strong>{{ advisoryTitle(advisory) }}</strong>
                  <small>
                    {{
                      advisoryScopeLabel(
                        advisory.scope_basis,
                        advisory.major_names,
                      )
                    }}
                  </small>
                </span>
                <span
                  class="admin-status"
                  :data-tone="
                    advisory.review_status === 'APPROVED'
                      ? 'success'
                      : advisory.review_status === 'REJECTED'
                        ? 'danger'
                        : advisory.review_status === 'IGNORED'
                          ? 'warning'
                        : 'warning'
                  "
                >
                  {{
                    advisory.review_status === "APPROVED"
                      ? "已确认"
                      : advisory.review_status === "REJECTED"
                        ? "已拒绝"
                        : advisory.review_status === "IGNORED"
                          ? "已忽略"
                        : "待审核"
                  }}
                </span>
              </summary>
              <div class="charter-advisory-body">
                <div class="charter-advisory-locate-row">
                  <button
                    type="button"
                    class="advisory-locate-button"
                    @click.stop="focusAdvisory(advisory)"
                  >
                    定位原文
                  </button>
                </div>
                <div class="charter-rule-field" data-kind="scope">
                  <span>提醒条件</span>
                  <p>{{ advisory.condition_text }}</p>
                </div>
                <p class="charter-advisory-scope">
                  {{
                    advisoryScopeLabel(
                      advisory.scope_basis,
                      advisory.major_names,
                    )
                  }}
                </p>
                <section
                  v-if="advisory.policy_references?.length"
                  class="charter-advisory-policy-basis"
                  aria-label="政策依据"
                >
                  <span class="charter-advisory-policy-label">政策依据</span>
                  <article
                    v-for="reference in advisory.policy_references"
                    :key="reference.policy_reference_id"
                  >
                    <header>
                      <strong>{{ reference.policy_title }}</strong>
                      <span class="admin-chip">
                        {{ reference.document_number }} ·
                        {{
                          reference.clause_heading ||
                          policyClausePathLabel(reference.clause_path)
                        }}
                      </span>
                    </header>
                    <p>
                      {{ reference.issuers.join("、") }} ·
                      {{ reference.revision_label || "未标注修订版" }}
                    </p>
                    <details class="technical-details">
                      <summary>查看政策条款</summary>
                      <p
                        v-if="reference.clause_heading"
                        class="charter-advisory-policy-heading"
                      >
                        {{ reference.clause_heading }}
                      </p>
                      <p class="charter-advisory-policy-text">
                        {{ reference.clause_text }}
                      </p>
                      <div class="charter-advisory-policy-links">
                        <a
                          v-if="reference.user_facing_url"
                          :href="reference.user_facing_url"
                          target="_blank"
                          rel="noopener noreferrer"
                        >
                          查看官方全文
                        </a>
                        <a
                          v-if="reference.official_url"
                          :href="reference.official_url"
                          target="_blank"
                          rel="noopener noreferrer"
                        >
                          教育部来源
                        </a>
                      </div>
                    </details>
                  </article>
                </section>
                <p
                  v-if="advisory.policy_reference_error"
                  class="admin-alert warning charter-advisory-policy-error"
                >
                  {{ advisory.policy_reference_error }}
                  请联系数据治理补充政策资料后再确认这条提醒。
                </p>
                <details class="technical-details">
                  <summary>查看原文证据</summary>
                  <p
                    v-for="evidence in advisory.evidence"
                    :key="evidence.evidence_id"
                  >
                    {{ evidence.quote }}
                  </p>
                </details>
                <p
                  v-if="
                    ['REJECTED', 'IGNORED'].includes(
                      advisory.review_status,
                    ) &&
                    advisory.review_note
                  "
                  class="charter-advisory-note"
                >
                  审核说明：{{ advisory.review_note }}
                </p>
                <div class="charter-rule-actions advisory-review-actions">
                  <span class="advisory-action-label">处理方式</span>
                  <span
                    v-if="
                      activeResolutionCaseForAdvisory(advisory.advisory_id)
                    "
                    class="admin-status"
                    data-tone="warning"
                  >
                    {{
                      resolutionCaseStatusLabel(
                        activeResolutionCaseForAdvisory(
                          advisory.advisory_id,
                        )!.status,
                      )
                    }}
                  </span>
                  <button
                    type="button"
                    class="advisory-action-button advisory-confirm-button"
                    :disabled="
                      busy ||
                      advisory.review_status !== 'PENDING' ||
                      Boolean(
                        activeResolutionCaseForAdvisory(advisory.advisory_id),
                      )
                    "
                    @click="
                      advisory.policy_reference_error
                        ? openCreateResolutionCase(
                            advisory,
                            'POLICY_GOVERNANCE',
                          )
                        : openAdvisoryReview(advisory, 'APPROVED')
                    "
                  >
                  {{
                    advisory.policy_reference_error_code ===
                    "POLICY_REVISION_STALE"
                      ? "政策依据需重新审核"
                      : advisory.policy_reference_error
                      ? "提交数据治理"
                      : "确认提醒"
                  }}
                  </button>
                  <button
                    type="button"
                    class="advisory-action-button advisory-ignore-button"
                    :disabled="
                      busy ||
                      !(
                        advisory.review_status === 'PENDING' ||
                        canReclassifyApprovedAdvisoryAsIgnored(advisory)
                      ) ||
                      (advisory.review_status === 'PENDING' &&
                        Boolean(
                          activeResolutionCaseForAdvisory(
                            advisory.advisory_id,
                          ),
                        ))
                    "
                    @click="openAdvisoryReview(advisory, 'IGNORED')"
                  >
                    {{
                      advisory.review_status === "APPROVED"
                        ? "改为忽略提醒"
                        : "忽略提醒"
                    }}
                  </button>
                  <button
                    type="button"
                    class="advisory-action-button advisory-reject-button"
                    :disabled="
                      busy ||
                      advisory.review_status !== 'PENDING' ||
                      Boolean(advisory.policy_reference_error) ||
                      Boolean(
                        activeResolutionCaseForAdvisory(advisory.advisory_id),
                      )
                    "
                    @click="openAdvisoryReview(advisory, 'REJECTED')"
                  >
                    标记错误
                  </button>
                </div>
              </div>
            </details>
          </div>
        </section>
      </article>
    </section>

    <div
      v-if="resolutionDialog"
      class="coverage-modal-backdrop"
      @click.self="closeResolutionDialog"
    >
      <section
        class="coverage-modal advisory-resolution-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="advisory-resolution-dialog-title"
      >
        <header class="advisory-review-dialog-header">
          <div>
            <span class="panel-kicker">资格提醒处置事项</span>
            <h2 id="advisory-resolution-dialog-title">
              {{ resolutionDialog.title }}
            </h2>
            <p>{{ resolutionDialog.description }}</p>
          </div>
          <button
            type="button"
            class="advisory-review-close"
            aria-label="关闭处置事项弹窗"
            :disabled="resolutionDialog.submitting"
            @click="closeResolutionDialog"
          >
            ×
          </button>
        </header>
        <label class="feedback-note-field advisory-review-note">
          <span class="feedback-note-heading">
            <strong>处理说明</strong>
            <small>
              {{
                resolutionDialog.mode === "TRANSITION" &&
                resolutionDialog.action === "START"
                  ? "可选"
                  : "必填，会绑定当前审核人和依赖快照"
              }}
            </small>
          </span>
          <textarea
            v-model="resolutionDialog.note"
            rows="4"
            maxlength="1000"
            placeholder="请写明判断依据、需要补充的资料或无法处理的原因。"
          />
        </label>
        <p
          v-if="resolutionDialog.error"
          class="admin-alert error"
        >
          {{ resolutionDialog.error }}
        </p>
        <footer>
          <button
            type="button"
            class="secondary"
            :disabled="resolutionDialog.submitting"
            @click="closeResolutionDialog"
          >
            取消
          </button>
          <button
            type="button"
            :disabled="resolutionDialog.submitting"
            @click="submitResolutionDialog"
          >
            {{
              resolutionDialog.submitting
                ? "正在提交…"
                : "确认提交"
            }}
          </button>
        </footer>
      </section>
    </div>

    <div
      v-if="globalHealthUnderReview"
      class="coverage-modal-backdrop"
      @click.self="closeGlobalHealthReview"
    >
      <section
        class="coverage-modal advisory-review-dialog global-health-review-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="global-health-review-title"
      >
        <header class="advisory-review-dialog-header">
          <div>
            <span class="panel-kicker">全局健康前置条款复核</span>
            <h2 id="global-health-review-title">
              {{
                globalHealthDecision ===
                "VERIFIED_NATIONAL_BASELINE"
                  ? "确认按全国统一基线核验？"
                  : globalHealthDecision ===
                      "APPROVED_SCHOOL_SPECIFIC"
                    ? "作为学校级健康前置条款通过？"
                    : "标记这条全局健康前置为错误？"
              }}
            </h2>
          </div>
          <button
            type="button"
            class="advisory-review-close"
            aria-label="关闭全局健康前置复核弹窗"
            :disabled="globalHealthSubmitting"
            @click="closeGlobalHealthReview"
          >
            ×
          </button>
        </header>
        <div class="advisory-review-summary">
          <span>本次复核</span>
          <p>{{ globalHealthUnderReview.source_text }}</p>
          <small>
            {{ globalHealthScopeLabel(globalHealthUnderReview) }}
            · 合并
            {{
              globalHealthSourceCount(globalHealthUnderReview)
            }}
            个来源单元
          </small>
        </div>
        <div
          v-if="
            globalHealthDecision ===
              'APPROVED_SCHOOL_SPECIFIC' &&
            globalHealthUnderReview.dependency_status === 'STALE'
          "
          class="admin-alert warning"
        >
          共享政策修订版已变化。可以记录学校级结论，但依赖失效仍会阻止发布，
          需要重新抽取或核验到当前政策修订版。
        </div>
        <label class="feedback-note-field advisory-review-note">
          <span class="feedback-note-heading">
            <strong>审核说明</strong>
            <small>必填，说明歧义、改写或学校自定义疾病的判断依据</small>
          </span>
          <textarea
            v-model="globalHealthReviewNote"
            rows="5"
            maxlength="500"
            placeholder="例如：学校增加了国家基线之外的自定义疾病，仅作为本校健康前置条款保留，不加入全国统一询问范围。"
          />
          <span class="feedback-note-meta">
            <span>说明会随审核人、时间、原文和政策哈希保存</span>
            <span>{{ globalHealthReviewNote.length }} / 500</span>
          </span>
        </label>
        <p v-if="globalHealthError" class="admin-alert error">
          {{ globalHealthError }}
        </p>
        <div class="advisory-review-dialog-actions">
          <button
            type="button"
            class="secondary"
            :disabled="globalHealthSubmitting"
            @click="closeGlobalHealthReview"
          >
            取消
          </button>
          <button
            type="button"
            class="charter-complete-review-button advisory-review-submit"
            :class="{
              'is-reject':
                globalHealthDecision === 'REJECTED',
              'is-ignore':
                globalHealthDecision ===
                'APPROVED_SCHOOL_SPECIFIC',
            }"
            :disabled="globalHealthSubmitting"
            @click="submitGlobalHealthReview"
          >
            {{
              globalHealthSubmitting
                ? "正在提交…"
                : globalHealthDecision ===
                    "VERIFIED_NATIONAL_BASELINE"
                  ? "确认全国基线"
                  : globalHealthDecision ===
                      "APPROVED_SCHOOL_SPECIFIC"
                    ? "确认学校级结论"
                    : "确认标记错误"
            }}
          </button>
        </div>
      </section>
    </div>

    <div
      v-if="advisoryUnderReview"
      class="coverage-modal-backdrop"
      @click.self="closeAdvisoryReview"
    >
      <section
        class="coverage-modal advisory-review-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="eligibility-advisory-review-title"
      >
        <header class="advisory-review-dialog-header">
          <div>
            <span class="panel-kicker">资格风险提醒审核</span>
            <h2 id="eligibility-advisory-review-title">
              {{
                advisoryDecision === "APPROVED"
                  ? "确认这条提醒？"
                  : advisoryDecision === "IGNORED"
                    ? advisoryUnderReview.review_status === "APPROVED"
                      ? "改为忽略这条提醒？"
                      : "忽略这条提醒？"
                    : "标记这条提醒为错误？"
              }}
            </h2>
          </div>
          <button
            type="button"
            class="advisory-review-close"
            aria-label="关闭审核弹窗"
            :disabled="advisorySubmitting"
            @click="closeAdvisoryReview"
          >
            ×
          </button>
        </header>
        <div class="advisory-review-summary">
          <span>本次审核</span>
          <p>{{ advisoryUnderReview.condition_text }}</p>
          <small>
            {{
              advisoryScopeLabel(
                advisoryUnderReview.scope_basis,
                advisoryUnderReview.major_names,
              )
            }}
          </small>
        </div>
        <div
          v-if="advisoryDecision === 'APPROVED'"
          class="advisory-review-confirm-copy"
        >
          <span class="advisory-review-confirm-icon" aria-hidden="true">
            i
          </span>
          <div>
            <strong>将自动记录本次审核依据</strong>
            <p>
              系统会保存审核人、确认时间和当前证据快照，无需填写审核说明。
            </p>
          </div>
        </div>
        <label
          v-else
          class="feedback-note-field advisory-review-note"
        >
          <span class="feedback-note-heading">
            <strong>审核说明</strong>
            <small>
              {{
                advisoryDecision === "IGNORED"
                  ? advisoryUnderReview.review_status === "APPROVED"
                    ? "必填，请说明为什么无法绑定计划并改为忽略；关联的计划范围核对会同步关闭"
                    : "必填，请说明为什么本次选择不发布这条提醒"
                  : "必填，请说明为什么这条提醒不应保留"
              }}
            </small>
          </span>
          <textarea
            v-model="advisoryReviewNote"
            rows="5"
            maxlength="500"
            aria-describedby="advisory-review-note-help"
            :placeholder="
              advisoryDecision === 'IGNORED'
                ? advisoryUnderReview.review_status === 'APPROVED'
                  ? '请说明为什么无法绑定计划并改为忽略；相关计划和案件变化会保留审计记录。'
                  : '请说明忽略原因；之后仍可在审核记录中追溯。'
                : '请说明提醒条件、专业范围或政策依据哪里不准确。'
            "
          />
          <span class="feedback-note-meta">
            <span id="advisory-review-note-help">
              说明会随审核人、时间和当前证据快照保存
            </span>
            <span>{{ advisoryReviewNote.length }} / 500</span>
          </span>
        </label>
        <p v-if="advisoryError" class="admin-alert error">
          {{ advisoryError }}
        </p>
        <div class="advisory-review-dialog-actions">
          <button
            type="button"
            class="secondary"
            :disabled="advisorySubmitting"
            @click="closeAdvisoryReview"
          >
            取消
          </button>
          <button
            type="button"
            class="charter-complete-review-button advisory-review-submit"
            :class="{
              'is-reject': advisoryDecision === 'REJECTED',
              'is-ignore': advisoryDecision === 'IGNORED',
            }"
            :disabled="
              advisorySubmitting ||
              Boolean(
                advisoryDecision === 'APPROVED' &&
                advisoryUnderReview.policy_reference_error,
              )
            "
            @click="submitAdvisoryReview"
          >
            {{
              advisorySubmitting
                ? "正在提交…"
                : advisoryDecision === "APPROVED"
                  ? "确认提醒"
                  : advisoryDecision === "IGNORED"
                    ? advisoryUnderReview.review_status === "APPROVED"
                      ? "确认改为忽略"
                      : "确认忽略提醒"
                    : "确认标记错误"
            }}
          </button>
        </div>
      </section>
    </div>

    <div
      v-if="advisoryResult"
      class="coverage-modal-backdrop"
      @click.self="closeAdvisoryResult"
    >
      <section
        class="coverage-modal advisory-result-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="advisory-result-title"
      >
        <div
          class="charter-feedback-result"
          data-status="success"
          aria-live="polite"
        >
          <span class="feedback-result-icon" aria-hidden="true">✓</span>
          <div>
            <span class="panel-kicker">操作完成</span>
            <h2 id="advisory-result-title">{{ advisoryResult.title }}</h2>
            <p>{{ advisoryResult.message }}</p>
          </div>
        </div>
        <footer>
          <button
            type="button"
            @click.stop="closeAdvisoryResult"
          >
            知道了
          </button>
        </footer>
      </section>
    </div>

    <div v-if="exceptionUnit" class="coverage-modal-backdrop">
      <section class="coverage-modal charter-feedback-modal" role="dialog" aria-modal="true">
        <template v-if="exceptionResult">
          <div
            class="charter-feedback-result"
            :data-status="exceptionResult.success ? 'success' : 'failure'"
            aria-live="polite"
          >
            <span class="feedback-result-icon" aria-hidden="true">
              {{ exceptionResult.success ? "✓" : "!" }}
            </span>
            <div>
              <span class="panel-kicker">
                {{ exceptionResult.success ? "处理完成" : "处理失败" }}
              </span>
              <h2>
                {{ exceptionResult.title }}
              </h2>
              <p>{{ exceptionResult.message }}</p>
            </div>
          </div>
          <footer>
            <button type="button" @click="closeExceptionResolution">
              知道了
            </button>
          </footer>
        </template>
        <template v-else>
          <header>
            <div>
              <span class="panel-kicker">处理无法结构化的抽取异常</span>
              <h2>{{ exceptionUnit.source_section }}</h2>
            </div>
            <button
              type="button"
              class="secondary compact-button"
              :disabled="exceptionSubmitting"
              @click="closeExceptionResolution"
            >
              关闭
            </button>
          </header>
          <blockquote>{{ exceptionUnit.text }}</blockquote>
          <fieldset class="feedback-reason-list">
            <legend>处置类型</legend>
            <label class="feedback-reason-option">
              <input
                v-model="exceptionDisposition"
                type="radio"
                name="exception-disposition"
                value="NO_RULE_EXPLAINED"
                @change="onExceptionDispositionChange"
              />
              <span>
                <strong>无需规则</strong>
                <small>该条不应形成报考资格规则，不会排除任何专业</small>
              </span>
            </label>
            <label class="feedback-reason-option">
              <input
                v-model="exceptionDisposition"
                type="radio"
                name="exception-disposition"
                value="OUT_OF_V1_SCOPE"
                @change="onExceptionDispositionChange"
              />
              <span>
                <strong>超出 V1 范围</strong>
                <small>属于艺术、体育、定向等当前 V1 普通本科范围外条款</small>
              </span>
            </label>
            <label class="feedback-reason-option">
              <input
                v-model="exceptionDisposition"
                type="radio"
                name="exception-disposition"
                value="MANUAL_EXCLUSION"
                @change="onExceptionDispositionChange"
              />
              <span>
                <strong>人工排除</strong>
                <small>这是真实资格要求，但当前无法执行；相关专业不会进入推荐</small>
              </span>
            </label>
          </fieldset>
          <p v-if="!exceptionDisposition" class="feedback-reason-help">
            请先选择处置类型。
          </p>
          <template v-else>
            <p
              v-if="exceptionDisposition === 'MANUAL_EXCLUSION'"
              class="feedback-reason-help"
            >
              将排除下列受影响专业及其所在专业组，请确认范围准确。
            </p>
            <p v-else class="feedback-reason-help">
              不会生成规则，也不会排除任何专业或专业组。
            </p>
            <label
              v-if="exceptionDisposition === 'MANUAL_EXCLUSION'"
              class="feedback-note-field"
            >
              <span class="feedback-note-heading">
                <strong>人工排除原因</strong>
                <small>选择为什么当前资格要求无法继续执行</small>
              </span>
              <select v-model="exceptionReasonCode">
                <option value="PROFILE_FIELD_UNSUPPORTED">
                  当前受控画像字段无法判断
                </option>
                <option value="PLAN_MAJOR_NOT_OFFERED">
                  当前招生计划没有对应专业
                </option>
              </select>
            </label>
            <label
              v-if="exceptionDisposition === 'MANUAL_EXCLUSION'"
              class="feedback-note-field"
            >
              <span class="feedback-note-heading">
                <strong>受影响专业</strong>
                <small>这些专业及所在专业组不会进入推荐</small>
              </span>
              <textarea
                v-model="exceptionMajorNames"
                rows="3"
                placeholder="多个专业使用顿号、逗号或换行分隔"
              />
            </label>
            <label class="feedback-note-field">
              <span class="feedback-note-heading">
                <strong>处理说明</strong>
                <small>必填，会绑定当前审核人和来源快照</small>
              </span>
              <textarea
                v-model="exceptionNote"
                rows="4"
                :placeholder="
                  exceptionDisposition === 'MANUAL_EXCLUSION'
                    ? '例如：当前画像没有乐器种类和唱法类型，确认排除音乐表演相关专业。'
                    : exceptionDisposition === 'OUT_OF_V1_SCOPE'
                      ? '例如：该条属于艺术类特殊招生，不在 V1 普通本科范围。'
                      : '例如：该条仅说明培养安排，不构成报考资格限制。'
                "
              />
            </label>
          </template>
          <p v-if="exceptionError" class="admin-alert error">
            {{ exceptionError }}
          </p>
          <footer>
            <button
              type="button"
              class="secondary"
              :disabled="exceptionSubmitting"
              @click="closeExceptionResolution"
            >
              取消
            </button>
            <button
              type="button"
              :disabled="exceptionSubmitting || !exceptionDisposition"
              @click="submitExceptionResolution"
            >
              {{
                exceptionSubmitting
                  ? "正在处理…"
                  : exceptionSubmitLabel()
              }}
            </button>
          </footer>
        </template>
      </section>
    </div>

    <div v-if="feedbackKind || feedbackResult" class="coverage-modal-backdrop">
      <section class="coverage-modal charter-feedback-modal" role="dialog" aria-modal="true">
        <template v-if="feedbackResult">
          <div
            class="charter-feedback-result"
            :data-status="feedbackResult.status"
            aria-live="polite"
          >
            <span class="feedback-result-icon" aria-hidden="true">
              {{ feedbackResult.status === "success" ? "✓" : "!" }}
            </span>
            <div>
              <span class="panel-kicker">
                {{ feedbackResult.status === "success" ? "操作完成" : "需要处理" }}
              </span>
              <h2>{{ feedbackResult.title }}</h2>
              <p>{{ feedbackResult.message }}</p>
              <small>{{ feedbackResult.detail }}</small>
            </div>
          </div>
          <footer>
            <button
              v-if="feedbackResult.status === 'failure'"
              type="button"
              class="secondary"
              @click="returnToFeedbackEdit"
            >
              返回修改
            </button>
            <button type="button" @click="closeFeedback">
              {{ feedbackResult.status === "success" ? "知道了" : "关闭" }}
            </button>
          </footer>
        </template>
        <template v-else>
          <header>
            <div>
              <span class="panel-kicker">{{ feedbackTitle }}</span>
              <h2>{{ feedbackClause?.label }} · {{ feedbackClause?.sectionPath }}</h2>
            </div>
            <button type="button" class="secondary compact-button" @click="closeFeedback">关闭</button>
          </header>
          <blockquote>{{ feedbackTargetText }}</blockquote>
          <fieldset
            v-if="
              feedbackKind === 'MISSING_ADVISORY' &&
              feedbackSourceUnits.length > 1
            "
            class="feedback-reason-list"
          >
            <legend>选择要重新抽取的来源单元</legend>
            <label
              v-for="(unit, index) in feedbackSourceUnits"
              :key="unit.unit_id"
              class="feedback-reason-option"
            >
              <input
                v-model="feedbackSourceUnitID"
                type="radio"
                :value="unit.unit_id"
              />
              <span>
                <strong>来源单元 {{ index + 1 }}</strong>
                <small>{{ unit.text }}</small>
              </span>
            </label>
          </fieldset>
          <fieldset
            v-if="
              feedbackKind === 'WRONG_RULE' &&
              (feedbackCandidate?.evidence?.length ?? 0) > 0
            "
            class="feedback-reason-list"
          >
            <legend>绑定误抽证据</legend>
            <label
              v-for="evidence in feedbackCandidate?.evidence ?? []"
              :key="evidence.evidence_id"
              class="feedback-reason-option"
            >
              <input
                v-model="feedbackEvidenceIDs"
                type="checkbox"
                :value="evidence.evidence_id"
              />
              <span>
                <strong
                  :title="`${evidence.role} · ${evidence.source_unit_id}`"
                >
                  {{ evidenceRoleLabel(evidence.role) }} ·
                  {{ evidenceSourceSection(evidence) }}
                </strong>
                <small>{{ evidence.quote }}</small>
              </span>
            </label>
          </fieldset>
          <fieldset class="feedback-reason-list">
            <legend>请选择审核原因</legend>
            <label v-for="option in reasonOptions" :key="option.code" class="feedback-reason-option">
              <input v-model="feedbackReasonCode" type="radio" :value="option.code" />
              <span>
                <strong>{{ option.label }}</strong>
                <small>{{ option.description }}</small>
              </span>
            </label>
          </fieldset>
          <p v-if="selectedReasonDescription" class="feedback-reason-help">
            {{ selectedReasonDescription }}
          </p>
          <label
            class="feedback-note-field"
            :class="{ 'has-error': feedbackValidationError }"
          >
            <span class="feedback-note-heading">
              <strong>审核说明</strong>
              <small>必填，请写明原文依据和缺失或错误的规则</small>
            </span>
            <textarea
              v-model="feedbackNote"
              rows="5"
              maxlength="1000"
              aria-describedby="feedback-note-help"
              placeholder="例如：第十三条表格中的选科要求没有形成规则，应为物理+化学专业生成选科限制。不要填写考生个人健康信息。"
              @input="feedbackValidationError = ''"
            />
            <span class="feedback-note-meta">
              <span
                id="feedback-note-help"
                :class="{ error: feedbackValidationError }"
              >
                {{ feedbackValidationError || "说明会绑定当前审核人和规则快照。" }}
              </span>
              <span>{{ feedbackNote.length }} / 1000</span>
            </span>
          </label>
          <footer>
            <button
              type="button"
              class="secondary"
              :disabled="feedbackSubmitting"
              @click="closeFeedback"
            >
              取消
            </button>
            <button
              type="button"
              :disabled="feedbackSubmitting"
              :aria-busy="feedbackSubmitting"
              @click="submitFeedback"
            >
              {{ feedbackSubmitting ? "正在提交…" : "提交并重新抽取" }}
            </button>
          </footer>
        </template>
      </section>
    </div>

    <div v-if="skillOpen" class="coverage-modal-backdrop">
      <section class="coverage-modal charter-skill-drawer" role="dialog" aria-modal="true">
        <header>
          <div>
            <span class="panel-kicker">规则抽取经验</span>
            <h2>Skill 草稿与发布</h2>
          </div>
          <button type="button" class="secondary compact-button" @click="skillOpen = false">关闭</button>
        </header>
        <section class="skill-summary">
          <div>
            <span>当前生效版本</span>
            <strong>{{ review?.published_skill?.skill_version_id || "暂无" }}</strong>
          </div>
          <div>
            <span>最新草稿</span>
            <strong>{{ review?.latest_draft_skill?.skill_version_id || "暂无" }}</strong>
          </div>
        </section>
        <div class="experience-list">
          <article v-for="experience in review?.experiences ?? []" :key="experience.experience_id">
            <strong>{{ experience.principle_text }}</strong>
            <small>{{ experience.created_by }} · {{ experience.created_at }}</small>
          </article>
          <p v-if="!(review?.experiences?.length)">
            尚未形成抽取经验。
          </p>
        </div>
        <details v-if="review?.latest_draft_skill" class="technical-details">
          <summary>查看最新 Skill 草稿内容</summary>
          <pre>{{ review.latest_draft_skill.content }}</pre>
        </details>
        <footer>
          <button
            v-if="review?.latest_draft_skill"
            type="button"
            :disabled="busy || !canPublish"
            @click="publishSkill"
          >
            发布最新 Skill 草稿
          </button>
          <span v-if="!canPublish">需要规则发布员角色</span>
        </footer>
      </section>
    </div>

    <RuleBindingSamplingPanel
      v-if="samplingOpen && latestRuleSet"
      :rule-set-id="latestRuleSet.rule_set_id"
      :can-review="canReview"
      @close="closeSampling"
    />
    <OperationErrorDialog
      :error="operationError"
      @close="clearOperationError"
    />
  </main>
</template>
