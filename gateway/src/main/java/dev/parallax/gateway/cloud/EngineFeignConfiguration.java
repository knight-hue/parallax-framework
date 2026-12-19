package dev.parallax.gateway.cloud;

import java.util.concurrent.TimeUnit;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Bean;

import feign.Request;
import feign.RequestInterceptor;
import feign.Retryer;

/**
 * 调引擎的 Feign 客户端公共配置：内部令牌、traceId 透传、短超时、不隐式重试。
 *
 * <p>刻意不加 {@code @Configuration}：只作为 {@code @FeignClient(configuration=...)} 的子上下文配置，
 * 避免成为全局 Bean 影响其它 HTTP 调用。
 */
public class EngineFeignConfiguration {

    @Bean
    public RequestInterceptor engineAuthInterceptor(
            @Value("${parallax.gateway.internal-token:}") String token) {
        return template -> {
            if (token != null && !token.isBlank()) {
                template.header("X-Internal-Token", token);
            }
            template.header("X-Trace-Id", CloudTrace.current());
        };
    }

    @Bean
    public Request.Options engineRequestOptions() {
        return new Request.Options(3, TimeUnit.SECONDS, 5, TimeUnit.SECONDS, true);
    }

    @Bean
    public Retryer engineRetryer() {
        return Retryer.NEVER_RETRY;
    }
}
