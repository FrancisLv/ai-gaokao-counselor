import { describe, expect, it, vi } from "vitest";

import { stableIdempotencyAttempt } from "./idempotency";

describe("stableIdempotencyAttempt", () => {
  it("reuses the key only for an identical request", () => {
    const createKey = vi
      .fn<() => string>()
      .mockReturnValueOnce("key-1")
      .mockReturnValueOnce("key-2");

    const first = stableIdempotencyAttempt(
      null,
      '{"profile":600}',
      createKey,
    );
    const replay = stableIdempotencyAttempt(
      first,
      '{"profile":600}',
      createKey,
    );
    const changed = stableIdempotencyAttempt(
      replay,
      '{"profile":601}',
      createKey,
    );

    expect(replay.key).toBe("key-1");
    expect(changed.key).toBe("key-2");
    expect(createKey).toHaveBeenCalledTimes(2);
  });
});
