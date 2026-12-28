import { mount } from "@vue/test-utils";
import { describe, expect, it } from "vitest";

import type { PolicyAnswer } from "../api/types";
import PolicyAnswerCard from "./PolicyAnswerCard.vue";

function answer(overrides: Partial<PolicyAnswer> = {}): PolicyAnswer {
  return {
    resultVersion: "00000000-0000-0000-0000-000000000001",
    runId: "00000000-0000-0000-0000-000000000002",
    effectiveMode: "POLICY_QA",
    schemaVersion: "readonly-inquiry-answer-v1",
    status: "ANSWERED" as const,
    blocks: [
      {
        kind: "POLICY_EXPLANATION" as const,
        text: "色弱考生不得报考医学类专业。",
        factRefs: ["internal.fact"],
        evidenceIds: ["internal.evidence"],
      },
      {
        kind: "BOUNDARY_NOTICE" as const,
        text: "以上仅说明招生章程要求，不代表个人资格结论。",
      },
    ],
    limitations: [],
    suggestedFollowups: ["这所学校还有哪些单科要求？"],
    suggestedActions: [],
    degraded: true,
    degradationReason: "MODEL_BUDGET_EXHAUSTED",
    answer: "色弱考生不得报考医学类专业。",
    ...overrides,
  };
}

describe("PolicyAnswerCard", () => {
  it("renders policy blocks without internal audit fields", () => {
    const wrapper = mount(PolicyAnswerCard, {
      props: { policyAnswer: answer() },
    });

    expect(wrapper.text()).toContain("色弱考生不得报考医学类专业");
    expect(wrapper.text()).toContain("填报边界");
    expect(wrapper.text()).not.toContain("internal.fact");
    expect(wrapper.text()).not.toContain("MODEL_BUDGET_EXHAUSTED");
    expect(wrapper.text()).not.toContain("降级");
  });

  it("uses safe user-facing copy for insufficient evidence", () => {
    const wrapper = mount(PolicyAnswerCard, {
      props: {
        policyAnswer: answer({
          status: "INSUFFICIENT_EVIDENCE",
          blocks: [
            {
              kind: "BOUNDARY_NOTICE",
              text: "暂时无法确认相关要求，也不能据此认为没有限制。",
            },
          ],
          suggestedFollowups: [],
        }),
      },
    });

    expect(wrapper.text()).toContain("暂无法确认");
    expect(wrapper.text()).not.toContain("降级");
  });

  it("emits supported follow-up selection", async () => {
    const wrapper = mount(PolicyAnswerCard, {
      props: { policyAnswer: answer() },
    });

    await wrapper
      .findAll("button")
      .find((button) => button.text().includes("单科要求"))
      ?.trigger("click");

    expect(wrapper.emitted("followUp")?.[0]).toEqual([
      "这所学校还有哪些单科要求？",
    ]);
  });

  it("emits server handoff actions without rewriting identity", async () => {
    const action = {
      kind: "HANDOFF_REVISE_PLAN",
      label: "确认调整方案",
      handoffId: "00000000-0000-0000-0000-000000000010",
      expiresAt: "2027-01-01T00:00:00+00:00",
    };
    const wrapper = mount(PolicyAnswerCard, {
      props: {
        policyAnswer: answer({
          suggestedFollowups: [],
          suggestedActions: [action],
        }),
      },
    });

    await wrapper.get("button").trigger("click");

    expect(wrapper.emitted("action")?.[0]).toEqual([action]);
  });
});
