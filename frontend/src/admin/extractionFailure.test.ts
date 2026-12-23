import { describe, expect, it } from "vitest";

import {
  extractionFailureLabel,
  extractionFailureSummary,
  extractionFailureTechnical,
} from "./extractionFailure";

describe("extraction failure presentation", () => {
  it("shows truncation token counts without exposing raw output", () => {
    const message =
      "模型输出达到长度上限，未形成完整结构化结果 " +
      "[finish_reason=length; output_tokens=8192; max_output_tokens=8192]";

    expect(
      extractionFailureSummary({
        failure_code: "RULE_MODEL_OUTPUT_TRUNCATED",
        failure_message: message,
      }),
    ).toBe(
      "模型输出达到长度上限（8192 / 8192 tokens），该来源单元已隔离",
    );
    expect(extractionFailureTechnical({
      failure_code: "RULE_MODEL_OUTPUT_TRUNCATED",
      failure_message: message,
    })).toBe(message);
  });

  it("shows the concrete schema path and failed constraint", () => {
    const failure = {
      failure_code: "RULE_MODEL_SCHEMA_REJECTED",
      failure_message:
        "供应商输出不符合已注册 response schema " +
        "[validation_path=$.units[1].required_profile_fields; issue=minItems]",
    };

    expect(extractionFailureSummary(failure)).toBe(
      "模型输出未通过结构校验：" +
        "$.units[1].required_profile_fields（数量少于下限）",
    );
  });

  it("translates known malformed field errors into Chinese", () => {
    expect(
      extractionFailureSummary({
        failure_code: "RULE_MODEL_OUTPUT_MALFORMED",
        failure_message:
          "RULE_MODEL_OUTPUT_MALFORMED: major_names must equal DIRECT and INHERITED scope items",
      }),
    ).toContain("专业范围条目与 major_names 不一致");
    expect(
      extractionFailureSummary({
        failure_code: "RULE_MODEL_OUTPUT_MALFORMED",
        failure_message:
          "RULE_MODEL_OUTPUT_MALFORMED: evidence quote is not inside source unit",
      }),
    ).toContain("原文证据缺失");
  });

  it("uses consistent Chinese labels for batch summaries", () => {
    expect(extractionFailureLabel("RULE_MODEL_SCHEMA_REJECTED")).toBe(
      "模型输出未通过结构校验",
    );
    expect(extractionFailureLabel("RULE_MODEL_OUTPUT_MALFORMED")).toBe(
      "模型输出字段不符合规则约定",
    );
    expect(extractionFailureLabel("RULE_MODEL_OUTPUT_TRUNCATED")).toBe(
      "模型输出达到长度上限",
    );
    expect(extractionFailureLabel("EVIDENCE_QUOTE_AMBIGUOUS")).toBe(
      "证据引用无法唯一定位",
    );
    expect(
      extractionFailureLabel(
        "CONTEXT_SIZE_SOURCE_UNIT_TOO_LARGE",
      ),
    ).toBe("来源单元超过条款输入上限");
    expect(
      extractionFailureLabel("CONTEXT_SIZE_PARENT_TOO_LARGE"),
    ).toBe("条款父级上下文超过输入上限");
    expect(
      extractionFailureLabel("CONTEXT_SIZE_UNSPLITTABLE"),
    ).toBe("超长条款无法按来源单元安全拆分");
    expect(
      extractionFailureSummary({
        failure_code: "EVIDENCE_QUOTE_AMBIGUOUS",
        failure_message:
          "EVIDENCE_QUOTE_AMBIGUOUS:" +
          "rsu_c2ff7389401af7e4b96cbe24:生物医学工程",
      }),
    ).toBe("证据片段“生物医学工程”在原文中出现多次，无法唯一定位");
  });
});
