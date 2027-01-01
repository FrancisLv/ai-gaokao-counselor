<script setup lang="ts">
import { computed, onMounted, ref } from "vue";

import {
  getAdminPlatformBudget,
  getAdminRuntimeControl,
  getAdminSession,
  grantAdminAccountQuota,
  listAdminAccountGrants,
  listAdminAccountQuotas,
  listAdminPlatformBudgetLimitAudits,
  listAdminProviderCircuits,
  listAdminRuntimeControlAudits,
  updateAdminPlatformBudgetLimit,
  updateAdminRuntimeControl,
  type AdminAccountQuota,
  type AdminPlatformBudget,
  type AdminPlatformBudgetLimitAudit,
  type AdminPrincipalBudgetGrant,
  type AdminProviderCircuit,
  type AdminRuntimeControl,
  type AdminRuntimeControlAudit,
} from "../api/gateway";
import type { AdminSession } from "../api/types";
import {
  formatCNYInput,
  formatCNYMicroAmount,
  parseCNYInputToMicro,
} from "../account/quotaFormatting";
import AdminHeader from "./AdminHeader.vue";

const session = ref<AdminSession>({ roles: [] });
const accounts = ref<AdminAccountQuota[]>([]);
const query = ref("");
const selected = ref<AdminAccountQuota | null>(null);
const amountCNY = ref("3.00");
const reason = ref("");
const expiresAt = ref("");
const platform = ref<AdminPlatformBudget | null>(null);
const platformLimitCNY = ref("10.00");
const platformLimitReason = ref("");
const platformAudits = ref<AdminPlatformBudgetLimitAudit[]>([]);
const control = ref<AdminRuntimeControl | null>(null);
const controlReason = ref("");
const runtimeAudits = ref<AdminRuntimeControlAudit[]>([]);
const circuits = ref<AdminProviderCircuit[]>([]);
const grants = ref<AdminPrincipalBudgetGrant[]>([]);
const busy = ref(false);
const notice = ref("");
const error = ref("");
const authRequired = ref(false);

const canManage = computed(() =>
  session.value.roles.includes("DATA_GOVERNANCE"),
);
const minimumExpiryLocal = computed(() =>
  localDateTimeInputValue(new Date()),
);
const amountPreview = computed(() => {
  const amount = parseCNYInputToMicro(amountCNY.value);
  return amount !== null && amount > 0
    ? formatCNYMicroAmount(amount)
    : "—";
});
const platformLimitPreview = computed(() => {
  const amount = parseCNYInputToMicro(platformLimitCNY.value);
  return amount !== null && amount > 0
    ? formatCNYMicroAmount(amount)
    : "—";
});
const budgetUsagePercent = computed(() => {
  if (
    !platform.value ||
    platform.value.unlimited_local ||
    platform.value.limit_micro_cny <= 0
  ) {
    return 0;
  }
  const used =
    platform.value.settled_micro_cny + platform.value.reserved_micro_cny;
  return Math.min(
    100,
    Math.max(
      0,
      Math.round((used * 100) / platform.value.limit_micro_cny),
    ),
  );
});
const selectedAccountName = computed(
  () =>
    selected.value?.nickname ||
    selected.value?.username ||
    selected.value?.account_id ||
    "",
);
const platformTimeZoneLabel = computed(() => {
  const timeZone = platform.value?.timezone;
  if (!timeZone) return "";
  return timeZone === "Asia/Shanghai"
    ? "北京时间（Asia/Shanghai）"
    : timeZone;
});

onMounted(() => {
  void loadPage();
});

function newKey(prefix: string): string {
  return `${prefix}:${crypto.randomUUID()}`;
}

function formatCNY(micro: number): string {
  return formatCNYMicroAmount(micro);
}

function shortIdentifier(value?: string): string {
  if (!value) return "—";
  return value.length > 12 ? `${value.slice(0, 8)}…` : value;
}

function localDateTimeInputValue(date: Date): string {
  const local = new Date(
    date.getTime() - date.getTimezoneOffset() * 60_000,
  );
  return local.toISOString().slice(0, 16);
}

function formatDateTime(value?: string, timeZone?: string): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  try {
    return new Intl.DateTimeFormat("zh-CN", {
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
      ...(timeZone ? { timeZone } : {}),
    }).format(date);
  } catch {
    return date.toLocaleString("zh-CN", { hour12: false });
  }
}

function platformStatusLabel(value: AdminPlatformBudget): string {
  if (value.unlimited_local) return "本地不限额";
  return (
    {
      ACTIVE: "运行正常",
      HARD_LIMIT_REACHED: "已达日上限",
      BUDGET_OVERRUN: "预算超支",
    }[value.status] ?? value.status
  );
}

function platformStatusTone(value: AdminPlatformBudget): string {
  if (value.unlimited_local) return "neutral";
  return (
    {
      ACTIVE: "success",
      HARD_LIMIT_REACHED: "warning",
      BUDGET_OVERRUN: "danger",
    }[value.status] ?? "neutral"
  );
}

function accountStatusLabel(status: string): string {
  return (
    {
      ACTIVE: "正常",
      BUDGET_OVERRUN: "预算超支",
    }[status] ?? status
  );
}

function accountStatusTone(status: string): string {
  return status === "BUDGET_OVERRUN" ? "danger" : "success";
}

function circuitStatusLabel(status: string): string {
  return (
    {
      CLOSED: "正常",
      OPEN: "已熔断",
      HALF_OPEN: "半开探测",
      UNAVAILABLE: "状态不可用",
      DISABLED: "未启用",
    }[status] ?? status
  );
}

function circuitStatusTone(status: string): string {
  switch (status) {
    case "CLOSED":
      return "success";
    case "HALF_OPEN":
      return "warning";
    case "OPEN":
    case "UNAVAILABLE":
      return "danger";
    default:
      return "neutral";
  }
}

function grantSourceLabel(source: string): string {
  return (
    {
      INITIAL_FREE: "初始免费额度",
      ADMIN_GRANT: "管理员增额",
    }[source] ?? source
  );
}

async function loadPage(): Promise<void> {
  busy.value = true;
  error.value = "";
  try {
    session.value = await getAdminSession();
    if (!canManage.value) {
      authRequired.value = true;
      return;
    }
    await Promise.all([
      searchAccounts(),
      getAdminPlatformBudget().then((value) => {
        platform.value = value;
        platformLimitCNY.value = formatCNYInput(
          value.limit_micro_cny,
        );
      }),
      listAdminPlatformBudgetLimitAudits().then((result) => {
        platformAudits.value = result.items;
      }),
      getAdminRuntimeControl().then((value) => {
        control.value = value;
      }),
      listAdminRuntimeControlAudits().then((result) => {
        runtimeAudits.value = result.items;
      }),
      listAdminProviderCircuits().then((result) => {
        circuits.value = result.items;
      }),
    ]);
  } catch (cause) {
    authRequired.value = true;
    error.value = cause instanceof Error ? cause.message : "加载额度管理失败";
  } finally {
    busy.value = false;
  }
}

async function searchAccounts(): Promise<void> {
  const result = await listAdminAccountQuotas(query.value);
  accounts.value = result.items;
}

async function loadAccountGrants(accountID: string): Promise<void> {
  grants.value = (await listAdminAccountGrants(accountID)).items;
}

async function selectAccount(account: AdminAccountQuota): Promise<void> {
  selected.value = account;
  amountCNY.value = "3.00";
  reason.value = "";
  expiresAt.value = "";
  notice.value = "";
  error.value = "";
  grants.value = [];
  try {
    await loadAccountGrants(account.account_id);
  } catch (cause) {
    error.value =
      cause instanceof Error ? cause.message : "加载增额流水失败";
  }
}

function clearSelectedAccount(): void {
  selected.value = null;
  reason.value = "";
  expiresAt.value = "";
  grants.value = [];
}

async function submitGrant(): Promise<void> {
  if (!selected.value) return;
  const amount = parseCNYInputToMicro(amountCNY.value);
  if (amount === null || amount <= 0) {
    error.value = "增额金额必须大于 0，最多支持 6 位小数。";
    return;
  }
  if (!reason.value.trim()) {
    error.value = "请填写增额原因。";
    return;
  }
  busy.value = true;
  error.value = "";
  notice.value = "";
  try {
    await grantAdminAccountQuota(selected.value.account_id, {
      amountMicroCny: amount,
      reason: reason.value.trim(),
      idempotencyKey: newKey("admin-quota-grant"),
      expiresAt: expiresAt.value
        ? new Date(expiresAt.value).toISOString()
        : undefined,
    });
    notice.value = "额度已增加并写入审计流水。";
    await searchAccounts();
    selected.value =
      accounts.value.find(
        (item) => item.account_id === selected.value?.account_id,
      ) ?? null;
    if (selected.value) {
      await loadAccountGrants(selected.value.account_id);
    }
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : "增额失败";
  } finally {
    busy.value = false;
  }
}

async function submitPlatformLimit(): Promise<void> {
  if (!platform.value || platform.value.unlimited_local) return;
  const limit = parseCNYInputToMicro(platformLimitCNY.value);
  if (limit === null || limit <= 0) {
    error.value = "全站日预算上限必须大于 0，最多支持 6 位小数。";
    return;
  }
  if (!platformLimitReason.value.trim()) {
    error.value = "请填写调整全站日预算上限的原因。";
    return;
  }
  busy.value = true;
  error.value = "";
  notice.value = "";
  try {
    platform.value = await updateAdminPlatformBudgetLimit({
      limitMicroCny: limit,
      reason: platformLimitReason.value.trim(),
      idempotencyKey: newKey("platform-budget-limit"),
    });
    platformLimitCNY.value = formatCNYInput(
      platform.value.limit_micro_cny,
    );
    platformLimitReason.value = "";
    platformAudits.value = (
      await listAdminPlatformBudgetLimitAudits()
    ).items;
    notice.value = "全站日预算上限已更新并写入审计流水。";
  } catch (cause) {
    error.value =
      cause instanceof Error ? cause.message : "更新全站预算上限失败";
  } finally {
    busy.value = false;
  }
}

async function changeRuntimeControl(): Promise<void> {
  if (!control.value) return;
  if (!controlReason.value.trim()) {
    error.value = "请填写修改运行时控制的原因。";
    return;
  }
  busy.value = true;
  error.value = "";
  notice.value = "";
  try {
    control.value = await updateAdminRuntimeControl({
      stopNewModelCalls: !control.value.stop_new_model_calls,
      reason: controlReason.value.trim(),
      idempotencyKey: newKey("runtime-control"),
    });
    controlReason.value = "";
    notice.value = control.value.stop_new_model_calls
      ? "已停止新的模型调用；查询、取消和在途结算不受影响。"
      : "已恢复新的模型调用。";
    platform.value = await getAdminPlatformBudget();
    runtimeAudits.value = (
      await listAdminRuntimeControlAudits()
    ).items;
  } catch (cause) {
    error.value =
      cause instanceof Error ? cause.message : "修改运行时控制失败";
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <main class="admin-shell quota-admin-shell">
    <AdminHeader :session="session" active="quota" />

    <section class="admin-page-heading">
      <div>
        <span class="admin-page-kicker">费用与运行时控制</span>
        <h1>额度管理</h1>
        <p>
          查看用户账号额度与熔断状态，执行审计增额、全站预算和模型调用控制。
        </p>
      </div>
      <div class="quota-heading-note">
        <span aria-hidden="true"></span>
        查询、增额、上限调整与停机操作均保留审计记录
      </div>
    </section>

    <p v-if="authRequired" class="admin-alert error">
      需要具备数据治理权限的员工登录。
      <a href="/admin/login.html">员工登录</a>
    </p>
    <p v-if="notice" class="admin-alert success">{{ notice }}</p>
    <p v-if="error" class="admin-alert error">{{ error }}</p>

    <template v-if="!authRequired">
      <section v-if="platform" class="admin-panel quota-platform-panel">
        <header class="quota-panel-header">
          <div>
            <span class="admin-section-kicker">全局费用保险丝</span>
            <h2>全站日预算</h2>
            <p class="quota-panel-description">
              按自然日限制全部用户共享的模型供应商费用。
            </p>
          </div>
          <span
            class="quota-status-pill"
            :data-tone="platformStatusTone(platform)"
          >
            {{ platformStatusLabel(platform) }}
          </span>
        </header>

        <div class="quota-budget-hero">
          <article class="quota-budget-remaining">
            <span>今日剩余额度</span>
            <strong>
              {{
                platform.unlimited_local
                  ? "不限额"
                  : formatCNY(platform.remaining_micro_cny)
              }}
            </strong>
            <small v-if="!platform.unlimited_local">
              日预算已使用 {{ budgetUsagePercent }}%
            </small>
            <small v-else>当前本地环境未启用全站日预算上限</small>
          </article>

          <dl class="quota-budget-stats">
            <div>
              <dt>日预算上限</dt>
              <dd>
                {{
                  platform.unlimited_local
                    ? "不限额"
                    : formatCNY(platform.limit_micro_cny)
                }}
              </dd>
            </div>
            <div>
              <dt>已结算</dt>
              <dd>{{ formatCNY(platform.settled_micro_cny) }}</dd>
            </div>
            <div>
              <dt>进行中预占</dt>
              <dd>{{ formatCNY(platform.reserved_micro_cny) }}</dd>
            </div>
          </dl>
        </div>

        <div
          v-if="!platform.unlimited_local"
          class="quota-budget-progress"
          role="progressbar"
          aria-label="全站日预算使用率"
          aria-valuemin="0"
          aria-valuemax="100"
          :aria-valuenow="budgetUsagePercent"
        >
          <span :style="{ width: `${budgetUsagePercent}%` }"></span>
        </div>

        <div class="quota-period-strip">
          <span class="quota-period-label">计费周期</span>
          <div>
            <strong>
              {{ formatDateTime(platform.period_start, platform.timezone) }}
            </strong>
            <span>至</span>
            <strong>
              {{ formatDateTime(platform.period_end, platform.timezone) }}
            </strong>
          </div>
          <small>{{ platformTimeZoneLabel }}</small>
        </div>

        <div
          v-if="!platform.unlimited_local"
          class="quota-limit-editor"
        >
          <div>
            <h3>调整日预算上限</h3>
            <p>
              新上限立即作用于当前周期；已受理的在途调用不会被取消。
            </p>
          </div>
          <div class="quota-limit-form">
            <label class="quota-field">
              新上限
              <div class="quota-input-with-suffix">
                <input
                  v-model.trim="platformLimitCNY"
                  type="text"
                  inputmode="decimal"
                  autocomplete="off"
                  maxlength="20"
                  aria-label="全站日预算新上限"
                />
                <span>元</span>
              </div>
              <small>人民币金额，最多 6 位小数；折合 {{ platformLimitPreview }}。</small>
            </label>
            <label class="quota-field">
              调整原因
              <input
                v-model="platformLimitReason"
                type="text"
                maxlength="200"
                autocomplete="off"
                placeholder="例如：临时活动容量调整"
                aria-label="调整全站日预算上限的原因"
              />
              <small>操作人、前后值和原因会写入审计流水。</small>
            </label>
            <button
              class="primary-button"
              type="button"
              :disabled="busy"
              @click="submitPlatformLimit"
            >
              {{ busy ? "提交中…" : "更新上限" }}
            </button>
          </div>
        </div>

        <div class="quota-audit-section">
          <div class="quota-subheading">
            <h3>最近上限调整</h3>
            <span>{{ platformAudits.length }} 条</span>
          </div>
          <div v-if="platformAudits.length" class="quota-table-wrap">
            <table class="quota-account-table quota-audit-table">
              <thead>
                <tr>
                  <th>时间</th>
                  <th>调整</th>
                  <th>操作人</th>
                  <th>原因</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="audit in platformAudits" :key="audit.audit_id">
                  <td>{{ formatDateTime(audit.created_at) }}</td>
                  <td>
                    {{ formatCNY(audit.previous_limit_micro_cny) }}
                    <span aria-hidden="true">→</span>
                    {{ formatCNY(audit.new_limit_micro_cny) }}
                  </td>
                  <td :title="audit.actor_employee_id">
                    {{ shortIdentifier(audit.actor_employee_id) }}
                  </td>
                  <td>{{ audit.reason }}</td>
                </tr>
              </tbody>
            </table>
          </div>
          <div v-else class="quota-empty-state compact">
            尚无管理员调整全站日预算上限。
          </div>
        </div>
      </section>

      <section v-if="control" class="admin-panel quota-runtime-control">
        <header class="quota-panel-header">
          <div>
            <span class="admin-section-kicker">全站运行时闸门</span>
            <h2>模型调用紧急停止</h2>
            <p class="quota-panel-description">
              停止后不会再发起新的模型调用，查询、取消和在途结算不受影响。
            </p>
          </div>
          <span
            class="quota-status-pill"
            :data-tone="control.stop_new_model_calls ? 'danger' : 'success'"
          >
            {{
              control.stop_new_model_calls
                ? "已停止新模型调用"
                : "正常允许"
            }}
          </span>
        </header>

        <div class="quota-control-summary">
          <span>
            最近更新 {{ formatDateTime(control.updated_at) }}
          </span>
          <span v-if="control.reason">
            最近原因：{{ control.reason }}
          </span>
        </div>

        <div class="quota-control-form">
          <label class="quota-field">
            操作原因
            <input
              v-model="controlReason"
              type="text"
              maxlength="200"
              autocomplete="off"
              placeholder="例如：供应商账单异常"
              aria-label="修改运行时控制的原因"
            />
            <small>原因会进入审计记录，请简要说明操作目的。</small>
          </label>
          <button
            class="primary-button"
            :class="{
              'quota-stop-button': !control.stop_new_model_calls,
            }"
            type="button"
            :disabled="busy"
            @click="changeRuntimeControl"
          >
            {{
              control.stop_new_model_calls
                ? "恢复新模型调用"
                : "紧急停止新模型调用"
            }}
          </button>
        </div>

        <div class="quota-audit-section">
          <div class="quota-subheading">
            <h3>最近控制审计</h3>
            <span>{{ runtimeAudits.length }} 条</span>
          </div>
          <div v-if="runtimeAudits.length" class="quota-table-wrap">
            <table class="quota-account-table quota-audit-table">
              <thead>
                <tr>
                  <th>时间</th>
                  <th>操作</th>
                  <th>操作人</th>
                  <th>原因</th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="audit in runtimeAudits"
                  :key="audit.audit_id"
                >
                  <td>{{ formatDateTime(audit.created_at) }}</td>
                  <td>
                    <span
                      class="quota-status-pill"
                      :data-tone="
                        audit.stop_new_model_calls ? 'danger' : 'success'
                      "
                    >
                      {{
                        audit.stop_new_model_calls
                          ? "停止新模型调用"
                          : "恢复新模型调用"
                      }}
                    </span>
                  </td>
                  <td :title="audit.actor_employee_id">
                    {{ shortIdentifier(audit.actor_employee_id) }}
                  </td>
                  <td>{{ audit.reason }}</td>
                </tr>
              </tbody>
            </table>
          </div>
          <div v-else class="quota-empty-state compact">
            尚无紧急停止开关操作记录。
          </div>
        </div>
      </section>

      <section class="admin-panel quota-circuit-panel">
        <header class="quota-panel-header">
          <div>
            <span class="admin-section-kicker">供应商健康状态</span>
            <h2>Provider 熔断状态</h2>
            <p class="quota-panel-description">
              展示当前已发布模型路由的共享熔断状态与最近恢复时间。
            </p>
          </div>
          <span class="quota-count-badge">
            {{ circuits.length }} 个模型
          </span>
        </header>
        <div v-if="circuits.length" class="quota-table-wrap">
          <table class="quota-account-table quota-audit-table">
            <thead>
              <tr>
                <th>Provider</th>
                <th>模型</th>
                <th>状态</th>
                <th class="numeric">失败计数</th>
                <th>熔断截止</th>
                <th>最近恢复</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="circuit in circuits"
                :key="`${circuit.provider}:${circuit.model_id}`"
              >
                <td>{{ circuit.provider }}</td>
                <td>{{ circuit.model_id }}</td>
                <td>
                  <span
                    class="quota-status-pill"
                    :data-tone="circuitStatusTone(circuit.state)"
                  >
                    {{ circuitStatusLabel(circuit.state) }}
                  </span>
                </td>
                <td class="numeric">{{ circuit.failure_count }}</td>
                <td>{{ formatDateTime(circuit.open_until) }}</td>
                <td>{{ formatDateTime(circuit.last_recovered_at) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <div v-else class="quota-empty-state">
          当前没有可展示的已发布模型路由。
        </div>
      </section>

      <section class="admin-panel quota-account-search">
        <header class="quota-panel-header">
          <div>
            <span class="admin-section-kicker">账号额度</span>
            <h2>用户账号额度</h2>
            <p class="quota-panel-description">
              搜索用户账号，查看可用、授予、预占、已结算和待对账额度。
            </p>
          </div>
          <span class="quota-count-badge">
            当前 {{ accounts.length }} 个账号
          </span>
        </header>

        <div class="quota-search-row">
          <input
            v-model="query"
            type="search"
            maxlength="80"
            autocomplete="off"
            placeholder="输入用户名或昵称搜索"
            aria-label="按用户名或昵称搜索账号"
            @keydown.enter.prevent="searchAccounts"
          />
          <button
            class="secondary-button"
            type="button"
            :disabled="busy"
            @click="searchAccounts"
          >
            搜索
          </button>
        </div>

        <div v-if="accounts.length" class="quota-table-wrap">
          <table class="quota-account-table">
            <thead>
              <tr>
                <th>账号</th>
                <th class="numeric">可用额度</th>
                <th class="numeric">授予总额</th>
                <th class="numeric">已预占</th>
                <th class="numeric">已结算</th>
                <th class="numeric">待对账</th>
                <th>状态</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="account in accounts" :key="account.account_id">
                <td>
                  <div class="quota-account-name">
                    <strong>
                      {{
                        account.nickname ||
                        account.username ||
                        account.account_id
                      }}
                    </strong>
                    <small>
                      {{ account.username || account.account_id }}
                    </small>
                  </div>
                </td>
                <td class="numeric">
                  {{ formatCNY(account.available_micro_cny) }}
                </td>
                <td class="numeric">
                  {{ formatCNY(account.eligible_granted_micro_cny) }}
                </td>
                <td class="numeric">
                  {{ formatCNY(account.reserved_micro_cny) }}
                </td>
                <td class="numeric">
                  {{ formatCNY(account.settled_micro_cny) }}
                </td>
                <td class="numeric">
                  {{ formatCNY(account.pending_reconciliation_micro_cny) }}
                </td>
                <td>
                  <span
                    class="quota-status-pill"
                    :data-tone="accountStatusTone(account.status)"
                  >
                    {{ accountStatusLabel(account.status) }}
                  </span>
                </td>
                <td>
                  <button
                    class="secondary-button quota-select-button"
                    type="button"
                    @click="selectAccount(account)"
                  >
                    增额
                  </button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <div v-else class="quota-empty-state">
          未找到符合条件的账号，请调整用户名或昵称后重新搜索。
        </div>
      </section>

      <section v-if="selected" class="admin-panel quota-grant-panel">
        <header class="quota-panel-header">
          <div>
            <span class="admin-section-kicker">审计增额</span>
            <h2>为{{ selectedAccountName }}增额</h2>
          </div>
          <button
            class="secondary-button quota-close-button"
            type="button"
            @click="clearSelectedAccount"
          >
            关闭
          </button>
        </header>

        <div class="quota-selected-summary">
          <div>
            <span>当前可用额度</span>
            <strong>{{ formatCNY(selected.available_micro_cny) }}</strong>
          </div>
          <div>
            <span>已授予总额</span>
            <strong>
              {{ formatCNY(selected.eligible_granted_micro_cny) }}
            </strong>
          </div>
          <div>
            <span>当前状态</span>
            <strong>{{ accountStatusLabel(selected.status) }}</strong>
          </div>
          <div>
            <span>待对账</span>
            <strong>
              {{ formatCNY(selected.pending_reconciliation_micro_cny) }}
            </strong>
          </div>
        </div>

        <div class="quota-grant-form">
          <label class="quota-field quota-amount-field">
            增额数量
            <div class="quota-input-with-suffix">
              <input
                v-model.trim="amountCNY"
                type="text"
                inputmode="decimal"
                autocomplete="off"
                maxlength="20"
                aria-label="增额数量"
              />
              <span>元</span>
            </div>
            <small>人民币金额，最多 6 位小数；折合 {{ amountPreview }}。</small>
          </label>
          <label class="quota-field quota-reason-field">
            增额原因
            <input
              v-model="reason"
              type="text"
              maxlength="200"
              autocomplete="off"
              placeholder="填写增额原因"
              aria-label="增额原因"
            />
            <small>原因会写入审计流水，请勿填写密码或其他敏感信息。</small>
          </label>
          <label class="quota-field quota-expiry-field">
            可选有效期
            <input
              v-model="expiresAt"
              type="datetime-local"
              :min="minimumExpiryLocal"
              aria-label="增额有效期"
            />
            <small>留空表示长期有效；未使用部分到期后不再可用。</small>
          </label>
          <div class="quota-form-actions">
            <button
              class="secondary-button"
              type="button"
              :disabled="busy"
              @click="clearSelectedAccount"
            >
              取消
            </button>
            <button
              class="primary-button"
              type="button"
              :disabled="busy"
              @click="submitGrant"
            >
              {{ busy ? "提交中…" : "确认增额" }}
            </button>
          </div>
        </div>

        <div class="quota-audit-section">
          <div class="quota-subheading">
            <h3>额度授予流水</h3>
            <span>{{ grants.length }} 条</span>
          </div>
          <div v-if="grants.length" class="quota-table-wrap">
            <table class="quota-account-table quota-audit-table">
              <thead>
                <tr>
                  <th>时间</th>
                  <th>来源</th>
                  <th class="numeric">金额</th>
                  <th>有效期</th>
                  <th>操作人</th>
                  <th>原因</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="grant in grants" :key="grant.grant_id">
                  <td>{{ formatDateTime(grant.created_at) }}</td>
                  <td>{{ grantSourceLabel(grant.source) }}</td>
                  <td class="numeric">
                    {{ formatCNY(grant.amount_micro_cny) }}
                  </td>
                  <td>
                    {{
                      grant.expires_at
                        ? formatDateTime(grant.expires_at)
                        : "长期有效"
                    }}
                  </td>
                  <td :title="grant.actor_employee_id">
                    {{ shortIdentifier(grant.actor_employee_id) }}
                  </td>
                  <td>{{ grant.reason || "—" }}</td>
                </tr>
              </tbody>
            </table>
          </div>
          <div v-else class="quota-empty-state compact">
            当前账号尚无额度授予流水。
          </div>
        </div>
      </section>
    </template>
  </main>
</template>
