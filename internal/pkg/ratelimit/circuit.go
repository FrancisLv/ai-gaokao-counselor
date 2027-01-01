package ratelimit

import (
	"context"
	"strconv"
	"time"

	"github.com/redis/go-redis/v9"
)

type CircuitBreaker interface {
	Allow(
		context.Context,
		string,
		string,
	) (bool, time.Duration, error)
	RecordSuccess(context.Context, string, string) error
	RecordFailure(context.Context, string, string) error
}

type CircuitSnapshot struct {
	State           string
	FailureCount    int64
	OpenUntil       time.Time
	LastRecoveredAt time.Time
}

type CircuitStatusReader interface {
	Snapshot(context.Context, string, string) (CircuitSnapshot, error)
}

type RedisCircuitBreaker struct {
	client        *redis.Client
	failureLimit  int64
	openDuration  time.Duration
	probeDuration time.Duration
}

func NewRedisCircuitBreaker(
	addr string,
	failureLimit int64,
	openDuration time.Duration,
) *RedisCircuitBreaker {
	if failureLimit <= 0 {
		failureLimit = 3
	}
	if openDuration <= 0 {
		openDuration = 30 * time.Second
	}
	return &RedisCircuitBreaker{
		client:        redis.NewClient(&redis.Options{Addr: addr}),
		failureLimit:  failureLimit,
		openDuration:  openDuration,
		probeDuration: 5 * time.Second,
	}
}

func (b *RedisCircuitBreaker) Ping(ctx context.Context) error {
	if b == nil || b.client == nil {
		return ErrUnavailable
	}
	if err := b.client.Ping(ctx).Err(); err != nil {
		return ErrUnavailable
	}
	return nil
}

func circuitKeys(provider string, model string) []string {
	base := "llm:circuit:" + provider + ":" + model
	return []string{
		base + ":state",
		base + ":open_until",
		base + ":probe",
		base + ":failures",
		base + ":last_recovered_at",
	}
}

var circuitAllowScript = redis.NewScript(`
local state = redis.call('GET', KEYS[1])
if not state or state == 'CLOSED' then
  return {1, 0}
end
local clock = redis.call('TIME')
local now = tonumber(clock[1]) * 1000 + math.floor(tonumber(clock[2]) / 1000)
if state == 'OPEN' then
  local open_until = tonumber(redis.call('GET', KEYS[2]) or '0')
  if now < open_until then
    return {0, open_until - now}
  end
  if redis.call('SET', KEYS[3], '1', 'NX', 'PX', ARGV[1]) then
    redis.call('SET', KEYS[1], 'HALF_OPEN')
    return {1, 0}
  end
  return {0, 100}
end
return {0, 100}
`)

var circuitRecordScript = redis.NewScript(`
local success = ARGV[1] == '1'
if success then
  local previous = redis.call('GET', KEYS[1])
  if previous == 'OPEN' or previous == 'HALF_OPEN' then
    local clock = redis.call('TIME')
    local recovered_at = tonumber(clock[1]) * 1000 + math.floor(tonumber(clock[2]) / 1000)
    redis.call('SET', KEYS[5], recovered_at)
  end
  redis.call('DEL', KEYS[1], KEYS[2], KEYS[3], KEYS[4])
  return 1
end
local state = redis.call('GET', KEYS[1])
local clock = redis.call('TIME')
local now = tonumber(clock[1]) * 1000 + math.floor(tonumber(clock[2]) / 1000)
local threshold = tonumber(ARGV[2])
local open_ms = tonumber(ARGV[3])
if state == 'HALF_OPEN' then
  redis.call('SET', KEYS[1], 'OPEN')
  redis.call('SET', KEYS[2], now + open_ms)
  redis.call('DEL', KEYS[3])
  return 1
end
local failures = redis.call('INCR', KEYS[4])
redis.call('PEXPIRE', KEYS[4], open_ms * 10)
if failures >= threshold then
  redis.call('SET', KEYS[1], 'OPEN')
  redis.call('SET', KEYS[2], now + open_ms)
  redis.call('DEL', KEYS[3])
end
return failures
`)

func (b *RedisCircuitBreaker) Allow(
	ctx context.Context,
	provider string,
	model string,
) (bool, time.Duration, error) {
	if b == nil || b.client == nil {
		return false, 0, ErrUnavailable
	}
	result, err := circuitAllowScript.Run(
		ctx,
		b.client,
		circuitKeys(provider, model),
		b.probeDuration.Milliseconds(),
	).Int64Slice()
	if err != nil || len(result) != 2 {
		return false, 0, ErrUnavailable
	}
	return result[0] == 1,
		time.Duration(result[1]) * time.Millisecond,
		nil
}

func (b *RedisCircuitBreaker) Snapshot(
	ctx context.Context,
	provider string,
	model string,
) (CircuitSnapshot, error) {
	if b == nil || b.client == nil {
		return CircuitSnapshot{}, ErrUnavailable
	}
	keys := circuitKeys(provider, model)
	values, err := b.client.MGet(
		ctx,
		keys[0],
		keys[1],
		keys[3],
		keys[4],
	).Result()
	if err != nil || len(values) != 4 {
		return CircuitSnapshot{}, ErrUnavailable
	}
	snapshot := CircuitSnapshot{State: "CLOSED"}
	if state, ok := values[0].(string); ok && state != "" {
		snapshot.State = state
	}
	snapshot.FailureCount = parseRedisInt64(values[2])
	if openUntil := parseRedisInt64(values[1]); openUntil > 0 {
		snapshot.OpenUntil = time.UnixMilli(openUntil).UTC()
	}
	if recoveredAt := parseRedisInt64(values[3]); recoveredAt > 0 {
		snapshot.LastRecoveredAt = time.UnixMilli(recoveredAt).UTC()
	}
	return snapshot, nil
}

func parseRedisInt64(value any) int64 {
	switch typed := value.(type) {
	case string:
		parsed, _ := strconv.ParseInt(typed, 10, 64)
		return parsed
	case []byte:
		parsed, _ := strconv.ParseInt(string(typed), 10, 64)
		return parsed
	case int64:
		return typed
	default:
		return 0
	}
}

func (b *RedisCircuitBreaker) RecordSuccess(
	ctx context.Context,
	provider string,
	model string,
) error {
	return b.record(ctx, provider, model, true)
}

func (b *RedisCircuitBreaker) RecordFailure(
	ctx context.Context,
	provider string,
	model string,
) error {
	return b.record(ctx, provider, model, false)
}

func (b *RedisCircuitBreaker) record(
	ctx context.Context,
	provider string,
	model string,
	success bool,
) error {
	if b == nil || b.client == nil {
		return ErrUnavailable
	}
	value := "0"
	if success {
		value = "1"
	}
	if err := circuitRecordScript.Run(
		ctx,
		b.client,
		circuitKeys(provider, model),
		value,
		b.failureLimit,
		b.openDuration.Milliseconds(),
	).Err(); err != nil {
		return ErrUnavailable
	}
	return nil
}
