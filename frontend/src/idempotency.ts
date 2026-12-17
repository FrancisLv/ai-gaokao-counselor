export interface IdempotencyAttempt {
  payload: string;
  key: string;
}

export function stableIdempotencyAttempt(
  current: IdempotencyAttempt | null,
  payload: string,
  createKey: () => string,
): IdempotencyAttempt {
  if (current?.payload === payload) return current;
  return { payload, key: createKey() };
}
