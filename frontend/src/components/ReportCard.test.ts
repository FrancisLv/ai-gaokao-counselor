import { mount } from "@vue/test-utils";
import { describe, expect, it } from "vitest";

import type { RunView } from "../api/types";
import ReportCard from "./ReportCard.vue";

function reportRun(): RunView {
  return {
    runId: "run-formal",
    sessionId: "session-1",
    taskKind: "GENERATE_PLAN",
    state: "SUCCEEDED",
    stage: "FORMAL_READY",
    stateVersion: 5,
    releaseId: "release-2025",
    formalResult: {
      resultVersion: "result-formal",
      resultKind: "V1_FORMAL",
      releaseId: "release-2025",
      confirmedProfileVersion: "profile-1",
      verificationStatus: "PASS",
      citationCoverage: 1,
      resultState: "ACTIVE",
      disclaimer: "历史估计仅供参考，不构成录取保证。",
      riskNotice: "历史估计仅供参考，不构成录取保证。",
      noAdmissionGuarantee: "不保证录取。",
      report: {
        reportVersion: "m5b-report-v1",
        generationMode: "DETERMINISTIC",
        claimIds: [],
        unverifiedFacts: [],
        sections: [],
      },
    },
  };
}

function stableCandidate() {
  return {
    sectionKey: "candidate:1001|（203）",
    title: "1. 北京工业大学（203）专业组",
    probability: "99",
    probabilityValue: 99,
    tier: "稳" as const,
    planCount: "18",
    history: [
      {
        year: 2024,
        minScore: 627,
        minRank: 17398,
        mappingMethod: "EXACT_CODE",
        mappingConfidence: 1,
      },
    ],
    historicalEstimationProbability: 0.99,
    estimationConfidence: "低",
    dataQualityRisks: ["MISSING_HISTORY_YEARS"],
    probabilityAlgorithmVersion: "weighted-hit-v2",
    probabilityParameterVersion: "weighted-hit-v2-defaults",
    probabilityBasis: {
      rawProbability: 1,
      years: [
        {
          year: 2024,
          historyPercentile: 0.1,
          difference: 0.08,
          hitStrength: 1,
          timeWeight: 1,
          critical: false,
          mappingMethod: "EXACT_CODE",
          mappingConfidence: 1,
        },
      ],
      validYears: [2024],
      missingYears: [2022, 2023],
      windowYears: 3,
      decayFactor: 0.7,
      criticalMargin: 0.002,
      hitStrengthBandWidth: 0.02,
      rushThreshold: 0.2,
      stableThreshold: 0.5,
      safeThreshold: 0.8,
      minSafeGuardYears: 2,
      minMappingConfidence: 0.8,
      highConfidenceYears: 3,
      reportYear: 2025,
    },
    strategyTierGate: {
      safeTierEligible: false,
      safeGuardEligible: false,
      blockingReasons: ["INSUFFICIENT_HISTORY_YEARS"],
    },
    strategyTierBasis: {
      strategyTier: "稳",
      historicalEstimationProbability: 0.99,
      estimationConfidence: "低",
      probabilityAlgorithmVersion: "weighted-hit-v2",
      probabilityParameterVersion: "weighted-hit-v2-defaults",
      thresholds: {
        rushMin: 0.2,
        stableMin: 0.5,
        safeMin: 0.8,
      },
      gate: {
        safeTierEligible: false,
        safeGuardEligible: false,
        blockingReasons: ["INSUFFICIENT_HISTORY_YEARS"],
      },
    },
  };
}

describe("ReportCard", () => {
  function mountCard(
    extraProps: { suggestedFollowups?: string[] } = {},
  ) {
    return mount(ReportCard, {
      props: {
        reportRun: reportRun(),
        tierGroups: [
          {
            tier: "冲",
            label: "冲刺",
            className: "rush",
            total: 0,
            schools: [],
          },
          {
            tier: "稳",
            label: "稳妥",
            className: "stable",
            total: 1,
            schools: [stableCandidate()],
          },
          {
            tier: "保",
            label: "保底",
            className: "safe",
            total: 0,
            schools: [],
          },
        ],
        formalVersions: [],
        ...extraProps,
      },
    });
  }

  it("分别展示历史估计概率和估计可信度", () => {
    const wrapper = mountCard();
    const row = wrapper.get(".preview-school-link");
    expect(row.text()).toMatch(/历史估计概率\s*99%/);
    expect(row.text()).toMatch(/估计可信度\s*低/);
    expect(row.findAll(".candidate-metric")).toHaveLength(2);
  });

  it("不向用户展示分档依据和内部计算明细", () => {
    const wrapper = mountCard();

    expect(wrapper.find("details.candidate-basis").exists()).toBe(false);
    expect(wrapper.text()).not.toContain("查看分档依据");
    expect(wrapper.text()).not.toContain("命中强度");
    expect(wrapper.text()).not.toContain("时效权重");
    expect(wrapper.text()).not.toContain("算法版本");
    expect(wrapper.text()).not.toContain("weighted-hit-v2");
    expect(wrapper.text()).toContain("仅 1 年有效历史，估计可信度低");
    expect(wrapper.text()).toContain("最高仅作为稳档参考");
  });

  it("旧报告仍展示概率与可信度，但不再补写分档依据提示", () => {
    const legacyCandidate = {
      sectionKey: "candidate:1002|（102）",
      title: "2. 北京工业大学（102）专业组",
      probability: "75",
      probabilityValue: 75,
      tier: "稳" as const,
      planCount: "20",
      history: [
        {
          year: 2024,
          minScore: 620,
          minRank: 11707,
        },
      ],
    };
    const wrapper = mount(ReportCard, {
      props: {
        reportRun: reportRun(),
        tierGroups: [
          {
            tier: "冲",
            label: "冲刺",
            className: "rush",
            total: 0,
            schools: [],
          },
          {
            tier: "稳",
            label: "稳妥",
            className: "stable",
            total: 1,
            schools: [legacyCandidate],
          },
          {
            tier: "保",
            label: "保底",
            className: "safe",
            total: 0,
            schools: [],
          },
        ],
        formalVersions: [],
      },
    });

    expect(wrapper.text()).toContain("历史估计概率");
    expect(wrapper.text()).toContain("估计可信度未记录");
    expect(wrapper.find("details.candidate-basis").exists()).toBe(false);
    expect(wrapper.text()).not.toContain("该报告未记录分档依据");
  });

  it("依据字段只返回部分内容时安全忽略且页面不崩溃", () => {
    const partialCandidate = {
      ...stableCandidate(),
      probabilityAlgorithmVersion: "",
      probabilityParameterVersion: "",
      probabilityBasis: {
        rawProbability: 0.99,
      },
      strategyTierBasis: {
        strategyTier: "稳",
      },
    };
    const wrapper = mount(ReportCard, {
      props: {
        reportRun: reportRun(),
        tierGroups: [
          {
            tier: "冲",
            label: "冲刺",
            className: "rush",
            total: 0,
            schools: [],
          },
          {
            tier: "稳",
            label: "稳妥",
            className: "stable",
            total: 1,
            schools: [partialCandidate],
          },
          {
            tier: "保",
            label: "保底",
            className: "safe",
            total: 0,
            schools: [],
          },
        ],
        formalVersions: [],
      },
    });

    expect(wrapper.text()).toContain("历史估计概率");
    expect(wrapper.text()).toContain("估计可信度低");
    expect(wrapper.find("details.candidate-basis").exists()).toBe(false);
    expect(wrapper.text()).not.toContain("查看分档依据");
  });

  it("展示服务端初始追问并在点击时发出 followUp", async () => {
    const wrapper = mountCard({
      suggestedFollowups: [
        "北京工业大学 203专业组的录取风险是什么？",
        "北京工业大学 203专业组有哪些资格限制？",
      ],
    });

    const section = wrapper.get(".result-followups");
    expect(section.text()).toContain("你可以继续问我");
    const buttons = section.findAll(".result-followup");
    expect(buttons.map((button) => button.text())).toEqual([
      "北京工业大学 203专业组的录取风险是什么？",
      "北京工业大学 203专业组有哪些资格限制？",
    ]);
    const reportOrder = wrapper.findAll(
      ".preview-tier, .result-footer, .result-followups",
    );
    expect(reportOrder.at(-1)?.classes()).toContain("result-followups");
    expect(
      reportOrder.findIndex((element) =>
        element.classes().includes("result-footer"),
      ),
    ).toBeLessThan(
      reportOrder.findIndex((element) =>
        element.classes().includes("result-followups"),
      ),
    );
    await buttons[1]!.trigger("click");
    expect(wrapper.emitted("followUp")?.[0]).toEqual([
      "北京工业大学 203专业组有哪些资格限制？",
    ]);
  });

  it("聊天结果卡展示点名专业组的资格核验入口", () => {
    const run = reportRun();
    run.formalResult!.report.sections = [
      {
        sectionKey: "qualification",
        title: "资格核验",
        body: "仅按当前填写信息核验，最终以学校和招生考试机构审核为准。",
        citations: [],
        qualificationResults: [
          {
            candidateRef: "candidate:1001|203",
            universityCode: "1001",
            universityId: 1001,
            universityName: "北京工业大学",
            majorGroup: "203",
            schoolId: "school-1001",
            status: "PASS_PARTIAL",
            reasonDetails: ["部分专业不满足硬性资格要求"],
            recommended: false,
            pendingTarget: true,
          },
        ],
      },
    ];
    const wrapper = mount(ReportCard, {
      props: {
        reportRun: run,
        tierGroups: [],
        formalVersions: [],
      },
    });

    const section = wrapper.get(".result-qualification");
    expect(section.text()).toContain("北京工业大学 203专业组");
    expect(section.text()).toContain("待核验专业组 · 非推荐候选");
    expect(section.text()).toContain("部分专业不满足硬性要求");
    expect(section.text()).toContain(
      "查看完整报告中的资格核验",
    );
    expect(section.get("a[target='_blank']").attributes("href"))
      .toContain("#qualification");
  });
});
