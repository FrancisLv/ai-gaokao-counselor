import { flushPromises, mount } from "@vue/test-utils";
import { afterEach, describe, expect, it, vi } from "vitest";

import QuotaAdminPage from "./QuotaAdminPage.vue";

function jsonResponse(body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { "Content-Type": "application/json" },
  });
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("quota administration page", () => {
  it("formats budget time and keeps form inputs compact and clearly scoped", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url === "/v1/admin/auth/session") {
          return jsonResponse({
            username: "quota-admin",
            displayName: "额度管理员",
            roles: ["DATA_GOVERNANCE"],
          });
        }
        if (url === "/v1/admin/account-quotas") {
          return jsonResponse({
            items: [
              {
                account_id: "account-1",
                username: "candidate",
                nickname: "湖南考生",
                currency_unit: "USD_MICRO",
                eligible_granted_micro_usd: 1_000_000,
                reserved_micro_usd: 20_000,
                settled_micro_usd: 30_000,
                available_micro_usd: 950_000,
                status: "ACTIVE",
              },
            ],
          });
        }
        if (url === "/v1/admin/platform-budget") {
          return jsonResponse({
            currency_unit: "USD_MICRO",
            timezone: "Asia/Shanghai",
            period_start: "2027-01-01T00:00:00Z",
            period_end: "2027-01-02T00:00:00Z",
            limit_micro_usd: 1_000_000,
            reserved_micro_usd: 20_000,
            settled_micro_usd: 30_000,
            remaining_micro_usd: 950_000,
            status: "ACTIVE",
            unlimited_local: false,
            stop_new_model_calls: false,
          });
        }
        if (url === "/v1/admin/runtime-controls") {
          return jsonResponse({
            stop_new_model_calls: false,
            updated_by_employee_id: "employee-1",
            reason: "",
            updated_at: "2027-01-01T02:30:00Z",
            replayed: false,
          });
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );

    const wrapper = mount(QuotaAdminPage);
    await flushPromises();

    const budget = wrapper.get(".quota-platform-panel");
    expect(budget.text()).toContain("运行正常");
    expect(budget.text()).toContain("今日剩余额度");
    expect(budget.text()).toContain("$0.9500");
    expect(budget.text()).toContain("日预算已使用 5%");
    expect(budget.text()).toContain("08:00");
    expect(budget.text()).not.toContain("2027-01-01T00:00:00Z");

    const search = wrapper.get<HTMLInputElement>(
      'input[aria-label="按用户名或昵称搜索账号"]',
    );
    expect(search.attributes("maxlength")).toBe("80");
    expect(wrapper.get(".quota-account-table").text()).toContain("正常");

    await wrapper.get(".quota-select-button").trigger("click");
    const grant = wrapper.get(".quota-grant-panel");
    expect(grant.text()).toContain("$0.3000");
    expect(
      grant.get('input[aria-label="增额原因"]').attributes("maxlength"),
    ).toBe("200");
    expect(
      grant
        .get('input[aria-label="增额有效期"]')
        .attributes("type"),
    ).toBe("datetime-local");
    wrapper.unmount();
  });
});
