package dev.parallax.edge;

import org.springframework.cloud.gateway.filter.ratelimit.KeyResolver;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

import reactor.core.publisher.Mono;

/**
 * 按调用方维度的限流键：优先信任头里的凭据 id（API Key 调用方），其次操作员主体，
 * 最后退回连接对端地址。授权过滤器在路由过滤器之前执行，所以这里能读到已注入的信任头。
 */
@Configuration
public class EdgeRateLimitConfig {

    @Bean
    public KeyResolver callerKeyResolver() {
        return exchange -> {
            var headers = exchange.getRequest().getHeaders();
            String key = firstNonBlank(
                    headers.getFirst(EdgeAuthorizationFilter.CREDENTIAL_HEADER),
                    headers.getFirst(EdgeAuthorizationFilter.OPERATOR_HEADER));
            if (key == null) {
                var remote = exchange.getRequest().getRemoteAddress();
                key = remote != null && remote.getAddress() != null
                        ? remote.getAddress().getHostAddress()
                        : "unknown";
            }
            return Mono.just(key);
        };
    }

    private static String firstNonBlank(String... values) {
        for (String value : values) {
            if (value != null && !value.isBlank()) {
                return value;
            }
        }
        return null;
    }
}
