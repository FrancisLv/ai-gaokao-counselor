import { describe, expect, it } from "vitest";

import { highlightRuleEvidence } from "./ruleEvidence";

describe("rule evidence highlighting", () => {
  it("highlights the English threshold sentence without confusing article numbers", () => {
    const rule = {
      rule_key: "anhui_english_min_115",
      rule_type: "SINGLE_SUBJECT_MIN",
      scope: {
        major_group: "206",
        major_code: "25",
      },
      required_profile_fields: ["single_subject_scores.英语"],
      expression: {
        op: "LTE",
        field: "single_subject_scores.英语",
        value: 114,
      },
      reason_code: "SINGLE_SUBJECT_ENGLISH_MIN_115",
    };
    const segments = highlightRuleEvidence(
      "第二十五条 学生毕业时颁发学位证书。" +
        "安大石溪学院三个专业因部分课程使用英文原版教材，高考外语单科分数不得低于115分。" +
        "第二十六条 学费另行公布。",
      JSON.stringify(rule),
    );

    const highlighted = segments
      .filter((segment) => segment.highlighted)
      .map((segment) => segment.text);
    expect(highlighted).toEqual([
      "安大石溪学院三个专业因部分课程使用英文原版教材，高考外语单科分数不得低于115分。",
    ]);
  });

  it("highlights color vision evidence for physical restriction rules", () => {
    const segments = highlightRuleEvidence(
      "学校地址在合肥。色盲考生不得报考该专业。学校提供奖学金。",
      JSON.stringify({
        rule_key: "color-blind",
        rule_type: "PHYSICAL_RESTRICTION",
        required_profile_fields: ["physical_exam.color_vision"],
        expression: {
          op: "EQ",
          field: "physical_exam.color_vision",
          value: "COLOR_BLIND",
        },
        reason_code: "COLOR_BLIND_NOT_ELIGIBLE",
      }),
    );

    expect(
      segments
        .filter((segment) => segment.highlighted)
        .map((segment) => segment.text),
    ).toEqual(["色盲考生不得报考该专业。"]);
  });

  it("returns no highlighted segment when the rule carries no usable evidence", () => {
    const segments = highlightRuleEvidence(
      "学校地址在合肥。学校提供奖学金。",
      JSON.stringify({
        rule_key: "other-hard",
        rule_type: "OTHER_HARD",
        expression: { op: "EQ", field: "unsupported", value: "X" },
      }),
    );
    expect(segments.some((segment) => segment.highlighted)).toBe(false);
  });
});
