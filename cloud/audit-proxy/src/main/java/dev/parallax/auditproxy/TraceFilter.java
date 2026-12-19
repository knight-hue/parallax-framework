package dev.parallax.auditproxy;

import java.io.IOException;
import java.util.UUID;

import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;

import org.slf4j.MDC;
import org.springframework.core.Ordered;
import org.springframework.core.annotation.Order;
import org.springframework.stereotype.Component;
import org.springframework.web.filter.OncePerRequestFilter;

/**
 * 与平台侧 TraceFilter 相同的 traceId 规则：沿用合法 X-Trace-Id，否则生成 16 位并写回响应头。
 *
 * <p>权威值同时放进 ThreadLocal：Micrometer Tracing / Brave 打开观测作用域时也会写 MDC 的
 * {@code traceId}（32 位 trace-id），不能让框架值覆盖我们跨进程透传的 {@code X-Trace-Id}。
 */
@Component
@Order(Ordered.HIGHEST_PRECEDENCE)
public class TraceFilter extends OncePerRequestFilter {

    public static final String TRACE_HEADER = "X-Trace-Id";
    private static final String MDC_KEY = "traceId";
    private static final ThreadLocal<String> CURRENT = new ThreadLocal<>();

    @Override
    protected void doFilterInternal(
            HttpServletRequest request, HttpServletResponse response, FilterChain chain)
            throws ServletException, IOException {
        String traceId = request.getHeader(TRACE_HEADER);
        if (traceId == null || !traceId.matches("[A-Za-z0-9_-]{1,64}")) {
            traceId = UUID.randomUUID().toString().replace("-", "").substring(0, 16);
        }
        CURRENT.set(traceId);
        MDC.put(MDC_KEY, traceId);
        response.setHeader(TRACE_HEADER, traceId);
        try {
            chain.doFilter(request, response);
        } finally {
            CURRENT.remove();
            MDC.remove(MDC_KEY);
        }
    }

    public static String currentTraceId() {
        String current = CURRENT.get();
        if (current != null && !current.isBlank()) {
            return current;
        }
        return MDC.get(MDC_KEY);
    }
}
