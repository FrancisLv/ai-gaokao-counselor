export function handoffErrorMessage(cause: unknown): string | undefined {
  const message = cause instanceof Error ? cause.message : String(cause ?? "");

  if (message.includes("READONLY_HANDOFF_EXPIRED")) {
    return "原方案已更新或已过期，请重新发起修改。";
  }
  if (message.includes("READONLY_HANDOFF_STALE")) {
    return "原方案已更新或已失效，请重新发起修改。";
  }
  if (message.includes("RUN_FORBIDDEN")) {
    return "无法确认这次方案修改，请从当前报告重新发起。";
  }
  return undefined;
}
