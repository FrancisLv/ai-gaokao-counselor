package ratelimit

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"errors"
	"time"

	"github.com/redis/go-redis/v9"
)

var (
	ErrUnavailable = errors.New("RATE_LIMITER_UNAVAILABLE")
)

type Decision struct {
	Allowed    bool
	RetryAfter time.Duration
}

type Lease struct {
	Key   string
	Token string
}

type Limiter interface {
	Take(
		context.Context,
		string,
		int64,
		time.Duration,
	) (Decision, error)
	Acquire(
		context.Context,
		string,
		int64,
		time.Duration,
		time.Duration,
	) (Lease, bool, error)
	Renew(context.Context, Lease, time.Duration) error
	Release(context.Context, Lease) error
	Reset(context.Context, string) error
}

type RedisLimiter struct {
	client *redis.Client
}

func NewRedisLimiter(addr string) *RedisLimiter {
	return &RedisLimiter{
		client: redis.NewClient(&redis.Options{
			Addr: addr,
		}),
	}
}

func (l *RedisLimiter) Ping(ctx context.Context) error {
	if l == nil || l.client == nil {
		return ErrUnavailable
	}
	if err := l.client.Ping(ctx).Err(); err != nil {
		return ErrUnavailable
	}
	return nil
}

var tokenBucketScript = redis.NewScript(`
local capacity = tonumber(ARGV[1])
local window_ms = tonumber(ARGV[2])
if capacity <= 0 or window_ms <= 0 then
  return {0, 1000}
end
local clock = redis.call('TIME')
local now = tonumber(clock[1]) * 1000 + math.floor(tonumber(clock[2]) / 1000)
local bucket = redis.call('HMGET', KEYS[1], 'tokens', 'updated_at')
local tokens = tonumber(bucket[1])
local updated_at = tonumber(bucket[2])
if not tokens or not updated_at then
  tokens = capacity
  updated_at = now
else
  local elapsed = math.max(0, now - updated_at)
  tokens = math.min(capacity, tokens + elapsed * capacity / window_ms)
end
local allowed = 0
local retry_after = 0
if tokens >= 1 then
  tokens = tokens - 1
  allowed = 1
else
  retry_after = math.ceil((1 - tokens) * window_ms / capacity)
end
redis.call('HSET', KEYS[1], 'tokens', tokens, 'updated_at', now)
redis.call('PEXPIRE', KEYS[1], math.max(window_ms * 2, 1000))
return {allowed, retry_after}
`)

func (l *RedisLimiter) Take(
	ctx context.Context,
	key string,
	capacity int64,
	window time.Duration,
) (Decision, error) {
	if l == nil || l.client == nil {
		return Decision{}, ErrUnavailable
	}
	result, err := tokenBucketScript.Run(
		ctx,
		l.client,
		[]string{key},
		capacity,
		window.Milliseconds(),
	).Int64Slice()
	if err != nil || len(result) != 2 {
		return Decision{}, ErrUnavailable
	}
	return Decision{
		Allowed:    result[0] == 1,
		RetryAfter: time.Duration(result[1]) * time.Millisecond,
	}, nil
}

var acquireScript = redis.NewScript(`
local token = ARGV[1]
local capacity = tonumber(ARGV[2])
local ttl_ms = tonumber(ARGV[3])
local clock = redis.call('TIME')
local now = tonumber(clock[1]) * 1000 + math.floor(tonumber(clock[2]) / 1000)
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', now)
local count = redis.call('ZCARD', KEYS[1])
if count >= capacity then
  local oldest = redis.call('ZRANGE', KEYS[1], 0, 0, 'WITHSCORES')
  local retry_after = 100
  if oldest and #oldest >= 2 then
    retry_after = math.max(100, tonumber(oldest[2]) - now)
  end
  redis.call('PEXPIRE', KEYS[1], ttl_ms)
  return {0, retry_after}
end
redis.call('ZADD', KEYS[1], now + ttl_ms, token)
redis.call('PEXPIRE', KEYS[1], ttl_ms)
return {1, 0}
`)

func (l *RedisLimiter) Acquire(
	ctx context.Context,
	key string,
	capacity int64,
	ttl time.Duration,
	wait time.Duration,
) (Lease, bool, error) {
	if l == nil || l.client == nil {
		return Lease{}, false, ErrUnavailable
	}
	token, err := randomToken()
	if err != nil {
		return Lease{}, false, ErrUnavailable
	}
	deadline := time.Now().Add(wait)
	for {
		result, err := acquireScript.Run(
			ctx,
			l.client,
			[]string{key},
			token,
			capacity,
			ttl.Milliseconds(),
		).Int64Slice()
		if err != nil || len(result) != 2 {
			return Lease{}, false, ErrUnavailable
		}
		if result[0] == 1 {
			return Lease{Key: key, Token: token}, true, nil
		}
		if time.Now().After(deadline) {
			return Lease{}, false, nil
		}
		delay := time.Duration(result[1]) * time.Millisecond
		if delay > 100*time.Millisecond {
			delay = 100 * time.Millisecond
		}
		timer := time.NewTimer(delay)
		select {
		case <-ctx.Done():
			timer.Stop()
			return Lease{}, false, nil
		case <-timer.C:
		}
	}
}

func (l *RedisLimiter) Release(
	ctx context.Context,
	lease Lease,
) error {
	if l == nil || l.client == nil {
		return ErrUnavailable
	}
	if err := l.client.ZRem(ctx, lease.Key, lease.Token).Err(); err != nil {
		return ErrUnavailable
	}
	return nil
}

var renewLeaseScript = redis.NewScript(`
if not redis.call('ZSCORE', KEYS[1], ARGV[1]) then
  return 0
end
local clock = redis.call('TIME')
local now = tonumber(clock[1]) * 1000 + math.floor(tonumber(clock[2]) / 1000)
local ttl_ms = tonumber(ARGV[2])
redis.call('ZADD', KEYS[1], now + ttl_ms, ARGV[1])
redis.call('PEXPIRE', KEYS[1], ttl_ms)
return 1
`)

func (l *RedisLimiter) Renew(
	ctx context.Context,
	lease Lease,
	ttl time.Duration,
) error {
	if l == nil || l.client == nil {
		return ErrUnavailable
	}
	result, err := renewLeaseScript.Run(
		ctx,
		l.client,
		[]string{lease.Key},
		lease.Token,
		ttl.Milliseconds(),
	).Int64()
	if err != nil || result != 1 {
		return ErrUnavailable
	}
	return nil
}

func (l *RedisLimiter) Reset(ctx context.Context, key string) error {
	if l == nil || l.client == nil {
		return ErrUnavailable
	}
	if err := l.client.Del(ctx, key).Err(); err != nil {
		return ErrUnavailable
	}
	return nil
}

func randomToken() (string, error) {
	var value [16]byte
	if _, err := rand.Read(value[:]); err != nil {
		return "", err
	}
	return hex.EncodeToString(value[:]), nil
}
