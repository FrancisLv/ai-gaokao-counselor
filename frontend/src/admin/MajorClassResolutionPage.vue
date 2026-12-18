<script setup lang="ts">
import { computed, onMounted, ref } from "vue";

import {
  decideAdminMajorClassResolution,
  GatewayError,
  getAdminSession,
  listAdminMajorClassResolutions,
} from "../api/gateway";
import type {
  AdminMajorClassResolution,
  AdminSession,
} from "../api/types";
import OperationErrorDialog from "../components/OperationErrorDialog.vue";
import {
  loginHrefFor,
  useOperationErrorDialog,
} from "../components/operationError";
import AdminHeader from "./AdminHeader.vue";
import { humanizeReviewMessage } from "./charterRuleReviewModel";

type DecisionAction = "ADJUST" | "NOT_OFFERED" | "DEFER";

const session = ref<AdminSession>({ roles: [] });
const items = ref<AdminMajorClassResolution[]>([]);
const universityQuery = ref("");
const applicationYear = ref("");
const statusFilter = ref("");
const busy = ref(false);
const notice = ref("");
const authRequired = ref(false);
const dialog = ref<{
  item: AdminMajorClassResolution;
  action: DecisionAction;
  note: string;
  members: string;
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
const pendingCount = computed(
  () =>
    items.value.filter((item) =>
      ["PROPOSED", "UNRESOLVED", "DEFERRED", "STALE"].includes(
        item.status,
      ),
    ).length,
);

onMounted(loadPage);

function newKey(prefix: string): string {
  return `${prefix}:${crypto.randomUUID()}`;
}

async function loadPage(): Promise<void> {
  busy.value = true;
  try {
    session.value = await getAdminSession();
    await loadItems();
  } catch (cause) {
    handleError(cause, "加载专业类别解析失败");
  } finally {
    busy.value = false;
  }
}

async function loadItems(): Promise<void> {
  items.value = await listAdminMajorClassResolutions({
    universityQuery: universityQuery.value,
    applicationYear: Number(applicationYear.value) || 0,
    status: statusFilter.value,
    limit: 200,
  });
}

async function applyFilters(): Promise<void> {
  busy.value = true;
  try {
    await loadItems();
  } catch (cause) {
    handleError(cause, "筛选专业类别失败");
  } finally {
    busy.value = false;
  }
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
        <h1>专业类别解析</h1>
        <p>
          核对规则中的专业类别与学校专业目录、国家专业代码族和当年招生计划。
          未解析类别不能直接忽略。
        </p>
      </div>
    </section>

    <p v-if="authRequired" class="admin-alert error">
      需要员工登录。请前往 <a href="/admin/login.html">员工登录</a>。
    </p>
    <p v-if="notice" class="admin-alert success">{{ notice }}</p>

    <section
      v-if="!authRequired"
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
        <select v-model="statusFilter" @change="applyFilters">
          <option value="">全部状态</option>
          <option value="PROPOSED">待确认推荐映射</option>
          <option value="UNRESOLVED">待补充证据</option>
          <option value="DEFERRED">已暂缓</option>
          <option value="STALE">依赖已变化</option>
          <option value="AUTO_VERIFIED">已核验通过</option>
          <option value="CONFIRMED_NOT_OFFERED">本范围未投放</option>
        </select>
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

    <section v-if="!authRequired" class="admin-panel">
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
        </div>

        <p class="major-class-evidence">{{ item.evidence_summary }}</p>
        <div v-if="item.member_major_names.length" class="major-name-chips">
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
    <OperationErrorDialog
      :error="operationError"
      @close="clearOperationError"
    />
  </main>
</template>
