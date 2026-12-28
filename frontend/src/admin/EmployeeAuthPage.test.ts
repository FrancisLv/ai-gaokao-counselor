import { flushPromises, mount } from "@vue/test-utils";
import { afterEach, describe, expect, it, vi } from "vitest";

import EmployeeAuthPage from "./EmployeeAuthPage.vue";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

afterEach(() => {
  history.replaceState({}, "", "/");
  vi.unstubAllGlobals();
});

describe("employee authentication", () => {
  it("uses password-only login in local demo mode", async () => {
    history.replaceState({}, "", "/admin/login.html");
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url === "/v1/admin/auth/mode") {
        return jsonResponse({ mfaRequired: false });
      }
      throw new Error(`unexpected request: ${url}`);
    });
    vi.stubGlobal("fetch", fetchMock);

    const wrapper = mount(EmployeeAuthPage);
    await flushPromises();

    expect(wrapper.text()).toContain("只需员工密码即可登录");
    expect(wrapper.text()).not.toContain("动态口令");
    expect(wrapper.findAll("input")).toHaveLength(2);
    wrapper.unmount();
  });

  it("uses password-only setup wording in local demo mode", async () => {
    history.replaceState(
      {},
      "",
      "/admin/login.html?token=setup-token&return=/admin/materials.html",
    );
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url === "/v1/admin/auth/mode") {
          return jsonResponse({ mfaRequired: false });
        }
        if (url === "/v1/admin/auth/setup") {
          return jsonResponse({
            mfaRequired: false,
            employee: {
              employeeId: "employee-setup",
              username: "reviewer",
              displayName: "审核员",
              roles: ["RULE_REVIEWER"],
            },
            totpSecret: "",
            totpUri: "",
            recoveryCodes: [],
          });
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );

    const wrapper = mount(EmployeeAuthPage);
    await flushPromises();
    expect(wrapper.text()).toContain("只需设置员工密码");
    expect(wrapper.text()).not.toContain("动态口令");
    expect(
      wrapper
        .findAll("button")
        .find((button) => button.text() === "设置员工密码"),
    ).toBeTruthy();

    const inputs = wrapper.findAll("input");
    await inputs[1].setValue("correct horse battery staple");
    await inputs[2].setValue("correct horse battery staple");
    await wrapper.get("form").trigger("submit");
    await flushPromises();

    expect(wrapper.text()).toContain("员工密码已设置");
    expect(wrapper.text()).toContain("未启用动态口令");
    wrapper.unmount();
  });

  it("shows a clear Chinese message for wrong employee credentials", async () => {
    history.replaceState({}, "", "/admin/login.html");
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url === "/v1/admin/auth/mode") {
          return jsonResponse({ mfaRequired: false });
        }
        if (url === "/v1/admin/auth/login") {
          return jsonResponse({ message: "EMPLOYEE_LOGIN_INVALID" }, 401);
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );

    const wrapper = mount(EmployeeAuthPage);
    await flushPromises();
    const inputs = wrapper.findAll("input");
    await inputs[0].setValue("acceptance-admin");
    await inputs[1].setValue("wrong-password");
    await wrapper.get("form").trigger("submit");
    await flushPromises();

    const dialog = document.body.querySelector('[role="alertdialog"]');
    expect(dialog?.querySelector("h2")?.textContent).toBe("登录管理后台失败");
    expect(
      dialog?.querySelector("#operation-error-message")?.textContent,
    ).toContain("账号或密码不正确，请重新输入。");
    expect(
      dialog?.querySelector("#operation-error-message")?.textContent,
    ).not.toContain("EMPLOYEE_LOGIN_INVALID");
    expect(
      dialog?.querySelector(".operation-error-technical")?.hasAttribute(
        "open",
      ),
    ).toBe(false);
    wrapper.unmount();
  });

  it("sets up an employee account from a one-time token", async () => {
    history.replaceState(
      {},
      "",
      "/admin/login.html?token=setup-token&return=/admin/charter-rule-review.html",
    );
    const fetchMock = vi.fn(async (
      input: RequestInfo | URL,
      _options?: RequestInit,
    ) => {
      const url = String(input);
      if (url === "/v1/admin/auth/setup") {
        return jsonResponse({
          mfaRequired: true,
          employee: {
            employeeId: "employee-1",
            username: "reviewer",
            displayName: "审核员",
            roles: ["RULE_REVIEWER"],
          },
          totpSecret: "JBSWY3DPEHPK3PXP",
          totpUri: "otpauth://totp/test",
          recoveryCodes: ["AAAAA-BBBBB", "CCCCC-DDDDD"],
        });
      }
      throw new Error(`unexpected request: ${url}`);
    });
    vi.stubGlobal("fetch", fetchMock);

    const wrapper = mount(EmployeeAuthPage);
    const inputs = wrapper.findAll("input");
    await inputs[1].setValue("correct horse battery staple");
    await inputs[2].setValue("correct horse battery staple");
    await wrapper.get("form").trigger("submit");
    await flushPromises();

    expect(wrapper.text()).toContain("立即保存登录凭据");
    expect(wrapper.get('input[readonly]').element).toHaveProperty(
      "value",
      "JBSWY3DPEHPK3PXP",
    );
    expect(wrapper.text()).toContain("AAAAA-BBBBB");
    const setupCall = fetchMock.mock.calls.find(
      ([input]) => String(input) === "/v1/admin/auth/setup",
    );
    expect(JSON.parse(String(setupCall?.[1]?.body))).toMatchObject({
      setupToken: "setup-token",
      password: "correct horse battery staple",
    });
    wrapper.unmount();
  });
});
