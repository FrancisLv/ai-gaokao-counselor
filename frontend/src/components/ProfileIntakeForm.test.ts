import { mount } from "@vue/test-utils";
import { describe, expect, it } from "vitest";

import ProfileIntakeForm from "./ProfileIntakeForm.vue";

describe("ProfileIntakeForm", () => {
  it("removes account exam fields while preserving provided values", async () => {
    const wrapper = mount(ProfileIntakeForm, {
      props: {
        fields: {
          application_year: {
            state: "PROVIDED",
            source: "ACCOUNT_PROFILE",
            intValue: 2025,
          },
          category: {
            state: "DERIVED",
            source: "ACCOUNT_PROFILE",
            stringValue: "物理类",
          },
          subjects: {
            state: "PROVIDED",
            source: "ACCOUNT_PROFILE",
            stringList: {
              values: ["物理", "化学", "生物"],
            },
          },
        },
        busy: false,
        needsAcknowledgement: false,
      },
    });

    expect(
      wrapper.find('input[aria-label="报考年份"]').exists(),
    ).toBe(false);
    expect(
      wrapper.find('input[aria-label="选科组合"]').exists(),
    ).toBe(false);
    expect(
      wrapper.find('select[aria-label="科类"]').exists(),
    ).toBe(false);
    expect(
      (wrapper.get('input[aria-label="高考省份"]').element as HTMLInputElement)
        .value,
    ).toBe("");
    expect(
      (wrapper.get('input[aria-label="批次"]').element as HTMLInputElement)
        .value,
    ).toBe("");

    await wrapper.get("form").trigger("submit");
    expect(wrapper.text()).toContain("请填写高考省份");
    expect(wrapper.emitted("submit")).toBeUndefined();

    await wrapper
      .get('input[aria-label="高考省份"]')
      .setValue("湖南");
    await wrapper
      .get('input[aria-label="批次"]')
      .setValue("本科批");
    await wrapper
      .get('input[aria-label="高考分数"]')
      .setValue("600");
    await wrapper.get("form").trigger("submit");

    const submitted = wrapper.emitted("submit")?.[0]?.[0] as Record<
      string,
      unknown
    >;
    expect(submitted.application_year).toEqual(
      wrapper.props("fields").application_year,
    );
    expect(submitted.category).toEqual(
      wrapper.props("fields").category,
    );
    expect(submitted.subjects).toEqual(
      wrapper.props("fields").subjects,
    );
  });
});
