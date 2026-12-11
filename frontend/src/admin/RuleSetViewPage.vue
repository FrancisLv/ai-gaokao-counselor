<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from "vue";

import {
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
  AdminCharterRuleSetViewOptions,
  AdminSession,
} from "../api/types";
import AdminHeader from "./AdminHeader.vue";
import {
  bindingQualityLabel,
  humanizeReviewMessage,
  ruleSetStatusLabel,
  sampleStatusLabel,
} from "./charterRuleReviewModel";
import { explainRule } from "./ruleExplanation";
import { highlightRuleEvidence } from "./ruleEvidence";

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
const error = ref("");
const notice = ref("");
const highRiskRationale = ref("");
const authRequired = ref(false);
let universitySearchTimer: ReturnType<typeof setTimeout> | null = null;

const canReview = computed(() =>
  session.value.roles.includes("RULE_REVIEWER"),
);
const selectedKey = computed(() =>
  selected.value
    ? `${selected.value.rule_set_id}:${selected.value.province}`
    : "",
);
const groupedRules = computed(() => {
  const groups = new Map<string, AdminCharterRuleSetRuleView[]>();
  for (const rule of detail.value?.rules ?? []) {
    const key = `${rule.category} · ${rule.batch}`;
    groups.set(key, [...(groups.get(key) ?? []), rule]);
  }
  return Array.from(groups, ([label, rules]) => ({ label, rules }));
});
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
  await run(async () => {
    detail.value = await getAdminCharterRuleSetProvinceView(
      item.rule_set_id,
      item.province,
    );
  });
}

async function confirmView(): Promise<void> {
  const current = selected.value;
  const snapshot = detail.value?.view.execution_snapshot_sha256;
  if (!current || !snapshot) return;
  await run(async () => {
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
  });
}

async function reviewHighRisk(): Promise<void> {
  const current = selected.value;
  const snapshot = detail.value?.view.execution_snapshot_sha256;
  const rationale = highRiskRationale.value.trim();
  if (!current || !snapshot || !rationale) return;
  await run(async () => {
    const review = await reviewAdminCharterRuleSetHighRisk({
      ruleSetId: current.rule_set_id,
      executionSnapshotSha256: snapshot,
      rationale,
      idempotencyKey: newKey("review-rule-set-high-risk"),
    });
    notice.value =
      `已完成 ${review.template_ids.length} 个高风险规则模板的具名复核。`;
    highRiskRationale.value = "";
    await loadViews();
    const refreshed = items.value.find(
      (item) =>
        item.rule_set_id === current.rule_set_id &&
        item.province === current.province,
    );
    if (refreshed) await selectView(refreshed);
  });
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

function ruleExplanation(rule: AdminCharterRuleSetRuleView): string {
  try {
    return (
      explainRule(
        JSON.stringify({
          rule_key: rule.rule_key,
          rule_type: rule.rule_type,
          reason_code: rule.reason_code,
          expression: JSON.parse(rule.expression_json),
          scope: JSON.parse(rule.scope_json),
        }),
      )?.summary ?? "该规则无法生成中文解释。"
    );
  } catch {
    return "该规则无法生成中文解释。";
  }
}

function ruleCondition(rule: AdminCharterRuleSetRuleView): string {
  try {
    return (
      explainRule(
        JSON.stringify({
          rule_key: rule.rule_key,
          rule_type: rule.rule_type,
          reason_code: rule.reason_code,
          expression: JSON.parse(rule.expression_json),
          scope: JSON.parse(rule.scope_json),
        }),
      )?.condition ?? ""
    );
  } catch {
    return "";
  }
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

function evidenceSegments(rule: AdminCharterRuleSetRuleView) {
  return highlightRuleEvidence(
    rule.source_text ?? "",
    normalizedRuleJSON(rule),
    {
      majors: rule.matched_offers.map((offer) => ({
        majorCode: offer.major_code,
        majorName: offer.major_name,
      })),
    },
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

function enrollmentPlanCheckURL(rule: AdminCharterRuleSetRuleView): string {
  const query = new URLSearchParams({
    application_year: String(detail.value?.view.application_year ?? ""),
    province: detail.value?.view.province ?? "",
    university_name: detail.value?.view.university_name ?? "",
    category: rule.category,
    batch: rule.batch,
    major_group: rule.matched_offers[0]?.major_group ?? "",
    plan_program_type: "NORMAL",
    major_names: rule.major_selectors.join("、"),
  });
  return `/admin/enrollment-plans.html?${query}`;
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
    <p v-if="error" class="admin-alert error">{{ error }}</p>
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
            本省不招生 {{ item.readiness.not_applicable_count }} ·
            专项不支持 {{ item.readiness.unsupported_special_plan_count }} ·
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
          <span>高风险 {{ detail.view.readiness.high_risk_count }}</span>
          <span>本省不招生 {{ detail.view.readiness.not_applicable_count }}</span>
          <span>
            专项计划不支持
            {{ detail.view.readiness.unsupported_special_plan_count }}
          </span>
          <span>映射异常 {{ detail.view.readiness.exception_count }}</span>
          <span>
            抽样 {{ sampleStatusLabel(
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

        <article
          v-if="
            ['REVIEW_READY', 'PUBLISHED'].includes(detail.view.status) &&
            detail.view.readiness.high_risk_count > 0
          "
          class="rule-set-confirmation rule-set-high-risk-review"
        >
          <header class="rule-set-review-header">
            <div>
              <div class="rule-set-review-title">
                <strong>高风险规则复核</strong>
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
                aria-label="高风险规则复核说明"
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
              <strong>当前执行快照已完成高风险复核</strong>
              <p>无需重复填写；计划或投影变化后会自动要求重新复核。</p>
            </div>
          </div>
        </article>

        <article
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
            <span>{{ group.rules.length }} 条可执行规则</span>
          </header>
          <article
            v-for="rule in group.rules"
            :key="rule.rule_id"
            class="rule-set-rule-card"
          >
            <header>
              <div>
                <span class="admin-chip">{{ ruleTypeLabel(rule.rule_type) }}</span>
                <strong>{{ ruleExplanation(rule) }}</strong>
              </div>
              <span class="admin-status" data-tone="success">
                {{ rule.review_status === "PUBLISHED" ? "已发布" : "待发布预览" }}
              </span>
            </header>
            <p v-if="ruleCondition(rule)" class="rule-set-condition">
              判定条件：{{ ruleCondition(rule) }}
            </p>
            <section class="rule-set-source">
              <header>
                <strong>规则原文</strong>
                <small>{{ rule.source_section || "未标注章节" }}</small>
              </header>
              <p v-if="rule.source_text" class="rule-source-text">
                <span
                  v-for="(segment, index) in evidenceSegments(rule)"
                  :key="`${rule.rule_id}:evidence:${index}`"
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
                <small>规则原文点名专业</small>
                <div class="rule-major-chips">
                  <span
                    v-for="major in rule.major_selectors"
                    :key="`selector:${major}`"
                    class="major-chip"
                  >
                    {{ major }}
                  </span>
                  <span v-if="!rule.major_selectors.length" class="major-chip">
                    当前计划全部专业
                  </span>
                </div>
              </div>
              <div>
                <small>本规则科类、批次内精确同名计划</small>
                <div class="rule-major-chips">
                  <span
                    v-for="offer in directOffers(rule)"
                    :key="`${offer.major_group}:${offer.major_code}`"
                    class="major-chip selected"
                  >
                    {{ offer.major_group }}组 {{ offer.major_code }}
                    {{ offer.major_name }}
                  </span>
                  <span
                    v-if="!directOffers(rule).length"
                    class="major-chip"
                  >
                    没有精确同名计划
                  </span>
                </div>
              </div>
            </section>
            <section
              v-if="containedOffers(rule).length"
              class="rule-set-contained-wrap"
            >
              <small>
                大类包含后保守纳入的专业计划行
                {{ containedOffers(rule).length }} 条
              </small>
              <div class="rule-major-chips">
                <span
                  v-for="offer in containedOffers(rule)"
                  :key="`${offer.major_group}:${offer.major_code}`"
                  class="major-chip warning"
                >
                  {{ offer.major_group }}组 {{ offer.major_code }}
                  {{ offer.major_name }}
                </span>
              </div>
              <p class="admin-alert info">
                这些专业的名称没有直接出现在招生计划中，而是通过专业组备注中的“包含专业”
                关系纳入规则。招生计划查询使用精确名称匹配，因此默认不会返回这些计划行。
              </p>
            </section>
            <details
              v-if="rule.major_groups?.length"
              class="rule-set-group-members"
            >
              <summary>查看对应专业组及组内全部专业</summary>
              <article
                v-for="group in rule.major_groups"
                :key="`${rule.rule_id}:${group.major_group}`"
              >
                <strong>{{ group.major_group }}组</strong>
                <div class="rule-major-chips">
                  <span
                    v-for="major in group.majors"
                    :key="`${group.major_group}:${major.major_code}`"
                    class="major-chip"
                    :class="{ selected: major.rule_selected }"
                  >
                    {{ major.major_code }} {{ major.major_name }}
                  </span>
                </div>
              </article>
            </details>
            <p class="rule-set-mapping-summary">
              原文列出 {{ rule.major_selectors.length }} 个专业，
              当前规则科类、批次内精确同名计划 {{ rule.direct_offer_count }} 条，
              大类包含后保守纳入 {{ rule.contained_offer_count }} 条，
              共生成 {{ rule.matched_offers.length }} 条执行绑定。
            </p>
            <p
              v-if="rule.missing_major_names?.length"
              class="admin-alert info"
            >
              以下专业在本省当前科类、批次招生计划中没有投放，因此未生成执行规则：
              {{ rule.missing_major_names.join("、") }}。
            </p>
            <p
              v-if="rule.ambiguous_major_names?.length"
              class="admin-alert info"
            >
              以下专业只出现在混合大类或试验班中，已按安全策略将对应计划行整行纳入规则：
              {{ rule.ambiguous_major_names.join("、") }}。
            </p>
            <div class="rule-set-plan-query">
              <a
                class="rule-set-plan-query-link"
                :href="enrollmentPlanCheckURL(rule)"
              >
                <span>核对招生计划</span>
                <span aria-hidden="true">→</span>
              </a>
              <small class="rule-set-query-scope-note">
                仅核对当前批次、当前专业组中的精确同名专业。
              </small>
            </div>
            <small>
              质量：{{ qualityLabel(rule.quality_status) }} ·
              原文证据已绑定
            </small>
            <details class="technical-details compact-details">
              <summary>查看规则技术信息与原文证据</summary>
              <dl class="technical-list">
                <div><dt>规则 ID</dt><dd>{{ rule.rule_id }}</dd></div>
                <div><dt>规则键</dt><dd>{{ rule.rule_key }}</dd></div>
                <div><dt>原文块 ID</dt><dd>{{ rule.source_chunk_id }}</dd></div>
                <div><dt>所需画像字段</dt><dd>{{ rule.required_profile_fields_json }}</dd></div>
                <div><dt>适用范围</dt><dd><pre>{{ rule.scope_json }}</pre></dd></div>
                <div><dt>规则表达式</dt><dd><pre>{{ rule.expression_json }}</pre></dd></div>
                <div><dt>原文证据 ID</dt><dd>{{ rule.evidence_id }}</dd></div>
                <div><dt>原文内容哈希</dt><dd>{{ rule.source_sha256 }}</dd></div>
              </dl>
            </details>
          </article>
        </section>

        <section v-if="detail.blocked.length" class="rule-set-view-group blocked">
          <header>
            <h3>暂不可执行</h3>
            <span>{{ detail.blocked.length }} 项</span>
          </header>
          <p
            v-for="item in detail.blocked"
            :key="`${item.template_id}:${item.category}:${item.batch}`"
          >
            {{ item.category }} · {{ item.batch }} ·
            {{ item.reason }}
          </p>
        </section>

        <section
          v-if="detail.unsupported_special_plans.length"
          class="rule-set-view-group blocked"
        >
          <header>
            <h3>当前版本不支持的专项计划</h3>
            <span>{{ detail.unsupported_special_plans.length }} 项</span>
          </header>
          <p
            v-for="item in detail.unsupported_special_plans"
            :key="`${item.template_id}:${item.category}:${item.batch}`"
          >
            {{ item.category }} · {{ item.batch }} ·
            {{ item.reason }}
          </p>
        </section>

        <p
          v-if="!detail.rules.length && detail.not_applicable.length"
          class="admin-empty-state compact"
        >
          当前省份没有可执行规则：本省招生计划未包含规则指定专业。
        </p>
        <p
          v-else-if="
            !detail.rules.length &&
            !detail.blocked.length &&
            !detail.unsupported_special_plans.length
          "
          class="admin-empty-state compact"
        >
          当前省份没有可展示的执行规则。
        </p>
      </section>

      <section v-else class="admin-panel rule-set-view-placeholder">
        <strong>选择一个省份执行规则集</strong>
        <p>左侧列表按学校、年份、省份展示当前规则集。</p>
      </section>
    </section>
  </main>
</template>
