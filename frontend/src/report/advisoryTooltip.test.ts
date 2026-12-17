import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  bindAdvisoryTooltips,
  hideAdvisoryTooltip,
} from "./advisoryTooltip";

function setupTrigger(): HTMLButtonElement {
  document.body.innerHTML = `
    <span class="major-advisory-anchor">
      <button
        type="button"
        class="major-advisory-trigger is-matched"
        data-advisory-trigger
        aria-expanded="false"
      >
        体检提醒
      </button>
      <span class="major-advisory-source" hidden>
        <strong class="major-advisory-tooltip-title">体检提醒</strong>
        <span class="major-advisory-match">与你的信息相关</span>
        <ul class="major-advisory-rule-list">
          <li>色盲、色弱谨慎填报。</li>
        </ul>
      </span>
    </span>
  `;
  bindAdvisoryTooltips();
  const trigger = document.querySelector<HTMLButtonElement>(
    "[data-advisory-trigger]",
  )!;
  trigger.getBoundingClientRect = () =>
    ({
      x: 120,
      y: 220,
      top: 220,
      right: 210,
      bottom: 242,
      left: 120,
      width: 90,
      height: 22,
      toJSON: () => ({}),
    }) as DOMRect;
  return trigger;
}

describe("major advisory tooltip", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    hideAdvisoryTooltip();
  });

  afterEach(() => {
    hideAdvisoryTooltip();
    vi.useRealTimers();
    document.body.innerHTML = "";
  });

  it("shows the rule on hover and hides after pointer leave", () => {
    const trigger = setupTrigger();
    trigger.dispatchEvent(new MouseEvent("pointerover", { bubbles: true }));
    const tooltip = document.getElementById("report-advisory-tooltip")!;

    expect(tooltip.hidden).toBe(false);
    expect(tooltip.textContent).toContain("色盲、色弱谨慎填报。");
    expect(tooltip.textContent).toContain("与你的信息相关");
    expect(trigger.getAttribute("aria-expanded")).toBe("true");

    trigger.dispatchEvent(new MouseEvent("pointerout", { bubbles: true }));
    vi.advanceTimersByTime(100);
    expect(tooltip.hidden).toBe(true);
    expect(trigger.getAttribute("aria-expanded")).toBe("false");
  });

  it("supports keyboard focus, Escape, and pinned touch click", () => {
    const trigger = setupTrigger();
    const tooltip = document.getElementById("report-advisory-tooltip")!;

    trigger.dispatchEvent(new FocusEvent("focusin", { bubbles: true }));
    expect(tooltip.hidden).toBe(false);
    document.dispatchEvent(
      new KeyboardEvent("keydown", { key: "Escape", bubbles: true }),
    );
    expect(tooltip.hidden).toBe(true);

    trigger.dispatchEvent(new MouseEvent("click", { bubbles: true }));
    expect(tooltip.hidden).toBe(false);
    trigger.dispatchEvent(new MouseEvent("pointerout", { bubbles: true }));
    vi.advanceTimersByTime(100);
    expect(tooltip.hidden).toBe(false);

    trigger.dispatchEvent(new MouseEvent("click", { bubbles: true }));
    expect(tooltip.hidden).toBe(true);
  });
});
