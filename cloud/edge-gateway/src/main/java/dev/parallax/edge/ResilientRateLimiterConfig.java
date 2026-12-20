package dev.parallax.edge;

import org.springframework.cloud.gateway.filter.ratelimit.RateLimiter;
import org.springframework.cloud.gateway.filter.ratelimit.RedisRateLimiter;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.context.annotation.Primary;

/** 把 SCG 的 RedisRateLimiter 包一层降级：Redis 故障时退回进程内令牌桶。 */
@Configuration
public class ResilientRateLimiterConfig {

    @Bean
    @Primary
    public RateLimiter<RedisRateLimiter.Config> resilientRedisRateLimiter(RedisRateLimiter redisRateLimiter) {
        return new ResilientRedisRateLimiter(redisRateLimiter);
    }
}
