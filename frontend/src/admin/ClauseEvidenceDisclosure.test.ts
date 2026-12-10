import { mount } from "@vue/test-utils";
import { nextTick } from "vue";
import { describe, expect, it, vi } from "vitest";

import ClauseEvidenceDisclosure from "./ClauseEvidenceDisclosure.vue";

function mockEvidenceHeight(scrollHeight: number): () => void {
  const originalScrollHeight = Object.getOwnPropertyDescriptor(
    HTMLElement.prototype,
    "scrollHeight",
  );
  const computedStyle = vi
    .spyOn(window, "getComputedStyle")
    .mockReturnValue({ lineHeight: "20px" } as CSSStyleDeclaration);
  Object.defineProperty(HTMLElement.prototype, "scrollHeight", {
    configurable: true,
    get() {
      return this.classList.contains("clause-evidence-content")
        ? scrollHeight
        : 0;
    },
  });
  return () => {
    computedStyle.mockRestore();
    if (originalScrollHeight) {
      Object.defineProperty(
        HTMLElement.prototype,
        "scrollHeight",
        originalScrollHeight,
      );
    } else {
      delete (HTMLElement.prototype as { scrollHeight?: number }).scrollHeight;
    }
  };
}

describe("ClauseEvidenceDisclosure", () => {
  it("shows up to five lines directly and highlights matched text", async () => {
    const restore = mockEvidenceHeight(80);
    const wrapper = mount(ClauseEvidenceDisclosure, {
      props: {
        sourceLabel: "第十七条",
        segments: [
          { text: "报考英语专业的考生，", highlighted: false },
          { text: "外语语种要求为英语。", highlighted: true },
        ],
      },
    });
    await nextTick();

    expect(wrapper.text()).toContain("查看原文证据");
    expect(wrapper.get("mark").text()).toBe("外语语种要求为英语。");
    expect(wrapper.find(".clause-evidence-content").classes()).not.toContain(
      "collapsed",
    );
    expect(wrapper.find(".clause-evidence-disclosure button").exists()).toBe(
      false,
    );
    restore();
  });

  it("collapses more than five lines until the reviewer expands it", async () => {
    const restore = mockEvidenceHeight(140);
    const wrapper = mount(ClauseEvidenceDisclosure, {
      props: {
        segments: [{ text: "较长的招生章程原文。", highlighted: false }],
      },
    });
    await nextTick();
    await nextTick();

    const content = wrapper.get(".clause-evidence-content");
    const toggle = wrapper.get(".clause-evidence-disclosure button");
    expect(content.classes()).toContain("collapsed");
    expect(toggle.text()).toBe("展开原文证据");
    expect(toggle.attributes("aria-expanded")).toBe("false");

    await toggle.trigger("click");
    expect(content.classes()).not.toContain("collapsed");
    expect(toggle.text()).toBe("收起原文证据");
    expect(toggle.attributes("aria-expanded")).toBe("true");
    restore();
  });
});
