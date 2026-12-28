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

  it("提供分档依据、概率依据、数据质量风险和算法版本的查看入口", () => {
    const wrapper = mountCard();
    const details = wrapper.get("details.candidate-basis");

    expect(details.get("summary").text()).toContain("查看分档依据");
    expect(details.text()).toContain("分档依据");
    expect(details.text()).toContain("策略分档：稳");
    expect(details.text()).toContain("冲档 ≥ 20%");
    expect(details.text()).toContain("稳档 ≥ 50%");
    expect(details.text()).toContain("保档 ≥ 80%");
    expect(details.text()).toContain("概率依据");
    expect(details.text()).toContain("原始概率 100%");
    expect(details.text()).toContain("有效历史年份：2024");
    expect(details.text()).toContain("缺失历史年份：2022、2023");
    expect(details.text()).toContain("2024 年命中强度 1.00");
    expect(details.text()).toContain("时效权重 1.00");
    expect(details.text()).toContain("数据质量风险");
    expect(details.text()).toContain("缺失历史年份");
    expect(details.text()).toContain("算法版本");
    expect(details.text()).toContain("weighted-hit-v2");
    expect(details.text()).toContain("weighted-hit-v2-defaults");
  });

  it("旧报告缺少新字段时安全降级并明确提示没有分档依据", () => {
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

    expect(wrapper.text()).toContain("该报告未记录分档依据");
    expect(wrapper.text()).toContain("历史估计概率");
    expect(wrapper.text()).toContain("估计可信度未记录");
    expect(wrapper.find("details.candidate-basis").exists()).toBe(false);
  });

  it("旧报告收到空数组和空字符串字段时仍提示没有分档依据", () => {
    const legacyCandidate = {
      sectionKey: "candidate:1002|（102）",
      title: "2. 北京工业大学（102）专业组",
      probability: "75",
      probabilityValue: 75,
      tier: "稳" as const,
      planCount: "20",
      estimationConfidence: "",
      dataQualityRisks: [],
      probabilityAlgorithmVersion: "",
      probabilityParameterVersion: "",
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

    expect(wrapper.text()).toContain("该报告未记录分档依据");
    expect(wrapper.find("details.candidate-basis").exists()).toBe(false);
  });

  it("新增字段只返回部分内容时安全降级且页面不崩溃", () => {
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

    expect(wrapper.text()).toContain("查看分档依据");
    expect(wrapper.text()).toContain("分档依据");
    expect(wrapper.text()).toContain("概率依据");
    expect(wrapper.text()).toContain("数据质量风险");
    expect(wrapper.text()).toContain("未记录");
    expect(wrapper.text()).toContain("缺失历史年份");
  });

  it("展示服务端初始追问并在点击时发出 followUp", async () => {
    const wrapper = mountCard({
      suggestedFollowups: [
        "这份方案最重要的风险提示是什么？",
        "北京工业大学 203专业组有哪些资格限制？",
      ],
    });

    const section = wrapper.get(".result-followups");
    expect(section.text()).toContain("你可以继续问我");
    const buttons = section.findAll(".result-followup");
    expect(buttons.map((button) => button.text())).toEqual([
      "这份方案最重要的风险提示是什么？",
      "北京工业大学 203专业组有哪些资格限制？",
    ]);
    await buttons[1]!.trigger("click");
    expect(wrapper.emitted("followUp")?.[0]).toEqual([
      "北京工业大学 203专业组有哪些资格限制？",
    ]);
  });
});
