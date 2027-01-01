export function formatQuotaAmount(
  amount: string,
  currency: string,
): string {
  const numeric = Number(amount);
  if (!Number.isFinite(numeric)) {
    return currency === "CNY" ? `¥${amount}` : `${amount} ${currency}`;
  }
  if (currency !== "CNY") {
    return `${amount} ${currency}`;
  }
  if (numeric > 0 && numeric < 0.01) {
    return "<¥0.01";
  }
  try {
    return new Intl.NumberFormat("zh-CN", {
      style: "currency",
      currency: "CNY",
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    }).format(numeric);
  } catch {
    return `${amount} ${currency}`;
  }
}

export function formatCNYMicroAmount(micro: number): string {
  if (!Number.isFinite(micro)) return "¥—";
  return formatQuotaAmount(
    (micro / 1_000_000).toFixed(6),
    "CNY",
  );
}

export function formatCNYInput(micro: number): string {
  if (!Number.isFinite(micro) || micro < 0) return "";
  const amount = Math.trunc(micro);
  const whole = Math.floor(amount / 1_000_000);
  const fraction = String(amount % 1_000_000)
    .padStart(6, "0")
    .replace(/0+$/, "");
  return `${whole}.${fraction.length >= 2 ? fraction : fraction.padEnd(2, "0")}`;
}

export function parseCNYInputToMicro(value: string): number | null {
  const trimmed = value.trim();
  const normalized = trimmed.startsWith(".") ? `0${trimmed}` : trimmed;
  const match = /^(\d+)(?:\.(\d{1,6}))?$/.exec(normalized);
  if (!match) return null;
  const fraction = BigInt((match[2] ?? "").padEnd(6, "0"));
  const micro = BigInt(match[1]) * 1_000_000n + fraction;
  if (micro > BigInt(Number.MAX_SAFE_INTEGER)) return null;
  return Number(micro);
}
