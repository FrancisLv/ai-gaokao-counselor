import { afterEach, describe, expect, it, vi } from "vitest";

import {
  confirmRunHandoff,
  createPlan,
  getWishlistDraft,
  GatewayError,
  listWishlists,
  reviewAdminCharterEligibilityAdvisory,
  updateExamContext,
} from "./gateway";

describe("formal report eligibility target", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("同一会话提交正式报告时携带待核验专业组", async () => {
    const fetchMock = vi.fn(async (
      _input: RequestInfo | URL,
      _init?: RequestInit,
    ) =>
      new Response(
        JSON.stringify({
          sessionId: "session-1",
          runId: "run-formal",
          status: "accepted",
        }),
        {
          status: 200,
          headers: { "Content-Type": "application/json" },
        },
      ),
    );
    vi.stubGlobal("fetch", fetchMock);

    await createPlan(
      {
        province: "湖南",
        applicationYear: 2025,
        category: "物理类",
        batch: "本科批",
        score: 612,
        subjects: ["物理", "化学", "生物"],
        riskAppetite: "balanced",
        priorityDims: ["major", "location"],
        interests: [],
        preferredCities: [],
        preferredTiers: [],
        requiredProvinces: [],
        excludedProvinces: [],
        requiredCities: [],
        excludedCities: [],
        requiredTiers: [],
        requiredMajorNames: [],
        requiredMajorKeywords: [],
        excludedMajorKeywords: [],
        excludedMajorNames: [],
        excludedUniversities: [],
      },
      "plan-key",
      [],
      "session-1",
      {
        universityCode: "1001",
        universityName: "北京工业大学",
        majorGroup: "203",
        schoolId: "school-1001",
      },
    );

    const body = JSON.parse(
      String(fetchMock.mock.calls[0]![1]!.body),
    );
    const plan = JSON.parse(body.user_text);
    expect(plan.session_id).toBe("session-1");
    expect(plan.pending_eligibility_target).toEqual({
      university_code: "1001",
      university_name: "北京工业大学",
      major_group: "203",
      school_id: "school-1001",
    });
  });
});

describe("readonly inquiry handoff", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("confirms a server-issued handoff with an idempotency key", async () => {
    const fetchMock = vi.fn(async (
      _input: RequestInfo | URL,
      _init?: RequestInit,
    ) =>
      new Response(
        JSON.stringify({
          handoffId: "00000000-0000-0000-0000-000000000010",
          sessionId: "00000000-0000-0000-0000-000000000002",
          runId: "00000000-0000-0000-0000-000000000005",
          taskKind: "REVISE_PLAN",
          status: "QUEUED",
          replayed: false,
        }),
        {
          status: 200,
          headers: { "Content-Type": "application/json" },
        },
      ),
    );
    vi.stubGlobal("fetch", fetchMock);

    const reply = await confirmRunHandoff(
      "00000000-0000-0000-0000-000000000010",
      "handoff-confirm-1",
    );

    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe(
      "/v1/run-handoffs/00000000-0000-0000-0000-000000000010:confirm",
    );
    expect(init?.method).toBe("POST");
    expect(JSON.parse(String(init?.body))).toEqual({
      idempotencyKey: "handoff-confirm-1",
    });
    expect(reply.runId).toBe(
      "00000000-0000-0000-0000-000000000005",
    );
  });
});

describe("account exam context", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("updates the authoritative exam year and subjects", async () => {
    const fetchMock = vi.fn(async (
      _input: RequestInfo | URL,
      _init?: RequestInit,
    ) =>
      new Response(
        JSON.stringify({
          account: {
            accountId: "account-1",
            username: "candidate",
            nickname: "考生",
            applicationYear: 2025,
            subjects: ["物理", "化学", "生物"],
          },
        }),
        {
          status: 200,
          headers: { "Content-Type": "application/json" },
        },
      ),
    );
    vi.stubGlobal("fetch", fetchMock);

    const reply = await updateExamContext(
      2025,
      ["物理", "化学", "生物"],
    );

    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/v1/account/exam-context");
    expect(init?.method).toBe("PUT");
    expect(JSON.parse(String(init?.body))).toEqual({
      application_year: 2025,
      subjects: ["物理", "化学", "生物"],
    });
    expect(reply.account.applicationYear).toBe(2025);
  });
});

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

describe("personalized content access", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("preserves blocked markers from wishlist reads", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.startsWith("/v1/wishlists")) {
          return new Response(
            JSON.stringify({
              wishlists: [],
              personalizedContentBlocked: true,
              personalizedContentBlockReason:
                "GLOBAL_HEALTH_PREREQUISITE_STOPPED",
            }),
            {
              status: 200,
              headers: { "Content-Type": "application/json" },
            },
          );
        }
        if (url.endsWith("/wishlist-draft")) {
          return new Response(
            JSON.stringify({
              personalizedContentBlocked: true,
              personalizedContentBlockReason:
                "GLOBAL_HEALTH_PREREQUISITE_STOPPED",
            }),
            {
              status: 200,
              headers: { "Content-Type": "application/json" },
            },
          );
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );

    await expect(listWishlists()).resolves.toEqual({
      items: [],
      personalizedContentBlocked: true,
      personalizedContentBlockReason:
        "GLOBAL_HEALTH_PREREQUISITE_STOPPED",
    });
    await expect(getWishlistDraft("result-1")).resolves.toEqual({
      draft: null,
      personalizedContentBlocked: true,
      personalizedContentBlockReason:
        "GLOBAL_HEALTH_PREREQUISITE_STOPPED",
    });
  });
});
