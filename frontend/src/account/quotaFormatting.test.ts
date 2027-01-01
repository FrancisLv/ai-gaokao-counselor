import { describe, expect, it } from "vitest";

import { formatQuotaAmount } from "./quotaFormatting";

describe("formatQuotaAmount", () => {
  it("uses ordinary two-decimal currency formatting", () => {
    expect(formatQuotaAmount("0.024742", "USD")).toBe("$0.02");
    expect(formatQuotaAmount("0.3", "USD")).toBe("$0.30");
    expect(formatQuotaAmount("0.275258", "USD")).toBe("$0.28");
  });

  it("keeps a positive sub-cent balance distinguishable from zero", () => {
    expect(formatQuotaAmount("0.004", "USD")).toBe("<$0.01");
    expect(formatQuotaAmount("0", "USD")).toBe("$0.00");
  });

  it("falls back cleanly for a non-USD currency", () => {
    expect(formatQuotaAmount("1.234", "CNY")).toBe("1.234 CNY");
    expect(formatQuotaAmount("1.234", "INVALID")).toBe("1.234 INVALID");
  });
});
