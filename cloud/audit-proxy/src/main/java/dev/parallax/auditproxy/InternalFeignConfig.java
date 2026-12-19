package dev.parallax.auditproxy;

import java.util.concurrent.TimeUnit;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Bean;

import feign.Request;
import feign.RequestInterceptor;
import feign.Response;
import feign.Retryer;
import feign.codec.ErrorDecoder;

/** 调平台内部接口的 Feign 配置：内部令牌 + traceId、短超时、不重试、非 2xx 原样抛出。 */
public class InternalFeignConfig {

    @Bean
    public RequestInterceptor internalAuthInterceptor(
            @Value("${parallax.gateway.internal-token:}") String token) {
        return template -> {
            if (token != null && !token.isBlank()) {
                template.header("X-Internal-Token", token);
            }
            String traceId = TraceFilter.currentTraceId();
            if (traceId == null || traceId.isBlank()) {
                traceId = dev.parallax.auditproxy.TraceFilter.currentTraceId();
            }
            if (traceId != null && !traceId.isBlank()) {
                template.header("X-Trace-Id", traceId);
            }
        };
    }

    @Bean
    public Request.Options internalRequestOptions() {
        return new Request.Options(2, TimeUnit.SECONDS, 5, TimeUnit.SECONDS, true);
    }

    @Bean
    public Retryer internalRetryer() {
        return Retryer.NEVER_RETRY;
    }

    @Bean
    public ErrorDecoder internalErrorDecoder() {
        return new ErrorDecoder.Default();
    }

    @SuppressWarnings("unused")
    private static boolean success(Response response) {
        return response.status() >= 200 && response.status() < 300;
    }
}
