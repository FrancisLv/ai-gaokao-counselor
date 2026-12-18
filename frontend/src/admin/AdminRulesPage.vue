<script setup lang="ts">
import { computed, onMounted, ref } from "vue";

import {
  GatewayError,
  confirmAdminRuleScopeVerification,
  getAdminRuleReviewPlan,
  getAdminSession,
  listAdminBatches,
  listAdminRules,
  prepareAdminRuleReview,
  publishAdminRuleReview,
  resolveAdminBindingExceptionCluster,
  reviseAdminCandidate,
  submitAdminRuleReview,
  transitionAdminRule,
} from "../api/gateway";
import type {
  AdminBindingExceptionCluster,
  AdminExtractionBatch,
  AdminExtractionCandidate,
  AdminRuleReviewPlan,
  AdminRuleReviewTask,
  AdminRuleScopeVerification,
  AdminRuleVersion,
  AdminSession,
} from "../api/types";
import {
  highlightRuleEvidence,
  type RuleEvidenceSegment,
} from "./ruleEvidence";
import { explainRule, type RuleExplanation } from "./ruleExplanation";
import { humanizeReviewMessage } from "./charterRuleReviewModel";
import OperationErrorDialog from "../components/OperationErrorDialog.vue";
import {
  loginHrefFor,
  useOperationErrorDialog,
} from "../components/operationError";
import AdminHeader from "./AdminHeader.vue";

const session = ref<AdminSession>({ roles: [] });
const batches = ref<AdminExtractionBatch[]>([]);
const selectedBatch = ref<AdminExtractionBatch | null>(null);
const batchQuery = ref("");
const reviewPlan = ref<AdminRuleReviewPlan | null>(null);
const rules = ref<AdminRuleVersion[]>([]);
const selectedTaskIDs = ref<string[]>([]);
const statusFilter = ref("");
const coverageNotes = ref("");
const coverageDialogState = ref<"closed" | "confirm" | "success" | "error">(
  "closed",
);
const coverageDialogMessage = ref("");
const revokeReasons = ref<Record<string, string>>({});
const busy = ref(false);
const notice = ref("");
const authRequired = ref(false);
const revisionCandidate = ref<AdminExtractionCandidate | null>(null);
const revisionRuleJSON = ref("");
const revisionReason = ref("");
const revisionError = ref("");
const auditResolutionReasons = ref<Record<string, string>>({});
const auditCoveredCandidateIDs = ref<Record<string, string>>({});
const auditTaskReasons = ref<Record<string, string>>({});
const auditTaskCoveredCandidateIDs = ref<Record<string, string>>({});
const scopeVerificationNotes = ref<Record<string, string>>({});
const bindingClusterDrafts = ref<
  Record<
    string,
    {
      resolutionKind:
        | "ALIAS_TO_MAJOR"
        | "NO_PLAN_MATCH_CONFIRMED"
        | "MANUAL_REVIEW_REQUIRED";
      targetMajorName: string;
      reason: string;
    }
  >
>({});
const auditStagedDispositions = ref<
  Record<string, "NO_RULE_REQUIRED" | "COVERED_BY_RULE" | "DATA_HANDLED">
>({});
const publishDialogState = ref<"closed" | "confirm" | "success" | "error">(
  "closed",
);
const publishDialogMessage = ref("");
const {
  operationError,
  showOperationError,
  clearOperationError,
} = useOperationErrorDialog({
  loginHref: loginHrefFor("admin"),
  humanize: (cause, message) =>
    humanizeReviewMessage(cause instanceof Error ? cause.message : message),
});

const canReview = computed(() =>
  session.value.roles.includes("RULE_REVIEWER"),
);
const canPublish = computed(() =>
  session.value.roles.includes("RULE_PUBLISHER"),
);
const canGovernData = computed(() =>
  session.value.roles.includes("DATA_GOVERNANCE"),
);
const filteredBatches = computed(() => {
  const query = batchQuery.value.trim().toLowerCase();
  if (!query) return batches.value;
  return batches.value.filter((batch) =>
    [
      batchTitle(batch),
      batchSubtitle(batch),
      stateLabel(effectiveBatchStatus(batch)),
      batch.batchId,
    ]
      .join(" ")
      .toLowerCase()
      .includes(query),
  );
});
const reviewReadyBatchCount = computed(
  () =>
    batches.value.filter(
      (batch) => effectiveBatchStatus(batch) === "REVIEW_READY",
    ).length,
);
const extractingBatchCount = computed(
  () =>
    batches.value.filter(
      (batch) => effectiveBatchStatus(batch) === "EXTRACTING",
    ).length,
);
const failedBatchCount = computed(
  () =>
    batches.value.filter(
      (batch) => effectiveBatchStatus(batch) === "FAILED",
    ).length,
);
const selectedExceptionCount = computed(
  () => reviewPlan.value?.exceptionCount ?? 0,
);
const scopeVerificationGroups = computed(() => {
  const groups = new Map<string, AdminRuleScopeVerification>();
  for (const task of reviewPlan.value?.tasks ?? []) {
    for (const member of task.members ?? []) {
      const verification = member.scopeVerification;
      if (verification) {
        groups.set(verification.verificationId, verification);
      }
    }
  }
  return [...groups.values()];
});
const scopeVerificationRemaining = computed(
  () =>
    scopeVerificationGroups.value.filter(
      (verification) =>
        !verification.conclusion &&
        verification.machineStatus !== "PASSED",
    ).length,
);
const reviewRemainingCount = computed(
  () => rulePendingTasks.value.length + unresolvedStagedFindings.value.length,
);
const pendingTasks = computed(
  () =>
    reviewPlan.value?.tasks.filter((task) => task.status === "PENDING") ?? [],
);
const rulePendingTasks = computed(() =>
  pendingTasks.value.filter((task) => task.lane !== "AUDIT"),
);
const auditTasks = computed(
  () => reviewPlan.value?.tasks.filter((task) => task.lane === "AUDIT") ?? [],
);
const auditFindingCount = computed(() =>
  reviewPlan.value?.auditFindingCount ??
  auditTasks.value.reduce((count, task) => count + taskMembers(task).length, 0),
);
const auditUnresolvedCount = computed(
  () =>
    reviewPlan.value?.auditUnresolvedCount ??
    auditTasks.value.reduce(
      (count, task) =>
        count +
        taskMembers(task).filter((candidate) => !candidate.auditDisposition)
          .length,
      0,
    ),
);
const dataGovernanceFindingCount = computed(() =>
  auditTasks.value
    .filter(isDataGovernanceAuditTask)
    .reduce((count, task) => count + taskMembers(task).length, 0),
);
const planStale = computed(() => reviewPlan.value?.status === "STALE");
const openBindingExceptionClusters = computed(
  () =>
    reviewPlan.value?.bindingExceptionClusters?.filter(
      (cluster) => cluster.status === "OPEN",
    ) ?? [],
);
const unresolvedAuditFindings = computed(() => {
  const findings: AdminExtractionCandidate[] = [];
  for (const task of auditTasks.value) {
    if (isDataGovernanceAuditTask(task)) continue;
    for (const candidate of taskMembers(task)) {
      if (!candidate.auditDisposition) findings.push(candidate);
    }
  }
  return findings;
});
const unresolvedDataAuditFindings = computed(() => {
  const findings: AdminExtractionCandidate[] = [];
  for (const task of auditTasks.value) {
    if (!isDataGovernanceAuditTask(task)) continue;
    for (const candidate of taskMembers(task)) {
      if (!candidate.auditDisposition) findings.push(candidate);
    }
  }
  return findings;
});
const unresolvedStagedFindings = computed(() => [
  ...unresolvedAuditFindings.value,
  ...unresolvedDataAuditFindings.value,
]);
const stagedAuditDispositions = computed(() => {
  const result: Array<{
    candidateId: string;
    disposition: "NO_RULE_REQUIRED" | "COVERED_BY_RULE" | "DATA_HANDLED";
    reason: string;
    coveredCandidateId?: string;
  }> = [];
  for (const candidate of unresolvedStagedFindings.value) {
    const disposition = auditStagedDispositions.value[candidate.candidateId];
    if (!disposition) continue;
    const reason = (
      auditResolutionReasons.value[candidate.candidateId] ?? ""
    ).trim();
    if (!reason) continue;
    if (disposition === "COVERED_BY_RULE") {
      const coveredCandidateId =
        auditCoveredCandidateIDs.value[candidate.candidateId] ?? "";
      if (!coveredCandidateId) continue;
      result.push({
        candidateId: candidate.candidateId,
        disposition,
        reason,
        coveredCandidateId,
      });
      continue;
    }
    result.push({
      candidateId: candidate.candidateId,
      disposition,
      reason,
    });
  }
  return result;
});
const incompleteStagedAuditCount = computed(() => {
  let count = 0;
  for (const candidate of unresolvedStagedFindings.value) {
    const disposition = auditStagedDispositions.value[candidate.candidateId];
    if (!disposition) continue;
    const reason = (
      auditResolutionReasons.value[candidate.candidateId] ?? ""
    ).trim();
    if (!reason) {
      count += 1;
      continue;
    }
    if (
      disposition === "COVERED_BY_RULE" &&
      !(auditCoveredCandidateIDs.value[candidate.candidateId] ?? "")
    ) {
      count += 1;
    }
  }
  return count;
});
const auditableRuleCandidates = computed(() => {
  const seen = new Set<string>();
  const candidates: AdminExtractionCandidate[] = [];
  for (const task of reviewPlan.value?.tasks ?? []) {
    if (task.lane !== "EXCEPTION" && task.lane !== "AUTO") continue;
    for (const candidate of taskMembers(task)) {
      if (
        seen.has(candidate.candidateId) ||
        !candidate.normalizedRuleJson
      ) {
        continue;
      }
      seen.add(candidate.candidateId);
      candidates.push(candidate);
    }
  }
  return candidates;
});
const revisionIsAudit = computed(
  () => (revisionCandidate.value?.auditFindingIndex ?? -1) >= 0,
);
const evidenceSegmentsByCandidate = computed(() => {
  const result = new Map<string, RuleEvidenceSegment[]>();
  for (const task of reviewPlan.value?.tasks ?? []) {
    for (const candidate of task.members ?? []) {
      result.set(
        candidate.candidateId,
        highlightRuleEvidence(
          candidate.sourceText,
          candidate.normalizedRuleJson,
          candidate.scopeContext,
        ),
      );
    }
  }
  return result;
});
const explanationsByCandidate = computed(() => {
  const result = new Map<string, RuleExplanation>();
  for (const task of reviewPlan.value?.tasks ?? []) {
    for (const candidate of task.members ?? []) {
      const explanation = explainRule(candidate.normalizedRuleJson);
      if (explanation) result.set(candidate.candidateId, explanation);
    }
  }
  return result;
});
interface RuleMappingSummary {
  status?: string;
  sourceMajorCount?: number;
  matchedMajorCodes?: string[];
  missingMajorNames?: string[];
  ambiguousMajorNames?: string[];
  missingReason?: string;
  ambiguousReason?: string;
  adapterVersion?: string;
  adapterSha256?: string;
  exceptionClusters?: Array<{
    clusterId: string;
    kind: string;
    sourceMajorName: string;
  }>;
}
const requiredRuleTypes = computed(() => {
  const types = new Set<string>();
  for (const task of reviewPlan.value?.tasks ?? []) {
    if (
      task.ruleType &&
      (task.lane === "EXCEPTION" || task.lane === "AUTO")
    ) {
      types.add(task.ruleType);
    }
  }
  return [...types].sort();
});
const coverageTargets = computed(() => {
  const targets = new Map<
    string,
    {
      label: string;
      scope: Record<string, string | number>;
    }
  >();
  for (const task of reviewPlan.value?.tasks ?? []) {
    if (task.lane !== "EXCEPTION" && task.lane !== "AUTO") continue;
    for (const candidate of task.members ?? []) {
      const context = candidate.scopeContext;
      if (
        !context?.universityId ||
        !context.province ||
        !context.applicationYear ||
        !context.category ||
        !context.batch
      ) {
        continue;
      }
      const scope = {
        province: context.province,
        application_year: context.applicationYear,
        category: context.category,
        batch: context.batch,
        university_id: context.universityId,
      };
      const key = JSON.stringify(scope);
      targets.set(key, {
        label: [
          `${context.applicationYear}年`,
          context.province,
          context.category,
          context.batch,
          context.universityName || `学校 ID ${context.universityId}`,
        ].join(" · "),
        scope,
      });
    }
  }
  return [...targets.entries()]
    .sort((left, right) => left[1].label.localeCompare(right[1].label, "zh-CN"))
    .map(([key, target]) => ({ key, ...target }));
});
const unresolvedCoverageTaskCount = computed(() => {
  let count = 0;
  for (const task of reviewPlan.value?.tasks ?? []) {
    if (task.lane !== "EXCEPTION" && task.lane !== "AUTO") continue;
    if (
      !task.members?.length ||
      task.members.some(
        (candidate) =>
          !candidate.scopeContext?.universityId ||
          !candidate.scopeContext.province ||
          !candidate.scopeContext.applicationYear ||
          !candidate.scopeContext.category ||
          !candidate.scopeContext.batch,
      )
    ) {
      count++;
    }
  }
  return count;
});
const coverageScopeProblem = computed(() => {
  if (!requiredRuleTypes.value.length) return "";
  if (!coverageTargets.value.length) {
    return "无法从审核任务解析出学校范围，不能签署覆盖证明。";
  }
  if (unresolvedCoverageTaskCount.value > 0) {
    return "存在未解析到学校的异常任务，补齐规则范围后才能签署覆盖证明。";
  }
  return "";
});
const blockingReasonSummary = computed(() => {
  const reasons = reviewPlan.value?.readiness.blockingReasons ?? [];
  return reasons.length
    ? reasons.map(blockingReasonLabel).join(" · ")
    : "已满足发布条件";
});
const coverageRuleTypeSummary = computed(() =>
  requiredRuleTypes.value.length
    ? requiredRuleTypes.value.map(ruleTypeLabel).join("、")
    : "无硬规则",
);
const coverageScopeSummary = computed(() => {
  if (coverageScopeProblem.value) return coverageScopeProblem.value;
  return coverageTargets.value.map((target) => target.label).join("；");
});
const coverageScopeText = computed(() =>
  JSON.stringify(
    coverageTargets.value.map((target) => target.scope),
    null,
    2,
  ),
);

onMounted(loadInitial);

async function loadInitial(): Promise<void> {
  await run(async () => {
    session.value = await getAdminSession();
    await refreshBatches();
  });
}

async function refreshBatches(): Promise<void> {
  batches.value = await listAdminBatches(statusFilter.value);
  if (selectedBatch.value) {
    const refreshed = batches.value.find(
      (batch) => batch.batchId === selectedBatch.value?.batchId,
    );
    if (refreshed) {
      selectedBatch.value = refreshed;
    } else {
      selectedBatch.value = null;
      reviewPlan.value = null;
      rules.value = [];
    }
  }
}

async function selectBatch(batch: AdminExtractionBatch): Promise<void> {
  await run(async () => {
    selectedBatch.value = batch;
    reviewPlan.value = await getAdminRuleReviewPlan(batch.batchId);
    selectedTaskIDs.value = [];
    coverageNotes.value = "";
    rules.value = await listAdminRules(batch.releaseId);
  });
}

function scopeLayerTone(status: string): string {
  if (status === "PASSED") return "success";
  if (status === "NEEDS_REVIEW") return "warning";
  return "danger";
}

function scopeSourceTypeLabel(sourceType: string): string {
  return (
    {
      SOURCE_TEXT: "章程原文",
      SEMANTIC_DEFAULT: "语义默认：未限定专业",
      DOCUMENT_METADATA: "文档身份元数据",
      PROVINCE_ADAPTER: "版本化省份适配器",
      ADMISSION_PLAN_BINDING: "当年招生计划绑定",
      MANUAL_REVISION: "人工修订",
    }[sourceType] ?? sourceType
  );
}

function professionalObjectLabel(value: string): string {
  return (
    {
      ALL_CURRENT_PLAN_MAJORS: "全部当年计划专业",
      MAJOR_GROUP: "指定院校专业组",
      SPECIFIC_MAJORS: "指定专业",
      UNRESOLVED: "专业对象待解析",
    }[value] ?? value
  );
}

function scopeVerificationStatusLabel(status?: string): string {
  return (
    {
      VERIFIED: "范围已核验",
      UNVERIFIED: "范围未核验",
      LEGACY_SCOPE_UNVERIFIED: "旧规则范围未核验",
    }[status ?? ""] ?? "范围状态未知"
  );
}

function scopeVerificationStatusTone(status?: string): string {
  return status === "VERIFIED" ? "success" : "warning";
}

function scopeRequiresGovernance(
  verification: AdminRuleScopeVerification,
): boolean {
  return verification.layers.some(
    (layer) =>
      layer.key === "PLAN_BINDING" && layer.status === "NEEDS_REVIEW",
  );
}

function canConfirmScope(
  verification: AdminRuleScopeVerification,
): boolean {
  return (
    canReview.value &&
    !planStale.value &&
    verification.machineStatus === "NEEDS_REVIEW" &&
    verification.conclusion !== "VERIFIED" &&
    (!scopeRequiresGovernance(verification) || canGovernData.value)
  );
}

async function confirmScope(
  verification: AdminRuleScopeVerification,
  conclusion: "VERIFIED" | "REJECTED",
): Promise<void> {
  if (!reviewPlan.value) return;
  const notes = (
    scopeVerificationNotes.value[verification.verificationId] ?? ""
  ).trim();
  if (
    (verification.machineStatus === "NEEDS_REVIEW" ||
      conclusion === "REJECTED") &&
    !notes
  ) {
    notice.value = "请填写范围核验说明后再提交。";
    return;
  }
  await run(async () => {
    reviewPlan.value = await confirmAdminRuleScopeVerification({
      planId: reviewPlan.value!.planId,
      verificationId: verification.verificationId,
      expectedRevision: reviewPlan.value!.revision,
      expectedPlanSha256: reviewPlan.value!.planSha256,
      conclusion,
      notes,
      idempotencyKey: newKey("scope-verification"),
    });
    scopeVerificationNotes.value[verification.verificationId] = "";
    notice.value =
      conclusion === "VERIFIED"
        ? "规则范围核验已完成。"
        : "规则范围核验已标记为不通过。";
  });
}

async function prepareReview(): Promise<void> {
  if (!selectedBatch.value) return;
  await run(async () => {
    reviewPlan.value = await prepareAdminRuleReview(
      selectedBatch.value!.batchId,
      "auto-review-shadow-v1",
      newKey("prepare-review"),
    );
    selectedTaskIDs.value = [];
    notice.value = "审核计划已生成。";
  });
}

function taskMembers(task: AdminRuleReviewTask): AdminExtractionCandidate[] {
  return task.members ?? [];
}

function evidenceSegments(candidateId: string): RuleEvidenceSegment[] {
  return evidenceSegmentsByCandidate.value.get(candidateId) ?? [];
}

function hasHighlightedEvidence(candidateId: string): boolean {
  return evidenceSegments(candidateId).some((segment) => segment.highlighted);
}

function explanationFor(candidateId: string): RuleExplanation | null {
  return explanationsByCandidate.value.get(candidateId) ?? null;
}

function auditFindingKind(candidate: AdminExtractionCandidate): string {
  const match = candidate.compileReason.match(
    /^OMISSION_AUDIT_([A-Z_]+):\s*(.*?)(?:\s*\|\s*原文：|$)/,
  );
  return match?.[1] ?? "";
}

function auditFindingReason(candidate: AdminExtractionCandidate): string {
  const match = candidate.compileReason.match(
    /^OMISSION_AUDIT_[A-Z_]+:\s*(.*?)(?:\s*\|\s*原文：|$)/,
  );
  return match?.[1] ?? candidate.compileReason;
}

function auditFindingQuote(candidate: AdminExtractionCandidate): string {
  const marker = " | 原文：";
  const index = candidate.compileReason.indexOf(marker);
  return index >= 0
    ? candidate.compileReason.slice(index + marker.length)
    : "";
}

function auditFindingKindLabel(kind: string): string {
  return (
    {
      MISSING_REQUIREMENT: "疑似漏抽硬要求",
      WRONG_SCOPE: "适用范围可能错误",
      WRONG_FIELD: "画像字段可能错误",
      AMBIGUOUS_MAPPING: "招生计划映射歧义",
      UNSUPPORTED_FACT: "缺少可执行画像字段",
    }[kind] ?? "待人工复查"
  );
}

function isDataGovernanceAuditTask(task: AdminRuleReviewTask): boolean {
  return task.riskReason === "OMISSION_AUDIT_DATA_GOVERNANCE";
}

function bindingClusterDraft(cluster: AdminBindingExceptionCluster) {
  if (!bindingClusterDrafts.value[cluster.clusterId]) {
    bindingClusterDrafts.value[cluster.clusterId] = {
      resolutionKind:
        cluster.kind === "MISSING_MAJOR" ||
        cluster.kind === "AMBIGUOUS_MAJOR"
          ? "ALIAS_TO_MAJOR"
          : "MANUAL_REVIEW_REQUIRED",
      targetMajorName: "",
      reason: "",
    };
  }
  return bindingClusterDrafts.value[cluster.clusterId];
}

function applyBindingSuggestion(cluster: AdminBindingExceptionCluster): void {
  const draft = bindingClusterDraft(cluster);
  draft.resolutionKind = "ALIAS_TO_MAJOR";
  draft.targetMajorName = cluster.suggestedTargetMajorName;
}

function bindingClusterKindLabel(kind: string): string {
  return (
    {
      MISSING_MAJOR: "专业在计划中缺失",
      AMBIGUOUS_MAJOR: "专业映射歧义",
      UNKNOWN_CATEGORY: "科类无法识别",
      UNKNOWN_BATCH: "批次无法识别",
    }[kind] ?? kind
  );
}

function bindingClusterStatusLabel(status: string): string {
  return (
    {
      OPEN: "待处置",
      RESOLVED: "已处置",
      DISMISSED: "已转人工复核",
    }[status] ?? status
  );
}

async function submitBindingClusterResolution(
  cluster: AdminBindingExceptionCluster,
): Promise<void> {
  const draft = bindingClusterDraft(cluster);
  if (!draft.reason.trim()) {
    notice.value = "请填写异常簇处置理由。";
    return;
  }
  if (
    draft.resolutionKind === "ALIAS_TO_MAJOR" &&
    !draft.targetMajorName.trim()
  ) {
    notice.value = "请填写规范专业名称。";
    return;
  }
  await run(async () => {
    const resolved = await resolveAdminBindingExceptionCluster({
      clusterId: cluster.clusterId,
      resolutionKind: draft.resolutionKind,
      targetMajorName:
        draft.resolutionKind === "ALIAS_TO_MAJOR"
          ? draft.targetMajorName.trim()
          : "",
      reason: draft.reason.trim(),
      idempotencyKey: newKey("resolve-binding-exception"),
    });
    if (reviewPlan.value) {
      reviewPlan.value = {
        ...reviewPlan.value,
        bindingExceptionClusters:
          reviewPlan.value.bindingExceptionClusters.map((item) =>
            item.clusterId === resolved.clusterId ? resolved : item,
          ),
      };
    }
    notice.value =
      resolved.resolutionKind === "ALIAS_TO_MAJOR"
        ? "异常簇别名结论已保存，将在后续重新抽取或绑定时生效。"
        : "异常簇处置已保存。";
  });
}

function auditDispositionLabel(disposition?: string): string {
  return (
    {
      NO_RULE_REQUIRED: "已确认无需规则",
      COVERED_BY_RULE: "已由现有规则覆盖",
      RULE_CREATED: "已补充规则",
      DATA_HANDLED: "数据问题已处理",
    }[disposition ?? ""] ?? "待处置"
  );
}

function ruleCandidateOptionLabel(candidate: AdminExtractionCandidate): string {
  try {
    const rule = JSON.parse(candidate.normalizedRuleJson) as Record<
      string,
      unknown
    >;
    return `${ruleTypeLabel(String(rule.rule_type ?? ""))} · ${
      String(rule.rule_key ?? "") || shortID(candidate.candidateId)
    }`;
  } catch {
    return `规则候选 ${shortID(candidate.candidateId)}`;
  }
}

function auditRuleDraft(candidate: AdminExtractionCandidate): Record<
  string,
  unknown
> {
  const context = candidate.scopeContext;
  return {
    rule_key: `audit_rule_${shortID(candidate.candidateId, 12)}`,
    rule_type: "OTHER_HARD",
    scope: {
      province: context?.province ?? "",
      application_year: context?.applicationYear ?? 0,
      category: context?.category ?? "",
      batch: context?.batch ?? "本科批",
      university_id: context?.universityId ?? 0,
      major_group: context?.majorGroup ?? "",
      major_code: context?.majorCode ?? "",
    },
    required_profile_fields: [],
    expression: {
      op: "PRESENT",
      field: "",
    },
    reason_code: "AUDIT_MANUAL_RULE",
  };
}

function mappingSummary(
  candidate: AdminExtractionCandidate,
): RuleMappingSummary | null {
  if (!candidate.mappingSummaryJson) return null;
  try {
    const value = JSON.parse(candidate.mappingSummaryJson) as Record<
      string,
      unknown
    >;
    return {
      status: String(value.status ?? ""),
      sourceMajorCount: Number(value.source_major_count ?? 0),
      matchedMajorCodes: Array.isArray(value.matched_major_codes)
        ? value.matched_major_codes.map(String)
        : [],
      missingMajorNames: Array.isArray(value.missing_major_names)
        ? value.missing_major_names.map(String)
        : [],
      ambiguousMajorNames: Array.isArray(value.ambiguous_major_names)
        ? value.ambiguous_major_names.map(String)
        : [],
      missingReason: String(value.missing_reason ?? ""),
      ambiguousReason: String(value.ambiguous_reason ?? ""),
      adapterVersion: String(value.adapter_version ?? ""),
      adapterSha256: String(value.adapter_sha256 ?? ""),
      exceptionClusters: Array.isArray(value.exception_clusters)
        ? value.exception_clusters.map((item) => {
            const cluster = (item ?? {}) as Record<string, unknown>;
            return {
              clusterId: String(cluster.cluster_id ?? ""),
              kind: String(cluster.kind ?? ""),
              sourceMajorName: String(cluster.source_major_name ?? ""),
            };
          })
        : [],
    };
  } catch {
    return null;
  }
}

function toggleTask(taskID: string, selected: boolean): void {
  const next = new Set(selectedTaskIDs.value);
  if (selected) {
    next.add(taskID);
  } else {
    next.delete(taskID);
  }
  selectedTaskIDs.value = [...next];
}

function onTaskSelect(taskID: string, event: Event): void {
  const target = event.target as HTMLInputElement | null;
  toggleTask(taskID, target?.checked ?? false);
}

function isTaskSelected(taskID: string): boolean {
  return selectedTaskIDs.value.includes(taskID);
}

async function submitSelected(
  decision: "APPROVED" | "REJECTED",
): Promise<void> {
  if (!reviewPlan.value) return;
  if (planStale.value) {
    notice.value = "审核计划已过期，请重新生成审核计划。";
    return;
  }
  const decisions = reviewPlan.value.tasks
    .filter(
      (task) =>
        task.status === "PENDING" && isTaskSelected(task.taskId),
    )
    .map((task) => ({
      taskId: task.taskId,
      decision,
      reason: decision === "REJECTED" ? "审核员拒绝该任务" : "",
    }));
  if (!decisions.length) {
    notice.value = "请先选择待审核任务。";
    return;
  }
  await run(async () => {
    reviewPlan.value = await submitAdminRuleReview({
      planId: reviewPlan.value!.planId,
      expectedRevision: reviewPlan.value!.revision,
      expectedPlanSha256: reviewPlan.value!.planSha256,
      decisions,
      idempotencyKey: newKey(`task-${decision.toLowerCase()}`),
    });
    selectedTaskIDs.value = [];
    notice.value =
      decision === "APPROVED" ? "所选任务已批准。" : "所选任务已拒绝。";
    if (selectedBatch.value) {
      rules.value = await listAdminRules(selectedBatch.value.releaseId);
    }
  });
}

function openCandidateRevision(candidate: AdminExtractionCandidate): void {
  if (!candidate.normalizedRuleJson) {
    notice.value = "当前候选没有可修订的规则 JSON。";
    return;
  }
  revisionCandidate.value = candidate;
  revisionRuleJSON.value = prettyJSON(candidate.normalizedRuleJson);
  revisionReason.value = "";
  revisionError.value = "";
}

function openAuditRuleRevision(candidate: AdminExtractionCandidate): void {
  revisionCandidate.value = candidate;
  revisionRuleJSON.value = JSON.stringify(auditRuleDraft(candidate), null, 2);
  revisionReason.value = "";
  revisionError.value = "";
}

function closeCandidateRevision(): void {
  if (busy.value) return;
  revisionCandidate.value = null;
  revisionRuleJSON.value = "";
  revisionReason.value = "";
  revisionError.value = "";
}

async function submitCandidateRevision(): Promise<void> {
  const candidate = revisionCandidate.value;
  if (!candidate) return;
  let normalizedRule: Record<string, unknown>;
  try {
    const parsed = JSON.parse(revisionRuleJSON.value) as unknown;
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
      throw new Error("规则 JSON 必须是对象。");
    }
    normalizedRule = parsed as Record<string, unknown>;
  } catch (cause) {
    revisionError.value =
      cause instanceof Error ? cause.message : "规则 JSON 无法解析。";
    return;
  }
  if (!revisionReason.value.trim()) {
    revisionError.value = "请填写修订原因。";
    return;
  }
  await run(async () => {
    try {
      const revision = await reviseAdminCandidate({
        candidateId: candidate.candidateId,
        normalizedRule,
        reason: revisionReason.value.trim(),
        idempotencyKey: newKey("revise-candidate"),
      });
      revisionCandidate.value = null;
      revisionRuleJSON.value = "";
      revisionReason.value = "";
      revisionError.value = "";
      selectedTaskIDs.value = [];
      if (selectedBatch.value) {
        reviewPlan.value = await getAdminRuleReviewPlan(
          selectedBatch.value.batchId,
        );
      }
      notice.value = revision.reviewPlanStale
        ? "候选修订已保存，原审核计划已过期，请重新生成审核计划。"
        : "候选修订已保存。";
      await refreshBatches();
    } catch (cause) {
      revisionError.value =
        cause instanceof Error ? cause.message : String(cause);
    }
  });
}

function stageAuditDisposition(
  candidate: AdminExtractionCandidate,
  disposition: "NO_RULE_REQUIRED" | "COVERED_BY_RULE" | "DATA_HANDLED",
): void {
  const next = { ...auditStagedDispositions.value };
  if (next[candidate.candidateId] === disposition) {
    delete next[candidate.candidateId];
  } else {
    next[candidate.candidateId] = disposition;
  }
  auditStagedDispositions.value = next;
}

function stageAuditTaskDisposition(
  task: AdminRuleReviewTask,
  disposition: "NO_RULE_REQUIRED" | "COVERED_BY_RULE",
): void {
  if (isDataGovernanceAuditTask(task)) return;
  const reason = (auditTaskReasons.value[task.taskId] ?? "").trim();
  if (!reason) {
    notice.value = "请先填写本组统一处置说明。";
    return;
  }
  const coveredCandidateId =
    auditTaskCoveredCandidateIDs.value[task.taskId] ?? "";
  if (disposition === "COVERED_BY_RULE" && !coveredCandidateId) {
    notice.value = "请选择本组发现对应的已有规则。";
    return;
  }
  const next = { ...auditStagedDispositions.value };
  const nextReasons = { ...auditResolutionReasons.value };
  const nextCovered = { ...auditCoveredCandidateIDs.value };
  for (const candidate of taskMembers(task)) {
    if (candidate.auditDisposition) continue;
    next[candidate.candidateId] = disposition;
    nextReasons[candidate.candidateId] = reason;
    if (disposition === "COVERED_BY_RULE") {
      nextCovered[candidate.candidateId] = coveredCandidateId;
    } else {
      delete nextCovered[candidate.candidateId];
    }
  }
  auditStagedDispositions.value = next;
  auditResolutionReasons.value = nextReasons;
  auditCoveredCandidateIDs.value = nextCovered;
}

async function submitStagedAuditDispositions(): Promise<void> {
  if (!reviewPlan.value) return;
  if (planStale.value) {
    notice.value = "审核计划已过期，请重新生成审核计划。";
    return;
  }
  if (incompleteStagedAuditCount.value > 0) {
    notice.value = `还有 ${incompleteStagedAuditCount.value} 条已标记的审计发现缺少处置说明或覆盖规则，请补全后再提交。`;
    return;
  }
  const dispositions = stagedAuditDispositions.value;
  if (!dispositions.length) {
    notice.value = "请先为审计发现标记处置并填写说明。";
    return;
  }
  await run(async () => {
    reviewPlan.value = await submitAdminRuleReview({
      planId: reviewPlan.value!.planId,
      expectedRevision: reviewPlan.value!.revision,
      expectedPlanSha256: reviewPlan.value!.planSha256,
      decisions: [],
      auditDispositions: dispositions,
      idempotencyKey: newKey("audit-disposition-batch"),
    });
    const submitted = dispositions.length;
    auditStagedDispositions.value = {};
    auditResolutionReasons.value = {};
    auditCoveredCandidateIDs.value = {};
    auditTaskReasons.value = {};
    auditTaskCoveredCandidateIDs.value = {};
    await refreshBatches();
    notice.value = `已批量提交 ${submitted} 条审计处置。当前计划仍可继续审核，剩余未处置审计发现 ${reviewPlan.value?.auditUnresolvedCount ?? 0} 条。`;
  });
}

function openCoverageConfirm(): void {
  if (!reviewPlan.value) return;
  if (!requiredRuleTypes.value.length) {
    notice.value = "当前计划没有需要签署覆盖的硬规则类型。";
    return;
  }
  if (coverageScopeProblem.value) {
    notice.value = coverageScopeProblem.value;
    return;
  }
  if (!coverageNotes.value.trim()) {
    notice.value = "请填写覆盖审核说明。";
    return;
  }
  coverageDialogMessage.value = "";
  coverageDialogState.value = "confirm";
}

function closeCoverageDialog(): void {
  if (busy.value) return;
  coverageDialogState.value = "closed";
}

async function confirmCoverageSignoff(): Promise<void> {
  if (!reviewPlan.value || coverageDialogState.value !== "confirm") return;
  await run(async () => {
    try {
      reviewPlan.value = await submitAdminRuleReview({
        planId: reviewPlan.value!.planId,
        expectedRevision: reviewPlan.value!.revision,
        expectedPlanSha256: reviewPlan.value!.planSha256,
        decisions: [],
        signoffs: requiredRuleTypes.value.flatMap((ruleType) =>
          coverageTargets.value.map((target) => ({
            ruleType,
            scopeJson: JSON.stringify(target.scope),
            notes: coverageNotes.value,
          })),
        ),
        idempotencyKey: newKey("coverage-signoff"),
      });
      coverageDialogMessage.value =
        "覆盖证明已保存，审核计划已进入可发布状态。";
      coverageDialogState.value = "success";
      notice.value = "覆盖证明已签署。";
    } catch (cause) {
      coverageDialogMessage.value =
        cause instanceof Error ? cause.message : String(cause);
      coverageDialogState.value = "error";
    }
  });
}

function openPublishConfirm(): void {
  if (!reviewPlan.value) return;
  publishDialogMessage.value = "";
  if (!canPublish.value) {
    publishDialogMessage.value =
      "当前账号没有规则发布权限，请使用 RULE_PUBLISHER 账号完成发布。";
    publishDialogState.value = "error";
    return;
  }
  if (!reviewPlan.value.readiness.ready) {
    publishDialogMessage.value =
      "审核计划尚未满足发布条件，请先处理全部审核任务并签署覆盖证明。";
    publishDialogState.value = "error";
    return;
  }
  publishDialogState.value = "confirm";
}

function closePublishDialog(): void {
  if (busy.value) return;
  publishDialogState.value = "closed";
  publishDialogMessage.value = "";
}

async function confirmPublish(): Promise<void> {
  if (!reviewPlan.value || publishDialogState.value !== "confirm") return;
  await run(async () => {
    try {
      reviewPlan.value = await publishAdminRuleReview({
        planId: reviewPlan.value!.planId,
        idempotencyKey: newKey("publish-review"),
      });
      notice.value = "审核计划已发布，规则已进入在线资格判断链路。";
      publishDialogMessage.value =
        "审核计划已发布。规则版本和对应 release 已生效，相关规则不能再作为草稿修改。";
      publishDialogState.value = "success";
      if (selectedBatch.value) {
        rules.value = await listAdminRules(selectedBatch.value.releaseId);
      }
      await refreshBatches();
    } catch (cause) {
      publishDialogMessage.value =
        cause instanceof Error ? cause.message : String(cause);
      publishDialogState.value = "error";
    }
  });
}

async function transitionRule(
  rule: AdminRuleVersion,
  target: "REVIEWED" | "PUBLISHED" | "REVOKED",
): Promise<void> {
  if (!selectedBatch.value) return;
  await run(async () => {
    await transitionAdminRule({
      ruleId: rule.ruleId,
      version: rule.version,
      target,
      releaseId: selectedBatch.value!.releaseId,
      reason: revokeReasons.value[`${rule.ruleId}:${rule.version}`] ?? "",
      idempotencyKey: newKey(`rule-${target.toLowerCase()}`),
    });
    notice.value = `规则 ${rule.ruleId} 已执行 ${target}。`;
    rules.value = await listAdminRules(selectedBatch.value!.releaseId);
  });
}

async function run(
  action: () => Promise<void>,
  title = "操作失败",
): Promise<void> {
  if (busy.value) return;
  busy.value = true;
  notice.value = "";
  try {
    await action();
  } catch (cause) {
    authRequired.value =
      cause instanceof GatewayError && cause.status === 401;
    showOperationError(cause, title);
  } finally {
    busy.value = false;
  }
}

function newKey(prefix: string): string {
  return `${prefix}-${crypto.randomUUID()}`;
}

function prettyJSON(value: string): string {
  if (!value) return "—";
  try {
    return JSON.stringify(JSON.parse(value), null, 2);
  } catch {
    return value;
  }
}

function formatTime(value?: string): string {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? value
    : date.toLocaleString("zh-CN", {
        month: "numeric",
        day: "numeric",
        hour: "2-digit",
        minute: "2-digit",
        hour12: false,
      });
}

function shortID(value: string, length = 8): string {
  if (!value) return "—";
  return value.length > length ? value.slice(0, length) : value;
}

function batchTitle(batch: AdminExtractionBatch): string {
  const schools = batch.schoolNames ?? [];
  const years = batch.applicationYears ?? [];
  const schoolLabel =
    schools.length === 0
      ? "招生章程"
      : schools.length <= 2
        ? schools.join("、")
        : `${schools[0]}等${schools.length}所院校`;
  const yearLabel = years.length ? `${years.join("、")}年` : "";
  return `${schoolLabel}${yearLabel ? ` · ${yearLabel}` : ""}${
    schools.length ? "章程规则审核" : "规则审核"
  }`;
}

function batchSubtitle(batch: AdminExtractionBatch): string {
  return `${formatTime(batch.createdAt)} · 批次 ${shortID(batch.batchId)}`;
}

function batchStatusNotice(
  message?: string,
): { message: string; technical: string } | null {
  if (!message) return null;
  const omissionAudit = message.match(
    /^OMISSION_AUDIT_INCOMPLETE:\s*(\d+)\s+findings,\s*(\d+)\s+unknown chunks/i,
  );
  if (omissionAudit) {
    const findings = Number(omissionAudit[1]);
    const unknownChunks = Number(omissionAudit[2]);
    return {
      message: [
        `遗漏审计未通过：发现 ${findings} 项待复核内容`,
        unknownChunks > 0 ? `，另有 ${unknownChunks} 个文本块状态未知` : "",
        "。这不是规则抽取失败；请先处理下方“遗漏审计发现”，再发布规则。",
      ].join(""),
      technical: message,
    };
  }
  if (message.startsWith("EXTRACTION_ABORTED:")) {
    return {
      message:
        "章程抽取未完成。请查看技术信息或重试失败抽取；已完成的历史批次不会被覆盖。",
      technical: message,
    };
  }
  return {
    message: "章程抽取或审核流程未完成，请查看技术信息后重试。",
    technical: message,
  };
}

function effectiveBatchStatus(batch: AdminExtractionBatch): string {
  return batch.reviewPlanStatus || batch.status;
}

function sourceSectionLabel(candidate: AdminExtractionCandidate): string {
  return candidate.sourceSection || "原文片段";
}

function ruleTypeLabel(ruleType: string): string {
  return (
    {
      SUBJECT_REQUIREMENT: "选科要求",
      SINGLE_SUBJECT_MIN: "单科最低分",
      PHYSICAL_RESTRICTION: "体检限制",
      GENDER_RESTRICTION: "性别限制",
      BATCH_RESTRICTION: "批次限制",
      TUITION_LIMIT: "学费限制",
      OTHER_HARD: "其他硬性要求",
    }[ruleType] ?? (ruleType ? "其他规则" : "非硬规则")
  );
}

function riskReasonLabel(reason: string): string {
  if (reason.startsWith("COMPILE_")) return "规则结构需要人工复核";
  return (
    {
      OMISSION_AUDIT_FINDINGS: "遗漏审计发现，不计入规则审核",
      OMISSION_AUDIT_RULE_REVIEW: "需要规则审核员判断",
      OMISSION_AUDIT_DATA_GOVERNANCE:
        "需要数据治理，规则审核员不能代替关闭",
      AUTO_REVIEW_DISABLED: "自动审核未开放，需要人工判断",
      QUALITY_SAMPLE: "质量抽样",
      NOT_A_HARD_REQUIREMENT: "非硬性资格要求",
      NORMALIZED_RULE_INVALID: "规则结构无效",
      NORMALIZED_RULE_INCOMPLETE: "规则信息不完整",
      NORMALIZED_RULE_MISSING: "未形成结构化规则",
    }[reason] ?? "需要人工核对"
  );
}

function compileStatusLabel(status: string): string {
  return (
    {
      VALID: "结构校验通过",
      NEEDS_REVIEW: "结构需要人工复核",
      INVALID: "规则结构无效",
      PENDING: "等待结构校验",
    }[status] ?? "校验状态未知"
  );
}

function blockingReasonLabel(reason: string): string {
  return (
    {
      REVIEW_TASKS_PENDING: "仍有审核任务未处理",
      COVERAGE_NOT_ATTESTED: "尚未签署覆盖证明",
      QUALITY_SAMPLE_FAILED: "质量抽样未通过",
      OMISSION_AUDIT_INCOMPLETE: "遗漏审计仍有未解决发现",
      SCOPE_VERIFICATION_MISSING: "存在规则尚未建立范围核验",
      SCOPE_VERIFICATION_BLOCKED: "存在范围阻断项",
      SCOPE_VERIFICATION_PENDING: "仍有规则范围未完成核验",
      SCOPE_VERIFICATION_REJECTED: "存在范围核验不通过的规则",
    }[reason] ?? "存在其他发布阻断项"
  );
}

function stateLabel(state: string): string {
  return (
    {
      EXTRACTING: "抽取中",
      MACHINE_ASSESSING: "机器评估中",
      REVIEW_READY: "待审核",
      REVIEWING: "审核中",
      IMPORTED: "已导入",
      FAILED: "失败",
      PREPARED: "待审核",
      IN_REVIEW: "审核中",
      QUALITY_BLOCKED: "质量阻断",
      PASSED: "审核通过",
      BLOCKED: "发布阻断",
      READY_TO_PUBLISH: "可发布",
      STALE: "计划过期",
      PENDING: "待审核",
      APPROVED: "已批准",
      REJECTED: "已拒绝",
      EXCLUDED: "不需人工审核",
      AUTO_APPROVED: "自动审核通过",
      DRAFT: "草稿",
      REVIEWED: "已审核",
      PUBLISHED: "已发布",
      REVOKED: "已撤销",
      INFORMATIONAL: "未发现硬性要求",
      AUDIT: "遗漏审计发现",
      AUTO: "自动判断",
      EXCEPTION: "需人工判断",
      SAMPLE: "抽查复核",
    }[state] ?? "未知状态"
  );
}
</script>

<template>
  <main class="admin-shell rules-admin-shell">
    <AdminHeader
      active="rules"
      :session="session"
    />

    <p v-if="authRequired" class="admin-alert error">
      <a href="/admin/login.html?return=/admin/rules.html">登录后继续</a>
    </p>
    <p v-if="notice" class="admin-alert success">{{ notice }}</p>

    <section class="admin-page-heading">
      <div>
        <span class="admin-page-kicker">规则治理</span>
        <h1>规则审核工作台</h1>
        <p>
          从抽取批次进入审核计划，逐项处理风险规则、遗漏审计和发布阻断条件。
        </p>
      </div>
      <button
        type="button"
        class="admin-page-primary"
        :disabled="busy"
        @click="run(refreshBatches, '刷新抽取批次失败')"
      >
        刷新审核队列
      </button>
    </section>

    <section class="admin-metric-grid" aria-label="审核概览">
      <article class="admin-metric-card">
        <span>当前队列</span>
        <strong>{{ batches.length }}</strong>
        <small>符合当前筛选条件</small>
      </article>
      <article class="admin-metric-card accent">
        <span>待审核批次</span>
        <strong>{{ reviewReadyBatchCount }}</strong>
        <small>已完成规则抽取</small>
      </article>
      <article class="admin-metric-card">
        <span>抽取中</span>
        <strong>{{ extractingBatchCount }}</strong>
        <small>后台任务处理中</small>
      </article>
      <article
        class="admin-metric-card"
        :class="{ attention: failedBatchCount > 0 }"
      >
        <span>异常 / 当前例外</span>
        <strong>{{ failedBatchCount }} / {{ selectedExceptionCount }}</strong>
        <small>失败批次 / 当前计划人工任务</small>
      </article>
    </section>

    <section class="admin-workbench-toolbar">
      <div>
        <span class="admin-section-kicker">审核队列</span>
        <h2>抽取批次</h2>
      </div>
      <div class="admin-toolbar-actions">
        <label>
          批次状态
          <select v-model="statusFilter" @change="run(refreshBatches, '刷新抽取批次失败')">
            <option value="">全部</option>
            <option value="EXTRACTING">抽取中</option>
            <option value="REVIEW_READY">待审核</option>
            <option value="FAILED">失败</option>
          </select>
        </label>
        <button type="button" class="secondary" :disabled="busy" @click="run(refreshBatches, '刷新抽取批次失败')">
          刷新
        </button>
      </div>
    </section>

    <div class="admin-layout">
      <aside class="admin-batches admin-queue-panel">
        <input
          v-model="batchQuery"
          class="admin-search-input"
          type="search"
          placeholder="搜索学校、年份或批次 ID"
          aria-label="搜索抽取批次"
        />
        <button
          v-for="batch in filteredBatches"
          :key="batch.batchId"
          type="button"
          class="batch-card"
          :class="{ active: selectedBatch?.batchId === batch.batchId }"
          @click="selectBatch(batch)"
        >
          <span class="batch-state">
            {{ stateLabel(effectiveBatchStatus(batch)) }}
          </span>
          <strong>{{ batchTitle(batch) }}</strong>
          <small>{{ batchSubtitle(batch) }}</small>
          <div class="batch-counts">
            <span>候选 {{ batch.candidateCount }}</span>
            <span>待审 {{ batch.pendingCount }}</span>
            <span>已批 {{ batch.approvedCount }}</span>
          </div>
        </button>
        <div v-if="!batches.length" class="admin-empty-state compact">
          <span class="admin-empty-icon">审</span>
          <strong>暂无可审核批次</strong>
          <p>先导入招生章程并启动规则抽取，完成后批次会进入这里。</p>
          <a href="/admin/materials.html">前往材料管理</a>
        </div>
        <div v-else-if="!filteredBatches.length" class="admin-empty-state compact">
          <strong>没有匹配的批次</strong>
          <p>换一个学校、年份、批次 ID 或状态关键词试试。</p>
        </div>
      </aside>

      <section v-if="selectedBatch" class="admin-content">
        <article class="admin-panel batch-overview-panel">
          <div class="panel-heading">
            <div>
              <span class="panel-kicker">招生章程规则审核</span>
              <h2>{{ batchTitle(selectedBatch) }}</h2>
              <p>
                {{ selectedBatch.modelId }} · 候选
                {{ selectedBatch.candidateCount }} 条 · 待审
                {{ selectedBatch.pendingCount }} 条
              </p>
            </div>
            <span class="admin-chip">
              {{ stateLabel(effectiveBatchStatus(selectedBatch)) }}
            </span>
          </div>
          <p
            v-if="batchStatusNotice(selectedBatch.errorMessage)"
            class="admin-alert error batch-status-notice"
          >
            {{ batchStatusNotice(selectedBatch.errorMessage)?.message }}
          </p>
          <details class="technical-details">
            <summary>查看批次技术信息</summary>
            <dl class="admin-meta">
              <div><dt>Release ID</dt><dd>{{ selectedBatch.releaseId }}</dd></div>
              <div><dt>Batch ID</dt><dd>{{ selectedBatch.batchId }}</dd></div>
              <div><dt>Prompt</dt><dd>{{ selectedBatch.promptTemplateKey }}@{{ selectedBatch.promptTemplateVersion }}</dd></div>
              <div><dt>Schema</dt><dd>{{ selectedBatch.responseSchemaKey }}@{{ selectedBatch.responseSchemaVersion }}</dd></div>
              <div class="wide"><dt>材料快照 SHA-256</dt><dd>{{ selectedBatch.sourceSnapshotSha256 }}</dd></div>
              <div v-if="batchStatusNotice(selectedBatch.errorMessage)" class="wide">
                <dt>批次技术原因</dt>
                <dd class="batch-error-code">
                  {{ batchStatusNotice(selectedBatch.errorMessage)?.technical }}
                </dd>
              </div>
            </dl>
          </details>
        </article>

        <section class="admin-workflow-strip" aria-label="审核流程">
          <article class="complete">
            <span>1</span>
            <div>
              <strong>材料来源</strong>
              <small>批次与抽取结果已就绪</small>
            </div>
          </article>
          <article :class="{ complete: reviewPlan && !planStale, current: !reviewPlan || planStale }">
            <span>2</span>
            <div>
              <strong>审核计划</strong>
              <small>{{ reviewPlan && !planStale ? "计划已生成" : "待生成或需刷新" }}</small>
            </div>
          </article>
          <article
            :class="{
              complete: reviewPlan && reviewRemainingCount === 0,
              current: reviewPlan && reviewRemainingCount > 0,
            }"
          >
            <span>3</span>
            <div>
              <strong>人工审核</strong>
              <small>
                {{
                  reviewPlan
                    ? `还剩 ${reviewRemainingCount} 项`
                    : "等待审核计划"
                }}
              </small>
            </div>
          </article>
          <article
            :class="{
              complete: reviewPlan?.status === 'PUBLISHED',
              current:
                reviewPlan?.readiness.ready &&
                reviewPlan?.status !== 'PUBLISHED',
            }"
          >
            <span>4</span>
            <div>
              <strong>覆盖与发布</strong>
              <small>
                {{
                  reviewPlan?.status === "PUBLISHED"
                    ? "规则已发布"
                    : reviewPlan?.readiness.ready
                      ? "已满足发布条件"
                      : "等待审核门禁"
                }}
              </small>
            </div>
          </article>
        </section>

        <article class="admin-panel">
          <div class="panel-heading">
            <div>
              <h2>审核计划</h2>
              <p v-if="reviewPlan">
                共 {{ reviewPlan.tasks.length }} 个任务：规则待审
                {{ rulePendingTasks.length }} 个，遗漏审计
                {{ auditFindingCount }} 条，规则待处置
                {{ unresolvedAuditFindings.length }} 条
                <template v-if="reviewPlan.bindingExceptionClusterCount">
                  ，{{ reviewPlan.bindingExceptionClusterCount }} 个绑定异常簇
                </template>
                <template v-if="auditTasks.length">
                  （{{ auditTasks.length }} 组）
                </template>
                <template v-if="dataGovernanceFindingCount">
                  ，其中 {{ dataGovernanceFindingCount }} 条需数据治理
                </template>
              </p>
            </div>
            <button
              v-if="(!reviewPlan || planStale) && canReview"
              type="button"
              :disabled="busy"
              @click="prepareReview"
            >
              {{ planStale ? "重新生成审核计划" : "生成审核计划" }}
            </button>
            <button
              v-else-if="
                reviewPlan &&
                reviewPlan.reviewPolicyVersion !== 'auto-review-shadow-v1' &&
                canReview
              "
              type="button"
              class="secondary"
              :disabled="busy"
              @click="prepareReview"
            >
              应用最新审核策略
            </button>
          </div>
          <p v-if="!reviewPlan" class="admin-empty">
            当前批次尚未生成审核计划。
          </p>
          <template v-else>
            <p v-if="planStale" class="admin-alert error">
              审核计划已过期。候选集合已变化，请重新生成审核计划后再批准、签字或发布。
            </p>
            <div class="review-metrics">
              <div><strong>{{ reviewPlan.candidateCount }}</strong><span>抽取条款</span></div>
              <div>
                <strong>{{ reviewPlan.informationalCount }}</strong>
                <span>未发现硬性要求</span>
              </div>
              <div>
                <strong>{{ reviewPlan.exceptionCount }}</strong>
                <span>需人工判断</span>
              </div>
              <div>
                <strong>{{ scopeVerificationRemaining }}</strong>
                <span>范围需独立核验</span>
              </div>
              <div><strong>{{ reviewPlan.sampleCount }}</strong><span>抽查复核</span></div>
            </div>
            <p v-if="reviewPlan.autoReviewEnabled" class="review-metrics-note">
              系统初审通过的规则仍需质量抽查和覆盖签字，审核员继续承担发布责任。
            </p>
            <details
              v-else-if="reviewPlan.autoReviewShadowEnabled"
              class="technical-details compact-details"
            >
              <summary>查看自动审核影子统计</summary>
              <p class="review-metrics-note">
                本批次有 {{ reviewPlan.autoEligibleCount }} 条结构上符合条件的影子候选；
                影子模式不会自动批准，当前仍由审核员完成规则判断。
              </p>
            </details>
            <p v-else class="review-metrics-note">
              当前为全量人工审核，所有硬性规则都需要人工判断。
            </p>
            <div class="readiness-card" :class="{ ready: reviewPlan.readiness.ready }">
              <strong>{{ stateLabel(reviewPlan.readiness.status) }}</strong>
              <span v-if="reviewPlan.readiness.ready">已满足发布就绪度</span>
              <span v-else>{{ blockingReasonSummary }}</span>
              <small>审核计划修订 {{ reviewPlan.revision }}</small>
            </div>
            <details class="technical-details compact-details">
              <summary>查看审核计划技术信息</summary>
              <dl class="admin-meta">
                <div><dt>Plan ID</dt><dd>{{ reviewPlan.planId }}</dd></div>
                <div><dt>Plan SHA-256</dt><dd>{{ reviewPlan.planSha256 }}</dd></div>
                <div><dt>审核政策</dt><dd>{{ reviewPlan.reviewPolicyVersion }}</dd></div>
                <div><dt>来源快照</dt><dd>{{ reviewPlan.sourceSnapshotSha256 }}</dd></div>
              </dl>
            </details>
            <div class="review-actions">
              <button
                type="button"
                :disabled="
                  busy ||
                  !canReview ||
                  planStale ||
                  !selectedTaskIDs.length
                "
                @click="submitSelected('APPROVED')"
              >
                批准所选
              </button>
              <button
                type="button"
                class="secondary"
                :disabled="busy || !canReview || planStale || !selectedTaskIDs.length"
                @click="submitSelected('REJECTED')"
              >
                拒绝所选
              </button>
              <span>
                已选 {{ selectedTaskIDs.length }} / 规则待审
                {{ rulePendingTasks.length }}
              </span>
              <button
                v-if="reviewPlan.readiness.ready && reviewPlan.status !== 'PUBLISHED'"
                type="button"
                class="danger"
                :disabled="busy || planStale"
                @click="openPublishConfirm"
              >
                发布整个审核计划
              </button>
            </div>
          </template>
        </article>

        <article
          v-if="reviewPlan && reviewPlan.bindingExceptionClusters?.length"
          class="admin-panel"
        >
          <div class="panel-heading">
            <div>
              <h2>省份绑定异常簇</h2>
              <p>
                共 {{ reviewPlan.bindingExceptionClusters.length }} 簇，
                待处置 {{ openBindingExceptionClusters.length }} 簇
              </p>
            </div>
          </div>
          <div class="task-list">
            <article
              v-for="cluster in reviewPlan.bindingExceptionClusters"
              :key="cluster.clusterId"
              class="task-card"
            >
              <header>
                <strong>{{ bindingClusterKindLabel(cluster.kind) }}</strong>
                <span class="admin-chip">
                  {{ bindingClusterStatusLabel(cluster.status) }}
                </span>
                <span class="task-source-count">
                  {{ cluster.memberCount }} 个绑定
                </span>
              </header>
              <p>
                {{ cluster.sourceMajorName }} · {{ cluster.province }}
                {{ cluster.applicationYear }}年 · {{ cluster.category }} ·
                {{ cluster.batch }}
              </p>
              <details class="technical-details compact-details">
                <summary>查看异常簇技术信息</summary>
                <dl class="technical-list">
                  <div><dt>Cluster ID</dt><dd>{{ cluster.clusterId }}</dd></div>
                  <div>
                    <dt>适配器</dt>
                    <dd>{{ cluster.adapterVersion || "—" }}</dd>
                  </div>
                </dl>
              </details>
              <div
                v-if="cluster.suggestionRationale"
                class="admin-alert info"
              >
                <strong>
                  LLM 建议：
                  {{ cluster.suggestedTargetMajorName || "未找到可靠匹配" }}
                  <template v-if="cluster.suggestedTargetMajorCode">
                    · {{ cluster.suggestedTargetMajorGroup }}组
                    · 专业代码 {{ cluster.suggestedTargetMajorCode }}
                  </template>
                </strong>
                <p>{{ cluster.suggestionRationale }}</p>
                <small>
                  {{ cluster.suggestionStatus }} · {{ cluster.suggestionModelId }}
                </small>
                <button
                  v-if="cluster.suggestionStatus === 'PENDING' &&
                    cluster.suggestedTargetMajorName &&
                    canGovernData"
                  type="button"
                  class="secondary compact-button"
                  @click="applyBindingSuggestion(cluster)"
                >
                  采用为待提交映射
                </button>
              </div>
              <div
                v-if="cluster.status === 'OPEN' && canGovernData"
                class="admin-form-grid"
              >
                <label>
                  处置类型
                  <select v-model="bindingClusterDraft(cluster).resolutionKind">
                    <option
                      v-if="
                        cluster.kind === 'MISSING_MAJOR' ||
                        cluster.kind === 'AMBIGUOUS_MAJOR'
                      "
                      value="ALIAS_TO_MAJOR"
                    >
                      专业名称别名
                    </option>
                    <option value="NO_PLAN_MATCH_CONFIRMED">
                      确认无需计划匹配
                    </option>
                    <option value="MANUAL_REVIEW_REQUIRED">
                      转逐校人工复核
                    </option>
                  </select>
                </label>
                <label
                  v-if="
                    bindingClusterDraft(cluster).resolutionKind ===
                    'ALIAS_TO_MAJOR'
                  "
                >
                  规范专业名称
                  <input
                    v-model="bindingClusterDraft(cluster).targetMajorName"
                    placeholder="例如：生物科学"
                  />
                </label>
                <label class="wide">
                  处置理由
                  <textarea
                    v-model="bindingClusterDraft(cluster).reason"
                    rows="2"
                    placeholder="说明异常簇为何可以采用该处置"
                  />
                </label>
                <button
                  type="button"
                  :disabled="busy"
                  @click="submitBindingClusterResolution(cluster)"
                >
                  提交异常簇处置
                </button>
              </div>
              <div
                v-else-if="cluster.status === 'OPEN'"
                class="audit-staged-hint"
              >
                需要数据治理权限才能处置。
              </div>
              <div v-else class="audit-disposition-result">
                <strong>{{ cluster.resolutionKind }}</strong>
                <p>{{ cluster.resolutionReason }}</p>
                <small v-if="cluster.targetMajorName">
                  规范名称：{{ cluster.targetMajorName }}
                </small>
              </div>
            </article>
          </div>
        </article>

        <article v-if="reviewPlan" class="admin-panel">
          <div class="panel-heading">
            <h2>审核任务</h2>
            <span>{{ reviewPlan.tasks.length }} 组</span>
            <button
              v-if="!planStale && unresolvedStagedFindings.length > 0"
              type="button"
              class="primary"
              :disabled="
                busy ||
                (!canReview && !canGovernData) ||
                planStale ||
                !stagedAuditDispositions.length
              "
              @click="submitStagedAuditDispositions"
            >
              批量提交审计处置（{{ stagedAuditDispositions.length }}）
            </button>
          </div>
          <p
            v-if="incompleteStagedAuditCount > 0"
            class="audit-staged-hint"
          >
            已标记 {{
              stagedAuditDispositions.length + incompleteStagedAuditCount
            }}
            条审计发现，其中 {{ incompleteStagedAuditCount }}
            条缺少处置说明或覆盖规则，补全后才能一并提交。
          </p>
          <div class="task-list">
            <article
              v-for="task in reviewPlan.tasks"
              :key="task.taskId"
              class="task-card"
            >
              <header>
                <label
                  v-if="task.status === 'PENDING' && task.lane !== 'AUDIT'"
                >
                  <input
                    class="task-select"
                    type="checkbox"
                    :checked="isTaskSelected(task.taskId)"
                    :disabled="planStale"
                    @change="onTaskSelect(task.taskId, $event)"
                  />
                  {{ stateLabel(task.lane) }}
                </label>
                <span v-else>{{ stateLabel(task.lane) }}</span>
                <strong>
                  {{
                    task.lane === "AUDIT"
                      ? isDataGovernanceAuditTask(task)
                        ? "遗漏审计发现 · 待数据治理"
                        : "遗漏审计发现"
                      : ruleTypeLabel(task.ruleType)
                  }}
                </strong>
                <span
                  v-if="
                    task.lane !== 'AUDIT' &&
                    taskMembers(task)[0]?.ruleTemplateId
                  "
                  class="admin-chip"
                >
                  模板组
                </span>
                <span class="task-source-count">
                  {{ taskMembers(task).length }} 个来源
                </span>
                <span class="admin-chip">{{ stateLabel(task.status) }}</span>
              </header>
              <p class="task-hint">
                审核提示：{{ riskReasonLabel(task.riskReason) }}
              </p>
              <details class="technical-details compact-details">
                <summary>查看任务技术信息</summary>
                <dl class="technical-list">
                  <div><dt>Task ID</dt><dd>{{ task.taskId }}</dd></div>
                  <div><dt>Task Key</dt><dd>{{ task.taskKey }}</dd></div>
                  <div><dt>风险原因</dt><dd>{{ task.riskReason }}</dd></div>
                  <div
                    v-if="
                      task.lane !== 'AUDIT' &&
                      taskMembers(task)[0]?.ruleTemplateId
                    "
                  >
                    <dt>Template ID</dt>
                    <dd>{{ taskMembers(task)[0]?.ruleTemplateId }}</dd>
                  </div>
                  <div v-if="task.patternFamilyId">
                    <dt>Pattern Family ID</dt>
                    <dd>{{ task.patternFamilyId }}</dd>
                  </div>
                </dl>
              </details>
              <div
                v-if="task.lane === 'AUDIT'"
                class="audit-source-pane"
              >
                <div>
                  <small>文本块原文</small>
                  <strong>本组只显示一次，下面逐条列出审计发现</strong>
                </div>
                <p class="audit-source-text">
                  {{ taskMembers(task)[0]?.sourceText }}
                </p>
              </div>
              <div
                v-if="
                  task.lane === 'AUDIT' &&
                  !isDataGovernanceAuditTask(task) &&
                  taskMembers(task).filter(
                    (candidate) => !candidate.auditDisposition,
                  ).length > 1
                "
                class="audit-group-resolution"
              >
                <strong>同一原文证据组可统一处置</strong>
                <p>
                  本组只聚合同一文本块、同一发现类型和同一原文引用；
                  统一处置仍会为每条证据分别写入不可变记录。
                </p>
                <label class="wide">
                  本组处置说明
                  <textarea
                    v-model="auditTaskReasons[task.taskId]"
                    rows="2"
                    placeholder="说明整组为何无需规则或由哪条已有规则覆盖"
                  />
                </label>
                <div class="audit-resolution-actions">
                  <button
                    type="button"
                    class="secondary"
                    :disabled="busy || !canReview || planStale"
                    @click="
                      stageAuditTaskDisposition(task, 'NO_RULE_REQUIRED')
                    "
                  >
                    整组标记为无需规则
                  </button>
                  <button
                    type="button"
                    class="secondary"
                    :disabled="
                      busy ||
                      !canReview ||
                      planStale ||
                      !auditableRuleCandidates.length
                    "
                    @click="
                      stageAuditTaskDisposition(task, 'COVERED_BY_RULE')
                    "
                  >
                    整组标记为已有规则覆盖
                  </button>
                </div>
                <label class="wide">
                  整组对应的已有规则
                  <select
                    v-model="auditTaskCoveredCandidateIDs[task.taskId]"
                  >
                    <option value="">请选择规则候选</option>
                    <option
                      v-for="ruleCandidate in auditableRuleCandidates"
                      :key="ruleCandidate.candidateId"
                      :value="ruleCandidate.candidateId"
                    >
                      {{ ruleCandidateOptionLabel(ruleCandidate) }}
                    </option>
                  </select>
                </label>
              </div>
              <div
                class="task-members"
                :class="{ 'audit-finding-list': task.lane === 'AUDIT' }"
              >
                <section
                  v-for="candidate in taskMembers(task)"
                  :key="candidate.candidateId"
                  class="rule-candidate"
                  :class="{ 'audit-finding-card': task.lane === 'AUDIT' }"
                >
                  <div
                    v-if="task.lane !== 'AUDIT'"
                    class="candidate-source-pane"
                  >
                    <small>{{ sourceSectionLabel(candidate) }}</small>
                    <small>原文证据：黄色为根据规则字段自动定位的句子，请人工核对</small>
                    <div class="rule-source-text">
                      <span
                        v-for="(segment, index) in evidenceSegments(candidate.candidateId)"
                        :key="`${candidate.candidateId}:${index}`"
                        :class="{ 'evidence-highlight': segment.highlighted }"
                      >
                        {{ segment.text }}
                      </span>
                    </div>
                    <p
                      v-if="!hasHighlightedEvidence(candidate.candidateId)"
                      class="evidence-warning"
                    >
                      未能根据规则字段可靠定位证据句，请人工核对整段原文。
                    </p>
                    <div class="reviewer-checklist">
                      <span>候选校验</span>
                      <strong>{{ compileStatusLabel(candidate.compileStatus) }}</strong>
                      <ul>
                        <li>核对高亮原文与规则解释是否一致</li>
                        <li>核对学校、专业组和专业范围是否准确</li>
                        <li>有范围警告或证据缺失时重点复核</li>
                      </ul>
                    </div>
                    <p
                      v-if="candidate.compileReason"
                      class="admin-alert error"
                    >
                      {{ candidate.compileReason }}
                    </p>
                  </div>
                  <div
                    v-if="candidate.normalizedRuleJson"
                    class="candidate-rule-pane"
                  >
                    <div
                      v-if="explanationFor(candidate.candidateId)"
                      class="rule-explanation"
                    >
                      <small>规则解释</small>
                      <strong>
                        {{ explanationFor(candidate.candidateId)?.summary }}
                      </strong>
                      <p>
                        命中条件：
                        {{ explanationFor(candidate.candidateId)?.condition }}
                      </p>
                      <p
                        v-for="warning in explanationFor(candidate.candidateId)
                          ?.warnings ?? []"
                        :key="warning"
                        class="rule-explanation-warning"
                      >
                        {{ warning }}
                      </p>
                    </div>
                    <p
                      v-if="candidate.auditDisposition === 'RULE_CREATED'"
                      class="audit-disposition-result"
                    >
                      该规则由遗漏审计发现补充生成。处置理由：
                      {{ candidate.auditDispositionReason }}
                    </p>
                    <div
                      v-if="candidate.scopeContext"
                      class="rule-scope-context"
                    >
                      <small>规则适用范围</small>
                      <dl class="rule-scope-facts">
                        <div>
                          <dt>学校</dt>
                          <dd>
                            {{
                              candidate.scopeContext.universityName ||
                              "未找到学校名称"
                            }}
                            <small>
                              ID {{ candidate.scopeContext.universityId }}
                              · 院校代码
                              {{ candidate.scopeContext.schoolId || "—" }}
                            </small>
                          </dd>
                        </div>
                        <div>
                          <dt>报考范围</dt>
                          <dd>
                            {{ candidate.scopeContext.applicationYear }}年 ·
                            {{ candidate.scopeContext.province }} ·
                            {{ candidate.scopeContext.category }} ·
                            {{ candidate.scopeContext.batch }}
                          </dd>
                        </div>
                        <div>
                          <dt>专业组</dt>
                          <dd>
                            {{
                              candidate.scopeContext.majorGroup ||
                              (candidate.scopeContext.selectedMajorName
                                ? "按专业代码跨组匹配"
                                : "未限定专业组")
                            }}
                          </dd>
                        </div>
                        <div>
                          <dt>规则指定专业</dt>
                          <dd>
                            <template
                              v-if="
                                candidate.scopeContext.majorCode ||
                                candidate.scopeContext.selectedMajorName
                              "
                            >
                              <template v-if="candidate.scopeContext.majorCode">
                                {{ candidate.scopeContext.majorCode }} ·
                              </template>
                              {{ candidate.scopeContext.selectedMajorName }}
                            </template>
                            <template v-else>未指定具体专业</template>
                          </dd>
                        </div>
                      </dl>
                      <div
                        v-if="candidate.scopeContext.majors.length"
                        class="rule-scope-majors"
                      >
                        <small>组内专业</small>
                        <div>
                          <span
                            v-for="major in candidate.scopeContext.majors"
                            :key="major.majorCode"
                            class="major-chip"
                            :class="{
                              selected:
                                major.majorCode ===
                                candidate.scopeContext.majorCode,
                            }"
                          >
                            {{ major.majorCode }} {{ major.majorName }}
                          </span>
                        </div>
                      </div>
                      <p
                        v-else-if="
                          candidate.scopeContext.majorGroup ||
                          candidate.scopeContext.majorCode
                        "
                        class="scope-context-warning"
                      >
                        当前招生计划中未找到对应专业组或专业，请核对规则范围。
                      </p>
                    </div>
                    <div
                      v-if="candidate.scopeVerification"
                      class="scope-verification-card"
                    >
                      <header>
                        <div>
                          <small>四层范围核验</small>
                          <strong>
                            {{
                              professionalObjectLabel(
                                candidate.scopeVerification
                                  .professionalObjectType,
                              )
                            }}
                          </strong>
                        </div>
                        <span
                          class="admin-status"
                          :data-tone="
                            scopeLayerTone(
                              candidate.scopeVerification.machineStatus,
                            )
                          "
                        >
                          {{
                            candidate.scopeVerification.machineStatus ===
                            "PASSED"
                              ? "机器核验通过"
                              : candidate.scopeVerification.machineStatus ===
                                  "NEEDS_REVIEW"
                                ? "需要人工确认"
                                : "范围阻断"
                          }}
                        </span>
                      </header>
                      <p class="scope-verification-meta">
                        覆盖
                        {{ candidate.scopeVerification.candidateIds.length }}
                        条规则 · 自动预审
                        {{ candidate.scopeVerification.autoPolicyVersion }}
                      </p>
                      <div class="scope-layer-list">
                        <article
                          v-for="layer in candidate.scopeVerification.layers"
                          :key="layer.key"
                          class="scope-layer-row"
                        >
                          <span
                            class="admin-status"
                            :data-tone="scopeLayerTone(layer.status)"
                          >
                            {{
                              layer.status === "PASSED"
                                ? "通过"
                                : layer.status === "NEEDS_REVIEW"
                                  ? "待确认"
                                  : "阻断"
                            }}
                          </span>
                          <div>
                            <strong>{{ layer.label }}</strong>
                            <p>{{ layer.summary }}</p>
                            <small>
                              来源：{{ scopeSourceTypeLabel(layer.sourceType) }}
                            </small>
                          </div>
                        </article>
                      </div>
                      <details class="technical-details compact-details">
                        <summary>查看计划绑定快照与依赖哈希</summary>
                        <dl class="technical-list">
                          <div>
                            <dt>规则模板</dt>
                            <dd>
                              {{
                                candidate.scopeVerification.ruleTemplateId ||
                                "—"
                              }}
                            </dd>
                          </div>
                          <div>
                            <dt>省份绑定</dt>
                            <dd>
                              {{
                                candidate.scopeVerification.ruleBindingId ||
                                "—"
                              }}
                            </dd>
                          </div>
                          <div>
                            <dt>依赖快照</dt>
                            <dd>
                              {{
                                candidate.scopeVerification.dependencySha256
                              }}
                            </dd>
                          </div>
                        </dl>
                        <pre>{{
                          prettyJSON(
                            candidate.scopeVerification.bindingSnapshotJson,
                          )
                        }}</pre>
                      </details>
                      <div
                        v-if="candidate.scopeVerification.conclusion"
                        class="scope-verification-signoff"
                        :class="{
                          rejected:
                            candidate.scopeVerification.conclusion ===
                            'REJECTED',
                        }"
                      >
                        <strong>
                          {{
                            candidate.scopeVerification.conclusion === "VERIFIED"
                              ? "范围核验已确认"
                              : "范围核验不通过"
                          }}
                        </strong>
                        <p v-if="candidate.scopeVerification.notes">
                          {{ candidate.scopeVerification.notes }}
                        </p>
                        <small>
                          {{ candidate.scopeVerification.reviewedBy }} ·
                          {{ candidate.scopeVerification.reviewedAt }}
                        </small>
                      </div>
                      <p
                        v-else-if="
                          candidate.scopeVerification.machineStatus === 'PASSED'
                        "
                        class="scope-verification-auto-note"
                      >
                        系统预审已通过；批准对应规则任务时将一并记录具名范围确认。
                      </p>
                      <template v-else>
                        <label class="wide">
                          核验说明
                          <textarea
                            v-model="
                              scopeVerificationNotes[
                                candidate.scopeVerification.verificationId
                              ]
                            "
                            rows="2"
                            placeholder="说明原文语义、计划绑定和异常处理依据"
                          />
                        </label>
                        <div class="scope-verification-actions">
                          <button
                            type="button"
                            :disabled="
                              busy ||
                              !canConfirmScope(candidate.scopeVerification)
                            "
                            @click="
                              confirmScope(
                                candidate.scopeVerification,
                                'VERIFIED',
                              )
                            "
                          >
                            确认范围核验
                          </button>
                          <button
                            type="button"
                            class="danger"
                            :disabled="busy || !canReview || planStale"
                            @click="
                              confirmScope(
                                candidate.scopeVerification,
                                'REJECTED',
                              )
                            "
                          >
                            标记范围不通过
                          </button>
                        </div>
                        <p
                          v-if="
                            candidate.scopeVerification.machineStatus ===
                            'BLOCKED'
                          "
                          class="admin-alert error"
                        >
                          范围存在阻断项，必须先修订候选或完成数据治理并重新生成审核计划。
                        </p>
                        <p
                          v-else-if="
                            scopeRequiresGovernance(
                              candidate.scopeVerification,
                            ) && !canGovernData
                          "
                          class="audit-staged-hint"
                        >
                          计划绑定异常需要数据治理权限确认后才能完成范围核验。
                        </p>
                      </template>
                    </div>
                    <div
                      v-if="mappingSummary(candidate)"
                      class="rule-mapping-summary"
                    >
                      <small>跨省规则模板绑定</small>
                      <p>
                        原文列出
                        {{ mappingSummary(candidate)?.sourceMajorCount ?? 0 }}
                        个专业，当前省份匹配到
                        {{
                          mappingSummary(candidate)?.matchedMajorCodes?.length ??
                          0
                        }}
                        个专业代码。
                      </p>
                      <p
                        v-if="
                          mappingSummary(candidate)?.missingMajorNames?.length
                        "
                        class="scope-context-warning"
                      >
                        本省招生计划未设置该专业，因此不会绑定到本省可执行规则。
                        这是省份招生计划差异，不是章程抽取遗漏。已从该规则绑定中排除：
                        {{
                          mappingSummary(candidate)?.missingMajorNames?.join(
                            "、",
                          )
                        }}
                      </p>
                      <p
                        v-if="
                          mappingSummary(candidate)?.ambiguousMajorNames?.length
                        "
                        class="scope-context-warning"
                      >
                        以下专业只出现在混合大类中，无法确认整类限制，
                        因此不能自动把整个大类纳入规则。待人工核对的歧义专业：
                        {{
                          mappingSummary(candidate)?.ambiguousMajorNames?.join(
                            "、",
                          )
                        }}
                      </p>
                      <p
                        v-if="
                          mappingSummary(candidate)?.exceptionClusters?.length
                        "
                        class="scope-context-warning"
                      >
                        绑定异常簇：
                        {{
                          mappingSummary(candidate)
                            ?.exceptionClusters?.map(
                              (cluster) =>
                                `${cluster.kind} · ${cluster.sourceMajorName}`,
                            )
                            .join("；")
                        }}
                      </p>
                      <details class="technical-details compact-details">
                        <summary>查看模板与绑定 ID</summary>
                        <dl class="technical-list">
                          <div>
                            <dt>Template ID</dt>
                            <dd>{{ candidate.ruleTemplateId || "—" }}</dd>
                          </div>
                          <div>
                            <dt>Binding ID</dt>
                            <dd>{{ candidate.ruleBindingId || "—" }}</dd>
                          </div>
                          <div>
                            <dt>映射状态</dt>
                            <dd>
                              {{ mappingSummary(candidate)?.status || "—" }}
                            </dd>
                          </div>
                          <div>
                            <dt>省份适配器</dt>
                            <dd>
                              {{ mappingSummary(candidate)?.adapterVersion || "—" }}
                            </dd>
                          </div>
                          <div>
                            <dt>适配器 SHA-256</dt>
                            <dd>
                              {{ mappingSummary(candidate)?.adapterSha256 || "—" }}
                            </dd>
                          </div>
                        </dl>
                      </details>
                    </div>
                    <small>规则详情</small>
                    <details class="rule-json-details">
                      <summary>查看原始规则 JSON</summary>
                      <pre>{{ prettyJSON(candidate.normalizedRuleJson) }}</pre>
                    </details>
                    <button
                      v-if="candidate.normalizedRuleJson"
                      type="button"
                      class="secondary"
                      :disabled="busy || !canReview || planStale"
                      @click="openCandidateRevision(candidate)"
                    >
                      修订候选
                    </button>
                  </div>
                  <div
                    v-else-if="task.lane === 'AUDIT'"
                    class="candidate-rule-pane audit-resolution-pane"
                  >
                    <div class="rule-explanation">
                      <small>遗漏审计发现</small>
                      <strong>
                        {{
                          auditFindingKindLabel(
                            auditFindingKind(candidate),
                          )
                        }}
                      </strong>
                      <p>{{ auditFindingReason(candidate) }}</p>
                      <blockquote
                        v-if="auditFindingQuote(candidate)"
                        class="audit-finding-quote"
                      >
                        {{ auditFindingQuote(candidate) }}
                      </blockquote>
                    </div>
                    <div
                      v-if="isDataGovernanceAuditTask(task)"
                      class="data-governance-resolution"
                    >
                      <p class="admin-alert error">
                        该发现涉及招生计划映射或受控画像字段，必须由数据治理责任人
                        确认数据已处理；规则审核员不能代为关闭。
                      </p>
                      <div
                        v-if="candidate.auditDisposition"
                        class="audit-disposition-result"
                      >
                        <strong>
                          {{
                            auditDispositionLabel(
                              candidate.auditDisposition,
                            )
                          }}
                        </strong>
                        <p>{{ candidate.auditDispositionReason }}</p>
                      </div>
                      <template v-else-if="canGovernData">
                        <label class="wide">
                          数据治理说明
                          <textarea
                            v-model="
                              auditResolutionReasons[candidate.candidateId]
                            "
                            rows="3"
                            placeholder="说明字段、映射或招生计划数据如何完成处理"
                          />
                        </label>
                        <div class="audit-resolution-actions">
                          <button
                            type="button"
                            class="secondary"
                            :disabled="busy || planStale"
                            @click="
                              stageAuditDisposition(
                                candidate,
                                'DATA_HANDLED',
                              )
                            "
                          >
                            标记为数据问题已处理
                          </button>
                        </div>
                        <p
                          v-if="auditStagedDispositions[candidate.candidateId]"
                          class="audit-staged-hint"
                        >
                          已标记：数据问题已处理，将在批量提交时写入审计记录。
                        </p>
                      </template>
                      <p v-else class="audit-staged-hint">
                        当前账号没有数据治理权限，只能查看和等待处理。
                      </p>
                    </div>
                    <div
                      v-if="
                        !isDataGovernanceAuditTask(task) &&
                        candidate.auditDisposition
                      "
                      class="audit-disposition-result"
                    >
                      <strong>
                        {{ auditDispositionLabel(candidate.auditDisposition) }}
                      </strong>
                      <p>{{ candidate.auditDispositionReason }}</p>
                    </div>
                    <template
                      v-else-if="!isDataGovernanceAuditTask(task)"
                    >
                      <label class="wide">
                        处置说明
                        <textarea
                          v-model="auditResolutionReasons[candidate.candidateId]"
                          rows="3"
                          placeholder="说明为何无需规则、为什么现有规则已覆盖，或记录待补充事实"
                        />
                      </label>
                      <div class="audit-resolution-actions">
                        <button
                          type="button"
                          class="secondary"
                          :class="{
                            staged:
                              auditStagedDispositions[candidate.candidateId] ===
                              'NO_RULE_REQUIRED',
                          }"
                          :disabled="busy || !canReview || planStale"
                          @click="
                            stageAuditDisposition(
                              candidate,
                              'NO_RULE_REQUIRED',
                            )
                          "
                        >
                          标记为无需规则
                        </button>
                        <button
                          type="button"
                          class="secondary"
                          :class="{
                            staged:
                              auditStagedDispositions[candidate.candidateId] ===
                              'COVERED_BY_RULE',
                          }"
                          :disabled="
                            busy ||
                            !canReview ||
                            planStale ||
                            !auditableRuleCandidates.length
                          "
                          @click="
                            stageAuditDisposition(candidate, 'COVERED_BY_RULE')
                          "
                        >
                          标记为已有规则覆盖
                        </button>
                        <button
                          type="button"
                          class="secondary"
                          :disabled="busy || !canReview || planStale"
                          @click="openAuditRuleRevision(candidate)"
                        >
                          补充规则
                        </button>
                      </div>
                      <label
                        v-if="
                          auditStagedDispositions[candidate.candidateId] ===
                          'COVERED_BY_RULE'
                        "
                        class="wide"
                      >
                        已有规则覆盖
                        <select
                          v-model="
                            auditCoveredCandidateIDs[candidate.candidateId]
                          "
                        >
                          <option value="">请选择规则候选</option>
                          <option
                            v-for="ruleCandidate in auditableRuleCandidates"
                            :key="ruleCandidate.candidateId"
                            :value="ruleCandidate.candidateId"
                          >
                            {{ ruleCandidateOptionLabel(ruleCandidate) }}
                          </option>
                        </select>
                      </label>
                      <p
                        v-if="auditStagedDispositions[candidate.candidateId]"
                        class="audit-staged-hint"
                      >
                        已标记：
                        {{
                          auditDispositionLabel(
                            auditStagedDispositions[candidate.candidateId],
                          )
                        }}，将在批量提交时一并处置。
                      </p>
                    </template>
                  </div>
                </section>
              </div>
            </article>
          </div>
        </article>

        <article v-if="reviewPlan" class="admin-panel">
          <div class="panel-heading">
            <h2>覆盖证明</h2>
            <span v-if="!canReview">审核员角色可操作</span>
          </div>
          <div class="coverage-summary-grid">
            <div>
              <span>需要签署的规则类型</span>
              <strong>{{ coverageRuleTypeSummary }}</strong>
            </div>
            <div>
              <span>覆盖适用域</span>
              <strong>{{ coverageScopeSummary }}</strong>
            </div>
          </div>
          <div class="admin-form-grid coverage-form">
            <label class="wide">
              审核说明
              <textarea
                v-model="coverageNotes"
                class="coverage-notes"
                rows="3"
                placeholder="说明来源清单完整、异常处理和抽样结果"
              />
            </label>
          </div>
          <p v-if="coverageScopeProblem" class="scope-context-warning">
            {{ coverageScopeProblem }}
          </p>
          <details class="technical-details compact-details">
            <summary>查看将签署的学校范围 JSON</summary>
            <label class="wide">
              适用域 JSON
              <textarea :value="coverageScopeText" rows="8" readonly />
            </label>
          </details>
          <button
            type="button"
            :disabled="
              busy ||
              !canReview ||
              planStale ||
              rulePendingTasks.length > 0 ||
              !requiredRuleTypes.length ||
              Boolean(coverageScopeProblem) ||
              !coverageNotes.trim()
            "
            @click="openCoverageConfirm"
          >
            签署覆盖证明
          </button>
        </article>

        <article class="admin-panel">
          <div class="panel-heading">
            <h2>已生成规则</h2>
            <span>{{ rules.length }} 条</span>
          </div>
          <div class="rule-list">
            <article v-for="rule in rules" :key="`${rule.ruleId}:${rule.version}`" class="rule-card">
              <header>
                <div>
                  <strong>{{ ruleTypeLabel(rule.ruleType) }}</strong>
                  <small>规则版本 v{{ rule.version }} · {{ rule.ruleKey }}</small>
                </div>
                <span class="admin-chip">{{ stateLabel(rule.reviewStatus) }}</span>
                <span
                  v-if="rule.scopeVerificationStatus"
                  class="admin-status"
                  :data-tone="
                    scopeVerificationStatusTone(
                      rule.scopeVerificationStatus,
                    )
                  "
                >
                  {{
                    scopeVerificationStatusLabel(
                      rule.scopeVerificationStatus,
                    )
                  }}
                </span>
              </header>
              <details class="technical-details compact-details">
                <summary>查看规则技术信息</summary>
                <div class="rule-details">
                  <section><h3>适用范围</h3><pre>{{ prettyJSON(rule.scopeJson) }}</pre></section>
                  <section><h3>规则表达式</h3><pre>{{ prettyJSON(rule.expressionJson) }}</pre></section>
                </div>
              </details>
              <footer>
                <button
                  v-if="rule.reviewStatus === 'DRAFT'"
                  type="button"
                  :disabled="busy || !canReview"
                  @click="transitionRule(rule, 'REVIEWED')"
                >
                  标记已审核
                </button>
                <template v-if="rule.reviewStatus === 'PUBLISHED'">
                  <input
                    v-model="revokeReasons[`${rule.ruleId}:${rule.version}`]"
                    placeholder="撤销原因"
                  />
                  <button
                    type="button"
                    class="danger"
                    :disabled="busy || !canPublish"
                    @click="transitionRule(rule, 'REVOKED')"
                  >
                    撤销
                  </button>
                </template>
              </footer>
            </article>
          </div>
        </article>
      </section>
      <section v-else class="admin-content">
        <article class="admin-panel admin-workbench-empty">
          <span class="admin-empty-icon large">阅</span>
          <h2>选择左侧批次开始审核</h2>
          <p>
            审核工作区会展示抽取条款、原文证据、规范化规则、遗漏审计和发布门禁。
          </p>
          <div>
            <a href="/admin/materials.html">查看材料管理</a>
            <button type="button" class="secondary" :disabled="busy" @click="run(refreshBatches, '刷新抽取批次失败')">
              刷新批次
            </button>
          </div>
        </article>
      </section>
    </div>

    <div
      v-if="revisionCandidate"
      class="coverage-modal-backdrop"
      @click.self="closeCandidateRevision"
    >
      <section
        role="dialog"
        aria-modal="true"
        aria-labelledby="candidate-revision-title"
        class="coverage-modal"
      >
        <h2 id="candidate-revision-title">
          {{ revisionIsAudit ? "为审计发现补充规则" : "修订规则候选" }}
        </h2>
        <p>
          {{
            revisionIsAudit
              ? "本次操作会创建一条新的硬规则候选，并把对应遗漏审计发现标记为“已补充规则”。"
              : "原候选人仍保留审计记录，本次修改会创建一个新候选版本。"
          }}
          当前审核计划会过期，原文和来源哈希不会被修改。
        </p>
        <label class="wide">
          规则 JSON
          <textarea
            v-model="revisionRuleJSON"
            class="revision-rule"
            rows="16"
            spellcheck="false"
          />
        </label>
        <label class="wide">
          修订原因
          <input
            v-model="revisionReason"
            class="revision-reason"
            placeholder="例如：补充应用物理学专业代码"
          />
        </label>
        <p v-if="revisionError" class="admin-alert error">
          {{ revisionError }}
        </p>
        <footer>
          <button
            type="button"
            class="secondary"
            :disabled="busy"
            @click="closeCandidateRevision"
          >
            取消
          </button>
          <button
            type="button"
            class="material-confirm revision-confirm"
            :disabled="busy"
            @click="submitCandidateRevision"
          >
            保存修订
          </button>
        </footer>
      </section>
    </div>

    <div
      v-if="publishDialogState !== 'closed'"
      class="coverage-modal-backdrop"
      @click.self="closePublishDialog"
    >
      <section
        role="dialog"
        aria-modal="true"
        aria-labelledby="publish-dialog-title"
        class="coverage-modal publish-dialog"
        :class="{ 'coverage-result': publishDialogState !== 'confirm' }"
      >
        <template v-if="publishDialogState === 'confirm'">
          <h2 id="publish-dialog-title">确认发布审核计划</h2>
          <p>
            发布后，整个审核计划内已批准规则的版本和对应 release 将生效，并进入在线资格判断链路。
            发布后的规则不能继续作为草稿修改。
          </p>
          <footer>
            <button
              type="button"
              class="secondary"
              :disabled="busy"
              @click="closePublishDialog"
            >
              取消
            </button>
            <button
              type="button"
              class="danger publish-confirm"
              :disabled="busy"
              @click="confirmPublish"
            >
              确认发布
            </button>
          </footer>
        </template>
        <template v-else>
          <h2 id="publish-dialog-title">
            {{ publishDialogState === "success" ? "发布成功" : "发布失败" }}
          </h2>
          <p>{{ publishDialogMessage }}</p>
          <footer>
            <button
              type="button"
              class="publish-result"
              @click="closePublishDialog"
            >
              知道了
            </button>
          </footer>
        </template>
      </section>
    </div>

    <div
      v-if="coverageDialogState !== 'closed'"
      class="coverage-modal-backdrop"
      @click.self="closeCoverageDialog"
    >
      <section
        role="dialog"
        aria-modal="true"
        aria-labelledby="coverage-dialog-title"
        class="coverage-modal"
        :class="{ 'coverage-result': coverageDialogState !== 'confirm' }"
      >
        <template v-if="coverageDialogState === 'confirm'">
          <h2 id="coverage-dialog-title">确认签署覆盖证明</h2>
          <p>
            这表示你确认该规则类型和适用域内的官方材料已完整处理，异常任务已清零，
            质量抽样已通过。签署后审核计划将进入可发布状态，但不会立即发布规则。
          </p>
          <dl class="coverage-dialog-summary">
            <div>
              <dt>规则类型</dt>
              <dd>{{ requiredRuleTypes.join("、") }}</dd>
            </div>
            <div>
              <dt>适用域</dt>
              <dd><pre>{{ coverageScopeText }}</pre></dd>
            </div>
            <div>
              <dt>审核说明</dt>
              <dd>{{ coverageNotes }}</dd>
            </div>
          </dl>
          <footer>
            <button
              type="button"
              class="secondary"
              :disabled="busy"
              @click="closeCoverageDialog"
            >
              取消
            </button>
            <button
              type="button"
              class="coverage-confirm"
              :disabled="busy"
              @click="confirmCoverageSignoff"
            >
              {{ busy ? "正在签署…" : "确认签署" }}
            </button>
          </footer>
        </template>
        <template v-else>
          <h2 id="coverage-dialog-title">
            {{
              coverageDialogState === "success"
                ? "覆盖证明已签署"
                : "覆盖证明签署失败"
            }}
          </h2>
          <p>{{ coverageDialogMessage }}</p>
          <div
            class="coverage-dialog-status"
            :class="coverageDialogState"
          >
            {{
              coverageDialogState === "success"
                ? "现在可以发布整个审核计划。"
                : "请根据错误信息修正后重试。"
            }}
          </div>
          <footer>
            <button type="button" @click="closeCoverageDialog">知道了</button>
          </footer>
        </template>
      </section>
    </div>
    <OperationErrorDialog
      :error="operationError"
      @close="clearOperationError"
    />
  </main>
</template>
