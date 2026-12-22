<script setup lang="ts">
import { computed, onMounted, ref } from "vue";

import {
  decideAdminAcademicUnitResolution,
  decideAdminMajorClassResolution,
  getAdminNationalMajorCatalog,
  getAdminMajorClassResolutionHistory,
  getAdminSchoolMajorDirectory,
  GatewayError,
  getAdminSession,
  importAdminSchoolMajorDirectory,
  listAdminAcademicUnitResolutions,
  listAdminMajorCategoryDiscoveryJobs,
  listAdminMajorClassResolutions,
  listAdminSchoolMajorDirectories,
  retryAdminMajorCategoryDiscoveryJob,
  searchCharterUniversities,
} from "../api/gateway";
import type {
  AcademicUnitPlanOffering,
  AdminAcademicUnitResolution,
  AdminMajorClassResolution,
  AdminSession,
  CharterUniversity,
  MajorCategoryDiscoveryJob,
  MajorClassResolutionHistoryView,
  MajorCatalogMember,
  NationalMajorCatalogClass,
  NationalMajorCatalogMajor,
  NationalMajorCatalogView,
  SchoolMajorDirectorySnapshot,
  SchoolMajorDirectorySnapshotDetail,
} from "../api/types";
import OperationErrorDialog from "../components/OperationErrorDialog.vue";
import {
  loginHrefFor,
  useOperationErrorDialog,
} from "../components/operationError";
import AdminHeader from "./AdminHeader.vue";
import { humanizeReviewMessage } from "./charterRuleReviewModel";

type DecisionAction = "ADJUST" | "NOT_OFFERED" | "DEFER";
type ResolutionTab =
  | "major-classes"
  | "national-catalog"
  | "academic-units"
  | "official-directories"
  | "major-class-history";
type AcademicUnitDecisionAction = "ADJUST" | "NOT_OFFERED";

const session = ref<AdminSession>({ roles: [] });
const items = ref<AdminMajorClassResolution[]>([]);
const nationalCatalog = ref<NationalMajorCatalogView>({
  versions: [],
  catalog_version: "",
  classes: [],
});
const selectedCatalogVersion = ref("");
const selectedCatalogClassCode = ref("");
const nationalCatalogQuery = ref("");
const academicUnitItems = ref<AdminAcademicUnitResolution[]>([]);
const officialSnapshots = ref<SchoolMajorDirectorySnapshot[]>([]);
const discoveryJobs = ref<MajorCategoryDiscoveryJob[]>([]);
const history = ref<MajorClassResolutionHistoryView>({
  changes: [],
  recompute_jobs: [],
  version_chains: [],
});
const selectedDiscoveryJob =
  ref<MajorCategoryDiscoveryJob | null>(null);
const discoveryActionJobID = ref("");
const selectedOfficialSnapshot =
  ref<SchoolMajorDirectorySnapshotDetail | null>(null);
const activeTab = ref<ResolutionTab>("major-classes");
const universityQuery = ref("");
const applicationYear = ref("");
const statusFilter = ref("");
const busy = ref(false);
const notice = ref("");
const authRequired = ref(false);
const officialUniversityQuery = ref("");
const officialUniversities = ref<CharterUniversity[]>([]);
const selectedOfficialUniversity = ref<CharterUniversity | null>(null);
const officialApplicationYear = ref("2025");
const officialSourceUrl = ref("");
const officialSourceVersion = ref("");
const officialFetchedAt = ref(defaultFetchedAtValue());
const officialFile = ref<File | null>(null);
const officialFileInput = ref<HTMLInputElement | null>(null);
const officialImporting = ref(false);
const dialog = ref<{
  item: AdminMajorClassResolution;
  action: DecisionAction;
  note: string;
  members: string;
  error: string;
  submitting: boolean;
} | null>(null);
const academicUnitDialog = ref<{
  item: AdminAcademicUnitResolution;
  action: AcademicUnitDecisionAction;
  note: string;
  selectedOfferingKeys: string[];
  province: string;
  error: string;
  submitting: boolean;
} | null>(null);
const {
  operationError,
  showOperationError,
  clearOperationError,
} = useOperationErrorDialog({
  loginHref: loginHrefFor("admin"),
  humanize: (cause, message) =>
    humanizeReviewMessage(cause instanceof Error ? cause.message : message),
});

const canGovern = computed(() =>
  session.value.roles.includes("DATA_GOVERNANCE"),
);
const selectedNationalCatalogVersion = computed(
  () =>
    nationalCatalog.value.versions.find(
      (version) =>
        version.catalog_version ===
        nationalCatalog.value.catalog_version,
    ) ??
    nationalCatalog.value.versions[0] ??
    null,
);
const filteredNationalCatalogClasses = computed(() => {
  const keyword = nationalCatalogQuery.value.trim().toLowerCase();
  if (!keyword) return nationalCatalog.value.classes;
  const matches = (value: string) =>
    value.toLowerCase().includes(keyword);
  return nationalCatalog.value.classes.filter(
    (item) =>
      matches(item.class_code) ||
      matches(item.class_name) ||
      item.majors.some(
        (major) =>
          matches(major.major_code) ||
          matches(major.major_name),
      ),
  );
});
const selectedNationalCatalogClass = computed(
  () =>
    filteredNationalCatalogClasses.value.find(
      (item) =>
        item.class_code === selectedCatalogClassCode.value,
    ) ??
    filteredNationalCatalogClasses.value[0] ??
    null,
);
const filteredNationalMajorCount = computed(() =>
  filteredNationalCatalogClasses.value.reduce(
    (total, item) => total + item.major_count,
    0,
  ),
);
const pendingCount = computed(() => {
  if (activeTab.value === "major-classes") {
    return items.value.filter((item) =>
      ["PROPOSED", "UNRESOLVED", "DEFERRED", "STALE"].includes(
        item.status,
      ),
    ).length;
  }
  if (activeTab.value === "academic-units") {
    return academicUnitItems.value.filter((item) =>
      ["PROPOSED", "UNRESOLVED", "STALE"].includes(item.status),
    ).length;
  }
  if (activeTab.value === "major-class-history") {
    return history.value.recompute_jobs.filter((job) =>
      ["QUEUED", "RUNNING"].includes(job.status),
    ).length;
  }
  if (activeTab.value === "national-catalog") {
    return 0;
  }
  return (
    officialSnapshots.value.filter(
      (item) => item.latest_status !== "PARSED",
    ).length +
    discoveryJobs.value.filter(
      (item) => item.status !== "SUCCEEDED",
    ).length
  );
});
const conflictingResolutionIds = computed(() => {
  const groups = new Map<string, AdminMajorClassResolution[]>();
  for (const item of items.value) {
    const scope = parseDefinitionScope(item.definition_scope_json);
    const layer =
      Object.keys(scope).length > 0
        ? "SCOPED"
        : item.source_type === "NATIONAL_CATALOG"
          ? "NATIONAL"
          : "GLOBAL";
    const scopeKey = Object.keys(scope)
      .sort()
      .map((key) => `${key}=${String(scope[key] ?? "")}`)
      .join("\u0000");
    const key = [
      item.normalized_class_name,
      layer,
      scopeKey,
    ].join("\u0001");
    groups.set(key, [...(groups.get(key) ?? []), item]);
  }
  return new Set(
    Array.from(groups.values())
      .filter((group) => group.length > 1)
      .flatMap((group) => group.map((item) => item.resolution_id)),
  );
});

onMounted(() => {
  const params = new URLSearchParams(window.location.search);
  const tab = params.get("tab");
  activeTab.value =
    tab === "academic-units"
      ? "academic-units"
      : tab === "national-catalog"
        ? "national-catalog"
      : tab === "official-directories"
        ? "official-directories"
        : tab === "major-class-history"
          ? "major-class-history"
          : "major-classes";
  void loadPage(params.get("snapshot_id") ?? "");
});

function newKey(prefix: string): string {
  return `${prefix}:${crypto.randomUUID()}`;
}

async function loadPage(snapshotId = ""): Promise<void> {
  busy.value = true;
  try {
    session.value = await getAdminSession();
    await loadItems();
    if (
      activeTab.value === "official-directories" &&
      snapshotId.trim()
    ) {
      selectedOfficialSnapshot.value =
        await getAdminSchoolMajorDirectory(snapshotId.trim());
    }
  } catch (cause) {
    handleError(cause, "加载范围解析失败");
  } finally {
    busy.value = false;
  }
}

async function loadItems(): Promise<void> {
  if (activeTab.value === "national-catalog") {
    await loadNationalCatalog();
    return;
  }
  if (activeTab.value === "academic-units") {
    academicUnitItems.value =
      await listAdminAcademicUnitResolutions({
        universityQuery: universityQuery.value,
        applicationYear: Number(applicationYear.value) || 0,
        status: statusFilter.value,
        limit: 200,
      });
    return;
  }
  if (activeTab.value === "official-directories") {
    const [snapshots, jobs] = await Promise.all([
      listAdminSchoolMajorDirectories({
        universityQuery: universityQuery.value,
        applicationYear: Number(applicationYear.value) || 0,
        limit: 200,
      }),
      listAdminMajorCategoryDiscoveryJobs({
        universityQuery: universityQuery.value,
        applicationYear: Number(applicationYear.value) || 0,
        limit: 200,
      }),
    ]);
    officialSnapshots.value = snapshots;
    discoveryJobs.value = jobs;
    return;
  }
  if (activeTab.value === "major-class-history") {
    history.value = await getAdminMajorClassResolutionHistory({
      universityQuery: universityQuery.value,
      applicationYear: Number(applicationYear.value) || 0,
      limit: 200,
    });
    return;
  }
  items.value = await listAdminMajorClassResolutions({
    universityQuery: universityQuery.value,
    applicationYear: Number(applicationYear.value) || 0,
    status: statusFilter.value,
    limit: 200,
  });
}

async function selectTab(tab: ResolutionTab): Promise<void> {
  if (activeTab.value === tab || busy.value) return;
  activeTab.value = tab;
  statusFilter.value = "";
  if (tab !== "official-directories") {
    selectedOfficialSnapshot.value = null;
  }
  const url = new URL(window.location.href);
  if (tab === "academic-units") {
    url.searchParams.set("tab", "academic-units");
  } else if (tab === "national-catalog") {
    url.searchParams.set("tab", "national-catalog");
    url.searchParams.delete("snapshot_id");
  } else if (tab === "official-directories") {
    url.searchParams.set("tab", "official-directories");
    url.searchParams.delete("snapshot_id");
  } else if (tab === "major-class-history") {
    url.searchParams.set("tab", "major-class-history");
    url.searchParams.delete("snapshot_id");
  } else {
    url.searchParams.delete("tab");
    url.searchParams.delete("snapshot_id");
  }
  window.history.replaceState(null, "", url);
  await applyFilters();
}

async function applyFilters(): Promise<void> {
  busy.value = true;
  try {
    await loadItems();
  } catch (cause) {
    handleError(
      cause,
      activeTab.value === "national-catalog"
        ? "加载国家专业目录失败"
        : "筛选范围解析失败",
    );
  } finally {
    busy.value = false;
  }
}

async function loadNationalCatalog(): Promise<void> {
  const result = await getAdminNationalMajorCatalog({
    catalogVersion: selectedCatalogVersion.value || undefined,
  });
  nationalCatalog.value = result;
  selectedCatalogVersion.value = result.catalog_version;
  if (
    !result.classes.some(
      (item) =>
        item.class_code === selectedCatalogClassCode.value,
    )
  ) {
    selectedCatalogClassCode.value =
      result.classes[0]?.class_code ?? "";
  }
}

function selectNationalCatalogClass(
  item: NationalMajorCatalogClass,
): void {
  selectedCatalogClassCode.value = item.class_code;
}

function handleError(cause: unknown, title: string): void {
  if (cause instanceof GatewayError && cause.status === 401) {
    authRequired.value = true;
  }
  showOperationError(cause, title);
}

async function confirmProposal(
  item: AdminMajorClassResolution,
): Promise<void> {
  busy.value = true;
  notice.value = "";
  try {
    await decideAdminMajorClassResolution({
      resolutionId: item.resolution_id,
      action: "CONFIRM",
      memberMajorNames: item.member_major_names,
      idempotencyKey: newKey("major-class-confirm"),
    });
    notice.value = "专业类别映射已确认，省份投影已重新排队。";
    await loadItems();
  } catch (cause) {
    handleError(cause, "确认专业类别映射失败");
  } finally {
    busy.value = false;
  }
}

function openDecision(
  item: AdminMajorClassResolution,
  action: DecisionAction,
): void {
  dialog.value = {
    item,
    action,
    note: "",
    members: item.member_major_names.join("\n"),
    error: "",
    submitting: false,
  };
}

function closeDecision(): void {
  if (dialog.value?.submitting) return;
  dialog.value = null;
}

async function submitDecision(): Promise<void> {
  const current = dialog.value;
  if (!current) return;
  const note = current.note.trim();
  if (!note) {
    current.error = "请填写处理说明。";
    return;
  }
  const members = current.members
    .split(/\n|、|,/)
    .map((item) => item.trim())
    .filter(Boolean);
  if (current.action === "ADJUST" && members.length === 0) {
    current.error = "请至少填写一个专业成员。";
    return;
  }
  current.submitting = true;
  current.error = "";
  try {
    await decideAdminMajorClassResolution({
      resolutionId: current.item.resolution_id,
      action: current.action,
      memberMajorNames: members,
      note,
      idempotencyKey: newKey(`major-class-${current.action.toLowerCase()}`),
    });
    notice.value =
      current.action === "NOT_OFFERED"
        ? "已确认该专业类别在当前执行范围未投放。"
        : current.action === "DEFER"
          ? "专业类别已暂缓，对应省份不会被启用。"
          : "专业类别成员已调整，省份投影已重新排队。";
    dialog.value = null;
    await loadItems();
  } catch (cause) {
    current.error = humanizeReviewMessage(
      cause instanceof Error ? cause.message : String(cause),
    );
  } finally {
    current.submitting = false;
  }
}

function academicUnitOfferingKey(
  offering: AcademicUnitPlanOffering,
): string {
  return `${offering.major_name}\u0000${offering.plan_program_type}`;
}

function planProgramTypeLabel(value: string): string {
  return (
    {
      NORMAL: "普通计划",
      OTHER: "其他特殊类型",
      NATIONAL_SPECIAL: "国家专项",
      LOCAL_SPECIAL: "地方专项",
      UNIVERSITY_SPECIAL: "高校专项",
      DIRECTED_SPECIAL: "定向类招生",
      ART_SPECIAL: "艺术类特殊招生",
      SPORTS_SPECIAL: "体育类特殊招生",
      UNKNOWN: "计划类型待确认",
    }[value] ?? value
  );
}

async function confirmAcademicUnitProposal(
  item: AdminAcademicUnitResolution,
): Promise<void> {
  if (!canGovern.value) return;
  busy.value = true;
  notice.value = "";
  try {
    await decideAdminAcademicUnitResolution({
      resolutionId: item.resolution_id,
      action: "CONFIRM",
      note: "确认推荐学院专业集合",
      idempotencyKey: newKey("academic-unit-confirm"),
    });
    notice.value = "学院专业集合已确认，省份投影已重新排队。";
    await loadItems();
  } catch (cause) {
    handleError(cause, "确认学院专业集合失败");
  } finally {
    busy.value = false;
  }
}

function openAcademicUnitDecision(
  item: AdminAcademicUnitResolution,
  action: AcademicUnitDecisionAction,
): void {
  const selectedKeys = item.member_offerings
    .map(academicUnitOfferingKey)
    .filter((key) =>
      item.available_offerings.some(
        (offering) => academicUnitOfferingKey(offering) === key,
      ),
    );
  academicUnitDialog.value = {
    item,
    action,
    note: "",
    selectedOfferingKeys: selectedKeys,
    province:
      item.available_provinces.find(
        (province) =>
          !item.not_offered_provinces.includes(province),
      ) ?? "",
    error: "",
    submitting: false,
  };
}

function closeAcademicUnitDecision(): void {
  if (academicUnitDialog.value?.submitting) return;
  academicUnitDialog.value = null;
}

async function submitAcademicUnitDecision(): Promise<void> {
  const current = academicUnitDialog.value;
  if (!current) return;
  const note = current.note.trim();
  if (!note) {
    current.error = "请填写处理说明。";
    return;
  }
  if (
    current.action === "ADJUST" &&
    current.selectedOfferingKeys.length === 0
  ) {
    current.error = "请至少选择一个成员专业。";
    return;
  }
  if (current.action === "NOT_OFFERED" && !current.province) {
    current.error = "请选择当前未投放的省份。";
    return;
  }
  const selected = new Set(current.selectedOfferingKeys);
  const memberOfferings = current.item.available_offerings
    .filter((offering) =>
      selected.has(academicUnitOfferingKey(offering)),
    )
    .map((offering) => ({
      major_name: offering.major_name,
      plan_program_type: offering.plan_program_type,
    }));
  current.submitting = true;
  current.error = "";
  try {
    await decideAdminAcademicUnitResolution({
      resolutionId: current.item.resolution_id,
      action: current.action,
      memberOfferings,
      province: current.province,
      note,
      idempotencyKey: newKey(
        `academic-unit-${current.action.toLowerCase()}`,
      ),
    });
    notice.value =
      current.action === "NOT_OFFERED"
        ? `已确认${current.province}当前招生数据修订版未投放“${current.item.normalized_unit_name}”。`
        : "学院专业集合已调整并确认，省份投影已重新排队。";
    academicUnitDialog.value = null;
    await loadItems();
  } catch (cause) {
    current.error = humanizeReviewMessage(
      cause instanceof Error ? cause.message : String(cause),
    );
  } finally {
    current.submitting = false;
  }
}

function defaultFetchedAtValue(): string {
  const now = new Date();
  const local = new Date(
    now.getTime() - now.getTimezoneOffset() * 60_000,
  );
  return local.toISOString().slice(0, 16);
}

function fileToBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const result = String(reader.result ?? "");
      resolve(
        result.includes(",") ? result.split(",", 2)[1] : result,
      );
    };
    reader.onerror = () =>
      reject(reader.error ?? new Error("FILE_READ_FAILED"));
    reader.readAsDataURL(file);
  });
}

function officialMediaType(fileName: string): string {
  const extension = fileName.toLowerCase().split(".").pop();
  if (extension === "pdf") return "application/pdf";
  if (extension === "html" || extension === "htm") {
    return "text/html";
  }
  return "text/plain";
}

function onOfficialFileChange(event: Event): void {
  const input = event.target as HTMLInputElement;
  officialFile.value = input.files?.[0] ?? null;
}

async function searchOfficialUniversities(): Promise<void> {
  const query = officialUniversityQuery.value.trim();
  if (!query) {
    officialUniversities.value = [];
    return;
  }
  busy.value = true;
  try {
    officialUniversities.value =
      await searchCharterUniversities(query);
  } catch (cause) {
    handleError(cause, "查询学校失败");
  } finally {
    busy.value = false;
  }
}

function selectOfficialUniversity(
  university: CharterUniversity,
): void {
  selectedOfficialUniversity.value = university;
  officialUniversityQuery.value = university.name;
  officialUniversities.value = [];
}

async function importOfficialDirectory(): Promise<void> {
  if (!canGovern.value || officialImporting.value) return;
  const university = selectedOfficialUniversity.value;
  const file = officialFile.value;
  const year = Number(officialApplicationYear.value);
  const sourceUrl = officialSourceUrl.value.trim();
  if (!university) {
    showOperationError(
      new Error("请先查询并选择学校。"),
      "导入官方招生目录失败",
    );
    return;
  }
  if (!Number.isInteger(year) || year < 2000 || year > 2100) {
    showOperationError(
      new Error("请填写有效的报考年份。"),
      "导入官方招生目录失败",
    );
    return;
  }
  if (!sourceUrl) {
    showOperationError(
      new Error("请填写官方来源 URL。"),
      "导入官方招生目录失败",
    );
    return;
  }
  if (!file) {
    showOperationError(
      new Error("请选择 HTML、PDF 或 TXT 官方目录文件。"),
      "导入官方招生目录失败",
    );
    return;
  }
  if (file.size > 20 * 1024 * 1024) {
    showOperationError(
      new Error("官方目录文件不能超过 20MB。"),
      "导入官方招生目录失败",
    );
    return;
  }
  if (!officialFetchedAt.value) {
    showOperationError(
      new Error("请填写抓取时间。"),
      "导入官方招生目录失败",
    );
    return;
  }
  officialImporting.value = true;
  notice.value = "";
  try {
    const detail = await importAdminSchoolMajorDirectory({
      universityId: university.university_id,
      applicationYear: year,
      fileName: file.name,
      mediaType: officialMediaType(file.name),
      contentBase64: await fileToBase64(file),
      sourceUrl,
      sourceVersion: officialSourceVersion.value.trim(),
      fetchedAt: new Date(officialFetchedAt.value).toISOString(),
      discoveryJobId: selectedDiscoveryJob.value?.job_id,
    });
    selectedOfficialSnapshot.value = detail;
    await loadItems();
    officialFile.value = null;
    if (officialFileInput.value) {
      officialFileInput.value.value = "";
    }
    notice.value =
      selectedDiscoveryJob.value
        ? "官方招生目录快照已上传，发现任务已按同一证据契约处理。"
        : detail.latest_status === "PARSED"
          ? "官方招生目录快照已保存，成员证据已解析。"
          : "官方招生目录快照已保存，但需要人工核对解析状态和失败原因。";
    selectedDiscoveryJob.value = null;
  } catch (cause) {
    handleError(cause, "导入官方招生目录失败");
  } finally {
    officialImporting.value = false;
  }
}

async function openOfficialSnapshot(snapshotId: string): Promise<void> {
  busy.value = true;
  try {
    selectedOfficialSnapshot.value =
      await getAdminSchoolMajorDirectory(snapshotId);
    const url = new URL(window.location.href);
    url.searchParams.set("tab", "official-directories");
    url.searchParams.set("snapshot_id", snapshotId);
    window.history.replaceState(null, "", url);
  } catch (cause) {
    handleError(cause, "加载官方目录快照失败");
  } finally {
    busy.value = false;
  }
}

function closeOfficialSnapshot(): void {
  selectedOfficialSnapshot.value = null;
  const url = new URL(window.location.href);
  url.searchParams.delete("snapshot_id");
  window.history.replaceState(null, "", url);
}

function officialSnapshotSourceLabel(kind?: string): string {
  return (
    {
      AUTO_DISCOVERY: "自动发现",
      MANUAL_UPLOAD: "人工上传",
    }[kind ?? ""] ??
    kind ??
    "人工上传"
  );
}

function discoveryJobStatusLabel(status?: string): string {
  return (
    {
      QUEUED: "等待发现",
      RUNNING: "正在发现",
      RETRY_WAIT: "等待重试",
      SUCCEEDED: "已完成",
      NEEDS_MATERIAL: "待补充官方材料",
    }[status ?? ""] ?? status ?? ""
  );
}

function discoveryJobStatusTone(status?: string): string {
  return (
    {
      QUEUED: "neutral",
      RUNNING: "warning",
      RETRY_WAIT: "warning",
      SUCCEEDED: "success",
      NEEDS_MATERIAL: "danger",
    }[status ?? ""] ?? "neutral"
  );
}

function discoverySourceOriginLabel(origin?: string): string {
  return (
    {
      CHARTER_LINK: "章程明确链接",
      CHARTER_SOURCE: "章程来源页",
      SCHOOL_WEBSITE: "学校官网",
      DIRECTORY_LINK: "官网目录链接",
    }[origin ?? ""] ?? origin ?? ""
  );
}

function discoveryJobResolvedClasses(job: MajorCategoryDiscoveryJob): string[] {
  const value = job.result_json?.resolved_class_names;
  return Array.isArray(value)
    ? value.map((item) => String(item))
    : [];
}

function discoveryJobSnapshotHref(job: MajorCategoryDiscoveryJob): string {
  return `/admin/major-class-resolutions.html?tab=official-directories&snapshot_id=${encodeURIComponent(job.snapshot_id)}`;
}

function selectDiscoveryJobForUpload(job: MajorCategoryDiscoveryJob): void {
  selectedDiscoveryJob.value = job;
  selectedOfficialUniversity.value = {
    university_id: job.university_id,
    school_id: "",
    name: job.university_name,
    province: "",
  };
  officialUniversityQuery.value = job.university_name;
  officialApplicationYear.value = String(job.application_year);
  const preferred = job.source_candidates.find((item) => item.explicit);
  officialSourceUrl.value =
    preferred?.url ||
    job.source_candidates[0]?.url ||
    job.university_website;
  officialSourceVersion.value = "";
  selectedOfficialSnapshot.value = null;
  const uploadSection = document.querySelector(
    ".official-directory-upload",
  ) as HTMLElement | null;
  uploadSection?.scrollIntoView?.({
    behavior: "smooth",
    block: "start",
  });
}

function clearSelectedDiscoveryJob(): void {
  selectedDiscoveryJob.value = null;
}

async function retryDiscoveryJob(
  job: MajorCategoryDiscoveryJob,
): Promise<void> {
  if (!canGovern.value || discoveryActionJobID.value) return;
  discoveryActionJobID.value = job.job_id;
  notice.value = "";
  try {
    await retryAdminMajorCategoryDiscoveryJob({
      jobId: job.job_id,
      reason: "数据治理员手动重新发现学校官方招生目录",
      idempotencyKey: newKey("major-category-discovery-retry"),
    });
    notice.value = "官方招生目录发现任务已重新排队。";
    await loadItems();
  } catch (cause) {
    handleError(cause, "重试官方目录发现失败");
  } finally {
    discoveryActionJobID.value = "";
  }
}

function officialRawURL(snapshot: SchoolMajorDirectorySnapshot): string {
  return (
    snapshot.raw_content_url ||
    `/v1/admin/school-major-directories/${encodeURIComponent(snapshot.snapshot_id)}/raw`
  );
}

function formatDateTime(value?: string): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString("zh-CN", { hour12: false });
}

function formatBytes(value: number): string {
  if (!Number.isFinite(value) || value <= 0) return "0 B";
  if (value < 1024) return `${value} B`;
  if (value < 1024 * 1024) {
    return `${(value / 1024).toFixed(1)} KB`;
  }
  return `${(value / 1024 / 1024).toFixed(1)} MB`;
}

function officialSnapshotStatusLabel(status?: string): string {
  return (
    {
      PARSED: "已解析",
      NEEDS_REVIEW: "待人工核对",
      FAILED: "解析失败",
    }[status ?? ""] ?? "尚无解析结果"
  );
}

function officialSnapshotStatusTone(status?: string): string {
  return (
    {
      PARSED: "success",
      NEEDS_REVIEW: "warning",
      FAILED: "danger",
    }[status ?? ""] ?? "neutral"
  );
}

function extractionMethodLabel(method?: string): string {
  return (
    {
      DETERMINISTIC_TABLE: "确定性表格解析",
      MODEL_ASSISTED: "模型辅助（逐字证据校验）",
      HYBRID: "确定性 + 模型混合解析",
    }[method ?? ""] ??
    method ??
    ""
  );
}

function academicUnitStatusLabel(
  status: AdminAcademicUnitResolution["status"],
): string {
  return {
    AUTO_VERIFIED: "官方证据已核验",
    PROPOSED: "待确认推荐映射",
    CONFIRMED: "已确认",
    UNRESOLVED: "待补充证据",
    STALE: "依赖已变化",
  }[status];
}

function academicUnitStatusTone(
  status: AdminAcademicUnitResolution["status"],
): string {
  return {
    AUTO_VERIFIED: "success",
    PROPOSED: "warning",
    CONFIRMED: "success",
    UNRESOLVED: "danger",
    STALE: "warning",
  }[status];
}

function academicUnitDecisionTitle(
  action: AcademicUnitDecisionAction,
): string {
  return action === "ADJUST"
    ? "调整学院专业集合"
    : "确认本省未投放";
}

function academicUnitDecisionSubmitLabel(
  action: AcademicUnitDecisionAction,
): string {
  return action === "ADJUST" ? "保存并确认" : "确认未投放";
}

function availableProvincesForUnit(
  item: AdminAcademicUnitResolution,
): string[] {
  return item.available_provinces.filter(
    (province) => !item.not_offered_provinces.includes(province),
  );
}

function dependencyChangeKindLabel(value: string): string {
  return (
    {
      NATIONAL_CATALOG: "国家专业目录更新",
      OFFICIAL_SNAPSHOT: "学校官方目录快照更新",
      ADMISSION_PLAN: "招生计划修订",
      COMPLETE_MEMBER_NOTE: "完整成员备注更新",
      CATEGORY_DISPOSITION: "人工类别处置",
      LEGACY_MIGRATION: "历史类别迁移回算",
    }[value] ?? value
  );
}

function recomputeJobStatusLabel(value: string): string {
  return (
    {
      QUEUED: "待重算",
      RUNNING: "重算中",
      SUCCEEDED: "已完成",
      FAILED: "失败",
    }[value] ?? value
  );
}

function recomputeJobStatusTone(value: string): string {
  return (
    {
      QUEUED: "warning",
      RUNNING: "warning",
      SUCCEEDED: "success",
      FAILED: "danger",
    }[value] ?? "neutral"
  );
}

function shortDigest(value?: string): string {
  const normalized = String(value ?? "").trim();
  if (!normalized) return "—";
  return normalized.length > 16
    ? `${normalized.slice(0, 16)}…`
    : normalized;
}

function resolutionStatusLabel(status: string): string {
  return (
    {
      AUTO_VERIFIED: "已核验通过",
      PROPOSED: "待确认推荐映射",
      UNRESOLVED: "待补充证据",
      CONFIRMED_NOT_OFFERED: "本范围未投放",
      DEFERRED: "已暂缓",
      STALE: "依赖已变化",
    }[status] ?? status
  );
}

function statusLabel(status: AdminMajorClassResolution["status"]): string {
  return {
    AUTO_VERIFIED: "已核验通过",
    PROPOSED: "待确认推荐映射",
    UNRESOLVED: "待补充证据",
    CONFIRMED_NOT_OFFERED: "本范围未投放",
    DEFERRED: "已暂缓",
    STALE: "依赖已变化",
  }[status];
}

function statusTone(status: AdminMajorClassResolution["status"]): string {
  return {
    AUTO_VERIFIED: "success",
    PROPOSED: "warning",
    UNRESOLVED: "danger",
    CONFIRMED_NOT_OFFERED: "neutral",
    DEFERRED: "danger",
    STALE: "warning",
  }[status];
}

function catalogCoverageLabel(value?: string): string {
  return (
    {
      COMPLETE: "完整目录",
      PARTIAL: "部分目录",
    }[value ?? ""] ?? value ?? ""
  );
}

function nationalMajorTypeLabel(
  majorType: NationalMajorCatalogMajor["major_type"],
): string {
  return {
    BASIC: "基本专业",
    SPECIAL: "特设专业",
    STATE_CONTROLLED: "国家控制布点专业",
  }[majorType];
}

function catalogMemberLabel(member: MajorCatalogMember): string {
  const name =
    member.school_major_name || member.national_major_name;
  return member.national_major_code
    ? `${member.national_major_code} · ${name}`
    : name;
}

function resolutionSourceLabel(value?: string): string {
  return (
    {
      PLAN_MEMBER_NOTE: "招生计划完整成员备注",
      PLAN_MEMBER_NOTE_CANDIDATE: "成员备注不完整（候选）",
      PLAN_MEMBER_NOTE_CONFLICT: "成员备注冲突",
      PLAN_MEMBER_NOTE_AMBIGUOUS: "成员备注归类歧义",
      STRUCTURED_MEMBER_TABLE: "结构化成员表",
      NATIONAL_CATALOG: "国家专业目录",
      SCHOOL_MATERIAL: "学校材料",
      SCHOOL_PLAN_MAJOR_CODE: "学校专业代码",
      SCHOOL_PLAN_MAJOR_CODE_PROPOSAL: "专业代码候选",
      MANUAL_CONFIRMATION: "人工确认",
      CONFIRMED_NOT_OFFERED: "人工确认未投放",
      LOCAL_NOTE_ONLY: "局部备注（不完整）",
      SCHOOL_DIRECTORY: "学校官方招生目录",
      SCHOOL_DIRECTORY_CANDIDATE: "官方目录不完整候选",
      SCHOOL_DIRECTORY_CONFLICT: "官方目录冲突",
      SCHOOL_DIRECTORY_INCOMPLETE: "官方目录证据不足",
      LEGACY: "历史解析",
    }[value ?? ""] ??
    value ??
    ""
  );
}

function parseDefinitionScope(
  value?: string,
): Record<string, unknown> {
  if (!value?.trim()) return {};
  try {
    const parsed = JSON.parse(value);
    return parsed &&
      typeof parsed === "object" &&
      !Array.isArray(parsed)
      ? parsed
      : {};
  } catch {
    return {};
  }
}

function definitionScopeLabel(
  scope: Record<string, unknown>,
): string {
  const parts: string[] = [];
  for (const key of [
    "province",
    "category",
    "batch",
    "major_group",
    "plan_program_type",
    "member_note_sha256",
  ]) {
    const value = String(scope[key] ?? "").trim();
    if (!value) continue;
    if (key === "major_group") {
      parts.push(`${value}组`);
    } else if (key === "plan_program_type") {
      parts.push(planProgramTypeLabel(value));
    } else if (key === "member_note_sha256") {
      parts.push(`备注哈希 ${value.slice(0, 8)}`);
    } else {
      parts.push(value);
    }
  }
  return parts.length ? parts.join(" · ") : "学校年度通用范围";
}

function resolutionConflictLabel(
  sourceType?: string,
): string {
  return (
    {
      PLAN_MEMBER_NOTE_CONFLICT:
        "冲突：同一计划行作用域下存在多个不同定义，当前省份不能启用。",
      PLAN_MEMBER_NOTE_AMBIGUOUS:
        "冲突：成员无法唯一定位到国家目录，当前省份不能启用。",
      SCHOOL_DIRECTORY_CONFLICT:
        "冲突：学校官方招生目录对同一类别给出了不同或不足的成员集合。",
    }[sourceType ?? ""] ?? ""
  );
}

function actionTitle(action: DecisionAction): string {
  return {
    ADJUST: "调整专业成员",
    NOT_OFFERED: "确认本范围未投放",
    DEFER: "暂缓处理",
  }[action];
}

function actionSubmitLabel(action: DecisionAction): string {
  return {
    ADJUST: "保存专业成员",
    NOT_OFFERED: "确认未投放",
    DEFER: "确认暂缓",
  }[action];
}
</script>

<template>
  <main class="admin-shell major-class-resolution-shell">
    <AdminHeader :session="session" active="majorClasses" />

    <section class="admin-page-heading">
      <div>
        <span class="admin-page-kicker">数据治理</span>
        <h1>范围解析</h1>
        <p>
          核对规则中的专业类别或校内教学单位与官方材料、当年招生计划。
          未解析的范围不能直接忽略；国家专业目录作为只读标准参考。
        </p>
      </div>
    </section>

    <nav
      v-if="!authRequired"
      class="admin-panel scope-resolution-tabs"
      aria-label="范围解析类型"
    >
      <button
        type="button"
        :class="{ active: activeTab === 'major-classes' }"
        @click="selectTab('major-classes')"
      >
        专业类别
      </button>
      <button
        type="button"
        :class="{ active: activeTab === 'national-catalog' }"
        @click="selectTab('national-catalog')"
      >
        国家专业目录
      </button>
      <button
        type="button"
        :class="{ active: activeTab === 'academic-units' }"
        @click="selectTab('academic-units')"
      >
        校内教学单位
      </button>
      <button
        type="button"
        :class="{ active: activeTab === 'official-directories' }"
        @click="selectTab('official-directories')"
      >
        官方招生目录
      </button>
      <button
        type="button"
        :class="{ active: activeTab === 'major-class-history' }"
        @click="selectTab('major-class-history')"
      >
        变更与版本
      </button>
    </nav>

    <p v-if="authRequired" class="admin-alert error">
      需要员工登录。请前往 <a href="/admin/login.html">员工登录</a>。
    </p>
    <p v-if="notice" class="admin-alert success">{{ notice }}</p>

    <section
      v-if="!authRequired && activeTab !== 'national-catalog'"
      class="admin-panel major-class-resolution-filters"
    >
      <label>
        学校
        <input
          v-model="universityQuery"
          type="search"
          placeholder="输入学校名称"
          @keydown.enter="applyFilters"
        />
      </label>
      <label>
        报考年份
        <input
          v-model="applicationYear"
          type="number"
          min="2000"
          max="2100"
          placeholder="2025"
          @change="applyFilters"
        />
      </label>
      <label>
        状态
        <select
          v-if="
            activeTab === 'major-classes' ||
            activeTab === 'academic-units'
          "
          v-model="statusFilter"
          @change="applyFilters"
        >
          <option value="">全部状态</option>
          <template v-if="activeTab === 'major-classes'">
            <option value="PROPOSED">待确认推荐映射</option>
            <option value="UNRESOLVED">待补充证据</option>
            <option value="DEFERRED">已暂缓</option>
            <option value="STALE">依赖已变化</option>
            <option value="AUTO_VERIFIED">已核验通过</option>
            <option value="CONFIRMED_NOT_OFFERED">本范围未投放</option>
          </template>
          <template v-else>
            <option value="PROPOSED">待确认推荐映射</option>
            <option value="UNRESOLVED">待补充证据</option>
            <option value="CONFIRMED">已确认</option>
            <option value="STALE">依赖已变化</option>
            <option value="AUTO_VERIFIED">官方证据已核验</option>
          </template>
        </select>
        <span v-else class="official-filter-note">
          {{
            activeTab === "official-directories"
              ? "按解析状态在下方查看"
              : "按依赖变化与版本链在下方查看"
          }}
        </span>
      </label>
      <button
        type="button"
        class="admin-primary-button"
        :disabled="busy"
        @click="applyFilters"
      >
        查询
      </button>
    </section>

    <section
      v-if="!authRequired && activeTab === 'national-catalog'"
      class="admin-panel major-class-resolution-filters national-catalog-filters"
    >
      <label>
        搜索专业类或专业
        <input
          v-model="nationalCatalogQuery"
          type="search"
          placeholder="输入专业类、专业名称或代码"
        />
      </label>
      <label>
        目录版本
        <select
          v-model="selectedCatalogVersion"
          :disabled="!nationalCatalog.versions.length"
          @change="applyFilters"
        >
          <option
            v-for="version in nationalCatalog.versions"
            :key="version.catalog_version"
            :value="version.catalog_version"
          >
            {{ version.catalog_version }} ·
            {{ catalogCoverageLabel(version.coverage_status) }} ·
            {{ version.class_count }} 类 /
            {{ version.major_count }} 专业
          </option>
        </select>
      </label>
      <button
        type="button"
        class="admin-primary-button"
        :disabled="busy"
        @click="applyFilters"
      >
        重新加载
      </button>
    </section>

    <section
      v-if="!authRequired && activeTab === 'national-catalog'"
      class="national-catalog-shell"
    >
      <div
        v-if="!nationalCatalog.versions.length"
        class="admin-panel major-class-empty"
      >
        当前没有可查看的国家专业目录版本。
      </div>

      <template v-else>
        <section class="admin-panel national-catalog-overview">
          <header class="charter-panel-header">
            <div>
              <span class="panel-kicker">只读参考</span>
              <h2>国家本科专业目录</h2>
            </div>
            <span
              class="admin-status"
              :data-tone="
                selectedNationalCatalogVersion?.coverage_status ===
                'COMPLETE'
                  ? 'success'
                  : 'warning'
              "
            >
              {{
                catalogCoverageLabel(
                  selectedNationalCatalogVersion?.coverage_status,
                ) || "目录版本"
              }}
            </span>
          </header>

          <p class="major-class-note">
            国家专业目录用于说明标准专业类及成员专业，
            不代表某所学校在具体省份的实际招生范围。
            学校年度范围和省份计划绑定仍在“专业类别”中核对。
          </p>

          <div
            v-if="selectedNationalCatalogVersion"
            class="national-catalog-stats"
          >
            <div>
              <strong>
                {{ selectedNationalCatalogVersion.class_count }}
              </strong>
              <span>专业类</span>
            </div>
            <div>
              <strong>
                {{ selectedNationalCatalogVersion.major_count }}
              </strong>
              <span>专业</span>
            </div>
            <div>
              <strong>
                {{ selectedNationalCatalogVersion.basic_major_count }}
              </strong>
              <span>基本专业</span>
            </div>
            <div>
              <strong>
                {{ selectedNationalCatalogVersion.special_major_count }}
              </strong>
              <span>特设专业</span>
            </div>
            <div>
              <strong>
                {{
                  selectedNationalCatalogVersion.state_controlled_major_count
                }}
              </strong>
              <span>国家控制布点专业</span>
            </div>
          </div>

          <dl
            v-if="selectedNationalCatalogVersion"
            class="school-directory-meta national-catalog-meta"
          >
            <div>
              <dt>目录版本</dt>
              <dd>
                {{ selectedNationalCatalogVersion.catalog_version }}
              </dd>
            </div>
            <div>
              <dt>生效年份</dt>
              <dd>
                {{ selectedNationalCatalogVersion.effective_year }} 年
              </dd>
            </div>
            <div>
              <dt>封存状态</dt>
              <dd>
                {{
                  selectedNationalCatalogVersion.is_sealed
                    ? "已封存（不可修改）"
                    : "未封存"
                }}
              </dd>
            </div>
            <div>
              <dt>创建时间</dt>
              <dd>
                {{ formatDateTime(selectedNationalCatalogVersion.created_at) }}
              </dd>
            </div>
            <div>
              <dt>规范化内容哈希</dt>
              <dd class="official-hash">
                {{ selectedNationalCatalogVersion.content_sha256 }}
              </dd>
            </div>
            <div>
              <dt>官方来源</dt>
              <dd>
                <a
                  :href="selectedNationalCatalogVersion.source_uri"
                  target="_blank"
                  rel="noreferrer"
                >
                  {{ selectedNationalCatalogVersion.source_uri }}
                </a>
              </dd>
            </div>
          </dl>

          <p
            v-if="
              selectedNationalCatalogVersion?.coverage_status ===
              'PARTIAL'
            "
            class="admin-alert warning"
          >
            当前选择的是部分目录版本，只包含已导入的
            {{ selectedNationalCatalogVersion.class_count }}
            个专业类，不能作为完整国家目录使用。
          </p>
        </section>

        <section class="admin-panel national-catalog-results">
          <header class="charter-panel-header">
            <div>
              <span class="panel-kicker">标准专业类</span>
              <h2>
                {{ filteredNationalCatalogClasses.length }} 个专业类
              </h2>
            </div>
            <span class="admin-status" data-tone="neutral">
              {{ filteredNationalMajorCount }} 个专业
            </span>
          </header>

          <div
            v-if="!filteredNationalCatalogClasses.length"
            class="major-class-empty"
          >
            没有匹配的国家专业类或专业。
          </div>

          <div
            v-else
            class="national-catalog-layout"
          >
            <div
              class="national-catalog-class-list"
              aria-label="国家专业类列表"
            >
              <button
                v-for="item in filteredNationalCatalogClasses"
                :key="item.class_code"
                type="button"
                class="national-catalog-class-button"
                :class="{
                  active:
                    selectedNationalCatalogClass?.class_code ===
                    item.class_code,
                }"
                :aria-pressed="
                  selectedNationalCatalogClass?.class_code ===
                  item.class_code
                "
                @click="selectNationalCatalogClass(item)"
              >
                <code>{{ item.class_code }}</code>
                <strong>{{ item.class_name }}</strong>
                <small>{{ item.major_count }} 个专业</small>
              </button>
            </div>

            <article
              v-if="selectedNationalCatalogClass"
              class="national-catalog-detail"
            >
              <header>
                <div>
                  <small>
                    专业类顺序
                    {{ selectedNationalCatalogClass.class_order }}
                  </small>
                  <h3>
                    {{ selectedNationalCatalogClass.class_code }} ·
                    {{ selectedNationalCatalogClass.class_name }}
                  </h3>
                </div>
                <span class="admin-status" data-tone="neutral">
                  {{ selectedNationalCatalogClass.major_count }} 个标准专业
                </span>
              </header>

              <div
                v-if="
                  !selectedNationalCatalogClass.majors.length
                "
                class="major-class-empty"
              >
                当前目录版本未包含该专业类的成员专业。
              </div>

              <div
                v-else
                class="national-major-table-wrap"
              >
                <table class="national-major-table">
                  <thead>
                    <tr>
                      <th>国家专业代码</th>
                      <th>专业名称</th>
                      <th>专业类型</th>
                      <th>顺序</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr
                      v-for="major in selectedNationalCatalogClass.majors"
                      :key="major.major_code"
                    >
                      <td><code>{{ major.major_code }}</code></td>
                      <td>{{ major.major_name }}</td>
                      <td>
                        <span
                          class="major-type-badge"
                          :data-major-type="
                            major.major_type.toLowerCase()
                          "
                        >
                          {{ nationalMajorTypeLabel(major.major_type) }}
                        </span>
                      </td>
                      <td>{{ major.member_order }}</td>
                    </tr>
                  </tbody>
                </table>
              </div>
            </article>
          </div>
        </section>
      </template>
    </section>

    <section
      v-if="!authRequired && activeTab === 'major-classes'"
      class="admin-panel"
    >
      <header class="charter-panel-header">
        <div>
          <span class="panel-kicker">待处理队列</span>
          <h2>{{ items.length }} 个专业类别</h2>
        </div>
        <span class="admin-status" data-tone="warning">
          {{ pendingCount }} 个需要关注
        </span>
      </header>

      <div v-if="!items.length" class="major-class-empty">
        没有匹配的专业类别解析任务。
      </div>

      <article
        v-for="item in items"
        :key="item.resolution_id"
        class="major-class-card"
        :data-status="item.status.toLowerCase()"
      >
        <header>
          <div>
            <small>
              {{ item.university_name }} · {{ item.application_year }}年 ·
              第 {{ item.version }} 版
            </small>
            <h3>{{ item.normalized_class_name }}</h3>
          </div>
          <span
            class="admin-status"
            :data-tone="statusTone(item.status)"
          >
            {{ statusLabel(item.status) }}
          </span>
        </header>

        <div class="major-class-impact">
          <span>影响 {{ item.impact_rule_count }} 条规则</span>
          <span>涉及 {{ item.impact_major_group_count }} 个专业组</span>
          <span v-if="item.standard_class_code">
            国家代码族 {{ item.standard_class_code }}
            {{ item.standard_class_name }}
          </span>
          <span v-if="item.catalog_version">
            目录版本 {{ item.catalog_version }}
          </span>
          <span v-if="item.catalog_source_uri">
            目录来源 {{ item.catalog_source_uri }}
          </span>
          <span v-if="item.catalog_coverage_status">
            目录覆盖
            {{ catalogCoverageLabel(item.catalog_coverage_status) }}
          </span>
          <span v-if="item.source_type">
            解析来源 {{ resolutionSourceLabel(item.source_type) }}
          </span>
          <span v-if="item.source_snapshot_id">
            官方快照
            <a
              :href="`/admin/major-class-resolutions.html?tab=official-directories&snapshot_id=${encodeURIComponent(item.source_snapshot_id)}`"
            >
              查看来源与证据
            </a>
          </span>
          <span>
            作用域
            {{
              definitionScopeLabel(
                parseDefinitionScope(item.definition_scope_json),
              )
            }}
          </span>
        </div>

        <p
          v-if="
            resolutionConflictLabel(item.source_type) ||
            conflictingResolutionIds.has(item.resolution_id)
          "
          class="admin-alert error"
        >
          {{
            resolutionConflictLabel(item.source_type) ||
            "冲突：同一学校年度、同一类别和作用域存在多个不同定义，当前省份不能启用。"
          }}
        </p>
        <p class="major-class-evidence">{{ item.evidence_summary }}</p>
        <div
          v-if="item.member_majors?.length"
          class="major-name-chips"
        >
          <span
            v-for="member in item.member_majors"
            :key="
              `${member.national_major_code}:${member.school_major_name}`
            "
          >
            {{ catalogMemberLabel(member) }}
          </span>
        </div>
        <div
          v-else-if="item.member_major_names.length"
          class="major-name-chips"
        >
          <span
            v-for="name in item.member_major_names"
            :key="name"
          >
            {{ name }}
          </span>
        </div>
        <p v-if="item.decision_note" class="major-class-note">
          处理说明：{{ item.decision_note }}
        </p>

        <footer class="major-class-actions">
          <button
            v-if="item.status === 'PROPOSED'"
            type="button"
            class="admin-primary-button"
            :disabled="busy || !canGovern"
            @click="confirmProposal(item)"
          >
            采用推荐映射
          </button>
          <button
            v-if="['PROPOSED', 'UNRESOLVED'].includes(item.status)"
            type="button"
            class="admin-secondary-button"
            :disabled="busy || !canGovern"
            @click="openDecision(item, 'ADJUST')"
          >
            调整专业成员
          </button>
          <button
            v-if="['PROPOSED', 'UNRESOLVED'].includes(item.status)"
            type="button"
            class="admin-secondary-button"
            :disabled="busy || !canGovern"
            @click="openDecision(item, 'NOT_OFFERED')"
          >
            确认本范围未投放
          </button>
          <button
            v-if="!['DEFERRED', 'CONFIRMED_NOT_OFFERED'].includes(item.status)"
            type="button"
            class="admin-danger-button"
            :disabled="busy || !canGovern"
            @click="openDecision(item, 'DEFER')"
          >
            暂缓处理
          </button>
          <small v-if="!canGovern">
            当前账号没有数据治理权限，只能查看。
          </small>
        </footer>
      </article>
    </section>

    <section
      v-if="!authRequired && activeTab === 'academic-units'"
      class="admin-panel"
    >
      <header class="charter-panel-header">
        <div>
          <span class="panel-kicker">待处理队列</span>
          <h2>{{ academicUnitItems.length }} 个校内教学单位</h2>
        </div>
        <span class="admin-status" data-tone="warning">
          {{ pendingCount }} 个需要关注
        </span>
      </header>

      <div
        v-if="!academicUnitItems.length"
        class="major-class-empty"
      >
        没有匹配的校内教学单位解析任务。
      </div>

      <article
        v-for="item in academicUnitItems"
        :key="item.resolution_id"
        class="major-class-card academic-unit-card"
        :data-status="item.status.toLowerCase()"
      >
        <header>
          <div>
            <small>
              {{ item.university_name }} · {{ item.application_year }}年 ·
              第 {{ item.version }} 版
            </small>
            <h3>{{ item.normalized_unit_name }}</h3>
          </div>
          <span
            class="admin-status"
            :data-tone="academicUnitStatusTone(item.status)"
          >
            {{ academicUnitStatusLabel(item.status) }}
          </span>
        </header>

        <div class="major-class-impact">
          <span>影响 {{ item.impact_rule_count }} 条规则</span>
          <span>涉及 {{ item.impact_major_group_count }} 个专业组</span>
          <span v-if="item.not_offered_provinces.length">
            已确认未投放：
            {{ item.not_offered_provinces.join("、") }}
          </span>
        </div>

        <p class="major-class-evidence">{{ item.evidence_summary }}</p>
        <div
          v-if="item.member_offerings.length"
          class="major-name-chips"
        >
          <span
            v-for="offering in item.member_offerings"
            :key="academicUnitOfferingKey(offering)"
          >
            {{ offering.major_name }} ·
            {{ planProgramTypeLabel(offering.plan_program_type) }}
          </span>
        </div>
        <p v-if="item.decision_note" class="major-class-note">
          处理说明：{{ item.decision_note }}
        </p>

        <footer class="major-class-actions">
          <button
            v-if="item.status === 'PROPOSED'"
            type="button"
            class="admin-primary-button"
            :disabled="busy || !canGovern"
            @click="confirmAcademicUnitProposal(item)"
          >
            采用推荐映射
          </button>
          <button
            v-if="['PROPOSED', 'UNRESOLVED'].includes(item.status)"
            type="button"
            class="admin-secondary-button"
            :disabled="busy || !canGovern"
            @click="openAcademicUnitDecision(item, 'ADJUST')"
          >
            调整学院专业集合
          </button>
          <button
            v-if="['PROPOSED', 'UNRESOLVED'].includes(item.status)"
            type="button"
            class="admin-secondary-button"
            :disabled="
              busy ||
              !canGovern ||
              item.available_provinces.length === 0
            "
            @click="openAcademicUnitDecision(item, 'NOT_OFFERED')"
          >
            确认本省未投放
          </button>
          <small v-if="!canGovern">
            当前账号没有数据治理权限，只能查看。
          </small>
        </footer>
      </article>
    </section>

    <div
      v-if="!authRequired && activeTab === 'official-directories'"
      class="official-directory-shell"
    >
      <section class="admin-panel official-directory-upload">
        <header class="charter-panel-header">
          <div>
            <span class="panel-kicker">官方证据</span>
            <h2>导入学校官方招生目录快照</h2>
          </div>
          <span class="admin-status" data-tone="neutral">
            原始文件不可变保存
          </span>
        </header>
        <p class="major-class-note">
          仅接受教育部、省级考试机构或学校官网域名下的 HTTPS 来源。
          支持 HTML、PDF、TXT；系统不会自动访问外网。
        </p>
        <div
          v-if="selectedDiscoveryJob"
          class="admin-alert official-job-context"
        >
          正在为
          <strong>
            {{ selectedDiscoveryJob.university_name }} ·
            {{ selectedDiscoveryJob.application_year }}年
          </strong>
          的发现任务上传官方目录。上传快照将沿用同一解析与证据契约。
          <button
            type="button"
            class="admin-secondary-button"
            @click="clearSelectedDiscoveryJob"
          >
            取消关联
          </button>
        </div>

        <form
          class="official-directory-form"
          @submit.prevent="importOfficialDirectory"
        >
          <label>
            学校
            <div class="official-university-search">
              <input
                v-model="officialUniversityQuery"
                type="search"
                placeholder="输入学校名称，例如 北京工业大学"
                @keydown.enter.prevent="searchOfficialUniversities"
              />
              <button
                type="button"
                class="admin-secondary-button"
                :disabled="busy || !officialUniversityQuery.trim()"
                @click="searchOfficialUniversities"
              >
                查询学校
              </button>
            </div>
            <span
              v-if="selectedOfficialUniversity"
              class="official-selected-source"
            >
              已选择：{{ selectedOfficialUniversity.name }}（ID
              {{ selectedOfficialUniversity.university_id }}）
            </span>
            <div
              v-if="officialUniversities.length"
              class="official-university-results"
            >
              <button
                v-for="university in officialUniversities"
                :key="university.university_id"
                type="button"
                class="admin-secondary-button"
                @click="selectOfficialUniversity(university)"
              >
                {{ university.name }} ·
                {{ university.province || "省份未知" }}
              </button>
            </div>
          </label>
          <label>
            报考年份
            <input
              v-model="officialApplicationYear"
              type="number"
              min="2000"
              max="2100"
              required
            />
          </label>
          <label>
            官方来源 URL
            <input
              v-model="officialSourceUrl"
              type="url"
              placeholder="https://admissions.example.edu.cn/..."
              required
            />
          </label>
          <label>
            来源版本
            <input
              v-model="officialSourceVersion"
              type="text"
              placeholder="可选，例如 2025-v1"
            />
          </label>
          <label>
            抓取时间
            <input
              v-model="officialFetchedAt"
              type="datetime-local"
              required
            />
          </label>
          <label>
            官方目录文件
            <input
              ref="officialFileInput"
              type="file"
              accept=".html,.htm,.pdf,.txt,text/html,application/pdf,text/plain"
              @change="onOfficialFileChange"
            />
            <span v-if="officialFile" class="official-selected-source">
              {{ officialFile.name }} · {{ formatBytes(officialFile.size) }}
            </span>
          </label>
          <div class="official-upload-actions">
            <button
              type="submit"
              class="admin-primary-button"
              :disabled="
                busy ||
                officialImporting ||
                !canGovern ||
                !selectedOfficialUniversity ||
                !officialFile
              "
            >
              {{
                officialImporting
                  ? "正在保存并解析…"
                  : "保存快照并解析"
              }}
            </button>
            <small v-if="!canGovern">
              当前账号没有数据治理权限，只能查看。
            </small>
          </div>
        </form>
      </section>

      <section class="admin-panel">
        <header class="charter-panel-header">
          <div>
            <span class="panel-kicker">按需发现</span>
            <h2>{{ discoveryJobs.length }} 个官方目录发现任务</h2>
          </div>
          <span
            class="admin-status"
            :data-tone="
              discoveryJobs.some(
                (job) => job.status === 'NEEDS_MATERIAL',
              )
                ? 'danger'
                : 'neutral'
            "
          >
            仅由 UNRESOLVED 类别触发
          </span>
        </header>

        <div
          v-if="!discoveryJobs.length"
          class="major-class-empty"
        >
          当前筛选下没有待执行的官方目录发现任务。
        </div>

        <article
          v-for="job in discoveryJobs"
          :key="job.job_id"
          class="discovery-job-card"
          :data-status="job.status.toLowerCase()"
        >
          <header>
            <div>
              <small>
                {{ job.university_name }} · {{ job.application_year }}年 ·
                第 {{ job.attempt_count }}/{{ job.max_attempts }} 次
              </small>
              <h3>
                {{ discoveryJobStatusLabel(job.status) }}
                · {{ job.progress_stage }}
              </h3>
            </div>
            <span
              class="admin-status"
              :data-tone="discoveryJobStatusTone(job.status)"
            >
              {{ discoveryJobStatusLabel(job.status) }}
            </span>
          </header>

          <div class="major-class-impact">
            <span
              v-for="name in job.trigger_class_names"
              :key="name"
            >
              未解析类别 {{ name }}
            </span>
            <span>
              {{ job.source_candidates.length }} 个候选官方来源
            </span>
            <span v-if="job.requeued_rule_set_count">
              已重新排队 {{ job.requeued_rule_set_count }} 个规则集
            </span>
            <span v-if="job.next_attempt_at">
              下次自动重试
              {{ formatDateTime(job.next_attempt_at ?? "") }}
            </span>
          </div>

          <p
            v-if="job.progress_detail"
            class="major-class-evidence"
          >
            {{ job.progress_detail }}
          </p>
          <p
            v-if="job.error_message || job.last_error_code"
            class="admin-alert error"
          >
            {{ job.error_message || job.last_error_code }}
            <template v-if="job.last_error_code">
              · {{ job.last_error_code }}
            </template>
            <template v-if="job.last_error_kind">
              · {{ job.last_error_kind }}
            </template>
          </p>

          <details
            v-if="job.source_candidates.length"
            class="discovery-source-details"
          >
            <summary>查看候选官方来源</summary>
            <ul>
              <li
                v-for="candidate in job.source_candidates"
                :key="candidate.url"
              >
                {{ discoverySourceOriginLabel(candidate.origin) }} ·
                {{ candidate.url }}
              </li>
            </ul>
          </details>

          <details
            v-if="job.attempt_history.length"
            class="discovery-source-details"
          >
            <summary>
              查看最近失败与抓取记录（{{ job.attempt_history.length }}）
            </summary>
            <ul>
              <li
                v-for="(attempt, index) in job.attempt_history"
                :key="`${attempt.url}:${index}`"
              >
                第 {{ attempt.attempt }} 次 ·
                {{ attempt.url }}
                <template v-if="attempt.http_status">
                  · HTTP {{ attempt.http_status }}
                </template>
                <template v-if="attempt.error_code">
                  · {{ attempt.error_code }}
                  {{ attempt.error_message }}
                </template>
              </li>
            </ul>
          </details>

          <div
            v-if="discoveryJobResolvedClasses(job).length"
            class="major-name-chips"
          >
            <span
              v-for="name in discoveryJobResolvedClasses(job)"
              :key="name"
            >
              已核验 {{ name }}
            </span>
          </div>

          <footer class="major-class-actions">
            <button
              v-if="job.status !== 'RUNNING'"
              type="button"
              class="admin-secondary-button"
              :disabled="
                busy ||
                !canGovern ||
                discoveryActionJobID === job.job_id
              "
              @click="retryDiscoveryJob(job)"
            >
              {{
                discoveryActionJobID === job.job_id
                  ? "正在重排…"
                  : job.status === "SUCCEEDED"
                    ? "重新发现"
                    : "重试发现"
              }}
            </button>
            <button
              v-if="
                job.status !== 'RUNNING' &&
                job.status !== 'SUCCEEDED'
              "
              type="button"
              class="admin-primary-button"
              :disabled="busy || !canGovern"
              @click="selectDiscoveryJobForUpload(job)"
            >
              上传官方快照完成
            </button>
            <a
              v-if="job.snapshot_id"
              class="admin-secondary-button official-raw-link"
              :href="discoveryJobSnapshotHref(job)"
            >
              查看关联快照
            </a>
            <small v-if="!canGovern">
              当前账号没有数据治理权限，只能查看。
            </small>
          </footer>
        </article>
      </section>

      <section class="admin-panel">
        <header class="charter-panel-header">
          <div>
            <span class="panel-kicker">快照列表</span>
            <h2>{{ officialSnapshots.length }} 份官方招生目录</h2>
          </div>
          <span
            class="admin-status"
            :data-tone="pendingCount ? 'warning' : 'success'"
          >
            {{ pendingCount }} 份需要关注
          </span>
        </header>

        <div
          v-if="!officialSnapshots.length"
          class="major-class-empty"
        >
          尚未导入学校官方招生目录快照。
        </div>

        <article
          v-for="snapshot in officialSnapshots"
          :key="snapshot.snapshot_id"
          class="school-directory-card"
          :data-status="snapshot.latest_status.toLowerCase()"
        >
          <header>
            <div>
              <small>
                {{ snapshot.university_name }} ·
                {{ snapshot.application_year }}年 ·
                {{ snapshot.source_version }} ·
                {{ officialSnapshotSourceLabel(snapshot.source_kind) }}
              </small>
              <h3>{{ snapshot.file_name || "未命名官方目录" }}</h3>
            </div>
            <span
              class="admin-status"
              :data-tone="
                officialSnapshotStatusTone(snapshot.latest_status)
              "
            >
              {{ officialSnapshotStatusLabel(snapshot.latest_status) }}
            </span>
          </header>

          <dl class="school-directory-meta">
            <div>
              <dt>官方来源</dt>
              <dd>
                <a
                  :href="snapshot.source_url"
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  {{ snapshot.source_url }}
                </a>
              </dd>
            </div>
            <div>
              <dt>抓取时间</dt>
              <dd>{{ formatDateTime(snapshot.fetched_at) }}</dd>
            </div>
            <div>
              <dt>文件</dt>
              <dd>
                {{ snapshot.media_type }} ·
                {{ formatBytes(snapshot.content_size) }}
              </dd>
            </div>
            <div>
              <dt>内容哈希</dt>
              <dd class="official-hash">
                {{ snapshot.content_sha256 }}
              </dd>
            </div>
            <div>
              <dt>解析器</dt>
              <dd>{{ snapshot.parser_version }}</dd>
            </div>
            <div>
              <dt>解析结果</dt>
              <dd>
                {{
                  extractionMethodLabel(
                    snapshot.latest_extraction_method,
                  )
                }}
                · {{ snapshot.candidate_count }} 个候选 ·
                {{ snapshot.issue_count }} 个问题
              </dd>
            </div>
          </dl>

          <footer class="major-class-actions">
            <button
              type="button"
              class="admin-primary-button"
              :disabled="busy"
              @click="openOfficialSnapshot(snapshot.snapshot_id)"
            >
              查看成员证据与状态
            </button>
            <a
              class="admin-secondary-button official-raw-link"
              :href="officialRawURL(snapshot)"
              target="_blank"
              rel="noopener noreferrer"
            >
              打开原始快照
            </a>
          </footer>
        </article>
      </section>

      <section
        v-if="selectedOfficialSnapshot"
        class="admin-panel official-directory-detail"
      >
        <header class="charter-panel-header">
          <div>
            <span class="panel-kicker">快照详情</span>
            <h2>
              {{ selectedOfficialSnapshot.university_name }} ·
              {{ selectedOfficialSnapshot.application_year }}年
            </h2>
            <p class="major-class-note">
              {{ selectedOfficialSnapshot.source_url }}
            </p>
          </div>
          <button
            type="button"
            class="admin-secondary-button"
            @click="closeOfficialSnapshot"
          >
            收起详情
          </button>
        </header>

        <div class="official-detail-actions">
          <a
            class="admin-secondary-button official-raw-link"
            :href="officialRawURL(selectedOfficialSnapshot)"
            target="_blank"
            rel="noopener noreferrer"
          >
            打开不可变原始快照
          </a>
          <span class="official-selected-source">
            SHA-256 {{ selectedOfficialSnapshot.content_sha256 }}
          </span>
        </div>

        <div
          v-if="!selectedOfficialSnapshot.runs.length"
          class="major-class-empty"
        >
          该快照尚无解析运行记录。
        </div>

        <article
          v-for="run in selectedOfficialSnapshot.runs"
          :key="run.run_id"
          class="school-directory-run"
        >
          <header>
            <div>
              <small>
                运行 {{ run.run_id }} · {{ formatDateTime(run.created_at) }}
              </small>
              <h3>{{ extractionMethodLabel(run.extraction_method) }}</h3>
            </div>
            <span
              class="admin-status"
              :data-tone="officialSnapshotStatusTone(run.status)"
            >
              {{ officialSnapshotStatusLabel(run.status) }}
            </span>
          </header>

          <div class="major-class-impact">
            <span>解析器 {{ run.parser_version }}</span>
            <span>{{ run.candidates.length }} 个类别候选</span>
            <span>{{ run.issues.length }} 个问题</span>
            <span>输出哈希 {{ run.output_sha256.slice(0, 12) }}…</span>
          </div>

          <ul
            v-if="run.issues.length"
            class="official-issue-list"
          >
            <li
              v-for="(issue, index) in run.issues"
              :key="`${issue.code}:${issue.class_name ?? ''}:${index}`"
            >
              <strong>{{ issue.class_name || "整体解析" }}</strong>
              {{ issue.message }}
              <code>{{ issue.code }}</code>
            </li>
          </ul>

          <p
            v-if="!run.candidates.length"
            class="major-class-note"
          >
            该运行没有生成成员候选，请根据上方失败原因补充或修正官方材料。
          </p>

          <div
            v-for="candidate in run.candidates"
            :key="`${candidate.normalized_class_name}:${candidate.extraction_method}`"
            class="official-candidate-card"
          >
            <header>
              <h4>{{ candidate.normalized_class_name }}</h4>
              <span
                class="admin-status"
                :data-tone="candidate.complete ? 'success' : 'warning'"
              >
                {{
                  candidate.complete
                    ? "完整成员列表"
                    : "不完整候选，需核对"
                }}
              </span>
            </header>
            <div class="major-name-chips">
              <span
                v-for="member in candidate.members"
                :key="
                  `${member.national_major_code ?? ''}:${member.school_major_name}`
                "
              >
                {{
                  member.national_major_code
                    ? `${member.national_major_code} · ${member.school_major_name}`
                    : member.school_major_name
                }}
              </span>
            </div>
            <div
              v-for="(evidence, index) in candidate.evidence"
              :key="`${evidence.start_offset}:${evidence.quote_sha256}`"
              class="official-evidence"
            >
              <blockquote>{{ evidence.quote }}</blockquote>
              <small>
                证据 {{ index + 1 }} · UTF-8 字节偏移
                {{ evidence.start_offset }}–{{ evidence.end_offset }} ·
                SHA-256 {{ evidence.quote_sha256.slice(0, 12) }}…
              </small>
            </div>
          </div>
        </article>
      </section>
    </div>

    <div
      v-if="!authRequired && activeTab === 'major-class-history'"
      class="major-class-history-shell"
    >
      <section class="admin-panel">
        <header class="charter-panel-header">
          <div>
            <span class="panel-kicker">依赖变化</span>
            <h2>{{ history.changes.length }} 次触发记录</h2>
            <p class="major-class-note">
              国家目录、学校官方目录、招生计划、完整成员备注或类别处置变化后，
              系统保留旧版本并自动重新排队受影响规则集。
            </p>
          </div>
          <span
            class="admin-status"
            :data-tone="pendingCount ? 'warning' : 'success'"
          >
            {{ pendingCount }} 个重算任务待处理
          </span>
        </header>

        <div v-if="!history.changes.length" class="major-class-empty">
          当前筛选下没有类别依赖变化记录。
        </div>

        <article
          v-for="change in history.changes"
          :key="change.event_id"
          class="major-class-card major-class-change-card"
        >
          <header>
            <div>
              <small>
                {{ change.university_name }} ·
                {{ change.application_year }}年 ·
                {{ formatDateTime(change.detected_at) }}
              </small>
              <h3>{{ dependencyChangeKindLabel(change.change_kind) }}</h3>
            </div>
            <span
              class="admin-status"
              :data-tone="
                change.requeued_rule_set_count ? 'warning' : 'neutral'
              "
            >
              重新排队 {{ change.requeued_rule_set_count }} 个规则集
            </span>
          </header>
          <div class="major-class-impact">
            <span v-if="change.affected_class_names.length">
              受影响类别
              {{ change.affected_class_names.join("、") }}
            </span>
            <span v-if="change.affected_provinces.length">
              受影响省份
              {{ change.affected_provinces.join("、") }}
            </span>
            <span>来源 {{ change.source_id }}</span>
            <span v-if="change.source_sha256">
              来源哈希 {{ shortDigest(change.source_sha256) }}
            </span>
          </div>
        </article>
      </section>

      <section class="admin-panel">
        <header class="charter-panel-header">
          <div>
            <span class="panel-kicker">自动重算</span>
            <h2>{{ history.recompute_jobs.length }} 个重算任务</h2>
          </div>
        </header>

        <div
          v-if="!history.recompute_jobs.length"
          class="major-class-empty"
        >
          当前筛选下没有类别重算任务。
        </div>

        <article
          v-for="job in history.recompute_jobs"
          :key="job.job_id"
          class="major-class-card major-class-recompute-card"
        >
          <header>
            <div>
              <small>
                {{ job.university_name }} · {{ job.application_year }}年 ·
                第 {{ job.generation }} 代 · 已尝试
                {{ job.attempt_count }} 次
              </small>
              <h3>
                {{ job.affected_class_names.join("、") || "学校年度类别" }}
              </h3>
            </div>
            <span
              class="admin-status"
              :data-tone="recomputeJobStatusTone(job.status)"
            >
              {{ recomputeJobStatusLabel(job.status) }}
            </span>
          </header>
          <div class="major-class-impact">
            <span v-if="job.affected_provinces.length">
              受影响省份 {{ job.affected_provinces.join("、") }}
            </span>
            <span>新增版本 {{ job.new_version_count }} 个</span>
            <span>重新排队 {{ job.requeued_rule_set_count }} 个规则集</span>
            <span v-if="job.last_event_kind">
              最近触发
              {{ dependencyChangeKindLabel(job.last_event_kind) }}
            </span>
            <span v-if="job.completed_at">
              完成于 {{ formatDateTime(job.completed_at) }}
            </span>
          </div>
          <p v-if="job.error_message" class="admin-alert error">
            {{ job.error_message }}
          </p>
        </article>
      </section>

      <section class="admin-panel">
        <header class="charter-panel-header">
          <div>
            <span class="panel-kicker">不可变版本链</span>
            <h2>{{ history.version_chains.length }} 条定义版本链</h2>
          </div>
        </header>

        <div
          v-if="!history.version_chains.length"
          class="major-class-empty"
        >
          当前筛选下没有类别定义版本链。
        </div>

        <article
          v-for="chain in history.version_chains"
          :key="chain.definition_key"
          class="major-class-card major-class-version-card"
        >
          <header>
            <div>
              <small>
                {{ chain.university_name }} ·
                {{ chain.application_year }}年
              </small>
              <h3>{{ chain.normalized_class_name }}</h3>
            </div>
            <span class="admin-status" data-tone="neutral">
              当前第 {{ chain.current_version }} 版
            </span>
          </header>
          <div class="major-class-impact">
            <span>
              作用域
              {{
                definitionScopeLabel(
                  parseDefinitionScope(chain.definition_scope_json),
                )
              }}
            </span>
            <span>定义键 {{ chain.definition_key }}</span>
          </div>

          <div
            v-for="version in chain.versions"
            :key="version.resolution_id"
            class="major-class-version-entry"
          >
            <div class="major-class-impact">
              <span
                class="admin-status"
                :data-tone="version.current ? 'success' : 'neutral'"
              >
                {{ version.current ? "当前版本" : "历史版本" }}
              </span>
              <span>第 {{ version.version }} 版</span>
              <span>状态 {{ resolutionStatusLabel(version.status) }}</span>
              <span
                v-if="version.source_type"
              >
                来源
                {{
                  resolutionSourceLabel(version.source_type) ||
                  version.source_type
                }}
              </span>
              <span v-if="version.catalog_version">
                国家目录 {{ version.catalog_version }}
              </span>
              <span v-if="version.source_snapshot_id">
                官方快照 {{ version.source_snapshot_id }}
              </span>
              <span v-if="version.plan_revision_ids.length">
                计划修订 {{ version.plan_revision_ids.join("、") }}
              </span>
              <span>
                依赖哈希 {{ shortDigest(version.dependency_sha256) }}
              </span>
              <span v-if="version.decision_sha256">
                处置哈希 {{ shortDigest(version.decision_sha256) }}
              </span>
              <span>创建于 {{ formatDateTime(version.created_at) }}</span>
            </div>
            <div
              v-if="version.member_major_names.length"
              class="major-name-chips"
            >
              <span
                v-for="name in version.member_major_names"
                :key="name"
              >
                {{ name }}
              </span>
            </div>
          </div>
        </article>
      </section>
    </div>

    <div
      v-if="dialog"
      class="modal-backdrop"
      @click.self="closeDecision"
    >
      <section
        class="modal-card major-class-decision-dialog"
        role="dialog"
        aria-modal="true"
      >
        <header>
          <div>
            <span class="panel-kicker">{{ dialog.item.university_name }}</span>
            <h2>
              {{ actionTitle(dialog.action) }} · {{ dialog.item.normalized_class_name }}
            </h2>
            <p class="major-class-note">
              作用域：
              {{
                definitionScopeLabel(
                  parseDefinitionScope(
                    dialog.item.definition_scope_json,
                  ),
                )
              }}
            </p>
          </div>
          <button
            type="button"
            class="modal-close"
            aria-label="关闭处理弹窗"
            @click="closeDecision"
          >
            ×
          </button>
        </header>

        <label v-if="dialog.action === 'ADJUST'">
          专业成员
          <textarea
            v-model="dialog.members"
            rows="7"
            placeholder="每行一个专业名称"
          />
        </label>
        <label>
          处理说明
          <textarea
            v-model="dialog.note"
            rows="5"
            maxlength="500"
            placeholder="说明官方依据、未投放范围或暂缓原因"
          />
        </label>
        <p v-if="dialog.error" class="admin-alert error">
          {{ dialog.error }}
        </p>
        <footer>
          <button
            type="button"
            class="admin-secondary-button"
            :disabled="dialog.submitting"
            @click="closeDecision"
          >
            取消
          </button>
          <button
            type="button"
            class="admin-primary-button"
            :disabled="dialog.submitting"
            @click="submitDecision"
          >
            {{ dialog.submitting ? "正在保存…" : actionSubmitLabel(dialog.action) }}
          </button>
        </footer>
      </section>
    </div>
    <div
      v-if="academicUnitDialog"
      class="modal-backdrop"
      @click.self="closeAcademicUnitDecision"
    >
      <section
        class="modal-card major-class-decision-dialog academic-unit-decision-dialog"
        role="dialog"
        aria-modal="true"
      >
        <header>
          <div>
            <span class="panel-kicker">
              {{ academicUnitDialog.item.university_name }}
            </span>
            <h2>
              {{ academicUnitDecisionTitle(academicUnitDialog.action) }} ·
              {{ academicUnitDialog.item.normalized_unit_name }}
            </h2>
          </div>
          <button
            type="button"
            class="modal-close"
            aria-label="关闭处理弹窗"
            @click="closeAcademicUnitDecision"
          >
            ×
          </button>
        </header>

        <fieldset
          v-if="academicUnitDialog.action === 'ADJUST'"
          class="academic-unit-offering-picker"
        >
          <legend>选择当前招生计划专业身份</legend>
          <label
            v-for="offering in academicUnitDialog.item.available_offerings"
            :key="academicUnitOfferingKey(offering)"
          >
            <input
              v-model="academicUnitDialog.selectedOfferingKeys"
              type="checkbox"
              :value="academicUnitOfferingKey(offering)"
            />
            <span>
              {{ offering.major_name }} ·
              {{ planProgramTypeLabel(offering.plan_program_type) }}
              <small v-if="offering.tuition">
                · 学费 {{ offering.tuition }}
              </small>
              <small v-if="offering.major_groups?.length">
                · {{ offering.major_groups.join("、") }}组
              </small>
            </span>
          </label>
        </fieldset>

        <label v-if="academicUnitDialog.action === 'NOT_OFFERED'">
          当前招生数据修订版未投放省份
          <select v-model="academicUnitDialog.province">
            <option value="">请选择省份</option>
            <option
              v-for="province in availableProvincesForUnit(
                academicUnitDialog.item,
              )"
              :key="province"
              :value="province"
            >
              {{ province }}
            </option>
          </select>
        </label>

        <label>
          处理说明
          <textarea
            v-model="academicUnitDialog.note"
            rows="5"
            maxlength="500"
            placeholder="说明官方依据、学院专业范围或本省未投放原因"
          />
        </label>
        <p v-if="academicUnitDialog.error" class="admin-alert error">
          {{ academicUnitDialog.error }}
        </p>
        <footer>
          <button
            type="button"
            class="admin-secondary-button"
            :disabled="academicUnitDialog.submitting"
            @click="closeAcademicUnitDecision"
          >
            取消
          </button>
          <button
            type="button"
            class="admin-primary-button"
            :disabled="academicUnitDialog.submitting"
            @click="submitAcademicUnitDecision"
          >
            {{
              academicUnitDialog.submitting
                ? "正在保存…"
                : academicUnitDecisionSubmitLabel(
                    academicUnitDialog.action,
                  )
            }}
          </button>
        </footer>
      </section>
    </div>
    <OperationErrorDialog
      :error="operationError"
      @close="clearOperationError"
    />
  </main>
</template>
