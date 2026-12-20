package dev.parallax.edge;

import static org.assertj.core.api.Assertions.assertThat;

import java.util.Map;

import org.junit.jupiter.api.Test;
import org.springframework.cloud.gateway.filter.ratelimit.RateLimiter;
import org.springframework.cloud.gateway.filter.ratelimit.RedisRateLimiter;

import reactor.core.publisher.Mono;

class ResilientRedisRateLimiterTest {

    @Test
    void fallsBackToInMemoryBucketWhenRedisFails() {
        RedisRateLimiter failing = new RedisRateLimiter(1, 1) {
            @Override
            public Mono<Response> isAllowed(String routeId, String id) {
                return Mono.error(new IllegalStateException("redis down"));
            }
        };
        failing.getConfig().put("r",
                new RedisRateLimiter.Config().setReplenishRate(1).setBurstCapacity(1).setRequestedTokens(1));
        ResilientRedisRateLimiter limiter = new ResilientRedisRateLimiter(failing);

        RateLimiter.Response first = limiter.isAllowed("r", "caller").block();
        RateLimiter.Response second = limiter.isAllowed("r", "caller").block();

        assertThat(first).isNotNull();
        assertThat(first.isAllowed()).isTrue();
        assertThat(second).isNotNull();
        assertThat(second.isAllowed()).isFalse();
        assertThat(limiter.fallbackCount()).isEqualTo(2);
    }

    @Test
    void delegatesNormalResponsesToRedisLimiter() {
        RedisRateLimiter healthy = new RedisRateLimiter(1, 1) {
            @Override
            public Mono<Response> isAllowed(String routeId, String id) {
                return Mono.just(new Response(true, Map.of("X-Test", "ok")));
            }
        };
        ResilientRedisRateLimiter limiter = new ResilientRedisRateLimiter(healthy);
        RateLimiter.Response response = limiter.isAllowed("r", "caller").block();
        assertThat(response).isNotNull();
        assertThat(response.isAllowed()).isTrue();
        assertThat(limiter.fallbackCount()).isZero();
    }
}
