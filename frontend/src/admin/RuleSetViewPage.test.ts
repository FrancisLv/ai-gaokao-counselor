import { flushPromises, mount } from "@vue/test-utils";
import { afterEach, describe, expect, it, vi } from "vitest";

import RuleSetViewPage from "./RuleSetViewPage.vue";

function jsonResponse(body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { "Content-Type": "application/json" },
  });
}

const readiness = {
  province: "湖南",
  application_year: 2025,
  projection_count: 2,
  not_applicable_count: 1,
  unsupported_special_plan_count: 1,
  clean_count: 1,
  high_risk_count: 1,
  high_risk_passed_count: 0,
  exception_count: 0,
  pending_count: 0,
  stale_count: 0,
  sample_passed_count: 0,
  sample_pending_count: 2,
  sample_failed_count: 0,
  activation_status: "PENDING",
  adapter_version: "hunan-2025-v1",
  adapter_sha256: "b".repeat(64),
  plan_snapshot_sha256: "c".repeat(64),
  ready_for_publish: true,
  ready_for_activation: false,
  blocking_reasons: ["HIGH_RISK_REVIEW_REQUIRED"],
};

const view = {
  rule_set_id: "rule-set-1",
  batch_id: "batch-1",
  doc_id: "charter:00000000-0000-0000-0000-000000000001",
  revision: 1,
  status: "REVIEW_READY",
  rule_count: 2,
  rules_sha256: "a".repeat(64),
  approved_by: "reviewer",
  approved_at: "2026-12-04T10:00:00Z",
  university_id: 2578,
  university_name: "中国农业大学",
  school_id: "10019",
  application_year: 2025,
  province: "湖南",
  selected_provinces: ["湖南"],
  view_confirmed: false,
  view_confirmed_by: "",
  view_confirmed_at: null,
  execution_snapshot_sha256: "d".repeat(64),
  readiness,
};

describe("rule set view page", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("shows province execution rules and records publish-view confirmation", async () => {
    const requests: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        requests.push(`${init?.method ?? "GET"} ${url}`);
        if (url === "/v1/admin/auth/session") {
          return jsonResponse({
            roles: ["RULE_REVIEWER", "RULE_PUBLISHER"],
          });
        }
        if (url.startsWith("/v1/admin/charter-rule-set-views?")) {
          return jsonResponse({
            items: [view],
            options: {
              application_years: [2025],
              provinces: ["湖南"],
              universities: [
                { university_id: 2578, university_name: "中国农业大学" },
              ],
            },
          });
        }
        if (
          url ===
          "/v1/admin/charter-rule-set-views/rule-set-1/provinces/%E6%B9%96%E5%8D%97"
        ) {
          return jsonResponse({
            view,
            rules: [
              {
                rule_id: "charter_rule_1",
                template_id: "rule_template_color_weak",
                rule_key: "color_weak_restricted_majors",
                rule_type: "PHYSICAL_RESTRICTION",
                category: "物理类",
                batch: "本科批",
                quality_status: "HIGH_RISK",
                source_section: "第五章 录取规则 > 第二十四条",
                source_text:
                  "轻度色觉异常(俗称色弱)不能录取的专业：农学、园林等专业。",
                major_selectors: ["农学", "园林"],
                v1_scope_exclusions: [
                  {
                    major_names: ["美术学", "绘画"],
                    reason_code:
                      "ART_SPECIAL_ADMISSION_OUT_OF_V1",
                    policy_version: "v1-admission-scope-v2",
                    art_special_major_roster_version:
                      "art-special-majors-2025-12-v2",
                  },
                ],
                major_codes: ["16", "27"],
                matched_offers: [
                  {
                    major_group: "（103）",
                    major_code: "16",
                    major_name: "农学",
                    rule_selected: true,
                    match_kind: "DIRECT",
                  },
                  {
                    major_group: "（103）",
                    major_code: "27",
                    major_name: "理科试验班类",
                    rule_selected: true,
                    match_kind: "CONTAINED",
                  },
                ],
                major_groups: [
                  {
                    major_group: "（103）",
                    majors: [
                      {
                        major_group: "（103）",
                        major_code: "16",
                        major_name: "农学",
                        rule_selected: true,
                        match_kind: "DIRECT",
                      },
                      {
                        major_group: "（103）",
                        major_code: "27",
                        major_name: "理科试验班类",
                        rule_selected: true,
                        match_kind: "CONTAINED",
                      },
                      {
                        major_group: "（103）",
                        major_code: "17",
                        major_name: "动物科学",
                        rule_selected: false,
                        match_kind: "CONTAINED",
                      },
                    ],
                  },
                ],
                direct_offer_count: 1,
                contained_offer_count: 1,
                missing_major_names: ["园林"],
                ambiguous_major_names: [],
                major_class_diagnostics: [
                  {
                    source_class_name: "工科试验班",
                    status: "AUTO_VERIFIED",
                    standard_class_code: "",
                    standard_class_name: "",
                    member_major_names: ["计算机科学与技术"],
                    member_majors: [],
                    evidence_summary: "105组完整成员备注",
                    resolution_id: "resolution-105",
                    definition_key:
                      "school:2360:2025:工科试验班:scope:105",
                    definition_scope: {
                      province: "湖南",
                      category: "物理类",
                      batch: "本科批",
                      major_group: "（103）",
                      plan_program_type: "NORMAL",
                      member_note_sha256: "a".repeat(64),
                    },
                    selected_definitions: [
                      {
                        resolution_id: "resolution-105",
                        definition_key:
                          "school:2360:2025:工科试验班:scope:105",
                        definition_scope: {
                          province: "湖南",
                          category: "物理类",
                          batch: "本科批",
                          major_group: "（103）",
                          plan_program_type: "NORMAL",
                          member_note_sha256: "a".repeat(64),
                        },
                        status: "AUTO_VERIFIED",
                        source_type: "PLAN_MEMBER_NOTE",
                        member_major_names: ["计算机科学与技术"],
                        member_majors: [],
                        evidence_summary: "105组完整成员备注",
                        matched_plan_rows: [],
                      },
                    ],
                    conflict: false,
                  },
                  {
                    source_class_name: "环境科学与工程类",
                    status: "AUTO_VERIFIED",
                    standard_class_code: "0825",
                    standard_class_name: "环境科学与工程类",
                    member_major_names: ["环境科学与工程"],
                    member_majors: [],
                    evidence_summary: "完整国家目录 0825",
                    resolution_id: "resolution-env",
                    definition_key:
                      "school:2360:2025:环境科学与工程类",
                    definition_scope: {},
                    selected_definitions: [
                      {
                        resolution_id: "resolution-env",
                        definition_key:
                          "school:2360:2025:环境科学与工程类",
                        definition_scope: {},
                        status: "AUTO_VERIFIED",
                        source_type: "NATIONAL_CATALOG",
                        member_major_names: ["环境科学与工程"],
                        member_majors: [],
                        evidence_summary: "完整国家目录 0825",
                        matched_plan_rows: [],
                      },
                    ],
                    matched_plan_rows: [],
                    plan_applicability_status: "NOT_APPLICABLE",
                    plan_applicability_reason:
                      "CATEGORY_NOT_PRESENT_IN_PROVINCE_PLAN",
                    conflict: false,
                  },
                ],
                scope_json:
                  '{"province":"湖南","application_year":2025,"category":"物理类","batch":"本科批","university_id":2578,"major_codes":["16"]}',
                required_profile_fields_json:
                  '["physical_exam.color_vision"]',
                expression_json:
                  '{"op":"EQ","field":"physical_exam.color_vision","value":"COLOR_WEAK"}',
                reason_code: "COLOR_WEAK_RESTRICTED_MAJOR",
                source_chunk_id: "chunk-1",
                source_sha256: "c".repeat(64),
                evidence_id: "evidence_1",
                review_status: "PREVIEW",
              },
              {
                rule_id: "charter_rule_2",
                template_id: "rule_template_color_weak",
                rule_key: "color_weak_restricted_majors",
                rule_type: "PHYSICAL_RESTRICTION",
                category: "物理类",
                batch: "本科批",
                quality_status: "HIGH_RISK",
                source_section: "第五章 录取规则 > 第二十四条",
                source_text:
                  "轻度色觉异常(俗称色弱)不能录取的专业：农学、园林等专业。",
                major_selectors: ["农学", "园林"],
                major_codes: ["27"],
                matched_offers: [
                  {
                    major_group: "（106）",
                    major_code: "27",
                    major_name: "理科试验班类",
                    rule_selected: true,
                    match_kind: "CONTAINED",
                  },
                ],
                major_groups: [
                  {
                    major_group: "（106）",
                    majors: [
                      {
                        major_group: "（106）",
                        major_code: "27",
                        major_name: "理科试验班类",
                        rule_selected: true,
                        match_kind: "CONTAINED",
                      },
                    ],
                  },
                ],
                direct_offer_count: 0,
                contained_offer_count: 1,
                missing_major_names: ["园林"],
                ambiguous_major_names: [],
                scope_json:
                  '{"province":"湖南","application_year":2025,"category":"物理类","batch":"本科批","university_id":2578,"major_codes":["27"]}',
                required_profile_fields_json:
                  '["physical_exam.color_vision"]',
                expression_json:
                  '{"op":"EQ","field":"physical_exam.color_vision","value":"COLOR_WEAK"}',
                reason_code: "COLOR_WEAK_RESTRICTED_MAJOR",
                source_chunk_id: "chunk-1",
                source_sha256: "c".repeat(64),
                evidence_id: "evidence_1",
                review_status: "PREVIEW",
              },
              {
                rule_id: "charter_rule_empty",
                template_id: "rule_template_empty",
                rule_key: "empty-plan-rule",
                rule_type: "PHYSICAL_RESTRICTION",
                category: "历史类",
                batch: "本科批",
                quality_status: "HIGH_RISK",
                source_section: "第五章 录取规则 > 第二十四条",
                source_text: "没有命中计划的历史规则。",
                major_selectors: ["工商管理类"],
                major_codes: [],
                matched_offers: [],
                major_groups: [
                  {
                    major_group: "（102）",
                    majors: [],
                  },
                ],
                direct_offer_count: 0,
                contained_offer_count: 0,
                missing_major_names: [],
                ambiguous_major_names: [],
                scope_json: "{}",
                required_profile_fields_json: "[]",
                expression_json: "{}",
                reason_code: "EMPTY_PLAN",
                source_chunk_id: "chunk-empty",
                source_sha256: "e".repeat(64),
                evidence_id: "evidence-empty",
                review_status: "PREVIEW",
              },
            ],
            not_applicable: [
              {
                template_id: "rule_template_not_applicable",
                rule_key: "hidden-not-applicable-rule",
                rule_type: "PHYSICAL_RESTRICTION",
                category: "历史类",
                batch: "本科批",
                quality_status: "NOT_APPLICABLE",
                reason: "本省计划不招生",
                missing_major_names: ["工商管理"],
                ambiguous_major_names: [],
              },
            ],
            unsupported_special_plans: [
              {
                template_id: "rule_template_special_only",
                rule_key: "special-only-rule",
                rule_type: "OTHER_HARD",
                scope_basis: "SPECIAL_PLAN",
                category: "物理类",
                batch: "本科批",
                quality_status: "UNSUPPORTED_SPECIAL_PLAN",
                reason: "本省当前招生计划未匹配特殊计划“外培计划”",
                special_plan_names: ["外培计划"],
                special_plan_match_status: "NOT_FOUND",
                can_confirm_special_plan_not_offered: true,
                special_plan_not_offered_confirmed: false,
                missing_major_names: [],
                ambiguous_major_names: [],
              },
            ],
            blocked: [
              {
                template_id: "rule_template_pending_class",
                rule_key: "design-art-class",
                rule_type: "PHYSICAL_RESTRICTION",
                category: "物理类",
                batch: "本科批",
                quality_status: "PENDING",
                reason: "专业类别尚未完成展开",
                missing_major_names: [],
                ambiguous_major_names: [],
                unresolved_major_class_names: ["设计艺术类"],
                unresolved_academic_unit_names: [
                  "北京工业大学北京-都柏林国际学院",
                ],
                major_class_diagnostics: [],
              },
            ],
          });
        }
        if (
          url === "/v1/admin/charter-rule-sets/rule-set-1:confirm-view" &&
          init?.method === "POST"
        ) {
          return jsonResponse({
            confirmation: {
              confirmation_id: "confirmation-1",
              rule_set_id: "rule-set-1",
              revision: 1,
              rules_sha256: "a".repeat(64),
              execution_snapshot_id:
                "00000000-0000-0000-0000-000000000002",
              execution_snapshot_sha256: "d".repeat(64),
              selected_provinces: ["湖南"],
              reviewed_by: "reviewer",
              confirmed_at: "2026-12-04T11:00:00Z",
            },
          });
        }
        if (
          url ===
            "/v1/admin/charter-rule-sets/rule-set-1/special-plan-not-offered" &&
          init?.method === "POST"
        ) {
          return jsonResponse({
            confirmations: [
              {
                confirmation_id: "spn_aaaaaaaaaaaaaaaaaaaaaaaa",
                rule_set_id: "rule-set-1",
                template_id: "rule_template_special_only",
                data_revision_id: "revision-1",
                province: "湖南",
                application_year: 2025,
                special_plan_names: ["外培计划"],
                confirmed_by: "reviewer",
                confirmed_at: "2026-12-18T10:00:00Z",
              },
            ],
          });
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );
    const wrapper = mount(RuleSetViewPage);
    await flushPromises();

    expect(wrapper.text()).toContain("中国农业大学");
    expect(wrapper.text()).toContain("本省无对应招生计划 1");
    expect(wrapper.text()).toContain(
      "需确认特殊计划未投放 1",
    );
    const universitySearch = wrapper.get('input[aria-label="搜索学校"]');
    await universitySearch.trigger("focus");
    const universityOption = wrapper
      .findAll(".university-suggestions button")
      .find((button) => button.text() === "中国农业大学");
    expect(universityOption).toBeTruthy();
    await universityOption!.trigger("click");
    await flushPromises();
    expect(
      requests.some((request) => request.includes("university_id=2578")),
    ).toBe(true);
    await wrapper.get(".rule-set-view-card").trigger("click");
    await flushPromises();

    const initialNextStep = wrapper.get(".rule-set-next-step");
    expect(initialNextStep.text()).toContain("完成规则人工复核");
    expect(
      initialNextStep
        .get(".rule-set-next-step-action")
        .attributes("href"),
    ).toBe("#rule-set-high-risk-review");
    expect(wrapper.text()).toContain("需确认特殊计划未投放 1");
    expect(wrapper.text()).toContain("1 条可执行规则 · 2 个专业组");
    const physicalGroup = wrapper
      .findAll(".rule-set-view-group")
      .find((group) => group.get("h3").text() === "物理类 · 本科批")!;
    expect(physicalGroup.findAll(".rule-set-rule-card")).toHaveLength(1);
    expect(wrapper.text()).toContain("2 条执行绑定");
    expect(wrapper.text()).toContain("（103）组");
    expect(wrapper.text()).toContain("（106）组");
    expect(wrapper.text()).toContain(
      "专业类别作用域：（103）组：工科试验班 → 湖南 · 物理类 · 本科批 · （103）组 · 普通计划 · 备注哈希 aaaaaaaa（已核验）",
    );
    expect(wrapper.text()).not.toContain(
      "（103）组：环境科学与工程类",
    );
    expect(
      wrapper.find(
        '.rule-set-mapping-summary[data-kind="not-applicable"]',
      ).exists(),
    ).toBe(false);
    const missingScopes = wrapper.get(
      ".rule-set-missing-scopes",
    );
    expect(missingScopes.text()).toContain(
      "本省当前科类、批次未投放以下招生范围，因此未生成执行规则：",
    );
    expect(missingScopes.text()).toContain("具体专业：");
    expect(missingScopes.text()).toContain("园林");
    expect(missingScopes.text()).toContain(
      "专业类别（定义已核验）：",
    );
    expect(missingScopes.text()).toContain(
      "环境科学与工程类",
    );
    expect(wrapper.text()).toContain("需确认特殊计划未投放");
    expect(wrapper.text()).toContain(
      "本省当前招生计划未匹配特殊计划“外培计划”",
    );
    expect(wrapper.text()).toContain("色觉 = 色弱");
    expect(wrapper.text()).toContain("（103）组 16 农学");
    expect(wrapper.text()).toContain(
      "轻度色觉异常(俗称色弱)不能录取的专业",
    );
    expect(wrapper.text()).toContain("园林");
    expect(wrapper.text()).toContain("专业类别尚未完成展开");
    expect(wrapper.text()).toContain("设计艺术类");
    expect(wrapper.text()).toContain(
      "北京工业大学北京-都柏林国际学院",
    );
    const bottomSectionHeadings = wrapper
      .findAll(".rule-set-view-group > header h3")
      .map((heading) => heading.text());
    expect(bottomSectionHeadings).not.toContain("本省不适用");
    expect(bottomSectionHeadings).not.toContain("特殊计划待处理");
    expect(wrapper.text()).toContain("前往范围解析");
    expect(wrapper.text()).toContain("前往处理");
    expect(wrapper.text()).toContain("精确同名计划 1 条");
    expect(wrapper.text()).toContain("大类包含后保守纳入 1 条");
    expect(wrapper.text()).toContain("查看 （103）组内全部专业");
    expect(wrapper.text()).toContain("查看 （106）组内全部专业");
    expect(
      wrapper.get(
        '.rule-set-high-risk-review textarea[aria-label="规则人工复核说明"]',
      ).attributes("aria-label"),
    ).toBe("规则人工复核说明");
    expect(wrapper.get(".rule-set-high-risk-review button").text()).toContain(
      "提交复核结论",
    );
    expect(wrapper.get(".rule-set-plan-query-link").text()).toContain(
      "核对全部匹配专业组",
    );
    expect(wrapper.get(".rule-set-v1-exclusions").text()).toContain(
      "V1 暂不支持（未生成执行规则）",
    );
    expect(wrapper.get(".rule-set-v1-exclusions").text()).toContain(
      "美术学",
    );
    expect(wrapper.get(".rule-set-v1-exclusions").text()).toContain(
      "艺术类特殊招生",
    );
    expect(wrapper.text()).toContain(
      "V1 暂不支持：美术学、绘画",
    );
    const allPlanQueryURL = new URL(
      wrapper.get(".rule-set-plan-query-link").attributes("href")!,
      "http://localhost",
    );
    expect(allPlanQueryURL.searchParams.get("batch")).toBe("本科批");
    expect(allPlanQueryURL.searchParams.has("major_group")).toBe(false);
    expect(allPlanQueryURL.searchParams.get("rule_set_id")).toBe(
      "rule-set-1",
    );
    expect(allPlanQueryURL.searchParams.get("template_id")).toBe(
      "rule_template_color_weak",
    );
    expect(allPlanQueryURL.searchParams.has("plan_program_type")).toBe(false);
    expect(allPlanQueryURL.searchParams.has("major_names")).toBe(false);
    const groupQueryLinks = physicalGroup.findAll(
      ".rule-set-execution-binding .rule-set-plan-query-link",
    );
    expect(groupQueryLinks).toHaveLength(2);
    const planQueryURL = new URL(
      groupQueryLinks[0].attributes("href")!,
      "http://localhost",
    );
    expect(planQueryURL.searchParams.get("major_group")).toBe("（103）");
    expect(planQueryURL.searchParams.has("major_names")).toBe(false);
    expect(wrapper.get(".rule-set-view-summary").text()).not.toContain(
      "rule-set-1",
    );
    expect(wrapper.get(".rule-set-view-summary").text()).not.toContain(
      "a".repeat(64),
    );
    expect(wrapper.get(".rule-set-rule-card > small").text()).not.toContain(
      "charter_rule_1",
    );
    expect(wrapper.text()).not.toContain("未招生专业：工商管理");
    expect(wrapper.get(".rule-set-technical-identity").text()).toContain(
      "rule-set-1",
    );
    expect(
      wrapper.get(".rule-set-rule-card .technical-details").text(),
    ).toContain("charter_rule_1");
    expect(
      wrapper.get(".rule-set-rule-card .technical-details").text(),
    ).toContain("charter_rule_2");
    const emptyPlanCard = wrapper
      .findAll(".rule-set-rule-card")
      .find((card) => card.text().includes("charter_rule_empty"))!;
    const emptyPlanURL = new URL(
      emptyPlanCard
        .get(".rule-set-execution-binding .rule-set-plan-query-link")
        .attributes("href")!,
      "http://localhost",
    );
    expect(emptyPlanURL.searchParams.get("major_group")).toBe("（102）");
    expect(emptyPlanURL.searchParams.has("major_names")).toBe(false);
    const prompt = vi
      .spyOn(window, "prompt")
      .mockReturnValue("已核对本省当前招生计划");
    const notOffered = wrapper
      .findAll("button")
      .find((button) => button.text() === "确认本省当前计划不投放");
    expect(notOffered).toBeTruthy();
    await notOffered!.trigger("click");
    await flushPromises();
    expect(requests).toContain(
      "POST /v1/admin/charter-rule-sets/rule-set-1/special-plan-not-offered",
    );
    expect(wrapper.text()).toContain(
      "已确认本省当前招生计划未投放该特殊计划",
    );
    prompt.mockRestore();
    const confirm = wrapper
      .findAll("button")
      .find((button) => button.text() === "我已查看并确认");
    expect(confirm).toBeTruthy();
    await confirm!.trigger("click");
    await flushPromises();

    expect(requests).toContain(
      "POST /v1/admin/charter-rule-sets/rule-set-1:confirm-view",
    );
    expect(wrapper.text()).toContain("完成发布前查看确认");
    wrapper.unmount();
  });

  it("shows all five extracted rules with their province statuses", async () => {
    const coverageView = {
      ...view,
      rule_set_id: "rule-set-bjut",
      batch_id: "batch-bjut",
      doc_id: "charter:00000000-0000-0000-0000-000000000002",
      university_id: 1676,
      university_name: "北京工业大学",
      rule_count: 5,
      selected_provinces: ["湖南"],
      execution_snapshot_sha256: "f".repeat(64),
      readiness: {
        ...readiness,
        projection_count: 8,
        clean_count: 0,
        high_risk_count: 2,
        not_applicable_count: 4,
        unsupported_special_plan_count: 3,
      },
    };
    const executableRule = (
      templateID: string,
      ruleKey: string,
      ruleType: string,
      majorGroup: string,
      majorCode: string,
      majorName: string,
      extra: Record<string, unknown> = {},
    ) => ({
      rule_id: `${ruleKey}:${majorGroup}`,
      template_id: templateID,
      rule_key: ruleKey,
      rule_type: ruleType,
      category: "物理类",
      batch: "本科批",
      quality_status: "HIGH_RISK",
      source_section: "第四章 录取规则",
      source_text: "规则原文",
      major_selectors: [majorName],
      major_codes: [majorCode],
      matched_offers: [
        {
          major_group: majorGroup,
          major_code: majorCode,
          major_name: majorName,
          rule_selected: true,
          match_kind: "DIRECT",
        },
      ],
      major_groups: [
        {
          major_group: majorGroup,
          majors: [
            {
              major_group: majorGroup,
              major_code: majorCode,
              major_name: majorName,
              rule_selected: true,
              match_kind: "DIRECT",
            },
          ],
        },
      ],
      direct_offer_count: 1,
      contained_offer_count: 0,
      missing_major_names: [],
      ambiguous_major_names: [],
      scope_json: "{}",
      required_profile_fields_json: "[]",
      expression_json: '{"op":"ALWAYS"}',
      reason_code: "TEST_RULE",
      source_chunk_id: "chunk-1",
      source_sha256: "a".repeat(64),
      evidence_id: "evidence-1",
      review_status: "PREVIEW",
      ...extra,
    });
    const nonExecutableRule = (
      templateID: string,
      ruleKey: string,
      ruleType: string,
      qualityStatus: "NOT_APPLICABLE" | "UNSUPPORTED_SPECIAL_PLAN",
      category: string,
      batch: string,
      reason: string,
      majorSelectors: string[] = [],
      specialPlanNames: string[] = [],
      applicableProvinces: string[] = [],
      extra: Record<string, unknown> = {},
    ) => ({
      template_id: templateID,
      rule_key: ruleKey,
      rule_type: ruleType,
      reason_code: "",
      expression_json: "{}",
      scope_basis: specialPlanNames.length
        ? "SPECIAL_PLAN"
        : "NAMED_MAJORS",
      category,
      batch,
      quality_status: qualityStatus,
      reason,
      major_selectors: majorSelectors,
      academic_unit_names: [],
      special_plan_names: specialPlanNames,
      applicability_mode: applicableProvinces.length
        ? "LISTED_PROVINCES"
        : "ALL_PLAN_PROVINCES",
      applicable_provinces: applicableProvinces,
      missing_major_names: [],
      ambiguous_major_names: [],
      can_confirm_special_plan_not_offered: false,
      special_plan_not_offered_confirmed: false,
      source_section: "",
      source_text: "",
      ...extra,
    });

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.startsWith("/v1/admin/charter-rule-set-views?")) {
          return jsonResponse({
            items: [coverageView],
            options: {
              application_years: [2025],
              provinces: ["湖南"],
              universities: [
                {
                  university_id: 1676,
                  university_name: "北京工业大学",
                },
              ],
            },
          });
        }
        if (
          url ===
          "/v1/admin/charter-rule-set-views/rule-set-bjut/provinces/%E6%B9%96%E5%8D%97"
        ) {
          return jsonResponse({
            view: coverageView,
            rules: [
              executableRule(
                "template-dublin",
                "dublin_college_foreign_language_min",
                "SINGLE_SUBJECT_MIN",
                "（203）",
                "3",
                "电子信息工程",
                {
                  reason_code: "FOREIGN_LANGUAGE_SCORE_MIN",
                  expression_json:
                    '{"op":"NOT","child":{"op":"GTE","field":"single_subject_scores.外语","value":110}}',
                  source_section:
                    "第四章 录取 > 第十五条 专业录取的特殊要求和限制条件",
                  source_text:
                    "北京工业大学北京-都柏林国际学院只录取有该学院专业志愿的考生；该学院录取考生的外语单科高考成绩不得低于110分（满分150分）。",
                },
              ),
              executableRule(
                "template-color-weak",
                "rsu_c2ff7389401af7e4b96cbe24_color_blind_weak_restriction",
                "PHYSICAL_RESTRICTION",
                "（102）",
                "6",
                "建筑学",
                {
                  reason_code: "COLOR_BLIND_OR_WEAK_RESTRICTED",
                  expression_json:
                    '{"op":"IN","field":"physical_exam.color_vision","values":["COLOR_BLIND","COLOR_WEAK"]}',
                  source_section:
                    "第四章 录取 > 第十五条 专业录取的特殊要求和限制条件",
                  source_text:
                    "2.录取的体检标准执行国家相关体检工作指导意见。根据专业（类）特点，土木工程、土木类、智能建造、建筑环境与能源应用工程（建环和信计双学士学位）、材料类、交通运输类、生物医学工程、生物技术、计算机科学与技术、信息安全、物联网工程等专业色盲考生限报，建筑学、城乡规划、工业设计、环境科学与工程类、新能源科学与工程 (新能源和环科双学士学位)、应用化学、化学生物学、生物医学工程（化生医工交叉双学士学位）、设计学类、美术学类等专业色盲、色弱考生限报。",
                },
              ),
            ],
            not_applicable: [
              nonExecutableRule(
                "template-dublin",
                "dublin_college_foreign_language_min",
                "SINGLE_SUBJECT_MIN",
                "NOT_APPLICABLE",
                "物理类",
                "本科批（特殊类型）",
                "本省当前招生计划未投放该学院任何成员专业",
              ),
              nonExecutableRule(
                "template-english",
                "english_major_foreign_language",
                "SUBJECT_REQUIREMENT",
                "NOT_APPLICABLE",
                "物理类",
                "本科批",
                "当前省份、科类、批次的完整招生计划未出现英语",
                ["英语"],
                [],
                [],
                {
                  reason_code: "FOREIGN_LANGUAGE_RESTRICTION",
                  expression_json:
                    '{"op":"NEQ","field":"foreign_language","value":"英语"}',
                  source_section:
                    "第四章 录取 > 第十五条 专业录取的特殊要求和限制条件",
                  source_text:
                    "英语专业只招收英语考生，其它专业不限考生语种，入学后公共外语只开设英语。",
                },
              ),
              nonExecutableRule(
                "template-color-blind",
                "rsu_c2ff7389401af7e4b96cbe24_color_blind_restriction",
                "PHYSICAL_RESTRICTION",
                "NOT_APPLICABLE",
                "物理类",
                "本科批",
                "当前省份、科类、批次的完整招生计划未出现对应专业",
                ["土木类", "材料类"],
                [],
                [],
                {
                  reason_code: "COLOR_BLIND_RESTRICTED",
                  expression_json:
                    '{"op":"EQ","field":"physical_exam.color_vision","value":"COLOR_BLIND"}',
                  source_section:
                    "第四章 录取 > 第十五条 专业录取的特殊要求和限制条件",
                  source_text:
                    "土木工程、土木类、材料类等专业色盲考生限报。",
                },
              ),
              nonExecutableRule(
                "template-waipai",
                "waipai_plan_foreign_language_min",
                "SINGLE_SUBJECT_MIN",
                "NOT_APPLICABLE",
                "物理类",
                "本科批",
                "规则仅适用于北京",
                [],
                ["外培计划"],
                ["北京"],
                {
                  reason_code: "FOREIGN_LANGUAGE_SCORE_MIN",
                  expression_json:
                    '{"op":"NOT","child":{"op":"GTE","field":"single_subject_scores.外语","value":120}}',
                  source_section:
                    "第四章 录取 > 第十五条 专业录取的特殊要求和限制条件",
                  source_text:
                    "4.在京招生的“外培计划”专业，外语单科成绩不得低于120分（满分150分）。",
                },
              ),
            ],
            unsupported_special_plans: [
              nonExecutableRule(
                "template-dublin",
                "dublin_college_foreign_language_min",
                "SINGLE_SUBJECT_MIN",
                "UNSUPPORTED_SPECIAL_PLAN",
                "物理类",
                "本科批（特殊类型）",
                "本省当前招生计划未匹配特殊计划",
              ),
              nonExecutableRule(
                "template-english",
                "english_major_foreign_language",
                "SUBJECT_REQUIREMENT",
                "UNSUPPORTED_SPECIAL_PLAN",
                "物理类",
                "本科批（特殊类型）",
                "本省当前招生计划未匹配特殊计划",
              ),
              nonExecutableRule(
                "template-color-weak",
                "rsu_c2ff7389401af7e4b96cbe24_color_blind_weak_restriction",
                "PHYSICAL_RESTRICTION",
                "UNSUPPORTED_SPECIAL_PLAN",
                "物理类",
                "本科批（特殊类型）",
                "本省当前招生计划未匹配特殊计划",
              ),
            ],
            blocked: [],
          });
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );

    const wrapper = mount(RuleSetViewPage);
    await flushPromises();
    await wrapper.get(".rule-set-view-card").trigger("click");
    await flushPromises();

    const overview = wrapper.get(".rule-set-extracted-overview");
    expect(overview.text()).toContain("抽取规则状态");
    expect(overview.text()).toContain("5 / 5");
    expect(overview.findAll(".rule-set-extracted-rule")).toHaveLength(5);
    expect(
      overview.findAll(".rule-set-rule-type-chip"),
    ).toHaveLength(5);
    expect(overview.text()).toContain("可执行 · 需人工复核");
    expect(overview.text()).toContain("本省无对应招生计划");
    expect(overview.text()).not.toContain("特殊计划待处理");
    expect(overview.text()).not.toContain("需确认特殊计划未投放");
    expect(wrapper.text()).not.toContain("高风险规则复核");
    expect(wrapper.text()).not.toContain("本省可执行（高风险）");
    expect(overview.text()).not.toContain("其他范围：");
    expect(
      overview.findAll(".rule-set-extracted-rule > header small"),
    ).toHaveLength(0);
    const dublinCard = overview
      .findAll(".rule-set-extracted-rule")
      .find((card) =>
        card
          .get(".rule-set-extracted-rule-copy")
          .text()
          .includes("外语单科成绩 ≥ 110分"),
      );
    expect(dublinCard?.text()).not.toContain(
      "本省无对应招生计划",
    );
    expect(dublinCard?.text()).toContain(
      "命中 1 条计划行 · 1 个专业组",
    );
    expect(dublinCard?.text()).not.toContain(
      "本省当前招生计划未投放该学院任何成员专业",
    );
    for (const card of overview.findAll(
      ".rule-set-extracted-rule",
    )) {
      expect(
        card.text().match(/本省无对应招生计划/g)?.length ?? 0,
      ).toBeLessThanOrEqual(1);
    }
    expect(overview.text()).toContain(
      "当“外语单科成绩 ≥ 110分”不成立时，判定为不符合。",
    );
    expect(overview.text()).toContain(
      "当色觉属于（色盲、色弱）时，判定为不符合。",
    );
    expect(overview.text()).toContain(
      "当高考外语语种不等于英语时，判定为不符合。",
    );
    expect(overview.text()).toContain(
      "当色觉等于色盲时，判定为不符合。",
    );
    expect(overview.text()).toContain(
      "当“外语单科成绩 ≥ 120分”不成立时，判定为不符合。",
    );
    expect(
      overview.findAll(".rule-set-extracted-source").length,
    ).toBe(5);
    expect(overview.text()).toContain(
      "第四章 录取 > 第十五条 专业录取的特殊要求和限制条件",
    );
    expect(overview.text()).toContain("展开完整原文");
    const visibleCopy = overview
      .findAll(".rule-set-extracted-rule-copy")
      .map((item) => item.text())
      .join(" ");
    for (const rawCode of [
      "dublin_college_foreign_language_min",
      "english_major_foreign_language",
      "rsu_c2ff7389401af7e4b96cbe24_color_blind_restriction",
      "rsu_c2ff7389401af7e4b96cbe24_color_blind_weak_restriction",
      "waipai_plan_foreign_language_min",
      "SINGLE_SUBJECT_MIN",
      "PHYSICAL_RESTRICTION",
      "FOREIGN_LANGUAGE_SCORE_MIN",
    ]) {
      expect(visibleCopy).not.toContain(rawCode);
    }
    const technicalInfo = overview.get(
      ".rule-set-extracted-technical",
    );
    expect(technicalInfo.attributes("open")).toBeUndefined();
    expect(technicalInfo.text()).toContain(
      "dublin_college_foreign_language_min",
    );
    wrapper.unmount();
  });

  it("guides reviewed rules to whole-ruleset publishing and province activation", async () => {
    const reviewedView = {
      ...view,
      rule_set_id: "rule-set-reviewed",
      batch_id: "batch-reviewed",
      doc_id: "doc-reviewed",
      status: "REVIEW_READY",
      selected_provinces: ["湖南", "北京"],
      view_confirmed: true,
      view_confirmed_by: "reviewer",
      view_confirmed_at: "2026-12-20T10:00:00Z",
      readiness: {
        ...readiness,
        high_risk_count: 0,
        high_risk_passed_count: 0,
        ready_for_publish: true,
        ready_for_activation: false,
        blocking_reasons: [],
      },
    };
    let currentView = reviewedView;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.startsWith("/v1/admin/charter-rule-set-views?")) {
          return jsonResponse({
            items: [currentView],
            options: {
              application_years: [2025],
              provinces: ["湖南", "北京"],
              universities: [
                {
                  university_id: 2578,
                  university_name: "中国农业大学",
                },
              ],
            },
          });
        }
        if (
          url ===
          "/v1/admin/charter-rule-set-views/rule-set-reviewed/provinces/%E6%B9%96%E5%8D%97"
        ) {
          return jsonResponse({
            view: currentView,
            rules: [],
            not_applicable: [],
            unsupported_special_plans: [],
            blocked: [],
          });
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );

    const wrapper = mount(RuleSetViewPage);
    await flushPromises();
    await wrapper.get(".rule-set-view-card").trigger("click");
    await flushPromises();

    const publishGuide = wrapper.get(".rule-set-next-step");
    expect(publishGuide.text()).toContain("可以发布规则集");
    expect(publishGuide.text()).toContain(
      "当前账号没有规则发布员权限",
    );
    const publishLink = publishGuide.get(
      ".rule-set-next-step-action",
    );
    expect(publishLink.text()).toContain(
      "前往发布整个规则集（覆盖 2 个省份）",
    );
    const publishURL = new URL(
      publishLink.attributes("href")!,
      "http://localhost",
    );
    expect(publishURL.pathname).toBe(
      "/admin/charter-rule-review.html",
    );
    expect(publishURL.searchParams.get("batch_id")).toBe(
      "batch-reviewed",
    );
    expect(publishURL.searchParams.get("doc_id")).toBe(
      "doc-reviewed",
    );
    expect(publishURL.hash).toBe("#charter-approval");
    wrapper.unmount();

    currentView = {
      ...reviewedView,
      status: "PUBLISHED",
      readiness: {
        ...reviewedView.readiness,
        activation_status: "PENDING",
        ready_for_activation: true,
      },
    };
    const publishedWrapper = mount(RuleSetViewPage);
    await flushPromises();
    await publishedWrapper.get(".rule-set-view-card").trigger("click");
    await flushPromises();

    const activateGuide = publishedWrapper.get(
      ".rule-set-next-step",
    );
    expect(activateGuide.text()).toContain("规则集已发布");
    expect(
      activateGuide.get(".rule-set-next-step-action").text(),
    ).toContain("前往启用省份");
    expect(
      activateGuide
        .get(".rule-set-next-step-action")
        .attributes("href"),
    ).toContain("#charter-approval");
    publishedWrapper.unmount();
  });
});
