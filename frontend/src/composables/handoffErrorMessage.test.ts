import { describe, expect, it } from "vitest";

import { handoffErrorMessage } from "./handoffErrorMessage";

describe("handoffErrorMessage", () => {
  it("returns user-facing copy for expired handoffs", () => {
    expect(
      handoffErrorMessage(new Error("READONLY_HANDOFF_EXPIRED")),
    ).toBe("原方案已更新或已过期，请重新发起修改。");
  });

  it("returns user-facing copy for stale handoffs", () => {
    expect(
      handoffErrorMessage(new Error("READONLY_HANDOFF_STALE")),
    ).toBe("原方案已更新或已失效，请重新发起修改。");
  });

  it("returns user-facing copy for cross-principal confirmations", () => {
    expect(handoffErrorMessage(new Error("RUN_FORBIDDEN"))).toBe(
      "无法确认这次方案修改，请从当前报告重新发起。",
    );
  });

  it("leaves unrelated errors to the generic error mapper", () => {
    expect(handoffErrorMessage(new Error("INTERNAL"))).toBeUndefined();
  });
});
