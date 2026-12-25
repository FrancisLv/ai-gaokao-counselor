import { describe, expect, it } from "vitest";

import {
  advisoryAffectedMajorCount,
  canExportPdf,
  candidateBasisRows,
  candidateProbabilityLabel,
  candidateSections,
  candidateTierGroups,
  candidateIntroduction,
  pdfExportLabel,
  pdfFilename,
  rankPercentile,
  reportVerificationLabel,
  riskNoticeParagraphs,
  renderHistoricalScope,
  visibleMajorAdvisories,
} from "./model";
import type { CandidateSection } from "./model";
import type { FormalReportSection, RunView } from "../api/types";

describe("历史范围展示", () => {
  it("普通报告不添加历史清单", () => {
    expect(renderHistoricalScope()).toBe("");
  });

  it("报告与 PDF 使用同一冻结范围，并转义来源文本", () => {
    const html = renderHistoricalScope({
      schemaVersion: 1, releaseId: "rel-demo", province: "湖南",
      applicationYear: 2025, category: "物理类", batch: "本科批",
      historyYears: [2022, 2023, 2024], rankPopulationScope: "FULL_PROVINCE",
      retrievalAsOf: "2025-06-30", sourceReleaseIds: ["source"],
      schools: [{ universityId: "1", name: "<script>测试</script>", majorGroups: ["（101）"] }],
      notice: "内部演示，不保证录取。",
    });
    expect(html).toContain("2025 历史参考、限定院校范围");
    expect(html).toContain("2022、2023、2024");
    expect(html).toContain("2025-06-30");
    expect(html).toContain("冻结版本：rel-demo");
    expect(html).toContain("来源版本：source");
    expect(html).toContain("&lt;script&gt;测试&lt;/script&gt;：（101）");
    expect(html).not.toContain("<script>");
  });
});

describe("风险提示段落", () => {
  const risk =
    "录取概率为历史估计，存在滑档风险；含硬性资格不合格专业的院校专业组已整组排除。";
  const disclaimer =
    "本方案仅供志愿参考，不构成录取保证。若专业适用绘画基础要求，判断依据为考生自述，最终录取仍以学校审核为准。";

  it("does not repeat a disclaimer already contained in the risk section", () => {
    expect(
      riskNoticeParagraphs(
        `${risk}${disclaimer}不保证录取。`,
        disclaimer,
      ),
    ).toEqual([`${risk}${disclaimer}不保证录取。`]);
  });

  it("appends the top-level disclaimer for legacy reports that omit it", () => {
    expect(riskNoticeParagraphs(risk, disclaimer)).toEqual([
      risk,
      disclaimer,
    ]);
  });
});

describe("candidateIntroduction", () => {
  it("keeps the current-year majors and plan without repeating history facts", () => {
    const introduction = candidateIntroduction({
      body:
        "院校：中南大学 03专业组，院校代码 1001。" +
        "专业：计算机科学（080901）。" +
        "录取概率约 34%，策略分档：冲，招生计划数：12，" +
        "专业组历史录取参考：2022年：最低录取分 630 分，最低位次 6100 名；" +
        "2023年：暂无数据；2024年：最低录取分 624 分，最低位次 6798 名；" +
        "有效历史年份 2/3。样本年份为 2022、2023、2024。" +
        "概率为历史估计，不构成录取保证。" +
        "该专业组适合继续核对组内专业限制。",
    });

    expect(introduction).toBe(
      "专业：计算机科学（080901）。招生计划数：12 人。" +
        "该专业组适合继续核对组内专业限制。",
    );
    expect(introduction).not.toMatch(/2022|2023|2024|630|6100|624|6798/);
  });
});

describe("完整报告的概率与分档依据", () => {
  const run = (sections: Array<Record<string, unknown>>): RunView =>
    ({
      runId: "run-1",
      sessionId: "session-1",
      taskKind: "GENERATE_PLAN",
      state: "SUCCEEDED",
      stage: "DONE",
      stateVersion: 1,
      releaseId: "rel-v1",
      formalResult: {
        resultVersion: "result-1",
        resultKind: "V1_FORMAL",
        releaseId: "rel-v1",
        confirmedProfileVersion: "profile-1",
        verificationStatus: "PASS",
        citationCoverage: 1,
        resultState: "ACTIVE",
        disclaimer: "",
        riskNotice: "",
        noAdmissionGuarantee: "",
        report: {
          reportVersion: "m5b-report-v1",
          generationMode: "DETERMINISTIC",
          claimIds: [],
          unverifiedFacts: [],
          sections: sections as unknown as FormalReportSection[],
        },
      },
    }) as RunView;

  it("读取结构化历史估计概率、可信度和完整依据，而不是解析旧正文", () => {
    const view = run([
          {
            sectionKey: "candidate:5001|（203）",
            title: "1. 北京工业大学（203）专业组",
            body: "旧正文没有这些字段。",
            citations: [],
            probability: 0.99,
            historicalEstimationProbability: 0.99,
            strategyTier: "稳",
            estimationConfidence: "低",
            dataQualityRisks: ["MISSING_HISTORY_YEARS"],
            probabilityAlgorithmVersion: "weighted-hit-v2",
            probabilityParameterVersion: "weighted-hit-v2-defaults",
            probabilityBasis: {
              rawProbability: 1,
              validYears: [2024],
              missingYears: [2022, 2023],
              windowYears: 3,
              rushThreshold: 0.2,
              stableThreshold: 0.5,
              safeThreshold: 0.8,
              years: [
                {
                  year: 2024,
                  hitStrength: 1,
                  timeWeight: 1,
                  mappingConfidence: 1,
                },
              ],
            },
            strategyTierBasis: {
              strategyTier: "稳",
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
          },
    ]);
    const candidate = candidateSections(view)[0];

    expect(candidate.probability).toBe("99");
    expect(candidate.probabilityValue).toBe(99);
    expect(candidate.tier).toBe("稳");
    expect(candidateProbabilityLabel(candidate)).toBe("历史估计概率");
    expect(candidateBasisRows(candidate)).toEqual(
      expect.arrayContaining([
        { label: "估计可信度", value: "低" },
        expect.objectContaining({
          label: "分档阈值",
          value: expect.stringContaining("冲 20%"),
        }),
        expect.objectContaining({
          label: "数据质量风险",
          value: "缺失历史年份",
        }),
        expect.objectContaining({
          label: "算法版本",
          value: "weighted-hit-v2 / weighted-hit-v2-defaults",
        }),
        expect.objectContaining({
          label: "逐年命中强度与权重",
          value: expect.stringContaining("2024"),
        }),
      ]),
    );
  });

  it("主展示概率按 Math.round 取整到半值上方", () => {
    const view = run([
      {
        sectionKey: "candidate:5001|（203）",
        title: "北京工业大学（203）专业组",
        body: "历史估计概率约 70%，策略分档：稳。",
        citations: [],
        history: [],
        planCount: 18,
        probability: 0.705,
        historicalEstimationProbability: 0.705,
        strategyTier: "稳",
      },
    ]);

    const candidate = candidateSections(view)[0];
    expect(candidate.probability).toBe("71");
    expect(candidate.probabilityValue).toBe(71);
  });

  it("旧报告保留原概率并明确提示分档依据缺失", () => {
    const view = run([
          {
            sectionKey: "candidate:4001|01",
            title: "1. 北京科技大学 01专业组",
            body: "录取概率约 75%，策略分档：稳。",
            citations: [],
            probabilityAlgorithmVersion: "weighted-hit-v1",
          },
    ]);
    const candidate = candidateSections(view)[0];

    expect(candidate.probability).toBe("75");
    expect(candidate.tier).toBe("稳");
    expect(candidateProbabilityLabel(candidate)).toBe(
      "专业组录取概率",
    );
    expect(candidateBasisRows(candidate)).toEqual([
      { label: "分档依据", value: "该报告未记录分档依据" },
    ]);
  });
});

describe("report verification", () => {
  it("uses a user-facing verification label without exposing coverage math", () => {
    expect(reportVerificationLabel("PASS")).toBe("已通过");
    expect(reportVerificationLabel("BLOCKED")).toBe("请查看说明");
  });
});

describe("candidate tier groups", () => {
  it("shows every candidate group in ascending admission probability order", () => {
    const candidate = (
      universityCode: string,
      majorGroup: string,
      probability: number,
      finalRank: number,
    ): CandidateSection => ({
      sectionKey: `candidate:${universityCode}|${majorGroup}`,
      title: `${finalRank}. ${universityCode} ${majorGroup}专业组`,
      body: `录取概率约 ${probability}%，策略分档：冲。`,
      citations: [],
      probability: String(probability),
      probabilityValue: probability,
      tier: "冲",
      planCount: "10",
      history: [],
      universityCode,
      majorGroup,
      finalRank,
    });
    const candidates = [
      candidate("1109", "204", 41, 34),
      candidate("3702", "113", 29, 35),
      candidate("3702", "208", 29, 36),
      candidate("3702", "210", 21, 37),
      candidate("4308", "104", 22, 38),
    ];

    const rushSchools =
      candidateTierGroups(candidates).find((group) => group.tier === "冲")
        ?.schools ?? [];

    expect(rushSchools.map((school) => school.sectionKey)).toEqual([
      "candidate:3702|210",
      "candidate:4308|104",
      "candidate:3702|113",
      "candidate:3702|208",
      "candidate:1109|204",
    ]);
  });

  it("preserves non-blocking advisory summaries and major warnings", () => {
    const section: CandidateSection = {
      sectionKey: "candidate:4305|01",
      title: "1. 4305 01专业组",
      body: "录取概率约 60%，策略分档：稳。",
      citations: [],
      probability: "60",
      probabilityValue: 60,
      tier: "稳",
      planCount: "10",
      history: [],
      universityCode: "4305",
      majorGroup: "01",
      finalRank: 1,
      advisorySummary: {
        affectedMajorCount: 1,
        advisoryCount: 1,
      },
      majors: [
        {
          majorCode: "11",
          majorName: "农学",
          subjectReq: "首选物理",
          duration: "四年",
          probabilityDataYears: 1,
          recommended: true,
          recommendationRank: 1,
          selectable: true,
          unavailableReason: "",
          advisories: [
            {
              advisoryId: "advisory-1",
              advisoryKey: "advisory_aaaaaaaaaaaaaaaaaaaaaaaa",
              kind: "HEALTH",
              label: "体检提醒",
              conditionText: "色盲、色弱",
              message: "色盲、色弱考生请谨慎填报。",
              severity: "CAUTION",
              sourceUnitId: "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
              evidenceQuote: "色盲、色弱谨慎填报。",
              scopeBasis: "NAMED_MAJORS",
              displayState: "MATCHED",
              contentSha256: "a".repeat(64),
            },
          ],
        },
      ],
    };
    expect(section.advisorySummary?.affectedMajorCount).toBe(1);
    expect(section.majors?.[0].advisories?.[0].displayState).toBe(
      "MATCHED",
    );
  });
});

describe("draft advisory counts", () => {
  it("counts only selected majors with visible advisories", () => {
    const advisory = {
      advisoryId: "advisory-1",
      advisoryKey: "advisory_aaaaaaaaaaaaaaaaaaaaaaaa",
      kind: "HEALTH",
      label: "体检提醒",
      conditionText: "色盲、色弱",
      message: "色盲、色弱考生请谨慎填报。",
      severity: "CAUTION",
      sourceUnitId: "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
      evidenceQuote: "色盲、色弱谨慎填报。",
      scopeBasis: "NAMED_MAJORS",
      displayState: "MATCHED" as const,
      contentSha256: "a".repeat(64),
    };
    const majors = [
      {
        majorCode: "11",
        majorName: "农学",
        subjectReq: "",
        duration: "四年",
        probabilityDataYears: 1,
        recommended: true,
        recommendationRank: 1,
        selectable: true,
        unavailableReason: "",
        advisories: [advisory],
      },
      {
        majorCode: "12",
        majorName: "计算机",
        subjectReq: "",
        duration: "四年",
        probabilityDataYears: 1,
        recommended: true,
        recommendationRank: 2,
        selectable: true,
        unavailableReason: "",
        advisories: [{ ...advisory, displayState: "SUPPRESSED" as const }],
      },
    ];

    expect(advisoryAffectedMajorCount(majors)).toBe(1);
    expect(visibleMajorAdvisories(majors[0])).toHaveLength(1);
    expect(visibleMajorAdvisories(majors[1])).toEqual([]);
  });
});

describe("PDF export", () => {
  it("only allows active, non-stale formal results", () => {
    expect(canExportPdf({ resultState: "ACTIVE" })).toBe(true);
    expect(
      canExportPdf({
        resultState: "STALE",
        staleReason: "RELEASE_REVOKED",
      }),
    ).toBe(false);
    expect(
      canExportPdf({
        resultState: "ACTIVE",
        staleReason: "RELEASE_REVOKED",
      }),
    ).toBe(false);
  });

  it("saves first when the draft is missing or dirty", () => {
    expect(pdfExportLabel(false, false)).toBe("保存并导出 PDF");
    expect(pdfExportLabel(true, true)).toBe("保存并导出 PDF");
    expect(pdfExportLabel(true, false)).toBe("导出 PDF");
  });

  it("uses a stable report and draft identity in the filename", () => {
    expect(
      pdfFilename(7, new Date("2026-11-22T15:30:00Z")),
    ).toBe("知愿-湖南2025-志愿报告-draft7-2026-11-22");
  });
});

describe("rankPercentile", () => {
  it("normalizes ranks against each year's own cohort", () => {
    expect(rankPercentile(16978, 313685)).toBeCloseTo(0.054124, 6);
    expect(rankPercentile(18020, 277310)).toBeCloseTo(0.064981, 6);
    expect(rankPercentile(20503, 320192)).toBeCloseTo(0.064033, 6);
  });

  it("fails closed when rank or cohort size is invalid", () => {
    expect(rankPercentile(null, 100)).toBeNull();
    expect(rankPercentile(10, 0)).toBeNull();
    expect(rankPercentile(101, 100)).toBeNull();
  });
});
