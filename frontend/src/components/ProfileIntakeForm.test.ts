import { mount } from "@vue/test-utils";
import { describe, expect, it } from "vitest";

import ProfileIntakeForm from "./ProfileIntakeForm.vue";

describe("ProfileIntakeForm", () => {
  it("does not silently default the exam province, year, or batch", async () => {
    const wrapper = mount(ProfileIntakeForm, {
      props: {
        fields: {},
        busy: false,
        needsAcknowledgement: false,
      },
    });

    expect(
      (wrapper.get('input[aria-label="高考省份"]').element as HTMLInputElement)
        .value,
    ).toBe("");
    expect(
      (wrapper.get('input[aria-label="报考年份"]').element as HTMLInputElement)
        .value,
    ).toBe("");
    expect(
      (wrapper.get('input[aria-label="批次"]').element as HTMLInputElement)
        .value,
    ).toBe("");

    await wrapper.get("form").trigger("submit");
    expect(wrapper.text()).toContain("请填写高考省份");
    expect(wrapper.emitted("submit")).toBeUndefined();
  });
});
