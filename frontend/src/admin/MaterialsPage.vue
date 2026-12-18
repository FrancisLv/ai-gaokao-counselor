<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from "vue";

import {
  GatewayError,
  getAdminSession,
  getCharterImport,
  inferCharterMetadata,
  importCharterBatch,
  listCharterImports,
  parseCharterImport,
  startCharterExtraction,
  voidCharterRevision,
} from "../api/gateway";
import type {
  AdminSession,
  CharterImportBatch,
  CharterImportItem,
  CharterImportMaterial,
  CharterImportSummary,
  CharterDuplicateInspection,
} from "../api/types";
import OperationErrorDialog from "../components/OperationErrorDialog.vue";
import {
  loginHrefFor,
  operationErrorFrom,
  useOperationErrorDialog,
} from "../components/operationError";
import AdminHeader from "./AdminHeader.vue";

type MaterialDialogAction = "parse" | "extract" | "void" | "";
type CurrentMaterial = CharterImportMaterial & {
  import_id: string;
};
type PendingDuplicateUpload = {
  file: File;
  contentBase64: string;
  manifestDocument: Record<string, unknown>;
  duplicate: CharterDuplicateInspection;
};
const extractionPollIntervalMs = 3000;

const session = ref<AdminSession>({ roles: [] });
const imports = ref<CharterImportSummary[]>([]);
const selected = ref<CharterImportBatch | null>(null);
const selectedMaterial = ref<CurrentMaterial | null>(null);
const selectedFile = ref<File | null>(null);
const packageFile = ref<File | null>(null);
const sourceURI = ref("");
const correctionRevisionID = ref("");
const busy = ref(false);
const notice = ref("");
const authRequired = ref(false);
const uploadValidationError = ref("");
const packageValidationError = ref("");
const uploadMode = ref<"single" | "batch">("single");
const batchQuery = ref("");
const dialogAction = ref<MaterialDialogAction>("");
const dialogResult = ref<{
  success: boolean;
  title?: string;
  message: string;
  technical?: string;
} | null>(null);
const duplicateUpload = ref<PendingDuplicateUpload | null>(null);
const voidReason = ref("");
const voidRevisionID = ref("");
let extractionPollTimer: ReturnType<typeof setInterval> | null = null;
let extractionPollInFlight = false;
let extractionPollFailures = 0;
const {
  operationError,
  showOperationError,
  clearOperationError,
} = useOperationErrorDialog({
  loginHref: loginHrefFor("admin"),
});

const canReview = computed(() =>
  session.value.roles.includes("RULE_REVIEWER"),
);
const currentMaterials = computed<CurrentMaterial[]>(() => {
  const materials = new Map<string, CurrentMaterial>();
  for (const item of imports.value) {
    if (item.materials?.length) {
      for (const material of item.materials) {
        if (material.is_current) {
          materials.set(material.charter_id, {
            ...material,
            import_id: item.import_id,
          });
        }
      }
      continue;
    }
    if (["SUPERSEDED", "VOIDED"].includes(item.status)) continue;
    const title =
      item.document_titles?.[0] ??
      item.university_names?.[0] ??
      item.import_id;
    materials.set(`legacy:${item.import_id}`, {
      charter_id: `legacy:${item.import_id}`,
      revision_id: "",
      file_name: title,
      title,
      university_id: 0,
      university_name: item.university_names?.join("、") ?? "",
      application_year: 0,
      status: item.status,
      created_at: item.created_at,
      is_current: true,
      import_id: item.import_id,
    });
  }
  return [...materials.values()].sort((left, right) =>
    right.created_at.localeCompare(left.created_at),
  );
});
const filteredMaterials = computed(() => {
  const query = batchQuery.value.trim().toLowerCase();
  if (!query) return currentMaterials.value;
  return currentMaterials.value.filter((item) =>
    [
      item.import_id,
      item.university_name,
      item.title,
      stateLabel(item.status),
      item.status,
    ]
      .join(" ")
      .toLowerCase()
      .includes(query),
  );
});
const totalFileCount = computed(() =>
  currentMaterials.value.length,
);
const attentionCount = computed(
  () =>
    currentMaterials.value.filter((item) =>
      ["UNVERIFIED_SOURCE", "OCR_PENDING", "PARTIAL", "FAILED"].includes(
        item.status,
      ),
    ).length,
);
const readyForReviewCount = computed(
  () =>
    currentMaterials.value.filter((item) => item.status === "REVIEW_READY")
      .length,
);
const selectedItems = computed(() => {
  const items = selected.value?.items ?? [];
  const material = selectedMaterial.value;
  if (!material || material.charter_id.startsWith("legacy:")) return items;
  const exact = items.filter(
    (item) => item.revision_id === material.revision_id,
  );
  return exact.length ? exact : items;
});

function materialHistory(material: CurrentMaterial): CurrentMaterial[] {
  if (material.charter_id.startsWith("legacy:")) return [];
  const history: CurrentMaterial[] = [];
  for (const item of imports.value) {
    for (const candidate of item.materials ?? []) {
      if (
        candidate.charter_id === material.charter_id &&
        !candidate.is_current
      ) {
        history.push({
          ...candidate,
          import_id: item.import_id,
        });
      }
    }
  }
  return history.sort((left, right) =>
    right.created_at.localeCompare(left.created_at),
  );
}

function materialDisplayTitle(material: CurrentMaterial): string {
  return material.title || material.file_name || material.university_name;
}

function materialDisplayMeta(material: CurrentMaterial): string {
  const parts = [
    material.university_name,
    material.application_year ? `${material.application_year} 年` : "",
    `批次 ${material.import_id}`,
  ].filter(Boolean);
  return parts.join(" · ");
}
const selectedAttentionCount = computed(
  () =>
    selectedItems.value.filter((item) =>
      ["FAILED", "UNVERIFIED_SOURCE", "OCR_PENDING"].includes(item.status),
    ).length,
);
const selectedBusy = computed(() => busy.value);
const hasRetryableExtractionFailure = computed(
  () =>
    ["PARTIAL", "FAILED"].includes(selected.value?.status ?? "") &&
    selectedItems.value.some(
      (item) =>
        item.status === "FAILED" &&
        item.error_code === "EXTRACTION_FAILED",
    ),
);
const reviewableItems = computed(
  () =>
    selectedItems.value.filter(
      (item) =>
        item.status === "REVIEW_READY" &&
        Boolean(item.rule_extraction_batch_id),
    ) ?? [],
);
const readyItemsWithoutBatch = computed(
  () =>
    selectedItems.value.filter(
      (item) =>
        item.status === "REVIEW_READY" &&
        !item.rule_extraction_batch_id,
    ) ?? [],
);
const extractionBatchSummary = computed(() => {
  if (selectedItems.value.length <= 1) return "";
  const summaryLabels = [
    "抽取中",
    "恢复中",
    "等待启动",
    "已中断",
    "内容异常",
    "抽取失败",
    "已完成",
    "处理中",
  ];
  const counts = new Map<string, number>(
    summaryLabels.map((label) => [label, 0]),
  );
  for (const item of selectedItems.value) {
    const state = item.extraction_progress?.progress_state;
    if (!state) continue;
    const label =
      {
        RUNNING: "抽取中",
        RECOVERING: "恢复中",
        WAITING: "等待启动",
        INFRASTRUCTURE_FAILURE: "已中断",
        CONTENT_FAILURE: "内容异常",
        FAILED: "抽取失败",
        COMPLETED: "已完成",
      }[state] ?? "处理中";
    counts.set(label, (counts.get(label) ?? 0) + 1);
  }
  return summaryLabels
    .map((label) => [label, counts.get(label) ?? 0] as const)
    .filter(([, count]) => count > 0)
    .map(([label, count]) => `${count} 份${label}`)
    .join("、");
});

onMounted(loadInitial);
onUnmounted(stopExtractionPolling);

async function loadInitial(): Promise<void> {
  await run(
    async () => {
      session.value = await getAdminSession();
      await refreshImports();
      if (window.location.hash === "#upload-charter") {
        window.requestAnimationFrame(() => {
          document
            .getElementById("upload-charter")
            ?.scrollIntoView({ behavior: "smooth", block: "start" });
        });
      }
    },
    "加载材料状态失败",
  );
}

async function refreshImports(): Promise<void> {
  imports.value = await listCharterImports();
  if (
    selected.value &&
    !imports.value.some((item) => item.import_id === selected.value?.import_id)
  ) {
    selected.value = null;
    selectedMaterial.value = null;
  }
  if (
    selectedMaterial.value &&
    !selectedMaterial.value.charter_id.startsWith("legacy:")
  ) {
    const refreshed = currentMaterials.value.find(
      (item) => item.charter_id === selectedMaterial.value?.charter_id,
    );
    if (refreshed) {
      selectedMaterial.value = refreshed;
    }
  }
}

async function selectMaterial(item: CurrentMaterial): Promise<void> {
  stopExtractionPolling();
  await run(
    async () => {
      selected.value = await getCharterImport(item.import_id);
      selectedMaterial.value = item;
      syncExtractionPolling();
    },
    "读取材料失败",
  );
}

function chooseFile(event: Event): void {
  const target = event.target as HTMLInputElement | null;
  selectedFile.value = target?.files?.[0] ?? null;
  uploadValidationError.value = "";
}

function choosePackage(event: Event): void {
  const target = event.target as HTMLInputElement | null;
  packageFile.value = target?.files?.[0] ?? null;
  packageValidationError.value = "";
}

function dropSingleFile(event: DragEvent): void {
  selectedFile.value = event.dataTransfer?.files?.[0] ?? null;
  uploadValidationError.value = "";
}

function dropPackageFile(event: DragEvent): void {
  packageFile.value = event.dataTransfer?.files?.[0] ?? null;
  packageValidationError.value = "";
}

function focusUploadPanel(): void {
  document
    .getElementById("upload-charter")
    ?.scrollIntoView({ behavior: "smooth", block: "start" });
}

function reviewHref(item: CharterImportItem): string {
  const query = new URLSearchParams({
    batch_id:
      item.rule_extraction_batch_id ||
      item.extraction_progress?.batch_id ||
      "",
    doc_id: `charter:${item.revision_id}`,
  });
  return `/admin/charter-rule-review.html?${query.toString()}`;
}

type MaterialReviewAction = {
  label: string;
  href: string;
  disabled: boolean;
};

function materialReviewAction(
  item: CharterImportItem,
): MaterialReviewAction | null {
  const progress = item.extraction_progress;
  if (!progress) {
    if (item.status === "REVIEW_READY" && item.rule_extraction_batch_id) {
      return {
        label: "审核这份章程",
        href: reviewHref(item),
        disabled: false,
      };
    }
    return null;
  }
  if (progress.progress_state === "WAITING") {
    return {
      label: "等待抽取任务启动",
      href: "",
      disabled: true,
    };
  }
  if (
    progress.progress_state === "RUNNING" ||
    progress.progress_state === "RECOVERING"
  ) {
    return {
      label: "查看抽取进度",
      href: reviewHref(item),
      disabled: !progress.batch_id,
    };
  }
  if (progress.progress_state === "COMPLETED") {
    return {
      label: "审核这份章程",
      href: reviewHref(item),
      disabled: !progress.batch_id,
    };
  }
  return {
    label: "查看处理详情",
    href: progress.batch_id ? reviewHref(item) : "",
    disabled: !progress.batch_id,
  };
}

function showMaterialReviewAction(item: CharterImportItem): boolean {
  return materialReviewAction(item) !== null;
}

function materialReviewActionLabel(item: CharterImportItem): string {
  return materialReviewAction(item)?.label ?? "";
}

function materialReviewActionHref(item: CharterImportItem): string {
  return materialReviewAction(item)?.href ?? "";
}

function materialReviewActionDisabled(item: CharterImportItem): boolean {
  return materialReviewAction(item)?.disabled ?? true;
}

function extractionProgressPercent(
  progress: NonNullable<CharterImportItem["extraction_progress"]>,
): number {
  const total = progress.total_batch_count || 0;
  if (total <= 0) return 0;
  return Math.min(
    100,
    Math.max(
      0,
      Math.round((progress.completed_batch_count / total) * 100),
    ),
  );
}

function extractionProgressLabel(state: string): string {
  return (
    {
      WAITING: "等待启动",
      RUNNING: "抽取中",
      RECOVERING: "恢复中",
      INFRASTRUCTURE_FAILURE: "已中断",
      CONTENT_FAILURE: "内容异常",
      COMPLETED: "已完成",
      FAILED: "抽取失败",
    }[state] ?? "处理中"
  );
}

function extractionProgressTone(state: string): string {
  if (state === "COMPLETED") return "success";
  if (
    state === "INFRASTRUCTURE_FAILURE" ||
    state === "CONTENT_FAILURE" ||
    state === "FAILED"
  ) {
    return "warning";
  }
  if (state === "RUNNING" || state === "RECOVERING") return "info";
  return "neutral";
}

function extractionFailureLabel(code: string): string {
  return (
    {
      RULE_MODEL_TIMEOUT: "模型请求超时",
      RULE_MODEL_UNAVAILABLE: "模型服务暂时不可用",
      RULE_MODEL_RATE_LIMITED: "模型请求被限流",
      RULE_MODEL_SCHEMA_REJECTED: "模型响应结构校验失败",
      RULE_MODEL_OUTPUT_MALFORMED: "模型响应结构无效",
      RULE_MODEL_OUTPUT_TRUNCATED: "模型响应被截断",
      EXTRACTION_FAILED: "抽取执行失败，可重试",
    }[code] ??
    (code ? "抽取执行异常，请查看处理详情" : "")
  );
}

async function importSingleFile(
  file: File,
  contentBase64: string,
  manifestDocument: Record<string, unknown>,
  correctedRevisionID: string,
): Promise<void> {
  let batch: CharterImportBatch;
  try {
    batch = await importCharterBatch({
      sourceChannel: "MANUAL_UPLOAD",
      manifest: { schema_version: 1, documents: [manifestDocument] },
      files: [
        {
          fileName: file.name,
          mediaType: file.type || mediaTypeFor(file.name),
          contentBase64,
        },
      ],
      idempotencyKey: newKey("charter-upload"),
    });
  } catch (cause) {
    if (
      cause instanceof Error &&
      cause.message.includes("CHARTER_ALREADY_EXISTS")
    ) {
      throw new Error(
        "该学校该年度的招生章程已经存在。如果这是新版本，请返回当前章程并选择“上传更正版本”。",
      );
    }
    throw cause;
  }
  const unchangedCorrection =
    Boolean(correctedRevisionID) &&
    batch.items.some((item) => item.revision_id === correctedRevisionID);
  selected.value = batch;
  selectedFile.value = null;
  sourceURI.value = "";
  correctionRevisionID.value = "";
  stopExtractionPolling();
  if (unchangedCorrection) {
    notice.value = "";
    dialogAction.value = "";
    dialogResult.value = {
      success: true,
      title: "无需更正",
      message:
        "上传文件与原章程内容完全一致，系统没有创建新的修订版本。",
    };
  } else {
    notice.value =
      batch.status === "UNVERIFIED_SOURCE"
        ? `已导入 ${String(manifestDocument.title)}，但未识别到官方来源 URL；当前仅暂存，补充官方来源 URL 后重新上传才能解析。`
        : `已完成元数据识别和章程解析：${String(
            manifestDocument.title,
          )}。确认后即可开始规则抽取。`;
  }
  await refreshImports();
  const importedItem = batch.items[0];
  if (importedItem) {
    selectedMaterial.value =
      currentMaterials.value.find(
        (item) => item.charter_id === importedItem.charter_id,
      ) ?? null;
  }
}

async function uploadSingle(): Promise<void> {
  if (!selectedFile.value) {
    uploadValidationError.value = "请先选择章程文件。";
    return;
  }
  uploadValidationError.value = "";
  await run(
    async () => {
      const file = selectedFile.value!;
      const correctedRevisionID = correctionRevisionID.value;
      const contentBase64 = await fileToBase64(file);
      const inference = await inferCharterMetadata({
        fileName: file.name,
        mediaType: file.type || mediaTypeFor(file.name),
        contentBase64,
        sourceURI: sourceURI.value.trim() || undefined,
      });
      const manifestDocument = inference.document;
      if (sourceURI.value.trim()) {
        manifestDocument.source_uri = sourceURI.value.trim();
      }
      if (correctedRevisionID) {
        const current = selected.value?.items.find(
          (item) => item.revision_id === correctedRevisionID,
        );
        if (
          current &&
          (Number(manifestDocument.university_id) !== current.university_id ||
            Number(manifestDocument.application_year) !==
              current.application_year)
        ) {
          throw new Error(
            "更正文件的学校或报考年与原章程不一致，已拒绝导入。",
          );
        }
        manifestDocument.supersedes_revision_id = correctedRevisionID;
      }
      if (!correctedRevisionID && inference.duplicate?.exists) {
        duplicateUpload.value = {
          file,
          contentBase64,
          manifestDocument,
          duplicate: inference.duplicate,
        };
        return;
      }
      await importSingleFile(
        file,
        contentBase64,
        manifestDocument,
        correctedRevisionID,
      );
    },
    "章程导入失败",
  );
}

function closeDuplicateUpload(): void {
  duplicateUpload.value = null;
  selectedFile.value = null;
  sourceURI.value = "";
  correctionRevisionID.value = "";
}

async function viewDuplicateMaterial(): Promise<void> {
  const duplicate = duplicateUpload.value?.duplicate;
  closeDuplicateUpload();
  const material = currentMaterials.value.find(
    (item) => item.charter_id === duplicate?.charter_id,
  );
  if (material) {
    await selectMaterial(material);
  }
}

async function continueDuplicateAsCorrection(): Promise<void> {
  const pending = duplicateUpload.value;
  if (!pending) return;
  duplicateUpload.value = null;
  correctionRevisionID.value = pending.duplicate.revision_id;
  pending.manifestDocument.supersedes_revision_id =
    pending.duplicate.revision_id;
  await run(
    async () => {
      await importSingleFile(
        pending.file,
        pending.contentBase64,
        pending.manifestDocument,
        pending.duplicate.revision_id,
      );
    },
    "章程导入失败",
  );
}

async function uploadPackage(): Promise<void> {
  if (!packageFile.value) {
    packageValidationError.value = "请选择 ZIP 批量包。";
    return;
  }
  packageValidationError.value = "";
  await run(
    async () => {
      const batch = await importCharterBatch({
        sourceChannel: "MANUAL_UPLOAD",
        manifest: { schema_version: 1, documents: [] },
        files: [],
        packageBase64: await fileToBase64(packageFile.value!),
        idempotencyKey: newKey("charter-package"),
      });
      selected.value = batch;
      packageFile.value = null;
      syncExtractionPolling();
      notice.value = "批量包导入和可解析文件处理已完成。";
      await refreshImports();
    },
    "批量包导入失败",
  );
}

function openAction(action: "parse" | "extract" | "void", item?: CharterImportItem): void {
  dialogAction.value = action;
  dialogResult.value = null;
  voidReason.value = "";
  voidRevisionID.value = item?.revision_id ?? "";
}

async function confirmAction(): Promise<void> {
  if (!selected.value || !dialogAction.value) return;
  await run(async () => {
    try {
      if (dialogAction.value === "parse") {
        selected.value = await parseCharterImport(
          selected.value!.import_id,
          newKey("charter-parse"),
        );
        dialogResult.value = { success: true, message: "章程解析已完成。" };
        notice.value = "章程解析已完成。";
      } else if (dialogAction.value === "extract") {
        selected.value = await startCharterExtraction(
          selected.value!.import_id,
          newKey("charter-extract"),
        );
        syncExtractionPolling();
        dialogResult.value = { success: true, message: "规则抽取已启动。" };
        notice.value = "规则抽取已启动。";
      } else {
        await voidCharterRevision({
          revisionId: voidRevisionID.value,
          reason: voidReason.value,
          idempotencyKey: newKey("charter-void"),
        });
        selected.value = await getCharterImport(selected.value!.import_id);
        syncExtractionPolling();
        dialogResult.value = { success: true, message: "错误章程已作废。" };
        notice.value = "错误章程已作废。";
      }
      await refreshImports();
      dialogAction.value = "";
    } catch (cause) {
      const parsed = operationErrorFrom(cause, "操作失败");
      dialogResult.value = {
        success: false,
        message: parsed.message,
        technical: parsed.technical,
      };
      dialogAction.value = "";
    }
  });
}

function prepareCorrection(item: CharterImportItem): void {
  correctionRevisionID.value = item.revision_id;
  selectedFile.value = null;
  notice.value = `正在更正 ${item.file_name}，请上传修订后的章程文件。系统会重新识别元数据，并校验学校和报考年与原章程一致。`;
}

function cancelCorrection(): void {
  correctionRevisionID.value = "";
}

function closeDialog(): void {
  dialogAction.value = "";
  dialogResult.value = null;
  voidReason.value = "";
  voidRevisionID.value = "";
}

function syncExtractionPolling(): void {
  if (shouldPollExtraction(selected.value)) {
    startExtractionPolling();
  } else {
    stopExtractionPolling();
  }
}

function shouldPollExtraction(batch: CharterImportBatch | null): boolean {
  return Boolean(
    batch &&
      (batch.status === "EXTRACTING" ||
        batch.items.some((item) => item.status === "EXTRACTING")),
  );
}

function startExtractionPolling(): void {
  extractionPollFailures = 0;
  if (extractionPollTimer) return;
  extractionPollTimer = setInterval(
    pollSelectedExtraction,
    extractionPollIntervalMs,
  );
}

function stopExtractionPolling(): void {
  if (extractionPollTimer) {
    clearInterval(extractionPollTimer);
    extractionPollTimer = null;
  }
  extractionPollInFlight = false;
  extractionPollFailures = 0;
}

async function pollSelectedExtraction(): Promise<void> {
  if (extractionPollInFlight || !shouldPollExtraction(selected.value)) {
    if (!shouldPollExtraction(selected.value)) {
      stopExtractionPolling();
    }
    return;
  }
  const importID = selected.value!.import_id;
  extractionPollInFlight = true;
  try {
    const updated = await getCharterImport(importID);
    if (selected.value?.import_id !== importID) {
      stopExtractionPolling();
      return;
    }
    selected.value = updated;
    extractionPollFailures = 0;
    if (!shouldPollExtraction(updated)) {
      stopExtractionPolling();
      notice.value = extractionCompletionMessage(updated);
      await refreshImports();
    }
  } catch (cause) {
    extractionPollFailures += 1;
    if (extractionPollFailures >= 3) {
      notice.value = `自动刷新抽取状态暂时失败：${
        cause instanceof Error ? cause.message : String(cause)
      }`;
    }
  } finally {
    extractionPollInFlight = false;
  }
}

function extractionCompletionMessage(batch: CharterImportBatch): string {
  if (batch.status === "REVIEW_READY") {
    return "规则抽取完成，可以前往规则审核。";
  }
  if (
    batch.status === "PARTIAL" &&
    batch.items.some(
      (item) =>
        item.status === "FAILED" &&
        item.error_code === "EXTRACTION_FAILED",
    )
  ) {
    return "规则抽取部分失败，可重试失败文件。";
  }
  if (batch.status === "FAILED") {
    return "规则抽取失败，请查看文件错误信息。";
  }
  return `规则抽取状态已更新为 ${stateLabel(batch.status)}。`;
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

function fileToBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const result = String(reader.result ?? "");
      resolve(result.includes(",") ? result.split(",", 2)[1] : result);
    };
    reader.onerror = () => reject(reader.error ?? new Error("FILE_READ_FAILED"));
    reader.readAsDataURL(file);
  });
}

function mediaTypeFor(fileName: string): string {
  const extension = fileName.toLowerCase().split(".").pop();
  if (extension === "pdf") return "application/pdf";
  if (extension === "html" || extension === "htm") return "text/html";
  if (extension === "json") return "application/json";
  return "text/plain";
}

function newKey(prefix: string): string {
  return `${prefix}-${crypto.randomUUID()}`;
}

function stateLabel(status: string): string {
  return (
    {
      VALIDATING: "校验中",
      STAGED: "待解析",
      UNVERIFIED_SOURCE: "待补充来源",
      PARSING: "解析中",
      PARSED: "已解析",
      OCR_PENDING: "待 OCR",
      EXTRACTING: "抽取中",
      REVIEW_READY: "待审核",
      PARTIAL: "部分失败",
      FAILED: "失败",
      VOIDED: "已作废",
      SUPERSEDED: "已被替代",
      PUBLISHED: "已发布",
    }[status] ?? status
  );
}

function stateTone(status: string): string {
  if (["REVIEW_READY", "PARSED", "PUBLISHED"].includes(status)) return "success";
  if (["FAILED", "VOIDED"].includes(status)) return "danger";
  if (["PARTIAL", "UNVERIFIED_SOURCE", "OCR_PENDING"].includes(status)) {
    return "warning";
  }
  if (["PARSING", "EXTRACTING", "VALIDATING"].includes(status)) return "info";
  return "neutral";
}

function sourceUriTypeLabel(value: string): string {
  return (
    {
      DOCUMENT_PAGE: "官方文件页",
      ADMISSIONS_SITE: "招生信息网",
      SCHOOL_SITE: "学校官网",
    }[value] ?? "来源类型未标注"
  );
}

function provenanceStatusLabel(value: string): string {
  return (
    {
      SOURCE_DECLARED: "已声明官方来源",
      UNVERIFIED_SOURCE: "来源尚未核实",
    }[value] ?? "来源状态未标注"
  );
}

function nextStepMessage(status: string): string {
  return (
    {
      STAGED: "下一步：确认材料信息并解析章程",
      UNVERIFIED_SOURCE: "下一步：补充学校官网来源后重新上传",
      PARSED: "下一步：确认解析结果并启动规则抽取",
      OCR_PENDING: "下一步：补充可识别文本后重新解析",
      EXTRACTING: "正在抽取规则，完成后可进入规则审核",
      REVIEW_READY: "已完成抽取，下一步进入规则审核",
      PARTIAL: "存在失败文件，下一步重试失败抽取",
      FAILED: "材料处理失败，请先处理文件错误",
      VOIDED: "该修订版已作废",
      SUPERSEDED: "该修订版已被新版本替代",
    }[status] ?? `当前状态：${stateLabel(status)}`
  );
}
</script>

<template>
  <main class="admin-shell">
    <AdminHeader
      active="materials"
      :session="session"
    />

    <p v-if="authRequired" class="admin-alert error">
      <a href="/admin/login.html?return=/admin/materials.html">登录后继续</a>
    </p>
    <p v-if="notice" class="admin-alert success">{{ notice }}</p>

    <section class="admin-page-heading">
      <div>
        <span class="admin-page-kicker">材料资产</span>
        <h1>招生章程材料</h1>
        <p>
          统一管理材料导入、解析、OCR 与抽取准备状态，异常批次会集中提示。
        </p>
      </div>
      <button
        type="button"
        class="admin-page-primary"
        :disabled="!canReview"
        @click="focusUploadPanel"
      >
        导入招生章程
      </button>
    </section>

    <section class="admin-metric-grid" aria-label="材料概览">
      <article class="admin-metric-card">
        <span>当前章程</span>
        <strong>{{ currentMaterials.length }}</strong>
        <small>每所学校、报考年一份有效材料</small>
      </article>
      <article class="admin-metric-card">
        <span>当前文件</span>
        <strong>{{ totalFileCount }}</strong>
        <small>不含已替代和已作废版本</small>
      </article>
      <article class="admin-metric-card" :class="{ attention: attentionCount > 0 }">
        <span>需要处理</span>
        <strong>{{ attentionCount }}</strong>
        <small>来源、解析或抽取异常</small>
      </article>
      <article class="admin-metric-card accent">
        <span>待审核</span>
        <strong>{{ readyForReviewCount }}</strong>
        <small>已完成规则抽取</small>
      </article>
    </section>

    <div class="admin-layout">
      <aside class="admin-batches admin-queue-panel">
        <div class="admin-queue-heading">
          <div>
            <span class="admin-section-kicker">当前材料</span>
            <h2>招生章程列表</h2>
          </div>
          <button
            type="button"
            class="admin-icon-button"
            :disabled="busy"
            aria-label="刷新当前章程"
            @click="run(refreshImports, '刷新材料状态失败')"
          >
            刷新
          </button>
        </div>
        <input
          v-model="batchQuery"
          class="admin-search-input"
          type="search"
          placeholder="搜索大学、章程名称、批次 ID 或状态"
          aria-label="搜索当前章程"
        />
        <article
          v-for="material in filteredMaterials"
          :key="material.charter_id"
          class="material-current-item"
        >
          <button
            type="button"
            class="batch-card material-batch-card"
            :class="{
              active:
                selectedMaterial?.charter_id === material.charter_id &&
                selectedMaterial?.revision_id === material.revision_id,
            }"
            @click="selectMaterial(material)"
          >
            <span
              class="admin-status"
              :data-tone="stateTone(material.status)"
            >
              {{ stateLabel(material.status) }}
            </span>
            <strong>{{ materialDisplayTitle(material) }}</strong>
            <small>{{ materialDisplayMeta(material) }}</small>
          </button>
          <details
            v-if="materialHistory(material).length"
            class="material-version-history"
          >
            <summary>
              历史版本 {{ materialHistory(material).length }}
            </summary>
            <button
              v-for="version in materialHistory(material)"
              :key="version.revision_id"
              type="button"
              @click="selectMaterial(version)"
            >
              <strong>{{ stateLabel(version.status) }}</strong>
              <small>
                {{ version.revision_id.slice(0, 8) }} ·
                {{ version.import_id }}
              </small>
            </button>
          </details>
        </article>
        <div v-if="!currentMaterials.length" class="admin-empty-state compact">
          <span class="admin-empty-icon">档</span>
          <strong>还没有当前招生章程</strong>
          <p>先导入第一份招生章程，系统会自动识别元数据并解析。</p>
          <button type="button" :disabled="!canReview" @click="focusUploadPanel">
            导入第一份章程
          </button>
        </div>
        <div
          v-else-if="!filteredMaterials.length"
          class="admin-empty-state compact"
        >
          <strong>没有匹配的章程</strong>
          <p>换一个大学、章程名称、批次 ID 或状态关键词试试。</p>
        </div>
      </aside>

      <section class="admin-content">
        <article id="upload-charter" class="admin-panel admin-import-panel">
          <div class="panel-heading">
            <div>
              <span class="admin-section-kicker">导入工作台</span>
              <h2>新增招生章程</h2>
              <p>
                选择导入方式后上传文件。系统只做确定性识别，缺少学校或报考年时会
                直接报错，不会静默猜测。
              </p>
            </div>
            <span v-if="correctionRevisionID" class="admin-chip">更正模式</span>
          </div>
          <div class="admin-segmented" role="tablist" aria-label="导入方式">
            <button
              type="button"
              :class="{ active: uploadMode === 'single' }"
              role="tab"
              :aria-selected="uploadMode === 'single'"
              @click="uploadMode = 'single'"
            >
              单文件导入
            </button>
            <button
              type="button"
              :class="{ active: uploadMode === 'batch' }"
              role="tab"
              :aria-selected="uploadMode === 'batch'"
              @click="uploadMode = 'batch'"
            >
              ZIP 批量导入
            </button>
          </div>

          <template v-if="uploadMode === 'single'">
            <div class="admin-form-grid">
              <label
                class="wide admin-dropzone"
                @dragenter.prevent
                @dragover.prevent
                @drop.prevent="dropSingleFile"
              >
                <input
                  class="admin-file-input"
                  type="file"
                  accept=".pdf,.html,.htm,.txt,.json"
                  @change="chooseFile"
                />
                <span class="admin-dropzone-icon">章</span>
                <strong>
                  {{ selectedFile?.name || "拖拽招生章程到这里，或点击选择文件" }}
                </strong>
                <small>支持 PDF、HTML、TXT、JSON；扫描 PDF 需先完成 OCR</small>
              </label>
              <label class="wide">
                官方来源 URL（可选）
                <input
                  v-model="sourceURI"
                  name="charter-source-uri"
                  type="url"
                  placeholder="https://学校招生网/.../招生章程.html"
                />
                <small>
                  转载文件请填写学校官网的原文地址，系统不会为转载链接伪造官方来源。
                </small>
              </label>
            </div>
            <p
              v-if="uploadValidationError"
              class="admin-field-error"
              role="alert"
            >
              {{ uploadValidationError }}
            </p>
            <div class="material-actions">
              <button type="button" :disabled="busy || !canReview" @click="uploadSingle">
                自动识别并导入
              </button>
              <span v-if="correctionRevisionID">
                更正目标：{{ correctionRevisionID }}
                <button type="button" class="secondary" @click="cancelCorrection">
                  取消更正
                </button>
              </span>
            </div>
          </template>

          <template v-else>
            <div class="admin-form-grid">
              <label
                class="wide admin-dropzone"
                @dragenter.prevent
                @dragover.prevent
                @drop.prevent="dropPackageFile"
              >
                <input
                  class="admin-file-input"
                  type="file"
                  accept=".zip"
                  @change="choosePackage"
                />
                <span class="admin-dropzone-icon">包</span>
                <strong>
                  {{ packageFile?.name || "拖拽 ZIP 批量包到这里，或点击选择文件" }}
                </strong>
                <small>ZIP 根目录必须包含 manifest.json 和对应章程文件</small>
              </label>
            </div>
            <p
              v-if="packageValidationError"
              class="admin-field-error"
              role="alert"
            >
              {{ packageValidationError }}
            </p>
            <div class="material-actions">
              <button type="button" :disabled="busy || !canReview" @click="uploadPackage">
                上传批量包
              </button>
            </div>
          </template>
        </article>

        <article v-if="selected" class="admin-panel admin-material-detail">
          <div class="panel-heading">
            <div>
              <span class="admin-section-kicker">章程材料详情</span>
              <h2>
                {{
                  selectedMaterial
                    ? materialDisplayTitle(selectedMaterial)
                    : "招生章程材料批次"
                }}
              </h2>
              <p>
                <template v-if="selectedMaterial">
                  {{ materialDisplayMeta(selectedMaterial) }} ·
                </template>
                {{
                  selected.source_channel === "BULK_IMPORT"
                    ? "ZIP 批量导入"
                    : "单文件导入"
                }}
              </p>
              <span
                v-if="extractionBatchSummary"
                class="admin-chip material-extraction-summary"
                data-tone="info"
              >
                {{ extractionBatchSummary }}
              </span>
            </div>
            <span
              class="admin-status"
              :data-tone="stateTone(selected.status)"
            >
              {{ stateLabel(selected.status) }}
            </span>
          </div>
          <div class="admin-detail-strip">
            <div>
              <span>文件数量</span>
              <strong>{{ selectedItems.length }}</strong>
            </div>
            <div>
              <span>异常文件</span>
              <strong>{{ selectedAttentionCount }}</strong>
            </div>
            <div class="wide">
              <span>流程提示</span>
              <strong>{{ nextStepMessage(selected.status) }}</strong>
            </div>
          </div>
          <div class="admin-detail-actions">
            <div class="material-actions">
              <span v-if="reviewableItems.length">
                本批次有 {{ reviewableItems.length }} 份章程待审核，请在下方对应材料中进入审核。
              </span>
              <button
                type="button"
                :disabled="selectedBusy || !canReview || selected.status !== 'STAGED'"
                @click="openAction('parse')"
              >
                解析章程
              </button>
              <button
                v-if="
                  selected.status === 'PARSED' ||
                  hasRetryableExtractionFailure
                "
                type="button"
                :disabled="selectedBusy || !canReview"
                @click="openAction('extract')"
              >
                {{
                  hasRetryableExtractionFailure
                    ? "重试失败抽取"
                    : "开始规则抽取"
                }}
              </button>
            </div>
          </div>
          <div class="task-list">
            <article v-for="item in selectedItems" :key="item.revision_id" class="task-card">
              <header>
                <strong>{{ item.file_name }}</strong>
                <span class="admin-chip">{{ stateLabel(item.status) }}</span>
              </header>
              <div class="material-revision-title">
                <strong>{{ item.title }}</strong>
                <span>{{ item.application_year }} 年</span>
              </div>
              <div class="material-source-meta">
                <div class="material-source-line">
                  <span>官方来源</span>
                  <a
                    v-if="item.source_uri"
                    :href="item.source_uri"
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    {{ item.source_uri }}
                  </a>
                  <em v-else>未提供</em>
                </div>
                <div class="material-source-tags">
                  <span class="admin-chip">
                    {{ sourceUriTypeLabel(item.source_uri_type) }}
                  </span>
                  <span
                    class="admin-chip"
                    :data-tone="
                      item.provenance_status === 'SOURCE_DECLARED'
                        ? 'success'
                        : 'warning'
                    "
                  >
                    {{ provenanceStatusLabel(item.provenance_status) }}
                  </span>
                </div>
                <div
                  v-if="item.acquired_from_uri"
                  class="material-source-line is-secondary"
                >
                  <span>取得页</span>
                  <a
                    :href="item.acquired_from_uri"
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    {{ item.acquired_from_uri }}
                  </a>
                </div>
              </div>
              <p v-if="item.error_message" class="admin-alert error">
                {{ item.error_code }}：{{ item.error_message }}
              </p>
              <div
                v-if="item.extraction_progress"
                class="material-extraction-progress"
                :data-progress-state="
                  item.extraction_progress.progress_state
                "
              >
                <div class="material-extraction-progress-head">
                  <span
                    class="admin-chip"
                    :data-tone="
                      extractionProgressTone(
                        item.extraction_progress.progress_state,
                      )
                    "
                  >
                    {{
                      extractionProgressLabel(
                        item.extraction_progress.progress_state,
                      )
                    }}
                  </span>
                  <strong>
                    {{
                      extractionProgressPercent(
                        item.extraction_progress,
                      )
                    }}%
                  </strong>
                </div>
                <div
                  class="material-extraction-progress-track"
                  role="progressbar"
                  :aria-valuenow="
                    extractionProgressPercent(
                      item.extraction_progress,
                    )
                  "
                  aria-valuemin="0"
                  aria-valuemax="100"
                >
                  <span
                    :style="{
                      width: `${extractionProgressPercent(
                        item.extraction_progress,
                      )}%`,
                    }"
                  ></span>
                </div>
                <div class="material-extraction-progress-meta">
                  <span>
                    已完成
                    {{ item.extraction_progress.completed_batch_count }} /
                    {{ item.extraction_progress.total_batch_count }} 批
                  </span>
                  <span>
                    已处理
                    {{ item.extraction_progress.processed_unit_count }} /
                    {{ item.extraction_progress.total_unit_count }}
                    个来源单元
                  </span>
                </div>
                <small
                  v-if="item.extraction_progress.failure_code"
                  class="material-extraction-progress-failure"
                >
                  {{
                    extractionFailureLabel(
                      item.extraction_progress.failure_code,
                    )
                  }}
                </small>
              </div>
              <footer class="material-revision-footer">
                <button
                  v-if="
                    showMaterialReviewAction(item) &&
                    materialReviewActionDisabled(item)
                  "
                  type="button"
                  class="material-review-action"
                  disabled
                >
                  {{ materialReviewActionLabel(item) }}
                </button>
                <a
                  v-else-if="showMaterialReviewAction(item)"
                  class="admin-role material-review-action"
                  :href="materialReviewActionHref(item)"
                >
                  {{ materialReviewActionLabel(item) }}
                </a>
                <div class="material-revision-actions">
                  <button
                    type="button"
                    class="material-correction-action"
                    :disabled="!canReview || item.status === 'VOIDED'"
                    @click="prepareCorrection(item)"
                  >
                    上传更正版本
                  </button>
                  <button
                    type="button"
                    class="material-void-action"
                    :disabled="!canReview || item.status === 'VOIDED'"
                    @click="openAction('void', item)"
                  >
                    作废错误章程
                  </button>
                </div>
              </footer>
            </article>
          </div>
          <p v-if="readyItemsWithoutBatch.length" class="admin-alert error">
            有 {{ readyItemsWithoutBatch.length }} 份待审核章程尚未关联到有效的抽取批次，
            暂时无法进入规则审核。请刷新材料状态；仍无法进入时请重试抽取。
          </p>
        </article>

        <p
          v-if="selected?.status === 'UNVERIFIED_SOURCE'"
          class="admin-alert error"
        >
          未识别到官方来源 URL，当前导入批次只能暂存，不能解析或启动规则抽取。
          请先填写学校官网上的章程原文地址，再上传更正版本。
        </p>
      </section>
    </div>

    <div
      v-if="dialogAction || dialogResult || duplicateUpload"
      class="coverage-modal-backdrop"
      @click.self="closeDialog"
    >
      <section role="dialog" aria-modal="true" class="coverage-modal">
        <template v-if="dialogAction">
          <h2>
            {{
              dialogAction === "parse"
                ? "确认解析章程"
                : dialogAction === "extract"
                  ? hasRetryableExtractionFailure
                    ? "确认重试失败抽取"
                    : "确认开始规则抽取"
                  : "确认作废错误章程"
            }}
          </h2>
          <p v-if="dialogAction === 'parse'">
            解析会读取原件并生成纯文本和切分结果，不会调用 LLM。
          </p>
          <p v-else-if="dialogAction === 'extract'">
            {{
              hasRetryableExtractionFailure
                ? "仅重新抽取失败文件，已完成的待审核文件不会重复调用模型。"
                : "规则抽取会产生模型调用。抽取完成后仍需进入规则审核和覆盖签字。"
            }}
          </p>
          <label v-else>
            作废原因
            <textarea v-model="voidReason" rows="3" />
          </label>
          <footer>
            <button type="button" class="secondary" @click="closeDialog">取消</button>
            <button
              type="button"
              class="material-confirm"
              :class="{
                'material-danger-confirm': dialogAction === 'void',
              }"
              :disabled="busy || (dialogAction === 'void' && !voidReason.trim())"
              @click="confirmAction"
            >
              {{
                dialogAction === "void"
                  ? "确认作废章程"
                  : dialogAction === "parse"
                    ? "确认解析"
                    : "确认开始抽取"
              }}
            </button>
          </footer>
        </template>
        <template v-else-if="duplicateUpload">
          <h2>
            {{
              duplicateUpload.duplicate.exact
                ? "已存在相同章程"
                : "该校章程已存在"
            }}
          </h2>
          <p v-if="duplicateUpload.duplicate.exact">
            系统已找到《{{ duplicateUpload.duplicate.title }}》，上传文件与当前章程完全一致，无需重复导入。
          </p>
          <p v-else>
            系统已找到《{{ duplicateUpload.duplicate.title }}》。如果上传的是新版本，请明确选择“作为更正版本继续”；普通上传不会覆盖现有章程。
          </p>
          <footer>
            <button
              type="button"
              class="secondary"
              @click="closeDuplicateUpload"
            >
              {{ duplicateUpload.duplicate.exact ? "知道了" : "取消" }}
            </button>
            <button
              type="button"
              class="secondary"
              @click="viewDuplicateMaterial"
            >
              查看现有章程
            </button>
            <button
              v-if="!duplicateUpload.duplicate.exact"
              type="button"
              class="material-confirm"
              :disabled="busy"
              @click="continueDuplicateAsCorrection"
            >
              作为更正版本继续
            </button>
          </footer>
        </template>
        <template v-else>
          <h2>
            {{
              dialogResult?.title ??
                (dialogResult?.success ? "操作成功" : "操作失败")
            }}
          </h2>
          <p>{{ dialogResult?.message }}</p>
          <details
            v-if="dialogResult?.technical"
            class="technical-details"
          >
            <summary>技术信息</summary>
            <code>{{ dialogResult.technical }}</code>
          </details>
          <footer>
            <button type="button" @click="closeDialog">知道了</button>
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
