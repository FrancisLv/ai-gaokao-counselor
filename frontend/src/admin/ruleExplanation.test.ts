import { describe, expect, it } from "vitest";

import { explainRule } from "./ruleExplanation";

describe("rule explanation", () => {
  it("turns an English rejection threshold into a readable minimum score", () => {
    const explanation = explainRule(
      JSON.stringify({
        rule_key: "english-min-115",
        rule_type: "SINGLE_SUBJECT_MIN",
        scope: { major_group: "（206）" },
        expression: {
          op: "LTE",
          field: "single_subject_scores.英语",
          value: 114,
        },
        reason_code: "ENGLISH_MIN_115",
      }),
    );
    expect(explanation?.summary).toContain("英语单科成绩不高于114分");
    expect(explanation?.summary).toContain("判定为不符合");
    expect(explanation?.summary).toContain("最低要求为115分");
  });

  it("labels the generic foreign-language score separately from English", () => {
    const explanation = explainRule(
      JSON.stringify({
        rule_key: "foreign-language-min-120",
        rule_type: "SINGLE_SUBJECT_MIN",
        expression: {
          op: "NOT",
          child: {
            op: "GTE",
            field: "single_subject_scores.外语",
            value: 120,
          },
        },
      }),
    );

    expect(explanation?.condition).toContain("外语单科成绩");
    expect(explanation?.condition).not.toContain("英语单科成绩");
  });

  it("explains compound rejection conditions", () => {
    const explanation = explainRule(
      JSON.stringify({
        rule_key: "male-english",
        rule_type: "OTHER_HARD",
        expression: {
          op: "AND",
          left: {
            op: "LTE",
            field: "single_subject_scores.英语",
            value: 114,
          },
          right: {
            op: "EQ",
            field: "gender",
            value: "MALE",
          },
        },
      }),
    );
    expect(explanation?.condition).toContain("英语单科成绩 ≤ 114");
    expect(explanation?.condition).toContain("性别 = 男");
    expect(explanation?.summary).toContain("同时满足");
  });

  it("explains a negated subject-match rejection", () => {
    const explanation = explainRule(
      JSON.stringify({
        rule_key: "subject_requirement_08c3dbd9485415b7",
        rule_type: "SUBJECT_REQUIREMENT",
        expression: {
          op: "NOT",
          child: {
            op: "SUBJECT_MATCH",
            subject_req: "首选不限，再选生物",
          },
        },
        reason_code: "SUBJECT_REQUIREMENT_MISMATCH",
      }),
    );
    expect(explanation).not.toBeNull();
    expect(explanation?.condition).toBe(
      "不满足选考要求“首选不限，再选生物”",
    );
    expect(explanation?.summary).toContain(
      "当考生不满足选考要求“首选不限，再选生物”时，判定为不符合",
    );
  });

  it("explains drawing foundation as a self-declared hard requirement", () => {
    const explanation = explainRule(
      JSON.stringify({
        rule_key: "drawing-foundation",
        rule_type: "OTHER_HARD",
        expression: {
          op: "NEQ",
          field: "aptitude.drawing_foundation",
          value: "CONFIRMED",
        },
        reason_code: "DRAWING_FOUNDATION_REQUIRED",
      }),
    );

    expect(explanation?.condition).toBe(
      "绘画基础（考生自述） ≠ 具备",
    );
    expect(explanation?.summary).toContain(
      "考生未确认具备章程要求的绘画基础时，判定为不符合",
    );
    expect(explanation?.summary).toContain("依据考生自述");
    expect(explanation?.warnings).toContain(
      "绘画基础属于考生自述资格事实，不替代学校最终审核。",
    );
  });

  it("explains a controlled requirement when expression compilation needs review", () => {
    const explanation = explainRule(
      JSON.stringify({
        rule_type: "PHYSICAL_RESTRICTION",
        requirement: {
          kind: "FORBIDDEN_VALUES",
          field: "physical_exam.color_vision",
          values: ["COLOR_BLIND"],
        },
        requirement_compilation: {
          status: "NEEDS_REVIEW",
          errors: [
            "physical_exam.color_vision: value 'COLOR_BLIND' is not present in evidence",
          ],
        },
      }),
    );

    expect(explanation).not.toBeNull();
    expect(explanation?.condition).toBe("色觉 = 色盲");
    expect(explanation?.summary).toBe(
      "模型拟判断“色觉 = 色盲”为不符合条件，但条件证据不支持该取值，尚未生成可执行判断逻辑，需人工复核原文证据。",
    );
    expect(explanation?.summary).not.toContain("expression");
    expect(explanation?.summary).not.toContain(
      "ADMISSION_REQUIREMENT_INVALID",
    );
  });
});
