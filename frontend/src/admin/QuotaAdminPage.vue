<script setup lang="ts">
import { computed, onMounted, ref } from "vue";

import {
  getAdminPlatformBudget,
  getAdminRuntimeControl,
  getAdminSession,
  grantAdminAccountQuota,
  listAdminAccountQuotas,
  updateAdminRuntimeControl,
  type AdminAccountQuota,
  type AdminPlatformBudget,
  type AdminRuntimeControl,
} from "../api/gateway";
import type { AdminSession } from "../api/types";
import AdminHeader from "./AdminHeader.vue";

const session = ref<AdminSession>({ roles: [] });
const accounts = ref<AdminAccountQuota[]>([]);
const query = ref("");
const selected = ref<AdminAccountQuota | null>(null);
const amountMicroUSD = ref<number | null>(300000);
const reason = ref("");
const expiresAt = ref("");
const platform = ref<AdminPlatformBudget | null>(null);
const control = ref<AdminRuntimeControl | null>(null);
const controlReason = ref("");
const busy = ref(false);
const notice = ref("");
const error = ref("");
const authRequired = ref(false);

const canManage = computed(() =>
  session.value.roles.includes("DATA_GOVERNANCE"),
);

onMounted(() => {
  void loadPage();
});

function newKey(prefix: string): string {
  return `${prefix}:${crypto.randomUUID()}`;
}

function formatUSD(micro: number): string {
  return `$${(micro / 1_000_000).toFixed(4)}`;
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
      }),
      getAdminRuntimeControl().then((value) => {
        control.value = value;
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

function selectAccount(account: AdminAccountQuota): void {
  selected.value = account;
  amountMicroUSD.value = 300000;
  reason.value = "";
  expiresAt.value = "";
  notice.value = "";
  error.value = "";
}

async function submitGrant(): Promise<void> {
  if (!selected.value) return;
  const amount = Number(amountMicroUSD.value);
  if (!Number.isInteger(amount) || amount <= 0) {
    error.value = "增额必须是正整数（USD_MICRO）。";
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
      amountMicroUsd: amount,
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
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : "增额失败";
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
          查看用户账号额度、执行审计增额，并控制全站日预算与模型调用紧急停止。
        </p>
      </div>
    </section>

    <p v-if="authRequired" class="admin-alert error">
      需要具备数据治理权限的员工登录。
      <a href="/admin/login.html">员工登录</a>
    </p>
    <p v-if="notice" class="admin-alert success">{{ notice }}</p>
    <p v-if="error" class="admin-alert error">{{ error }}</p>

    <template v-if="!authRequired">
      <section v-if="platform" class="admin-panel">
        <h2>全站日预算</h2>
        <p>
          周期：{{ platform.period_start }} 至 {{ platform.period_end }}（{{
            platform.timezone
          }}）
        </p>
        <p>
          已结算 {{ formatUSD(platform.settled_micro_usd) }} · 已预留
          {{ formatUSD(platform.reserved_micro_usd) }} · 剩余
          {{ formatUSD(platform.remaining_micro_usd) }} · 状态
          {{ platform.unlimited_local ? "本地不限额" : platform.status }}
        </p>
      </section>

      <section v-if="control" class="admin-panel quota-runtime-control">
        <h2>模型调用紧急停止</h2>
        <p>
          当前状态：
          <strong>
            {{ control.stop_new_model_calls ? "已停止新模型调用" : "正常允许" }}
          </strong>
        </p>
        <label>
          操作原因
          <input
            v-model="controlReason"
            type="text"
            placeholder="例如：供应商账单异常"
          />
        </label>
        <button
          class="primary-button"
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
      </section>

      <section class="admin-panel quota-account-search">
        <h2>用户账号额度</h2>
        <div class="quota-search-row">
          <input
            v-model="query"
            type="search"
            placeholder="输入用户名或昵称搜索"
            @keydown.enter="searchAccounts"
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
        <table>
          <thead>
            <tr>
              <th>账号</th>
              <th>可用</th>
              <th>已结算</th>
              <th>状态</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="account in accounts" :key="account.account_id">
              <td>
                {{ account.nickname || account.username || account.account_id }}
                <small>{{ account.username || account.account_id }}</small>
              </td>
              <td>{{ formatUSD(account.available_micro_usd) }}</td>
              <td>{{ formatUSD(account.settled_micro_usd) }}</td>
              <td>{{ account.status }}</td>
              <td>
                <button
                  class="secondary-button"
                  type="button"
                  @click="selectAccount(account)"
                >
                  增额
                </button>
              </td>
            </tr>
          </tbody>
        </table>
      </section>

      <section v-if="selected" class="admin-panel quota-grant-panel">
        <h2>为 {{ selected.nickname || selected.username || selected.account_id }} 增额</h2>
        <label>
          额度（USD_MICRO）
          <input v-model.number="amountMicroUSD" type="number" min="1" />
        </label>
        <label>
          原因
          <input v-model="reason" type="text" placeholder="填写增额原因" />
        </label>
        <label>
          可选有效期
          <input v-model="expiresAt" type="datetime-local" />
        </label>
        <button
          class="primary-button"
          type="button"
          :disabled="busy"
          @click="submitGrant"
        >
          {{ busy ? "提交中…" : "确认增额" }}
        </button>
      </section>
    </template>
  </main>
</template>
