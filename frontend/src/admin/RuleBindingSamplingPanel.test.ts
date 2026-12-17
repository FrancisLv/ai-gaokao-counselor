import { flushPromises, mount } from "@vue/test-utils";
import { afterEach, describe, expect, it, vi } from "vitest";

import RuleBindingSamplingPanel from "./RuleBindingSamplingPanel.vue";

function jsonResponse(body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { "Content-Type": "application/json" },
  });
}

describe("rule binding sampling panel", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("loads province projections and reviews a pending sample", async () => {
    const requests: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        requests.push(`${init?.method ?? "GET"} ${url}`);
        if (url.startsWith("/v1/admin/rule-province-projections?")) {
          return jsonResponse({
            provinces: [
              {
                rule_set_id: "rule-set-1",
                province: "湖南",
                application_year: 2025,
                projection_count: 12,
                not_applicable_count: 0,
                clean_count: 10,
                high_risk_count: 1,
                exception_count: 1,
                pending_count: 0,
                stale_count: 0,
                sample_pending_count: 1,
                sample_failed_count: 0,
                activation_status: "PENDING",
              },
            ],
          });
        }
        if (url.startsWith("/v1/admin/rule-binding-samples?")) {
          return jsonResponse({
            samples: [
              {
                sample_id: "sample-1",
                binding_id: "binding-1",
                rule_set_id: "rule-set-1",
                data_revision_id: "adr_000000000000000000000001",
                template_id: "rule_template_aaaaaaaaaaaaaaaaaaaaaaaa",
                province: "湖南",
                application_year: 2025,
                category: "物理类",
                batch: "本科批",
                projection_sha256: "a".repeat(64),
                policy_version: "rule-binding-sampling-initial-v1",
                status: "PENDING",
                matched_offers_json:
                  '[{"major_group":"01","major_code":"16","major_name":"农学"}]',
                missing_major_names: [],
                ambiguous_major_names: [],
                reviewed_by: "",
                review_reason: "",
                created_at: "2026-12-04T10:00:00Z",
                reviewed_at: null,
              },
            ],
          });
        }
        if (
          url === "/v1/admin/rule-binding-samples/sample-1:review" &&
          init?.method === "POST"
        ) {
          return jsonResponse({
            sample_id: "sample-1",
            status: "PASSED",
          });
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );
    const wrapper = mount(RuleBindingSamplingPanel, {
      props: { ruleSetId: "rule-set-1", canReview: true },
    });
    await flushPromises();

    expect(wrapper.text()).toContain("湖南 · 2025");
    expect(wrapper.text()).toContain("完整 10");
    expect(wrapper.text()).toContain("异常 1");

    await wrapper.get(".rule-sampling-province").trigger("click");
    await flushPromises();
    expect(wrapper.text()).toContain("01组 16 农学");

    await wrapper.get("textarea").setValue("专业范围与原文一致");
    const pass = wrapper
      .findAll("button")
      .find((button) => button.text() === "抽检通过");
    expect(pass).toBeTruthy();
    await pass!.trigger("click");
    await flushPromises();

    expect(requests).toContain(
      "POST /v1/admin/rule-binding-samples/sample-1:review",
    );
    expect(requests[0]).toContain(
      "/v1/admin/rule-province-projections?rule_set_id=rule-set-1",
    );
    expect(wrapper.text()).toContain("质量抽检已通过");
    wrapper.unmount();
  });

  it("preselects the requested province and loads its samples", async () => {
    const requests: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        requests.push(url);
        if (url.startsWith("/v1/admin/rule-province-projections?")) {
          return jsonResponse({
            provinces: [
              {
                rule_set_id: "rule-set-1",
                province: "湖北",
                application_year: 2025,
                projection_count: 1,
                not_applicable_count: 0,
                clean_count: 1,
                high_risk_count: 0,
                exception_count: 0,
                pending_count: 0,
                stale_count: 0,
                sample_pending_count: 1,
                sample_failed_count: 0,
                activation_status: "PENDING",
              },
              {
                rule_set_id: "rule-set-1",
                province: "湖南",
                application_year: 2025,
                projection_count: 4,
                not_applicable_count: 2,
                clean_count: 2,
                high_risk_count: 2,
                exception_count: 0,
                pending_count: 0,
                stale_count: 0,
                sample_pending_count: 2,
                sample_failed_count: 0,
                activation_status: "PENDING",
              },
            ],
          });
        }
        if (url.startsWith("/v1/admin/rule-binding-samples?")) {
          return jsonResponse({ samples: [] });
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );

    const wrapper = mount(RuleBindingSamplingPanel, {
      props: {
        ruleSetId: "rule-set-1",
        canReview: true,
        initialProvince: "湖南",
        initialApplicationYear: 2025,
      },
    });
    await flushPromises();

    expect(
      wrapper.get(".rule-sampling-province.active").text(),
    ).toContain("湖南 · 2025");
    expect(wrapper.text()).toContain("待复核 2");
    expect(requests).toContain(
      "/v1/admin/rule-binding-samples?rule_set_id=rule-set-1&province=%E6%B9%96%E5%8D%97&application_year=2025",
    );
    wrapper.unmount();
  });
});
