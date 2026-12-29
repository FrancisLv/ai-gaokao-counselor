<script setup lang="ts">
import { computed, nextTick, ref, watch } from "vue";

import type {
  FormalReportSection,
  ProfileFieldView,
  PolicyAnswerAction,
  ReportExplanationAction,
} from "./api/types";
import GlobalHealthPolicyClauses from "./components/GlobalHealthPolicyClauses.vue";
import EligibilityResultCard from "./components/EligibilityResultCard.vue";
import ReportCard from "./components/ReportCard.vue";
import ReportExplanationCard from "./components/ReportExplanationCard.vue";
import PolicyAnswerCard from "./components/PolicyAnswerCard.vue";
import HistoricalScope from "./components/HistoricalScope.vue";
import ProfileIntakeForm from "./components/ProfileIntakeForm.vue";
import WorkspaceSidebar from "./components/WorkspaceSidebar.vue";
import { useConversation } from "./composables/useConversation";

const chat = useConversation();
const threadScroll = ref<HTMLDivElement | null>(null);
const composerInput = ref<HTMLTextAreaElement | null>(null);
let stickToBottom = true;
const cityOptions = ["长沙", "武汉", "广州", "不限城市"];
const majorOptions = [
  "物理学",
  "物理学类",
  "应用物理学",
  "核物理",
  "材料物理",
  "地球物理学",
  "工程物理",
  "计算机科学与技术",
  "电子信息工程",
  "自动化",
  "还没想好",
];
const riskOptions = ["均衡", "偏冲刺", "偏稳妥"];

const isWelcome = computed(() => chat.stage === "welcome");
const hasReport = computed(() => Boolean(chat.reportRun?.formalResult));
const isPolicyMode = computed(() => Boolean(chat.policyMode));
const showComposer = computed(
  () =>
    !["welcome", "preferences", "region", "running", "unsupported-year"].includes(
      chat.stage,
    ) &&
    !["backfill", "global-health", "blocked"].includes(chat.stage) &&
    (chat.stage !== "confirm" || chat.canAnswerIntake) &&
    !chat.intakeFormVisible &&
    (chat.stage !== "failed" ||
      hasReport.value ||
      isPolicyMode.value),
);
const reportSections = computed(
  () => chat.reportRun?.formalResult?.report.sections ?? [],
);
const globalHealthQuestion = computed(
  () =>
    chat.currentInterrupt?.globalHealthPrerequisite?.question ??
    chat.globalHealthPrerequisite?.question ??
    null,
);
const globalHealthPolicy = computed(
  () => globalHealthQuestion.value?.policy ?? null,
);
const globalHealthHistoryBlocked = computed(
  () =>
    Boolean(chat.run?.personalizedContentBlocked) &&
    chat.run?.state === "SUCCEEDED",
);

watch(
  () => chat.currentInterrupt?.interruptId,
  async (next, previous) => {
    if (
      !next ||
      next === previous ||
      chat.stage !== "intake" ||
      chat.intakeFormVisible
    ) {
      return;
    }
    await nextTick();
    composerInput.value?.focus();
  },
  { flush: "post" },
);
const candidateSections = computed(() =>
  reportSections.value
    .filter((section) => section.sectionKey.startsWith("candidate:"))
    .map(parseCandidateSection)
    .sort((left, right) => left.sectionKey.localeCompare(right.sectionKey)),
);
const candidateTierGroups = computed(() =>
  (
    [
      { tier: "冲", label: "冲刺", className: "rush" },
      { tier: "稳", label: "稳妥", className: "stable" },
      { tier: "保", label: "保底", className: "safe" },
    ] as const
  ).map(({ tier, label, className }) => {
    const schools = candidateSections.value
      .filter((candidate) => candidate.tier === tier)
      .sort(
        (left, right) =>
          left.probabilityValue - right.probabilityValue ||
          left.sectionKey.localeCompare(right.sectionKey),
      );
    return {
      tier,
      label,
      className,
      total: schools.length,
      schools: schools.slice(0, 2),
    };
  }),
);
const formalVersions = computed(() =>
  chat.sessionRuns
    .filter(
      (run) =>
        run.resultKind === "V1_FORMAL" &&
        run.state === "SUCCEEDED" &&
        run.resultVersion,
    )
    .slice()
    .reverse(),
);
const reportMessageId = computed(() => {
  const messages = chat.messages;
  const reportRunId = chat.reportRun?.runId;
  return (
    [...messages]
      .reverse()
      .find(
        (message) =>
          message.kind === "RESULT" &&
          !message.eligibilityResult &&
          (!reportRunId || message.runId === reportRunId),
      ) ??
    [...messages]
      .reverse()
      .find(
        (message) =>
          message.kind === "RESULT" &&
          !message.eligibilityResult,
      )
  )?.id ?? "";
});
const reportInitialFollowups = computed(() => {
  const messages = chat.messages;
  const byId = reportMessageId.value
    ? messages.find((message) => message.id === reportMessageId.value)
    : undefined;
  const reportMessage =
    byId ??
    [...messages]
      .reverse()
      .find(
        (message) =>
          message.kind === "RESULT" &&
          Boolean(message.metadata?.initial_followups),
      );
  const raw = reportMessage?.metadata?.initial_followups;
  if (!raw) return [];
  try {
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed
      .filter(
        (item): item is string =>
          typeof item === "string" && item.trim().length > 0,
      )
      .map((item) => item.trim());
  } catch {
    return [];
  }
});
const confirmationFields = computed(() =>
  Object.entries(chat.currentInterrupt?.fields ?? {}).filter(
    ([key, field]) =>
      key !== "subjects" && showConfirmationField(key, field),
  ),
);
const profileStep = computed(() => {
  if (chat.stage === "welcome") return 0;
  if (chat.stage === "unsupported-year") return 0;
  if (chat.stage === "category") return 1;
  if (chat.stage === "score") return 2;
  if (chat.stage === "subjects") return 3;
  if (chat.stage === "preferences") return 4;
  if (chat.stage === "region") return 4;
  if (chat.stage === "confirm") return 5;
  if (chat.stage === "backfill") return 5;
  if (chat.stage === "done") return 6;
  return 5;
});

function parseCandidateSection(section: FormalReportSection) {
  const explicitProbability =
    section.historicalEstimationProbability ?? section.probability;
  const explicitProbabilityText =
    typeof explicitProbability === "number" &&
    Number.isFinite(explicitProbability)
      ? String(Math.round(explicitProbability * 100))
      : undefined;
  const probability =
    explicitProbabilityText ??
    section.body.match(/录取概率约\s*(\d+)%/)?.[1] ??
    "—";
  const basis = section.strategyTierBasis;
  const confidenceCandidate =
    section.estimationConfidence || basis?.estimationConfidence || "";
  const estimationConfidence = ["不可估计", "低", "中", "高"].includes(
    confidenceCandidate,
  )
    ? confidenceCandidate
    : "";
  const explicitTier = basis?.strategyTier || section.strategyTier || "";
  let tier =
    (["冲", "稳", "保"] as const).find((value) => value === explicitTier) ??
    (section.body.match(/策略分档：\s*(冲|稳|保)/)?.[1] as
      | "冲"
      | "稳"
      | "保"
      | undefined) ??
    "方案";
  const strategyTierGate =
    section.strategyTierGate ?? section.strategyTierBasis?.gate;
  const safeTierBlocked =
    strategyTierGate?.safeTierEligible === false &&
    Boolean(strategyTierGate.blockingReasons?.length);
  if (
    (estimationConfidence === "低" || safeTierBlocked) &&
    tier === "保"
  ) {
    tier = "稳";
  }
  return {
    ...section,
    probability,
    probabilityValue: Number(probability === "—" ? 101 : probability),
    tier,
    planCount:
      (section.planCount !== undefined ? String(section.planCount) : undefined) ??
      section.body.match(/招生计划数：(\d+)/)?.[1] ??
      "待核验",
    estimationConfidence,
    dataQualityRisks: Array.isArray(section.dataQualityRisks)
      ? [...section.dataQualityRisks]
      : undefined,
    probabilityAlgorithmVersion:
      section.probabilityAlgorithmVersion ||
      basis?.probabilityAlgorithmVersion ||
      "",
    probabilityParameterVersion:
      section.probabilityParameterVersion ||
      basis?.probabilityParameterVersion ||
      "",
    probabilityBasis: section.probabilityBasis,
    strategyTierGate,
    strategyTierBasis: section.strategyTierBasis,
    history: [...(section.history ?? [])]
      .sort((left, right) => left.year - right.year)
      .map((item) => ({
        year: item.year,
        minScore: item.minScore ?? null,
        minRank: item.minRank ?? null,
        mappingMethod: item.mappingMethod ?? "",
        mappingConfidence: item.mappingConfidence ?? 0,
      })),
  };
}

function submitPrompt(): void {
  if (chat.stage === "welcome") {
    chat.startConversation(chat.prompt.trim());
  } else {
    void chat.sendPrompt();
    scrollToLatest(true);
  }
}

function scrollToLatest(force = false): void {
  void nextTick(() => {
    const container = threadScroll.value;
    if (!container || (!force && !stickToBottom)) return;
    container.scrollTop = container.scrollHeight;
    stickToBottom = true;
  });
}

function updateThreadStickiness(): void {
  const container = threadScroll.value;
  if (!container) return;
  stickToBottom =
    container.scrollHeight - container.scrollTop - container.clientHeight <
    120;
}

watch(
  () => [chat.messages.length, chat.reportRun?.runId, chat.stage],
  () => scrollToLatest(),
  { flush: "post" },
);

function choosePrompt(text: string): void {
  chat.startConversation(text);
}

function startPolicyQuery(): void {
  chat.startPolicyQuery();
  void nextTick(() => composerInput.value?.focus());
}

function useExplanationFollowUp(text: string): void {
  chat.askExplanationFollowUp(text);
  void nextTick(() => composerInput.value?.focus());
}

function useExplanationAction(action: ReportExplanationAction): void {
  chat.applyExplanationAction(action);
  void nextTick(() => composerInput.value?.focus());
}

function usePolicyAnswerAction(action: PolicyAnswerAction): void {
  chat.applyPolicyAnswerAction(action);
  void nextTick(() => composerInput.value?.focus());
}

function fieldLabel(key: string): string {
  const labels: Record<string, string> = {
    province: "高考省份",
    application_year: "报考年份",
    category: "科类",
    batch: "批次",
    score: "高考分数",
    subjects: "选科组合",
    physical_exam: "体检条件",
    "physical_exam.color_vision": "色觉条件",
    "physical_exam.color_discrimination": "颜色识别能力",
    "physical_exam.height_cm": "身高（厘米）",
    "physical_exam.uncorrected_vision_left_tenths": "左眼裸眼视力",
    "physical_exam.uncorrected_vision_right_tenths": "右眼裸眼视力",
    "physical_exam.corrected_vision_left_tenths": "左眼矫正视力",
    "physical_exam.corrected_vision_right_tenths": "右眼矫正视力",
    "physical_exam.hearing": "两耳听力",
    "physical_exam.speech": "口吃情况",
    "aptitude.drawing_foundation": "绘画基础（考生自述）",
    tuition_budget: "学费预算",
    foreign_language: "外语语种",
    gender: "性别",
    graduate_status: "应届/往届",
    household_province: "户籍省份",
    school_registration_province: "学籍省份",
    "preferences.risk_appetite": "风险偏好",
    "preferences.priority_dims": "优先考虑",
    "preferences.major_interests": "专业兴趣",
    "preferences.preferred_cities": "偏好城市",
    "preferences.preferred_tiers": "偏好学校层次",
    "preferences.required_cities": "限定城市",
    "preferences.excluded_cities": "排除城市",
    "preferences.required_provinces": "限定省份",
    "preferences.excluded_provinces": "排除省份",
    "preferences.required_tiers": "限定学校层次",
    "preferences.required_major_names": "限定指定专业",
    "preferences.required_major_keywords": "限定专业",
    "preferences.excluded_major_keywords": "排除相关专业",
    "preferences.excluded_major_names": "排除指定专业",
    "preferences.excluded_universities": "排除院校",
  };
  if (key.startsWith("single_subject_scores.")) {
    return `${key.slice("single_subject_scores.".length)}单科成绩`;
  }
  return labels[key] || key.replaceAll("_", " ");
}

function fieldValue(key: string, field: ProfileFieldView): string {
  if (
    (key.startsWith("physical_exam.") ||
      key.startsWith("health.") ||
      key.startsWith("vision.")) &&
    field.state === "PROVIDED"
  ) {
    return "已提供（已脱敏）";
  }
  if (field.stringList) {
    return field.stringList.values.length
      ? field.stringList.values.join(" / ")
      : "不限";
  }
  if (field.intValue !== undefined) {
    if (key.startsWith("single_subject_scores.")) {
      return `${field.intValue} 分`;
    }
    return String(field.intValue);
  }
  if (field.stringValue) {
    if (key === "preferences.risk_appetite") {
      return (
        {
          conservative: "偏稳妥",
          balanced: "均衡",
          aggressive: "偏冲刺",
        }[field.stringValue] ?? field.stringValue
      );
    }
    if (key === "aptitude.drawing_foundation") {
      return (
        {
          CONFIRMED: "具备",
          NOT_CONFIRMED: "不具备",
        }[field.stringValue] ?? field.stringValue
      );
    }
    return field.stringValue;
  }
  return "未提供";
}

function fieldStateLabel(state: string): string {
  return (
    {
      PROVIDED: "已提供",
      UNKNOWN: "待补充",
      DECLINED: "未提供",
      DERIVED: "系统推导",
      DEFAULT: "系统默认",
    }[state] ?? state
  );
}

function showConfirmationField(
  key: string,
  field: ProfileFieldView,
): boolean {
  if (!key.startsWith("preferences.")) return true;
  if (field.stringValue?.trim()) return true;
  if (field.intValue !== undefined) return true;
  return Boolean(field.stringList?.values.length);
}
</script>

<template>
  <div class="chat-app">
    <WorkspaceSidebar
      active="chat"
      foot-text="对话已同步到服务端，保留 30 天
概率为历史数据估算，不构成录取承诺"
    >
      <template #primary>
        <button class="new-chat" type="button" @click="chat.resetConversation">
          ＋ 新对话
        </button>
      </template>
      <template #history>
        <p class="history-label">最近对话</p>
        <ul v-if="chat.historyEntries.length" class="history-list">
          <li v-for="entry in chat.historyEntries" :key="entry.sessionId">
            <button type="button" @click="chat.openHistory(entry)">
              {{ entry.title }}
            </button>
          </li>
        </ul>
        <p v-else class="history-empty">
          生成第一条志愿方案后，会在这里留下记录。
        </p>
      </template>
    </WorkspaceSidebar>

    <main class="chat-main">
      <header class="chat-topbar">
        <div>
          <strong>
            {{
              isWelcome
                ? "新的志愿规划"
                : isPolicyMode
                  ? "招生章程问答"
                  : `${chat.province || "报考范围"}志愿方案`
            }}
          </strong>
          <small v-if="isPolicyMode">
            按学校查询已发布招生章程
          </small>
          <small v-else>
            {{ chat.province || "待确认省份" }} ·
            {{ chat.applicationYear || "待确认年份" }} ·
            {{ chat.batch || "待确认批次" }}
          </small>
        </div>
        <nav class="session-actions" aria-label="账户与志愿表">
          <a class="session-badge" href="/wishlists.html">我的志愿表</a>
          <a class="session-badge" href="/account.html">账户设置</a>
        </nav>
      </header>

      <div v-if="isWelcome" class="welcome-stage">
        <div class="welcome-logo">愿</div>
        <h1>把复杂的志愿填报，聊明白。</h1>
        <p>我会结合你账户中的高考年份和选科，了解分数与偏好，再逐步核验数据并生成推荐报告。</p>
        <div
          v-if="chat.examContextReady && chat.examContextMissing"
          class="welcome-exam-context"
          role="alert"
        >
          <p>请先在账户设置中填写高考年份和选科组合，否则无法生成推荐。</p>
          <a class="primary-button" href="/account.html#exam-context">去填写高考信息</a>
        </div>
        <div class="welcome-prompts">
          <button
            type="button"
            :disabled="!chat.examContextReady || chat.examContextMissing"
            @click="choosePrompt('我是湖南考生，612 分，帮我看看能报什么学校')"
          >
            <b>帮我生成志愿方案</b>
            <span>结合账户高考信息与分数</span>
          </button>
          <button
            type="button"
            :disabled="!chat.examContextReady || chat.examContextMissing"
            @click="choosePrompt('我想先看看能报哪些计算机专业')"
          >
            <b>我的分数能报什么学校？</b>
            <span>结合已发布招生数据</span>
          </button>
          <button
            type="button"
            :disabled="!chat.examContextReady || chat.examContextMissing"
            @click="choosePrompt('我还没想好专业方向，先帮我梳理一下')"
          >
            <b>我还没想好专业方向</b>
            <span>先聊兴趣和城市偏好</span>
          </button>
          <button
            type="button"
            :disabled="!chat.examContextReady || chat.examContextMissing"
            @click="startPolicyQuery"
          >
            <b>直接问招生章程</b>
            <span>按账户高考年份查政策限制</span>
          </button>
        </div>
      </div>

      <div
        v-else
        ref="threadScroll"
        class="thread-scroll"
        @scroll.passive="updateThreadStickiness"
      >
        <div class="thread">
          <template v-for="message in chat.messages" :key="message.id">
            <div
              v-if="
                message.kind === 'RESULT' &&
                message.id === reportMessageId &&
                chat.reportRun &&
                !['global-health', 'blocked'].includes(chat.stage)
              "
              class="chat-message assistant"
            >
              <div class="avatar">愿</div>
              <ReportCard
                :report-run="chat.reportRun"
                :tier-groups="candidateTierGroups"
                :formal-versions="formalVersions"
                :suggested-followups="reportInitialFollowups"
                @follow-up="useExplanationFollowUp"
              />
            </div>
            <div
              v-else-if="
                message.kind !== 'RESULT' &&
                message.explanation
              "
              class="chat-message assistant"
            >
              <div class="avatar">愿</div>
              <ReportExplanationCard
                :explanation="message.explanation"
                @follow-up="useExplanationFollowUp"
                @action="useExplanationAction"
              />
            </div>
            <div
              v-else-if="message.eligibilityResult"
              class="chat-message assistant"
            >
              <div class="avatar">愿</div>
              <EligibilityResultCard
                :result="message.eligibilityResult"
                @action="useExplanationAction"
              />
            </div>
            <div
              v-else-if="
                message.kind !== 'RESULT' &&
                message.policyAnswer
              "
              class="chat-message assistant"
            >
              <div class="avatar">愿</div>
              <PolicyAnswerCard
                :policy-answer="message.policyAnswer"
                @follow-up="useExplanationFollowUp"
                @action="usePolicyAnswerAction"
              />
            </div>
            <div
              v-else-if="message.kind !== 'RESULT'"
              class="chat-message"
              :class="message.role"
            >
              <div class="avatar">{{ message.role === "user" ? "你" : "愿" }}</div>
              <div class="bubble">{{ message.text }}</div>
            </div>
          </template>

          <div v-if="chat.stage === 'province'" class="chat-message assistant">
            <div class="avatar">愿</div>
            <div class="bubble">
              <p>
                请先确认你在哪个省市参加高考。当前系统仅支持
                {{ chat.supportedApplicationYear || "配置中" }} 年。
              </p>
              <p v-if="chat.availableProvinces.length" class="muted">
                当前已有完整数据的省份：
              </p>
              <div v-if="chat.availableProvinces.length" class="choice-row">
                <button
                  v-for="province in chat.availableProvinces"
                  :key="province"
                  class="choice-chip"
                  :class="{ primary: chat.province === province }"
                  type="button"
                  @click="chat.chooseProvince(province)"
                >
                  {{ province }}
                </button>
              </div>
              <p class="muted">
                也可以在下方直接输入“我是北京考生”等自然语言，系统会先检查该地区是否有数据。
              </p>
            </div>
          </div>

          <div v-if="chat.stage === 'category'" class="chat-message assistant">
            <div class="avatar">愿</div>
            <div class="bubble">
              <p>先确认你的科类。</p>
              <div class="choice-row">
                <button class="choice-chip primary" @click="chat.chooseCategory('物理类')">
                  物理类
                </button>
                <button class="choice-chip" @click="chat.chooseCategory('历史类')">
                  历史类
                </button>
              </div>
            </div>
          </div>

          <div v-if="chat.stage === 'batch'" class="chat-message assistant">
            <div class="avatar">愿</div>
            <div class="bubble">
              <p>请选择报考批次。</p>
              <div class="choice-row">
                <button
                  v-for="batch in chat.availableBatches"
                  :key="batch"
                  class="choice-chip"
                  :class="{ primary: chat.batch === batch }"
                  type="button"
                  @click="chat.chooseBatch(batch)"
                >
                  {{ batch }}
                </button>
              </div>
            </div>
          </div>

          <div v-if="chat.stage === 'score'" class="chat-message assistant">
            <div class="avatar">愿</div>
            <div class="inline-card">
              <label>
                高考分数
                <input v-model.number="chat.score" max="750" min="0" type="number" />
              </label>
              <button class="primary-button" type="button" @click="chat.submitScore">
                确认分数
              </button>
            </div>
          </div>

          <div v-if="chat.stage === 'preferences'" class="chat-message assistant">
            <div class="avatar">愿</div>
            <div class="preference-card">
              <section>
                <span>城市偏好</span>
                <div class="choice-row">
                  <button
                    v-for="city in cityOptions"
                    :key="city"
                    class="choice-chip"
                    :class="{ primary: chat.cityPreferences.includes(city) }"
                    type="button"
                    @click="chat.togglePreference('city', city)"
                  >
                    {{ city }}
                  </button>
                </div>
              </section>
              <section>
                <span>专业兴趣</span>
                <div class="choice-row">
                  <button
                    v-for="major in majorOptions"
                    :key="major"
                    class="choice-chip"
                    :class="{ primary: chat.majorPreferences.includes(major) }"
                    type="button"
                    @click="chat.togglePreference('major', major)"
                  >
                    {{ major }}
                  </button>
                </div>
              </section>
              <section>
                <span>风险偏好</span>
                <div class="choice-row">
                  <button
                    v-for="risk in riskOptions"
                    :key="risk"
                    class="choice-chip"
                    :class="{ primary: chat.riskPreference === risk }"
                    type="button"
                    @click="chat.riskPreference = risk"
                  >
                    {{ risk }}
                  </button>
                </div>
              </section>
              <button class="primary-button" type="button" @click="chat.finishPreferences">
                开始生成方案
              </button>
            </div>
          </div>

          <div v-if="chat.stage === 'region' && chat.regionClarification" class="chat-message assistant">
            <div class="avatar">愿</div>
            <div class="preference-card region-card">
              <div class="card-heading">
                <h3>确认“{{ chat.regionClarification.term }}”的范围</h3>
                <span class="session-badge">待确认</span>
              </div>
              <p>
                “{{ chat.regionClarification.term }}”没有唯一省份边界。
                请选择具体省份，或使用快捷组；快捷组只会填充省份，不会直接执行。
              </p>
              <section>
                <span>大区快捷组</span>
                <div class="choice-row">
                  <button
                    v-for="preset in chat.regionClarification.presets"
                    :key="preset.id"
                    class="choice-chip"
                    :class="{ primary: chat.selectedRegionPresetIds.includes(preset.id) }"
                    type="button"
                    @click="chat.toggleRegionPreset(preset.id)"
                  >
                    {{ preset.name }}
                  </button>
                </div>
              </section>
              <section>
                <span>具体省份</span>
                <div class="choice-row region-province-grid">
                  <button
                    v-for="province in chat.regionClarification.provinces"
                    :key="province"
                    class="choice-chip"
                    :class="{ primary: chat.selectedRegionProvinces.includes(province) }"
                    type="button"
                    @click="chat.toggleRegionProvince(province)"
                  >
                    {{ province }}
                  </button>
                </div>
              </section>
              <p class="muted">
                当前选择：
                {{ chat.selectedRegionProvinces.length
                  ? chat.selectedRegionProvinces.join("、")
                  : "尚未选择省份" }}
              </p>
              <div class="region-actions">
                <button
                  class="primary-button"
                  :disabled="chat.busy || !chat.selectedRegionProvinces.length"
                  type="button"
                  @click="chat.submitRegionClarification()"
                >
                  确认这些省份
                </button>
                <button
                  class="secondary-button"
                  :disabled="chat.busy"
                  type="button"
                  @click="chat.submitRegionClarification(true)"
                >
                  先不管这个地域限制
                </button>
              </div>
            </div>
          </div>

          <div v-if="chat.stage === 'running'" class="chat-message assistant">
            <div class="avatar">愿</div>
            <div class="progress-card">
              <template v-if="chat.run?.taskKind === 'POLICY_QA'">
                <div class="progress-row"><span class="status-dot done"></span>已确认学校和报考年份</div>
                <div class="progress-row"><span class="status-dot done"></span>正在检索当前版本招生章程</div>
                <div class="progress-row"><span class="status-dot active"></span>正在核对回答依据与边界</div>
              </template>
              <template v-else-if="chat.run?.taskKind === 'EXPLAIN_RESULT'">
                <div class="progress-row"><span class="status-dot done"></span>已绑定当前报告版本</div>
                <div class="progress-row"><span class="status-dot done"></span>正在核对报告结构、风险与待核验数据</div>
                <div class="progress-row"><span class="status-dot active"></span>正在校验结构化解释</div>
              </template>
              <template v-else>
                <div class="progress-row"><span class="status-dot done"></span>画像信息已提交</div>
                <div class="progress-row"><span class="status-dot done"></span>正在核对选科与招生限制</div>
                <div class="progress-row"><span class="status-dot active"></span>正在计算冲稳保并生成报告</div>
              </template>
              <p class="muted">可以留在当前页面，结果会自动出现。</p>
            </div>
          </div>

          <div
            v-if="chat.stage === 'intake' && chat.currentInterrupt && chat.intakeFormVisible"
            class="chat-message assistant"
          >
            <div class="avatar">愿</div>
            <div class="profile-confirm-card">
              <div class="card-heading">
                <h3>请填写结构化画像</h3>
                <span class="session-badge">表单兜底</span>
              </div>
              <HistoricalScope :demo="chat.currentInterrupt.historicalDemo" />
              <p role="status">
                自然语言解析未完成。请在下方表单中核对并填写，系统不会自动猜测或确认画像。
              </p>
              <p v-if="chat.currentInterrupt.intakeParse?.unsupportedRequirements?.length">
                以下要求尚未执行：{{ chat.currentInterrupt.intakeParse.unsupportedRequirements.join('、') }}
              </p>
              <ProfileIntakeForm
                :key="chat.currentInterrupt.interruptId"
                :fields="chat.currentInterrupt.fields ?? {}"
                :busy="chat.busy"
                :needs-acknowledgement="true"
                @submit="chat.submitIntakeForm"
              />
            </div>
          </div>

          <div
            v-if="chat.stage === 'confirm' && chat.currentInterrupt"
            class="chat-message assistant"
          >
            <div class="avatar">愿</div>
            <div class="profile-confirm-card">
              <div class="card-heading">
                <h3>请确认我理解的画像</h3>
                <span class="session-badge">待确认</span>
              </div>
              <HistoricalScope :demo="chat.currentInterrupt.historicalDemo" />
              <div class="profile-support-scope" role="note">
                <strong>当前支持范围</strong>
                <p>
                  当前版本暂不支持艺术类、体育类、定向类招生，以及国家专项、
                  地方专项和高校专项计划，因此不会推荐这些招生类型和专业组。
                </p>
                <small>
                  这表示系统暂未覆盖，不代表你不具备专项报考资格。
                </small>
              </div>
              <p v-if="chat.currentInterrupt.intakeParse?.unsupportedRequirements?.length">
                以下要求尚未执行：{{ chat.currentInterrupt.intakeParse.unsupportedRequirements.join('、') }}
              </p>
              <ul v-if="chat.currentInterrupt.findings?.length">
                <li v-for="(finding, index) in chat.currentInterrupt.findings" :key="index">
                  {{ finding.fieldKeys.map(fieldLabel).join('、') }}：{{ finding.code }}
                </li>
              </ul>
              <div class="profile-grid">
                <div
                  v-for="([key, field]) in confirmationFields"
                  :key="key"
                  class="profile-field"
                >
                  <small>{{ fieldLabel(String(key)) }}</small>
                  <strong>{{ fieldValue(String(key), field) }}</strong>
                  <span>{{ fieldStateLabel(field.state) }}</span>
                </div>
              </div>
              <details v-if="chat.currentInterrupt.intakeParse?.evidence && Object.keys(chat.currentInterrupt.intakeParse.evidence).length">
                <summary>本轮解析依据（变更仍需确认）</summary>
                <p v-for="(quote, key) in chat.currentInterrupt.intakeParse.evidence" :key="key">{{ fieldLabel(String(key)) }}：{{ quote }}</p>
              </details>
              <ProfileIntakeForm
                v-if="chat.intakeFormVisible && chat.canAnswerIntake"
                :key="chat.currentInterrupt.interruptId"
                :fields="chat.currentInterrupt.fields ?? {}"
                :busy="chat.busy"
                :needs-acknowledgement="Boolean(chat.currentInterrupt.intakeParse && chat.currentInterrupt.intakeParse.status !== 'PARSED')"
                @submit="chat.submitIntakeForm"
              />
              <button
                v-else-if="chat.canAnswerIntake"
                class="text-button"
                type="button"
                @click="chat.intakeFormVisible = true"
              >
                改用结构化表单填写
              </button>
              <button
                v-if="chat.currentInterrupt.kind === 'PROFILE_CONFIRM' && !chat.intakeFormVisible"
                class="primary-button"
                :disabled="chat.busy"
                type="button"
                @click="chat.confirmProfileCard"
              >
                确认画像并继续
              </button>
            </div>
          </div>

          <div
            v-if="chat.stage === 'global-health' && globalHealthQuestion"
            class="chat-message assistant"
          >
            <div class="avatar">愿</div>
            <div
              class="profile-confirm-card global-health-card"
              role="dialog"
              aria-labelledby="global-health-title"
            >
              <div class="card-heading">
                <div>
                  <h3 id="global-health-title">
                    {{ globalHealthQuestion.title }}
                  </h3>
                  <p>{{ globalHealthQuestion.prompt }}</p>
                </div>
                <button
                  type="button"
                  class="text-button global-health-close"
                  :disabled="chat.busy"
                  aria-label="关闭并按不确定处理"
                  @click="chat.submitGlobalHealthPrerequisite('UNSURE')"
                >
                  关闭
                </button>
              </div>
              <p class="global-health-boundary">
                {{ globalHealthQuestion.boundaryNotice }}
              </p>
              <section
                v-if="globalHealthPolicy"
                class="global-health-policy"
                aria-label="官方体检政策依据"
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
              <div
                class="global-health-options"
                role="group"
                aria-label="健康前置确认选项"
              >
                <button
                  type="button"
                  class="primary-button"
                  data-answer="NONE"
                  :disabled="chat.busy"
                  @click="chat.submitGlobalHealthPrerequisite('NONE')"
                >
                  {{ globalHealthQuestion.options[0] || "没有" }}
                </button>
                <button
                  type="button"
                  class="secondary-button"
                  data-answer="PRESENT"
                  :disabled="chat.busy"
                  @click="chat.submitGlobalHealthPrerequisite('PRESENT')"
                >
                  {{ globalHealthQuestion.options[1] || "有" }}
                </button>
                <button
                  type="button"
                  class="secondary-button"
                  data-answer="UNSURE"
                  :disabled="chat.busy"
                  @click="chat.submitGlobalHealthPrerequisite('UNSURE')"
                >
                  {{ globalHealthQuestion.options[2] || "不确定" }}
                </button>
              </div>
              <p class="muted">
                只需确认一次，不需要填写具体病名、诊断、病历或治疗信息。
              </p>
            </div>
          </div>

          <div
            v-if="chat.stage === 'blocked'"
            class="chat-message assistant"
          >
            <div class="avatar">愿</div>
            <div
              class="profile-confirm-card global-health-blocked-card"
              role="status"
            >
              <div class="card-heading">
                <div>
                  <h3>
                    {{
                      globalHealthHistoryBlocked
                        ? "历史推荐内容已隐藏"
                        : "已停止生成个性化推荐"
                    }}
                  </h3>
                  <p>
                    {{
                      globalHealthHistoryBlocked
                        ? "当前健康前置状态为停止推荐，因此没有展示学校、专业、概率、排序或其他历史个性化内容。"
                        : "系统当前无法完成体检与录取资格核验，因此本次没有生成学校、专业、概率、排序或推荐报告。"
                    }}
                  </p>
                </div>
                <span class="session-badge">健康前置</span>
              </div>
              <p class="global-health-boundary">
                该状态不是医学诊断，也不是学校层面的录取结论。停止展示不会删除后台审计数据，也不会改写历史已发布结果。学生仍可继续使用政策问答、招生计划查询、学校信息和招生章程查看；具体体检结论请向学校招生办或医疗机构确认。
              </p>
              <section
                v-if="globalHealthPolicy"
                class="global-health-policy"
                aria-label="官方体检政策依据"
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
                  <summary>查看官方严重疾病范围与例外</summary>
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
              <div class="region-actions global-health-secondary-links">
                <a
                  class="primary-button"
                  href="/account.html#global-health"
                >
                  前往账户纠正健康前置状态
                </a>
                <a
                  v-if="globalHealthPolicy?.officialUrl"
                  class="secondary-button"
                  :href="globalHealthPolicy.officialUrl"
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  查看官方体检政策原文
                </a>
                <a class="secondary-button" href="/">
                  返回首页
                </a>
              </div>
            </div>
          </div>

          <div
            v-if="chat.stage === 'backfill' && chat.currentInterrupt"
            class="chat-message assistant"
          >
            <div class="avatar">愿</div>
            <div class="profile-confirm-card backfill-card">
              <div class="card-heading">
                <h3>补充资格要求信息</h3>
                <span class="session-badge">
                  {{ chat.currentInterrupt.affectedGroupCount || 0 }} 个专业组待核验
                </span>
              </div>
              <p>
                下列信息只用于核对当前候选专业的选科、体检、单科成绩和外语语种要求。
                不提供或无法确认的信息不会按“符合要求”处理。
              </p>
              <div class="backfill-grid">
                <label
                  v-for="field in chat.backfillFields"
                  :key="field.key"
                  class="backfill-field"
                >
                  <span>{{ field.label }}</span>
                  <select
                    v-if="field.valueType === 'ENUM'"
                    v-model="chat.backfillValues[field.key]"
                  >
                    <option value="">请选择</option>
                    <option
                      v-for="option in field.options"
                      :key="option.value"
                      :value="option.value"
                    >
                      {{ option.label }}
                    </option>
                  </select>
                  <input
                    v-else-if="field.valueType === 'VISION'"
                    v-model="chat.backfillValues[field.key]"
                    max="6"
                    min="3"
                    placeholder="例如 4.8"
                    step="0.1"
                    type="number"
                  />
                  <input
                    v-else-if="field.valueType === 'INT'"
                    v-model="chat.backfillValues[field.key]"
                    :max="field.maximum"
                    :min="field.minimum"
                    step="1"
                    type="number"
                  />
                  <input
                    v-else
                    v-model="chat.backfillValues[field.key]"
                    placeholder="例如 英语"
                    type="text"
                  />
                </label>
              </div>
              <p class="muted">
                健康相关信息按最小化原则采集，仅用于本次资格核验；正式报告不会展示这些原始信息。
              </p>
              <label
                v-if="chat.backfillFields.some((field) => field.key.startsWith('physical_exam.'))"
                class="consent-check"
              >
                <input v-model="chat.backfillHealthConsent" type="checkbox" />
                <span>
                  我同意将本次填写的体检相关信息用于当前志愿方案的资格核验。
                  信息按最小化原则处理，正式报告不展示原始健康信息。
                </span>
              </label>
              <div class="region-actions">
                <button
                  class="primary-button"
                  :disabled="chat.busy"
                  type="button"
                  @click="chat.submitEligibilityBackfill()"
                >
                  提交并重新核验
                </button>
                <button
                  class="secondary-button"
                  :disabled="chat.busy"
                  type="button"
                  @click="chat.declineEligibilityBackfill()"
                >
                  不确定或不提供
                </button>
              </div>
            </div>
          </div>

          <div
            v-if="
              chat.reportRun?.formalResult &&
              !reportMessageId &&
              !['global-health', 'blocked'].includes(chat.stage)
            "
            class="chat-message assistant"
          >
            <div class="avatar">愿</div>
            <ReportCard
              :report-run="chat.reportRun"
              :tier-groups="candidateTierGroups"
              :formal-versions="formalVersions"
              :suggested-followups="reportInitialFollowups"
              @follow-up="useExplanationFollowUp"
            />
          </div>

          <div
            v-if="chat.error"
            class="chat-message assistant"
            role="status"
          >
            <div class="avatar">愿</div>
            <div class="bubble message-status">
              {{ chat.error }}
            </div>
          </div>
        </div>
      </div>

      <form v-if="isWelcome" class="composer welcome-composer" @submit.prevent="submitPrompt">
        <textarea
          v-model="chat.prompt"
          aria-label="输入消息"
          placeholder="描述你的分数、偏好或想了解的问题…"
          rows="1"
          @keydown.enter.exact.prevent="submitPrompt"
        />
        <button aria-label="发送" type="submit">↑</button>
      </form>
      <form v-else-if="showComposer" class="composer" @submit.prevent="submitPrompt">
        <textarea
          ref="composerInput"
          v-model="chat.prompt"
          aria-label="输入消息"
          :placeholder="
            isPolicyMode
              ? '输入学校和想查的招生章程问题…'
              : hasReport
                ? '继续询问报告，或输入「不要武汉」「只看计算机」「更稳一点」…'
                : '继续回答问题，或补充你的偏好…'
          "
          rows="1"
          @keydown.enter.exact.prevent="submitPrompt"
        />
        <button aria-label="发送" type="submit">↑</button>
      </form>
    </main>

    <aside class="chat-inspector">
      <h2>画像与进度</h2>
      <p>右侧展示系统当前理解，生成前必须由你确认。</p>
      <section class="inspector-section">
        <h3>当前画像</h3>
        <div class="inspector-kv">
          <span>报考范围</span>
          <strong>
            {{ chat.profileFields.province }} ·
            {{ chat.profileFields.applicationYear }} ·
            {{ chat.profileFields.batch }}
          </strong>
        </div>
        <div class="inspector-kv"><span>科类</span><strong>{{ chat.profileFields.category }}</strong></div>
        <div class="inspector-kv"><span>分数</span><strong>{{ chat.profileFields.score }}</strong></div>
        <div class="inspector-kv"><span>选科</span><strong>{{ chat.profileFields.subjects }}</strong></div>
        <div class="inspector-kv"><span>城市</span><strong>{{ chat.profileFields.city }}</strong></div>
        <div class="inspector-kv"><span>专业</span><strong>{{ chat.profileFields.major }}</strong></div>
      </section>
      <section class="inspector-section">
        <h3>处理进度</h3>
        <div class="pipeline">
          <div class="pipeline-step" :class="{ done: profileStep > 0, active: profileStep === 0 }"><span>1</span><p>结合高考信息与分数</p></div>
          <div class="pipeline-step" :class="{ done: profileStep > 3, active: profileStep === 3 }"><span>2</span><p>整理偏好</p></div>
          <div class="pipeline-step" :class="{ done: profileStep > 4, active: profileStep === 4 }"><span>3</span><p>确认画像</p></div>
          <div
            class="pipeline-step"
            :class="{
              done: profileStep > 5,
              active:
                profileStep === 5 &&
                !['global-health', 'blocked'].includes(chat.stage),
            }"
          >
            <span>4</span>
            <p>核验数据并生成</p>
          </div>
        </div>
        <p v-if="chat.stage === 'global-health'" class="muted">
          完成健康前置确认后，系统才会开始检索候选和推荐计算。
        </p>
        <p v-if="chat.stage === 'blocked'" class="muted">
          健康前置确认已停止个性化推荐；系统不会检索候选或调用推荐算法。
        </p>
      </section>
      <section class="inspector-section">
        <h3>数据说明</h3>
        <p class="muted">
          仅使用当前确认报考范围内已发布且完整的数据。报告中的概率是历史数据估算，不构成录取承诺。
        </p>
      </section>
    </aside>
  </div>
</template>
