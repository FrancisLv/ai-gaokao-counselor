<script setup lang="ts">
import { computed, onMounted, ref } from "vue";

import {
  changePassword,
  deleteAccount,
  getAccount,
  getAccountQuota,
  getGlobalHealthPrerequisiteState,
  logoutAccount,
  regenerateRecoveryCodes,
  revokeSensitiveConsent,
  submitGlobalHealthPrerequisiteAnswer,
  updateAccount,
  updateExamContext,
} from "../api/gateway";
import type {
  Account,
  AccountQuotaView,
  GlobalHealthStateAnswer,
} from "../api/gateway";
import type { GlobalHealthPrerequisiteView } from "../api/types";
import GlobalHealthPolicyClauses from "../components/GlobalHealthPolicyClauses.vue";
import OperationErrorDialog from "../components/OperationErrorDialog.vue";
import {
  loginHrefFor,
  useOperationErrorDialog,
} from "../components/operationError";
import WorkspaceSidebar from "../components/WorkspaceSidebar.vue";

const FIRST_SUBJECTS = ["物理", "历史"];
const SECOND_SUBJECTS = ["化学", "生物", "政治", "地理"];
const FALLBACK_EXAM_YEARS = [2024, 2025, 2026, 2027, 2028, 2029, 2030];

const account = ref<Account | null>(null);
const quota = ref<AccountQuotaView | null>(null);
const nickname = ref("");
const examYear = ref<number | null>(null);
const availableExamYears = ref<number[]>([]);
const firstSubject = ref("");
const secondSubjects = ref<string[]>([]);
const examBusy = ref(false);
const examFeedback = ref("");
const examFeedbackError = ref(false);
const currentPassword = ref("");
const newPassword = ref("");
const recoveryCodes = ref<string[]>([]);
const deletionConfirmation = ref("");
const busy = ref(false);
const sensitiveBusy = ref(false);
const notice = ref("");
const recoveryValidationError = ref("");
const deletionValidationError = ref("");
const sensitiveFeedback = ref("");
const sensitiveFeedbackError = ref(false);
const globalHealth = ref<GlobalHealthPrerequisiteView | null>(null);
const globalHealthBusy = ref(false);
const globalHealthFeedback = ref("");
const globalHealthFeedbackError = ref(false);
const {
  operationError,
  showOperationError,
  clearOperationError,
} = useOperationErrorDialog({
  loginHref: loginHrefFor("user"),
});

onMounted(async () => {
  try {
    account.value = (await getAccount()).account;
    nickname.value = account.value.nickname;
    applyExamContext(account.value);
  } catch (cause) {
    showOperationError(cause, "加载账号信息失败");
  }
  try {
    globalHealth.value =
      await getGlobalHealthPrerequisiteState();
  } catch (cause) {
    globalHealthFeedbackError.value = true;
    globalHealthFeedback.value =
      cause instanceof Error
        ? `加载健康前置状态失败：${cause.message}`
        : "加载健康前置状态失败。";
  }
  try {
    quota.value = await getAccountQuota();
  } catch {
    quota.value = null;
  }
});

function applyExamContext(value: Account): void {
  const availableYears = (
    value.availableApplicationYears ?? []
  ).filter(
    (year) => Number.isInteger(year) && year >= 2000 && year <= 2100,
  );
  if (
    value.applicationYear &&
    value.applicationYear >= 2000 &&
    !availableYears.includes(value.applicationYear)
  ) {
    availableYears.push(value.applicationYear);
  }
  if (!availableYears.length) {
    availableYears.push(...FALLBACK_EXAM_YEARS);
  }
  availableExamYears.value = [...new Set(availableYears)].sort(
    (left, right) => left - right,
  );
  examYear.value =
    value.applicationYear && value.applicationYear > 0
      ? value.applicationYear
      : null;
  const subjects = value.subjects ?? [];
  firstSubject.value =
    subjects[0] === "物理" || subjects[0] === "历史"
      ? subjects[0]
      : "";
  secondSubjects.value = subjects
    .slice(1)
    .filter((subject) => SECOND_SUBJECTS.includes(subject));
}

function formatQuotaAmount(amount: string, currency: string): string {
  if (currency === "USD") {
    return `$${amount}`;
  }
  return `${amount} ${currency}`;
}

function toggleSecondSubject(subject: string): void {
  if (secondSubjects.value.includes(subject)) {
    secondSubjects.value = secondSubjects.value.filter(
      (item) => item !== subject,
    );
    return;
  }
  if (secondSubjects.value.length < 2) {
    secondSubjects.value = [...secondSubjects.value, subject];
  }
}

async function saveExamContext(): Promise<void> {
  examFeedback.value = "";
  examFeedbackError.value = false;
  if (
    !examYear.value ||
    examYear.value < 2000 ||
    examYear.value > 2100
  ) {
    examFeedback.value = "请填写有效的高考年份。";
    examFeedbackError.value = true;
    return;
  }
  if (!firstSubject.value || secondSubjects.value.length !== 2) {
    examFeedback.value =
      "请选择一门首选科目和两门不重复的再选科目。";
    examFeedbackError.value = true;
    return;
  }
  examBusy.value = true;
  try {
    account.value = (
      await updateExamContext(examYear.value, [
        firstSubject.value,
        ...secondSubjects.value,
      ])
    ).account;
    applyExamContext(account.value);
    examFeedback.value = "高考信息已保存，后续推荐和招生章程问答会统一使用。";
  } catch (cause) {
    showOperationError(cause, "保存高考信息失败");
  } finally {
    examBusy.value = false;
  }
}

const globalHealthPolicy = computed(
  () => globalHealth.value?.question?.policy ?? null,
);
const globalHealthStateLabel = computed(() => {
  switch (globalHealth.value?.state) {
    case "CONFIRMED_NONE":
      return "已确认：没有";
    case "STOPPED":
      return "已停止生成个性化推荐";
    default:
      return "尚未确认";
  }
});

async function saveNickname(): Promise<void> {
  notice.value = "";
  busy.value = true;
  try {
    account.value = (await updateAccount(nickname.value)).account;
    notice.value = "昵称已更新。";
  } catch (cause) {
    showOperationError(cause, "保存昵称失败");
  } finally {
    busy.value = false;
  }
}

async function savePassword(): Promise<void> {
  notice.value = "";
  busy.value = true;
  try {
    await changePassword(currentPassword.value, newPassword.value);
    currentPassword.value = "";
    newPassword.value = "";
    notice.value = "密码已修改，其他设备已退出。";
  } catch (cause) {
    showOperationError(cause, "修改密码失败");
  } finally {
    busy.value = false;
  }
}

async function logout(): Promise<void> {
  await logoutAccount().catch(() => undefined);
  location.assign("/login.html");
}

async function renewRecoveryCodes(): Promise<void> {
  recoveryValidationError.value = "";
  if (!currentPassword.value) {
    recoveryValidationError.value =
      "请先在上方“修改密码”区域输入当前密码。";
    return;
  }
  try {
    recoveryCodes.value = await regenerateRecoveryCodes(currentPassword.value);
    notice.value = "旧恢复码已作废，请立即保存新恢复码。";
  } catch (cause) {
    showOperationError(cause, "重新生成恢复码失败");
  }
}

async function removeAccount(): Promise<void> {
  deletionValidationError.value = "";
  if (!currentPassword.value || deletionConfirmation.value !== "删除账号") {
    deletionValidationError.value =
      "请输入当前密码，并完整键入“删除账号”。";
    return;
  }
  if (!confirm("账户删除不可恢复，确定继续吗？")) return;
  try {
    await deleteAccount(currentPassword.value, deletionConfirmation.value);
    location.assign("/login.html");
  } catch (cause) {
    showOperationError(cause, "删除账号失败");
  }
}

async function revokeSensitive(): Promise<void> {
  sensitiveFeedback.value = "";
  sensitiveFeedbackError.value = false;
  sensitiveBusy.value = true;
  try {
    const count = await revokeSensitiveConsent();
    sensitiveFeedback.value =
      count > 0
        ? `已撤销 ${count} 条敏感资格数据同意。`
        : "当前没有可撤销的敏感资格同意。";
  } catch (cause) {
    sensitiveFeedbackError.value = true;
    sensitiveFeedback.value =
      cause instanceof Error ? cause.message : String(cause);
  } finally {
    sensitiveBusy.value = false;
  }
}

async function updateGlobalHealth(
  answer: GlobalHealthStateAnswer,
): Promise<void> {
  globalHealthFeedback.value = "";
  globalHealthFeedbackError.value = false;
  globalHealthBusy.value = true;
  try {
    globalHealth.value =
      await submitGlobalHealthPrerequisiteAnswer(
        answer,
        `account-global-health-${crypto.randomUUID()}`,
      );
    globalHealthFeedback.value =
      answer === "NONE"
        ? "已将健康前置状态纠正为“没有”。后续可重新生成个性化推荐，历史内容也会恢复查看。"
        : answer === "CLEAR"
          ? "已清除健康前置状态。下次个性化推荐前会重新询问。"
          : "已记录停止推荐状态。个性化推荐暂不可用，历史内容也不会在当前用户端展示。";
  } catch (cause) {
    globalHealthFeedbackError.value = true;
    globalHealthFeedback.value =
      cause instanceof Error
        ? cause.message
        : "更新健康前置状态失败。";
  } finally {
    globalHealthBusy.value = false;
  }
}

</script>

<template>
  <main class="account-page">
    <WorkspaceSidebar
      active="account"
      note-title="账号边界"
      note-text="账号保存登录安全信息，以及用于推荐的高考年份和选科组合。分数与志愿偏好仍属于具体规划。"
      foot-text="敏感资格信息使用前单独征得同意
账号及私有规划数据可随时删除"
    />

    <section class="account-main">
      <header class="account-topbar">
        <div>
          <strong>账户与安全</strong>
          <small>管理密码、恢复码与个人数据</small>
        </div>
        <nav class="session-actions" aria-label="账户操作">
          <a class="session-badge" href="/">返回对话</a>
          <button class="session-badge account-signout" type="button" @click="logout">
            退出登录
          </button>
        </nav>
      </header>

      <div class="account-scroll">
        <section class="account-content">
          <header class="account-heading">
            <div>
              <span class="eyebrow">账户与安全</span>
              <h1>管理你的知愿账号</h1>
              <p>
                在这里维护账号安全，管理密码、恢复码与个人数据。
              </p>
            </div>
            <div v-if="account" class="account-identity">
              <span>{{ account.nickname || account.username }}</span>
              <small>当前登录 · {{ account.username }}</small>
            </div>
          </header>

          <p v-if="notice" class="form-notice" role="status">{{ notice }}</p>
          <p
            v-if="!globalHealth && globalHealthFeedback"
            class="form-error"
            role="alert"
          >
            {{ globalHealthFeedback }}
          </p>

          <div class="account-settings-grid">
            <article
              v-if="quota"
              class="settings-card account-card-wide"
              id="account-quota"
            >
              <div class="account-quota-heading">
                <h2>AI 服务额度</h2>
                <span
                  class="session-badge"
                  :data-state="quota.state"
                >
                  {{
                    quota.available
                      ? "额度可用"
                      : quota.state === "EXHAUSTED"
                        ? "额度已用完"
                        : "额度受限"
                  }}
                </span>
              </div>
              <p class="settings-description">{{ quota.message }}</p>
              <div
                class="account-quota-progress"
                role="progressbar"
                aria-label="AI 服务额度使用率"
                aria-valuemin="0"
                aria-valuemax="100"
                :aria-valuenow="quota.used_percent"
              >
                <span
                  :data-state="quota.state"
                  :style="{
                    width: `${Math.min(100, Math.max(0, quota.used_percent))}%`,
                  }"
                >
                </span>
              </div>
              <div class="account-quota-caption">
                <span>
                  已使用
                  {{ formatQuotaAmount(quota.used_amount, quota.currency) }}
                  /
                  {{ formatQuotaAmount(quota.total_amount, quota.currency) }}
                  （已使用 {{ quota.used_percent }}%）
                </span>
                <strong>
                  剩余
                  {{ formatQuotaAmount(quota.remaining_amount, quota.currency) }}
                </strong>
              </div>
            </article>

            <article v-if="account" class="settings-card">
              <h2>账号资料</h2>
              <p class="settings-description">用于识别当前登录账号，不会作为志愿画像的一部分。</p>
              <label>
                用户名
                <input :value="account.username" disabled />
              </label>
              <label>
                昵称
                <input v-model="nickname" maxlength="20" />
              </label>
              <button class="primary-button" :disabled="busy" @click="saveNickname">
                保存昵称
              </button>
            </article>

            <article
              id="exam-context"
              class="settings-card account-card-wide"
            >
              <h2>高考信息</h2>
              <p class="settings-description">
                用于生成志愿推荐和回答招生章程问题。未设置时无法生成新推荐；
                修改后以这里的信息为准。
              </p>
              <label>
                高考年份
                <select
                  v-model.number="examYear"
                  aria-label="高考年份"
                  class="exam-year-select"
                >
                  <option disabled :value="null">请选择高考年份</option>
                  <option
                    v-for="year in availableExamYears"
                    :key="year"
                    :value="year"
                  >
                    {{ year }} 年
                  </option>
                </select>
              </label>
              <div class="exam-subject-group">
                <span>首选科目</span>
                <div class="button-row">
                  <button
                    v-for="subject in FIRST_SUBJECTS"
                    :key="subject"
                    class="secondary-button"
                    :class="{ selected: firstSubject === subject }"
                    type="button"
                    @click="firstSubject = subject"
                  >
                    {{ subject }}
                  </button>
                </div>
              </div>
              <div class="exam-subject-group">
                <span>再选科目（选择 2 门）</span>
                <div class="button-row">
                  <button
                    v-for="subject in SECOND_SUBJECTS"
                    :key="subject"
                    class="secondary-button"
                    :class="{
                      selected: secondSubjects.includes(subject),
                    }"
                    type="button"
                    @click="toggleSecondSubject(subject)"
                  >
                    {{ subject }}
                  </button>
                </div>
              </div>
              <p
                v-if="examFeedback"
                :class="{ 'form-error': examFeedbackError }"
                :role="examFeedbackError ? 'alert' : 'status'"
              >
                {{ examFeedback }}
              </p>
              <button
                class="primary-button"
                :disabled="examBusy"
                type="button"
                @click="saveExamContext"
              >
                {{ examBusy ? "正在保存…" : "保存高考信息" }}
              </button>
            </article>

            <article class="settings-card">
              <h2>修改密码</h2>
              <p class="settings-description">修改后，其他设备上的登录会话会立即退出。</p>
              <label>
                当前密码
                <input
                  v-model="currentPassword"
                  type="password"
                  autocomplete="current-password"
                />
              </label>
              <label>
                新密码
                <input
                  v-model="newPassword"
                  type="password"
                  autocomplete="new-password"
                  minlength="12"
                />
              </label>
              <button class="secondary-button" :disabled="busy" @click="savePassword">
                修改密码
              </button>
            </article>

            <article class="settings-card">
              <h2>恢复码</h2>
              <p class="settings-description">
                忘记密码时，用恢复码重设密码；它不能用于日常登录。每个恢复码只能使用一次，仅在生成时展示。重新生成会立即作废旧恢复码；全部遗失后无法自助找回账号。
              </p>
              <button class="secondary-button" @click="renewRecoveryCodes">
                重新生成恢复码
              </button>
              <p
                v-if="recoveryValidationError"
                class="form-error"
                role="alert"
              >
                {{ recoveryValidationError }}
              </p>
              <pre v-if="recoveryCodes.length" class="recovery-code-grid">{{
                recoveryCodes.join("\n")
              }}</pre>
            </article>

            <article class="settings-card">
              <h2>敏感资格数据</h2>
              <p class="settings-description">
                色觉、体检、性别、户籍或学籍等信息只在相关专业确有资格要求时询问。撤销后将停止用于新规划，既有报告仍可查看。
              </p>
              <div class="button-row">
                <button
                  class="secondary-button"
                  type="button"
                  :disabled="sensitiveBusy"
                  @click="revokeSensitive"
                >
                  {{ sensitiveBusy ? "正在撤销…" : "撤销敏感资格同意" }}
                </button>
              </div>
              <p
                v-if="sensitiveFeedback"
                class="sensitive-consent-feedback"
                :class="{ error: sensitiveFeedbackError }"
                :role="sensitiveFeedbackError ? 'alert' : 'status'"
              >
                {{ sensitiveFeedback }}
              </p>
            </article>

            <article
              v-if="globalHealth"
              id="global-health"
              class="settings-card account-card-wide global-health-settings-card"
            >
              <h2>健康前置状态</h2>
              <p class="settings-description">
                这里只保存“没有”或“停止推荐”的粗粒度状态，
                不会保存病名、诊断、病历、治疗信息，也不会保存“有”或“不确定”的具体选择。
              </p>
              <div
                class="global-health-account-status"
                :data-state="globalHealth.state"
                role="status"
              >
                <span>当前状态</span>
                <strong>{{ globalHealthStateLabel }}</strong>
              </div>
              <p
                v-if="globalHealth.state === 'STOPPED'"
                class="global-health-account-alert"
              >
                当前不会生成个性化推荐，历史推荐报告和志愿表也会在用户端停止展示；
                后台审计数据不会被删除。确认不符合严重疾病范围后，可在此纠正为“没有”。
              </p>
              <p
                v-if="!globalHealth.policyAvailable"
                class="form-error"
                role="alert"
              >
                当前全国体检政策基线不可用，新个性化推荐会失败关闭。
                你仍可查看或清除已保存的粗粒度状态。
              </p>
              <section
                v-if="globalHealthPolicy"
                class="global-health-policy global-health-account-policy"
                aria-label="健康前置官方依据"
              >
                <strong>{{ globalHealthPolicy.policyTitle }}</strong>
                <small>
                  {{ globalHealthPolicy.documentNumber }}
                  <template v-if="globalHealthPolicy.revisionLabel">
                    · {{ globalHealthPolicy.revisionLabel }}
                  </template>
                </small>
                <p>{{ globalHealthPolicy.clauseHeading }}</p>
                <details>
                  <summary>查看严重疾病范围与例外说明</summary>
                  <GlobalHealthPolicyClauses
                    :clauses="globalHealthPolicy.clauses"
                  />
                </details>
                <a
                  v-if="globalHealthPolicy.officialUrl"
                  :href="globalHealthPolicy.officialUrl"
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  查看教育部政府门户网站原文
                </a>
              </section>
              <div class="button-row global-health-account-actions">
                <button
                  v-if="globalHealth.state !== 'CONFIRMED_NONE'"
                  class="primary-button"
                  type="button"
                  :disabled="globalHealthBusy"
                  @click="updateGlobalHealth('NONE')"
                >
                  {{
                    globalHealth.state === "UNCONFIRMED"
                      ? "确认没有"
                      : "纠正为“没有”"
                  }}
                </button>
                <button
                  v-if="globalHealth.state !== 'STOPPED'"
                  class="secondary-button"
                  type="button"
                  :disabled="globalHealthBusy"
                  @click="updateGlobalHealth('PRESENT')"
                >
                  我属于该范围
                </button>
                <button
                  v-if="globalHealth.state !== 'STOPPED'"
                  class="secondary-button"
                  type="button"
                  :disabled="globalHealthBusy"
                  @click="updateGlobalHealth('UNSURE')"
                >
                  暂不确定
                </button>
                <button
                  v-if="globalHealth.state !== 'UNCONFIRMED'"
                  class="secondary-button"
                  type="button"
                  :disabled="globalHealthBusy"
                  @click="updateGlobalHealth('CLEAR')"
                >
                  清除确认状态
                </button>
              </div>
              <p
                v-if="globalHealthFeedback"
                class="sensitive-consent-feedback"
                :class="{ error: globalHealthFeedbackError }"
                :role="globalHealthFeedbackError ? 'alert' : 'status'"
              >
                {{ globalHealthFeedback }}
              </p>
            </article>

            <article class="settings-card account-card-wide danger-zone">
              <h2>删除账号</h2>
              <p>
                删除后无法恢复。对话、画像、报告和志愿表都会被清理。连续 24
                个月未登录的账号也会按同一规则清理。
              </p>
              <label>
                键入“删除账号”确认
                <input v-model="deletionConfirmation" autocomplete="off" />
              </label>
              <p
                v-if="deletionValidationError"
                class="form-error"
                role="alert"
              >
                {{ deletionValidationError }}
              </p>
              <button class="secondary-button danger" @click="removeAccount">
                永久删除账号
              </button>
            </article>
          </div>
        </section>
      </div>
    </section>
    <OperationErrorDialog
      :error="operationError"
      @close="clearOperationError"
    />
  </main>
</template>

<style scoped>
.exam-subject-group {
  display: grid;
  gap: 8px;
  margin: 12px 0;
}

.exam-subject-group > span {
  color: #526173;
  font-size: 13px;
}

.secondary-button.selected {
  border-color: #2563eb;
  background: #dbeafe;
  color: #1d4ed8;
}
</style>
