<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from "vue";

import {
  activateCharterRuleSetProvince,
  approveCharterRuleSet,
  confirmAdminCharterRuleAllMajors,
  completeAdminCharterRuleExtractionReview,
  GatewayError,
  getCharterRuleSetReadiness,
  getAdminCharterRuleReview,
  getAdminSession,
  getLatestCharterRuleSet,
  listAvailableCharterRuleProvinces,
  listAdminBatches,
  publishCharterRuleSet,
  publishAdminRuleExtractionSkill,
  retryAdminRuleReextractionJob,
  setAdminCharterRuleSourceUnitDisposition,
  submitAdminRuleExtractionFeedback,
  suspendCharterRuleSetProvince,
} from "../api/gateway";
import type {
  AdminExtractionBatch,
  AdminCharterRuleSet,
  AdminCharterRuleSetProvinceReadiness,
  AdminCharterRuleSetReadiness,
  AdminSession,
  CharterParseDiagnostic,
  CharterRuleReview,
  CharterRuleReviewCandidate,
  CharterRuleReviewEvidence,
  CharterRuleReviewFeedback,
  CharterRuleReviewSourceUnit,
} from "../api/types";
import AdminHeader from "./AdminHeader.vue";
import RuleBindingSamplingPanel from "./RuleBindingSamplingPanel.vue";
import {
  mapCandidatesToClauses,
  activationStatusLabel,
  groupReviewBlockers,
  humanizeReviewMessage,
  parseDiagnosticLabel,
  scopeDiagnosticLabel,
  readinessBlockingLabel,
  ruleSetStatusLabel,
  summarizeMajorScope,
  splitCharterClauses,
  selectRuleClauseExcerpt,
  visibleRuleCandidates,
  clauseRuleTextSegments,
  filterRuleSourceUnits,
  filterCandidatesByMajorScope,
  majorScopeStatusLabel,
  type CharterClause,
  type MajorScopeFilter,
  type RuleSourceUnitFilter,
} from "./charterRuleReviewModel";
import { explainRule } from "./ruleExplanation";
import { evidenceTextSegments } from "./ruleEvidence";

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
const unitFilter = ref<RuleSourceUnitFilter>("all");
const majorScopeFilter = ref<MajorScopeFilter>("all");
const parseDiagnosticFilter = ref<"ALL" | "BLOCKER" | "WARNING" | "INFO">(
  "ALL",
);
const skillOpen = ref(false);
const samplingOpen = ref(false);
const busy = ref(false);
const error = ref("");
const notice = ref("");
const authRequired = ref(false);
const feedbackKind = ref<"WRONG_RULE" | "MISSING_RULE" | "">("");
const feedbackCandidate = ref<CharterRuleReviewCandidate | null>(null);
const feedbackClause = ref<CharterClause | null>(null);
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
const exceptionReasonCode = ref<
  "PROFILE_FIELD_UNSUPPORTED" | "PLAN_MAJOR_NOT_OFFERED" | "OUT_OF_V1_SCOPE"
>("PROFILE_FIELD_UNSUPPORTED");
const exceptionMajorNames = ref("");
const exceptionNote = ref("");
const exceptionSubmitting = ref(false);
const exceptionError = ref("");
const exceptionResult = ref<{ success: boolean; message: string } | null>(null);
let pollTimer: ReturnType<typeof setInterval> | null = null;
let pollInFlight = false;
const reviewableBatchStatuses = ["REVIEW_READY", "REVIEWING"] as const;
const sourceUnitFilters: Array<{
  value: RuleSourceUnitFilter;
  label: string;
}> = [
  { value: "all", label: "全部条款" },
  { value: "unresolved", label: "未完成核对" },
  { value: "exceptions", label: "自动抽取失败" },
  { value: "evidence_invalid", label: "证据待核对" },
  { value: "hard_cue", label: "重点条款" },
  { value: "zero_candidate", label: "无规则且未说明" },
];
const majorScopeFilters: Array<{
  value: MajorScopeFilter;
  label: string;
}> = [
  { value: "all", label: "全部范围" },
  { value: "scope_exception", label: "范围异常" },
  { value: "all_majors_unconfirmed", label: "全部专业待确认" },
];
const parseDiagnosticFilters = ["ALL", "BLOCKER", "WARNING", "INFO"] as const;

const canReview = computed(() =>
  session.value.roles.includes("RULE_REVIEWER"),
);
const canPublish = computed(() =>
  session.value.roles.includes("RULE_PUBLISHER"),
);
const candidates = computed(() =>
  visibleRuleCandidates(
    filterCandidatesByMajorScope(
      review.value?.candidates ?? [],
      majorScopeFilter.value,
    ),
  ),
);
const charterApprovalBlockers = computed(() => {
  if (!review.value?.readiness) return [];
  return groupReviewBlockers(
    review.value.readiness.blockers.filter(
      (blocker) =>
        blocker.stage === "RULE_SET_APPROVAL" &&
        blocker.severity === "BLOCKER",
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
    );
  }
  return groupRuleSourceUnits(
    filterRuleSourceUnits(
      current.source_units,
      unitFilter.value,
      current.review_blockers,
    ),
  ).map(sourceUnitClause);
});

function groupRuleSourceUnits(
  units: CharterRuleReviewSourceUnit[],
): CharterRuleReviewSourceUnit[][] {
  return Array.from(
    units.reduce<Map<string, CharterRuleReviewSourceUnit[]>>(
    (items, unit) => {
      const key = unit.clause_group_id || unit.unit_id;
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
): CharterClause[] {
  const clauses = mapCandidatesToClauses(
    splitCharterClauses(fullText),
    ruleCandidates,
  );
  const unmatched: CharterClause[] = [];
  for (const [index, group] of groupRuleSourceUnits(units).entries()) {
    const sourceClause = sourceUnitClause(group, index);
    const article = articleLabelFromSection(sourceClause.sectionPath);
    const target = article
      ? clauses.find((clause) => clause.label === article)
      : undefined;
    if (!target) {
      unmatched.push(sourceClause);
      continue;
    }
    target.sourceUnit = sourceClause.sourceUnit;
    target.sourceUnitIDs = sourceClause.sourceUnitIDs;
    target.candidateIDs = [
      ...new Set([
        ...target.candidateIDs,
        ...sourceClause.candidateIDs,
      ]),
    ];
  }
  return [...clauses, ...unmatched]
    .sort((left, right) => left.start - right.start)
    .map((clause, index) => ({ ...clause, index }));
}

function articleLabelFromSection(sectionPath: string): string {
  return (
    sectionPath.match(/第[一二三四五六七八九十百千零〇两0-9]+条/)?.[0] ??
    ""
  );
}
const coverage = computed(() => review.value?.coverage ?? null);
const parseQuality = computed(() => review.value?.parse_quality ?? null);
const parseQualityNeedsAttention = computed(() => {
  const quality = parseQuality.value;
  if (!quality) return false;
  return (
    quality.status === "LEGACY_UNAVAILABLE" ||
    quality.blocking_for_extraction ||
    quality.blocking_for_completion ||
    quality.counts.blocker > 0 ||
    quality.counts.warning > 0 ||
    quality.diagnostics.length > 0
  );
});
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
  () => review.value?.document_review_status === "COMPLETED",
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
const feedbackTitle = computed(() =>
  feedbackKind.value === "WRONG_RULE"
    ? "反馈这条规则抽取错误"
    : "反馈这里漏掉了规则",
);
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
    review.value!.readiness.can_approve_rule_set &&
    selectedProvinces.value.length > 0 &&
    !ruleSetInProgress.value,
);
const canCompleteReview = computed(
  () =>
    Boolean(review.value) &&
    canReview.value &&
    !busy.value &&
    review.value!.readiness.can_complete_review,
);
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

onMounted(loadInitial);
onUnmounted(stopPolling);

function newKey(prefix: string): string {
  return `${prefix}:${crypto.randomUUID()}`;
}

function sourceUnitClause(
  units: CharterRuleReviewSourceUnit[],
  index: number,
): CharterClause {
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
    failure_code: failure?.failure_code,
    failure_message: failure?.failure_message,
    attempt_count: Math.max(
      0,
      ...units.map((item) => item.attempt_count ?? 0),
    ),
    split_depth: Math.max(
      0,
      ...units.map((item) => item.split_depth ?? 0),
    ),
  };
  const section = unit.source_section.split(" > ").at(-1)?.trim() ?? "";
  const article = section.match(
    /第[一二三四五六七八九十百千零〇两0-9]+条/,
  )?.[0];
  return {
    clauseId: units.length > 1 ? unit.clause_group_id : unit.unit_id,
    index,
    label: article ?? `条款 ${index + 1}`,
    sectionPath: unit.source_section || "招生章程",
    start: Math.min(...units.map((item) => item.start)),
    end: Math.max(...units.map((item) => item.end)),
    text: sourceUnit.text,
    candidateIDs,
    sourceUnitIDs: units.map((item) => item.unit_id),
    sourceUnit,
  };
}

async function run(action: () => Promise<void>): Promise<void> {
  busy.value = true;
  error.value = "";
  try {
    await action();
  } catch (cause) {
    if (cause instanceof GatewayError && cause.status === 401) {
      authRequired.value = true;
    } else {
      error.value = humanizeReviewMessage(
        cause instanceof Error ? cause.message : String(cause),
      );
    }
  } finally {
    busy.value = false;
  }
}

async function loadInitial(): Promise<void> {
  await run(async () => {
    session.value = await getAdminSession();
    const batchGroups = await Promise.all(
      reviewableBatchStatuses.map((status) => listAdminBatches(status)),
    );
    const sortedBatches = batchGroups
      .flat()
      .sort((left, right) => right.createdAt.localeCompare(left.createdAt));
    const seenSources = new Set<string>();
    batches.value = sortedBatches.filter((batch) => {
      const key = batch.sourceSnapshotSha256
        ? `${batch.releaseId}:${batch.sourceSnapshotSha256}`
        : `${batch.releaseId}:${batch.batchId}`;
      if (seenSources.has(key)) return false;
      seenSources.add(key);
      return true;
    });
    if (batches.value[0]) await selectBatch(batches.value[0]);
  });
}

async function selectBatch(batch: AdminExtractionBatch): Promise<void> {
  selectedBatch.value = batch;
  selectedDocumentID.value = "";
  selectedCandidateID.value = "";
  selectedClauseID.value = "";
  await loadReview();
}

async function selectBatchFromEvent(event: Event): Promise<void> {
  const batchID = (event.target as HTMLSelectElement).value;
  const batch = batches.value.find((item) => item.batchId === batchID);
  if (batch) await selectBatch(batch);
}

async function loadReview(): Promise<void> {
  if (!selectedBatch.value) return;
  review.value = await getAdminCharterRuleReview(
    selectedBatch.value.batchId,
    selectedDocumentID.value,
  );
  selectedDocumentID.value = review.value.selected_document.doc_id;
  await loadRuleSetContext();
  syncPolling();
}

async function loadRuleSetContext(): Promise<void> {
  if (!selectedBatch.value || !selectedDocumentID.value) return;
  const [provinces, ruleSet] = await Promise.all([
    listAvailableCharterRuleProvinces(
      selectedBatch.value.batchId,
      selectedDocumentID.value,
    ),
    getLatestCharterRuleSet(
      selectedBatch.value.batchId,
      selectedDocumentID.value,
    ),
  ]);
  availableProvinces.value = provinces;
  latestRuleSet.value = ruleSet;
  ruleSetReadiness.value = ruleSet
    ? await getCharterRuleSetReadiness(ruleSet.rule_set_id)
    : null;
  selectedProvinces.value = ruleSet?.selected_provinces ?? [];
}

function toggleProvince(province: string): void {
  if (ruleSetInProgress.value) return;
  selectedProvinces.value = selectedProvinces.value.includes(province)
    ? selectedProvinces.value.filter((item) => item !== province)
    : [...selectedProvinces.value, province].sort();
}

async function approveCharter(): Promise<void> {
  if (!selectedBatch.value || !selectedDocumentID.value) return;
  await run(async () => {
    const ruleSet = await approveCharterRuleSet({
      batchId: selectedBatch.value!.batchId,
      docId: selectedDocumentID.value,
      selectedProvinces: selectedProvinces.value,
      idempotencyKey: newKey("approve-charter-rules"),
    });
    latestRuleSet.value = ruleSet;
    notice.value = "整份章程已批准，正在生成所选省份的规则投影。";
    await loadReview();
  });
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
  await run(async () => {
    review.value = await confirmAdminCharterRuleAllMajors({
      batchId: selectedBatch.value!.batchId,
      candidateId: candidate.candidate_id,
      dependencySha256: compilation.dependency_sha256,
      planSnapshotSha256: compilation.plan_snapshot_sha256,
      rationale,
      idempotencyKey: newKey("confirm-all-majors"),
    });
    notice.value = "已记录具名“全部专业”确认。";
  });
}

async function completeReview(): Promise<void> {
  if (!selectedBatch.value || !selectedDocumentID.value) return;
  await run(async () => {
    review.value = await completeAdminCharterRuleExtractionReview({
      batchId: selectedBatch.value!.batchId,
      docId: selectedDocumentID.value,
      idempotencyKey: newKey("complete-charter-rule-review"),
    });
    notice.value = "抽取审核证据快照已完成具名签署。";
  });
}

async function publishRuleSet(): Promise<void> {
  if (!latestRuleSet.value) return;
  await run(async () => {
    ruleSetReadiness.value = await publishCharterRuleSet({
      ruleSetId: latestRuleSet.value!.rule_set_id,
      idempotencyKey: newKey("publish-charter-rule-set"),
    });
    latestRuleSet.value = await getLatestCharterRuleSet(
      selectedBatch.value!.batchId,
      selectedDocumentID.value,
    );
    notice.value = "章程规则集已发布，可以按省份启用。";
  });
}

async function updateProvinceActivation(
  province: AdminCharterRuleSetProvinceReadiness,
  activate: boolean,
): Promise<void> {
  if (!latestRuleSet.value) return;
  const reason = (provinceReasons.value[province.province] ?? "").trim();
  if (!reason) {
    error.value = "请填写启用或暂停说明。";
    return;
  }
  await run(async () => {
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
  });
}

async function selectDocument(event: Event): Promise<void> {
  const value = (event.target as HTMLSelectElement).value;
  if (!selectedBatch.value || value === selectedDocumentID.value) return;
  selectedDocumentID.value = value;
  selectedCandidateID.value = "";
  selectedClauseID.value = "";
  await run(loadReview);
}

function syncPolling(): void {
  const shouldPoll =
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
  pollInFlight = true;
  try {
    review.value = await getAdminCharterRuleReview(
      selectedBatch.value.batchId,
      selectedDocumentID.value,
    );
    await loadRuleSetContext();
    syncPolling();
  } catch {
    stopPolling();
  } finally {
    pollInFlight = false;
  }
}

function candidateNumber(candidateID: string): number {
  return candidates.value.findIndex(
    (candidate) => candidate.candidate_id === candidateID,
  ) + 1;
}

function candidateClause(candidateID: string): CharterClause | null {
  return (
    clauses.value.find((clause) =>
      clause.candidateIDs.includes(candidateID),
    ) ?? null
  );
}

function focusCandidate(candidate: CharterRuleReviewCandidate): void {
  selectedCandidateID.value = candidate.candidate_id;
  const clause = candidateClause(candidate.candidate_id);
  selectedClauseID.value = clause?.clauseId ?? "";
  document
    .getElementById(`clause-${clause?.clauseId ?? ""}`)
    ?.scrollIntoView({ behavior: "smooth", block: "center" });
}

function focusClause(clause: CharterClause): void {
  selectedClauseID.value = clause.clauseId;
  selectedCandidateID.value = "";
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
  feedbackReasonCode.value = "";
  feedbackNote.value = "";
  feedbackValidationError.value = "";
  feedbackResult.value = null;
  feedbackEvidenceIDs.value = [];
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
  exceptionReasonCode.value = "PROFILE_FIELD_UNSUPPORTED";
  exceptionMajorNames.value = inferredAffectedMajorNames(unit.text);
  exceptionNote.value = "";
  exceptionError.value = "";
  exceptionResult.value = null;
}

function closeExceptionResolution(): void {
  if (exceptionSubmitting.value) return;
  exceptionUnit.value = null;
  exceptionReasonCode.value = "PROFILE_FIELD_UNSUPPORTED";
  exceptionMajorNames.value = "";
  exceptionNote.value = "";
  exceptionError.value = "";
  exceptionResult.value = null;
}

async function submitExceptionResolution(): Promise<void> {
  const unit = exceptionUnit.value;
  if (!review.value || !unit) return;
  const names = [
    ...new Set(
      exceptionMajorNames.value
        .split(/[、,，\n]/)
        .map((name) => name.trim())
        .filter(Boolean),
    ),
  ];
  if (!names.length || !exceptionNote.value.trim()) {
    exceptionError.value = "请确认受影响专业，并填写处理说明。";
    return;
  }
  exceptionSubmitting.value = true;
  exceptionError.value = "";
  try {
    review.value = await setAdminCharterRuleSourceUnitDisposition({
      batchId: review.value.batch.batch_id,
      docId: review.value.selected_document.doc_id,
      unitId: unit.unit_id,
      disposition: "MANUAL_EXCLUSION",
      reasonCode: exceptionReasonCode.value,
      rationale: exceptionNote.value.trim(),
      affectedMajorNames: names,
      idempotencyKey: newKey("source-unit-exception"),
    });
    exceptionResult.value = {
      success: true,
      message: `已确认人工排除：${names.join("、")}。相关专业不会进入推荐。`,
    };
  } catch (cause) {
    exceptionResult.value = {
      success: false,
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
    (kind !== "WRONG_RULE" && kind !== "MISSING_RULE") ||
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
                  : (clause.sourceUnitIDs ?? [clause.clauseId]),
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
  });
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
  });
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

function ruleSummary(candidate: CharterRuleReviewCandidate): string {
  const logic =
    explainRule(candidate.normalized_rule_json)?.summary ||
    candidate.compile_reason ||
    "规则结构尚未生成中文解释。";
  const names = candidateMajorNames(candidate);
  const scope = names.length
    ? `${names.join("、")}${names.at(-1)?.endsWith("专业") ? "" : "专业"}`
    : "当前规则声明的专业范围";
  return `适用范围：仅限${scope}。判定逻辑：${logic}`;
}

function candidateEvidence(
  candidate: CharterRuleReviewCandidate,
): CharterRuleReviewEvidence[] {
  return candidate.evidence ?? [];
}

function candidateEvidenceText(candidate: CharterRuleReviewCandidate): string {
  try {
    const rule = JSON.parse(candidate.normalized_rule_json) as {
      evidence_text?: unknown;
    };
    if (typeof rule.evidence_text === "string" && rule.evidence_text.trim()) {
      return rule.evidence_text.trim();
    }
  } catch {
    // Fall through to clause matching for legacy candidates.
  }
  for (const clause of clauses.value) {
    if (!clause.candidateIDs.includes(candidate.candidate_id)) continue;
    const excerpt = selectRuleClauseExcerpt(
      clause.text,
      candidate.normalized_rule_json,
    );
    if (excerpt) return excerpt;
  }
  return "";
}

function compactSubjectRequirement(subjectRequirement: string): string {
  const [firstPart, reselectPart] = subjectRequirement.split("，");
  const first = firstPart?.replace(/^首选/, "").trim() ?? "";
  const reselect = reselectPart
    ?.replace(/^再选/, "")
    .replace(/\(2科必选\)$/, "")
    .trim();
  if (!reselect || reselect === "不限") return first;
  const subjects = reselect.split("、").filter(Boolean);
  if (!first || first === "不限") return subjects.join("+");
  return [first, ...subjects].join("+");
}

function subjectRequirementFromCandidate(
  candidate: CharterRuleReviewCandidate,
): string {
  try {
    const rule = JSON.parse(candidate.normalized_rule_json) as {
      expression?: {
        op?: string;
        subject_req?: string;
        child?: { op?: string; subject_req?: string };
      };
    };
    const expression = rule.expression;
    const subjectExpression =
      expression?.op === "NOT" ? expression.child : expression;
    return subjectExpression?.op === "SUBJECT_MATCH"
      ? String(subjectExpression.subject_req ?? "")
      : "";
  } catch {
    return "";
  }
}

function nonReformCategories(
  candidate: CharterRuleReviewCandidate,
): string[] {
  const categories = new Set<string>();
  for (const evidence of candidateEvidence(candidate)) {
    if (evidence.role !== "MAJOR_SCOPE") continue;
    const quote = evidence.quote.trim();
    if (!quote.startsWith("|")) continue;
    const cells = quote
      .split("|")
      .map((cell) => cell.trim())
      .filter(Boolean);
    const category = cells.at(-1) ?? "";
    if (category && category !== "科类（非改革省）") {
      categories.add(category);
    }
  }
  return [...categories];
}

function candidateConditionSummary(
  candidate: CharterRuleReviewCandidate,
): Array<{ label: string; value: string; note?: string }> {
  const subjectRequirement = subjectRequirementFromCandidate(candidate);
  if (subjectRequirement) {
    const categories = nonReformCategories(candidate);
    return [
      {
        label: "选考科目要求（改革省）",
        value: compactSubjectRequirement(subjectRequirement),
      },
      ...(categories.length
        ? [
            {
              label: "科类（非改革省）",
              value: categories.join("、"),
              note: "仅保留原文对照；当前湖南按上方改革省选科口径执行。",
            },
          ]
        : []),
    ];
  }
  const explanation = explainRule(candidate.normalized_rule_json);
  if (!explanation) return [];
  return [
    {
      label: "限制条件",
      value: explanation.condition,
      note: explanation.summary,
    },
  ];
}

function candidateMajorNames(
  candidate: CharterRuleReviewCandidate,
): string[] {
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
        ...(candidate.scope_compilation?.source_major_names ?? []),
      ]
        .map((name) => name.trim())
        .filter(Boolean),
    ),
  ];
}

function candidateHasAbstractSummary(
  candidate: CharterRuleReviewCandidate,
): boolean {
  return (
    candidateConditionSummary(candidate).length > 0 ||
    candidateMajorNames(candidate).length > 0
  );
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
      MAJOR_SCOPE: "专业范围",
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
            :disabled="busy || !selectedBatch"
            @click="samplingOpen = true"
          >
            省份投影与抽样
          </button>
        </div>
      </details>
    </section>

    <p v-if="authRequired" class="admin-alert error">
      需要员工登录。请前往 <a href="/admin/login.html">员工登录</a>。
    </p>
    <p v-if="error" class="admin-alert error">{{ error }}</p>
    <p v-if="notice" class="admin-alert success">{{ notice }}</p>

    <section v-if="!authRequired" class="admin-panel charter-review-picker">
      <label>
        抽取批次
        <select
          :value="selectedBatch?.batchId ?? ''"
          @change="selectBatchFromEvent"
        >
          <option value="" disabled>选择待审核批次</option>
          <option v-for="batch in batches" :key="batch.batchId" :value="batch.batchId">
            {{ batch.schoolNames.join("、") || "未命名学校" }}
            · {{ batch.applicationYears.join("、") }} ·
            {{ batch.candidateCount }} 条候选
          </option>
        </select>
      </label>
      <p v-if="!batches.length" class="admin-empty-state">
        当前没有待审核或审核中的抽取批次。请先在材料管理完成规则抽取。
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
        <span
          class="admin-chip charter-parse-quality-badge"
          :data-tone="parseQualityTone(review.parse_quality.status)"
        >
          {{ parseQualityStatusLabel(review.parse_quality.status) }}
        </span>
      </div>
    </section>

    <details
      v-if="review && parseQuality"
      class="admin-panel charter-parse-quality-panel"
      :open="parseQualityNeedsAttention"
    >
      <summary class="charter-panel-header charter-details-summary">
        <div>
          <span class="panel-kicker">解析质量</span>
          <h2>结构解析与诊断</h2>
          <p>
            {{
              parseQualityNeedsAttention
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
            完成逐条审核后，在这里选择适用省份并批准整份章程。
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
        </div>
        <button type="button" :disabled="!canApproveCharter" @click="approveCharter">
          {{
            latestRuleSet
              ? "重新批准并更新省份范围"
              : "批准整份章程"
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
              <span><small>抽样通过</small><strong>{{ province.sample_passed_count }}</strong></span>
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
      <article class="admin-panel charter-source-panel">
        <header class="charter-panel-header">
          <div>
            <span class="panel-kicker">完整招生章程</span>
            <h2>{{ review.selected_document.title }}</h2>
            <p>点击条款可提交漏抽反馈；编号徽标对应右侧规则。</p>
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
              unresolved: clause.sourceUnit?.disposition === '',
              'hard-cue': clause.sourceUnit?.hard_cue,
            }"
            @click="focusClause(clause)"
          >
            <header>
              <div>
                <span class="clause-label">{{ clause.label }}</span>
                <small>{{ clause.sectionPath }}</small>
              </div>
              <div class="clause-markers">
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
                  @click.stop="focusCandidate(candidateByID.get(candidateID)!)"
                >
                  R{{ candidateNumber(candidateID) }}
                </button>
              </div>
            </header>
            <p class="charter-clause-text">
              <template
                v-for="(segment, index) in clauseEvidenceSegments(clause)"
                :key="`${clause.clauseId}-${index}`"
              >
                <mark v-if="segment.highlighted">{{ segment.text }}</mark>
                <template v-else>{{ segment.text }}</template>
              </template>
            </p>
            <div
              v-if="clause.sourceUnit?.failure_code"
              class="charter-source-unit-failure"
            >
              这条内容尚未完成自动抽取，请提交漏抽反馈或重试任务。
              <details class="technical-details compact-details">
                <summary>查看技术原因</summary>
                <p>{{ clause.sourceUnit.failure_message }}</p>
              </details>
            </div>
            <div class="charter-clause-actions">
              <button
                v-if="clause.sourceUnit?.disposition === 'UNSUPPORTED'"
                type="button"
                class="secondary compact-button"
                :disabled="busy"
                @click.stop="openExceptionResolution(clause.sourceUnit)"
              >
                处理异常
              </button>
              <span
                v-if="clause.sourceUnit?.disposition === 'MANUAL_EXCLUSION'"
                class="feedback-status"
                data-tone="SUCCEEDED"
              >
                已人工排除：
                {{ (clause.sourceUnit.affected_major_names ?? []).join("、") }}
              </span>
              <button type="button" class="secondary compact-button" @click.stop="openMissingFeedback(clause)">
                这里漏掉了规则
              </button>
              <span
                v-for="feedback in feedbackForClause(clause)"
                :key="feedback.feedback_id"
                class="feedback-status"
                :data-tone="feedback.reextraction_status"
              >
                {{ feedback.reason_label }} ·
                {{ jobStatusLabel(feedback.reextraction_status) }}
              </span>
              <button
                v-for="feedback in feedbackForClause(clause).filter(
                  (item) => item.reextraction_status === 'FAILED',
                )"
                :key="`retry-${feedback.feedback_id}`"
                type="button"
                class="secondary compact-button"
                :disabled="busy"
                @click.stop="retryJob(feedback.reextraction_job_id)"
              >
                重试任务
              </button>
            </div>
          </article>
        </div>
      </article>

      <article class="admin-panel charter-rules-panel">
        <header class="charter-panel-header">
          <div>
            <span class="panel-kicker">抽取出的规则</span>
            <h2>{{ candidates.length }} 条待核对规则</h2>
            <p>点击规则可定位左侧条款；认为抽取错误时提交审核说明。</p>
          </div>
          <div class="admin-page-actions">
            <button
              v-if="review.document_review_status !== 'COMPLETED'"
              type="button"
              class="secondary"
              :disabled="!canCompleteReview"
              @click="completeReview"
            >
              完成抽取审核
            </button>
            <a v-else class="secondary button-link" href="#charter-approval">
              进入章程审批
            </a>
          </div>
        </header>
        <details class="review-advanced-filter">
          <summary>筛选专业范围</summary>
          <div class="charter-unit-filters" aria-label="专业范围筛选">
            <button
              v-for="filter in majorScopeFilters"
              :key="filter.value"
              type="button"
              class="secondary compact-button"
              :class="{ active: majorScopeFilter === filter.value }"
              @click="majorScopeFilter = filter.value"
            >
              {{ filter.label }}
            </button>
          </div>
        </details>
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
        </div>
        <div class="charter-rule-list">
          <article
            v-for="candidate in candidates"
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
            <section
              v-if="candidateHasAbstractSummary(candidate)"
              class="charter-rule-abstract-summary"
            >
              <div
                v-if="candidateConditionSummary(candidate).length"
                class="charter-rule-conditions"
              >
                <div
                  v-for="condition in candidateConditionSummary(candidate)"
                  :key="condition.label"
                  class="charter-rule-condition"
                >
                  <span>{{ condition.label }}</span>
                  <strong>{{ condition.value }}</strong>
                  <small v-if="condition.note">{{ condition.note }}</small>
                </div>
              </div>
              <div
                v-if="candidateMajorNames(candidate).length"
                class="charter-rule-major-scope"
              >
                <header>
                  <span>专业范围</span>
                  <strong>
                    {{ candidateMajorNames(candidate).length }} 个专业
                  </strong>
                </header>
                <p class="charter-rule-major-names">
                  {{ candidateMajorNames(candidate).join("、") }}
                </p>
              </div>
            </section>
            <details
              v-if="candidateEvidence(candidate).length"
              class="charter-rule-evidence-disclosure"
              :open="!candidateHasAbstractSummary(candidate)"
              @click.stop
            >
              <summary>
                查看原文证据（{{ candidateEvidence(candidate).length }}）
              </summary>
              <div class="charter-rule-evidence-list">
                <blockquote
                  v-for="evidence in candidateEvidence(candidate)"
                  :key="evidence.evidence_id"
                  class="charter-rule-evidence"
                >
                  <span class="charter-rule-evidence-role">
                    {{ evidenceRoleLabel(evidence.role) }}
                  </span>
                  <p>{{ evidence.quote }}</p>
                  <small>{{ evidenceSourceSection(evidence) }}</small>
                </blockquote>
              </div>
            </details>
            <blockquote
              v-else-if="
                review?.review_validity === 'LEGACY' &&
                candidateEvidenceText(candidate)
              "
              class="charter-rule-evidence"
            >
              {{ candidateEvidenceText(candidate) }}
            </blockquote>
            <p v-else class="charter-rule-evidence-missing">
              未能自动定位到可靠原文证据，请根据条款位置人工核对。
            </p>
            <section
              v-if="candidate.scope_compilation"
              class="charter-rule-scope-summary"
            >
              <header>
                <div>
                  <span class="panel-kicker">专业范围</span>
                  <strong>
                    {{ summarizeMajorScope(candidate.scope_compilation).headline }}
                  </strong>
                </div>
                <span
                  v-if="
                    candidate.scope_compilation.compiled_scope_status !==
                    'COMPILED'
                  "
                  class="admin-chip"
                  data-tone="warning"
                >
                  {{
                    majorScopeStatusLabel(
                      candidate.scope_compilation.compiled_scope_status,
                    )
                  }}
                </span>
              </header>
              <p class="charter-rule-scope-result">
                {{ summarizeMajorScope(candidate.scope_compilation).categoryBreakdown }}
                ·
                {{ summarizeMajorScope(candidate.scope_compilation).matchSummary }}
              </p>
              <p
                v-for="diagnostic in
                  candidate.scope_compilation.compiled_scope_status ===
                  'COMPILED'
                    ? []
                    : candidate.scope_compilation.diagnostics.filter(
                        (item) => item.code !== 'MAJOR_SCOPE_MATCHED',
                      )"
                :key="`${candidate.candidate_id}-${diagnostic.code}`"
                :title="diagnostic.code"
              >
                {{ scopeDiagnosticLabel(diagnostic.code) }}
                <template v-if="diagnostic.source_major_name">
                  · {{ diagnostic.source_major_name }}
                </template>
              </p>
              <p
                v-if="
                  candidate.scope_compilation.scope_basis ===
                    'ALL_MAJORS_EXPLICIT' &&
                  candidate.scope_compilation.compiled_scope_status ===
                    'NEEDS_REVIEW' &&
                  !candidate.scope_confirmation
                "
              >
                模型未提供明确全部专业证据，必须由审核员具名确认。
                <button
                  type="button"
                  class="secondary compact-button"
                  :disabled="busy"
                  @click.stop="confirmAllMajors(candidate)"
                >
                  确认全部专业
                </button>
              </p>
              <p v-else-if="candidate.scope_confirmation">
                已由 {{ candidate.scope_confirmation.confirmed_by }}
                确认：{{ candidate.scope_confirmation.rationale }}
              </p>
              <details
                v-if="candidate.scope_compilation.compiled_offers.length"
                class="technical-details compact-details"
                @click.stop
              >
                <summary>
                  查看专业映射明细（{{
                    candidate.scope_compilation.compiled_offers.length
                  }} 条）
                </summary>
                <p
                  v-for="offer in candidate.scope_compilation.compiled_offers"
                  :key="`${candidate.candidate_id}-${offer.major_group}-${offer.major_code}-${offer.major_name}`"
                >
                  {{ offer.category }} / {{ offer.batch }} /
                  专业组 {{ offer.major_group }} / 代码 {{ offer.major_code }} /
                  {{ offer.major_name }}
                </p>
              </details>
            </section>
            <details
              class="technical-details compact-details"
              @click.stop
            >
              <summary>查看规则解释</summary>
              <p>{{ ruleSummary(candidate) }}</p>
            </details>
            <div class="charter-rule-actions">
              <button
                type="button"
                class="secondary compact-button"
                :disabled="candidate.review_status === 'REJECTED'"
                @click.stop="openWrongFeedback(candidate)"
              >
                这条不应当抽取
              </button>
              <span
                v-for="feedback in feedbackForCandidate(candidate.candidate_id)"
                :key="feedback.feedback_id"
                class="feedback-status"
                :data-tone="feedback.reextraction_status"
              >
                {{ feedback.reason_label }} · {{ jobStatusLabel(feedback.reextraction_status) }}
              </span>
              <button
                v-for="feedback in feedbackForCandidate(
                  candidate.candidate_id,
                ).filter((item) => item.reextraction_status === 'FAILED')"
                :key="`retry-${feedback.feedback_id}`"
                type="button"
                class="secondary compact-button"
                :disabled="busy"
                @click.stop="retryJob(feedback.reextraction_job_id)"
              >
                重试任务
              </button>
            </div>
          </article>
          <div v-if="!candidates.length" class="admin-empty-state compact">
            <strong>无候选不等于无规则</strong>
            <p>
              请先核对解析质量和章程条款；确认遗漏后可在左侧提交漏抽反馈。
            </p>
          </div>
        </div>
      </article>
    </section>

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
                {{
                  exceptionResult.success
                    ? "人工排除已记录"
                    : "未能处理异常"
                }}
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
              <span class="panel-kicker">处理无法结构化的资格要求</span>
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
          <label class="feedback-note-field">
            <span class="feedback-note-heading">
              <strong>处理原因</strong>
              <small>选择为什么当前规则无法继续执行</small>
            </span>
            <select v-model="exceptionReasonCode">
              <option value="PROFILE_FIELD_UNSUPPORTED">
                当前画像字段无法判断
              </option>
              <option value="PLAN_MAJOR_NOT_OFFERED">
                当前招生计划没有对应专业
              </option>
              <option value="OUT_OF_V1_SCOPE">
                不属于当前 V1 可执行范围
              </option>
            </select>
          </label>
          <label class="feedback-note-field">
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
              placeholder="例如：当前画像没有乐器种类和唱法类型，确认排除音乐表演相关专业。"
            />
          </label>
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
              :disabled="exceptionSubmitting"
              @click="submitExceptionResolution"
            >
              {{ exceptionSubmitting ? "正在处理…" : "确认人工排除" }}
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
          <blockquote>{{ feedbackClause?.text }}</blockquote>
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
          <p v-if="!review?.experiences.length">尚未形成抽取经验。</p>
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
      v-if="samplingOpen && selectedBatch"
      :release-id="selectedBatch.releaseId"
      :can-review="canReview"
      @close="samplingOpen = false"
    />
  </main>
</template>
