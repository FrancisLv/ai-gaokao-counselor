<script setup lang="ts">
import { computed, onMounted, ref } from "vue";

import {
  GatewayError,
  changeEmployeePassword,
  getAdminSession,
  regenerateEmployeeRecoveryCodes,
  rotateEmployeeTOTP,
} from "../api/gateway";
import type { AdminSession } from "../api/types";
import OperationErrorDialog from "../components/OperationErrorDialog.vue";
import {
  loginHrefFor,
  useOperationErrorDialog,
} from "../components/operationError";
import AdminHeader from "./AdminHeader.vue";

const session = ref<AdminSession>({ roles: [] });
const busy = ref(false);
const formError = ref("");
const notice = ref("");
const currentPassword = ref("");
const totpCode = ref("");
const newPassword = ref("");
const newPasswordConfirm = ref("");
const recoveryCodes = ref<string[]>([]);
const rotatedTOTP = ref<{ secret: string; recoveryCodes: string[] } | null>(
  null,
);
const credentialsSaved = ref(false);
const mfaRequired = computed(() => session.value.mfaRequired ?? true);
const {
  operationError,
  showOperationError,
  clearOperationError,
} = useOperationErrorDialog({
  loginHref: loginHrefFor("admin"),
});

onMounted(load);

async function load(): Promise<void> {
  try {
    session.value = await getAdminSession();
  } catch (cause) {
    handle(cause, "加载员工账号失败");
  }
}

async function changePassword(): Promise<void> {
  formError.value = "";
  notice.value = "";
  if (newPassword.value !== newPasswordConfirm.value) {
    formError.value = "两次输入的新密码不一致。";
    return;
  }
  busy.value = true;
  try {
    await changeEmployeePassword({
      currentPassword: currentPassword.value,
      totpCode: mfaRequired.value ? totpCode.value.trim() : "",
      newPassword: newPassword.value,
    });
    location.assign("/admin/login.html");
  } catch (cause) {
    handle(cause, "修改员工密码失败");
  } finally {
    busy.value = false;
  }
}

async function regenerateRecoveryCodes(): Promise<void> {
  formError.value = "";
  notice.value = "";
  busy.value = true;
  try {
    recoveryCodes.value = await regenerateEmployeeRecoveryCodes({
      currentPassword: currentPassword.value,
      totpCode: totpCode.value.trim(),
    });
    notice.value = "新的恢复码已生成，旧恢复码全部作废。";
  } catch (cause) {
    handle(cause, "重新生成恢复码失败");
  } finally {
    busy.value = false;
  }
}

async function rotateTOTP(): Promise<void> {
  formError.value = "";
  notice.value = "";
  busy.value = true;
  try {
    const result = await rotateEmployeeTOTP({
      currentPassword: currentPassword.value,
      totpCode: totpCode.value.trim(),
    });
    rotatedTOTP.value = {
      secret: result.totpSecret,
      recoveryCodes: result.recoveryCodes,
    };
    credentialsSaved.value = false;
    notice.value = "动态口令已轮换，全部员工会话已撤销，请保存新凭据后重新登录。";
  } catch (cause) {
    handle(cause, "轮换动态口令失败");
  } finally {
    busy.value = false;
  }
}

function handle(cause: unknown, title: string): void {
  if (cause instanceof GatewayError && cause.status === 401) {
    showOperationError(cause, title);
    return;
  }
  showOperationError(cause, title);
}

function downloadRotatedTOTP(): void {
  if (!rotatedTOTP.value) return;
  const body = [
    "知愿管理后台员工凭据",
    `动态口令密钥：${rotatedTOTP.value.secret}`,
    "",
    ...rotatedTOTP.value.recoveryCodes,
  ].join("\n");
  const url = URL.createObjectURL(
    new Blob([body], { type: "text/plain;charset=utf-8" }),
  );
  const link = document.createElement("a");
  link.href = url;
  link.download = "知愿管理后台-新员工凭据.txt";
  link.click();
  URL.revokeObjectURL(url);
  credentialsSaved.value = true;
}

function goLogin(): void {
  location.assign("/admin/login.html");
}
</script>

<template>
  <main class="admin-shell">
    <AdminHeader
      active="account"
      :session="session"
    />

    <p v-if="notice" class="admin-alert success" role="status">{{ notice }}</p>

    <section class="admin-account-grid">
      <article class="admin-panel">
        <h2>{{ session.displayName || session.username || "内部员工" }}</h2>
        <p>{{ session.username }}</p>
        <p>员工账号与考生用户账号分属不同身份域。</p>
      </article>

      <form class="admin-panel admin-auth-form" @submit.prevent="changePassword">
        <h2>修改密码</h2>
        <label>
          当前密码
          <input v-model="currentPassword" type="password" required />
        </label>
        <label v-if="mfaRequired">
          当前动态口令
          <input
            v-model="totpCode"
            inputmode="numeric"
            autocomplete="one-time-code"
            pattern="[0-9]{6}"
            maxlength="6"
            required
          />
        </label>
        <label>
          新密码
          <input
            v-model="newPassword"
            type="password"
            autocomplete="new-password"
            minlength="12"
            maxlength="128"
            required
          />
        </label>
        <label>
          再次输入新密码
          <input
            v-model="newPasswordConfirm"
            type="password"
            autocomplete="new-password"
            minlength="12"
            maxlength="128"
            required
          />
        </label>
        <p v-if="formError" class="admin-field-error" role="alert">
          {{ formError }}
        </p>
        <button class="primary-button" type="submit" :disabled="busy">
          修改并撤销全部员工会话
        </button>
      </form>

      <article v-if="mfaRequired" class="admin-panel admin-auth-form">
        <h2>恢复码</h2>
        <p>重新生成后，旧恢复码全部作废。</p>
        <button
          class="secondary-button"
          type="button"
          :disabled="busy"
          @click="regenerateRecoveryCodes"
        >
          重新生成恢复码
        </button>
        <div v-if="recoveryCodes.length" class="admin-recovery-codes">
          <code v-for="code in recoveryCodes" :key="code">{{ code }}</code>
        </div>
      </article>

      <article v-if="mfaRequired" class="admin-panel admin-auth-form">
        <h2>轮换动态口令</h2>
        <p>轮换后全部员工会话失效，需要保存新凭据并重新登录。</p>
        <button
          class="secondary-button"
          type="button"
          :disabled="busy"
          @click="rotateTOTP"
        >
          生成新的动态口令
        </button>
        <template v-if="rotatedTOTP">
          <label>
            新动态口令密钥
            <input :value="rotatedTOTP.secret" readonly />
          </label>
          <div class="admin-recovery-codes">
            <code v-for="code in rotatedTOTP.recoveryCodes" :key="code">
              {{ code }}
            </code>
          </div>
          <button
            class="secondary-button"
            type="button"
            @click="downloadRotatedTOTP"
          >
            下载新凭据
          </button>
          <button
            class="primary-button"
            type="button"
            :disabled="!credentialsSaved"
            @click="goLogin"
          >
            已保存，重新登录
          </button>
        </template>
      </article>

      <article v-else class="admin-panel">
        <h2>本机演示模式</h2>
        <p>
          动态口令、恢复码和 TOTP 轮换已关闭。员工仍使用独立账号和角色权限，
          登录只需要密码。
        </p>
      </article>
    </section>
    <OperationErrorDialog
      :error="operationError"
      @close="clearOperationError"
    />
  </main>
</template>
