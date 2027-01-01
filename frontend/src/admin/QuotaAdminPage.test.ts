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
    const platformUpdates: Array<Record<string, unknown>> = [];
    const grantUpdates: Array<Record<string, unknown>> = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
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
                currency_unit: "CNY_MICRO",
                eligible_granted_micro_cny: 1_000_000,
                reserved_micro_cny: 20_000,
                settled_micro_cny: 30_000,
                pending_reconciliation_micro_cny: 5_000,
                available_micro_cny: 950_000,
                status: "ACTIVE",
              },
            ],
          });
        }
        if (url === "/v1/admin/account-quotas/account-1/grants") {
          return jsonResponse({
            items: [
              {
                grant_id: "grant-1",
                principal_id: "account-1",
                amount_micro_cny: 300_000,
                source: "ADMIN_GRANT",
                idempotency_key: "grant-key",
                actor_employee_id: "employee-1",
                reason: "验收增额",
                created_at: "2027-01-01T02:00:00Z",
              },
            ],
          });
        }
        if (url === "/v1/admin/account-quotas/account-1:grant") {
          grantUpdates.push(
            JSON.parse(String(init?.body ?? "{}")),
          );
          return jsonResponse({ replayed: false });
        }
        if (url === "/v1/admin/platform-budget") {
          return jsonResponse({
            currency_unit: "CNY_MICRO",
            timezone: "Asia/Shanghai",
            period_start: "2027-01-01T00:00:00Z",
            period_end: "2027-01-02T00:00:00Z",
            limit_micro_cny: 1_000_000,
            reserved_micro_cny: 20_000,
            settled_micro_cny: 30_000,
            remaining_micro_cny: 950_000,
            status: "ACTIVE",
            unlimited_local: false,
            stop_new_model_calls: false,
          });
        }
        if (url === "/v1/admin/platform-budget/audits") {
          return jsonResponse({
            items: [
              {
                audit_id: "platform-audit-1",
                idempotency_key: "platform-limit-key",
                period_start: "2027-01-01T00:00:00Z",
                previous_limit_micro_cny: 900_000,
                new_limit_micro_cny: 1_000_000,
                actor_employee_id: "employee-1",
                reason: "活动容量调整",
                created_at: "2027-01-01T02:05:00Z",
              },
            ],
          });
        }
        if (url === "/v1/admin/platform-budget:update") {
          const body = JSON.parse(String(init?.body ?? "{}"));
          platformUpdates.push(body);
          return jsonResponse({
            currency_unit: "CNY_MICRO",
            timezone: "Asia/Shanghai",
            period_start: "2027-01-01T00:00:00Z",
            period_end: "2027-01-02T00:00:00Z",
            limit_micro_cny: body.limit_micro_cny,
            reserved_micro_cny: 20_000,
            settled_micro_cny: 30_000,
            remaining_micro_cny: body.limit_micro_cny - 50_000,
            status: "ACTIVE",
            unlimited_local: false,
            stop_new_model_calls: false,
            replayed: false,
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
        if (url === "/v1/admin/runtime-controls/audits") {
          return jsonResponse({
            items: [
              {
                audit_id: "runtime-audit-1",
                idempotency_key: "runtime-key",
                stop_new_model_calls: true,
                actor_employee_id: "employee-1",
                reason: "供应商账单异常",
                created_at: "2027-01-01T02:10:00Z",
              },
            ],
          });
        }
        if (url === "/v1/admin/provider-circuits") {
          return jsonResponse({
            items: [
              {
                provider: "deepseek",
                model_id: "deepseek-v4-pro",
                state: "OPEN",
                failure_count: 3,
                open_until: "2027-01-01T02:15:00Z",
                last_recovered_at: "2027-01-01T01:50:00Z",
              },
            ],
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
    expect(budget.text()).toContain("¥0.95");
    expect(budget.text()).toContain("日预算已使用 5%");
    expect(budget.text()).toContain("08:00");
    expect(budget.text()).not.toContain("2027-01-01T00:00:00Z");
    expect(budget.text()).toContain("活动容量调整");
    expect(wrapper.get(".quota-runtime-control").text()).toContain(
      "供应商账单异常",
    );
    expect(wrapper.get(".quota-circuit-panel").text()).toContain(
      "已熔断",
    );

    const search = wrapper.get<HTMLInputElement>(
      'input[aria-label="按用户名或昵称搜索账号"]',
    );
    expect(search.attributes("maxlength")).toBe("80");
    expect(
      wrapper.get(".quota-account-search .quota-account-table").text(),
    ).toContain("正常");
    expect(wrapper.get(".quota-account-search").text()).toContain(
      "<¥0.01",
    );
    const platformLimitInput = wrapper.get<HTMLInputElement>(
      'input[aria-label="全站日预算新上限"]',
    );
    expect(platformLimitInput.element.value).toBe("1.00");
    await platformLimitInput.setValue("1.20");
    await wrapper
      .get('input[aria-label="调整全站日预算上限的原因"]')
      .setValue("活动容量调整");
    await wrapper
      .findAll("button")
      .find((button) => button.text() === "更新上限")!
      .trigger("click");
    await flushPromises();
    expect(platformUpdates).toEqual([
      {
        limit_micro_cny: 1_200_000,
        reason: "活动容量调整",
        idempotency_key: expect.stringContaining("platform-budget-limit:"),
      },
    ]);

    await wrapper.get(".quota-select-button").trigger("click");
    await flushPromises();
    const grant = wrapper.get(".quota-grant-panel");
    expect(grant.text()).toContain("¥3.00");
    expect(
      grant.get('input[aria-label="增额原因"]').attributes("maxlength"),
    ).toBe("200");
    expect(
      grant
        .get('input[aria-label="增额有效期"]')
        .attributes("type"),
    ).toBe("datetime-local");
    expect(grant.text()).toContain("额度授予流水");
    expect(grant.text()).toContain("管理员增额");
    expect(grant.text()).toContain("¥0.30");
    const grantAmount = grant.get<HTMLInputElement>(
      'input[aria-label="增额数量"]',
    );
    expect(grantAmount.element.value).toBe("3.00");
    await grantAmount.setValue("1.234567");
    await grant
      .get('input[aria-label="增额原因"]')
      .setValue("验收追加额度");
    await grant
      .findAll("button")
      .find((button) => button.text() === "确认增额")!
      .trigger("click");
    await flushPromises();
    expect(grantUpdates).toEqual([
      {
        amount_micro_cny: 1_234_567,
        reason: "验收追加额度",
        idempotency_key: expect.stringContaining("admin-quota-grant:"),
      },
    ]);
    wrapper.unmount();
  });
});
