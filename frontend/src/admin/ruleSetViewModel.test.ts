import { describe, expect, it } from "vitest";

import type { AdminCharterRuleSetRuleView } from "../api/types";
import {
  enrollmentPlanCheckPath,
  groupRuleSetRules,
} from "./ruleSetViewModel";

function rule(
  overrides: Partial<AdminCharterRuleSetRuleView> = {},
): AdminCharterRuleSetRuleView {
  return {
    rule_id: "rule-1",
    template_id: "template-1",
    rule_key: "color-blind",
    rule_type: "PHYSICAL_RESTRICTION",
    category: "物理类",
    batch: "本科批",
    quality_status: "HIGH_RISK",
    source_section: "第二十七条",
    source_text: "色觉异常不能录取。",
    major_selectors: ["交通运输类", "应用化学"],
    major_codes: ["60"],
    matched_offers: [],
    major_groups: [],
    direct_offer_count: 0,
    contained_offer_count: 0,
    missing_major_names: [],
    ambiguous_major_names: [],
    scope_json: "{}",
    required_profile_fields_json: "[]",
    expression_json: "{}",
    reason_code: "COLOR_BLIND",
    source_chunk_id: "chunk-1",
    source_sha256: "a".repeat(64),
    evidence_id: "evidence-1",
    review_status: "PREVIEW",
    ...overrides,
  };
}

describe("rule set view model", () => {
  it("groups one source template across major groups into one review card", () => {
    const groups = groupRuleSetRules([
      rule({
        rule_id: "rule-group-106",
        matched_offers: [
          {
            major_group: "（106）",
            major_code: "68",
            major_name: "应用化学",
            rule_selected: true,
            match_kind: "DIRECT",
          },
        ],
      }),
      rule({
        rule_id: "rule-group-105",
        matched_offers: [
          {
            major_group: "（105）",
            major_code: "60",
            major_name: "交通运输",
            rule_selected: true,
            match_kind: "DIRECT",
          },
        ],
      }),
    ]);

    expect(groups).toHaveLength(1);
    expect(groups[0].templateID).toBe("template-1");
    expect(groups[0].bindings.map((item) => item.rule_id)).toEqual([
      "rule-group-105",
      "rule-group-106",
    ]);
  });

  it("never merges different templates even when their rule conditions look alike", () => {
    const groups = groupRuleSetRules([
      rule({ rule_id: "rule-a", template_id: "template-a" }),
      rule({ rule_id: "rule-b", template_id: "template-b" }),
    ]);

    expect(groups.map((group) => group.templateID)).toEqual([
      "template-a",
      "template-b",
    ]);
  });

  it("passes compact rule identity instead of major names in the URL", () => {
    const path = enrollmentPlanCheckPath(
      rule({
        template_id: "rule_template_color_blind",
        major_selectors: ["应用化学", "交通运输类"],
        matched_offers: [],
      }),
      {
        ruleSetID: "rule-set-1",
        applicationYear: 2025,
        province: "湖南",
        universityName: "长沙理工大学",
      },
      { majorGroup: "（105）" },
    );
    const url = new URL(path, "http://localhost");

    expect(url.pathname).toBe("/admin/enrollment-plans.html");
    expect(url.searchParams.get("rule_set_id")).toBe("rule-set-1");
    expect(url.searchParams.get("template_id")).toBe(
      "rule_template_color_blind",
    );
    expect(url.searchParams.get("major_group")).toBe("（105）");
    expect(url.searchParams.has("plan_program_type")).toBe(false);
    expect(url.searchParams.has("major_names")).toBe(false);
  });

  it("does not force NORMAL plan type for non-normal major groups", () => {
    const path = enrollmentPlanCheckPath(
      rule({
        template_id: "rule_template_dublin",
        rule_type: "SINGLE_SUBJECT_MIN",
        major_selectors: [],
        matched_offers: [
          {
            major_group: "（203）",
            major_code: "3",
            major_name: "电子信息工程",
            rule_selected: true,
            match_kind: "DIRECT",
          },
        ],
      }),
      {
        ruleSetID: "rule-set-bjut",
        applicationYear: 2025,
        province: "湖南",
        universityName: "北京工业大学",
      },
      { majorGroup: "（203）" },
    );
    const url = new URL(path, "http://localhost");

    expect(url.searchParams.get("major_group")).toBe("（203）");
    expect(url.searchParams.has("plan_program_type")).toBe(false);
  });

  it("omits the major group for a rule-level plan check", () => {
    const path = enrollmentPlanCheckPath(
      rule({
        major_selectors: ["交通运输类"],
        major_class_diagnostics: [
          {
            source_class_name: "交通运输类",
            status: "AUTO_VERIFIED",
            standard_class_code: "0818",
            standard_class_name: "交通运输类",
            member_major_names: ["交通运输", "交通工程"],
            evidence_summary: "",
            resolution_id: "resolution-transport",
          },
        ],
        matched_offers: [
          {
            major_group: "（105）",
            major_code: "60",
            major_name: "交通运输",
            rule_selected: true,
            match_kind: "CONTAINED",
          },
          {
            major_group: "（105）",
            major_code: "61",
            major_name: "交通工程",
            rule_selected: true,
            match_kind: "CONTAINED",
          },
        ],
        major_groups: [
          {
            major_group: "（105）",
            majors: [],
          },
        ],
      }),
      {
        ruleSetID: "rule-set-1",
        applicationYear: 2025,
        province: "湖南",
        universityName: "长沙理工大学",
      },
    );
    const url = new URL(path, "http://localhost");

    expect(url.searchParams.has("major_group")).toBe(false);
    expect(url.searchParams.get("rule_set_id")).toBe("rule-set-1");
    expect(url.searchParams.get("template_id")).toBe("template-1");
    expect(url.searchParams.has("major_names")).toBe(false);
  });

  it("does not create a query link without a stable rule template identity", () => {
    expect(
      enrollmentPlanCheckPath(
        rule({ template_id: undefined }),
        {
          ruleSetID: "rule-set-1",
          applicationYear: 2025,
          province: "湖南",
          universityName: "长沙理工大学",
        },
      ),
    ).toBe("");
    expect(
      enrollmentPlanCheckPath(rule(), {
        ruleSetID: "",
        applicationYear: 2025,
        province: "湖南",
        universityName: "长沙理工大学",
      }),
    ).toBe("");
  });

  it("keeps the check link available when the binding currently has no matched plans", () => {
    const path = enrollmentPlanCheckPath(
      rule({
        matched_offers: [],
      }),
      {
        ruleSetID: "rule-set-1",
        applicationYear: 2025,
        province: "湖南",
        universityName: "长沙理工大学",
      },
      { majorGroup: "（102）" },
    );
    const url = new URL(path, "http://localhost");
    expect(url.searchParams.has("major_names")).toBe(false);
    expect(url.searchParams.get("major_group")).toBe("（102）");
  });
});
