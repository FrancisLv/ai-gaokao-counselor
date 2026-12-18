import { flushPromises, mount } from "@vue/test-utils";
import { describe, expect, it } from "vitest";

import OperationErrorDialog from "./OperationErrorDialog.vue";

describe("OperationErrorDialog", () => {
  it("shows a blocking dialog, focuses the acknowledgement, and keeps technical details collapsed", async () => {
    const wrapper = mount(OperationErrorDialog, {
      attachTo: document.body,
      props: {
        error: {
          title: "章程导入失败",
          message: "无法识别报考年份，请上传完整招生章程。",
          technical: "METADATA_INCOMPLETE",
          authRequired: false,
          loginHref: "",
        },
      },
    });
    await flushPromises();

    const dialog = document.body.querySelector<HTMLElement>(
      '[role="alertdialog"]',
    )!;
    const acknowledge = dialog.querySelector<HTMLButtonElement>(
      ".operation-error-primary",
    )!;
    expect(dialog.getAttribute("aria-modal")).toBe("true");
    expect(dialog.querySelector("h2")?.textContent).toBe("章程导入失败");
    expect(
      dialog.querySelector("#operation-error-message")?.textContent,
    ).toContain("无法识别报考年份");
    expect(
      dialog
        .querySelector(".operation-error-technical")
        ?.hasAttribute("open"),
    ).toBe(false);
    expect(document.activeElement).toBe(acknowledge);

    acknowledge.click();
    await flushPromises();
    expect(wrapper.emitted("close")).toHaveLength(1);
    wrapper.unmount();
  });

  it("does not close from backdrop clicks and closes with Escape", async () => {
    const wrapper = mount(OperationErrorDialog, {
      attachTo: document.body,
      props: {
        error: {
          title: "操作失败",
          message: "请稍后重试。",
          authRequired: false,
          loginHref: "",
        },
      },
    });
    await flushPromises();
    const backdrop = document.body.querySelector<HTMLElement>(
      ".operation-error-backdrop",
    )!;
    backdrop.click();
    await flushPromises();
    expect(wrapper.emitted("close")).toBeUndefined();

    document
      .querySelector<HTMLElement>('[role="alertdialog"]')!
      .dispatchEvent(
        new KeyboardEvent("keydown", { key: "Escape", bubbles: true }),
      );
    await flushPromises();
    expect(wrapper.emitted("close")).toHaveLength(1);
    wrapper.unmount();
  });

  it("shows a login link for an expired session", async () => {
    const wrapper = mount(OperationErrorDialog, {
      attachTo: document.body,
      props: {
        error: {
          title: "登录已失效",
          message: "请重新登录后继续操作。",
          technical: "HTTP 401",
          authRequired: true,
          loginHref: "/admin/login.html?return=%2Fadmin%2Fmaterials.html",
        },
      },
    });
    await flushPromises();

    const login = document.body.querySelector<HTMLAnchorElement>(
      ".operation-error-primary",
    )!;
    expect(login.textContent).toContain("去登录");
    expect(login.getAttribute("href")).toBe(
      "/admin/login.html?return=%2Fadmin%2Fmaterials.html",
    );
    expect(document.activeElement).toBe(login);
    wrapper.unmount();
  });
});
