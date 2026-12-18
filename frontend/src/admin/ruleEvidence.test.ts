import { describe, expect, it } from "vitest";

import {
  evidenceTextSegments,
  highlightRuleEvidence,
} from "./ruleEvidence";

describe("rule evidence highlighting", () => {
  it("renders exact server spans with Unicode code point offsets", () => {
    const segments = evidenceTextSegments("😀色盲考生不得报考。", [
      { start: 0, end: 10 },
    ]);

    expect(segments).toEqual([
      { text: "😀色盲考生不得报考。", highlighted: true },
    ]);
  });

  it("highlights a repeated quote by its server span instead of token matching", () => {
    const segments = evidenceTextSegments(
      "不得报考。学校再次不得报考。",
      [{ start: 9, end: 14 }],
    );

    expect(segments).toEqual([
      { text: "不得报考。学校再次", highlighted: false },
      { text: "不得报考。", highlighted: true },
    ]);
  });

  it("highlights the foreign-language threshold sentence without confusing article numbers", () => {
    const rule = {
      rule_key: "anhui_foreign_language_min_115",
      rule_type: "SINGLE_SUBJECT_MIN",
      scope: {
        major_group: "206",
        major_code: "25",
      },
      required_profile_fields: ["single_subject_scores.外语"],
      expression: {
        op: "LTE",
        field: "single_subject_scores.外语",
        value: 114,
      },
      reason_code: "SINGLE_SUBJECT_FOREIGN_LANGUAGE_MIN_115",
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
      "高考外语单科分数不得低于115分。",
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

  it("does not highlight a numeric rule clause without its threshold", () => {
    const segments = highlightRuleEvidence(
      "学校使用英文原版教材。高考外语单科成绩须达到规定要求。",
      JSON.stringify({
        rule_key: "english-min-115",
        rule_type: "SINGLE_SUBJECT_MIN",
        required_profile_fields: ["single_subject_scores.英语"],
        expression: {
          op: "LTE",
          field: "single_subject_scores.英语",
          value: 114,
        },
        reason_code: "SINGLE_SUBJECT_ENGLISH_MIN_115",
      }),
    );
    expect(segments.some((segment) => segment.highlighted)).toBe(false);
  });

  it("uses the selected professional object as a strong scope signal", () => {
    const segments = highlightRuleEvidence(
      "临床医学专业要求再选化学。其他专业不限。",
      JSON.stringify({
        rule_key: "clinical-chemistry",
        rule_type: "SUBJECT_REQUIREMENT",
        required_profile_fields: ["subjects"],
        expression: {
          op: "REQUIRES",
          field: "subjects",
          value: "化学",
        },
        reason_code: "SUBJECT_REQUIREMENT",
      }),
      { selectedMajorName: "临床医学" },
    );
    expect(
      segments
        .filter((segment) => segment.highlighted)
        .map((segment) => segment.text),
    ).toEqual(["临床医学专业要求再选化学。"]);
  });

  it("highlights the selected-major precondition alongside the restriction", () => {
    const segments = highlightRuleEvidence(
      "第十七条 外语语种\n报考英语专业的考生，外语语种要求为英语。其他专业不限语种。",
      JSON.stringify({
        rule_key: "english-major-language",
        rule_type: "SUBJECT_REQUIREMENT",
        required_profile_fields: ["foreign_language"],
        expression: {
          op: "EQ",
          field: "foreign_language",
          value: "英语",
        },
        reason_code: "ENGLISH_MAJOR_LANGUAGE_REQUIREMENT",
      }),
      { selectedMajorName: "英语" },
    );
    expect(
      segments
        .filter((segment) => segment.highlighted)
        .map((segment) => segment.text),
    ).toEqual([
      "第十七条 外语语种",
      "报考英语专业的考生，",
      "外语语种要求为英语。",
    ]);
  });

  it("keeps the complete professional list attached to a strong color-vision lead", () => {
    const source =
      "1.轻度色觉异常(俗称色弱)不能录取的专业：理科试验班(生命科学)、农学、园林等专业。" +
      "\n2.色觉异常II度(俗称色盲)不能录取的专业，除同轻度色觉异常外，还包括应用气象学、地理信息科学等专业。" +
      "\n3.不能准确识别红、黄、绿、蓝、紫各种颜色中任何一种颜色的导线、按键、信号灯、几何图形者不能录取的专业：除同轻度色觉异常、色觉异常II度两类列出专业外，还包括土地资源管理、金融学、工商管理等专业。" +
      "\n新生入学后，学校将在3个月内按照招生体检规定进行复查。";
    const segments = highlightRuleEvidence(
      source,
      JSON.stringify({
        rule_key: "color-vision",
        rule_type: "PHYSICAL_RESTRICTION",
        required_profile_fields: ["physical_exam.color_vision"],
        expression: {
          op: "EQ",
          field: "physical_exam.color_vision",
          value: "COLOR_BLIND",
        },
        reason_code: "COLOR_VISION_RESTRICTION",
      }),
    );

    const highlighted = segments
      .filter((segment) => segment.highlighted)
      .map((segment) => segment.text);
    expect(highlighted).toContain(
      "2.色觉异常II度(俗称色盲)不能录取的专业，除同轻度色觉异常外，还包括应用气象学、地理信息科学等专业。",
    );
    expect(highlighted).toContain(
      "3.不能准确识别红、黄、绿、蓝、紫各种颜色中任何一种颜色的导线、按键、信号灯、几何图形者不能录取的专业：除同轻度色觉异常、色觉异常II度两类列出专业外，还包括土地资源管理、金融学、工商管理等专业。",
    );
    expect(highlighted.some((text) => text.includes("新生入学后"))).toBe(false);
  });

  it("returns the complete color-weak professional list without unrelated clauses", () => {
    const source =
      "第二十四条 对考生身体健康状况的补充规定\n" +
      "1.轻度色觉异常(俗称色弱)不能录取的专业：理科试验班(生命科学)、生物育种科学、农学、种子科学与工程、园艺、园林、植物保护、生物科学、生物技术、生态学、环境工程、动物医学、中兽医学、兽医公共卫生、动物科学、食品科学与工程、食品质量与安全、食品营养与健康、葡萄与葡萄酒工程、化学、应用化学、水产养殖学、生物工程、生物质科学与工程、城乡规划、酿酒工程等专业。\n" +
      "2.色觉异常II度(俗称色盲)不能录取的专业，除同轻度色觉异常外，还包括应用气象学、地理信息科学等专业。\n" +
      "新生入学后，学校将在3个月内按照招生体检规定进行复查。";
    const segments = highlightRuleEvidence(
      source,
      JSON.stringify({
        rule_key: "color-weak-majors",
        rule_type: "PHYSICAL_RESTRICTION",
        required_profile_fields: ["physical_exam.color_vision"],
        expression: {
          op: "EQ",
          field: "physical_exam.color_vision",
          value: "COLOR_WEAK",
        },
        reason_code: "COLOR_WEAK_RESTRICTED_MAJOR",
      }),
    );
    const highlighted = segments
      .filter((segment) => segment.highlighted)
      .map((segment) => segment.text);

    expect(highlighted).toContain(
      "1.轻度色觉异常(俗称色弱)不能录取的专业：理科试验班(生命科学)、生物育种科学、农学、种子科学与工程、园艺、园林、植物保护、生物科学、生物技术、生态学、环境工程、动物医学、中兽医学、兽医公共卫生、动物科学、食品科学与工程、食品质量与安全、食品营养与健康、葡萄与葡萄酒工程、化学、应用化学、水产养殖学、生物工程、生物质科学与工程、城乡规划、酿酒工程等专业。",
    );
    expect(highlighted.some((text) => text.includes("新生入学后"))).toBe(false);
    expect(highlighted.some((text) => text.includes("学校将在"))).toBe(false);
  });
});
