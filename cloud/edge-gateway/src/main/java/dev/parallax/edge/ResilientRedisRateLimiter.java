package dev.parallax.edge;

import java.time.Duration;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.atomic.AtomicLong;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

import org.springframework.cloud.gateway.filter.ratelimit.RateLimiter;
import org.springframework.cloud.gateway.filter.ratelimit.RedisRateLimiter;

import reactor.core.publisher.Mono;

/**
 * Redis 限流（RequestRateLimiter）的故障降级包装：Redis 不可用或超时（默认 300ms）时
 * 退回进程内令牌桶继续提供服务（fail-open 于 Redis，而不是把入口打成 500），并打 WARN/计数。
 *
 * <p>注意：这是单实例内存桶，多实例之间不共享配额；Redis 恢复后自动回到 Redis 计数。
 */
public class ResilientRedisRateLimiter implements RateLimiter<RedisRateLimiter.Config> {

    private static final Logger log = LoggerFactory.getLogger(ResilientRedisRateLimiter.class);
    private static final Duration REDIS_TIMEOUT = Duration.ofMillis(300);

    private final RedisRateLimiter delegate;
    private final ConcurrentHashMap<String, TokenBucket> fallbackBuckets = new ConcurrentHashMap<>();
    private final AtomicLong fallbackCount = new AtomicLong();

    public ResilientRedisRateLimiter(RedisRateLimiter delegate) {
        this.delegate = delegate;
    }

    @Override
    public Mono<Response> isAllowed(String routeId, String id) {
        return delegate.isAllowed(routeId, id)
                .timeout(REDIS_TIMEOUT)
                .onErrorResume(ex -> {
                    long count = fallbackCount.incrementAndGet();
                    log.warn("Redis rate limiter unavailable (fallback #{}, route={}): {}",
                            count, routeId, ex.toString());
                    return Mono.just(fallback(routeId, id));
                });
    }

    private Response fallback(String routeId, String id) {
        Map<String, RedisRateLimiter.Config> configs = delegate.getConfig();
        RedisRateLimiter.Config cfg = configs.get(routeId);
        if (cfg == null) {
            cfg = configs.values().stream().findFirst().orElse(new RedisRateLimiter.Config());
        }
        int replenish = Math.max(1, cfg.getReplenishRate());
        int burst = Math.max(1, cfg.getBurstCapacity());
        int requested = Math.max(1, cfg.getRequestedTokens());
        TokenBucket bucket = fallbackBuckets.computeIfAbsent(
                routeId + ":" + id, ignored -> new TokenBucket(burst));
        boolean allowed = bucket.tryConsume(requested, replenish, burst);
        return new Response(allowed, Map.of(
                "X-RateLimit-Remaining", String.valueOf(bucket.tokens()),
                "X-RateLimit-Burst-Capacity", String.valueOf(burst),
                "X-RateLimit-Replenish-Rate", String.valueOf(replenish)));
    }

    public long fallbackCount() {
        return fallbackCount.get();
    }

    @Override
    public Map<String, RedisRateLimiter.Config> getConfig() {
        return delegate.getConfig();
    }

    @Override
    public Class<RedisRateLimiter.Config> getConfigClass() {
        return delegate.getConfigClass();
    }

    @Override
    public RedisRateLimiter.Config newConfig() {
        return delegate.newConfig();
    }

    private static final class TokenBucket {
        private double tokens;
        private long lastRefillNanos = System.nanoTime();

        private TokenBucket(int capacity) {
            this.tokens = capacity;
        }

        synchronized boolean tryConsume(int requested, int replenishPerSecond, int capacity) {
            long now = System.nanoTime();
            double elapsedSeconds = (now - lastRefillNanos) / 1_000_000_000.0;
            lastRefillNanos = now;
            tokens = Math.min(capacity, tokens + elapsedSeconds * replenishPerSecond);
            if (tokens < requested) {
                return false;
            }
            tokens -= requested;
            return true;
        }

        synchronized long tokens() {
            return Math.max(0, (long) Math.floor(tokens));
        }
    }
}
