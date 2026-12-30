import { mount } from "@vue/test-utils";
import { describe, expect, it } from "vitest";

import type {
  ReportExplanation,
  ReportExplanationStatus,
} from "../api/types";
import ReportExplanationCard from "./ReportExplanationCard.vue";

function explanation(
  overrides: Partial<ReportExplanation> = {},
): ReportExplanation {
  return {
    resultVersion: "result-explain-1",
    parentResultVersion: "result-formal-1",
    status: "ANSWERED",
    blocks: [
      {
        kind: "SUMMARY",
        text: "这份方案先使用已确认画像筛除不符合规则的候选。",
        factRefs: [],
        evidenceIds: [],
      },
      {
        kind: "REASON",
        text: "中南大学 03专业组：录取概率约 34%，策略分档：冲。",
        factRefs: ["claim:candidate:1001|03:probability"],
        evidenceIds: ["evidence:1001|03:probability"],
      },
    ],
    candidateRefs: ["candidate:1001|03"],
    factRefs: ["claim:candidate:1001|03:probability"],
    citations: [
      {
        evidenceId: "evidence:1001|03:probability",
        evidenceType: "DERIVED",
        label: "中南大学 03专业组录取概率为 0.34 比例。",
        sourceUri: "",
        sectionPath: "candidate:1001|03:probability",
        releaseId: "rel_legacy_v1",
        contentSha256: "d".repeat(64),
        excerpt: "",
      },
    ],
    limitations: ["概率为历史估计，不构成录取保证。"],
    suggestedFollowups: ["这个专业组的资格限制是什么？"],
    suggestedActions: [
      {
        kind: "HANDOFF_REVISE_PLAN",
        label: "确认调整方案",
        handoffId: "handoff-1",
      },
    ],
    degraded: false,
    degradationReason: "",
    answer: "这份方案先使用已确认画像筛除不符合规则的候选。",
    ...overrides,
  };
}

describe("ReportExplanationCard", () => {
  it("renders mixed readonly blocks and partial status", () => {
    const wrapper = mount(ReportExplanationCard, {
      props: {
        explanation: explanation({
          status: "PARTIAL_ANSWERED",
          effectiveMode: "MIXED_READONLY",
          schemaVersion: "readonly-inquiry-answer-v1",
          blocks: [
            {
              kind: "REPORT_EXPLANATION",
              text: "当前报告显示该专业组属于冲档。",
            },
            {
              kind: "POLICY_EXPLANATION",
              text: "招生章程暂未找到直接相关条款。",
            },
            {
              kind: "BOUNDARY_NOTICE",
              text: "不能据此认为没有限制。",
            },
          ],
        }),
      },
    });

    expect(wrapper.text()).toContain("部分回答");
    expect(wrapper.text()).toContain("报告说明");
    expect(wrapper.text()).toContain("政策依据");
    expect(wrapper.text()).toContain("边界提示");
  });

  it("展示结构化解释、限制和后续追问，不展示证据来源清单", async () => {
    const wrapper = mount(ReportExplanationCard, {
      props: { explanation: explanation() },
    });

    expect(wrapper.text()).toContain("报告解释");
    expect(wrapper.text()).toContain("这份方案先使用已确认画像");
    expect(wrapper.text()).toContain("中南大学 03专业组");
    expect(wrapper.text()).toContain("限制与风险");
    expect(wrapper.text()).toContain("概率为历史估计");
    expect(wrapper.text()).not.toContain("证据来源");
    expect(wrapper.text()).not.toContain("evidence:1001|03:probability");

    const followUp = wrapper
      .findAll("button")
      .find((button) => button.text().includes("资格限制"));
    expect(followUp).toBeDefined();
    await followUp!.trigger("click");
    expect(wrapper.emitted("followUp")?.[0]).toEqual([
      "这个专业组的资格限制是什么？",
    ]);

    const action = wrapper
      .findAll("button")
      .find((button) => button.text().includes("确认调整方案"));
    expect(action).toBeDefined();
    await action!.trigger("click");
    expect(wrapper.emitted("action")?.[0]?.[0]).toEqual({
      kind: "HANDOFF_REVISE_PLAN",
      label: "确认调整方案",
      handoffId: "handoff-1",
    });
  });

  it.each<[ReportExplanationStatus, string]>([
    ["INSUFFICIENT_EVIDENCE", "证据不足"],
    ["CLARIFICATION_REQUIRED", "需要澄清"],
    ["DECLINED", "暂不回答"],
  ])("显示 %s 状态", (status, label) => {
    const wrapper = mount(ReportExplanationCard, {
      props: {
        explanation: explanation({
          status,
          blocks: [{ kind: "SUMMARY", text: "当前无法确认。", factRefs: [], evidenceIds: [] }],
          citations: [],
          suggestedFollowups: [],
          suggestedActions: [],
        }),
      },
    });

    expect(wrapper.text()).toContain(label);
  });

  it("不向用户展示内部降级标识和原因，只保留内容边界", () => {
    const wrapper = mount(ReportExplanationCard, {
      props: {
        explanation: explanation({
          degraded: true,
          degradationReason: "PROVIDER_TIMEOUT",
        }),
      },
    });

    expect(wrapper.text()).not.toContain("已降级");
    expect(wrapper.text()).not.toContain("PROVIDER_TIMEOUT");
    expect(wrapper.text()).not.toContain(
      "本次回答使用安全降级内容",
    );
    expect(wrapper.text()).not.toContain("原因：");
    expect(wrapper.text()).toContain("限制与风险");
    expect(wrapper.text()).toContain("概率为历史估计");
    expect(wrapper.text()).not.toContain("tool_name");
  });

  it("展示候选级解释和澄清状态，但忽略旧响应中的证据详情", () => {
    const wrapper = mount(ReportExplanationCard, {
      props: {
        explanation: explanation({
          status: "CLARIFICATION_REQUIRED",
          blocks: [
            {
              kind: "SUMMARY",
              text: "请明确要解释的院校专业组。",
              factRefs: [],
              evidenceIds: [],
            },
            {
              kind: "REASON",
              text: "中南大学 03专业组：录取概率约 34%，策略分档：冲。",
              factRefs: ["candidate.1001.03.probability"],
              evidenceIds: ["evidence:1001|03:probability"],
            },
          ],
          citations: [
            {
              evidenceId: "evidence:1001|03:probability",
              evidenceType: "DOCUMENT",
              label: "中南大学 03专业组录取概率为 0.34 比例。",
              sourceUri: "https://example.invalid/charter",
              sectionPath: "第二章 > 录取规则",
              releaseId: "rel_legacy_v1",
              contentSha256: "d".repeat(64),
              excerpt: "该专业组按投档成绩择优录取。",
              applicableCandidateLabels: ["中南大学 03专业组"],
            },
          ],
        }),
      },
    });

    expect(wrapper.text()).toContain("需要澄清");
    expect(wrapper.text()).toContain("中南大学 03专业组");
    expect(wrapper.text()).not.toContain("证据来源");
    expect(wrapper.text()).not.toContain(
      "中南大学 03专业组录取概率为 0.34 比例",
    );
    expect(wrapper.find("details.evidence-card").exists()).toBe(false);
    expect(wrapper.text()).not.toContain("第二章 > 录取规则");
    expect(wrapper.text()).not.toContain("rel_legacy_v1");
    expect(wrapper.text()).not.toContain("该专业组按投档成绩择优录取");
  });

  it("展示有用的分档解释且不重复事实前缀和免责声明", () => {
    const wrapper = mount(ReportExplanationCard, {
      props: {
        explanation: explanation({
          blocks: [
            {
              kind: "SUMMARY",
              text: "北京工业大学（203）专业组的策略分档：策略分档：稳。",
              factRefs: ["candidate.1001.203.tier_conclusion"],
              evidenceIds: [],
            },
            {
              kind: "REASON",
              text:
                "分档规则：历史估计概率99%不低于稳档50%，低于保档80%；单年低可信度，因此最高为稳档。",
              factRefs: ["candidate.1001.203.tier_rule"],
              evidenceIds: [],
            },
            {
              kind: "FACT",
              text:
                "概率依据：2024年命中强度1.00、时效权重1.00，原始概率100%，缺失2022、2023年。",
              factRefs: ["candidate.1001.203.tier_probability_basis"],
              evidenceIds: [],
            },
            {
              kind: "FACT",
              text:
                "估计可信度：低；数据质量风险：缺失历史年份；历史估计概率仅供参考，不保证录取。",
              factRefs: ["candidate.1001.203.tier_confidence_risk"],
              evidenceIds: [],
            },
          ],
          limitations: [
            "历史估计概率仅供参考，不保证录取。",
            "历史估计概率仅供参考，不保证录取。",
          ],
          citations: [],
          suggestedFollowups: [],
          suggestedActions: [],
          answer:
            "北京工业大学（203）专业组的策略分档：稳。\n分档规则：历史估计概率99%不低于稳档50%。",
        }),
      },
    });

    const text = wrapper.text();
    expect(text).toContain("策略分档：稳");
    expect(text).toContain("分档规则");
    expect(text).toContain("估计可信度：低");
    expect(text).toContain("数据质量风险：缺失历史年份");
    expect(text).toContain("最高为稳档");
    expect(text).not.toContain("策略分档：策略分档");
    expect(text).not.toContain("当前报告未提供分档阈值");
    expect(text).not.toContain("模型不会改写");
    expect(text.match(/不保证录取/g)).toHaveLength(1);
  });
});
