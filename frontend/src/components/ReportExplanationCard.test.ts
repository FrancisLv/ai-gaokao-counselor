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
        kind: "REVISE_PLAN",
        label: "调整当前方案",
        messageText: "我想调整当前方案",
      },
    ],
    degraded: false,
    degradationReason: "",
    answer: "这份方案先使用已确认画像筛除不符合规则的候选。",
    ...overrides,
  };
}

describe("ReportExplanationCard", () => {
  it("展示结构化解释、证据、限制和后续追问", async () => {
    const wrapper = mount(ReportExplanationCard, {
      props: { explanation: explanation() },
    });

    expect(wrapper.text()).toContain("报告解释");
    expect(wrapper.text()).toContain("这份方案先使用已确认画像");
    expect(wrapper.text()).toContain("中南大学 03专业组");
    expect(wrapper.text()).toContain("限制与风险");
    expect(wrapper.text()).toContain("概率为历史估计");
    expect(wrapper.text()).toContain("证据来源");
    expect(wrapper.text()).toContain("中南大学 03专业组录取概率为 0.34 比例");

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
      .find((button) => button.text().includes("调整当前方案"));
    expect(action).toBeDefined();
    await action!.trigger("click");
    expect(wrapper.emitted("action")?.[0]?.[0]).toEqual({
      kind: "REVISE_PLAN",
      label: "调整当前方案",
      messageText: "我想调整当前方案",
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

  it("显示降级标识和原因", () => {
    const wrapper = mount(ReportExplanationCard, {
      props: {
        explanation: explanation({
          degraded: true,
          degradationReason: "PROVIDER_TIMEOUT",
        }),
      },
    });

    expect(wrapper.text()).toContain("已降级");
    expect(wrapper.text()).toContain("PROVIDER_TIMEOUT");
    expect(wrapper.text()).toContain("本次回答使用安全降级内容");
    expect(wrapper.text()).toContain("限制与风险");
    expect(wrapper.text()).toContain("概率为历史估计");
    expect(wrapper.text()).not.toContain("tool_name");
  });

  it("展示候选级解释、证据和澄清状态", () => {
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
    expect(wrapper.text()).toContain("证据来源");
    expect(wrapper.text()).toContain(
      "中南大学 03专业组录取概率为 0.34 比例",
    );
    expect(wrapper.text()).toContain("适用候选");
    expect(wrapper.text()).toContain("第二章 > 录取规则");
    expect(wrapper.text()).toContain("rel_legacy_v1");
    expect(wrapper.text()).toContain("该专业组按投档成绩择优录取");
    expect(wrapper.find("details.evidence-card").exists()).toBe(true);
    expect(wrapper.text()).not.toContain("DOCUMENT");
    expect(wrapper.text()).not.toContain("https://example.invalid/charter");
    expect(wrapper.text()).not.toContain("d".repeat(12));
  });
});
