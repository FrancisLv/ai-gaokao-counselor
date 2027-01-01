export function formatQuotaAmount(
  amount: string,
  currency: string,
): string {
  const numeric = Number(amount);
  if (!Number.isFinite(numeric)) {
    return currency === "USD" ? `$${amount}` : `${amount} ${currency}`;
  }
  if (currency !== "USD") {
    return `${amount} ${currency}`;
  }
  if (numeric > 0 && numeric < 0.01) {
    return "<$0.01";
  }
  try {
    return new Intl.NumberFormat("en-US", {
      style: "currency",
      currency: "USD",
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    }).format(numeric);
  } catch {
    return `${amount} ${currency}`;
  }
}
