import { mount } from "@vue/test-utils";
import { describe, expect, it } from "vitest";

import AdminHeader from "./AdminHeader.vue";

describe("admin header", () => {
  it("separates primary navigation from employee permissions", () => {
    const wrapper = mount(AdminHeader, {
      props: {
        active: "ruleExtraction",
        session: {
          displayName: "验收管理员",
          username: "acceptance-admin",
          roles: ["RULE_REVIEWER", "RULE_PUBLISHER", "DATA_GOVERNANCE"],
        },
      },
    });

    const primaryLinks = wrapper.findAll(".admin-main-nav a");
    expect(primaryLinks.map((link) => link.text())).toEqual([
      "材料管理",
      "招生计划",
      "规则审核",
      "规则集查看",
      "范围解析",
      "额度管理",
    ]);
    expect(wrapper.get(".admin-main-nav a.active").text()).toBe("规则审核");
    expect(wrapper.find('.admin-main-nav a[href="/admin/account.html"]').exists())
      .toBe(false);

    const userArea = wrapper.get(".admin-user-area");
    expect(userArea.text()).toContain("验收管理员");
    expect(userArea.text()).toContain("审核员");
    expect(userArea.text()).toContain("发布员");
    expect(userArea.text()).toContain("数据治理");
    expect(userArea.get('a[href="/admin/account.html"]').text()).toBe(
      "账户安全",
    );
    wrapper.unmount();
  });
});
