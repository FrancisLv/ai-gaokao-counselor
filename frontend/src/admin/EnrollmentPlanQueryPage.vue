<script setup lang="ts">
import { computed, onMounted, ref } from "vue";

import {
  GatewayError,
  getAdminSession,
  queryAdminEnrollmentPlans,
  resolveAdminCharterRulePlanCheckContext,
} from "../api/gateway";
import type {
  AdminSession,
  EnrollmentPlanQueryItem,
  EnrollmentPlanQueryOptions,
} from "../api/types";
import OperationErrorDialog from "../components/OperationErrorDialog.vue";
import {
  loginHrefFor,
  useOperationErrorDialog,
} from "../components/operationError";
import AdminHeader from "./AdminHeader.vue";

const session = ref<AdminSession>({ roles: [] });
const options = ref<EnrollmentPlanQueryOptions>({
  application_years: [],
  categories: [],
  program_types: [],
});
const items = ref<EnrollmentPlanQueryItem[]>([]);
const applicationYear = ref("");
const province = ref("");
const universityName = ref("");
const category = ref("");
const batch = ref("");
const majorGroup = ref("");
const planProgramType = ref("");
const majorNames = ref("");
const page = ref(1);
const pageSize = ref(20);
const total = ref(0);
const totalPages = ref(0);
const majorGroups = ref<string[]>([]);
const showMajorGroups = ref(false);
const busy = ref(false);
const authRequired = ref(false);
const hasSearched = ref(false);
const {
  operationError,
  showOperationError,
  clearOperationError,
} = useOperationErrorDialog({
  loginHref: loginHrefFor("admin"),
});

type PaginationItem = number | "ellipsis-left" | "ellipsis-right";

const pageSizeOptions = [10, 20, 30, 50];
const resultStart = computed(() =>
  total.value ? (page.value - 1) * pageSize.value + 1 : 0,
);
const resultEnd = computed(() =>
  Math.min(page.value * pageSize.value, total.value),
);
const resultRange = computed(() =>
  total.value
    ? `${resultStart.value}–${resultEnd.value} 条`
    : "0 条",
);
const resultSummary = computed(
  () =>
    `共 ${total.value.toLocaleString("zh-CN")} 条计划，共 ${totalPages.value.toLocaleString("zh-CN")} 页，当前显示 ${resultRange.value}`,
);
const majorGroupSummary = computed(() =>
  majorGroups.value.length
    ? `涉及 ${majorGroups.value.length.toLocaleString("zh-CN")} 个专业组：${majorGroups.value.join("、")}`
    : "涉及 0 个专业组",
);
const paginationItems = computed<PaginationItem[]>(() => {
  const pageCount = totalPages.value;
  if (pageCount <= 0) return [];
  if (pageCount <= 7) {
    return Array.from({ length: pageCount }, (_, index) => index + 1);
  }
  const current = Math.min(Math.max(page.value, 1), pageCount);
  if (current <= 4) {
    return [1, 2, 3, 4, 5, "ellipsis-right", pageCount];
  }
  if (current >= pageCount - 3) {
    return [
      1,
      "ellipsis-left",
      pageCount - 4,
      pageCount - 3,
      pageCount - 2,
      pageCount - 1,
      pageCount,
    ];
  }
  return [
    1,
    "ellipsis-left",
    current - 1,
    current,
    current + 1,
    "ellipsis-right",
    pageCount,
  ];
});
const parsedMajorNames = computed(() =>
  Array.from(
    new Set(
      majorNames.value
        .split("、")
        .map((item) => item.trim())
        .filter(Boolean),
    ),
  ),
);

onMounted(loadInitial);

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

async function loadInitial(): Promise<void> {
  await run(
    async () => {
      session.value = await getAdminSession();
      const params = new URLSearchParams(location.search);
      const requestedYear = Number(params.get("application_year") ?? "");
      applicationYear.value =
        requestedYear > 0 ? String(requestedYear) : "";
      province.value = params.get("province") ?? "";
      universityName.value = params.get("university_name") ?? "";
      category.value = params.get("category") ?? "";
      batch.value = params.get("batch") ?? "";
      majorGroup.value = params.get("major_group") ?? "";
      planProgramType.value = params.get("plan_program_type") ?? "";
      majorNames.value = params.get("major_names") ?? "";
      const ruleSetID = params.get("rule_set_id")?.trim() ?? "";
      const templateID = params.get("template_id")?.trim() ?? "";
      if (ruleSetID && templateID) {
        const resolved = await resolveAdminCharterRulePlanCheckContext({
          ruleSetId: ruleSetID,
          templateId: templateID,
          province: province.value.trim(),
          category: category.value,
          batch: batch.value.trim(),
        });
        majorNames.value = resolved.major_names.join("、");
        showMajorGroups.value = true;
      }
      await searchPage();
    },
    "加载招生计划失败",
  );
}

async function searchPage(): Promise<void> {
  await run(async () => {
    const result = await queryAdminEnrollmentPlans({
      applicationYear: applicationYear.value
        ? Number(applicationYear.value)
        : 0,
      province: province.value.trim(),
      universityName: universityName.value.trim(),
      category: category.value,
      batch: batch.value.trim(),
      majorGroup: majorGroup.value.trim(),
      programType: planProgramType.value,
      majorNames: majorNames.value.trim(),
      page: page.value,
      pageSize: pageSize.value,
    });
    options.value = result.options;
    items.value = result.items;
    total.value = result.total;
    totalPages.value = result.total_pages;
    majorGroups.value = result.major_groups;
    page.value = result.page;
    pageSize.value = result.page_size;
    hasSearched.value = true;
  }, "查询招生计划失败");
}

async function submitSearch(): Promise<void> {
  page.value = 1;
  await searchPage();
}

async function resetSearch(): Promise<void> {
  province.value = "";
  universityName.value = "";
  category.value = "";
  batch.value = "";
  majorGroup.value = "";
  planProgramType.value = "";
  majorNames.value = "";
  applicationYear.value =
    options.value.application_years[0]?.toString() ?? "";
  page.value = 1;
  await searchPage();
}

async function changePageSize(): Promise<void> {
  page.value = 1;
  await searchPage();
}

async function goToPage(target: number): Promise<void> {
  if (target < 1 || target > totalPages.value || target === page.value) return;
  page.value = target;
  await searchPage();
}

function formatTuition(value: number | null): string {
  return value === null
    ? "—"
    : `¥${Math.round(value).toLocaleString("zh-CN")}`;
}

function planProgramTypeLabel(value: string): string {
  return (
    {
      NORMAL: "普通计划",
      NATIONAL_SPECIAL: "国家专项",
      LOCAL_SPECIAL: "地方专项",
      UNIVERSITY_SPECIAL: "高校专项",
      DIRECTED_SPECIAL: "定向类招生",
      ART_SPECIAL: "艺术类特殊招生",
      SPORTS_SPECIAL: "体育类特殊招生",
      OTHER: "其他特殊类型",
      UNKNOWN: "计划类型待确认",
    }[value] ?? "计划类型待确认"
  );
}
</script>

<template>
  <main class="admin-shell enrollment-plan-shell">
    <AdminHeader :session="session" active="plans" />

    <section class="admin-page-heading">
      <div>
        <span class="admin-page-kicker">招生计划查询</span>
        <h1>招生计划明细</h1>
        <p>
          省份、学校和专业名称使用精确匹配，多个专业名称请使用中文顿号分隔。
        </p>
      </div>
    </section>

    <p v-if="authRequired" class="admin-alert error">
      需要员工登录。请前往 <a href="/admin/login.html">员工登录</a>。
    </p>
    <section v-if="!authRequired" class="admin-panel enrollment-plan-filters">
      <label>
        报考年份
        <select v-model="applicationYear">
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
        <input
          v-model="province"
          placeholder="精确输入省份，例如 湖南"
          @keydown.enter="submitSearch"
        />
      </label>
      <label>
        学校名称
        <input
          v-model="universityName"
          placeholder="精确输入学校全称"
          @keydown.enter="submitSearch"
        />
      </label>
      <label>
        科类
        <select v-model="category">
          <option value="">全部科类</option>
          <option
            v-for="item in options.categories"
            :key="item"
            :value="item"
          >
            {{ item }}
          </option>
        </select>
      </label>
      <label>
        批次
        <input
          v-model="batch"
          aria-label="批次"
          placeholder="精确输入批次，例如 本科批"
          @keydown.enter="submitSearch"
        />
      </label>
      <label>
        专业组
        <input
          v-model="majorGroup"
          aria-label="专业组"
          placeholder="精确输入专业组，例如 （315）"
          @keydown.enter="submitSearch"
        />
      </label>
      <label>
        计划类型
        <select v-model="planProgramType" aria-label="计划类型">
          <option value="">全部计划类型</option>
          <option
            v-for="item in options.program_types"
            :key="item"
            :value="item"
          >
            {{ planProgramTypeLabel(item) }}
          </option>
        </select>
      </label>
      <label class="enrollment-plan-major-filter">
        专业名称
        <input
          v-model="majorNames"
          placeholder="多个专业用顿号分隔，例如 农学、园艺"
          @keydown.enter="submitSearch"
        />
        <small v-if="parsedMajorNames.length">
          将精确查询 {{ parsedMajorNames.length }} 个专业：
          {{ parsedMajorNames.join("、") }}
        </small>
      </label>
      <div class="enrollment-plan-filter-actions">
        <button type="button" class="secondary" :disabled="busy" @click="resetSearch">
          重置
        </button>
        <button type="button" :disabled="busy" @click="submitSearch">
          查询
        </button>
      </div>
    </section>

    <section v-if="!authRequired" class="admin-panel enrollment-plan-results">
      <header class="enrollment-plan-result-header">
        <div>
          <span class="panel-kicker">查询结果</span>
          <h2>招生计划明细</h2>
          <p v-if="hasSearched">{{ resultSummary }}</p>
          <p
            v-if="hasSearched && showMajorGroups"
            class="enrollment-plan-major-groups"
          >
            {{ majorGroupSummary }}
          </p>
        </div>
      </header>

      <div class="enrollment-plan-table-wrap">
        <table class="enrollment-plan-table">
          <thead>
            <tr>
              <th>年份</th>
              <th>省份</th>
              <th>学校</th>
              <th>院校代码</th>
              <th>科类</th>
              <th>批次</th>
              <th>专业组</th>
              <th>专业代码</th>
              <th>专业名称</th>
              <th>计划类型</th>
              <th>计划数</th>
              <th>选科要求</th>
              <th>学制</th>
              <th>学费</th>
              <th>专业备注</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="item in items" :key="item.id">
              <td>{{ item.application_year }}</td>
              <td>{{ item.province }}</td>
              <td>{{ item.university_name || "—" }}</td>
              <td>{{ item.university_code || "—" }}</td>
              <td>{{ item.category }}</td>
              <td>{{ item.batch }}</td>
              <td>{{ item.major_group || "—" }}</td>
              <td>{{ item.major_code || "—" }}</td>
              <td class="enrollment-plan-major-name">{{ item.major_name }}</td>
              <td>{{ planProgramTypeLabel(item.plan_program_type) }}</td>
              <td>{{ item.plan_count }}</td>
              <td>{{ item.subject_req || "—" }}</td>
              <td>{{ item.duration || "—" }}</td>
              <td>{{ formatTuition(item.tuition) }}</td>
              <td class="enrollment-plan-note">{{ item.major_note || "—" }}</td>
            </tr>
            <tr v-if="!items.length">
              <td colspan="15" class="enrollment-plan-empty">
                {{ hasSearched ? "没有匹配的招生计划" : "正在加载招生计划…" }}
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <footer
        v-if="hasSearched"
        class="enrollment-plan-pagination"
      >
        <div
          v-if="totalPages > 0"
          class="enrollment-plan-pagination-controls"
        >
          <button
            type="button"
            class="secondary"
            :disabled="busy || page <= 1"
            @click="goToPage(1)"
          >
            首页
          </button>
          <button
            type="button"
            class="secondary"
            :disabled="busy || page <= 1"
            @click="goToPage(page - 1)"
          >
            上一页
          </button>
          <template v-for="item in paginationItems" :key="item">
            <span
              v-if="typeof item === 'string'"
              class="enrollment-plan-page-ellipsis"
            >
              …
            </span>
            <button
              v-else
              type="button"
              class="secondary"
              :class="{ active: item === page }"
              :aria-current="item === page ? 'page' : undefined"
              :disabled="busy || item === page"
              @click="goToPage(item)"
            >
              {{ item }}
            </button>
          </template>
          <button
            type="button"
            class="secondary"
            :disabled="busy || page >= totalPages"
            @click="goToPage(page + 1)"
          >
            下一页
          </button>
          <button
            type="button"
            class="secondary"
            :disabled="busy || page >= totalPages"
            @click="goToPage(totalPages)"
          >
            末页
          </button>
        </div>
        <div class="enrollment-plan-pagination-meta">
          <span
            v-if="totalPages > 0"
            class="enrollment-plan-pagination-status"
          >
            第 {{ page }} / {{ totalPages }} 页
          </span>
          <label class="enrollment-plan-page-size">
            <span>每页</span>
            <select
              v-model.number="pageSize"
              aria-label="每页条数"
              :disabled="busy"
              @change="changePageSize"
            >
              <option
                v-for="option in pageSizeOptions"
                :key="option"
                :value="option"
              >
                {{ option }} 条
              </option>
            </select>
          </label>
        </div>
      </footer>
    </section>
    <OperationErrorDialog
      :error="operationError"
      @close="clearOperationError"
    />
  </main>
</template>
