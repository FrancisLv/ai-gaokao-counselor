import { describe, expect, it } from "vitest";

import {
  formatCNYInput,
  formatCNYMicroAmount,
  formatQuotaAmount,
  parseCNYInputToMicro,
} from "./quotaFormatting";

describe("formatQuotaAmount", () => {
  it("uses ordinary two-decimal currency formatting", () => {
    expect(formatQuotaAmount("0.024742", "CNY")).toBe("¥0.02");
    expect(formatQuotaAmount("0.3", "CNY")).toBe("¥0.30");
    expect(formatQuotaAmount("0.275258", "CNY")).toBe("¥0.28");
  });

  it("keeps a positive sub-cent balance distinguishable from zero", () => {
    expect(formatQuotaAmount("0.004", "CNY")).toBe("<¥0.01");
    expect(formatQuotaAmount("0", "CNY")).toBe("¥0.00");
  });

  it("falls back cleanly for a non-CNY currency", () => {
    expect(formatQuotaAmount("1.234", "EUR")).toBe("1.234 EUR");
    expect(formatQuotaAmount("1.234", "INVALID")).toBe("1.234 INVALID");
  });
});

describe("CNY_MICRO administration helpers", () => {
  it("displays ledger amounts as two-decimal CNY", () => {
    expect(formatCNYMicroAmount(3_000_000)).toBe("¥3.00");
    expect(formatCNYMicroAmount(950_000)).toBe("¥0.95");
    expect(formatCNYMicroAmount(5_000)).toBe("<¥0.01");
    expect(formatCNYMicroAmount(0)).toBe("¥0.00");
  });

  it("converts between CNY input and exact micro units", () => {
    expect(formatCNYInput(3_000_000)).toBe("3.00");
    expect(formatCNYInput(6_820_000)).toBe("6.82");
    expect(formatCNYInput(2_046_000)).toBe("2.046");
    expect(formatCNYInput(25)).toBe("0.000025");
    expect(parseCNYInputToMicro("3.00")).toBe(3_000_000);
    expect(parseCNYInputToMicro(".5")).toBe(500_000);
    expect(parseCNYInputToMicro("1.234567")).toBe(1_234_567);
    expect(parseCNYInputToMicro("0.000001")).toBe(1);
  });

  it("rejects invalid, negative, and over-precision input", () => {
    expect(parseCNYInputToMicro("")).toBeNull();
    expect(parseCNYInputToMicro("-1.00")).toBeNull();
    expect(parseCNYInputToMicro("1.2345678")).toBeNull();
    expect(parseCNYInputToMicro("1e3")).toBeNull();
  });
});
