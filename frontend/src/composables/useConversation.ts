import { computed, onMounted, onScopeDispose, reactive, ref } from "vue";

import {
  answerGlobalHealthPrerequisite,
  answerEligibilityBackfill,
  GatewayError,
  confirmRunHandoff,
  confirmProfile,
  createPlan,
  createNaturalLanguagePlan,
  createPolicyQuery,
  getAccount,
  resumeIntake,
  resumeReadonlyInquiryClarification,
  type GlobalHealthAnswer,
  type IntakeAnswer,
  getSession,
  getRun,
  getGlobalHealthPrerequisiteState,
  grantSensitiveConsent,
  listSessions,
  resolveProfileScope,
  sendConversationMessage,
  submitRegionAnswer,
  subscribeRunEvents,
} from "../api/gateway";
import { handoffErrorMessage } from "./handoffErrorMessage";
import type {
  ChatMessageView,
  CreatePlanReply,
  BackfillFieldSpec,
  EligibilityCheckTarget,
  EligibilityResult,
  FormalQualificationResult,
  GlobalHealthPrerequisiteView,
  InterruptView,
  ProfileFieldView,
  ProfileScopeOption,
  ProfileScopeResolution,
  PolicyAnswer,
  PolicyAnswerAction,
  ReportExplanation,
  ReportExplanationAction,
  RegionAnswer,
  RegionClarification,
  RunView,
  SessionRun,
  SessionSummary,
  StructuredProfileForm,
} from "../api/types";
import {
  stableIdempotencyAttempt,
  type IdempotencyAttempt,
} from "../idempotency";

type Category = "物理类" | "历史类";
type Stage =
  | "welcome"
  | "province"
  | "category"
  | "score"
  | "subjects"
  | "preferences"
  | "batch"
  | "region"
  | "running"
  | "confirm"
  | "intake"
  | "backfill"
  | "global-health"
  | "blocked"
  | "unsupported-year"
  | "done"
  | "failed";

type ChatMessage = {
  id: string;
  runId?: string;
  role: "user" | "assistant";
  text: string;
  kind: "TEXT" | "PROGRESS" | "RESULT" | "ERROR";
  explanation?: ReportExplanation;
  policyAnswer?: PolicyAnswer;
  eligibilityResult?: EligibilityResult;
  metadata?: Record<string, string>;
};

const ALL_SUBJECTS = ["物理", "历史", "化学", "生物", "政治", "地理"];
const PROFILE_FIELD_LABELS: Record<string, string> = {
  province: "省份",
  application_year: "报考年份",
  category: "科类",
  batch: "批次",
  score: "高考分数",
  subjects: "选科组合",
};
const PHYSICS_RELATED_MAJORS = [
  "物理学",
  "物理学类",
  "应用物理学",
  "核物理",
  "材料物理",
  "地球物理学",
  "工程物理",
];
const ACTIVE_RUN_KEY = "counselor.chat.activeRun";
const CRISIS_PATTERN =
  /自杀|轻生|不想活|结束生命|伤害自己|伤害他人|杀人|有生命危险|活不下去/;
const OUT_OF_SCOPE_PATTERN =
  /考研|研究生|留学|国外读研|艺术类|体育类|定向就业|定向培养|定向招生|优师计划|公费师范生|教师专项计划|专科/;
const OFF_TOPIC_PATTERN =
  /天气|新闻|股票|Python|编程|游戏|电影|笑话|菜谱|彩票/;

const BACKFILL_FIELD_SPECS: Record<string, BackfillFieldSpec> = {
  "aptitude.drawing_foundation": {
    key: "aptitude.drawing_foundation",
    label: "绘画基础（考生自述）",
    valueType: "ENUM",
    options: [
      { value: "CONFIRMED", label: "具备" },
      { value: "NOT_CONFIRMED", label: "不具备" },
    ],
  },
  "physical_exam.color_vision": {
    key: "physical_exam.color_vision",
    label: "色觉",
    valueType: "ENUM",
    options: [
      { value: "NORMAL", label: "正常" },
      { value: "COLOR_WEAK", label: "色弱" },
      { value: "COLOR_BLIND", label: "色盲" },
    ],
  },
  "physical_exam.color_discrimination": {
    key: "physical_exam.color_discrimination",
    label: "颜色识别能力",
    valueType: "ENUM",
    options: [
      { value: "NORMAL", label: "可准确识别" },
      { value: "IMPAIRED", label: "有颜色识别障碍" },
    ],
  },
  "physical_exam.height_cm": {
    key: "physical_exam.height_cm",
    label: "身高（厘米）",
    valueType: "INT",
    minimum: 100,
    maximum: 250,
  },
  "physical_exam.uncorrected_vision_left_tenths": {
    key: "physical_exam.uncorrected_vision_left_tenths",
    label: "左眼裸眼视力",
    valueType: "VISION",
    minimum: 3,
    maximum: 6,
  },
  "physical_exam.uncorrected_vision_right_tenths": {
    key: "physical_exam.uncorrected_vision_right_tenths",
    label: "右眼裸眼视力",
    valueType: "VISION",
    minimum: 3,
    maximum: 6,
  },
  "physical_exam.corrected_vision_left_tenths": {
    key: "physical_exam.corrected_vision_left_tenths",
    label: "左眼矫正视力",
    valueType: "VISION",
    minimum: 3,
    maximum: 6,
  },
  "physical_exam.corrected_vision_right_tenths": {
    key: "physical_exam.corrected_vision_right_tenths",
    label: "右眼矫正视力",
    valueType: "VISION",
    minimum: 3,
    maximum: 6,
  },
  "physical_exam.hearing": {
    key: "physical_exam.hearing",
    label: "两耳听力",
    valueType: "ENUM",
    options: [
      { value: "NORMAL", label: "正常" },
      { value: "IMPAIRED", label: "有障碍" },
    ],
  },
  "physical_exam.speech": {
    key: "physical_exam.speech",
    label: "口吃情况",
    valueType: "ENUM",
    options: [
      { value: "NORMAL", label: "无口吃" },
      { value: "STUTTER", label: "有口吃" },
    ],
  },
  foreign_language: {
    key: "foreign_language",
    label: "外语语种",
    valueType: "STRING",
  },
  ...Object.fromEntries(
    [
      "语文",
      "数学",
      "英语",
      "物理",
      "历史",
      "化学",
      "生物",
      "思想政治",
      "地理",
      "外语",
    ].map((subject) => [
      `single_subject_scores.${subject}`,
      {
        key: `single_subject_scores.${subject}`,
        label: `${subject}单科成绩`,
        valueType: "INT",
        minimum: 0,
        maximum: 150,
      } satisfies BackfillFieldSpec,
    ]),
  ),
};

export function useConversation() {
  const stage = ref<Stage>("welcome");
  const messages = ref<ChatMessage[]>([]);
  const prompt = ref("");
  const province = ref("");
  const applicationYear = ref<number | null>(null);
  const accountExamYear = ref<number | null>(null);
  const accountSubjects = ref<string[]>([]);
  const examContextReady = ref(false);
  const examContextMissing = ref(false);
  const batch = ref("");
  const supportedApplicationYear = ref<number | null>(null);
  const availableScopes = ref<ProfileScopeOption[]>([]);
  const category = ref<Category | "">("");
  const score = ref<number | null>(null);
  const subjects = ref<string[]>([]);
  const serverIntakeEnabled = import.meta.env.VITE_PROFILE_INTAKE_ENABLED === "true";
  const intakeFormVisible = ref(false);
  const cityPreferences = ref<string[]>(serverIntakeEnabled ? [] : ["长沙"]);
  const majorPreferences = ref<string[]>([]);
  const riskPreference = ref("均衡");
  const requiredProvinces = ref<string[]>([]);
  const excludedProvinces = ref<string[]>([]);
  const requiredCities = ref<string[]>([]);
  const excludedCities = ref<string[]>([]);
  const requiredTiers = ref<string[]>([]);
  const requiredMajorNames = ref<string[]>([]);
  const requiredMajorKeywords = ref<string[]>([]);
  const excludedMajorKeywords = ref<string[]>([]);
  const excludedMajorNames = ref<string[]>([]);
  const excludedUniversities = ref<string[]>([]);
  const sessionId = ref("");
  const receipt = ref<CreatePlanReply | null>(null);
  const run = ref<RunView | null>(null);
  const reportRun = ref<RunView | null>(null);
  const pendingEligibilityTarget = ref<EligibilityCheckTarget | null>(null);
  const manualFormalReportCollection = ref(false);
  const sessionRuns = ref<SessionRun[]>([]);
  const regionClarification = ref<RegionClarification | null>(null);
  const selectedRegionPresetIds = ref<string[]>([]);
  const selectedRegionProvinces = ref<string[]>([]);
  const regionMode = ref<"initial" | "report" | null>(null);
  const backfillValues = ref<Record<string, string>>({});
  const backfillHealthConsent = ref(false);
  const globalHealthPrerequisite = ref<GlobalHealthPrerequisiteView | null>(
    null,
  );
  const policyMode = ref(false);
  const busy = ref(false);
  const error = ref("");
  const historyEntries = ref<SessionSummary[]>([]);
  const currentInterrupt = computed(() => run.value?.currentInterrupt ?? null);
  const backfillFields = computed(() =>
    Object.keys(currentInterrupt.value?.fields ?? {})
      .map((key) => BACKFILL_FIELD_SPECS[key])
      .filter((item): item is BackfillFieldSpec => Boolean(item)),
  );
  const profileReady = computed(
    () =>
      province.value.trim() !== "" &&
      applicationYear.value !== null &&
      batch.value.trim() !== "" &&
      category.value !== "" &&
      score.value !== null &&
      subjects.value.length === 3,
  );
  const profileFields = computed(() => ({
    province: province.value || "待补充",
    applicationYear: applicationYear.value ?? "待补充",
    category: category.value || "待补充",
    batch: batch.value || "待补充",
    score: score.value ?? "待补充",
    subjects: subjects.value.length
      ? subjects.value.join(" + ")
      : "待补充",
    city: cityPreferences.value.length
      ? cityPreferences.value.join("、")
      : "不限",
    major: majorPreferences.value.length
      ? majorPreferences.value.join("、")
      : "暂未确定",
    risk: riskPreference.value,
  }));
  const availableProvinces = computed(() =>
    Array.from(
      new Set(availableScopes.value.map((option) => option.province)),
    ),
  );
  const availableBatches = computed(() =>
    Array.from(
      new Set(
        availableScopes.value
          .filter(
            (option) =>
              option.province === province.value &&
              option.application_year === applicationYear.value &&
              option.category === category.value,
          )
          .map((option) => option.batch),
      ),
    ),
  );

  let pollTimer: number | null = null;
  let stream: { runId: string; controller: AbortController } | null = null;
  let disposed = false;
  let planSubmitAttempt: IdempotencyAttempt | null = null;
  let confirmAttempt: IdempotencyAttempt | null = null;
  let regionAttempt: IdempotencyAttempt | null = null;
  let backfillAttempt: IdempotencyAttempt | null = null;
  let globalHealthAttempt: IdempotencyAttempt | null = null;
  let policyClarificationAttempt: IdempotencyAttempt | null = null;
  let lastInterruptId = "";
  let intakeAttempt: IdempotencyAttempt | null = null;
  const canAnswerIntake = computed(() =>
    run.value?.state === "WAITING_HITL" &&
    ["INTAKE_ASK", "PROFILE_CONFIRM"].includes(currentInterrupt.value?.kind ?? "") &&
    !currentInterrupt.value?.regionClarification &&
    (serverIntakeEnabled ||
      Boolean(currentInterrupt.value?.intakeParse) ||
      (currentInterrupt.value?.kind === "INTAKE_ASK" &&
        Boolean(currentInterrupt.value?.profileVersion))),
  );

  function newKey(prefix: string): string {
    return `${prefix}-${crypto.randomUUID()}`;
  }

  function profileFieldText(field: ProfileFieldView | undefined): string {
    if (!field) return "";
    if (field.state !== "PROVIDED" && field.state !== "DEFAULT") return "";
    if (field.stringValue !== undefined) return field.stringValue;
    if (field.intValue !== undefined) return String(field.intValue);
    return field.stringList?.values.join("、") ?? "";
  }

  function profileFindingText(
    finding: NonNullable<InterruptView["findings"]>[number],
    fields: Record<string, ProfileFieldView> = {},
  ): string {
    const fieldLabels = [
      ...new Set(
        finding.fieldKeys.map((key) => PROFILE_FIELD_LABELS[key] ?? key),
      ),
    ].join("、");
    if (finding.code === "PROFILE_REQUIRED_MISSING") {
      return `还需要提供${fieldLabels}。`;
    }
    if (finding.code === "PROFILE_INVALID_VALUE") {
      return `${fieldLabels}填写不合法或存在冲突，请核对后重新回答。`;
    }
    if (finding.code === "PROFILE_UNSUPPORTED_SCOPE") {
      const scope = [
        profileFieldText(fields.province),
        profileFieldText(fields.application_year)
          ? `${profileFieldText(fields.application_year)} 年`
          : "",
        profileFieldText(fields.category),
        profileFieldText(fields.batch),
      ].filter(Boolean);
      return scope.length
        ? `当前没有“${scope.join(" / ")}”对应的可用招生计划或规则数据，请核对或调整报考范围后重试。`
        : "当前选择的省份、年份、科类或批次缺少可用招生计划或规则数据，请核对后调整。";
    }
    if (finding.code === "PROFILE_UNSUPPORTED_INPUT") {
      return "当前需要高考分数，不能只提供位次；请补充分数。";
    }
    if (finding.code === "APPLICATION_YEAR_UNSUPPORTED") {
      return `当前系统仅支持 ${supportedApplicationYear.value ?? "配置的"} 年。`;
    }
    return `请核对${fieldLabels}后重新回答。`;
  }

  function addMessage(
    role: ChatMessage["role"],
    text: string,
    kind: ChatMessage["kind"] = "TEXT",
    extra: Pick<
      ChatMessage,
      "explanation" | "policyAnswer" | "eligibilityResult" | "metadata"
    > = {},
  ): void {
    messages.value.push({
      id: newKey("message"),
      role,
      text,
      kind,
      ...extra,
    });
  }

  function currentProfile(): StructuredProfileForm {
    return {
      province: province.value,
      applicationYear: applicationYear.value ?? 0,
      category: category.value as Category,
      batch: batch.value,
      score: score.value as number,
      subjects: [...subjects.value],
      riskAppetite:
        riskPreference.value === "偏稳妥"
          ? "conservative"
          : riskPreference.value === "偏冲刺"
            ? "aggressive"
            : "balanced",
      priorityDims: ["major", "location"],
      interests: [...majorPreferences.value],
      preferredCities: cityPreferences.value.filter(
        (city) => city !== "不限城市",
      ),
      preferredTiers: [],
      requiredProvinces: [...requiredProvinces.value],
      excludedProvinces: [...excludedProvinces.value],
      requiredCities: [...requiredCities.value],
      excludedCities: [...excludedCities.value],
      requiredTiers: [...requiredTiers.value],
      requiredMajorNames: [...requiredMajorNames.value],
      requiredMajorKeywords: [...requiredMajorKeywords.value],
      excludedMajorKeywords: [...excludedMajorKeywords.value],
      excludedMajorNames: [...excludedMajorNames.value],
      excludedUniversities: [...excludedUniversities.value],
    };
  }

  function categoryFromSubjects(values: string[]): Category | "" {
    if (values[0] === "物理") return "物理类";
    if (values[0] === "历史") return "历史类";
    return "";
  }

  async function loadExamContext(): Promise<void> {
    try {
      const account = (await getAccount()).account;
      const year =
        account.applicationYear && account.applicationYear > 0
          ? Number(account.applicationYear)
          : null;
      const accountSelection = Array.isArray(account.subjects)
        ? account.subjects.map((item) => String(item))
        : [];
      const supportedYear = Number(account.supportedApplicationYear ?? 0);
      accountExamYear.value = year;
      accountSubjects.value = [...accountSelection];
      applicationYear.value = year;
      supportedApplicationYear.value =
        supportedYear > 0 ? supportedYear : null;
      subjects.value = [...accountSelection];
      category.value = categoryFromSubjects(accountSelection);
      examContextMissing.value = !(
        year &&
        accountSelection.length === 3 &&
        category.value
      );
    } catch (cause) {
      examContextMissing.value = true;
      error.value = errorMessage(cause);
    } finally {
      examContextReady.value = true;
    }
  }

  function toChatMessages(items: ChatMessageView[]): ChatMessage[] {
    return items
      .filter((item) => item.role !== "SYSTEM")
      .map((item) => ({
        id: item.messageId,
        runId: item.runId,
        role: item.role === "USER" ? "user" : "assistant",
        text: item.content,
        kind: item.kind,
        explanation: item.reportExplanation,
        policyAnswer: item.policyAnswer,
        eligibilityResult: item.eligibilityResult,
        metadata: item.metadata,
      }));
  }

  function askExplanationFollowUp(text: string): void {
    const value = text.trim();
    if (!value) return;
    prompt.value = value;
  }

  function eligibilityTargetFromAction(
    action: ReportExplanationAction,
  ): EligibilityCheckTarget | null {
    const universityCode = String(
      action.targetUniversityCode ?? "",
    ).trim();
    const universityName = String(
      action.targetUniversityName ?? "",
    ).trim();
    const majorGroup = String(
      action.targetMajorGroup ?? "",
    ).trim();
    const schoolId = String(
      action.targetSchoolId ?? "",
    ).trim();
    if (!universityCode && !universityName && !majorGroup) {
      return null;
    }
    return {
      universityCode,
      universityName,
      majorGroup,
      schoolId,
    };
  }

  function qualificationResults(): FormalQualificationResult[] {
    const section = reportRun.value?.formalResult?.report.sections.find(
      (item) => item.sectionKey === "qualification",
    );
    return section?.qualificationResults ?? [];
  }

  function normalizeQualificationPart(value: string | undefined): string {
    return String(value ?? "")
      .replace(/\s+/gu, "")
      .replace(/[（）()]/gu, "")
      .trim();
  }

  function findQualificationResult(
    target: EligibilityCheckTarget | null,
  ): FormalQualificationResult | null {
    const results = qualificationResults();
    if (!results.length) return null;
    if (!target) return results[0] ?? null;
    const targetCode = target.universityCode.trim();
    const targetName = normalizeQualificationPart(
      target.universityName,
    );
    const targetGroup = normalizeQualificationPart(
      target.majorGroup,
    );
    return (
      results.find((item) => {
        const codeMatches =
          !targetCode ||
          item.universityCode.trim() === targetCode;
        const nameMatches =
          !targetName ||
          normalizeQualificationPart(item.universityName) ===
            targetName;
        const groupMatches =
          !targetGroup ||
          normalizeQualificationPart(item.majorGroup) ===
            targetGroup;
        return codeMatches && nameMatches && groupMatches;
      }) ?? null
    );
  }

  function openReportQualification(
    result: FormalQualificationResult | null,
  ): boolean {
    const report = reportRun.value;
    if (!report?.formalResult) return false;
    const url = new URL(
      `/reports/${encodeURIComponent(report.runId)}`,
      location.origin,
    );
    url.hash = "qualification";
    if (result) {
      url.searchParams.set(
        "qualification",
        `${result.universityCode}|${result.majorGroup}`,
      );
    }
    window.open(url.toString(), "_blank", "noopener,noreferrer");
    return true;
  }

  function showReportRecordUnavailable(
    target: EligibilityCheckTarget | null,
  ): void {
    const label =
      [
        target?.universityName,
        target?.majorGroup
          ? `${target.majorGroup}专业组`
          : "",
      ]
        .filter(Boolean)
        .join(" ") || "该专业组";
    const summary =
      `当前正式报告没有记录${label}的资格核验结果，` +
      "系统不能从旧报告反推。";
    const limitation =
      "历史正式报告保持不可变；需要最新资格结论时，请新建正式报告。";
    const explanation: ReportExplanation = {
      resultVersion: `local-${newKey("eligibility-record")}`,
      parentResultVersion:
        reportRun.value?.formalResult?.resultVersion ?? "",
      status: "ANSWERED",
      blocks: [
        { kind: "SUMMARY", text: summary },
        { kind: "LIMITATION", text: limitation },
      ],
      candidateRefs: [],
      factRefs: [],
      citations: [],
      limitations: [limitation],
      suggestedFollowups: [],
      suggestedActions: [
        {
          kind: "HANDOFF_ELIGIBILITY_CHECK",
          label: "新建正式报告并核验",
          actionTarget: "START_FORMAL_REPORT",
          targetUniversityCode: target?.universityCode ?? "",
          targetUniversityName: target?.universityName ?? "",
          targetMajorGroup: target?.majorGroup ?? "",
          targetSchoolId: target?.schoolId ?? "",
        },
      ],
      degraded: false,
      degradationReason: "",
      answer: `${summary}\n${limitation}`,
    };
    addMessage("assistant", explanation.answer, "TEXT", {
      explanation,
    });
  }

  async function beginEligibilityFormalReport(
    target: EligibilityCheckTarget | null,
  ): Promise<void> {
    pendingEligibilityTarget.value = target;
    manualFormalReportCollection.value = true;
    policyMode.value = false;
    if (reportRun.value?.formalResult && profileReady.value) {
      await submitCurrentProfileReport(
        target
          ? "新建正式报告并核验该专业组资格"
          : "新建正式报告",
      );
      return;
    }
    if (!examContextReady.value) {
      error.value = "正在读取用户信息，请稍候。";
      return;
    }
    if (examContextMissing.value) {
      error.value =
        "请先在账户设置中填写高考年份和选科组合，再生成正式报告。";
      return;
    }
    if (rejectUnsupportedAccountYear()) return;
    const targetLabel =
      [
        target?.universityName,
        target?.majorGroup
          ? `${target.majorGroup}专业组`
          : "",
      ]
        .filter(Boolean)
        .join(" ");
    addMessage(
      "assistant",
      targetLabel
        ? `我会保留刚才的招生章程问答，继续在当前对话中生成正式报告。` +
            `系统会把${targetLabel}作为“待核验专业组”纳入资格核验，` +
            "不会自动把它加入推荐；接下来只补问仍缺少的信息。"
        : "我会保留刚才的招生章程问答，继续在当前对话中生成正式报告；" +
            "接下来只补问仍缺少的信息，不会重复询问账户中的高考年份和选科。",
    );
    try {
      const resolved = await resolveScope("", {
        province: province.value,
        applicationYear: applicationYear.value ?? 0,
        category: category.value,
        batch: batch.value,
      });
      if (!handleScopeResolution(resolved)) return;
      advanceCollection();
    } catch (cause) {
      error.value = errorMessage(cause);
    }
  }

  function applyStructuredAction(
    action: ReportExplanationAction,
  ): void {
    if (
      action.kind === "HANDOFF_REVISE_PLAN" &&
      action.handoffId
    ) {
      void confirmHandoff(action.handoffId);
      return;
    }
    const actionTarget = String(action.actionTarget ?? "")
      .trim()
      .toUpperCase();
    const target = eligibilityTargetFromAction(action);
    if (
      action.kind === "HANDOFF_ELIGIBILITY_CHECK" ||
      actionTarget
    ) {
      const operation =
        actionTarget ||
        (action.kind === "HANDOFF_ELIGIBILITY_CHECK"
          ? "START_FORMAL_REPORT"
          : "");
      if (operation === "OPEN_QUALIFICATION") {
        const qualification = findQualificationResult(target);
        if (
          qualification ||
          (!target && qualificationResults().length > 0)
        ) {
          if (openReportQualification(qualification)) return;
        }
        showReportRecordUnavailable(target);
        return;
      }
      if (operation === "START_FORMAL_REPORT") {
        void beginEligibilityFormalReport(target);
        return;
      }
      if (operation === "SUPPLEMENT_ELIGIBILITY_INFO") {
        pendingEligibilityTarget.value = target;
        if (reportRun.value?.formalResult && profileReady.value) {
          void submitCurrentProfileReport(
            "补充资格信息并重新核验",
          );
        } else {
          void beginEligibilityFormalReport(target);
        }
        return;
      }
      if (operation === "ADJUST_PREFERENCES") {
        pendingEligibilityTarget.value = target;
        policyMode.value = false;
        stage.value = "preferences";
        addMessage(
          "assistant",
          "请调整城市、专业兴趣或风险偏好，然后重新生成正式报告。",
        );
        return;
      }
      if (operation === "ADJUST_FILTERS") {
        pendingEligibilityTarget.value = target;
        prompt.value = action.messageText || "调整筛选条件：";
        return;
      }
      if (
        operation === "VIEW_SUBJECT_REQUIREMENTS" ||
        operation === "VIEW_ELIGIBILITY_REQUIREMENTS"
      ) {
        prompt.value = action.messageText || action.label;
        return;
      }
    }
    if (action.kind === "HANDOFF_ELIGIBILITY_CHECK") {
      void beginEligibilityFormalReport(target);
      return;
    }
    const value = (action.messageText || action.label).trim();
    if (!value) return;
    prompt.value = value;
  }

  function applyExplanationAction(
    action: ReportExplanationAction,
  ): void {
    applyStructuredAction(action);
  }

  function applyPolicyAnswerAction(
    action: PolicyAnswerAction,
  ): void {
    applyStructuredAction(action);
  }

  async function confirmHandoff(handoffId: string): Promise<void> {
    if (busy.value || !handoffId) return;
    busy.value = true;
    error.value = "";
    try {
      const reply = await confirmRunHandoff(
        handoffId,
        newKey("handoff"),
      );
      sessionId.value = reply.sessionId;
      receipt.value = {
        runId: reply.runId,
        sessionId: reply.sessionId,
        status: reply.status,
      };
      rememberRun(receipt.value);
      policyMode.value = false;
      run.value = null;
      lastInterruptId = "";
      stage.value = "running";
      addMessage(
        "assistant",
        "已确认调整当前方案，正在整理新的画像条件。",
      );
      schedulePoll(reply.runId, 0);
      await loadHistory();
    } catch (cause) {
      failWith(cause, handoffErrorMessage(cause));
    } finally {
      busy.value = false;
    }
  }

  function startPolicyQuery(): void {
    if (stage.value !== "welcome") return;
    if (!examContextReady.value) {
      error.value = "正在读取用户信息，请稍候。";
      return;
    }
    if (examContextMissing.value) {
      addMessage(
        "assistant",
        "请先在账户设置中填写高考年份和选科组合，再查询招生章程。",
      );
      return;
    }
    if (rejectUnsupportedAccountYear()) return;
    history.replaceState({}, "", location.pathname);
    policyMode.value = true;
    stage.value = "done";
    addMessage(
      "assistant",
      "请直接输入想查询的招生章程问题，例如：“北京工业大学招生章程对色弱有什么限制？”我会默认使用你账户中设置的高考年份查找已发布章程，不会生成或修改志愿方案。",
    );
  }

  function restoreProfile(
    fields: Record<
      string,
      { stringValue?: string; intValue?: number; stringList?: { values: string[] } }
    >,
  ): void {
    const text = (key: string): string =>
      String(fields[key]?.stringValue ?? "");
    const integer = (key: string): number | null =>
      fields[key]?.intValue === undefined
        ? null
        : Number(fields[key].intValue);
    const list = (key: string): string[] =>
      fields[key]?.stringList?.values ?? [];
    const hasList = (key: string): boolean =>
      fields[key]?.stringList !== undefined;

    const restoredCategory = text("category");
    if (restoredCategory === "物理类" || restoredCategory === "历史类") {
      category.value = restoredCategory;
    }
    const restoredProvince = text("province");
    if (restoredProvince) province.value = restoredProvince;
    const restoredYear = integer("application_year");
    if (restoredYear !== null) applicationYear.value = restoredYear;
    const restoredBatch = text("batch");
    if (restoredBatch) batch.value = restoredBatch;
    const restoredScore = integer("score");
    if (restoredScore !== null) score.value = restoredScore;
    const restoredSubjects = list("subjects");
    if (hasList("subjects")) subjects.value = restoredSubjects;
    const restoredRisk = text("preferences.risk_appetite");
    riskPreference.value =
      restoredRisk === "conservative"
        ? "偏稳妥"
        : restoredRisk === "aggressive"
          ? "偏冲刺"
          : "均衡";
    const restoredInterests = list("preferences.major_interests");
    if (hasList("preferences.major_interests")) majorPreferences.value = restoredInterests;
    const restoredCities = list("preferences.preferred_cities");
    if (hasList("preferences.preferred_cities")) {
      cityPreferences.value = restoredCities;
    }
    requiredProvinces.value = list("preferences.required_provinces");
    excludedProvinces.value = list("preferences.excluded_provinces");
    requiredCities.value = list("preferences.required_cities");
    excludedCities.value = list("preferences.excluded_cities");
    requiredTiers.value = list("preferences.required_tiers");
    requiredMajorNames.value = list(
      "preferences.required_major_names",
    );
    requiredMajorKeywords.value = list(
      "preferences.required_major_keywords",
    );
    excludedMajorKeywords.value = list(
      "preferences.excluded_major_keywords",
    );
    excludedMajorNames.value = list(
      "preferences.excluded_major_names",
    );
    excludedUniversities.value = list(
      "preferences.excluded_universities",
    );
  }

  function startConversation(initialText = ""): void {
    if (stage.value !== "welcome") return;
    if (!examContextReady.value) {
      error.value = "正在读取用户信息，请稍候。";
      return;
    }
    if (examContextMissing.value) {
      addMessage(
        "assistant",
        "请先在账户设置中填写高考年份和选科组合，再开始生成志愿推荐。完成后返回本页即可继续。",
      );
      return;
    }
    if (rejectUnsupportedAccountYear()) return;
    history.replaceState({}, "", location.pathname);
    manualFormalReportCollection.value = false;
    stage.value = serverIntakeEnabled ? "intake" : "province";
    addMessage(
      "assistant",
      serverIntakeEnabled
        ? "请描述你的分数和偏好。服务端会结合账户中的高考年份与选科整理画像并补问。请勿输入体检、证件或密钥。"
        : "你好，我会结合你账户中的高考年份与选科，继续了解报考范围和分数、偏好，再生成一份可查看的志愿报告。先告诉我你在哪个省市参加高考。",
    );
    if (initialText.trim()) {
      prompt.value = initialText.trim();
      void sendPrompt();
      return;
    }
    if (!serverIntakeEnabled) {
      void resolveScope("").catch(() => {
        // The next user submission will surface a retryable server error.
      });
    }
  }

  async function sendPrompt(): Promise<void> {
    const text = prompt.value.trim();
    if (!text || busy.value) return;
    if (stage.value === "unsupported-year") return;
    prompt.value = "";
    addMessage("user", text);
    if (canAnswerIntake.value) {
      await submitIntakeAnswer({ naturalLanguageAnswer: { text } });
      return;
    }
    if (reportRun.value?.formalResult && sessionId.value) {
      await continueConversation(text);
      return;
    }
    if (CRISIS_PATTERN.test(text)) {
      addMessage(
        "assistant",
        "听起来你现在可能处在很危险的状态。请先确保自己安全，立即联系身边可信赖的人，并联系当地急救或心理援助。在中国大陆可拨打 120 或 110。你可以告诉我现在是否安全、身边是否有人；志愿填报问题可以稍后再处理。",
      );
      return;
    }
    if (policyMode.value) {
      await sendPolicyPrompt(text);
      return;
    }
    if (
      serverIntakeEnabled &&
      !manualFormalReportCollection.value
    ) {
      await startIntake(text);
      return;
    }
    if (OUT_OF_SCOPE_PATTERN.test(text)) {
      addMessage(
        "assistant",
        "当前版本暂不支持该升学类型或招生范围。请调整报考类型和范围后重试。",
      );
      advanceCollection();
      return;
    }
    if (OFF_TOPIC_PATTERN.test(text)) {
      addMessage(
        "assistant",
        "我主要负责高考志愿规划、院校专业和报告解释，不能可靠回答这个问题。你可以继续问录取规则、专业方向，或让我调整当前志愿方案。",
      );
      advanceCollection();
      return;
    }
    try {
      const resolution = await resolveScope(text);
      if (resolution.status === "READY") {
        applyLocalProfileText(text);
        advanceCollection();
        return;
      }
      if (
        resolution.status === "NEED_PROVINCE" ||
        resolution.status === "NEED_CATEGORY" ||
        resolution.status === "NEED_BATCH"
      ) {
        applyLocalProfileText(text);
      }
      handleScopeResolution(resolution);
      return;
    } catch (cause) {
      error.value = errorMessage(cause);
      return;
    }
    applyLocalProfileText(text);
    advanceCollection();
  }

  function applyLocalProfileText(text: string): void {
    const parsed = parseProfileText(text);
    if (parsed.score !== null) score.value = parsed.score;
    if (parsed.interests.length) {
      majorPreferences.value = parsed.interests;
      const categoryNote = parsed.interests.some((major) =>
        major.includes("物理"),
      )
        ? "这不等于“物理类”。"
        : "";
      addMessage(
        "assistant",
        `我理解为你想读本科专业“${parsed.interests.join("、")}”。${categoryNote}你是否也接受相关专业？`,
      );
    }
    if (parsed.requiredMajorNames.length) {
      requiredMajorNames.value = parsed.requiredMajorNames;
    }
    if (
      majorPreferences.value.includes("物理学") &&
      /(?:也|可以)?接受\s*(?:物理)?相关专业/.test(text)
    ) {
      majorPreferences.value = PHYSICS_RELATED_MAJORS;
      requiredMajorNames.value = [];
      addMessage("assistant", "已记录：接受物理学及相关专业，仍按软兴趣参与排序。");
    }
  }

  function intakeKey(payload: string): string {
    intakeAttempt = stableIdempotencyAttempt(
      intakeAttempt,
      payload,
      () => newKey("intake"),
    );
    return intakeAttempt.key;
  }

  function planSubmitKey(payload: string): string {
    planSubmitAttempt = stableIdempotencyAttempt(
      planSubmitAttempt,
      payload,
      () => newKey("submit"),
    );
    return planSubmitAttempt.key;
  }

  async function resolveScope(
    text = "",
    overrides: Partial<{
      province: string;
      applicationYear: number;
      category: string;
      batch: string;
    }> = {},
  ): Promise<ProfileScopeResolution> {
    const result = await resolveProfileScope({
      sessionId: sessionId.value,
      text,
      province: overrides.province ?? "",
      applicationYear:
        overrides.applicationYear ?? applicationYear.value ?? 0,
      category: overrides.category ?? category.value,
      batch: overrides.batch ?? "",
      profile: currentProfile(),
    });
    sessionId.value = result.session_id || sessionId.value;
    supportedApplicationYear.value = result.supported_year || null;
    availableScopes.value = result.available_scopes ?? [];
    if (result.province) province.value = result.province;
    if (result.application_year) {
      applicationYear.value = result.application_year;
    }
    if (result.category === "物理类" || result.category === "历史类") {
      category.value = result.category;
    }
    if (result.batch) batch.value = result.batch;
    return result;
  }

  function unsupportedApplicationYearMessage(
    accountYear: number | null,
    supportedYear: number | null,
  ): string {
    if (supportedYear) {
      const actualYear = accountYear ? `你账户中设置的是 ${accountYear} 年，` : "";
      return (
        `当前系统仅支持 ${supportedYear} 年高考。` +
        `${actualYear}本次对话已结束，请到账户设置修改高考年份后再试。`
      );
    }
    return "当前系统暂不支持账户中设置的高考年份。本次对话已结束，请到账户设置修改高考年份后再试。";
  }

  function endUnsupportedApplicationYear(
    accountYear = accountExamYear.value,
    supportedYear = supportedApplicationYear.value,
  ): void {
    prompt.value = "";
    stage.value = "unsupported-year";
    addMessage(
      "assistant",
      unsupportedApplicationYearMessage(accountYear, supportedYear),
    );
  }

  function rejectUnsupportedAccountYear(): boolean {
    const accountYear = accountExamYear.value;
    const supportedYear = supportedApplicationYear.value;
    if (
      accountYear === null ||
      supportedYear === null ||
      accountYear === supportedYear
    ) {
      return false;
    }
    endUnsupportedApplicationYear(accountYear, supportedYear);
    return true;
  }

  function handleScopeResolution(
    resolution: ProfileScopeResolution,
    preserveTextParsing = false,
  ): boolean {
    if (resolution.status === "READY") return true;
    if (resolution.status === "UNSUPPORTED_YEAR") {
      endUnsupportedApplicationYear(
        resolution.application_year || accountExamYear.value,
        resolution.supported_year || supportedApplicationYear.value,
      );
      return false;
    }
    if (
      preserveTextParsing &&
      ["NEED_CATEGORY", "NEED_BATCH"].includes(resolution.status)
    ) {
      return true;
    }
    if (resolution.status === "NEED_PROVINCE") {
      stage.value = "province";
    } else if (resolution.status === "NEED_CATEGORY") {
      stage.value = "category";
    } else if (resolution.status === "NEED_BATCH") {
      stage.value = "batch";
    } else {
      stage.value = "province";
    }
    addMessage("assistant", resolution.message);
    return false;
  }

  async function startIntake(text: string): Promise<void> {
    if (examContextMissing.value) {
      error.value =
        "请先在账户设置中填写高考年份和选科组合，再生成志愿推荐。";
      return;
    }
    if (receipt.value) {
      error.value = "当前任务尚未结束，请刷新任务状态或等待服务端补问。";
      return;
    }
    busy.value = true;
    error.value = "";
    stage.value = "running";
    try {
      receipt.value = await createNaturalLanguagePlan(text, intakeKey(text));
      sessionId.value = receipt.value.sessionId;
      rememberRun(receipt.value);
      schedulePoll(receipt.value.runId, 0);
      await loadHistory();
    } catch (cause) {
      error.value = errorMessage(cause);
      prompt.value = text;
      stage.value = "intake";
    } finally {
      busy.value = false;
    }
  }

  async function submitIntakeAnswer(answer: IntakeAnswer): Promise<void> {
    const active = run.value;
    const interrupt = currentInterrupt.value;
    if (!active || !interrupt?.profileVersion || !canAnswerIntake.value || busy.value) return;
    busy.value = true;
    error.value = "";
    const previousStage = stage.value;
    const request = {
        runId: active.runId,
        interruptId: interrupt.interruptId,
        profileVersion: interrupt.profileVersion,
        expectedStateVersion: Number(active.stateVersion),
    };
    try {
      await resumeIntake(
        {
          ...request,
          idempotencyKey: intakeKey(JSON.stringify({ ...request, answer })),
        },
        answer,
      );
      intakeFormVisible.value = false;
      stage.value = "running";
      addMessage("assistant", "补充信息已受理，处理后仍需再次确认画像。");
      schedulePoll(active.runId, 0);
    } catch (cause) {
      stage.value = previousStage;
      error.value = errorMessage(cause);
      if ("naturalLanguageAnswer" in answer) prompt.value = answer.naturalLanguageAnswer.text;
      if (cause instanceof GatewayError && cause.status === 409) await refreshRun(active.runId);
    } finally {
      busy.value = false;
    }
  }

  async function submitIntakeForm(fields: Record<string, ProfileFieldView>): Promise<void> {
    await submitIntakeAnswer(currentInterrupt.value?.kind === "PROFILE_CONFIRM"
      ? { rejectOrEditProfile: { patch: fields } }
      : { answerFields: { fields } });
  }

  async function sendPolicyPrompt(text: string): Promise<void> {
    if (busy.value) return;
    busy.value = true;
    error.value = "";
    try {
      const activeRunId = receipt.value?.runId ?? "";
      if (
        activeRunId &&
        currentInterrupt.value?.kind === "READONLY_INQUIRY_CLARIFY"
      ) {
        const request = {
          runId: activeRunId,
          interruptId: currentInterrupt.value.interruptId,
          expectedStateVersion: Number(run.value?.stateVersion ?? 0),
          text,
        };
        policyClarificationAttempt = stableIdempotencyAttempt(
          policyClarificationAttempt,
          JSON.stringify(request),
          () => newKey("policy-clarify"),
        );
        await resumeReadonlyInquiryClarification({
          ...request,
          idempotencyKey: policyClarificationAttempt.key,
        });
        run.value = null;
        lastInterruptId = "";
        stage.value = "running";
        schedulePoll(activeRunId, 0);
        return;
      }

      const reply = await createPolicyQuery(
        {
          queryText: text,
          province: "",
          applicationYear: 0,
          category: "",
          batch: "",
          schoolIds: "",
          documentTypes: "",
          mode: "hybrid",
          sessionId: sessionId.value || undefined,
        },
        newKey("policy-query"),
      );
      sessionId.value = reply.sessionId;
      receipt.value = {
        runId: reply.runId,
        sessionId: reply.sessionId,
        status: reply.status,
      };
      rememberRun(receipt.value);
      run.value = null;
      lastInterruptId = "";
      policyClarificationAttempt = null;
      stage.value = "running";
      schedulePoll(reply.runId, 0);
      await loadHistory();
    } catch (cause) {
      failWith(cause);
    } finally {
      busy.value = false;
    }
  }

  async function continueConversation(text: string): Promise<void> {
    if (!reportRun.value?.formalResult || !sessionId.value) return;
    busy.value = true;
    error.value = "";
    const key = newKey("conversation");
    try {
      const reply = await sendConversationMessage(
        sessionId.value,
        currentProfile(),
        reportRun.value.formalResult.resultVersion,
        text,
        key,
      );
      sessionId.value = reply.sessionId;
      const url = new URL(location.href);
      url.searchParams.set("session", reply.sessionId);
      if (reply.runId) url.searchParams.set("run", reply.runId);
      else url.searchParams.delete("run");
      history.replaceState({}, "", url);
      if (reply.assistantMessage) {
        addMessage("assistant", reply.assistantMessage);
      }
      if (reply.regionClarification) {
        beginRegionClarification(reply.regionClarification, "report");
        stage.value = "region";
        return;
      }
      if (!reply.runId) {
        stage.value = "done";
        await syncSession();
        return;
      }
      receipt.value = {
        runId: reply.runId,
        sessionId: reply.sessionId,
        status: reply.status,
      };
      run.value = null;
      lastInterruptId = "";
      stage.value = "running";
      schedulePoll(reply.runId, 0);
    } catch (cause) {
      stage.value = "failed";
      error.value = errorMessage(cause);
    } finally {
      busy.value = false;
    }
  }

  async function chooseProvince(value: string): Promise<void> {
    if (busy.value) return;
    const selected = value.trim();
    if (!selected) return;
    addMessage("user", selected);
    busy.value = true;
    error.value = "";
    try {
      const resolution = await resolveScope("", { province: selected });
      if (handleScopeResolution(resolution)) {
        advanceCollection();
      }
    } catch (cause) {
      error.value = errorMessage(cause);
    } finally {
      busy.value = false;
    }
  }

  async function chooseCategory(value: Category): Promise<void> {
    if (busy.value) return;
    category.value = value;
    addMessage("user", value);
    busy.value = true;
    error.value = "";
    try {
      const resolution = await resolveScope("", { category: value });
      if (handleScopeResolution(resolution)) {
        advanceCollection();
      }
    } catch (cause) {
      error.value = errorMessage(cause);
    } finally {
      busy.value = false;
    }
  }

  async function chooseBatch(value: string): Promise<void> {
    if (busy.value) return;
    const selected = value.trim();
    if (!selected) return;
    batch.value = selected;
    addMessage("user", selected);
    busy.value = true;
    error.value = "";
    try {
      const resolution = await resolveScope("", { batch: selected });
      if (handleScopeResolution(resolution)) {
        advanceCollection();
      }
    } catch (cause) {
      error.value = errorMessage(cause);
    } finally {
      busy.value = false;
    }
  }

  function submitScore(): void {
    if (score.value === null || score.value < 0 || score.value > 750) {
      error.value = "请输入 0–750 之间的高考分数。";
      return;
    }
    error.value = "";
    addMessage("user", `${score.value} 分`);
    advanceCollection();
  }

  function toggleSubject(subject: string): void {
    if (subjects.value.includes(subject)) {
      subjects.value = subjects.value.filter((item) => item !== subject);
      return;
    }
    if (subjects.value.length < 3) subjects.value = [...subjects.value, subject];
  }

  function submitSubjects(): void {
    if (subjects.value.length !== 3) {
      error.value = "请选择一门首选科目和两门再选科目。";
      return;
    }
    error.value = "";
    addMessage("user", `选科：${subjects.value.join(" + ")}`);
    stage.value = "preferences";
    addMessage(
      "assistant",
      "最后补充一下偏好。它们用于解释和筛选；算法给出的概率和候选身份不会由模型改写。",
    );
  }

  function togglePreference(
    target: "city" | "major",
    value: string,
  ): void {
    if (target === "major" && value === "还没想好") {
      majorPreferences.value = [];
      requiredMajorNames.value = [];
      return;
    }
    const current =
      target === "city" ? cityPreferences : majorPreferences;
    current.value = current.value.includes(value)
      ? current.value.filter((item) => item !== value)
      : [...current.value, value];
  }

  function advanceCollection(): void {
    if (
      !applicationYear.value ||
      !category.value ||
      subjects.value.length !== 3
    ) {
      error.value =
        "请先在账户设置中填写高考年份和选科组合。";
      return;
    }
    if (score.value === null) {
      stage.value = "score";
      addMessage(
        "assistant",
        `你的高考分数是多少？我会按${province.value} ${applicationYear.value} 年${batch.value}处理。`,
      );
      return;
    }
    if (stage.value !== "preferences") {
      stage.value = "preferences";
      addMessage(
        "assistant",
        "基本信息已经齐了。再补充城市、专业兴趣和风险偏好，我就开始整理画像。",
      );
    }
  }

  async function submitCurrentProfileReport(
    userMessage: string,
  ): Promise<void> {
    if (!profileReady.value || busy.value) return;
    addMessage("user", userMessage);
    stage.value = "running";
    busy.value = true;
    error.value = "";
    try {
      const resolved = await resolveScope("", {
        province: province.value,
        applicationYear: applicationYear.value ?? 0,
        category: category.value,
        batch: batch.value,
      });
      if (!handleScopeResolution(resolved)) {
        return;
      }
      const profile = currentProfile();
      const requestMessages = messages.value.map((message) => ({
        messageId: message.id,
        role:
          message.role === "user"
            ? ("USER" as const)
            : ("ASSISTANT" as const),
        kind: message.kind,
        content: message.text,
      }));
      const pendingTarget = pendingEligibilityTarget.value;
      receipt.value = await createPlan(
        profile,
        planSubmitKey(
          JSON.stringify({
            profile,
            messages: requestMessages,
            pendingEligibilityTarget: pendingTarget,
          }),
        ),
        requestMessages,
        sessionId.value,
        pendingTarget,
      );
      pendingEligibilityTarget.value = null;
      manualFormalReportCollection.value = false;
      sessionId.value = receipt.value.sessionId;
      rememberRun(receipt.value);
      schedulePoll(receipt.value.runId, 0);
      await loadHistory();
    } catch (cause) {
      failWith(cause);
    } finally {
      busy.value = false;
    }
  }

  async function finishPreferences(): Promise<void> {
    await submitCurrentProfileReport("按当前偏好生成方案");
  }

  async function refreshRun(runId = receipt.value?.runId): Promise<void> {
    if (!runId) return;
    try {
      const nextRun = await getRun(runId);
      if (disposed || receipt.value?.runId !== runId) return;
      if (run.value?.runId === runId && Number(nextRun.stateVersion) < Number(run.value.stateVersion)) return;
      run.value = nextRun;
      if (nextRun.taskKind === "POLICY_QA") {
        policyMode.value = true;
      }
      if (["QUEUED", "RUNNING", "WAITING_HITL"].includes(nextRun.state)) {
        ensureEventStream(nextRun);
      }
      if (nextRun.sessionId) {
        sessionId.value = nextRun.sessionId;
      }
      if (nextRun.personalizedContentBlocked) {
        clearPoll();
        reportRun.value = null;
        stage.value = "blocked";
        error.value = "";
        await loadGlobalHealthPrerequisite();
        return;
      }
      if (nextRun.formalResult) {
        reportRun.value = nextRun;
      }
      if (
        nextRun.currentInterrupt &&
        nextRun.currentInterrupt.interruptId !== lastInterruptId
      ) {
        lastInterruptId = nextRun.currentInterrupt.interruptId;
        confirmAttempt = null;
        intakeAttempt = null;
        regionAttempt = null;
        backfillAttempt = null;
        globalHealthAttempt = null;
        policyClarificationAttempt = null;
        intakeFormVisible.value = false;
        restoreProfile(nextRun.currentInterrupt.fields ?? {});
        if (
          nextRun.currentInterrupt.kind ===
          "READONLY_INQUIRY_CLARIFY"
        ) {
          clearPoll();
          stage.value = "done";
          await syncSession();
          return;
        }
        if (nextRun.currentInterrupt.regionClarification) {
          beginRegionClarification(
            nextRun.currentInterrupt.regionClarification,
            "initial",
          );
          stage.value = "region";
          return;
        }
        if (
          nextRun.currentInterrupt.kind ===
          "GLOBAL_HEALTH_PREREQUISITE"
        ) {
          globalHealthPrerequisite.value =
            nextRun.currentInterrupt.globalHealthPrerequisite ?? null;
          stage.value = "global-health";
          addMessage(
            "assistant",
            "基础画像已确认。继续生成个性化推荐前，请完成健康前置确认。",
          );
          return;
        }
        if (nextRun.currentInterrupt.kind === "BACKFILL_ASK") {
          stage.value = "backfill";
          prepareBackfillForm();
          const count = Number(
            nextRun.currentInterrupt.affectedGroupCount ?? 0,
          );
          addMessage(
            "assistant",
            count > 0
              ? `有 ${count} 个候选院校专业组存在明确的资格要求，需要你补充以下信息。相关信息只用于本次资格核验。`
              : "有候选院校专业组存在明确的资格要求，需要你补充以下信息。相关信息只用于本次资格核验。",
          );
          return;
        }
        if (nextRun.currentInterrupt.kind === "INTAKE_ASK") {
          stage.value = "intake";
          intakeFormVisible.value = nextRun.currentInterrupt.intakeParse?.status === "FORM_REQUIRED";
          const parseView = nextRun.currentInterrupt.intakeParse;
          if (parseView?.status === "FORM_REQUIRED") {
            addMessage(
              "assistant",
              "自然语言解析未完成，请在下方结构化表单中核对并填写。",
            );
          } else {
            const questions = parseView?.questions ?? [];
            const unsupported = parseView?.unsupportedRequirements ?? [];
            const findingFields = nextRun.currentInterrupt.fields ?? {};
            const findings = (nextRun.currentInterrupt.findings ?? []).map(
              (finding) => profileFindingText(finding, findingFields),
            );
            const details = [
              ...questions,
              ...findings,
              ...unsupported.map((item) => `以下要求尚未执行：${item}。`),
            ];
            const detail = details.length
              ? `我还需要确认：${details.join(" ")}`
              : "画像还需要补充或澄清。";
            addMessage(
              "assistant",
              `${detail} 请直接在下方输入框回答。`,
            );
          }
          return;
        }
        stage.value = "confirm";
        addMessage(
          "assistant",
          "画像已整理完成。请确认下面的信息，确认后我会继续核验招生要求并生成正式报告。",
        );
      }
      if (nextRun.state === "SUCCEEDED") {
        clearPoll();
        stage.value = "done";
        await syncSession();
        await loadHistory();
      } else if (nextRun.state === "RUNNING" || nextRun.state === "QUEUED") {
        stage.value = "running";
      } else if (
        nextRun.state === "FAILED" ||
        nextRun.state === "EXPIRED" ||
        nextRun.state === "CANCELLED"
      ) {
        clearPoll();
        stage.value = "failed";
        error.value = terminalErrorMessage(
          nextRun.terminalReason,
          nextRun.state,
        );
        await syncSession();
      } else if (nextRun.state === "BLOCKED") {
        clearPoll();
        reportRun.value = null;
        stage.value = "blocked";
        error.value = "";
        await loadGlobalHealthPrerequisite();
      }
    } catch (cause) {
      if (disposed || receipt.value?.runId !== runId) return;
      clearPoll();
      failWith(cause);
    }
  }

  async function loadGlobalHealthPrerequisite(): Promise<void> {
    try {
      globalHealthPrerequisite.value =
        await getGlobalHealthPrerequisiteState();
    } catch {
      // 停止页仍保留通用边界说明；原始读取错误不替代业务结论。
    }
  }

  async function submitGlobalHealthPrerequisite(
    answer: GlobalHealthAnswer,
  ): Promise<void> {
    if (
      busy.value ||
      !run.value ||
      !currentInterrupt.value ||
      currentInterrupt.value.kind !==
        "GLOBAL_HEALTH_PREREQUISITE"
    ) {
      return;
    }
    busy.value = true;
    error.value = "";
    try {
      const request = {
        runId: run.value.runId,
        interruptId: currentInterrupt.value.interruptId,
        expectedStateVersion: Number(run.value.stateVersion),
        profileVersion: currentInterrupt.value.profileVersion,
        answer,
      };
      globalHealthAttempt = stableIdempotencyAttempt(
        globalHealthAttempt,
        JSON.stringify(request),
        () => newKey("global-health"),
      );
      const receipt = await answerGlobalHealthPrerequisite({
        ...request,
        idempotencyKey: globalHealthAttempt.key,
      });
      addMessage("user", "提交健康前置确认");
      if (receipt.state === "BLOCKED") {
        clearPoll();
        reportRun.value = null;
        stage.value = "blocked";
        await loadGlobalHealthPrerequisite();
        return;
      }
      addMessage(
        "assistant",
        "健康前置确认已通过，正在继续核验招生计划与资格规则。",
      );
      stage.value = "running";
      schedulePoll(run.value.runId, 0);
    } catch (cause) {
      failWith(cause);
    } finally {
      busy.value = false;
    }
  }

  async function syncSession(): Promise<void> {
    if (!sessionId.value) return;
    const detail = await getSession(sessionId.value);
    sessionRuns.value = detail.runs;
    restoreProfile(detail.profileFields);
    if (detail.messages.length) {
      messages.value = toChatMessages(detail.messages);
    }
    const latestFormal = [...detail.runs]
      .reverse()
      .find(
        (item) =>
          item.resultKind === "V1_FORMAL" &&
          item.state === "SUCCEEDED" &&
          item.resultVersion,
      );
    if (
      latestFormal &&
      reportRun.value?.runId !== latestFormal.runId
    ) {
      reportRun.value = await getRun(latestFormal.runId);
    }
  }

  async function confirmProfileCard(): Promise<void> {
    if (
      busy.value ||
      !run.value ||
      !currentInterrupt.value?.profileVersion ||
      currentInterrupt.value.kind !== "PROFILE_CONFIRM"
    ) {
      return;
    }
    busy.value = true;
    error.value = "";
    try {
      const request = {
        runId: run.value.runId,
        interruptId: currentInterrupt.value.interruptId,
        expectedStateVersion: Number(run.value.stateVersion),
        profileVersion: currentInterrupt.value.profileVersion,
      };
      confirmAttempt = stableIdempotencyAttempt(
        confirmAttempt,
        JSON.stringify(request),
        () => newKey("confirm"),
      );
      await confirmProfile(run.value.sessionId, {
        ...request,
        idempotencyKey: confirmAttempt.key,
      });
      addMessage("user", "确认画像");
      addMessage(
        "assistant",
        "已确认。我正在核验招生计划、选科和关键限制，完成后会生成静态报告。",
      );
      stage.value = "running";
      schedulePoll(run.value.runId, 0);
    } catch (cause) {
      failWith(cause);
    } finally {
      busy.value = false;
    }
  }

  function prepareBackfillForm(): void {
    const fields = currentInterrupt.value?.fields ?? {};
    backfillValues.value = Object.fromEntries(
      Object.keys(fields)
        .filter((key) => BACKFILL_FIELD_SPECS[key])
        .map((key) => [key, ""]),
    );
    backfillHealthConsent.value = false;
  }

  function backfillIntegerValue(field: BackfillFieldSpec): number | null {
    const raw = String(backfillValues.value[field.key] ?? "").trim();
    if (!raw) return null;
    const parsed = Number(raw);
    if (Number.isNaN(parsed)) return null;
    return field.valueType === "VISION"
      ? Math.round(parsed * 10)
      : Math.round(parsed);
  }

  async function submitEligibilityBackfill(): Promise<void> {
    if (
      busy.value ||
      !run.value ||
      !currentInterrupt.value?.profileVersion
    ) {
      return;
    }
    const fields: Record<string, ProfileFieldView> = {};
    for (const spec of backfillFields.value) {
      const raw = String(backfillValues.value[spec.key] ?? "").trim();
      if (!raw) {
        error.value = `请补充${spec.label}，或选择“不确定/不提供”。`;
        return;
      }
      if (spec.valueType === "INT" || spec.valueType === "VISION") {
        const value = backfillIntegerValue(spec);
        const minimum =
          spec.valueType === "VISION"
            ? (spec.minimum ?? 0) * 10
            : spec.minimum;
        const maximum =
          spec.valueType === "VISION"
            ? (spec.maximum ?? 10) * 10
            : spec.maximum;
        if (
          value === null ||
          (minimum !== undefined && value < minimum) ||
          (maximum !== undefined && value > maximum)
        ) {
          error.value = `${spec.label}填写不合法，请检查后重试。`;
          return;
        }
        fields[spec.key] = {
          state: "PROVIDED",
          source: "USER_FORM",
          intValue: value,
        };
      } else {
        fields[spec.key] = {
          state: "PROVIDED",
          source: "USER_FORM",
          stringValue: raw,
        };
      }
    }
    const requiresHealthConsent = backfillFields.value.some((field) =>
      field.key.startsWith("physical_exam."),
    );
    if (requiresHealthConsent && !backfillHealthConsent.value) {
      error.value = "提交体检相关信息前，请先阅读并勾选敏感数据使用同意。";
      return;
    }
    busy.value = true;
    error.value = "";
    try {
      if (requiresHealthConsent) {
        await grantSensitiveConsent();
      }
      const request = {
        runId: run.value.runId,
        interruptId: currentInterrupt.value.interruptId,
        expectedStateVersion: Number(run.value.stateVersion),
        profileVersion: currentInterrupt.value.profileVersion,
        fields,
      };
      backfillAttempt = stableIdempotencyAttempt(
        backfillAttempt,
        JSON.stringify(request),
        () => newKey("backfill"),
      );
      await answerEligibilityBackfill(run.value.sessionId, {
        ...request,
        idempotencyKey: backfillAttempt.key,
      });
      addMessage("user", "已提交资格核验所需信息");
      addMessage(
        "assistant",
        "已收到。我会先确认更新后的画像，再重新执行资格核验和志愿优化。",
      );
      backfillValues.value = {};
      backfillHealthConsent.value = false;
      backfillAttempt = null;
      stage.value = "running";
      schedulePoll(run.value.runId, 0);
    } catch (cause) {
      failWith(cause);
    } finally {
      busy.value = false;
    }
  }

  async function declineEligibilityBackfill(): Promise<void> {
    if (
      busy.value ||
      !run.value ||
      !currentInterrupt.value?.profileVersion
    ) {
      return;
    }
    const fieldKeys = Object.keys(currentInterrupt.value.fields ?? {});
    if (!fieldKeys.length) return;
    busy.value = true;
    error.value = "";
    try {
      const request = {
        runId: run.value.runId,
        interruptId: currentInterrupt.value.interruptId,
        expectedStateVersion: Number(run.value.stateVersion),
        profileVersion: currentInterrupt.value.profileVersion,
        declineFieldKeys: fieldKeys,
      };
      backfillAttempt = stableIdempotencyAttempt(
        backfillAttempt,
        JSON.stringify(request),
        () => newKey("backfill"),
      );
      await answerEligibilityBackfill(run.value.sessionId, {
        ...request,
        idempotencyKey: backfillAttempt.key,
      });
      addMessage("user", "这些信息暂不提供");
      addMessage(
        "assistant",
        "已记录为无法确认。相关专业组不会按符合要求处理，方案将只保留仍能确认符合条件的候选。",
      );
      backfillValues.value = {};
      backfillHealthConsent.value = false;
      backfillAttempt = null;
      stage.value = "running";
      schedulePoll(run.value.runId, 0);
    } catch (cause) {
      failWith(cause);
    } finally {
      busy.value = false;
    }
  }

  function resetConversation(): void {
    clearPoll();
    stage.value = "welcome";
    messages.value = [];
    prompt.value = "";
    province.value = "";
    applicationYear.value = accountExamYear.value;
    batch.value = "";
    supportedApplicationYear.value = null;
    availableScopes.value = [];
    category.value = categoryFromSubjects(accountSubjects.value);
    score.value = null;
    subjects.value = [...accountSubjects.value];
    cityPreferences.value = serverIntakeEnabled ? [] : ["长沙"];
    intakeFormVisible.value = false;
    intakeAttempt = null;
    majorPreferences.value = [];
    riskPreference.value = "均衡";
    requiredCities.value = [];
    excludedCities.value = [];
    requiredProvinces.value = [];
    excludedProvinces.value = [];
    requiredTiers.value = [];
    requiredMajorNames.value = [];
    requiredMajorKeywords.value = [];
    excludedMajorKeywords.value = [];
    excludedMajorNames.value = [];
    excludedUniversities.value = [];
    sessionId.value = "";
    receipt.value = null;
    run.value = null;
    reportRun.value = null;
    pendingEligibilityTarget.value = null;
    manualFormalReportCollection.value = false;
    sessionRuns.value = [];
    regionClarification.value = null;
    selectedRegionPresetIds.value = [];
    selectedRegionProvinces.value = [];
    regionMode.value = null;
    backfillValues.value = {};
    backfillHealthConsent.value = false;
    globalHealthPrerequisite.value = null;
    error.value = "";
    busy.value = false;
    planSubmitAttempt = null;
    confirmAttempt = null;
    regionAttempt = null;
    backfillAttempt = null;
    globalHealthAttempt = null;
    policyClarificationAttempt = null;
    policyMode.value = false;
    manualFormalReportCollection.value = false;
    lastInterruptId = "";
    sessionStorage.removeItem(ACTIVE_RUN_KEY);
    history.replaceState({}, "", location.pathname);
  }

  function beginRegionClarification(
    clarification: RegionClarification,
    mode: "initial" | "report",
  ): void {
    if (
      regionClarification.value?.clarificationId ===
        clarification.clarificationId &&
      regionMode.value === mode
    ) {
      return;
    }
    regionClarification.value = clarification;
    regionMode.value = mode;
    selectedRegionPresetIds.value = [];
    selectedRegionProvinces.value = [];
  }

  function toggleRegionPreset(presetId: string): void {
    const clarification = regionClarification.value;
    const preset = clarification?.presets.find(
      (item) => item.id === presetId,
    );
    if (!clarification || !preset) return;
    const selected = new Set(selectedRegionProvinces.value);
    if (selectedRegionPresetIds.value.includes(presetId)) {
      selectedRegionPresetIds.value = selectedRegionPresetIds.value.filter(
        (item) => item !== presetId,
      );
      const coveredElsewhere = new Set(
        clarification.presets
          .filter((item) =>
            selectedRegionPresetIds.value.includes(item.id),
          )
          .flatMap((item) => item.provinces),
      );
      preset.provinces.forEach((province) => {
        if (!coveredElsewhere.has(province)) selected.delete(province);
      });
    } else {
      selectedRegionPresetIds.value = [
        ...selectedRegionPresetIds.value,
        presetId,
      ];
      preset.provinces.forEach((province) => selected.add(province));
    }
    selectedRegionProvinces.value = clarification.provinces.filter(
      (province) => selected.has(province),
    );
  }

  function toggleRegionProvince(province: string): void {
    const clarification = regionClarification.value;
    if (!clarification) return;
    const selected = new Set(selectedRegionProvinces.value);
    if (selected.has(province)) selected.delete(province);
    else selected.add(province);
    selectedRegionProvinces.value = clarification.provinces.filter(
      (item) => selected.has(item),
    );
    selectedRegionPresetIds.value = clarification.presets
      .filter((preset) =>
        preset.provinces.every((item) => selected.has(item)),
      )
      .map((preset) => preset.id);
  }

  async function submitRegionClarification(
    cancelRegionRestriction = false,
  ): Promise<void> {
    const clarification = regionClarification.value;
    if (!clarification || busy.value) return;
    if (!cancelRegionRestriction && !selectedRegionProvinces.value.length) {
      error.value = "请至少选择一个省份，或明确取消该地域限制。";
      return;
    }
    const answer: RegionAnswer = {
      clarificationId: clarification.clarificationId,
      provinces: cancelRegionRestriction
        ? []
        : [...selectedRegionProvinces.value],
      presetIds: cancelRegionRestriction
        ? []
        : [...selectedRegionPresetIds.value],
      catalogVersion: clarification.catalogVersion,
      cancelRegionRestriction,
    };
    const selectedText =
      clarification.operation === "require"
        ? `只看以下省份：${answer.provinces.join("、")}`
        : clarification.operation === "withdraw"
          ? `以下省份也可以：${answer.provinces.join("、")}`
          : `确认排除以下省份：${answer.provinces.join("、")}`;
    busy.value = true;
    error.value = "";
    try {
      if (regionMode.value === "initial") {
        if (
          !run.value ||
          !currentInterrupt.value?.profileVersion
        ) {
          throw new Error("地域澄清状态已失效，请刷新后重试。");
        }
        const request = {
          runId: run.value.runId,
          interruptId: currentInterrupt.value.interruptId,
          expectedStateVersion: Number(run.value.stateVersion),
          profileVersion: currentInterrupt.value.profileVersion,
          answer,
        };
        regionAttempt = stableIdempotencyAttempt(
          regionAttempt,
          JSON.stringify(request),
          () => newKey("region"),
        );
        await submitRegionAnswer(run.value.sessionId, {
          ...request,
          idempotencyKey: regionAttempt.key,
        });
        addMessage(
          "user",
          cancelRegionRestriction
            ? "先不管这个地域限制"
            : selectedText,
        );
        regionClarification.value = null;
        regionMode.value = null;
        selectedRegionPresetIds.value = [];
        selectedRegionProvinces.value = [];
        stage.value = "running";
        schedulePoll(run.value.runId, 0);
        return;
      }
      const formalRun = reportRun.value;
      if (!formalRun?.formalResult || !sessionId.value) {
        throw new Error("当前报告已失效，请重新打开后再试。");
      }
      const text = cancelRegionRestriction
        ? "先不管这个地域限制"
        : selectedText;
      addMessage("user", text);
      const request = {
        sessionId: sessionId.value,
        profile: currentProfile(),
        parentResultVersion: formalRun.formalResult.resultVersion,
        messageText: text,
        regionAnswer: answer,
      };
      regionAttempt = stableIdempotencyAttempt(
        regionAttempt,
        JSON.stringify(request),
        () => newKey("region"),
      );
      const reply = await sendConversationMessage(
        request.sessionId,
        request.profile,
        request.parentResultVersion,
        request.messageText,
        regionAttempt.key,
        request.regionAnswer,
      );
      addMessage("assistant", reply.assistantMessage);
      regionClarification.value = null;
      regionMode.value = null;
      selectedRegionPresetIds.value = [];
      selectedRegionProvinces.value = [];
      regionAttempt = null;
      if (!reply.runId) {
        stage.value = "done";
        await syncSession();
        return;
      }
      receipt.value = {
        runId: reply.runId,
        sessionId: reply.sessionId,
        status: reply.status,
      };
      run.value = null;
      lastInterruptId = "";
      stage.value = "running";
      schedulePoll(reply.runId, 0);
    } catch (cause) {
      failWith(cause);
    } finally {
      busy.value = false;
    }
  }

  async function openHistory(entry: SessionSummary): Promise<void> {
    clearPoll();
    busy.value = true;
    error.value = "";
    sessionId.value = entry.sessionId;
    lastInterruptId = "";
    intakeFormVisible.value = false;
    globalHealthPrerequisite.value = null;
    intakeAttempt = null;
    planSubmitAttempt = null;
    confirmAttempt = null;
    regionAttempt = null;
    backfillAttempt = null;
    globalHealthAttempt = null;
    policyClarificationAttempt = null;
    policyMode.value = false;
    pendingEligibilityTarget.value = null;
    manualFormalReportCollection.value = false;
    const url = new URL(location.href);
    url.searchParams.set("session", entry.sessionId);
    if (entry.latestRunId) url.searchParams.set("run", entry.latestRunId);
    else url.searchParams.delete("run");
    history.replaceState({}, "", url);
    try {
      const detail = await getSession(entry.sessionId);
      sessionRuns.value = detail.runs;
      messages.value = toChatMessages(detail.messages);
      restoreProfile(detail.profileFields);
      reportRun.value = null;

      const formalRuns = detail.runs.filter(
        (item) =>
          item.resultKind === "V1_FORMAL" &&
          item.state === "SUCCEEDED" &&
          item.resultVersion,
      );
      const latestFormal = formalRuns.at(-1);
      if (latestFormal) {
        const formalRun = await getRun(latestFormal.runId);
        if (formalRun.personalizedContentBlocked) {
          reportRun.value = null;
          clearPoll();
          stage.value = "blocked";
          error.value = "";
          await loadGlobalHealthPrerequisite();
          return;
        }
        reportRun.value = formalRun;
      }
      const latestRun =
        detail.runs.find((item) => item.runId === entry.latestRunId) ??
        detail.runs.at(-1);
      if (!latestRun) {
        stage.value = "welcome";
        return;
      }
      policyMode.value = latestRun.taskKind === "POLICY_QA";
      receipt.value = {
        runId: latestRun.runId,
        sessionId: entry.sessionId,
        status: "accepted",
      };
      if (
        latestRun.state === "QUEUED" ||
        latestRun.state === "RUNNING" ||
        latestRun.state === "WAITING_HITL"
      ) {
        stage.value = "running";
        await refreshRun(latestRun.runId);
        if (
          stage.value === "running" ||
          stage.value === "intake" ||
          stage.value === "confirm" ||
          stage.value === "backfill"
        ) {
          schedulePoll(latestRun.runId, 0);
        }
      } else if (latestRun.state === "SUCCEEDED") {
        stage.value = "done";
        await refreshRun(latestRun.runId);
      } else if (latestRun.state === "BLOCKED") {
        stage.value = "blocked";
        reportRun.value = null;
        await refreshRun(latestRun.runId);
      } else {
        if (run.value?.runId === latestRun.runId) {
          stage.value = "failed";
          error.value = terminalErrorMessage(
            run.value.terminalReason,
            run.value.state,
          );
        } else {
          await refreshRun(latestRun.runId);
        }
      }
    } catch (cause) {
      failWith(cause);
    } finally {
      busy.value = false;
    }
  }

  function failWith(
    cause: unknown,
    messageOverride?: string,
  ): void {
    clearPoll();
    stage.value = "failed";
    error.value = messageOverride || errorMessage(cause);
    busy.value = false;
  }

  function ensureEventStream(current: RunView): void {
    if (stream?.runId === current.runId) return;
    if (
      !serverIntakeEnabled &&
      !current.currentInterrupt?.intakeParse &&
      !current.currentInterrupt?.profileVersion &&
      current.currentInterrupt?.kind !==
        "GLOBAL_HEALTH_PREREQUISITE"
    ) {
      return;
    }
    stream?.controller.abort();
    const controller = new AbortController();
    stream = { runId: current.runId, controller };
    void subscribeRunEvents({
      runId: current.runId, afterEventSeq: 0, signal: controller.signal,
      onEvent(event) {
        // 事件仅唤醒权威快照读取；重复或落后的事件不能应用画像或确认。
        if (controller.signal.aborted || receipt.value?.runId !== event.runId) return;
        if (Number(event.stateVersion) > Number(run.value?.stateVersion ?? 0)) {
          schedulePoll(event.runId, 0);
        }
      },
      // 断流不宣告任务失败；既有快照轮询继续恢复，流内部按游标重连。
    });
  }

  function schedulePoll(runId: string, delay = 650): void {
    if (disposed || receipt.value?.runId !== runId) return;
    clearPoll(false);
    pollTimer = window.setTimeout(async () => {
      await refreshRun(runId);
      if (
        !disposed && receipt.value?.runId === runId &&
        ["running", "intake", "confirm", "backfill", "region"].includes(stage.value)
      ) {
        schedulePoll(runId);
      }
    }, delay);
  }

  function clearPoll(stopStream = true): void {
    if (pollTimer !== null) {
      window.clearTimeout(pollTimer);
      pollTimer = null;
    }
    if (stopStream) {
      stream?.controller.abort();
      stream = null;
    }
  }

  function rememberRun(current: CreatePlanReply): void {
    sessionStorage.setItem(ACTIVE_RUN_KEY, current.runId);
    const url = new URL(location.href);
    url.searchParams.set("session", current.sessionId);
    url.searchParams.set("run", current.runId);
    history.replaceState({}, "", url);
  }

  async function loadHistory(): Promise<void> {
    try {
      historyEntries.value = await listSessions();
    } catch (cause) {
      if (historyEntries.value.length === 0) {
        error.value = errorMessage(cause);
      }
    }
  }

  async function restore(): Promise<void> {
    await loadHistory();
    const runId =
      new URL(location.href).searchParams.get("run") ||
      sessionStorage.getItem(ACTIVE_RUN_KEY);
    const sessionFromUrl = new URL(location.href).searchParams.get("session");
    if (!runId && !sessionFromUrl) return;
    stage.value = "running";
    if (runId) {
      receipt.value = {
        runId,
        sessionId: sessionFromUrl || "",
        status: "accepted",
      };
    }
    if (sessionFromUrl) {
      const entry =
        historyEntries.value.find(
          (item) => item.sessionId === sessionFromUrl,
        ) ??
        ({
          sessionId: sessionFromUrl,
          title: "正在恢复对话",
          latestRunId: runId ?? undefined,
          latestState: "RUNNING",
          runCount: 0,
        } satisfies SessionSummary);
      await openHistory(entry);
      return;
    }
    if (!runId) return;
    const current = await getRun(runId);
    const entry =
      historyEntries.value.find(
        (item) => item.sessionId === current.sessionId,
      ) ??
      ({
        sessionId: current.sessionId,
        title: "正在恢复对话",
        latestRunId: runId,
        latestState: current.state,
        runCount: 1,
      } satisfies SessionSummary);
    await openHistory(entry);
  }

  onMounted(() => {
    void (async () => {
      await loadExamContext();
      await restore();
    })();
  });
  onScopeDispose(() => {
    disposed = true;
    clearPoll();
  });

  return reactive({
    stage,
    messages,
    prompt,
    province,
    applicationYear,
    examContextReady,
    examContextMissing,
    batch,
    supportedApplicationYear,
    availableScopes,
    availableProvinces,
    availableBatches,
    category,
    score,
    subjects,
    cityPreferences,
    majorPreferences,
    riskPreference,
    requiredCities,
    excludedCities,
    requiredProvinces,
    excludedProvinces,
    requiredTiers,
    requiredMajorNames,
    requiredMajorKeywords,
    excludedMajorKeywords,
    excludedMajorNames,
    excludedUniversities,
    sessionId,
    receipt,
    run,
    reportRun,
    askExplanationFollowUp,
    applyExplanationAction,
    applyPolicyAnswerAction,
    policyMode,
    sessionRuns,
    regionClarification,
    selectedRegionPresetIds,
    selectedRegionProvinces,
    backfillValues,
    backfillHealthConsent,
    backfillFields,
    globalHealthPrerequisite,
    busy,
    error,
    historyEntries,
    currentInterrupt,
    canAnswerIntake,
    intakeFormVisible,
    submitIntakeForm,
    profileReady,
    profileFields,
    allSubjects: ALL_SUBJECTS,
    startConversation,
    startPolicyQuery,
    sendPrompt,
    chooseProvince,
    chooseCategory,
    chooseBatch,
    submitScore,
    toggleSubject,
    submitSubjects,
    togglePreference,
    finishPreferences,
    confirmProfileCard,
    submitGlobalHealthPrerequisite,
    submitEligibilityBackfill,
    declineEligibilityBackfill,
    toggleRegionPreset,
    toggleRegionProvince,
    submitRegionClarification,
    resetConversation,
    openHistory,
    refreshRun,
  });
}

function parseProfileText(text: string): {
  category: Category | null;
  score: number | null;
  subjects: string[];
  interests: string[];
  requiredMajorNames: string[];
} {
  const category = /(?:历史类|首选历史)/.test(text)
    ? "历史类"
    : /(?:物理类|首选物理)/.test(text)
      ? "物理类"
      : null;
  const scoreMatch = text.match(/(?:^|\D)(\d{2,3})(?:\s*分|\D|$)/);
  const parsedScore = scoreMatch ? Number(scoreMatch[1]) : null;
  const score =
    parsedScore !== null && parsedScore >= 0 && parsedScore <= 750
      ? parsedScore
      : null;
  const directCombination: Record<string, string[]> = {
    物化生: ["物理", "化学", "生物"],
    物化政: ["物理", "化学", "政治"],
    物化地: ["物理", "化学", "地理"],
    史政地: ["历史", "政治", "地理"],
    史政生: ["历史", "政治", "生物"],
    史地生: ["历史", "地理", "生物"],
  };
  let subjects: string[] = [];
  for (const [key, value] of Object.entries(directCombination)) {
    if (text.includes(key)) {
      subjects = value;
      break;
    }
  }
  if (
    subjects.length === 0 &&
    /(?:选科|选的是|选了|组合|首选|再选)/.test(text)
  ) {
    subjects = ALL_SUBJECTS.filter((subject) => text.includes(subject));
  }
  const interests: string[] = [];
  const exactOnly = /只看|只想|想看|只学|只读|只考虑|仅限/.test(text);
  if (
    /想学|想读|想报|喜欢|感兴趣|兴趣|优先/.test(text) ||
    exactOnly
  ) {
    for (const major of [
      ...PHYSICS_RELATED_MAJORS,
      "康复物理治疗",
      "地球物理学类",
      "计算机科学与技术",
      "电子信息工程",
      "自动化",
    ]) {
      if (text.includes(major)) interests.push(major);
    }
    if (interests.length === 0 && text.includes("计算机")) {
      interests.push("计算机科学与技术");
    }
    if (interests.length === 0 && text.includes("电子信息")) {
      interests.push("电子信息工程");
    }
    if (interests.includes("物理")) {
      interests.splice(
        interests.indexOf("物理"),
        1,
        "物理学",
      );
    }
  }
  return {
    category,
    score,
    subjects: subjects.slice(0, 3),
    interests,
    requiredMajorNames: exactOnly ? interests : [],
  };
}

function errorMessage(cause: unknown): string {
  if (cause instanceof GatewayError) {
    if (cause.status === 401) {
      return "登录已失效，请重新登录。";
    }
    if (cause.message.includes("SPECIAL_PLAN_UNSUPPORTED")) {
      return "当前版本暂不支持艺术类、体育类、定向类招生，以及国家专项、地方专项和高校专项计划。请确认是否改看普通本科计划后重新生成。";
    }
    if (cause.message.includes("ACCOUNT_EXAM_CONTEXT_REQUIRED")) {
      return "请先在账户设置中填写高考年份和选科组合，再开始生成推荐或查询招生章程。";
    }
    if (cause.message.includes("APPLICATION_YEAR_UNSUPPORTED")) {
      return "当前系统不支持账户中设置的高考年份。本次对话已结束，请到账户设置修改高考年份后再试。";
    }
    if (cause.message.includes("EXAM_CONTEXT_INVALID")) {
      return "高考信息填写不合法，请到账户设置中重新选择高考年份、首选科目和两门再选科目。";
    }
    if (cause.message.includes("RELEASE_SCOPE_UNAVAILABLE")) {
      return "当前选择的省份、年份、科类或批次缺少可用招生计划或规则数据，请核对报考范围后重试。";
    }
    if (cause.message.includes("EXPLAIN_RESULT_IN_PROGRESS")) {
      return "当前还有一条报告解释正在生成，请稍后再次提问。";
    }
    if (cause.message.includes("PARENT_RESULT_STALE")) {
      return "当前报告已失效或被新版本替代，请刷新并使用最新报告继续追问。";
    }
    if (cause.message.includes("RELEASE_REVOKED")) {
      return "当前报告所依据的数据版本已撤销，不能继续解释；请重新生成方案。";
    }
    if (
      cause.message.includes("PARENT_RESULT_FORBIDDEN") ||
      cause.message.includes("RUN_FORBIDDEN")
    ) {
      return "无权访问该报告或会话。";
    }
    return `${cause.status}: ${cause.message}`;
  }
  return cause instanceof Error ? cause.message : String(cause);
}

function terminalErrorMessage(
  reason: string | undefined,
  state: string,
): string {
  switch (reason) {
    case "SCORE_BELOW_CONTROL_LINE":
      return "分数低于当前报考范围的本科批控制线，请检查分数或报考范围后重新开始。";
    case "SCORE_ABOVE_MAX":
      return "分数超过 750 分上限，请检查输入后重新开始。";
    case "INVALID_SUBJECTS":
      return "选科组合与科类不一致，请重新选择一门首选和两门再选科目。";
    case "NO_RELIABLE_DATA":
      return "当前选择的省份、年份、科类或批次没有完整可用的历史录取或招生计划数据，无法生成可核验方案。";
    case "RULE_COVERAGE_BLOCKED":
      return "当前候选院校缺少完整的资格规则覆盖，暂时无法生成可核验方案。请先完成相关院校招生章程的规则审核，或调整报考范围后重试。";
    case "MISSING_ENROLLMENT_PLAN":
      return "当前选择的省份、年份、科类或批次没有可用招生计划，无法生成方案。";
    case "TARGET_ALLOCATION_UNSATISFIED":
      return "当前画像下没有更多目标档候选，已保留原报告。请放宽城市、专业或其他硬筛选后重试。";
    case "VALIDATION_FAILED":
      return "结果未通过安全校验，本次不会展示未经核验的志愿方案。";
    case "DEPENDENCY_UNAVAILABLE":
      return "算法或数据处理服务暂时不可用，请稍后重新尝试。";
    case "RELEASE_REVOKED":
      return "本次使用的数据版本已撤销，请重新开始生成。";
    case "GLOBAL_HEALTH_POLICY_UNAVAILABLE":
      return "当前没有可用且已审核的全国体检政策基线，系统无法完成健康前置核验，因此不会生成个性化推荐。";
    case "GLOBAL_HEALTH_PREREQUISITE_STOPPED":
      return "系统当前无法完成体检与录取资格核验，本次不会生成个性化推荐。";
    case "HITL_TIMEOUT":
      return "画像确认已超时，请重新开始生成。";
    default:
      return reason
        ? `任务未完成（${reason}）`
        : state === "CANCELLED"
          ? "任务已取消。"
          : "任务未完成，请重新开始。";
  }
}

export type ConversationState = ReturnType<typeof useConversation>;
export type { SessionSummary, InterruptView };
