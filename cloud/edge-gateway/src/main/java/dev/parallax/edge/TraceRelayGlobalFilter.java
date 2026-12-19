package dev.parallax.edge;

import java.security.SecureRandom;
import java.util.HexFormat;
import java.util.UUID;
import java.util.regex.Pattern;

import org.springframework.cloud.gateway.filter.GatewayFilterChain;
import org.springframework.cloud.gateway.filter.GlobalFilter;
import org.springframework.core.Ordered;
import org.springframework.http.server.reactive.ServerHttpRequest;
import org.springframework.stereotype.Component;
import org.springframework.web.server.ServerWebExchange;

import io.micrometer.tracing.Span;
import io.micrometer.tracing.Tracer;
import reactor.core.publisher.Mono;

/**
 * 链路口：沿用或生成 {@code X-Trace-Id}，保证向下游传递合法的 W3C {@code traceparent}，
 * 并把追踪号与运行标签写进响应头。
 *
 * <p>规则（与平台侧 {@code TraceFilter} 一致）：{@code X-Trace-Id} 是跨进程日志关联号，
 * 只接受 {@code [A-Za-z0-9_-]{1,64}}，不合法或缺失时生成 16 位十六进制；
 * {@code traceparent} 由 Micrometer Tracing（Brave）当前 span 派生或生成。
 */
@Component
public class TraceRelayGlobalFilter implements GlobalFilter, Ordered {

    public static final String TRACE_HEADER = "X-Trace-Id";
    public static final String TRACEPARENT_HEADER = "traceparent";
    public static final String RUNTIME_LABEL_HEADER = "X-Parallax-Runtime-Label";

    private static final Pattern VALID_TRACE_ID = Pattern.compile("[A-Za-z0-9_-]{1,64}");
    private static final Pattern VALID_TRACEPARENT =
            Pattern.compile("^[0-9a-f]{2}-[0-9a-f]{32}-[0-9a-f]{16}-[0-9a-f]{2}$");
    private static final SecureRandom RANDOM = new SecureRandom();

    private final Tracer tracer;
    private final RuntimeLabel runtimeLabel;

    public TraceRelayGlobalFilter(Tracer tracer, RuntimeLabel runtimeLabel) {
        this.tracer = tracer;
        this.runtimeLabel = runtimeLabel;
    }

    @Override
    public Mono<Void> filter(ServerWebExchange exchange, GatewayFilterChain chain) {
        String traceId = exchange.getRequest().getHeaders().getFirst(TRACE_HEADER);
        if (traceId == null || !VALID_TRACE_ID.matcher(traceId).matches()) {
            traceId = UUID.randomUUID().toString().replace("-", "").substring(0, 16);
        }
        String traceparent = exchange.getRequest().getHeaders().getFirst(TRACEPARENT_HEADER);
        if (traceparent == null || !VALID_TRACEPARENT.matcher(traceparent).matches()) {
            traceparent = currentOrGeneratedTraceparent();
        } else {
            traceparent = traceparent.toLowerCase();
        }
        String label = runtimeLabel.label();
        String finalTraceId = traceId;
        String finalTraceparent = traceparent;
        ServerHttpRequest request = exchange.getRequest().mutate()
                .headers(headers -> {
                    headers.set(TRACE_HEADER, finalTraceId);
                    headers.set(TRACEPARENT_HEADER, finalTraceparent);
                })
                .build();
        // 响应头在提交前写入
        exchange.getResponse().getHeaders().set(TRACE_HEADER, finalTraceId);
        exchange.getResponse().getHeaders().set(RUNTIME_LABEL_HEADER, label);
        return chain.filter(exchange.mutate().request(request).build());
    }

    private String currentOrGeneratedTraceparent() {
        if (tracer != null) {
            Span span = tracer.currentSpan();
            if (span != null) {
                var context = span.context();
                if (context != null) {
                    String traceId = context.traceId();
                    String spanId = context.spanId();
                    if (traceId != null && traceId.matches("[0-9a-f]{32}")
                            && spanId != null && spanId.matches("[0-9a-f]{16}")) {
                        return "00-" + traceId + "-" + spanId + "-01";
                    }
                }
            }
        }
        byte[] trace = new byte[16];
        byte[] parent = new byte[8];
        RANDOM.nextBytes(trace);
        RANDOM.nextBytes(parent);
        return "00-" + HexFormat.of().formatHex(trace) + "-" + HexFormat.of().formatHex(parent) + "-01";
    }

    @Override
    public int getOrder() {
        return Ordered.HIGHEST_PRECEDENCE;
    }
}
