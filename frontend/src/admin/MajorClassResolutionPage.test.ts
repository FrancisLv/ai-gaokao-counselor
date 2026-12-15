import { flushPromises, mount } from "@vue/test-utils";
import { afterEach, describe, expect, it, vi } from "vitest";

import MajorClassResolutionPage from "./MajorClassResolutionPage.vue";

function jsonResponse(body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { "Content-Type": "application/json" },
  });
}

const proposed = {
  resolution_id: "resolution-1",
  university_id: 2360,
  university_name: "长沙理工大学",
  application_year: 2025,
  source_revision_id: "revision-1",
  source_class_name: "设计艺术类",
  normalized_class_name: "设计艺术类",
  status: "PROPOSED",
  standard_class_code: "1305",
  standard_class_name: "设计学类",
  member_major_names: [
    "视觉传达设计",
    "环境设计",
    "工艺美术",
    "数字媒体艺术",
  ],
  evidence_summary: "国家专业代码族 1305；所属学院：设计艺术学院",
  evidence_json: "[]",
  evidence_sha256: "a".repeat(64),
  resolution_scope_key: "",
  version: 1,
  impact_rule_count: 3,
  impact_major_group_count: 2,
  decision_note: "",
  confirmed_by: "",
  confirmed_at: null,
  created_at: "2026-12-14T10:00:00Z",
};

describe("major class resolution page", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("confirms a proposed mapping and shows its rule impact", async () => {
    let decision: Record<string, unknown> | null = null;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url === "/v1/admin/auth/session") {
          return jsonResponse({
            roles: ["DATA_GOVERNANCE", "RULE_REVIEWER"],
          });
        }
        if (url.startsWith("/v1/admin/major-class-resolutions?")) {
          return jsonResponse({ items: [proposed] });
        }
        if (
          url ===
          "/v1/admin/major-class-resolutions/resolution-1:decide"
        ) {
          decision = JSON.parse(String(init?.body ?? "{}"));
          return jsonResponse({
            ...proposed,
            resolution_id: "resolution-2",
            status: "AUTO_VERIFIED",
            confirmed_by: "governor",
            version: 2,
          });
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );

    const wrapper = mount(MajorClassResolutionPage);
    await flushPromises();

    expect(wrapper.text()).toContain("设计艺术类");
    expect(wrapper.text()).toContain("待确认推荐映射");
    expect(wrapper.text()).toContain("影响 3 条规则");
    expect(wrapper.text()).toContain("2 个专业组");
    expect(wrapper.text()).toContain("视觉传达设计");

    await wrapper
      .findAll("button")
      .find((button) => button.text() === "采用推荐映射")!
      .trigger("click");
    await flushPromises();

    expect(decision).toMatchObject({
      action: "CONFIRM",
      member_major_names: [
        "视觉传达设计",
        "环境设计",
        "工艺美术",
        "数字媒体艺术",
      ],
    });
    expect(wrapper.text()).toContain("专业类别映射已确认");
    wrapper.unmount();
  });

  it("requires a reason before deferring an unresolved class", async () => {
    const unresolved = {
      ...proposed,
      resolution_id: "resolution-unresolved",
      status: "UNRESOLVED",
      standard_class_code: "",
      standard_class_name: "",
      member_major_names: [],
    };
    const requests: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        requests.push(`${init?.method ?? "GET"} ${url}`);
        if (url === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["DATA_GOVERNANCE"] });
        }
        if (url.startsWith("/v1/admin/major-class-resolutions?")) {
          return jsonResponse({ items: [unresolved] });
        }
        if (
          url ===
          "/v1/admin/major-class-resolutions/resolution-unresolved:decide"
        ) {
          const payload = JSON.parse(String(init?.body ?? "{}"));
          return jsonResponse({
            ...unresolved,
            resolution_id: "resolution-deferred",
            status: "DEFERRED",
            decision_note: payload.note,
          });
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );

    const wrapper = mount(MajorClassResolutionPage);
    await flushPromises();
    await wrapper
      .findAll("button")
      .find((button) => button.text() === "暂缓处理")!
      .trigger("click");
    await wrapper
      .find(".major-class-decision-dialog")
      .findAll("button")
      .find((button) => button.text() === "确认暂缓")!
      .trigger("click");
    expect(wrapper.text()).toContain("请填写处理说明");
    expect(
      requests.some((item) => item.endsWith(":decide")),
    ).toBe(false);

    await wrapper
      .get(".major-class-decision-dialog textarea")
      .setValue("当前材料不足，先暂停该学校省份启用。");
    await wrapper
      .get(".major-class-decision-dialog")
      .findAll("button")
      .find((button) => button.text() === "确认暂缓")!
      .trigger("click");
    await flushPromises();
    expect(wrapper.text()).toContain("专业类别已暂缓");
    wrapper.unmount();
  });
});
