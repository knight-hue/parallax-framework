package dev.parallax.gateway.cloud;

import java.util.UUID;

/** 非 Web 请求线程（Feign 调用等）的 traceId 兜底：优先沿用 MDC 中的值。 */
public final class CloudTrace {

    private CloudTrace() {}

    public static String current() {
        String current = dev.parallax.gateway.common.TraceFilter.currentTraceId();
        if (current != null && !current.isBlank()) {
            return current;
        }
        return UUID.randomUUID().toString().replace("-", "").substring(0, 16);
    }
}
