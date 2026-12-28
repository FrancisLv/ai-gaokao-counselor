<script setup lang="ts">
import { computed, onMounted, ref } from "vue";

import {
  GatewayError,
  getAdminAuthMode,
  loginEmployee,
  setupEmployeeAccount,
} from "../api/gateway";
import OperationErrorDialog from "../components/OperationErrorDialog.vue";
import { useOperationErrorDialog } from "../components/operationError";

const params = new URLSearchParams(location.search);
const setupToken = ref(params.get("token") ?? "");
const isSetup = computed(() => setupToken.value.trim() !== "");
const returnTo = computed(() => {
  const value = params.get("return");
  return value?.startsWith("/admin/") && !value.startsWith("//")
    ? value
    : "/admin/charter-rule-review.html";
});

const username = ref("");
const password = ref("");
const passwordConfirm = ref("");
const totpCode = ref("");
const recoveryCode = ref("");
const useRecoveryCode = ref(false);
const mfaRequired = ref(true);
const authModeLoaded = ref(false);
const busy = ref(false);
const formError = ref("");
const setupResult = ref<{
  mfaRequired: boolean;
  totpSecret: string;
  totpUri: string;
  recoveryCodes: string[];
} | null>(null);
const setupSaved = ref(false);
const {
  operationError,
  showOperationError,
  clearOperationError,
} = useOperationErrorDialog({
  loginHref: "",
  sessionExpiry: false,
});

onMounted(async () => {
  try {
    mfaRequired.value = (await getAdminAuthMode()).mfaRequired;
  } catch {
    mfaRequired.value = true;
  } finally {
    authModeLoaded.value = true;
  }
});

async function submitLogin(): Promise<void> {
  formError.value = "";
  busy.value = true;
  try {
    await loginEmployee({
      username: username.value.trim(),
      password: password.value,
      totpCode: useRecoveryCode.value ? "" : totpCode.value.trim(),
      recoveryCode: useRecoveryCode.value
        ? recoveryCode.value.trim()
        : "",
    });
    location.assign(returnTo.value);
  } catch (cause) {
    showOperationError(cause, "登录管理后台失败", {
      humanize: employeeLoginError,
      sessionExpiry: false,
    });
  } finally {
    busy.value = false;
  }
}

async function submitSetup(): Promise<void> {
  formError.value = "";
  if (password.value !== passwordConfirm.value) {
    formError.value = "两次输入的密码不一致。";
    return;
  }
  busy.value = true;
  try {
    const result = await setupEmployeeAccount({
      setupToken: setupToken.value.trim(),
      password: password.value,
    });
    setupResult.value = {
      mfaRequired: result.mfaRequired,
      totpSecret: result.totpSecret,
      totpUri: result.totpUri,
      recoveryCodes: result.recoveryCodes,
    };
  } catch (cause) {
    showOperationError(cause, "设置员工账号失败", {
      humanize: employeeSetupError,
      sessionExpiry: false,
    });
  } finally {
    busy.value = false;
  }
}

function downloadSetupSecrets(): void {
  if (!setupResult.value) return;
  const body = [
    "知愿管理后台员工凭据",
    `动态口令密钥：${setupResult.value.totpSecret}`,
    "",
    "一次性恢复码：",
    ...setupResult.value.recoveryCodes,
    "",
    "动态口令密钥与恢复码只能由本人保存，不得提交到代码仓库或共享给其他员工。",
  ].join("\n");
  const url = URL.createObjectURL(
    new Blob([body], { type: "text/plain;charset=utf-8" }),
  );
  const link = document.createElement("a");
  link.href = url;
  link.download = "知愿管理后台-员工凭据.txt";
  link.click();
  URL.revokeObjectURL(url);
  setupSaved.value = true;
}

function continueAfterSetup(): void {
  if (setupResult.value?.mfaRequired && !setupSaved.value) return;
  location.assign(
    `/admin/login.html?return=${encodeURIComponent(returnTo.value)}`,
  );
}

function employeeLoginError(cause: unknown): string {
  if (cause instanceof GatewayError) {
    if (cause.status === 401) {
      return mfaRequired.value
        ? "账号、密码或动态口令不正确，请重新输入。"
        : "账号或密码不正确，请重新输入。";
    }
    if (cause.status === 429) {
      return "登录尝试过于频繁，请稍后再试。";
    }
    if (cause.status === 503) {
      return "管理后台认证服务暂时不可用，请联系运维人员。";
    }
    if (cause.status === 400 && cause.message.includes("FIELDS_REQUIRED")) {
      return "请输入员工用户名和密码。";
    }
  }
  if (cause instanceof TypeError) {
    return "无法连接管理后台服务，请确认服务已启动。";
  }
  return "登录失败，请稍后重试。";
}

function employeeSetupError(cause: unknown): string {
  if (cause instanceof GatewayError) {
    if (cause.message.includes("SETUP_INVALID")) {
      return "设置链接无效或已过期，请联系运维人员重新生成。";
    }
    if (cause.status === 503) {
      return "员工认证服务暂时不可用，请联系运维人员。";
    }
    if (cause.status === 400) {
      return cause.message.includes("PASSWORD_POLICY")
        ? "密码至少需要 12 个字符，请重新设置。"
        : "设置信息不正确，请检查后重试。";
    }
  }
  if (cause instanceof TypeError) {
    return "无法连接管理后台服务，请确认服务已启动。";
  }
  return "账号设置失败，请稍后重试。";
}
</script>

<template>
  <main class="admin-auth-page">
    <section class="admin-auth-card">
      <header class="admin-auth-heading">
        <span class="admin-auth-mark">愿</span>
        <div>
          <p>内部员工专用</p>
          <h1>{{ isSetup ? "设置员工账号" : "登录管理后台" }}</h1>
        </div>
      </header>

      <form
        v-if="!isSetup"
        class="admin-auth-form"
        @submit.prevent="submitLogin"
      >
        <label>
          员工用户名
          <input
            v-model="username"
            autocomplete="username"
            minlength="4"
            maxlength="32"
            required
          />
        </label>
        <label>
          密码
          <input
            v-model="password"
            type="password"
            autocomplete="current-password"
            minlength="12"
            maxlength="128"
            required
          />
        </label>
        <label v-if="authModeLoaded && mfaRequired && !useRecoveryCode">
          动态口令
          <input
            v-model="totpCode"
            inputmode="numeric"
            autocomplete="one-time-code"
            pattern="[0-9]{6}"
            maxlength="6"
            required
          />
        </label>
        <label v-else-if="authModeLoaded && mfaRequired && useRecoveryCode">
          一次性恢复码
          <input
            v-model="recoveryCode"
            autocomplete="one-time-code"
            required
          />
        </label>
        <button
          v-if="authModeLoaded && mfaRequired"
          class="secondary-button"
          type="button"
          @click="useRecoveryCode = !useRecoveryCode"
        >
          {{ useRecoveryCode ? "改用动态口令" : "动态口令不可用" }}
        </button>
        <p v-if="authModeLoaded && !mfaRequired" class="admin-auth-hint">
          当前为本机演示模式，只需员工密码即可登录。
        </p>
        <button
          class="primary-button"
          type="submit"
          :disabled="busy || !authModeLoaded"
        >
          {{ busy ? "正在登录…" : "进入管理后台" }}
        </button>
      </form>

      <form
        v-else-if="!setupResult"
        class="admin-auth-form"
        @submit.prevent="submitSetup"
      >
        <p class="admin-auth-hint">
          {{
            mfaRequired
              ? "设置凭据由受信运维人员签发。完成后请立即绑定动态口令并保存恢复码。"
              : "设置凭据由受信运维人员签发。当前为本机演示模式，只需设置员工密码。"
          }}
        </p>
        <label>
          一次性设置凭据
          <input v-model="setupToken" required />
        </label>
        <label>
          设置密码
          <input
            v-model="password"
            type="password"
            autocomplete="new-password"
            minlength="12"
            maxlength="128"
            required
          />
        </label>
        <label>
          再次输入密码
          <input
            v-model="passwordConfirm"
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
          {{
            busy
              ? "正在设置…"
              : mfaRequired
                ? "设置并绑定动态口令"
                : "设置员工密码"
          }}
        </button>
      </form>

      <section
        v-else-if="!setupResult.mfaRequired"
        class="admin-setup-result"
      >
        <h2>员工密码已设置</h2>
        <p>当前为本机演示模式，未启用动态口令。现在可以使用新密码登录。</p>
        <button class="primary-button" type="button" @click="continueAfterSetup">
          去登录
        </button>
      </section>

      <section v-else class="admin-setup-result">
        <h2>立即保存登录凭据</h2>
        <p>
          将动态口令密钥添加进认证器。下面的恢复码每条只能使用一次，之后不能再次查看。
        </p>
        <label>
          动态口令密钥
          <input :value="setupResult.totpSecret" readonly />
        </label>
        <div class="admin-recovery-codes">
          <code
            v-for="code in setupResult.recoveryCodes"
            :key="code"
            >{{ code }}</code
          >
        </div>
        <button class="secondary-button" type="button" @click="downloadSetupSecrets">
          下载凭据文件
        </button>
        <label class="admin-checkbox">
          <input v-model="setupSaved" type="checkbox" />
          我已保存动态口令密钥和全部恢复码
        </label>
        <button
          class="primary-button"
          type="button"
          :disabled="!setupSaved"
          @click="continueAfterSetup"
        >
          已保存，去登录
        </button>
      </section>

      <footer class="admin-auth-footer">
        <a href="/">返回用户端</a>
        <small>管理后台仅限内部员工访问</small>
      </footer>
    </section>
    <OperationErrorDialog
      :error="operationError"
      @close="clearOperationError"
    />
  </main>
</template>
