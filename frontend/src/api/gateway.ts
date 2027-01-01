import type {
  AdminBindingExceptionCluster,
  AdminAcademicUnitResolution,
  AdminCharterRuleSet,
  AdminCharterRulePlanCheckContext,
  AdminCharterRuleSetReadiness,
  AdminCharterRuleSetProvinceDetail,
  AdminCharterRuleSetViewConfirmation,
  AdminCharterSpecialPlanNotOfferedConfirmationResult,
  AdminCharterRuleHighRiskReview,
  AdminCharterRuleSetViewList,
  AdminExtractionBatch,
  AdminExtractionCandidate,
  AdminMajorClassResolution,
  MajorClassResolutionHistoryView,
  NationalMajorCatalogView,
  AcademicUnitPlanOffering,
  AdminRuleBindingSample,
  AdminRuleProvinceProjection,
  AdminRuleReviewPlan,
  AdminRuleVersion,
  AdminSession,
  CancelReceipt,
  CharterAdvisoryResolutionCase,
  ChatMessageView,
  ChatSessionDetail,
  CharterEligibilityAdvisoryReviewResult,
  CharterGlobalHealthPrerequisiteReviewResult,
  CharterImportBatch,
  CharterMetadataInference,
  CharterImportSummary,
  CharterRuleReview,
  CharterUniversity,
  ConversationReply,
  CreatePlanReply,
  EnrollmentPlanQueryResult,
  EligibilityCheckTarget,
  GlobalHealthPrerequisiteView,
  MajorCategoryDiscoveryJob,
  PolicyQueryForm,
  ProfileFieldView,
  ProfileScopeResolution,
  RegionAnswer,
  RuleExtractionSkill,
  RunEvent,
  RunView,
  SchoolMajorDirectoryModelCandidate,
  SchoolMajorDirectorySnapshot,
  SchoolMajorDirectorySnapshotDetail,
  StructuredProfileForm,
  SessionSummary,
  WishlistDraft,
  WishlistDraftGroup,
  WishlistDraftRiskPreview,
} from "./types";

export class GatewayError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
  }
}

const adminReviewRequestTimeoutMS = 5_000;

function headers(contentType = true, admin = false): Record<string, string> {
  const result: Record<string, string> = {};
  if (contentType) result["Content-Type"] = "application/json";
  const cookieName = admin ? "counselor_admin_csrf" : "counselor_csrf";
  const csrf = document.cookie
    .split(";")
    .map((item) => item.trim())
    .find((item) => item.startsWith(`${cookieName}=`))
    ?.split("=")
    .slice(1)
    .join("=");
  if (csrf) result["X-CSRF-Token"] = decodeURIComponent(csrf);
  return result;
}

async function parseResponse<T>(response: Response): Promise<T> {
  if (!response.ok) {
    let message = `gateway ${response.status}`;
    try {
      const body = await response.json();
      message = body.message || body.reason || message;
    } catch {
      // Keep the stable HTTP status fallback.
    }
    throw new GatewayError(message, response.status);
  }
  return response.json() as Promise<T>;
}

async function fetchAdminReview<T>(
  input: RequestInfo | URL,
  init: RequestInit,
): Promise<T> {
  const controller = new AbortController();
  let timeout: number | undefined;
  const timeoutRejection = new Promise<never>((_resolve, reject) => {
    timeout = window.setTimeout(() => {
      controller.abort();
      reject(
        new GatewayError(
          "提交审核超时，审核说明已保留，请检查网络后重试。",
          408,
        ),
      );
    }, adminReviewRequestTimeoutMS);
  });
  try {
    return await Promise.race([
      (async () => {
        const response = await fetch(input, {
          ...init,
          signal: controller.signal,
        });
        return parseResponse<T>(response);
      })(),
      timeoutRejection,
    ]);
  } catch (cause) {
    if (cause instanceof GatewayError && cause.status === 408) {
      throw cause;
    }
    if (controller.signal.aborted) {
      throw new GatewayError(
        "提交审核超时，审核说明已保留，请检查网络后重试。",
        408,
      );
    }
    throw cause;
  } finally {
    if (timeout !== undefined) {
      window.clearTimeout(timeout);
    }
  }
}

export type Account = {
  accountId: string;
  username: string;
  nickname: string;
  applicationYear?: number;
  subjects?: string[];
  availableApplicationYears?: number[];
  supportedApplicationYear?: number;
};

export type AccountQuotaView = {
  available: boolean;
  state: "AVAILABLE" | "EXHAUSTED" | "BLOCKED";
  currency: string;
  total_amount: string;
  used_amount: string;
  remaining_amount: string;
  used_percent: number;
  message: string;
};

export type AdminAccountQuota = {
  account_id: string;
  username?: string;
  nickname?: string;
  currency_unit: string;
  eligible_granted_micro_cny: number;
  reserved_micro_cny: number;
  settled_micro_cny: number;
  pending_reconciliation_micro_cny: number;
  available_micro_cny: number;
  status: string;
  overrun_reason?: string;
};

export type AdminPlatformBudget = {
  currency_unit: string;
  timezone: string;
  period_start: string;
  period_end: string;
  limit_micro_cny: number;
  reserved_micro_cny: number;
  settled_micro_cny: number;
  remaining_micro_cny: number;
  status: string;
  unlimited_local: boolean;
  stop_new_model_calls: boolean;
  replayed?: boolean;
};

export type AdminRuntimeControl = {
  stop_new_model_calls: boolean;
  updated_by_employee_id: string;
  reason: string;
  updated_at: string;
  replayed: boolean;
};

export type AdminPrincipalBudgetGrant = {
  grant_id: string;
  principal_id: string;
  amount_micro_cny: number;
  source: string;
  idempotency_key: string;
  expires_at?: string;
  actor_employee_id?: string;
  reason?: string;
  created_at: string;
};

export type AdminPlatformBudgetLimitAudit = {
  audit_id: string;
  idempotency_key: string;
  period_start: string;
  previous_limit_micro_cny: number;
  new_limit_micro_cny: number;
  actor_employee_id: string;
  reason: string;
  created_at: string;
};

export type AdminRuntimeControlAudit = {
  audit_id: string;
  idempotency_key: string;
  stop_new_model_calls: boolean;
  actor_employee_id: string;
  reason: string;
  created_at: string;
};

export type AdminProviderCircuit = {
  provider: string;
  model_id: string;
  state: "CLOSED" | "OPEN" | "HALF_OPEN" | "UNAVAILABLE" | "DISABLED";
  failure_count: number;
  open_until?: string;
  last_recovered_at?: string;
};

export type WishlistSummary = {
  draftVersionId: string;
  resultVersion: string;
  runId: string;
  releaseId: string;
  draftVersion: number;
  title: string;
  applicationYear: number;
  category: string;
  batch: string;
  groupCount: number;
  majorCount: number;
  status: "CURRENT" | "SUPERSEDED" | "STALE";
  staleReason?: string;
  successorRunId?: string;
  savedAt: string;
};

export type WishlistHistoryDraft = {
  draftVersionId: string;
  resultVersion: string;
  runId: string;
  releaseId: string;
  draftVersion: number;
  groups: WishlistDraftGroup[];
  createdAt: string;
};

export type WishlistListResult = {
  items: WishlistSummary[];
  personalizedContentBlocked: boolean;
  personalizedContentBlockReason: string;
};

export type WishlistHistoryResult = {
  drafts: WishlistHistoryDraft[];
  personalizedContentBlocked: boolean;
  personalizedContentBlockReason: string;
};

export type WishlistDraftReadResult = {
  draft: WishlistDraft | null;
  personalizedContentBlocked: boolean;
  personalizedContentBlockReason: string;
};

export async function registerAccount(input: {
  inviteCode: string;
  username: string;
  password: string;
  nickname: string;
  privacyPolicyVersion: string;
  guardianAckRecorded: boolean;
}): Promise<{ account: Account; recoveryCodes: string[] }> {
  const response = await fetch("/v1/auth/register", {
    method: "POST",
    headers: headers(),
    body: JSON.stringify({
      invite_code: input.inviteCode,
      username: input.username,
      password: input.password,
      nickname: input.nickname,
      privacy_policy_version: input.privacyPolicyVersion,
      guardian_ack_recorded: input.guardianAckRecorded,
    }),
  });
  return parseResponse(response);
}

export async function loginAccount(
  username: string,
  password: string,
): Promise<{ account: Account }> {
  const response = await fetch("/v1/auth/login", {
    method: "POST",
    headers: headers(),
    body: JSON.stringify({ username, password }),
  });
  return parseResponse(response);
}

export async function resetPassword(input: {
  username: string;
  recoveryCode: string;
  newPassword: string;
}): Promise<void> {
  const response = await fetch("/v1/auth/password:reset", {
    method: "POST",
    headers: headers(),
    body: JSON.stringify({
      username: input.username,
      recovery_code: input.recoveryCode,
      new_password: input.newPassword,
    }),
  });
  await parseResponse(response);
}

export async function logoutAccount(): Promise<void> {
  const response = await fetch("/v1/auth/logout", {
    method: "POST",
    headers: headers(),
    body: "{}",
  });
  await parseResponse(response);
}

export async function getAccount(): Promise<{ account: Account }> {
  const response = await fetch("/v1/account", {
    headers: headers(false),
  });
  return parseResponse(response);
}

export async function getAccountQuota(): Promise<AccountQuotaView> {
  const response = await fetch("/v1/account/quota", {
    headers: headers(false),
  });
  return parseResponse(response);
}

export async function listAdminAccountQuotas(
  query = "",
): Promise<{ items: AdminAccountQuota[] }> {
  const params = new URLSearchParams();
  if (query.trim()) params.set("query", query.trim());
  const queryString = params.toString();
  const response = await fetch(
    `/v1/admin/account-quotas${queryString ? `?${queryString}` : ""}`,
    { headers: headers(false, true) },
  );
  return parseResponse(response);
}

export async function getAdminAccountQuota(
  accountId: string,
): Promise<AdminAccountQuota> {
  const response = await fetch(
    `/v1/admin/account-quotas/${encodeURIComponent(accountId)}`,
    { headers: headers(false, true) },
  );
  return parseResponse(response);
}

export async function grantAdminAccountQuota(
  accountId: string,
  input: {
    amountMicroCny: number;
    reason: string;
    idempotencyKey: string;
    expiresAt?: string;
  },
): Promise<AdminAccountQuota> {
  const response = await fetch(
    `/v1/admin/account-quotas/${encodeURIComponent(accountId)}:grant`,
    {
      method: "POST",
      headers: headers(true, true),
      body: JSON.stringify({
        amount_micro_cny: input.amountMicroCny,
        reason: input.reason,
        idempotency_key: input.idempotencyKey,
        expires_at: input.expiresAt || undefined,
      }),
    },
  );
  return parseResponse(response);
}

export async function listAdminAccountGrants(
  accountId: string,
): Promise<{ items: AdminPrincipalBudgetGrant[] }> {
  const response = await fetch(
    `/v1/admin/account-quotas/${encodeURIComponent(accountId)}/grants`,
    { headers: headers(false, true) },
  );
  return parseResponse(response);
}

export async function getAdminPlatformBudget(): Promise<AdminPlatformBudget> {
  const response = await fetch("/v1/admin/platform-budget", {
    headers: headers(false, true),
  });
  return parseResponse(response);
}

export async function updateAdminPlatformBudgetLimit(input: {
  limitMicroCny: number;
  reason: string;
  idempotencyKey: string;
}): Promise<AdminPlatformBudget> {
  const response = await fetch("/v1/admin/platform-budget:update", {
    method: "POST",
    headers: headers(true, true),
    body: JSON.stringify({
      limit_micro_cny: input.limitMicroCny,
      reason: input.reason,
      idempotency_key: input.idempotencyKey,
    }),
  });
  return parseResponse(response);
}

export async function listAdminPlatformBudgetLimitAudits(): Promise<{
  items: AdminPlatformBudgetLimitAudit[];
}> {
  const response = await fetch("/v1/admin/platform-budget/audits", {
    headers: headers(false, true),
  });
  return parseResponse(response);
}

export async function getAdminRuntimeControl(): Promise<AdminRuntimeControl> {
  const response = await fetch("/v1/admin/runtime-controls", {
    headers: headers(false, true),
  });
  return parseResponse(response);
}

export async function updateAdminRuntimeControl(input: {
  stopNewModelCalls: boolean;
  reason: string;
  idempotencyKey: string;
}): Promise<AdminRuntimeControl> {
  const response = await fetch("/v1/admin/runtime-controls:update", {
    method: "POST",
    headers: headers(true, true),
    body: JSON.stringify({
      stop_new_model_calls: input.stopNewModelCalls,
      reason: input.reason,
      idempotency_key: input.idempotencyKey,
    }),
  });
  return parseResponse(response);
}

export async function listAdminRuntimeControlAudits(): Promise<{
  items: AdminRuntimeControlAudit[];
}> {
  const response = await fetch("/v1/admin/runtime-controls/audits", {
    headers: headers(false, true),
  });
  return parseResponse(response);
}

export async function listAdminProviderCircuits(): Promise<{
  items: AdminProviderCircuit[];
}> {
  const response = await fetch("/v1/admin/provider-circuits", {
    headers: headers(false, true),
  });
  return parseResponse(response);
}

export async function getAdminSession(): Promise<AdminSession> {
  const response = await fetch("/v1/admin/auth/session", {
    headers: headers(false, true),
  });
  const payload = await parseResponse<
    { employee?: AdminSession } & Partial<AdminSession>
  >(response);
  if (payload.employee) {
    return {
      ...payload.employee,
      mfaRequired:
        payload.mfaRequired ?? payload.employee.mfaRequired ?? true,
    };
  }
  return {
    employeeId: payload.employeeId,
    username: payload.username,
    displayName: payload.displayName,
    mfaRequired: payload.mfaRequired,
    roles: payload.roles ?? [],
  };
}

export async function getAdminAuthMode(): Promise<{ mfaRequired: boolean }> {
  const response = await fetch("/v1/admin/auth/mode", {
    headers: headers(false, true),
  });
  return parseResponse(response);
}

export async function setupEmployeeAccount(input: {
  setupToken: string;
  password: string;
}): Promise<{
  employee: AdminSession;
  mfaRequired: boolean;
  totpSecret: string;
  totpUri: string;
  recoveryCodes: string[];
}> {
  const response = await fetch("/v1/admin/auth/setup", {
    method: "POST",
    headers: headers(true, true),
    body: JSON.stringify(input),
  });
  return parseResponse(response);
}

export async function loginEmployee(input: {
  username: string;
  password: string;
  totpCode?: string;
  recoveryCode?: string;
}): Promise<{ employee: AdminSession; mfaRequired: boolean }> {
  const response = await fetch("/v1/admin/auth/login", {
    method: "POST",
    headers: headers(true, true),
    body: JSON.stringify(input),
  });
  return parseResponse(response);
}

export async function logoutEmployee(): Promise<void> {
  const response = await fetch("/v1/admin/auth/logout", {
    method: "POST",
    headers: headers(true, true),
    body: "{}",
  });
  await parseResponse(response);
}

export async function changeEmployeePassword(input: {
  currentPassword: string;
  totpCode: string;
  newPassword: string;
}): Promise<void> {
  const response = await fetch("/v1/admin/auth/password:change", {
    method: "POST",
    headers: headers(true, true),
    body: JSON.stringify(input),
  });
  await parseResponse(response);
}

export async function regenerateEmployeeRecoveryCodes(input: {
  currentPassword: string;
  totpCode: string;
}): Promise<string[]> {
  const response = await fetch(
    "/v1/admin/auth/recovery-codes:regenerate",
    {
      method: "POST",
      headers: headers(true, true),
      body: JSON.stringify(input),
    },
  );
  const payload = await parseResponse<{ recoveryCodes: string[] }>(response);
  return payload.recoveryCodes;
}

export async function rotateEmployeeTOTP(input: {
  currentPassword: string;
  totpCode: string;
}): Promise<{
  employee: AdminSession;
  totpSecret: string;
  totpUri: string;
  recoveryCodes: string[];
}> {
  const response = await fetch("/v1/admin/auth/totp:rotate", {
    method: "POST",
    headers: headers(true, true),
    body: JSON.stringify(input),
  });
  return parseResponse(response);
}

export async function listAdminBatches(
  status = "",
): Promise<AdminExtractionBatch[]> {
  const query = new URLSearchParams({ limit: "100", offset: "0" });
  if (status) query.set("status", status);
  const response = await fetch(
    `/v1/admin/rule-extraction-batches?${query}`,
    { headers: headers(false, true) },
  );
  const payload = await parseResponse<{
    batches?: AdminExtractionBatch[];
  }>(response);
  return payload.batches ?? [];
}

export async function listCharterImports(): Promise<CharterImportSummary[]> {
  const response = await fetch("/v1/admin/charter-imports?limit=100", {
    headers: headers(false, true),
  });
  const payload = await parseResponse<{
    imports?: CharterImportSummary[];
  }>(response);
  return payload.imports ?? [];
}

export async function getCharterImport(
  importId: string,
): Promise<CharterImportBatch> {
  const response = await fetch(
    `/v1/admin/charter-imports/${encodeURIComponent(importId)}`,
    { headers: headers(false, true) },
  );
  return parseResponse<CharterImportBatch>(response);
}

export async function searchCharterUniversities(
  query: string,
): Promise<CharterUniversity[]> {
  const params = new URLSearchParams({ query });
  const response = await fetch(`/v1/admin/universities?${params}`, {
    headers: headers(false, true),
  });
  const payload = await parseResponse<{
    universities?: CharterUniversity[];
  }>(response);
  return payload.universities ?? [];
}

export async function inferCharterMetadata(input: {
  fileName: string;
  mediaType: string;
  contentBase64: string;
  sourceURI?: string;
}): Promise<CharterMetadataInference> {
  const response = await fetch("/v1/admin/charter-imports:infer-metadata", {
    method: "POST",
    headers: headers(true, true),
    body: JSON.stringify({
      file_name: input.fileName,
      media_type: input.mediaType,
      content_base64: input.contentBase64,
      source_uri: input.sourceURI,
    }),
  });
  const payload = await parseResponse<Partial<CharterMetadataInference>>(
    response,
  );
  if (!payload.document) {
    throw new GatewayError("METADATA_DOCUMENT_MISSING", 500);
  }
  return {
    document: payload.document,
    duplicate: payload.duplicate,
  };
}

export async function importCharterBatch(input: {
  sourceChannel: "MANUAL_UPLOAD" | "BULK_IMPORT";
  manifest: Record<string, unknown>;
  files: Array<{
    fileName: string;
    mediaType: string;
    contentBase64: string;
  }>;
  packageBase64?: string;
  idempotencyKey: string;
}): Promise<CharterImportBatch> {
  const response = await fetch("/v1/admin/charter-imports", {
    method: "POST",
    headers: headers(true, true),
    body: JSON.stringify({
      source_channel: input.sourceChannel,
      manifest: input.manifest,
      files: input.files.map((file) => ({
        file_name: file.fileName,
        media_type: file.mediaType,
        content_base64: file.contentBase64,
      })),
      package_base64: input.packageBase64 ?? "",
      idempotency_key: input.idempotencyKey,
    }),
  });
  return parseResponse<CharterImportBatch>(response);
}

export async function parseCharterImport(
  importId: string,
  idempotencyKey: string,
): Promise<CharterImportBatch> {
  const response = await fetch(
    `/v1/admin/charter-imports/${encodeURIComponent(importId)}:parse`,
    {
      method: "POST",
      headers: headers(true, true),
      body: JSON.stringify({ idempotency_key: idempotencyKey }),
    },
  );
  return parseResponse<CharterImportBatch>(response);
}

export async function startCharterExtraction(
  importId: string,
  idempotencyKey: string,
): Promise<CharterImportBatch> {
  const response = await fetch(
    `/v1/admin/charter-imports/${encodeURIComponent(importId)}:start-extraction`,
    {
      method: "POST",
      headers: headers(true, true),
      body: JSON.stringify({ idempotency_key: idempotencyKey }),
    },
  );
  return parseResponse<CharterImportBatch>(response);
}

export async function voidCharterRevision(input: {
  revisionId: string;
  reason: string;
  idempotencyKey: string;
}): Promise<void> {
  const response = await fetch(
    `/v1/admin/charter-revisions/${encodeURIComponent(input.revisionId)}:void`,
    {
      method: "POST",
      headers: headers(true, true),
      body: JSON.stringify({
        reason: input.reason,
        idempotency_key: input.idempotencyKey,
      }),
    },
  );
  await parseResponse(response);
}

export async function getAdminBatch(batchId: string): Promise<{
  batch: AdminExtractionBatch;
  candidates: AdminExtractionCandidate[];
}> {
  const response = await fetch(
    `/v1/admin/rule-extraction-batches/${encodeURIComponent(batchId)}`,
    { headers: headers(false, true) },
  );
  const payload = await parseResponse<{
    batch?: AdminExtractionBatch;
    candidates?: AdminExtractionCandidate[];
  }>(response);
  if (!payload.batch) throw new Error("ADMIN_BATCH_EMPTY");
  return {
    batch: payload.batch,
    candidates: payload.candidates ?? [],
  };
}

export async function reviewAdminCandidate(
  candidateId: string,
  decision: "APPROVED" | "REJECTED",
  idempotencyKey: string,
): Promise<void> {
  const response = await fetch(
    `/v1/admin/rule-extraction-candidates/${encodeURIComponent(candidateId)}:review`,
    {
      method: "POST",
      headers: headers(true, true),
      body: JSON.stringify({
        candidate_id: candidateId,
        decision,
        idempotency_key: idempotencyKey,
      }),
    },
  );
  await parseResponse(response);
}

export async function reviseAdminCandidate(input: {
  candidateId: string;
  normalizedRule: Record<string, unknown>;
  reason: string;
  idempotencyKey: string;
}): Promise<{
  candidateId: string;
  compileStatus: string;
  compileReason: string;
  supersedesCandidateId: string;
  reviewPlanStale: boolean;
}> {
  const response = await fetch(
    `/v1/admin/rule-extraction-candidates/${encodeURIComponent(input.candidateId)}:revise`,
    {
      method: "POST",
      headers: headers(true, true),
      body: JSON.stringify({
        normalized_rule: input.normalizedRule,
        reason: input.reason,
        idempotency_key: input.idempotencyKey,
      }),
    },
  );
  const payload = await parseResponse<{
    candidate_id: string;
    compile_status: string;
    compile_reason: string;
    supersedes_candidate_id: string;
    review_plan_stale: boolean;
  }>(response);
  return {
    candidateId: payload.candidate_id,
    compileStatus: payload.compile_status,
    compileReason: payload.compile_reason,
    supersedesCandidateId: payload.supersedes_candidate_id,
    reviewPlanStale: payload.review_plan_stale,
  };
}

export async function promoteAdminCandidate(
  candidateId: string,
  idempotencyKey: string,
): Promise<{ ruleId: string; version: number }> {
  const response = await fetch(
    `/v1/admin/rule-extraction-candidates/${encodeURIComponent(candidateId)}:promote`,
    {
      method: "POST",
      headers: headers(true, true),
      body: JSON.stringify({
        candidate_id: candidateId,
        idempotency_key: idempotencyKey,
      }),
    },
  );
  return parseResponse<{ ruleId: string; version: number }>(response);
}

export async function attestAdminCoverage(input: {
  batchId: string;
  ruleType: string;
  scopeJson: string;
  notes: string;
  idempotencyKey: string;
}): Promise<void> {
  const response = await fetch(
    `/v1/admin/rule-extraction-batches/${encodeURIComponent(input.batchId)}:attest-coverage`,
    {
      method: "POST",
      headers: headers(true, true),
      body: JSON.stringify({
        batch_id: input.batchId,
        rule_type: input.ruleType,
        scope_json: input.scopeJson,
        notes: input.notes,
        idempotency_key: input.idempotencyKey,
      }),
    },
  );
  await parseResponse(response);
}

export async function getAdminRuleReviewPlan(
  batchId: string,
): Promise<AdminRuleReviewPlan | null> {
  const response = await fetch(
    `/v1/admin/rule-extraction-batches/${encodeURIComponent(batchId)}/review-plan`,
    { headers: headers(false, true) },
  );
  if (response.status === 404) {
    return null;
  }
  const payload = await parseResponse<{ plan?: AdminRuleReviewPlan }>(response);
  return payload.plan ?? null;
}

export async function resolveAdminBindingExceptionCluster(input: {
  clusterId: string;
  resolutionKind:
    | "ALIAS_TO_MAJOR"
    | "NO_PLAN_MATCH_CONFIRMED"
    | "MANUAL_REVIEW_REQUIRED";
  targetMajorName?: string;
  reason: string;
  idempotencyKey: string;
}): Promise<AdminBindingExceptionCluster> {
  const response = await fetch(
    `/v1/admin/binding-exception-clusters/${encodeURIComponent(input.clusterId)}:resolve`,
    {
      method: "POST",
      headers: headers(true, true),
      body: JSON.stringify({
        cluster_id: input.clusterId,
        resolution_kind: input.resolutionKind,
        target_major_name: input.targetMajorName ?? "",
        reason: input.reason,
        idempotency_key: input.idempotencyKey,
      }),
    },
  );
  const payload = await parseResponse<{
    cluster?: AdminBindingExceptionCluster;
  }>(response);
  if (!payload.cluster) throw new Error("BINDING_EXCEPTION_CLUSTER_EMPTY");
  return payload.cluster;
}

export async function prepareAdminRuleReview(
  batchId: string,
  policyVersion: string,
  idempotencyKey: string,
): Promise<AdminRuleReviewPlan> {
  const response = await fetch(
    `/v1/admin/rule-extraction-batches/${encodeURIComponent(batchId)}:prepare-review`,
    {
      method: "POST",
      headers: headers(true, true),
      body: JSON.stringify({
        batch_id: batchId,
        review_policy_version: policyVersion,
        idempotency_key: idempotencyKey,
      }),
    },
  );
  const payload = await parseResponse<{ plan?: AdminRuleReviewPlan }>(response);
  if (!payload.plan) throw new Error("ADMIN_REVIEW_PLAN_EMPTY");
  return payload.plan;
}

export async function submitAdminRuleReview(input: {
  planId: string;
  expectedRevision: number;
  expectedPlanSha256: string;
  decisions: Array<{
    taskId: string;
    decision: "APPROVED" | "REJECTED";
    reason?: string;
  }>;
  auditDispositions?: Array<{
    candidateId: string;
    disposition: "NO_RULE_REQUIRED" | "COVERED_BY_RULE" | "DATA_HANDLED";
    reason: string;
    coveredCandidateId?: string;
  }>;
  signoffs?: Array<{
    ruleType: string;
    scopeJson: string;
    notes: string;
  }>;
  idempotencyKey: string;
}): Promise<AdminRuleReviewPlan> {
  const response = await fetch(
    `/v1/admin/rule-review-plans/${encodeURIComponent(input.planId)}:submit`,
    {
      method: "POST",
      headers: headers(true, true),
      body: JSON.stringify({
        plan_id: input.planId,
        expected_revision: input.expectedRevision,
        expected_plan_sha256: input.expectedPlanSha256,
        decisions: input.decisions.map((decision) => ({
          task_id: decision.taskId,
          expected_plan_sha256: input.expectedPlanSha256,
          decision: decision.decision,
          reason: decision.reason ?? "",
        })),
        audit_dispositions: (input.auditDispositions ?? []).map(
          (disposition) => ({
            candidate_id: disposition.candidateId,
            expected_plan_sha256: input.expectedPlanSha256,
            disposition: disposition.disposition,
            reason: disposition.reason,
            covered_candidate_id: disposition.coveredCandidateId ?? "",
          }),
        ),
        signoffs: (input.signoffs ?? []).map((signoff) => ({
          rule_type: signoff.ruleType,
          scope_json: signoff.scopeJson,
          notes: signoff.notes,
        })),
        idempotency_key: input.idempotencyKey,
      }),
    },
  );
  const payload = await parseResponse<{ plan?: AdminRuleReviewPlan }>(response);
  if (!payload.plan) throw new Error("ADMIN_REVIEW_PLAN_EMPTY");
  return payload.plan;
}

export async function confirmAdminRuleScopeVerification(input: {
  planId: string;
  verificationId: string;
  expectedRevision: number;
  expectedPlanSha256: string;
  conclusion: "VERIFIED" | "REJECTED";
  notes?: string;
  idempotencyKey: string;
}): Promise<AdminRuleReviewPlan> {
  const response = await fetch(
    `/v1/admin/rule-review-plans/${encodeURIComponent(input.planId)}/scope-verifications/${encodeURIComponent(input.verificationId)}:confirm`,
    {
      method: "POST",
      headers: headers(true, true),
      body: JSON.stringify({
        plan_id: input.planId,
        verification_id: input.verificationId,
        expected_revision: input.expectedRevision,
        expected_plan_sha256: input.expectedPlanSha256,
        conclusion: input.conclusion,
        notes: input.notes ?? "",
        idempotency_key: input.idempotencyKey,
      }),
    },
  );
  const payload = await parseResponse<{ plan?: AdminRuleReviewPlan }>(response);
  if (!payload.plan) throw new Error("ADMIN_REVIEW_PLAN_EMPTY");
  return payload.plan;
}

export async function publishAdminRuleReview(input: {
  planId: string;
  idempotencyKey: string;
}): Promise<AdminRuleReviewPlan> {
  const response = await fetch(
    `/v1/admin/rule-review-plans/${encodeURIComponent(input.planId)}:publish`,
    {
      method: "POST",
      headers: headers(true, true),
      body: JSON.stringify({
        plan_id: input.planId,
        idempotency_key: input.idempotencyKey,
      }),
    },
  );
  const payload = await parseResponse<{ plan?: AdminRuleReviewPlan }>(response);
  if (!payload.plan) throw new Error("ADMIN_REVIEW_PLAN_EMPTY");
  return payload.plan;
}

export async function getAdminCharterRuleReview(
  batchId: string,
  docId = "",
): Promise<CharterRuleReview> {
  const query = new URLSearchParams();
  if (docId) query.set("doc_id", docId);
  const encodedQuery = query.toString();
  const suffix = encodedQuery ? `?${encodedQuery}` : "";
  const response = await fetch(
    `/v1/admin/charter-rule-reviews/${encodeURIComponent(batchId)}${suffix}`,
    { headers: headers(false, true) },
  );
  return parseResponse<CharterRuleReview>(response);
}

export async function listAvailableCharterRuleProvinces(
  batchId: string,
  docId: string,
): Promise<string[]> {
  const query = new URLSearchParams({
    batch_id: batchId,
    doc_id: docId,
  });
  const response = await fetch(
    `/v1/admin/charter-rule-sets/available-provinces?${query}`,
    { headers: headers(false, true) },
  );
  const payload = await parseResponse<{ provinces?: string[] }>(response);
  return payload.provinces ?? [];
}

export async function getLatestCharterRuleSet(
  batchId: string,
  docId: string,
): Promise<AdminCharterRuleSet | null> {
  const query = new URLSearchParams({
    batch_id: batchId,
    doc_id: docId,
  });
  const response = await fetch(
    `/v1/admin/charter-rule-sets/latest?${query}`,
    { headers: headers(false, true) },
  );
  const payload = await parseResponse<{
    rule_set?: AdminCharterRuleSet | null;
  }>(response);
  return payload.rule_set ?? null;
}

export async function approveCharterRuleSet(input: {
  batchId: string;
  docId: string;
  selectedProvinces: string[];
  idempotencyKey: string;
}): Promise<AdminCharterRuleSet> {
  const response = await fetch("/v1/admin/charter-rule-sets:approve", {
    method: "POST",
    headers: headers(true, true),
    body: JSON.stringify({
      batch_id: input.batchId,
      doc_id: input.docId,
      selected_provinces: input.selectedProvinces,
      idempotency_key: input.idempotencyKey,
    }),
  });
  return parseResponse<AdminCharterRuleSet>(response);
}

export async function getCharterRuleSetReadiness(
  ruleSetId: string,
): Promise<AdminCharterRuleSetReadiness> {
  const response = await fetch(
    `/v1/admin/charter-rule-sets/${encodeURIComponent(ruleSetId)}/readiness`,
    { headers: headers(false, true) },
  );
  return parseResponse<AdminCharterRuleSetReadiness>(response);
}

export async function listAdminCharterRuleSetViews(input: {
  applicationYear?: number;
  province?: string;
  universityId?: number;
  universityQuery?: string;
  includeHistory?: boolean;
}): Promise<AdminCharterRuleSetViewList> {
  const query = new URLSearchParams();
  if (input.applicationYear) {
    query.set("application_year", String(input.applicationYear));
  }
  if (input.province) query.set("province", input.province);
  if (input.universityId) {
    query.set("university_id", String(input.universityId));
  }
  if (input.universityQuery) {
    query.set("university_query", input.universityQuery);
  }
  if (input.includeHistory) query.set("include_history", "true");
  const response = await fetch(
    `/v1/admin/charter-rule-set-views?${query}`,
    { headers: headers(false, true) },
  );
  return parseResponse<AdminCharterRuleSetViewList>(response);
}

export async function getAdminCharterRuleSetProvinceView(
  ruleSetId: string,
  province: string,
): Promise<AdminCharterRuleSetProvinceDetail> {
  const response = await fetch(
    `/v1/admin/charter-rule-set-views/${encodeURIComponent(ruleSetId)}/provinces/${encodeURIComponent(province)}`,
    { headers: headers(false, true) },
  );
  return parseResponse<AdminCharterRuleSetProvinceDetail>(response);
}

export async function confirmAdminCharterRuleSetView(input: {
  ruleSetId: string;
  revision: number;
  rulesSha256: string;
  executionSnapshotSha256: string;
  selectedProvinces: string[];
  idempotencyKey: string;
}): Promise<AdminCharterRuleSetViewConfirmation> {
  const response = await fetch(
    `/v1/admin/charter-rule-sets/${encodeURIComponent(input.ruleSetId)}:confirm-view`,
    {
      method: "POST",
      headers: headers(true, true),
      body: JSON.stringify({
        revision: input.revision,
        rules_sha256: input.rulesSha256,
        execution_snapshot_sha256: input.executionSnapshotSha256,
        selected_provinces: input.selectedProvinces,
        idempotency_key: input.idempotencyKey,
      }),
    },
  );
  const payload = await parseResponse<{
    confirmation?: AdminCharterRuleSetViewConfirmation;
  }>(response);
  if (!payload.confirmation) {
    throw new Error("RULE_SET_VIEW_CONFIRMATION_EMPTY");
  }
  return payload.confirmation;
}

export async function confirmAdminCharterSpecialPlanNotOffered(input: {
  ruleSetId: string;
  templateId: string;
  province: string;
  applicationYear: number;
  rationale: string;
  idempotencyKey: string;
}): Promise<AdminCharterSpecialPlanNotOfferedConfirmationResult> {
  const response = await fetch(
    `/v1/admin/charter-rule-sets/${encodeURIComponent(input.ruleSetId)}/special-plan-not-offered`,
    {
      method: "POST",
      headers: headers(true, true),
      body: JSON.stringify({
        template_id: input.templateId,
        province: input.province,
        application_year: input.applicationYear,
        rationale: input.rationale,
        idempotency_key: input.idempotencyKey,
      }),
    },
  );
  return parseResponse<AdminCharterSpecialPlanNotOfferedConfirmationResult>(
    response,
  );
}

export async function reviewAdminCharterRuleSetHighRisk(input: {
  ruleSetId: string;
  executionSnapshotSha256: string;
  rationale: string;
  idempotencyKey: string;
}): Promise<AdminCharterRuleHighRiskReview> {
  const response = await fetch(
    `/v1/admin/charter-rule-sets/${encodeURIComponent(input.ruleSetId)}/high-risk-review`,
    {
      method: "POST",
      headers: headers(true, true),
      body: JSON.stringify({
        execution_snapshot_sha256: input.executionSnapshotSha256,
        rationale: input.rationale,
        idempotency_key: input.idempotencyKey,
      }),
    },
  );
  return parseResponse<AdminCharterRuleHighRiskReview>(response);
}

export async function publishCharterRuleSet(input: {
  ruleSetId: string;
  idempotencyKey: string;
}): Promise<AdminCharterRuleSetReadiness> {
  const response = await fetch(
    `/v1/admin/charter-rule-sets/${encodeURIComponent(input.ruleSetId)}:publish`,
    {
      method: "POST",
      headers: headers(true, true),
      body: JSON.stringify({
        reason: "发布章程规则集",
        idempotency_key: input.idempotencyKey,
      }),
    },
  );
  return parseResponse<AdminCharterRuleSetReadiness>(response);
}

export async function activateCharterRuleSetProvince(input: {
  ruleSetId: string;
  province: string;
  reason: string;
  idempotencyKey: string;
}): Promise<AdminCharterRuleSetReadiness> {
  const response = await fetch(
    `/v1/admin/charter-rule-sets/${encodeURIComponent(input.ruleSetId)}/provinces/${encodeURIComponent(input.province)}:activate`,
    {
      method: "POST",
      headers: headers(true, true),
      body: JSON.stringify({
        reason: input.reason,
        idempotency_key: input.idempotencyKey,
      }),
    },
  );
  return parseResponse<AdminCharterRuleSetReadiness>(response);
}

export async function suspendCharterRuleSetProvince(input: {
  ruleSetId: string;
  province: string;
  reason: string;
  idempotencyKey: string;
}): Promise<AdminCharterRuleSetReadiness> {
  const response = await fetch(
    `/v1/admin/charter-rule-sets/${encodeURIComponent(input.ruleSetId)}/provinces/${encodeURIComponent(input.province)}:suspend`,
    {
      method: "POST",
      headers: headers(true, true),
      body: JSON.stringify({
        reason: input.reason,
        idempotency_key: input.idempotencyKey,
      }),
    },
  );
  return parseResponse<AdminCharterRuleSetReadiness>(response);
}

export async function listAdminRuleProvinceProjections(
  ruleSetId: string,
): Promise<AdminRuleProvinceProjection[]> {
  const query = new URLSearchParams({ rule_set_id: ruleSetId });
  const response = await fetch(
    `/v1/admin/rule-province-projections?${query}`,
    { headers: headers(false, true) },
  );
  const payload = await parseResponse<{
    provinces?: AdminRuleProvinceProjection[];
  }>(response);
  return payload.provinces ?? [];
}

export async function listAdminRuleBindingSamples(
  ruleSetId: string,
  province = "",
  applicationYear = 0,
): Promise<AdminRuleBindingSample[]> {
  const query = new URLSearchParams({ rule_set_id: ruleSetId });
  if (province) query.set("province", province);
  if (applicationYear > 0) {
    query.set("application_year", String(applicationYear));
  }
  const response = await fetch(
    `/v1/admin/rule-binding-samples?${query}`,
    { headers: headers(false, true) },
  );
  const payload = await parseResponse<{
    samples?: AdminRuleBindingSample[];
  }>(response);
  return payload.samples ?? [];
}

export async function generateAdminRuleBindingSamples(input: {
  ruleSetId: string;
  province: string;
  applicationYear: number;
  policyVersion: string;
  idempotencyKey: string;
}): Promise<AdminRuleBindingSample[]> {
  const response = await fetch("/v1/admin/rule-binding-samples:generate", {
    method: "POST",
    headers: headers(true, true),
    body: JSON.stringify({
      rule_set_id: input.ruleSetId,
      province: input.province,
      application_year: input.applicationYear,
      policy_version: input.policyVersion,
      idempotency_key: input.idempotencyKey,
    }),
  });
  const payload = await parseResponse<{
    samples?: AdminRuleBindingSample[];
  }>(response);
  return payload.samples ?? [];
}

export async function reviewAdminRuleBindingSample(input: {
  sampleId: string;
  decision: "PASSED" | "FAILED";
  reason: string;
  idempotencyKey: string;
}): Promise<AdminRuleBindingSample> {
  const response = await fetch(
    `/v1/admin/rule-binding-samples/${encodeURIComponent(input.sampleId)}:review`,
    {
      method: "POST",
      headers: headers(true, true),
      body: JSON.stringify({
        decision: input.decision,
        reason: input.reason,
        idempotency_key: input.idempotencyKey,
      }),
    },
  );
  return parseResponse<AdminRuleBindingSample>(response);
}

export async function listAdminMajorClassResolutions(input: {
  universityQuery?: string;
  applicationYear?: number;
  status?: string;
  includeHistory?: boolean;
  limit?: number;
} = {}): Promise<AdminMajorClassResolution[]> {
  const query = new URLSearchParams();
  if (input.universityQuery?.trim()) {
    query.set("university_query", input.universityQuery.trim());
  }
  if ((input.applicationYear ?? 0) > 0) {
    query.set("application_year", String(input.applicationYear));
  }
  if (input.status) query.set("status", input.status);
  if (input.includeHistory) query.set("include_history", "true");
  if ((input.limit ?? 0) > 0) query.set("limit", String(input.limit));
  const suffix = query.size > 0 ? `?${query}` : "";
  const response = await fetch(
    `/v1/admin/major-class-resolutions${suffix}`,
    { headers: headers(false, true) },
  );
  const payload = await parseResponse<{
    items?: AdminMajorClassResolution[];
  }>(response);
  return payload.items ?? [];
}

export async function getAdminNationalMajorCatalog(input: {
  catalogVersion?: string;
} = {}): Promise<NationalMajorCatalogView> {
  const query = new URLSearchParams();
  if (input.catalogVersion?.trim()) {
    query.set("catalog_version", input.catalogVersion.trim());
  }
  const suffix = query.size > 0 ? `?${query}` : "";
  const response = await fetch(
    `/v1/admin/major-catalogs${suffix}`,
    { headers: headers(false, true) },
  );
  return parseResponse<NationalMajorCatalogView>(response);
}

export async function getAdminMajorClassResolutionHistory(input: {
  universityQuery?: string;
  applicationYear?: number;
  limit?: number;
} = {}): Promise<MajorClassResolutionHistoryView> {
  const query = new URLSearchParams();
  if (input.universityQuery?.trim()) {
    query.set("university_query", input.universityQuery.trim());
  }
  if ((input.applicationYear ?? 0) > 0) {
    query.set("application_year", String(input.applicationYear));
  }
  if ((input.limit ?? 0) > 0) query.set("limit", String(input.limit));
  const suffix = query.size > 0 ? `?${query}` : "";
  const response = await fetch(
    `/v1/admin/major-class-resolution-history${suffix}`,
    { headers: headers(false, true) },
  );
  return parseResponse<MajorClassResolutionHistoryView>(response);
}

export async function resolveAdminCharterRulePlanCheckContext(input: {
  ruleSetId: string;
  templateId: string;
  province: string;
  category: string;
  batch: string;
}): Promise<AdminCharterRulePlanCheckContext> {
  const query = new URLSearchParams({
    rule_set_id: input.ruleSetId,
    template_id: input.templateId,
    province: input.province,
    category: input.category,
    batch: input.batch,
  });
  const response = await fetch(
    `/v1/admin/charter-rule-plan-check-context?${query}`,
    { headers: headers(false, true) },
  );
  return parseResponse<AdminCharterRulePlanCheckContext>(response);
}

export async function decideAdminMajorClassResolution(input: {
  resolutionId: string;
  action: "CONFIRM" | "ADJUST" | "NOT_OFFERED" | "DEFER";
  memberMajorNames?: string[];
  note?: string;
  scopeKey?: string;
  idempotencyKey: string;
}): Promise<AdminMajorClassResolution> {
  const response = await fetch(
    `/v1/admin/major-class-resolutions/${encodeURIComponent(input.resolutionId)}:decide`,
    {
      method: "POST",
      headers: headers(true, true),
      body: JSON.stringify({
        action: input.action,
        member_major_names: input.memberMajorNames ?? [],
        note: input.note ?? "",
        scope_key: input.scopeKey ?? "",
        idempotency_key: input.idempotencyKey,
      }),
    },
  );
  return parseResponse<AdminMajorClassResolution>(response);
}

export async function listAdminSchoolMajorDirectories(input: {
  universityQuery?: string;
  applicationYear?: number;
  limit?: number;
} = {}): Promise<SchoolMajorDirectorySnapshot[]> {
  const query = new URLSearchParams();
  if (input.universityQuery?.trim()) {
    query.set("university_query", input.universityQuery.trim());
  }
  if ((input.applicationYear ?? 0) > 0) {
    query.set("application_year", String(input.applicationYear));
  }
  if ((input.limit ?? 0) > 0) {
    query.set("limit", String(input.limit));
  }
  const suffix = query.size > 0 ? `?${query}` : "";
  const response = await fetch(
    `/v1/admin/school-major-directories${suffix}`,
    { headers: headers(false, true) },
  );
  const payload = await parseResponse<{
    items?: SchoolMajorDirectorySnapshot[];
  }>(response);
  return payload.items ?? [];
}

export async function getAdminSchoolMajorDirectory(
  snapshotId: string,
): Promise<SchoolMajorDirectorySnapshotDetail> {
  const response = await fetch(
    `/v1/admin/school-major-directories/${encodeURIComponent(snapshotId)}`,
    { headers: headers(false, true) },
  );
  return parseResponse<SchoolMajorDirectorySnapshotDetail>(response);
}

export async function importAdminSchoolMajorDirectory(input: {
  universityId: number;
  applicationYear: number;
  fileName: string;
  mediaType: string;
  contentBase64: string;
  sourceUrl: string;
  sourceVersion?: string;
  fetchedAt: string;
  discoveryJobId?: string;
}): Promise<SchoolMajorDirectorySnapshotDetail> {
  const response = await fetch(
    "/v1/admin/school-major-directories:import",
    {
      method: "POST",
      headers: headers(true, true),
      body: JSON.stringify({
        university_id: input.universityId,
        application_year: input.applicationYear,
        file_name: input.fileName,
        media_type: input.mediaType,
        content_base64: input.contentBase64,
        source_url: input.sourceUrl,
        source_version: input.sourceVersion ?? "",
        fetched_at: input.fetchedAt,
        discovery_job_id: input.discoveryJobId ?? "",
      }),
    },
  );
  return parseResponse<SchoolMajorDirectorySnapshotDetail>(response);
}

export async function listAdminMajorCategoryDiscoveryJobs(input: {
  universityQuery?: string;
  applicationYear?: number;
  status?: string;
  limit?: number;
} = {}): Promise<MajorCategoryDiscoveryJob[]> {
  const query = new URLSearchParams();
  if (input.universityQuery?.trim()) {
    query.set("university_query", input.universityQuery.trim());
  }
  if ((input.applicationYear ?? 0) > 0) {
    query.set("application_year", String(input.applicationYear));
  }
  if (input.status) query.set("status", input.status);
  if ((input.limit ?? 0) > 0) {
    query.set("limit", String(input.limit));
  }
  const suffix = query.size > 0 ? `?${query}` : "";
  const response = await fetch(
    `/v1/admin/major-category-discovery-jobs${suffix}`,
    { headers: headers(false, true) },
  );
  const payload = await parseResponse<{
    items?: MajorCategoryDiscoveryJob[];
  }>(response);
  return payload.items ?? [];
}

export async function retryAdminMajorCategoryDiscoveryJob(input: {
  jobId: string;
  reason: string;
  idempotencyKey: string;
}): Promise<MajorCategoryDiscoveryJob> {
  const response = await fetch(
    `/v1/admin/major-category-discovery-jobs/${encodeURIComponent(input.jobId)}:retry`,
    {
      method: "POST",
      headers: headers(true, true),
      body: JSON.stringify({
        reason: input.reason,
        idempotency_key: input.idempotencyKey,
      }),
    },
  );
  return parseResponse<MajorCategoryDiscoveryJob>(response);
}

export async function recordAdminSchoolMajorDirectoryModelCandidates(input: {
  snapshotId: string;
  candidates: SchoolMajorDirectoryModelCandidate[];
}): Promise<SchoolMajorDirectorySnapshotDetail> {
  const response = await fetch(
    `/v1/admin/school-major-directories/${encodeURIComponent(input.snapshotId)}:model-candidates`,
    {
      method: "POST",
      headers: headers(true, true),
      body: JSON.stringify({ candidates: input.candidates }),
    },
  );
  return parseResponse<SchoolMajorDirectorySnapshotDetail>(response);
}

export async function listAdminAcademicUnitResolutions(input: {
  universityQuery?: string;
  applicationYear?: number;
  status?: string;
  includeHistory?: boolean;
  limit?: number;
} = {}): Promise<AdminAcademicUnitResolution[]> {
  const query = new URLSearchParams();
  if (input.universityQuery?.trim()) {
    query.set("university_query", input.universityQuery.trim());
  }
  if ((input.applicationYear ?? 0) > 0) {
    query.set("application_year", String(input.applicationYear));
  }
  if (input.status) query.set("status", input.status);
  if (input.includeHistory) query.set("include_history", "true");
  if ((input.limit ?? 0) > 0) query.set("limit", String(input.limit));
  const suffix = query.size > 0 ? `?${query}` : "";
  const response = await fetch(
    `/v1/admin/academic-unit-resolutions${suffix}`,
    { headers: headers(false, true) },
  );
  const payload = await parseResponse<{
    items?: AdminAcademicUnitResolution[];
  }>(response);
  return payload.items ?? [];
}

export async function decideAdminAcademicUnitResolution(input: {
  resolutionId: string;
  action: "CONFIRM" | "ADJUST" | "NOT_OFFERED";
  memberOfferings?: AcademicUnitPlanOffering[];
  province?: string;
  note?: string;
  idempotencyKey: string;
}): Promise<AdminAcademicUnitResolution> {
  const response = await fetch(
    `/v1/admin/academic-unit-resolutions/${encodeURIComponent(input.resolutionId)}:decide`,
    {
      method: "POST",
      headers: headers(true, true),
      body: JSON.stringify({
        action: input.action,
        member_offerings: input.memberOfferings ?? [],
        province: input.province ?? "",
        note: input.note ?? "",
        idempotency_key: input.idempotencyKey,
      }),
    },
  );
  return parseResponse<AdminAcademicUnitResolution>(response);
}

export async function submitAdminRuleExtractionFeedback(
  batchId: string,
  input: {
    doc_id: string;
    candidate_id?: string;
    feedback_kind:
      | "WRONG_RULE"
      | "MISSING_RULE"
      | "MISSING_ADVISORY";
    reason_code: string;
    review_note: string;
    clause_id?: string;
    clause_section?: string;
    clause_start?: number;
    clause_end?: number;
    clause_text?: string;
    clause_sha256?: string;
    semantic_rule_id?: string;
    source_unit_ids?: string[];
    clause_group_id?: string;
    evidence_ids?: string[];
    target_contract_version?:
      | "LEGACY_CLAUSE_V1"
      | "SOURCE_UNIT_FEEDBACK_V1";
    idempotency_key: string;
  },
): Promise<CharterRuleReview> {
  const response = await fetch(
    `/v1/admin/charter-rule-reviews/${encodeURIComponent(batchId)}/feedback`,
    {
      method: "POST",
      headers: headers(true, true),
      body: JSON.stringify(input),
    },
  );
  return parseResponse<CharterRuleReview>(response);
}

export async function completeAdminCharterRuleExtractionReview(input: {
  batchId: string;
  docId: string;
  idempotencyKey: string;
}): Promise<CharterRuleReview> {
  const response = await fetch(
    `/v1/admin/charter-rule-reviews/${encodeURIComponent(input.batchId)}:complete`,
    {
      method: "POST",
      headers: headers(true, true),
      body: JSON.stringify({
        doc_id: input.docId,
        idempotency_key: input.idempotencyKey,
      }),
    },
  );
  return parseResponse<CharterRuleReview>(response);
}

export async function reviewAdminCharterEligibilityAdvisory(input: {
  batchId: string;
  docId: string;
  advisoryId: string;
  decision: "APPROVED" | "REJECTED" | "IGNORED";
  reviewNote: string;
  idempotencyKey: string;
}): Promise<CharterEligibilityAdvisoryReviewResult> {
  return fetchAdminReview<CharterEligibilityAdvisoryReviewResult>(
    `/v1/admin/charter-rule-reviews/${encodeURIComponent(
      input.batchId,
    )}/advisories/${encodeURIComponent(input.advisoryId)}:review`,
    {
      method: "POST",
      headers: headers(true, true),
      body: JSON.stringify({
        doc_id: input.docId,
        decision: input.decision,
        review_note: input.reviewNote,
        idempotency_key: input.idempotencyKey,
      }),
    },
  );
}

export async function reviewAdminCharterGlobalHealthPrerequisite(input: {
  batchId: string;
  docId: string;
  prerequisiteId: string;
  decision:
    | "VERIFIED_NATIONAL_BASELINE"
    | "APPROVED_SCHOOL_SPECIFIC"
    | "REJECTED";
  rationale: string;
  idempotencyKey: string;
}): Promise<CharterGlobalHealthPrerequisiteReviewResult> {
  return fetchAdminReview<CharterGlobalHealthPrerequisiteReviewResult>(
    `/v1/admin/charter-rule-reviews/${encodeURIComponent(
      input.batchId,
    )}/global-health-prerequisites/${encodeURIComponent(
      input.prerequisiteId,
    )}:review`,
    {
      method: "POST",
      headers: headers(true, true),
      body: JSON.stringify({
        doc_id: input.docId,
        decision: input.decision,
        rationale: input.rationale,
        idempotency_key: input.idempotencyKey,
      }),
    },
  );
}

export async function createAdminCharterAdvisoryResolutionCase(input: {
  batchId: string;
  docId: string;
  advisoryId: string;
  caseKind: "POLICY_GOVERNANCE" | "PLAN_BINDING_RESOLUTION";
  reasonCode: string;
  rationale: string;
  idempotencyKey: string;
}): Promise<CharterAdvisoryResolutionCase> {
  return fetchAdminReview<CharterAdvisoryResolutionCase>(
    `/v1/admin/charter-rule-reviews/${encodeURIComponent(
      input.batchId,
    )}/advisories/${encodeURIComponent(
      input.advisoryId,
    )}/resolution-cases`,
    {
      method: "POST",
      headers: headers(true, true),
      body: JSON.stringify({
        doc_id: input.docId,
        case_kind: input.caseKind,
        reason_code: input.reasonCode,
        rationale: input.rationale,
        idempotency_key: input.idempotencyKey,
      }),
    },
  );
}

export async function transitionAdminCharterAdvisoryResolutionCase(input: {
  caseId: string;
  action: "START" | "RESOLVE" | "UNRESOLVABLE" | "REVIEW_ACCEPT" | "REOPEN";
  note: string;
  expectedDependencySha256: string;
  idempotencyKey: string;
}): Promise<CharterAdvisoryResolutionCase> {
  return fetchAdminReview<CharterAdvisoryResolutionCase>(
    `/v1/admin/advisory-resolution-cases/${encodeURIComponent(
      input.caseId,
    )}:transition`,
    {
      method: "POST",
      headers: headers(true, true),
      body: JSON.stringify({
        action: input.action,
        note: input.note,
        expected_dependency_sha256: input.expectedDependencySha256,
        idempotency_key: input.idempotencyKey,
      }),
    },
  );
}

export async function setAdminCharterPublicationSuspension(input: {
  batchId: string;
  docId: string;
  suspended: boolean;
  reason: string;
  expectedDependencySha256: string;
  idempotencyKey: string;
}): Promise<{
  batch_id: string;
  doc_id: string;
  active: boolean;
  reason: string;
  dependency_sha256: string;
  changed_by: string;
  changed_at: string;
}> {
  return fetchAdminReview(
    `/v1/admin/charter-rule-reviews/${encodeURIComponent(
      input.batchId,
    )}:publication-suspension`,
    {
      method: "POST",
      headers: headers(true, true),
      body: JSON.stringify({
        doc_id: input.docId,
        suspended: input.suspended,
        reason: input.reason,
        expected_dependency_sha256: input.expectedDependencySha256,
        idempotency_key: input.idempotencyKey,
      }),
    },
  );
}

export async function confirmAdminCharterRuleAllMajors(input: {
  batchId: string;
  candidateId: string;
  dependencySha256: string;
  planSnapshotSha256: string;
  rationale: string;
  idempotencyKey: string;
}): Promise<CharterRuleReview> {
  const response = await fetch(
    `/v1/admin/charter-rule-reviews/${encodeURIComponent(
      input.batchId,
    )}/candidates/${encodeURIComponent(
      input.candidateId,
    )}:confirm-all-majors`,
    {
      method: "POST",
      headers: headers(true, true),
      body: JSON.stringify({
        dependency_sha256: input.dependencySha256,
        plan_snapshot_sha256: input.planSnapshotSha256,
        rationale: input.rationale,
        idempotency_key: input.idempotencyKey,
      }),
    },
  );
  return parseResponse<CharterRuleReview>(response);
}

export async function setAdminCharterRuleSourceUnitDisposition(input: {
  batchId: string;
  docId: string;
  unitId: string;
  disposition:
    | "NO_RULE_EXPLAINED"
    | "OUT_OF_V1_SCOPE"
    | "MANUAL_EXCLUSION";
  reasonCode?: "PROFILE_FIELD_UNSUPPORTED" | "PLAN_MAJOR_NOT_OFFERED";
  rationale: string;
  affectedMajorNames?: string[];
  idempotencyKey: string;
}): Promise<CharterRuleReview> {
  const response = await fetch(
    `/v1/admin/charter-rule-reviews/${encodeURIComponent(
      input.batchId,
    )}/source-units/${encodeURIComponent(input.unitId)}:dispose`,
    {
      method: "POST",
      headers: headers(true, true),
      body: JSON.stringify({
        doc_id: input.docId,
        disposition: input.disposition,
        reason_code: input.reasonCode,
        rationale: input.rationale,
        affected_major_names: input.affectedMajorNames,
        idempotency_key: input.idempotencyKey,
      }),
    },
  );
  return parseResponse<CharterRuleReview>(response);
}

export async function retryAdminRuleReextractionJob(input: {
  jobId: string;
  idempotencyKey: string;
}): Promise<CharterRuleReview> {
  const response = await fetch(
    `/v1/admin/rule-reextraction-jobs/${encodeURIComponent(input.jobId)}:retry`,
    {
      method: "POST",
      headers: headers(true, true),
      body: JSON.stringify({ idempotency_key: input.idempotencyKey }),
    },
  );
  return parseResponse<CharterRuleReview>(response);
}

export async function publishAdminRuleExtractionSkill(input: {
  skillVersionId: string;
  idempotencyKey: string;
}): Promise<RuleExtractionSkill> {
  const response = await fetch(
    `/v1/admin/rule-extraction-skills/${encodeURIComponent(input.skillVersionId)}:publish`,
    {
      method: "POST",
      headers: headers(true, true),
      body: JSON.stringify({ idempotency_key: input.idempotencyKey }),
    },
  );
  return parseResponse<RuleExtractionSkill>(response);
}

export async function listAdminRules(
  releaseId: string,
): Promise<AdminRuleVersion[]> {
  const query = new URLSearchParams({
    release_id: releaseId,
    limit: "200",
    offset: "0",
  });
  const response = await fetch(`/v1/admin/rules?${query}`, {
    headers: headers(false, true),
  });
  const payload = await parseResponse<{
    rules?: AdminRuleVersion[];
  }>(response);
  return payload.rules ?? [];
}

export async function queryAdminEnrollmentPlans(input: {
  applicationYear?: number;
  province?: string;
  universityName?: string;
  category?: string;
  batch?: string;
  majorGroup?: string;
  programType?: string;
  majorNames?: string;
  page?: number;
  pageSize?: number;
}): Promise<EnrollmentPlanQueryResult> {
  const majorNames = Array.from(
    new Set(
      (input.majorNames ?? "")
        .split("、")
        .map((item) => item.trim())
        .filter(Boolean),
    ),
  );
  const response = await fetch("/v1/admin/enrollment-plans:query", {
    method: "POST",
    headers: headers(true, true),
    body: JSON.stringify({
      application_year: input.applicationYear ?? 0,
      province: input.province ?? "",
      university_name: input.universityName ?? "",
      category: input.category ?? "",
      batch: input.batch ?? "",
      major_group: input.majorGroup ?? "",
      plan_program_type: input.programType ?? "",
      major_names: majorNames,
      page: input.page ?? 1,
      page_size: input.pageSize ?? 20,
    }),
  });
  return parseResponse<EnrollmentPlanQueryResult>(response);
}

export async function transitionAdminRule(input: {
  ruleId: string;
  version: number;
  target: "REVIEWED" | "PUBLISHED" | "REVOKED";
  releaseId: string;
  reason?: string;
  idempotencyKey: string;
}): Promise<void> {
  const response = await fetch(
    `/v1/admin/rules/${encodeURIComponent(input.ruleId)}/versions/${input.version}:transition`,
    {
      method: "POST",
      headers: headers(true, true),
      body: JSON.stringify({
        rule_id: input.ruleId,
        version: input.version,
        target: input.target,
        release_id: input.releaseId,
        reason: input.reason ?? "",
        idempotency_key: input.idempotencyKey,
      }),
    },
  );
  await parseResponse(response);
}

export async function updateAccount(
  nickname: string,
): Promise<{ account: Account }> {
  const response = await fetch("/v1/account", {
    method: "PATCH",
    headers: headers(),
    body: JSON.stringify({ nickname }),
  });
  return parseResponse(response);
}

export async function updateExamContext(
  applicationYear: number,
  subjects: string[],
): Promise<{ account: Account }> {
  const response = await fetch("/v1/account/exam-context", {
    method: "PUT",
    headers: headers(),
    body: JSON.stringify({
      application_year: applicationYear,
      subjects,
    }),
  });
  return parseResponse(response);
}

export async function changePassword(
  currentPassword: string,
  newPassword: string,
): Promise<void> {
  const response = await fetch("/v1/account/password:change", {
    method: "POST",
    headers: headers(),
    body: JSON.stringify({
      current_password: currentPassword,
      new_password: newPassword,
    }),
  });
  await parseResponse(response);
}

export async function regenerateRecoveryCodes(
  currentPassword: string,
): Promise<string[]> {
  const response = await fetch("/v1/account/recovery-codes:regenerate", {
    method: "POST",
    headers: headers(),
    body: JSON.stringify({ current_password: currentPassword }),
  });
  const payload = await parseResponse<{ recoveryCodes?: string[] }>(response);
  return payload.recoveryCodes ?? [];
}

export async function deleteAccount(
  currentPassword: string,
  confirmation: string,
): Promise<void> {
  const response = await fetch("/v1/account:delete", {
    method: "POST",
    headers: headers(),
    body: JSON.stringify({
      current_password: currentPassword,
      confirmation,
    }),
  });
  await parseResponse(response);
}

export async function revokeSensitiveConsent(): Promise<number> {
  const response = await fetch("/v1/account/consents/sensitive:revoke", {
    method: "POST",
    headers: headers(),
    body: "{}",
  });
  const payload = await parseResponse<{ revokedCount?: number }>(response);
  return payload.revokedCount ?? 0;
}

export async function grantSensitiveConsent(): Promise<string> {
  const response = await fetch("/v1/account/consents/sensitive:grant", {
    method: "POST",
    headers: headers(),
    body: "{}",
  });
  const payload = await parseResponse<{ policyVersion?: string }>(response);
  return payload.policyVersion ?? "";
}

export async function listWishlists(
  status = "",
  offset = 0,
  limit = 20,
): Promise<WishlistListResult> {
  const query = new URLSearchParams({
    limit: String(limit),
    offset: String(offset),
  });
  if (status) query.set("status", status);
  const response = await fetch(`/v1/wishlists?${query}`, {
    headers: headers(false),
  });
  const payload = await parseResponse<{
    wishlists?: WishlistSummary[];
    personalizedContentBlocked?: boolean;
    personalizedContentBlockReason?: string;
  }>(response);
  return {
    items: payload.wishlists ?? [],
    personalizedContentBlocked: Boolean(
      payload.personalizedContentBlocked,
    ),
    personalizedContentBlockReason:
      payload.personalizedContentBlockReason ?? "",
  };
}

export async function listWishlistHistory(
  resultVersion: string,
): Promise<WishlistHistoryResult> {
  const response = await fetch(
    `/v1/results/${encodeURIComponent(resultVersion)}/wishlist-history`,
    { headers: headers(false) },
  );
  const payload = await parseResponse<{
    drafts?: WishlistHistoryDraft[];
    personalizedContentBlocked?: boolean;
    personalizedContentBlockReason?: string;
  }>(response);
  return {
    drafts: payload.drafts ?? [],
    personalizedContentBlocked: Boolean(
      payload.personalizedContentBlocked,
    ),
    personalizedContentBlockReason:
      payload.personalizedContentBlockReason ?? "",
  };
}

export async function restoreWishlistDraftVersion(
  resultVersion: string,
  draftVersion: number,
  idempotencyKey: string,
): Promise<WishlistDraft> {
  const response = await fetch(
    `/v1/results/${encodeURIComponent(resultVersion)}/wishlist-draft:restore`,
    {
      method: "POST",
      headers: headers(),
      body: JSON.stringify({
        result_version: resultVersion,
        draft_version: draftVersion,
        idempotency_key: idempotencyKey,
      }),
    },
  );
  const payload = await parseResponse<{ draft?: WishlistDraft }>(response);
  const draft = normalizeWishlistDraft(payload.draft);
  if (!draft) throw new Error("DRAFT_RESTORE_EMPTY");
  return draft;
}

export async function deleteWishlist(
  resultVersion: string,
  requestId: string,
): Promise<void> {
  const response = await fetch(
    `/v1/results/${encodeURIComponent(resultVersion)}/wishlist:delete`,
    {
      method: "POST",
      headers: headers(),
      body: JSON.stringify({
        result_version: resultVersion,
        request_id: requestId,
      }),
    },
  );
  await parseResponse(response);
}

export async function createPlan(
  profile: StructuredProfileForm,
  idempotencyKey: string,
  messages: ChatMessageView[] = [],
  sessionId = "",
  pendingEligibilityTarget?: EligibilityCheckTarget | null,
): Promise<CreatePlanReply> {
  const response = await fetch("/v1/plans", {
    method: "POST",
    headers: headers(),
    body: JSON.stringify({
      user_text: JSON.stringify({
        task_kind: "GENERATE_PLAN",
        session_id: sessionId,
        profile_input: {
          province: profile.province,
          application_year: profile.applicationYear,
          category: profile.category,
          batch: profile.batch,
          score: profile.score,
          subjects: profile.subjects,
          risk_appetite: profile.riskAppetite,
          priority_dims: profile.priorityDims,
          interests: profile.interests,
          preferred_cities: profile.preferredCities,
          preferred_tiers: profile.preferredTiers,
          required_provinces: profile.requiredProvinces,
          excluded_provinces: profile.excludedProvinces,
          required_cities: profile.requiredCities,
          excluded_cities: profile.excludedCities,
          required_tiers: profile.requiredTiers,
          required_major_names: profile.requiredMajorNames,
          required_major_keywords: profile.requiredMajorKeywords,
          excluded_major_keywords: profile.excludedMajorKeywords,
          excluded_major_names: profile.excludedMajorNames,
          excluded_universities: profile.excludedUniversities,
        },
        messages: messages.map((message) => ({
          client_message_id: message.messageId,
          role: message.role,
          kind: message.kind,
          content: message.content,
        })),
        pending_eligibility_target: pendingEligibilityTarget
          ? {
              university_code: pendingEligibilityTarget.universityCode,
              university_name: pendingEligibilityTarget.universityName,
              major_group: pendingEligibilityTarget.majorGroup,
              school_id: pendingEligibilityTarget.schoolId ?? "",
            }
          : null,
        idempotency_key: idempotencyKey,
      }),
    }),
  });
  return parseResponse<CreatePlanReply>(response);
}

export async function resolveProfileScope(input: {
  sessionId?: string;
  text?: string;
  province?: string;
  applicationYear?: number;
  category?: string;
  batch?: string;
  profile?: unknown;
}): Promise<ProfileScopeResolution> {
  const response = await fetch("/v1/profile-scope:resolve", {
    method: "POST",
    headers: headers(),
    body: JSON.stringify({
      session_id: input.sessionId ?? "",
      text: input.text ?? "",
      province: input.province ?? "",
      application_year: input.applicationYear ?? 0,
      category: input.category ?? "",
      batch: input.batch ?? "",
      profile: input.profile ?? null,
    }),
  });
  return parseResponse<ProfileScopeResolution>(response);
}

export async function createNaturalLanguagePlan(
  text: string,
  idempotencyKey: string,
): Promise<CreatePlanReply> {
  const response = await fetch("/v1/plans", {
    method: "POST",
    headers: headers(),
    body: JSON.stringify({
      natural_language_input: { text },
      idempotency_key: idempotencyKey,
    }),
  });
  return parseResponse<CreatePlanReply>(response);
}

export type IntakeAnswer =
  | { naturalLanguageAnswer: { text: string } }
  | { answerFields: { fields: Record<string, ProfileFieldView> } }
  | { rejectOrEditProfile: { patch: Record<string, ProfileFieldView> } };

export type GlobalHealthAnswer = "NONE" | "PRESENT" | "UNSURE";
export type GlobalHealthStateAnswer = GlobalHealthAnswer | "CLEAR";

export async function getGlobalHealthPrerequisiteState(): Promise<GlobalHealthPrerequisiteView> {
  const response = await fetch(
    "/v1/account/global-health-prerequisite",
    { headers: headers(false) },
  );
  return parseResponse<GlobalHealthPrerequisiteView>(response);
}

export async function submitGlobalHealthPrerequisiteAnswer(
  answer: GlobalHealthStateAnswer,
  idempotencyKey: string,
): Promise<GlobalHealthPrerequisiteView> {
  const response = await fetch(
    "/v1/account/global-health-prerequisite:answer",
    {
      method: "POST",
      headers: headers(),
      body: JSON.stringify({
        answer,
        idempotencyKey,
      }),
    },
  );
  return parseResponse<GlobalHealthPrerequisiteView>(response);
}

export async function answerGlobalHealthPrerequisite(command: {
  runId: string;
  interruptId: string;
  expectedStateVersion: number;
  profileVersion?: string;
  idempotencyKey: string;
  answer: GlobalHealthAnswer;
}): Promise<{
  runId: string;
  sessionId: string;
  state: "QUEUED" | "BLOCKED" | string;
  stage: string;
}> {
  const response = await fetch(
    `/v1/runs/${encodeURIComponent(command.runId)}:resume`,
    {
      method: "POST",
      headers: headers(),
      body: JSON.stringify({
        runId: command.runId,
        interruptId: command.interruptId,
        expectedStateVersion: command.expectedStateVersion,
        profileVersion: command.profileVersion ?? "",
        idempotencyKey: command.idempotencyKey,
        globalHealthPrerequisiteAnswer: {
          answer: command.answer,
        },
      }),
    },
  );
  return parseResponse(response);
}

export async function resumeIntake(
  command: {
    runId: string;
    interruptId: string;
    expectedStateVersion: number;
    profileVersion: string;
    idempotencyKey: string;
  },
  answer: IntakeAnswer,
): Promise<CreatePlanReply> {
  const response = await fetch(`/v1/runs/${encodeURIComponent(command.runId)}:resume`, {
    method: "POST",
    headers: headers(),
    body: JSON.stringify({ ...command, ...answer }),
  });
  return parseResponse<CreatePlanReply>(response);
}

export async function listSessions(): Promise<SessionSummary[]> {
  const response = await fetch("/v1/sessions?limit=20", {
    headers: headers(false),
  });
  const payload = await parseResponse<{ sessions?: SessionSummary[] }>(response);
  return payload.sessions ?? [];
}

export async function getSession(sessionId: string): Promise<ChatSessionDetail> {
  const response = await fetch(
    `/v1/sessions/${encodeURIComponent(sessionId)}`,
    { headers: headers(false) },
  );
  return parseResponse<ChatSessionDetail>(response);
}

export async function sendConversationMessage(
  sessionId: string,
  profile: StructuredProfileForm,
  parentResultVersion: string,
  messageText: string,
  idempotencyKey: string,
  regionAnswer?: RegionAnswer,
): Promise<ConversationReply> {
  const response = await fetch(
    `/v1/sessions/${encodeURIComponent(sessionId)}/messages`,
    {
      method: "POST",
      headers: headers(),
      body: JSON.stringify({
        session_id: sessionId,
        profile_input: {
          province: profile.province,
          application_year: profile.applicationYear,
          category: profile.category,
          batch: profile.batch,
          score: profile.score,
          subjects: profile.subjects,
          risk_appetite: profile.riskAppetite,
          priority_dims: profile.priorityDims,
          interests: profile.interests,
          preferred_cities: profile.preferredCities,
          preferred_tiers: profile.preferredTiers,
        required_provinces: profile.requiredProvinces,
        excluded_provinces: profile.excludedProvinces,
          required_cities: profile.requiredCities,
          excluded_cities: profile.excludedCities,
          required_tiers: profile.requiredTiers,
        required_major_names: profile.requiredMajorNames,
          required_major_keywords: profile.requiredMajorKeywords,
          excluded_major_keywords: profile.excludedMajorKeywords,
          excluded_major_names: profile.excludedMajorNames,
          excluded_universities: profile.excludedUniversities,
        },
        parent_result_version: parentResultVersion,
        message_text: messageText,
        idempotency_key: idempotencyKey,
        region_answer: regionAnswer
          ? {
              clarification_id: regionAnswer.clarificationId,
              provinces: regionAnswer.provinces,
              preset_ids: regionAnswer.presetIds,
              catalog_version: regionAnswer.catalogVersion,
              cancel_region_restriction:
                regionAnswer.cancelRegionRestriction,
            }
          : undefined,
      }),
    },
  );
  return parseResponse<ConversationReply>(response);
}

export async function submitRegionAnswer(
  sessionId: string,
  command: {
    runId: string;
    interruptId: string;
    expectedStateVersion: number;
    profileVersion: string;
    idempotencyKey: string;
    answer: RegionAnswer;
  },
): Promise<{ runId: string; sessionId: string; status: string }> {
  const response = await fetch(
    `/v1/plans/${encodeURIComponent(sessionId)}/profile:confirm`,
    {
      method: "POST",
      headers: headers(),
      body: JSON.stringify({
        profile_json: JSON.stringify({
          run_id: command.runId,
          interrupt_id: command.interruptId,
          expected_state_version: command.expectedStateVersion,
          profile_version: command.profileVersion,
          idempotency_key: command.idempotencyKey,
          answer: {
            type: "SELECT_PROVINCES",
            clarification_id: command.answer.clarificationId,
            provinces: command.answer.provinces,
            selected_preset_ids: command.answer.presetIds,
            region_catalog_version: command.answer.catalogVersion,
            cancel_region_restriction:
              command.answer.cancelRegionRestriction,
          },
        }),
      }),
    },
  );
  return parseResponse(response);
}

export async function createPolicyQuery(
  query: PolicyQueryForm,
  idempotencyKey: string,
): Promise<CreatePlanReply> {
  const response = await fetch("/v1/policy-queries", {
    method: "POST",
    headers: headers(),
    body: JSON.stringify({
      query_text: query.queryText,
      province: query.province,
      application_year: query.applicationYear,
      category: query.category,
      batch: query.batch,
      school_ids: query.schoolIds
        .split(",")
        .map((value) => value.trim())
        .filter(Boolean),
      document_types: query.documentTypes
        .split(",")
        .map((value) => value.trim())
        .filter(Boolean),
      mode: query.mode,
      session_id: query.sessionId ?? "",
      idempotency_key: idempotencyKey,
    }),
  });
  return parseResponse<CreatePlanReply>(response);
}

export async function resumeReadonlyInquiryClarification(command: {
  runId: string;
  interruptId: string;
  expectedStateVersion: number;
  text: string;
  idempotencyKey: string;
}): Promise<CreatePlanReply> {
  const response = await fetch(
    `/v1/runs/${encodeURIComponent(command.runId)}:resume`,
    {
      method: "POST",
      headers: headers(),
      body: JSON.stringify({
        runId: command.runId,
        interruptId: command.interruptId,
        expectedStateVersion: command.expectedStateVersion,
        idempotencyKey: command.idempotencyKey,
        naturalLanguageAnswer: {
          text: command.text,
        },
      }),
    },
  );
  return parseResponse<CreatePlanReply>(response);
}

export async function getRun(runId: string): Promise<RunView> {
  const response = await fetch(`/v1/runs/${encodeURIComponent(runId)}`, {
    headers: headers(false),
  });
  return parseResponse<RunView>(response);
}

export async function confirmRunHandoff(
  handoffId: string,
  idempotencyKey: string,
): Promise<{
  handoffId: string;
  sessionId: string;
  runId: string;
  taskKind: string;
  status: string;
  replayed: boolean;
}> {
  const response = await fetch(
    `/v1/run-handoffs/${encodeURIComponent(handoffId)}:confirm`,
    {
      method: "POST",
      headers: headers(),
      body: JSON.stringify({
        idempotencyKey,
      }),
    },
  );
  return parseResponse(response);
}

export async function getWishlistDraft(
  resultVersion: string,
): Promise<WishlistDraftReadResult> {
  const response = await fetch(
    `/v1/results/${encodeURIComponent(resultVersion)}/wishlist-draft`,
    { headers: headers(false) },
  );
  const payload = await parseResponse<{
    draft?: WishlistDraft;
    personalizedContentBlocked?: boolean;
    personalizedContentBlockReason?: string;
  }>(response);
  return {
    draft: normalizeWishlistDraft(payload.draft),
    personalizedContentBlocked: Boolean(
      payload.personalizedContentBlocked,
    ),
    personalizedContentBlockReason:
      payload.personalizedContentBlockReason ?? "",
  };
}

export async function saveWishlistDraft(
  resultVersion: string,
  expectedVersion: number,
  idempotencyKey: string,
  groups: WishlistDraftGroup[],
): Promise<WishlistDraft> {
  const response = await fetch(
    `/v1/results/${encodeURIComponent(resultVersion)}/wishlist-draft`,
    {
      method: "POST",
      headers: headers(),
      body: JSON.stringify({
        result_version: resultVersion,
        expected_version: expectedVersion,
        idempotency_key: idempotencyKey,
        groups: groups.map((group) => ({
          university_code: group.universityCode,
          major_group: group.majorGroup,
          major_codes: group.majorCodes,
        })),
      }),
    },
  );
  const payload = await parseResponse<{ draft?: WishlistDraft }>(response);
  const draft = normalizeWishlistDraft(payload.draft);
  if (!draft) throw new Error("DRAFT_SAVE_EMPTY");
  return draft;
}

export async function previewWishlistDraftRisk(
  resultVersion: string,
  groups: WishlistDraftGroup[],
): Promise<WishlistDraftRiskPreview> {
  const response = await fetch(
    `/v1/results/${encodeURIComponent(resultVersion)}/wishlist-draft:preview-risk`,
    {
      method: "POST",
      headers: headers(),
      body: JSON.stringify({
        result_version: resultVersion,
        groups: groups.map((group) => ({
          university_code: group.universityCode,
          major_group: group.majorGroup,
          major_codes: group.majorCodes,
        })),
      }),
    },
  );
  return parseResponse<WishlistDraftRiskPreview>(response);
}

function normalizeWishlistDraft(
  draft: WishlistDraft | undefined,
): WishlistDraft | null {
  if (!draft) return null;
  return {
    ...draft,
    draftVersion: Number(draft.draftVersion),
  };
}

export async function confirmProfile(
  sessionId: string,
  command: {
    runId: string;
    interruptId: string;
    expectedStateVersion: number;
    profileVersion: string;
    idempotencyKey: string;
  },
): Promise<{ runId: string; sessionId: string; status: string }> {
  const response = await fetch(
    `/v1/plans/${encodeURIComponent(sessionId)}/profile:confirm`,
    {
      method: "POST",
      headers: headers(),
      body: JSON.stringify({
        profile_json: JSON.stringify({
          run_id: command.runId,
          interrupt_id: command.interruptId,
          expected_state_version: command.expectedStateVersion,
          profile_version: command.profileVersion,
          idempotency_key: command.idempotencyKey,
          answer: { type: "CONFIRM_PROFILE" },
        }),
      }),
    },
  );
  return parseResponse(response);
}

export async function answerEligibilityBackfill(
  sessionId: string,
  command: {
    runId: string;
    interruptId: string;
    expectedStateVersion: number;
    profileVersion: string;
    idempotencyKey: string;
    fields?: Record<string, ProfileFieldView>;
    declineFieldKeys?: string[];
  },
): Promise<{ runId: string; sessionId: string; status: string }> {
  const answer = command.declineFieldKeys
    ? {
        type: "DECLINE_FIELDS",
        field_keys: command.declineFieldKeys,
      }
    : {
        type: "ANSWER_FIELDS",
        fields: Object.fromEntries(
          Object.entries(command.fields ?? {}).map(([key, field]) => [
            key,
            {
              state: field.state,
              source: field.source,
              value:
                field.stringList?.values ??
                field.intValue ??
                field.stringValue,
            },
          ]),
        ),
      };
  const response = await fetch(
    `/v1/plans/${encodeURIComponent(sessionId)}/profile:backfill`,
    {
      method: "POST",
      headers: headers(),
      body: JSON.stringify({
        backfill_json: JSON.stringify({
          run_id: command.runId,
          interrupt_id: command.interruptId,
          expected_state_version: command.expectedStateVersion,
          profile_version: command.profileVersion,
          idempotency_key: command.idempotencyKey,
          answer,
        }),
      }),
    },
  );
  return parseResponse(response);
}

export async function cancelRun(
  runId: string,
  idempotencyKey: string,
): Promise<CancelReceipt> {
  const response = await fetch(
    `/v1/runs/${encodeURIComponent(runId)}:cancel`,
    {
      method: "POST",
      headers: headers(),
      body: JSON.stringify({ idempotency_key: idempotencyKey }),
    },
  );
  return parseResponse<CancelReceipt>(response);
}

export interface EventStreamOptions {
  runId: string;
  afterEventSeq: number;
  signal: AbortSignal;
  onEvent: (event: RunEvent) => void;
  onConnectionChange?: (connected: boolean) => void;
  onError?: (error: Error) => void;
}

export async function subscribeRunEvents(
  options: EventStreamOptions,
): Promise<void> {
  let cursor = options.afterEventSeq;
  while (!options.signal.aborted) {
    try {
      const response = await fetch(
        `/v1/runs/${encodeURIComponent(options.runId)}/events?after_event_seq=${cursor}`,
        {
          headers: {
            ...headers(false),
            Accept: "text/event-stream",
          },
          signal: options.signal,
        },
      );
      if (!response.ok) {
        throw await toGatewayError(response);
      }
      options.onConnectionChange?.(true);
      cursor = await consumeEventStream(response, cursor, (event) => {
        // 每帧推进游标，随后断流也不会从本次连接起点重复回放。
        cursor = Math.max(cursor, Number(event.eventSeq));
        options.onEvent(event);
      });
      options.onConnectionChange?.(false);
      if (options.signal.aborted) return;
      await delay(250, options.signal);
    } catch (error) {
      if (options.signal.aborted) return;
      options.onConnectionChange?.(false);
      options.onError?.(error instanceof Error ? error : new Error(String(error)));
      await delay(500, options.signal);
    }
  }
}

async function toGatewayError(response: Response): Promise<GatewayError> {
  let message = `gateway ${response.status}`;
  try {
    const body = await response.json();
    message = body.message || body.reason || message;
  } catch {
    // Keep HTTP status fallback.
  }
  return new GatewayError(message, response.status);
}

async function consumeEventStream(
  response: Response,
  initialCursor: number,
  onEvent: (event: RunEvent) => void,
): Promise<number> {
  if (!response.body) throw new Error("SSE response body unavailable");
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let cursor = initialCursor;
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n");
    let boundary = buffer.indexOf("\n\n");
    while (boundary >= 0) {
      const frame = buffer.slice(0, boundary);
      buffer = buffer.slice(boundary + 2);
      const parsed = parseEventFrame(frame);
      if (parsed && Number(parsed.eventSeq) > cursor) {
        cursor = Number(parsed.eventSeq);
        onEvent(parsed);
      }
      boundary = buffer.indexOf("\n\n");
    }
  }
  return cursor;
}

function parseEventFrame(frame: string): RunEvent | null {
  const dataLines = frame
    .split("\n")
    .filter((line) => line.startsWith("data:"))
    .map((line) => line.slice(5).trimStart());
  if (dataLines.length === 0) return null;
  return JSON.parse(dataLines.join("\n")) as RunEvent;
}

function delay(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
    const timer = window.setTimeout(resolve, ms);
    signal.addEventListener(
      "abort",
      () => {
        window.clearTimeout(timer);
        resolve();
      },
      { once: true },
    );
  });
}
