import { afterEach, describe, expect, it, vi } from "vitest";

import {
  GatewayError,
  reviewAdminCharterEligibilityAdvisory,
} from "./gateway";

describe("admin charter eligibility advisory review", () => {
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it("times out and cancels a review request that never returns", async () => {
    vi.useFakeTimers();
    let signal: AbortSignal | undefined;
    vi.stubGlobal(
      "fetch",
      vi.fn((_input: RequestInfo | URL, init?: RequestInit) => {
        signal = init?.signal ?? undefined;
        return new Promise<Response>((_resolve, reject) => {
          signal?.addEventListener("abort", () => {
            reject(new DOMException("The operation was aborted.", "AbortError"));
          });
        });
      }),
    );

    const request = reviewAdminCharterEligibilityAdvisory({
      batchId: "batch-1",
      docId: "charter:1",
      advisoryId: "advisory-1",
      decision: "APPROVED",
      reviewNote: "提醒条件和专业范围准确。",
      idempotencyKey: "review-1",
    });
    const rejection = expect(request).rejects.toEqual(
      new GatewayError(
        "提交审核超时，审核说明已保留，请检查网络后重试。",
        408,
      ),
    );

    await vi.advanceTimersByTimeAsync(15_000);

    await rejection;
    expect(signal?.aborted).toBe(true);
  });

  it("times out even when the transport ignores abort signals", async () => {
    vi.useFakeTimers();
    vi.stubGlobal("fetch", vi.fn(() => new Promise<Response>(() => {})));

    const request = reviewAdminCharterEligibilityAdvisory({
      batchId: "batch-1",
      docId: "charter:1",
      advisoryId: "advisory-1",
      decision: "APPROVED",
      reviewNote: "提醒条件和专业范围准确。",
      idempotencyKey: "review-1",
    });
    const rejection = expect(request).rejects.toEqual(
      new GatewayError(
        "提交审核超时，审核说明已保留，请检查网络后重试。",
        408,
      ),
    );

    await vi.advanceTimersByTimeAsync(15_000);
    await rejection;
  });
});
