import { mount } from "@vue/test-utils";
import { describe, expect, it } from "vitest";

import type { EligibilityResult } from "../api/types";
import EligibilityResultCard from "./EligibilityResultCard.vue";

function result(
  overrides: Partial<EligibilityResult> = {},
): EligibilityResult {
  return {
    resultVersion: "eligibility-result-1",
    runId: "run-1",
    status: "NO_FORMAL_REPORT",
    answer:
      "本次未能生成正式报告。仅核验你点名的该专业组，不代表正式报告候选结论；最终以学校和招生考试机构审核为准。",
    qualificationResults: [
      {
        candidateRef: "candidate:1001|203",
        universityCode: "1001",
        universityId: 1001,
        universityName: "北京工业大学",
        majorGroup: "203",
        schoolId: "school-1001",
        status: "PASS",
        reasonDetails: [],
        recommended: false,
        pendingTarget: true,
      },
    ],
    suggestedActions: [],
    degraded: false,
    schemaVersion: "formal-eligibility-result-v1",
    ...overrides,
  };
}

describe("EligibilityResultCard", () => {
  it("展示用户可理解的资格状态并标记非推荐候选", () => {
    const wrapper = mount(EligibilityResultCard, {
      props: { result: result() },
    });

    expect(wrapper.text()).toContain("北京工业大学（1001）203专业组");
    expect(wrapper.text()).toContain("非推荐候选");
    expect(wrapper.text()).toContain("未发现硬性限制");
    expect(wrapper.text()).not.toContain("PASS");
    expect(wrapper.text()).not.toContain("可以报考");
    expect(
      wrapper.findAll(".eligibility-boundary"),
    ).toHaveLength(0);
  });

  it("展示缺失信息并保留服务端建议动作", async () => {
    const action = {
      kind: "HANDOFF_ELIGIBILITY_CHECK",
      label: "补充信息",
      actionTarget: "SUPPLEMENT_ELIGIBILITY_INFO",
      targetUniversityCode: "1053",
      targetUniversityName: "湖南农业大学",
      targetMajorGroup: "109",
    };
    const wrapper = mount(EligibilityResultCard, {
      props: {
        result: result({
          status: "PARTIAL",
          answer: "仍有资格信息需要补充。",
          qualificationResults: [
            {
              ...result().qualificationResults[0],
              universityCode: "1053",
              universityName: "湖南农业大学",
              majorGroup: "109",
              status: "UNKNOWN",
              reasonDetails: ["仍有资格信息未填写或无法确认"],
            },
          ],
          suggestedActions: [action],
        }),
      },
    });

    expect(wrapper.text()).toContain("需要补充信息");
    expect(wrapper.text()).toContain(
      "仍有资格信息未填写或无法确认",
    );
    await wrapper.get(".eligibility-actions button").trigger("click");
    expect(wrapper.emitted("action")?.[0]).toEqual([action]);
  });
});
