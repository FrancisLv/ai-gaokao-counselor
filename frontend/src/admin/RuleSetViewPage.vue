<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from "vue";

import {
  confirmAdminCharterSpecialPlanNotOffered,
  confirmAdminCharterRuleSetView,
  GatewayError,
  getAdminCharterRuleSetProvinceView,
  getAdminSession,
  listAdminCharterRuleSetViews,
  reviewAdminCharterRuleSetHighRisk,
} from "../api/gateway";
import type {
  AdminCharterRuleSetProvinceDetail,
  AdminCharterRuleSetProvinceView,
  AdminCharterRuleSetRuleView,
  AdminCharterRuleSetNonExecutableView,
  AdminCharterRuleSetViewOptions,
  AdminSession,
  MajorClassDiagnostic,
  MajorClassMatchedPlanRow,
} from "../api/types";
import AdminHeader from "./AdminHeader.vue";
import OperationErrorDialog from "../components/OperationErrorDialog.vue";
import {
  loginHrefFor,
  useOperationErrorDialog,
} from "../components/operationError";
import {
  bindingQualityLabel,
  humanizeReviewMessage,
  ruleSetStatusLabel,
  sampleStatusLabel,
  v1ScopeExcludedMajorNames,
  v1ScopeExclusionReasonLabel,
} from "./charterRuleReviewModel";
import { explainRule } from "./ruleExplanation";
import { highlightRuleEvidence } from "./ruleEvidence";
import {
  enrollmentPlanCheckPath,
  groupRuleSetRules,
  type RuleSetRuleDisplayGroup,
} from "./ruleSetViewModel";

const session = ref<AdminSession>({ roles: [] });
const items = ref<AdminCharterRuleSetProvinceView[]>([]);
const options = ref<AdminCharterRuleSetViewOptions>({
  application_years: [],
  provinces: [],
  universities: [],
});
const selected = ref<AdminCharterRuleSetProvinceView | null>(null);
const detail = ref<AdminCharterRuleSetProvinceDetail | null>(null);
const yearFilter = ref("");
const provinceFilter = ref("");
const universityQuery = ref("");
const selectedUniversityID = ref<number | null>(null);
const universitySuggestionsOpen = ref(false);
const includeHistory = ref(false);
const busy = ref(false);
const notice = ref("");
const highRiskRationale = ref("");
const authRequired = ref(false);
let universitySearchTimer: ReturnType<typeof setTimeout> | null = null;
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
const selectedKey = computed(() =>
  selected.value
    ? `${selected.value.rule_set_id}:${selected.value.province}`
    : "",
);
const groupedRules = computed(() => {
  const groups = new Map<
    string,
    {
      label: string;
      rules: RuleSetRuleDisplayGroup[];
      bindingCount: number;
    }
  >();
  for (const ruleGroup of groupRuleSetRules(detail.value?.rules ?? [])) {
    const key = `${ruleGroup.category} · ${ruleGroup.batch}`;
    const existing = groups.get(key);
    if (existing) {
      existing.rules.push(ruleGroup);
      existing.bindingCount += ruleGroup.bindings.length;
      continue;
    }
    groups.set(key, {
      label: key,
      rules: [ruleGroup],
      bindingCount: ruleGroup.bindings.length,
    });
  }
  return Array.from(groups.values());
});
type ExtractedRuleState =
  | "executable"
  | "blocked"
  | "special"
  | "not-applicable";

interface ExtractedRuleStatusRow {
  templateID: string;
  ruleKey: string;
  ruleType: string;
  state: ExtractedRuleState;
  primaryStatusLabel: string;
  primaryStatusTone: string;
  ruleSummary: string;
  scopeSummary: string;
  sourceSection: string;
  sourceText: string;
  detail: string;
  actionItem?: AdminCharterRuleSetNonExecutableView;
}

const extractedRuleStatusRows = computed<ExtractedRuleStatusRow[]>(() => {
  const current = detail.value;
  if (!current) return [];
  type Accumulator = {
    templateID: string;
    ruleKey: string;
    ruleType: string;
    state: ExtractedRuleState;
    primaryStatusLabel: string;
    ruleSummary: string;
    scopeSummary: string;
    sourceSection: string;
    sourceText: string;
    matchedOfferCount: number;
    matchedGroups: Set<string>;
    v1ExcludedNames: Set<string>;
    reasons: Set<string>;
    actionItem?: AdminCharterRuleSetNonExecutableView;
  };
  const stateRank: Record<ExtractedRuleState, number> = {
    blocked: 4,
    special: 3,
    executable: 2,
    "not-applicable": 1,
  };
  const rows = new Map<string, Accumulator>();
  const add = (input: {
    templateID: string;
    ruleKey: string;
    ruleType: string;
    state: ExtractedRuleState;
    statusLabel: string;
    ruleSummary: string;
    scopeSummary: string;
    sourceSection?: string;
    sourceText?: string;
    matchedOffers?: number;
    matchedGroups?: string[];
    v1ExcludedNames?: string[];
    reason?: string;
    actionItem?: AdminCharterRuleSetNonExecutableView;
  }): void => {
    const existing = rows.get(input.templateID);
    if (!existing) {
      rows.set(input.templateID, {
        templateID: input.templateID,
        ruleKey: input.ruleKey,
        ruleType: input.ruleType,
        state: input.state,
        primaryStatusLabel: input.statusLabel,
        ruleSummary: input.ruleSummary,
        scopeSummary: input.scopeSummary,
        sourceSection: input.sourceSection ?? "",
        sourceText: input.sourceText ?? "",
        matchedOfferCount: input.matchedOffers ?? 0,
        matchedGroups: new Set(
          (input.matchedGroups ?? []).filter(Boolean),
        ),
        v1ExcludedNames: new Set(input.v1ExcludedNames ?? []),
        reasons: new Set(
          input.reason ? [input.reason] : [],
        ),
        actionItem: input.actionItem,
      });
      return;
    }
    if (!existing.ruleSummary && input.ruleSummary) {
      existing.ruleSummary = input.ruleSummary;
    }
    if (!existing.sourceSection && input.sourceSection) {
      existing.sourceSection = input.sourceSection;
    }
    if (!existing.sourceText && input.sourceText) {
      existing.sourceText = input.sourceText;
    }
    const inputRank = stateRank[input.state];
    const existingRank = stateRank[existing.state];
    if (inputRank > existingRank) {
      existing.state = input.state;
      existing.primaryStatusLabel = input.statusLabel;
      existing.matchedOfferCount = input.matchedOffers ?? 0;
      existing.matchedGroups = new Set(
        (input.matchedGroups ?? []).filter(Boolean),
      );
      existing.reasons = new Set(
        input.reason ? [input.reason] : [],
      );
      existing.actionItem = input.actionItem;
    } else if (inputRank === existingRank) {
      if (
        input.statusLabel.includes("需人工复核") &&
        !existing.primaryStatusLabel.includes("需人工复核")
      ) {
        existing.primaryStatusLabel = input.statusLabel;
      }
      existing.matchedOfferCount += input.matchedOffers ?? 0;
      for (const group of input.matchedGroups ?? []) {
        if (group) existing.matchedGroups.add(group);
      }
      if (input.reason) existing.reasons.add(input.reason);
      if (input.actionItem && !existing.actionItem) {
        existing.actionItem = input.actionItem;
      }
    }
    for (const name of input.v1ExcludedNames ?? []) {
      if (name) existing.v1ExcludedNames.add(name);
    }
    if (
      existing.scopeSummary === "未限定具体专业" &&
      input.scopeSummary !== "未限定具体专业"
    ) {
      existing.scopeSummary = input.scopeSummary;
    }
  };

  for (const rule of current.rules) {
    add({
      templateID: rule.template_id || rule.rule_key,
      ruleKey: rule.rule_key,
      ruleType: rule.rule_type,
      state: "executable",
      statusLabel:
        rule.quality_status === "HIGH_RISK"
          ? "可执行 · 需人工复核"
          : "本省可执行",
      ruleSummary: ruleExplanation(rule),
      scopeSummary: extractedRuleScopeSummary({
        majorSelectors: rule.major_selectors,
        academicUnitNames: rule.academic_unit_names,
        specialPlanNames: rule.special_plan_names,
        applicableProvinces: rule.applicable_provinces,
      }),
      sourceSection: rule.source_section ?? "",
      sourceText: rule.source_text ?? "",
      matchedOffers: rule.matched_offers.length,
      matchedGroups: rule.matched_offers.map(
        (offer) => offer.major_group,
      ),
      v1ExcludedNames: v1ScopeExcludedMajorNames(
        rule.v1_scope_exclusions,
      ),
    });
  }
  for (const item of current.blocked) {
    add({
      templateID: item.template_id,
      ruleKey: item.rule_key,
      ruleType: item.rule_type,
      state: "blocked",
      statusLabel: "暂不可执行",
      ruleSummary: nonExecutableRuleSummary(item),
      scopeSummary: extractedRuleScopeSummary({
        majorSelectors: item.major_selectors,
        academicUnitNames: item.academic_unit_names,
        specialPlanNames: item.special_plan_names,
        applicableProvinces: item.applicable_provinces,
      }),
      sourceSection: item.source_section ?? "",
      sourceText: item.source_text ?? "",
      v1ExcludedNames: v1ScopeExcludedMajorNames(
        item.v1_scope_exclusions,
      ),
      reason: item.reason,
    });
  }
  for (const item of current.unsupported_special_plans) {
    if (item.can_confirm_special_plan_not_offered) {
      add({
        templateID: item.template_id,
        ruleKey: item.rule_key,
        ruleType: item.rule_type,
        state: "special",
        statusLabel: "需确认特殊计划未投放",
        ruleSummary: nonExecutableRuleSummary(item),
        scopeSummary: extractedRuleScopeSummary({
          majorSelectors: item.major_selectors,
          academicUnitNames: item.academic_unit_names,
          specialPlanNames: item.special_plan_names,
          applicableProvinces: item.applicable_provinces,
        }),
        sourceSection: item.source_section ?? "",
        sourceText: item.source_text ?? "",
        v1ExcludedNames: v1ScopeExcludedMajorNames(
          item.v1_scope_exclusions,
        ),
        reason: item.reason,
        actionItem: item,
      });
      continue;
    }
    if (item.special_plan_not_offered_confirmed) {
      add({
        templateID: item.template_id,
        ruleKey: item.rule_key,
        ruleType: item.rule_type,
        state: "not-applicable",
        statusLabel: "本省无对应招生计划",
        ruleSummary: nonExecutableRuleSummary(item),
        scopeSummary: extractedRuleScopeSummary({
          majorSelectors: item.major_selectors,
          academicUnitNames: item.academic_unit_names,
          specialPlanNames: item.special_plan_names,
          applicableProvinces: item.applicable_provinces,
        }),
        sourceSection: item.source_section ?? "",
        sourceText: item.source_text ?? "",
        v1ExcludedNames: v1ScopeExcludedMajorNames(
          item.v1_scope_exclusions,
        ),
        reason: item.reason,
      });
    }
  }
  for (const item of current.not_applicable) {
    add({
      templateID: item.template_id,
      ruleKey: item.rule_key,
      ruleType: item.rule_type,
      state: "not-applicable",
      statusLabel: "本省无对应招生计划",
      ruleSummary: nonExecutableRuleSummary(item),
      scopeSummary: extractedRuleScopeSummary({
        majorSelectors: item.major_selectors,
        academicUnitNames: item.academic_unit_names,
        specialPlanNames: item.special_plan_names,
        applicableProvinces: item.applicable_provinces,
      }),
      sourceSection: item.source_section ?? "",
      sourceText: item.source_text ?? "",
      v1ExcludedNames: v1ScopeExcludedMajorNames(
        item.v1_scope_exclusions,
      ),
      reason: item.reason,
    });
  }
  return Array.from(rows.values()).map((row) => {
    const parts: string[] = [];
    if (row.matchedOfferCount > 0) {
      parts.push(`命中 ${row.matchedOfferCount} 条计划行`);
    }
    if (row.matchedGroups.size > 0) {
      parts.push(`${row.matchedGroups.size} 个专业组`);
    }
    if (row.v1ExcludedNames.size > 0) {
      parts.push(
        `V1 暂不支持：${Array.from(row.v1ExcludedNames).join("、")}`,
      );
    }
    if (row.reasons.size > 0) {
      parts.push(Array.from(row.reasons).join("；"));
    }
    return {
      templateID: row.templateID,
      ruleKey: row.ruleKey,
      ruleType: row.ruleType,
      state: row.state,
      primaryStatusLabel: row.primaryStatusLabel,
      primaryStatusTone: extractedRuleStateTone(
        row.state,
        row.primaryStatusLabel,
      ),
      ruleSummary: row.ruleSummary,
      scopeSummary: row.scopeSummary,
      sourceSection: row.sourceSection,
      sourceText: row.sourceText,
      detail: parts.join(" · "),
      actionItem: row.actionItem,
    };
  });
});
const executableExtractedRuleCount = computed(
  () =>
    extractedRuleStatusRows.value.filter(
      (row) => row.state === "executable",
    ).length,
);
const canConfirmSelected = computed(
  () =>
    Boolean(selected.value) &&
    canReview.value &&
    selected.value?.status === "REVIEW_READY" &&
    Boolean(selected.value.execution_snapshot_sha256) &&
    !selected.value.view_confirmed &&
    !busy.value,
);
const canReviewHighRisk = computed(
  () =>
    Boolean(selected.value) &&
    canReview.value &&
    ["REVIEW_READY", "PUBLISHED"].includes(selected.value?.status ?? "") &&
    Boolean(selected.value?.execution_snapshot_sha256) &&
    (selected.value?.readiness.high_risk_passed_count ?? 0) <
      (selected.value?.readiness.high_risk_count ?? 0) &&
    Boolean(highRiskRationale.value.trim()) &&
    !busy.value,
);
const highRiskReviewComplete = computed(
  () =>
    (selected.value?.readiness.high_risk_count ?? 0) > 0 &&
    (selected.value?.readiness.high_risk_passed_count ?? 0) >=
      (selected.value?.readiness.high_risk_count ?? 0),
);
type RuleSetNextStep = {
  kind: "review" | "confirm" | "publish" | "activate" | "done";
  title: string;
  description: string;
  actionLabel: string;
  href: string;
};
const ruleSetNextStep = computed<RuleSetNextStep | null>(() => {
  const current = detail.value;
  if (!current) return null;
  const view = current.view;
  const readiness = view.readiness;
  const remainingHighRisk = Math.max(
    0,
    readiness.high_risk_count - readiness.high_risk_passed_count,
  );
  const query = new URLSearchParams({
    batch_id: view.batch_id,
    doc_id: view.doc_id,
  });
  const publishGuideURL =
    `/admin/charter-rule-review.html?${query}#charter-approval`;

  if (view.status === "PUBLISHED") {
    if (remainingHighRisk > 0) {
      return {
        kind: "review",
        title: "规则集已发布，仍需完成人工复核",
        description: canReview.value
          ? `还有 ${remainingHighRisk} 条规则需要人工复核，完成后才能启用省份。`
          : `还有 ${remainingHighRisk} 条规则需要人工复核，当前账号没有规则审核员权限。`,
        actionLabel: "完成规则人工复核",
        href: "#rule-set-high-risk-review",
      };
    }
    if (readiness.activation_status === "ACTIVE") {
      return {
        kind: "done",
        title: "当前省份已启用",
        description: "当前规则集已发布，且当前省份已经启用。",
        actionLabel: "当前省份已启用",
        href: "",
      };
    }
    return {
      kind: "activate",
      title: "规则集已发布",
      description: `下一步前往规则审核页启用${view.province}。`,
      actionLabel: "前往启用省份",
      href: publishGuideURL,
    };
  }

  if (view.status !== "REVIEW_READY") return null;
  if (remainingHighRisk > 0) {
    return {
      kind: "review",
      title: "完成规则人工复核",
      description: canReview.value
        ? `还有 ${remainingHighRisk} 条规则需要人工复核，完成后才能继续发布流程。`
        : `还有 ${remainingHighRisk} 条规则需要人工复核，当前账号没有规则审核员权限。`,
      actionLabel: "完成规则人工复核",
      href: "#rule-set-high-risk-review",
    };
  }
  if (!view.view_confirmed) {
    return {
      kind: "confirm",
      title: "完成发布前查看确认",
      description: canReview.value
        ? "请核对当前规则集内容和执行快照，并完成发布前查看确认。"
        : "需要规则审核员完成发布前查看确认。",
      actionLabel: "完成发布前查看确认",
      href: "#rule-set-view-confirmation",
    };
  }
  return {
    kind: "publish",
    title: "可以发布规则集",
    description:
      `下一步发布整个规则集，覆盖 ${view.selected_provinces.length} 个省份。`,
    actionLabel:
      `前往发布整个规则集（覆盖 ${view.selected_provinces.length} 个省份）`,
    href: publishGuideURL,
  };
});
const filteredUniversities = computed(() => {
  const keyword = universityQuery.value.trim().toLocaleLowerCase("zh-CN");
  if (!keyword) return options.value.universities;
  return options.value.universities.filter((university) =>
    university.university_name.toLocaleLowerCase("zh-CN").includes(keyword),
  );
});

onMounted(loadPage);
onUnmounted(() => {
  if (universitySearchTimer) clearTimeout(universitySearchTimer);
});

function newKey(prefix: string): string {
  return `${prefix}:${crypto.randomUUID()}`;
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

async function loadPage(): Promise<void> {
  await run(async () => {
    session.value = await getAdminSession();
    await loadViews();
    const query = new URLSearchParams(location.search);
    const ruleSetID = query.get("rule_set_id");
    if (ruleSetID) {
      const requestedProvince = query.get("province") ?? "";
      const matched =
        items.value.find(
          (item) =>
            item.rule_set_id === ruleSetID &&
            (!requestedProvince || item.province === requestedProvince),
        ) ?? items.value.find((item) => item.rule_set_id === ruleSetID);
      if (matched) await selectView(matched);
    }
  });
}

async function loadViews(): Promise<void> {
  const result = await listAdminCharterRuleSetViews({
    applicationYear: yearFilter.value ? Number(yearFilter.value) : 0,
    province: provinceFilter.value,
    universityId: selectedUniversityID.value ?? 0,
    universityQuery:
      selectedUniversityID.value === null
        ? universityQuery.value.trim()
        : "",
    includeHistory: includeHistory.value,
  });
  items.value = result.items;
  options.value = result.options;
  if (
    selected.value &&
    !items.value.some(
      (item) =>
        item.rule_set_id === selected.value?.rule_set_id &&
        item.province === selected.value?.province,
    )
  ) {
    selected.value = null;
    detail.value = null;
  }
}

async function applyFilters(): Promise<void> {
  await run(loadViews);
}

function handleUniversityInput(event: Event): void {
  universityQuery.value = (event.target as HTMLInputElement).value;
  selectedUniversityID.value = null;
  universitySuggestionsOpen.value = true;
  if (universitySearchTimer) clearTimeout(universitySearchTimer);
  universitySearchTimer = setTimeout(() => {
    universitySearchTimer = null;
    void run(loadViews);
  }, 250);
}

async function selectUniversity(
  university: AdminCharterRuleSetViewOptions["universities"][number] | null,
): Promise<void> {
  selectedUniversityID.value = university?.university_id ?? null;
  universityQuery.value = university?.university_name ?? "";
  universitySuggestionsOpen.value = false;
  if (universitySearchTimer) {
    clearTimeout(universitySearchTimer);
    universitySearchTimer = null;
  }
  await run(loadViews);
}

function hideUniversitySuggestions(): void {
  setTimeout(() => {
    universitySuggestionsOpen.value = false;
  }, 120);
}

function handleUniversityKeydown(event: KeyboardEvent): void {
  if (event.key === "Escape") {
    universitySuggestionsOpen.value = false;
    return;
  }
  if (
    event.key === "Enter" &&
    universitySuggestionsOpen.value &&
    filteredUniversities.value[0]
  ) {
    event.preventDefault();
    void selectUniversity(filteredUniversities.value[0]);
  }
}

async function selectView(item: AdminCharterRuleSetProvinceView): Promise<void> {
  selected.value = item;
  await run(
    async () => {
      detail.value = await getAdminCharterRuleSetProvinceView(
        item.rule_set_id,
        item.province,
      );
    },
    "读取规则集详情失败",
  );
}

async function confirmView(): Promise<void> {
  const current = selected.value;
  const snapshot = detail.value?.view.execution_snapshot_sha256;
  if (!current || !snapshot) return;
  await run(
    async () => {
      const confirmation = await confirmAdminCharterRuleSetView({
        ruleSetId: current.rule_set_id,
        revision: current.revision,
        rulesSha256: current.rules_sha256,
        executionSnapshotSha256: snapshot,
        selectedProvinces: current.selected_provinces,
        idempotencyKey: newKey("confirm-rule-set-view"),
      });
      notice.value =
        `已由 ${confirmation.reviewed_by} 完成发布前查看确认，` +
        `确认 ${confirmation.selected_provinces.length} 个省份。`;
      await loadViews();
      const refreshed = items.value.find(
        (item) =>
          item.rule_set_id === current.rule_set_id &&
          item.province === current.province,
      );
      if (refreshed) await selectView(refreshed);
    },
    "确认规则集视图失败",
  );
}

async function confirmSpecialPlanNotOffered(
  item: AdminCharterRuleSetNonExecutableView,
): Promise<void> {
  const current = selected.value;
  if (!current || !canReview.value) return;
  const rationale = window
    .prompt(
      `请填写确认“${item.special_plan_names?.join("、") ?? "该特殊计划"}”本省当前计划不投放的审核依据：`,
    )
    ?.trim();
  if (!rationale) return;
  await run(
    async () => {
      const result = await confirmAdminCharterSpecialPlanNotOffered({
        ruleSetId: current.rule_set_id,
        templateId: item.template_id,
        province: current.province,
        applicationYear: current.application_year,
        rationale,
        idempotencyKey: newKey("confirm-special-plan-not-offered"),
      });
      notice.value =
        `已确认本省当前招生计划未投放该特殊计划，` +
        `已记录 ${result.confirmations.length} 条修订快照确认。`;
      await loadViews();
      const refreshed = items.value.find(
        (entry) =>
          entry.rule_set_id === current.rule_set_id &&
          entry.province === current.province,
      );
      if (refreshed) await selectView(refreshed);
    },
    "确认特殊计划不投放失败",
  );
}

async function confirmRowSpecialPlanNotOffered(
  row: ExtractedRuleStatusRow,
): Promise<void> {
  if (!row.actionItem?.can_confirm_special_plan_not_offered) return;
  await confirmSpecialPlanNotOffered(row.actionItem);
}

async function reviewHighRisk(): Promise<void> {
  const current = selected.value;
  const snapshot = detail.value?.view.execution_snapshot_sha256;
  const rationale = highRiskRationale.value.trim();
  if (!current || !snapshot || !rationale) return;
  await run(
    async () => {
      const review = await reviewAdminCharterRuleSetHighRisk({
        ruleSetId: current.rule_set_id,
        executionSnapshotSha256: snapshot,
        rationale,
        idempotencyKey: newKey("review-rule-set-high-risk"),
      });
      notice.value =
        `已完成 ${review.template_ids.length} 条需人工复核规则的具名复核。`;
      highRiskRationale.value = "";
      await loadViews();
      const refreshed = items.value.find(
        (item) =>
          item.rule_set_id === current.rule_set_id &&
          item.province === current.province,
      );
      if (refreshed) await selectView(refreshed);
    },
    "提交规则人工复核失败",
  );
}

function ruleTypeLabel(ruleType: string): string {
  return (
    {
      SUBJECT_REQUIREMENT: "选科/语种要求",
      SINGLE_SUBJECT_MIN: "单科成绩要求",
      PHYSICAL_RESTRICTION: "体检限制",
      GENDER_RESTRICTION: "性别限制",
      BATCH_RESTRICTION: "批次限制",
      TUITION_LIMIT: "学费限制",
      OTHER_HARD: "其他硬性要求",
    }[ruleType] ?? "资格要求"
  );
}

function extractedRuleScopeSummary(input: {
  majorSelectors?: string[];
  academicUnitNames?: string[];
  specialPlanNames?: string[];
  applicableProvinces?: string[];
}): string {
  const parts: string[] = [];
  const specialPlans = (input.specialPlanNames ?? []).filter(
    (value) => value.trim(),
  );
  if (specialPlans.length) {
    parts.push(`特殊计划：${specialPlans.join("、")}`);
  }
  const academicUnits = (input.academicUnitNames ?? []).filter(
    (value) => value.trim(),
  );
  if (academicUnits.length) {
    parts.push(`校内教学单位：${academicUnits.join("、")}`);
  }
  const majors = (input.majorSelectors ?? []).filter(
    (value) => value.trim(),
  );
  if (majors.length) {
    const preview = majors.slice(0, 3).join("、");
    const suffix =
      majors.length > 3 ? ` 等 ${majors.length} 个` : "";
    parts.push(`原文专业：${preview}${suffix}`);
  }
  const provinces = (input.applicableProvinces ?? []).filter(
    (value) => value.trim(),
  );
  if (provinces.length) {
    parts.push(`适用省份：${provinces.join("、")}`);
  }
  return parts.join("；") || "未限定具体专业";
}

const ruleSourceExcerptLimit = 80;

function normalizedRuleSource(value?: string): string {
  return (value ?? "").replace(/\s+/g, " ").trim();
}

function ruleSourceExcerpt(value?: string): string {
  const source = normalizedRuleSource(value);
  if (source.length <= ruleSourceExcerptLimit) return source;
  return `${source.slice(0, ruleSourceExcerptLimit)}…`;
}

function ruleSourceHasMore(value?: string): boolean {
  return normalizedRuleSource(value).length > ruleSourceExcerptLimit;
}

function extractedRuleStateTone(
  state: ExtractedRuleState,
  statusLabel = "",
): string {
  if (
    state === "executable" &&
    statusLabel.includes("需人工复核")
  ) {
    return "warning";
  }
  return {
    executable: "success",
    blocked: "danger",
    special: "warning",
    "not-applicable": "neutral",
  }[state];
}

function explainRuleParts(input: {
  ruleKey?: string;
  ruleType: string;
  reasonCode?: string;
  expressionJSON?: string;
  scopeJSON?: string;
}) {
  try {
    return (
      explainRule(
        JSON.stringify({
          rule_key: input.ruleKey ?? "",
          rule_type: input.ruleType,
          reason_code: input.reasonCode ?? "",
          expression: JSON.parse(input.expressionJSON || "{}"),
          scope: JSON.parse(input.scopeJSON || "{}"),
        }),
      ) ?? null
    );
  } catch {
    return null;
  }
}

function ruleExplanation(rule: AdminCharterRuleSetRuleView): string {
  return (
    explainRuleParts({
      ruleKey: rule.rule_key,
      ruleType: rule.rule_type,
      reasonCode: rule.reason_code,
      expressionJSON: rule.expression_json,
      scopeJSON: rule.scope_json,
    })?.summary ?? "该规则无法生成中文解释。"
  );
}

function ruleCondition(rule: AdminCharterRuleSetRuleView): string {
  return (
    explainRuleParts({
      ruleKey: rule.rule_key,
      ruleType: rule.rule_type,
      reasonCode: rule.reason_code,
      expressionJSON: rule.expression_json,
      scopeJSON: rule.scope_json,
    })?.condition ?? ""
  );
}

function nonExecutableRuleSummary(
  item: AdminCharterRuleSetNonExecutableView,
): string {
  return (
    explainRuleParts({
      ruleKey: item.rule_key,
      ruleType: item.rule_type,
      reasonCode: item.reason_code,
      expressionJSON: item.expression_json,
    })?.summary ?? ruleTypeLabel(item.rule_type)
  );
}

function normalizedRuleJSON(rule: AdminCharterRuleSetRuleView): string {
  try {
    return JSON.stringify({
      rule_key: rule.rule_key,
      rule_type: rule.rule_type,
      reason_code: rule.reason_code,
      expression: JSON.parse(rule.expression_json),
      scope: JSON.parse(rule.scope_json),
    });
  } catch {
    return "";
  }
}

function evidenceSegments(ruleGroup: RuleSetRuleDisplayGroup) {
  return highlightRuleEvidence(
    ruleGroup.representative.source_text ?? "",
    normalizedRuleJSON(ruleGroup.representative),
    {
      majors: ruleGroup.bindings.flatMap((binding) =>
        binding.matched_offers.map((offer) => ({
          majorCode: offer.major_code,
          majorName: offer.major_name,
        })),
      ),
    },
  );
}

function executionMajorGroup(rule: AdminCharterRuleSetRuleView): string {
  return (
    rule.matched_offers[0]?.major_group ??
    rule.major_groups[0]?.major_group ??
    "未标注"
  );
}

function classResolutionStatusLabel(status?: string): string {
  return (
    {
      AUTO_VERIFIED: "已核验",
      PROPOSED: "待确认",
      UNRESOLVED: "未解析",
      CONFIRMED_NOT_OFFERED: "本范围未投放",
      DEFERRED: "已暂缓",
      STALE: "已失效",
      CONFLICT: "冲突",
    }[status ?? ""] ??
    status ??
    ""
  );
}

function definitionScopeLabel(
  scope?: Record<string, unknown>,
): string {
  if (!scope || !Object.keys(scope).length) {
    return "学校年度通用定义";
  }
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
      parts.push(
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
        }[value] ?? value,
      );
    } else if (key === "member_note_sha256") {
      parts.push(`备注哈希 ${value.slice(0, 8)}`);
    } else {
      parts.push(value);
    }
  }
  return parts.join(" · ");
}

type MajorClassScopeLine = {
  text: string;
  kind: "applicable" | "not-applicable" | "conflict";
  sourceClassName?: string;
};

type ScopeDefinition = {
  definition_scope?: Record<string, unknown>;
  status?: string;
  definition_key?: string;
  matched_plan_rows?: MajorClassMatchedPlanRow[];
};

function majorGroupDisplay(value: string): string {
  const trimmed = value.trim();
  if (!trimmed) return "未匹配专业组";
  return trimmed.endsWith("组") ? trimmed : `${trimmed}组`;
}

function matchedGroupLabels(
  rows: MajorClassMatchedPlanRow[],
): string {
  return Array.from(
    new Set(
      rows
        .map((row) => majorGroupDisplay(row.major_group))
        .filter(Boolean),
    ),
  ).join("、");
}

function matchedRowsForDefinition(
  diagnostic: MajorClassDiagnostic,
  definition: ScopeDefinition,
): MajorClassMatchedPlanRow[] {
  const direct = definition.matched_plan_rows ?? [];
  if (direct.length) return direct;
  const rows = diagnostic.matched_plan_rows ?? [];
  if (!definition.definition_key) return rows;
  const exact = rows.filter(
    (row) =>
      row.selected_definition_key === definition.definition_key,
  );
  return exact.length ? exact : [];
}

function majorClassSelectionLines(
  rule: AdminCharterRuleSetRuleView,
): MajorClassScopeLine[] {
  const result = new Map<string, MajorClassScopeLine>();
  for (const diagnostic of rule.major_class_diagnostics ?? []) {
    const isConflict =
      Boolean(diagnostic.conflict) ||
      diagnostic.plan_applicability_status === "CONFLICT";
    if (isConflict) {
      const text =
        `专业类别作用域冲突：${diagnostic.source_class_name}` +
        " → 阻断启用";
      result.set(text, {
        text,
        kind: "conflict",
        sourceClassName: diagnostic.source_class_name,
      });
      continue;
    }

    const definitions: ScopeDefinition[] =
      diagnostic.selected_definitions?.length
        ? diagnostic.selected_definitions
        : diagnostic.definition_key
          ? [
              {
                definition_scope:
                  diagnostic.definition_scope ?? {},
                status: diagnostic.status,
                definition_key: diagnostic.definition_key,
                matched_plan_rows:
                  diagnostic.matched_plan_rows ?? [],
              },
            ]
          : [];
    const notApplicable =
      diagnostic.plan_applicability_status === "NOT_APPLICABLE";

    if (!definitions.length) {
      if (notApplicable) {
        const text =
          `本省当前科类、批次未投放：${diagnostic.source_class_name}` +
          "（不生成执行规则）";
        result.set(text, {
          text,
          kind: "not-applicable",
          sourceClassName: diagnostic.source_class_name,
        });
      }
      continue;
    }

    for (const definition of definitions) {
      const scope = definitionScopeLabel(
        definition.definition_scope,
      );
      const status = classResolutionStatusLabel(definition.status);
      if (notApplicable) {
        const text =
          `本省当前科类、批次未投放：${diagnostic.source_class_name}` +
          ` → ${scope}（${status}，不生成执行规则）`;
        result.set(text, {
          text,
          kind: "not-applicable",
          sourceClassName: diagnostic.source_class_name,
        });
        continue;
      }

      const matchedRows = matchedRowsForDefinition(
        diagnostic,
        definition,
      );
      const groups =
        matchedGroupLabels(matchedRows) ||
        majorGroupDisplay(executionMajorGroup(rule));
      const hitSummary = matchedRows.length
        ? `，命中 ${matchedRows.length} 条计划行`
        : "";
      const text =
        `专业类别作用域：${groups}：` +
        `${diagnostic.source_class_name} → ${scope}` +
        `（${status}${hitSummary}）`;
      result.set(text, {
        text,
        kind: "applicable",
        sourceClassName: diagnostic.source_class_name,
      });
    }
  }
  return Array.from(result.values());
}

function ruleGroupMajorClassScopes(
  group: RuleSetRuleDisplayGroup,
): MajorClassScopeLine[] {
  const result = new Map<string, MajorClassScopeLine>();
  for (const binding of group.bindings) {
    for (const line of majorClassSelectionLines(binding)) {
      result.set(line.text, line);
    }
  }
  return Array.from(result.values());
}

function ruleGroupActiveMajorClassScopes(
  group: RuleSetRuleDisplayGroup,
): MajorClassScopeLine[] {
  return ruleGroupMajorClassScopes(group).filter(
    (line) => line.kind !== "not-applicable",
  );
}

function ruleGroupNotApplicableClassNames(
  group: RuleSetRuleDisplayGroup,
): string[] {
  return Array.from(
    new Set(
      ruleGroupMajorClassScopes(group)
        .filter(
          (line) =>
            line.kind === "not-applicable" &&
            Boolean(line.sourceClassName),
        )
        .map((line) => line.sourceClassName!),
    ),
  );
}

function ruleGroupMissingMajorNames(
  group: RuleSetRuleDisplayGroup,
): string[] {
  const classNames = new Set(
    ruleGroupNotApplicableClassNames(group),
  );
  const result = new Set<string>();
  for (const binding of group.bindings) {
    for (const name of binding.missing_major_names ?? []) {
      if (name && !classNames.has(name)) result.add(name);
    }
  }
  return Array.from(result);
}

function groupMatchedOfferCount(group: RuleSetRuleDisplayGroup): number {
  return group.bindings.reduce(
    (total, binding) => total + binding.matched_offers.length,
    0,
  );
}

function groupHasContainedOffers(
  group: RuleSetRuleDisplayGroup,
): boolean {
  return group.bindings.some(
    (binding) => containedOffers(binding).length > 0,
  );
}

function directOffers(rule: AdminCharterRuleSetRuleView) {
  return rule.matched_offers.filter((offer) => offer.match_kind === "DIRECT");
}

function containedOffers(rule: AdminCharterRuleSetRuleView) {
  return rule.matched_offers.filter(
    (offer) => offer.match_kind === "CONTAINED",
  );
}

function enrollmentPlanCheckURL(
  rule: AdminCharterRuleSetRuleView,
  majorGroup = "",
): string {
  return enrollmentPlanCheckPath(rule, {
    ruleSetID: detail.value?.view.rule_set_id ?? "",
    applicationYear: detail.value?.view.application_year ?? 0,
    province: detail.value?.view.province ?? "",
    universityName: detail.value?.view.university_name ?? "",
  }, { majorGroup });
}

function qualityLabel(quality: string): string {
  return bindingQualityLabel(quality);
}

function confirmationLabel(item: AdminCharterRuleSetProvinceView): string {
  if (item.view_confirmed) {
    return "已查看确认";
  }
  return item.status === "PUBLISHED" ? "历史发布未记录查看确认" : "尚未确认";
}

function statusTone(status: string): string {
  if (status === "PUBLISHED") return "success";
  if (status === "FAILED" || status === "STALE") return "danger";
  return "warning";
}

function formatTime(value: string | null): string {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? value
    : date.toLocaleString("zh-CN", { hour12: false });
}
</script>

<template>
  <main class="admin-shell rule-set-view-shell">
    <AdminHeader :session="session" active="ruleSets" />

    <section class="admin-page-heading">
      <div>
        <span class="admin-page-kicker">规则集查看</span>
        <h1>省份执行规则集</h1>
        <p>
          查看同一章程规则集在各省最终执行的规则、专业范围和原文证据。
          此页面只读，不修改或批准规则。
        </p>
      </div>
    </section>

    <p v-if="authRequired" class="admin-alert error">
      需要员工登录。请前往 <a href="/admin/login.html">员工登录</a>。
    </p>
    <p v-if="notice" class="admin-alert success">{{ notice }}</p>

    <section v-if="!authRequired" class="admin-panel rule-set-view-filters">
      <label>
        报考年份
        <select v-model="yearFilter" @change="applyFilters">
          <option value="">全部年份</option>
          <option
            v-for="year in options.application_years"
            :key="year"
            :value="String(year)"
          >
            {{ year }}年
          </option>
        </select>
      </label>
      <label>
        省份
        <select v-model="provinceFilter" @change="applyFilters">
          <option value="">全部省份</option>
          <option
            v-for="province in options.provinces"
            :key="province"
            :value="province"
          >
            {{ province }}
          </option>
        </select>
      </label>
      <label>
        学校
        <div
          class="university-combobox"
          @focusout="hideUniversitySuggestions"
        >
          <input
            :value="universityQuery"
            type="search"
            role="combobox"
            aria-label="搜索学校"
            aria-autocomplete="list"
            :aria-expanded="universitySuggestionsOpen"
            placeholder="输入学校名称搜索"
            @focus="universitySuggestionsOpen = true"
            @input="handleUniversityInput"
            @keydown="handleUniversityKeydown"
          />
          <button
            v-if="universityQuery"
            type="button"
            class="university-combobox-clear"
            aria-label="清空学校搜索"
            @click="selectUniversity(null)"
          >
            ×
          </button>
          <div
            v-if="universitySuggestionsOpen"
            class="university-suggestions"
            role="listbox"
          >
            <button
              type="button"
              role="option"
              :aria-selected="selectedUniversityID === null"
              @mousedown.prevent
              @click="selectUniversity(null)"
            >
              全部学校
            </button>
            <button
              v-for="university in filteredUniversities"
              :key="university.university_id"
              type="button"
              role="option"
              :aria-selected="
                selectedUniversityID === university.university_id
              "
              @mousedown.prevent
              @click="selectUniversity(university)"
            >
              {{ university.university_name }}
            </button>
            <p v-if="!filteredUniversities.length">没有匹配的学校</p>
          </div>
        </div>
      </label>
      <label class="rule-set-history-toggle">
        <input
          v-model="includeHistory"
          type="checkbox"
          @change="applyFilters"
        />
        显示历史版本
      </label>
    </section>

    <section v-if="!authRequired" class="rule-set-view-layout">
      <aside class="admin-panel rule-set-view-list">
        <header class="charter-panel-header">
          <div>
            <span class="panel-kicker">执行范围</span>
            <h2>{{ items.length }} 个省份规则集</h2>
          </div>
        </header>
        <button
          v-for="item in items"
          :key="`${item.rule_set_id}:${item.province}`"
          type="button"
          class="rule-set-view-card"
          :class="{
            active:
              selectedKey === `${item.rule_set_id}:${item.province}`,
          }"
          @click="selectView(item)"
        >
          <header>
            <strong>{{ item.university_name }}</strong>
            <span
              class="admin-status"
              :data-tone="statusTone(item.status)"
            >
              {{ ruleSetStatusLabel(item.status) }}
            </span>
          </header>
          <p>
            {{ item.application_year }}年 · {{ item.province }} ·
            第 {{ item.revision }} 版
          </p>
          <small>
            可执行 {{ item.readiness.clean_count + item.readiness.high_risk_count }} ·
            本省无对应招生计划 {{ item.readiness.not_applicable_count }} ·
            需确认特殊计划未投放
            {{ item.readiness.unsupported_special_plan_count }} ·
            {{ confirmationLabel(item) }}
          </small>
        </button>
        <p v-if="!items.length" class="admin-empty-state compact">
          当前筛选条件下没有规则集。
        </p>
      </aside>

      <section v-if="selected && detail" class="admin-panel rule-set-view-detail">
        <header class="charter-panel-header">
          <div>
            <span class="panel-kicker">省份执行规则集</span>
            <h2>
              {{ detail.view.university_name }} · {{ detail.view.province }}
            </h2>
            <p>
              {{ detail.view.application_year }}年 · 章程规则集第
              {{ detail.view.revision }} 版 · {{ detail.view.rule_count }} 条规则
            </p>
          </div>
          <span
            class="admin-status"
            :data-tone="statusTone(detail.view.status)"
          >
            {{ ruleSetStatusLabel(detail.view.status) }}
          </span>
        </header>

        <div class="rule-set-view-summary">
          <span>
            <small>适用省份</small>
            <strong>{{ detail.view.selected_provinces.join("、") }}</strong>
          </span>
          <span>
            <small>规则集版本</small>
            <strong>第 {{ detail.view.revision }} 版</strong>
          </span>
          <span>
            <small>查看确认</small>
            <strong>{{ confirmationLabel(detail.view) }}</strong>
            <small>{{ formatTime(detail.view.view_confirmed_at) }}</small>
          </span>
        </div>
        <details class="technical-details compact-details rule-set-technical-identity">
          <summary>查看规则集技术身份</summary>
          <dl class="technical-list">
            <div><dt>规则集 ID</dt><dd>{{ detail.view.rule_set_id }}</dd></div>
            <div><dt>规则批次 ID</dt><dd>{{ detail.view.batch_id }}</dd></div>
            <div><dt>规则内容哈希</dt><dd>{{ detail.view.rules_sha256 }}</dd></div>
            <div><dt>执行快照</dt><dd>{{ detail.view.execution_snapshot_sha256 }}</dd></div>
            <div><dt>批准人</dt><dd>{{ detail.view.approved_by }}</dd></div>
            <div><dt>批准时间</dt><dd>{{ formatTime(detail.view.approved_at) }}</dd></div>
            <div><dt>查看确认人</dt><dd>{{ detail.view.view_confirmed_by || "—" }}</dd></div>
            <div><dt>查看确认时间</dt><dd>{{ formatTime(detail.view.view_confirmed_at) }}</dd></div>
          </dl>
        </details>

        <div class="rule-set-view-metrics">
          <span>完整匹配 {{ detail.view.readiness.clean_count }}</span>
          <span>
            需人工复核 {{ detail.view.readiness.high_risk_count }}
          </span>
          <span>
            本省无对应招生计划
            {{ detail.view.readiness.not_applicable_count }}
          </span>
          <span>
            需确认特殊计划未投放
            {{ detail.view.readiness.unsupported_special_plan_count }}
          </span>
          <span>映射异常 {{ detail.view.readiness.exception_count }}</span>
          <span>
            质量抽检 {{ sampleStatusLabel(
              detail.view.readiness.sample_pending_count
                ? "PENDING"
                : detail.view.readiness.sample_failed_count
                  ? "FAILED"
                  : detail.view.readiness.sample_passed_count
                    ? "PASSED"
                    : "NOT_REQUIRED"
            ) }}
          </span>
        </div>

        <section
          v-if="ruleSetNextStep"
          class="rule-set-next-step"
          :data-kind="ruleSetNextStep.kind"
        >
          <div>
            <span class="panel-kicker">下一步</span>
            <h3>{{ ruleSetNextStep.title }}</h3>
            <p>{{ ruleSetNextStep.description }}</p>
            <div class="rule-set-next-step-steps">
              <span
                :data-done="
                  detail.view.readiness.high_risk_passed_count >=
                  detail.view.readiness.high_risk_count
                "
              >
                规则人工复核
                {{ detail.view.readiness.high_risk_passed_count }} /
                {{ detail.view.readiness.high_risk_count }}
              </span>
              <span :data-done="detail.view.view_confirmed">
                发布前查看确认
              </span>
              <span
                :data-done="detail.view.status === 'PUBLISHED'"
              >
                发布规则集
              </span>
              <span
                :data-done="
                  detail.view.readiness.activation_status ===
                  'ACTIVE'
                "
              >
                启用省份
              </span>
            </div>
            <small
              v-if="
                !canPublish &&
                ['publish', 'activate'].includes(
                  ruleSetNextStep.kind,
                )
              "
            >
              当前账号没有规则发布员权限，发布和启用需由规则发布员完成。
            </small>
          </div>
          <a
            v-if="ruleSetNextStep.href"
            class="admin-primary-button rule-set-next-step-action"
            :href="ruleSetNextStep.href"
          >
            {{ ruleSetNextStep.actionLabel }}
          </a>
          <span
            v-else
            class="admin-status"
            data-tone="success"
          >
            {{ ruleSetNextStep.actionLabel }}
          </span>
        </section>

        <section class="rule-set-extracted-overview">
          <header>
            <div>
              <span class="panel-kicker">规则完整性</span>
              <h3>抽取规则状态</h3>
              <p>
                共抽取 {{ detail.view.rule_count }} 条规则，
                当前省份有 {{ executableExtractedRuleCount }} 条可进入执行明细，
                其他规则因本省计划或适用范围限制保留在这里。
              </p>
            </div>
            <span
              class="admin-status"
              :data-tone="
                extractedRuleStatusRows.length >=
                detail.view.rule_count
                  ? 'success'
                  : 'warning'
              "
            >
              {{ extractedRuleStatusRows.length }} /
              {{ detail.view.rule_count }} 条
            </span>
          </header>

          <div class="rule-set-extracted-rule-list">
            <article
              v-for="row in extractedRuleStatusRows"
              :key="row.templateID"
              class="rule-set-extracted-rule"
              :data-state="row.state"
            >
              <header>
                <span
                  class="admin-status"
                  :data-tone="row.primaryStatusTone"
                >
                  {{ row.primaryStatusLabel }}
                </span>
              </header>
              <div class="rule-set-extracted-rule-copy">
                <span
                  class="admin-chip rule-set-rule-type-chip"
                >
                  {{ ruleTypeLabel(row.ruleType) }}
                </span>
                <strong>{{ row.ruleSummary }}</strong>
                <p class="rule-set-extracted-scope">
                  <span>专业范围：</span>
                  {{ row.scopeSummary }}
                </p>
              </div>
              <div
                v-if="row.sourceText"
                class="rule-set-extracted-source"
              >
                <small>
                  {{ row.sourceSection || "规则原文" }}
                </small>
                <blockquote>
                  {{ ruleSourceExcerpt(row.sourceText) }}
                </blockquote>
                <details
                  v-if="ruleSourceHasMore(row.sourceText)"
                >
                  <summary>展开完整原文</summary>
                  <blockquote>{{ row.sourceText }}</blockquote>
                </details>
              </div>
              <p
                v-if="row.detail"
                class="rule-set-extracted-detail"
              >
                {{ row.detail }}
              </p>
              <button
                v-if="
                  row.actionItem
                    ?.can_confirm_special_plan_not_offered
                "
                type="button"
                class="admin-secondary-button"
                :disabled="busy"
                @click="confirmRowSpecialPlanNotOffered(row)"
              >
                确认本省当前计划不投放
              </button>
              <details
                class="technical-details compact-details rule-set-extracted-technical"
              >
                <summary>查看技术信息</summary>
                <dl class="technical-list">
                  <div>
                    <dt>规则键</dt>
                    <dd>{{ row.ruleKey }}</dd>
                  </div>
                  <div>
                    <dt>规则模板 ID</dt>
                    <dd>{{ row.templateID }}</dd>
                  </div>
                </dl>
              </details>
            </article>
          </div>

          <p
            v-if="
              extractedRuleStatusRows.length <
              detail.view.rule_count
            "
            class="admin-alert warning"
          >
            仍有
            {{
              detail.view.rule_count -
              extractedRuleStatusRows.length
            }}
            条抽取规则未出现在当前省份状态中，请检查规则集候选关联或重新执行投影。
          </p>
        </section>

        <article
          id="rule-set-high-risk-review"
          v-if="
            ['REVIEW_READY', 'PUBLISHED'].includes(detail.view.status) &&
            detail.view.readiness.high_risk_count > 0
          "
          class="rule-set-confirmation rule-set-high-risk-review"
        >
          <header class="rule-set-review-header">
            <div>
              <div class="rule-set-review-title">
                <strong>规则人工复核</strong>
                <span
                  class="admin-status"
                  :data-tone="
                    highRiskReviewComplete ? 'success' : 'warning'
                  "
                >
                  已复核
                  {{ detail.view.readiness.high_risk_passed_count }}
                  /
                  {{ detail.view.readiness.high_risk_count }}
                </span>
              </div>
              <p>
                复核绑定当前执行快照；计划或投影变化后需要重新确认。
              </p>
            </div>
          </header>
          <form
            v-if="!highRiskReviewComplete"
            class="rule-set-review-form"
            @submit.prevent="reviewHighRisk"
          >
            <label class="rule-set-review-field">
              <span>复核说明</span>
              <textarea
                v-model="highRiskRationale"
                rows="3"
                aria-label="规则人工复核说明"
                placeholder="说明已核对的专业范围、异常和放行依据"
              />
              <small>请写明本次核对依据，便于后续追溯。</small>
            </label>
            <button type="submit" :disabled="!canReviewHighRisk">
              {{
                canReview
                  ? "提交复核结论"
                  : "需要规则审核员权限"
              }}
            </button>
          </form>
          <div v-else class="rule-set-review-complete">
            <span aria-hidden="true">✓</span>
            <div>
              <strong>当前执行快照已完成规则人工复核</strong>
              <p>无需重复填写；计划或投影变化后会自动要求重新复核。</p>
            </div>
          </div>
        </article>

        <article
          id="rule-set-view-confirmation"
          v-if="detail.view.status === 'REVIEW_READY'"
          class="rule-set-confirmation"
        >
          <div>
            <strong>发布前查看确认</strong>
            <p>
              确认后允许发布该章程规则集覆盖的全部
              {{ detail.view.selected_provinces.length }} 个省份。
              规则内容、版本或省份变化后，本次确认自动失效。
            </p>
          </div>
          <button
            type="button"
            :disabled="!canConfirmSelected"
            @click="confirmView"
          >
            {{
              detail.view.view_confirmed
                ? "当前版本已确认"
                : canReview
                  ? "我已查看并确认"
                  : "需要规则审核员确认"
            }}
          </button>
        </article>

        <section
          v-for="group in groupedRules"
          :key="group.label"
          class="rule-set-view-group"
        >
          <header>
            <h3>{{ group.label }}</h3>
            <span>
              {{ group.rules.length }} 条可执行规则 ·
              {{ group.bindingCount }} 个专业组
            </span>
          </header>
          <article
            v-for="ruleGroup in group.rules"
            :key="ruleGroup.key"
            class="rule-set-rule-card"
            :data-template-id="ruleGroup.templateID"
          >
            <header>
              <div>
                <span class="admin-chip">
                  {{ ruleTypeLabel(ruleGroup.representative.rule_type) }}
                </span>
                <strong>
                  {{ ruleExplanation(ruleGroup.representative) }}
                </strong>
              </div>
              <span class="admin-status" data-tone="success">
                {{
                  ruleGroup.representative.review_status === "PUBLISHED"
                    ? "已发布"
                    : "待发布预览"
                }}
              </span>
            </header>
            <small class="rule-set-card-meta">
              1 条学校级规则 · {{ ruleGroup.bindings.length }} 个专业组 ·
              {{ ruleGroup.bindings.length }} 条执行绑定 ·
              {{ groupMatchedOfferCount(ruleGroup) }} 条命中计划
            </small>
            <div
              v-if="
                enrollmentPlanCheckURL(ruleGroup.representative)
              "
              class="rule-set-plan-query"
            >
              <a
                class="rule-set-plan-query-link rule-set-plan-query-all"
                :href="
                  enrollmentPlanCheckURL(ruleGroup.representative)
                "
              >
                <span>核对全部匹配专业组</span>
                <span aria-hidden="true">→</span>
              </a>
              <small class="rule-set-query-scope-note">
                按规则原文专业及类别展开结果查询全部普通计划专业组，
                不预先限定专业组。
              </small>
            </div>
            <p v-else class="admin-empty-state compact">
              当前规则缺少稳定的模板身份，无法核对招生计划。
            </p>
            <p
              v-if="ruleCondition(ruleGroup.representative)"
              class="rule-set-condition"
            >
              判定条件：{{ ruleCondition(ruleGroup.representative) }}
            </p>
            <section class="rule-set-source">
              <header>
                <strong>规则原文</strong>
                <small>
                  {{
                    ruleGroup.representative.source_section ||
                    "未标注章节"
                  }}
                </small>
              </header>
              <p
                v-if="ruleGroup.representative.source_text"
                class="rule-source-text"
              >
                <span
                  v-for="(segment, index) in evidenceSegments(ruleGroup)"
                  :key="`${ruleGroup.key}:evidence:${index}`"
                  :class="{ 'evidence-highlight': segment.highlighted }"
                >
                  {{ segment.text }}
                </span>
              </p>
              <p v-else class="admin-empty-state compact">
                当前规则没有可显示的历史原文快照。
              </p>
            </section>
            <section class="rule-set-major-groups">
              <div>
                <small>V1 可执行专业</small>
                <div class="rule-major-chips">
                  <span
                    v-for="major in ruleGroup.representative.major_selectors"
                    :key="`selector:${major}`"
                    class="major-chip"
                  >
                    {{ major }}
                  </span>
                  <span
                    v-for="unit in ruleGroup.representative.academic_unit_names ?? []"
                    :key="`academic-unit:${unit}`"
                    class="major-chip"
                  >
                    {{ unit }}专业
                  </span>
                  <span
                    v-for="plan in ruleGroup.representative.special_plan_names ?? []"
                    :key="`special-plan:${plan}`"
                    class="major-chip"
                  >
                    {{ plan }}专业
                  </span>
                  <span
                    v-if="
                      !ruleGroup.representative.major_selectors.length &&
                      !ruleGroup.representative.academic_unit_names?.length &&
                      !ruleGroup.representative.special_plan_names?.length
                    "
                    class="major-chip"
                  >
                    当前计划全部专业
                  </span>
                </div>
              </div>
              <div
                v-if="
                  ruleGroup.representative.v1_scope_exclusions?.length
                "
                class="rule-set-v1-exclusions"
              >
                <small>V1 暂不支持（未生成执行规则）</small>
                <div
                  v-for="(exclusion, exclusionIndex) in ruleGroup
                    .representative.v1_scope_exclusions"
                  :key="`v1-exclusion:${ruleGroup.key}:${exclusionIndex}`"
                >
                  <div class="rule-major-chips">
                    <span
                      v-for="major in exclusion.major_names"
                      :key="`v1-major:${major}`"
                      class="major-chip warning"
                    >
                      {{ major }}
                    </span>
                  </div>
                  <p>
                    {{
                      v1ScopeExclusionReasonLabel(
                        exclusion.reason_code,
                      )
                    }}
                  </p>
                </div>
              </div>
            </section>
            <section class="rule-set-execution-groups">
              <header>
                <strong>专业组执行明细</strong>
                <small>
                  同一学校级规则在各专业组分别执行，组级硬门禁不变。
                </small>
              </header>
              <article
                v-for="binding in ruleGroup.bindings"
                :key="binding.rule_id"
                class="rule-set-execution-binding"
                :data-major-group="executionMajorGroup(binding)"
              >
                <header>
                  <strong>{{ executionMajorGroup(binding) }}组</strong>
                  <small>
                    精确同名计划 {{ directOffers(binding).length }} 条 ·
                    大类包含后保守纳入
                    {{ containedOffers(binding).length }} 条
                  </small>
                </header>
                <div class="rule-set-execution-offers">
                  <div>
                    <small>精确同名计划</small>
                    <div class="rule-major-chips">
                      <span
                        v-for="offer in directOffers(binding)"
                        :key="`${offer.major_group}:${offer.major_code}`"
                        class="major-chip selected"
                      >
                        {{ offer.major_group }}组 {{ offer.major_code }}
                        {{ offer.major_name }}
                      </span>
                      <span
                        v-if="!directOffers(binding).length"
                        class="major-chip"
                      >
                        没有精确同名计划
                      </span>
                    </div>
                  </div>
                  <div v-if="containedOffers(binding).length">
                    <small>
                      大类包含后保守纳入的专业计划行
                      {{ containedOffers(binding).length }} 条
                    </small>
                    <div class="rule-major-chips">
                      <span
                        v-for="offer in containedOffers(binding)"
                        :key="`${offer.major_group}:${offer.major_code}`"
                        class="major-chip warning"
                      >
                        {{ offer.major_group }}组 {{ offer.major_code }}
                        {{ offer.major_name }}
                      </span>
                    </div>
                  </div>
                </div>
                <details
                  v-if="binding.major_groups?.length"
                  class="rule-set-group-members"
                >
                  <summary>
                    查看 {{ executionMajorGroup(binding) }}组内全部专业
                  </summary>
                  <article
                    v-for="majorGroup in binding.major_groups"
                    :key="`${binding.rule_id}:${majorGroup.major_group}`"
                  >
                    <strong>{{ majorGroup.major_group }}组</strong>
                    <div class="rule-major-chips">
                      <span
                        v-for="major in majorGroup.majors"
                        :key="`${majorGroup.major_group}:${major.major_code}`"
                        class="major-chip"
                        :class="{ selected: major.rule_selected }"
                      >
                        {{ major.major_code }} {{ major.major_name }}
                      </span>
                    </div>
                  </article>
                </details>
                <div
                  v-if="
                    enrollmentPlanCheckURL(
                      binding,
                      executionMajorGroup(binding),
                    )
                  "
                  class="rule-set-plan-query"
                >
                  <a
                    class="rule-set-plan-query-link"
                    :href="
                      enrollmentPlanCheckURL(
                        binding,
                        executionMajorGroup(binding),
                      )
                    "
                  >
                    <span>核对本组招生计划</span>
                    <span aria-hidden="true">→</span>
                  </a>
                  <small class="rule-set-query-scope-note">
                    核对当前专业组内由原文专业及类别展开得到的计划行。
                  </small>
                </div>
                <p v-else class="admin-empty-state compact">
                  当前专业组缺少稳定的规则模板身份，无法核对招生计划。
                </p>
              </article>
            </section>
            <p
              v-if="groupHasContainedOffers(ruleGroup)"
              class="admin-alert info"
            >
              部分专业名称没有直接出现在招生计划中，而是通过专业组备注中的“包含专业”
              关系纳入规则。招生计划查询使用精确名称匹配，因此默认不会返回这些计划行。
            </p>
            <p class="rule-set-mapping-summary">
              <template
                v-if="ruleGroup.representative.academic_unit_names?.length"
              >
                原文限定校内教学单位
                {{ ruleGroup.representative.academic_unit_names.join("、") }}，
              </template>
              <template v-else>
                原文列出
                {{ ruleGroup.representative.major_selectors.length }}
                个专业，
              </template>
              当前规则科类、批次共命中
              {{ ruleGroup.bindings.length }} 个专业组，
              生成 {{ ruleGroup.bindings.length }} 条执行绑定，覆盖
              {{ groupMatchedOfferCount(ruleGroup) }} 条计划行。
            </p>
            <div
              v-if="
                ruleGroupActiveMajorClassScopes(ruleGroup).length
              "
              class="rule-set-category-scopes"
            >
              <p
                v-for="line in ruleGroupActiveMajorClassScopes(
                  ruleGroup,
                )"
                :key="line.text"
                class="rule-set-mapping-summary"
                :data-kind="line.kind"
              >
                {{ line.text }}
              </p>
            </div>
            <div
              v-if="
                ruleGroupMissingMajorNames(ruleGroup).length ||
                ruleGroupNotApplicableClassNames(ruleGroup).length
              "
              class="rule-set-missing-scopes"
            >
              <strong>
                本省当前科类、批次未投放以下招生范围，因此未生成执行规则：
              </strong>
              <ul>
                <li
                  v-if="ruleGroupMissingMajorNames(ruleGroup).length"
                >
                  <span>具体专业：</span>
                  {{
                    ruleGroupMissingMajorNames(ruleGroup).join(
                      "、",
                    )
                  }}
                </li>
                <li
                  v-if="
                    ruleGroupNotApplicableClassNames(ruleGroup)
                      .length
                  "
                >
                  <span>专业类别（定义已核验）：</span>
                  {{
                    ruleGroupNotApplicableClassNames(
                      ruleGroup,
                    ).join("、")
                  }}
                </li>
              </ul>
            </div>
            <p
              v-if="ruleGroup.representative.ambiguous_major_names?.length"
              class="admin-alert info"
            >
              以下专业只出现在混合大类或试验班中，已按安全策略将对应计划行整行纳入规则：
              {{
                ruleGroup.representative.ambiguous_major_names.join("、")
              }}。
            </p>
            <p
              v-if="
                ruleGroup.representative.unresolved_major_class_names?.length
              "
              class="admin-alert warning"
            >
              以下专业类别尚未完成证据展开，当前省份不能启用：
              {{
                ruleGroup.representative.unresolved_major_class_names.join(
                  "、",
                )
              }}。
              <a href="/admin/major-class-resolutions.html">前往专业类别处理</a>
            </p>
            <small>
              质量：{{
                qualityLabel(ruleGroup.representative.quality_status)
              }}
              ·
              原文证据已绑定
            </small>
            <details class="technical-details compact-details">
              <summary>查看规则技术信息与原文证据</summary>
              <dl class="technical-list">
                <div>
                  <dt>规则模板 ID</dt>
                  <dd>{{ ruleGroup.templateID }}</dd>
                </div>
                <div>
                  <dt>规则键</dt>
                  <dd>{{ ruleGroup.representative.rule_key }}</dd>
                </div>
                <div>
                  <dt>原文块 ID</dt>
                  <dd>{{ ruleGroup.representative.source_chunk_id }}</dd>
                </div>
                <div>
                  <dt>所需画像字段</dt>
                  <dd>
                    {{
                      ruleGroup.representative
                        .required_profile_fields_json
                    }}
                  </dd>
                </div>
                <div>
                  <dt>规则表达式</dt>
                  <dd>
                    <pre>{{ ruleGroup.representative.expression_json }}</pre>
                  </dd>
                </div>
                <div>
                  <dt>原文证据 ID</dt>
                  <dd>{{ ruleGroup.representative.evidence_id }}</dd>
                </div>
                <div>
                  <dt>原文内容哈希</dt>
                  <dd>{{ ruleGroup.representative.source_sha256 }}</dd>
                </div>
                <div
                  v-for="binding in ruleGroup.bindings"
                  :key="`${binding.rule_id}:technical`"
                >
                  <dt>执行规则 ID</dt>
                  <dd>
                    {{ executionMajorGroup(binding) }}组 ·
                    {{ binding.rule_id }}
                  </dd>
                </div>
                <div
                  v-for="binding in ruleGroup.bindings"
                  :key="`${binding.rule_id}:scope`"
                >
                  <dt>
                    {{ executionMajorGroup(binding) }}组执行范围
                  </dt>
                  <dd><pre>{{ binding.scope_json }}</pre></dd>
                </div>
              </dl>
            </details>
          </article>
        </section>

        <section v-if="detail.blocked.length" class="rule-set-view-group blocked">
          <header>
            <h3>暂不可执行</h3>
            <span>{{ detail.blocked.length }} 项</span>
          </header>
          <article
            v-for="item in detail.blocked"
            :key="`${item.template_id}:${item.category}:${item.batch}`"
          >
            <p>
              {{ item.category }} · {{ item.batch }} ·
              <template v-if="item.academic_unit_names?.length">
                {{ item.academic_unit_names.join("、") }}专业 ·
              </template>
              {{ item.reason }}
            </p>
            <p v-if="item.unresolved_major_class_names?.length">
              未解析专业类别：
              {{ item.unresolved_major_class_names.join("、") }}。
              <a href="/admin/major-class-resolutions.html">前往处理</a>
            </p>
            <p v-if="item.unresolved_academic_unit_names?.length">
              未确认校内教学单位专业集合：
              {{ item.unresolved_academic_unit_names.join("、") }}。
              <a
                href="/admin/major-class-resolutions.html?tab=academic-units"
              >
                前往范围解析
              </a>
            </p>
          </article>
        </section>

        <p
          v-if="!detail.rules.length && !detail.blocked.length"
          class="admin-empty-state compact"
        >
          当前省份没有可执行规则，抽取规则状态见上方。
        </p>
      </section>

      <section v-else class="admin-panel rule-set-view-placeholder">
        <strong>选择一个省份执行规则集</strong>
        <p>左侧列表按学校、年份、省份展示当前规则集。</p>
      </section>
    </section>
    <OperationErrorDialog
      :error="operationError"
      @close="clearOperationError"
    />
  </main>
</template>
