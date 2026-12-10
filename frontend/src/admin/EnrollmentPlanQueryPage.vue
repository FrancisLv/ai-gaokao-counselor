<script setup lang="ts">
import { computed, onMounted, ref } from "vue";

import {
  GatewayError,
  getAdminSession,
  queryAdminEnrollmentPlans,
} from "../api/gateway";
import type {
  AdminSession,
  EnrollmentPlanQueryItem,
  EnrollmentPlanQueryOptions,
} from "../api/types";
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
const busy = ref(false);
const error = ref("");
const authRequired = ref(false);
const hasSearched = ref(false);

const totalPages = computed(() =>
  total.value > 0 ? Math.ceil(total.value / pageSize.value) : 0,
);
const resultStart = computed(() =>
  total.value ? (page.value - 1) * pageSize.value + 1 : 0,
);
const resultEnd = computed(() =>
  Math.min(page.value * pageSize.value, total.value),
);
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

async function run(action: () => Promise<void>): Promise<void> {
  busy.value = true;
  error.value = "";
  try {
    await action();
  } catch (cause) {
    if (cause instanceof GatewayError && cause.status === 401) {
      authRequired.value = true;
    } else {
      error.value = cause instanceof Error ? cause.message : String(cause);
    }
  } finally {
    busy.value = false;
  }
}

async function loadInitial(): Promise<void> {
  await run(async () => {
    session.value = await getAdminSession();
    const initial = await queryAdminEnrollmentPlans({ page: 1, pageSize: 20 });
    options.value = initial.options;
    const params = new URLSearchParams(location.search);
    const requestedYear = Number(params.get("application_year") ?? "");
    applicationYear.value =
      requestedYear > 0
        ? String(requestedYear)
        : initial.options.application_years[0]?.toString() ?? "";
    province.value = params.get("province") ?? "";
    universityName.value = params.get("university_name") ?? "";
    const requestedCategory = params.get("category") ?? "";
    category.value = initial.options.categories.includes(requestedCategory)
      ? requestedCategory
      : "";
    batch.value = params.get("batch") ?? "";
    majorGroup.value = params.get("major_group") ?? "";
    planProgramType.value = params.get("plan_program_type") ?? "";
    majorNames.value = params.get("major_names") ?? "";
    await searchPage();
  });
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
    page.value = result.page;
    pageSize.value = result.page_size;
    hasSearched.value = true;
  });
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
    <p v-if="error" class="admin-alert error">{{ error }}</p>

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
          <p v-if="hasSearched">
            共 {{ total.toLocaleString("zh-CN") }} 条，
            当前显示 {{ resultStart }}–{{ resultEnd }} 条
          </p>
        </div>
        <span class="admin-chip">每页 {{ pageSize }} 条</span>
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

      <footer v-if="totalPages > 1" class="enrollment-plan-pagination">
        <button
          type="button"
          class="secondary"
          :disabled="busy || page <= 1"
          @click="goToPage(page - 1)"
        >
          上一页
        </button>
        <span>第 {{ page }} / {{ totalPages }} 页</span>
        <button
          type="button"
          class="secondary"
          :disabled="busy || page >= totalPages"
          @click="goToPage(page + 1)"
        >
          下一页
        </button>
      </footer>
    </section>
  </main>
</template>
